"""计算层：逐样品或按组计算，结果组成新的数据集。

脚本显式写循环：`sample_views`、`group_views` 给出每个样品（每组）的数据，回调算出结果，
`merge`、`merge_groups` 把结果组成新的数据集，原数据集不变。

>>> import numpy as np
>>> from plotlib import DataSet, merge, norm, run_operation, sample_views, select
>>> data = DataSet().form_array(np.array([[0., 3., 4.]]), ['A'] * 3, ['t', 'Re', 'Im'], 7, 3)
>>> sel = select(data, 'Re', 'Im')
>>> results = {s.id: norm(s.values) for s in sample_views(sel)}
>>> data_with_z = merge(sel, results, units='|Z|(ohm)')

常用计算登记在库里，按名字调用（桌面程序和工程文件只存名字和参数），库内部走同样的循环和归并：

>>> data_with_z = run_operation(sel, 'norm', units='|Z|(ohm)')
>>> data_with_z.data.tolist()
[[0.0, 3.0, 4.0, 5.0]]

这里还放着各处共用的数值底层：一列数值汇总成一个数（`reduce_values`、`reduce_with_error`，
分组汇总和柱状图共用）和逐行范数 `norm`。
"""
import inspect
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from types import MappingProxyType
from typing import Any, Literal, overload

import numpy as np

from .dataset import DataSet, _is_index
from .errors import PlotlibKeyError, PlotlibTypeError, PlotlibValueError
from .group import Group
from .i18n import tr
# 算子写在 operators.py，这里导入后登记；`from plotlib.compute import normalize` 等写法照旧可用
from .operators import (OnsetDetails, _as_table, _corrected_and_baseline, baseline, butterworth, derivative,
                        integrate, norm, normalize, onset, onset_details, scale, smooth, zero)
from .selection import Selection, select


# 本文件分七节，框架在前、算子在后：
#   一、样品视图        sample_views、group_views
#   二、回调结果与归并  ResultColumns、merge、merge_groups，以及它们用的内部工具
#   三、计算登记表      register_operation、operations、run_operation
#   四、汇总            一列数值 → 一个数（reduce_values 等，分组汇总、柱状图共用）
#   五、按组汇总        reduce_groups
#   六、逐样品汇总      reduce_columns（其余算子在 operators.py：norm、normalize、smooth、zero、derivative、
#                       scale、integrate、baseline、butterworth、onset，这里导入后登记）
#   七、登记内置计算    每个内置计算一行 register_operation
# 加一个内置计算：在 operators.py 末尾写算子（报错文案进 messages/），再到第七节加一行登记。


# ══════════════════════════════════════════════
# 一、样品视图：脚本循环里拿到的每个样品
# ══════════════════════════════════════════════
@dataclass(frozen=True, eq=False)
class SampleView:
    """
    选区里一个样品的数据，交给回调计算。由 `sample_views`、`group_views` 给出。

    Attributes
    ----------
    id : int
        样品号。
    name : str
        样品名（该样品通道 0 的列名）。
    channels : tuple of int
        选中的通道在原数据集里的通道号，按选区的顺序。
    units : tuple of str
        这些通道的单位。
    values : numpy.ndarray
        这些通道的数值（行 × 通道，副本，可以原地修改），至少提升为双精度浮点，复数保持复数。
        去掉样品末尾在**全部原通道**中均为 NaN 的行，其中包括样品间拼接时填充的行；中间的 NaN 保留。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib import DataSet, sample_views, select
    >>> data = DataSet().form_array(np.array([[0., 3.], [1., 4.]]), ['A', 'A'], ['t (s)', 'V'], 7, 2)
    >>> sample = next(sample_views(select(data, 'V', 't (s)')))
    >>> sample.channels, sample[0].tolist()
    ((1, 0), [0.0, 1.0])
    """

    id: int
    name: str
    channels: tuple[int, ...]
    units: tuple[str, ...]
    values: np.ndarray

    def __getitem__(self, channel: int) -> np.ndarray:
        """
        按原通道号取一列。

        Parameters
        ----------
        channel : int
            数据集中的原通道号。重复选择同一通道时，取它在视图中首次出现的位置。

        Returns
        -------
        numpy.ndarray
            指向本样品 ``values`` 的一维视图，可原地修改样品副本。

        Raises
        ------
        TypeError
            通道号不是整数（``bool`` 不算）。
        KeyError
            这个通道不在选区里。
        """
        if not _is_index(channel):
            raise PlotlibTypeError('compute.channel_type', value=channel)
        if channel not in self.channels:
            raise PlotlibKeyError('compute.channel_not_selected', sample=self.id, channel=channel,
                                  channels=list(self.channels))
        return self.values[:, self.channels.index(channel)]


def sample_views(sel: Selection | DataSet) -> Iterator[SampleView]:
    """
    选区里的每个样品一个视图，按样品在选区里第一次出现的顺序。

    Parameters
    ----------
    sel : Selection or DataSet
        选区；直接给数据集等于选全部列。

    Returns
    -------
    iterator of SampleView
        调用时准备好全部视图。每个样品内部按选列顺序排列；数据副本与原数据集独立。

    Raises
    ------
    IndexError, RuntimeError
        原数据集在选完之后改过，选区已经失效（见 `~plotlib.selection.Selection.to_dataset`）。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib import DataSet, norm, sample_views
    >>> data = DataSet().form_array(np.array([[3., 4.]]), ['A', 'A'], ['Re', 'Im'], 7, 2)
    >>> {view.id: norm(view.values).tolist() for view in sample_views(data)}
    {7: [5.0]}
    """
    sel = _checked_selection(sel)
    source = sel.dataset
    by_sample: dict[int, list[int]] = {}
    for column in sel.columns:
        by_sample.setdefault(source.sample_idx[column], []).append(column)
    views = []
    for sample, columns in by_sample.items():
        block = source.data[:_valid_rows(source, sample), columns]
        views.append(SampleView(
            id=sample,
            name=_sample_name(source, sample),
            channels=tuple(source.channel_idx[column] for column in columns),
            units=tuple(source.units[column] for column in columns),
            values=block.astype(np.promote_types(block.dtype, np.float64)),
        ))
    return iter(views)


