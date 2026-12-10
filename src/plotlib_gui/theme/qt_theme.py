"""配置 Qt 字体、样式表和通用视觉部件。

由桌面程序和开发预览共用，以便字体回退、提示文本和样式表匹配规则保持一致。
"""

import os
import sys
from collections.abc import Callable, Sequence
from html import escape
from pathlib import Path

from PySide6.QtCore import QDir, QEvent, QObject, QRect, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPainter, QPalette, QPixmap, QResizeEvent, QWindow
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QLayout, QPushButton, QSizePolicy, QWidget

THEME_DIR = Path(__file__).resolve().parent
FONT_DIR = THEME_DIR / "fonts"


def _font_profile() -> str:
    """读取 Windows 字体对照方案，未指定时沿用现有渲染。"""
    return os.environ.get("PLOTLIB_GUI_FONT_MODE", "legacy") if sys.platform == "win32" else "legacy"


def qt_application_args(argv: list[str]) -> list[str]:
    """保留调用方的平台参数；在 Windows 上按字体对照方案选择 Qt 字体引擎。"""
    platform = os.environ.get("QT_QPA_PLATFORM", "")
    explicit_platform = any(arg.split("=", 1)[0] in ("-platform", "--platform") for arg in argv[1:])
    if sys.platform == "win32" and _font_profile() != "native" and platform in ("", "windows") and not explicit_platform:
        return [*argv, "-platform", "windows:fontengine=freetype"]
    return argv


def _hinting(ratio: float) -> QFont.HintingPreference:
    return QFont.HintingPreference.PreferFullHinting if ratio < 1.25 else QFont.HintingPreference.PreferNoHinting


class _WindowHinting(QObject):
    """按 Window 所在的屏幕倍率更新 hinting，让不同屏幕上的窗口独立适配。"""

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.DevicePixelRatioChange and isinstance(watched, QWindow):
            widget = watched.property("plotlibHintingWidget")
            if isinstance(widget, QWidget):
                self._apply(widget, watched.devicePixelRatio())
            return False
        if event.type() not in (QEvent.Type.Show, QEvent.Type.DevicePixelRatioChange):
            return False
        if not isinstance(watched, QWidget) or watched.windowType() not in (Qt.WindowType.Window, Qt.WindowType.Dialog):
            return False
        if (window := watched.windowHandle()) is not None:
            if window.property("plotlibHintingWidget") is None:
                window.setProperty("plotlibHintingWidget", watched)
                window.screenChanged.connect(lambda screen: self._apply(watched, screen.devicePixelRatio())
                                             if screen is not None else None)
            self._apply(watched, window.devicePixelRatio())
        return False

    @staticmethod
    def _apply(window: QWidget, ratio: float):
        font = window.font()
        hinting = _hinting(ratio)
        if font.hintingPreference() != hinting:
            font.setHintingPreference(hinting)
            window.setFont(font)


def plain_tooltip(text: str) -> str:
    """处理 Qt 提示中的特殊字符和换行，以原文本显示名称与消息。"""
    if "<" in text or "&" in text or "\n" in text:
        return f'<div style="white-space: pre-wrap">{escape(text, quote=False)}</div>'
    return text


def draw_marked_cell_frame(
    painter: QPainter, rect: QRect, *,
    top: bool = True, right: bool = True, bottom: bool = True, left: bool = True,
) -> None:
    """沿外露边画细线，两条外露边相交处画直角折钩。

    单格与连续矩形选区传入完整区域，使用默认四边。离散或不规则选区逐格传入，
    与同一标记选区内的上、右、下、左邻格相接的一边传入 False。
    """
    if rect.isEmpty():
        return
    x0, y0 = rect.x(), rect.y()
    width, height = rect.width(), rect.height()
    x1, y1 = x0 + width, y0 + height
    edge = QColor("#93c5fd")
    for exposed, x in ((left, x0), (right, x1 - 1)):
        if exposed:
            painter.fillRect(QRect(x, y0, 1, height), edge)
    for exposed, y in ((top, y0), (bottom, y1 - 1)):
        if exposed:
            painter.fillRect(QRect(x0, y, width, 1), edge)

    corner = QColor("#1e40af")
    arm_width, arm_height = min(width, 6), min(height, 6)
    stroke_width, stroke_height = min(width, 2), min(height, 2)
    horizontal_edges = ((top, y0, y0), (bottom, y1 - stroke_height, y1 - arm_height))
    vertical_edges = ((left, x0, x0), (right, x1 - arm_width, x1 - stroke_width))
    for horizontal, horizontal_y, vertical_y in horizontal_edges:
        for vertical, horizontal_x, vertical_x in vertical_edges:
            if horizontal and vertical:
                painter.fillRect(QRect(horizontal_x, horizontal_y, arm_width, stroke_height), corner)
                painter.fillRect(QRect(vertical_x, vertical_y, stroke_width, arm_height), corner)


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


def with_tabular_digits(font: QFont) -> QFont:
    """复制字体并请求 OpenType 的 ``tnum`` 特性，实际支持由字体决定。"""
    result = QFont(font)
    tag = QFont.Tag.fromString("tnum")
    if tag is not None:
        result.setFeature(tag, 1)
    return result


