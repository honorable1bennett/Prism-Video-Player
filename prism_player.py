#!/usr/bin/env python3
"""
Prism Video Player - A lightweight macOS application that receives network MIDI triggers
to simultaneously play and independently position multiple video layers on the screen.
"""

import sys
import os
import json
import mido
# Explicit import for PyInstaller static analyzer to bundle rtmidi backend
try:
    import mido.backends.rtmidi
except ImportError:
    pass
from PySide6.QtCore import Qt, QThread, Signal, Slot, QUrl, QRect, QPoint, QSize, QObject, QTimer
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QTableWidget, QTableWidgetItem, QPushButton, QLabel, QLineEdit, QComboBox,
    QFileDialog, QHeaderView, QGraphicsDropShadowEffect, QFrame, QSpinBox, QDoubleSpinBox,
    QTextEdit, QSplitter, QMessageBox, QCheckBox, QAbstractItemView,
    QTreeWidget, QTreeWidgetItem
)
from PySide6.QtGui import QColor, QFont, QPainter, QBrush, QPen, QAction, QIcon, QPixmap
from PySide6.QtMultimedia import QMediaPlayer, QVideoSink
from PySide6.QtMultimediaWidgets import QVideoWidget

# Logical coordinate canvas size for scaling zones
LOGICAL_WIDTH = 1920
LOGICAL_HEIGHT = 1080

DEFAULT_CONFIG_FILE = os.path.expanduser("~/.prism_config.json")


class VideoFileProgressWidget(QWidget):
    """
    Custom cell widget for the video file column in the playlist tree.
    Supports drawing a neon-green progress bar sweep overlay that depletes from left to right.
    """
    def __init__(self, thumb_path, filename, tooltip, on_thumb_clicked, parent=None):
        super().__init__(parent)
        self.progress = 0.0
        self.is_playing = False
        
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.setSpacing(6)
        
        self.btn_thumb = QPushButton()
        self.btn_thumb.setObjectName("btn_thumb")
        self.btn_thumb.setFixedSize(48, 27)
        self.btn_thumb.setToolTip("Click to browse/change video")
        self.btn_thumb.clicked.connect(on_thumb_clicked)
        
        if thumb_path and os.path.exists(thumb_path):
            self.btn_thumb.setIcon(QIcon(thumb_path))
            self.btn_thumb.setIconSize(QSize(46, 25))
        else:
            self.btn_thumb.setText("...")
            
        self.lbl_file = QLabel(filename)
        self.lbl_file.setToolTip(tooltip)
        self.lbl_file.setStyleSheet("background: transparent; color: #e2e2e7;")
        
        layout.addWidget(self.btn_thumb)
        layout.addWidget(self.lbl_file, stretch=1)

    def set_progress(self, progress):
        self.progress = max(0.0, min(1.0, progress))
        self.update()

    def set_playing(self, playing):
        self.is_playing = playing
        if not playing:
            self.progress = 0.0
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        
        if self.is_playing:
            w = self.width()
            h = self.height()
            # Highlight cell green, and deplete it from left to right
            start_x = int(self.progress * w)
            rect_w = w - start_x
            if rect_w > 0:
                painter.setBrush(QBrush(QColor(16, 185, 129, 60))) # Translucent Emerald Green
                painter.setPen(Qt.NoPen)
                painter.drawRoundedRect(start_x, 0, rect_w, h, 4, 4)
                
        super().paintEvent(event)


class PlaylistTreeWidget(QTreeWidget):
    """
    A custom QTreeWidget that accepts file drag and drop events from Finder
    and supports internal drag and drop to reorder items hierarchically,
    rebuilding the underlying model and refreshing widgets afterwards.
    """
    filesDropped = Signal(list, object)  # file_paths, target_item
    itemMoved = Signal()  # Signal to trigger model rebuilding and widget refreshes

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setDropIndicatorShown(True)
        self.setHeaderHidden(False)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls() or event.source() == self:
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls() or event.source() == self:
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event):
        if event.mimeData().hasUrls():
            urls = event.mimeData().urls()
            file_paths = []
            for url in urls:
                if url.isLocalFile():
                    file_paths.append(url.toLocalFile())
            if file_paths:
                # Find target item to import videos into
                target_item = self.itemAt(event.pos())
                self.filesDropped.emit(file_paths, target_item)
                event.acceptProposedAction()
        elif event.source() == self:
            # Let Qt handle the internal move first
            super().dropEvent(event)
            # Emit signal to rebuild model and recreate item widgets
            self.itemMoved.emit()
        else:
            super().dropEvent(event)


