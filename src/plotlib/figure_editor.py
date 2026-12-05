"""单图编辑：一次绘图调用的记录，以及对单张图的修改队列。

`~plotlib.plotter.DataPlotter.plot` 把本次调用记成 `CurveOrigin`，挂在结果容器的 ``origin`` 上。
单图编辑从这份记录取出某张图的图层、成员和共享范围，依次应用修改，再按单图核心
`~plotlib.plan.plan_figure` 重画，不经过批量计划。

一次「应用」得到一个 `FigurePatch`，按目标分成四组：整张图（`FigureChanges`）、成员（`MemberChanges`）、
曲线（`CurveChanges`）和柱状图系列（`BarChanges`）。每个字段有三种写法：

- 不写（默认 `_UNSET`）：这次没改，沿用队列里更早的修改；
- ``None``：清除单图修改，回到批次设置；
- 值：设成这个值。样式对象按字段合并，后面的修改只覆盖它写了的字段。

要隐藏文字（轴标题、图例标题、曲线和柱系列的图例文字）时写 ``''``；图名不能为空。
"""
from __future__ import annotations

from collections.abc import Sequence
from numbers import Integral
from dataclasses import dataclass, fields, replace
from enum import Enum
from typing import TYPE_CHECKING, Any, Final, Literal, cast

import numpy as np

from .backends import get_backend
from .errors import (PlotlibError, PlotlibKeyError, PlotlibNotImplementedError, PlotlibRuntimeError,
                     PlotlibValueError)
from .formatters import combine_formatters, make_axes_formatter
from .plan import plan_figure
from .plot_spec import (Appearance, AxesFormatter, AxisStyle, ColorbarStyle, FigureMember, FigureRef, FrameStyle,
                        LegendStyle, LineSpec, LineStyle, ScatterSpec, ScatterStyle, TickStyle)
from .style import check_axis_style, check_color, check_colorbar_style, check_line_style, check_scatter_style

if TYPE_CHECKING:
    from .dataset import DataSet
    from .plan import SharedRanges
    from .plot_spec import (BarDimension, BarMode, BarStyle, CurveKind, DrawnFigure, FigureFormatter, FigureKind,
                            Figures, FigureSpec, Layer, Layout, Renderer)


class _Unset(Enum):
    """「这次没改」的哨兵类型，只有一个值 `_UNSET`。"""
    UNSET = 'UNSET'

    def __repr__(self) -> str:
        return '_UNSET'


_UNSET: Final = _Unset.UNSET
"""修改字段的默认值：这次没改。JSON 里对应缺键；``None`` 对应 ``null``，表示清除单图修改。"""

type Change[T] = T | None | _Unset     # 一个可修改字段：值、清除（None）或没改（_UNSET）


# ══════════════════════════════════════════════
# 调用记录
# ══════════════════════════════════════════════

@dataclass(frozen=True)
class CurveOrigin:
    """
    一次 `~plotlib.plotter.DataPlotter.plot` 调用的记录，单图编辑从这里取出一张图的底稿。

    结果容器只带着它、不读它。编辑后的图换进容器后，容器里的图已带着修改，所以批次的渲染参数
    （后端、尺寸、回调）和每张图的原图名也记在这里，单图编辑只从这里取底稿。

    Parameters
    ----------
    dataset : DataSet
        画图用的数据集，存的是引用：画完后改了数据集，单图重画会按新数据画。
    layers : tuple of Layer
        补好通道和标识的图层。
    kind : {'all', 'group', 'merged', 'sample'}
        分图方式，合并分组单列为 ``'merged'``。
    plotrange : int or None
        批次的行数上限。
    legend_title : str or None
        批次的图例标题设置（替换 ``'{name}'`` 之前的写法）。
    colorbar : ColorbarStyle or None
        批次写的颜色条外观。
    members : dict
        ``{图键: 成员表}``，成员带着批次给的隐藏快照。
    ranges : SharedRanges
        这批图的共享范围，单图重画时沿用。
    names : dict
        ``{图键: 原图名}``。
    layout : {'multiline', 'xy', 'dual_y'}
        这批图的版式。
    renderer : Renderer
        画这批图的后端。
    figsize : tuple of float
        这批图的尺寸（英寸）。
    formatters : dict
        这批图的轴回调 ``{'left': AxesFormatter, 'right': ...}``（浅拷贝）。
    figure_formatter : callable or None
        这批图的整图回调。
    """
    dataset: DataSet
    layers: tuple[Layer, ...]
    kind: FigureKind
    plotrange: int | None
    legend_title: str | None
    colorbar: ColorbarStyle | None
    members: dict[str | int, tuple[FigureMember, ...]]
    ranges: SharedRanges
    names: dict[str | int, str | None]
    layout: Layout
    renderer: Renderer
    figsize: tuple[float, float]
    formatters: dict[str, AxesFormatter]
    figure_formatter: FigureFormatter | None

    def ref(self, key: str | int) -> FigureRef:
        """
        图 *key* 的身份（分图方式加图键）。

        Raises
        ------
        KeyError
            这次调用没有画图 *key*。
        """
        if key not in self.members:
            raise PlotlibKeyError('figures.unknown_key', figure=key, keys=list(self.members))
        return FigureRef(self.kind, key)


