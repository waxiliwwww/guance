'use strict';
const poolStatus={passed:'算术通过',failed:'未通过',unknown:'缺数据或证据',not_evaluated:'未评估'};
function poolMetric(value,percent=false){return value==null?'未提供':percent?pct(value):Number(value).toFixed(2).replace(/\.00$/,'')}
function poolStage(stage,data,name){
 if(stage.status==='not_evaluated')return `<h4>${name} 段 · 未评估</h4><p>尚无评估数据，不能判断资格。</p>`;
 const sample=data.sample;
 return `<h4>${name} 段 · ${poolStatus[stage.status]}</h4><p>${esc(sample.start)} — ${esc(sample.end)} · ${sample.codes.length} 只标的</p>${['base','stress'].map(s=>{const m=data.scenarios?.[s]||{};return `<p>${s==='base'?'基础成本':'压力成本'}：净收益 ${poolMetric(m.net_return,true)} · 最大回撤 ${poolMetric(m.max_drawdown,true)} · 胜率 ${poolMetric(m.win_rate,true)} · 盈亏比 ${poolMetric(m.payoff)} · 最长连亏 ${poolMetric(m.max_consecutive_losses)} · 自然交易 ${poolMetric(m.trades_count)}</p>`}).join('')}<div class="table-scroll"><table><thead><tr><th>资格条件</th><th>实际值</th><th>结果与证据</th></tr></thead><tbody>${stage.gates.map(g=>`<tr><td>${esc(g.name)}</td><td>${g.actual_infinite?'正无穷':poolMetric(g.actual)}${g.op==='>half'?'/'+poolMetric(g.denominator_value):''}</td><td>${poolStatus[g.status]}${g.evidence?`<details><summary>证据</summary>${esc(g.evidence.source)}<br><code>${esc(g.evidence.sha256)}</code></details>`:''}</td></tr>`).join('')}</tbody></table></div>`;
}
async function refreshPool(){
 const result=await api('/api/research/pool');
 $('pool-summary').textContent=`机器验证策略池 · ${result.records.length} 条只读记录`;
 $('pool-records').innerHTML=result.records.length?result.records.map(x=>`<details class="pool-record" data-pool-id="${esc(x.id)}"><summary>${esc(x.record.title)} · ${x.historical_qualification==='passed'?'门槛算术通过':'资格受阻'}</summary><p>${esc(x.blocked_reason)}</p><p>规则 ${esc(x.record.rule.id)} / ${esc(x.record.rule.version)}<br>规则哈希 <code>${esc(x.record.rule.sha256)}</code><br>资格口径 ${esc(x.policy.version)}<br>信号：尚未运行判断</p>${['A','B'].map(s=>poolStage(x.stages[s],x.record.stages[s],s)).join('')}<button data-pool-export="${esc(x.id)}">导出完整记录</button></details>`).join(''):'<p>尚无导入记录。空池不表示市场没有机会。</p>';
 return result;
}
$('pool-import').onchange=async e=>{
 const file=e.target.files[0];if(!file)return;
 try{
  if(file.size>1000000)throw Error('文件过大，请导入单条机器验证记录。');
  const parsed=JSON.parse(await file.text()),record=parsed.schema?parsed:parsed.record;
  if(new Blob([JSON.stringify({record})]).size>16384)throw Error('单条原始记录须在16KB以内。');
  await api('/api/research/pool/import',{record});await refreshPool();
  $('pool-feedback').textContent='记录已保存为只读，未启用监控。';
 }catch(error){$('pool-feedback').textContent=error.message}finally{e.target.value=''}
};
$('pool-refresh').onclick=()=>refreshPool().catch(e=>{$('pool-feedback').textContent=e.message});
$('pool-records').onclick=async e=>{
 const b=e.target.closest('[data-pool-export]');if(!b)return;
 try{const saved=await api('/api/research/pool?id='+b.dataset.poolExport),blob=new Blob([JSON.stringify(saved,null,2)],{type:'application/json'}),url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=`策略池-${saved.id.slice(0,8)}.json`;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)}catch(error){$('pool-feedback').textContent=error.message}
};
refreshPool().catch(e=>{$('pool-feedback').textContent='策略池读取失败：'+e.message});