def group_views(sel: Selection | DataSet, groups: Group) -> Iterator[tuple[str, tuple[SampleView, ...]]]:
    """
    每个分组一项：``(组名, 组内各样品的视图)``，按分组顺序，组内按 ``num`` 的书写顺序。

    Parameters
    ----------
    sel : Selection or DataSet
        选区；直接给数据集等于选全部列。
    groups : Group
        分组。成员按样品号在选区里找。

    Returns
    -------
    iterator of tuple
        一次全部准备好；有分组的成员不在选区里时，在调用时就报错，不会算到一半才发现。
        同一个样品在几个组里时，每组拿到各自的副本，在一组里原地修改不影响别的组。

    Raises
    ------
    ValueError
        某个分组的成员不在选区里（信息里带组名和缺的样品号）。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib import DataSet, Group, group_views
    >>> data = DataSet().form_array(np.array([2., 4.]), ['A'], ['V'], 7)
    >>> data = data.expandata(DataSet().form_array(np.array([4., 8.]), ['B'], ['V'], 9))
    >>> groups = Group(data, {'ratio': {'num': [9, 7]}})
    >>> [(name, [member.id for member in members]) for name, members in group_views(data, groups)]
    [('ratio', [9, 7])]
    """
    views = {view.id: view for view in sample_views(sel)}
    found = []
    for name in groups.names:
        members = groups.sample_ids(name)
        if missing := [sample for sample in members if sample not in views]:
            raise PlotlibValueError('compute.group_samples_missing', group=name, missing=missing)
        found.append((name, tuple(replace(views[sample], values=views[sample].values.copy()) for sample in members)))
    return iter(found)


# ══════════════════════════════════════════════
# 二、回调结果与归并
# ══════════════════════════════════════════════
@dataclass(frozen=True, eq=False)
class ResultColumns:
    """
    回调算出的若干列，连同它们的单位和名字。只返回数组时，单位和名字由 `merge` 的参数给出。

    Attributes
    ----------
    data : numpy.ndarray
        结果，整理成二维：标量是 1 × 1，一维数组是一列，0 行也可以（如没有检出峰）。
    units : str, sequence of str or None
        每列的单位；只有一列时可以写一个字符串。``''`` 表示明确无量纲。None 表示用 `merge` 的 *units*。
    names : str, sequence of str or None
        每列的名字（图例默认取 y 列的名字）；一个字符串表示每列相同。None 表示按 `merge` 的规则起名。

    Raises
    ------
    ValueError
        结果超过二维或没有列；单位、名字的个数和列数对不上（多列时单位不能只给一个字符串）。

    Examples
    --------
    >>> from plotlib import ResultColumns
    >>> peak = ResultColumns([[0.3, 20.0]], units=('tan δ', '峰值频率 (Hz)'), names='A')
    >>> peak.data.shape, peak.units
    ((1, 2), ('tan δ', '峰值频率 (Hz)'))
    """

    data: Any
    units: str | Sequence[str] | None = None
    names: str | Sequence[str] | None = None

    def __post_init__(self):
        data = np.asarray(self.data)
        if data.ndim == 0:
            data = data.reshape(1, 1)
        elif data.ndim == 1:
            data = data.reshape(-1, 1)
        if data.ndim != 2 or data.shape[1] == 0:
            raise PlotlibValueError('compute.result_dims', shape=data.shape)
        object.__setattr__(self, 'data', data)
        if self.units is not None:
            object.__setattr__(self, 'units', _checked_units(self.units, data.shape[1]))
        if self.names is not None and not isinstance(self.names, str):
            names = tuple(self.names)
            if len(names) != data.shape[1]:
                raise PlotlibValueError('compute.names_count', count=data.shape[1], given=len(names))
            object.__setattr__(self, 'names', names)


_MERGE_MODES = ('append', 'extract')


def merge(sel: Selection | DataSet, results: Mapping[int, Any], *, mode: str = 'append',
          units: str | Iterable[str] | None = None, label: str | Callable | None = None) -> DataSet:
    """
    把逐样品算出的结果组成新的数据集，原数据集不变。

    Parameters
    ----------
    sel : Selection or DataSet
        算这些结果用的选区（直接给数据集等于选全部列）。
    results : mapping
        ``{样品号: 结果}``，结果是数组、数或 `ResultColumns`。样品号要在选区里；
        循环里跳过的样品不进新数据集。各样品的结果列数要相同。
    mode : {'append', 'extract'}, default: 'append'
        - ``'append'``：每个样品保留原数据集里的**全部**通道（没选的 x 也在），结果追加为新通道。
          结果行数要等于该样品去掉末尾补齐 NaN 后的行数。
        - ``'extract'``：只留结果列，行数可以不同（短的补 NaN），0 行的样品也保留。
    units : str or iterable of str, optional
        结果列的单位，`ResultColumns` 自己写了单位时以它为准；只有一列时可以写一个字符串，
        ``''`` 表示无量纲。两处都没写时报错，不会按输入猜单位。
    label : str or callable, optional
        结果列的默认名字是样品名；给了 *label* 就是 ``样品名_label``，传函数时取函数名。
        `ResultColumns` 写了名字时以它为准。

    Returns
    -------
    DataSet
        新数据集，样品号和原来相同，按选区里的样品顺序排列。复制的原通道保留通道号，
        ``father_idx`` 指向原数据集里的位置；新通道接在后面。

    Raises
    ------
    ValueError
        *mode* 不认识；没有结果；结果里有选区以外的样品号；各样品的结果列数不同；缺单位或单位、名字个数不对；
        ``'append'`` 时行数对不上；*label* 是匿名函数或空白字符串。
    RuntimeError
        新通道在各样品里单位不同（同一通道的单位要一致）。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib import DataSet, merge, norm, sample_views, select
    >>> data = DataSet().form_array(np.array([[0., 3., 4.]]), ['A'] * 3, ['t', 'Re', 'Im'], 7, 3)
    >>> sel = select(data, 'Re', 'Im')
    >>> results = {view.id: norm(view.values) for view in sample_views(sel)}
    >>> merge(sel, results, units='|Z| (ohm)', label='norm').data.tolist()
    [[0.0, 3.0, 4.0, 5.0]]
    """
    if mode not in _MERGE_MODES:
        raise PlotlibValueError('compute.merge_mode', mode=mode, choices=list(_MERGE_MODES))
    suffix = _label_text(label)
    units = _frozen_units(units)
    sel = _checked_selection(sel)
    source = sel.dataset
    order = list(dict.fromkeys(source.sample_idx[column] for column in sel.columns))
    columns = _checked_results(results, order)
    merged = DataSet()
    for sample in (sample for sample in order if sample in columns):
        result = columns[sample]
        name = _sample_name(source, sample)
        result_units = _result_units(result, units, name)
        result_names = _result_names(result, name, suffix)
        if mode == 'append':
            rows = _valid_rows(source, sample)
            if result.data.shape[0] != rows:
                raise PlotlibValueError('compute.append_rows_mismatch', sample=sample, expected=rows,
                                        count=result.data.shape[0])
            own = [position for position, owner in enumerate(source.sample_idx) if owner == sample]
            copied = Selection(source, tuple(own)).to_dataset()
            copied.data = copied.data[:rows]            # 去掉别的样品更长时补的行；和其他样品拼接时再统一补齐
            merged.expandata(copied.update_attributes())
        merged.expandata(DataSet().form_array(result.data, result_names, result_units, sample,
                                              repeat_times=result.data.shape[1]))
    return merged


