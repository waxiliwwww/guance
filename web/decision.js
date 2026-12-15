'use strict';
function conciseCondition(value){
 const detail=value.replace('还需日线收盘','收盘').replace('前一交易日高点','前高').split('；')[0];
 const levels=detail.match(/^收盘 ≥ ([0-9.]+)，且 > 前高 ([0-9.]+)$/);
 return levels&&Number(levels[2])>=Number(levels[1])?'收盘须高于前高 '+levels[2]:detail;
}
const decisionPage=(()=>{
 const modal=document.createElement('dialog'),open=document.createElement('button');
 modal.id='decision-center';
 modal.innerHTML='<form method="dialog" class="dialog-head"><h2>决策中心</h2><button>关闭</button></form><nav aria-label="决策栏目"></nav><section aria-live="polite"></section>';
 document.body.append(modal);
 open.id='decision-open';open.textContent='决策中心';
 const tools=document.createElement('details');
 tools.className='menu review-tools';
 tools.innerHTML='<summary>复盘与记录</summary><div class="menu-body"></div>';
 tools.lastElementChild.append(workspaceTabs.querySelector('[data-workspace="tracking"]'),$('journal-open'),open);
 workspaceTabs.append(tools);
 tools.addEventListener('click',e=>{if(e.target.closest('button'))tools.open=false});
 document.addEventListener('click',e=>{if(!tools.contains(e.target))tools.open=false});
 tools.addEventListener('keydown',e=>{if(e.key==='Escape'){tools.open=false;tools.firstElementChild.focus()}});
 const review=document.createElement('button');review.textContent='查看研判';review.onclick=()=>open.click();
 $('note-create').after(review);
 const tabs=modal.querySelector('nav'),slot=modal.querySelector('section');
 open.onclick=()=>{modal.showModal();tabs.firstElementChild.click()};
 return (name,draw)=>{
  const tab=document.createElement('button');tab.textContent=name;tabs.append(tab);
  tab.onclick=async()=>{
   for(const b of tabs.children)b.setAttribute('aria-pressed',String(b===tab));
   const host=document.createElement('div');host.textContent='读取中…';slot.replaceChildren(host);slot.scrollTop=0;
   try{await draw(host)}catch(e){host.textContent='读取失败 · '+e.message}
  };
 };
})();
{
 const profiles={
  '512040':'跟踪中证国信价值指数，按市盈率、市净率和股息率等挑股票。看价值股能否持续领先大盘。',
  '159278':'跟踪国证机器人产业指数，买的是机器人产业链公司。重点看板块强势能否延续。',
  '159516':'覆盖芯片制造所需的材料和设备。看晶圆厂扩产能否带来新订单。',
  '515880':'覆盖通信设备和网络建设相关公司。重点看运营商和数据中心的设备采购。',
  '513120':'投资香港上市的创新药公司。新药试验结果和授权交易会影响股价。',
  '518850':'主要跟随国内黄金现货价格。看国际金价和人民币汇率的共同影响。'
 };
 function briefLines(w){
  const r=state.tracking?.rows?.find(x=>x.code===w.code),e=r?.evidence;
  const lines=[];
  if(profiles[w.code])lines.push(['投什么',profiles[w.code]]);
  if(!r)return lines;
  const when=r.since.slice(5,16).replace('T',' ');
  if(Number.isFinite(e?.relative5)&&Number.isFinite(e.relative20)){
   const pct=n=>(n*100).toFixed(2);
   lines.push([when+(r.source==='partial'?' 部分样本初筛':' 初筛'),
    '站上20日线，近5日、20日分别跑赢沪深300ETF（510300）'+pct(e.relative5)+'、'+pct(e.relative20)+' 个百分点。']);
  }else lines.push([when,r.source==='agent'?'研判预计相对大盘走'+(r.side==='weak'?'弱':'强'):'筛选入列']);
  if(Number.isFinite(e?.invalidate_below))lines.push(['看哪里','跌破筛选时低点 '+e.invalidate_below.toFixed(3)+'，重新评估强势判断。']);
  lines.push(['模拟进出','入选后首个交易日开盘计入，第5个交易日收盘退出，比较同期表现。']);
  return lines;
 }
 const box=document.createElement('div');box.id='decision-focus';$('live-events').before(box);
 window.renderDecisionFocus=()=>{
  if(!state)return;
  const w=watch(),brief=state?.brief,item=brief?.focus?.find(f=>f.code===w?.code);
  const issue=brief?.issues?.find(f=>f.code===w?.code),wait=brief?.deferred?.find(f=>f.code===w?.code);
  const lines=w?briefLines(w):[];
  box.hidden=!w||(!issue&&!item&&!wait&&!lines.length);
  if(box.hidden){box.replaceChildren();return}
  const stale=issue||w.data?.quote_error;
  const title=stale?'行情待更新':item?.status||'等待条件';
  const detail=stale?'上次报价 '+localTime(w.data?.quote?.timestamp):conciseCondition(item?.missing||wait?.reason||'');
  if(stale||item||wait)lines.unshift([title,detail]);
  if(state.tracking?.rows?.some(x=>x.code===w.code))lines.unshift(['追踪点评','只做模拟，暂不开仓']);
  const html=lines.map(([label,text])=>'<p><strong>'+esc(label)+'</strong>'+esc(text)+'</p>').join('');
  if(box.innerHTML!==html)box.innerHTML=html;
 };
 if(typeof state!=='undefined'&&state)window.renderDecisionFocus();
}
