"""逐图导出 16:9 PNG。独立图件工具需要 pypdfium2 和 Pillow。"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import gc
import hashlib
import json
from pathlib import Path
import time

import pypdfium2 as pdfium
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "figures/10_monthly_diagnostics"
WORK = ROOT / "tmp/pdfs/egwu_202611"
SIZE = (4800, 2700)


def draw_day(kind,day,resume=False):
    start=time.monotonic()
    name=f"{kind}_{day}"
    entries=json.loads((WORK/(name+".json")).read_text("utf-8"))
    done=[]
    with pdfium.PdfDocument(WORK/(name+".pdf")) as src:
        for key,row in entries.items():
            assert row["first"]==len(done)
            dest=OUT/"逐窗图件"/day/key
            dest.mkdir(exist_ok=True,parents=True)
            for label in row["names"]:
                target=dest/(label+".png")
                if not (resume and target.is_file()):
                    page=src[len(done)]
                    assert page.get_size()==(1152,648)
                    bitmap=page.render(scale=300/72,rev_byteorder=True)
                    image=bitmap.to_pil()
                    assert image.size==SIZE and image.mode=="RGB"
                    temp=target.with_suffix(".part")
                    image.save(temp,format="PNG",dpi=(300,300),compress_level=4)
                    image.close()
                    bitmap.close()
                    page.close()
                    temp.replace(target)
                with Image.open(target) as check:
                    assert check.size==SIZE and all(abs(v-300)<.1 for v in check.info["dpi"])
                    check.verify()
                done.append([target.relative_to(OUT).as_posix(),target.stat().st_size,
                             hashlib.sha256(target.read_bytes()).hexdigest()])
        assert len(done)==len(src)
    (WORK/("png_"+name+".json")).write_text(json.dumps(done,ensure_ascii=False),encoding="utf-8")
    gc.collect()
    return day,len(done),round(time.monotonic()-start,1)


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("kind",choices=("stages","echo"))
    ap.add_argument("--jobs",type=int,default=8)
    ap.add_argument("--days",type=int,nargs="+",choices=range(1,31))
    ap.add_argument("--resume",action="store_true")
    a=ap.parse_args()
    pending={f"2026-11-{d:02d}" for d in (a.days or range(1,31))}
    t0=time.monotonic()
    total=0
    with ProcessPoolExecutor(max_workers=a.jobs) as workers:
        tasks=[]
        while pending:
            ready=[day for day in sorted(pending) if (WORK/(a.kind+"_"+day+".json")).is_file()]
            for day in ready:
                tasks.append(workers.submit(draw_day,a.kind,day,a.resume))
                pending.remove(day)
            if pending:
                if time.monotonic()-t0>600:
                    raise TimeoutError("缺少矢量页 "+str(sorted(pending)))
                time.sleep(1)
        for task in as_completed(tasks):
            day,n,sec=task.result()
            total+=n
            print(a.kind,day,"PNG",n,"seconds",sec,"total",total,flush=True)
    print('done',total,round(time.monotonic()-t0,2),flush=True)


if __name__=='__main__':
    main()
