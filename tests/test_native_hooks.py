import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from native_hooks import record_event, read_events, merge_hooks


class NativeHooksTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)/'events.db'
    def tearDown(self):self.tmp.cleanup()
    def event(self,name,**kw):
        return {'session_id':'abc','hook_event_name':name,**kw}

    def test_permission_stays_pending_until_progress_or_human_reply(self):
        record_event(self.path,'codex',self.event('PermissionRequest',tool_name='Bash',tool_input={'command':'secret must never be stored'}),100)
        rows=read_events(self.path)
        self.assertEqual(rows[0]['pending']['kind'],'approval')
        self.assertNotIn('secret',json.dumps(rows))
        record_event(self.path,'codex',self.event('PostToolUse',tool_name='Bash'),101)
        self.assertIsNone(read_events(self.path)[0]['pending'])

    def test_idle_notification_is_not_attention_and_heartbeat_is_not_answer(self):
        record_event(self.path,'claude',self.event('Notification',notification_type='idle_prompt'),100)
        self.assertIsNone(read_events(self.path)[0]['pending'])
        record_event(self.path,'claude',self.event('PreToolUse',tool_name='AskUserQuestion',tool_use_id='q',tool_input={'questions':[{'question':'Which option?'}]}),101)
        record_event(self.path,'claude',self.event('UserPromptSubmit',prompt='<heartbeat>tick</heartbeat>'),102)
        self.assertEqual(read_events(self.path)[0]['pending']['kind'],'question')
        record_event(self.path,'claude',self.event('UserPromptSubmit',prompt='Option A'),103)
        self.assertIsNone(read_events(self.path)[0]['pending'])

    def test_cli_is_neutral_and_preserves_existing_hook_definitions(self):
        p=subprocess.run([sys.executable,'native_hooks.py','capture','--provider','claude','--db',str(self.path)],input=json.dumps(self.event('Stop',last_assistant_message='Done')),text=True,capture_output=True)
        self.assertEqual((p.returncode,p.stdout,p.stderr),(0,'',''))
        before={'permissions':{'deny':['Example']},'hooks':{'SessionStart':[{'hooks':[{'type':'command','command':'existing'}]}]}}
        merged=merge_hooks(before,'claude',['/python','/helper','capture','--db','/private/events.db'])
        self.assertEqual(merged['permissions'],before['permissions'])
        self.assertEqual(merged['hooks']['SessionStart'][0],before['hooks']['SessionStart'][0])
        self.assertEqual(merge_hooks(merged,'claude',['/python','/helper','capture','--db','/private/events.db']),merged)

    def test_subagent_events_do_not_create_extra_agents(self):
        record_event(self.path,'claude',self.event('PermissionRequest',agent_id='child',tool_name='Bash'),100)
        self.assertEqual(read_events(self.path),[])


if __name__=='__main__':unittest.main()
