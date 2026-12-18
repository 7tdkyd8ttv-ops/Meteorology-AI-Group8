"""检查 Northolt 输入。加 --build 保存清洗结果和 30 分钟窗口，不调用云层识别算法。"""

import argparse
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd
from netCDF4 import Dataset, chartostring

if __package__:
    from . import config as cfg
else:
    import config as cfg


HEIGHT_COLS = ["cbh1_ft", "cbh2_ft", "cbh3_ft"]
INPUT_COLS = ["ceilo", "dt", "height", "type"]
WINDOW = pd.Timedelta(seconds=cfg.WINDOW_SECONDS)


def open_ceilometer_file(path: Path) -> Dataset:
    """以只读模式打开小时文件，兼容 Windows 下的中文目录。"""
    encoding = "mbcs" if os.name == "nt" else "utf-8"
    try:
        return Dataset(str(path), mode="r", encoding=encoding)
    except (UnicodeError, FileNotFoundError):
        # 某些系统代码页无法表示目录名。由 Python 打开文件，绕开底层库的路径转换。
        return Dataset(path.name, mode="r", memory=path.read_bytes())


def _column(variable):
    """先转换到双精度，再将 NetCDF 缺测标志替换为空值。"""
    return np.ma.filled(variable[:].astype(np.float64), np.nan)


def read_hour(path: Path) -> pd.DataFrame:
    with open_ceilometer_file(path) as ds:
        time = ds["time"]
        if (ds.WMO_id != cfg.WMO_ID or ds.system.lower() != "cl31"
                or ds["CBH"].dimensions != ("time", "nbases")
                or ds["CBH"].shape != (time.size, 3) or time.size == 0
                or any(ds[k].units != "km" for k in ("CBH", "visibility", "highest_signal_detected"))):
            raise ValueError(f"站号、仪器、单位或维度异常，文件为 {path.name}")

        # 小时文件可能包含下一整点的观测，日期基准取自 time.units。
        if not time.units.startswith("hours since "):
            raise ValueError(f"无法解析 {path.name} 的时间单位 {time.units}")
        origin = pd.to_datetime(time.units.removeprefix("hours since "), utc=True)
        times = origin + pd.to_timedelta(np.rint(_column(time) * 3600), unit="s")
        julian_seconds = np.rint((_column(ds["record"]) - 2440587.5) * 86400)
        if times.hasnans or not times.equals(pd.to_datetime(julian_seconds, unit="s", utc=True)):
            raise ValueError(f"time 与 record 时间不一致，文件为 {path.name}")

        # 将原始 CBH 近似作为机场基准面以上高度。不加海拔差，不取整到百英尺。
        height = _column(ds["CBH"]) * 1000 / 0.3048
        height[height <= 0] = np.nan
        nearest_ft = np.rint(height)
        height = np.where(np.abs(height - nearest_ft) <= 0.05, nearest_ft, height)
        if (np.any(np.diff(np.isfinite(height).astype(int), axis=1) > 0)
                or np.any(np.diff(height, axis=1) <= 0)):
            raise ValueError(f"云底顺序异常，文件为 {path.name}")
        messages = chartostring(ds["messages"][:].filled(b""))
        frame = pd.DataFrame(height, columns=HEIGHT_COLS)
        frame.insert(0, "timestamp_utc", times)
        frame["visibility_km"] = _column(ds["visibility"]).round(6)
        frame["highest_signal_km"] = _column(ds["highest_signal_detected"]).round(6)
        frame["messages"] = np.char.strip(messages)
        frame["source_file"] = path.name
    return frame


def read_observations(raw_dir=None, progress=None):
    """读指定目录，不改动其他任务或命令行的输入设置。"""
    paths = sorted(p for p in Path(raw_dir or cfg.RAW_DIR).glob("*.nc") if p.is_file())
    if not paths:
        raise FileNotFoundError("输入数据目录下没有 NetCDF 文件")
    hours = []
    for i, path in enumerate(paths, 1):
        try:
            hours.append(read_hour(path))
        except (KeyError, AttributeError, OSError, IndexError, ValueError) as exc:
            raise ValueError(f"无法读取 {path.name}，请核对 Northolt CL31 小时文件。{exc}") from exc
        if progress:
            progress(i, len(paths))
    obs = pd.concat(hours, ignore_index=True)
    raw_count = len(obs)
    obs = obs.drop_duplicates(subset=obs.columns.drop("source_file"))
    obs = obs.sort_values("timestamp_utc", ignore_index=True)
    if obs["timestamp_utc"].duplicated().any():
        raise ValueError("同一仪器同一时刻有不一致的观测，请核对原文件")
    obs.insert(1, "ceilo", cfg.CEILO)
    obs["n_bases"] = obs[HEIGHT_COLS].notna().sum(axis=1)

    alarm = obs["messages"].str.contains("Light path obstruction (A)", regex=False)
    warning = obs["messages"].str.contains("Window contamination (W)", regex=False)
    issue = alarm | warning
    no_base = obs.n_bases == 0
    vv = no_base & ((obs.visibility_km > 0) | (obs.highest_signal_km > 0))
    obs["is_vv_candidate"] = vv
    obs["instrument_issue"] = issue
    obs["quality_flag"] = np.select(
        [vv & issue, issue, vv, no_base],
        ["VV_AND_INSTRUMENT", "INSTRUMENT_ISSUE", "VV_CANDIDATE", "NO_DETECTION"],
        default="CLOUD",
    )
    obs["valid_observation"] = ~(issue | vv)
    return obs, len(paths), raw_count - len(obs)


