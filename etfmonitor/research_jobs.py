"""Shared local job owner for HTTP, MCP and the secondary research page."""
import json
import re
import threading
import uuid
import shutil
import tempfile
from pathlib import Path
from . import research_workflow as workflow
from . import research_snapshot

SUCCESS = {'completed', 'confirmed_pass', 'confirmed_fail'}
ACTIVE = {'queued', 'running'}
PROFILE_TITLES = dict(holdings='我的ETF样本',representative='代表ETF样本',combined='合并ETF样本')
MODE_TITLES = dict(research='探索比较',applicability='适用性研究',reproduction='方案复现',confirmation='新时间段确认')
RULE_TITLES = dict(dual_positive='双动量股债切换',ma200_daily='MA200股债防守',vol_target='波动目标股债配置',
    relative_momentum='相对动量股债配置',two_of_three='多条件低配股债',ema10_40='双均线趋势',
    donchian55_20='通道突破',keltner_break='肯特纳突破',boll_break='布林突破',rsi2_trend='趋势内RSI2回调',
    rsi2_unfiltered='RSI2超跌',rsi14_rebound='RSI14反弹',boll20='布林超跌',zscore_trend='趋势内偏离回归',
    three_down_trend='趋势内连续回落',ibs_reversal='日内位置反转',range_rsi='震荡RSI',squeeze_break='收缩后突破',
    dual_momentum='双周期动量',trend_pullback='趋势回踩',adaptive_efficiency='效率趋势',wf_select='逐年滚动选择',
    regime_switch='状态切换',boll_reentry='布林回归通道',turtle_soup='通道假跌破',connors_reversal='康纳斯反转',
    trend_vote='趋势投票',vol_target_trend='波动目标趋势',regression_trend='回归趋势',
    stock_hold='单ETF买入持有',bond_hold='纯债持有',static20_80='固定20/80股债',buy_hold='单ETF买入持有对照')


