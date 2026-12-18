"""第三阶段 B。读取已建窗口，独立运行 ampycloud，再连接回波诊断。"""

from __future__ import annotations

from argparse import ArgumentParser
from pathlib import Path
from time import perf_counter
import warnings

import ampycloud
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

if __package__:
    from . import backscatter as bs, config as cfg, export_results
    from .prepare_data import INPUT_COLS
else:
    import backscatter as bs
    import config as cfg
    import export_results
    from prepare_data import INPUT_COLS


# 五个回波案例，另加跨日、非连续入报、54 次边界、GMM 与整窗断测。
SAMPLE_TIMES = tuple(sorted([x[0] for x in bs.EXAMPLES] + [
    "2026-11-02 00:20", "2026-11-02 11:50", "2026-11-06 05:20",
    "2026-11-11 13:50", "2026-11-18 06:50",
]))
DEFAULT_OUTPUT = cfg.ROOT / "results"
TIME_FMT = "%Y-%m-%d %H:%M"


def select_windows(schedule: pd.DataFrame, times) -> pd.DataFrame:
    """只返回明确指定的常规时刻，禁止未知时刻回退至整月。"""
    if not times:
        raise ValueError("未指定测试窗口")
    ts = [bs.utc(t) for t in times]
    if any(t != t.floor("min") for t in ts):
        raise ValueError("窗口结束时间必须精确到整分钟")
    requested = {t.strftime(TIME_FMT) for t in ts}
    missing = requested.difference(schedule.valid)
    if missing:
        raise ValueError("时刻表中没有这些 UTC 时次：" + "、".join(sorted(missing)))
    return schedule.loc[schedule.valid.isin(requested)].copy()


def _inputs(folder, selected):
    # 读取长表后先筛选窗口。METAR 参考云组从未进入算法。
    source = pd.read_csv(
        folder / "window_inputs_30min.csv",
        dtype={"ceilo": "string", "dt": float, "height": float, "type": int},
    )
    return source.loc[source.window_id.isin(selected.window_id)].groupby("window_id", sort=False)


def validate_input(meta, rows: pd.DataFrame) -> pd.DataFrame:
    t = bs.utc(meta.valid)
    dt = (pd.to_datetime(rows.timestamp_utc, utc=True) - t).dt.total_seconds()
    frame = rows[INPUT_COLS].reset_index(drop=True)
    detected = frame.type > 0
    if (not rows.valid.eq(meta.valid).all() or not rows.window_id.eq(meta.window_id).all()
            or not rows.station.eq(cfg.STATION).all() or not frame.ceilo.eq(cfg.CEILO).all()
            or not np.array_equal(dt, frame.dt)
            or not frame.dt.between(-cfg.WINDOW_SECONDS, 0, inclusive="right").all()
            or not frame.dt.is_monotonic_increasing
            or frame.duplicated(["ceilo", "dt", "type"]).any()):
        raise ValueError("时刻、仪器或窗口边界与预处理结果不一致")
    if (len(frame) != meta.n_input_rows or frame.dt.nunique() != meta.n_obs_valid
            or detected.sum() != meta.n_cloud_hits or (~detected).sum() != meta.n_no_detection
            or not frame.type.isin([0, 1, 2, 3]).all()
            or not frame.loc[~detected, "height"].isna().all()
            or not (np.isfinite(frame.height[detected]) & (frame.height[detected] > 0)).all()
            or frame.dt[~detected].isin(frame.dt[detected]).any()):
        raise ValueError("探测类型、云底高度或观测数与预处理结果不一致")
    return frame


def _gmm_reason(group, heights, threshold):
    if group.ncomp >= 1:
        return ""
    reasons = []
    if group.okta < threshold:
        reasons.append("LOW_OKTA")
    if len(heights) < 30:
        reasons.append("FEW_POINTS")
    if heights.nunique() == 1:
        reasons.append("ONE_HEIGHT")
    return "|".join(reasons)


