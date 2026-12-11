"""Transport recovery must preserve data/freshness and expose failed stages."""
import io,json,socket,tempfile,unittest
from datetime import datetime
from unittest.mock import patch
from urllib.error import URLError,HTTPError
from etfmonitor.market import get_text,MarketTransportError,CN
from etfmonitor.service import Monitor
from etfmonitor.storage import Store
from test_audit import ChangingMarket
from test_monitor import RecordingNotifier

class MarketRecoveryTests(unittest.TestCase):
    def test_transient_timeout_recovers_actual_response(self):
        with patch('etfmonitor.market.urlopen',side_effect=[URLError(socket.timeout()),io.BytesIO(b'provider-data')]),patch('etfmonitor.market.time.sleep'):
            self.assertEqual(get_text('https://qt.gtimg.cn/q=sz159516'),'provider-data')

    def test_persistent_transport_is_actionable_and_does_not_leak_url(self):
        with patch('etfmonitor.market.urlopen',side_effect=URLError(socket.gaierror())),patch('etfmonitor.market.time.sleep'):
            with self.assertRaises(MarketTransportError) as caught:get_text('https://qt.gtimg.cn/q=private-query')
        self.assertEqual(caught.exception.details,dict(host='qt.gtimg.cn',reason='域名解析失败',attempts=2))
        self.assertNotIn('private-query',str(caught.exception))

    def test_rejected_request_and_bad_payload_are_not_retried(self):
        rejected=HTTPError('https://qt.gtimg.cn',403,'forbidden',{},None)
        with patch('etfmonitor.market.urlopen',side_effect=[rejected,io.BytesIO(b'wrong-success')]):
            with self.assertRaises(MarketTransportError) as caught:get_text('https://qt.gtimg.cn')
        self.assertEqual(caught.exception.details['attempts'],1)
        with patch('etfmonitor.market.urlopen',side_effect=[io.BytesIO(b'\xff'),io.BytesIO(b'wrong-success')]):
            with self.assertRaises(UnicodeDecodeError):get_text('https://qt.gtimg.cn')

    def test_history_failure_keeps_previous_success_and_stage_then_recovers(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=Store(tmp);store.add('159516','测试ETF',enabled=True)
            now=datetime(2026,12,11,16,tzinfo=CN);market=ChangingMarket(now);m=Monitor(store,market,RecordingNotifier())
            try:
                m.check(clock=now);old=store.cache('159516')
                with patch.object(market,'history',side_effect=MarketTransportError('web.ifzq.gtimg.cn','连接超时',2)):
                    m.check(clock=now)
                failed=store.cache('159516')
                self.assertEqual(failed['quote'],old['quote']);self.assertEqual(failed['bars'],old['bars'])
                self.assertEqual(failed['signal'],'本次未判断');self.assertEqual(failed['error_details']['stage'],'history')
                self.assertIn('连接超时',failed['message'])
                m.check(clock=now);recovered=store.cache('159516')
                self.assertEqual(recovered['health'],'正常');self.assertNotIn('error_details',recovered)
                # Recovery does not invent a newer quote timestamp after the close.
                self.assertEqual(recovered['quote']['timestamp'],old['quote']['timestamp'])
            finally:m.close()

if __name__=='__main__':unittest.main()
