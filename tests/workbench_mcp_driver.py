import asyncio,json,sys
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client
async def run():
 payload=json.loads(sys.argv[1]);out=[]
 async with stdio_client(StdioServerParameters(command=sys.executable,args=['-m','etfmonitor.mcp_server','--backend-port','18766'])) as streams:
  async with ClientSession(*streams) as session:
   await session.initialize()
   for name,args in payload:
    r=await session.call_tool(name,args)
    if r.is_error:raise AssertionError((name,str(r)))
    blocks=[json.loads(c.text) for c in r.content if c.type=='text'];out.append(blocks[0] if len(blocks)==1 else blocks)
 print(json.dumps(out,ensure_ascii=True))
asyncio.run(run())
