"""Viewer controls are Qt widgets. They never enter the encoded picture."""
from PySide6.QtCore import Qt,Signal,QSize,QRectF,QPointF,QTimer
from PySide6.QtGui import QPainter,QColor,QPixmap,QPolygonF,QPen
from PySide6.QtWidgets import QWidget,QPushButton,QSizePolicy


class MediaButton(QPushButton):
    def __init__(self,parent,kind,size):
        super().__init__(parent)
        self.kind=kind
        self.setMouseTracking(True)
        self.setFixedSize(size,size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def mouseMoveEvent(self,event):
        self.parentWidget().show_controls()
        super().mouseMoveEvent(event)

    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.scale(self.width()/32,self.height()/32)
        p.setPen(QPen(QColor(255,255,255,115),.7))
        p.setBrush(QColor(12,13,16,215 if self.underMouse() else 166))
        p.drawEllipse(QRectF(1,1,30,30))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor('white'))
        def polygon(*xy):
            p.drawPolygon(QPolygonF([QPointF(x,y) for x,y in xy]))
        if self.kind=='play':
            polygon((12,8.5),(24,16),(12,23.5))
        elif self.kind=='pause':
            for x in (11,18):
                p.drawRoundedRect(QRectF(x,9,3.5,14),.8,.8)
        else:
            polygon((7,13),(11,13),(16,8.5),(16,23.5),(11,19),(7,19))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor('white'),1.7,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap))
            if self.kind=='sound':
                for r in (5,8):
                    p.drawArc(QRectF(15-r,16-r,2*r,2*r),-47*16,94*16)
            else:
                p.drawLine(20,14,24,18)
                p.drawLine(24,14,20,18)
        p.end()


class Preview(QWidget):
    moved=Signal(float,float)
    zoomed=Signal(int)
    toggle=Signal()
    soundChanged=Signal(bool)
    def __init__(self):
        super().__init__()
        self.image=None
        self.badge=None
        self.drag_pos=None
        self.playing=self.listen=self.has_audio=self.hover=False
        self.setMinimumSize(108,192)
        self.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Expanding)
        self.setMouseTracking(True)
        self.fade=QTimer(self)
        self.fade.setSingleShot(True)
        self.fade.setInterval(1600)
        self.fade.timeout.connect(self.hide_controls)
        self.play=MediaButton(self,'play',34)
        self.sound=MediaButton(self,'muted',34)
        self.play.clicked.connect(self.toggle.emit)
        self.sound.clicked.connect(self.toggle_sound)
        self.refresh()

    def rect_video(self):
        w=min(self.width(),self.height()*9/16)
        h=w*16/9
        return QRectF((self.width()-w)/2,(self.height()-h)/2,w,h)

    def sizeHint(self): return QSize(200,356)
    def minimumSizeHint(self): return QSize(108,192)
    def refresh(self):
        self.play.kind='pause' if self.playing else 'play'
        self.sound.kind='sound' if self.listen and self.has_audio else 'muted'
        self.play.setToolTip('Pausa' if self.playing else 'Riproduci')
        self.sound.setToolTip(('Disattiva' if self.listen else 'Attiva')+' audio anteprima' if self.has_audio else 'Video senza audio')
        for b in (self.play,self.sound):
            b.setAccessibleName(b.toolTip())
            b.setVisible(self.image is not None and self.hover and self.drag_pos is None)
            b.update()
        self.sound.setEnabled(self.has_audio)

    def toggle_sound(self):
        if self.has_audio:
            self.listen=not self.listen
            self.refresh()
            self.soundChanged.emit(self.listen)

    def resizeEvent(self,event):
        r=self.rect_video()
        self.play.move(round(r.left()+6),round(r.bottom()-41))
        self.sound.move(round(r.right()-40),round(r.bottom()-41))
    def show_controls(self):
        if not self.hover:
            self.hover=True
            self.refresh()
        self.fade.start()

    def hide_controls(self):
        self.hover=False
        self.refresh()

    def enterEvent(self,e): self.show_controls()
    def leaveEvent(self,e): self.hide_controls()
    def update_frame(self,image):
        first=self.image is None
        self.image=QPixmap.fromImage(image)
        if first:self.refresh()
        self.update()
    def set_badge(self,layer=None,scale=1,x=.5,y=.5,opacity=1):
        self.badge=(layer,scale,x,y,opacity) if layer is not None else None
        self.update()

    def reset(self):
        self.badge=None
        self.image=self.drag_pos=None
        self.refresh()
        self.update()
    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        r=self.rect_video()
        p.fillRect(r,QColor('#111113'))
        if self.image is not None:
            p.drawPixmap(r,self.image,QRectF(self.image.rect()))
            if self.badge:
                layer,scale,x,y,opacity=self.badge
                w=r.width()*440/1080*scale
                h=r.height()*640/1920*scale
                target=QRectF(r.x()+(r.width()-w)*x,r.y()+(r.height()-h)*y,w,h)
                p.setOpacity(opacity)
                p.setClipRect(r)
                p.drawPixmap(target,layer,QRectF(layer.rect()))
        else:
            p.setPen(QColor('#aaa'))
            p.drawText(r,Qt.AlignmentFlag.AlignCenter,'9:16')
        p.end()

    def mousePressEvent(self,event):
        if self.image is not None and self.rect_video().contains(event.position()) and event.button()==Qt.MouseButton.LeftButton:
            self.drag_pos=event.position()
            self.refresh()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
    def mouseMoveEvent(self,event):
        self.show_controls()
        if self.drag_pos is not None:
            pos=event.position()
            d=pos-self.drag_pos
            self.drag_pos=pos
            r=self.rect_video()
            self.moved.emit(d.x()/r.width(),d.y()/r.height())
    def mouseReleaseEvent(self,event):
        self.drag_pos=None
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.refresh()
    def wheelEvent(self,event):
        if self.image is not None and self.rect_video().contains(event.position()):
            self.zoomed.emit(1 if event.angleDelta().y()>0 else -1)
            event.accept()
        else:
            event.ignore()


