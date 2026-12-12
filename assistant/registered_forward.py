"""Explicitly registered private runners; immutable entry point and sealed plan."""
import hashlib,importlib.util,json,sys
from pathlib import Path

def inspect(root,snapshot,notify):
 root=Path(root).resolve();registry=root/'research-maintenance/registered.json'
 if not registry.exists():return []
 states=[]
 for entry in json.loads(registry.read_text(encoding='utf8')):
  path=(root/entry['runner']).resolve()
  if not path.is_relative_to(root) or hashlib.sha256(path.read_bytes()).hexdigest()!=entry['sha256']:raise ValueError('Registered runner changed')
  name='registered_forward_'+entry['plan_id'];spec=importlib.util.spec_from_file_location(name,path);module=importlib.util.module_from_spec(spec)
  old=list(sys.path)
  try:
   sys.path.insert(0,str(path.parent));spec.loader.exec_module(module)
   plan,_=module.sealed()
   if plan['id']!=entry['plan_id']:raise ValueError('Registered plan changed')
   reservation=module.authoritative_reservation(plan)
   if reservation not in ('reserved','confirmed_pass','confirmed_fail'):raise ValueError('Registered plan lacks valid ledger receipt')
   state=module.readiness(snapshot)
   if state['state']=='ready':
    result=module.checked_replay(snapshot)
    passed=sum(x['passes_all_original_gates'] for x in result['per_asset'])
    state['delivery']=notify('registered-forward:'+plan['id'],f'市场参与度候选前向验证结束：{passed}/{len(result["per_asset"])}只通过固定门槛。结果已保存，尚未自动启用交易。')
   states.append({**state,'reservation':reservation})
  finally:sys.path[:]=old
 return states
