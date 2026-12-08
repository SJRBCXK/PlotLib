"""验证无状态选区：按样品、名字、单位和位置选列，`by` 在上一步结果里再筛，`to_dataset` 导出子数据集。

重点比较选出的列（用原表位置 ``initial_idx`` 区分）、顺序和来源索引。

eis_dataset 的 9 列（便于对照下面的索引）：
    列号    0     1      2       3     4      5       6     7      8
    样品    S0    S0     S0      S1    S1     S1      S2    S2     S2
    单位    Freq  Zs'    Zs''    Freq  Zs'    Zs''    Freq  Zs'    Zs''
"""
import dataclasses

import numpy as np
import pytest

from conftest import raises_key

from plotlib.errors import PlotlibIndexError, PlotlibRuntimeError, PlotlibTypeError, PlotlibValueError
from plotlib.selection import Selection, select

ZS_RE, ZS_IM = "Zs'(ohm)", "Zs''(ohm)"


def test_select_conditions_pick_columns_in_written_order(eis_dataset):
    """各种条件选出的列和顺序：同一次 select 里的条件按书写顺序依次拼接。"""
    cases = [   # (条件, 选出的原表位置)
        (('all',),                              [0, 1, 2, 3, 4, 5, 6, 7, 8]),
        (('samples', [2, 1]),                   [6, 7, 8, 3, 4, 5]),          # 按列表顺序，样品内保持原顺序
        (('samples', [np.int64(1)]),            [3, 4, 5]),
        (('S1',),                               [3, 4, 5]),                   # 样品名
        ((ZS_RE,),                              [1, 4, 7]),                   # 单位
        ((ZS_IM, ZS_RE),                        [2, 5, 8, 1, 4, 7]),          # 先所有样品的 Zs''，再 Zs'
        ((4,),                                  [4]),
        ((-1,),                                 [8]),                         # 负数位置记成真实位置
        ((np.int64(4),),                        [4]),
        (([1, 4],),                             [1, 4]),
        ((1, 4),                                [1, 4]),
        (([np.int64(1), np.int32(4)],),         [1, 4]),
        ((('samples', [2]),),                   [6, 7, 8]),                   # 元组是嵌套的一组条件
        (('samples', [0], 'samples', [2]),      [0, 1, 2, 6, 7, 8]),
    ]
    for args, expected in cases:
        sel = select(eis_dataset, *args)
        assert isinstance(sel, Selection)
        assert sel.columns == tuple(expected), args
        sub = sel.to_dataset()
        assert sub.initial_idx == expected, args
        assert sub.father_idx == expected, args
        assert sub.sample_idx == [eis_dataset.sample_idx[i] for i in expected], args
        assert sub.units == [eis_dataset.units[i] for i in expected], args
        np.testing.assert_array_equal(sub.data, eis_dataset.data[:, expected])
    # 通道号按选出的顺序在每个样品内重编：先选的 Zs'' 是通道 0
    assert select(eis_dataset, ZS_IM, ZS_RE).to_dataset().channel_idx == [0, 0, 0, 1, 1, 1]


def test_by_resolves_conditions_in_previous_result(eis_dataset):
    """by 的名字、单位、位置都在上一步结果里解析；来源索引指向传给 select 的数据集。"""
    two_samples = select(eis_dataset, 'samples', [1, 2])          # 上一步：原表 3～8
    cases = [   # (by 的条件, 选出的原表位置)
        ((ZS_RE,),          [4, 7]),
        (('all',),          [3, 4, 5, 6, 7, 8]),
        ((0,),              [3]),              # 上一步结果的第 0 列，不是原表第 0 列
        ((-1,),             [8]),
        (('samples', [2]),  [6, 7, 8]),
        (('S2', 0),         [6, 7, 8, 3]),
    ]
    for args, expected in cases:
        sub = two_samples.by(*args).to_dataset()
        assert (sub.initial_idx, sub.father_idx) == (expected, expected), args
    assert select(eis_dataset, ZS_RE).by(1, 0).columns == (4, 1)   # 位置相对上一步，顺序照写


