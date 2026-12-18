"""从原始观测在新目录复验，永不写入归档的 results 和 processed_data。"""
from argparse import ArgumentParser
import csv
from pathlib import Path
from tempfile import mkdtemp

from . import config as cfg, prepare_data as prepare, run_experiment as run
from .export_results import save_results

TIMES = ("2026-11-02 04:50", "2026-11-02 05:50", "2026-11-11 13:50")


def compare(folder: Path, windows: set[str]):
    """六张标准表都按归档 CSV 的原始显示精度核对。运行耗时不参与比较。"""
    def rows(base, name):
        with (base / "standard" / f"{name}.csv").open(encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))

    reference = cfg.ROOT / "results"
    mismatches = []
    for name in ("window_summary", "metar_generated", "cloud_slices", "cloud_groups",
                 "cloud_layers", "point_assignments"):
        expected = [r for r in rows(reference,name) if r["window_id"] in windows]
        current = rows(folder,name)
        if expected != current:
            i = next((j for j,(old,new) in enumerate(zip(expected,current)) if old != new),
                     min(len(expected), len(current)))
            mismatches.append(f"{name}.csv 第 {i+1} 条记录起不同")
        else:
            print(f"{name}.csv  {len(current)} 条一致")
    if mismatches:
        raise SystemExit("与归档存在差异，请检查输入和版本。\n" + "\n".join(mismatches))


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--all", action="store_true", help="复验全部常规时刻。省略时只计算三个窗口")
    args = parser.parse_args()
    raw = cfg.RAW_DIR if args.all else cfg.ROOT / "delivery" / "演示输入"
    output = cfg.ROOT / "reproduction"
    output.mkdir(exist_ok=True)
    target = Path(mkdtemp(dir=output, prefix="month_" if args.all else "sample_"))
    print("复验输出目录",target,flush=True)
    observations, _, _ = prepare.read_observations(raw)
    hits = prepare.expand_hits(observations)
    schedule, _ = prepare.read_schedule()
    if not args.all:
        schedule = schedule.loc[schedule.valid.dt.strftime(run.TIME_FMT).isin(TIMES)].copy()
    index, data = prepare.build_windows(observations, hits, schedule)
    if len(index) != (1438 if args.all else 3):
        raise SystemExit("常规时刻清单与归档不一致")
    work = target / "processed_data"
    prepare.save_tables(prepare.window_tables(observations, hits, index, data), work)
    frames = run.run_batch(None if args.all else TIMES, full_month=args.all, processed=work,
                           raw_dir=raw, progress=run._progress)
    save_results(frames, target, "month" if args.all else "sample")
    logs = frames["run_log"]
    if logs.status.eq("ERROR").any() or logs.echo_status.eq("ERROR").any():
        raise SystemExit("复验遇到错误，请检查新目录下的 standard/run_log.csv")
    compare(target, set(index.window_id))


if __name__ == "__main__":
    main()
