import unittest
from classifier import validate_decision, classifier_payload


class ClassifierTests(unittest.TestCase):
    def setUp(self):
        self.c={'title':'Network','messages':[{'id':'a','role':'assistant','text':'Please check jack 16.'},{'id':'u','role':'user','text':'Done'}]}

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
        value={'state':'waiting','message_id':'a','quote':"switch's port number",'summary':'Which port?'}
        self.assertEqual(validate_decision(value,c)['quote'],'switch’s port number')

    def test_payload_has_no_tools_and_marks_conversation_as_data(self):
        p=classifier_payload(self.c,None,'model')
        self.assertNotIn('tools',p)
        self.assertIn('untrusted',p['system'].lower())
        self.assertIn('Done',p['messages'][0]['content'])


if __name__=='__main__':unittest.main()
