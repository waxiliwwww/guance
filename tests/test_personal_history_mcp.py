"""Real stdio tool + authenticated runtime HTTP, without any finance package."""
import sys,os,json,tempfile,shutil,threading,unittest,sqlite3
from unittest.mock import patch
from contextlib import closing
from urllib.request import urlopen,Request
from urllib.error import HTTPError
from pathlib import Path
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'assistant'))
from agent_runtime.store import RuntimeStore
from agent_runtime.service import RuntimeService,ProviderRegistry
from agent_runtime.server import make_server,load_token
import shared_history
import presets

class HistoryMCPTests(unittest.IsolatedAsyncioTestCase):
 async def test_tool_loads_from_standalone_copy_and_follows_bound_session_not_global_active(self):
  with tempfile.TemporaryDirectory() as t:
   root=Path(t);data=root/'data';data.mkdir();store=RuntimeStore(data/'agent-runtime')
   a=store.create_session('a','recorded','test',str(root));b=store.create_session('b','recorded','test',str(root))
   j=store.submit(a['id'],'DIRECT_CLIENT_A');store.claim()
   steering=store.reserve_steer(j['id'],'qq:scope-a','MID_SCOPE_A')
   store.finish_steer(steering['id'],{'status':'accepted','accepted':True});store.finish(j['id'],'completed','done')
   other=store.submit(b['id'],'OTHER_SCOPE_SECRET');store.claim();store.finish(other['id'],'completed','other')
   with patch.object(shared_history,'DB',data/'conversation.sqlite'):shared_history.record('qq','legacy','MID_SCOPE_A legacy reference','legacy reply')
   with closing(sqlite3.connect(data/'agent-runtime/channel-state.sqlite')) as db:
    db.execute('CREATE TABLE state(key TEXT PRIMARY KEY,value TEXT)');db.execute("INSERT INTO state VALUES('active','b')");db.commit()
   secret=load_token(data/'agent-runtime')
   server=make_server(RuntimeService(store,ProviderRegistry(),config_transform=presets.with_session_context),secret,0)
   thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
   try:
    with self.assertRaises(HTTPError) as denied:urlopen('http://127.0.0.1:'+str(server.server_port)+'/transcript?session_id='+a['id'])
    self.assertEqual(denied.exception.code,403)
    with urlopen(Request('http://127.0.0.1:'+str(server.server_port)+'/context',headers={'Authorization':'Bearer '+secret})) as response:export=json.load(response)
    self.assertEqual(export['session_id'],b['id']);self.assertEqual(export['tool_servers']['personal']['args'][-2:],['--session-id',b['id']])
    locator=root/'instance.json';locator.write_text(json.dumps({'schema_version':1,'instance_id':'isolated','data_root':str(data),'runtime_url':'http://127.0.0.1:'+str(server.server_port)}),encoding='utf8')
    standalone=root/'standalone';standalone.mkdir();source=Path(__file__).resolve().parents[1]/'assistant'
    for name in ('assistant_tools.py','conversation_history.py','runtime_client.py','shared_history.py','paths.py','instance.py','agent_config.py','evolution.py','evolution_observations.py','learning_control.py','evolution_cycle_store.py','evolution_evaluation.py'):shutil.copy2(source/name,standalone/name)
    guard=standalone/'entry.py'
    guard.write_text("import sys,runpy\nclass NoFinance:\n def find_spec(self,fullname,path=None,target=None):\n  if fullname=='mcp_tools' or fullname=='etfmonitor' or fullname.startswith('etfmonitor.'):\n   raise RuntimeError('history must not depend on finance')\n  return None\nsys.meta_path.insert(0,NoFinance())\nrunpy.run_path("+repr(str(standalone/'assistant_tools.py'))+",run_name='__main__')\n",encoding='utf8')
    env={**os.environ,'PERSONAL_AGENT_INSTANCE':str(locator),'PERSONAL_AGENT_DATA_DIR':str(data),'PYTHONIOENCODING':'utf-8'}
    env.pop('PYTHONPATH',None)
    params=StdioServerParameters(command=sys.executable,args=[str(guard),'--session-id',a['id']],env=env,cwd=str(standalone))
    async with stdio_client(params) as streams:
     async with ClientSession(*streams) as client:
      await client.initialize()
      for query,expected in [('MID_SCOPE_A','MID_SCOPE_A'),('','DIRECT_CLIENT_A')]:
       result=await client.call_tool('get_conversation_history',{'query':query})
       self.assertFalse(result.is_error)
       text=''.join(x.text for x in result.content if hasattr(x,'text'));self.assertIn(expected,text);self.assertNotIn('OTHER_SCOPE_SECRET',text)
       value=json.loads(text);self.assertEqual(value['session_id'],a['id']);self.assertNotIn('runtime_error',value)
      learned=await client.call_tool('record_task_lesson',{'job_id':j['id'],'text':'Completed task readback is evidence; do not infer success from exit alone.'})
      self.assertFalse(learned.is_error)
      state=await client.call_tool('get_learning_state',{})
      self.assertFalse(state.is_error)
      self.assertIn('candidate',''.join(x.text for x in state.content if hasattr(x,'text')))
      denied=await client.call_tool('record_task_lesson',{'job_id':other['id'],'text':'wrong session'})
      self.assertTrue(denied.is_error)
      end=await client.call_tool('get_conversation_history',{'query':'MID_SCOPE_A','before':1})
      value=json.loads(''.join(x.text for x in end.content if hasattr(x,'text')))
      self.assertEqual(value['entries'],[]);self.assertNotIn('legacy_channel_turns',value)
      legacy=await client.call_tool('get_conversation_history',{'query':'legacy reference','include_legacy':True})
      value=json.loads(''.join(x.text for x in legacy.content if hasattr(x,'text')))
      self.assertIn('legacy reference',value['legacy_channel_turns'][0]['user']);self.assertIn('未核定',value['legacy_scope'])
   finally:server.shutdown();server.server_close();thread.join()
