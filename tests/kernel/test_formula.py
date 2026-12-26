"""验证公式：解析只放行白名单里的写法，逐样品求值的结果与手写回调一致。

公式里的 ``cN`` 是原通道号。eis_dataset 的 3 个样品各有 3 个通道：
    通道 0 频率 1, 10, 100；通道 1 Zs' 为 10, 20, 30；通道 2 Zs'' 为 -1, -2, -3（S0），S1 = S0 × 2，S2 = S0 × 3。
"""
import ast
import warnings

import numpy as np
import pytest

from conftest import raises_key

from plotlib import i18n
from plotlib.compute import baseline, butterworth, derivative, group_views, merge, norm, onset, sample_views
from plotlib.dataset import DataSet
from plotlib.errors import PlotlibKeyError, PlotlibTypeError, PlotlibValueError, PlotlibWarning
from plotlib.formula import (FormulaError, formula_catalog, formula_constants, formula_functions, parse_formula,
                             run_formula)
from plotlib.formula_layers import MEMBER_REDUCTIONS
from plotlib.group import Group
from plotlib.i18n import tr
from plotlib.operators import peak_table
from plotlib.selection import select

ZS_RE, ZS_IM = "Zs'(ohm)", "Zs''(ohm)"
nan = np.nan


def test_run_formula_matches_hand_written_loop(eis_dataset):
    """公式逐样品算出一列追加在后面，和手写回调相同；默认标题把 cN 换成列标题；单个数铺满各行。"""
    out = run_formula(eis_dataset, 'sqrt(c1**2 + c2**2)')
    sel = select(eis_dataset, ZS_RE, ZS_IM)
    by_hand = merge(sel, {s.id: norm(s.values) for s in sample_views(sel)}, units='u', label='formula')
    np.testing.assert_allclose(out.data, by_hand.data)
    assert (out.names, out.channel_idx) == (by_hand.names, by_hand.channel_idx)
    assert out.units[3] == f"sqrt({ZS_RE}**2 + {ZS_IM}**2)"
    assert run_formula(eis_dataset, 'c1', units='|Z|(ohm)', label='mod').units[3] == '|Z|(ohm)'
    assert run_formula(eis_dataset, 'c1', label='mod').names[3] == 'S0_mod'
    assert run_formula(select(eis_dataset, 'samples', [0, 2]), 'c1').sample_idx == [0] * 4 + [2] * 4
    cases = [   # (公式, 样品 S0 的结果)
        ('c1 / max(c1)', [1 / 3, 2 / 3, 1]),
        ('mean(c1)', [20, 20, 20]),                     # 一个数铺满各行
        ('pi', [np.pi] * 3),
        ('-c2 + +1', [2, 3, 4]),
        ('2**-1 * c1', [5, 10, 15]),
        ('1 / (c0 - 1)', [np.inf, 1 / 9, 1 / 99]),      # 除零按 NumPy 得 inf，不报错
        ('sqrt(c2)', [nan, nan, nan]),                  # 实数开负数得 NaN
        ('9**9**9 + c0', [np.inf] * 3),                 # 大指数得 inf，不卡住
        ('1' + '0' * 310 + ' + c0', [np.inf] * 3),      # 超出浮点范围的整数常量也得 inf
        ('abs(c2) + log10(c0) + e', [1 + np.e, 3 + np.e, 5 + np.e]),
        # 对数与根号
        ('ln(c0 / 10) + log2(c1 / 10)', [-np.log(10), 1, np.log(10) + np.log2(3)]),
        ('cbrt(c2**3)', [-1, -2, -3]),                  # 负数开立方（(-8)**(1/3) 会得 NaN）
        # 相位与求模
        ('rad2deg(arctan2(c1, -c1))', [135, 135, 135]),  # 不丢象限
        ('deg2rad(180 + 0 * c0)', [np.pi] * 3),
        ('hypot(c1, c2)', np.sqrt([101, 404, 909])),
        # 样品内汇总
        ('c1 - first(c1)', [0, 10, 20]),
        ('c1 / last(c1)', [1 / 3, 2 / 3, 1]),
        ('std(c1) + median(c2)', [8, 8, 8]),           # 样本标准差 10（ddof=1），中位数 -2
        ('c1 / sum(c1)', [1 / 6, 2 / 6, 3 / 6]),
        # 截断、符号与双曲
        ('clip(c1, 15, 25)', [15, 20, 25]),
        ('maximum(c2, -1.5) + minimum(c1, 15)', [9, 13.5, 13.5]),
        ('sign(c2)', [-1, -1, -1]),
        ('cosh(0 * c0) + sinh(0 * c0) + tanh(0 * c0)', [1, 1, 1]),
        # 取整与余数
        ('floor(c1 / 7) + ceil(c1 / 7)', [3, 5, 9]),     # 1.43、2.86、4.29
        ('trunc(c2 / 2)', [0, -1, -1]),
        ('round(c1 / 7)', [1, 3, 4]),
        ('round(c1 / 7, 1)', [1.4, 2.9, 4.3]),           # 第二个参数是小数位数，可省
        ('mod(c1, 7) + mod(c2, 2)', [4, 6, 3]),          # 余数和除数同号：mod(-1, 2) = 1
        # 反双曲、指数与对数的补充
        ('arcsinh(sinh(c2)) * arccosh(cosh(c1 / 10))', [-1, -4, -9]),
        ('arctanh(tanh(c2 / 10))', [-0.1, -0.2, -0.3]),
        ('expm1(0 * c0) + log1p(c0 - 1)', np.log([1, 10, 100])),
        ('exp2(c2) + square(c2)', [1.5, 4.25, 9.125]),
        ('sinc(0 * c0) + sinc(0.5 + 0 * c0)', [1 + 2 / np.pi] * 3),
        # 复数、符号与特殊函数
        ('angle(c2) + angle(c2, 1) + conj(c1)', [np.pi + 190, np.pi + 200, np.pi + 210]),
        ('copysign(c1, c2) + heaviside(c1 - 20, 0.5)', [-10, -19.5, -29]),
        ('fmax(c1, nan) + fmin(c2, nan)', [9, 18, 27]),  # fmax、fmin 遇 NaN 取另一个
        ('clip(c1, 15, inf)', [15, 20, 30]),
        ('erf(0 * c0) + erfc(0 * c0)', [1, 1, 1]),
        ('gamma(c1 / 10 + 1) + lgamma(c1 / 10 + 1)', [1, 2 + np.log(2), 6 + np.log(6)]),
        ('gamma(c2 + 1)', [nan, nan, nan]),              # 极点得 NaN，不报错
        ('gamma(200 + 0 * c0)', [np.inf] * 3),           # 溢出得 inf
        # 整列运算：累计、导数、积分、相位展开
        ('cumsum(c1) + cumprod(c0)', [11, 40, 1060]),
        ('derivative(c0**2, c0)', [11, 20, 110]),        # 中间点精确，两端一阶差分
        ('cumtrapz(c1, c0)', [0, 135, 2385]),            # 梯形累计积分，从 0 开始
        ('trapz(c1, c0)', [2385] * 3),
        ('unwrap(c1 * 0.6)', [6, 12 - 2 * np.pi, 18 - 4 * np.pi]),
        # 样品内统计的补充
        ('var(c1) + ptp(c1) + percentile(c1, 50)', [140, 140, 140]),
        ('sem(c1) * sqrt(3) + rms(c0 * 0 + 2) + prod(c0)', [1012, 1012, 1012]),
        ('cummax(c2) + cummin(c2)', [-2, -3, -4]),
        ('smooth(c1, 3) + smooth(c1)', [35, 40, 45]),   # 窗口默认 5，两端缩短
        ('unwrap(1) + c0', [2, 11, 101]),               # 写成一个数也行
        # 比较、逻辑与条件：结果是真假时存成 1、0
        ('10 <= c0 <= 50', [0, 1, 0]),                  # 链式比较
        ('(c1 == 20) + 2 * (c1 != 20)', [2, 1, 2]),
        ('c0 > 5 and c1 < 30 and c2 < 0', [0, 1, 0]),
        ('not (c0 > 5) or c1 > 25', [1, 0, 1]),
        ('xor(c0 > 5, c1 > 25)', [0, 1, 0]),
        ('where(c0 > 5, c1, nan)', [nan, 20, 30]),
        ('c1 * 2 if c0 < 50 else c1 * 3', [20, 40, 90]),
        ('where(c0 < 5 or c0 > 50, nan, c1)', [nan, 20, nan]),
        ('where(c2 > 0, log10(c2), nan)', [nan, nan, nan]),   # 没选中的分支也算，但不报错、不警告
        ('isinf(1 / (c0 - 1)) + 2 * isfinite(1 / (c0 - 1)) + 4 * isnan(c0)', [1, 2, 2]),
        ('(nan == c0) + 2 * (nan != c0)', [2, 2, 2]),   # NaN 参与比较按 NumPy：== 为假，!= 为真
    ]
    with warnings.catch_warnings():
        warnings.simplefilter('error')                  # 数值问题不发警告
        for text, expected in cases:
            np.testing.assert_allclose(run_formula(eis_dataset, text).data[:, 3], expected, err_msg=text)
    # 汇总跳过 NaN；全是 NaN 的样品裁完是 0 行，结果也是 0 行
    ds = DataSet()
    ds.expandata(DataSet().form_array(np.array([[0, 1], [1, nan], [2, 4]]), ['A'] * 2, ['t', 'V'], 0, repeat_times=2))
    ds.expandata(DataSet().form_array(np.full((3, 2), nan), ['B'] * 2, ['t', 'V'], 1, repeat_times=2))
    out = run_formula(ds, 'c1 / max(c1)')
    np.testing.assert_allclose(out.data[:, 2], [0.25, nan, 1])
    np.testing.assert_allclose(run_formula(ds, 'c1 - last(c1)').data[:, 2], [-3, nan, 0])    # last 是最后一个有效值
    np.testing.assert_allclose(run_formula(ds, 'where(isnan(c1), 0, c1)').data[:, 2], [1, 0, 4])   # 填补缺测
    # 函数的第二个参数写得不对：报库自己的错误
    calls = [   # (公式, 键)
        ('round(c1, 1.5)', 'formula.argument_integer'),
        ('round(c1, c2)', 'formula.argument_integer'),
        ('round(c1, 309)', 'formula.argument_digits'),           # 超出浮点能表示的小数位（NumPy 会得 NaN，太大还很慢）
        ('round(c1, -1000000000)', 'formula.argument_digits'),
        ('smooth(c1, 2.5)', 'formula.argument_integer'),
        ('angle(c1, c2)', 'formula.argument_scalar'),
        ('percentile(c1, 150)', 'formula.argument_percent'),
        ('percentile(c1, c2)', 'formula.argument_percent'),
    ]
    for text, key in calls:
        with raises_key(PlotlibValueError, key):
            run_formula(eis_dataset, text)
    with raises_key(PlotlibValueError, 'compute.smooth_window'):
        run_formula(eis_dataset, 'smooth(c1, 4)')
    # 百分位数只收实数，沿样品、跨样品都一样；按复数存的实数列（c0）照算
    z = DataSet()
    for sample in (0, 1):
        z.expandata(DataSet().form_array(np.array([[0, 1 + sample], [2, 3 + 1j]]), ['Z'] * 2, ['t', 'z'], sample,
                                         repeat_times=2))
    for formula, expected in (('percentile(c{}, 50)', [1, 1]), ([('v', 'percentile(c{}, 50)', 'all')], [0, 2])):
        def on(channel):
            if isinstance(formula, str):
                return formula.format(channel)
            return [(name, text.format(channel), layer) for name, text, layer in formula]
        np.testing.assert_allclose(run_formula(z, on(0), x='index').data[:, -1], expected)
        with raises_key(PlotlibTypeError, 'formula.argument_complex', name='percentile', index=1):
            run_formula(z, on(1), x='index')
    assert np.isnan(out.data[:, 3:]).all() and out.sample_idx == [0, 0, 0, 1, 1, 1]
    # 用到选区外的通道：指出样品和通道
    with raises_key(PlotlibKeyError, 'compute.channel_not_selected', sample=0, channel=0):
        run_formula(select(eis_dataset, ZS_RE), 'c1 / c0')
    assert eis_dataset.data.shape == (3, 9)


