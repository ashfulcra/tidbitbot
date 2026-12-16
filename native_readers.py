"""Read local conversations without starting, resuming or modifying agents.

Codex's SQLite schema is private and therefore explicitly experimental.
Claude uses only the SDK's documented file-reading functions.
"""
import hashlib
from contextlib import contextmanager
import json
import re
import sqlite3
import time
from datetime import datetime
from pathlib import Path
from workflows import workflow_hint

MAX_TEXT = 12000
MAX_CONTEXT = 48000


def is_heartbeat(text):
    return text.lstrip().startswith(('<heartbeat>', '<environment_context>', '<app-context>'))


def conversation(source, session_id, title, messages, protected_ids=()):
    messages = [m for m in messages if m['text'].strip() and not (m['role'] == 'user' and is_heartbeat(m['text']))]
    selected = []
    budget = MAX_CONTEXT
    protected={i for i,m in enumerate(messages) if m['id'] in protected_ids}
    truncated = len(protected)>8
    protected=set(sorted(protected)[-8:])
    selected_indices=set(protected)
    for i in range(len(messages)-1,-1,-1):
        if len(selected_indices)>=32:break
        selected_indices.add(i)
    for m in reversed([messages[i] for i in sorted(selected_indices)]):
        if budget <= 0:
            truncated = True
            break
        text = m['text'][:min(MAX_TEXT,budget)]
        truncated |= len(text) < len(m['text'])
        selected.append({**m,'text':text,'text_complete':len(text)==len(m['text'])})
        budget -= len(text)
    selected.reverse()
    identity=[{k:m[k] for k in ('id','role','text')} for m in selected]
    revision = hashlib.sha256(json.dumps(identity,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    return {'source':source,'session_id':session_id,'title':str(title or source)[:100],
            'messages':selected,'revision':revision,'truncated':truncated}


class QueryBudgetConnection(sqlite3.Connection):
    def execute(self,*args,**kwargs):
        # Large discovery batches may take longer than one query's budget.
        # Keep the deadline active through cursor fetching, reset at each SQL.
        end=time.monotonic()+5
        self.set_progress_handler(lambda:int(time.monotonic()>end),10000)
        return super().execute(*args,**kwargs)


@contextmanager
def readonly_db(path):
    path = Path(path).resolve(strict=True)
    with path.open('rb') as f:header=f.read(20)
    if header[18:20]==b'\x02\x02' and not all(Path(str(path)+suffix).is_file() for suffix in ('-wal','-shm')):
        raise ValueError('WAL source sidecars unavailable; refuse to create them')
    db = sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=2,factory=QueryBudgetConnection)
    db.execute('pragma query_only=on')
    try:
        yield db
    finally:
        db.close()


def read_codex(home, limit=256, cache=None, pending_ids=(), protected_messages=None):
    root = Path(home)/'.codex'
    with readonly_db(root/'state_5.sqlite') as db:
        # cwd is absent in some historical schema versions. Without it use a
        # per-chat scope rather than correlating unrelated projects by title.
        cwd='cwd' if 'cwd' in {r[1] for r in db.execute('pragma table_info(threads)')} else 'null'
        fields="id,coalesce(nullif(name,''),title),updated_at,coalesce(thread_source,'user'),"+cwd
        rows = db.execute("select "+fields+" from threads where archived=0 and source='vscode' and coalesce(thread_source,'user') in ('user','agent_created_thread','agent_forked_thread','automation','onboarding_checklist') order by updated_at desc limit ?",(limit+1,)).fetchall()
        discovered=rows[:limit]
        seen={r[0] for r in discovered}
        for sid in list(pending_ids)[:128]:
            if sid not in seen:
                r=db.execute("select "+fields+" from threads where id=? and archived=0 and source='vscode'",(sid,)).fetchone()
                if r:discovered.append(r)
    issues = ['experimental_history_schema','live_approvals_unverified','other_hosts_not_monitored']
    if len(rows)>limit:
        issues.append('session_limit')
    conversations = []
    with readonly_db(root/'thread_history_1.sqlite') as db:
        for session_id,title,_,thread_source,project in discovered[:384]:
            latest=db.execute('select updated_at_ordinal from thread_items where thread_id=? order by updated_at_ordinal desc limit 1',(session_id,)).fetchone()
            protected_ids=(protected_messages or {}).get(session_id,[])
            fingerprint=(title,latest,thread_source,project,tuple(sorted(protected_ids)))
            if cache is not None and session_id in cache and cache[session_id][0]==fingerprint:
                conversations.append(cache[session_id][1])
                continue
            records = db.execute("select created_at_ms,item_type,case when length(item_json)<=256000 then item_json else null end from thread_items where thread_id=? and item_type in ('agentMessage','userMessage') order by rollout_ordinal desc limit 512",(session_id,)).fetchall()
            messages = []
            automation_id=None
            oversized=False
            for created,kind,raw in reversed(records):
                if raw is None:
                    oversized=True
                    issues.append('message_size_limit')
                    continue
                item = json.loads(raw)
                if kind == 'agentMessage':
                    if item.get('phase') not in ('final_answer','commentary',None) or not item.get('text'):
                        continue
                    text = item['text']
                    if re.fullmatch(r'::browser-complete\{[^\n]*\}',text.strip()):continue
                    role = 'assistant'
                else:
                    text = '\n'.join(x.get('text','') for x in item.get('content',[]) if x.get('type')=='text')
                    role = 'user'
                    if thread_source=='automation' and text.lstrip().startswith(('Automation:','<heartbeat>')):
                        match=re.search(r'(?m)^Automation ID: ([A-Za-z0-9_-]{1,200})\s*$',text) or re.search(r'<automation_id>([A-Za-z0-9_-]{1,200})</automation_id>',text)
                        if match:
                            automation_id=match.group(1)
                        continue
                messages.append({'id':item['id'],'role':role,'text':text,'time':created/1000})
            c = conversation('codex',session_id,title,messages,protected_ids)
            if set(protected_ids)-{m['id'] for m in messages}:issues.append('protected_message_outside_history_window')
            if thread_source=='automation':
                c['workflow']={'name':'codex-automation:'+(automation_id or session_id),'project':project or 'codex-chat:'+session_id}
            if oversized:c['truncated']=True
            if c['messages']:
                conversations.append(c)
                if cache is not None:cache[session_id]=(fingerprint,c)
            elif len(records)==512:
                issues.append('history_window_exhausted')
    return {'provider':'codex','conversations':conversations,'complete':False,'issues':sorted(set(issues))}


class CodexReader:
    def __init__(self,home,limit=256):
        self.home,self.limit,self.cache,self.pending_ids=home,limit,{},[]
        self.protected_messages={}
    def set_pending(self,ids):self.pending_ids=ids
    def set_protected(self,mapping):self.protected_messages=mapping
    def __call__(self):
        return read_codex(self.home,self.limit,self.cache,self.pending_ids,self.protected_messages)


def message_times(path, ids):
    """Read only top-level native timestamps for SDK-selected message UUIDs."""
    found={}
    with Path(path).open('rb') as f:
        if Path(path).stat().st_size>64*1024*1024:raise ValueError('Session size limit')
        while True:
            line=f.readline(1048577)
            if not line:break
            if len(line)>1048576:
                while line and not line.endswith(b'\n'):line=f.readline(1048577)
                continue
            try:
                record=json.loads(line);mid=record.get('uuid')
                if mid not in ids:continue
                timestamp=datetime.fromisoformat(record['timestamp'].replace('Z','+00:00'))
                if timestamp.tzinfo is not None:found[mid]=timestamp.timestamp()
            except (ValueError,TypeError,KeyError,AttributeError):continue
    return found


def claude_conversation(info, messages, times=None, protected_ids=()):
    extracted = []
    workflow=None
    questions=set()
    for m in messages:
        if m.type not in ('user','assistant') or getattr(m,'parent_tool_use_id',None):
            continue
        content = m.message.get('content',[])
        if isinstance(content,str):
            text = content
        else:
            parts = []
            for block in content:
                if block.get('type')=='text':
                    parts.append(block.get('text',''))
                elif block.get('type')=='tool_use' and block.get('name') in ('AskUserQuestion','ExitPlanMode'):
                    questions.add(block.get('id'))
                    parts.append(json.dumps({'native_question':block['name'],'input':block.get('input',{})},ensure_ascii=False))
                elif block.get('type')=='tool_result' and block.get('tool_use_id') in questions:
                    answer=block.get('content','')
                    if isinstance(answer,list):answer='\n'.join(b.get('text','') for b in answer if b.get('type')=='text')
                    parts.append('Native question answer: '+str(answer)[:12000])
            text = '\n'.join(parts)
        hint=workflow_hint(text,getattr(info,'cwd',None)) if m.type=='user' else None
        if hint:
            workflow=hint
            continue
        extracted.append({'id':m.uuid,'role':m.type,'text':text,'time':(times or {}).get(m.uuid)})
    c=conversation('claude',info.session_id,info.custom_title or info.summary or 'Claude Code',extracted,protected_ids)
    if workflow:c['workflow']=workflow
    return c


class ClaudeReader:
    def __init__(self, home, limit=256, days=30):
        self.home,self.limit,self.days = Path(home),limit,days
        self.cache = {}
        self.pending_ids=[]
        self.protected_messages={}

    def set_pending(self,ids):self.pending_ids=ids
    def set_protected(self,mapping):self.protected_messages=mapping

    def __call__(self):
        # The SDK follows its native home convention. Do not silently read a
        # different OS account when a custom home was configured.
        if self.home.resolve()!=Path.home().resolve():
            raise ValueError('Claude SDK requires the current user home')
        from claude_agent_sdk import list_sessions,get_session_messages,get_session_info
        infos = list_sessions(limit=self.limit+1)
        issues = ['live_approvals_unverified','other_hosts_not_monitored','ordinary_claude_chats_not_monitored','discovery_window_'+str(self.days)+'_days']
        if len(infos)>self.limit:
            issues.append('session_limit')
        conversations = []
        paths={p.stem:p for p in (self.home/'.claude/projects').glob('*/*.jsonl')}
        selected=infos[:self.limit]
        seen={s.session_id for s in selected}
        for sid in self.pending_ids[:128]:
            if sid not in seen:
                info=get_session_info(sid)
                if info:selected.append(info)
        for info in selected[:384]:
            if info.tag=='__hidden' or (info.session_id not in self.pending_ids and info.last_modified/1000 < time.time()-self.days*86400):
                continue
            if info.file_size>64*1024*1024:
                issues.append('session_size_limit')
                continue
            protected_ids=self.protected_messages.get(info.session_id,[])
            fingerprint = (info.last_modified,info.file_size,info.custom_title,tuple(sorted(protected_ids)))
            old = self.cache.get(info.session_id)
            if old and old[0]==fingerprint:
                c = old[1]
            else:
                messages=get_session_messages(info.session_id)
                path=paths.get(info.session_id)
                times=message_times(path,{m.uuid for m in messages}) if path else {}
                c = claude_conversation(info,messages,times,protected_ids)
                self.cache[info.session_id] = (fingerprint,c)
            if c['messages']:
                conversations.append(c)
        return {'provider':'claude','conversations':conversations,'complete':False,'issues':sorted(set(issues))}


def read_claude(home,limit=256):
    return ClaudeReader(home,limit)()
