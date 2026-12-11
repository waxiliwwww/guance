"""Replay boundary and no-repeat contract; native RPC/harness are external seams."""
from pathlib import Path
import copy,tempfile,sys,unittest,threading,json,os
from contextlib import contextmanager
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'assistant'))
from agent_runtime.dialogue_probe import checked_fork,NativeDialogueProbe,ensure_archived,forkable_source
from agent_runtime.contracts import RunRequest,RunResult

class RPC:
 def __init__(self,mode='valid'):
  self.mode=mode;self.archived=[];self.forks=0
  self.thread={'turns':[{'id':'a','items':[{'type':'userMessage','content':[{'type':'text','text':'earlier'}]}]},
                       {'id':'b','items':[{'type':'agentMessage','text':'prior reply','phase':'final_answer'}]},
                       {'id':'c','items':[{'type':'userMessage','content':[{'type':'text','text':'future fact'}]}]}]}
 def __call__(self,method,p):
  if method=='thread/archive':
   if p['threadId'] in self.archived:raise ValueError('no rollout found')
   self.archived.append(p['threadId']);return {}
  if method=='thread/unarchive':self.archived.remove(p['threadId']);return {'thread':{'id':p['threadId']}}
  if method=='thread/fork':self.forks+=1;return {'thread':{'id':'original' if self.mode=='source_id' else 'fork'}}
  if method=='thread/read':
   t=copy.deepcopy(self.thread)
   t['id']=p['threadId'];t['path']='/data/'+('archived_sessions' if p['threadId'] in self.archived else 'sessions')+'/'+p['threadId']+'.jsonl'
   if p['threadId']=='fork':
    if self.mode!='future':t['turns']=t['turns'][:2]
    if self.mode=='edited':t['turns'][-1]['items'][0]['text']='silently changed'
   return {'thread':t}
  raise AssertionError(method)

