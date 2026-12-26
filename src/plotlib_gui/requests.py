"""定义绘图表单可提交的曲线图和柱状图请求。

请求按所选数据集编号绑定输入，使用可独立于 Qt 保存和回填的设置对象。

绘图设置（``CurveRequest``、``BarRequest``）是冻结的 dataclass，字段由库现成的样式对象组成。
修改设置用 ``dataclasses.replace`` 得到新对象，旧对象不变，所以保存引用就等于保存快照。

默认值的约定：

- 具体的数值、选项（字号、分图方式、柱宽等）从库函数的签名里读（``_lib_default``），源头只有库这一份；
  新建设置时读到的值会作为明确的值存进配方，以后库的默认值变了，旧配方照原样复现。
- 样式对象默认为空（如 ``LineStyle()``），字段全为 None，表示交给库逐层决定。
- 多个元素一律用 tuple，不用 list / dict：冻结只冻住对象本身这一层。
"""

import inspect
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from plotlib.plot_spec import (AxisStyle, BarDimension, BarMode, BarStyle, ColorbarStyle, FrameStyle, Layer,
                               LegendStyle, LineStyle, Members, TickStyle)
from plotlib.plotter import DataPlotter
from plotlib.combine import CombineFormula, CombineValue, combine_formula
from plotlib.compute import Reduction
from plotlib.formula_layers import FormulaLayer
from plotlib.style import Backend


def _lib_default(func: Callable, name: str) -> Any:
    """读库函数参数 *name* 的默认值；参数不存在或没有默认值时报错，库改了签名能立刻发现。"""
    default = inspect.signature(func).parameters[name].default
    if default is inspect.Parameter.empty:
        raise TypeError(f"{func.__qualname__} 的参数 {name!r} 没有默认值")
    return default


_INIT = DataPlotter.__init__
_PLOT = DataPlotter.plot
_PLOT_BARS = DataPlotter.plot_bars

type BarErrorKind = Literal['std', 'sem']      # GUI 只开放这两种；库另外接受 {值通道: 误差通道}


@dataclass(frozen=True)
class PlotAppearanceSettings:
    """外观设置：对应 ``DataPlotter`` 构造参数中管外观的部分，曲线图和柱状图共用。"""

    cmap: str | None = _lib_default(_INIT, 'cmap')
    font_family: str | tuple[str, ...] | None = _lib_default(_INIT, 'font_family')   # None：库换成 Arial 加本机中文字体
    font_size: int = _lib_default(_INIT, 'font_size')
    font_weight: str = _lib_default(_INIT, 'font_weight')
    lines: LineStyle = LineStyle()
    frame: FrameStyle = FrameStyle()
    legend: LegendStyle = LegendStyle()
    ticks: TickStyle = TickStyle()
    plotrange: int | None = _lib_default(_INIT, 'plotrange')
    figsize: tuple[float, float] | None = _lib_default(_INIT, 'figsize')
    dpi: float = _lib_default(_INIT, 'dpi')


@dataclass(frozen=True, kw_only=True)
class _PlotRequest:
    """两种绘图设置共有的字段。``dataset_id`` 没有默认值，必须写明画哪个数据集。

    ``group_scheme`` 是按分组画图时用的分组方案名（曲线 ``by='group'``，柱状图 ``x`` 或 ``series`` 为 ``'group'``），
    按分组画时必须指明；不用分组时不起作用，可以是 None。
    """

    dataset_id: int
    backend: Backend = _lib_default(_INIT, 'backend')
    plot_appearance: PlotAppearanceSettings = PlotAppearanceSettings()
    legend_title: str | None = _lib_default(_PLOT, 'legend_title')
    group_scheme: str | None = None


