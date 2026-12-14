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
 open.textContent='决策中心';workspaceTabs.append(open);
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
 const box=document.createElement('div');box.id='decision-focus';$('live-events').before(box);
 window.renderDecisionFocus=()=>{
  if(!state)return;
  const w=watch(),brief=state?.brief,item=brief?.focus?.find(f=>f.code===w?.code);
  const issue=brief?.issues?.find(f=>f.code===w?.code),wait=brief?.deferred?.find(f=>f.code===w?.code);
  box.hidden=!w||(!issue&&!item&&!wait);
  if(box.hidden){box.textContent='';return}
  const stale=issue||w.data?.quote_error;
  const title=stale?'行情待更新':item?.status||'等待条件';
  const detail=stale?'上次报价 '+localTime(w.data?.quote?.timestamp):conciseCondition(item?.missing||wait?.reason||'');
  box.innerHTML='<strong>'+esc(title)+'</strong> '+esc(detail);
 };
 if(typeof state!=='undefined'&&state)window.renderDecisionFocus();
}
