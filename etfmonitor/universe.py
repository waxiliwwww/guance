"""Bounded full-market discovery separate from watchlist polling."""
import json,math,time,threading
from pathlib import Path
from .market import now_cn,get_text,symbol_for,instrument_type

class Universe:
    def __init__(self,monitor):self.monitor=monitor;self.lock=threading.Lock()
    def catalogue(self,refresh=False):
        path=self.monitor.store.directory/'universe.json'
        if path.exists() and not refresh:
            d=json.loads(path.read_text(encoding='utf-8'))
            if d['date']==now_cn().date().isoformat():return d
        from eltdx import TdxClient
        client=TdxClient(timeout=6);rows=[];counts={}
        try:
            for market in ('sh','sz'):
                total=client.codes.count(market);seen=set();offset=0
                if not isinstance(total,int) or not 100<total<100000:raise ValueError('证券目录总数无效')
                while offset<total:
                    if self.monitor.stop.is_set():raise ValueError('后台正在退出')
                    page=client.codes.list(market,start=offset,limit=1600)
                    if not page:raise ValueError('证券目录分页缺失')
                    before=len(seen)
                    for r in page:
                        seen.add(r.code)
                        try:
                            kind=instrument_type(r.code)
                            if symbol_for(r.code)[:2]!=market:continue
                            # Includes fund candidates; Tencent's ETF-name validation below
                            # rejects LOF/closed funds rather than treating them as ETFs.
                            rows.append(dict(code=r.code,name=r.name,kind=kind,market=market))
                        except ValueError:continue
                    if len(seen)==before:raise ValueError('证券目录重复分页')
                    offset+=len(page)
                if len(seen)!=total:raise ValueError('证券目录存在重复或缺失，不能声明全市场覆盖')
                counts[market]=dict(reported=total,received=offset,unique=len(seen))
        finally:client.close()
        rows=list({r['code']:r for r in rows}.values())
        d=dict(date=now_cn().date().isoformat(),fetched_at=now_cn().isoformat(),rows=rows,counts=counts,source='通达信沪深证券目录；基金候选再按腾讯ETF名称核验')
        tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(d,ensure_ascii=False),encoding='utf-8');tmp.replace(path);return d
    def quotes(self,codes):
        import re
        raw=get_text('https://qt.gtimg.cn/q='+','.join(symbol_for(c) for c in codes),'gbk');quotes={};errors={}
        parsed={symbol:fields.split('~') for symbol,fields in re.findall(r'v_([a-z]+\d+)="([^"]+)"',raw)}
        for code in codes:
            try:quotes[code]=self.monitor.market.parse_quote(code,parsed.get(symbol_for(code),[]))
            except (ValueError,IndexError,TypeError) as e:errors[code]=str(e)
        return quotes,errors
