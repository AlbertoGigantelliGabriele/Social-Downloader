"""Non-destructive edits. A draft belongs to one exact revision of a local file."""
from dataclasses import dataclass, asdict, field
import hashlib
import json
import os
from pathlib import Path
import tempfile

from video_edit import Framing
from overlay import Overlay


def signature(path):
    stat = Path(path).stat()
    return [stat.st_size, stat.st_mtime_ns]


def default_values():
    return dict(start=0., duration=4., scale=100., x=50., y=50., opacity=100.)


@dataclass
class Cut:
    start: float
    end: float
    position: int = 0
    framing: Framing = field(default_factory=Framing)
    mode: int = 0
    external: str = ''
    values: dict = field(default_factory=default_values)
    anchor: int = 0  # manual, start, end
    fps: int = 30
    audio: bool = False
    zoom: int = 1

    def timing(self):
        duration = self.values['duration']
        if self.mode==3 and self.anchor:
            duration = min(duration,self.end-self.start)
            return (max(0,self.end-self.start-duration) if self.anchor == 2 else 0.),duration
        return self.values['start'],duration

    def truncated(self):
        start,duration = self.timing()
        return self.mode==3 and start + duration > self.end - self.start + 1e-6

    def overlay(self,path):
        v = self.values
        start,duration = self.timing()
        return Overlay(path,start,duration,v['scale']/100,v['x']/100,
                       v['y']/100,v['opacity']/100,sequence=self.mode==3)

    @classmethod
    def load(cls, data):
        data = dict(data)
        data['framing'] = Framing(**data['framing'])
        cut = cls(**data)
        cut.framing.validate()
        if (type(cut.position) != int or cut.position < 0 or
                not 0 <= cut.start < cut.end < 1e9 or
                type(cut.mode) != int or cut.mode not in range(4) or
                type(cut.anchor) != int or cut.anchor not in range(3) or
                type(cut.zoom) != int or not 1 <= cut.zoom <= 1000 or
                cut.fps not in (30,60) or not isinstance(cut.audio,bool) or
                not isinstance(cut.external,str) or set(cut.values) != set(default_values())):
            raise ValueError('Spezzone non valido')
        for key,(lo,hi) in dict(start=(0,9999),duration=(.1,120),scale=(10,200),
                                x=(0,100),y=(0,100),opacity=(0,100)).items():
            if not lo <= cut.values[key] <= hi:
                raise ValueError('Overlay non valido')
        # Legacy built-in overlay: keep the cut without inserting another identity.
        if cut.mode==1:cut.mode=0
        return cut


@dataclass
class Project:
    path: str
    revision: list
    draft: Cut
    @property
    def current(self):
        return self.draft

    def update(self,cut):
        self.draft=cut

    def check_source(self):
        if signature(self.path) != self.revision:
            raise ValueError('Il video è cambiato sul disco. Riaprilo prima di esportare.')

    @classmethod
    def load(cls,data):
        if data['version'] not in (1,2) or not isinstance(data['path'],str):
            raise ValueError('Formato bozza sconosciuto')
        selection=data['draft']
        if data['version']==1 and data.get('active'):
            n=data['active']
            if type(n)!=int or not 1<=n<=len(data['clips']):
                raise ValueError('Selezione non valida')
            selection=data['clips'][n-1]
        return cls(data['path'],data['revision'],Cut.load(selection))


class Drafts:
    def __init__(self, root=None):
        self.root = Path(root) if root else Path.home()/'Library/Application Support/LocalYTD/Bozze'

    def file(self,path,revision):
        key = hashlib.sha256(json.dumps([path,revision]).encode()).hexdigest()
        return self.root / (key+'.json')

    @staticmethod
    def read(file):
        return Project.load(json.loads(file.read_text('utf-8')))

    def open(self,path,duration):
        rev = signature(path)
        target = self.file(path,rev)
        notice = ''
        for candidate in (target,target.with_suffix('.bak')):
            if not candidate.is_file():
                continue
            try:
                obj = self.read(candidate)
                if obj.path != path or obj.revision != rev or obj.draft.end > duration+.001:
                    raise ValueError('Sorgente diversa')
                return obj,('Recuperata copia precedente' if candidate != target else 'Bozza ripristinata')
            except (ValueError,TypeError,KeyError,OSError,OverflowError):
                notice = 'Bozza illeggibile · copia originale conservata'
        return Project(path,rev,Cut(0.,duration)),notice

    def recent(self):
        items = []
        for f in self.root.glob('*.json'):
            for candidate in (f,f.with_suffix('.bak')):
                try:
                    data = json.loads(candidate.read_text('utf-8'))
                    if self.file(data['path'],data['revision']) == f:
                        items.append((candidate.stat().st_mtime,data['path'],data['revision']))
                        break
                except (ValueError,KeyError,TypeError,OSError):
                    continue
        return sorted(items,reverse=True)

    def delete(self,path,revision):
        # Only files derived from the exact selected draft key, never the source.
        target=self.file(path,revision)
        for suffix in ('.bak','.damaged','.v33','.json'):
            target.with_suffix(suffix).unlink(missing_ok=True)

    def save(self,obj):
        obj.check_source()
        self.root.mkdir(parents=True,exist_ok=True)
        target = self.file(obj.path,obj.revision)
        payload = json.dumps(dict(version=2,**asdict(obj)),ensure_ascii=False,
                             allow_nan=False).encode()
        old = target.read_bytes() if target.exists() else None
        if old == payload:
            return
        if old:
            try:
                Project.load(json.loads(old))
            except (KeyError,ValueError,TypeError,OverflowError):
                self.atomic(target.with_suffix('.damaged'),old)
            else:
                if json.loads(old).get('clips') and not target.with_suffix('.v33').exists():
                    self.atomic(target.with_suffix('.v33'),old)
                self.atomic(target.with_suffix('.bak'),old)
        self.atomic(target,payload)

    @staticmethod
    def atomic(target, data):
        fd,name = tempfile.mkstemp(dir=target.parent,prefix='.bozza-')
        try:
            with os.fdopen(fd,'wb') as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(name,target)
        finally:
            Path(name).unlink(missing_ok=True)


def read_last_follow(path):
    data=json.loads(Path(path).read_text('utf-8'))
    if data['mode']!=3:raise ValueError('Profilo personalizzato assente')
    return Cut.load(dict(start=0.,end=4.,framing={},values=data['values'],
                         anchor=data['anchor'],mode=data['mode']))


class Defaults:
    """One explicit set of starting values. Never store source paths or trim points."""
    def __init__(self,root):
        self.path = root.parent/'config.json'

    def save(self,cut,listen):
        self.path.parent.mkdir(parents=True,exist_ok=True)
        data = {k:v for k,v in asdict(cut).items()
                if k in ('framing','mode','values','anchor','fps','audio','external')}
        if cut.mode != 2:
            data['external'] = ''
        payload = dict(version=1,listen=listen,settings=data)
        Drafts.atomic(self.path,json.dumps(payload,indent=2,ensure_ascii=False,
                                          allow_nan=False).encode())

    def load(self,duration):
        if not self.path.exists():
            return Cut(0.,duration),False
        data = json.loads(self.path.read_text('utf-8'))
        if data['version']!=1 or type(data['listen']) != bool:
            raise ValueError('Configurazione non valida')
        cut = Cut.load(dict(data['settings'],start=0.,end=duration,position=0,zoom=1))
        return cut,data['listen']
