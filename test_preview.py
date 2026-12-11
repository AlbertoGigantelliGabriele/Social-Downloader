import unittest
from preview import choices,thumbnail
from engine import command,format_selector
from pathlib import Path
class PreviewTests(unittest.TestCase):
    def setUp(self):
        self.data={'formats':[{'height':2160,'vcodec':'vp9','acodec':'none','fps':60,'filesize':1000},{'height':1080,'vcodec':'avc1.123','acodec':'none','fps':30,'filesize':500},{'vcodec':'none','acodec':'mp4a.40.2','ext':'m4a','filesize':100},{'height':4320,'vcodec':'vp9','acodec':'none','has_drm':True}]}
    def test_quality(self):
        self.assertEqual([x[0] for x in choices(self.data,'mkv')],[2160,1080]); self.assertEqual([x[0] for x in choices(self.data,'mp4')],[1080]); self.assertEqual(choices(self.data,'mp4')[0][2],600)
    def test_audio(self):
        self.assertEqual(choices(self.data,'m4a'),[(0,'Audio AAC',100)]); self.assertIn('ext=m4a',format_selector(0,'m4a')); self.assertNotIn('--remux-video',command('https://youtu.be/abcdefghijk',0,'m4a',Path('/tmp'),{'ffmpeg':'/usr/bin/ffmpeg','deno':'/usr/bin/deno'}))
    def test_missing_audio(self):
        self.assertEqual(choices({'formats':self.data['formats'][:2]},'mp4'),[])
    def test_combined(self):
        data={'formats':[{'height':720,'vcodec':'avc1','acodec':'mp4a','filesize':900}]}; self.assertEqual(choices(data,'mp4')[0][2],900)
    def test_untrusted_thumbnail(self):
        self.assertEqual(thumbnail({'thumbnail':'https://ytimg.com.evil.example/a'}),b''); self.assertEqual(thumbnail({'thumbnail':'file:///etc/passwd'}),b'')
