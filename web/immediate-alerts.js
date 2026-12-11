'use strict';
// Reuse persisted backend events. Viewing a page never creates a market signal.
const alertTray=document.createElement('aside');alertTray.id='immediate-alert';alertTray.hidden=true;alertTray.setAttribute('role','status');alertTray.setAttribute('aria-live','polite');
alertTray.innerHTML='<strong id="immediate-title"></strong><p id="immediate-body"></p><p id="immediate-status"></p><div><button id="immediate-view">查看主图</button><button id="immediate-dismiss">知道了</button></div>';document.body.append(alertTray);
const alertDialog=document.createElement('dialog');alertDialog.id='immediate-detail';alertDialog.innerHTML='<div class="dialog-head"><h2>提醒详情</h2><button id="immediate-detail-close">关闭</button></div><p id="immediate-detail-body"></p><p id="immediate-detail-status"></p>';document.body.append(alertDialog);$('immediate-detail-close').onclick=()=>alertDialog.close();
let immediateInitialized=false,immediateSeen=new Set(),immediateQueue=[];
try{immediateSeen=new Set(JSON.parse(localStorage.getItem('guance-seen-events')||'[]'))}catch(e){}
function alertEvents(){return (state?.events||[]).filter(e=>e.kind!=='测试')}
function alertDescription(e){return '发生时间：'+e.created.slice(0,19).replace('T',' ')+' · 微信：'+e.delivery+'。'+(e.detail||'')+' 当前为事件记录，尚无自动智能体研判。'}
function showImmediateDetail(e){$('immediate-detail-body').textContent=e.body;$('immediate-detail-status').textContent=alertDescription(e);alertDialog.showModal()}
function showImmediate(){const e=immediateQueue[0];alertTray.hidden=!e;if(!e)return;$('immediate-title').textContent=e.kind+(immediateQueue.length>1?' · 另有'+(immediateQueue.length-1)+'条':'');$('immediate-body').textContent=e.body;$('immediate-status').textContent=alertDescription(e);$('immediate-view').hidden=!e.code}
function rememberImmediate(){localStorage.setItem('guance-seen-events',JSON.stringify([...immediateSeen].slice(-1000)))}
function consumeImmediate(){
 const events=alertEvents(),now=Date.parse(state.server_time);
 if(!immediateInitialized){events.forEach(e=>immediateSeen.add(e.id));immediateInitialized=true;rememberImmediate();return}
 for(const e of [...events].reverse()){
  if(immediateSeen.has(e.id))continue;immediateSeen.add(e.id);
  const age=now-Date.parse(e.created);
  if(age>=-60000&&age<=180000&&e.created.slice(0,10)===state.server_time.slice(0,10))immediateQueue.push(e);
 }
 immediateQueue=immediateQueue.map(e=>events.find(current=>current.id===e.id)||e);rememberImmediate();showImmediate();
}
$('immediate-dismiss').onclick=()=>{immediateQueue.shift();showImmediate()};
$('immediate-view').onclick=async()=>{const e=immediateQueue[0];if(!e?.code)return;const w=state.watches.find(w=>w.code===e.code);if(!w){toast('标的已不在当前清单');return}selected=e.code;document.querySelector('[data-workspace="quote"]').click();renderList();renderDetail();await plot();showImmediateDetail(e)};
klinecharts.registerOverlay({name:'immediateEvent',totalStep:2,needDefaultPointFigure:false,needDefaultXAxisFigure:false,needDefaultYAxisFigure:false,createPointFigures:({coordinates,overlay,bounding})=>{if(!coordinates.length)return [];const p=coordinates[0];return [{type:'text',attrs:{x:Math.max(8,Math.min(bounding.width-130,p.x)),y:p.y-18,text:'● '+overlay.extendData.title,baseline:'bottom'},styles:{color:'#ffd18c',size:12,backgroundColor:'#172331',paddingLeft:3,paddingRight:3}}]}});
function drawImmediateEvents(){if(!state)return;for(const [code,row] of deskCharts){row.c.removeOverlay({groupId:'immediate-events'});const bars=row.data.bars.filter(b=>!b.placeholder&&!b.auction);if(!bars.length)continue;
 const entries=alertEvents().filter(e=>e.code===code&&e.kind!=='数据异常').slice(0,12);
 for(const e of entries){const time=Date.parse(e.created),day=e.created.slice(0,10);let bar;
  if(row.data.period==='intraday'||/^\d+$/.test(row.data.period)){if(time<bars[0].timestamp||time>bars.at(-1).timestamp)continue;bar=[...bars].reverse().find(b=>b.timestamp<=time)}
  else bar=bars.find(b=>b.date.slice(0,10)===day);
  if(!bar)continue;row.c.createOverlay({id:'immediate-event-'+e.id,groupId:'immediate-events',name:'immediateEvent',lock:true,points:[{timestamp:bar.timestamp,value:bar.close}],extendData:{title:e.kind},onClick:()=>{showImmediateDetail(e);return true}})
 }
}}
const immediateRefresh=refresh;refresh=async function(){await immediateRefresh();consumeImmediate();drawImmediateEvents()};
const immediatePlot=plot;plot=async function(){await immediatePlot();drawImmediateEvents()};
const immediateRender=renderDetail;renderDetail=function(){immediateRender();drawImmediateEvents()};
