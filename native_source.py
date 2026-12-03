"""Cached native attention reconciliation inside the existing image process."""
import time
import uuid
import json
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path
from classifier import validate_decision, POLICY_HASH
from source import atomic_write


class NativeFeed:
    def __init__(self, readers, classifier, path, cache_path, clock=time.time, budget=48,
                 binding=None, events_path=None, deadline=90):
        self.readers,self.classifier=readers,classifier
        self.path,self.cache_path=Path(path),Path(cache_path)
        if self.path.resolve()==self.cache_path.resolve():
            raise ValueError('Native cache must be separate from snapshot')
        self.clock,self.budget,self.binding=clock,budget,binding
        self.events_path,self.deadline=events_path,deadline

    def _publish(self, cache, rows, coverage):
        statuses={p:{**s,'complete':s.get('complete',False) and not s.get('unclassified',0)} for p,s in coverage.items()}
        def bounded(values):
            kept={};size=0
            for k,v in values.items():
                cost=len(json.dumps({k:v},ensure_ascii=False).encode())+2
                if size+cost>768000:continue
                kept[k]=v;size+=cost
            return kept
        saved_cache=bounded(cache);saved_rows=bounded(rows)
        if len(saved_cache)<len(cache) or len(saved_rows)<len(rows):
            statuses['capacity']={'checked':False,'complete':False,'issues':['bounded_partial_snapshot']}
        partial=not statuses or any(not s['complete'] for s in statuses.values())
        snapshot={'source':'checked','checked_at':self.clock(),'items':list(saved_rows.values()),
                  'partial':partial,'coverage':statuses,'_native':{'binding':self.binding}}
        atomic_write(self.cache_path,{'binding':self.binding,'policy':POLICY_HASH,'sessions':saved_cache})
        atomic_write(self.path,snapshot)

    def _row(self,c,decision,checked,first_seen):
        key=c['source']+':'+c['session_id']
        evidence=next(m for m in c['messages'] if m['id']==decision['message_id'])
        return {'request_id':str(uuid.uuid5(uuid.NAMESPACE_URL,key+':'+decision['message_id'])),
                'agent_id':key,'agent_name':c['title'],'source_kind':c['source'],
                'state':'needs_you','demo':False,'created_at':evidence.get('time') or first_seen,
                'source_checked_at':checked,'decision':decision['quote'][:200],
                'evidence':{'message_id':evidence['id'],'quote':decision['quote']}}

    def tick(self):
        from server import read_json
        old=read_json(self.cache_path)
        cache=old.get('sessions',{}) if isinstance(old,dict) and old.get('binding')==self.binding and old.get('policy')==POLICY_HASH else {}
        coverage={p:{'checked':False,'complete':False,'issues':['checking'],'unclassified':0} for p in self.readers}
        rows={};jobs=[];remaining=self.budget;events={}
        # Invalidate the previous snapshot before potentially slow work.
        self._publish(cache,rows,coverage)
        if self.events_path:
            from native_hooks import read_events
            try:events={r['provider']+':'+r['session_id']:r for r in read_events(self.events_path)}
            except Exception:coverage['native_hooks']={'checked':False,'complete':False,'issues':['event_read_failed'],'unclassified':0}
        for provider,reader in self.readers.items():
            try:
                pending_ids=[k.split(':',1)[1] for k,v in cache.items() if k.startswith(provider+':') and v.get('decision',{}).get('state')=='waiting']
                if hasattr(reader,'set_pending'):reader.set_pending(pending_ids)
                result=reader();checked=self.clock();cs=result['conversations']
                if result['provider']!=provider or not isinstance(cs,list) or len(cs)>384:
                    raise ValueError('Invalid native source')
                status={'checked':True,'checked_at':checked,'complete':bool(result['complete']),
                        'issues':list(result['issues']),'sessions':len(cs),'unclassified':0}
                coverage[provider]=status
                current={provider+':'+c['session_id'] for c in cs}
                cache={k:v for k,v in cache.items() if not k.startswith(provider+':') or k in current}
                for c in cs:
                    key=provider+':'+c['session_id'];event=events.get(key,{})
                    pending=event.get('pending')
                    later_reply=pending and any(m['role']=='user' and m.get('time') is not None and m['time']>pending['created_at'] for m in c['messages'])
                    if pending and not later_reply and 0<=checked-pending['created_at']<=180:
                        identity=key+':hook:'+str(pending['created_at'])+':'+str(pending.get('id'))
                        rows[key]={'request_id':str(uuid.uuid5(uuid.NAMESPACE_URL,identity)),
                            'agent_id':key,'agent_name':c['title'],'source_kind':provider+'_hook',
                            'state':'needs_you','demo':False,'created_at':pending['created_at'],
                            'source_checked_at':pending['created_at'],'decision':pending['text'][:200],
                            'evidence':{'event':event['last_event']}}
                        continue
                    if pending and not later_reply:
                        status['issues'].append('unverified_hook_expired');status['complete']=False
                    prior=cache.get(key);same=prior and prior.get('revision')==c['revision']
                    if same and prior.get('decision'):
                        try:
                            d=validate_decision(prior['decision'],c)
                            if d['state']=='waiting':rows[key]=self._row(c,d,checked,prior['first_seen'])
                            elif d['state']=='uncertain':status['unclassified']+=1
                            continue
                        except (ValueError,KeyError):pass
                    status['unclassified']+=1
                    if c['truncated']:
                        status['issues'].append('context_truncated')
                    elif remaining and not (same and prior.get('retry_after',0)>self.clock()):
                        remaining-=1;jobs.append((provider,key,c,prior,checked))
                status['issues']=sorted(set(status['issues']))
            except Exception:
                coverage[provider]={'checked':False,'complete':False,'issues':['source_read_failed'],'unclassified':0}
                rows={k:v for k,v in rows.items() if not k.startswith(provider+':')}
            self._publish(cache,rows,coverage)
        # Never queue a long serial backlog behind one provider. No worker
        # mutates cache or snapshots; only this thread commits checked results.
        end=time.monotonic()+self.deadline
        def classify(job):
            _,_,c,prior,_=job
            return validate_decision(self.classifier(c,prior.get('decision') if prior else None),c)
        pool=ThreadPoolExecutor(max_workers=3,thread_name_prefix='attention-classifier')
        active={};queue=iter(jobs)
        def submit():
            try:
                job=next(queue);active[pool.submit(classify,job)]=job
            except StopIteration:pass
        try:
            for _ in range(3):submit()
            while active and time.monotonic()<end:
                done,_=wait(active,timeout=max(0,end-time.monotonic()),return_when=FIRST_COMPLETED)
                if not done:break
                for future in done:
                    provider,key,c,prior,checked=active.pop(future)
                    try:
                        d=future.result()
                        first_seen=prior.get('first_seen',self.clock()) if prior and prior.get('decision',{}).get('message_id')==d.get('message_id') else self.clock()
                        cache[key]={'revision':c['revision'],'decision':d,'first_seen':first_seen}
                        if d['state']!='uncertain':coverage[provider]['unclassified']-=1
                        if d['state']=='waiting':rows[key]=self._row(c,d,checked,first_seen)
                    except Exception:
                        cache[key]={'revision':c['revision'],'retry_after':self.clock()+300}
                    self._publish(cache,rows,coverage)
                    if time.monotonic()<end:submit()
        finally:
            pool.shutdown(wait=False,cancel_futures=True)
        self._publish(cache,rows,coverage)

    def run(self, stop, interval=30):
        while not stop.is_set():
            try:self.tick()
            except Exception:pass  # Failed writes age out; never quiets.
            stop.wait(interval)
