"""验证写成文件（``DataSet.save``、``save_error``）和输出表（``plotlib.OutputTable``）。

mixed_table() 的 6 列（样品交错、通道数不同、同一通道标题不同，标准宽表和数据集都不收）：
    列号    0     1     2     3        4     5
    样品    5     2     5     2        5     9
    通道    0     0     1     1        2     0
    名字    A     B     A     B        A_s   峰
    标题    t     t     V     T (°C)   V     峰值
"""
import csv
import inspect

import numpy as np
import pandas as pd
import pytest
from conftest import raises_key

import plotlib
from plotlib import (Dataloader, DataPlotter, DataSet, Group, GroupBuilder, OutputTable, Selection, TableData, combine,
                     delete_channels, from_table_data, group_views, insert_index, interior_gaps, join_columns,
                     join_samples, merge, merge_groups, pick_samples, points, resampled_channels, run_formula,
                     run_operation, sample_views, select, set_units, split_channels, to_table, to_table_data, trim_rows)
from plotlib.dataset import TableFormat, TableLayout
from plotlib.errors import PlotlibError, PlotlibIndexError, PlotlibRuntimeError, PlotlibTypeError, PlotlibValueError


def dataset_of(data, names, units, samples) -> DataSet:
    """按列给出元数据的数据集；来源是 100 + 列号、200 + 列号，和列位置不重合。"""
    out = DataSet()
    out.data = np.array(data)
    out.names, out.units, out.sample_idx = list(names), list(units), list(samples)
    out.father_idx = [100 + i for i in range(len(names))]
    out.initial_idx = [200 + i for i in range(len(names))]
    return out.update_attributes()


def curves() -> DataSet:
    """两个样品（号 7、3）各两个通道 t、V，列按样品交错排列。"""
    return dataset_of([[0., 10., 0.1 + 0.2, 1 / 3], [1., 11., np.nan, 5e-324], [2., 12., np.inf, -np.inf]],
                      ['A', 'B', 'A', 'B'], ['t (s)', 't (s)', 'V', 'V'], [7, 3, 7, 3])


def mixed_table() -> OutputTable:
    """见模块说明。"""
    table = TableData(samples=(5, 2, 5, 2, 5, 9), names=('A', 'B', 'A', 'B', 'A_s', '峰'),
                      units=('t', 't', 'V', 'T (°C)', 'V', '峰值'), father=None, initial=None,
                      values=np.arange(12.).reshape(2, 6))
    return OutputTable.from_table_data(table)


def test_standard_table_reads_back(tmp_path):
    """
    标准宽表用 Dataloader 读回：样品按首次出现的顺序，列按样品收拢，文字原样，CSV 数值逐位相同；
    XLSX 保留 16 位有效数字。扩展名不分大小写，同名文件被覆盖。
    """
    source = curves()
    order = [0, 2, 1, 3]
    for name in ('out.csv', 'out.XLSX', 'out.csv'):
        path = source.save(tmp_path / name)
        assert path == tmp_path / name
        again = Dataloader(columns_per_sample=3).load_data(path)
        assert again.names == ['A', 'A', 'B', 'B'] and again.units == ['t (s)', 'V'] * 2
        assert again.sample_idx == [0, 0, 1, 1]
        expected = source.data[:, order]
        if path.suffix == '.csv':
            np.testing.assert_array_equal(again.data, expected)
        else:
            np.testing.assert_allclose(again.data, expected, rtol=1e-15)

    # 每个样品只写第一列的名字；数字、公式、错误值样子的文字都原样读回
    texts = ['=A1+1', '001', 'NA', '#N/A', 'True', ' 空 格 ', '引号"逗号,', '两\n行', '1e5']
    for text in texts:
        data = dataset_of([[1., 2.], [np.nan, np.nan], [3., 4.]], [text, f'{text}_smooth'], [text, ''], [0, 0])
        for suffix in ('.csv', '.xlsx'):
            again = Dataloader(columns_per_sample=3).load_data(data.save(tmp_path / f'text{suffix}'))
            assert (again.names, again.units) == ([text, text], [text, '']), (text, suffix)
            np.testing.assert_array_equal(again.data, data.data)

    # 只有表头、只有一个通道、整数数据
    for values, channels in (([[]], 0), ([[1], [2]], 1)):
        data = dataset_of(np.array(values).reshape(-1, 1) if channels else np.empty((0, 1)), ['A'], ['V'], [0])
        for suffix in ('.csv', '.xlsx'):
            again = Dataloader(columns_per_sample=2).load_data(data.save(tmp_path / f'small{suffix}'))
            np.testing.assert_array_equal(again.data, data.data)
    assert sorted(path.name for path in tmp_path.iterdir()) == ['out.XLSX', 'out.csv', 'small.csv', 'small.xlsx',
                                                                'text.csv', 'text.xlsx']


