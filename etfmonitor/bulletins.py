"""Once per weekday. No watchlist or private context leaves this service."""
from datetime import timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit
from urllib.request import urlopen
from xml.etree import ElementTree
from .market import now_cn

FEEDS = (
    ('中国新闻网','https://www.chinanews.com.cn/rss/finance.xml','www.chinanews.com.cn'),
    ('纽约时报经济','https://rss.nytimes.com/services/xml/rss/nyt/Economy.xml','www.nytimes.com'),
)

def parse(blob,source,host,clock):
    if b'<!DOCTYPE' in blob.upper():raise ValueError('unexpected XML')
    start=(clock-timedelta(days=3 if clock.weekday()==0 else 1)).replace(hour=15,minute=0,second=0,microsecond=0)
    found={}
    for item in ElementTree.fromstring(blob).iter('item'):
        link=(item.findtext('link') or '').strip()
        title=' '.join((item.findtext('title') or '').split())[:150]
        if not title or urlsplit(link).netloc!=host or not link.startswith('https://'):continue
        try:at=parsedate_to_datetime(item.findtext('pubDate') or '')
        except (ValueError,TypeError):continue
        if at.tzinfo and start<=at<=clock:
            found[link]=dict(at=at.astimezone(clock.tzinfo).isoformat(),source=source,title=title,link=link)
    return sorted(found.values(),key=lambda row:row['at'],reverse=True)[:3]

def collect(store,clock=None):
    clock=clock or now_cn()
    if clock.weekday()>4 or not '09:00'<=clock.strftime('%H:%M')<'09:15':return
    key='bulletins:'+clock.date().isoformat()
    if store.setting(key):return
    record=dict(as_of=clock.isoformat(),items=[],failed=[])
    for source,url,host in FEEDS:
        try:
            with urlopen(url,timeout=4) as response:
                record['items'].extend(parse(response.read(800000),source,host,clock))
        except Exception:record['failed'].append(source)
    store.set_setting(key,record)
