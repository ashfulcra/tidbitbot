"""Passive, bounded local hook observer. Never returns an approval decision."""
import argparse
import copy
import json
import os
import shlex
import sqlite3
import stat
import sys
import time
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def event_db(path, write=False):
    path=Path(path)
    if write:
        fd=os.open(path,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW|os.O_NONBLOCK,0o600)
        with os.fdopen(fd,'rb') as f:
            info=os.fstat(f.fileno())
            if info.st_uid!=os.getuid() or info.st_mode&0o077 or not stat.S_ISREG(info.st_mode) or info.st_size>16*1024*1024:
                raise ValueError('Unsafe native event file')
        db=sqlite3.connect(str(path),timeout=.3)
        db.execute('create table if not exists sessions (provider text, session_id text, observed real, data text, primary key(provider,session_id))')
    else:
        db=sqlite3.connect(path.resolve(strict=True).as_uri()+'?mode=ro',uri=True,timeout=.3)
        db.execute('pragma query_only=on')
    try:
        yield db
        if write:db.commit()
    finally:db.close()


def record_event(path, provider, value, now=None):
    if provider not in ('codex','claude') or value.get('agent_id'):
        return
    sid=value.get('session_id');event=value.get('hook_event_name');now=time.time() if now is None else now
    if not isinstance(sid,str) or not 1<=len(sid)<=200 or not isinstance(event,str):
        return
    with event_db(path,True) as db:
        db.execute('begin immediate')
        old=db.execute('select data from sessions where provider=? and session_id=?',(provider,sid)).fetchone()
        data=json.loads(old[0]) if old else {'provider':provider,'session_id':sid,'pending':None}
        pending=data['pending'];tool=value.get('tool_name','')
        if event=='PermissionRequest' or (event=='Notification' and value.get('notification_type') in ('permission_prompt','elicitation_dialog','elicitation_url','agent_needs_input')):
            pending={'kind':'approval','tool':str(tool)[:100],'id':value.get('tool_use_id'),
                     'text':'Native '+str(value.get('notification_type') or 'permission request')[:100]+(' for '+str(tool)[:100] if tool else ''),'created_at':now}
        elif event=='PreToolUse' and (tool in ('AskUserQuestion','ExitPlanMode') or 'request_user_input' in tool):
            text=json.dumps(value.get('tool_input',{}),ensure_ascii=False)
            pending={'kind':'question','tool':tool,'id':value.get('tool_use_id'),'text':text[:2000],'created_at':now}
        elif event=='UserPromptSubmit':
            if not str(value.get('prompt','')).lstrip().startswith('<heartbeat>'):
                pending=None
        elif event in ('Stop','SessionEnd','Interrupt'):
            pending=None
        elif event in ('PostToolUse','PostToolUseFailure') and pending:
            if (pending.get('id') and pending['id']==value.get('tool_use_id')) or (not pending.get('id') and pending.get('tool')==tool):
                pending=None
        data.update(pending=pending,observed=now,last_event=event)
        db.execute('insert or replace into sessions values (?,?,?,?)',(provider,sid,now,json.dumps(data)))
        db.execute('delete from sessions where rowid in (select rowid from sessions order by observed desc limit -1 offset 1000)')


def read_events(path):
    if not Path(path).exists():return []
    with event_db(path) as db:
        return [json.loads(row[0]) for row in db.execute('select data from sessions order by observed desc limit 1000')]


def merge_hooks(config, provider, argv):
    merged=copy.deepcopy(config)
    hooks=merged.setdefault('hooks',{})
    command=shlex.join(argv+['--provider',provider])
    events=['SessionStart','PermissionRequest','PreToolUse','PostToolUse','UserPromptSubmit','Stop','SessionEnd']
    if provider=='claude':events+=['Notification','PostToolUseFailure']
    else:events+=['Interrupt']
    for event in events:
        entry={'hooks':[{'type':'command','command':command,'timeout':2}]}
        if event=='PreToolUse':entry['matcher']='AskUserQuestion|ExitPlanMode|.*request_user_input.*'
        if entry not in hooks.setdefault(event,[]):hooks[event].append(entry)
    return merged


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['capture'])
    parser.add_argument('--provider',choices=['codex','claude'],required=True)
    parser.add_argument('--db',required=True)
    args=parser.parse_args()
    value={}
    try:
        raw=sys.stdin.buffer.read(262145)
        if len(raw)<=262144:
            value=json.loads(raw)
            record_event(args.db,args.provider,value)
    except Exception:pass  # Monitoring must not block native work or leak text.
    if args.provider=='codex' and isinstance(value,dict) and value.get('hook_event_name')=='Stop':
        # Codex requires JSON for Stop; empty object expresses no decision.
        sys.stdout.write('{}')


if __name__=='__main__':main()
