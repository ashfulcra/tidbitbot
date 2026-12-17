import json,tempfile,threading,time,unittest,urllib.request,urllib.error
from pathlib import Path
from server import make_server,write_preview

class ServerTests(unittest.TestCase):
    def test_partial_scan_recovery_invalidates_cached_offline_image(self):
        snapshot={'source':'checked','checked_at':time.time(),'partial':True,'coverage':{'codex':{'checked':False}},'items':[]}
        self.snapshot.write_text(json.dumps(snapshot))
        offline=self.get('/display/'+self.token+'.webp')[2]
        snapshot['coverage']['codex']['checked']=True;self.snapshot.write_text(json.dumps(snapshot))
        partial=self.get('/display/'+self.token+'.webp')[2]
        self.assertNotEqual(offline,partial)
        snapshot['coverage']['codex']={'checked':False,'issues':['checking']};self.snapshot.write_text(json.dumps(snapshot))
        checking=self.get('/display/'+self.token+'.webp')[2]
        self.assertNotEqual(checking,offline);self.assertNotEqual(checking,partial)
        state=json.loads(self.get('/health')[2]);self.assertEqual(state['mode'],'unknown');self.assertTrue(state['partial'])
    def test_platform_only_change_invalidates_the_image_cache(self):
        row={'request_id':'a','agent_name':'Same Agent','state':'needs_you','source_kind':'codex','decision':'Approve the change'}
        snapshot={'source':'checked','checked_at':time.time(),'items':[row]};self.snapshot.write_text(json.dumps(snapshot))
        first=self.get('/display/'+self.token+'.webp')[2]
        row['source_kind']='claude';self.snapshot.write_text(json.dumps(snapshot))
        second=self.get('/display/'+self.token+'.webp')[2]
        self.assertNotEqual(first,second)
        self.assertEqual(json.loads(self.get('/health')[2])['source_label'],'CLAUDE')
    def test_severity_change_restarts_reading_time_for_longer_takeover_sequence(self):
        now=[0.0]
        rows=[{'request_id':'a','agent_name':'Alpha','state':'needs_you','created_at':1,'decision':'Please review all of the network cabling changes and tell me which ones to apply'},
              {'request_id':'b','agent_name':'Beta','state':'needs_you','created_at':2}]
        snapshot={'source':'checked','checked_at':time.time(),'items':rows};self.snapshot.write_text(json.dumps(snapshot))
        self.server.shutdown();self.server.server_close()
        self.server=make_server({'bind':'127.0.0.1','port':0,'image_token':self.token,'snapshot_path':str(self.snapshot),'preview_path':str(self.preview)},clock=lambda:now[0])
        threading.Thread(target=self.server.serve_forever,daemon=True).start();self.url='http://127.0.0.1:'+str(self.server.server_port)
        _,headers,_=self.get('/display/'+self.token+'.webp');old_dwell=int(headers['Tronbyt-Dwell-Secs'])
        now[0]=5;rows[0]['state']='conflict';self.snapshot.write_text(json.dumps(snapshot))
        self.get('/display/'+self.token+'.webp')
        now[0]=old_dwell+.1;self.get('/display/'+self.token+'.webp')
        self.assertEqual(json.loads(self.get('/health')[2])['agent_index'],1)

    def test_scroll_completes_before_rotation_and_new_request_invalidates_image_cache(self):
        from render import animation_seconds
        from attention import select_state
        now=[0.0]
        rows=[{'request_id':'a','agent_name':'Singularity Network','state':'needs_you','created_at':1,'decision':'Please identify all the occupied lower patch panel jacks before we rearrange any network cables'},
              {'request_id':'b','agent_name':'Beta','state':'needs_you','created_at':2,'decision':'Approve the change'}]
        snapshot={'source':'checked','checked_at':time.time(),'items':rows}
        self.snapshot.write_text(json.dumps(snapshot))
        self.server.shutdown();self.server.server_close()
        self.server=make_server({'bind':'127.0.0.1','port':0,'image_token':self.token,'snapshot_path':str(self.snapshot),'preview_path':str(self.preview)},clock=lambda:now[0])
        threading.Thread(target=self.server.serve_forever,daemon=True).start()
        self.url='http://127.0.0.1:'+str(self.server.server_port)
        _,headers,first=self.get('/display/'+self.token+'.webp')
        dwell=int(headers['Tronbyt-Dwell-Secs'])
        expected=animation_seconds(select_state(snapshot,time.time()))
        self.assertGreater(dwell,15)
        self.assertGreaterEqual(dwell,expected)
        now[0]=15.1
        rows.append({'request_id':'c','agent_name':'Gamma','state':'needs_you','created_at':3})
        self.snapshot.write_text(json.dumps(snapshot))
        self.get('/display/'+self.token+'.webp')
        self.assertEqual(json.loads(self.get('/health')[2])['agent_index'],1)
        now[0]=dwell+.1
        self.get('/display/'+self.token+'.webp')
        self.assertEqual(json.loads(self.get('/health')[2])['agent_index'],2)
        rows.pop()
        self.snapshot.write_text(json.dumps(snapshot))
        self.assertNotIn('request_text',json.loads(self.get('/health')[2]))
        # Return to the first agent and change only the request text.
        now[0]+=20
        _,_,before=self.get('/display/'+self.token+'.webp')
        rows[0]['decision']='Please confirm the new access point location.'
        self.snapshot.write_text(json.dumps(snapshot))
        _,_,after=self.get('/display/'+self.token+'.webp')
        self.assertNotEqual(before,after)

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
    def test_minimum_wait_config_filters_the_served_queue_without_removing_source_requests(self):
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp);now=time.time()
            snapshot={'source':'checked','checked_at':now,'items':[
                {'request_id':'young','agent_name':'Young','state':'needs_you','created_at':now-60,'urgency':'urgent'},
                {'request_id':'old','agent_name':'Old','state':'needs_you','created_at':now-1900}]}
            (p/'s').write_text(json.dumps(snapshot))
            config={'image_token':'b'*40,'snapshot_path':str(p/'s'),'preview_path':str(p/'p'),'port':0,'bind':'127.0.0.1','minimum_wait_seconds':1800}
            s=make_server(config);threading.Thread(target=s.serve_forever,daemon=True).start()
            try:
                with urllib.request.urlopen('http://127.0.0.1:'+str(s.server_port)+'/health') as r:state=json.load(r)
                self.assertEqual((state['agent_label'],state['count'],state['agent_count']),('OLD',1,1))
                self.assertEqual(json.loads((p/'s').read_text()),snapshot)
            finally:s.shutdown();s.server_close()
            for value in (-1,True,'1800'):
                with self.assertRaises(ValueError):make_server({**config,'minimum_wait_seconds':value})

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

