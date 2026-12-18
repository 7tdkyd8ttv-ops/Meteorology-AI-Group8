"""统一输出标准字段和面向课堂的中文表。数值来自同一次计算。"""

import json
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory

import ampycloud
import pandas as pd

if __package__:
    from . import config as cfg
else:
    import config as cfg


KEY = ["window_id", "station", "valid"]
METRICS = [
    "cluster_id", "n_height_points", "n_hits", "coverage_percent", "okta",
    "height_base_ft", "height_base_m", "height_mean_ft", "height_std_ft",
    "height_min_ft", "height_max_ft", "thickness_ft", "fluffiness_ft",
    "cloud_code", "code", "significant",
]
SCHEMAS = {
    "window_summary": KEY + [
        "window_start", "window_end", "is_auto", "n_obs_raw", "n_obs_valid",
        "n_cloud_hits", "n_no_detection", "n_vv_candidate", "n_invalid", "n_instrument_issue",
        "n_vv_and_issue", "n_input_rows", "n_slices", "n_groups", "n_layers",
        "n_reported_layers", "gmm_executed", "gmm_split", "max_ncomp", "ampycloud_metar",
        "n_echo_usable", "echo_status", "status", "skip_reason",
    ],
    "cloud_layers": KEY + ["layer_index", "group_id"] + METRICS + [
        "reported", "report_index", "n_usable", "mean_delta_beta", "median_delta_beta",
        "positive_percent",
    ],
    "metar_generated": KEY + ["metar_cloud", "skyc1", "skyc2", "skyc3", "skyc4",
                              "skyl1", "skyl2", "skyl3", "skyl4", "status"],
    "cloud_groups": KEY + ["group_index"] + METRICS + ["ncomp", "gmm_skip_reason"],
    "cloud_slices": KEY + ["slice_index"] + METRICS + ["isolated"],
    "point_assignments": KEY + ["timestamp_utc", "ceilo", "dt", "type", "height_ft", "height_m",
                                "slice_id", "group_id", "layer_id", "beta_below", "beta_above",
                                "delta_beta", "contrast_status"],
    "run_log": KEY + ["status", "skip_reason", "elapsed_s", "warnings", "error",
                      "echo_status", "echo_error"],
}
NAMES = {
    "window_summary": "观测窗口汇总", "metar_generated": "自动生成气象云组",
    "cloud_layers": "云层识别详细结果", "cloud_groups": "云层分组结果",
    "cloud_slices": "云层切片结果", "point_assignments": "逐点归属与回波",
    "run_log": "算法运行记录",
}
UNIT = "（10⁻⁶ m⁻¹ sr⁻¹）"
ECHO_COLS = ["beta_below", "beta_above", "delta_beta", "mean_delta_beta", "median_delta_beta"]
ZH = {
    "window_id": "窗口编号", "station": "机场编号", "valid": "报文时刻（UTC）",
    "is_auto": "参考报文含AUTO", "window_start": "起点（UTC，左开）",
    "window_end": "终点（UTC，右闭）", "n_obs_raw": "原始观测次数",
    "n_obs_valid": "有效观测次数", "n_cloud_hits": "云底探测点数", "n_no_detection": "正常未检出次数",
    "n_vv_candidate": "疑似垂直能见度次数", "n_invalid": "其他异常次数", "n_instrument_issue": "仪器异常次数",
    "n_vv_and_issue": "疑似垂直能见度与仪器异常重叠次数", "n_input_rows": "输入行数",
    "n_slices": "切片数", "n_groups": "分组数", "n_layers": "候选层数", "n_reported_layers": "入报层数",
    "gmm_executed": "执行高斯混合模型", "gmm_split": "发生模型拆层", "max_ncomp": "最大分量数",
    "ampycloud_metar": "算法云组", "metar_cloud": "算法云组", "n_echo_usable": "可计算增强量点数",
    "echo_status": "回波诊断状态", "status": "算法状态", "skip_reason": "跳过原因",
    "layer_index": "候选层序号", "slice_index": "切片序号", "group_index": "分组序号",
    "cluster_id": "聚类编号", "n_height_points": "原始高度点数", "n_hits": "去重命中次数",
    "coverage_percent": "天空覆盖率（%）", "okta": "云量（八分量）", "height_base_ft": "云底高度（ft）",
    "height_base_m": "云底高度（m）", "height_mean_ft": "平均高度（ft）",
    "height_std_ft": "高度标准差（ft）", "height_min_ft": "最低高度（ft）", "height_max_ft": "最高高度（ft）",
    "thickness_ft": "高度跨度（ft）", "fluffiness_ft": "云底起伏程度（ft）", "cloud_code": "云量类别",
    "code": "内部编码", "significant": "符合报告规则", "reported": "实际入报", "report_index": "入报层序号",
    "n_usable": "可计算增强量点数", "mean_delta_beta": "平均增强量"+UNIT,
    "median_delta_beta": "增强量中位数"+UNIT, "positive_percent": "正增强点比例（%）",
    "ncomp": "模型分量数（−1为跳过）", "gmm_skip_reason": "模型跳过原因", "isolated": "孤立切片",
    "timestamp_utc": "观测时刻（UTC）", "ceilo": "仪器编号", "dt": "相对时间（s）",
    "type": "探测顺序（0为未检出）", "height_ft": "探测高度（ft）", "height_m": "探测高度（m）",
    "slice_id": "切片编号", "group_id": "分组编号", "layer_id": "候选层编号",
    "beta_below": "下方中位数"+UNIT, "beta_above": "上方中位数"+UNIT, "delta_beta": "增强量Δβ"+UNIT,
    "contrast_status": "增强量状态", "elapsed_s": "耗时（秒）", "warnings": "警告",
    "error": "算法异常详情", "echo_error": "回波诊断异常详情",
}
for j in range(1, 5):
    ZH[f"skyc{j}"] = f"第{j}报告层云量"
    ZH[f"skyl{j}"] = f"第{j}报告层编码高度（ft）"

