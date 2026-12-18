"""第三阶段 C。中文原理图、四阶段课堂图、两例对照与单文件离线展示。"""

from __future__ import annotations

import argparse
from contextlib import nullcontext
import json
import logging
from pathlib import Path

from ampycloud import scaler
import matplotlib as mpl
mpl.use("Agg")
from matplotlib import font_manager, pyplot as plt, patheffects as pe
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.lines import Line2D
from matplotlib.ticker import AutoMinorLocator, MaxNLocator
import numpy as np

if __package__:
    from . import diagnostic_data as dd
else:
    import diagnostic_data as dd


INK, MUTED, RULE, TEAL = "#102F48", "#426076", "#C8D9E2", "#006E6A"
WHITE, AXIS = "#FFFFFF", "#181818"
SYMBOLS = ["o", "^", "D", "s", "v", "p", "h", "<", ">"]
OUTLINE = [pe.Stroke(linewidth=2.35, foreground="#112C42"), pe.Normal()]
FILES = ["01_原始探测点", "02_云层切片", "03_云层分组", "04_最终分层"]
FT = dd.FT


def style():
    fonts = {x.name for x in font_manager.fontManager.ttflist}
    if not {"Times New Roman", "SimSun"} <= fonts:
        raise RuntimeError("请安装宋体（SimSun）和 Times New Roman 再导出图件")
    return {"font.family": ["Times New Roman", "SimSun"], "font.size": 14,
            "text.color": INK, "axes.labelcolor": INK, "axes.spines.top": False,
            "axes.spines.bottom": False, "axes.spines.left": False, "axes.spines.right": False,
            "xtick.color": MUTED, "ytick.color": MUTED, "xtick.major.pad": 7,
            "ytick.major.pad": 6, "xtick.major.size": 0, "ytick.major.size": 0,
            "axes.unicode_minus": True, "pdf.fonttype": 42, "pdf.use14corefonts": False}


def _text(f, x, y, s, size=14, color=INK, *, bold=False, align="left", **kwargs):
    return f.text(x, y, s, va="center", ha=align, color=color, fontsize=size,
                  fontweight="bold" if bold else "normal", **kwargs)


def _line(f, x1, x2, y, color=RULE):
    f.add_artist(Line2D([x1, x2], [y, y], color=color, lw=.85, transform=f.transFigure))


def _heading(c, title, result=""):
    f = plt.figure(figsize=(16, 9), facecolor="white")
    _text(f, .053, .944, "诺索尔特机场   /   EGWU     ·     Vaisala CL31     ·     ampycloud v2.0.0",
          13, TEAL, bold=True)
    start, end = c["start"], c["valid"]
    period = f"{start} – {end[11:] if start[:10] == end[:10] else end}"
    _text(f, .952, .944, period+"  UTC", 14, MUTED, align="right")
    _text(f, .052, .872, title, 25, bold=True)
    if result:
        _text(f, .952, .872, result, 21, TEAL, bold=True, align="right")
    _line(f, .053, .952, .817)
    return f


def _mark(f, x, y, k, size=7.5):
    f.add_artist(Line2D([x], [y], marker=SYMBOLS[(k-1) % len(SYMBOLS)], ls="none",
                        markerfacecolor="none", markeredgecolor=WHITE, markeredgewidth=1,
                        markersize=size, path_effects=OUTLINE, transform=f.transFigure))


