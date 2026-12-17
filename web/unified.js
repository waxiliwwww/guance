'use strict';
// One instrument context. Existing chart, research and tracking controllers remain owners.
let workspaceTab='quote',inlineBacktestLoading=null,inlineBacktestReady=false,inlineInstrument='',plotQueued=false;
const detailPanel=document.querySelector('.detail-panel');
const workspaceTabs=document.createElement('nav');workspaceTabs.className='workspace-tabs';workspaceTabs.setAttribute('aria-label','工作区');
workspaceTabs.innerHTML='<button data-workspace="quote" class="active" aria-selected="true">行情</button><button data-workspace="backtest" aria-selected="false">回测</button><button data-workspace="tracking" aria-selected="false">跟踪讨论</button>';
detailPanel.prepend(workspaceTabs);
const workspaceContext=document.createElement('p');workspaceContext.id='workspace-context';workspaceContext.hidden=true;workspaceTabs.after(workspaceContext);
const backtestPanel=document.createElement('section');backtestPanel.id='workspace-backtest';backtestPanel.hidden=true;backtestPanel.innerHTML='<p>正在准备回测入口…</p>';detailPanel.append(backtestPanel);
const trackingPanel=document.createElement('section');trackingPanel.id='workspace-tracking';trackingPanel.hidden=true;detailPanel.append(trackingPanel);
while(wbDialog.firstChild)trackingPanel.append(wbDialog.firstChild);
$('workbench-close').hidden=true;
wbButton.remove();benchmarkButton.remove();
wbButton.onclick=$('workbench-all').onclick=()=>switchWorkspace('tracking');
const marketCompare=document.createElement('button');marketCompare.textContent='对比大盘指数';marketCompare.onclick=()=>benchmarkButton.click();$('context-body').before(marketCompare);
const oldWorkspaceDetail=renderDetail;
renderDetail=function(){oldWorkspaceDetail();syncWorkspaceContext();applyWorkspaceVisibility();if(workspaceTab==='tracking'&&state?.workbench)renderWorkbenchList()};
const oldWorkspacePlot=plot;
plot=async function(){lastPlotAt=Date.now();saveDashboard();syncPeriodButtons();if(workspaceTab!=='quote'){plotQueued=true;return}plotQueued=false;return oldWorkspacePlot()};
function applyWorkspaceVisibility(){
 const hasInstrument=!!state&&!!watch();$('instrument').hidden=workspaceTab!=='quote'||!hasInstrument;$('empty').hidden=workspaceTab!=='quote'||hasInstrument;
 backtestPanel.hidden=workspaceTab!=='backtest';trackingPanel.hidden=workspaceTab!=='tracking';workspaceContext.hidden=workspaceTab==='quote';
 wbPanel.hidden=true;
}
function syncWorkspaceContext(){
 if(!state)return;workspaceContext.textContent=watch()?watch().name+' · '+selected:'尚未选择标的';
 if(inlineBacktestReady&&inlineInstrument!==selected){
  inlineInstrument=selected;$('job-codes').value=selected;currentResearchJob=null;activeResearchJob=null;$('job-error').textContent='';
  $('job-summary-results').hidden=true;$('job-seal').textContent='';$('job-state').textContent='';$('job-identity').textContent='';
  $('job-export').hidden=$('job-resume').hidden=$('job-use-selection').hidden=true;jobMessage('');
 }
 if(workspaceTab==='backtest'&&inlineBacktestReady)syncBacktestContext();
}
function syncBacktestContext(){const codes=$('job-codes').value.split(/[,，\s]+/).filter(Boolean);const names=codes.map(c=>jobCapabilities.instruments?.find(i=>i.code===c)?.name||c);workspaceContext.textContent=names.slice(0,3).join('、')+(codes.length>3?' 等 '+codes.length+' 只':'');workspaceContext.title=names.join('、');}
async function switchWorkspace(tab){
 if(!['quote','backtest','tracking'].includes(tab))return;workspaceTab=tab;
 workspaceTabs.querySelectorAll('button').forEach(b=>{const active=b.dataset.workspace===tab;b.classList.toggle('active',active);b.setAttribute('aria-selected',String(active))});
 syncWorkspaceContext();applyWorkspaceVisibility();
 if(tab==='backtest'){try{await loadInlineBacktest()}catch(e){backtestPanel.textContent='回测入口加载失败：'+e.message;inlineBacktestLoading=null}}
 if(tab==='tracking'&&state?.workbench)renderWorkbenchList();
 if(tab==='quote'){if(plotQueued)await plot();else for(const r of deskCharts.values())r.c.resize()}
}
workspaceTabs.onclick=e=>{const b=e.target.closest('[data-workspace]');if(b)switchWorkspace(b.dataset.workspace)};
// Search is independent of the current watchlist group.
const searchButton=$('search-open');searchButton.textContent='搜索股票 / ETF';searchButton.className='global-search';document.querySelector('header .brand').after(searchButton);
const listMenu=document.querySelector('.list-menu');listMenu.querySelector('summary').textContent='管理';
const order=document.querySelector('.list-order');listMenu.querySelector('.menu-body').prepend(order);
document.querySelector('.group-row').hidden=true;
const groupLabel=document.createElement('label');groupLabel.className='watch-group-label';groupLabel.innerHTML='<span>自选分组</span><select id="watch-group" aria-label="自选分组"></select>';
document.querySelector('.list-panel .list-head').before(groupLabel);
const oldWorkspaceList=renderList;
renderList=function(){oldWorkspaceList();saveDashboard();renderTracked();const choices=[['','全部自选'],['__none','未分组'],...state.groups.map(g=>[g,g])].map(([v,n])=>`<option value="${esc(v)}">${esc(n)}</option>`).join('');const select=$('watch-group');if(select.dataset.choices!==choices){select.innerHTML=choices;select.dataset.choices=choices}select.value=group};
$('watch-group').onchange=()=>{group=$('watch-group').value;localStorage.setItem('etf-list-group',group);renderList()};
// Four frequent periods remain one click away. The original selector handles every period.
const periodButtons=document.createElement('div');periodButtons.className='period-buttons';periodButtons.setAttribute('aria-label','常用周期');
periodButtons.innerHTML=[['intraday','分时'],['day','日线'],['week','周线'],['month','月线']].map(([v,n])=>`<button data-period-shortcut="${v}">${n}</button>`).join('');
const periodMenu=document.createElement('details');periodMenu.className='menu period-more';periodMenu.innerHTML='<summary>其他周期</summary><div class="menu-body"></div>';
const originalPeriod=$('desk-period');originalPeriod.before(periodButtons,periodMenu);originalPeriod.hidden=true;
const periodList=periodMenu.querySelector('.menu-body'),periodSummary=periodMenu.querySelector('summary');
for(const option of originalPeriod.options){
 if(periodButtons.querySelector('[data-period-shortcut="'+option.value+'"]'))continue;
 const b=document.createElement('button');
 b.type='button';b.dataset.periodShortcut=option.value;
 b.textContent=option.value==='year'?'年线':option.textContent;
 periodList.append(b);
}
function syncPeriodButtons(){
 let label='';
 for(const group of [periodButtons,periodList])for(const b of group.children){
  const active=b.dataset.periodShortcut===deskPeriod;
  b.classList.toggle('active',active);b.setAttribute('aria-pressed',String(active));
  if(active&&group===periodList)label=b.textContent;
 }
 periodSummary.textContent=label||'其他周期';
 periodSummary.classList.toggle('active',!!label);
}
periodButtons.onclick=periodList.onclick=e=>{
 const b=e.target.closest('[data-period-shortcut]');if(!b)return;
 periodMenu.open=false;
 if(periodList.contains(b))periodSummary.focus({preventScroll:true});
 originalPeriod.value=b.dataset.periodShortcut;
 originalPeriod.dispatchEvent(new Event('change'));
};
periodMenu.addEventListener('keydown',e=>{if(e.key==='Escape'){periodMenu.open=false;periodSummary.focus()}});
document.addEventListener('click',e=>{if(periodMenu.open&&!periodMenu.contains(e.target))periodMenu.open=false});
syncPeriodButtons();
// Route existing secondary entry points into the same workspace.
$('open-chart-prefs').onclick=e=>{e.currentTarget.closest('details').open=false;$('desk-settings-open').click()};
for(const a of document.querySelectorAll('a[href="/monitor"]'))a.onclick=async e=>{e.preventDefault();a.closest('details')?.removeAttribute('open');try{await openInlineSettings()}catch(error){toast(error.message)}};
async function openInlineSettings(){
 if(!$('settings')){
  const response=await fetch('/monitor');if(!response.ok)throw Error('设置读取失败');const doc=new DOMParser().parseFromString(await response.text(),'text/html');document.body.append(doc.querySelector('#settings'));
  $('settings').querySelector('[data-close]').onclick=()=>$('settings').close();
  $('shutdown').onclick=async()=>{if(confirm('退出后台将停止监控，确定退出？')){try{await api('/api/shutdown',{});$('settings').close();toast('后台已退出，页面保留最后记录')}catch(e){toast(e.message)}}};
 }
 await openMonitorSettings();
}
document.addEventListener('guance-research-ready',()=>{
 if(!$('job-codes'))return;inlineBacktestReady=true;$('job-mode').value='applicability';jobMode();
 const blank=document.createElement('option');blank.value='';blank.textContent='选择策略…';$('job-strategy').prepend(blank);$('job-strategy').value='';
 $('backtest-instruments').innerHTML=(jobCapabilities.instruments||[]).map(x=>`<option value="${x.code}">${esc(x.name)}</option>`).join('');
 $('job-preset').innerHTML='<option value="">选择标的预设…</option><option value="current">当前标的</option><option value="watchlist">我的自选</option>'+jobCapabilities.profiles.map(p=>`<option value="${esc(p.id)}">${esc(p.title)}（${p.count}只）</option>`).join('');
 inlineInstrument='';syncWorkspaceContext();$('job-submit').textContent='开始回测';$('job-plan').textContent='检查数据';
 if(jobCapabilities.costs){const c=jobCapabilities.costs;const note=document.createElement('p');note.className='sub';note.textContent=`单边佣金万${(c.commission_each_side*10000).toFixed(2)}；基础滑点 ${c.base_slippage}；压力滑点 ${c.stress_slippage}。`;document.querySelector('.advanced-fields').append(note)}
 $('job-strategy').onchange=()=>renderRuleDescription();
 $('job-form').addEventListener('input',()=>{if(currentResearchJob)jobMessage('参数已修改；下方仍是上次结果，运行后更新。')});
});
function renderRuleDescription(){const id=$('job-strategy').value;const descriptions={squeeze_break:'收盘出现波动收缩后的突破信号，后续开盘模拟买入；按固定退出规则结束。',vol_target:'趋势允许时按历史波动控制ETF仓位，其余配置债券。',two_of_three:'三个趋势条件至少满足两个时配置20% ETF、80%债券，否则配置债券。'};$('rule-description').textContent=descriptions[id]||'';}
async function loadInlineBacktest(){
 if(inlineBacktestLoading)return inlineBacktestLoading;
 inlineBacktestLoading=(async()=>{
  const response=await fetch('/research');if(!response.ok)throw Error('无法读取回测组件');
  const parsed=new DOMParser().parseFromString(await response.text(),'text/html'),section=parsed.querySelector('.research-jobs');if(!section)throw Error('回测组件缺失');
  backtestPanel.replaceChildren(section);const details=$('research-jobs');details.open=true;$('jobs-title').hidden=true;
  const heading=document.createElement('div');heading.className='backtest-heading';heading.innerHTML='<button id="existing-strategies">代表池对比</button>';$('job-form').after(heading);
  const fields=section.querySelector('.job-fields'),codes=document.createElement('label');codes.className='backtest-code-field';codes.innerHTML='<span class="code-label-row">回测标的<details class="menu"><summary>批量选择</summary><div class="menu-body"><select id="job-preset" aria-label="标的预设"></select></div></details></span><input id="job-codes" list="backtest-instruments" placeholder="ETF代码；多只用逗号分隔"><datalist id="backtest-instruments"></datalist>';
  fields.prepend(codes);$('job-profile').closest('label').hidden=true;
  const advanced=document.createElement('details');advanced.className='backtest-advanced';advanced.innerHTML='<summary>验证方式与数据</summary><div class="advanced-fields"></div>';
  const advancedBody=advanced.querySelector('div');advancedBody.append($('job-mode').closest('label'),$('job-selection-label'),$('job-refresh-data'),$('job-data-state'),$('job-data-error'));
  heading.after(advanced);const rule=document.createElement('p');rule.id='rule-description';$('job-strategy-label').append(rule);
  advancedBody.append($('job-refresh'));const actions=$('job-submit').parentElement;actions.prepend($('job-submit'));
  const insight=document.createElement('div');insight.id='job-insight';$('job-summary-note').after(insight);
  const label=fields.querySelector('label:has(#job-capital)');label.firstChild.textContent='每只初始资金（元）';
  const dataNote=$('job-dataset');dataNote.classList.add('sub');
  $('job-codes').oninput=syncBacktestContext;
  $('job-export').textContent='导出结果';
  $('job-history').closest('details').querySelector('summary').textContent='历史任务';

  $('job-preset').onchange=()=>{const v=$('job-preset').value;const codes=v==='current'?[selected]:v==='watchlist'?state.watches.filter(w=>!w.ephemeral).map(w=>w.code):jobCapabilities.profiles.find(p=>p.id===v)?.codes;if(codes)$('job-codes').value=codes.join(', ');$('job-preset').value='';$('job-preset').closest('details').open=false;syncBacktestContext()};
  $('existing-strategies').onclick=()=>{if($('profile-research'))$('profile-research').hidden=true;showExistingStrategies()};
  const profileButton=document.createElement('button');profileButton.id='profile-results-open';profileButton.textContent='个人适配验证';$('existing-strategies').before(profileButton);profileButton.onclick=openProfileResearch;
  await new Promise((resolve,reject)=>{const script=document.createElement('script');script.src='/jobs.js';script.onload=resolve;script.onerror=()=>reject(Error('回测控制器加载失败'));document.body.append(script)});
 })();return inlineBacktestLoading;
}
async function showExistingStrategies(){
 try{
  const list=await api('/api/research/jobs');const source=list.jobs.find(j=>j.status==='completed'&&j.request.profile==='representative'&&j.request.strategies==='all');
  if(!source){jobMessage('尚无完整代表池比较结果。可以从标的预设选择代表ETF，再比较全部策略。');return}
  const value=await api('/api/research/jobs/job?id='+source.job_id);renderResearchJob(value);fillJobRequest(value.request,value.codes);syncBacktestContext();
  jobMessage('');
  $('job-summary-results').scrollIntoView({behavior:'smooth',block:'start'});
 }catch(e){jobMessage(e.message,true)}
}
if(state){renderList();syncWorkspaceContext();applyWorkspaceVisibility()}
if(location.hash==='#backtest')switchWorkspace('backtest');

