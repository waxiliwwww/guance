import sys,tempfile,json,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'assistant'))
import qq_bridge as q
class Tests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.state=Path(self.tmp.name)
  self.patches=[patch.object(q,'STATE',self.state),patch.object(q.base,'DB',self.state/'db.sqlite'),patch.object(q,'status',lambda **kw:None)]
  for p in self.patches:p.start()
  self.db=q.base.connect()
 def tearDown(self):
  self.db.close()
  for p in reversed(self.patches):p.stop()
  self.tmp.cleanup()
 def event(self,who='owner',text='hi',identity='1',kind='C2C_MESSAGE_CREATE'):
  return {'t':kind,'d':{'id':identity,'content':text,'author':{'user_openid':who}}}
 def test_pairing_dedup_and_access(self):
  self.assertFalse(q.ingest(self.db,self.event()))
  self.assertTrue(q.ingest(self.db,self.event(text=q.pair_phrase())))
  self.assertFalse(q.ingest(self.db,self.event(who='other',identity='2')))
  self.assertFalse(q.ingest(self.db,self.event(kind='GROUP_AT_MESSAGE_CREATE')))
  q.ingest(self.db,self.event());self.assertEqual(self.db.execute('SELECT COUNT(*) FROM inbox').fetchone()[0],1)
 def test_delivery_ambiguous_not_success(self):
  q.ingest(self.db,self.event(text=q.pair_phrase()))
  with patch.object(q,'send',side_effect=TimeoutError):q.process(self.db,self.db.execute('SELECT * FROM inbox').fetchone())
  self.assertEqual(self.db.execute('SELECT status FROM inbox').fetchone()[0],'send_unknown')
 def test_model_and_shared_history(self):
  q.ingest(self.db,self.event(text=q.pair_phrase()))
  q.ingest(self.db,self.event(text='观策行情',identity='2'))
  with patch.object(q.base,'generate',return_value='测试回复') as gen,patch.object(q,'send',return_value={'id':'receipt'}),patch.object(q.shared_history,'record') as record:
   q.process(self.db,self.db.execute("SELECT * FROM inbox WHERE id='2'").fetchone())
   gen.assert_called_once();record.assert_called_once_with('qq','2','观策行情','测试回复')
  self.assertEqual(self.db.execute("SELECT status FROM inbox WHERE id='2'").fetchone()[0],'sent')
if __name__=='__main__':unittest.main()
