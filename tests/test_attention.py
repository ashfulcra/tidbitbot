import unittest
from attention import select_state

class AttentionTests(unittest.TestCase):
    def state(self, rows=None, **extra):
        return {'source':'checked','checked_at':1000,'items':rows or [],**extra}
    def test_verified_empty_is_idle(self):
        self.assertEqual(select_state(self.state(),1005)['mode'],'idle')
    def test_minimum_wait_filters_counts_rotation_and_includes_only_strictly_older_requests(self):
        rows=[{'request_id':'young','agent_name':'Young','state':'needs_you','created_at':2000,'urgency':'urgent'},
              {'request_id':'boundary','agent_name':'Boundary','state':'needs_you','created_at':1000},
              {'request_id':'old','agent_name':'Old','state':'needs_you','created_at':999}]
        snapshot={'source':'checked','checked_at':2800,'items':rows}
        s=select_state(snapshot,2800,minimum_wait_seconds=1800,rotation_slot=8)
        self.assertEqual((s['agent_label'],s['count'],s['agent_count']),('OLD',1,1))
        # Time alone makes the boundary request eligible; no new inbox event needed.
        s=select_state(snapshot,2801,minimum_wait_seconds=1800,rotation_slot=1)
        self.assertEqual((s['agent_label'],s['count']),('BOUNDARY',2))
    def test_newer_requests_stay_quiet_and_missing_age_is_unknown(self):
        row={'request_id':'new','state':'needs_you','created_at':900}
        s=select_state(self.state([row]),1005,minimum_wait_seconds=1800)
        self.assertEqual((s['mode'],s['count']),('idle',0))
        row.pop('created_at')
        self.assertEqual(select_state(self.state([row]),1005,minimum_wait_seconds=1800)['mode'],'unknown')
    def test_failure_or_stale_is_unknown_not_idle(self):
        for s in [self.state(source='unavailable'),self.state(checked_at=100),{},self.state(last_known=True),self.state(checked_at=2000)]:
            self.assertEqual(select_state(s,1005)['mode'],'unknown')
    def test_completed_and_demo_requests_do_not_interrupt(self):
        rows=[{'request_id':'a','state':'completed'},{'request_id':'b','state':'needs_you','demo':True}]
        self.assertEqual(select_state(self.state(rows),1005)['mode'],'idle')
    def test_platform_label_comes_from_native_provenance_not_agent_name(self):
        for kind,label in [('codex','CODEX'),('codex_hook','CODEX'),('claude','CLAUDE'),('claude_hook','CLAUDE'),('other','SOURCE ?')]:
            row={'request_id':'a','state':'needs_you','agent_name':'Claude Codex Helper','source_kind':kind}
            s=select_state(self.state([row]),1005)
            self.assertEqual(s['source_label'],label)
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

class RotationTests(unittest.TestCase):
    def test_distinct_workflow_issues_each_get_a_turn(self):
        rows=[{'request_id':k,'issue_id':k,'agent_id':'same-job','agent_name':'Checks','state':'needs_you','decision':k} for k in ('first','second')]
        snapshot={'source':'checked','checked_at':1000,'items':rows}
        self.assertEqual([select_state(snapshot,1001,rotation_slot=i)['request_text'] for i in range(2)],['FIRST','SECOND'])
    def test_actual_source_severity_is_preserved_for_full_screen_alerts(self):
        for row,expected in [({'state':'needs_you'},'normal'),({'state':'conflict'},'warning'),({'state':'uncertain_action'},'warning'),({'state':'needs_you','urgency':'urgent'},'urgent')]:
            s=select_state({'source':'checked','checked_at':1000,'items':[{'request_id':'a',**row}]},1001)
            self.assertEqual(s['alert_severity'],expected)
    def test_waiting_age_adds_bounded_reminder_emphasis_without_inventing_urgency(self):
        row={'request_id':'a','agent_name':'Alpha','state':'needs_you','created_at':100}
        levels=[]
        for now in [101,701,3701]:
            s=select_state({'source':'checked','checked_at':now,'items':[row]},now)
            self.assertEqual(s['mode'],'attention')
            levels.append(s['reminder_level'])
        self.assertEqual(levels,[0,1,2])
    def test_full_footer_abbreviates_singularity_and_carries_request_context(self):
        row={'request_id':'a','agent_name':'Singularity Duet Worker','state':'needs_you','decision':'Approve the Singularity network change'}
        state=select_state({'source':'checked','checked_at':1000,'items':[row]},1001)
        self.assertEqual(state['agent_label'],'SS DUET WORKER')
        self.assertEqual(state['request_text'],'APPROVE THE SS NETWORK CHANGE')
        self.assertTrue(state['project'].startswith('SS '))

    def test_every_waiting_agent_gets_a_turn_without_duplicate_questions_dominating(self):
        rows=[{'request_id':'a1','agent_name':'Alpha','state':'needs_you','created_at':1},
              {'request_id':'a2','agent_name':'Alpha','state':'needs_you','created_at':2},
              {'request_id':'b','agent_name':'Beta','state':'needs_you','created_at':3},
              {'request_id':'c','agent_name':'Gamma','state':'needs_you','created_at':4}]
        snapshot={'source':'checked','checked_at':1000,'items':rows}
        states=[select_state(snapshot,1001,rotation_slot=i) for i in range(4)]
        self.assertEqual([s['project'] for s in states],['ALPHA','BETA','GAMMA','ALPHA'])
        self.assertEqual([s['count'] for s in states],[4,4,4,4])
        self.assertEqual([s['agent_count'] for s in states],[3,3,3,3])
    def test_resolved_and_snoozed_agents_do_not_occupy_rotation_slots(self):
        rows=[{'request_id':'a','agent_name':'Alpha','state':'completed'},
              {'request_id':'b','agent_name':'Beta','state':'needs_you','snoozed_until':1100},
              {'request_id':'c','agent_name':'Gamma','state':'needs_you'}]
        s=select_state({'source':'checked','checked_at':1000,'items':rows},1001,rotation_slot=4)
        self.assertEqual((s['project'],s['count'],s['agent_count']),('GAMMA',1,1))

    def test_shared_project_does_not_replace_each_agents_identity(self):
        rows=[{'request_id':'a','agent_name':'Alpha','project':'Shared','state':'needs_you'},
              {'request_id':'b','agent_name':'Beta','project':'Shared','state':'needs_you'}]
        snapshot={'source':'checked','checked_at':1000,'items':rows}
        self.assertEqual([select_state(snapshot,1001,rotation_slot=i)['project'] for i in (0,1)],['ALPHA','BETA'])
