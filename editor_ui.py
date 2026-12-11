"""PySide6 vertical editor. Only local files and local FFmpeg processes."""
from pathlib import Path
import shutil
import tempfile
import logging
from timeline_model import FrameIndex
from timeline_ui import Timeline
from overlay import Overlay,creator_image
from PySide6.QtCore import Qt, QProcess, QTimer, QSize, QSettings, QRectF, Signal
from PySide6.QtGui import QImage, QPixmap, QPainter, QColor
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QGridLayout,QLabel,QPushButton,QComboBox,
    QSlider,QDoubleSpinBox,QCheckBox,QFileDialog,QMessageBox,QProgressBar,QScrollArea,QSizePolicy,QFrame,QLineEdit,QTabWidget,QDialog,QDialogButtonBox)
from engine import publish
from video_edit import Framing,probe_args,parse_probe,tool,preview_args,export_args,validate_export,frame_index_args

PW,PH=270,480
FRAME_BYTES=PW*PH*3

def button(text,callback):
    b=QPushButton(text); b.clicked.connect(callback); return b

def text(value, muted=False):
    l=QLabel(value); l.setTextFormat(Qt.TextFormat.PlainText); l.setWordWrap(True)
    if muted: l.setObjectName('muted')
    return l

def stamp(sec):
    ms=max(0,round(sec*1000)); return f'{ms//60000:02d}:{ms//1000%60:02d}.{ms%1000:03d}'

class ResponsiveBar(QWidget):
    """One row on wide windows; wrap the selection summary on narrow windows."""
    def __init__(self, transport, selection, zoom):
        super().__init__(); self.parts=(transport,selection,zoom); self.mode=None
        self.bar=QGridLayout(self); self.bar.setContentsMargins(0,0,0,0); self.bar.setSpacing(4)
        self.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred); self.reflow(0)
    def minimumSizeHint(self): return QSize(0,super().minimumSizeHint().height())
    def reflow(self,width):
        t,s,z=self.parts; widths=[max(w.minimumSizeHint().width(),w.sizeHint().width()) for w in self.parts]
        mode=2 if width>=sum(widths)+16 else 1 if width>=widths[0]+widths[2]+8 else 0
        if mode==self.mode:return
        self.mode=mode
        for w in self.parts:self.bar.removeWidget(w)
        for col in range(3):self.bar.setColumnStretch(col,0)
        if mode==2:
            self.bar.addWidget(t,0,0); self.bar.addWidget(s,0,1); self.bar.addWidget(z,0,2); self.bar.setColumnStretch(1,1)
        elif mode==1:
            self.bar.addWidget(t,0,0); self.bar.addWidget(z,0,1); self.bar.addWidget(s,1,0,1,2); self.bar.setColumnStretch(0,1)
        else:
            self.bar.addWidget(t,0,0); self.bar.addWidget(z,1,0); self.bar.addWidget(s,2,0); self.bar.setColumnStretch(0,1)
        self.updateGeometry()
    def resizeEvent(self,event):
        super().resizeEvent(event); self.reflow(self.width())

class Preview(QWidget):
    """Paint the actual 9:16 canvas; no stretched placeholder or pixmap size hint."""
    moved=Signal(float,float)
    def __init__(self):
        super().__init__(); self.image=None; self.drag_pos=None; self.overlay_active=False; self.setMinimumSize(90,160)
        self.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Expanding)
    def sizeHint(self): return QSize(108,192)
    def minimumSizeHint(self): return QSize(90,160)
    def update_frame(self,image): self.image=QPixmap.fromImage(image); self.update()
    def reset(self): self.image=None; self.update()
    def paintEvent(self,event):
        p=QPainter(self); p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w=min(self.width(),self.height()*9/16); h=w*16/9; r=QRectF((self.width()-w)/2,(self.height()-h)/2,w,h)
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor('#111113')); p.drawRoundedRect(r,6,6)
        if self.image is not None: p.drawPixmap(r,self.image,QRectF(self.image.rect()))
        else: p.setPen(QColor('#aaa')); p.drawText(r,Qt.AlignmentFlag.AlignCenter,'9:16')
    def mousePressEvent(self,event):
        if self.overlay_active and self.image is not None and event.button()==Qt.MouseButton.LeftButton:
            self.drag_pos=event.position(); self.setCursor(Qt.CursorShape.ClosedHandCursor)
    def mouseMoveEvent(self,event):
        if self.drag_pos is not None:
            p=event.position(); delta=p-self.drag_pos; self.drag_pos=p
            w=min(self.width(),self.height()*9/16); h=w*16/9
            if w>0 and h>0:self.moved.emit(delta.x()/w,delta.y()/h)
    def mouseReleaseEvent(self,event):
        self.drag_pos=None; self.setCursor(Qt.CursorShape.OpenHandCursor if self.overlay_active else Qt.CursorShape.ArrowCursor)

