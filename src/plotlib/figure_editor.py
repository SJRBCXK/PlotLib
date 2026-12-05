"""单图编辑：一次绘图调用的记录，以及对单张图的修改队列。

`~plotlib.plotter.DataPlotter.plot` 将图层、成员、共享范围等调用记录保存在结果容器的 ``origin`` 中。
单图编辑按图键读取这份 `CurveOrigin`，依次应用修改，再用 `~plotlib.plan.plan_figure` 重画。
`~plotlib.plotter.DataPlotter.plot_bars` 保存的 `BarOrigin` 则持有批次算好的柱状图计划。
柱高、误差与类别沿用该计划，编辑器可修改整图外观、系列样式、图例文字和柱子排列。

一次「应用」得到一个 `FigurePatch`，按目标分成四组：整张图（`FigureChanges`）、成员（`MemberChanges`）、
曲线（`CurveChanges`）和柱状图系列（`BarChanges`）。每个字段有三种写法：

- 省略字段：保留队列中已有的修改。
- ``None``：清除这个字段的全部单图覆盖，沿用批次设置。
- 显式值：覆盖该字段。若值是样式对象，只合并其中已填写的字段。

要隐藏文字（轴标题、图例标题、曲线和柱系列的图例文字）时写 ``''``；图名不能为空。

用法：`FigureEditor.from_figures` 取出一张图 → `FigureEditor.apply` 校验后追加修改 →
`FigureEditor.draw` 重画，``figures.replaced`` 换进容器。`FigureEditor.undo`、`FigureEditor.restore`
管队列，`FigureEditor.state` 给编辑窗口回填，`FigureEditor.preview` 只计划不画图（批次修改前的预检）。
"""
from __future__ import annotations

from collections.abc import Sequence
from numbers import Integral
from dataclasses import dataclass, fields, replace
from enum import Enum
from typing import TYPE_CHECKING, Any, Final, Literal, cast

import numpy as np

from .backends import get_backend
from .errors import PlotlibError, PlotlibKeyError, PlotlibRuntimeError, PlotlibValueError
from .formatters import combine_formatters, make_axes_formatter
from .plan import _check_bar_layout, plan_figure
from .plot_spec import (Appearance, AxesFormatter, AxisStyle, BarSpec, BarStyle, ColorbarStyle, FigureMember,
                        FigureRef, FrameStyle, LegendStyle, LineSpec, LineStyle, ScatterSpec, ScatterStyle, TickStyle)
from .style import (check_axis_style, check_bar_style, check_color, check_colorbar_style, check_line_style,
                    check_scatter_style)

if TYPE_CHECKING:
    from .dataset import DataSet
    from .plan import SharedRanges
    from .plot_spec import (BarDimension, BarMode, CurveKind, DrawnFigure, FigureFormatter, FigureKind, Figures,
                            FigureSpec, Layer, Layout, Renderer)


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
        这批图的轴回调，例如 ``{'left': AxesFormatter, 'right': ...}`` 。保存浅拷贝。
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


