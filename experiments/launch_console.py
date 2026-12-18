"""本机网页控制台。支持用户创建的虚拟环境以及单独准备的 Windows 便携运行时。"""

import argparse
import os
from pathlib import Path
import site
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=0, help="默认自动分配本机空闲端口")
    parser.add_argument("--no-browser", action="store_true", help="仅启动，不打开浏览器")
    parser.add_argument("--output", type=Path, help="实验目录，默认按项目相对路径保存")
    opts = parser.parse_args()
    if sys.prefix == sys.base_prefix and Path(sys.executable).resolve().is_relative_to(ROOT / ".runtime"):
        site.addsitedir(str(ROOT / ".venv" / "Lib" / "site-packages"))
    sys.path.insert(0, str(ROOT))
    for key in ("OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "OMP_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
        os.environ[key] = "1"
    os.environ["MPLBACKEND"] = "Agg"
    fallback = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "EGWU-CL31"
    output = opts.output or ROOT / "results" / "stage3d_console"
    try:
        output.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=output):
            pass
    except OSError:
        if opts.output:
            raise
        output = fallback / "stage3d_console"
        print("项目目录不可写，改用本机用户目录。", flush=True)
    os.environ["MPLCONFIGDIR"] = str(fallback / "matplotlib")
    from experiments.console_server import serve
    serve(output, opts.port, not opts.no_browser)


if __name__ == "__main__":
    main()
