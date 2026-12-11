"""Per-video edits and explicit, app-wide initial values."""
from pathlib import Path
from datetime import datetime
import logging
from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (QHBoxLayout,QVBoxLayout,QListWidget,QListWidgetItem,
    QDialog,QAbstractItemView,QPushButton,QMessageBox,QLabel,QSizePolicy)
from studio_project import Cut, Defaults, Drafts, signature, read_last_follow
from overlay import cached_sequence


class Work:
    def setup_work(self,files,layout,draft_dir):
        self.project = None
        self.drafts = Drafts(draft_dir)
        self.defaults = Defaults(self.drafts.root)
        self.dirty = {}
        self.save_timer = QTimer(self)
        self.save_timer.setSingleShot(True)
        self.save_timer.setInterval(600)
        self.save_timer.timeout.connect(self.flush_work)
        self.recent_btn = QPushButton('Bozze')
        self.recent_btn.clicked.connect(self.recent_work)
        files.addWidget(self.recent_btn)
        self.config_btn = QPushButton('Usa come predefiniti')
        self.config_btn.setToolTip('Salva inquadratura, overlay, ascolto, audio e fps per i nuovi video. I tagli restano nella bozza.')
        self.config_btn.clicked.connect(self.save_defaults)
        self.config_btn.setEnabled(False)
        files.addWidget(self.config_btn)
        self.last_follow=self.drafts.root.parent/'ultimo_seguimi.json'
        self.follow_pending=None
        self.last_state=None
        if self.last_follow.is_file():
            try:
                self.last_state=read_last_follow(self.last_follow)
            except (OSError,ValueError,TypeError,KeyError):
                logging.getLogger('YTD').warning('Ultimo Seguimi non leggibile')
        # First upgrade: recover the latest customized 3.3 placement, not the
        # last imported video or a newly centered copy of the user's profile.
        if self.last_state is None:
            for _,path,rev in self.drafts.recent():
                try:
                    old=self.drafts.read(self.drafts.file(path,rev)).current
                    if old.mode==3:
                        self.last_state=old
                        break
                except (ValueError,TypeError,KeyError,OSError,OverflowError):
                    continue
        if self.last_state is None:
            try:
                default,_=self.defaults.load(4.)
                if default.mode==3:self.last_state=default
            except (OSError,ValueError,TypeError,KeyError):pass
        if self.last_state is None:self.last_state=Cut(0,4,mode=3,anchor=2)
        self.saved = QLabel('')
        self.saved.setObjectName('muted')
        self.saved.setSizePolicy(QSizePolicy.Policy.Preferred,QSizePolicy.Policy.Fixed)
        self.saved.setMinimumWidth(75)
        self.saved.setMaximumWidth(140)
        self.meta_row.addWidget(self.saved)
        self.set_editable(False)

    def set_editable(self,ready):
        self.config_btn.setEnabled(ready)

    def load_work(self,path,meta):
        project,notice = self.drafts.open(path,meta['duration'])
        try:
            default,listen = self.defaults.load(meta['duration'])
            if not notice:
                if default.mode==3:
                    default.values=self.last_state.values.copy()
                    default.anchor=self.last_state.anchor
                    if default.truncated():default.anchor=2
                project.draft = default
                if default.mode == 2 and not Path(default.external).is_file():
                    default.mode = 0
                    notice = 'Overlay predefinito assente'
        except (ValueError,TypeError,OSError,KeyError,OverflowError):
            listen = False
            notice = 'Config illeggibile · controlla le impostazioni'
        if project.draft.mode==3 and not self.has_profile():
            project.draft.mode=0
            notice='Profilo assente · configura Il mio Seguimi'
        return dict(meta=meta,project=project,notice=notice,listen=listen)

    def save_defaults(self):
        if not self.frame_index:
            return
        try:
            cut = self.capture()
            if cut.mode == 2 and not Path(cut.external).is_file():
                raise ValueError('Scegli un file overlay esistente.')
            self.defaults.save(cut,self.preview.listen)
            self.set_status('✓ Predefiniti salvati per i nuovi video. Le bozze restano invariate.')
            self.status.setToolTip(str(self.defaults.path))
        except (ValueError,OSError) as exc:
            QMessageBox.warning(self,'Predefiniti',str(exc))

    def recent_work(self):
        self.flush_work()
        dialog=QDialog(self)
        dialog.setWindowTitle('Bozze')
        dialog.resize(510,330)
        box=QVBoxLayout(dialog)
        entries=QListWidget()
        entries.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        box.addWidget(entries)
        empty=QLabel('Nessuna bozza salvata')
        box.addWidget(empty)
        row=QHBoxLayout()
        remove=QPushButton('Elimina bozza')
        remove.setAutoDefault(False)
        close=QPushButton('Chiudi')
        open_btn=QPushButton('Apri')
        open_btn.setDefault(True)
        row.addWidget(remove);row.addStretch();row.addWidget(close);row.addWidget(open_btn)
        box.addLayout(row)
        def selection():
            return [item.data(Qt.ItemDataRole.UserRole) for item in entries.selectedItems()]
        def update():
            selected=selection()
            open_btn.setEnabled(len(selected)==1 and selected[0][2])
            remove.setEnabled(bool(selected))
            remove.setText('Elimina bozza' if len(selected)<2 else f'Elimina {len(selected)} bozze')
        def populate():
            entries.clear()
            for when,path,rev in self.drafts.recent():
                try:available=signature(path)==rev
                except OSError:available=False
                title=Path(path).name+'   ·   '+datetime.fromtimestamp(when).strftime('%d/%m/%Y %H:%M')
                item=QListWidgetItem(title if available else title+'   ·   Sorgente assente o cambiata')
                item.setToolTip(path)
                item.setData(Qt.ItemDataRole.UserRole,(path,rev,available))
                entries.addItem(item)
            empty.setVisible(entries.count()==0)
            if entries.count():entries.setCurrentRow(0)
            update()
        def restore(*_):
            if open_btn.isEnabled():
                path=selection()[0][0]
                dialog.accept()
                self.add_files([path])
        def delete():
            selected=selection()
            if not selected:return
            msg='Eliminare le bozze selezionate e le relative copie di recupero? I video originali e gli export resteranno intatti.'
            if QMessageBox.question(dialog,'Elimina bozze',msg,QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
                                     QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
            try:
                for path,rev,_ in selected:self.delete_draft(path,rev)
            except OSError as exc:QMessageBox.warning(dialog,'Bozze',str(exc))
            populate()
        entries.itemSelectionChanged.connect(update)
        entries.itemDoubleClicked.connect(restore)
        close.clicked.connect(dialog.reject)
        open_btn.clicked.connect(restore)
        remove.clicked.connect(delete)
        populate()
        dialog.exec()
        dialog.deleteLater()

    def delete_draft(self,path,rev):
        self.drafts.delete(path,rev)
        state=self.sources.get(path)
        if not state or state['project'].revision!=rev:return
        self.dirty.pop(path,None)
        if path==self.source:self.stop_preview()
        try:
            fresh=self.load_work(path,state['meta']) if signature(path)==rev else None
        except OSError:fresh=None
        if fresh is None:
            state['project'].draft=Cut(0.,state['meta']['duration'])
        else:
            state.update(fresh)
        if path==self.source:
            self.project=state['project']
            self.preview.listen=state['listen']
            if self.frame_index:self.apply_cut()
            self.saved.setText('')
            self.set_status('Bozza eliminata. Il video originale è intatto.')

    def reset_defaults(self):
        if QMessageBox.question(self,'Impostazioni di editing',
                'Ripristinare i valori iniziali per i nuovi video? Le bozze resteranno intatte.')!=QMessageBox.StandardButton.Yes:
            return
        try:
            self.defaults.path.unlink(missing_ok=True)
            self.set_status('Valori iniziali ripristinati per i nuovi video.')
        except OSError as exc:
            QMessageBox.warning(self,'Predefiniti',str(exc))

    def capture(self):
        return Cut(self.start.value(),self.end.value(),self.seek.value(),self.framing(),
                   self.overlay_mode,(self.overlay_external or '') if self.overlay_mode==2 else '',
                   {k:s.value() for k,s in self.ov_controls.items()},self.anchor.currentIndex(),
                   30 if self.fps.currentIndex()==0 else 60,self.audio.isChecked(),self.timeline.zoom)

    def edited(self,*_):
        if self.loading or not self.frame_index or not self.project or self.stopped:
            return
        proj = self.project
        proj.update(self.capture())
        self.dirty[proj.path] = proj
        self.saved.setText('Salvataggio…')
        if not self.save_timer.isActive():
            self.save_timer.start()

    def flush_work(self):
        self.save_timer.stop()
        if self.follow_pending is not None:
            import json
            try:
                self.last_follow.parent.mkdir(parents=True,exist_ok=True)
                self.drafts.atomic(self.last_follow,json.dumps(self.follow_pending).encode())
                self.follow_pending=None
            except OSError as exc:
                self.set_status('Ultimo Seguimi non salvato · '+str(exc),'error')
        for path,proj in list(self.dirty.items()):
            try:
                self.drafts.save(proj)
                del self.dirty[path]
                if proj is self.project:
                    self.saved.setText('Salvato ✓')
                    self.saved.setToolTip('Bozza salvata sul Mac')
            except (ValueError,OSError) as exc:
                logging.getLogger('YTD').exception('Cannot save draft')
                self.saved.setText('Salvataggio fallito')
                self.saved.setToolTip(str(exc))
        return not self.dirty

    def remember(self):
        if self.frame_index and self.project:
            current=self.capture()
            if current!=self.project.current:
                from dataclasses import replace
                if (replace(current,position=self.project.current.position)!=self.project.current or
                        self.drafts.file(self.project.path,self.project.revision).exists()):
                    self.edited()
            self.flush_work()

    def apply_cut(self):
        cut = self.project.current
        idx = self.frame_index
        self.stop_preview()
        self.loading = True
        try:
            f = cut.framing
            for key in self.sliders:
                self.sliders[key].setValue(round(getattr(f,key)*(1 if key=='blur' else 100)))
            self.overlay_external = cut.external or (self.saved_overlay if cut.mode!=2 and Path(self.saved_overlay).is_file() else None)
            self.overlay_mode=cut.mode
            self.anchor.setCurrentIndex(cut.anchor)
            for k,v in cut.values.items():
                self.ov_controls[k].setValue(v)
            self.fps.setCurrentIndex(int(cut.fps==60))
            self.audio.setChecked(cut.audio)
            self.timeline.reset(idx,idx.nearest(cut.start),idx.nearest(cut.end),cut.position)
            self.timeline.set_zoom(cut.zoom)
            self.seek.setRange(0,idx.count-1)
            self.update_labels()
            self.previous_mode=cut.mode
            self.show_overlay_fields()
            self.set_editable(True)
            self.timeline_changed(*self.timeline.snapshot())
        finally:
            self.loading=False
        self.schedule_thumbs()

    def spec(self,cut):
        mode=cut.mode
        if not mode:
            return None
        if mode==3:
            if mode not in self.follow_paths:
                photo=self.creator_photo if Path(self.creator_photo).is_file() else None
                self.follow_paths[mode]=cached_sequence(
                    self.drafts.root.parent/'CacheSeguimi',photo=photo,
                    handle=self.creator_handle,
                    cta=self.creator_cta)
            path=self.follow_paths[mode]
        else:
            path=cut.external
        if not path:
            raise ValueError('Importa prima un file overlay.')
        return cut.overlay(path)
