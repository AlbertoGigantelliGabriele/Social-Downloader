"""Local rectangular macOS screen recording, using Apple's native encoder."""
import json
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QPoint, QRect, QProcess, QTimer, QElapsedTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QApplication, QDialog, QWidget, QLabel, QPushButton,
    QVBoxLayout, QHBoxLayout, QComboBox, QCheckBox, QMessageBox)

from engine import binary, publish


class AreaPicker(QWidget):
    selected = Signal(object)
    cancelled = Signal()

    def __init__(self, geometry):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint |
                         Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setGeometry(geometry)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.origin = None
        self.area = QRect()

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(0, 0, 0, 115))
        if not self.area.isEmpty():
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
            p.fillRect(self.area, Qt.GlobalColor.transparent)
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
            p.setPen(QPen(QColor('#FFD000'), 2))
            p.drawRect(self.area.adjusted(0, 0, -1, -1))
        else:
            p.setPen(Qt.GlobalColor.white)
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter,
                       'Trascina per selezionare il video • Esc per annullare')

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.origin = event.position().toPoint()
            self.area = QRect(self.origin, self.origin)
            self.update()

    def mouseMoveEvent(self, event):
        if self.origin is not None:
            self.area = QRect(self.origin, event.position().toPoint()).normalized().intersected(self.rect())
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.origin is not None:
            self.area = QRect(self.origin, event.position().toPoint()).normalized().intersected(self.rect())
            self.origin = None
            if self.area.width() >= 16 and self.area.height() >= 16:
                self.hide()
                self.selected.emit(QRect(self.area))
            else:
                self.area = QRect()
                self.update()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            self.cancelled.emit()
        else:
            super().keyPressEvent(event)


