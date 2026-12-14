"""Interim results use the durable owner outbox; uncertain sends do not repeat."""
import sys,tempfile,unittest,os
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'assistant'))
import personal_updates,notifications,shared_history
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client

class UpdateTests(unittest.TestCase):
 def test_once_history_and_different_content_rejected(self):
  with tempfile.TemporaryDirectory() as t:
   root=Path(t)
   with patch.object(notifications,'DB',root/'delivery.sqlite'),patch.object(shared_history,'DB',root/'history.sqlite'),patch.object(notifications,'send_qq') as send:
    one=personal_updates.send_update('qq','有一个影响结论的新结果。','proof-1','conclusion')
    two=personal_updates.send_update('qq','有一个影响结论的新结果。','proof-1','conclusion')
    self.assertEqual(one['delivery'][0]['status'],'sent');self.assertTrue(two['delivery'][0]['reused']);send.assert_called_once()
    self.assertEqual(shared_history.recent()[-1]['channel'],'qq')
    with self.assertRaises(ValueError):personal_updates.send_update('qq','改过的正文','proof-1','conclusion')
    send.assert_called_once()

 def test_unknown_send_does_not_repeat_and_cannot_target_another_recipient(self):
  with tempfile.TemporaryDirectory() as t,patch.object(notifications,'DB',Path(t)/'delivery.sqlite'),patch.object(notifications,'send_weixin',side_effect=TimeoutError) as send:
   first=personal_updates.send_update('weixin','已核实的可用结论','proof-2','conclusion')
   second=personal_updates.send_update('weixin','已核实的可用结论','proof-2','conclusion')
   self.assertEqual(first['delivery'][0]['status'],'send_unknown');self.assertTrue(second['delivery'][0]['reused']);send.assert_called_once()
   with self.assertRaises(ValueError):personal_updates.send_update('somebody_else','text','proof-3','conclusion')

 def test_progress_and_self_solvable_gaps_do_not_send(self):
  with patch.object(notifications,'deliver') as send:
   for kind in ('progress','blocked','decision'):
    with self.assertRaises(ValueError):personal_updates.send_update('qq','还缺行情和验证','gap',kind)
   with self.assertRaises(TypeError):personal_updates.send_update('qq','旧接口未声明通知用途','old')
   send.assert_not_called()

 def test_inflight_update_cannot_mirror_the_other_inbox(self):
  import runtime_client
  active={'status':'running','idempotency_key':'weixin:inbox-id'}
  with patch.object(runtime_client,'jobs',return_value=[active]),patch.object(notifications,'deliver',return_value=[]) as send:
   with self.assertRaises(ValueError):personal_updates.send_update('qq','结论','same-task','conclusion',session_id='shared')
   send.assert_not_called()
   personal_updates.send_update('weixin','结论','same-task','conclusion',session_id='shared')
   send.assert_called_once_with('agent-update:same-task','结论',('weixin',),history_channel='weixin')

 def test_real_owner_decision_can_notify(self):
  with tempfile.TemporaryDirectory() as t,patch.object(notifications,'DB',Path(t)/'delivery.sqlite'),patch.object(shared_history,'DB',Path(t)/'history.sqlite'),patch.object(notifications,'send_qq') as send:
   result=personal_updates.send_update('qq','这个数据源需要你登录后才能继续。','owner-decision','blocked',True)
   self.assertEqual(result['delivery'][0]['status'],'sent');send.assert_called_once()

class UpdateMCPTests(unittest.IsolatedAsyncioTestCase):
 async def test_real_tool_rejects_process_updates_without_sending(self):
  with tempfile.TemporaryDirectory() as t:
   env={**os.environ,'PERSONAL_AGENT_DATA_DIR':t,'PYTHONIOENCODING':'utf-8'}
   params=StdioServerParameters(command=sys.executable,args=[str(Path(__file__).resolve().parents[1]/'assistant/assistant_tools.py')],env=env)
   async with stdio_client(params) as streams:
    async with ClientSession(*streams) as client:
     await client.initialize();listing=await client.list_tools()
     schema=next(x for x in listing.tools if x.name=='send_update').input_schema
     self.assertIn('kind',schema['required'])
     for extra in ({'kind':'progress'},{'kind':'blocked','requires_user':False},{}):
      result=await client.call_tool('send_update',{'channel':'qq','text':'还差数据，不能证明','request_id':'do-not-send',**extra})
      self.assertTrue(result.is_error)
   self.assertFalse((Path(t)/'monitor-state/delivery.sqlite').exists())
