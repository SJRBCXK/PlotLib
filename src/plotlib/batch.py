"""批次：一次绘图调用按组或样品分图，逐张交给单图核心，再统一计算共享范围。

组只在这里出现：按 *by*、*merge_groups* 把样品分到各张图，取色带位置，把组样式抄成每个成员的快照
（`~plotlib.plot_spec.FigureMember`）。之后每张图走 `~plotlib.plan` 的单图核心，单图这一侧不认识组。

`plan_batch` 返回各图的计划、补好标识的图层、成员表和共享范围；`plan_figures` 只取计划。
`plan_bars` 将数据处理层的汇总结果组织成柱状图的类别、系列和样式，按组汇总时用的是组「样品的集合」这层意思。
"""
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from numbers import Integral, Real
from typing import Literal

import numpy as np

from .dataset import DataSet
from .errors import PlotlibTypeError, PlotlibValueError
from .group import Group
from .i18n import tr
from .plan import (SharedRanges, _apply_ranges, _assemble, _check_colorbar, _check_layers, _check_not_empty,
                   _figure_axes, _plan_curves, _shared_ranges, _with_ids, channel_unit, color_positions,
                   sample_name)
from .plot_spec import (BarDimension, BarMode, BarSpec, BarStyle, ColorbarStyle, FigureMember, FigureSpec, Layer,
                        Layout, LineStyle, Members)
from .processor import Reduction, check_reduction, reduce_values, reduce_with_error
from .style import check_bar_style


def resolve_groups(groups: Group | None, dataset: DataSet) -> Group:
    """
    检查并规范绘图用的分组参数。

    Parameters
    ----------
    groups : Group or None
        分组对象；None 表示不分组，换成建在 *dataset* 上的空 `Group`，后面的代码不必再判断 None。
    dataset : DataSet
        绘图用的数据集。

    Returns
    -------
    Group
        合法的分组对象（传入的原对象，不复制）。

    Raises
    ------
    TypeError
        *groups* 不是 `Group` （如直接传了配置字典）。
    ValueError
        *groups* 是建在另一个数据集上的（按对象身份 ``is`` 判断，内容相同的两个数据集也不算同一个）。
    """
    if groups is None:
        # 用空 Group 表示未分组的数据。
        groups = Group(dataset, {})

    elif not isinstance(groups, Group):
        raise PlotlibTypeError('plan.groups_type', type=type(groups).__name__)
    elif groups.dataset is not dataset:
        # 分组配置必须与绘图引用同一个数据集实例。
        raise PlotlibValueError('plan.groups_other_dataset')

    return groups


@dataclass(frozen=True)
class PlannedBatch:
    """`plan_batch` 的结果：各图的计划、补好标识的图层、每张图的成员表，以及共享范围。"""
    figures: list[FigureSpec]
    layers: tuple[Layer, ...]
    members: dict[str | int, tuple[FigureMember, ...]]
    ranges: SharedRanges


