"""Local vertical video composition; shared FFmpeg graph for preview and export."""
from dataclasses import dataclass
from pathlib import Path
import json
import math
import subprocess
from fractions import Fraction
from engine import binary
from overlay import Overlay, FRAME_COUNT, FRAME_WIDTH

PREVIEW_FPS = 30

@dataclass(frozen=True)
class Framing:
    zoom: float = 1.0
    x: float = 0.0
    y: float = 0.0
    blur: float = 32.0
    dark: float = 0.15

    def validate(self):
        for value, lo, hi in ((self.zoom,1,3.2),(self.x,-1,1),(self.y,-1,1),(self.blur,0,80),(self.dark,0,.7)):
            if not math.isfinite(value) or not lo <= value <= hi:
                raise ValueError('Inquadratura non valida.')


def tool(name):
    p = binary(name)
    if not p:
        raise RuntimeError(f'{name} non trovato. Installa FFmpeg con Homebrew.')
    return p


def probe_args(path):
    # Local media only: a disguised playlist must not open network URLs.
    return ['-v','error','-protocol_whitelist','file','-show_streams','-show_format','-of','json',str(Path(path).resolve())]

def probe(path):
    p = subprocess.run([tool('ffprobe'),*probe_args(path)], capture_output=True,text=True,timeout=20,check=True)
    return parse_probe(p.stdout)

def parse_probe(raw):
    data = json.loads(raw)
    streams = data.get('streams',[])
    video = next((v for v in streams if v.get('codec_type')=='video' and not v.get('disposition',{}).get('attached_pic')),None)
    if not video:
        raise ValueError('Il file non contiene un video utilizzabile.')
    duration = None
    for value in (video.get('duration'),data.get('format',{}).get('duration')):
        try:
            d = float(value)
            if math.isfinite(d) and d > 0:
                duration = d; break
        except (ValueError,TypeError): pass
    if duration is None:
        raise ValueError('Durata del video non disponibile.')
    audio = next((v for v in streams if v.get('codec_type')=='audio'),None)
    try:
        fps = float(Fraction(video.get('avg_frame_rate') or '0'))
    except (ValueError, ZeroDivisionError): fps = 0.0
    rotation = next((v.get('rotation',0) for v in video.get('side_data_list',[]) if 'rotation' in v),0)
    w,h=int(video['width']),int(video['height'])
    if int(rotation)%180==90: w,h=h,w
    try: origin=float(data.get('format',{}).get('start_time') or 0)
    except (ValueError,TypeError): origin=0.0
    if not math.isfinite(origin): origin=0.0
    return dict(duration=duration,width=w,height=h,index=int(video['index']),
                codec=video.get('codec_name'), audio=audio is not None, audio_codec=audio.get('codec_name') if audio else None,
                fps=fps, origin=origin, format=data.get('format',{}).get('format_name',''), pixel_format=video.get('pix_fmt'))


def graph(index, framing, width=1080, height=1920, fps=30, duration=None):
    framing.validate()
    if width <= 0 or height <= 0 or width*16 != height*9 or width%2 or height%2 or fps not in (None,15,30,60):
        raise ValueError('Dimensioni o frequenza non valide.')
    x, y = framing.x, framing.y
    # Downsample background before blur; equal proportional settings for preview/export.
    bw,bh=270,480
    sigma=framing.blur/4
    fw=max(2,round(width*framing.zoom/2)*2)
    fh=max(2,round(height*framing.zoom/2)*2)
    trim=f'trim=end={max(0,duration-.000001):.6f},' if duration is not None else ''
    return (f"[0:{int(index)}]{trim}setpts=PTS-STARTPTS,{f'fps={fps}:start_time=0,' if fps else ''}scale='max(2,trunc(iw*sar/2)*2)':'max(2,trunc(ih/2)*2)',setsar=1,split=2[b][f];"
            f"[b]scale={bw}:{bh}:force_original_aspect_ratio=increase:force_divisible_by=2,crop={bw}:{bh},"
            f"gblur=sigma={sigma:.5f}:steps=2,eq=brightness={-framing.dark:.5f},scale={width}:{height},setsar=1[bg];"
            f"[f]scale={fw}:{fh}:force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1,crop='min(iw,{width})':'min(ih,{height})':"
            f"'(iw-ow)*(1-({x:.5f}))/2':'(ih-oh)*(1-({y:.5f}))/2'[fg];"
            f"[bg][fg]overlay=x='(W-w)*(1+({x:.5f}))/2':y='(H-h)*(1+({y:.5f}))/2':shortest=1,setsar=1[v]")


def frame_index_args(path, meta):
    return ['-v','error','-protocol_whitelist','file','-select_streams',str(meta['index']),'-show_frames','-show_entries','frame=best_effort_timestamp_time','-of','json',str(Path(path).resolve())]


