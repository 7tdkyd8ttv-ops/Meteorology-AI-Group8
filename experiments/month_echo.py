"""月度诊断的实测回波、代表时刻垂直廓线及未运行说明。"""
import math
import numpy as np
import pandas as pd
from matplotlib.ticker import MaxNLocator
from . import backscatter as bs, backscatter_plot as bp, plot_diagnostics as pg, config as cfg

OBS = None
SKIPS={"NO_RAW_DATA":"无原始观测","RAW_SHORTAGE":"原始采样不足","QC_SHORTAGE":"质量控制后观测不足"}
QC_COLORS={"CLOUD":"#077c79","NO_DETECTION":"#80bfcd","VV_CANDIDATE":"#b18cd7",
           "INSTRUMENT_ISSUE":"#da7549","VV_AND_INSTRUMENT":"#da7549"}
GRAY="#e1e8ed"


def clock(ax,m):
    times=pd.date_range(m.window_start, m.window_end, periods=7)
    ax.set_xticks(np.arange(0,1801,300),times.strftime("%H:%M"))
    ax.set_xlim(0,1800)
    ax.set_xlabel("观测时刻（UTC）",color=pg.INK,labelpad=7)


def heading(m,title):
    return pg._heading({"start":m.window_start[:16],"valid":m.valid}, title,
                       m.ampycloud_metar if m.status=="OK" else "未运行")


def bottom(fig,m):
    pg._line(fig,.053,.952,.093)
    pg._text(fig,.053,.051,f"有效观测 {m.n_obs_valid} / {m.n_obs_raw} 次    ·    "
             f"云底点 {m.n_cloud_hits} 个    ·    正常未检出 {m.n_no_detection} 次",13,pg.MUTED)


def no_run(m,w):
    f=heading(m,"观测窗口与跳过原因")
    pg._text(f,.053,.751,SKIPS[m.skip_reason],19,pg.INK,bold=True)
    pg._text(f,.951,.751,"最低要求   54 次有效观测",15,pg.MUTED,align="right")
    for x,k,n in zip([.057,.28,.52,.756],
                      ["原始观测","有效观测","疑似垂直能见度","仪器异常"],
                      [m.n_obs_raw,m.n_obs_valid,m.n_vv_candidate,m.n_instrument_issue]):
        pg._text(f,x,.637,k,15,pg.MUTED)
        pg._text(f,x,.566,f"{n} 次",23,pg.TEAL,bold=True)
    ax=f.add_axes([.066,.35,.873,.097])
    ax.set_facecolor(GRAY)
    ax.set_ylim(0,1)
    ax.set_yticks([])
    clock(ax,m)
    if w is None:
        ax.text(.5,.5,"本窗口无原始观测",ha="center",va="center",transform=ax.transAxes,fontsize=16)
    else:
        lo,hi=w.time_cells()
        intervals={}
        for a,b,q in zip(lo,hi,w.obs.quality_flag):
            intervals.setdefault(QC_COLORS[q],[]).append((a,b-a))
        for color,portion in intervals.items():
            ax.broken_barh(portion,(0,1),facecolors=color,linewidth=0)
        for j,(label,color) in enumerate([("检出云底",QC_COLORS["CLOUD"]),("正常未检出",QC_COLORS["NO_DETECTION"]),
                                         ("疑似垂直能见度",QC_COLORS["VV_CANDIDATE"]),
                                         ("仪器异常或重叠",QC_COLORS["INSTRUMENT_ISSUE"]),("断测",GRAY)]):
            x=.058+j*.189
            f.add_artist(pg.plt.Rectangle((x,.157),.022,.017,transform=f.transFigure,fc=color,ec="none"))
            pg._text(f,x+.032,.166,label,13,pg.INK)
    pg._line(f,.053,.952,.093)
    pg._text(f,.053,.051,"此时刻未进行云层识别，云组留空",13,pg.MUTED)
    right=f"疑似垂直能见度与仪器异常重叠   {m.n_vv_and_issue} 次" if m.n_vv_and_issue else "窗口长度   30 min"
    pg._text(f,.951,.051,right,13,pg.MUTED,align="right")
    return f


