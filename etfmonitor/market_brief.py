"""Two bounded public snapshots. No portfolio or model calls on the network."""
import json,math,re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timedelta
from urllib.request import Request,urlopen
from .market import CN,now_cn
from .market_context import indices,breadth

DIRECTORY='https://data.eastmoney.com/bkzj/'
DETAIL={'BK1326':'半导体设备'}
# Only comparable A-share themes. Gold miners do not represent bullion.
PEERS={'159516':'半导体设备','515880':'通信设备'}
TOPICS={'半导体设备':'半导体|芯片|光刻机|晶圆','通信设备':'光模块|光通信|通信设备|算力网络|光互联',
        '黄金':'金价|现货黄金|美联储利率','创新药':'创新药|药品审批|医保谈判'}
CATALYST='出口许可|出口管制|制裁|关税|禁令|落地|获批|降息|加息|订单|中标|集采|招标|扩产|政策|监管'
URL='https://push2.eastmoney.com/api/qt/ulist.np/get?fltt=2&fields=f12,f14,f3,f62,f124&secids='
WIRE='https://np-listapi.eastmoney.com/comm/web/getFastNewsList?client=web&biz=web_724&fastColumn=102&pageSize=200&sortEnd='

def fetch(url):
    with urlopen(Request(url,headers={'User-Agent':'Mozilla/5.0'}),timeout=6) as resp:
        return json.load(resp)['data']

def industry_list():
    from .market import get_text
    html=get_text(DIRECTORY)
    block=html.split('pop-cont')[1]
    names=dict(re.findall(r'/bkzj/(BK[0-9]+)\.html">([^<]+)',block))
    if not 50<=len(names)<=500 or names.get('BK1036')!='半导体' or '北京板块' in names:
        raise ValueError('行业目录不完整')
    return names

def sectors(clock,universe):
    data=[]
    names={**universe,**DETAIL}
    keys=list(names)
    for i in range(0,len(keys),80):
        try:
            page=fetch(URL+','.join('90.'+k for k in keys[i:i+80]))['diff']
            data.extend(page.values() if isinstance(page,dict) else page)
        except (KeyError,ValueError,OSError,TypeError):continue
    rows={}
    for x in data:
        label=names.get(x.get('f12'))
        if not label or label!=x.get('f14'):continue
        if not all(type(x.get(k)) in (float,int) and math.isfinite(x[k]) for k in ('f3','f62','f124')):continue
        at=datetime.fromtimestamp(x['f124'],CN)
        if at>clock or at.hour<15:continue
        rows[label]=dict(pct=x['f3'],flow=x['f62']/1e8,at=at.isoformat(),code=x['f12'])
    return rows

def headlines(clock,morning,universe=None):
    topics=dict(TOPICS)
    for label in (universe or {}).values():
        keyword=label.rstrip('ⅡⅢ')
        if len(keyword)>=2:topics.setdefault(label,re.escape(keyword))
    start=(clock-timedelta(days=3 if clock.weekday()==0 else 1)).replace(hour=15,minute=0,second=0,microsecond=0) if morning else clock.replace(hour=9,minute=15,second=0,microsecond=0)
    cursor=str(int(clock.timestamp()*1000000))
    found={}
    for _ in range(3):
        data=fetch(WIRE+cursor+'&req_trace=1&pageNo=1')
        rows=data['fastNewsList']
        for x in rows:
            at=datetime.strptime(x['showTime'],'%Y-%m-%d %H:%M:%S').replace(tzinfo=CN)
            title=x.get('title') or ''
            if not start<=at<=clock or not re.fullmatch(r'\d{18}',x['code']) or not re.search(CATALYST,title):continue
            for name,pattern in topics.items():
                if re.search(pattern,title) and name not in found and len(title)<=65:
                    found[name]=dict(title=title,at=at.isoformat(),source='东方财富快讯',
                                     link='https://finance.eastmoney.com/a/'+x['code']+'.html')
        nxt=data.get('sortEnd')
        if not rows or at<start or not nxt or str(nxt)==cursor:break
        cursor=str(nxt)
    return found

def overseas(clock):
    url='https://qt.gtimg.cn/q=us.IXIC,usSOXX'
    with urlopen(Request(url,headers={'User-Agent':'Mozilla/5.0'}),timeout=6) as resp:
        raw=resp.read(30000).decode('gbk')
    day=(clock-timedelta(days=3 if clock.weekday()==0 else 1)).date().isoformat()
    result={}
    for code,label in [('us.IXIC','纳指'),('usSOXX','美股半导体 ETF SOXX')]:
        row=re.search('v_'+re.escape(code)+r'="([^"]+)"',raw)
        if not row:continue
        f=row[1].split('~')
        if len(f)<31 or f[30][:10]!=day or not '16:00'<=f[30][11:16]<'20:00':continue
        close,prior=float(f[3]),float(f[4])
        if all(math.isfinite(x) and x>0 for x in (close,prior)):
            result[label]=round((close/prior-1)*100,2)
    return result