def expand_hits(obs: pd.DataFrame) -> pd.DataFrame:
    """多层分别成行。正常未检出保留一个空高度，异常和疑似 VV 不进入分母。"""
    valid = obs.loc[obs.valid_observation]
    heights = valid[HEIGHT_COLS].to_numpy()
    row, col = np.where(np.isfinite(heights))
    detected = valid.iloc[row][["timestamp_utc", "ceilo"]].copy()
    detected["height"] = heights[row, col]
    detected["type"] = col + 1
    empty = valid.loc[valid.n_bases == 0, ["timestamp_utc", "ceilo"]].copy()
    empty["height"] = np.nan
    empty["type"] = 0
    hits = pd.concat([detected, empty], ignore_index=True)
    return hits.sort_values(["timestamp_utc", "type"], ignore_index=True)


def read_schedule():
    """只按机场及实际 UTC 报文时次选择窗口，保留 AUTO 标识供交接使用。"""
    df = pd.read_csv(cfg.METAR_CSV, usecols=["station", "valid", "metar"])
    df["valid"] = pd.to_datetime(df.valid, format="%Y-%m-%d %H:%M", utc=True)
    month = df.loc[df.station.eq(cfg.STATION) & df.valid.dt.strftime("%Y-%m").eq(cfg.MONTH)]
    chosen = month.loc[month.valid.dt.minute.isin(cfg.REPORT_MINUTES)].copy()
    if chosen.empty or chosen.valid.duplicated().any():
        raise ValueError("常规报文时刻表为空或有重复")
    chosen["is_auto"] = chosen.metar.str.contains(r"\bAUTO\b", na=False)
    chosen = chosen.drop(columns="metar").sort_values("valid", ignore_index=True)
    chosen.insert(0, "window_id", cfg.STATION + "_" + chosen.valid.dt.strftime("%Y%m%d_%H%M"))
    chosen["window_start"] = chosen.valid - WINDOW
    chosen["window_end"] = chosen.valid
    return chosen, len(month)


def build_windows(obs: pd.DataFrame, hits: pd.DataFrame, schedule: pd.DataFrame):
    """在全月序列上切 (t-1800s, t]，按有效观测时刻判定窗口。"""
    idx = schedule.copy()
    if (idx.valid.diff().dropna() < WINDOW).any():
        raise ValueError("目标时次顺序错误或常规窗口存在重叠")
    times = pd.DatetimeIndex(obs.timestamp_utc)
    # 两次均用 right，左端点出窗、右端点入窗。
    lo = times.searchsorted(idx.window_start, side="right")
    hi = times.searchsorted(idx.window_end, side="right")
    idx["n_obs_raw"] = hi - lo
    valid = obs.valid_observation
    vv, issue = obs.is_vv_candidate, obs.instrument_issue
    counts = {
        "n_obs_valid": valid,
        "n_cloud_hits": obs.n_bases.where(valid, 0),
        "n_no_detection": valid & obs.n_bases.eq(0),
        "n_multi_base_obs": valid & obs.n_bases.ge(2),
        "n_triple_base_obs": valid & obs.n_bases.eq(3),
        "n_vv_candidate": vv,
        "n_instrument_issue": issue,
        "n_vv_and_issue": vv & issue,
        "n_invalid": issue & ~vv,
    }
    for name, values in counts.items():
        cumulative = np.r_[0, values.to_numpy(dtype=np.int64).cumsum()]
        idx[name] = cumulative[hi] - cumulative[lo]

    n = idx.n_obs_valid
    ready = n >= cfg.MIN_VALID_OBS
    idx["is_valid"] = ready
    idx["status"] = np.select([ready, n == 0], ["READY", "NO_OBSERVATION"],
                              default="INSUFFICIENT_DATA")
    idx["skip_reason"] = np.select(
        [ready, idx.n_obs_raw.eq(0), idx.n_obs_raw.lt(cfg.MIN_VALID_OBS)],
        ["", "NO_RAW_DATA", "RAW_SHORTAGE"], default="QC_SHORTAGE",
    )
    idx["n_input_rows"] = (idx.n_cloud_hits + idx.n_no_detection).where(ready, 0)

    # 只写达标窗口。按真实报文时刻切片，两个缺报时次不会被并入下一窗。
    kept = idx.loc[ready]
    hit_times = pd.DatetimeIndex(hits.timestamp_utc)
    a = hit_times.searchsorted(kept.window_start, side="right")
    b = hit_times.searchsorted(kept.window_end, side="right")
    if not np.array_equal(b - a, kept.n_input_rows.to_numpy()):
        raise ValueError("窗口命中行数与有效观测统计不一致")
    positions = np.concatenate([np.arange(i, j) for i, j in zip(a, b)]) if len(a) else []
    data = hits.iloc[positions].reset_index(drop=True)
    for field in ("valid", "station", "window_id"):
        data.insert(0, field, kept[field].repeat(b - a).reset_index(drop=True))
    data["dt"] = (data.timestamp_utc - data.valid).dt.total_seconds()
    data = data[["window_id", "station", "valid", "timestamp_utc", *INPUT_COLS]]

    actual = data.groupby("window_id").timestamp_utc.nunique()
    if (not data.dt.between(-cfg.WINDOW_SECONDS, 0, inclusive="right").all()
            or data.duplicated(["ceilo", "timestamp_utc", "type"]).any()
            or not np.array_equal(actual.reindex(kept.window_id), kept.n_obs_valid)):
        raise ValueError("发现窗口边界、重叠或有效时刻计数错误")
    return idx, data


