"""Regression tests for local storage, defaults, timing and recovery."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from studio_project import Cut, Defaults, Drafts, Framing


class StorageTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.src=self.root/'sorgente à.mov'
        self.src.write_bytes(b'original')
        self.store=Drafts(self.root/'Bozze')
        self.p,_=self.store.open(str(self.src),7.)

    def test_roundtrip(self):
        self.p.draft=Cut(4.,6.,123,mode=2,external='/folder/test.mov',fps=60,audio=True)
        self.store.save(self.p)
        p,msg=self.store.open(str(self.src),7.)
        self.assertEqual(p,self.p)
        self.assertEqual(p.current.fps,60)
        self.assertTrue(msg)
        self.assertEqual(self.store.recent()[0][1],str(self.src))

    def test_atomic_interruption(self):
        self.store.save(self.p)
        self.p.draft.start=1.5
        with patch('studio_project.os.replace',side_effect=OSError('full disk')):
            with self.assertRaises(OSError):self.store.save(self.p)
        p,_=self.store.open(str(self.src),7.)
        self.assertEqual(p.draft.start,0.)
        self.assertFalse(list(self.store.root.glob('.bozza-*')))

    def test_bad_json_falls_back_to_previous(self):
        self.p.draft.position=8
        self.store.save(self.p)
        self.p.draft.position=21
        self.store.save(self.p)
        target=self.store.file(self.p.path,self.p.revision)
        target.write_bytes(b'{')
        p,msg=self.store.open(str(self.src),7.)
        self.assertEqual(p.draft.position,8)
        self.assertIn('precedente',msg)
        self.store.save(p)
        self.assertTrue(target.with_suffix('.damaged').exists())

    def test_changed_source(self):
        self.p.draft=Cut(1,3)
        self.store.save(self.p)
        self.src.write_bytes(b'another video')
        with self.assertRaises(ValueError):self.store.save(self.p)
        p,_=self.store.open(str(self.src),7.)
        self.assertEqual(p.draft,Cut(0.,7.))

    def test_defaults_are_explicit_and_never_copy_trims(self):
        conf=Defaults(self.store.root)
        self.assertEqual(conf.load(3.),(Cut(0.,3.),False))
        c=Cut(1.,4.,67,Framing(1.75,.4,.7),mode=3,anchor=2,audio=True,fps=60,zoom=8)
        c.values['scale']=65
        self.store.save(self.p)
        conf.save(c,True)
        start,listen=conf.load(25)
        self.assertTrue(listen and start.audio)
        self.assertEqual(start.framing,c.framing)
        self.assertEqual((start.mode,start.anchor,start.fps,start.values['scale']),(3,2,60,65))
        self.assertEqual((start.start,start.end,start.position,start.zoom),(0.,25.,0,1))
        self.assertEqual(self.store.open(self.p.path,7.)[0].draft,self.p.draft)

    def test_follow_anchor_and_manual_warning(self):
        c=Cut(9,17,mode=3,anchor=2)
        self.assertEqual(c.timing(),(4.,4.))
        c.end=11.
        self.assertEqual(c.timing(),(0.,2.))
        self.assertFalse(c.truncated())
        c.anchor=0
        self.assertTrue(c.truncated())
        c.mode=2
        self.assertFalse(c.truncated())
        self.assertEqual(c.timing(),(0.,4.))
