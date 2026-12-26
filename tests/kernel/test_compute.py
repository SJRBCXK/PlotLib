"""验证计算层的积木：样品视图、按组遍历、回调结果、逐样品归并、按组归并和求模。

脚本显式写循环：``sample_views`` / ``group_views`` 给出每个样品（每组）的数据，
回调的结果交给 ``merge`` / ``merge_groups`` 组成新的数据集，原数据集不变。

eis_dataset 的 9 列：
    列号    0     1      2       3     4      5       6     7      8
    样品    S0    S0     S0      S1    S1     S1      S2    S2     S2
    单位    Freq  Zs'    Zs''    Freq  Zs'    Zs''    Freq  Zs'    Zs''
三个样品的频率都是 1, 10, 100；S0 的 Zs' 是 10, 20, 30、Zs'' 是 -1, -2, -3，S1 = S0 × 2，S2 = S0 × 3。
"""
import warnings
from collections.abc import Callable
from typing import Any

import numpy as np
import pytest

from conftest import raises_key

from plotlib import compute
from plotlib.compute import (Reduction, ResultColumns, baseline, butterworth, derivative, group_views,
                             interior_gaps, merge, merge_groups, norm, integrate, normalize, operations,
                             point_offsets, point_rows, points, reduce_columns,
                             reduce_groups,
                             reduce_values, register_operation, resampled_channels, run_operation, sample_views,
                             scale, smooth, zero)
from plotlib.dataset import DataSet
from plotlib.errors import (PlotlibError, PlotlibKeyError, PlotlibRuntimeError, PlotlibTypeError, PlotlibValueError,
                            PlotlibWarning)
from plotlib.group import Group
from plotlib.formula import run_formula
from plotlib.i18n import tr
from plotlib.operators import resample, slice_x, uniform_grid
from plotlib.selection import select

ZS_RE, ZS_IM = "Zs'(ohm)", "Zs''(ohm)"
nan, inf = np.nan, np.inf


def ragged_dataset() -> DataSet:
    """样品 0（A，4 行）和样品 3（B，2 行）：拼在一起后 B 的末尾补了 2 行 NaN。

    A 的 V 中间缺一个值，I 的最后一个值缺失（最后一行不是全空，不能裁）。
    """
    ds = DataSet()
    a = np.array([[0, 1, 10], [1, 2, 20], [2, nan, 30], [3, 4, nan]], dtype=float)
    b = np.array([[0, 5, 7], [1, 6, 8]], dtype=float)
    for sample, name, values in ((0, 'A', a), (3, 'B', b)):
        ds.expandata(DataSet().form_array(values, [name] * 3, ['t(s)', 'V', 'I'], sample, repeat_times=3))
    return ds


def test_sample_views_trim_padding_and_keep_source_channels():
    """每个样品一个视图：按选区顺序给出原通道号和单位，裁掉该样品全部通道同时为 NaN 的末尾行。"""
    ds = ragged_dataset()
    views = list(sample_views(select(ds, 'V', 't(s)')))
    assert [(v.id, v.name, v.channels, v.units) for v in views] == [
        (0, 'A', (1, 0), ('V', 't(s)')),
        (3, 'B', (1, 0), ('V', 't(s)')),
    ]
    a, b = views
    np.testing.assert_array_equal(a.values, [[1, 0], [2, 1], [nan, 2], [4, 3]])    # 中间的 NaN 保留
    np.testing.assert_array_equal(b.values, [[5, 0], [6, 1]])                         # 补的 2 行被裁掉
    np.testing.assert_array_equal(a[0], [0, 1, 2, 3])                                 # 按原通道号取列
    with raises_key(PlotlibKeyError, 'compute.channel_not_selected', sample=0, channel=2):
        a[2]
    for bad in (True, np.bool_(False), 1.0):                                          # bool、小数不算通道号
        with raises_key(PlotlibTypeError, 'compute.channel_type'):
            a[bad]  # type: ignore[index]
    a.values[:] = 0                                                                   # 视图是副本
    assert ds.data[0, 1] == 1
    # 直接给数据集等于选全部列
    assert [v.channels for v in sample_views(ds)] == [(0, 1, 2), (0, 1, 2)]
    # 整数提升为浮点，除法不截断；复数保持复数
    ints = DataSet().form_array(np.array([[1, 2], [3, 4]]), ['N'] * 2, ['a', 'b'], 0, repeat_times=2)
    assert next(iter(sample_views(ints))).values[0, 0] / 2 == 0.5
    cplx = DataSet().form_array(np.array([[1 + 2j], [3j]]), ['C'], ['z'], 0)
    assert next(iter(sample_views(cplx))).values.dtype == np.complex128


def test_group_views_follow_group_and_member_order(eis_dataset):
    """按分组顺序遍历，组内成员按 num 的书写顺序；成员不在选区里时报错。"""
    groups = Group(eis_dataset, {'g2': {'num': [2, 0]}, 'g1': {'num': [1]}})
    found = [(name, [v.id for v in members], members[0].channels)
             for name, members in group_views(select(eis_dataset, ZS_RE), groups)]
    assert found == [('g2', [2, 0], (1,)), ('g1', [1], (1,))]
    shared = Group(eis_dataset, {'r1': {'num': [0, 1]}, 'r2': {'num': [0, 2]}})      # 样品 0 在两个组里
    (_, first), (_, second) = group_views(select(eis_dataset, ZS_RE), shared)
    first[0].values[:] = 99
    np.testing.assert_array_equal(second[0].values[:, 0], [10, 20, 30])
    with raises_key(PlotlibValueError, 'compute.group_samples_missing', group='g2', missing=[2]):
        list(group_views(select(eis_dataset, 'samples', [0, 1]), groups))


def test_result_columns_normalize_shape_and_check_metadata():
    """回调结果整理成二维（标量 1 × 1、一维一列、0 行可以）；单位和名字的个数要对得上列数。"""
    assert ResultColumns(2.0).data.shape == (1, 1)
    assert ResultColumns(np.arange(3)).data.shape == (3, 1)
    assert ResultColumns(np.empty((0, 2)), units=('a', 'b')).data.shape == (0, 2)
    assert ResultColumns(np.ones((2, 2)), names='x').names == 'x'                     # 一个名字给所有列
    cases = [   # (构造参数, 键)
        (dict(data=np.ones((2, 2)), units='V'), 'compute.units_count'),              # 多列不能只给一个单位
        (dict(data=np.ones((2, 2)), units=('a',)), 'compute.units_count'),
        (dict(data=np.ones((2, 2)), names=('a', 'b', 'c')), 'compute.names_count'),
        (dict(data=np.ones((2, 2, 2))), 'compute.result_dims'),
    ]
    for kwargs, key in cases:
        with raises_key(PlotlibValueError, key):
            ResultColumns(**kwargs)


def test_merge_append_copies_all_channels_then_adds_results(eis_dataset):
    """append：结果里的样品保留原数据集的全部通道（没选的频率也在），末尾追加新通道；原数据集不变。"""
    sel = select(eis_dataset, ZS_RE, ZS_IM)
    results = {s.id: norm(s.values) for s in sample_views(sel) if s.id != 1}       # 跳过样品 1
    out = merge(sel, results, units='|Z|(ohm)')
    assert out.sample_idx == [0] * 4 + [2] * 4
    assert out.channel_idx == [0, 1, 2, 3] * 2
    assert out.units == ["Frequency(Hz)", ZS_RE, ZS_IM, '|Z|(ohm)'] * 2
    assert out.names == ['S0'] * 4 + ['S2'] * 4                                     # 默认用样品名
    base = np.sqrt([101.0, 404.0, 909.0])
    np.testing.assert_allclose(out.data[:, 3], base)
    np.testing.assert_allclose(out.data[:, 7], 3 * base)
    np.testing.assert_array_equal(out.data[:, [0, 1, 2]], eis_dataset.data[:, [0, 1, 2]])
    assert (out.father_idx[:3], out.father_idx[4:7]) == ([0, 1, 2], [6, 7, 8])
    assert eis_dataset.data.shape == (3, 9)
    # 名字：label 拼在样品名后面（字符串或函数名），ResultColumns.names 优先
    assert merge(sel, results, units='|Z|(ohm)', label='mod').names[3] == 'S0_mod'
    assert merge(sel, results, units='|Z|(ohm)', label=norm).names[3] == 'S0_norm'
    named = {0: ResultColumns(results[0], units='|Z|(ohm)', names='Z')}
    assert merge(sel, named, label='mod').names == ['S0'] * 3 + ['Z']
    assert merge(sel, results, units=(u for u in ['|Z|(ohm)'])).units[7] == '|Z|(ohm)'  # 生成器只读一次
    short = ragged_dataset()                                                         # 样品 3 只有 2 行
    only_b = merge(short, {3: np.ones(2)}, units='u')
    assert (only_b.data.shape, only_b.sample_idx) == ((2, 4), [3] * 4)


def test_merge_extract_keeps_only_results_and_empty_samples(eis_dataset):
    """extract：只留结果列，行数可以不同；0 行的样品也保留，用 NaN 补齐。"""
    sel = select(eis_dataset, ZS_RE)
    results = {0: ResultColumns(np.array([[1.0, 2.0], [3.0, 4.0]]), units=('p', 'f')),
               2: ResultColumns(np.empty((0, 2)), units=('p', 'f'))}
    out = merge(sel, results, mode='extract')
    assert (out.sample_idx, out.channel_idx, out.units) == ([0, 0, 2, 2], [0, 1, 0, 1], ['p', 'f'] * 2)
    np.testing.assert_array_equal(out.data, [[1, 2, nan, nan], [3, 4, nan, nan]])


def test_merge_rejects_bad_results(eis_dataset):
    """结果字典写错时报错并指出是哪个样品；原数据集不变。"""
    sel = select(eis_dataset, ZS_RE)
    ones = np.ones(3)
    cases = [   # (结果, merge 的其他参数, 错误类型, 键, 要核对的参数)
        ({}, {}, PlotlibValueError, 'compute.results_empty', {}),
        ({5: ones}, {'units': 'u'}, PlotlibValueError, 'compute.results_unknown', {'unknown': [5]}),
        ({0: np.ones((3, 1)), 1: np.ones((3, 2))}, {'units': None}, PlotlibValueError,
         'compute.result_columns_mismatch', {}),
        ({0: ones}, {}, PlotlibValueError, 'compute.units_missing', {'name': 'S0'}),
        ({0: np.ones(2)}, {'units': 'u'}, PlotlibValueError, 'compute.append_rows_mismatch',
         {'sample': 0, 'expected': 3, 'count': 2}),
        ({0: ones}, {'units': 'u', 'label': lambda v: v}, PlotlibValueError, 'compute.label_invalid', {}),
        ({0: ones}, {'units': 'u', 'label': '  '}, PlotlibValueError, 'compute.label_invalid', {}),
        ({0: ones}, {'units': 'u', 'mode': 'replace'}, PlotlibValueError, 'compute.merge_mode', {}),
        ({0: ResultColumns(ones, units='a'), 1: ResultColumns(ones, units='b')}, {}, PlotlibRuntimeError,
         'dataset.unit_mismatch', {}),                                               # 新通道在两个样品里单位不同
    ]
    for results, kwargs, error, key, values in cases:
        with raises_key(error, key, **values):
            merge(sel, results, **kwargs)
    assert eis_dataset.data.shape == (3, 9)


def test_merge_groups_carries_x_and_checks_alignment(eis_dataset):
    """每组一个新样品（号从 0 起）；声明了 x 就放在通道 0（没选也能取），并检查组内各样品的 x 一致。"""
    groups = Group(eis_dataset, {'r1': {'num': [0, 1]}, 'r2': {'num': [0, 2]}})
    sel = select(eis_dataset, ZS_RE, ZS_IM)
    results = {name: members[1].values / members[0].values for name, members in group_views(sel, groups)}
    out = merge_groups(sel, groups, results, x=0, units=('', ''), label='ratio')
    assert out.sample_idx == [0] * 3 + [1] * 3
    assert out.units == ['Frequency(Hz)', '', ''] * 2
    assert out.names == ['r1', 'r1_ratio', 'r1_ratio', 'r2', 'r2_ratio', 'r2_ratio']    # x 列用组名
    np.testing.assert_array_equal(out.data[:, 0], [1, 10, 100])
    np.testing.assert_array_equal(out.data[:, [1, 2, 4, 5]], [[2, 2, 3, 3]] * 3)
    assert merge_groups(sel, groups, results, units=('', '')).channel_idx == [0, 1] * 2    # 不给 x 就不带

    shifted = select(eis_dataset, 'all').to_dataset()
    shifted.data[1, 3] = 11.0                                                        # 样品 1 的第 2 个频率点变了
    shifted_groups = Group(shifted, {'r1': {'num': [0, 1]}})
    shifted_sel = select(shifted, ZS_RE)
    one = {'r1': np.ones(3)}
    with raises_key(PlotlibValueError, 'compute.x_mismatch', group='r1', sample=1):
        merge_groups(shifted_sel, shifted_groups, one, x=0, units='')
    assert merge_groups(shifted_sel, shifted_groups, one, x=0, units='', atol=1.0).num_samples == 1

    cases = [   # (结果, 其他参数, 键, 要核对的参数)
        ({}, {}, 'compute.results_empty', {}),
        ({'zz': np.ones(3)}, {}, 'compute.results_unknown', {'unknown': ['zz']}),
        ({'r1': np.ones(2)}, {'x': 0}, 'compute.group_rows_mismatch', {'group': 'r1', 'expected': 3, 'count': 2}),
        ({'r1': np.ones(3)}, {'x': 5}, 'compute.x_missing', {'sample': 0, 'channel': 5}),
    ]
    with raises_key(PlotlibTypeError, 'compute.x_type'):                              # bool 不算通道号
        merge_groups(sel, groups, {'r1': np.ones(3)}, x=True, units='')
    for results, kwargs, key, values in cases:
        with raises_key(PlotlibValueError, key, **values):
            merge_groups(sel, groups, results, units='', **kwargs)


def test_norm_by_rows_and_checks_order():
    """逐行范数（默认 2 阶），阶数只收非零整数，数据只收一维或二维。"""
    values = np.array([[3.0, 4.0], [0.0, 0.0], [nan, 1.0]])
    np.testing.assert_allclose(norm(values), [5, 0, nan])
    np.testing.assert_allclose(norm(values, order=np.int64(1)), [7, 0, nan])
    for order, error, key in ((0, PlotlibValueError, 'compute.norm_order_zero'),
                              (1.5, PlotlibTypeError, 'compute.norm_order_type'),
                              (True, PlotlibTypeError, 'compute.norm_order_type')):
        with raises_key(error, key):
            norm(values, order=order)       # type: ignore[arg-type]
    for bad in (3.0, np.ones((2, 2, 2))):
        with raises_key(PlotlibValueError, 'compute.norm_dims'):
            norm(bad)