def merge_groups(sel: Selection | DataSet, groups: Group, results: Mapping[str, Any], *, x: int | None = None,
                 rtol: float = 0.0, atol: float = 0.0, units: str | Iterable[str] | None = None,
                 label: str | Callable | None = None) -> DataSet:
    """
    把按组算出的结果组成新的数据集：每组一个新样品，原数据集不变。

    Parameters
    ----------
    sel : Selection or DataSet
        算这些结果用的选区（直接给数据集等于选全部列），*x* 从它的原数据集里取。
    groups : Group
        分组。
    results : mapping
        ``{组名: 结果}``，结果是数组、数或 `ResultColumns`。各组的结果列数要相同。
    x : int, optional
        x 的通道号（原数据集里的，没选也能取）。给了就放在新样品的通道 0，单位取原通道的；
        同时检查组内各样品的 x 一致，结果行数要等于 x 的行数。
    rtol, atol : float, default: 0.0
        比较组内各样品的 x 时允许的相对、绝对误差（同 `numpy.allclose`）；默认要求完全相同，NaN 视为相同。
    units : str or iterable of str, optional
        结果列的单位（不含 x），规则同 `merge`。
    label : str or callable, optional
        结果列的名字是 ``组名_label``，不给时就是组名；x 列的名字总是组名。规则同 `merge`。

    Returns
    -------
    DataSet
        每组一个新样品，样品号按分组顺序从 0 起（只算 *results* 里有的组）。

    Raises
    ------
    ValueError
        没有结果；结果里有不存在的组名；各组的结果列数不同；缺单位或单位、名字个数不对；
        组内样品缺 *x* 通道、x 不一致，或结果行数和 x 对不上；*label* 不合规。
    TypeError
        *x* 不是整数。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib import DataSet, Group, group_views, merge_groups, select
    >>> data = DataSet().form_array(np.array([[0., 2.], [1., 4.]]), ['A', 'A'], ['t (s)', 'V'], 7, 2)
    >>> b = DataSet().form_array(np.array([[0., 4.], [1., 12.]]), ['B', 'B'], ['t (s)', 'V'], 9, 2)
    >>> data = data.expandata(b)
    >>> groups = Group(data, {'ratio': {'num': [7, 9]}})
    >>> sel = select(data, 'V')
    >>> ratios = {name: b[1] / a[1] for name, (a, b) in group_views(sel, groups)}
    >>> merge_groups(sel, groups, ratios, x=0, units='', label='B/A').data.tolist()
    [[0.0, 2.0], [1.0, 3.0]]
    """
    if x is not None and not _is_index(x):
        raise PlotlibTypeError('compute.x_type', value=x)
    suffix = _label_text(label)
    units = _frozen_units(units)
    source = _checked_selection(sel).dataset
    columns = _checked_results(results, groups.names)
    merged = DataSet()
    for index, group in enumerate(name for name in groups.names if name in columns):
        result = columns[group]
        result_units = _result_units(result, units, group)
        result_names = _result_names(result, group, suffix)
        data = result.data
        if x is not None:
            x_values, x_unit = _group_x(source, groups, group, int(x), rtol, atol)
            if data.shape[0] != x_values.shape[0]:
                raise PlotlibValueError('compute.group_rows_mismatch', group=group, expected=x_values.shape[0],
                                        count=data.shape[0])
            data = np.column_stack([x_values, data])
            result_names, result_units = [group, *result_names], [x_unit, *result_units]
        merged.expandata(DataSet().form_array(data, result_names, result_units, index,
                                              repeat_times=data.shape[1]))
    return merged


# ── 样品视图与归并用的内部工具 ──
def _checked_selection(sel: Selection | DataSet) -> Selection:
    """直接给数据集时选全部列；给选区时重新检查一遍（原数据集可能在选完以后改过）。"""
    if isinstance(sel, Selection):
        return Selection(sel.dataset, sel.columns)
    return select(sel, 'all')


def _valid_rows(source: DataSet, sample: int) -> int:
    """按样品全部原通道确定有效行数，只裁掉末尾连续的全 NaN 行。"""
    block = source.data[:, [position for position, owner in enumerate(source.sample_idx) if owner == sample]]
    filled = np.flatnonzero(~np.isnan(block).all(axis=1))
    return int(filled[-1]) + 1 if filled.size else 0


def _sample_name(source: DataSet, sample: int) -> str:
    """样品名：该样品通道 0 的列名（和绘图时的图例、配色用的同一个）。"""
    return source.names[source.column_positions[(sample, 0)]]


def _checked_results(results: Mapping, available: Sequence) -> dict[Any, ResultColumns]:
    """检查结果字典：不能为空、键要在 *available* 里、各项列数相同；返回整理成 `ResultColumns` 的结果。"""
    if not results:
        raise PlotlibValueError('compute.results_empty')
    if unknown := [key for key in results if key not in available]:
        raise PlotlibValueError('compute.results_unknown', unknown=unknown, available=list(available))
    columns = {key: value if isinstance(value, ResultColumns) else ResultColumns(value)
               for key, value in results.items()}
    counts = {key: result.data.shape[1] for key, result in columns.items()}
    if len(set(counts.values())) > 1:
        raise PlotlibValueError('compute.result_columns_mismatch', counts=counts)
    return columns


def _frozen_units(units: str | Iterable[str] | None) -> str | tuple[str, ...] | None:
    """参数 *units* 先变成元组（传生成器也只读一次），各样品共用。"""
    return units if units is None or isinstance(units, str) else tuple(units)


def _checked_units(units: str | Sequence[str], count: int) -> tuple[str, ...]:
    """单位整理成每列一个；一个字符串只在一列时可以。"""
    given = (units,) if isinstance(units, str) else tuple(units)
    if len(given) != count:
        raise PlotlibValueError('compute.units_count', count=count, given=len(given))
    return given