def test_formula_filters_match_butterworth():
    """公式里的滤波函数 lowpass、highpass、bandpass 同 butterworth（阶数可省、默认 4）；截止频率和阶数要是一个数，
    阶数要是整数；超出奈奎斯特频率等参数错误照样报库的错误。"""
    t = np.linspace(0, 2, 2001)
    y = np.sin(2 * np.pi * t) + 0.5 * np.sin(2 * np.pi * 20 * t) + 0.25 * np.sin(2 * np.pi * 200 * t)
    ds = DataSet().form_array(np.column_stack([t, y]), ['A'] * 2, ['t(s)', 'y(V)'], 0, repeat_times=2)
    cases = [   # (公式, 对应的 butterworth 参数)
        ('lowpass(c1, c0, 5)', {'cutoff': 5}),
        ('highpass(c1, c0, 60, 2)', {'kind': 'highpass', 'cutoff': 60, 'order': 2}),
        ('bandpass(c1, c0, 5, 60)', {'kind': 'bandpass', 'cutoff': (5, 60)}),
        ('bandpass(c1, c0, 5, 60, 3) - lowpass(c1, c0, 5, 1)', None),
    ]
    for text, kwargs in cases:
        if kwargs is None:
            expected = (butterworth(y, x=t, kind='bandpass', cutoff=(5, 60), order=3)
                        - butterworth(y, x=t, cutoff=5, order=1))
        else:
            expected = butterworth(y, x=t, **kwargs)
        np.testing.assert_allclose(run_formula(ds, text).data[:, 2], expected, atol=1e-12, err_msg=text)
    calls = [   # (公式, 错误类型, 键)
        ('lowpass(c1, c0, c1)', PlotlibValueError, 'formula.argument_scalar'),
        ('bandpass(c1, c0, 5, c0)', PlotlibValueError, 'formula.argument_scalar'),
        ('lowpass(c1, c0, 5, 2.5)', PlotlibValueError, 'formula.argument_integer'),
        ('lowpass(c1, c0, 600)', PlotlibValueError, 'compute.filter_nyquist'),
        ('bandpass(c1, c0, 60, 5)', PlotlibValueError, 'compute.filter_cutoff'),
        ('highpass(c1, c0, 5, 0)', PlotlibValueError, 'compute.filter_order'),
        ('lowpass(c1, c0 * 0, 5)', PlotlibValueError, 'compute.filter_x_monotonic'),
    ]
    for text, error, key in calls:
        with raises_key(error, key):
            run_formula(ds, text)


def test_formula_onset_aligns_samples():
    """公式里的 onset(y, x[, 平滑, 窗口, 阈值]) 得起始点的 x（一个数，同 onset 的默认算法 integral，后三个参数
    依次是 smooth、window、threshold），配合分行公式把各样品按起点对齐；尺度参数要是一个数；常数信号得 NaN。"""
    ds = DataSet()
    for k, start in enumerate((0.6, 0.9)):
        t = np.linspace(0, 2, 2001)
        y = (t >= start) * 1.0 + 0.02 * np.random.default_rng(k).standard_normal(t.size)
        ds.expandata(DataSet().form_array(np.column_stack([t, y]), [f'S{k}'] * 2, ['t(s)', 'y(V)'], k,
                                          repeat_times=2))
    scaled = 'onset(c1, c0, 0.161, 0.025, 25)'
    t = np.linspace(0, 2, 2001)
    expected = [onset(ds.data[:, column], x=t, smooth=0.161, window=0.025, threshold=25)[0] for column in (1, 3)]
    found = run_formula(ds, scaled).data[0, [2, 5]]
    np.testing.assert_allclose(found, expected)
    np.testing.assert_allclose(found, [0.6, 0.9], atol=0.04)    # 默认定位在阶跃上早约 1/4 个平滑窗口
    aligned = run_formula(ds, [('t0', scaled), ('t', 'c0 - t0')], outputs=['t'])
    np.testing.assert_allclose(aligned.data[0, [2, 5]], [-v for v in expected])
    flat = DataSet().form_array(np.column_stack([np.arange(100.0), np.zeros(100)]), ['A'] * 2, ['t', 'y'], 0,
                                repeat_times=2)
    assert np.isnan(run_formula(flat, 'onset(c1, c0)').data[:, 2]).all()
    with raises_key(PlotlibValueError, 'formula.argument_scalar', name='onset', index=3):
        run_formula(ds, 'onset(c1, c0, c0)')


def test_peak_and_baseline_functions():
    """用数组算子核对扣基线与四个取峰函数，覆盖无峰、单侧无限区间和分层汇总。

    下限可用 -inf，上限可用 inf。边界方向写反时必须报错，避免无意扩大搜索范围。
    """
    x = np.linspace(0, 100, 2001)
    ds = DataSet()
    for k, tall in enumerate((3.0, 5.0)):               # 30 处的高峰和 70 处的宽矮峰，叠在弯曲的背景上
        y = tall * np.exp(-(x - 30) ** 2 / 8) + 2 * np.exp(-(x - 70) ** 2 / 50) + 1e-4 * x ** 2
        ds.expandata(DataSet().form_array(np.column_stack([x, y]), [f'S{k}'] * 2, ['x', 'y'], k, repeat_times=2))
    curves = [ds.data[:, 1], ds.data[:, 3]]
    for text, degree in (('subtract_baseline(c1, c0)', 2), ('subtract_baseline(c1, c0, 4)', 4)):
        found = run_formula(ds, text).data[:, [2, 5]]
        np.testing.assert_allclose(found, np.column_stack([y - baseline(y, x=x, degree=degree) for y in curves]))
    everything = [peak_table(y, x=x) for y in curves]
    np.testing.assert_allclose(run_formula(ds, 'peak_area(c1, c0)').data[0, [2, 5]], [table[0, 4] for table in everything])
    for column, name in ((1, 'peak_x'), (2, 'peak_height'), (3, 'peak_width'), (4, 'peak_area')):
        for given, span in (('', (None, None)), (', 50', (50, None)), (', 50, 90', (50, 90)), (', -inf, 50', (None, 50))):
            found = run_formula(ds, f'{name}(c1, c0{given})').data[0, [2, 5]]
            np.testing.assert_allclose(found, [peak_table(y, x=x, windows=[span])[0, column] for y in curves])
    np.testing.assert_allclose(run_formula(ds, 'peak_x(c1, c0)').data[0, [2, 5]], 30, atol=0.1)
    np.testing.assert_allclose(run_formula(ds, 'peak_x(c1, c0, 50)').data[0, [2, 5]], 70, atol=0.5)
    assert np.isnan(run_formula(ds, 'peak_height(c1, c0, 5, 15)').data[:, [2, 5]]).all()
    rows = [('h', 'peak_height(c1, c0)', 'sample'), ('d', 'max(h) - min(h)', 'all')]
    np.testing.assert_allclose(np.unique(run_formula(ds, rows, outputs=['d']).data[:, -1]), 2, atol=0.05)
    for text, error, key in (('peak_x(c1, c0, c0)', PlotlibValueError, 'formula.argument_scalar'),
                             ('peak_x(c1, c0, 60, 50)', PlotlibValueError, 'compute.span_order'),
                             ('peak_x(c1, c0, inf, 50)', PlotlibValueError, 'compute.span_order'),      # 无穷写反了
                             ('peak_x(c1, c0, 10, -inf)', PlotlibValueError, 'compute.span_order'),
                             ('peak_x(c1, c0, nan)', PlotlibValueError, 'compute.span_nan'),
                             ('subtract_baseline(c1, c0, 1.5)', PlotlibValueError, 'formula.argument_integer')):
        with raises_key(error, key):
            run_formula(ds, text)


