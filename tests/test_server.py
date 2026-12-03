import json,tempfile,threading,time,unittest,urllib.request,urllib.error
from pathlib import Path
from server import make_server,write_preview

class ServerTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.snapshot=self.root/'snapshot.json';self.preview=self.root/'preview.json'
        self.snapshot.write_text(json.dumps({'source':'unavailable','checked_at':time.time(),'items':[]}))
        self.token='a'*40
        self.server=make_server({'bind':'127.0.0.1','port':0,'image_token':self.token,'snapshot_path':str(self.snapshot),'preview_path':str(self.preview)})
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.url='http://127.0.0.1:'+str(self.server.server_port)
    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.tmp.cleanup()
    def get(self,path):
        with urllib.request.urlopen(self.url+path,timeout=5) as r:return r.status,r.headers,r.read()
    def test_image_is_authenticated_and_decodable(self):
        for path in ['/display/nope.webp','/display/'+self.token+'.webp/extra','/../snapshot.json']:
            with self.assertRaises(urllib.error.HTTPError) as cm:self.get(path)
            self.assertEqual(cm.exception.code,404);cm.exception.close()
        from PIL import Image
        import io
        status,headers,blob=self.get('/display/'+self.token+'.webp')
        self.assertEqual(headers['Content-Type'],'image/webp')
        self.assertEqual(Image.open(io.BytesIO(blob)).size,(64,32))
        self.assertEqual(headers['Tronbyt-Dwell-Secs'],'15')
    def test_unavailable_then_checked_empty_and_stale(self):
        state=lambda:json.loads(self.get('/health')[2])
        self.assertEqual(state()['mode'],'unknown')
        self.snapshot.write_text(json.dumps({'source':'checked','checked_at':time.time(),'items':[]}))
        self.assertEqual(state()['mode'],'idle')
        self.snapshot.write_text(json.dumps({'source':'checked','checked_at':0,'items':[]}))
        self.assertEqual(state()['mode'],'unknown')
    def test_preview_expires_without_changing_real_snapshot(self):
        old=self.snapshot.read_bytes()
        write_preview(self.preview,'idle',now=100,seconds=20)
        data=json.loads(self.preview.read_text());self.assertEqual(data['expires_at'],120)
        self.assertEqual(self.snapshot.read_bytes(),old)
        # It is already expired relative to real time.
        self.assertEqual(json.loads(self.get('/health')[2])['mode'],'unknown')
        write_preview(self.preview,'idle',now=time.time(),seconds=20)
        state=json.loads(self.get('/health')[2]);self.assertEqual((state['mode'],state['preview']),('idle',True))
    def test_no_network_write_endpoint(self):
        req=urllib.request.Request(self.url+'/preview',method='POST',data=b'{}')
        with self.assertRaises(urllib.error.HTTPError) as cm:urllib.request.urlopen(req)
        self.assertEqual(cm.exception.code,501);cm.exception.close()
    def test_malformed_snapshot_fails_closed(self):
        self.snapshot.write_text('not json')
        self.assertEqual(json.loads(self.get('/health')[2])['mode'],'unknown')

if __name__=='__main__':unittest.main()

class SafetyTests(unittest.TestCase):
    def test_nonregular_and_deep_json_are_unavailable_without_blocking(self):
        from server import read_json
        import os
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp)/'pipe';os.mkfifo(p)
            import multiprocessing
            child=multiprocessing.Process(target=read_json,args=(p,));child.start();child.join(1)
            blocked=child.is_alive()
            if blocked:child.terminate();child.join()
            self.assertFalse(blocked,'nonregular source blocked the reader')
            p=Path(temp)/'deep.json';p.write_text('['*2000+']'*2000)
            self.assertIsNone(read_json(p))
    def test_preview_cannot_replace_source_even_through_hardlink(self):
        import os
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp)/'source';p.write_text('{}');q=Path(temp)/'preview';os.link(p,q)
            for target in [p,q]:
                with self.assertRaises(ValueError):make_server({'image_token':'a'*40,'snapshot_path':str(p),'preview_path':str(target),'port':0,'bind':'127.0.0.1'})
            self.assertEqual(p.read_text(),'{}')
    def test_preview_mode_wrong_type_does_not_crash(self):
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp);(p/'s').write_text('{}');(p/'p').write_text('{"mode":[],"expires_at":9999999999}')
            s=make_server({'image_token':'a'*40,'snapshot_path':str(p/'s'),'preview_path':str(p/'p'),'port':0,'bind':'127.0.0.1'})
            t=threading.Thread(target=s.serve_forever,daemon=True);t.start()
            try:
                with urllib.request.urlopen('http://127.0.0.1:'+str(s.server_port)+'/health') as r:self.assertEqual(json.load(r)['mode'],'unknown')
            finally:s.shutdown();s.server_close()

class ConcurrencyTests(unittest.TestCase):
    def test_excess_connections_are_refused(self):
        import socket
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp)
            s=make_server({'image_token':'a'*40,'snapshot_path':str(p/'s'),'preview_path':str(p/'p'),'port':0,'bind':'127.0.0.1','max_workers':2})
            t=threading.Thread(target=s.serve_forever,daemon=True);t.start();sockets=[]
            try:
                for _ in range(2):
                    x=socket.create_connection(s.server_address,timeout=2);x.sendall(b'GET /health HTTP/1.1\r\n');sockets.append(x)
                threading.Event().wait(.1)
                x=socket.create_connection(s.server_address,timeout=1);sockets.append(x)
                try:reply=x.recv(1)
                except ConnectionResetError:reply=b''
                self.assertEqual(reply,b'')
            finally:
                for x in sockets:x.close()
                s.shutdown();s.server_close()

class SourceBindingTests(unittest.TestCase):
    def test_configured_source_never_serves_an_unbound_or_foreign_fresh_cache(self):
        from test_source import BINDING
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp);snapshot=p/'s'
            config={'image_token':'a'*40,'snapshot_path':str(snapshot),'preview_path':str(p/'p'),'port':0,'bind':'127.0.0.1','source':BINDING}
            s=make_server(config);t=threading.Thread(target=s.serve_forever,daemon=True);t.start()
            try:
                for binding,expected in [(None,'unknown'),(BINDING,'idle'),({**BINDING,'owner_id':'foreign'},'unknown')]:
                    snapshot.write_text(json.dumps({'source':'checked','checked_at':time.time(),'items':[],'_feed':{'binding':binding}}))
                    with urllib.request.urlopen('http://127.0.0.1:'+str(s.server_port)+'/health') as r:self.assertEqual(json.load(r)['mode'],expected)
            finally:s.shutdown();s.server_close()

class DisplaySettingsTests(unittest.TestCase):
    def test_configured_brightness_and_dwell_are_delivered_to_the_device(self):
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp);config={'image_token':'b'*40,'snapshot_path':str(p/'s'),'preview_path':str(p/'p'),'port':0,'bind':'127.0.0.1','brightness':12,'dwell_seconds':30}
            s=make_server(config);t=threading.Thread(target=s.serve_forever,daemon=True);t.start()
            try:
                with urllib.request.urlopen('http://127.0.0.1:'+str(s.server_port)+'/display/'+config['image_token']+'.webp') as r:
                    self.assertEqual((r.headers['Tronbyt-Brightness'],r.headers['Tronbyt-Dwell-Secs']),('12','30'))
            finally:s.shutdown();s.server_close()
            for value in [-1,101,True]:
                with self.assertRaises(ValueError):make_server({**config,'brightness':value})