def _result_units(result: ResultColumns, units, name: str) -> list[str]:
    """结果列的单位：`ResultColumns` 写的优先，其次是参数；都没有时报错，不按输入猜。"""
    if result.units is not None:
        return list(result.units)
    if units is None:
        raise PlotlibValueError('compute.units_missing', name=name)
    return list(_checked_units(units, result.data.shape[1]))


def _result_names(result: ResultColumns, base: str, suffix: str | None) -> list[str]:
    """结果列的名字：`ResultColumns` 写的优先，否则是样品名或组名（给了 label 时接上 ``_label``）。"""
    count = result.data.shape[1]
    if isinstance(result.names, str):
        return [result.names] * count
    if result.names is not None:
        return list(result.names)
    return [f'{base}_{suffix}' if suffix else base] * count


def _label_text(label: str | Callable | None) -> str | None:
    """*label* 的文字：函数取 ``__name__``；匿名函数、空白字符串报错。"""
    if label is None:
        return None
    text = label if isinstance(label, str) else getattr(label, '__name__', '')
    if not isinstance(text, str) or not text.strip() or text == '<lambda>':
        raise PlotlibValueError('compute.label_invalid', value=label)
    return text


def _group_x(source: DataSet, groups: Group, group: str, x: int, rtol: float, atol: float):
    """取一组的 x：组内各样品的 x 通道（去掉末尾补齐的 NaN）要一致；返回 ``(x 数值, 单位)``。"""
    first = None
    unit = ''
    for sample in groups.sample_ids(group):
        position = source.column_positions.get((sample, x))
        if position is None:
            raise PlotlibValueError('compute.x_missing', sample=sample, channel=x)
        column = source.data[:_valid_rows(source, sample), position]
        values = column.astype(np.promote_types(column.dtype, np.float64))
        if first is None:
            first, unit = values, source.units[position]
        elif values.shape != first.shape or not np.allclose(values, first, rtol=rtol, atol=atol, equal_nan=True):
            raise PlotlibValueError('compute.x_mismatch', group=group, sample=sample)
    assert first is not None            # Group 保证每组至少一个样品
    return first, unit


# ══════════════════════════════════════════════
# 三、计算登记表：按名字调用（桌面程序、工程文件只存名字和参数）
# ══════════════════════════════════════════════
@dataclass(frozen=True)
class OperationSpec:
    """
    登记表里的一项计算。由 `register_operation` 生成，`operations` 列出。

    Attributes
    ----------
    name : str
        登记名，`run_operation` 按它调用。默认结果列名以样品名和登记名组成。
    kernel : callable
        第一个位置参数 *values* 是样品所选通道的二维数值（行 × 通道）。
        需要 x 时额外接收关键字参数 *x*（一维原通道）；该通道从 *values* 中排除。
        返回数组或 `ResultColumns`。后者指定的单位和名字优先于模板，调用时显式传入的 *units* 优先级最高。
    needs_x : bool
        是否需要 x 通道（如求导）。
    mode : {'append', 'extract'}
        结果怎样归并，含义同 `merge` 的 *mode*。
    units : str or tuple of str
        结果列标题的占位模板：``{y}`` 代入输入列的标题，``{x}`` 代入 x 通道的标题，只拼文字、不换算单位。
        结果列数等于输入列数时逐列代入，否则 ``{y}`` 是各输入标题用 ``', '`` 连起来。
        分部分的计算是每部分一个模板，和 *parts* 一一对应。
    label_param : str or None
        指定用哪个算子参数生成结果列名，例如汇总可用 ``how`` 生成 ``S0_max``。
    parts : tuple of str or None
        一列输入出几部分时各部分的名字（如基线扣除的 ``('corrected', 'baseline')``）。算子对每个输入列依次给出
        各部分，结果顺序为 ``列1部分1, 列1部分2, 列2部分1, ...``，默认列名为 ``样品名_部分名``。
        为 None 时，结果列数由算子决定。

    Examples
    --------
    >>> from plotlib import operations
    >>> spec = operations()['derivative']
    >>> spec.needs_x, spec.mode
    (True, 'append')
    """

    name: str
    kernel: Callable[..., Any]
    needs_x: bool
    mode: str
    units: str | tuple[str, ...]
    label_param: str | None = None
    parts: tuple[str, ...] | None = None


_OPERATIONS: dict[str, OperationSpec] = {}


def register_operation(name: str, kernel: Callable[..., Any], *, needs_x: bool, mode: str,
                       units: str | Sequence[str], label_param: str | None = None,
                       parts: Sequence[str] | None = None) -> OperationSpec:
    """
    登记一个计算，之后用 `run_operation` 按名字调用。

    Parameters
    ----------
    name : str
        登记名，非空，不能和已登记的重复（内置的计算也不能覆盖）。
    kernel : callable
        算子，签名 ``kernel(values, *, x=None, **params)``，见 `OperationSpec`。
    needs_x : bool
        是否需要 x 通道。
    mode : {'append', 'extract'}
        选 ``'append'`` 时将等长结果追加为新通道。选 ``'extract'`` 时只保留结果，例如每列汇总成一个数。
    units : str or list or tuple of str
        结果列标题的模板。``{y}`` 代入输入列标题。需要 x 的算子也可以用 ``{x}`` 代入 x 通道标题。
        调用时可用 *units* 覆盖生成的标题。写了 *parts* 时每部分一个模板，个数相同。
    label_param : str, optional
        结果列名字接这个参数的值（字符串，或函数的名字）；不写时接登记名。要是算子的关键字参数。
        和 *parts* 不能同时写（分部分时名字接部分名）。
    parts : list or tuple of str, optional
        一列输入出几部分时各部分的名字，至少两个、不重复、非空。算子对每个输入列依次给出各部分，
        见 `OperationSpec`。

    Returns
    -------
    OperationSpec
        登记的这一项。

    Raises
    ------
    ValueError
        *name* 不是非空字符串或已经登记过；*mode* 不认识；*units* 不是字符串或用了不适用的占位符；
        *label_param* 不是算子的关键字参数；*parts* 写错或和 *units* 对不上。
    TypeError
        *kernel* 不能调用。

    Examples
    --------
    >>> from plotlib import register_operation
    >>> def per_x(values, *, x):
    ...     return values / x[:, None]
    >>> spec = register_operation('ratio_per_x', per_x, needs_x=True, mode='append', units='{y}/{x}')
    >>> spec.name, spec.needs_x
    ('ratio_per_x', True)

    一列出两部分（每列给出「减 1」「加 1」两列，按列交错）：

    >>> import numpy as np
    >>> def band(values):
    ...     return np.stack([values - 1, values + 1], axis=2).reshape(len(values), values.shape[1] * 2)
    >>> register_operation('band_demo', band, needs_x=False, mode='append',
    ...                    units=('lo({y})', 'hi({y})'), parts=('low', 'high')).parts
    ('low', 'high')
    """
    if not isinstance(name, str) or not name.strip():
        raise PlotlibValueError('compute.operation_name', value=name)
    if name in _OPERATIONS:
        raise PlotlibValueError('compute.operation_exists', name=name)
    if not callable(kernel):
        raise PlotlibTypeError('compute.operation_kernel', name=name, value=kernel)
    if mode not in _MERGE_MODES:
        raise PlotlibValueError('compute.merge_mode', mode=mode, choices=list(_MERGE_MODES))
    part_names: tuple[str, ...] | None = None
    if parts is not None:
        part_names = tuple(parts) if isinstance(parts, (list, tuple)) else ()
        if (len(part_names) < 2 or len(set(part_names)) != len(part_names)
                or not all(isinstance(part, str) and part.strip() for part in part_names)
                or not isinstance(units, (list, tuple)) or len(units) != len(part_names)
                or label_param is not None):
            raise PlotlibValueError('compute.operation_parts', name=name, parts=parts, units=units)
    templates: tuple[Any, ...] = tuple(units) if part_names is not None else (units,)
    placeholders = {'y': 'y', 'x': 'x'} if needs_x else {'y': 'y'}
    for template in templates:
        try:
            template.format(**placeholders)
        except (AttributeError, KeyError, IndexError, ValueError):
            raise PlotlibValueError('compute.operation_units', name=name, value=template,
                                    choices=', '.join(f'{{{key}}}' for key in placeholders)) from None
    if label_param is not None and label_param not in _keyword_params(kernel):
        raise PlotlibValueError('compute.operation_label', name=name, value=label_param,
                                accepted=_keyword_params(kernel))
    spec = OperationSpec(name, kernel, bool(needs_x), mode, templates if part_names is not None else templates[0],
                         label_param, part_names)
    _OPERATIONS[name] = spec
    return spec


