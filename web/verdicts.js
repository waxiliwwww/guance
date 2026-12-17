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
  discoveryPanel(data.discovery,format)+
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
  (data.weekly.highlights?.length?'<section><h3>本周判断变化</h3>'+data.weekly.highlights.map(x=>'<p>'+esc(x)+'</p>').join('')+'</section>':'')+
  (results.length?'<details><summary>触发后表现 · 未扣费</summary>'+results.map(n=>{
   const row=data.followups[n];
   return '<p>'+n+'个交易日 · '+row.samples+' 条 · 平均变化 '+format(row.mean_change)+' · 上涨占比 '+format(row.positive_fraction)+'</p>';
  }).join('')+'</details>':'');
});
function discoveryPanel(d,pct){
 if(!d)return '';
 const s=d.scan, a=d.audit, labels={screen:'初筛',partial:'初筛（部分覆盖）',agent:'助手判断'};
 const rows=Object.entries(d.stats).filter(([,x])=>x.count||x.pending);
 const names={kama_swing_risk10:'自适应均线控波动',kama_swing_risk10_cool5:'自适应均线控波动＋冷静期',regression_trend:'回归趋势',momentum_acceleration:'动量加速'};
 const studies=d.studies||[];
 const research=studies.length?'<section><h3>策略核验 · '+studies.length+' 只</h3>'+
  (d.limit?'<p>本批已达 '+esc(String(d.limit))+' 只，暂停新增研究。</p>':'')+
  '<small>压力成本后收益，与同期持有比较。初筛仅列收益最高的一组。</small>'+
  studies.map(x=>'<article><strong>'+esc(x.name+'（'+x.code+'）')+'</strong>　'+esc(x.status)+
   (x.reason!==x.status?' · '+esc(x.reason):'')+
   (x.through?'<p>前向核对至 '+esc(x.through)+'</p>':'')+
   (x.stage?'<p>'+esc(x.stage+' · '+names[x.strategy]+' · '+x.start+' 至 '+x.end)+'</p>':'')+
   (x.trades_count!=null?'<p>策略 '+pct(x.net_return)+(x.hold!=null?'　持有 '+pct(x.hold):'')+'　最大回撤 '+pct(x.max_drawdown)+'　'+x.trades_count+' 笔</p>':'')+'</article>').join('')+'</section>':'';
 return research+(s.date?'<section><h3>ETF 观察 · '+esc(s.date)+' '+esc(s.finished.slice(11,16))+'</h3><p>'+
   (s.error?esc(s.error):'有效报价 '+s.valid+' 只 · '+(s.partial?'部分覆盖 · ':'')+'近 5 日 / 20 日跑赢沪深300ETF')+'</p>'+
   s.picks.map(x=>'<p><strong>'+esc(x.name+' '+x.code)+'</strong>　'+pct(x.relative5)+' / '+pct(x.relative20)+' · 当时低点 '+esc(String(x.invalidate_below))+'</p>').join('')+'</section>':'')+
  (rows.length?'<details><summary>5 日相对表现 · '+rows.map(([k,x])=>labels[k]+' '+(x.count?x.count+' 条，命中 '+pct(x.hit):'待核对 '+x.pending+' 条')).join(' · ')+'</summary><p>下一交易日开盘到第 5 日收盘，比较 510300。看弱取反，未扣费。</p>'+
  rows.map(([k,x])=>'<p>'+labels[k]+' · 平均方向差 '+pct(x.edge)+' · 待核对 '+x.pending+'</p>').join('')+
  d.calls.map(x=>'<p>'+esc(x.created.slice(5,16)+' '+labels[x.source]+' '+x.code)+(x.side==='strong'?' 看强 ':' 看弱 ')+pct(x.outcome?.directional_edge)+'</p>').join('')+'</details>':'')+
  (a.rows?.length?'<details><summary>策略与固定股债组合对照 · 历史压力测试</summary><p>累计净收益 / 最大回撤 · 对照为标的 20% 与债券 80%</p>'+
   a.rows.map(x=>'<article><strong>'+esc(x.code+' '+(names[x.rule]||x.rule))+'</strong> '+esc(x.start+' 至 '+x.end)+'<p>'+pct(x.net_return)+' / '+pct(x.max_drawdown)+'　对照 '+pct(x.benchmark)+' / '+pct(x.benchmark_dd)+'</p><p>'+x.trades_count+' 笔 · 胜率 '+pct(x.win_rate)+' · 盈亏比 '+(x.payoff?.toFixed(2)??'—')+' · 最长连亏 '+x.max_consecutive_losses+'</p>'+x.flags.map(v=>'<p>'+esc(v)+'</p>').join('')+'</article>').join('')+'</details>':'');
}
