'use strict';
let assistantMonitor=null,assistantMonitorError='';
const monitorButton=document.createElement('button');monitorButton.id='assistant-monitor-open';monitorButton.textContent='盯盘状态';document.querySelector('header .app-menu').before(monitorButton);
const monitorDialog=document.createElement('dialog');monitorDialog.id='assistant-monitor-detail';monitorDialog.innerHTML='<div class="dialog-head"><h2>盯盘与研判</h2><button id="assistant-monitor-close">关闭</button></div><p id="assistant-monitor-summary"></p><p id="assistant-monitor-worker"></p><p id="assistant-monitor-frequency"></p><p id="assistant-monitor-error"></p><h3>最近观察</h3><p id="assistant-last-analysis"></p>';document.body.append(monitorDialog);
$('assistant-monitor-close').onclick=()=>monitorDialog.close();monitorButton.onclick=()=>{renderAssistantMonitor();monitorDialog.showModal()};
function localTime(value){return value?String(value).slice(0,19).replace('T',' '):'暂无'}
function assistantNote(job){if(!job)return null;return (state?.workbench?.notes||[]).find(n=>n.id===job.result?.note_id||n.assistant_job_id===job.id)}
function renderAssistantMonitor(){
 const m=assistantMonitor,now=Date.parse(state?.server_time)||Date.now();
 if(!m){monitorButton.textContent='盯盘：状态不可用';$('assistant-monitor-summary').textContent=assistantMonitorError||'后台尚未提供自动监控状态';$('assistant-monitor-worker').textContent='无法确认研判进程正在运行';$('assistant-last-analysis').textContent='暂无可核验结果';for(const id of ['assistant-monitor-frequency','assistant-monitor-error'])$(id).textContent='';return}
 const beats=Object.values(m.worker||{}).map(w=>Date.parse(w.at)).filter(Number.isFinite),beat=beats.length?Math.max(...beats):null;
 const stale=!beat||(now-beat)>(m.lease_seconds||360)*1000,enabled=!!m.enabled;
 monitorButton.textContent=!enabled?'AI研判已暂停':m.budget_reason?'研判预算暂停':stale?'研判未在线':'AI研判已开启';
 if(assistantMonitorError)monitorButton.textContent='盯盘：状态读取异常';
 $('assistant-monitor-summary').textContent=('行情 '+(!state?'读取中':watch()?.data?.quote_error?'更新异常':localTime(watch()?.data?.quote?.timestamp))+' · '+(state?.brief?.master_enabled?'形态监控开':'形态监控关')+' · '+(enabled?(m.budget_reason||'AI研判已开启'):'AI研判已暂停'))+' · '+(m.phase==='intraday'?'交易时段':m.phase==='closing'?'收盘核对时段':'非交易时段')+(assistantMonitorError?'；'+assistantMonitorError:'');
 $('assistant-monitor-worker').textContent=enabled&&!m.budget_reason?(stale?'研判进程未在线':'研判进程在线'):'';
 $('assistant-monitor-frequency').textContent=enabled&&m.checkpoints?([...(m.deep?['盘前 / 收盘']:[]),...m.checkpoints].join('、')||'仅事件')+' · 每日最多 '+m.daily_job_limit+' 次，含事件最多 '+Math.min(m.daily_job_limit,m.daily_event_limit)+' 次':'';
 $('assistant-monitor-error').textContent=enabled&&m.loop_error?'研判服务异常':'';
 const job=(m.jobs||[]).find(j=>j.result?.analysis),note=assistantNote(job);
 $('assistant-last-analysis').textContent=job?localTime(job.finished||job.created)+' · '+observationSummary(note?.body||job.result.analysis):'尚无完成的研判记录';

}
async function refreshAssistantMonitor(){try{assistantMonitor=await api('/api/assistant/monitor');assistantMonitorError=''}catch(e){assistantMonitor=state?.assistant_monitor||null;assistantMonitorError='监控状态读取失败，暂不能确认最新运行状态'}renderAssistantMonitor()}
const monitorRefresh=refresh;refresh=async function(){await monitorRefresh();await refreshAssistantMonitor()};
refreshAssistantMonitor();
