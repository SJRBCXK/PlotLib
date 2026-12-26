"""按样品和通道组织的数值数据集，以及访问数据列的视图。

数据矩阵按列与名称、单位和样品号等元数据对齐。列视图通过所在数据集读写这份元数据，依赖通道索引的操作会先检查数据集状态。
"""
import os
from collections.abc import Iterator, Mapping
from pathlib import Path
from types import MappingProxyType
from typing import ClassVar, Literal, Self, overload

import numpy as np

from .errors import (PlotlibError, PlotlibIndexError, PlotlibKeyError, PlotlibRuntimeError, PlotlibTypeError,
                     PlotlibValueError)
from .i18n import join

# 参与列元数据变更检测的字段。
_META_FIELDS = ('names', 'units', 'sample_idx', 'channel_idx', 'local_idx', 'father_idx', 'initial_idx')

type TableLayout = Literal['standard', 'plain']
type TableFormat = Literal['csv', 'xlsx']


def _as_real(values) -> np.ndarray | None:
    """
    复数数组的虚部全是 0 时换成实数，任一分量缺测的写成 NaN；真有虚部时返回 None，实数数组原样返回。

    一张表里只要有一列是复数，整张表就按复数存，其余实数列也带着 0 虚部，不能只看类型判断。
    """
    values = np.asarray(values)
    if not np.iscomplexobj(values):
        return values
    missing = np.isnan(values)
    if np.any(np.imag(values)[~missing]):
        return None
    return np.where(missing, np.nan, np.real(values))


def _is_index(value) -> bool:
    """
    *value* 能不能当编号（样品号、列位置）：Python 整数和 NumPy 整数算，``bool``、``np.bool_`` 不算。

    bool 是 int 的子类，``True`` 会被当成 1；各编号入口（`Column`、`Group`、`~plotlib.selection.select`、
    `~plotlib.compute.SampleView`）共用这条规则。
    """
    return isinstance(value, (int, np.integer)) and not isinstance(value, (bool, np.bool_))


def _require_str(field: str, value) -> str:
    """`Column` 的名字、单位只收字符串。"""
    if not isinstance(value, str):
        raise PlotlibTypeError('dataset.field_not_str', field=field, value=value, type=type(value).__name__)
    return value


def _require_sample_idx(value) -> int:
    """`Column` 的样品号只收整数（规则见 `_is_index`），NumPy 整数转成 ``int``。"""
    if not _is_index(value):
        raise PlotlibTypeError('dataset.sample_idx_type', value=value, type=type(value).__name__)
    return int(value)


def _require_dataset(dataset) -> None:
    """
    绘图、选列、计算和分组的入口检查：输出表（`~plotlib.OutputTable`）的同一通道标题可以不同，不能当数据集用。

    放行的话，画图只取第一个样品的标题作轴标题，会悄悄标错。
    """
    if not getattr(type(dataset), '_titles_checked', True):
        raise PlotlibTypeError('dataset.output_table')


