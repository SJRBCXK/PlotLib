"""在 MDI 工作区管理绘图子窗口与画布。

以批次号和图键标识窗口。最小化或临时隐藏的窗口保留绘图对象，窗口关闭时解除界面画布的占用。

模块在创建 QApplication 前准备 QtWebEngine（包括 ``web_pages`` 注册 ``plotlib://`` 网址前缀），并切换 Matplotlib 的非交互后端。
绘图对象由调用方提供，窗口管理器负责将画布挂载到子窗口，以及回收网页预览使用的资源。
Plotly 页面经 ``web_pages`` 从内存加载，不写磁盘。
"""

import matplotlib

matplotlib.use('Agg')

from matplotlib.backends.backend_agg import FigureCanvasAgg  # noqa: E402
from matplotlib.backends.backend_qt import NavigationToolbar2QT  # noqa: E402
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402
from plotly import graph_objects as go  # noqa: E402
from PySide6.QtCore import QObject, QSize, Qt, QTimer, QUrl, Signal  # noqa: E402
from PySide6.QtGui import QResizeEvent, QWindow  # noqa: E402
from PySide6.QtWebEngineWidgets import QWebEngineView  # noqa: E402
from PySide6.QtWidgets import QMdiArea, QMdiSubWindow, QWidget  # noqa: E402

from plotlib.backends.plotly_backend import PlotlyPages  # noqa: E402
from plotlib.html_export import build_fit_html, figure_size  # noqa: E402

from .panels.figure_window import FigureWindow  # noqa: E402
from .view_types import WindowState  # noqa: E402
from .views import WindowKey  # noqa: E402
from .web_pages import page_server  # noqa: E402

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
    """把画布按图的长宽比居中放置，窗口比例不同时两侧或上下留白。"""

    def __init__(self, canvas: ScaledCanvas):
        super().__init__()
        self._canvas = canvas
        canvas.setParent(self)
        self._ratio = canvas.sizeHint().width() / canvas.sizeHint().height()

    def resizeEvent(self, event: QResizeEvent) -> None:
        """将画布按原图宽高比放入宿主控件的可用区域。"""
        width = min(self.width(), self.height() * self._ratio)
        height = width / self._ratio
        self._canvas.setGeometry(round((self.width() - width) / 2), round((self.height() - height) / 2),
                                 round(width), round(height))

    def sizeHint(self) -> QSize:
        """返回图形原始像素尺寸对应的建议窗口大小。"""
        return self._canvas.sizeHint()


