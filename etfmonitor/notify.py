"""WeChat transport; Windows DPAPI protects the token at rest."""
import ctypes
import json
import os
from pathlib import Path
from urllib.request import Request,urlopen

class Blob(ctypes.Structure):
    _fields_=[('size',ctypes.c_ulong),('data',ctypes.POINTER(ctypes.c_ubyte))]

def protect(raw,decrypt=False):
    if os.name!='nt':raise ValueError('本地密钥保存目前只支持 Windows；其他系统请使用 ETF_PUSHPLUS_TOKEN 环境变量。')
    buffer=ctypes.create_string_buffer(raw)
    inp=Blob(len(raw),ctypes.cast(buffer,ctypes.POINTER(ctypes.c_ubyte)));out=Blob()
    fn=ctypes.windll.crypt32.CryptUnprotectData if decrypt else ctypes.windll.crypt32.CryptProtectData
    if not fn(ctypes.byref(inp),None,None,None,None,0,ctypes.byref(out)):
        raise ValueError('系统密钥保护失败，请在当前 Windows 账户重新保存。')
    try:return ctypes.string_at(out.data,out.size)
    finally:ctypes.windll.kernel32.LocalFree(out.data)

class PushPlus:
    def __init__(self,directory):self.path=Path(directory)/'pushplus.dpapi'
    def token(self):
        env=os.environ.get('ETF_PUSHPLUS_TOKEN','')
        if env:return env
        if not self.path.exists():return ''
        return protect(self.path.read_bytes(),True).decode()
    def configured(self):return bool(os.environ.get('ETF_PUSHPLUS_TOKEN') or self.path.exists())
    def save(self,token):
        if os.environ.get('ETF_PUSHPLUS_TOKEN'):raise ValueError('当前使用环境变量密钥，请先移除 ETF_PUSHPLUS_TOKEN 再在页面保存。')
        if not isinstance(token,str) or not token or len(token)>256 or any(c.isspace() for c in token):raise ValueError('请输入有效 token，不包含空格。')
        encrypted=protect(token.encode())
        temporary=self.path.with_suffix('.tmp');temporary.write_bytes(encrypted);temporary.replace(self.path)
    def clear(self):
        if os.environ.get('ETF_PUSHPLUS_TOKEN'):raise ValueError('当前使用环境变量密钥，页面无法清除；请先移除 ETF_PUSHPLUS_TOKEN。')
        self.path.unlink(missing_ok=True)
    def send(self,title,content):
        token=self.token()
        if not token:return '未配置','请先在微信设置中保存 PushPlus token'
        body=json.dumps(dict(token=token,title=title,content=content,template='txt',channel='wechat'),ensure_ascii=False).encode()
        request=Request('https://www.pushplus.plus/send',data=body,headers={'Content-Type':'application/json'},method='POST')
        try:
            with urlopen(request,timeout=12) as response:result=json.loads(response.read(100_000))
        except Exception:
            # Never log a request, token, or URL with a secret. Timeouts can be ambiguous.
            return '结果未知','请求未取得明确回执；请检查微信，不自动重发以免重复'
        if result.get('code')==200:
            return '平台已接收','PushPlus 已接收，微信实际送达请在手机确认；编号 '+str(result.get('data',''))[:100]
        return '发送失败','PushPlus 返回错误码 '+str(result.get('code','未知'))+'；请检查账号、额度与微信绑定'
