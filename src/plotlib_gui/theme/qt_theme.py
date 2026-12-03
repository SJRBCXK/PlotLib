"""配置 Qt 字体、样式表和通用视觉部件。

由桌面程序和开发预览共用，以便字体回退、提示文本和样式表匹配规则保持一致。
"""

import os
import sys
from collections.abc import Callable, Sequence
from html import escape
from pathlib import Path

from PySide6.QtCore import QDir, QEvent, Qt
from PySide6.QtGui import QFont, QFontDatabase, QIcon, QPainter, QPixmap, QResizeEvent
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy

THEME_DIR = Path(__file__).resolve().parent
FONT_DIR = THEME_DIR / "fonts"


def qt_application_args(argv: list[str]) -> list[str]:
    """为 Windows 上的默认 Qt 平台选择 FreeType，以稳定显示思源字体字重。"""
    platform = os.environ.get("QT_QPA_PLATFORM", "")
    explicit_platform = any(arg.split("=", 1)[0] in ("-platform", "--platform") for arg in argv[1:])
    if sys.platform == "win32" and platform in ("", "windows") and not explicit_platform:
        return [*argv, "-platform", "windows:fontengine=freetype"]
    return argv


def plain_tooltip(text: str) -> str:
    """处理 Qt 提示中的特殊字符和换行，以原文本显示名称与消息。"""
    if "<" in text or "&" in text or "\n" in text:
        return f'<div style="white-space: pre-wrap">{escape(text, quote=False)}</div>'
    return text


class ElidedLabel(QLabel):
    """按可用宽度省略显示文字，并在悬停提示中保留全文。"""

    def __init__(self):
        super().__init__()
        self._full_text = ""
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def set_full_text(self, text: str):
        """设置完整文本，并使提示和当前显示保持同步。"""
        self._full_text = text
        self.setToolTip(plain_tooltip(text))
        self._update_text()

    def resizeEvent(self, event: QResizeEvent):
        """根据调整后的可用宽度更新省略文本。"""
        super().resizeEvent(event)
        self._update_text()

    def changeEvent(self, event: QEvent):
        """字体改变时重新计算显示宽度。"""
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self._update_text()

    def _update_text(self):
        text = self.fontMetrics().elidedText(
            self._full_text, Qt.TextElideMode.ElideRight, self.contentsRect().width(),
        )
        self.setText(text)


def user_inter_fonts():
    """在 Windows 用户字体目录中查找本机安装的 Inter 字体。"""
    local_app_data = os.environ.get("LOCALAPPDATA")
    if sys.platform == "win32" and local_app_data:
        user_fonts = Path(local_app_data) / "Microsoft" / "Windows" / "Fonts"
        yield from user_fonts.glob("Inter-VariableFont*.ttf")


def configure_fonts(app):
    """注册可用字体并设置应用默认字体，返回采用的拉丁字族。"""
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
    """注册主题资源路径并读取应用共享的 Qt 样式表。"""
    QDir.setSearchPaths("plotlibtheme", [str(THEME_DIR)])
    window.setStyleSheet((THEME_DIR / "plotlib.qss").read_text(encoding="utf-8"))


def render_hidpi_icon(
    width: int, height: int, draw: Callable[[QPainter, QIcon.Mode], None], *,
    modes: Sequence[QIcon.Mode] = (QIcon.Mode.Normal,),
) -> QIcon:
    """按逻辑尺寸绘制 1×、2× 和 3× 图标，交给 Qt 按屏幕倍率选择。"""
    icon = QIcon()
    for mode in modes:
        for scale in (1, 2, 3):
            pixmap = QPixmap(width * scale, height * scale)
            pixmap.setDevicePixelRatio(scale)
            pixmap.fill(Qt.GlobalColor.transparent)
            with QPainter(pixmap) as painter:
                draw(painter, mode)
            icon.addPixmap(pixmap, mode)
    return icon


def make_panel(name):
    """创建供 Qt 样式表按对象名匹配的框架。"""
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


def make_action_button(text: str, *, primary: bool = False, compact: bool = False) -> QPushButton:
    """创建符合共享主题的按钮，由对话框明确指定默认动作。"""
    button = QPushButton(text)
    button.setProperty("variant", "primary" if primary else "neutral")
    if compact:
        button.setProperty("density", "compact")
    button.setAutoDefault(False)
    return button


def make_label(text, role):
    """创建纯文本标签，并用角色属性选取主题样式。"""
    label = QLabel()
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setText(text)
    label.setProperty("role", role)
    if role == "display":
        font = label.font()
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, -1.28)
        label.setFont(font)
    return label