@dataclass(frozen=True, kw_only=True)
class CurveRequest(_PlotRequest):
    """曲线图的设置，对应 ``DataPlotter.plot``。

    坐标轴存样式对象，回调在翻译时才用 ``make_axes_formatter`` 生成。
    ``colorbar`` 总是保留，翻译时只在有图层用了颜色映射时才传给库。
    ``accumulate`` 是 Plotly 滑块的累积开关（库里不是 ``plot`` 的参数，没有默认值可读），Matplotlib 忽略它。
    """

    layers: tuple[Layer, ...] = (Layer(_lib_default(_INIT, 'channel_x'), _lib_default(_INIT, 'channel_y')),)
    by: Members = _lib_default(_PLOT, 'by')
    merge_groups: bool = _lib_default(_PLOT, 'merge_groups')
    accumulate: bool = False    # 多页：翻页滑块累积到当前页；单页、多条曲线：加累积的曲线滑块
    colorbar: ColorbarStyle = ColorbarStyle()
    x_axis: AxisStyle = AxisStyle()
    y_axis: AxisStyle = AxisStyle()     # 左 Y 轴
    y2_axis: AxisStyle = AxisStyle()    # 右 Y 轴，只在有右侧图层时用


@dataclass(frozen=True, kw_only=True)
class BarRequest(_PlotRequest):
    """柱状图的设置，对应 ``DataPlotter.plot_bars``。

    ``reduce`` 沿用库的类型，GUI 只会填其中的字符串选项；``styles`` 是「系列键 → 柱样式」的成对 tuple。
    """

    channels: tuple[int, ...] = (_lib_default(_INIT, 'channel_y'),)
    x: BarDimension = _lib_default(_PLOT_BARS, 'x')
    series: BarDimension = _lib_default(_PLOT_BARS, 'series')
    reduce: Reduction | None = _lib_default(_PLOT_BARS, 'reduce')
    errors: BarErrorKind | None = _lib_default(_PLOT_BARS, 'errors')
    mode: BarMode = _lib_default(_PLOT_BARS, 'mode')
    width: float = _lib_default(_PLOT_BARS, 'width')
    # 系列键要么全是整数（通道号），要么全是字符串（分组名），不能混用
    styles: tuple[tuple[int, BarStyle], ...] | tuple[tuple[str, BarStyle], ...] = ()
    y_axis: AxisStyle = AxisStyle()     # 柱状图只有左轴


type PlotRequest = CurveRequest | BarRequest


def uses_groups(request: PlotRequest) -> bool:
    """这份设置是否按分组画：曲线 ``by='group'``，柱状图 ``x`` 或 ``series`` 为 ``'group'``。"""
    if isinstance(request, CurveRequest):
        return request.by == 'group'
    return 'group' in (request.x, request.series)


# ============================================================================
# 计算设置：计算窗口提交的内容，也是子数据集的配方
# ============================================================================

@dataclass(frozen=True)
class OperationStep:
    """
    用库里登记的计算（`plotlib.operations`）。

    Attributes
    ----------
    name : str
        登记名，如 ``'normalize'``、``'derivative'``。
    channels : tuple of int
        参与计算的通道（原通道号），按这个顺序交给计算。
    x : int, 'index' or None
        X 来源。整数为原通道号，``'index'`` 为每个样品从 0 起、步长为 1 的行序号。
        None 用于无需 X 的算子。
    params : tuple of (str, object)
        按表单顺序保存的算子参数，如 ``(('window', 5),)``。表单中的列表型参数保存为元组，
        例如带通滤波的一对截止频率，便于随派生记录保留同一份计算设置。
        按 X 裁行的偏移还可以是 `PointOffsets`（从点结果取，提交前换成快照）或 `PerSampleValues`（按样品的快照）。
    """

    name: str
    channels: tuple[int, ...]
    x: int | Literal['index'] | None = None
    params: tuple[tuple[str, Any], ...] = ()


