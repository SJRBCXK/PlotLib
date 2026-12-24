"""在 MDI 工作区管理绘图子窗口与画布。

以批次号和图键标识窗口。最小化或临时隐藏的窗口保留绘图对象，窗口关闭时解除界面画布的占用。

Matplotlib 后端和 ``plotlib://`` 网址前缀由 `plotlib_gui.app.prepare_process` 在建 QApplication 之前准备，
导入本模块不会切换后端或注册网址前缀。
绘图对象由调用方提供，窗口管理器负责将画布挂载到子窗口，以及回收网页预览使用的资源。
Plotly 页面经 ``web_pages`` 从内存加载，不写磁盘。
"""

import itertools
from collections.abc import Callable, Generator, Iterable, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from functools import partial
from typing import Any

from matplotlib.backend_bases import MouseButton
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.backends.backend_qt import NavigationToolbar2QT
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from plotly import graph_objects as go
from PySide6.QtCore import QObject, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QMouseEvent, QResizeEvent, QWindow
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QMdiArea, QMdiSubWindow, QWidget

from plotlib.backends.plotly_backend import PlotlyPages
from plotlib.html_export import build_fit_html, figure_size

from .i18n import ui_text
from .panels.figure_window import FigureWindow
from .view_types import PageMismatchValues, WindowState
from .views import WindowKey
from .web_pages import page_server

WINDOW_LIMIT = 20   # 同时可见的窗口上限，隐藏窗口不计入。
# 主窗口切换状态后，分次刷新网页视图以覆盖系统窗口动画期间的合成延迟。
# 以下延时的单位为毫秒。
REFRESH_DELAYS = (0, 100, 200, 300, 400, 500, 700)

# 库画好的图对象（``DrawnFigure.fig``），或 Plotly 多张图的翻页结果（「全部页」窗口显示它）
type PlotFigure = Figure | go.Figure | PlotlyPages



def _first_figure(figure: go.Figure | PlotlyPages) -> go.Figure:
    """网页里打开时显示的那张图：翻页结果的合成图（累积翻页）或第一页（单页翻页）。"""
    if isinstance(figure, PlotlyPages):
        return figure.fig if figure.fig is not None else figure.figures[0]
    return figure


def _navigating(canvas: FigureCanvasQTAgg) -> bool:
    """画布的工具条是否开着平移或缩放：这时的点击是在操作坐标轴，不当作编辑请求。"""
    toolbar = getattr(canvas, 'toolbar', None)
    return bool(getattr(toolbar, 'mode', ''))      # 工具条的 mode 没开时是空字符串


def _double_click_canvas(event: Any, canvas: FigureCanvasQTAgg, window: FigureWindow) -> None:
    """Matplotlib 画布上的鼠标按下：左键双击（坐标轴里外都算）时请求编辑这张图，平移或缩放工具开着时不算。"""
    if getattr(event, 'dblclick', False) and getattr(event, 'button', None) == MouseButton.LEFT \
            and not _navigating(canvas):
        window.request_edit()


class ScaledCanvas(FigureCanvasQTAgg):
    """随窗口等比缩放的 Matplotlib 画布。

    画布保留图形的英寸尺寸，按有效宽度换算显示 DPI，文字和图形会一起缩放。
    `AspectHost` 令控件和图形保持同一宽高比。工具栏仍可对坐标轴执行缩放和平移。
    """

    def __init__(self, figure: Figure):
        self._inches = tuple(float(v) for v in figure.get_size_inches())
        self._base_dpi = float(figure.dpi)
        super().__init__(figure)

    def resizeEvent(self, event: QResizeEvent) -> None:
        """按有效画布宽度调整显示 DPI 并保留图的英寸尺寸。"""
        if event.size().width() <= 0 or event.size().height() <= 0:
            # 窗口被压成一条线时跳过：dpi 不能是 0（matplotlib 会除零）；恢复尺寸后下一次 resize 照常换算
            return
        # matplotlib 处理高分屏倍率时以 _original_dpi（逻辑像素下的 dpi）为准，所以两处一起改；
        # 只改 dpi 的话，换到倍率不同的屏幕时会被重置回原 dpi
        logical_dpi = event.size().width() / self._inches[0]
        self.figure._original_dpi = logical_dpi  # type: ignore[attr-defined]
        self.figure.dpi = logical_dpi * self.device_pixel_ratio
        super().resizeEvent(event)
        self.figure.set_size_inches(*self._inches, forward=False)    # 像素取整会让英寸漂移，设回原值

    def sizeHint(self) -> QSize:
        """按图的原始像素尺寸开窗口。"""
        return QSize(round(self._inches[0] * self._base_dpi), round(self._inches[1] * self._base_dpi))

    def restore(self) -> None:
        """关闭图窗时恢复图形原有的 DPI 和英寸尺寸，并换用独立的 Agg 画布。

        批次仍然持有这个图形。独立画布使 Qt 销毁子窗口后仍可调用 ``savefig``。
        """
        figure = self.figure
        figure._original_dpi = self._base_dpi  # type: ignore[attr-defined]
        figure.dpi = self._base_dpi
        figure.set_size_inches(*self._inches, forward=False)
        FigureCanvasAgg(figure)     # 新画布在构造时把自己设为 figure.canvas