class FigureWindows(QObject):
    """主窗口绘图区里的图窗。每个窗口用 ``(批次编号, 图的键)`` 标识。

    名额只算可见窗口（最小化也算可见），按打开或恢复的先后排队；超过上限时先进先出，关掉最早的那个。
    关掉的只是窗口，图还在 Session 的批次里，可以从目录重新打开。

    窗口有三种状态：可见、隐藏（窗口还在，恢复时不用重画）、关闭（窗口已销毁，不在这里登记）。
    当前图窗不另外记，以绘图区自己的当前子窗口为准：关掉或隐藏当前图窗时 Qt 会自动激活别的窗口，另记一份会对不上。
    任何窗口状态或当前图窗变了都发出 ``changed``，接线层据此刷新结果目录。
    """

    changed = Signal()

    def __init__(self, area: QMdiArea, limit: int = WINDOW_LIMIT, parent: QObject | None = None):
        super().__init__(parent)
        self._area = area
        self._limit = limit
        self._windows: dict[WindowKey, FigureWindow] = {}
        self._keys: dict[int, WindowKey] = {}       # 窗口编号 → 键；FigureWindow 的信号只带编号
        self._queue: list[WindowKey] = []           # 可见窗口，先打开的在前；隐藏的不在里面
        self._next_id = 1
        area.subWindowActivated.connect(self._activated)
        self._pages: dict[int, QUrl] = {}           # 窗口编号 → Plotly 页面的网址；关窗时据此释放内存里的页面
        self._web_views: dict[int, QWidget] = {}    # 窗口编号 → Plotly 窗口里的网页视图；主窗口状态变化后据此让它们重新出画面
        self._watched: QWindow | None = None        # 已连上状态信号的主窗口（见 _watch_top_level）

    # ------------------------------------------------------------------
    # 查询：给结果目录用
    # ------------------------------------------------------------------

    def states(self) -> dict[WindowKey, WindowState]:
        """还活着的窗口的状态；没列出的就是关闭。"""
        return {key: 'visible' if key in self._queue else 'hidden' for key in self._windows}

    def active(self) -> WindowKey | None:
        """当前图窗：绘图区的当前子窗口，须是这里管的、可见的窗口。

        用 ``currentSubWindow`` 而不是 ``activeSubWindow``：程序失去焦点时后者变成空，前者保留。
        """
        current = self._area.currentSubWindow()
        key = next((key for key, window in self._windows.items() if window is current), None)
        return key if key in self._queue else None

    # ------------------------------------------------------------------
    # 操作
    # ------------------------------------------------------------------

    def show(self, key: WindowKey, title: str, figure: PlotFigure) -> None:
        """显示一张图并设为当前图窗：没有窗口就新建；隐藏着就恢复；最小化了就还原；已经可见就提到最前。"""
        window = self._windows.get(key)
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
        self.changed.emit()

    def hide(self, key: WindowKey) -> None:
        """隐藏一个可见窗口：窗口留着，让出名额。"""
        window = self._windows.get(key)
        if window is None or key not in self._queue:
            return
        self._queue.remove(key)
        window.hide()
        self.changed.emit()

    def close_batch(self, batch_id: int) -> None:
        """关掉一批的全部窗口（可见的和隐藏的）。删除批次前先调用它，再让 Session 释放图。"""
        for key in [key for key in self._windows if key[0] == batch_id]:
            self._windows[key].close()

    # ------------------------------------------------------------------
    # 内部
    # ------------------------------------------------------------------

    def _create(self, key: WindowKey, title: str, figure: PlotFigure) -> FigureWindow:
        window_id = self._next_id
        self._next_id += 1
        window = FigureWindow(title)
        window.set_window_id(window_id)
        if isinstance(figure, Figure):
            # 把内存里的图改挂到 Qt 画布上，按窗口等比缩放；工具条给缩放、平移、保存
            canvas = ScaledCanvas(figure)
            window.set_content(AspectHost(canvas))
            window.set_toolbar(NavigationToolbar2QT(canvas, None))
        else:
            self._web_views[window_id] = view = self._web_view(window_id, title, figure)
            window.set_content(view)
        window.closed.connect(self._forget)
        self._windows[key] = window
        self._keys[window_id] = key
        self._area.addSubWindow(window)
        if not isinstance(figure, Figure):
            # 网页视图没有合适的默认大小：按图（翻页结果按初始页）的固定尺寸开窗口，不超出绘图区（页面自己随窗口等比缩放）
            width, height = figure_size(_first_figure(figure))
            viewport = self._area.viewport().size()
            window.resize(min(width, viewport.width()), min(height, viewport.height()))
        window.show()
        if not isinstance(figure, Figure):
            self._watch_top_level()
        return window

    def _web_view(self, window_id: int, title: str, figure: go.Figure | PlotlyPages) -> QWebEngineView:
        # 'directory'：网页按相对路径引用同目录的 plotly.min.js，不内嵌，由页面服务统一交出同一份；
        # 翻页结果由库生成翻页网页（单页翻页）或合成图网页（累积翻页），这里不区分
        html = build_fit_html(figure, title=title, include_plotlyjs='directory')
        self._pages[window_id] = url = page_server().add(html)
        view = QWebEngineView()
        view.load(url)
        return view

    def _evict(self) -> None:
        """可见窗口超过上限时，从最早打开的开始关。关闭会触发 ``_forget``，把它移出队列。"""
        while len(self._queue) > self._limit:
            self._windows[self._queue[0]].close()

    def _forget(self, window_id: int) -> None:
        """窗口真正关闭（标题栏 ×、「关闭全部窗口」、先进先出、删批次）：从登记里移除。"""
        key = self._keys.pop(window_id)
        canvas = self._windows.pop(key).findChild(ScaledCanvas)
        if canvas is not None:
            canvas.restore()
        if key in self._queue:
            self._queue.remove(key)
        url = self._pages.pop(window_id, None)      # 只有 Plotly 窗口有页面和网页视图
        if url is not None:
            page_server().remove(url)
        self._web_views.pop(window_id, None)
        self.changed.emit()

    def _activated(self, window: QMdiSubWindow | None) -> None:
        if window is None or window in self._windows.values():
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
        for window_id in self._web_views:
            key = self._keys[window_id]
            if key in self._queue:
                window = self._windows[key]
                size = window.size()
                window.resize(size.width() + 1, size.height())
                window.resize(size)
