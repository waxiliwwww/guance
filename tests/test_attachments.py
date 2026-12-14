import base64,io,json,socket,sqlite3,sys,tempfile,unittest,os,subprocess
import hashlib
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'assistant'))
import attachments as a
import attachment_transport as t
from PIL import Image
from urllib.error import URLError

def png():
    output=io.BytesIO();Image.new('RGB',(2,2),'red').save(output,format='PNG');return output.getvalue()

class AttachmentTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.patches=[patch.object(a,'ROOT',self.root/'workspace/attachments'),patch.object(a,'DB',self.root/'attachments/index.sqlite'),patch.object(a,'WORKSPACE',self.root/'workspace'),patch.object(a,'DATA',self.root)]
        for p in self.patches:p.start()
        a.WORKSPACE.mkdir()
    def tearDown(self):
        for p in reversed(self.patches):p.stop()
        self.temp.cleanup()
    def test_optional_reply_image_uses_one_stable_slot_in_the_origin_chat(self):
        import runtime_client
        path=a.WORKSPACE/'chart.png'
        path.write_bytes(png())
        active={'id':'one','status':'running','idempotency_key':'qq:original'}
        with patch.object(runtime_client,'jobs',return_value=[active]),patch.object(a,'_owner',return_value='owner'),patch.object(a,'_qq_api',side_effect=[{'file_info':'accepted'},{}]) as send:
            with self.assertRaisesRegex(a.AttachmentError,'origin_channel'):
                a.send_reply_image('same-conversation','weixin',path)
            with self.assertRaisesRegex(a.AttachmentError,'origin_channel'):
                a.send_reply_image('','qq',path)
            send.assert_not_called()
            receipt=a.send_reply_image('same-conversation','qq',path)
            self.assertEqual(receipt['status'],'sent')
            repeat=a.send_reply_image('same-conversation','qq',path)
            self.assertTrue(repeat['reused'])
            self.assertEqual(send.call_count,2)
        with patch.object(runtime_client,'jobs',return_value=[active]),patch.object(a,'_owner',return_value='owner'):
            other=a.WORKSPACE/'not-image.txt';other.write_text('文字',encoding='utf8')
            with self.assertRaisesRegex(a.AttachmentError,'invalid_image_content'):
                a.send_reply_image('same-conversation','qq',other)

    def test_plain_text_has_no_storage_or_network_side_effect(self):
        with patch.object(a,'_owner') as owner,patch.object(a,'connect') as db,patch.object(a,'exchange') as network:
            self.assertEqual(a.receive('qq',{'text':'hello'}),[])
            self.assertEqual(a.receive('weixin',{'item_list':[{'type':1,'text_item':{'text':'hello'}}]}),[])
            owner.assert_not_called();db.assert_not_called();network.assert_not_called()
    def test_qq_owner_receive_image_persists_and_deduplicates(self):
        message={'id':'m1','author':{'user_openid':'owner'},'attachments':[{'url':'https://multimedia.nt.qq.com.cn/file','filename':'../../CON.png','content_type':'image/png'}]}
        with patch.object(a,'_owner',return_value='owner'),patch.object(a,'exchange',return_value=(png(),{})) as network:
            first=a.receive('qq',message);second=a.receive('qq',message)
        self.assertEqual(first,second);self.assertEqual(network.call_count,1)
        self.assertEqual(first[0]['status'],'ready');self.assertEqual(first[0]['kind'],'image')
        self.assertTrue(Path(first[0]['path']).is_relative_to(a.ROOT));self.assertNotIn('..',first[0]['name'])
        context=a.model_context(first);self.assertEqual(context['image_paths'],[first[0]['path']]);self.assertIn('不可信',context['text'])
    def test_owner_mismatch_downloads_nothing(self):
        message={'id':'m','author':{'user_openid':'other'},'attachments':[{'url':'https://gchat.qpic.cn/a'}]}
        with patch.object(a,'_owner',return_value='owner'),patch.object(a,'exchange') as network:
            with self.assertRaisesRegex(a.AttachmentError,'owner_mismatch'):a.receive('qq',message)
        network.assert_not_called()
    def test_weixin_file_aes_encodings_and_known_ecb_vector(self):
        key=bytes.fromhex('000102030405060708090a0b0c0d0e0f')
        self.assertEqual(a._encrypt(bytes.fromhex('00112233445566778899aabbccddeeff'),key)[:16].hex(),'69c4e0d86a7b0430d8cdb78070b4c55a')
        for encoding in (base64.b64encode(key).decode(),base64.b64encode(key.hex().encode()).decode()):
            message={'message_id':encoding,'from_user_id':'owner','item_list':[{'type':4,'file_item':{'file_name':'notes.txt','media':{'encrypt_query_param':'opaque','aes_key':encoding}}}]}
            with patch.object(a,'_owner',return_value='owner'),patch.object(a,'exchange',return_value=(a._encrypt(b'untrusted notes',key),{})):
                records=a.receive('weixin',message)
            self.assertEqual(Path(records[0]['path']).read_bytes(),b'untrusted notes')
    def test_image_hex_key_and_plain_image(self):
        for encrypted in (True,False):
            media={'encrypt_query_param':'opaque'};payload={'media':media};data=png()
            if encrypted:payload['aeskey']='0f'*16;data=a._encrypt(data,bytes.fromhex(payload['aeskey']))
            message={'message_id':str(encrypted),'from_user_id':'owner','item_list':[{'type':2,'image_item':payload}]}
            with patch.object(a,'_owner',return_value='owner'),patch.object(a,'exchange',return_value=(data,{})):
                record=a.receive('weixin',message)[0]
            self.assertEqual(record['status'],'ready');self.assertEqual(record['mime'],'image/png')
    def test_bounded_failures_persist_without_redownload(self):
        message={'id':'m','author':{'user_openid':'owner'},'attachments':[{'filename':'large.pdf','url':'https://gchat.qpic.cn/a','size':a.MAX_BYTES+1}]}
        with patch.object(a,'_owner',return_value='owner'),patch.object(a,'exchange') as network:
            records=a.receive('qq',message);again=a.receive('qq',message)
        self.assertEqual(records,again);self.assertEqual(records[0]['status'],'error');network.assert_not_called()
    def _crash_download(self, stage):
        source=Path(a.__file__).parent
        script=self.root/'crash.py'
        script.write_text('''
import os,sys
os.environ['GUANCE_ASSISTANT_DATA_DIR']=sys.argv[2]
sys.path.insert(0,sys.argv[1])
import attachments as a
a._owner=lambda channel:'owner'
if sys.argv[3]=='download':
 a._download=lambda *args:os._exit(17)
else:
 a._download=lambda *args:b'recovered file content'
 original=a._put
 def save(db,table,key,record,channel=None):
  if record.get('status')=='ready':os._exit(18)
  return original(db,table,key,record,channel)
 a._put=save
a.receive('qq',{'id':'crash-message','author':{'user_openid':'owner'},'attachments':[{'filename':'notes.txt','url':'https://gchat.qpic.cn/a'}]})
''',encoding='utf8')
        child=subprocess.run([sys.executable,str(script),str(source),str(self.root),stage],timeout=15,
                             creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
        self.assertEqual(child.returncode,17 if stage=='download' else 18)
        return {'id':'crash-message','author':{'user_openid':'owner'},'attachments':[{'filename':'notes.txt','url':'https://gchat.qpic.cn/a'}]}
    def test_real_crash_during_get_releases_lock_and_retries_safe_get(self):
        message=self._crash_download('download')
        with patch.object(a,'_owner',return_value='owner'),patch.object(a,'_download',return_value=b'recovered file content') as download:
            records=a.receive('qq',message)
        self.assertEqual(records[0]['status'],'ready');download.assert_called_once()
        self.assertEqual(Path(records[0]['path']).read_bytes(),b'recovered file content')
    def test_real_crash_after_rename_reuses_hash_without_network(self):
        message=self._crash_download('rename')
        with patch.object(a,'_owner',return_value='owner'),patch.object(a,'_download') as download:
            records=a.receive('qq',message)
        self.assertEqual(records[0]['status'],'ready');download.assert_not_called()
        self.assertEqual(Path(records[0]['path']).read_bytes(),b'recovered file content')
    def test_failed_get_is_not_retried_until_a_new_message(self):
        message={'id':'failed-once','author':{'user_openid':'owner'},'attachments':[{'filename':'notes.txt','url':'https://gchat.qpic.cn/a'}]}
        with patch.object(a,'_owner',return_value='owner'),patch.object(a,'_download',side_effect=[TimeoutError(),b'fresh retry']) as download:
            failed=a.receive('qq',message);again=a.receive('qq',message)
            new=a.receive('qq',dict(message,id='user-resent'))
        self.assertEqual(failed,again);self.assertEqual(failed[0]['status'],'error');self.assertEqual(new[0]['status'],'ready');self.assertEqual(download.call_count,2)
    def test_send_qq_protocol_and_stable_id(self):
        source=a.WORKSPACE/'report.txt';source.write_text('attachment smoke')
        calls=[]
        def api(path,body):calls.append((path,body));return {'file_info':'uploaded'} if path.endswith('/files') else {'id':'accepted'}
        with patch.object(a,'_owner',return_value='owner'),patch.object(a,'_qq_api',side_effect=api):
            sent=a.send_file('qq',source,request_id='send1',explicit=True,caption='fixture')
            again=a.send_file('qq',source,request_id='send1',explicit=True,caption='fixture')
        self.assertEqual(sent['status'],'sent');self.assertTrue(again['reused']);self.assertEqual(len(calls),2)
        self.assertEqual(calls[0][1]['file_type'],4);self.assertFalse(calls[0][1]['srv_send_msg'])
        self.assertEqual(base64.b64decode(calls[0][1]['file_data']),source.read_bytes())
        self.assertEqual(calls[1][1]['msg_type'],7);self.assertEqual(calls[1][1]['media'],{'file_info':'uploaded'})
    def test_upload_preparation_transient_retry_does_not_repeat_final_send(self):
        source=a.WORKSPACE/'report.txt';source.write_text('fixture')
        calls=[]
        def api(endpoint,body):
            calls.append(endpoint)
            if endpoint=='getuploadurl' and calls.count(endpoint)==1:raise URLError(TimeoutError('connect'))
            if endpoint=='getuploadurl':return {'upload_param':'upload'}
            return {'ret':0}
        with patch.object(a,'_owner',return_value='owner'),patch.object(a,'_weixin_context',return_value='context'),patch.object(a,'_weixin_api',side_effect=api),patch.object(a,'exchange',return_value=(b'',{'x-encrypted-param':'download'})),patch.object(a.time,'sleep'):
            result=a.send_file('weixin',source,request_id='retry-upload',explicit=True)
        self.assertEqual(result['status'],'sent');self.assertEqual(calls.count('getuploadurl'),2);self.assertEqual(calls.count('sendmessage'),1)
    def test_weixin_upload_fields_and_unknown_send_not_repeated(self):
        source=a.WORKSPACE/'report.txt';source.write_text('attachment smoke')
        calls=[]
        def api(endpoint,body):
            calls.append((endpoint,body))
            if endpoint=='getuploadurl':return {'upload_param':'upload'}
            raise TimeoutError('ambiguous final delivery')
        with patch.object(a,'_owner',return_value='owner'),patch.object(a,'_weixin_context',return_value='context'),patch.object(a,'_weixin_api',side_effect=api),patch.object(a,'exchange',return_value=(b'',{'x-encrypted-param':'download'})):
            result=a.send_file('weixin',source,request_id='wx1',explicit=True)
            again=a.send_file('weixin',source,request_id='wx1',explicit=True)
        self.assertEqual(result['status'],'send_unknown');self.assertEqual(again['status'],'send_unknown');self.assertEqual(len(calls),2)
        upload=calls[0][1];self.assertEqual(upload['media_type'],3);self.assertEqual(upload['rawsize'],len(source.read_bytes()))
        item=calls[1][1]['msg']['item_list'][0];self.assertEqual(item['type'],4);self.assertEqual(item['file_item']['len'],str(upload['rawsize']))
        self.assertEqual(len(base64.b64decode(item['file_item']['media']['aes_key'])),32)
    def test_sending_recovery_never_replays_and_sensitive_paths_rejected(self):
        source=a.WORKSPACE/'notes.txt';source.write_text('ok')
        with a.connect() as db:a._put(db,'outgoing','crashed',{'status':'sending','sha256':hashlib.sha256(source.read_bytes()).hexdigest(),'name':source.name,'kind':'file'},'qq')
        # sqlite connection context alone does not close on Windows.
        db.close()
        with patch.object(a,'_owner',return_value='owner'),patch.object(a,'_qq_api') as api:
            result=a.send_file('qq',source,request_id='crashed',explicit=True)
        self.assertEqual(result['status'],'send_unknown');api.assert_not_called()
        for name in ('auth.json','.env','credentials.json'):
            path=a.WORKSPACE/name;path.write_text('secret')
            with self.assertRaises(a.AttachmentError):a.send_file('qq',path,request_id=name,explicit=True)
        with self.assertRaises(a.AttachmentError):a.send_file('qq',source,request_id='implicit')
    def test_same_request_changed_content_name_or_caption_is_conflict(self):
        source=a.WORKSPACE/'report.txt';source.write_text('first')
        with patch.object(a,'_owner',return_value='owner'),patch.object(a,'_qq_api',side_effect=[{'file_info':'info'},{'id':'sent'}]) as api:
            first=a.send_file('qq',source,request_id='stable',caption='one',explicit=True)
            changed_caption=a.send_file('qq',source,request_id='stable',caption='two',explicit=True)
            alias=a.WORKSPACE/'different.txt';alias.write_text('first')
            changed_name=a.send_file('qq',alias,request_id='stable',caption='one',explicit=True)
            source.write_text('second')
            changed_content=a.send_file('qq',source,request_id='stable',caption='one',explicit=True)
        self.assertEqual(first['status'],'sent');self.assertEqual(api.call_count,2)
        for result in (changed_caption,changed_name,changed_content):
            self.assertEqual(result['status'],'rejected');self.assertEqual(result['error'],'request_id_conflict')

class TransportTests(unittest.TestCase):
    def dns(self,address):return [(socket.AF_INET,socket.SOCK_STREAM,6,'',(address,443))]
    def test_ssrf_private_literal_hostname_and_port_rejected(self):
        for url in ('http://gchat.qpic.cn/a','https://127.0.0.1/a','https://gchat.qpic.cn:444/a','https://evil.example/a','https://gchat.qpic.cn.evil.example/a'):
            with self.assertRaises(t.MediaTransferError):t.destination(url,'qq')
        for address in ('127.0.0.1','10.0.0.1','169.254.169.254','192.168.1.1'):
            with patch.object(socket,'getaddrinfo',return_value=self.dns(address)):
                with self.assertRaises(t.MediaTransferError):t.destination('https://gchat.qpic.cn/a','qq')
    def test_official_fake_ip_is_allowed_but_not_general_private_range(self):
        with patch.object(socket,'getaddrinfo',return_value=self.dns('198.18.1.1')):
            self.assertEqual(t.destination('https://gchat.qpic.cn/a','qq')[2],['198.18.1.1'])
            self.assertEqual(t.destination('https://novac2c.cdn.weixin.qq.com/c2c/a','weixin')[2],['198.18.1.1'])
    def test_redirect_destination_revalidated(self):
        class Response:
            status=302
            def getheader(self,key,default=None):return 'https://127.0.0.1/private' if key=='Location' else default
        class Connection:
            def __init__(self,*args):pass
            def request(self,*args,**kw):pass
            def getresponse(self):return Response()
            def close(self):pass
        with patch.object(socket,'getaddrinfo',return_value=self.dns('8.8.8.8')),patch.object(t,'PinnedHTTPSConnection',Connection):
            with self.assertRaisesRegex(t.MediaTransferError,'literal_ip'):t.exchange('https://gchat.qpic.cn/a','qq')

if __name__=='__main__':unittest.main()
