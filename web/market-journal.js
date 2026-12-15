'use strict';

{
 const button=document.createElement('button');
 button.type='button';
 button.textContent='看盘日志';
 button.id='journal-open';workspaceTabs.append(button);

 const dialog=document.createElement('dialog');
 dialog.id='market-journal';
 dialog.innerHTML='<form method="dialog" class="dialog-head"><h2>看盘日志</h2><button>关闭</button></form><label>日期 <input type="date"></label><div class="journal-content" aria-live="polite"></div>';
 document.body.append(dialog);
 const date=dialog.querySelector('input'), content=dialog.querySelector('.journal-content');
 let generation=0;
 const statusLabels={pending:'等待研判',running:'研判中',failed:'研判失败',expired:'已错过',cancelled:'已暂停',complete:'已记录'};
 const assessment=job=>job.analysis?observationSummary(job.analysis):statusLabels[job.status]||'待核对';

 async function renderJournal(){
  const request=++generation;
  content.textContent='读取记录中…';
  try{
   const query=date.value?'?date='+encodeURIComponent(date.value):'';
   const data=await api('/api/market-journal'+query);
   if(request!==generation)return;
   if(!date.value)date.max=date.value=data.date;
   const checkpoints=data.assessments.filter(job=>job.kind==='observation');
   const events=data.assessments.filter(job=>job.kind==='event');
   content.innerHTML=data.nodes.map(({time,label,record})=>{
    const job=checkpoints.find(item=>item.key.endsWith(':'+time));
    const highlights=(record?.highlights||[]).map(line=>'<p class="journal-assessment">'+esc(line)+'</p>').join('');
    const focus=record?.focus?.length?'<ul>'+record.focus.slice(0,3).map(item=>'<li>'+esc(item.name+' · '+conciseCondition(item.missing||''))+'</li>').join('')+'</ul>':'';
    const review=record?.review?.length?'<details><summary>核对 '+record.review.length+' 条观察</summary><ul>'+record.review.map(item=>
     '<li>'+(state?.watches.some(w=>w.code===item.code)?
      '<button type="button" data-journal-code="'+esc(item.code)+'">'+esc(item.code)+'</button>':esc(item.code))+' '+esc(item.status)+
     (item.outcome? ' · '+esc(item.outcome.created.slice(11,16)):'')+(item.was_in_brief?' · 盘前已记录':'')+'</li>').join('')+'</ul></details>':'';
    if(!record&&!job)return '';
    if(!job&&!focus&&!review&&!highlights)return '';
    const report=time==='09:15'||time==='15:10';
    if(report&&!highlights&&!job)return '';
    return '<article><h3>'+time+' '+label+'</h3>'+(report?highlights:focus)+review+
     (job?'<p class="journal-assessment">'+esc(assessment(job))+'</p>':'')+'</article>';
   }).join('')+(events.length?'<details><summary>事件研判 '+events.length+' 条</summary>'+events.map(job=>
     '<p>'+esc([job.created.slice(11,16),job.code,assessment(job)].filter(Boolean).join(' · '))+'</p>').join('')+'</details>':'');
   if(data.tail){
    const card=document.createElement('article');
    card.innerHTML='<h3>尾盘建议</h3>'+data.tail.text.split('\n').map(x=>'<p>'+esc(x)+'</p>').join('')+
     (data.tail.review.length?'<h4>提醒价 → 收盘价</h4>'+data.tail.review.map(q=>'<p>'+esc(q.name+'（'+q.code+'） ')+q.price.toFixed(3)+' → '+q.close.toFixed(3)+'（'+pct(q.close/q.price-1)+'）</p>').join(''):'');
    const update=data.tail.clarification;
    if(update)card.innerHTML+='<details><summary>补充说明</summary>'+update.text.split('\n').map(x=>'<p>'+esc(x)+'</p>').join('')+'</details>';
    const scored=(update?.quotes||data.tail.quotes).filter(r=>r.method==='vol20-rank252-v1');
    if(scored.length)card.innerHTML+='<details><summary>风险分怎么算</summary><p>近20个交易日的日涨跌幅标准差，与自身前252个交易日各自的20日波动比较。每10个百分点一档，10分最高。仅反映相对波动，不预测涨跌。</p>'+scored.map(r=>'<p>'+esc(r.name+'（'+r.code+'）')+' 日波动 '+(100*r.volatility).toFixed(2)+'%，高于自身 '+(100*r.rank).toFixed(1)+'% 的历史窗口。</p>').join('')+'</details>';
    content.prepend(card);
   }
   for(const record of [...(data.alerts||[])].reverse()){
    const card=document.createElement('article');
    card.innerHTML=record.text.split('\n').map(x=>'<p>'+esc(x)+'</p>').join('');
    content.prepend(card);
   }
   if(!content.textContent.trim())content.textContent='当天暂无记录';
  }catch(err){if(request===generation)content.textContent='读取失败：'+err.message}
 }

 button.onclick=()=>{
  date.value='';
  dialog.showModal();
  renderJournal();
 };
 date.onchange=renderJournal;
 content.onclick=event=>{
  const target=event.target.closest('[data-journal-code]');
  if(!target)return;
  dialog.close();
  switchWorkspace('quote');
  focus(target.dataset.journalCode);
 };
}