def plan_figures(dataset: DataSet, groups: Group | None, layers: Sequence[Layer], *,
                 by: Members = 'all', merge_groups: bool = False, plotrange: int | None = None,
                 legend_title: str | None = 'auto', colorbar: ColorbarStyle | None = None) -> list[FigureSpec]:
    """
    生成绘图计划（``DataPlotter.plot``）：*by* 决定哪些样品进哪张图，*layers* 决定每个样品画哪几条。

    Parameters
    ----------
    dataset : DataSet
        数据集。
    groups : Group or None
        分组，只在 ``by='group'`` 时使用（检查规则见 `resolve_groups`）。
    layers : sequence of Layer
        绘制的图层，X、Y 通道均须明确。``DataPlotter.plot`` 使用构造参数补齐省略的通道。
    by : {'all', 'group', 'sample'}, default: 'all'
        ``'all'``：全部样品一张 ``'main'`` 图，不看分组；``'group'``：按分组画；
        ``'sample'``：每个样品一张，key 是样品号，不看分组。
    merge_groups : bool, default: False
        ``by='group'`` 时把所有分组合并到一张 ``'main'`` 图。
    plotrange : int, optional
        每条曲线使用的数据行数上限。None 表示使用全部行。
    legend_title : str or None, default: 'auto'
        图例标题，``'{name}'`` 换成每张图自己的名字：``'sample'`` 是样品名，分离模式是组名
        （只有一个样品或一个分组、只画出一张图时也替换）；``'all'`` 和合并模式的图没有自己的名字，原样保留。
        ``'auto'``：一个样品画多层时是 ``'{name}'`` （样品名），否则不加；None 表示不加。
    colorbar : ColorbarStyle, optional
        颜色条的外观，叠在 ``DEFAULT_COLORBAR`` 上；只有某个图层写了 ``ScatterMap(color=...)`` 时才能给。

    Returns
    -------
    list of FigureSpec
        ``'all'`` 和合并模式一张 key 为 ``'main'`` 的图；分离模式每个分组一张，key 是分组名；
        ``'sample'`` 每个样品一张，key 是样品号，按样品号排序。曲线按「样品 → 图层」的顺序，
        同一样品各层的顺序与 *layers* 一致。

    Raises
    ------
    ValueError
        分图方式、画法或轴名无效，或图层缺少通道。至少需要一个左侧图层，同轴图层的负对数设置须相容。
        ``'all'`` 和 ``'group'`` 模式仅支持一个图层。``'group'`` 模式需要分组，且是 *merge_groups* 唯一适用的模式。
        散点映射或颜色条取值无效，颜色映射层多于一个，或指定了颜色条但缺少颜色映射层。
        无穷大映射值和非正的对数色标值也会引发此异常。
    RuntimeError
        数据集为空。

    Notes
    -----
    - **分组**：分离模式中同一样品可以出现在多张图里，颜色仍按样品取，所以同一样品在各张图里同色。
      合并模式中同一样品绘制一次，归入配置中第一个包含它的分组；同组的线统一用组首色，即该组写在第一位的样品的颜色。
      分组样式按画法只读用得上的字段：折线读 ``linestyle``、``marker``、``color``，散点读 ``marker``、``color``。
    - **颜色**：``'sample'`` 每张图只有一个样品，不按色带取色（版式预设的轴颜色或后端默认色），其余按样品在整个数据集里的排名取。
    - **标签**：一层时是样品名；一个样品画多层时是各层 Y 通道的单位（样品名在图例标题里）。
    - **版式**：有右侧图层用 ``'dual_y'``，``'sample'`` 用 ``'xy'``，其余用 ``'multiline'``。
    - **负对数**：每层的数据各自取绝对值；刻度补负号按轴：共用的 X 轴看左侧图层，左右 Y 轴各看本侧图层。
      右侧图层的 ``neglog_x`` 只把自己的 X 数据取绝对值。
    - **轴标题**：X 取第一个左侧图层的 X 单位，左 / 右 Y 取该侧第一个图层的 Y 单位。
    - **映射**：先按图层取出各点的原始映射值，全部图生成后再按共用范围换算（大小换成直径、颜色条的范围），
      所以同一个值在每张图、每个样品里都是同色、同大小。
    """
    return plan_batch(dataset, groups, layers, by=by, merge_groups=merge_groups, plotrange=plotrange,
                      legend_title=legend_title, colorbar=colorbar).figures


