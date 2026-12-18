'use strict';
const $=id=>document.getElementById(id);
const cfg=JSON.parse($('config').textContent), saved=cfg.archive;
let result, index=0, view, tab='echo', serial=0, pollId, toastId, runStarted=0, busy=false;
let selectedSecond=null;
let activeRun=null;
const row=()=>result.rows[index], mode=()=>document.querySelector('[name="mode"]:checked').value;
const offline=Boolean(saved);
document.body.classList.toggle('offline',offline);
const text=(el,value)=>{el.textContent=value};
function error(message=''){
 $('error').hidden=!message;text($('error'),message);
}
function toast(message){
 clearTimeout(toastId);text($('toast'),message);$('toast').hidden=false;
 toastId=setTimeout(()=>$('toast').hidden=true,3200);
}
function screen(which){
 for(const id of ['working','setup','dashboard'])$(id).hidden=which!==id;
 const show=which==='dashboard';
 $('historyBtn').disabled=which==='working';$('quit').disabled=which==='working';
 $('newBtn').hidden=$('exports').hidden=!show;
 $('backToResult').hidden=!result;
 $('exports').open=false;
 if(!show)pause();
 window.scrollTo(0,0);
}
async function request(path,opts={},binary=false){
 const headers={'X-Console-Token':cfg.token,...opts.headers};
 let res;
 try{res=await fetch('/api/'+path,{...opts,headers})}
 catch{throw new Error('本机服务连接中断，请检查启动窗口是否仍在运行。')}
 if(!res.ok)throw new Error((await res.json()).error||'本机请求未完成');
 return binary?res.blob():res.json();
}
async function confirmAction(title,body,btn){
 const d=$('confirm');
 text($('confirmTitle'),title);text($('confirmText'),body);text($('approve'),btn);
 d.returnValue='';d.showModal();
 return new Promise(resolve=>d.addEventListener('close',()=>resolve(d.returnValue==='yes'),{once:true}));
}
$('approve').onclick=()=>$('confirm').close('yes');
document.querySelectorAll('.close').forEach(b=>b.onclick=()=>b.closest('dialog').close(''));
function updateRange(){
 const interval=mode()==='interval';
 $('pickFiles').hidden=!interval;
 $('browse').classList.toggle('primary',!interval);
 error();
}
document.querySelectorAll('[name=mode]').forEach(b=>b.onchange=updateRange);
function resetOptions(){
 document.querySelector('[name=mode][value=interval]').checked=true;
 updateRange();
}
let pending=null;
function runError(message=''){
 $('runError').hidden=!message;text($('runError'),message);
}
function refreshFiles(){
 const {files,source,name}=pending;
 const manual=source==='files';
 $('appendFiles').hidden=$('fileList').hidden=!manual;
 $('fileList').replaceChildren();
 const count=files.length+' 个文件';
 let desc=manual?'已选 '+count:name+(files.length?'　·　'+count:'');
 if(mode()==='all')desc+='　·　全部匹配窗口';
 text($('selection'),desc);
 $('runNow').disabled=manual&&!files.length;
 if(!manual)return;
 for(const [i,file] of files.entries()){
  const li=document.createElement('li'),label=document.createElement('span'),remove=document.createElement('button');
  text(label,file.name);text(remove,'×');remove.className='remove';remove.title='移除文件';
  remove.setAttribute('aria-label','移除 '+file.name);
  remove.onclick=()=>{files.splice(i,1);runError();refreshFiles()};
  li.append(label,remove);$('fileList').append(li);
 }
}
function addPeriod(){
 const item=$('period').content.firstElementChild.cloneNode(true);
 const [a,b]=item.querySelectorAll('input');
 a.onchange=()=>{if(a.value&&!b.value)b.value=a.value;runError()};
 b.onchange=()=>runError();
 const remove=item.querySelector('button');
 remove.hidden=pending.source!=='files'&&!$('periodList').children.length;
 remove.onclick=()=>{item.remove();runError()};
 $('periodList').append(item);
}
$('addPeriod').onclick=addPeriod;
function prepare(source,files=[],name='项目输入数据'){
 if(busy)return;
 pending={source,files,name};
 error();runError();
 $('periodList').replaceChildren();
 $('periods').hidden=mode()==='all';
 if(mode()==='interval'&&source!=='files')addPeriod();
 refreshFiles();
 $('runDialog').showModal();
}
$('runDialog').addEventListener('close',()=>{pending=null});
$('pickFiles').onclick=$('appendFiles').onclick=()=>$('files').click();
$('browse').onclick=()=>$('folder').click();
$('project').onclick=()=>prepare('project');
$('folder').onchange=()=>{
 const files=Array.from($('folder').files).filter(f=>/\.nc$/i.test(f.name));
 $('folder').value='';
 if(!files.length){error('所选文件夹中没有 .nc 小时文件。');return}
 prepare('folder',files,files[0].webkitRelativePath.split('/')[0]);
};
$('files').onchange=()=>{
 const incoming=Array.from($('files').files);$('files').value='';
 if(!incoming.length)return;
 const append=$('runDialog').open;
 const fail=append?runError:error;
 if(incoming.some(f=>!/\.nc$/i.test(f.name))){fail('请选择 .nc 小时文件。');return}
 const unique=new Map();
 for(const file of [...(append?pending.files:[]),...incoming]){
  const key=file.name.toLowerCase(), prior=unique.get(key);
  if(prior&&(prior.size!==file.size||prior.lastModified!==file.lastModified)){
   fail('同名文件内容可能不同，请核对 '+file.name);return;
  }
  unique.set(key,file);
 }
 const files=[...unique.values()].sort((a,b)=>a.name.localeCompare(b.name));
 if(append){pending.files=files;runError();refreshFiles()}
 else prepare('files',files,'所选文件');
};
$('runNow').onclick=()=>{
 if(!pending||busy)return;
 const {source,files,name}=pending;
 const opts={mode:mode(),source,name,files:files.map(f=>[f.name,f.size]),confirmed:true};
 if(source==='files'){
  if(!files.length){runError('请至少选择一个 .nc 文件。');return}
  opts.name='指定文件（'+files.length+' 个）';
 }
 if(opts.mode==='interval'){
  opts.intervals=[];
  for(const item of $('periodList').children){
   const [a,b]=item.querySelectorAll('input');
   if(!a.checkValidity()||!b.checkValidity()||a.value>b.value){
    runError('请填写 2026 年 11 月内起止顺序有效的 UTC 时段。');return;
   }
   opts.intervals.push({start:a.value,end:b.value});
  }
  if(!opts.intervals.length&&source!=='files'){runError('请选择报文时段。');return}
 }
 $('runDialog').close();
 submit(opts,files);
};
async function submit(opts,files){
 error();
 try{
  const meta=new TextEncoder().encode(JSON.stringify(opts));
  busy=true;screen('working');
  report({source:opts.name,started:Date.now()/1000,progress:0,phase:'准备原始数据',detail:files.length?files.length+' 个 NetCDF 文件':'读取项目内的输入数据'});
  $('cancel').disabled=true;
  const answer=await request('run',{method:'POST',headers:{'X-Meta-Length':String(meta.length)},
   body:new Blob([meta,...files],{type:'application/octet-stream'})});
  watch(answer.id);
 }catch(e){busy=false;screen('setup');error(e.message)}
}
function report(s){
 runStarted=s.started;
 text($('phase'),s.phase);text($('pct'),s.progress+'%');text($('activity'),s.detail);
 text($('sourceName'),s.source);$('progress').value=s.progress;
 tick();
}
function tick(){
 const elapsed=Math.max(0,Math.floor(Date.now()/1000-runStarted));
 if(busy)text($('timer'),Math.floor(elapsed/60)+' 分 '+elapsed%60+' 秒');
}
if(!offline)setInterval(tick,1000);
function watch(id){
 clearTimeout(pollId);
 activeRun=id;
 busy=true;screen('working');$('cancel').disabled=false;
 async function check(){
  try{
   const s=await request('state');
   if(s.id!==id)throw new Error('任务已切换，请通过运行记录查看结果。');
   if(s.state==='busy'){report(s);pollId=setTimeout(check,300);return}
   busy=false;resetOptions();
   if(s.state==='done'){await openResult(id);return}
   await setup();
   if(s.state==='cancelled')toast('已停止本次实验');else error(s.detail);
  }catch(e){busy=false;screen('setup');error(e.message)}
 }
 check();
}
$('cancel').onclick=async()=>{
 $('cancel').disabled=true;
 try{await request('cancel',{method:'POST',headers:{'X-Run-ID':activeRun}});toast('正在停止实验')}
 catch(e){error(e.message)}
};
async function setup(){
 screen('setup');error();resetOptions();
 const items=await request('history');
 $('recent').hidden=!items.length;
 if(items.length){
  const h=items[0];text($('last'),h.date+'　'+h.source+'　·　'+h.n+' 窗');
  $('last').onclick=()=>openResult(h.id).catch(e=>error(e.message));
 }
}
$('newBtn').onclick=()=>setup().catch(e=>error(e.message));
$('backToResult').onclick=()=>{error();screen('dashboard');show(tab)};
$('historyBtn').onclick=async()=>{
 try{
  const items=await request('history'),list=$('historyList');list.replaceChildren();
  if(!items.length)text(list,'还没有已完成的实验');
  for(const h of items){
   const b=document.createElement('button'),desc=document.createElement('span');
   text(b,h.date+'　·　'+h.mode+'　·　'+h.ready+' / '+h.n+' 窗达标');
   text(desc,h.source);b.append(desc);
   b.onclick=()=>{$('history').close();openResult(h.id).catch(e=>error(e.message))};
   list.append(b);
  }
  $('history').showModal();
 }catch(e){error(e.message)}
};
$('quit').onclick=async()=>{
 if(!await confirmAction('退出控制台','已完成的实验会保留在运行记录中。','退出'))return;
 try{await request('quit',{method:'POST'});screen('closed');text($('connection'),'已退出');
  document.querySelectorAll('.online').forEach(b=>b.hidden=true);error('本机服务已关闭，可以关闭此页面。')}
 catch(e){error(e.message)}
};
function tag(r){
 if(r.status==='ERROR')return '算法异常';
 if(r.status!=='OK')return r.reason||'未达标';
 if(r.split)return 'GMM 拆层';
 if(r.groups<r.slices)return '分组合并';
 if(!r.points)return '未检出云底';
 return r.layers+' 个候选层';
}
function period(r){
 const end=r.valid.slice(r.valid.slice(0,10)===r.start.slice(0,10)?11:5);
 return r.start+'–'+end+' UTC';
}
function windowOptions(compact){
 const select=$('window');
 select.replaceChildren(...result.rows.map((r,i)=>new Option(period(r)+(compact?'':'　'+tag(r)),i)));
 select.value=String(index);
}
async function openResult(id){
 const next=offline?saved.result:await request('result/'+id);
 result=next;error();screen('dashboard');
 const rows=result.rows;
 text($('num'),rows.length);$('filter').value='all';
 windowOptions(false);
 text($('offlineBtn'),result.offline?'离线演示 HTML':'本窗离线演示 HTML');
 const first=rows.findIndex(r=>r.split&&r.echo);
 const ok=rows.findIndex(r=>r.status==='OK');
 tab='echo';
 await choose(first>=0?first:Math.max(0,ok));
}
function stats(){
 const rows=result.rows;
 const metrics=[['原始文件',result.files],['窗口数',rows.length],['识别成功',rows.filter(r=>r.status==='OK').length],
  ['分组合并',rows.filter(r=>r.groups<r.slices).length],['GMM 拆层',rows.filter(r=>r.split).length]];
 $('stats').replaceChildren();
 for(const [label,value] of metrics){
  const d=document.createElement('div'),b=document.createElement('b');
  text(d,label);text(b,value);d.append(b);$('stats').append(d);
 }
 text($('summary'),result.source+'　·　'+result.mode+'　·　'+result.ready+' 窗达标');
 $('rows').replaceChildren();
 const filter=$('filter').value;
 for(const [i,r] of rows.entries()){
  if(!({all:true,merge:r.groups<r.slices,split:r.split,none:r.status==='OK'&&!r.points,
        invalid:r.status!=='OK'||r.issues.length}[filter]))continue;
  const tr=document.createElement('tr');if(i===index)tr.className='current';
  const label=r.issues.length&&r.status==='OK'?tag(r)+' · 诊断异常':tag(r);
  const fields=[r.valid,r.n+' / '+r.raw,r.points,r.slices,r.groups,r.layers,r.reported,r.message||'—',label];
  for(const [j,v] of fields.entries()){
   const cell=document.createElement('td');
   if(j===0){
    const button=document.createElement('button');button.className='link';text(button,v);cell.append(button);
   }else text(cell,v??'—');
   tr.append(cell);
  }
  tr.onclick=()=>{tab='echo';choose(i)};$('rows').append(tr);
 }
 if(!$('rows').children.length){
  const cell=$('rows').insertRow().insertCell();cell.colSpan=9;text(cell,'没有符合条件的窗口');
 }
}
$('filter').onchange=stats;
function pause(){
 const frame=$('stagesFrame');
 if(frame?.contentWindow?.pausePlayback)frame.contentWindow.pausePlayback();
}
function resize(frame){
 const doc=frame.contentDocument,main=doc?.querySelector('main');
 if(!main||frame.classList.contains('sleep'))return;
 const full=frame.id==='stagesFrame';
 const height=window.innerHeight-$('plots').offsetTop;
 const space=window.innerWidth<950?(full?350:310):Math.max(full?300:235,Math.min(full?720:560,height-(full?147:345)));
 doc.documentElement.style.setProperty('--plot-px',space+'px');
 frame.style.height=Math.ceil(main.getBoundingClientRect().height+3)+'px';
}
window.addEventListener('resize',()=>{for(const f of document.querySelectorAll('iframe'))resize(f)});
function buildFrame(kind){
 const frame=document.createElement('iframe'),isEcho=kind==='echo';
 const name=kind+'Frame';frame.id=name;frame.title=isEcho?'回波与云层':'云层识别四阶段';
 const input=isEcho?{...cfg.echo,cases:[view.echo]}:[view.stages];
 const style='<style>'+cfg.embedded+'</style>';
 const template=isEcho?cfg.echoes:cfg.stages;
 const data=JSON.stringify(input).replaceAll('<','\\u003c');
 frame.srcdoc=template.replace('</style>','</style>'+style).replace(isEcho?'__CL31_DATA__':'__CASES__',()=>data);
 frame.onload=()=>{
  const doc=frame.contentDocument;
  if(!doc?.querySelector('main'))return;
  const ro=new ResizeObserver(()=>resize(frame));ro.observe(doc.querySelector('main'));
  frame._observe=ro;
  if(!isEcho){
   doc.getElementById('plot').addEventListener('pointerdown',()=>{
    const sample=doc.getElementById('sample');
    if(!sample.hidden)selectedSecond=sample.querySelector('time')?.textContent;
   });
  }
  resize(frame);
  if(isEcho)syncSample();
 };
 $('plots').append(frame);
 return frame;
}
function syncSample(){
 const win=$('echoFrame')?.contentWindow;
 if(!selectedSecond||!win?.go||!view?.echo)return;
 const t=Date.parse(view.echo.start.replace(' ','T')+'Z');
 const i=view.echo.seconds.findIndex(s=>new Date(t+s*1000).toISOString().slice(11,19)+' UTC'===selectedSecond);
 if(i>=0)win.go(i);
 selectedSecond=null;
}
// 仅使用本次运行的窗口摘要，保留 ampycloud 返回的云组原文。
function showReport(r){
 const ok=r.status==='OK'&&Boolean(r.message);
 const layers=n=>ok&&n!=null?n+' 层':'—';
 const fields=[['机场代码',cfg.station],['报文时刻（UTC）',r.valid],
   ['观测窗口',cfg.echo.duration/60+' min'],['有效观测',r.n+' / '+r.raw+' 次'],
   ['候选云层',layers(r.layers)],['入报云层',layers(r.reported)]];
 $('reportInfo').replaceChildren(...fields.map(([label,value])=>{
  const item=document.createElement('div'),dt=document.createElement('dt'),dd=document.createElement('dd');
  text(dt,label);text(dd,value);item.append(dt,dd);return item;
 }));
 const output=$('cloudMessage');
 output.classList.toggle('unavailable',!ok);
 output.classList.toggle('long',ok&&r.message.length>13);
 text(output,ok?r.message:'未生成云组');
}
function show(kind){
 const previous=tab;
 tab=kind;
 const list=tab==='list',report=tab==='report',r=row();
 if(kind!=='stages')pause();
 document.querySelectorAll('[data-tab]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.tab===kind)));
 if(report!==(previous==='report'))windowOptions(report);
 $('report').hidden=!report;$('list').hidden=!list;$('plots').hidden=list||report;
 $('switcher').hidden=list;$('metar').hidden=list||report;
 $('issue').hidden=list||report||(!r.reason&&!r.issues.length);
 text($('issue'),[r.reason,...r.issues].filter(Boolean).join('　'));
 $('pngBtn').disabled=list||(!report&&!view?.[kind]);$('combinedBtn').disabled=!r.stages;
 text($('pngBtn'),report?'报文生成 PNG':'当前图表 PNG');
 if(report){showReport(r);return}
 if(list){stats();return}
 for(const frame of $('plots').querySelectorAll('iframe'))frame.classList.toggle('sleep',frame.id!==kind+'Frame');
 if(!view)return;
 const available=view[kind];
 $('loading').hidden=!!available;
 if(!available){
  text($('loading'),kind==='echo'?'该窗口没有可查看的回波观测':'该窗口没有可用的算法分层结果');
  return;
 }
 const frame=$(kind+'Frame')||buildFrame(kind);
 frame.classList.remove('sleep');resize(frame);
 if(kind==='echo')syncSample();
}
function choose(i){
 if(i<0||i>=result.rows.length)return;
 ++serial;
 pause();
 for(const f of $('plots').querySelectorAll('iframe')){f._observe?.disconnect();f.remove()}
 index=i;view=null;selectedSecond=null;
 const r=row();$('window').value=String(i);
 $('prev').disabled=i===0;$('next').disabled=i===result.rows.length-1;
 text($('metar'),r.message||(r.status==='ERROR'?'识别异常':'未运行'));
 $('loading').hidden=false;text($('loading'),'读取窗口…');
 if(tab==='echo'&&!r.echo&&r.stages)tab='stages';
 if(tab==='stages'&&!r.stages&&r.echo)tab='echo';
 error();show(tab);
 if(tab!=='report')return loadView();
}
async function loadView(){
 const seq=serial,r=row();
 try{
  const data=offline?saved.views[r.id]:await request('view/'+result.id+'/'+r.id);
  if(seq!==serial)return;
  view=data;show(tab);
 }catch(e){if(seq===serial&&tab!=='report'){text($('loading'),'窗口加载失败');error(e.message)}}
}
$('prev').onclick=()=>choose(index-1);$('next').onclick=()=>choose(index+1);
$('window').onchange=e=>choose(Number(e.target.value));
document.querySelectorAll('[data-tab]').forEach(b=>b.onclick=()=>{
 const kind=b.dataset.tab;
 show(kind);
 if(!view&&(kind==='echo'||kind==='stages'))loadView();
});
document.addEventListener('pointerdown',e=>{if(!e.target.closest('#exports'))$('exports').open=false});
document.addEventListener('keydown',e=>{
 if(e.key==='Escape')$('exports').open=false;
 if($('dashboard').hidden||document.querySelector('dialog[open]')||e.target.matches('input,select')||tab!=='stages')return;
 if(e.key==='ArrowRight'||e.key==='ArrowLeft'){
  $('stagesFrame')?.contentDocument?.getElementById(e.key==='ArrowRight'?'next':'back')?.click();
 }
});
function download(blob,name){
 const a=document.createElement('a');a.download=name;a.href=URL.createObjectURL(blob);a.click();
 setTimeout(()=>URL.revokeObjectURL(a.href),30000);
}
function exportReport(){
 const sheet=document.createElement('canvas'),ctx=sheet.getContext('2d');
 sheet.width=1920;sheet.height=1080;
 const font=getComputedStyle(document.body).fontFamily;
 ctx.fillStyle='#fff';ctx.fillRect(0,0,1920,1080);ctx.textAlign='center';
 const label=(s,x,y,size,color,bold=false,max=1740)=>{
  ctx.font=(bold?'bold ':'')+size+'px '+font;ctx.fillStyle=color;ctx.fillText(s,x,y,max);
 };
 const widths=[250,470,250,300,250,250];
 let x=75;
 [...$('reportInfo').children].forEach((field,i)=>{
  const w=widths[i];
  label(field.firstElementChild.textContent,x+w/2,155,28,'#456477',false,w-20);
  label(field.lastElementChild.textContent,x+w/2,220,40,'#123148',true,w-20);
  x+=w;
 });
 ctx.fillStyle='#cddde5';ctx.fillRect(75,311,1770,2);
 label($('reportTitle').textContent,960,550,46,'#456477');
 const msg=$('cloudMessage'),empty=msg.classList.contains('unavailable');
 label(msg.textContent,960,775,empty?80:150,empty?'#456477':'#056e6d',!empty);
 const name=row().id+'_报文生成.png';
 sheet.toBlob(b=>download(b,name));
}
function exportFigure(){
 if(tab==='report'){exportReport();return}
 const f=$(tab+'Frame'),doc=f?.contentDocument;
 if(!doc?.querySelector('canvas'))throw new Error('请等待图表加载完成');
 const heat=tab==='echo',plots=Array.from(doc.querySelectorAll('canvas'));
 const width=plots.reduce((w,c)=>w+c.width,0),height=Math.max(...plots.map(c=>c.height));
 const sheet=document.createElement('canvas'),d=window.devicePixelRatio||1,pad=Math.round(d*18);
 sheet.width=width+pad*(1+plots.length);sheet.height=height+pad*6;
 const ctx=sheet.getContext('2d');ctx.fillStyle='#fff';ctx.fillRect(0,0,sheet.width,sheet.height);
 const name=heat?'后向散射与云底':doc.querySelector('.stage [aria-pressed=true]').textContent.slice(2);
 ctx.fillStyle='#123148';ctx.font='bold '+Math.round(d*20)+'px '+getComputedStyle(document.body).fontFamily;
 ctx.fillText('EGWU　'+name+'　'+period(row()),pad,pad*1.9,sheet.width-2*pad);
 ctx.fillStyle='#056e6d';ctx.font=Math.round(d*17)+'px '+getComputedStyle(document.body).fontFamily;
 const detail=heat?'垂直廓线　'+doc.getElementById('clock').textContent:doc.getElementById('flow').textContent;
 ctx.fillText(detail+'　　'+row().message,pad,pad*3.65,sheet.width-2*pad);
 let x=pad;for(const c of plots){ctx.drawImage(c,x,pad*5);x+=c.width+pad}
 sheet.toBlob(b=>download(b,row().id+'_'+name+'.png'));
}
$('exports').addEventListener('click',async e=>{
 const btn=e.target.closest('button');if(!btn)return;
 $('exports').open=false;
 try{
  const key=row().id;
  if(btn.id==='pngBtn'){exportFigure();return}
  let route,name;
  if(btn.id==='combinedBtn'){route='figure/'+result.id+'/'+key;name=key+'_综合诊断.png';toast('正在绘制综合诊断图…')}
  if(btn.id==='tableBtn'){route='tables/'+result.id;name='实验结果_'+result.id+'.zip'}
  if(btn.id==='offlineBtn'){route='offline/'+result.id+(result.offline?'':'/'+key);name='云层识别_'+(result.offline?result.id:key)+'.html'}
  const file=await request(route,{},true);download(file,name);toast('已生成 '+name);
 }catch(e){error(e.message)}
});
async function boot(){
 if(offline){
  text($('connection'),'离线演示');document.title='云层识别离线演示 · EGWU';
  await openResult();return;
 }
 const current=await request('state');
 if(current.state==='busy'){watch(current.id);return}
 await setup();
}
boot().catch(e=>error(e.message));
