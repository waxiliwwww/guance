"""Interim results use the durable owner outbox; uncertain sends do not repeat."""
import sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'assistant'))
import personal_updates,notifications,shared_history

class UpdateTests(unittest.TestCase):
 def test_once_history_and_different_content_rejected(self):
  with tempfile.TemporaryDirectory() as t:
   root=Path(t)
   with patch.object(notifications,'DB',root/'delivery.sqlite'),patch.object(shared_history,'DB',root/'history.sqlite'),patch.object(notifications,'send_qq') as send:
    one=personal_updates.send_update('qq','有一个影响结论的新结果。','proof-1')
    two=personal_updates.send_update('qq','有一个影响结论的新结果。','proof-1')
    self.assertEqual(one['delivery'][0]['status'],'sent');self.assertTrue(two['delivery'][0]['reused']);send.assert_called_once()
    self.assertEqual(shared_history.recent()[-1]['channel'],'qq')
    with self.assertRaises(ValueError):personal_updates.send_update('qq','改过的正文','proof-1')
    send.assert_called_once()

 def test_unknown_send_does_not_repeat_and_cannot_target_another_recipient(self):
  with tempfile.TemporaryDirectory() as t,patch.object(notifications,'DB',Path(t)/'delivery.sqlite'),patch.object(notifications,'send_weixin',side_effect=TimeoutError) as send:
   first=personal_updates.send_update('weixin','阶段结果','proof-2')
   second=personal_updates.send_update('weixin','阶段结果','proof-2')
   self.assertEqual(first['delivery'][0]['status'],'send_unknown');self.assertTrue(second['delivery'][0]['reused']);send.assert_called_once()
   with self.assertRaises(ValueError):personal_updates.send_update('somebody_else','text','proof-3')