def test_formula_index_gives_row_numbers():
    """index(y) 给出当前样品的行序号 0, 1, …（每个样品按自己的行数），代替 x 交给要 x 的函数：
    derivative(c1, index(c1)) 和按序号求导相同，onset(c1, index(c1), …) 得行号；写成一个数时得 [0]。"""
    ds = DataSet()
    for k, rows in enumerate((5, 3)):
        y = np.arange(rows, dtype=float) ** 2
        ds.expandata(DataSet().form_array(np.column_stack([np.zeros(rows), y]), [f'S{k}'] * 2, ['t(s)', 'y(V)'], k,
                                          repeat_times=2))
    out = run_formula(ds, 'index(c1)')
    np.testing.assert_array_equal(out.data[:, 2], [0, 1, 2, 3, 4])
    np.testing.assert_array_equal(out.data[:3, 5], [0, 1, 2])
    assert np.isnan(out.data[3:, 5]).all()                                          # 样品 1 只有 3 行
    slope = run_formula(ds, 'derivative(c1, index(c1))')
    np.testing.assert_array_equal(slope.data[:, 2], derivative(np.arange(5.0) ** 2, x=np.arange(5.0)))
    assert run_formula(ds, 'index(max(c1))').data[0, 2] == 0
    t = np.linspace(0, 2, 2001)
    step = (t >= 0.6) * 1.0 + 0.02 * np.random.default_rng(0).standard_normal(t.size)
    one = DataSet().form_array(np.column_stack([t, step]), ['A'] * 2, ['t(s)', 'y(V)'], 0, repeat_times=2)
    found = run_formula(one, 'onset(c1, index(c1), 161, 25, 25)').data[0, 2]
    assert found == onset(step, x='index', smooth=161, window=25, threshold=25)[0] and found == round(found)


def test_formula_science_constants(eis_dataset):
    """``const.名字`` 查只读的科学常数表：数值和 scipy 一致，e 仍是自然常数，除此之外的属性写法都拒绝。"""
    constants = formula_constants()
    expected = {    # 定义值写死；补充的几个按定义由别的常数算出来核对
        'k': 1.380649e-23, 'e': 1.602176634e-19, 'h': 6.62607015e-34, 'N_A': 6.02214076e23, 'c': 299792458,
        'zero_Celsius': 273.15, 'milli': 1e-3, 'hour': 3600, 'R': constants['N_A'] * constants['k'],
        'F': constants['N_A'] * constants['e'], 'tau': 2 * np.pi,
        'mu_B': constants['e'] * constants['hbar'] / (2 * constants['m_e']),
        'mu_N': constants['e'] * constants['hbar'] / (2 * constants['m_p']),
        'a_0': constants['hbar'] / (constants['m_e'] * constants['c'] * constants['alpha']),
        'Z_0': constants['mu_0'] * constants['c'], 'Phi_0': constants['h'] / (2 * constants['e']),
        'G_0': 2 * constants['e'] ** 2 / constants['h'], 'R_K': constants['h'] / constants['e'] ** 2,
        'k_e': 1 / (4 * np.pi * constants['epsilon_0']),
    }
    for name, value in expected.items():
        np.testing.assert_allclose(constants[name], value, rtol=1e-8, err_msg=name)
    assert all(type(value) is np.float64 and np.isfinite(value) for value in constants.values())
    assert not {'find', 'value', 'physical_constants', 'convert_temperature', 'codata', 'inf', 'nan'} & set(constants)
    with pytest.raises(TypeError):
        constants['k'] = 1.0  # type: ignore[index]

    cases = [   # (公式, 样品 S0 的结果)
        ('c1 / const.milli', [1e4, 2e4, 3e4]),
        ('c1 + const.zero_Celsius', [283.15, 293.15, 303.15]),
        ('e + 0 * c1', [np.e] * 3),                             # 不带前缀的 e 还是自然常数
        ('const.e / 1e-19 + 0 * c1', [1.602176634] * 3),
        ('const.g / const.G * 1e-11 + 0 * c1', [constants['g'] / constants['G'] * 1e-11] * 3),    # 区分大小写
        ([('k', '2'), ('R', 'k * c1'), ('out', 'R * const.hour')], [72000, 144000, 216000]),      # 变量名不受影响
    ]
    for formula, result in cases:
        np.testing.assert_allclose(next(sample_views(run_formula(eis_dataset, formula)))[3], result, err_msg=str(formula))
    formula = parse_formula('c1 * const.k + const.c')
    assert (formula.channels, formula.default_title({1: 'T(K)'})) == ((1,), 'T(K) * const.k + const.c')

    rejected = [    # (公式, 键, 起, 止)
        ('c1 + const.nope', 'formula.const_unknown', 5, 15),
        ('const.K', 'formula.const_unknown', 0, 7),
        ('const.__class__', 'formula.const_unknown', 0, 15),
        ('const.__dict__', 'formula.const_unknown', 0, 14),
        ('const.physical_constants', 'formula.const_unknown', 0, 24),
        ('const.codata', 'formula.const_unknown', 0, 12),
        ("const.find('k')", 'formula.unsupported', 0, 15),
        ('const.convert_temperature(c1)', 'formula.unsupported', 0, 29),
        ('const.k()', 'formula.unsupported', 0, 9),
        ('const.k.real', 'formula.unsupported', 0, 12),
        ("const['k']", 'formula.unsupported', 0, 10),
        ('c0.real', 'formula.unsupported', 0, 7),
        ('pi.real', 'formula.unsupported', 0, 7),
        ('y.shape', 'formula.unsupported', 0, 7),
        ('1 + const', 'formula.const_name', 4, 9),              # 只写了前缀
        ('sin(const)', 'formula.const_name', 4, 9),
    ]
    for text, key, start, end in rejected:
        with raises_key(FormulaError, key, position=start + 1) as caught:
            parse_formula(text)
        assert isinstance(caught.value, FormulaError) and (caught.value.start, caught.value.end) == (start, end), text
    with raises_key(FormulaError, 'formula.variable_reserved') as caught:
        parse_formula([('const', '1')])
    assert isinstance(caught.value, FormulaError) and (caught.value.row, caught.value.field) == (1, 'variable')
    with raises_key(FormulaError, 'formula.const_name') as caught:
        parse_formula([('a', 'const')])
    assert isinstance(caught.value, FormulaError) and (caught.value.row, caught.value.field) == (1, 'expression')


def test_parse_formula_accepts_only_whitelist():
    """解析只放行数字、cN、pi、e、四则与乘方、正负号和函数表里的函数；报错是 FormulaError，带字符位置（从 0 起、左闭右开）。"""
    formula = parse_formula('c2 + c1 * c2')
    assert (formula.text, formula.channels) == ('c2 + c1 * c2', (1, 2))
    functions = formula_functions()
    assert (functions['sqrt'], functions['clip'], functions['round']) == ((1, 1), (3, 3), (1, 2))   # (最少, 最多)
    assert 'eval' not in functions
    cases = [   # (公式, 键, 起, 止)
        ('c1.tofile', 'formula.unsupported', 0, 9),             # 取属性
        ("__import__('os')", 'formula.function_unknown', 0, 10),
        ('open(c1)', 'formula.function_unknown', 0, 4),
        ('c1[0]', 'formula.unsupported', 0, 5),                 # 下标
        ("'abc'", 'formula.constant', 0, 5),                    # 字符串
        ('True + c1', 'formula.constant', 0, 4),                # bool 不算数
        ('1j * c1', 'formula.constant', 0, 2),                  # 复数常量不收
        ('c1 ^ 2', 'formula.caret', 0, 6),                      # 提示用 **
        ('c1 // 2', 'formula.unsupported', 0, 7),
        ('c1 in c2', 'formula.unsupported', 0, 8),
        ('c1 is not c2', 'formula.unsupported', 0, 12),
        ('c0 > 5 & c1 < 30', 'formula.bitwise', 5, 11),        # & 比 > 先算，提示用 and
        ('c1 | c2', 'formula.bitwise', 0, 7),
        ('~(c0 > 5)', 'formula.bitwise', 0, 9),
        ('lambda: 1', 'formula.unsupported', 0, 9),
        ('(c1 := 2)', 'formula.unsupported', 1, 8),             # 赋值表达式（海象运算符）
        ('max(c1)(c2)', 'formula.unsupported', 0, 11),          # 调用的不是函数名
        ('x + 1', 'formula.name_unknown', 0, 1),
        ('c01', 'formula.name_unknown', 0, 3),                  # 前导零不算通道号
        ('abs', 'formula.name_unknown', 0, 3),
        ('sqrt(c1, c2)', 'formula.function_args', 0, 12),
        ('sqrt(x=c1)', 'formula.function_args', 0, 10),        # 不收关键字参数
        ('sqrt(*c1)', 'formula.function_args', 0, 9),
        ('clip(c1, 0)', 'formula.function_args', 0, 11),       # clip 要 3 个参数
        ('round(c1, 1, 2)', 'formula.function_args', 0, 15),   # round 要 1~2 个
        ('  c1 + 电导', 'formula.name_unknown', 7, 9),           # 按字符算位置（不是字节），算上开头的空格
        ('(c1 +\n x)', 'formula.name_unknown', 7, 8),           # 跨行
        ('c1 # c99', 'formula.unsupported', 3, 4),              # 不收注释
        ('c1٢', 'formula.name_unknown', 0, 3),               # 通道号只认 ASCII 数字（阿拉伯-印地数字不算）
    ]
    for text, key, start, end in cases:
        with raises_key(FormulaError, key, position=start + 1) as caught:     # 报错文字里的位置从 1 数起
            parse_formula(text)
        error = caught.value
        assert isinstance(error, FormulaError) and (error.start, error.end) == (start, end), text
    for text in ('', '   '):
        with raises_key(PlotlibValueError, 'formula.empty'):
            parse_formula(text)
    with raises_key(FormulaError, 'formula.syntax', position=1) as caught:
        parse_formula('(c1')
    assert isinstance(caught.value, FormulaError) and caught.value.start == 0
    with raises_key(PlotlibTypeError, 'formula.type'):
        parse_formula(3)  # type: ignore[arg-type]