def test_norm_without_overflow():
    """整数平方不在整数类型里溢出；浮点的中间平方溢出、结果可表示时也算得出来；复数取模、负阶也照常。"""
    for row, order, expected in (([50000, 50000], 2, 50000 * 2 ** 0.5), ([3e200, 4e200], 2, 5e200),
                                 ([3, 4], 1, 7), ([3, 4], 3, 91 ** (1 / 3)), ([0, 0], 2, 0),
                                 ([3 + 4j, 0], 2, 5),                        # 复数取模，不丢虚部
                                 ([1e200, 1e-200], -1, 1e-200),             # 负阶：由最小的数主导，不下溢成 0
                                 ([2, 0], -1, 0)):
        dtype = {int: np.int32, float: float, complex: complex}[type(row[0])]
        np.testing.assert_allclose(norm(np.array([row], dtype=dtype), order=order), [expected], rtol=1e-12)
    # complex64 取模时不能在单精度里溢出：|3e38+3e38j| ≈ 4.24e38 超出 float32，结果 2.12e38 可以表示
    z = np.array([[3e38 + 3e38j, 3e38 + 3e38j]], dtype=np.complex64)
    np.testing.assert_allclose(norm(z, order=-1), [3e38 * 2 ** 0.5 / 2], rtol=1e-6)


def test_reduce_values_statistics():
    """
    四列：[1, NaN, 3, 5]、[7]、[2]、全 NaN（末尾补的 NaN 一并给出）。
    忽略 NaN 后手算；单个有效值的 std / sem 为 NaN，全 NaN 的列任何汇总都是 NaN。
    """
    columns = [np.array(values, dtype=np.float32) for values in      # 单精度输入，结果提升到双精度
               ([1, nan, 3, 5], [7, nan, nan, nan], [2, nan, nan, nan], [nan, nan, nan, nan])]
    expected = {
        'mean': [3, 7, 2, nan], 'median': [3, 7, 2, nan],
        'first': [1, 7, 2, nan], 'last': [5, 7, 2, nan],
        'max': [5, 7, 2, nan], 'min': [1, 7, 2, nan],
        'std': [2, nan, nan, nan], 'sem': [2 / 3 ** 0.5, nan, nan, nan],
        np.sum: [9, 7, 2, nan],                     # 函数收到去掉 NaN 的一维数组
    }
    for how, values in expected.items():
        results = [reduce_values(column, how) for column in columns]
        assert all(np.asarray(result).dtype == np.float64 for result in results), how
        np.testing.assert_allclose(results, values, rtol=1e-12, err_msg=str(how))

    # None：至多一个有效值，原样取出；多于一个时报错，信息带调用方给的位置和个数
    assert reduce_values(columns[1], None) == 7 and np.isnan(reduce_values(columns[3], None))
    with raises_key(PlotlibValueError, 'compute.reduce_ambiguous', where='S3 F(N)', count=3):
        reduce_values(columns[0], None, where='S3 F(N)')

    # 写法不对、函数返回的不是一个实数（数组、字符串、None、复数），都在汇总时报错
    for how, error in (('avg', ValueError), (3, TypeError), (lambda v: v, TypeError),
                       (lambda v: 'bad', TypeError), (lambda v: None, TypeError), (lambda v: 3 + 4j, TypeError)):
        with pytest.raises(error):
            reduce_values(columns[0], how)       # type: ignore[arg-type]
    with raises_key(PlotlibTypeError, 'compute.reduce_complex'):
        reduce_values(np.array([1 + 1j]), 'mean')

    # 中间步骤不上溢、不下溢：std 的平方项、mean 的求和（含正负无穷相加得到 NaN）；
    # 常规量级走原来的算法，大偏置、小波动的数据不因缩放丢精度
    extremes: list[tuple[list[float], Reduction, float]] = [
        ([1e200, 2e200], 'std', 0.5 ** 0.5 * 1e200), ([1e-200, 2e-200], 'std', 0.5 ** 0.5 * 1e-200),
        ([1e308, 1e308], 'mean', 1e308), ([1e308, 1e308], 'median', 1e308),
        ([1e308, 1e308, -1e308, -1e308], 'mean', 0.0), ([1e15, 1e15 + 1], 'std', 0.5 ** 0.5),
        ([-1.5e308, 1.5e308], 'sem', 1.5e308)]          # 标准差本身上溢，除以 √n 后可以表示
    for values, how, value in extremes:
        np.testing.assert_allclose(reduce_values(np.array(values), how), value, rtol=1e-12)


def test_reduce_groups():
    """
    样品 A（0）：F [1, 9]，E [10, 30]；B（2）：F [3]，E [50]；C（4）：F [5, NaN]，E 全 NaN。
    G1 = {A, B}，G2 = {B, C}（B 同属两组，各算一次）。行数不等：within='max' 必须先得到每个样品的一个值
    （A 的 F 是 9，不是把 1、9、3 三行混在一起统计）。
    """
    data = DataSet().form_array(np.array([[1, 10], [9, 30]]), ['A', 'A'], ['F(N)', 'E(%)'], 0, repeat_times=2)
    data.expandata(DataSet().form_array(np.array([[3, 50]]), ['B', 'B'], ['F(N)', 'E(%)'], 2, repeat_times=2))
    data.expandata(DataSet().form_array(np.array([[5, nan], [nan, nan]]), ['C', 'C'], ['F(N)', 'E(%)'], 4,
                                        repeat_times=2))
    groups = Group(data, {'G1': {'num': [0, 2]}, 'G2': {'num': [2, 4]}})

    # 样品汇总值：G1 的 F 是 [9, 3]、E 是 [30, 50]；G2 的 F 是 [3, 5]、E 是 [50]（C 的 E 全 NaN，不计数）
    cases: list[tuple[Reduction, list]] = [('mean', [6, 40, 4, 50]),
                                           ('std', [18 ** 0.5, 200 ** 0.5, 2 ** 0.5, nan]),
                                           ('sem', [3, 10, 1, nan])]
    for how, expected in cases:
        result = reduce_groups(groups, how, within='max')
        np.testing.assert_allclose(result.data, [expected], rtol=1e-12, err_msg=str(how))
        assert (result.names, result.units, result.sample_idx) == (
            ['G1', 'G1', 'G2', 'G2'], ['F(N)', 'E(%)'] * 2, [0, 0, 1, 1])

    # channels 定顺序和范围：结果的第 i 个通道对应 channels[i]
    result = reduce_groups(groups, 'mean', within='max', channels=[1, 0])
    np.testing.assert_allclose(result.data, [[40, 6, 50, 4]])
    assert result.units == ['E(%)', 'F(N)'] * 2

    # within=None：每个样品的每个通道至多一个有效值；A 的 F 有两行，报错并指出分组、样品和单位
    where = tr('compute.where_group_sample', group='G1', name='A', sample=0, unit='F(N)')
    with raises_key(PlotlibValueError, 'compute.reduce_ambiguous', count=2, where=where):
        reduce_groups(groups, 'mean')
    np.testing.assert_allclose(reduce_groups(Group(data, {'g': {'num': [2]}}), 'mean').data, [[3, 50]])

    with raises_key(PlotlibValueError, 'compute.group_channel_missing', group='G1', sample=0, channel=5):
        reduce_groups(groups, 'mean', within='max', channels=[5])
    with raises_key(PlotlibTypeError, 'compute.channel_type', value=True):   # bool 不当通道号、行数
        reduce_groups(groups, 'mean', within='max', channels=[True])  # type: ignore[list-item]
    with raises_key(PlotlibTypeError, 'compute.rows_type', value=True):
        reduce_groups(groups, 'mean', within='max', rows=True)

    # 一次算几种：每个样品只汇总一次，均值和误差来自同一批样品汇总值。
    # 汇总函数每次被调用返回不同的值（1、3，之后 10、30）：分两次算时柱高是 2、标准差却按 10、30 算成 14.14
    class Drifting:
        def __init__(self):
            self.calls = 0

        def __call__(self, values):
            self.calls += 1
            return [1, 3, 10, 30][self.calls - 1]

    within = Drifting()
    mean, std = reduce_groups(Group(data, {'G1': {'num': [0, 2]}}), ['mean', 'std'], within=within, channels=[0])
    assert (mean.data.tolist(), round(float(std.data[0, 0]), 3), within.calls) == ([[2.0]], 1.414, 2)

    # 两步之间检查：某个样品汇总出无穷大就报错（A 得 +inf、B 得 -inf，第二步求均值会悄悄变成 NaN）
    with raises_key(PlotlibValueError, 'compute.group_infinite_value', group='G1', name='A', sample=0,
                    unit='F(N)', value=np.inf):
        reduce_groups(groups, 'mean', within=lambda v: np.inf if v[0] == 1 else -np.inf, channels=[0])


def test_group_computation_reproduces_old_apply(eis_dataset):
    """
    旧 Group.apply 的用法改成 group_views 循环 + merge_groups：数值、样品号不变，
    label 传函数时名字仍是「组名_函数名」（11-18 用户定的图例规则）。
    """
    def subtract(first, second):
        return second.values - first.values

    def ratio(first, second):
        return second.values / first.values

    before = eis_dataset.data.copy()
    sel = select(eis_dataset, ZS_RE, ZS_IM)
    s0 = np.array([[10, -1], [20, -2], [30, -3]], dtype=float)

    diff = Group(eis_dataset, {'diff': {'num': [0, 1]}})
    results = {name: subtract(*members) for name, members in group_views(sel, diff)}
    result = merge_groups(sel, diff, results, units=(ZS_RE, ZS_IM), label=subtract)
    np.testing.assert_allclose(result.data, s0)                      # S1 - S0 = S0
    assert (result.names, result.units) == (['diff_subtract'] * 2, [ZS_RE, ZS_IM])

    ratios = Group(eis_dataset, {'S1/S0': {'num': [0, 1]}, 'S2/S0': {'num': [0, 2]}})
    results = {name: ratio(*members) for name, members in group_views(sel, ratios)}
    result = merge_groups(sel, ratios, results, x=0, units=('', ''), label=ratio)
    assert result.sample_idx == [0, 0, 0, 1, 1, 1]
    assert result.names == ['S1/S0'] + ['S1/S0_ratio'] * 2 + ['S2/S0'] + ['S2/S0_ratio'] * 2
    np.testing.assert_allclose(result.data[:, [0, 3]], [[1, 1], [10, 10], [100, 100]])   # 频率透传
    np.testing.assert_allclose(result.data[:, [1, 2]], 2)            # S1 / S0
    np.testing.assert_allclose(result.data[:, [4, 5]], 3)            # S2 / S0
    np.testing.assert_array_equal(eis_dataset.data, before)


# ══════════════════════════════════════════════
# 登记的计算：按名字调用，库内部走 sample_views → 算子 → merge
# ══════════════════════════════════════════════
@pytest.fixture
def registry(monkeypatch):
    """登记表换成副本，测试里登记的计算不留到别的测试。"""
    monkeypatch.setattr(compute, '_OPERATIONS', dict(compute._OPERATIONS))


def test_run_operation_matches_hand_written_loop(eis_dataset):
    """登记的 norm 和脚本手写循环结果相同；单位默认按模板生成，units= 覆盖；名字接上算子名。"""
    sel = select(eis_dataset, ZS_RE, ZS_IM)
    out = run_operation(sel, 'norm')
    by_hand = merge(sel, {s.id: norm(s.values) for s in sample_views(sel)}, units='|Z|(ohm)', label='norm')
    np.testing.assert_array_equal(out.data, by_hand.data)
    assert (out.names, out.sample_idx, out.channel_idx) == (by_hand.names, by_hand.sample_idx, by_hand.channel_idx)
    assert out.units[3] == f"|{ZS_RE}, {ZS_IM}|"                                     # 多列合成一列：标题用逗号连起来
    assert run_operation(sel, 'norm', units='|Z|(ohm)').units == by_hand.units
    np.testing.assert_allclose(run_operation(sel, 'norm', order=1).data[:, 3], [11, 22, 33])
    spec = operations()['norm']
    assert (spec.name, spec.kernel, spec.needs_x, spec.mode, spec.units) == ('norm', norm, False, 'append', '|{y}|')
    assert eis_dataset.data.shape == (3, 9)


def test_registered_operation_takes_x_from_source(eis_dataset, registry):
    """需要 x 的计算：x 按原表通道号从原数据集取，不必选中；选中了也不参与计算。逐列的结果按列套模板。"""
    register_operation('per_x', lambda values, *, x: values / x[:, None], needs_x=True, mode='append',
                       units='{y}/{x}')
    register_operation('peak', lambda values: values.max(axis=0, keepdims=True), needs_x=False, mode='extract', units='max({y})')
    for sel in (select(eis_dataset, ZS_RE, ZS_IM), select(eis_dataset, 'Frequency(Hz)', ZS_RE, ZS_IM)):
        out = run_operation(sel, 'per_x', x=0)
        assert out.units[3:5] == [f'{ZS_RE}/Frequency(Hz)', f'{ZS_IM}/Frequency(Hz)']
        assert out.names[3:5] == ['S0_per_x'] * 2
        np.testing.assert_allclose(out.data[:, 3:5], [[10, -1], [2, -0.2], [0.3, -0.03]])
    ragged = ragged_dataset()                                                        # 样品 3 只有 2 行：x 也只取 2 行
    np.testing.assert_allclose(run_operation(select(ragged, 'I'), 'per_x', x=1).data[:2, 7], [7 / 5, 8 / 6])
    # 算子自己返回 ResultColumns：名字、单位按它的，调用时写的 units 仍然优先
    register_operation('first', lambda values: ResultColumns(values[:, :1], units='u', names='F'), needs_x=False,
                       mode='append', units='{y}')
    first = run_operation(select(eis_dataset, ZS_RE, ZS_IM), 'first')
    assert (first.units[3], first.names[3]) == ('u', 'F')
    np.testing.assert_allclose(first.data[:, 3], [10, 20, 30])
    assert run_operation(select(eis_dataset, ZS_RE, ZS_IM), 'first', units='w').units[3] == 'w'
    peaks = run_operation(select(eis_dataset, ZS_RE, ZS_IM), 'peak')
    assert (peaks.units, peaks.channel_idx) == ([f'max({ZS_RE})', f'max({ZS_IM})'] * 3, [0, 1] * 3)
    np.testing.assert_allclose(peaks.data, [[30, -1, 60, -2, 90, -3]])


def test_operation_parts_split_each_column(eis_dataset, registry):
    """多部分算子按输入通道展开结果，验证列顺序、默认命名、标题覆盖和结果列数检查。"""
    register_operation('band', lambda values: np.stack([values - 1, values + 1], axis=2).reshape(len(values), -1),
                       needs_x=False, mode='append', units=('lo({y})', 'hi({y})'), parts=('low', 'high'))
    spec = operations()['band']
    assert (spec.units, spec.parts) == (('lo({y})', 'hi({y})'), ('low', 'high'))
    out = run_operation(select(eis_dataset, ZS_RE, ZS_IM), 'band')
    assert out.units[3:7] == [f'lo({ZS_RE})', f'hi({ZS_RE})', f'lo({ZS_IM})', f'hi({ZS_IM})']
    assert out.names[3:7] == ['S0_low', 'S0_high'] * 2
    assert out.names[10:14] == ['S1_low', 'S1_high'] * 2
    np.testing.assert_allclose(out.data[:, 3:7], [[9, 11, -2, 0], [19, 21, -3, -1], [29, 31, -4, -2]])  # 虚部 -1, -2, -3
    assert run_operation(select(eis_dataset, ZS_RE), 'band', units=('a', 'b')).units[3:5] == ['a', 'b']
    register_operation('short', lambda values: values, needs_x=False, mode='append', units=('{y}', '{y}'),
                       parts=('one', 'two'))
    with raises_key(PlotlibValueError, 'compute.operation_parts_count', name='short', count=1, expected=2):
        run_operation(select(eis_dataset, ZS_RE), 'short')