def iter_window_inputs(folder: Path = cfg.PROCESSED_DIR):
    """逐窗返回 UTC 报文时间和严格四列的输入表，供下一阶段使用。"""
    data = pd.read_csv(
        folder / "window_inputs_30min.csv",
        usecols=["valid", *INPUT_COLS],
        dtype={"ceilo": "string", "dt": float, "height": float, "type": int},
    )
    for valid, group in data.groupby("valid", sort=False):
        yield pd.Timestamp(valid, tz="UTC"), group[INPUT_COLS].reset_index(drop=True)


def save_tables(tables: dict, output: Path) -> None:
    """先在临时目录写完并复读检查，再替换本阶段同名结果。"""
    output.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=output) as tmp:
        for name, frame in tables.items():
            export = frame.copy()
            for col in ("timestamp_utc", "valid", "window_start", "window_end"):
                if col in export:
                    fmt = "%Y-%m-%d %H:%M" if col == "valid" else "%Y-%m-%d %H:%M:%S"
                    export[col] = export[col].dt.strftime(fmt)
            export.to_csv(Path(tmp) / name, index=False, encoding="utf-8-sig")
        count = sum(1 for _ in iter_window_inputs(Path(tmp)))
        if count != len(tables["valid_windows_30min.csv"]):
            raise ValueError("写出后复读的有效窗口数量不一致")
        for name in tables:
            (Path(tmp) / name).replace(output / name)


def window_tables(obs, hits, idx, data):
    return {
        "ceilometer_observations.csv": obs,
        "ceilometer_hits.csv": hits,
        "metar_schedule.csv": idx,
        "valid_windows_30min.csv": idx.loc[idx.is_valid],
        "skipped_windows_30min.csv": idx.loc[~idx.is_valid],
        "window_inputs_30min.csv": data,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", action="store_true", help="保存预处理表和窗口输入")
    args = parser.parse_args()
    obs, file_count, duplicates = read_observations()
    schedule, n_reports = read_schedule()
    print(f"Northolt CL31 | {file_count} NetCDF files | {len(obs)} time steps | {duplicates} duplicates")
    print(f"{cfg.STATION} | {n_reports} reports | {len(schedule)} regular times")
    print(obs.quality_flag.value_counts().to_string())
    if not args.build:
        return
    hits = expand_hits(obs)
    idx, data = build_windows(obs, hits, schedule)
    ready = idx.loc[idx.is_valid]
    skipped = idx.loc[~idx.is_valid]
    save_tables(window_tables(obs, hits, idx, data), cfg.PROCESSED_DIR)
    print(f"Ready {len(ready)}/{len(idx)} | Skipped {len(skipped)}")
    print(skipped.skip_reason.value_counts().to_string())
    print(f"Prepared input: {ready.n_obs_valid.sum()} valid observations, {len(data)} rows")
    print(f"Saved to {cfg.PROCESSED_DIR}")


if __name__ == "__main__":
    main()
