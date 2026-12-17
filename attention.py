"""Choose display state from a verified, read-only human-needed snapshot."""
import math
import re
from datetime import datetime
from display_text import display_text


def unknown():
    return {'mode': 'unknown', 'count': 0, 'project': ''}


def timestamp(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp()
    if isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value):
        raise ValueError('Invalid source time')
    return value


def select_state(snapshot, now, max_age=180, rotation_slot=0, minimum_wait_seconds=0):
    try:
        if type(minimum_wait_seconds) is not int or minimum_wait_seconds<0:return unknown()
        if not isinstance(snapshot, dict) or snapshot.get('source') != 'checked' or snapshot.get('last_known'):
            return unknown()
        checked = timestamp(snapshot.get('checked_at'))
        if now - checked > max_age or checked - now > 10:
            return unknown()
        partial = snapshot.get('partial') is True
        coverage = snapshot.get('coverage')
        metadata = {'partial':partial,'coverage':coverage} if isinstance(coverage,dict) else ({'partial':True} if partial else {})
        rows = snapshot.get('items')
        if not isinstance(rows, list):
            return unknown()
        requests = {}
        seen = {}
        for row in rows:
            if not isinstance(row, dict):
                return unknown()
            identity = row.get('request_id')
            state = row.get('state')
            if not isinstance(identity, str) or not identity or not isinstance(state, str) or state not in {'needs_you','conflict','answer_conflict','uncertain_action','awaiting_pickup','answered','acknowledged','resumed','completed','withdrawn','cancelled','snoozed'}:
                return unknown()
            if identity in seen and seen[identity] != row:
                return unknown()
            seen[identity] = row
            if 'source_checked_at' in row and not -10<=now-timestamp(row['source_checked_at'])<=max_age:
                partial=True
                metadata['partial']=True
                continue
            if row.get('demo') or str(row.get('agent_name', '')).upper().startswith('DEMO') or str(row.get('decision', '')).startswith('[LIVE DEMO'):
                continue
            if state not in {'needs_you','conflict','answer_conflict','uncertain_action'}:
                continue
            if minimum_wait_seconds:
                if row.get('created_at') is None:
                    partial=True;metadata['partial']=True
                    continue
                if now-timestamp(row['created_at'])<=minimum_wait_seconds:continue
            requests[identity] = row
        all_pending = list(requests.values())
        pending = [r for r in all_pending if timestamp(r.get('snoozed_until', 0)) <= now]
        if not pending:
            return {**(unknown() if partial else {'mode': 'snoozed' if all_pending else 'idle', 'count': len(all_pending), 'project': ''}),**metadata}
        pending.sort(key=lambda r: (r.get('urgency') != 'urgent', timestamp(r.get('created_at') or 0), r['request_id']))
        if type(rotation_slot) is not int or rotation_slot<0:raise ValueError('Invalid rotation slot')
        agents={}
        for row in pending:
            key=row.get('issue_id') or row.get('agent_id') or row.get('agent_name') or row['request_id']
            if not isinstance(key,str):key=row['request_id']
            agents.setdefault(key,row)
        index=rotation_slot % len(agents)
        first=list(agents.values())[index]
        source_label={'codex':'CODEX','codex_hook':'CODEX','claude':'CLAUDE','claude_hook':'CLAUDE'}.get(first.get('source_kind'),'SOURCE ?')
        agent_label=display_text(first.get('agent_name') or first.get('project') or 'AGENT',72) or 'AGENT'
        request_text=next((display_text(first.get(k)) for k in ('decision','question','summary') if isinstance(first.get(k),str) and first[k].strip()),'')
        project = re.sub('[^A-Z0-9 ]', '', agent_label)
        project = ' '.join(project.split())[:7] or 'AGENT'
        age=max(0,now-timestamp(first.get('created_at') or now))
        reminder_level=2 if age>3600 else 1 if age>=600 else 0
        severity='urgent' if first.get('urgency')=='urgent' else 'warning' if first['state'] in ('conflict','answer_conflict','uncertain_action') else 'normal'
        return {'mode': 'urgent' if first.get('urgency') == 'urgent' else 'attention', 'count': len(pending), 'project': project, 'agent_label':agent_label,'source_label':source_label,'request_text':request_text, 'reminder_level':reminder_level, 'alert_severity':severity, 'agent_index':index+1, 'agent_count':len(agents),**metadata}
    except (ValueError, TypeError, OverflowError):
        return unknown()