class AspectHost(QWidget):
    """把画布按图的长宽比居中放置，窗口比例不同时两侧或上下留白。

    留白处左键双击调用 *on_double_click* （和画布上双击一样请求编辑），平移或缩放工具开着时不调用。
    画布上的双击由画布自己处理，不会传到这里。
    """

    def __init__(self, canvas: ScaledCanvas, on_double_click: Callable[[], None] | None = None):
        super().__init__()
        self._canvas = canvas
        self._on_double_click = on_double_click
        canvas.setParent(self)
        self._ratio = canvas.sizeHint().width() / canvas.sizeHint().height()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        """留白处左键双击时请求编辑。"""
        if (event.button() == Qt.MouseButton.LeftButton and self._on_double_click is not None
                and not _navigating(self._canvas)):
            self._on_double_click()
            return
        super().mouseDoubleClickEvent(event)

    def resizeEvent(self, event: QResizeEvent) -> None:
        """将画布按原图宽高比放入宿主控件的可用区域。"""
        width = min(self.width(), self.height() * self._ratio)
        height = width / self._ratio
        self._canvas.setGeometry(round((self.width() - width) / 2), round((self.height() - height) / 2),
                                 round(width), round(height))

    def sizeHint(self) -> QSize:
        """返回图形原始像素尺寸对应的建议窗口大小。"""
        return self._canvas.sizeHint()


@dataclass
class _Opened:
    """一个还没关闭的图窗：窗口、正在显示的图，以及 Plotly 才有的网页视图和页面网址。"""

    window: FigureWindow
    figure: PlotFigure | None = None    # 换图时据此判断是不是同一张；内容已释放、还没装好新图时为 None
    view: QWidget | None = None     # 主窗口状态变化后据此让它重新出画面
    page: QUrl | None = None        # 换图或关窗时据此释放内存里的页面


