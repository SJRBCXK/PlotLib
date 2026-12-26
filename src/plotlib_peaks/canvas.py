"""绘制数据、基线、峰及残差，将交互操作转换为信号。分析状态由窗口持有的文档管理。

绿色边界控制所有样品的分析范围，松开鼠标后提交。蓝色边界仅调整选中峰的积分范围。
在空白处横向拖动、滚轮缩放或中键平移只改变视野。
切到基线点时，左键加点或拖点，右键删点。
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal

import numpy as np
from matplotlib.backend_bases import KeyEvent, MouseEvent
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.collections import PolyCollection
from matplotlib.colors import to_rgba
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QCursor

from plotlib import available_fonts

from .texts import text

INK, MUTED, GRID, PAPER = '#0f172a', '#64748b', '#e5e7eb', '#f8fafc'
DATA, ACCENT, FIT, MAYBE = '#475569', '#1e40af', '#c2410c', '#94a3b8'
_PARTS = ('#3b82f6', '#0d9488', '#a16207', '#7c3aed', '#be185d', '#15803d')         # 各峰轮流用的颜色
_NEAR = 9                   # 鼠标离多少像素以内算点中
_DRAG = 4                   # 按下后移动多少像素才算拖动


@dataclass(frozen=True)
class PeakMark:
    """
    图上的一个峰，坐标都是原单位。

    *top* 是峰顶画在哪；*handles* 是拖动用的两个半高点 ``(左 x, 右 x, y)``；*span* 是积分范围；
    *manual* 标记人工调整的峰，*down* 区分向下的谷与向上的峰。
    """

    number: int
    x: float
    top: float
    down: bool = False
    manual: bool = False
    span: tuple[float, float] | None = None
    handles: tuple[float, float, float] | None = None


@dataclass(frozen=True)
class Scene:
    """
    当前样品的绘图数据。*x* 和 *y* 仅包含分析区间，*full* 保留可显示的完整曲线。
    *span* 使用原始 X 单位，端点为 None 时由当前样品的有效数据决定边界。

    *floor* 是基线或背景；*parts* 是各峰的曲线 ``(峰号, y)``，*areas* 是测量模式下的面积 ``(峰号, x, 下沿, 上沿)``；
    *smooth* 是画模型用的密 x。*settled* 为 False 时拟合已经过时，模型画成虚线。
    """

    x: np.ndarray
    y: np.ndarray
    log_x: bool
    log_y: bool
    x_title: str
    y_title: str
    marks: tuple[PeakMark, ...] = ()
    maybe: tuple[tuple[float, float, bool], ...] = ()
    floor: tuple[np.ndarray, np.ndarray] | None = None
    areas: tuple[tuple[int, np.ndarray, np.ndarray, np.ndarray], ...] = ()
    smooth: np.ndarray | None = None
    parts: tuple[tuple[int, np.ndarray], ...] = ()
    part_floor: np.ndarray | None = None
    total: np.ndarray | None = None
    residual: np.ndarray | None = None
    residual_title: str = ''
    settled: bool = True
    anchors: tuple[tuple[float, float], ...] | None = None
    full: tuple[np.ndarray, np.ndarray] | None = None
    span: tuple[float | None, float | None] = (None, None)

    @property
    def domain(self) -> tuple[np.ndarray, np.ndarray]:
        """缩放和平移使用完整曲线，模型和残差仍使用分析范围内的点。"""
        return self.full if self.full is not None else (self.x, self.y)

    def edge(self, side: int) -> float:
        x = self.domain[0]
        value = self.span[side]
        return float(x[0 if side == 0 else -1] if value is None else np.clip(value, x[0], x[-1]))


@dataclass
class _Grip:
    """按下鼠标时抓住的东西；*spot* 是它在屏幕上的位置，拖动时保持和鼠标的相对位置，不会先跳一下。"""

    kind: Literal['peak', 'left', 'right', 'start', 'stop', 'anchor', 'blank', 'pan', 'range']
    number: int = 0
    spot: tuple[float, float] | None = None
    pressed: tuple[float, float] = (0.0, 0.0)
    moved: bool = False
    limits: tuple[tuple[float, float], tuple[float, float]] = field(default=((0, 1), (0, 1)))


def _fonts() -> list[str]:
    """图里的字体：和界面一致的西文在前，中文回退在后，只列本机有的。"""
    known = set(available_fonts())
    wanted = ('Inter', 'Segoe UI', 'Arial', 'DejaVu Sans', 'Source Han Sans CN', 'Source Han Sans SC', 'Noto Sans CJK SC',
              'Microsoft YaHei', 'SimHei')
    return [name for name in wanted if name in known] or ['sans-serif']


class PeakCanvas(FigureCanvasQTAgg):
    """带残差图的曲线图，发出峰、范围和基线点的修改请求。"""

    range_dragged = Signal(object)             # 全局 X 范围；与单个峰的积分范围分开
    peak_selected = Signal(object)              # 峰号或 None
    add_requested = Signal(float, bool)         # 原单位的 x，是否吸附到峰顶
    adopt_requested = Signal(int)               # 「可能是峰」的序号
    peak_dragged = Signal(int, float, float)    # 峰号、x、峰顶处的 y
    width_dragged = Signal(int, float)          # 峰号、半高点的 x
    span_dragged = Signal(int, float, float)    # 峰号、左、右
    anchors_changed = Signal(object)            # 全部基线点
    drag_finished = Signal()
    menu_requested = Signal(object, float, QPoint)          # 峰号或 None、x、屏幕位置
    delete_requested = Signal()
    view_changed = Signal()                     # 放大的范围变了
    step_requested = Signal(int)                # 换样品：-1 上一个，1 下一个

    def __init__(self):
        figure = Figure(facecolor=PAPER)
        super().__init__(figure)
        self.axes = figure.add_subplot(2, 1, 1)
        self.residual_axes = figure.add_subplot(2, 1, 2, sharex=self.axes)
        self.range_enabled = True
        self._limits: list[Line2D] = []
        self._font = _fonts()
        self._scene: Scene | None = None
        self._picked: int | None = None
        self._grip: _Grip | None = None
        self._window: tuple[float, float] | None = None         # 放大到的 x 范围，None 为全图
        self._height: tuple[float, float] | None = None         # 手动缩放过的 y 范围
        self._band = None
        self._settling = QTimer(self)
        self._settling.setSingleShot(True)
        self._settling.setInterval(120)
        self._settling.timeout.connect(self._settle)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(320, 200)
        self.setAccessibleName(text('canvas.name'))
        for name, call in (('button_press_event', self._press), ('motion_notify_event', self._move),
                           ('button_release_event', self._release), ('scroll_event', self._scroll),
                           ('key_press_event', self._typed)):
            self.mpl_connect(name, call)            # type: ignore[arg-type]

    # ── 显示 ──
    def show_scene(self, scene: Scene | None, picked: int | None = None) -> None:
        """换上新内容；横轴、纵轴没换时保留放大的范围。"""
        old = self._scene
        if old is None or scene is None or (old.x_title, old.log_x) != (scene.x_title, scene.log_x):
            self._window = self._height = None
        elif (old.y_title, old.log_y) != (scene.y_title, scene.log_y):
            self._height = None
        self._scene, self._picked = scene, picked
        self._draw()

    def forget_height(self) -> None:
        """换样品时纵轴重新适应，横轴的放大范围保留，便于逐个样品比较同一段。"""
        self._height = None

    @property
    def view(self) -> tuple[float, float] | None:
        """放大到的 x 范围；全图时为 None。"""
        return self._window

    def show_all(self) -> None:
        """回到全图。"""
        self._window = self._height = None
        self._draw()
        self.view_changed.emit()

    def _redraw_later(self) -> None:
        """放大的范围变了：连续滚动时只在停下来后整张重画一次，补上峰号。"""
        self._settling.start()

    def _settle(self) -> None:
        self._draw()
        self.view_changed.emit()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._margins()

    def _margins(self) -> None:
        """按像素留边，两张图左右对齐；有残差图时它占五分之一高。"""
        width, height = max(self.width(), 1), max(self.height(), 1)
        left, bottom = min(70 / width, 0.3), min(46 / height, 0.3)
        across, up = 1 - 16 / width - left, 1 - 14 / height - bottom
        shown = self.residual_axes.get_visible()
        below, gap = (0.2 * up, 10 / height) if shown else (0.0, 0.0)
        self.axes.set_position((left, bottom + below + gap, across, up - below - gap))
        self.residual_axes.set_position((left, bottom, across, max(below, 0.01)))

    def _draw(self) -> None:
        axes, below, scene = self.axes, self.residual_axes, self._scene
        self._band = None
        axes.set_xscale('linear')                   # 两张图共用横轴，对数刻度下清空会警告
        for own in (axes, below):
            own.clear()
        shown = scene is not None and scene.residual is not None
        self._limits.clear()
        below.set_visible(shown)
        self._margins()
        axes.set_visible(scene is not None)
        if scene is None:
            self.draw_idle()
            return
        axes.set_xscale('log' if scene.log_x else 'linear')
        axes.set_yscale('log' if scene.log_y else 'linear')
        axes.tick_params(axis='x', which='both', labelbottom=not shown)
        for own in (axes, below):
            self._dress(own)
        if scene.full is not None:
            if scene.span != (None, None):
                axes.plot(*scene.full, color='#b0bdce', linewidth=1.1, zorder=1.2)
            for side in (0, 1):
                edge = axes.axvline(scene.edge(side), color='#0f766e', linewidth=1.2, linestyle=(0, (6, 3)),
                                    marker='s', markevery=[1], markersize=6, zorder=7)
                self._limits.append(edge)
        few = scene.x.size <= 400
        axes.plot(scene.x, scene.y, color=DATA, linewidth=0 if few and scene.total is not None else 1.1,
                  marker='o' if few else '', markersize=3.2, markeredgewidth=0, zorder=2)
        self._draw_model(scene)
        self._fill(scene.areas)
        self._draw_marks(scene)
        if shown:
            assert scene.residual is not None
            below.axhline(0, color=MUTED, linewidth=0.8)
            below.plot(scene.x, scene.residual, color=DATA, linewidth=0.9, marker='o' if few else '', markersize=2.4,
                       markeredgewidth=0)
            below.set_ylabel(scene.residual_title, color=DATA, fontsize=9, fontfamily=self._font)
        (below if shown else axes).set_xlabel(scene.x_title, color=DATA, fontsize=9, fontfamily=self._font)
        axes.set_ylabel(scene.y_title, color=DATA, fontsize=9, fontfamily=self._font)
        self._apply_view()
        self.draw_idle()

    def _dress(self, axes) -> None:
        axes.set_facecolor(PAPER)
        axes.set_axisbelow(True)
        axes.grid(color=GRID, linewidth=0.7)
        axes.tick_params(which='both', colors=DATA, labelsize=8, length=3, pad=3)
        for side, spine in axes.spines.items():
            spine.set_color(MUTED)
            spine.set_visible(side in ('left', 'bottom'))
        for label in (*axes.get_xticklabels(), *axes.get_yticklabels()):
            label.set_fontfamily(self._font)

    def _draw_model(self, scene: Scene) -> None:
        axes, style = self.axes, '-' if scene.settled else (0, (4, 2))
        if scene.floor is not None:
            axes.plot(*scene.floor, color=MUTED, linewidth=1.1, linestyle=(0, (5, 3)), zorder=2.5)
        if scene.smooth is None:
            return
        base = scene.part_floor if scene.part_floor is not None else np.zeros(scene.smooth.size)
        for number, y in scene.parts:
            own = number == self._picked
            color = ACCENT if own else _color(number)
            if scene.log_y:                         # 对数图上各峰单独画，叠在背景上反而看不出形状
                axes.plot(scene.smooth, np.where(y > 0, y, np.nan), color=color, linewidth=1.8 if own else 1.1, zorder=3)
            else:
                axes.plot(scene.smooth, base + y, color=color, linewidth=1.6 if own else 1.0, zorder=3)
        if not scene.log_y:
            self._fill([(number, scene.smooth, base, base + y) for number, y in scene.parts])
        if scene.total is not None:
            axes.plot(scene.smooth, scene.total, color=FIT, linewidth=1.5, linestyle=style, zorder=4)

    def _fill(self, areas: Sequence[tuple[int, np.ndarray, np.ndarray, np.ndarray]]) -> None:
        """把 ``(峰号, x, 下沿, 上沿)`` 之间涂色。所有峰放在一个集合里画，比逐个 ``fill_between`` 快得多。"""
        shapes = [np.column_stack([np.concatenate([x, x[::-1]]), np.concatenate([lower, upper[::-1]])])
                  for _, x, lower, upper in areas]
        colors = [to_rgba(ACCENT, 0.32) if number == self._picked else to_rgba(_color(number), 0.16) for number, *_ in areas]
        self.axes.add_collection(PolyCollection(shapes, facecolors=colors, linewidths=0, zorder=1), autolim=False)

    def _draw_marks(self, scene: Scene) -> None:
        axes = self.axes
        def triangles(points: Sequence[tuple[float, float]], down: bool, edge: str, face: str, size: float, level: float):
            if points:                              # 同一种标记一次画完，峰多时快很多
                axes.plot(*zip(*points), marker='^' if down else 'v', markersize=size, markerfacecolor=face,
                          markeredgecolor=edge, markeredgewidth=1.4, linestyle='', zorder=level, transform=self._lifted(down))

        for down in (False, True):
            triangles([(x, y) for x, y, way in scene.maybe if way == down], down, MAYBE, 'none', 9, 5)
            for manual in (False, True):
                triangles([(mark.x, mark.top) for mark in scene.marks if mark.down == down and mark.manual == manual
                           and mark.number != self._picked], down, INK, INK if manual else PAPER, 8, 6)
        numbered = self._numbered(scene)
        for mark in scene.marks:
            own = mark.number == self._picked
            color = ACCENT if own else INK
            if own:
                triangles([(mark.x, mark.top)], mark.down, ACCENT, ACCENT, 9, 6)
            if mark.number in numbered:
                axes.annotate(str(mark.number), (mark.x, mark.top), xytext=(0, -20 if mark.down else 20),
                              textcoords='offset points', ha='center', va='center', color=color, fontsize=9,
                              fontweight='bold' if own else 'normal', fontfamily=self._font, zorder=6, annotation_clip=True)
            if not own:
                continue
            if mark.span is not None:
                for edge in mark.span:
                    axes.axvline(edge, color=ACCENT, linewidth=1.2, linestyle=(0, (3, 3)), zorder=5)
            if mark.handles is not None:
                left, right, level = mark.handles
                axes.plot([left, right], [level, level], color=ACCENT, linewidth=1.0, marker='o', markersize=7,
                          markerfacecolor=PAPER, markeredgewidth=1.6, zorder=6)
        if scene.anchors is not None:
            axes.plot([x for x, _ in scene.anchors], [y for _, y in scene.anchors], linestyle='', marker='s', markersize=7,
                      markerfacecolor=PAPER, markeredgecolor=FIT, markeredgewidth=1.6, zorder=7)

    def _numbered(self, scene: Scene) -> set[int]:
        """峰太密时只给不会叠在一起的峰写号，先写选中的和高的；放大后就都写得下。"""
        self._apply_view()
        placed: list[tuple[float, float]] = []
        numbers = set()
        for mark in sorted(scene.marks, key=lambda mark: (mark.number != self._picked, -abs(mark.top))):
            x, y = self._pixels(mark.x, mark.top)
            if not any(abs(x - other) < 16 and abs(y - level) < 14 for other, level in placed):
                placed.append((x, y))
                numbers.add(mark.number)
        return numbers

    def _lifted(self, down: bool):
        """标记画在峰顶外侧几个像素，不盖住数据。"""
        from matplotlib.transforms import ScaledTranslation
        return self.axes.transData + ScaledTranslation(0, (-9 if down else 9) / 72, self.figure.dpi_scale_trans)

    # ── 视窗 ──
    def _apply_view(self) -> None:
        scene = self._scene
        if scene is None:
            return
        x, y = scene.domain
        low, high = self._window or (float(x[0]), float(x[-1]))
        if self._window is None:
            a, b = (math.log10(low), math.log10(high)) if scene.log_x else (low, high)
            pad = 0.015 * (b - a)
            low, high = (10 ** (a - pad), 10 ** (b + pad)) if scene.log_x else (a - pad, b + pad)
        self.axes.set_xlim(low, high)
        inside = (scene.x >= low) & (scene.x <= high)
        if self._height is not None:
            self.axes.set_ylim(*self._height)
        else:
            visible = (x >= low) & (x <= high)
            own = y[visible] if visible.any() else y
            bottom, top = float(own.min()), float(own.max())
            if scene.floor is not None and not scene.log_y:         # 线性图上各峰画在背景上，要看到底
                under = scene.floor[1][(scene.floor[0] >= low) & (scene.floor[0] <= high)]
                if np.isfinite(under).any():
                    bottom, top = min(bottom, float(np.nanmin(under))), max(top, float(np.nanmax(under)))
            if scene.log_y:
                bottom, top = math.log10(bottom), math.log10(top)
            pad = (top - bottom) or abs(top) or 1.0
            up = 0.14 if any(not mark.down for mark in scene.marks) else 0.06
            down = 0.14 if any(mark.down for mark in scene.marks) else 0.06
            bottom, top = bottom - down * pad, top + up * pad
            self.axes.set_ylim(*((10 ** bottom, 10 ** top) if scene.log_y else (bottom, top)))
        if scene.residual is not None:
            own = scene.residual[inside] if inside.any() else scene.residual
            size = 1.15 * float(np.nanmax(np.abs(own))) if np.isfinite(own).any() else 1.0
            self.residual_axes.set_ylim(-(size or 1.0), size or 1.0)

    def _scroll(self, event: MouseEvent) -> None:
        if self._scene is None or event.inaxes is None or event.xdata is None or event.ydata is None:
            return
        factor = 0.8 ** event.step
        if _held(event, Qt.KeyboardModifier.ControlModifier) and event.inaxes is self.axes:
            self._height = _zoomed(self.axes.get_ylim(), event.ydata, factor, self._scene.log_y)
        else:
            self._zoom_to(_zoomed(self.axes.get_xlim(), event.xdata, factor, self._scene.log_x))
        self._apply_view()
        self.draw_idle()

    def _zoom_to(self, window: tuple[float, float]) -> None:
        """设横轴范围，不超出数据；放到比全图还大时回到全图，太窄时不变。"""
        scene = self._scene
        assert scene is not None
        x = scene.domain[0]
        first, last = float(x[0]), float(x[-1])
        low, high = max(min(window), first), min(max(window), last)
        if low <= first and high >= last:
            self._window = None
        elif np.count_nonzero((x >= low) & (x <= high)) >= 3:
            self._window = low, high
        self._redraw_later()

    # ── 鼠标 ──
    def _pixels(self, x: float, y: float) -> tuple[float, float]:
        place = self.axes.transData.transform((x, y))
        return float(place[0]), float(place[1])

    def _hit(self, event: MouseEvent) -> _Grip | None:
        """鼠标下面能抓的东西，先看选中峰的把手，再看各峰。"""
        scene = self._scene
        assert scene is not None
        spot = event.x, event.y
        # 顶部方块始终能抓；其余位置优先保留峰与积分把手。
        boundary = None
        if self.range_enabled and self._limits and scene.anchors is None:
            pixels = [self._pixels(scene.edge(i), float(scene.y[0]))[0] for i in (0, 1)]
            side = min((0, 1), key=lambda i: abs(pixels[i] - event.x))
            if abs(pixels[side] - event.x) <= _NEAR - 2:
                boundary = _Grip('range', side, (pixels[side], event.y))
                if self.axes.bbox.ymax - event.y <= 14:
                    return boundary
        if scene.anchors is not None:
            for index, (x, y) in enumerate(scene.anchors):
                if math.dist(self._pixels(x, y), spot) <= _NEAR:
                    return _Grip('anchor', index, self._pixels(x, y))
            return None
        own = next((mark for mark in scene.marks if mark.number == self._picked), None)
        if own is not None:
            if own.handles is not None:
                left, right, level = own.handles
                for side, x in (('left', left), ('right', right)):
                    if math.dist(self._pixels(x, level), spot) <= _NEAR:
                        return _Grip(side, own.number, self._pixels(x, level))      # type: ignore[arg-type]
            if self._on_peak(own, spot):
                return _Grip('peak', own.number, self._pixels(own.x, own.top))
            if own.span is not None:
                for side, x in zip(('start', 'stop'), own.span):
                    if abs(self._pixels(x, own.top)[0] - event.x) <= _NEAR - 3:
                        return _Grip(side, own.number, self._pixels(x, own.top))     # type: ignore[arg-type]
        near = [mark for mark in scene.marks if self._on_peak(mark, spot)]
        if near:
            best = min(near, key=lambda mark: abs(self._pixels(mark.x, mark.top)[0] - event.x))
            return _Grip('peak', best.number, self._pixels(best.x, best.top))
        return boundary

    def _on_peak(self, mark: PeakMark, spot: tuple[float, float]) -> bool:
        x, y = self._pixels(mark.x, mark.top)
        reach = -28 if mark.down else 28
        return abs(x - spot[0]) <= _NEAR and min(y, y + reach) - 5 <= spot[1] <= max(y, y + reach) + 5

    def _maybe_at(self, event: MouseEvent) -> int | None:
        assert self._scene is not None
        for index, (x, y, down) in enumerate(self._scene.maybe):
            place = self._pixels(x, y)
            if math.dist((place[0], place[1] + (-12 if down else 12)), (event.x, event.y)) <= _NEAR + 2:
                return index
        return None

    def _press(self, event: MouseEvent) -> None:
        scene = self._scene
        if scene is None or event.inaxes is None or event.xdata is None or event.ydata is None:
            return
        self.setFocus()
        inside = event.inaxes is self.axes
        if event.button == 2:
            self._grip = _Grip('pan', pressed=(event.x, event.y), limits=(self.axes.get_xlim(), self.axes.get_ylim()))
            return
        grip = self._hit(event) if inside else None
        if event.button == 3:
            if scene.anchors is not None:
                if grip is not None and len(scene.anchors) > 1:
                    self.anchors_changed.emit([item for k, item in enumerate(scene.anchors) if k != grip.number])
                    self.drag_finished.emit()
                return
            number = grip.number if grip is not None and grip.kind != 'range' else None
            if number is not None and number != self._picked:
                self.peak_selected.emit(number)
            self.menu_requested.emit(number, float(event.xdata), QCursor.pos())
            return
        if event.button != 1:
            return
        if event.dblclick:
            self._grip = None
            if inside and grip is None and scene.anchors is None:
                index = self._maybe_at(event)
                if index is None:
                    self.add_requested.emit(float(event.xdata), not _held(event, Qt.KeyboardModifier.ShiftModifier))
            return
        if grip is None and inside and scene.anchors is None and (index := self._maybe_at(event)) is not None:
            self.adopt_requested.emit(index)
            return
        self._grip = grip or _Grip('blank')
        self._grip.pressed = event.x, event.y
        if self._grip.kind == 'peak' and self._grip.number != self._picked:
            self.peak_selected.emit(self._grip.number)

    def _move(self, event: MouseEvent) -> None:
        scene, grip = self._scene, self._grip
        if scene is None:
            return
        if grip is None:
            self._show_cursor(event)
            return
        if not grip.moved and math.dist(grip.pressed, (event.x, event.y)) < _DRAG:
            return
        grip.moved = True
        shift = (0.0, 0.0) if grip.spot is None else (grip.spot[0] - grip.pressed[0], grip.spot[1] - grip.pressed[1])
        x, y = (float(value) for value in self.axes.transData.inverted().transform((event.x + shift[0], event.y + shift[1])))
        if grip.kind == 'range':
            if self.range_enabled and self._limits:
                # 只移动预览线，保留至少五个有效点，松手再统一重算所有样品。
                data = scene.domain[0]
                if grip.number == 0:
                    last = int(np.searchsorted(data, scene.edge(1), side='right')) - 5
                    value = np.clip(x, data[0], data[last])
                else:
                    first = int(np.searchsorted(data, scene.edge(0))) + 4
                    value = np.clip(x, data[first], data[-1])
                self._limits[grip.number].set_xdata([value, value])
                self.draw_idle()
        elif grip.kind == 'pan':
            self._pan(event, grip)
        elif grip.kind == 'blank':
            self._show_band(grip.pressed[0], event.x)
        elif grip.kind == 'anchor':
            assert scene.anchors is not None
            points = list(scene.anchors)
            if grip.number < len(points):
                points[grip.number] = x, y
                self.anchors_changed.emit(points)
                place = sorted(points).index((x, y))
                grip.number = place
        elif grip.kind == 'peak':
            self.peak_dragged.emit(grip.number, x, y)
        elif grip.kind in ('left', 'right'):
            self.width_dragged.emit(grip.number, x)
        else:
            span = next((mark.span for mark in scene.marks if mark.number == grip.number), None)
            if span is not None:
                low, high = (x, span[1]) if grip.kind == 'start' else (span[0], x)
                if low < high:
                    self.span_dragged.emit(grip.number, low, high)

    def _pan(self, event: MouseEvent, grip: _Grip) -> None:
        assert self._scene is not None
        inverse = self.axes.transAxes.inverted()
        shift = inverse.transform((event.x, event.y)) - inverse.transform(grip.pressed)
        moved = []
        for limits, own, log in zip(grip.limits, shift, (self._scene.log_x, self._scene.log_y)):
            low, high = (math.log10(value) for value in limits) if log else limits
            low, high = low - own * (high - low), high - own * (high - low)
            moved.append((10 ** low, 10 ** high) if log else (low, high))
        if self._window is not None:
            x = self._scene.domain[0]
            first, last = float(x[0]), float(x[-1])
            if moved[0][0] >= first and moved[0][1] <= last:
                self._window = moved[0]
        self._height = moved[1]
        self._apply_view()
        self.draw_idle()

    def _show_band(self, start: float, stop: float) -> None:
        if self._band is not None:
            self._band.remove()
        low, high = sorted((start, stop))
        inverse = self.axes.transAxes.inverted()
        left, right = (float(inverse.transform((value, 0))[0]) for value in (low, high))
        self._band = self.axes.axvspan(max(left, 0), min(right, 1), transform=self.axes.transAxes, color=ACCENT, alpha=0.12,
                                       linewidth=0, zorder=8)
        self.draw_idle()

    def _release(self, event: MouseEvent) -> None:
        grip, self._grip = self._grip, None
        scene = self._scene
        if grip is None or scene is None:
            return
        if grip.kind == 'range':
            if grip.moved and self.range_enabled and self._limits:
                side = grip.number
                value = float(np.asarray(self._limits[side].get_xdata())[0])
                bounds = list(scene.span)
                bounds[side] = None if value == scene.domain[0][0 if side == 0 else -1] else value
                self.range_dragged.emit(tuple(bounds))
            return
        if grip.kind == 'blank':
            if self._band is not None:
                self._band.remove()
                self._band = None
            if grip.moved:
                inverse = self.axes.transData.inverted()
                ends = [float(inverse.transform((value, event.y))[0]) for value in (grip.pressed[0], event.x)]
                self._zoom_to((min(ends), max(ends)))
                self._height = None
                self._apply_view()
                self.draw_idle()
            elif scene.anchors is not None:
                if event.inaxes is self.axes and event.xdata is not None and event.ydata is not None:
                    self.anchors_changed.emit([*scene.anchors, (float(event.xdata), float(event.ydata))])
                    self.drag_finished.emit()
            elif self._picked is not None:
                self.peak_selected.emit(None)
        elif grip.moved and grip.kind != 'pan':
            self.drag_finished.emit()

    def _show_cursor(self, event: MouseEvent) -> None:
        shape = Qt.CursorShape.ArrowCursor
        if event.inaxes is self.axes and self._scene is not None:
            grip = self._hit(event)
            if grip is not None:
                shape = (Qt.CursorShape.SizeHorCursor if grip.kind in ('left', 'right', 'start', 'stop', 'range')
                         else Qt.CursorShape.OpenHandCursor)
            elif self._scene.anchors is not None:
                shape = Qt.CursorShape.CrossCursor
            elif self._maybe_at(event) is not None:
                shape = Qt.CursorShape.PointingHandCursor
        self.setCursor(shape)

    def _typed(self, event: KeyEvent) -> None:
        if event.key in ('delete', 'backspace'):
            self.delete_requested.emit()
        elif event.key in ('up', 'down', 'pageup', 'pagedown'):
            self.step_requested.emit(-1 if event.key in ('up', 'pageup') else 1)
        elif event.key in ('left', 'right') and self._scene is not None and self._scene.marks:
            numbers = [mark.number for mark in self._scene.marks]
            step = 1 if event.key == 'right' else -1
            place = numbers.index(self._picked) + step if self._picked in numbers else 0 if step > 0 else -1
            self.peak_selected.emit(numbers[place % len(numbers)])
        elif event.key == 'home':
            self.show_all()


def _held(event: MouseEvent, key: Qt.KeyboardModifier) -> bool:
    """鼠标事件发生时是否按着 *key*；从 Qt 的事件读，图没有键盘焦点时也准。"""
    return bool(event.guiEvent is not None and event.guiEvent.modifiers() & key)


def _color(number: int) -> str:
    """峰号对应的颜色，各样品一致。"""
    return _PARTS[(number - 1) % len(_PARTS)]


def _zoomed(limits: Sequence[float], at: float, factor: float, log: bool) -> tuple[float, float]:
    """以 *at* 为中心缩放范围。"""
    low, high = limits
    if log:
        low, high, at = math.log10(low), math.log10(high), math.log10(at) if at > 0 else math.log10(low)
    low, high = at - (at - low) * factor, at + (high - at) * factor
    return (10 ** low, 10 ** high) if log else (low, high)
