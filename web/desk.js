'use strict';
const deskIndicators=['MA','BOLL','VOL','MACD','RSI','KDJ','ATR','CCI','ROC','OBV'];
let deskPrefs={single:['MA','VOL','MACD'],multi:['MA','VOL'],pinned:['BOLL'],adjust:'qfq',axis:'percent'};
try{const v=JSON.parse(localStorage.getItem('etf-live-chart-prefs')||'null');if(v){for(const k of ['single','multi','pinned'])if(Array.isArray(v[k]))deskPrefs[k]=v[k].filter(n=>deskIndicators.includes(n)).slice(0,k==='multi'?3:10);if(['qfq','none','hfq'].includes(v.adjust))deskPrefs.adjust=v.adjust;if(['percent','price'].includes(v.axis))deskPrefs.axis=v.axis}}catch(e){}
let deskMode='single',deskPeriod='intraday',deskCharts=new Map(),deskGeneration=0,deskCompare=[],deskMeasuring=false;
const deskAuction=new Map(),deskFallbacks=new Set();
let viewTimer;function persistViews(){localStorage.setItem('etf-chart-views',JSON.stringify(deskViews))}
let deskViews={};try{deskViews=JSON.parse(localStorage.getItem('etf-chart-views')||'{}');const last=localStorage.getItem('etf-chart-period');if([...$('desk-period').options].some(o=>o.value===last))deskPeriod=last}catch(e){}$('desk-period').value=deskPeriod;
const signedMoney=v=>(v>=0?'+':'−')+money(Math.abs(v));
function rememberView(row){if(row.data.period==='intraday'||!row.el.clientWidth)return;const r=row.c.getVisibleRange(),bars=row.data.bars;deskViews[[row.data.code,row.data.period,row.data.adjust].join(':')]={space:row.c.getBarSpace(),right:bars[Math.max(0,Math.min(bars.length-1,r.to-1))]?.timestamp,latest:r.to>=bars.length};clearTimeout(viewTimer);viewTimer=setTimeout(persistViews,180)}
function restoreView(row){const v=deskViews[[row.data.code,row.data.period,row.data.adjust].join(':')];if(!v)return;row.c.setBarSpace(v.space);if(v.latest)row.c.scrollToRealTime();else{const i=row.data.bars.findIndex(b=>b.timestamp>=v.right);if(i>=0)row.c.scrollToDataIndex(i)}}
addEventListener('pagehide',()=>{for(const r of deskCharts.values())rememberView(r);persistViews()});
const deskData=new Map(),deskRegistered=new Set(),deskAxisRefs=new Map();
const indicatorFields={MA:['ma5','ma10','ma20','ma60'],BOLL:['mid','upper','lower'],VOL:['volume','ma5','ma10'],MACD:['dif','dea','hist'],RSI:['rsi'],KDJ:['k','d','j'],ATR:['atr'],CCI:['cci'],ROC:['roc'],OBV:['obv']};
const money=v=>Number.isFinite(v)?v>=1e8?(v/1e8).toFixed(2)+'亿':v>=1e4?(v/1e4).toFixed(2)+'万':v.toFixed(0):'—';
function savePrefs(){localStorage.setItem('etf-live-chart-prefs',JSON.stringify(deskPrefs))}
const originalDetail=renderDetail;
renderDetail=function(){originalDetail();const w=watch();if(!w)return;const q=w.data.quote;if(q){$('price').textContent=pct(q.price/q.previous-1);$('change').textContent=priceFor(q.price,w.code)+(q.kind==='index'?' 点':' 元')}$('code').textContent=w.code; $('alert-open').textContent=w.enabled?'调整形态提醒':'形态提醒';compactHeader(w);renderQuick();renderLiveTimeline();drawSupportObservation(w.code);loadInstrumentEvents(w.code);loadOverview(w.code)};
let overviewTicket=0;const overviewCache=new Map();
async function loadOverview(code){const ticket=++overviewTicket,box=$('market-summary');if(box.dataset.code!==code){delete box.dataset.ready;box.innerHTML='<span>近5日 <b>—</b></span><span>近20日 <b>—</b></span><span>成交额 <b>—</b></span>';box.dataset.code=code}try{let cached=overviewCache.get(code);const d=cached&&Date.now()-cached.at<25000?cached.data:await api('/api/overview?code='+code);if(d!==cached?.data)overviewCache.set(code,{data:d,at:Date.now()});if(ticket!==overviewTicket||selected!==code)return;const w=watch(),q=d.quote||w.data.quote;if(w.ephemeral&&d.quote&&(!w.data.quote||q.timestamp>=w.data.quote.timestamp)){w.data.quote=q;$('price').textContent=pct(q.price/q.previous-1);$('change').textContent=priceFor(q.price,code)+(q.kind==='index'?' 点':' 元');$('price-block').className=tone(q.price-q.previous)}box.innerHTML=[5,20].map(n=>{const r=d.returns[String(n)];return `<span title="${esc(r?r.start.slice(0,10)+' → '+r.end.slice(0,10)+' · '+r.basis:d.errors.returns||'历史不足')}">近${n}日 <b class="${r?tone(r.change_pct):''}">${r?pct(r.change_pct/100):'—'}</b></span>`}).join('');const v=d.activity;box.innerHTML+=`<span title="${esc(v?v.date+' '+v.time+'：'+money(v.current_amount)+' 元；'+v.previous_date+' 同时：'+money(v.previous_amount)+' 元。'+v.basis:d.errors.activity||'缺少可比数据')}">成交额 <b class="activity-value">${money(q.amount)}</b><span class="amount-difference">${v?.forecast?.available?(v.forecast.actual?'全天较昨 ':'预计全天较昨 ')+signedMoney(v.forecast.change_amount):'预计全天 —'}</span></span>`;if(d.stale)box.innerHTML+='<span class="warning">缓存截至 '+esc(d.data_as_of||d.date)+'</span>';box.dataset.ready=code}catch(e){if(ticket===overviewTicket){if(box.dataset.ready===code){box.querySelector('.overview-stale')?.remove();box.insertAdjacentHTML('beforeend','<span class="warning overview-stale">沿用上次统计</span>');return}box.innerHTML='<span>成交额 <b>'+money(watch()?.data.quote?.amount)+'</b></span><span class="warning" title="'+esc(e.message)+'">近期统计暂不可用</span>'}}}
$('quote-details-open').onclick=()=>$('book-open').click();
$('name').parentElement.parentElement.append($('price-block').parentElement);
renderBrief=function(){renderLiveTimeline()};
function renderQuick(){$('compare-selection').hidden=deskMode!=='compare';const list=deskMode==='single'?deskPrefs.single:deskPrefs.multi;const quickHTML=deskPrefs.pinned.map(n=>`<button data-indicator="${n}" class="${list.includes(n)?'active':''}">${n}</button>`).join('');const quick=$('quick-indicators');if(quick.dataset.last!==quickHTML){quick.innerHTML=quickHTML;quick.dataset.last=quickHTML}$('single-view').classList.toggle('active',deskMode==='single');$('compare-view').classList.toggle('active',deskMode==='compare');$('compare-view').textContent=deskMode==='compare'?'退出对比':'对比'}
const instrumentEvents=new Map();
async function loadInstrumentEvents(code){
 const old=instrumentEvents.get(code);
 if(old?.pending||old&&Date.now()-old.at<15000)return;
 const current={at:Date.now(),pending:true,rows:old?.rows};instrumentEvents.set(code,current);
 try{current.rows=await api('/api/instrument-events?code='+encodeURIComponent(code))}
 catch(e){current.error=e.message}
 finally{current.pending=false;if(selected===code)renderLiveTimeline();drawSupportObservation(code)}
}
function observationSummary(body){
 const model=body.match(/(?:模型判断|智能体判断)[：:]\s*([^\n]+)/)?.[1];
 const line=(model||body.trim().split('\n')[0]||'').replaceAll('**','');
 const sentence=line.match(/^.*?[。！？]/u)?.[0]||line;
 const gist=sentence.split(/[，；](?:且该事件的PushPlus|本轮不追加|当前没有足以追加|值得追加|暂不足|不足以追加|不重复通知|不需要追加|不能据此|无需追加)/)[0];
 return gist.length<=64?gist:gist.slice(0,63)+'…';
}
function chartEvents(code){
 const byId=new Map((instrumentEvents.get(code)?.rows||[]).map(e=>[e.id,e]));
 for(const e of state.events){if(e.code===code)byId.set(e.id,e)}
 return [...byId.values()];
}
let showObservations=false;
const historyToggle=document.createElement('button');
historyToggle.id='toggle-observations';
historyToggle.textContent='显示观察记录';
$('chart-latest').after(historyToggle);
historyToggle.onclick=()=>{
 showObservations=!showObservations;
 historyToggle.textContent=showObservations?'隐藏观察记录':'显示观察记录';
 if(!showObservations&&expandedSupport)collapseSupport.click();
 renderLiveTimeline();
};
function timelineEntries(code){
 const entries=[],seen=new Set();
 for(const e of chartEvents(code).sort((a,b)=>a.id-b.id)){
  if(!/条件|策略|接近支撑|确认|失效|到期|跟踪方案|买入|卖出|加仓|减仓/.test(e.kind))continue;
  if(!showObservations&&!/^(买入|卖出|加仓|减仓)(信号|提醒|成交)?$/.test(e.kind))continue;
  const lines=e.body.split('\n'),support=supportObservation(e);
  const title=support?'进入观察区':e.kind==='观察条件'?lines[0].split(' · ')[0]:e.kind==='跟踪方案'?lines[0]:e.kind;
  const quote=e.body.match(/记录价\s*([\d.]+)/)?.[1];
  const move=e.body.match(/较(?:昨收上涨|日内高点回落|日内低点回升)\s*[\d.]+%/)?.[0];
  const body=support?'报价 '+support.trigger+' · 距支撑 '+support.distance:
   move?[move,quote&&'报价 '+quote].filter(Boolean).join(' · '):
   observationSummary((e.kind==='跟踪方案'?lines[2]:lines[1])||lines[0]||'');
  const key=[e.created.slice(0,10),title,e.kind==='观察条件'?'':e.unique_key||body].join('|');
  if(seen.has(key))continue;
  seen.add(key);
  entries.push({id:'event-'+e.id,time:e.created,type:'观察',title,body:body===title?'':body,
   price:support?.price||Number(quote)||null,supportId:support?.id});
 }
 const pick=state.tracking?.rows?.find(x=>x.code===code);
 if(pick&&Number.isFinite(pick.evidence?.relative5)&&Number.isFinite(pick.evidence.relative20)){
  const e=pick.evidence;
  entries.push({id:'pick-'+pick.since,time:e.at||pick.since,type:'观察',title:'入选五日追踪',
   body:'跑赢沪深300ETF（510300） · 5日 +'+(100*e.relative5).toFixed(2)+' / 20日 +'+(100*e.relative20).toFixed(2)+' 个百分点'});
 }
 for(const a of state.workbench?.annotations||[]){if(a.code!==code)continue;const news=a.kind==='news';entries.push({id:'annotation-'+a.id,time:news?a.published_at:a.updated,type:news?'关联消息':'图上方案',title:a.title,body:a.body.split('\n')[0].slice(0,140),url:a.source_url,source:a.body+'\n'+a.source+' · '+(news?'发布时间 '+a.published_at:'参考日 '+a.reference_date+'，至 '+a.expires)+'\n'+(news?'消息按发布时间关联，不据此断言涨跌因果。':'该标注是分析方案，提醒由已启用规则单独执行。')})}
 for(const n of state.workbench?.notes||[]){
  if(!n.codes.includes(code))continue;
  if(n.assistant_job_id||n.kind==='discussion')continue;
  entries.push({id:'note-'+n.id,time:n.updated,type:n.kind==='strategy'?'策略记录':'点评',title:n.title,body:observationSummary(n.body),source:n.body+'\n'+(n.source||'')});
 }
 return entries.filter(e=>showObservations||e.id.startsWith('event-'))
  .sort((a,b)=>b.time.localeCompare(a.time)||b.id.localeCompare(a.id)).slice(0,30);
}
function timelineBar(time,data){
 const day=time.slice(0,10),minute=time.slice(0,16).replace(' ','T'),period=data.period;
 const clock=minute.slice(11),bars=data.bars;
 if(period==='intraday'||Number(period)>0){
  if(clock<'09:30'||clock>'15:00'||(clock>'11:30'&&clock<'13:00'))return -1;
  return bars.findIndex(b=>{
   if(b.placeholder||b.auction||b.date.slice(0,10)!==day)return false;
   const end=b.date.slice(0,16).replace(' ','T');
   if(period==='intraday')return end===minute;
   const delta=Date.parse(end+'Z')-Date.parse(minute+'Z');
   return delta>=0&&delta<Number(period)*60000;
  });
 }
 const bucket=d=>{
  if(period==='week'){
   const t=new Date(d.slice(0,10)+'T00:00Z');
   return +t-((t.getUTCDay()+6)%7)*86400000;
  }
  return d.slice(0,period==='month'?7:period==='year'?4:10);
 };
 const target=bucket(day);
 return bars.findIndex(b=>!b.placeholder&&!b.auction&&bucket(b.date)===target);
}
klinecharts.registerOverlay({
 name:'keyEvent',totalStep:2,needDefaultPointFigure:false,needDefaultXAxisFigure:false,needDefaultYAxisFigure:false,
 createPointFigures:({coordinates,bounding,overlay})=>{
  const p=coordinates[0];if(!p||p.x<0||p.x>bounding.width)return [];
  const {active,label}=overlay.extendData,color=active?'#ffdb85':'#8cc9ff';
  const figures=[{type:'circle',attrs:{...p,r:8},styles:{style:'fill',color:color+'44'}},
   {type:'circle',attrs:{...p,r:4},styles:{style:'fill',color}}];
  if(active){
   figures.unshift({type:'line',attrs:{coordinates:[{x:p.x,y:0},{x:p.x,y:bounding.height}]},styles:{style:'dashed',color:'#ffdb8599',size:1},ignoreEvent:true});
   figures.push({type:'text',attrs:{x:p.x+(p.x>bounding.width/2?-10:10),align:p.x>bounding.width/2?'right':'left',y:p.y>95?p.y-22:p.y+24,text:label,baseline:'middle'},styles:{color,size:12,backgroundColor:'#182636',paddingLeft:5,paddingRight:5,paddingTop:3,paddingBottom:3}});
  }
  return figures;
 }
});
function linkTimeline(code,events){
 const row=deskCharts.get(code);
 if(!row||deskMode!=='single'||row.data.period!==deskPeriod)return events;
 const groups=new Map();
 for(const e of events){
  const i=timelineBar(e.time,row.data);
  if(i<0)continue;
  e.bar=i;
  if(!groups.has(i))groups.set(i,[]);
  groups.get(i).push(e);
 }
 row.timelineGroups=groups;
 const visible=events.filter(e=>e.bar!=null||e.source);
 if(!visible.some(e=>e.id===row.picked))row.picked=null;
 const key=JSON.stringify([...groups].map(([i,items])=>[i,items.map(e=>e.id),row.data.bars[i].timestamp,row.data.bars[i].close]));
 if(row.timelineKey!==key){
  row.timelineKey=key;row.hoverBar=null;
  drawTimeline(row);
 }
 return visible;
}
function drawTimeline(row){
 row.c.removeOverlay({groupId:'key-events'});
 for(const [i,items] of row.timelineGroups){
  const b=row.data.bars[i],e=items.find(x=>x.id===row.picked)||items[0];
  if(e.id!==row.picked)continue;
  const active=true,exact=e.price&&row.data.period==='intraday';
  const value=exact?e.price:b.close;
  const label=(row.data.period==='intraday'?'':e.time.slice(5,10)+' ')+e.time.slice(11,16)+' '+e.title.slice(0,10)+' · '+(e.price?'报价 ':'收盘 ')+priceFor(e.price||value,selected);
  row.c.createOverlay({id:'key-event-'+i,groupId:'key-events',name:'keyEvent',lock:true,points:[{timestamp:b.timestamp,value}],
   extendData:{label,active},onClick:()=>{
    const next=items[(items.findIndex(x=>x.id===row.picked)+1)%items.length];
    locateTimeline(next.id,true);return true;
   }});
 }
}
function highlightTimeline(row,i){
 if(!row.timelineGroups||row.hoverBar===i)return;
 row.hoverBar=i;
 const hits=row.timelineGroups.get(i);
 for(const card of $('live-events').children)card.classList.toggle('is-hit',!!hits?.some(e=>e.id===card.dataset.key));
}
function locateTimeline(id,fromChart=false){
 const row=deskCharts.get(selected);
 if(!row?.timelineGroups||deskMode!=='single'||row.data.period!==deskPeriod)return;
 const group=[...row.timelineGroups].find(([,items])=>items.some(e=>e.id===id));
 if(!group)return;
 const [i]=group;
 row.picked=!fromChart&&row.picked===id?null:id;
 for(const card of $('live-events').children){
  const active=card.dataset.key===row.picked;
  card.classList.toggle('is-picked',active);
  if(active&&fromChart){
   const host=$('live-events');
   host.scrollTop+=card.getBoundingClientRect().top-host.getBoundingClientRect().top-8;
  }
 }
 const range=row.c.getVisibleRange();
 if(i<range.from||i>=range.to)row.c.scrollToDataIndex(i,0);
 drawTimeline(row);
}
$('live-events').addEventListener('keydown',e=>{
 if(e.target.matches('article.is-linked')&&['Enter',' '].includes(e.key)){e.preventDefault();locateTimeline(e.target.dataset.key)}
});
$('live-charts').addEventListener('mouseleave',()=>{const row=deskCharts.get(selected);if(row)highlightTimeline(row,null)});
// Price levels use the candle scale. Keep off-screen levels out of the axis range.
klinecharts.registerOverlay({
 name:'decisionLevels',totalStep:2,needDefaultPointFigure:false,needDefaultXAxisFigure:false,needDefaultYAxisFigure:false,
 createPointFigures:({coordinates,bounding,overlay})=>{
  const {width,height}=bounding,anchor=coordinates[0]?.x;
  if(!Number.isFinite(anchor)||anchor<0||anchor>width||height<90)return [];
  const labels=overlay.extendData.map((d,i)=>({...d,y:coordinates[i]?.y})).filter(d=>Number.isFinite(d.y)).sort((a,b)=>a.y-b.y);
  const rightRoom=width-anchor>170;
  const figs=[],left=rightRoom?anchor+12:Math.max(6,anchor-255);
  let prev=48;
  labels.forEach(({y,text,color},i)=>{
   const inside=y>=0&&y<=height;
   const tag=Math.min(height-25-25*(labels.length-i-1),Math.max(prev+25,y-14));
   prev=tag;
   if(inside){
    figs.push({type:'line',attrs:{coordinates:[{x:rightRoom?Math.max(0,anchor-95):left+144,y},{x:Math.min(width,anchor+8),y}]},styles:{color,size:1,style:'dashed',dashedValue:[5,3]},ignoreEvent:true});
    figs.push({type:'line',attrs:{coordinates:[{x:rightRoom?left:left+133,y:tag},{x:rightRoom?anchor+8:left+144,y}]},styles:{color,size:1},ignoreEvent:true});
   }
   figs.push({type:'text',attrs:{x:left,y:tag,align:'left',baseline:'middle',text:(inside?'':y<0?'↑ ':'↓ ')+text},
    styles:{color,size:12,backgroundColor:'#101e2f',paddingLeft:5,paddingRight:5,paddingTop:3,paddingBottom:3},ignoreEvent:true});
  });
  return figs;
 }
});
function drawDecisionLevels(w){
 const row=deskCharts.get(w?.code);
 if(!row)return;
 const latest=row.data.bars.findLast(b=>!b.placeholder),s=w.swing,levels=[];
 const day=state.server_time.slice(0,10);
 if(deskMode==='single'&&row.data.adjust!=='hfq'&&!row.data.stale&&latest&&!w.data?.quote_error){
  if(Number.isFinite(w.owner_exit)&&w.owner_exit>0&&w.data?.quote?.date===day)
   levels.push({value:w.owner_exit,text:'计划卖 ≤ '+w.owner_exit.toFixed(3),color:'#ffbd73'});
  if(w.live?.buy>0)levels.push({value:w.live.buy_price,text:'买 '+w.live.buy+'份 ≤ '+w.live.buy_price.toFixed(3),color:'#ff898e'});
  if(w.live?.sell>0&&w.live.sell_price!==w.owner_exit)levels.push({value:w.live.sell_price,text:'卖 '+w.live.sell+'份 · '+w.live.sell_price.toFixed(3),color:'#55dfbd'});
  if(!w.live&&s&&s.date===day&&Number.isFinite(s.enter)&&Number.isFinite(s.exit)&&s.enter>s.exit&&s.exit>0){
   levels.push({value:s.enter,text:'演示入场 收盘≥'+s.enter.toFixed(3),color:'#ff898e'},
               {value:s.exit,text:'演示退出 收盘≤'+s.exit.toFixed(3),color:'#55dfbd'});
  }
 }
 const key=JSON.stringify([latest?.timestamp,levels]);
 if(row.levelKey===key)return;
 row.levelKey=key;
 row.c.removeOverlay({groupId:'decision-levels'});
 if(levels.length)row.c.createOverlay({id:'decision-levels',groupId:'decision-levels',name:'decisionLevels',lock:true,
  points:levels.map(({value})=>({timestamp:latest.timestamp,value})),extendData:levels});
}
function renderLiveTimeline(){
 if(!state||!selected)return;
 const panel=$('chart-timeline'),code=selected,host=$('live-events');
 const events=linkTimeline(code,timelineEntries(code));
 window.renderDecisionFocus?.();
 drawDecisionLevels(watch());
 $('timeline-instrument').textContent=watch()?.name?watch().name+' '+code:code;
 if(host.dataset.code!==code){host.replaceChildren();host.dataset.code=code;host.scrollTop=0}
 const existing=new Map([...host.children].map(el=>[el.dataset.key,el]));
 events.forEach((e,i)=>{const key=e.id,old=existing.get(key),row=old||document.createElement('article');const open=old?.querySelector('.citation')?.getAttribute('aria-expanded')==='true';const html=`<time datetime="${esc(e.time)}">${e.time.slice(0,10)!==state.server_time.slice(0,10)?'<small>'+esc(e.time.slice(5,10))+'</small>':''}${esc(e.time.slice(11,16))}</time><div><h3>${e.supportId?'<button class="timeline-support" data-support-event="'+e.supportId+'">'+esc(e.title)+'</button>':esc(e.title)}${e.type==='观察'?'':'<span class="event-type">'+esc(e.type)+'</span>'}</h3><p>${esc(e.body)}${e.source?'<button class="citation" aria-label="查看引用 '+(i+1)+'" aria-expanded="'+open+'">['+(i+1)+']</button>':''}</p>${e.source?'<p class="source-note" '+(open?'':'hidden')+'>'+esc(e.source)+(e.url?'<br><a href="'+esc(e.url)+'" target="_blank" rel="noopener noreferrer">原始来源 ↗</a>':'')+'</p>':''}</div>`;
 if(row.dataset.content!==JSON.stringify({...e,index:i})){row.innerHTML=html;row.dataset.content=JSON.stringify({...e,index:i})}row.dataset.key=key;
 row.classList.toggle('is-linked',Number.isInteger(e.bar));
 row.classList.toggle('is-picked',deskCharts.get(code)?.picked===key);
 row.title=Number.isInteger(e.bar)?'定位到主图':'';
 row.tabIndex=Number.isInteger(e.bar)?0:-1;
 if(!old){row.className='timeline-item is-new';row.addEventListener('animationend',()=>row.classList.remove('is-new'),{once:true})}const position=host.children[i];if(position!==row)host.insertBefore(row,position||null);existing.delete(key)});for(const row of existing.values())row.remove();
 let empty=panel.querySelector('.timeline-empty');
 if(!empty){empty=document.createElement('p');empty.className='timeline-empty sub';host.after(empty)}
 const history=instrumentEvents.get(code);
 empty.hidden=events.length>0&&!history?.error;
 empty.textContent=!history?.rows&&(history?.pending||!history)?'正在读取关联记录…':history.error?'关联记录暂时无法读取':showObservations?'暂无观察记录':'暂无买卖信号';
}
$('live-events').onclick=e=>{
 const card=e.target.closest('article');
 if(card&&!e.target.closest('.citation,.source-note'))locateTimeline(card.dataset.key);
 const support=e.target.closest('[data-support-event]');
 if(support){const event=chartEvents(selected).find(e=>String(e.id)===support.dataset.supportEvent);if(event)showSupportObservation(supportObservation(event));return}
 const b=e.target.closest('.citation');if(b){const note=b.closest('.timeline-item').querySelector('.source-note');note.hidden=!note.hidden;b.setAttribute('aria-expanded',String(!note.hidden))}};

