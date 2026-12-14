'use strict';
decisionPage('用量预算',async host=>{
 const render=async()=>{
  const data=await api('/api/expenses');
  const amount=n=>Number(n).toFixed(2);
  const total=(label,row)=>'<article><h3>'+label+'</h3><p>已记录估算 ¥'+amount(row.estimated_low_cny)+'–'+amount(row.estimated_high_cny)+
    ' · '+row.jobs+' 个任务 · '+row.active+' 个运行中'+(row.unknown?' · '+row.unknown+' 个金额待核对':'')+'</p></article>';
  const today=data.categories.filter(row=>row.period==='today');
  const names={queued:'排队',running:'运行中',completed:'完成',failed:'失败',cancelled:'取消',yielded:'到限暂停',interrupted:'中断'};
  host.innerHTML=(data.error?'<p>'+esc(data.error)+'</p>':total('今日',data.totals.today)+total('本月',data.totals.month))+
   '<details><summary>今日花在哪里</summary>'+today.map(row=>'<p>'+esc(row.category)+' · '+row.jobs+' 个任务 · 已知部分 ¥'+
    amount(row.estimated_low_cny)+'–'+amount(row.estimated_high_cny)+(row.unknown?' · 金额待核对 '+row.unknown+' 项':'')+'</p>').join('')+'</details>'+
   '<form class="expense-budget"><label>每日自动研判预算（元）<input type="number" name="limit" min="0.01" max="10000" step="0.01" placeholder="未设置" value="'+(data.budget.daily_limit_cny??'')+'"></label><button>保存</button></form>'+
   '<p>'+esc(data.budget.daily_limit_cny===null?'每日预算尚未设置':'按已知用量估算，剩余 ¥'+amount(data.budget.remaining_estimated_cny))+'</p>'+
   '<p>自动研判'+(data.monitor_enabled?'已开启':'已暂停')+'</p>'+
   (data.goals.length?'<details><summary>长任务累计额度</summary>'+data.goals.map(goal=>'<p>已记录 '+goal.recorded_units.toLocaleString()+' 用量单位 / '+Number(goal.limits.max_usage_units||0).toLocaleString()+
    ' · '+(goal.remaining_units===null?'部分旧用量待核对':('剩余 '+goal.remaining_units.toLocaleString()))+'</p>').join('')+'</details>':'')+
   '<details><summary>计费口径与记录</summary><p>'+esc(data.coverage)+'</p><p>'+esc(data.budget.scope)+'</p>'+
   data.recent.map(row=>'<p>'+esc(row.time.slice(0,16).replace('T',' ')+' · '+row.reason+' · '+row.model+' · '+(names[row.status]||row.status))+
    ' · '+(row.estimated_cny===null?'金额待核对':'估算 ¥'+row.estimated_cny.toFixed(4))+'</p>').join('')+'</details>';
  host.querySelector('form').onsubmit=async event=>{
   event.preventDefault();
   const raw=host.querySelector('input').value;
   try{await api('/api/expenses',{daily_limit_cny:raw===''?null:Number(raw)});await render()}
   catch(error){toast(error.message)}
  };
 };
 await render();
});
