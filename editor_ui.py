"""PySide6 vertical editor. Only local files and local FFmpeg processes."""
from pathlib import Path
import shutil
import tempfile
import logging
from timeline_model import FrameIndex
from timeline_ui import Timeline
from PySide6.QtCore import Qt, QProcess, QTimer, QSize, QSettings, QRectF, Signal
from PySide6.QtGui import QImage, QPixmap, QPainter, QColor
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QGridLayout,QLabel,QPushButton,QComboBox,
    QSlider,QDoubleSpinBox,QCheckBox,QFileDialog,QMessageBox,QProgressBar,QScrollArea,QSizePolicy,QFrame,QLineEdit,QTabWidget,QDialog,QDialogButtonBox,QButtonGroup,QMenu)
from engine import publish
from video_edit import Framing,probe_args,parse_probe,tool,preview_args,export_args,validate_export,frame_index_args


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

from canvas import Preview
from playback import Playback
from studio_project import Cut
from editor_work import Work
from collections import OrderedDict


class VideoEditor(Work,QWidget):
    def __init__(self, folder, reveal, parent=None, *, draft_dir=None):
        super().__init__(parent)
        self.folder=folder; self.reveal=reveal; self.sources={}; self.source=None; self.meta=None
        self.preview_proc=None; self.export_proc=None; self.stage=None; self.last_export=None
        self.playing=False; self.loading=False; self.cancelled=False; self.stopped=False; self.workspace_active=False
        self.index_proc=None; self.thumb_proc=None; self.frame_index=None
        self.follow_paths={}; self.overlay_external=None; self.overlay_duration=4.; self.creator_settings=QSettings('LocalYTD','YTD'); self.creator_photo=self.creator_settings.value('creator/photo',''); self.creator_handle=self.creator_settings.value('creator/handle',''); self.creator_cta=self.creator_settings.value('creator/cta',''); self.saved_overlay=self.creator_settings.value('creator/external',''); self.saved_overlay_duration=float(self.creator_settings.value('creator/external_duration',4.))
        self.import_proc=None; self.import_pending=[]; self.import_errors=[]; self.import_last=None; self.verify_proc=None
        self.badge_frames=OrderedDict(); self.previous_mode=0
        self.stills=OrderedDict(); self.strips=OrderedDict()
        self.thumb_timer=QTimer(self); self.thumb_timer.setSingleShot(True)
        self.thumb_timer.setInterval(260); self.thumb_timer.timeout.connect(self.load_thumbnails)
        self.monitor=Playback(self)
        root=QVBoxLayout(self); root.setContentsMargins(0,0,0,0)
        scroll=QScrollArea(); scroll.setWidgetResizable(True); scroll.setFrameShape(QFrame.Shape.NoFrame); root.addWidget(scroll)
        page=QWidget(); scroll.setWidget(page); lay=QVBoxLayout(page); lay.setContentsMargins(5,5,5,5); lay.setSpacing(6)
        files=QHBoxLayout(); self.files=QComboBox(); self.files.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon); self.files.setMinimumContentsLength(12)
        self.files.currentIndexChanged.connect(self.select_source); files.addWidget(self.files,1)
        self.import_button=button('Importa video…',self.import_files); files.addWidget(self.import_button); lay.addLayout(files)
        self.info=text('Importa un video locale o aprine uno dalla cronologia.',True); self.info.setWordWrap(False); self.info.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed); self.meta_row=QHBoxLayout();self.meta_row.addWidget(self.info,1);lay.addLayout(self.meta_row)
        self.controls=QWidget(); cl=QVBoxLayout(self.controls); cl.setContentsMargins(0,0,0,0); cl.setSpacing(5)
        main=QHBoxLayout(); main.setSpacing(12)
        stage=QFrame(); stage.setObjectName('videoStage')
        stage_box=QVBoxLayout(stage); stage_box.setContentsMargins(8,8,8,8)
        self.preview=Preview(); stage_box.addWidget(self.preview,1); main.addWidget(stage,4)
        self.preview.moved.connect(self.move_overlay)
        self.preview.toggle.connect(self.toggle_play)
        self.preview.soundChanged.connect(self.monitor_changed)
        self.preview.zoomed.connect(self.zoom_canvas)
        self.preview.setAccessibleName('Trascina per spostare · rotella per ingrandire')
        inspector=QFrame(); inspector.setObjectName('panel')
        inspector.setMaximumWidth(440)
        side=QVBoxLayout(inspector); side.setContentsMargins(12,10,12,10)
        panels=QTabWidget(); side.addWidget(panels)
        main.addWidget(inspector,3)
        frame_page=QWidget(); controls=QVBoxLayout(frame_page); controls.setContentsMargins(2,12,2,2); controls.setSpacing(12)
        self.sliders={}; self.values={}
        for key,title,lo,hi,initial in [('zoom','Zoom',100,320,100),('x','Orizzontale',-100,100,0),('y','Verticale',-100,100,0),('blur','Sfocatura',0,80,32),('dark','Scurimento',0,70,15)]:
            header=QHBoxLayout(); header.setSpacing(4); name=text(title); name.setWordWrap(False); name.setMinimumWidth(78); header.addWidget(name)
            slider=QSlider(Qt.Orientation.Horizontal); slider.setRange(lo,hi); slider.setValue(initial); slider.valueChanged.connect(self.framing_changed); header.addWidget(slider,1); val=text(str(initial),True); val.setWordWrap(False); val.setMinimumWidth(36); val.setAlignment(Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter); header.addWidget(val); controls.addLayout(header); self.sliders[key]=slider; self.values[key]=val
        controls.addWidget(button('Ripristina inquadratura',self.reset_framing)); controls.addStretch(); panels.addTab(frame_page,'Inquadratura')
        ov=QWidget(); ol=QVBoxLayout(ov); ol.setContentsMargins(2,8,2,2); ol.setSpacing(10)
        self.overlay_mode=0
        row=QHBoxLayout()
        heading=text('Seguimi'); heading.setObjectName('strong')
        row.addWidget(heading); row.addStretch()
        options=QPushButton('Opzioni')
        menu=QMenu(options)
        menu.addAction('Modifica profilo…',self.edit_creator)
        menu.addAction('Importa file esterno…',self.import_overlay)
        self.details=menu.addAction('Regolazioni precise')
        self.details.setCheckable(True)
        self.details.toggled.connect(self.show_overlay_fields)
        menu.addAction('Ripristina posizione e dimensione',self.reset_overlay)
        options.setMenu(menu); row.addWidget(options); ol.addLayout(row)
        row=QHBoxLayout(); row.setSpacing(4)
        self.modes=QButtonGroup(self)
        for i,title in ((0,'Nessuno'),(3,'Il mio Seguimi')):
            b=QPushButton(title); b.setObjectName('mode')
            b.setCheckable(True); self.modes.addButton(b,i); row.addWidget(b,1)
        self.modes.idClicked.connect(self.choose_mode)
        self.modes.button(0).setChecked(True)
        ol.addLayout(row)
        self.file_note=text('',True);ol.addWidget(self.file_note)
        self.anchor=QComboBox()
        self.anchor.addItems(['Posizione manuale','All’inizio','Alla fine'])
        self.anchor.setToolTip('Inizio e fine seguono il taglio. Se la clip è più corta, la sequenza accelera.')
        self.anchor.currentIndexChanged.connect(self.overlay_changed)
        ol.addWidget(self.anchor)
        self.fields={}
        self.ov_controls={}; self.ov_sliders={}; self.ov_factors={}
        self.overlay_panel=QWidget(); self.overlay_panel.setObjectName('overlayFields'); grid=QGridLayout(self.overlay_panel); grid.setContentsMargins(0,0,0,0); grid.setHorizontalSpacing(6); grid.setVerticalSpacing(3); grid.setColumnStretch(1,1)
        fields=[('start','Comparsa',0,9999,0,' s','Tempo dall’inizio dello spezzone esportato.'),('duration','Durata',.1,120,4,' s','Durata richiesta; l’overlay termina comunque alla fine dello spezzone.'),('scale','Dimensione',10,200,100,' %','Dimensione relativa al template, senza deformazioni.'),('x','Orizzontale',0,100,50,' %','0% = sinistra, 100% = destra.'),('y','Verticale',0,100,50,' %','0% = alto, 100% = basso.'),('opacity','Opacità',0,100,100,' %','0% = invisibile, 100% = opacità originale.')]
        for i,(key,label,lo,hi,value,suffix,tip) in enumerate(fields):
            factor=100 if key in ('start','duration','x','y') else 1
            name=text(label); name.setWordWrap(False); name.setToolTip(tip); grid.addWidget(name,i,0)
            spin=QDoubleSpinBox(); spin.setDecimals(2 if factor==100 else 0); spin.setRange(lo,hi); spin.setValue(value); spin.setSuffix(suffix); spin.setSingleStep(.01 if factor==100 else 1); spin.setKeyboardTracking(False); spin.setToolTip(tip); spin.setFixedWidth(91)
            slider=QSlider(Qt.Orientation.Horizontal); slider.setRange(round(lo*factor),round(hi*factor)); slider.setValue(round(value*factor)); slider.setSingleStep(1); slider.setPageStep(100 if factor==100 else 10); slider.setToolTip(tip); slider.setAccessibleName(label)
            self.fields[key]=(name,slider,spin)
            self.ov_controls[key]=spin; self.ov_sliders[key]=slider; self.ov_factors[key]=factor
            slider.valueChanged.connect(lambda v,sp=spin,f=factor:sp.setValue(v/f))
            spin.valueChanged.connect(lambda v,k=key:self.sync_overlay_slider(k))
            grid.addWidget(slider,i,1); grid.addWidget(spin,i,2)
        ol.addWidget(self.overlay_panel)
        self.overlay_hint=text('Attiva Seguimi oppure importa un file.',True); ol.addWidget(self.overlay_hint)
        self.overlay_cursor=button('Fai comparire al cursore',self.overlay_at_cursor);ol.addWidget(self.overlay_cursor)
        self.locate=button('Mostra sul video',self.locate_follow);ol.addWidget(self.locate)
        ol.addStretch(); panels.addTab(ov,'Overlay'); cl.addLayout(main,1)
        self.panels=panels
        self.setup_work(files,cl,draft_dir)
        self.timeline=Timeline(); self.timeline.changed.connect(self.timeline_changed); self.timeline.overlayMoved.connect(self.manual_start); self.timeline.togglePlayback.connect(self.toggle_play); cl.addWidget(self.timeline)
        self.seek=QSlider(Qt.Orientation.Horizontal); self.seek.hide(); self.seek.setRange(0,0)
        self.start=QDoubleSpinBox(self); self.end=QDoubleSpinBox(self); self.start.hide(); self.end.hide(); self.seek.setParent(self); self.seek.hide()
        for spin in (self.start,self.end): spin.setDecimals(6); spin.setRange(0,0)
        self.length=text('Nessun intervallo selezionato',True); self.length.setWordWrap(False)
        transport=QWidget(); row=QHBoxLayout(transport); row.setContentsMargins(0,0,0,0); row.setSpacing(4)
        for title,step in [('‹',-1),('›',1)]:
            b=button(title,lambda checked=False,n=step:self.timeline.step(n)); b.setToolTip('Fotogramma precedente' if step<0 else 'Fotogramma successivo'); row.addWidget(b)
        self.clock=text('00:00.000',True); self.clock.setWordWrap(False); row.addWidget(self.clock); row.addStretch()
        zoom_tools=QWidget(); zr=QHBoxLayout(zoom_tools); zr.setContentsMargins(0,0,0,0); zr.setSpacing(4)
        zr.addWidget(text('Zoom timeline',True)); zr.addWidget(button('−',lambda:self.timeline.set_zoom(max(1,self.timeline.zoom//2))))
        self.zoom_value=text('1×',True); self.zoom_value.setMinimumWidth(32); self.zoom_value.setAlignment(Qt.AlignmentFlag.AlignCenter); zr.addWidget(self.zoom_value)
        zr.addWidget(button('+',lambda:self.timeline.set_zoom(self.timeline.zoom*2))); zr.addWidget(button('Ripristina taglio',self.reset_trim)); self.timeline.zoomChanged.connect(self.zoom_changed)
        self.timeline_bar=ResponsiveBar(transport,self.length,zoom_tools); cl.addWidget(self.timeline_bar)
        lay.addWidget(self.controls,1)
        export_panel=QFrame(); export_panel.setObjectName('panel'); ex=QVBoxLayout(export_panel); ex.setContentsMargins(8,6,8,6); ex.setSpacing(5)
        opts=QHBoxLayout(); opts.setSpacing(6); heading=text('Esportazione'); heading.setObjectName('strong'); opts.addWidget(heading); opts.addStretch(); opts.addWidget(text('MP4 · 1080 × 1920',True)); self.fps=QComboBox(); self.fps.addItems(['30 FPS','60 FPS']); opts.addWidget(self.fps); self.audio=QCheckBox('Esporta audio'); self.audio.setToolTip('Mantieni la traccia audio del video sorgente'); opts.addWidget(self.audio); ex.addLayout(opts)
        destination=QHBoxLayout(); destination.setSpacing(6); destination.addWidget(text('Cartella',True))
        self.folder_label=text('',True); self.folder_label.setWordWrap(False); self.folder_label.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed); destination.addWidget(self.folder_label,1)
        self.change_folder=QPushButton('Modifica…'); destination.addWidget(self.change_folder); ex.addLayout(destination)
        actions=QHBoxLayout(); self.export=button('Esporta video',self.begin_export); self.export.setObjectName('primary'); self.export.setMinimumHeight(32); actions.addWidget(self.export,1)
        self.cancel=button('Annulla export',self.cancel_export); self.cancel.setEnabled(False); self.cancel.hide(); actions.addWidget(self.cancel); ex.addLayout(actions); lay.addWidget(export_panel)
        self.status_panel=QFrame(); self.status_panel.setObjectName('panel'); status_layout=QVBoxLayout(self.status_panel); status_layout.setContentsMargins(10,6,10,6); status_layout.setSpacing(4)
        row=QHBoxLayout(); self.status=text('Pronto.',True); self.status.setWordWrap(False); self.status.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed); row.addWidget(self.status,1); self.percent=text('',True); row.addWidget(self.percent); status_layout.addLayout(row)
        self.progress=QProgressBar(); self.progress.setRange(0,100); self.progress.setValue(0); self.progress.setTextVisible(False); self.progress.setFixedHeight(6); status_layout.addWidget(self.progress)
        self.show_file=button('Mostra file',self.show_export); self.show_file.setEnabled(False); self.show_file.hide(); status_layout.addWidget(self.show_file,0,Qt.AlignmentFlag.AlignLeft); lay.addWidget(self.status_panel)
        self.progress.valueChanged.connect(lambda value:self.percent.setText(f'{value}%' if value else ''))
        self.timer=QTimer(self); self.timer.setSingleShot(True); self.timer.setInterval(105); self.timer.timeout.connect(self.request_preview)
        self.audio.toggled.connect(self.edited); self.fps.currentIndexChanged.connect(self.edited); self.fps.currentIndexChanged.connect(self.trim_changed); self.controls.setEnabled(False); self.fps.setEnabled(False); self.audio.setEnabled(False); self.export.setEnabled(False); self.update_labels(); self.refresh_overlay_controls()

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
        self.workspace_active=False; self.stop_preview(); self.remember()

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
            if path in self.sources:
                try:
                    self.sources[path]['project'].check_source()
                except (ValueError,OSError) as exc:
                    self.import_errors.append(f'{Path(path).name} · {exc} Riapri Social Studio per ricaricare la sorgente.')
                else:
                    self.import_last=path
                continue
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
                    try: self.sources[path]=self.load_work(path,meta)
                    except OSError as exc:
                        self.import_errors.append(str(exc)); self.next_import(); return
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

    def select_source(self,idx):
        if idx<0:return
        self.stop_preview()
        self.remember()
        self.frame_index=None; self.timeline.idx=None; self.timeline.update()
        self.source=self.files.itemData(idx)
        state=self.sources[self.source]
        self.meta=state['meta']; self.project=state['project']
        self.preview.reset(); self.preview.has_audio=self.meta['audio']
        self.preview.listen=state['listen']
        self.controls.setEnabled(False); self.set_editable(False)
        self.fps.setEnabled(False); self.audio.setEnabled(False)
        self.saved.setText(state['notice'])
        self.saved.setToolTip(state['notice'])
        self.trim_changed()
        self.index_source(state)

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
        self.edited(); self.update_labels()
        if not self.loading and self.meta and self.workspace_active:
            self.stop_preview(); self.timer.start()

    def index_source(self,state):
        for p in (self.index_proc,self.thumb_proc):
            if p is not None and p.state()!=QProcess.ProcessState.NotRunning: p.kill()
        self.thumb_timer.stop()
        self.index_proc=self.thumb_proc=None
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
        self.frame_index=idx
        for spin in (self.start,self.end):spin.setRange(0,idx.end)
        self.controls.setEnabled(True); self.fps.setEnabled(True)
        self.audio.setEnabled(self.meta['audio'])
        self.info.setText(self.media_info())
        self.apply_cut()
        state['notice']=''

    def media_info(self):
        return f"{self.meta['width']} × {self.meta['height']} · {self.frame_index.count} frame"

    def zoom_changed(self,z):
        self.zoom_value.setText(f'{z}×')
        self.schedule_thumbs()
        self.edited()

    def strip_key(self):
        return self.source,round(self.timeline.left,6),round(self.timeline.span(),6)

    def schedule_thumbs(self):
        if not self.frame_index or self.stopped:return
        key=self.strip_key()
        if self.timeline.thumb_key==key:return
        self.timeline.thumbs=[]; self.timeline.thumb_key=key
        self.timeline.update()
        if self.thumb_proc is not None:
            self.thumb_proc.kill(); self.thumb_proc=None
        self.thumb_timer.stop()
        if key in self.strips:
            self.strips.move_to_end(key)
            self.timeline.thumbs=self.strips[key]
        else:
            self.thumb_timer.start()

    def load_thumbnails(self):
        if not self.frame_index or self.stopped:return
        key=self.strip_key()
        source,left,span=key
        w,h=96,54
        n=min(16,max(1,self.frame_index.nearest(left+span)-self.frame_index.nearest(left)))
        # A long clip should never be decoded in full just for thumbnails.
        sparse=span>25
        thumbs=[]
        def sample():
            if self.stopped or key!=self.timeline.thumb_key:return
            p=QProcess(self); self.thumb_proc=p
            def finish(code,status):
                raw=bytes(p.readAllStandardOutput()); p.deleteLater()
                if self.thumb_proc is not p:return
                self.thumb_proc=None
                if self.stopped or key!=self.timeline.thumb_key:return
                size=w*h*3
                if code==0 and len(raw)>=size:
                    thumbs.extend(QImage(raw[i:i+size],w,h,w*3,QImage.Format.Format_RGB888).copy()
                                  for i in range(0,len(raw)-size+1,size))
                else: thumbs.append(None)
                if sparse and len(thumbs)<n:
                    sample()
                else:
                    self.strips[key]=thumbs
                    if len(self.strips)>12:self.strips.popitem(last=False)
                    self.timeline.thumbs=thumbs; self.timeline.update()
            p.finished.connect(finish)
            p.errorOccurred.connect(lambda e:finish(-1,QProcess.ExitStatus.CrashExit) if e==QProcess.ProcessError.FailedToStart else None)
            start=left+span*len(thumbs)/n
            rate='' if sparse else f'fps={n/max(span,.000001):.9f}:start_time=0,'
            p.start(tool('ffmpeg'),['-v','error','-nostdin','-threads','1','-filter_threads','1',
                '-ss',f'{start:.6f}','-protocol_whitelist','file','-i',source,
                '-map',f"0:{self.meta['index']}",'-vf',rate+f'scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2',
                '-frames:v',str(1 if sparse else n),'-an','-pix_fmt','rgb24','-f','rawvideo','pipe:1'])
        sample()

    def timeline_changed(self,a,b,p):
        if not self.frame_index:return
        self.start.setValue(self.frame_index.time(a)); self.end.setValue(self.frame_index.time(b)); self.seek.setValue(p); self.update_clock(); self.trim_changed(); self.update_overlay_track(); self.schedule_thumbs(); self.edited()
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
        self.length.setText(f'   {stamp(self.start.value())} – {stamp(self.end.value())} · {duration:.3f} s' if n else 'Nessun intervallo selezionato'); self.length.setToolTip(f'{n} fotogrammi sorgente'); self.timeline_bar.reflow(self.timeline_bar.width()); self.refresh_overlay_controls()
        self.export.setEnabled(bool(self.frame_index and duration>=1/(30 if self.fps.currentIndex()==0 else 60)-1e-6 and not self.busy))
    def edit_creator(self):
        d=QDialog(self); d.setWindowTitle('Profilo creator'); l=QVBoxLayout(d); photo=[self.creator_photo]; handle=QLineEdit(self.creator_handle); cta=QLineEdit(self.creator_cta); pic=button('Scegli foto profilo…',lambda:choose()); l.addWidget(text('Scegli una foto o inserisci un testo. Il profilo resterà salvato sul Mac.',True)); l.addWidget(pic); l.addWidget(text('Username (facoltativo)')); l.addWidget(handle); l.addWidget(text('Invito all’azione (facoltativo)')); l.addWidget(cta)
        if photo[0] and Path(photo[0]).is_file():pic.setText('Cambia foto profilo…')
        def choose():
            p,_=QFileDialog.getOpenFileName(d,'Foto profilo','','Immagini (*.png *.jpg *.jpeg *.webp)');
            if p: photo[0]=p; pic.setText(Path(p).name)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel); buttons.accepted.connect(d.accept); buttons.rejected.connect(d.reject); l.addWidget(buttons)
        if d.exec()!=QDialog.DialogCode.Accepted:return
        try:
            if not (Path(photo[0]).is_file() or handle.text()[:35].strip() or cta.text()[:35].strip()):
                raise ValueError('Scegli una foto o inserisci un testo per il tuo Seguimi.')
            if photo[0] and photo[0]!=self.creator_photo:
                from PIL import Image,ImageOps
                dest=Path.home()/'Library/Application Support/LocalYTD/creator.png'; dest.parent.mkdir(parents=True,exist_ok=True)
                with Image.open(photo[0]) as src: img=ImageOps.exif_transpose(src).convert('RGBA'); img.thumbnail((1024,1024))
                img.save(dest); self.creator_photo=str(dest)
            self.creator_handle=handle.text()[:35]; self.creator_cta=cta.text()[:35]
            for k,v in [('photo',self.creator_photo),('handle',self.creator_handle),('cta',self.creator_cta)]:self.creator_settings.setValue('creator/'+k,v)
            self.creator_settings.sync(); self.follow_paths.pop(3,None); self.badge_frames.clear(); self.choose_mode(3); self.overlay_changed()
        except Exception as e: QMessageBox.warning(self,'Profilo',str(e))
    def import_overlay(self):
        p,_=QFileDialog.getOpenFileName(self,'Importa overlay','','Overlay (*.mov *.mp4 *.webm *.png *.jpg *.jpeg *.webp)')
        if not p:return
        self.stills.clear(); self.overlay_external=p; self.saved_overlay=p; self.creator_settings.setValue('creator/external',p); self.choose_mode(2)
        if Path(p).suffix.lower() not in ('.png','.jpg','.jpeg','.webp'):
            def ready(meta,error):
                if self.overlay_external==p and self.overlay_mode==2 and not error:
                    self.saved_overlay_duration=min(120,meta['duration']); self.creator_settings.setValue('creator/external_duration',self.saved_overlay_duration); self.ov_controls['duration'].setValue(self.saved_overlay_duration)
                elif error and self.overlay_external==p and self.overlay_mode==2: self.info.setText('Overlay non valido: '+error); self.choose_mode(0)
            self.run_probe(p,ready)
    def overlay_spec(self):
        return self.spec(self.capture())

    def manual_start(self,value):
        self.anchor.setCurrentIndex(0)
        self.ov_controls['start'].setValue(value)

    def overlay_at_cursor(self):
        if self.frame_index:
            self.manual_start(max(0,self.frame_index.time(self.seek.value())-self.start.value()))

    def zoom_canvas(self,step):
        overlay=self.panels.currentIndex()==1 and self.overlay_mode
        target=self.ov_controls['scale'] if overlay else self.sliders['zoom']
        target.setValue(target.value()+step*3)

    def move_overlay(self,dx,dy):
        if not self.frame_index:return
        if self.panels.currentIndex()==1 and self.overlay_mode:
            scale=self.ov_controls['scale'].value()/100
            for key,d,ratio in [('x',dx,440/1080),('y',dy,640/1920)]:
                control=self.ov_controls[key]
                control.blockSignals(True)
                control.setValue(control.value()+100*d/max(.15,1-ratio*scale))
                control.blockSignals(False)
            if self.overlay_mode==3:
                self.draw_follow()
                self.remember_follow()
                self.edited()
                if self.details.isChecked():self.refresh_overlay_controls()
            else:self.overlay_changed()
        else:
            ratio=self.meta['width']/self.meta['height']*16/9
            zoom=self.sliders['zoom'].value()/100
            for key,d,size in [('x',dx,min(1,ratio)*zoom),('y',dy,min(1,1/ratio)*zoom)]:
                if abs(size-1)<.001:continue
                slider=self.sliders[key]
                slider.setValue(round(slider.value()+200*d/abs(1-size)))

    def update_overlay_track(self):
        if self.preview.drag_pos is None:self.preview.setCursor(Qt.CursorShape.OpenHandCursor)
        self.timeline.overlay=self.capture().timing() if self.overlay_mode else None
        self.timeline.update()

    def sync_overlay_slider(self,key):
        self.overlay_changed()

    def has_profile(self):
        return bool(Path(self.creator_photo).is_file() or self.creator_handle.strip() or self.creator_cta.strip())

    def choose_mode(self,mode):
        if self.loading:return
        if mode not in (0,2,3):raise ValueError('Overlay non disponibile.')
        if mode==3 and not self.has_profile():
            self.edit_creator()
            self.show_overlay_fields()
            return
        self.overlay_mode=mode
        self.loading=True
        try:
            if mode:
                cut=self.last_state if mode==3 else Cut(0,4,mode=mode)
                pos=cut.anchor
                if mode==3 and pos==0 and cut.values['start']+cut.values['duration']>self.end.value()-self.start.value()+1e-6:
                    pos=2
                self.anchor.setCurrentIndex(pos)
                for k,v in cut.values.items():self.ov_controls[k].setValue(v)
                if mode==2:self.ov_controls['duration'].setValue(self.saved_overlay_duration)
        finally:self.loading=False
        self.overlay_changed(remember=False)
        if mode==3 and not self.playing:self.locate_follow()

    def show_overlay_fields(self,*_):
        mode=self.overlay_mode
        self.modes.setExclusive(False)
        for b in self.modes.buttons():b.setChecked(self.modes.id(b)==mode)
        self.modes.setExclusive(True)
        self.file_note.setVisible(mode==2)
        if mode==2:self.file_note.setText(Path(self.overlay_external or '').name)
        self.overlay_panel.setVisible(bool(mode))
        self.anchor.setVisible(mode==3)
        self.overlay_cursor.setVisible(bool(mode) and (mode==2 or self.anchor.currentIndex()==0))
        self.locate.setVisible(mode==3)
        for key,widgets in self.fields.items():
            visible=key=='scale' or mode==2 or self.details.isChecked()
            if key=='start':visible=mode==2 or self.anchor.currentIndex()==0
            for w in widgets:w.setVisible(visible)

    def locate_follow(self):
        if not self.frame_index:return
        start,span=self.capture().timing()
        t=self.start.value()+start
        if t>=self.end.value():return
        t+=min(span*.6,(self.end.value()-t)*.6)
        self.timeline.set_play(min(self.timeline.b-1,self.frame_index.nearest(t)))
        self.timeline.step(0)

    def remember_follow(self):
        if self.loading or not self.frame_index:return
        c=self.capture()
        if c.mode!=3:return
        self.last_state=c
        self.follow_pending=dict(values=c.values,anchor=c.anchor,mode=c.mode)

    def draw_follow(self,t=None):
        if self.overlay_mode!=3 or not self.frame_index:
            self.preview.set_badge(); return
        c=self.capture()
        start,duration=c.timing()
        if t is None:t=self.frame_index.time(self.seek.value())
        age=t-c.start-start
        if age<0 or age>=duration or t>=c.end:
            self.preview.set_badge(); return
        try:
            ov=self.spec(c)
            n=min(119,int((age+1e-6)*120/duration))
            frame=Path(ov.path).with_name(f'{n:03}.png')
            if frame not in self.badge_frames:
                layer=QPixmap(str(frame))
                if layer.isNull():raise ValueError('Fotogramma Seguimi mancante')
                self.badge_frames[frame]=layer
                if len(self.badge_frames)>20:self.badge_frames.popitem(last=False)
            self.preview.set_badge(self.badge_frames[frame],ov.scale,ov.x,ov.y,ov.opacity)
        except (ValueError,OSError) as exc:
            self.info.setText(str(exc)); self.preview.set_badge()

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
        self.show_overlay_fields()
        mode=self.overlay_mode
        if not mode:msg='Il tuo profilo mantiene posizione, tempi e dimensioni.' if self.has_profile() else 'Premi «Il mio Seguimi» per creare il profilo.'
        elif mode==2:msg='Trascina per spostare il file sul video.'
        elif self.capture().truncated():msg='Sequenza tagliata. Scegli «Alla fine» per mantenerla completa.'
        else:
            start,span=self.capture().timing()
            msg=f'{start:.2f} – {start+span:.2f} s   ·   Trascina sul video'
            if span<self.ov_controls['duration'].value():msg+='   ·   Accelerata'
        self.overlay_hint.setText(msg)

    def reset_overlay(self):
        self.loading=True
        try:
            for k,v in [('scale',100),('x',50),('y',50)]:self.ov_controls[k].setValue(v)
        finally:self.loading=False
        self.overlay_changed()

    def overlay_changed(self,*_,remember=True):
        if self.loading or not hasattr(self,'timeline'):return
        mode=self.overlay_mode
        was_external=self.previous_mode==2
        self.previous_mode=mode
        self.refresh_overlay_controls(); self.update_overlay_track()
        if remember:self.remember_follow()
        self.edited()
        if self.meta and self.workspace_active:
            self.draw_follow()
            if mode==2 or was_external:
                self.stop_preview(); self.timer.start()

    def monitor_changed(self,value):
        if not self.source:return
        self.sources[self.source]['listen']=value
        if self.playing:self.monitor.set_listen(value)

    def show_transport(self,playing):
        self.playing=playing; self.preview.playing=playing
        self.preview.refresh()
        if not playing:self.monitor.stop()

    def stop_preview(self):
        self.timer.stop(); self.show_transport(False)
        p,self.preview_proc=self.preview_proc,None
        if p is not None and p.state()!=QProcess.ProcessState.NotRunning: p.kill()

    def toggle_play(self):
        if self.playing:
            self.stop_preview(); self.edited(); self.timer.start(); return
        if not self.frame_index:return
        if self.seek.value()>=self.timeline.b-1 or self.seek.value()<self.timeline.a:
            self.seek.setValue(self.timeline.a); self.timeline.set_play(self.timeline.a)
        self.request_preview(playing=True)

    def request_preview(self,playing=False):
        if self.stopped or not self.meta or not self.frame_index or not self.workspace_active:return
        self.stop_preview()
        try:
            start=self.frame_index.time(self.seek.value())
            mode=self.overlay_mode
            self.previous_mode=mode
            if mode==3:self.overlay_spec()
            self.draw_follow(start)
            if playing:
                self.show_transport(True)
                self.monitor.start(start)
                return
            ov=self.overlay_spec() if mode==2 else None
            cache_key=(self.source,start,self.framing(),ov,self.start.value() if ov else 0)
            if cache_key in self.stills:
                self.stills.move_to_end(cache_key)
                self.preview.update_frame(self.stills[cache_key]);return
            args=preview_args(self.source,self.meta,self.framing(),start,False,ov,self.start.value(),540)
            ffmpeg=tool('ffmpeg')
        except Exception as exc:
            self.show_transport(False)
            self.info.setText('Anteprima non disponibile · '+str(exc));return
        p=QProcess(self);self.preview_proc=p
        def finished(code,status):
            if self.preview_proc is p:
                self.preview_proc=None
                data=bytes(p.readAllStandardOutput())
                if code==0 and len(data)==540*960*3:
                    frame=QImage(data,540,960,1620,QImage.Format.Format_RGB888).copy()
                    self.stills[cache_key]=frame
                    if len(self.stills)>12:self.stills.popitem(last=False)
                    self.preview.update_frame(frame)
                    self.info.setText(self.media_info())
                else:
                    self.info.setText('Anteprima non disponibile')
                    self.info.setToolTip(bytes(p.readAllStandardError()).decode(errors='replace')[-1000:])
            p.deleteLater()
        p.finished.connect(finished)
        p.errorOccurred.connect(lambda err:finished(-1,None) if err==QProcess.ProcessError.FailedToStart else None)
        p.start(ffmpeg,args)

    def begin_export(self):
        if not self.frame_index or self.busy or self.stopped:return
        self.stop_preview()
        self.remember()
        cut=self.capture()
        if cut.truncated():
            msg='Il Seguimi sarà tagliato. Scegli «Alla fine» per mantenerlo completo. Esportare comunque?'
            if QMessageBox.question(self,'Sequenza incompleta',msg,QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
        try:
            project=self.project
            project.check_source()
            tool('ffprobe'); ffmpeg=tool('ffmpeg')
            dest=Path(self.folder()).expanduser()
            dest.mkdir(parents=True,exist_ok=True)
            self.stage=Path(tempfile.mkdtemp(prefix='.vertical-edit-',dir=dest))
            stem=Path(self.source).stem.encode('utf-8')[:120].decode('utf-8',errors='ignore')
            start,end,fps=cut.start,cut.end,cut.fps
            output=self.stage/f'{stem}_9x16_{round(start*1000)}-{round(end*1000)}.mp4'
            audio=cut.audio and self.meta['audio']
            args=export_args(self.source,self.meta,cut.framing,start,end,output,fps,audio,self.spec(cut))
        except Exception as exc:
            self.clean_stage()
            QMessageBox.warning(self,'Esportazione',str(exc))
            return
        self.cancelled=False
        self.export.setEnabled(False); self.cancel.setEnabled(True); self.cancel.show()
        self.progress.setValue(0)
        self.set_status('Esportazione in corso…','active')
        p=QProcess(self); self.export_proc=p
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
                if self.cancelled or self.stopped:
                    self.progress.setValue(0); self.set_status('Esportazione annullata.')
                    return
                if error:raise RuntimeError(error)
                project.check_source()
                final=publish(output,dest)
                self.last_export=str(final)
                self.show_file.setEnabled(True); self.show_file.show()
                self.progress.setValue(100); self.set_status('✓ Esportato · '+final.name,'done')
            except Exception as exc:
                self.progress.setValue(0); self.set_status('Esportazione non riuscita · '+str(exc),'error')
            finally:
                self.clean_stage(); self.trim_changed()
        def finish(code,status):
            if self.export_proc is not p: return
            progress(); stderr(); self.export_proc=None; p.deleteLater()
            if self.cancelled or self.stopped: complete(); return
            if code!=0 or status!=QProcess.ExitStatus.NormalExit:
                complete(errors.decode(errors='replace').strip() or 'FFmpeg non riuscito'); return
            self.set_status('Verifica del video…','active')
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
        self.remember(); self.thumb_timer.stop(); self.stopped=True; self.stop_preview()
        # Include preview jobs already being stopped during slider changes.
        if self.busy: self.cancel_export()
        self.import_pending.clear()
        for p in self.findChildren(QProcess):
            if p.state()!=QProcess.ProcessState.NotRunning: p.kill(); p.waitForFinished(1500)
        self.clean_stage()
        self.monitor.close()