@dataclass(frozen=True)
class BarOrigin:
    """
    一次 `~plotlib.plotter.DataPlotter.plot_bars` 调用的记录，单图编辑从这里取出底稿。

    柱状图不开放成员和数据，所以不记数据集，记的是批次算好的计划：柱高、误差和类别原样沿用；
    分组的颜色 ``color`` 、纹理 ``hatch`` 和批次的 *styles* 已合并在每个系列的样式里，作为隐藏快照。
    改数据或通道要重新调用 ``plot_bars``。

    Parameters
    ----------
    spec : FigureSpec
        批次画出的那张图的计划。
    series : {'sample', 'group', 'channel'}
        系列维度，和系列的键一起确定单图修改的目标。
    renderer : Renderer
        画这张图的后端。
    figsize : tuple of float
        图尺寸（英寸）。
    formatters : dict
        轴回调 ``{'left': AxesFormatter}`` 。保存浅拷贝。
    figure_formatter : callable or None
        整图回调。
    """
    spec: FigureSpec
    series: BarDimension
    renderer: Renderer
    figsize: tuple[float, float]
    formatters: dict[str, AxesFormatter]
    figure_formatter: FigureFormatter | None

    def ref(self, key: str | int) -> FigureRef:
        """
        用 ``FigureRef('bars', key)`` 表示对应柱状图的身份。

        Raises
        ------
        KeyError
            此次调用没有绘制对应图键。柱状图的唯一图键为 ``'main'`` 。
        """
        if key != self.spec.key:
            raise PlotlibKeyError('figures.unknown_key', figure=key, keys=[self.spec.key])
        return FigureRef('bars', key)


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

    柱状图只收 *figsize*、*cmap*、*appearance*、*y_axis*、*x_title*、*y_title*、*legend_title*、*name*、
    *bar_mode*、*bar_width*；*bar_mode*、*bar_width* 只用于柱状图。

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
        柱状图的并排或堆叠，规则同 ``plot_bars`` 的 *mode*。
    bar_width : float
        柱宽，规则同 ``plot_bars`` 的 *width*：单个类别的总柱宽占类别间距的比例，取值 ``(0, 1]``。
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
    color : str or tuple of int
        成员颜色，写法同 `~plotlib.plot_spec.LineStyle` 的 ``color``，作用到这个成员的所有曲线。
    """
    sample: int
    rows: Change[int | tuple[int, int]] = _UNSET
    color: Change[str | tuple] = _UNSET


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
        目标标识。整图为 ``('figure',)`` ，成员为 ``('member', 样品号)`` ，
        曲线为 ``('curve', 样品号, 图层标识)`` ，柱系列为 ``('bar', 系列维度, 原键)`` 。
    fields : tuple of str
        这一项里跳过的字段名。
    reason : str
        跳过原因的标识，供界面翻译。

        - ``'member_missing'`` 、 ``'layer_missing'`` 、 ``'series_missing'`` 表示对应目标已不在图中。
        - ``'axis_missing'`` 表示没有右轴， ``'colorbar_missing'`` 表示没有颜色映射。
        - ``'kind_changed'`` 表示图层画法变化，原样式类型不再适用。
        - ``'style_conflict'`` 表示样式字段由图层的颜色或大小映射决定。
        - ``'members_invalid'`` 表示样品不在数据集中，或多个图层对应了多个成员。
    """
    index: int
    target: tuple
    fields: tuple[str, ...]
    reason: SkipReason


# ══════════════════════════════════════════════
# 单图编辑器
# ══════════════════════════════════════════════

_BAR_ONLY = ('bar_mode', 'bar_width')                  # 只用于柱状图的整张图字段
_NOT_FOR_BARS = ('members', 'x_axis', 'y2_axis', 'y2_title', 'colorbar')    # 柱状图不开放的整张图字段

_MERGED = ('appearance', 'x_axis', 'y_axis', 'y2_axis', 'colorbar')    # 按字段合并的整张图字段
_MEMBER_CHECKS = ('plan.members_empty', 'plan.members_duplicate', 'plan.member_unknown',
                  'plan.layers_single_member')     # 单图核心对成员表的检查，报错时定位到 members 字段
_COLORBAR_CHECKS = ('plan.color_log_nonpositive', 'plan.color_limits_order')   # 单图核心对最终颜色条的检查

_TEXTS = ('x_title', 'y_title', 'y2_title', 'legend_title')     # 可以写 '' 隐藏的文字
_AXIS_TITLES = ('x_title', 'y_title', 'y2_title')     # 交给单图核心时去掉 _title 后缀


@dataclass(frozen=True)
class EditPlan:
    """重放修改队列后的绘图计划，供重画前检查。

    Attributes
    ----------
    spec : FigureSpec
        用于渲染目标图的计划。
    skipped : tuple of SkippedChange
        本次重放中暂时无法应用的修改，包含各自的队列索引。
    """
    spec: FigureSpec
    skipped: tuple[SkippedChange, ...]


@dataclass(frozen=True)
class EditResult:
    """`FigureEditor.draw` 生成的单图结果。

    Attributes
    ----------
    drawn : DrawnFigure
        新绘制的图，可用 `~plotlib.plot_spec.Figures.replaced` 换入结果容器。
    skipped : tuple of SkippedChange
        本次重放中暂时无法应用的修改。
    """
    drawn: DrawnFigure
    skipped: tuple[SkippedChange, ...]


@dataclass(frozen=True)
class FieldState:
    """用于回填的单个字段状态。

    Attributes
    ----------
    value : object
        当前有效值。样式字段为合并后的值，轴样式只反映单图覆盖。
    edited : bool
        该字段是否存在单图覆盖。部分样式字段覆盖也记为 ``True``。
    """
    value: Any
    edited: bool


