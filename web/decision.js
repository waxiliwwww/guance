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
 const descriptions={
  '512040':'从沪深市场选100只盈利能力较强、估值较低的股票。',
  '159278':'覆盖机器人整机、零部件和自动化产业链。',
  '159516':'覆盖芯片制造所需的材料和设备。',
  '515880':'主要是通信设备制造商，受算力和网络建设投入影响。',
  '513120':'覆盖香港上市的创新药公司，受药物试验和授权交易影响。',
  '518850':'跟随人民币计价的黄金现货，不持有一篮子金矿股。'
 };
 const kama=['自适应均线波段','自适应均线上行，收盘同时高于它和60日均线。','收盘跌破自适应均线，或持有达到20个交易日。'];
 const rules={
  kama_swing_risk10:kama,
  kama_swing_risk10_cool5:[kama[0]+' · 冷却版',kama[1]+'退出后等待5个交易日。',kama[2]],
  momentum_acceleration:['20日动量加速','近20日涨幅为正且高于5日前的20日涨幅，收盘高于40日指数均线。','近10日涨幅转负、收盘跌破20日指数均线或持满20个交易日，任一满足即退出。'],
  regression_trend:['回归趋势','20日趋势显著向上（斜率 t 值 > 2），收盘高于60日均线。','20日趋势向下、收盘跌破20日指数均线或持满30个交易日，任一满足即退出。']
 };
 const box=document.createElement('section'),cache=new Map();
 box.id='decision-focus';box.hidden=true;$('live-charts').after(box);
 function loadFund(code){
  const last=cache.get(code);
  if(last&&last.until>Date.now())return last;
  const entry={...last,until:Infinity};
  cache.set(code,entry);
  api('/api/fund-info?code='+code).then(data=>{
   entry.data=data;entry.until=Date.now()+(data.info?.index?3600000:1800000);
  }).catch(()=>{entry.until=Date.now()+300000}).finally(()=>{
   if(watch()?.code===code)window.renderDecisionFocus();
  });
  return entry;
 }
 const line=(name,text)=>'<p><strong>'+esc(name)+'</strong>'+esc(text)+'</p>';
 function profile(w,info){
  const code=w.code,stocks=info.stocks||[];
  let html='<h3>'+esc(w.name)+' · '+esc(code)+'</h3>';
  if(info.index)html+=line('跟踪',info.index);
  if(Object.hasOwn(descriptions,code))html+='<p>'+descriptions[code]+'</p>';
  if(info.size)html+=line('规模',info.size+' · '+info.size_date);
  html+='<a target="_blank" rel="noopener noreferrer" href="https://fund.eastmoney.com/'+code+'.html">基金档案 ↗</a>';
  if(code==='512040'&&(!info.index||info.index==='中证国信价值指数'))html+='　<a href="https://oss-ch.csindex.com.cn/static/html/csindex/public/uploads/file/autofile/cons/931052cons.xls">全部指数成分股 ↓ XLS</a>';
  if(!stocks.length)return '<div>'+html+'</div>';
  const total=stocks.reduce((n,x)=>n+x[2],0).toFixed(2);
  return '<div>'+html+'</div><div><h3>前'+stocks.length+'大持股 · '+total+'% <small>'+esc(info.date)+'</small></h3><div class="fund-stocks">'+
   stocks.map(([c,n,v])=>'<span>'+esc(n)+' <small>'+esc(c)+'</small><b>'+v.toFixed(2)+'%</b></span>').join('')+'</div></div>';
 }
 const plan=document.createElement('section');
 plan.id='swing-plan';plan.hidden=true;$('chart-timeline').prepend(plan);
 function renderPlan(w){
  const s=w?.swing;
  let html='';
  const live=w?.live;
  if(live)html+='<h3>实盘建议</h3>'+(live.rating?'<strong>'+esc(w.name)+'（'+esc(w.code)+'） '+esc(live.rating)+'</strong>':'')+line('买',live.buy_text)+line('卖',live.sell_text)+line('依据',live.reason);
  const tracked=state.tracking?.rows?.find(r=>r.code===w.code);
  if(tracked?.study){
   const x=tracked.study;
   html+=line('策略核验',x.status+(x.reason!==x.status?' · '+x.reason:''));
   if(x.stage)html+=line(x.stage,'扣费后 '+(100*x.net_return).toFixed(1)+'% · 持有 '+(100*x.hold).toFixed(1)+'% · 回撤 '+(100*Math.abs(x.max_drawdown)).toFixed(1)+'%');
  }
  if(tracked?.reason)html+=line('入选',tracked.reason)+line('五日跟踪',(tracked.sessions?.[4]?.slice(5)||'第5日')+' 收盘核对是否跑赢沪深300ETF（510300）');
  if(!live&&w?.owner_exit>0&&w.data?.quote?.date===state.server_time.slice(0,10))
   html+='<h3>我的退出计划</h3>'+line('盘中卖出','价格 ≤ '+w.owner_exit.toFixed(3));
  if(s&&!live){
   const next=esc(s.next_day?.slice(5)||'下个交易日'),enter=s.price>=s.enter,exit=s.price<=s.exit;
   html+='<h3>均线波段 · 仅演示，不跟单 <small>'+esc(s.date.slice(5))+' '+(s.final?'收盘':esc(s.stamp.slice(11,16)))+'</small></h3>'+
    line('假设空仓', '收盘 ≥ '+s.enter.toFixed(3)+' 达到入场条件')+
    line('假设持仓', '收盘 ≤ '+s.exit.toFixed(3)+' 达到退出条件')+
    '<b>'+(s.final?(enter?'假设空仓，按 '+next+' 开盘价试算买入':exit?'假设持仓，按 '+next+' 开盘价试算卖出':'未触发均线买卖条件'):
      (enter?'已达入场条件':exit?'已达退出条件':'尚未触线')+'，等收盘确认')+'</b>';
   if(s.cooldown)html+=line('限制','退出后5个交易日内不重入');
   html+=line('另行退出','触及保护条件或持满20个交易日');
  }
  plan.hidden=!html;
  if(plan.dataset.content!==html){plan.innerHTML=html;plan.dataset.content=html}
 }
 function strategy(w,data){
  const r=state.tracking?.rows?.find(x=>x.code===w.code),e=r?.evidence;
  const item=state.brief?.focus?.find(f=>f.code===w.code);
  let html='';
  for(const key of data?.candidates||[]){
   if(!Object.hasOwn(rules,key))continue;
   const [title,buy,sell]=rules[key];
   if(key.startsWith('kama_swing')){
    html+='<h3>'+title+' · 前向模拟</h3>'+line('入场',buy)+line('退出',sell+'保护线先触发也退出。')+
     line('保护线','买入价减2倍、持仓最高收盘减3倍的14日平均真实波幅，取较高者。收盘跌破，下一交易日开盘退出。');
    continue;
   }
   html+='<h3>'+title+' · 前向模拟</h3>'+line('买入条件',buy)+line('卖出条件',sell);
  }
  if(r){
   const ds=r.sessions||[],stamp=r.since.slice(5,16).replace('T',' ');
   html+='<h3>五日追踪 <small>'+esc(stamp)+' 入选</small></h3>';
   if(!data?.candidates?.length)html+=line('操作','不据此买入或卖出。该筛选只统计表现，没有买卖规则。');
   if(Number.isFinite(e?.relative5)&&Number.isFinite(e.relative20))
    html+=line('入选','高于20日线，近5日、20日分别跑赢沪深300ETF（510300）'+(e.relative5*100).toFixed(2)+'、'+(e.relative20*100).toFixed(2)+' 个百分点。');
   html+=line('统计区间',ds.length===5?ds[0].slice(5)+' 开盘至 '+ds[4].slice(5)+' 收盘':'入选后首个交易日开盘至第5个交易日收盘');
  }
  if(item&&!item.observed_on&&!w.data?.quote_error&&item.missing)html+=line('形态提醒',conciseCondition(item.missing));
  return html?'<div>'+html+'</div>':'';
 }
 window.renderDecisionFocus=()=>{
  if(!state)return;
  const w=watch(),fund=/^(1[56]|5[0-9])[0-9]{4}$/.test(w?.code);
  renderPlan(w);
  const data=fund?loadFund(w.code).data:null;
  const html=w?((fund?profile(w,data?.info||{}):'')+strategy(w,data)):'';
  box.hidden=!html;
  if(box.dataset.content!==html){box.innerHTML=html;box.dataset.content=html}
 };
 if(typeof state!=='undefined'&&state)window.renderDecisionFocus();
}
