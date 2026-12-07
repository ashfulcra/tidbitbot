import unittest
from cross_chat import build_check,validate_resolutions,request_fingerprint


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

    def test_changed_original_chat_invalidates_prior_resolution(self):
        old,new,row=self.records();first=request_fingerprint(row,old)
        old['revision']='new question'
        self.assertNotEqual(first,request_fingerprint(row,old))

    def test_native_hooks_and_scheduled_issues_are_not_cross_chat_permissions(self):
        old,new,row=self.records()
        for extra in ({'source_kind':'claude_hook'},{'issue_id':'scheduled-issue'}):
            self.assertEqual(build_check({'q':{**row,**extra}},[old,new])['requests'],[])