class FigureWindows(QObject):
    """主窗口绘图区里的图窗。每个窗口用 ``(批次编号, 图的键)`` 标识。

    名额只算可见窗口（最小化也算可见），按打开或恢复的先后排队；超过上限时先进先出，关掉最早的那个。
    关掉的只是窗口，图还在 Session 的批次里，可以从目录重新打开。

    窗口有三种状态：可见、隐藏（窗口还在，恢复时不用重画）、关闭（窗口已销毁，不在这里登记）。
    当前图窗不另外记，以绘图区自己的当前子窗口为准：关掉或隐藏当前图窗时 Qt 会自动激活别的窗口，另记一份会对不上。
    任何窗口状态或当前图窗变了都发出 ``changed``，接线层据此刷新结果目录；整批操作（`show_many`、`hide_many`、
    `close_many`、`close_batch`）做完全部窗口动作后只发一次。

    图窗右键的「编辑单图」、Matplotlib 画布和两侧留白处的左键双击均发出 ``edit_requested(key)``；
    右键「定位编辑」的某一类发出 ``edit_section_requested(key, 大类)``，可选的大类由接线用 `set_edit_sections` 给；
    右键「隐藏窗口」由这里直接隐藏。「导出此图」发出 ``export_requested(key)``，
    「全部页」的「打开独立页」发出 ``open_page_requested(key)``，
    修改后用 `update` 原位替换窗口内容。窗口的批号徽标按键里的批次编号给，标题只放图名。
    """

    changed = Signal()
    edit_requested = Signal(object)             # WindowKey
    edit_section_requested = Signal(object, str)    # WindowKey, 大类（'page'、'axes'、'appearance' 等）
    open_page_requested = Signal(object)        # WindowKey
    export_requested = Signal(object)           # WindowKey

    def __init__(self, area: QMdiArea, limit: int = WINDOW_LIMIT, parent: QObject | None = None):
        super().__init__(parent)
        self._area = area
        self._limit = limit
        self._opened: dict[WindowKey, _Opened] = {}
        self._queue: list[WindowKey] = []           # 可见窗口，先打开的在前；隐藏的不在里面
        self._window_ids = itertools.count(1)
        area.subWindowActivated.connect(self._activated)
        self._watched: QWindow | None = None        # 已连上状态信号的主窗口（见 _watch_top_level）
        self._holding = 0                           # 正在进行的整批操作层数；大于 0 时通知先攒着
        self._held = False                          # 整批操作期间有没有攒下通知

    # ------------------------------------------------------------------
    # 查询：给结果目录用
    # ------------------------------------------------------------------

    def states(self) -> dict[WindowKey, WindowState]:
        """还活着的窗口的状态；没列出的就是关闭。"""
        return {key: 'visible' if key in self._queue else 'hidden' for key in self._opened}

    def active(self) -> WindowKey | None:
        """当前图窗：绘图区的当前子窗口，须是这里管的、可见的窗口。

        用 ``currentSubWindow`` 而不是 ``activeSubWindow``：程序失去焦点时后者变成空，前者保留。
        """
        current = self._area.currentSubWindow()
        key = next((key for key, opened in self._opened.items() if opened.window is current), None)
        return key if key in self._queue else None

    # ------------------------------------------------------------------
    # 操作
    # ------------------------------------------------------------------

    def show(self, key: WindowKey, title: str, figure: PlotFigure) -> None:
        """显示一张图并设为当前图窗：没有窗口就新建；隐藏着就恢复；最小化了就还原；已经可见就提到最前。"""
        window = self._window(key)
        if window is None:
            window = self._create(key, title, figure)
        elif window.isHidden():
            window.show()
        if window.isMinimized():
            window.showNormal()
        if key not in self._queue:
            self._queue.append(key)
            self._evict()
        self._area.setActiveSubWindow(window)
        self._notify()

    def show_many(self, items: Iterable[tuple[WindowKey, str, PlotFigure]]) -> None:
        """
        按顺序显示几张图，做完只通知一次，并激活第一张。*items* 是 ``(键, 标题, 图)``，顺序同目录。

        已经可见的目标先排到队尾，名额不够时先挤掉本次以外最早打开的窗口。目标数不超过上限时本次的目标都会留下；
        超过上限要由调用方先截断（接线层按目录顺序取前 `WINDOW_LIMIT` 个）。
        """
        items = list(items)
        if not items:
            return
        with self._hold():
            for key, _title, _figure in items:
                if key in self._queue:
                    self._queue.remove(key)
                    self._queue.append(key)
            for key, title, figure in items:
                self.show(key, title, figure)
            first = self._window(items[0][0])
            if first is not None:
                self._area.setActiveSubWindow(first)

    def hide(self, key: WindowKey) -> None:
        """隐藏一个可见窗口：窗口留着，让出名额。"""
        window = self._window(key)
        if window is None or key not in self._queue:
            return
        self._queue.remove(key)
        window.hide()
        self._notify()

    def hide_many(self, keys: Iterable[WindowKey]) -> None:
        """隐藏几个窗口，做完只通知一次；不可见或不存在的键跳过。"""
        with self._hold():
            for key in keys:
                self.hide(key)

    def close_many(self, keys: Iterable[WindowKey]) -> None:
        """关掉几个窗口（可见的和隐藏的），做完只通知一次；不存在的键跳过。"""
        with self._hold():
            for key in keys:
                self.close(key)

    def close_batch(self, batch_id: int) -> None:
        """关掉一批的全部窗口（可见的和隐藏的），只通知一次。删除批次前先调用它，再让 Session 释放图。"""
        self.close_many(self.batch_keys(batch_id))

    def close(self, key: WindowKey) -> None:
        """关掉一个窗口（比如批次修改后这张图不在了）；没有这个窗口时什么也不做。"""
        window = self._window(key)
        if window is not None:
            window.close()

    def batch_keys(self, batch_id: int) -> list[WindowKey]:
        """一批里还开着（可见或隐藏）的窗口的键。"""
        return [key for key in self._opened if key[0] == batch_id]

    def update(self, key: WindowKey, title: str, figure: PlotFigure, *, initial_page: int | str | None = None) -> None:
        """
        原位换掉窗口里的图和标题（单图或批次修改后），窗口的位置、大小和可见状态不变；没有这个窗口时什么也不做。

        原对象继续使用时只改窗口标题。替换内容前，Matplotlib 还原独立画布，Plotly 释放旧页面地址。
        若新内容为翻页结果，右键菜单提供选页入口。*initial_page* 是期望显示的图键，
        仅在新内容包含该页时使用。
        """
        opened = self._opened.get(key)
        if opened is None:
            return
        opened.window.setWindowTitle(title)
        if opened.figure is figure:
            return
        self._release_content(opened)
        self._fill(opened, title, figure, initial_page)

    def set_title(self, key: WindowKey, title: str) -> None:
        """只换窗口标题，不重新装图；没有这个窗口时什么也不做。"""
        window = self._window(key)
        if window is not None:
            window.setWindowTitle(title)

    def set_page_mismatch(self, key: WindowKey, mismatch: PageMismatchValues | None) -> None:
        """在「全部页」窗口上标明累积合成已过时（受影响的页和设置），None 清掉；没有这个窗口时什么也不做。"""
        window = self._window(key)
        if window is not None:
            window.set_page_mismatch(mismatch)

    def set_edit_sections(self, key: WindowKey, sections: Sequence[str]) -> None:
        """设置窗口右键「定位编辑」可直达的大类（翻页结果要先选页，给空序列）；没有这个窗口时什么也不做。"""
        window = self._window(key)
        if window is not None:
            window.set_edit_sections(sections)

    # ------------------------------------------------------------------
    # 内部
    # ------------------------------------------------------------------

    def _window(self, key: WindowKey) -> FigureWindow | None:
        """键对应的窗口，没有或已经关闭时为 None。"""
        opened = self._opened.get(key)
        return None if opened is None else opened.window

    def _create(self, key: WindowKey, title: str, figure: PlotFigure) -> FigureWindow:
        window = FigureWindow(title)
        window.set_window_id(next(self._window_ids))        # 窗口要有编号才发信号；这里按键连接，不用编号反查
        window.set_batch_tag(ui_text('figure.batch_tag', id=key[0]))     # 徽标和图名分开放，系统标题由窗口拼
        opened = _Opened(window)
        self._fill(opened, title, figure)
        window.closed.connect(partial(self._forget, key))
        window.edit_requested.connect(lambda _id: self.edit_requested.emit(key))
        window.edit_section_requested.connect(lambda _id, section: self.edit_section_requested.emit(key, section))
        window.hide_requested.connect(lambda _id: self.hide(key))
        window.open_page_requested.connect(lambda _id: self.open_page_requested.emit(key))
        window.export_requested.connect(lambda _id: self.export_requested.emit(key))
        self._opened[key] = opened
        self._area.addSubWindow(window)
        if not isinstance(figure, Figure):
            # 网页视图没有合适的默认大小：按图（翻页结果按初始页）的固定尺寸开窗口，不超出绘图区（页面自己随窗口等比缩放）
            width, height = figure_size(_first_figure(figure))
            viewport = self._area.viewport().size()
            window.resize(min(width, viewport.width()), min(height, viewport.height()))
        window.show()
        window.remember_default_size()      # 「还原大小」回到打开时的尺寸；原位换图不重记
        if not isinstance(figure, Figure):
            self._watch_top_level()
        return window

    def _fill(self, opened: _Opened, title: str, figure: PlotFigure, initial_page: int | str | None = None) -> None:
        """
        把图装进窗口并记下。Matplotlib 使用等比缩放的 Qt 画布，双击画布或周边留白可请求编辑，
        平移或缩放工具激活时保留工具操作。Plotly 使用网页视图，翻页结果有有效的 *initial_page* 时从该页打开，
        其余情况从第一页开始。编辑翻页结果时由右键菜单进入选页。
        """
        window = opened.window
        if isinstance(figure, Figure):
            # 把内存里的图改挂到 Qt 画布上，按窗口等比缩放；工具条给缩放、平移、保存
            canvas = ScaledCanvas(figure)
            canvas.mpl_connect('button_press_event', lambda event: _double_click_canvas(event, canvas, window))
            window.set_content(AspectHost(canvas, window.request_edit))
            window.set_toolbar(NavigationToolbar2QT(canvas, None))
        else:
            page = initial_page if isinstance(figure, PlotlyPages) and initial_page in figure.keys else None
            opened.view = view = self._web_view(opened, title, figure, page)
            window.set_content(view)
        window.set_editing_enabled(True, choose_page=isinstance(figure, PlotlyPages))
        opened.figure = figure

    @staticmethod
    def _release_content(opened: _Opened) -> None:
        """窗口不再显示原来的图（换图或关窗）：Matplotlib 的图还给独立画布，Plotly 的页面从页面服务移除。"""
        canvas = opened.window.findChild(ScaledCanvas)
        if canvas is not None:
            canvas.restore()
        if opened.page is not None:
            page_server().remove(opened.page)
        opened.figure = opened.view = opened.page = None

    def _web_view(self, opened: _Opened, title: str, figure: go.Figure | PlotlyPages,
                  initial_page: int | str | None = None) -> QWidget:
        """在共享 Plotly.js 的内存页面服务中发布图形，网址记进 *opened*，并加载指定的初始页。"""
        opened.page = page_server().add(build_fit_html(figure, title=title, include_plotlyjs='directory',
                                                       initial_page=initial_page))
        view = QWebEngineView()
        view.load(opened.page)
        return view

    def _evict(self) -> None:
        """可见窗口超过上限时，从最早打开的开始关。关闭会触发 ``_forget``，把它移出队列。"""
        while len(self._queue) > self._limit:
            self._opened[self._queue[0]].window.close()

    def _forget(self, key: WindowKey, _window_id: object) -> None:
        """窗口真正关闭（标题栏 ×、「关闭全部窗口」、先进先出、删批次）：从登记里移除。"""
        self._release_content(self._opened.pop(key))
        if key in self._queue:
            self._queue.remove(key)
        self._notify()

    def _activated(self, window: QMdiSubWindow | None) -> None:
        if window is None or any(opened.window is window for opened in self._opened.values()):
            self._notify()

    def _notify(self) -> None:
        """发出 ``changed``；整批操作期间先攒着，做完再发一次。"""
        if self._holding:
            self._held = True
        else:
            self.changed.emit()

    @contextmanager
    def _hold(self) -> Generator[None]:
        """整批操作：期间的通知攒成一次，最外层结束时发出（有通知才发）。"""
        self._holding += 1
        try:
            yield
        finally:
            self._holding -= 1
            if not self._holding and self._held:
                self._held = False
                self.changed.emit()

    # ------------------------------------------------------------------
    # Plotly 黑屏兜底（GUI 计划第 7 节第 14 条）
    # ------------------------------------------------------------------

    def _watch_top_level(self) -> None:
        """打开 Plotly 窗口时调用：连上主窗口的状态信号，最大化、最小化、还原后让可见的网页视图重新出画面。

        Windows 上主窗口切换状态后，Qt 手里的网页画面是好的，却可能没被重新送上屏幕，绘图区整块发黑。
        用主窗口底层 ``QWindow`` 的信号而不是事件过滤器：不用重写 Qt 的虚方法，少一处退出时销毁顺序的隐患。
        ``QWindow`` 在主窗口第一次显示后才有，所以等到打开 Plotly 窗口时才连；主窗口换了底层窗口时重新连。
        """
        handle = self._area.window().windowHandle()
        if handle is None or handle is self._watched:
            return
        self._watched = handle
        handle.windowStateChanged.connect(self._schedule_refresh)

    def _schedule_refresh(self, state: Qt.WindowState) -> None:
        """按 ``REFRESH_DELAYS`` 安排主窗口状态切换后的 Plotly 刷新。

        主窗口最小化时跳过刷新，从最小化恢复时再启动完整的刷新序列。
        """
        if state == Qt.WindowState.WindowMinimized:
            return
        for delay in REFRESH_DELAYS:
            QTimer.singleShot(delay, self, self._refresh_web_views)     # 挂在本对象上：本对象销毁后不再触发

    def _refresh_web_views(self) -> None:
        """短暂调整 Plotly 图窗宽度，触发嵌入页面重新合成。

        每次调整后恢复窗口原尺寸。此操作重用已有图形和页面，跳过已经从可见队列移除的窗口。
        """
        for key, opened in self._opened.items():
            if opened.view is not None and key in self._queue:
                window = opened.window
                size = window.size()
                window.resize(size.width() + 1, size.height())
                window.resize(size)
