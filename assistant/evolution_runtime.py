"""Restricted evaluation lane; never inherits an owner's tools or live persona."""
import os,tomllib
from pathlib import Path

def is_evaluation(session,config):
    return session.get('key','').startswith('evolution-') and config.get('evolution_evaluation') is True

def configure(config):
    options=dict(config.get('provider_options') or {})
    for key in ('permission_profile','sandbox_mode'):options.pop(key,None)
    for feature in ('shell_tool','unified_exec','apps','browser_use','computer_use','multi_agent','multi_agent_v2','goals','skill_search','code_mode_host'):
        options['features.'+feature]=False
    if config.get('evolution_task_fixture') is True:
        options['features.shell_tool']=True;options['features.unified_exec']=True
    options['project_doc_max_bytes']=0
    path=Path(os.environ.get('CODEX_HOME',str(Path.home()/'.codex')))/'config.toml'
    if path.exists():
        with path.open('rb') as f:host=tomllib.load(f)
        for name in host.get('mcp_servers',{}):options['mcp_servers.'+name+'.enabled']=False
    return {'instructions':config.get('instructions',''),'tool_servers':{},'skills':[],'archive_on_completion':True,
            'web_search':False,'continue_goals':False,'provider_options':options,
            'goal_run_limits':config['goal_run_limits']}
