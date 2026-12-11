"""Real stdio MCP property retrieval, with isolated on-disk personal data."""
import unittest,tempfile,sys,os,json
from pathlib import Path
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client
class PersonalPropertyMCPTests(unittest.IsolatedAsyncioTestCase):
 async def test_native_tool_reads_live_section_and_retains_the_single_source(self):
  with tempfile.TemporaryDirectory() as t:
   root=Path(t);(root/'workspace').mkdir();p=root/'workspace/PROFILE.md'
   p.write_text('# User\n## Snapshot\nDated 2026-12-12, value 123456\n## Preferences\nDo not copy this section',encoding='utf8')
   params=StdioServerParameters(command=sys.executable,args=[str(Path(__file__).resolve().parents[1]/'assistant/assistant_tools.py')],env={**os.environ,'PERSONAL_AGENT_DATA_DIR':str(root)})
   async with stdio_client(params) as streams:
    async with ClientSession(*streams) as session:
     await session.initialize();tools=await session.list_tools();self.assertIn('get_personal_context',[x.name for x in tools.tools])
     one=await session.call_tool('get_personal_context',{'document':'profile','section':'Snapshot'})
     self.assertFalse(one.is_error);text=''.join(x.text for x in one.content if hasattr(x,'text'));self.assertIn('123456',text);self.assertNotIn('Do not copy',text)
     p.write_text(p.read_text(encoding='utf8').replace('123456','654321'),encoding='utf8')
     two=await session.call_tool('get_personal_context',{'document':'profile','section':'Snapshot'})
     text=''.join(x.text for x in two.content if hasattr(x,'text'));self.assertIn('654321',text);self.assertNotIn('123456',text)
if __name__=='__main__':unittest.main()

