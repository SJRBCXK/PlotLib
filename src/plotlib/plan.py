"""根据成员和图层生成单图计划，并计算绘图所需的共享映射范围。

`plan_figure` 取每个成员（`~plotlib.plot_spec.FigureMember`）的数据，按图层（`~plotlib.plot_spec.Layer`）
生成曲线（`~plotlib.plot_spec.LineSpec`、`~plotlib.plot_spec.ScatterSpec`），组装成
`~plotlib.plot_spec.FigureSpec`，记录轴单位、负号轴、版式、图例标题和颜色条。
Matplotlib 和 Plotly 共用这里的取数和配色规则，渲染时再应用版式预设和格式化回调。

一批图共用的映射范围（`SharedRanges`：尺寸映射的原始值边界、颜色条范围）也在这里计算和应用：
批次（`~plotlib.batch`）按全部图统一计算，单图重画时沿用。按组或样品分图在 `~plotlib.batch`。

另有取数函数（`get_xy_data`、`get_column_data`、`sample_name`、`channel_unit`）和 `color_positions`。
"""
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from numbers import Integral, Real
from typing import Any, Literal, cast

import numpy as np

from .dataset import DataSet, _as_real
from .errors import PlotlibRuntimeError, PlotlibTypeError, PlotlibValueError
from .plot_spec import (DEFAULT_COLORBAR, Axis, BarMode, ColorbarStyle, Curve, FigureMember, FigureSpec, Layer, Layout,
                        LineSpec, LineStyle, Members, ScatterMap, ScatterSpec, ScatterStyle)
from .style import NO_MARKER, check_colorbar_style


def color_positions(sample_idx):
    """
    按样品号排名算出每个样品在色带上的位置。

    去重、排序后，第 i 个样品的位置是 ``i / 样品数``，取值在 [0, 1) 之间。
    样品号不连续时（如 0、5、9）也不会越界或重色。

    Parameters
    ----------
    sample_idx : iterable of int
        样品号，可以重复（如 ``DataSet.sample_idx`` 每列一个）。

    Returns
    -------
    dict
        ``{样品号: 色带位置}``。

    Examples
    --------
    >>> color_positions([0, 0, 5, 5, 9, 9])
    {0: 0.0, 5: 0.3333333333333333, 9: 0.6666666666666666}
    """
    # 先算一次排好序的去重样品号：迭代器只能读一遍，每个样品也不必重算一遍集合
    samples = sorted(set(sample_idx))
    return {sample: i / len(samples) for i, sample in enumerate(samples)}


def get_xy_data(dataset: DataSet, sample_idx: int, channel_x: int, channel_y: int,
                neglog_x: bool = False, neglog_y: bool = False, plotrange: int | None = None, *,
                positions: Mapping[tuple[int, int], int] | None = None):
    """
    取出一个样品的 X、Y 两列数据和它们的名字、单位。

    Parameters
    ----------
    dataset : DataSet
        数据集。
    sample_idx : int
        样品号。
    channel_x, channel_y : int
        X、Y 的通道号（样品内的列序号）。
    neglog_x, neglog_y : bool, default: False
        是否对这一列取绝对值。这里只处理数据，刻度文字补负号由后端负责。
    plotrange : int, optional
        只取前 *plotrange* 行；None 取全部。
    positions : Mapping, optional
        列位置索引，见 `get_column_data`。

    Returns
    -------
    tuple
        ``(x, y, x_label, y_label, x_unit, y_unit)``：两列数据、两列的名字（样品名）、两列的单位。

    Raises
    ------
    RuntimeError
        数据集里没有这个样品的这个通道。
    ValueError
        这一列是复数（``plan.complex``）。虚部全是 0 的列按实数取。
    """
    def read(channel: int) -> tuple[np.ndarray, str, str]:
        column, label, unit = get_column_data(dataset, sample_idx, channel, plotrange, positions=positions)
        real = _as_real(column)
        if real is None:
            raise PlotlibValueError('plan.complex', sample=sample_idx, channel=channel, unit=unit)
        return real, label, unit

    Row_x, x_label, x_unit = read(channel_x)
    Row_y, y_label, y_unit = read(channel_y)

    if neglog_x:
        Row_x = np.abs(Row_x)
    if neglog_y:
        Row_y = np.abs(Row_y)

    return Row_x, Row_y, x_label, y_label, x_unit, y_unit


