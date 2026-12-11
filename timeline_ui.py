"""Compact filmstrip with frame-snapped trim handles and overlay track."""
from PySide6.QtCore import Qt, Signal, QRectF, QSize
from PySide6.QtGui import QPainter,QColor,QPen
from PySide6.QtWidgets import QWidget,QSizePolicy

class Timeline(QWidget):
    changed=Signal(int,int,int); overlayMoved=Signal(float); zoomChanged=Signal(int); togglePlayback=Signal()
    def __init__(self):
        super().__init__(); self.idx=None; self.a=0; self.b=0; self.p=0; self.drag=None; self.thumb_key=None; self.thumbs=[]; self.zoom=1; self.left=0.; self.overlay=None; self.undo=[]; self.redo=[]
        self.setMinimumHeight(78); self.setMaximumHeight(96); self.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed); self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setToolTip('Trascina i bordi gialli per tagliare. Frecce: un frame; Maiusc: 10. Rotella: zoom. I/O: taglio al cursore.')
    def reset(self,idx,a=0,b=None,p=0):
        self.idx=idx; self.a,self.b=idx.bounds(a,idx.count if b is None else b); self.p=min(idx.count-1,p); self.zoom=1; self.left=0; self.thumb_key=None; self.thumbs=[]; self.undo=[]; self.redo=[]; self.update()
    def sizeHint(self): return QSize(340,84)
    def span(self): return self.idx.end/self.zoom if self.idx else 1
    def px(self,t): return 8+(t-self.left)/self.span()*max(1,self.width()-16)
    def time(self,x): return self.left+(x-8)/max(1,self.width()-16)*self.span()
    def emit_change(self): self.changed.emit(self.a,self.b,self.p); self.update()
    def snapshot(self): return self.a,self.b,self.p
    def checkpoint(self): self.undo.append(self.snapshot()); self.redo.clear()
    def restore(self,redo=False):
        source,dest=(self.redo,self.undo) if redo else (self.undo,self.redo)
        if source: dest.append(self.snapshot()); self.a,self.b,self.p=source.pop(); self.emit_change()
    def set_play(self,p): self.p=max(0,min(self.idx.count-1,p)); self.update()
    def step(self,delta):
        if not self.idx:return
        self.set_play(self.p+delta); t=self.idx.time(self.p)
        if t<self.left or t>self.left+self.span(): self.left=max(0,min(self.idx.end-self.span(),t-self.span()/2))
        self.emit_change()
    def set_zoom(self,z):
        if not self.idx:return
        self.zoom=max(1,min(1000,int(z))); self.left=max(0,min(self.idx.end-self.span(),self.idx.time(self.p)-self.span()/2)); self.zoomChanged.emit(self.zoom); self.update()
    def mark(self,which):
        if not self.idx:return
        self.checkpoint()
        if which=='in': self.a=min(self.p,self.b-1)
        else: self.b=max(self.a+1,self.p+1)
        self.emit_change()
    def paintEvent(self,event):
        q=QPainter(self); q.setRenderHint(QPainter.RenderHint.Antialiasing); q.fillRect(self.rect(),QColor('#232327')); q.setPen(QColor('#b0b0ba'))
        if not self.idx: q.drawText(self.rect(),Qt.AlignmentFlag.AlignCenter,'Timeline · importa un video'); return
        q.setClipRect(8,0,max(1,self.width()-16),self.height()); span=self.span()
        for i in range(5):
            t=self.left+span*i/4; x=self.px(t); q.drawText(int(x)+2,12,f'{t:.2f}s')
        q.fillRect(QRectF(8,18,self.width()-16,37),QColor('#39414b'))
        if self.thumbs:
            for i,img in enumerate(self.thumbs):
                x=self.px(self.left+i*span/len(self.thumbs)); w=self.px(self.left+(i+1)*span/len(self.thumbs))-x
                if img and not img.isNull() and x+w>=8 and x<=self.width(): q.drawImage(QRectF(x,18,w,37),img)
        xa,xb=self.px(self.idx.time(self.a)),self.px(self.idx.time(self.b)); q.fillRect(QRectF(8,18,max(0,xa-8),37),QColor(0,0,0,165)); q.fillRect(QRectF(xb,18,max(0,self.width()-8-xb),37),QColor(0,0,0,165)); q.setPen(QPen(QColor('#ffd000'),2)); q.drawRect(QRectF(xa,18,xb-xa,37))
        for x in (xa,xb): q.fillRect(QRectF(x-3,18,6,37),QColor('#ffd000'))
        if self.overlay:
            st,dur=self.overlay; x=self.px(self.idx.time(self.a)+st); end=self.px(min(self.idx.time(self.b),self.idx.time(self.a)+st+dur)); q.fillRect(QRectF(x,60,max(0,end-x),17),QColor('#b73348')); q.setPen(QColor('white')); q.drawText(QRectF(x+3,60,max(0,end-x-3),17),Qt.AlignmentFlag.AlignVCenter,'Overlay')
        x=self.px(self.idx.time(self.p)); q.setPen(QPen(QColor('white'),1)); q.drawLine(int(x),15,int(x),self.height()-2)
    def mousePressEvent(self,e):
        if not self.idx:return
        self.setFocus(); x=e.position().x(); y=e.position().y(); a,b=self.px(self.idx.time(self.a)),self.px(self.idx.time(self.b))
        if y>=58 and self.overlay: self.drag='overlay'; self.overlay_delta=self.time(x)-self.idx.time(self.a)-self.overlay[0]
        elif abs(x-a)<=9 or abs(x-b)<=9: self.drag='a' if abs(x-a)<=abs(x-b) else 'b'; self.checkpoint()
        else: self.drag='p'
        self.mouseMoveEvent(e)
    def mouseMoveEvent(self,e):
        if not self.drag or not self.idx:return
        t=self.time(e.position().x()); i=self.idx.nearest(t)
        if self.drag=='a': self.a=min(max(0,i),self.b-1); self.p=self.a
        elif self.drag=='b': self.b=max(self.a+1,min(self.idx.count,i)); self.p=self.b-1
        elif self.drag=='overlay': self.overlayMoved.emit(max(0,min(self.idx.time(self.b)-self.idx.time(self.a)-.01,t-self.idx.time(self.a)-self.overlay_delta))); return
        else: self.set_play(i)
        self.emit_change()
    def mouseReleaseEvent(self,e): self.drag=None
    def wheelEvent(self,e): self.set_zoom(self.zoom*2 if e.angleDelta().y()>0 else max(1,self.zoom//2)); e.accept()
    def keyPressEvent(self,e):
        k=e.key(); m=e.modifiers(); shift=bool(m&Qt.KeyboardModifier.ShiftModifier); mod=bool(m&(Qt.KeyboardModifier.ControlModifier|Qt.KeyboardModifier.MetaModifier))
        if k in (Qt.Key.Key_Left,Qt.Key.Key_Right): self.step((1 if k==Qt.Key.Key_Right else -1)*(10 if shift else 1))
        elif k==Qt.Key.Key_Space: self.togglePlayback.emit()
        elif k==Qt.Key.Key_I: self.mark('in')
        elif k==Qt.Key.Key_O: self.mark('out')
        elif k==Qt.Key.Key_Z and mod: self.restore(shift)
        else: super().keyPressEvent(e)