# ══════════════════════════════════════════════
# 修改队列
# ══════════════════════════════════════════════

@dataclass(frozen=True, kw_only=True)
class AppearanceChanges:
    """
    一张图的外观修改：字段和 `~plotlib.plot_spec.Appearance` 相同，但全部默认 None（沿用批次），
    这样才能按字段合并。dpi 影响整张图的像素尺寸，跟着批次，不开放。

    Parameters
    ----------
    font_family : str or tuple of str, optional
        字体。
    font_size : int, optional
        字号（磅）。
    font_weight : str, optional
        字重。
    lines : LineStyle, optional
        默认线样式，按字段合并。
    frame : FrameStyle, optional
        框线，按字段合并。
    legend : LegendStyle, optional
        图例，按字段合并。
    ticks : TickStyle, optional
        刻度，按字段合并。
    """
    font_family: str | tuple[str, ...] | None = None
    font_size: int | None = None
    font_weight: str | None = None
    lines: LineStyle | None = None
    frame: FrameStyle | None = None
    legend: LegendStyle | None = None
    ticks: TickStyle | None = None

    def updated(self, other: AppearanceChanges) -> AppearanceChanges:
        """*other* 写了的字段覆盖本对象，样式字段按字段合并。"""
        return AppearanceChanges(**{name: _merged(getattr(self, name), getattr(other, name))
                                    for name in _APPEARANCE_FIELDS})

    def applied_to(self, appearance: Appearance) -> Appearance:
        """把这些修改合并到 *appearance* 上，得到新的外观。"""
        return replace(appearance, **{name: _merged(getattr(appearance, name), getattr(self, name))
                                      for name in _APPEARANCE_FIELDS})


_APPEARANCE_FIELDS = ('font_family', 'font_size', 'font_weight', 'lines', 'frame', 'legend', 'ticks')


def _merged(base: Any, change: Any) -> Any:
    """没写（None）沿用 *base*；样式对象按字段合并；其余值直接替换。"""
    if change is None:
        return base
    if base is not None and hasattr(base, 'updated'):
        return base.updated(change)
    return change


@dataclass(frozen=True, kw_only=True)
class FigureChanges:
    """
    整张图的修改。

    Parameters
    ----------
    members : tuple of int
        完整的成员（样品号）和顺序，整体替换。
    figsize : tuple of float
        图尺寸 ``(宽, 高)``，英寸。
    cmap : str
        色带名。
    appearance : AppearanceChanges
        字体、框线、图例、刻度和默认线样式，按字段合并。
    x_axis, y_axis, y2_axis : AxisStyle
        三根轴的样式，按字段合并。
    x_title, y_title, y2_title, legend_title : str
        轴标题和图例标题；``''`` 表示隐藏。
    name : str
        图名，不能为空。
    colorbar : ColorbarStyle
        颜色条，按字段合并。
    bar_mode : {'group', 'stack'}
        柱状图的并排或堆叠，经过布局校验。
    bar_width : float
        柱宽，经过布局校验。
    """
    members: Change[tuple[int, ...]] = _UNSET
    figsize: Change[tuple[float, float]] = _UNSET
    cmap: Change[str] = _UNSET
    appearance: Change[AppearanceChanges] = _UNSET
    x_axis: Change[AxisStyle] = _UNSET
    y_axis: Change[AxisStyle] = _UNSET
    y2_axis: Change[AxisStyle] = _UNSET
    x_title: Change[str] = _UNSET
    y_title: Change[str] = _UNSET
    y2_title: Change[str] = _UNSET
    legend_title: Change[str] = _UNSET
    name: Change[str] = _UNSET
    colorbar: Change[ColorbarStyle] = _UNSET
    bar_mode: Change[BarMode] = _UNSET
    bar_width: Change[float] = _UNSET


@dataclass(frozen=True, kw_only=True)
class MemberChanges:
    """
    一个成员的修改，目标是样品号 *sample*。

    Parameters
    ----------
    sample : int
        目标样品号。
    rows : int or tuple of int
        取哪几行，规则见 `~plotlib.plot_spec.FigureMember`。
    color : str
        成员颜色，作用到这个成员的所有曲线。
    """
    sample: int
    rows: Change[int | tuple[int, int]] = _UNSET
    color: Change[str] = _UNSET


