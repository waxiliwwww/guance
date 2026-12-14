'use strict';
let jobCapabilities,currentResearchJob,activeResearchJob,pollingResearchJobs=false,jobSavedStrategies,currentDataRefresh;
const jobStateNames={queued:'等待运行',running:'运行中',completed:'历史研究已完成',confirmed_pass:'新时间段确认通过',confirmed_fail:'新时间段确认未通过',failed:'失败',unknown:'状态未确认'};
const refreshStateNames={running:'正在检查整池已收盘数据',updated:'完整新版本已保存',no_completed_bars:'没有新增已完成日线',needs_action_review:'公司行动需要核验，保留原快照',source_unavailable:'行情来源不可用，保留原快照',history_revision:'历史数据发生变化，保留原快照',history_gap:'历史窗口不完整，保留原快照',invalid_data:'数据校验未通过，保留原快照',incomplete_coverage:'整池新日线未齐，保留原快照',staged:'仅暂存检查，未切换快照',ready:'仅检查通过，未切换快照',failed:'数据更新失败，保留原快照'};
function jobMessage(text,error=false){$('job-feedback').textContent=text;$('job-feedback').className=error?'error':''}
function jobStatusTitle(value){return value.can_resume&&['queued','running'].includes(value.status)?'任务已中断，可继续':jobStateNames[value.status]||value.status}
function jobDatasetText(){return `${jobCapabilities.data_kind==='synthetic'?'合成数据软件验证 · ':''}完整日线截至 ${jobCapabilities.cutoff}`}
function jobRequest(){
 const request={mode:$('job-mode').value,profile:$('job-profile').value,start:$('job-start').value,end:$('job-end').value,capital_per_pair:Number($('job-capital').value)};
 if(request.end>jobCapabilities.cutoff)throw Error('研究区间超出完整日线截止日 '+jobCapabilities.cutoff);
 if(request.start>=request.end)throw Error('开始日期须早于结束日期。');
 if(request.mode==='confirmation')request.selection_id=$('job-selection').value.trim();
 else request.strategies=$('job-strategy').value==='all'?'all':$('job-strategy').value==='saved'?[...jobSavedStrategies]:[$('job-strategy').value];
 if($('job-codes')){delete request.profile;request.codes=$('job-codes').value.split(/[,，\s]+/).filter(Boolean);if(!request.codes.length)throw Error('请选择回测标的');if(new Set(request.codes).size!==request.codes.length)throw Error('回测标的不能重复');const unavailable=request.codes.find(c=>!jobCapabilities.instruments?.some(i=>i.code===c));if(unavailable)throw Error(unavailable+' 尚无本执行器可用的ETF行情及公司行动快照');if(request.mode!=='confirmation'&&!$('job-strategy').value)throw Error('请选择策略');}
 return request;
}
function jobMode(){const confirmation=$('job-mode').value==='confirmation';$('job-strategy-label').hidden=confirmation;
 const advanced=$('job-selection').closest('details.backtest-advanced');if(confirmation&&advanced)advanced.open=true;
 $('job-selection-label').hidden=!confirmation}