def configure_fonts(app):
    """注册可用字体并设置应用默认字体，返回采用的拉丁字族。"""
    source_han = FONT_DIR / "SourceHanSansCN-VF.otf"
    profile = _font_profile()
    system_faces = profile in ("native", "hinted")
    available = set(QFontDatabase.families())
    windows_dir = os.environ.get("WINDIR")
    if system_faces and windows_dir:
        # 离屏预览可能不枚举 Windows 字体，仍使用同一批系统静态字形。
        font_dir = Path(windows_dir) / "Fonts"
        for family, files in (("Segoe UI", ("segoeui.ttf", "segoeuib.ttf")),
                              ("Microsoft YaHei UI", ("msyh.ttc", "msyhbd.ttc"))):
            if family not in available:
                for name in files:
                    if (path := font_dir / name).is_file():
                        QFontDatabase.addApplicationFont(str(path))
        available = set(QFontDatabase.families())
    if source_han.is_file() and (not system_faces or not available.intersection({"Microsoft YaHei UI", "Microsoft YaHei"})):
        QFontDatabase.addApplicationFont(str(source_han))

    for font_file in user_inter_fonts():
        QFontDatabase.addApplicationFont(str(font_file))

    font = app.font()
    available = set(QFontDatabase.families())
    if sys.platform == "win32" and windows_dir and "Consolas" not in available:
        # Windows 的离屏 Qt 平台有时不枚举系统字体，直接注册本机等宽字体。
        consolas = Path(windows_dir) / "Fonts" / "consola.ttf"
        if consolas.is_file():
            QFontDatabase.addApplicationFont(str(consolas))
    latin_candidates = ["SF Pro", "SF Pro Text", "SF Pro Display", "San Francisco"]
    if sys.platform != "darwin":
        latin_candidates.extend(["Inter", "Segoe UI", "Arial"])
    chinese_candidates = [
        "Source Han Sans SC", "Source Han Sans CN", "Source Han Sans CN VF",
        "Source Han Sans SC VF", "思源黑体", "Noto Sans SC", "Noto Sans CJK SC",
        "Microsoft YaHei UI", "Microsoft YaHei",
    ]
    if system_faces:
        latin_candidates.insert(0, "Segoe UI")
        chinese_candidates[:0] = ["Microsoft YaHei UI", "Microsoft YaHei"]
    latin = next((name for name in latin_candidates if name in available), font.family())
    chinese = next((name for name in chinese_candidates if name in available), None)
    font.setFamilies([latin, chinese] if chinese else [latin])
    if profile == "hinted":
        screen = app.primaryScreen()
        font.setHintingPreference(_hinting(screen.devicePixelRatio() if screen is not None else 1.0))
        app.installEventFilter(_WindowHinting(app))
    if profile != "native":
        font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    app.setFont(with_tabular_digits(font))
    return latin


def apply_theme(window):
    """注册主题资源路径并读取应用共享的 Qt 样式表。"""
    QDir.setSearchPaths("plotlibtheme", [str(THEME_DIR)])
    palette = window.palette()
    palette.setColor(QPalette.ColorRole.PlaceholderText, QColor("#94a3b8"))
    window.setPalette(palette)
    window.setStyleSheet((THEME_DIR / "plotlib.qss").read_text(encoding="utf-8"))


def render_hidpi_icon(
    width: int, height: int, draw: Callable[[QPainter, QIcon.Mode], None], *,
    modes: Sequence[QIcon.Mode] = (QIcon.Mode.Normal,),
) -> QIcon:
    """按常见 Windows 缩放倍率绘制图标，交给 Qt 按屏幕倍率选择。"""
    icon = QIcon()
    for mode in modes:
        for scale in (1, 1.25, 1.5, 2, 3):
            pixmap = QPixmap(round(width * scale), round(height * scale))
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


class FormGrid(QGridLayout):
    """让两列表单的标签与输入控件对齐底边，控件列可横向伸缩。"""

    def __init__(
        self, parent: QWidget | None = None, *, horizontal_spacing: int = 12, vertical_spacing: int = 8,
    ):
        super().__init__(parent)
        self.setContentsMargins(0, 0, 0, 0)
        self.setHorizontalSpacing(horizontal_spacing)
        self.setVerticalSpacing(vertical_spacing)
        self.setColumnStretch(1, 1)
        self._next_row = 0

    def add_row(self, label: str | QLabel | None, field: QWidget | QLayout, *, stretch_field: bool = True):
        """添加一行，可将条件显示的控件独立放在输入列。"""
        row = self._next_row
        self._next_row += 1
        bottom = Qt.AlignmentFlag.AlignBottom
        if isinstance(label, str):
            label = make_label(label, "label") if label else None
        if label is not None:
            label.setProperty("role", "label")
            if isinstance(field, QWidget):
                label.setBuddy(field)
            self.addWidget(label, row, 0, Qt.AlignmentFlag.AlignLeft | bottom)
        if isinstance(field, QLayout):
            self.addLayout(field, row, 1)
        else:
            self.addWidget(field, row, 1, bottom if stretch_field else Qt.AlignmentFlag.AlignLeft | bottom)

    def add_span(self, widget: QWidget):
        """添加跨越两列的小节标题、提示或复选框。"""
        self.addWidget(widget, self._next_row, 0, 1, 2)
        self._next_row += 1


def make_input_row(*fields: tuple[QWidget, int], spacing: int = 8) -> QHBoxLayout:
    """按给定伸缩比例排布同一行中的输入、标签与按钮。"""
    layout = QHBoxLayout()
    layout.setSpacing(spacing)
    for field, stretch in fields:
        layout.addWidget(field, stretch, Qt.AlignmentFlag.AlignBottom)
    return layout
