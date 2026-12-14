'use strict';
async function openMonitorSettings(){
 const settings=await api('/api/settings');
 const dialog=$('settings'),form=$('settings-form'),error=$('monitor-save-error');
 const read=()=>({
  enabled:$('rule-monitor').checked,automatic:$('auto-analysis').checked,
  channels:['weixin','qq'].filter(c=>$('push-'+c).checked),
  parameters:{interval_seconds:Number($('interval').value),band_atr:Number($('band').value),confirm_days:Number($('days').value)}
 });
 $('rule-monitor').checked=settings.enabled;
 $('auto-analysis').checked=settings.automatic;
 for(const c of ['weixin','qq'])$('push-'+c).checked=settings.channels.includes(c);
 $('interval').value=settings.parameters.interval_seconds;
 $('band').value=settings.parameters.band_atr;
 $('days').value=settings.parameters.confirm_days;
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