def test_operation_errors(eis_dataset, registry):
    """登记和调用写错时报错；原数据集不变。"""
    register_operation('per_x', lambda values, *, x: values / x[:, None], needs_x=True, mode='append', units='{y}')
    kernel = lambda values: values                                                  # noqa: E731
    registrations = [   # (名字, 算子, 其他参数, 错误类型, 键)
        ('norm', kernel, {}, PlotlibValueError, 'compute.operation_exists'),           # 不覆盖已有的
        ('  ', kernel, {}, PlotlibValueError, 'compute.operation_name'),
        (3, kernel, {}, PlotlibValueError, 'compute.operation_name'),
        ('new', 'kernel', {}, PlotlibTypeError, 'compute.operation_kernel'),
        ('new', kernel, {'mode': 'replace'}, PlotlibValueError, 'compute.merge_mode'),
        ('new', kernel, {'units': '{z}'}, PlotlibValueError, 'compute.operation_units'),   # 不认识的占位符
        ('new', kernel, {'units': '{x}'}, PlotlibValueError, 'compute.operation_units'),   # 不需要 x 却写了 {x}
        ('new', kernel, {'units': 3}, PlotlibValueError, 'compute.operation_units'),
        ('new', kernel, {'label_param': 'how'}, PlotlibValueError, 'compute.operation_label'),  # 算子没有这个参数
        ('new', kernel, {'units': ('{y}', '{y}')}, PlotlibValueError, 'compute.operation_units'),  # 没写部分
        ('new', kernel, {'parts': ('a', 'b')}, PlotlibValueError, 'compute.operation_parts'),      # 模板只有一个
        ('new', kernel, {'units': ('{y}', '{y}'), 'parts': ('a',)}, PlotlibValueError, 'compute.operation_parts'),
        ('new', kernel, {'units': ('{y}',), 'parts': ('a',)}, PlotlibValueError, 'compute.operation_parts'),  # 至少两部分
        ('new', kernel, {'units': ('{y}', '{y}'), 'parts': ('a', 'a')}, PlotlibValueError, 'compute.operation_parts'),
        ('new', kernel, {'units': ('{y}', '{y}'), 'parts': ('a', ' ')}, PlotlibValueError, 'compute.operation_parts'),
        ('new', kernel, {'units': ('{y}', '{z}'), 'parts': ('a', 'b')}, PlotlibValueError, 'compute.operation_units'),
        ('new', lambda values, *, how=1: values, {'units': ('{y}', '{y}'), 'parts': ('a', 'b'), 'label_param': 'how'},
         PlotlibValueError, 'compute.operation_parts'),                             # 名字已由部分决定，不再接参数
    ]
    for name, func, kwargs, error, key in registrations:
        with raises_key(error, key):
            register_operation(name, func, **{'needs_x': False, 'mode': 'append', 'units': '{y}', **kwargs})
    assert 'new' not in operations()
    sel = select(eis_dataset, ZS_RE)
    calls = [   # (算子名, 参数, 错误类型, 键, 要核对的参数)
        ('nope', {}, PlotlibValueError, 'compute.operation_unknown', {'name': 'nope'}),
        ('per_x', {}, PlotlibValueError, 'compute.operation_x_missing', {'name': 'per_x'}),
        ('norm', {'x': 0}, PlotlibValueError, 'compute.operation_x_unused', {'name': 'norm'}),
        ('per_x', {'x': True}, PlotlibTypeError, 'compute.operation_x_type', {'value': True}),
        ('per_x', {'x': 5}, PlotlibValueError, 'compute.x_missing', {'sample': 0, 'channel': 5}),
        ('norm', {'power': 2}, PlotlibTypeError, 'compute.operation_params', {'name': 'norm'}),
        ('norm', {'units': ('a', 'b')}, PlotlibValueError, 'compute.units_count', {}),
    ]
    for name, kwargs, error, key, values in calls:
        with raises_key(error, key, **values):
            run_operation(sel, name, **kwargs)
    with raises_key(PlotlibValueError, 'compute.operation_no_channels', name='per_x'):
        run_operation(select(eis_dataset, 'Frequency(Hz)'), 'per_x', x=0)          # 只选了 x
    assert eis_dataset.data.shape == (3, 9)


def curve_dataset() -> DataSet:
    """两个样品，通道 0 是 x（0, 1, 3, 4，不等距），通道 1 是 y = x²，通道 2 是 -4, 2, 1, 1；样品 1 = 样品 0 × 2。"""
    ds = DataSet()
    base = np.array([[0, 0, -4], [1, 1, 2], [3, 9, 1], [4, 16, 1]], dtype=float)
    for k in range(2):
        values = base * [1, k + 1, k + 1]
        ds.expandata(DataSet().form_array(values, [f'C{k}'] * 3, ['x(s)', 'y(V)', 'z(V)'], k, repeat_times=3))
    return ds


def test_normalize_by_max_or_range():
    """归一化：'max' 除以绝对值最大，'minmax' 映射到 0~1，逐列；全零或常数列结果为 NaN；方式写错报错。"""
    ds = curve_dataset()
    out = run_operation(select(ds, 'y(V)', 'z(V)'), 'normalize')
    assert (out.units[3:5], out.names[3:5]) == (['norm(y(V))', 'norm(z(V))'], ['C0_normalize'] * 2)
    np.testing.assert_allclose(out.data[:, 3:5], [[0, -1], [1 / 16, 0.5], [9 / 16, 0.25], [1, 0.25]])
    np.testing.assert_allclose(out.data[:, 8:10], out.data[:, 3:5])                  # 样品 1 = 样品 0 × 2，归一化后相同
    ranged = run_operation(select(ds, 'z(V)'), 'normalize', method='minmax')
    np.testing.assert_allclose(ranged.data[:, 3], [0, 1, 5 / 6, 5 / 6])
    flat = np.array([[0.0, 3.0], [0.0, 3.0]])
    assert np.isnan(normalize(flat)[:, 0]).all() and np.isnan(normalize(flat, method='minmax')[:, 1]).all()
    np.testing.assert_allclose(normalize(np.array([[1.0], [nan], [-2.0]])), [[0.5], [nan], [-1]])   # NaN 不参与找最大
    np.testing.assert_allclose(normalize(np.array([[3j], [4.0]])), [[0.75j], [1]])                  # 复数按模
    for method in ('max', 'minmax'):                                                 # 全 NaN 的样品裁完是 0 行
        assert normalize(np.empty((0, 2)), method=method).shape == (0, 2)
    with raises_key(PlotlibValueError, 'compute.normalize_method', method='area'):
        normalize(flat, method='area')
    with raises_key(PlotlibTypeError, 'compute.normalize_complex'):
        normalize(np.array([[1j], [2.0]]), method='minmax')


def test_smooth_moving_average():
    """平滑：居中滑动平均，两端窗口缩短，行数不变；窗口里有 NaN 时那几行为 NaN；窗口要是不小于 3 的奇数。"""
    column = np.array([[1.0], [2.0], [4.0], [8.0], [16.0]])
    np.testing.assert_allclose(smooth(column, window=3), [[1.5], [7 / 3], [14 / 3], [28 / 3], [12]])
    np.testing.assert_allclose(smooth(column), [[7 / 3], [15 / 4], [31 / 5], [30 / 4], [28 / 3]])
    np.testing.assert_allclose(smooth(column, window=10**12 + 1), [[31 / 5]] * 5)   # 窗口比整列还长：每行都是全列平均，不按窗口补零
    holed = column.copy()
    holed[2] = nan
    np.testing.assert_allclose(smooth(holed, window=3), [[1.5], [nan], [nan], [nan], [12]])
    assert smooth(np.empty((0, 2))).shape == (0, 2)
    ds = curve_dataset()
    out = run_operation(select(ds, 'y(V)'), 'smooth', window=3)
    assert (out.units[3], out.names[3]) == ('y(V)', 'C0_smooth')
    np.testing.assert_allclose(out.data[:, 3], [0.5, 10 / 3, 26 / 3, 12.5])
    for window, error, key in ((4, PlotlibValueError, 'compute.smooth_window'),
                               (1, PlotlibValueError, 'compute.smooth_window'),
                               (3.0, PlotlibTypeError, 'compute.smooth_window_type'),
                               (True, PlotlibTypeError, 'compute.smooth_window_type')):
        with raises_key(error, key, value=window):
            smooth(column, window=window)  # type: ignore[arg-type]


def test_zero_subtracts_reference():
    """起点归零：逐列减去首个有效值、最小值、最大值或平均值，行数不变，NaN 不参与找参考值、结果里原样保留；
    全 NaN 的列结果全为 NaN 且不发警告；复数只收 'first'、'mean'；参考值写错报错。"""
    col_0 = np.array([[nan], [2.0], [1.0], [6.0]])
    col_1 = np.array([[2.0], [1.0], [3.0], [4.0]])
    col_nan = np.array([[nan], [nan], [nan], [nan]])
    col_complex = np.array([[1.0+1.0j], [2.0+2.0j], [3.0+3.0j], [4.0+4.0j]])
    values = np.hstack([col_0, col_1])          # 4 行 2 列
    cases = [   # (参考值, 期望结果)：第 0 列首值 2、最小 1、最大 6、平均 3；第 1 列 2、1、4、2.5
        ('first', [[nan, 0.0], [0.0, -1.0], [-1.0, 1.0], [4.0, 2.0]]),
        ('min', [[nan, 1.0], [1.0, 0.0], [0.0, 2.0], [5.0, 3.0]]),
        ('max', [[nan, -2.0], [-4.0, -3.0], [-5.0, -1.0], [0.0, 0.0]]),
        ('mean', [[nan, -0.5], [-1.0, -1.5], [-2.0, 0.5], [3.0, 1.5]]),
    ]
    for at, expected in cases:
        np.testing.assert_allclose(zero(values, at=at), expected, err_msg=at)
        assert zero(np.empty((0, 2)), at=at).shape == (0, 2)
        with warnings.catch_warnings():
            warnings.simplefilter('error')                                           # 只报库的错误，不先发警告
            np.testing.assert_allclose(zero(col_nan, at=at), col_nan, err_msg=at)
    np.testing.assert_allclose(zero(values), cases[0][1])                            # 默认 'first'
    with warnings.catch_warnings():
        warnings.simplefilter('error')                                               # 无穷大相减得 NaN，不发警告
        np.testing.assert_allclose(zero(np.array([[inf], [1.0]])), [[nan], [-inf]])

    # 复数：首值、平均值照常平移；最小、最大没有公认的大小顺序，报错
    np.testing.assert_allclose(zero(col_complex, at='first'), [[0], [1 + 1j], [2 + 2j], [3 + 3j]])
    np.testing.assert_allclose(zero(col_complex, at='mean'), [[-1.5 - 1.5j], [-0.5 - 0.5j], [0.5 + 0.5j], [1.5 + 1.5j]])
    for at in ('min', 'max'):
        with raises_key(PlotlibTypeError, 'compute.zero_complex', at=at):
            zero(col_complex, at=at)
    with raises_key(PlotlibValueError, 'compute.zero_at', at='last'):
        zero(values, at='last')

    # 经过登记表：标题不变，名字接登记名；样品 1 = 样品 0 × 2
    out = run_operation(select(curve_dataset(), 'y(V)'), 'zero', at='mean')
    assert (out.units[3], out.names[3]) == ('y(V)', 'C0_zero')
    np.testing.assert_allclose(out.data[:, 3], [-6.5, -5.5, 2.5, 9.5])                # y = 0, 1, 9, 16，平均 6.5
    np.testing.assert_allclose(out.data[:, 7], [-13, -11, 5, 19])


def test_scale_multiplies_then_adds():
    """缩放平移：y · factor + offset，逐格算，NaN 原样保留、复数照算；factor、offset 要是有限实数，
    不是数（含 bool、复数）报类型错误，无穷大或 NaN 报取值错误。"""
    values = np.array([[1.0, nan], [2.0, 3.0]])
    cases = [   # (factor, offset, 期望结果)
        (1000, 0, [[1000, nan], [2000, 3000]]),                     # 换单位：A → mA
        (1, -5, [[-4, nan], [-3, -2]]),                             # 整体平移
        (-1, 0.5, [[-0.5, nan], [-1.5, -2.5]]),                     # 翻转再平移：先乘后加
        (np.float64(2), np.int64(1), [[3, nan], [5, 7]]),           # NumPy 的数也收
    ]
    for factor, offset, expected in cases:
        np.testing.assert_allclose(scale(values, factor=factor, offset=offset), expected, err_msg=str(factor))
    np.testing.assert_allclose(scale(values), values)                                 # 默认不变
    np.testing.assert_allclose(scale(np.array([[1j]]), factor=2, offset=1), [[1 + 2j]])
    assert scale(np.empty((0, 2)), factor=2).shape == (0, 2)
    for name, value, error, key in (
            ('factor', True, PlotlibTypeError, 'compute.scale_type'),
            ('offset', '1', PlotlibTypeError, 'compute.scale_type'),
            ('factor', 1j, PlotlibTypeError, 'compute.scale_type'),
            ('factor', inf, PlotlibValueError, 'compute.scale_finite'),
            ('offset', nan, PlotlibValueError, 'compute.scale_finite'),
            ('factor', 10 ** 400, PlotlibValueError, 'compute.scale_finite')):       # 超出浮点范围的整数
        with raises_key(error, key, name=name):
            scale(values, **{name: value})  # type: ignore[arg-type]

    # 经过登记表：调用时写的标题优先（换单位时就这样改标题）
    out = run_operation(select(curve_dataset(), 'y(V)'), 'scale', factor=1000, units='y(mV)')
    assert (out.units[3], out.names[3]) == ('y(mV)', 'C0_scale')
    np.testing.assert_allclose(out.data[:, 3], [0, 1000, 9000, 16000])


def test_integrate_cumulative_trapezoid():
    """累积积分：梯形法对 x 累计，第一行是 0，行数不变；x 可以不等距、可以来回（如电滞回线）；
    某行的 y 或 x 是 NaN 时，从这一行起结果都是 NaN；x 要是一维、长度等于行数。"""
    ds = curve_dataset()
    out = run_operation(select(ds, 'y(V)'), 'integrate', x=0)
    assert (out.units[3], out.names[3]) == ('∫(y(V))d(x(s))', 'C0_integrate')
    np.testing.assert_allclose(out.data[:, 3], [0, 0.5, 10.5, 23])                     # 梯形 0.5、10、12.5 依次累加
    np.testing.assert_allclose(out.data[:, 7], [0, 1, 21, 46])
    cases = [   # (y 的一列, x, 期望结果)
        ([0.0, 1.0, 1.0], [0.0, 1.0, 0.0], [0, 0.5, -0.5]),                         # x 折返：往回走的一段为负
        ([1.0, nan, 1.0, 1.0], [0.0, 1.0, 2.0, 3.0], [0, nan, nan, nan]),           # y 缺值
        ([1.0, 1.0, 1.0], [0.0, nan, 2.0], [0, nan, nan]),                          # x 缺值
        ([nan, 2.0, 3.0], [0.0, 1.0, 2.0], [nan, nan, nan]),                        # 第 0 行就缺值
        ([1.0, 2.0, 3.0], [nan, 1.0, 2.0], [nan, nan, nan]),
        ([2.0], [5.0], [0]),
        ([nan], [5.0], [nan]),
    ]
    for y, x, expected in cases:
        np.testing.assert_allclose(integrate(np.array(y)[:, None], x=np.array(x)), np.array(expected)[:, None],
                                   err_msg=str(y))
    np.testing.assert_allclose(integrate(np.array([[1j], [1j]]), x=np.array([0.0, 2.0])), [[0], [2j]])
    assert integrate(np.empty((0, 2)), x=np.empty(0)).shape == (0, 2)


