import unittest
from projection import candidates,validate_groups,apply_groups,fingerprint


class ProjectionTests(unittest.TestCase):
    def rows(self):
        return {k:{'request_id':k,'agent_id':k,'correlation_scope':'project','created_at':1,'evidence':{'quote':'Should test account abc get Teaser?'},'decision':'Decide test account abc Teaser access'} for k in ('a','b')}

    def test_duplicate_reports_keep_all_provenance(self):
        rows=self.rows();groups=validate_groups({'groups':[['a','b']]},rows)
        projected=apply_groups(rows,candidates(rows),groups)
        self.assertEqual(len(projected),1)
        self.assertEqual(len(projected['a']['corroborating_evidence']),2)

    def test_no_request_can_be_dropped_or_cross_scopes(self):
        rows=self.rows()
        for groups in ([['a']],[['a','a'],['b']],[['a','foreign'],['b']]):
            with self.assertRaises(ValueError):validate_groups({'groups':groups},rows)
        rows['b']['correlation_scope']='other'
        with self.assertRaises(ValueError):validate_groups({'groups':[['a','b']]},rows)

    def test_changed_quote_invalidates_old_merge(self):
        rows=self.rows();first=fingerprint(rows)
        rows['b']['evidence']['quote']='Should another account get Diligence?'
        self.assertNotEqual(first,fingerprint(rows))
