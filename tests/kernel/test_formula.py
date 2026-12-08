"""验证公式：解析只放行白名单里的写法，逐样品求值的结果与手写回调一致。

公式里的 ``cN`` 是原通道号。eis_dataset 的 3 个样品各有 3 个通道：
    通道 0 频率 1, 10, 100；通道 1 Zs' 为 10, 20, 30；通道 2 Zs'' 为 -1, -2, -3（S0），S1 = S0 × 2，S2 = S0 × 3。
"""
import warnings

import numpy as np

from conftest import raises_key

from plotlib.compute import merge, norm, sample_views
from plotlib.dataset import DataSet
from plotlib.errors import PlotlibKeyError, PlotlibTypeError, PlotlibValueError
from plotlib.formula import FormulaError, formula_functions, parse_formula, run_formula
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
