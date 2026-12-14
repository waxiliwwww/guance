'use strict';
const marketButton=document.createElement('button');marketButton.id='market-context-open';marketButton.textContent='市场概览 ›';const marketTop=document.createElement('section');marketTop.className='market-top';marketTop.setAttribute('aria-label','主要指数');marketTop.innerHTML='<div class="market-cards" id="market-cards"></div>';marketTop.append(marketButton);document.querySelector('main').prepend(marketTop);
const marketDialog=document.createElement('dialog');marketDialog.id='market-context-dialog';marketDialog.innerHTML='<form method="dialog"><h2>市场概览</h2><button aria-label="关闭市场概览">关闭</button></form><div id="context-body">读取中…</div>';document.body.append(marketDialog);
let marketSnapshot=null,marketLoading=false;
function contextContent(d){const s=d.sections;let html='';const stamp=(s.indices.rows?.[0]?.timestamp||'').slice(0,16).replace('T',' ');html+='<p>'+esc(stamp||'指数时间未知')+'</p>';if(s.indices.available){html+='<div class="context-indices">'+s.indices.rows.map(r=>`<div>${esc(r.name)}<strong class="${tone(r.change_pct)}">${pct(r.change_pct/100)}</strong><span>${r.price.toFixed(2)}</span></div>`).join('')+'</div>';html+='<p>沪深成交额 <b>'+money(s.indices.amount)+'</b> '+(s.indices.forecast?.available?(s.indices.forecast.actual?'全天较昨 ':'预计全天较昨 ')+signedMoney(s.indices.forecast.change_amount):'预计全天 —')+'</p>'}else html+='<p>指数连接失败</p>';const b=s.breadth;html+=b.available?`<p class="context-breadth"><span class="up">涨 ${b.up}</span><span class="down">跌 ${b.down}</span><span>${esc(b.date)} · 来源日期统计</span></p>`:'<p>涨跌家数暂不可用</p>';const sectors=s.sectors;if(sectors.available){html+='<div class="sector-columns">'+[['较强行业',sectors.leaders],['较弱行业',sectors.laggards]].map(([title,rows])=>'<section><h3>'+title+'</h3>'+rows.map(r=>`<div><span>${esc(r.name)}</span><b class="${tone(r.change_pct)}">${pct(r.change_pct/100)}</b></div>`).join('')+'</section>').join('')+'</div><p>行业源未提供行情时间，以上为最近获取结果。</p>'}else html+='<p>行业数据暂不可用</p>';html+='<details><summary>来源与统计口径</summary>'+Object.values(s).map(v=>'<p>'+esc(v.available?[v.source,v.scope,v.amount_basis].filter(Boolean).join(' · '):v.error)+'</p>').join('')+'<p>获取于 '+esc(d.fetched_at.slice(0,19).replace('T',' '))+'；涨跌家数与指数可能不同步。</p></details>';return html}
function renderMarketCards(rows){$('market-cards').dataset.asOf=rows.find(r=>r.timestamp)?.timestamp||'';$('market-cards').innerHTML=rows.map(r=>{const q={date:(r.timestamp||'').slice(0,10),previous:Number.isFinite(r.change_pct)?r.price/(1+r.change_pct/100):null};return `<button class="market-card" data-market-code="${esc(r.symbol)}" title="${esc((r.timestamp||'').replace('T',' '))} · 点击查看走势"><span data-spark-label>${esc(r.name)}</span><strong class="${tone(r.change_pct)}">${Number.isFinite(r.price)?r.price.toFixed(2):'—'}</strong><b class="${tone(r.change_pct)}">${Number.isFinite(r.change_pct)?pct(r.change_pct/100):'未保存'}</b>${sparkMarkup(r.symbol,r.name,q)}</button>`}).join('')||'<span class="warning">指数数据暂不可用</span>';renderSparks()}
async function loadContext(){if(marketLoading)return;marketLoading=true;try{marketSnapshot=await api('/api/market-context');$('context-body').innerHTML=contextContent(marketSnapshot)}catch(e){$('context-body').textContent=e.message}finally{marketLoading=false}}
async function loadMarketCards(){try{const data=await api('/api/benchmarks/quotes');if(!marketSnapshot)marketSnapshot={sections:{indices:data}};renderMarketCards(data.rows);setMarketStale(data.stale,data.data_as_of||data.rows?.[0]?.timestamp)}catch(e){setMarketStale(true);if(!$('market-cards').querySelector('.market-card'))$('market-cards').innerHTML='<span class="warning">尚无已保存的指数报价</span>'}}
marketButton.onclick=()=>{marketDialog.showModal();loadContext()};loadMarketCards();setInterval(()=>{if(!document.hidden)loadMarketCards()},30000);
const movementButton=document.createElement('button');movementButton.textContent='动态清单条件';movementButton.id='movement-config-open';document.querySelector('.list-menu .menu-body').append(movementButton);
const conditionButton=document.createElement('button');conditionButton.id='dynamic-condition';conditionButton.hidden=true;document.querySelector('.list-order').after(conditionButton);conditionButton.onclick=()=>movementButton.click();
const movementDialog=document.createElement('dialog');movementDialog.id='movement-dialog';movementDialog.innerHTML='<form method="dialog"><h2>动态清单 · 仅自选</h2><button>关闭</button></form><p>按当前行情自动筛选；收藏和提醒设置不变。</p>'+[['strong','今日走强：较昨收上涨'],['retreat','冲高回落：较日内最高回落'],['rebound','低位回升：较日内最低回升']].map(([k,t])=>`<label>${t} ≥ <input id="movement-${k}" type="number" min="0.1" max="30" step="0.1"> %</label>`).join('')+'<button id="movement-save">保存条件</button><p id="movement-status" role="status"></p>';document.body.append(movementDialog);
movementButton.onclick=()=>{for(const [k,v]of Object.entries(state.movements.config))$('movement-'+k).value=v;$('movement-status').textContent=state.movements.unknown.length?'有 '+state.movements.unknown.length+' 只行情不足，未参与筛选。':'';movementDialog.showModal()};
$('movement-save').onclick=async()=>{try{const cfg={};for(const k of ['strong','retreat','rebound'])cfg[k]=Number($('movement-'+k).value);await api('/api/movements/config',cfg);movementDialog.close();await refresh()}catch(e){$('movement-status').textContent=e.message}};
let movementFilterRestored=false;const baseRenderList=renderList;renderList=function(){const chosen=movementFilterRestored?$('filter').value:(localStorage.getItem('etf-list-filter')||$('filter').value);movementFilterRestored=true;for(const g of state.movements?.groups||[]){let o=$('filter').querySelector('option[value="auto:'+g.id+'"]');if(!o){o=document.createElement('option');o.value='auto:'+g.id;$('filter').append(o)}o.textContent='动态 · '+g.name+' '+g.matches.length}if(chosen)$('filter').value=chosen;else{const saved=localStorage.getItem('etf-list-filter');if(saved?.startsWith('auto:'))$('filter').value=saved}baseRenderList();const rule=state.movements?.groups.find(g=>'auto:'+g.id===$('filter').value);conditionButton.hidden=!rule;if(rule)conditionButton.textContent=({strong:'较昨收涨',retreat:'较日高回落',rebound:'较日低回升'}[rule.id])+' ≥'+rule.threshold+'% · 条件 ›';$('filter').title=rule?rule.name+' ≥ '+rule.threshold+'%；仅自选，'+state.movements.unknown.length+'只数据不足':'筛选自选'};

