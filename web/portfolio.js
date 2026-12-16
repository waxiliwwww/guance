'use strict';

{
 const money=value=>value==null?'—':Number(value).toLocaleString('zh-CN',{maximumFractionDigits:2});
 const ratio=value=>value==null?'—':value!==0&&Math.abs(value)<0.00005?(value<0?'亏损 < 0.01%':'盈利 < 0.01%'):(value*100).toFixed(2)+'%';
 const status=value=>({awaiting_future_data:'前向收集中',passed:'历史门槛通过',blocked:'待验证',reserved:'已登记'})[value]||value||'待核对';

 const names={momentum_acceleration:'动量加速',regression_trend:'回归趋势',kama_swing_risk10:'自适应均线波段',kama_swing_risk10_cool5:'自适应均线波段（冷却版）'};
 const metrics=rows=>'<div class="table-scroll" style="overflow:auto"><table style="white-space:nowrap"><thead><tr><th>方案</th><th>扣费收益</th><th>最大回撤</th><th>胜率</th><th>盈亏比</th><th>笔数</th></tr></thead><tbody>'+rows.map(([name,m])=>
  '<tr><td>'+esc(name)+'</td><td>'+ratio(m.total_return??m.net_return)+'</td><td>'+ratio(m.drawdown??m.max_drawdown)+'</td><td>'+ratio(m.win_rate)+'</td><td>'+money(m.payoff)+'</td><td>'+(m.count??m.trades_count??'—')+'</td></tr>').join('')+'</tbody></table></div>';
 decisionPage('策略中心',async host=>{
  const data=await api('/api/portfolio'), s=data.strategies;
  const forward=new Map();
  for(const p of s.forward){
   const title=status(p.status||p.state)+' · 已采集至 '+(p.observed_through||s.data_day||'—')+' · 验证至 '+(p.required_through||'—');
   if(!forward.has(title))forward.set(title,[]);
   forward.get(title).push(p);
  }
  host.innerHTML='<h3>正式前向验证</h3>'+([...forward].map(([title,plans])=>
   '<article><strong>'+esc(title)+'</strong><p>'+plans.length+' 项计划</p>'+plans.flatMap(p=>Object.entries(p.candidate_by_asset||{})).map(([code,name])=>'<div>'+esc(code+' · '+(names[name]||name))+'</div>').join('')+'</article>').join('')||'<p>暂无登记</p>')+
   (s.pool.length?'<h3>策略池</h3>':'')+s.pool.map(p=>{
    const rows=Object.entries(p.record.stages||{}).flatMap(([key,v])=>Object.entries(v?.scenarios||{}).map(([cost,m])=>[({development:'开发',validation:'验证',holdout:'留出'})[key]||key,m].map((x,i)=>i?x:x+(cost==='base'?' · 基础成本':' · 压力成本'))));
    return '<article><strong>'+esc(p.record.title||p.record.name||p.record.strategy_id)+'</strong> · '+esc(status(p.historical_qualification))+
     (p.blocked_reason?'<p>'+esc(p.blocked_reason)+'</p>':'')+(rows.length?'<details><summary>验证结果</summary>'+metrics(rows)+'</details>':'')+'</article>';
   }).join('')+
   '<h3>已保存回测 · '+s.research.length+'</h3>'+s.research.map(r=>
    '<details data-research-id="'+esc(r.id)+'"><summary>'+esc(r.code+' · '+r.created.slice(0,19).replace('T',' '))+'</summary><div></div></details>').join('');
  for(const row of host.querySelectorAll('[data-research-id]'))row.ontoggle=async()=>{
   const slot=row.querySelector('div');
   if(!row.open||row.dataset.busy)return;
   row.dataset.busy='1';slot.textContent='读取中…';
   try{
    const result=await api('/api/research/run?id='+encodeURIComponent(row.dataset.researchId));
    const items=result.variants.filter(v=>v.validation),sample=items[0]?.validation;
    slot.innerHTML=sample?'<p>验证期 '+esc(sample.start)+' 至 '+esc(sample.end)+'</p>'+metrics(items.map(v=>[v.title,v.validation])):'暂无验证结果';
   }catch(error){delete row.dataset.busy;slot.textContent=error.message}
  };
 });

 decisionPage('持仓模拟',async host=>{
  let data;
  async function render(){
   data=await api('/api/portfolio');
   const account=data.owner,paper=data.paper;
   const accountTable=a=>'<p>现金 '+money(a.cash)+' 元 · 估值 '+money(a.equity)+' 元 · 仓位 '+ratio(a.invested_ratio)+' · 最大单项 '+ratio(a.largest_weight)+'</p>'+
    '<div style="overflow:auto"><table><thead><tr><th>代码</th><th>份额</th><th>成本</th><th>市值</th><th>占比</th></tr></thead><tbody>'+a.positions.map(r=>
     '<tr><td>'+esc(r.code)+'</td><td>'+r.quantity+'</td><td>'+money(r.cost)+'</td><td>'+money(r.market_value)+'</td><td>'+ratio(r.weight)+'</td></tr>').join('')+'</tbody></table></div>'+
    (a.positions.length?'<details><summary>估值时间</summary>'+a.positions.map(r=>'<p>'+esc(r.code+' · '+(r.quote_time||'报价缺失'))+'</p>').join('')+'</details>':'');
   host.innerHTML='<h3>当前持仓</h3>'+(account?accountTable(account):'<p>请录入当前现金和持仓。</p>')+
    '<details><summary>更新持仓</summary><form data-owner><label>现金合计（元）<input name="cash" type="number" min="0" step="0.01" required value="'+(account?.cash??'')+'"></label>'+
    '<label>每行填代码、份额、单位成本。可选第4至6列依次为退出价、可卖份额、买入日期（年-月-日）。用逗号分隔，空列保留逗号。<textarea name="positions" rows="4" placeholder="518850,6400,7.802">'+esc((account?.positions||[]).map(r=>[r.code,r.quantity,r.cost,r.exit_at,r.available,r.entry_day].join(',')).join('\n'))+'</textarea></label><label>上一交易日（策略核对）<input type="date" name="previous" value="'+esc(account?.previous_session||'')+'"></label><label>通信ETF国泰（515880）最近退出日（冷静期核对）<input type="date" name="last" value="'+esc(account?.last_exit?.['515880']||'')+'"></label><button>保存当前持仓</button></form></details>'+
    '<h3>纸面模拟</h3>'+(paper?accountTable(paper)+
    '<form data-trade><p>登记情景成交价，佣金万0.85。这里只累计手工模拟的成交。</p><label>ETF代码<input name="code" pattern="[0-9]{6}" required></label><label>方向<select name="side"><option value="buy">买入</option><option value="sell">卖出</option></select></label><label>份额<input type="number" name="quantity" min="100" step="100" required></label><label>情景成交价<input type="number" name="price" min="0.001" step="0.001" required></label><label>策略和理由<input name="reason" maxlength="500" required></label><button>登记模拟成交</button></form>'+
    '<details><summary>成交记录 · '+paper.executions.length+'</summary>'+paper.executions.slice().reverse().map(e=>'<p>'+esc(e.created.slice(5,16)+' '+e.code+' '+(e.side==='buy'?'买':'卖')+' '+e.quantity+'份 @'+e.price+' · '+e.reason)+
      ' · 费用 '+money(e.fee)+(e.realized!=null?' · 已实现 '+money(e.realized):'')+'</p>').join('')+'</details>':
    '<form data-open><label>模拟本金（元）<input name="cash" type="number" min="1" step="0.01" required></label><button>建立模拟账户</button></form>');
  }
  host.onsubmit=async event=>{
   event.preventDefault();
   const form=event.target, fields=Object.fromEntries(new FormData(form)),button=form.querySelector('button');
   const payload=form.matches('[data-owner]')?
    {action:'save_owner',previous_session:fields.previous,last_exit:fields.last?{'515880':fields.last}:null,cash:Number(fields.cash),positions:fields.positions.trim()?fields.positions.trim().split(/\n/).map(line=>{
      const [code,quantity,cost,exit,available,entry_day,...rest]=line.trim().split(/[,，]/.test(line)?/\s*[,，]\s*/:/\s+/);
      return {code,quantity:Number(quantity),cost:Number(cost),exit_at:rest.length?0:exit?Number(exit):null,available:available?Number(available):null,entry_day}
    }):[]}:
    form.matches('[data-open]')?{action:'open_paper',cash:Number(fields.cash)}:
    {action:'paper_trade',...fields,quantity:Number(fields.quantity),price:Number(fields.price),
     request_id:form.dataset.requestId||(form.dataset.requestId=crypto.randomUUID())};
   button.disabled=true;
   try{await api('/api/portfolio',payload);await render()}catch(error){toast(error.message);button.disabled=false}
  };
  await render();
 });
}