def test_parse_formula_limits_and_title():
    """长度、嵌套深度、节点数有上限；默认标题按词边界一次替换（c1 不误伤 c10，列标题里的 c2 不再替换）。"""
    def balanced(depth: int) -> str:
        return 'c1' if depth == 0 else f'({balanced(depth - 1)} + {balanced(depth - 1)})'

    cases = [   # (公式, 键)
        ('c1 + ' * 250 + 'c1', 'formula.too_long'),
        ('-' * 40 + 'c1', 'formula.too_complex'),              # 太深
        (balanced(7), 'formula.too_complex'),                  # 只有 8 层，但节点 255 个
    ]
    assert len(balanced(7)) <= 1000
    for text, key in cases:
        with raises_key(PlotlibValueError, key):
            parse_formula(text)
    assert parse_formula(balanced(6)).channels == (1,)          # 127 个节点、7 层：放行
    formula = parse_formula('c1 + c10 * c2')
    assert formula.channels == (1, 2, 10)
    assert formula.default_title({1: 'Ac2(V)', 10: 'B', 2: 'Z'}) == 'Ac2(V) + B * Z'
    full_width = parse_formula('  ｃ１ + c2  ')                # 全角「ｃ１」（中文输入法常见）按 c1 认
    assert full_width.channels == (1, 2)
    assert full_width.default_title({1: 'A', 2: 'Z'}) == 'A + Z'      # 换掉的是原文里的全角写法，首尾空白去掉
    multiline = parse_formula('(c1 /\n\t  max(c1))\n')                # 公式里的换行、连续空白折成一个空格，列标题原样
    assert multiline.default_title({1: 'Zs  (ohm)'}) == '(Zs  (ohm) / max(Zs  (ohm)))'


def test_formula_rows_run_in_order(eis_dataset):
    """核对逐行引用保留中间值类型，以及显式输出、末行默认输出、列标题与变量名规整。"""
    rows = [('base', 'first(c1)'), ('span', 'max(c1) - base'), ('norm', '(c1 - base) / span')]
    out = run_formula(eis_dataset, rows, outputs=['norm', 'span'])
    views = list(sample_views(out))
    assert [view.channels for view in views] == [(0, 1, 2, 3, 4)] * 3
    assert (out.names[3:5], out.units[3:5]) == (['S0_norm', 'S0_span'], ['norm', 'span'])
    for view, factor in zip(views, (1, 2, 3)):          # S1、S2 是 S0 的 2、3 倍：归一化相同，跨度成倍
        np.testing.assert_allclose(view[3], [0, 0.5, 1])
        np.testing.assert_allclose(view[4], [20 * factor] * 3)
    last = run_formula(eis_dataset, rows)
    assert (last.names[3], last.units[3], last.data.shape[1]) == ('S0_norm', 'norm', 12)
    assert run_formula(eis_dataset, rows, outputs='span', units='Δ(ohm)').units[3] == 'Δ(ohm)'
    one_row = run_formula(eis_dataset, [('z', 'sqrt(c1**2 + c2**2)')])
    np.testing.assert_allclose(one_row.data, run_formula(eis_dataset, 'sqrt(c1**2 + c2**2)').data)
    full_width = [('ｂａｓｅ', 'first(c1)'), ('d', 'c1 - base')]
    cases = [   # (各行, 输出, 样品 S0 的结果)
        ([('w', '3'), ('s', 'smooth(c1, w)')], 's', [15, 20, 25]),             # 单个数传给要整数的参数
        ([('pos', 'c2 < -1.5'), ('m', 'where(pos, c1, nan)')], 'm', [nan, 20, 30]),   # 真假值传给 where
        ([('pos', 'c2 < -1.5')], 'pos', [0, 1, 1]),                            # 输出真假值写成 1、0
        ([('k', '2'), ('k2', 'k * k'), ('v', 'c0 ** k2')], 'v', [1, 1e4, 1e8]),
        (full_width, 'd', [0, 10, 20]),                                        # 全角变量按 Python 规整
        (full_width, 'ｂａｓｅ', [10, 10, 10]),
    ]
    for formula, outputs, expected in cases:
        np.testing.assert_allclose(next(sample_views(run_formula(eis_dataset, formula, outputs=outputs)))[3],
                                   expected, err_msg=str(formula))
    assert run_formula(eis_dataset, full_width, outputs='ｂａｓｅ').names[3] == 'S0_base'
    with raises_key(PlotlibValueError, 'formula.label_rows'):
        run_formula(eis_dataset, rows, label='x')


def test_parse_formula_rows_checks_each_box():
    """逐一核对变量、表达式和输出诊断，位置包含一基行号与字段内的字符范围。"""
    rows = [('base', 'first(c2)'), ('ｓｐａｎ', ' max(c1) - base'), ('norm', '((c1 - base) /\n span)')]
    formula = parse_formula(rows, outputs=['norm', 'ｓｐａｎ'])
    assert (formula.rows, formula.variables, formula.outputs, formula.channels) == (
        tuple(rows), ('base', 'span', 'norm'), ('norm', 'span'), (1, 2))
    assert formula.text == 'base = first(c2)\nｓｐａｎ = max(c1) - base\nnorm = ((c1 - base) /\n span)'
    assert ast.dump(ast.parse(formula.text)) == ast.dump(ast.parse(
        'base = first(c2)\nspan = max(c1) - base\nnorm = ((c1 - base) /\n span)'))
    assert parse_formula(rows).outputs == ('norm',)                             # 不写输出取最后一行
    with raises_key(PlotlibValueError, 'formula.title_rows'):                  # 分行公式的标题是变量名，不拼原文
        formula.default_title({1: 'A', 2: 'B'})
    assert (parse_formula('c1').rows, parse_formula('c1').variables, parse_formula('c1').outputs) == ((), (), ())
    assert len(parse_formula([(f'v{i}', 'c1') for i in range(32)]).rows) == 32
    big = ' + '.join(f'({" + ".join(["c1"] * 10)})' for _ in range(10))       # 199 个节点，单行放行
    cases = [   # (各行, 输出, 键, 行, 框, 起, 止)
        ([('', 'c1')], None, 'formula.variable_empty', 1, 'variable', 0, 0),
        ([('  ', 'c1')], None, 'formula.variable_empty', 1, 'variable', 0, 2),
        ([('if', 'c1')], None, 'formula.variable_invalid', 1, 'variable', 0, 2),        # 关键字
        ([('True', 'c1')], None, 'formula.variable_invalid', 1, 'variable', 0, 4),
        ([('a.b', 'c1')], None, 'formula.variable_invalid', 1, 'variable', 0, 3),
        ([('1x', 'c1')], None, 'formula.variable_invalid', 1, 'variable', 0, 2),
        ([(' a b', 'c1')], None, 'formula.variable_invalid', 1, 'variable', 1, 4),
        ([('a # x', 'c1')], None, 'formula.variable_invalid', 1, 'variable', 0, 5),     # 注释会吞掉后面的表达式
        ([('(a)', 'c1')], None, 'formula.variable_invalid', 1, 'variable', 0, 3),
        ([('c1', 'c2')], None, 'formula.variable_reserved', 1, 'variable', 0, 2),
        ([('ｃ１', 'c2')], None, 'formula.variable_reserved', 1, 'variable', 0, 2),       # 全角规整后是 c1
        ([('y', 'c1')], None, 'formula.variable_reserved', 1, 'variable', 0, 1),
        ([('max', 'c1')], None, 'formula.variable_reserved', 1, 'variable', 0, 3),
        ([('pi', 'c1')], None, 'formula.variable_reserved', 1, 'variable', 0, 2),
        ([('a', 'c1'), ('ａ', 'c2')], None, 'formula.variable_duplicate', 2, 'variable', 0, 1),
        ([('a', 'c1'), ('b', 'a ^ 2')], None, 'formula.caret', 2, 'expression', 0, 5),
        ([('a', 'b + 1'), ('b', 'c1')], None, 'formula.variable_later', 1, 'expression', 0, 1),
        ([('a', 'a + 1')], None, 'formula.variable_later', 1, 'expression', 0, 1),     # 不能引用自己
        ([('a', 'zz')], None, 'formula.name_unknown_rows', 1, 'expression', 0, 2),
        ([('a', 'max + 1'), ('max', 'c1')], None, 'formula.name_unknown_rows', 1, 'expression', 0, 3),   # 后面写了函数名也不算变量
        ([('a', 'c1'), ('b', ' ')], None, 'formula.empty', 2, 'expression', 0, 1),
        ([('a', 'c1 + ' * 250 + 'c1')], None, 'formula.too_long', 1, 'expression', 0, 1252),
        ([('a', '-' * 40 + 'c1')], None, 'formula.too_complex', 1, 'expression', 0, 42),
        ([('a', '(c1')], None, 'formula.syntax', 1, 'expression', 0, 1),
        ([('a', big), ('b', big), ('c', big)], None, 'formula.rows_too_complex', 3, 'expression', 0, len(big)),
        ([('a', 'c1')], 'zz', 'formula.output_unknown', None, 'output', 0, 2),
        ([('a', 'c1')], ['a', ' ａ'], 'formula.output_duplicate', None, 'output', 1, 2),
        ([('a', 'c1')], 'a b', 'formula.output_invalid', None, 'output', 0, 3),
        ([('a', 'c1')], '', 'formula.output_invalid', None, 'output', 0, 0),
        ([('a', 'c1')], [], 'formula.outputs_empty', None, 'output', 0, 0),
    ]
    for formula, outputs, key, row, box, start, end in cases:
        with raises_key(FormulaError, key) as caught:
            parse_formula(formula, outputs=outputs)
        error = caught.value
        assert isinstance(error, FormulaError)
        assert (error.row, error.field, error.start, error.end) == (row, box, start, end), (formula, outputs)
    with raises_key(FormulaError, 'formula.variable_duplicate', name='a', first=1):
        parse_formula([('a', 'c1'), ('ａ', 'c2')])
    with raises_key(FormulaError, 'formula.variable_later', name='b', defined=2, position=1):
        parse_formula([('a', 'b + 1'), ('b', 'c1')])
    prefixes = [   # (各行或公式, 输出, 文字前缀的键和参数)
        ([('a', 'c1'), ('b', 'a ^ 2')], None, 'formula.in_expression', {'row': 2}),
        ([('if', 'c1')], None, 'formula.in_variable', {'row': 1}),
        ([('a', 'c1')], 'b', 'formula.in_output', {}),
    ]
    for formula, outputs, prefix, values in prefixes:
        with pytest.raises(FormulaError) as caught:
            parse_formula(formula, outputs=outputs)
        error = caught.value
        assert str(error) == tr(prefix, **values, message=tr(error.key, **error.values))
    with pytest.raises(FormulaError) as caught:
        parse_formula('c1 ^ 2')
    assert str(caught.value) == tr('formula.caret', **caught.value.values)    # 单个字符串的文字不变
    others = [   # (公式, 输出, 异常, 键)：不对应某一行某一框的错误
        ([], None, PlotlibValueError, 'formula.empty'),
        ([(f'v{i}', 'c1') for i in range(33)], None, PlotlibValueError, 'formula.too_many_rows'),
        ([('a',)], None, PlotlibTypeError, 'formula.row_type'),
        ([('a', 1)], None, PlotlibTypeError, 'formula.row_type'),
        ([('a', 'c1')], 5, PlotlibTypeError, 'formula.outputs_type'),
        ('c1', 'a', PlotlibValueError, 'formula.outputs_single'),
        (5, None, PlotlibTypeError, 'formula.type'),
    ]
    for formula, outputs, error_type, key in others:
        with raises_key(error_type, key):
            parse_formula(formula, outputs=outputs)  # type: ignore[arg-type]