def plan_batch(dataset: DataSet, groups: Group | None, layers: Sequence[Layer], *,
               by: Members = 'all', merge_groups: bool = False, plotrange: int | None = None,
               legend_title: str | None = 'auto', colorbar: ColorbarStyle | None = None) -> PlannedBatch:
    """
    批量包装：分图 → 逐张生成曲线、组装成图 → 统一计算共享范围。参数和规则同 `plan_figures`。

    逐张的两步和 `plan_figure` 共用同一组函数；不直接调用 `plan_figure`，是因为共享范围要等全部图生成后
    才能统一计算，而 `plan_figure` 生成一张就应用范围。除了各图的计划，还返回补好标识的图层、每张图的成员表
    和这批图的共享范围，单图重画时用。
    """
    layers = list(layers)
    _check_layers(layers, by, merge_groups)
    layers = _with_ids(layers)
    colorbar_style = _check_colorbar(layers, colorbar)
    column_index = dataset.column_positions
    _check_not_empty(dataset)
    # 仅在分组模式下使用和校验分组。
    resolved = resolve_groups(groups, dataset) if by == 'group' else None
    if resolved is not None and not resolved.names:
        raise PlotlibValueError('plan.by_group_without_groups')

    layout: Layout = 'dual_y' if any(layer.side == 'right' for layer in layers) else (
        'xy' if by == 'sample' else 'multiline')
    axes = _figure_axes(dataset, layers)
    figures = []
    members = {}
    for key, name, own in _split(dataset, resolved, by, merge_groups):
        curves = _plan_curves(dataset, layers, own, plotrange=plotrange, positions=column_index)
        if by == 'sample':      # 样品名在这张图的曲线之后取，报错的先后和收拢前一致
            name = sample_name(dataset, own[0].sample, positions=column_index)
        figures.append(_assemble(key, curves, name, layers, layout=layout, legend_title=legend_title, axes=axes))
        members[key] = own
    ranges = _shared_ranges(figures, layers, colorbar_style, dataset)
    _apply_ranges(figures, layers, ranges)
    return PlannedBatch(figures=figures, layers=tuple(layers), members=members, ranges=ranges)


def _group_style(groups: Group | None, name: str | None) -> LineStyle:
    """成员的组样式快照：从分组读 ``linestyle``、``marker``、``color``；不分组时是空样式。"""
    if groups is None or name is None:
        return LineStyle()
    return LineStyle(linestyle=groups.linestyle(name), marker=groups.marker(name), color=groups.color(name))


# ── 批量包装：分图 ─────────────────────────────

def _split(dataset: DataSet, groups: Group | None, by: Members,
           merge_groups: bool) -> list[tuple[str | int, str | None, tuple[FigureMember, ...]]]:
    """
    分图：按 *by* 决定画几张图、每张图有哪些成员，返回 ``[(图键, 图名, 成员表), ...]``。

    ``'sample'`` 的图名在这里留空，由 `plan_batch` 在这张图的曲线生成之后再取。
    """
    if by == 'sample':
        return [(sample, None, (FigureMember(sample),)) for sample in sorted(set(dataset.sample_idx))]
    positions = color_positions(dataset.sample_idx)       # 按整个数据集排名一次
    if groups is None:                                    # by='all'
        return [('main', None, _all_members(dataset, positions))]
    if merge_groups:
        return [('main', None, _merged_members(groups, positions))]
    return [(name, name, _group_members(groups, name, positions)) for name in groups]


def _all_members(dataset: DataSet, positions: dict) -> tuple[FigureMember, ...]:
    """不分组：全部样品按样品号排序，没有分组名和样式。"""
    return tuple(FigureMember(sample, _color_position=positions[sample]) for sample in sorted(set(dataset.sample_idx)))


def _group_members(groups: Group, name: str, positions: dict) -> tuple[FigureMember, ...]:
    """分离模式的一组：按组里写的顺序，颜色按样品。"""
    return tuple(FigureMember(sample, _group_name=name, _color_position=positions[sample],
                              _group_style=_group_style(groups, name))
                 for sample in groups.sample_ids(name))


def _merged_members(groups: Group, positions: dict) -> tuple[FigureMember, ...]:
    """合并模式：同一样品只画一次，归第一个包含它的分组；同组的线用组首样品的色带位置。"""
    # 以首次出现为准确定分组，字典的插入顺序即绘制顺序。
    owner: dict[int, str] = {}
    for name in groups:
        for sample in groups.sample_ids(name):
            owner.setdefault(sample, name)
    # 默认颜色取该组首个样品的色带位置，组样式可覆盖它。
    return tuple(FigureMember(sample, _group_name=name, _color_position=positions[groups.sample_ids(name)[0]],
                              _group_style=_group_style(groups, name))
                 for sample, name in owner.items())