def _plot(ax, c, stage, *, combined=False, size=7.4):
    """切片、分组和分层分别使用自身的点集、色带和拟合线。"""
    # 只在时间—高度主图内使用论文的白底、四边内刻度和淡色带。
    ax.set_facecolor(WHITE)
    for spine in ax.spines.values():
        spine.set_visible(True)
        spine.set_color(AXIS)
        spine.set_linewidth(dd.PLOT_STYLE["axes.linewidth"])
    for axis in ("x", "y"):
        tick = axis + "tick."
        for which in ("major", "minor"):
            ax.tick_params(axis=axis, which=which, colors=AXIS, top=True, bottom=True,
                           left=True, right=True, direction=dd.PLOT_STYLE[tick + "direction"],
                           length=dd.PLOT_STYLE[tick + which + ".size"],
                           width=1 if which == "major" else .7)
    ax.xaxis.set_minor_locator(AutoMinorLocator(5))
    ax.yaxis.set_minor_locator(AutoMinorLocator(5))
    ax.set_ylim(np.asarray(c["extent"])*FT)
    ax.set_xlim(-1830, 30)
    ax.set_xticks(np.arange(-1800, 1, 300))
    ax.yaxis.set_major_locator(MaxNLocator(nbins=6, steps=[1, 1.5, 2, 2.5, 4, 5, 10]))
    ax.grid(False)
    ax.set_xlabel("相对时间 Δt（s）", labelpad=8, color=AXIS)
    ax.set_ylabel("云底高度（米）", labelpad=8, color=AXIS)
    if stage:
        for row in c[dd.STAGES[stage]]:
            color = row["color"]
            # 单高度只加一个细色标，避免将零跨度误解为实际厚度。
            lo, hi = row["lo"]*FT, row["hi"]*FT
            edge = 4.0 if hi == lo else 0.
            band = ax.fill_between([min(c["obs"]), max(c["obs"])], lo, hi,
                                   color=color, alpha=.16, lw=edge, zorder=0)
            band.set_gid("band-"+row["name"])
            curve = np.asarray(row["trend"])
            ax.plot(curve[:,0], curve[:,1]*FT, color=color, lw=1.75,
                    drawstyle="steps-mid", zorder=2, gid="trend-"+row["name"])
    if stage >= 2:
        for row in c[dd.STAGES[stage]]:
            ax.axhline(row["base"]*FT, color="black", ls="--" if row["okta"] else ":",
                       lw=1.05, zorder=1, gid="base-"+row["name"])
    pts = np.array(c["points"])
    if len(pts):
        ids = pts[:,stage+2].astype(int)
        for k in np.unique(ids):
            sub = pts[ids == k]
            ax.plot(sub[:,0], sub[:,1]*FT, marker=SYMBOLS[(k-1)%len(SYMBOLS)], ls="none",
                    markerfacecolor="none", markeredgecolor=WHITE, markeredgewidth=1.15,
                    markersize=size if k == 1 else size*1.09, path_effects=OUTLINE, zorder=5)
    else:
        ax.text(.5, .52, "本窗口未检出云底", ha="center", va="center", color=INK,
                transform=ax.transAxes, fontsize=19)
    if c["miss"]:
        ax.vlines(c["miss"], .042, .071, transform=ax.get_xaxis_transform(),
                  color=MUTED, lw=1.15)
    if combined and c["slices"]:
        _scaled_axes(ax,c)


def _scaled_axes(ax, c):
    """沿用课堂版副轴布局，坐标变换调用官方 scaler。"""
    shift = max(c["obs"])
    for dy, name, scale, decimals in zip([1.04,1.21], ["切片时间尺度", "分组时间尺度"],
                                         c["scales"], [3, 1]):
        top = ax.secondary_xaxis(dy, functions=(
            lambda x, s=scale: scaler.shift_and_scale(x, shift=shift, scale=s),
            lambda x, s=scale: scaler.shift_and_scale(x, shift=shift, scale=s, mode="undo")))
        step = .004 if decimals == 3 else 2
        top.set_xticks(0.0 - np.arange(0, (1800+shift)/scale+.00001, step))
        top.xaxis.set_major_formatter(f"{{x:.{decimals}f}}")
        top.tick_params(axis="x", which="major", labelsize=11.5, pad=2, length=3,
                        direction="out", colors=MUTED)
        top.set_xlabel(name, fontsize=12, labelpad=2)
        top.spines["top"].set_visible(True)
        top.spines["top"].set_color(MUTED)
    low, high = c["limits"]
    right = ax.secondary_yaxis(1.025, functions=(
        lambda m: scaler.minmax_scale(m/FT, min_val=low, max_val=high),
        lambda x: scaler.minmax_scale(x,min_val=low,max_val=high,mode="undo")*FT))
    right.tick_params(axis="y", labelsize=11, length=3, pad=2)
    right.yaxis.set_major_locator(MaxNLocator(nbins=5))
    right.set_ylabel("切片归一化高度", fontsize=12, labelpad=5)
    right.spines["right"].set_visible(True)
    right.spines["right"].set_color(MUTED)