class ResearchJobs:
    def __init__(self,directory,snapshot_root=None,ledger=None,*,updater=None):
        self.directory=Path(directory).resolve()
        self.base_snapshot_root=Path(snapshot_root or Path(__file__).resolve().parents[1]/'datasets/research_v2').resolve()
        # An override is only a constructor dependency for isolated tests.
        # Neither HTTP nor MCP accepts a ledger path.
        self.ledger=ledger
        self.lock=threading.RLock();self.threads={};self.refresh_thread=None;self.refresh_id=None
        self.updater=updater or research_snapshot.update_snapshot

    @property
    def snapshot_root(self):
        pointer=self._read(self.directory/'active_snapshot.json')
        if not pointer:return self.base_snapshot_root
        root=workflow.child(self.directory,pointer['snapshot'])
        if not root.is_relative_to(self.directory/'snapshots') or root==self.directory/'snapshots':
            raise ValueError('活动研究快照必须位于本机版本目录内')
        if workflow.sha(root/'manifest.json')!=pointer['manifest_sha256']:
            raise ValueError('活动研究快照指针哈希不一致')
        return root

    def capabilities(self):
        single,rules,controls=workflow.registry()
        result=dict(available=False,strategies=[dict(id=s,title=RULE_TITLES[s]) for s in rules],
            controls=[dict(id=s,title=RULE_TITLES[s]) for s in controls],
            modes=[dict(id=s,title=MODE_TITLES[s]) for s in MODE_TITLES],profiles=[],cutoff=None,
            defaults=dict(mode='research',profile='representative',strategies='all',start='2024-01-01',capital_per_pair=100000),
            execution_allowed=False,confirmation_rule='确认只接受程序生成的封存编号，并使用探索结束之后尚未暴露的新时间段。')
        try:
            manifest=workflow.snapshot(self.snapshot_root)
            single.validate_runtime(self.snapshot_root,manifest)
            result.update(available=True,cutoff=manifest['cutoff'],
                asset_count=len(manifest['assets']),
                instruments=[dict(code=c,name=a.get('name',c),kind='etf') for c,a in manifest['assets'].items() if c!=manifest['bond'] and a['type']=='ETF'],
                data_kind='synthetic' if manifest.get('synthetic') else 'market',
                costs=workflow.read(self.snapshot_root/'runtime/protocol.json')['execution'],
                profiles=[dict(id=k,title=PROFILE_TITLES.get(k,k),codes=v,count=len(v)) for k,v in manifest['profiles'].items()])
            result['defaults']['end']=manifest['cutoff']
        except (OSError,ValueError,KeyError,TypeError) as error:
            result['error']='研究快照尚不可用：'+str(error)
        refreshes=self.directory/'refreshes'
        paths=sorted(refreshes.glob('*.json'),key=lambda p:p.stat().st_mtime,reverse=True) if refreshes.is_dir() else []
        result['last_refresh']=self.get_refresh(paths[0].stem) if paths else None
        return result

    def _prepare(self,request):
        if not isinstance(request,dict):raise ValueError('研究请求必须为对象')
        request=json.loads(json.dumps(request,ensure_ascii=False,allow_nan=False))
        root=self.snapshot_root
        try:manifest=workflow.snapshot(root)
        except OSError as error:raise ValueError('研究快照不可用：'+str(error)) from None
        if 'codes' in request:
            codes=request.pop('codes')
            if not isinstance(codes,list) or not codes or any(not isinstance(c,str) for c in codes) or len(codes)!=len(set(codes)):
                raise ValueError('请选择不重复的标的代码')
            codes=sorted(codes)
            for code in codes:
                if code not in manifest['assets'] or code==manifest['bond'] or manifest['assets'][code]['type']!='ETF':
                    raise ValueError(code+' 尚无本执行器可用的ETF行情及公司行动快照；不会替换为其他标的')
            if request.get('profile') not in (None,'custom'):raise ValueError('指定代码和预设样本池不能同时提交')
            # Freeze selection as data, without changing any reviewed calculation code.
            identity=workflow.digest(dict(parent=workflow.digest(manifest),codes=codes))
            target=self.directory/'inputs'/identity
            with self.lock:
                if not target.exists():
                    target.parent.mkdir(parents=True,exist_ok=True)
                    with tempfile.TemporaryDirectory(dir=target.parent) as folder:
                        staged=Path(folder)/'snapshot';staged.mkdir()
                        for name in manifest['files']:
                            source=workflow.child(root,name);dest=workflow.child(staged,name)
                            dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(source,dest)
                        selected=json.loads(json.dumps(manifest))
                        selected['selection_parent_sha256']=workflow.digest(manifest)
                        selected['profiles']['custom']=codes
                        workflow.write(staged/'manifest.json',selected)
                        workflow.snapshot(staged)
                        staged.rename(target)
                selected=workflow.snapshot(target)
                if selected.get('selection_parent_sha256')!=workflow.digest(manifest) or selected['profiles'].get('custom')!=codes:
                    raise ValueError('自选回测输入与冻结快照不一致')
            root=target;manifest=selected;request['profile']='custom'
        defaults=dict(mode='research',profile='holdings' if request.get('mode')=='applicability' else 'representative',start='2024-01-01',end=manifest['cutoff'],capital_per_pair=100000)
        normalized={**defaults,**request}
        if normalized['mode']!='confirmation':normalized.setdefault('strategies','all')
        try:
            plan=workflow.make_plan(root,normalized,self.directory)
            quality=workflow.quality(root,plan)
        except OSError as error:raise ValueError('研究数据不可用：'+str(error)) from None
        except KeyError as error:raise ValueError('研究数据或配置缺少字段：'+str(error)) from None
        return dict(job_id=plan['id'],plan=plan,quality=quality,cell_count=len(plan['cells']),snapshot_root=str(root))

    def plan(self,request):
        prepared=self._prepare(request);plan=prepared['plan'];quality=prepared['quality']
        return dict(job_id=plan['id'],request=plan['request'],codes=plan['codes'],
            strategy_count=len(plan['strategies']),control_count=len(plan['benchmark_ids']),window_count=len(plan['windows']),
            cell_count=len(plan['cells']),quality=dict(status=quality['status'],strategy_evaluations=quality['strategy_evaluations'],asset_count=len(quality['assets'])),
            fingerprints=dict(snapshot=plan['snapshot_sha256'],execution=workflow.digest(plan['execution_identity'])),execution_allowed=False)

    def _job(self,job_id):
        if not isinstance(job_id,str) or not re.fullmatch('[0-9a-f]{64}',job_id):raise ValueError('研究任务编号无效')
        return self.directory/'jobs'/job_id

    def _read(self,path,default=None):
        return workflow.read(path) if path.is_file() else default

    def _external_runner(self,job_id):
        lock=workflow.protocol.JobLock(self._job(job_id)/'.run.lock')
        try:lock.acquire()
        except ValueError as error:
            if str(error)=='同一任务已有运行者':return True
            raise
        else:lock.release();return False

    def get(self,job_id,include_summary=True):
        job=self._job(job_id);plan=self._read(job/'plan.json')
        if plan is None:raise ValueError('研究任务不存在')
        if plan.get('id')!=job_id or workflow.digest({k:v for k,v in plan.items() if k!='id'})!=job_id:
            raise ValueError('冻结研究计划内容不一致')
        status=self._read(job/'status.json',dict(status='unknown'))
        with self.lock:owned=job_id in self.threads and self.threads[job_id].is_alive()
        external=not owned and status['status'] not in SUCCESS and self._external_runner(job_id)
        source=self._read(job/'source.json')
        has_source=isinstance(source,dict) and bool(source.get('snapshot_root')) and source.get('snapshot_sha256')==plan['snapshot_sha256']
        result=dict(job_id=job_id,status=status['status'],progress=status,request=plan['request'],
            cell_count=len(plan['cells']),codes=plan['codes'],execution_allowed=False,current_process_worker=owned,
            external_worker=external,can_resume=not owned and not external and status['status'] not in SUCCESS and has_source,
            selection_id=status.get('selection_id'),result_available=(job/'result.json').is_file())
        if status['status'] in ACTIVE and not owned:
            result['status_note']=('另一个执行者仍持有任务锁，继续读取其进度。' if external else
                '原执行者已退出，可按原冻结快照继续此任务。' if has_source else '原快照记录缺失，不能猜测输入版本继续任务。')
        if include_summary:
            if status['status'] in SUCCESS:
                self._result(job,plan,status)
            result['summary']=self._read(job/'summary.json')
            result['selection']=self._read(job/'selection.json')
        return result

    def _result(self,job,plan,status):
        path=job/'result.json'
        if not path.is_file():raise ValueError('任务结果文件缺失')
        if status['status'] in SUCCESS and not status.get('result_sha256'):raise ValueError('任务完成状态缺少结果哈希')
        if status.get('result_sha256') and workflow.sha(path)!=status['result_sha256']:
            raise ValueError('冻结研究结果哈希不一致')
        result=workflow.read(path)
        if result.get('plan_id')!=plan['id']:raise ValueError('结果不属于此冻结计划')
        return result

    def list(self):
        jobs=self.directory/'jobs'
        paths=sorted(jobs.glob('*/plan.json'),key=lambda p:p.stat().st_mtime,reverse=True) if jobs.is_dir() else []
        return dict(jobs=[self.get(p.parent.name,False) for p in paths[:30]])

    def submit(self,request,workers=4):
        if type(workers) is not int or not 1<=workers<=4:raise ValueError('并行数须为1至4')
        prepared=self._prepare(request);plan=prepared['plan'];job=self._job(plan['id'])
        with self.lock:
            if (job/'plan.json').is_file():return self.resume(plan['id'],workers)
            job.mkdir(parents=True,exist_ok=True)
            workflow.write(job/'plan.json',plan)
            workflow.write(job/'source.json',dict(snapshot_root=prepared['snapshot_root'],snapshot_sha256=plan['snapshot_sha256']))
            workflow.write(job/'quality.json',prepared['quality'])
            workflow.write(job/'status.json',dict(status='queued',total=len(plan['cells']),completed=0,cached=0))
            worker=threading.Thread(target=self._run,args=(plan,workers,prepared['snapshot_root']),name='research-'+plan['id'][:10],daemon=True)
            self.threads[plan['id']]=worker;worker.start()
            return dict(**self.get(plan['id']),reused=False)

    def resume(self,job_id,workers=4):
        if type(workers) is not int or not 1<=workers<=4:raise ValueError('并行数须为1至4')
        with self.lock:
            view=self.get(job_id)
            if view['status'] in SUCCESS or view['current_process_worker'] or view['external_worker']:
                return dict(**view,reused=True,resumed=False)
            job=self._job(job_id);plan=workflow.read(job/'plan.json');source=self._read(job/'source.json')
            if not isinstance(source,dict) or not source.get('snapshot_root') or source.get('snapshot_sha256')!=plan['snapshot_sha256']:
                raise ValueError('原快照记录缺失或不一致，不能猜测版本继续任务')
            root=Path(source['snapshot_root']).resolve()
            try:
                if workflow.make_plan(root,plan['request'],self.directory)!=plan:
                    raise ValueError('原任务的代码、配置或快照已变化，不能以原编号继续')
                workflow.quality(root,plan)
            except (OSError,KeyError) as error:raise ValueError('原冻结输入不可用：'+str(error)) from None
            if view['status'] not in ACTIVE:
                previous=view['progress']
                workflow.write(job/'status.json',dict(status='queued',total=len(plan['cells']),
                    completed=previous.get('completed',previous.get('cached',0)),resume_requested=True))
            worker=threading.Thread(target=self._run,args=(plan,workers,str(root)),name='research-'+job_id[:10],daemon=True)
            self.threads[job_id]=worker;worker.start()
            return dict(**self.get(job_id),reused=False,resumed=True)

    def _run(self,plan,workers,snapshot_root):
        try:
            workflow.run(snapshot_root,plan,self.directory,workers,self.ledger)
        except Exception as error:
            if isinstance(error,ValueError) and str(error)=='同一任务已有运行者':return
            job=self._job(plan['id']);previous=self._read(job/'status.json',{})
            workflow.write(job/'status.json',dict(**{k:v for k,v in previous.items() if k not in ('status','error')},status='failed',error=str(error)))
        finally:
            with self.lock:self.threads.pop(plan['id'],None)

    def export(self,job_id):
        view=self.get(job_id);job=self._job(job_id);plan=workflow.read(job/'plan.json')
        result=self._result(job,plan,view['progress']) if view['result_available'] else None
        return dict(job_id=job_id,plan=plan,quality=self._read(job/'quality.json'),status=view['progress'],
            summary=self._read(job/'summary.json'),result=result,selection=self._read(job/'selection.json'),
            source=self._read(job/'source.json'),execution_allowed=False)

    def get_refresh(self,refresh_id):
        if not isinstance(refresh_id,str) or not re.fullmatch('[0-9a-f]{32}',refresh_id):raise ValueError('数据更新编号无效')
        record=self._read(self.directory/'refreshes'/(refresh_id+'.json'))
        if record is None:raise ValueError('数据更新记录不存在')
        with self.lock:owned=self.refresh_id==refresh_id and self.refresh_thread is not None and self.refresh_thread.is_alive()
        record['current_process_worker']=owned
        if record['status']=='running' and not owned:record['status_note']='当前进程没有此更新线程；原更新状态待核实。'
        return record

    def refresh_data(self):
        with self.lock:
            if self.refresh_thread is not None and self.refresh_thread.is_alive():return dict(**self.get_refresh(self.refresh_id),reused=True)
            root=self.snapshot_root;manifest=workflow.snapshot(root)
            refresh_id=uuid.uuid4().hex;self.refresh_id=refresh_id
            workflow.write(self.directory/'refreshes'/(refresh_id+'.json'),dict(refresh_id=refresh_id,status='running',
                source_cutoff=manifest['cutoff'],asset_count=len(manifest['assets']),active_snapshot_changed=False))
            self.refresh_thread=threading.Thread(target=self._refresh,args=(refresh_id,root,manifest),name='research-data-'+refresh_id[:8],daemon=True)
            self.refresh_thread.start()
            return dict(**self.get_refresh(refresh_id),reused=False)

    def _refresh(self,refresh_id,source_root,manifest):
        path=self.directory/'refreshes'/(refresh_id+'.json')
        try:
            versions=self.directory/'snapshots'
            result=self.updater(source_root,versions,dry_run=False)
            changed=False
            if result['status']=='updated':
                if result.get('full_asset_update') is not True or set(result.get('codes',[]))!=set(manifest['assets']):
                    raise ValueError('整池资产未完整更新，拒绝切换活动快照')
                root=Path(result['snapshot_path']).resolve()
                if not root.is_relative_to(versions) or root==versions:raise ValueError('新快照不在本机版本目录')
                updated=workflow.snapshot(root);workflow.registry()[0].validate_runtime(root,updated)
                parent_sha=workflow.sha(source_root/'manifest.json')
                if (set(updated['assets'])!=set(manifest['assets']) or updated['profiles']!=manifest['profiles']
                    or updated['bond']!=manifest['bond'] or updated['cutoff']<=manifest['cutoff']
                    or updated['cutoff']!=result['target_cutoff']
                    or result.get('source_manifest_sha256')!=parent_sha
                    or updated.get('snapshot_update',{}).get('parent_manifest_sha256')!=parent_sha):
                    raise ValueError('新快照的整池范围、来源或截止日不一致')
                documents={c:workflow.frozen_json(root,updated,a['file']) for c,a in updated['assets'].items()}
                master=documents[updated['bond']]['series']['raw']
                if not master or master[-1]['date']!=updated['cutoff']:
                    raise ValueError('新主日历没有完整支持新增截止日')
                new_dates={r['date'] for r in master if r['date']>manifest['cutoff']}
                for code,document in documents.items():
                    missing=new_dates-{r['date'] for r in document['series']['raw']}-set(updated['assets'][code].get('verified_halts',[]))
                    if document.get('code')!=code or missing:raise ValueError('新快照资产覆盖不完整: '+code)
                with self.lock:
                    if self.snapshot_root!=source_root:raise ValueError('更新期间活动快照已切换，保留现版本')
                    workflow.write(self.directory/'active_snapshot.json',dict(snapshot=root.relative_to(self.directory).as_posix(),manifest_sha256=workflow.sha(root/'manifest.json')))
                    changed=True
            workflow.write(path,dict(**result,refresh_id=refresh_id,active_snapshot_changed=changed))
        except Exception as error:
            workflow.write(path,dict(refresh_id=refresh_id,status='failed',error=str(error),active_snapshot_changed=False))
