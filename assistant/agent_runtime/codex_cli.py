"""Alternative native CLI harness; same account, separate native mapping."""
import subprocess,threading
from .codex import CodexAdapter
from .contracts import RunResult
class CodexCliAdapter(CodexAdapter):
 capabilities={**CodexAdapter.capabilities,'provider':'codex-cli'}
 def _archive_rpc(self,request,archive=False):
  from .codex_appserver import CodexAppServerAdapter,RPCError
  a=CodexAppServerAdapter(self.executable)
  a._child=subprocess.Popen(a.command(request),cwd=request.cwd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,encoding='utf8',bufsize=1,creationflags=subprocess.CREATE_NO_WINDOW if __import__('os').name=='nt' else 0)
  for stream,kind in [(a._child.stdout,'stdout'),(a._child.stderr,'stderr')]:threading.Thread(target=a._read,args=(stream,kind),daemon=True).start()
  try:
   a._rpc('initialize',{'clientInfo':{'name':'personal_agent_cli_lifecycle','version':'1.0'}});a._write({'method':'initialized'})
   if archive:a._rpc('thread/archive',{'threadId':request.native_session_id});return True
   try:a._rpc('thread/resume',{'threadId':request.native_session_id,'excludeTurns':True});return False
   except RPCError as exc:
    if not str(exc).startswith('session '+request.native_session_id+' is archived.'):raise
    restored=a._rpc('thread/unarchive',{'threadId':request.native_session_id})
    if restored.get('thread',{}).get('id')!=request.native_session_id:raise ValueError('Unarchive returned a different session')
    return True
  finally:
   self._stop(a._child)
   for stream in (a._child.stdin,a._child.stdout,a._child.stderr):stream.close()
 def run(self,request,on_event,cancel_event):
  restored=False
  try:
   if request.native_session_id:restored=self._archive_rpc(request)
   return super().run(request,lambda e:on_event({**e,'provider':'codex-cli'}),cancel_event)
  except Exception as exc:return RunResult(request.native_session_id,'','failed',str(exc))
  finally:
   if restored:
    try:self._archive_rpc(request,archive=True)
    except Exception as exc:on_event({'type':'error','provider':'codex-cli','text':'Could not restore archived state: '+str(exc)})