@dataclass(frozen=True, kw_only=True)
class CurveChanges:
    """
    一条曲线的修改，目标是「样品号 × 图层标识」。

    Parameters
    ----------
    sample : int
        目标样品号。
    layer : str
        目标图层的标识（`~plotlib.plot_spec.Layer.id`）。
    style : LineStyle or ScatterStyle
        曲线样式，按字段合并，要和图层的画法一致。
    label : str
        图例文字；``''`` 表示这条曲线不进图例。
    """
    sample: int
    layer: str
    style: Change[LineStyle | ScatterStyle] = _UNSET
    label: Change[str] = _UNSET


@dataclass(frozen=True, kw_only=True)
class BarChanges:
    """
    柱状图一个系列的修改，目标是「系列维度 + 原键」。

    Parameters
    ----------
    series : {'sample', 'group', 'channel'}
        系列维度。
    key : int or str
        系列的原键：样品号、组名或通道号。
    style : BarStyle
        柱样式，按字段合并。
    label : str
        图例文字；``''`` 表示这个系列不进图例。
    """
    series: BarDimension
    key: int | str
    style: Change[BarStyle] = _UNSET
    label: Change[str] = _UNSET


@dataclass(frozen=True)
class FigurePatch:
    """
    单图的一次「应用」：按目标分组的一组修改，追加到这张图的修改队列末尾。

    Parameters
    ----------
    figure : FigureChanges
        整张图的修改。
    members : tuple of MemberChanges
        成员的修改。
    curves : tuple of CurveChanges
        曲线的修改。
    bars : tuple of BarChanges
        柱状图系列的修改。

    Examples
    --------
    >>> FigurePatch(figure=FigureChanges(legend_title=''),
    ...             curves=(CurveChanges(sample=0, layer='#0', style=LineStyle(width=2)),))
    """
    figure: FigureChanges = FigureChanges()
    members: tuple[MemberChanges, ...] = ()
    curves: tuple[CurveChanges, ...] = ()
    bars: tuple[BarChanges, ...] = ()


type SkipReason = Literal['member_missing', 'layer_missing', 'series_missing', 'axis_missing', 'colorbar_missing',
                          'kind_changed', 'style_conflict', 'members_invalid']


@dataclass(frozen=True)
class SkippedChange:
    """
    重放时目标已不在、跳过的一项修改。跳过的项仍留在队列里，目标回来后照常生效。

    Parameters
    ----------
    index : int
        队列里的第几项（从 0 数）。
    target : tuple
        目标：``('figure',)``、``('member', 样品号)``、``('curve', 样品号, 图层标识)`` 或 ``('bar', 系列维度, 原键)``。
    fields : tuple of str
        这一项里跳过的字段名。
    reason : str
        跳过的原因，界面按语言翻译：``'member_missing'``、``'layer_missing'``、``'series_missing'``（目标不在）；
        ``'axis_missing'``（没有右轴了）、``'colorbar_missing'``（没有颜色映射了）、``'kind_changed'``
        （图层画法变了，样式类型不再对应）、``'style_conflict'``（图层改成颜色或大小映射，样式写了映射决定的字段）、
        ``'members_invalid'``（成员表在这批图上不合法：样品不在数据集，或图层变成多个而成员不止一个）。
    """
    index: int
    target: tuple
    fields: tuple[str, ...]
    reason: SkipReason


# ══════════════════════════════════════════════
# 单图编辑器
# ══════════════════════════════════════════════

_PENDING = ('bar_mode', 'bar_width')
"""柱状图的整张图字段，L41 第 5 步接上；在那之前写了就报 NotImplementedError。"""

_MERGED = ('appearance', 'x_axis', 'y_axis', 'y2_axis', 'colorbar')    # 按字段合并的整张图字段
_MEMBER_CHECKS = ('plan.members_empty', 'plan.members_duplicate', 'plan.member_unknown',
                  'plan.layers_single_member')     # 单图核心对成员表的检查，报错时定位到 members 字段
_COLORBAR_CHECKS = ('plan.color_log_nonpositive', 'plan.color_limits_order')   # 单图核心对最终颜色条的检查

_TEXTS = ('x_title', 'y_title', 'y2_title', 'legend_title')     # 可以写 '' 隐藏的文字
_AXIS_TITLES = ('x_title', 'y_title', 'y2_title')     # 交给单图核心时去掉 _title 后缀


