"""Tool bundles independent of model and harness."""
import sys
import identity
from pathlib import Path
from paths import REPO
READ_TOOLS=['get_quote','get_chart','get_interval_statistics','get_market_context','get_market_overview','get_benchmarks','get_watchlist','get_watchlist_movements','get_workbench','get_saved_revision','get_research','get_research_capabilities','get_research_job_capabilities','get_research_jobs','get_strategy_pool','get_profile_research','get_chat_history','get_assistant_status']
CHAT_TOOLS=READ_TOOLS+['get_decision_review','search_instruments','manage_watchlist','manage_group','manage_price_alert','save_chart_annotation','set_dashboard_view','reset_dashboard_view','save_analysis','save_tracking_plan','control_tracking_plan','configure_monitoring','refresh_monitoring','plan_research_job','get_research_data_refresh','refresh_research_data','submit_research_job','resume_research_job','export_research_job','configure_assistant_monitoring','request_assistant_check','save_personal_note']

def personal_server():
 return {'command':sys.executable,'args':[str(REPO/'assistant'/'assistant_tools.py')],
         'logical_session_arg':'--session-id','allowed_tools':['send_file','send_update','get_agent_tasks','get_conversation_history','get_personal_context','plan_verification','run_verification','get_learning_state','record_task_lesson'],'approval':'preauthorized'}

def with_session_context(session,config):
 if session['key'].startswith('guance-monitor'):return config
 result=dict(config)
 if 'tool_servers' not in config:result['tool_servers']={'personal':personal_server()}
 else:
  servers=dict(config.get('tool_servers') or {});server=servers.get('personal')
  args=server.get('args',[]) if isinstance(server,dict) else []
  if args and isinstance(args[0],str) and Path(args[0]).is_absolute() and Path(args[0]).resolve()==(Path(__file__).parent/'assistant_tools.py').resolve():
   servers['personal']={**server,'logical_session_arg':'--session-id'}
  result['tool_servers']=servers
 return result
def config(read_only=False):
 servers={'guance':{'command':sys.executable,'args':[str(REPO/'assistant'/'mcp_tools.py')],
         'allowed_tools':READ_TOOLS if read_only else CHAT_TOOLS,'approval':'preauthorized'}}
 if not read_only:
  servers['personal']=personal_server()
 return {'tool_servers':servers,'web_search':True,'instructions':identity.instructions()+('' if read_only else '\n投资对话称主人，先用一两句讲清结论和关键条件。复盘先看 get_decision_review，分清模拟和实盘。比较走势或解释位置时优先配一张标明日期的真实局部图，用 send_file 的 illustration，只回原聊天。普通闲聊自然接话。'),'skills':identity.skills() if not read_only else []}
