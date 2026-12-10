"""The window without the film player (--no-player): the Screen switch in the REC bar,
the live camera and screen view, and the saved clip player with the screen of the
same moments and the trim borders (ui/workspace.py, ui/capture_monitor.py,
ui/clip_viewer.py, clips/screen.py)."""
import json
import os
import shutil
import time
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtWidgets import QApplication, QPushButton, QWidget

from encore_client.__main__ import ROOT
from encore_client.clips.panel import ClipPanel
from encore_client.session.session import Conn, Session
from encore_client.ui import capture_monitor
from encore_client.ui.clip_viewer import ClipViewer
from encore_client.ui.trim_bar import CLIP_HINT

PLAYING = QMediaPlayer.PlaybackState.PlayingState
PAUSED = QMediaPlayer.PlaybackState.PausedState
STOPPED = QMediaPlayer.PlaybackState.StoppedState
TRIM = [5_000, 20_000]   # the 25 s sample clip: 5 s margin, 15 s chosen, 5 s margin
TEST_SOURCE = "videotestsrc is-live=true pattern=ball ! video/x-raw,width=640,height=400"


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def index(tmp_path):
    """clip_001 (25 s) with trim borders; the 18 s clip_002 file stands in for its screen
    recording, which started 3 s into the camera clip."""
    data = json.loads((ROOT / "samples/clip_index.json").read_text())
    for row in data["clips"]:
        if row["clip_id"] == "clip_001":
            row["trim_ms"] = TRIM
            row["coverage_ms"] = [[100_000, 125_000]]
            row["screen"] = {"path": "clips/clip_002_partial.mp4", "coverage_ms": [[103_000, 121_000]]}
    (tmp_path / "clip_index.json").write_text(json.dumps(data))
    shutil.copytree(ROOT / "samples/clips", tmp_path / "clips")
    return tmp_path / "clip_index.json"


def wait_for(app, predicate, timeout=8):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return
        time.sleep(0.01)
    assert predicate(), "UI condition timed out"


def play(app, clips, clip_id="clip_001"):
    clips.list.setCurrentRow(next(i for i, c in enumerate(clips.clips) if c.clip_id == clip_id))
    clips.play_button.click()
    wait_for(app, lambda: clips.player.duration() > 0 and clips.player.playbackState() == PLAYING)


def row_of(index, clip_id="clip_001"):
    return next(r for r in json.loads(index.read_text())["clips"] if r["clip_id"] == clip_id)


class FakeScreen:
    def __init__(self):
        self.on = False
        self.error = None
        self.sessions = set()
        self.preview = None

    def turn_on(self):
        self.on = True
        return True

    def turn_off(self):
        self.on = False

    def poll(self):
        pass

    def latest_preview(self):
        return self.preview if self.on else None


# ---- the saved clip player ------------------------------------------------------------

def test_the_clip_shows_with_its_screen_side_by_side_and_hides_on_stop(app, index):
    clips = ClipPanel(index)
    viewer = ClipViewer(clips)
    clips.resize(1000, 900)
    clips.show()
    try:
        assert viewer.isHidden(), "nothing to show before a clip plays"
        assert clips.layout().indexOf(viewer) >= 0 and clips.video.parent() is not clips
        play(app, clips)
        wait_for(app, lambda: viewer.isVisible() and viewer.screen.active)
        assert viewer.view() == "side by side" and viewer.side_by_side.text() == "Tabs"
        assert clips.video.isVisible() and viewer.screen.isVisible() and not viewer.view_tabs.isVisible()
        assert viewer.title.text().startswith("Reaction clip:")
        clips.seek(8_000)   # the screen recording starts 3 s into the clip
        wait_for(app, lambda: viewer.screen.showing_screen())
        wait_for(app, lambda: abs(viewer.screen.player.position() - (clips.player.position() - 3_000)) < 400)

        viewer.side_by_side.setChecked(False)
        viewer.view_tabs.setCurrentIndex(1)
        assert viewer.view() == "screen" and viewer.screen.isVisible() and not clips.video.isVisible()
        viewer.view_tabs.setCurrentIndex(0)
        assert viewer.view() == "camera" and clips.video.isVisible() and not viewer.screen.isVisible()

        clips.stop_button.click()
        wait_for(app, lambda: viewer.isHidden())
        assert not viewer.screen.active
    finally:
        clips.player.stop()
        clips.close()


