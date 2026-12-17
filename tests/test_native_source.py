import json
import tempfile
import unittest
from pathlib import Path
from native_readers import conversation
from native_source import NativeFeed


def session(text='I cannot finish this plan until you measure the wall.',reply=None):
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
        return {'state':'waiting','attention_kind':'human_action','message_id':'a','quote':'measure the wall','blocking_quote':c['messages'][0]['text'],'summary':'Measure the wall'}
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

    def test_question_only_cannot_be_published_as_a_blocker(self):
        text='Would you prefer blue or green?';self.rows=[session(text)]
        f=self.feed(classifier=lambda *args:{'state':'waiting','message_id':'a','quote':text,'blocking_quote':text,'summary':'Choose colour'})
        f.tick();self.assertEqual(self.read()['items'],[])
        self.assertTrue(self.read()['partial'])

    def test_completion_progress_clears_without_a_final_answer_or_user_reply(self):
        def classify(c,prior):
            return {'state':'clear','message_id':None,'quote':None,'summary':'Sign-in completed; migration running'} if c['messages'][-1]['id']=='progress' else self.classify(c,prior)
        f=self.feed(classifier=classify);f.tick()
        self.assertEqual(len(self.read()['items']),1)
        self.rows=[conversation('codex','one','Network',session()['messages']+[{'id':'progress','role':'assistant','text':'The required sign-in succeeded. The migration is now running.','time':115}])]
        f.tick();self.assertEqual(self.read()['items'],[])

    def test_same_chat_clear_records_completion_and_keeps_it_across_restart(self):
        ask='I cannot continue the migration until you sign in to ExamplePortal.'
        self.rows=[session(ask)]
        def classify(c,prior):
            if len(c['messages'])>1:return {'state':'clear','message_id':None,'quote':None,'summary':'Sign-in succeeded'}
            return {'state':'waiting','message_id':'a','quote':ask,'blocking_quote':ask,'summary':'Sign in to ExamplePortal'}
        f=self.feed(classifier=classify);f.tick()
        request_id=self.read()['items'][0]['request_id']
        done={'id':'done','role':'assistant','text':'ExamplePortal sign-in succeeded. The migration is running.','time':115}
        self.rows=[conversation('codex','one','Network',session(ask)['messages']+[done])]
        calls=[]
        def reconcile(check):
            calls.append(check)
            return {'resolutions':[{'request_id':request_id,'evidence':{'source':'codex','session_id':'one','message_id':'done','quote':done['text']},'reason':'The required sign-in succeeded.'}]}
        f.request_reconciler=reconcile;f.tick()
        self.assertEqual(self.read()['items'],[])
        self.assertEqual(json.loads(self.cache.read_text())['resolved_requests'][request_id]['state'],'resolved')
        # A restart reuses the verified lifecycle without showing the retired ask.
        f=self.feed(classifier=classify);f.request_reconciler=reconcile;f.tick()
        self.assertEqual(self.read()['items'],[])
        self.assertEqual(len(calls),1)

        correction={'id':'retract','role':'assistant','text':'Correction: ExamplePortal sign-in was revoked. Please sign in again for the migration.','time':119}
        self.rows.append(conversation('codex','two','ExamplePortal migration',[correction]))
        def reopen(check):
            return {'reopenings':[{'request_id':request_id,'evidence':{'source':'codex','session_id':'two','message_id':'retract','quote':correction['text']},'reason':'The completed sign-in was revoked.'}]}
        f=self.feed(classifier=classify);f.request_reconciler=reopen;f.tick()
        self.assertIn(request_id,[r['request_id'] for r in self.read()['items']])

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

    def test_freshness_metadata_cannot_substitute_for_a_provider_read(self):
        self.feed()._publish({}, {}, {})
        self.assertTrue(self.read()['partial'])

    def test_budget_deferred_conversations_are_unknown_not_clear(self):
        self.feed(budget=0).tick()
        self.assertEqual(self.calls,0)
        self.assertTrue(self.read()['partial'])
        self.assertEqual(self.read()['coverage']['codex']['unclassified'],1)

    def test_invalid_model_quote_cannot_make_attention(self):
        self.feed(classifier=lambda *a:{'state':'waiting','attention_kind':'human_action','message_id':'a','quote':'Invented','summary':'fake'}).tick()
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

    def test_scheduled_retries_migrate_to_unique_actions_with_resolution_proof(self):
        from workflows import workflow_hint
        hint=workflow_hint('<scheduled-task name="check" file="/job">auto</scheduled-task>','/project')
        a={**session('Please reconnect ExamplePortal.'),'source':'claude','session_id':'fail','workflow':hint}
        b={**session('ExamplePortal check succeeded.'),'source':'claude','session_id':'ok','workflow':hint,
           'messages':[{'id':'b','role':'assistant','text':'ExamplePortal check succeeded.','time':110}]}
        old={'revision':a['revision'],'decision':{'state':'waiting','attention_kind':'human_action','message_id':'a','quote':'Please reconnect ExamplePortal.','summary':'Reconnect ExamplePortal'},'first_seen':105}
        from classifier import POLICY_HASH
        self.cache.write_text(json.dumps({'binding':None,'policy':POLICY_HASH,'sessions':{'claude:fail':old}}))
        observed=[]
        def reconcile(c,prior):
            observed.append(c)
            return {'issues':[],'resolved':[{'summary':'ExamplePortal recovered','message_id':'b','quote':'ExamplePortal check succeeded.','supersedes':['a']}],'uncertain':False}
        f=self.feed(readers={'claude':lambda:result([a,b],'claude')})
        f.workflow_classifier=reconcile;f.tick();f.tick()
        self.assertEqual(self.read()['items'],[])
        self.assertEqual(len(observed),1)
        self.assertEqual(observed[0]['prior_requests'][0]['message_id'],'a')

    def test_different_decisions_from_one_workflow_have_distinct_ids_and_context(self):
        from workflows import workflow_hint
        a={**session('I cannot finish Alice setup without your decision. Should Alice get Teaser access?'),'source':'claude','workflow':workflow_hint('<scheduled-task name="check" file="/job">auto</scheduled-task>','/project')}
        a['messages'].append({'id':'b','role':'assistant','text':'I cannot finish Bob setup without your decision. Should Bob get Diligence access?','time':110})
        def reconcile(c,prior):
            return {'issues':[{'issue_key':name,'state':'waiting','attention_kind':'human_action','message_id':mid,'quote':quote,'blocking_quote':next(m['text'] for m in c['messages'] if m['id']==mid),'summary':summary} for name,mid,quote,summary in [('alice','a','Should Alice get Teaser access?','Decide Alice Teaser access'),('bob','b','Should Bob get Diligence access?','Decide Bob Diligence access')]],'resolved':[],'uncertain':False}
        f=self.feed(readers={'claude':lambda:result([a],'claude')});f.workflow_classifier=reconcile;f.tick()
        items=self.read()['items']
        self.assertEqual(len(items),2)
        self.assertEqual(len({i['issue_id'] for i in items}),2)
        self.assertEqual({i['decision'] for i in items},{'Decide Alice Teaser access','Decide Bob Diligence access'})

    def test_scheduled_source_evidence_expires_even_when_cache_is_freshly_read(self):
        from workflows import workflow_hint
        a={**session('This scheduled check cannot continue until you sign in again.'),'source':'claude','workflow':workflow_hint('<scheduled-task name="check" file="/job">auto</scheduled-task>','/project')}
        self.now=100+86400;calls=[]
        def classify(c,prior):
            calls.append(c)
            return {'issues':[{'issue_key':'signin','state':'waiting','attention_kind':'task_blocked','message_id':'a','quote':a['messages'][0]['text'],'summary':'Restore scheduled check sign-in'}],'resolved':[],'uncertain':False}
        f=self.feed(readers={'claude':lambda:result([a],'claude')});f.workflow_classifier=classify
        f.tick();self.assertEqual(len(self.read()['items']),1)
        self.now+=1;f.tick()
        self.assertEqual(self.read()['items'],[])
        self.assertEqual(self.read()['coverage']['scheduled_freshness']['excluded_stale'],1)
        self.assertEqual(len(calls),1)
        cached=next(iter(json.loads(self.cache.read_text())['sessions'].values()))['workflow_result']
        self.assertEqual(len(cached['issues']),1)
        self.assertEqual(cached['resolved'],[])

    def test_fresh_scheduled_confirmation_preserves_original_waiting_age(self):
        from workflows import workflow_hint
        from attention import select_state
        a={**session('Please sign in to unblock this check.'),'source':'claude','workflow':workflow_hint('<scheduled-task name="check" file="/job">auto</scheduled-task>','/project')}
        a['messages'].append({'id':'b','role':'assistant','time':100000,'text':'This check still cannot continue until you sign in.'})
        self.now=100001
        f=self.feed(readers={'claude':lambda:result([a],'claude')})
        f.workflow_classifier=lambda *args:{'issues':[{'issue_key':'signin','state':'waiting','attention_kind':'task_blocked','message_id':'b','quote':a['messages'][1]['text'],'summary':'Restore check sign-in','related_ids':['a']}],'resolved':[],'uncertain':False}
        f.tick();row=self.read()['items'][0]
        self.assertEqual((row['created_at'],row['evidence_confirmed_at']),(100,100000))
        self.assertEqual(select_state(self.read(),self.now,minimum_wait_seconds=1800)['mode'],'attention')

    def test_old_question_does_not_backdate_a_new_real_blocker(self):
        from workflows import workflow_hint
        from attention import select_state
        a={**session('Which colour do you prefer?'),'source':'claude','workflow':workflow_hint('<scheduled-task name="check" file="/job">auto</scheduled-task>','/project')}
        text='I cannot finish the requested order until you approve the colour.'
        a['messages'].append({'id':'b','role':'assistant','time':100000,'text':text});self.now=100001
        f=self.feed(readers={'claude':lambda:result([a],'claude')})
        f.workflow_classifier=lambda *args:{'issues':[{'issue_key':'colour','state':'waiting','attention_kind':'task_blocked','message_id':'b','quote':text,'summary':'Approve order colour','related_ids':['a']}],'resolved':[],'uncertain':False}
        f.tick();self.assertEqual(self.read()['items'][0]['created_at'],100000)
        self.assertEqual(select_state(self.read(),self.now,minimum_wait_seconds=1800)['count'],0)

    def test_missing_scheduled_source_time_cannot_be_replaced_by_discovery_time(self):
        from workflows import workflow_hint
        a={**session('This check cannot continue without sign-in.'),'source':'claude','workflow':workflow_hint('<scheduled-task name="check" file="/job">auto</scheduled-task>','/project')}
        a['messages'][0]['time']=None
        f=self.feed(readers={'claude':lambda:result([a],'claude')})
        f.workflow_classifier=lambda *args:{'issues':[{'issue_key':'signin','state':'waiting','attention_kind':'task_blocked','message_id':'a','quote':a['messages'][0]['text'],'summary':'Restore check sign-in'}],'resolved':[],'uncertain':False}
        f.tick();self.assertEqual(self.read()['items'],[])
        self.assertFalse(self.read()['coverage']['scheduled_freshness']['complete'])

    def test_workflow_keeps_native_member_hook(self):
        from workflows import workflow_hint
        from native_hooks import record_event
        a={**session('Routine report.'),'source':'claude','workflow':workflow_hint('<scheduled-task name="check" file="/job">auto</scheduled-task>','/project')}
        events=self.root/'events.db';record_event(events,'claude',{'session_id':'one','hook_event_name':'PermissionRequest','tool_name':'Bash'},119)
        f=self.feed(readers={'claude':lambda:result([a],'claude')});f.events_path=events
        f.workflow_classifier=lambda *args:{'issues':[],'resolved':[],'uncertain':False}
        f.tick()
        self.assertEqual(self.read()['items'][0]['source_kind'],'claude_hook')

    def test_workflow_hook_does_not_hide_a_different_held_decision(self):
        from workflows import workflow_hint
        from native_hooks import record_event
        a={**session('I cannot finish this setup without your decision. Should Alice get Teaser access?'),'source':'claude','workflow':workflow_hint('<scheduled-task name="check" file="/job">auto</scheduled-task>','/project')}
        events=self.root/'events.db';record_event(events,'claude',{'session_id':'one','hook_event_name':'PermissionRequest','tool_name':'Bash'},119)
        f=self.feed(readers={'claude':lambda:result([a],'claude')});f.events_path=events
        f.workflow_classifier=lambda *args:{'issues':[{'issue_key':'alice','state':'waiting','attention_kind':'human_action','message_id':'a','quote':a['messages'][0]['text'],'summary':'Decide Alice access'}],'resolved':[],'uncertain':False}
        f.tick();self.assertEqual(len(self.read()['items']),2)

    def test_cross_chat_completion_retires_old_request_and_survives_restart(self):
        old=conversation('codex','one','Example App',[{'id':'a','role':'assistant','text':'I cannot finish Example App distribution without your route decision. Should Morgan use external beta review or join the internal team for Example App?','time':100}])
        new=conversation('codex','two','Example App iOS',[{'id':'done','role':'assistant','text':'Example App external beta review submitted. Morgan gets the invite automatically; nothing for you to do.','time':110}])
        self.rows=[old,new];calls=[]
        def classify(c,prior):
            return {'state':'clear','message_id':None,'quote':None,'summary':'Submitted'} if c['session_id']=='two' else {'state':'waiting','message_id':'a','quote':old['messages'][0]['text'],'blocking_quote':old['messages'][0]['text'],'summary':'Choose Morgan beta route'}
        def reconcile(check):
            calls.append(check)
            return {'resolutions':[{'request_id':check['requests'][0]['request_id'],'evidence':{'source':'codex','session_id':'two','message_id':'done','quote':'Morgan gets the invite automatically; nothing for you to do.'},'reason':'The external route has already been submitted.'}]}
        for _ in range(2):
            f=self.feed(classifier=classify);f.request_reconciler=reconcile;f.tick()
            self.assertEqual(self.read()['items'],[])
        self.assertEqual(len(calls),1)
        self.assertEqual(len(json.loads(self.cache.read_text())['resolved_requests']),1)

        # Changing classifier policy rechecks cached decisions without erasing
        # independently verified completion facts or flashing the old request.
        saved=json.loads(self.cache.read_text());saved['policy']='older-policy'
        for entry in saved['sessions'].values():entry.pop('decision_policy',None)
        self.cache.write_text(json.dumps(saved))
        f=self.feed(classifier=classify);f.request_reconciler=reconcile;f.tick()
        self.assertEqual(self.read()['items'],[])
        self.assertEqual(len(json.loads(self.cache.read_text())['resolved_requests']),1)

        # Unrelated later progress is not proof that a completed request reopened.
        updated=conversation('codex','two','Example App iOS',new['messages']+[{'id':'progress','role':'assistant','time':112,'text':'I am now checking the unrelated background service.'}])
        self.rows=[old,updated]
        def uncertain(check):
            self.assertEqual(self.read()['items'],[])
            return {'resolutions':[]}
        f=self.feed(classifier=classify);f.request_reconciler=uncertain;f.tick()
        self.assertEqual(self.read()['items'],[])

        # A later correction in the completion chat invalidates the withdrawal.
        correction=conversation('codex','two','Example App iOS',[{'id':'corrected','role':'assistant','time':115,'text':'Correction: Example App external beta review was not submitted for Morgan.'}])
        self.rows=[old,correction]
        def retract(check):
            calls.append(check)
            return {'resolutions':[],'reopenings':[{'request_id':check['requests'][0]['request_id'],'evidence':{'source':'codex','session_id':'two','message_id':'corrected','quote':correction['messages'][0]['text']},'reason':'The completion source explicitly retracts the submission.'}]}
        f=self.feed(classifier=classify);f.request_reconciler=retract;f.tick()
        self.assertEqual(len(self.read()['items']),1)
        self.assertEqual(len(calls),2)


if __name__=='__main__':unittest.main()
