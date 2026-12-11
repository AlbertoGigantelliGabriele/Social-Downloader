"""Upgrade, deletion and cache reuse across launches."""
import json
from dataclasses import asdict
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from PIL import Image
from studio_project import Drafts, Cut, signature, read_last_follow
from overlay import cached_sequence


class Studio34Tests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.src=self.root/'movie.mp4'
        self.src.write_bytes(b'original')
        self.store=Drafts(self.root/'Bozze')
        self.path=str(self.src)
        self.rev=signature(self.path)
        self.target=self.store.file(self.path,self.rev)

    def test_upgrade_active_selection(self):
        old=dict(version=1,path=self.path,revision=self.rev,draft=asdict(Cut(0,20)),
                 clips=[asdict(Cut(i,i+1,mode=3)) for i in range(14)],active=7)
        self.store.root.mkdir()
        self.target.write_text(json.dumps(old))
        p,_=self.store.open(self.path,20)
        self.assertEqual(p.draft.start,6)
        self.store.save(p)
        self.assertNotIn('clips',json.loads(self.target.read_text()))
        self.assertEqual(json.loads(self.target.with_suffix('.v33').read_text()),old)
        self.store.delete(self.path,self.rev)
        self.assertFalse(any(self.store.root.iterdir()))
        self.assertEqual(self.src.read_bytes(),b'original')

    def test_remove_unavailable_without_reviving_backup(self):
        p,_=self.store.open(self.path,10)
        self.store.save(p)
        p.draft.start=3
        self.store.save(p)
        self.assertTrue(self.target.with_suffix('.bak').exists())
        self.src.rename(self.root/'renamed.mp4')
        self.store.delete(self.path,self.rev)
        self.assertFalse(self.store.recent())
        self.assertFalse(self.target.with_suffix('.bak').exists())
        self.assertTrue((self.root/'renamed.mp4').is_file())

    def test_delete_is_revision_specific(self):
        p,_=self.store.open(self.path,10)
        self.store.save(p)
        self.src.write_bytes(b'new movie')
        other,_=self.store.open(self.path,12)
        self.store.save(other)
        self.store.delete(self.path,self.rev)
        self.assertEqual(self.store.recent()[0][2],other.revision)
        self.assertEqual(self.src.read_bytes(),b'new movie')

    def test_custom_animation_reused_and_invalidated(self):
        photo=self.root/'avatar.png'
        Image.new('RGB',(140,200),'green').save(photo)
        def build():
            return cached_sequence(self.root/'cache',photo=photo,handle='@test')
        first=build()
        with patch('overlay.creator_sequence',side_effect=AssertionError('unexpected render')):
            self.assertEqual(build(),first)
        Image.new('RGB',(140,200),'red').save(photo)
        second=build()
        self.assertNotEqual(first,second)
        self.assertEqual(len(list(Path(second).parent.glob('*.png'))),120)

    def test_follow_persists_fractional_drag_across_launches(self):
        path=self.root/'ultimo_seguimi.json'
        c=Cut(5,18,mode=3,anchor=2)
        c.values.update(x=85.6,y=33.2,scale=126)
        path.write_text(json.dumps(dict(mode=c.mode,anchor=c.anchor,values=c.values)))
        saved=read_last_follow(path)
        self.assertEqual(saved.values,c.values)
        self.assertEqual((saved.mode,saved.anchor),(3,2))
