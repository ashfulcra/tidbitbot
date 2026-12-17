"""Cached native attention reconciliation inside the existing image process."""
import time
import uuid
import json
import hashlib
import math
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path
from classifier import validate_decision, blocking_requirement, POLICY_HASH, SUMMARY_HASH
from source import atomic_write
from workflows import merge_workflows, validate_workflow, POLICY_HASH as WORKFLOW_POLICY
from projection import candidates, fingerprint, validate_groups, apply_groups
from cross_chat import build_check, validate_reconciliation, request_fingerprint


class NativeFeed:
    def __init__(self, readers, classifier, path, cache_path, clock=time.time, budget=48,
                 binding=None, events_path=None, deadline=90, workflow_classifier=None, group_classifier=None, request_reconciler=None, max_scheduled_evidence_age_seconds=86400):
        self.readers,self.classifier=readers,classifier
        self.path,self.cache_path=Path(path),Path(cache_path)
        if self.path.resolve()==self.cache_path.resolve():
            raise ValueError('Native cache must be separate from snapshot')
        self.clock,self.budget,self.binding=clock,budget,binding
        self.events_path,self.deadline=events_path,deadline
        self.workflow_classifier=workflow_classifier
        self.group_classifier=group_classifier
        self.request_reconciler=request_reconciler
        self.resolved_requests={};self.reconciliation_check={}
        self.observed_revisions={}
        self.projection={};self.hook_sessions=set()
        if type(max_scheduled_evidence_age_seconds) is not int or max_scheduled_evidence_age_seconds<=0:
            raise ValueError('Invalid scheduled evidence lifetime')
        self.max_scheduled_evidence_age_seconds=max_scheduled_evidence_age_seconds
        self.scheduled_stale=set();self.scheduled_unknown=set()

    def _is_resolved(self,row):
        record=self.resolved_requests.get(row['request_id'],{})
        if not row.get('_request_fingerprint') or record.get('fingerprint')!=row['_request_fingerprint']:return False
        return record.get('state','resolved')=='resolved'

    def _needs_completion_check(self,row):
        if not self._is_resolved(row):return True
        record=self.resolved_requests[row['request_id']];e=record.get('evidence',{})
        revision=self.observed_revisions.get((e.get('source'),e.get('session_id')))
        return row.get('_source_revision')!=record.get('request_revision') or revision!=e.get('revision')

    def _publish(self, cache, rows, coverage):
        statuses={p:{**s,'complete':s.get('complete',False) and not s.get('unclassified',0)} for p,s in coverage.items()}
        statuses['scheduled_freshness']={'checked':True,'complete':not self.scheduled_unknown,
            'max_evidence_age_seconds':self.max_scheduled_evidence_age_seconds,
            'excluded_stale':len(self.scheduled_stale),'unknown_source_time':len(self.scheduled_unknown)}
        if any(self._is_resolved(r) and self._needs_completion_check(r) for r in rows.values()):
            statuses['completion_recheck']={'checked':False,'complete':False,'issues':['completion_update_unverified']}
        rows={k:r for k,r in rows.items() if not self._is_resolved(r)}
        selected=candidates(rows)
        if selected and self.group_classifier:
            try:
                if self.projection.get('revision')!=fingerprint(selected):raise ValueError('Projection changed')
                groups=validate_groups({'groups':self.projection['groups']},selected)
                rows=apply_groups(rows,selected,groups)
            except (ValueError,KeyError):
                statuses['deduplication']={'checked':False,'complete':False,'issues':['grouping_unverified']}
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
        partial=not coverage or any(not s['complete'] for s in statuses.values())
        snapshot={'source':'checked','checked_at':self.clock(),'items':list(saved_rows.values()),
                  'partial':partial,'coverage':statuses,'_native':{'binding':self.binding}}
        atomic_write(self.cache_path,{'binding':self.binding,'policy':POLICY_HASH,'sessions':saved_cache,'projection':self.projection,
            'resolved_requests':self.resolved_requests,'reconciliation_check':self.reconciliation_check})
        atomic_write(self.path,snapshot)

    def _row(self,c,decision,checked,first_seen):
        key=c['source']+':'+c['session_id']
        evidence=next(m for m in c['messages'] if m['id']==decision['message_id'])
        identity=key+':'+decision.get('issue_key',decision['message_id'])
        row={'request_id':str(uuid.uuid5(uuid.NAMESPACE_URL,identity)),
                'agent_id':key,'agent_name':c['title'],'source_kind':c['source'],
                'state':'needs_you','demo':False,'created_at':evidence.get('time') or first_seen,
                'source_checked_at':checked,'decision':decision['summary'],
                'evidence':{'session_id':evidence.get('source_session_id',c['session_id']),
                            'message_id':evidence['id'],'quote':decision['quote']}}
        if decision.get('blocking_quote'):row['evidence']['blocking_quote']=decision['blocking_quote']
        if c.get('workflow'):
            row['issue_id']=identity
            row['correlation_scope']=hashlib.sha256(json.dumps([c['source'],c['workflow']['project']]).encode()).hexdigest()
        else:
            row['_request_fingerprint']=request_fingerprint(row,c)
            row['_source_revision']=c['revision']
        return row

    @staticmethod
    def _requests(entry):
        requests=list(entry.get('carry_requests',[]))
        if entry.get('workflow_result'):
            for d in entry['workflow_result']['issues']:
                requests.append({'message_id':d['message_id'],'quote':d['quote'],'summary':d['summary']})
                requests.extend({'message_id':mid,'quote':d.get('related_quotes',{}).get(mid),'summary':d['summary']} for mid in d.get('related_ids',[]))
        d=entry.get('decision',{})
        if d.get('state')=='waiting':requests.append(d)
        return list({r['message_id']:r for r in requests}.values())

    def _workflow_rows(self,c,d,checked,first_seen,rows):
        messages={m['id']:m for m in c['messages']}
        valid_time=lambda v:type(v) in (int,float) and math.isfinite(v)
        for issue in d['issues']:
            key=c['source']+':'+c['session_id']+':'+issue['issue_key']
            confirmed=messages[issue['message_id']].get('time')
            if not valid_time(confirmed) or confirmed>self.clock()+10:
                self.scheduled_unknown.add(key);continue
            if self.clock()-confirmed>self.max_scheduled_evidence_age_seconds:
                self.scheduled_stale.add(key);continue
            row=self._row(c,issue,checked,first_seen)
            # Confirmation freshness and original waiting age are different:
            # a repeated explicit blocker must not restart the 30-minute wait.
            times=[confirmed]+[messages[mid].get('time') for mid in issue.get('related_ids',[]) if blocking_requirement(messages[mid]['text'])]
            row['created_at']=min(t for t in times if valid_time(t) and t<=confirmed)
            row['evidence_confirmed_at']=confirmed
            rows[key]=row

    @staticmethod
    def _targets(c,ids):
        return list(dict.fromkeys(m['source_session_id'] for m in c['messages'] if m['id'] in ids))

    def _retiring_row(self,c,decision,checked,first_seen):
        if not decision or decision.get('state')!='waiting':return None
        message=next((m for m in c['messages'] if m['id']==decision.get('message_id') and m['role']=='assistant'),None)
        if not message or decision.get('quote','') not in message['text']:return None
        try:decision=validate_decision(decision,{**c,'messages':[m for m in c['messages'] if m['role']=='assistant']},require_blocker=True)
        except ValueError:return None
        return self._row(c,decision,checked,first_seen)

    def tick(self):
        from server import read_json
        old=read_json(self.cache_path)
        bound=isinstance(old,dict) and old.get('binding')==self.binding
        cache=old.get('sessions',{}) if bound else {}
        for entry in cache.values():
            if entry.get('decision'):entry.setdefault('decision_policy',old.get('policy'))
        self.projection=old.get('projection',{}) if bound else {}
        self.resolved_requests=old.get('resolved_requests',{}) if bound else {}
        self.reconciliation_check=old.get('reconciliation_check',{}) if bound else {}
        self.observed_revisions={}
        self.hook_sessions=set()
        self.scheduled_stale=set();self.scheduled_unknown=set()
        coverage={p:{'checked':False,'complete':False,'issues':['checking'],'unclassified':0} for p in self.readers}
        rows={};retiring={};jobs=[];remaining=self.budget;events={};conversations=[]
        # Invalidate the previous snapshot before potentially slow work.
        self._publish(cache,rows,coverage)
        if self.events_path:
            from native_hooks import read_events
            try:events={r['provider']+':'+r['session_id']:r for r in read_events(self.events_path)}
            except Exception:coverage['native_hooks']={'checked':False,'complete':False,'issues':['event_read_failed'],'unclassified':0}
        for provider,reader in self.readers.items():
            try:
                pending_ids=list(dict.fromkeys(sid for k,v in cache.items() if k.startswith(provider+':') and (self._requests(v) or v.get('workflow_result')) for sid in v.get('target_ids',v.get('member_ids',[k.split(':',1)[1]]))))
                completion_ids=[r['evidence']['session_id'] for r in self.resolved_requests.values() if r.get('evidence',{}).get('source')==provider]
                pending_ids=list(dict.fromkeys(completion_ids+pending_ids))
                protected_messages={}
                for key,entry in cache.items():
                    d=entry.get('retired_request') or entry.get('decision',{})
                    if key.startswith(provider+':') and d.get('state')=='waiting':
                        protected_messages.setdefault(key.split(':',1)[1],[]).append(d['message_id'])
                for r in self.resolved_requests.values():
                    e=r.get('evidence',{})
                    if e.get('source')==provider:protected_messages.setdefault(e['session_id'],[]).append(e['message_id'])
                if hasattr(reader,'set_protected'):reader.set_protected(protected_messages)
                if hasattr(reader,'set_pending'):reader.set_pending(pending_ids)
                result=reader();checked=self.clock();cs=result['conversations']
                if result['provider']!=provider or not isinstance(cs,list) or len(cs)>384:
                    raise ValueError('Invalid native source')
                status={'checked':True,'checked_at':checked,'complete':bool(result['complete']),
                        'issues':list(result['issues']),'sessions':len(cs),'unclassified':0}
                coverage[provider]=status
                conversations.extend(cs)
                self.observed_revisions.update({(c['source'],c['session_id']):c['revision'] for c in cs})
                if len(pending_ids)>128:status['issues'].append('pending_session_limit')
                protected={p['message_id'] for k,v in cache.items() if k.startswith(provider+':') for p in self._requests(v)}
                protected.update(mid for k,v in cache.items() if k.startswith(provider+':') for mid in v.get('protected_ids',[]))
                for raw in cs:
                    if not raw.get('workflow'):continue
                    native_key=provider+':'+raw['session_id'];event=events.get(native_key,{})
                    pending=event.get('pending')
                    answered=pending and any(m['role']=='user' and m.get('time') is not None and m['time']>pending['created_at'] for m in raw['messages'])
                    if pending and not answered and 0<=checked-pending['created_at']<=180:
                        self.hook_sessions.add(raw['session_id'])
                        rows[native_key+':hook']={'request_id':str(uuid.uuid5(uuid.NAMESPACE_URL,native_key+':hook:'+str(pending['created_at'])+':'+str(pending.get('id')))),
                            'agent_id':native_key,'agent_name':raw['title'],'source_kind':provider+'_hook',
                            'correlation_scope':hashlib.sha256(json.dumps([provider,raw['workflow']['project']]).encode()).hexdigest(),
                            'state':'needs_you','demo':False,'created_at':pending['created_at'],
                            'source_checked_at':pending['created_at'],'decision':pending['text'][:200],
                            'evidence':{'session_id':raw['session_id'],'event':event['last_event'],'quote':pending['text']}}
                    elif pending and not answered:status['issues'].append('unverified_hook_expired');status['complete']=False
                cs=merge_workflows(cs,protected)
                for c in cs:
                    if not c.get('workflow'):continue
                    entries=[cache[k] for k in [provider+':'+c['session_id'],*[provider+':'+sid for sid in c['member_ids']]] if k in cache]
                    requests=[r for entry in entries for r in self._requests(entry)]
                    c['prior_requests']=list({r['message_id']:r for r in requests}.values())
                    if c.get('sampled_runs'):status['issues'].append('workflow_history_sampled');status['complete']=False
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
                    if prior and not c.get('workflow'):
                        retired=self._retiring_row(c,prior.get('retired_request'),checked,prior.get('first_seen',checked))
                        if retired:retiring[key]=retired
                    if c.get('workflow'):
                        if same and prior.get('workflow_policy')==WORKFLOW_POLICY and prior.get('workflow_result') and (not prior['workflow_result']['uncertain'] or prior.get('retry_after',0)>self.clock()):
                            try:
                                d=validate_workflow(prior['workflow_result'],c)
                                self._workflow_rows(c,d,checked,prior['first_seen'],rows)
                                if d['uncertain']:status['unclassified']+=1
                                continue
                            except (ValueError,KeyError):pass
                        status['unclassified']+=1
                        if c['truncated']:status['issues'].append('context_truncated')
                        elif remaining and not (same and prior.get('retry_after',0)>self.clock()):
                            remaining-=1;jobs.append((provider,key,c,prior,checked))
                        # Keep pending provenance even if budget/deadline prevents
                        # classification, instead of losing old per-run requests.
                        cache[key]={'revision':c['revision'],'member_ids':c['member_ids'],
                            'target_ids':self._targets(c,protected),
                            'carry_requests':c['prior_requests'],'protected_ids':[m['id'] for m in c['messages'] if m['id'] in protected],
                            'retry_after':prior.get('retry_after',0) if same else 0}
                        continue
                    if same and prior.get('decision') and prior.get('decision_policy')==POLICY_HASH and (prior['decision'].get('state')!='waiting' or prior.get('summary_policy')==SUMMARY_HASH):
                        try:
                            d=validate_decision(prior['decision'],c,require_blocker=True)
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
            if c.get('workflow'):
                if not self.workflow_classifier:raise ValueError('Workflow classifier unavailable')
                return validate_workflow(self.workflow_classifier(c,prior.get('workflow_result') if prior else None),c)
            return validate_decision(self.classifier(c,prior.get('decision') if prior else None),c,require_blocker=True)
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
                        if c.get('workflow'):
                            first_seen=prior.get('first_seen',self.clock()) if prior else self.clock()
                            protected=[mid for issue in d['issues'] for mid in [issue['message_id'],*issue.get('related_ids',[])]]
                            protected.extend(mid for r in d['resolved'] for mid in [r['message_id'],*r['supersedes']])
                            protected.extend(e['message_id'] for e in d.get('excluded',[]))
                            cache[key]={'revision':c['revision'],'workflow_result':d,'workflow_policy':WORKFLOW_POLICY,
                                'member_ids':c['member_ids'],'protected_ids':protected,'first_seen':first_seen,
                                'target_ids':self._targets(c,set(protected)|{p['message_id'] for p in c['prior_requests']}),
                                'carry_requests':c['prior_requests'] if d['uncertain'] else [],
                                'retry_after':self.clock()+300 if d['uncertain'] else 0}
                            if not d['uncertain']:coverage[provider]['unclassified']-=1
                            self._workflow_rows(c,d,checked,first_seen,rows)
                            self._publish(cache,rows,coverage)
                            if time.monotonic()<end:submit()
                            continue
                        first_seen=prior.get('first_seen',self.clock()) if prior and prior.get('decision',{}).get('message_id')==d.get('message_id') else self.clock()
                        retired_request=prior.get('retired_request') if prior else None
                        if d['state']=='clear' and prior and prior.get('decision',{}).get('state')=='waiting':
                            retired_request=prior['decision']
                            retired=self._retiring_row(c,retired_request,checked,prior.get('first_seen',checked))
                            if retired:retiring[key]=retired
                        cache[key]={'revision':c['revision'],'decision':d,'decision_policy':POLICY_HASH,'first_seen':first_seen,'summary_policy':SUMMARY_HASH,
                            'retired_request':retired_request if d['state']=='clear' else None}
                        if d['state']!='uncertain':coverage[provider]['unclassified']-=1
                        if d['state']=='waiting':rows[key]=self._row(c,d,checked,first_seen)
                    except Exception:
                        cache[key]={**(cache.get(key,{}) if c.get('workflow') else {}),'revision':c['revision'],'retry_after':self.clock()+300}
                    self._publish(cache,rows,coverage)
                    if time.monotonic()<end:submit()
        finally:
            pool.shutdown(wait=False,cancel_futures=True)
        # Include completed requests so a related chat can explicitly retract a
        # completion even when the original chat itself has not changed.
        unresolved={**retiring,**rows}
        if self.request_reconciler and time.monotonic()<end:
            checked_requests=self.reconciliation_check.get('requests',{})
            checked_revisions={k:v['revision'] for k,v in checked_requests.items()
                if isinstance(v,dict) and (not v.get('retry_after') or v['retry_after']>self.clock())}
            check=build_check(unresolved,conversations,self.resolved_requests,checked_revisions)
            revision=hashlib.sha256(json.dumps(check,sort_keys=True).encode()).hexdigest()
            if check['requests'] and (self.reconciliation_check.get('revision')!=revision or self.reconciliation_check.get('retry_after',0) and self.reconciliation_check['retry_after']<=self.clock()):
                try:
                    resolved=validate_reconciliation(self.request_reconciler(check),check)
                    for r in resolved:
                        if len(self.resolved_requests)>=128 and r['request_id'] not in self.resolved_requests:
                            coverage['cross_chat']={'checked':False,'complete':False,'issues':['resolution_ledger_limit']};break
                        self.resolved_requests[r['request_id']]={**r,'checked_at':self.clock()}
                    unverified=any(self._is_resolved(r) and self._needs_completion_check(r) for r in unresolved.values())
                    checked_ids={r['request_id'] for r in check['requests']}
                    checked_rows={k:r for k,r in unresolved.items() if r['request_id'] in checked_ids}
                    after_check=build_check(checked_rows,conversations,self.resolved_requests)
                    needs_retry={r['request_id'] for r in checked_rows.values() if self._is_resolved(r) and self._needs_completion_check(r)}
                    checked_requests={**checked_requests,**{r['request_id']:{'revision':r['check_revision'],
                        'retry_after':self.clock()+300 if r['request_id'] in needs_retry else 0} for r in after_check['requests']}}
                    self.reconciliation_check={'revision':revision,'checked_at':self.clock(),
                        'requests':dict(list(checked_requests.items())[-384:]),
                        'retry_after':self.clock()+300 if unverified else 0}
                except Exception:self.reconciliation_check={**self.reconciliation_check,'revision':revision,'retry_after':self.clock()+300}
        for r in retiring.values():
            record=self.resolved_requests.get(r['request_id'],{})
            if record.get('fingerprint')==r.get('_request_fingerprint') and record.get('state')=='reopened':
                rows['reopened:'+r['request_id']]=r
        rows={k:r for k,r in rows.items() if not self._is_resolved(r)}
        selected=candidates(rows)
        if selected and self.group_classifier and time.monotonic()<end:
            revision=fingerprint(selected)
            if self.projection.get('revision')!=revision or ('groups' not in self.projection and self.projection.get('retry_after',0)<=self.clock()):
                try:
                    groups=validate_groups(self.group_classifier(selected),selected)
                    self.projection={'revision':revision,'groups':groups}
                except Exception:self.projection={'revision':revision,'retry_after':self.clock()+300}
        self._publish(cache,rows,coverage)

    def run(self, stop, interval=30):
        while not stop.is_set():
            try:self.tick()
            except Exception:pass  # Failed writes age out; never quiets.
            stop.wait(interval)
