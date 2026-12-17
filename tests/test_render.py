import io,unittest
from PIL import Image,ImageChops
from render import render_animation

class RenderTests(unittest.TestCase):
    def test_every_mode_is_decodable_64_by_32_webp(self):
        for mode in ['idle','attention','urgent','snoozed','unknown']:
            blob=render_animation({'mode':mode,'count':2,'project':'HOME'})
            self.assertLess(len(blob),450000)
            image=Image.open(io.BytesIO(blob));self.assertEqual((image.format,image.size),('WEBP',(64,32)))
            for i in range(image.n_frames):
                image.seek(i);image.load();self.assertEqual(image.size,(64,32))
    def test_idle_blinks_and_looks_around(self):
        im=Image.open(io.BytesIO(render_animation({'mode':'idle','count':0,'project':''})))
        self.assertGreater(im.n_frames,20)
        frames=[]
        for i in range(im.n_frames):
            im.seek(i);frames.append(im.convert('RGB'))
        boxes=[f.getbbox() for f in frames]
        self.assertGreater(len(set(f.tobytes() for f in frames)),3)
        self.assertLess(min(b[3]-b[1] for b in boxes),4)
        self.assertGreater(len(set((b[0],b[1]) for b in boxes)),3)
    def test_unknown_is_visually_distinct_from_idle(self):
        a=render_animation({'mode':'idle','count':0,'project':''})
        b=render_animation({'mode':'unknown','count':0,'project':''})
        self.assertNotEqual(a,b)

if __name__=='__main__':unittest.main()

class PreviewTests(unittest.TestCase):
    def test_every_preview_is_visibly_distinct_from_real_state(self):
        for mode in ['idle','attention','urgent','snoozed','unknown']:
            state={'mode':mode,'count':1,'project':'HOME'}
            normal=Image.open(io.BytesIO(render_animation(state))).convert('RGB')
            preview=Image.open(io.BytesIO(render_animation({**state,'preview':True}))).convert('RGB')
            self.assertIsNotNone(ImageChops.difference(normal,preview).getbbox())