@dataclass(frozen=True)
class EditPlan:
    """`FigureEditor.preview` 的结果：重放队列后的计划，以及目标不在、跳过的修改。"""
    spec: FigureSpec
    skipped: tuple[SkippedChange, ...]


@dataclass(frozen=True)
class EditResult:
    """`FigureEditor.draw` 的结果：重画出的图，以及目标不在、跳过的修改。"""
    drawn: DrawnFigure
    skipped: tuple[SkippedChange, ...]


@dataclass(frozen=True)
class FieldState:
    """回填里的一个字段：有效值，以及它是否来自单图修改（False 表示沿用批次）。"""
    value: Any
    edited: bool


@dataclass(frozen=True)
class CurveState:
    """回填里的一条曲线：目标（样品号 × 图层标识）、画法、样式和图例文字。"""
    sample: int
    layer: str
    kind: CurveKind
    style: FieldState
    label: FieldState


@dataclass(frozen=True)
class EditState:
    """
    `FigureEditor.state` 的结果，给编辑窗口回填。

    Parameters
    ----------
    figure : dict
        ``{字段名: FieldState}``，字段同 `FigureChanges`（柱状图的字段除外）。
        三根轴的有效值只含单图修改：批次的轴设置已经是回调，库看不到原值，由调用方自己合并显示。
        隐藏的文字（图例标题、轴标题）有效值是 ``''``。
    members : dict
        ``{样品号: {'rows': FieldState, 'color': FieldState}}``；沿用批次时行数是批次的 *plotrange*，颜色是组颜色。
    curves : tuple of CurveState
        每条曲线，按绘制顺序。
    """
    figure: dict[str, FieldState]
    members: dict[int, dict[str, FieldState]]
    curves: tuple[CurveState, ...]


@dataclass
class _Resolved:
    """依次应用队列之后的结果：成员表、生效的整张图修改、每条曲线的修改、跳过清单。"""
    members: tuple[FigureMember, ...]
    figure: dict[str, Any]
    curves: dict[tuple[int, str], dict[str, Any]]
    skipped: list[SkippedChange]