def get_column_data(dataset: DataSet, sample_idx: int, channel_idx: int, plotrange: int | None = None, *,
                    positions: Mapping[tuple[int, int], int] | None = None):
    """
    按样品号和通道号读取一列。

    Parameters
    ----------
    dataset : DataSet
        源数据集。
    sample_idx, channel_idx : int
        样品号和样品内的通道号。
    plotrange : int, optional
        返回的最大行数。``None`` 表示全部行。
    positions : Mapping, optional
        当前数据集经校验的列位置索引。默认读取 ``dataset.column_positions``。
        当数据集结构固定时，可为多次读取传入同一个索引。

    Returns
    -------
    tuple
        ``(数值视图, 列名, 单位)``。

    Raises
    ------
    RuntimeError
        样品或通道不存在，或数据集未通过校验。
    """
    if positions is None:
        positions = dataset.column_positions
    try:
        position = positions[(sample_idx, channel_idx)]
    except KeyError:
        raise PlotlibRuntimeError('plan.column_missing', sample=sample_idx, channel=channel_idx) from None
    return dataset.data[:plotrange, position], dataset.names[position], dataset.units[position]


def sample_name(dataset: DataSet, sample_idx: int, *,
                positions: Mapping[tuple[int, int], int] | None = None) -> str:
    """
    以样品的通道 0 所在列的名称作为样品名。*positions* 的用法见 `get_column_data`。

    Raises
    ------
    RuntimeError
        数据集里没有这个样品。
    """
    if positions is None:
        positions = dataset.column_positions
    try:
        return dataset.names[positions[(sample_idx, 0)]]
    except KeyError:
        raise PlotlibRuntimeError('plan.sample_missing', sample=sample_idx) from None


def channel_unit(dataset: DataSet, channel_idx: int) -> str:
    """
    返回通道单位，用作轴标题。校验数据集后，读取该通道首列的单位。

    Raises
    ------
    RuntimeError
        数据集里没有这个通道。
    """
    try:
        return dataset.units[dataset.ensure_updated().channel_idx.index(channel_idx)]
    except ValueError:
        raise PlotlibRuntimeError('plan.channel_not_found', channel=channel_idx) from None


# ============================================================================
# 绘图计划
# ============================================================================

@dataclass(frozen=True)
class SharedRanges:
    """一批图共用的映射范围：批量包装按全部图统一计算，单图重画时沿用。"""
    sizes: tuple[tuple[float, float] | None, ...]
    """按图层顺序，尺寸映射原始值的 (最小, 最大)；该图层不映射尺寸或没有可画的点时为 None。"""
    colorbar: ColorbarStyle | None
    """补好范围和标题的颜色条；没有颜色映射时为 None。"""


_BY: tuple[Members, ...] = ('all', 'group', 'sample')
_SIDES: tuple[Axis, ...] = ('left', 'right')


