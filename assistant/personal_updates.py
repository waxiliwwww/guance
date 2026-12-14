"""Meaningful interim results to the owner, using the existing durable outbox."""
import re

def send_update(channel,text,request_id,kind,requires_user=False,*,session_id=""):
    if kind not in ('conclusion','decision','blocked'):raise ValueError('普通进度留在任务记录；只通知可用结论、操作改变或本人必须处理的阻碍')
    if type(requires_user) is not bool:raise ValueError('requires_user须为布尔值')
    if kind in ('decision','blocked') and not requires_user:raise ValueError('能自行补齐的缺项应继续执行，不通知本人来推进')
    if channel not in ('weixin','qq'):raise ValueError('仅支持本人已绑定的微信或QQ')
    if not isinstance(text,str) or not 1<=len(text.strip())<=1500:raise ValueError('更新正文须为1至1500字')
    if not isinstance(request_id,str) or not re.fullmatch(r'[A-Za-z0-9._:-]{1,80}',request_id):raise ValueError('request_id须为稳定唯一的短标识')
    if session_id:
        import runtime_client
        active=next((job for job in runtime_client.jobs(session_id) if job['status']=='running'),None)
        origin=((active or {}).get('idempotency_key') or '').partition(':')[0]
        if origin in ('weixin','qq') and channel!=origin:
            raise ValueError('任务更新请发回发起任务的原聊天')
    import notifications
    return {'delivery':notifications.deliver('agent-update:'+request_id,text,(channel,),history_channel=channel)}
