"""数据集编辑与表格互通，包括裁行、筛行、排序、选择和删除通道、拆分与拼接样品、样品重排及元数据修改。

编辑函数接收数据集并返回独立的新数据集。保留列的 ``father_idx``、``initial_idx`` 沿用各输入数据集的值，
合成的列（序号、生成的 X）记 -1。调用者可连续组合操作，输入数值及元数据均保持不变。
输入是输出表（`~plotlib.OutputTable`）时结果也是输出表，几份里有一份是输出表时同样如此；输出表不检查同一通道的标题是否一致。
表格接口支持制表符文本及结构化数值副本。结果统一经过 `~plotlib.dataset.DataSet.update_attributes` 校验和更新派生属性。

行号采用零基半开区间 ``[起点, 终点)``，仅接受非负整数；超出行数的部分忽略。

处理操作通过 `edit_operations` 提供只读登记表，每项描述参数的类型、约束及操作后的行和编号保持条件。
桌面程序据此生成表单，脚本可用 `register_edit` 登记自定义操作。参数的实际取值仍由相应处理函数校验。

Examples
--------
>>> import numpy as np
>>> from plotlib import DataSet, trim_rows
>>> data = DataSet().form_array(np.array([[0., 10.], [1., 11.], [2., 12.]]), ['A', 'A'], ['t (s)', 'V'], 0, 2)
>>> trim_rows(data, 1, x=None).data.tolist()
[[1.0, 11.0], [2.0, 12.0]]
"""
from __future__ import annotations

import csv
import inspect
import io
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Literal, cast, get_args

import numpy as np

from .dataset import DataSet, _is_index
from .errors import PlotlibTypeError, PlotlibValueError
from .operators.core import _UNIFORM_RTOL, _checked_span, _span_tolerance

type RowBound = int | Mapping[tuple[int, int], int | None] | None

# ── 内部基本方法 ─────────────────────────────────
def _result_type[D: DataSet](datasets: Iterable[D]) -> type[D]:
    """结果的类型：有一份输入不查标题（输出表）就用它的类型，否则是 `DataSet`。"""
    return next((type(dataset) for dataset in datasets if not dataset._titles_checked), cast(type[D], DataSet))


def _assembled[D: DataSet](dataset: D, columns: Sequence[tuple[np.ndarray, str, str, int, int, int]]) -> D:
    """
    按 ``(数值, 名字, 标题, 样品号, father_idx, initial_idx)`` 逐列组成新的数据集。

    行数取各列最长的，短的列末尾补 NaN（只在需要补时把整数提升成浮点）；末尾每一列都是 NaN 的行去掉
    （例如只把最长的样品裁短时，其余样品原来补齐的行）；数值都是副本。
    """
    return _assembled_as(_result_type([dataset]), dataset.data.dtype, columns)


def _assembled_as[D: DataSet](kind: type[D], dtype,
                              columns: Sequence[tuple[np.ndarray, str, str, int, int, int]]) -> D:
    """`_assembled` 按给定的结果类型和数值类型组列（拼几份数据集时用它们的共同类型）。"""
    rows = max((values.shape[0] for values, *_ in columns), default=0)
    dtype = np.result_type(dtype, *(values.dtype for values, *_ in columns))     # 混入浮点列（序号、X）时随之提升
    if any(values.shape[0] < rows for values, *_ in columns):
        dtype = np.result_type(dtype, np.float64)
        data = np.full((rows, len(columns)), np.nan, dtype=dtype)
    else:
        data = np.empty((rows, len(columns)), dtype=dtype)                      # 不用补：整数保持整数，不拿 NaN 填
    for position, (values, *_) in enumerate(columns):
        data[:values.shape[0], position] = values
    if data.shape[1] and np.issubdtype(data.dtype, np.inexact):     # 末尾每列都是 NaN 的行是补齐的，不算行
        data = data[:_filled_rows(data)]
    out = kind()
    out.data = data
    out.names = [column[1] for column in columns]
    out.units = [column[2] for column in columns]
    out.sample_idx = [column[3] for column in columns]
    out.father_idx = [column[4] for column in columns]
    out.initial_idx = [column[5] for column in columns]
    return out.update_attributes()


def _kept(dataset: DataSet, position: int, values: np.ndarray | None = None) -> tuple:
    """原数据集第 *position* 列（或换成 *values*）连同它的元数据，来源原样带着。"""
    return (dataset.data[:, position] if values is None else values, dataset.names[position], dataset.units[position],
            dataset.sample_idx[position], dataset.father_idx[position], dataset.initial_idx[position])


def _delete_rows[D: DataSet](dataset: D, ranges: Mapping[int, Iterable[tuple[int, int]]]) -> D:
    """
    按列删行：``{列位置: [(起, 止), …]}`` 里的行删掉，后面的行往前补；超出行数的部分忽略。

    范围已经检查过（非负整数、起点不大于终点）；没写的列不动。
    """
    columns = []
    for position in range(dataset.data.shape[1]):
        values = dataset.data[:, position]
        spans = list(ranges.get(position, ()))
        if spans:
            keep = np.ones(values.shape[0], dtype=bool)
            for start, end in spans:
                keep[start:end] = False
            values = values[keep]
        columns.append(_kept(dataset, position, values))
    return _assembled(dataset, columns)


def _row(value) -> int:
    """行号或长度：非负整数（不收 bool、浮点和负索引）。"""
    if not _is_index(value):
        raise PlotlibTypeError('editdataset.row_type', value=value)
    if value < 0:
        raise PlotlibValueError('editdataset.row_negative', value=value)
    return int(value)


def _samples(dataset: DataSet) -> list[int]:
    """样品号，按在数据集里第一次出现的顺序。"""
    return list(dict.fromkeys(dataset.sample_idx))


# ── 按行 ─────────────────────────────────────────
def trim_rows[D: DataSet](dataset: D, start: RowBound = None, end: RowBound = None, *, length: int | None = None,
              channels: Iterable[int] | None = None, x: int | Literal['index'] | None = 'index') -> D:
    """
    按各样品、通道的零基行位置裁切，保留 ``[start, end)`` 并将结果从第 0 行开始排列。

    各通道可以有各自的起止行，例如从 `~plotlib.compute.point_rows` 读出的各通道起始点，裁完后各通道都从起始点开始。

    Parameters
    ----------
    dataset : DataSet
        要裁的数据集，不会被修改。
    start, end : int, mapping or None, default: None
        起点（包含）和终点（不包含）。写整数时所有要裁的通道都用它；写字典 ``{(样品号, 通道号): 行号或 None}``
        时各通道用自己的，字典里的值为 None 表示未检出（保留该列并填充 NaN），要裁的通道缺键时报错（未参与检测），
        不在 *channels* 里的键不用。顶层写 None 表示这一端不设限：起点从第 0 行，终点到最后一行。
    length : int or None, default: None
        从起点开始保留的行数，允许为 0，与 *end* 互斥。
    channels : iterable of int or None, default: None
        要裁的通道号；None 时裁除 X 通道以外的所有通道。没列进来的通道原样保留，不裁也不删。
    x : {'index'} or int or None, default: 'index'
        每个样品的通道 0 放一列新 X，长度是这个样品裁过的通道里最长的有效行数（去掉末尾的 NaN）：
        ``'index'`` 是序号 0, 1, 2, …，标题 ``'index'``；写通道号时按这个通道在样品内的等距步长生成从 0 开始的 X，
        标题沿用这个通道，原通道不再输出；None 不加 X 列。

    Returns
    -------
    DataSet
        新数据集，各样品的列按样品第一次出现的顺序排在一起。其余通道按原顺序排在 X 列之后；保留下来的列 ``father_idx``、``initial_idx`` 原样带着，
        新 X 列都是 -1。

    Raises
    ------
    TypeError
        行号或长度不是整数（包括 bool 和浮点）；*x* 不是 ``'index'``、通道号或 None。
    ValueError
        行号或长度是负数；起点大于终点；*end* 和 *length* 一起给；字典缺少要裁的（样品, 通道）；
        *channels* 里有数据集没有的通道或 X 通道；X 通道在某个样品里缺失、有效值不到两个或不等距
        （有效行之间的间隔和平均间隔差超过 1e-6 倍；有无穷，或有效行中间断开也算不等距，开头和末尾的缺测不算）。

    Notes
    -----
    ``slice_x`` 按 x 的值裁，两端都包含；这里按行号裁，终点不包含，所以 ``[a, b)`` 和 ``[b, c)`` 两段正好接上。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib import DataSet, trim_rows
    >>> t = np.arange(5) * 0.5
    >>> data = DataSet().form_array(np.column_stack([t, 10 + t, 20 + t]), ['A'] * 3, ['t (s)', 'V1', 'V2'], 0, 3)
    >>> cut = trim_rows(data, {(0, 1): 1, (0, 2): 3}, channels=[1, 2], x=0)   # 各通道从自己的起点开始
    >>> cut.units, cut.data.tolist()
    (['t (s)', 'V1', 'V2'], [[0.0, 10.5, 21.5], [0.5, 11.0, 22.0], [1.0, 11.5, nan], [1.5, 12.0, nan]])
    """
    dataset = dataset.ensure_updated()
    x_channel = _checked_x(x)
    if end is not None and length is not None:
        raise PlotlibValueError('editdataset.trim_end_length')
    top_start, top_end = (bound if bound is None or isinstance(bound, Mapping) else _row(bound)
                          for bound in (start, end))
    length = None if length is None else _row(length)
    listed = _trimmed_channels(dataset, channels, x_channel)

    columns = []
    for sample in _samples(dataset):
        own = [p for p, owner in enumerate(dataset.sample_idx) if owner == sample]
        trimmed: dict[int, np.ndarray] = {}
        for position in own:
            channel = dataset.channel_idx[position]
            if channel in listed:
                trimmed[position] = _trimmed(dataset.data[:, position], sample, channel, top_start, top_end, length)
        if x is not None:
            columns.append(_new_x(dataset, sample, x_channel, max(map(_valid_length, trimmed.values()), default=0)))
        for position in own:
            if x_channel is not None and dataset.channel_idx[position] == x_channel:
                continue
            columns.append(_kept(dataset, position, trimmed.get(position)))
    return _assembled(dataset, columns)