$('market-cards').onclick=async e=>{const b=e.target.closest('[data-market-code]');if(!b)return;try{await api('/api/workbench/view',{codes:[b.dataset.marketCode],mode:'single',period:deskPeriod,indicators:deskPrefs.single});await refresh()}catch(err){toast(err.message)}};

function setMarketStale(stale,stamp){stamp=stamp||$('market-cards').dataset.asOf;let el=$('market-cache-state');if(!el){el=document.createElement('span');el.id='market-cache-state';el.className='warning';marketTop.append(el)}el.hidden=!stale;el.textContent='更新失败 · 保留上次报价'+(stamp?' '+stamp.slice(5,16).replace('T',' '):'')}

const signalStrip=document.createElement('div');
signalStrip.id='signal-tracking';signalStrip.className='tabs sub';signalStrip.setAttribute('aria-label','信号跟踪');
document.querySelector('.desk-controls').after(signalStrip);
function renderSignalTracking(){
 const track=state?.movements?.tracking?.[selected],monitor=state?.assistant_monitor;
 signalStrip.hidden=!track;
 if(!track)return;
 const phase=state.phase==='intraday'?'信号跟踪':'信号跟踪 · 休市';
 const label=monitor?.enabled?phase:'信号跟踪 · 已暂停';
 if(!track.time){signalStrip.textContent=label+' · 暂无可用报价';return}
 signalStrip.innerHTML='<span>'+esc(label)+'</span>'+track.conditions.map(c=>
   '<span class="'+(c.met?'warning':'')+'">'+esc(c.name)+' '+c.value.toFixed(2)+'% / '+c.threshold+'% '+(c.met?'已满足':'观察中')+'</span>'
 ).join('')+'<time>'+esc(track.time.slice(11,19))+'</time>';
}
const signalFollowup=document.createElement('section');
signalFollowup.id='signal-followup';
signalFollowup.hidden=true;
signalFollowup.setAttribute('aria-label','主图最近信号');
signalStrip.after(signalFollowup);
function renderSignalFollowup(){
 const live=state?.events?.find(e=>e.code===selected&&e.kind==='观察条件');
 const history=instrumentEvents.get(selected)?.rows?.find(e=>e.kind==='观察条件');
 const event=history&&(!live||history.id>live.id)?history:live;
 const [title,...lines]=(event?.body||'').split('\n');
 const labels=['为什么看','接下来等','停止跟踪'];
 const details=labels.map(label=>lines.find(line=>line.startsWith(label+'：'))?.slice(label.length+1));
 signalFollowup.hidden=details.some(detail=>!detail);
 if(signalFollowup.hidden)return;
 signalFollowup.innerHTML='<header><strong>'+esc(title)+'</strong><time>'+esc(event.created.slice(0,19).replace('T',' '))+'</time></header><dl>'+
   labels.map((label,i)=>'<div><dt>'+label+'</dt><dd>'+esc(details[i])+'</dd></div>').join('')+'</dl>';
}
const signalDetail=renderDetail;renderDetail=function(){signalDetail();renderSignalTracking();renderSignalFollowup()};
