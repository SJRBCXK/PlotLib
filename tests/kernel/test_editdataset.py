"""验证数据集处理层的库函数（``plotlib.editdataset``）：纯编辑，输入不改，结果经过检查点。

edit_dataset() 的 8 列（每个样品 4 个通道：t、V1、V2、T）：
    列号    0     1     2     3     4     5     6     7
    样品    0     0     0     0     1     1     1     1
    单位    t(s)  V1    V2    T     t(s)  V1    V2    T
样品 0 有 8 行：t = 0, 0.5, …, 3.5，V1 = 10…17，V2 = 20…27，T = 30…37；
样品 1 有 6 行（末尾补 2 行 NaN）：t = 0, 1, …, 5，V1 = 110…115，V2 = 120…125，T = 130…135。
``father_idx`` 是 100 + 列号、``initial_idx`` 是 200 + 列号，和列位置都不重合：原样带着还是被改了一眼能看出。
"""
import warnings
from dataclasses import replace

import numpy as np

from conftest import raises_key

import pytest

from plotlib import (DataSet, EditParameter, TableData, delete_channels, delete_rows, drop_empty_rows, edit_operations,
                     crop_rows, format_cell, from_table, from_table_data, insert_index, join_columns, join_samples,
                     mask_rows,
                     parse_cell, pick_channels, pick_samples, register_edit, rename_samples, set_units, sort_rows,
                     split_channels, to_table, to_table_data, trim_rows)
from plotlib.errors import PlotlibRuntimeError, PlotlibTypeError, PlotlibValueError

T, V1, V2, TEMP = 0, 1, 2, 3                 # 通道号


def sample_block(sample: int, rows: int, step: float) -> DataSet:
    """一个样品的 4 个通道：t 按 *step* 等距，V1、V2、T 是 10、20、30 开头的行号（样品 1 再加 100）。"""
    r = np.arange(rows, dtype=float)
    base = 100.0 * sample
    block = np.column_stack([r * step, base + 10 + r, base + 20 + r, base + 30 + r])
    return DataSet().form_array(block, [f'S{sample}'] * 4, ['t(s)', 'V1', 'V2', 'T'], sample, repeat_times=4)


def edit_dataset() -> DataSet:
    """见模块说明。"""
    data = sample_block(0, 8, 0.5).expandata(sample_block(1, 6, 1.0))
    data.father_idx = [100 + i for i in range(8)]
    data.initial_idx = [200 + i for i in range(8)]
    return data.update_attributes()


def column(data: DataSet, sample: int, channel: int) -> list[float]:
    """一列去掉末尾补齐的 NaN 后的值。"""
    values = data.data[:, data.column_positions[(sample, channel)]]
    filled = np.flatnonzero(~np.isnan(values))
    return values[:filled[-1] + 1].tolist() if filled.size else []


def layout(data: DataSet, sample: int) -> list[tuple[str, int, int]]:
    """一个样品各列的（标题, father_idx, initial_idx），按通道顺序。"""
    own = [data.column_positions[(sample, c)] for c in range(sum(s == sample for s in data.sample_idx))]
    return [(data.units[p], data.father_idx[p], data.initial_idx[p]) for p in own]


def test_trim_rows_cuts_each_channel_from_its_own_start():
    """trim_rows：每个（样品, 通道）按自己的起始行裁掉前面的行，后面的行往上补，从第 0 行开始。
    x 写通道号时按这个通道在样品内的等距步长生成从 0 开始的 X，放在通道 0，原 X 通道不再输出；
    x='index' 在通道 0 放序号列；x=None 不加。X 的长度是这个样品裁过的通道里最长的有效行数。
    字典里的 None 是没检出：列保留、整列为空。没列进 channels 的通道原样保留；
    保留下来的列 father_idx、initial_idx 原样带着，合成的 X 列记 -1。"""
    data = edit_dataset()
    starts = {(0, V1): 2, (0, V2): 5, (1, V1): 1, (1, V2): None, (1, TEMP): 4}   # (1, T) 不在 channels 里：不用
    cut = trim_rows(data, starts, channels=[V1, V2], x=T)
    assert column(cut, 0, 0) == [0.0, 0.5, 1.0, 1.5, 2.0, 2.5]                  # V1 剩 6 行，步长 0.5
    assert column(cut, 0, 1) == [12.0, 13.0, 14.0, 15.0, 16.0, 17.0]
    assert column(cut, 0, 2) == [25.0, 26.0, 27.0]
    assert column(cut, 0, 3) == [30.0 + r for r in range(8)]                     # T 没裁
    assert column(cut, 1, 0) == [0.0, 1.0, 2.0, 3.0, 4.0]                       # 步长 1
    assert column(cut, 1, 1) == [111.0, 112.0, 113.0, 114.0, 115.0]
    assert column(cut, 1, 2) == []                                               # 没检出：整列为空
    assert column(cut, 1, 3) == [130.0 + r for r in range(6)]
    assert cut.data.shape == (8, 8)
    assert layout(cut, 0) == [('t(s)', -1, -1), ('V1', 101, 201), ('V2', 102, 202), ('T', 103, 203)]
    assert layout(cut, 1) == [('t(s)', -1, -1), ('V1', 105, 205), ('V2', 106, 206), ('T', 107, 207)]
    assert cut.names == ['S0'] * 4 + ['S1'] * 4 and cut.sample_idx == [0] * 4 + [1] * 4

    index = trim_rows(data, 2)                                                   # 默认 x='index'，裁全部通道
    assert column(index, 0, 0) == [0.0, 1.0, 2.0, 3.0, 4.0, 5.0]
    assert column(index, 0, 1) == [1.0, 1.5, 2.0, 2.5, 3.0, 3.5]                 # 原 t 也裁了，作为普通通道
    assert column(index, 1, 0) == [0.0, 1.0, 2.0, 3.0]                           # 样品 1 只剩 4 行有效
    assert column(index, 1, 4) == [132.0, 133.0, 134.0, 135.0]
    assert layout(index, 1)[0] == ('index', -1, -1) and index.names[0] == 'S0'

    plain = trim_rows(data, {(s, c): 1 + c for s in (0, 1) for c in (V1, V2)}, channels=[V1, V2], x=None)
    assert layout(plain, 0) == layout(data, 0)                                   # 不加 X 列，列和来源都不变
    assert column(plain, 0, T) == column(data, 0, T)
    assert column(plain, 0, V1) == [12.0, 13.0, 14.0, 15.0, 16.0, 17.0]
    assert column(plain, 1, V2) == [123.0, 124.0, 125.0]


def test_trim_rows_bounds_are_half_open_rows():
    """起止行号按半开区间 [start, end)：只给起点、只给终点、给范围、给长度；起点等于终点或长度 0 时列为空；
    超出行数的部分忽略；前后两段正好接上。整数对所有通道都用，也可以和字典混用；复数照样裁。"""
    data = edit_dataset()

    def v1(out, sample=0):
        return column(out, sample, V1)

    assert v1(trim_rows(data, 1, 3, x=None)) == [11.0, 12.0]
    assert v1(trim_rows(data, 1, length=2, x=None)) == [11.0, 12.0]
    assert v1(trim_rows(data, end=2, x=None)) == [10.0, 11.0]
    assert v1(trim_rows(data, 6, x=None)) == [16.0, 17.0]
    assert v1(trim_rows(data, 6, 100, x=None)) == [16.0, 17.0]                  # 超出行数：忽略
    assert v1(trim_rows(data, 100, x=None)) == []
    for empty in (trim_rows(data, 3, 3, x=None), trim_rows(data, 3, length=0, x=None)):
        assert empty.data.shape == (0, 8) and empty.units == data.units
    head, tail = trim_rows(data, end=3, x=None), trim_rows(data, 3, x=None)
    assert v1(head) + v1(tail) == column(data, 0, V1)                            # 前后两段接上，不重不漏
    mixed = trim_rows(data, {(0, V1): 1, (1, V1): 2}, 4, channels=[V1], x=None)
    assert v1(mixed) == [11.0, 12.0, 13.0] and v1(mixed, 1) == [112.0, 113.0]
    ends = trim_rows(data, 1, {(0, V1): None, (1, V1): 3}, channels=[V1], x=None)
    assert v1(ends) == [] and v1(ends, 1) == [111.0, 112.0]                    # 终点没检出：整列为空

    wave = data.data.astype(complex)
    wave[:, 1] *= 1j
    complex_data = edit_dataset()
    complex_data.data = wave
    cut = trim_rows(complex_data, 2, 4, x=None)
    assert cut.data.dtype == np.complex128 and cut.data[:, 1].tolist() == [12j, 13j]


