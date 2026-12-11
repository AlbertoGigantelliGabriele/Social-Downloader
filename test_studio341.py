import json
import tempfile
import unittest
from pathlib import Path
from studio_project import Cut, Defaults, Drafts, Project, read_last_follow, signature
from overlay import cached_sequence, creator_sequence


class PersonalFollowTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.store=Drafts(self.root/'Bozze')

    def test_retired_mode_in_old_drafts(self):
        src=self.root/'test.mp4'
        src.write_bytes(b'local')
        cut=Cut(1,7,18,mode=1,anchor=2,fps=60,audio=True)
        project=Project(str(src),signature(src),cut)
        self.store.save(project)
        restored,notice=self.store.open(str(src),10)
        self.assertEqual(notice,'Bozza ripristinata')
        cut.mode=0
        self.assertEqual(restored.current,cut)

    def test_retired_default_keeps_other_settings(self):
        settings=Defaults(self.store.root)
        settings.save(Cut(1,5,mode=1,audio=True,fps=60),True)
        cut,listen=settings.load(8)
        self.assertEqual((cut.mode,cut.fps,cut.audio,listen),(0,60,True,True))

    def test_last_standard_is_not_a_personal_profile(self):
        old=self.root/'ultimo_seguimi.json'
        old.write_text(json.dumps(dict(mode=1,values=Cut(0,4).values,anchor=2)))
        with self.assertRaises(ValueError):read_last_follow(old)

    def test_no_fallback_to_packaged_portrait(self):
        for render in (cached_sequence,creator_sequence):
            with self.assertRaises(ValueError):render(self.root,handle='  ')
        self.assertFalse(list(self.root.iterdir()))