def test_plain_table_keeps_every_column(tmp_path):
    """普通表两行表头、列按原顺序，不限通道数和标题；复数写成文字。输出表默认写普通表。"""
    table = mixed_table()
    table.data = table.data.astype(complex)
    table.data[1, 0] = 1.5 + 2j
    table.data[0, 5] = np.nan
    table.save(tmp_path / 'plain.csv')
    with open(tmp_path / 'plain.csv', encoding='utf-8-sig', newline='') as handle:
        rows = list(csv.reader(handle))
    assert rows == [['A', 'B', 'A', 'B', 'A_s', '峰'], ['t', 't', 'V', 'T (°C)', 'V', '峰值'],
                    ['0.0', '1.0', '2.0', '3.0', '4.0', ''], ['1.5+2j', '7.0', '8.0', '9.0', '10.0', '11.0']]
    table.save(tmp_path / 'plain.xlsx')
    sheet = pd.read_excel(tmp_path / 'plain.xlsx', header=None)
    assert sheet.iloc[0].tolist() == rows[0] and sheet.iloc[1].tolist() == rows[1]
    assert sheet.iloc[3].tolist() == ['1.5+2j', 7, 8, 9, 10, 11] and pd.isna(sheet.iloc[2, 5])
    curves().save(tmp_path / 'plain.csv', layout='plain')
    assert (tmp_path / 'plain.csv').read_text(encoding='utf-8-sig').splitlines()[0] == 'A,B,A,B'


def test_save_reports_why_and_keeps_the_old_file(tmp_path, monkeypatch):
    """写不成时 ``save_error`` 给出的就是 ``save`` 抛出的异常；原有文件不变，也不留临时文件。"""
    data = curves()
    ragged = dataset_of([[1., 2., 3.]], ['A', 'A', 'B'], ['t', 'V', 't'], [4, 4, 6])
    titles = OutputTable.from_dataset(dataset_of([[1., 2.]], ['A', 'B'], ['V', 'V'], [4, 6]))
    titles.units[1] = 'I'
    blank = dataset_of([[1., 2., 3., 4.]], ['A', 'A', ' ', 'B'], ['t', 'V'] * 2, [4, 4, 6, 6])
    numbers = dataset_of([[1., 2.], [complex(3, 0), 4j]], ['A', 'A'], ['t', 'V'], [4, 4])
    control = dataset_of([[1., 2.]], ['A', 'A'], ['t', 'V\x01'], [0, 0])
    long = dataset_of([[1., 2.]], ['A' * 32768, 'A'], ['t', 'V'], [0, 0])
    cases: list[tuple[DataSet, TableLayout, TableFormat, type[PlotlibError], str, dict]] = [
        (DataSet(), 'standard', 'csv', PlotlibValueError, 'save.no_columns', {}),
        (DataSet(), 'plain', 'xlsx', PlotlibValueError, 'save.no_columns', {}),
        (ragged, 'standard', 'csv', PlotlibValueError, 'save.channel_counts',
         {'sample': 6, 'count': 1, 'first': 4, 'expected': 2}),
        (titles, 'standard', 'csv', PlotlibRuntimeError, 'dataset.unit_mismatch',
         {'sample': 6, 'channel': 0, 'column': 1, 'expected': 'V', 'unit': 'I'}),
        (blank, 'standard', 'csv', PlotlibValueError, 'save.sample_name', {'sample': 6}),
        (numbers, 'standard', 'csv', PlotlibValueError, 'save.complex', {'sample': 4, 'channel': 1, 'row': 1}),
        (control, 'plain', 'xlsx', PlotlibValueError, 'save.excel_text', {'field': 'unit', 'column': 1}),
        (long, 'standard', 'xlsx', PlotlibValueError, 'save.excel_text_length', {'field': 'name', 'length': 32768}),
    ]
    for source, layout, fmt, error, key, values in cases:
        path = tmp_path / f'old.{fmt}'
        path.write_bytes(b'old')
        found = source.save_error(layout, format=fmt)
        assert found is not None and (type(found), found.key) == (error, key)
        with raises_key(error, key, **values):
            source.save(path, layout=layout)
        assert path.read_bytes() == b'old'
    writable: list[tuple[DataSet, TableFormat]] = [(ragged, 'csv'), (titles, 'csv'), (blank, 'xlsx'), (numbers, 'xlsx'),
                                                   (control, 'csv')]
    for source, fmt in writable:
        assert source.save_error('plain', format=fmt) is None

    # 上限按表格算：3 行数据加表头，2 个样品加标识列共 6 列
    from plotlib import output_table
    monkeypatch.setattr(output_table, '_EXCEL_ROWS', 4)
    monkeypatch.setattr(output_table, '_EXCEL_COLUMNS', 6)
    assert data.save_error(format='xlsx') is None
    assert (error := data.save_error('plain', format='xlsx')) is not None and error.values['rows'] == 5
    monkeypatch.setattr(output_table, '_EXCEL_COLUMNS', 5)
    assert (error := data.save_error(format='xlsx')) is not None and error.values['columns'] == 6
    assert data.save_error() is None

    # 写到一半失败
    def broken(path, *_):
        path.write_bytes(b'half')
        raise OSError('磁盘满了')
    monkeypatch.setattr(output_table, '_write_csv', broken)
    with pytest.raises(OSError, match='磁盘满了'):
        data.save(tmp_path / 'old.csv')
    assert (tmp_path / 'old.csv').read_bytes() == b'old'
    assert sorted(path.name for path in tmp_path.iterdir()) == ['old.csv', 'old.xlsx']

    for path in ('a.txt', 'a', 'a.xls'):
        with raises_key(PlotlibValueError, 'save.suffix'):
            data.save(tmp_path / path)
    with raises_key(PlotlibValueError, 'save.layout', value='wide'):
        data.save(tmp_path / 'a.csv', layout='wide')  # type: ignore[arg-type]
    with raises_key(PlotlibValueError, 'save.format', value='.csv'):
        data.save_error(format='.csv')  # type: ignore[arg-type]