def test_formula_y_applies_to_each_channel(eis_dataset):
    """
    公式里的 y 是「当前通道」，each 给出套用的通道，每个通道各算一遍：结果按 each 的顺序交错，每个通道依次给出各个输出；
    默认标题单个字符串把 y 换成通道标题，分行是「变量名(通道标题)」。y 和 each 要一起用，each 是不重复的通道号。
    """
    out = run_formula(eis_dataset, 'y - first(y)', each=[1, 2])
    view = next(sample_views(out))
    assert view.channels == (0, 1, 2, 3, 4)
    np.testing.assert_allclose(view[3], [0, 10, 20])
    np.testing.assert_allclose(view[4], [0, -1, -2])
    assert (out.names[3:5], out.units[3:5]) == (['S0_formula'] * 2, [f'{ZS_RE} - first({ZS_RE})',
                                                                     f'{ZS_IM} - first({ZS_IM})'])
    rows = [('base', 'first(y)'), ('d', 'y - base')]
    out = run_formula(eis_dataset, rows, outputs=['d', 'base'], each=[2, 1])
    assert out.names[3:7] == ['S0_d', 'S0_base'] * 2
    assert out.units[3:7] == [f'd({ZS_IM})', f'base({ZS_IM})', f'd({ZS_RE})', f'base({ZS_RE})']
    for view, factor in zip(sample_views(out), (1, 2, 3)):      # 每个（样品, 通道）各算各的
        for channel, expected in zip((3, 4, 5, 6), ([0, -1, -2], [-1] * 3, [0, 10, 20], [10] * 3)):
            np.testing.assert_allclose(view[channel], np.multiply(expected, factor))
    mixed = run_formula(eis_dataset, 'y / c0', each=np.int64(1))    # 一个通道号也行；y 和 cN 可以混用
    assert (next(sample_views(mixed))[3].tolist(), mixed.units[3]) == ([10, 2, 0.3], f'{ZS_RE} / Frequency(Hz)')
    assert run_formula(eis_dataset, 'y', each=[1, 2], units=['a', 'b']).units[3:5] == ['a', 'b']
    formula = parse_formula('y / c0')
    assert (formula.uses_y, formula.channels, parse_formula('c1').uses_y, parse_formula(rows).uses_y) == (
        True, (0,), False, True)
    assert formula.default_title({0: 'f', 2: 'Z'}, y=2) == 'Z / f'
    with raises_key(PlotlibKeyError, 'compute.channel_not_selected', sample=0, channel=2):
        run_formula(select(eis_dataset, ZS_RE), 'y', each=[2])
    cases = [   # (公式, each, 异常, 键)
        ('y', None, PlotlibValueError, 'formula.each_missing'),
        (rows, None, PlotlibValueError, 'formula.each_missing'),
        ('c1', [1], PlotlibValueError, 'formula.each_unused'),
        ('y', [], PlotlibValueError, 'formula.each_empty'),
        ('y', [1, np.int64(1)], PlotlibValueError, 'formula.each_duplicate'),
        ('y', [True], PlotlibTypeError, 'formula.each_type'),
        ('y', True, PlotlibTypeError, 'formula.each_type'),
        ('y', [1.0], PlotlibTypeError, 'formula.each_type'),
        ('y', 'c1', PlotlibTypeError, 'formula.each_type'),
        ('y', [-1], PlotlibKeyError, 'compute.channel_not_selected'),
    ]
    for text, each, error, key in cases:
        with raises_key(error, key):
            run_formula(eis_dataset, text, each=each)  # type: ignore[arg-type]


# ══════════════════════════════════════════════
# 分层公式：每个样品、每组、全部，以及逐层写法
# ══════════════════════════════════════════════
def _peaks(heights, *, rows=41, start=None) -> DataSet:
    """每个样品一个高斯峰，峰高和峰位都已知：通道 0 是 t，通道 1 是峰（峰位 2 + 样品号 / 10），通道 2 是它的 10 倍。"""
    data = DataSet()
    for sample, height in heights.items():
        t = np.arange(rows) / 10 + (0 if start is None else start.get(sample, 0))
        y = height * np.exp(-(t - 2 - sample / 10) ** 2)
        data.expandata(DataSet().form_array(np.column_stack([t, y, 10 * y]), [f'S{sample}'] * 3, ['t (s)', 'V', 'I'],
                                            sample, 3))
    return data


HEIGHTS = {0: 2.0, 1: 5.0, 2: 3.0, 3: 10.0, 4: 4.0, 5: 6.0}
PAIRS = {'A': {'num': [0, 1]}, 'B': {'num': [3, 2]}, 'C': {'num': [4, 5]}}      # B 组倒着写，顺序就是角色
STEPS = [('p', 'max(c1)'), ('d', 'g.s1.p - g.s0.p', 'group'), ('hi', 'max(d)', 'all'), ('lo', 'min(d)', 'all')]


def test_layered_formula_results_follow_finest_output():
    """各样品取最大值 → 组内做差 → 各组取最大最小；结果按输出里最细的一层组成，较粗的铺到每个成员。"""
    data = _peaks(HEIGHTS)
    groups = Group(data, PAIRS)
    top = run_formula(data, STEPS, outputs=['hi', 'lo'], groups=groups, all_name='全部')
    np.testing.assert_allclose(top.data, [[3, -7]])
    assert (top.names, top.units, top.sample_idx, top.father_idx) == (['全部'] * 2, ['hi', 'lo'], [0, 0], [-1, -1])
    each = run_formula(data, STEPS, outputs=['d', 'hi'], groups=groups)
    np.testing.assert_allclose(each.data, [[3, 3, -7, 3, 2, 3]])
    assert (each.names, each.sample_idx) == (['A', 'A', 'B', 'B', 'C', 'C'], [0, 0, 1, 1, 2, 2])
    full = run_formula(data, STEPS, outputs=['p', 'd', 'hi'], groups=groups)
    assert (full.data.shape, full.names[:6], full.units[3:6]) == ((41, 36), ['S0'] * 3 + ['S0_p', 'S0_d', 'S0_hi'],
                                                                 ['p', 'd', 'hi'])
    np.testing.assert_allclose(full.data[7, 3 * 6 + 3:4 * 6], [10, -7, 3])                 # 样品 3 在 B 组
    # 没有分组的「全部」：每个样品算一次；组里的样品重复时，全部里也只算一次
    np.testing.assert_allclose(run_formula(data, [('p', 'max(c1)'), ('m', 'mean(p)', 'all')]).data, [[5]])
    shared = Group(data, {'A': {'num': [0, 1]}, 'B': {'num': [1, 2]}})
    rows = [('p', 'max(c1)'), ('m', 'mean(p)', 'group'), ('every', 'mean(p)', 'all'), ('by_group', 'mean(m)', 'all')]
    out = run_formula(select(data, 'samples', [0, 1, 2]), rows, outputs=['every', 'by_group'], groups=shared)
    np.testing.assert_allclose(out.data, [[10 / 3, (3.5 + 4) / 2]])


