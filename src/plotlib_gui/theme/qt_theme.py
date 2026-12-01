"""Shared appearance for the desktop window and the theme preview."""

import os
import sys
from html import escape
from pathlib import Path

from PySide6.QtCore import QDir, QEvent, Qt
from PySide6.QtGui import QFont, QFontDatabase, QResizeEvent
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy

THEME_DIR = Path(__file__).resolve().parent
FONT_DIR = THEME_DIR / "fonts"


def qt_application_args(argv: list[str]) -> list[str]:
    """Use FreeType for consistent Source Han weights on the Windows Qt platform."""
    platform = os.environ.get("QT_QPA_PLATFORM", "")
    explicit_platform = any(arg.split("=", 1)[0] in ("-platform", "--platform") for arg in argv[1:])
    if sys.platform == "win32" and platform in ("", "windows") and not explicit_platform:
        return [*argv, "-platform", "windows:fontengine=freetype"]
    return argv


def plain_tooltip(text: str) -> str:
    """Keep names and multiline messages literal in Qt tooltips."""
    if "<" in text or "&" in text or "\n" in text:
        return f'<div style="white-space: pre-wrap">{escape(text, quote=False)}</div>'
    return text


class ElidedLabel(QLabel):
    """Display available text width and expose the full text on hover."""

    def __init__(self):
        super().__init__()
        self._full_text = ""
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def set_full_text(self, text: str):
        self._full_text = text
        self.setToolTip(plain_tooltip(text))
        self._update_text()

    def resizeEvent(self, event: QResizeEvent):
        super().resizeEvent(event)
        self._update_text()

    def changeEvent(self, event: QEvent):
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self._update_text()

    def _update_text(self):
        text = self.fontMetrics().elidedText(
            self._full_text, Qt.TextElideMode.ElideRight, self.contentsRect().width(),
        )
        self.setText(text)


def user_inter_fonts():
    local_app_data = os.environ.get("LOCALAPPDATA")
    if sys.platform == "win32" and local_app_data:
        user_fonts = Path(local_app_data) / "Microsoft" / "Windows" / "Fonts"
        yield from user_fonts.glob("Inter-VariableFont*.ttf")


def configure_fonts(app):
    source_han = FONT_DIR / "SourceHanSansCN-VF.otf"
    if source_han.is_file():
        QFontDatabase.addApplicationFont(str(source_han))

    for font_file in user_inter_fonts():
        QFontDatabase.addApplicationFont(str(font_file))

    font = app.font()
    available = set(QFontDatabase.families())
    latin_candidates = ["SF Pro", "SF Pro Text", "SF Pro Display", "San Francisco"]
    if sys.platform != "darwin":
        latin_candidates.extend(["Inter", "Segoe UI", "Arial"])
    latin = next((name for name in latin_candidates if name in available), font.family())
    chinese_candidates = [
        "Source Han Sans SC", "Source Han Sans CN", "Source Han Sans CN VF",
        "Source Han Sans SC VF", "思源黑体", "Noto Sans SC", "Noto Sans CJK SC",
        "Microsoft YaHei UI", "Microsoft YaHei",
    ]
    chinese = next((name for name in chinese_candidates if name in available), None)
    font.setFamilies([latin, chinese] if chinese else [latin])
    font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    app.setFont(font)
    return latin


def apply_theme(window):
    QDir.setSearchPaths("plotlibtheme", [str(THEME_DIR)])
    window.setStyleSheet((THEME_DIR / "plotlib.qss").read_text(encoding="utf-8"))


def make_panel(name):
    panel = QFrame()
    panel.setObjectName(name)
    return panel


def make_dialog_footer() -> tuple[QFrame, QHBoxLayout]:
    """建立有统一间距和分隔线的对话框底栏。"""
    footer = QFrame()
    footer.setProperty("role", "dialogFooter")
    layout = QHBoxLayout(footer)
    layout.setContentsMargins(0, 8, 0, 0)
    layout.setSpacing(8)
    return footer, layout


def make_label(text, role):
    label = QLabel()
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setText(text)
    label.setProperty("role", role)
    if role == "display":
        font = label.font()
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, -1.28)
        label.setFont(font)
    return label
