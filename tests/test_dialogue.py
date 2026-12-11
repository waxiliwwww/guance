import sys,tempfile,json,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'assistant'))
import dialogue
class DialogueTests(unittest.TestCase):
 def test_scoped_hot_reload_preserves_tools_and_facts_and_monitor_lane(self):
  with tempfile.TemporaryDirectory() as t:
   r=Path(t);(r/'agent-runtime').mkdir();(r/'base.md').write_text('base');(r/'examples.md').write_text('voice samples')
   path=r/'agent-runtime/dialogue.json';path.write_text(json.dumps({'version':1,'enabled':True,'base_file':'base.md','examples_file':'examples.md','eager_skills':False}))
   original={'instructions':'exact user facts','tool_servers':{'tool':{'command':'real'}},'skills':[{'name':'guide','path':'actual/SKILL.md'}]}
   value=dialogue.configure(r,{'key':'owner-default'},original)
   self.assertIn('exact user facts',value['instructions']);self.assertIn('voice samples',value['instructions']);self.assertIn('actual/SKILL.md',value['instructions']);self.assertEqual(value['skills'],[]);self.assertEqual(value['tool_servers'],original['tool_servers']);self.assertNotIn('provider_options',original)
   self.assertEqual(dialogue.configure(r,{'key':'guance-monitor'},original),original)
   path.write_text('{"version":1,"enabled":false}');self.assertEqual(dialogue.configure(r,{'key':'owner-default'},original),original)
 def test_authenticated_context_export_contains_the_same_voice_for_other_hosts(self):
  from agent_runtime.store import RuntimeStore
  from agent_runtime.service import RuntimeService,ProviderRegistry
  from agent_runtime.server import make_server
  from urllib.request import Request,urlopen
  from urllib.error import HTTPError
  import threading
  with tempfile.TemporaryDirectory() as t:
   r=Path(t);(r/'agent-runtime').mkdir();(r/'base.md').write_text('scoped conversation base');(r/'examples.md').write_text('actual voice examples')
   (r/'agent-runtime/dialogue.json').write_text(json.dumps({'version':1,'enabled':True,'base_file':'base.md','examples_file':'examples.md','eager_skills':False}))
   service=RuntimeService(RuntimeStore(r/'agent-runtime'),ProviderRegistry(),context_loader=lambda:'user facts',skills_loader=lambda:[],config_transform=lambda session,config:dialogue.configure(r,session,config))
   server=make_server(service,'private-test-token',0);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
   try:
    url='http://127.0.0.1:'+str(server.server_port)+'/context'
    with self.assertRaises(HTTPError) as denied:urlopen(url)
    self.assertEqual(denied.exception.code,403)
    with urlopen(Request(url,headers={'Authorization':'Bearer private-test-token'})) as response:export=json.load(response)
    self.assertEqual(export['base_instructions'],'scoped conversation base');self.assertIn('user facts',export['instructions']);self.assertIn('actual voice examples',export['instructions'])
   finally:server.shutdown();server.server_close();thread.join()

 def test_missing_or_external_file_is_visible_not_silently_ignored(self):
  with tempfile.TemporaryDirectory() as t:
   r=Path(t);(r/'agent-runtime').mkdir();p=r/'agent-runtime/dialogue.json'
   for file in ['missing.md','../outside.md']:
    p.write_text(json.dumps({'version':1,'enabled':True,'base_file':file}))
    with self.assertRaises(ValueError):dialogue.configure(r,{'key':'owner-default'},{})
if __name__=='__main__':unittest.main()