# ============================================================================
# 柱状图计划
# ============================================================================
_BAR_DIMENSIONS: tuple[BarDimension, ...] = ('sample', 'group', 'channel')
_BAR_MODES: tuple[BarMode, ...] = ('group', 'stack')
type BarErrors = Literal['std', 'sem'] | Mapping[int, int] | None


def plan_bars(dataset: DataSet, groups: Group | None, channels: int | Sequence[int], *,
              x: BarDimension = 'sample', series: BarDimension = 'channel',
              reduce: Reduction | None = None, errors: BarErrors = None,
              mode: BarMode = 'group', width: float = 0.8,
              styles: BarStyle | Mapping[int, BarStyle] | Mapping[str, BarStyle] | None = None,
              plotrange: int | None = None, legend_title: str | None = 'auto') -> FigureSpec:
    """
    生成柱状图计划，在 X 轴上排列类别，在每个类别内并排或堆叠各系列。

    数据处理层计算柱高和误差。本函数确定类别、系列顺序和样式。

    Parameters
    ----------
    dataset : DataSet
        数据集。
    groups : Group or None
        分组，只在 *x* 或 *series* 是 ``'group'`` 时使用（检查规则见 `resolve_groups`）。
    channels : int or sequence of int
        原数据集的通道号。按传入顺序排列，各通道号须唯一。
    x, series : {'sample', 'group', 'channel'}
        类别（X 轴）和系列（图例）使用的维度。其中一维为 ``'channel'``，另一维为 ``'sample'`` 或 ``'group'``。
        ``'sample'`` 使用全部样品，按样品号排序。``'group'`` 使用分组顺序。
    reduce : str, callable or None, default: None
        将每个类别与系列组合汇总为柱高的方法，见 `~plotlib.processor.DataTransformer.Reduce`。
        None 要求每格至多有一个有效值。分组时先按 *reduce* 汇总每个样品，再对组内结果取均值。
    errors : {'std', 'sem'}, dict or None, default: None
        误差棒。``'std'`` / ``'sem'``：用到分组时是组内各样品汇总值之间的，否则是同一列多行之间的（要配
        ``reduce='mean'``）。``{值通道: 误差通道}``：误差来自另一个通道，按原行与柱高对齐
        （见 `~plotlib.processor.reduce_with_error`），用到分组时不能用。
    mode : {'group', 'stack'}, default: 'group'
        并排或堆叠。堆叠时分别累加正值和负值。
    width : float, default: 0.8
        单个类别的总柱宽占类别间距的比例，取值范围为 ``(0, 1]``。
    styles : BarStyle or dict, optional
        一个 `BarStyle` 用于全部系列；``{系列键: BarStyle}`` 逐个系列指定。优先于分组配置。
    plotrange : int, optional
        每列只取前几行再汇总；None 取全部。
    legend_title : str or None, default: 'auto'
        图例标题；``'auto'`` 和 None 都不加。

    Returns
    -------
    FigureSpec
        一张 key 为 ``'main'``、版式为 ``'bars'`` 的图，每个系列一个 `~plotlib.plot_spec.BarSpec`。

    Raises
    ------
    ValueError
        参数值或组合无效、通道重复或不存在、使用 ``'group'`` 时没有分组，或样式引用了未知系列。
        需要汇总但省略 *reduce*，或指定 *errors* 后没有任何可绘制的误差棒，也会引发此异常。
    TypeError
        通道号、柱宽或样式的类型无效。
    RuntimeError
        数据集为空。

    Notes
    -----
    - **系列的键**：样品号、通道号（原数据集里的）或组名。
    - **颜色**：系列是样品 → 按样品在整个数据集里的排名取色带；是分组 → 分组写的 ``color``，没写用组首样品的位置；
      是通道 → 按在 *channels* 里的名次取色带。分组写的 ``color``、``hatch`` 只在系列是分组时生效。
    - **Y 轴标题**：一个通道是它的列标题；多个通道只在列标题完全相同时沿用，否则留空。
    - **缺数据**：某格全是 NaN 时保留位置、不画。
    """
    channels = _bar_channels(channels)
    by_group = 'group' in (x, series)
    _check_bar_options(x, series, reduce, errors, mode, width, by_group)
    index = dataset.column_positions
    _check_not_empty(dataset)
    resolved = resolve_groups(groups, dataset) if by_group else None
    if resolved is not None and not resolved.names:
        raise PlotlibValueError('plan.bar_group_without_groups')
    available = set(dataset.channel_idx)
    error_map = dict(errors) if isinstance(errors, Mapping) else None
    for channel in channels + list((error_map or {}).values()):
        if channel not in available:
            raise PlotlibValueError('plan.bar_channel_missing', channel=channel, available=sorted(available))
    if error_map is not None and not set(error_map) <= set(channels):
        raise PlotlibValueError('plan.error_keys', keys=sorted(set(error_map) - set(channels)), channels=channels)

    # 在汇总前确定各系列的键并校验样式。
    samples = sorted(set(dataset.sample_idx))
    members: list[int] | list[str] = samples if resolved is None else resolved.names
    keys: list = list(channels) if series == 'channel' else list(members)
    _check_bar_styles(styles, keys)

    used_samples = samples if resolved is None else sorted({s for name in resolved for s in resolved.sample_ids(name)})
    _check_finite(dataset, index, used_samples, channels, error_map, plotrange)
    units = [channel_unit(dataset, channel) for channel in channels]
    # 汇总成一张表：行是成员，列是通道（按 channels 的顺序，保留原通道号）
    if resolved is None:
        member_names = [sample_name(dataset, sample, positions=index) for sample in samples]
        table, table_errors = _sample_table(dataset, index, samples, member_names, channels, reduce, errors,
                                            error_map, plotrange)
    else:
        member_names = list(resolved.names)
        table, table_errors = _group_table(resolved, plotrange, channels, reduce, errors)

    if np.isinf(table).any():
        i, j = np.argwhere(np.isinf(table))[0]
        raise PlotlibValueError('plan.bar_infinite_height', name=member_names[i], unit=units[j], value=table[i, j])
    if table_errors is not None:
        _check_bar_errors(table, table_errors, errors, member_names, units)

    if series == 'channel':
        labels, categories = units, member_names
        heights, series_errors = table.T, None if table_errors is None else table_errors.T
    else:
        labels, categories = member_names, units
        heights, series_errors = table, table_errors

    bars = []
    positions = color_positions(dataset.sample_idx)     # 各系列共用一份，不在循环里重算
    for i, key in enumerate(keys):
        errors_i = None if series_errors is None else series_errors[i]
        if series == 'channel' and error_map is not None and key not in error_map:
            errors_i = None                         # 没写误差通道的系列不画误差棒
        color_position, group_name, style = _bar_series_style(key, i, len(keys), series, positions, resolved)
        if isinstance(styles, BarStyle):
            style = style.updated(styles)
        elif styles is not None:
            style = style.updated(styles.get(key))
        bars.append(BarSpec(
            key=key, label=labels[i], group_name=group_name, color_position=color_position,
            categories=list(categories), heights=heights[i], errors=errors_i,
            caps=errors_i is None or not np.any(~np.isnan(heights[i]) & np.isnan(errors_i)),
            series_index=i, series_count=len(keys), mode=mode, width=width, style=style,
        ))
    return FigureSpec(key='main', curves=list(bars), x_unit='', y_unit=units[0] if len(set(units)) == 1 else '',
                      layout='bars', legend_title=None if legend_title == 'auto' else legend_title)