focus=async function(code){if(!state.watches.some(w=>w.code===code))return;selected=code;renderList();renderDetail();await plot()};
function disposeCharts(){for(const c of deskCharts.values()){rememberView(c);c.observer?.disconnect();c.zoomObserver?.disconnect();klinecharts.dispose(c.el)}deskCharts.clear()}
function candleReadout(current,previous,reference,intraday){
 const base=intraday?reference:previous?.close;
 const delta=base>0&&Number.isFinite(current.close)?current.close/base-1:null;
 return {title:intraday?'较昨收：':'涨跌幅：',value:{text:delta===null?'—':pct(delta),color:delta>0?'#ff757e':delta<0?'#42d5ab':'#c4d5ed'}};
}
function chartStyle(isLine,code){return {grid:{horizontal:{color:'#233043'},vertical:{color:'#202c3d'}},candle:{priceMark:{last:{upColor:'#94c4fb',downColor:'#94c4fb',noChangeColor:'#94c4fb',text:{color:'#102238'}}},type:isLine?'area':'candle_solid',bar:{upColor:'#ff646d',downColor:'#39c69e',upBorderColor:'#ff646d',downBorderColor:'#39c69e',upWickColor:'#ff646d',downWickColor:'#39c69e'},area:{lineColor:'#daefff',lineSize:1.8,backgroundColor:[{offset:0,color:'#8cb9ff00'},{offset:1,color:'#8cb9ff0d'}]},tooltip:{showRule:'follow_cross',custom:({current,prev})=>current.placeholder?[]:[
 {title:'时间：',value:current.quote_time?.slice(0,16).replace('T',' ')||'{time}'},
 candleReadout(current,prev,deskAxisRefs.get(code),isLine),
 ...(isLine?[{title:'价格：',value:'{close}'}]:['open','high','low','close','volume'].map(title=>({title,value:'{'+title+'}'})))
 ],text:{color:'#c4d5ed'}}},indicator:{bars:[{upColor:'#ff646d',downColor:'#39c69e',noChangeColor:'#8796ae'}],tooltip:{text:{color:'#bcd0eb'}}},xAxis:{tickText:{color:'#a9bdd8',size:12},axisLine:{color:'#40516b'}},yAxis:{tickText:{color:'#a9bdd8',size:12},axisLine:{color:'#40516b'}},separator:{color:'#3b4a60'},crosshair:{horizontal:{line:{color:'#8fabc9'},text:{backgroundColor:'#304966'}},vertical:{line:{color:'#8fabc9'},text:{backgroundColor:'#304966'}}}}}
