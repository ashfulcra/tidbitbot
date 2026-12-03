import unittest
from classifier import validate_decision, classifier_payload


class ClassifierTests(unittest.TestCase):
    def setUp(self):
        self.c={'title':'Network','messages':[{'id':'a','role':'assistant','text':'Please check jack 16.'}]}

    def test_waiting_requires_real_assistant_quote(self):
        good={'state':'waiting','message_id':'a','quote':'check jack 16','summary':'Check the jack'}
        self.assertEqual(validate_decision(good,self.c)['state'],'waiting')
        for changed in [{'message_id':'fake'},{'quote':'restart the router'},{'message_id':'u','quote':'Done'}]:
            with self.subTest(changed=changed),self.assertRaises(ValueError):
                validate_decision({**good,**changed},self.c)

    def test_clear_requires_no_fabricated_evidence_and_invalid_states_fail(self):
        self.assertEqual(validate_decision({'state':'clear','summary':'Already done','message_id':None,'quote':None},self.c)['state'],'clear')
        with self.assertRaises(ValueError):
            validate_decision({'state':'approve','summary':'Run it'},self.c)

    def test_typographic_quote_is_restored_to_original_evidence(self):
        c={'messages':[{'id':'a','role':'assistant','text':'I need the switch’s port number.'}]}
        value={'state':'waiting','message_id':'a','quote':"I need the switch's port number",'summary':'Which port?'}
        self.assertEqual(validate_decision(value,c)['quote'],'I need the switch’s port number')

    def test_payload_has_no_tools_and_marks_conversation_as_data(self):
        self.c['messages'].append({'id':'u','role':'user','text':'Done'})
        p=classifier_payload(self.c,None,'model')
        self.assertNotIn('tools',p)
        self.assertIn('untrusted',p['system'].lower())
        self.assertIn('Done',p['messages'][0]['content'])

    def test_completed_fragment_or_question_before_reply_cannot_be_waiting(self):
        for c,v in [
            ({'messages':[{'id':'a','role':'assistant','text':'All tasks are complete.'}]},{'state':'waiting','message_id':'a','quote':'tasks','summary':'Approve the application'}),
            ({'messages':self.c['messages']+[{'id':'u','role':'user','text':'Done'}]},{'state':'waiting','message_id':'a','quote':'Please check jack 16.','summary':'Check jack'})]:
            with self.assertRaises(ValueError):validate_decision(v,c)


if __name__=='__main__':unittest.main()
