"""按窗口组装每日分阶段 PDF、整月综合图册和离线索引。使用 reportlab、pypdf。"""
from __future__ import annotations

import argparse
import csv
import hashlib
from io import BytesIO
from collections import Counter
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"figures/10_monthly_diagnostics"
WORK=ROOT/"tmp/pdfs/egwu_202611"
PDF=OUT/"output/pdf"
MASTER=PDF/"EGWU_202611_整月综合诊断图册.pdf"
INDEX=OUT/"全月诊断图索引.csv"
DAYS=[f"2026-11-{d:02d}" for d in range(1,31)]


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def catalog():
    with (ROOT/"results/phase4_checks/逐窗核验.csv").open(encoding="utf-8-sig") as f:
        rows=list(csv.DictReader(f))
    assert len(rows)==1438 and len({r["窗口编号"] for r in rows})==1438
    items=[]
    for day in DAYS:
        a,b=[load_json(WORK/f"{kind}_{day}.json") for kind in ("stages","echo")]
        bookpage=1
        for r in rows:
            if not r["报文时刻（UTC）"].startswith(day):
                continue
            key=r["窗口编号"]
            good=r["算法状态"]=="成功"
            meta=a.get(key)
            assert (meta is not None)==good
            if good:
                assert (meta["hits"],meta["layers"],meta["reported"],meta["metar"])==(
                     int(r["云底探测点数"]),int(r["候选层数"]),int(r["入报层数"]),r["算法云组"])
            e=b[key]
            parts={}
            for kind,data in [("stages",meta),("echo",e)]:
                if data:
                    for off,name in enumerate(data["names"]):
                        parts[name]=(kind,data["first"]+off)
            parts=dict(sorted(parts.items()))
            ids=[int(s[:2]) for s in parts]
            assert set(ids)==(set(range(1,6)) if good else {0}) | (
                {6} if int(r["原始观测次数"]) else set()) | (
                {7} if r["分组数少于切片数"]=="是" else set()) | (
                {8} if r["GMM 拆层"]=="是" else set())
            files=[f"逐窗图件/{day}/{key}/{s}.png" for s in parts]
            daily=f"output/pdf/每日图册/EGWU_{day.replace('-','')}.pdf"
            items.append(dict(day=day,key=key,stamp=r["报文时刻（UTC）"],ok=good,
                              label=r["算法云组"] or r["跳过原因"],parts=parts,files=files,
                              number=len(items)+2,first=bookpage,daybook=daily,
                              names=list(parts),ids=ids,profile=e["profile"],top=e["ceiling"],data=r))
            bookpage+=len(parts)
    assert len(items)==1438
    assert Counter(i for t in items for i in t['ids'])=={0:76,1:1362,2:1362,3:1362,4:1362,5:1362,6:1437,7:138,8:33}
    return items