const movingAverageColors={ma5:'#f5c76b',ma10:'#60c2df',ma20:'#e398be',ma60:'#a49af1'};
const indicatorColors=['#cdb477','#88b8af','#b7a0ce','#9a9dc2'];
function indicatorLine(name,key){
 if(name==='BOLL'){
  if(key==='mid')return {color:'#8494ad',size:1,style:'dashed',dashedValue:[2,5]};
  return {color:'#667e98',size:1,style:'dashed',dashedValue:[6,5]};
 }
 const color=movingAverageColors[key]||indicatorColors[indicatorFields[name].indexOf(key)%indicatorColors.length];
 return {color,size:name==='MA'?1.45:1.15};
}
function withAuction(d,code){if(d.period!=='intraday')return d;
 const raw=d.bars.filter(b=>!b.auction&&!b.placeholder),day=raw[0]?.date.slice(0,10);if(!day)return d;
 const minute=new Map(raw.filter(b=>b.date.slice(11,16)<='15:00').map(b=>[b.date.slice(11,16),b]));
 const a=deskAuction.get(code);if(a?.date===day)for(const p of a.points){const tm=p.time;minute.set(tm,{timestamp:Date.parse(day+'T'+tm+':00+08:00'),date:day+'T'+tm,open:p.price,high:p.price,low:p.price,close:p.price,auction:true,sample_timestamp:p.timestamp})}
 const bars=[];for(let m=555;m<=900;m++){if(m>690&&m<780)continue;const tm=String(Math.floor(m/60)).padStart(2,'0')+':'+String(m%60).padStart(2,'0');bars.push(minute.get(tm)||{timestamp:Date.parse(day+'T'+tm+':00+08:00'),date:day+'T'+tm,placeholder:true})}
 return {...d,bars}}