def _checked_x(x) -> int | None:
    """*x* 的写法：返回 X 通道号，``'index'`` 和 None 返回 None。"""
    if x is None or (isinstance(x, str) and x == 'index'):
        return None
    if not _is_index(x):
        raise PlotlibTypeError('editdataset.x_type', value=x)
    return int(x)


def _trimmed_channels(dataset: DataSet, channels, x_channel: int | None) -> set[int]:
    """要裁的通道号：None 是 X 通道以外的全部；有数据集没有的通道、或列进了 X 通道时报错。"""
    existing = set(dataset.channel_idx)
    if channels is None:
        return existing - {x_channel}
    listed = set()
    for channel in channels:
        if not _is_index(channel) or channel not in existing:
            raise PlotlibValueError('editdataset.channel_unknown', channel=channel, channels=sorted(existing))
        if channel == x_channel:
            raise PlotlibValueError('editdataset.trim_x_channel', channel=channel)
        listed.add(int(channel))
    return listed


def _bound(bound, sample: int, channel: int, name: str) -> tuple[bool, int | None]:
    """
    一个（样品, 通道）的边界，返回 ``(检出了没有, 行号)``。

    顶层的整数照旧，None 是这一端不设限；字典里取这一项，缺键报错（没做过检测），值为 None 是没检出。
    """
    if not isinstance(bound, Mapping):
        return True, bound
    if (sample, channel) not in bound:
        raise PlotlibValueError('editdataset.trim_missing', sample=sample, channel=channel, bound=name)
    value = bound[(sample, channel)]
    return (False, None) if value is None else (True, _row(value))


def _trimmed(values: np.ndarray, sample: int, channel: int, start, end, length: int | None) -> np.ndarray:
    """一列裁出 ``[起点, 终点)``；没检出时为空。"""
    found_start, first = _bound(start, sample, channel, 'start')
    found_end, last = _bound(end, sample, channel, 'end')
    if not (found_start and found_end):
        return values[:0]
    first = 0 if first is None else first
    if length is not None:
        last = first + length
    if last is not None and first > last:
        raise PlotlibValueError('editdataset.trim_order', sample=sample, channel=channel, start=first, end=last)
    return values[first:last]


def _valid_length(values: np.ndarray) -> int:
    """去掉末尾 NaN 以后的行数。"""
    filled = np.flatnonzero(~np.isnan(values))
    return int(filled[-1]) + 1 if filled.size else 0


def _new_x(dataset: DataSet, sample: int, x_channel: int | None, rows: int) -> tuple:
    """一个样品的新 X 列：序号，或按 X 通道的等距步长从 0 开始；名字用样品名，来源记 -1。"""
    name = dataset.names[dataset.column_positions[(sample, 0)]]
    if x_channel is None:
        return np.arange(rows, dtype=np.float64), name, 'index', sample, -1, -1
    position = dataset.column_positions.get((sample, x_channel))
    if position is None:
        raise PlotlibValueError('editdataset.x_missing', sample=sample, channel=x_channel)
    step = _uniform_step(dataset.data[:, position], sample, x_channel)
    return step * np.arange(rows, dtype=np.float64), name, dataset.units[position], sample, -1, -1


def _uniform_step(x: np.ndarray, sample: int, channel: int) -> float:
    """
    X 通道在样品内的等距步长，判定和等距处理一致（相对误差 1e-6）。

    开头、末尾的缺测不算；有无穷、有效行中间断开（哪怕剩下的恰好等距）都算不等距。
    """
    if np.iscomplexobj(x):
        raise PlotlibValueError('editdataset.x_uneven', sample=sample, channel=channel)
    x = np.asarray(x, dtype=np.float64)
    rows = np.flatnonzero(~np.isnan(x))
    if rows.size < 2:
        raise PlotlibValueError('editdataset.x_step', sample=sample, channel=channel)
    if np.isinf(x).any() or rows[-1] - rows[0] + 1 != rows.size:
        raise PlotlibValueError('editdataset.x_uneven', sample=sample, channel=channel)
    x = x[rows]
    count = x.shape[0]
    with np.errstate(over='ignore', invalid='ignore'):
        step = x[-1] / (count - 1) - x[0] / (count - 1)        # 先除再减，跨度接近浮点上限也不溢出
        gaps = np.diff(x)
        uniform = bool(np.isfinite(step) and step != 0 and np.abs(gaps - step).max() <= _UNIFORM_RTOL * abs(step))
    if not uniform:
        raise PlotlibValueError('editdataset.x_uneven', sample=sample, channel=channel)
    return float(step)


def delete_rows[D: DataSet](dataset: D, ranges: Iterable[Sequence[int]], *, samples: Iterable[int] | None = None) -> D:
    """
    删除选定样品的整行（该样品的全部通道），其余数据行按原顺序前移。

    Parameters
    ----------
    dataset : DataSet
        要改的数据集，不会被修改。
    ranges : iterable of (int, int)
        要删的行，每段写 ``(起点, 终点)``，半开区间；几段可以重叠，取并集；超出行数的部分忽略。
    samples : iterable of int or None, default: None
        只删这些样品的行；None 是所有样品。

    Returns
    -------
    DataSet
        新数据集，列和来源都不变。

    Raises
    ------
    TypeError
        行号不是整数（包括 bool 和浮点）。
    ValueError
        某段不是两个数；行号是负数；起点大于终点；*samples* 里有数据集没有的样品。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib import DataSet, delete_rows
    >>> data = DataSet().form_array(np.arange(5.0), ['A'], ['V'], 0)
    >>> delete_rows(data, [(1, 3)]).data.ravel().tolist()
    [0.0, 3.0, 4.0]
    """
    dataset = dataset.ensure_updated()
    spans = [_checked_range(span) for span in ranges]
    existing = _samples(dataset)
    chosen = existing if samples is None else _checked_samples(dataset, samples)
    return _delete_rows(dataset, {position: spans for position, owner in enumerate(dataset.sample_idx)
                                  if owner in chosen})


def _checked_range(span) -> tuple[int, int]:
    """一段 ``(起点, 终点)``：两个非负整数，起点不大于终点。"""
    if isinstance(span, (str, bytes)) or not isinstance(span, Sequence) or len(span) != 2:
        raise PlotlibValueError('editdataset.range_shape', value=span)
    start, end = _row(span[0]), _row(span[1])
    if start > end:
        raise PlotlibValueError('editdataset.range_order', start=start, end=end)
    return start, end


def mask_rows[D: DataSet](dataset: D, channel: int, *, low: float | None = None, high: float | None = None,
              keep: bool = True, samples: Iterable[int] | None = None) -> D:
    """
    根据指定通道的数值筛选各样品的整行，范围为闭区间 ``[low, high]``。

    Parameters
    ----------
    dataset : DataSet
        输入数据集，数值及元数据保持不变。
    channel : int
        用于判断范围的样品内通道号。
    low, high : float or None, default: None
        范围的下限和上限，两端均包含。None 表示该端不限，至少指定一端。
    keep : bool, default: True
        True 留下范围里的行，False 删掉范围里的行。
    samples : iterable of int or None, default: None
        只改这些样品；None 是所有样品。

    Returns
    -------
    DataSet
        新数据集。保留行按原顺序向前对齐，样品内所有通道同步筛选，列和来源不变。

    Raises
    ------
    TypeError
        *low*、*high* 不是实数（包括 bool、复数和 NaN）；*keep* 不是 True 或 False。
    ValueError
        两端都没给；下限大于上限；没有这个通道或某个样品缺它；这个通道是复数；*samples* 里有数据集没有的样品。

    Notes
    -----
    指定通道为 NaN 的行视为范围外，``keep=True`` 时删除，``keep=False`` 时保留。
    清理样品有效数据区中的缺测行可使用 `drop_empty_rows`。末尾补齐的 NaN 不计入有效行，短样品在组装结果时重新补齐。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib import DataSet, mask_rows
    >>> data = DataSet().form_array(np.array([[0., 5.], [1., 50.], [2., 7.]]), ['A', 'A'], ['t (s)', 'V'], 0, 2)
    >>> mask_rows(data, 1, high=10).data.tolist()
    [[0.0, 5.0], [2.0, 7.0]]
    """
    dataset = dataset.ensure_updated()
    bounds = _number(low, 'low'), _number(high, 'high')
    keep = _flag(keep, 'keep')
    if bounds == (None, None):
        raise PlotlibValueError('editdataset.mask_no_bound')
    if None not in bounds and bounds[0] > bounds[1]:            # type: ignore[operator]
        raise PlotlibValueError('editdataset.mask_order', low=low, high=high)
    [channel] = _checked_channels(dataset, [channel])
    kept = {}
    for sample in _chosen_samples(dataset, samples):
        values = _real_column(dataset, sample, channel)
        inside = ~np.isnan(values)
        with np.errstate(invalid='ignore'):
            if bounds[0] is not None:
                inside &= values >= bounds[0]
            if bounds[1] is not None:
                inside &= values <= bounds[1]
        kept[sample] = np.flatnonzero(inside if keep else ~inside)
    return _rows_kept(dataset, kept)