def _bar_channels(channels) -> list[int]:
    """将 *channels* 规范为非空整数列表，并校验通道号的唯一性。"""
    written = [channels] if isinstance(channels, Integral) else list(channels)
    if not written:
        raise PlotlibValueError('plan.channels_empty')
    for channel in written:
        if isinstance(channel, bool) or not isinstance(channel, Integral):
            raise PlotlibTypeError('plan.channel_type', value=channel)
    result = [int(channel) for channel in written]
    duplicates = sorted({c for c in result if result.count(c) > 1})
    if duplicates:
        raise PlotlibValueError('plan.channels_duplicate', channels=duplicates)
    return result


def _check_bar_options(x, series, reduce, errors, mode, width, by_group: bool) -> None:
    """入口校验：维度、模式、柱宽、汇总方式和误差的写法与组合，在取数之前报错。"""
    for name, value in (('x', x), ('series', series)):
        if value not in _BAR_DIMENSIONS:
            raise PlotlibValueError('plan.bar_dimension', name=name, value=value)
    if (x == 'channel') == (series == 'channel'):
        raise PlotlibValueError('plan.bar_x_series', x=x, series=series)
    if mode not in _BAR_MODES:
        raise PlotlibValueError('plan.bar_mode', value=mode)
    if isinstance(width, bool) or not isinstance(width, Real):
        raise PlotlibTypeError('plan.bar_width_type', value=width)
    if not 0 < float(width) <= 1:                   # NaN 也不满足
        raise PlotlibValueError('plan.bar_width_range', value=width)
    check_reduction(reduce)
    if isinstance(errors, Mapping):
        if by_group:
            raise PlotlibValueError('plan.error_dict_with_groups')
        for value_channel, error_channel in errors.items():
            for channel in (value_channel, error_channel):
                if isinstance(channel, bool) or not isinstance(channel, Integral):
                    raise PlotlibTypeError('plan.error_dict_type', value=channel)
    elif errors is not None and errors not in ('std', 'sem'):
        raise PlotlibValueError('plan.errors_unknown', value=errors)
    elif errors is not None and not by_group and reduce != 'mean':
        raise PlotlibValueError('plan.errors_need_mean', value=errors)


