"""Loopback-only HTTP adapter. No dependencies or remote scripts in the UI."""
import argparse
import json
import secrets
import threading
import os
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse,parse_qs
from .market import TencentMarket,symbol_for,now_cn
from .daily import journal
from . import dashboard
from .notify import PushPlus
from .service import Monitor
from .storage import Store
from .instance import InstanceLock
from . import __version__

ROOT=Path(__file__).resolve().parent.parent

def make_server(monitor,port=18765):
    token=secrets.token_urlsafe(32)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def reply(self,value,status=200,ctype='application/json; charset=utf-8'):
            raw=value if isinstance(value,bytes) else json.dumps(value,ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header('Content-Type',ctype);self.send_header('Content-Length',str(len(raw)))
            self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
            try:
                self.end_headers();self.wfile.write(raw)
            except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError):
                # Navigation or tab closure can cancel an in-flight read.
                self.close_connection=True
        def host_allowed(self):
            return self.headers.get('Host') in (f'127.0.0.1:{self.server.server_port}',f'localhost:{self.server.server_port}')
        def do_GET(self):
            if not self.host_allowed():return self.reply({'error':'仅允许本机访问'},403)
            path=urlparse(self.path).path
            if path=='/api/fund-info':
                from .fund_info import lookup
                from .portfolio import forward_records
                code=parse_qs(urlparse(self.path).query).get('code',[''])[0]
                try:
                    info=lookup(monitor.store,code)
                except ValueError:
                    return self.reply({'error':'请输入ETF代码'},400)
                records,_=forward_records(monitor)
                candidates=[r['candidate_by_asset'][code] for r in records
                            if code in (r.get('candidate_by_asset') or {}) and
                            (r.get('status') or r.get('state'))=='awaiting_future_data']
                return self.reply(dict(info=info,candidates=candidates))
            if path=='/api/dashboard':return self.reply({**dashboard.snapshot(monitor),'csrf':token})
            if path=='/api/state':return self.reply({**monitor.state(),'csrf':token,'app_id':'local.etf.observer', 'source_root':str(ROOT),'data_dir':str(monitor.store.directory.resolve()),'pid':os.getpid()})
            if path=='/api/benchmarks/quotes':
                try:return self.reply(monitor.context.quotes())
                except Exception:return self.reply({'error':'指数报价连接失败'},502)
            if path=='/api/benchmarks':
                from .market import BENCHMARKS
                return self.reply([dict(code=c,name=n,kind='index') for c,n in BENCHMARKS.items()])
            if path=='/api/research/capabilities':return self.reply(monitor.research.capabilities())
            if path=='/api/research/profile':
                try:return self.reply(monitor.profile_research())
                except (OSError,ValueError,KeyError) as exc:return self.reply({'error':str(exc)},400)
            if path=='/api/research/jobs/capabilities':return self.reply(monitor.research.jobs.capabilities())
            if path=='/api/research/jobs/refresh':
                try:return self.reply(monitor.research.jobs.get_refresh(parse_qs(urlparse(self.path).query).get('id',[''])[0]))
                except (ValueError,OSError,KeyError) as exc:return self.reply({'error':str(exc)},400)
            if path in ('/api/research/jobs','/api/research/jobs/job','/api/research/jobs/export'):
                try:
                    job_id=parse_qs(urlparse(self.path).query).get('id',[''])[0]
                    if path=='/api/research/jobs':return self.reply(monitor.research.jobs.list())
                    return self.reply(monitor.research.jobs.export(job_id) if path.endswith('/export') else monitor.research.jobs.get(job_id))
                except (ValueError,OSError,KeyError) as exc:return self.reply({'error':str(exc)},400)
            if path=='/api/research/pool':
                query=parse_qs(urlparse(self.path).query)
                try:return self.reply(monitor.research.pool.get(query['id'][0]) if 'id' in query else monitor.research.pool.list())
                except ValueError as exc:return self.reply({'error':str(exc)},400)
            if path in ('/api/verdicts','/api/portfolio','/api/expenses'):
                from . import verdicts,portfolio,expenses
                return self.reply({'/api/verdicts':verdicts,'/api/portfolio':portfolio,'/api/expenses':expenses}[path].snapshot(monitor))
            if path=='/api/market-journal':
                day=parse_qs(urlparse(self.path).query).get('date',[now_cn().date().isoformat()])[0]
                try:return self.reply(journal(monitor.store,day))
                except ValueError as exc:return self.reply({'error':str(exc)},400)
            if path=='/api/market-context':return self.reply(monitor.context.get())
            if path=='/api/movements':return self.reply(monitor.movements.get())
            if path=='/api/workbench/revision':
                q=parse_qs(urlparse(self.path).query)
                try:return self.reply(monitor.workbench.revision(q.get('kind',[''])[0],q.get('id',[''])[0],int(q.get('revision',['0'])[0])))
                except (ValueError,TypeError) as e:return self.reply({'error':str(e)},400)
            if path=='/api/instrument-events':
                code=parse_qs(urlparse(self.path).query).get('code',[''])[0]
                try:symbol_for(code)
                except ValueError as exc:return self.reply({'error':str(exc)},400)
                return self.reply(monitor.store.events(code))
            if path=='/api/annotations':return self.reply(monitor.annotations.list())
            if path=='/api/workbench':return self.reply(monitor.workbench.snapshot())
            if path=='/api/settings':return self.reply(monitor.monitoring_settings())
            if path=='/api/assistant/monitor':return self.reply(monitor.proactive.snapshot())
            if path=='/api/demo':return self.reply(monitor.demo())
            if path in ('/api/search','/api/intraday','/api/quote'):
                query=parse_qs(urlparse(self.path).query)
                try:
                    result=monitor.market.search(query.get('q',[''])[0]) if path=='/api/search' else (monitor.desk.quote(query.get('code',[''])[0]) if path=='/api/quote' else monitor.desk.intraday(query.get('code',[''])[0]))
                    if path=='/api/quote' and isinstance(result,dict):
                        from .live_advice import decisions
                        code=query.get('code',[''])[0]
                        watches=monitor.store.watches()
                        if any(w['code']==code for w in watches):
                            for w in watches:
                                if w['code']==code:w['data']={'quote':result}
                            result={**result,'live':decisions(monitor.store,watches,now_cn())[code]}
                    return self.reply(result)
                except ValueError as exc:return self.reply({'error':str(exc)},400)
                except Exception:return self.reply({'error':'行情服务暂不可用，请稍后重试。'},502)
            if path in ('/api/chart','/api/interval','/api/price-alerts','/api/auction','/api/overview'):
                query=parse_qs(urlparse(self.path).query)
                def arg(k,default=None):return query.get(k,[default])[0]
                try:
                    if path=='/api/price-alerts':return self.reply(monitor.desk.alerts())
                    if path=='/api/overview':return self.reply(monitor.desk.overview(arg('code','')))
                    if path=='/api/auction':return self.reply(monitor.desk.auction(arg('code','')))
                    if path=='/api/chart':return self.reply(monitor.desk.bars(arg('code',''),arg('period','day'),arg('adjust','qfq')))
                    return self.reply(monitor.desk.interval(arg('code',''),arg('period','day'),arg('adjust','qfq'),arg('start'),arg('end')))
                except ValueError as exc:return self.reply({'error':str(exc)},400)
                except Exception as exc:return self.reply({'error':('竞价源连接失败：'+str(exc)) if path=='/api/auction' else '当前取数失败，尚无这个周期的本机历史记录。'},502)
            if path=='/api/research/run':
                run=monitor.store.research_run(parse_qs(urlparse(self.path).query).get('id',[''])[0])
                return self.reply(run if run else {'error':'研究记录不存在'},200 if run else 404)
            files={'/':('daily.html','text/html; charset=utf-8'),'/monitor':('index.html','text/html; charset=utf-8'),'/app.js':('app.js','text/javascript; charset=utf-8'),'/style.css':('style.css','text/css; charset=utf-8'),
                   '/daily.js':('daily.js','text/javascript; charset=utf-8'),'/daily.css':('daily.css','text/css; charset=utf-8')}
            files.update({'/context.js':('context.js','text/javascript; charset=utf-8'),'/context.css':('context.css','text/css; charset=utf-8')})
            files.update({'/profile-research.js':('profile-research.js','text/javascript; charset=utf-8'),'/unified.js':('unified.js','text/javascript; charset=utf-8'),'/unified.css':('unified.css','text/css; charset=utf-8')})
            files.update({'/annotations.js':('annotations.js','text/javascript; charset=utf-8'),'/annotations.css':('annotations.css','text/css; charset=utf-8'),'/immediate-alerts.js':('immediate-alerts.js','text/javascript; charset=utf-8')})
            files.update({'/workbench.js':('workbench.js','text/javascript; charset=utf-8'),'/workbench.css':('workbench.css','text/css; charset=utf-8')})
            files.update({'/sparks.js':('sparks.js','text/javascript; charset=utf-8'),'/desk.js':('desk.js','text/javascript; charset=utf-8'),'/desk.css':('desk.css','text/css; charset=utf-8')})
            for name in ('monitor-settings.js','decision.js','verdicts.js','portfolio.js','expenses.js'):
                files['/'+name]=(name,'text/javascript; charset=utf-8')
            files['/market-journal.js']=('market-journal.js','text/javascript; charset=utf-8')
            files.update({'/research':('research.html','text/html; charset=utf-8'),
                '/research.js':('research.js','text/javascript; charset=utf-8'),
                '/pool.js':('pool.js','text/javascript; charset=utf-8'),
                '/jobs.js':('jobs.js','text/javascript; charset=utf-8'),
                '/research.css':('research.css','text/css; charset=utf-8'),
                '/vendor/klinecharts.js':('vendor/klinecharts.js','text/javascript; charset=utf-8')})
            if path in files:
                file,kind=files[path];return self.reply((ROOT/'web'/file).read_bytes(),ctype=kind)
            self.reply({'error':'未找到'},404)
        def do_POST(self):
            if not self.host_allowed() or self.headers.get('X-App-Token')!=token:
                return self.reply({'error':'本机会话已变化，请刷新页面'},403)
            origin=self.headers.get('Origin')
            if origin and origin not in (f'http://127.0.0.1:{self.server.server_port}',f'http://localhost:{self.server.server_port}'):
                return self.reply({'error':'不允许跨站操作'},403)
            try:
                size=int(self.headers.get('Content-Length','0'))
                if not 0<size<=16384:raise ValueError('请求大小无效')
                data=json.loads(self.rfile.read(size))
                if not isinstance(data,dict):raise ValueError('请求格式错误')
                path=urlparse(self.path).path
                if path in ('/api/portfolio','/api/expenses'):
                    from . import portfolio,expenses
                    result=(portfolio if path=='/api/portfolio' else expenses).update(monitor,data)
                elif path=='/api/watch/add':result=monitor.add(str(data.get('code','')).strip(),group=data.get('group'))
                elif path=='/api/watch/update':
                    if data.get('mode') not in ('both','range','pullback') or type(data.get('enabled')) is not bool:raise ValueError('监控设置无效')
                    with monitor.lock:monitor.store.update_watch(str(data['code']),data['enabled'],data['mode'])
                    result={'ok':True}
                elif path=='/api/watch/remove':
                    with monitor.lock:monitor.store.remove(str(data['code']))
                    result={'ok':True}
                elif path=='/api/group':
                    with monitor.lock:monitor.store.edit_group(data.get('name'),data.get('new_name'),data.get('remove',False))
                    result={'ok':True}
                elif path=='/api/watch/organize':
                    with monitor.lock:monitor.store.organize(str(data.get('code','')),data.get('group',''),data.get('pinned',False))
                    result={'ok':True}
                elif path=='/api/price-alert':
                    with monitor.lock:result=monitor.desk.set_alert(data)
                elif path=='/api/research/compare':result=monitor.research.compare(str(data.get('code','')),data.get('config'),data.get('data_mode','auto'))
                elif path=='/api/research/jobs/plan':
                    if set(data)-{'request'}:raise ValueError('研究预检只接受request，不接受数据路径或账本覆盖')
                    result=monitor.research.jobs.plan(data.get('request'))
                elif path=='/api/research/jobs/refresh':
                    if data:raise ValueError('整池更新不接受代码、路径、来源或账本覆盖参数')
                    result=monitor.research.jobs.refresh_data()
                elif path=='/api/research/jobs/submit':
                    if set(data)-{'request','workers'}:raise ValueError('研究提交只接受request/workers，不接受数据路径或账本覆盖')
                    result=monitor.research.jobs.submit(data.get('request'),data.get('workers',4))
                elif path=='/api/research/jobs/resume':
                    if set(data)-{'job_id','workers'}:raise ValueError('继续任务只接受原job_id/workers，不能覆盖配置或输入路径')
                    result=monitor.research.jobs.resume(data.get('job_id'),data.get('workers',4))
                elif path=='/api/research/pool/import':result=monitor.research.pool.import_record(data.get('record'))
                elif path=='/api/research/pool/activate':result=monitor.research.pool.activate(data.get('record_id',''))
                elif path=='/api/research/activate':result=monitor.research.activate(str(data.get('run_id','')),str(data.get('variant','')))
                elif path=='/api/research/pause':
                    code=str(data.get('code',''))
                    with monitor.lock:
                        sub=monitor.store.setting('strategy:'+code)
                        if not sub:raise ValueError('没有已订阅策略。')
                        sub.update(enabled=False,health='已暂停');monitor.store.set_setting('strategy:'+code,sub)
                        with monitor.store.connect() as db:
                            db.execute("UPDATE events SET delivery='已取消',detail='策略已暂停' WHERE code=? AND kind LIKE '策略%' AND delivery='等待发送'",(code,))
                    result={'ok':True}
                elif path=='/api/annotations':result=monitor.annotations.save(data)
                elif path=='/api/workbench/view':result=monitor.workbench.view(data)
                elif path=='/api/workbench/note':result=monitor.workbench.note(data)
                elif path=='/api/workbench/plan':result=monitor.workbench.plan(data)
                elif path=='/api/workbench/check':result=monitor.workbench.check(data.get('id'))
                elif path=='/api/movements/config':
                    with monitor.lock:monitor.movements.configure(data)
                    result=monitor.movements.get()
                elif path=='/api/assistant/monitor/configure':result=monitor.proactive.configure(data)
                elif path=='/api/assistant/monitor/request':result=monitor.proactive.request(data)
                elif path=='/api/assistant/monitor/claim':result=monitor.proactive.claim(data)
                elif path=='/api/assistant/monitor/complete':result=monitor.proactive.complete(data)
                elif path=='/api/assistant/monitor/fail':result=monitor.proactive.fail(data)
                elif path=='/api/assistant/monitor/delivery':result=monitor.proactive.delivery(data)
                elif path=='/api/dashboard/preferences':result=dashboard.save(monitor.store,data)
                elif path=='/api/settings':monitor.configure(data);result={'ok':True}
                elif path=='/api/check':result={'started':monitor.launch_check()}
                elif path=='/api/notify/test':result=monitor.test_notification()
                elif path=='/api/shutdown':
                    monitor.stop.set();threading.Thread(target=self.server.shutdown,daemon=True).start();result={'ok':True}
                else:return self.reply({'error':'未找到操作'},404)
                self.reply(result)
            except (ValueError,KeyError,TypeError) as exc:self.reply({'error':str(exc)},400)
            except Exception:self.reply({'error':'操作未完成，请重试；行情连接可能暂不可用。'},500)
    return ThreadingHTTPServer(('127.0.0.1',port),Handler)

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--port',type=int,default=18765)
    parser.add_argument('--data-dir',type=Path,default=ROOT/'data')
    parser.add_argument('--dataset-dir',type=Path,default=None)
    args=parser.parse_args()
    ownership=InstanceLock(args.data_dir)
    monitor=server=None
    try:
        dataset_dir=args.dataset_dir or (ROOT/'datasets' if args.data_dir.resolve()==(ROOT/'data').resolve() else args.data_dir/'datasets')
        store=Store(args.data_dir);monitor=Monitor(store,TencentMarket(),PushPlus(args.data_dir),dataset_dir)
        server=make_server(monitor,args.port);monitor.start()
        print(f'观策 {__version__} http://127.0.0.1:{server.server_port}',flush=True)
        try:server.serve_forever()
        except KeyboardInterrupt:pass
    finally:
        if monitor:monitor.close()
        if server:server.server_close()
        ownership.close()

if __name__=='__main__':main()
