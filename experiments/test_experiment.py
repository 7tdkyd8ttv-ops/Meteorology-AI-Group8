"""第三阶段 B 的小样本测试，只允许预设的八个有效时刻进入原始算法。"""

import json

import numpy as np
import pandas as pd
import pytest

from experiments import export_results as export
from experiments import run_experiment as run


@pytest.fixture(scope="module")
def sample():
    allowed = set(run.SAMPLE_TIMES) - {"2026-11-08 22:20", "2026-11-18 06:50"}
    calls, steps = [], []
    original = run.ampycloud.run

    def guarded(data, geoloc, ref_dt):
        assert ref_dt in allowed
        assert list(data) == ["ceilo", "dt", "height", "type"]
        calls.append(ref_dt)
        return original(data, geoloc=geoloc, ref_dt=ref_dt)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(run.ampycloud, "run", guarded)
        result = run.run_batch(run.SAMPLE_TIMES, progress=lambda i, n, info: steps.append((i, n)))
    assert calls == sorted(allowed) and steps == [(i, 10) for i in range(1, 11)]
    assert run.ampycloud.dynamic.AMPYCLOUD_PRMS["MSA"] is None
    return result


def test_no_accidental_month():
    with pytest.raises(ValueError, match="未指定"):
        run.run_batch()
    with pytest.raises(ValueError, match="没有这些"):
        run.run_batch(["2026-11-09 07:20"])
    with pytest.raises(ValueError, match="互斥"):
        run.run_batch(run.SAMPLE_TIMES, full_month=True)


def test_skip_and_ncd(sample):
    s = sample["window_summary"].set_index("valid")
    assert s.loc["2026-11-02 05:50", "ampycloud_metar"] == "NCD"
    assert s.loc["2026-11-02 05:50", "status"] == "OK"
    assert s.loc["2026-11-06 05:20", "n_obs_valid"] == 54
    assert s.loc["2026-11-06 05:20", "status"] == "OK"
    assert s.loc["2026-11-08 22:20", "status"] == "INSUFFICIENT_DATA"
    assert s.loc["2026-11-18 06:50", "status"] == "NO_OBSERVATION"
    assert s.loc[s.status.ne("OK"), "ampycloud_metar"].eq("").all()
    assert s.loc["2026-11-02 00:20", "window_start"] == "2026-11-01 23:50:00"
    assert s.echo_status.ne("ERROR").all()


def test_reported_layers_and_gmm(sample):
    s = sample["window_summary"].set_index("valid")
    msg = sample["metar_generated"].set_index("valid")
    layers, groups = sample["cloud_layers"], sample["cloud_groups"]
    t = "2026-11-11 13:50"
    assert s.loc[t, ["n_slices", "n_groups", "n_layers", "n_reported_layers"]].tolist() == [2, 2, 3, 2]
    assert groups.loc[groups.valid == t, "ncomp"].tolist() == [1, 2]
    assert s.loc[t, "gmm_split"]
    assert layers.loc[layers.valid == t, "reported"].tolist() == [True, True, False]
    assert msg.loc[t, "metar_cloud"] == "BKN016 SCT049"
    assert msg.loc[t, ["skyl1", "skyl2", "skyl3"]].tolist() == [1600, 4900, "M"]
    assert msg.loc["2026-11-02 05:50", "skyc1"] == "NCD"
    assert not s.loc["2026-11-01 21:50", "gmm_executed"]
    assert s.loc["2026-11-01 21:50", "ampycloud_metar"] == "FEW026 SCT033"
    assert msg.loc["2026-11-02 11:50", "metar_cloud"] == "BKN016 SCT025"
    for t, row in s[s.status == "OK"].iterrows():
        chosen = layers[(layers.valid == t) & layers.reported]
        assert (" ".join(chosen.code) or "NCD") == row.ampycloud_metar
        assert len(chosen) == row.n_reported_layers <= 3


