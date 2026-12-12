import sys

# Also works when launched from the packaged macOS application.
if len(sys.argv) > 1 and sys.argv[1] == '--worker':
    import os
    if sys.stdout is None: sys.stdout = os.fdopen(os.dup(1), 'w', buffering=1, encoding='utf-8')
    if sys.stderr is None: sys.stderr = os.fdopen(os.dup(2), 'w', buffering=1, encoding='utf-8')
    from yt_dlp import main
    main(sys.argv[2:])
    raise SystemExit(0)

import json, logging, subprocess, math
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from PySide6.QtCore import Qt, QThread, Signal, QSettings, QUrl, QTimer, QSize, QPointF, QRectF, QVariantAnimation, QEasingCurve
from PySide6.QtGui import QDesktopServices, QIcon, QPixmap, QImage, QActionGroup, QPainter, QPainterPath, QColor, QPen, QShortcut, QKeySequence
from PySide6.QtWidgets import (QApplication, QWidget, QLabel, QLineEdit, QComboBox, QPushButton,
    QProgressBar, QVBoxLayout, QHBoxLayout, QFileDialog, QMessageBox, QFrame, QButtonGroup,
    QMenu, QListWidget, QListWidgetItem, QTabWidget, QScrollArea, QSizePolicy, QLayout, QStackedWidget, QBoxLayout)
from engine import DownloadJob, canonical_url, platform_name, AuthenticationRequired
from preview import analyze, choices, thumbnail, direct_tiktok_allowed, UnsupportedVideo
from editor_ui import VideoEditor
from screen_recording import RecorderDialog

APP_NAME = 'Social Studio'
ICON_PATH = Path(__file__).resolve().parent / 'assets' / 'YTD.png'
LOG = Path.home() / 'Library/Logs/YTD/ytd.log'
LOG.parent.mkdir(parents=True, exist_ok=True)
logger = logging.getLogger('YTD'); logger.setLevel(logging.INFO)
handler = RotatingFileHandler(LOG, maxBytes=1_000_000, backupCount=2, encoding='utf-8')
handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s')); logger.addHandler(handler)

def log_gui_exception(exc_type,exc,tb):
    logger.error('GUI exception',exc_info=(exc_type,exc,tb))
sys.excepthook=log_gui_exception


class Worker(QThread):
    update = Signal(str,str); outcome = Signal(str,str,str)
    def __init__(self, item):
        super().__init__(); self.job = DownloadJob(item['url'],item['height'],item['mode'],item['folder'],self.update.emit,logger.info,item.get('safari',False))
    def run(self):
        try:
            logger.info('Download started: platform=%s mode=%s height=%s',platform_name(self.job.url),self.job.mode,self.job.height)
            r=self.job.run()
            if r:
                logger.info('Download completed and verified: %s',r[1]); self.outcome.emit('done',*r)
            else:
                logger.info('Download paused'); self.outcome.emit('paused','','')
        except AuthenticationRequired as e:
            logger.warning('Download authentication required: %s',e); self.outcome.emit('auth',str(e),'')
        except Exception as e:
            logger.exception('Download failed'); self.outcome.emit('error',str(e),'')

class PreviewWorker(QThread):
    result=Signal(str,object,bytes,str,bool,bool)
    def __init__(self,url,safari=False): super().__init__(); self.url=url; self.safari=safari
    def run(self):
        try:
            data=analyze(self.url,self.safari); self.result.emit(self.url,data,thumbnail(data,platform_name(self.url)),'',False,False)
        except Exception as e:
            logger.warning('Preview failed: %s',e); self.result.emit(self.url,None,b'',str(e),isinstance(e,UnsupportedVideo),isinstance(e,AuthenticationRequired))

def label(text='',name=''):
    w=QLabel(text); w.setTextFormat(Qt.TextFormat.PlainText); w.setWordWrap(True); w.setObjectName(name); return w

class QualityBox(QComboBox):
    def paintEvent(self,event):
        super().paintEvent(event)
        if not self.isEnabled():return
        painter=QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(self.palette().text(),1.5))
        x,y=self.width()-13,self.height()/2
        painter.drawLine(QPointF(x-4,y-2),QPointF(x,y+2))
        painter.drawLine(QPointF(x,y+2),QPointF(x+4,y-2))
        painter.end()


class DownloadPage(QWidget):
    """Use the width available after the navigation panel and scrollbar."""
    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,'panes'):
            wide=self.width()>=625
            self.panes.setDirection(QBoxLayout.Direction.LeftToRight if wide else QBoxLayout.Direction.TopToBottom)
            self.panes.setStretch(0,4 if wide else 1)
            self.panes.setStretch(1,3 if wide else 0)

class ResponsiveThumbnail(QLabel):
    """Keep the image proportional as the user resizes the preview card."""
    def __init__(self):
        super().__init__(''); self._source=QPixmap(); self.setObjectName('thumbnail')
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(96,78)
        self.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Expanding)
    def sizeHint(self): return QSize(96,54)
    def minimumSizeHint(self): return QSize(96,54)
    def clear(self):
        self._source=QPixmap(); super().clear()
    def set_source(self,pixmap):
        self._source=pixmap; self._scale_source()
    def _scale_source(self):
        if not self._source.isNull() and self.width()>0 and self.height()>0:
            super().setPixmap(self._source.scaled(self.size(),Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))
    def resizeEvent(self,event):
        super().resizeEvent(event); self._scale_source()

def button(text,slot,name=''):
    w=QPushButton(text); w.setObjectName(name); w.clicked.connect(slot); w.setCursor(Qt.CursorShape.PointingHandCursor); return w

def section():
    w=QFrame(); w.setObjectName('panel'); l=QVBoxLayout(w); l.setContentsMargins(10,6,10,6); l.setSpacing(4); return w,l

def shortpath(value):
    p=Path(value); home=Path.home()
    try: return '~/'+str(p.relative_to(home))
    except ValueError: return str(p)

