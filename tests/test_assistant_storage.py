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
  with tempfile.TemporaryDirectory() as t,patch.object(prepare_workspace,'WORKSPACE',Path(t)/'workspace'):
   workspace=Path(t)/'workspace';workspace.mkdir()
   (workspace/'PROFILE.md').write_text('private profile')
   (workspace/'ASSISTANT_PROFILE.md').write_text('my private persona')
   prepare_workspace.prepare();prepare_workspace.prepare()
   self.assertEqual((workspace/'ASSISTANT_PROFILE.md').read_text(),'my private persona')
   self.assertEqual((workspace/'PROFILE.md').read_text(),'private profile')
   self.assertTrue((workspace/'strategy-ideas').is_dir())
 def test_clean_install_default_assembly_uses_local_paths_and_preserves_custom_files(self):
  import json,dialogue
  from instance import context
  with tempfile.TemporaryDirectory() as t:
   for name in ('machine-a','machine-b'):
    root=Path(t)/name
    prepare_workspace.prepare(root)
    settings=json.loads((root/'agent-runtime/settings.json').read_text(encoding='utf8'))
    self.assertEqual(settings['cwd'],str(root.resolve()/'workspace'))
    self.assertEqual(settings['model'],'gpt-6.2-sol')
    config=dialogue.configure(root,{'key':'owner-default'}, {'instructions':context(root)})
    self.assertTrue(config['continue_goals'])
    self.assertEqual(config['provider_options']['model_instructions_file'],str(root/'dialogue/conversation-base.md'))
    self.assertIn('助手角色',config['instructions']);self.assertIn('用户背景',config['instructions'])
    private=root/'dialogue/conversation-base.md';private.write_text('my custom base')
    disabled=root/'agent-runtime/dialogue.json';disabled.write_text('{"version":1,"enabled":false}')
    prepare_workspace.prepare(root)
    self.assertEqual(private.read_text(),'my custom base');self.assertEqual(dialogue.load(root),{})
 def test_private_properties_survive_update_and_both_session_modes(self):
  import dialogue,instance
  with tempfile.TemporaryDirectory() as t:
   root=Path(t);w=root/'workspace'
   prepare_workspace.prepare(root)
   fresh=instance.context(root)
   for value in ('恋恋','主人','巫女'):
    self.assertNotIn(value,fresh+(root/'dialogue/examples.md').read_text('utf8')+(root/'dialogue/conversation-base.md').read_text('utf8'))
   records={'PROFILE.md':'## 助手的主要协作方向\nLOCAL_ONLY\n## 资金与持仓快照\nPRIVATE_DETAIL',
            'DEFAULTS.md':'LOCAL_RULE','ASSISTANT_PROFILE.md':'LOCAL_PERSONA'}
   for name,value in records.items():(w/name).write_bytes(value.encode())
   prepare_workspace.prepare(root)
   for name,value in records.items():self.assertEqual((w/name).read_bytes(),value.encode())
   for key in ('owner-default','guance-monitor'):
    text=dialogue.context_for_session(root,{'key':key})
    for value in ('LOCAL_ONLY','LOCAL_PERSONA','LOCAL_RULE',instance.SHARED_RULES):
     self.assertIn(value,text)
    self.assertEqual('PRIVATE_DETAIL' in text,key=='guance-monitor')
 def test_installer_bootstraps_missing_instance_without_host_skill_or_private_data(self):
  import json,os,subprocess
  with tempfile.TemporaryDirectory() as t:
   root=Path(t)/'clean-instance';locator=Path(t)/'host/instance.json'
   env={**os.environ,'PERSONAL_AGENT_INSTANCE':str(locator),'CODEX_HOME':str(Path(t)/'empty-codex')}
   proc=subprocess.run([sys.executable,str(prepare_workspace.REPO/'assistant/install_instance.py'),'--data-root',str(root),'--code-root',str(prepare_workspace.REPO/'assistant')],env=env,capture_output=True,text=True,encoding='utf8')
   self.assertEqual(proc.returncode,0,proc.stderr)
   self.assertEqual(json.loads(locator.read_text())['data_root'],str(root.resolve()))
   self.assertEqual(json.loads((root/'agent-runtime/skills.json').read_text()),{'skills':[]})
   self.assertTrue((locator.parent/'client/personal_agent.py').is_file())
   self.assertFalse((root/'agent-runtime/runtime.sqlite').exists())
   self.assertFalse((root/'agent-runtime/token').exists())
if __name__=='__main__':unittest.main()