def _check_bar_errors(table: np.ndarray, table_errors: np.ndarray, errors, member_names: list[str],
                      units: list[str]) -> None:
    """
    校验汇总后的误差：NaN 表示这根柱没有误差，其余必须有限且非负（原始误差都合法时，函数汇总也可能得到负数或无穷大）；
    指定误差时，至少一根有效柱须有可绘制的误差棒。
    """
    bad = ~np.isnan(table_errors) & ~(np.isfinite(table_errors) & (table_errors >= 0))
    if bad.any():
        i, j = np.argwhere(bad)[0]
        raise PlotlibValueError('plan.bar_error_invalid', name=member_names[i], unit=units[j],
                                value=table_errors[i, j])
    if not np.any(~np.isnan(table) & ~np.isnan(table_errors)):
        raise PlotlibValueError('plan.errors_none', value=errors)


def _check_finite(dataset: DataSet, index: Mapping[tuple[int, int], int], samples: list[int], channels: list[int],
                  error_map: dict[int, int] | None, plotrange: int | None) -> None:
    """
    在汇总前校验选定样品和通道的前 *plotrange* 行。
    相反符号的无穷大求均值会产生 NaN，须在计算前区分无穷大与缺失值。
    """
    error_channels = set((error_map or {}).values())
    for sample in samples:
        for channel in [*channels, *sorted(error_channels - set(channels))]:
            position = index.get((sample, channel))
            if position is None or not np.isinf(dataset.data[:plotrange, position]).any():
                continue
            if channel in error_channels:
                raise PlotlibValueError('plan.bar_error_channel_infinite', name=dataset.names[position], sample=sample,
                                        unit=dataset.units[position])
            raise PlotlibValueError('plan.bar_value_infinite', name=dataset.names[position], sample=sample,
                                    unit=dataset.units[position])