def test_output_table_uses_the_same_edits():
    """处理函数对输出表照用，结果仍是输出表，标题不一致也不报错；几份里有一份是输出表，结果就是输出表。"""
    data = curves()
    table = OutputTable.from_dataset(data)
    assert type(trim_rows(table, 1)) is OutputTable and type(trim_rows(data, 1)) is DataSet
    np.testing.assert_array_equal(trim_rows(table, 1).data, trim_rows(data, 1).data)
    with raises_key(PlotlibRuntimeError, 'dataset.unit_mismatch'):
        delete_channels(data, samples=7, channels=[0])
    cut = delete_channels(table, samples=7, channels=[0])
    assert type(cut) is OutputTable and (cut.sample_idx, cut.units) == ([3, 7, 3], ['t (s)', 'V', 'V'])

    peaks = dataset_of([[6.]], ['峰'], ['峰值'], [0])
    with raises_key(PlotlibRuntimeError, 'dataset.unit_mismatch'):
        join_samples([data, peaks])
    for parts in ([table, peaks], [data, OutputTable.from_dataset(peaks)]):
        joined = join_samples(parts)
        assert type(joined) is OutputTable
        assert joined.sample_idx == [0, 0, 1, 1, 2] and joined.units == ['t (s)', 'V', 't (s)', 'V', '峰值']
    assert type(join_columns([data, table])) is OutputTable
    picked = insert_index(pick_samples(join_samples([table, peaks]), [2, 0]))
    assert picked.names == ['峰', '峰', 'A', 'A', 'A'] and picked.units == ['index', '峰值', 'index', 't (s)', 'V']

    wide = dataset_of([[0., 5., 7.]], ['A'] * 3, ['t', 'V', 'I'], [0] * 3)
    with raises_key(PlotlibValueError, 'editdataset.split_units'):
        split_channels(wide, 0)
    assert split_channels(OutputTable.from_dataset(wide), 0).units == ['t', 'V', 't', 'I']
    assert [type(part) for part in mixed_table()] == [OutputTable] * 3     # 逐样品遍历也不变回数据集


