"""生成中文时间—高度图与取样带详图。两张图均使用同一个 EchoWindow。"""

import logging
from pathlib import Path

import matplotlib as mpl
mpl.use("Agg")
from matplotlib import dates as mdates, font_manager, pyplot as plt
from matplotlib.colors import ListedColormap, Normalize
from matplotlib.lines import Line2D
from matplotlib.ticker import MaxNLocator
import numpy as np
import pandas as pd

if __package__:
    from .backscatter import SOFT, COLOR_TICKS, PALETTE, QC, HALF_BAND_M, GATE_M, UNIT
else:
    from backscatter import SOFT, COLOR_TICKS, PALETTE, QC, HALF_BAND_M, GATE_M, UNIT


INK, MID, RULE, TEAL = "#112f47", "#476377", "#d7e2e9", "#017a76"
BLUE, AMBER = "#2375a5", "#ce611e"
POINTS = [("o", "#ffffff", "第一云底"), ("^", "#ffce73", "第二云底"),
          ("D", "#fa91c2", "第三云底")]


def _style():
    names = {f.name for f in font_manager.fontManager.ttflist}
    font = next((f for f in ("Microsoft YaHei", "Noto Sans CJK SC", "Source Han Sans SC",
                              "SimHei", "WenQuanYi Micro Hei") if f in names), None)
    if not font:
        raise RuntimeError("请安装微软雅黑、思源黑体或 Noto Sans CJK SC 中文字体")
    return {"font.family": ["DejaVu Sans", font], "font.size": 11, "pdf.fonttype": 42,
            "text.color": INK, "axes.labelcolor": MID, "axes.edgecolor": RULE,
            "axes.spines.top": False, "axes.spines.right": False, "axes.linewidth": .7,
            "xtick.color": MID, "ytick.color": MID, "xtick.major.size": 0,
            "ytick.major.size": 0, "xtick.major.pad": 7, "ytick.major.pad": 6}


def _heading(win, title, right):
    f = plt.figure(figsize=(15.6, 8.775), facecolor="white")
    f.text(.063, .94, "诺索尔特机场   /   EGWU      ·      CL31 激光云高仪", color=TEAL,
           fontsize=12, weight="bold")
    f.text(.964, .94, f"{win.end:%Y 年 %m 月 %d 日}    ·    UTC", ha="right", color=MID)
    f.text(.062, .867, title, fontsize=24, weight="bold")
    f.text(.964, .877, right, fontsize=12, color=MID, ha="right")
    f.add_artist(Line2D([.063, .964], [.835]*2, color=RULE, lw=1))
    return f


def _subtitle(f, x, y, text):
    f.text(x, y, text, fontsize=13, weight="bold")


def _color():
    val = np.arcsinh(np.asarray(COLOR_TICKS)/SOFT)
    cmap = ListedColormap(PALETTE, name="cl31_reference")
    cmap.set_bad("#e3e7ec")
    return cmap, Normalize(val[0], val[-1], clip=True)


def _clock(ax, win):
    ax.set_xlim(win.start, win.end)
    ax.set_xticks(pd.date_range(win.start, win.end, periods=7))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M", tz=win.end.tz))


def _altitude(ax, top):
    ax.set_ylim(0, top)
    ax.yaxis.set_major_locator(MaxNLocator(nbins=7, steps=[1, 1.5, 2, 2.5, 3, 4, 5, 10]))


