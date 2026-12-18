"""回波诊断测试。所有真实窗口仅取本站索引和对应原始文件。"""

from statistics import median

import numpy as np
import pandas as pd
import pytest
from netCDF4 import Dataset

from experiments import backscatter as bs


@pytest.fixture(scope="module")
def index():
    return bs.observation_index()


def test_half_open_signed_medians():
    z = np.arange(10., 150., 20.)
    values = np.array([-6, -1, 1, 2, 100, 6, 120], dtype=float)
    res = bs.band_contrast(z, values, 70)
    assert (res["beta_below"], res["beta_above"], res["delta_beta"]) == (-1, 6, 7)
    assert bs.band_contrast(z, -values, 70)["delta_beta"] == -7
    assert bs.band_contrast(z, np.zeros_like(values), 70)["delta_beta"] == 0
    for h in [48, 114]:
        assert np.isnan(bs.band_contrast(z, values, h)["delta_beta"])
    values[4] = np.nan
    missing = bs.band_contrast(z, values, 70)
    assert missing["n_above"] == 2 and missing["status"] == "回波缺测"
    assert np.isnan(missing["delta_beta"])


def test_reference_palette():
    # 低值深蓝、高值深红。中间三点对应参考色条中 1/4、1/2、3/4 的位置。
    assert len(bs.PALETTE) == 557
    assert bs.PALETTE[::139] == ["#000f82", "#3b86f8", "#a5fa8a", "#ed8627", "#781605"]
    assert bs.COLOR_TICKS[0] < 0 < bs.COLOR_TICKS[-1]


@pytest.mark.parametrize("case,n_obs,n_hits", [
    (0, 60, 84), (1, 60, 41), (2, 60, 60), (3, 60, 0), (4, 19, 0),
])
def test_examples_against_raw(index, case, n_obs, n_hits):
    end, when, _, _ = bs.EXAMPLES[case]
    win = bs.load_window(end, index)
    assert win.beta.shape == (60, 385)
    assert len(win.hits) == n_hits and win.obs.valid_observation.sum() == n_obs
    assert win.ready == (case != 4)
    assert (win.beta < 0).any()
    assert win.obs.timestamp_utc.between(win.start, win.end, inclusive="right").all()
    if not n_hits:
        assert bs.summary(win, win.profile_index(when))["正增强占比（%）"] is None
    # 独立使用儒略日、不同单位的原始回波以及逐门区间筛选复核。
    for fname, block in win.obs.groupby("source_file"):
        path = bs.cfg.RAW_DIR / fname
        with Dataset(path.name, mode="r", memory=path.read_bytes()) as ds:
            secs = np.rint((ds["record"][:] - 2440587.5) * 86400).astype(int)
            z = np.round(ds["range"][:].data * 1000)
            raw = ds["beta_raw"][:].astype(float).filled(np.nan) * 1e-8
            cbh = ds["CBH"][:].astype(float).filled(np.nan) * 1000
        for i, obs in block.iterrows():
            pos, = np.flatnonzero(secs == obs.timestamp_utc.timestamp())
            np.testing.assert_allclose(win.beta[i], raw[pos], rtol=2e-7, atol=1e-13)
            for hit in win.hits.loc[win.hits["sample"] == i].itertuples():
                h = cbh[pos, hit.type-1]
                assert abs(hit.height_m-h) < .001
                below = raw[pos, (z >= h-60) & (z < h)]
                above = raw[pos, (z >= h) & (z < h+60)]
                assert hit.beta_below == pytest.approx(median(below), abs=1e-11)
                assert hit.beta_above == pytest.approx(median(above), abs=1e-11)
                assert hit.delta_beta == pytest.approx(median(above)-median(below), abs=2e-11)


def test_three_bases_at_one_instant(index):
    win = bs.load_window("2026-11-02 02:50", index)
    i = win.profile_index("02:47:45")
    selected = win.hits.loc[win.hits["sample"] == i]
    assert i == 55 and (win.hits.delta_beta > 0).sum() == 54
    np.testing.assert_allclose(selected.height_m, [448.056, 758.952, 1106.424])
    np.testing.assert_allclose(selected.delta_beta*1e6, [27.51, 1.18, 3.53], atol=.0001)
    with pytest.raises(ValueError, match="未精确匹配"):
        win.profile_index("02:47:46")


def test_boundaries_and_outages(index):
    across = bs.load_window("2026-11-02 00:20", index)
    assert len(across.obs) == 60 and across.obs.source_file.nunique() == 2
    a = bs.load_window("2026-11-12 12:20", index)
    b = bs.load_window("2026-11-12 12:50", index)
    assert a.seconds[-1] == 1800 and b.seconds[0] > 0
    low = bs.load_window("2026-11-01 05:50", index)
    assert low.hits.loc[low.hits.height_m < 50, "delta_beta"].isna().all()
    assert low.hits.height_m.min() < 50
    gap = bs.load_window("2026-11-02 16:50", index)
    assert not gap.ready and len(gap.obs) == 23
    assert gap.time_cells()[0][0] > 1100
    with pytest.raises(ValueError, match="无观测"):
        bs.load_window("2026-11-18 06:50", index)


def test_optional_join_uses_existing_layer_labels(index):
    # 仅用固定占位编号验证与上阶段四列接口的连接，不生成实际算法结果。
    data = pd.read_csv(bs.cfg.PROCESSED_DIR / "window_inputs_30min.csv")
    for end in ["2026-11-02 02:50", "2026-11-02 05:50"]:
        win = bs.load_window(end, index)
        example = data.loc[data.valid == end].copy()
        example["layer_id"] = 101
        out = bs.summarize_layers(win, example)
        if not len(win.hits):
            assert out.empty
            continue
        assert out.n_points.tolist() == out.n_usable.tolist() == [84]
        assert out.median_delta_beta.iloc[0] == pytest.approx(6.76e-6, abs=1e-11)
        assert out.positive_percent.iloc[0] == pytest.approx(100*54/84)
        with pytest.raises(ValueError):
            bs.summarize_layers(win, example.iloc[1:])
