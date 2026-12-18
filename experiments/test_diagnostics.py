"""第三阶段 C 的点归属、合并路径、轴和导出回归测试。"""

import json
import re

import numpy as np
import pandas as pd
import pytest
from ampycloud.data import CeiloChunk

from experiments import diagnostic_data as dd
from experiments import plot_diagnostics as plots
from experiments.prepare_data import INPUT_COLS


@pytest.fixture(scope="module")
def cases():
    return {c["valid"]: c for c in dd.examples()}


def test_match_source_points(cases):
    assert len(cases) == 10
    assert sum(c["source"] == "第三阶段 B" for c in cases.values()) == 8
    for folder in [dd.B_RESULTS, dd.EXTRA_RESULTS]:
        df = pd.read_csv(folder / "standard/point_assignments.csv")
        for valid, window in df.groupby("valid"):
            c = cases[valid]
            seen = window.loc[window.type > 0]
            source = seen[["dt","height_ft","type","slice_id","group_id","layer_id"]].to_numpy()
            mapped = np.array(c["points"]).reshape(-1,6)
            for j,k in enumerate(["slices","groups","layers"],3):
                ids = [obj["id"] for obj in c[k]]
                mapped[:,j] = [ids[int(idx)-1] for idx in mapped[:,j]]
            np.testing.assert_array_equal(source,mapped)
            assert sum(x["n"] for x in c["sg"]) == sum(x["n"] for x in c["gl"]) == len(seen)
            assert len(c["obs"]) == window.dt.nunique()


@pytest.mark.parametrize("end,counts", [(dd.MERGE,(2,1,1)), (dd.DOUBLE,(4,3,2))])
def test_merge_before_and_after_minimum_separation(cases, end, counts):
    # 仅观察两次补充试算的分组路径。调用原方法，不修改源码、阈值和点归属。
    class InspectChunk(CeiloChunk):
        def _merge_close_groups(self):
            self.before = self.data.loc[self.data.type > 0, "group_id"].copy()
            super()._merge_close_groups()

    frame=pd.read_csv(dd.cfg.PROCESSED_DIR/"window_inputs_30min.csv",
                      dtype={"ceilo":"string","dt":float,"height":float,"type":int})
    chunk=InspectChunk(frame.loc[frame.valid == end, INPUT_COLS].reset_index(drop=True))
    chunk.find_slices()
    chunk.find_groups()
    assert (chunk.n_slices,chunk.before.nunique(),chunk.n_groups) == counts
    c=cases[end]
    expected=[c["groups"][int(p[4])-1]["id"] for p in c["points"]]
    assert chunk.data.loc[chunk.data.type > 0, "group_id"].tolist() == expected


def test_grouping_and_gmm(cases):
    a, b = cases[dd.MERGE], cases[dd.SPLIT]
    assert a["metar"] == "OVC058" and a["nobs"] == 57
    assert a["sg"] == [{"src":"S1","dst":"G1","n":27},{"src":"S2","dst":"G1","n":30}]
    assert a["slices"][0]["hi"] - a["slices"][1]["lo"] == pytest.approx(15)
    assert a["groups"][0]["ncomp"] == 1 and a["layers"][0]["base"] == 5808
    assert b["metar"] == "BKN016 SCT049"
    assert b["groups"][1]["ncomp"] == 2
    assert [(r["n"],r["count"],r["reported"]) for r in b["layers"]] == [
        (52,44,True), (31,31,True), (22,22,False)]
    assert [r["n"] for r in b["gl"] if r["src"]=="G2"] == [31,22]
    assert {"src":"S2","dst":"G1","n":3} in cases[dd.PARTIAL]["sg"]


def test_unchanged_axes_and_hollow_points(cases):
    with plots.mpl.rc_context(plots.style()):
        assert plots.SYMBOLS[:3] == ["o", "^", "D"]
        for name in [dd.MERGE,dd.SPLIT]:
            c=cases[name]
            for step in range(4):
                f=plots.stage_figure(c,step)
                try:
                    ax=f.axes[0]
                    np.testing.assert_allclose(ax.get_ylim(),np.array(c["extent"])*dd.FT)
                    assert ax.get_facecolor() == (1, 1, 1, 1)
                    assert all(spine.get_visible() for spine in ax.spines.values())
                    assert not any(line.get_visible() for line in ax.get_xgridlines()+ax.get_ygridlines())
                    marks=[a for a in ax.lines if a.get_marker() in plots.SYMBOLS]
                    assert sum(len(m.get_xdata()) for m in marks)==c["nhits"]
                    assert all(m.get_markerfacecolor()=="none" and
                               m.get_markeredgecolor()=="#FFFFFF" for m in marks)
                finally:
                    plots.plt.close(f)


def test_stage_bands_follow_observed_members(cases):
    # 原始探测顺序、切片、组、最终层的序号分别存放在第 3～6 列。
    for c in cases.values():
        for stage, key in enumerate(dd.STAGES[1:], 1):
            assert len({r["color"] for r in c[key]}) == len(c[key])
            for row in c[key]:
                heights = [p[1] for p in c["points"] if p[stage+2] == row["i"]]
                margin = .1*(max(heights)-min(heights)) if stage == 1 else 0
                assert row["lo"] == pytest.approx(min(heights)-margin)
                assert row["hi"] == pytest.approx(max(heights)+margin)
                assert len(row["trend"]) == len(heights)
    assert [len(cases[dd.MERGE][k]) for k in dd.STAGES[1:]] == [2,1,1]
    assert [len(cases[dd.SPLIT][k]) for k in dd.STAGES[1:]] == [2,2,3]


@pytest.mark.parametrize("end", [dd.MERGE,dd.SPLIT,"2026-11-02 02:50","2026-11-02 05:50"])
def test_final_and_combined_use_layer_colors(cases,end):
    c = cases[end]
    with plots.mpl.rc_context(plots.style()):
        for figure in (plots.stage_figure(c,3), plots.combined_figure(c)):
            try:
                ax = figure.axes[0]
                bands = {artist.get_gid():artist for artist in ax.collections if artist.get_gid()}
                curves = {line.get_gid():line for line in ax.lines if (line.get_gid() or "").startswith("trend-")}
                assert len(bands) == len(curves) == len(c["layers"])
                for layer in c["layers"]:
                    name = layer["name"]
                    band = bands["band-"+name]
                    assert plots.mpl.colors.to_hex(band.get_facecolor()[0]) == layer["color"]
                    curve = curves["trend-"+name]
                    assert curve.get_color() == layer["color"]
                    assert len(curve.get_xdata()) == layer["n"]
            finally:
                plots.plt.close(figure)


def test_empty_and_export(cases,tmp_path):
    c=cases["2026-11-02 05:50"]
    assert c["metar"]=="NCD" and len(c["miss"])==60 and c["points"]==[]
    assert not any(c[k] for k in dd.STAGES[1:])
    path=tmp_path/"课堂.html"
    plots.write_view(list(cases.values()),path)
    page=path.read_text(encoding="utf8")
    assert 'type="range"' not in page and 'prevObs' not in page and 'nextObs' not in page
    payload=re.search(r'id="dataset">(.*?)</script>',page,re.S)[1]
    assert json.loads(payload)[0]["sg"]==cases[dd.MERGE]["sg"]
    assert "NaN" not in payload
