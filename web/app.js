'use strict';
let state=null,selected=localStorage.getItem('etf-selected'),connected=true,stopped=false,testEventId=null,focusedEpisode=null;
const $=id=>document.getElementById(id);
const escapeHTML=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const number=(x,n=3)=>Number.isFinite(x)?x.toFixed(n):'—';
const date=s=>s?new Date(s).toLocaleString('zh-CN',{hour12:false}):'尚无数据';
function toast(message,error=false){$('toast').textContent=message;$('toast').className=error?'error':'';$('toast').hidden=false;clearTimeout(toast.timer);toast.timer=setTimeout(()=>$('toast').hidden=true,7000)}
async function api(path,data){const response=await fetch(path,data===undefined?{signal:AbortSignal.timeout(30000)}:{signal:AbortSignal.timeout(30000),method:'POST',headers:{'Content-Type':'application/json','X-App-Token':state?.csrf||''},body:JSON.stringify(data)});const body=await response.json();if(!response.ok)throw new Error(body.error||'请求失败');return body}
async function action(fn,button){if(button)button.disabled=true;try{await fn();await refresh()}catch(e){toast(e.message,true)}finally{if(button)button.disabled=false}}
function eventCard(e,full=false){return `<article data-event="${e.id}" tabindex="0" role="button" aria-label="查看提醒详情" class="event ${full?'event-full':''}"><div class="event-heading"><span class="pill ${['失效','数据异常','基准变化'].includes(e.kind)?'bad':e.kind==='接近支撑'?'warn':''}">${escapeHTML(e.kind)}</span><small>${escapeHTML(date(e.created))}</small></div><p>${escapeHTML(e.body)}</p><div><small>${escapeHTML(e.delivery)}</small><small>${escapeHTML(e.detail)}</small></div></article>`}
function render(){
 const current=state.watches.find(w=>w.code===selected)||state.watches[0];if(current){selected=current.code;localStorage.setItem('etf-selected',selected)}
 const failures=state.watches.filter(w=>w.enabled&&w.data.health==='数据异常').length;
 $('heartbeat').textContent=state.busy?'正在检查':!state.enabled?'监控已暂停':failures?`${failures} 只数据异常`:state.phase==='closed'?'后台运行 · 非监控时段':'监控运行中';$('heartbeat').className='pill'+(failures?' bad':!state.enabled?' warn':'');
 if(testEventId){const e=state.events.find(e=>e.id===testEventId);if(e)$('test-result').textContent=e.delivery+'：'+(e.detail||'等待后台发送');}
 $('overview').textContent=state.watches.length?`${state.watches.length} 只自选，集中关注`:'你的 ETF 工作台';
 $('summary-text').textContent=`${state.phase==='intraday'?'交易时段':state.phase==='closing'?'收盘核对时段':'非监控时段'} · 每 ${state.parameters.interval_seconds/60} 分钟检查 · 微信${state.wechat_configured?'已配置':'尚未配置'}`;
 $('toggle').textContent=state.enabled?'暂停监控':'恢复监控';$('check').disabled=state.busy;$('check').textContent=state.busy?'检查中…':'立即检查';
 $('watch-count').textContent=state.watches.length+' 只';$('event-count').textContent=state.events.length;
 $('watchlist').innerHTML=state.watches.map(w=>`<button class="watch ${w.code===selected?'selected':''}" data-code="${w.code}"><strong>${escapeHTML(w.name)}</strong><span class="row"><span>${w.code} · ${w.enabled?'监控':'已暂停'}</span><span>${number(w.data.quote?.price)}</span></span><small>${escapeHTML(!state.enabled||!w.enabled?'监控已暂停':w.data.health==='数据异常'?'数据异常':w.data.signal||'等待首次检查')}</small></button>`).join('');
 $('suggestions').innerHTML=state.candidates.filter(c=>!state.watches.some(w=>w.code===c.code)).map(c=>`<button class="suggestion" data-add="${c.code}">＋ ${escapeHTML(c.name)}<small>${c.code}</small></button>`).join('')||'<small>三个候选均已加入。</small>';
 $('empty').hidden=!!current;$('stock-detail').hidden=!current;
 if(current)renderDetail(current);
 const active=state.episodes.filter(e=>e.status==='观察中'&&(!selected||e.code===selected));
 $('observations').innerHTML=active.length?active.map(e=>`<div class="event"><span class="pill warn">${state.enabled&&current?.enabled?'等待确认':'观察已暂停'}</span><p>${escapeHTML(e.code)} · 支撑 ${number(e.payload.value)}<br>${escapeHTML(e.payload.labels.join('、'))}</p><small>${e.date} 进入观察 · ${e.payload.confirm_days} 个交易日内确认</small></div>`).join(''):'<p class="muted">当前没有等待确认的信号。满足条件时会自动进入观察。</p>';
 $('recent-events').innerHTML=state.events.filter(e=>!selected||!e.code||e.code===selected).slice(0,3).map(e=>eventCard(e)).join('')||'<p class="muted">尚无提醒。可以体验模拟流程或发送微信测试。</p>';
 $('events').innerHTML=state.events.map(e=>eventCard(e,true)).join('')||'<div class="empty"><h3>尚无提醒记录</h3><p>条件触发、数据异常和微信测试都会在这里留下记录。</p></div>';
 $('last-check').textContent='最近完整检查：'+date(state.last_check);
}
function renderDetail(w){const d=w.data,q=d.quote,a=d.analysis;$('stock-code').textContent=w.code+' · '+(q?.kind==='stock'?'A股':'场内ETF');$('stock-name').textContent=w.name;$('price').textContent=number(q?.price);const change=q?(q.price/q.previous-1)*100:null;$('change').textContent=change===null?'':`${change>=0?'+':''}${number(change,2)}%`;$('change').className=change>=0?'up':'down';
 $('data-status').textContent=d.health?`${d.health} · ${!state.enabled||!w.enabled?'监控已暂停':d.signal||''}\n${d.message||''}${q?'\n'+q.source+' · 行情时间 '+date(q.timestamp):''}`:'正在获取行情和历史数据…';$('data-status').className='notice'+(d.health==='数据异常'?' error':'');
 $('rule-mode').value=w.mode;$('watch-toggle').textContent=w.enabled?'暂停此标的':'恢复此标的';
 $('metrics').innerHTML=[['市场结构',a?.trend||'待计算'],['MA20',number(a?.ma20)],['波动 ATR14',number(a?.atr)]].map(([label,v])=>`<div class="metric"><span>${label}</span><strong>${escapeHTML(v)}</strong></div>`).join('');
 $('supports').innerHTML=a?.supports?.length?a.supports.map(s=>`<div class="support"><div>${escapeHTML(s.label)}<br><span>${escapeHTML(s.kind)}</span></div><div>${number(s.value)}<br><span>± ${number(s.width)}</span></div></div>`).join(''):'<p class="muted">当前未识别出符合所选形态的支撑，不强行生成信号。</p>';
 $('rule-explanation').textContent=`接近支撑先预警；${state.parameters.confirm_days} 个交易日内收盘守住支撑并超过昨日最高价才确认。持续停留不重复提醒。`;
 $('chart-basis').textContent=(d.bars?.[0]?.price_basis==='day'?'前复权请求 · 接口返回 day':'前复权')+' · 最近 90 个交易日';
 const frozen=focusedEpisode?.code===w.code?focusedEpisode.payload:null;
 $('frozen-note').textContent=frozen?`所选提醒的冻结支撑 ${number(frozen.value)} ± ${number(frozen.width)} · ${focusedEpisode.date} · ${frozen.labels.join('、')}`:'';
 drawChart(d.bars||[],a,q,frozen);
}
function drawChart(input,a,q,frozen){input=input.map(b=>({...b}));if(q&&input.at(-1)?.date===q.date)input[input.length-1]={...input.at(-1),close:q.price,high:q.high,low:q.low};let bars=input.slice(-90).map(b=>({...b}));if(q&&bars.length&&bars.at(-1).date===q.date)bars[bars.length-1]={...bars.at(-1),close:q.price,high:q.high,low:q.low};if(bars.length<2){$('chart').innerHTML='<p class="muted">历史行情到齐后显示走势。</p>';return}
 const W=760,H=260,pad={l:12,r:62,t:16,b:30};const supports=frozen?[{...frozen,label:'原提醒支撑'}]:a?.supports||[];let min=Math.min(...bars.map(b=>b.low)),max=Math.max(...bars.map(b=>b.high));const span=Math.max(max-min,.01);min-=span*.08;max+=span*.08;const x=i=>pad.l+i/(bars.length-1)*(W-pad.l-pad.r),y=v=>pad.t+(max-v)/(max-min)*(H-pad.t-pad.b);
 let svg=`<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="历史收盘走势，浅绿价格线、黄色20日均线、紫色支撑区域"><title>最近90个交易日收盘走势</title>`;
 for(let i=0;i<5;i++){let v=min+(max-min)*i/4,yy=y(v);svg+=`<line x1="${pad.l}" x2="${W-pad.r}" y1="${yy}" y2="${yy}" stroke="#263344"/><text x="${W-pad.r+8}" y="${yy+4}" fill="#8ea1b6" font-size="11">${number(v)}</text>`}
 for(const s of supports){if(s.value<min||s.value>max)continue;svg+=`<rect x="12" y="${y(Math.min(max,s.value+s.width))}" width="${W-pad.r-12}" height="${Math.max(1,y(Math.max(min,s.value-s.width))-y(Math.min(max,s.value+s.width)))}" fill="#a998e9" opacity=".09"/><line x1="12" x2="${W-pad.r}" y1="${y(s.value)}" y2="${y(s.value)}" stroke="#a998e9" stroke-dasharray="4 5"/>`}
 for(let i=0;i<bars.length;i++){const b=bars[i];svg+=`<circle cx="${x(i)}" cy="${y(b.close)}" r="7" fill="transparent"><title>${b.date} 开 ${number(b.open)} 高 ${number(b.high)} 低 ${number(b.low)} 收 ${number(b.close)}</title></circle>`;}
 const points=bars.map((b,i)=>`${x(i)},${y(b.close)}`).join(' ');svg+=`<polyline points="${points}" fill="none" stroke="#75dcca" stroke-width="2.5"/>`;
 const offset=input.length-bars.length;let ma=[];for(let i=0;i<bars.length;i++){let end=offset+i;if(end>=19){let vals=input.slice(end-19,end+1).map(b=>b.close);ma.push(`${x(i)},${y(vals.reduce((a,b)=>a+b,0)/20)}`)}}svg+=`<polyline points="${ma.join(' ')}" fill="none" stroke="#e6bd76" stroke-width="1.5"/>`;
 svg+=`<text x="12" y="255" fill="#8ea1b6" font-size="11">${bars[0].date}</text><text x="${W-pad.r}" y="255" fill="#8ea1b6" text-anchor="end" font-size="11">${bars.at(-1).date}</text></svg>`;$('chart').innerHTML=svg;
}
async function refresh(){if(stopped)return;try{state=await api('/api/state');connected=true;render()}catch(e){connected=false;$('heartbeat').textContent='后台连接中断';$('heartbeat').className='pill bad';$('summary-text').textContent='无法连接本机后台，请重新启动；当前页面可能是旧数据。';$('check').disabled=true}}
async function add(code,button){await action(async()=>{await api('/api/watch/add',{code});selected=code;$('code').value='';toast('已添加，正在获取历史行情')},button)}
$('add-form').addEventListener('submit',e=>{e.preventDefault();add($('code').value.trim(),e.submitter)});
$('suggestions').addEventListener('click',e=>{const b=e.target.closest('[data-add]');if(b)add(b.dataset.add,b)});
$('watchlist').addEventListener('click',e=>{const b=e.target.closest('[data-code]');if(b){selected=b.dataset.code;focusedEpisode=null;render()}});
$('check').onclick=e=>action(async()=>{const result=await api('/api/check',{});toast(result.started?'已开始检查，结果将自动更新':'正在检查，请稍候')},e.currentTarget);
$('toggle').onclick=e=>action(()=>api('/api/settings',{enabled:!state.enabled}),e.currentTarget);
$('watch-toggle').onclick=e=>action(()=>{const w=state.watches.find(w=>w.code===selected);return api('/api/watch/update',{code:selected,enabled:!w.enabled,mode:w.mode})},e.currentTarget);
$('rule-mode').onchange=e=>action(()=>{const w=state.watches.find(w=>w.code===selected);return api('/api/watch/update',{code:selected,enabled:!!w.enabled,mode:e.target.value})});
$('remove').onclick=e=>{if(confirm('移除此标的？已有提醒记录保留，正在观察的事件将停止。'))action(()=>api('/api/watch/remove',{code:selected}),e.currentTarget)};
document.querySelectorAll('[data-tab]').forEach(b=>b.onclick=()=>{document.querySelectorAll('[data-tab]').forEach(t=>t.classList.toggle('active',t===b));$('watch-tab').hidden=b.dataset.tab!=='watch';$('events-tab').hidden=b.dataset.tab!=='events'});
$('settings-open').onclick=()=>{if(!state)return;const p=state.parameters;$('interval').value=p.interval_seconds;$('band').value=p.band_atr;$('days').value=p.confirm_days;$('token').value='';$('token-state').textContent=state.wechat_configured?'（已保存）':'（未配置）';$('settings').showModal()};
document.querySelectorAll('[data-close]').forEach(b=>b.onclick=()=>$(b.dataset.close).close());
$('settings-form').onsubmit=e=>{e.preventDefault();action(async()=>{await api('/api/settings',{token:$('token').value.trim(),parameters:{interval_seconds:Number($('interval').value),band_atr:Number($('band').value),confirm_days:Number($('days').value)}});$('token').value='';toast('设置已保存');$('settings').close()},e.submitter)};
$('test-notify').onclick=e=>action(async()=>{if($('token').value.trim()){await api('/api/settings',{token:$('token').value.trim()});$('token').value=''}const r=await api('/api/notify/test',{});testEventId=r.id;$('test-result').textContent=r.delivery+'：'+(r.detail||'等待后台发送')},e.currentTarget);
$('clear-token').onclick=e=>{if(confirm('清除本机保存的微信 token？监控记录不会删除。'))action(async()=>{await api('/api/settings',{clear_token:true});$('token-state').textContent='（已清除）';toast('本机密钥已清除')},e.currentTarget)};
$('shutdown').onclick=async()=>{if(!confirm('退出后台后将停止监控，直到你再次启动。确定退出？'))return;try{await api('/api/shutdown',{});stopped=true;$('settings').close();$('heartbeat').textContent='后台已退出';$('heartbeat').className='pill warn';$('summary-text').textContent='监控已停止；双击“打开ETF观察”可重新启动。';$('check').disabled=true;toast('正在退出后台，当前页面保留最后记录')}catch(e){toast(e.message,true)}};
async function demo(){await action(async()=>{const d=await api('/api/demo');$('demo-content').innerHTML=d.steps.map((s,i)=>`<div class="demo-step"><span class="eyebrow">${i===2?'分支':'步骤 '+(i+1)}</span><p>${escapeHTML(s)}</p></div>`).join('');$('demo').showModal()})}
$('demo-open').onclick=demo;$('empty-demo').onclick=demo;
function showEvent(id){const e=state.events.find(e=>e.id===Number(id));if(!e)return;
 $('event-detail-body').textContent=e.body+'\n\n'+date(e.created)+'\n'+e.delivery+' · '+e.detail;
 const epId=e.unique_key?.match(/^episode:(\d+):/);focusedEpisode=epId?state.episodes.find(x=>x.id===Number(epId[1])):null;
 $('event-go').hidden=!state.watches.some(w=>w.code===e.code);
 $('event-go').onclick=()=>{selected=e.code;$('event-detail').close();document.querySelector('[data-tab="watch"]').click();render();$('stock-detail').scrollIntoView({block:'start',behavior:'smooth'})};
 $('event-detail').showModal();
}
for(const id of ['events','recent-events']){ $(id).onclick=e=>{const card=e.target.closest('[data-event]');if(card)showEvent(card.dataset.event)};$(id).onkeydown=e=>{if(e.key==='Enter'){const card=e.target.closest('[data-event]');if(card)showEvent(card.dataset.event)}};}
refresh();setInterval(refresh,5000);