class Column:
    """
    `DataSet` 中单列数据和元数据的可写视图。

    通过 ``dataset.column[i]`` 取得。修改视图会直接更新数据集中的对应列。

    Parameters
    ----------
    dataset : DataSet
        所属的数据集。
    idx : int
        这一列在数据集里的位置。

    See Also
    --------
    Column.to_dict : 返回该列数据和元数据的副本。

    Examples
    --------
    >>> col = dataset.column[0]
    >>> col.name = 'New Name'         # 同时修改 dataset.names[0]
    >>> col.data[:] = new_values      # 同时修改 dataset.data[:, 0]
    >>> col['unit']                   # 也支持字典式读写：'name'、'unit'、'sample_idx'、'data'
    """
    _dataset: DataSet
    _idx: int

    def __init__(self, dataset: DataSet, idx: int):
        object.__setattr__(self, '_dataset', dataset)
        object.__setattr__(self, '_idx', idx)

    @property
    def local_idx(self) -> int:
        """这一列在数据集里的位置（只读）。"""
        return self._idx

    @property
    def name(self) -> str:
        """列名，一般是样品名（可写，只收字符串，否则报 `TypeError`）。"""
        return self._dataset.names[self._idx]

    @name.setter
    def name(self, value: str):
        """检查字符串类型并更新数据集中的列名。"""
        self._dataset.names[self._idx] = _require_str('name', value)

    @property
    def unit(self) -> str:
        """
        该列的单位，用作绘图时的轴标题。

        只收字符串，否则报 `TypeError`。赋值后校验同一通道在各样品中的单位。校验失败时恢复原值。
        若要统一修改一个通道的单位，可批量更新 ``dataset.units``，再调用 `DataSet.update_attributes`。
        """
        return self._dataset.units[self._idx]

    @unit.setter
    def unit(self, value: str):
        """写入单位并校验同一通道在各样品中的一致性。"""
        self._set_checked('units', _require_str('unit', value))

    @property
    def sample_idx(self) -> int:
        """
        该列所属的样品号。

        只收整数（含 NumPy 整数，存成 ``int``），``bool``、``None``、小数、字符串报 `TypeError`。
        赋值后重新计算样品数、通道号和列位置索引。校验失败时恢复原值。
        """
        return self._dataset.sample_idx[self._idx]

    @sample_idx.setter
    def sample_idx(self, value: int | np.integer):
        """写入规范化的样品号并重建派生通道索引。"""
        self._set_checked('sample_idx', _require_sample_idx(value))

    def _set_checked(self, field: str, value) -> None:
        """
        更新单列元数据并校验数据集。校验抛出任何异常都恢复原值、派生属性和数据集状态，再把异常原样抛出。
        """
        values = getattr(self._dataset, field)
        old, status = values[self._idx], self._dataset.status
        values[self._idx] = value
        try:
            self._dataset.update_attributes()
        except Exception:
            values[self._idx] = old
            self._dataset.update_attributes()
            self._dataset.status = status
            raise

    @property
    def channel_idx(self) -> int:
        """校验数据集后返回该列在所属样品内的通道号。"""
        return self._dataset.ensure_updated().channel_idx[self._idx]

    @property
    def data(self) -> np.ndarray:
        """该列数值的可写视图，例如 ``col.data[:] = ...`` 会更新数据集。"""
        return self._dataset.data[:, self._idx]

    @data.setter
    def data(self,value: np.ndarray):
        """将数值写入数据矩阵中对应的整列。"""
        self._dataset.data[:, self._idx] = value

    @property
    def father_idx(self) -> int:
        """这一列在上一级数据集（选出它的那个数据集）里的位置（只读）。"""
        return self._dataset.father_idx[self._idx]

    @property
    def initial_idx(self) -> int:
        """这一列在最初读入的数据集里的位置（只读），经过多次选择也能追溯回原始列。"""
        return self._dataset.initial_idx[self._idx]

    def to_dict(self) -> dict:
        """
        把这一列转成字典 ``{'local_idx', 'name', 'unit', 'sample_idx', 'channel_idx', 'data', 'father_idx',
        'initial_idx'}``。返回的是副本（数据也复制了），修改它不影响数据集。
        """
        return {
            'local_idx': self.local_idx,
            'name': self.name,
            'unit': self.unit,
            'sample_idx': self.sample_idx,
            'channel_idx': self.channel_idx,
            'data': self.data.copy(),
            'father_idx': self.father_idx,
            'initial_idx': self.initial_idx
        }

    def __repr__(self):
        return f"Column({self.local_idx}, name='{self.name}', unit='{self.unit}', sample={self.sample_idx})"

    # 支持字典式访问（向后兼容）
    _ALLOWED_KEYS = frozenset(['name', 'unit', 'sample_idx', 'data'])

    def __getitem__(self, key):
        """
        字典式读取：``col['name']``，等同于 ``col.name``。

        Raises
        ------
        KeyError
            不是列的字段名。
        """
        if key not in self._ALLOWED_KEYS and key not in ('local_idx', 'channel_idx', 'father_idx', 'initial_idx'):
            raise PlotlibKeyError('dataset.no_field', key=key)
        return getattr(self, key)

    def __setitem__(self, key, value):
        """
        字典式修改：``col['unit'] = 'V'``。只能改 ``'name'``、``'unit'``、``'sample_idx'``、``'data'``。

        Raises
        ------
        KeyError
            字段不存在或只读（索引类字段由数据集维护）。
        """
        if key not in self._ALLOWED_KEYS:
            raise PlotlibKeyError('dataset.field_read_only', key=key, allowed=sorted(self._ALLOWED_KEYS))
        setattr(self, key, value)


