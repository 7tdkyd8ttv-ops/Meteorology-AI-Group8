"""用官方模拟观测检查 ampycloud v2.0.0 和论文图 2 的诊断图输出。"""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import ampycloud
from ampycloud.plots import diagnostic
from ampycloud.utils.mocker import canonical_demo_data
from threadpoolctl import threadpool_limits


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "figures" / "01_official_demo" / "ampycloud_figure2"


def main() -> None:
    if ampycloud.__version__ != "2.0.0":
        raise RuntimeError(f"需要 ampycloud 2.0.0，当前为 {ampycloud.__version__}")

    # 仅此模拟案例使用论文图 2 的 MSA。传入局部参数，避免更改全局默认值。
    with threadpool_limits(limits=1):
        chunk = ampycloud.run(
            canonical_demo_data(), prms={"MSA": 10_000}, geoloc="Mock data"
        )

    observed = (
        len(chunk.ceilos), chunk.max_hits_per_layer,
        chunk.n_slices, chunk.n_groups, chunk.n_layers, chunk.metar_msg(),
    )
    expected = (4, 240, 4, 3, 4, "FEW008 SCT018 OVC039")
    if observed != expected:
        raise RuntimeError(f"模拟案例与论文图 2 不一致。预期 {expected}，实际 {observed}")

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with matplotlib.rc_context({"savefig.dpi": 300, "savefig.bbox": "tight"}):
        diagnostic(
            chunk, upto="layers", show=False,
            save_stem=str(OUTPUT), save_fmts=["png", "pdf"],
        )
    print(f"ampycloud {ampycloud.__version__} | {chunk.metar_msg()}")
    print(f"Slices {chunk.n_slices} | Groups {chunk.n_groups} | Layers {chunk.n_layers}")
    print(OUTPUT.with_suffix(".png").relative_to(ROOT))
    print(OUTPUT.with_suffix(".pdf").relative_to(ROOT))


if __name__ == "__main__":
    main()