def _profile(ax, win, pick, top, *, detail=False):
    z = win.z_m
    x = win.beta[pick]*1e6
    sub = win.hits.loc[(win.hits["sample"] == pick) & (win.hits.height_m <= top)]
    xvis = x[(z <= top) & np.isfinite(x)]
    low, high = (min(0, xvis.min()), max(0, xvis.max())) if xvis.size else (-1, 1)
    span = max(1, high-low)
    ax.set_xlim(low-span*.065, high+span*(.29 if detail else .38))
    ax.xaxis.set_major_locator(MaxNLocator(nbins=5 if detail else 4))
    _altitude(ax, top)
    ax.grid(True, axis="both", color=RULE, lw=.6)
    ax.axvline(0, lw=.85, color="#8499a7")
    ax.plot(x, z, lw=1.9, color="#0c6377", zorder=4)
    ax.set_xlabel(f"衰减后向散射系数 β（{UNIT}）", labelpad=9)
    if detail:
        ax.set_ylabel("高度（米）", labelpad=9)
    if not xvis.size:
        ax.text(.5, .5, "回波缺测", ha="center", transform=ax.transAxes)
    # 标注放在右侧留白区，近邻高度沿纵轴避让。
    heights = list(sub.height_m)
    gap = .062 * top
    labels = []
    for h in heights:
        labels.append(max(h, labels[-1]+gap if labels else gap/2))
    for j in reversed(range(len(labels))):
        labels[j] = min(labels[j], labels[j+1]-gap if j+1 < len(labels) else top-gap/2)
    for hit, lab in zip(sub.itertuples(), labels):
        h = hit.height_m
        if detail:
            for a, b, color in [(h-HALF_BAND_M, h, BLUE), (h, h+HALF_BAND_M, AMBER)]:
                keep = (z >= a) & (z < b)
                ax.axhspan(a, b, color=color, alpha=.095, lw=0)
                ax.scatter(x[keep], z[keep], s=33, color=color, edgecolor="white", lw=.75, zorder=6)
        else:
            ax.axhspan(h-HALF_BAND_M, h+HALF_BAND_M, color=TEAL, alpha=.07, lw=0)
        ax.axhline(h, color=INK, alpha=.67, ls=(0, (4, 3)), lw=.95)
        ax.annotate(f"{h:.0f} m", xy=(.75, h), xycoords=ax.get_yaxis_transform(),
                    xytext=(.985, lab), textcoords=ax.get_yaxis_transform(),
                    fontsize=10.5, va="center", ha="right", weight="bold", zorder=7,
                    bbox=dict(fc="white", ec="none", alpha=.94, pad=1.8),
                    arrowprops=dict(arrowstyle="-", color=INK, lw=.7) if abs(lab-h) > 1 else None)
    return sub


def _heatmap(fig, ax, win, pick, top, overlay):
    cmap, norm = _color()
    lo, hi = win.time_cells()
    # 垂直方向边界为相邻距离门的中点。分段绘制，避免把断测画成连续信号。
    ze = np.r_[win.z_m-GATE_M/2, win.z_m[-1]+GATE_M/2]
    ax.set_facecolor("#e3e7ec")
    for block in np.split(np.arange(len(lo)), np.flatnonzero(lo[1:] > hi[:-1]) + 1):
        te = win.start + pd.to_timedelta(np.r_[lo[block], hi[block[-1]]], unit="s")
        ax.pcolormesh(te, ze, np.arcsinh(win.beta[block].T*1e6/SOFT), shading="flat",
                      cmap=cmap, norm=norm, rasterized=True)
    _altitude(ax, top)
    _clock(ax, win)
    ax.set_ylabel("高度（米）", labelpad=8)
    ax.grid(color=INK, alpha=.105, lw=.55)
    if pick is not None:
        t = win.obs.timestamp_utc.iloc[pick]
        ax.axvline(t, color=INK, alpha=.85, lw=2.5)
        ax.axvline(t, color="white", lw=1.3, ls=(0, (5, 3)))
    if overlay:
        for k, (shape, color, _) in enumerate(POINTS, 1):
            d = win.hits.loc[win.hits.type == k]
            if not d.empty:
                ax.scatter(d.timestamp_utc, d.height_m, s=35 if k == 1 else 50,
                           c=color, edgecolors="#071f35", marker=shape, lw=1.1, zorder=5)
    # 红、紫短条保留被剔除观测的时间信息；不将其作为云底。
    for i in np.flatnonzero(~win.obs.valid_observation.to_numpy()):
        color = "#ec6659" if "INSTRUMENT" in win.obs.quality_flag.iloc[i] else "#bc92ff"
        left = win.start + pd.to_timedelta(lo[i], unit="s")
        right = win.start + pd.to_timedelta(hi[i], unit="s")
        ax.axvspan(left, right, .975, 1, color=color, lw=0, zorder=6)
    bounds = ax.get_position()
    cb_x = bounds.x1 + .02
    cb_ax = fig.add_axes([cb_x, bounds.y0, .020, bounds.height])
    cb = fig.colorbar(mpl.cm.ScalarMappable(norm=norm, cmap=cmap), cax=cb_ax,
                      orientation="vertical")
    cb.set_ticks(np.arcsinh(np.array(COLOR_TICKS)/SOFT), labels=[str(n) for n in COLOR_TICKS])
    cb.outline.set_edgecolor(INK)
    cb.outline.set_linewidth(.65)
    cb.ax.tick_params(labelsize=10.5, length=4, width=1, direction="in", pad=5,
                      color=INK, labelcolor=MID)
    fig.text(cb_x+.01, .776, "β", fontsize=13, ha="center", weight="bold")
    fig.text(.064, .14, f"衰减后向散射系数 β（{UNIT}）", fontsize=12, weight="bold")
    fig.text(.064, .098, "低值为深蓝，高值为深红。反双曲正弦变换仅用于显示。", fontsize=10.8, color=MID)