def _follow_graph(base, overlay, width, delay):
    # Match the entire animation to the selected duration. Only decode from
    # the current frame when the editor seeks into the middle of the clip.
    rate = FRAME_COUNT / Fraction(str(overlay.duration)).limit_denominator(100000)
    first = min(FRAME_COUNT-1, math.floor((max(0,-delay)+1e-6)*rate))
    pattern = Path(overlay.path).resolve().parent / '%03d.png'
    args = ['-threads','1','-f','image2','-framerate',str(rate),'-start_number',str(first),
            '-protocol_whitelist','file','-i',str(pattern)]
    ow = max(2,round(width*overlay.scale*FRAME_WIDTH/1080/2)*2)
    # Exact time base for 30/60 Hz and centisecond controls. Retain the
    # fractional frame on a seek so subsequent frames stay on the same clock.
    shift = round((delay+float(first/rate))*12000000)
    filters = ['settb=1/12000000',f"setpts='max(0,PTS-STARTPTS+({shift}))'"]
    if ow != FRAME_WIDTH:
        filters += [f'scale={ow}:-2:flags=lanczos']
    filters += ['setsar=1','format=rgba']
    if overlay.opacity != 1:
        filters += [f'colorchannelmixer=aa={overlay.opacity:.6f}']
    end = delay+overlay.duration
    g = (base + ';[1:v:0]' + ','.join(filters) + '[ov];'
         f'[v][ov]overlay=x=(W-w)*{overlay.x:.6f}:y=(H-h)*{overlay.y:.6f}:'
         f"eof_action=pass:repeatlast=0:enable='gte(t,{max(0,delay):.6f})*lt(t,{end:.6f})'[final]")
    return args,g,'[final]'


def overlay_graph(base, overlay, width, height, fps, offset):
    if overlay is None: return [],base,'[v]'
    overlay.validate()
    delay=overlay.start-offset
    # An already-ended overlay must not affect the base video.
    if delay+overlay.duration<=0: return [],base,'[v]'
    if overlay.sequence: return _follow_graph(base,overlay,width,delay)
    still=overlay.generated or Path(overlay.path).suffix.lower() in ('.png','.jpg','.jpeg','.webp')
    args=(['-loop','1','-framerate',str(fps)] if still else [])+['-protocol_whitelist','file','-i',str(Path(overlay.path).resolve())]
    ow=max(2,round(width*overlay.scale*(.41 if overlay.generated else 1)/2)*2)
    fade=min(.28,overlay.duration/3)
    animation=(f',fade=t=in:st=0:d={fade}:alpha=1,fade=t=out:st={overlay.duration-fade}:d={fade}:alpha=1' if overlay.generated else '')
    # Trim before shifting timestamps; skip leading frames for preview seeks.
    skip=max(0,-delay)
    g=(base+f';[1:v:0]format=rgba,scale={ow}:-2,setsar=1,colorchannelmixer=aa={overlay.opacity:.5f},fps={fps},trim=duration={overlay.duration:.6f}{animation},'
       f'trim=start={skip:.6f},setpts=PTS-STARTPTS+{max(0,delay):.6f}/TB[ov];'
       f'[v][ov]overlay=x=(W-w)*{overlay.x:.6f}:y=(H-h)*{overlay.y:.6f}:eof_action=pass:repeatlast=0:enable=\'between(t,{max(0,delay):.6f},{delay+overlay.duration:.6f})\'[final]')
    return args,g,'[final]'


def preview_args(path, meta, framing, start, playing=False, overlay=None, trim_start=0, width=270):
    args=['-hide_banner','-loglevel','error','-nostdin','-filter_complex_threads','2','-threads','2','-ss',f'{max(0,start-.000001):.6f}']
    if playing: args+=['-re']
    inputs,g,label=overlay_graph(graph(meta['index'],framing,width,width*16//9,PREVIEW_FPS if playing else None),overlay,width,width*16//9,30,start-trim_start)
    args+=['-protocol_whitelist','file','-i',str(Path(path).resolve()),*inputs,'-filter_complex',g,'-map',label,'-an','-sn','-dn']
    if not playing: args+=['-frames:v','1']
    return args+['-threads','2','-pix_fmt','rgb24','-f','rawvideo','pipe:1']


def export_args(path, meta, framing, start, end, output, fps=30, audio=False, overlay=None):
    if not (math.isfinite(start) and math.isfinite(end) and 0 <= start < end <= meta['duration']+.001 and end-start >= 1/(fps or 30)-1e-6):
        raise ValueError('Seleziona almeno un fotogramma alla frequenza di esportazione.')
    if fps not in (30,60): raise ValueError('FPS non validi.')
    inputs,g,label=overlay_graph(graph(meta['index'],framing,1080,1920,fps,end-start),overlay,1080,1920,fps,0)
    args=['-hide_banner','-loglevel','error','-nostdin','-n','-filter_complex_threads','2','-threads','2','-ss',f'{max(0,start-.000001):.6f}',
          '-protocol_whitelist','file','-i',str(Path(path).resolve()),*inputs,'-t',f'{end-start:.6f}','-filter_complex',g,'-map',label]
    args+=['-map','0:a:0?','-c:a','aac','-b:a','192k'] if audio else ['-an']
    return args+['-sn','-dn','-c:v','libx264','-preset','fast','-crf','19','-threads','4','-pix_fmt','yuv420p',
                 '-movflags','+faststart','-map_metadata','-1','-map_chapters','-1','-progress','pipe:1','-nostats',str(Path(output).resolve())]


def validate_export(path, m, *, duration=None, fps=None, audio=None):
    if ((m['width'],m['height'],m['codec']) != (1080,1920,'h264')
            or 'mp4' not in m['format'].split(',') or m['pixel_format'] != 'yuv420p'
            or Path(path).stat().st_size<=0):
        raise RuntimeError('Verifica esportazione fallita: atteso MP4 H.264 verticale.')
    if fps is not None and abs(m['fps']-fps) > .01:
        raise RuntimeError('Verifica esportazione fallita: FPS non corretti.')
    if duration is not None and abs(m['duration']-duration) > max(.08,2/(fps or 30)):
        raise RuntimeError('Verifica esportazione fallita: durata non corretta.')
    if audio is not None and (m['audio'] != audio or (audio and m['audio_codec']!='aac')):
        raise RuntimeError('Verifica esportazione fallita: audio non conforme.')
    return m


def verify_export(path, **expected):
    return validate_export(path,probe(path),**expected)
