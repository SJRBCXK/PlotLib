"""从数据集中选列：按样品号、名字、单位或位置，结果是一个不可修改的选区。

选区只记住原数据集和选出的列在原数据集里的位置，不复制数据；需要独立的子数据集时用
`Selection.to_dataset` 导出。`Selection.by` 在上一步选出的列里再筛，返回新的选区，原选区不变。
"""
from dataclasses import dataclass
from typing import Any

import numpy as np

from .dataset import DataSet, _is_index, _require_dataset
from .errors import PlotlibIndexError, PlotlibTypeError, PlotlibValueError


@dataclass(frozen=True)
class Selection:
    """
    数据集中选出的若干列，按选择的顺序排列。

    通常由 `select` 得到。选区不可修改，`by` 返回新的选区。

    Attributes
    ----------
    dataset : DataSet
        选列的来源。选区引用它，不复制数据。
    columns : tuple of int
        选出的列在 *dataset* 里的位置（非负），按选择的顺序排列；同一列可以出现多次。

    Notes
    -----
    选区引用原数据集：在 `to_dataset` 之前修改了原数据集的数值，导出的是修改后的值；
    选区保存的是列位置。重排或替换原数据集的列后，请重新选择；越界的位置和不一致的单位会在导出时报错。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib import DataSet, select
    >>> data = DataSet().form_array(np.array([[0., 3., 4.]]), ['A'] * 3, ['t', 'Re', 'Im'], 7, 3)
    >>> sel = select(data, 'Im', 'Re')
    >>> sel.columns
    (2, 1)
    >>> sel.by(0).columns
    (2,)
    """

    dataset: DataSet
    columns: tuple[int, ...]

    def __post_init__(self):
        """
        校验选区：至少一列，位置都是原数据集里存在的非负整数，同一通道在各样品里单位一致。

        Raises
        ------
        ValueError
            没有选出任何列。
        IndexError
            位置超出原数据集的列数。
        TypeError
            位置不是整数（``bool`` 不算）。
        RuntimeError
            同一通道在各样品里的单位不一致，或原数据集本身违反数据集约定。
        """
        _require_dataset(self.dataset)
        try:                                            # 直接构造时可能传进列表：存成元组，外面再改也不影响
            object.__setattr__(self, 'columns', tuple(self.columns))
        except TypeError:
            raise PlotlibTypeError('selection.selector_type', type=type(self.columns).__name__,
                                   value=self.columns) from None
        if not self.columns:
            raise PlotlibValueError('selection.nothing_selected')
        if not all(_is_index(i) for i in self.columns):
            raise PlotlibTypeError('selection.selector_type', type=type(self.columns).__name__, value=self.columns)
        count = self.dataset.ensure_updated().data.shape[1]
        if bad := [int(i) for i in self.columns if not 0 <= i < count]:
            raise PlotlibIndexError('selection.columns_out_of_range', positions=bad, count=count)
        _subset(self.dataset, self.columns, np.empty((0, len(self.columns))))     # 只校验元数据，不复制数据

    def by(self, *conditions: Any) -> Selection:
        """
        在这个选区选出的列里再筛一次，返回新的选区。

        条件的写法同 `select`。名字、单位、样品号和位置都在本选区的列里解析：
        位置 0 是本选区的第一列，不是原数据集的第一列。

        Parameters
        ----------
        *conditions : str, int, list or tuple
            选择条件，写法见 `select`。

        Returns
        -------
        Selection
            新的选区，``dataset`` 不变，``columns`` 仍是原数据集里的位置。

        Raises
        ------
        ValueError, TypeError, IndexError, RuntimeError
            同 `select`；位置按本选区的列数检查。

        Examples
        --------
        >>> import numpy as np
        >>> from plotlib import DataSet, select
        >>> data = DataSet().form_array(np.array([[0., 3., 4.]]), ['A'] * 3, ['t', 'Re', 'Im'], 7, 3)
        >>> select(data, [2, 0]).by(-1).columns
        (0,)
        """
        self.__post_init__()                # 原数据集在选完以后可能改过
        source = self.dataset
        picked = _resolve([source.names[i] for i in self.columns], [source.units[i] for i in self.columns],
                          [source.sample_idx[i] for i in self.columns], conditions)
        return Selection(source, tuple(self.columns[i] for i in picked))

    def to_dataset(self) -> DataSet:
        """
        把选出的列复制成一个新的数据集。

        Returns
        -------
        DataSet
            按选区顺序排列的列（数据是副本）。通道号在每个样品内按选出的顺序从 0 重编；
            ``father_idx`` 是各列在 ``dataset`` 里的位置，``initial_idx`` 沿用 ``dataset`` 的，
            仍能追溯到最初的列。

        Raises
        ------
        IndexError
            原数据集的列数变少，选区的位置越界。
        RuntimeError
            原数据集违反数据集约定，或选出的列同一通道单位不一致。

        Examples
        --------
        >>> import numpy as np
        >>> from plotlib import DataSet, select
        >>> data = DataSet().form_array(np.array([[0., 3., 4.]]), ['A'] * 3, ['t', 'Re', 'Im'], 7, 3)
        >>> sub = select(data, [2, 0]).to_dataset()
        >>> sub.channel_idx, sub.father_idx, sub.data.tolist()
        ([0, 1], [2, 0], [[4.0, 0.0]])
        """
        self.__post_init__()                # 原数据集在选完以后可能改过
        return _subset(self.dataset, self.columns, self.dataset.data[:, list(self.columns)])