def _stats(c):
    return (f"有效观测 {c['nobs']} / {c['nraw']} 次    ·    "
            f"云底点 {c['nhits']} 个    ·    正常未检出 {len(c['miss'])} 次")


def _raw_rows(c):
    rows = []
    for k, name in enumerate(["第一云底","第二云底","第三云底"],1):
        heights = [p[1]*FT for p in c["points"] if p[2] == k]
        if heights:
            rows.append(dict(name=name, i=k, n=len(heights),
                             span=f"{min(heights):.1f} – {max(heights):.1f} m"))
    return rows


def _side(f, c, stage):
    rows = c[dd.STAGES[stage]] if stage else _raw_rows(c)
    x = .695
    title = ["单次探测顺序", "切片范围与起伏", "各组的切片来源", "候选层与入报结果"][stage]
    _text(f, x, .746, title, 16, bold=True)
    _line(f, x, .952, .706)
    if not rows:
        _text(f, x, .63, "无有效云底点", 15, MUTED)
        return
    rowh = min(.148, .515/len(rows))
    for j, row in enumerate(rows):
        yy = .706 - rowh*j
        _mark(f,x+.007,yy-rowh*.27,row["i"])
        _text(f,x+.024,yy-rowh*.27,row["name"],15,bold=True)
        _text(f,x+.095,yy-rowh*.27,f"{row['n']} 个点",13,MUTED)
        right = row.get("code") or ("0 / 8" if stage else "")
        if stage==3 and not row["reported"]:
            right = "未入报"
        _text(f,.95,yy-rowh*.27,right,15,TEAL if row.get("sig") else MUTED,bold=True,align="right")
        if stage==0:
            detail = row["span"]
        elif stage==1:
            detail = f"云底 {row['base']*FT:.1f} m    起伏 {row['f']*FT:.1f} m"
        elif stage==2:
            detail = "   +   ".join(row["from"])
        else:
            detail = f"{row['base']*FT:.1f} m    {row['count']}/{c['nobs']} 次    {row['coverage']:.1f}%    {row['okta']}/8"
        _text(f,x+.024,yy-rowh*.68,detail,13 if len(detail)<32 else 11.7,MUTED)
        _line(f,x,.952,yy-rowh)


def stage_figure(c, stage):
    title = dd.TITLES[stage]
    f = _heading(c, title, c["metar"] if stage == 3 else "")
    x = np.linspace(.065, .535, 4)
    counts = [c["nhits"],len(c["slices"]),len(c["groups"]),len(c["layers"])]
    for k, left in enumerate(x):
        word = ["原始点","切片","分组","分层"][k]
        _text(f,left,.746,word+(f"   {counts[k]}" if k <= stage else ""),
              15,TEAL if stage==k else MUTED,bold=k==stage)
        if k < 3:
            _text(f,left+.108,.746,"→",15,MUTED)
    _plot(f.add_axes([.075,.218,.581,.465]),c,stage)
    _side(f,c,stage)
    _line(f,.053,.952,.093)
    _text(f,.053,.051,_stats(c),13,MUTED)
    hint = ["点形按当次探测顺序区分", "色带为切片扩展范围，实线为 LOWESS 趋势",
            "色带按分组区分，虚线标出组底", "每层一种底色，点线对应零八分量"][stage]
    if not c["nhits"]:
        hint = "底边短线为正常未检出时刻"
    _text(f,.952,.051,hint,13,MUTED,align="right")
    return f


