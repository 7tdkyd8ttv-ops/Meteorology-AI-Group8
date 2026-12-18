"""Northolt 实验的输入路径与时间设置。"""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "输入数据"
METAR_CSV = ROOT / "METAR.csv"
PROCESSED_DIR = ROOT / "processed_data"

STATION = "EGWU"
WMO_ID = "03672"
CEILO = "Northolt_CL31"
MONTH = "2026-11"
REPORT_MINUTES = (20, 50)
WINDOW_SECONDS = 1800
MIN_VALID_OBS = 54  # 按不同观测时刻计数。同一时刻的多个云底只计一次。
