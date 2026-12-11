import importlib.util,unittest,tempfile,json,sys
import ssl,socket
from urllib.error import URLError
from pathlib import Path
from unittest.mock import patch
from contextlib import closing
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'assistant'))
spec=importlib.util.spec_from_file_location('bridge',Path(__file__).resolve().parents[1]/'assistant/text_bridge.py');b=importlib.util.module_from_spec(spec);spec.loader.exec_module(b)
class BridgeTests(unittest.TestCase):
 def test_wrapped_transport_cause_is_recorded_and_redacted(self):
  with tempfile.TemporaryDirectory() as t,patch.object(b,'STATE',Path(t)),patch.object(b,'STATUS',Path(t)/'status.json'),patch.object(b,'POLL_HEALTH',{'last_success_at':123,'consecutive_errors':0,'last_error':None}):
   detail=b.transport_failure(URLError(ssl.SSLError('TLS reset secret-token owner-id')),{'token':'secret-token','userId':'owner-id'})
   saved=json.loads((Path(t)/'status.json').read_text(encoding='utf8'))
   self.assertEqual(detail['category'],'tls');self.assertEqual(saved['poll_health']['consecutive_errors'],1)
   self.assertEqual(saved['poll_health']['last_success_at'],123)
   self.assertIn('TLS reset',saved['error_reason']);self.assertNotIn('secret-token',(Path(t)/'transport.log').read_text())
   self.assertNotIn('owner-id',(Path(t)/'transport.log').read_text())
 def test_wrapped_connect_timeout_remains_transport_error(self):
  with tempfile.TemporaryDirectory() as t,patch.object(b,'STATE',Path(t)),patch.object(b,'STATUS',Path(t)/'status.json'),patch.object(b,'POLL_HEALTH',{'last_success_at':None,'consecutive_errors':0,'last_error':None}):
   detail=b.transport_failure(URLError(TimeoutError('TLS handshake timed out')),{'token':'secret','userId':'owner'})
   self.assertEqual(detail['category'],'timeout');self.assertEqual(json.loads((Path(t)/'status.json').read_text())['phase'],'channel_error')
 def test_cursor_inbox_dedup_and_owner_filter(self):
  with tempfile.TemporaryDirectory() as t,patch.object(b,'DB',Path(t)/'db'):
   db=b.connect();m=dict(message_id='1',from_user_id='owner',message_type=1,item_list=[dict(type=1,text_item=dict(text='你好'))],context_token='test-context')
   r=dict(get_updates_buf='next',msgs=[m,dict(m,message_id='foreign',from_user_id='other')]);b.ingest(db,r,'owner');b.ingest(db,r,'owner')
   self.assertEqual(db.execute('SELECT count(*) FROM inbox').fetchone()[0],1);self.assertEqual(db.execute('SELECT value FROM meta').fetchone()[0],'next');self.assertEqual(b.text_of(m),'你好');db.close()
 def test_uncertain_send_persists_reply_and_never_requeues(self):
  with tempfile.TemporaryDirectory() as t,patch.object(b,'DB',Path(t)/'db'),patch.object(b,'STATUS',Path(t)/'status.json'):
   db=b.connect();m=dict(message_id='1',from_user_id='owner',message_type=1,context_token='test',item_list=[dict(type=1,text_item=dict(text='你好'))]);b.ingest(db,dict(msgs=[m]),'owner');row=db.execute('SELECT * FROM inbox').fetchone()
   with patch.object(b,'generate',return_value='受控回复'),patch.object(b,'send',side_effect=TimeoutError):b.process(db,dict(userId='owner'),row)
   row=db.execute('SELECT * FROM inbox').fetchone();self.assertEqual(row['status'],'send_unknown');self.assertEqual(row['reply'],'受控回复');self.assertTrue(row['client_id']);self.assertIsNone(db.execute("SELECT * FROM inbox WHERE status='pending'").fetchone());db.close()
 def test_model_failure_is_visible_and_preserved(self):
  with tempfile.TemporaryDirectory() as t,patch.object(b,'DB',Path(t)/'db'),patch.object(b,'STATUS',Path(t)/'status.json'):
   with closing(b.connect()) as db:
    m=dict(message_id='1',from_user_id='owner',message_type=1,context_token='test',item_list=[]);b.ingest(db,dict(msgs=[m]),'owner')
    with patch.object(b,'generate',side_effect=TimeoutError),patch.object(b,'send',return_value={'ret':0}),patch.object(b.shared_history,'record'):b.process(db,dict(userId='owner'),db.execute('SELECT * FROM inbox').fetchone())
    row=db.execute('SELECT * FROM inbox').fetchone();self.assertEqual(row['error'],'TimeoutError');self.assertIn('没能回复',row['reply']);self.assertNotIn('收到',row['reply']);self.assertFalse(json.loads((Path(t)/'status.json').read_text())['model_succeeded'])
if __name__=='__main__':unittest.main()