def test_trim_rows_rejects_bad_bounds_and_x():
    """写错时报错：行号不是整数（bool、浮点）、是负数；起点大于终点（指出样品和通道）；end 和 length 一起给；
    字典缺键（没做过检测）；channels 里有 X 通道或没有的通道；X 通道在样品内不等距（中间缺测也算）、
    有效值不到两个；x 写法不对。"""
    data = edit_dataset()
    uneven = edit_dataset()
    uneven.data[3, 0] = 1.6                                                       # 样品 0 的 t 有一步不等
    hole = edit_dataset()
    hole.data[3, 4] = np.nan                                                      # 样品 1 的 t 中间缺测
    short = edit_dataset()
    short.data[1:, 4] = np.nan                                                    # 样品 1 的 t 只有一个有效值
    gapped = edit_dataset()
    gapped.data[:6, 4] = [0.0, np.nan, 2.0, np.nan, 4.0, np.nan]                  # 断开以后剩下的恰好等距
    infinite = edit_dataset()
    infinite.data[0, 0] = np.inf
    cases = [
        (PlotlibTypeError, 'editdataset.row_type', {'value': True}, lambda: trim_rows(data, True)),
        (PlotlibTypeError, 'editdataset.row_type', {'value': 1.0}, lambda: trim_rows(data, 1.0)),  # type: ignore[arg-type]
        (PlotlibTypeError, 'editdataset.row_type', {'value': 2.5},
         lambda: trim_rows(data, {(0, V1): 2.5, (1, V1): 1}, channels=[V1])),  # type: ignore[arg-type]
        (PlotlibValueError, 'editdataset.row_negative', {'value': -1}, lambda: trim_rows(data, -1)),
        (PlotlibValueError, 'editdataset.row_negative', {'value': -2}, lambda: trim_rows(data, length=-2)),
        (PlotlibValueError, 'editdataset.trim_order', {'sample': 1, 'channel': V1, 'start': 4, 'end': 2},
         lambda: trim_rows(data, {(0, V1): 1, (1, V1): 4}, 2, channels=[V1])),
        (PlotlibValueError, 'editdataset.trim_end_length', {}, lambda: trim_rows(data, 1, 3, length=2)),
        (PlotlibValueError, 'editdataset.trim_missing', {'sample': 1, 'channel': V2, 'bound': 'start'},
         lambda: trim_rows(data, {(0, V1): 1, (0, V2): 1, (1, V1): 1}, channels=[V1, V2])),
        (PlotlibValueError, 'editdataset.trim_x_channel', {'channel': T},
         lambda: trim_rows(data, 1, channels=[T, V1], x=T)),
        (PlotlibValueError, 'editdataset.channel_unknown', {'channel': 7}, lambda: trim_rows(data, 1, channels=[7])),
        (PlotlibValueError, 'editdataset.x_uneven', {'sample': 0, 'channel': T},
         lambda: trim_rows(uneven, 1, channels=[V1], x=T)),
        (PlotlibValueError, 'editdataset.x_uneven', {'sample': 1, 'channel': T},
         lambda: trim_rows(hole, 1, channels=[V1], x=T)),
        (PlotlibValueError, 'editdataset.x_step', {'sample': 1, 'channel': T},
         lambda: trim_rows(short, 1, channels=[V1], x=T)),
        (PlotlibValueError, 'editdataset.x_uneven', {'sample': 1, 'channel': T},
         lambda: trim_rows(gapped, 1, channels=[V1], x=T)),
        (PlotlibValueError, 'editdataset.x_uneven', {'sample': 0, 'channel': T},
         lambda: trim_rows(infinite, 1, channels=[V1], x=T)),
        (PlotlibTypeError, 'editdataset.x_type', {'value': 'time'}, lambda: trim_rows(data, 1, x='time')),  # type: ignore[arg-type]
        (PlotlibTypeError, 'editdataset.x_type', {'value': 0.0}, lambda: trim_rows(data, 1, x=0.0)),  # type: ignore[arg-type]
    ]
    for error, key, values, call in cases:
        with raises_key(error, key, **values):
            call()
    lead = edit_dataset()
    lead.data[0, 0] = np.nan                                                      # 开头缺测不算断开
    assert column(trim_rows(lead, 1, channels=[V1], x=T), 0, 0)[:2] == [0.0, 0.5]


def test_delete_rows_removes_whole_sample_rows():
    """delete_rows：删掉样品的整行（这个样品的所有通道），后面的行往上补；几段范围取并集，半开区间；
    samples 只删这些样品，其余不动；超出行数的部分忽略；末尾每列都空的行去掉。范围写错时报错。"""
    data = edit_dataset()
    out = delete_rows(data, [(1, 3), (2, 4), (7, 50)])
    assert column(out, 0, T) == [0.0, 2.0, 2.5, 3.0]
    assert column(out, 0, TEMP) == [30.0, 34.0, 35.0, 36.0]
    assert column(out, 1, V1) == [110.0, 114.0, 115.0]
    assert layout(out, 0) == layout(data, 0)
    only = delete_rows(data, [(0, 2)], samples=[1])
    assert column(only, 0, V1) == column(data, 0, V1)
    assert column(only, 1, V1) == [112.0, 113.0, 114.0, 115.0]
    np.testing.assert_array_equal(delete_rows(data, []).data, data.data)        # 不删：数值照旧
    assert delete_rows(data, [(0, 4)], samples=[0]).data.shape[0] == 6          # 最长的样品删短后不留空尾行
    cases = [
        (PlotlibValueError, 'editdataset.range_order', {'start': 3, 'end': 1}, lambda: delete_rows(data, [(3, 1)])),
        (PlotlibValueError, 'editdataset.row_negative', {'value': -1}, lambda: delete_rows(data, [(-1, 2)])),
        (PlotlibTypeError, 'editdataset.row_type', {'value': 1.5}, lambda: delete_rows(data, [(1.5, 2)])),  # type: ignore[list-item]
        (PlotlibValueError, 'editdataset.range_shape', {}, lambda: delete_rows(data, [(1, 2, 3)])),
        (PlotlibValueError, 'editdataset.sample_unknown', {'sample': 5}, lambda: delete_rows(data, [(0, 1)], samples=[5])),
        (PlotlibValueError, 'editdataset.sample_unknown', {'sample': False},
         lambda: delete_rows(data, [(0, 1)], samples=[False])),
        (PlotlibValueError, 'editdataset.sample_unknown', {'sample': 0.0},
         lambda: delete_rows(data, [(0, 1)], samples=[0.0])),  # type: ignore[list-item]
    ]
    for error, key, values, call in cases:
        with raises_key(error, key, **values):
            call()