def plan_figure(dataset: DataSet, layers: Sequence[Layer], members: Sequence[FigureMember], *,
                key: str | int, name: str | None = None, layout: Layout, plotrange: int | None = None,
                legend_title: str | None = 'auto', colorbar: ColorbarStyle | None = None,
                ranges: SharedRanges | None = None, titles: Mapping[str, str] | None = None,
                curve_styles: Mapping[tuple[int, str], LineStyle | ScatterStyle] | None = None,
                curve_labels: Mapping[tuple[int, str], str | None] | None = None) -> FigureSpec:
    """
    按成员表和图层生成一张图的计划。分组样式已保存在成员数据中。

    批量包装逐张调用的就是这里的两步（生成曲线、组装成图），所以给同样的成员和范围、不给单图设置时，
    结果和批量计划里的那张图逐字段相同。单图编辑（`~plotlib.figure_editor.FigureEditor`）把修改队列
    翻译成成员表和下面几个单图设置后调用这里。

    曲线的颜色：单条曲线的样式 > 成员颜色 > 组颜色（成员的隐藏快照）> 色带位置。
    成员没有色带位置、而同图其他成员有时（单图里新加的成员），按本图样品号的排名补上。

    Parameters
    ----------
    dataset : DataSet
        数据集。
    layers : sequence of Layer
        绘制的图层，规则同 `~plotlib.batch.plan_figures`。
    members : sequence of FigureMember
        这张图的成员，按绘制顺序。
    key : str or int
        图键。
    name : str, optional
        图名，替换图例标题里的 ``'{name}'``。
    layout : {'multiline', 'xy', 'dual_y'}
        版式。
    plotrange, legend_title
        同 `~plotlib.batch.plan_figures`。
    colorbar : ColorbarStyle, optional
        颜色条外观。给了 *ranges* 时按字段叠在共享范围的颜色条上（没写范围就沿用共享范围）；
        没给时同 `~plotlib.batch.plan_figures`。
    ranges : SharedRanges, optional
        沿用的共享范围（批量计划给出的）。省略时按这张图自己的点计算。
    titles : mapping, optional
        轴标题 ``{'x' | 'y' | 'y2': 文字}``，替换默认的通道单位；没有右侧图层时 ``'y2'`` 不起作用。
    curve_styles : mapping, optional
        ``{(样品号, 图层标识): 样式}``，按字段叠在这条曲线的样式上，样式类型要和图层画法一致。
    curve_labels : mapping, optional
        ``{(样品号, 图层标识): 图例文字}``，替换默认的图例文字；None 表示这条曲线不进图例。

    Returns
    -------
    FigureSpec
        这张图的计划。

    Raises
    ------
    ValueError
        没有成员；成员里样品重复，或样品不在数据集里；画多个图层的图有多个成员。
    """
    layers = list(layers)
    _check_layers(layers, 'sample', False, auto_ids=True)       # 'sample'：允许多个图层，成员数由 _check_members 管
    layers = _with_ids(layers)
    _check_members(dataset, layers, members, key)
    column_index = dataset.column_positions
    axes = _figure_axes(dataset, layers)
    curves = _plan_curves(dataset, layers, members, plotrange=plotrange, positions=column_index,
                          styles=curve_styles or {}, labels=curve_labels or {})
    figure = _assemble(key, curves, name, layers, layout=layout, legend_title=legend_title, axes=axes,
                       titles=titles or {})
    if ranges is None:
        ranges = _shared_ranges([figure], layers, _check_colorbar(layers, colorbar), dataset)
    elif colorbar is not None and ranges.colorbar is not None:
        ranges = replace(ranges, colorbar=_overlay_colorbar(ranges.colorbar, colorbar))
    _apply_ranges([figure], layers, ranges)
    if ranges.colorbar is not None:
        _check_final_colorbar(figure, layers, ranges.colorbar, dataset)
    return figure


def _overlay_colorbar(shared: ColorbarStyle, change: ColorbarStyle) -> ColorbarStyle:
    """单图的颜色条修改按字段叠在共享范围的颜色条上；范围里没写（None）的那端沿用共享范围。"""
    merged = shared.updated(change)
    if change.limits is not None and shared.limits is not None:
        low, high = change.limits
        shared_low, shared_high = shared.limits
        merged = replace(merged, limits=(cast(float, shared_low if low is None else low),       # 共享范围已补好两端
                                         cast(float, shared_high if high is None else high)))
    return merged


def _check_final_colorbar(figure: FigureSpec, layers: list[Layer], colorbar: ColorbarStyle,
                          dataset: DataSet) -> None:
    """
    单图最终的颜色条：范围下限小于上限，外观合法；对数色标时本图所有颜色映射的点都要大于 0
    （单图加了新成员或改成对数时，批量计划的检查管不到）。
    """
    check_colorbar_style(colorbar)
    low, high = colorbar.limits or (None, None)
    if low is not None and high is not None and not low < high:
        raise PlotlibValueError('plan.color_limits_order', low=low, high=high)
    if colorbar.scale != 'log':
        return
    for layer, curves in zip(layers, _layer_curves([figure], len(layers))):
        if layer.mapping is None or layer.mapping.color is None:
            continue
        values = [curve.colors for curve in curves if isinstance(curve, ScatterSpec) and curve.colors is not None]
        if any((column <= 0).any() for column in values):
            raise PlotlibValueError('plan.color_log_nonpositive', channel=layer.mapping.color,
                                    unit=channel_unit(dataset, layer.mapping.color))