def crop_rows[D: DataSet](dataset: D, span: Sequence[float | None], *, x: int | Literal['index'] = 'index',
                          samples: Iterable[int] | None = None) -> D:
    """
    各样品只留 X 落在 *span* 里的行，样品的全部通道一起裁；用来把几个样品裁到同一段再放在一起算。

    和 `~plotlib.operators.slice_x` 的范围规则相同，但保留原来的通道和编号，X 的数值不变。

    Parameters
    ----------
    dataset : DataSet
        输入数据集，数值及元数据保持不变。
    span : tuple of (float or None)
        ``(起, 止)``，两端都包含，一端为 None 时该侧不限。
    x : int or 'index', default: 'index'
        按哪个通道判断。``'index'`` 是行序号，从 0 数。
    samples : iterable of int or None, default: None
        只裁这些样品；None 是所有样品。

    Returns
    -------
    DataSet
        新数据集，保留的行按原顺序向前对齐，列和来源不变。范围里没有点的样品得 0 行。

    Raises
    ------
    TypeError
        *span* 不是两个数（或 None）；*x* 不是通道号或 ``'index'``。
    ValueError
        *span* 有 NaN 或起点大于终点；没有这个通道、某个样品缺它，或它是复数；*samples* 里有数据集没有的样品。

    Notes
    -----
    按通道判断时，两端各放宽典型点间隔的百万分之一，端点上的点不会因为舍入误差丢掉。
    不要求 X 单调：X 来回时，落在范围里的几段都保留。X 不是有限值的行去掉。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib import DataSet, crop_rows
    >>> data = DataSet().form_array(np.array([[0., 5.], [1., 6.], [2., 7.]]), ['A', 'A'], ['t (s)', 'V'], 0, 2)
    >>> crop_rows(data, (1, None), x=0).data.tolist()
    [[1.0, 6.0], [2.0, 7.0]]
    >>> crop_rows(data, (0, 1)).data.tolist()
    [[0.0, 5.0], [1.0, 6.0]]
    """
    dataset = dataset.ensure_updated()
    if span is None:
        raise PlotlibTypeError('compute.span_type', value=span)
    start, stop = _checked_span(span)
    if x is None:
        raise PlotlibTypeError('editdataset.x_type', value=x)
    channel = _checked_x(x)
    if channel is not None:
        [channel] = _checked_channels(dataset, [channel])
    kept = {}
    for sample in _chosen_samples(dataset, samples):
        if channel is None:
            rows = np.arange(_sample_length(dataset, sample))
            kept[sample] = rows[(rows >= start) & (rows <= stop)]
            continue
        values = _real_column(dataset, sample, channel).astype(np.float64)
        valid = np.isfinite(values)
        with np.errstate(invalid='ignore'):
            tolerance = _span_tolerance(values, valid, 0.0)
            kept[sample] = np.flatnonzero(valid & (values >= start - tolerance) & (values <= stop + tolerance))
    return _rows_kept(dataset, kept)


def sort_rows[D: DataSet](dataset: D, channel: int, *, descending: bool = False,
              samples: Iterable[int] | None = None) -> D:
    """
    按指定通道的数值对各样品进行稳定排序，同一样品内的所有通道同步重排行。

    Parameters
    ----------
    dataset : DataSet
        要改的数据集，不会被修改。
    channel : int
        用于排序的样品内通道号。
    descending : bool, default: False
        True 从大到小，False 从小到大。
    samples : iterable of int or None, default: None
        只排这些样品；None 是所有样品。

    Returns
    -------
    DataSet
        新数据集，列和来源不变。相等值保持原相对顺序，NaN 始终按原相对顺序排在末尾。

    Raises
    ------
    TypeError
        *descending* 不是 True 或 False。
    ValueError
        没有这个通道或某个样品缺它；这个通道是复数；*samples* 里有数据集没有的样品。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib import DataSet, sort_rows
    >>> data = DataSet().form_array(np.array([[2., 7.], [0., 5.], [1., 6.]]), ['A', 'A'], ['t (s)', 'V'], 0, 2)
    >>> sort_rows(data, 0).data.tolist()
    [[0.0, 5.0], [1.0, 6.0], [2.0, 7.0]]
    """
    dataset = dataset.ensure_updated()
    descending = _flag(descending, 'descending')
    [channel] = _checked_channels(dataset, [channel])
    kept = {}
    for sample in _chosen_samples(dataset, samples):
        values = _real_column(dataset, sample, channel)
        empty = np.isnan(values)
        filled = np.flatnonzero(~empty)
        ranks = np.unique(values[filled], return_inverse=True)[1].ravel()     # 按名次排：整数和浮点都能取反
        order = np.argsort(-ranks if descending else ranks, kind='stable')
        kept[sample] = np.concatenate([filled[order], np.flatnonzero(empty)])
    return _rows_kept(dataset, kept)


def drop_empty_rows[D: DataSet](dataset: D, *, how: Literal['all', 'any'] = 'all',
                                channels: Iterable[int] | None = None,
                                samples: Iterable[int] | None = None) -> D:
    """
    按指定通道中的缺测值删除样品有效数据区内的整行。

    Parameters
    ----------
    dataset : DataSet
        要改的数据集，不会被修改。
    how : {'all', 'any'}, default: 'all'
        ``'all'`` 删除被检查通道全部为 NaN 的行，``'any'`` 删除至少一个被检查通道为 NaN 的行。
    channels : iterable of int or None, default: None
        只看这些通道；None 是样品的全部通道。
    samples : iterable of int or None, default: None
        只改这些样品；None 是所有样品。

    Returns
    -------
    DataSet
        新数据集。保留行按原顺序向前对齐，列和来源不变。操作范围为各样品的有效行，短样品在组装时重新补齐。

    Raises
    ------
    ValueError
        *how* 不认识；*channels* 为空、有数据集没有的通道或某个样品缺其中的通道；*samples* 里有数据集没有的样品。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib import DataSet, drop_empty_rows
    >>> data = DataSet().form_array(np.array([[0., 5.], [np.nan, np.nan], [2., 7.]]), ['A', 'A'], ['t (s)', 'V'], 0, 2)
    >>> drop_empty_rows(data).data.tolist()
    [[0.0, 5.0], [2.0, 7.0]]
    """
    dataset = dataset.ensure_updated()
    if not (isinstance(how, str) and how in ('all', 'any')):
        raise PlotlibValueError('editdataset.how_invalid', value=how)
    listed = None if channels is None else _checked_channels(dataset, channels)
    if listed is not None and not listed:
        raise PlotlibValueError('editdataset.pick_empty')
    kept = {}
    for sample in _chosen_samples(dataset, samples):
        rows = _sample_length(dataset, sample)
        if listed is None:
            own = [position for position, owner in enumerate(dataset.sample_idx) if owner == sample]
        else:
            own = [_position(dataset, sample, channel) for channel in listed]
        empty = np.isnan(dataset.data[:rows, own])
        kept[sample] = np.flatnonzero(~(empty.all(axis=1) if how == 'all' else empty.any(axis=1)))
    return _rows_kept(dataset, kept)


def _rows_kept[D: DataSet](dataset: D, kept: Mapping[int, np.ndarray]) -> D:
    """按样品取行：``{样品号: 行位置}``（按新顺序）的这些行组成样品的新列，没写的样品不动。"""
    columns = []
    for position in range(dataset.data.shape[1]):
        rows = kept.get(dataset.sample_idx[position])
        columns.append(_kept(dataset, position, None if rows is None else dataset.data[rows, position]))
    return _assembled(dataset, columns)


def _chosen_samples(dataset: DataSet, samples: Iterable[int] | None) -> list[int]:
    """要改的样品：None 是全部，否则检查都在数据集里。"""
    return _samples(dataset) if samples is None else _checked_samples(dataset, samples)


def _sample_length(dataset: DataSet, sample: int) -> int:
    """样品的有效行数：它的各列去掉末尾 NaN 后最长的那个。"""
    return max((_valid_length(dataset.data[:, position]) for position, owner in enumerate(dataset.sample_idx)
                if owner == sample), default=0)


def _position(dataset: DataSet, sample: int, channel: int) -> int:
    """（样品, 通道）的列位置；样品缺这个通道时报错。"""
    position = dataset.column_positions.get((sample, channel))
    if position is None:
        raise PlotlibValueError('editdataset.channel_missing', sample=sample, channel=channel)
    return position


def _real_column(dataset: DataSet, sample: int, channel: int) -> np.ndarray:
    """样品有效行内这个通道的值（按大小比较用）；复数通道报错。"""
    values = dataset.data[:_sample_length(dataset, sample), _position(dataset, sample, channel)]
    if np.iscomplexobj(values):
        raise PlotlibValueError('editdataset.channel_complex', channel=channel)
    return values


def _number(value, field: str) -> float | None:
    """范围的一端：None 或实数（不收 bool、复数和 NaN）。"""
    if value is None:
        return None
    if isinstance(value, (bool, np.bool_)) or not isinstance(value, (int, float, np.integer, np.floating)) \
            or np.isnan(value):
        raise PlotlibTypeError('editdataset.number_type', field=field, value=value)
    return float(value)


def _flag(value, field: str) -> bool:
    """真假值：只收 True、False。"""
    if not isinstance(value, (bool, np.bool_)):
        raise PlotlibTypeError('editdataset.bool_type', field=field, value=value)
    return bool(value)


# ── 按列 ─────────────────────────────────────────
def _take_columns[D: DataSet](dataset: D, positions: Iterable[int]) -> D:
    """按给定顺序保留这些列（列位置），数值和元数据都原样带着。"""
    return _assembled(dataset, [_kept(dataset, position) for position in positions])


def _values(value) -> tuple | None:
    """筛选条件：None 是不筛；一个字符串或数是一个值；其余按几个值。"""
    if value is None:
        return None
    if isinstance(value, (str, bytes)) or not isinstance(value, Iterable):
        return (value,)
    return tuple(value)