def test_delete_channels_removes_columns_matching_every_filter():
    """delete_channels：删掉同时满足所有给定条件（样品、通道、标题、名字）的列，条件写一个值或几个；
    其余列和来源不变。四个条件全不给、删到一列不剩、一列都没匹配上、写了没有的样品或通道都报错；
    删完后同一通道标题对不上时，检查点报错。"""
    data = edit_dataset()
    out = delete_channels(data, channels=[V2])
    assert layout(out, 0) == [('t(s)', 100, 200), ('V1', 101, 201), ('T', 103, 203)]
    assert layout(out, 1) == [('t(s)', 104, 204), ('V1', 105, 205), ('T', 107, 207)]
    assert column(out, 1, 2) == [130.0 + r for r in range(6)]
    one = delete_channels(data, samples=[1], channels=TEMP)
    assert len(layout(one, 0)) == 4 and len(layout(one, 1)) == 3
    assert delete_channels(data, units='T').units == delete_channels(data, channels=[TEMP]).units
    named = delete_channels(data, names='S0', units=['V2', 'T'])
    assert layout(named, 0) == [('t(s)', 100, 200), ('V1', 101, 201)] and layout(named, 1) == layout(data, 1)
    assert delete_channels(data, names='S0').data.shape == (6, 4)              # 删掉长样品后不留空尾行
    cases = [
        (PlotlibValueError, 'editdataset.delete_no_filter', {}, lambda: delete_channels(data)),
        (PlotlibValueError, 'editdataset.delete_all', {}, lambda: delete_channels(data, units=['t(s)', 'V1', 'V2', 'T'])),
        (PlotlibValueError, 'editdataset.delete_none', {}, lambda: delete_channels(data, units='nope')),
        (PlotlibValueError, 'editdataset.channel_unknown', {'channel': 9}, lambda: delete_channels(data, channels=[9])),
        (PlotlibValueError, 'editdataset.sample_unknown', {'sample': 5}, lambda: delete_channels(data, samples=5)),
        (PlotlibRuntimeError, 'dataset.unit_mismatch', {'channel': 1},
         lambda: delete_channels(data, names='S1', channels=[V1])),
    ]
    for error, key, values, call in cases:
        with raises_key(error, key, **values):
            call()


def test_pick_channels_and_samples_keep_and_reorder():
    """pick_channels 每个样品只留这些通道、按给定顺序；pick_samples 只留这些样品、按给定顺序重编为 0, 1, 2…，
    样品名不变；来源原样带着。空、重复、没有的通道或样品，某个样品缺这个通道都报错。"""
    data = edit_dataset()
    channels = pick_channels(data, [TEMP, V2])
    assert layout(channels, 0) == [('T', 103, 203), ('V2', 102, 202)]
    assert column(channels, 1, 0) == [130.0 + r for r in range(6)]
    samples = pick_samples(data, [1, 0])
    assert samples.sample_idx == [0] * 4 + [1] * 4 and samples.names == ['S1'] * 4 + ['S0'] * 4
    assert column(samples, 0, V1) == [110.0 + r for r in range(6)]
    assert layout(samples, 0) == layout(data, 1) and layout(samples, 1) == layout(data, 0)
    alone = pick_samples(data, [1])
    assert alone.sample_idx == [0] * 4 and column(alone, 0, TEMP) == column(data, 1, TEMP)
    assert alone.data.shape[0] == 6                                            # 只剩短样品：不留补齐的空行
    short = delete_channels(data, samples=[1], channels=[TEMP])
    cases = [
        (PlotlibValueError, 'editdataset.pick_empty', {}, lambda: pick_channels(data, [])),
        (PlotlibValueError, 'editdataset.channel_duplicate', {'channel': V1}, lambda: pick_channels(data, [V1, V1])),
        (PlotlibValueError, 'editdataset.channel_unknown', {'channel': 9}, lambda: pick_channels(data, [9])),
        (PlotlibValueError, 'editdataset.channel_missing', {'sample': 1, 'channel': TEMP},
         lambda: pick_channels(short, [V1, TEMP])),
        (PlotlibValueError, 'editdataset.pick_empty', {}, lambda: pick_samples(data, [])),
        (PlotlibValueError, 'editdataset.sample_duplicate', {'sample': 0}, lambda: pick_samples(data, [0, 0])),
        (PlotlibValueError, 'editdataset.sample_unknown', {'sample': 5}, lambda: pick_samples(data, [5])),
    ]
    for error, key, values, call in cases:
        with raises_key(error, key, **values):
            call()


def test_insert_index_adds_row_numbers_per_sample():
    """insert_index：每个样品在通道 at 处插一列序号 0, 1, 2…，长度是这个样品的有效行数，名字用样品名，
    标题默认 'index'，来源记 -1；后面的通道往后挪。at 超出样品的通道数、是负数，标题不是字符串都报错。"""
    data = edit_dataset()
    first = insert_index(data)
    assert layout(first, 0)[:2] == [('index', -1, -1), ('t(s)', 100, 200)]
    assert column(first, 0, 0) == [float(r) for r in range(8)] and column(first, 1, 0) == [float(r) for r in range(6)]
    assert first.names[:5] == ['S0'] * 5
    middle = insert_index(data, at=2, unit='n')
    assert [unit for unit, *_ in layout(middle, 1)] == ['t(s)', 'V1', 'n', 'V2', 'T']
    last = insert_index(data, at=4)
    assert [unit for unit, *_ in layout(last, 0)] == ['t(s)', 'V1', 'V2', 'T', 'index']
    cases = [
        (PlotlibValueError, 'editdataset.index_position', {'at': 5, 'sample': 0, 'channels': 4},
         lambda: insert_index(data, at=5)),
        (PlotlibValueError, 'editdataset.row_negative', {'value': -1}, lambda: insert_index(data, at=-1)),
        (PlotlibTypeError, 'editdataset.text_type', {'field': 'unit', 'value': 3},
         lambda: insert_index(data, unit=3)),  # type: ignore[arg-type]
    ]
    for error, key, values, call in cases:
        with raises_key(error, key, **values):
            call()


def test_set_units_and_rename_samples_change_titles_and_names():
    """set_units 改通道标题（所有样品一起改），rename_samples 把样品的所有列改成给定的名字，不做后缀识别；
    数值和来源不变。没有的通道或样品、不是字符串都报错。"""
    data = edit_dataset()
    titled = set_units(data, {V1: 'U1 (V)', TEMP: 'temp (C)'})
    assert titled.units == ['t(s)', 'U1 (V)', 'V2', 'temp (C)'] * 2
    np.testing.assert_array_equal(titled.data, data.data)
    named = rename_samples(data, {1: 'Run B'})
    assert named.names == ['S0'] * 4 + ['Run B'] * 4 and named.father_idx == data.father_idx
    cases = [
        (PlotlibValueError, 'editdataset.channel_unknown', {'channel': 9}, lambda: set_units(data, {9: 'x'})),
        (PlotlibTypeError, 'editdataset.text_type', {'field': 'unit', 'value': 3},
         lambda: set_units(data, {V1: 3})),  # type: ignore[dict-item]
        (PlotlibValueError, 'editdataset.sample_unknown', {'sample': 5}, lambda: rename_samples(data, {5: 'x'})),
        (PlotlibTypeError, 'editdataset.text_type', {'field': 'name', 'value': None},
         lambda: rename_samples(data, {0: None})),  # type: ignore[dict-item]
    ]
    for error, key, values, call in cases:
        with raises_key(error, key, **values):
            call()


def test_join_samples_concatenates_and_renumbers():
    """join_samples：几份数据集的样品按顺序接起来，样品号重编为 0, 1, 2…，名字和来源原样带着；
    行数不同时短的末尾补 NaN。空列表报错；同一通道标题对不上时检查点报错。"""
    data = edit_dataset()
    long = sample_block(0, 10, 0.5)
    out = join_samples([long, data])
    assert out.sample_idx == [0] * 4 + [1] * 4 + [2] * 4 and out.data.shape == (10, 12)
    assert out.names == ['S0'] * 8 + ['S1'] * 4
    assert column(out, 1, TEMP) == column(data, 0, TEMP) and column(out, 2, V1) == column(data, 1, V1)
    assert layout(out, 2) == layout(data, 1)
    twice = join_samples([data, pick_samples(data, [1])])
    assert column(twice, 2, V2) == column(data, 1, V2)
    with raises_key(PlotlibValueError, 'editdataset.join_empty'):
        join_samples([])
    with raises_key(PlotlibRuntimeError, 'dataset.unit_mismatch', channel=V1):
        join_samples([data, set_units(data, {V1: 'X'})])