function fillJobRequest(request,codes){
 $('job-mode').value=request.mode;$('job-profile').value=request.profile;
 $('job-start').value=request.start;$('job-end').value=request.end;$('job-capital').value=request.capital_per_pair;
 $('job-selection').value=request.selection_id||'';
 if($('job-codes'))$('job-codes').value=(codes||jobCapabilities.profiles.find(p=>p.id===request.profile)?.codes||[]).join(', ');
 if(Array.isArray(request.strategies)&&request.strategies.length>1){
  jobSavedStrategies=[...request.strategies];$('job-strategy').querySelector('[value="saved"]')?.remove();
  const option=document.createElement('option');option.value='saved';option.textContent=`已保存的 ${request.strategies.length} 套候选`;$('job-strategy').append(option);$('job-strategy').value='saved';
 }else $('job-strategy').value=request.strategies==='all'?'all':request.strategies?.[0]||'all';
 jobMode();$('job-strategy').dispatchEvent(new Event('change'));
}
function jobName(id){return [...(jobCapabilities?.strategies||[]),...(jobCapabilities?.controls||[])].find(x=>x.id===id)?.title||id}
function renderResearchJob(value){
 currentResearchJob=value.job_id;
 activeResearchJob=!value.can_resume&&['queued','running'].includes(value.status)?value.job_id:null;
 const p=value.progress,done=p.completed??(p.status==='running'?0:p.total),q=value.request;
 $('job-state').textContent=`${jobStatusTitle(value)}${p.total&&value.status!=='completed'?` · ${done}/${p.total}`:''}`;
 $('job-identity').textContent=`${q.start} — ${q.end} · 每组 ${Number(q.capital_per_pair).toLocaleString()} 元 · ${value.codes.length} 只ETF`;
 $('job-error').textContent=p.error||value.status_note||'';
 $('job-export').hidden=false;
 $('job-resume').hidden=!value.can_resume;
 const rows=value.summary?.rows||[];
 const insight=$('job-insight');if(insight){
  const eligible=rows.filter(r=>!r.control&&r.historical_gates_passed),best=[...eligible].sort((a,b)=>b.net_return-a.net_return)[0],defensive=[...eligible].sort((a,b)=>Math.abs(a.max_drawdown)-Math.abs(b.max_drawdown))[0];
  insight.innerHTML=rows.length?(best?`<div><small>本次合格候选 · 历史收益最高</small><strong>${esc(jobName(best.strategy))}</strong><span>累计 ${pct(best.net_return)} · 回撤 ${pct(best.max_drawdown)}</span><span>胜率 ${best.win_rate==null?'无样本':(best.win_rate*100).toFixed(2)+'%'} · 最长单组连亏 ${best.longest_single_pair_loss_streak}</span></div><div><small>本次合格候选 · 历史回撤最小</small><strong>${esc(jobName(defensive.strategy))}</strong><span>累计 ${pct(defensive.net_return)} · 回撤 ${pct(defensive.max_drawdown)}</span><span>较纯债 ${(defensive.net_minus_bond*100).toFixed(2)} 个百分点</span></div>`:'<p>本次没有通过全部历史门槛的策略。</p>'):'';
 }
 $('job-summary-results').hidden=!value.summary;
 $('job-summary-note').textContent=value.summary?.claim==='synthetic_software_test'?'合成数据软件验证 · 不代表真实回测结论':value.summary?.claim==='new_time_confirmation'?'新时间段确认 · 压力成本':'历史结果 · 压力成本';
 $('job-summary-body').innerHTML=rows.map(r=>`<tr><td>${esc(jobName(r.strategy))}${r.control?'（对照）':''}</td><td>${pct(r.net_return)}</td><td>${pct(r.max_drawdown)}</td><td>${r.trades_count??'未提供'}</td><td>${r.win_rate==null?'无样本':(r.win_rate*100).toFixed(2)+'%'}</td><td>${r.payoff==null?'未定义':Number(r.payoff).toFixed(2)}</td><td>${r.longest_single_pair_loss_streak}</td><td>${r.control?'对照':r.historical_gates_passed?'通过':'未通过'}</td><td>${r.net_minus_bond==null?'未提供':(r.net_minus_bond*100).toFixed(2)}</td></tr>`).join('');
 const selection=value.selection;
 $('job-seal').textContent=selection?(selection.candidate?`程序封存：${jobName(selection.candidate)}`:''):'';
 $('job-use-selection').hidden=!selection?.candidate;
 $('job-use-selection').onclick=()=>{ $('job-mode').value='confirmation';jobMode();$('job-selection').value=selection.id;const advanced=$('job-selection').closest('details.backtest-advanced');if(advanced)advanced.open=true;const day=new Date(selection.source_end+'T00:00:00Z');day.setUTCDate(day.getUTCDate()+1);$('job-start').value=day.toISOString().slice(0,10);jobMessage('请选择未使用的新时间段。') };
}
function jobScope(job){
 const codes=job.codes||job.request.codes||[];
 const title=({representative:'代表池',holdings:'持仓池'})[job.request.profile];
 if(title)return title+' · '+codes.length+' 只';
 return codes.length>2?codes.slice(0,2).join('、')+' 等 '+codes.length+' 只':codes.join('、');
}
async function refreshResearchJobs(selectLatest=false){
 const list=await api('/api/research/jobs');
 $('job-history').closest('details').hidden=!list.jobs.length;
 $('job-history').innerHTML=list.jobs.map(j=>`<button type="button" data-research-job="${esc(j.job_id)}">${esc(jobScope(j))} · ${esc(j.request.mode==='confirmation'?'新时段确认':j.request.strategies==='all'?'全部策略':j.request.strategies?.length>1?j.request.strategies.length+' 套策略':jobName(j.request.strategies?.[0])||'')} · ${esc(j.request.start)}—${esc(j.request.end)} · ${esc(jobStatusTitle(j))}</button>`).join('')||'<p>尚无研究任务。</p>';
 const initial=selectLatest&&!currentResearchJob&&list.jobs.length;
 if(initial)currentResearchJob=list.jobs[0].job_id;
 if(currentResearchJob){const id=currentResearchJob,value=await api('/api/research/jobs/job?id='+id);if(currentResearchJob===id){renderResearchJob(value);if(initial)fillJobRequest(value.request,value.codes)}}
}
async function initializeResearchJobs(){
 jobCapabilities=await api('/api/research/jobs/capabilities');
 $('job-mode').innerHTML=jobCapabilities.modes.map(x=>`<option value="${esc(x.id)}">${esc(x.title)}</option>`).join('');
 $('job-profile').innerHTML=jobCapabilities.profiles.map(x=>`<option value="${esc(x.id)}">${esc(x.title)}（${x.count}只）</option>`).join('');
 $('job-profile').value=jobCapabilities.defaults.profile;
 $('job-strategy').innerHTML=`<option value="all">比较全部 ${jobCapabilities.strategies.length} 套固定策略</option>`+jobCapabilities.strategies.map(x=>`<option value="${esc(x.id)}">${esc(x.title)}</option>`).join('');
 $('job-start').value=jobCapabilities.defaults.start;$('job-end').value=jobCapabilities.cutoff||'';
 $('job-capital').value=jobCapabilities.defaults.capital_per_pair;jobMode();
 $('job-plan').disabled=$('job-submit').disabled=!jobCapabilities.available;
 $('jobs-title').textContent=`固定ETF研究任务 · ${jobCapabilities.strategies.length}套策略 / ${jobCapabilities.controls.length}个对照`;
 $('job-dataset').textContent=jobCapabilities.available?jobDatasetText():(jobCapabilities.error||'研究快照尚不可用');
 $('job-refresh-data').disabled=!jobCapabilities.available;
 if(jobCapabilities.last_refresh)renderDataRefresh(jobCapabilities.last_refresh);
 await refreshResearchJobs(!$('job-codes'));
 document.dispatchEvent(new CustomEvent('guance-research-ready'));
}
$('job-mode').onchange=jobMode;
$('job-plan').onclick=async()=>{try{const value=await api('/api/research/jobs/plan',{request:jobRequest()});jobMessage(`数据检查通过 · ${value.codes.length}只ETF · ${value.cell_count}格计算；尚未运行策略。`)}catch(error){jobMessage(error.message,true)}};
$('job-form').onsubmit=async e=>{
 e.preventDefault();$('job-submit').disabled=true;
 try{const value=await api('/api/research/jobs/submit',{request:jobRequest(),workers:4});renderResearchJob(value);jobMessage(value.reused?'已复用历史结果，未重复计算。':'');await refreshResearchJobs()}catch(error){jobMessage(error.message,true)}finally{$('job-submit').disabled=!jobCapabilities?.available}
};
$('job-history').onclick=async e=>{const b=e.target.closest('[data-research-job]');if(!b)return;const id=b.dataset.researchJob;currentResearchJob=id;try{const value=await api('/api/research/jobs/job?id='+id);if(currentResearchJob===id){jobMessage('');renderResearchJob(value);fillJobRequest(value.request,value.codes);if($('job-codes'))syncBacktestContext();b.closest('details').open=false;$('job-state').scrollIntoView({block:'center'})}}catch(error){jobMessage(error.message,true)}};
$('job-refresh').onclick=()=>refreshResearchJobs().catch(e=>jobMessage(e.message,true));
$('job-resume').onclick=async()=>{
 const id=currentResearchJob;
 try{const value=await api('/api/research/jobs/resume',{job_id:id,workers:4});if(currentResearchJob===id){renderResearchJob(value);fillJobRequest(value.request,value.codes)}jobMessage(value.resumed?'已继续原任务。':'任务已在运行或已完成。')}catch(error){jobMessage(error.message,true)}
};
function renderDataRefresh(value){
 currentDataRefresh=value.status==='running'?value.refresh_id:null;
 $('job-data-state').textContent=refreshStateNames[value.status]||value.status;
 $('job-data-error').textContent=[value.error,value.status_note,...(value.issues||[]).map(x=>`${x.code||''} ${x.detail}`)].filter(Boolean).join('；');
 $('job-refresh-data').disabled=value.status==='running'&&value.current_process_worker;
}
async function readDataRefresh(id){
 const value=await api('/api/research/jobs/refresh?id='+id);renderDataRefresh(value);
 if(value.status==='updated'&&value.active_snapshot_changed){
  const previous=jobCapabilities.cutoff;jobCapabilities=await api('/api/research/jobs/capabilities');
  $('job-dataset').textContent=jobDatasetText();
  if($('job-end').value===previous)$('job-end').value=jobCapabilities.cutoff;
 }
 return value;
}
$('job-refresh-data').onclick=async()=>{
 try{const value=await api('/api/research/jobs/refresh',{});renderDataRefresh(value);if(value.status!=='running')await readDataRefresh(value.refresh_id)}catch(error){$('job-data-error').textContent=error.message}
};
$('job-export').onclick=async()=>{
 const id=currentResearchJob;
 try{const value=await api('/api/research/jobs/export?id='+id),blob=new Blob([JSON.stringify(value,null,2)],{type:'application/json'}),url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=`ETF研究任务-${id.slice(0,12)}.json`;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)}catch(error){jobMessage(error.message,true)}
};
initializeResearchJobs().catch(e=>jobMessage('研究任务读取失败：'+e.message,true));
setInterval(async()=>{
 const active=activeResearchJob&&activeResearchJob===currentResearchJob;
 if(pollingResearchJobs||(!active&&!currentDataRefresh))return;
 pollingResearchJobs=true;try{if(active){const id=currentResearchJob,value=await api('/api/research/jobs/job?id='+id);if(currentResearchJob===id&&activeResearchJob===id)renderResearchJob(value)}if(currentDataRefresh)await readDataRefresh(currentDataRefresh)}catch(error){jobMessage(error.message,true)}finally{pollingResearchJobs=false}},2000);
