"""控制台的独立实验。原始文件只读，逐窗保存可视化，原有阶段结果不作输入。"""

from __future__ import annotations

from datetime import datetime
import gzip
import json
from pathlib import Path
from time import monotonic
from types import SimpleNamespace
from zipfile import ZipFile, ZIP_DEFLATED

import pandas as pd

from . import backscatter as bs, config as cfg, diagnostic_data as dd, export_results as export
from . import prepare_data as prep, run_experiment as run

HERE = Path(__file__).parent
MODES = {"interval": "指定时段", "all": "全部匹配窗口"}
OFFLINE_LIMIT = 12
OFFLINE_NAME = "云层识别离线演示.html"


class Cancelled(Exception):
    """在文件或观测窗口之间停止。"""


def dumps(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False,
                      default=lambda x: x.item())


def console_html(*, token=None, archive=None):
    """在线与离线共用同一界面，两个绘图内页由 A/B、C 的原模板直接生成。"""
    def read(name):
        return (HERE / name).read_text("utf-8")
    settings = dict(token=token, archive=archive, echo=bs.view_bundle([]), embedded=read("console_embed.css"),
                    echoes=read("backscatter_view.html"), stages=read("diagnostic_view.html"),
                    month=cfg.MONTH, station=cfg.STATION, version=run.ampycloud.__version__)
    html = read("console.html").replace("/*CONSOLE_CSS*/", read("console.css"))
    html = html.replace("/*CONSOLE_JS*/", read("console.js"))
    return html.replace("__CONSOLE_CONFIG__", dumps(settings).replace("<", r"\u003c"))


def scope(options):
    mode = options.get("mode")
    if mode not in MODES:
        raise ValueError("请选择运行范围")
    if options.get("confirmed") is not True:
        raise ValueError("请先确认所选时段或全部匹配窗口")
    direct = options.get("source") == "files"
    if mode == "all":
        if direct:
            raise ValueError("按文件多选时请使用指定时段")
        return {"mode": mode}
    # 单独选择文件即限定输入。目录方式必须明确填写至少一段时间。
    spans = options.get("intervals")
    if spans is None:
        spans = [options] if "start" in options or "end" in options else []
    if not isinstance(spans, list) or (not spans and not direct):
        raise ValueError("请指定报文时段")
    if direct and (not isinstance(options.get("files"), list) or not options["files"]):
        raise ValueError("请选择原始文件")

    def parse(value):
        try:
            t = datetime.strptime(value, "%Y-%m-%dT%H:%M")
        except (TypeError, ValueError) as exc:
            raise ValueError("请填写完整的 UTC 起止时刻") from exc
        if t.strftime("%Y-%m") != cfg.MONTH:
            raise ValueError(f"本实验只支持 {cfg.MONTH} 的报文时刻")
        return t.strftime(run.TIME_FMT)
    intervals = []
    for span in spans:
        if not isinstance(span, dict):
            raise ValueError("报文时段格式不正确")
        left, right = parse(span.get("start")), parse(span.get("end"))
        if right < left:
            raise ValueError("结束时刻不能早于开始时刻")
        intervals.append({"start":left, "end":right})
    return dict(mode=mode, by_files=direct, intervals=intervals)


def choose(idx, options):
    """多个时段取并集。不连续文件只处理实际有数据的窗口。"""
    mode = options["mode"]
    seen = idx.loc[idx.n_obs_raw.gt(0)]
    if seen.empty:
        raise ValueError(f"没有与 {cfg.MONTH} 诺索尔特机场常规报文时刻匹配的观测")
    if mode == "interval":
        direct = options["by_files"]
        intervals = options["intervals"]
        if direct and not intervals:
            return seen.copy()
        pool = seen if direct else idx
        mask = pd.Series(False, index=pool.index)
        for span in intervals:
            mask |= pool.valid.between(bs.utc(span["start"]), bs.utc(span["end"]))
        chosen = pool.loc[mask]
        if chosen.empty or not chosen.n_obs_raw.gt(0).any():
            raise ValueError("所选时段没有匹配的常规观测窗口，请检查 UTC 时次和数据目录")
        return chosen.copy()
    if mode == "all":
        return seen.copy()
    raise ValueError("运行范围无效")


def read_case(folder, key):
    with gzip.open(folder / "views" / (key + ".json.gz"), "rt", encoding="utf-8") as handle:
        return json.load(handle)


def offline(folder, result, key=None):
    rows = [r for r in result["rows"] if key is None or r["id"] == key]
    content = {r["id"]: read_case(folder, r["id"]) for r in rows}
    return console_html(archive=dict(result={**result, "rows": rows}, views=content))


