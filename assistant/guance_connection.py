"""Let the existing supervisor start Guance and resume a refused connection."""
import json
import time
from urllib.error import URLError
from urllib.request import urlopen

from paths import DATA, REPO


def open_backend(request, timeout):
    try:
        return urlopen(request, timeout=timeout)
    except URLError as exc:
        # Never replay an ambiguous write, including a timeout or dropped reply.
        if not isinstance(exc.reason, ConnectionRefusedError):
            raise
    directory = DATA / 'supervisor'
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        intent = directory / 'intent.json'
        if intent.exists() and json.loads(intent.read_text('utf8')).get('paused'):
            raise RuntimeError('观策已手动暂停，未自动启动')
        state = json.loads((directory / 'status.json').read_text('utf8'))
        if (not state.get('running') or state.get('paused') or
                time.time() - state['updated'] > 90 or state['source_root'] != str(REPO)):
            raise RuntimeError('本机观策守护服务不可用')
        time.sleep(1)
        try:
            with urlopen('http://127.0.0.1:18765/api/state', timeout=3) as reply:
                info = json.load(reply)
        except (URLError, TimeoutError):
            continue
        if info.get('app_id') != 'local.etf.observer' or info.get('source_root') != str(REPO):
            raise RuntimeError('观策实例不匹配')
        return urlopen(request, timeout=timeout)
    raise RuntimeError('等待观策自动启动超时')
