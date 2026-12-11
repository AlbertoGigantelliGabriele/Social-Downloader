"""Regression checks for the animated preset, including the local profile variant."""
import subprocess
import tempfile
import unittest
from pathlib import Path
from PIL import Image

from engine import binary
from overlay import Overlay, creator_sequence
from video_edit import Framing, export_args, preview_args, probe, verify_export


class FollowTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        photo = self.root/'avatar.png'
        Image.new('RGB',(90,90),'navy').save(photo)
        self.path = creator_sequence(self.root,photo=photo)

    def frame(self, i, path=None):
        with Image.open(Path(path or self.path).with_name(f'{i:03}.png')) as frame:
            return frame.copy()

    def test_motion_and_opacity(self):
        self.assertEqual(len(list(Path(self.path).parent.glob('*.png'))),120)
        self.assertIsNone(self.frame(0).getbbox())
        self.assertGreater(self.frame(5).getbbox()[1],self.frame(20).getbbox()[1]+100)
        self.assertLess(self.frame(47).getbbox()[3],self.frame(30).getbbox()[3])
        self.assertGreater(self.frame(55).getbbox()[3],self.frame(30).getbbox()[3])
        self.assertLess(self.frame(108).getchannel('A').getextrema()[1],100)
        self.assertIsNone(self.frame(112).getbbox())
        self.assertIsNone(self.frame(119).getbbox())

    def test_new_photo_keeps_button(self):
        photo = self.root/'photo.png'
        Image.new('RGB',(90,180),'lime').save(photo)
        custom = creator_sequence(self.root,photo=photo)
        self.assertEqual(self.frame(30,custom).getpixel((220,180)),(0,255,0,255))
        for n in (30,47,52,55,61):
            box = (172,305,268,373)
            self.assertEqual(self.frame(n).crop(box).tobytes(),self.frame(n,custom).crop(box).tobytes())
        # White plus on red, then a red stroke drawn across the pale disc.
        self.assertLess(self.frame(30,custom).getpixel((250,315))[1],90)
        self.assertGreater(self.frame(30,custom).getpixel((220,340))[1],220)
        self.assertGreater(self.frame(55,custom).getpixel((255,316))[1],210)
        self.assertLess(self.frame(61,custom).getpixel((255,316))[1],100)

    @unittest.skipUnless(binary('ffmpeg') and binary('ffprobe'),'FFmpeg assente')
    def test_timing_after_trim_and_retime(self):
        src = self.root/'source.mp4'
        def run(args):
            return subprocess.check_output([binary('ffmpeg'),*args],timeout=60)
        run(['-loglevel','error','-f','lavfi','-i','color=blue:s=180x320:r=30:d=3',
             '-c:v','libx264','-threads','2',str(src)])
        meta = probe(src)
        short = Overlay(self.path,start=.25,duration=1,sequence=True)
        reference = Overlay(self.path,sequence=True)
        def preview(ov,t,trim=0):
            return run(preview_args(src,meta,Framing(),t,overlay=ov,trim_start=trim))
        self.assertEqual(preview(short,.6,.5),preview(None,.6))
        self.assertEqual(preview(short,1.8,.5),preview(None,1.8))
        for i in (30,52,61):
            self.assertEqual(preview(short,.75+i/120,.5),preview(reference,i/30))
        self.assertNotEqual(preview(short,1,.5),preview(short,1.3,.5))
        out = self.root/'result.mp4'
        run(export_args(src,meta,Framing(),.5,2,out,60,False,short))
        verify_export(out,duration=1.5,fps=60,audio=False)
        # Compare the button area to the source before, during and after the animation.
        pixels = run(['-loglevel','error','-i',str(out),'-vf','crop=20:20:500:940,scale=1:1',
                      '-pix_fmt','rgb24','-f','rawvideo','-'])
        self.assertEqual(len(pixels),90*3)
        for i in (0,10,80,89):
            self.assertGreater(pixels[3*i+2],200)
            self.assertLess(pixels[3*i],50)
        self.assertGreater(pixels[3*30],190)
        self.assertLess(pixels[3*30+1],120)
        self.assertGreater(pixels[3*52+1],160)