def operations() -> Mapping[str, OperationSpec]:
    """
    已登记的计算，``{登记名: OperationSpec}``，按登记顺序；只读。

    Returns
    -------
    mapping of str to OperationSpec
        当前登记表的只读快照。登记新算子后重新调用即可获取最新列表。

    Examples
    --------
    >>> from plotlib import operations
    >>> operations()['reduce'].mode
    'extract'
    """
    return MappingProxyType(dict(_OPERATIONS))


def run_operation(sel: Selection | DataSet, name: str, /, *, x: int | Literal['index'] | None = None,
                  units: str | Iterable[str] | None = None, **params) -> DataSet:
    """
    按登记名对选区里的每个样品做计算，结果组成新的数据集，原数据集不变。

    对每个样品调用登记的算子，再用 `merge` 归并。算子未指定列名时，默认使用 ``样品名_登记名``。
    登记了 *label_param* 时用该参数值作为后缀，例如 ``S0_max``。登记了 *parts* 时使用各部分名，
    每个输入通道依次给出各部分。

    Parameters
    ----------
    sel : Selection or DataSet
        选区；直接给数据集等于选全部列。
    name : str
        登记名，见 `operations`。
    x : int or 'index', optional
        仅为需要 X 的算子指定此参数。使用原通道号时，X 取自源数据集，所选的同号通道从 Y 输入中剔除。
        使用 ``'index'`` 时为每个样品单独生成从 0 起、步长为 1 的序号数组，选区内各通道均可参与计算。
        算子在两种模式下都接收数组，序号模式的自动标题用 ``index`` 替换模板中的 ``{x}``。
    units : str or iterable of str, optional
        结果列标题，可含物理单位。显式传入时优先于算子返回的标题；未传入时先用算子给的标题，再用登记模板。
    **params
        交给算子的参数，如 ``order=1``。

    Returns
    -------
    DataSet
        新数据集。登记为追加模式时保留所选样品的原通道并追加结果，提取模式只保留结果列。

    Raises
    ------
    ValueError
        *name* 没有登记；需要 x 却没给，或不需要却给了；某个样品没有 x 通道；选区里除了 x 没有别的通道；
        *units* 个数不对；登记了 *parts* 的算子未返回约定的列数。
    TypeError
        *x* 既不是整数通道号也不是 ``'index'``；*params* 里有算子不认识的参数或缺了必需的参数。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib import DataSet, run_operation, select
    >>> data = DataSet().form_array(np.array([[0., 0.], [1., 2.], [3., 6.]]), ['A', 'A'], ['t (s)', 'V'], 7, 2)
    >>> output = run_operation(select(data, 'V'), 'derivative', x=0, units='V/s')
    >>> output.units, output.data[:, -1].tolist()
    (['t (s)', 'V', 'V/s'], [2.0, 2.0, 2.0])
    >>> by_row = run_operation(select(data, 'V'), 'derivative', x='index')    # 没有 x 列时按行序号
    >>> by_row.units[-1], by_row.data[:, -1].tolist()
    ('d(V)/d(index)', [2.0, 3.0, 4.0])
    """
    spec = _OPERATIONS.get(name) if isinstance(name, str) else None
    if spec is None:
        raise PlotlibValueError('compute.operation_unknown', name=name, choices=', '.join(map(repr, _OPERATIONS)))
    if spec.needs_x and x is None:
        raise PlotlibValueError('compute.operation_x_missing', name=name)
    if not spec.needs_x and x is not None:
        raise PlotlibValueError('compute.operation_x_unused', name=name)
    by_row = isinstance(x, str) and x == 'index'
    if x is not None and not by_row and not _is_index(x):
        raise PlotlibTypeError('compute.operation_x_type', value=x)
    _check_params(spec, params)
    units = _frozen_units(units)
    sel = _checked_selection(sel)
    source = sel.dataset
    results = {}
    for view in sample_views(sel):
        keep = [i for i, channel in enumerate(view.channels) if channel != x]
        if not keep:
            raise PlotlibValueError('compute.operation_no_channels', name=name, sample=view.id, channel=x)
        kwargs = dict(params)
        x_unit = ''
        if by_row:                                              # 行序号：每个样品按自己的行数编号
            kwargs['x'] = np.arange(view.values.shape[0], dtype=np.float64)
            x_unit = 'index'
        elif x is not None:
            position = source.column_positions.get((view.id, int(x)))
            if position is None:
                raise PlotlibValueError('compute.x_missing', sample=view.id, channel=x)
            column = source.data[:view.values.shape[0], position]
            kwargs['x'] = column.astype(np.promote_types(column.dtype, np.float64))
            x_unit = source.units[position]
        raw = spec.kernel(view.values[:, keep], **kwargs)
        result = raw if isinstance(raw, ResultColumns) else ResultColumns(raw)
        if spec.parts is not None:                              # 分部分：每个输入列依次给出各部分
            expected = len(keep) * len(spec.parts)
            if result.data.shape[1] != expected:
                raise PlotlibValueError('compute.operation_parts_count', name=name, count=result.data.shape[1],
                                        expected=expected)
            if result.names is None:
                base = _sample_name(source, view.id)
                result = replace(result, names=[f'{base}_{part}' for _ in keep for part in spec.parts])
        if units is not None:                                   # 调用时写的单位优先于算子自己给的
            result = replace(result, units=None)
        elif result.units is None:
            result = replace(result, units=_template_units(spec, [view.units[i] for i in keep], x_unit,
                                                           result.data.shape[1]))
        results[view.id] = result
    return merge(sel, results, mode=spec.mode, units=units, label=_operation_label(spec, params))