@dataclass(frozen=True)
class PointOffsets:
    """
    按 X 裁行的偏移从点结果取（如起始点）：参数值写它，Session 计算前换成 `PerSampleValues` 快照。

    Attributes
    ----------
    dataset_id : int
        点结果数据集的编号，要是从计算的这个数据集算出来的。
    channel : int
        取哪个源通道的点；每个样品取第一个点的 x。
    """

    dataset_id: int
    channel: int


@dataclass(frozen=True)
class PerSampleValues:
    """
    按样品给的参数值的快照，如裁行时各样品的偏移；派生记录里存的就是它，不依赖点结果数据集还在不在。

    Attributes
    ----------
    values : tuple of (int, float or None)
        ``(样品号, 值)``，按样品顺序；None 表示没有值（如没检出起点），交给库时换成 NaN。
    source : PointOffsets or None
        快照取自哪个点结果，只用于显示来源（如目录悬停）；计算只用 *values*。手写的快照和旧记录为 None。
    """

    values: tuple[tuple[int, float | None], ...]
    source: PointOffsets | None = None


@dataclass(frozen=True)
class FormulaStep:
    """
    用单个表达式的公式（`plotlib.run_formula`），每个样品算出一列；用了 ``y`` 时每个套用的通道一列。

    ``cN`` 引用固定的原通道，``y`` 引用当前套用的通道。

    Attributes
    ----------
    text : str
        公式原文，如 ``'c1 / max(c1)'``。
    each : tuple of int or None
        公式用了 ``y`` 时套用的通道，按这个顺序；没用 ``y`` 时为 None。
    """

    text: str
    each: tuple[int, ...] | None = None


type FormulaRow = tuple[str, str] | tuple[str, str, FormulaLayer]


@dataclass(frozen=True)
class FormulaRowsStep:
    """
    用分行公式（`plotlib.run_formula`）：一行一个「变量 = 表达式」按顺序算，每个输出的变量一列。

    Attributes
    ----------
    rows : tuple of (str, str) or (str, str, str)
        各行的变量和表达式原文，按界面顺序。第三项是层，``'group'`` 每组算一次，``'all'`` 只算一次；
        不写或写 ``'sample'`` 时每个样品算一次。
    outputs : tuple of str
        明确选为结果列的变量。每次套用按这个顺序输出。
    each : tuple of int or None
        公式用了 ``y`` 时套用的通道，每个通道依次给出各个输出；没用 ``y`` 时为 None。
    """

    rows: tuple[FormulaRow, ...]
    outputs: tuple[str, ...]
    each: tuple[int, ...] | None = None


type MethodSetting = tuple[str, tuple[tuple[str, Any], ...]]        # (方法名, ((参数名, 值), ...))，多选的值是元组


@dataclass(frozen=True)
class CombineStep:
    """
    用成套方法把几个样品放在一起算（`plotlib.combine`）：样品间，或组内再接组间。

    Attributes
    ----------
    channels : tuple of int
        参与计算的通道（原通道号），逐个算，按这个顺序输出。
    value : str
        每个样品取什么，见 `plotlib.combine_formula`，如 ``'curve'``、``'max'``。
    among, within, between : (str, tuple) or None
        样品间、组内、组间的方法和参数，如 ``('pair', (('compare', 1), ('reference', 0), ('how', 'diff')))``。
        样品间单独用；组间要接在组内后面。
    feed : str or None
        组内有几个统计量时，用哪个接着算组间。
    keep : tuple of str
        还要输出的中间结果，``'value'``、``'within'``。
    """

    channels: tuple[int, ...]
    value: CombineValue = 'curve'
    among: MethodSetting | None = None
    within: MethodSetting | None = None
    between: MethodSetting | None = None
    feed: str | None = None
    keep: tuple[Literal['value', 'within'], ...] = ()


def method_setting(setting: MethodSetting | None) -> tuple[str, dict[str, Any]] | None:
    """设置里的方法和参数 → `plotlib.combine` 的写法。"""
    return None if setting is None else (setting[0], dict(setting[1]))


