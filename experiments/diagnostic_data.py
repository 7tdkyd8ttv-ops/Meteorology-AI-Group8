"""从第三阶段 B 的逐点归属和统计表构建诊断数据。只复算绘图所需的 LOWESS。"""

from __future__ import annotations

import json
from pathlib import Path

from ampycloud import fluffer, scaler
from ampycloud.plots.tools import style_pth
from matplotlib import RcParams
import numpy as np
import pandas as pd
import yaml

if __package__:
    from . import config as cfg
else:
    import config as cfg


B_RESULTS = cfg.ROOT / "results" / "stage3b_samples"
C_RESULTS = cfg.ROOT / "results" / "stage3c_samples"
EXTRA_RESULTS = C_RESULTS / "supplement"
FIGURES = cfg.ROOT / "figures" / "08_chinese_diagnostics"
MERGE = "2026-11-02 04:50"
SPLIT = "2026-11-11 13:50"
DOUBLE = "2026-11-02 00:50"
PARTIAL = "2026-11-02 11:50"
EXTRA_TIMES = (MERGE, DOUBLE)
STAGES = ("raw_data", "slices", "groups", "layers")
TITLES = ("原始探测点", "云层切片", "云层分组", "最终分层")
FT = .3048
# 只取官方主图的色序和坐标轴样式。点形沿用课堂演示设计。
PLOT_STYLE = yaml.safe_load((style_pth() / "base.mplstyle").read_text(encoding="utf-8"))
PALETTE = RcParams(PLOT_STYLE)["axes.prop_cycle"].by_key()["color"]


def prepare_supplement():
    """单独保存两次补充试算，既有样例和正式结果均不写入。"""
    if __package__:
        from . import run_experiment, export_results
    else:
        import run_experiment, export_results
    frames = run_experiment.run_batch(list(EXTRA_TIMES))
    log = frames["run_log"]
    if not log.status.eq("OK").all() or not log.echo_status.eq("OK").all():
        raise RuntimeError(log.to_string(index=False))
    export_results.save_results(frames, EXTRA_RESULTS, "stage3c_two_grouping_examples")


def _read(folder):
    manifest = json.loads((folder / "run_manifest.json").read_text(encoding="utf-8"))
    if manifest["versions"]["ampycloud"] != "2.0.0" or manifest["window_seconds"] != 1800:
        raise ValueError("需要 ampycloud 2.0.0 的 30 分钟窗口结果")
    names = ["window_summary", "point_assignments", "cloud_slices", "cloud_groups", "cloud_layers"]
    tables = {key: pd.read_csv(folder / "standard" / f"{key}.csv") for key in names}
    return tables, manifest["ampycloud_defaults"]


def _read_stage(table, kind, points, prms):
    """用各阶段的独立编号映射，不能把同名序号当作层系传承关系。"""
    column = kind + "_id"
    number = kind + "_index"
    key = kind[0]
    rows = []
    for r in table.sort_values(number).to_dict("records"):
        mask = points[column].eq(r["cluster_id"])
        members = points.loc[mask]
        idx = int(r[number])
        if idx != len(rows)+1 or members.empty or len(members) != r["n_height_points"]:
            raise ValueError(f"{kind} 编号或点数不一致")
        if members.dt.nunique() != r["n_hits"]:
            raise ValueError(f"{kind} 观测次数不一致")
        points.loc[mask, key] = idx
        item = dict(i=idx, name=key.upper()+str(idx), id=int(r["cluster_id"]),
                    n=len(members), count=int(r["n_hits"]), base=r["height_base_ft"],
                    coverage=r["coverage_percent"], okta=int(r["okta"]),
                    code=r["code"] if r["okta"] else "", sig=bool(r["significant"]),
                    f=r["fluffiness_ft"])
        # 色带和趋势同源。切片按官方参数外扩；组和层使用自身实测高度范围。
        coords = members[["dt", "height_ft"]].to_numpy(dtype=float)
        low, high = coords[:, 1].min(), coords[:, 1].max()
        pad = (prms["GROUPING_PRMS"]["height_pad_perc"] * (high - low) / 100
               if kind == "slice" else 0.)
        f, line = fluffer.get_fluffiness(coords, **prms["LOWESS"])
        if not np.isclose(f, r["fluffiness_ft"], atol=1e-7):
            raise ValueError(f"{kind} 的 LOWESS 起伏程度与原始统计不一致")
        if idx > len(PALETTE):
            raise ValueError("当前类别数超出可用颜色数")
        item.update(lo=low-pad, hi=high+pad, trend=line.tolist(), color=PALETTE[idx-1])
        if kind == "slice":
            item["overlap"] = not r["isolated"]
        if kind == "group":
            item["ncomp"] = int(r["ncomp"])
            item["reason"] = "" if pd.isna(r["gmm_skip_reason"]) else r["gmm_skip_reason"]
        if kind == "layer":
            item["reported"] = bool(r["reported"])
            delta = r.get("median_delta_beta")
            item["delta"] = None if pd.isna(delta) else delta*1e6
        rows.append(item)
    if len(points) and (points[key] == 0).any():
        raise ValueError(f"存在未分配的 {kind} 探测点")
    return rows


