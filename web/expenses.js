'use strict';
decisionPage('用量预算',async host=>{
 const render=async()=>{
  const data=await api('/api/expenses');
  const amount=n=>Number(n).toFixed(2);
  const estimate=row=>row.unknown===row.jobs&&row.jobs?'金额待核对':'已知 ¥'+amount(row.estimated_low_cny)+'–'+amount(row.estimated_high_cny)+(row.unknown?' · '+row.unknown+' 项待核对':'');
  const total=(label,row)=>'<article><strong>'+label+'</strong> · '+estimate(row)+(row.active?' · '+row.active+' 项运行中':'')+'</article>';
  const today=data.categories.filter(row=>row.period==='today');
  host.innerHTML=(data.error?'<p>'+esc(data.error)+'</p>':total('今日',data.totals.today)+total('本月',data.totals.month))+
   (today.length?'<details><summary>今日花在哪里</summary>'+today.map(row=>'<p>'+esc(row.category+' · '+row.jobs+' 项 · '+estimate(row))+'</p>').join('')+'</details>':'')+
   '<form class="expense-budget"><label>每日自动研判预算（元）<input type="number" name="limit" min="0.01" max="10000" step="0.01" placeholder="未设置" value="'+(data.budget.daily_limit_cny??'')+'"></label><button>保存</button></form>'+
   (data.budget.daily_limit_cny===null||data.error?'':'<p>估算剩余 ¥'+amount(data.budget.remaining_estimated_cny)+'</p>')+
   '<p>自动研判'+(data.monitor_enabled?'已开启':'已暂停')+'</p>'+
   (data.goals.some(g=>g.recorded_units||g.unknown_jobs)?'<details><summary>长任务累计额度</summary>'+data.goals.filter(g=>g.recorded_units||g.unknown_jobs).map(goal=>'<p>已记录 '+goal.recorded_units.toLocaleString()+' 用量单位 / '+Number(goal.limits.max_usage_units||0).toLocaleString()+
    ' · '+(goal.remaining_units===null?'部分旧用量待核对':('剩余 '+goal.remaining_units.toLocaleString()))+'</p>').join('')+'</details>':'')+
   '<p class="sub">按 RunToken 参考费率估算，待核对项未计入。日限只拦截新自动研判。</p>';
  host.querySelector('form').onsubmit=async event=>{
   event.preventDefault();
   const raw=host.querySelector('input').value;
   try{await api('/api/expenses',{daily_limit_cny:raw===''?null:Number(raw)});await render()}
   catch(error){toast(error.message)}
  };
 };
 await render();
});
