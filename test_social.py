import unittest
from unittest.mock import patch
from pathlib import Path
from engine import canonical_url, platform_name, command, error_kind, cookie_args, login_required, AuthenticationRequired, safari_permission_error
from preview import choices, analyze, thumbnail, direct_tiktok_allowed, UnsupportedVideo

class SocialTests(unittest.TestCase):
    def test_instagram_links(self):
        for path in ('/reel/Abc_123/?igsh=abc','/reels/Abc_123/','/account/reel/Abc_123/'):
            self.assertEqual(canonical_url('https://instagram.com'+path),'https://www.instagram.com/reel/Abc_123/')
        self.assertEqual(platform_name('https://instagram.com/p/ABC/'),'Instagram')
        self.assertEqual(canonical_url('https://www.instagram.com/share/reel/abc123/?igsh=x'),'https://www.instagram.com/share/reel/abc123/')
    def test_tiktok_links(self):
        for url in ('https://vm.tiktok.com/ABC123/?x=1','https://vt.tiktok.com/ABC123/','https://www.tiktok.com/@a.b/video/123456789?lang=it','https://www.tiktok.com/t/abc123/'):
            self.assertEqual(platform_name(url),'TikTok')
            self.assertNotIn('?',canonical_url(url))
    def test_invalid_links(self):
        for url in ('https://instagram.com.evil.net/reel/abc','https://www.tiktok.com/@name','https://instagram.com/name/','https://vt.tiktok.com:123/abc','https://vm.tiktok.com@evil.net/abc','https://www.tiktok.com/@name/photo/123','https://instagram.com/reel/../'):
            with self.assertRaises(ValueError): canonical_url(url)
    def test_combined_social(self):
        data={'formats':[{'height':1920,'width':1080,'vcodec':'h264','acodec':'aac','ext':'mp4','filesize':1000}]}
        self.assertEqual(choices(data,'mp4',True)[0][0],1920)
        self.assertEqual(choices(data,'mkv',True)[0][0],1920)
        self.assertEqual(choices(data,'m4a',True)[0][0],0)
    def test_missing_metadata(self):
        data={'formats':[{'ext':'mp4'}]}
        self.assertEqual(choices(data,'mp4',True),[(0,'Massima disponibile',None)])
        self.assertEqual(choices(data,'mp4'),[])
    def test_audio_command(self):
        tools={'ffmpeg':'/usr/bin/ffmpeg','deno':'/usr/bin/deno'}
        c=command('https://www.instagram.com/reel/abc/',0,'m4a',Path('/tmp'),tools)
        self.assertIn('--extract-audio',c); self.assertIn('--no-plugin-dirs',c)
        self.assertEqual(c[-1],'https://www.instagram.com/reel/abc/')
        self.assertNotIn('--extract-audio',command('https://youtu.be/abcdefghijk',0,'m4a',Path('/tmp'),tools))
    def test_login(self):
        self.assertFalse(error_kind('Login required')[0])
    def test_thumbnail_domains(self):
        for p,u in [('Instagram','https://cdninstagram.com.evil.net/image.jpg'),('TikTok','https://tiktokcdn.com@evil.net/image.jpg'),('TikTok','https://www.tiktok.com:8080/a')]:
            self.assertEqual(thumbnail({'thumbnail':u},p),b'')
    @patch('preview.dependencies',return_value={'deno':'/usr/bin/deno'})
    @patch('preview.subprocess.run')
    def test_reject_multi_video(self,run,deps):
        run.return_value.returncode=0; run.return_value.stdout='{"_type":"playlist","entries":[]}'
        with self.assertRaisesRegex(RuntimeError,'singolo video'): analyze('https://instagram.com/p/abc/')

    def test_direct_tiktok_after_preview_failure(self):
        u='https://www.tiktok.com/@luigi/video/7717982462248242471'
        self.assertTrue(direct_tiktok_allowed(u+'?is_from_webapp=1',u))
        self.assertFalse(direct_tiktok_allowed(u,None))
        self.assertFalse(direct_tiktok_allowed(u,u,True))
        self.assertFalse(direct_tiktok_allowed(u.replace('2471','2472'),u))
        self.assertFalse(direct_tiktok_allowed('https://tiktok.com.evil.org/@luigi/video/123',u))
        short='https://vm.tiktok.com/abc123/'
        self.assertFalse(direct_tiktok_allowed(short,short))
        yt='https://www.youtube.com/watch?v=abcdefghijk'
        self.assertFalse(direct_tiktok_allowed(yt,yt))
    @patch('preview.dependencies',return_value={'deno':'/usr/bin/deno'})
    @patch('preview.subprocess.run')
    def test_explicit_unsupported_preview(self,run,deps):
        run.return_value.returncode=0; run.return_value.stdout='{"is_live":true}'
        with self.assertRaises(UnsupportedVideo): analyze('https://www.tiktok.com/@a/video/123')
    def test_tiktok_extraction_error(self):
        self.assertIn('dati del video',error_kind('Unable to extract webpage video data')[1])
        self.assertFalse(error_kind('TikTok is requiring login')[0])

    def test_safari_disabled_by_default(self):
        u='https://www.tiktok.com/@a/video/123'
        self.assertEqual(cookie_args(u),[])
        self.assertEqual(cookie_args(u,True),['--cookies-from-browser','safari'])
        with self.assertRaises(ValueError): cookie_args('https://youtu.be/abcdefghijk',True)

    def test_download_auth_flag(self):
        tools={'ffmpeg':'/usr/bin/ffmpeg','deno':'/usr/bin/deno'}
        u='https://www.tiktok.com/@a/video/123'
        self.assertNotIn('--cookies-from-browser',command(u,0,'mkv',Path('/tmp'),tools))
        c=command(u,0,'mkv',Path('/tmp'),tools,True)
        self.assertEqual(c[-4:],['--cookies-from-browser','safari','--',u])
        self.assertNotIn('--cookies',c)

    def test_safari_permission_message(self):
        error="[Errno 1] Operation not permitted: '/Users/user/Library/Containers/com.apple.Safari/Data/Library/Cookies/Cookies.binarycookies'"
        self.assertTrue(safari_permission_error(error))
        self.assertFalse(error_kind(error)[0])
        self.assertIn('Safari',error_kind(error)[1])

    @patch('preview.dependencies',return_value={'deno':'/usr/bin/deno'})
    @patch('preview.subprocess.run')
    def test_preview_login_required(self,run,deps):
        run.return_value.returncode=1
        run.return_value.stderr='ERROR: [TikTok] 7717982462248242471: TikTok is requiring login for access to this content.'
        with self.assertRaises(AuthenticationRequired): analyze('https://www.tiktok.com/@a/video/123')
        self.assertNotIn('--cookies-from-browser',run.call_args.args[0])
        self.assertTrue(login_required(run.return_value.stderr))

    @patch('preview.dependencies',return_value={'deno':'/usr/bin/deno'})
    @patch('preview.subprocess.run')
    def test_preview_safari_opt_in(self,run,deps):
        run.return_value.returncode=0; run.return_value.stdout='{"title":"Video","formats":[{"height":720}]}'
        self.assertEqual(analyze('https://www.tiktok.com/@a/video/123',True)['formats'][0]['height'],720)
        self.assertIn('--cookies-from-browser',run.call_args.args[0])
        self.assertNotIn('--cookies',run.call_args.args[0])