@dataclass(frozen=True)
class CurveState:
    """单条曲线的回填值。

    Attributes
    ----------
    sample : int
        样品号。
    layer : str
        图层标识。与样品号一起标识曲线。
    kind : {'line', 'scatter'}
        折线或散点。
    style : FieldState
        当前曲线样式及覆盖状态。
    label : FieldState
        当前图例文字及覆盖状态。空字符串表示隐藏。
    """
    sample: int
    layer: str
    kind: CurveKind
    style: FieldState
    label: FieldState


@dataclass(frozen=True)
class BarState:
    """单个柱状图系列的回填值。

    Attributes
    ----------
    series : {'sample', 'group', 'channel'}
        系列维度。
    key : int or str
        样品号、组名或通道号，与系列维度一起标识目标。
    style : FieldState
        当前系列样式及覆盖状态。
    label : FieldState
        当前图例文字及覆盖状态。空字符串表示隐藏。
    """
    series: BarDimension
    key: int | str
    style: FieldState
    label: FieldState


@dataclass(frozen=True)
class EditState:
    """
    `FigureEditor.state` 的结果，给编辑窗口回填。

    Parameters
    ----------
    figure : dict
        ``{字段名: FieldState}``，字段同 `FigureChanges` 里这种图适用的字段：曲线图不含 *bar_mode*、*bar_width*，
        柱状图只含它开放的字段（见 `FigureChanges`）。
        轴的有效值只含单图修改：批次的轴设置已经是回调，库看不到原值，由调用方自己合并显示。
        隐藏的文字（图例标题、轴标题）有效值是 ``''``。
    members : dict
        ``{样品号: {'rows': FieldState, 'color': FieldState}}``；沿用批次时行数是批次的 *plotrange*，颜色是组颜色。
        柱状图为空。
    curves : tuple of CurveState
        每条曲线，按绘制顺序；柱状图为空。
    bars : tuple of BarState
        柱状图的每个系列，按绘制顺序；样式的有效值是批次样式合并单图修改后的结果。曲线图为空。
    """
    figure: dict[str, FieldState]
    members: dict[int, dict[str, FieldState]]
    curves: tuple[CurveState, ...]
    bars: tuple[BarState, ...] = ()


@dataclass
class _Resolved:
    """依次应用队列之后的结果：成员表、生效的整张图修改、每条曲线和每个柱状图系列的修改、跳过清单。"""
    members: tuple[FigureMember, ...]
    figure: dict[str, Any]
    curves: dict[tuple[int, str], dict[str, Any]]
    skipped: list[SkippedChange]
    bars: dict[int | str, dict[str, Any]]