function fitIntraday(row){row.c.setOffsetRightDistance(8);row.c.setBarSpace(Math.max(1,(row.el.clientWidth-85)/row.data.bars.length));row.c.scrollToRealTime()}
function applyAuction(code){const row=deskCharts.get(code);if(!row||row.data.period!=='intraday')return;const d=withAuction(row.data,code);if(JSON.stringify(d.bars)!==JSON.stringify(row.data.bars)){const range=row.c.getVisibleRange(),old=row.data.bars;row.data=d;deskData.set(code,d);row.c.applyNewData(d.bars,false);if(range.to<old.length-2)row.c.scrollToDataIndex(range.to+d.bars.length-old.length,0);else fitIntraday(row)}drawAuctionBoundary(row)}
function drawAuctionBoundary(row){row.c.removeOverlay({groupId:'auction'});const first=row.data.bars.find(b=>b.auction),regular=row.data.bars.find(b=>!b.auction&&!b.placeholder);if(!first||!regular)return;row.c.createOverlay({name:'auctionSession',groupId:'auction',lock:true,points:[{timestamp:first.timestamp,value:first.close},{timestamp:regular.timestamp,value:regular.close}]})}
async function renderAuction(code,card,ticket){const box=card.querySelector('.auction-strip');if(deskPeriod!=='intraday'||/^(sh|sz|bj)/.test(code)){box.hidden=true;return}try{const d=await api('/api/auction?code='+code);if(ticket!==deskGeneration||!card.isConnected)return;const q=state.watches.find(w=>w.code===code)?.data.quote;if(!q||d.date!==q.date||d.date!==state.server_time.slice(0,10)||Math.abs(d.previous-q.previous)>0.0006)throw Error('竞价日期或昨收与当前行情不一致');deskAuction.set(code,d);box.hidden=true;box.dataset.date=d.date;box.dataset.points=d.points.length;applyAuction(code)}catch(e){if(ticket===deskGeneration){const retained=deskAuction.has(code);applyAuction(code);box.hidden=false;box.innerHTML='<span class="warning" title="'+esc(e.message)+'">'+(retained?'竞价更新失败 · 保留已保存记录':'集合竞价暂不可用')+'</span>';delete box.dataset.date}}}
function registerDataIndicator(code,name){const id='live_'+code+'_'+name;if(deskRegistered.has(id))return id;klinecharts.registerIndicator({name:id,shortName:name,series:['MA','BOLL'].includes(name)?'price':name==='VOL'?'volume':'normal',precision:3,createTooltipDataSource:({indicator,crosshair})=>{if(Number.isFinite(crosshair?.x))return {};const latest=[...indicator.result].reverse().find(v=>v&&Object.keys(v).length)||{};return {values:indicatorFields[name].map(key=>({title:{text:key.toUpperCase()+': ',color:['volume','hist'].includes(key)?'#bcd0eb':indicatorLine(name,key).color},value:latest[key]??'—'}))}},shouldOhlc:false,shouldFormatBigNumber:name==='VOL'||name==='OBV',minValue:name==='VOL'?0:undefined,figures:indicatorFields[name].map(key=>({key,title:key.toUpperCase()+': ',type:(key==='volume'||key==='hist')?'bar':'line',baseValue:0,styles:(key==='volume'||key==='hist')?(data)=>{const b=data.current?.kLineData;const value=key==='volume'?(b?b.close-b.open:0):data.current?.indicatorData?.hist;return {color:value>=0?'#ff646d':'#39c69e'}}:()=>indicatorLine(name,key)})),calc:(bars)=>{const d=deskData.get(code);const map=new Map((d?.indicators||[]).map(v=>[v.timestamp,v.values[name]]));return bars.map(b=>map.get(b.timestamp)||{})}});deskRegistered.add(id);return id}
function referenceFor(d,q){if(d.previous&&d.period==='intraday')return d.previous;return q&&d.adjust!=='hfq'&&(!d.stale||d.bars.findLast(b=>!b.placeholder)?.date.slice(0,10)===q.date)?q.previous:null}
function setupChart(code,d,el,settingsKey){const w=state.watches.find(w=>w.code===code),q=w?.data.quote;deskData.set(code,d);const inds=deskMode==='single'?deskPrefs.single:deskPrefs.multi,subs=inds.filter(n=>!['MA','BOLL'].includes(n));el.style.height=(390+subs.length*175)+'px';const c=klinecharts.init(el,{locale:'zh-CN',timezone:'Asia/Shanghai',styles:chartStyle(d.period==='intraday',code)});c.setPriceVolumePrecision(q?.kind!=='etf'?2:3,0);const ref=referenceFor(d,q);deskAxisRefs.set(code,ref);const axisName='relative_'+code;
 if(!deskRegistered.has(axisName)){klinecharts.registerYAxis({name:axisName,createTicks:({defaultTicks})=>defaultTicks.map(t=>({...t,text:deskPrefs.axis==='percent'&&deskAxisRefs.get(code)?pct(Number(t.value)/deskAxisRefs.get(code)-1):t.text}))});deskRegistered.add(axisName)}
 c.setPaneOptions({id:'candle_pane',minHeight:340,axisOptions:{name:axisName}});
 if(d.period==='intraday'){const sessionAxis='session_'+code;if(!deskRegistered.has(sessionAxis)){klinecharts.registerXAxis({name:sessionAxis,createTicks:({bounding})=>{const row=deskCharts.get(code);if(!row)return [];const times=bounding.width<450?['09:15','11:30','15:00']:['09:15','10:30','11:30','14:00','15:00'];return times.map(tm=>{const i=row.data.bars.findIndex(b=>b.date.slice(11,16)===tm),p=row.c.convertToPixel({dataIndex:i},{paneId:'candle_pane'});return {text:tm,value:row.data.bars[i]?.timestamp,coord:p.x}}).filter(t=>t.coord>=0&&t.coord<=bounding.width).map(t=>({...t,coord:Math.max(18,Math.min(bounding.width-18,t.coord))}))}});deskRegistered.add(sessionAxis)}c.setPaneOptions({id:'x_axis_pane',axisOptions:{name:sessionAxis}})}

 for(const name of inds){const id=registerDataIndicator(code,name);c.createIndicator(id,true,['MA','BOLL'].includes(name)?{id:'candle_pane'}:{id:'pane_'+name,height:175,minHeight:150,dragEnabled:true})}
 c.applyNewData(d.bars,false,()=>{if(d.period!=='intraday')restoreView(row)});c.setOffsetRightDistance(d.period==='intraday'?8:50);c.setBarSpace(d.period==='intraday'?Math.max(1,(el.clientWidth-85)/Math.max(1,d.bars.length)):7);c.scrollToRealTime();
 const row={c,el,settingsKey,data:d,width:el.clientWidth};row.observer=new ResizeObserver(()=>{const width=el.clientWidth;if(!width||width===row.width||!el.isConnected)return;row.width=width;c.resize();if(row.data.period==='intraday')fitIntraday(row);drawAlertLines(code)});row.observer.observe(el);deskCharts.set(code,row);drawAuctionBoundary(row);
 const zoom=el.closest('.chart-stage').querySelector('.chart-zoom'),pane=c.getDom('candle_pane');function placeZoom(){if(!zoom||!pane.isConnected)return;const stage=el.closest('.chart-stage').getBoundingClientRect(),rect=pane.getBoundingClientRect();zoom.style.top=Math.max(8,rect.bottom-stage.top-zoom.offsetHeight-12)+'px'}row.zoomObserver=new ResizeObserver(placeZoom);row.zoomObserver.observe(pane);requestAnimationFrame(placeZoom);

 c.subscribeAction('onScroll',()=>rememberView(row));c.subscribeAction('onZoom',()=>rememberView(row));
 c.subscribeAction('onCrosshairChange',param=>{const i=param?.dataIndex;if(code===selected)highlightTimeline(row,i);if(!Number.isInteger(i)||!row.data.bars[i])return;const b=row.data.bars[i];if(b.placeholder)return;const base=row.data.period==='intraday'?deskAxisRefs.get(code):row.data.bars[i-1]?.close;const box=el.closest('.live-chart').querySelector('.cross-values');box.textContent=b.auction?`${b.date.slice(11,16)} 竞价参考价 ${num(b.close)} · ${pct(b.close/ref-1)}`:`${b.date.replace('T',' ')}　开 ${num(b.open)}　高 ${num(b.high)}　低 ${num(b.low)}　收 ${num(b.close)}　${base?'涨跌幅 '+pct(b.close/base-1):'涨跌幅 —'}　量 ${money(b.volume)} 手`;});
 c.subscribeAction('onCandleBarClick',e=>{if(!deskMeasuring)return;const i=e?.dataIndex;if(!Number.isInteger(i))return;const b=row.data.bars[i];if(!b)return;$('range-start').value=b.date.slice(0,10);$('range-end').value=b.date.slice(0,10)});
 return row}
