'use strict';
let profileResearch=null,profilePage=0;
const profileReasons={positive_base_net:'基础扣费收益非正',positive_stress_net:'压力扣费收益非正',stress_profit_factor_gt1:'利润因子不足',majority_calendar_folds_positive:'盈利年度不足过半',at_least_30_completed_trades:'完成交易不足30笔',holding_days_to_weeks:'持有时间不符2—30日',average_win_exceeds_loss:'平均盈利未超过平均亏损',beats_bond:'未胜过纯债',majority_pairs_positive:'盈利标的不足过半'};
function profilePct(x){return x==null?'—':(x*100).toFixed(2)+'%'}
async function openProfileResearch(){
 if(!jobCapabilities){toast('回测组件仍在加载');return}
 let panel=$('profile-research');
 if(panel){panel.hidden=!panel.hidden;return}
 panel=document.createElement('section');panel.id='profile-research';panel.className='profile-research';document.querySelector('.backtest-heading').after(panel);panel.textContent='正在读取个人适配验证…';
 try{
  const value=await api('/api/research/profile');if(!value.available){panel.textContent=value.message;return}profileResearch=value;profilePage=0;
  const r=value.result,codes=value.plan.core_plan.codes;
  panel.innerHTML=`<h3>个人适配验证 · ${r.total_strategies} 套策略（新增 ${r.new_count} 套）</h3><p>先用过去三年选策略，再检验下一年。这里使用的是已看过的历史，尚未通过新独立确认；没有启用实盘或计算执行仓位。</p><div class="profile-filters"><label>比较范围 <select id="profile-code"><option value="representative">代表池整体</option><option value="holdings">四持仓整体</option>${codes.map(c=>`<option value="${esc(c)}">${esc(jobCapabilities.instruments.find(i=>i.code===c)?.name||c)} ${c}</option>`).join('')}</select></label><label><input id="profile-new" type="checkbox">仅新增策略</label></div><p id="profile-scope"></p><div id="profile-walk"></div><div class="table-scroll"><table><thead><tr><th>策略</th><th>扣费累计</th><th>最大回撤</th><th>胜率</th><th>盈亏比</th><th>交易数</th><th>持有中位日</th><th>最长连亏</th><th>最长未回本日</th><th>历史检查</th></tr></thead><tbody id="profile-rows"></tbody></table></div><div class="profile-pagination"><button id="profile-prev">上一页</button><span id="profile-page"></span><button id="profile-next">下一页</button></div><details><summary>验证口径与限制</summary><p>沿用原六项基础门槛。逐标的另检查：扣费后胜过纯债、平均盈利超过平均亏损、持有中位数2—30交易日（对“几天到几周”的研究解释），并保留至少30笔完成交易要求。没有替你设账户亏损额度。组合连亏栏为最长单标的连亏，逐标的为自身连亏；未回本日含仍未恢复的区间。</p><p>年度滚动选择只读取当年前三个日历年，按既定收益/回撤评分，合格者不足则持现金。每年重新开始并计期末退出费用；未平仓估值不冒充完成交易。新规则包含下一开盘执行的收盘保护退出，无法保证跳空时的亏损上限。</p><p>无参数最优声明、无全市场无存续偏差声明，尚未完成多重试验统计校正与独立未来确认。</p></details>`;
  renderIndependentResearch(panel,value.independent);
  $('profile-code').value=codes.includes(selected)?selected:'representative';
  $('profile-code').onchange=$('profile-new').onchange=()=>{profilePage=0;renderProfileResearch()};
  $('profile-prev').onclick=()=>{profilePage--;renderProfileResearch()};$('profile-next').onclick=()=>{profilePage++;renderProfileResearch()};renderProfileResearch();
 }catch(e){panel.textContent='个人适配验证读取失败：'+e.message}
}
function renderIndependentResearch(panel,evidence){
 if(!evidence?.available)return;
 const section=document.createElement('section');section.id='independent-evidence';
 const rows=evidence.cross.per_asset,future=evidence.future,passed=rows.filter(x=>x.statistical_pass).length;
 section.innerHTML=`<h3>新标的检验：${passed} / ${rows.length} 通过统计门槛 · 尚无实盘资格</h3><p>10只预先选定ETF，先封存49候选的选策程序，再打开验证结果。每年仅用此前三年选策略，未入选则持现金。新标的与旧样本处于相同市场时期，不能替代未来新时间验证。</p><details id="cross-validation-details"><summary>逐只查看扣费收益、回撤与失败原因</summary><div class="table-scroll"><table><thead><tr><th>标的</th><th>基础扣费累计</th><th>压力扣费累计</th><th>最大回撤</th><th>胜率</th><th>盈亏比</th><th>交易数</th><th>最长连亏</th><th>结论</th></tr></thead><tbody>${rows.map(r=>{const m=r.metrics.True;return `<tr><td>${esc(evidence.sample_names[r.code])} ${esc(r.code)}</td><td>${profilePct(r.metrics.False.net_return)}</td><td>${profilePct(m.net_return)}</td><td>${profilePct(m.max_drawdown)}</td><td>${profilePct(m.win_rate)}</td><td>${m.payoff==null?'—':m.payoff.toFixed(2)}</td><td>${m.trades_count}</td><td>${m.max_consecutive_losses}</td><td>${r.statistical_pass?'仅统计通过，未完成个人风险适配':r.failed.map(k=>esc(profileReasons[k]||k)).join('；')}</td></tr>`}).join('')}</tbody></table></div><p>日经ETF的压力收益为18.45%，最大回撤27.24%。事后不确定性诊断：相对纯债的年化算术超额收益95%区间跨零；这项诊断未冒充预先规定的通过门槛。测试覆盖的是代表性存续ETF，不是无存续偏差的全市场。</p></details><h3>四持仓未来验证：已封存，等待新数据</h3><p>${esc(future.test_period[0])} 至 ${esc(future.test_period[1])}，候选固定，不在中途看到盈利就宣布通过；截止时交易不足仍不合格。该日期是研究观察期，不是收益承诺。</p><details><summary>查看每只封存候选与执行边界</summary><ul>${Object.entries(future.candidate_by_asset).map(([code,name])=>`<li>${esc(code)}：${esc(name||'无候选，现金')}</li>`).join('')}</ul><p>这些是待检验假设，不是持仓指令。合格后还需检查个人回撤承受、实际成交与滑点，才计算仓位和单笔风险。目前未启用实盘，未生成买卖份额。</p></details>`;
 panel.append(section);
}
function renderProfileResearch(){
 const r=profileResearch.result,code=$('profile-code').value,group=!!r.groups[code];
 let rows=group?r.groups[code].filter(x=>!x.control).map(x=>({...x,m:x.metrics['full/True'],passed:x.historical_pass,failed:Object.keys(x.checks).filter(k=>!x.checks[k])})):r.per_asset.filter(x=>x.code===code).map(x=>({...x,m:x.metrics,passed:x.research_pass}));
 if($('profile-new').checked)rows=rows.filter(x=>x.new);
 rows.sort((a,b)=>Number(b.passed)-Number(a.passed)||b.m.net_return-a.m.net_return||a.strategy.localeCompare(b.strategy));
 const title=id=>r.groups.representative.find(x=>x.strategy===id)?.new?r.groups.representative.find(x=>x.strategy===id).title:jobName(id);
 $('profile-scope').textContent=`${rows.length} 套中 ${rows.filter(x=>x.passed).length} 套通过${group?'基础历史门槛；不代表每只适用':'逐标的历史适配筛选'}。收益为2024年初至2026-12-10压力成本口径，非年化。`;
 const wf=r.walk_forward.per_asset[code];$('profile-walk').textContent=wf?'过去选、下一年检验：'+r.walk_forward.selections.filter(x=>x.code===code).map(x=>`${x.year}：${x.selected?title(x.selected):'无合格者，持现金'}`).join('；')+`。串接收益 ${profilePct(wf.net_return)}，回撤 ${profilePct(wf.max_drawdown)}。`:'';
 const pages=Math.max(1,Math.ceil(rows.length/10));profilePage=Math.max(0,Math.min(profilePage,pages-1));
 $('profile-rows').innerHTML=rows.slice(profilePage*10,profilePage*10+10).map(x=>{const m=x.m;return `<tr><td>${esc(title(x.strategy))}${x.new?'（新增）':''}</td><td>${profilePct(m.net_return)}</td><td>${profilePct(m.max_drawdown)}</td><td>${profilePct(m.win_rate)}</td><td>${m.payoff==null?'—':m.payoff.toFixed(2)}</td><td>${m.trades_count}</td><td>${m.median_holding_bars??'—'}</td><td>${m.max_single_instrument_loss_streak??m.max_consecutive_losses}</td><td>${m.longest_underwater_sessions}</td><td>${x.passed?'通过历史检查':`<details><summary>未通过</summary>${x.failed.map(k=>esc(profileReasons[k]||k)).join('；')}</details>`}</td></tr>`}).join('');
 $('profile-page').textContent=`${profilePage+1} / ${pages}`;$('profile-prev').disabled=profilePage===0;$('profile-next').disabled=profilePage>=pages-1;
}