def _check_members(dataset: DataSet, layers: list[Layer], members: Sequence[FigureMember], key: str | int) -> None:
    """单图检查：至少一个成员，样品不重复且在数据集里；画多个图层的图只能有一个成员。"""
    if not members:
        raise PlotlibValueError('plan.members_empty', figure=key)
    samples = [member.sample for member in members]
    duplicates = [sample for sample in samples if samples.count(sample) > 1]
    if duplicates:
        raise PlotlibValueError('plan.members_duplicate', figure=key, sample=duplicates[0])
    known = set(dataset.sample_idx)
    unknown = [sample for sample in samples if sample not in known]
    if unknown:
        raise PlotlibValueError('plan.member_unknown', figure=key, sample=unknown[0])
    if len(layers) > 1 and len(members) > 1:
        raise PlotlibValueError('plan.layers_single_member', figure=key)


def _channels(layer: Layer) -> tuple[int, int]:
    """图层的 (X 通道, Y 通道)；没写时报错（``DataPlotter.plot`` 会先补成构造时的通道）。"""
    if layer.x is None or layer.y is None:
        raise PlotlibValueError('plan.layer_channels', layer=layer)
    return layer.x, layer.y


def _check_layers(layers: list[Layer], by: str, merge_groups: bool, *, auto_ids: bool = False) -> None:
    """
    在取数前校验分图方式、图层组合及各坐标轴的负对数设置。
    """
    if not layers:
        raise PlotlibValueError('plan.layers_empty')
    if by not in _BY:
        raise PlotlibValueError('plan.by_unknown', value=by)
    if merge_groups and by != 'group':
        raise PlotlibValueError('plan.merge_groups_by', value=by)
    for layer in layers:
        _channels(layer)
        if layer.kind not in _KINDS:
            raise PlotlibValueError('plan.kind_unknown', value=layer.kind)
        if layer.side not in _SIDES:
            raise PlotlibValueError('plan.side_unknown', value=layer.side)
        if layer.mapping is not None:
            if layer.kind != 'scatter':
                raise PlotlibValueError('plan.mapping_not_scatter', kind=layer.kind)
            _check_mapping(layer.mapping)
    if sum(_maps_color(layer) for layer in layers) > 1:
        raise PlotlibValueError('plan.color_maps_multiple')
    if not any(layer.side == 'left' for layer in layers):
        raise PlotlibValueError('plan.left_layer_required')
    if len(layers) > 1 and by != 'sample':
        raise PlotlibValueError('plan.layers_by', value=by)
    if len({layer.neglog_x for layer in layers if layer.side == 'left'}) > 1:
        raise PlotlibValueError('plan.neglog_x_mismatch')
    for side in _SIDES:
        if len({layer.neglog_y for layer in layers if layer.side == side}) > 1:
            raise PlotlibValueError('plan.neglog_y_mismatch', side=side)
    _check_layer_ids(layers, auto_ids=auto_ids)


def _check_layer_ids(layers: list[Layer], *, auto_ids: bool = False) -> None:
    """
    自己写的图层标识：是字符串、不为空、不以 '#' 开头（留给库按位置补的），同一次绘图里不重复。
    *auto_ids* 为真时允许库补过的 '#' 标识（单图核心收到的是调用记录里补好标识的图层）。
    """
    seen = set()
    for layer in layers:
        if layer.id is None:
            continue
        if not isinstance(layer.id, str):
            raise PlotlibTypeError('plan.layer_id_type', type=type(layer.id).__name__)
        if not layer.id or (layer.id.startswith('#') and not auto_ids):
            raise PlotlibValueError('plan.layer_id_invalid', id=layer.id)
        if layer.id in seen:
            raise PlotlibValueError('plan.layer_id_duplicate', id=layer.id)
        seen.add(layer.id)


def _with_ids(layers: Sequence[Layer]) -> list[Layer]:
    """没写标识的图层按位置补成 '#0'、'#1'……，写了的原样保留。"""
    return [layer if layer.id is not None else replace(layer, id=f'#{i}') for i, layer in enumerate(layers)]


def _maps_color(layer: Layer) -> bool:
    """这个图层是否把某个通道映射成颜色。"""
    return layer.mapping is not None and layer.mapping.color is not None