def _stage_table(chunk, points, stage):
    """保留原算法的聚类编号。面向用户的序号按高度从低到高单独编号。"""
    table = getattr(chunk, stage + "s").rename(columns={
        "perc": "coverage_percent", "height_base": "height_base_ft",
        "height_mean": "height_mean_ft", "height_std": "height_std_ft",
        "height_min": "height_min_ft", "height_max": "height_max_ft",
        "thickness": "thickness_ft", "fluffiness": "fluffiness_ft",
    }).copy()
    table[stage + "_index"] = np.arange(1, len(table) + 1)
    table["height_base_m"] = table.height_base_ft * .3048
    table["cloud_code"] = table.code.str[:3]
    members = points.loc[points.type > 0].groupby(stage + "_id")
    table["n_height_points"] = table.cluster_id.map(members.size()).astype(int)
    if (not table.n_hits.eq(table.cluster_id.map(members.dt.nunique())).all()
            or not np.allclose(table.coverage_percent, table.n_hits / chunk.max_hits_per_layer * 100)
            or int(table.n_height_points.sum()) != int((points.type > 0).sum())):
        raise ValueError(f"{stage} 的高度点数、去重次数或云量不一致")
    if stage == "group":
        threshold = chunk.prms["LAYERING_PRMS"]["min_okta_to_split"]
        table["gmm_skip_reason"] = [
            _gmm_reason(g, members.get_group(g.cluster_id).height, threshold)
            for g in table.itertuples()
        ]
    if stage == "layer":
        limit = np.inf if chunk.msa is None else chunk.msa
        table["reported"] = table.significant & (table.height_base_ft < limit)
        table["report_index"] = table.reported.cumsum().where(table.reported).astype("Int64")
        table["group_id"] = table.cluster_id.map(members.group_id.first()).astype(int)
        if not members.group_id.nunique().eq(1).all():
            raise ValueError("发现跨组的最终层，无法对应 GMM 结果")
    return table


def _cloud_message(chunk, layers):
    """以官方报文为准解码高度。连续高度保存在 cloud_layers 表。"""
    message = chunk.metar_msg()
    reported = layers.loc[layers.reported, "code"].tolist()
    if (len(reported) > 3 or (reported and message.split() != reported)
            or (not reported and message not in {"NSC", "NCD"})):
        raise ValueError("官方云组与选择的层不一致")
    sky = {}
    if not reported:
        sky["skyc1"] = message
    for j, token in enumerate(reported, 1):
        if token[:3] not in {"FEW", "SCT", "BKN", "OVC"} or len(token) != 6:
            raise ValueError(f"无法解析云组 {token}")
        sky[f"skyc{j}"] = token[:3]
        sky[f"skyl{j}"] = 100 * int(token[3:])
    return message, sky


def _attach_echo(meta, points, layers, index, raw_dir):
    """只在官方算法完成后匹配回波。高度点数和覆盖率的分母分别核对。"""
    win = bs.load_window(meta.valid, index, raw_dir)
    if win.key != meta.window_id or len(win.obs) != meta.n_obs_raw:
        raise ValueError("回波窗口与时刻表不匹配")
    seconds = win.seconds[win.obs.valid_observation] - cfg.WINDOW_SECONDS
    if not np.array_equal(seconds, points.dt.unique()):
        raise ValueError("回波与算法的有效观测时刻不一致")
    stats = bs.summarize_layers(win, points)
    by_layer = layers.merge(stats, left_on="cluster_id", right_on="layer_id",
                            how="left", validate="one_to_one").drop(columns="layer_id")
    if len(stats) != len(layers) or not by_layer.n_height_points.eq(by_layer.n_points).all():
        raise ValueError("按层回波点数与官方分层结果不一致")
    # 逐点关联时同时保留原始时刻和探测顺序。同一时刻的不同云底不能互换。
    keys = ["timestamp_utc", "ceilo", "type"]
    details = win.hits[keys + ["beta_below", "beta_above", "delta_beta", "status"]].rename(
        columns={"status": "contrast_status"})
    if details.empty:
        details["timestamp_utc"] = pd.to_datetime(details.timestamp_utc, utc=True)
    joined = points.merge(details, how="left", on=keys, validate="one_to_one")
    if joined.contrast_status.notna().sum() != len(win.hits):
        raise ValueError("未能完整匹配逐点回波")
    return joined, by_layer.drop(columns="n_points"), win


