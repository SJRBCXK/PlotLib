"""为绘图画布提供样式一致的 MDI 子窗口。

图窗负责标题栏、拖动、窗口操作与布局。画布及可选工具栏由窗口管理层提供。
"""

from collections.abc import Callable, Sequence
from math import ceil, isfinite

from PySide6.QtCore import QEvent, QMetaMethod, QObject, QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QCloseEvent,
    QColor,
    QContextMenuEvent,
    QFontDatabase,
    QHideEvent,
    QIcon,
    QKeyEvent,
    QKeySequence,
    QMouseEvent,
    QPainter,
    QPen,
    QShowEvent,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMdiArea,
    QMdiSubWindow,
    QMenu,
    QPushButton,
    QSizeGrip,
    QSizePolicy,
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
_CASCADE_STEP_X = 32
ZOOM_STEP = 1.15
ZOOM_SHORTCUTS = (
    ("figure_zoom_in", ("Ctrl+=", "Ctrl++", "Ctrl+Num++"), "figure.zoom_in"),
    ("figure_zoom_out", ("Ctrl+-", "Ctrl+Num+-"), "figure.zoom_out"),
    ("figure_zoom_reset", ("Ctrl+0", "Ctrl+Num+0"), "figure.zoom_reset"),
)
_EDIT_SECTION_LABELS = {
    "page": "appearance.general", "axes": "figure.section_axes", "appearance": "plot_style.appearance",
    "members": "edit.members", "curves": "edit.curves", "bars": "bar.series",
}
_ZOOM_KEYS = {Qt.Key.Key_Equal, Qt.Key.Key_Plus, Qt.Key.Key_Minus, Qt.Key.Key_0}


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
    dock_row_height = max(window._header.sizeHint().height() for window in visible_icons) + 4
    rows_available = max(1, viewport.height() // dock_row_height)
    columns_needed = ceil(len(visible_icons) / rows_available)
    minimum_width = max(window.minimumSizeHint().width() for window in visible_icons)
    preferred_width = min(_MINIMIZED_WIDTH, viewport.width() // columns_needed)
    width = min(viewport.width(), max(minimum_width, preferred_width))
    columns = max(1, viewport.width() // width)
    dock_height = ceil(len(visible_icons) / columns) * dock_row_height
    bottom = max(viewport.height(), dock_height)
    for index, window in enumerate(visible_icons):
        row, column = divmod(index, columns)
        window.setGeometry(column * width, bottom - (row + 1) * dock_row_height, width, dock_row_height)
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
    title_step = max((window._header.sizeHint().height() for window in windows if isinstance(window, FigureWindow)),
                     default=_TITLE_HEIGHT) + 4
    rows_with_full_titles = 1 + (available_height - min_height) // title_step
    columns = min(ceil(len(windows) / rows_with_full_titles), width // min_width)
    rows = ceil(len(windows) / columns)
    column_width = width // columns
    offsets = max(1, rows - 1)
    step_y = min(title_step, (available_height - min_height) // offsets)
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
        self.setMinimumHeight(_TITLE_HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.setProperty("active", False)

        self._badge = QLabel()
        self._badge.setObjectName("figureBatchBadge")
        self._badge.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self._badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._badge.setMinimumHeight(20)
        self._badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._badge.hide()
        self._title = ElidedLabel()
        self._title.setObjectName("figureWindowTitle")
        self._title.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._minimize = self._button(ui_text("figure.minimize"), _window_icon("minimize"), window.showMinimized)
        self._toggle = self._button(ui_text("figure.maximize"), self._maximize_icon, window.toggle_maximized)
        close = self._button(ui_text("common.close"), _window_icon("close"), window.close)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 0, 4, 0)
        layout.setSpacing(4)
        labels = QHBoxLayout()
        labels.setSpacing(8)
        labels.addWidget(self._badge)
        labels.addWidget(self._title, 1)
        layout.addLayout(labels, 1)
        layout.addWidget(self._minimize)
        layout.addWidget(self._toggle)
        layout.addWidget(close)

    def sizeHint(self) -> QSize:
        return super().sizeHint().expandedTo(self.minimumSize())

    def set_title(self, title: str, tag: str, full_title: str):
        self._badge.setText(tag)
        self._badge.setAccessibleName(tag)
        self._badge.setVisible(bool(tag))
        self._title.set_full_text(title)
        self.setToolTip(plain_tooltip(full_title))

    def update_state(self, *, active: bool, minimized: bool, maximized: bool):
        if self.property("active") != active:
            self.setProperty("active", active)
            self.style().unpolish(self)
            self.style().polish(self)
            self._badge.style().unpolish(self._badge)
            self._badge.style().polish(self._badge)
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
                target.setY(max(0, min(target.y(), viewport.height() - self.height())))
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
    edit_section_requested = Signal(object, str)
    hide_requested = Signal(object)
    export_requested = Signal(object)
    open_page_requested = Signal(object)

    def __init__(self, title: str = ""):
        super().__init__()
        self._window_id: int | str | None = None
        self._active = False
        self._minimized = False
        self._content: QWidget | None = None
        self._toolbar: QWidget | None = None
        self._batch_tag = ""
        self._editing_enabled = False
        self._choose_page = False
        self._edit_sections: tuple[str, ...] = ()
        self._default_size: QSize | None = None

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
        self._stale_pages.setContentsMargins(8, 0, 0, 0)
        self._stale_pages.hide()
        self._open_page = QPushButton(ui_text("edit.open_page"))
        self._open_page.setProperty("variant", "neutral")
        self._open_page.setAutoDefault(False)
        self._open_page.clicked.connect(self._request_independent_page)
        self._open_page.hide()
        self._toolbar_layout.addWidget(self._stale_pages, 1)
        self._toolbar_layout.addWidget(self._open_page)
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
        self._install_input_filter(self._canvas_host)
        self._install_input_filter(self._header)

    def setWindowTitle(self, title: str):
        """接收纯图名，保留带批号的系统窗口标题。"""
        self._figure_title = title
        full_title = f"[{self._batch_tag}] {title}" if self._batch_tag else title
        self._header.set_title(title, self._batch_tag, full_title)
        super().setWindowTitle(full_title)

    def set_batch_tag(self, tag: str):
        """独立设置标题栏批号，空字符串隐藏徽标。"""
        self._batch_tag = tag
        self.setWindowTitle(self._figure_title)

    def set_window_id(self, window_id: int | str):
        """设置激活及关闭信号所携带的窗口标识。"""
        self._window_id = window_id

    def set_editing_enabled(self, enabled: bool, *, choose_page: bool = False):
        """控制图窗编辑入口，多页结果先选择要编辑的页。"""
        self._editing_enabled = enabled
        self._choose_page = choose_page

    def set_edit_sections(self, sections: Sequence[str]):
        """按接线顺序显示定位入口，由单图编辑窗解释稳定的章节键。"""
        self._edit_sections = tuple(section for section in sections if section in _EDIT_SECTION_LABELS)

    def request_edit(self):
        """将编辑目标交给接线层，也供画布双击后的接线回调调用。"""
        if self._window_id is not None and self._editing_enabled and not self.isMinimized():
            self.edit_requested.emit(self._window_id)

    def set_page_mismatch(self, mismatch: PageMismatchValues | None):
        """标明旧累积画面过时，并显示受影响的独立页和设置。"""
        message = "" if mismatch is None else ui_text(
            "edit.pages_stale", pages=", ".join(map(str, mismatch["pages"])), fields=format_edit_fields(mismatch["fields"]),
        )
        self._stale_pages.set_full_text(ui_text("edit.pages_stale_short") if message else "")
        self._stale_pages.setToolTip(plain_tooltip(message) if message else "")
        self._stale_pages.setAccessibleName(message)
        self._stale_pages.setVisible(bool(message))
        self._open_page.setVisible(bool(message))
        self._update_toolbar_visibility()

    def _request_independent_page(self):
        if self._window_id is not None:
            self.open_page_requested.emit(self._window_id)

    def _update_toolbar_visibility(self):
        visible = self._toolbar is not None or not self._stale_pages.isHidden()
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
        # WebEngine 的浏览器菜单由图窗统一接管，保留自己的绘图右键菜单。
        if widget.inherits("QWebEngineView"):
            widget.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self._install_input_filter(widget)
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

    def remember_default_size(self):
        """记录图窗的初始普通尺寸，供还原使用。"""
        self._default_size = self.size()

    def zoom_by(self, factor: float):
        """围绕中心等比缩放图窗，限制画布的最大分配尺寸。"""
        if self.isMinimized() or not isfinite(factor) or factor <= 0:
            return
        if self.isMaximized():
            if factor >= 1:
                return
            self.showNormal()
        if self._default_size is None:
            self.remember_default_size()
        baseline = self._default_size or self.size()
        width, height = self.width(), self.height()
        minimum = QSize(260, 200).expandedTo(self.minimumSize()).expandedTo(self.minimumSizeHint())
        maximum = (baseline * 3).boundedTo(QSize(2400, 2400)).expandedTo(minimum)
        lower = max(minimum.width() / width, minimum.height() / height)
        upper = min(maximum.width() / width, maximum.height() / height)
        scale = min(upper, max(lower, factor))
        size = (self.size() * scale).expandedTo(minimum).boundedTo(maximum)
        self._resize_centered(size)

    def reset_size(self):
        """退出最大化并还原初始尺寸，最小化时保持停靠。"""
        if self.isMinimized():
            return
        if self.isMaximized():
            self.showNormal()
        if self._default_size is not None:
            self._resize_centered(self._default_size)

    def _resize_centered(self, size: QSize):
        area = self.mdiArea()
        scroll_x = area.horizontalScrollBar().value() if area is not None else 0
        scroll_y = area.verticalScrollBar().value() if area is not None else 0
        x = max(-scroll_x, self.x() + (self.width() - size.width()) // 2)
        y = max(-scroll_y, self.y() + (self.height() - size.height()) // 2)
        self.setGeometry(x, y, size.width(), size.height())

    def _install_input_filter(self, widget: QWidget):
        widget.installEventFilter(self)
        for child in widget.findChildren(QWidget):
            child.installEventFilter(self)

    def _context_menu(self) -> QMenu:
        menu = QMenu(self)
        window_id = self._window_id
        if self._editing_enabled and window_id is not None:
            menu.addAction(ui_text("edit.choose_page" if self._choose_page else "edit.figure"), self.request_edit)
            if self._edit_sections and not self._choose_page:
                sections = menu.addMenu(ui_text("figure.locate_edit"))
                for section in self._edit_sections:
                    sections.addAction(ui_text(_EDIT_SECTION_LABELS[section]),
                                       lambda key=section: self.edit_section_requested.emit(window_id, key))
            menu.addSeparator()

        for (_, shortcuts, label), command in zip(
            ZOOM_SHORTCUTS, (lambda: self.zoom_by(ZOOM_STEP), lambda: self.zoom_by(1 / ZOOM_STEP), self.reset_size),
            strict=True,
        ):
            hint = QKeySequence(shortcuts[0]).toString(QKeySequence.SequenceFormat.NativeText)
            menu.addAction(f"{ui_text(label)}\t{hint}", command)
        menu.addSeparator()

        export = menu.addAction(ui_text("result.export_figure"), lambda: self.export_requested.emit(window_id))
        export.setEnabled(window_id is not None and self.isSignalConnected(QMetaMethod.fromSignal(self.export_requested)))
        hide = menu.addAction(ui_text("result.hide_window"), lambda: self.hide_requested.emit(window_id))
        hide.setEnabled(window_id is not None and self.isSignalConnected(QMetaMethod.fromSignal(self.hide_requested)))
        menu.addAction(ui_text("result.close_window"), self.close)
        return menu

    def _show_context_menu(self, event: QContextMenuEvent) -> bool:
        if self.isMinimized() or getattr(self._toolbar, "mode", ""):
            return False
        area = self.mdiArea()
        if area is not None:
            area.setActiveSubWindow(self)
        menu = self._context_menu()
        menu.aboutToHide.connect(menu.deleteLater)
        point = self._header.mapToGlobal(self._header.rect().center()) if event.globalPos() == QPoint(-1, -1) else event.globalPos()
        menu.popup(point)
        event.accept()
        return True

    def contextMenuEvent(self, event: QContextMenuEvent):
        if not self._show_context_menu(event):
            event.ignore()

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
        """处理画布输入，并在视口变化后重新排布最小化窗口。"""
        if self._minimized and isinstance(watched, QMdiArea) and event.type() == QEvent.Type.Resize:
            self._queue_arrangement()
        if isinstance(watched, QWidget) and self.isAncestorOf(watched):
            if event.type() == QEvent.Type.ChildAdded:
                # 浏览器输入代理可能在载入页面后才创建，等构造完成再遍历。
                QTimer.singleShot(0, watched, lambda: self._install_input_filter(watched))
            elif isinstance(event, QWheelEvent) and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                delta = event.angleDelta().y()
                if delta and not self.isMinimized():
                    steps = max(-3, min(delta / 120, 3))
                    self.zoom_by(max(0.75, min(ZOOM_STEP ** steps, 1.35)))
                    event.accept()
                    return True
            elif isinstance(event, QContextMenuEvent):
                return self._show_context_menu(event)
            elif isinstance(event, QKeyEvent) and event.type() == QEvent.Type.ShortcutOverride:
                modifiers = event.modifiers() & ~(Qt.KeyboardModifier.KeypadModifier | Qt.KeyboardModifier.ShiftModifier)
                if modifiers == Qt.KeyboardModifier.ControlModifier and event.key() in _ZOOM_KEYS:
                    # 让主窗口动作先处理，避免网页输入代理抢占缩放键。
                    event.ignore()
                    return True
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
