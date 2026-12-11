"""Local creator overlay. No remote assets, no shell interpolation."""
from dataclasses import dataclass
from pathlib import Path
import math
import io
import json
import os
import shutil
import tempfile
from zipfile import ZipFile
from PIL import Image, ImageOps, ImageDraw, ImageFont

@dataclass(frozen=True)
class Overlay:
    path: str
    start: float = 0.0
    duration: float = 4.0
    scale: float = 1.0
    x: float = .5
    y: float = .5
    opacity: float = 1.0
    generated: bool = False
    sequence: bool = False
    def validate(self):
        if not Path(self.path).is_file(): raise ValueError('File overlay non disponibile.')
        for v,a,b in ((self.start,0,1e8),(self.duration,.01,3600),(self.scale,.1,2),(self.x,0,1),(self.y,0,1),(self.opacity,0,1)):
            if not math.isfinite(v) or not a<=v<=b: raise ValueError('Parametri overlay non validi.')

def font(size):
    for p in ('/System/Library/Fonts/Supplemental/Arial Bold.ttf','/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'):
        try: return ImageFont.truetype(p,size)
        except OSError: pass
    return ImageFont.load_default(size=size)

# 440 × 640 crop at (320, 640) of the 1080 × 1920 reference.
# Every frame keeps its original alpha. Repeated frames share a PNG in the archive.
ASSETS = Path(__file__).resolve().parent / 'assets'
TEMPLATE = ASSETS / 'seguimi.zip'
FRAME_COUNT = 120
FRAME_WIDTH = 440


def _avatar(photo):
    avatar = Image.new('RGB', (320,320), '#243744')
    if photo:
        with Image.open(photo) as src:
            pic = ImageOps.fit(ImageOps.exif_transpose(src).convert('RGBA'),
                               avatar.size, method=Image.Resampling.LANCZOS)
            avatar.paste(pic, mask=pic.getchannel('A'))
    else:
        draw = ImageDraw.Draw(avatar)
        draw.ellipse((111,52,209,150),fill='#cbd5df')
        draw.ellipse((59,164,261,356),fill='#cbd5df')
    return avatar


def _caption(handle, cta):
    lines = [s.strip()[:35] for s in (handle, cta) if s.strip()]
    if not lines:
        return None
    strip = Image.new('RGBA',(FRAME_WIDTH,100))
    draw = ImageDraw.Draw(strip)
    for i, line in enumerate(lines):
        size = 34
        while size > 12 and draw.textlength(line,font=font(size)) > 416:
            size -= 1
        draw.text((220,25+46*i),line,font=font(size),anchor='mm',
                  fill='white',stroke_width=2,stroke_fill='#18181b')
    return strip


def _personalize(data, track, avatar, caption):
    number, x, y, size, alpha = track
    if not alpha:
        return data
    with Image.open(io.BytesIO(data)) as src:
        frame = src.convert('RGBA')
    # The moving aperture sits behind the button. Undo the global fade while
    # compositing inside this circle, then apply it once to the finished pixels.
    patch = frame.crop((x,y,x+size,y+size))
    mask = patch.getchannel('A').point(lambda a: min(255,round(a*255/alpha)))
    portrait = avatar.resize((size,size),Image.Resampling.LANCZOS)
    portrait.paste(patch.convert('RGB'),mask=mask)
    portrait.putalpha(alpha)
    circle = Image.new('L',(size,size))
    ImageDraw.Draw(circle).ellipse((1,1,size-2,size-2),fill=255)
    frame.paste(portrait,(x,y),circle)
    if caption is not None and number >= 15:
        label = caption.copy()
        fade = min(1,(number-14)/6)*alpha/255
        label.putalpha(label.getchannel('A').point(lambda a: round(a*fade)))
        frame.alpha_composite(label,(0,480+max(0,y+size//2-180)))
    buf = io.BytesIO()
    frame.save(buf,format='PNG',compress_level=1)
    return buf.getvalue()


def creator_sequence(directory, *, photo=None, handle='', cta=''):
    """Build once per profile, independently of timing, scale or preview seeks."""
    if not (photo or handle.strip() or cta.strip()):
        raise ValueError('Configura il profilo prima di attivare Seguimi.')
    avatar = _avatar(photo)
    caption = _caption(handle,cta)
    root = Path(tempfile.mkdtemp(dir=directory, prefix='follow-'))
    try:
        with ZipFile(TEMPLATE) as source:
            frames = json.loads(source.read('frames.json'))
            if len(frames) != FRAME_COUNT:
                raise ValueError('Sequenza Seguimi incompleta.')
            written = {}
            for n, track in enumerate(frames):
                key = track[0]
                path = root / f'{n:03}.png'
                if key in written:
                    try:
                        os.link(written[key],path)
                    except OSError:
                        shutil.copyfile(written[key],path)
                    continue
                data = source.read(f'{key:03}.png')
                data = _personalize(data,track,avatar,caption)
                path.write_bytes(data)
                written[key] = path
        return str(root / '000.png')
    except Exception:
        shutil.rmtree(root,ignore_errors=True)
        raise


def creator_image(photo,handle,cta,out):
    """Single-frame poster for callers that request a still."""
    with ZipFile(TEMPLATE) as source:
        track = json.loads(source.read('frames.json'))[30]
        data = source.read(f'{track[0]:03}.png')
        Path(out).write_bytes(_personalize(data,track,_avatar(photo),_caption(handle,cta)))


def cached_sequence(directory, *, photo=None, handle='', cta=''):
    """Only materialize when the actual artwork or profile content changes."""
    import hashlib
    if not (photo or handle.strip() or cta.strip()):
        raise ValueError('Configura il profilo prima di attivare Seguimi.')
    key=hashlib.sha256(b'seguimi-v1')
    key.update(TEMPLATE.read_bytes())
    key.update(json.dumps([handle,cta]).encode())
    if photo:key.update(Path(photo).read_bytes())
    base=Path(directory)
    base.mkdir(parents=True,exist_ok=True,mode=0o700)
    folder=base/key.hexdigest()
    def valid():
        return folder.is_dir() and all((folder/f'{n:03}.png').is_file() for n in range(FRAME_COUNT))
    if not valid():
        staged=Path(creator_sequence(base,photo=photo,handle=handle,cta=cta)).parent
        try:
            if folder.exists() and not valid():
                # This directory contains only regenerable frames under our cache.
                shutil.rmtree(folder)
            staged.rename(folder)
        except OSError:
            shutil.rmtree(staged,ignore_errors=True)
            if not valid():raise
    return str(folder/'000.png')
