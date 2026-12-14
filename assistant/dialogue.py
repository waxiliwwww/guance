"""Application-scoped dialogue settings; no global model configuration changes."""
import json
from pathlib import Path

def load(root):
 root=Path(root).resolve();path=root/'agent-runtime/dialogue.json'
 if not path.exists():return {}
 settings=json.loads(path.read_text(encoding='utf-8-sig'))
 if not settings.get('enabled',False):return {}
 if settings.get('version')!=1:raise ValueError('Unsupported dialogue settings version')
 result={}
 for key in ('base_file','examples_file'):
  if not settings.get(key):continue
  file=(root/settings[key]).resolve()
  if not file.is_relative_to(root) or not file.is_file():raise ValueError('Dialogue file missing or outside private instance: '+key)
  result[key]=file
 result['eager_skills']=settings.get('eager_skills',True)
 result['profile_delivery']=settings.get('profile_delivery','full')
 result['continue_goals']=settings.get('continue_goals',False)
 from agent_runtime.run_limits import validate
 result['goal_run_limits']=validate(settings.get('goal_run_limits'))
 if type(result['continue_goals']) is not bool:raise ValueError('Invalid continue_goals setting')
 if result['profile_delivery'] not in ('full','indexed'):raise ValueError('Invalid profile delivery mode')
 return result

def configure(root,session,config):
 # Finance monitor is an independent execution lane, not personal dialogue.
 if session['key'].startswith('guance-monitor'):return config
 settings=load(root)
 result=dict(config)
 try:
  import evolution
  overlay=evolution.context(root)
  if overlay:result['instructions']=result.get('instructions','')+'\n\n'+overlay
  import evolution_cycle_store
  learned=evolution_cycle_store.context(root)
  if learned:result['instructions']=result.get('instructions','')+'\n\n'+learned
 except Exception as exc:
  # Optional learned preferences must not take down normal conversation.
  import logging
  logging.getLogger(__name__).warning('Learned dialogue context unavailable: %s',type(exc).__name__)
 if not settings:return result
 if session.get('provider')=='dsh':result['goal_run_limits']=settings['goal_run_limits']
 if session.get('provider','codex')=='codex':
  result['continue_goals']=settings['continue_goals']
  if settings['continue_goals']:result['goal_run_limits']=settings['goal_run_limits']
 if settings.get('base_file'):result['provider_options']={**result.get('provider_options',{}),'model_instructions_file':str(settings['base_file'])}
 if settings.get('examples_file'):result['instructions']=result.get('instructions','')+'\n\n'+settings['examples_file'].read_text(encoding='utf8')
 if not settings['eager_skills']:
  selected=result.get('skills') or []
  if selected:
   result['instructions']=result.get('instructions','')+'\n\n可按需使用的技能入口（任务需要时读取真实SKILL.md；普通闲聊不用先读）：\n'+'\n'.join(x['name']+': '+x['path'] for x in selected)
  result['skills']=[]
 return result

def context_for_session(root,session):
 from instance import context
 settings=load(root)
 mode='full' if session['key'].startswith('guance-monitor') else settings.get('profile_delivery','full')
 return context(root,profile_mode=mode)