def gappy() -> DataSet:
    """edit_dataset() 挖几个空：样品 0 第 2 行的 V1、第 5 行四个通道全空；样品 1 的 V2 改成 3, NaN, 3, 1, 2, 2
    （有相同值），第 1 行的 T 也空。"""
    data = edit_dataset()
    p = data.column_positions
    data.data[2, p[(0, V1)]] = np.nan
    data.data[5, [p[(0, c)] for c in range(4)]] = np.nan
    data.data[:6, p[(1, V2)]] = [3, np.nan, 3, 1, 2, 2]
    data.data[1, p[(1, TEMP)]] = np.nan
    return data.update_attributes()


def test_mask_rows_keeps_or_drops_rows_by_channel_range():
    """mask_rows：每个样品看自己这个通道，值在 [low, high] 里的整行留下（keep=False 时删掉），后面的行往上补；
    只给一端时另一端不限；这个通道是 NaN 的行算「不在范围里」：保留时删掉、删除时留下。samples 只改这些样品，
    来源不变。两端都不给、下限大于上限、边界不是实数、keep 不是真假值、没有的通道或样品、复数通道都报错。"""
    data = gappy()
    kept = mask_rows(data, V1, low=12, high=14, samples=[0])
    assert column(kept, 0, T) == [1.5, 2.0] and column(kept, 0, TEMP) == [33.0, 34.0]
    assert column(kept, 1, T) == column(data, 1, T) and layout(kept, 0) == layout(data, 0)
    assert kept.data.shape[0] == 6                                             # 行数收到样品 1 的 6 行
    dropped = mask_rows(data, V1, low=12, high=14, keep=False)
    np.testing.assert_array_equal(column(dropped, 0, TEMP), [30.0, 31.0, 32.0, np.nan, 36.0, 37.0])
    assert column(dropped, 1, V1) == column(data, 1, V1)                        # 样品 1 没有值落在范围里
    above = mask_rows(data, T, low=2.0)
    assert column(above, 0, TEMP) == [34.0, 36.0, 37.0] and column(above, 1, TEMP) == [132.0, 133.0, 134.0, 135.0]
    complex_data = made(np.array([[1 + 1j, 0.0]]), ['A', 'A'], ['Z', 't'], [0, 0])
    cases = [
        (PlotlibValueError, 'editdataset.mask_no_bound', {}, lambda: mask_rows(data, V1)),
        (PlotlibValueError, 'editdataset.mask_order', {'low': 5, 'high': 1}, lambda: mask_rows(data, V1, low=5, high=1)),
        (PlotlibTypeError, 'editdataset.number_type', {'field': 'low', 'value': '1'},
         lambda: mask_rows(data, V1, low='1')),  # type: ignore[arg-type]
        (PlotlibTypeError, 'editdataset.number_type', {'field': 'high', 'value': True},
         lambda: mask_rows(data, V1, high=True)),
        (PlotlibTypeError, 'editdataset.bool_type', {'field': 'keep', 'value': 1},
         lambda: mask_rows(data, V1, low=1, keep=1)),  # type: ignore[arg-type]
        (PlotlibValueError, 'editdataset.channel_unknown', {'channel': 9}, lambda: mask_rows(data, 9, low=1)),
        (PlotlibValueError, 'editdataset.sample_unknown', {'sample': 5}, lambda: mask_rows(data, V1, low=1, samples=[5])),
        (PlotlibValueError, 'editdataset.channel_complex', {'channel': 0}, lambda: mask_rows(complex_data, 0, low=0)),
    ]
    for error, key, values, call in cases:
        with raises_key(error, key, **values):
            call()


def test_crop_rows_keeps_one_span_of_every_sample():
    """crop_rows：按 X 通道或行序号留一段，两端都包含、可以不限；全部通道一起裁，编号和来源不变，samples 只裁这些样品。
    端点只差舍入误差时不丢点，X 来回时几段都留，X 不是有限值的行去掉，没有点的样品得 0 行；样品首尾不齐的裁完行数一致。"""
    data = edit_dataset()                                       # 样品 0：t = 0～3.5；样品 1：t = 0～5
    cut = crop_rows(data, (1, 3), x=T)
    assert column(cut, 0, T) == [1.0, 1.5, 2.0, 2.5, 3.0] and column(cut, 0, TEMP) == [32.0, 33.0, 34.0, 35.0, 36.0]
    assert column(cut, 1, T) == [1.0, 2.0, 3.0] and layout(cut, 0) == layout(data, 0)
    rows = crop_rows(data, (2, 5))
    assert column(rows, 0, V1) == [12.0, 13.0, 14.0, 15.0] and column(rows, 1, V1) == [112.0, 113.0, 114.0, 115.0]
    assert column(crop_rows(data, (6, None)), 1, T) == [] and column(crop_rows(data, (6, None)), 0, T) == [3.0, 3.5]
    assert column(crop_rows(data, (None, 0), samples=[1]), 0, T) == column(data, 0, T)
    drifted = made(np.array([[0.1 * k, k] for k in range(5)]), ['A', 'A'], ['t', 'V'], [0, 0])
    assert drifted.data[3, 0] > 0.3 and crop_rows(drifted, (0.1, 0.3), x=0).data[:, 1].tolist() == [1, 2, 3]
    back = made(np.array([[0., 0], [1, 1], [2, 2], [1, 3], [np.nan, 4], [0, 5]]), ['A', 'A'], ['x', 'y'], [0, 0])
    assert crop_rows(back, (None, 1), x=0).data[:, 1].tolist() == [0, 1, 3, 5]
    cases: list = [
        (PlotlibTypeError, 'compute.span_type', lambda: crop_rows(data, None)),         # type: ignore[arg-type]
        (PlotlibTypeError, 'compute.span_type', lambda: crop_rows(data, (1, 2, 3))),
        (PlotlibValueError, 'compute.span_order', lambda: crop_rows(data, (3, 1))),
        (PlotlibTypeError, 'editdataset.x_type', lambda: crop_rows(data, (0, 1), x=None)),      # type: ignore[arg-type]
        (PlotlibValueError, 'editdataset.channel_unknown', lambda: crop_rows(data, (0, 1), x=9)),
        (PlotlibValueError, 'editdataset.sample_unknown', lambda: crop_rows(data, (0, 1), samples=[5])),
    ]
    for error, key, call in cases:
        with raises_key(error, key):
            call()


def test_sort_rows_orders_rows_within_each_sample():
    """sort_rows：每个样品按这个通道的值整行重排，值相同的保持原来的先后，NaN 排在最后；descending 从大到小；
    samples 只排这些样品。复数通道、descending 不是真假值、没有的通道都报错。"""
    data = gappy()
    up = sort_rows(data, V2, samples=[1])
    assert column(up, 1, T) == [3.0, 4.0, 5.0, 0.0, 2.0, 1.0]
    np.testing.assert_array_equal(column(up, 0, T), column(data, 0, T))        # 样品 0 不动（第 5 行是 NaN）
    down = sort_rows(data, V2, descending=True)
    assert column(down, 1, T) == [0.0, 2.0, 4.0, 5.0, 3.0, 1.0]                 # 相同的值保持原来的先后
    by_v1 = sort_rows(data, V1, descending=True)
    assert column(by_v1, 0, T) == [3.5, 3.0, 2.0, 1.5, 0.5, 0.0, 1.0]           # 两行 NaN 排最后（第 5 行全空）
    assert layout(by_v1, 1) == layout(data, 1)
    complex_data = made(np.array([[1 + 1j, 0.0]]), ['A', 'A'], ['Z', 't'], [0, 0])
    cases = [
        (PlotlibValueError, 'editdataset.channel_complex', {'channel': 0}, lambda: sort_rows(complex_data, 0)),
        (PlotlibTypeError, 'editdataset.bool_type', {'field': 'descending', 'value': None},
         lambda: sort_rows(data, V1, descending=None)),  # type: ignore[arg-type]
        (PlotlibValueError, 'editdataset.channel_unknown', {'channel': 9}, lambda: sort_rows(data, 9)),
    ]
    for error, key, values, call in cases:
        with raises_key(error, key, **values):
            call()


