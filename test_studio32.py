import json, tempfile, subprocess, unittest
from pathlib import Path
from PIL import Image
from engine import binary
from timeline_model import FrameIndex
from overlay import Overlay,creator_image
from video_edit import Framing,probe,frame_index_args,preview_args,export_args,verify_export

class TimelineTests(unittest.TestCase):
    def test_vfr_boundaries(self):
        idx=FrameIndex.parse(json.dumps({'frames':[{'best_effort_timestamp_time':str(x)} for x in (4.0,4.033,4.09,4.12)]}),{'origin':4.,'duration':.18})
        self.assertEqual(idx.count,4); self.assertAlmostEqual(idx.time(2),.09); self.assertEqual(idx.nearest(.08),2); self.assertEqual(idx.nearest(.18),4); self.assertEqual(idx.bounds(2,2),(2,3)); self.assertEqual(idx.time(4),.18)
    def test_creator_update(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d); a=p/'a.png'; b=p/'b.png'; o=p/'out.png'; Image.new('RGB',(100,150),'red').save(a); Image.new('RGB',(100,150),'blue').save(b)
            creator_image(a,'@test','Seguimi',o); first=Image.open(o).copy(); creator_image(b,'@test','Seguimi',o); second=Image.open(o).copy()
            self.assertEqual(first.mode,'RGBA'); self.assertEqual(first.getpixel((0,0))[3],0); self.assertNotEqual(first.getpixel((220,170)),second.getpixel((220,170)))

@unittest.skipUnless(binary('ffmpeg') and binary('ffprobe'),'FFmpeg assente')
class StudioIntegration(unittest.TestCase):
    def ff(self,args):
        r=subprocess.run([binary('ffmpeg'),*args],capture_output=True,timeout=60); self.assertEqual(r.returncode,0,r.stderr.decode(errors='replace')); return r.stdout
    def source(self,p):
        self.ff(['-v','error','-f','lavfi','-i','color=blue:s=180x320:r=30','-t','2','-c:v','libx264','-threads','2',str(p)])
    def test_generated_and_external_overlay(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d); src=p/'base.mp4'; self.source(src); m=probe(src); badge=p/'badge.png'; creator_image(None,'@test','Seguimi',badge)
            mov=p/'alpha.mov'; self.ff(['-v','error','-loop','1','-framerate','30','-i',str(badge),'-t','1','-c:v','prores_ks','-profile:v','4','-pix_fmt','yuva444p10le','-threads','2',str(mov)])
            for i,ov in enumerate((Overlay(str(badge),.5,1.,generated=True),Overlay(str(mov),.5,1.,scale=.4))):
                f=Framing(); base=lambda t:self.ff(preview_args(src,m,f,t)); composite=lambda t:self.ff(preview_args(src,m,f,t,overlay=ov))
                self.assertEqual(base(.2),composite(.2)); self.assertNotEqual(base(.9),composite(.9)); self.assertEqual(base(1.7),composite(1.7))
                out=p/f'out{i}.mp4'; self.ff(export_args(src,m,f,0,2,out,overlay=ov)); verify_export(out,duration=2,fps=30,audio=False)
    def test_frame_accurate_vfr(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d); src=p/'vfr.mp4'
            # Different visual frames with deliberately irregular presentation timestamps.
            self.ff(['-v','error','-f','lavfi','-i','testsrc2=s=180x320:r=30:d=1','-vf',"select='not(mod(n,3))+eq(mod(n,7),1)'",'-fps_mode','vfr','-c:v','libx264','-threads','2',str(src)])
            m=probe(src); idx=FrameIndex.parse(subprocess.check_output([binary('ffprobe'),*frame_index_args(src,m)]),m)
            self.assertGreater(idx.count,5); self.assertGreater(len({round(b-a,3) for a,b in zip(idx.times,idx.times[1:])}),1)
            # Reference decoded frame by index; compare to the precisely sought preview.
            t=idx.time(4); ref=self.ff(['-v','error','-i',str(src),'-vf',"select=eq(n\\,4),scale=270:480",'-frames:v','1','-pix_fmt','rgb24','-f','rawvideo','pipe:1']); got=self.ff(preview_args(src,m,Framing(),t)); self.assertEqual(len(got),len(ref))
            # Different scale pipelines can vary by rounding, but the frame must match more closely than its neighbours.
            dist=lambda a,b:sum(abs(x-y) for x,y in zip(a,b)); prev=self.ff(preview_args(src,m,Framing(),idx.time(3))); nxt=self.ff(preview_args(src,m,Framing(),idx.time(5)))
            self.assertLess(dist(got,ref),dist(prev,ref)); self.assertLess(dist(got,ref),dist(nxt,ref))
            out=p/'trim.mp4'; end=idx.time(8); self.ff(export_args(src,m,Framing(),t,end,out)); verify_export(out,duration=end-t,fps=30,audio=False)
            actual=self.ff(['-v','error','-i',str(out),'-vf','scale=270:480','-frames:v','1','-pix_fmt','rgb24','-f','rawvideo','pipe:1']); self.assertLess(dist(actual,got),dist(actual,prev)); self.assertLess(dist(actual,got),dist(actual,nxt))

    def test_single_frame_at_end(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d); src=p/'base.mp4'; self.source(src); m=probe(src)
            idx=FrameIndex.parse(subprocess.check_output([binary('ffprobe'),*frame_index_args(src,m)]),m)
            out=p/'last.mp4'; self.ff(export_args(src,m,Framing(),idx.time(idx.count-1),idx.end,out)); result=verify_export(out,duration=1/30,fps=30,audio=False)
            self.assertAlmostEqual(result['duration'],1/30,places=5)
            actual=FrameIndex.parse(subprocess.check_output([binary('ffprobe'),*frame_index_args(out,result)]),result); self.assertEqual(actual.count,1)