def _check_mapping(mapping: ScatterMap) -> None:
    """校验散点映射：类型、至少一个通道、通道号是整数、``size_range`` 是两个有限正数且下限不大于上限。"""
    if not isinstance(mapping, ScatterMap):
        raise PlotlibTypeError('plan.mapping_type', type=type(mapping).__name__)
    if mapping.color is None and mapping.size is None:
        raise PlotlibValueError('plan.mapping_empty')
    for name in ('color', 'size'):
        channel = getattr(mapping, name)
        if channel is not None and (not isinstance(channel, Integral) or isinstance(channel, bool)):
            raise PlotlibTypeError('plan.mapping_channel_type', name=name, value=channel)
    size_range = mapping.size_range
    if not isinstance(size_range, (tuple, list)) or len(size_range) != 2:
        raise PlotlibValueError('plan.size_range_shape', value=size_range)
    if not all(isinstance(d, Real) and not isinstance(d, bool) for d in size_range):
        raise PlotlibTypeError('plan.size_range_type', value=size_range)
    low, high = size_range
    if not (math.isfinite(low) and math.isfinite(high) and 0 < low <= high):
        raise PlotlibValueError('plan.size_range_values', value=size_range)


def _check_colorbar(layers: list[Layer], colorbar: ColorbarStyle | None) -> ColorbarStyle | None:
    """
    合并并校验颜色条样式。有颜色映射图层时返回合并结果。

    没有颜色映射图层时返回 None。此时显式指定 *colorbar* 会引发 ``ValueError``。
    """
    if not any(_maps_color(layer) for layer in layers):
        if colorbar is not None:
            raise PlotlibValueError('plan.colorbar_without_color_map')
        return None
    if colorbar is not None and not isinstance(colorbar, ColorbarStyle):
        raise PlotlibTypeError('plan.colorbar_type', type=type(colorbar).__name__)
    style = DEFAULT_COLORBAR.updated(colorbar)
    check_colorbar_style(style)
    return style


def _check_not_empty(dataset: DataSet) -> None:
    """在提取数据前检查数据集是否为空。"""
    if len(dataset.sample_idx) == 0:
        raise PlotlibRuntimeError('plan.dataset_empty')


_BAR_MODES: tuple[BarMode, ...] = ('group', 'stack')


def _check_bar_layout(mode: object, width: object) -> None:
    """柱状图的排列：*mode* 是 ``'group'`` 或 ``'stack'``，*width* 是 (0, 1] 里的实数。批次和单图编辑共用。"""
    if mode not in _BAR_MODES:
        raise PlotlibValueError('plan.bar_mode', value=mode)
    if isinstance(width, bool) or not isinstance(width, Real):
        raise PlotlibTypeError('plan.bar_width_type', value=width)
    if not 0 < float(width) <= 1:                   # NaN 也不满足
        raise PlotlibValueError('plan.bar_width_range', value=width)


def _neglog_axes(**flags: bool) -> frozenset[str]:
    """返回需要在刻度标签前添加负号的轴名集合。"""
    return frozenset(axis for axis, on in flags.items() if on)


def _line_style(style: LineStyle) -> LineStyle:
    """折线用组样式的 ``linestyle``、``marker``、``color``。"""
    return style


def _scatter_style(style: LineStyle) -> ScatterStyle:
    """
    散点只用组样式的 ``marker``、``color``，其余字段不解析。

    组的 ``marker='none'`` 只管折线（不画标记）；散点不能没有点，回到散点的默认标记。
    """
    return ScatterStyle(marker=None if style.marker == NO_MARKER else style.marker, color=style.color)


# 画法 → (这种画法的曲线类型, 从组样式快照取本画法样式的函数)
_KINDS: dict[str, tuple[type[LineSpec] | type[ScatterSpec], Callable[[LineStyle], LineStyle | ScatterStyle]]] = {
    'line': (LineSpec, _line_style),
    'scatter': (ScatterSpec, _scatter_style),
}


_NO_CHANGE = object()   # 单图设置里没写这条曲线的图例文字（None 有含义：不进图例）


