'use strict';

{
 const button=document.createElement('button');
 button.type='button';
 button.textContent='看盘日志';
 workspaceTabs.append(button);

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
    const context=(record?.context_lines||[]).map(line=>'<p class="journal-assessment">'+esc(line)+'</p>').join('');
    const sources=(record?.context_links||[]).filter(x=>/^https:\/\/finance\.eastmoney\.com\/a\/\d+\.html$/.test(x.link)).map(x=>'<p><a target="_blank" rel="noopener noreferrer" href="'+esc(x.link)+'">'+esc(x.title)+'</a> · '+esc(x.at.slice(5,16).replace('T',' '))+'</p>').join('');
    const evidence=context?'<details><summary>来源'+(record.reconstructed?' · 盘后补录':'')+'</summary><p>腾讯行情 · 乐咕乐股涨跌家数 · <a target="_blank" rel="noopener noreferrer" href="https://data.eastmoney.com/bkzj/">东方财富板块资金</a></p>'+sources+'</details>':'';
    const summary=record?.summary?.map(line=>'<p class="journal-assessment">'+esc(line)+'</p>').join('');
    const counts=record&&time==='15:10'?'<p>自选 '+record.up+' 涨 · '+record.down+' 跌 · '+record.flat+' 平</p>':'';
    const captured=record&&record.created.slice(11,16)!==time?' <small>· '+esc(record.created.slice(11,16))+' 记录</small>':'';
    const focus=record?.focus?.length?'<ul>'+record.focus.slice(0,3).map(item=>'<li>'+esc(item.name+' · '+conciseCondition(item.missing||''))+'</li>').join('')+'</ul>':'';
    const review=record?.review?.length?'<details><summary>核对 '+record.review.length+' 条观察</summary><ul>'+record.review.map(item=>
     '<li>'+(state?.watches.some(w=>w.code===item.code)?
      '<button type="button" data-journal-code="'+esc(item.code)+'">'+esc(item.code)+'</button>':esc(item.code))+' '+esc(item.status)+
     (item.outcome? ' · '+esc(item.outcome.created.slice(11,16)):'')+(item.was_in_brief?' · 盘前已记录':'')+'</li>').join('')+'</ul></details>':'';
    if(!record&&!job&&!(time==='09:15'&&data.news))return '';
    const news=time==='09:15'&&data.news?'<details><summary>隔夜财经 · '+data.news.items.length+' 条'+(data.news.failed.length?' · 部分来源不可用':'')+'</summary>'+data.news.items.map(n=>'<p><a target="_blank" rel="noopener noreferrer" href="'+esc(n.link)+'">'+esc(n.title)+'</a> · '+esc(n.source+' '+n.at.slice(5,16).replace('T',' '))+'</p>').join('')+'</details>':'';
    return '<article><h3>'+time+' '+label+captured+'</h3>'+(record?.deep_analysis?'<p class="journal-assessment">'+esc(record.deep_analysis)+'</p><details><summary>市场数据</summary>'+context+'</details>':context)+evidence+(context?(summary||focus?'<details><summary>自选信号</summary>'+(summary||focus)+'</details>':''):(summary||((focus||!record?'':'<p>'+esc(record.headline.split('；')[0])+'</p>')+counts+focus)))+review+news+
     (job?'<p class="journal-assessment">'+esc(assessment(job))+'</p>':'')+'</article>';
   }).join('')+(events.length?'<details><summary>事件研判 '+events.length+' 条</summary>'+events.map(job=>
     '<p>'+esc([job.created.slice(11,16),job.code,assessment(job)].filter(Boolean).join(' · '))+'</p>').join('')+'</details>':'');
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
