"""Host-neutral instance discovery. No Guance imports or cwd-based identity."""
import json,os
from pathlib import Path

def locator_path():
 return Path(os.environ.get('PERSONAL_AGENT_INSTANCE',str(Path(os.environ.get('LOCALAPPDATA',str(Path.home()/'.config')))/'PersonalAgent/instance.json'))).expanduser().resolve()

def discover(required=False):
 path=locator_path()
 if not path.exists():
  if required:raise ValueError('Personal assistant instance is not installed: '+str(path))
  return None
 value=json.loads(path.read_text(encoding='utf-8-sig'))
 if value.get('schema_version')!=1:raise ValueError('Unsupported personal assistant instance version')
 root=Path(value['data_root']).expanduser()
 if not root.is_absolute() or not root.is_dir():raise ValueError('Assistant data_root must be an existing absolute directory')
 if not value.get('instance_id'):raise ValueError('Missing instance_id')
 return {**value,'data_root':str(root.resolve()),'locator':str(path)}

def context(root):
 root=Path(root);parts=[]
 for name in ('DEFAULTS.md','ASSISTANT_PROFILE.md','PROFILE.md'):
  p=root/'workspace'/name
  if not p.is_file():raise ValueError('Missing assistant property: '+name)
  parts.append(name+'（当前属性，不是要求复述）：\n'+p.read_text(encoding='utf-8-sig'))
 return '\n\n'.join(parts)
