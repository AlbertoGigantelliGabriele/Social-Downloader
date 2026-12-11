"""Local creator overlay. No remote assets, no shell interpolation."""
from dataclasses import dataclass
from pathlib import Path
import math
from PIL import Image, ImageOps, ImageDraw, ImageFont

@dataclass(frozen=True)
class Overlay:
    path: str
    start: float = 0.0
    duration: float = 4.0
    scale: float = 1.0
    x: float = .5
    y: float = .42
    opacity: float = 1.0
    generated: bool = False
    def validate(self):
        if not Path(self.path).is_file(): raise ValueError('File overlay non disponibile.')
        for v,a,b in ((self.start,0,1e8),(self.duration,.01,3600),(self.scale,.1,2),(self.x,0,1),(self.y,0,1),(self.opacity,0,1)):
            if not math.isfinite(v) or not a<=v<=b: raise ValueError('Parametri overlay non validi.')

def font(size):
    for p in ('/System/Library/Fonts/Supplemental/Arial Bold.ttf','/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'):
        try: return ImageFont.truetype(p,size)
        except OSError: pass
    return ImageFont.load_default(size=size)

def creator_image(photo,handle,cta,out):
    """Transparent badge inspired by the uploaded avatar/plus animation."""
    im=Image.new('RGBA',(440,540)); d=ImageDraw.Draw(im)
    d.ellipse((60,15,380,335),fill='#e8ffff')
    avatar=Image.new('RGBA',(306,306),'#243744')
    if photo:
        with Image.open(photo) as src:
            avatar=ImageOps.fit(ImageOps.exif_transpose(src).convert('RGBA'),(306,306),method=Image.Resampling.LANCZOS)
    else:
        ad=ImageDraw.Draw(avatar); ad.ellipse((108,52,198,142),fill='#cbd5df'); ad.ellipse((59,157,247,340),fill='#cbd5df')
    mask=Image.new('L',(306,306)); ImageDraw.Draw(mask).ellipse((0,0,305,305),fill=255); im.paste(avatar,(67,22),mask)
    d.ellipse((155,279,285,409),fill='#ff2554',outline='white',width=3)
    d.rounded_rectangle((189,339,251,349),radius=5,fill='white'); d.rounded_rectangle((215,313,225,375),radius=5,fill='white')
    for y,s,size in ((435,handle.strip(),34),(481,cta.strip(),32)):
        if s:
            s=s[:35]; f=font(size)
            while d.textlength(s,font=f)>410 and size>12: size-=1; f=font(size)
            d.text((220,y),s,font=f,anchor='mm',fill='white',stroke_width=2,stroke_fill='#18181b')
    im.save(out)
