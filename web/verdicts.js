'use strict';

decisionPage('判断复盘',async host=>{
 const data=await api('/api/verdicts');
 const summary=data.summary, format=value=>value==null?'待验证':(value*100).toFixed(2)+'%';
 const jobKey=r=>r.frozen.job_id||r.frozen.unique_key?.match(/^assistant:([^:]+):/)?.[1];
 const jobs=new Set(data.records.map(r=>r.frozen.job_id).filter(Boolean));
 const records=data.records.filter(r=>{
  const key=jobKey(r);
  if(!key||r.frozen.job_id)return true;
  if(jobs.has(key))return false;
  jobs.add(key);return true;
 });
 const results=['1','3','5'].filter(n=>data.followups[n].samples);
 host.innerHTML=(data.capture_error?'<p>记录更新失败 · '+esc(data.capture_error.at.slice(0,16))+'</p>':'')+
  '<p>支撑观察 '+summary.observations+' 条 · 已结束 '+summary.resolved+' 条'+(summary.resolved?' · 条件确认率 '+format(summary.condition_confirmation_rate):'')+'</p>'+
  (records.length?'<div class="verdict-list">'+records.map(row=>{
   const payload=row.frozen.payload;
   const support=row.kind==='接近支撑'&&payload;
   const lines=row.body.split('\n');
   const desc=support?'当时报价 '+payload.price+' · 支撑 '+payload.value+' · '+(row.condition_status||row.evaluation):
    row.kind==='观察条件'?lines[0].split(' · ')[0]+' · '+(lines.find(l=>l.startsWith('为什么看：'))?.slice(5).split(/[，。]/)[0]||''):observationSummary(row.body);
   const returns=['1','3','5'].filter(n=>row.returns[n]).map(n=>n+'日 '+format(row.returns[n].change)).join(' · ');
   return '<article><time>'+esc(row.created.slice(5,16).replace('T',' '))+'</time> <strong>'+esc([row.code,row.kind].filter(Boolean).join(' · '))+'</strong><p>'+esc(desc)+'</p>'+(returns?'<p>'+returns+'</p>':'')+'</article>';
  }).join('')+'</div>':'<p>暂无记录</p>')+
  (data.improvements.length||data.weekly.completed_followups?
  '<details><summary>周复盘与改进</summary><p>'+esc(data.weekly.since)+' 起新增 '+data.weekly.observations+' 条，完成全部追踪 '+data.weekly.completed_followups+' 条。</p>'+
  (data.improvements.length?'<ul>'+data.improvements.map(x=>'<li>'+esc(x.action)+' · '+x.evidence_count+' 条记录 · '+esc(x.status)+'</li>').join('')+'</ul>':'')+'</details>':
  '')+
  (results.length?'<details><summary>触发后表现 · 未扣费</summary>'+results.map(n=>{
   const row=data.followups[n];
   return '<p>'+n+'个交易日 · '+row.samples+' 条 · 平均变化 '+format(row.mean_change)+' · 上涨占比 '+format(row.positive_fraction)+'</p>';
  }).join('')+'</details>':'');
});
