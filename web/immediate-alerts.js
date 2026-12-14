'use strict';
// Reuse persisted backend events. Viewing a page never creates a market signal.
const alertTray=document.createElement('aside');alertTray.id='immediate-alert';alertTray.hidden=true;alertTray.setAttribute('role','status');alertTray.setAttribute('aria-live','polite');
alertTray.innerHTML='<div class="alert-head"><strong id="immediate-title"></strong><button id="immediate-dismiss" aria-label="关闭提醒">×</button></div><p id="immediate-body"></p><div><button id="immediate-view">查看主图</button></div>';document.body.append(alertTray);
const alertDialog=document.createElement('dialog');alertDialog.id='immediate-detail';alertDialog.innerHTML='<div class="dialog-head"><h2>提醒详情</h2><button id="immediate-detail-close">关闭</button></div><p id="immediate-detail-summary"></p><details id="immediate-detail-evidence"><summary>完整依据与状态</summary><p id="immediate-detail-body"></p><p id="immediate-detail-status"></p></details>';document.body.append(alertDialog);$('immediate-detail-close').onclick=()=>alertDialog.close();
let immediateInitialized=false,immediateSeen=new Set(),immediateCurrent=null,immediateTimer;
let assistantMonitor=null,assistantMonitorError='';
const monitorButton=document.createElement('button');monitorButton.id='assistant-monitor-open';monitorButton.textContent='盯盘状态';document.querySelector('header .app-menu').before(monitorButton);
const monitorDialog=document.createElement('dialog');monitorDialog.id='assistant-monitor-detail';monitorDialog.innerHTML='<div class="dialog-head"><h2>盯盘与研判</h2><button id="assistant-monitor-close">关闭</button></div><p id="assistant-monitor-summary"></p><p id="assistant-monitor-worker"></p><details><summary>运行详情</summary><p id="assistant-monitor-frequency"></p><p id="assistant-monitor-queue"></p><p id="assistant-monitor-error"></p></details><h3>最近研判</h3><p id="assistant-last-analysis"></p><p id="assistant-last-actions"></p><p id="assistant-last-delivery"></p>';document.body.append(monitorDialog);
$('assistant-monitor-close').onclick=()=>monitorDialog.close();monitorButton.onclick=()=>{renderAssistantMonitor();monitorDialog.showModal()};
function localTime(value){return value?String(value).slice(0,19).replace('T',' '):'暂无'}
function isAssistantEvent(e){return e.kind==='智能体研判'||e.kind==='assistant_analysis'}
function assistantJobForEvent(e){const jobs=assistantMonitor?.jobs||[];return jobs.find(j=>j.result?.event_ids?.some(id=>String(id)===String(e.id))||String(j.source_event_id||'')===String(e.id)||String(e.unique_key||'').startsWith('assistant:'+j.id+':'))}
function isBroadJudgment(e){
 if(!isAssistantEvent(e))return false;
 const job=assistantJobForEvent(e);
 if(job?.kind==='observation'||job?.result?.event_ids?.length>1)return true;
 const prefix=(e.unique_key||'').match(/^assistant:[^:]+:/)?.[0];
 return !!prefix&&alertEvents().some(other=>other.id!==e.id&&other.unique_key?.startsWith(prefix));
}
function assistantNote(job){if(!job)return null;return (state?.workbench?.notes||[]).find(n=>n.id===job.result?.note_id||n.assistant_job_id===job.id)}
function assistantDelivery(result){
 const entries=Object.entries(result?.delivery||{});if(!entries.length)return result?.notify===false?'本次仅保存研判，未请求推送':'消息投递尚无回执';
 const labels={sent:'接口已接收（手机显示未确认）',rejected:'平台拒绝',send_unknown:'结果未知，请核对会话',not_configured:'未配置',pending:'待发送',sending:'发送中',expired:'已过期，未补发'};
 return entries.map(([channel,r])=>(channel==='weixin'?'微信':channel==='qq'?'QQ':channel)+'：'+(r.status==='sent'&&r.phone_confirmed===true?'用户已确认手机收到':labels[r.status]||r.status||'状态未知')).join('；');
}
function renderAssistantMonitor(){
 const m=assistantMonitor,now=Date.parse(state?.server_time)||Date.now();
 if(!m){monitorButton.textContent='盯盘：状态不可用';$('assistant-monitor-summary').textContent=assistantMonitorError||'后台尚未提供自动监控状态';$('assistant-monitor-worker').textContent='无法确认研判进程正在运行';$('assistant-last-analysis').textContent='暂无可核验结果';for(const id of ['assistant-monitor-frequency','assistant-monitor-queue','assistant-monitor-error','assistant-last-actions','assistant-last-delivery'])$(id).textContent='';return}
 const beats=Object.values(m.worker||{}).map(w=>Date.parse(w.at)).filter(Number.isFinite),beat=beats.length?Math.max(...beats):null;
 const stale=!beat||(now-beat)>(m.lease_seconds||360)*1000,enabled=!!m.enabled;
 monitorButton.textContent=!enabled?'盯盘已暂停':stale?'盯盘：研判未在线':'盯盘已开启';
 if(assistantMonitorError)monitorButton.textContent='盯盘：状态读取异常';
 $('assistant-monitor-summary').textContent=(enabled?'自动监控已开启':'自动监控已暂停')+' · '+(m.phase==='intraday'?'交易时段':m.phase==='closing'?'收盘核对时段':'非交易时段')+(assistantMonitorError?'；'+assistantMonitorError:'');
 $('assistant-monitor-worker').textContent=beat?'研判进程最近心跳：'+new Date(beat).toLocaleString('zh-CN',{hour12:false,timeZone:'Asia/Shanghai'})+'；'+(stale?'心跳已过期，不能确认进程在线':'心跳有效'):'尚未收到研判进程心跳，不能确认自动研判可用';
 $('assistant-monitor-frequency').textContent='事件扫描 '+m.event_scan_seconds+' 秒；交易时段定期观察 '+m.periodic_seconds/60+' 分钟；最近扫描 '+localTime(m.last_tick)+'。'+(m.external_news_collection?'':'外部新闻持续采集尚未接入。');
 $('assistant-monitor-queue').textContent='待研判 '+(m.counts?.pending||0)+' · 处理中 '+(m.counts?.running||0)+' · 失败 '+(m.counts?.failed||0)+' · 过期 '+(m.counts?.expired||0);
 const newest=m.jobs?.[0];
 const progress=({pending:'待领取',running:'正在研判',failed:'研判失败',expired:'已过期',cancelled:'已停止',complete:'已完成'})[newest?.status];
 $('assistant-monitor-error').textContent=[
  m.loop_error?'后台异常：'+(m.loop_error.error||m.loop_error):'',
  progress?'最近任务 '+localTime(newest.created)+' · '+progress+(newest.error?' · '+newest.error:''):''
 ].filter(Boolean).join('；');
 const job=(m.jobs||[]).find(j=>j.result?.analysis),note=assistantNote(job);
 $('assistant-last-analysis').textContent=job?localTime(job.finished||job.created)+'\n'+(note?.body||job.result.analysis):'尚无完成的研判记录';
 $('assistant-last-actions').textContent=job?.result?.actions?.length?'条件化操作参考：\n'+job.result.actions.map(a=>typeof a==='string'?a:JSON.stringify(a)).join('\n'):'';
 $('assistant-last-delivery').textContent=job?assistantDelivery(job.result):'';
}
async function refreshAssistantMonitor(){try{assistantMonitor=await api('/api/assistant/monitor');assistantMonitorError=''}catch(e){assistantMonitor=state?.assistant_monitor||null;assistantMonitorError='监控状态读取失败，暂不能确认最新运行状态'}renderAssistantMonitor()}
try{immediateSeen=new Set(JSON.parse(localStorage.getItem('guance-seen-events')||'[]'))}catch(e){}
function alertEvents(){return (state?.events||[]).filter(e=>e.kind!=='测试')}
function alertDescription(e){
 const job=assistantJobForEvent(e);let text='发生时间：'+localTime(e.created)+' · '+(isAssistantEvent(e)?'智能体判断':'程序事件')+'。';
 if(job?.result?.analysis)text+='关联研判已完成；'+assistantDelivery(job.result)+'。';
 else if(job)text+=({pending:'已进入研判队列',running:'正在研判',failed:'研判失败',expired:'研判已过期，未补发'}[job.status]||'尚无完整研判结果')+'。';
 else if(e.kind==='观察条件')text+='固定条件观察记录。';
 else text+=isAssistantEvent(e)?'关联研判详情暂不可用。':'尚未找到关联智能体研判。';
 if(job?.error)text+=job.error+' ';
 if(!job?.result)text+='事件记录：'+(e.delivery||'状态未知')+'。';
 return text+(e.detail||'');
}
function alertSummary(e){
 const text=isAssistantEvent(e)?e.body.split(/(?:模型判断|智能体判断)[：:]/).at(-1):e.body;
 const line=text.split('\n').find(l=>l.startsWith('为什么看：'))?.slice(5)||text.trim().split('\n')[0]||'';
 const short=line.match(/^.{1,96}?[。！？]/u)?.[0]||line;
 return short.length>96?short.slice(0,96)+'…':short;
}
function showImmediateDetail(e){
 const job=assistantJobForEvent(e),note=assistantNote(job);
 $('immediate-detail-summary').textContent=alertSummary(e);
 $('immediate-detail-evidence').open=false;
 $('immediate-detail-body').textContent=e.body+(note&&!isAssistantEvent(e)?'\n\n关联智能体判断：\n'+note.body:'');
 $('immediate-detail-status').textContent=alertDescription(e);alertDialog.showModal();
}
function dismissImmediate(){
 immediateCurrent=null;clearTimeout(immediateTimer);alertTray.hidden=true;
}
function showImmediate(e){
 clearTimeout(immediateTimer);immediateCurrent=e;alertTray.hidden=false;
 const name=isBroadJudgment(e)?null:state.watches.find(w=>w.code===e.code)?.name;
 $('immediate-title').textContent=[name,isAssistantEvent(e)?'智能体判断':e.kind].filter(Boolean).join(' · ');
 $('immediate-body').textContent=alertSummary(e);$('immediate-view').textContent=name?'查看主图':'查看详情';
 immediateTimer=setTimeout(dismissImmediate,12000);
}
function rememberImmediate(){localStorage.setItem('guance-seen-events',JSON.stringify([...immediateSeen].slice(-1000)))}
function consumeImmediate(){
 const events=alertEvents(),now=Date.parse(state.server_time);
 if(!immediateInitialized){events.forEach(e=>immediateSeen.add(e.id));immediateInitialized=true;rememberImmediate();return}
 let newest=null;
 for(const e of [...events].reverse()){
  if(immediateSeen.has(e.id))continue;immediateSeen.add(e.id);
  const age=now-Date.parse(e.created);
  if(age>=-60000&&age<=180000&&e.created.slice(0,10)===state.server_time.slice(0,10)&&
     (!isAssistantEvent(e)||assistantJobForEvent(e)?.result?.notify===true))newest=e;
 }
 rememberImmediate();if(newest)showImmediate(newest);
}
$('immediate-dismiss').onclick=dismissImmediate;
document.addEventListener('keydown',event=>{
 if(event.key==='Escape'&&!document.querySelector('dialog[open]'))dismissImmediate();
});
$('immediate-view').onclick=async()=>{
 const e=immediateCurrent;if(!e)return;
 dismissImmediate();
 const w=isBroadJudgment(e)?null:state.watches.find(w=>w.code===e.code);
 if(w){selected=e.code;document.querySelector('[data-workspace="quote"]').click();renderList();renderDetail();await plot()}
 showImmediateDetail(e);
};
klinecharts.registerOverlay({name:'immediateEvent',totalStep:2,needDefaultPointFigure:false,needDefaultXAxisFigure:false,needDefaultYAxisFigure:false,createPointFigures:({coordinates,overlay,bounding})=>{if(!coordinates.length)return [];const p=coordinates[0];return [{type:'text',attrs:{x:Math.max(8,Math.min(bounding.width-130,p.x)),y:Math.max(40,p.y-18-(overlay.extendData.slot||0)*19),text:'● '+overlay.extendData.title,baseline:'bottom'},styles:{color:'#ffd18c',size:12,backgroundColor:'#172331',paddingLeft:3,paddingRight:3}}]}});
function drawImmediateEvents(){if(!state)return;for(const [code,row] of deskCharts){row.c.removeOverlay({groupId:'immediate-events'});const bars=row.data.bars.filter(b=>!b.placeholder&&!b.auction);if(!bars.length)continue;
 const entries=alertEvents().filter(e=>e.code===code&&e.kind!=='数据异常'&&!isBroadJudgment(e)).slice(0,12);const slots=new Map();
 for(const e of entries){const time=Date.parse(e.created),day=e.created.slice(0,10);let bar;
  if(row.data.period==='intraday'||/^\d+$/.test(row.data.period)){if(time<bars[0].timestamp||time>bars.at(-1).timestamp+(e.kind==='观察条件'?60000:0))continue;bar=[...bars].reverse().find(b=>b.timestamp<=time)}
  else bar=bars.find(b=>b.date.slice(0,10)===day);
  if(!bar)continue;const slot=slots.get(bar.timestamp)||0;if(slot>=5)continue;slots.set(bar.timestamp,slot+1);row.c.createOverlay({id:'immediate-event-'+e.id,groupId:'immediate-events',name:'immediateEvent',lock:true,points:[{timestamp:bar.timestamp,value:bar.close}],extendData:{slot,title:isAssistantEvent(e)?'智能体判断':e.kind==='观察条件'?e.body.split(' · ')[0]:e.kind},onClick:()=>{showImmediateDetail(e);return true}})
 }
}}
const immediateRefresh=refresh;refresh=async function(){await immediateRefresh();await refreshAssistantMonitor();consumeImmediate();drawImmediateEvents()};
const immediatePlot=plot;plot=async function(){await immediatePlot();drawImmediateEvents()};
const immediateRender=renderDetail;renderDetail=function(){immediateRender();drawImmediateEvents()};
refreshAssistantMonitor();
