import unittest
from fulcra_source import FulcraSource
from test_source import BINDING

class FulcraSourceTests(unittest.TestCase):
    def source(self,**changes):
        calls=[]
        def get(url,headers):
            calls.append((url,headers))
            if url.endswith('/user/v1alpha1/info'):return {'userid':changes.get('owner',BINDING['owner_id'])}
            if '/user/v1/deploy/project/' in url:return {'id':BINDING['project_id'],'domain':changes.get('domain','example.my.fulcra.ai')}
            if '/data/v1/updates?' in url:return {'data_types':{},'file_changes':[]}
            return {'source':'checked'}
        return FulcraSource({**BINDING,'cli':'/example/fulcra-api'},get=get,token_provider=lambda:'private.token.value'),calls
    def test_owner_and_project_are_verified_before_credential_reaches_only_owned_dashboard(self):
        s,calls=self.source();s.connect();s.summary()
        self.assertEqual(len(calls),3)
        self.assertEqual(calls[-1][0],'https://example.my.fulcra.ai/api/unblock/display')
        self.assertEqual(calls[-1][1]['Cookie'],'fulcra_access_token=private.token.value')
        self.assertNotIn('Cookie',calls[0][1]);self.assertNotIn('Authorization',calls[-1][1])
    def test_changed_owner_or_origin_blocks_forwarding(self):
        for change in ({'owner':'foreign'},{'domain':'other.my.fulcra.ai'}):
            s,calls=self.source(**change)
            with self.assertRaises(ValueError):s.connect()
            self.assertFalse(any('/api/unblock/' in url for url,_ in calls))
    def test_update_queries_use_processing_time_range_with_explicit_utc(self):
        s,calls=self.source();s.connect();result=s.updates(0,60)
        self.assertEqual((result['start_time'],result['end_time']),(0,60))
        self.assertIn('/data/v1/updates?',calls[-1][0])
        self.assertIn('start_time=1970-01-01T00%3A00%3A00%2B00%3A00',calls[-1][0])
        self.assertNotIn('Cookie',calls[-1][1])
    def test_unverified_hosts_cannot_receive_credentials(self):
        with self.assertRaises(ValueError):FulcraSource({**BINDING,'origin':'https://example.com','cli':'/example'})

    def test_configured_local_summary_command_runs_without_shell_or_forwarding_token(self):
        import sys,json
        marker={'source':'checked','items':[]}
        s,_=self.source();s.config['summary_command']=[sys.executable,'-c','import json; print(json.dumps('+repr(marker)+'))']
        s.connect();self.assertEqual(s.summary(),marker)
        s.config['summary_command']=[sys.executable,'-c','raise SystemExit(2)']
        with self.assertRaises(ValueError):s.summary()