STATES = {
    "OK": "成功", "ERROR": "异常", "INSUFFICIENT_DATA": "有效观测不足", "NO_OBSERVATION": "无有效观测",
    "SKIPPED": "跳过", "NO_HITS": "无云底点", "QC_SHORTAGE": "质量控制后不足54次",
    "RAW_SHORTAGE": "原始采样不足54次", "NO_RAW_DATA": "无原始观测",
    "LOW_OKTA": "不足2个八分量", "FEW_POINTS": "少于30个高度点", "ONE_HEIGHT": "仅一个高度值",
}
AMOUNTS = {"FEW": "少云", "SCT": "疏云", "BKN": "多云", "OVC": "满天云",
           "NCD": "零八分量", "NSC": "无显著云", "M": "—"}


def make_frames(records):
    frames = {}
    for name, columns in SCHEMAS.items():
        df = pd.DataFrame(records[name], columns=columns)
        for col in columns:
            if col.startswith("n_") or col in ["report_index", "max_ncomp", "ncomp"]:
                df[col] = df[col].astype("Int64")
        frames[name] = df
    return frames


def chinese(df):
    df = df.copy()
    for col in df.columns:
        if col in ECHO_COLS:
            df[col] = (pd.to_numeric(df[col])*1e6).round(4)
        elif col in ("coverage_percent", "positive_percent"):
            df[col] = df[col].round(2)
        elif col in ("status", "echo_status", "skip_reason", "gmm_skip_reason"):
            df[col] = df[col].map(lambda v: "、".join(STATES.get(x, x) for x in v.split("|")))
        elif col in ("gmm_executed", "gmm_split", "isolated", "significant", "reported", "is_auto"):
            df[col] = df[col].map({True: "是", False: "否"})
        elif col == "cloud_code":
            df[col] = df[col].map(AMOUNTS)
        elif col.startswith("skyc"):
            df[col] = df[col].map({**AMOUNTS, "NCD": "未探测到云"})
        elif col.startswith("skyl"):
            df[col] = df[col].replace("M", "—")
    return df.rename(columns=ZH)


def save_results(frames, folder: Path, scope: str):
    """即使全部时刻均跳过，也写出固定表头，避免沿用上一次的结果。"""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    meta = frames["window_summary"]
    manifest = {
        "scope": scope, "station": cfg.STATION, "timezone": "UTC",
        "window_seconds": cfg.WINDOW_SECONDS, "minimum_observations": cfg.MIN_VALID_OBS,
        "windows": len(meta), "status_counts": meta.status.value_counts().to_dict(),
        "echo_status_counts": meta.echo_status.value_counts().to_dict(),
        "versions": {k: version(k) for k in ["ampycloud", "numpy", "pandas", "scipy",
                                             "scikit-learn", "statsmodels", "netCDF4"]},
        "ampycloud_defaults": ampycloud.dynamic.get_default_prms(),
    }
    with TemporaryDirectory(dir=folder) as tmp:
        stage = Path(tmp)
        for subdir in ("standard", "中文结果"):
            (stage / subdir).mkdir()
            (folder / subdir).mkdir(exist_ok=True)
        for name, df in frames.items():
            for path, table in [(stage / "standard" / f"{name}.csv", df),
                                (stage / "中文结果" / f"{NAMES[name]}.csv", chinese(df))]:
                table.to_csv(path, index=False, encoding="utf-8-sig", float_format="%.12g",
                             date_format="%Y-%m-%d %H:%M:%S")
        (stage / "run_manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        for path in stage.glob("*/*.csv"):
            path.replace(folder / path.relative_to(stage))
        (stage / "run_manifest.json").replace(folder / "run_manifest.json")