def _make_curve(member: FigureMember, layer: Layer, *, dataset: DataSet, positions: Mapping[tuple[int, int], int],
                plotrange: int | None, label_from: Literal['name', 'unit'] = 'name',
                style_change: LineStyle | ScatterStyle | None = None, label_change: object = _NO_CHANGE) -> Curve:
    """
    取一个成员的 X、Y 数据，按图层的画法生成 `LineSpec` 或 `ScatterSpec`。

    *positions* 是已经校验的列位置索引。成员写了 ``rows`` 时按它取行，否则取前 *plotrange* 行。
    样式：成员的组样式快照，成员颜色覆盖组颜色，再按字段叠上单图设置的 *style_change*。
    *label_change* 是单图设置的图例文字（`_NO_CHANGE` 表示没写，None 表示不进图例）。

    对映射散点按原始行对齐各通道。排除坐标非有限或映射值缺失的行，保留其余行的映射原值。
    大小值留到统一计算共享范围时再换算为直径。颜色映射覆盖所有颜色设置。
    """
    sample, group_name, color_position = member.sample, member.group_name, member.color_position
    channel_x, channel_y = _channels(layer)
    axis, mapping = layer.side, layer.mapping
    spec_type, read_style = _KINDS[layer.kind]
    rows = _row_slice(member.rows, plotrange)
    x, y, _, name, _, unit = get_xy_data(
        dataset, sample, channel_x, channel_y,
        neglog_x=layer.neglog_x, neglog_y=layer.neglog_y, positions=positions,
    )
    x, y = x[rows], y[rows]
    if member.rows is not None and not (np.isfinite(x) & np.isfinite(y)).any():
        raise PlotlibValueError('figures.member_rows_empty', sample=sample, rows=member.rows)
    label = name if label_from == 'name' else unit
    if label_change is not _NO_CHANGE:
        label = cast(str | None, label_change)
    style: Any = read_style(member.group_style)
    if member.color is not None:                        # 成员颜色 > 组颜色
        style = replace(style, color=member.color)
    if style_change is not None:                        # 单条曲线的样式 > 成员颜色
        style = style.updated(style_change)
    if mapping is None:
        return spec_type(sample_idx=sample, x=x, y=y, label=label,
                         group_name=group_name, color_position=color_position,
                         style=style,       # type: ignore[arg-type]  _KINDS 里类型与样式一一对应
                         axis=axis, layer_id=layer.id)

    values = {role: _mapping_values(dataset, sample, channel, rows, positions, role)
              for role, channel in (('size', mapping.size), ('color', mapping.color)) if channel is not None}
    keep = np.isfinite(x) & np.isfinite(y)          # 排除不可绘制的坐标及对应的映射值。
    for column in values.values():
        keep &= ~np.isnan(column)
    if mapping.color is not None:
        style = replace(style, color=None)
    return ScatterSpec(sample_idx=sample, x=x[keep], y=y[keep], label=label,
                       group_name=group_name, color_position=color_position,
                       style=style, axis=axis,      # type: ignore[arg-type]  散点读的是 ScatterStyle
                       sizes=values['size'][keep] if 'size' in values else None,
                       colors=values['color'][keep] if 'color' in values else None,
                       color_unit=None if mapping.color is None else channel_unit(dataset, mapping.color),
                       layer_id=layer.id)


def _row_slice(rows: int | tuple[int, int] | None, plotrange: int | None) -> slice:
    """取哪几行：成员写了 *rows* 就按它（前 N 行或 [起, 止)），否则取前 *plotrange* 行。"""
    if rows is None:
        return slice(None, plotrange)
    if isinstance(rows, tuple):
        return slice(*rows)
    return slice(None, rows)


def _mapping_values(dataset: DataSet, sample: int, channel: int, rows: slice,
                    positions: Mapping[tuple[int, int], int], role: str) -> np.ndarray:
    """取一个样品映射通道的 *rows* 那几行（至少双精度）；是复数或有无穷大时报错。"""
    column, _, unit = get_column_data(dataset, sample, channel, positions=positions)
    column = _as_real(column[rows])
    if column is None:
        raise PlotlibValueError('plan.map_complex', sample=sample, channel=channel, unit=unit, field=role)
    column = column.astype(np.promote_types(column.dtype, np.float64))
    if np.isinf(column).any():
        raise PlotlibValueError('plan.map_infinite', sample=sample, channel=channel, unit=unit, field=role)
    return column


def _size_bounds(scatters: list[ScatterSpec]) -> tuple[float, float] | None:
    """一个图层各条散点原始大小值的 (最小, 最大)；没有可画的点时为 None。"""
    present = [curve.sizes for curve in scatters if curve.sizes is not None and curve.sizes.size]
    if not present:
        return None
    return min(float(values.min()) for values in present), max(float(values.max()) for values in present)


