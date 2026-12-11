"""Alternative native CLI harness; same account, separate native mapping."""
from .codex import CodexAdapter
class CodexCliAdapter(CodexAdapter):
 capabilities={**CodexAdapter.capabilities,'provider':'codex-cli'}
 def run(self,request,on_event,cancel_event):
  return super().run(request,lambda e:on_event({**e,'provider':'codex-cli'}),cancel_event)