def _view(folder, info, tables, echo, observations, raw_dir, defaults):
    """回波故障不隐藏成功的层。未达标窗口允许查仪器观测，但无算法分层。"""
    data = {"echo": None, "stages": None}
    errors = []
    ok = info["status"] == "OK"
    if ok:
        try:
            data["stages"] = dd.window_case(SimpleNamespace(**info), tables, defaults, "本次计算")
        except Exception as exc:
            errors.append(f"四阶段诊断失败，{exc}")
    try:
        if echo is not None:
            data["echo"] = run.preview_case(info, tables, echo)
        elif info["n_obs_raw"] and not ok:
            raw = bs.load_window(info["valid"], observations, raw_dir)
            high = raw.hits.height_m.max() if len(raw.hits) else 1200
            top = min(7700, max(600, int((high + 360) // 200 * 200)))
            data["echo"] = bs.payload(raw, raw.profile_index(), "原始观测", top)
    except Exception as exc:
        errors.append(f"回波视图生成失败，{exc}")
    with gzip.open(folder / "views" / (info["window_id"] + ".json.gz"), "wt",
                   encoding="utf-8", compresslevel=2) as f:
        f.write(dumps(data))
    return dict(id=info["window_id"], valid=info["valid"], start=info["window_start"][:16],
                n=info["n_obs_valid"], raw=info["n_obs_raw"], points=info["n_cloud_hits"],
                status=info["status"], message=info["ampycloud_metar"],
                slices=info.get("n_slices"), groups=info.get("n_groups"),
                layers=info.get("n_layers"), reported=info.get("n_reported_layers"),
                split=bool(info.get("gmm_split")), echo=bool(data["echo"]),
                stages=bool(data["stages"]), reason=export.STATES.get(info["skip_reason"], ""),
                issues=errors)


def process(raw_dir: Path, options, folder: Path, source, update):
    """所有临时表和结果均落到本次任务目录。update 可抛出 Cancelled。"""
    chosen = scope(options)
    if chosen.get("by_files"):
        expected = {name.casefold() for name, _ in options["files"]}
        received = {p.name.casefold() for p in raw_dir.glob("*.nc") if p.is_file()}
        if expected != received:
            raise ValueError("输入目录与选中的文件清单不一致")
    started = datetime.now()
    clock = monotonic()
    folder.mkdir(parents=True, exist_ok=False)
    (folder / "views").mkdir()
    proc = folder / "processed_data"
    update(0, "读取原始观测", "检查 CL31 小时文件")

    def reading(i, n):
        update(round(i/n*27), "读取原始观测", f"{i} / {n} 个文件")

    obs, count, duplicates = prep.read_observations(raw_dir, reading)
    update(28, "构建观测窗口", f"原始时刻 {len(obs):,} 次")
    schedule, _ = prep.read_schedule()
    hits = prep.expand_hits(obs)
    idx, data = prep.build_windows(obs, hits, schedule)
    selected = choose(idx, chosen)
    data = data.loc[data.window_id.isin(selected.window_id)]
    prep.save_tables(prep.window_tables(obs, hits, selected, data), proc)
    times = selected.valid.dt.strftime(run.TIME_FMT).tolist()
    if not times:
        raise ValueError("运行窗口数不符合所选范围")
    ready = int(selected.is_valid.sum())
    update(33, "运行 ampycloud", f"达标 {ready} / {len(times)} 窗")
    rows = []
    defaults = run.ampycloud.dynamic.get_default_prms()

    def capture(info, tables, echo):
        rows.append(_view(folder, info, tables, echo, obs, raw_dir, defaults))

    def progress(i, n, info):
        label = info["ampycloud_metar"] or export.STATES.get(info["status"], "跳过")
        update(33 + round(56*i/n), "云层识别与回波诊断",
               f"{i} / {n} 窗　{info['valid']} UTC　{label}")

    # 明确传入窗口白名单。回波仅在 ampycloud 运行后参与诊断。
    frames = run.run_batch(times, processed=proc, raw_dir=raw_dir, progress=progress, capture=capture)
    update(90, "整理实验结果", "中文表与标准表")
    export.save_results(frames, folder, "console_" + chosen["mode"])
    for row, log in zip(rows, frames["run_log"].itertuples(), strict=True):
        for detail in (log.error, log.echo_error):
            if detail:
                row["issues"].append(detail)
    result = dict(id=folder.name, date=started.strftime("%Y-%m-%d %H:%M:%S"), source=source,
                  files=count, observations=len(obs), duplicates=duplicates,
                  scope=chosen, mode=MODES[chosen["mode"]], ready=ready, rows=rows,
                  offline=len(rows) <= OFFLINE_LIMIT)
    update(94, "生成交互图", "整理观测窗口与诊断视图")
    # 大任务始终逐窗加载。表格包不含原始廓线，不拷贝源文件。
    with ZipFile(folder / "结果表.zip", "w", compression=ZIP_DEFLATED, compresslevel=3) as z:
        for src in sorted(folder.glob("*/*.csv")):
            z.write(src, src.relative_to(folder))
        z.write(folder / "run_manifest.json", "run_manifest.json")
    result["seconds"] = round(monotonic()-clock, 2)
    if result["offline"]:
        (folder / OFFLINE_NAME).write_text(offline(folder, result), encoding="utf-8")
    update(99, "保存结果", "写入运行记录")
    # result.json 是完成标志，失败或取消的任务不会出现在运行记录中。
    tmp = folder / "result.tmp"
    tmp.write_text(dumps(result), encoding="utf-8")
    tmp.replace(folder / "result.json")
    return result
