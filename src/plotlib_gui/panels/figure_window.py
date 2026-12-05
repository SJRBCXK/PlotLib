"""为绘图画布提供样式一致的 MDI 子窗口。

图窗负责标题栏、拖动、窗口操作与布局。画布及可选工具栏由窗口管理层提供。
"""

from collections.abc import Callable
from math import ceil

from PySide6.QtCore import QEvent, QObject, QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QCloseEvent,
    QColor,
    QHideEvent,
    QIcon,
    QMouseEvent,
    QPainter,
    QPen,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QMdiArea,
    QMdiSubWindow,
    QPushButton,
    QSizeGrip,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from plotlib_gui.i18n import ui_text
from plotlib_gui.panels.edit_dialogs import format_edit_fields
from plotlib_gui.theme.qt_theme import ElidedLabel, plain_tooltip, render_hidpi_icon
from plotlib_gui.view_types import PageMismatchValues

_TITLE_HEIGHT = 36
_MINIMIZED_WIDTH = 204
_MINIMIZED_HEIGHT = _TITLE_HEIGHT + 4
_CASCADE_STEP_X = 32
_CASCADE_STEP_Y = _TITLE_HEIGHT + 4


def _window_icon(action: str) -> QIcon:
    def draw(painter: QPainter, _mode: QIcon.Mode):
        ink = QColor("#0f172a")
        painter.setPen(QPen(ink, 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap, Qt.PenJoinStyle.MiterJoin))
        if action == "minimize":
            painter.fillRect(3, 10, 10, 2, ink)
        elif action == "maximize":
            painter.drawRect(4, 4, 8, 8)
        elif action == "restore":
            painter.drawPolyline([QPoint(6, 5), QPoint(6, 3), QPoint(13, 3), QPoint(13, 10), QPoint(11, 10)])
            painter.drawRect(3, 6, 7, 7)
        else:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(ink, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap))
            painter.drawLine(4, 4, 12, 12)
            painter.drawLine(12, 4, 4, 12)

    return render_hidpi_icon(16, 16, draw)


