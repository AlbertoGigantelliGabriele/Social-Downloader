"""Download engine: no GUI dependencies; yt-dlp runs in a separate process."""
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
import fcntl

ID = re.compile(r'[A-Za-z0-9_-]{11}\Z')


def canonical_url(value):
    p = urlsplit(value.strip())
    if p.scheme not in ('http', 'https') or p.username or p.password or p.port:
        raise ValueError('Inserisci un link HTTPS valido.')
    host = p.hostname
    if host in ('instagram.com', 'www.instagram.com', 'm.instagram.com'):
        m = re.fullmatch(r'/(?:(?!share/)[A-Za-z0-9_.]+/)?(reel|reels|p|tv)/([A-Za-z0-9_-]+)/?', p.path)
        if m:
            kind = 'reel' if m[1] == 'reels' else m[1]
            return f'https://www.instagram.com/{kind}/{m[2]}/'
        # Instagram share links resolve inside the official extractor.
        m = re.fullmatch(r'/share/(?:reel/|p/)?([A-Za-z0-9_-]+)/?', p.path)
        if m: return 'https://www.instagram.com' + p.path.rstrip('/') + '/'
    elif host in ('tiktok.com', 'www.tiktok.com', 'm.tiktok.com'):
        m = re.fullmatch(r'/(@[A-Za-z0-9_.-]+/video/[0-9]+|v/[0-9]+(?:\.html)?|t/[A-Za-z0-9_-]+)/?', p.path)
        if m: return 'https://www.tiktok.com/' + m[1]
    elif host in ('vm.tiktok.com', 'vt.tiktok.com'):
        if re.fullmatch(r'/[A-Za-z0-9_-]+/?', p.path):
            return 'https://' + host + p.path.rstrip('/') + '/'
    elif host == 'youtu.be' or host in ('youtube.com', 'www.youtube.com', 'm.youtube.com'):
        vid = ''
        if host == 'youtu.be': vid = p.path.strip('/')
        elif p.path == '/watch': vid = parse_qs(p.query).get('v', [''])[0]
        elif re.fullmatch(r'/(shorts|live|embed)/[^/]+/?', p.path): vid = p.path.strip('/').split('/')[1]
        if ID.fullmatch(vid): return 'https://www.youtube.com/watch?v=' + vid
    raise ValueError('Serve il link di un singolo video YouTube, Instagram o TikTok.')


def platform_name(url):
    host = urlsplit(canonical_url(url)).hostname
    if host.endswith('instagram.com'): return 'Instagram'
    if host.endswith('tiktok.com'): return 'TikTok'
    return 'YouTube'


def binary(name):
    for folder in ('/opt/homebrew/bin', '/usr/local/bin'):
        p = Path(folder) / name
        if p.is_file() and os.access(p, os.X_OK):
            return str(p)
    return shutil.which(name)


def dependencies():
    tools = {name: binary(name) for name in ('ffmpeg', 'ffprobe', 'deno')}
    missing = [k for k, v in tools.items() if not v]
    if missing:
        raise RuntimeError('Dipendenze mancanti: ' + ', '.join(missing) + '. Esegui brew install ffmpeg deno.')
    return tools


def format_selector(height, mode, social=False):
    cap = f'[height<={height}]' if height else ''
    if mode == 'mp4':
        base = f'bv{cap}[vcodec~="^(avc1|h264)"][acodec=none]+ba[acodec~="^(mp4a|aac)"]/b{cap}[vcodec~="^(avc1|h264)"][acodec~="^(mp4a|aac)"]'
        return base + (f'/b{cap}[ext=mp4]' if social else '')
    if mode == 'm4a':
        return 'ba[ext=m4a][acodec~="^(mp4a|aac)"]' + ('/ba/b' if social else '')
    if mode != 'mkv':
        raise ValueError('Formato non valido')
    return f'bv*{cap}+ba/b{cap}'


class AuthenticationRequired(RuntimeError):
    pass


def login_required(message):
    s = str(message).lower()
    return any(x in s for x in ('requiring login', 'login required', 'log in to', 'sign in to', 'requires login', 'requires authentication'))


def safari_permission_error(message):
    s = str(message).lower()
    return ('operation not permitted' in s or 'permission denied' in s) and ('cookies' in s or 'safari' in s)


def cookie_args(url, safari=False):
    if safari:
        if platform_name(url) not in ('TikTok', 'Instagram'):
            raise ValueError('Sessione Safari disponibile solo per Instagram e TikTok.')
        return ['--cookies-from-browser', 'safari']
    return []