class RecorderDialog(QDialog):
    def __init__(self, owner):
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.WindowStaysOnTopHint)
        self.owner = owner
        self.setWindowTitle('Registra schermo')
        self.setMinimumWidth(310)
        self.stage = 'idle'
        self.region = None
        self.geometry_selected = None
        self.picker = None
        self.staging = None
        self.target = None
        self.output = ''
        self.errors = ''
        self.build = None
        self.process = QProcess(self)
        self.process.readyReadStandardOutput.connect(self.read_stdout)
        self.process.readyReadStandardError.connect(self.read_stderr)
        self.process.finished.connect(self.finished_process)
        self.process.errorOccurred.connect(self.process_error)
        self.elapsed = QElapsedTimer()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.setInterval(250)

        layout = QVBoxLayout(self)
        self.screens = QApplication.screens()
        self.monitor = QComboBox()
        for screen in self.screens:
            g = screen.geometry()
            self.monitor.addItem(f'{screen.name()} · {g.width()} × {g.height()}')
        if owner.screen() in self.screens:
            self.monitor.setCurrentIndex(self.screens.index(owner.screen()))
        self.monitor.currentIndexChanged.connect(self.clear_region)
        self.select = QPushButton('Seleziona area…')
        self.select.clicked.connect(self.pick_area)
        self.area_label = QLabel('Nessuna area selezionata')
        self.fps = QComboBox()
        self.fps.addItems(['30 FPS', '60 FPS'])
        self.audio = QCheckBox('Audio di sistema (non microfono)')
        self.audio.setChecked(True)
        self.edit = QCheckBox('Apri in Editor al termine')
        self.edit.setChecked(True)
        self.status = QLabel('Seleziona un rettangolo sul monitor. L’audio include le altre app.')
        self.status.setWordWrap(True)
        self.start = QPushButton('Avvia registrazione')
        self.start.setObjectName('primary')
        self.start.clicked.connect(self.start_recording)
        self.start.setEnabled(False)
        self.stop = QPushButton('■ Ferma e salva')
        self.stop.clicked.connect(self.stop_recording)
        self.stop.setEnabled(False)
        self.cancel = QPushButton('Chiudi')
        self.cancel.clicked.connect(self.close)
        for widget in (self.monitor, self.select, self.area_label, self.fps,
                       self.audio, self.edit, self.status, self.start, self.stop, self.cancel):
            layout.addWidget(widget)

    def clear_region(self, *_):
        self.region = None
        self.area_label.setText('Nessuna area selezionata')
        self.start.setEnabled(False)

    def pick_area(self):
        if self.stage != 'idle':
            return
        index = self.monitor.currentIndex()
        if not 0 <= index < len(self.screens) or self.screens[index] not in QApplication.screens():
            QMessageBox.warning(self, 'Monitor', 'Monitor scollegato: riapri la registrazione.')
            return
        self.geometry_selected = QRect(self.screens[index].geometry())
        self.hide()
        self.owner.hide()
        QTimer.singleShot(200, self.show_picker)

    def show_picker(self):
        self.picker = AreaPicker(self.geometry_selected)
        self.picker.selected.connect(self.area_selected)
        self.picker.cancelled.connect(self.cancel_picker)
        self.picker.show()
        self.picker.raise_()
        self.picker.activateWindow()

    def release_picker(self):
        if self.picker is not None:
            self.picker.deleteLater()
            self.picker = None
        self.show()
        self.raise_()
        self.activateWindow()

    def cancel_picker(self):
        self.release_picker()

    def area_selected(self, rect):
        self.region = QRect(rect)
        self.release_picker()
        self.area_label.setText(f'{rect.width()} × {rect.height()} punti schermo')
        self.start.setEnabled(True)
        # Keep the control window away from the captured area when possible.
        g = self.geometry_selected
        self.adjustSize()
        area = rect.translated(g.topLeft())
        candidates = [g.topLeft() + QPoint(12, 36),
                      QPoint(g.right() - self.width() - 12, g.top() + 36),
                      QPoint(g.left() + 12, g.bottom() - self.height() - 30),
                      QPoint(g.right() - self.width() - 12, g.bottom() - self.height() - 30)]
        for point in candidates:
            if not QRect(point, self.size()).intersects(area):
                self.move(point)
                break

    def busy(self, stage):
        self.stage = stage
        for widget in (self.monitor, self.select, self.fps, self.audio, self.edit, self.cancel):
            widget.setEnabled(stage == 'idle')
        self.start.setEnabled(stage == 'idle' and self.region is not None)
        self.stop.setEnabled(stage in ('starting', 'recording'))

    def start_recording(self):
        if self.stage != 'idle' or self.region is None:
            return
        if sys.platform != 'darwin' or int(__import__('platform').mac_ver()[0].split('.')[0] or '0') < 15:
            QMessageBox.information(self, 'Registrazione', 'Richiede macOS 15 o successivo.')
            return
        if not binary('ffprobe'):
            QMessageBox.warning(self, 'Registrazione', 'FFprobe non disponibile. Installa FFmpeg.')
            return
        try:
            dest = Path(self.owner.folder).expanduser()
            dest.mkdir(parents=True, exist_ok=True)
            self.staging = Path(tempfile.mkdtemp(prefix='.screen-recording-', dir=dest))
            self.target = self.staging / ('Registrazione ' + datetime.now().strftime('%Y-%m-%d %H-%M-%S') + '.mp4')
            if self.build is None:
                self.build = tempfile.TemporaryDirectory(prefix='social-studio-recorder-')
            self.helper = Path(self.build.name) / 'recorder'
            self.owner.hide()
            if self.helper.is_file():
                self.launch()
            else:
                source = Path(__file__).resolve().parent / 'assets' / 'screen_recorder.swift'
                self.status.setText('Preparazione del registratore nativo…')
                self.run_process('compiling', '/usr/bin/xcrun',
                    ['swiftc', '-swift-version', '5', '-parse-as-library',
                     str(source), '-o', str(self.helper)])
        except Exception as exc:
            self.failure(str(exc))

    def run_process(self, stage, program, args):
        self.output = self.errors = ''
        self.busy(stage)
        self.process.start(str(program), args)

    def launch(self):
        g, r = self.geometry_selected, self.region
        self.status.setText('Avvio… autorizza la registrazione dello schermo se macOS lo richiede.')
        self.run_process('starting', self.helper, [
            str(self.target), str(g.center().x()), str(g.center().y()),
            str(r.x()), str(r.y()), str(r.width()), str(r.height()),
            '60' if self.fps.currentIndex() else '30',
            '1' if self.audio.isChecked() else '0', str(os.getpid())])

    def read_stdout(self):
        self.output += bytes(self.process.readAllStandardOutput()).decode('utf-8', errors='replace')
        if self.stage == 'starting' and 'READY\n' in self.output:
            self.busy('recording')
            self.elapsed.start()
            self.timer.start()
            self.tick()

    def read_stderr(self):
        self.errors = (self.errors + bytes(self.process.readAllStandardError()).decode('utf-8', errors='replace'))[-8000:]

    def tick(self):
        seconds = self.elapsed.elapsed() // 1000
        self.status.setText(f'● Registrazione in corso · {seconds // 60:02d}:{seconds % 60:02d}')

    def stop_recording(self):
        if self.stage not in ('starting', 'recording'):
            return
        self.timer.stop()
        self.busy('stopping')
        self.status.setText('Salvataggio del video…')
        self.process.write(b'stop\n')
        self.process.closeWriteChannel()

    def process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.failure(self.process.errorString())

    def finished_process(self, code, exit_status):
        self.read_stdout()
        self.read_stderr()
        stage = self.stage
        self.timer.stop()
        if exit_status != QProcess.ExitStatus.NormalExit or code != 0:
            hint = ('Installa gli strumenti Xcode con xcode-select --install.'
                    if stage == 'compiling' else
                    'Controlla Impostazioni di Sistema → Privacy e sicurezza → Registrazione schermo e audio di sistema.')
            self.failure((self.errors.strip() or 'Registrazione interrotta.') + '\n' + hint)
            return
        if stage == 'compiling':
            self.launch()
        elif stage in ('starting', 'recording', 'stopping'):
            self.status.setText('Verifica del file…')
            self.run_process('verifying', binary('ffprobe'), [
                '-v', 'error', '-show_streams', '-show_format', '-of', 'json', str(self.target)])
        elif stage == 'verifying':
            try:
                data = json.loads(self.output)
                video = next(s for s in data['streams'] if s.get('codec_type') == 'video')
                if video.get('codec_name') != 'h264' or self.target.stat().st_size <= 0:
                    raise ValueError('File video non valido.')
                if float(data['format'].get('duration', 0)) <= 0:
                    raise ValueError('Durata non valida.')
                has_audio = any(s.get('codec_type') == 'audio' for s in data['streams'])
                details = f"{video['width']} × {video['height']} · H.264 · {self.target.stat().st_size / 1048576:.1f} MB"
                details += ' · audio' if has_audio else ' · senza audio'
                final = publish(self.target, self.staging.parent)
                self.staging.rmdir()
                self.staging = None
            except Exception as exc:
                self.failure(str(exc))
                return
            self.busy('idle')
            self.owner.show()
            self.owner.raise_()
            self.owner.recording_saved(str(final), details, self.edit.isChecked())
            if self.audio.isChecked() and not has_audio:
                QMessageBox.information(self.owner, 'Audio assente',
                    'Il video è stato salvato, ma non contiene una traccia audio.')
            self.close()

    def failure(self, message):
        self.timer.stop()
        self.busy('idle')
        if self.staging is not None:
            if self.target and self.target.is_file() and self.target.stat().st_size:
                message += f'\nFile parziale conservato: {self.target}'
            else:
                if self.target and self.target.exists():
                    self.target.unlink()
                try:
                    self.staging.rmdir()
                except OSError:
                    pass
            self.staging = None
        self.status.setText('Registrazione non riuscita. Puoi riprovare.')
        QMessageBox.warning(self, 'Registrazione', message)

    def closeEvent(self, event):
        if self.stage != 'idle':
            if self.stage in ('starting', 'recording'):
                self.stop_recording()
            event.ignore()
            return
        self.owner.show()
        self.owner.raise_()
        self.owner.activateWindow()
        if self.build:
            self.build.cleanup()
            self.build = None
        self.owner.recorder = None
        super().closeEvent(event)
        self.deleteLater()
