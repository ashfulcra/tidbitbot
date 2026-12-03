"""Read-only source refresh; the same private file holds cache and checkpoint."""
import json
import os
import tempfile
import time
import uuid
from pathlib import Path
from attention import select_state, timestamp

STATES={'needs_you','conflict','answer_conflict','uncertain_action','awaiting_pickup','answered','acknowledged','resumed','completed','withdrawn','cancelled','snoozed'}


def validate_summary(data,binding,now):
    if not isinstance(data,dict) or data.get('source')!='checked' or data.get('last_known') or data.get('principal')!={'kind':'owner','id':binding['owner_id']} or data.get('annotation')!=binding['annotation_id']:
        raise ValueError('Unverified display source')
    checked=timestamp(data.get('checked_at'))
    if not -10<=now-checked<=180:raise ValueError('Stale display source')
    rows=data.get('items')
    if not isinstance(rows,list) or len(rows)>5000:raise ValueError('Invalid items')
    for r in rows:
        if not isinstance(r,dict):raise ValueError('Invalid item')
        uuid.UUID(r['request_id'])
        if r.get('state') not in STATES or type(r.get('demo')) is not bool or not isinstance(r.get('agent_name'),str) or len(r['agent_name'])>100:raise ValueError('Invalid item')
        if r.get('created_at') is not None:timestamp(r['created_at'])
    if select_state({'source':'checked','checked_at':checked,'items':rows},now)['mode']=='unknown':raise ValueError('Invalid snapshot')
    return {'source':'checked','checked_at':checked,'items':rows}


def atomic_write(path,value):
    path=Path(path)
    if path.is_symlink():raise ValueError('Unsafe snapshot path')
    encoded=json.dumps(value,ensure_ascii=False).encode()
    if len(encoded)>1024*1024:raise ValueError('Snapshot exceeds reader limit')
    fd,name=tempfile.mkstemp(prefix='.'+path.name+'.',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as f:
            f.write(encoded);f.flush();os.fsync(f.fileno())
        os.replace(name,path)
    finally:
        if os.path.exists(name):os.unlink(name)


class Feed:
    def __init__(self,source,path,reader,clock=time.time,max_reconcile=900):
        self.source,self.path,self.reader,self.clock=source,Path(path),reader,clock
        self.max_reconcile=max_reconcile
    def tick(self):
        old=self.reader(self.path)
        cache=old.get('_feed') if isinstance(old,dict) else None
        if not isinstance(cache,dict):cache=None
        prior_items=old.get('items',[]) if cache else []
        started=self.clock()
        try:
            self.source.connect()
            binding=self.source.binding
            if cache and cache.get('binding')!=binding:raise ValueError('Inbox binding changed')
            reset=not cache or started-timestamp(cache['window_started_at'])>=self.max_reconcile
            # Keep the lower bound fixed within each reconciliation window.
            # Comparing counts across moving overlap ranges could miss a new
            # arrival when an older arrival falls out of the same-sized range.
            start=started-1800 if reset else timestamp(cache['window_start'])
            updates=self.source.updates(start,started)
            if not isinstance(updates,dict) or abs(timestamp(updates.get('start_time'))-start)>1 or abs(timestamp(updates.get('end_time'))-started)>1 or not isinstance(updates.get('data_types'),dict):raise ValueError('Invalid change summary')
            counts=updates['data_types']
            if any(not isinstance(k,str) or type(v) is not int or v<0 for k,v in counts.items()):raise ValueError('Invalid change counts')
            count=counts.get(binding['annotation_id'],0)
            full=reset or cache.get('needs_reconcile') or count!=cache['change_count'] or started-timestamp(cache['reconciled_at'])>=self.max_reconcile
            if full:
                if cache:cache={**cache,'needs_reconcile':True}
                summary=validate_summary(self.source.summary(),binding,self.clock())
                cache={'binding':binding,'reconciled_at':started,'checkpoint':started,'window_start':start,'window_started_at':started if reset else cache['window_started_at'],'change_count':count,'source_checked_at':summary['checked_at'],'change_checked_at':started}
            else:
                summary=validate_summary({'source':'checked','checked_at':started,'items':prior_items,'principal':{'kind':'owner','id':binding['owner_id']},'annotation':binding['annotation_id']},binding,started)
                cache={**cache,'checkpoint':started,'change_checked_at':started}
            snapshot={**summary,'checked_at':self.clock(),'_feed':cache}
        except Exception:
            snapshot={'source':'unavailable','checked_at':self.clock(),'items':prior_items,'reason':'inbox_read_failed','_feed':cache}
        try:atomic_write(self.path,snapshot)
        except ValueError:
            previous=old.get('_feed') if isinstance(old,dict) else None
            if isinstance(previous,dict):previous={**previous,'needs_reconcile':True}
            atomic_write(self.path,{'source':'unavailable','checked_at':self.clock(),'items':prior_items,'reason':'snapshot_limit','_feed':previous})
    def run(self,stop,interval=60):
        while not stop.is_set():
            try:self.tick()
            except Exception:pass # File failures age out; credentials stay out of logs.
            stop.wait(interval)