plot=async function(){
 if(expandedSupport&&(expandedSupport.code!==selected||expandedSupport.chartPeriod!==deskPeriod||expandedSupport.chartAdjust!==deskPrefs.adjust||deskMode!=='single')){
  expandedSupport=null;
  $('collapse-support').hidden=true;
 }
 if(!state||!watch()){disposeCharts();$('live-charts').innerHTML='';$('live-charts').dataset.key='';return}$('live-charts').classList.toggle('intraday',deskPeriod==='intraday');const ticket=++deskGeneration;deskCompare=deskCompare.filter(c=>state.watches.some(w=>w.code===c));if(!deskCompare.length)deskCompare=state.watches.slice(0,3).map(w=>w.code);const codes=deskMode==='single'?[selected]:deskCompare;$('live-charts').className=[deskMode==='compare'?'comparison':'',deskPeriod==='intraday'?'intraday':'',deskMode==='compare'&&codes.length===2?'two-charts':''].join(' ');const inds=deskMode==='single'?deskPrefs.single:deskPrefs.multi;const key=JSON.stringify([codes,deskPeriod,deskPrefs.adjust,deskPrefs.axis,inds]);$('compare-picks').hidden=deskMode!=='compare';$('compare-picks').innerHTML=state.watches.map(w=>`<label><input type="checkbox" data-compare="${w.code}" ${codes.includes(w.code)?'checked':''}> ${esc(w.name)}</label>`).join('');renderQuick();
 if($('live-charts').dataset.key!==key){disposeCharts();$('live-charts').innerHTML=codes.map(code=>{const w=state.watches.find(w=>w.code===code);return `<article class="live-chart" data-code="${code}"><div class="chart-heading"><h3>${esc(w.name)}</h3><span class="${tone(w.data.quote?w.data.quote.price/w.data.quote.previous-1:0)}">${w.data.quote?pct(w.data.quote.price/w.data.quote.previous-1):'—'}</span></div><div class="bar-legend">正在读取行情…</div><div class="chart-meta"></div><div class="auction-strip" hidden></div><div class="cross-values" hidden></div><div class="chart-stage"><div class="live-canvas" id="live-${code}"></div><div class="zoom-buttons chart-zoom"><button ${code===codes[0]?'id="zoom-out"':''} data-chart-zoom="0.8" data-code="${code}" aria-label="缩小区间" title="缩小：查看更多行情">−</button><button ${code===codes[0]?'id="zoom-in"':''} data-chart-zoom="1.25" data-code="${code}" aria-label="放大区间" title="放大：查看行情细节">＋</button></div></div></article>`}).join('');$('live-charts').dataset.key=key}
 await Promise.all(codes.map(async code=>{const card=$('live-'+code)?.closest('.live-chart');if(!card)return;renderAuction(code,card,ticket);try{const data=withAuction(await api(`/api/chart?code=${code}&period=${deskPeriod}&adjust=${deskPrefs.adjust}`),code);if(ticket!==deskGeneration)return;const q=state.watches.find(w=>w.code===code)?.data.quote;const latest=data.bars.findLast(b=>!b.placeholder);
 const legend=card.querySelector('.bar-legend');
 const when=(latest.quote_time||latest.date).replace('T',' ').slice(0,16);
 legend.textContent=(data.stale?'缓存':'最新')+' '+priceFor(latest.close,code)+' · '+(latest.quote_time||data.period==='intraday'||/^\d+$/.test(data.period)?when:when.slice(0,10))+(data.adjust==='hfq'?' 后复权':'');
 const heading=card.querySelector('.chart-heading span');heading.textContent=q?pct(q.price/q.previous-1):'—';heading.className=tone(q?q.price/q.previous-1:0);card.querySelector('.chart-meta').classList.remove('warning');card.querySelector('.chart-meta').textContent=`${data.kind} · ${data.source} · ${({'qfq':'前复权','hfq':'后复权','none':'不复权'})[data.adjust]} · 至 ${data.bars.findLast(b=>!b.placeholder).date.replace('T',' ')}${data.adjust==='hfq'?' · 后复权显示价格轴':deskPrefs.axis==='percent'?' · 纵轴相对当前昨收':''} · 末根可能未完成`;
 if(data.stale){card.querySelector('.chart-meta').textContent='更新失败 · 显示已保存行情，截至 '+(data.data_as_of||data.bars.findLast(b=>!b.placeholder).date).replace('T',' ');card.querySelector('.chart-meta').classList.add('warning')}
 let row=deskCharts.get(code);if(!row)setupChart(code,data,$('live-'+code),key);else if(JSON.stringify(row.data.bars)!==JSON.stringify(data.bars)||JSON.stringify(row.data.indicators)!==JSON.stringify(data.indicators)||deskAxisRefs.get(code)!==referenceFor(data,q)){deskData.set(code,data);deskAxisRefs.set(code,referenceFor(data,q));const old=row.data.bars,newbars=data.bars;const historicalChanged=old.length>newbars.length||old[0]?.timestamp!==newbars[0]?.timestamp||old.slice(0,-1).some((b,i)=>['open','high','low','close','volume'].some(k=>b[k]!==newbars[i]?.[k]));if(historicalChanged){const range=row.c.getVisibleRange();row.c.applyNewData(newbars,false);if(range?.to<old.length-1)row.c.scrollToDataIndex(range.to,0)}else{for(const b of newbars.slice(Math.max(0,old.length-1)))row.c.updateData(b)}row.data=data;for(const n of inds)row.c.overrideIndicator({name:registerDataIndicator(code,n),calc:(bars)=>{let map=new Map(data.indicators.map(x=>[x.timestamp,x.values[n]]));return bars.map(b=>map.get(b.timestamp)||{})}})}drawAuctionBoundary(deskCharts.get(code));drawAlertLines(code);if(code===selected){renderLiveTimeline();renderReturns(data);compactChartInfo(data)}
 }catch(e){if(ticket!==deskGeneration)return;const retained=deskCharts.get(code)?.data;const label=card.querySelector('.bar-legend');label.textContent=retained?label.textContent.replace('最新','缓存'):'暂无行情';card.querySelector('.chart-meta').textContent=retained?'更新失败 · 保留上次行情，截至 '+(retained.data_as_of||retained.bars.findLast(b=>!b.placeholder)?.date):'数据获取失败：'+e.message;card.querySelector('.chart-meta').classList.add('warning');if(!deskCharts.has(code))$('live-'+code).innerHTML='<div class="chart-error">本机尚无该周期的已保存行情。<button data-cached-daily="'+code+'">查看已保存日线</button></div>';if(deskMode==='single'&&deskPeriod==='intraday'&&!deskCharts.has(code)&&!deskFallbacks.has(code)){deskFallbacks.add(code);try{const saved=await api('/api/chart?code='+code+'&period=day&adjust='+deskPrefs.adjust);if(saved.bars?.length&&ticket===deskGeneration){deskPeriod='day';$('desk-period').value='day';toast('该分时尚未保存，已显示可用日线');await plot()}}catch(ignore){}}}}));};