def _sample_table(dataset: DataSet, index: Mapping[tuple[int, int], int], samples: list, names: list[str],
                  channels: list[int], reduce, errors, error_map: dict[int, int] | None, plotrange: int | None):
    """不用分组：每个样品、每个通道汇总成一格（只取前 *plotrange* 行）；误差是同一列多行之间的，或来自误差通道（按原行对齐）。"""
    table = np.full((len(samples), len(channels)), np.nan)
    table_errors = None if errors is None else np.full_like(table, np.nan)
    for i, (sample, name) in enumerate(zip(samples, names)):
        for j, channel in enumerate(channels):
            if (sample, channel) not in index:
                raise PlotlibValueError('plan.sample_channel_missing', name=name, sample=sample, channel=channel)
            column = dataset.data[:plotrange, index[(sample, channel)]]
            where = tr('processor.where_sample', name=name, sample=sample, unit=dataset.units[index[(sample, channel)]])
            if error_map is not None and channel in error_map:
                if (sample, error_map[channel]) not in index:
                    raise PlotlibValueError('plan.sample_error_channel_missing', name=name, sample=sample,
                                            channel=error_map[channel])
                table[i, j], table_errors[i, j] = reduce_with_error(       # type: ignore[index]
                    column, dataset.data[:plotrange, index[(sample, error_map[channel])]], reduce, where)
                continue
            table[i, j] = reduce_values(column, reduce, where)
            if error_map is None and table_errors is not None:
                table_errors[i, j] = reduce_values(column, errors, where)
    return table, table_errors


def _group_table(groups: Group, plotrange: int | None, channels: list[int], reduce, errors):
    """
    按组计算柱高和误差，使用各样品的汇总值作为组内统计的输入。
    ``Group.reduce(rows=...)`` 在读取原分组的数据时截取行。
    """
    shape = (len(groups.names), len(channels))      # Group.reduce 的结果按「分组 → 通道」排列
    if errors is None:
        return groups.reduce('mean', within=reduce, channels=channels, rows=plotrange).data[0].reshape(shape), None
    # 柱高和误差共用第一步汇总结果，自定义汇总函数无需重复调用。
    means, spreads = groups.reduce(['mean', errors], within=reduce, channels=channels, rows=plotrange)
    return means.data[0].reshape(shape), spreads.data[0].reshape(shape)


def _bar_series_style(key, index: int, count: int, series: BarDimension, positions: dict[int, float],
                      groups: Group | None) -> tuple[float | None, str | None, BarStyle]:
    """
    一个系列的默认配色位置、分组名和分组样式（只有系列是分组时读分组的 ``color``、``hatch``）。
    *positions* 是整个数据集的 `color_positions`，由调用方算一次、各系列共用。
    """
    if series == 'sample':
        return positions[key], None, BarStyle()
    if series == 'group':
        assert groups is not None
        head = groups.sample_ids(key)[0]
        return (positions[head], key,
                BarStyle(color=groups.color(key), hatch=groups.hatch(key)))
    return index / count, None, BarStyle()


def _check_bar_styles(styles, keys: list) -> None:
    """*styles* 是一个 `BarStyle`、``{系列键: BarStyle}`` 或 None；键必须是系列的键，样式逐个校验。"""
    if styles is None:
        return
    if isinstance(styles, BarStyle):
        check_bar_style(styles)
        return
    if not isinstance(styles, Mapping):
        raise PlotlibTypeError('plan.styles_type', type=type(styles).__name__)
    unknown = [key for key in styles if key not in keys]
    if unknown:
        raise PlotlibValueError('plan.styles_keys', keys=unknown, choices=keys)
    for key, style in styles.items():
        if not isinstance(style, BarStyle):
            raise PlotlibTypeError('plan.style_type', key=key, type=type(style).__name__)
        check_bar_style(style)