def test_output_table_converts_both_ways():
    """转换只复制，不动原表；按列位置取列；转回时检查标题，``dataset_error`` 给出同一个异常。"""
    data = curves()
    table = OutputTable.from_dataset(data)
    table.data[0, 0], table.names[0] = 99., '改过'
    assert data.data[0, 0] == 0. and data.names[0] == 'A'
    chosen = OutputTable.from_dataset(data, [3, 0])
    assert (chosen.names, chosen.units, chosen.sample_idx) == (['B', 'A'], ['V', 't (s)'], [3, 7])
    assert (chosen.channel_idx, chosen.father_idx, chosen.initial_idx) == ([0, 0], [103, 100], [203, 200])
    np.testing.assert_array_equal(chosen.data, data.data[:, [3, 0]])
    error = chosen.dataset_error()
    assert error is not None and error.key == 'dataset.unit_mismatch'
    with raises_key(PlotlibRuntimeError, 'dataset.unit_mismatch', column=1, sample=7, expected='V', unit='t (s)'):
        chosen.to_dataset()
    fixed = set_units(chosen, {0: 'V'})
    assert fixed.dataset_error() is None
    back = fixed.to_dataset()
    assert type(back) is DataSet and back.father_idx == [103, 100] and not np.shares_memory(back.data, fixed.data)

    for columns, kind, key in (([], PlotlibValueError, 'selection.nothing_selected'),
                               ([True], PlotlibTypeError, 'selection.selector_type'),
                               (0, PlotlibTypeError, 'selection.selector_type'),
                               ([0, -1], PlotlibIndexError, 'selection.columns_out_of_range')):
        with raises_key(kind, key):
            OutputTable.from_dataset(data, columns)  # type: ignore[arg-type]

    table = mixed_table()
    with raises_key(PlotlibRuntimeError, 'dataset.unit_mismatch'):
        from_table_data(to_table_data(table))
    for again in (OutputTable.from_table_data(to_table_data(table)), OutputTable.from_table(to_table(table))):
        assert type(again) is OutputTable and again.units == table.units
        np.testing.assert_array_equal(again.data, table.data)


def test_every_entry_that_takes_a_dataset_rejects_output_tables():
    """
    公开接口里接收数据集的，除了处理函数和表格转换，都要拒绝输出表，否则画图会悄悄用错轴标题。

    按参数标注自动找出这些接口：以后新增一个而没有登记到 ``entries``，这里就会失败。
    """
    table = OutputTable.from_dataset(curves())        # 标题其实一致，也不收：收不收只看类型
    data = curves()
    entries = {
        'select': lambda: select(table, 'V'),
        'Selection': lambda: Selection(table, (0,)),
        'DataPlotter': lambda: DataPlotter(table),
        'Group': lambda: Group(table, {'g': {'num': [7]}}),
        'GroupBuilder': lambda: GroupBuilder(table),
        'sample_views': lambda: list(sample_views(table)),
        'group_views': lambda: list(group_views(table, Group(data, {'g': {'num': [7]}}))),
        'merge': lambda: merge(table, {}),
        'merge_groups': lambda: merge_groups(table, Group(data, {'g': {'num': [7]}}), {}),
        'run_operation': lambda: run_operation(table, 'normalize'),
        'run_formula': lambda: run_formula(table, 'c1'),
        'combine': lambda: combine(table, 1, 'max', among=('summary', {'stats': ['mean']})),
        'resampled_channels': lambda: resampled_channels(table, 'filter', x=0, kind='lowpass', cutoff=0.1, order=2),
        'interior_gaps': lambda: interior_gaps(table),
        'points': lambda: points(table, data),
    }
    editing = {'to_table', 'to_table_data', 'OutputTable', 'register_edit', 'EditSpec'}
    found = set()
    for name in plotlib.__all__:
        item = getattr(plotlib, name)
        if not callable(item) or name in editing:
            continue
        signature = inspect.signature(item, annotation_format=inspect.Format.STRING)  # type: ignore[attr-defined]
        if any('DataSet' in str(parameter.annotation) for parameter in signature.parameters.values()):
            found.add(name)
    assert found == set(entries)
    for name, call in entries.items():
        with raises_key(PlotlibTypeError, 'dataset.output_table'):
            call()
            pytest.fail(name)
    with raises_key(PlotlibTypeError, 'dataset.output_table'):
        points(data, table)