def _checked_samples(dataset: DataSet, samples: Iterable[int]) -> list[int]:
    """样品号都要在数据集里。"""
    existing = _samples(dataset)
    chosen = list(samples)
    for sample in chosen:
        if not _is_index(sample) or sample not in existing:
            raise PlotlibValueError('editdataset.sample_unknown', sample=sample, samples=existing)
    return chosen


def _checked_channels(dataset: DataSet, channels: Iterable[int]) -> list[int]:
    """通道号都要在数据集里。"""
    existing = sorted(set(dataset.channel_idx))
    chosen = list(channels)
    for channel in chosen:
        if not _is_index(channel) or channel not in existing:
            raise PlotlibValueError('editdataset.channel_unknown', channel=channel, channels=existing)
    return chosen


def _picked(chosen: list, kind: Literal['channel', 'sample']) -> None:
    """要保留的通道号或样品号：不能空、不能重复。"""
    if not chosen:
        raise PlotlibValueError('editdataset.pick_empty')
    seen = set()
    for value in chosen:
        if value in seen:
            if kind == 'channel':
                raise PlotlibValueError('editdataset.channel_duplicate', channel=value)
            raise PlotlibValueError('editdataset.sample_duplicate', sample=value)
        seen.add(value)


def _text(value, field: str) -> str:
    """标题、名字只收字符串。"""
    if not isinstance(value, str):
        raise PlotlibTypeError('editdataset.text_type', field=field, value=value)
    return value


def delete_channels[D: DataSet](dataset: D, *, samples: int | Iterable[int] | None = None,
                    channels: int | Iterable[int] | None = None, units: str | Iterable[str] | None = None,
                    names: str | Iterable[str] | None = None) -> D:
    """
    删掉同时满足所有给定条件的列。

    Parameters
    ----------
    dataset : DataSet
        要改的数据集，不会被修改。
    samples, channels : int, iterable of int or None, default: None
        样品号、通道号，写一个或几个；None 是不按它筛。
    units, names : str, iterable of str or None, default: None
        列标题、列名字，写一个或几个；None 是不按它筛。

    Returns
    -------
    DataSet
        新数据集。剩下的列按原顺序，通道号按样品内的新顺序重排，来源原样带着。

    Raises
    ------
    ValueError
        四个条件都没给；一列都没匹配上；会删光所有列；*samples*、*channels* 里有数据集没有的样品或通道。
    RuntimeError
        删完以后同一通道在各样品里的标题对不上（``dataset.unit_mismatch``），例如只删了某个样品中间的通道。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib import DataSet, delete_channels
    >>> data = DataSet().form_array(np.ones((2, 3)), ['A'] * 3, ['t (s)', 'V', 'T (C)'], 0, 3)
    >>> delete_channels(data, units='T (C)').units
    ['t (s)', 'V']
    """
    dataset = dataset.ensure_updated()
    filters = [_values(value) for value in (samples, channels, units, names)]
    if all(values is None for values in filters):
        raise PlotlibValueError('editdataset.delete_no_filter')
    if filters[0] is not None:
        _checked_samples(dataset, filters[0])
    if filters[1] is not None:
        _checked_channels(dataset, filters[1])
    fields = (dataset.sample_idx, dataset.channel_idx, dataset.units, dataset.names)
    doomed = [position for position in range(dataset.data.shape[1])
              if all(values is None or field[position] in values for values, field in zip(filters, fields))]
    if not doomed:
        raise PlotlibValueError('editdataset.delete_none')
    if len(doomed) == dataset.data.shape[1]:
        raise PlotlibValueError('editdataset.delete_all')
    return _take_columns(dataset, [position for position in range(dataset.data.shape[1]) if position not in doomed])


def pick_channels[D: DataSet](dataset: D, channels: Iterable[int]) -> D:
    """
    每个样品只留这些通道，按给定的顺序排。

    Parameters
    ----------
    dataset : DataSet
        要改的数据集，不会被修改。
    channels : iterable of int
        要留的通道号，按新顺序；不能空、不能重复。

    Returns
    -------
    DataSet
        新数据集，来源原样带着。

    Raises
    ------
    ValueError
        *channels* 为空、有重复或有数据集没有的通道；某个样品缺其中的通道。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib import DataSet, pick_channels
    >>> data = DataSet().form_array(np.ones((2, 3)), ['A'] * 3, ['t (s)', 'V', 'T (C)'], 0, 3)
    >>> pick_channels(data, [2, 0]).units
    ['T (C)', 't (s)']
    """
    dataset = dataset.ensure_updated()
    chosen = _checked_channels(dataset, channels)
    _picked(chosen, 'channel')
    positions = []
    for sample in _samples(dataset):
        for channel in chosen:
            position = dataset.column_positions.get((sample, channel))
            if position is None:
                raise PlotlibValueError('editdataset.channel_missing', sample=sample, channel=channel)
            positions.append(position)
    return _take_columns(dataset, positions)


def pick_samples[D: DataSet](dataset: D, samples: Iterable[int]) -> D:
    """
    只留这些样品，按给定的顺序排，样品号重编为 0, 1, 2…。

    Parameters
    ----------
    dataset : DataSet
        要改的数据集，不会被修改。
    samples : iterable of int
        要留的样品号，按新顺序；不能空、不能重复。

    Returns
    -------
    DataSet
        新数据集。样品名不变，来源原样带着。

    Raises
    ------
    ValueError
        *samples* 为空、有重复或有数据集没有的样品。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib import DataSet, pick_samples
    >>> data = DataSet().form_array(np.ones((2, 1)), ['A'], ['V'], 0)
    >>> data = data.expandata(DataSet().form_array(np.ones((2, 1)), ['B'], ['V'], 7))
    >>> picked = pick_samples(data, [7, 0])
    >>> picked.sample_idx, picked.names
    ([0, 1], ['B', 'A'])
    """
    dataset = dataset.ensure_updated()
    chosen = _checked_samples(dataset, samples)
    _picked(chosen, 'sample')
    columns = []
    for new, sample in enumerate(chosen):
        for position, owner in enumerate(dataset.sample_idx):
            if owner == sample:
                values, name, unit, _, father, initial = _kept(dataset, position)
                columns.append((values, name, unit, new, father, initial))
    return _assembled(dataset, columns)


def insert_index[D: DataSet](dataset: D, *, at: int = 0, unit: str = 'index') -> D:
    """
    每个样品在通道 *at* 处插一列序号 0, 1, 2…，后面的通道往后挪。

    Parameters
    ----------
    dataset : DataSet
        要改的数据集，不会被修改。
    at : int, default: 0
        新列的通道号，从 0 数，最大是样品的通道数（放在最后）。
    unit : str, default: 'index'
        新列的标题。

    Returns
    -------
    DataSet
        新数据集。序号的长度是这个样品的有效行数（去掉末尾全 NaN 的行），名字用样品名，来源记 -1。

    Raises
    ------
    TypeError
        *at* 不是整数；*unit* 不是字符串。
    ValueError
        *at* 是负数，或超出某个样品的通道数。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib import DataSet, insert_index
    >>> data = DataSet().form_array(np.array([5., 6., 7.]), ['A'], ['V'], 0)
    >>> out = insert_index(data)
    >>> out.units, out.data.tolist()
    (['index', 'V'], [[0.0, 5.0], [1.0, 6.0], [2.0, 7.0]])
    """
    dataset = dataset.ensure_updated()
    at = _row(at)
    unit = _text(unit, 'unit')
    columns = []
    for sample in _samples(dataset):
        own = [position for position, owner in enumerate(dataset.sample_idx) if owner == sample]
        if at > len(own):
            raise PlotlibValueError('editdataset.index_position', at=at, sample=sample, channels=len(own))
        rows = max(_valid_length(dataset.data[:, position]) for position in own)
        index = (np.arange(rows, dtype=np.float64), dataset.names[own[0]], unit, sample, -1, -1)
        kept = [_kept(dataset, position) for position in own]
        columns.extend(kept[:at] + [index] + kept[at:])
    return _assembled(dataset, columns)


def set_units[D: DataSet](dataset: D, units: Mapping[int, str]) -> D:
    """
    改通道标题，所有样品一起改。

    Parameters
    ----------
    dataset : DataSet
        要改的数据集，不会被修改。
    units : mapping of int to str
        ``{通道号: 新标题}``。

    Returns
    -------
    DataSet
        新数据集，数值和来源不变。

    Raises
    ------
    TypeError
        标题不是字符串。
    ValueError
        有数据集没有的通道。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib import DataSet, set_units
    >>> data = DataSet().form_array(np.ones((2, 2)), ['A'] * 2, ['t', 'V'], 0, 2)
    >>> set_units(data, {0: 't (s)'}).units
    ['t (s)', 'V']
    """
    dataset = dataset.ensure_updated()
    _checked_channels(dataset, units)
    titles = {channel: _text(title, 'unit') for channel, title in units.items()}
    columns = []
    for position in range(dataset.data.shape[1]):
        values, name, unit, sample, father, initial = _kept(dataset, position)
        columns.append((values, name, titles.get(dataset.channel_idx[position], unit), sample, father, initial))
    return _assembled(dataset, columns)


def rename_samples[D: DataSet](dataset: D, names: Mapping[int, str]) -> D:
    """
    把样品的所有列改成给定的名字，不做后缀识别。

    Parameters
    ----------
    dataset : DataSet
        要改的数据集，不会被修改。
    names : mapping of int to str
        ``{样品号: 新名字}``。

    Returns
    -------
    DataSet
        新数据集，数值和来源不变。

    Raises
    ------
    TypeError
        名字不是字符串。
    ValueError
        有数据集没有的样品。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib import DataSet, rename_samples
    >>> data = DataSet().form_array(np.ones((2, 2)), ['A'] * 2, ['t', 'V'], 0, 2)
    >>> rename_samples(data, {0: 'Run 1'}).names
    ['Run 1', 'Run 1']
    """
    dataset = dataset.ensure_updated()
    _checked_samples(dataset, names)
    renamed = {sample: _text(name, 'name') for sample, name in names.items()}
    columns = []
    for position in range(dataset.data.shape[1]):
        values, name, unit, sample, father, initial = _kept(dataset, position)
        columns.append((values, renamed.get(sample, name), unit, sample, father, initial))
    return _assembled(dataset, columns)