function renderReturns(d){$('period-returns').replaceChildren()}
$('single-view').onclick=()=>{deskMode='single';plot()};$('compare-view').onclick=()=>{deskMode=deskMode==='compare'?'single':'compare';plot()};$('desk-period').onchange=()=>{deskPeriod=$('desk-period').value;localStorage.setItem('etf-chart-period',deskPeriod);plot()};
$('compare-picks').onchange=e=>{const b=e.target.closest('[data-compare]');if(!b)return;if(b.checked){if(deskCompare.length>=3){b.checked=false;toast('最多同时对比3只，保证图表清晰');return}deskCompare.push(b.dataset.compare)}else{if(deskCompare.length===1){b.checked=true;return}deskCompare=deskCompare.filter(c=>c!==b.dataset.compare)}plot()};
$('quick-indicators').onclick=e=>{const n=e.target.dataset.indicator;if(!n)return;const list=deskMode==='single'?deskPrefs.single:deskPrefs.multi;if(list.includes(n))list.splice(list.indexOf(n),1);else if(list.length<(deskMode==='single'?10:3))list.push(n);else return toast('已达到当前模式的指标上限');savePrefs();plot()};
$('desk-settings-open').onclick=()=>{const list=deskMode==='single'?deskPrefs.single:deskPrefs.multi;$('indicator-limit').textContent=deskMode==='single'?'最多10项':'每只最多3项';$('indicator-options').innerHTML=deskIndicators.map(n=>`<label><input type="checkbox" value="${n}" ${list.includes(n)?'checked':''}> ${n}</label>`).join('');$('shortcut-options').innerHTML=deskIndicators.map(n=>`<label><input type="checkbox" value="${n}" ${deskPrefs.pinned.includes(n)?'checked':''}> ${n}</label>`).join('');$('desk-adjust').value=deskPrefs.adjust;$('desk-axis').value=deskPrefs.axis;$('desk-settings').showModal()};
$('save-desk-settings').onclick=()=>{const list=[...$('indicator-options').querySelectorAll(':checked')].map(x=>x.value);if(list.length>(deskMode==='single'?10:3))return toast('超过指标数量上限');deskPrefs[deskMode==='single'?'single':'multi']=list;deskPrefs.pinned=[...$('shortcut-options').querySelectorAll(':checked')].map(x=>x.value);deskPrefs.adjust=$('desk-adjust').value;deskPrefs.axis=$('desk-axis').value;savePrefs();$('desk-settings').close();plot()};
$('chart-latest').onclick=()=>{for(const row of deskCharts.values())row.c.scrollToRealTime(0)};$('chart-fullscreen').onclick=()=>{if(document.fullscreenElement)document.exitFullscreen();else $('live-charts').requestFullscreen().catch(e=>toast(e.message))};
function showStatistics(bars,label){bars=bars.filter(b=>!b.auction&&!b.placeholder);if(bars.length<2)throw Error('至少选择两根行情');let peak=bars[0].close,dd=0;for(const b of bars){peak=Math.max(peak,b.close);dd=Math.min(dd,b.close/peak-1)}$('range-result').textContent=`${label}：${bars[0].date} → ${bars.at(-1).date}\n涨跌 ${pct(bars.at(-1).close/bars[0].close-1)}；最大回撤 ${pct(dd)}；成交量 ${money(bars.reduce((a,b)=>a+b.volume,0))} 手。\n首根收盘至末根收盘；回撤按收盘序列。`}
$('range-open').onclick=()=>{const row=deskCharts.get(selected)||deskCharts.values().next().value;if(!row)return toast('先等待图表数据');const b=row.data.bars;$('range-start').value=b[Math.max(0,b.length-21)].date.slice(0,10);$('range-end').value=b.at(-1).date.slice(0,10);$('range-result').textContent='选择日期或直接统计缩放后的可见区间。';$('range-dialog').showModal()};
$('range-calculate').onclick=async()=>{try{let r=await api(`/api/interval?code=${(deskCharts.has(selected)?selected:deskCharts.keys().next().value)}&period=${deskPeriod}&adjust=${deskPrefs.adjust}&start=${$('range-start').value}&end=${$('range-end').value}`);$('range-result').textContent=`实际区间 ${r.start} → ${r.end}（${r.count}根）\n涨跌 ${r.change_pct.toFixed(2)}%；最大回撤 ${r.max_drawdown_pct.toFixed(2)}%；成交量 ${money(r.volume_lots)} 手。\n${r.basis} · ${r.source} · ${r.adjust}` }catch(e){$('range-result').textContent=e.message}};
$('range-visible').onclick=()=>{try{const row=deskCharts.get(selected)||deskCharts.values().next().value;const range=row.c.getVisibleRange();showStatistics(row.data.bars.slice(Math.max(0,range.from),Math.min(row.data.bars.length,range.to+1)),'图上区间')}catch(e){toast(e.message)}};
$('range-export').onclick=()=>{const row=deskCharts.get(selected)||deskCharts.values().next().value;if(!row)return;const cols=['date','open','high','low','close','volume'];const blob=new Blob(['\ufeff'+cols.join(',')+'\r\n'+row.data.bars.filter(b=>!b.auction&&!b.placeholder).map(b=>cols.map(k=>b[k]).join(',')).join('\r\n')],{type:'text/csv;charset=utf-8'});const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=`${row.data.code}_${deskPeriod}_${row.data.adjust}.csv`;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)};
function overviewDetails(code){const d=overviewCache.get(code)?.data;if(!d)return '';const a=d.activity;return `<div class="overview-detail">${[5,20].map(n=>{const r=d.returns[String(n)];return r?`<p>近${n}交易日 ${pct(r.change_pct/100)} · ${r.start.slice(0,10)} → ${r.end.slice(0,10)}（前复权）</p>`:''}).join('')}${a?.forecast?.available?`<p>${a.forecast.actual?'全天实际':'预计全天'} ${money(a.forecast.total)} · 较昨 ${signedMoney(a.forecast.change_amount)}<br>${esc(a.date+' '+a.time+' · '+a.forecast.basis)}${a.forecast.actual?'':`<br>参考 ${a.forecast.samples} 日；轮廓范围 ${money(a.forecast.low)}～${money(a.forecast.high)}`}</p>`:a?.forecast?`<p>全天预估：${esc(a.forecast.reason)}</p>`:''}${a?`<p>成交额较昨同时 ${pct(a.change_pct/100)}<br>${a.date} ${a.time}：${money(a.current_amount)} 元<br>${a.previous_date} ${a.time}：${money(a.previous_amount)} 元</p>`:''}</div>`}
$('book-open').onclick=()=>{const w=watch(),q=w?.data.quote;if(!q)return toast('尚无行情');$('book-title').textContent=w.name+' · 行情详情';const sides=[...(q.asks||[]).map((x,i)=>({...x,side:'卖'+(i+1)})).reverse(),...(q.bids||[]).map((x,i)=>({...x,side:'买'+(i+1)}))];$('book-body').innerHTML=`<p class="sub">${esc(q.timestamp)} · ${esc(q.source)}</p>${overviewDetails(w.code)}<div class="quote-detail">${[['今开',q.open],['昨收',q.previous],['最高',q.high],['最低',q.low]].map(([label,value])=>`<span>${label} <b>${priceFor(value,w.code)}</b></span>`).join('')}<span>成交额 ${money(q.amount)}</span><span>成交量 ${money(q.volume)} 手</span><span>换手 ${q.turnover_pct?.toFixed(2)??'—'}%</span><span>振幅 ${q.amplitude_pct?.toFixed(2)??'—'}%</span></div><table class="book-table"${q.kind==='index'?' hidden':''}><tr><th>档位</th><th>价格</th><th>较昨收</th><th>委托量（手）</th></tr>${sides.map(x=>`<tr><td>${x.side}</td><td>${priceFor(x.price,w.code)}</td><td class="${tone(x.price/q.previous-1)}">${x.price?pct(x.price/q.previous-1):'—'}</td><td>${money(x.volume_lots)}</td></tr>`).join('')}</table><p>代码 ${w.code} · ${q.kind==='index'?'市场指数':q.kind==='stock'?'沪深A股':'沪深场内ETF'}</p>${q.kind!=='etf'?'':`<p class="sub">跟踪指数、基金费率、IOPV与折溢价：当前行情源尚未提供已核实字段。</p><p><a href="https://fund.eastmoney.com/${w.code}.html" target="_blank" rel="noopener">查看基金公开资料 ↗</a></p>`}`;$('book-dialog').showModal()};
function showPriceRules(){const rules=(state.price_alerts||[]).filter(r=>r.code===selected);$('price-rules').innerHTML=rules.map(r=>`<p>${r.direction==='above'?'达到':'跌至'} ${r.value>0?'+':''}${r.value}% · 至${r.expires} <button data-delete-rule="${r.id}">删除</button></p>`).join('')||'<p class="sub">尚无涨跌幅提醒。</p>'}
$('price-rule-open').onclick=()=>{$('price-rule-name').textContent=watch().name;$('price-expires').value=state.server_time.slice(0,10);showPriceRules();$('price-rule-dialog').showModal()};
$('save-price-rule').onclick=()=>action(async()=>{if(!$('price-threshold').value.trim()||!$('price-threshold').checkValidity())throw Error('请填写有效的涨跌幅');await api('/api/price-alert',{code:selected,value:Number($('price-threshold').value),direction:$('price-direction').value,expires:$('price-expires').value});await refresh();drawAlertLines(selected);showPriceRules();toast('条件已保存；仅在交易时段按新行情判断')});
$('price-rules').onclick=e=>{const b=e.target.closest('[data-delete-rule]');if(b)action(async()=>{await api('/api/price-alert',{code:selected,id:b.dataset.deleteRule,delete:true});await refresh();showPriceRules()})};
for(const b of document.querySelectorAll('[data-close]'))b.onclick=()=>$(b.dataset.close).close();
klinecharts.registerOverlay({name:'auctionSession',totalStep:3,needDefaultPointFigure:false,needDefaultXAxisFigure:false,needDefaultYAxisFigure:false,createPointFigures:({coordinates,bounding})=>{if(coordinates.length<2)return [];const x=Math.max(0,coordinates[0].x-2),right=Math.min(bounding.width,coordinates[1].x);if(right<=x)return [];return [{type:'rect',attrs:{x,y:0,width:right-x,height:bounding.height},styles:{style:'fill',color:'#819bb512'}},{type:'line',attrs:{coordinates:[{x:right,y:0},{x:right,y:bounding.height}]},styles:{color:'#627489',style:'dashed',dashedValue:[3,4],size:1}},{type:'text',attrs:{x:x+2,y:bounding.height-8,text:'竞价',baseline:'bottom'},styles:{color:'#9aacc2',size:11,backgroundColor:'transparent',borderColor:'transparent'}}]}});
klinecharts.registerOverlay({name:'notificationLevel',totalStep:2,needDefaultPointFigure:false,needDefaultXAxisFigure:false,needDefaultYAxisFigure:false,createPointFigures:({coordinates,bounding,overlay})=>coordinates.length?[{type:'line',attrs:{coordinates:[{x:0,y:coordinates[0].y},{x:bounding.width,y:coordinates[0].y}]},styles:{color:'#edbd71',style:'dashed'}},{type:'text',attrs:{x:10,y:coordinates[0].y-4,text:overlay.extendData,baseline:'bottom'},styles:{color:'#edbd71',size:13}}]:[]});
function supportObservation(event){
 if(event.kind!=='接近支撑')return null;
 const id=(event.unique_key||'').match(/^episode:(\d+):预警$/)?.[1];
 const episode=state.episodes.find(ep=>String(ep.id)===id&&ep.code===event.code);
 const q=episode?.payload;
 if(!q||![q.price,q.value,q.width].every(Number.isFinite)||q.width<0)return null;
 const format=value=>priceFor(value,event.code);
 const day=event.created.slice(0,10),clock=event.created.slice(11,16),low=q.value-q.width,high=q.value+q.width;
 return {id:event.id,code:event.code,day,clock,stamp:event.created,center:q.value,low,high,price:q.price,level:format(q.value),trigger:format(q.price),
         range:format(low)+'–'+format(high),distance:format(Math.abs(q.price-q.value)),status:episode.status};
}
const supportDetail=document.createElement('dialog');
supportDetail.id='support-detail';
supportDetail.innerHTML='<form class="dialog-head" method="dialog"><h2>进入支撑观察区</h2><button>关闭</button></form><time id="support-time"></time><dl><dt>当时报价</dt><dd id="support-trigger"></dd><dt>观察区间</dt><dd id="support-range"></dd><dt>支撑中线</dt><dd id="support-level"></dd></dl><button id="expand-support" type="button">在图上看区间</button>';
document.body.append(supportDetail);
let expandedSupport=null;
const collapseSupport=document.createElement('button');
collapseSupport.id='collapse-support';
collapseSupport.textContent='收起观察区间';
collapseSupport.hidden=true;
$('alert-open').closest('details').before(collapseSupport);
collapseSupport.onclick=()=>{
 const eventId=expandedSupport?.id;
 expandedSupport=null;
 drawSupportObservation(selected);
 $('live-events').querySelector('[data-support-event="'+eventId+'"]')?.focus({preventScroll:true});
};
function showSupportObservation(support){
 if(!support||supportDetail.open)return;
 $('support-time').textContent=support.stamp.slice(0,19).replace('T',' ')+(support.status==='观察中'?'':' · '+support.status);
 $('support-level').textContent=support.level;
 $('support-range').textContent=support.range;
 $('support-trigger').textContent=support.trigger;
 const row=deskCharts.get(support.code),expand=$('expand-support');
 expand.hidden=!supportMarker(row,support)||expandedSupport?.id===support.id;
 expand.onclick=()=>{
  if(!supportMarker(deskCharts.get(support.code),support))return;
  expandedSupport={...support,chartPeriod:deskPeriod,chartAdjust:deskPrefs.adjust};
  supportDetail.close();
  drawSupportObservation(support.code);
  collapseSupport.focus();
 };
 supportDetail.showModal();
}
// Include the observed band in the price axis without drawing another indicator.
const supportBoundsIndicator='support_observation_bounds';
klinecharts.registerIndicator({
 name:supportBoundsIndicator,shortName:'',series:'price',visible:false,
 figures:[{key:'low',type:'line'},{key:'high',type:'line'}],
 calc:(bars,indicator)=>bars.map(()=>indicator.extendData)
});