def notify(title):
    if sys.platform=='darwin':
        # Static script, title passed as data, never interpolated into AppleScript.
        try: subprocess.Popen(['/usr/bin/osascript','-e','on run argv\n display notification (item 1 of argv) with title "Social Studio" subtitle "Download completato"\nend run',title[:160]],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        except OSError: logger.exception('Notification failed')

def chrome_icon(kind,color):
    pix=QPixmap(64,64); pix.fill(Qt.GlobalColor.transparent)
    painter=QPainter(pix); painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(64/24,64/24)
    pen=QPen(QColor(color),1.7); pen.setCapStyle(Qt.PenCapStyle.RoundCap); pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    if kind=='gear':
        path=QPainterPath()
        for i in range(32):
            a=2*math.pi*i/32-math.pi/2; r=10 if i%4 in (1,2) else 7.7
            pt=QPointF(12+r*math.cos(a),12+r*math.sin(a))
            if i==0: path.moveTo(pt)
            else: path.lineTo(pt)
        path.closeSubpath(); painter.drawPath(path); painter.drawEllipse(QPointF(12,12),3.2,3.2)
    elif kind in ('expand','collapse'):
        direction=1 if kind=='expand' else -1
        for center in (8,15):
            painter.drawLine(QPointF(center-2.5*direction,6),QPointF(center+3*direction,12)); painter.drawLine(QPointF(center+3*direction,12),QPointF(center-2.5*direction,18))
    elif kind=='video':
        painter.drawRoundedRect(QRectF(1.5,4.5,21,15),3,3)
        triangle=QPainterPath(); triangle.moveTo(10,9); triangle.lineTo(15,12); triangle.lineTo(10,15); triangle.closeSubpath()
        painter.fillPath(triangle,QColor(color))
    elif kind=='download':
        painter.drawLine(QPointF(12,3),QPointF(12,15)); painter.drawLine(QPointF(7,10),QPointF(12,15)); painter.drawLine(QPointF(12,15),QPointF(17,10)); painter.drawLine(QPointF(4,17),QPointF(4,21)); painter.drawLine(QPointF(4,21),QPointF(20,21)); painter.drawLine(QPointF(20,21),QPointF(20,17))
    else:
        painter.drawRoundedRect(QRectF(3,8,18,13),2,2); painter.drawLine(QPointF(3,13),QPointF(21,13)); painter.drawLine(QPointF(3,8),QPointF(20,3)); painter.drawLine(QPointF(8,6.5),QPointF(12,8)); painter.drawLine(QPointF(14,4.8),QPointF(18,6.5))
    painter.end(); return QIcon(pix)

class NavigationShell(QWidget):
    """Clip the sliding panel to the width actually reserved by the layout."""
    def resizeEvent(self,event):
        super().resizeEvent(event)
        panel=getattr(self,'panel',None)
        if panel is not None:
            panel.move(self.width()-panel.width(),0)
            panel.resize(panel.width(),self.height())

class Window(QWidget):
    def __init__(self):
        super().__init__(); self.setWindowTitle(APP_NAME); self.setMinimumSize(480,330); self.resize(540,430)
        self.settings=QSettings('LocalYTD','YTD'); self.folder=self.settings.value('folder',str(Path.home()/'Downloads/Social Downloader'))
        self.recorder=None
        self.worker=None; self.preview_worker=None; self.data=None; self.data_url=None; self.failed_url=None; self.preview_blocked=False; self.auth_needed=None; self.auth_url=None; self.closing=False; self.active=None; self.last=None; self.outcome=None; self.queue=[]; self.suspended=False
        try: self.history=json.loads(self.settings.value('history','[]')); assert isinstance(self.history,list)
        except (ValueError,TypeError,AssertionError): self.history=[]
        self.mode=self.settings.value('mode','mkv'); self.mode=self.mode if self.mode in ('mkv','mp4','m4a') else 'mkv'
        self.pref_height=int(self.settings.value('quality',0)); self.appearance=self.settings.value('appearance','auto'); self.notifications=self.settings.value('notifications',True,type=bool)
        # In-layout sidebar: clips its own contents while sliding; never overlaps the workspace.
        root=QHBoxLayout(self); root.setContentsMargins(0,0,0,0); root.setSpacing(0); root.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        self.nav_open=self.settings.value('navigation/expanded',False,type=bool)
        self.nav_width=188
        self.nav_shell=NavigationShell(); self.nav_shell.setObjectName('navShell'); self.nav_shell.setFixedWidth(self.nav_width if self.nav_open else 0)
        root.addWidget(self.nav_shell)
        self.nav_panel=QFrame(self.nav_shell); self.nav_panel.setObjectName('navPanel'); self.nav_panel.setFixedWidth(self.nav_width); self.nav_shell.panel=self.nav_panel
        nav=QVBoxLayout(self.nav_panel); nav.setContentsMargins(12,12,12,12); nav.setSpacing(7)
        header=QHBoxLayout(); header.setSpacing(5)
        logo=QLabel(); logo.setPixmap(QPixmap(str(ICON_PATH)).scaled(24,24,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation)); header.addWidget(logo)
        name=label('Social Studio','navBrand'); name.setWordWrap(False); header.addWidget(name,1)
        self.nav_close=button('',self.hide_navigation,'chrome'); self.nav_close.setFixedSize(26,28); self.nav_close.setIconSize(QSize(16,16)); self.nav_close.setToolTip('Comprimi barra laterale'); self.nav_close.setAccessibleName('Comprimi barra laterale'); header.addWidget(self.nav_close); nav.addLayout(header)
        nav.addSpacing(15)
        self.workspace_group=QButtonGroup(self); self.workspace_group.setExclusive(True)
        self.download_nav=button('Download',lambda:self.show_workspace(0),'workspace'); self.editing_nav=button('Editing',lambda:self.show_workspace(1),'workspace')
        for b in (self.download_nav,self.editing_nav):
            b.setCheckable(True); b.setMinimumHeight(36); b.setIconSize(QSize(17,17)); self.workspace_group.addButton(b); nav.addWidget(b)
        nav.addStretch(1); self.download_nav.setChecked(True); self.nav_shell.setVisible(self.nav_open)
        content=QWidget(); content.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Expanding); root.addWidget(content,1)
        outer=QVBoxLayout(content); outer.setContentsMargins(12,8,12,9); outer.setSpacing(5); outer.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        top=QHBoxLayout(); top.setSpacing(4)
        self.nav_button=button('',self.open_navigation,'chrome'); self.nav_button.setFixedSize(30,28); self.nav_button.setIconSize(QSize(18,18)); self.nav_button.setToolTip('Espandi barra laterale'); self.nav_button.setAccessibleName('Espandi barra laterale'); self.nav_button.setVisible(not self.nav_open)
        top.addWidget(self.nav_button); top.addStretch(1)
        self.record_button=button('Registra schermo',self.open_recorder); self.record_button.setMinimumHeight(28); top.addWidget(self.record_button)
        self.pref_button=button('',self.preferences,'chrome'); self.pref_button.setFixedSize(30,28); self.pref_button.setIconSize(QSize(18,18)); self.pref_button.setToolTip('Impostazioni'); self.pref_button.setAccessibleName('Impostazioni'); top.addWidget(self.pref_button); outer.addLayout(top)
        self.nav_animation=QVariantAnimation(self); self.nav_animation.setDuration(170); self.nav_animation.setEasingCurve(QEasingCurve.Type.InOutCubic); self.nav_animation.valueChanged.connect(self.set_navigation_width); self.nav_animation.finished.connect(self.navigation_finished)
        self.nav_shortcuts=[]
        for key,index in (('Ctrl+1',0),('Ctrl+2',1)):
            shortcut=QShortcut(QKeySequence(key),self); shortcut.activated.connect(lambda i=index:self.show_workspace(i)); self.nav_shortcuts.append(shortcut)
        self.nav_escape=QShortcut(QKeySequence('Escape'),self); self.nav_escape.activated.connect(self.hide_navigation); self.nav_escape.setEnabled(self.nav_open)
        self.workspaces=QStackedWidget(); outer.addWidget(self.workspaces,1)
        self.tabs=QTabWidget(); self.workspaces.addWidget(self.tabs)
        page=DownloadPage(); scroll=QScrollArea(); scroll.setWidgetResizable(True); scroll.setFrameShape(QFrame.Shape.NoFrame); scroll.setWidget(page); self.tabs.addTab(scroll,'Download'); self.download_page=page; self.scroll=scroll; scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff); scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        layout=QVBoxLayout(page); layout.setContentsMargins(4,9,4,4); layout.setSpacing(11)
        link=QHBoxLayout(); self.url=QLineEdit(); self.url.setPlaceholderText('Link YouTube, Instagram o TikTok'); self.url.setFixedHeight(30); self.url.setClearButtonEnabled(True); link.addWidget(self.url,1); self.paste_btn=button('Incolla',self.paste); self.paste_btn.setMinimumHeight(30); link.addWidget(self.paste_btn); self.analyze_btn=button('Analizza',self.start_analysis); self.analyze_btn.setMinimumHeight(30); link.addWidget(self.analyze_btn); layout.addLayout(link)
        self.timer=QTimer(self); self.timer.setSingleShot(True); self.timer.setInterval(650); self.timer.timeout.connect(lambda:self.start_analysis(automatic=True)); self.url.textChanged.connect(self.changed); self.url.returnPressed.connect(self.start_analysis)
        page.panes=QBoxLayout(QBoxLayout.Direction.TopToBottom)
        page.panes.setSpacing(12)
        layout.addLayout(page.panes,1)
        stage=QFrame(); stage.setObjectName('videoStage')
        preview=QVBoxLayout(stage); preview.setContentsMargins(14,14,14,14); preview.setSpacing(5)
        self.thumb=ResponsiveThumbnail()
        self.ptitle=label('Anteprima video','strong')
        self.pmeta=label('Incolla un link per vedere l’anteprima.','muted')
        for line in (self.ptitle,self.pmeta):
            line.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
            line.setMaximumHeight(34)
        preview.addWidget(self.thumb,1)
        preview.addWidget(self.ptitle); preview.addWidget(self.pmeta)
        page.panes.addWidget(stage,4)
        opts,ol=section(); ol.setContentsMargins(14,14,14,14); ol.setSpacing(9)
        page.panes.addWidget(opts,3)
        ol.addWidget(label('Formato','strong'))
        modes=QHBoxLayout(); modes.setSpacing(5)
        self.group=QButtonGroup(self); self.group.setExclusive(True)
        for name,mode in [('Originale','mkv'),('MP4','mp4'),('Solo audio','m4a')]:
            b=QPushButton(name); b.setObjectName('mode'); b.setCheckable(True)
            b.setMinimumHeight(30); b.setChecked(mode==self.mode)
            b.clicked.connect(lambda checked,m=mode:self.set_mode(m))
            self.group.addButton(b); modes.addWidget(b,1)
        ol.addLayout(modes)
        self.format_note=label('','muted'); self.format_note.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred); ol.addWidget(self.format_note)
        ol.addSpacing(4)
        row=QHBoxLayout(); row.addWidget(label('Qualità','strong'))
        self.estimate=label('','muted'); self.estimate.setWordWrap(False)
        row.addStretch(); row.addWidget(self.estimate); ol.addLayout(row)
        self.quality=QualityBox()
        self.quality.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.quality.setMinimumContentsLength(12); self.quality.currentIndexChanged.connect(self.estimate_changed)
        ol.addWidget(self.quality)
        self.hint=label('','muted'); ol.addWidget(self.hint)
        ol.addSpacing(4)
        row=QHBoxLayout(); row.addWidget(label('Destinazione','strong')); row.addStretch()
        row.addWidget(button('Modifica…',self.choose_folder)); ol.addLayout(row)
        self.folder_label=label(shortpath(self.folder),'muted'); self.folder_label.setWordWrap(False)
        self.folder_label.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
        self.folder_label.setToolTip(self.folder); ol.addWidget(self.folder_label)
        ol.addStretch(1)
        self.start=button('Scarica video',self.enqueue,'primary'); self.start.setMinimumHeight(35)
        self.start.setToolTip('Scarica soltanto contenuti che sei autorizzato a salvare.')
        self.start.setEnabled(False); ol.addWidget(self.start)
        panel,pl=section(); self.status_panel=panel; row=QHBoxLayout(); self.title=label('Pronto per il download','strong'); self.title.setWordWrap(False); self.title.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed); row.addWidget(self.title,1); self.percent=label('','strong'); row.addWidget(self.percent); pl.addLayout(row)
        self.progress=QProgressBar(); self.progress.setRange(0,100); self.progress.setTextVisible(False); self.progress.setFixedHeight(6); self.progress.setValue(0); pl.addWidget(self.progress)
        self.status=label('Nessun trasferimento in corso','muted'); self.status.setWordWrap(False); self.status.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed); pl.addWidget(self.status)
        self.actions=QHBoxLayout(); self.pause=button('Interrompi',self.stop); self.retry=button('Riprova / riprendi',self.retry_last); self.reveal=button('Mostra file',self.show_last); self.actions.addWidget(self.pause); self.actions.addWidget(self.retry); self.actions.addWidget(self.reveal); self.edit_last=button('Editor',self.edit_last_file); self.actions.addWidget(self.edit_last); self.actions.addStretch(); self.log_button=button('Log',lambda:QDesktopServices.openUrl(QUrl.fromLocalFile(str(LOG)))); self.actions.addWidget(self.log_button); pl.addLayout(self.actions); layout.addWidget(panel)
        queue_page=QWidget(); ql=QVBoxLayout(queue_page); ql.addWidget(label('In attesa di download','strong')); self.qlist=QListWidget(); ql.addWidget(self.qlist,1); qr=QHBoxLayout(); qr.addWidget(button('Rimuovi selezionato',self.remove_queue)); qr.addWidget(button('Avvia coda',self.resume_queue)); ql.addLayout(qr); self.tabs.addTab(queue_page,'Coda (0)')
        hist_page=QWidget(); hl=QVBoxLayout(hist_page); hl.addWidget(label('Download completati','strong')); self.hlist=QListWidget(); hl.addWidget(self.hlist,1); hr=QHBoxLayout(); hr.addWidget(button('Mostra nel Finder',self.show_history)); hr.addWidget(button('Apri in Editor',self.edit_history_file)); hr.addWidget(button('Svuota cronologia',self.clear_history)); hl.addLayout(hr); self.tabs.addTab(hist_page,'Cronologia')
        self.editor=VideoEditor(lambda:self.folder,self.reveal_path,self); self.workspaces.addWidget(self.editor)
        self.workspaces.currentChanged.connect(self.workspace_changed)
        self.editor.refresh_folder(); self.editor.change_folder.clicked.connect(self.choose_folder)
        self.reset_thumbnail(); self.render_history(); self.refresh_quality(); self.refresh_actions(); self.apply_theme(); QApplication.styleHints().colorSchemeChanged.connect(lambda _: self.apply_theme())
        QTimer.singleShot(0,self.fit_initial_window); QTimer.singleShot(0,self.sync_navigation_geometry)

    def show_workspace(self,index):
        self.workspaces.setCurrentIndex(index)
        (self.download_nav if index==0 else self.editing_nav).setChecked(True)

    def sync_navigation_geometry(self):
        if hasattr(self,'nav_panel'):
            self.nav_panel.move(self.nav_shell.width()-self.nav_width,0)
            self.nav_panel.resize(self.nav_width,self.nav_shell.height())

    def resizeEvent(self,event):
        super().resizeEvent(event)
        self.sync_navigation_geometry()

    def set_navigation_width(self,value):
        self.nav_shell.setFixedWidth(int(value)); self.sync_navigation_geometry()

    def navigation_finished(self):
        self.nav_shell.setVisible(self.nav_open)
        self.nav_button.setVisible(not self.nav_open)
        self.sync_navigation_geometry()

    def set_navigation(self,expanded):
        if self.nav_open==expanded: return
        self.nav_animation.stop(); self.nav_open=expanded
        self.settings.setValue('navigation/expanded',expanded)
        self.nav_escape.setEnabled(expanded)
        if expanded:
            self.nav_shell.show(); self.nav_button.hide()
        else:
            focus=QApplication.focusWidget()
            self.nav_button.show()
            if focus is not None and self.nav_panel.isAncestorOf(focus): self.nav_button.setFocus()
        self.nav_animation.setStartValue(self.nav_shell.width()); self.nav_animation.setEndValue(self.nav_width if expanded else 0); self.nav_animation.start()

    def open_navigation(self): self.set_navigation(True)
    def hide_navigation(self): self.set_navigation(False)

    def workspace_changed(self,index):
        if index==0: self.editor.suspend_workspace()
        else: self.editor.refresh_folder(); self.editor.resume_workspace()

    def fit_initial_window(self):
        # Only startup adjusts geometry. Download events, metadata and tab switches
        # must never resize or move the top-level window.
        screen=self.screen().availableGeometry()
        chrome=max(0,self.frameGeometry().height()-self.height())
        w=min(screen.width(),max(self.minimumWidth(),screen.width()//2))
        h=min(screen.height()-chrome,max(self.minimumHeight(),screen.height()//2-chrome))
        self.resize(w,h)
        # Fit the compact content at launch rather than imposing a half-screen height.
        # When resized manually, the preview absorbs extra space; the status stays at the bottom.
        # A smaller manual tile is always allowed; the scroll area then remains a fallback.
        self.layout().activate()
        if self.tabs.layout(): self.tabs.layout().activate()
        layout=self.download_page.layout(); layout.activate()
        extra=max(0,self.height()-self.scroll.viewport().height())
        width=max(1,self.scroll.contentsRect().width())
        content=layout.heightForWidth(width) if layout.hasHeightForWidth() else layout.sizeHint().height()
        needed=max(layout.minimumSize().height(),layout.sizeHint().height(),content)+extra+2
        h=min(screen.height()-chrome,max(self.minimumHeight(),needed,462))
        self.resize(w,h)
        self.move(screen.x()+(screen.width()-self.frameGeometry().width())//2, screen.y()+(screen.height()-self.frameGeometry().height())//2)

    def set_download_state(self,state):
        for w in (self.status_panel,self.progress,self.title,self.percent,self.status):
            w.setProperty('downloadState',state); w.style().unpolish(w); w.style().polish(w); w.update()

    def reset_thumbnail(self):
        self.thumb.setPixmap(chrome_icon('video','#94949e').pixmap(46,46))

    def apply_theme(self):
        dark=self.appearance=='dark' or (self.appearance=='auto' and QApplication.styleHints().colorScheme()==Qt.ColorScheme.Dark)
        bg,panel,field,fg,muted,border,hover,selected=('#18181b','#232327','#29292e','#f5f5f6','#b0b0ba','#393940','#34343a','#40262a') if dark else ('#f5f5f7','#ffffff','#f0f0f3','#202024','#64646f','#d9d9df','#e5e5ea','#ffe7e8')
        for b,kind in ((self.nav_button,'expand'),(self.nav_close,'collapse'),(self.pref_button,'gear'),(self.download_nav,'download'),(self.editing_nav,'editing')): b.setIcon(chrome_icon(kind,fg))
        self.setStyleSheet(f'''QFrame#videoStage {{ background:#101114; border:1px solid {border}; border-radius:13px; }} QFrame#videoStage QWidget {{background:transparent;}} QFrame#videoStage QLabel#strong {{color:#fafafa;}} QFrame#videoStage QLabel#muted {{color:#b4b4bf;}} QFrame#videoStage QLabel#thumbnail {{background:transparent;}} QFrame#panel QWidget#overlayFields, QFrame#panel QCheckBox, QFrame#panel QTabWidget, QFrame#panel QTabWidget QWidget#qt_tabwidget_stackedwidget, QFrame#panel QTabWidget QWidget#qt_tabwidget_stackedwidget > QWidget, QFrame#panel QSlider, QFrame#panel QTabBar {{background:transparent;}} QWidget {{ background:{bg}; color:{fg}; font-size:12px; }} QLabel {{background:transparent;}} QLabel#brand {{font-size:20px;font-weight:700;}} QLabel#strong {{font-size:13px;font-weight:600;}} QLabel#muted,QLabel#foot {{color:{muted};font-size:12px;}} QLabel#eyebrow {{color:{muted};font-size:11px;font-weight:600;}} QLabel#thumbnail {{background:{field};border-radius:8px;color:{muted};}} QFrame#panel {{background:{panel};border:1px solid {border};border-radius:13px;}} QFrame#panel QLabel {{background:transparent;}} QFrame#panel QLabel#thumbnail {{background:{field};}} QPushButton {{background:{field};border:1px solid {border};border-radius:8px;padding:4px 8px;font-weight:500;}} QPushButton:hover {{background:{hover};}} QPushButton:disabled {{color:{muted};}} QWidget#navShell,QFrame#navPanel {{background:{field};}} QFrame#navPanel {{border:0;border-right:1px solid {border};}} QLabel#navBrand {{font-size:13px;font-weight:650;}} QPushButton#chrome {{background:transparent;border:0;padding:2px;}} QPushButton#chrome:hover {{background:{hover};}} QPushButton#workspace {{background:transparent;border:0;border-radius:6px;font-size:13px;font-weight:500;padding:7px 10px;text-align:left;}} QPushButton#workspace:hover {{background:{hover};}} QPushButton#workspace:checked {{background:{hover};font-weight:600;}} QPushButton#mode {{background:{panel};padding:3px;border-radius:9px;}} QPushButton#mode:checked {{background:{selected};border:2px solid #ed343d;}} QPushButton#primary {{background:#df202b;color:white;border:0;font-size:15px;font-weight:700;}} QPushButton#primary:hover {{background:#bd1520;}} QPushButton#primary:disabled {{background:{field};color:{muted};}} QLineEdit,QComboBox {{background:{field};border:1px solid {border};border-radius:8px;padding:4px;min-height:15px;selection-background-color:#dd3038;}} QLineEdit:focus,QComboBox:focus {{border:1px solid #ef343d;}} QComboBox::drop-down {{border:0;width:22px;}} QComboBox QAbstractItemView {{background:{panel};color:{fg};selection-background-color:{selected};}} QProgressBar {{background:{border};border:0;border-radius:3px;}} QProgressBar::chunk {{background:#ef343d;border-radius:3px;}} QTabWidget::pane {{border:0;}} QTabBar::tab {{background:transparent;padding:4px 12px;color:{muted};border-bottom:2px solid transparent;}} QTabBar::tab:selected {{color:{fg};border-bottom:2px solid #ef343d;}} QListWidget {{background:{panel};border:1px solid {border};border-radius:10px;padding:5px;}} QListWidget::item {{padding:12px;border-bottom:1px solid {border};}} QListWidget::item:selected {{background:{selected};color:{fg};}} QMenu {{background:{panel};border:1px solid {border};padding:5px;border-radius:8px;}} QMenu::item {{padding:8px 20px;}} QMenu::item:selected {{background:{selected};}} QMenu::separator {{height:1px;background:{border};margin:4px 8px;}} QSlider::groove:horizontal {{height:4px;background:{border};border-radius:2px;}} QSlider::sub-page:horizontal {{background:#df202b;border-radius:2px;}} QSlider::handle:horizontal {{background:{fg};width:11px;margin:-4px 0;border-radius:5px;}} QScrollArea {{border:0;}} QScrollBar:vertical {{background:transparent;width:7px;margin:0;}} QScrollBar::handle:vertical {{background:{border};border-radius:3px;min-height:24px;}} QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {{height:0;}} QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {{background:transparent;}} QProgressBar[downloadState="done"]::chunk {{background:#30b968;}} QFrame#panel[downloadState="done"] {{border:1px solid #30b968;}} QLabel[downloadState="done"] {{color:{'#65d98d' if dark else '#187940'};}}''')
    def preferences(self):
        # A transient anchored menu closes on selection, Escape or an outside click.
        menu=QMenu(self); group=QActionGroup(menu); group.setExclusive(True)
        heading=menu.addAction('Aspetto'); heading.setEnabled(False)
        for text,value in [('Automatico','auto'),('Chiaro','light'),('Scuro','dark')]:
            action=menu.addAction(text); action.setCheckable(True); group.addAction(action)
            action.setChecked(self.appearance==value); action.triggered.connect(lambda checked,v=value:self.set_appearance(v) if checked else None)
        menu.addSeparator(); n=menu.addAction('Notifiche di completamento'); n.setCheckable(True); n.setChecked(self.notifications); n.triggered.connect(self.set_notifications)
        menu.addSeparator()
        menu.addAction('Apri log',lambda:QDesktopServices.openUrl(QUrl.fromLocalFile(str(LOG))))
        reset=menu.addAction('Ripristina predefiniti editing…')
        reset.setEnabled(self.editor.defaults.path.is_file())
        reset.triggered.connect(self.editor.reset_defaults)
        menu.adjustSize(); pos=self.pref_button.mapToGlobal(self.pref_button.rect().bottomRight()); pos.setX(pos.x()-menu.sizeHint().width()); menu.exec(pos); menu.deleteLater()
    def set_appearance(self,v): self.appearance=v; self.settings.setValue('appearance',v); self.apply_theme()
    def set_notifications(self,v): self.notifications=v; self.settings.setValue('notifications',v)
    def paste(self): self.url.setText(QApplication.clipboard().text().strip())
    def changed(self):
        self.data=None; self.data_url=None; self.failed_url=None; self.preview_blocked=False; self.auth_needed=None; self.auth_url=None; self.analyze_btn.setText('Analizza'); self.thumb.clear(); self.reset_thumbnail(); self.ptitle.setText('Anteprima video'); self.pmeta.setText('Incolla un link per vedere l’anteprima.'); self.pmeta.setToolTip(''); self.ptitle.setToolTip(''); self.refresh_quality(); self.refresh_actions(); self.timer.stop()
        try: self.pmeta.setText(platform_name(self.url.text())); self.timer.start()
        except ValueError:
            if self.url.text().strip(): self.pmeta.setText('Inserisci un link YouTube, Instagram o TikTok valido.')
    def consent_safari(self, url):
        if sys.platform!='darwin' or platform_name(url) not in ('TikTok','Instagram'): return False
        text=(f'{platform_name(url)} richiede una sessione autenticata.\n\n'
              'Il motore leggerà i cookie di Safari, anche quelli di altri siti, in memoria. '
              'Non verranno esportati in un file. Il consenso vale per questo video e i relativi tentativi nella sessione corrente. '
              'macOS potrebbe richiedere Accesso completo al disco per Social Studio: è un permesso ampio, non obbligatorio per i video pubblici.\n\n'
              'Vuoi usare la sessione Safari?')
        return QMessageBox.question(self,'Autenticazione Safari',text,QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)==QMessageBox.StandardButton.Yes
    def start_analysis(self, checked=False, automatic=False):
        if self.preview_worker or self.closing: return
        self.timer.stop()
        try: url=canonical_url(self.url.text())
        except ValueError: return
        if self.data_url==url: return
        if self.auth_needed==url and self.auth_url!=url:
            if automatic or not self.consent_safari(url): return
            self.auth_url=url
        self.failed_url=None; self.preview_blocked=False; self.refresh_quality(); self.refresh_actions(); self.pmeta.setText('Analisi in corso…'); self.analyze_btn.setEnabled(False); self.preview_worker=PreviewWorker(url,self.auth_url==url); self.preview_worker.result.connect(self.preview_result); self.preview_worker.finished.connect(self.preview_finished); self.preview_worker.start()
    def preview_result(self,url,data,pic,error,blocked,auth):
        try: current=canonical_url(self.url.text())
        except ValueError: return
        if url!=current or self.preview_worker.safari!=(self.auth_url==url): return
        if error:
            self.failed_url=url; self.preview_blocked=blocked or auth
            if auth and platform_name(url) in ('TikTok','Instagram') and self.auth_url!=url:
                self.auth_needed=url; self.analyze_btn.setText('Usa Safari'); self.ptitle.setText('Accesso richiesto'); self.pmeta.setText('Accedi nel browser, poi scegli Usa Safari.'); self.refresh_quality(); self.refresh_actions(); return
            if auth or 'accesso ai cookie negato' in error:
                self.preview_blocked=True; self.ptitle.setText('Accesso non riuscito'); self.pmeta.setText(error); self.pmeta.setToolTip(error); self.analyze_btn.setText('Riprova'); self.refresh_quality(); self.refresh_actions(); return
            self.ptitle.setText('Anteprima non disponibile'); self.pmeta.setToolTip(error)
            if self.can_direct(): self.pmeta.setText('Puoi tentare il download direttamente.')
            elif blocked: self.pmeta.setText(error)
            elif platform_name(url)=='TikTok': self.pmeta.setText('Riprova o incolla il link completo del video.')
            else: self.pmeta.setText('Riprova con Analizza. Dettagli nel Log.')
            self.refresh_quality(); self.refresh_actions(); return
        self.failed_url=None; self.preview_blocked=False; self.auth_needed=None; self.analyze_btn.setText('Analizza'); self.refresh_actions()
        self.data=data; self.data_url=url; source=platform_name(url); title=str(data.get('title') or f'Video {source}'); self.ptitle.setText(title); self.ptitle.setToolTip(title); d=int(data.get('duration') or 0); self.pmeta.setText(f"{source} · {data.get('uploader') or data.get('channel') or 'Video'}"+(f' · {d//60}:{d%60:02d}' if d else '')); self.pmeta.setToolTip('')
        if pic:
            img=QImage.fromData(pic)
            if not img.isNull(): self.thumb.set_source(QPixmap.fromImage(img))
        self.refresh_quality()
    def preview_finished(self):
        w,self.preview_worker=self.preview_worker,None; old=w.url; w.deleteLater(); self.analyze_btn.setEnabled(True)
        if self.closing: self.close(); return
        try:
            if canonical_url(self.url.text())!=old or (w.safari and self.auth_url!=old): self.timer.start()
        except ValueError: pass
    def set_mode(self,m): self.mode=m; self.settings.setValue('mode',m); self.refresh_quality()
    def can_direct(self):
        return direct_tiktok_allowed(self.url.text(),self.failed_url,self.preview_blocked)
    def refresh_quality(self):
        self.format_note.setText({'mkv':'MKV · Tracce originali senza ricompressione','mp4':'H.264 e AAC · Compatibile con iMovie','m4a':'M4A · Solo la traccia audio'}[self.mode])
        prev=self.quality.currentData() if self.quality.count() else self.pref_height; prev=self.pref_height if prev is None else prev; self.quality.blockSignals(True); self.quality.clear(); opts=choices(self.data,self.mode,platform_name(self.data_url)!='YouTube') if self.data and self.data_url else []
        if opts:
            if self.mode!='m4a': self.quality.addItem('Massima disponibile',0)
            for h,t,_ in opts:
                if h or self.mode=='m4a': self.quality.addItem(t,h)
        elif self.can_direct(): self.quality.addItem('Massima disponibile' if self.mode!='m4a' else 'Audio AAC',0)
        else: self.quality.addItem('Non disponibile' if self.data else 'In attesa di analisi',None)
        self.quality.setCurrentIndex(max(0,self.quality.findData(prev))); self.quality.setEnabled(bool(opts) and self.mode!='m4a'); self.start.setEnabled(bool(opts) or self.can_direct()); self.start.setText('Aggiungi alla coda' if self.worker or self.queue else ('Scarica audio' if self.mode=='m4a' else 'Scarica video'))
        self.hint.setText(''); self.hint.setVisible(False); self.quality.setToolTip({'mkv':'Tracce originali, senza ricompressione.','mp4':'H.264 / AAC: qualità limitata ai formati disponibili.','m4a':'Audio AAC originale o estrazione quando necessaria.'}[self.mode])
        if self.data and not opts: self.hint.setText('Nessun formato compatibile.'); self.hint.setVisible(True)
        self.quality.blockSignals(False); self.estimate_changed()
    def estimate_changed(self):
        if not hasattr(self,'estimate'): return
        opts=choices(self.data,self.mode,platform_name(self.data_url)!='YouTube') if self.data and self.data_url else []; h=self.quality.currentData(); match=next((x for x in opts if x[0]==h),opts[0] if opts and h==0 else None); n=match[2] if match else None
        self.estimate.setText(f'≈ {n/1048576:.0f} MB' if n else ''); self.estimate.setVisible(bool(n)); self.estimate.setToolTip('Dimensione indicativa, può variare.')
    def choose_folder(self):
        s=QFileDialog.getExistingDirectory(self,'Destinazione',self.folder)
        if s:
            self.folder=s; self.folder_label.setText(shortpath(s)); self.folder_label.setToolTip(s); self.settings.setValue('folder',s); self.settings.sync(); self.editor.refresh_folder()
    def enqueue(self):
        if self.quality.currentData() is None: return
        try: u=canonical_url(self.url.text())
        except ValueError: return
        if not (self.data and u==self.data_url) and not self.can_direct(): return
        item=dict(url=u,height=self.quality.currentData(),mode=self.mode,folder=self.folder,safari=self.auth_url==u,title=str((self.data or {}).get('title') or f'Video {platform_name(u)}'))
        self.settings.setValue('quality',item['height']); self.pref_height=item['height']; self.queue.append(item); self.render_queue(); self.run_next()
    def render_queue(self):
        self.qlist.clear()
        for i in self.queue: self.qlist.addItem(f"{i['title']}\n{i['mode'].upper()} · {str(i['height'])+'p' if i['height'] else 'Massima'} · {shortpath(i['folder'])}")
        self.tabs.setTabText(1,f'Coda ({len(self.queue)})'); self.refresh_quality()
    def remove_queue(self):
        i=self.qlist.currentRow()
        if 0<=i<len(self.queue): self.queue.pop(i); self.render_queue()
    def resume_queue(self): self.suspended=False; self.run_next()
    def run_next(self):
        if self.worker or not self.queue or self.closing or self.suspended: return
        self.active=self.queue.pop(0); self.render_queue(); self.outcome=None; self.set_download_state('active'); self.title.setText(self.active['title']); self.title.setToolTip(self.active['title']); self.status.setText('Preparazione…'); self.status.setToolTip(''); self.percent.setText(''); self.progress.setRange(0,0)
        self.worker=Worker(self.active); self.worker.update.connect(self.update_status); self.worker.outcome.connect(self.finish); self.worker.finished.connect(self.thread_finished); self.refresh_actions(); self.refresh_quality(); self.worker.start()
    def update_status(self,kind,value):
        if self.outcome is not None: return
        if kind=='title': self.title.setText(value)
        elif kind=='status': self.status.setText(value); self.progress.setRange(0,0); self.percent.setText('')
        elif kind=='progress':
            f=value.split('|');
            if len(f)<3:
                logger.warning('Malformed progress line ignored'); return
            percent,speed,eta=f[:3]
            try: self.progress.setRange(0,1000); self.progress.setValue(int(float(percent.strip().rstrip('%'))*10)); self.percent.setText(percent.strip())
            except (ValueError,OverflowError): self.progress.setRange(0,0); self.percent.setText('')
            sizes=''
            if len(f)>=6:
                try:
                    total=next(float(x) for x in f[4:6] if x.strip().replace('.','',1).isdigit()); sizes=f'{float(f[3])/1048576:.1f} / {total/1048576:.1f} MB · '
                except (ValueError,StopIteration): pass
            self.status.setText(f'Traccia corrente · {sizes}{speed.strip()} · ETA {eta.strip()}')
    def stop(self):
        if self.worker: self.suspended=True; self.pause.setEnabled(False); self.status.setText('Interruzione in corso…'); self.worker.job.cancel()
    def finish(self,state,message,details):
        if self.outcome is not None or not self.active: return
        self.outcome=state; self.set_download_state(state); self.last=dict(self.active,state=state,file=message if state=='done' else '')
        self.progress.setRange(0,100); self.progress.setValue(100 if state=='done' else 0); self.percent.setText('100%' if state=='done' else '')
        if state=='done':
            self.title.setText('✓ Download completato'); self.status.setText(details); self.status.setToolTip(details)
            # A history or notification failure cannot invalidate a verified, published file.
            try:
                self.history.insert(0,dict({k:v for k,v in self.last.items() if k!='safari'},details=details,date=datetime.now().isoformat(timespec='minutes'))); self.history=self.history[:500]; self.save_history(); self.render_history()
            except Exception: logger.exception('History update failed after successful download')
            if self.notifications:
                try: notify(self.active['title'])
                except Exception: logger.exception('Notification failed after successful download')
        elif state=='paused': self.title.setText('Download interrotto'); self.status.setText('Dati parziali conservati.'); self.suspended=True
        elif state=='auth': self.title.setText('Accesso richiesto'); self.status.setText(message); self.status.setToolTip(message); self.suspended=True
        else: self.title.setText('Download non riuscito'); self.status.setText(message); self.status.setToolTip(message); self.suspended=True
    def thread_finished(self):
        w,self.worker=self.worker,None; w.deleteLater(); self.active=None; self.refresh_actions(); self.refresh_quality()
        if self.closing: self.close()
        elif not self.suspended: QTimer.singleShot(300,self.run_next)
    def refresh_actions(self):
        self.pause.setVisible(bool(self.worker)); self.pause.setEnabled(bool(self.worker)); self.retry.setVisible(not self.worker and bool(self.last) and self.last['state']!='done'); self.reveal.setVisible(not self.worker and bool(self.last) and self.last['state']=='done'); self.status_panel.setVisible(bool(self.worker or self.last)); self.edit_last.setVisible(not self.worker and bool(self.last) and self.last['state']=='done' and self.last.get('mode')!='m4a')
    def retry_last(self):
        if not self.last or self.worker: return
        item={k:self.last[k] for k in ('url','height','mode','folder','title')}
        item['safari']=self.last.get('safari',False)
        if self.last['state']=='auth' and not item['safari']:
            if not self.consent_safari(item['url']): return
            item['safari']=True
        self.queue.insert(0,item); self.suspended=False; self.render_queue(); self.run_next()
    def save_history(self): self.settings.setValue('history',json.dumps(self.history,ensure_ascii=False)); self.settings.sync()
    def render_history(self):
        self.hlist.clear()
        for i in self.history: self.hlist.addItem(f"{i.get('title','Video')}\n{i.get('details','')} · {i.get('date','').replace('T',' ')}")
    def clear_history(self):
        if QMessageBox.question(self,'Cronologia','Eliminare la cronologia? I file resteranno sul disco.')==QMessageBox.StandardButton.Yes: self.history=[]; self.save_history(); self.render_history()
    def reveal_path(self,path):
        if not Path(path).is_file(): QMessageBox.information(self,'File non disponibile','Il file è stato spostato o eliminato.'); return
        if sys.platform=='darwin': subprocess.Popen(['/usr/bin/open','-R',path])
        else: QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).parent)))
    def show_last(self):
        if self.last and self.last['file']: self.reveal_path(self.last['file'])
    def show_history(self):
        i=self.hlist.currentRow()
        if 0<=i<len(self.history): self.reveal_path(self.history[i]['file'])
    def open_recorder(self):
        if sys.platform!='darwin':
            QMessageBox.information(self,'Registrazione','Disponibile su macOS 15 o successivo.'); return
        if self.recorder is None: self.recorder=RecorderDialog(self)
        self.recorder.show(); self.recorder.raise_(); self.recorder.activateWindow()
    def recording_saved(self,path,details,open_edit):
        self.history.insert(0,dict(title=Path(path).stem,file=path,mode='mp4',state='done',
            details=details,date=datetime.now().isoformat(timespec='minutes'),source='screen'))
        self.history=self.history[:500]
        try: self.save_history(); self.render_history()
        except Exception: logger.exception('History update failed after successful recording')
        if open_edit and not self.editor.busy: self.open_editor(path)
        else: QMessageBox.information(self,'Registrazione salvata',path)
    def open_editor(self,path):
        if not path: return
        self.show_workspace(1); self.editor.add_files([path])
    def edit_last_file(self):
        if self.last and self.last.get('state')=='done': self.open_editor(self.last.get('file'))
    def edit_history_file(self):
        i=self.hlist.currentRow()
        if 0<=i<len(self.history): self.open_editor(self.history[i].get('file'))
    def closeEvent(self,event):
        if self.recorder is not None:
            self.recorder.close()
            if self.recorder is not None: event.ignore(); return
        if not self.closing and self.editor.busy:
            if QMessageBox.question(self,'Esportazione in corso','Annullare l’esportazione e chiudere?')!=QMessageBox.StandardButton.Yes: event.ignore(); return
        if not self.closing and (self.worker or self.queue):
            if QMessageBox.question(self,'Chiudere Social Studio?','I download parziali restano sul disco. La coda in attesa sarà rimossa.')!=QMessageBox.StandardButton.Yes: event.ignore(); return
        self.editor.remember()
        if self.editor.dirty and QMessageBox.question(self,'Bozza non salvata',
                'Alcune modifiche non sono state salvate. Chiudere comunque?',
                QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:
            event.ignore(); return
        self.closing=True; self.timer.stop(); self.editor.shutdown()
        if self.worker or self.preview_worker:
            if self.worker: self.stop()
            event.ignore()
        else: self.settings.sync(); event.accept()

if __name__=='__main__':
    app=QApplication(sys.argv); app.setApplicationName('YTD'); app.setApplicationDisplayName(APP_NAME); app.setStyle('Fusion'); app.setWindowIcon(QIcon(str(ICON_PATH))); w=Window(); w.show(); sys.exit(app.exec())