def capture(clock,morning):
    result=dict(as_of=clock.isoformat(),failed=[])
    try:universe=industry_list()
    except Exception:
        universe={}
        result['failed'].append('directory')
    result['universe']=universe
    calls={'market':lambda:indices(False),'breadth':breadth,'groups':lambda:sectors(clock,universe),
           'news':lambda:headlines(clock,morning,universe)}
    if morning:calls['us']=lambda:overseas(clock)
    with ThreadPoolExecutor(5) as pool:
        futures={k:pool.submit(fn) for k,fn in calls.items()}
        for k,f in futures.items():
            try:result[k]=f.result()
            except Exception:result['failed'].append(k)
    return result

def collect(store,clock=None):
    clock=clock or now_cn()
    if clock.weekday()>4:return
    hm=clock.strftime('%H:%M')
    if '09:10'<=hm<'09:15':slot='morning'
    elif '15:05'<=hm<'15:10':slot='close'
    else:return
    key=f'market-brief:{clock.date()}:{slot}'
    if store.setting(key):return
    store.set_setting(key,capture(clock,slot=='morning'))

def attach(store,day,key,r):
    snap=store.setting(f'market-brief:{day}:{key}') or {}
    if not snap or (snap['as_of']>r['created'] and not snap.get('retrospective')):return
    baseline=snap
    if key=='morning':
        with store.connect() as db:
            row=db.execute("SELECT value FROM settings WHERE key LIKE 'market-brief:____-__-__:close' AND key<? ORDER BY key DESC LIMIT 1",('market-brief:'+day+':close',)).fetchone()
        if row:
            last=json.loads(row[0])
            if last.get('market',{}).get('date','')>=snap.get('market',{}).get('date','') or snap.get('market',{}).get('date')==day:
                baseline=last
    supplement=store.setting('industry-close:'+baseline.get('market',{}).get('date','')) if key=='morning' else None
    if isinstance(supplement,dict) and supplement.get('universe') and supplement.get('as_of','')<=snap['as_of']:
        baseline={**baseline,'groups':{**baseline.get('groups',{}),**supplement['groups']},'universe':supplement['universe']}
    codes={x['code'] for k in ('quotes','focus','deferred','issues') for x in r.get(k,[])}
    if not codes:codes={x['code'] for x in store.watches()}
    signals={}
    lines,links=interpret(day,key,baseline,snap.get('news',{}),codes,snap['as_of'],signals)
    r['signals']=signals
    if key=='morning' and snap.get('us'):
        us=snap['us']
        note='隔夜 · '+'，'.join(f'{k} {v:+.2f}%' for k,v in us.items())
        if '159516' in codes and len(us)==2:
            note+='。开盘看国内设备股能否比科创50更强'
        lines.insert(0,note+'。')
    if key=='close':
        pre=store.setting('node_brief:'+day+':09:15') or {}
        previous=pre.get('sector_checks',{})
        for name in PEERS.values():
            current=snap.get('groups',{}).get(name)
            old=previous.get(name)
            if not old or not current or current['at'][:10]!=day:continue
            if old['flow']*current['flow']<0:
                change='由净流入转为净流出' if old['flow']>0 else '由净流出转为净流入'
                lines=[line.replace(name+' ',name+'资金'+change+'，板块 ') if '（' in line and name+' ' in line else line for line in lines]
    r['sector_checks']=baseline.get('groups',{})
    r.update(context_lines=lines,context_links=links,context_at=snap['as_of'],
             reconstructed=bool(snap.get('retrospective')))