def _legend(fig, win, overlay):
    if overlay and len(win.hits):
        marks = [Line2D([], [], marker=m, linestyle="", markerfacecolor=c,
                        markeredgecolor=INK, markersize=8, label=lab)
                 for k, (m, c, lab) in enumerate(POINTS, 1) if (win.hits.type == k).any()]
        fig.legend(handles=marks, ncols=3, loc="center right", bbox_to_anchor=(.626, .784),
                   handlelength=1.15, handletextpad=.3, columnspacing=1, fontsize=10.8, frameon=False)
    if not win.obs.valid_observation.all():
        return "图顶紫条为疑似垂直能见度，红条为仪器异常（含重叠）。这些时刻仅展示原始回波。"
    return ("点形区分每次观测中由低至高的探测顺序。虚线定位右图廓线，浅色带为云底上下各 60 米。"
            if overlay and len(win.hits) else "色标两端仅限制显示范围。灰色空白表示无数据，零值和负回波保留。")


def overview(win, pick, top, *, overlay=True):
    selected = win.obs.iloc[pick]
    info = f"{len(win.obs)} 次观测    /    {int(win.obs.valid_observation.sum())} 次有效    /    {len(win.hits)} 个云底点"
    title = "后向散射回波与云底探测" if overlay else "后向散射时高分布"
    fig = _heading(win, title, info)
    _subtitle(fig, .063, .776, f"{win.start:%H:%M} – {win.end:%H:%M}    时间—高度回波")
    if overlay:
        _subtitle(fig, .747, .776, f"{selected.timestamp_utc:%H:%M:%S}    垂直廓线")
    ax = fig.add_axes([.065, .26, .555 if overlay else .824, .486])
    _heatmap(fig, ax, win, pick if overlay else None, top, overlay)
    foot = _legend(fig, win, overlay)
    if overlay:
        profile = fig.add_axes([.747, .26, .216, .486])
        _profile(profile, win, pick, top)
        hits = win.hits.loc[win.hits["sample"] == pick]
        for j, hit in enumerate(hits.itertuples()):
            x = .585 + .132*j
            fig.text(x, .137, f"{POINTS[hit.type-1][2]}    {hit.height_m:.0f} m", fontsize=11, color=MID)
            value = f"{hit.delta_beta*1e6:+.2f}" if np.isfinite(hit.delta_beta) else "—"
            fig.text(x, .094, f"Δβ  {value}", fontsize=14, weight="bold", color=TEAL)
        if not len(hits):
            fig.text(.60, .128, QC[selected.quality_flag], weight="bold", fontsize=13)
            fig.text(.60, .089, "当前时刻没有可计算增强量的云底点", color=MID)
    fig.text(.063, .032, foot, color=MID, fontsize=10)
    if overlay and len(win.hits):
        fig.text(.964, .032, "Δβ 与 β 同单位", ha="right", color=MID, fontsize=10)
    return fig


def _sample_detail(fig, win, pick, sub):
    _subtitle(fig, .475, .777, "云底上下各 60 米的回波中位数")
    fig.text(.963, .779, f"单位   {UNIT}", ha="right", color=MID, fontsize=10)
    axes = fig.add_axes([.475, .506, .488, .23])
    axes.set_axis_off()
    xs = [.018, .35, .55, .75, .98]
    axes.add_patch(plt.Rectangle((0, .76), 1, .24, fc="#e9f2f4", ec="none"))
    for j, title in enumerate(["探测顺序", "高度（米）", "下方", "上方", "增强量 Δβ"]):
        axes.text(xs[j], .88, title, color=[MID, MID, BLUE, AMBER, TEAL][j],
                  va="center", ha="right" if j else "left", fontsize=11, weight="bold")
    for i, hit in enumerate(sub.itertuples()):
        def val(x, signed=False):
            if not np.isfinite(x):
                return "—"
            return f"{x*1e6:+.2f}" if signed else f"{x*1e6:.2f}"
        vals = [POINTS[hit.type-1][2], f"{hit.height_m:.1f}", val(hit.beta_below),
                val(hit.beta_above), val(hit.delta_beta, True)]
        y = .64 - .25*i
        for j, s in enumerate(vals):
            axes.text(xs[j], y, s, color=INK if j < 4 else TEAL,
                      ha="right" if j else "left", va="center", fontsize=12,
                      weight="bold" if j == 4 else "normal")
        axes.add_line(Line2D([0, 1], [y-.123]*2, lw=.7, color=RULE))
    usable = sub.loc[sub.delta_beta.notna()]
    if usable.empty:
        fig.text(.475, .366, "上下取样带内的有效回波不足，Δβ 留空。", fontsize=13)
        return

    r = usable.iloc[0]
    h = r.height_m
    use = (win.z_m >= h-HALF_BAND_M) & (win.z_m < h+HALF_BAND_M)
    z = win.z_m[use]
    vals = win.beta[pick, use] * 1e6
    _subtitle(fig, .475, .433, f"{POINTS[int(r.type)-1][2]}的六个取样点")
    fig.text(.963, .435, "虚线为各侧中位数", ha="right", color=MID, fontsize=10)
    ax = fig.add_axes([.493, .16, .453, .228])
    xpos = np.arange(6)
    low, high = min(0, min(vals)), max(0, max(vals))
    span = max(.05, high-low)
    ax.set_xlim(-.62, 5.62)
    ax.set_ylim(low-.22*span if low < 0 else 0, high+.26*span)
    ax.spines["left"].set_visible(False)
    ax.set_yticks([])
    ax.set_xticks(xpos, [f"{a:.0f}" for a in z])
    ax.set_xlabel("距离门中心高度（米）", labelpad=6)
    ax.axhline(0, lw=.75, color=RULE)
    ax.axvline(2.5, color=RULE, lw=1.0)
    for j, color, median in [(0, BLUE, r.beta_below), (3, AMBER, r.beta_above)]:
        ax.bar(xpos[j:j+3], vals[j:j+3], width=.62, color=color, alpha=.87)
        ax.hlines(median*1e6, j-.48, j+2.48, ls="--", lw=1.4, color=INK)
    for a, v in zip(xpos, vals):
        ax.text(a, v+np.copysign(.046*span, v), f"{v:.2f}",
                ha="center", va="bottom" if v >= 0 else "top", fontsize=10.5,
                bbox=dict(fc="white", ec="none", pad=.4, alpha=.9))