def test_play_pause_and_the_trim_borders_are_saved(app, index):
    clips = ClipPanel(index)
    viewer = ClipViewer(clips)
    clips.resize(1000, 900)
    clips.show()
    try:
        play(app, clips)
        wait_for(app, lambda: viewer.slider.maximum() == clips.player.duration())
        viewer.tick()
        assert viewer.slider.chosen == tuple(TRIM) and viewer.trim_lane.isVisible()
        assert viewer.time_label.text().endswith("/ 00:15") and viewer.play_btn.text() == "Pause"

        viewer.play_btn.click()
        wait_for(app, lambda: clips.player.playbackState() == PAUSED)
        viewer.tick()
        assert viewer.play_btn.text() == "Play"

        viewer.trim_lane.border_moved.emit("start", 2_000)   # into the margin before
        viewer.trim_lane.border_moved.emit("end", 22_000)    # and after
        assert clips.play_range() == (2_000, 22_000) and viewer.slider.chosen == (2_000, 22_000)
        viewer.trim_lane.border_released.emit()
        assert row_of(index)["trim_ms"] == [2_000, 22_000]
        assert viewer.hint.text() == "Clip length 20.0 s, saved."
        viewer._hint_back.timeout.emit()
        assert viewer.hint.text() == CLIP_HINT
        viewer.tick()
        assert viewer.time_label.text().endswith("/ 00:20")
    finally:
        clips.player.stop()
        clips.close()


# ---- the REC bar and the live view -----------------------------------------------------

def _workspace(monkeypatch, tmp_path):
    from encore_client.clips.recorder import DesktopRecorder
    from encore_client.ui.workspace import Workspace

    class ClipList(QWidget):   # the clip player would probe the host audio device
        def __init__(self, index, **kwargs):
            super().__init__()
            self.clips = []
            self.player = SimpleNamespace(stop=lambda: None)

        def sync(self):
            pass

    monkeypatch.setattr("encore_client.ui.workspace.ClipPanel", ClipList)
    session = Session("ws://unused", "ses-screen-bar")
    return session, Workspace(session, None, tmp_path / "clips.json", recorder_factory=DesktopRecorder)


def test_the_rec_bar_has_a_screen_switch_next_to_camera_and_mic(app, tmp_path, monkeypatch):
    session, workspace = _workspace(monkeypatch, tmp_path)
    try:
        workspace.show()
        session.state = Conn.CONNECTED
        workspace.refresh()
        assert workspace.screen_toggle.isHidden(), "no screen recording on this computer"

        screen = FakeScreen()
        workspace.add_screen_recording(screen)
        workspace.refresh()
        app.processEvents()
        bar = workspace.camera_toggle.parentWidget().layout()
        order = [bar.indexOf(w) for w in (workspace.camera_toggle, workspace.mic_toggle,
                                          workspace.screen_toggle, workspace.session_panel.end_btn)]
        assert order == sorted(order), "Camera, Mic, Screen, then End"
        assert workspace.screen_toggle.isVisible() and workspace.screen_toggle.isEnabled()
        assert workspace.screen_toggle.text() == "Screen off"

        workspace.screen_toggle.click()
        assert screen.on and workspace.screen_toggle.text() == "Screen on"
        assert workspace.screen_toggle.property("on") is True
        workspace.screen_toggle.click()
        assert not screen.on and workspace.screen_toggle.text() == "Screen off"

        workspace.screen_panel.unavailable_reason = "screen recording needs an X11 desktop session"
        workspace.refresh()
        assert not workspace.screen_toggle.isEnabled() and "X11" in workspace.screen_toggle.toolTip()
    finally:
        workspace.shutdown()
        workspace.close()