def test_drop_empty_rows_removes_gaps_in_the_middle():
    """drop_empty_rows：删中间的空行，how='all' 是看的通道全空才删，'any' 是有一个空就删；channels 只看这些通道，
    samples 只改这些样品；末尾补齐的部分不算行。how 写错、没有的通道都报错。"""
    data = gappy()
    full = drop_empty_rows(data)
    assert column(full, 0, T) == [0.0, 0.5, 1.0, 1.5, 2.0, 3.0, 3.5] and column(full, 1, T) == column(data, 1, T)
    any_empty = drop_empty_rows(data, how='any')
    assert column(any_empty, 0, T) == [0.0, 0.5, 1.5, 2.0, 3.0, 3.5] and column(any_empty, 1, T) == [0.0, 2.0, 3.0, 4.0, 5.0]
    picked = drop_empty_rows(data, channels=[V2, TEMP])
    assert column(picked, 0, T) == [0.0, 0.5, 1.0, 1.5, 2.0, 3.0, 3.5] and column(picked, 1, T) == [0.0, 2.0, 3.0, 4.0, 5.0]
    only = drop_empty_rows(data, how='any', samples=[1])
    np.testing.assert_array_equal(column(only, 0, TEMP), column(data, 0, TEMP))
    assert layout(only, 1) == layout(data, 1)
    with raises_key(PlotlibValueError, 'editdataset.how_invalid', value='some'):
        drop_empty_rows(data, how='some')  # type: ignore[arg-type]
    with raises_key(PlotlibValueError, 'editdataset.channel_unknown', channel=9):
        drop_empty_rows(data, channels=[9])


def test_split_channels_makes_one_sample_per_y():
    """split_channels：每个样品的每个 Y 通道拆成一个新样品（X, Y），按原样品、通道的顺序重编样品号，
    通道号重编为 0、1，样品名写「原名 · 原标题」（没有标题时写通道号），来源原样带着。channels 不给时拆 X 以外的全部；
    拆到通道 1 的几个 Y 标题不一致时要用 y_unit 统一，不给就报错。X 列进 channels、空、重复、没有的通道都报错。"""
    data = edit_dataset()
    out = split_channels(data, T, [V1, V2], y_unit='V')
    assert out.sample_idx == [0, 0, 1, 1, 2, 2, 3, 3] and out.units == ['t(s)', 'V'] * 4
    assert out.names == ['S0 · V1'] * 2 + ['S0 · V2'] * 2 + ['S1 · V1'] * 2 + ['S1 · V2'] * 2
    assert column(out, 2, 0) == column(data, 1, T) and column(out, 2, 1) == column(data, 1, V1)
    assert layout(out, 1) == [('t(s)', 100, 200), ('V', 102, 202)]
    single = split_channels(data, T, [TEMP])
    assert single.units == ['t(s)', 'T'] * 2 and single.names == ['S0 · T'] * 2 + ['S1 · T'] * 2
    untitled = split_channels(set_units(data, {TEMP: ''}), T, [TEMP])
    assert untitled.names == ['S0 · c3'] * 2 + ['S1 · c3'] * 2                   # 没有标题时写通道号
    cases = [
        (PlotlibValueError, 'editdataset.split_units', {}, lambda: split_channels(data, T)),
        (PlotlibValueError, 'editdataset.trim_x_channel', {'channel': T}, lambda: split_channels(data, T, [T, V1])),
        (PlotlibValueError, 'editdataset.pick_empty', {}, lambda: split_channels(data, T, [])),
        (PlotlibValueError, 'editdataset.channel_duplicate', {'channel': V1}, lambda: split_channels(data, T, [V1, V1])),
        (PlotlibValueError, 'editdataset.channel_unknown', {'channel': 9}, lambda: split_channels(data, 9, [V1])),
        (PlotlibTypeError, 'editdataset.text_type', {'field': 'y_unit', 'value': 1},
         lambda: split_channels(data, T, [V1], y_unit=1)),  # type: ignore[arg-type]
    ]
    for error, key, values, call in cases:
        with raises_key(error, key, **values):
            call()


def test_join_columns_puts_channels_side_by_side():
    """join_columns：几份数据集按样品号把通道并排拼起来，样品顺序和样品名跟第一份，第 0 行对齐、短的末尾补 NaN，
    来源原样带着。样品号对不上、空列表报错。"""
    data = edit_dataset()
    first = pick_channels(data, [T, V1])
    second = rename_samples(pick_channels(data, [V2]), {0: 'X', 1: 'Y'})
    out = join_columns([first, second])
    assert layout(out, 0) == [('t(s)', 100, 200), ('V1', 101, 201), ('V2', 102, 202)]
    assert out.names == ['S0'] * 3 + ['S1'] * 3 and column(out, 1, 2) == column(data, 1, V2)
    longer = made(np.arange(20.0).reshape(10, 2), ['P', 'Q'], ['W', 'W'], [0, 1])
    padded = join_columns([first, longer])
    assert padded.data.shape[0] == 10 and column(padded, 0, 2) == [float(v) for v in range(0, 20, 2)]
    assert column(padded, 0, T) == column(data, 0, T)
    with raises_key(PlotlibValueError, 'editdataset.join_samples_differ', index=1, samples=[0], expected=[0, 1]):
        join_columns([data, pick_samples(data, [1])])
    with raises_key(PlotlibValueError, 'editdataset.join_empty'):
        join_columns([])


BUILTIN_EDITS = {                   # 登记名 → (keeps_rows, keeps_ids)，按登记顺序
    'trim_rows': (False, False), 'delete_rows': (False, True), 'delete_channels': (True, False),
    'pick_channels': (True, False), 'pick_samples': (True, False), 'insert_index': (True, False),
    'set_units': (True, True), 'rename_samples': (True, True), 'mask_rows': (False, True),
    'sort_rows': (False, True), 'drop_empty_rows': (False, True), 'split_channels': (True, False),
    'join_samples': (True, False), 'join_columns': (True, True),
}