def combine_step_formula(step: CombineStep, x: int | Literal['index'] | None,
                         y_range: tuple[float | None, float | None] | None = None) -> CombineFormula:
    """成套方法的设置写出的分层公式，窗口显示算式、目录悬停和「转成步骤」都用它。"""
    return combine_formula(step.value, x=x, among=method_setting(step.among), within=method_setting(step.within),
                           between=method_setting(step.between), feed=step.feed, keep=step.keep, y_range=y_range)


type ComputeStep = OperationStep | FormulaStep | FormulaRowsStep | CombineStep
type ComputeScope = Literal['sample', 'among', 'group']


@dataclass(frozen=True)
class ValueRange:
    """
    几个样品放在一起算之前，先限定用哪一段。

    Attributes
    ----------
    by : {'index', 'x', 'y'}
        按行序号（从 0 数）、X 或 Y 限定。前两种把范围外的行裁掉，样品的全部通道一起裁；
        ``'y'`` 只用于成套方法，把范围外的值当缺测，行和 X 不动。
    low, high : float or None
        两端都包含，None 是不限。
    """

    by: Literal['index', 'x', 'y']
    low: float | None = None
    high: float | None = None


type GroupMembers = tuple[tuple[str, tuple[int, ...]], ...]         # ((组名, 样品号), ...)，按方案顺序


@dataclass(frozen=True)
class ComputeRequest:
    """
    一次计算的全部设置：从哪个数据集的哪些样品算、怎么算、结果列叫什么。

    子数据集的 `~plotlib_gui.records.DerivedSource.compute` 保存这份请求。
    请求记录重算所需的编号、设置和公式原文，可用于重放同一次计算。

    Attributes
    ----------
    dataset_id : int
        父数据集编号。
    samples : tuple of int or None
        参与计算的样品号，按这个顺序；None 表示全部样品（按样品号排序）。
    step : OperationStep, FormulaStep, FormulaRowsStep or CombineStep
        算子的登记名和参数，单式、分行公式的输入与输出设置，或成套方法的设置。
    title : str or None
        结果列的标题（实际单位）；None 用自动生成的标题，``''`` 表示明确不写标题。
    x : int, 'index' or None
        公式和成套方法把几个样品的曲线放在一起算时，按哪个通道核对 X，``'index'`` 是行序号；不需要时为 None。
        登记的计算用 `OperationStep.x`，不看这里。
    group_scheme : str or None
        用到分组时的分组方案名；没用到时为 None。
    groups : tuple of (str, tuple of int)
        计算时那套方案的组和成员快照。提交时留空，由 Session 按 *group_scheme* 填好再算、再存进来源；
        已经有快照时照快照算，和方案现在的样子无关。
    range : ValueRange or None
        公式和成套方法先限定用哪一段；None 是全部。登记的计算不看这一项和下面两项。
    x_tolerance : float or None
        None 不核对 X，曲线直接按行对应，只要行数相同；一个数是核对 X，每一行最多差这么多，和 X 同单位。
    scope : {'sample', 'among', 'group'} or None
        公式从哪个窗口来，决定能用哪些写法：``'sample'`` 只算单个样品，``'among'`` 能用别的样品但不能用分组，
        ``'group'`` 按组取值、只算编了组的样品。None 不限制。
    """

    dataset_id: int
    samples: tuple[int, ...] | None
    step: ComputeStep
    title: str | None = None
    x: int | Literal['index'] | None = None
    group_scheme: str | None = None
    groups: GroupMembers = ()
    range: ValueRange | None = None
    x_tolerance: float | None = None
    scope: ComputeScope | None = None

    @property
    def y_range(self) -> tuple[float | None, float | None] | None:
        """按 Y 限定时的 ``(下限, 上限)``，否则为 None。"""
        return (self.range.low, self.range.high) if self.range is not None and self.range.by == 'y' else None