def test_the_live_view_shows_the_screen_and_the_detector_receipt_as_text(app, tmp_path, monkeypatch):
    session, workspace = _workspace(monkeypatch, tmp_path)
    clock = [1_000_000]
    monkeypatch.setattr(capture_monitor, "monotonic_ms", lambda: clock[0])
    screen = FakeScreen()
    try:
        workspace.add_screen_recording(screen)
        session.state = Conn.CONNECTED
        workspace.show()
        workspace.refresh()
        app.processEvents()
        toggle = next(button for button in workspace.live_page.findChildren(QPushButton)
                      if "Live camera and screen" in button.text())
        toggle.click()
        monitor = workspace.capture_monitor
        assert monitor.screen.accessibleName() == "Live screen"
        workspace.refresh()
        assert monitor.screen.image.isNull() and monitor.screen.placeholder == "Screen off"

        screen.on = True
        workspace.refresh()
        assert monitor.screen.placeholder == "Waiting for the screen"
        screen.preview = (1, 4, 2, 12, bytes(range(24)))
        workspace.refresh()
        assert monitor.screen.image.width() == 4 and monitor.screen.image.height() == 2

        session.set_sensor("camera", True)
        session.set_sensor("microphone", True)
        workspace.refresh()
        assert monitor.status.text() == "Waiting for the detector to confirm a camera frame."
        clock[0] += capture_monitor.NO_RECEIPT_MS + 2_000
        workspace.refresh()
        assert "has not confirmed a camera frame in 12 s" in monitor.status.text()
        assert "sound alone" in monitor.status.text()
        session.confirmed_image, session.image_reply_ms = (1, clock[0] - 1_000, b""), 202
        workspace.refresh()
        assert monitor.status.text() == "Detector confirmed a camera frame 1 s ago · capture to reply 202 ms"

        toggle.click()
        assert monitor.screen.image.isNull() and monitor.local.image.isNull()
    finally:
        workspace.shutdown()
        workspace.close()


def test_the_screen_recording_keeps_a_small_live_frame(app, tmp_path):
    pytest.importorskip("gi")
    from encore_client.clips.screen import PREVIEW_WIDTH, ScreenCapture, ScreenRecorder
    recorder = ScreenRecorder(tmp_path / "index.json",
                              capture_factory=lambda d: ScreenCapture(d, source=TEST_SOURCE))
    assert recorder.latest_preview() is None, "off"
    assert recorder.turn_on()
    try:
        wait_for(app, lambda: recorder.latest_preview() is not None, timeout=10)
        number, width, height, stride, data = recorder.latest_preview()
        assert (width, height) == (PREVIEW_WIDTH, PREVIEW_WIDTH * 400 // 640)
        assert stride >= 3 * width and len(data) == stride * height
        wait_for(app, lambda: (recorder.poll(), len(recorder.video) >= 1)[1], timeout=10)  # still recording
        wait_for(app, lambda: recorder.latest_preview()[0] > number, timeout=5)   # and the frame is live
    finally:
        recorder.turn_off()
    assert recorder.latest_preview() is None


def test_on_macos_the_screen_switch_and_view_say_it_is_not_available(app, tmp_path, monkeypatch):
    from encore_client.platform_support import screen_capture_unavailable_reason
    from encore_client.ui.theme import BASE_STYLE
    reason = screen_capture_unavailable_reason("darwin", {})
    session, workspace = _workspace(monkeypatch, tmp_path)
    try:
        workspace.add_screen_recording(FakeScreen(), reason)
        session.state = Conn.CONNECTED
        workspace.show()
        workspace.refresh()
        app.processEvents()
        assert workspace.screen_toggle.isVisible() and not workspace.screen_toggle.isEnabled()
        assert workspace.screen_toggle.text() == "Screen off" and "macOS" in workspace.screen_toggle.toolTip()
        workspace.screen_toggle.click()
        assert not workspace.screen.on
        toggle = next(button for button in workspace.live_page.findChildren(QPushButton)
                      if "Live camera and screen" in button.text())
        toggle.click()
        workspace.refresh()
        assert "macOS" in workspace.capture_monitor.screen.placeholder
    finally:
        workspace.shutdown()
        workspace.close()
    assert BASE_STYLE in [key.lower().capitalize() for key in __import__(
        "PySide6.QtWidgets", fromlist=["QStyleFactory"]).QStyleFactory.keys()], "shipped with every PySide6"