def _apply_sizes(scatters: list[ScatterSpec], size_range: tuple[float, float], bounds: tuple[float, float]) -> None:
    """
    把一个图层各条散点的原始大小值按共用的 *bounds* 换成直径（磅），原地改写 ``sizes``。

    面积线性：数值从最小到最大，面积从 ``size_range[0]²`` 变到 ``size_range[1]²``；整列相同时取面积的中点。
    先各除以 2 再相减，数值跨度接近浮点上限时也不溢出。超出 *bounds* 的值（单图编辑新加的成员）截到两端。
    """
    low, high = bounds
    small, large = (d ** 2 for d in size_range)
    for curve in scatters:
        if curve.sizes is None:
            continue
        if high > low:
            fraction = np.clip((curve.sizes / 2 - low / 2) / (high / 2 - low / 2), 0, 1)
        else:
            fraction = np.full_like(curve.sizes, 0.5)
        curve.sizes = np.sqrt(small + fraction * (large - small))


def _resolve_colorbar(scatters: list[ScatterSpec], style: ColorbarStyle, channel: int,
                      dataset: DataSet) -> ColorbarStyle:
    """
    根据各图的可绘制点补齐颜色范围，默认以颜色通道的列标题命名颜色条。
    两端均为自动值且颜色值相同时，扩展范围以统一两个后端的着色结果。

    Raises
    ------
    ValueError
        对数色标的颜色值非正、范围无效、自动扩展前的端点量级超过 ``1e300``，或自动定界时没有可绘制点。
    """
    present = [curve.colors for curve in scatters if curve.colors is not None and curve.colors.size]
    unit = channel_unit(dataset, channel)
    if style.scale == 'log' and any((values <= 0).any() for values in present):
        raise PlotlibValueError('plan.color_log_nonpositive', channel=channel, unit=unit)
    low, high = style.limits if style.limits is not None else (None, None)
    if (low is None or high is None) and not present:
        raise PlotlibValueError('plan.color_no_points', channel=channel, unit=unit)
    automatic = low is None and high is None
    if low is None:
        low = min(float(values.min()) for values in present)
    if high is None:
        high = max(float(values.max()) for values in present)
    if max(abs(low), abs(high)) > _COLOR_LIMIT:
        raise PlotlibValueError('plan.color_range_too_large', low=low, high=high)
    if automatic and low == high:
        low, high = _widen(low, style.scale == 'log')
    if not low < high:
        raise PlotlibValueError('plan.color_limits_order', low=low, high=high)
    return replace(style, limits=(float(low), float(high)), title=unit if style.title is None else style.title)


# 在等值范围扩展前检查端点，为 Matplotlib 计算刻度预留数值余量。
_COLOR_LIMIT = 1e300


def _widen(value: float, log: bool) -> tuple[float, float]:
    """
    扩展自动计算的等值范围，使该值位于色带中点。

    线性撑开成 ``(v - |v| / 2, v + |v| / 2)``，v 为 0 时是 ``(-0.5, 0.5)``；对数各撑开半个数量级 ``(v / √10, v × √10)``。
    调用前已检查 ``|v| ≤ _COLOR_LIMIT``，撑开后不会溢出。
    """
    if log:
        return value / math.sqrt(10), value * math.sqrt(10)
    half = abs(value) / 2 or 0.5
    return value - half, value + half


# ── 单图核心：生成曲线、组装成图 ─────────────────

def _figure_axes(dataset: DataSet, layers: list[Layer]) -> dict:
    """
    一张图的轴信息：X 取第一个左侧图层的 X 单位，左 / 右 Y 取该侧第一个图层的 Y 单位；
    刻度补负号按轴，共用的 X 轴看左侧图层，左右 Y 轴各看本侧图层。
    """
    left = [layer for layer in layers if layer.side == 'left']
    right = [layer for layer in layers if layer.side == 'right']
    return {'x_unit': channel_unit(dataset, _channels(left[0])[0]),
            'y_unit': channel_unit(dataset, _channels(left[0])[1]),
            'y2_unit': channel_unit(dataset, _channels(right[0])[1]) if right else None,
            'neglog': _neglog_axes(x=left[0].neglog_x, y=left[0].neglog_y, y2=bool(right) and right[0].neglog_y)}