class PaletteTests(unittest.TestCase):
    def test_checked_partial_with_no_verified_blocker_is_not_called_offline(self):
        from render import frame,label
        from PIL import Image
        state={'mode':'unknown','partial':True,'coverage':{'codex':{'checked':True}}}
        expected=Image.new('RGB',(64,32),'black')
        label(expected,'PARTIAL',1,(105,126,149));label(expected,'NO ALERT',25,(105,126,149))
        actual=frame(state,0)
        for box in ((0,0,64,8),(0,25,64,32)):
            self.assertEqual(actual.crop(box).tobytes(),expected.crop(box).tobytes())
        # Freshness metadata without an actual native source read is still offline.
        other=frame({**state,'coverage':{'scheduled_freshness':{'checked':True}}},0)
        self.assertNotEqual(actual.crop((0,0,64,8)).tobytes(),other.crop((0,0,64,8)).tobytes())
    def test_source_is_visible_in_header_and_scroll_without_hiding_count_or_partial(self):
        from render import frame,label,footer_text
        from PIL import Image
        for source in ('CODEX','CLAUDE'):
            state={'mode':'attention','count':2,'source_label':source,'agent_label':'SS NETWORK','request_text':'APPROVE THE CHANGE','partial':True}
            self.assertIn(source+' SS NETWORK',footer_text(state))
            for seconds,expected in ((0,source),(4,'2 WAITING'),(7,'PARTIAL')):
                canvas=Image.new('RGB',(64,32),'black');label(canvas,expected,1,(221,251,255))
                self.assertEqual(frame(state,seconds).crop((0,0,64,8)).tobytes(),canvas.crop((0,0,64,8)).tobytes())
    def test_request_footer_moves_but_stays_in_bottom_row(self):
        from render import frame
        state={'mode':'attention','count':1,'project':'SS','agent_label':'SS NETWORK','request_text':'CHECK PATCH PANEL JACKS 16 TO 23'}
        a=frame(state,2);b=frame(state,3)
        self.assertNotEqual(a.crop((0,25,64,32)).tobytes(),b.crop((0,25,64,32)).tobytes())
        changed=frame({**state,'request_text':'CHECK THE NEW OFFICE SWITCH'},2)
        self.assertEqual(a.crop((0,0,64,25)).tobytes(),changed.crop((0,0,64,25)).tobytes())

    def test_long_footer_has_enough_animation_time_to_read_entire_request(self):
        from render import footer_text,text_width
        state={'mode':'attention','count':1,'source_label':'CODEX','agent_label':'SS NETWORK','request_text':'PLEASE CHECK WHICH PATCH PANEL JACKS ARE OCCUPIED BEFORE WE MOVE THE CABLES'}
        image=Image.open(io.BytesIO(render_animation(state)))
        duration=0
        for i in range(image.n_frames):image.seek(i);image.load();duration+=image.info.get('duration',100)
        self.assertGreaterEqual(duration/1000,1.6+(text_width(footer_text(state))+16)/24)
        self.assertLess(len(render_animation(state)),450000)

    def test_configured_palette_changes_actual_pixels_and_keeps_other_renders_independent(self):
        from render import frame
        state={'mode':'attention','count':2,'project':'ALPHA'}
        custom=frame(state,6,colors={'attention':'#c4a7ff'})
        self.assertIn((196,167,255),custom.getdata())
        default=frame(state,6)
        self.assertIn((0,240,255),default.getdata())
        self.assertNotIn((196,167,255),default.getdata())

    def test_agents_with_the_same_short_label_still_produce_distinct_turns(self):
        base={'mode':'attention','count':2,'project':'WORKER','agent_count':2}
        first=render_animation({**base,'agent_index':1})
        second=render_animation({**base,'agent_index':2})
        self.assertNotEqual(first,second)

    def test_electric_robot_palette_has_cyan_eyes_magenta_accents_and_violet_labels(self):
        from render import frame
        pixels=frame({'mode':'attention','count':4,'project':'ALPHA','agent_index':1,'agent_count':4},6)
        for color in [(0,240,255),(255,43,214),(170,124,255),(221,251,255)]:
            self.assertIn(color,pixels.getdata())


class AttentionVarietyTests(unittest.TestCase):
    def test_six_distinct_alert_scenes_keep_request_strip_intact(self):
        from render import frame
        base={'mode':'attention','count':2,'project':'SS','agent_label':'SS NETWORK','request_text':'CHECK THE CABLE'}
        images=[frame({**base,'visual_variant':i},3) for i in range(6)]
        self.assertEqual(len({im.crop((0,8,64,24)).tobytes() for im in images}),6)
        self.assertEqual(len({im.crop((0,25,64,32)).tobytes() for im in images}),1)
        self.assertEqual(len({im.crop((0,0,64,8)).tobytes() for im in images}),1)

    def test_scene_changes_during_one_long_request(self):
        from effects import scene_index
        s={'agent_label':'SS NETWORK','visual_round':0}
        self.assertEqual(len({scene_index(s,t) for t in [0,8,16,24,32,40]}),6)
        self.assertNotEqual(scene_index(s,0),scene_index({**s,'visual_round':1},0))

    def test_reminder_emphasis_changes_face_without_relabeling_urgency(self):
        from render import frame
        s={'mode':'attention','count':1,'project':'SS','visual_variant':2}
        a=frame({**s,'reminder_level':0},6)
        b=frame({**s,'reminder_level':2},6)
        self.assertNotEqual(a.crop((0,8,64,24)).tobytes(),b.crop((0,8,64,24)).tobytes())
        self.assertEqual(a.crop((0,25,64,32)).tobytes(),b.crop((0,25,64,32)).tobytes())

    def test_visual_variety_is_not_applied_to_unknown_or_paused_states(self):
        for mode in ['unknown','snoozed']:
            self.assertEqual(render_animation({'mode':mode,'visual_round':0}),render_animation({'mode':mode,'visual_round':5,'reminder_level':2}))