def interpret(day,key,baseline,news,codes,cutoff,signals=None):
    morning=key=='morning'
    clock=datetime.fromisoformat(cutoff)
    dates=[x['at'][:10] for x in baseline.get('groups',{}).values() if x['at'][:10]<day]
    if morning:dates.append(baseline.get('market',{}).get('date',''))
    date=max((d for d in dates if d<day),default='') if morning else day
    if not date or (clock.date()-datetime.fromisoformat(date).date()).days>4:date='-'
    indexes={x['symbol']:x['change_pct'] for x in baseline.get('market',{}).get('rows',[])
             if x['timestamp'][:10]==date and '15:00'<=x['timestamp'][11:16] and x['timestamp']<=cutoff}
    sh=indexes.get('sh000001')
    tech=indexes.get('sh000688')
    b=baseline.get('breadth',{})
    lines=[];links=[]
    if sh is not None:
        tone=f'上证 {sh:+.2f}%'
        if b.get('date')==date and b['up']+b['down']:
            ratio=b['up']/(b['up']+b['down'])
            tone+=f'，涨跌个股中 {ratio:.0%} 上涨'
            if sh>0 and ratio<.45:tone+='，指数上涨但多数个股走弱'
        if tech is not None and tech*sh<0:tone+=f'，科创50 却跌 {abs(tech):.2f}%' if tech<0 else f'，科创50 逆势涨 {tech:.2f}%'
        lines.append((date[5:]+' 收盘 · ' if morning else '')+tone+'。')
    groups={k:g for k,g in baseline.get('groups',{}).items() if g['at'][:10]==date and g['at']<=cutoff}
    peers=[v for c,v in PEERS.items() if c in codes]
    active=peers+(['黄金'] if codes&{'518850','518880'} else [])+(['创新药'] if '513120' in codes else [])
    ranked=[]
    for name,g in groups.items():
        pct,flow=g['pct'],g['flow']
        if abs(flow)<.01 or sh is None:continue
        if pct>max(sh,0) and flow>0:tag='机会观察';wait='看能否继续跑赢上证且保持净流入'
        elif pct<min(sh,0) and flow<0:tag='风险';wait='先看净流出能否收窄、相对跌幅能否缩小'
        elif pct>0 and flow<0:tag='背离';wait='上涨缺少大单配合，等资金转正'
        elif pct<0 and flow>0:tag='分歧';wait='有资金流入，仍需板块转强'
        else:continue
        ranked.append((name in peers,abs(pct-sh),name,tag,wait))
    universe=set(baseline.get('universe',{}).values())
    available=universe.intersection(groups)
    candidates=[x for x in ranked if x[2] in available]
    picks=[]
    if universe:
        lines.append(f'行业扫描 · {len(available)}/{len(universe)}，括号为主力净流向')
    # Equal weight for price leadership and absolute net flow rank within each side.
    for side in ('机会观察','风险'):
        pool=[x for x in candidates if x[3]==side]
        if not pool:continue
        def score(x):
            name=x[2]
            strength=sum(y[1]>x[1] for y in pool)
            flow=sum(abs(groups[y[2]]['flow'])>abs(groups[name]['flow']) for y in pool)
            return (strength+flow,strength,name)
        pool=sorted(pool,key=score)
        chosen=pool[:2 if side=='机会观察' else 1]
        picks.extend(x[2] for x in chosen)
        if signals is not None:signals[side]=[x[2] for x in chosen]
        def label(x):
            g=groups[x[2]]
            return f"{x[2]} {g['pct']:+.2f}%（{g['flow']:+.2f} 亿）"
        prefix=('开盘验证' if morning else '机会观察') if side=='机会观察' else '资金流出风险'
        lines.append(prefix+' · '+'、'.join(map(label,chosen)))
    if universe and available and sh is not None and not any(x[3]=='机会观察' for x in candidates):
        lines.append('有效行业中没有同时上涨、跑赢上证且主力净流入的方向。')
    if signals is not None:
        signals['date']=date
        signals['qualified']=[x[2] for x in candidates if x[3]=='机会观察']
        signals['checked']=sorted(available) if sh is not None else []
    personal=[x for x in ranked if x[0]]
    if personal:
        notes=[]
        for _,_,name,tag,wait in personal:
            if name in picks:continue
            g=groups[name]
            notes.append(f"{name} {g['pct']:+.2f}%（{g['flow']:+.2f} 亿）")
        if notes:lines.append('自选关联 · '+'、'.join(notes))
    if picks and any(x[3]=='机会观察' for x in candidates):
        lines.append('后续看强势行业能否继续跑赢上证、主力保持净流入。')
    for name in dict.fromkeys(picks+active):
        item=news.get(name)
        if not item or item['at']>cutoff or (not morning and (item['at'][:10]!=day or item['at'][11:16]>'15:10')):continue
        title=item['title']
        if any(k in title for k in ('出口许可','出口管制','制裁')) and name in groups:
            if groups[name]['flow']<0 and groups[name]['pct']<0:
                lines.append(f"政策风险 · {item['at'][11:16]} {title}。板块已偏弱，先核对限制范围和供应商敞口。")
                links.append(item)
                break
        check={'黄金':'看金价与利率预期是否同向变化','创新药':'核对受影响的药品和公司','通信设备':'看是否转成设备订单','半导体设备':'核对涉及的设备和供应商'}.get(name,'观察板块与资金是否同步走强')
        lines.append(f"消息 · {item['at'][11:16]} {title}。{check}。")
        links.append(item)
        break
    return lines,links
