"""Meaningful interim results to the owner, using the existing durable outbox."""
import re

def send_update(channel,text,request_id):
    if channel not in ('weixin','qq'):raise ValueError('仅支持本人已绑定的微信或QQ')
    if not isinstance(text,str) or not 1<=len(text.strip())<=1500:raise ValueError('更新正文须为1至1500字')
    if not isinstance(request_id,str) or not re.fullmatch(r'[A-Za-z0-9._:-]{1,80}',request_id):raise ValueError('request_id须为稳定唯一的短标识')
    import notifications
    return {'delivery':notifications.deliver('agent-update:'+request_id,text,(channel,),history_channel=channel)}