def test_edit_registry_describes_every_operation():
    """edit_operations：内置的处理操作按登记顺序，每项有参数说明（类型和控件要用的约束）、按函数签名取的默认值、
    做完后行号和样品号是否不变；按名字调用和直接调用结果一样。登记表只读。"""
    ops = edit_operations()
    assert {name: (spec.keeps_rows, spec.keeps_ids) for name, spec in list(ops.items())[:14]} == BUILTIN_EDITS
    assert list(ops)[:14] == list(BUILTIN_EDITS)
    trim = ops['trim_rows']
    assert [(p.name, p.type, p.optional) for p in trim.parameters] == [            # 按界面的显示顺序
        ('channels', 'channels', True), ('start', 'row_start', True), ('end', 'row_end', True),
        ('length', 'length', True), ('x', 'x', True)]
    assert (trim.parameters[0].none_means, trim.parameters[0].exclude) == ('all', 'x')
    assert [p.name for p in ops['delete_rows'].parameters] == ['samples', 'ranges']
    assert trim.defaults == {'start': None, 'end': None, 'length': None, 'channels': None, 'x': 'index'}
    assert [(p.name, p.none_means, p.source) for p in ops['delete_channels'].parameters] == [
        ('samples', 'omit', None), ('channels', 'omit', None), ('units', 'omit', 'units'), ('names', 'omit', 'names')]
    assert ops['pick_samples'].parameters[0].ordered and not ops['pick_samples'].parameters[0].optional
    assert ops['insert_index'].parameters[0].minimum == 0 and ops['insert_index'].defaults == {'at': 0, 'unit': 'index'}
    assert ops['drop_empty_rows'].parameters[0].choices == ('all', 'any')
    assert [(p.name, p.type) for p in ops['split_channels'].parameters] == [
        ('x', 'channel'), ('channels', 'channels'), ('y_unit', 'text')]
    assert ops['mask_rows'].defaults == {'low': None, 'high': None, 'keep': True, 'samples': None}
    assert [p.type for p in ops['join_columns'].parameters] == ['dataset']

    data = edit_dataset()
    first, second = pick_channels(data, [T, V1]), pick_channels(data, [V2])
    assert same(ops['join_columns'].function(first, other=second), join_columns([first, second]))
    assert same(ops['join_samples'].function(first, other=first), join_samples([first, first]))
    assert same(ops['mask_rows'].function(data, channel=T, low=2.0), mask_rows(data, T, low=2.0))
    with pytest.raises(TypeError):
        ops['other'] = trim  # type: ignore[index]


def test_register_edit_checks_the_description():
    """register_edit：登记后能按名字查到，默认值取函数签名；名字空（含只有空白）或已登记、函数不能调用或取不到签名、
    第一个参数不能按位置接收数据集、参数说明里有别的东西或和函数其余的关键字参数对不上、类型不认识、可选值不是非空元组
    或写在别的类型上、约束写错地方或值不对、长度没有配终点、exclude 指向不对、标志不是真假值都报错，报错时登记表不变。"""
    def suffixed(dataset, suffix='!'):
        names = {s: dataset.names[dataset.column_positions[(s, 0)]] + suffix for s in set(dataset.sample_idx)}
        return rename_samples(dataset, names)

    spec = register_edit('test_suffix_names', suffixed, parameters=[EditParameter('suffix', 'text')],
                         keeps_rows=True, keeps_ids=True)
    assert edit_operations()['test_suffix_names'] is spec and spec.defaults == {'suffix': '!'}
    assert spec.function(edit_dataset()).names[0] == 'S0!'

    def lengthy(dataset, length=None):
        return dataset

    def pair(dataset, x, channels=None):
        return dataset

    def keyword_first(*, dataset, suffix='!'):
        return dataset

    text = [EditParameter('suffix', 'text')]
    cases = [
        (PlotlibValueError, 'editdataset.register_name', {'value': ''}, lambda: register_edit('', suffixed, parameters=text,
                                                                                             keeps_rows=True, keeps_ids=True)),
        (PlotlibValueError, 'editdataset.register_exists', {'name': 'trim_rows'},
         lambda: register_edit('trim_rows', suffixed, parameters=text, keeps_rows=True, keeps_ids=True)),
        (PlotlibTypeError, 'editdataset.register_function', {'name': 'bad'},
         lambda: register_edit('bad', 3, parameters=text, keeps_rows=True, keeps_ids=True)),  # type: ignore[arg-type]
        (PlotlibValueError, 'editdataset.register_parameters', {'name': 'bad'},
         lambda: register_edit('bad', suffixed, parameters=[], keeps_rows=True, keeps_ids=True)),
        (PlotlibValueError, 'editdataset.register_parameters', {'name': 'bad'},
         lambda: register_edit('bad', suffixed, parameters=text + [EditParameter('nope', 'text')],
                               keeps_rows=True, keeps_ids=True)),
        (PlotlibValueError, 'editdataset.register_type', {'parameter': 'suffix', 'value': 'colour'},
         lambda: register_edit('bad', suffixed, parameters=[EditParameter('suffix', 'colour')],  # type: ignore[arg-type]
                               keeps_rows=True, keeps_ids=True)),
        (PlotlibValueError, 'editdataset.register_choices', {'parameter': 'suffix'},
         lambda: register_edit('bad', suffixed, parameters=[EditParameter('suffix', 'choice')],
                               keeps_rows=True, keeps_ids=True)),
        (PlotlibValueError, 'editdataset.register_choices', {'parameter': 'suffix'},
         lambda: register_edit('bad', suffixed, parameters=[EditParameter('suffix', 'text', choices=('a',))],
                               keeps_rows=True, keeps_ids=True)),
        (PlotlibValueError, 'editdataset.register_option', {'parameter': 'suffix', 'option': 'none_means'},
         lambda: register_edit('bad', suffixed, parameters=[EditParameter('suffix', 'text', none_means='all')],
                               keeps_rows=True, keeps_ids=True)),
        (PlotlibValueError, 'editdataset.register_option', {'parameter': 'suffix', 'option': 'ordered'},
         lambda: register_edit('bad', suffixed, parameters=[EditParameter('suffix', 'text', ordered=True)],
                               keeps_rows=True, keeps_ids=True)),
        (PlotlibValueError, 'editdataset.register_link', {'parameter': 'length', 'option': 'length'},
         lambda: register_edit('bad', lengthy, parameters=[EditParameter('length', 'length', optional=True)],
                               keeps_rows=True, keeps_ids=True)),
        (PlotlibValueError, 'editdataset.register_link', {'parameter': 'channels', 'option': 'exclude'},
         lambda: register_edit('bad', pair, parameters=[EditParameter('x', 'channel'),
                                                        EditParameter('channels', 'channels', exclude='nope')],
                               keeps_rows=True, keeps_ids=True)),
        (PlotlibValueError, 'editdataset.register_name', {'value': '   '},
         lambda: register_edit('   ', suffixed, parameters=text, keeps_rows=True, keeps_ids=True)),
        (PlotlibTypeError, 'editdataset.register_function', {'name': 'bad'},
         lambda: register_edit('bad', max, parameters=text, keeps_rows=True, keeps_ids=True)),   # 取不到签名
        (PlotlibValueError, 'editdataset.register_first', {'name': 'bad'},
         lambda: register_edit('bad', lambda: None, parameters=[], keeps_rows=True, keeps_ids=True)),  # type: ignore[arg-type]
        (PlotlibValueError, 'editdataset.register_first', {'name': 'bad'},
         lambda: register_edit('bad', keyword_first, parameters=text, keeps_rows=True, keeps_ids=True)),
        (PlotlibTypeError, 'editdataset.register_item', {'name': 'bad', 'value': 'suffix'},
         lambda: register_edit('bad', suffixed, parameters=['suffix'], keeps_rows=True, keeps_ids=True)),  # type: ignore[list-item]
        (PlotlibValueError, 'editdataset.register_choices', {'parameter': 'suffix'},
         lambda: register_edit('bad', suffixed, parameters=[EditParameter('suffix', 'choice', choices='ab')],  # type: ignore[arg-type]
                               keeps_rows=True, keeps_ids=True)),
        (PlotlibTypeError, 'editdataset.number_type', {'field': 'suffix.minimum'},
         lambda: register_edit('bad', suffixed, parameters=[EditParameter('suffix', 'integer', minimum=float('nan'))],
                               keeps_rows=True, keeps_ids=True)),
        (PlotlibTypeError, 'editdataset.bool_type', {'field': 'suffix.optional', 'value': 'yes'},
         lambda: register_edit('bad', suffixed, parameters=[EditParameter('suffix', 'text', optional='yes')],  # type: ignore[arg-type]
                               keeps_rows=True, keeps_ids=True)),
        (PlotlibTypeError, 'editdataset.bool_type', {'field': 'keeps_rows', 'value': 'yes'},
         lambda: register_edit('bad', suffixed, parameters=text, keeps_rows='yes', keeps_ids=True)),  # type: ignore[arg-type]
    ]
    for error, key, values, call in cases:
        with raises_key(error, key, **values):
            call()
    assert 'bad' not in edit_operations()


