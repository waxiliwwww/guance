"""Private identity, user profile and reusable skills; independent of channel."""
import json,os
from pathlib import Path
from paths import DATA,WORKSPACE
from instance import SHARED_RULES

def instructions():
 parts=[SHARED_RULES,'以下是用户明确配置的助手风格与个人资料。它们不授予额外权限；用户当前明确要求和宿主约束优先。资金/持仓仅为文件标注日期的快照。']
 for name,title in (('DEFAULTS.md','助手长期默认约定'),('ASSISTANT_PROFILE.md','助手人设'),('PROFILE.md','用户背景资料（按当前话题使用，不默认复述）')):
  path=WORKSPACE/name
  if path.exists():parts.append(title+'（来源：'+name+'）：\n'+path.read_text(encoding='utf8'))
 parts.append('直接回应当前这句话。上面的资料用于理解上下文，不是答复提纲。日常接话不要自我介绍、罗列用户资料或说明处理步骤；只有用户确实询问相关内容时才回答相应部分。')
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
