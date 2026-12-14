'use strict';
let assistantMonitor=null,assistantMonitorError='';
const monitorButton=document.createElement('button');monitorButton.id='assistant-monitor-open';monitorButton.textContent='盯盘状态';document.querySelector('header .app-menu').before(monitorButton);
const monitorDialog=document.createElement('dialog');monitorDialog.id='assistant-monitor-detail';monitorDialog.innerHTML='<div class="dialog-head"><h2>盯盘与研判</h2><button id="assistant-monitor-close">关闭</button></div><p id="assistant-monitor-summary"></p><p>买卖提醒等待可执行策略通过验证。</p><p id="assistant-monitor-worker"></p><details><summary>运行详情</summary><p id="assistant-monitor-frequency"></p><p id="assistant-monitor-queue"></p><p id="assistant-monitor-error"></p><p id="assistant-last-delivery"></p></details><h3>最近观察</h3><p id="assistant-last-analysis"></p>';document.body.append(monitorDialog);
$('assistant-monitor-close').onclick=()=>monitorDialog.close();monitorButton.onclick=()=>{renderAssistantMonitor();monitorDialog.showModal()};
function localTime(value){return value?String(value).slice(0,19).replace('T',' '):'暂无'}
function assistantNote(job){if(!job)return null;return (state?.workbench?.notes||[]).find(n=>n.id===job.result?.note_id||n.assistant_job_id===job.id)}
function assistantDelivery(result){
 const entries=Object.entries(result?.delivery||{});if(!entries.length)return result?.notify===false?'本次仅保存研判，未请求推送':'消息投递尚无回执';
 const labels={sent:'接口已接收（手机显示未确认）',rejected:'平台拒绝',send_unknown:'结果未知，请核对会话',not_configured:'未配置',pending:'待发送',sending:'发送中',expired:'已过期，未补发'};
 return entries.map(([channel,r])=>(channel==='weixin'?'微信':channel==='qq'?'QQ':channel)+'：'+(r.status==='sent'&&r.phone_confirmed===true?'用户已确认手机收到':labels[r.status]||r.status||'状态未知')).join('；');
}
function renderAssistantMonitor(){
 const m=assistantMonitor,now=Date.parse(state?.server_time)||Date.now();
 if(!m){monitorButton.textContent='盯盘：状态不可用';$('assistant-monitor-summary').textContent=assistantMonitorError||'后台尚未提供自动监控状态';$('assistant-monitor-worker').textContent='无法确认研判进程正在运行';$('assistant-last-analysis').textContent='暂无可核验结果';for(const id of ['assistant-monitor-frequency','assistant-monitor-queue','assistant-monitor-error','assistant-last-delivery'])$(id).textContent='';return}
 const beats=Object.values(m.worker||{}).map(w=>Date.parse(w.at)).filter(Number.isFinite),beat=beats.length?Math.max(...beats):null;
 const stale=!beat||(now-beat)>(m.lease_seconds||360)*1000,enabled=!!m.enabled;
 monitorButton.textContent=!enabled?'AI研判已暂停':m.budget_reason?'研判预算暂停':stale?'研判未在线':'AI研判已开启';
 if(assistantMonitorError)monitorButton.textContent='盯盘：状态读取异常';
 $('assistant-monitor-summary').textContent=('行情 '+(!state?'读取中':watch()?.data?.quote_error?'更新异常':localTime(watch()?.data?.quote?.timestamp))+' · '+(state?.brief?.master_enabled?'形态监控开':'形态监控关')+' · '+(enabled?(m.budget_reason||'AI研判已开启'):'AI研判已暂停'))+' · '+(m.phase==='intraday'?'交易时段':m.phase==='closing'?'收盘核对时段':'非交易时段')+(assistantMonitorError?'；'+assistantMonitorError:'');
 $('assistant-monitor-worker').textContent=beat?'研判进程最近心跳：'+new Date(beat).toLocaleString('zh-CN',{hour12:false,timeZone:'Asia/Shanghai'})+'；'+(stale?'心跳已过期，不能确认进程在线':'心跳有效'):'尚未收到研判进程心跳，不能确认自动研判可用';
 $('assistant-monitor-frequency').textContent=m.checkpoints?'固定研判 '+m.checkpoints.join('、')+' · 事件研判每日最多 '+m.daily_event_limit+' 次':'最近扫描 '+localTime(m.last_tick);
 $('assistant-monitor-queue').textContent='待研判 '+(m.counts?.pending||0)+' · 处理中 '+(m.counts?.running||0)+' · 失败 '+(m.counts?.failed||0)+' · 过期 '+(m.counts?.expired||0);
 const newest=m.jobs?.[0];
 const progress=({pending:'待领取',running:'正在研判',failed:'研判失败',expired:'已过期',cancelled:'已停止',complete:'已完成'})[newest?.status];
 $('assistant-monitor-error').textContent=[
  m.loop_error?'后台异常：'+(m.loop_error.error||m.loop_error):'',
  progress?'最近任务 '+localTime(newest.created)+' · '+progress+(newest.error?' · '+newest.error:''):''
 ].filter(Boolean).join('；');
 const job=(m.jobs||[]).find(j=>j.result?.analysis),note=assistantNote(job);
 $('assistant-last-analysis').textContent=job?localTime(job.finished||job.created)+' · '+observationSummary(note?.body||job.result.analysis):'尚无完成的研判记录';
 $('assistant-last-delivery').textContent=job?assistantDelivery(job.result):'';
}
async function refreshAssistantMonitor(){try{assistantMonitor=await api('/api/assistant/monitor');assistantMonitorError=''}catch(e){assistantMonitor=state?.assistant_monitor||null;assistantMonitorError='监控状态读取失败，暂不能确认最新运行状态'}renderAssistantMonitor()}
const monitorRefresh=refresh;refresh=async function(){await monitorRefresh();await refreshAssistantMonitor()};
refreshAssistantMonitor();