def test_independent_recount(sample):
    points = sample["point_assignments"]
    assert len(points) == 574 and points.delta_beta.notna().sum() == 484
    assert points.loc[points.type == 0, "delta_beta"].isna().all()
    assert not points.duplicated(["window_id", "timestamp_utc", "type"]).any()
    assert points.dt.between(-1800, 0, inclusive="right").all()
    for r in sample["cloud_layers"].itertuples():
        window = points.loc[points.window_id == r.window_id]
        group = window.loc[window.layer_id == r.cluster_id]
        assert len(group) == r.n_height_points == r.n_usable
        assert r.n_hits == group.dt.nunique()
        assert r.coverage_percent == pytest.approx(100 * r.n_hits / window.dt.nunique())
        assert r.height_base_ft == pytest.approx(np.percentile(group.height_ft, 5))
        assert r.height_base_m == pytest.approx(r.height_base_ft * .3048)
        assert r.mean_delta_beta == pytest.approx(group.delta_beta.mean())
        assert r.median_delta_beta == pytest.approx(group.delta_beta.median())
        assert r.positive_percent == pytest.approx((group.delta_beta > 0).mean()*100)


def test_stage_a_alignment(sample):
    points = sample["point_assignments"]
    seen = 0
    for end, *_ in run.bs.EXAMPLES:
        key = "EGWU_" + pd.Timestamp(end).strftime("%Y%m%d_%H%M")
        path = run.bs.RESULTS / key / "hit_contrast.csv"
        if not path.is_file():
            pytest.skip("本地尚未导出第三阶段 A 的 CSV 样例")
        prior = pd.read_csv(path)
        new = points.loc[(points.valid == end) & (points.type > 0)]
        assert len(prior) == len(new)
        if prior.empty:
            continue
        assert prior.type.tolist() == new.type.tolist()
        assert prior.timestamp_utc.tolist() == new.timestamp_utc.dt.strftime(run.bs.TIME_FMT).tolist()
        for field in ["height_ft", "beta_below", "beta_above", "delta_beta"]:
            np.testing.assert_allclose(prior[field], new[field], atol=1e-13, rtol=1e-9)
        seen += len(prior)
    assert seen == 185


def test_exports_including_skip_only(tmp_path, sample):
    export.save_results(sample, tmp_path, "examples")
    assert json.loads((tmp_path / "run_manifest.json").read_text(encoding="utf-8"))["windows"] == 10
    for name, df in sample.items():
        en = pd.read_csv(tmp_path / "standard" / f"{name}.csv")
        zh = pd.read_csv(tmp_path / "中文结果" / f"{export.NAMES[name]}.csv")
        assert len(en) == len(zh) == len(df)
        assert list(zh) == [export.ZH[c] for c in en]
        assert not any(c == "Unnamed: 0" for c in en)
    empty = run.run_batch(["2026-11-18 06:50"])
    export.save_results(empty, tmp_path, "selected")
    assert pd.read_csv(tmp_path / "standard/cloud_layers.csv").empty
    assert len(pd.read_csv(tmp_path / "standard/metar_generated.csv")) == 1


def test_error_isolation(monkeypatch, tmp_path):
    original = run.ampycloud.run

    def controlled_failure(**kwargs):
        if kwargs["ref_dt"] == "2026-11-01 00:50":
            raise ValueError("模拟单窗口异常")
        return original(**kwargs)

    monkeypatch.setattr(run.ampycloud, "run", controlled_failure)
    output = run.run_batch(["2026-11-01 00:50", "2026-11-01 21:50"], raw_dir=tmp_path)
    log = output["run_log"]
    assert log.status.tolist() == ["ERROR", "OK"]
    assert log.echo_status.tolist() == ["SKIPPED", "ERROR"]
    assert output["metar_generated"].metar_cloud.tolist() == ["", "FEW026 SCT033"]
    assert output["cloud_layers"].median_delta_beta.isna().all()
    export.save_results(output, tmp_path, "selected")
