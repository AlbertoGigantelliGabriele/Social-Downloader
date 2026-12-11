import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from video_edit import Framing,graph,probe,preview_args,export_args,verify_export,validate_export,probe_args,parse_probe
from engine import binary,publish

class EditingTests(unittest.TestCase):
    def test_bad_framing(self):
        for f in (Framing(zoom=0),Framing(x=2),Framing(blur=-1),Framing(dark=float('nan'))):
            with self.assertRaises(ValueError): graph(0,f)
    def test_bad_trim(self):
        for start,end in ((1,0),(0,3),(0,.01),(-1,1)):
            with self.assertRaises(ValueError): export_args('x',{'duration':2,'index':0},Framing(),start,end,'y')
    def test_graph(self):
        g=graph(2,Framing(2,-.25,.25,40,.2)); self.assertIn('[0:2]',g); self.assertIn('scale=2160:3840:force_original_aspect_ratio=decrease',g); self.assertIn('gblur=sigma=10.00000',g)
        with self.assertRaises(ValueError): graph(0,Framing(),1920,1080)

    def test_local_only(self):
        for args in (probe_args('local.mp4'),preview_args('local.mp4',{'index':0},Framing(),0),export_args('local.mp4',{'index':0,'duration':2},Framing(),0,1,'out.mp4')):
            self.assertEqual(args[args.index('-protocol_whitelist')+1],'file')
    def test_rotation_and_audio_metadata(self):
        m=parse_probe(json.dumps({'streams':[{'codec_type':'video','width':1920,'height':1080,'index':0,'duration':'1','avg_frame_rate':'30000/1001','side_data_list':[{'rotation':90}]},{'codec_type':'audio','codec_name':'aac'}],'format':{'format_name':'mov,mp4'}}))
        self.assertEqual((m['width'],m['height']),(1080,1920)); self.assertAlmostEqual(m['fps'],29.97,places=2); self.assertEqual(m['audio_codec'],'aac')
    def test_reject_wrong_export(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'clip.mp4'; p.write_bytes(b'fake')
            good=dict(width=1080,height=1920,codec='h264',format='mov,mp4',pixel_format='yuv420p',duration=1.,fps=30.,audio=False,audio_codec=None)
            self.assertEqual(validate_export(p,good,duration=1,fps=30,audio=False),good)
            for field,value in [('fps',60),('duration',.5),('audio',True),('pixel_format','yuv444p'),('format','matroska'),('width',720)]:
                with self.subTest(field=field),self.assertRaises(RuntimeError): validate_export(p,dict(good,**{field:value}),duration=1,fps=30,audio=False)

@unittest.skipUnless(binary('ffmpeg') and binary('ffprobe'),'FFmpeg assente')
class EditingIntegration(unittest.TestCase):
    def run_ffmpeg(self,args):
        p=subprocess.run([binary('ffmpeg'),*args],capture_output=True,timeout=60)
        self.assertEqual(p.returncode,0,p.stderr.decode(errors='replace')); return p.stdout
    def test_preview_and_exports(self):
        with tempfile.TemporaryDirectory() as td:
            d=Path(td); src=d/'video con spazi.mp4'; stage=d/'stage'; stage.mkdir()
            self.run_ffmpeg(['-v','error','-f','lavfi','-i','testsrc2=size=640x360:rate=30','-f','lavfi','-i','sine=frequency=400','-t','1.5','-threads','2','-c:v','libx264','-c:a','aac',str(src)])
            m=probe(src); self.assertTrue(m['audio']); f=Framing(1.7,.3,-.4,32,.15)
            raw=self.run_ffmpeg(preview_args(src,m,f,.2)); self.assertEqual(len(raw),270*480*3)
            self.assertNotEqual(raw,self.run_ffmpeg(preview_args(src,m,Framing(),.2)))
            for fps,audio in ((30,False),(60,True)):
                output=stage/'clip.mp4'; self.run_ffmpeg(export_args(src,m,f,.2,.7,output,fps,audio)); result=verify_export(output,duration=.5,fps=fps,audio=audio)
                self.assertEqual(result['audio'],audio); self.assertAlmostEqual(result['duration'],.5,delta=.08)
                data=json.loads(subprocess.check_output([binary('ffprobe'),'-v','error','-select_streams','v:0','-show_entries','stream=avg_frame_rate','-of','json',str(output)])); self.assertEqual(data['streams'][0]['avg_frame_rate'],f'{fps}/1')
                final=publish(output,d); self.assertEqual(final.name,'clip.mp4' if fps==30 else 'clip (1).mp4')
            self.assertTrue(src.exists())

    def test_tall_input_fits_at_default_zoom(self):
        with tempfile.TemporaryDirectory() as td:
            src=Path(td)/'tall.mp4'
            self.run_ffmpeg(['-v','error','-f','lavfi','-i','color=red:size=180x480:rate=30','-t','0.5','-threads','2','-c:v','libx264',str(src)])
            m=probe(src)
            raw=self.run_ffmpeg(preview_args(src,m,Framing(dark=.5),.1))
            def pixel(x,y):
                i=(y*270+x)*3; return tuple(raw[i:i+3])
            # At 1x a taller-than-9:16 source stays entirely visible, with darker sides.
            self.assertGreater(pixel(135,240)[0],pixel(5,240)[0]+40)
            self.assertGreater(pixel(135,5)[0],pixel(5,5)[0]+40)
            zoomed=self.run_ffmpeg(preview_args(src,m,Framing(zoom=2,dark=.5),.1))
            self.assertGreater(zoomed[(240*270+5)*3],pixel(5,240)[0]+40)
