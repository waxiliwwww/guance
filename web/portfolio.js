'use strict';

{
 const money=value=>value==null?'—':Number(value).toLocaleString('zh-CN',{maximumFractionDigits:2});
 const ratio=value=>value==null?'—':(value*100).toFixed(1)+'%';
 const status=value=>({awaiting_future_data:'前向收集中',passed:'历史门槛通过',blocked:'待验证',reserved:'已登记'})[value]||value||'待核对';

 decisionPage('策略中心',async host=>{
  const data=await api('/api/portfolio'), s=data.strategies;
  host.innerHTML='<h3>正式前向验证</h3>'+s.forward.map(p=>
   '<article><strong>'+esc(status(p.status||p.state))+'</strong><p>已采集至 '+esc(p.observed_through||s.data_day||'—')+' · 验证至 '+esc(p.required_through||'—')+'</p>'+
   (p.candidate_by_asset?'<ul>'+Object.entries(p.candidate_by_asset).map(([code,name])=>'<li>'+esc(code+' · '+name)+'</li>').join('')+'</ul>':'')+
   '<details><summary>登记编号</summary><p>'+esc(p.plan_id)+'</p></details></article>').join('')+
   (!s.forward.length?'<p>暂无正式前向登记。</p>':'')+
   '<h3>机器验证策略池 · '+s.pool.length+'</h3>'+s.pool.map(p=>
    '<article><strong>'+esc(p.record.name||p.record.strategy_id||p.id.slice(0,12))+'</strong><p>'+esc(status(p.historical_qualification))+'</p>'+
    '<details><summary>验证结果</summary><p>'+esc(p.blocked_reason)+'</p><pre>'+esc(JSON.stringify(p.record.stages,null,2))+'</pre></details></article>').join('')+
   '<h3>已保存回测 · '+s.research.length+'</h3>'+s.research.map(r=>
    '<p>'+esc(r.created.slice(0,16).replace('T',' ')+' · '+r.code)+
    ' <button type="button" data-research-id="'+esc(r.id)+'">查看结果</button></p>').join('')+
   (!s.research.length?'<p>暂无该格式的回测记录。</p>':'');
  host.onclick=async event=>{
   const button=event.target.closest('[data-research-id]');
   if(!button)return;
   try{
    const result=await api('/api/research/run?id='+encodeURIComponent(button.dataset.researchId));
    let details=button.parentElement.querySelector('details');
    if(!details){details=document.createElement('details');button.parentElement.append(details)}
    details.innerHTML='<summary>回测结果</summary><pre>'+esc(JSON.stringify(result,null,2))+'</pre>';
    details.open=true;
   }catch(error){toast(error.message)}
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
    '<details><summary>估值时间</summary>'+a.positions.map(r=>'<p>'+esc(r.code+' · '+(r.quote_time||'报价缺失'))+'</p>').join('')+'</details>';
   host.innerHTML='<h3>当前持仓</h3>'+(account?accountTable(account):'<p>请录入当前现金和持仓。</p>')+
    '<details><summary>更新持仓</summary><form data-owner><label>现金合计（元）<input name="cash" type="number" min="0" step="0.01" required value="'+(account?.cash??'')+'"></label>'+
    '<label>每行填代码、份额、单位成本<textarea name="positions" rows="4" placeholder="518850,6400,7.802">'+esc((account?.positions||[]).map(r=>[r.code,r.quantity,r.cost].join(',')).join('\n'))+'</textarea></label><button>保存当前持仓</button></form></details>'+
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
    {action:'save_owner',cash:Number(fields.cash),positions:fields.positions.trim()?fields.positions.trim().split(/\n/).map(line=>{
      const [code,quantity,cost]=line.trim().split(/[,，\s]+/);return {code,quantity:Number(quantity),cost:Number(cost)}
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
