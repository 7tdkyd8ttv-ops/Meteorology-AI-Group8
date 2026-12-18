"""第四阶段正式结果逐日绘图。只读取已有归属，不重新运行聚类。"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import csv
import gc
import hashlib
import json
import logging
import os
from pathlib import Path
import time

for _key in ("OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "OMP_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ[_key] = "1"

import numpy as np
import pandas as pd
from . import config as cfg, diagnostic_data as dd, plot_diagnostics as plots

ROOT = cfg.ROOT
SOURCE = ROOT / "results"
WORK = ROOT / "tmp" / "pdfs" / "egwu_202611"
DAYS = [f"2026-11-{d:02d}" for d in range(1,31)]
CACHE = {}


def validate():
    record = json.loads((SOURCE / "run_manifest.json").read_text("utf-8"))
    assert record["scope"] == "month" and record["station"] == "EGWU"
    assert record["windows"] == 1438 and record["status_counts"]["OK"] == 1362
    with (SOURCE / "phase4_checks/正式结果校验值.csv").open(encoding="utf-8-sig") as f:
        for item in csv.DictReader(f):
            src = SOURCE / item["相对路径"]
            if hashlib.sha256(src.read_bytes()).hexdigest() != item["SHA256"]:
                raise ValueError(f"正式结果文件发生变化，需核实 {src.name}")


def tables():
    if "data" not in CACHE:
        data, params = dd._read(SOURCE)
        summary = data.pop("window_summary")
        by_window = {k: v.groupby("window_id",sort=False) for k,v in data.items()}
        CACHE["data"] = summary, by_window, params
    return CACHE["data"]


def get_case(m):
    _, tables_by_id, params = tables()
    data = {k:g.get_group(m.window_id) if m.window_id in g.groups else g.obj.iloc[:0]
            for k,g in tables_by_id.items()}
    c = dd.window_case(m,data,params,"整月正式运行")
    if len(c["points"]) != m.n_cloud_hits:
        raise ValueError(m.window_id)
    return c


def pair_figure(c, before):
    """采用原课堂版标题和主图，两侧分别统计实际归属。"""
    merge = before == 1
    flow = c["sg" if merge else "gl"]
    start, end = [c[k] for k in dd.STAGES[before:before+2]]
    title = "分组合并对照" if merge else "GMM 拆层对照"
    f = plots._heading(c, title, c["metar"])
    for pos,stage,rows in zip([.068,.553], [before,before+1], [start,end]):
        plots._text(f,pos,.755,dd.TITLES[stage]+f"   ·   {len(rows)}",17,bold=True)
        ax=f.add_axes([pos,.268,.398,.441])
        plots._plot(ax,c,stage,size=6.5)
        n=len(rows)
        for j,r in enumerate(rows):
            x=pos+(j+.5)*.398/n-min(.035,.167/n)
            plots._mark(f,x,.131,j+1,6 if n>=5 else 7)
            plots._text(f,x+.010,.131,f"{r['name']}  {r['n']} 点",11 if n>=5 else 13)
    plots._line(f,.053,.952,.092)
    notes=[]
    a,b=("dst","src") if merge else ("src","dst")
    for r in (end if merge else start):
        links=[x for x in flow if x[a]==r["name"]]
        if len(links)>1:
            items=" + ".join(x[b]+f"({x['n']})" for x in links)
            core=r["name"]+f"({r['n']})"
            notes.append((items+" → "+core) if merge else (core+" → "+items))
    if not notes:
        raise ValueError("找不到分组合并或拆层路径")
    text="     ".join(notes)
    plots._text(f,.053,.05,text,13.2 if len(text)<60 else 11,plots.TEAL,bold=True)
    plots._text(f,.95,.05,f"云底点   {c['nhits']} 个",13,plots.MUTED,align="right")
    return f


def check_plot(f,c,stage):
    ax=f.axes[0]
    marks=[a for a in ax.lines if a.get_marker() in plots.SYMBOLS]
    assert sum(len(m.get_xdata()) for m in marks)==c["nhits"]
    assert all(m.get_markerfacecolor()=="none" and m.get_markeredgecolor()=="#FFFFFF" for m in marks)
    series=c[dd.STAGES[stage]] if stage else []
    bands={p.get_gid():p for p in ax.collections if p.get_gid()}
    assert len(bands)==len(series)==len(set(r['color'] for r in series))
    for r in series:
        assert plots.mpl.colors.to_hex(bands['band-'+r['name']].get_facecolor()[0])==r['color']
    if stage==3 and c["metar"]=="NCD" and c["nhits"]:
        assert all(r['okta']==0 for r in c['layers'])
        f.texts[-1].set_text("各候选层均为 0/8，无入报层")


def stage_pages(m, book):
    c = get_case(m)
    names=[]
    def add(f,name,stage=None):
        try:
            if stage is not None:
                check_plot(f,c,stage)
            book.savefig(f)
            names.append(name)
        finally:
            plots.plt.close(f)
    for k,name in enumerate(plots.FILES):
        add(plots.stage_figure(c,k),name,k)
    add(plots.combined_figure(c),"05_综合诊断",3)
    if m.n_slices > m.n_groups:
        add(pair_figure(c,1),"07_分组合并对照")
    if m.gmm_split:
        add(pair_figure(c,2),"08_GMM拆层对照")
    return {"names":names,"hits":c["nhits"],"layers":len(c["layers"]),
            "reported":c["reported"],"metar":c["metar"]}


def render_day(kind,day):
    start=time.monotonic()
    summary, _, _ = tables()
    source = summary[summary.valid.str.startswith(day)]
    assert len(source) in (47,48)
    build=stage_pages
    if kind=="echo":
        from .month_echo import echo_pages
        build=echo_pages
    target=WORK/(kind+"_"+day)
    logging.getLogger("fontTools.subset").addFilter(
        lambda rec:not rec.getMessage().startswith("MERG NOT subset;"))
    entries={}
    temp=target.with_suffix(".part.pdf")
    with plots.mpl.rc_context(plots.style()), plots.PdfPages(temp,metadata={"Title":day+" EGWU 云层诊断"}) as book:
        for m in source.itertuples(index=False):
            if kind=="stages" and m.status!="OK":
                continue
            first=book.get_pagecount()
            try:
                info=build(m,book)
            except Exception as exc:
                raise RuntimeError(f"{m.window_id} 出图未完成") from exc
            assert first+len(info["names"])==book.get_pagecount()
            entries[m.window_id]={**info,"first":first}
            if len(entries)%5==0:
                gc.collect()
        pages=book.get_pagecount()
    temp.replace(target.with_suffix(".pdf"))
    meta=target.with_suffix(".tmp")
    meta.write_text(json.dumps(entries,ensure_ascii=False,allow_nan=False,default=lambda x:x.item()),encoding="utf-8")
    meta.replace(target.with_suffix(".json"))
    gc.collect()
    return day,len(entries),pages,round(time.monotonic()-start,1)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("kind",choices=["stages","echo"])
    p.add_argument("--jobs",type=int,default=8)
    p.add_argument("--days",type=int,nargs="+",choices=range(1,31))
    p.add_argument("--resume",action="store_true")
    a=p.parse_args()
    validate()
    WORK.mkdir(parents=True,exist_ok=True)
    days=[DAYS[n-1] for n in a.days] if a.days else DAYS
    if a.resume:
        days=[d for d in days if not (WORK/(a.kind+"_"+d+".json")).is_file()]
    start=time.monotonic()
    total=0
    with ProcessPoolExecutor(max_workers=a.jobs) as pool:
        futures={pool.submit(render_day,a.kind,d):d for d in days}
        for task in as_completed(futures):
            day,windows,n,secs=task.result()
            total+=n
            print(a.kind,day,"windows",windows,"pages",n,"seconds",secs,"total",total,flush=True)
    print("done",a.kind,total,round(time.monotonic()-start,1),flush=True)


if __name__=="__main__":
    main()
