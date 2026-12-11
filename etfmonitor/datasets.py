"""Portable public daily datasets; never contains watchlists, plans or credentials."""
import hashlib,json,os,tempfile
from pathlib import Path
from datetime import date
from .market import validate_prices,symbol_for,now_cn

def fingerprint(bars):
    return hashlib.sha256(json.dumps(bars,sort_keys=True,ensure_ascii=False,allow_nan=False).encode()).hexdigest()

def normalize(bars):
    result=[]
    for raw in bars:
        row={k:raw[k] for k in ('date','open','close','high','low','volume','price_basis')}
        date.fromisoformat(row['date'])
        if row['price_basis'] not in ('qfqday','day'):raise ValueError('研究数据仅支持明确的前复权或未复权日线。')
        validate_prices(row);result.append(row)
    dates=[b['date'] for b in result]
    if not result or dates!=sorted(set(dates)) or len({b['price_basis'] for b in result})!=1:raise ValueError('数据集日期重复、乱序或复权口径混杂。')
    return result

class DailyDatasets:
    def __init__(self,directory):self.directory=Path(directory)
    def path(self,code):symbol_for(code);return self.directory/(code+'.json')
    def load(self,code):
        path=self.path(code)
        if not path.is_file():raise ValueError('本机没有 '+code+' 的离线日线数据，请联网更新一次。')
        d=json.loads(path.read_text(encoding='utf-8'))
        bars=normalize(d['bars'])
        if d.get('schema')!=1 or d.get('code')!=code or d.get('frequency')!='1d' or d.get('sha256')!=fingerprint(bars) or d.get('count')!=len(bars) or d.get('start')!=bars[0]['date'] or d.get('end')!=bars[-1]['date'] or d.get('price_basis')!=bars[0]['price_basis']:raise ValueError('数据集标的、范围或校验指纹不一致，已停止回测。')
        return d
    def save(self,code,bars,source):
        bars=normalize(bars)
        if any(b['date']>=now_cn().date().isoformat() for b in bars):raise ValueError('离线研究数据只保存已完成日线，不含当日或未来条。')
        d=dict(schema=1,code=code,frequency='1d',source=source,source_url='https://web.ifzq.gtimg.cn/appstock/app/fqkline/get',fetched_at=now_cn().isoformat(),price_basis=bars[0]['price_basis'],count=len(bars),start=bars[0]['date'],end=bars[-1]['date'],sha256=fingerprint(bars),bars=bars)
        self.directory.mkdir(parents=True,exist_ok=True)
        fd,tmp=tempfile.mkstemp(prefix='.'+code+'-',suffix='.tmp',dir=self.directory)
        try:
            with os.fdopen(fd,'w',encoding='utf-8') as f:json.dump(d,f,ensure_ascii=False,allow_nan=False,separators=(',',':'))
            os.replace(tmp,self.path(code))
        finally:
            if os.path.exists(tmp):os.unlink(tmp)
        return d
    def inventory(self,codes):
        result=[]
        for code in codes:
            if not self.path(code).exists():continue
            try:
                d=self.load(code);result.append({k:v for k,v in d.items() if k!='bars'})
            except (ValueError,KeyError,TypeError) as e:result.append(dict(code=code,error=str(e),available=False))
        return result
