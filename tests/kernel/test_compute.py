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

import numpy as np
import pytest

from conftest import raises_key

from plotlib import compute
from plotlib.compute import (Reduction, ResultColumns, derivative, group_views, merge, merge_groups, norm,
                             normalize, operations, reduce_columns, reduce_groups, reduce_values, register_operation,
                             run_operation, sample_views, smooth)
from plotlib.dataset import DataSet
from plotlib.errors import PlotlibKeyError, PlotlibRuntimeError, PlotlibTypeError, PlotlibValueError
from plotlib.group import Group
from plotlib.i18n import tr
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
        ('per_x', {'x': True}, PlotlibTypeError, 'compute.x_type', {}),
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
    """四个逐列算子直接调用时，一维数组当一列算、按一维返回；不是一维或二维报库的错误。"""
    y = np.array([0.0, 1.0, 9.0, 16.0])
    x = np.array([0.0, 1.0, 3.0, 4.0])
    cases = [   # (算子, 参数, 一维输入的期望结果)
        (normalize, {}, [0, 1 / 16, 9 / 16, 1]),
        (smooth, {'window': 3}, [0.5, 10 / 3, 26 / 3, 12.5]),
        (derivative, {'x': x}, [1, 2, 6, 7]),
        (reduce_columns, {'how': 'max'}, [16]),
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
