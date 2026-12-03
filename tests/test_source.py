import tempfile
import unittest
from pathlib import Path
from source import Feed, validate_summary
from server import read_json

OWNER='11111111-1111-4111-a111-111111111111'
RID='22222222-2222-4222-a222-222222222222'
ANNOTATION='MomentAnnotation/33333333-3333-4333-a333-333333333333'
BINDING={'owner_id':OWNER,'project_id':RID,'origin':'https://example.my.fulcra.ai','annotation_id':ANNOTATION}

class FakeSource:
    binding=BINDING
    def __init__(self):self.reads=0;self.changed=0;self.fail=False;self.ranges=[]
    def connect(self):
        if self.fail:raise ValueError('unavailable')
    def summary(self):
        self.reads+=1
        return {'principal':{'kind':'owner','id':OWNER},'source':'checked','annotation':ANNOTATION,'checked_at':1000,'items':[{'request_id':RID,'state':'needs_you','agent_name':'Example','demo':False,'created_at':None}]}
    def updates(self,start,end):
        self.ranges.append((start,end))
        return {'start_time':start,'end_time':end,'data_types':{ANNOTATION:self.changed},'file_changes':[]}

class FeedTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'snapshot.json';self.source=FakeSource()
    def feed(self):return Feed(self.source,self.path,read_json,clock=lambda:1000)
    def test_verified_baseline_survives_restart_and_zero_changes_without_losing_waiting_work(self):
        self.feed().tick();f=self.feed();f.tick()
        self.assertEqual(self.source.reads,1)
        self.assertEqual(read_json(self.path)['items'][0]['state'],'needs_you')
        self.assertEqual(self.source.ranges[-1],(-800,1000))
    def test_positive_updates_refresh_and_failure_is_offline_with_cache_retained(self):
        f=self.feed();f.tick();self.source.changed=1;f.tick();self.assertEqual(self.source.reads,2)
        self.source.fail=True;f.tick();s=read_json(self.path)
        self.assertEqual(s['source'],'unavailable');self.assertEqual(len(s['items']),1)
    def test_malformed_change_envelope_cannot_claim_quiet(self):
        f=self.feed();f.tick();self.source.updates=lambda start,end:{'data_types':{}}
        f.tick();self.assertEqual(read_json(self.path)['source'],'unavailable')
    def test_binding_changes_cannot_reuse_or_overwrite_another_inbox(self):
        f=self.feed();f.tick();self.source.binding={**BINDING,'owner_id':RID};f.tick()
        self.assertEqual(read_json(self.path)['source'],'unavailable');self.assertEqual(self.source.reads,1)
    def test_full_reconciliation_has_a_maximum_interval(self):
        f=self.feed();f.tick();f.clock=lambda:1901
        self.source.summary=lambda:{'principal':{'kind':'owner','id':OWNER},'source':'checked','annotation':ANNOTATION,'checked_at':1901,'items':[]}
        f.tick();s=read_json(self.path)
        self.assertEqual(s['_feed']['reconciled_at'],1901);self.assertEqual(s['items'],[])
    def test_foreign_stale_or_malformed_summary_cannot_produce_checked_empty(self):
        s=self.source.summary()
        for change in ({'last_known':True},{'principal':{'kind':'owner','id':RID}},{'checked_at':0},{'annotation':'wrong'},{'items':[{'request_id':RID,'state':'unknown'}]}):
            with self.assertRaises(ValueError):validate_summary({**s,**change},BINDING,1000)

    def test_failed_refresh_after_a_positive_signal_is_retried_even_if_next_signal_is_empty(self):
        f=self.feed();f.tick();original=self.source.summary
        def unavailable():raise OSError('temporary')
        self.source.changed=1;self.source.summary=unavailable;f.tick()
        self.source.changed=0;self.source.summary=original;f.tick()
        self.assertEqual(self.source.reads,2)

    def test_one_processed_change_is_not_replayed_for_the_entire_overlap(self):
        f=self.feed();f.tick();self.source.changed=1;f.clock=lambda:1001;f.tick()
        for now in (1002,1060,1120):
            f.clock=lambda now=now:now;f.tick()
        self.assertEqual(self.source.reads,2)
        self.assertEqual(self.source.ranges[-1][0],-800)
    def test_thousands_of_valid_rows_remain_readable_after_atomic_save(self):
        original=self.source.summary
        def many():
            s=original();s['items']=[{**s['items'][0],'request_id':f'{i:08x}-2222-4222-a222-222222222222'} for i in range(4000)];return s
        self.source.summary=many;self.feed().tick()
        self.assertEqual(len(read_json(self.path)['items']),4000)

    def test_oversized_refresh_cannot_restore_quiet_without_successful_full_read(self):
        f=self.feed();f.tick()
        def too_many():
            self.source.reads+=1
            return {'principal':{'kind':'owner','id':OWNER},'source':'checked','annotation':ANNOTATION,'checked_at':1000,'items':[{'request_id':f'{i:08x}-2222-4222-a222-222222222222','state':'needs_you','agent_name':'X'*100,'created_at':None,'demo':False} for i in range(5000)]}
        self.source.changed=1;self.source.summary=too_many;f.tick()
        self.assertEqual(read_json(self.path)['source'],'unavailable')
        self.source.changed=0;f.tick()
        self.assertEqual(read_json(self.path)['source'],'unavailable')
        self.assertEqual(self.source.reads,3)