def noisy_spectrum() -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """弯曲基线 0.05x² - 0.3x + 2 上叠两个窄峰（x=3 处高 3、x=7 处高 2）和固定种子的小噪声（σ=0.02），201 个点。

    返回 ``(x, y, 真实基线)``。基线算法都假设数据有噪声：完全没有噪声时 arPLS 会退化。
    """
    x = np.linspace(0, 10, 201)
    truth = 0.05 * x ** 2 - 0.3 * x + 2
    peaks = 3 * np.exp(-((x - 3) / 0.15) ** 2) + 2 * np.exp(-((x - 7) / 0.2) ** 2)
    return x, truth + peaks + np.random.default_rng(1).normal(0, 0.02, x.size), truth


def test_baseline_algorithms_find_curved_baseline():
    """基线扣除：迭代多项式、SNIP、arPLS 在弯曲基线上找回基线（误差在噪声量级），峰高基本不变；端点直线对直线基线精确；
    逐列各算各的；NaN 行不参与拟合、结果为 NaN；有效点太少的列给 NaN 且不发警告。"""
    x, y, truth = noisy_spectrum()
    cases = [   # (算法, 参数, 基线误差上限)
        ('modpoly', {'degree': 2}, 0.06),
        ('snip', {'half_window': 20}, 0.07),
        ('arpls', {'lam': 1e3}, 0.03),          # 点数少（201 个），平滑度要比默认的 1e5 小
    ]
    for algorithm, params, tolerance in cases:
        found = baseline(np.column_stack([y, 2 * y]), x=x, algorithm=algorithm, **params)
        assert np.abs(found[:, 0] - truth).max() < tolerance, algorithm
        np.testing.assert_allclose(found[:, 1], 2 * found[:, 0], rtol=1e-6, err_msg=algorithm)   # 逐列各算各的
        np.testing.assert_allclose((y - found[:, 0])[[60, 140]], [3, 2], atol=0.1, err_msg=algorithm)  # 峰高

    # SNIP 窗口从大到小削：峰肩不留尖刺（从小到大会削成 [1, 5, 1, 5, 1]）
    np.testing.assert_allclose(baseline([1.0, 5.0, 10.0, 5.0, 1.0], x=np.arange(5.0), algorithm='snip', half_window=5),
                               [1, 1, 1, 1, 1])

    # 数量级极大、极小时照样算（先按最大绝对值缩放、算完还原），结果和原量级的成比例，不发警告
    for algorithm, params, _ in [*cases, ('linear', {'points': 3}, None)]:
        found = baseline(y, x=x, algorithm=algorithm, **params)
        for factor in (1e200, 1e-200):
            with warnings.catch_warnings():
                warnings.simplefilter('error')
                scaled = baseline(y * factor, x=x, algorithm=algorithm, **params)
            np.testing.assert_allclose(scaled / factor, found, rtol=1e-6, err_msg=f'{algorithm} {factor}')

    # 端点直线：开头、末尾各 2 个点的平均连成直线，直线基线上的单个尖峰完整留下
    line_x = np.arange(11.0)
    spiked = 2 * line_x + 1
    spiked[5] += 10
    np.testing.assert_allclose(baseline(spiked, x=line_x, algorithm='linear', points=2), 2 * line_x + 1)

    # NaN 行（y 或 x 缺值）不参与拟合，那一行为 NaN；有效点不够的列整列 NaN，不发警告
    holed_y, holed_x = y.copy(), x.copy()
    holed_y[10], holed_x[20] = nan, nan
    for algorithm, params, tolerance in cases:
        found = baseline(holed_y, x=holed_x, algorithm=algorithm, **params)
        assert np.isnan(found[[10, 20]]).all() and np.isfinite(np.delete(found, [10, 20])).all(), algorithm
        assert np.abs(np.delete(found - truth, [10, 20])).max() < tolerance, algorithm
    few = np.array([[1.0, nan], [2.0, nan]])
    for count in (15, 16, 23, 100):                             # 点很少、平滑度极大：就是一条直线，不能算出 NaN
        x = np.arange(float(count))
        np.testing.assert_allclose(baseline(1 + 0.1 * x, x=x, algorithm='arpls', lam=1e20), 1 + 0.1 * x, atol=1e-3)
    for count, lam in ((7468, 5e12), (100_000, 1e16)):          # 点很多、平滑度很大时，方程组不能算到失真
        x = np.linspace(0, 100, count)
        y = 5 + 0.05 * x + 2 * np.exp(-np.square(x - 50) / 2) + 0.02 * np.random.default_rng(0).standard_normal(count)
        found = baseline(y, x=x, algorithm='arpls', lam=lam)
        assert np.abs(found - 5 - 0.05 * x).max() < 0.05, count
    for algorithm in ('linear', 'modpoly', 'snip', 'arpls'):
        with warnings.catch_warnings():
            warnings.simplefilter('error')
            found = baseline(few, x=np.array([0.0, 1.0]), algorithm=algorithm, points=2, degree=2)
        assert np.isnan(found).all(), algorithm
    assert baseline(np.empty((0, 2)), x=np.empty(0)).shape == (0, 2)


def test_baseline_operation_gives_corrected_and_baseline():
    """登记的基线扣除：每个输入列出「扣除后」「基线」两列（交错排），名字是样品名_corrected、样品名_baseline；
    参数和算法写错、复数、x 形状不对都报错（只查所选算法用到的参数）。"""
    out = run_operation(select(curve_dataset(), 'y(V)'), 'baseline', x=0, algorithm='linear', points=1)
    assert (out.units[3:5], out.names[3:5]) == (['y(V)', 'baseline(y(V))'], ['C0_corrected', 'C0_baseline'])
    np.testing.assert_allclose(out.data[:, 3:5], [[0, 0], [-3, 4], [-3, 12], [0, 16]])   # 直线 (0,0)→(4,16)
    np.testing.assert_allclose(out.data[:, 8:10], [[0, 0], [-6, 8], [-6, 24], [0, 32]])  # 样品 1：原 3 列 + 结果 2 列
    empty = curve_dataset()                                                          # 样品 1 全是 NaN：裁完 0 行，照常归并
    empty.data[:, 3:] = nan
    hollow = run_operation(select(empty, 'y(V)'), 'baseline', x=0, algorithm='linear', points=1)
    assert np.isnan(hollow.data[:, 8:10]).all() and hollow.names[8:10] == ['C1_corrected', 'C1_baseline']
    values, x = np.ones((4, 1)), np.arange(4.0)
    calls = [   # (参数, 错误类型, 键)
        ({'algorithm': 'als'}, PlotlibValueError, 'compute.baseline_algorithm'),
        ({'algorithm': 'linear', 'points': 0}, PlotlibValueError, 'compute.baseline_points'),
        ({'algorithm': 'linear', 'points': 1.5}, PlotlibTypeError, 'compute.baseline_points'),
        ({'algorithm': 'modpoly', 'degree': -1}, PlotlibValueError, 'compute.baseline_degree'),
        ({'algorithm': 'modpoly', 'degree': True}, PlotlibTypeError, 'compute.baseline_degree'),
        ({'algorithm': 'snip', 'half_window': 0}, PlotlibValueError, 'compute.baseline_half_window'),
        ({'algorithm': 'arpls', 'lam': 0}, PlotlibValueError, 'compute.baseline_lam'),
        ({'algorithm': 'arpls', 'lam': inf}, PlotlibValueError, 'compute.baseline_lam'),
        ({'algorithm': 'arpls', 'lam': '1e5'}, PlotlibTypeError, 'compute.baseline_lam'),
        ({'algorithm': 'arpls', 'lam': 10 ** 400}, PlotlibValueError, 'compute.baseline_lam'),
    ]
    for kwargs, error, key in calls:
        with raises_key(error, key):
            baseline(values, x=x, **kwargs)
    baseline(values, x=x, algorithm='snip', points=0, lam=-1)               # 别的算法的参数不查
    with raises_key(PlotlibTypeError, 'compute.baseline_complex', algorithm='modpoly'):
        baseline(np.ones((4, 1)) * 1j, x=x)


def tones(x: np.ndarray, frequencies=(1, 20, 200), amplitudes=(1, 0.5, 0.25)) -> list[np.ndarray]:
    """几个正弦分开返回（默认 1 Hz 幅值 1、20 Hz 幅值 0.5、200 Hz 幅值 0.25），x 是秒。"""
    return [amplitude * np.sin(2 * np.pi * frequency * x) for frequency, amplitude in zip(frequencies, amplitudes)]


def test_butterworth_keeps_chosen_band():
    """滤波：零相位巴特沃斯，截止频率按 x 的单位换算（x 是秒时为 Hz）。低通、高通、带通各留下对应的正弦，
    逐点吻合（没有相位偏移，两端也不留过渡）；默认 4 阶，阶数低时留下的多；逐列各算各的，一维当一列；
    复数的实部、虚部分开滤。"""
    t = np.linspace(0, 2, 2001)                         # 1 ms 一个点；首尾都在三个正弦的零点上，两端可逐点比较
    parts = tones(t)
    y = sum(parts)
    cases = [   # (kind, 截止频率, 留下的分量)
        ('lowpass', 5, 0),
        ('highpass', 60, 2),
        ('bandpass', (5, 60), 1),
    ]
    for kind, cutoff, kept in cases:
        found = butterworth(np.column_stack([y, 2 * y]), x=t, kind=kind, cutoff=cutoff)
        np.testing.assert_allclose(found[:, 0], parts[kept], atol=2e-4, err_msg=kind)
        np.testing.assert_allclose(found[:, 1], 2 * found[:, 0], rtol=1e-9, atol=1e-12, err_msg=kind)
        ms = butterworth(y, x=t * 1000, kind=kind, cutoff=np.asarray(cutoff) / 1000)    # x 换成毫秒，频率按 1/ms
        assert ms.ndim == 1, kind
        np.testing.assert_allclose(ms, found[:, 0], atol=1e-9, err_msg=kind)
    assert np.abs(butterworth(y, x=t, cutoff=5, order=1) - parts[0]).max() > 0.01   # 1 阶：20 Hz 还剩不少
    both = butterworth(y + 2j * y, x=t, cutoff=5)
    np.testing.assert_allclose(both, (1 + 2j) * butterworth(y, x=t, cutoff=5), atol=1e-12)


def test_butterworth_handles_uneven_x():
    """滤波的 x：不等距时插值到等距网格、算完插回原来的 x，结果和等距时吻合；x 递减时结果按行对应；
    x 或 y 不是有限值的行跳过、结果为 NaN；有效点不到 2 个的列整列 NaN，不发警告；x 的跨度接近浮点上限也照算；
    0 行照常；x 要严格单调。"""
    rng = np.random.default_rng(0)
    jitter = np.linspace(0, 2, 2001)
    jitter[1:-1] += rng.uniform(-0.3e-3, 0.3e-3, 1999)                          # 每个点前后抖动 0.3 ms
    two_rates = np.concatenate([np.linspace(0, 1, 1001), np.linspace(1.0005, 2, 2000)])  # 后一半采样快一倍
    for name, x in (('jitter', jitter), ('two rates', two_rates)):
        slow, fast = tones(x, (1, 20), (1, 0.5))
        y = slow + fast
        # 来回两次线性插值的误差约为 20 Hz 幅值的 0.4%；不插值、当等距滤时相位差约 0.019，区分得开
        np.testing.assert_allclose(butterworth(y, x=x, cutoff=5), slow, atol=5e-3, err_msg=name)
        np.testing.assert_allclose(butterworth(y, x=x, kind='highpass', cutoff=5), fast, atol=5e-3, err_msg=name)
        np.testing.assert_allclose(butterworth(y[::-1], x=x[::-1], cutoff=5), butterworth(y, x=x, cutoff=5)[::-1],
                                   atol=1e-9, err_msg=name)                    # x 递减
    t = np.linspace(0, 2, 2001)
    slow, fast = tones(t, (1, 20), (1, 0.5))
    holed_y, holed_x = slow + fast, t.copy()
    holed_y[500], holed_y[700], holed_x[900] = nan, inf, nan
    with warnings.catch_warnings():
        warnings.simplefilter('error')
        found = butterworth(holed_y, x=holed_x, cutoff=5)
        few = butterworth(np.array([[1.0, nan], [2.0, 5.0], [3.0, nan]]), x=np.arange(3.0), cutoff=0.1)
        lost = butterworth(np.ones((3, 1)), x=np.array([nan, 1.0, nan]), cutoff=0.1)
        huge = butterworth(np.array([1.0, 2.0, 3.0]), x=np.array([-1e308, 0.0, 1e308]), cutoff=1e-309)
    assert np.isfinite(huge).all()                                              # 跨度接近浮点上限，间隔仍算得出
    assert np.isnan(found[[500, 700, 900]]).all()
    np.testing.assert_allclose(np.delete(found, [500, 700, 900]), np.delete(slow, [500, 700, 900]), atol=2e-3)
    assert np.isfinite(few[:, 0]).all() and np.isnan(few[:, 1]).all()
    assert np.isnan(lost).all()
    assert butterworth(np.empty((0, 2)), x=np.empty(0), cutoff=1).shape == (0, 2)
    for bad in ([0.0, 1.0, 1.0, 2.0], [0.0, 1.0, 0.5, 2.0], [0.0, 1.0, nan, 0.5, 2.0]):   # 重复、来回、隔着 NaN 来回
        with raises_key(PlotlibValueError, 'compute.filter_x_monotonic'):
            butterworth(np.ones(len(bad)), x=np.array(bad), cutoff=0.1)


