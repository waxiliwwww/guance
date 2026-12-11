"""Local process supervisor; never replays jobs or kills an unknown port owner."""
import argparse,json,logging,os,shutil,socket,subprocess,sys,threading,time
from dataclasses import dataclass,field
from pathlib import Path
from logging.handlers import RotatingFileHandler
from urllib.request import Request,urlopen
from paths import REPO,DATA

def save(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_suffix('.tmp');temporary.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf8');temporary.replace(path)

def capture_tools(directory):
    """Keep executable locations, never desktop pipes, tokens or full environment."""
    path=Path(directory)/'tools.json';old=json.loads(path.read_text(encoding='utf8')) if path.exists() else {}
    tools={key:value for key,value in old.items() if isinstance(value,str) and Path(value).is_file()}
    for name in ('codex','node'):
        value=shutil.which(name)
        if value:tools[name]=value
    save(path,tools)

@dataclass(frozen=True)
class ServiceSpec:
    name:str
    port:int
    command:tuple
    source:str
    dependencies:tuple=()
    identity_url:str|None=None
    identity:dict=field(default_factory=dict)
    auth_token_file:str|None=None
    required_path:str|None=None

def windows_inventory(ports,pids=()):
    """One fixed PowerShell query; process command lines are never logged."""
    if os.name!='nt':raise RuntimeError('Default process inventory requires Windows')
    ports=[int(p) for p in ports];pids=[int(p) for p in pids if p]
    shell=Path(os.environ['WINDIR'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
    script="[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false);$ErrorActionPreference='Stop';$wanted=@("+','.join(map(str,ports))+');$known=@('+','.join(map(str,pids))+''');
      $listeners=@(Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | Where-Object {$_.LocalAddress -in @('127.0.0.1','0.0.0.0','::','::1') -and $_.LocalPort -in $wanted} | ForEach-Object {[pscustomobject]@{port=$_.LocalPort;pid=$_.OwningProcess}});
      $ids=@($known)+@($listeners | ForEach-Object {$_.pid});$processes=@();
      if($ids.Count){$processes=@(Get-CimInstance Win32_Process | Where-Object {$_.ProcessId -in $ids} | ForEach-Object {[pscustomobject]@{pid=$_.ProcessId;command_line=$_.CommandLine;executable=$_.ExecutablePath}})};
      @{listeners=$listeners;processes=$processes}|ConvertTo-Json -Depth 4 -Compress'''
    result=subprocess.run([str(shell),'-NoProfile','-NonInteractive','-Command',script],capture_output=True,text=True,encoding='utf8',errors='replace',timeout=15,creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode:raise RuntimeError('Windows process inventory failed')
    value=json.loads(result.stdout)
    return dict(listeners={int(r['port']):int(r['pid']) for r in value.get('listeners',[])},
        processes={int(r['pid']):r for r in value.get('processes',[])})

def same_command(info,spec):
    command=info.get('command_line') or ''
    # Parse exact argv-like tokens, so a different script merely mentioning this
    # path cannot be adopted. Windows paths are case-insensitive.
    import re
    tokens=[s.strip('"').replace('\\','/').casefold() for s in re.findall(r'"[^"]*"|\S+',command)]
    wanted=spec.source.replace('\\','/').casefold();args=tokens[1:]
    while args:
        if args[0] in ('-x','-w'):args=args[2:];continue
        if args[0] in ('-u','-b','-i','-e','-s','-o','-oo'):args=args[1:];continue
        break
    if wanted.startswith('module:'):return len(args)>=2 and args[0]=='-m' and args[1]==wanted.removeprefix('module:')
    return bool(args) and args[0]==wanted

def http_identity(spec):
    if not spec.identity_url:return True
    try:
        headers={}
        if spec.auth_token_file:headers['Authorization']='Bearer '+Path(spec.auth_token_file).read_text(encoding='utf8').strip()
        with urlopen(Request(spec.identity_url,headers=headers),timeout=3) as response:value=json.load(response)
        return all(value.get(k)==v for k,v in spec.identity.items())
    except Exception:return None

def defaults(python):
    def script(name,port,path,deps=(),**kw):
        source=str((REPO/'assistant'/path).resolve())
        return ServiceSpec(name,port,(str(python),'-X','utf8',source),source,deps,**kw)
    return [ServiceSpec('guance',18765,(str(python),'-X','utf8','-m','etfmonitor.server'),'module:etfmonitor.server',
        identity_url='http://127.0.0.1:18765/api/state',identity=dict(app_id='local.etf.observer',source_root=str(REPO.resolve()),data_dir=str((REPO/'data').resolve()))),
        script('runtime',18882,'agent_runtime/server.py',identity_url='http://127.0.0.1:18882/status',identity={'running':True},auth_token_file=str(DATA/'agent-runtime/token')),
        script('weixin',18877,'text_bridge.py',('runtime',),required_path=str(DATA/'state/openclaw-weixin/accounts.json')),
        script('qq',18878,'qq_bridge.py',('runtime',),required_path=str(DATA/'qq-state/credentials.json')),
        script('monitor',18880,'monitor_worker.py',('guance','runtime'))]

class Supervisor:
    def __init__(self,specs,directory,repo=REPO,inventory=windows_inventory,clock=time.time,
                 interval=5,base_backoff=2,max_backoff=300,burst_limit=5,burst_window=600,cooldown=900,stable_seconds=60):
        self.specs=list(specs);self.directory=Path(directory);self.directory.mkdir(parents=True,exist_ok=True)
        if len({s.name for s in self.specs})!=len(self.specs) or len({s.port for s in self.specs})!=len(self.specs):raise ValueError('Service names/ports must be unique')
        self.repo=Path(repo).resolve();self.inventory=inventory;self.clock=clock;self.interval=interval
        self.base_backoff=base_backoff;self.max_backoff=max_backoff;self.burst_limit=burst_limit;self.burst_window=burst_window;self.cooldown=cooldown;self.stable_seconds=stable_seconds
        self.stop=threading.Event();self.records={s.name:dict(phase='checking',pid=None,failures=0,restarts=0,starts=[],next_retry=0,started_at=None) for s in self.specs}
        self.children={};self.last_step=None;self.last_error=None;self.started_at=clock();self.resume_count=0;self.paused=False
        self.log=logging.getLogger('guance.supervisor.'+str(id(self)));self.log.setLevel(logging.INFO);self.log.propagate=False
        handler=RotatingFileHandler(self.directory/'events.log',maxBytes=1000000,backupCount=3,encoding='utf8');handler.setFormatter(logging.Formatter('%(message)s'));self.log.addHandler(handler)
    def event(self,kind,**values):self.log.info(json.dumps(dict(at=self.clock(),kind=kind,**values),ensure_ascii=False))
    def publish(self):
        save(self.directory/'status.json',dict(app_id='guance.supervisor',source_root=str(self.repo),pid=os.getpid(),running=not self.stop.is_set(),
            started_at=self.started_at,updated=self.clock(),paused=self.paused,poll_seconds=self.interval,resume_count=self.resume_count,last_error=self.last_error,
            services={k:{name:value for name,value in r.items() if name!='starts'} for k,r in self.records.items()},
            automatic_job_replay=False,foreign_processes_terminated=False))
    def failed(self,spec,reason,code=None):
        now=self.clock();r=self.records[spec.name];r['failures']+=1
        r['starts']=[t for t in r['starts'] if now-t<self.burst_window]
        delay=min(self.max_backoff,self.base_backoff*2**min(r['failures']-1,20))
        suspended=len(r['starts'])>=self.burst_limit
        r.update(phase='cooldown' if suspended else 'backoff',pid=None,next_retry=now+(self.cooldown if suspended else delay),last_error=reason,last_exit=code)
        self.event('service_exit',service=spec.name,error=reason,exit_code=code,next_retry=r['next_retry'],phase=r['phase'])
    def launch(self,spec):
        r=self.records[spec.name];now=self.clock();path=self.directory/(spec.name+'.log')
        output=path.open('ab')
        env={k:v for k,v in os.environ.items() if not k.startswith('CODEX_') or k=='CODEX_HOME'}
        tools=self.directory/'tools.json';tool_directories=[]
        if tools.exists():
            try:tool_directories=[str(Path(path).parent) for path in json.loads(tools.read_text(encoding='utf8')).values() if Path(path).is_file()]
            except (OSError,ValueError,TypeError):self.event('tool_paths_invalid')
        env['PYTHONUNBUFFERED']='1';env['PATH']=os.pathsep.join([str(Path(spec.command[0]).parent),*tool_directories,env.get('PATH','')])
        try:
            child=subprocess.Popen(list(spec.command),cwd=self.repo,stdout=output,stderr=output,env=env,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
        except Exception as exc:
            output.close();self.failed(spec,'启动失败：'+type(exc).__name__);return
        output.close()
        self.children[spec.name]=child;r['starts'].append(now)
        r.update(phase='starting',pid=child.pid,started_at=now,restarts=r['restarts']+1,next_retry=0,last_error=None)
        self.event('service_start',service=spec.name,pid=child.pid)
    def step(self):
        now=self.clock()
        intent=self.directory/'intent.json'
        try:self.paused=bool(json.loads(intent.read_text(encoding='utf8')).get('paused')) if intent.exists() else False
        except (ValueError,OSError):self.last_error='监督器启停设置损坏；未启动服务';self.publish();return
        if self.paused:self.publish();return
        if self.last_step is not None and now-self.last_step>max(60,self.interval*6):
            self.resume_count+=1;self.event('wake_or_delay',seconds=now-self.last_step,job_replay=False)
        self.last_step=now
        try:
            view=self.inventory([s.port for s in self.specs],[r['pid'] for r in self.records.values() if r['pid']])
            self.last_error=None
        except Exception as exc:
            self.last_error='进程状态读取失败：'+type(exc).__name__;self.publish();return
        for spec in self.specs:
            r=self.records[spec.name];owner=view['listeners'].get(spec.port);info=view['processes'].get(owner,{})
            if owner:
                if not same_command(info,spec):
                    if r['phase']!='blocked':self.event('foreign_port',service=spec.name,port=spec.port)
                    r.update(phase='blocked',pid=None,last_error='端口由其他来源占用；未终止该进程');continue
                identity=http_identity(spec)
                if identity is False:
                    r.update(phase='blocked',pid=None,last_error='接口身份与本仓库不符；未终止该进程');continue
                if identity is None:
                    r.update(phase='identity_pending',pid=owner,last_error='进程来源匹配，服务接口身份尚未确认；未强制重启');continue
                if r['phase'] not in ('running','adopted'):self.event('service_ready',service=spec.name,pid=owner,adopted=spec.name not in self.children)
                started=r['started_at'] if r['started_at'] is not None else now
                r.update(phase='running' if spec.name in self.children else 'adopted',pid=owner,started_at=started,last_error=None)
                if now-started>=self.stable_seconds:r['failures']=0
                continue
            child=self.children.get(spec.name)
            # A live child/adopted source which has not bound yet is not another
            # start opportunity. Only exit triggers restart, never slow models.
            process_info=view['processes'].get(r.get('pid'),{})
            if (child is not None and child.poll() is None) or (process_info and same_command(process_info,spec)):
                r.update(phase='starting' if r['phase']=='starting' else 'port_unavailable',last_error='进程仍在，等待服务端口；未强制重启');continue
            if r['pid'] is not None:
                code=child.poll() if child else None;self.children.pop(spec.name,None);self.failed(spec,'进程已退出或监听已释放',code)
            if now<r['next_retry']:continue
            dependencies=[name for name in spec.dependencies if self.records[name]['phase'] not in ('running','adopted')]
            if dependencies:
                r.update(phase='waiting_dependency',last_error='等待依赖：'+','.join(dependencies));continue
            if spec.required_path and not Path(spec.required_path).exists():
                r.update(phase='needs_binding',last_error='缺少已有通道绑定文件；未创建新账号或覆盖绑定');continue
            self.launch(spec)
        self.publish()
    def run(self):
        self.event('supervisor_start',source_root=str(self.repo),pid=os.getpid())
        try:
            while not self.stop.is_set():self.step();self.stop.wait(self.interval)
        finally:self.publish()
    def close(self,stop_owned=False):
        self.stop.set()
        # Normal supervisor shutdown leaves existing services available. Explicit
        # stop_owned is reserved for isolated test children created by this object.
        if stop_owned:
            for child in self.children.values():
                if child.poll() is None:child.terminate()
            for child in self.children.values():
                try:child.wait(timeout=5)
                except subprocess.TimeoutExpired:pass
        self.publish()
        for handler in list(self.log.handlers):handler.close();self.log.removeHandler(handler)

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--port',type=int,default=18883)
    parser.add_argument('--capture-tools',action='store_true')
    parser.add_argument('--python',type=Path,default=REPO/'.venv/Scripts/python.exe');args=parser.parse_args()
    if args.capture_tools:capture_tools(DATA/'supervisor');return
    instance=socket.socket();instance.bind(('127.0.0.1',args.port));instance.listen(1)
    if not args.python.is_file():raise ValueError('Repository Python environment is missing')
    from prepare_workspace import prepare
    prepare()
    supervisor=Supervisor(defaults(args.python),DATA/'supervisor')
    try:supervisor.run()
    except KeyboardInterrupt:pass
    finally:supervisor.close();instance.close()

if __name__=='__main__':
    try:main()
    except Exception:
        # pythonw at login has no terminal; preserve its startup failure locally.
        import traceback
        path=DATA/'supervisor/startup-error.log';path.parent.mkdir(parents=True,exist_ok=True)
        with path.open('a',encoding='utf8') as log:log.write(time.strftime('%Y-%m-%d %H:%M:%S')+'\n'+traceback.format_exc()+'\n')
        raise SystemExit(1)
