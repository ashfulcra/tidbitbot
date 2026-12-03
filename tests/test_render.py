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
