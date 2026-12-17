import unittest
from workflows import workflow_hint,merge_workflows,validate_workflow


class WorkflowTests(unittest.TestCase):
    def record(self,sid,text,at,project='/projects/demo',name='check',mid=None):
        hint=workflow_hint('<scheduled-task name="'+name+'" file="/task">automatic</scheduled-task>',project)
        return {'source':'claude','session_id':sid,'title':'Scheduled check','workflow':hint,'messages':[{'id':mid or sid,'role':'assistant','text':text,'time':at,'source_session_id':sid}],'truncated':False}

    def test_retries_fold_by_native_job_and_project_not_title_alone(self):
        a=self.record('one','Please reconnect ExamplePortal.',10)
        b=self.record('two','Please reconnect ExamplePortal again.',20)
        c=self.record('three','Please reconnect another account.',30,project='/projects/other')
        rows=merge_workflows([a,b,c])
        self.assertEqual(len(rows),2)
        self.assertEqual(len(rows[0]['messages']),2)
        self.assertEqual(rows[0]['member_ids'],['one','two'])

    def test_success_can_retire_older_failure_with_exact_later_evidence(self):
        c=merge_workflows([self.record('fail','Please reconnect ExamplePortal.',10),self.record('ok','ExamplePortal is working; the checks passed.',20)])[0]
        value={'issues':[],'resolved':[{'summary':'Sign-in restored','message_id':'ok','quote':'ExamplePortal is working','supersedes':['fail']}],'uncertain':False}
        self.assertEqual(validate_workflow(value,c)['issues'],[])
        with self.assertRaises(ValueError):validate_workflow({**value,'resolved':[{**value['resolved'][0],'message_id':'fail','quote':'Please reconnect ExamplePortal.','supersedes':['ok']}]},c)

    def test_distinct_questions_survive_same_workflow(self):
        c=merge_workflows([self.record('one','I cannot finish Alice setup without your access decision. Should Alice get Teaser access?',10),self.record('two','I cannot finish Bob setup without your access decision. Should Bob get Diligence access?',20)])[0]
        issues=[{'issue_key':'alice-teaser','state':'waiting','attention_kind':'human_action','summary':'Decide Alice access','message_id':'one','quote':'Should Alice get Teaser access?'}, {'issue_key':'bob-diligence','state':'waiting','attention_kind':'human_action','summary':'Decide Bob access','message_id':'two','quote':'Should Bob get Diligence access?'}]
        for issue in issues:issue['blocking_quote']=next(m['text'] for m in c['messages'] if m['id']==issue['message_id'])
        self.assertEqual(len(validate_workflow({'issues':issues,'resolved':[],'uncertain':False},c)['issues']),2)
        with self.assertRaises(ValueError):validate_workflow({'issues':[issues[0],issues[0]],'resolved':[],'uncertain':False},c)

    def test_quoted_success_from_other_workflow_cannot_clear_request(self):
        c=merge_workflows([self.record('one','Please reconnect ExamplePortal.',10)])[0]
        with self.assertRaises(ValueError):validate_workflow({'issues':[],'resolved':[{'summary':'Done','message_id':'foreign','quote':'ExamplePortal is working','supersedes':['one']}],'uncertain':False},c)

    def test_unknown_chronology_cannot_establish_resolution(self):
        c=merge_workflows([self.record('one','Please reconnect ExamplePortal.',None),self.record('two','ExamplePortal is working.',20)])[0]
        with self.assertRaises(ValueError):validate_workflow({'issues':[],'resolved':[{'summary':'Done','message_id':'two','quote':'ExamplePortal is working.','supersedes':['one']}],'uncertain':False},c)

    def test_protected_open_question_is_kept_past_recent_window(self):
        rows=[self.record('old','Should Alice get Teaser access?',1)]
        rows.extend(self.record(str(i),'No new activity '+str(i),i+2) for i in range(50))
        c=merge_workflows(rows,protected_ids={'old'})[0]
        self.assertIn('old',[m['id'] for m in c['messages']])
        self.assertLessEqual(len(c['messages']),32)

    def test_real_human_answer_can_resolve_earlier_question(self):
        c=merge_workflows([self.record('one','Should Alice get Teaser access?',10)])[0]
        c['messages'].append({'id':'reply','role':'user','text':'Yes, Alice may have Teaser.','time':20})
        result=validate_workflow({'issues':[],'resolved':[{'summary':'Answered','message_id':'reply','quote':'Alice may have Teaser','supersedes':['one']}],'uncertain':False},c)
        self.assertEqual(len(result['resolved']),1)

    def test_unused_connector_diagnostic_is_not_a_request(self):
        text='Two unused connectors have expired sign-ins but neither is needed.'
        c=merge_workflows([self.record('a',text,10)])[0]
        with self.assertRaises(ValueError):validate_workflow({'issues':[{'issue_key':'signin','state':'waiting','attention_kind':'human_action','message_id':'a','quote':text,'summary':'Reconnect'}],'resolved':[],'uncertain':False},c)

    def test_direct_question_without_current_dependency_is_not_blocked(self):
        text='Should Alice get Teaser access?'
        c=merge_workflows([self.record('a',text,10)])[0]
        with self.assertRaises(ValueError):validate_workflow({'issues':[{'issue_key':'alice','state':'waiting','attention_kind':'human_action','message_id':'a','quote':text,'summary':'Decide access'}],'resolved':[],'uncertain':False},c)

    def test_seventeen_protected_messages_that_fit_do_not_wedge_reconciliation(self):
        rows=[self.record(str(i),'Please confirm the same access request.',i) for i in range(17)]
        c=merge_workflows(rows,{str(i) for i in range(17)})[0]
        self.assertFalse(c['truncated'])

    def test_scheduled_report_about_another_agents_issue_is_not_an_alert(self):
        text='Another agent needs Alice to approve access; she has already been alerted. This check completed.'
        c=merge_workflows([self.record('a',text,10)])[0]
        with self.assertRaises(ValueError):validate_workflow({'issues':[{'issue_key':'alice','state':'waiting','attention_kind':'reported_issue','message_id':'a','quote':text,'summary':'Approve access'}],'resolved':[],'uncertain':False},c)

    def test_nonblocking_prior_report_is_excluded_without_claiming_resolution(self):
        text='The held connection is still waiting for Alice, who has already been told. This scheduled check completed.'
        c=merge_workflows([self.record('a',text,10)])[0]
        c['prior_requests']=[{'message_id':'a','quote':text,'summary':'Approve access'}]
        result=validate_workflow({'issues':[],'resolved':[],'excluded':[{'message_id':'a','quote':text,'reason':'reported_issue'}],'uncertain':False},c)
        self.assertEqual(result['issues'],[])
        self.assertEqual(result['resolved'],[])
        self.assertEqual(result['excluded'][0]['reason'],'reported_issue')

    def test_own_task_blocker_remains_visible(self):
        text='This scheduled check cannot continue until you sign in again.'
        c=merge_workflows([self.record('a',text,10)])[0]
        result=validate_workflow({'issues':[{'issue_key':'signin','state':'waiting','attention_kind':'task_blocked','message_id':'a','quote':text,'summary':'Reconnect the scheduled check'}],'resolved':[],'uncertain':False},c)
        self.assertEqual(result['issues'][0]['attention_kind'],'task_blocked')

    def test_remembered_hold_without_direct_escalation_is_not_a_human_action(self):
        text='No new investor activity. I took no action and sent no new alert. Morgan still needs to say whether the held connection was a test.'
        c=merge_workflows([self.record('a',text,10)])[0]
        issue={'issue_key':'held-connection','state':'waiting','attention_kind':'human_action','message_id':'a','quote':'Morgan still needs to say whether the held connection was a test.','summary':'Decide held connection access'}
        result=validate_workflow({'issues':[issue],'resolved':[],'uncertain':False},c)
        self.assertEqual(result['issues'],[])
        self.assertEqual(result['resolved'],[])
        self.assertEqual(result['excluded'][0]['quote'],'sent no new alert')
        c['prior_requests']=[issue]
        excluded=validate_workflow({'issues':[],'resolved':[],'excluded':[{'message_id':'a','quote':'sent no new alert','reason':'reported_issue'}],'uncertain':False},c)
        self.assertEqual(excluded['issues'],[])
        self.assertEqual(excluded['resolved'],[])

    def test_third_person_need_is_not_direct_escalation_even_without_no_alert_phrase(self):
        text='The old held request still needs a decision from Morgan.'
        c=merge_workflows([self.record('a',text,10)])[0]
        with self.assertRaises(ValueError):validate_workflow({'issues':[{'issue_key':'held','state':'waiting','attention_kind':'human_action','message_id':'a','quote':text,'summary':'Decide held request'}],'resolved':[],'uncertain':False},c)

    def test_direct_imperative_for_this_job_is_not_lost(self):
        for text in ('Confirm the recipient email so I can finish this scheduled check.','Reconnect ExamplePortal to let this sync continue.'):
            c=merge_workflows([self.record('a',text,10)])[0]
            result=validate_workflow({'issues':[{'issue_key':'direct-action','state':'waiting','attention_kind':'human_action','message_id':'a','quote':text,'summary':'Finish the scheduled check'}],'resolved':[],'uncertain':False},c)
            self.assertEqual(len(result['issues']),1)

    def test_no_new_alert_report_cannot_be_promoted_by_quoting_a_question(self):
        text='The old log asks: Should Alice get access? It was already reported; no new alert was sent.'
        c=merge_workflows([self.record('a',text,10)])[0]
        result=validate_workflow({'issues':[{'issue_key':'held','state':'waiting','attention_kind':'human_action','message_id':'a','quote':'Should Alice get access?','summary':'Decide access'}],'resolved':[],'uncertain':False},c)
        self.assertEqual(result['issues'],[])
        self.assertEqual(result['resolved'],[])
        self.assertEqual(result['excluded'][0]['reason'],'reported_issue')

    def test_old_no_alert_statement_does_not_hide_an_independent_current_request(self):
        text='No new alerts were sent for the old investor hold. Please confirm the recipient email so I can finish this scheduled check.'
        c=merge_workflows([self.record('a',text,10)])[0]
        result=validate_workflow({'issues':[{'issue_key':'email','state':'waiting','attention_kind':'human_action','message_id':'a','quote':'Please confirm the recipient email so I can finish this scheduled check.','summary':'Confirm recipient email'}],'resolved':[],'uncertain':False},c)
        self.assertEqual(len(result['issues']),1)
        self.assertEqual(result['excluded'],[])

    def test_collapsed_historical_reports_each_require_exclusion_proof(self):
        from native_source import NativeFeed
        quote='Morgan still needs to decide the old hold.'
        a=self.record('a','No new alert was sent. '+quote,10)
        b=self.record('b','The held decision is awaiting Morgan and was already reported.',20)
        c=merge_workflows([a,b])[0]
        value={'issues':[{'issue_key':'held','state':'waiting','attention_kind':'human_action','message_id':'a','quote':quote,'summary':'Decide old hold','related_ids':['b']}],'resolved':[],'uncertain':False}
        c['prior_requests']=NativeFeed._requests({'workflow_result':value})
        self.assertIsNone(c['prior_requests'][1]['quote'])
        result=validate_workflow(value,c)
        self.assertEqual({e['message_id'] for e in result['excluded']},{'a','b'})
        self.assertEqual(result['resolved'],[])
        # A collapsed related source that actually directly asks must survive
        # as uncertainty, rather than borrowing another source's exclusion.
        c['messages'][1]['text']='No new alert was sent for the old hold. Confirm the recipient email so I can finish this check.'
        c['prior_requests'][1]['quote']=c['messages'][1]['text']
        with self.assertRaises(ValueError):validate_workflow(value,c)

    def test_blocker_without_a_question_is_not_lost(self):
        text='Unable to authenticate to ExamplePortal; the scheduled sync cannot continue until you reconnect it.'
        c=merge_workflows([self.record('a',text,10)])[0]
        result=validate_workflow({'issues':[{'issue_key':'signin','state':'waiting','attention_kind':'task_blocked','message_id':'a','quote':text,'summary':'Restore scheduled sync authentication'}],'resolved':[],'uncertain':False},c)
        self.assertEqual(result['issues'][0]['attention_kind'],'task_blocked')