def _plan_curves(dataset: DataSet, layers: list[Layer], members: Sequence[FigureMember], *,
                 plotrange: int | None, positions: Mapping[tuple[int, int], int],
                 styles: Mapping[tuple[int, str], LineStyle | ScatterStyle] | None = None,
                 labels: Mapping[tuple[int, str], str | None] | None = None) -> list[Curve]:
    """
    按「成员 → 图层」的顺序生成曲线；一个成员画多层时标签是各层 Y 通道的单位。

    *styles*、*labels* 是单图设置，键是 ``(样品号, 图层标识)``。
    """
    label_from = 'unit' if len(layers) > 1 else 'name'
    styles, labels = styles or {}, labels or {}
    return [_make_curve(member, layer, dataset=dataset, positions=positions, plotrange=plotrange,
                        label_from=label_from, style_change=styles.get((member.sample, layer.id or '')),
                        label_change=labels.get((member.sample, layer.id or ''), _NO_CHANGE))
            for member in _with_positions(members) for layer in layers]


def _with_positions(members: Sequence[FigureMember]) -> Sequence[FigureMember]:
    """
    成员没有色带位置时按本图样品号的排名补上：单图里新加的成员，或原本只有一个成员、不按色带取色的图
    （按样品分图）加了成员之后。只有一个成员且没有色带位置时保持原样（用版式预设色）。
    """
    if all(member.color_position is not None for member in members) or \
            (len(members) == 1 and members[0].color_position is None):
        return members
    ranks = color_positions(member.sample for member in members)
    return [member if member.color_position is not None else replace(member, _color_position=ranks[member.sample])
            for member in members]


def _assemble(key: str | int, curves: list[Curve], name: str | None, layers: list[Layer], *,
              layout: Layout, legend_title: str | None, axes: dict,
              titles: Mapping[str, str] | None = None) -> FigureSpec:
    """
    组装一张图。

    *name* 为样品名或组名，保存到 ``FigureSpec.name``，并替换图例标题中的 ``'{name}'``。
    *name* 为 ``None`` 时保留原始标题文本。``'auto'``：画多层时是 ``'{name}'``，否则不加。
    *titles* 是单图设置的轴标题 ``{'x' | 'y' | 'y2': 文字}``，替换通道单位；没有右轴时 ``'y2'`` 不起作用。
    """
    if legend_title == 'auto':
        legend_title = '{name}' if len(layers) > 1 else None
    if legend_title is not None and name is not None:
        legend_title = legend_title.replace('{name}', name)
    axes = dict(axes)
    for axis, title in (titles or {}).items():
        if axis != 'y2' or axes['y2_unit'] is not None:
            axes[f'{axis}_unit'] = title
    return FigureSpec(key=key, curves=curves, legend_title=legend_title, name=name, layout=layout, **axes)


# ── 共享范围：统一计算，再应用到每张图 ────────────

def _layer_curves(figures: list[FigureSpec], count: int) -> list[list[Curve]]:
    """按图层收集各图的曲线：曲线按「成员 → 图层」排列，第 i 个图层是每张图的第 i、i + count、… 条。"""
    return [[curve for figure in figures for curve in figure.curves[i::count]] for i in range(count)]


def _shared_ranges(figures: list[FigureSpec], layers: list[Layer], colorbar_style: ColorbarStyle | None,
                   dataset: DataSet) -> SharedRanges:
    """按这些图的可画点计算共享范围：大小按图层各算一个边界，颜色条范围跨图共用一个。"""
    sizes: list[tuple[float, float] | None] = []
    colorbar = None
    for layer, curves in zip(layers, _layer_curves(figures, len(layers))):
        scatters = [curve for curve in curves if isinstance(curve, ScatterSpec)]
        mapping = layer.mapping
        sizes.append(_size_bounds(scatters) if mapping is not None and mapping.size is not None else None)
        if mapping is not None and mapping.color is not None and colorbar_style is not None:
            colorbar = _resolve_colorbar(scatters, colorbar_style, mapping.color, dataset)
    return SharedRanges(sizes=tuple(sizes), colorbar=colorbar)


def _apply_ranges(figures: list[FigureSpec], layers: list[Layer], ranges: SharedRanges) -> None:
    """把共享范围应用到这些图：大小值换成直径，颜色条写到每张图上。"""
    for layer, curves, bounds in zip(layers, _layer_curves(figures, len(layers)), ranges.sizes):
        if bounds is not None and layer.mapping is not None:
            scatters = [curve for curve in curves if isinstance(curve, ScatterSpec)]
            _apply_sizes(scatters, layer.mapping.size_range, bounds)
    if ranges.colorbar is not None:
        for figure in figures:
            figure.colorbar = ranges.colorbar
