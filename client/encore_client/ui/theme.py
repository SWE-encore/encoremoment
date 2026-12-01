"""The workspace's look: light cards on a grey page, one stylesheet.

Only appearance lives here. Widgets keep their own names and texts; the
workspace (ui/workspace.py) puts them into cards built with ``card()``.
The colours are fixed (light) rather than taken from the system palette, so
the app looks the same in macOS dark mode and on Ubuntu.
"""
from __future__ import annotations

from PySide6.QtWidgets import QBoxLayout, QFrame, QLabel, QVBoxLayout, QWidget

PAGE = "#f7f3f4"
CARD = "#ffffff"
BORDER = "#ebe2e5"
TEXT = "#1f1f22"
MUTED = "#6b6b73"
ACCENT = "#a50034"       # LG red: the primary button, card titles, selection
ACCENT_DARK = "#7f0028"  # its hover and the app name
ACCENT_SOFT = "#fbe8ee"  # header band, selected rows and tabs
ACCENT_LINE = "#f1bfcf"

STYLESHEET = f"""
QWidget#workspace {{ background: {PAGE}; }}
QWidget#workspace QLabel {{ color: {TEXT}; background: transparent; }}
QWidget#workspace QFrame#card {{ background: {CARD}; border: 1px solid {BORDER}; border-radius: 10px; }}
QWidget#workspace QFrame#hero {{ background: {ACCENT_SOFT}; border: 1px solid {ACCENT_LINE}; border-radius: 10px; }}
QWidget#workspace QLabel#cardTitle {{ color: {ACCENT}; font-size: 12px; font-weight: 600; }}
QWidget#workspace QLabel#appTitle {{ color: {ACCENT_DARK}; font-size: 18px; font-weight: 700; }}
QWidget#workspace QLabel#note {{ color: {MUTED}; font-size: 12px; }}
QWidget#workspace QLabel#warning {{ color: #a3261f; background: #fdecea; border: 1px solid #f5c2bd;
                  border-radius: 8px; padding: 8px 10px; }}

QWidget#workspace QPushButton {{
    background: {CARD}; color: {TEXT}; border: 1px solid #cfcfd6; border-radius: 7px;
    padding: 6px 14px; min-height: 18px;
}}
QWidget#workspace QPushButton:hover {{ background: {ACCENT_SOFT}; border-color: {ACCENT_LINE}; color: {ACCENT_DARK}; }}
QWidget#workspace QPushButton:pressed {{ background: {ACCENT_LINE}; }}
QWidget#workspace QPushButton:disabled {{ color: #a9a9b0; border-color: {BORDER}; background: #fafafb; }}
QWidget#workspace QPushButton:focus {{ border-color: {ACCENT}; }}
QWidget#workspace QPushButton#primary {{ background: {ACCENT}; color: white; border: 1px solid {ACCENT}; font-weight: 600; }}
QWidget#workspace QPushButton#primary:hover {{ background: {ACCENT_DARK}; border-color: {ACCENT_DARK}; color: white; }}
QWidget#workspace QPushButton#primary:disabled {{ background: #ecd5d8; border-color: #ecd5d8; color: #a7868b; }}

QWidget#workspace QTableWidget, QWidget#workspace QListWidget {{
    background: {CARD}; color: {TEXT}; border: 1px solid {BORDER}; border-radius: 8px;
    alternate-background-color: #fbf7f8; gridline-color: transparent;
    selection-background-color: {ACCENT_SOFT}; selection-color: {ACCENT_DARK};
}}
QWidget#workspace QTableWidget::item, QWidget#workspace QListWidget::item {{ padding: 5px 6px; }}
QWidget#workspace QHeaderView::section {{
    background: #fbf7f8; color: {ACCENT_DARK}; border: none; border-bottom: 2px solid {ACCENT_LINE};
    padding: 6px 8px; font-weight: 600;
}}

QWidget#workspace QTabWidget::pane {{ border: none; }}
QWidget#workspace QTabBar::tab {{
    background: transparent; color: {MUTED}; padding: 6px 14px; margin-right: 4px;
    border: 1px solid transparent; border-radius: 7px;
}}
QWidget#workspace QTabBar::tab:selected {{ background: {ACCENT_SOFT}; color: {ACCENT_DARK}; font-weight: 600;
                                          border-color: {ACCENT_LINE}; }}
QWidget#workspace QTabBar::tab:hover:!selected {{ background: #f6f1f2; color: {TEXT}; }}
"""


def card(title: str | None = None, *widgets: QWidget, spacing: int = 8) -> QFrame:
    """A white rounded card with an optional small title and the widgets stacked inside."""
    frame = QFrame()
    frame.setObjectName("card")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(14, 12, 14, 12)
    layout.setSpacing(spacing)
    if title:
        heading = QLabel(title)
        heading.setObjectName("cardTitle")
        layout.addWidget(heading)
    for widget in widgets:
        layout.addWidget(widget)
    return frame


class ResponsiveRow(QWidget):
    """Cards side by side when there is room, stacked in a narrow window or dock."""

    def __init__(self, breakpoint: int = 760, parent=None) -> None:
        super().__init__(parent)
        self.breakpoint = breakpoint
        self.box = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        self.box.setContentsMargins(0, 0, 0, 0)
        self.box.setSpacing(12)

    def addWidget(self, widget: QWidget) -> None:
        self.box.addWidget(widget, 1)

    def resizeEvent(self, event) -> None:
        # A gap between the two switch points (hysteresis): a width near the
        # breakpoint must not flip the layout back and forth, which made the
        # window shake when the new height brought a scroll bar and back.
        width = event.size().width()
        wide = self.box.direction() == QBoxLayout.Direction.LeftToRight
        if wide and width < self.breakpoint - 40:
            self.box.setDirection(QBoxLayout.Direction.TopToBottom)
        elif not wide and width >= self.breakpoint + 40:
            self.box.setDirection(QBoxLayout.Direction.LeftToRight)
        super().resizeEvent(event)