def _check_params(spec: OperationSpec, params: dict) -> None:
    """参数先和算子的签名对一遍，写错时报库自己的错误并列出可用参数（不等算子跑起来才报）。"""
    try:
        signature = inspect.signature(spec.kernel)
    except (TypeError, ValueError):     # 部分内置函数取不到签名，交给算子自己检查
        return
    probe = {'x': None} if spec.needs_x else {}
    try:
        signature.bind(None, **probe, **params)
    except TypeError:
        raise PlotlibTypeError('compute.operation_params', name=spec.name, given=sorted(params),
                               accepted=_keyword_params(spec.kernel)) from None


def _keyword_params(kernel: Callable[..., Any]) -> list[str]:
    """算子除了数值和 x 以外能按关键字传的参数；取不到签名时为空。"""
    try:
        parameters = list(inspect.signature(kernel).parameters.values())[1:]
    except (TypeError, ValueError):
        return []
    return [p.name for p in parameters if p.name != 'x' and p.kind in (p.POSITIONAL_OR_KEYWORD, p.KEYWORD_ONLY)]


def _operation_label(spec: OperationSpec, params: dict) -> str:
    """结果列名字接的文字：*label_param* 的值（没传取算子的默认值）能当名字就用它，否则用登记名。"""
    if spec.label_param is None:
        return spec.name
    value = params.get(spec.label_param, inspect.signature(spec.kernel).parameters[spec.label_param].default)
    try:
        return _label_text(value) or spec.name
    except PlotlibValueError:          # 匿名函数等起不了名字
        return spec.name


def _template_units(spec: OperationSpec, titles: list[str], x_unit: str, count: int) -> tuple[str, ...]:
    """按登记的占位模板生成结果列标题：列数等于「输入列数 × 模板数」时逐列逐部分代入，否则 ``{y}`` 是各标题连起来。"""
    templates = spec.units if isinstance(spec.units, tuple) else (spec.units,)
    if count == len(titles) * len(templates):
        return tuple(template.format(y=title, x=x_unit) for title in titles for template in templates)
    return (templates[0].format(y=', '.join(titles), x=x_unit),) * count


# ══════════════════════════════════════════════
# 四、汇总：一列数值 → 一个数（分组汇总、柱状图共用）
# ══════════════════════════════════════════════
type Reduction = Literal['mean', 'median', 'first', 'last', 'max', 'min', 'std', 'sem'] | Callable[[np.ndarray], Any]


def _scale(values: np.ndarray):
    """缩放因子：最大的模。为 0 或无穷大时返回 None（不缩放）。"""
    largest = np.max(np.abs(values))
    return largest if 0 < largest < np.inf else None


# 平方不会上溢、也不会下溢成 0 的量级范围（双精度的上下限约为 1e±308，平方后要留在里面）
_SAFE_SQUARE = (1e-150, 1e150)


def _std(values: np.ndarray, divisor: float = 1.0):
    """
    样本标准差（``ddof=1``）除以 *divisor*；有效值少于 2 个时为 NaN。

    常规量级直接计算，以减少大偏置、小波动数据的舍入误差。
    对超出 ``_SAFE_SQUARE`` 的量级，先按最大绝对值缩放数据，避免平方时上溢或下溢。
    先除以 *divisor* 再恢复原量级，可保留标准差上溢时仍可表示的标准误差。
    """
    if values.size < 2:
        return np.nan
    scale = _scale(values)
    if scale is None or _SAFE_SQUARE[0] < scale < _SAFE_SQUARE[1]:
        return np.std(values, ddof=1) / divisor
    return scale * (np.std(values / scale, ddof=1) / divisor)


def _without_overflow(func: Callable[[np.ndarray], Any]) -> Callable[[np.ndarray], Any]:
    """
    求和类统计（均值、中位数）的中间和溢出时，缩放后重算。

    仅当输入均为有限值且结果非有限时，才用缩放后的数据重算。
    """
    def reduce(values: np.ndarray):
        with np.errstate(over='ignore', invalid='ignore'):
            result = func(values)
        if not np.isfinite(result) and np.all(np.isfinite(values)):
            scale = _scale(values)
            result = scale * func(values / scale)
        return result
    return reduce


_REDUCTIONS: dict[str, Callable[[np.ndarray], Any]] = {
    'mean': _without_overflow(np.mean),
    'median': _without_overflow(np.median),
    'first': lambda values: values[0],
    'last': lambda values: values[-1],
    'max': np.max,
    'min': np.min,
    'std': _std,
    'sem': lambda values: _std(values, divisor=np.sqrt(values.size)),
}


def check_reduction(how) -> None:
    """
    校验汇总方式的写法（在计算前调用，尽早报错）。

    Raises
    ------
    ValueError
        不认识的名字。
    TypeError
        既不是名字、函数，也不是 None。
    """
    if how is None or callable(how):
        return
    if not isinstance(how, str):
        raise PlotlibTypeError('compute.reduction_type', choices=', '.join(map(repr, _REDUCTIONS)), value=how)
    if how not in _REDUCTIONS:
        raise PlotlibValueError('compute.reduction_unknown', value=how, choices=', '.join(map(repr, _REDUCTIONS)))


