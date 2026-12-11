"""Native account reuse with per-call Guance MCP and private, unique run files."""
import json,os,shutil,subprocess,sys,uuid
from paths import REPO,DATA,WORKSPACE
READ_TOOLS=['get_quote','get_chart','get_interval_statistics','get_market_context','get_market_overview','get_benchmarks','get_watchlist','get_watchlist_movements','get_workbench','get_saved_revision','get_research','get_research_capabilities','get_research_job_capabilities','get_research_jobs','get_strategy_pool','get_profile_research','get_chat_history','get_assistant_status']
CHAT_TOOLS=READ_TOOLS+['search_instruments','manage_watchlist','manage_group','manage_price_alert','save_chart_annotation','set_dashboard_view','reset_dashboard_view','save_analysis','save_tracking_plan','control_tracking_plan','configure_monitoring','refresh_monitoring','plan_research_job','get_research_data_refresh','refresh_research_data','submit_research_job','resume_research_job','export_research_job','configure_assistant_monitoring','request_assistant_check','save_personal_note']
def command(prompt,out,schema=None,read_only=False):
 exe=shutil.which('codex')
 if not exe:raise RuntimeError('Native Codex not found')
 args=[exe,'exec','--skip-git-repo-check','--sandbox','workspace-write','--ephemeral','--model','gpt-6.1-sol','--output-last-message',str(out)]
 config={'mcp_servers.guance.command':sys.executable,'mcp_servers.guance.args':[str(REPO/'assistant'/'mcp_tools.py')],
         'mcp_servers.guance.enabled_tools':READ_TOOLS if read_only else CHAT_TOOLS,
         'mcp_servers.guance.default_tools_approval_mode':'approve',
         'mcp_servers.guance.startup_timeout_sec':30,'mcp_servers.guance.tool_timeout_sec':90,'web_search':'live'}
 for key,value in config.items():args+=['-c',key+'='+json.dumps(value,ensure_ascii=False)]
 if schema:args+=['--output-schema',str(schema)]
 return args+[prompt]
def run(prompt,schema=None,read_only=False):
 folder=DATA/'model-runs'/uuid.uuid4().hex;folder.mkdir(parents=True)
 out=folder/'reply.txt'
 env={k:v for k,v in os.environ.items() if not k.startswith('CODEX_') or k=='CODEX_HOME'}
 # The repository venv is also the interpreter the model's shell sees.
 env['PATH']=str(__import__('pathlib').Path(sys.executable).parent)+os.pathsep+env.get('PATH','')
 with (folder/'run.log').open('w',encoding='utf8') as log:
  child=subprocess.Popen(command(prompt,out,schema,read_only),cwd=WORKSPACE,env=env,stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
  try:code=child.wait(timeout=240)
  except subprocess.TimeoutExpired:
   if os.name=='nt':subprocess.run(['taskkill','/PID',str(child.pid),'/T','/F'],capture_output=True)
   else:child.terminate()
   child.wait(timeout=10);raise TimeoutError('Native model timeout')
 if code or not out.exists():raise RuntimeError('Native model failed; run '+folder.name)
 text=out.read_text(encoding='utf8').strip()
 if not text:raise RuntimeError('Empty model reply')
 return text
