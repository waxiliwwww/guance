import unittest
from unittest.mock import Mock,patch
from datetime import datetime
from etfmonitor.bulletins import collect,parse

class Bulletins(unittest.TestCase):
    def test_cutoff_and_hosts(self):
        now=datetime.fromisoformat("2026-12-14T09:00:00+08:00")
        xml="<rss>"+''.join(f"<item><title>消息</title><pubDate>Mon, 14 Dec 2026 {h}:00:00 +0800</pubDate><link>https://{host}/{h}</link></item>" for host,h in [('a','08'),('a','10'),('b','07')])+"</rss>"
        self.assertEqual([r['link'] for r in parse(xml.encode(),'来源','a',now)],['https://a/08'])
    @patch('etfmonitor.bulletins.urlopen',side_effect=TimeoutError)
    def test_no_retries_after_window_or_saved(self,fetch):
        store=Mock()
        store.setting.return_value=None
        for hm in ['08:59','15:30','09:01']:
            collect(store,datetime.fromisoformat('2026-12-14T'+hm+':00+08:00'))
        store.setting.return_value=store.set_setting.call_args.args[1]
        collect(store,datetime.fromisoformat('2026-12-14T09:02:00+08:00'))
        self.assertEqual(len(store.setting.return_value['failed']),2)
        self.assertEqual(fetch.call_count,2)