def test_uniform_grid_resamples_only_uneven_x():
    """uniform_grid：只用 x、y 都有限的行，rows 是它们在输入里的行号；等距时原样给出、不插值；
    不等距（包括 y 中间缺测留下的空洞）时线性插值到同样点数的等距网格，首末点对齐、行序不变，x 递减照样；
    'index' 按行序号；有效点不到 3 个（只有一个间隔）时不插值，两个点跨度接近浮点上限也不溢出；
    y 不是一维、是复数，x 形状不对、不单调都报错。"""
    x = np.linspace(0, 2, 11)
    y = x ** 2
    kept = uniform_grid(y, x)
    assert kept.resampled is False
    for got, expected in ((kept.x, x), (kept.y, y), (kept.rows, np.arange(11))):
        np.testing.assert_array_equal(got, expected)
    holed = y.copy()
    holed[4] = nan                                              # y 缺一行：剩下的 x 隔着空洞不再等距
    hole = uniform_grid(holed, x)
    assert hole.resampled is True
    np.testing.assert_array_equal(hole.rows, [0, 1, 2, 3, 5, 6, 7, 8, 9, 10])
    np.testing.assert_allclose(np.diff(hole.x), 2 / 9)
    assert (hole.x[0], hole.x[-1]) == (0.0, 2.0)
    np.testing.assert_allclose(hole.y, np.interp(hole.x, np.delete(x, 4), np.delete(y, 4)))
    uneven = np.array([0.0, 0.1, 0.2, 0.3, 1.0, 2.0, 4.0])
    forward, backward = uniform_grid(uneven ** 2, uneven), uniform_grid(uneven[::-1] ** 2, uneven[::-1])
    np.testing.assert_allclose(forward.x, np.linspace(0, 4, 7))
    np.testing.assert_allclose(backward.x, forward.x[::-1])
    np.testing.assert_allclose(backward.y, forward.y[::-1])
    np.testing.assert_array_equal(backward.rows, np.arange(7))
    by_row = uniform_grid(holed, 'index')
    assert by_row.resampled is True and by_row.x[0] == 0 and by_row.x[-1] == 10      # 序号隔着空洞也不等距
    assert uniform_grid(y, 'index').resampled is False
    few = uniform_grid([1.0, nan, 2.0], [0.0, 1.0, inf])
    assert few.resampled is False and few.rows.tolist() == [0] and few.y.tolist() == [1.0]
    with warnings.catch_warnings():                                  # 两个点只有一个间隔：总是等距，跨度再大也不溢出
        warnings.simplefilter('error')
        pair = uniform_grid([1.0, 2.0], [-1e308, 1e308])
    assert pair.resampled is False and pair.x.tolist() == [-1e308, 1e308] and pair.y.tolist() == [1.0, 2.0]
    with raises_key(PlotlibValueError, 'compute.uniform_grid_x_monotonic'):
        uniform_grid([1.0, 2.0, 3.0, 4.0], [0.0, 1.0, nan, 0.5])                     # 隔着无效值来回
    with raises_key(PlotlibValueError, 'compute.uniform_grid_values'):
        uniform_grid([[1.0, 2.0]], [0.0])
    with raises_key(PlotlibTypeError, 'compute.uniform_grid_complex'):
        uniform_grid([1j, 2.0], [0.0, 1.0])
    with raises_key(PlotlibValueError, 'compute.x_shape'):
        uniform_grid([1.0, 2.0], [0.0])


def test_baseline_handles_uneven_x():
    """snip、arpls 遇到不等距 x（或 y 中间缺测）时，在 uniform_grid 的等距网格上算基线、再插回原来的 x：
    结果和手动先网格、后插回的相同；前密后疏的采样上，密集区的宽峰也按同样的 x 宽度削掉、找回真实基线
    （当成等距时 snip 的误差约 0.16、arpls 约 2.3）；x 递减时按行对应；缺测行仍为 NaN；
    snip、arpls 要 x 严格单调，linear、modpoly 照旧不要求。"""
    x = np.concatenate([np.linspace(0, 4, 241, endpoint=False), np.linspace(4, 10, 61)])   # 前密后疏
    truth = 0.05 * x ** 2 - 0.3 * x + 2
    peaks = 3 * np.exp(-((x - 2) / 0.3) ** 2) + 2 * np.exp(-((x - 7) / 0.4) ** 2)     # 宽峰在密集区
    y = truth + peaks + np.random.default_rng(1).normal(0, 0.02, x.size)
    cases: list[tuple[str, dict[str, Any], float]] = [('snip', {'half_window': 20}, 0.08),
                                                      ('arpls', {'lam': 1e4}, 0.03)]
    for algorithm, params, tolerance in cases:
        found = baseline(y, x=x, algorithm=algorithm, **params)
        grid = uniform_grid(y, x)
        by_hand = np.interp(x, grid.x, baseline(grid.y, x=grid.x, algorithm=algorithm, **params))
        np.testing.assert_allclose(found, by_hand, rtol=1e-9, err_msg=algorithm)    # 只差量级缩放的舍入
        assert np.abs(found - truth).max() < tolerance, algorithm
        np.testing.assert_allclose(baseline(y[::-1], x=x[::-1], algorithm=algorithm, **params), found[::-1],
                                   atol=1e-9, err_msg=algorithm)
        holed = y.copy()
        holed[100] = nan
        found = baseline(holed, x=x, algorithm=algorithm, **params)
        assert np.isnan(found[100]) and np.isfinite(np.delete(found, 100)).all(), algorithm
    back_and_forth = np.array([0.0, 1.0, 2.0, 1.5, 3.0, 4.0])
    for algorithm in ('snip', 'arpls'):
        with raises_key(PlotlibValueError, 'compute.baseline_x_monotonic', algorithm=algorithm):
            baseline(np.ones(6), x=back_and_forth, algorithm=algorithm)
    for algorithm in ('linear', 'modpoly'):
        assert baseline(np.arange(6.0), x=back_and_forth, algorithm=algorithm, points=2).shape == (6,)


def test_resampled_channels_lists_inputs_on_uneven_x(registry):
    """resampled_channels：需要等距的计算（filter、onset，baseline 的 snip、arpls，登记时声明的）列出
    会插值到等距网格的（样品, 通道）；x 不等距或 y 中间缺测都算；x='index' 时只看缺测；
    不需要等距的计算、等距的输入得空；选区里的 x 通道不算；写错和 run_operation 一样报错。"""
    t = np.linspace(0, 1, 50)
    uneven = np.concatenate([np.linspace(0, 0.5, 40, endpoint=False), np.linspace(0.5, 1, 10)])
    ds = DataSet()
    for k, x in enumerate((t, uneven)):
        y, z = np.sin(6 * x), np.cos(6 * x)
        if k == 0:
            z[20] = nan                                          # 等距样品里只有 z 有空洞
        ds.expandata(DataSet().form_array(np.column_stack([x, y, z]), [f'S{k}'] * 3, ['t(s)', 'y(V)', 'z(V)'], k,
                                          repeat_times=3))
    sel = select(ds, 'y(V)', 'z(V)')
    uneven_inputs = ((0, 2), (1, 1), (1, 2))
    assert resampled_channels(sel, 'filter', x=0, cutoff=5) == uneven_inputs
    assert resampled_channels(sel, 'onset', x=0) == uneven_inputs
    for algorithm in ('snip', 'arpls'):
        assert resampled_channels(sel, 'baseline', x=0, algorithm=algorithm) == uneven_inputs, algorithm
    for algorithm in ('linear', 'modpoly'):
        assert resampled_channels(sel, 'baseline', x=0, algorithm=algorithm) == (), algorithm
    assert resampled_channels(sel, 'baseline', x=0) == ()                                # 默认 modpoly
    assert resampled_channels(sel, 'filter', x='index', cutoff=0.1) == ((0, 2),)
    assert resampled_channels(sel, 'normalize') == ()
    assert resampled_channels(select(ds, 't(s)', 'y(V)'), 'filter', x=0, cutoff=5) == ((1, 1),)
    assert operations()['filter'].needs_uniform is True and operations()['derivative'].needs_uniform is False
    register_operation('gridded', lambda values, *, x, strict=True: values, needs_x=True, mode='append',
                       units='{y}', needs_uniform=lambda params: params.get('strict', True))
    assert resampled_channels(sel, 'gridded', x=0) == uneven_inputs
    assert resampled_channels(sel, 'gridded', x=0, strict=False) == ()
    with raises_key(PlotlibTypeError, 'compute.operation_uniform', name='odd'):
        register_operation('odd', lambda values: values, needs_x=False, mode='append', units='{y}',
                           needs_uniform='yes')  # type: ignore[arg-type]
    with raises_key(PlotlibValueError, 'compute.operation_x_missing', name='filter'):
        resampled_channels(sel, 'filter', cutoff=5)
    for bad_x in ([0.0, 2.0, 1.0, 3.0], [1.0, 1.0, 1.0, 1.0]):              # 来回、常数：和 uniform_grid 一样报错
        wobbly = DataSet().form_array(np.column_stack([bad_x, np.arange(4.0)]), ['W'] * 2, ['t(s)', 'y(V)'], 0, 2)
        with raises_key(PlotlibValueError, 'compute.uniform_grid_x_monotonic'):
            resampled_channels(select(wobbly, 'y(V)'), 'filter', x=0, cutoff=0.1)
    assert resampled_channels(select(wobbly, 'y(V)'), 'derivative', x=0) == ()     # 不需要等距的不查
    with raises_key(PlotlibValueError, 'compute.operation_unknown'):
        resampled_channels(sel, 'nope')


def lineage_dataset() -> DataSet:
    """两个样品，通道 0 是 x、1 和 2 是信号，先选成子数据集：father_idx 是子数据集里的位置，initial_idx 指回最初的列。"""
    t = np.linspace(0, 1, 41)
    whole = DataSet()
    for sample in range(2):
        step = (t >= 0.3 + 0.2 * sample) + 0.0
        whole.expandata(DataSet().form_array(np.column_stack([t, t, step, 2 * step]), [f'S{sample}'] * 4,
                                             ['extra', 't(s)', 'y(V)', 'z(V)'], sample, repeat_times=4))
    return select(whole, 't(s)', 'y(V)', 'z(V)').to_dataset()


def test_computed_columns_trace_their_source_column(registry):
    """计算生成的列，father_idx 指向它所用的源列在父数据集里的位置，initial_idx 顺着指回最初的列：
    追加、分部分、提取都按「输入通道 × 部分」逐列对应，公式逐通道套用时对应套用的通道；
    对应不上（结果列数不同、普通公式、直接调用 merge）时 father_idx、initial_idx 都是 -1，表示没有单一来源；
    复制的原通道照旧。"""
    source = lineage_dataset()
    pos = source.column_positions

    def traced(out, sample):
        own = [i for i, owner in enumerate(out.sample_idx) if owner == sample]
        return [out.father_idx[i] for i in own], [out.initial_idx[i] for i in own]

    sel = select(source, 'y(V)', 'z(V)')
    y0, z0, y1, z1 = pos[(0, 1)], pos[(0, 2)], pos[(1, 1)], pos[(1, 2)]
    appended = run_operation(sel, 'derivative', x=0)                 # 追加：原通道 3 个，再接两列结果
    assert traced(appended, 1) == ([pos[(1, 0)], y1, z1, y1, z1],
                                   [source.initial_idx[i] for i in (pos[(1, 0)], y1, z1, y1, z1)])
    parts = run_operation(sel, 'baseline', x=0)                      # 每个通道两部分
    assert traced(parts, 0)[0] == [pos[(0, 0)], y0, z0, y0, y0, z0, z0]
    onset_out = run_operation(sel, 'onset', x=0)                     # 提取：每个通道 index、x、y 三列
    assert traced(onset_out, 1)[0] == [y1] * 3 + [z1] * 3
    assert traced(run_operation(sel, 'reduce', how='max'), 0)[0] == [y0, z0]
    each = run_formula(source, 'y * 2', each=[2, 1])                 # 逐通道套用：按 each 的顺序
    assert traced(each, 0)[0][-2:] == [z0, y0]
    rows = run_formula(source, [('a', 'y + 1'), ('b', 'y - 1')], outputs=['a', 'b'], each=[1])
    assert traced(rows, 0)[0][-2:] == [y0, y0]
    plain = run_formula(source, 'c1 + c2')                           # 用了两个通道：对应不上，标 -1
    assert traced(plain, 1) == ([pos[(1, 0)], y1, z1, -1],
                                [source.initial_idx[i] for i in (pos[(1, 0)], y1, z1)] + [-1])
    by_hand = merge(sel, {view.id: view.values[:, :1] for view in sample_views(sel)}, units='u', mode='extract')
    assert (by_hand.father_idx, by_hand.initial_idx) == ([-1, -1], [-1, -1])
    register_operation('pair', lambda values: values.sum(axis=1, keepdims=True), needs_x=False, mode='extract',
                       units='sum')
    summed = run_operation(sel, 'pair')                              # 两列合成一列：对应不上
    assert (summed.father_idx, summed.initial_idx) == ([-1, -1], [-1, -1])


def test_points_reads_point_results_back_to_source(registry):
    """points：按（样品, 源通道）取出点结果的行号、x、y，并核对确实是源数据那一行的值（x 可以是某一列或行序号）；
    多点结果是多行，NaN 行表示没有点，未检出得空数组；源数据集不对、数据被改过、列不是三个一组都报错。"""
    source = lineage_dataset()
    sel = select(source, 'y(V)', 'z(V)')
    found = points(run_operation(sel, 'onset', x=0, algorithm='threshold'), source)
    assert list(found) == [(0, 1), (0, 2), (1, 1), (1, 2)]
    t = source.data[:, source.column_positions[(0, 0)]]
    for (sample, channel), point in found.items():
        column = source.data[:, source.column_positions[(sample, channel)]]
        assert (point.sample, point.channel) == (sample, channel)
        assert point.rows.dtype.kind == 'i' and point.rows.size == 1
        row = int(point.rows[0])
        assert point.x[0] == t[row] and point.y[0] == column[row], (sample, channel)
        assert abs(point.x[0] - (0.3 + 0.2 * sample)) <= 0.03, (sample, channel)
    by_row = points(run_operation(sel, 'onset', x='index', algorithm='threshold'), source)
    assert all(point.x[0] == point.rows[0] for point in by_row.values())

    def extremes(values, *, x):                                      # 每列两个点：最大、最小（模拟寻峰）
        out = np.full((2, values.shape[1] * 3), np.nan)
        for column in range(values.shape[1]):
            for k, row in enumerate((np.nanargmax(values[:, column]), np.nanargmin(values[:, column]))):
                out[k, 3 * column:3 * column + 3] = (row, x[row], values[row, column])
        return out
    register_operation('extremes', extremes, needs_x=True, mode='extract', units=('index', '{x}', '{y}'),
                       parts=('index', 'x', 'y'))
    two = points(run_operation(sel, 'extremes', x=0), source)
    assert two[(1, 2)].rows.tolist() == [int(np.argmax(source.data[:, source.column_positions[(1, 2)]])), 0]
    flat = lineage_dataset()
    flat.data[:, flat.column_positions[(0, 1)]] = 1.0                 # 常数：起始点未检出
    empty = points(run_operation(select(flat, 'y(V)'), 'onset', x=0), flat)[(0, 1)]
    assert empty.rows.size == empty.x.size == empty.y.size == 0
    other = lineage_dataset()
    other.data[:, other.column_positions[(1, 1)]] += 0.5              # 数据改过：y 对不上
    with raises_key(PlotlibValueError, 'compute.points_mismatch', sample=1, channel=1):
        points(run_operation(sel, 'onset', x=0, algorithm='threshold'), other)
    with raises_key(PlotlibValueError, 'compute.points_layout'):
        points(run_operation(sel, 'reduce', how='max'), source)       # 每个源通道只有一列，不是点结果
    with raises_key(PlotlibValueError, 'compute.points_source'):
        points(run_formula(source, 'c1 + c2'), source)                # 来源对不上


def gap_dataset() -> DataSet:
    """样品 0 有 8 行、样品 1 有 5 行（拼接后补 3 行 NaN）；通道 0 是 t，1～3 是 y、z、w。

    样品 0：y 开头、末尾各一个 NaN，中间第 3、4 行缺测；w 中间第 5 行缺测；t、z 完整。
    样品 1：t 中间第 2 行缺测；y 第 3 行是无穷大（不算缺测）；z 整列 NaN（不报）。
    """
    whole = DataSet()
    t0, y0, z0, w0 = np.arange(8.0), np.arange(8.0) ** 2, np.ones(8), np.arange(8.0)
    y0[[0, 3, 4, 7]] = nan
    w0[5] = nan
    t1, y1, z1, w1 = np.arange(5.0), np.arange(5.0), np.full(5, nan), np.arange(5.0)
    t1[2], y1[3] = nan, inf
    for sample, columns in enumerate(((t0, y0, z0, w0), (t1, y1, z1, w1))):
        whole.expandata(DataSet().form_array(np.column_stack(columns), [f'S{sample}'] * 4,
                                             ['t(s)', 'y(V)', 'z(V)', 'w(V)'], sample, repeat_times=4))
    return whole


