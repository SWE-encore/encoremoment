"""Live camera and screen while a session records, and the detector's receipt.

Left: the webcam frames the session pairs with its microphone audio. Right: the
screen being recorded (clips/screen.py), while Screen is on. The line under them
says whether the detector has confirmed a camera frame. It sends that receipt
(``demo_scores``) only when it has a face model, so a server without one (V1 started
without ``--face-python``) never confirms a frame: its reactions come from sound
alone.
"""
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from ..clock import monotonic_ms
from ..session.session import Conn

NO_RECEIPT_MS = 10_000   # after this long without a receipt, say what it may mean


class FrameView(QWidget):
    def __init__(self, name):
        super().__init__()
        self.setAccessibleName(name)
        self.setMinimumSize(120, 105)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.key = None
        self.image = QImage()
        self.placeholder = ""

    def display(self, frame, placeholder=""):
        """A camera frame, ``(generation, capture_ms, 320×180 RGB)``, or None."""
        self.show_image(frame[:2] if frame is not None else None,
                        lambda: QImage(frame[2], 320, 180, 960, QImage.Format.Format_RGB888).copy(),
                        placeholder)

    def display_screen(self, preview, placeholder=""):
        """A screen frame, ``(number, width, height, stride, RGB)`` (clips/screen.py), or None."""
        self.show_image(("screen", preview[0]) if preview is not None else None,
                        lambda: QImage(preview[4], preview[1], preview[2], preview[3],
                                       QImage.Format.Format_RGB888).copy(),
                        placeholder)

    def show_image(self, key, make_image, placeholder=""):
        if self.key == key and self.placeholder == placeholder:
            return
        self.key, self.placeholder = key, placeholder
        self.image = make_image() if key is not None else QImage()
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#15211f"))
        if self.image.isNull():
            painter.setPen(QColor("#c2d2cb"))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                             self.placeholder)
        else:
            size = self.image.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
            target = QRect(0, 0, size.width(), size.height())
            target.moveCenter(self.rect().center())
            painter.drawImage(target, self.image)
        painter.end()


class CaptureMonitor(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        views = QHBoxLayout()
        layout.addLayout(views)
        self.local = FrameView("Live webcam")
        self.screen = FrameView("Live screen")
        for view in (self.local, self.screen):
            column = QVBoxLayout()
            column.addWidget(QLabel(view.accessibleName()))
            column.addWidget(view)
            views.addLayout(column)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self._waiting_since = None   # when the camera started waiting for a receipt

    def refresh(self, recorder, session, screen=None, unavailable=None):
        """``screen``: the ScreenRecorder (clips/screen.py), or None without screen recording;
        ``unavailable``: why it cannot record on this computer (macOS, Wayland), or None."""
        camera_on = session.view.sensors["camera"].enabled
        frame = recorder.latest_face() if camera_on else None
        self.local.display(frame, "Waiting for camera" if camera_on else "Camera off")
        if unavailable:
            self.screen.display_screen(None, f"Screen recording unavailable: {unavailable}.")
        elif screen is None:
            self.screen.display_screen(None, "Screen recording is not available here")
        elif not screen.on:
            self.screen.display_screen(None, "Screen off")
        else:
            self.screen.display_screen(screen.latest_preview(), "Waiting for the screen")
        self.status.setText(self._receipt(session, camera_on))

    def _receipt(self, session, camera_on):
        confirmed = session.confirmed_image
        waiting = (camera_on and session.state is Conn.CONNECTED and confirmed is None
                   and session.view.sensors["microphone"].enabled)
        if not waiting:
            self._waiting_since = None
        elif self._waiting_since is None:
            self._waiting_since = monotonic_ms()
        if not camera_on:
            return "Turn on the camera to see its frames."
        if session.state is not Conn.CONNECTED:
            return "Waiting for a connection to the detector."
        if not session.view.sensors["microphone"].enabled:
            return "Turn on the microphone to send paired camera frames."
        if confirmed is None:
            waited = monotonic_ms() - self._waiting_since
            if waited < NO_RECEIPT_MS:
                return "Waiting for the detector to confirm a camera frame."
            return (f"The detector has not confirmed a camera frame in {waited // 1000} s. "
                    "A server without a face model never does: its reactions come from sound alone.")
        age = max(0, monotonic_ms() - confirmed[1]) // 1000
        return (f"Detector confirmed a camera frame {age} s ago · "
                f"capture to reply {session.image_reply_ms} ms")

    def hideEvent(self, event):
        for view in (self.local, self.screen):
            view.display(None)
        self._waiting_since = None
        super().hideEvent(event)