def made(data, names, units, samples, father=None, initial=None) -> DataSet:
    """直接按矩阵和元数据组一个数据集（来源不给时是 -1）。"""
    out = DataSet()
    out.data = np.asarray(data)
    out.names, out.units, out.sample_idx = list(names), list(units), list(samples)
    out.father_idx = list(father) if father is not None else [-1] * len(out.names)
    out.initial_idx = list(initial) if initial is not None else [-1] * len(out.names)
    return out.update_attributes()


def table_dataset() -> DataSet:
    """两个样品各两个通道（t、无标题的 V），样品号 0、3；样品名带制表符；样品 3 短一行；有 -inf 和 1e-05。"""
    nan = np.nan
    return made([[0.0, 1.5, 0.0, -np.inf], [0.5, nan, 1e-05, 3.0], [1.0, 2.25, nan, nan]],
                ['A\tx', 'A\tx', 'B', 'B'], ['t(s)', '', 't(s)', ''], [0, 0, 3, 3], [5, 6, 7, -1], [8, 9, 10, -1])


TABLE_TEXT = ('sample\t0\t0\t3\t3\r\n'
              'name\t"A\tx"\t"A\tx"\tB\tB\r\n'
              'unit\tt(s)\t\tt(s)\t\r\n'
              'father\t5\t6\t7\t-1\r\n'
              'initial\t8\t9\t10\t-1\r\n'
              '\t0.0\t1.5\t0.0\t-inf\r\n'
              '\t0.5\t\t1e-05\t3.0\r\n'
              '\t1.0\t2.25\t\t\r\n')


def same(a: DataSet, b: DataSet) -> bool:
    """数值（NaN 算相等、类型也要相同）和全部元数据都一样。"""
    return (a.data.dtype == b.data.dtype and a.data.shape == b.data.shape
            and bool(np.array_equal(a.data, b.data, equal_nan=True))
            and all(getattr(a, f) == getattr(b, f) for f in ('names', 'units', 'sample_idx', 'father_idx', 'initial_idx')))


def test_cells_are_written_so_they_read_back_exactly():
    """format_cell 写成能原样读回的最短形式：NaN 写空格，正负无穷写 inf、-inf，复数写 1.5+2j，虚部为 0 的复数写成实数，
    任一分量是 NaN 的复数算缺测、写空格；只收数（bool、字符串报错）；
    parse_cell 读回同一个值：空格是 NaN，nan、inf 不分大小写，科学记数法、复数的 i 和 j、空格和括号都认，
    虚部为 0 读成实数，任一分量是 NaN 读成 NaN；别的文字（Excel 的错误值、逗号小数、TRUE）报错。"""
    written = [(0.1, '0.1'), (1e-05, '1e-05'), (1e300, '1e+300'), (12345678.9, '12345678.9'), (2.0, '2.0'),
               (np.nan, ''), (np.inf, 'inf'), (-np.inf, '-inf'), (np.int64(3), '3'), (np.float32(0.5), '0.5'),
               (1.5 + 2j, '1.5+2j'), (-2j, '-0-2j'), (complex(1, 0), '1.0'), (complex(np.nan, np.nan), ''),
               (np.complex128(0.25 - 1e-05j), '0.25-1e-05j'), (complex(1, np.nan), ''), (complex(np.nan, 1), ''),
               (complex(np.inf, np.nan), '')]
    for value, text in written:
        assert format_cell(value) == text, value
        back = parse_cell(text)
        assert (np.isnan(back) and np.isnan(value)) or back == value, (value, back)
    read = [(' 1.5 ', 1.5), ('NaN', np.nan), ('INF', np.inf), ('-Infinity', -np.inf), ('1E3', 1000.0),
            ('1.5+2i', 1.5 + 2j), ('1.5 + 2j', 1.5 + 2j), ('(1.5+2j)', 1.5 + 2j), ('( 1 + 2i )', 1 + 2j), ('-2I', -2j),
            ('1+0j', 1.0), ('1+nanj', np.nan), ('nan+2j', np.nan)]
    for text, value in read:
        back = parse_cell(text)
        assert (np.isnan(back) and np.isnan(value)) or back == value, (text, back)
        assert type(back) is (complex if isinstance(value, complex) else float), (text, back)
    for text in ('#DIV/0!', 'abc', '1,5', 'TRUE', '1+2k'):
        with raises_key(PlotlibValueError, 'editdataset.cell_text', text=text):
            parse_cell(text)
    for value in (True, '1', None):
        with raises_key(PlotlibTypeError, 'editdataset.cell_value', value=value):
            format_cell(value)


def test_table_text_round_trips_dataset():
    """to_table 按 Origin 式版式写成制表符文本（Excel 的 excel-tab 格式：含制表符的格子加引号、最后一列空标题照留）：
    标签列在最左，表头 sample、name、unit、father、initial，数据行标签格为空；from_table 读回同一个数据集。
    lineage=False 不写来源，读回记 -1。末尾整行全空的行写出和读回时都去掉；从 Excel 粘回来的换行、
    末尾空行和行尾多余的制表符都不影响。复数照样往返，虚部全为 0 时读回实数；零行、全空列也能往返。"""
    data = table_dataset()
    assert to_table(data) == TABLE_TEXT
    assert same(from_table(TABLE_TEXT), data)
    pasted = TABLE_TEXT.replace('\r\n', '\n').replace('\t-inf\n', '\t-inf\t\t\n') + '\t\t\t\t\n\n\n'
    assert same(from_table(pasted), data)
    wide = TABLE_TEXT.replace('\t3\t3\r\n', '\t3\t3\t\t\r\n').replace('\tB\tB\r\n', '\tB\tB\t\r\n')
    assert same(from_table(wide), data)                                         # 表头行尾多出的空列也不算宽度
    plain = to_table(data, lineage=False)
    assert plain.splitlines()[3] == '\t0.0\t1.5\t0.0\t-inf'
    assert from_table(plain).father_idx == [-1] * 4 and from_table(plain).initial_idx == [-1] * 4

    padded = made(np.vstack([data.data, np.full((2, 4), np.nan)]), data.names, data.units, data.sample_idx,
                  data.father_idx, data.initial_idx)
    assert to_table(padded) == TABLE_TEXT                                        # 末尾全空的行不写

    wave = data.data.astype(complex)
    wave[0, 1] = 1.5 + 2j
    complex_data = made(wave, data.names, data.units, data.sample_idx, data.father_idx, data.initial_idx)
    assert '\t1.5+2j\t' in to_table(complex_data) and same(from_table(to_table(complex_data)), complex_data)
    assert from_table(to_table(made(data.data.astype(complex), data.names, data.units, data.sample_idx,
                                    data.father_idx, data.initial_idx))).data.dtype == np.float64
    half = made(np.array([[1 + 2j], [complex(1, np.nan)], [3 + 1j]]), ['A'], ['Z'], [0])
    for back in (from_table(to_table(half)), from_table_data(to_table_data(half))):
        assert back.data.shape == (3, 1) and np.isnan(back.data[1, 0].real) and back.data[1, 0].imag == 0
        assert back.data[2, 0] == 3 + 1j                                       # 半个 NaN 的复数整格算缺测

    empty = made(np.empty((0, 4)), data.names, data.units, data.sample_idx, data.father_idx, data.initial_idx)
    assert same(from_table(to_table(empty)), empty)
    hollow = data.data.copy()
    hollow[:, 3] = np.nan
    blank = made(hollow, data.names, data.units, data.sample_idx, data.father_idx, data.initial_idx)
    assert same(from_table(to_table(blank)), blank)


