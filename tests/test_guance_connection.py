import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.error import URLError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'assistant'))
import guance_connection as gc


class ConnectionTests(unittest.TestCase):
    def test_legacy_windows_pipes(self):
        request = dict(method='tools/call', id=1, params=dict(name='save_tracking_plan',
                       arguments=dict(title='标普油气ETF富国（513350）｜盘中反弹观察')))
        blocked = dict(method='tools/call', id=2, params=dict(name='other'))
        data = ''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in (request, blocked))
        p = subprocess.run([sys.executable, str(ROOT/'assistant/dsh_mcp_filter.py'),
            '--allowed', '["save_tracking_plan"]', '--', sys.executable, '-c',
            'import sys;sys.stdout.write(sys.stdin.read())'], input=data.encode(),
            env=dict(os.environ, PYTHONIOENCODING='gbk', PYTHONUTF8='0'),
            capture_output=True, timeout=8, check=True)
        replies = {r['id']:r for r in map(json.loads, p.stdout.decode().splitlines())}
        self.assertEqual(request, replies[1])
        self.assertIn('error', replies[2])

    def test_recovery(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(gc, 'DATA', Path(tmp)), patch.object(gc, 'urlopen') as op, patch.object(gc.time, 'sleep'):
            folder = Path(tmp)/'supervisor'
            folder.mkdir()
            (folder/'status.json').write_text(json.dumps(dict(running=True, updated=time.time(), source_root=str(gc.REPO))))
            info = dict(app_id='local.etf.observer', source_root=str(gc.REPO))
            refused = URLError(ConnectionRefusedError())
            op.side_effect = [refused, refused, io.BytesIO(json.dumps(info).encode()), 'ok']
            self.assertEqual(gc.open_backend('query', 3), 'ok')
            op.side_effect = [URLError(TimeoutError())]
            with self.assertRaises(URLError):
                gc.open_backend('write', 3)
            op.side_effect = [refused, io.BytesIO(b'{}')]
            with self.assertRaisesRegex(RuntimeError, '不匹配'):
                gc.open_backend('write', 3)
            (folder/'intent.json').write_text('{"paused":true}')
            op.side_effect = [refused]
            with self.assertRaisesRegex(RuntimeError, '暂停'):
                gc.open_backend('query', 3)
