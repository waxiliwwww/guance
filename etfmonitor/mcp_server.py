"""MCP adapter for the running local service; one database/monitoring owner."""
import argparse
import json
from . import __version__
from urllib.request import Request,urlopen

def build_server(port=18765,mcp_port=18766):
    from mcp.server.mcpserver import MCPServer
    app=MCPServer('ETF研究与观察',version=__version__)
    base=f'http://127.0.0.1:{int(port)}'
    def request(path,data=None):
        headers={}
        if data is not None:
            with urlopen(base+'/api/state',timeout=5) as r:state=json.load(r)
            if state.get('app_id')!='local.etf.observer':raise ValueError('目标不是ETF观察服务。')
            headers={'Content-Type':'application/json','X-App-Token':state['csrf']}
        req=Request(base+path,data=json.dumps(data).encode() if data is not None else None,headers=headers)
        with urlopen(req,timeout=120) as r:return json.load(r)
    def compact(run):
        return {**{k:v for k,v in run.items() if k not in ('bars','variants')},
                'variants':[{**v,'development':{k:x for k,x in v['development'].items() if k not in ('equity','signals')},
                                   'validation':{k:x for k,x in v['validation'].items() if k not in ('equity','signals')}} for v in run['variants']],
                'chart_url':base+'/research'}
    @app.tool()
    def get_market_context()->dict:
        """主要指数、市场涨跌家数、行业强弱。分项返回来源、可用性、日期精度；行业源未提供行情时间，不冒充实时。"""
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
        """真实K线及10种指标，带时间/复权/来源。period=intraday,1,5,15,30,60,day,week,month,year。未完成K线不可冒充收盘信号。"""
        from urllib.parse import urlencode
        return request('/api/chart?'+urlencode(dict(code=code,period=period,adjust=adjust)))
    @app.tool()
    def get_interval_statistics(code:str,start:str,end:str,adjust:str='qfq')->dict:
        """指定日期区间涨幅/收盘最大回撤/成交量。首根收盘至末根收盘口径；返回实际覆盖范围。"""
        from urllib.parse import urlencode
        return request('/api/interval?'+urlencode(dict(code=code,start=start,end=end,adjust=adjust)))
    @app.tool()
    def get_watchlist()->dict:
        """查询关注ETF、策略订阅、提醒和最近研究。不返回凭据。"""
        s=request('/api/state')
        return {k:s[k] for k in ('watches','subscriptions','research_runs','events','wechat_configured','groups','metadata','brief','briefs','price_alerts')}
    @app.tool()
    def compare_etf_strategies(code:str,mode:str='pullback',band_atr:float=.5,
                              confirm_days:int=3,hold_days:int=10,target_atr:float=2.)->dict:
        """回测接近支撑与企稳确认两方案，保存不可变记录。胜率为历史统计，不是预测概率。"""
        return compact(request('/api/research/compare',dict(code=code,config=dict(mode=mode,
            band_atr=band_atr,confirm_days=confirm_days,hold_days=hold_days,target_atr=target_atr))))
    @app.tool()
    def get_research(run_id:str)->dict:
        """读取一次已保存研究的参数、数据指纹、交易记录和验证结果。"""
        if not run_id.isalnum():raise ValueError('研究编号无效。')
        return compact(request('/api/research/run?id='+run_id))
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