def cover(items):
    from reportlab.pdfgen import canvas
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.lib.colors import HexColor
    from itertools import groupby
    for code,file in [('CN','simsun.ttc'),('EN','times.ttf'),('Bold','timesbd.ttf')]:
        pdfmetrics.registerFont(TTFont(code,'C:/Windows/Fonts/'+file))
    output=BytesIO()
    p=canvas.Canvas(output,pagesize=(1152,648),pageCompression=1)
    ink,muted,teal='#102F48','#426076','#006E6A'
    def put(x,y,msg,sz=16,col=ink,bold=False,align='left'):
        runs=[]
        for cn,letters in groupby(msg,key=lambda s:ord(s)>255):
            font='CN' if cn else 'Bold' if bold else 'EN'
            text=''.join(letters)
            runs.append((font,text,pdfmetrics.stringWidth(text,font,sz)))
        if align=='right':
            x-=sum(v for _,_,v in runs)
        p.setFillColor(HexColor(col))
        for font,text,w in runs:
            p.setFont(font,sz)
            p.drawString(x,y,text)
            if font=='CN' and bold:
                p.drawString(x+.4,y,text)
            x+=w
    def rule(y):
        p.setLineWidth(.8)
        p.setStrokeColor(HexColor('#C8D9E2'))
        p.line(60,y,1092,y)
    put(60,606,'诺索尔特机场   /   EGWU     ·     Vaisala CL31     ·     ampycloud v2.0.0',14,teal,True)
    put(1092,606,'2026 年 11 月    ·    UTC',15,muted,align='right')
    put(60,551,'云层识别综合诊断图册',30,ink,True)
    put(1092,551,'1,438 个常规时刻',21,teal,True,'right')
    rule(522)
    put(60,483,'按日期跳转',18,ink,True)
    put(1092,483,'成功窗口 / 当日常规时刻',15,muted,align='right')
    boxes=[]
    for n,day in enumerate(DAYS):
        rows=[s for s in items if s['day']==day]
        count=sum(s["ok"] for s in rows)
        x,y=60+(n%6)*174,398-(n//6)*74
        p.setStrokeColor(HexColor('#cbdde4'))
        p.setFillColor(HexColor('#F3F9F9' if n%6<5 else '#EEF6F7'))
        p.roundRect(x,y,162,60,5,fill=1,stroke=1)
        put(x+14,y+23,f"{n+1:02d} 日",20,ink,True)
        put(x+147,y+23,f"{count} / {len(rows)}",16,teal,True,'right')
        boxes.append(((x,y,x+162,y+60),rows[0]["number"]-1))
    rule(74)
    put(60,38,'成功 1,362 窗    ·    跳过 76 窗    ·    观测窗口 30 min',14,muted)
    put(1092,38,'缺少常规报文    11 月 9 日 07:20、11 月 26 日 09:20',14,muted,align='right')
    p.showPage()
    p.save()
    output.seek(0)
    return output,boxes


def atlases(items):
    from pypdf import PdfReader,PdfWriter
    from pypdf.annotations import Link
    from pypdf.generic import NameObject,DictionaryObject
    (PDF/"每日图册").mkdir(parents=True,exist_ok=True)
    master=PdfWriter()
    front,boxes=cover(items)
    master.add_page(PdfReader(front).pages[0])
    master.add_metadata({"/Title":"EGWU · 2026 年 11 月云层识别综合诊断图册","/Author":"Northolt CL31"})
    master.add_outline_item('日期目录',0)
    for day in DAYS:
        current=[i for i in items if i['day']==day]
        readers={k:PdfReader(WORK/f"{k}_{day}.pdf") for k in ('stages','echo')}
        pages=PdfWriter()
        pages.add_metadata({"/Title":f"云层识别逐窗诊断 · {day} UTC","/Author":"Northolt CL31"})
        target=OUT/current[0]["daybook"]
        bookmark=master.add_outline_item(f"{day} UTC",len(master.pages),is_open=False)
        for item in current:
            assert item["number"]==len(master.pages)+1 and item["first"]==len(pages.pages)+1
            name=item['stamp'][11:]+"   "+item['label']
            for label,(kind,k) in item['parts'].items():
                page=readers[kind].pages[k]
                assert float(page.mediabox.width)==1152 and float(page.mediabox.height)==648
                pages.add_page(page)
                if not label.startswith(('05_','00_')):
                    continue
                if label.startswith('00_'):
                    # 状态页没有图像，剔除同一日其他页的热力图资源。
                    resources=DictionaryObject(page["/Resources"])
                    if not resources['/XObject'] or b' Do' not in page.get_contents().get_data():
                        resources[NameObject('/XObject')]=DictionaryObject()
                    page[NameObject('/Resources')]=resources
                master.add_page(page)
                master.add_outline_item(name,len(master.pages)-1,parent=bookmark)
            pages.add_outline_item(name,item['first']-1)
        assert len(pages.pages)==sum(len(r.pages) for r in readers.values())
        pages.write(str(target))
        pages.close()
        print(day,len(current),'windows',len(PdfReader(target).pages),'pages',flush=True)
    assert len(master.pages)==1439
    for rect,idx in boxes:
        master.add_annotation(0,Link(rect=rect,target_page_index=idx))
    master.write(str(MASTER))
    master.close()
    verify=PdfReader(MASTER)
    assert len(verify.pages)==1439 and len(verify.pages[0]["/Annots"])==30
    print('master',len(verify.pages),MASTER.stat().st_size,flush=True)


def finish(items):
    info=[]
    manifest={}
    pdfbytes=0
    for d in DAYS:
        for k in ['stages','echo']:
            for path,length,sha in load_json(WORK/f"png_{k}_{d}.json"):
                assert path not in manifest and (OUT/path).stat().st_size==length
                manifest[path]=(length,sha)
    assert len(manifest)==8494
    assert set(manifest)=={path for t in items for path in t['files']}
    assert len(list((OUT/'逐窗图件').rglob('*.png')))==len(manifest)
    assert not list((OUT/'逐窗图件').rglob('*.part'))
    for t in items:
        r=t["data"]
        paths={k:v for k,v in zip(t['ids'],t['files'])}
        one=dict(r)
        one.update({"垂直廓线时刻（UTC）":t["profile"],"回波显示上限（米）":t["top"],
                    "整月综合图册页码":t["number"],"每日图册":t["daybook"],
                    "每日图册起始页":t["first"],"每日图册结束页":t["first"]+len(paths)-1,
                    "图件数":len(paths)})
        for i,kind in enumerate(["未运行诊断","原始探测点","云层切片","云层分组","最终分层","综合诊断","回波与廓线","分组合并对照","GMM拆层对照"]):
            one[kind+"图"]=paths.get(i,'')
        info.append(one)
    with INDEX.open('w',encoding='utf-8-sig',newline='') as f:
        out=csv.DictWriter(f,fieldnames=list(info[0]))
        out.writeheader()
        out.writerows(info)
    payload=[{k:s[k] for k in ("stamp","label","key","number","first","daybook","ids","files","ok","profile")} |
             {"count":s['data']["候选层数"],"hits":int(s["data"]["云底探测点数"]),
              "warning":bool(s['data']['运行警告']),"limited":int(s['data']['距离门不足点数'] or 0)}
             for s in items]
    template=Path(__file__).with_name('month_gallery.html').read_text('utf-8')
    html=OUT/'浏览全部诊断图.html'
    html.write_text(template.replace('__MONTH_DATA__',json.dumps(payload,ensure_ascii=False,separators=(',',':')).replace('<',r'\u003c')),encoding='utf-8')
    for p in [INDEX,html,MASTER,*sorted((PDF/'每日图册').glob('*.pdf'))]:
        manifest[p.relative_to(OUT).as_posix()]=(p.stat().st_size,hashlib.sha256(p.read_bytes()).hexdigest())
        if p.suffix=='.pdf':
            pdfbytes+=p.stat().st_size
    with (OUT/'图件校验值.csv').open('w',encoding='utf-8-sig',newline='') as f:
        out=csv.writer(f)
        out.writerow(["文件","字节数","SHA256"])
        out.writerows((path,*manifest[path]) for path in sorted(manifest))
    print(len(items),"windows",len(manifest),"files",sum(x[0] for x in manifest.values()),"PDF bytes",pdfbytes)


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("mode",choices=["pdf","index"])
    args=cli.parse_args()
    (atlases if args.mode=="pdf" else finish)(catalog())