def test_interior_gaps_are_reported_after_computing(registry):
    """中间缺测：interior_gaps 按（样品, 通道, 行数）列出选区里各列中间的 NaN（开头、末尾连续的不算，整列 NaN、
    无穷大、拼接补的行都不算），给了 x 通道时 x 列排在样品最前；run_operation、run_formula 照常算完，
    再发一条 PlotlibWarning，gaps 是参与计算的列（公式只看用到的通道和 each）；没有缺测、计算报错时不发。"""
    ds = gap_dataset()
    sel = select(ds, 'y(V)', 'z(V)')
    assert interior_gaps(sel) == ((0, 1, 2),)
    assert interior_gaps(sel, x=0) == ((0, 1, 2), (1, 0, 1))
    assert interior_gaps(sel, x='index') == ((0, 1, 2),)
    assert interior_gaps(select(ds, 'z(V)')) == ()
    with raises_key(PlotlibTypeError, 'compute.operation_x_type'):
        interior_gaps(sel, x='rows')  # type: ignore[arg-type]

    def gap_warnings(call):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter('always')
            result = call()
        found = [w.message for w in caught if issubclass(w.category, PlotlibWarning)]
        return result, found

    calls = [   # (计算, 期望的 gaps；None 表示不发)
        (lambda: run_operation(sel, 'derivative', x=0), ((0, 1, 2), (1, 0, 1))),
        (lambda: run_operation(sel, 'derivative', x='index'), ((0, 1, 2),)),
        (lambda: run_operation(select(ds, 'z(V)'), 'normalize'), None),
        (lambda: run_formula(ds, 'c1 + c2'), ((0, 1, 2),)),                  # w 有缺测但没用到
        (lambda: run_formula(ds, 'y * 2', each=[3, 2]), ((0, 3, 1),)),
        (lambda: run_formula(ds, 'derivative(c2, c0)'), ((1, 0, 1),)),
        (lambda: run_formula(ds, 'c2 * 2'), None),
    ]
    for number, (call, expected) in enumerate(calls):
        result, found = gap_warnings(call)
        assert isinstance(result, DataSet), number
        if expected is None:
            assert found == [], number
            continue
        assert len(found) == 1, number
        message = found[0]
        assert isinstance(message, PlotlibWarning) and isinstance(message, UserWarning)
        assert message.key == 'compute.interior_gaps' and message.values['gaps'] == expected, number
        assert str(message) == tr('compute.interior_gaps', **message.values)

    def broken(values):
        raise ValueError('boom')
    register_operation('broken', broken, needs_x=False, mode='append', units='{y}')
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter('always')
        with pytest.raises(ValueError, match='boom'):
            run_operation(sel, 'broken')
    assert not [w for w in caught if issubclass(w.category, PlotlibWarning)]


def test_slice_x_keeps_real_rows_in_window():
    """slice_x 直接调用：保留 x − offset 落在 span 里的真实行（两端都含、行序不变、不插值），返回第 0 列是新 x
    （align 时是 x − offset，否则原 x）、后面是各通道的二维数组；x 来回时几段都留；x 不是有限值的行去掉，
    窗口内通道的 NaN 照留；span 单边、默认全量；offset 是 NaN 或无穷、窗口里没有点时得 0 行；x 可以写 'index'；
    span、offset 写错报错。"""
    x = np.array([0.0, 1.0, 2.0, 3.0, 4.0, 5.0])
    values = np.column_stack([10 * x, -x])
    values[2, 1] = nan
    cases = [   # (x, 参数, 期望的结果)
        (x, {'span': (1, 3)}, [[1, 10, -1], [2, 20, nan], [3, 30, -3]]),
        (x, {'span': (1, 3), 'offset': 1}, [[1, 20, nan], [2, 30, -3], [3, 40, -4]]),
        (x, {'span': (1, 3), 'offset': 1, 'align': False}, [[2, 20, nan], [3, 30, -3], [4, 40, -4]]),
        (x, {'span': (4, None)}, [[4, 40, -4], [5, 50, -5]]),
        (x, {'span': (None, 0.5), 'offset': np.float32(-0.5)}, [[0.5, 0, 0]]),
        (np.array([0.0, 1.0, 2.0, 1.0, 0.0, 1.0]), {'span': (0.5, 1.5)}, [[1, 10, -1], [1, 30, -3], [1, 50, -5]]),
        (np.array([0.0, nan, 2.0, inf, -inf, 5.0]), {}, [[0, 0, 0], [2, 20, nan], [5, 50, -5]]),
        ('index', {'span': (4, 5), 'offset': 0}, [[4, 40, -4], [5, 50, -5]]),
    ]
    for number, (x_given, kwargs, expected) in enumerate(cases):
        np.testing.assert_array_equal(slice_x(values, x=x_given, **kwargs), np.array(expected, dtype=float),
                                      err_msg=str(number))
    empty: list[dict[str, Any]] = [{'offset': nan}, {'offset': inf}, {'span': (10, 20)}]
    for kwargs in empty:
        assert slice_x(values, x=x, **kwargs).shape == (0, 3), kwargs
    # 超出浮点范围的整数按同号的无穷大处理（偏移、范围本来就收无穷大），不漏出原生的 OverflowError
    huge: list[tuple[dict[str, Any], int]] = [({'offset': 10 ** 400}, 0), ({'offset': -10 ** 400}, 0),
                                              ({'span': (10 ** 400, None)}, 0), ({'span': (None, 10 ** 400)}, 6),
                                              ({'span': (-10 ** 400, 10 ** 400)}, 6)]
    for kwargs, rows in huge:
        assert slice_x(values, x=x, **kwargs).shape == (rows, 3), kwargs
    np.testing.assert_array_equal(slice_x(x, x=x, span=(5, 5)), [[5, 5]])                   # 一维当一列
    # 端点容差按数据本身算：吃掉浮点误差，但不多收真正在范围外的点（不是绝对值容差）
    t = np.linspace(0, 2, 201)                                       # t[62] − t[60] 比 0.02 多约 2e-17
    tolerances = [   # (x, 参数, 期望保留的行)
        (t, {'span': (0, 0.02), 'offset': t[60]}, [60, 61, 62]),
        (t * 1e-12, {'span': (0, 0.02e-12), 'offset': t[60] * 1e-12}, [60, 61, 62]),
        (np.arange(4.0) * 1e-12, {'span': (0, 1.5e-12)}, [0, 1]),               # 绝对容差会全收
        (np.arange(4.0), {'span': (0, 2 - 1e-3)}, [0, 1]),                       # 差千分之一个间隔也不收
        (1.7e9 + np.arange(4.0) * 1e-3, {'span': (0, 2e-3), 'offset': 1.7e9}, [0, 1, 2]),   # 时间戳：数值大
        (np.array([0.0, 1.0, 2.0, 3.0, 1e15]), {'span': (0, 1.5)}, [0, 1]),     # 一个离群值不能把容差撑大
    ]
    for x_given, kwargs, rows in tolerances:
        kept = slice_x(np.arange(x_given.size, dtype=float), x=x_given, **kwargs)[:, 1]
        assert kept.tolist() == rows, (kwargs, kept)
    bad = [   # (参数, 错误类型, 键)
        ({'span': 3}, PlotlibTypeError, 'compute.span_type'),
        ({'span': (1, 2, 3)}, PlotlibTypeError, 'compute.span_type'),
        ({'span': (1, '2')}, PlotlibTypeError, 'compute.span_type'),
        ({'span': (True, 2)}, PlotlibTypeError, 'compute.span_type'),
        ({'span': (nan, 2)}, PlotlibValueError, 'compute.span_nan'),
        ({'span': (3, 1)}, PlotlibValueError, 'compute.span_order'),
        ({'offset': '1'}, PlotlibTypeError, 'compute.slice_offset'),
        ({'offset': True}, PlotlibTypeError, 'compute.slice_offset'),
    ]
    for kwargs, error, key in bad:
        with raises_key(error, key):
            slice_x(values, x=x, **kwargs)


def test_slice_x_operation_gives_new_x_and_channels(registry):
    """登记的 slice_x（提取方式，输出带新 x 列）：每个样品第 0 列是新 x（标题同 x 通道，father_idx 指向 x 源列；
    按序号时标题是 index、没有来源），后面按选的顺序是各通道（指回源通道），列名都是样品名；offset 可以按样品给，
    少了样品报错、多了忽略；偏移是 NaN 的样品得 0 行但仍在结果里；调用时的 units 只管通道列。
    登记时 outputs_x 要配需要 x 的提取方式、不能分部分，per_sample 要是算子的关键字参数；算子列数不对报错。"""
    source = lineage_dataset()                                       # 两个样品：t、阶跃 y、两倍阶跃 z
    pos = source.column_positions
    sel = select(source, 'y(V)', 'z(V)')
    spec = operations()['slice_x']
    assert (spec.mode, spec.outputs_x, spec.per_sample) == ('extract', True, ('offset',))
    out = run_operation(sel, 'slice_x', x=0, span=(0, 0.1), offset={0: 0.3, 1: 0.5, 9: 1.0})
    t = source.data[:, pos[(0, 0)]]
    for sample, start in ((0, 0.3), (1, 0.5)):
        own = [i for i, owner in enumerate(out.sample_idx) if owner == sample]
        assert [out.channel_idx[i] for i in own] == [0, 1, 2]
        assert [out.names[i] for i in own] == [f'S{sample}'] * 3
        assert [out.units[i] for i in own] == ['t(s)', 'y(V)', 'z(V)']
        assert [out.father_idx[i] for i in own] == [pos[(sample, 0)], pos[(sample, 1)], pos[(sample, 2)]]
        assert [out.initial_idx[i] for i in own] == [source.initial_idx[pos[(sample, c)]] for c in range(3)]
        rows = np.flatnonzero((t - start >= 0) & (t - start <= 0.1))
        block = out.data[:rows.size, own]
        np.testing.assert_array_equal(block[:, 0], t[rows] - start)
        np.testing.assert_array_equal(block[:, 1:], source.data[rows][:, [pos[(sample, 1)], pos[(sample, 2)]]])
    same = run_operation(sel, 'slice_x', x=0, span=(0.3, 0.4), offset=0, align=False, units=['a', 'b'])
    assert same.units[:3] == ['t(s)', 'a', 'b'] and same.data[0, 0] == t[np.flatnonzero(t >= 0.3)[0]]
    by_row = run_operation(select(source, 't(s)', 'z(V)'), 'slice_x', x='index', span=(2, 4))
    assert by_row.channel_idx[:3] == [0, 1, 2] and by_row.units[:3] == ['index', 't(s)', 'z(V)']
    assert (by_row.father_idx[0], by_row.initial_idx[0]) == (-1, -1)
    np.testing.assert_array_equal(by_row.data[:, 0], [2, 3, 4])
    missing = run_operation(sel, 'slice_x', x=0, offset={0: 0.0, 1: nan})
    assert sorted(set(missing.sample_idx)) == [0, 1]
    assert np.isnan(missing.data[:, [i for i, owner in enumerate(missing.sample_idx) if owner == 1]]).all()
    with raises_key(PlotlibValueError, 'compute.per_sample_missing', name='offset', missing=[1]):
        run_operation(sel, 'slice_x', x=0, offset={0: 0.3})
    registrations = [   # (登记参数, 错误类型, 键)
        ({'needs_x': False, 'mode': 'extract', 'outputs_x': True}, PlotlibValueError, 'compute.operation_outputs_x'),
        ({'needs_x': True, 'mode': 'append', 'outputs_x': True}, PlotlibValueError, 'compute.operation_outputs_x'),
        ({'needs_x': True, 'mode': 'extract', 'outputs_x': True, 'units': ('{y}', '{y}'), 'parts': ('a', 'b')},
         PlotlibValueError, 'compute.operation_outputs_x'),
        ({'needs_x': True, 'mode': 'extract', 'per_sample': ('shift',)}, PlotlibValueError,
         'compute.operation_per_sample'),
        ({'needs_x': True, 'mode': 'extract', 'per_sample': 'level'}, PlotlibValueError,
         'compute.operation_per_sample'),
    ]
    for number, (kwargs, error, key) in enumerate(registrations):
        with raises_key(error, key):
            register_operation(f'bad_{number}', lambda values, *, x, level=0: values,
                               **{'units': '{y}', **kwargs})
    register_operation('x_only', lambda values, *, x: x[:, None], needs_x=True, mode='extract', units='{y}',
                       outputs_x=True)
    with raises_key(PlotlibValueError, 'compute.operation_outputs_x_count', name='x_only', count=1, expected=3):
        run_operation(sel, 'x_only', x=0)


def test_point_offsets_takes_each_sample_first_point(registry):
    """point_offsets：从 points 的结果取某个源通道每个样品第一个点的 x，未检出的样品是 NaN；
    结果里没有这个通道时报错。拿去给 slice_x 当按样品的偏移，各样品从自己的起点开始。"""
    source = lineage_dataset()
    sel = select(source, 'y(V)', 'z(V)')
    found = points(run_operation(sel, 'onset', x=0, algorithm='threshold'), source)
    offsets = point_offsets(found, 2)
    assert offsets == {0: float(found[(0, 2)].x[0]), 1: float(found[(1, 2)].x[0])}
    cut = run_operation(sel, 'slice_x', x=0, span=(0, 0.2), offset=offsets)
    for sample in (0, 1):
        first = cut.column_positions[(sample, 0)]
        assert cut.data[0, first] == 0.0                              # 起点那一行是真实行，对齐后正好是 0

    def extremes(values, *, x):                                      # 每列两个点：最大在前、最小在后
        out = np.full((2, values.shape[1] * 3), np.nan)
        for column in range(values.shape[1]):
            for k, row in enumerate((np.nanargmax(values[:, column]), np.nanargmin(values[:, column]))):
                out[k, 3 * column:3 * column + 3] = (row, x[row], values[row, column])
        return out
    register_operation('extremes', extremes, needs_x=True, mode='extract', units=('index', '{x}', '{y}'),
                       parts=('index', 'x', 'y'))
    two = points(run_operation(sel, 'extremes', x=0), source)
    assert point_offsets(two, 1)[1] == float(two[(1, 1)].x[0])
    flat = lineage_dataset()
    flat.data[:, flat.column_positions[(0, 1)]] = 1.0                 # 样品 0 的 y 是常数：起始点未检出
    none = point_offsets(points(run_operation(select(flat, 'y(V)'), 'onset', x=0, algorithm='threshold'), flat), 1)
    assert np.isnan(none[0]) and none[1] == float(found[(1, 1)].x[0])
    with raises_key(PlotlibValueError, 'compute.point_offsets_channel', channel=3, channels=[1, 2]):
        point_offsets(found, 3)


