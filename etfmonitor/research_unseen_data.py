"""Input-only acquisition for a predeclared unseen-instrument study.

Never calculates strategy outcomes or returns; emits dates/counts/quality only.
"""
import argparse
import concurrent.futures
import json
from pathlib import Path
from urllib.parse import urlencode
from . import market
from . import research_snapshot
from . import research_protocol as p

def acquire_one(args):
    code,name,plan,root,calendar=args;root=Path(root);folder=root/code;folder.mkdir(parents=True,exist_ok=True)
    issues=[];evidence=[]
    try:
        q=dict(secid=('1.' if code.startswith('5') else '0.')+code,klt=101,fqt=0,beg=plan['raw_begin'].replace('-',''),end=plan['cutoff'].replace('-',''),lmt=10000,
            fields1='f1,f2,f3,f4,f5,f6',fields2='f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61')
        url='https://push2his.eastmoney.com/api/qt/stock/kline/get?'+urlencode(q);rawfile=folder/'raw-source.json'
        if not rawfile.exists():rawfile.write_text(market.get_text(url),encoding='utf8')
        data=p.load(rawfile)['data']
        if not data or data['code']!=code:raise ValueError('行情代码不符或无数据')
        rows=[]
        for line in data['klines']:
            z=line.split(',');row=dict(date=z[0],open=float(z[1]),close=float(z[2]),high=float(z[3]),low=float(z[4]),volume=float(z[5]),price_basis='day')
            market.validate_prices(row)
            if plan['raw_begin']<=row['date']<=plan['cutoff']:rows.append(row)
        dates=[r['date'] for r in rows]
        if not rows or dates!=sorted(set(dates)) or dates[-1]!=plan['cutoff']:raise ValueError('日线时间范围或顺序错误')
        if dates[0]>=plan['training'][0]:issues.append('首个交易日较晚，无法提供声明的训练历史')
        missing=sorted(d for d in calendar if dates[0]<=d<=plan['cutoff'] and d not in set(dates))
        if missing:issues.append('未核实的交易日缺口')
        evidence.append(dict(url=url,file=rawfile.name,sha256=p.filehash(rawfile)))
        qqurl='https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param='+market.symbol_for(code)+',day,,,640,'
        qqfile=folder/'second-source.json'
        if not qqfile.exists():qqfile.write_text(market.get_text(qqurl),encoding='utf8')
        qq=p.load(qqfile)['data'][market.symbol_for(code)]['day'];by={r['date']:r for r in rows};diff=[];compared=0
        for z in qq:
            if z[0] in by:
                compared+=1
                if any(abs(by[z[0]][key]-float(z[i]))>.00101 for key,i in [('open',1),('close',2),('high',3),('low',4)]):diff.append(z[0])
        if compared<200 or diff:issues.append('第二行情源交叉核对不足或不一致')
        actionfile=folder/'actions-source.html';actionurl='https://fundf10.eastmoney.com/fhsp_'+code+'.html'
        if not actionfile.exists():actionfile.write_text(market.get_text(actionurl),encoding='utf8')
        actions=research_snapshot.parse_action_page(code,actionfile.read_text(encoding='utf8'),actionurl)
        if not actions['complete']:issues.append('公司行动来源不完整')
        active_splits=[e for e in actions['splits'] if dates[0]<=e['date']<=plan['cutoff']]
        if active_splits:issues.append('区间内折算需官方精度和取整证据')
        clean=dict(dividends=actions['dividends'],splits=actions['splits'])
        p.save(folder/'data.json',dict(code=code,name=name,source='Eastmoney raw; Tencent crosscheck',series=dict(raw=rows)))
        p.save(folder/'actions.json',clean)
        report=dict(code=code,name=name,status='ready' if not issues else 'needs_review',rows=len(rows),first=dates[0],last=dates[-1],missing=missing,compared=compared,mismatched_dates=diff,dividends=len(actions['dividends']),active_splits=active_splits,issues=issues,evidence=evidence,actions_source=actionurl,actions_source_sha256=p.filehash(actionfile),data_sha256=p.filehash(folder/'data.json'))
    except Exception as error:report=dict(code=code,name=name,status='source_error',issues=[str(error)])
    p.save(folder/'quality.json',report);return report

def acquire(plan_file,output,snapshot):
    plan=p.load(plan_file);root=Path(output);root.mkdir(parents=True,exist_ok=True)
    m=p.load(Path(snapshot)/'manifest.json');raw=p.load(Path(snapshot)/m['assets'][m['bond']]['file'])['series']['raw'];calendar=[r['date'] for r in raw]
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        reports=list(pool.map(acquire_one,[(code,name,plan,str(root),calendar) for code,name in plan['codes'].items()]))
    p.save(root/'quality.json',dict(sample_plan_sha256=p.filehash(plan_file),strategy_evaluations=0,assets=reports))
    for r in reports:print(json.dumps({k:r[k] for k in ['code','status','rows','first','last','missing','dividends','active_splits','issues'] if k in r},ensure_ascii=False),flush=True)

if __name__=='__main__':
    cli=argparse.ArgumentParser();cli.add_argument('--plan',required=True);cli.add_argument('--output',required=True);cli.add_argument('--snapshot',default='datasets/research_v2');a=cli.parse_args();acquire(a.plan,a.output,a.snapshot)
