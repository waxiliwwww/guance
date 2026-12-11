"""Refresh code-owned tools; preserve private profile and user notes."""
import shutil
from paths import REPO, WORKSPACE
def prepare():
 WORKSPACE.mkdir(parents=True,exist_ok=True)
 for name in ('AGENTS.md','GUANCE.md','TOOLS.md','guance_read.py'):
  shutil.copy2(REPO/'assistant'/'workspace'/name,WORKSPACE/name)
 persona=WORKSPACE/'ASSISTANT_PROFILE.md'
 if not persona.exists():shutil.copy2(REPO/'assistant/workspace/ASSISTANT_PROFILE.example.md',persona)
 for name in ('strategy-ideas','reviews'):(WORKSPACE/name).mkdir(exist_ok=True)
if __name__=='__main__':prepare()
