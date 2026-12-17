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

# Code-owned rules follow updates even if all three private files already exist.
SHARED_RULES = (
 '跨入口共用同一实例。明确的长期更正及时更新对应私有资料并回读，保留日期，'
 '常用偏好放在主要协作方向。未保存不声称已保存。推断的改进先验证，保留回滚和累计预算。'
 '当前要求优先，个性化内容不写入通用模板。共享历史，回复只回来源聊天。'
 '投资研究比较扣费收益与回撤，不把示例当授权。展示回测胜率时带样本数，'
 '只取同标的同策略版本和口径的已有结果。星级与历史胜率分开解释，不为补数据延误提醒。'
)

PROPERTY_FILES={'profile':'PROFILE.md','persona':'ASSISTANT_PROFILE.md','defaults':'DEFAULTS.md'}

def read_property(root,document='profile',section=''):
 import hashlib,re
 if document not in PROPERTY_FILES:raise ValueError('Unknown personal property')
 path=Path(root)/'workspace'/PROPERTY_FILES[document]
 raw=path.read_bytes();text=raw.decode('utf-8-sig')
 if section:
  blocks=re.split(r'(?m)^## ',text)
  match=next((b for b in blocks[1:] if b.splitlines()[0].strip()==section.strip()),None)
  if match is None:raise ValueError('Personal property section not found')
  text='## '+match
 return {'document':document,'file':str(path.resolve()),'section':section,'sha256':hashlib.sha256(raw).hexdigest(),'text':text}

def profile_index(root,profile=None):
 import re
 profile=profile or read_property(root);text=profile['text'];blocks=re.split(r'(?m)^## ',text)
 # Unstructured legacy profiles have no safe general section; preserve them.
 if len(blocks)==1:return text
 titles=[b.splitlines()[0].strip() for b in blocks[1:]]
 general=next((b for b in blocks[1:] if b.splitlines()[0].strip().startswith('助手的主要协作方向')),None)
 return (blocks[0].strip()+'\n\n'+('## '+general.strip()+'\n\n' if general else '')+
  '资料索引（需要具体数据时读取同一份原文；不是要求向用户复述）：\n'+
  '原文：'+profile['file']+'\n版本指纹：'+profile['sha256']+'\n可读章节：'+ '；'.join(titles)+
  '\n相关问题可用个人资料工具 get_personal_context(document="profile", section="章节名")，也可直接读取上述文件。普通接话优先使用当前话题和已知对话，不为证明记得用户而查询档案。资金、持仓和风险数据按原文日期与用户后续更正核对，不能由索引推测。')

def context(root,profile_mode='full'):
 if profile_mode not in ('full','indexed'):raise ValueError('Unknown profile delivery mode')
 root=Path(root);parts=[SHARED_RULES]
 for document in ('defaults','persona','profile'):
  value=read_property(root,document)
  body=profile_index(root,value) if document=='profile' and profile_mode=='indexed' else value['text']
  parts.append(PROPERTY_FILES[document]+'（当前属性，不是要求复述）：\n'+body)
 return '\n\n'.join(parts)