class FigureEditor:
    """
    编辑结果容器里的一张图：管理这张图的修改队列，从批次的底稿依次应用后重画。

    曲线图的底稿是调用记录 `CurveOrigin` 里这张图的成员、图层和共享范围，重画走单图核心
    `~plotlib.plan.plan_figure`；柱状图的底稿是 `BarOrigin` 里批次算好的计划，只换系列的样式、图例文字和
    柱子的排列，柱高、误差和类别沿用批次。重画沿用批次的渲染参数和回调，再应用尺寸、样式等单图覆盖。
    修改队列保存值及目标标识。脚本提供的原生回调保留在绘图调用记录中。

    Plotly 多页时，编辑某一页后用 ``figures.replaced`` 换进容器，再调
    `~plotlib.backends.plotly_backend.PlotlyFigures.add_page_slider` 重新合成。
    独立翻页保留各页的设置。单页修改让整图设置与其他页不兼容时，累积模式抛出
    ``figures.page_mismatch``。修改后的独立图仍可查看或导出。

    Parameters
    ----------
    origin : CurveOrigin or BarOrigin
        画这张图的那次调用的记录。
    key : str or int
        图键。
    patches : sequence of FigurePatch, optional
        已有的修改队列，按原顺序载入。重放时检查目标是否仍适用。

    Examples
    --------
    >>> figures = DataPlotter(data).plot(by='sample')
    >>> editor = FigureEditor.from_figures(figures, 0)
    >>> editor.apply(FigurePatch(members=(MemberChanges(sample=0, rows=(2, 8)),)))
    >>> figures = figures.replaced(0, editor.draw().drawn)

    柱状图把第一个通道的系列换成红色、改成堆叠：

    >>> bars = DataPlotter(data).plot_bars([1, 2], reduce='mean')
    >>> editor = FigureEditor.from_figures(bars, 'main')
    >>> editor.apply(FigurePatch(figure=FigureChanges(bar_mode='stack'),
    ...                          bars=(BarChanges(series='channel', key=1, style=BarStyle(color='red')),)))
    """

    def __init__(self, origin: CurveOrigin | BarOrigin, key: str | int, patches: Sequence[FigurePatch] = ()):
        self._origin = origin
        self._key = key
        self._patches = tuple(patches)

    @classmethod
    def from_figures(cls, figures: Figures, key: str | int, patches: Sequence[FigurePatch] = ()) -> FigureEditor:
        """
        从结果容器的绘图调用记录创建单图编辑器。

        Parameters
        ----------
        figures : Figures
            由 ``DataPlotter.plot()`` 或 ``DataPlotter.plot_bars()`` 生成的结果容器。
        key : str or int
            目标图键。
        patches : sequence of FigurePatch, optional
            已有的修改队列，可从另一个编辑器的 ``patches`` 读取。

        Returns
        -------
        FigureEditor
            持有目标图的绘图记录和待重放的修改队列。

        Raises
        ------
        ValueError
            容器没有可用的绘图调用记录。
        KeyError
            容器里没有图 *key*。
        """
        origin = figures.origin
        if not isinstance(origin, (CurveOrigin, BarOrigin)):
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
        """重放队列并返回 `EditPlan`，供实际渲染前检查计划和跳过项。"""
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
            'figsize': figure.get('figsize', origin.figsize),
            'cmap': renderer.cmap_name,
            'appearance': renderer.appearance,
            'y_axis': figure.get('y_axis', AxisStyle()),
            'x_title': spec.x_unit,
            'y_title': spec.y_unit,
            'legend_title': spec.legend_title or '',
            'name': spec.name,
        }
        if isinstance(origin, BarOrigin):
            bars = [curve for curve in spec.curves if isinstance(curve, BarSpec)]
            effective.update(bar_mode=bars[0].mode, bar_width=bars[0].width)
            series = tuple(BarState(origin.series, bar.key,
                                    FieldState(bar.style, 'style' in resolved.bars.get(bar.key, {})),
                                    FieldState(bar.label or '', 'label' in resolved.bars.get(bar.key, {})))
                           for bar in bars)
            return EditState(figure=_field_states(effective, figure), members={}, curves=(), bars=series)
        effective.update(members=tuple(member.sample for member in resolved.members),
                         x_axis=figure.get('x_axis', AxisStyle()), y2_axis=figure.get('y2_axis', AxisStyle()),
                         y2_title=spec.y2_unit, colorbar=spec.colorbar)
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
        return EditState(figure=_field_states(effective, figure), members=members, curves=tuple(curves))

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
        先应用全部整张图的修改定下成员，再应用成员和曲线（柱状图是系列）的修改。按字段合并的字段，合并后的值也要合法。
        目标或字段和图的种类不符（柱状图写了成员，曲线图写了柱状图的字段）时总是报错：队列按图的身份存，不会混进来。
        """
        figure: dict[str, Any] = {}
        skipped: list[SkippedChange] = []
        origin = self._origin
        for index, patch in enumerate(patches):
            must_exist = strict is not None and index >= strict
            for field in fields(FigureChanges):
                name, value = field.name, getattr(patch.figure, field.name)
                if value is _UNSET:
                    continue
                if name in _BAR_ONLY or name in _NOT_FOR_BARS:
                    self._check_kind(('figure',), name, for_bars=name in _BAR_ONLY)
                reason = None if isinstance(origin, BarOrigin) else self._figure_unavailable(name, value)
                if reason is not None and not must_exist:
                    skipped.append(SkippedChange(index, ('figure',), (name,), reason))
                    continue
                self._check_figure(name, value)
                if name in _MERGED and value is not None and name in figure:
                    value = figure[name].updated(value)                 # 样式按字段合并
                    self._check_figure(name, value)                     # 合并出的组合也要合法
                _set(figure, name, value)
        if isinstance(origin, BarOrigin):
            return self._resolve_bars(origin, patches, strict, figure, skipped)

        base = origin.members[self._key]
        members = self._members(figure.get('members', tuple(member.sample for member in base)))
        present = {member.sample for member in members}
        layers = {layer.id: layer for layer in origin.layers}
        member_edits: dict[int, dict[str, Any]] = {}
        curve_edits: dict[tuple[int, str], dict[str, Any]] = {}
        for index, patch in enumerate(patches):
            must_exist = strict is not None and index >= strict
            for bar in patch.bars:
                self._check_kind(('bar', bar.series, bar.key), next(iter(_edits(bar, ('style', 'label'))), ''),
                                 for_bars=True)
            for change in patch.members:
                edits = _edits(change, ('rows', 'color'))
                target = ('member', change.sample)
                if not _has(present, change.sample):
                    self._skip(skipped, index, target, edits, 'member_missing', must_exist)
                    continue
                for name, value in edits.items():
                    self._check_member(target, name, change.sample, value)
                    _set(member_edits.setdefault(change.sample, {}), name, value)
            for change in patch.curves:
                edits = _edits(change, ('style', 'label'))
                target = ('curve', change.sample, change.layer)
                layer = layers.get(change.layer)
                if layer is None or not _has(present, change.sample):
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
        return _Resolved(members=members, figure=figure, curves=curve_edits, skipped=skipped, bars={})

    def _resolve_bars(self, origin: BarOrigin, patches: tuple[FigurePatch, ...], strict: int | None,
                      figure: dict[str, Any], skipped: list[SkippedChange]) -> _Resolved:
        """柱状图：应用系列的修改。目标是「系列维度 + 原键」，批次换了通道或系列维度后，旧修改的目标可能不在。"""
        present = {bar.key for bar in origin.spec.curves if isinstance(bar, BarSpec)}
        bar_edits: dict[int | str, dict[str, Any]] = {}
        for index, patch in enumerate(patches):
            must_exist = strict is not None and index >= strict
            for member in patch.members:
                self._check_kind(('member', member.sample), next(iter(_edits(member, ('rows', 'color'))), ''),
                                 for_bars=False)
            for curve in patch.curves:
                self._check_kind(('curve', curve.sample, curve.layer), next(iter(_edits(curve, ('style', 'label'))), ''),
                                 for_bars=False)
            for change in patch.bars:
                edits = _edits(change, ('style', 'label'))
                target = ('bar', change.series, change.key)
                if change.series != origin.series or not _has(present, change.key):
                    self._skip(skipped, index, target, edits, 'series_missing', must_exist)
                    continue
                own = bar_edits.setdefault(change.key, {})
                for name, value in edits.items():
                    self._check_bar(target, name, value)
                    if name == 'style' and value is not None and 'style' in own:
                        value = own['style'].updated(value)         # 样式按字段合并
                    _set(own, name, value)
        return _Resolved(members=(), figure=figure, curves={}, skipped=skipped, bars=bar_edits)

    def _check_kind(self, target: tuple, field: str, *, for_bars: bool) -> None:
        """修改和图的种类不符时报错：*for_bars* 表示这个目标或字段只用于柱状图，否则表示柱状图不开放它。"""
        bars = isinstance(self._origin, BarOrigin)
        if for_bars and not bars:
            raise PlotlibValueError('figure_editor.bars_only', figure=self._key, target=target, field=field)
        if not for_bars and bars:
            raise PlotlibValueError('figure_editor.not_for_bars', figure=self._key, target=target, field=field)

    @property
    def _curves(self) -> CurveOrigin:
        """曲线图的调用记录：只在曲线图的路径上用（柱状图写了这些字段已由 `_check_kind` 报错）。"""
        return cast(CurveOrigin, self._origin)

    def _members(self, samples: tuple[int, ...]) -> tuple[FigureMember, ...]:
        """成员表：原来的成员带着批次的隐藏快照，新成员没有快照（色带位置由单图核心按本图排名补）。"""
        base = {member.sample: member for member in self._curves.members[self._key]}
        return tuple(base.get(int(sample), FigureMember(int(sample))) for sample in samples)

    def _figure_unavailable(self, name: str, value: Any) -> SkipReason | None:
        """整张图的修改在这批图上是否不再适用（批次改了结构）：没有右轴、没有颜色映射、成员不合法。"""
        if value is None:
            return None
        origin = self._curves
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
        柱状图不重新计划，见 `_plan_bars`。
        """
        origin, figure = self._origin, resolved.figure
        if isinstance(origin, BarOrigin):
            return _plan_bars(origin.spec, resolved)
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
        elif name in ('y2_axis', 'y2_title') and not any(layer.side == 'right' for layer in self._curves.layers):
            raise PlotlibValueError('figure_editor.no_right_axis', figure=key, target=target, field=name)
        elif name == 'colorbar' and self._curves.colorbar is None and self._curves.ranges.colorbar is None:
            raise PlotlibValueError('figure_editor.no_colorbar', figure=key, target=target, field=name)
        if name in ('figsize', 'cmap', 'appearance', 'x_axis', 'y_axis', 'y2_axis', 'colorbar'):
            self._check_render(name, value)
        elif name in _BAR_ONLY:             # 规则同 plot_bars 的 mode、width
            try:
                _check_bar_layout(value if name == 'bar_mode' else 'group', value if name == 'bar_width' else 1)
            except PlotlibError as error:
                raise PlotlibValueError('figure_editor.invalid', figure=key, target=target, field=name,
                                        detail=str(error)) from error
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

    def _check_bar(self, target: tuple, name: str, value: Any) -> None:
        """柱状图系列：样式要是合法的 `~plotlib.plot_spec.BarStyle`，图例文字要是字符串。"""
        key = self._key
        if value is None:
            return
        if name == 'label':
            if not isinstance(value, str):
                raise PlotlibValueError('figure_editor.text_type', figure=key, target=target, field=name,
                                        type=type(value).__name__)
            return
        try:
            if type(value) is not BarStyle:
                raise PlotlibValueError('figure_editor.value_type', expected='BarStyle', type=type(value).__name__)
            check_bar_style(value)
        except PlotlibError as error:
            raise PlotlibValueError('figure_editor.invalid', figure=key, target=target, field=name,
                                    detail=str(error)) from error