def test_layered_formula_reduces_members_like_group_loop():
    """「每组」里的汇总逐行收掉成员，跳过 NaN，和手写的按组循环一致；first、x_at_max 对每个成员分别算。"""
    data = _peaks(HEIGHTS)
    data.data[5, 1] = nan                                       # 样品 0 中间缺一行
    data.data[9, [1, 4]] = nan                                  # 样品 0、1 都缺：这一行没有有效值
    data.data[11, 1] = np.inf
    data.data[12, [1, 4]] = [1e200, 3e200]                      # 直接平方会溢出
    data.update_attributes()
    groups = Group(data, PAIRS)
    members = {name: np.column_stack([view[1] for view in views]) for name, views in group_views(data, groups)}
    for name in sorted(MEMBER_REDUCTIONS):
        call = f'{name}(c1, 25)' if name == 'percentile' else f'{name}(c1)'
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            out = run_formula(data, [('v', call, 'group')], groups=groups, x=0)
            for index, table in enumerate(members.values()):
                rows = [DataSet().form_array(np.column_stack([np.zeros(2), row]), ['r'] * 2, ['i', 'v'], 0, 2)
                        for row in table]                       # 把一行的各成员当成一个样品的一列来汇总
                want = [run_formula(row, call).data[0, 2] for row in rows]
                np.testing.assert_allclose(out.data[:, 2 * index + 1], want, rtol=1e-12, err_msg=name)
    clean = _peaks(HEIGHTS)
    groups = Group(clean, PAIRS)
    out = run_formula(clean, [('avg', 'mean(c1)', 'group'), ('top', 'max(avg)', 'group'), ('start', 'mean(first(c1))', 'group'),
                              ('at', 'mean(x_at_max(c1, c0))', 'group'), ('gap', 'g1.avg - g0.avg', 'all')],
                      outputs=['avg', 'top', 'start', 'at', 'gap'], groups=groups, x=0)
    tables = {name: np.column_stack([view[1] for view in views]) for name, views in group_views(clean, groups)}
    average = {name: table.mean(axis=1) for name, table in tables.items()}
    assert out.units[:6] == ['t (s)', 'avg', 'top', 'start', 'at', 'gap'] and out.names[6] == 'B'
    np.testing.assert_allclose(out.data[:, 0], np.arange(41) / 10)
    np.testing.assert_allclose(out.data[:, 7], average['B'])
    np.testing.assert_allclose(out.data[0, 8:11], [average['B'].max(), tables['B'][0].mean(), 2.25])
    np.testing.assert_allclose(out.data[:, 5], average['B'] - average['A'])


def test_layered_formula_paths_reach_other_samples():
    """``s3.c1``、``g1.s0.c1``、``g.s0.c1`` 按样品号、组序号和组内位置取；``y`` 逐通道套用；默认标题只换最后一段。"""
    data = _peaks(HEIGHTS)
    groups = Group(data, PAIRS)
    column = {sample: data.data[:, 3 * sample + 1] for sample in HEIGHTS}
    out = run_formula(data, 'c1 - s3.c1', x=0)
    assert out.units[3] == 'V - s3.V' and out.names[3] == 'S0_formula' and out.sample_idx == [s for s in HEIGHTS for _ in range(4)]
    np.testing.assert_allclose(out.data[:, 4 * 5 + 3], column[5] - column[3])
    cases = [   # (表达式, 层, 单位 → 期望)
        ('c1 - g.s0.c1', 'sample', {0: 0 * column[0], 1: column[1] - column[0], 2: column[2] - column[3]}),
        ('c1 - mean(g.c1)', 'sample', {2: (column[2] - column[3]) / 2}),            # 减本组平均
        ('c1 / max(g1.s1.c1)', 'sample', {4: column[4] / column[2].max()}),
        ('g.s0.c1 + s5.c1', 'group', {1: column[3] + column[5]}),
        ('mean(g2.c1) - s0.c1', 'all', {0: (column[4] + column[5]) / 2 - column[0]}),
    ]
    for text, layer, wanted in cases:
        out = run_formula(data, [('v', text, layer)], groups=groups, x=0)
        positions = out.column_positions
        channel = 3 if layer == 'sample' else 1
        for unit, want in wanted.items():
            np.testing.assert_allclose(out.data[:, positions[(unit, channel)]], want, atol=1e-12, err_msg=text)
    both = run_formula(data, [('r', 'g.s1.y / g.s0.y', 'group')], each=[2, 1], groups=groups, x='index')
    assert both.units[:3] == ['index', 'r(I)', 'r(V)']
    np.testing.assert_allclose(both.data[:, 0], np.arange(41))
    np.testing.assert_allclose(both.data[:, 1], column[1] / column[0])
    traced = run_formula(data, 'y - s0.y', each=2, x=0)
    assert traced.father_idx[3] == 2 and traced.units[3] == 'I - s0.I'
    # 用到别的样品时，每个样品这一层的算法不变
    rows = [('b', 'first(c1)'), ('v', 'smooth(c1 - b, 3) if c0 > 1 else 0')]
    plain = run_formula(data, rows, outputs=['b', 'v'])
    layered = run_formula(data, [*rows, ('unused', '1', 'all')], outputs=['b', 'v'])
    np.testing.assert_array_equal(plain.data, layered.data)
    assert (plain.names, plain.units, plain.father_idx) == (layered.names, layered.units, layered.father_idx)


def test_per_sample_and_per_group_equal_separate_rows():
    """``per_sample``、``per_group`` 等于把括号里的式子单独写一行；能嵌套，也能在「每个样品」层取本组的值。"""
    data = _peaks(HEIGHTS)
    groups = Group(data, PAIRS)
    cases: list = [     # (一行的写法, 层, 分行的写法)
        ('mean(per_sample(max(c1)))', 'group', [('p', 'max(c1)'), ('r', 'mean(p)', 'group')]),
        ('max(per_group(max(g.s1.c1) - max(g.s0.c1)))', 'all', STEPS[:3]),
        ('max(per_group(mean(per_sample(max(c1)))))', 'all',
         [('p', 'max(c1)'), ('m', 'mean(p)', 'group'), ('r', 'max(m)', 'all')]),
        ('mean(per_sample(max(c1)))', 'all', [('p', 'max(c1)'), ('r', 'mean(p)', 'all')]),
        ('c1 - per_group(mean(c1))', 'sample', [('m', 'mean(c1)', 'group'), ('r', 'c1 - m')]),
        ('g1.s0.c1 - per_group(mean(c1))', 'group', [('m', 'mean(c1)', 'group'), ('r', 'g1.s0.c1 - m', 'group')]),
        ('per_sample(max(c1)) / 2', 'sample', [('r', 'max(c1) / 2')]),
    ]
    for text, layer, rows in cases:
        needed = groups if parse_formula(rows).uses_groups else None
        one = run_formula(data, [('r', text, layer)], groups=needed, x=0)
        many = run_formula(data, [*rows[:-1], ('r', *rows[-1][1:])], groups=needed, x=0)
        np.testing.assert_array_equal(one.data, many.data, err_msg=text)
        assert (one.names, one.units, one.sample_idx) == (many.names, many.units, many.sample_idx), text
    # 不分两步写时含义不同：先逐行取组内最大，再沿行平均
    direct, stepped = (run_formula(data, [('r', text, 'group')], groups=groups, x=0).data
                       for text in ('mean(max(c1))', 'mean(per_sample(max(c1)))'))
    np.testing.assert_allclose(stepped, [[3.5, 6.5, 5]])
    assert (direct < stepped).all()
    each = run_formula(data, 'max(y) / per_group(mean(per_sample(max(y))))', each=[2, 1], groups=groups)
    np.testing.assert_allclose([view[4][0] for view in sample_views(each)], [2 / 3.5, 5 / 3.5, 3 / 6.5, 10 / 6.5, 0.8, 1.2])


def test_ordered_functions_stay_in_their_own_batch():
    """第几个、前一个、累加都在成员自己那一批里排：样品在本组或全部样品里，组在全部组里，和写在哪一层无关。"""
    data = _peaks(HEIGHTS)
    groups = Group(data, PAIRS)                                 # A 0、1；B 3、2；C 4、5
    p = ('p', 'max(c1)')

    def per_sample(rows: list, **settings) -> dict[int, float]:
        output = run_formula(data, rows, **settings)
        return {view.id: view[3][0] for view in sample_views(output)}

    grouped = {'position(p)': [0, 1, 1, 0, 0, 1], 'previous(p)': [nan, 2, 10, nan, nan, 4],
               'running_sum(p)': [2, 7, 13, 10, 4, 10]}
    alone = {'position(p)': [0, 1, 2, 3, 4, 5], 'previous(p)': [nan, 2, 5, 3, 10, 4], 'running_sum(p)': [2, 7, 10, 20, 24, 30]}
    for wanted, given in ((grouped, groups), (alone, None)):
        for text, want in wanted.items():
            found = per_sample([p, ('r', text)], groups=given)
            np.testing.assert_allclose(list(found.values()), want, err_msg=text)
    cases = [   # (每行, 期望)：在粗的层里，每个成员仍数自己那一批
        ([p, ('r', 'sum(where(position(p) == 0, p))', 'all')], [[2 + 10 + 4]]),
        ([p, ('r', 'mean(where(position(p) > 0, p))', 'group')], [[5, 3, 6]]),
        ([p, ('r', 'max(p - previous(p))', 'group')], [[3, -7, 2]]),
        ([p, ('m', 'mean(p)', 'group'), ('r', 'max(m - previous(m))', 'all')], [[3]]),      # 3.5、6.5、5
        ([p, ('m', 'mean(p)', 'group'), ('r', 'running_sum(m) + 100 * position(m)', 'group')], [[3.5, 110, 215]]),
    ]
    for rows, want in cases:
        np.testing.assert_allclose(run_formula(data, rows, groups=groups).data, want, err_msg=str(rows))
    m = [p, ('m', 'mean(p)', 'group'), ('r', 'previous(m)')]                                # 样品取本组的前一组
    np.testing.assert_allclose(list(per_sample(m, groups=groups).values()), [nan, nan, 3.5, 3.5, 6.5, 6.5])

    shared = Group(data, {'A': {'num': [0, 1]}, 'B': {'num': [1, 2]}})                      # 同时在两组：按这一行的组排
    np.testing.assert_allclose(run_formula(data, [p, ('r', 'sum(p * position(p))', 'group')], groups=shared).data, [[5, 3]])
    with raises_key(PlotlibValueError, 'formula.sample_in_groups', sample=1):
        run_formula(select(data, 'samples', [0, 1, 2]), [p, ('r', 'position(p)')], groups=shared)