def test_point_rows_takes_each_channel_first_row(registry):
    """point_rows：从 points 的结果取各（样品, 源通道）第一个点在源数据里的行号，未检出为 None；
    channels 只取这些源通道（一个整数或几个），结果里没有的通道报错。拿去给 trim_rows 当各通道的起始行。"""
    source = lineage_dataset()
    sel = select(source, 'y(V)', 'z(V)')
    found = points(run_operation(sel, 'onset', x=0, algorithm='threshold'), source)
    rows = point_rows(found)
    assert rows == {key: int(point.rows[0]) for key, point in found.items()}
    assert list(rows) == [(0, 1), (0, 2), (1, 1), (1, 2)] and all(type(row) is int for row in rows.values())
    assert rows[(0, 1)] != rows[(1, 1)]                                 # 两个样品的起点不同
    assert point_rows(found, 2) == {(0, 2): rows[(0, 2)], (1, 2): rows[(1, 2)]}
    assert point_rows(found, [2, 1]) == rows

    def extremes(values, *, x):                                      # 每列两个点：最大在前、最小在后
        out = np.full((2, values.shape[1] * 3), np.nan)
        for column in range(values.shape[1]):
            for k, row in enumerate((np.nanargmax(values[:, column]), np.nanargmin(values[:, column]))):
                out[k, 3 * column:3 * column + 3] = (row, x[row], values[row, column])
        return out
    register_operation('extremes', extremes, needs_x=True, mode='extract', units=('index', '{x}', '{y}'),
                       parts=('index', 'x', 'y'))
    two = points(run_operation(sel, 'extremes', x=0), source)
    assert point_rows(two, 1)[(1, 1)] == int(two[(1, 1)].rows[0])
    flat = lineage_dataset()
    flat.data[:, flat.column_positions[(0, 1)]] = 1.0                 # 样品 0 的 y 是常数：起始点未检出
    none = point_rows(points(run_operation(select(flat, 'y(V)'), 'onset', x=0, algorithm='threshold'), flat))
    assert none == {(0, 1): None, (1, 1): rows[(1, 1)]}
    for wrong in ([1, 3], [True], [1.0], '1'):                          # bool、小数、字符串都不算通道号
        with raises_key(PlotlibValueError, 'compute.point_rows_channel', channels=[1, 2]):
            point_rows(found, wrong)  # type: ignore[arg-type]


def test_resample_linear_interpolates_onto_grid():
    """resample 线性模式：第 0 列是从小到大的网格，后面各通道线性插值；x 递减也行；n、step、span、直接给 grid；
    默认步长是有效 x 间隔的中位数，末点只差浮点误差也在内；网格超出 x 范围为 NaN、不外推；相邻相同 x 合并取平均；
    通道缺测、x 是 NaN 的行按原表行号断开，断口里的网格点为 NaN；x 可写 'index'；
    x 折返报错并给出回撤比例，参数写错报错。"""
    x = np.array([0.0, 1.0, 2.0, 3.0])
    y = np.column_stack([2 * x, x ** 2])
    out = resample(y, x=x, step=0.5)
    grid = np.arange(7) * 0.5
    np.testing.assert_allclose(out[:, 0], grid)
    np.testing.assert_allclose(out[:, 1:], np.column_stack([2 * grid, np.interp(grid, x, x ** 2)]))
    np.testing.assert_allclose(resample(y[::-1], x=x[::-1], step=0.5), out)            # 递减的 x：网格仍从小到大
    np.testing.assert_allclose(resample(y, x=x, n=4)[:, 0], [0, 1, 2, 3])
    np.testing.assert_allclose(resample(y, x=x, step=1, span=(1, None))[:, 0], [1, 2, 3])
    np.testing.assert_allclose(resample(y, x=x, grid=[0.5, 2.5]), [[0.5, 1, 0.5], [2.5, 5, 6.5]])
    uneven = np.array([0.0, 0.1, 0.2, 1.0])                         # 默认步长 0.1；1 / 0.1 算出 9.999… 也取到 1.0
    auto = resample(uneven, x=uneven)
    assert auto.shape == (11, 2)
    np.testing.assert_allclose(auto[:, 1], auto[:, 0])
    wide = resample(y, x=x, step=1, span=(-1, 4))
    np.testing.assert_array_equal(np.isnan(wide[:, 1]), [True, False, False, False, False, True])
    tenths = np.linspace(0, 0.3, 4)                                 # 网格 3 × 0.1 比 x 的末点多一点浮点误差：照样在范围内
    np.testing.assert_allclose(resample(tenths, x=tenths, step=0.1)[:, 1], [0, 0.1, 0.2, 0.3])
    merged = resample(np.array([0.0, 1.0, 3.0, 4.0]), x=np.array([0.0, 1.0, 1.0, 2.0]), step=0.5)
    np.testing.assert_allclose(merged[:, 1], [0, 1, 2, 3, 4])                         # x = 1 两行取平均 2
    t = np.arange(5.0)
    holed = np.column_stack([t * 10, t * 10])
    holed[2, 0] = nan                                                # 通道 0 第 2 行缺测
    gap = resample(holed, x=t, step=0.5)
    broken = [False, False, False, True, True, True, False, False, False]          # 1～3 之间断开，1 和 3 照算
    np.testing.assert_array_equal(np.isnan(gap[:, 1]), broken)
    np.testing.assert_allclose(gap[:, 2], gap[:, 0] * 10)                           # 另一个通道照常插值
    t_hole = np.array([0.0, 1.0, nan, 3.0, 4.0])                    # x 是 NaN 的行同样断开
    np.testing.assert_array_equal(np.isnan(resample(t * 10, x=t_hole, step=0.5)[:, 1]), broken)
    np.testing.assert_allclose(resample(np.array([0.0, 2.0, 4.0]), x='index', step=0.5)[:, 1], [0, 1, 2, 3, 4])
    back = np.array([0.0, 1.0, 2.0, 1.5, 3.0])                      # 从 2 退回 1.5：回撤 0.5，x 范围 3
    with raises_key(PlotlibValueError, 'compute.resample_x_monotonic') as caught:
        resample(back, x=back, step=1)
    assert caught.value.values['ratio'] == pytest.approx(0.5 / 3)
    bad: list[tuple[dict[str, Any], type[PlotlibError], str]] = [   # (参数, 错误类型, 键)
        ({'step': 1, 'n': 3}, PlotlibValueError, 'compute.resample_step_n'),
        ({'n': 1}, PlotlibValueError, 'compute.resample_n'),
        ({'n': 2.5}, PlotlibTypeError, 'compute.resample_n'),
        ({'n': True}, PlotlibTypeError, 'compute.resample_n'),
        ({'step': 0}, PlotlibValueError, 'compute.resample_step'),
        ({'step': -1}, PlotlibValueError, 'compute.resample_step'),
        ({'step': inf}, PlotlibValueError, 'compute.resample_step'),
        ({'step': '1'}, PlotlibTypeError, 'compute.resample_step'),
        ({'method': 'cubic'}, PlotlibValueError, 'compute.resample_method'),
        ({'grid': [2.0, 1.0]}, PlotlibValueError, 'compute.resample_grid'),
        ({'grid': [[0.0, 1.0]]}, PlotlibValueError, 'compute.resample_grid'),
        ({'span': (3, 1)}, PlotlibValueError, 'compute.span_order'),
    ]
    for kwargs, error, key in bad:
        with raises_key(error, key):
            resample(y, x=x, **kwargs)
    with raises_key(PlotlibValueError, 'compute.resample_no_x'):
        resample([1.0, 2.0], x=[nan, nan])
    with raises_key(PlotlibValueError, 'compute.resample_step_auto'):
        resample([1.0], x=[0.0])


def test_resample_bin_averages_real_points_per_bin():
    """resample 分箱模式：每个网格点管 [g − h/2, g + h/2)，落进来的真实点取平均（各通道只用自己的有限值），
    不看行序、不要求单调；空箱为 NaN；正好在两箱中间的点归右边。默认箱宽用留一交叉验证选：
    噪声大的选得宽，干净的选得窄，几个通道取最窄；选不出时报错。"""
    x = np.array([0.0, 0.4, 0.2, 0.6, 1.0, 0.8, 1.2])               # 来回抖动
    y = np.column_stack([x * 10, np.ones(7)])
    y[3, 1] = nan
    out = resample(y, x=x, step=0.5, method='bin')
    np.testing.assert_allclose(out, [[0.0, 1.0, 1.0], [0.5, 5.0, 1.0], [1.0, 10.0, 1.0]])
    empty = resample(np.array([0.0, 1.0, 10.0, 11.0]), x=np.array([0.0, 0.1, 1.0, 1.1]), step=0.5, method='bin')
    np.testing.assert_allclose(empty[:, 1], [0.5, nan, 10.5])
    edge = resample(np.array([1.0, 3.0, 5.0]), x=np.array([0.0, 0.25, 0.5]), step=0.5, method='bin')
    np.testing.assert_allclose(edge[:, 1], [1.0, 4.0])                              # 0.25 归右边的箱
    rng = np.random.default_rng(0)
    t = np.linspace(0, 10, 1001)                                     # 间隔 0.01
    clean = np.sin(t)
    noisy = t + rng.normal(0, 0.5, t.size)

    def width(table):
        return table[1, 0] - table[0, 0]
    narrow, broad = width(resample(clean, x=t, method='bin')), width(resample(noisy, x=t, method='bin'))
    assert narrow <= 0.02 + 1e-12 and broad >= 0.08, (narrow, broad)
    assert width(resample(np.column_stack([noisy, clean]), x=t, method='bin')) == pytest.approx(narrow)
    with raises_key(PlotlibValueError, 'compute.resample_bin_width'):
        resample([1.0, 2.0], x=[0.0, 10.0], method='bin')


def test_resample_handles_grid_edge_cases(registry):
    """验证分箱按网格间隔对齐，且自动补端后为空的范围返回零行。

    单点范围允许按间隔或自动生成，但拒绝指定点数。极端坐标只影响其所在箱，可表示的网格仍能生成，
    过密网格返回库错误。以警告作为错误运行，捕捉溢出和强制类型转换问题。
    """
    x = np.array([0.0, 0.5, 1.0, 2.0])
    y = np.array([10.0, 20.0, 30.0, 40.0])
    ds = DataSet().form_array(np.column_stack([x, y]), ['A', 'A'], ['t', 'V'], 0, 2)
    with warnings.catch_warnings():
        warnings.simplefilter('error')
        # 网格间隔 1：0.5、1.0 都落进 [0.5, 1.5)，2.0 落进最后一箱；不能按 step=0.5 把它们挪到别的网格点
        np.testing.assert_allclose(resample(y, x=x, grid=[0.0, 1.0, 2.0], step=0.5, method='bin'),
                                   [[0, 10], [1, 25], [2, 40]])
        for method in ('linear', 'bin'):
            for span, n in (((None, -1.0), None), ((10.0, None), 5)):
                assert resample(y, x=x, span=span, n=n, method=method).shape == (0, 2), (method, span)
                assert run_operation(select(ds, 'V'), 'resample', x=0, span=span, n=n, method=method).data.shape[0] == 0
            assert resample(y, x=x, grid=[], method=method).shape == (0, 2)
        np.testing.assert_allclose(resample(y, x=x, span=(1, 1), step=0.5), [[1, 30]])
        one = ([1.0, 2.0, 4.0, 5.0, 6.0], [0.0, 0.5, 0.5, 1.0, 2.0])  # 自动箱宽 0.5：x = 0.5 的两点取平均
        np.testing.assert_allclose(resample(one[0], x=one[1], span=(0.5, 0.5), method='bin'), [[0.5, 3.0]])
        single = DataSet().form_array(np.column_stack(one[::-1]), ['A', 'A'], ['t', 'V'], 0, 2)
        np.testing.assert_allclose(run_operation(select(single, 'V'), 'resample', x=0, span=(0.5, 0.5),
                                                 method='bin').data, [[0.5, 3.0]])
        np.testing.assert_allclose(resample([1.0, 2.0, 999.0], x=[0.0, 1.0, 1e30], span=(0.0, 1.0), step=0.5,
                                            method='bin'), [[0, 1], [0.5, nan], [1, 2]])
        huge = np.array([-1e308, 1e308])
        for method in ('linear', 'bin'):
            out = resample([1.0, 2.0], x=huge, step=1e307, method=method)
            assert out.shape == (21, 2) and out[0, 0] == -1e308 and out[-1, 0] == pytest.approx(1e308)
            assert (out[0, 1], out[-1, 1]) == (1.0, 2.0), method
            np.testing.assert_allclose(resample([1.0, 2.0], x=huge, n=3, method=method)[:, 0], [-1e308, 0, 1e308])
        with raises_key(PlotlibValueError, 'compute.resample_bin_width'):    # 候选箱宽的上限不溢出成无穷
            resample([1.0, 2.0, 3.0], x=[-1e308, 0.0, 1e308], method='bin')
    for method in ('linear', 'bin'):
        with raises_key(PlotlibValueError, 'compute.resample_n_point'):
            resample(y, x=x, span=(1, 1), n=5, method=method)
    with raises_key(PlotlibValueError, 'compute.resample_n_point'):     # x 全一样：范围也只有一个点
        resample([1.0, 2.0], x=[3.0, 3.0], n=3)
    with raises_key(PlotlibValueError, 'compute.resample_count'):
        resample([1.0, 2.0], x=[0.0, 1e300], step=1e-10)
    too_many: list[dict[str, Any]] = [dict(step=1e-9), dict(n=10 ** 12)]
    for kwargs in too_many:                  # 表示得了但放不下：先拦下，不去申请内存
        for method in ('linear', 'bin'):
            with raises_key(PlotlibValueError, 'compute.resample_count'):
                resample([1.0, 2.0], x=[0.0, 1.0], method=method, **kwargs)


def test_resample_operation_shares_union_grid(registry):
    """登记的 resample（提取方式，输出带新 x 列，跨样品准备算共用网格）：各样品第 0 列是同一个网格，默认取 x 的并集、
    步长取各样品间隔中位数的最小值，样品 x 范围外为 NaN；列名是样品名，x 列标题同 x 通道、指回 x 源列；
    span、n 照用。登记时 prepare 要能调用；prepare 拿到全部样品的数据，返回的参数交给每个样品。
    复数数据按实部、虚部各自重采样，x 真是复数时报错。"""
    z = DataSet().form_array(np.array([[0, 1 + 1j], [1, 3 + 5j], [2, 5 + 9j]]), ['Z'] * 2, ['t', 'z'], 0, repeat_times=2)
    for method in ('linear', 'bin'):
        out = run_operation(select(z, 'z'), 'resample', x=0, step=1, method=method)
        np.testing.assert_allclose(out.data, [[0, 1 + 1j], [1, 3 + 5j], [2, 5 + 9j]])
        with raises_key(PlotlibTypeError, 'compute.x_complex', name='resample'):
            run_operation(select(z, 't'), 'resample', x=1, step=1, method=method)
    ds = DataSet()
    xs = (np.linspace(0, 1, 11), np.linspace(0.5, 2, 31))           # 间隔 0.1、0.05
    for sample, x in enumerate(xs):
        ds.expandata(DataSet().form_array(np.column_stack([x, 3 * x]), [f'S{sample}'] * 2, ['t(s)', 'y(V)'],
                                          sample, repeat_times=2))
    spec = operations()['resample']
    assert spec.prepare is not None and spec.outputs_x and spec.mode == 'extract'
    sel = select(ds, 'y(V)')
    out = run_operation(sel, 'resample', x=0)
    grid = np.arange(41) * 0.05
    assert out.data[1, 0] - out.data[0, 0] == 0.05                  # 自动步长取 12 位有效数字：网格是干净的 0.05 的倍数
    for sample, x in enumerate(xs):
        own = [i for i, owner in enumerate(out.sample_idx) if owner == sample]
        assert [out.names[i] for i in own] == [f'S{sample}'] * 2 and [out.units[i] for i in own] == ['t(s)', 'y(V)']
        assert out.father_idx[own[0]] == ds.column_positions[(sample, 0)]
        np.testing.assert_allclose(out.data[:, own[0]], grid)
        inside = (grid >= x[0]) & (grid <= x[-1])
        np.testing.assert_allclose(out.data[inside, own[1]], 3 * grid[inside])
        assert np.isnan(out.data[~inside, own[1]]).all()
    part = run_operation(sel, 'resample', x=0, n=6, span=(0.5, 1.0))
    np.testing.assert_allclose(part.data[:, 0], np.linspace(0.5, 1.0, 6))
    np.testing.assert_allclose(part.data[:, 1], 3 * np.linspace(0.5, 1.0, 6))
    with raises_key(PlotlibTypeError, 'compute.operation_prepare', name='bad'):
        register_operation('bad', lambda values, *, x: values, needs_x=True, mode='append', units='{y}',
                           prepare='grid')  # type: ignore[arg-type]

    def everyone(xs_given, values, params):                          # 全部样品的均值，交给每个样品
        assert len(xs_given) == len(values) == 2
        return {'level': float(np.mean(np.concatenate([v.ravel() for v in values])))}
    register_operation('centered', lambda values, *, x, level=0.0: values - level, needs_x=True, mode='append',
                       units='{y}', prepare=everyone)
    centered = run_operation(sel, 'centered', x=0)
    level = np.mean(np.concatenate([3 * x for x in xs]))
    np.testing.assert_allclose(centered.data[:11, 2], 3 * xs[0] - level)