def test_selection_is_immutable(eis_dataset):
    """选区不可修改：by 返回新选区，原选区不变；失败的 by 也不影响原选区。"""
    sel = select(eis_dataset, 'samples', [2])
    narrowed = sel.by(ZS_RE)
    assert (sel.columns, narrowed.columns) == ((6, 7, 8), (7,))
    with pytest.raises(PlotlibValueError):
        sel.by(0, 'missing')
    assert sel.columns == (6, 7, 8)
    assert sel.by(0).columns == (6,)
    with pytest.raises(dataclasses.FrozenInstanceError):
        sel.columns = (0,)  # type: ignore[misc]
    positions = [0, 1]                                  # 直接构造时传列表：存成元组，外面再改列表不影响选区
    direct = Selection(eis_dataset, positions)  # type: ignore[arg-type]
    positions.append(8)
    assert direct.columns == (0, 1)


def test_to_dataset_copies_source_when_called(eis_dataset):
    """选区只记住原数据集和列位置：导出时才复制数据，导出的子数据集和原数据集互不影响。"""
    sel = select(eis_dataset, 'samples', [0])
    eis_dataset.data[0, 1] = 99.0                    # 选完以后改原数据，导出时读到的是新值
    first = sel.to_dataset()
    assert first.data[0, 1] == 99.0
    first.data[:] = 0                                # 改导出结果不影响原数据，也不影响下一次导出
    assert eis_dataset.data[0, 1] == 99.0
    assert sel.to_dataset().data[0, 1] == 99.0


def test_select_from_derived_dataset_keeps_initial_idx(eis_dataset):
    """从子数据集再选：father_idx 是在这个子数据集里的位置，initial_idx 仍指最初的列。"""
    sub = select(eis_dataset, 'samples', [2]).to_dataset()
    taken = select(sub, 1).to_dataset()
    assert (taken.father_idx, taken.initial_idx) == ([1], [7])


def test_bad_conditions_raise(eis_dataset):
    """条件写错时报错并指出是哪个；select 和 by 规则相同。"""
    cases = [   # (条件, 错误类型, 键, 要核对的参数)
        (('typo',),                 PlotlibValueError, 'selection.selector_not_found', {'value': 'typo'}),
        ((ZS_RE, 'typo'),           PlotlibValueError, 'selection.selector_not_found', {'value': 'typo'}),
        (('samples', [0, 77]),      PlotlibValueError, 'selection.samples_unknown',
         {'missing': [77], 'available': [0, 1, 2]}),
        (('samples',),              PlotlibValueError, 'selection.samples_argument', {}),
        (('samples', (0, 1)),       PlotlibValueError, 'selection.samples_argument', {}),   # 必须是 list
        (('samples', [0, 'a']),     PlotlibValueError, 'selection.samples_argument', {}),
        (('samples', [True]),       PlotlibValueError, 'selection.samples_argument', {}),   # bool 不算样品号
        ((1.5,),                    PlotlibTypeError, 'selection.selector_type', {'type': 'float', 'value': 1.5}),
        ((True,),                   PlotlibTypeError, 'selection.selector_type', {}),
        (([False, True],),          PlotlibTypeError, 'selection.selector_type', {}),
        ((np.bool_(True),),         PlotlibTypeError, 'selection.selector_type', {}),
        ((9,),                      PlotlibIndexError, 'selection.columns_out_of_range',
         {'positions': [9], 'count': 9}),
        ((),                        PlotlibValueError, 'selection.nothing_selected', {}),
        (('samples', []),           PlotlibValueError, 'selection.nothing_selected', {}),
        ((0, 4),                    PlotlibRuntimeError, 'dataset.unit_mismatch', {}),     # 同一通道单位不一致
    ]
    for args, error, key, values in cases:
        with raises_key(error, key, **values):
            select(eis_dataset, *args)
    # 只有 'samples' 是关键字；其他写法按名字或单位查找，找不到就报错
    for keyword in ('Samples', 'sample', 'Group1', 'group'):
        with raises_key(PlotlibValueError, 'selection.selector_not_found', value=keyword):
            select(eis_dataset, keyword, [0])
    # by 用同一套规则，位置按上一步结果的列数检查
    with raises_key(PlotlibIndexError, 'selection.columns_out_of_range', positions=[3], count=3):
        select(eis_dataset, 'samples', [0]).by(3)
