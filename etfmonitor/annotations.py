"""AI-authored chart levels and sourced news; display records, never order signals."""
import uuid,math
from datetime import datetime
from urllib.parse import urlparse
from .market import now_cn,symbol_for,CN

KINDS=('entry_zone','exit_zone','support','resistance','news')
class Annotations:
    def __init__(self,monitor):self.m=monitor
    def list(self):return self.m.store.setting('chart_annotations',[])
    def save(self,d):
        with self.m.lock:
            rows=self.list();old=next((a for a in rows if a['id']==d.get('id')),None)
            if d.get('id') and not old:raise ValueError('标注不存在')
            if d.get('delete'):
                self.m.store.set_setting('chart_annotations',[a for a in rows if a['id']!=d['id']]);return {'ok':True}
            code=d.get('code','');symbol_for(code);kind=d.get('kind')
            if kind not in KINDS:raise ValueError('标注类型无效')
            def txt(key,maxlen,default=''):
                value=d.get(key,default)
                if not isinstance(value,str) or not 1<=len(value.strip())<=maxlen:raise ValueError(key+'长度无效')
                return value.strip()
            a=dict(id=old['id'] if old else uuid.uuid4().hex,code=code,kind=kind,title=txt('title',60),body=txt('body',5000),source=txt('source',100,'外部智能体'),created=old['created'] if old else now_cn().isoformat(),updated=now_cn().isoformat(),revision=(old or {}).get('revision',0)+1)
            if kind=='news':
                url=txt('source_url',1500);parsed=urlparse(url)
                if parsed.scheme not in ('https','http') or not parsed.hostname or parsed.username or parsed.password:raise ValueError('消息需要可核验的http/https来源链接')
                stamp=datetime.fromisoformat(txt('published_at',40))
                if stamp.tzinfo is None:raise ValueError('发布时间必须包含时区')
                if (stamp-now_cn()).total_seconds()>60:raise ValueError('发布时间不能在未来')
                impact=d.get('impact','unknown')
                if impact not in ('positive','negative','neutral','unknown'):raise ValueError('消息影响需为positive/negative/neutral/unknown，属于分析判断')
                a.update(impact=impact,source_url=url,published_at=stamp.astimezone(CN).isoformat())
            else:
                basis=d.get('basis','change_pct');low=d.get('low');high=d.get('high',low)
                if basis not in ('change_pct','price') or any(type(v) not in (int,float) or not math.isfinite(v) for v in (low,high)) or low>high:raise ValueError('区间需要有限数值，且low<=high')
                if basis=='price' and low<=0 or basis=='change_pct' and not -99<low<=high<=100:raise ValueError('区间数值超出范围')
                day=d.get('reference_date') or now_cn().date().isoformat();datetime.strptime(day,'%Y-%m-%d')
                end=d.get('expires') or day;datetime.strptime(end,'%Y-%m-%d')
                if end<day:raise ValueError('到期日不能早于参考日期')
                a.update(basis=basis,low=low,high=high,reference_date=day,expires=end)
                if basis=='change_pct':
                    q=self.m.store.cache(code).get('quote') or self.m.market.quote(code)
                    if q['date']!=day:raise ValueError('缺少参考日的已核验昨收，请显式提供正确参考日或价格区间')
                    if type(q.get('previous')) not in (int,float) or not math.isfinite(q['previous']) or q['previous']<=0:raise ValueError('昨收基准无效')
                    a['previous']=q['previous'];a['reference_quote_time']=q['timestamp']
            if len(rows)>=300 and not old:raise ValueError('最多保存300条图上标注，请整理旧记录')
            if old:self.m.store.set_setting('chart_annotation_history:'+old['id']+':'+str(old['revision']),old)
            self.m.store.set_setting('chart_annotations',[a]+[x for x in rows if x['id']!=a['id']]);return a