def split_channels[D: DataSet](dataset: D, x: int, channels: Iterable[int] | None = None, *,
                   y_unit: str | None = None) -> D:
    """
    将各样品中共享 X 通道的多组数据拆分为独立的 (X, Y) 样品。

    适用于多条曲线共用时间或位置列的情况。拆分后每条曲线具有统一通道号 0（X）、1（Y），可独立或批量计算与绘制。

    Parameters
    ----------
    dataset : DataSet
        要拆的数据集，不会被修改。
    x : int
        X 通道号，每个新样品都带一份。
    channels : iterable of int or None, default: None
        要拆分的 Y 通道，按给定顺序生成新样品。None 表示 X 以外的全部通道，按通道号升序处理。
    y_unit : str or None, default: None
        新样品通道 1 的统一标题。None 时沿用原 Y 标题，要求所有拆分结果的 Y 标题相同（输出表不要求）。

    Returns
    -------
    DataSet
        新数据集。样品号按原样品、*channels* 的顺序重编为 0, 1, 2…；样品名写「原名 · 原标题」（Y 没有标题时写
        「原名 · c通道号」）；来源原样带着。

    Raises
    ------
    TypeError
        *y_unit* 不是字符串。
    ValueError
        *channels* 为空、有重复、有数据集没有的通道或列进了 X 通道；某个样品缺 X 或其中的通道；
        没给 *y_unit* 而拆出来的各 Y 标题不一致（同一通道在各样品里的标题要相同）。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib import DataSet, split_channels
    >>> data = DataSet().form_array(np.array([[0., 5., 7.], [1., 6., 8.]]), ['A'] * 3, ['t (s)', 'V', 'V'], 0, 3)
    >>> out = split_channels(data, 0)
    >>> out.sample_idx, out.names
    ([0, 0, 1, 1], ['A · V', 'A · V', 'A · V', 'A · V'])
    """
    dataset = dataset.ensure_updated()
    [x] = _checked_channels(dataset, [x])
    if y_unit is not None:
        y_unit = _text(y_unit, 'y_unit')
    if channels is None:
        chosen = [channel for channel in sorted(set(dataset.channel_idx)) if channel != x]
    else:
        chosen = _checked_channels(dataset, channels)
        if x in chosen:
            raise PlotlibValueError('editdataset.trim_x_channel', channel=x)
    _picked(chosen, 'channel')
    pairs = [(_position(dataset, sample, x), _position(dataset, sample, channel))
             for sample in _samples(dataset) for channel in chosen]
    titles = sorted({dataset.units[y_position] for _, y_position in pairs})
    if y_unit is None and len(titles) > 1 and dataset._titles_checked:
        raise PlotlibValueError('editdataset.split_units', units=titles)
    columns = []
    for new, (x_position, y_position) in enumerate(pairs):
        label = dataset.units[y_position] or f'c{dataset.channel_idx[y_position]}'      # 没有标题时写通道号
        name = f'{dataset.names[y_position]} · {label}'
        x_values, _, x_unit, _, x_father, x_initial = _kept(dataset, x_position)
        y_values, _, unit, _, y_father, y_initial = _kept(dataset, y_position)
        columns.append((x_values, name, x_unit, new, x_father, x_initial))
        columns.append((y_values, name, unit if y_unit is None else y_unit, new, y_father, y_initial))
    return _assembled(dataset, columns)


# ── 多份数据集 ───────────────────────────────────
def join_samples[D: DataSet](datasets: Iterable[D]) -> D:
    """
    几份数据集的样品按顺序接起来，样品号重编为 0, 1, 2…。

    Parameters
    ----------
    datasets : iterable of DataSet
        要接的数据集，按顺序；都不会被修改。

    Returns
    -------
    DataSet
        新数据集。行数不同时短的末尾补 NaN；名字和来源原样带着（来源仍指向各自的上一级数据集）。

    Raises
    ------
    ValueError
        *datasets* 为空。
    RuntimeError
        同一通道在各样品里的标题对不上（``dataset.unit_mismatch``）。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib import DataSet, join_samples
    >>> a = DataSet().form_array(np.array([1., 2.]), ['A'], ['V'], 3)
    >>> b = DataSet().form_array(np.array([5., 6., 7.]), ['B'], ['V'], 3)
    >>> out = join_samples([a, b])
    >>> out.sample_idx, out.data.tolist()
    ([0, 1], [[1.0, 5.0], [2.0, 6.0], [nan, 7.0]])
    """
    parts = [dataset.ensure_updated() for dataset in datasets]
    if not parts:
        raise PlotlibValueError('editdataset.join_empty')
    columns = []
    new = 0
    for dataset in parts:
        for sample in _samples(dataset):
            for position, owner in enumerate(dataset.sample_idx):
                if owner == sample:
                    values, name, unit, _, father, initial = _kept(dataset, position)
                    columns.append((values, name, unit, new, father, initial))
            new += 1
    dtype = np.result_type(*(dataset.data.dtype for dataset in parts))
    return _assembled_as(_result_type(parts), dtype, columns)


def join_columns[D: DataSet](datasets: Iterable[D]) -> D:
    """
    几份数据集按样品号把通道并排拼起来：同号样品的通道接在一起，第 0 行对齐。

    Parameters
    ----------
    datasets : iterable of DataSet
        要拼的数据集，按顺序；样品号要相同（顺序可以不同），都不会被修改。

    Returns
    -------
    DataSet
        新数据集。样品顺序和样品名跟第一份数据集；每个样品先放第一份的通道，再依次放后面各份的，通道号接着往后排；
        行数不同时短的末尾补 NaN；来源原样带着（仍指向各自的上一级数据集）。

    Raises
    ------
    ValueError
        *datasets* 为空；某一份的样品号和第一份对不上。
    RuntimeError
        拼完以后同一通道在各样品里的标题对不上（``dataset.unit_mismatch``），例如各样品的通道数不同。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib import DataSet, join_columns
    >>> a = DataSet().form_array(np.array([0., 1.]), ['A'], ['t (s)'], 0)
    >>> b = DataSet().form_array(np.array([5., 6., 7.]), ['B'], ['V'], 0)
    >>> out = join_columns([a, b])
    >>> out.units, out.names, out.data.tolist()
    (['t (s)', 'V'], ['A', 'A'], [[0.0, 5.0], [1.0, 6.0], [nan, 7.0]])
    """
    parts = [dataset.ensure_updated() for dataset in datasets]
    if not parts:
        raise PlotlibValueError('editdataset.join_empty')
    order = _samples(parts[0])
    expected = sorted(order)
    for index, dataset in enumerate(parts[1:], start=1):
        if sorted(_samples(dataset)) != expected:
            raise PlotlibValueError('editdataset.join_samples_differ', index=index, samples=sorted(_samples(dataset)),
                                    expected=expected)
    names = {sample: parts[0].names[parts[0].sample_idx.index(sample)] for sample in order}
    columns = []
    for sample in order:
        for dataset in parts:
            for position, owner in enumerate(dataset.sample_idx):
                if owner == sample:
                    values, _, unit, _, father, initial = _kept(dataset, position)
                    columns.append((values, names[sample], unit, sample, father, initial))
    dtype = np.result_type(*(dataset.data.dtype for dataset in parts))
    return _assembled_as(_result_type(parts), dtype, columns)


# ── 和外部表格互通 ───────────────────────────────
_HEADER = ('sample', 'name', 'unit')
_LINEAGE = ('father', 'initial')
_SIGN_SPACES = re.compile(r'\s*([+-])\s*')


@dataclass(frozen=True, eq=False)
class TableData:
    """
    程序内表格编辑使用的数值和列元数据，与 `to_table` 的文本格式采用相同的校验规则。

    Attributes
    ----------
    samples : tuple of int
        每列的样品号。
    names, units : tuple of str
        每列的名字和标题。
    father, initial : tuple of int or None
        每列的来源（``father_idx``、``initial_idx``）；None 表示不带，转回时记 -1。
    values : numpy.ndarray
        二维数值，形状 ``(行数, 列数)``，接受整数、浮点或复数；缺失值用 NaN。由 `to_table_data` 返回的数组采用
        ``float64`` 或 ``complex128``，并已移除末尾全空行。列数或行数允许为零。

    Notes
    -----
    数据类字段冻结，但 ``values`` 数组本身可以修改。`to_table_data` 返回源数值的副本，
    编辑后使用 `from_table_data` 校验并生成新的数据集。列元数据与二维数组列位置一一对应；通道号按样品内列顺序计算。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib import DataSet, to_table_data, from_table_data
    >>> source = DataSet().form_array(np.array([1., 2.]), ['A'], ['V'], 0)
    >>> table = to_table_data(source)
    >>> table.values[0, 0] = 3.
    >>> from_table_data(table).data[:, 0].tolist()
    [3.0, 2.0]
    >>> source.data[:, 0].tolist()
    [1.0, 2.0]
    """

    samples: tuple[int, ...]
    names: tuple[str, ...]
    units: tuple[str, ...]
    father: tuple[int, ...] | None
    initial: tuple[int, ...] | None
    values: np.ndarray