def _plan_bars(spec: FigureSpec, resolved: _Resolved) -> FigureSpec:
    """
    柱状图：把系列的样式（按字段合并在批次样式之上）、图例文字、并排或堆叠、柱宽和整张图的文字换进批次的计划。
    柱高、误差和类别原样沿用。图例文字、图例标题写 ``''`` 换成不显示。
    """
    figure = resolved.figure
    layout = {name.removeprefix('bar_'): figure[name] for name in _BAR_ONLY if name in figure}
    curves = []
    for bar in spec.curves:
        assert isinstance(bar, BarSpec)
        own = resolved.bars.get(bar.key, {})
        changes = dict(layout)
        if 'style' in own:
            changes['style'] = bar.style.updated(own['style'])
        if 'label' in own:
            changes['label'] = own['label'] or None
        curves.append(replace(bar, **changes))
    legend_title = (figure['legend_title'] or None) if 'legend_title' in figure else spec.legend_title
    return replace(spec, curves=curves, legend_title=legend_title, name=figure.get('name', spec.name),
                   x_unit=figure.get('x_title', spec.x_unit), y_unit=figure.get('y_title', spec.y_unit))


def _field_states(effective: dict[str, Any], figure: dict[str, Any]) -> dict[str, FieldState]:
    """回填的整张图字段：按 `FigureChanges` 的字段顺序，标出哪些来自单图修改。"""
    return {field.name: FieldState(effective[field.name], field.name in figure)
            for field in fields(FigureChanges) if field.name in effective}


def _is_sample(value: object) -> bool:
    """是样品号：整数（含 NumPy 整数），不是布尔值。"""
    return isinstance(value, Integral) and not isinstance(value, (bool, np.bool_))


def _has(present: set, key: object) -> bool:
    """目标的样品号或系列键在这张图里。布尔值不算（True == 1，但不是图里的键），口径同 `_is_sample`。"""
    return not isinstance(key, (bool, np.bool_)) and key in present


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


def _edits(change: object, names: tuple[str, ...]) -> dict[str, Any]:
    """一项修改里写了的字段（不含「没改」的）。"""
    return {name: getattr(change, name) for name in names if getattr(change, name) is not _UNSET}


def _set(edits: dict[str, Any], name: str, value: Any) -> None:
    """记下一个字段的修改；``None`` 表示清除。"""
    if value is None:
        edits.pop(name, None)
    else:
        edits[name] = value
