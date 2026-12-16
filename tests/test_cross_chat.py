import unittest
from cross_chat import build_check,validate_resolutions,validate_reconciliation,request_fingerprint


class CrossChatTests(unittest.TestCase):
    def records(self):
        old={'source':'claude','session_id':'old','title':'Example App','revision':'r1','messages':[{'id':'ask','role':'assistant','time':10,'text':'Example App: Should Morgan use external beta review or join the internal team?'}]}
        new={'source':'claude','session_id':'new','title':'Example App iOS','revision':'r2','truncated':True,'messages':[{'id':'done','role':'assistant','time':20,'text':'Example App external beta review was submitted. Morgan will get the invite automatically. Nothing for you to do.'}]}
        row={'request_id':'q','source_kind':'claude','agent_name':old['title'],'created_at':10,'decision':'Choose beta testing route for Morgan','evidence':{'session_id':'old','message_id':'ask','quote':'Should Morgan use external beta review or join the internal team?'}}
        return old,new,row

    def test_later_related_message_is_considered_even_when_older_context_truncated(self):
        old,new,row=self.records();check=build_check({'q':row},[old,new])
        self.assertEqual(check['requests'][0]['request_id'],'q')
        self.assertEqual(check['candidates'][0]['message_id'],'done')

    def test_resolution_requires_exact_later_evidence_from_selected_chat(self):
        old,new,row=self.records();check=build_check({'q':row},[old,new])
        evidence={'source':'claude','session_id':'new','message_id':'done','quote':'Morgan will get the invite automatically. Nothing for you to do.'}
        result={'resolutions':[{'request_id':'q','evidence':evidence,'reason':'The external route is already submitted.'}]}
        self.assertEqual(validate_resolutions(result,check)[0]['request_id'],'q')
        for change in [{'message_id':'invented'},{'quote':'All approved'},{'session_id':'elsewhere'}]:
            with self.assertRaises(ValueError):validate_resolutions({'resolutions':[{**result['resolutions'][0],'evidence':{**evidence,**change}}]},check)

    def test_missing_or_older_time_and_unrelated_chat_cannot_resolve(self):
        old,new,row=self.records()
        for timestamp in (None,5):
            new['messages'][0]['time']=timestamp
            self.assertEqual(build_check({'q':row},[old,new])['candidates'],[])
        new['messages'][0].update(time=20,text='Garden check complete. No watering needed.')
        new['title']='Garden'
        self.assertEqual(build_check({'q':row},[old,new])['candidates'],[])

    def test_request_identity_survives_unrelated_progress_but_not_changed_request(self):
        old,new,row=self.records();first=request_fingerprint(row,old)
        old['revision']='new question'
        self.assertEqual(first,request_fingerprint(row,old))
        old['messages'][0]['text']+=' This is now for a different account.'
        self.assertNotEqual(first,request_fingerprint(row,old))

    def test_checked_entries_do_not_starve_the_next_request(self):
        old,new,row=self.records()
        rows={str(i):{**row,'request_id':str(i)} for i in range(9)}
        first=build_check(rows,[old,new])
        self.assertEqual(len(first['requests']),8)
        checked={r['request_id']:r['check_revision'] for r in first['requests']}
        second=build_check(rows,[old,new],checked_requests=checked)
        self.assertEqual([r['request_id'] for r in second['requests']],['8'])
        # New native evidence invalidates that request's checked revision.
        new['messages'].append({'id':'changed','role':'assistant','time':60,'text':'Correction: Example App external beta review failed; Morgan needs to resubmit.'})
        new['revision']='changed'
        self.assertEqual(len(build_check(rows,[old,new],checked_requests=checked)['requests']),8)

    def test_different_valid_quote_from_the_same_request_does_not_reopen_it(self):
        old,new,row=self.records();first=request_fingerprint(row,old)
        row['evidence']={**row['evidence'],'quote':'external beta review or join the internal team?'}
        self.assertEqual(first,request_fingerprint(row,old))

    def test_completion_progress_in_same_chat_survives_a_later_unrelated_update(self):
        old,new,row=self.records()
        old['messages'].extend([new['messages'][0],{'id':'progress','role':'assistant','time':30,'text':'I am now checking an unrelated background job.'}])
        check=build_check({'q':row},[old])
        self.assertIn('done',[c['message_id'] for c in check['candidates']])
        self.assertEqual(check['candidates'][0]['current_terminal']['id'],'progress')

    def test_related_chat_completion_is_not_lost_when_it_is_not_the_terminal_message(self):
        old,new,row=self.records()
        new['messages'].append({'id':'progress','role':'assistant','time':30,'text':'I am now checking an unrelated background job.'})
        self.assertIn('done',[c['message_id'] for c in build_check({'q':row},[old,new])['candidates']])

    def test_reopening_needs_a_later_explicit_record_and_old_proof_cannot_override_it(self):
        old,new,row=self.records()
        evidence={'source':'claude','session_id':'new','message_id':'done','quote':new['messages'][0]['text']}
        prior=validate_resolutions({'resolutions':[{'request_id':'q','evidence':evidence,'reason':'Submitted'}]},build_check({'q':row},[old,new]))[0]
        new['revision']='r3'
        correction={'id':'retract','role':'assistant','time':30,'text':'Correction: Example App external beta review failed. Morgan needs the external submission completed.'}
        new['messages'].append(correction)
        check=build_check({'q':row},[old,new],{'q':prior})
        reopened=validate_reconciliation({'resolutions':[],'reopenings':[{'request_id':'q','evidence':{**evidence,'message_id':'retract','quote':correction['text']},'reason':'Submission was retracted'}]},check)[0]
        self.assertEqual(reopened['state'],'reopened')
        with self.assertRaises(ValueError):
            validate_resolutions({'resolutions':[{'request_id':'q','evidence':evidence,'reason':'Old completion'}]},build_check({'q':row},[old,new],{'q':reopened}))

    def test_verified_completion_time_cannot_move_backwards(self):
        old,new,row=self.records()
        later={**new['messages'][0],'id':'later','time':50}
        new['messages'].append(later);new['revision']='r3'
        evidence={'source':'claude','session_id':'new','message_id':'later','quote':later['text']}
        prior=validate_resolutions({'resolutions':[{'request_id':'q','evidence':evidence,'reason':'Verified at time 50'}]},build_check({'q':row},[old,new]))[0]
        with self.assertRaises(ValueError):
            validate_resolutions({'resolutions':[{'request_id':'q','evidence':{**evidence,'message_id':'done'},'reason':'Older proof at time 20'}]},build_check({'q':row},[old,new],{'q':prior}))

    def test_native_hooks_and_scheduled_issues_are_not_cross_chat_permissions(self):
        old,new,row=self.records()
        for extra in ({'source_kind':'claude_hook'},{'issue_id':'scheduled-issue'}):
            self.assertEqual(build_check({'q':{**row,**extra}},[old,new])['requests'],[])
