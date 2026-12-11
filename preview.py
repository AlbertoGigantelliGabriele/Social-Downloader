"""Metadata and quality selection, independent of Qt."""
import json, subprocess, sys, urllib.request
from pathlib import Path
from urllib.parse import urlsplit
from engine import canonical_url, dependencies, platform_name, cookie_args, login_required, safari_permission_error, AuthenticationRequired

class UnsupportedVideo(RuntimeError):
    """A positively identified unsupported content type, not a transient failure."""


def analyze(url, safari=False):
    url = canonical_url(url)
    tools = dependencies()
    worker = [sys.executable] if getattr(sys, 'frozen', False) else [sys.executable, str(Path(__file__).with_name('main.py'))]
    cmd = worker + ['--worker','--ignore-config','--no-plugin-dirs','--no-remote-components','--no-playlist','--skip-download','--dump-single-json','--socket-timeout','12','--retries','1','--extractor-retries','1','--no-js-runtimes','--js-runtimes','deno:'+tools['deno'],*cookie_args(url,safari),'--',url]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=55)
    if p.returncode:
        error=(p.stderr or 'Analisi non riuscita').strip()[-1000:]
        if login_required(error):
            raise AuthenticationRequired('Sessione Safari non accettata: controlla il login nel browser.' if safari else error)
        if safari_permission_error(error):
            raise RuntimeError('Safari: accesso ai cookie negato da macOS. Autorizza Social Downloader solo se lo desideri.')
        raise RuntimeError(error)
    data = json.loads(p.stdout)
    if data.get('_type') in ('playlist','multi_video') or data.get('entries') is not None:
        raise UnsupportedVideo('Sono supportati solo post con un singolo video.')
    if data.get('is_live'): raise UnsupportedVideo('Le dirette in corso non sono supportate.')
    return data

def choices(data, mode, social=False):
    fs = [f for f in (data.get('formats') or [data]) if not f.get('has_drm')]
    def combined(f):
        return social and f.get('ext') == 'mp4' and f.get('vcodec') != 'none' and f.get('acodec') != 'none'
    def video_ok(f):
        return (f.get('vcodec') or '').startswith(('avc1','h264')) or combined(f)
    def audio_ok(f):
        c=f.get('acodec') or 'none'
        return c!='none' and (mode=='mkv' or c.startswith(('mp4a','aac')))
    def size(f): return f.get('filesize') or f.get('filesize_approx')
    audios=[f for f in fs if audio_ok(f) and f.get('vcodec')=='none']
    if mode=='m4a':
        candidates=[f for f in audios if f.get('ext')=='m4a']
        if not candidates and social:
            candidates = [f for f in fs if audio_ok(f) or combined(f) or (f.get('acodec') not in ('none', None))]
        if not candidates: return []
        best=candidates[-1]; return [(0,'Audio AAC',size(best) if best.get('vcodec')=='none' and best.get('ext')=='m4a' else None)]
    result=[]
    for h in sorted({f.get('height') for f in fs if isinstance(f.get('height'),int) and (f.get('vcodec') not in ('none', None) or combined(f))}, reverse=True):
        video = [f for f in fs if f.get('height')==h and (f.get('vcodec') not in ('none', None) or combined(f)) and (mode=='mkv' or video_ok(f)) and (audio_ok(f) or audios or combined(f))]
        if not video: continue
        fps = max((f.get('fps') or 0) for f in video)
        best=video[-1]; estimate=size(best)
        if not audio_ok(best) and not combined(best):
            a=size(audios[-1]) if audios else None
            estimate=estimate+a if estimate and a else None
        result.append((h, f'{h}p'+(f' · fino a {fps:g} fps' if fps else ''), estimate))
    if not result and social and any(combined(f) and not f.get('height') for f in fs):
        return [(0,'Massima disponibile',None)]
    return result

def direct_tiktok_allowed(url, failed_url, blocked=False):
    """Only retry explicit single-video URLs after preview failure; never an invalid or stale URL."""
    if blocked or not failed_url:
        return False
    try:
        u=canonical_url(url)
    except ValueError:
        return False
    if u != failed_url or platform_name(u) != 'TikTok':
        return False
    path=urlsplit(u).path
    return path.startswith('/@') and '/video/' in path or path.startswith('/v/')


def thumbnail(data, platform='YouTube'):
    url = data.get('thumbnail') or ''
    def safe(u):
        p=urlsplit(u)
        domains={'YouTube':('ytimg.com',), 'Instagram':('cdninstagram.com','fbcdn.net'), 'TikTok':('tiktokcdn.com','tiktokcdn-us.com','tiktokcdn-eu.com','tiktokcdn-us.net','tiktok.com','byteoversea.com','ibytedtos.com')}
        return p.scheme=='https' and p.hostname is not None and any(p.hostname==d or p.hostname.endswith('.'+d) for d in domains.get(platform,())) and not p.username and not p.password and not p.port
    try:
        if not safe(url): return b''
    except ValueError: return b''
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*args,**kwargs): return None
    try:
        with urllib.request.build_opener(NoRedirect()).open(url, timeout=6) as res:
            raw=res.read(2_000_001)
            return raw if len(raw)<=2_000_000 else b''
    except Exception: return b''