klinecharts.registerOverlay({
 name:'supportObservation',totalStep:5,needDefaultPointFigure:false,needDefaultXAxisFigure:false,needDefaultYAxisFigure:false,
 createPointFigures:({coordinates,bounding,overlay})=>{
  if(coordinates.length<4)return [];
  const [level,lower,upper,trigger]=coordinates,color='#76cbb5';
  if(trigger.x>bounding.width)return [];
  const left=Math.max(0,trigger.x),right=bounding.width;
  const top=Math.max(0,upper.y),bottom=Math.min(bounding.height,lower.y);
  const shown=p=>p.y>=0&&p.y<=bounding.height;
  const text=(p,value,fill)=>({
   type:'text',
   attrs:{x:p.x+(right-p.x>=154?13:-13),y:p.y,align:right-p.x>=154?'left':'right',baseline:'middle',text:value},
   styles:{color:fill,size:12,backgroundColor:'#162640',paddingLeft:5,paddingRight:5,paddingTop:3,paddingBottom:3}
  });
  const line=(y,stroke)=>({type:'line',attrs:{coordinates:[{x:left,y},{x:right,y}]},
                           styles:{color:stroke,style:'dashed',size:1},ignoreEvent:true});
  const marks=[];
  if(bottom>top)marks.push({type:'rect',attrs:{x:left,y:top,width:right-left,height:bottom-top},
                           styles:{style:'fill',color:'#76cbb510'},ignoreEvent:true});
  if(shown(upper))marks.push(line(upper.y,'#76cbb577'));
  if(shown(lower))marks.push(line(lower.y,'#76cbb577'));
  if(shown(level)){
   marks.push(line(level.y,color));
   marks.push(text({...level,x:left},overlay.extendData.label,color));
  }
  if(trigger.x>=0&&shown(trigger)){
   const center={x:trigger.x,y:trigger.y};
   marks.push(
    {type:'circle',attrs:{...center,r:10},styles:{style:'fill',color:'#60f5b722'},ignoreEvent:true},
    {type:'circle',attrs:{...center,r:7},styles:{style:'fill',color:'#60f5b74d'},ignoreEvent:true},
    {type:'circle',attrs:{...center,r:4.5},styles:{style:'stroke_fill',color:'#a4ffda',borderColor:'#182332',borderSize:1}},
    text(trigger,overlay.extendData.triggerLabel,'#a4ffda')
   );
  }
  return marks;
 }
});
function supportMarker(row,support){
 if(!row||!support||support.code!==selected||deskMode!=='single')return null;
 const {bars,period,adjust}=row.data;
 if(period!==deskPeriod||adjust==='hfq')return null;
 const last=bars.findLast(b=>!b.placeholder&&!b.auction);
 if(last?.date.slice(0,10)!==support.day)return null;
 if(period==='day')return last;
 const time=Date.parse(support.stamp),interval=period==='intraday'?1:Number(period);
 if(!Number.isFinite(interval)||time>=last.timestamp+interval*60000)return null;
 return bars.findLast(b=>!b.auction&&b.timestamp<=time&&time<b.timestamp+interval*60000);
}
function drawSupportObservation(code){
 const row=deskCharts.get(code);
 const current=expandedSupport?.code===code?expandedSupport:null;
 const marker=supportMarker(row,current);
 if(code===selected)collapseSupport.hidden=!marker;
 if(!row)return;
 const key=marker?JSON.stringify([current,marker.timestamp]):null;
 if(row.supportObservationKey===key)return;
 row.supportObservationKey=key;
 row.c.removeOverlay({groupId:'support-observation'});
 const hasBounds=!!row.c.getIndicatorByPaneId('candle_pane',supportBoundsIndicator);
 if(!marker){
  if(hasBounds)row.c.removeIndicator('candle_pane',supportBoundsIndicator);
  return;
 }
 const bounds={low:current.low,high:current.high};
 if(!hasBounds||row.supportBounds?.low!==bounds.low||row.supportBounds?.high!==bounds.high){
  if(hasBounds)row.c.removeIndicator('candle_pane',supportBoundsIndicator);
  row.c.createIndicator({name:supportBoundsIndicator,extendData:bounds},true,{id:'candle_pane'});
  row.supportBounds=bounds;
 }
 const date=current.day===state.server_time.slice(0,10)?'':current.day.slice(5)+' ';
 row.c.createOverlay({id:'current-support',groupId:'support-observation',name:'supportObservation',lock:true,
  points:[current.center,current.low,current.high,current.price].map(value=>({timestamp:marker.timestamp,value})),
  extendData:{label:'支撑中线 '+current.level,triggerLabel:date+current.clock+' 报价 '+current.trigger},
  onClick:()=>{showSupportObservation(current);return true}});
}
function drawAlertLines(code){drawSupportObservation(code);const row=deskCharts.get(code),q=state.watches.find(w=>w.code===code)?.data.quote;if(!row)return;row.c.removeOverlay({groupId:'notifications'});if(!q||row.data.adjust==='hfq'||q.date!==state.server_time.slice(0,10)||row.data.stale)return;for(const r of (state.price_alerts||[]).filter(r=>r.code===code&&r.expires>=q.date)){row.c.createOverlay({name:'notificationLevel',groupId:'notifications',lock:true,points:[{value:q.previous*(1+r.value/100)}],extendData:`${r.direction==='above'?'涨跌幅≥':'涨跌幅≤'}${r.value>0?'+':''}${r.value}%：${r.last_day===q.date?'今日已提醒':state.enabled?'触发提醒':'提醒已暂停'}`})}}