def command(url, height, mode, stage, tools, safari=False):
    social = platform_name(url) != 'YouTube'
    worker = [sys.executable] if getattr(sys, 'frozen', False) else [sys.executable, str(Path(__file__).with_name('main.py'))]
    return worker + ['--worker', '--ignore-config', '--no-plugin-dirs', '--no-remote-components',
        '--no-playlist', '--abort-on-error', '--no-simulate', '--no-overwrites', '--continue', '--part', '--no-mtime',
        '--color', 'never', '--newline', '--progress', '--progress-delta', '0.5',
        '--socket-timeout', '20', '--retries', '4', '--fragment-retries', '6',
        '--extractor-retries', '2', '--file-access-retries', '2',
        '--retry-sleep', 'http:exp=1:12', '--retry-sleep', 'fragment:exp=1:12',
        '--abort-on-unavailable-fragments', '--concurrent-fragments', '2',
        '--ffmpeg-location', str(Path(tools['ffmpeg']).parent), '--no-js-runtimes',
        '--js-runtimes', 'deno:' + tools['deno'], '--format', format_selector(height, mode, social),
        '--match-filter', '!is_live', *(['--extract-audio', '--audio-format', 'm4a'] if mode == 'm4a' and social else [] if mode == 'm4a' else ['--merge-output-format', mode, '--remux-video', mode]),
        '--output', str(stage / '%(title).120B [%(id)s].%(ext)s'),
        '--print', 'before_dl:__TITLE__%(title)j',
        '--print', 'after_move:__FILE__%(filepath)j',
        '--progress-template', 'download:__P__%(progress._percent_str)s|%(progress._speed_str)s|%(progress._eta_str)s|%(progress.downloaded_bytes)s|%(progress.total_bytes)s|%(progress.total_bytes_estimate)s',
        '--progress-template', 'postprocess:__POST__', *cookie_args(url, safari), '--', url]


def error_kind(message):
    s = message.lower()
    if safari_permission_error(s):
        return False, 'Safari: accesso ai cookie negato da macOS. Autorizza solo se lo desideri.'
    if login_required(s):
        return False, 'La piattaforma richiede il login.'
    if any(x in s for x in ('no space left', 'disk full', 'errno 28')):
        return False, 'Spazio su disco insufficiente.'
    if any(x in s for x in ('private video', 'video unavailable', 'not available', 'sign in', 'requiring login', 'age-restricted', 'copyright', 'members-only', 'login required', 'log in', 'private account', 'requested format is not available', 'http error 403', 'http error 429')):
        return False, 'Video non accessibile, formato non disponibile o limite della piattaforma. Consulta il log.'
    if any(x in s for x in ('unable to extract webpage video data', 'unable to extract universal data', 'unable to extract video data', 'unable to extract webpage data')):
        return False, 'La piattaforma non ha restituito i dati del video. Consulta il log.'
    if any(x in s for x in ('timed out', 'timeout', 'connection', 'temporary failure', 'network', 'http error 5', 'incomplete read', 'remote end closed', 'name resolution', 'fragment')):
        return True, 'Errore temporaneo di rete o download.'
    return False, 'Download non riuscito. Consulta il log per i dettagli.'


def verify(path, ffprobe, mode):
    p = subprocess.run([ffprobe, '-v', 'error', '-show_streams', '-show_format', '-of', 'json', str(path)], capture_output=True, text=True, timeout=30, check=True)
    data = json.loads(p.stdout)
    streams = data.get('streams', [])
    video = next((s for s in streams if s.get('codec_type') == 'video'), None)
    audio = next((s for s in streams if s.get('codec_type') == 'audio'), None)
    if mode == 'm4a':
        if not audio or video or audio.get('codec_name') != 'aac' or path.stat().st_size == 0:
            raise RuntimeError('Verifica fallita: audio AAC non valido.')
        return f"AAC · {path.stat().st_size / 1048576:.1f} MB"
    if not video or not audio or path.stat().st_size == 0:
        raise RuntimeError('Verifica fallita: traccia video o audio mancante.')
    if mode == 'mp4' and (video.get('codec_name') != 'h264' or audio.get('codec_name') != 'aac'):
        raise RuntimeError('Il file non rispetta il profilo MP4 H.264/AAC.')
    return f"{video.get('width', '?')} × {video.get('height', '?')} · {video.get('codec_name', '?')} · {path.stat().st_size / 1048576:.1f} MB"


def publish(src, dest):
    # Hard link is atomic and never overwrites; staging is on the same filesystem.
    for i in range(10000):
        target = dest / (src.name if i == 0 else f'{src.stem} ({i}){src.suffix}')
        try:
            os.link(src, target)
        except FileExistsError:
            continue
        src.unlink()
        return target
    raise RuntimeError('Troppi file con lo stesso nome.')


