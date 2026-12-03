import json
import tempfile
import unittest
from pathlib import Path
from native_readers import conversation
from native_source import NativeFeed


def session(text='Please measure the wall.',reply=None):
    messages=[{'id':'a','role':'assistant','text':text,'time':100}]
    if reply:messages.append({'id':'u','role':'user','text':reply,'time':110})
    return conversation('codex','one','Network',messages)


def result(c,provider='codex',complete=True):
    return {'provider':provider,'conversations':c,'complete':complete,'issues':[]}


class NativeFeedTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.path=self.root/'snapshot.json';self.cache=self.root/'cache.json'
        self.now=120
        self.rows=[session()];self.calls=0
    def tearDown(self):self.tmp.cleanup()
    def classify(self,c,prior=None):
        self.calls+=1
        if c['messages'][-1]['role']=='user':return {'state':'clear','summary':'Answered','message_id':None,'quote':None}
        return {'state':'waiting','message_id':'a','quote':'measure the wall','summary':'Measure the wall'}
    def feed(self,readers=None,classifier=None,budget=10):
        return NativeFeed(readers or {'codex':lambda:result(self.rows)},classifier or self.classify,self.path,self.cache,clock=lambda:self.now,budget=budget)
    def read(self):return json.loads(self.path.read_text())

    def test_native_ask_gets_stable_identity_and_unchanged_restart_reuses_cache(self):
        self.feed().tick();a=self.read();self.feed().tick();b=self.read()
        self.assertEqual(len(a['items']),1)
        self.assertEqual(a['items'][0]['agent_name'],'Network')
        self.assertEqual(a['items'][0]['request_id'],b['items'][0]['request_id'])
        self.assertEqual(self.calls,1)
        self.assertEqual(self.cache.stat().st_mode&0o777,0o600)

    def test_real_reply_reclassifies_and_clears(self):
        f=self.feed();f.tick();self.rows=[session(reply='It is 8 feet')];f.tick()
        self.assertEqual(self.read()['items'],[])
        self.assertEqual(self.calls,2)

    def test_changed_conversation_is_not_old_wait_if_classification_fails(self):
        f=self.feed();f.tick();self.rows=[session(reply='Done')]
        def fail(*a):raise TimeoutError()
        self.feed(classifier=fail).tick()
        self.assertEqual(self.read()['items'],[])
        self.assertTrue(self.read()['partial'])

    def test_one_failed_provider_does_not_hide_checked_request(self):
        def fail():raise OSError('private message must not enter logs')
        f=self.feed(readers={'codex':lambda:result(self.rows),'claude':fail});f.tick()
        self.assertEqual(len(self.read()['items']),1)
        self.assertEqual(self.read()['source'],'checked')
        self.assertTrue(self.read()['partial'])
        self.assertNotIn('private message',self.path.read_text())

    def test_failure_never_relabels_stale_old_items_as_current(self):
        self.feed().tick()
        def fail():raise OSError()
        self.feed(readers={'codex':fail}).tick()
        self.assertEqual(self.read()['items'],[])
        self.assertTrue(self.read()['partial'])

    def test_budget_deferred_conversations_are_unknown_not_clear(self):
        self.feed(budget=0).tick()
        self.assertEqual(self.calls,0)
        self.assertTrue(self.read()['partial'])
        self.assertEqual(self.read()['coverage']['codex']['unclassified'],1)

    def test_invalid_model_quote_cannot_make_attention(self):
        self.feed(classifier=lambda *a:{'state':'waiting','message_id':'a','quote':'Invented','summary':'fake'}).tick()
        self.assertEqual(self.read()['items'],[])
        self.assertTrue(self.read()['partial'])

    def test_missing_session_removed_from_feed(self):
        f=self.feed();f.tick();self.rows=[];f.tick()
        self.assertEqual(self.read()['items'],[])

    def test_native_hook_prompt_overrides_duplicate_text_request_until_resolved(self):
        from native_hooks import record_event
        events=self.root/'events.db'
        record_event(events,'codex',{'session_id':'one','hook_event_name':'PermissionRequest','tool_name':'Bash'},119)
        f=self.feed();f.events_path=events;f.tick()
        self.assertEqual(len(self.read()['items']),1)
        self.assertEqual(self.read()['items'][0]['source_kind'],'codex_hook')
        self.assertEqual(self.calls,0)
        record_event(events,'codex',{'session_id':'one','hook_event_name':'PostToolUse','tool_name':'Bash'},120)
        f.tick()
        self.assertEqual(self.read()['items'][0]['source_kind'],'codex')

    def test_slow_reconciliation_does_not_refresh_old_source_check_time(self):
        from attention import select_state
        def slow(c,prior):
            self.now=400
            return self.classify(c,prior)
        self.feed(classifier=slow).tick()
        self.assertEqual(select_state(self.read(),400)['mode'],'unknown')

    def test_independent_classifications_can_progress_concurrently(self):
        import threading
        other={**session(),'session_id':'two','title':'Second'}
        self.rows.append(other)
        barrier=threading.Barrier(2)
        def slow(c,prior):
            barrier.wait(timeout=.5)
            return self.classify(c,prior)
        self.feed(classifier=slow).tick()
        self.assertEqual(len(self.read()['items']),2)

    def test_reply_is_removed_before_any_remote_classification(self):
        self.feed().tick();self.rows=[session(reply='Done')]
        observed=[]
        def inspect(c,prior):
            observed.append(self.read()['items'])
            return self.classify(c,prior)
        self.feed(classifier=inspect).tick()
        self.assertEqual(observed,[[]])
        self.assertEqual(self.read()['items'],[])

    def test_new_human_reply_overrules_pending_hook_and_old_hook_expires(self):
        from native_hooks import record_event
        events=self.root/'events.db'
        record_event(events,'codex',{'session_id':'one','hook_event_name':'PermissionRequest','tool_name':'Bash'},105)
        self.rows=[session(reply='Done')];f=self.feed();f.events_path=events;f.tick()
        self.assertEqual(self.read()['items'],[])
        self.rows=[session()];self.now=1000;f.tick()
        self.assertNotIn('codex_hook',[r['source_kind'] for r in self.read()['items']])

    def test_cache_is_pruned_when_sessions_disappear(self):
        f=self.feed();f.tick();self.rows=[];f.tick()
        self.assertEqual(json.loads(self.cache.read_text())['sessions'],{})

    def test_capacity_limit_still_publishes_readable_partial_snapshot(self):
        from server import read_json
        f=self.feed()
        cache={str(i):{'decision':{'quote':'😀'*500,'summary':'x'*200}} for i in range(600)}
        rows={str(i):{'request_id':str(i),'agent_name':'Agent','state':'needs_you','decision':'😀'*200,'evidence':{'quote':'😀'*500}} for i in range(600)}
        f._publish(cache,rows,{'codex':{'checked':True,'complete':True,'issues':[]}})
        self.assertIsNotNone(read_json(self.cache))
        self.assertIsNotNone(read_json(self.path))
        self.assertTrue(self.read()['partial'])

    def test_refresh_deadline_returns_with_deferred_unknown(self):
        import time
        def slow(*args):time.sleep(.2);return self.classify(*args)
        f=self.feed(classifier=slow);f.deadline=.01
        t=time.monotonic();f.tick()
        self.assertLess(time.monotonic()-t,.15)
        self.assertTrue(self.read()['partial'])


if __name__=='__main__':unittest.main()
