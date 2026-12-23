"""输出表，以及把数据集和输出表写成文件。

`OutputTable` 是只用于输出的 `~plotlib.DataSet`：不要求同一通道在各样品里的标题一致，因此可以把结果列单独列成样品，
或把汇总表和曲线数据拼成一张总表。`~plotlib.editdataset` 的处理函数对它照样可用，结果仍是输出表。
绘图、选列、计算和分组不收输出表，要先用 `OutputTable.to_dataset` 转回数据集。

写文件时按布局检查数据：标准宽表能被 `~plotlib.Dataloader` 读回，要求和它一致；普通表基本不限。

Examples
--------
>>> import numpy as np
>>> from plotlib import DataSet, OutputTable, join_samples
>>> curve = DataSet().form_array(np.array([[0., 5.], [1., 6.]]), ['A', 'A'], ['t (s)', 'V'], 0, 2)
>>> peak = DataSet().form_array(np.array([[6.]]), ['Peak'], ['max (V)'], 0)
>>> table = join_samples([OutputTable.from_dataset(curve), peak])
>>> table.names, table.units
(['A', 'A', 'Peak'], ['t (s)', 'V', 'max (V)'])
"""
from __future__ import annotations

import csv
import os
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import ClassVar, get_args

import numpy as np

from .dataset import DataSet, TableFormat, TableLayout, _is_index
from .editdataset import TableData, _from_table, _from_table_data, _samples, format_cell
from .errors import PlotlibError, PlotlibIndexError, PlotlibRuntimeError, PlotlibTypeError, PlotlibValueError
from .files import replacing
from .i18n import join

_LAYOUTS: tuple[TableLayout, ...] = get_args(TableLayout.__value__)
_FORMATS: tuple[TableFormat, ...] = get_args(TableFormat.__value__)

# Excel 工作表的硬限制
_EXCEL_ROWS = 1_048_576
_EXCEL_COLUMNS = 16_384
_EXCEL_TEXT = 32_767


