"""控制台测试只允许指定的三个窗口进入算法。"""

import json
import shutil
from zipfile import ZipFile

import pandas as pd
import pytest

from experiments import console_server as server, console_workflow as flow
from experiments import config as cfg, diagnostic_data as dd, prepare_data as prep

TARGETS = (dd.MERGE, "2026-11-02 05:50", dd.SPLIT)


def periods(*times):
    return [{"start":t.replace(" ","T"), "end":t.replace(" ","T")} for t in times]


def file_request(raw, spans=None):
    return dict(mode="interval", confirmed=True, source="files", intervals=spans or [],
                files=[[p.name,p.stat().st_size] for p in raw.glob("*.nc")])


def inputs(folder, hours):
    folder.mkdir()
    for hour in hours:
        src, = cfg.RAW_DIR.glob(f"*_{hour}00.nc")
        shutil.copyfile(src, folder / src.name)
    return folder


@pytest.fixture(scope="module")
def small(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("console")
    raw = inputs(tmp/"原始 CL31", ["2026110204", "2026110205", "2026111113"])
    output = tmp / "result"
    calls, steps = [], []
    original = flow.run.ampycloud.run

    def limited(*, data, geoloc, ref_dt):
        assert ref_dt in TARGETS and len(calls) < 3
        calls.append(ref_dt)
        return original(data=data, geoloc=geoloc, ref_dt=ref_dt)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(flow.run.ampycloud, "run", limited)
        result = flow.process(raw, file_request(raw,periods(*TARGETS)), output, "CL31",
                              lambda a, *_: steps.append(a))
    assert calls == sorted(TARGETS)
    assert steps == sorted(steps) and steps[-1] == 99
    return result, output


def test_real_match_previous_outputs(small):
    r, root = small
    assert r["ready"] == r["files"] == 3
    assert r["observations"] == 360
    assert [v["message"] for v in r["rows"]] == ["OVC058", "NCD", "BKN016 SCT049"]
    assert [v["layers"] for v in r["rows"]] == [1,0,3]
    assert all(not v["issues"] and v["stages"] and v["echo"] for v in r["rows"])
    for v in r["rows"]:
        source = dd.EXTRA_RESULTS if v["valid"] == dd.MERGE else dd.B_RESULTS
        for name in ("point_assignments", "cloud_layers", "cloud_groups", "cloud_slices",
                     "metar_generated", "window_summary"):
            def rows(folder):
                # skyl1 等列可同时含 M 与编码高度。按 CSV 原文核对，避免子集自动转数值。
                csv = pd.read_csv(folder / "standard" / (name+".csv"), dtype=str, keep_default_na=False)
                return csv.loc[csv.window_id == v["id"]].reset_index(drop=True)
            pd.testing.assert_frame_equal(rows(root), rows(source))
        data = flow.read_case(root, v["id"])
        assert data["echo"]["id"] == data["stages"]["id"] == v["id"]
        assert len(data["echo"]["beta"]) == v["raw"]
        assert len(data["stages"]["points"]) == v["points"]
        assert len({k["color"] for k in data["stages"]["layers"]}) == v["layers"]


def test_archive_and_processed_data(small):
    r, root = small
    page = (root / flow.OFFLINE_NAME).read_text("utf-8")
    assert page == flow.offline(root, json.loads((root / "result.json").read_text("utf-8")))
    assert '"token":null' in page and "__CONSOLE_CONFIG__" not in page
    assert 'data-tab="report"' in page and 'id="cloudMessage"' in page
    messages = pd.read_csv(root/"standard/metar_generated.csv", keep_default_na=False)
    assert [row["message"] for row in r["rows"]] == messages.metar_cloud.tolist()
    assert [row["reported"] for row in r["rows"]] == [1, 0, 2]
    assert len(list(prep.iter_window_inputs(root / "processed_data"))) == 3
    with ZipFile(root / "结果表.zip") as z:
        assert z.testzip() is None
        assert sum(p.endswith(".csv") for p in z.namelist()) == 20
        assert not any(p.endswith(".nc") for p in z.namelist())


def test_skipped_keeps_echo(tmp_path, monkeypatch):
    raw = inputs(tmp_path/"cl31", ["2026110821","2026110822"])
    start = "2026-11-08T22:20"
    def reject(**kwargs):
        raise AssertionError("不应运行未达标窗口")
    monkeypatch.setattr(flow.run.ampycloud, "run", reject)
    dest = tmp_path / "run"
    r = flow.process(raw, dict(mode="interval", start=start, end=start, confirmed=True),
                     dest, "不足窗口", lambda *_: None)
    row, = r["rows"]
    assert row["n"] == 19 and row["status"] == "INSUFFICIENT_DATA"
    assert row["echo"] and not row["stages"] and not row["message"]
    data = flow.read_case(dest,row["id"])
    assert data["echo"]["ready"] is False and data["stages"] is None


def test_strict_scope():
    for opts in [{}, {"mode":"all"}, {"mode":"unexpected"}, {"mode":"interval","confirmed":True},
                 {"mode":"demo","confirmed":True}, {"mode":"interval","confirmed":True,"source":"files","files":[]},
                 dict(mode="interval", confirmed=True, start="2026-11-03T12:50",end="2026-11-02T00:50")]:
        with pytest.raises(ValueError):
            flow.scope(opts)
    schedule = pd.read_csv(cfg.PROCESSED_DIR/"metar_schedule.csv")
    schedule["valid"] = pd.to_datetime(schedule.valid,utc=True)
    # 这里只核对清单，未调用任何云层识别。
    spans = periods(dd.SPLIT,dd.MERGE,dd.MERGE)
    chosen = flow.choose(schedule,flow.scope(dict(mode="interval",confirmed=True,intervals=spans)))
    assert chosen.valid.dt.strftime(flow.run.TIME_FMT).tolist() == [dd.MERGE,dd.SPLIT]
    part = schedule.loc[schedule.valid.dt.day==6]
    assert len(flow.choose(part.iloc[:2],{"mode":"all"})) <= 2
    with pytest.raises(ValueError):
        flow.choose(part,flow.scope(dict(mode="interval", confirmed=True, intervals=periods(dd.SPLIT))))


def test_separate_files_exclude_gaps(tmp_path):
    raw = inputs(tmp_path/"input", ["2026110204", "2026111113"])
    options = file_request(raw)
    obs, *_ = prep.read_observations(raw)
    schedule, _ = prep.read_schedule()
    idx, _ = prep.build_windows(obs,prep.expand_hits(obs),schedule)
    selected = flow.choose(idx, flow.scope(options))
    assert len(selected) == 6 and selected.n_obs_raw.gt(0).all()
    assert selected.loc[selected.is_valid, "valid"].dt.strftime(flow.run.TIME_FMT).tolist() == [dd.MERGE,dd.SPLIT]
    assert set(selected.valid.dt.day) == {2,11}
    options["files"].pop()
    with pytest.raises(ValueError,match="文件清单"):
        flow.process(raw,options,tmp_path/"wrong","多选",lambda *_:None)


def test_setup_options():
    html = flow.console_html()
    assert html.count('name="mode" type="radio"') == 2
    assert 'value="interval" checked' in html and 'value="all"' in html
    assert 'id="files" accept=".nc" multiple' in html
    for phrase in ('value="demo"','优先选取','CL31 原始观测','rangeLabel'):
        assert phrase not in html


def test_input_names_and_size():
    assert server.check_files([["cl31-2026.NC",50]],50)==[("cl31-2026.nc",50)]
    for files in [[], [["../sample.nc",1]], [["C:\\bad.nc",1]], [["abc.nc",0]],
                  [["x.nc",1],["X.nc",1]], [["test.exe",2]], [["sample.nc",3]]]:
        with pytest.raises(ValueError):
            server.check_files(files,2)


def test_stop_between_files(tmp_path):
    raw = inputs(tmp_path/"raw", ["2026110204"])
    def stop(progress,*_):
        if progress > 0:
            raise flow.Cancelled()
    with pytest.raises(flow.Cancelled):
        flow.process(raw,file_request(raw),tmp_path/"cancelled","中止",stop)
    assert not (tmp_path/"cancelled"/"result.json").exists()
