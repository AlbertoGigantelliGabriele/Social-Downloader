"""One Qt transport for the source audio and video. FFmpeg still owns export."""
from pathlib import Path
from PySide6.QtCore import Qt, QUrl, QTimer, QRectF
from PySide6.QtGui import QImage, QPainter
from PySide6.QtMultimedia import QMediaPlayer, QVideoSink, QAudioOutput, QMediaDevices
from PIL import Image, ImageFilter

def compose(image, f):
    """Small playback view matching the fit, crop and pan of video_edit.graph."""
    w,h=270,480
    canvas=QImage(w,h,QImage.Format.Format_RGB32)
    scale=min(w/image.width(),h/image.height())*f.zoom
    fw,fh=image.width()*scale,image.height()*scale
    if fw<w-.01 or fh<h-.01:
        # Blur only a small copy. Avoid full-resolution CPU filters on each frame.
        thumb=image.scaled(135,240,Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                           Qt.TransformationMode.FastTransformation)
        thumb=thumb.copy((thumb.width()-135)//2,(thumb.height()-240)//2,135,240)
        thumb=thumb.convertToFormat(QImage.Format.Format_RGBA8888)
        small=Image.frombytes('RGBA',(135,240),bytes(thumb.constBits()))
        if f.blur: small=small.filter(ImageFilter.GaussianBlur(f.blur/8))
        if f.dark:
            table=[max(0,k-round(f.dark*255)) for k in range(256)]
            small=small.point(table*3+list(range(256)))
        raw=small.tobytes()
        bg=QImage(raw,135,240,540,QImage.Format.Format_RGBA8888)
    else:
        bg=None
    painter=QPainter(canvas)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    if bg is not None:painter.drawImage(canvas.rect(),bg)
    painter.drawImage(QRectF((w-fw)/2+abs(w-fw)*f.x/2,
                              (h-fh)/2+abs(h-fh)*f.y/2,fw,fh),image)
    painter.end()
    return canvas


class Playback:
    def __init__(self,owner):
        self.owner=owner
        self.player=QMediaPlayer(owner)
        self.sink=QVideoSink(owner)
        self.player.setVideoSink(self.sink)
        self.output=None
        self.running=False
        self.waiting=False
        self.last_time=None
        self.external=None
        self.extra_sink=None
        self.extra_image=None
        self.extra_started=False
        self.player.mediaStatusChanged.connect(self.status)
        self.player.errorOccurred.connect(self.error)
        self.sink.videoFrameChanged.connect(self.render)
        self.clock=QTimer(owner)
        self.clock.setInterval(12)
        self.clock.setTimerType(Qt.TimerType.PreciseTimer)
        self.clock.timeout.connect(self.check_end)

    def set_listen(self,on):
        if self.owner.preview.has_audio and self.output is None and not QMediaDevices.defaultAudioOutput().isNull():
            self.output=QAudioOutput(self.owner)
            self.player.setAudioOutput(self.output)
        if self.output is not None:
            self.output.setMuted(not on)

    def start(self,t):
        e=self.owner
        self.start_time=t
        self.end_time=e.end.value()
        self.last_time=None
        self.cut=e.capture()
        self.extra_image=None
        self.extra_started=False
        if self.cut.mode==2:
            path=Path(self.cut.external)
            if not path.is_file():
                raise ValueError('File overlay mancante')
            if path.suffix.lower() in ('.png','.jpg','.jpeg','.webp'):
                self.extra_image=QImage(str(path))
            else:
                if self.external is None:
                    self.external=QMediaPlayer(e)
                    self.extra_sink=QVideoSink(e)
                    self.external.setVideoSink(self.extra_sink)
                self.external.setSource(QUrl.fromLocalFile(str(path.resolve())))
        self.set_listen(e.preview.listen and e.preview.has_audio)
        url=QUrl.fromLocalFile(e.source)
        # Replacing a paused source emits LoadedMedia for the old video first.
        # Release it before arming the next playback request.
        if self.player.source()!=url:
            self.player.stop()
            self.player.setSource(QUrl())
        self.running=True
        self.waiting=True
        if self.player.source()!=url or self.player.mediaStatus() in (
                QMediaPlayer.MediaStatus.InvalidMedia,QMediaPlayer.MediaStatus.NoMedia):
            if self.player.source()==url:self.player.setSource(QUrl())
            self.player.setSource(url)
        elif self.player.mediaStatus()!=QMediaPlayer.MediaStatus.LoadingMedia:
            self.begin()

    def status(self,status):
        if not self.running:return
        if status==QMediaPlayer.MediaStatus.LoadedMedia and self.waiting:
            self.begin()
        elif status==QMediaPlayer.MediaStatus.EndOfMedia and not self.waiting:
            self.finish()

    def begin(self):
        if not self.running or not self.waiting:return
        self.waiting=False
        # The only seek on the source transport. Never jump audio to catch up
        # with UI frames, including when muting/unmuting or moving the badge.
        self.player.setPosition(round(self.start_time*1000))
        self.player.play()
        self.clock.start()

    def check_end(self):
        if self.running and self.player.position()>=round(self.end_time*1000):
            self.finish()

    def render(self,frame):
        if not self.running or self.waiting or not frame.isValid():return
        t=frame.startTime()/1e6 if frame.startTime()>=0 else self.player.position()/1000
        if t<self.start_time-.002 or t>=self.end_time-1e-6:return
        if self.last_time is not None and t-self.last_time<.032:return
        self.last_time=t
        src=frame.toImage()
        if src.isNull():return
        e=self.owner
        if not e.frame_index:return
        image=compose(src,e.framing())
        if self.cut.mode==2:self.paint_external(image,t)
        e.preview.update_frame(image)
        i=min(e.timeline.b-1,max(e.timeline.a,e.frame_index.nearest(t)))
        e.seek.setValue(i);e.timeline.set_play(i);e.update_clock()
        e.draw_follow(t)

    def paint_external(self,image,t):
        c=self.cut
        start,duration=c.timing()
        pos=t-c.start-start
        if not 0<=pos<duration:
            if self.extra_started:self.external.pause()
            return
        layer=self.extra_image
        if layer is None:
            if not self.extra_started:
                self.extra_started=True
                self.external.setPosition(round(1000*pos))
                self.external.play()
            if self.external.mediaStatus()==QMediaPlayer.MediaStatus.EndOfMedia:return
            frame=self.extra_sink.videoFrame()
            if not frame.isValid():return
            layer=frame.toImage()
        if layer.isNull():return
        v=c.values
        w=image.width()*v['scale']/100; h=w*layer.height()/layer.width()
        p=QPainter(image)
        p.setOpacity(v['opacity']/100)
        p.drawImage(QRectF((image.width()-w)*v['x']/100,(image.height()-h)*v['y']/100,w,h),layer)
        p.end()

    def stop(self):
        self.running=self.waiting=False
        self.clock.stop()
        if self.player.playbackState()==QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
        if self.external is not None:self.external.stop()

    def finish(self):
        e=self.owner
        self.stop()
        e.show_transport(False)
        if e.frame_index and not e.stopped:
            e.seek.setValue(e.timeline.b-1)
            e.timeline.set_play(e.timeline.b-1)
            e.update_clock()
            e.timer.start()

    def error(self,*_):
        if not self.running:return
        self.stop()
        self.owner.show_transport(False)
        self.owner.info.setText('Riproduzione non disponibile · '+self.player.errorString())

    def close(self):
        self.stop()
        self.player.stop()
        self.player.setSource(QUrl())
