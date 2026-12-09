import unittest
from PIL import ImageChops
from render import frame,animation_seconds,reading_seconds
from takeovers import schedule,timeline


class TakeoverTests(unittest.TestCase):
    def state(self,**kw):
        return {'mode':'attention','count':4,'agent_label':'SS NETWORK','request_text':'PLEASE REVIEW THE PATCH PANEL CHANGES BEFORE WE MOVE THE CABLES','visual_round':0,'reminder_level':2,**kw}

    def test_extra_screens_require_more_than_an_hour_for_every_severity(self):
        from attention import select_state
        for extra in ({},{'state':'conflict'},{'urgency':'urgent'}):
            row={'request_id':'a','state':'needs_you','created_at':100,**extra}
            for age in (3599,3600,3601):
                with self.subTest(extra=extra,age=age):
                    state=select_state({'source':'checked','checked_at':100+age,'items':[row]},100+age)
                    events=schedule(state,48)
                    self.assertEqual(bool(events),age>3600)
                    if age<=3600:
                        self.assertEqual(timeline(state,0,48)['kind'],'reading')
                        self.assertEqual(animation_seconds(state),reading_seconds(state))

    def test_missing_or_invalid_waiting_age_never_enables_extra_screens(self):
        for level in (None,0,1,True,'2',99):
            self.assertEqual(schedule(self.state(reminder_level=level),48),[])

    def test_post_scroll_card_uses_entire_screen_and_changes_color(self):
        s=self.state();finished=reading_seconds(s)
        a=frame(s,finished)
        b=frame(s,finished+.9)
        self.assertGreater(sum(p!=(0,0,0) for p in a.getdata()),1400)
        self.assertGreater(sum(x!=y for x,y in zip(a.getdata(),b.getdata())),900)
        self.assertIsNotNone(ImageChops.difference(a,b).crop((0,0,64,8)).getbbox())
        self.assertIsNotNone(ImageChops.difference(a,b).crop((0,25,64,32)).getbbox())

    def test_no_extra_screen_interrupts_reading_and_one_card_follows_the_scroll(self):
        for s in [self.state(),self.state(alert_severity='warning'),self.state(mode='urgent')]:
            duration=reading_seconds(s);events=schedule(s,duration)
            self.assertEqual(len(events),1)
            start,end,at=events[0]
            self.assertEqual((start,at),(duration,duration))
            for t in (0,duration/2,duration-.01):
                self.assertEqual(timeline(s,t,duration)['kind'],'reading')
                self.assertAlmostEqual(timeline(s,t,duration)['reading_time'],t)
            self.assertEqual(timeline(s,duration,duration)['kind'],'takeover')
            self.assertEqual(timeline(s,end,duration)['kind'],'reading')
            self.assertEqual(timeline(s,end,duration)['reading_time'],0)
            self.assertAlmostEqual(animation_seconds(s),end)

    def test_scroll_has_cleared_the_last_character_before_flash(self):
        from render import footer_text,text_width
        s=self.state();start=schedule(s,reading_seconds(s))[0][0]
        last_pixel=text_width(footer_text(s))-int((start-.8)*24)
        self.assertLess(last_pixel,0)

    def test_severity_changes_palette_and_post_scroll_card_duration(self):
        cases=[self.state(),self.state(alert_severity='warning'),self.state(mode='urgent',alert_severity='urgent')]
        self.assertEqual(len({frame(s,reading_seconds(s)).tobytes() for s in cases}),3)
        durations=[schedule(s,48)[0][1]-48 for s in cases]
        self.assertGreater(durations[1],durations[0])
        self.assertGreater(durations[2],durations[1])

    def test_layout_and_color_change_on_next_takeover(self):
        s=self.state();finished=reading_seconds(s);a=frame(s,finished);b=frame({**s,'visual_round':1},finished)
        self.assertGreater(sum(x!=y for x,y in zip(a.getdata(),b.getdata())),400)

    def test_unknown_idle_and_paused_never_get_takeovers(self):
        for mode in ['unknown','idle','snoozed']:
            self.assertEqual(schedule(self.state(mode=mode),30),[])

    def test_old_waits_get_more_reminders_without_becoming_urgent(self):
        normal=self.state(reminder_level=0);older=self.state(reminder_level=2)
        self.assertGreater(len(schedule(older,48)),len(schedule(normal,48)))
        self.assertEqual(older['mode'],'attention')