def _lineage(points, sources, targets, a, b):
    links = []
    for (x, y), members in points.groupby([a, b], sort=True):
        left, right = sources[x-1]["name"], targets[y-1]["name"]
        links.append(dict(src=left, dst=right, n=len(members)))
    for r in targets:
        r["from"] = [f"{link['src']} · {link['n']}" for link in links if link["dst"] == r["name"]]
    return links


def _case(meta, tables, prms, source):
    local = {k: df.loc[df.window_id == meta.window_id] for k, df in tables.items()
             if k != "window_summary"}
    return window_case(meta, local, prms, source)


def window_case(meta, tables, prms, source):
    """接收单窗结果，可由已归档数据或实时算法直接构建诊断。"""
    all_points = tables["point_assignments"]
    obs = sorted(all_points.dt.unique().tolist())
    if len(obs) != meta.n_obs_valid or not obs or obs[0] <= -1800 or obs[-1] > 0:
        raise ValueError(f"{meta.window_id} 的有效时刻或窗口边界错误")
    if all_points.duplicated(["ceilo", "dt", "type"]).any():
        raise ValueError("窗口内出现重复的仪器探测记录")
    hits = all_points[all_points.type > 0].copy()
    if hits.height_ft.isna().any() or len(hits) != meta.n_cloud_hits:
        raise ValueError("有效高度点数不一致")
    for k in "sgl":
        hits[k] = 0
    ss, gg, ll = [_read_stage(tables["cloud_"+kind+"s"], kind, hits, prms)
                  for kind in ("slice", "group", "layer")]
    sg = _lineage(hits, ss, gg, "s", "g")
    gl = _lineage(hits, gg, ll, "g", "l")
    report = " ".join(r["code"] for r in ll if r["reported"])
    if ((report and report != meta.ampycloud_metar) or
            (not report and meta.ampycloud_metar not in ("NCD", "NSC"))):
        raise ValueError("入报层和云组不一致")
    if [len(ss), len(gg), len(ll), sum(r["reported"] for r in ll)] != [
            meta.n_slices, meta.n_groups, meta.n_layers, meta.n_reported_layers]:
        raise ValueError("切片、分组或分层数与汇总不符")
    for r in gg:
        if max(1, r["ncomp"]) != sum(x["src"] == r["name"] for x in gl):
            raise ValueError("分量数和逐点归属不一致")
    for r in ss + gg + ll:
        if not np.isclose(r["coverage"], r["count"] / len(obs)*100):
            raise ValueError("覆盖率分母不一致")

    # 轴范围在四个阶段完全一致。归一化高度仅使用 Slicing 的真实缩放范围。
    if ss:
        a = min(x["lo"] for x in ss)
        b = max(x["hi"] for x in ss)
        margin = max(65., (b-a)*.10)
        extent = [max(0, a-margin), b+margin]
        limits = scaler.minrange2minmax(hits.height_ft.to_numpy(), **prms["SLICING_PRMS"]["height_scale_kwargs"])
    else:
        extent, limits = [0., 1000/FT], None
    return dict(id=meta.window_id, valid=meta.valid, start=meta.window_start[:16], source=source,
                nobs=len(obs), nraw=int(meta.n_obs_raw), nhits=len(hits),
                miss=all_points.loc[all_points.type == 0, "dt"].tolist(),
                obs=obs, metar=meta.ampycloud_metar, reported=int(meta.n_reported_layers),
                slices=ss, groups=gg, layers=ll, sg=sg, gl=gl,
                points=hits[["dt", "height_ft", "type", "s", "g", "l"]].to_numpy().tolist(),
                extent=extent, limits=limits,
                scales=[prms[key]["dt_scale"] for key in ("SLICING_PRMS", "GROUPING_PRMS")])


def load_cases(folder: Path, source: str, selected=None):
    tables, prms = _read(folder)
    ok = tables["window_summary"].query("status == 'OK'")
    if selected is not None:
        ok = ok[ok.valid.isin(selected)]
    return [_case(row, tables, prms, source) for row in ok.itertuples(index=False)]


def examples():
    cases = load_cases(B_RESULTS, "第三阶段 B") + load_cases(EXTRA_RESULTS, "补充观测", EXTRA_TIMES)
    priority = [MERGE, SPLIT, DOUBLE, PARTIAL]
    return sorted(cases, key=lambda d: priority.index(d["valid"]) if d["valid"] in priority else 99)


def export_evidence(cases, folder):
    folder.mkdir(parents=True, exist_ok=True)
    rows, links = [], []
    for c in cases:
        rows.append([c["valid"], c["source"], c["nobs"], c["nhits"], len(c["slices"]),
                     len(c["groups"]), len(c["layers"]), c["reported"], c["metar"]])
        for name, path in [("切片到分组", "sg"), ("分组到分层", "gl")]:
            for edge in c[path]:
                links.append([c["valid"], name, edge["src"], edge["dst"], edge["n"]])
    for name, data, columns in [
        ("诊断案例索引", rows, ["时刻（UTC）","来源","有效观测次数","高度点数","切片数","分组数",
                              "候选层数","入报层数","云组"]),
        ("逐阶段归属统计", links, ["时刻（UTC）","阶段","来源","去向","高度点数"]),
    ]:
        pd.DataFrame(data, columns=columns).to_csv(folder/f"{name}.csv", index=False, encoding="utf-8-sig")