def reduce_values(values, how: Reduction | None, where: str | None = None):
    """
    把一列数值汇总成一个数。

    先提升到至少双精度（精度更高的不降），再去掉 NaN；全是 NaN 时结果为 NaN。

    Parameters
    ----------
    values : array_like
        一列数值（一维；拼接时补的 NaN 会被忽略）。
    how : str, callable or None
        汇总方式：

        - ``'mean'``、``'median'``、``'max'``、``'min'``：均值、中位数、最大值、最小值；
        - ``'first'``、``'last'``：第一个、最后一个有效值；
        - ``'std'``：样本标准差（``ddof=1``），有效值少于 2 个时为 NaN；
        - ``'sem'``：标准误差 ``std / √n``，*n* 是有效值个数；
        - 函数 ``f(values) -> 数``：*values* 是去掉 NaN 的一维数组；
        - None：至多一个有效值，原样取出；多于一个时报错。
    where : str or None, default: None
        用于错误消息的列或数据来源描述。传入字符串时按原文使用。
        省略或传入 None 时，使用当前语言下的通用数据描述。

    Returns
    -------
    numpy.floating
        汇总结果。

    Raises
    ------
    TypeError
        数据是复数（先取模或取实部、虚部）；函数返回的不是一个实数（数组、字符串、None、复数）。
    ValueError
        *how* 为 None 而有效值多于一个。
    """
    check_reduction(how)
    if where is None:
        where = tr('compute.where_values')
    raw = np.asarray(values)
    if np.iscomplexobj(raw):
        raise PlotlibTypeError('compute.reduce_complex', where=where)
    wide = np.promote_types(raw.dtype, np.float64)
    data = raw.astype(wide).ravel()
    data = data[~np.isnan(data)]

    if how is None:
        if data.size > 1:
            raise PlotlibValueError('compute.reduce_ambiguous', where=where, count=data.size)
        return data[0] if data.size else wide.type(np.nan)
    if data.size == 0:
        return wide.type(np.nan)

    func = how if callable(how) else _REDUCTIONS[how]
    returned = func(data)
    result = np.asarray(returned)
    if result.ndim != 0:
        raise PlotlibTypeError('compute.reduce_not_scalar', where=where, shape=result.shape)
    # 汇总结果须为实数标量，NaN 可表示缺失值。
    if not (np.issubdtype(result.dtype, np.integer) or np.issubdtype(result.dtype, np.floating)):
        raise PlotlibTypeError('compute.reduce_not_real', where=where, value=returned)
    return result.astype(np.promote_types(result.dtype, wide))[()]


# 选出某一行的汇总方式：误差直接取那一行的
_ROW_PICKERS: dict[str | None, Callable[[np.ndarray], int]] = {
    None: lambda valid_rows: valid_rows[0],
    'first': lambda valid_rows: valid_rows[0],
    'last': lambda valid_rows: valid_rows[-1],
}


def reduce_with_error(values, errors, how: Reduction | None, where: str | None = None):
    """
    汇总一列数值，并按原行对齐取出显示用的误差（误差来自另一个通道）。

    先由数值列确定有效行（非 NaN）。``'first'``、``'last'``、``'max'``、``'min'`` 和 None 选中某一行，
    误差取同一行的；``'mean'``、``'median'``、``'std'``、``'sem'`` 和函数对有效行的误差用同一个 *how* 汇总。
    对应行没有误差时误差为 NaN。这是显示规则，误差传递由调用方负责。

    Parameters
    ----------
    values, errors : array_like
        数值列和误差列，行数相同。
    how : str, callable or None
        汇总方式，见 `reduce_values`。
    where : str or None, default: None
        用于错误消息的数据来源描述，见 `reduce_values`。
        省略或传入 None 时，使用当前语言下的通用数据描述。

    Returns
    -------
    tuple
        ``(数值, 误差)``。

    Raises
    ------
    ValueError
        误差列的有效行里有负数；其余同 `reduce_values`。

    Examples
    --------
    第一个有效值在第 2 行，误差也取第 2 行，即 10 ± 1：

    >>> value, error = reduce_with_error([np.nan, 10], [9, 1], 'first')
    """
    if where is None:
        where = tr('compute.where_values')
    value = reduce_values(values, how, where)
    data = np.asarray(values, dtype=np.promote_types(np.asarray(values).dtype, np.float64)).ravel()
    error_data = np.asarray(errors, dtype=np.promote_types(np.asarray(errors).dtype, np.float64)).ravel()
    valid_rows = np.flatnonzero(~np.isnan(data))
    used = error_data[valid_rows]
    if np.any(used[~np.isnan(used)] < 0):
        raise PlotlibValueError('compute.errors_negative', where=where)
    if valid_rows.size == 0:
        return value, error_data.dtype.type(np.nan)

    # 仅对字符串查找汇总方法。可调用对象可能不可哈希。
    name = 'function' if callable(how) else how
    if name in ('max', 'min'):
        pick = np.argmax if name == 'max' else np.argmin
        row = valid_rows[pick(data[valid_rows])]
    elif name in (None, 'first', 'last'):
        row = _ROW_PICKERS[name](valid_rows)
    else:
        return value, reduce_values(used, how, where=tr('compute.where_errors', where=where))
    return value, error_data[row]


# ══════════════════════════════════════════════
# 五、按组汇总：每组一个新样品（柱状图的分组柱高与误差也用它）
# ══════════════════════════════════════════════
@overload
def reduce_groups(groups: Group, how: Reduction | None = 'mean', within: Reduction | None = None,
                  channels: list[int] | None = None, rows: int | None = None) -> DataSet: ...
@overload
def reduce_groups(groups: Group, how: list[Reduction | None] | tuple[Reduction | None, ...],
                  within: Reduction | None = None, channels: list[int] | None = None,
                  rows: int | None = None) -> list[DataSet]: ...


