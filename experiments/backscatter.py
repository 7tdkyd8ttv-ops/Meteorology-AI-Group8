"""CL31 回波辅助诊断。只读第二阶段索引和原始 NetCDF，按窗口取样。"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
from pathlib import Path

import numpy as np
import pandas as pd

if __package__:
    from . import config as cfg
    from .prepare_data import HEIGHT_COLS, open_ceilometer_file
else:
    import config as cfg
    from prepare_data import HEIGHT_COLS, open_ceilometer_file


WINDOW = pd.Timedelta(seconds=cfg.WINDOW_SECONDS)
HALF_BAND_M = 60
GATE_M = 20
PER_SIDE = HALF_BAND_M // GATE_M
UNIT = "10⁻⁶ m⁻¹ sr⁻¹"
TIME_FMT = "%Y-%m-%d %H:%M:%S"
FIGURES = cfg.ROOT / "figures" / "07_backscatter"
RESULTS = cfg.ROOT / "results" / "backscatter"
# 时刻均为 UTC。这里指定的是廓线时刻，不对增强量作正值筛选。
EXAMPLES = (
    ("2026-11-02 02:50", "02:47:45", "多层云底", 1400),
    ("2026-11-01 21:50", "21:39:15", "间歇探测", 1400),
    ("2026-11-01 00:50", None, "低云底", 600),
    ("2026-11-02 05:50", None, "未检出云底", 1400),
    ("2026-11-08 22:20", "22:07:36", "异常观测", 1000),
)
QC = {
    "CLOUD": "检出云底", "NO_DETECTION": "正常未检出",
    "VV_CANDIDATE": "疑似垂直能见度", "INSTRUMENT_ISSUE": "仪器异常",
    "VV_AND_INSTRUMENT": "疑似垂直能见度及仪器异常",
}
# 用户提供的竖向色条去掉边框和刻度，按从底到顶的顺序保存 557 个 RGB 值。
# 色域和刻度以 10⁻⁶ m⁻¹ sr⁻¹ 为单位。变换仅作用于显示。
SOFT = 3.0
COLOR_TICKS = [-20, -5, 0, 2, 6, 15, 36, 75, 150]
PALETTE = Path(__file__).with_name("backscatter_colors.txt").read_text(encoding="ascii").splitlines()


def utc(value) -> pd.Timestamp:
    return pd.to_datetime(value, utc=True)


def observation_index(folder: Path = cfg.PROCESSED_DIR) -> pd.DataFrame:
    cols = ["timestamp_utc", "ceilo", *HEIGHT_COLS, "valid_observation",
            "source_file", "quality_flag", "visibility_km", "highest_signal_km"]
    frame = pd.read_csv(folder / "ceilometer_observations.csv", usecols=cols)
    frame["timestamp_utc"] = utc(frame.timestamp_utc)
    if (frame.timestamp_utc.duplicated().any() or not frame.ceilo.eq(cfg.CEILO).all()
            or not frame.quality_flag.isin(QC).all()):
        raise ValueError("观测索引存在重复时刻、未知仪器或未知质量标记")
    return frame.sort_values("timestamp_utc", ignore_index=True)


def _numeric(variable, key=slice(None)):
    a = np.ma.filled(variable[key].astype(np.float64), np.nan)
    return np.where(np.isfinite(a), a, np.nan)


def _load_part(frame: pd.DataFrame, path: Path):
    """以真实 UTC 时刻匹配源文件，禁止用整点或相邻观测代替缺测。"""
    with open_ceilometer_file(path) as ds:
        time, ranges, echo = ds["time"], ds["range"], ds["beta"]
        if (ds.WMO_id != cfg.WMO_ID or ds.system.lower() != "cl31"
                or echo.dimensions != ("time", "range") or echo.units != "m-1 sr-1"
                or ranges.units != "km" or not time.units.startswith("hours since ")):
            raise ValueError(f"{path.name} 的仪器、维度或单位不匹配")
        origin = utc(time.units.removeprefix("hours since "))
        times = origin + pd.to_timedelta(np.rint(_numeric(time) * 3600), unit="s")
        ids = times.get_indexer(frame.timestamp_utc)
        if (ids < 0).any():
            raise ValueError(f"{path.name} 与预处理时间不匹配，请检查原始目录")
        cbh = _numeric(ds["CBH"], ids) * 1000
        cbh[cbh <= 0] = np.nan
        if not np.allclose(cbh, frame[HEIGHT_COLS].to_numpy() * .3048,
                           rtol=0, atol=.016, equal_nan=True):
            raise ValueError(f"{path.name} 云底与预处理结果不一致")
        # 本站倾角 0–1°，用距离门中心近似垂直高度，同 CBH 均不加地面海拔差。
        z = np.round(_numeric(ranges) * 1000, 3)
        if len(z) != 385 or z[0] != 10 or not np.all(np.diff(z) == GATE_M):
            raise ValueError(f"{path.name} 的距离门与本站 CL31 配置不符")
        aux = {key: _numeric(ds[key], ids) for key in
               ("tilt", "window_tau", "pulse_energy", "background")}
        return z, _numeric(echo, ids), aux


def band_contrast(z_m, beta, h_m):
    """按距离门中心取 [h−60,h) 和 [h,h+60)。输入和输出均为原始 SI 单位。"""
    z = np.asarray(z_m)
    vals = np.ma.asarray(beta, dtype=float).filled(np.nan)
    if z.shape != vals.shape or z.ndim != 1 or not np.isfinite(h_m):
        raise ValueError("廓线、高度坐标与云底高度不匹配")
    lo, mid, hi = np.searchsorted(z, [h_m-HALF_BAND_M, h_m, h_m+HALF_BAND_M])
    sides = (vals[lo:mid], vals[mid:hi])
    medians = []
    counts = []
    for side in sides:
        finite = side[np.isfinite(side)]
        counts.append(len(finite))
        medians.append(float(np.median(finite)) if len(finite) == len(side) == PER_SIDE else np.nan)
    below, above = medians
    status = "可计算"
    if any(len(side) != PER_SIDE for side in sides):
        status = "距离门不足"
    elif min(counts) < PER_SIDE:
        status = "回波缺测"
    return dict(n_below=counts[0], n_above=counts[1], beta_below=below,
                beta_above=above, delta_beta=above-below, status=status)


@dataclass
class EchoWindow:
    end: pd.Timestamp
    obs: pd.DataFrame
    z_m: np.ndarray
    beta: np.ndarray
    hits: pd.DataFrame

    @property
    def start(self):
        return self.end - WINDOW

    @property
    def key(self):
        return f"{cfg.STATION}_{self.end:%Y%m%d_%H%M}"

    @property
    def seconds(self):
        return (self.obs.timestamp_utc - self.start).dt.total_seconds().to_numpy()

    @property
    def ready(self):
        return self.obs.valid_observation.sum() >= cfg.MIN_VALID_OBS

    def profile_index(self, when=None) -> int:
        """优先在有效观测中选点数最多、最靠近中点的时刻。指定时间须精确命中。"""
        if when is None:
            n = self.obs[HEIGHT_COLS].notna().sum(axis=1).to_numpy()
            return int(np.lexsort((abs(self.seconds - cfg.WINDOW_SECONDS / 2),
                                   -n, ~self.obs.valid_observation.to_numpy()))[0])
        if isinstance(when, str) and len(when) == 8:
            match = self.obs.timestamp_utc.dt.strftime("%H:%M:%S").eq(when)
        else:
            match = self.obs.timestamp_utc.eq(utc(when))
        if match.sum() != 1:
            raise ValueError(f"{when} 未精确匹配窗口中的观测，请指定实际 UTC 时分秒")
        return int(np.flatnonzero(match)[0])

    def time_cells(self):
        """按相邻采样中点画格子，明显的缺口不延伸着色。"""
        t = self.seconds
        d = np.diff(t)
        half = np.where(d <= 45, d / 2, 15)
        return np.maximum(0, t-np.r_[15, half]), np.minimum(cfg.WINDOW_SECONDS, t+np.r_[half, 15])


def load_window(end, index=None, raw_dir: Path = cfg.RAW_DIR) -> EchoWindow:
    end = utc(end)
    if end != end.floor("min"):
        raise ValueError("窗口结束时间应精确到分钟")
    if index is None:
        index = observation_index()
    part = index.loc[index.timestamp_utc.between(end-WINDOW, end, inclusive="right")]
    if part.empty:
        raise ValueError(f"{end} 前 30 分钟无观测，无法绘制廓线")
    obs = part.sort_values("timestamp_utc", ignore_index=True).copy()
    if obs.timestamp_utc.duplicated().any():
        raise ValueError("窗口内存在重复观测时刻")
    beta = np.full((len(obs), 385), np.nan)
    for name, block in obs.groupby("source_file", sort=False, dropna=False):
        if not isinstance(name, str) or Path(name).name != name or not name.endswith(".nc"):
            raise ValueError("原始文件名无效")
        z, b, aux = _load_part(block, Path(raw_dir) / name)
        beta[block.index] = b
        for k, v in aux.items():
            obs.loc[block.index, k] = v

    # type 是该时刻的探测顺序，不能当成整个窗口的物理层号。
    rows = []
    for i, item in obs.iterrows():
        if not item.valid_observation:
            continue
        for typ, col in enumerate(HEIGHT_COLS, start=1):
            if pd.isna(item[col]):
                continue
            h = float(item[col]) * .3048
            rows.append(dict(sample=i, timestamp_utc=item.timestamp_utc,
                             ceilo=item.ceilo, type=typ, height_ft=item[col],
                             height_m=h, **band_contrast(z, beta[i], h)))
    hits = pd.DataFrame(rows, columns=[
        "sample", "timestamp_utc", "ceilo", "type", "height_ft", "height_m",
        "n_below", "n_above", "beta_below", "beta_above", "delta_beta", "status",
    ]).astype({"sample": int, "type": int, "height_m": float, "height_ft": float, "beta_below": float,
               "beta_above": float, "delta_beta": float})
    return EchoWindow(end, obs, z, beta, hits)


def summary(win: EchoWindow, selected: int):
    d = win.hits.delta_beta.dropna()
    return {
        "窗口编号": win.key, "开始时间（UTC，左开）": win.start.strftime(TIME_FMT),
        "结束时间（UTC，右闭）": win.end.strftime(TIME_FMT),
        "窗口状态": "达标" if win.ready else "未达标，仅展示",
        "原始观测次数": len(win.obs), "有效观测次数": int(win.obs.valid_observation.sum()),
        "云底探测点数": len(win.hits), "可计算增强量点数": len(d),
        "正增强点数": int((d > 0).sum()),
        "正增强占比（%）": round(100 * (d > 0).mean(), 2) if len(d) else None,
        f"增强量中位数（{UNIT}）": round(d.median()*1e6, 4) if len(d) else None,
        "选中时刻（UTC）": win.obs.timestamp_utc.iloc[selected].strftime(TIME_FMT),
    }


def summarize_layers(win: EchoWindow, assigned: pd.DataFrame) -> pd.DataFrame:
    """按后续算法返回的 layer_id 归并本窗口探测点，不推断层号，也不改变分组。"""
    keys = ["ceilo", "dt", "type"]
    hits = win.hits.copy()
    hits["dt"] = win.seconds[hits["sample"].to_numpy()] - cfg.WINDOW_SECONDS
    cloud = assigned.loc[assigned["type"] > 0, [*keys, "height", "layer_id"]]
    joined = hits.merge(cloud, on=keys, how="outer", validate="one_to_one", indicator=True)
    if (not joined["_merge"].eq("both").all()
            or not np.allclose(joined.height, joined.height_ft, atol=.05, rtol=0)):
        raise ValueError("请传入同一窗口、相同高度基准的逐点分层结果")
    grouped = joined.loc[joined.layer_id >= 0].groupby("layer_id")["delta_beta"]
    return grouped.agg(
        n_points="size", n_usable="count", mean_delta_beta="mean", median_delta_beta="median",
        positive_percent=lambda s: (s.dropna() > 0).mean() * 100,
    ).reset_index()


def write_tables(win: EchoWindow, selected: int, folder: Path):
    folder.mkdir(parents=True, exist_ok=True)
    def save(df, name):
        df.to_csv(folder / name, index=False, encoding="utf-8-sig",
                  date_format=TIME_FMT, float_format="%.10g")

    hits = win.hits.drop(columns="sample").copy()
    for key in ["beta_below", "beta_above", "delta_beta"]:
        hits[key] = (hits[key] * 1e6).round(4)
    hits.insert(0, "窗口编号", win.key)
    hits.columns = ["窗口编号", "观测时间（UTC）", "仪器编号", "探测顺序", "云底高度（ft）",
                    "云底高度（m）", "下方有效门数", "上方有效门数", f"下方中位数（{UNIT}）",
                    f"上方中位数（{UNIT}）", f"增强量Δβ（{UNIT}）", "计算状态"]
    save(hits, "云底回波增强量.csv")
    # 保留标准字段，方便后续按 timestamp_utc + ceilo + type 连接 layer_id。
    save(win.hits.drop(columns="sample").assign(window_id=win.key), "hit_contrast.csv")
    row = win.obs.iloc[selected]
    prof = pd.DataFrame({"观测时间（UTC）": row.timestamp_utc, "门中心高度（m）": win.z_m,
                         f"衰减后向散射系数（{UNIT}）": (win.beta[selected]*1e6).round(4)})
    for hit in win.hits.loc[win.hits["sample"] == selected].itertuples():
        offset = win.z_m - hit.height_m
        prof[f"第{hit.type}云底取样带"] = np.select(
            [(-HALF_BAND_M <= offset) & (offset < 0), (0 <= offset) & (offset < HALF_BAND_M)],
            ["下方", "上方"], default="")
    save(prof, "选定时刻垂直廓线.csv")
    status = win.obs[["timestamp_utc", "quality_flag", "window_tau", "pulse_energy",
                      "background", "tilt", "visibility_km", "highest_signal_km", "source_file"]].copy()
    status["quality_flag"] = status.quality_flag.map(QC)
    status.columns = ["观测时间（UTC）", "观测状态", "窗口透过率（%）", "脉冲能量（%）",
                      "背景光（mV）", "倾角（度）", "能见度（km）", "最高信号高度（km）", "来源文件"]
    save(status, "观测状态.csv")


def payload(win, selected, label, top):
    def pack(x, digits):
        arr = np.asarray(x, dtype=float)
        return np.where(np.isfinite(arr), np.round(arr, digits).astype(object), None).tolist()

    points = [[] for _ in range(len(win.obs))]
    for r in win.hits.itertuples():
        points[r.sample].append([r.type, round(r.height_m, 4), r.height_ft,
                                 *pack(np.array([r.beta_below, r.beta_above, r.delta_beta])*1e6, 5),
                                 r.status])
    return dict(label=label, id=win.key, top=top, ready=bool(win.ready),
                start=win.start.strftime(TIME_FMT), end=win.end.strftime(TIME_FMT),
                selected=selected, seconds=win.seconds.tolist(),
                cells=[arr.tolist() for arr in win.time_cells()],
                z=win.z_m.tolist(), beta=pack(win.beta * 1e6, 5), hits=points,
                qc=win.obs.quality_flag.tolist(),
                aux=pack(win.obs[["window_tau", "pulse_energy", "background", "tilt"]], 2))


def view_bundle(cases):
    return dict(cases=cases, palette=PALETTE, ticks=COLOR_TICKS, soft=SOFT, width=HALF_BAND_M,
                qc=QC, duration=cfg.WINDOW_SECONDS)


def write_view(cases, path):
    template = Path(__file__).with_name("backscatter_view.html").read_text(encoding="utf-8")
    bundle = view_bundle(cases)
    text = json.dumps(bundle, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    path.write_text(template.replace("__CL31_DATA__", text.replace("<", "\\u003c")), encoding="utf-8")


def main():
    if __package__:
        from .backscatter_plot import render
    else:
        from backscatter_plot import render
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--examples", action="store_true", help="生成五个课堂样例")
    mode.add_argument("--end", help="单窗口 UTC 结束时间，格式为 YYYY-MM-DD HH:MM")
    cli.add_argument("--profile", help="精确 UTC 时刻 HH:MM:SS，默认取靠近中心的多探测点时刻")
    cli.add_argument("--top", type=int, help="图中最高显示高度（米），默认按云底范围设置")
    args = cli.parse_args()
    if args.examples and (args.profile or args.top is not None):
        cli.error("--profile 和 --top 仅用于单窗口")
    if args.top is not None and not 200 <= args.top <= 7700:
        cli.error("显示上限应在 200～7700 米之间")
    cases = EXAMPLES if args.examples else [(args.end, args.profile, "选定窗口", args.top)]
    index, items, summaries = observation_index(), [], []
    for end, when, label, top in cases:
        try:
            win = load_window(end, index)
            selected = win.profile_index(when)
        except (ValueError, FileNotFoundError) as exc:
            cli.error(str(exc))
        hmax = win.hits.height_m.max() if len(win.hits) else 1100
        top = top or min(7700, max(600, 200 * int(np.ceil((hmax + 160) / 200))))
        name = win.key if args.examples else "custom/" + win.key
        fig_dir, data_dir = FIGURES / name, RESULTS / name
        write_tables(win, selected, data_dir)
        render(win, selected, top, fig_dir)
        items.append(payload(win, selected, label, top))
        summaries.append(summary(win, selected))
        print(win.key, label, "观测次数", len(win.obs), "云底点数", len(win.hits),
              "选中", win.obs.timestamp_utc.iloc[selected].strftime("%H:%M:%S"))

    dst = FIGURES if args.examples else fig_dir
    out = RESULTS if args.examples else data_dir
    pd.DataFrame(summaries).to_csv(out / "窗口诊断汇总.csv", index=False,
                                    encoding="utf-8-sig", float_format="%.10g")
    write_view(items, dst / "回波与云底联动.html")
    print("图件及离线展示", dst)
    print("诊断明细", out)


if __name__ == "__main__":
    main()