function compactHeader(w){const q=w.data.quote,full=$('freshness').textContent;$('freshness').title=full;$('freshness').hidden=!$('freshness').classList.contains('warning');if(!$('freshness').classList.contains('warning')){$('freshness').textContent=q?(full.startsWith('午间')?'休市':full.startsWith('收盘')?'收盘':full.startsWith('上一交易日')?'上一交易日':'')+' '+q.timestamp.slice(11,16):'暂无行情'}$('groups').parentElement.hidden=!state.groups.length;$('data-details').textContent=q?.timestamp?.slice(0,16).replace('T',' ')||'';}
function compactChartInfo(d){const row=deskCharts.get(d.code);if(row){row.el.closest('.live-chart').querySelector('.chart-meta').title=row.el.closest('.live-chart').querySelector('.chart-meta').textContent}$('data-details').textContent=[d.source,({qfq:'前复权',hfq:'后复权',none:'不复权'})[d.adjust]].filter(Boolean).join(' · ')}
document.addEventListener('click',e=>{if(e.target.closest('.menu-body button,.menu-body a')){e.target.closest('details.menu')?.removeAttribute('open')}for(const menu of document.querySelectorAll('details.menu[open]'))if(!menu.contains(e.target))menu.removeAttribute('open')});
document.addEventListener('keydown',e=>{if(e.key==='Escape')document.querySelectorAll('details.menu[open]').forEach(m=>m.removeAttribute('open'))});

// Wheel belongs to page scrolling; intercept before the chart library cancels its default action.
$('live-charts').addEventListener('wheel',e=>e.stopPropagation(),{capture:true,passive:true});
$('live-charts').addEventListener('click',e=>{const b=e.target.closest('[data-chart-zoom]');if(!b)return;const row=deskCharts.get(b.dataset.code);if(!row)return;const range=row.c.getVisibleRange();row.c.zoomAtDataIndex(Number(b.dataset.chartZoom),Math.max(0,Math.min(row.data.bars.length-1,range.to-1)),0)});
const sidebar=$('watch-sidebar'),sidebarToggle=$('watchlist-toggle');
const closeSidebar=document.createElement('button');closeSidebar.id='watchlist-close';closeSidebar.textContent='收起';sidebar.querySelector('.list-head').append(closeSidebar);
function setSidebar(open){document.body.classList.toggle('watchlist-open',open);sidebarToggle.setAttribute('aria-expanded',String(open));$('watchlist-shade').hidden=!open;if(open)closeSidebar.focus();else if(matchMedia('(max-width:940px)').matches)sidebarToggle.focus()}
sidebarToggle.onclick=()=>setSidebar(!document.body.classList.contains('watchlist-open'));closeSidebar.onclick=()=>setSidebar(false);$('watchlist-shade').onclick=()=>setSidebar(false);
$('watchlist').addEventListener('click',e=>{if(e.target.closest('.watch')&&matchMedia('(max-width:940px)').matches)setSidebar(false)});
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&document.body.classList.contains('watchlist-open'))setSidebar(false)});
matchMedia('(max-width:940px)').addEventListener('change',()=>setSidebar(false));

$('live-charts').addEventListener('click',e=>{const b=e.target.closest('[data-cached-daily]');if(b){deskPeriod='day';$('desk-period').value='day';localStorage.setItem('etf-chart-period','day');plot()}});