def outlined(ax,x,y,k,size):
    return ax.plot(x,y,ls="none",marker=pg.SYMBOLS[k-1],ms=size,
                   markerfacecolor="none",markeredgecolor=pg.WHITE,markeredgewidth=1.1,
                   path_effects=pg.OUTLINE,zorder=6,clip_on=False)


def heat(f,ax,w,m,sel,top):
    cmap,norm=bp._color()
    # 每列覆盖 0.5 s。观测整数秒的相邻中点均能准确落在像素边界。
    left,right=w.time_cells()
    t=np.arange(.25,1800,.5)
    ids=np.minimum(np.searchsorted(right,t),len(right)-1)
    valid=(t>=left[ids])&(t<=right[ids])
    n=int(top//bs.GATE_M)
    data=np.arcsinh(w.beta[:,:n]*1.e6/bs.SOFT)
    rgba=cmap(norm(data),bytes=True)
    rgb=rgba[ids,:,:3].copy()
    rgb[~valid]=[225,232,237]
    ax.imshow(rgb.transpose(1,0,2),origin="lower",extent=(0,1800,0,top),
              aspect="auto",interpolation="none")
    clock(ax,m)
    ax.set_ylabel("高度（米）",labelpad=7)
    ax.set_ylim(0,top)
    ax.yaxis.set_major_locator(MaxNLocator(nbins=6))
    ax.grid(True,color=pg.INK,alpha=.1,linewidth=.6)
    ax.axvline(w.seconds[sel],color="#10283d",lw=2.0,zorder=3)
    ax.axvline(w.seconds[sel],color="white",lw=1.25,ls=(0,(5,4)),zorder=4)
    for i,q in enumerate(w.obs.quality_flag):
        if not w.obs.valid_observation.iloc[i]:
            ax.axvspan(left[i],right[i],.975,1,fc=QC_COLORS[q],lw=0,zorder=4)
    for k,hits in w.hits.groupby("type"):
        outlined(ax,w.seconds[hits["sample"].to_numpy()],hits.height_m,k,6.5 if k==1 else 7.3)
    cb=f.add_axes([.603,.281,.017,.426])
    cb.imshow(cmap(np.linspace(0.,1.,len(bs.PALETTE)),bytes=True)[:,:3].reshape(-1,1,3),
              origin="lower",extent=(0,1,0,1),aspect="auto",interpolation="none")
    cb.set_xticks([])
    cb.set_yticks(norm(np.arcsinh(np.asarray(bs.COLOR_TICKS)/bs.SOFT)),[str(n) for n in bs.COLOR_TICKS])
    cb.yaxis.tick_right()
    cb.tick_params(axis="y",length=4,pad=5,direction="in",labelsize=11.5)
    for spine in cb.spines.values():
        spine.set_visible(True)
        spine.set_linewidth(.6)
        spine.set_color(pg.MUTED)
    pg._text(f,.6115,.751,"β",15,pg.INK,align="center",bold=True)


def profile(ax,w,sel,top):
    x,z=w.beta[sel]*1.e6,w.z_m
    keep=(z<=top)&np.isfinite(x)
    shown=x[keep]
    xmin,xmax=(min(0.,shown.min()),max(0.,shown.max())) if shown.size else (-1.,1.)
    span=max(.25,xmax-xmin)
    ax.set_xlim(xmin-.085*span,xmax+.49*span)
    ax.set_ylim(0,top)
    ax.set_facecolor("#f8fbfc")
    ax.xaxis.set_major_locator(MaxNLocator(nbins=4))
    ax.yaxis.set_major_locator(MaxNLocator(nbins=6))
    ax.tick_params(labelsize=12)
    ax.set_xlabel(f"β（{bs.UNIT}）",labelpad=7)
    ax.grid(True,color=pg.RULE,lw=.5)
    ax.plot(x,z,color="#07697a",lw=1.7,zorder=4)
    if not shown.size:
        ax.text(.5,.5,"廓线缺测",ha="center",va="center",transform=ax.transAxes)
    hits=w.hits.loc[w.hits["sample"].eq(sel)]
    labels=pg._spread(hits.height_m.tolist(),.04*top,.96*top,preferred=.079*top)
    for r,lab in zip(hits.itertuples(),labels):
        h=r.height_m
        ax.axhspan(h-60,h,fc=bp.BLUE,alpha=.10,lw=0)
        ax.axhspan(h,h+60,fc=bp.AMBER,alpha=.10,lw=0)
        gates=(z>=h-60)&(z<h+60)&keep
        outlined(ax,x[gates],z[gates],1,4.2)
        ax.axhline(h,color=pg.MUTED,ls="--",lw=.75)
        ax.annotate(f"{h:.0f} m",xy=(.72,h),xycoords=ax.get_yaxis_transform(),
                    xytext=(.985,lab),textcoords=ax.get_yaxis_transform(),
                    va="center",ha="right",fontsize=12,weight="bold",zorder=9,
                    bbox=dict(boxstyle="square,pad=.17",fc="white",ec="none",alpha=.94),
                    arrowprops=dict(arrowstyle="-",lw=.8,color=pg.INK) if abs(lab-h)>1 else None)
    return hits


def echo_figure(m,w,pick,top):
    f=heading(m,"后向散射回波与垂直廓线")
    pg._text(f,.059,.751,"时间—高度回波",16,bold=True)
    for k,x in enumerate((.287,.391,.495),1):
        if (w.hits.type==k).any():
            pg._mark(f,x,.751,k,7)
            pg._text(f,x+.013,.751,["第一云底","第二云底","第三云底"][k-1],12,pg.MUTED)
    pg._text(f,.722,.751,"垂直廓线",16,bold=True)
    selected=w.obs.iloc[pick]
    pg._text(f,.948,.751,f"{selected.timestamp_utc:%H:%M:%S} UTC",14,pg.TEAL,align="right",bold=True)
    heat(f,f.add_axes([.075,.281,.51,.426]),w,m,pick,top)
    hits=profile(f.add_axes([.717,.281,.232,.426]),w,pick,top)
    pg._text(f,.055,.141,f"衰减后向散射系数 β（{bs.UNIT}）",12.5,pg.MUTED)
    if len(hits):
        for i,h in enumerate(hits.itertuples()):
            x=.40+i*.192
            pg._mark(f,x,.145,h.type,6.7)
            value=f"{h.delta_beta*1e6:+.2f}" if np.isfinite(h.delta_beta) else "—"
            pg._text(f,x+.014,.142,f"{h.height_m:.1f} m   Δβ {value}",12.5,pg.TEAL,bold=True)
    else:
        pg._text(f,.95,.141,bs.QC[selected.quality_flag],13,pg.TEAL,bold=True,align="right")
    bottom(f,m)
    if not w.obs.valid_observation.all():
        text="紫条为疑似垂直能见度，红条为仪器异常，灰色为缺测"
    elif len(hits) and hits.delta_beta.isna().any():
        text="取样带内有效距离门不足，Δβ 留空"
    elif len(hits):
        text="蓝色与橙色分别标出云底下方与上方 60 m 取样带"
    else:
        text="未检出云底" if m.status=="OK" else "未达运行条件"
    pg._text(f,.952,.051,text,12,pg.MUTED,align="right")
    return f


def echo_pages(m,book):
    global OBS
    if OBS is None:
        OBS=bs.observation_index()
    w=bs.load_window(m.valid,OBS) if m.n_obs_raw else None
    if w is not None:
        assert len(w.obs)==m.n_obs_raw and len(w.hits)==m.n_cloud_hits
        assert w.obs.valid_observation.sum()==m.n_obs_valid
        if m.status=="OK":
            assert w.hits.delta_beta.notna().sum()==m.n_echo_usable
    out={"names":[],"profile":"","ceiling":None}
    def add(fig,name):
        try:
            book.savefig(fig)
            out["names"].append(name)
        finally:
            pg.plt.close(fig)
    if m.status!="OK":
        add(no_run(m,w),"00_未运行诊断")
    if w is not None:
        pick=w.profile_index()
        top=min(7700,max(600,200*math.ceil((w.hits.height_m.max()+160)/200))) if len(w.hits) else 7700
        out["profile"]=w.obs.iloc[pick].timestamp_utc.strftime("%Y-%m-%d %H:%M:%S")
        out["ceiling"]=top
        add(echo_figure(m,w,pick,top),"06_回波与廓线")
    return out
