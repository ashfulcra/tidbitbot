import json
from contextlib import closing
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import native_readers as native


class NativeReadersTests(unittest.TestCase):
    def test_read_deadline_restarts_for_each_query_but_still_limits_fetching(self):
        clock=[0.0]
        with patch.object(native.time,'monotonic',side_effect=lambda:clock[0]):
            with native.readonly_db(self.root/'state_5.sqlite') as db:
                db.execute('select 1').fetchone()
                clock[0]=6.0
                sql='with recursive n(v) as (values(1) union all select v+1 from n where v<10000) select v from n'
                self.assertEqual(len(db.execute(sql).fetchall()),10000)
                cursor=db.execute(sql)
                clock[0]=12.0
                with self.assertRaises(sqlite3.OperationalError):cursor.fetchall()
    def test_verified_completion_is_kept_when_more_recent_messages_arrive(self):
        messages=[{'id':'proof','role':'assistant','text':'The external review was submitted.','time':1}]
        messages.extend({'id':str(i),'role':'assistant','text':'More progress '+str(i),'time':i+2} for i in range(45))
        c=native.conversation('claude','s','Example App',messages,protected_ids={'proof'})
        self.assertIn('proof',[m['id'] for m in c['messages']])
        self.assertEqual(c['messages'][-1]['id'],'44')
        self.assertLessEqual(len(c['messages']),32)
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.root = self.home / '.codex'
        self.root.mkdir()
        with closing(sqlite3.connect(self.root / 'state_5.sqlite')) as db:
            db.execute('create table threads (id text, name text, title text, source text, thread_source text, archived int, updated_at int)')
            db.executemany('insert into threads values (?,?,?,?,?,?,?)', [
                ('main','Network','Original prompt','vscode','user',0,10),
                ('child','Reviewer','','subagent','subagent',0,11),
                ('old','Archived','','vscode','user',1,12)])
            db.commit()
        with closing(sqlite3.connect(self.root / 'thread_history_1.sqlite')) as db:
            db.execute('create table thread_items (thread_id text, rollout_ordinal int, created_at_ms int, item_type text, item_json text, updated_at_ordinal int)')
            rows = [
                ('userMessage', {'id':'u1','content':[{'type':'text','text':'Map the cable'}]}),
                ('agentMessage', {'id':'c1','text':'Working','phase':'commentary'}),
                ('agentMessage', {'id':'a1','text':'Which jack is empty?','phase':'final_answer','delivery':'async','questions':[{'title':'Which jack?'}]}),
                ('userMessage', {'id':'h1','content':[{'type':'text','text':'<heartbeat>check again</heartbeat>'}]}),
                ('commandExecution', {'id':'tool','aggregatedOutput':'private irrelevant output'})]
            db.executemany('insert into thread_items values (?,?,?,?,?,?)', [('main',i,i*1000,t,json.dumps(v),i) for i,(t,v) in enumerate(rows,1)])

            db.commit()

    def tearDown(self):
        self.tmp.cleanup()

    def test_codex_reads_only_main_conversation_and_keeps_async_question(self):
        result = native.read_codex(self.home)
        self.assertEqual(len(result['conversations']),1)
        c = result['conversations'][0]
        self.assertEqual(c['title'],'Network')
        self.assertEqual([(m['id'],m['role'],m['text']) for m in c['messages']], [('u1','user','Map the cable'),('c1','assistant','Working'),('a1','assistant','Which jack is empty?')])
        self.assertFalse(result['complete'])
        self.assertIn('live_approvals_unverified',result['issues'])
        # The production reader must never create a journal or mutate native data.
        with closing(sqlite3.connect(self.root / 'state_5.sqlite')) as db:
            self.assertEqual(db.execute('select count(*) from threads').fetchone()[0],3)

    def test_progress_completion_changes_revision_without_exporting_reasoning(self):
        before=native.read_codex(self.home)['conversations'][0]
        with closing(sqlite3.connect(self.root/'thread_history_1.sqlite')) as db:
            for n,text,phase in [(10,'The portal sign-in succeeded. The migration is running.','commentary'),(11,'private internal reasoning','reasoning'),(12,'::browser-complete{title="Signed in"}','commentary')]:
                db.execute('insert into thread_items values (?,?,?,?,?,?)',('main',n,n*1000,'agentMessage',json.dumps({'id':str(n),'phase':phase,'text':text}),n))
            db.commit()
        after=native.read_codex(self.home)['conversations'][0]
        self.assertNotEqual(before['revision'],after['revision'])
        self.assertEqual(after['messages'][-1]['text'],'The portal sign-in succeeded. The migration is running.')
        self.assertNotIn('private internal reasoning',json.dumps(after))

    def test_missing_or_changed_native_database_is_failure_not_empty_success(self):
        (self.root / 'thread_history_1.sqlite').unlink()
        with self.assertRaises((OSError,sqlite3.Error,ValueError)):
            native.read_codex(self.home)
        self.assertFalse((self.root / 'thread_history_1.sqlite').exists())

    def test_codex_discovery_limit_is_reported(self):
        with closing(sqlite3.connect(self.root / 'state_5.sqlite')) as db:
            db.execute("insert into threads values ('second','Second','','vscode','user',0,8)")
            db.commit()
        self.assertIn('session_limit',native.read_codex(self.home,limit=1)['issues'])

    def test_claude_extracts_text_and_question_tools_without_running_agent(self):
        info = SimpleNamespace(session_id='session', custom_title='Research',summary='Auto title',cwd='/project',last_modified=10000,tag=None)
        messages = [SimpleNamespace(type='user',uuid='u',message={'content':'Please research'}), SimpleNamespace(type='assistant',uuid='a',message={'content':[{'type':'thinking','thinking':'never export this'}, {'type':'text','text':'Need your choice'}, {'type':'tool_use','name':'AskUserQuestion','id':'q','input':{'questions':[{'question':'Which option?'}]}}]})]
        c = native.claude_conversation(info,messages)
        self.assertEqual(c['title'],'Research')
        self.assertEqual(c['messages'][0]['text'],'Please research')
        self.assertIn('Which option?',c['messages'][1]['text'])
        self.assertNotIn('never export',json.dumps(c))
        self.assertEqual(c['source'],'claude')

    def test_meaningful_revision_ignores_heartbeat_but_changes_on_real_reply(self):
        msgs=[{'id':'a','role':'assistant','text':'Measure the wall','time':1}]
        a=native.conversation('codex','s','Name',msgs)
        b=native.conversation('codex','s','Name',msgs+[{'id':'h','role':'user','text':'<heartbeat>tick</heartbeat>','time':2}])
        c=native.conversation('codex','s','Name',msgs+[{'id':'u','role':'user','text':'Done','time':3}])
        self.assertEqual(a['revision'],b['revision'])
        self.assertNotEqual(a['revision'],c['revision'])

    def test_oversize_evidence_is_explicitly_incomplete(self):
        with closing(sqlite3.connect(self.root / 'thread_history_1.sqlite')) as db:
            db.execute('insert into thread_items values (?,?,?,?,?,?)', ('main',99,99000,'agentMessage',json.dumps({'id':'big','phase':'final_answer','text':'x'*100000}),99))
            db.commit()
        c=native.read_codex(self.home)['conversations'][0]
        self.assertTrue(c['truncated'])

    def test_incremental_reader_rechecks_updates_to_existing_items(self):
        reader=native.CodexReader(self.home)
        a=reader()['conversations'][0]
        with closing(sqlite3.connect(self.root/'thread_history_1.sqlite')) as db:
            db.execute('update thread_items set item_json=?, updated_at_ordinal=99 where rollout_ordinal=3',(json.dumps({'id':'a1','phase':'final_answer','text':'The work is done.'}),))
            db.commit()
        b=reader()['conversations'][0]
        self.assertNotEqual(a['revision'],b['revision'])
        self.assertEqual(b['messages'][-1]['text'],'The work is done.')

    def test_claude_question_answer_is_retained_and_mtime_does_not_change_revision(self):
        info=SimpleNamespace(session_id='s',custom_title='Named',summary='',last_modified=10000)
        msgs=[SimpleNamespace(type='assistant',uuid='a',message={'content':[{'type':'tool_use','name':'AskUserQuestion','id':'q','input':{'questions':[{'question':'Which room?'}]}}]}),SimpleNamespace(type='user',uuid='u',message={'content':[{'type':'tool_result','tool_use_id':'q','content':'The office'},{'type':'tool_result','tool_use_id':'other','content':'secret output'}]})]
        a=native.claude_conversation(info,msgs)
        info.last_modified=20000
        b=native.claude_conversation(info,msgs)
        self.assertIn('The office',json.dumps(a))
        self.assertNotIn('secret output',json.dumps(a))
        self.assertEqual(a['revision'],b['revision'])

    def test_scheduled_prompt_is_metadata_and_not_a_human_answer(self):
        info=SimpleNamespace(session_id='s',custom_title='Check',summary='',cwd='/project',last_modified=10000)
        msgs=[SimpleNamespace(type='user',uuid='auto',message={'content':'<scheduled-task name="check" file="/job">'+'instruction '*2000+'</scheduled-task>'}),SimpleNamespace(type='assistant',uuid='a',message={'content':'Please reconnect the ExamplePortal connector.'})]
        c=native.claude_conversation(info,msgs)
        self.assertTrue(c.get('workflow'))
        self.assertFalse(c['truncated'])
        self.assertEqual([m['id'] for m in c['messages']],['a'])

    def test_native_message_time_does_not_use_file_modification_time(self):
        p=self.home/'history.jsonl';p.write_text(json.dumps({'uuid':'a','timestamp':'2026-11-02T03:02:58.755Z','message':{'content':'data'}})+'\n')
        first=native.message_times(p,{'a'})
        p.touch()
        self.assertEqual(native.message_times(p,{'a'}),first)
        self.assertAlmostEqual(first['a'],1793588578.755)

    def test_closed_wal_database_does_not_create_native_sidecars(self):
        with closing(sqlite3.connect(self.root/'closed.sqlite')) as db:
            db.execute('pragma journal_mode=wal');db.execute('create table x (v int)');db.commit()
        before=set(self.root.iterdir())
        try:
            with native.readonly_db(self.root/'closed.sqlite') as db:db.execute('select * from x').fetchall()
        except ValueError:pass
        self.assertEqual(set(self.root.iterdir()),before)

    def test_oversize_session_does_not_discard_other_threads(self):
        with closing(sqlite3.connect(self.root/'state_5.sqlite')) as db:
            db.execute("insert into threads values ('large','Large','','vscode','user',0,8)");db.commit()
        with closing(sqlite3.connect(self.root/'thread_history_1.sqlite')) as db:
            db.execute('insert into thread_items values (?,?,?,?,?,?)',('large',1,1000,'agentMessage',json.dumps({'id':'huge','phase':'final_answer','text':'x'*300000}),1));db.commit()
        result=native.read_codex(self.home)
        self.assertIn('Network',[c['title'] for c in result['conversations']])
        self.assertIn('message_size_limit',result['issues'])

    def test_prior_pending_codex_is_targeted_beyond_discovery_limit(self):
        with closing(sqlite3.connect(self.root/'state_5.sqlite')) as db:
            db.execute("insert into threads values ('recent','Recent','','vscode','user',0,99)");db.commit()
        reader=native.CodexReader(self.home,limit=1)
        reader.set_pending(['main'])
        self.assertIn('Network',[c['title'] for c in reader()['conversations']])

    def test_codex_automation_uses_scheduled_policy_but_interactive_chat_does_not(self):
        with closing(sqlite3.connect(self.root/'state_5.sqlite')) as db:
            db.execute("insert into threads values ('scheduled','Checks','','vscode','automation',0,99)");db.commit()
        with closing(sqlite3.connect(self.root/'thread_history_1.sqlite')) as db:
            db.execute('insert into thread_items values (?,?,?,?,?,?)',('scheduled',0,500,'userMessage',json.dumps({'id':'auto','content':[{'type':'text','text':'Automation: Check without an ID\nRun unattended.'}]}),0))
            db.execute('insert into thread_items values (?,?,?,?,?,?)',('scheduled',1,1000,'agentMessage',json.dumps({'id':'report','phase':'final_answer','text':'The scheduled check completed.'}),1));db.commit()
        cs={c['session_id']:c for c in native.read_codex(self.home)['conversations']}
        self.assertTrue(cs['scheduled'].get('workflow'))
        self.assertEqual([m['id'] for m in cs['scheduled']['messages']],['report'])
        self.assertNotIn('workflow',cs['main'])

    def test_codex_retries_use_native_automation_id_and_drop_schedule_instructions(self):
        with closing(sqlite3.connect(self.root/'state_5.sqlite')) as db:
            db.execute('alter table threads add column cwd text')
            for sid in ('run1','run2'):db.execute("insert into threads values (?, 'Same title','','vscode','automation',0,99,'/project')",(sid,))
            db.commit()
        with closing(sqlite3.connect(self.root/'thread_history_1.sqlite')) as db:
            for sid in ('run1','run2'):
                prompt='Automation: Weekly check\nAutomation ID: weekly-check\nRun the unattended check.'
                for n,kind,item in [(1,'userMessage',{'id':sid+'-auto','content':[{'type':'text','text':prompt}]}),(2,'agentMessage',{'id':sid+'-report','phase':'final_answer','text':'The scheduled check completed.'})]:
                    db.execute('insert into thread_items values (?,?,?,?,?,?)',(sid,n,n*1000,kind,json.dumps(item),n))
            db.commit()
        cs=[c for c in native.read_codex(self.home)['conversations'] if c.get('workflow')]
        from workflows import merge_workflows
        self.assertEqual(len(merge_workflows(cs)),1)
        self.assertTrue(all(len(c['messages'])==1 for c in cs))

    def test_prior_pending_claude_is_revisited_past_age_window(self):
        import time
        info=SimpleNamespace(session_id='old',custom_title='Old pending',summary='',last_modified=(time.time()-40*86400)*1000,tag=None,file_size=100)
        msgs=[SimpleNamespace(type='assistant',uuid='a',message={'content':'Please press the button.'})]
        api=SimpleNamespace(list_sessions=lambda **k:[],get_session_info=lambda *a,**k:info,get_session_messages=lambda *a,**k:msgs)
        reader=native.ClaudeReader(Path.home());reader.set_pending(['old'])
        with patch.dict('sys.modules',{'claude_agent_sdk':api}):
            self.assertEqual([c['title'] for c in reader()['conversations']],['Old pending'])


if __name__ == '__main__':
    unittest.main()