class DownloadJob:
    def __init__(self, url, height, mode, destination, notify, log, safari=False):
        self.url = canonical_url(url)
        self.safari = bool(safari)
        cookie_args(self.url, self.safari)
        self.height, self.mode = height, mode
        self.dest = Path(destination).expanduser().resolve()
        self.notify, self.log = notify, log
        self.stop = threading.Event()
        self.process = None
        self.lock = threading.Lock()

    def cancel(self):
        self.stop.set()
        with self.lock:
            p = self.process
            if p and p.poll() is None:
                try:
                    os.killpg(p.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
                def force():
                    # Kill only the same active process group.
                    with self.lock:
                        if self.process is p and p.poll() is None:
                            try: os.killpg(p.pid, signal.SIGKILL)
                            except ProcessLookupError: pass
                timer = threading.Timer(3, force)
                timer.daemon = True
                timer.start()

    def run(self):
        tools = dependencies()
        self.dest.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(self.dest).free < 512 * 1024**2:
            raise RuntimeError('Meno di 512 MB liberi nella cartella di destinazione.')
        key = hashlib.sha256(f'{self.url}|{self.height}|{self.mode}'.encode()).hexdigest()[:20]
        stage = self.dest / '.ytd-partial' / key
        stage.mkdir(parents=True, exist_ok=True)
        with (stage / '.lock').open('a') as lockfile:
            try:
                fcntl.flock(lockfile, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise RuntimeError('Questo download è già in esecuzione.') from None
            return self._run(stage, tools)

    def _run(self, stage, tools):
        for attempt in range(3):
            if self.stop.is_set(): return None
            self.notify('status', f'Preparazione · tentativo {attempt + 1}/3')
            lines, final = [], None
            with self.lock:
                if self.stop.is_set(): return None
                self.process = p = subprocess.Popen(command(self.url, self.height, self.mode, stage, tools, self.safari),
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace',
                    bufsize=1, start_new_session=True, env={**os.environ, 'PYTHONUNBUFFERED': '1'})
            try:
                with p.stdout:
                    for raw in p.stdout:
                        line = raw.strip()
                        if line.startswith('__P__'):
                            self.notify('progress', line[5:])
                            if shutil.disk_usage(stage).free < 128 * 1024**2:
                                self.cancel()
                                raise RuntimeError('Spazio insufficiente; download interrotto.')
                        elif line.startswith('__TITLE__'):
                            self.notify('title', json.loads(line[9:]))
                        elif line.startswith('__FILE__'):
                            final = Path(json.loads(line[8:])).resolve()
                        elif line.startswith('__POST__'):
                            self.notify('status', 'Unione e preparazione delle tracce…')
                        else:
                            lines.append(line)
                            lines = lines[-80:]
                            self.log(line)
                code = p.wait()
            finally:
                if p.poll() is None:
                    self.cancel()
                    try: p.wait(timeout=4)
                    except subprocess.TimeoutExpired:
                        try: os.killpg(p.pid, signal.SIGKILL)
                        except ProcessLookupError: pass
                        p.wait()
                with self.lock: self.process = None
            if self.stop.is_set(): return None
            # Only an explicit after_move marker in our own staging directory can
            # be recovered after a nonzero extractor exit. Never guess a partial file.
            if final and final.parent == stage.resolve() and final.is_file():
                self.notify('status', 'Verifica del file finale…')
                try:
                    details = verify(final, tools['ffprobe'], self.mode)
                    if code != 0:
                        # Structural probing alone cannot prove a failed transfer complete.
                        # Preserve the file for diagnosis; don't declare success on nonzero exit.
                        self.log(f'Final file exists but extractor exited {code}; not publishing automatically')
                    else:
                        if self.stop.is_set(): return None
                        target = publish(final, self.dest)
                        self.log('Final file verified and published')
                        return str(target), details
                except Exception as e:
                    self.log(f'Final verification/publish failed: {e}')
                    if code == 0: raise
            elif code == 0:
                raise RuntimeError('Nessun file finale prodotto (diretta o video non disponibile).')
            error = '\n'.join(lines)
            if login_required(error):
                raise AuthenticationRequired('Sessione Safari non accettata: controlla il login nel browser.' if self.safari else 'La piattaforma richiede il login.')
            retry, message = error_kind(error)
            if not retry or attempt == 2:
                raise RuntimeError(message)
            delay = 4 * (2 ** attempt)
            self.notify('status', f'Connessione instabile. Nuovo tentativo tra {delay} s…')
            if self.stop.wait(delay): return None
