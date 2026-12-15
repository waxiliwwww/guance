'use strict';
async function openMonitorSettings(){
 const settings=await api('/api/settings');
 const dialog=$('settings'),form=$('settings-form'),error=$('monitor-save-error');
 const group=(name)=>Array.from(form.querySelectorAll('input[name="'+name+'"]'));
 const selected=name=>group(name).filter(el=>el.checked).map(el=>el.value);
 const rules=settings.policy;
 $('policy-times').value=rules.checkpoints.join('，');
 $('policy-closing').checked=rules.closing;
 $('policy-deep').checked=rules.deep;
 const limits=['max_jobs','max_events','cooldown'];
 for(const key of limits)$('policy-'+key).value=rules[key];
 $('policy-money').value=settings.daily_limit_cny??'';
 for(const box of group('trigger'))box.checked=rules.event_kinds.includes(box.value);
 for(const box of group('digest'))box.checked=rules.push_types.includes(box.value);
 const read=()=>({
  policy:{
   checkpoints:$('policy-times').value.trim().split(/[,，、\s]+/).filter(Boolean),
   deep:$('policy-deep').checked,event_kinds:selected('trigger'),closing:$('policy-closing').checked,
   ...Object.fromEntries(limits.map(key=>[key,Number($('policy-'+key).value)])),
   push_types:selected('digest')
  },
  daily_limit_cny:$('policy-money').value===''?null:Number($('policy-money').value),
  push_paused:!$('push-active').checked,enabled:$('rule-monitor').checked,automatic:$('auto-analysis').checked,
  channels:['weixin','qq'].filter(c=>$('push-'+c).checked),
  parameters:{interval_seconds:Number($('interval').value),band_atr:Number($('band').value),confirm_days:Number($('days').value)}
 });
 $('push-active').checked=!settings.push_paused;
 $('rule-monitor').checked=settings.enabled;
 $('auto-analysis').checked=settings.automatic;
 for(const c of ['weixin','qq'])$('push-'+c).checked=settings.channels.includes(c);
 $('interval').value=settings.parameters.interval_seconds;
 $('band').value=settings.parameters.band_atr;
 $('days').value=settings.parameters.confirm_days;
 const preview=()=>{
  const {policy:p,automatic,channels}=read();
  const events=p.event_kinds.length?Math.min(p.max_events,p.max_jobs):0;
  const n=Math.min(p.max_jobs,p.checkpoints.length+events+(p.deep?2:0));
  $('policy-preview').textContent=(automatic?'每日最多 '+n+' 次':'自动研判已暂停')+
   ' · 今日已安排 '+settings.used+' 次 · '+($('push-active').checked&&channels.length&&p.push_types.length?p.push_types.length+' 类订阅':'订阅仅看板可见');
 };
 form.oninput=preview;preview();
 $('rule-params').open=false;
 error.textContent='';
 form.onsubmit=async e=>{
  e.preventDefault();
  const button=form.querySelector('[type=submit]'),values=read();
  const changes=Object.fromEntries(Object.entries(values).filter(([k,v])=>JSON.stringify(v)!==JSON.stringify(settings[k])));
  button.disabled=true;
  try{
   if(Object.keys(changes).length)await api('/api/settings',changes);
   dialog.close();toast('设置已保存');await refresh();
  }catch(err){if(dialog.open)error.textContent=err.message;else toast(err.message,true)}
  finally{button.disabled=false}
 };
 if(!dialog.open)dialog.showModal();
}
