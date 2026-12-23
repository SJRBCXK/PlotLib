"""验证公式：解析只放行白名单里的写法，逐样品求值的结果与手写回调一致。

公式里的 ``cN`` 是原通道号。eis_dataset 的 3 个样品各有 3 个通道：
    通道 0 频率 1, 10, 100；通道 1 Zs' 为 10, 20, 30；通道 2 Zs'' 为 -1, -2, -3（S0），S1 = S0 × 2，S2 = S0 × 3。
"""
import ast
import warnings

import numpy as np
import pytest

from conftest import raises_key

from plotlib.compute import butterworth, derivative, merge, norm, onset, sample_views
from plotlib.dataset import DataSet
from plotlib.errors import PlotlibKeyError, PlotlibTypeError, PlotlibValueError
from plotlib.formula import FormulaError, formula_constants, formula_functions, parse_formula, run_formula
from plotlib.i18n import tr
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