class FigureEditor:
    """
    编辑结果容器里的一张图：管理这张图的修改队列，从批次的底稿依次应用后重画。

    底稿是调用记录 `CurveOrigin` 里这张图的成员、图层和共享范围；重画走单图核心
    `~plotlib.plan.plan_figure`，用画原图的后端、尺寸和回调。修改只用声明式数据，能存进工程文件；
    脚本自己写的原生回调不在队列里，不能保存。

    Parameters
    ----------
    origin : CurveOrigin
        画这张图的那次调用的记录。
    key : str or int
        图键。
    patches : sequence of FigurePatch, optional
        已有的修改队列（比如桌面程序保存的），原样接上，不重新校验。

    Examples
    --------
    >>> figures = DataPlotter(data).plot(by='sample')
    >>> editor = FigureEditor.from_figures(figures, 0)
    >>> editor.apply(FigurePatch(members=(MemberChanges(sample=0, rows=(2, 8)),)))
    >>> figures = figures.replaced(0, editor.draw().drawn)
    """

    def __init__(self, origin: CurveOrigin, key: str | int, patches: Sequence[FigurePatch] = ()):
        self._origin = origin
        self._key = key
        self._patches = tuple(patches)

    @classmethod
    def from_figures(cls, figures: Figures, key: str | int, patches: Sequence[FigurePatch] = ()) -> FigureEditor:
        """
        从结果容器取出图 *key* 的编辑器。

        Raises
        ------
        ValueError
            结果没有曲线图的调用记录（如柱状图）。
        KeyError
            容器里没有图 *key*。
        """
        origin = figures.origin
        if not isinstance(origin, CurveOrigin):
            raise PlotlibValueError('figure_editor.no_origin', figure=key)
        figures[key]                # 容器里没有这张图时报 KeyError
        return cls(origin, key, patches)

    @property
    def patches(self) -> tuple[FigurePatch, ...]:
        """当前的修改队列，按应用的先后排列。"""
        return self._patches

    @property
    def ref(self) -> FigureRef:
        """这张图的身份（分图方式加图键）。"""
        return self._origin.ref(self._key)

    # ── 队列 ─────────────────────────────────────

    def check(self, patch: FigurePatch) -> None:
        """
        校验 *patch* 能否追加到队列末尾：目标要在这张图里，值要合法，追加后要能生成计划。

        Raises
        ------
        ValueError, TypeError
            校验不通过；报错的 ``values`` 里有 ``figure``、``target`` 和 ``field``。
        """
        self._plan(self._resolve(self._patches + (patch,), strict=len(self._patches)))

    def apply(self, patch: FigurePatch) -> None:
        """校验通过后把 *patch* 追加到队列末尾；校验不通过时报错，队列不变。"""
        self.check(patch)
        self._patches += (patch,)

    def undo(self) -> None:
        """
        去掉队列最后一项。

        Raises
        ------
        RuntimeError
            队列是空的。
        """
        if not self._patches:
            raise PlotlibRuntimeError('figure_editor.queue_empty', figure=self._key)
        self._patches = self._patches[:-1]

    def restore(self) -> None:
        """清空队列，回到批次画出的样子。"""
        self._patches = ()

    # ── 重放 ─────────────────────────────────────

    def preview(self) -> EditPlan:
        """从底稿依次应用队列，只生成计划、不画图；目标不在的修改进跳过清单。"""
        resolved = self._resolve(self._patches, strict=None)
        return EditPlan(self._plan(resolved), tuple(resolved.skipped))

    def draw(self) -> EditResult:
        """
        从底稿依次应用队列后重画；换进容器用 ``figures.replaced``。

        外观或色带改过时用合并后的设置新建后端，否则用批次的后端；三根轴的修改生成回调，接在批次回调之后；
        尺寸改过时用改后的尺寸。
        """
        resolved = self._resolve(self._patches, strict=None)
        spec = self._plan(resolved)
        figure, origin = resolved.figure, self._origin
        drawn = self._renderer(figure).draw(spec, figure.get('figsize', origin.figsize), self._formatters(figure),
                                            origin.figure_formatter)
        return EditResult(drawn, tuple(resolved.skipped))

    def state(self) -> EditState:
        """当前每个字段的有效值，以及它是否来自单图修改，给编辑窗口回填。"""
        resolved = self._resolve(self._patches, strict=None)
        spec, figure, origin = self._plan(resolved), resolved.figure, self._origin
        renderer = self._renderer(figure)
        effective = {
            'members': tuple(member.sample for member in resolved.members),
            'figsize': figure.get('figsize', origin.figsize),
            'cmap': renderer.cmap_name,
            'appearance': renderer.appearance,
            'x_axis': figure.get('x_axis', AxisStyle()),
            'y_axis': figure.get('y_axis', AxisStyle()),
            'y2_axis': figure.get('y2_axis', AxisStyle()),
            'x_title': spec.x_unit,
            'y_title': spec.y_unit,
            'y2_title': spec.y2_unit,
            'legend_title': spec.legend_title or '',
            'name': spec.name,
            'colorbar': spec.colorbar,
        }
        kinds: dict[str | None, CurveKind] = {layer.id: layer.kind for layer in origin.layers}
        curves = []
        for curve in spec.curves:
            if isinstance(curve, (LineSpec, ScatterSpec)):
                layer = curve.layer_id or ''
                own = resolved.curves.get((curve.sample_idx, layer), {})
                curves.append(CurveState(curve.sample_idx, layer, kinds[layer], FieldState(curve.style, 'style' in own),
                                         FieldState(curve.label or '', 'label' in own)))
        members = {
            member.sample: {
                'rows': FieldState(member.rows if member.rows is not None else origin.plotrange,
                                   member.rows is not None),
                'color': FieldState(member.color if member.color is not None else member.group_style.color,
                                    member.color is not None),
            }
            for member in resolved.members}
        return EditState(figure={name: FieldState(value, name in figure) for name, value in effective.items()},
                         members=members, curves=tuple(curves))

    def _renderer(self, figure: dict[str, Any]) -> Any:
        """画这张图的后端：外观、色带都没改时就是批次的后端（约定层的协议不含 draw，这里按 Any 用）。"""
        base = cast(Any, self._origin.renderer)
        if 'appearance' not in figure and 'cmap' not in figure:
            return base
        appearance = figure['appearance'].applied_to(base.appearance) if 'appearance' in figure else base.appearance
        return get_backend(base.name, appearance, figure.get('cmap', base.cmap_name))

    def _formatters(self, figure: dict[str, Any]) -> dict[str, AxesFormatter]:
        """批次的轴回调，后面接上三根轴的修改生成的回调（只覆盖修改里写了的字段）。"""
        formatters = dict(self._origin.formatters)
        backend = self._origin.renderer.name
        made = {'left': (figure.get('x_axis'), figure.get('y_axis')), 'right': (None, figure.get('y2_axis'))}
        for side, (x, y) in made.items():
            if x is None and y is None:
                continue
            own = formatters.get(side) or AxesFormatter()
            change = make_axes_formatter(x=x, y=y, backend=cast(Any, backend))
            formatters[side] = replace(own, axes=combine_formatters(own.axes, change))
        return formatters

    def _resolve(self, patches: tuple[FigurePatch, ...], strict: int | None) -> _Resolved:
        """
        依次应用 *patches*。第 *strict* 项起是正在校验的新修改：目标不在或不再适用时报错；
        之前的项（比如批次改了结构后重放旧队列）目标不在或不再适用时进跳过清单。
        先应用全部整张图的修改定下成员，再应用成员和曲线的修改。按字段合并的字段，合并后的值也要合法。
        """
        figure: dict[str, Any] = {}
        skipped: list[SkippedChange] = []
        for index, patch in enumerate(patches):
            _check_pending(patch)
            must_exist = strict is not None and index >= strict
            for field in fields(FigureChanges):
                name, value = field.name, getattr(patch.figure, field.name)
                if value is _UNSET:
                    continue
                reason = self._figure_unavailable(name, value)
                if reason is not None and not must_exist:
                    skipped.append(SkippedChange(index, ('figure',), (name,), reason))
                    continue
                self._check_figure(name, value)
                if name in _MERGED and value is not None and name in figure:
                    value = figure[name].updated(value)                 # 样式按字段合并
                    self._check_figure(name, value)                     # 合并出的组合也要合法
                _set(figure, name, value)

        base = self._origin.members[self._key]
        members = self._members(figure.get('members', tuple(member.sample for member in base)))
        present = {member.sample for member in members}
        layers = {layer.id: layer for layer in self._origin.layers}
        member_edits: dict[int, dict[str, Any]] = {}
        curve_edits: dict[tuple[int, str], dict[str, Any]] = {}
        for index, patch in enumerate(patches):
            must_exist = strict is not None and index >= strict
            for change in patch.members:
                edits = _edits(change, ('rows', 'color'))
                target = ('member', change.sample)
                if change.sample not in present:
                    self._skip(skipped, index, target, edits, 'member_missing', must_exist)
                    continue
                for name, value in edits.items():
                    self._check_member(target, name, change.sample, value)
                    _set(member_edits.setdefault(change.sample, {}), name, value)
            for change in patch.curves:
                edits = _edits(change, ('style', 'label'))
                target = ('curve', change.sample, change.layer)
                layer = layers.get(change.layer)
                if layer is None or change.sample not in present:
                    reason = 'layer_missing' if layer is None else 'member_missing'
                    self._skip(skipped, index, target, edits, reason, must_exist)
                    continue
                style = edits.get('style')
                reason = None if style is None else _style_unavailable(style, layer)
                if reason is not None and not must_exist:          # 批次改了画法或映射，旧的样式修改不再适用
                    skipped.append(SkippedChange(index, target, ('style',), reason))
                    edits = {name: value for name, value in edits.items() if name != 'style'}
                own = curve_edits.setdefault((change.sample, change.layer), {})
                for name, value in edits.items():
                    self._check_curve(target, name, value, layer)
                    if name == 'style' and value is not None and 'style' in own:
                        value = own['style'].updated(value)         # 样式按字段合并
                    _set(own, name, value)
        members = tuple(replace(member, **member_edits.get(member.sample, {})) for member in members)
        return _Resolved(members=members, figure=figure, curves=curve_edits, skipped=skipped)

    def _members(self, samples: tuple[int, ...]) -> tuple[FigureMember, ...]:
        """成员表：原来的成员带着批次的隐藏快照，新成员没有快照（色带位置由单图核心按本图排名补）。"""
        base = {member.sample: member for member in self._origin.members[self._key]}
        return tuple(base.get(int(sample), FigureMember(int(sample))) for sample in samples)

    def _figure_unavailable(self, name: str, value: Any) -> SkipReason | None:
        """整张图的修改在这批图上是否不再适用（批次改了结构）：没有右轴、没有颜色映射、成员不合法。"""
        if value is None:
            return None
        origin = self._origin
        if name in ('y2_axis', 'y2_title') and not any(layer.side == 'right' for layer in origin.layers):
            return 'axis_missing'
        if name == 'colorbar' and origin.colorbar is None and origin.ranges.colorbar is None:
            return 'colorbar_missing'
        if name == 'members' and isinstance(value, tuple) and all(_is_sample(s) for s in value):
            known = set(origin.dataset.sample_idx)
            if any(sample not in known for sample in value) or (len(origin.layers) > 1 and len(value) > 1):
                return 'members_invalid'
        return None

    def _plan(self, resolved: _Resolved) -> FigureSpec:
        """
        把应用后的成员和修改翻译成单图核心的输入，调 `~plotlib.plan.plan_figure` 生成计划。

        这里只处理 ``''`` 的约定（图例标题、图例文字写 ``''`` 换成不显示）；颜色优先级、轴标题、
        颜色条合并和单图检查都在单图核心。核心的单图检查报错时补上目标和字段再抛出。
        """
        origin, figure = self._origin, resolved.figure
        legend_title = (figure['legend_title'] or None) if 'legend_title' in figure else origin.legend_title
        titles = {field.removesuffix('_title'): figure[field] for field in _AXIS_TITLES if field in figure}
        styles = {target: own['style'] for target, own in resolved.curves.items() if 'style' in own}
        labels = {target: own['label'] or None for target, own in resolved.curves.items() if 'label' in own}
        try:
            return plan_figure(origin.dataset, origin.layers, resolved.members, key=self._key,
                               name=figure.get('name', origin.names[self._key]), layout=origin.layout,
                               plotrange=origin.plotrange, legend_title=legend_title, colorbar=figure.get('colorbar'),
                               ranges=origin.ranges, titles=titles, curve_styles=styles, curve_labels=labels)
        except PlotlibError as error:
            if error.key in _MEMBER_CHECKS:
                raise PlotlibValueError('figure_editor.invalid', figure=self._key, target=('figure',),
                                        field='members', detail=str(error)) from error
            if error.key == 'figures.member_rows_empty':
                raise PlotlibValueError('figure_editor.invalid', figure=self._key,
                                        target=('member', error.values['sample']), field='rows',
                                        detail=str(error)) from error
            if error.key in _COLORBAR_CHECKS or error.key.startswith('style.colorbar'):
                raise PlotlibValueError('figure_editor.invalid', figure=self._key, target=('figure',),
                                        field='colorbar', detail=str(error)) from error
            raise

    # ── 校验（报错的 values 里都有 figure、target、field）──────────

    def _skip(self, skipped: list, index: int, target: tuple, edits: dict, reason: SkipReason,
              must_exist: bool) -> None:
        """目标不在：正在校验的新修改报错，队列里原有的项记进跳过清单。"""
        if must_exist:
            raise PlotlibValueError('figure_editor.target_missing', figure=self._key, target=target,
                                    field=next(iter(edits), ''))
        skipped.append(SkippedChange(index, target, tuple(edits), reason))

    def _check_figure(self, name: str, value: Any) -> None:
        key, target = self._key, ('figure',)
        if value is None:
            return
        if name == 'members':
            samples = list(value) if isinstance(value, tuple) else None
            if samples is None or not all(_is_sample(s) for s in samples):
                raise PlotlibValueError('figure_editor.invalid', figure=key, target=target, field=name,
                                        detail=repr(value))
            # 为空、重复、不在数据集、多图层只能一个成员：由单图核心检查，见 _plan
        elif name in ('y2_axis', 'y2_title') and not any(layer.side == 'right' for layer in self._origin.layers):
            raise PlotlibValueError('figure_editor.no_right_axis', figure=key, target=target, field=name)
        elif name == 'colorbar' and self._origin.colorbar is None and self._origin.ranges.colorbar is None:
            raise PlotlibValueError('figure_editor.no_colorbar', figure=key, target=target, field=name)
        if name in ('figsize', 'cmap', 'appearance', 'x_axis', 'y_axis', 'y2_axis', 'colorbar'):
            self._check_render(name, value)
        elif name == 'name' or name in _TEXTS:
            if not isinstance(value, str):
                raise PlotlibValueError('figure_editor.text_type', figure=key, target=target, field=name,
                                        type=type(value).__name__)
            if name == 'name' and not value:
                raise PlotlibValueError('figure_editor.name_empty', figure=key, target=target, field=name)

    def _check_render(self, name: str, value: Any) -> None:
        """
        渲染层字段：类型对，值能被库接受（色带和外观试着新建一次后端，两个后端构造时都会检查外观）。
        外观不能写全局线色（同 `~plotlib.plotter.DataPlotter`），字号要是正数；色带名要是非空字符串。
        后端自己抛的异常（如 Matplotlib 的 ValueError、Plotly 的 PlotlyError）也包成带定位的报错。
        """
        expected = {'appearance': AppearanceChanges, 'x_axis': AxisStyle, 'y_axis': AxisStyle, 'y2_axis': AxisStyle,
                    'colorbar': ColorbarStyle}
        backend = cast(Any, self._origin.renderer.name)
        try:
            if name in expected and type(value) is not expected[name]:
                raise PlotlibValueError('figure_editor.value_type', expected=expected[name].__name__,
                                        type=type(value).__name__)
            if name == 'figsize':
                if not (isinstance(value, tuple) and len(value) == 2
                        and all(isinstance(v, (int, float)) and not isinstance(v, bool) and 0 < v < float('inf')
                                for v in value)):
                    raise PlotlibValueError('figure_editor.figsize', value=value)
            elif name in ('x_axis', 'y_axis', 'y2_axis'):
                check_axis_style(value, backend)
            elif name == 'colorbar':
                check_colorbar_style(value)
            elif name == 'cmap':
                if not isinstance(value, str) or not value:
                    raise PlotlibValueError('figure_editor.cmap', value=value)
                self._renderer({name: value})
            elif name == 'appearance':
                if value.lines is not None and value.lines.color is not None:
                    raise PlotlibValueError('plotter.lines_color')
                if value.font_size is not None and not (isinstance(value.font_size, (int, float))
                                                        and not isinstance(value.font_size, bool)
                                                        and 0 < value.font_size < float('inf')):
                    raise PlotlibValueError('figure_editor.font_size', value=value.font_size)
                self._renderer({name: value})
        except Exception as error:      # 后端构造时的异常不一定是库异常（色带名、字重等）
            raise PlotlibValueError('figure_editor.invalid', figure=self._key, target=('figure',), field=name,
                                    detail=str(error)) from error

    def _check_member(self, target: tuple, name: str, sample: int, value: Any) -> None:
        if value is None:
            return
        try:
            if name == 'rows':
                FigureMember(sample, rows=value)
            else:
                check_color(value)
        except PlotlibError as error:
            raise PlotlibValueError('figure_editor.invalid', figure=self._key, target=target, field=name,
                                    detail=str(error)) from error

    def _check_curve(self, target: tuple, name: str, value: Any, layer: Layer) -> None:
        key = self._key
        if value is None:
            return
        if name == 'label':
            if not isinstance(value, str):
                raise PlotlibValueError('figure_editor.text_type', figure=key, target=target, field=name,
                                        type=type(value).__name__)
            return
        expected = LineStyle if layer.kind == 'line' else ScatterStyle
        if type(value) is not expected:
            raise PlotlibValueError('figure_editor.style_kind', figure=key, target=target, field=name,
                                    kind=layer.kind, style=type(value).__name__)
        try:
            check_line_style(value) if isinstance(value, LineStyle) else check_scatter_style(value)
            blocked = _mapped_conflicts(value, layer)
            if blocked:                         # 映射层上由映射决定的字段（同 make_scatter_formatter）
                raise PlotlibValueError('style.scatter_mapped', fields=', '.join(blocked))
        except PlotlibError as error:
            raise PlotlibValueError('figure_editor.invalid', figure=key, target=target, field=name,
                                    detail=str(error)) from error


