import sys,sqlite3,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'assistant'))
import shared_history,prepare_workspace
class StorageTests(unittest.TestCase):
 def test_channels_share_durable_deduplicated_history(self):
  with tempfile.TemporaryDirectory() as t,patch.object(shared_history,'DB',Path(t)/'conversation.sqlite'):
   shared_history.record('weixin','1','微信问','微信答',1)
   shared_history.record('qq','1','QQ问','QQ答',2)
   shared_history.record('qq','1','重复','重复',3)
   rows=shared_history.recent()
   self.assertEqual([x['channel'] for x in rows],['weixin','weixin','qq','qq'])
   self.assertEqual(rows[-1]['text'],'QQ答')
 def test_workspace_refresh_preserves_profile_and_notes(self):
  with tempfile.TemporaryDirectory() as t,patch.object(prepare_workspace,'WORKSPACE',Path(t)):
   (Path(t)/'PROFILE.md').write_text('private profile')
   (Path(t)/'ASSISTANT_PROFILE.md').write_text('my private persona')
   prepare_workspace.prepare();prepare_workspace.prepare()
   self.assertEqual((Path(t)/'ASSISTANT_PROFILE.md').read_text(),'my private persona')
   self.assertEqual((Path(t)/'PROFILE.md').read_text(),'private profile')
   self.assertTrue((Path(t)/'strategy-ideas').is_dir())
if __name__=='__main__':unittest.main()
