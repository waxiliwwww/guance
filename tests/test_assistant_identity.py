import sys,tempfile,unittest,json
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'assistant'))
import identity
class IdentityTests(unittest.TestCase):
 def test_private_profiles_change_without_replacing_other_profile(self):
  with tempfile.TemporaryDirectory() as folder,patch.object(identity,'WORKSPACE',Path(folder)):
   root=Path(folder);(root/'PROFILE.md').write_text('investment priority',encoding='utf8');(root/'ASSISTANT_PROFILE.md').write_text('gentle persona',encoding='utf8')
   first=identity.instructions();self.assertIn('investment priority',first);self.assertIn('gentle persona',first)
   (root/'DEFAULTS.md').write_text('stable owner-default conversation',encoding='utf8')
   self.assertIn('stable owner-default conversation',identity.instructions())
   (root/'ASSISTANT_PROFILE.md').write_text('updated persona',encoding='utf8');second=identity.instructions()
   self.assertNotIn('gentle persona',second);self.assertIn('updated persona',second);self.assertIn('investment priority',second)
 def test_skill_config_uses_actual_entry_and_missing_entry_is_visible(self):
  with tempfile.TemporaryDirectory() as folder,patch.object(identity,'DATA',Path(folder)):
   root=Path(folder);(root/'agent-runtime').mkdir();entry=root/'SKILL.md';entry.write_text('workflow',encoding='utf8')
   config=root/'agent-runtime/skills.json';config.write_text(json.dumps({'skills':[{'name':'guide','path':str(entry)}]}),encoding='utf8')
   self.assertEqual(identity.skills(),[{'name':'guide','path':str(entry.resolve())}])
   entry.unlink()
   with self.assertRaises(ValueError):identity.skills()
   config.write_text(json.dumps({'skills':[{'name':'guide','path':str(entry),'enabled':False}]}),encoding='utf8');self.assertEqual(identity.skills(),[])
if __name__=='__main__':unittest.main()