def format_cell(value) -> str:
    """
    一个数值格写成文本，能用 `parse_cell` 原样读回。

    Parameters
    ----------
    value : int, float or complex
        格子里的数。

    Returns
    -------
    str
        能原样读回的最短形式（如 ``'0.1'``、``'1e-05'``）；NaN 为空字符串，正负无穷为 ``'inf'``、``'-inf'``；
        复数写成 ``'1.5+2j'``，虚部为 0 时按实数写；任一分量是 NaN 的复数整格算缺测，为空字符串
        （和 `numpy.isnan` 一致）。

    Raises
    ------
    TypeError
        *value* 不是数（包括 bool 和字符串）。

    Examples
    --------
    >>> from plotlib import format_cell
    >>> format_cell(0.1), format_cell(float('nan')), format_cell(1.5 + 2j), format_cell(complex(3, 0))
    ('0.1', '', '1.5+2j', '3.0')
    """
    if isinstance(value, (complex, np.complexfloating)):
        value = complex(value)
        if np.isnan(value.real) or np.isnan(value.imag):         # 任一分量是 NaN：整格缺测（和 numpy.isnan 一致）
            return ''
        if value.imag == 0:
            return format_cell(value.real)
        text = repr(value)
        return text[1:-1] if text.startswith('(') else text
    if isinstance(value, (int, np.integer)) and not isinstance(value, (bool, np.bool_)):
        return str(int(value))
    if not isinstance(value, (float, np.floating)):
        raise PlotlibTypeError('editdataset.cell_value', value=value)
    value = float(value)
    return '' if np.isnan(value) else repr(value)


def parse_cell(text: str) -> float | complex:
    """
    读一个数值格的文本，是 `format_cell` 的反方向。

    Parameters
    ----------
    text : str
        格子的文本。首尾空白不计。

    Returns
    -------
    float or complex
        空格是 NaN；``nan``、``inf``、``infinity`` 不分大小写；科学记数法照收。复数写 ``a+bj`` 或 ``a+bi``
        （Excel 的写法），加号、减号两边和括号内侧可以有空格，可以带括号；虚部为 0 时返回实数，
        任一分量是 NaN 时按缺测返回 NaN。

    Raises
    ------
    TypeError
        *text* 不是字符串。
    ValueError
        不是数，例如 Excel 的错误值 ``'#DIV/0!'``、逗号小数 ``'1,5'``、``'TRUE'``。

    Notes
    -----
    从 Excel 复制出来的是它显示的位数；要保留全部精度，先把 Excel 的数字格式设成足够的小数位。

    Examples
    --------
    >>> from plotlib import parse_cell
    >>> parse_cell(' 1e3 '), parse_cell(''), parse_cell('1.5 + 2i'), parse_cell('2+0j')
    (1000.0, nan, (1.5+2j), 2.0)
    """
    if not isinstance(text, str):
        raise PlotlibTypeError('editdataset.text_type', field='cell', value=text)
    stripped = text.strip()
    if not stripped:
        return float('nan')
    try:
        return float(stripped)
    except ValueError:
        pass
    candidate = _SIGN_SPACES.sub(r'\1', stripped)
    if candidate.startswith('(') and candidate.endswith(')'):
        candidate = candidate[1:-1].strip()
    if candidate[-1:] in ('i', 'I'):
        candidate = candidate[:-1] + 'j'
    try:
        if not candidate.endswith(('j', 'J')):
            raise ValueError
        value = complex(candidate)
    except ValueError:
        raise PlotlibValueError('editdataset.cell_text', text=text) from None
    if np.isnan(value.real) or np.isnan(value.imag):              # 任一分量是 NaN：缺测
        return float('nan')
    return value.real if value.imag == 0 else value


def to_table_data(dataset: DataSet, *, lineage: bool = True) -> TableData:
    """
    数据集转成表格形式（`TableData`），给程序里的表格控件用。

    Parameters
    ----------
    dataset : DataSet
        要转的数据集，不会被修改。
    lineage : bool, default: True
        带不带来源（``father_idx``、``initial_idx``）。

    Returns
    -------
    TableData
        数值是副本，``float64`` 或 ``complex128``；任一分量是 NaN 的复数统一成 NaN；末尾全空的行去掉，
        和短列末尾补 NaN 同义。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib import DataSet, to_table_data
    >>> data = DataSet().form_array(np.array([1., 2., np.nan]), ['A'], ['V'], 0)
    >>> table = to_table_data(data)
    >>> table.samples, table.names, table.units, table.values.tolist()
    ((0,), ('A',), ('V',), [[1.0], [2.0]])
    """
    dataset = dataset.ensure_updated()
    dtype = np.complex128 if np.iscomplexobj(dataset.data) else np.float64
    values = _missing_as_nan(np.array(dataset.data, dtype=dtype))
    values = values[:_filled_rows(values)].copy()
    father = tuple(int(i) for i in dataset.father_idx) if lineage else None
    initial = tuple(int(i) for i in dataset.initial_idx) if lineage else None
    return TableData(samples=tuple(int(s) for s in dataset.sample_idx), names=tuple(dataset.names),
                     units=tuple(dataset.units), father=father, initial=initial, values=values)


def from_table_data(table: TableData) -> DataSet:
    """
    表格形式（`TableData`）转回数据集，并校验。

    Parameters
    ----------
    table : TableData
        表格控件改过的数据。

    Returns
    -------
    DataSet
        新数据集。样品号照表里的写；不带来源时记 -1；任一分量是 NaN 的复数统一成 NaN；末尾全空的行去掉；
        所有格子虚部都是 0 时为实数。

    Raises
    ------
    TypeError
        数值不是数字类型（``editdataset.table_values``）。
    ValueError
        数值不是二维、元数据个数和列数不同（``editdataset.table_shape``）；样品号不是整数
        （``editdataset.table_sample``）；名字、标题不是字符串（``editdataset.table_text``）；来源不是整数
        （``editdataset.table_lineage``）。参数 ``column`` 是第几列（从 0 数），后两种另有 ``field``
        （``'name'``、``'unit'``、``'father'``、``'initial'``）。
    RuntimeError
        同一通道在各样品里的标题对不上（``dataset.unit_mismatch``）。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib import TableData, from_table_data
    >>> table = TableData(samples=(0, 0), names=('A', 'A'), units=('t', 'V'), father=None, initial=None,
    ...                   values=np.array([[0., 5.], [1., 6.]]))
    >>> data = from_table_data(table)
    >>> data.units, data.father_idx, data.data.tolist()
    (['t', 'V'], [-1, -1], [[0.0, 5.0], [1.0, 6.0]])
    """
    return _from_table_data(DataSet, table)


def _from_table_data[D: DataSet](kind: type[D], table: TableData) -> D:
    """`from_table_data` 的实现，结果类型由 *kind* 定（数据集或输出表）。"""
    values = np.asarray(table.values)
    if values.ndim != 2:
        raise PlotlibValueError('editdataset.table_shape', shape=values.shape, columns=len(table.samples))
    if values.dtype.kind not in 'iufc':
        raise PlotlibTypeError('editdataset.table_values', dtype=str(values.dtype))
    count = values.shape[1]
    for field in ('samples', 'names', 'units', 'father', 'initial'):
        items = getattr(table, field)
        if items is not None and len(items) != count:
            raise PlotlibValueError('editdataset.table_shape', shape=values.shape, columns=len(items))
    for column, sample in enumerate(table.samples):
        if not _is_index(sample):
            raise PlotlibValueError('editdataset.table_sample', column=column, value=sample)
    for field, items in (('name', table.names), ('unit', table.units)):
        for column, text in enumerate(items):
            if not isinstance(text, str):
                raise PlotlibValueError('editdataset.table_text', field=field, column=column, value=text)
    lineage = {}
    for field in _LINEAGE:
        items = getattr(table, field)
        for column, index in enumerate(items or ()):
            if not _is_index(index):
                raise PlotlibValueError('editdataset.table_lineage', field=field, column=column, value=index)
        lineage[field] = [-1] * count if items is None else [int(i) for i in items]
    values = _missing_as_nan(values)
    if np.iscomplexobj(values) and not np.any(np.imag(values)):
        values = np.real(values)
    dtype = np.complex128 if np.iscomplexobj(values) else np.float64
    values = np.array(values[:_filled_rows(values)], dtype=dtype)
    out = kind()
    out.data = values
    out.names, out.units = list(table.names), list(table.units)
    out.sample_idx = [int(s) for s in table.samples]
    out.father_idx, out.initial_idx = lineage['father'], lineage['initial']
    return out.update_attributes()


def to_table(dataset: DataSet, *, lineage: bool = True) -> str:
    """
    数据集写成制表符文本，给剪贴板、Excel、pandas 用。

    版式参照 Origin：最左边一列是标签，表头依次是 ``sample``、``name``、``unit``，*lineage* 为真时再加
    ``father``、``initial``；下面是数据行，标签格为空。按 Excel 的制表符格式（`csv` 的 ``excel-tab``）写：
    含制表符、换行或引号的格子加引号，行尾是 ``\\r\\n``。

    Parameters
    ----------
    dataset : DataSet
        要转的数据集，不会被修改。
    lineage : bool, default: True
        写不写来源两行。

    Returns
    -------
    str
        制表符文本。数值格按 `format_cell` 写；末尾全空的行不写。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib import DataSet, to_table
    >>> data = DataSet().form_array(np.array([[0., 5.], [1., np.nan]]), ['A', 'A'], ['t', 'V'], 0, 2)
    >>> to_table(data, lineage=False).splitlines()
    ['sample\\t0\\t0', 'name\\tA\\tA', 'unit\\tt\\tV', '\\t0.0\\t5.0', '\\t1.0\\t']
    """
    table = to_table_data(dataset, lineage=lineage)
    buffer = io.StringIO()
    writer = csv.writer(buffer, dialect='excel-tab')
    writer.writerow(['sample', *map(str, table.samples)])
    writer.writerow(['name', *table.names])
    writer.writerow(['unit', *table.units])
    for field in _LINEAGE:
        items = getattr(table, field)
        if items is not None:
            writer.writerow([field, *map(str, items)])
    for row in table.values:
        writer.writerow(['', *map(format_cell, row)])
    return buffer.getvalue()