class VideoEditor(QWidget):
    def __init__(self, folder, reveal, parent=None):
        super().__init__(parent)
        self.folder=folder; self.reveal=reveal; self.sources={}; self.source=None; self.meta=None
        self.preview_proc=None; self.export_proc=None; self.stage=None; self.last_export=None
        self.playing=False; self.loading=False; self.cancelled=False; self.stopped=False; self.workspace_active=False
        self.index_proc=None; self.thumb_proc=None; self.frame_index=None
        self.overlay_temp=tempfile.TemporaryDirectory(prefix='socialstudio-overlay-'); self.overlay_path=None; self.overlay_external=None; self.overlay_duration=4.; self.creator_settings=QSettings('LocalYTD','YTD'); self.creator_photo=self.creator_settings.value('creator/photo',''); self.creator_handle=self.creator_settings.value('creator/handle',''); self.creator_cta=self.creator_settings.value('creator/cta','Seguimi'); self.saved_overlay=self.creator_settings.value('creator/external',''); self.saved_overlay_duration=float(self.creator_settings.value('creator/external_duration',4.))
        self.import_proc=None; self.import_pending=[]; self.import_errors=[]; self.import_last=None; self.verify_proc=None
        root=QVBoxLayout(self); root.setContentsMargins(0,0,0,0)
        scroll=QScrollArea(); scroll.setWidgetResizable(True); scroll.setFrameShape(QFrame.Shape.NoFrame); root.addWidget(scroll)
        page=QWidget(); scroll.setWidget(page); lay=QVBoxLayout(page); lay.setContentsMargins(5,5,5,5); lay.setSpacing(6)
        files=QHBoxLayout(); self.files=QComboBox(); self.files.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon); self.files.setMinimumContentsLength(12)
        self.files.currentIndexChanged.connect(self.select_source); files.addWidget(self.files,1)
        self.import_button=button('Importa video…',self.import_files); files.addWidget(self.import_button); lay.addLayout(files)
        self.info=text('Importa un video locale o aprine uno dalla cronologia.',True); self.info.setWordWrap(False); self.info.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed); lay.addWidget(self.info)
        self.controls=QWidget(); cl=QVBoxLayout(self.controls); cl.setContentsMargins(0,0,0,0); cl.setSpacing(5)
        main=QHBoxLayout(); self.preview=Preview(); main.addWidget(self.preview,1); self.preview.moved.connect(self.move_overlay)
        panels=QTabWidget(); panels.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Maximum)
        frame_page=QWidget(); controls=QVBoxLayout(frame_page); controls.setContentsMargins(2,2,2,2); controls.setSpacing(3)
        advanced=QWidget(); adv=QVBoxLayout(advanced); adv.setContentsMargins(2,2,2,2); adv.setSpacing(3)
        self.sliders={}; self.values={}
        for key,title,lo,hi,initial in [('zoom','Zoom',100,320,100),('x','X',-100,100,0),('y','Y',-100,100,0),('blur','Sfocatura',0,80,32),('dark','Scurimento',0,70,15)]:
            header=QHBoxLayout(); header.setSpacing(4); name=text(title); name.setWordWrap(False); name.setMinimumWidth(55); header.addWidget(name)
            slider=QSlider(Qt.Orientation.Horizontal); slider.setRange(lo,hi); slider.setValue(initial); slider.valueChanged.connect(self.framing_changed); header.addWidget(slider,1); val=text(str(initial),True); val.setWordWrap(False); val.setMinimumWidth(36); val.setAlignment(Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter); header.addWidget(val); (adv if key in ('blur','dark') else controls).addLayout(header); self.sliders[key]=slider; self.values[key]=val
        controls.addWidget(button('Ripristina',self.reset_framing)); controls.addStretch(); panels.addTab(frame_page,'Inquadratura')
        ov=QWidget(); ol=QVBoxLayout(ov); ol.setContentsMargins(2,2,2,2); ol.setSpacing(3)
        self.overlay_type=QComboBox(); self.overlay_type.addItems(['Nessuno','Seguimi','File esterno']); self.overlay_type.currentIndexChanged.connect(self.overlay_changed); ol.addWidget(self.overlay_type)
        row=QHBoxLayout(); row.addWidget(button('Profilo creator…',self.edit_creator)); row.addWidget(button('Importa overlay…',self.import_overlay)); ol.addLayout(row)
        self.ov_controls={}; self.ov_sliders={}; self.ov_factors={}
        self.overlay_panel=QWidget(); grid=QGridLayout(self.overlay_panel); grid.setContentsMargins(0,0,0,0); grid.setHorizontalSpacing(6); grid.setVerticalSpacing(3); grid.setColumnStretch(1,1)
        fields=[('start','Comparsa',0,9999,0,' s','Tempo dall’inizio dello spezzone esportato.'),('duration','Durata',.1,120,4,' s','Durata richiesta; l’overlay termina comunque alla fine dello spezzone.'),('scale','Dimensione',10,200,100,' %','Dimensione relativa al template, senza deformazioni.'),('x','Orizzontale',0,100,50,' %','0% = sinistra, 100% = destra.'),('y','Verticale',0,100,42,' %','0% = alto, 100% = basso.'),('opacity','Opacità',0,100,100,' %','0% = invisibile, 100% = opacità originale.')]
        for i,(key,label,lo,hi,value,suffix,tip) in enumerate(fields):
            factor=100 if key in ('start','duration') else 1
            name=text(label); name.setWordWrap(False); name.setToolTip(tip); grid.addWidget(name,i,0)
            spin=QDoubleSpinBox(); spin.setDecimals(2 if factor==100 else 0); spin.setRange(lo,hi); spin.setValue(value); spin.setSuffix(suffix); spin.setSingleStep(.01 if factor==100 else 1); spin.setKeyboardTracking(False); spin.setToolTip(tip); spin.setFixedWidth(91)
            slider=QSlider(Qt.Orientation.Horizontal); slider.setRange(round(lo*factor),round(hi*factor)); slider.setValue(round(value*factor)); slider.setSingleStep(1); slider.setPageStep(100 if factor==100 else 10); slider.setToolTip(tip); slider.setAccessibleName(label)
            self.ov_controls[key]=spin; self.ov_sliders[key]=slider; self.ov_factors[key]=factor
            slider.valueChanged.connect(lambda v,sp=spin,f=factor:sp.setValue(v/f))
            spin.valueChanged.connect(lambda v,k=key:self.sync_overlay_slider(k))
            grid.addWidget(slider,i,1); grid.addWidget(spin,i,2)
        ol.addWidget(self.overlay_panel)
        self.overlay_hint=text('Attiva Seguimi oppure importa un file.',True); ol.addWidget(self.overlay_hint)
        row=QHBoxLayout(); self.overlay_cursor=button('Comparsa al cursore',self.overlay_at_cursor); row.addWidget(self.overlay_cursor,1); self.overlay_reset=button('Ripristina',self.reset_overlay); row.addWidget(self.overlay_reset); ol.addLayout(row)
        ol.addStretch(); panels.addTab(ov,'Overlay'); panels.addTab(advanced,'Avanzate'); main.addWidget(panels,2,Qt.AlignmentFlag.AlignTop); cl.addLayout(main,1)
        self.timeline=Timeline(); self.timeline.changed.connect(self.timeline_changed); self.timeline.overlayMoved.connect(lambda v:self.ov_controls['start'].setValue(v)); self.timeline.togglePlayback.connect(self.toggle_play); cl.addWidget(self.timeline)
        self.seek=QSlider(Qt.Orientation.Horizontal); self.seek.hide(); self.seek.setRange(0,0)
        self.start=QDoubleSpinBox(self); self.end=QDoubleSpinBox(self); self.start.hide(); self.end.hide(); self.seek.setParent(self); self.seek.hide()
        for spin in (self.start,self.end): spin.setDecimals(6); spin.setRange(0,0)
        self.length=text('Nessun intervallo selezionato',True); self.length.setWordWrap(False)
        transport=QWidget(); row=QHBoxLayout(transport); row.setContentsMargins(0,0,0,0); row.setSpacing(4)
        self.play=button('▶',self.toggle_play); self.play.setToolTip('Riproduci / pausa (Spazio)'); row.addWidget(self.play)
        for title,step in [('‹',-1),('›',1)]:
            b=button(title,lambda checked=False,n=step:self.timeline.step(n)); b.setToolTip('Fotogramma precedente' if step<0 else 'Fotogramma successivo'); row.addWidget(b)
        self.clock=text('00:00.000',True); self.clock.setWordWrap(False); row.addWidget(self.clock); row.addStretch()
        zoom_tools=QWidget(); zr=QHBoxLayout(zoom_tools); zr.setContentsMargins(0,0,0,0); zr.setSpacing(4)
        zr.addWidget(text('Zoom timeline',True)); zr.addWidget(button('−',lambda:self.timeline.set_zoom(max(1,self.timeline.zoom//2))))
        self.zoom_value=text('1×',True); self.zoom_value.setMinimumWidth(32); self.zoom_value.setAlignment(Qt.AlignmentFlag.AlignCenter); zr.addWidget(self.zoom_value)
        zr.addWidget(button('+',lambda:self.timeline.set_zoom(self.timeline.zoom*2))); zr.addWidget(button('Ripristina taglio',self.reset_trim)); self.timeline.zoomChanged.connect(lambda v:self.zoom_value.setText(f'{v}×'))
        self.timeline_bar=ResponsiveBar(transport,self.length,zoom_tools); cl.addWidget(self.timeline_bar)
        lay.addWidget(self.controls,1)
        export_panel=QFrame(); export_panel.setObjectName('panel'); ex=QVBoxLayout(export_panel); ex.setContentsMargins(8,6,8,6); ex.setSpacing(5)
        opts=QHBoxLayout(); opts.setSpacing(6); heading=text('Esportazione'); heading.setObjectName('strong'); opts.addWidget(heading); opts.addStretch(); opts.addWidget(text('MP4 · 1080 × 1920',True)); self.fps=QComboBox(); self.fps.addItems(['30 FPS','60 FPS']); opts.addWidget(self.fps); self.audio=QCheckBox('Audio originale'); self.audio.setToolTip('Mantieni la traccia audio del video sorgente'); opts.addWidget(self.audio); ex.addLayout(opts)
        destination=QHBoxLayout(); destination.setSpacing(6); destination.addWidget(text('Cartella',True))
        self.folder_label=text('',True); self.folder_label.setWordWrap(False); self.folder_label.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed); destination.addWidget(self.folder_label,1)
        self.change_folder=QPushButton('Modifica…'); destination.addWidget(self.change_folder); ex.addLayout(destination)
        actions=QHBoxLayout(); self.export=button('Esporta spezzone',self.begin_export); self.export.setObjectName('primary'); self.export.setMinimumHeight(32); actions.addWidget(self.export,1); self.cancel=button('Annulla export',self.cancel_export); self.cancel.setEnabled(False); self.cancel.hide(); actions.addWidget(self.cancel); ex.addLayout(actions); lay.addWidget(export_panel)
        self.status_panel=QFrame(); self.status_panel.setObjectName('panel'); status_layout=QVBoxLayout(self.status_panel); status_layout.setContentsMargins(10,6,10,6); status_layout.setSpacing(4)
        row=QHBoxLayout(); self.status=text('Pronto.',True); self.status.setWordWrap(False); self.status.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed); row.addWidget(self.status,1); self.percent=text('',True); row.addWidget(self.percent); status_layout.addLayout(row)
        self.progress=QProgressBar(); self.progress.setRange(0,100); self.progress.setValue(0); self.progress.setTextVisible(False); self.progress.setFixedHeight(6); status_layout.addWidget(self.progress)
        self.show_file=button('Mostra file',self.show_export); self.show_file.setEnabled(False); self.show_file.hide(); status_layout.addWidget(self.show_file,0,Qt.AlignmentFlag.AlignLeft); lay.addWidget(self.status_panel)
        self.progress.valueChanged.connect(lambda value:self.percent.setText(f'{value}%' if value else ''))
        self.timer=QTimer(self); self.timer.setSingleShot(True); self.timer.setInterval(140); self.timer.timeout.connect(self.request_preview)
        self.fps.currentIndexChanged.connect(self.trim_changed); self.controls.setEnabled(False); self.fps.setEnabled(False); self.audio.setEnabled(False); self.export.setEnabled(False); self.update_labels(); self.refresh_overlay_controls()

    def refresh_folder(self):
        path=Path(self.folder()).expanduser()
        try: display='~/'+str(path.relative_to(Path.home()))
        except ValueError: display=str(path)
        self.folder_label.setText(display); self.folder_label.setToolTip(str(path))

    def set_status(self, value, state='idle'):
        self.status.setText(value); self.status.setToolTip(value)
        for w in (self.status_panel,self.progress,self.status,self.percent):
            w.setProperty('downloadState',state); w.style().unpolish(w); w.style().polish(w); w.update()

    def suspend_workspace(self):
        self.workspace_active=False; self.stop_preview()

    def resume_workspace(self):
        self.workspace_active=True
        if self.meta: self.request_preview()

    @property
    def busy(self): return self.export_proc is not None or self.verify_proc is not None

    def import_files(self):
        files,_=QFileDialog.getOpenFileNames(self,'Importa video',self.folder(),'Video (*.mp4 *.mov *.mkv *.webm *.m4v *.avi *.mts *.m2ts *.mpg *.mpeg);;Tutti i file (*)')
        self.add_files(files)

    def add_files(self,paths):
        if self.stopped: return
        self.import_pending.extend(str(Path(v).expanduser().resolve()) for v in paths)
        if self.import_proc is None: self.next_import()

    def run_probe(self,path,callback):
        p=QProcess(self); timer=QTimer(p); timer.setSingleShot(True)
        done=False
        def finish(code,status):
            nonlocal done
            if done: return
            done=True; timer.stop()
            try:
                if code!=0 or status!=QProcess.ExitStatus.NormalExit:
                    raise RuntimeError(bytes(p.readAllStandardError()).decode(errors='replace').strip() or p.errorString())
                result=parse_probe(bytes(p.readAllStandardOutput()))
            except Exception as e: callback(None,str(e))
            else: callback(result,'')
            finally: p.deleteLater()
        p.finished.connect(finish)
        p.errorOccurred.connect(lambda error: finish(-1,QProcess.ExitStatus.CrashExit) if error==QProcess.ProcessError.FailedToStart else None)
        timer.timeout.connect(p.kill)
        # Defer starting until the caller has recorded the process handle.
        def start():
            if done: return
            if self.stopped or (self.verify_proc is p and self.cancelled):
                finish(-1,QProcess.ExitStatus.CrashExit); return
            try: p.start(tool('ffprobe'),probe_args(path)); timer.start(20000)
            except Exception: finish(-1,QProcess.ExitStatus.CrashExit)
        QTimer.singleShot(0,start)
        return p

    def next_import(self):
        if self.stopped: return
        while self.import_pending:
            path=self.import_pending.pop(0)
            if path in self.sources: self.import_last=path; continue
            try:
                if not Path(path).is_file(): raise ValueError('File non disponibile.')
                tool('ffprobe')
            except Exception as e: self.import_errors.append(f'{Path(path).name}: {e}'); continue
            self.import_button.setEnabled(False); self.info.setText('Analisi file locale…')
            def imported(meta,error,path=path):
                self.import_proc=None
                if self.stopped: return
                if error: self.import_errors.append(f'{Path(path).name}: {error}')
                else:
                    self.sources[path]=dict(meta=meta,framing=Framing(),start=0.,end=meta['duration'],position=0)
                    self.files.blockSignals(True)
                    try: self.files.addItem(Path(path).name,path); self.files.setItemData(self.files.count()-1,path,Qt.ItemDataRole.ToolTipRole)
                    finally: self.files.blockSignals(False)
                    self.import_last=path
                self.next_import()
            self.import_proc=self.run_probe(path,imported); return
        self.import_button.setEnabled(True)
        last,self.import_last=self.import_last,None
        if last:
            idx=self.files.findData(last)
            if self.files.currentIndex()!=idx: self.files.setCurrentIndex(idx)
            else: self.select_source(idx)
        if self.import_errors:
            errors,self.import_errors=self.import_errors,[]
            if not last: self.info.setText('Importazione non riuscita.')
            QMessageBox.warning(self,'Importazione','\n'.join(errors))

    def remember(self):
        if self.source in self.sources and self.frame_index:
            self.sources[self.source].update(framing=self.framing(),start=self.start.value(),end=self.end.value(),position=self.seek.value(),frame_index=self.frame_index,overlay_mode=self.overlay_type.currentIndex(),overlay_external=self.overlay_external,overlay_values={k:v.value() for k,v in self.ov_controls.items()})

    def select_source(self,idx):
        if idx<0: return
        self.remember(); self.stop_preview(); self.loading=True
        try:
            self.source=self.files.itemData(idx); state=self.sources[self.source]; self.meta=state['meta']; f=state['framing']
            self.preview.reset(); self.controls.setEnabled(True); self.fps.setEnabled(True); self.audio.setEnabled(self.meta['audio']); self.audio.setToolTip('Traccia AAC opzionale' if self.meta['audio'] else 'Il file non contiene audio')
            self.info.setText(f"{self.meta['width']} × {self.meta['height']} · {stamp(self.meta['duration'])} · Anteprima senza audio"); self.info.setToolTip(self.info.text())
            for k,v in [('zoom',round(f.zoom*100)),('x',round(f.x*100)),('y',round(f.y*100)),('blur',round(f.blur)),('dark',round(f.dark*100))]: self.sliders[k].setValue(v)
            for spin in (self.start,self.end): spin.setRange(0,self.meta['duration'])
            self.start.setValue(state['start']); self.end.setValue(state['end']); self.overlay_external=state.get('overlay_external') or (self.saved_overlay if Path(self.saved_overlay).is_file() else None); self.overlay_type.setCurrentIndex(state.get('overlay_mode',0));
            for k,v in state.get('overlay_values',{'start':0,'duration':4,'scale':100,'x':50,'y':42,'opacity':100}).items(): self.ov_controls[k].setValue(v)
        finally: self.loading=False
        self.update_labels(); self.frame_index=None; self.timeline.idx=None; self.timeline.update(); self.trim_changed(); self.index_source(state)

    def framing(self):
        v={k:s.value() for k,s in self.sliders.items()}
        return Framing(v['zoom']/100,v['x']/100,v['y']/100,v['blur'],v['dark']/100)

    def update_labels(self):
        for k,s in self.sliders.items():
            self.values[k].setText(f'{s.value()/100:.2f}×' if k=='zoom' else f'{s.value()}%' if k in ('x','y','dark') else str(s.value()))

    def reset_framing(self):
        self.loading=True
        for k,v in [('zoom',100),('x',0),('y',0),('blur',32),('dark',15)]: self.sliders[k].setValue(v)
        self.loading=False; self.framing_changed()

    def framing_changed(self,*_):
        self.update_labels()
        if not self.loading and self.meta and self.workspace_active:
            self.stop_preview(); self.timer.start()

    def index_source(self,state):
        for p in (self.index_proc,self.thumb_proc):
            if p is not None and p.state()!=QProcess.ProcessState.NotRunning: p.kill()
        if state.get('frame_index'):
            self.index_ready(state,state['frame_index']); return
        self.info.setText('Indicizzazione fotogrammi…'); p=QProcess(self); self.index_proc=p; source=self.source
        def finished(code,status):
            raw=bytes(p.readAllStandardOutput()); err=bytes(p.readAllStandardError()); p.deleteLater()
            if self.index_proc is not p: return
            self.index_proc=None
            if self.source!=source or self.stopped:return
            try:
                if code!=0: raise RuntimeError(err.decode(errors='replace') or 'FFprobe non riuscito')
                idx=FrameIndex.parse(raw,self.meta); state['frame_index']=idx; self.index_ready(state,idx)
            except Exception as e: self.info.setText('Indice non disponibile: '+str(e)); self.trim_changed()
        p.finished.connect(finished); p.errorOccurred.connect(lambda e:finished(-1,QProcess.ExitStatus.CrashExit) if e==QProcess.ProcessError.FailedToStart else None); p.start(tool('ffprobe'),frame_index_args(source,self.meta))

    def index_ready(self,state,idx):
        self.frame_index=idx; self.timeline.reset(idx,idx.nearest(state['start']),idx.nearest(state['end']),min(idx.count-1,state['position'])); self.zoom_value.setText('1×'); self.seek.setRange(0,idx.count-1); self.info.setText(f"{self.meta['width']} × {self.meta['height']} · {idx.count} frame · anteprima muta"); self.timeline_changed(*self.timeline.snapshot()); self.load_thumbnails()

    def load_thumbnails(self):
        if not self.frame_index:return
        p=QProcess(self); self.thumb_proc=p; source=self.source; n=16; w,h=96,54
        def finish(code,status):
            raw=bytes(p.readAllStandardOutput()); p.deleteLater()
            if self.thumb_proc is not p:return
            self.thumb_proc=None
            if code==0 and self.source==source:
                size=w*h*3; self.timeline.thumbs=[QImage(raw[i:i+size],w,h,w*3,QImage.Format.Format_RGB888).copy() for i in range(0,len(raw)-size+1,size)]; self.timeline.update()
        p.finished.connect(finish); p.errorOccurred.connect(lambda e:finish(-1,QProcess.ExitStatus.CrashExit) if e==QProcess.ProcessError.FailedToStart else None)
        p.start(tool('ffmpeg'),['-v','error','-nostdin','-threads','2','-protocol_whitelist','file','-i',source,'-map',f"0:{self.meta['index']}",'-vf',f"fps={n/self.meta['duration']:.9f}:start_time=0,scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2",'-frames:v',str(n),'-an','-pix_fmt','rgb24','-f','rawvideo','pipe:1'])

    def timeline_changed(self,a,b,p):
        if not self.frame_index:return
        self.start.setValue(self.frame_index.time(a)); self.end.setValue(self.frame_index.time(b)); self.seek.setValue(p); self.update_clock(); self.trim_changed(); self.update_overlay_track()
        if self.workspace_active: self.stop_preview(); self.timer.start()
    def reset_trim(self):
        if self.frame_index:
            self.timeline.checkpoint(); self.timeline.a=0; self.timeline.b=self.frame_index.count; self.timeline.emit_change()
    def update_clock(self):
        idx=self.frame_index
        self.clock.setText(f'{stamp(idx.time(self.seek.value()))} · F {self.seek.value()+1}' if idx else '00:00.000')
    def trim_changed(self,*_):
        duration=self.end.value()-self.start.value()
        n=self.timeline.b-self.timeline.a if self.frame_index else 0
        self.length.setText(f'Selezione: {stamp(self.start.value())} – {stamp(self.end.value())} · {n} frame · {duration:.3f} s' if n else 'Nessun intervallo selezionato'); self.length.setToolTip(f'{n} fotogrammi sorgente'); self.timeline_bar.reflow(self.timeline_bar.width()); self.refresh_overlay_controls()
        self.export.setEnabled(bool(self.frame_index and duration>=1/(30 if self.fps.currentIndex()==0 else 60)-1e-6 and not self.busy))
    def edit_creator(self):
        d=QDialog(self); d.setWindowTitle('Profilo creator'); l=QVBoxLayout(d); photo=[self.creator_photo]; handle=QLineEdit(self.creator_handle); cta=QLineEdit(self.creator_cta); pic=button('Scegli foto profilo…',lambda:choose()); l.addWidget(pic); l.addWidget(text('Username')); l.addWidget(handle); l.addWidget(text('CTA')); l.addWidget(cta)
        def choose():
            p,_=QFileDialog.getOpenFileName(d,'Foto profilo','','Immagini (*.png *.jpg *.jpeg *.webp)');
            if p: photo[0]=p; pic.setText(Path(p).name)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel); buttons.accepted.connect(d.accept); buttons.rejected.connect(d.reject); l.addWidget(buttons)
        if d.exec()!=QDialog.DialogCode.Accepted:return
        try:
            if photo[0]:
                from PIL import Image,ImageOps
                dest=Path.home()/'Library/Application Support/LocalYTD/creator.png'; dest.parent.mkdir(parents=True,exist_ok=True)
                with Image.open(photo[0]) as src: img=ImageOps.exif_transpose(src).convert('RGBA'); img.thumbnail((1024,1024))
                img.save(dest); self.creator_photo=str(dest)
            self.creator_handle=handle.text()[:35]; self.creator_cta=cta.text()[:35]
            for k,v in [('photo',self.creator_photo),('handle',self.creator_handle),('cta',self.creator_cta)]:self.creator_settings.setValue('creator/'+k,v)
            self.creator_settings.sync(); self.overlay_path=None; self.overlay_type.setCurrentIndex(1); self.overlay_changed()
        except Exception as e: QMessageBox.warning(self,'Profilo',str(e))
    def import_overlay(self):
        p,_=QFileDialog.getOpenFileName(self,'Importa overlay','','Overlay (*.mov *.mp4 *.webm *.png *.jpg *.jpeg *.webp)')
        if not p:return
        self.overlay_external=p; self.saved_overlay=p; self.creator_settings.setValue('creator/external',p); self.overlay_type.setCurrentIndex(2); self.overlay_changed()
        if Path(p).suffix.lower() not in ('.png','.jpg','.jpeg','.webp'):
            def ready(meta,error):
                if self.overlay_external==p and not error:
                    self.saved_overlay_duration=min(120,meta['duration']); self.creator_settings.setValue('creator/external_duration',self.saved_overlay_duration); self.ov_controls['duration'].setValue(self.saved_overlay_duration)
                elif error and self.overlay_external==p: self.info.setText('Overlay non valido: '+error); self.overlay_type.setCurrentIndex(0)
            self.run_probe(p,ready)
    def overlay_spec(self):
        mode=self.overlay_type.currentIndex()
        if not mode:return None
        if mode==1:
            if self.overlay_path is None:
                import uuid
                p=str(Path(self.overlay_temp.name)/(uuid.uuid4().hex+'.png')); creator_image(self.creator_photo if Path(self.creator_photo).is_file() else None,self.creator_handle,self.creator_cta,p); self.overlay_path=p
            path=self.overlay_path
        else: path=self.overlay_external
        if not path: raise ValueError('Importa prima un file overlay.')
        v={k:s.value() for k,s in self.ov_controls.items()}; return Overlay(path,v['start'],v['duration'],v['scale']/100,v['x']/100,v['y']/100,v['opacity']/100,mode==1)
    def overlay_at_cursor(self):
        if self.frame_index:
            self.ov_controls['start'].setValue(max(0,self.frame_index.time(self.seek.value())-self.start.value()))
    def move_overlay(self,dx,dy):
        if not self.overlay_type.currentIndex():return
        for key,d in [('x',dx),('y',dy)]:
            v=self.ov_controls[key]; v.setValue(max(0,min(100,v.value()+d*120)))
    def update_overlay_track(self):
        self.preview.overlay_active=bool(self.overlay_type.currentIndex()); self.preview.setCursor(Qt.CursorShape.OpenHandCursor if self.preview.overlay_active else Qt.CursorShape.ArrowCursor)
        self.timeline.overlay=(self.ov_controls['start'].value(),self.ov_controls['duration'].value()) if self.overlay_type.currentIndex() else None; self.timeline.update()
    def sync_overlay_slider(self,key):
        self.overlay_changed()
    def refresh_overlay_controls(self):
        # Slider spans the selected clip, but keep exact values (including those outside
        # a newly shortened cut) so changing the trim does not silently alter an overlay.
        if not hasattr(self,'overlay_hint'): return
        duration=max(0,self.end.value()-self.start.value()) if hasattr(self,'end') else 0
        for key,slider in self.ov_sliders.items():
            spin=self.ov_controls[key]; factor=self.ov_factors[key]; value=round(spin.value()*factor)
            maximum=spin.maximum()
            if key=='start': maximum=min(maximum,max(duration,spin.value(),.01))
            elif key=='duration': maximum=min(maximum,max(duration,spin.value(),4.))
            blocked=slider.blockSignals(True)
            try: slider.setRange(round(spin.minimum()*factor),round(maximum*factor)); slider.setValue(value)
            finally: slider.blockSignals(blocked)
        active=bool(self.overlay_type.currentIndex()); self.overlay_panel.setEnabled(active); self.overlay_cursor.setEnabled(active); self.overlay_reset.setEnabled(active)
        if not active: msg='Attiva Seguimi oppure importa un file.'
        elif self.overlay_type.currentIndex()==2 and not self.overlay_external: msg='Importa un file overlay.'
        elif duration>0 and self.ov_controls['start'].value()>=duration: msg='Comparsa fuori dallo spezzone selezionato.'
        else: msg='Comparsa relativa al taglio · trascina per posizionare.'
        self.overlay_hint.setText(msg)
    def reset_overlay(self):
        was_loading=self.loading; self.loading=True
        try:
            for k,v in [('start',0),('duration',self.saved_overlay_duration if self.overlay_type.currentIndex()==2 else 4),('scale',100),('x',50),('y',42),('opacity',100)]: self.ov_controls[k].setValue(v)
        finally: self.loading=was_loading
        self.overlay_changed()
    def overlay_changed(self,*_):
        if not hasattr(self,'timeline'):return
        self.refresh_overlay_controls(); self.update_overlay_track()
        if not self.loading and self.meta and self.workspace_active: self.stop_preview(); self.timer.start()

    def stop_preview(self):
        self.timer.stop(); self.playing=False; self.play.setText('▶')
        p,self.preview_proc=self.preview_proc,None
        if p is not None and p.state()!=QProcess.ProcessState.NotRunning: p.kill()

    def toggle_play(self):
        if self.playing: self.stop_preview(); return
        if not self.frame_index:return
        if self.seek.value()>=self.timeline.b-1 or self.seek.value()<self.timeline.a:
            self.seek.setValue(self.timeline.a); self.timeline.set_play(self.timeline.a)
        self.request_preview(playing=True)

    def request_preview(self,playing=False):
        if self.stopped or not self.meta or not self.frame_index or not self.workspace_active: return
        self.stop_preview()
        try:
            ffmpeg=tool('ffmpeg'); start=self.frame_index.time(self.seek.value())
            args=preview_args(self.source,self.meta,self.framing(),start,playing,self.overlay_spec(),self.start.value())
            if playing: args[-1:-1]=['-t',f'{max(.001,self.end.value()-start):.6f}']
        except Exception as e: self.info.setText('Anteprima non disponibile'); self.info.setToolTip(str(e)); return
        p=QProcess(self); self.preview_proc=p; self.playing=playing; self.play.setText('Ⅱ' if playing else '▶')
        buf=bytearray(); frame_count=0; err=bytearray()
        def read():
            nonlocal frame_count
            raw=bytes(p.readAllStandardOutput())
            if self.preview_proc is not p: return
            buf.extend(raw); n=len(buf)//FRAME_BYTES
            if n:
                last=bytes(buf[(n-1)*FRAME_BYTES:n*FRAME_BYTES]); del buf[:n*FRAME_BYTES]; frame_count+=n
                self.preview.update_frame(QImage(last,PW,PH,PW*3,QImage.Format.Format_RGB888).copy())
                if playing:
                    i=min(self.timeline.b-1,self.frame_index.nearest(start+(frame_count-1)/15)); self.seek.setValue(i); self.timeline.set_play(i); self.update_clock()
                    if start+(frame_count-1)/15>=self.end.value():self.stop_preview()
        # Keep stderr bounded, including for corrupted input files.
        def stderr():
            err.extend(bytes(p.readAllStandardError()))
            if len(err)>4000: del err[:-4000]
        def finished(code,status):
            read(); stderr()
            if self.preview_proc is p:
                self.preview_proc=None; self.playing=False; self.play.setText('▶')
                if code!=0 or not frame_count:
                    detail=err.decode(errors='replace').strip() or 'nessun fotogramma'; self.info.setText('Anteprima non disponibile'); self.info.setToolTip(detail); logging.getLogger('YTD').warning('Editor preview failed: %s',detail)
                elif self.frame_index: self.info.setText(f"{self.meta['width']} × {self.meta['height']} · {self.frame_index.count} frame · anteprima muta")
            p.deleteLater()
        def failed(error):
            if error==QProcess.ProcessError.FailedToStart:
                if self.preview_proc is p:
                    self.preview_proc=None; self.playing=False; self.play.setText('▶'); self.info.setText(p.errorString())
                p.deleteLater()
        p.readyReadStandardOutput.connect(read); p.readyReadStandardError.connect(stderr); p.finished.connect(finished); p.errorOccurred.connect(failed); p.start(ffmpeg,args)

    def begin_export(self):
        if not self.meta or not self.frame_index or self.busy: return
        self.stop_preview()
        try:
            dest=Path(self.folder()).expanduser(); dest.mkdir(parents=True,exist_ok=True)
            self.stage=Path(tempfile.mkdtemp(prefix='.vertical-edit-',dir=dest))
            start,end=self.start.value(),self.end.value(); stem=Path(self.source).stem.encode('utf-8')[:120].decode('utf-8',errors='ignore')
            output=self.stage/f'{stem}_9x16_{round(start*1000)}-{round(end*1000)}.mp4'
            fps=30 if self.fps.currentIndex()==0 else 60; audio=bool(self.audio.isChecked() and self.meta['audio'])
            args=export_args(self.source,self.meta,self.framing(),start,end,output,fps,audio,self.overlay_spec()); ffmpeg=tool('ffmpeg'); tool('ffprobe')
        except Exception as e:
            self.clean_stage(); QMessageBox.warning(self,'Esportazione',str(e)); return
        p=QProcess(self); self.export_proc=p; self.cancelled=False; self.export.setEnabled(False); self.cancel.setEnabled(True); self.cancel.show(); self.progress.setValue(0); self.set_status('Esportazione in corso…','active'); logging.getLogger('YTD').info('Export started: %.6f–%.6f, %s fps',start,end,fps)
        pending=bytearray(); errors=bytearray(); duration=end-start
        def progress():
            pending.extend(bytes(p.readAllStandardOutput()))
            while b'\n' in pending:
                line,_,rest=pending.partition(b'\n'); pending[:]=rest
                if line.startswith(b'out_time_us='):
                    try: self.progress.setValue(max(0,min(99,int(int(line.split(b'=',1)[1])/1_000_000/duration*100))))
                    except ValueError: pass
        def stderr():
            errors.extend(bytes(p.readAllStandardError()))
            if len(errors)>5000: del errors[:-5000]
        def complete(error=''):
            self.cancel.setEnabled(False); self.cancel.hide()
            try:
                if self.cancelled or self.stopped: self.set_status('Esportazione annullata.'); self.progress.setValue(0)
                elif error: raise RuntimeError(error)
                else:
                    final=publish(output,dest); self.last_export=str(final); self.show_file.setEnabled(True); self.show_file.show(); self.progress.setValue(100); self.set_status('✓ Esportato: '+final.name,'done'); logging.getLogger('YTD').info('Export completed and verified')
            except Exception as e: self.progress.setValue(0); self.set_status('Esportazione non riuscita: '+str(e),'error'); logging.getLogger('YTD').exception('Export failed')
            finally: self.clean_stage(); self.trim_changed()
        def finish(code,status):
            if self.export_proc is not p: return
            progress(); stderr(); self.export_proc=None; p.deleteLater()
            if self.cancelled or self.stopped: complete(); return
            if code!=0 or status!=QProcess.ExitStatus.NormalExit:
                complete(errors.decode(errors='replace').strip() or 'FFmpeg non riuscito'); return
            self.set_status('Verifica del file finale…','active')
            def verified(meta,error):
                self.verify_proc=None
                if not error and not self.cancelled and not self.stopped:
                    try: validate_export(output,meta,duration=duration,fps=fps,audio=audio)
                    except Exception as e: error=str(e)
                complete(error)
            self.verify_proc=self.run_probe(output,verified)
        p.readyReadStandardOutput.connect(progress); p.readyReadStandardError.connect(stderr); p.finished.connect(finish)
        p.errorOccurred.connect(lambda error: finish(-1,QProcess.ExitStatus.CrashExit) if error==QProcess.ProcessError.FailedToStart else None)
        p.start(ffmpeg,args)

    def clean_stage(self):
        if self.stage is not None:
            shutil.rmtree(self.stage,ignore_errors=True); self.stage=None

    def cancel_export(self):
        if self.busy:
            self.cancelled=True; self.cancel.setEnabled(False); self.set_status('Annullamento…')
            for p in (self.export_proc,self.verify_proc):
                if p is not None and p.state()!=QProcess.ProcessState.NotRunning: p.kill()

    def show_export(self):
        if self.last_export: self.reveal(self.last_export)

    def shutdown(self):
        self.stopped=True; self.stop_preview()
        # Include preview jobs already being stopped during slider changes.
        if self.busy: self.cancel_export()
        self.import_pending.clear()
        for p in self.findChildren(QProcess):
            if p.state()!=QProcess.ProcessState.NotRunning: p.kill(); p.waitForFinished(1500)
        self.clean_stage()
        self.overlay_temp.cleanup()
