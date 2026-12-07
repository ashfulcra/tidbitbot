import json
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path
from attention import select_state
from render import frame
from server import make_server


class NativeDisplayTests(unittest.TestCase):
    def test_partial_known_requests_show_attention_but_partial_empty_never_idle(self):
        s={'source':'checked','checked_at':100,'partial':True,'coverage':{'claude':{'checked':False}},'items':[]}
        self.assertEqual(select_state(s,101)['mode'],'unknown')
        s['items']=[{'request_id':'a','agent_name':'Network','state':'needs_you','created_at':90}]
        state=select_state(s,101)
        self.assertEqual(state['mode'],'attention')
        self.assertTrue(state['partial'])
        from render import reading_seconds
        from takeovers import schedule
        events=schedule(state,reading_seconds(state))
        after_intro=(events[0][1] if events else 0)+4
        self.assertNotEqual(frame(state,after_intro).tobytes(),frame({**state,'partial':False},after_intro).tobytes())

    def test_native_binding_and_coverage_in_health(self):
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp);binding={'providers':['codex'],'home':'/example'}
            config={'image_token':'n'*40,'snapshot_path':str(p/'s'),'preview_path':str(p/'p'),'port':0,'bind':'127.0.0.1','native_sources':binding}
            server=make_server(config);threading.Thread(target=server.serve_forever,daemon=True).start()
            try:
                for b,want in [(binding,'idle'),({'providers':['foreign']},'unknown')]:
                    (p/'s').write_text(json.dumps({'source':'checked','checked_at':time.time(),'items':[],'coverage':{'codex':{'checked':True}},'_native':{'binding':b}}))
                    with urllib.request.urlopen('http://127.0.0.1:'+str(server.server_port)+'/health') as r:health=json.load(r)
                    self.assertEqual(health['mode'],want)
                    if want=='idle':self.assertIn('codex',health['coverage'])
            finally:server.shutdown();server.server_close()


if __name__=='__main__':unittest.main()