def from_table(text: str) -> DataSet:
    """
    制表符文本（`to_table` 的版式）转回数据集，并校验。

    Parameters
    ----------
    text : str
        制表符文本，可以来自剪贴板、Excel 或 pandas。支持 ``\\r\\n`` 和 ``\\n`` 换行以及
        Excel 制表符格式中的引号转义。末尾全空的数据行省略，元数据中的空格按原文本保留。

    Returns
    -------
    DataSet
        新数据集，规则同 `from_table_data`。

    Raises
    ------
    TypeError
        *text* 不是字符串。
    ValueError
        出错时参数给出位置：``row`` 是数据区第几行，``column`` 是第几列数据（不算标签列），都从 0 数。
        表头不是依次 ``sample``、``name``、``unit`` （可选 ``father``、``initial``）（``editdataset.table_labels``）；
        样品号不是整数（``editdataset.table_sample``，``column``）；来源不是整数（``editdataset.table_lineage``，
        ``field``、``column``；来源为空记 -1）；数据格不是数（``editdataset.table_cell``，``row``、``column``）；
        数据行开始以后标签格不空（``editdataset.table_row_label``，``row``）；一行比表头宽
        （``editdataset.table_width``，``row``、``column``）。数据行之前出现不认识的标签算表头写错。
    RuntimeError
        同一通道在各样品里的标题对不上（``dataset.unit_mismatch``）。

    Examples
    --------
    >>> from plotlib import from_table
    >>> data = from_table('sample\\t0\\t0\\nname\\tA\\tA\\nunit\\tt\\tV\\n\\t0\\t5\\n\\t1\\t6\\n')
    >>> data.units, data.data.tolist()
    (['t', 'V'], [[0.0, 5.0], [1.0, 6.0]])
    """
    return _from_table(DataSet, text)


def _from_table[D: DataSet](kind: type[D], text: str) -> D:
    """`from_table` 的实现，结果类型由 *kind* 定（数据集或输出表）。"""
    if not isinstance(text, str):
        raise PlotlibTypeError('editdataset.text_type', field='table', value=text)
    rows = list(csv.reader(io.StringIO(text), dialect='excel-tab'))
    labels = []
    for row in rows:
        if not row or row[0] == '':
            break
        labels.append(row[0])
    if not _header_labels(labels):
        raise PlotlibValueError('editdataset.table_labels', labels=labels)
    header = {label: row[1:] for label, row in zip(labels, rows)}
    width = max((_last_filled(cells) for cells in header.values()), default=0)
    cells = {label: header[label][:width] + [''] * (width - len(header[label])) for label in labels}

    samples = []
    for column, cell in enumerate(cells['sample']):
        try:
            samples.append(int(cell))
        except ValueError:
            raise PlotlibValueError('editdataset.table_sample', column=column, value=cell) from None
    lineage = {}
    for field in _LINEAGE:
        if field in cells:
            items = []
            for column, cell in enumerate(cells[field]):
                try:
                    items.append(-1 if cell.strip() == '' else int(cell))
                except ValueError:
                    raise PlotlibValueError('editdataset.table_lineage', field=field, column=column,
                                            value=cell) from None
            lineage[field] = tuple(items)

    data_rows = rows[len(labels):]
    while data_rows and all(cell.strip() == '' for cell in data_rows[-1]):
        data_rows.pop()
    values = []
    for row_number, row in enumerate(data_rows):
        if row and row[0] != '':
            raise PlotlibValueError('editdataset.table_row_label', row=row_number, value=row[0])
        line = row[1:]
        for column in range(width, len(line)):
            if line[column].strip() != '':
                raise PlotlibValueError('editdataset.table_width', row=row_number, column=column, columns=width)
        line = line[:width] + [''] * (width - len(line))
        parsed = []
        for column, cell in enumerate(line):
            try:
                parsed.append(parse_cell(cell))
            except PlotlibValueError:
                raise PlotlibValueError('editdataset.table_cell', row=row_number, column=column, value=cell) from None
        values.append(parsed)
    matrix = np.array(values, dtype=np.complex128 if any(isinstance(v, complex) for row in values for v in row)
                      else np.float64).reshape(len(values), width)
    return _from_table_data(kind, TableData(samples=tuple(samples), names=tuple(cells['name']),
                                            units=tuple(cells['unit']), father=lineage.get('father'),
                                            initial=lineage.get('initial'), values=matrix))


def _header_labels(labels: list[str]) -> bool:
    """表头依次是 sample、name、unit，后面可选 father、initial（按这个顺序，各至多一次）。"""
    if tuple(labels[:3]) != _HEADER:
        return False
    rest = labels[3:]
    return rest in ([], ['father'], ['initial'], ['father', 'initial'])


def _last_filled(cells: list[str]) -> int:
    """一行里最后一个不空的格子之后的位置（行尾多余的空格不算宽度）。"""
    for position in range(len(cells), 0, -1):
        if cells[position - 1].strip() != '':
            return position
    return 0


def _missing_as_nan(values: np.ndarray) -> np.ndarray:
    """复数里任一分量是 NaN 的格子整格算缺测，统一成 NaN（实数不变）。"""
    if not np.iscomplexobj(values):
        return values
    return np.where(np.isnan(values), np.nan, values)


def _filled_rows(values: np.ndarray) -> int:
    """去掉末尾全 NaN 的行以后的行数。"""
    if values.shape[1] == 0:
        return 0
    filled = np.flatnonzero(~np.isnan(values).all(axis=1))
    return int(filled[-1]) + 1 if filled.size else 0


# ── 登记表 ───────────────────────────────────────
type EditParameterType = Literal['channel', 'channels', 'samples', 'number', 'integer', 'bool', 'choice', 'text',
                                 'texts', 'channel_texts', 'sample_texts', 'row_start', 'row_end', 'row_ranges',
                                 'length', 'x', 'dataset']
_PARAMETER_TYPES: tuple[str, ...] = get_args(EditParameterType.__value__)


@dataclass(frozen=True)
class EditParameter:
    """
    数据集处理参数的名称、类型及控件生成约束。默认值从操作函数签名读取，见 `EditSpec`。

    Attributes
    ----------
    name : str
        函数的关键字参数名。
    type : str
        参数的类型，决定调用时写什么值：

        - ``'channel'``、``'channels'``、``'samples'``：一个通道号、几个通道号、几个样品号；
        - ``'number'``、``'integer'``、``'bool'``、``'text'``：实数、整数、真假值、字符串；
        - ``'choice'``：*choices* 里的一个值；
        - ``'texts'``：几个字符串；``'channel_texts'``、``'sample_texts'``：``{通道号或样品号: 字符串}``；
        - ``'row_start'``、``'row_end'``：裁行的起点、终点（整数，或 ``{(样品号, 通道号): 行号或 None}``），
          ``'row_ranges'``：几段 ``(起点, 终点)``，行号都是零基半开区间；``'length'``：从起点数的行数，
          与同一操作中的 ``'row_end'`` 成对登记，调用时两者只能指定一个；
        - ``'x'``：X 的写法，``'index'``、通道号或 None；
        - ``'dataset'``：另一个数据集（`DataSet`）。
    optional : bool, default: False
        参数是否允许取 None，具体语义由操作函数定义。参数是否有默认值由函数签名决定。
    choices : tuple, default: ()
        ``'choice'`` 的可选值，按显示顺序；别的类型不写。
    minimum : float or None, default: None
        ``'number'``、``'integer'`` 的下限（包含）。
    none_means : {'all', 'omit'} or None, default: None
        可省的 ``'channels'``、``'samples'``、``'texts'`` 写 None 时的含义：``'all'`` 是全部，``'omit'`` 是不设这个条件。
    ordered : bool, default: False
        ``'channels'``、``'samples'`` 的先后有意义（按给定顺序排）。
    source : {'units', 'names'} or None, default: None
        ``'texts'`` 的候选来自通道标题还是样品名。
    exclude : str or None, default: None
        ``'channels'`` 里不能包含的另一个参数（``'channel'`` 或 ``'x'`` 类型）选中的通道，例如裁行的 X 通道。

    Examples
    --------
    >>> from plotlib import EditParameter
    >>> EditParameter('channels', 'channels', optional=True, none_means='all').none_means
    'all'
    """

    name: str
    type: EditParameterType
    optional: bool = False
    choices: tuple = ()
    minimum: float | None = None
    none_means: Literal['all', 'omit'] | None = None
    ordered: bool = False
    source: Literal['units', 'names'] | None = None
    exclude: str | None = None


@dataclass(frozen=True)
class EditSpec:
    """
    一个已登记的数据集处理操作，由 `register_edit` 创建，通过 `edit_operations` 查询。

    Attributes
    ----------
    name : str
        登记名。
    function : callable
        ``function(dataset, **params)``，返回新数据集，不改输入。
    parameters : tuple of EditParameter
        除数据集以外的全部参数，按界面显示的顺序。
    defaults : mapping of str to object
        函数签名里的默认值；没有默认值的参数（调用时必须给）不在里面。
    keeps_rows : bool
        操作后保留数据行的位置与对应数值，例如仅修改标题或样品名称。
    keeps_ids : bool
        操作后样品号、通道号的身份关系保持不变。与 ``keeps_rows`` 同时为真时，已有点结果的样品号、通道号和行号仍适用。

    Examples
    --------
    >>> from plotlib import edit_operations
    >>> spec = edit_operations()['mask_rows']
    >>> [parameter.name for parameter in spec.parameters], spec.keeps_ids
    (['channel', 'low', 'high', 'keep', 'samples'], True)
    """

    name: str
    function: Callable[..., DataSet]
    parameters: tuple[EditParameter, ...]
    defaults: Mapping[str, Any]
    keeps_rows: bool
    keeps_ids: bool


