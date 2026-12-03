"""Cached native attention reconciliation inside the existing image process."""
import time
import uuid
from pathlib import Path
from classifier import validate_decision
from source import atomic_write


class NativeFeed:
    def __init__(self, readers, classifier, path, cache_path, clock=time.time, budget=48, binding=None):
        self.readers,self.classifier=readers,classifier
        self.path,self.cache_path=Path(path),Path(cache_path)
        if self.path.resolve()==self.cache_path.resolve():
            raise ValueError('Native cache must be separate from snapshot')
        self.clock,self.budget,self.binding=clock,budget,binding

    def tick(self):
        from server import read_json
        old=read_json(self.cache_path)
        cache=old.get('sessions',{}) if isinstance(old,dict) and old.get('binding')==self.binding else {}
        coverage={};items=[];remaining=self.budget
        for provider,reader in self.readers.items():
            try:
                result=reader()
                conversations=result['conversations']
                if result['provider']!=provider or not isinstance(conversations,list) or len(conversations)>256:
                    raise ValueError('Invalid native source')
                status={'checked':True,'complete':bool(result['complete']),'issues':list(result['issues']),
                        'sessions':len(conversations),'unclassified':0}
                for c in conversations:
                    key=provider+':'+c['session_id']
                    prior=cache.get(key)
                    same=prior and prior.get('revision')==c['revision']
                    decision=None
                    if same and prior.get('decision'):
                        decision=validate_decision(prior['decision'],c)
                    elif c['truncated']:
                        status['issues'].append('context_truncated')
                    elif remaining and not (same and prior.get('retry_after',0)>self.clock()):
                        remaining-=1
                        try:
                            decision=validate_decision(self.classifier(c,prior.get('decision') if prior else None),c)
                            cache[key]={'revision':c['revision'],'decision':decision,'classified_at':self.clock()}
                        except Exception:
                            cache[key]={'revision':c['revision'],'retry_after':self.clock()+300}
                    if not decision or decision['state']=='uncertain':
                        status['unclassified']+=1
                        continue
                    if decision['state']=='waiting':
                        evidence=next(m for m in c['messages'] if m['id']==decision['message_id'])
                        items.append({'request_id':str(uuid.uuid5(uuid.NAMESPACE_URL,key+':'+decision['message_id'])),
                            'agent_id':key,'agent_name':c['title'],'source_kind':provider,
                            'state':'needs_you','demo':False,'created_at':evidence['time'],
                            'decision':decision['summary'],'evidence':{'message_id':evidence['id'],'quote':decision['quote']}})
                status['issues']=sorted(set(status['issues']))
                if status['unclassified']:status['complete']=False
                coverage[provider]=status
            except Exception:
                coverage[provider]={'checked':False,'complete':False,'issues':['source_read_failed'],'unclassified':0}
        partial=not coverage or any(not x['complete'] for x in coverage.values())
        snapshot={'source':'checked','checked_at':self.clock(),'items':items,'partial':partial,
                  'coverage':coverage,'_native':{'binding':self.binding}}
        # Cache and snapshot are separate: an interrupted cache write cannot
        # make an unchecked snapshot appear current. Published evidence is final.
        atomic_write(self.cache_path,{'binding':self.binding,'sessions':cache})
        atomic_write(self.path,snapshot)

    def run(self, stop, interval=30):
        while not stop.is_set():
            try:self.tick()
            except Exception:pass  # A failed write ages out, never quiets.
            stop.wait(interval)
