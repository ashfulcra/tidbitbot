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
        def slow(c,prior):
            self.now=400
            return self.classify(c,prior)
        self.feed(classifier=slow).tick()
        self.assertEqual(self.read()['checked_at'],120)


if __name__=='__main__':unittest.main()