def _is_sample(value: object) -> bool:
    """是样品号：整数（含 NumPy 整数），不是布尔值。"""
    return isinstance(value, Integral) and not isinstance(value, (bool, np.bool_))


def _mapped_conflicts(style: Any, layer: Layer) -> list[str]:
    """映射层上不能写的样式字段：颜色映射层不能写 color、filled=False，大小映射层不能写 size（同 make_scatter_formatter）。"""
    mapping = layer.mapping
    if mapping is None or not isinstance(style, ScatterStyle):
        return []
    blocked = []
    if mapping.color is not None:
        blocked += [f'{name}={value!r}' for name, value in (('color', style.color), ('filled', style.filled))
                    if value is not None and not (name == 'filled' and value)]
    if mapping.size is not None and style.size is not None:
        blocked.append(f'size={style.size!r}')
    return blocked


def _style_unavailable(style: Any, layer: Layer) -> SkipReason | None:
    """曲线样式在这个图层上是否不再适用：样式类型和画法不对应，或写了映射决定的字段。"""
    if type(style) is not (LineStyle if layer.kind == 'line' else ScatterStyle):
        return 'kind_changed'
    return 'style_conflict' if _mapped_conflicts(style, layer) else None


def _check_pending(patch: FigurePatch) -> None:
    """第 4b、5 步才接上的字段，写了就报 NotImplementedError，不静默忽略。"""
    for name in _PENDING:
        if getattr(patch.figure, name) is not _UNSET:
            raise PlotlibNotImplementedError('figure_editor.field_pending', field=name)
    if patch.bars:
        raise PlotlibNotImplementedError('figure_editor.field_pending', field='bars')


def _edits(change: object, names: tuple[str, ...]) -> dict[str, Any]:
    """一项修改里写了的字段（不含「没改」的）。"""
    return {name: getattr(change, name) for name in names if getattr(change, name) is not _UNSET}


def _set(edits: dict[str, Any], name: str, value: Any) -> None:
    """记下一个字段的修改；``None`` 表示清除。"""
    if value is None:
        edits.pop(name, None)
    else:
        edits[name] = value
