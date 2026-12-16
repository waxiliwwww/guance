"""MCP adapter for the running local service; one database/monitoring owner."""
import argparse
import json
from . import __version__
from urllib.request import Request,urlopen

def build_server(port=18765,mcp_port=18766, *, opener=None):
    open_backend = opener or urlopen
    from mcp.server.mcpserver import MCPServer
    app=MCPServer('观策',version=__version__)
    base=f'http://127.0.0.1:{int(port)}'
    def request(path,data=None):
        headers={}
        if data is not None:
            with open_backend(base+'/api/state',timeout=5) as r:state=json.load(r)
            if state.get('app_id')!='local.etf.observer':raise ValueError('目标不是ETF观察服务。')
            headers={'Content-Type':'application/json','X-App-Token':state['csrf']}
        req=Request(base+path,data=json.dumps(data).encode() if data is not None else None,headers=headers)
        with open_backend(req,timeout=120) as r:return json.load(r)
    def compact(run):
        return {**{k:v for k,v in run.items() if k not in ('bars','variants')},
                'variants':[{**v,'development':{k:x for k,x in v['development'].items() if k not in ('equity','signals')},
                                   'validation':{k:x for k,x in v['validation'].items() if k not in ('equity','signals')}} for v in run['variants']],
                'chart_url':base+'/research'}
    @app.tool()
    def get_decision_review(section:str='journal')->dict:
        """按需读取 journal 看盘日志、verdicts 周复盘、expenses 费用或 portfolio 私人持仓与模拟。verdicts 中 discovery 提供 ETF 初筛、候选与股债对照及事前判断成绩。投资判断可按需读取，不作买卖信号。"""
        if section not in ('journal','verdicts','expenses','portfolio'):raise ValueError('未知栏目')
        data=request('/api/'+('market-journal' if section=='journal' else section))
        if section=='verdicts':
            data['records']=[{k:v for k,v in r.items() if k not in ('body','frozen')} for r in data['records'][:10]]
        return data
    @app.tool()
    def manage_watchlist(action:str,code:str,enabled:bool=False,mode:str='both',group:str|None=None,pinned:bool|None=None)->dict:
        """收藏(add)、移除(remove)、开关形态提醒(update)、分组置顶(organize)。收藏默认不启用提醒；移除会停止关联监控。"""
        if action not in ('add','remove','update','organize'):raise ValueError('action无效')
        if action=='organize':
            current=request('/api/state')['metadata'].get(code,{})
            group=current.get('group_name','') if group is None else group
            pinned=bool(current.get('pinned',False)) if pinned is None else pinned
        return request('/api/watch/'+action,dict(code=code,enabled=enabled,mode=mode,group=group,pinned=pinned))
    @app.tool()
    def manage_group(name:str,new_name:str|None=None,remove:bool=False)->dict:
        """创建、重命名或移除手动分组，移除分组保留自选。"""
        return request('/api/group',dict(name=name,new_name=new_name,remove=remove))
    @app.tool()
    def manage_price_alert(code:str,value:float=2.,direction:str='above',expires:str='',id:str|None=None,delete:bool=False)->list:
        """设置/删除日内涨跌幅提醒。先收藏；direction=above/below，value百分数，expires=YYYY-MM-DD。不自动开启形态提醒。"""
        return request('/api/price-alert',dict(code=code,value=value,direction=direction,expires=expires,id=id,delete=delete))
    @app.tool()
    def save_chart_annotation(code:str,kind:str,title:str,body:str,basis:str='change_pct',low:float|None=None,high:float|None=None,reference_date:str|None=None,expires:str|None=None,source:str='外部智能体',source_url:str|None=None,published_at:str|None=None,id:str|None=None,delete:bool=False,impact:str='unknown')->dict:
        """主图写入/修改/删除买入关注区entry_zone、退出参考区exit_zone、支撑support、压力resistance、关联消息news。区间low/high，basis=change_pct（相对reference_date已核验昨收，百分数）或price；expires有效日。必须写具体条件和依据到body，标注不自动创建提醒/交易。news仅写重要且直接相关消息，必须含来源URL和带时区发布时间；impact=positive/negative/neutral/unknown为影响研判（不是事实保证），写明已核验的事实与推断，不能把时间相近包装成确定涨跌原因。get_workbench读取标注；传id更新或delete。"""
        data=dict(code=code,kind=kind,title=title,body=body,basis=basis,source=source,id=id,delete=delete,impact=impact)
        data.update({k:v for k,v in dict(low=low,high=high,reference_date=reference_date,expires=expires,source_url=source_url,published_at=published_at).items() if v is not None})
        return request('/api/annotations',data)
    @app.tool()
    def get_workbench()->dict:
        """查看方案、执行进度/错误/命中、点评讨论及展示命令。capabilities列出可执行条件。不要将未完成或unknown称没有机会。"""
        return request('/api/workbench')
    @app.tool()
    def get_assistant_monitor()->dict:
        """读取主动监控开关、交易时段、队列、worker心跳和已保存研判；通道手机送达需另核回执。"""
        return request('/api/assistant/monitor')
    @app.tool()
    def configure_assistant_monitor(enabled:bool)->dict:
        """按用户明确要求启停主动研判。复用既有事实事件、盘中30分钟观察；模型worker/微信QQ发送需已运行。不会下单或启用交易策略。"""
        return request('/api/assistant/monitor/configure',dict(enabled=enabled))
    @app.tool()
    def request_assistant_check(kind:str='manual',question:str='核对监控运行状态和数据时间；没有新证据时不要给买卖指令。')->dict:
        """提交一次manual分析或test收发验收，非交易时段也可运行。创建队列不等于研判/手机送达已完成，用get_assistant_monitor核对。"""
        return request('/api/assistant/monitor/request',dict(kind=kind,question=question))
    @app.tool()
    def get_saved_revision(kind:str,id:str,revision:int)->dict:
        """读取plan/note的已保存版本，核对旧条件、讨论原文与执行结果。"""
        from urllib.parse import urlencode
        return request('/api/workbench/revision?'+urlencode(dict(kind=kind,id=id,revision=revision)))
    @app.tool()
    def set_dashboard_view(codes:list[str],mode:str='single',period:str='intraday',indicators:list[str]|None=None,adjust:str='qfq',axis:str='percent',list_group:str|None=None,list_sort:str|None=None,list_filter:str|None=None)->dict:
        """联动已打开看板，约15秒内切换标的、周期和指标。single1只/最多10指标；compare最多3只/3指标。浏览不自动收藏。"""
        data=dict(codes=codes,mode=mode,period=period,indicators=indicators if indicators is not None else ['MA','VOL'],adjust=adjust,axis=axis)
        data.update({k:v for k,v in dict(list_group=list_group,list_sort=list_sort,list_filter=list_filter).items() if v is not None})
        return request('/api/workbench/view',data)
    @app.tool()
    def reset_dashboard_view()->dict:
        """清除远程展示指令，恢复手动看盘，不删除收藏、点评或方案。"""
        return request('/api/workbench/view',dict(clear=True))
    @app.tool()
    def save_analysis(title:str,body:str,codes:list[str]|None=None,kind:str='commentary',source:str='外部智能体',id:str|None=None,delete:bool=False)->dict:
        """在看板保存点评commentary、讨论discussion或策略strategy；纯文本，注明来源。传id更新/删除。观点不自动成为执行条件。"""
        return request('/api/workbench/note',dict(title=title,body=body,codes=codes or [],kind=kind,source=source,id=id,delete=delete))
    @app.tool()
    def save_tracking_plan(title:str,thesis:str,conditions:list[dict],scope:str='all',codes:list[str]|None=None,group:str='',kind:str='all',interval_seconds:int=900,expires:str='',notify:bool=False,activate:bool=False,id:str|None=None,name_contains:str='')->dict:
        """保存明确条件方案。仅用户明确委托跟踪才activate=True，否则草稿。scope=all/watchlist/group/codes。conditions为AND列表，每项field/op/value；op>=或<=，field见get_workbench.capabilities（涨跌幅/均线距离百分数，amount元，RSI/MACD前日完成日线）。全市场最短900秒，逐批筛选，有进度/未判断；不保证逐笔实时。expires必填YYYY-MM-DD。notify决定命中后微信；同方案版本每标的每日去重。修改创建新版本，不执行任意代码。"""
        return request('/api/workbench/plan',dict(title=title,thesis=thesis,conditions=conditions,scope=scope,codes=codes or [],group=group,kind=kind,interval_seconds=interval_seconds,expires=expires,notify=notify,activate=activate,id=id,name_contains=name_contains))
    @app.tool()
    def control_tracking_plan(id:str,action:str)->dict:
        """activate/pause/archive控制方案；check立即异步检查，get_workbench读取进度。启用须有用户明确委托。"""
        if action=='check':return request('/api/workbench/check',dict(id=id))
        if action not in ('activate','pause','archive'):raise ValueError('action无效')
        return request('/api/workbench/plan',dict(id=id,action=action))
    @app.tool()
    def configure_monitoring(enabled:bool,parameters:dict|None=None)->dict:
        """设置通知/监控总开关，不停止行情展示。暂停时方案观察继续但不推微信。"""
        data=dict(enabled=enabled)
        if parameters is not None:data['parameters']=parameters
        return request('/api/settings',data)
    @app.tool()
    def get_quote(code:str)->dict:
        """查询任意支持标的当前报价、涨跌基准、五档、量额和源时间，不要求先收藏；stale=True为保留报价，查看timestamp/data_as_of，不当成新行情。"""
        from urllib.parse import urlencode
        return request('/api/quote?'+urlencode(dict(code=code)))
    @app.tool()
    def refresh_monitoring()->dict:
        """请求立即检查已有形态监控；跟踪方案用control_tracking_plan(check)。"""
        return request('/api/check',{})
    @app.tool()
    def get_benchmarks()->list:
        """大盘默认指数代码：sh000001上证、sz399006创业板、sh000688科创50、bj899050北证50；可传get_quote/get_chart/set_dashboard_view。不把上证与平安银行000001混淆。"""
        return request('/api/benchmarks')
    @app.tool()
    def get_market_context()->dict:
        """主要指数、市场涨跌家数、行业强弱。分项返回来源、可用性、日期精度；行业源未提供行情时间，不冒充实时；分项stale=True时为已保存记录。"""
        return request('/api/market-context')
    @app.tool()
    def get_watchlist_movements()->dict:
        """仅自选动态清单和当日实际观察记录，含阈值、首次/最近观察时间；不是买卖信号，不发送通知。"""
        return request('/api/movements')
    @app.tool()
    def set_movement_thresholds(strong:float=2.,retreat:float=1.5,rebound:float=1.5)->dict:
        """修改自选动态清单阈值，单位百分数；不改变提醒或交易设置。"""
        return request('/api/movements/config',dict(strong=strong,retreat=retreat,rebound=rebound))
    @app.tool()
    def search_instruments(query:str)->list:
        """按名称、6位代码或拼音首字母搜索沪深A股和场内ETF，返回代码、市场、名称和类型；不自动收藏或启用提醒。"""
        from urllib.parse import urlencode
        return request('/api/search?'+urlencode(dict(q=query)))
    @app.tool()
    def get_market_overview(code:str)->dict:
        """近5/20日涨幅与成交额。activity.current_amount/change_amount是同刻累计额/较昨同刻增减；activity.forecast是历史轮廓法全天粗估，含available、total、change_amount、样本数与依据，actual表示收盘实际值。金额单位元。"""
        from urllib.parse import urlencode
        return request('/api/overview?'+urlencode(dict(code=code)))
    @app.tool()
    def get_etf_auction(code:str)->dict:
        """ETF当日竞价参考价；保留原始采样时刻、来源、失败原因与缓存标识。东方财富优先、通达信个人研究源备用；未经核验的成交快照不返回。"""
        from urllib.parse import urlencode
        return request('/api/auction?'+urlencode(dict(code=code)))
    @app.tool()
    def get_chart(code:str,period:str='day',adjust:str='qfq')->dict:
        """真实K线及10种指标，带时间/复权/来源。period=intraday,1,5,15,30,60,day,week,month,year。含stale、data_as_of与refresh_error；断源返回上次成功缓存，旧数据仅供查看，不当成新行情触发。未完成K线不可冒充收盘信号。"""
        from urllib.parse import urlencode
        return request('/api/chart?'+urlencode(dict(code=code,period=period,adjust=adjust)))
    @app.tool()
    def get_interval_statistics(code:str,start:str,end:str,adjust:str='qfq',period:str='day')->dict:
        """指定日期区间涨幅/收盘最大回撤/成交量。首根收盘至末根收盘口径；返回实际覆盖范围。"""
        from urllib.parse import urlencode
        return request('/api/interval?'+urlencode(dict(code=code,start=start,end=end,adjust=adjust,period=period)))
    @app.tool()
    def get_watchlist()->dict:
        """查询关注ETF、策略订阅、提醒和最近研究。不返回凭据。"""
        s=request('/api/state')
        return {k:s[k] for k in ('watches','subscriptions','research_runs','events','wechat_configured','groups','metadata','brief','briefs','price_alerts')}
    @app.tool()
    def refresh_research_data()->dict:
        """用户触发整池已收盘原始数据更新，不运行策略或修改样本暴露。异步返回refresh_id；只有updated切换独立新快照。公司行动待核、断源、历史改写、无新完整日线均保留旧版，不假装成功；不接受任意代码/路径。"""
        return request('/api/research/jobs/refresh',{})
    @app.tool()
    def get_research_data_refresh(refresh_id:str)->dict:
        """读取整池更新真实状态和issues。needs_action_review/source_unavailable/history_revision/no_completed_bars等不表示更新成功，active_snapshot_changed标明是否切换。"""
        import re
        if not re.fullmatch('[0-9a-f]{32}',refresh_id):raise ValueError('数据更新编号无效')
        return request('/api/research/jobs/refresh?id='+refresh_id)
    @app.tool()
    def get_profile_research(code:str='holdings')->dict:
        """读取扩展策略池的个人偏好适配、逐ETF与历史滚动验证结果。已看历史不是新独立样本，无自动实盘启用。"""
        from .profile_research import compact
        return compact(request('/api/research/profile'),code)
    @app.tool()
    def get_research_job_capabilities()->dict:
        """查询固定ETF研究任务的29策略/4对照、样本池、截止日、模式及数据包状态。只读，不开始回测或消费新样本。"""
        return request('/api/research/jobs/capabilities')
    @app.tool()
    def plan_research_job(request_config:dict)->dict:
        """数据质量及任务量检查，无收益计算。配置mode=research/applicability/reproduction/confirmation，profile见capabilities，start/end为日期，capital_per_pair每组预算；非confirmation的strategies='all'或固定ID列表。confirmation只传程序selection_id，不传strategies，且须新时间段。"""
        return request('/api/research/jobs/plan',dict(request=request_config))
    @app.tool()
    def submit_research_job(request_config:dict,workers:int=4)->dict:
        """同源后台提交固定研究任务，返回job_id和真实状态。沿用plan_research_job配置；同一冻结任务重复提交不重算。不会启用订阅、发送通知或下单。workers=1..4；get_research_jobs读取进度与摘要。"""
        return request('/api/research/jobs/submit',dict(request=request_config,workers=workers))
    @app.tool()
    def resume_research_job(job_id:str,workers:int=4)->dict:
        """按原job_id、原计划和source.json冻结快照续跑中断任务，复用已完成格子。活动数据更新不会改用新输入；代码/配置变化明确拒绝。仍有本进程或外部OS锁运行者时只读取进度，不重复启动。"""
        from .strategy_pool import sha
        sha(job_id,'研究任务编号')
        return request('/api/research/jobs/resume',dict(job_id=job_id,workers=workers))
    @app.tool()
    def get_research_jobs(job_id:str='')->dict:
        """空编号列任务；传job_id读取冻结请求、进度、真实错误、摘要与选择封存。历史门槛通过不等于已做新时间确认或未来收益。"""
        if job_id:
            from .strategy_pool import sha
            sha(job_id,'研究任务编号')
        return request('/api/research/jobs/job?id='+job_id if job_id else '/api/research/jobs')
    @app.tool()
    def export_research_job(job_id:str)->dict:
        """导出冻结计划、质量检查、状态、摘要、结果和程序选择封存JSON，不启用策略。"""
        from .strategy_pool import sha
        sha(job_id,'研究任务编号')
        return request('/api/research/jobs/export?id='+job_id)
    @app.tool()
    def get_strategy_pool(record_id:str='')->dict:
        """读取只读机器验证记录与固定六门槛。空编号返回列表及导入schema/policy；指定编号返回完整指标、A/B区间、逐项证据与blocked_reason。来源未独立复算，signals=null不表示无信号；不改变旧研究订阅。"""
        if record_id:
            from .strategy_pool import sha
            sha(record_id,'记录编号')
        return request('/api/research/pool'+('?id='+record_id if record_id else ''))
    @app.tool()
    def import_strategy_pool_record(record:dict)->dict:
        """保存strategy-pool-record-1机器验证JSON为不可变只读记录；与网页同一服务端policy重算六门槛，不相信自报passed。缺B评估不能通过；导入不会启用、通知或执行任意规则/AI文本。完整schema见STRATEGY_POOL.md。"""
        return request('/api/research/pool/import',dict(record=record))
    @app.tool()
    def activate_pool_strategy(record_id:str)->dict:
        """独立策略池启用入口。当前尚无经验证固定执行适配器，会明确拒绝；即使导入门槛算术通过也不启用，不改变原有策略订阅。"""
        return request('/api/research/pool/activate',dict(record_id=record_id))
    @app.tool()
    def get_research_capabilities()->dict:
        """查询可回测ETF、默认参数、本机缓存、仓库离线数据集及已保存研究；不会取行情或启动回测。data_modes说明auto/local/online选法。"""
        return request('/api/research/capabilities')
    @app.tool()
    def compare_etf_strategies(code:str,mode:str='pullback',band_atr:float=.5,
                              confirm_days:int=3,hold_days:int=10,target_atr:float=2.,commission:float=.0003,slippage:float=.0002,data_mode:str='auto')->dict:
        """日线回测接近支撑与企稳确认两方案。data_mode=auto先联网更新并保存数据、失败用本地；local只读仓库数据，离线也能创建新回测；online失败报错。结果含来源/截止日期/指纹。标的见get_research_capabilities，不支持任意公式。commission/slippage为小数比例（.0003=万3），与网页同口径。胜率为历史统计。"""
        return compact(request('/api/research/compare',dict(code=code,data_mode=data_mode,config=dict(mode=mode,
            band_atr=band_atr,confirm_days=confirm_days,hold_days=hold_days,target_atr=target_atr,commission=commission,slippage=slippage))))
    @app.tool()
    def get_research(run_id:str,include_data:bool=False)->dict:
        """读取已保存研究的参数、数据指纹、交易和验证结果，无需在线行情。include_data=True返回完整原始日线/净值/信号，默认精简。"""
        if not run_id.isalnum():raise ValueError('研究编号无效。')
        run=request('/api/research/run?id='+run_id)
        return run if include_data else compact(run)
    @app.tool()
    def activate_strategy(run_id:str,variant:str)->dict:
        """用户明确选定已回测方案后启用监控；替换该ETF订阅。variant=near或confirmed。不会下单。"""
        return request('/api/research/activate',dict(run_id=run_id,variant=variant))
    @app.tool()
    def pause_strategy(code:str)->dict:
        """暂停该ETF的策略提醒，保留研究和历史。"""
        return request('/api/research/pause',dict(code=code))
    return app

def main():
    p=argparse.ArgumentParser();p.add_argument('--transport',choices=['stdio','streamable-http'],default='stdio')
    p.add_argument('--backend-port',type=int,default=18765);p.add_argument('--port',type=int,default=18766)
    a=p.parse_args();app=build_server(a.backend_port,a.port)
    app.run(transport=a.transport,**({'host':'127.0.0.1','port':a.port} if a.transport!='stdio' else {}))
if __name__=='__main__':main()