class ThumbnailGenerator(QObject):
    """
    Background worker that generates video thumbnails headlessly
    using QMediaPlayer and QVideoSink. Saves them to ~/.prism_thumbnails.
    """
    thumbnail_generated = Signal(str, str) # file_path, thumb_path

    def __init__(self):
        super().__init__()
        self.queue = []
        self.active = False
        self.current_file = None

        self.player = QMediaPlayer()
        self.sink = QVideoSink()
        self.player.setVideoOutput(self.sink)

        # Cache folder
        self.thumb_dir = os.path.expanduser("~/.prism_thumbnails")
        os.makedirs(self.thumb_dir, exist_ok=True)

        self.sink.videoFrameChanged.connect(self.on_frame_changed)
        self.player.mediaStatusChanged.connect(self.on_status_changed)
        self.player.errorOccurred.connect(self.on_player_error)

        # Timeout timer to prevent getting stuck
        self.timeout_timer = QTimer(self)
        self.timeout_timer.setSingleShot(True)
        self.timeout_timer.timeout.connect(self.on_timeout)

    def request_thumbnail(self, file_path):
        if not file_path or not os.path.exists(file_path):
            return
        
        thumb_path = self.get_thumb_path(file_path)
        if os.path.exists(thumb_path):
            self.thumbnail_generated.emit(file_path, thumb_path)
            return

        if file_path not in self.queue and file_path != self.current_file:
            self.queue.append(file_path)
            self.process_next()

    def get_thumb_path(self, file_path):
        import hashlib
        h = hashlib.md5(file_path.encode('utf-8')).hexdigest()
        return os.path.join(self.thumb_dir, f"thumb_{h}.png")

    def process_next(self):
        if self.active or not self.queue:
            return

        self.active = True
        self.current_file = self.queue.pop(0)

        if not os.path.exists(self.current_file):
            self.active = False
            self.current_file = None
            QTimer.singleShot(50, self.process_next)
            return

        self.player.setSource(QUrl.fromLocalFile(self.current_file))
        self.timeout_timer.start(2500) # 2.5 seconds max limit per video
        self.player.play()

    def on_status_changed(self, status):
        if status in (QMediaPlayer.MediaStatus.LoadedMedia, QMediaPlayer.MediaStatus.BufferedMedia):
            # Seek forward 1.5 seconds to capture a representative thumbnail
            self.player.setPosition(1500)
        elif status == QMediaPlayer.MediaStatus.InvalidMedia:
            self.abort_current()

    def on_player_error(self, error, error_string):
        self.abort_current()

    def on_timeout(self):
        self.abort_current()

    def abort_current(self):
        self.timeout_timer.stop()
        self.player.stop()
        self.active = False
        self.current_file = None
        QTimer.singleShot(50, self.process_next)

    def on_frame_changed(self, frame):
        if not self.current_file:
            return

        image = frame.toImage()
        if not image.isNull():
            self.timeout_timer.stop()
            self.player.stop()

            thumb_path = self.get_thumb_path(self.current_file)
            # Resize image to a nice 16:9 thumbnail ratio (96x54)
            scaled = image.scaled(96, 54, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            scaled.save(thumb_path)

            self.thumbnail_generated.emit(self.current_file, thumb_path)

            self.active = False
            self.current_file = None
            QTimer.singleShot(50, self.process_next)



class SelectAllSpinBox(QSpinBox):
    """
    A custom QSpinBox that selects all its text upon receiving keyboard focus,
    providing better keyboard tab navigation.
    """
    def focusInEvent(self, event):
        super().focusInEvent(event)
        QTimer.singleShot(0, self.selectAll)


class SelectAllDoubleSpinBox(QDoubleSpinBox):
    """
    A custom QDoubleSpinBox that selects all its text upon receiving keyboard focus,
    providing better keyboard tab navigation.
    """
    def focusInEvent(self, event):
        super().focusInEvent(event)
        QTimer.singleShot(0, self.selectAll)


class MidiNoteSpinBox(SelectAllSpinBox):
    """
    A custom spinbox that translates MIDI note numbers (0-127) into standard note names.
    e.g., 60 -> C4, 61 -> C#4, etc. (using C4 for middle C, MIDI standard)
    """
    NOTE_NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setRange(0, 127)

    def textFromValue(self, value):
        octave = (value // 12) - 1
        note_idx = value % 12
        return f"{self.NOTE_NAMES[note_idx]}{octave} ({value})"


class MidiThread(QThread):
    """
    Background worker thread that listens to a MIDI port using mido.
    Emits a signal whenever a Note On event is received.
    """
    midi_signal = Signal(int, int)  # channel (1-16), note (0-127)
    log_signal = Signal(str)        # Log message to display in console
    status_signal = Signal(bool)     # True if connected, False if disconnected

    def __init__(self, port_name, virtual=False):
        super().__init__()
        self.port_name = port_name
        self.virtual = virtual
        self._run_flag = True

    def stop(self):
        self._run_flag = False

    def run(self):
        port = None
        try:
            if self.virtual:
                self.log_signal.emit(f"Creating virtual MIDI port: '{self.port_name}'...")
                port = mido.open_input(self.port_name, virtual=True)
            else:
                self.log_signal.emit(f"Opening MIDI port: '{self.port_name}'...")
                port = mido.open_input(self.port_name)

            self.status_signal.emit(True)
            self.log_signal.emit("MIDI port connected successfully. Listening for triggers...")
            self.log_signal.emit("Note: Prism is strictly input-only (does not send MIDI outputs), preventing app-side feedback loops.")

            while self._run_flag:
                # Poll port with short timeout to allow thread stop checks
                msg = port.poll()
                if msg:
                    # Log raw message for console output
                    self.log_signal.emit(f"Raw MIDI: {msg}")
                    if msg.type == 'note_on' and msg.velocity > 0:
                        # Convert 0-15 channel representation to 1-16
                        self.midi_signal.emit(msg.channel + 1, msg.note)
                self.msleep(10)

        except Exception as e:
            self.log_signal.emit(f"MIDI Port Error: {e}")
            self.status_signal.emit(False)
        finally:
            if port:
                try:
                    port.close()
                    self.log_signal.emit("MIDI port closed.")
                except Exception:
                    pass
            self.status_signal.emit(False)


class ZonePreviewWidget(QWidget):
    """
    A custom widget that draws a scaled preview of the logical 1920x1080 canvas
    and the zones defined by the user.
    """
    resized = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.zones = []
        self.selected_zone_id = None
        self.setMinimumSize(320, 180)
        self.setMaximumHeight(240)

    def set_zones(self, zones, selected_id=None):
        self.zones = zones
        self.selected_zone_id = selected_id
        self.update()

    def select_zone(self, zone_id):
        self.selected_zone_id = zone_id
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        # 16:9 aspect ratio scaling logic
        w, h = self.width(), self.height()
        target_w = w
        target_h = int(w * 9 / 16)
        if target_h > h:
            target_h = h
            target_w = int(h * 16 / 9)

        # Offset to center the preview box
        dx = (w - target_w) // 2
        dy = (h - target_h) // 2

        # Draw Canvas background
        painter.setBrush(QBrush(QColor("#09090b")))
        painter.setPen(QPen(QColor("#3f3f46"), 1))
        painter.drawRect(dx, dy, target_w, target_h)

        # Draw logical canvas dimensions text
        painter.setPen(QColor("#52525b"))
        painter.setFont(QFont("Arial", 9))
        painter.drawText(dx + 5, dy + 15, "1920 x 1080 Canvas")

        if not self.zones:
            # Draw placeholder text
            painter.setPen(QColor("#71717a"))
            painter.setFont(QFont("Arial", 10, QFont.Bold))
            painter.drawText(QRect(dx, dy, target_w, target_h), Qt.AlignCenter, "No Zones Defined")
            return

        scale_x = target_w / LOGICAL_WIDTH
        scale_y = target_h / LOGICAL_HEIGHT

        # Draw Zones
        for z in self.zones:
            zx, zy, zw, zh = z.get('x', 0), z.get('y', 0), z.get('w', 1920), z.get('h', 1080)
            
            # Scaled coordinates
            rx = int(dx + zx * scale_x)
            ry = int(dy + zy * scale_y)
            rw = int(zw * scale_x)
            rh = int(zh * scale_y)

            # Check if this zone is selected
            is_selected = (z.get('id') == self.selected_zone_id)

            if is_selected:
                painter.setBrush(QBrush(QColor(139, 92, 246, 70))) # Translucent Purple
                painter.setPen(QPen(QColor("#a78bfa"), 2, Qt.DashLine if is_selected else Qt.SolidLine))
            else:
                painter.setBrush(QBrush(QColor(63, 63, 70, 40))) # Translucent Gray
                painter.setPen(QPen(QColor("#52525b"), 1))

            painter.drawRect(rx, ry, rw, rh)

            # Draw Zone label inside the box if it fits
            painter.setFont(QFont("Arial", 8, QFont.Bold if is_selected else QFont.Normal))
            painter.setPen(QColor("#f8f9fa") if is_selected else QColor("#a1a1aa"))
            painter.drawText(QRect(rx + 2, ry + 2, rw - 4, rh - 4), Qt.AlignCenter | Qt.TextWordWrap, z.get('name', ''))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.resized.emit()

    def get_canvas_geometry(self):
        w, h = self.width(), self.height()
        target_w = w
        target_h = int(w * 9 / 16)
        if target_h > h:
            target_h = h
            target_w = int(h * 16 / 9)

        dx = (w - target_w) // 2
        dy = (h - target_h) // 2
        return dx, dy, target_w, target_h


class VideoPlayerSession(QObject):
    """
    Manages the lifecycle and state of a single active video player instance.
    Handles starting from, seeking, checking boundaries, and cleaning up.
    """
    finished = Signal(str)  # Emits playlist_item_id when done
    progress_changed = Signal(str, float)  # Emits item_id, progress (0.0 to 1.0)

    def __init__(self, item_id, file_path, play_from, play_to, zone, zoom_mode, z_index, parent_widget):
        super().__init__()
        self.item_id = item_id
        self.file_path = file_path
        self.play_from = play_from
        self.play_to = play_to
        self.zone = zone
        
        # Safely convert zoom_mode to integer if it is an enum or string
        if hasattr(zoom_mode, 'value'):
            self.zoom_mode = zoom_mode.value
        else:
            self.zoom_mode = int(zoom_mode)
            
        self.z_index = z_index
        self.parent_widget = parent_widget

        self.player = QMediaPlayer()

        self.video_widget = QVideoWidget(parent_widget)
        self.video_widget.setAspectRatioMode(Qt.AspectRatioMode(self.zoom_mode))
        self.player.setVideoOutput(self.video_widget)

        self.has_seeked = False
        
        # Connect signals
        self.player.positionChanged.connect(self.on_position_changed)
        self.player.mediaStatusChanged.connect(self.on_status_changed)

    def start(self):
        # Position the video widget inside the canvas
        self.update_geometry()
        self.video_widget.show()
        
        self.player.setSource(QUrl.fromLocalFile(self.file_path))
        self.player.play()

    def update_geometry(self):
        # Query canvas coordinates from parent widget (accounts for aspect-ratio borders)
        dx, dy, cw, ch = self.parent_widget.get_canvas_geometry()
        scale_x = cw / LOGICAL_WIDTH
        scale_y = ch / LOGICAL_HEIGHT

        zx = dx + int(self.zone.get('x', 0) * scale_x)
        zy = dy + int(self.zone.get('y', 0) * scale_y)
        zw = int(self.zone.get('w', LOGICAL_WIDTH) * scale_x)
        zh = int(self.zone.get('h', LOGICAL_HEIGHT) * scale_y)

        self.video_widget.setGeometry(zx, zy, zw, zh)

    def set_zoom_mode(self, mode):
        self.zoom_mode = int(mode)
        self.video_widget.setAspectRatioMode(Qt.AspectRatioMode(self.zoom_mode))

    def stop(self):
        self.player.stop()
        self.player.positionChanged.disconnect(self.on_position_changed)
        self.player.mediaStatusChanged.disconnect(self.on_status_changed)
        self.video_widget.hide()
        self.video_widget.deleteLater()
        self.finished.emit(self.item_id)

    @Slot(int)
    def on_position_changed(self, pos_ms):
        # Calculate progress
        duration_ms = self.player.duration()
        start_ms = int(self.play_from * 1000)
        end_ms = int(self.play_to * 1000) if self.play_to > 0 else duration_ms
        
        play_duration = end_ms - start_ms
        if play_duration > 0:
            current_progress = (pos_ms - start_ms) / play_duration
            self.progress_changed.emit(self.item_id, current_progress)

        # Check if we exceeded the "Play To" setting
        if self.play_to > 0 and pos_ms >= int(self.play_to * 1000):
            self.stop()

    @Slot(QMediaPlayer.MediaStatus)
    def on_status_changed(self, status):
        # Seek to "Play From" once media becomes loaded/buffered
        if status in (QMediaPlayer.MediaStatus.LoadedMedia, QMediaPlayer.MediaStatus.BufferedMedia):
            if not self.has_seeked:
                if self.play_from > 0:
                    self.player.setPosition(int(self.play_from * 1000))
                self.has_seeked = True
        
        # Stop player if video reaches natural end
        if status == QMediaPlayer.MediaStatus.EndOfMedia:
            self.stop()


class ProjectionWindow(QWidget):
    """
    A separate window that serves as the projection screen/canvas.
    Displays playing video widgets layered dynamically based on Z-Index.
    Can be made borderless, fullscreen, and dragged to a projector.
    """
    closed_signal = Signal()
    session_progress_changed = Signal(str, float)
    session_finished_signal = Signal(str)

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Prism Projection Screen")
        self.resize(960, 540) # Default size, draggable
        self.setStyleSheet("background-color: black;")
        
        # Store active playing sessions: { playlist_item_id: VideoPlayerSession }
        self.active_sessions = {}

    def get_canvas_geometry(self):
        return 0, 0, self.width(), self.height()

    def play_item(self, item, zone, parent_canvas, z_index):
        item_id = item['id']
        # Stop existing session if already playing to prevent duplicates
        if item_id in self.active_sessions:
            self.active_sessions[item_id].stop()

        zoom_mode_val = item.get('zoom_mode', Qt.IgnoreAspectRatio.value)
        if hasattr(zoom_mode_val, 'value'):
            zoom_mode_val = zoom_mode_val.value
        else:
            zoom_mode_val = int(zoom_mode_val)

        session = VideoPlayerSession(
            item_id=item_id,
            file_path=item['file_path'],
            play_from=item.get('play_from', 0.0),
            play_to=item.get('play_to', 0.0),
            zone=zone,
            zoom_mode=zoom_mode_val,
            z_index=z_index,
            parent_widget=parent_canvas
        )
        
        session.finished.connect(self.on_session_finished)
        session.progress_changed.connect(self.session_progress_changed.emit)
        self.active_sessions[item_id] = session
        session.start()
        self.reorder_layers(parent_canvas)

    def update_video_geometries(self):
        for session in self.active_sessions.values():
            session.update_geometry()

    def stop_item(self, item_id):
        if item_id in self.active_sessions:
            self.active_sessions[item_id].stop()

    def stop_all(self):
        # Create a list copy to prevent mutation while iterating
        for session in list(self.active_sessions.values()):
            session.stop()

    @Slot(str)
    def on_session_finished(self, item_id):
        if item_id in self.active_sessions:
            del self.active_sessions[item_id]
        self.session_finished_signal.emit(item_id)

    def update_zone_geometry(self, zone_id, new_zone):
        for session in self.active_sessions.values():
            if session.zone.get('id') == zone_id:
                session.zone = new_zone
                session.update_geometry()

    def update_video_zoom_mode(self, item_id, mode):
        if item_id in self.active_sessions:
            self.active_sessions[item_id].set_zoom_mode(mode)

    def reorder_layers(self, parent_canvas):
        # Sort sessions by Z-index in ascending order
        sorted_sessions = sorted(self.active_sessions.values(), key=lambda s: s.z_index)
        for s in sorted_sessions:
            if s.parent_widget == parent_canvas:
                s.video_widget.raise_()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # Update geometries of all active video widgets to fit the new aspect ratios
        for session in self.active_sessions.values():
            session.update_geometry()

    def mouseDoubleClickEvent(self, event):
        # Double click to toggle Fullscreen
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def keyPressEvent(self, event):
        # Esc to exit fullscreen
        if event.key() == Qt.Key_Escape:
            if self.isFullScreen():
                self.showNormal()
        super().keyPressEvent(event)

    def closeEvent(self, event):
        # Do not call self.stop_all() here so videos keep rendering on preview canvas
        self.closed_signal.emit()
        super().closeEvent(event)


class MainWindow(QMainWindow):
    """
    Main Control Panel (Editor) for the Prism Video Player app.
    Contains Zone Editor, Playlist Editor, MIDI options, and status.
    """
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Prism Video Player - Control Panel")
        self.resize(1200, 750)

        # Set Window Icon if it exists
        icon_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icon.icns")
        if os.path.exists(icon_path):
            self.setWindowIcon(QIcon(icon_path))


        # Application state
        self.zones = []
        self.playlist = []
        self.selected_zone_id = None
        self.midi_thread = None

        # Load default configuration
        self.load_config()

        # Initialize Thumbnail Generator
        self.thumbnail_generator = ThumbnailGenerator()
        self.thumbnail_generator.thumbnail_generated.connect(self.on_thumbnail_generated)

        # Initialize Projection Window
        self.projection_window = ProjectionWindow()
        self.projection_window.closed_signal.connect(self.on_projection_closed)
        self.projection_window.session_progress_changed.connect(self.on_video_progress_changed)
        self.projection_window.session_finished_signal.connect(self.on_video_playback_finished)

        # Setup UI
        self.setup_ui()
        self.apply_theme()
        
        # Connect preview resize to trigger geometry updates when preview hosts videos
        self.preview_widget.resized.connect(self.on_preview_resized)
        
        # Populate UI from state
        self.populate_zones_table()
        self.populate_playlist_tree()
        self.refresh_midi_ports()

        # Show projection window on startup
        self.projection_window.show()

    def setup_ui(self):
        # Main central widget
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        main_layout = QVBoxLayout(central_widget)
        main_layout.setContentsMargins(12, 12, 12, 12)
        main_layout.setSpacing(10)

        # Header Title Bar
        header_widget = QWidget()
        header_layout = QHBoxLayout(header_widget)
        header_layout.setContentsMargins(0, 0, 0, 5)
        
        title_label = QLabel("PRISM VIDEO PLAYER")
        title_label.setObjectName("app_title")
        title_label.setFont(QFont("Arial", 20, QFont.Bold))
        title_label.setStyleSheet("color: #a855f7;") # Purple branding

        self.btn_panic = QPushButton("PANIC (Stop All)")
        self.btn_panic.setObjectName("panic")
        self.btn_panic.clicked.connect(self.panic_stop_all)

        self.btn_toggle_projection = QPushButton("Show Projection Screen")
        self.btn_toggle_projection.setObjectName("primary")
        self.btn_toggle_projection.clicked.connect(self.toggle_projection_screen)

        header_layout.addWidget(title_label)
        header_layout.addStretch()
        header_layout.addWidget(self.btn_panic)
        header_layout.addWidget(self.btn_toggle_projection)
        main_layout.addWidget(header_widget)

        # Splitter for Left Pane (Zones) vs Right Pane (Playlist)
        splitter = QSplitter(Qt.Horizontal)
        splitter.setHandleWidth(8)

        # --- LEFT PANE (Zones Editor) ---
        left_card = QFrame()
        left_card.setObjectName("card")
        left_layout = QVBoxLayout(left_card)
        left_layout.setContentsMargins(12, 12, 12, 12)

        zones_header = QLabel("Video Zones")
        zones_header.setObjectName("header")
        left_layout.addWidget(zones_header)

        # Zones Table
        self.zones_table = QTableWidget()
        self.zones_table.setColumnCount(6)
        self.zones_table.setHorizontalHeaderLabels(["Zone Name", "X", "Y", "Width", "Height", "Actions"])
        self.zones_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.zones_table.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeToContents)
        self.zones_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.zones_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.zones_table.itemSelectionChanged.connect(self.on_zone_selection_changed)
        self.zones_table.itemChanged.connect(self.on_zone_cell_changed)
        left_layout.addWidget(self.zones_table)

        # Add Zone Button
        btn_add_zone = QPushButton("+ Add Zone")
        btn_add_zone.clicked.connect(self.add_new_zone)
        left_layout.addWidget(btn_add_zone)

        # Zone Canvas Preview
        preview_label = QLabel("Canvas Preview (Select zone to highlight)")
        preview_label.setStyleSheet("color: #71717a; font-weight: bold; margin-top: 5px;")
        left_layout.addWidget(preview_label)
        
        self.preview_widget = ZonePreviewWidget()
        left_layout.addWidget(self.preview_widget)

        splitter.addWidget(left_card)

        # --- RIGHT PANE (Playlist Editor) ---
        right_card = QFrame()
        right_card.setObjectName("card")
        right_layout = QVBoxLayout(right_card)
        right_layout.setContentsMargins(12, 12, 12, 12)

        playlist_header = QLabel("Playback Playlist")
        playlist_header.setObjectName("header")
        right_layout.addWidget(playlist_header)

        # Playlist Tree
        self.playlist_tree = PlaylistTreeWidget(self)
        self.playlist_tree.setColumnCount(8)
        self.playlist_tree.setHeaderLabels([
            "Video File / Group", "Play From (s)", "Play To (s)", "Zone", "Zoom Mode", "MIDI Note", "MIDI Ch", "Actions"
        ])
        # Column sizing
        self.playlist_tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        for i in range(1, 7):
            self.playlist_tree.header().setSectionResizeMode(i, QHeaderView.Interactive)
            self.playlist_tree.setColumnWidth(i, 85)
        self.playlist_tree.header().setSectionResizeMode(7, QHeaderView.ResizeToContents)
        self.playlist_tree.filesDropped.connect(self.handle_files_dropped)
        self.playlist_tree.itemMoved.connect(self.rebuild_playlist_from_tree)
        self.playlist_tree.itemChanged.connect(self.on_tree_item_changed)
        
        right_layout.addWidget(self.playlist_tree)

        playlist_buttons = QHBoxLayout()
        btn_add_video = QPushButton("+ Add Video")
        btn_add_video.setObjectName("primary")
        btn_add_video.clicked.connect(self.browse_and_add_video)
        
        btn_add_group = QPushButton("+ Add Group")
        btn_add_group.clicked.connect(self.add_new_group)
        
        btn_save_config = QPushButton("Save Config")
        btn_save_config.clicked.connect(self.save_config_manually)
        
        playlist_buttons.addWidget(btn_add_video)
        playlist_buttons.addWidget(btn_add_group)
        playlist_buttons.addStretch()
        playlist_buttons.addWidget(btn_save_config)
        right_layout.addLayout(playlist_buttons)

        splitter.addWidget(right_card)
        
        # Set initial splitter sizes (40% left, 60% right)
        splitter.setSizes([450, 750])
        main_layout.addWidget(splitter)

        # --- BOTTOM PANE (MIDI & Console Log) ---
        bottom_card = QFrame()
        bottom_card.setObjectName("card")
        bottom_layout = QHBoxLayout(bottom_card)
        bottom_layout.setContentsMargins(12, 12, 12, 12)

        # MIDI Configuration Layout
        midi_setup = QVBoxLayout()
        midi_title = QLabel("Network MIDI Setup")
        midi_title.setStyleSheet("font-weight: bold; color: #00f5d4; font-size: 14px;") # Cyan text
        midi_setup.addWidget(midi_title)

        midi_port_layout = QHBoxLayout()
        midi_port_layout.addWidget(QLabel("MIDI Input Port:"))
        
        self.combo_midi_ports = QComboBox()
        self.combo_midi_ports.setMinimumWidth(200)
        midi_port_layout.addWidget(self.combo_midi_ports)

        btn_refresh_midi = QPushButton("Refresh")
        btn_refresh_midi.clicked.connect(self.refresh_midi_ports)
        midi_port_layout.addWidget(btn_refresh_midi)

        midi_setup.addLayout(midi_port_layout)

        # Toggle create virtual port
        self.chk_virtual_port = QCheckBox("Create Virtual Port (macOS/Linux)")
        self.chk_virtual_port.setStyleSheet("color: #a1a1aa;")
        midi_setup.addWidget(self.chk_virtual_port)

        # MIDI status and connect button
        midi_actions = QHBoxLayout()
        self.btn_connect_midi = QPushButton("Connect")
        self.btn_connect_midi.setObjectName("primary")
        self.btn_connect_midi.clicked.connect(self.toggle_midi_connection)
        
        # Ledger Indicator
        self.midi_indicator = QFrame()
        self.midi_indicator.setFixedSize(14, 14)
        self.midi_indicator.setStyleSheet("background-color: #52525b; border-radius: 7px;")
        
        midi_actions.addWidget(self.btn_connect_midi)
        midi_actions.addWidget(self.midi_indicator)
        midi_actions.addWidget(QLabel("MIDI Activity"))
        midi_actions.addStretch()
        midi_setup.addLayout(midi_actions)

        bottom_layout.addLayout(midi_setup, stretch=1)

        # MIDI Log Console
        console_layout = QVBoxLayout()
        console_title = QLabel("Activity Log Console")
        console_title.setStyleSheet("font-weight: bold; color: #f72585; font-size: 14px;") # Pink accent
        console_layout.addWidget(console_title)

        self.console_log = QTextEdit()
        self.console_log.setObjectName("console")
        self.console_log.setReadOnly(True)
        self.console_log.setPlaceholderText("Prism console ready. MIDI events and errors will log here...")
        console_layout.addWidget(self.console_log)

        bottom_layout.addLayout(console_layout, stretch=2)
        
        # Set bottom layout proportion
        main_layout.addWidget(bottom_card)

        # Simple timer for flashing the MIDI indicator
        self.midi_flash_timer = 0

    def apply_theme(self):
        # Compile stylesheet
        qss = """
        QMainWindow {
            background-color: #0f0f11;
        }
        QWidget {
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            color: #e2e2e7;
            font-size: 12px;
        }
        QFrame#card {
            background-color: #16161a;
            border: 1px solid #27272a;
            border-radius: 8px;
        }
        QLabel#header {
            font-size: 14px;
            font-weight: bold;
            color: #c084fc; /* light purple */
            padding-bottom: 5px;
            border-bottom: 1px solid #3b0764;
            margin-bottom: 5px;
        }
        QPushButton {
            background-color: #27272a;
            border: 1px solid #3f3f46;
            color: #e4e4e7;
            border-radius: 6px;
            padding: 5px 10px;
            font-weight: 500;
        }
        QPushButton:hover {
            background-color: #3f3f46;
            border-color: #52525b;
        }
        QPushButton:pressed {
            background-color: #18181b;
        }
        QPushButton#primary {
            background-color: #7c3aed;
            border: 1px solid #8b5cf6;
            color: white;
        }
        QPushButton#primary:hover {
            background-color: #8b5cf6;
            border-color: #a78bfa;
        }
        QPushButton#primary:pressed {
            background-color: #6d28d9;
        }
        QPushButton#danger {
            background-color: #7f1d1d;
            border: 1px solid #991b1b;
            color: #fca5a5;
            padding: 3px 6px;
        }
        QPushButton#danger:hover {
            background-color: #991b1b;
            border-color: #ef4444;
        }
        QPushButton#panic {
            background-color: #ef4444;
            border: 1px solid #f87171;
            color: white;
            font-weight: bold;
            padding: 5px 15px;
        }
        QPushButton#panic:hover {
            background-color: #dc2626;
            border-color: #ef4444;
        }
        QPushButton#panic:pressed {
            background-color: #991b1b;
        }
        QPushButton#btn_delete_row {
            background-color: #27272a;
            border: 1px solid #3f3f46;
            color: #a1a1aa;
            padding: 3px 6px;
        }
        QPushButton#btn_delete_row:hover {
            background-color: #3f3f46;
            border-color: #52525b;
            color: #e2e2e7;
        }
        QPushButton#btn_thumb {
            background-color: #1a1a1e;
            border: 1px solid #27272a;
            border-radius: 4px;
            padding: 0px;
        }
        QPushButton#btn_thumb:hover {
            border-color: #7c3aed;
        }
        QTableWidget, QTreeWidget {
            background-color: #101012;
            border: 1px solid #27272a;
            border-radius: 6px;
            gridline-color: #1f1f23;
        }
        QTableWidget::item, QTreeWidget::item {
            padding: 4px;
        }
        QTreeWidget::item {
            border-bottom: 1px solid #1c1c1f;
        }
        QTreeWidget::item:hover {
            background-color: #1a1a1e;
        }
        QTreeWidget::item:selected {
            background-color: #3b0764;
            color: #f5f3ff;
        }
        QHeaderView::section {
            background-color: #1e1e24;
            color: #a1a1aa;
            padding: 6px;
            border: none;
            border-bottom: 1px solid #27272a;
            font-weight: bold;
        }
        QSpinBox, QDoubleSpinBox, QLineEdit, QComboBox {
            background-color: #18181b;
            border: 1px solid #27272a;
            border-radius: 4px;
            padding: 3px 6px;
            color: #f4f4f5;
        }
        QSpinBox:focus, QDoubleSpinBox:focus, QLineEdit:focus, QComboBox:focus {
            border: 1px solid #7c3aed;
        }
        QTextEdit#console {
            background-color: #09090b;
            border: 1px solid #1e1e24;
            font-family: Menlo, Consolas, monospace;
            font-size: 11px;
            color: #4ade80; /* green terminal */
            border-radius: 6px;
        }
        QScrollBar:vertical {
            background: #101012;
            width: 8px;
            margin: 0px;
        }
        QScrollBar::handle:vertical {
            background: #27272a;
            min-height: 20px;
            border-radius: 4px;
        }
        QScrollBar::handle:vertical:hover {
            background: #3f3f46;
        }
        QCheckBox {
            spacing: 5px;
        }
        """
        self.setStyleSheet(qss)

    # --- CONFIGURATION (Save/Load) ---
    def save_config(self):
        # Convert any AspectRatioMode enums to plain serializable integers recursively
        def make_serializable(nodes):
            res = []
            for node in nodes:
                node_copy = node.copy()
                if node_copy.get('type') == 'group':
                    node_copy['items'] = make_serializable(node_copy.get('items', []))
                else:
                    if 'zoom_mode' in node_copy:
                        val = node_copy['zoom_mode']
                        if hasattr(val, 'value'):
                            node_copy['zoom_mode'] = val.value
                        else:
                            try:
                                node_copy['zoom_mode'] = int(val)
                            except (TypeError, ValueError):
                                node_copy['zoom_mode'] = 0
                    if 'z_index' in node_copy:
                        del node_copy['z_index']
                res.append(node_copy)
            return res

        serializable_playlist = make_serializable(self.playlist)

        config_data = {
            "zones": self.zones,
            "playlist": serializable_playlist,
            "midi_port": self.combo_midi_ports.currentText(),
            "use_virtual_midi": self.chk_virtual_port.isChecked(),
            "window_geometry": self.saveGeometry().toHex().data().decode(),
            "projection_geometry": self.projection_window.saveGeometry().toHex().data().decode(),
            "projection_visible": self.projection_window.isVisible()
        }
        try:
            with open(DEFAULT_CONFIG_FILE, 'w') as f:
                json.dump(config_data, f, indent=4)
        except Exception as e:
            self.log(f"Error saving config: {e}")

    def load_config(self):
        if not os.path.exists(DEFAULT_CONFIG_FILE):
            # Load default fallback states
            self.zones = [
                {"id": "zone_fullscreen", "name": "Full Screen", "x": 0, "y": 0, "w": 1920, "h": 1080},
                {"id": "zone_left", "name": "Left Half", "x": 0, "y": 0, "w": 960, "h": 1080},
                {"id": "zone_right", "name": "Right Half", "x": 960, "y": 0, "w": 960, "h": 1080},
                {"id": "zone_pip", "name": "Top-Right PIP", "x": 1380, "y": 60, "w": 480, "h": 270}
            ]
            self.playlist = []
            return

        try:
            with open(DEFAULT_CONFIG_FILE, 'r') as f:
                config_data = json.load(f)
                self.zones = config_data.get("zones", [])
                
                raw_playlist = config_data.get("playlist", [])
                # Upgrade legacy flat items to contain type="video"
                upgraded_playlist = []
                for item in raw_playlist:
                    if 'type' not in item:
                        item['type'] = 'video'
                    if item['type'] == 'group':
                        for child in item.get('items', []):
                            if 'type' not in child:
                                child['type'] = 'video'
                    upgraded_playlist.append(item)
                    
                self.playlist = upgraded_playlist
                
                # Restore window geometries if present
                if "window_geometry" in config_data:
                    self.restoreGeometry(bytes.fromhex(config_data["window_geometry"]))
        except Exception as e:
            print(f"Error loading config: {e}")

    def save_config_manually(self):
        self.save_config()
        self.log("Configuration saved successfully to config.json")
        QMessageBox.information(self, "Success", "Configuration saved successfully!")

    # --- ZONE EDITOR LOGIC ---
    def populate_zones_table(self):
        self.zones_table.blockSignals(True)
        self.zones_table.setRowCount(0)
        
        for row, z in enumerate(self.zones):
            self.zones_table.insertRow(row)
            
            # Name (editable)
            item_name = QTableWidgetItem(z.get('name', ''))
            item_name.setData(Qt.UserRole, z.get('id')) # Keep track of the actual ID
            self.zones_table.setItem(row, 0, item_name)

            # X Coordinate SpinBox
            sp_x = SelectAllSpinBox()
            sp_x.setRange(0, 9999)
            sp_x.setValue(z.get('x', 0))
            sp_x.valueChanged.connect(lambda val, zid=z['id']: self.on_zone_spinbox_changed(zid, 'x', val))
            self.zones_table.setCellWidget(row, 1, sp_x)
            
            # Y Coordinate SpinBox
            sp_y = SelectAllSpinBox()
            sp_y.setRange(0, 9999)
            sp_y.setValue(z.get('y', 0))
            sp_y.valueChanged.connect(lambda val, zid=z['id']: self.on_zone_spinbox_changed(zid, 'y', val))
            self.zones_table.setCellWidget(row, 2, sp_y)

            # Width SpinBox
            sp_w = SelectAllSpinBox()
            sp_w.setRange(10, 9999)
            sp_w.setValue(z.get('w', 1920))
            sp_w.valueChanged.connect(lambda val, zid=z['id']: self.on_zone_spinbox_changed(zid, 'w', val))
            self.zones_table.setCellWidget(row, 3, sp_w)

            # Height SpinBox
            sp_h = SelectAllSpinBox()
            sp_h.setRange(10, 9999)
            sp_h.setValue(z.get('h', 1080))
            sp_h.valueChanged.connect(lambda val, zid=z['id']: self.on_zone_spinbox_changed(zid, 'h', val))
            self.zones_table.setCellWidget(row, 4, sp_h)

            # Actions (Delete button)
            btn_del = QPushButton("Delete")
            btn_del.setObjectName("danger")
            # Capture zone ID via lambda closure
            zone_id = z.get('id')
            btn_del.clicked.connect(lambda checked, zid=zone_id: self.delete_zone(zid))
            self.zones_table.setCellWidget(row, 5, btn_del)

        self.zones_table.blockSignals(False)
        self.preview_widget.set_zones(self.zones, self.selected_zone_id)
        self.update_all_playlist_zone_comboboxes()

    def add_new_zone(self):
        zone_id = f"zone_{int(QPoint().manhattanLength() + len(self.zones) + 100)}"
        new_z = {
            "id": zone_id,
            "name": f"New Zone {len(self.zones) + 1}",
            "x": 0,
            "y": 0,
            "w": 960,
            "h": 540
        }
        self.zones.append(new_z)
        self.populate_zones_table()
        
        # Auto scroll to new zone and select it
        last_row = self.zones_table.rowCount() - 1
        self.zones_table.selectRow(last_row)
        self.save_config()

    def delete_zone(self, zone_id):
        # Prevent deleting the last zone to keep layout stable
        if len(self.zones) <= 1:
            QMessageBox.warning(self, "Warning", "You must keep at least one Zone.")
            return

        self.zones = [z for z in self.zones if z.get('id') != zone_id]
        if self.selected_zone_id == zone_id:
            self.selected_zone_id = None
        
        # Clean up mapping of any playlist items referencing deleted zone
        fallback_id = self.zones[0]['id']
        for item in self.playlist:
            if item.get('zone_id') == zone_id:
                item['zone_id'] = fallback_id

        self.populate_zones_table()
        self.populate_playlist_table() # Refresh dropdowns
        self.save_config()

    def on_zone_selection_changed(self):
        selected_ranges = self.zones_table.selectedRanges()
        if selected_ranges:
            row = selected_ranges[0].topRow()
            item = self.zones_table.item(row, 0)
            if item:
                self.selected_zone_id = item.data(Qt.UserRole)
                self.preview_widget.select_zone(self.selected_zone_id)

    def on_zone_cell_changed(self, item):
        row = item.row()
        col = item.column()
        
        if col != 0:
            return # Only Name is a standard cell item now
        
        name_item = self.zones_table.item(row, 0)
        if not name_item:
            return
        
        zone_id = name_item.data(Qt.UserRole)
        # Find zone in state
        zone = None
        for z in self.zones:
            if z.get('id') == zone_id:
                zone = z
                break
        
        if not zone:
            return

        val_text = item.text().strip()
        zone['name'] = val_text

        # Update projection screen rendering on the fly if active
        self.projection_window.update_zone_geometry(zone_id, zone)
        self.preview_widget.set_zones(self.zones, self.selected_zone_id)
        self.update_all_playlist_zone_comboboxes()
        self.save_config()

    def on_zone_spinbox_changed(self, zone_id, field, val):
        # Find zone in state
        zone = None
        for z in self.zones:
            if z.get('id') == zone_id:
                zone = z
                break
        
        if zone:
            zone[field] = val
            # Update projection screen rendering and preview on the fly
            self.projection_window.update_zone_geometry(zone_id, zone)
            self.preview_widget.set_zones(self.zones, self.selected_zone_id)
            self.save_config()

    # --- PLAYLIST EDITOR LOGIC ---
    def populate_playlist_tree(self):
        self.playlist_tree.blockSignals(True)
        self.playlist_tree.clear()
        
        for node in self.playlist:
            if node.get('type') == 'group':
                # Create Group Item
                group_item = QTreeWidgetItem(self.playlist_tree)
                group_item.setText(0, node.get('name', 'New Folder'))
                group_item.setData(0, Qt.UserRole, node)
                
                # Style Group
                font = group_item.font(0)
                font.setBold(True)
                font.setPointSize(12)
                group_item.setFont(0, font)
                group_item.setForeground(0, QColor("#c084fc")) # Purple
                
                # Make editable, dragable, dropable
                group_item.setFlags(group_item.flags() | Qt.ItemIsEditable | Qt.ItemIsDragEnabled | Qt.ItemIsDropEnabled)
                group_item.setExpanded(node.get('expanded', True))
                
                # Actions layout for group (Delete Group button)
                group_act = QWidget()
                group_act_layout = QHBoxLayout(group_act)
                group_act_layout.setContentsMargins(4, 2, 4, 2)
                group_act_layout.setSpacing(4)
                
                btn_del_group = QPushButton("🗑 Delete Group")
                btn_del_group.setObjectName("btn_delete_row")
                btn_del_group.clicked.connect(lambda checked, gid=node['id']: self.delete_group(gid))
                group_act_layout.addWidget(btn_del_group)
                self.playlist_tree.setItemWidget(group_item, 7, group_act)
                
                for child in node.get('items', []):
                    self.create_video_tree_item(child, parent_item=group_item)
            else:
                self.create_video_tree_item(node, parent_item=None)
                
        self.playlist_tree.blockSignals(False)

    def create_video_tree_item(self, item, parent_item):
        if parent_item is None:
            tree_item = QTreeWidgetItem(self.playlist_tree)
        else:
            tree_item = QTreeWidgetItem(parent_item)
            
        tree_item.setData(0, Qt.UserRole, item)
        # Enable dragging, but prevent dropping inside a video item
        tree_item.setFlags((tree_item.flags() | Qt.ItemIsDragEnabled) & ~Qt.ItemIsDropEnabled)
        
        # --- COLUMN 0: Custom VideoFileProgressWidget ---
        filename = os.path.basename(item['file_path']) if item['file_path'] else "No Video Selected"
        thumb_path = self.thumbnail_generator.get_thumb_path(item['file_path']) if item['file_path'] else None
        
        progress_widget = VideoFileProgressWidget(
            thumb_path, filename, item['file_path'], 
            lambda checked, iid=item['id']: self.browse_video_file_for_item(iid), 
            self
        )
        
        # If this video is currently playing, set its visual state immediately!
        if item['id'] in self.projection_window.active_sessions:
            progress_widget.set_playing(True)
            session = self.projection_window.active_sessions[item['id']]
            duration = session.player.duration()
            play_dur = (session.play_to * 1000 - session.play_from * 1000) if session.play_to > 0 else duration
            if play_dur > 0:
                current_progress = (session.player.position() - session.play_from * 1000) / play_dur
                progress_widget.set_progress(current_progress)
                
        self.playlist_tree.setItemWidget(tree_item, 0, progress_widget)
        
        # --- COLUMN 1: Play From ---
        sp_from = SelectAllDoubleSpinBox()
        sp_from.setRange(0.0, 9999.0)
        sp_from.setDecimals(1)
        sp_from.setValue(item.get('play_from', 0.0))
        sp_from.valueChanged.connect(lambda val, iid=item['id']: self.update_playlist_item_field(iid, 'play_from', val))
        self.playlist_tree.setItemWidget(tree_item, 1, sp_from)
        
        # --- COLUMN 2: Play To ---
        sp_to = SelectAllDoubleSpinBox()
        sp_to.setRange(0.0, 9999.0)
        sp_to.setDecimals(1)
        sp_to.setValue(item.get('play_to', 0.0))
        sp_to.setSpecialValueText("End")
        sp_to.valueChanged.connect(lambda val, iid=item['id']: self.update_playlist_item_field(iid, 'play_to', val))
        self.playlist_tree.setItemWidget(tree_item, 2, sp_to)
        
        # --- COLUMN 3: Zone ---
        cb_zone = QComboBox()
        for z in self.zones:
            cb_zone.addItem(z['name'], z['id'])
        idx = cb_zone.findData(item.get('zone_id'))
        if idx >= 0:
            cb_zone.setCurrentIndex(idx)
        cb_zone.currentIndexChanged.connect(lambda idx, iid=item['id'], cb=cb_zone: self.update_playlist_item_field(iid, 'zone_id', cb.itemData(idx)))
        self.playlist_tree.setItemWidget(tree_item, 3, cb_zone)
        
        # --- COLUMN 4: Zoom Mode ---
        cb_zoom = QComboBox()
        cb_zoom.addItem("Stretch", Qt.IgnoreAspectRatio.value)
        cb_zoom.addItem("Crop/Zoom", Qt.KeepAspectRatioByExpanding.value)
        cb_zoom.addItem("Letterbox", Qt.KeepAspectRatio.value)
        
        zoom_mode_val = item.get('zoom_mode', Qt.IgnoreAspectRatio.value)
        if hasattr(zoom_mode_val, 'value'):
            zoom_mode_val = zoom_mode_val.value
        else:
            zoom_mode_val = int(zoom_mode_val)
            
        cb_zoom.setCurrentIndex(cb_zoom.findData(zoom_mode_val))
        cb_zoom.currentIndexChanged.connect(lambda idx, iid=item['id'], cb=cb_zoom: self.update_playlist_item_field(iid, 'zoom_mode', cb.itemData(idx)))
        self.playlist_tree.setItemWidget(tree_item, 4, cb_zoom)
        
        # --- COLUMN 5: MIDI Note ---
        sp_note = MidiNoteSpinBox()
        sp_note.setValue(item.get('midi_note', 60))
        sp_note.valueChanged.connect(lambda val, iid=item['id']: self.update_playlist_item_field(iid, 'midi_note', val))
        self.playlist_tree.setItemWidget(tree_item, 5, sp_note)
        
        # --- COLUMN 6: MIDI Channel ---
        cb_ch = QComboBox()
        cb_ch.addItem("All", 0)
        for ch in range(1, 17):
            cb_ch.addItem(str(ch), ch)
        cb_ch.setCurrentIndex(cb_ch.findData(item.get('midi_channel', 0)))
        cb_ch.currentIndexChanged.connect(lambda idx, iid=item['id'], cb=cb_ch: self.update_playlist_item_field(iid, 'midi_channel', cb.itemData(idx)))
        self.playlist_tree.setItemWidget(tree_item, 6, cb_ch)
        
        # --- COLUMN 7: Actions ---
        act_widget = QWidget()
        act_layout = QHBoxLayout(act_widget)
        act_layout.setContentsMargins(4, 2, 4, 2)
        act_layout.setSpacing(4)
        
        btn_play = QPushButton("▶")
        btn_play.setStyleSheet("color: #4ade80; font-weight: bold; padding: 2px 6px;")
        btn_play.setToolTip("Play Now")
        btn_play.clicked.connect(lambda checked, iid=item['id']: self.trigger_playback_manual_by_id(iid))
        
        btn_stop = QPushButton("■")
        btn_stop.setStyleSheet("color: #f87171; font-weight: bold; padding: 2px 6px;")
        btn_stop.setToolTip("Stop Playback")
        btn_stop.clicked.connect(lambda checked, iid=item['id']: self.stop_playback_manual_by_id(iid))
        
        btn_del = QPushButton("🗑")
        btn_del.setObjectName("btn_delete_row")
        btn_del.setToolTip("Delete Video")
        btn_del.clicked.connect(lambda checked, iid=item['id']: self.delete_playlist_item_by_id(iid))
        
        act_layout.addWidget(btn_play)
        act_layout.addWidget(btn_stop)
        act_layout.addWidget(btn_del)
        self.playlist_tree.setItemWidget(tree_item, 7, act_widget)

    def browse_and_add_video(self):
        file_paths, _ = QFileDialog.getOpenFileNames(
            self, "Select Video File", "", "Videos (*.mp4 *.mov *.avi *.mkv *.m4v);;All Files (*)"
        )
        if not file_paths:
            return

        selected_items = self.playlist_tree.selectedItems()
        target_group_id = None
        if selected_items:
            sel_item = selected_items[0]
            node_data = sel_item.data(0, Qt.UserRole)
            if node_data:
                if node_data.get('type') == 'group':
                    target_group_id = node_data['id']
                elif sel_item.parent():
                    parent_data = sel_item.parent().data(0, Qt.UserRole)
                    if parent_data and parent_data.get('type') == 'group':
                        target_group_id = parent_data['id']

        for fp in file_paths:
            zone_id = self.zones[0]['id'] if self.zones else ""
            item_id = f"item_{int(QPoint().manhattanLength() + len(self.get_flat_video_order()) + 500)}"
            note = (len(self.get_flat_video_order()) % 127) + 1
            channel = (len(self.get_flat_video_order()) // 127) + 1
            
            new_item = {
                "type": "video",
                "id": item_id,
                "file_path": fp,
                "play_from": 0.0,
                "play_to": 0.0,
                "zone_id": zone_id,
                "zoom_mode": Qt.KeepAspectRatio.value,
                "midi_note": note,
                "midi_channel": channel
            }
            
            if target_group_id:
                for node in self.playlist:
                    if node.get('type') == 'group' and node['id'] == target_group_id:
                        node.setdefault('items', []).append(new_item)
                        break
            else:
                self.playlist.append(new_item)

        self.populate_playlist_tree()
        self.save_config()

    def add_new_group(self):
        group_id = f"group_{int(QPoint().manhattanLength() + len(self.playlist) + 700)}"
        new_group = {
            "type": "group",
            "id": group_id,
            "name": f"New Folder {len(self.playlist) + 1}",
            "expanded": True,
            "items": []
        }
        self.playlist.append(new_group)
        self.populate_playlist_tree()
        self.save_config()
        
        # Select and edit the new group name immediately
        tree_item = self.find_tree_item_by_id(group_id)
        if tree_item:
            self.playlist_tree.setCurrentItem(tree_item)
            self.playlist_tree.editItem(tree_item, 0)

    def delete_group(self, group_id):
        group = None
        for node in self.playlist:
            if node.get('type') == 'group' and node['id'] == group_id:
                group = node
                break
        if group:
            for child in group.get('items', []):
                self.projection_window.stop_item(child['id'])
            
            self.playlist = [n for n in self.playlist if n.get('id') != group_id]
            self.populate_playlist_tree()
            self.update_active_sessions_z_indices()
            self.save_config()

    def browse_video_file_for_item(self, item_id):
        file_path, _ = QFileDialog.getOpenFileName(
            self, "Select Video File", "", "Videos (*.mp4 *.mov *.avi *.mkv *.m4v);;All Files (*)"
        )
        if file_path:
            item = self.find_video_by_id(item_id)
            if item:
                item['file_path'] = file_path
                self.populate_playlist_tree()
                self.save_config()

    def update_playlist_item_field(self, item_id, field, val):
        item = self.find_video_by_id(item_id)
        if item:
            item[field] = val
            tree_item = self.find_tree_item_by_id(item_id)
            if tree_item:
                tree_item.setData(0, Qt.UserRole, item)
            
            if field == 'zoom_mode':
                self.projection_window.update_video_zoom_mode(item_id, val)
            self.save_config()

    def delete_playlist_item_by_id(self, item_id):
        self.projection_window.stop_item(item_id)
        
        def remove_from_nodes(nodes):
            for i, node in enumerate(nodes):
                if node.get('type', 'video') == 'video' and node['id'] == item_id:
                    nodes.pop(i)
                    return True
                elif node.get('type') == 'group':
                    if remove_from_nodes(node.get('items', [])):
                        return True
            return False
            
        remove_from_nodes(self.playlist)
        self.populate_playlist_tree()
        self.update_active_sessions_z_indices()
        self.save_config()

    @Slot(str, str)
    def on_thumbnail_generated(self, file_path, thumb_path):
        def find_and_update(parent_item=None):
            if parent_item is None:
                for i in range(self.playlist_tree.topLevelItemCount()):
                    item = self.playlist_tree.topLevelItem(i)
                    update_item(item)
                    find_and_update(item)
            else:
                for i in range(parent_item.childCount()):
                    child = parent_item.child(i)
                    update_item(child)
                    find_and_update(child)

        def update_item(tree_item):
            node_data = tree_item.data(0, Qt.UserRole)
            if node_data and node_data.get('type') == 'video':
                video_node = self.find_video_by_id(node_data['id'])
                if video_node and video_node['file_path'] == file_path:
                    widget = self.playlist_tree.itemWidget(tree_item, 0)
                    if isinstance(widget, VideoFileProgressWidget):
                        widget.btn_thumb.setText("")
                        widget.btn_thumb.setIcon(QIcon(thumb_path))
                        widget.btn_thumb.setIconSize(QSize(46, 25))

        find_and_update()

    def handle_files_dropped(self, file_paths, target_item):
        video_extensions = ('.mp4', '.mov', '.avi', '.mkv', '.m4v')
        valid_paths = [fp for fp in file_paths if fp.lower().endswith(video_extensions)]
        
        if not valid_paths:
            self.log("Dropped files were not valid video formats.")
            return

        target_group_id = None
        if target_item:
            node_data = target_item.data(0, Qt.UserRole)
            if node_data:
                if node_data.get('type') == 'group':
                    target_group_id = node_data['id']
                elif target_item.parent():
                    parent_data = target_item.parent().data(0, Qt.UserRole)
                    if parent_data and parent_data.get('type') == 'group':
                        target_group_id = parent_data['id']

        for fp in valid_paths:
            zone_id = self.zones[0]['id'] if self.zones else ""
            item_id = f"item_{int(QPoint().manhattanLength() + len(self.get_flat_video_order()) + 500)}"
            note = (len(self.get_flat_video_order()) % 127) + 1
            channel = (len(self.get_flat_video_order()) // 127) + 1
            
            new_item = {
                "type": "video",
                "id": item_id,
                "file_path": fp,
                "play_from": 0.0,
                "play_to": 0.0,
                "zone_id": zone_id,
                "zoom_mode": Qt.IgnoreAspectRatio.value, # Default to Stretch
                "midi_note": note,
                "midi_channel": channel
            }
            
            if target_group_id:
                for node in self.playlist:
                    if node.get('type') == 'group' and node['id'] == target_group_id:
                        node.setdefault('items', []).append(new_item)
                        break
            else:
                self.playlist.append(new_item)

        self.populate_playlist_tree()
        self.save_config()
        self.log(f"Successfully drag & dropped {len(valid_paths)} video file(s) into the playlist.")

    def rebuild_playlist_from_tree(self):
        new_playlist = []
        for i in range(self.playlist_tree.topLevelItemCount()):
            top_item = self.playlist_tree.topLevelItem(i)
            node_data = top_item.data(0, Qt.UserRole)
            if not node_data:
                continue
            
            if node_data.get('type') == 'group':
                group_node = {
                    "type": "group",
                    "id": node_data['id'],
                    "name": top_item.text(0),
                    "expanded": top_item.isExpanded(),
                    "items": []
                }
                for j in range(top_item.childCount()):
                    child_item = top_item.child(j)
                    child_data = child_item.data(0, Qt.UserRole)
                    if child_data:
                        if child_data.get('type') == 'group':
                            # Move nested group to top-level of playlist (self-healing flat hierarchy)
                            new_playlist.append(child_data)
                        else:
                            group_node["items"].append(child_data)
                new_playlist.append(group_node)
            else:
                new_playlist.append(node_data)
        
        self.playlist = new_playlist
        self.populate_playlist_tree() # Rebuild cell widgets!
        self.update_active_sessions_z_indices()
        self.save_config()

    def update_active_sessions_z_indices(self):
        flat_videos = self.get_flat_video_order()
        for idx, item in enumerate(flat_videos):
            item_id = item['id']
            if item_id in self.projection_window.active_sessions:
                self.projection_window.active_sessions[item_id].z_index = idx
        
        parent_canvas = self.projection_window if self.projection_window.isVisible() else self.preview_widget
        self.projection_window.reorder_layers(parent_canvas)

    def on_tree_item_changed(self, item, column):
        if column != 0:
            return
        
        node_data = item.data(0, Qt.UserRole)
        if node_data and node_data.get('type') == 'group':
            group_id = node_data['id']
            new_name = item.text(0).strip()
            
            for node in self.playlist:
                if node.get('type') == 'group' and node['id'] == group_id:
                    node['name'] = new_name
                    item.setData(0, Qt.UserRole, node)
                    break
            self.save_config()

    def update_all_playlist_zone_comboboxes(self):
        def update_items(parent_item=None):
            if parent_item is None:
                for i in range(self.playlist_tree.topLevelItemCount()):
                    item = self.playlist_tree.topLevelItem(i)
                    update_combobox(item)
                    update_items(item)
            else:
                for i in range(parent_item.childCount()):
                    child = parent_item.child(i)
                    update_combobox(child)
                    update_items(child)

        def update_combobox(tree_item):
            node_data = tree_item.data(0, Qt.UserRole)
            if node_data and node_data.get('type') == 'video':
                cb_zone = self.playlist_tree.itemWidget(tree_item, 3)
                if isinstance(cb_zone, QComboBox):
                    cb_zone.blockSignals(True)
                    current_zone_id = cb_zone.currentData()
                    cb_zone.clear()
                    for z in self.zones:
                        cb_zone.addItem(z['name'], z['id'])
                    idx = cb_zone.findData(current_zone_id)
                    if idx >= 0:
                        cb_zone.setCurrentIndex(idx)
                    else:
                        cb_zone.setCurrentIndex(0)
                        item_id = node_data['id']
                        video_node = self.find_video_by_id(item_id)
                        if video_node:
                            video_node['zone_id'] = cb_zone.itemData(0)
                    cb_zone.blockSignals(False)

        update_items()

    def trigger_playback_manual_by_id(self, item_id):
        item = self.find_video_by_id(item_id)
        if item:
            if not item['file_path'] or not os.path.exists(item['file_path']):
                self.log(f"Error: Video file not found: {item['file_path'] or 'None'}", color="#ef4444")
                return
            
            zone = None
            for z in self.zones:
                if z['id'] == item['zone_id']:
                    zone = z
                    break
            if not zone:
                zone = {"id": "fallback", "name": "Fallback", "x": 0, "y": 0, "w": 1920, "h": 1080}
                
            flat_videos = self.get_flat_video_order()
            z_index = flat_videos.index(item) if item in flat_videos else 0
            
            self.log(f"Manually playing: {os.path.basename(item['file_path'])} in Zone '{zone['name']}' (z-index={z_index})")
            
            parent_canvas = self.projection_window if self.projection_window.isVisible() else self.preview_widget
            self.projection_window.play_item(item, zone, parent_canvas, z_index)

            # Instantly mark playing visually
            tree_item = self.find_tree_item_by_id(item_id)
            if tree_item:
                widget = self.playlist_tree.itemWidget(tree_item, 0)
                if isinstance(widget, VideoFileProgressWidget):
                    widget.set_playing(True)

    def stop_playback_manual_by_id(self, item_id):
        item = self.find_video_by_id(item_id)
        if item:
            self.projection_window.stop_item(item_id)
            self.log(f"Manually stopped playback: {os.path.basename(item['file_path'])}")

    @Slot(str, float)
    def on_video_progress_changed(self, item_id, progress):
        item = self.find_tree_item_by_id(item_id)
        if item:
            widget = self.playlist_tree.itemWidget(item, 0)
            if isinstance(widget, VideoFileProgressWidget):
                widget.set_playing(True)
                widget.set_progress(progress)

    @Slot(str)
    def on_video_playback_finished(self, item_id):
        item = self.find_tree_item_by_id(item_id)
        if item:
            widget = self.playlist_tree.itemWidget(item, 0)
            if isinstance(widget, VideoFileProgressWidget):
                widget.set_playing(False)

    # --- LOOKUP HELPERS ---
    def get_flat_video_order(self, nodes=None):
        if nodes is None:
            nodes = self.playlist
        flat = []
        for node in nodes:
            if node.get('type', 'video') == 'video':
                flat.append(node)
            elif node.get('type', 'group') == 'group':
                flat.extend(self.get_flat_video_order(node.get('items', [])))
        return flat

    def find_video_by_id(self, item_id, nodes=None):
        if nodes is None:
            nodes = self.playlist
        for node in nodes:
            if node.get('type', 'video') == 'video':
                if node['id'] == item_id:
                    return node
            elif node.get('type') == 'group':
                found = self.find_video_by_id(item_id, node.get('items', []))
                if found:
                    return found
        return None

    def find_tree_item_by_id(self, item_id, parent_item=None):
        if parent_item is None:
            for i in range(self.playlist_tree.topLevelItemCount()):
                item = self.playlist_tree.topLevelItem(i)
                data = item.data(0, Qt.UserRole)
                if data and data.get('id') == item_id:
                    return item
                found = self.find_tree_item_by_id(item_id, item)
                if found:
                    return found
        else:
            for i in range(parent_item.childCount()):
                child = parent_item.child(i)
                data = child.data(0, Qt.UserRole)
                if data and data.get('id') == item_id:
                    return child
                found = self.find_tree_item_by_id(item_id, child)
                if found:
                    return found
        return None

    # --- MIDI WORKER LOGIC ---
    def refresh_midi_ports(self):
        self.combo_midi_ports.clear()
        try:
            ports = mido.get_input_names()
            unique_ports = []
            for p in ports:
                if p not in unique_ports:
                    unique_ports.append(p)
            for p in unique_ports:
                self.combo_midi_ports.addItem(p)
        except Exception as e:
            self.log(f"Error scanning MIDI ports: {e}")
        if sys.platform != 'win32':
            self.combo_midi_ports.addItem("Prism Virtual Input")

    def toggle_midi_connection(self):
        if self.midi_thread and self.midi_thread.isRunning():
            self.midi_thread.stop()
            self.midi_thread.wait()
            self.midi_thread = None
            self.btn_connect_midi.setText("Connect")
            self.btn_connect_midi.setObjectName("primary")
            self.btn_connect_midi.style().unpolish(self.btn_connect_midi)
            self.btn_connect_midi.style().polish(self.btn_connect_midi)
            self.midi_indicator.setStyleSheet("background-color: #52525b; border-radius: 7px;")
            self.log("MIDI listening stopped.")
        else:
            port_name = self.combo_midi_ports.currentText()
            if not port_name:
                QMessageBox.warning(self, "Warning", "Please select or refresh MIDI ports first.")
                return
            is_virtual = (port_name == "Prism Virtual Input")
            self.midi_thread = MidiThread(port_name, virtual=is_virtual)
            self.midi_thread.midi_signal.connect(self.on_midi_note_received)
            self.midi_thread.log_signal.connect(self.log)
            self.midi_thread.status_signal.connect(self.on_midi_status_changed)
            self.midi_thread.start()

    @Slot(bool)
    def on_midi_status_changed(self, connected):
        if connected:
            self.btn_connect_midi.setText("Disconnect")
            self.btn_connect_midi.setStyleSheet("background-color: #b91c1c; border-color: #ef4444; color: white;")
            self.midi_indicator.setStyleSheet("background-color: #2ec4b6; border-radius: 7px;")
        else:
            self.btn_connect_midi.setText("Connect")
            self.btn_connect_midi.setStyleSheet("")
            self.apply_theme()
            self.midi_indicator.setStyleSheet("background-color: #52525b; border-radius: 7px;")

    @Slot(int, int)
    def on_midi_note_received(self, channel, note):
        self.midi_indicator.setStyleSheet("background-color: #00f5d4; border-radius: 7px; border: 2px solid white;")
        from PySide6.QtCore import QTimer
        QTimer.singleShot(150, lambda: self.midi_indicator.setStyleSheet("background-color: #2ec4b6; border-radius: 7px;"))

        if channel == 16 and note == 127:
            self.log("MIDI TRIGGER MATCH: Channel 16, Note 127 -> Triggering PANIC (Stop All)")
            self.panic_stop_all()
            return

        matched_items = []
        flat_videos = self.get_flat_video_order()
        for idx, item in enumerate(flat_videos):
            if item.get('midi_note') == note:
                item_ch = item.get('midi_channel', 0)
                if item_ch == 0 or item_ch == channel:
                    matched_items.append((idx, item))

        if not matched_items:
            self.log(f"MIDI Trigger: Note {note} (Ch {channel}) received, but no matching playlist item found.")
            return

        for idx, item in matched_items:
            self.log(f"MIDI Trigger MATCH: Note {note} (Ch {channel}) -> Playing row {idx + 1}: {os.path.basename(item['file_path'])}")
            self.trigger_playback_manual_by_id(item['id'])

    # --- PROJECTION WINDOW WINDOW CONTROLS ---
    def toggle_projection_screen(self):
        if self.projection_window.isVisible():
            self.projection_window.hide()
            self.btn_toggle_projection.setText("Show Projection Screen")
        else:
            self.projection_window.show()
            self.btn_toggle_projection.setText("Hide Projection Screen")
        self.update_video_parenting()

    def panic_stop_all(self):
        self.projection_window.stop_all()
        self.log("PANIC: Stopped all active video playbacks.")

    @Slot()
    def on_projection_closed(self):
        self.btn_toggle_projection.setText("Show Projection Screen")
        self.update_video_parenting()

    def on_preview_resized(self):
        # If projection screen is hidden, the videos are hosted inside the preview widget
        # and we must scale/reposition them dynamically to the new preview widget geometry
        if not self.projection_window.isVisible():
            self.projection_window.update_video_geometries()

    def update_video_parenting(self):
        new_parent = self.projection_window if self.projection_window.isVisible() else self.preview_widget
        for session in self.projection_window.active_sessions.values():
            session.video_widget.setParent(new_parent)
            session.parent_widget = new_parent
            session.update_geometry()
            session.video_widget.show()
        
        self.projection_window.reorder_layers(new_parent)

    # --- LOGGER CONSOLE ---
    @Slot(str)
    def log(self, message, color=None):
        if color:
            self.console_log.append(f'<span style="color: {color};">{message}</span>')
        else:
            self.console_log.append(message)
        # Move cursor to end
        sb = self.console_log.verticalScrollBar()
        sb.setValue(sb.maximum())
        # Print to stderr for terminal view as well
        print(f"[Prism] {message}", file=sys.stderr)

    # --- APP EXIT ---
    def closeEvent(self, event):
        # Clean up threads and projection windows
        if self.midi_thread and self.midi_thread.isRunning():
            self.midi_thread.stop()
            self.midi_thread.wait()
        
        self.projection_window.stop_all()
        self.projection_window.close()
        self.save_config()
        super().closeEvent(event)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    
    # Configure font size globally for high DPI displays
    app.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    app.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    
    window = MainWindow()
    window.show()
    sys.exit(app.exec())
