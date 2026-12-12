from contextlib import closing
"""Authenticated loopback API for reusable native agent sessions and jobs."""
import argparse,json,secrets,sys
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import urlparse,parse_qs

def load_token(directory):
    path=Path(directory)/'token';path.parent.mkdir(parents=True,exist_ok=True)
    if not path.exists():
        try:
            with path.open('x',encoding='utf8') as f:f.write(secrets.token_urlsafe(32))
        except FileExistsError:pass
    value=path.read_text(encoding='utf8').strip()
    if len(value)<32:raise ValueError('运行服务凭据无效')
    return value

def make_server(service,token,port=18882):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def reply(self,value,code=200):
            data=json.dumps(value,ensure_ascii=False).encode()
            self.send_response(code);self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Content-Length',str(len(data)))
            self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.end_headers();self.wfile.write(data)
        def authorized(self):
            host=self.headers.get('Host')
            if host not in (f'127.0.0.1:{self.server.server_port}',f'localhost:{self.server.server_port}'):return False
            auth=self.headers.get('Authorization','')
            return secrets.compare_digest(auth.encode(),('Bearer '+token).encode())
        def do_GET(self):
            path=urlparse(self.path).path;q=parse_qs(urlparse(self.path).query)
            if path=='/health':return self.reply({'app_id':'guance.agent-runtime','alive':True})
            if not self.authorized():return self.reply({'error':'需要本机运行服务凭据'},403)
            try:
                if path=='/status':return self.reply(service.status())
                if path=='/goals':return self.reply({'goals':service.store.goals()})
                if path=='/active':
                    return self.reply({'key':service.active_key()})
                if path=='/context':
                    key=q.get('key',[service.active_key()])[0];session=service.store.session(key=key) or {'key':key}
                    properties=service.session_context_loader(session) if service.session_context_loader else service.context_loader() if service.context_loader else ''
                    config={'instructions':properties, 'skills':service.skills_loader() if service.skills_loader else []}
                    if service.config_transform:config=service.config_transform(session,config)
                    if session.get('id'):
                        from .session_tools import bind_session
                        config=bind_session(config,session['id'])
                    base=config.get('provider_options',{}).get('model_instructions_file')
                    return self.reply({**config,'session_id':session.get('id'),'base_instructions':Path(base).read_text(encoding='utf-8-sig') if base else None})
                if path=='/properties':
                    from instance import read_property
                    return self.reply(read_property(service.store.directory.parent,q.get('document',['profile'])[0],q.get('section',[''])[0]))
                if path=='/history':
                    rows=service.store.history(q['session_id'][0],q.get('after',['0'])[0])
                    return self.reply({'turns':rows,'cursor':rows[-1]['cursor'] if rows else int(q.get('after',['0'])[0])})
                if path=='/transcript':
                    return self.reply(service.store.transcript(q['session_id'][0],q.get('after',['0'])[0],q.get('limit',['100'])[0],q.get('query',[''])[0],q.get('before',[None])[0],q.get('latest',['0'])[0]=='1',q.get('job_id',[None])[0]))
                if path=='/sessions':
                    if 'key' in q:return self.reply({'session':service.store.session(key=q['key'][0])})
                    if 'id' in q:return self.reply({'session':service.store.session(q['id'][0])})
                    return self.reply({'sessions':service.store.sessions()})
                if path=='/jobs':
                    if 'id' in q:return self.reply({'job':service.store.job(q['id'][0])})
                    return self.reply({'jobs':service.store.jobs(q.get('session_id',[None])[0])})
                if path=='/checkpoints':
                    if 'job_id' not in q:raise ValueError('job_id is required')
                    after=int(q.get('after',['0'])[0]);events=service.store.events(q['job_id'][0],after,kind='checkpoint')
                    return self.reply({'events':events,'cursor':events[-1]['id'] if events else after})
                if path=='/events':
                    after=int(q.get('after',['0'])[0]);events=service.store.events(q.get('job_id',[None])[0],after)
                    return self.reply({'events':events,'cursor':events[-1]['id'] if events else after})
                return self.reply({'error':'接口不存在'},404)
            except (ValueError,TypeError) as exc:self.reply({'error':str(exc)},400)
        def do_POST(self):
            if not self.authorized():return self.reply({'error':'需要本机运行服务凭据'},403)
            origin=self.headers.get('Origin')
            if origin and origin not in (f'http://127.0.0.1:{self.server.server_port}',f'http://localhost:{self.server.server_port}'):return self.reply({'error':'不允许跨站调用'},403)
            try:
                length=int(self.headers.get('Content-Length','0'))
                if not 0<length<=1000000:raise ValueError('请求大小无效')
                data=json.loads(self.rfile.read(length))
                if not isinstance(data,dict):raise ValueError('请求须为对象')
                path=urlparse(self.path).path
                if path=='/sessions':result={'session':service.create_session(data)}
                elif path=='/chat':result={'job':service.chat(data)}
                elif path=='/maintenance/drain':result=service.drain(True)
                elif path=='/maintenance/resume':result=service.drain(False)
                elif path=='/sessions/update':
                    if set(data)-{'id','model','config'}:raise ValueError('仅可更新model/config；更换provider/cwd请新建会话')
                    result={'session':service.store.update_session(data.get('id'),data.get('model'),data.get('config'))}
                elif path=='/jobs':result={'job':service.submit(data)}
                elif path=='/jobs/steer':result={'steer':service.steer(data)}
                elif path=='/jobs/cancel':result={'job':service.cancel(data.get('id'))}
                else:return self.reply({'error':'接口不存在'},404)
                self.reply(result)
            except (ValueError,TypeError,KeyError) as exc:self.reply({'error':str(exc)},400)
            except Exception:self.reply({'error':'运行服务操作失败；请检查本机记录'},500)
    return ThreadingHTTPServer(('127.0.0.1',port),Handler)

def main():
    from .store import RuntimeStore
    from .service import RuntimeService,ProviderRegistry
    from .codex_appserver import CodexAppServerAdapter
    from .codex_cli import CodexCliAdapter
    from paths import DATA
    from instance import context
    import identity
    import dialogue
    import presets
    parser=argparse.ArgumentParser();parser.add_argument('--port',type=int,default=18882);parser.add_argument('--workers',type=int,default=2)
    parser.add_argument('--data-dir',type=Path,default=DATA/'agent-runtime');args=parser.parse_args()
    from prepare_workspace import prepare
    prepare(args.data_dir.parent)
    store=RuntimeStore(args.data_dir);registry=ProviderRegistry();registry.register('codex',CodexAppServerAdapter)
    registry.register('codex-cli',CodexCliAdapter)
    plugins=args.data_dir/'harnesses.json'
    if plugins.exists():
        import importlib
        for provider,spec in json.loads(plugins.read_text(encoding='utf8')).items():
            module,name=spec['factory'].rsplit(':',1)
            registry.register(provider,getattr(importlib.import_module(module),name))
    service=RuntimeService(store,registry,args.workers,context_loader=lambda:context(args.data_dir.parent),skills_loader=identity.skills,config_transform=lambda session,config:dialogue.configure(args.data_dir.parent,session,presets.with_session_context(session,config)),session_context_loader=lambda session:dialogue.context_for_session(args.data_dir.parent,session));server=make_server(service,load_token(args.data_dir),args.port)
    # Bind succeeds before recovery: a second server cannot interrupt active jobs.
    service.start()
    try:server.serve_forever(poll_interval=.25)
    except KeyboardInterrupt:pass
    finally:server.server_close();service.close()

if __name__=='__main__':
    if not __package__:
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]));__package__='agent_runtime'
    main()