def _spread(positions, low, high, preferred=.087):
    """按真实高度排列右侧标注，仅在拥挤时避让。"""
    if not positions:
        return []
    gap = min(preferred,(high-low)/max(1,len(positions)-1))
    result = []
    for p in positions:
        result.append(max(p, result[-1]+gap if result else low))
    for j in reversed(range(len(result))):
        result[j]=min(result[j],result[j+1]-gap if j+1<len(result) else high)
    return result


def combined_figure(c):
    """保留课堂版图头、三栏和入报框。主图只铺最终层的色带。"""
    f = _heading(c, "云层识别综合诊断", c["metar"])
    ax = f.add_axes([.072,.222,.462,.438])
    _plot(ax,c,3,combined=True,size=6.2)
    lo,hi = c["extent"]
    for j,(key,title,x) in enumerate(zip(dd.STAGES[1:], ["切片","分组","分层"], [.673,.798,.913])):
        rows=c[key]
        _text(f,x,.751,f"{title}  {len(rows)}",16,bold=True,align="center")
        _line(f,x-.05,x+.05,.713)
        yp = [.222+.438*(r["base"]-lo)/(hi-lo) for r in rows]
        for k,(r,y) in enumerate(zip(rows,_spread(yp,.249,.655))):
            edge = TEAL if j==2 else MUTED
            if j==2:
                _mark(f,x-.045,y+.013,k+1,6)
            text = f"{r['name']}   " + (r["code"] or "0 / 8")
            box = dict(boxstyle="square,pad=.27", fc="none",ec=edge,
                       lw=1.1,ls="-" if j==2 else "--") if r["sig"] else None
            _text(f,x,y+.014,text,12.2,edge,align="center",bold=r["sig"],bbox=box)
            if j==0:
                detail=f"起伏 {r['f']*FT:.1f} m" + (" · 重叠" if r["overlap"] else "")
            elif j==1:
                detail={-1:"未拟合",1:"保留一层",2:"拆为两层",3:"拆为三层"}[r["ncomp"]]
            else:
                detail=f"{r['base']*FT:.1f} m   {r['okta']}/8"
            _text(f,x,y-.025,detail,11.4,MUTED,align="center")
    if c["nhits"]:
        _text(f,.783,.156,"虚框为阶段选中项，实框为最终入报层",12,MUTED,align="center")
    else:
        _text(f,.79,.485,"正常未检出",18,align="center",bold=True)
        _text(f,.79,.407,f"{c['nobs']} 次有效观测，0 个云底点",15,MUTED,align="center")
    _line(f,.053,.952,.095)
    _text(f,.053,.052,_stats(c),13,MUTED)
    hint = "色带与 LOWESS 趋势按最终层区分" if c["nhits"] else "底边短线为正常未检出时刻"
    _text(f,.952,.052,hint,13,MUTED,align="right")
    return f


def comparison(c, before):
    """保留同一时间轴、同一高度轴和所有观测点的阶段对照。"""
    merge=before==1
    src,dst = [c[k] for k in dd.STAGES[before:before+2]]
    label = "云层分组" if merge else "GMM 分层"
    flow = c["sg"] if merge else c["gl"]
    targets = dst if merge else src
    side,other=("dst","src") if merge else ("src","dst")
    lines=[]
    for r in targets:
        pieces=[x[other]+f"（{x['n']}）" for x in flow if x[side]==r["name"]]
        core=f"{r['name']}（{r['n']}）"
        if len(pieces)>1:
            lines.append((" + ".join(pieces)+" → "+core) if merge else (core+" → "+" + ".join(pieces)))
    f=_heading(c, label+"   /   "+("切片合并" if merge else "分组拆层"), c["metar"])
    for pos,stage,rows in zip([.068,.553], [before,before+1], [src,dst]):
        _text(f,pos,.755,dd.TITLES[stage]+f"   ·   {len(rows)}",17,bold=True)
        ax=f.add_axes([pos,.268,.398,.441])
        _plot(ax,c,stage,size=6.5)
        for j,r in enumerate(rows):
            x=pos+(j+.5)*.398/len(rows)-.042
            _mark(f,x,.134,j+1,7)
            _text(f,x+.012,.134,f"{r['name']}   {r['n']} 点",13.2)
    _line(f,.053,.952,.098)
    _text(f,.053,.052,"    ".join(lines),15,TEAL,bold=True)
    if merge:
        detail = f"组底 {dst[0]['base']*FT:.1f} m    ·    命中 {dst[0]['count']} / {c['nobs']} 次"
    else:
        detail = f"L3 云量 {dst[-1]['okta']}/8    ·    第三报告层要求至少 5/8"
    _text(f,.952,.052,detail,14,MUTED,align="right")
    return f