def test_ordered_functions_on_curves_and_gaps():
    """曲线：第一条全是 NaN、行和 X 不变；累加逐行进行，跳过 NaN；X 对不上时指出是哪两个。"""
    data = _peaks(HEIGHTS)
    data.data[5, 4] = nan                                       # 样品 1 缺一行
    data.update_attributes()
    column = {sample: data.data[:, 3 * sample + 1] for sample in HEIGHTS}
    chosen = select(data, 'samples', [0, 1, 2])
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        out = run_formula(chosen, [('d', 'c1 - previous(c1)'), ('t', 'running_sum(c1)')], outputs=['d', 't'], x=0)
    steps = {view.id: view for view in sample_views(out)}
    assert np.isnan(steps[0][3]).all() and out.data.shape == (41, 15)
    np.testing.assert_allclose(steps[2][3], column[2] - column[1])
    np.testing.assert_allclose(steps[1][4], column[0] + column[1])                          # 自己缺的那一行仍缺
    np.testing.assert_allclose(steps[2][4], column[0] + np.nan_to_num(column[1]) + column[2])
    np.testing.assert_allclose(run_formula(data, [('p', 'where(max(c1) > 2.5, max(c1))'), ('n', 'count(p)', 'all'),
                                                  ('s', 'max(running_sum(p))', 'all')], outputs=['n', 's']).data, [[5, 28]])
    moved = _peaks(HEIGHTS)
    moved.data[:, 3] += 1                                       # 样品 1 的 X 整体偏移
    moved.update_attributes()
    for text in ('c1 - previous(c1)', 'running_sum(c1)'):
        with raises_key(PlotlibValueError, 'formula.x_mismatch') as caught:
            run_formula(moved, text, x=0)
        assert {caught.value.values['first'], caught.value.values['second']} == {
            tr('formula.owner_sample', sample=0), tr('formula.owner_sample', sample=1)}
    assert run_formula(moved, 'c1 - previous(c1)', x=0, x_tolerance=1).num_samples == 6


def test_count_and_short_where():
    """``count`` 数有效值，给条件时数成立的个数；``where`` 不写第三个参数时得 NaN。"""
    data = _peaks(HEIGHTS)
    data.data[5, 1] = nan
    data.update_attributes()
    groups = Group(data, PAIRS)
    rows = [('p', 'max(c1)'), ('ok', 'p > 3'), ('a', 'count(p)', 'group'), ('b', 'count(p > 3)', 'group'),
            ('c', 'count(ok)', 'group'), ('d', 'mean(where(p > 3, p))', 'group'), ('f', 'count(where(p > 99, p))', 'group')]
    out = run_formula(data, rows, outputs=['a', 'b', 'c', 'd', 'f'], groups=groups)
    np.testing.assert_allclose(out.data.reshape(3, 5), [[2, 1, 1, 5, 0], [2, 1, 1, 10, 0], [2, 2, 2, 5, 0]])
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        lines = run_formula(data, [('n', 'count(c1)', 'group'), ('k', 'count(c1 > 1)', 'group')], outputs=['n', 'k'],
                            groups=groups, x=0)
        assert run_formula(data, 'count(c1)').data[0, 3] == 40
    np.testing.assert_allclose(lines.data[:, 1], np.where(np.arange(41) == 5, 1, 2))
    np.testing.assert_allclose(lines.data[:, 2], (data.data[:, [1, 4]] > 1).sum(axis=1))


def test_formula_catalog_describes_every_function():
    """清单和 `formula_functions` 一致；每个示例都能算；能跨成员汇总的恰好是真能汇总的那些。"""
    data = _peaks(HEIGHTS)
    groups = Group(data, PAIRS)
    catalog = formula_catalog()
    assert {name: (info.required, len(info.parameters)) for name, info in catalog.items()} == formula_functions()
    order = [info.category for info in catalog.values()]
    assert list(dict.fromkeys(order)) == [item for index, item in enumerate(order) if index == 0 or item != order[index - 1]]
    for name, info in catalog.items():
        assert name == info.name and f'{name}(' in info.example
        parsed = parse_formula(info.example)
        across = {call: catalog[call].across for *_, call in parsed.member_calls}
        assert set(across) == ({name} if info.across else set()) and parsed.uses_groups == (info.across == 'group')
        run_formula(data, info.example, x=0, groups=groups if info.across == 'group' else None)
        if info.across is None:
            text = info.example.replace('c0', 'g.c0').replace('c1', 'g.c1')
            try:                                                # 每组一行、用整组的值：能汇总的才得一个结果
                parse_formula([('r', text, 'group')])
            except FormulaError as error:
                assert error.key == 'formula.members_left' and not info.reduces, name
            else:
                assert info.reduces, name


def test_member_functions_report_mistakes():
    """遍历和成员次序函数写错时标出那一段；没有要汇总的成员时也不能乱用。"""
    p = ('p', 'max(c1)')
    cases = [   # (最后一行的表达式, 层, 键, 标出的一段)
        ('mean(per_sample(max(c1) + nope))', 'group', 'formula.name_unknown_rows', 'nope'),
        ('mean(per_group(c1))', 'all', 'formula.per_left', 'c1'),
        ('per_sample(p)', 'group', 'formula.members_left', 'per_sample(p)'),
        ('mean(per_group(max(p)) + p)', 'all', 'formula.members_mixed', 'per_group(max(p)) + p'),
        ('per_sample(p, 1)', 'sample', 'formula.function_args', 'per_sample(p, 1)'),
        ('previous(p + 1)', 'sample', 'formula.ordered_name', 'p + 1'),
        ('previous(g.p)', 'sample', 'formula.ordered_name', 'g.p'),
        ('position(pi)', 'sample', 'formula.ordered_name', 'pi'),
        ('position(whole)', 'sample', 'formula.ordered_name', 'whole'),
        ('previous(later)', 'sample', 'formula.name_unknown_rows', 'later'),
        ('previous(p)', 'group', 'formula.members_left', 'previous(p)'),
    ]
    for text, layer, key, marked in cases:
        with raises_key(FormulaError, key) as caught:
            parse_formula([p, ('whole', 'max(p)', 'all'), ('r', text, layer)])
        error = caught.value
        assert isinstance(error, FormulaError) and error.row == 3 and text[error.start:error.end] == marked, text
    parsed = parse_formula([p, ('r', 'p - previous(p)'), ('t', 'mean(per_group(max(p)))', 'all')])
    assert parsed.member_calls == ((2, 4, 15, 'previous'), (3, 5, 22, 'per_group'))
    assert (parsed.uses_order, parsed.uses_groups, parsed.layered) == (True, True, True)
    alone = parse_formula('c1 - previous(c1)')
    assert alone.member_calls == ((None, 5, 17, 'previous'),) and (alone.uses_order, alone.uses_groups) == (True, False)


def test_layered_formula_checks_x_only_for_curves():
    """几条曲线放在一起算时 X 要完全一致，只用数时不核对；只输出每组曲线时各组的 X 可以不同。"""
    data = _peaks(HEIGHTS, start={2: 0.5, 3: 0.5})              # B 组和别的组差半秒，组内一致
    groups = Group(data, PAIRS)
    average = [('avg', 'mean(c1)', 'group')]
    out = run_formula(data, average, groups=groups, x=0)
    np.testing.assert_allclose(out.data[0, ::2], [0, 0.5, 0])
    np.testing.assert_allclose(run_formula(data, [('p', 'max(c1)'), ('d', 's3.p - s0.p', 'all')]).data, [[8]])
    run_formula(data, 'c1 - s3.c1', x='index')                  # 按行序号只要行数相同
    mismatched: list = [
        ('c1 - s3.c1', '样品 0', '样品 3'),
        ([*average, ('v', 'g1.avg - g0.avg', 'all')], "分组 'B'", "分组 'A'"),
        ([*average, ('v', 'mean(avg)', 'all')], "分组 'A'", "分组 'B'"),
        ([('v', 's3.c1')], '样品 0', '样品 3'),                  # 直接写进别的样品的结果也要核对
        ([('ref', 'g0.s0.c1', 'all'), ('v', 'c1 - ref')], '样品 2', '样品 0'),
    ]
    language, i18n._language = i18n._language, 'zh-CN'
    try:
        for formula, first, second in mismatched:
            uses: dict = {} if formula == 'c1 - s3.c1' or formula[0][0] == 'v' else {'groups': groups}
            with raises_key(PlotlibValueError, 'formula.x_mismatch', first=first, second=second):
                run_formula(data, formula, x=0, **uses)
            with raises_key(PlotlibValueError, 'formula.x_needed'):
                run_formula(data, formula, **uses)
    finally:
        i18n._language = language
    with raises_key(PlotlibValueError, 'formula.x_output'):
        run_formula(data, [('v', 's3.c1', 'all')])
    longer = _peaks({0: 1.0}).expandata(_peaks({1: 1.0}, rows=30))
    late = _peaks({0: 1.0}).expandata(_peaks({1: 1.0}))
    late.data[4, late.column_positions[(1, 0)]] += 0.25         # 只有第 5 行不同
    changed = [late.data[4, late.column_positions[(sample, 0)]].item() for sample in (0, 1)]
    short_x = longer.data[:, longer.column_positions[(0, 0)]]
    low, high = np.nanmin(short_x), np.nanmax(short_x)
    i18n._language = 'zh-CN'
    try:                                                        # 报错写明差在哪：行数和范围，或第一处不同的行
        for uneven, x, parts in ((longer, 'index', ['有 30 行，X 从 0 到 29']),
                                 (longer, 0, [f'X 从 {low:.6g} 到 {high:.6g}', '样品 1 有 30 行']),
                                 (late, 0, ['第 5 行', f'{changed[0]!r} 和 {changed[1]!r}'])):
            with raises_key(PlotlibValueError, 'formula.x_mismatch') as caught:
                run_formula(uneven, 'c1 - s1.c1', x=x)  # type: ignore[arg-type]
            assert all(part in str(caught.value) for part in parts), str(caught.value)
    finally:
        i18n._language = language
    with raises_key(PlotlibTypeError, 'compute.operation_x_type'):
        run_formula(data, 'c1 - s3.c1', x=1.5)  # type: ignore[arg-type]