class RotationDeliveryTests(unittest.TestCase):
    def test_each_agent_changes_opening_look_after_a_six_agent_sweep(self):
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp);rows=[{'request_id':str(i),'agent_name':'Agent '+str(i),'state':'needs_you'} for i in range(6)]
            (p/'s').write_text(json.dumps({'source':'checked','checked_at':time.time(),'items':rows}))
            cfg={'image_token':'w'*40,'snapshot_path':str(p/'s'),'preview_path':str(p/'p'),'port':0,'bind':'127.0.0.1'}
            now=[0];s=make_server(cfg,clock=lambda:now[0]);threading.Thread(target=s.serve_forever,daemon=True).start()
            try:
                blobs=[]
                for i in range(7):
                    now[0]=15*i
                    with urllib.request.urlopen('http://127.0.0.1:'+str(s.server_port)+'/display/'+cfg['image_token']+'.webp') as r:blobs.append(r.read())
                self.assertNotEqual(blobs[0],blobs[6])
            finally:s.shutdown();s.server_close()

    def test_one_waiting_agent_gets_all_six_looks_and_retries_retain_current_look(self):
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp);(p/'s').write_text(json.dumps({'source':'checked','checked_at':time.time(),'items':[{'request_id':'a','agent_name':'Alpha','state':'needs_you'}]}))
            cfg={'image_token':'v'*40,'snapshot_path':str(p/'s'),'preview_path':str(p/'p'),'port':0,'bind':'127.0.0.1'}
            now=[0];s=make_server(cfg,clock=lambda:now[0]);threading.Thread(target=s.serve_forever,daemon=True).start()
            try:
                url='http://127.0.0.1:'+str(s.server_port)+'/display/'+cfg['image_token']+'.webp'
                blobs=[]
                for i in range(7):
                    # Leave margin for post-send delivery bookkeeping before
                    # the immediate retry advances the shared fake clock.
                    now[0]=16*i
                    with urllib.request.urlopen(url) as r:blob=r.read()
                    blobs.append(blob)
                    now[0]+=.1
                    with urllib.request.urlopen(url) as r:self.assertEqual(r.read(),blob)
                self.assertEqual(len(set(blobs[:6])),6)
                self.assertEqual(blobs[0],blobs[6])
            finally:s.shutdown();s.server_close()

    def test_http_display_rotates_with_refresh_time_and_delivers_configured_colors(self):
        import io
        from PIL import Image
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp);snapshot=p/'s'
            snapshot.write_text(json.dumps({'source':'checked','checked_at':time.time(),'items':[{'request_id':name,'agent_name':name,'state':'needs_you','created_at':i+1} for i,name in enumerate(['Alpha','Beta','Gamma','Delta'])]}))
            cfg={'image_token':'c'*40,'snapshot_path':str(snapshot),'preview_path':str(p/'p'),'port':0,'bind':'127.0.0.1','colors':{'attention':'#c4a7ff','accent':'#00ff88'}}
            clock=[0];s=make_server(cfg,clock=lambda:clock[0]);t=threading.Thread(target=s.serve_forever,daemon=True);t.start()
            try:
                base='http://127.0.0.1:'+str(s.server_port)
                names=[]
                for value in [0,15,30,45,60]:
                    clock[0]=value
                    with urllib.request.urlopen(base+'/display/'+cfg['image_token']+'.webp') as r:
                        pixels=Image.open(io.BytesIO(r.read())).convert('RGB')
                        self.assertIn((196,167,255),pixels.getdata())
                        self.assertIn((0,255,136),pixels.getdata())
                    with urllib.request.urlopen(base+'/health') as r:names.append(json.load(r)['project'])
                self.assertEqual(names,['ALPHA','BETA','GAMMA','DELTA','ALPHA'])
            finally:s.shutdown();s.server_close()
            for palette in [[],{'attention':'invalid'},{'invalid':'#ffffff'}]:
                with self.assertRaises(ValueError):make_server({**cfg,'colors':palette})

    def test_late_device_fetches_cannot_skip_agents_and_health_does_not_advance(self):
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp);(p/'s').write_text(json.dumps({'source':'checked','checked_at':time.time(),'items':[{'request_id':n,'agent_name':n,'state':'needs_you','created_at':i+1} for i,n in enumerate(['Alpha','Beta','Gamma','Delta'])]}))
            cfg={'image_token':'d'*40,'snapshot_path':str(p/'s'),'preview_path':str(p/'p'),'port':0,'bind':'127.0.0.1'}
            clock=[0];s=make_server(cfg,clock=lambda:clock[0]);t=threading.Thread(target=s.serve_forever,daemon=True);t.start()
            try:
                base='http://127.0.0.1:'+str(s.server_port)
                def health():
                    with urllib.request.urlopen(base+'/health') as r:return json.load(r)['project']
                def fetch():
                    with urllib.request.urlopen(base+'/display/'+cfg['image_token']+'.webp') as r:r.read()
                names=[]
                for value in [0,30,90,150]:
                    previous=names[-1] if names else 'ALPHA'
                    clock[0]=value;self.assertEqual(health(),previous)
                    fetch();names.append(health())
                    clock[0]=value+1;fetch();self.assertEqual(health(),names[-1])
                self.assertEqual(names,['ALPHA','BETA','GAMMA','DELTA'])
            finally:s.shutdown();s.server_close()

    def test_image_cache_keeps_different_agents_with_identical_short_labels_distinct(self):
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp);(p/'s').write_text(json.dumps({'source':'checked','checked_at':time.time(),'items':[{'request_id':str(i),'agent_name':n,'state':'needs_you','created_at':i+1} for i,n in enumerate(['Worker One','Worker Two'])]}))
            cfg={'image_token':'e'*40,'snapshot_path':str(p/'s'),'preview_path':str(p/'p'),'port':0,'bind':'127.0.0.1'}
            clock=[0];s=make_server(cfg,clock=lambda:clock[0]);t=threading.Thread(target=s.serve_forever,daemon=True);t.start()
            try:
                blobs=[]
                for value in [0,15]:
                    clock[0]=value
                    with urllib.request.urlopen('http://127.0.0.1:'+str(s.server_port)+'/display/'+cfg['image_token']+'.webp') as r:blobs.append(r.read())
                self.assertNotEqual(__import__('hashlib').sha256(blobs[0]).digest(),__import__('hashlib').sha256(blobs[1]).digest())
            finally:s.shutdown();s.server_close()