_EDITS: dict[str, EditSpec] = {}
_MULTI_TYPES = ('channels', 'samples', 'texts')


def register_edit(name: str, function: Callable[..., DataSet], *, parameters: Iterable[EditParameter],
                  keeps_rows: bool, keeps_ids: bool) -> EditSpec:
    """
    登记数据集处理函数及其参数描述，用于脚本查询和桌面工作台的表单生成、参数转换与步骤说明。

    Parameters
    ----------
    name : str
        登记名，非空，不能和已登记的重复（内置的也不能覆盖）。
    function : callable
        ``function(dataset, **params)``：第一个参数是数据集，其余参数都要能按关键字传；返回新数据集，不改输入。
    parameters : iterable of EditParameter
        除数据集以外的全部参数，一个不多一个不少，按界面显示的顺序。
    keeps_rows, keeps_ids : bool
        做完以后行和样品号、通道号是否不变，见 `EditSpec`。

    Returns
    -------
    EditSpec
        已登记的操作描述，默认值从函数签名提取。登记顺序决定 ``edit_operations()`` 中的顺序。

    Raises
    ------
    ValueError
        *name* 不是非空字符串（只有空白也不行）或已经登记过；函数的第一个参数不能按位置接收数据集；参数说明和函数
        其余的关键字参数对不上（或函数有 ``*args``、``**kwargs``、只能按位置传的参数）；类型不认识；*choices* 写错
        （``'choice'`` 要写成非空元组，别的类型不能写）；约束写在不适用的类型上；``'length'`` 没有配 ``'row_end'``；
        *exclude* 不指向 ``'channel'`` 或 ``'x'`` 类型的参数。
    TypeError
        *function* 不能调用或取不到签名；*parameters* 里有不是 `EditParameter` 的项；*keeps_rows*、*keeps_ids*、
        参数的 *optional*、*ordered* 不是 True 或 False；*minimum* 不是实数。

    Notes
    -----
    登记表保存在当前 Python 进程中。登记时校验函数签名和参数描述的一致性，实际参数取值由所登记的函数检查。
    ``keeps_rows`` 和 ``keeps_ids`` 应根据函数行为准确填写，桌面程序依其判断已有点结果是否仍可引用。

    Examples
    --------
    >>> from plotlib import EditParameter, register_edit, rename_samples
    >>> def tagged(dataset, tag='*'):
    ...     return rename_samples(dataset, {sample: f'{sample}{tag}' for sample in set(dataset.sample_idx)})
    >>> spec = register_edit('tag_samples', tagged, parameters=[EditParameter('tag', 'text')],
    ...                      keeps_rows=True, keeps_ids=True)
    >>> dict(spec.defaults)
    {'tag': '*'}
    """
    if not isinstance(name, str) or not name.strip():
        raise PlotlibValueError('editdataset.register_name', value=name)
    if name in _EDITS:
        raise PlotlibValueError('editdataset.register_exists', name=name)
    try:
        signature = list(inspect.signature(function).parameters.values()) if callable(function) else None
    except (TypeError, ValueError):                 # 有些内置函数取不到签名
        signature = None
    if signature is None:
        raise PlotlibTypeError('editdataset.register_function', name=name, value=function)
    keeps_rows, keeps_ids = _flag(keeps_rows, 'keeps_rows'), _flag(keeps_ids, 'keeps_ids')
    parameters = tuple(parameters)
    for parameter in parameters:
        if not isinstance(parameter, EditParameter):
            raise PlotlibTypeError('editdataset.register_item', name=name, value=parameter)
    if not signature or signature[0].kind not in (inspect.Parameter.POSITIONAL_ONLY,
                                                  inspect.Parameter.POSITIONAL_OR_KEYWORD):
        raise PlotlibValueError('editdataset.register_first', name=name)
    signature = signature[1:]
    accepted = [item.name for item in signature if item.kind in (item.POSITIONAL_OR_KEYWORD, item.KEYWORD_ONLY)]
    given = [parameter.name for parameter in parameters]
    if len(accepted) != len(signature) or sorted(given) != sorted(accepted):
        raise PlotlibValueError('editdataset.register_parameters', name=name, given=given, accepted=accepted)
    types = {parameter.name: parameter.type for parameter in parameters}
    for parameter in parameters:
        _checked_parameter(name, parameter, types)
    defaults = MappingProxyType({item.name: item.default for item in signature if item.default is not item.empty})
    spec = EditSpec(name, function, parameters, defaults, keeps_rows, keeps_ids)
    _EDITS[name] = spec
    return spec


def _checked_parameter(name: str, parameter: EditParameter, types: Mapping[str, str]) -> None:
    """一个参数说明：类型认识，可选值和约束只写在适用的类型上，成对和排除的参数存在。"""
    kind = parameter.type
    if kind not in _PARAMETER_TYPES:
        raise PlotlibValueError('editdataset.register_type', name=name, parameter=parameter.name, value=kind,
                                types=list(_PARAMETER_TYPES))
    if not isinstance(parameter.choices, tuple) or (kind == 'choice') != bool(parameter.choices):
        raise PlotlibValueError('editdataset.register_choices', name=name, parameter=parameter.name)
    for flag in ('optional', 'ordered'):
        _flag(getattr(parameter, flag), f'{parameter.name}.{flag}')
    _number(parameter.minimum, f'{parameter.name}.minimum')
    misplaced = [
        ('minimum', parameter.minimum is not None, kind in ('number', 'integer')),
        ('none_means', parameter.none_means is not None,
         parameter.optional and kind in _MULTI_TYPES and parameter.none_means in ('all', 'omit')),
        ('ordered', parameter.ordered, kind in ('channels', 'samples')),
        ('source', parameter.source is not None, kind == 'texts' and parameter.source in ('units', 'names')),
        ('exclude', parameter.exclude is not None, kind == 'channels'),
    ]
    for option, written, allowed in misplaced:
        if written and not allowed:
            raise PlotlibValueError('editdataset.register_option', name=name, parameter=parameter.name, option=option,
                                    type=kind, optional=parameter.optional)
    if kind == 'length' and 'row_end' not in types.values():
        raise PlotlibValueError('editdataset.register_link', name=name, parameter=parameter.name, option='length',
                                expected='row_end')
    if parameter.exclude is not None and types.get(parameter.exclude) not in ('channel', 'x'):
        raise PlotlibValueError('editdataset.register_link', name=name, parameter=parameter.name, option='exclude',
                                expected='channel, x')


def edit_operations() -> Mapping[str, EditSpec]:
    """
    已登记的处理操作，按登记顺序：先是内置的，再是用 `register_edit` 登记的。

    Returns
    -------
    mapping of str to EditSpec
        只读的登记表，随后来的登记更新。

    Examples
    --------
    >>> from plotlib import edit_operations
    >>> list(edit_operations())[:3]
    ['trim_rows', 'delete_rows', 'delete_channels']
    """
    return MappingProxyType(_EDITS)


def _join_samples_with(dataset: DataSet, other: DataSet) -> DataSet:
    """登记用：底数据集后面接上另一份的样品，见 `join_samples`。"""
    return join_samples([dataset, other])


def _join_columns_with(dataset: DataSet, other: DataSet) -> DataSet:
    """登记用：另一份的通道并到同号样品里，见 `join_columns`。"""
    return join_columns([dataset, other])


def _register_builtins() -> None:
    """内置的处理操作，登记顺序就是界面里的顺序；参数顺序是界面里的显示顺序（不必和函数签名一致）。"""
    P = EditParameter
    samples_all = P('samples', 'samples', optional=True, none_means='all')
    builtins = [
        ('trim_rows', trim_rows, [P('channels', 'channels', optional=True, none_means='all', exclude='x'),
                                  P('start', 'row_start', optional=True), P('end', 'row_end', optional=True),
                                  P('length', 'length', optional=True), P('x', 'x', optional=True)], False, False),
        ('delete_rows', delete_rows, [samples_all, P('ranges', 'row_ranges')], False, True),
        ('delete_channels', delete_channels, [P('samples', 'samples', optional=True, none_means='omit'),
                                              P('channels', 'channels', optional=True, none_means='omit'),
                                              P('units', 'texts', optional=True, none_means='omit', source='units'),
                                              P('names', 'texts', optional=True, none_means='omit', source='names')],
         True, False),
        ('pick_channels', pick_channels, [P('channels', 'channels', ordered=True)], True, False),
        ('pick_samples', pick_samples, [P('samples', 'samples', ordered=True)], True, False),
        ('insert_index', insert_index, [P('at', 'integer', minimum=0), P('unit', 'text')], True, False),
        ('set_units', set_units, [P('units', 'channel_texts')], True, True),
        ('rename_samples', rename_samples, [P('names', 'sample_texts')], True, True),
        ('mask_rows', mask_rows, [P('channel', 'channel'), P('low', 'number', optional=True),
                                  P('high', 'number', optional=True), P('keep', 'bool'), samples_all], False, True),
        ('sort_rows', sort_rows, [P('channel', 'channel'), P('descending', 'bool'), samples_all], False, True),
        ('drop_empty_rows', drop_empty_rows, [P('how', 'choice', choices=('all', 'any')),
                                              P('channels', 'channels', optional=True, none_means='all'), samples_all],
         False, True),
        ('split_channels', split_channels, [P('x', 'channel'),
                                            P('channels', 'channels', optional=True, none_means='all', exclude='x'),
                                            P('y_unit', 'text', optional=True)], True, False),
        ('join_samples', _join_samples_with, [P('other', 'dataset')], True, False),
        ('join_columns', _join_columns_with, [P('other', 'dataset')], True, True),
    ]
    for name, function, parameters, keeps_rows, keeps_ids in builtins:
        register_edit(name, function, parameters=parameters, keeps_rows=keeps_rows, keeps_ids=keeps_ids)


_register_builtins()
