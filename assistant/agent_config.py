"""Provider/model/workspace choices are data, independent of chat channels."""
import json
from paths import DATA,WORKSPACE
def defaults():
 result={'provider':'codex','model':'gpt-6.1-sol','cwd':str(WORKSPACE)}
 path=DATA/'agent-runtime'/'settings.json'
 if path.exists():
  value=json.loads(path.read_text(encoding='utf8'))
  for key in result:
   if key in value:result[key]=value[key]
 return result
