"""Opt-in logical-session binding for portable tool-server command arguments."""
import re

def bind_session(config,session_id):
    result=dict(config);servers={}
    for name,value in (config.get('tool_servers') or {}).items():
        server=dict(value);flag=server.pop('logical_session_arg',None)
        if flag is not None:
            if not isinstance(flag,str) or not re.fullmatch(r'--[A-Za-z][A-Za-z0-9-]{0,63}',flag):raise ValueError('Invalid logical session argument')
            args=server.get('args',[])
            if not isinstance(args,list) or any(not isinstance(a,str) for a in args):raise ValueError('Tool server arguments must be strings')
            filtered=[];index=0
            while index<len(args):
                value=args[index]
                if value==flag:
                    if index+1==len(args) or args[index+1].startswith('--'):raise ValueError('Existing logical session argument has no value')
                    index+=2;continue
                if not value.startswith(flag+'='):filtered.append(value)
                index+=1
            server['args']=filtered+[flag,session_id]
        servers[name]=server
    if 'tool_servers' in config:result['tool_servers']=servers
    return result