def test_x_tolerance_decides_how_curves_are_matched():
    """X 核对的三种情形：0（默认）只容许舍入误差，给一个数时每行最多差这么多、正好差这么多也算，None 只要行数相同；
    结果用第一条曲线的 X。行数不同时都报错；不核对时可以不给 X。NaN 只和 NaN 相同。误差写错时报错。"""
    data = _peaks(HEIGHTS, start={1: 0.01})                     # 样品 1 的 X 整体晚 0.01
    x = data.column_positions[(0, 0)], data.column_positions[(1, 0)]
    average = [('avg', 'mean(c1)', 'all')]
    pair = select(data, 'samples', [0, 1])
    expected = (data.data[:, x[0] + 1] + data.data[:, x[1] + 1]) / 2
    for tolerance, fits in ((0, False), (0.0099, False), (0.01, True), (1, True), (None, True)):
        if fits:
            found = run_formula(pair, average, x=0, x_tolerance=tolerance)
            np.testing.assert_allclose(found.data, np.column_stack([data.data[:, x[0]], expected]))
        else:
            with raises_key(PlotlibValueError, 'formula.x_mismatch') as caught:
                run_formula(pair, average, x=0, x_tolerance=tolerance)
            assert '0.01' in str(caught.value)                  # 报错里写最大相差多少，照着填就行
    np.testing.assert_allclose(run_formula(pair, 'c1 - s0.c1', x_tolerance=None).data[:, -1],
                               data.data[:, x[1] + 1] - data.data[:, x[0] + 1])

    rounded = _peaks(HEIGHTS)
    rounded.data[:, x[1]] = (rounded.data[:, x[1]] + 0.7) - 0.7         # 只差舍入误差：默认就能算
    assert not np.array_equal(rounded.data[:, x[0]], rounded.data[:, x[1]])
    run_formula(rounded, average, x=0)
    rounded.data[5, x[1]] = np.nan
    for tolerance in (0, 10):
        with raises_key(PlotlibValueError, 'formula.x_mismatch'):
            run_formula(rounded, average, x=0, x_tolerance=tolerance)
    rounded.data[5, ::3] = np.nan
    run_formula(rounded, average, x=0)

    longer = _peaks({0: 1.0}).expandata(_peaks({1: 1.0}, rows=30))
    for x_from in (0, None):
        with raises_key(PlotlibValueError, 'formula.x_mismatch') as caught:
            run_formula(longer, 'c1 - s1.c1', x=x_from, x_tolerance=None)
        assert '41' in str(caught.value) and '30' in str(caught.value)
    for value, error, key in (('1', PlotlibTypeError, 'formula.x_tolerance_type'),
                              (True, PlotlibTypeError, 'formula.x_tolerance_type'),
                              (-1, PlotlibValueError, 'formula.x_tolerance_value'),
                              (np.nan, PlotlibValueError, 'formula.x_tolerance_value'),
                              (np.inf, PlotlibValueError, 'formula.x_tolerance_value')):
        with raises_key(error, key):
            run_formula(data, average, x=0, x_tolerance=value)  # type: ignore[arg-type]


def test_layered_formula_reports_mistakes():
    """层、逐层写法和分组写得不对都报错，能指出位置的带行和字符位置。"""
    formula = parse_formula(STEPS)
    assert (formula.layers, formula.layered, formula.uses_groups) == (('sample', 'group', 'all', 'all'), True, True)
    assert formula.rows[1] == ('d', 'g.s1.p - g.s0.p')
    plain, other = parse_formula('c1'), parse_formula('c1 - s3.c2')
    assert (plain.layered, other.layered, other.uses_groups, other.channels) == (False, True, False, (1, 2))
    assert parse_formula([('g', 'c1'), ('s1', 'g + 1')]).variables == ('g', 's1')            # 旧公式里的名字照旧能用
    assert other.paths == ((None, 5, 10, 'sample'),) and plain.paths == ()                    # 每处写法在哪、从哪层写起
    assert formula.paths == ((2, 0, 6, 'group'), (2, 9, 15, 'group'))
    p, d = ('p', 'max(c1)'), ('d', 'mean(c1)', 'group')
    cases: list = [   # (公式, 键, 行, 起, 止)
        ('s3', 'formula.path_incomplete', None, 0, 2),
        ('c1 - g1.s0', 'formula.path_incomplete', None, 5, 10),
        ('s3.s1', 'formula.path_name', None, 0, 5),
        ('s3.foo', 'formula.path_name', None, 0, 6),
        ('s3.c1.real', 'formula.unsupported', None, 0, 10),
        ([p, ('v', 's1.w'), ('w', '1')], 'formula.variable_later', 2, 0, 4),
        ([('v', ' c1 * 2', 'group')], 'formula.members_left', 1, 0, 7),
        ([p, d, ('v', 'mean(p) + mean(p * d)', 'all')], 'formula.members_mixed', 3, 15, 20),
        ([('v', 'c1 - g1.c1', 'group')], 'formula.members_mixed', 1, 0, 10),
        ([p, ('v', 'percentile(p, p)', 'group')], 'formula.members_mixed', 2, 0, 16),
        ([('v', 'g.s0.c1', 'all')], 'formula.path_own_group', 1, 0, 7),
        ([d, ('v', '1 + g.s0.d', 'group')], 'formula.path_layer', 2, 4, 10),
        ([('a', '1', 'all'), ('v', 'g1.a')], 'formula.path_layer', 2, 0, 4),
        ([('g', 'c1'), ('v', 's2.c1')], 'formula.variable_path', 1, 0, 1),
        ([('s1', 'c1'), d], 'formula.variable_path', 1, 0, 2),
    ]
    for text, key, row, start, end in cases:
        with raises_key(FormulaError, key) as caught:
            parse_formula(text)
        error = caught.value
        assert isinstance(error, FormulaError) and (error.row, error.start, error.end) == (row, start, end), text
        assert str(error)                                       # 每条文字的占位符都给全了
    with raises_key(PlotlibValueError, 'formula.row_layer', row=1, value='row'):
        parse_formula([('a', '1', 'row')])
    with raises_key(PlotlibTypeError, 'formula.row_type', row=1):
        parse_formula([('a', '1', 'all', 'x')])

    data = _peaks(HEIGHTS)
    groups = Group(data, PAIRS)
    places: list = [   # (公式, 键, 行, 起, 止)
        ('c1 - s9.c1', 'formula.path_sample', None, 5, 10),
        ('g3.s0.c1', 'formula.path_group', None, 0, 8),
        ([p, ('v', 'g.s2.p', 'group')], 'formula.path_member', 2, 0, 6),
    ]
    for text, key, row, start, end in places:
        with raises_key(FormulaError, key) as caught:
            run_formula(data, text, groups=None if key == 'formula.path_sample' else groups, x=0)
        error = caught.value
        assert isinstance(error, FormulaError) and (error.row, error.start, error.end) == (row, start, end), text
    with raises_key(PlotlibValueError, 'formula.groups_missing'):
        run_formula(data, STEPS)
    with raises_key(PlotlibValueError, 'formula.groups_missing'):
        run_formula(data, STEPS, groups=Group(data, {}))
    with raises_key(PlotlibValueError, 'formula.groups_unused'):
        run_formula(data, 'c1', groups=groups)
    with raises_key(PlotlibTypeError, 'formula.groups_type'):
        run_formula(data, STEPS, groups=PAIRS)  # type: ignore[arg-type]
    with raises_key(PlotlibValueError, 'compute.group_samples_missing', group='B', missing=[3]):
        run_formula(select(data, 'samples', [0, 1, 2]), STEPS, groups=groups)
    with raises_key(PlotlibValueError, 'formula.sample_ungrouped', sample=2):
        run_formula(data, 'c1 - g.s0.c1', groups=Group(data, {'A': {'num': [0, 1]}}), x=0)
    twice = Group(data, {'A': {'num': [0, 1]}, 'B': {'num': [1, 2, 3, 4, 5]}})
    with raises_key(PlotlibValueError, 'formula.sample_in_groups', sample=1, groups=['A', 'B']):
        run_formula(data, 'c1 - g.s0.c1', groups=twice, x=0)
    with raises_key(PlotlibKeyError, 'compute.channel_not_selected', sample=3, channel=1):
        run_formula(select(data, 'I'), 'c2 - s3.c1', x=0)


def test_formula_extreme_positions_and_gaps():
    """``x_at_max``、``x_at_min`` 给极值所在行的 x：跳过 NaN，并列取第一行，全空得 NaN。缺测提醒只列真正用到的列。"""
    y = np.array([nan, 3., 7., nan, 7., -1.])
    table = np.column_stack([np.arange(6) * 2., y, np.full(6, nan)])
    data = DataSet().form_array(table, ['A'] * 3, ['t', 'V', 'I'], 0, 3)
    rows = [('hi', 'x_at_max(c1, c0)'), ('lo', 'x_at_min(c1, c0)'), ('none', 'x_at_max(c2, c0)')]
    with pytest.warns(PlotlibWarning):
        out = run_formula(data, rows, outputs=['hi', 'lo', 'none'])
    np.testing.assert_array_equal(out.data[0, 3:], [4, 10, nan])

    data = _peaks({0: 1.0, 1: 2.0})
    data.data[5, [1, 4, 5]] = nan
    data.update_attributes()
    with pytest.warns(PlotlibWarning) as caught:
        run_formula(data, 'c2 / max(s1.c1)')
    messages = [item.message for item in caught if isinstance(item.message, PlotlibWarning)]
    assert [message.values['gaps'] for message in messages] == [((1, 1, 1), (1, 2, 1))]        # 样品 0 的通道 1 没用到
