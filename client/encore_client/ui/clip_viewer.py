"""The saved clip player without the film player (``--no-player``).

With the film player, a clip shows in its big video area and the window's
progress bar trims it (ui/clip_stage.py, player/window.py). Without it, this
widget takes the place of the bare video under the Saved clips buttons and gives
the clip the same things: the audience camera and the screen as it was at the
same moments (ui/screen_view.py), as Camera and Screen tabs or side by side, and
a progress bar over the whole clip file whose two yellow borders can be dragged
to keep more or less of it (ui/trim_bar.py). Letting go of a border saves the new
part to the clip index (``ClipPanel.save_range``). It shows only while a clip is
loaded; Stop clip hides it.
"""
from __future__ import annotations

from PySide6.QtCore import QTimer
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QTabBar, QVBoxLayout, QWidget

from .screen_view import ScreenView
from .trim_bar import CLIP_HINT, clip_time, make_trim_bar

STOPPED = QMediaPlayer.PlaybackState.StoppedState
PLAYING = QMediaPlayer.PlaybackState.PlayingState
CAMERA, SCREEN = 0, 1
PICTURE_PX = 300   # height of the camera and screen pictures


class ClipViewer(QWidget):
    """Plays ``clips`` (a ClipPanel) in its place under the Saved clips buttons."""

    def __init__(self, clips, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.clips = clips
        self._dragging = False
        self.title = QLabel()
        self.title.setWordWrap(True)
        self.view_tabs = QTabBar()
        self.view_tabs.addTab("Camera")
        self.view_tabs.addTab("Screen")
        self.view_tabs.setToolTip("Camera: the audience. Screen: the screen at the same moment.")
        self.side_by_side = QPushButton()
        self.side_by_side.setCheckable(True)
        self.side_by_side.setChecked(True)   # the window is wide enough for both
        bar = QHBoxLayout()
        bar.setContentsMargins(0, 0, 0, 0)
        bar.addWidget(self.title, 1)
        bar.addWidget(self.view_tabs)
        bar.addWidget(self.side_by_side)

        self.screen = ScreenView(clips)
        pictures = QHBoxLayout()
        pictures.setContentsMargins(0, 0, 0, 0)
        pictures.setSpacing(4)
        panel_layout = clips.layout()
        _take(panel_layout, clips.video)   # this viewer goes where the bare video was
        clips.video.setMinimumSize(0, PICTURE_PX)
        self.screen.setMinimumSize(0, PICTURE_PX)
        pictures.addWidget(clips.video, 1)
        pictures.addWidget(self.screen, 1)

        self.play_btn = QPushButton("Play")
        self.slider, self.trim_lane, slider_box = make_trim_bar()
        self.slider.setRange(0, 0)
        self.trim_lane.show()
        self.time_label = QLabel("--:-- / --:--")
        controls = QHBoxLayout()
        controls.setContentsMargins(0, 0, 0, 0)
        controls.addWidget(self.play_btn)
        controls.addWidget(slider_box, 1)
        controls.addWidget(self.time_label)
        self.hint = QLabel(CLIP_HINT)
        self.hint.setWordWrap(True)
        self.hint.setObjectName("faint")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(6)
        layout.addLayout(bar)
        layout.addLayout(pictures, 1)
        layout.addLayout(controls)
        layout.addWidget(self.hint)
        panel_layout.addWidget(self)
        self.hide()
        self._hint_back = QTimer(self)   # the "saved" line turns back into the hint
        self._hint_back.setSingleShot(True)
        self._hint_back.setInterval(6000)
        self._hint_back.timeout.connect(lambda: self.hint.setText(CLIP_HINT))

        self.view_tabs.currentChanged.connect(lambda _index: self._show_pictures())
        self.side_by_side.toggled.connect(lambda _on: self._show_pictures())
        self.play_btn.clicked.connect(clips.toggle)
        self.slider.sliderPressed.connect(self._drag_start)
        self.slider.sliderReleased.connect(self._drag_end)
        self.slider.sliderMoved.connect(clips.seek)
        self.trim_lane.border_moved.connect(self._move_border)
        self.trim_lane.border_released.connect(self._save_border)
        clips.player.playbackStateChanged.connect(self._clip_state)
        clips.player.positionChanged.connect(lambda _position: self.tick())
        clips.player.durationChanged.connect(lambda _duration: self.tick())
        self._show_pictures()

    def view(self) -> str:
        """"side by side", "camera" or "screen"."""
        if self.side_by_side.isChecked():
            return "side by side"
        return "screen" if self.view_tabs.currentIndex() == SCREEN else "camera"

    def _show_pictures(self) -> None:
        view = self.view()
        side = view == "side by side"
        self.side_by_side.setText("Tabs" if side else "Side by side")
        self.side_by_side.setToolTip("Show the camera and the screen as tabs" if side
                                     else "Show the camera and the screen next to each other")
        self.view_tabs.setVisible(not side)
        self.clips.video.setVisible(view in ("camera", "side by side"))
        self.screen.setVisible(view in ("screen", "side by side"))

    def _clip_state(self, state) -> None:
        if state == STOPPED:
            # At the end of the file the player stops just before it reports
            # EndOfMedia, and ClipPanel then pauses it on the last frame: look again.
            QTimer.singleShot(0, self._after_stop)
            return
        self.title.setText(f"Reaction clip: {self.clips.now_playing}")
        if self.isHidden():
            self.show()
            self.screen.start()
        self.tick()

    def _after_stop(self) -> None:
        if self.clips.player.playbackState() == STOPPED:
            self.screen.stop()
            self.hide()

    def tick(self) -> None:
        """The bar, the borders, the time and Play/Pause, from the clip player."""
        clips = self.clips
        pos, dur = clips.player.position(), clips.player.duration()
        chosen = clips.play_range()
        if dur > 0 and self.slider.maximum() != dur:
            self.slider.setRange(0, dur)
        if not self._dragging:
            self.slider.setValue(pos)
        self.slider.set_chosen(chosen)
        self.trim_lane.update()
        self.time_label.setText(clip_time(pos, chosen))
        self.play_btn.setText("Pause" if clips.player.playbackState() == PLAYING else "Play")

    def _drag_start(self) -> None:
        self._dragging = True
        self.clips.seek(self.slider.value())

    def _drag_end(self) -> None:
        self._dragging = False
        self.clips.seek(self.slider.value())

    def _move_border(self, border: str, value: int) -> None:
        chosen = self.clips.move_border(border, value)
        if chosen is not None:
            self.slider.set_chosen(chosen)
            self.slider.setValue(chosen[0] if border == "start" else chosen[1])
            self.time_label.setText(clip_time(self.slider.value(), chosen))

    def _save_border(self) -> None:
        chosen = self.clips.play_range()
        if chosen is None:
            return
        length = f"Clip length {(chosen[1] - chosen[0]) / 1000:.1f} s"
        self.hint.setText(f"{length}, saved." if self.clips.save_range()
                          else f"{length} for now: not saved to the clip index.")
        self._hint_back.start()


def _take(layout, widget) -> None:
    index = layout.indexOf(widget)
    if index >= 0:
        layout.takeAt(index)