class OutputTable(DataSet):
    """
    只用于输出的表：和 `~plotlib.DataSet` 相同，但不要求同一通道在各样品里的标题一致。

    用 `from_dataset` 从数据集转换得到，再用 `~plotlib.editdataset` 的处理函数拼装，最后用 ``save`` 写成文件。
    处理函数的输入里只要有一份是输出表，结果就是输出表。

    Notes
    -----
    `~plotlib.select`、`~plotlib.DataPlotter`、`~plotlib.Group`、`~plotlib.GroupBuilder` 和 `~plotlib.points`
    不收输出表，报 `TypeError` （``dataset.output_table``）：画图时一根轴只有一个标题，标题不同的通道会标错。

    See Also
    --------
    ~plotlib.DataSet.save : 写成文件；输出表默认写普通表。

    Examples
    --------
    把每个样品的平滑结果单独列成样品：

    >>> import numpy as np
    >>> from plotlib import DataSet, OutputTable, join_samples
    >>> data = DataSet().form_array(np.array([[0., 5., 5.5], [1., 6., 6.5]]), ['A', 'A', 'A_smooth'],
    ...                             ['t (s)', 'V', 'V'], 0, 3)
    >>> table = join_samples([OutputTable.from_dataset(data, [0, 1]), OutputTable.from_dataset(data, [2])])
    >>> table.sample_idx, table.names, table.units
    ([0, 0, 1], ['A', 'A', 'A_smooth'], ['t (s)', 'V', 'V'])
    """

    _titles_checked: ClassVar[bool] = False
    _default_layout: ClassVar[TableLayout] = 'plain'

    @classmethod
    def from_dataset(cls, dataset: DataSet, columns: Iterable[int] | None = None) -> OutputTable:
        """
        数据集转成输出表。

        Parameters
        ----------
        dataset : DataSet
            要转的数据集或输出表，不会被修改。
        columns : iterable of int, optional
            只取这些列，写列在数据集里的位置（``local_idx``，从 0 数），按给定的顺序排列；省略时取全部列。
            通道号在每个样品内重新从 0 编。

        Returns
        -------
        OutputTable
            新的表，数值是副本，名字、标题、样品号和来源原样带着。

        Raises
        ------
        TypeError
            *columns* 不是一组列位置，或里面有不是整数的（``selection.selector_type``）。
        ValueError
            *columns* 为空（``selection.nothing_selected``）。
        IndexError
            *columns* 里有超出列数的（``selection.columns_out_of_range``）。

        Examples
        --------
        >>> import numpy as np
        >>> from plotlib import DataSet, OutputTable
        >>> data = DataSet().form_array(np.array([[0., 5., 7.]]), ['A'] * 3, ['t', 'V', 'I'], 0, 3)
        >>> OutputTable.from_dataset(data, [2, 0]).units
        ['I', 't']
        """
        dataset = dataset.ensure_updated()
        count = len(dataset.names)
        if columns is None:
            positions = list(range(count))
        else:
            try:
                positions = list(columns)
            except TypeError:
                raise PlotlibTypeError('selection.selector_type', type=type(columns).__name__, value=columns) from None
            if not positions:
                raise PlotlibValueError('selection.nothing_selected')
            for position in positions:
                if not _is_index(position):
                    raise PlotlibTypeError('selection.selector_type', type=type(position).__name__, value=position)
            if bad := [int(position) for position in positions if not 0 <= position < count]:
                raise PlotlibIndexError('selection.columns_out_of_range', positions=bad, count=count)
        out = cls()
        out.data = dataset.data[:, positions]          # 按列表取列得到副本
        for field in ('names', 'units', 'sample_idx', 'father_idx', 'initial_idx'):
            items = getattr(dataset, field)
            setattr(out, field, [items[position] for position in positions])
        return out.update_attributes()

    @classmethod
    def from_table_data(cls, table: TableData) -> OutputTable:
        """
        表格形式（`~plotlib.TableData`）转成输出表，规则同 `~plotlib.from_table_data`，但不检查标题是否一致。

        Parameters
        ----------
        table : TableData
            表格控件改过的数据。

        Returns
        -------
        OutputTable
        """
        return _from_table_data(cls, table)

    @classmethod
    def from_table(cls, text: str) -> OutputTable:
        """
        制表符文本（`~plotlib.to_table` 的版式）转成输出表，规则同 `~plotlib.from_table`，但不检查标题是否一致。

        Parameters
        ----------
        text : str
            制表符文本。

        Returns
        -------
        OutputTable
        """
        return _from_table(cls, text)

    def to_dataset(self) -> DataSet:
        """
        转回数据集，检查同一通道在各样品里的标题一致。

        Returns
        -------
        DataSet
            新数据集，数值是副本，样品号和来源不变。

        Raises
        ------
        RuntimeError
            同一通道的标题不一致（``dataset.unit_mismatch``，``values`` 里有列位置、样品号、通道号和两个标题）。

        Examples
        --------
        >>> import numpy as np
        >>> from plotlib import DataSet, OutputTable
        >>> data = DataSet().form_array(np.array([[0., 5.]]), ['A', 'A'], ['t', 'V'], 0, 2)
        >>> type(OutputTable.from_dataset(data).to_dataset()).__name__
        'DataSet'
        """
        self.ensure_updated()
        out = DataSet()
        out.data = self.data.copy()
        for field in ('names', 'units', 'sample_idx', 'father_idx', 'initial_idx'):
            setattr(out, field, list(getattr(self, field)))
        return out.update_attributes()

    def dataset_error(self) -> PlotlibError | None:
        """
        检查能不能转回数据集，不转换。

        Returns
        -------
        PlotlibError or None
            能转时是 None；不能转时是 `to_dataset` 会抛出的那个异常。

        Examples
        --------
        >>> import numpy as np
        >>> from plotlib import DataSet, OutputTable, join_samples
        >>> a = OutputTable.from_dataset(DataSet().form_array(np.array([1.]), ['A'], ['V'], 0))
        >>> b = OutputTable.from_dataset(DataSet().form_array(np.array([2.]), ['B'], ['I'], 0))
        >>> error = join_samples([a, b]).dataset_error()
        >>> error.key, error.values['sample'], error.values['expected'], error.values['unit']
        ('dataset.unit_mismatch', 1, 'V', 'I')
        """
        self.ensure_updated()
        return _title_error(self)


def _title_error(dataset: DataSet) -> PlotlibError | None:
    """同一通道的标题对不上时的异常；对得上是 None。"""
    try:
        dataset._channel_units_unify_check(dataset.channel_idx)
    except PlotlibRuntimeError as error:
        return error
    return None


# ── 写文件前的检查 ───────────────────────────────
def _save_error(dataset: DataSet, layout: TableLayout, format: TableFormat) -> PlotlibError | None:
    """`DataSet.save_error` 的实现。"""
    if layout not in _LAYOUTS:
        raise PlotlibValueError('save.layout', value=layout, choices=join(_LAYOUTS))
    if format not in _FORMATS:
        raise PlotlibValueError('save.format', value=format, choices=join(_FORMATS))
    dataset.ensure_updated()
    if not dataset.names:
        return PlotlibValueError('save.no_columns')
    if layout == 'standard' and (error := _standard_error(dataset)) is not None:
        return error
    return _excel_error(dataset, layout) if format == 'xlsx' else None


