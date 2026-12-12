"""Refresh code-owned tools; fill missing defaults without overwriting private data."""
import shutil,json,os
from pathlib import Path
from paths import REPO, WORKSPACE

def prepare(data_root=None,repository=None):
 workspace=Path(data_root).resolve()/'workspace' if data_root is not None else WORKSPACE
 repo=Path(repository).resolve() if repository is not None else REPO
 root=workspace.parent;templates=repo/'assistant/defaults'
 workspace.mkdir(parents=True,exist_ok=True)
 for name in ('AGENTS.md','GUANCE.md','TOOLS.md','guance_read.py'):
  shutil.copy2(repo/'assistant/workspace'/name,workspace/name)
 for destination,source in (
  (workspace/'ASSISTANT_PROFILE.md',repo/'assistant/workspace/ASSISTANT_PROFILE.example.md'),
  (workspace/'PROFILE.md',templates/'PROFILE.md'),
  (workspace/'DEFAULTS.md',templates/'DEFAULTS.md'),
  (root/'dialogue/conversation-base.md',templates/'conversation-base.md'),
  (root/'dialogue/examples.md',templates/'examples.md'),
  (root/'agent-runtime/dialogue.json',templates/'dialogue.json')):
  if not destination.exists():
   destination.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(source,destination)
 settings=root/'agent-runtime/settings.json'
 if not settings.exists():
  value=json.loads((templates/'settings.json').read_text(encoding='utf8'))
  value['cwd']=str(workspace)
  settings.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf8')
 skills=root/'agent-runtime/skills.json'
 if not skills.exists():
  home=Path(os.environ.get('CODEX_HOME',str(Path.home()/'.codex')))
  source=home/'skills/agent-collaboration-guide/SKILL.md'
  items=[{'name':'agent-collaboration-guide','path':str(source.resolve())}] if source.is_file() else []
  skills.write_text(json.dumps({'skills':items},ensure_ascii=False,indent=2),encoding='utf8')
 for name in ('strategy-ideas','reviews'):(workspace/name).mkdir(exist_ok=True)
if __name__=='__main__':prepare()
