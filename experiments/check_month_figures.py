"""从已导出的文件检查每一页的时刻、结论、图种、入口链接和像素尺寸。"""

from concurrent.futures import ProcessPoolExecutor
import csv
from datetime import datetime,timedelta
import hashlib
from pathlib import Path
from collections import Counter
import json
import re

from PIL import Image
from pypdf import PdfReader
import pypdfium2 as pdfium

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"figures/10_monthly_diagnostics"
MASTER=OUT/"output/pdf/EGWU_202611_整月综合诊断图册.pdf"
TITLES=("观测窗口与跳过原因","原始探测点","云层切片","云层分组","最终分层","云层识别综合诊断","后向散射回波与垂直廓线","分组合并对照","GMM拆层对照")


def read(path):
    with path.open(encoding="utf-8-sig",newline="") as f:
        return list(csv.DictReader(f))


def inspect_page(pdf,num,row,code):
    page=pdf[num-1]
    assert page.get_size()==(1152.,648.)
    txt=page.get_textpage()
    string="".join(txt.get_text_bounded().split())
    txt.close()
    end=datetime.fromisoformat(row["报文时刻（UTC）"])
    begin=end-timedelta(minutes=30)
    period=begin.strftime("%Y-%m-%d%H:%M")+"–"+end.strftime("%H:%M" if end.date()==begin.date() else "%Y-%m-%d%H:%M")+"UTC"
    problems=[]
    match=[period,TITLES[code],"EGWU","CL31"]
    if code==0 or code>=4:
        match.append(row["算法云组"].replace(" ","") or "未运行")
    if code==6:
        match.append(row["垂直廓线时刻（UTC）"][-8:]+"UTC")
    for s in match:
        if s not in string:
            problems.append((row["窗口编号"],code,num,s,string[:430]))
    bmp=page.render(scale=.23,rev_byteorder=True)
    sample=bmp.to_pil()
    if not any(lo<120 and hi>240 for lo,hi in sample.getextrema()):
        problems.append((row["窗口编号"],code,num,"empty"))
    sample.close()
    bmp.close()
    page.close()
    return problems


def verify_day(entries):
    path=OUT/entries[0]["每日图册"]
    errors=[]
    counts=Counter()
    with pdfium.PdfDocument(path) as doc:
        page=0
        for e in entries:
            assert page+1==int(e["每日图册起始页"])
            imgs=[OUT/v for v in e.values() if isinstance(v,str) and v.endswith(".png")]
            assert len(imgs)==int(e['图件数'])
            for img in imgs:
                code=int(img.name[:2])
                assert img.parent.name==e["窗口编号"]
                assert hashlib.sha256(img.read_bytes()).hexdigest()==e['hashes'][code]
                with Image.open(img) as pic:
                    assert pic.size==(4800,2700) and round(pic.info['dpi'][0])==300
                    pic.verify()
                counts[code]+=1
                page+=1
                errors.extend(inspect_page(doc,page,e,code))
            assert page==int(e["每日图册结束页"])
        assert page==len(doc)
    return path.name,counts,errors


def main():
    items=read(OUT/"全月诊断图索引.csv")
    formal=read(ROOT/"results/standard/window_summary.csv")
    assert len(items)==len(formal)==1438
    hashes={r['文件']:r['SHA256'] for r in read(OUT/"图件校验值.csv")}
    for file,digest in hashes.items():
        if not file.endswith('.png'):
            assert hashlib.sha256((OUT/file).read_bytes()).hexdigest()==digest
    perday={}
    for r,s in zip(items,formal):
        assert r["窗口编号"]==s["window_id"] and r["报文时刻（UTC）"]==s["valid"]
        assert r["算法云组"]==s["ampycloud_metar"]
        assert (r["算法状态"]=="成功")== (s["status"]=="OK")
        assert bool(r["垂直廓线时刻（UTC）"])==(int(s["n_obs_raw"])>0)
        assert bool(r['分组合并对照图'])==(s["status"]=="OK" and int(s["n_slices"])>int(s["n_groups"]))
        assert bool(r['GMM拆层对照图'])==(s["gmm_split"]=="True")
        r['hashes']={int(Path(f).name[:2]):hashes[f] for f in r.values() if f.endswith(".png")}
        perday.setdefault(s["valid"][:10],[]).append(r)
    assert len(perday)==30
    summary={};allbad=[];full=Counter()
    with ProcessPoolExecutor(max_workers=7) as pool:
        for name,cnt,err in pool.map(verify_day,perday.values()):
            summary[name]=sum(cnt.values())
            full.update(cnt)
            allbad.extend(err)
            print(name,summary[name],'mismatches',len(err),flush=True)
    assert sum(full.values())==8494
    with pdfium.PdfDocument(MASTER) as doc:
        assert len(doc)==1439
        for i,row in enumerate(items,2):
            assert int(row["整月综合图册页码"])==i
            allbad.extend(inspect_page(doc,i,row,5 if row['算法状态']=='成功' else 0))
    reader=PdfReader(MASTER)
    ann=reader.pages[0]['/Annots']
    assert len(ann)==30
    for v,dayrows in zip(ann,perday.values()):
        page=v.get_object()['/Dest'][0].get_object()
        assert reader.get_page_number(page)+1==int(dayrows[0]['整月综合图册页码'])
    print("ALL",sum(full.values()),"windows",len(items),"master",len(reader.pages),"errors",len(allbad),flush=True)
    if allbad:
        print(allbad[:4],flush=True)
        raise ValueError("PDF page mismatches")
    results={"常规时刻":len(items),"成功窗口":full[5],"未运行窗口":full[0],"PNG总数":sum(full.values()),
             "各类图件":{TITLES[c]:full[c] for c in sorted(full)},"图幅像素":[4800,2700],"分辨率":300,
             "整月图册页数":len(reader.pages),"可跳转日期":len(ann),"每日图册页数":summary,
             "核验异常数":len(allbad)}
    (OUT/"图件核验.json").write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding="utf-8")


if __name__=='__main__':
    main()