def test_table_data_round_trips_with_the_same_rules():
    """to_table_data 给结构化的版本：样品号、名字、标题、来源（lineage=False 时为 None）和数值副本，末尾全空的行去掉；
    from_table_data 读回同一个数据集，规则和制表符文本一致。"""
    data = table_dataset()
    table = to_table_data(data)
    assert isinstance(table, TableData)
    assert (table.samples, table.names, table.units) == ((0, 0, 3, 3), ('A\tx',) * 2 + ('B',) * 2, ('t(s)', '') * 2)
    assert (table.father, table.initial) == ((5, 6, 7, -1), (8, 9, 10, -1))
    assert table.values.dtype == np.float64 and table.values.shape == (3, 4)
    assert not np.shares_memory(table.values, data.data)
    assert same(from_table_data(table), data)
    bare = to_table_data(data, lineage=False)
    assert bare.father is None and bare.initial is None and from_table_data(bare).father_idx == [-1] * 4
    assert same(from_table_data(to_table_data(data)), from_table(to_table(data)))


def test_from_table_reports_where_the_table_is_wrong():
    """转回时校验并指出位置（row：数据区的行；column：数据列，不算标签列；都从 0 数；来源和名字、标题另有 field）：表头不是 sample、name、unit（可选 father、initial）；样品号、来源不是整数；数据格不是数；
    数据行开始以后标签格不空（数据行之前的未知标签算表头写错）；一行比表头宽。同一通道标题对不上时检查点报错。结构化版本还检查形状和类型。"""
    lines = TABLE_TEXT.split('\r\n')

    def text(row: int, line: str) -> str:
        return '\r\n'.join(lines[:row] + [line] + lines[row + 1:])

    swapped = '\r\n'.join([lines[1], lines[0]] + lines[2:])
    cases = [
        (PlotlibValueError, 'editdataset.table_labels', {}, swapped),
        (PlotlibValueError, 'editdataset.table_labels', {}, '\r\n'.join(lines[:2] + lines[5:])),
        (PlotlibValueError, 'editdataset.table_labels', {}, text(3, 'origin\t5\t6\t7\t-1')),
        (PlotlibValueError, 'editdataset.table_sample', {'column': 2, 'value': 'x'},
         text(0, 'sample\t0\t0\tx\t3')),
        (PlotlibValueError, 'editdataset.table_sample', {'column': 3, 'value': ''},
         text(0, 'sample\t0\t0\t3\t')),
        (PlotlibValueError, 'editdataset.table_lineage', {'field': 'father', 'column': 0, 'value': 'x'},
         text(3, 'father\tx\t6\t7\t-1')),
        (PlotlibValueError, 'editdataset.table_cell', {'row': 1, 'column': 3, 'value': '#DIV/0!'},
         text(6, '\t0.5\t\t1e-05\t#DIV/0!')),
        (PlotlibValueError, 'editdataset.table_row_label', {'row': 1, 'value': 'r1'},
         text(6, 'r1\t0.5\t\t1e-05\t3.0')),
        (PlotlibValueError, 'editdataset.table_width', {'row': 2, 'column': 4, 'columns': 4},
         text(7, '\t1.0\t2.25\t\t\t9')),
        (PlotlibRuntimeError, 'dataset.unit_mismatch', {'channel': 0}, text(2, 'unit\tt(s)\t\tx\t')),
    ]
    for error, key, values, table in cases:
        with raises_key(error, key, **values):
            from_table(table)
    assert same(from_table(text(3, 'father\t\t6\t7\t-1')), from_table(text(3, 'father\t-1\t6\t7\t-1')))  # 空来源是 -1

    good = to_table_data(table_dataset())
    bad = [
        ({'values': good.values[:, 0]}, PlotlibValueError, 'editdataset.table_shape', {}),
        ({'names': good.names[:3]}, PlotlibValueError, 'editdataset.table_shape', {}),
        ({'values': good.values.astype(str)}, PlotlibTypeError, 'editdataset.table_values', {}),
        ({'samples': (0, 0, 1.5, 3)}, PlotlibValueError, 'editdataset.table_sample',
         {'column': 2, 'value': 1.5}),
        ({'names': ('A', 'A', 7, 'B')}, PlotlibValueError, 'editdataset.table_text',
         {'field': 'name', 'column': 2, 'value': 7}),
        ({'initial': (8, 9, None, -1)}, PlotlibValueError, 'editdataset.table_lineage',
         {'field': 'initial', 'column': 2, 'value': None}),
    ]
    for change, error, key, values in bad:
        with raises_key(error, key, **values):
            from_table_data(replace(good, **change))


def test_integer_dataset_edits_without_warnings():
    """整数数据集：不用补 NaN 时保持整数，要补 NaN（如只给一个样品删行）或混入浮点列（序号、生成的 X）时变成浮点；
    都不发警告。"""
    ints = made(np.arange(12).reshape(3, 4), ['A'] * 2 + ['B'] * 2, ['t', 'V'] * 2, [0, 0, 1, 1])
    calls = [
        (lambda: pick_channels(ints, [1]), np.int64),
        (lambda: delete_rows(ints, [(0, 1)]), np.int64),
        (lambda: trim_rows(ints, 1, x=None), np.int64),
        (lambda: set_units(ints, {1: 'U'}), np.int64),
        (lambda: rename_samples(ints, {0: 'C'}), np.int64),
        (lambda: join_samples([ints, ints]), np.int64),
        (lambda: mask_rows(ints, 1, low=5), np.int64),
        (lambda: sort_rows(ints, 1, descending=True), np.int64),
        (lambda: drop_empty_rows(ints), np.int64),
        (lambda: split_channels(ints, 0), np.int64),
        (lambda: join_columns([ints, ints]), np.int64),
        (lambda: mask_rows(ints, 1, high=5, samples=[0]), np.float64),
        (lambda: insert_index(ints), np.float64),
        (lambda: trim_rows(ints, {(0, 1): 1, (1, 1): 2}, channels=[1], x=None), np.float64),
        (lambda: trim_rows(ints, 1, channels=[1], x=0), np.float64),
    ]
    with warnings.catch_warnings():
        warnings.simplefilter('error')
        for call, dtype in calls:
            assert call().data.dtype == dtype


def test_edit_functions_return_new_dataset_and_keep_input():
    """每个编辑函数都返回新的数据集（数据不和输入共用内存，已经过检查点），输入的数值和元数据都不变。"""
    data = edit_dataset()
    before = (data.data.copy(), [list(getattr(data, f)) for f in ('names', 'units', 'sample_idx', 'father_idx',
                                                                    'initial_idx')])
    calls = [
        lambda: trim_rows(data, {(0, V1): 2, (1, V1): None}, channels=[V1], x=T),
        lambda: trim_rows(data, 1, 4),
        lambda: trim_rows(data, x=None),
        lambda: delete_rows(data, [(0, 2)]),
        lambda: delete_rows(data, []),
        lambda: delete_channels(data, channels=[V2]),
        lambda: pick_channels(data, [TEMP, V1]),
        lambda: pick_samples(data, [1, 0]),
        lambda: insert_index(data, at=2),
        lambda: set_units(data, {V1: 'U (V)'}),
        lambda: rename_samples(data, {0: 'Run A'}),
        lambda: join_samples([data, data]),
        lambda: mask_rows(data, V1, low=12),
        lambda: crop_rows(data, (0, 2), x=T),
        lambda: sort_rows(data, V1, descending=True),
        lambda: drop_empty_rows(data),
        lambda: split_channels(data, T, [V1]),
        lambda: join_columns([data, data]),
        lambda: from_table(to_table(data)),
        lambda: from_table_data(to_table_data(data)),
    ]
    for call in calls:
        out = call()
        assert out is not data and not np.shares_memory(out.data, data.data)
        assert out.status == 'written'
        np.testing.assert_array_equal(data.data, before[0])
        assert [list(getattr(data, f)) for f in ('names', 'units', 'sample_idx', 'father_idx',
                                                 'initial_idx')] == before[1]
