'use strict';

decisionPage('判断复盘',async host=>{
 const data=await api('/api/verdicts');
 const summary=data.summary, format=value=>value==null?'待验证':(value*100).toFixed(2)+'%';
 host.innerHTML=(data.capture_error?'<p>记录更新失败 · '+esc(data.capture_error.at.slice(0,16))+'</p>':'')+'<div class="decision-metrics"><span>观察 '+summary.observations+' 条</span><span>已结束 '+summary.resolved+' 条</span><span>条件确认 '+summary.counts['确认']+' 条</span><span>本周新增 '+data.weekly.observations+' 条</span></div>'+
  '<p>条件确认率 '+format(summary.condition_confirmation_rate)+'</p>'+
  (data.records.length?'<div class="verdict-list">'+data.records.map(row=>{
   const first=row.body.split('\n').find(line=>line.trim())||row.kind;
   const results=['1','3','5'].map(n=>'<span>'+n+'日 '+format(row.returns[n]?.change)+'</span>').join(' · ');
   return '<article><div><time>'+esc(row.created.slice(0,16).replace('T',' '))+'</time> <strong>'+esc(row.code||'市场')+' · '+esc(row.kind)+'</strong></div><p>'+esc(observationSummary(first))+'</p>'+
    (row.kind==='接近支撑'?'<p>'+results+'</p><p>'+esc(row.condition_status||row.evaluation)+'</p>':'')+
    '<details><summary>查看原判断</summary><p style="white-space:pre-wrap">'+esc(row.body)+'</p>'+
    (row.frozen.payload?'<p>当时报价 '+esc(row.frozen.payload.price??'缺失')+' · 规则版本 '+esc(row.frozen.payload.rule_version||'历史记录')+'</p>':'')+
    '<p>'+esc(row.evaluation)+' · 留存 '+esc(row.captured.slice(0,16).replace('T',' '))+'</p></details></article>';
  }).join('')+'</div>':'<p>尚无判断记录，下一次行情采集时开始留存。</p>')+
  '<details><summary>周复盘与改进</summary><p>'+esc(data.weekly.since)+' 起新增 '+data.weekly.observations+' 条，完成全部追踪 '+data.weekly.completed_followups+' 条。</p>'+
  (data.improvements.length?'<ul>'+data.improvements.map(x=>'<li>'+esc(x.action)+' · '+x.evidence_count+' 条记录 · '+esc(x.status)+'</li>').join('')+'</ul>':'<p>本周还没有形成需要调整规则的证据。</p>')+'</details>'+
  '<details><summary>追踪统计与口径</summary>'+['1','3','5'].map(n=>{
   const row=data.followups[n];
   return '<p>'+n+'日 · '+row.samples+' 条 · 平均变化 '+format(row.mean_change)+' · 上涨占比 '+format(row.positive_fraction)+'</p>';
  }).join('')+'<p>'+esc(data.methodology)+'</p>'+(data.truncated?'<p>当前展示最近300条，原始记录持续保留。</p>':'')+'</details>';
});