def run_window(meta, rows, index, raw_dir=cfg.RAW_DIR):
    """仅接收达标窗口。返回官方输出及辅助结果，用于文件导出或单次展示。"""
    if (meta.status != "READY" or meta.n_obs_valid < cfg.MIN_VALID_OBS
            or bs.utc(meta.window_end) != bs.utc(meta.valid)
            or bs.utc(meta.window_start) != bs.utc(meta.valid) - bs.WINDOW):
        raise ValueError("窗口未达标或窗口起止时间错误")
    data = validate_input(meta, rows)
    chunk = ampycloud.run(data=data, geoloc="Northolt (EGWU)", ref_dt=meta.valid)
    if chunk.max_hits_per_layer != meta.n_obs_valid:
        raise ValueError("官方覆盖率分母与有效观测次数不一致")
    points = chunk.data.copy()
    for col in ["slice_id", "group_id", "layer_id"]:
        points[col] = points[col].astype(int)
    points["timestamp_utc"] = bs.utc(meta.valid) + pd.to_timedelta(points.dt, unit="s")
    slices, groups, layers = [_stage_table(chunk, points, s) for s in ("slice", "group", "layer")]
    message, sky = _cloud_message(chunk, layers)
    summary = dict(n_slices=chunk.n_slices, n_groups=chunk.n_groups, n_layers=chunk.n_layers,
                   n_reported_layers=int(layers.reported.sum()),
                   gmm_executed=bool((groups.ncomp >= 1).any()),
                   gmm_split=bool((groups.ncomp > 1).any()),
                   max_ncomp=int(groups.ncomp.max()) if len(groups) else None,
                   ampycloud_metar=message)
    # 辅助诊断失败时保留已核验的官方云组，日志独立记录故障，绝不补零。
    echo = None
    echo_error = ""
    try:
        points, layers, echo = _attach_echo(meta, points, layers, index, raw_dir)
    except Exception as exc:
        echo_error = f"{type(exc).__name__}: {exc}"
    summary["echo_status"] = "ERROR" if echo_error else ("OK" if len(layers) else "NO_HITS")
    summary["n_echo_usable"] = None if echo_error else int(layers.n_usable.sum())
    points = points.rename(columns={"height": "height_ft"})
    points["height_m"] = points.height_ft * .3048
    return summary, sky, dict(cloud_slices=slices, cloud_groups=groups, cloud_layers=layers,
                              point_assignments=points), echo, echo_error


def run_batch(times=None, *, full_month=False, processed=cfg.PROCESSED_DIR,
              raw_dir=cfg.RAW_DIR, progress=None, capture=None):
    """默认必须提供时刻清单。只有显式 full_month=True 才会选择全部时刻。"""
    if full_month and times is not None:
        raise ValueError("指定窗口与整月模式互斥")
    defaults = ampycloud.dynamic.get_default_prms()
    if ampycloud.__version__ != "2.0.0" or ampycloud.dynamic.AMPYCLOUD_PRMS != defaults:
        raise RuntimeError("需要使用 ampycloud 2.0.0 原始默认参数，请检查运行环境")
    schedule = pd.read_csv(Path(processed) / "metar_schedule.csv", keep_default_na=False)
    if not full_month:
        schedule = select_windows(schedule, times)
    if (schedule.empty or not schedule.station.eq(cfg.STATION).all()
            or schedule.window_id.duplicated().any() or schedule.valid.duplicated().any()):
        raise ValueError("时刻表为空、站号不匹配或存在重复窗口")
    inputs = _inputs(Path(processed), schedule)
    index = bs.observation_index(Path(processed))
    out = {name: [] for name in export_results.SCHEMAS}
    with threadpool_limits(limits=1):
        for i, meta in enumerate(schedule.itertuples(index=False), 1):
            key = dict(window_id=meta.window_id, station=meta.station, valid=meta.valid)
            info = meta._asdict()
            state = meta.status
            sky = {f"sky{var}{j}": "M" for var in ("c", "l") for j in range(1, 5)}
            info.update(ampycloud_metar="", echo_status="SKIPPED")
            error = echo_error = ""
            tables, echo = {}, None
            started = perf_counter()
            with warnings.catch_warnings(record=True) as recorded:
                warnings.simplefilter("always")
                if state == "READY":
                    try:
                        summary, fields, tables, echo, echo_error = run_window(
                            meta, inputs.get_group(meta.window_id), index, raw_dir)
                        sky.update(fields)
                        info.update(summary)
                        state = "OK"
                    except Exception as exc:
                        state = "ERROR"
                        error = f"{type(exc).__name__}: {exc}"
            elapsed = round(perf_counter() - started, 4)
            info["status"] = state
            warning_text = " | ".join(dict.fromkeys(str(w.message) for w in recorded))
            out["window_summary"].append(info)
            out["metar_generated"].append(dict(**key, metar_cloud=info["ampycloud_metar"],
                                                **sky, status=state))
            out["run_log"].append(dict(**key, status=state, elapsed_s=elapsed,
                                       echo_status=info["echo_status"], skip_reason=meta.skip_reason,
                                       error=error, echo_error=echo_error, warnings=warning_text))
            for table, values in tables.items():
                out[table].extend({**key, **row} for row in values.to_dict("records"))
            if capture is not None:
                capture(info, tables, echo)
            if progress is not None:
                progress(i, len(schedule), info)
    return export_results.make_frames(out)