def test_butterworth_checks_parameters():
    """滤波的参数：kind 只认三种；截止频率是正的有限实数，带通给两个且下限小于上限，都要低于奈奎斯特频率
    （采样间隔按平均算，和 x 同单位），也不能低到滤波器在数值上算不出来；阶数是 1～10 的整数。"""
    t = np.linspace(0, 2, 2001)                         # 1 ms 一个点：奈奎斯特频率 500 Hz
    values = np.sin(t)
    calls = [   # (参数, 错误类型, 键, 要核对的参数)
        ({'kind': 'notch', 'cutoff': 5}, PlotlibValueError, 'compute.filter_kind', {'value': 'notch'}),
        ({'kind': 1, 'cutoff': 5}, PlotlibValueError, 'compute.filter_kind', {'value': 1}),
        ({'cutoff': '5'}, PlotlibTypeError, 'compute.filter_cutoff', {'kind': 'lowpass'}),
        ({'cutoff': True}, PlotlibTypeError, 'compute.filter_cutoff', {}),
        ({'cutoff': (5, 60)}, PlotlibTypeError, 'compute.filter_cutoff', {'kind': 'lowpass'}),
        ({'kind': 'bandpass', 'cutoff': 5}, PlotlibTypeError, 'compute.filter_cutoff', {'kind': 'bandpass'}),
        ({'kind': 'bandpass', 'cutoff': (5,)}, PlotlibTypeError, 'compute.filter_cutoff', {}),
        ({'kind': 'bandpass', 'cutoff': (5, '60')}, PlotlibTypeError, 'compute.filter_cutoff', {}),
        ({'cutoff': 0}, PlotlibValueError, 'compute.filter_cutoff', {'value': 0}),
        ({'kind': 'highpass', 'cutoff': -1}, PlotlibValueError, 'compute.filter_cutoff', {'value': -1}),
        ({'cutoff': inf}, PlotlibValueError, 'compute.filter_cutoff', {}),
        ({'cutoff': nan}, PlotlibValueError, 'compute.filter_cutoff', {}),
        ({'cutoff': 10 ** 400}, PlotlibValueError, 'compute.filter_cutoff', {}),
        ({'kind': 'bandpass', 'cutoff': (60, 5)}, PlotlibValueError, 'compute.filter_cutoff', {}),
        ({'kind': 'bandpass', 'cutoff': (5, 5)}, PlotlibValueError, 'compute.filter_cutoff', {}),
        ({'cutoff': 500}, PlotlibValueError, 'compute.filter_nyquist', {'value': 500}),
        ({'kind': 'bandpass', 'cutoff': (5, 600)}, PlotlibValueError, 'compute.filter_nyquist', {'value': 600}),
        ({'cutoff': 1e-7}, PlotlibValueError, 'compute.filter_unstable', {'value': 1e-7, 'nyquist': 500}),
        ({'kind': 'bandpass', 'cutoff': (1e-7, 5)}, PlotlibValueError, 'compute.filter_unstable', {'value': 1e-7}),
        ({'cutoff': 5, 'order': 0}, PlotlibValueError, 'compute.filter_order', {'value': 0}),
        ({'cutoff': 5, 'order': 11}, PlotlibValueError, 'compute.filter_order', {'value': 11}),
        ({'cutoff': 5, 'order': 2.0}, PlotlibTypeError, 'compute.filter_order', {'value': 2.0}),
        ({'cutoff': 5, 'order': True}, PlotlibTypeError, 'compute.filter_order', {'value': True}),
    ]
    for kwargs, error, key, given in calls:
        with raises_key(error, key, **given):
            butterworth(values, x=t, **kwargs)
    with raises_key(PlotlibValueError, 'compute.filter_nyquist', value=5, nyquist=0.5):
        butterworth(values, x=t * 1000, cutoff=5)                                   # x 是毫秒：奈奎斯特频率 0.5
    butterworth(values, x=t, cutoff=np.float32(499), order=np.int64(10))            # NumPy 的数照收


def test_filter_operation_follows_each_sample_x():
    """登记的滤波：追加方式，名字接 kind（默认 lowpass），标题同输入；每个样品按自己的 x 换算截止频率；
    没给截止频率报参数错误。"""
    ds = DataSet()
    for k, count in enumerate((2001, 4001)):            # 样品 1 采样快一倍、行数多一倍
        t = np.linspace(0, 2, count)
        ds.expandata(DataSet().form_array(np.column_stack([t, sum(tones(t))]), [f'S{k}'] * 2, ['t(s)', 'y(V)'], k,
                                          repeat_times=2))
    out = run_operation(select(ds, 'y(V)'), 'filter', x=0, cutoff=5)
    assert (out.units[2], out.names[2], out.names[5]) == ('y(V)', 'S0_lowpass', 'S1_lowpass')
    np.testing.assert_allclose(out.data[:2001, 2], tones(out.data[:2001, 0])[0], atol=2e-4)
    np.testing.assert_allclose(out.data[:, 5], tones(out.data[:, 3])[0], atol=2e-4)
    assert np.isnan(out.data[2001:, 2]).all()
    band = run_operation(select(ds, 'y(V)'), 'filter', x=0, kind='bandpass', cutoff=(5, 60), order=3)
    assert band.names[2] == 'S0_bandpass'
    np.testing.assert_allclose(band.data[:, 5], tones(band.data[:, 3])[1], atol=1e-3)
    with raises_key(PlotlibTypeError, 'compute.operation_params'):
        run_operation(select(ds, 'y(V)'), 'filter', x=0)


def test_operators_check_x():
    """要 x 的算子（求导、积分、基线、滤波）：x 要是一维实数、长度等于行数，不对时报库的错误。"""
    values = np.arange(4.0)
    for operator in (derivative, integrate, baseline, butterworth):
        name = operator.__name__
        kwargs: dict[str, Any] = {'cutoff': 0.1} if operator is butterworth else {}     # 滤波必须给截止频率
        for x in (np.arange(3.0), np.ones((4, 1))):
            with raises_key(PlotlibValueError, 'compute.x_shape', name=name, rows=4, shape=x.shape):
                operator(values, x=x, **kwargs)
        with raises_key(PlotlibTypeError, 'compute.x_complex', name=name):
            operator(values, x=np.arange(4.0) + 1j, **kwargs)
        # 整张表按复数存时，实数的 x 也是复数类型
        np.testing.assert_array_equal(operator(values, x=np.arange(4.0) + 0j, **kwargs),
                                      operator(values, x=np.arange(4.0), **kwargs))


def test_x_can_be_row_index(registry):
    """对比显式序号数组与 x='index'，覆盖直接调用、不同长度的样品及自定义算子。

    同时校验结果标题、全部选中通道的输出列数，以及缺少 X、算子无需 X 和非法 X 的诊断键。
    """
    values = np.column_stack([np.array([0.0, 1.0, 4.0, 9.0, 16.0, 25.0]), np.array([3.0, 1.0, 4.0, 1.0, 5.0, 9.0])])
    index = np.arange(6.0)
    operators: list[tuple[Callable[..., Any], dict[str, Any]]] = [
        (derivative, {}), (integrate, {}), (baseline, {'algorithm': 'linear', 'points': 2}), (butterworth, {'cutoff': 0.2})]
    for operator, kwargs in operators:
        np.testing.assert_array_equal(operator(values, x='index', **kwargs), operator(values, x=index, **kwargs))
        with raises_key(PlotlibTypeError, 'compute.x_text', name=operator.__name__, value='rows'):
            operator(values, x='rows', **kwargs)
    ds = ragged_dataset()                                                            # 各样品行数不同
    sel = select(ds, 'I')
    out = run_operation(sel, 'derivative', x='index')
    for view in sample_views(sel):
        rows = view.values.shape[0]
        np.testing.assert_array_equal(out.data[:rows, out.column_positions[(view.id, 3)]],
                                      derivative(view.values, x=np.arange(rows))[:, 0])
    assert out.units[3] == out.units[7] == 'd(I)/d(index)'
    assert run_operation(sel, 'integrate', x='index').units[-1] == '∫(I)d(index)'
    every = select(ds, *sorted(set(ds.units)))                                       # 全部通道都选：都参与计算
    assert len(run_operation(every, 'derivative', x='index').units) == 2 * len(every.columns)
    register_operation('per_row', lambda values, *, x: values / (x[:, None] + 1), needs_x=True, mode='append',
                       units='{y}/{x}')
    custom = run_operation(select(curve_dataset(), 'y(V)'), 'per_row', x='index')
    np.testing.assert_allclose(custom.data[:, 3], [0, 0.5, 3, 4])                     # x² / (序号 + 1)
    assert custom.units[3] == 'y(V)/index'
    calls = [   # (算子名, 参数, 错误类型, 键)
        ('derivative', {}, PlotlibValueError, 'compute.operation_x_missing'),
        ('norm', {'x': 'index'}, PlotlibValueError, 'compute.operation_x_unused'),
        ('derivative', {'x': 'rows'}, PlotlibTypeError, 'compute.operation_x_type'),
        ('derivative', {'x': True}, PlotlibTypeError, 'compute.operation_x_type'),
    ]
    for name, kwargs, error, key in calls:
        with raises_key(error, key):
            run_operation(sel, name, **kwargs)


def test_derivative_against_x():
    """求导：按 x 求导，x 可以不等距（二次函数中间点精确、两端一阶差分）；x 要严格单调，至少 2 行。"""
    ds = curve_dataset()
    out = run_operation(select(ds, 'y(V)'), 'derivative', x=0)
    assert (out.units[3], out.names[3]) == ('d(y(V))/d(x(s))', 'C0_derivative')
    np.testing.assert_allclose(out.data[:, 3], [1, 2, 6, 7])
    np.testing.assert_allclose(out.data[:, 7], [2, 4, 12, 14])
    x = np.array([4.0, 3.0, 1.0, 0.0])                                                # 递减也可以
    np.testing.assert_allclose(derivative(x[:, None] ** 2, x=x), [[7], [6], [2], [1]])
    for bad in ([0.0, 1.0, 1.0, 2.0], [0.0, 1.0, 0.5, 2.0],                         # 重复值、来回
                [0.0, 1.0, nan, 0.5, 2.0], [0.0, 1.0, nan, 1.0, 2.0], [5.0, nan, 1.0, nan, 3.0],  # 隔着 NaN 也算
                [nan, nan, nan, nan], [0.0, inf, inf]):                              # 有效的 x 不到 2 个；重复的 inf
        with warnings.catch_warnings(), raises_key(PlotlibValueError, 'compute.derivative_x_monotonic'):
            warnings.simplefilter('error')                                           # 只报库的错误，不先发警告
            derivative(np.ones((len(bad), 1)), x=np.array(bad))
    assert derivative(np.ones((4, 1)), x=np.array([0.0, nan, 2.0, 3.0])).shape == (4, 1)          # 跳过 NaN 仍单调
    with raises_key(PlotlibValueError, 'compute.derivative_rows', count=1):
        derivative(np.ones((1, 1)), x=np.ones(1))


def test_column_operators_take_one_dimension_as_one_column():
    """逐列算子直接调用时，一维数组当一列算、按一维返回；不是一维或二维报库的错误。"""
    y = np.array([0.0, 1.0, 9.0, 16.0])
    x = np.array([0.0, 1.0, 3.0, 4.0])
    cases = [   # (算子, 参数, 一维输入的期望结果)
        (normalize, {}, [0, 1 / 16, 9 / 16, 1]),
        (smooth, {'window': 3}, [0.5, 10 / 3, 26 / 3, 12.5]),
        (derivative, {'x': x}, [1, 2, 6, 7]),
        (reduce_columns, {'how': 'max'}, [16]),
        (zero, {'at': 'max'}, [-16, -15, -7, 0]),
        (scale, {'factor': 2, 'offset': 1}, [1, 3, 19, 33]),
        (integrate, {'x': x}, [0, 0.5, 10.5, 23]),
        (baseline, {'x': x, 'algorithm': 'linear', 'points': 1}, [0, 4, 12, 16]),   # 返回基线本身
    ]
    for operator, kwargs, expected in cases:
        result = operator(y, **kwargs)
        assert result.ndim == 1, operator.__name__
        np.testing.assert_allclose(result, expected, err_msg=operator.__name__)
        np.testing.assert_allclose(operator(y[:, None], **kwargs)[:, 0], expected)     # 和二维一列相同
        for bad in (np.float64(1.0), np.ones((2, 2, 2))):
            with raises_key(PlotlibValueError, 'compute.values_dims', name=operator.__name__, shape=bad.shape):
                operator(bad, **kwargs)


def test_reduce_each_column_to_one_row():
    """逐样品汇总：每列汇总成一个值，只留结果（每个样品一行）；名字接汇总方式，函数取函数名。"""
    ds = curve_dataset()
    sel = select(ds, 'y(V)', 'z(V)')
    out = run_operation(sel, 'reduce', how='max')
    assert (out.sample_idx, out.channel_idx) == ([0, 0, 1, 1], [0, 1, 0, 1])
    assert (out.units, out.names) == (['y(V)', 'z(V)'] * 2, ['C0_max'] * 2 + ['C1_max'] * 2)
    np.testing.assert_allclose(out.data, [[16, 2, 32, 4]])
    mean = run_operation(sel, 'reduce')                                               # 默认均值
    assert mean.names[0] == 'C0_mean'
    np.testing.assert_allclose(mean.data[0, :2], [6.5, 0])
    assert run_operation(sel, 'reduce', how=np.ptp).names[0] == 'C0_ptp'
    with raises_key(PlotlibValueError, 'compute.reduce_ambiguous'):
        run_operation(sel, 'reduce', how=None)