class ColumnList:
    """
    数据集所有列的视图，即 ``dataset.column``。

    支持 ``len``、按位置取（``column[0]``、``column[-1]``、``column[2:5]``）和逐列遍历；
    取出的 `Column` 都是视图，修改会直接改到数据集。

    Examples
    --------
    >>> for col in dataset.column:
    ...     print(col.name, col.unit)
    """

    def __init__(self, dataset: DataSet):
        self._dataset = dataset

    @overload
    def __getitem__(self, idx: int) -> Column: ...
    @overload
    def __getitem__(self, idx: slice) -> list[Column]: ...

    def __getitem__(self, idx: int | slice) -> Column | list[Column]:
        """
        按位置取列：整数返回一个 `Column` （支持负数），切片返回 `Column` 列表。

        Raises
        ------
        IndexError
            列号超出范围。
        """
        if isinstance(idx, slice):
            indices = range(*idx.indices(len(self)))
            return [Column(self._dataset, i) for i in indices]
        if idx < 0:
            idx = len(self) + idx
        if idx < 0 or idx >= len(self):
            raise PlotlibIndexError('dataset.column_out_of_range', index=idx, count=len(self))
        return Column(self._dataset, idx)

    def __len__(self) -> int:
        """返回列数，包括没有数据行的情况。"""
        return self._dataset.data.shape[1]

    def __iter__(self):
        """按位置逐列遍历，每次产出一个 `Column` 视图。"""
        for i in range(len(self)):
            yield Column(self._dataset, i)

    def __repr__(self):
        return f"ColumnList({len(self)} columns)"



