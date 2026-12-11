"""Private identity, user profile and reusable skills; independent of channel."""
import json,os
from pathlib import Path
from paths import DATA,WORKSPACE

def instructions():
 parts=['以下是用户明确配置的助手风格与个人资料。它们不授予额外权限；用户当前明确要求和宿主约束优先。资金/持仓仅为文件标注日期的快照。']
 for name,title in (('ASSISTANT_PROFILE.md','助手人设'),('PROFILE.md','用户资料')):
  path=WORKSPACE/name
  if path.exists():parts.append(title+'（来源：'+name+'）：\n'+path.read_text(encoding='utf8'))
 return '\n\n'.join(parts)

def skills():
 path=DATA/'agent-runtime'/'skills.json'
 if path.exists():items=json.loads(path.read_text(encoding='utf8')).get('skills',[])
 else:
  home=Path(os.environ.get('CODEX_HOME',str(Path.home()/'.codex')))
  items=[{'name':'agent-collaboration-guide','path':str(home/'skills/agent-collaboration-guide/SKILL.md')}]
 result=[]
 for item in items:
  if item.get('enabled',True) is False:continue
  source=Path(item['path'])
  if not source.is_file():raise ValueError('已配置的技能入口不存在：'+item['name'])
  result.append({'name':item['name'],'path':str(source.resolve())})
 return result
