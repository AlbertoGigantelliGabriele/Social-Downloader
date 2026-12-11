import tempfile
import unittest
from pathlib import Path
from engine import canonical_url, format_selector, error_kind, publish, command

class EngineTests(unittest.TestCase):
    def test_links(self):
        expected = 'https://www.youtube.com/watch?v=abcdefghijk'
        for url in (expected + '&list=xyz', 'https://youtu.be/abcdefghijk?t=12', 'https://www.youtube.com/shorts/abcdefghijk'):
            self.assertEqual(canonical_url(url), expected)
        for url in ('https://youtube.com.evil.org/watch?v=abcdefghijk', 'https://www.youtube.com@evil.org/watch?v=abcdefghijk', 'https://youtube.com/playlist?list=x', 'file:///tmp/x', 'https://youtu.be/short'):
            with self.assertRaises(ValueError): canonical_url(url)
    def test_formats(self):
        self.assertIn('[height<=2160]', format_selector(2160, 'mkv'))
        self.assertIn('avc1', format_selector(0, 'mp4'))
        self.assertIn('mp4a', format_selector(0, 'mp4'))
    def test_retry(self):
        self.assertTrue(error_kind('Connection timed out')[0])
        self.assertFalse(error_kind('HTTP Error 429')[0])
        self.assertFalse(error_kind('Private video')[0])
        self.assertFalse(error_kind('No space left on device')[0])
    def test_publish(self):
        with tempfile.TemporaryDirectory() as d:
            dest = Path(d); stage = dest / 'stage'; stage.mkdir()
            (dest/'a.mkv').write_bytes(b'old'); src = stage/'a.mkv'; src.write_bytes(b'new')
            final = publish(src, dest)
            self.assertEqual(final.name, 'a (1).mkv'); self.assertEqual(final.read_bytes(), b'new')
            self.assertEqual((dest/'a.mkv').read_bytes(), b'old'); self.assertFalse(src.exists())
    def test_command(self):
        url = canonical_url('https://youtu.be/abcdefghijk')
        cmd = command(url, 1080, 'mp4', Path('/tmp/staging'), {'ffmpeg':'/opt/homebrew/bin/ffmpeg','deno':'/opt/homebrew/bin/deno'})
        self.assertEqual(cmd[-2:], ['--',url]); self.assertIn('--abort-on-unavailable-fragments', cmd)
        self.assertIn('--no-plugin-dirs', cmd); self.assertIn('--no-remote-components', cmd)

if __name__ == '__main__': unittest.main()
