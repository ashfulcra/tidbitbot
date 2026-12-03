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
    def test_configured_palette_changes_actual_pixels_and_keeps_other_renders_independent(self):
        state={'mode':'attention','count':2,'project':'ALPHA'}
        custom=Image.open(io.BytesIO(render_animation(state,colors={'attention':'#c4a7ff'}))).convert('RGB')
        self.assertIn((196,167,255),custom.getdata())
        default=Image.open(io.BytesIO(render_animation(state))).convert('RGB')
        self.assertIn((0,240,255),default.getdata())
        self.assertNotIn((196,167,255),default.getdata())

    def test_agents_with_the_same_short_label_still_produce_distinct_turns(self):
        base={'mode':'attention','count':2,'project':'WORKER','agent_count':2}
        first=render_animation({**base,'agent_index':1})
        second=render_animation({**base,'agent_index':2})
        self.assertNotEqual(first,second)

    def test_electric_robot_palette_has_cyan_eyes_magenta_accents_and_violet_labels(self):
        pixels=Image.open(io.BytesIO(render_animation({'mode':'attention','count':4,'project':'ALPHA','agent_index':1,'agent_count':4}))).convert('RGB')
        for color in [(0,240,255),(255,43,214),(170,124,255),(221,251,255)]:
            self.assertIn(color,pixels.getdata())