def _save(f, folder, stem, book=None):
    folder.mkdir(parents=True,exist_ok=True)
    try:
        for fmt in ("png","pdf"):
            f.savefig(folder / (stem+"."+fmt),dpi=300)
        if book is not None:
            book.savefig(f)
    finally:
        plt.close(f)


def write_view(cases, path):
    template = Path(__file__).with_name("diagnostic_view.html").read_text(encoding="utf-8")
    data = json.dumps(cases,ensure_ascii=False,separators=(",", ":"),allow_nan=False)
    path.write_text(template.replace("__CASES__",data.replace("<","\\u003c")),encoding="utf-8")


def render_cases(cases, folder):
    # 宋体的 MERG 合并元数据不用于 PDF 字形。缺字和其他异常仍照常报告。
    log = logging.getLogger("fontTools.subset")
    def keep_warning(rec):
        return not rec.getMessage().startswith("MERG NOT subset;")
    log.addFilter(keep_warning)
    folder.mkdir(exist_ok=True, parents=True)
    both = {dd.MERGE,dd.SPLIT}.issubset({c["valid"] for c in cases})
    book = (PdfPages(folder/"重点案例图册.pdf", metadata={"Title":"诺索尔特机场云层诊断 · 分组合并与 GMM 拆层"})
            if both else nullcontext())
    try:
        with mpl.rc_context(style()), book as pdf:
            for c in cases:
                out = folder / c["id"]
                add_to = pdf if c["valid"] in (dd.MERGE,dd.SPLIT) else None
                for i, name in enumerate(FILES):
                    _save(stage_figure(c,i),out,name,add_to)
                _save(combined_figure(c),out,"05_综合诊断",add_to)
                if c["valid"] in (dd.MERGE,dd.SPLIT):
                    merging = c["valid"]==dd.MERGE
                    _save(comparison(c,1 if merging else 2),folder,"分组合并对照" if merging else "GMM拆层对照",add_to)
                print(c["id"],len(c["slices"]),len(c["groups"]),len(c["layers"]),c["metar"],flush=True)
    finally:
        log.removeFilter(keep_warning)


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    mode=ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--examples",action="store_true",help="读取 B 样例和已保存的补充窗口")
    mode.add_argument("--supplement",action="store_true",help="只试算两个指定的补充分组案例")
    mode.add_argument("--end",action="append",help="按 UTC 时刻从结果目录选取，支持重复指定")
    ap.add_argument("--source",type=Path,default=dd.B_RESULTS,help="含 standard 和清单的结果目录")
    ap.add_argument("--html-only",action="store_true",help="仅更新离线演示页")
    args=ap.parse_args()
    if args.supplement:
        dd.prepare_supplement()
        print("补充结果",dd.EXTRA_RESULTS)
        return
    if args.examples:
        cases=dd.examples()
        folder=dd.FIGURES
        dd.export_evidence(cases,dd.C_RESULTS)
    else:
        cases=dd.load_cases(args.source,"自选结果",args.end)
        if {c["valid"] for c in cases} != set(args.end):
            ap.error("结果目录中缺少对应成功窗口，请核对 UTC 时刻")
        folder=dd.FIGURES / "custom"
    if not args.html_only:
        render_cases(cases,folder)
    folder.mkdir(parents=True,exist_ok=True)
    write_view(cases,folder / "云层识别四阶段.html")
    print("图件目录", folder)


if __name__ == "__main__":
    main()
