"""可选的 Windows 便携打包工具。需自行准备独立 Python 运行时和已安装依赖的虚拟环境。"""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZIP_DEFLATED
import json

from experiments import console_workflow as flow
from experiments.config import ROOT, RAW_DIR

DELIVERY = ROOT / "delivery"
HOURS = ("202611020400", "202611020500", "202611111300")
ARCHIVE_TIMES = {"2026-11-02 04:50", "2026-11-02 05:50", "2026-11-11 13:50"}
PACKAGE = "云层识别课堂便携版.zip"


def runtime_files(relative):
    base = ROOT / relative
    for file in base.rglob("*"):
        if not file.is_file():
            continue
        local = file.relative_to(base)
        if any(k in {"__pycache__", "tests", "test", "idlelib", "ensurepip", "tcl",
                     "tkinter", "turtledemo"} for k in local.parts):
            continue
        if file.suffix.lower() in {".pyc", ".pyo", ".whl"} or file.name == "direct_url.json":
            continue
        if relative == ".runtime/python":
            if local.parts[0] in {"include", "libs", "Scripts"}:
                continue
            if local.parts[:2] == ("Lib", "site-packages"):
                continue
        if local.parts[0] in {"pip", "pytest", "_pytest", "wheel"}:
            continue
        yield file


def build(folder):
    if not (ROOT/".runtime/python/python.exe").is_file() or not (ROOT/".venv/Lib/site-packages/ampycloud").is_dir():
        raise SystemExit("打包需要 .runtime/python 下独立的 Windows Python 3.11 和同版本的 .venv。日常使用请直接从虚拟环境启动控制台。")
    result = json.loads((folder/"result.json").read_text("utf-8"))
    if (set(r["valid"] for r in result["rows"]) != ARCHIVE_TIMES or result["files"] != 3
            or any(r["issues"] or not r["stages"] or not r["echo"] for r in result["rows"])):
        raise ValueError("请指定控制台中使用演示输入完成的三窗演示结果目录")
    offline = DELIVERY / flow.OFFLINE_NAME
    offline.write_text(flow.offline(folder,result), encoding="utf-8")
    scripts = ROOT/"experiments"
    with TemporaryDirectory(dir=DELIVERY) as staging:
        dest = Path(staging)/PACKAGE
        with ZipFile(dest, "w", compression=ZIP_DEFLATED, compresslevel=4) as z:
            def add(src, name=None):
                z.write(src, Path("EGWU_CL31") / (name or src.relative_to(ROOT)))
            for name in ("启动云层识别.cmd", "METAR.csv", "LICENSE", "THIRD_PARTY_NOTICES.md",
                         "licenses/MeteoSwiss-BSD-3-Clause.txt", "licenses/MeteoSwiss-AUTHORS.txt"):
                add(ROOT/name)
            for item in (offline, DELIVERY/"课堂演示说明.txt"):
                add(item, item.name)
            for hour in HOURS:
                raw, = RAW_DIR.glob(f"*_{hour}.nc")
                demo = DELIVERY/"演示输入"/raw.name
                if demo.read_bytes() != raw.read_bytes():
                    raise ValueError(f"演示文件与原始文件不一致，{raw.name}")
                add(demo,Path("输入数据")/demo.name)
            for f in sorted(scripts.iterdir()):
                if (f.suffix in {".html",".css",".js",".py",".txt"} and
                        not f.name.startswith("test_") and f.name not in {"pack_console.py","official_demo.py"}):
                    add(f)
            for relative in (".runtime/python",".venv/Lib/site-packages"):
                for f in runtime_files(relative):
                    add(f)
        with ZipFile(dest) as z:
            if z.testzip() is not None:
                raise RuntimeError("便携包完整性检查失败")
            print(f"共 {len(z.infolist())} 个文件，解压大小 {sum(i.file_size for i in z.infolist())/1024**2:.1f} MiB")
        dest.replace(DELIVERY/PACKAGE)
    print(DELIVERY/PACKAGE, f"{(DELIVERY/PACKAGE).stat().st_size/1024**2:.1f} MiB")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="演示输入对应的三窗结果目录")
    build(parser.parse_args().folder)