def profile_figure(win, pick, top):
    item = win.obs.iloc[pick]
    f = _heading(win, "单时刻垂直廓线与云底回波增强量", f"{item.timestamp_utc:%H:%M:%S}   ·   {QC[item.quality_flag]}")
    _subtitle(f, .063, .777, "实测回波廓线")
    ax = f.add_axes([.073, .16, .347, .58])
    sub = _profile(ax, win, pick, top, detail=True)
    if len(sub):
        _sample_detail(f, win, pick, sub)
        foot = "蓝色为云底下方，橙色为上方。Δβ 为上方中位数减去下方中位数，正负反映局部回波变化。"
    else:
        _subtitle(f, .48, .777, "仪器观测状态")
        rows = [("窗口透过率", f"{item.window_tau:.0f}%"),
                ("激光脉冲能量", f"{item.pulse_energy:.0f}%"),
                ("背景光信号", f"{item.background:.1f} mV"), ("仪器倾角", f"{item.tilt:.0f}°")]
        for j, (k, v) in enumerate(rows):
            f.text(.48, .70-.06*j, k, color=MID, fontsize=12)
            f.text(.955, .70-.06*j, v, ha="right", fontsize=12.5, weight="bold")
        _subtitle(f, .48, .423, "窗口透过率变化（%）")
        status_ax = f.add_axes([.52, .16, .43, .218])
        for block in np.split(np.arange(len(win.obs)), np.flatnonzero(np.diff(win.seconds)>45)+1):
            status_ax.plot(win.obs.timestamp_utc.iloc[block], win.obs.window_tau.iloc[block], color=TEAL, lw=2)
        status_ax.scatter([item.timestamp_utc], [item.window_tau], s=65, c=AMBER, zorder=3)
        status_ax.grid(axis="y", color=RULE)
        _clock(status_ax, win)
        foot = "选定高度范围内无有效云底点，不计算增强量。原始回波和仪器状态仅供观察。"
    f.text(.063, .03, foot, color=MID, fontsize=10.5)
    return f


def render(win, selected, top, folder: Path):
    folder.mkdir(exist_ok=True, parents=True)
    # 微软雅黑的 MERG 字体合并元数据不用于 PDF 字形，保留其他全部字体警告。
    logger = logging.getLogger("fontTools.subset")
    def ignore_merge_table(record):
        return not record.getMessage().startswith("MERG NOT subset;")
    logger.addFilter(ignore_merge_table)
    try:
        with mpl.rc_context(_style()):
            for name, draw, options in [
                ("回波与云底", overview, {}),
                ("垂直廓线", profile_figure, {}),
                ("原始回波", overview, {"overlay": False}),
            ]:
                figure = draw(win, selected, top, **options)
                try:
                    for ext in ("png", "pdf"):
                        figure.savefig(folder / f"{name}.{ext}", dpi=300)
                finally:
                    plt.close(figure)
    finally:
        logger.removeFilter(ignore_merge_table)