class DataSet():
    """
    按样品和通道组织的数值矩阵及列元数据。

    每列对应一个样品的一个通道。可用 `~plotlib.dataloader.Dataloader` 从文件加载，
    也可由筛选或计算结果构建。直接构造时得到空数据集。

    Attributes
    ----------
    data : numpy.ndarray
        形状为 ``(行数, 列数)`` 的数值矩阵。拼接长度不同的序列时，在较短列的末尾补 NaN。
    names : list of str
        每列的名字，一般是样品名（同一样品的各列相同）。
    units : list of str
        每列的单位，画图时作为轴标题。
    sample_idx : list of int
        每列所属的样品号。
    channel_idx : list of int
        每列在所属样品内的通道号，由 *sample_idx* 推出。
    local_idx : list of int
        每列在本数据集里的位置 ``0, 1, 2, ...``。
    father_idx, initial_idx : list of int
        每列在上一级数据集、最初数据集里的位置，用于追溯原始列。计算生成、没有单一来源的列为 -1。
    num_samples : int
        样品数。
    status : str
        ``'empty'`` （新建）、``'written'`` （经 `update_attributes` 校验过）或 ``'loaded'`` （由 Dataloader 读出）。

    Notes
    -----
    `update_attributes` 重新计算通道号、样品数和列位置索引，并校验元数据约束。

    1. 各列元数据列表的长度等于 ``data`` 的列数。
    2. 同一通道在各样品中的单位一致，绘图时用作轴标题。子类 `~plotlib.OutputTable` 只用于输出，不要求这一条。

    元数据列表支持批量编辑。读取 `column_positions`、绘图、选择和遍历时，库通过 `ensure_updated`
    校验发生变化的数据集。直接读取 ``channel_idx`` 或 ``num_samples`` 等派生字段前，可以显式调用
    `ensure_updated`，确保它们反映批量编辑后的数据集。

    Examples
    --------
    >>> data = Dataloader(columns_per_sample=4).load_data('eis.csv')
    >>> data.column[1].name, data.column[1].unit
    >>> for sample in data:               # 逐样品遍历，每次一个子数据集
    ...     print(sample.names[0])
    """
    _titles_checked: ClassVar[bool] = True
    """校验时查不查同一通道的标题一致；只有 `~plotlib.OutputTable` 不查。"""
    _default_layout: ClassVar[TableLayout] = 'standard'
    """`save` 省略 *layout* 时的布局。"""

    def __init__(self):
        self.data: np.ndarray = np.empty((0, 0))  # 纯数值矩阵 (n_rows, n_cols)
        self.names: list = []
        self.units: list = []
        self.sample_idx: list = []
        self.channel_idx: list = []
        self.local_idx: list = []
        self.father_idx: list = []
        self.initial_idx: list = []
        self.num_samples: int = 0
        self.status: str = 'empty'  # 'empty' 新建；'written' 经 update_attributes 校验过；'loaded' 由 Dataloader 读出
        self._column_positions: dict[tuple[int, int], int] = {}
        self._checkpoint: dict | None = self._snapshot()

    @property
    def column(self) -> ColumnList:
        """所有列的视图（`ColumnList`），按位置取出的 `Column` 读写的都是本数据集。"""
        return ColumnList(self)

    @property
    def column_positions(self) -> Mapping[tuple[int, int], int]:
        """
        返回由 ``(样品号, 通道号)`` 映射到列位置的只读视图。

        读取时调用 `ensure_updated`。已取得的视图随校验成功后的索引更新而变化。
        校验失败时，视图保留上一次成功校验的映射。直接编辑元数据列表后，应重新读取此属性以触发校验。

        Raises
        ------
        RuntimeError
            数据集违反 `update_attributes` 校验的约束。

        Examples
        --------
        >>> position = dataset.column_positions[(1, 2)]
        >>> dataset.data[:, position], dataset.units[position]
        """
        self.ensure_updated()
        return MappingProxyType(self._column_positions)

    def ensure_updated(self) -> Self:
        """
        在列数或元数据发生变化时重新校验数据集。

        将当前信息与最近一次成功校验的快照比较，必要时调用 `update_attributes`。
        校验失败后，下一次调用会重新校验。

        Returns
        -------
        DataSet
            ``self``。

        Raises
        ------
        RuntimeError
            数据集违反 `update_attributes` 校验的约束。
        """
        if self._checkpoint != self._snapshot():
            self.update_attributes()
        return self

    def _snapshot(self) -> dict:
        """
        返回供变更检测使用的列数和元数据列表浅拷贝。

        比较实际字段值，以识别哈希值相同的不同样品号。
        """
        return {'columns': self.data.shape[1], **{field: list(getattr(self, field)) for field in _META_FIELDS}}

    


    def expandata(self, other: DataSet):
        """
        将另一个数据集的列追加到当前数据集。

        Parameters
        ----------
        other : DataSet
            要拼上的数据集，不会被修改。

        Returns
        -------
        DataSet
            ``self``，可以链式调用，如 ``data.expandata(result).sort_columns()``。

        Raises
        ------
        RuntimeError
            拼接结果违反数据集约束，例如同一通道的单位不一致。失败时恢复当前数据集。

        Notes
        -----
        行数不同时在较短数据集末尾补 NaN。零行数据集也参与拼接，并保留其列元数据。
        """
        if self.data.shape[1] == 0:
            new_data = other.data.copy()
        else:
            a, b = self.data, other.data
            max_rows = max(a.shape[0], b.shape[0])
            if a.shape[0] < max_rows:
                a = np.vstack([a, np.full((max_rows - a.shape[0], a.shape[1]), np.nan)])
            if b.shape[0] < max_rows:
                b = np.vstack([b, np.full((max_rows - b.shape[0], b.shape[1]), np.nan)])
            new_data = np.hstack([a, b])

        # 保留原始数据、元数据和状态，以便在校验失败时恢复。
        fields = ('data', 'names', 'units', 'sample_idx', 'father_idx', 'initial_idx')
        backup = {field: getattr(self, field) for field in fields}
        status = self.status
        self.data = new_data
        for field in fields[1:]:
            setattr(self, field, getattr(self, field) + getattr(other, field))
        try:
            self.update_attributes()
        except RuntimeError:
            for field, value in backup.items():
                setattr(self, field, value)
            self.update_attributes()
            self.status = status
            raise
        return self
    
    
    def update_attributes(self):
        """
        重新计算派生元数据并校验数据集约束。

        可在批量修改列或元数据后调用。方法会补全列索引和样品号，重新计算
        样品数、通道号和列位置索引，并在校验成功后将 ``status`` 设为 ``'written'``。

        Returns
        -------
        DataSet
            ``self``。

        Raises
        ------
        RuntimeError
            元数据长度与列数不一致（信息里有各项长度）；或同一通道在不同样品里单位不同。

        Notes
        -----
        未指定样品号的列共用新样品号，取已有最大样品号加一。
        缺失的父列或初始列索引采用当前列位置。
        """

        # 校验前作废旧快照。若本次校验失败，下次读取时仍会重新校验。
        self._checkpoint = None
        lengths = {field: len(getattr(self, field))
                   for field in ('names', 'units', 'sample_idx', 'father_idx', 'initial_idx')}
        if any(length != self.data.shape[1] for length in lengths.values()):
            raise PlotlibRuntimeError('dataset.metadata_mismatch', columns=self.data.shape[1],
                                      detail=join(f"{field} {length}" for field, length in lengths.items()))
        self.local_idx = list(range(self.data.shape[1]))

        # 先补全索引，再计算样品数和通道号。
        for i, loc in enumerate(self.local_idx):
            if self.father_idx[i] is None:
                self.father_idx[i] = loc
            if self.initial_idx[i] is None:
                self.initial_idx[i] = loc
        missing = [i for i, g in enumerate(self.sample_idx) if g is None]
        if missing:
            known = [g for g in self.sample_idx if g is not None]
            new_group = max(known) + 1 if known else 0
            for i in missing:
                self.sample_idx[i] = new_group

        # 统一校验通道单位后，再更新通道号和列位置索引。
        channels, positions = self._get_channel_idx()
        if self._titles_checked:
            self._channel_units_unify_check(channels)
        self.num_samples = self.count_samples()
        self.channel_idx = channels
        # 原地更新索引，使已有的只读视图继续有效。
        self._column_positions.clear()
        self._column_positions.update(positions)
        self.status = 'written'
        self._checkpoint = self._snapshot()

        return self
    
    
    
    def count_samples(self):
        """样品数：不同样品号的个数。"""
        if not self.sample_idx:
            return 0
        return len(set(self.sample_idx))
    


    def _get_channel_idx(self) -> tuple[list[int], dict[tuple[int, int], int]]:
        """
        按样品内的列顺序从零编号，并返回对应的列位置索引。

        Returns
        -------
        channels : list of int
            每列的通道号。
        positions : dict
            ``{(样品号, 通道号): 列位置}``。
        """
        counter = {}
        channels, positions = [], {}
        for position, g in enumerate(self.sample_idx):
            counter[g] = counter.get(g, 0)
            channels.append(counter[g])
            positions[(g, counter[g])] = position
            counter[g] += 1
        return channels, positions


    def _channel_units_unify_check(self, channels: list[int]):
        """
        校验同一通道在所有样品中的单位是否一致。

        Parameters
        ----------
        channels : list of int
            由 `_get_channel_idx` 计算的候选通道号。

        Raises
        ------
        RuntimeError
            有通道的单位不一致，信息里指出是哪一列、哪个样品。
        """
        unit_by_channel = {}
        for i, channel in enumerate(channels):
            unit = self.units[i]
            if channel in unit_by_channel and unit_by_channel[channel] != unit:
                raise PlotlibRuntimeError('dataset.unit_mismatch', channel=channel, expected=unit_by_channel[channel],
                                          column=i, sample=self.sample_idx[i], unit=unit)
            unit_by_channel[channel] = unit
    
    def sort_columns(self) -> Self:
        """
        各列按「样品号 → 通道号」原地排序。

        把逐样品算出的结果拼回原数据之后，新列都在最右边；排序后同一样品的列重新挨在一起，
        新列成为这个样品的最后一个通道。

        Returns
        -------
        DataSet
            ``self``，可以接在 `expandata` 后面链式调用。

        Examples
        --------
        >>> import numpy as np
        >>> from plotlib import DataSet
        >>> data = DataSet().form_array(np.array([1., 2.]), ['B'], ['V'], 9)
        >>> data = data.expandata(DataSet().form_array(np.array([3., 4.]), ['A'], ['V'], 7))
        >>> data = data.sort_columns()
        >>> data.sample_idx, data.data.tolist()
        ([7, 9], [[3.0, 1.0], [4.0, 2.0]])
        """
        self.ensure_updated()           # 校验并更新用于排序的通道号。
        indices = np.column_stack([self.local_idx,self.sample_idx,self.channel_idx])

        order = np.lexsort((indices[:,2], indices[:,1]))

        self.data = self.data[:, order]
        self.names = [self.names[i] for i in order]
        self.units = [self.units[i] for i in order]
        self.sample_idx = [self.sample_idx[i] for i in order]
        self.channel_idx = [self.channel_idx[i] for i in order]
        self.local_idx = list(range(len(order)))
        self.father_idx = [self.father_idx[i] for i in order]
        self.initial_idx = [self.initial_idx[i] for i in order]
        self.update_attributes()

        return self
    
    def columns_to_dataset(self, columns: list[Column], extended: bool = True) -> Self:
        """
        用一组列（`Column` 视图）组成数据集。

        Parameters
        ----------
        columns : list of Column
            要添加的列，可来自其他数据集。添加时复制列数据；行数不同时和 `expandata` 一样，在较短的列末尾补 NaN。
        extended : bool, default: True
            True：把这些列拼接到本数据集右边并返回 ``self``；False：返回只含这些列的新数据集，本数据集不变。

        Returns
        -------
        DataSet
            拼接后的 ``self`` 或新数据集。每列的 ``father_idx`` 记录列在其所在数据集中的位置，
            ``initial_idx`` 沿用该列的原始来源位置。

        Raises
        ------
        RuntimeError
            列所在的数据集或拼接结果违反数据集约定（如同一通道单位不同）。
        """
        # 先校验各列所在的数据集（同一个只校验一次），读到的是当前、合法的数据
        for source in {id(col._dataset): col._dataset for col in columns}.values():
            source.ensure_updated()
        local_dataset = type(self)()
        if columns:
            rows = max(len(col.data) for col in columns)
            # 只给短的列补 NaN：行数一样时不拼接，整数列不会因此变成浮点
            local_dataset.data = np.column_stack([
                col.data if len(col.data) == rows else np.concatenate([col.data, np.full(rows - len(col.data), np.nan)])
                for col in columns])
        else:
            local_dataset.data = np.empty((self.data.shape[0], 0))
        local_dataset.names = [col.name for col in columns]
        local_dataset.units = [col.unit for col in columns]
        local_dataset.sample_idx = [col.sample_idx for col in columns]
        local_dataset.father_idx = [col.local_idx for col in columns]
        local_dataset.initial_idx = [col.initial_idx for col in columns]
        local_dataset.update_attributes()

        # 根据需要扩展或替换当前数据集
        if extended:
            self.expandata(local_dataset)
        else:
            self = local_dataset

        return self
    


    def iter(self, method: str):
        """
        按某个属性分组遍历：这个属性的每个取值产出一个子数据集。

        Parameters
        ----------
        method : {'samples', 'names', 'units', 'channels'}
            按什么分组：样品号、列名、单位、通道号。``'samples'`` 等同于直接 ``for sample in dataset``。

        Yields
        ------
        DataSet
            这个取值对应的所有列组成的新数据集（数据是副本），按取值第一次出现的顺序产出。

        Raises
        ------
        ValueError
            不支持的 *method* （在第一次取值时报出）。

        Examples
        --------
        >>> for part in dataset.iter('units'):      # 每个单位一组，含所有样品的这一列
        ...     print(part.units[0], part.names)
        """
        self.ensure_updated()           # 在读取列表前更新派生元数据。
        attr_map = {
            'samples': self.sample_idx,
            'names': self.names,
            'units': self.units,
            'channels': self.channel_idx,
        }
        if method not in attr_map:
            raise PlotlibValueError('dataset.iter_method', method=method, choices=list(attr_map))

        # 按属性值首次出现的顺序分组，组内保留原始列顺序。
        groups: dict = {}
        for position, key in enumerate(attr_map[method]):
            groups.setdefault(key, []).append(position)
        for positions in groups.values():
            cols = [self.column[j] for j in positions]
            yield type(self)().columns_to_dataset(cols, extended=False)  # type: ignore

    def __iter__(self) -> Iterator[Self]:
        """
        逐样品遍历：``for sample in dataset`` 每次产出一个样品的子数据集，等同于 ``iter('samples')``。

        样品按在数据集里出现的顺序产出；子数据集保留原样品号，所以逐样品计算的结果拼回后仍按原样品对应。
        逐列遍历用 ``dataset.column``，按名字、单位、通道遍历用 `iter`。

        Examples
        --------
        >>> import numpy as np
        >>> from plotlib import DataSet
        >>> dataset = DataSet().form_array(np.array([1., 2.]), ['A'], ['V'], 7)
        >>> [(sample.names[0], sample.data.shape) for sample in dataset]
        [('A', (2, 1))]

        需要以原通道号逐样品计算时，用 `~plotlib.compute.sample_views` 取得视图，再用 `~plotlib.compute.merge` 归并结果。
        """
        return self.iter('samples')
    
    def form_array(self, data, name, unit, sample_idx, repeat_times=1):
        """
        用一个数组和它的元数据创建新的数据集（本数据集不变）。

        Parameters
        ----------
        data : numpy.ndarray
            数据。标量变成 1 × 1，一维数组变成一列。
        name, unit : list of str
            每列的名字和单位，长度等于列数。
        sample_idx : int or None
            这些列共同的样品号；None 表示分配一个新样品号（已有最大样品号 + 1）。
        repeat_times : int, default: 1
            列数，*sample_idx* 按它重复。

        Returns
        -------
        DataSet
            新数据集，``father_idx`` / ``initial_idx`` 是各列自己的位置。

        Raises
        ------
        RuntimeError
            *name*、*unit* 的长度与列数不一致。

        Examples
        --------
        >>> part = DataSet().form_array(np.array([[1.0, 2.0]]), ['S0', 'S0'], ['x', 'y'], 0, repeat_times=2)
        """
        local_dataset = type(self)()
        if data.ndim == 0:
            data = data.reshape(1, 1)
        elif data.ndim == 1:
            data = data.reshape(-1, 1)
        local_dataset.data = data
        local_dataset.names = name
        local_dataset.units = unit
        local_dataset.sample_idx = [sample_idx]*repeat_times
        local_dataset.father_idx = [None]*repeat_times  # type: ignore
        local_dataset.initial_idx = [None]*repeat_times  # type: ignore
        local_dataset.update_attributes()
        return local_dataset    



        

    


        

    # ── 写成文件 ──
    def save(self, path: str | os.PathLike, *, layout: TableLayout | None = None) -> Path:
        """
        把数据写成 CSV 或 XLSX 文件，按扩展名选格式；同名文件会被覆盖。

        Parameters
        ----------
        path : str or PathLike
            文件路径，扩展名是 ``.csv`` 或 ``.xlsx`` （不区分大小写）。
        layout : {'standard', 'plain'}, optional
            表格布局。省略时数据集写标准宽表，输出表（`~plotlib.OutputTable`）写普通表。

            - ``'standard'``：标准宽表，能用 `~plotlib.Dataloader` 读回。每个样品前有一列标识列，首行是样品名和各通道的单位。
            - ``'plain'``：普通表，前两行是每列的名字和单位，下面是数据，给 Excel、Origin 等软件用。

        Returns
        -------
        Path
            写出的文件路径。

        Raises
        ------
        ValueError
            扩展名或 *layout* 不支持（``save.suffix``、``save.layout``）；数据写不成这种布局或格式，情形见 `save_error`。
        RuntimeError
            标准宽表里同一通道在各样品的单位不同（``dataset.unit_mismatch``）；或数据集违反 `update_attributes` 的约束。
        OSError
            文件写不进去，例如正在 Excel 里打开。原有的文件保持不变。

        Notes
        -----
        读回标准宽表时，``columns_per_sample`` 写「通道数 + 1」。样品按首次出现的顺序写出，读回后样品号重编为 0, 1, 2…，
        ``father_idx``、``initial_idx`` 也重新编号。每个样品只写第一列的名字，其他列的名字（如 ``A_smooth``）不保留。

        缺测写成空格子，无穷大写成 ``inf``、``-inf``，名字和单位按文字原样写。CSV 是带 BOM 的 UTF-8，数值能完全读回；
        XLSX 的数值保留 16 位有效数字，末尾全空的行读不回来。普通表里的复数写成 ``1.5+2j``。

        See Also
        --------
        save_error : 只检查能不能写，不写文件。
        ~plotlib.to_table : 写成制表符文本，保留样品号和来源。

        Examples
        --------
        >>> from pathlib import Path
        >>> from tempfile import TemporaryDirectory
        >>> import numpy as np
        >>> from plotlib import DataSet, Dataloader
        >>> data = DataSet().form_array(np.array([[0., 1 / 3], [1., np.nan]]), ['A', 'A'], ['t (s)', 'V'], 0, 2)
        >>> with TemporaryDirectory() as folder:
        ...     path = data.save(Path(folder) / 'result.csv')
        ...     again = Dataloader(columns_per_sample=3).load_data(path)
        >>> again.names, again.units, bool(again.data[0, 1] == 1 / 3)
        (['A', 'A'], ['t (s)', 'V'], True)
        """
        from .output_table import _save

        return _save(self, path, self._default_layout if layout is None else layout)

    def save_error(self, layout: TableLayout | None = None, *, format: TableFormat = 'csv') -> PlotlibError | None:
        """
        检查数据能不能写成某种布局和格式，不写文件。

        Parameters
        ----------
        layout : {'standard', 'plain'}, optional
            表格布局，省略时同 `save`。
        format : {'csv', 'xlsx'}, default: 'csv'
            文件格式。

        Returns
        -------
        PlotlibError or None
            能写时是 None；不能写时是 `save` 会抛出的那个异常，``key`` 是原因，``values`` 给出位置：

            - ``save.no_columns``：一列都没有；
            - ``save.channel_counts``：标准宽表要求各样品通道数相同；
            - ``dataset.unit_mismatch``：标准宽表要求同一通道的单位一致；
            - ``save.sample_name``：标准宽表要求每个样品第一列的名字不为空白；
            - ``save.complex``：标准宽表不收复数；
            - ``save.excel_size``：超出 Excel 的行数或列数上限；
            - ``save.excel_text``、``save.excel_text_length``：名字或单位含 Excel 不收的控制字符，或太长。

        Raises
        ------
        ValueError
            *layout* 或 *format* 不支持。
        RuntimeError
            数据集违反 `update_attributes` 的约束。

        Examples
        --------
        >>> import numpy as np
        >>> from plotlib import DataSet
        >>> data = DataSet().form_array(np.array([[0., 5.]]), ['A', 'A'], ['t', 'V'], 0, 2)
        >>> data = data.expandata(DataSet().form_array(np.array([[1.]]), ['B'], ['t'], 1))
        >>> error = data.save_error()
        >>> error.key, error.values['sample'], error.values['count']
        ('save.channel_counts', 1, 1)
        >>> data.save_error('plain') is None
        True
        """
        from .output_table import _save_error

        return _save_error(self, self._default_layout if layout is None else layout, format)
