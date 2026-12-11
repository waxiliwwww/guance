"""Bounded HTTPS to official media hosts; no credentials, redirects rechecked.

The RFC2544 fake-IP exception matches the official QQBot media policy for local
transparent proxies. It applies only to allowlisted Tencent CDN names, never to
literal IPs or RFC1918/loopback/link-local/metadata targets.
"""
import http.client
import ipaddress
import socket
import ssl
import time
from urllib.parse import urlsplit, urljoin

WEIXIN_HOSTS = ('novac2c.cdn.weixin.qq.com',)
QQ_SUFFIXES = ('qpic.cn', 'qq.com', 'weiyun.com', 'qq.com.cn', 'ugcimg.cn',
               'myqcloud.com', 'tencentcos.cn', 'tencentcos.com')
BENCHMARK = ipaddress.ip_network('198.18.0.0/15')

class MediaTransferError(ValueError):
    pass

def destination(url, channel):
    parsed = urlsplit(url)
    host = (parsed.hostname or '').lower().rstrip('.')
    if parsed.scheme != 'https' or parsed.username or parsed.password or parsed.port not in (None, 443):
        raise MediaTransferError('media_https_required')
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise MediaTransferError('media_literal_ip_forbidden')
    allowed = host in WEIXIN_HOSTS if channel == 'weixin' else any(host == suffix or host.endswith('.' + suffix) for suffix in QQ_SUFFIXES) if channel == 'qq' else False
    if not allowed:
        raise MediaTransferError('media_host_not_allowed')
    addresses = list(dict.fromkeys(info[4][0] for info in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)))
    if not addresses:
        raise MediaTransferError('media_dns_empty')
    for address in addresses:
        ip = ipaddress.ip_address(address)
        if not ip.is_global and not (ip.version == 4 and ip in BENCHMARK):
            raise MediaTransferError('media_private_address_forbidden')
    return parsed, host, addresses

class PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host, address, timeout):
        super().__init__(host, timeout=timeout, context=ssl.create_default_context())
        self.address = address

    def connect(self):
        # Reuse the address already checked, so DNS rebinding cannot select a
        # private destination between validation and connection. TLS still checks
        # the official hostname through SNI and the default certificate verifier.
        raw = socket.create_connection((self.address, 443), self.timeout)
        try:
            self.sock = self._context.wrap_socket(raw, server_hostname=self.host)
        except Exception:
            raw.close()
            raise

def exchange(url, channel, *, method='GET', data=None, max_bytes=20 * 1024 * 1024,
             timeout=25, redirects=3):
    started = time.monotonic()
    for attempt in range(redirects + 1):
        parsed, host, addresses = destination(url, channel)
        connection = PinnedHTTPSConnection(host, addresses[0], timeout)
        try:
            path = parsed.path or '/'
            if parsed.query:
                path += '?' + parsed.query
            headers = {'Accept-Encoding': 'identity', 'User-Agent': 'GuanceAttachments/1.0'}
            if data is not None:
                headers['Content-Type'] = 'application/octet-stream'
            connection.request(method, path, body=data, headers=headers)
            response = connection.getresponse()
            if 300 <= response.status < 400:
                location = response.getheader('Location')
                if method != 'GET' or not location or attempt == redirects:
                    raise MediaTransferError('media_redirect_rejected')
                url = urljoin(url, location)
                continue
            if response.status != 200:
                raise MediaTransferError('media_http_' + str(response.status))
            if response.getheader('Content-Encoding', 'identity').lower() not in ('', 'identity'):
                raise MediaTransferError('media_content_encoding_rejected')
            length = response.getheader('Content-Length')
            if length is not None and int(length) > max_bytes:
                raise MediaTransferError('media_size_limit')
            chunks = []
            size = 0
            while True:
                if time.monotonic() - started > timeout + 5:
                    raise MediaTransferError('media_deadline_exceeded')
                chunk = response.read(min(65536, max_bytes + 1 - size))
                if not chunk:
                    break
                size += len(chunk)
                if size > max_bytes:
                    raise MediaTransferError('media_size_limit')
                chunks.append(chunk)
            return b''.join(chunks), {k.lower(): v for k, v in response.getheaders()}
        finally:
            connection.close()
    raise MediaTransferError('media_redirect_rejected')
