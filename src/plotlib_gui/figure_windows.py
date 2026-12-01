"""图窗：把画好的图放进主窗口的 MDI 子窗口，管理窗口的打开、关闭、隐藏和同时打开的名额。

只认识 Qt 和画好的图对象，不认识 Session：图从哪来、标题叫什么由接线层给。
窗口开没开、隐没隐藏、哪个是当前图窗，都是界面状态，只存在这里（GUI 计划决定 4、4b、G4.3 第 5 条）。

导入本模块有两个副作用，都必须发生在建 ``QApplication`` 和第一次画图之前，所以放在模块顶部：

- ``matplotlib.use('Agg')``：库用 pyplot 建图。不切到 Agg 的话，pyplot 会按已安装的 Qt 选交互后端、自己弹出窗口；
  切到 Agg 后图只留在内存里，由这里把它改挂到 Qt 画布上；
- 导入 ``QWebEngineView``：Qt 要求在建 ``QApplication`` 之前导入它。程序入口在顶部导入接线（进而导入本模块），满足这一点。
"""

import contextlib
import tempfile
from pathlib import Path

import matplotlib

matplotlib.use('Agg')

from matplotlib.backends.backend_agg import FigureCanvasAgg  # noqa: E402
from matplotlib.backends.backend_qt import NavigationToolbar2QT  # noqa: E402
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402
from plotly import graph_objects as go  # noqa: E402
from plotly.offline import get_plotlyjs  # noqa: E402
from PySide6.QtCore import QObject, QSize, QUrl, Signal  # noqa: E402
from PySide6.QtGui import QResizeEvent  # noqa: E402
from PySide6.QtWebEngineWidgets import QWebEngineView  # noqa: E402
from PySide6.QtWidgets import QMdiArea, QMdiSubWindow, QWidget  # noqa: E402

from plotlib.html_export import build_fit_html, figure_size  # noqa: E402

from .panels.figure_window import FigureWindow  # noqa: E402
from .view_types import WindowState  # noqa: E402
from .views import WindowKey  # noqa: E402

WINDOW_LIMIT = 20   # 同时可见的窗口上限（决定 4b）；隐藏的窗口不占名额（用户 11-30 定）

type PlotFigure = Figure | go.Figure    # 库画好的图对象（``DrawnFigure.fig``）


class ScaledCanvas(FigureCanvasQTAgg):
    """按窗口等比缩放显示的 matplotlib 画布：图的英寸尺寸不变，只改渲染用的 dpi（用户 11-30 定）。

    matplotlib 默认的画布在控件变大变小时改图的英寸尺寸，字号（以点为单位、跟英寸挂钩）却不变，
    窗口一小文字就挤出图外，批次里的图尺寸也被窗口改掉。这里反过来：英寸固定，dpi = 控件宽度 / 图宽英寸，
    文字和图一起缩放；画面仍是矢量重绘，清晰，工具条的缩放、平移照常可用。
    控件的长宽比由 `AspectHost` 保证与图一致。
    """

    def __init__(self, figure: Figure):
        self._inches = tuple(float(v) for v in figure.get_size_inches())
        self._base_dpi = float(figure.dpi)
        super().__init__(figure)

    def resizeEvent(self, event: QResizeEvent) -> None:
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
        """窗口关闭时把图还原成画好时的样子：dpi、英寸还原，并换回一个独立的 Agg 画布。

        不换画布的话，图还挂在这个马上要被 Qt 销毁的画布上，之后对批次里的图 ``savefig`` 会报画布已销毁
        （第三方复核 2026-11-30 第 4 条）。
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
        width = min(self.width(), self.height() * self._ratio)
        height = width / self._ratio
        self._canvas.setGeometry(round((self.width() - width) / 2), round((self.height() - height) / 2),
                                 round(width), round(height))

    def sizeHint(self) -> QSize:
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
        # Plotly 页面写成临时文件再加载（setHtml 有 2 MB 上限，G3）；plotly.js 只写一份，各页面引用它
        self._pages = tempfile.TemporaryDirectory(prefix='plotlib-gui-', ignore_cleanup_errors=True)
        self._plotlyjs: Path | None = None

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
            window.set_content(self._web_view(window_id, title, figure))
        window.closed.connect(self._forget)
        self._windows[key] = window
        self._keys[window_id] = key
        self._area.addSubWindow(window)
        if not isinstance(figure, Figure):
            # 网页视图没有合适的默认大小：按图的固定尺寸开窗口，不超出绘图区（页面自己随窗口等比缩放）
            width, height = figure_size(figure)
            viewport = self._area.viewport().size()
            window.resize(min(width, viewport.width()), min(height, viewport.height()))
        window.show()
        return window

    def _web_view(self, window_id: int, title: str, figure: go.Figure) -> QWebEngineView:
        directory = Path(self._pages.name)
        if self._plotlyjs is None:
            self._plotlyjs = directory / 'plotly.min.js'
            self._plotlyjs.write_text(get_plotlyjs(), encoding='utf-8')
        page = directory / f'{window_id}.html'
        page.write_text(build_fit_html(figure, title=title, include_plotlyjs='directory'), encoding='utf-8')
        view = QWebEngineView()
        view.load(QUrl.fromLocalFile(str(page)))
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
        with contextlib.suppress(OSError):  # 只有 Plotly 窗口有页面文件；删不掉留给临时目录统一清理
            (Path(self._pages.name) / f'{window_id}.html').unlink(missing_ok=True)
        self.changed.emit()

    def _activated(self, window: QMdiSubWindow | None) -> None:
        if window is None or window in self._windows.values():
            self.changed.emit()