def reduce_groups(groups: Group,
                  how: Reduction | None | list[Reduction | None] | tuple[Reduction | None, ...] = 'mean',
                  within: Reduction | None = None, channels: list[int] | None = None,
                  rows: int | None = None) -> DataSet | list[DataSet]:
    """
    对每个分组生成一个结果样品。

    每个样品先按通道汇总为一个值，再按通道对组内的样品汇总值做统计。因此，原始行数不同的样品各贡献一个值。
    样品属于多个分组时，分别计入各组。汇总方式见 `reduce_values`。

    Parameters
    ----------
    groups : Group
        分组，数据取自它绑定的数据集。
    how : str, callable, None or list of them, default: 'mean'
        组内跨样品的汇总方式，如 ``'mean'``、``'std'``、``'sem'`` （*n* 是有效的样品个数）。
        可传入多种汇总方式。组内的各项统计共享同一批按 *within* 计算的样品汇总值。
    within : str, callable or None, default: None
        每个样品内多行的汇总方式；None 表示每个样品的每个通道至多一个有效值。
    channels : list of int, optional
        参与计算的通道号，按书写顺序排列；None 表示数据集里的全部通道（从小到大）。
    rows : int, optional
        每列只用前 *rows* 行（如绘图的 ``plotrange``）；None 用全部行。

    Returns
    -------
    DataSet or list of DataSet
        每个分组一个新样品，样品号按分组顺序从 0 起，名字是组名；每列一个值（一行）。
        结果的第 *i* 个通道对应 ``channels[i]``，单位是该通道的单位。*how* 是列表时按它的顺序返回列表。

    Raises
    ------
    ValueError
        汇总方式未知、组内样品缺少指定通道、样品汇总值为无穷大，或以 ``None`` 汇总多个有效值。
    TypeError
        汇总方式的类型不对；数据是复数；函数返回的不是一个数。

    Examples
    --------
    每组的平均强度和组内样品之间的标准误差（每个样品先取最大值，两种统计用同一批值）：

    >>> import numpy as np
    >>> from plotlib import DataSet, Group, reduce_groups
    >>> data = DataSet().form_array(np.array([2., 4.]), ['A'], ['V'], 7)
    >>> data = data.expandata(DataSet().form_array(np.array([3., 8.]), ['B'], ['V'], 9))
    >>> groups = Group(data, {'control': {'num': [7, 9]}})
    >>> mean, sem = reduce_groups(groups, ['mean', 'sem'], within='max', channels=[0])
    >>> mean.data.tolist(), sem.data.round(3).tolist()
    ([[6.0]], [[2.0]])
    """
    several = isinstance(how, (list, tuple))
    hows: list[Reduction | None] = list(how) if isinstance(how, (list, tuple)) else [how]
    for one in (*hows, within):
        check_reduction(one)
    dataset = groups.dataset
    positions = dataset.column_positions        # 先校验数据集的当前状态
    if channels is None:
        channels = sorted(set(dataset.channel_idx))
    for channel in channels:
        if not _is_index(channel):
            raise PlotlibTypeError('compute.channel_type', value=channel)
    if rows is not None and not _is_index(rows):
        raise PlotlibTypeError('compute.rows_type', value=rows)

    results = [DataSet() for _ in hows]
    for result_sample_idx, group_name in enumerate(groups.names):
        result_rows: list[list] = [[] for _ in hows]     # 每种汇总方式的一行结果
        units = []
        for channel in channels:
            sample_values = []                  # 每个样品只汇总一次，下面各种统计共用
            for sample in groups.sample_ids(group_name):
                position = positions.get((sample, channel))
                if position is None:
                    raise PlotlibValueError('compute.group_channel_missing', group=group_name, sample=sample,
                                            channel=channel)
                sample_values.append(reduce_values(
                    dataset.data[:rows, position], within,
                    where=tr('compute.where_group_sample', group=group_name, name=dataset.names[position],
                             sample=sample, unit=dataset.units[position])))
            unit = dataset.units[positions[(groups.sample_ids(group_name)[0], channel)]]
            # 在组内汇总前拦截无穷大，避免相反符号的无穷大求均值时产生 NaN。
            for sample, value in zip(groups.sample_ids(group_name), sample_values):
                if np.isinf(value):
                    name = dataset.names[positions[(sample, channel)]]
                    raise PlotlibValueError('compute.group_infinite_value', group=group_name, name=name, sample=sample,
                                            unit=unit, value=value)
            for row, one in zip(result_rows, hows):
                where = tr('compute.where_group_across', group=group_name, unit=unit)
                row.append(reduce_values(sample_values, one, where=where))
            units.append(unit)

        for result, row in zip(results, result_rows):
            result.expandata(DataSet().form_array(
                data=np.array([row]).reshape(1, len(channels)),
                name=[group_name] * len(channels),
                unit=units,
                sample_idx=result_sample_idx,
                repeat_times=len(channels),
            ))
    return results if several else results[0]


# ══════════════════════════════════════════════
# 六、逐样品汇总（其余算子在 operators.py，这里导入后登记，`plotlib.compute.*` 照旧可用）
# ══════════════════════════════════════════════
def reduce_columns(values, *, how: Reduction | None = 'mean') -> np.ndarray:
    """
    每列汇总成一个值，结果是一行。

    Parameters
    ----------
    values : array_like
        二维数组（行 × 列）；一维数组当一列。
    how : str, callable or None, default: 'mean'
        汇总方式见 `reduce_values`。汇总前先去掉 NaN。

    Returns
    -------
    numpy.ndarray
        形状 ``(1, 列数)``；输入是一维时形状 ``(1,)``。

    Raises
    ------
    ValueError, TypeError
        同 `reduce_values`；*values* 不是一维或二维时报 `ValueError`。

    Examples
    --------
    >>> from plotlib.compute import reduce_columns
    >>> reduce_columns([[1.0, 4.0], [3.0, 8.0]], how='max')
    array([[3., 8.]])
    """
    data, flat = _as_table(values, 'reduce_columns')
    result = np.array([[reduce_values(data[:, column], how) for column in range(data.shape[1])]])
    return result[0] if flat else result


# ══════════════════════════════════════════════
# 七、登记内置计算（新算子在这里加一行）
# ══════════════════════════════════════════════
register_operation('norm', norm, needs_x=False, mode='append', units='|{y}|')
register_operation('normalize', normalize, needs_x=False, mode='append', units='norm({y})')
register_operation('smooth', smooth, needs_x=False, mode='append', units='{y}')
register_operation('derivative', derivative, needs_x=True, mode='append', units='d({y})/d({x})')
register_operation('reduce', reduce_columns, needs_x=False, mode='extract', units='{y}', label_param='how')
register_operation('zero', zero, needs_x=False, mode='append', units='{y}')
register_operation('scale', scale, needs_x=False, mode='append', units='{y}')
register_operation('integrate', integrate, needs_x=True, mode='append', units='∫({y})d({x})')
register_operation('baseline', _corrected_and_baseline, needs_x=True, mode='append',
                   units=('{y}', 'baseline({y})'), parts=('corrected', 'baseline'))
register_operation('filter', butterworth, needs_x=True, mode='append', units='{y}', label_param='kind')
register_operation('onset', onset, needs_x=True, mode='extract', units='{x}')