// The research ledger and personal favorites are separate, even for the same instrument.
const trackedBox=document.createElement('section');
trackedBox.id='tracked-etfs';
trackedBox.setAttribute('aria-label','系统追踪');
groupLabel.before(trackedBox);
const offline=document.createElement('span');
offline.id='dashboard-offline';offline.hidden=true;offline.className='warning';
workspaceTabs.after(offline);
function renderTracked(){
 const data=state.tracking,rows=data?.rows||[];
 trackedBox.hidden=!rows.length;
 const html='<div class="tracking-head"><strong>系统追踪 '+rows.length+'</strong><button data-review>5日复盘 ›</button></div>'+
  '<div class="tracking-rows">'+rows.map(r=>{
   const saved=state.watches.some(w=>!w.ephemeral&&w.code===r.code);
   return '<div class="tracking-row"><button class="tracked-name" data-open="'+esc(r.code)+'" aria-pressed="'+(r.code===selected)+'"><strong>'+esc(r.name)+'</strong><small>'+esc(r.code)+' · '+esc(r.since.slice(5,10))+' → '+esc(r.sessions?.[4]?.slice(5)||'第5日')+'</small></button>'+
    '<button data-fav="'+esc(r.code)+'" '+(saved?'disabled':'')+' aria-label="'+(saved?'已在自选':'加入自选')+esc(r.name+r.code)+'">'+(saved?'已自选':'＋自选')+'</button></div>';
  }).join('')+'</div>';
 if(trackedBox.dataset.html!==html){trackedBox.innerHTML=html;trackedBox.dataset.html=html}
}
trackedBox.onclick=async e=>{
 const b=e.target.closest('button');if(!b)return;
 if(b.hasAttribute('data-review')){$('decision-open')?.click();return}
 const code=b.dataset.open||b.dataset.fav;
 b.disabled=true;
 try{
  if(b.dataset.fav){
   await api('/api/watch/add',{code,group:group==='__none'?'':group});
   await refresh();toast('已加入自选 · 提醒未开启');return;
  }
  deskMode='single';await switchWorkspace('quote');
  if(state.watches.some(w=>w.code===code))await focus(code);
  else{
   await api('/api/workbench/view',{codes:[code],mode:'single',period:deskPeriod,indicators:deskPrefs.single,adjust:deskPrefs.adjust,axis:deskPrefs.axis});
   await refresh();
  }
  if(innerWidth<850)$('instrument').scrollIntoView({block:'start'});
 }catch(error){toast(error.message)}finally{if(b.isConnected)b.disabled=false}
};
function patchList(host,html){
 if(host.dataset.rendered===html)return;
 const template=document.createElement('template');template.innerHTML=html;
 const existing=new Map([...host.children].map(n=>[n.dataset.code||n.dataset.marketCode||'',n]));
 [...template.content.children].forEach((next,i)=>{
  const key=next.dataset.code||next.dataset.marketCode||'';
  const old=existing.get(key);
  let node=next;
  if(old&&key){
   node=old;old.className=next.className;
   if(next.title)old.title=next.title;
   for(const part of next.children){
    const prior=[...old.children].find(c=>c.tagName===part.tagName&&c.classList[0]===part.classList[0])||
                [...old.children].find(c=>c.tagName===part.tagName&&c.tagName!=='DIV');
    if(!prior)continue;
    if(part.matches('[data-spark]')){Object.assign(prior.dataset,part.dataset);continue}
    prior.className=part.className;
    if(prior.outerHTML!==part.outerHTML){
     const badge=prior.querySelector('.spark-state');
     if(badge)badge.remove();
     if(prior.innerHTML!==part.innerHTML)prior.innerHTML=part.innerHTML;
     if(badge)(prior.querySelector('small')||prior).append(badge);
    }
   }
   existing.delete(key);
  }
  if(host.children[i]!==node)host.insertBefore(node,host.children[i]||null);
 });
 for(const n of existing.values())n.remove();
 host.dataset.rendered=html;
}
let previousDashboard='',saveChain=Promise.resolve(),dashboardReady=false;
function restoreDashboard(){
 let p=state.preferences;
 try{const cached=JSON.parse(localStorage.getItem('guance-desk-v1'));if(cached&&!p&&cached.prefs&&Array.isArray(cached.compare))p=cached}catch{}
 if(p){
  selected=p.selected;group=p.group;wbApplied=p.view;
  deskMode=p.mode;deskCompare=p.compare.slice();deskPeriod=p.period;
  deskPrefs=p.prefs;
  $('desk-period').value=p.period;
  $('sort').value=p.sort;$('filter').value=p.filter;
  localStorage.setItem('etf-list-filter',p.filter);
  previousDashboard=JSON.stringify(p);
 }
 dashboardReady=true;
}
function saveDashboard(){
 if(!dashboardReady||!state)return;
 const body=JSON.stringify({selected,group,period:deskPeriod,sort:$('sort').value,filter:$('filter').value,
   view:wbApplied,mode:deskMode,compare:deskMode==='compare'?deskCompare:[],prefs:deskPrefs});
 if(previousDashboard===body)return;
 previousDashboard=body;
 try{localStorage.setItem('guance-desk-v1',body)}catch{}
 saveChain=saveChain.then(async()=>{
  if(previousDashboard!==body)return;
  try{
   const response=await fetch('/api/dashboard/preferences',{method:'POST',keepalive:true,
     headers:{'Content-Type':'application/json','X-App-Token':state.csrf},body});
   if(!response.ok)throw Error();
  }
  catch{if(previousDashboard===body){previousDashboard='';toast('偏好暂存在本浏览器，后台同步失败')}}
 });
}
