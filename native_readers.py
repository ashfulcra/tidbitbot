"""Read local conversations without starting, resuming or modifying agents.

Codex's SQLite schema is private and therefore explicitly experimental.
Claude uses only the SDK's documented file-reading functions.
"""
import hashlib
from contextlib import contextmanager
import json
import sqlite3
import time
from pathlib import Path

MAX_TEXT = 12000
MAX_CONTEXT = 48000


def is_heartbeat(text):
    return text.lstrip().startswith(('<heartbeat>', '<environment_context>', '<app-context>'))


def conversation(source, session_id, title, messages):
    messages = [m for m in messages if m['text'].strip() and not (m['role'] == 'user' and is_heartbeat(m['text']))]
    selected = []
    budget = MAX_CONTEXT
    truncated = False
    for m in reversed(messages[-32:]):
        if budget <= 0:
            truncated = True
            break
        text = m['text'][:min(MAX_TEXT,budget)]
        truncated |= len(text) < len(m['text'])
        selected.append({**m,'text':text})
        budget -= len(text)
    selected.reverse()
    revision = hashlib.sha256(json.dumps(selected,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    return {'source':source,'session_id':session_id,'title':str(title or source)[:100],
            'messages':selected,'revision':revision,'truncated':truncated}


@contextmanager
def readonly_db(path):
    path = Path(path).resolve(strict=True)
    db = sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=2)
    db.execute('pragma query_only=on')
    end = time.monotonic()+5
    db.set_progress_handler(lambda: int(time.monotonic()>end),10000)
    try:
        yield db
    finally:
        db.close()


def read_codex(home, limit=256, cache=None):
    root = Path(home)/'.codex'
    with readonly_db(root/'state_5.sqlite') as db:
        rows = db.execute("select id,coalesce(nullif(name,''),title),updated_at from threads where archived=0 and source='vscode' and coalesce(thread_source,'user') in ('user','agent_created_thread','agent_forked_thread','automation','onboarding_checklist') order by updated_at desc limit ?",(limit+1,)).fetchall()
    issues = ['experimental_history_schema','live_approvals_unverified','other_hosts_not_monitored']
    if len(rows)>limit:
        issues.append('session_limit')
    conversations = []
    with readonly_db(root/'thread_history_1.sqlite') as db:
        for session_id,title,_ in rows[:limit]:
            latest=db.execute('select updated_at_ordinal from thread_items where thread_id=? order by updated_at_ordinal desc limit 1',(session_id,)).fetchone()
            fingerprint=(title,latest)
            if cache is not None and session_id in cache and cache[session_id][0]==fingerprint:
                conversations.append(cache[session_id][1])
                continue
            records = db.execute("select created_at_ms,item_type,item_json from thread_items where thread_id=? and item_type in ('agentMessage','userMessage') order by rollout_ordinal desc limit 512",(session_id,)).fetchall()
            messages = []
            for created,kind,raw in reversed(records):
                if len(raw)>256000:
                    raise ValueError('Native message exceeds limit')
                item = json.loads(raw)
                if kind == 'agentMessage':
                    if item.get('phase') not in ('final_answer',None) or not item.get('text'):
                        continue
                    text = item['text']
                    role = 'assistant'
                else:
                    text = '\n'.join(x.get('text','') for x in item.get('content',[]) if x.get('type')=='text')
                    role = 'user'
                messages.append({'id':item['id'],'role':role,'text':text,'time':created/1000})
            c = conversation('codex',session_id,title,messages)
            if c['messages']:
                conversations.append(c)
                if cache is not None:cache[session_id]=(fingerprint,c)
            elif len(records)==512:
                issues.append('history_window_exhausted')
    return {'provider':'codex','conversations':conversations,'complete':False,'issues':sorted(set(issues))}


class CodexReader:
    def __init__(self,home,limit=256):
        self.home,self.limit,self.cache=home,limit,{}
    def __call__(self):
        return read_codex(self.home,self.limit,self.cache)


def claude_conversation(info, messages):
    extracted = []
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
                    parts.append(json.dumps({'native_question':block['name'],'input':block.get('input',{})},ensure_ascii=False))
            text = '\n'.join(parts)
        extracted.append({'id':m.uuid,'role':m.type,'text':text,'time':info.last_modified/1000})
    return conversation('claude',info.session_id,info.custom_title or info.summary or 'Claude Code',extracted)


class ClaudeReader:
    def __init__(self, home, limit=256, days=30):
        self.home,self.limit,self.days = Path(home),limit,days
        self.cache = {}

    def __call__(self):
        # The SDK follows its native home convention. Do not silently read a
        # different OS account when a custom home was configured.
        if self.home.resolve()!=Path.home().resolve():
            raise ValueError('Claude SDK requires the current user home')
        from claude_agent_sdk import list_sessions,get_session_messages
        infos = list_sessions(limit=self.limit+1)
        issues = ['live_approvals_unverified','other_hosts_not_monitored','ordinary_claude_chats_not_monitored','discovery_window_'+str(self.days)+'_days']
        if len(infos)>self.limit:
            issues.append('session_limit')
        conversations = []
        for info in infos[:self.limit]:
            if info.tag=='__hidden' or info.last_modified/1000 < time.time()-self.days*86400:
                continue
            if info.file_size>64*1024*1024:
                issues.append('session_size_limit')
                continue
            fingerprint = (info.last_modified,info.file_size,info.custom_title)
            old = self.cache.get(info.session_id)
            if old and old[0]==fingerprint:
                c = old[1]
            else:
                c = claude_conversation(info,get_session_messages(info.session_id))
                self.cache[info.session_id] = (fingerprint,c)
            if c['messages']:
                conversations.append(c)
        return {'provider':'claude','conversations':conversations,'complete':False,'issues':sorted(set(issues))}


def read_claude(home,limit=256):
    return ClaudeReader(home,limit)()
