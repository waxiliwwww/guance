from contextlib import closing
import sys,json,tempfile,threading,time,os,subprocess,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'assistant'))
from instance import discover,context,read_property
from install_instance import install
from agent_runtime.store import RuntimeStore
from agent_runtime.service import RuntimeService,ProviderRegistry
from agent_runtime.contracts import RunResult
class PortableTests(unittest.TestCase):
 def test_discovery_from_unrelated_repos_and_relocated_core(self):
  with tempfile.TemporaryDirectory() as t:
   r=Path(t);data=r/'private';(data/'workspace').mkdir(parents=True)
   for n in ['DEFAULTS.md','PROFILE.md','ASSISTANT_PROFILE.md']:(data/'workspace'/n).write_text(n+' UNIQUE',encoding='utf8')
   locator=r/'host/instance.json'
   with patch.dict(os.environ,{'PERSONAL_AGENT_INSTANCE':str(locator)}):
    install(data,Path(__file__).resolve().parents[1]/'assistant');self.assertEqual(discover()['data_root'],str(data.resolve()))
    import shutil
    core=r/'different-host';core.mkdir();shutil.copy2(Path(__file__).resolve().parents[1]/'assistant/instance.py',core/'instance.py')
    for name in ['repo-a','repo-b']:
     cwd=r/name;cwd.mkdir()
     code="import sys;sys.path.insert(0,"+repr(str(core))+");from instance import discover,context,read_property;i=discover(True);print(i['data_root']);print(context(i['data_root']))"
     p=subprocess.run([sys.executable,'-X','utf8','-c',code],cwd=cwd,capture_output=True,text=True,encoding='utf8',check=True)
     self.assertIn(str(data.resolve()),p.stdout);self.assertIn('PROFILE.md UNIQUE',p.stdout)
    with self.assertRaises(ValueError):
     other=r/'other';(other/'workspace').mkdir(parents=True)
     for n in ['DEFAULTS.md','PROFILE.md','ASSISTANT_PROFILE.md']:(other/'workspace'/n).write_text('other')
     install(other,r)
 def test_indexed_profile_keeps_direction_and_exact_live_property_available(self):
  import dialogue
  with tempfile.TemporaryDirectory() as t:
   r=Path(t);(r/'workspace').mkdir();(r/'agent-runtime').mkdir()
   for n in ['DEFAULTS.md','ASSISTANT_PROFILE.md']:(r/'workspace'/n).write_text('stable '+n,encoding='utf8')
   p=r/'workspace/PROFILE.md';p.write_text('# User\nVersion dated 2026-12-12\n\n## 助手的主要协作方向\nPrimary interest and plain speaking.\n\n## 已确认持仓\nHoldings 123456 units.\n',encoding='utf8')
   (r/'agent-runtime/dialogue.json').write_text(json.dumps({'version':1,'enabled':True,'profile_delivery':'indexed'}))
   brief=dialogue.context_for_session(r,{'key':'owner-default'})
   self.assertIn('Primary interest',brief);self.assertIn('已确认持仓',brief);self.assertNotIn('123456 units',brief)
   exact=read_property(r,'profile','已确认持仓');self.assertIn('123456 units',exact['text']);self.assertNotIn('Primary interest',exact['text'])
   self.assertIn('123456 units',dialogue.context_for_session(r,{'key':'guance-monitor'}))
   p.write_text(p.read_text(encoding='utf8').replace('123456','654321'),encoding='utf8')
   updated=read_property(r,'profile','已确认持仓');self.assertIn('654321 units',updated['text']);self.assertNotEqual(exact['sha256'],updated['sha256'])
   self.assertIn(updated['sha256'],dialogue.context_for_session(r,{'key':'owner-default'}))
   with self.assertRaises(ValueError):read_property(r,'../credentials')
   with self.assertRaises(ValueError):read_property(r,'profile','missing')

 def test_harness_switch_preserves_logical_id_history_and_each_native_mapping(self):
  with tempfile.TemporaryDirectory() as t:
   r=Path(t);a=r/'a';b=r/'b';a.mkdir();b.mkdir();store=RuntimeStore(r/'state');seen=[]
   class Harness:
    capabilities={'resume':True}
    def __init__(self,provider):self.provider=provider
    def run(self,req,emit,cancel):
     seen.append((self.provider,req));native=req.native_session_id or self.provider+'-native'
     return RunResult(native,'ANSWER '+req.prompt,'completed')
   reg=ProviderRegistry();reg.register('one',lambda:Harness('one'));reg.register('two',lambda:Harness('two'))
   props=['PERSONA_A'];service=RuntimeService(store,reg,context_loader=lambda:props[0]);service.start()
   def turn(text,provider,cwd):
    job=service.chat({'key':'owner-default','prompt':text,'provider':provider,'model':'test','cwd':str(cwd)})
    end=time.monotonic()+5
    while time.monotonic()<end:
     value=store.job(job['id'])
     if value['status'] not in ('queued','running'):self.assertEqual(value['status'],'completed');return value
     time.sleep(.01)
    self.fail('timeout')
   try:
    one=turn('remember ALPHA','one',a);props[0]='PERSONA_B';two=turn('recall it','two',b)
    self.assertEqual(one['session_id'],two['session_id']);self.assertIsNone(seen[1][1].native_session_id)
    self.assertIn('PERSONA_B',seen[1][1].config['instructions']);self.assertIn('ALPHA',seen[1][1].config['instructions'])
    back=turn('continue','one',a);self.assertEqual(seen[2][1].native_session_id,'one-native');self.assertIn('recall it',seen[2][1].config['instructions'])
    self.assertEqual(len(store.history(one['session_id'])),3);self.assertEqual(back['session_id'],one['session_id'])
    with self.assertRaises(ValueError):service.chat({'key':'owner-default','prompt':'bad','provider':'missing'})
    self.assertEqual(store.session(key='owner-default')['provider'],'one')
    import sqlite3
    with closing(sqlite3.connect(store.directory/'channel-state.sqlite')) as db:
     db.execute('CREATE TABLE state(key TEXT PRIMARY KEY,value TEXT)');db.execute("INSERT INTO state VALUES ('active','shared-selection')");db.commit()
    selected=service.chat({'prompt':'use active','provider':'two','model':'test','cwd':str(b)})
    self.assertEqual(store.session(selected['session_id'])['key'],'shared-selection')
    with store.connect() as db:self.assertEqual(db.execute('SELECT count(*) FROM harness_bindings').fetchone()[0],2)
   finally:service.close()
   reopened=RuntimeStore(r/'state');self.assertEqual(len(reopened.history(one['session_id'])),3);self.assertEqual(reopened.session(key='owner-default')['id'],one['session_id'])
if __name__=='__main__':unittest.main()