def _arrange_minimized(area: QMdiArea) -> int:
    """排布最小化图窗，返回底部停靠区的上边界。"""
    viewport = area.viewport()
    visible_icons = [
        window for window in area.subWindowList()
        if isinstance(window, FigureWindow) and window.isMinimized() and window.isVisible()
    ]
    if not visible_icons or viewport.width() <= 0:
        return viewport.height()
    rows_available = max(1, viewport.height() // _MINIMIZED_HEIGHT)
    columns_needed = ceil(len(visible_icons) / rows_available)
    minimum_width = max(window.minimumSizeHint().width() for window in visible_icons)
    preferred_width = min(_MINIMIZED_WIDTH, viewport.width() // columns_needed)
    width = min(viewport.width(), max(minimum_width, preferred_width))
    columns = max(1, viewport.width() // width)
    dock_height = ceil(len(visible_icons) / columns) * _MINIMIZED_HEIGHT
    bottom = max(viewport.height(), dock_height)
    for index, window in enumerate(visible_icons):
        row, column = divmod(index, columns)
        window.setGeometry(column * width, bottom - (row + 1) * _MINIMIZED_HEIGHT, width, _MINIMIZED_HEIGHT)
    return bottom - dock_height


def cascade_subwindows(area: QMdiArea):
    """在可用视口内层叠可见图窗，按标题栏所需的空间增加列。"""
    windows = [
        window for window in area.subWindowList(QMdiArea.WindowOrder.StackingOrder)
        if window.isVisible() and not window.isMinimized()
    ]
    viewport = area.viewport()
    if not windows or viewport.width() <= 0 or viewport.height() <= 0:
        return

    active = area.activeSubWindow()
    for window in windows:
        if window.isMaximized():
            window.showNormal()

    width, height = viewport.width(), viewport.height()
    limits = [window.minimumSizeHint().expandedTo(window.minimumSize()) for window in windows]
    min_width = min(width, max(1, max(size.width() for size in limits)))
    min_height = min(height, max(1, max(size.height() for size in limits)))
    available_height = max(min_height, _arrange_minimized(area))

    # 多一列可以减少每列需要露出的标题栏数。空间不足时再收紧纵向步距。
    rows_with_full_titles = 1 + (available_height - min_height) // _CASCADE_STEP_Y
    columns = min(ceil(len(windows) / rows_with_full_titles), width // min_width)
    rows = ceil(len(windows) / columns)
    column_width = width // columns
    offsets = max(1, rows - 1)
    step_y = min(_CASCADE_STEP_Y, (available_height - min_height) // offsets)
    ratio_width, ratio_height = (0.82, 0.85) if len(windows) == 1 else (0.74, 0.78)
    window_width = min(column_width, max(min_width, round(column_width * ratio_width)))
    window_height = min(available_height - (rows - 1) * step_y,
                        max(min_height, round(available_height * ratio_height)))
    step_x = min(_CASCADE_STEP_X, (column_width - window_width) // offsets)
    for index, window in enumerate(windows):
        row, column = divmod(index, columns)
        window.setGeometry(column * column_width + row * step_x, row * step_y, window_width, window_height)
        window.raise_()

    if active is not None and active in windows:
        area.setActiveSubWindow(active)


class _FigureTitleBar(QFrame):
    def __init__(self, window: FigureWindow):
        super().__init__()
        self._window = window
        self._drag_offset: QPoint | None = None
        self._maximize_icon = _window_icon("maximize")
        self._restore_icon = _window_icon("restore")
        self.setObjectName("figureTitleBar")
        self.setFixedHeight(_TITLE_HEIGHT)
        self.setProperty("active", False)

        self._title = ElidedLabel()
        self._title.setObjectName("figureWindowTitle")
        self._title.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._minimize = self._button(ui_text("figure.minimize"), _window_icon("minimize"), window.showMinimized)
        self._toggle = self._button(ui_text("figure.maximize"), self._maximize_icon, window.toggle_maximized)
        close = self._button(ui_text("common.close"), _window_icon("close"), window.close)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 0, 4, 0)
        layout.setSpacing(4)
        layout.addWidget(self._title, 1)
        layout.addWidget(self._minimize)
        layout.addWidget(self._toggle)
        layout.addWidget(close)
        window.windowTitleChanged.connect(self.set_title)

    def set_title(self, title: str):
        self._title.set_full_text(title)
        self.setToolTip(plain_tooltip(title))

    def update_state(self, *, active: bool, minimized: bool, maximized: bool):
        if self.property("active") != active:
            self.setProperty("active", active)
            self.style().unpolish(self)
            self.style().polish(self)
            self.update()
        restore = minimized or maximized
        toggle_name = ui_text("figure.restore") if restore else ui_text("figure.maximize")
        self._toggle.setIcon(self._restore_icon if restore else self._maximize_icon)
        self._toggle.setToolTip(toggle_name)
        self._toggle.setAccessibleName(toggle_name)
        self._minimize.setEnabled(not minimized)

    def _button(self, title: str, icon: QIcon, action: Callable[[], object]) -> QToolButton:
        button = QToolButton(self)
        button.setProperty("role", "figureControl")
        button.setFixedSize(28, 28)
        button.setIcon(icon)
        button.setIconSize(QSize(16, 16))
        button.setToolTip(title)
        button.setAccessibleName(title)
        button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        button.clicked.connect(action)
        return button

    def mousePressEvent(self, event: QMouseEvent):
        if event.button() == Qt.MouseButton.LeftButton:
            window = self._window
            area = window.mdiArea()
            if area is not None:
                area.setActiveSubWindow(window)
            if not window.isMaximized() and not window.isMinimized():
                self._drag_offset = event.globalPosition().toPoint() - window.pos()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent):
        if self._drag_offset is not None:
            target = event.globalPosition().toPoint() - self._drag_offset
            viewport = self._window.parentWidget()
            if viewport is not None:
                horizontal_limit = viewport.width() - self._window.width()
                left, right = sorted((0, horizontal_limit))
                target.setX(max(left, min(target.x(), right)))
                target.setY(max(0, min(target.y(), viewport.height() - _TITLE_HEIGHT)))
            self._window.move(target)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent):
        self._drag_offset = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = None
            self._window.toggle_maximized()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class FigureWindow(QMdiSubWindow):
    """为由外部提供的画布和工具栏管理 MDI 子窗口外观。"""
    closed = Signal(object)
    activated = Signal(object)
    edit_requested = Signal(object)
    open_page_requested = Signal(object)

    def __init__(self, title: str = ""):
        super().__init__()
        self._window_id: int | str | None = None
        self._active = False
        self._minimized = False
        self._content: QWidget | None = None
        self._toolbar: QWidget | None = None

        chrome = QFrame()
        chrome.setObjectName("figureChrome")
        self._header = _FigureTitleBar(self)
        self.setWindowFlags(Qt.WindowType.SubWindow | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle(title)

        self._toolbar_host = QFrame()
        self._toolbar_host.setObjectName("figureToolbar")
        self._toolbar_layout = QHBoxLayout(self._toolbar_host)
        self._toolbar_layout.setContentsMargins(0, 0, 0, 0)
        self._toolbar_layout.setSpacing(8)
        self._stale_pages = ElidedLabel()
        self._stale_pages.setProperty("role", "empty")
        self._stale_pages.hide()
        self._edit = QPushButton(ui_text("edit.figure"))
        self._edit.setProperty("variant", "neutral")
        self._edit.setAutoDefault(False)
        self._edit.clicked.connect(self.request_edit)
        self._edit.hide()
        self._open_page = QPushButton(ui_text("edit.open_page"))
        self._open_page.setProperty("variant", "neutral")
        self._open_page.setAutoDefault(False)
        self._open_page.clicked.connect(self._request_independent_page)
        self._open_page.hide()
        self._toolbar_layout.addWidget(self._stale_pages, 1)
        self._toolbar_layout.addWidget(self._open_page)
        self._toolbar_layout.addWidget(self._edit)
        self._toolbar_host.hide()

        self._canvas_host = QWidget()
        self._canvas_host.setMinimumSize(120, 88)
        self._canvas_layout = QGridLayout(self._canvas_host)
        self._canvas_layout.setContentsMargins(0, 0, 0, 0)
        self._grip = QSizeGrip(self._canvas_host)
        self._grip.setFixedSize(14, 14)
        self._grip.setToolTip(ui_text("figure.resize"))
        self._canvas_layout.addWidget(self._grip, 0, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom)

        body = QVBoxLayout(chrome)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        body.addWidget(self._header)
        body.addWidget(self._toolbar_host)
        body.addWidget(self._canvas_host, 1)
        self.setWidget(chrome)

    def set_window_id(self, window_id: int | str):
        """设置激活及关闭信号所携带的窗口标识。"""
        self._window_id = window_id

    def set_editing_enabled(self, enabled: bool, *, choose_page: bool = False):
        """启用图窗编辑按钮，多页结果用明确的选页措辞。"""
        self._edit.setText(ui_text("edit.choose_page" if choose_page else "edit.figure"))
        self._edit.setVisible(enabled)
        self._update_toolbar_visibility()

    def request_edit(self):
        """将编辑目标交给接线层，也供画布双击后的接线回调调用。"""
        if self._window_id is not None and not self._edit.isHidden() and not self.isMinimized():
            self.edit_requested.emit(self._window_id)

    def set_page_mismatch(self, mismatch: PageMismatchValues | None):
        """标明旧累积画面过时，并显示受影响的独立页和设置。"""
        message = "" if mismatch is None else ui_text(
            "edit.pages_stale", pages=", ".join(map(str, mismatch["pages"])), fields=format_edit_fields(mismatch["fields"]),
        )
        self._stale_pages.set_full_text(message)
        self._stale_pages.setAccessibleName(message)
        self._stale_pages.setVisible(bool(message))
        self._open_page.setVisible(bool(message))
        self._update_toolbar_visibility()

    def _request_independent_page(self):
        if self._window_id is not None:
            self.open_page_requested.emit(self._window_id)

    def _update_toolbar_visibility(self):
        visible = self._toolbar is not None or not self._edit.isHidden() or not self._stale_pages.isHidden()
        self._toolbar_host.setVisible(visible and not self.isMinimized())

    def set_content(self, widget: QWidget):
        """把新的绘图控件装入内容区并移除先前内容。"""
        if widget is self._content:
            return
        if self._content is not None:
            self._canvas_layout.removeWidget(self._content)
            self._content.hide()
            self._content.deleteLater()
        self._content = widget
        self._canvas_layout.addWidget(widget, 0, 0)
        widget.show()
        self._grip.raise_()

    def set_toolbar(self, widget: QWidget | None):
        """替换画布上方的工具栏，传入 None 时隐藏工具栏区域。"""
        if widget is self._toolbar:
            return
        if self._toolbar is not None:
            self._toolbar_layout.removeWidget(self._toolbar)
            self._toolbar.hide()
            self._toolbar.deleteLater()
        self._toolbar = widget
        if widget is not None:
            self._toolbar_layout.insertWidget(0, widget, 1)
            widget.show()
        self._update_toolbar_visibility()

    def toggle_maximized(self):
        """在正常显示和最大化之间切换子窗口。"""
        if self.isMaximized() or self.isMinimized():
            self.showNormal()
        else:
            self.showMaximized()

    def changeEvent(self, event: QEvent):
        """状态变化时更新标题栏与最小化窗口的排布。"""
        super().changeEvent(event)
        if event.type() != QEvent.Type.WindowStateChange or not hasattr(self, "_toolbar_host"):
            return
        active = bool(self.windowState() & Qt.WindowState.WindowActive)
        minimized = self.isMinimized()
        maximized = self.isMaximized()
        self._header.update_state(active=active, minimized=minimized, maximized=maximized)
        if self._minimized != minimized:
            self._minimized = minimized
            self._canvas_host.setVisible(not minimized)
            self._update_toolbar_visibility()
            self._queue_arrangement()
        newly_active = active and not self._active
        self._active = active
        if newly_active and self._window_id is not None:
            self.activated.emit(self._window_id)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """在 MDI 视口尺寸变化后重新排布最小化窗口。"""
        if self._minimized and isinstance(watched, QMdiArea) and event.type() == QEvent.Type.Resize:
            self._queue_arrangement()
        return super().eventFilter(watched, event)

    def showEvent(self, event: QShowEvent):
        """显示时监听 MDI 尺寸变化，供最小化窗口重新排布。"""
        super().showEvent(event)
        area = self.mdiArea()
        if area is not None:
            area.installEventFilter(self)
        if self._minimized:
            self._queue_arrangement()

    def hideEvent(self, event: QHideEvent):
        """窗口隐藏后请求刷新其他最小化窗口的位置。"""
        super().hideEvent(event)
        if self._minimized:
            self._queue_arrangement()

    def closeEvent(self, event: QCloseEvent):
        """关闭时发出窗口标识供管理层回收资源。"""
        super().closeEvent(event)
        if event.isAccepted() and self._window_id is not None:
            self.closed.emit(self._window_id)

    def _queue_arrangement(self):
        area = self.mdiArea()
        if area is not None:
            QTimer.singleShot(0, area, lambda: _arrange_minimized(area))