def select(dataset: DataSet, *conditions: Any) -> Selection:
    """
    按条件从数据集中选列，返回选区。

    多个条件按书写顺序依次选出，结果按这个顺序拼接（同一列可能被选到多次）。
    要在结果里再筛，用 `Selection.by`。

    Parameters
    ----------
    dataset : DataSet
        从中选列的数据集，不会被修改。
    *conditions : str, int, list or tuple
        选择条件：

        ======================  ==============================================
        ``'all'``               全部列
        ``'samples', [0, 1]``   这些样品的全部列，按列表顺序；样品内保持原顺序
        ``'Zs(ohm)'``           列名等于它的列；没有这样的列名时按单位匹配
        ``0, 1, 2``             这些位置的列（支持负数，-1 是最后一列）
        ``[0, 1, 2]``           同上，写成一个列表
        ``('Freq', 'Zs')``      嵌套的一组条件，整体选出
        ======================  ==============================================

        列位置和样品号写整数（NumPy 整数也行）；``True``、``False`` 不算编号。

    Returns
    -------
    Selection
        选出的列。用 `Selection.to_dataset` 导出子数据集。

    Raises
    ------
    ValueError
        没有选出任何列；``'samples'`` 后面不是整数列表，或其中有数据集里没有的样品号；找不到名字或单位。
    TypeError
        不支持的条件类型（包括把 ``True``、``False`` 当编号）。
    IndexError
        位置超出数据集的列数。
    RuntimeError
        选出的列同一通道单位不一致，或数据集本身违反数据集约定。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib import DataSet, select
    >>> a = DataSet().form_array(np.array([[0., 3.]]), ['A', 'A'], ['t', 'V'], 7, 2)
    >>> b = DataSet().form_array(np.array([[0., 5.]]), ['B', 'B'], ['t', 'V'], 9, 2)
    >>> a = a.expandata(b)
    >>> select(a, 'samples', [9, 7]).by('V').to_dataset().data.tolist()
    [[5.0, 3.0]]
    """
    dataset.ensure_updated()
    picked = _resolve(dataset.names, dataset.units, dataset.sample_idx, conditions)
    return Selection(dataset, tuple(picked))


def _resolve(names: list, units: list, samples: list, conditions: tuple) -> list[int]:
    """
    把条件解析成列位置（相对于给出的这几列），按条件的书写顺序拼接。

    *names*、*units*、*samples* 是当前可选的各列的名字、单位和样品号；`select` 传整个数据集的，
    `Selection.by` 传选区里各列的。
    """
    count = len(names)
    picked: list[int] = []
    position = 0
    while position < len(conditions):
        condition = conditions[position]
        if isinstance(condition, str):
            if condition == 'all':
                picked += range(count)
            elif condition == 'samples':
                following = conditions[position + 1] if position + 1 < len(conditions) else None
                if not (isinstance(following, list) and all(_is_index(x) for x in following)):
                    raise PlotlibValueError('selection.samples_argument')
                wanted = [int(x) for x in following]
                if missing := set(wanted).difference(samples):
                    raise PlotlibValueError('selection.samples_unknown', missing=sorted(missing),
                                            available=sorted(set(samples)))
                picked += [i for sample in wanted for i, owner in enumerate(samples) if owner == sample]
                position += 1           # 跳过已经读掉的样品号列表
            elif condition in names:
                picked += [i for i, name in enumerate(names) if name == condition]
            elif condition in units:
                picked += [i for i, unit in enumerate(units) if unit == condition]
            else:
                raise PlotlibValueError('selection.selector_not_found', value=condition)
        elif _is_index(condition):      # bool 不算编号（True 会被当成第 1 列），落到最后报类型错误
            picked += _positions([condition], count)
        elif isinstance(condition, (tuple, list)) and all(_is_index(x) for x in condition):
            picked += _positions(condition, count)
        elif isinstance(condition, (tuple, list)):
            picked += _resolve(names, units, samples, tuple(condition))
        else:
            raise PlotlibTypeError('selection.selector_type', type=type(condition).__name__, value=condition)
        position += 1
    return picked


def _positions(positions, count: int) -> list[int]:
    """把位置（支持负数）换成非负位置；越界时报 `IndexError`，列出越界的位置。"""
    if bad := [int(i) for i in positions if not -count <= i < count]:
        raise PlotlibIndexError('selection.columns_out_of_range', positions=bad, count=count)
    return [int(i) % count for i in positions]


def _subset(dataset: DataSet, columns: tuple[int, ...], data: np.ndarray) -> DataSet:
    """用 *dataset* 的这几列的元数据和给出的 *data* 组成新数据集，并校验（单位一致等）。"""
    subset = DataSet()
    subset.data = data
    subset.names = [dataset.names[i] for i in columns]
    subset.units = [dataset.units[i] for i in columns]
    subset.sample_idx = [dataset.sample_idx[i] for i in columns]
    subset.father_idx = list(columns)
    # 最初的数据集（initial_idx 就是各列自己的位置）直接记位置，否则沿用它记录的最初位置
    initial = dataset.initial_idx
    subset.initial_idx = list(columns) if initial == dataset.local_idx else [initial[i] for i in columns]
    return subset.update_attributes()