def _standard_error(dataset: DataSet) -> PlotlibError | None:
    """标准宽表的要求，和 `~plotlib.Dataloader` 读文件时的一致。"""
    samples = _samples(dataset)
    counts = {sample: dataset.sample_idx.count(sample) for sample in samples}
    first = samples[0]
    for sample, count in counts.items():
        if count != counts[first]:
            return PlotlibValueError('save.channel_counts', sample=sample, count=count, first=first,
                                     expected=counts[first])
    if (error := _title_error(dataset)) is not None:
        return error
    for sample in samples:
        if not dataset.names[dataset.column_positions[(sample, 0)]].strip():
            return PlotlibValueError('save.sample_name', sample=sample)
    if np.iscomplexobj(dataset.data):
        cells = np.argwhere(~np.isnan(dataset.data) & (np.imag(dataset.data) != 0))
        if len(cells):
            row, column = (int(index) for index in cells[0])
            return PlotlibValueError('save.complex', sample=dataset.sample_idx[column],
                                     channel=dataset.channel_idx[column], row=row)
    return None


def _excel_error(dataset: DataSet, layout: TableLayout) -> PlotlibError | None:
    """Excel 工作表的行列上限，以及名字、标题能不能写进单元格。"""
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

    header, order = _arranged(dataset, layout)
    rows, columns = len(header) + dataset.data.shape[0], len(order)
    if rows > _EXCEL_ROWS or columns > _EXCEL_COLUMNS:
        return PlotlibValueError('save.excel_size', rows=rows, columns=columns, max_rows=_EXCEL_ROWS,
                                 max_columns=_EXCEL_COLUMNS)
    for field, items in (('name', dataset.names), ('unit', dataset.units)):
        for column, text in enumerate(items):
            if ILLEGAL_CHARACTERS_RE.search(text):
                return PlotlibValueError('save.excel_text', field=field, column=column, value=text)
            if len(text) > _EXCEL_TEXT:            # openpyxl 会悄悄截断
                return PlotlibValueError('save.excel_text_length', field=field, column=column, length=len(text),
                                         limit=_EXCEL_TEXT)
    return None


# ── 写文件 ───────────────────────────────────────
def _save(dataset: DataSet, path: str | os.PathLike, layout: TableLayout) -> Path:
    """`DataSet.save` 的实现：检查通过后先写同目录的临时文件，写完再替换，中途失败不影响原有文件。"""
    path = Path(path)
    format: TableFormat | None = next((name for name in _FORMATS if path.suffix.lower() == f'.{name}'), None)
    if format is None:
        raise PlotlibValueError('save.suffix', path=path, formats=join([f'.{name}' for name in _FORMATS]))
    if (error := _save_error(dataset, layout, format)) is not None:
        raise error
    header, order = _arranged(dataset, layout)
    with replacing(path) as temporary:
        if format == 'csv':
            _write_csv(temporary, dataset.data, header, order)
        else:
            _write_xlsx(temporary, dataset.data, header, order)
    return path


def _arranged(dataset: DataSet, layout: TableLayout) -> tuple[list[list[str]], list[int | None]]:
    """表头各行，以及表格每一列对应数据的第几列（标准宽表的标识列是 None）。"""
    if layout == 'plain':
        return [list(dataset.names), list(dataset.units)], list(range(len(dataset.names)))
    header: list[str] = []
    order: list[int | None] = []
    for sample in _samples(dataset):
        positions = [position for position, owner in enumerate(dataset.sample_idx) if owner == sample]
        header += [dataset.names[positions[0]], *(dataset.units[position] for position in positions)]
        order += [None, *positions]
    return [header], order


def _write_csv(path: Path, data: np.ndarray, header: Sequence[Sequence[str]], order: Sequence[int | None]) -> None:
    """带 BOM 的 UTF-8 CSV，Excel 直接打开中文不乱码。"""
    blank = [''] * data.shape[0]
    columns = [blank if position is None else [format_cell(value) for value in data[:, position]] for position in order]
    with open(path, 'w', newline='', encoding='utf-8-sig') as handle:
        writer = csv.writer(handle)
        writer.writerows(header)
        writer.writerows(zip(*columns))


def _write_xlsx(path: Path, data: np.ndarray, header: Sequence[Sequence[str]], order: Sequence[int | None]) -> None:
    """一张工作表。文字都明确写成文字单元格，``=`` 开头的不会变成公式；Excel 没有的无穷大和复数也写成文字。"""
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell

    book = Workbook(write_only=True)
    sheet = book.create_sheet('Data')

    def text_cell(text: str):
        cell = WriteOnlyCell(sheet, value=text)
        cell.data_type = 's'
        return cell

    def number_cell(value):
        text = format_cell(value)
        if text == '':
            return None
        if text in ('inf', '-inf') or text.endswith('j'):
            return text_cell(text)
        return value.real.item()

    for line in header:
        sheet.append([text_cell(text) for text in line])
    for row in data:
        sheet.append([None if position is None else number_cell(row[position]) for position in order])
    book.save(path)
