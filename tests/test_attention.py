import unittest
from attention import select_state

class AttentionTests(unittest.TestCase):
    def state(self, rows=None, **extra):
        return {'source':'checked','checked_at':1000,'items':rows or [],**extra}
    def test_verified_empty_is_idle(self):
        self.assertEqual(select_state(self.state(),1005)['mode'],'idle')
    def test_failure_or_stale_is_unknown_not_idle(self):
        for s in [self.state(source='unavailable'),self.state(checked_at=100),{},self.state(last_known=True),self.state(checked_at=2000)]:
            self.assertEqual(select_state(s,1005)['mode'],'unknown')
    def test_completed_and_demo_requests_do_not_interrupt(self):
        rows=[{'request_id':'a','state':'completed'},{'request_id':'b','state':'needs_you','demo':True}]
        self.assertEqual(select_state(self.state(rows),1005)['mode'],'idle')
    def test_deduplicates_real_needs_and_selects_urgent_first(self):
        normal={'request_id':'a','state':'needs_you','project':'Example Project','created_at':10}
        urgent={'request_id':'b','state':'needs_you','project':'Backup','created_at':20,'urgency':'urgent'}
        x=select_state(self.state([normal,urgent,dict(normal)]),1005)
        self.assertEqual((x['mode'],x['count'],x['project']),('urgent',2,'BACKUP'))
    def test_malformed_data_fails_closed_and_text_is_only_data(self):
        for s in [self.state(items='bad'),self.state([{'state':'needs_you'}])]:
            self.assertEqual(select_state(s,1005)['mode'],'unknown')
        x=select_state(self.state([{'request_id':'a','state':'needs_you','project':'<script>x</script>'}]),1005)
        self.assertNotIn('<',x['project'])
    def test_acknowledged_answered_snoozed_do_not_imply_approval(self):
        for state in ['answered','acknowledged','resumed','completed','withdrawn']:
            self.assertEqual(select_state(self.state([{'request_id':'a','state':state}]),1005)['mode'],'idle')
        x=select_state(self.state([{'request_id':'a','state':'needs_you','snoozed_until':1100}]),1005)
        self.assertEqual((x['mode'],x['count']),('snoozed',1))

if __name__=='__main__':unittest.main()

class ConflictTests(unittest.TestCase):
    def test_conflicting_terminal_and_pending_is_unknown_in_both_orders(self):
        pending={'request_id':'same','state':'needs_you','project':'HOME'}
        answered={'request_id':'same','state':'answered','project':'HOME'}
        for rows in [[pending,answered],[answered,pending]]:
            self.assertEqual(select_state({'source':'checked','checked_at':1000,'items':rows},1001)['mode'],'unknown')
    def test_missing_or_invalid_state_cannot_claim_empty(self):
        for row in [{},{'request_id':'a'},{'request_id':'a','state':None},{'request_id':'a','state':'surprise'}]:
            self.assertEqual(select_state({'source':'checked','checked_at':1000,'items':[row]},1001)['mode'],'unknown')

class NativeInboxStateTests(unittest.TestCase):
    def test_native_conflicts_and_uncertain_effects_still_need_the_human(self):
        for status in ('conflict','answer_conflict','uncertain_action'):
            row={'request_id':'native','state':status,'agent_name':'HOME','created_at':10}
            state=select_state({'source':'checked','checked_at':1000,'items':[row]},1001)
            self.assertEqual((state['mode'],state['count']),('attention',1),status)
    def test_answer_awaiting_worker_pickup_does_not_alert_the_human(self):
        row={'request_id':'native','state':'awaiting_pickup'}
        self.assertEqual(select_state({'source':'checked','checked_at':1000,'items':[row]},1001)['mode'],'idle')