def _progress(i, n, meta):
    print(f"[{i}/{n}] {meta['valid']} UTC   {meta['status']}   "
          f"{meta['ampycloud_metar'] or meta['skip_reason']}", flush=True)


def preview_case(info, tables, echo):
    """只为小样本展示保存实际回波。整月模式不缓存所有廓线。"""
    layers = tables["cloud_layers"]
    groups = tables["cloud_groups"]
    mapping = dict(zip(groups.cluster_id, groups.group_index))
    high = echo.hits.height_m.max() if len(echo.hits) else 1200
    top = min(7700, max(600, int(np.ceil((high+160) / 200)) * 200))
    when = None
    for t, profile, _, limit in bs.EXAMPLES:
        if info["valid"] == t and (not profile or
                echo.obs.timestamp_utc.dt.strftime("%H:%M:%S").eq(profile).any()):
            when, top = profile, limit
    label = "GMM 拆层" if info["gmm_split"] else info["ampycloud_metar"]
    case = bs.payload(echo, echo.profile_index(when), label, top)
    # 点击表格中的层或组时，沿真实逐点归属回查。禁止按报告高度反推。
    layer_numbers = dict(zip(layers.cluster_id, layers.layer_index))
    links = {(r.dt, r.type): (int(layer_numbers[r.layer_id]), int(mapping[r.group_id]))
             for r in tables["point_assignments"].itertuples() if r.type > 0}
    for sec, points in zip(case["seconds"], case["hits"]):
        for point in points:
            point.extend(links[(sec - cfg.WINDOW_SECONDS, point[0])])
    case["solution"] = {
        "message": info["ampycloud_metar"],
        "counts": [info[k] for k in ("n_slices", "n_groups", "n_layers", "n_reported_layers")],
        "groups": [
            dict(index=r.group_index, height=r.height_base_m, points=r.n_height_points,
                 hits=r.n_hits, cover=r.coverage_percent, ncomp=r.ncomp,
                 reason="、".join(export_results.STATES[x] for x in r.gmm_skip_reason.split("|") if x))
            for r in groups.itertuples()
        ],
        "layers": [
            dict(index=r.layer_index, group=int(mapping[r.group_id]), height=r.height_base_m,
                 feet=r.height_base_ft, points=r.n_height_points, hits=r.n_hits,
                 cover=r.coverage_percent, okta=r.okta, code=r.code, reported=r.reported,
                 contrast=r.median_delta_beta*1e6 if r.n_usable else None,
                 positive=r.positive_percent if r.n_usable else None,
                 amount=export_results.AMOUNTS[r.cloud_code])
            for r in layers.itertuples()
        ],
    }
    return case


def main():
    parser = ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--examples", action="store_true", help="仅运行预设的 10 个测试时刻")
    mode.add_argument("--end", action="append", help="单个或重复指定 UTC 报文时刻 YYYY-MM-DD HH:MM")
    mode.add_argument("--all", action="store_true", help="正式计算整月时刻，独立于测试与自选输出")
    args = parser.parse_args()
    scope = "examples" if args.examples else "month" if args.all else "selected"
    times = SAMPLE_TIMES if args.examples else args.end
    dest = DEFAULT_OUTPUT / {"examples": "stage3b_samples", "selected": "selected_windows",
                             "month": ""}[scope]
    cases = []

    def capture(info, tables, echo):
        if echo is not None:
            cases.append(preview_case(info, tables, echo))

    try:
        result = run_batch(times, full_month=args.all, progress=_progress,
                           capture=capture if args.examples else None)
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        parser.error(str(exc))
    export_results.save_results(result, dest, scope)
    if cases:
        cases.sort(key=lambda item: item["label"] != "GMM 拆层")
        bs.write_view(cases, dest / "云层识别与回波诊断.html")
    log = result["run_log"]
    errors = log.status.eq("ERROR") | log.echo_status.eq("ERROR")
    print(f"成功 {log.status.eq('OK').sum()}，跳过 {log.status.isin(['INSUFFICIENT_DATA','NO_OBSERVATION']).sum()}，"
          f"算法或回波异常 {errors.sum()}，已保存到 {dest}")
    if errors.any():
        raise SystemExit("请查看 standard/run_log.csv 中的异常详情")


if __name__ == "__main__":
    main()