class ProbeTests(unittest.TestCase):
 def test_future_or_edited_history_is_rejected_and_only_test_fork_is_archived(self):
  for mode in ('future','edited'):
   r=RPC(mode)
   with self.assertRaises(ValueError):checked_fork(r,'original','b')
   self.assertEqual(r.archived,['fork'])
  r=RPC();self.assertEqual(checked_fork(r,'original','b'),'fork')

 def test_missing_boundary_does_not_create_any_fork(self):
  r=RPC()
  with self.assertRaises(ValueError):checked_fork(r,'original','missing')
  self.assertEqual(r.forks,0)

 def test_repeat_archive_reads_persisted_state_instead_of_failing_cleanup(self):
  r=RPC();ensure_archived(r,'fork');ensure_archived(r,'fork');self.assertEqual(r.archived,['fork'])

 def test_archived_source_requires_guard_and_restores_queue_even_if_copy_fails(self):
  r=RPC();r.archived=['original'];state=[]
  @contextmanager
  def guard():
   state.append('drain')
   try:yield
   finally:state.append('resume')
  with self.assertRaises(ValueError):
   with forkable_source(r,'original'):pass
  with self.assertRaises(RuntimeError):
   with forkable_source(r,'original',guard):
    self.assertNotIn('original',r.archived);raise RuntimeError('copy failed')
  self.assertEqual(state,['drain','resume']);self.assertIn('original',r.archived)

 def test_source_id_must_never_be_used_or_archived_as_a_test_fork(self):
  r=RPC('source_id')
  with self.assertRaises(ValueError):checked_fork(r,'original','b')
  self.assertEqual(r.archived,[])

 def test_cleanup_error_still_releases_the_callers_queue_guard(self):
  r=RPC();r.archived=['original'];state=[]
  @contextmanager
  def guard():
   state.append('drain')
   try:yield
   finally:state.append('resume')
  def rpc(method,p):
   if method=='thread/archive' and p['threadId']=='original':raise OSError('archive unavailable')
   return r(method,p)
  with self.assertRaises(OSError):
   with forkable_source(rpc,'original',guard):pass
  self.assertEqual(state,['drain','resume'])

 def test_completed_and_failed_runs_are_reused_and_changes_get_new_trial(self):
  for state in ('completed','failed'):
   with tempfile.TemporaryDirectory() as t:
    r=RPC();seen=[]
    class Adapter:
     def run(self,request,event,cancel):
      seen.append(request);return RunResult('fork','real result',state)
    probe=NativeDialogueProbe(t,rpc=r,adapter_factory=Adapter);req=RunRequest('next',t,'model')
    first=probe.run('original','b',req);second=probe.run('original','b',req)
    self.assertEqual(first['state'],state);self.assertTrue(second['reused']);self.assertEqual(len(seen),1)
    self.assertEqual(seen[0].native_session_id,'fork');self.assertNotIn('original',r.archived)
    third=probe.run('original','b',RunRequest('different',t,'model'))
    self.assertFalse(third['reused']);self.assertEqual(len(seen),2)

 def test_harness_cannot_report_another_session_as_a_successful_replay(self):
  with tempfile.TemporaryDirectory() as t:
   r=RPC()
   class Wrong:
    def run(self,request,event,cancel):return RunResult('original','wrong conversation','completed')
   probe=NativeDialogueProbe(t,rpc=r,adapter_factory=Wrong)
   result=probe.run('original','b',RunRequest('next',t,'model'))
   self.assertEqual(result['state'],'failed');self.assertIn('another native session',result['error'])
   self.assertNotIn('original',r.archived);self.assertIn('fork',r.archived)

 def test_switching_harness_does_not_reuse_another_harnesses_result(self):
  with tempfile.TemporaryDirectory() as t:
   r=RPC();seen=[]
   class First:
    def run(self,request,event,cancel):seen.append('first');return RunResult('fork','first','completed')
   class Second:
    def run(self,request,event,cancel):seen.append('second');return RunResult('fork','second','completed')
   req=RunRequest('next',t,'model')
   a=NativeDialogueProbe(t,rpc=r,adapter_factory=First).run('original','b',req)
   b=NativeDialogueProbe(t,rpc=r,adapter_factory=Second).run('original','b',req)
   self.assertNotEqual(a['fingerprint'],b['fingerprint']);self.assertEqual(seen,['first','second'])

 def test_base_content_change_invalidates_same_path_and_unknown_reservation_never_replays(self):
  with tempfile.TemporaryDirectory() as t:
   r=RPC();seen=[];base=Path(t)/'base.md';base.write_text('first')
   class Adapter:
    def run(self,request,event,cancel):seen.append(request);return RunResult('fork','reply','completed')
   probe=NativeDialogueProbe(Path(t)/'trials',rpc=r,adapter_factory=Adapter);req=RunRequest('next',t,'model',config={'provider_options':{'model_instructions_file':str(base)}})
   one=probe.run('original','b',req);base.write_text('second');two=probe.run('original','b',req)
   self.assertNotEqual(one['fingerprint'],two['fingerprint']);self.assertEqual(len(seen),2)
   class Interrupted:
    def run(self,request,event,cancel):seen.append(request);raise KeyboardInterrupt()
   interrupted=NativeDialogueProbe(Path(t)/'interrupted',rpc=r,adapter_factory=Interrupted)
   with self.assertRaises(KeyboardInterrupt):interrupted.run('original','b',req)
   self.assertEqual(interrupted.run('original','b',req)['state'],'running');self.assertEqual(len(seen),3)

 def test_concurrent_call_observes_same_running_trial_without_duplicate_model_run(self):
  with tempfile.TemporaryDirectory() as t:
   r=RPC();entered=threading.Event();release=threading.Event();seen=[];results=[]
   class Adapter:
    def run(self,request,event,cancel):seen.append(request);entered.set();release.wait(3);return RunResult('fork','reply','completed')
   probe=NativeDialogueProbe(t,rpc=r,adapter_factory=Adapter);req=RunRequest('next',t,'model')
   worker=threading.Thread(target=lambda:results.append(probe.run('original','b',req)));worker.start()
   try:
    self.assertTrue(entered.wait(2));other=probe.run('original','b',req)
    self.assertTrue(other['reused']);self.assertEqual(other['state'],'running');self.assertEqual(len(seen),1)
   finally:release.set();worker.join(3)
   self.assertEqual(results[0]['state'],'completed');self.assertEqual(r.forks,1)

 def test_default_storage_follows_instance_not_current_repository(self):
  with tempfile.TemporaryDirectory() as t:
   root=Path(t);data=root/'private';data.mkdir();locator=root/'instance.json'
   locator.write_text(json.dumps({'schema_version':1,'instance_id':'test','data_root':str(data)}),encoding='utf8')
   with patch.dict(os.environ,{'PERSONAL_AGENT_INSTANCE':str(locator)}):
    probe=NativeDialogueProbe(rpc=RPC(),adapter_factory=lambda:None)
   self.assertEqual(probe.directory,data/'dialogue-research/native-probes')
