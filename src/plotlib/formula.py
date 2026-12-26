"""用表达式逐样品生成新通道。

表达式沿用 Python 的运算写法，``cN`` 表示原数据集的通道 N：

>>> import numpy as np
>>> from plotlib import DataSet, run_formula
>>> data = DataSet().form_array(np.array([[0., 3., 4.]]), ['A'] * 3, ['t', 'Re', 'Im'], 7, 3)
>>> run_formula(data, 'sqrt(c1**2 + c2**2)', units='|Z| (ohm)').data[:, -1].tolist()
[5.0]

分行计算按顺序接收「变量名、表达式」对。后面的表达式可以使用已定义的变量。

>>> rows = [('base', 'first(c1)'), ('d', 'c1 - base')]
>>> run_formula(data, rows).names[-1]
'A_d'

标准库 `ast` 解析表达式，随后逐个检查节点，构造供求值的函数。表达式可以引用固定通道 ``cN``、
当前套用通道 ``y``、前面已定义的变量，以及预置常数和函数。科学常数写成 ``const.名字``，如 ``const.k``，
数值取自 `scipy.constants`，都是 SI 单位。分行公式中的每组输入按顺序求值，
变量名和输出名均按 Python 标识符规则解析。
比较和逻辑按点计算，条件表达式的两边都会求值。布尔结果作为列输出时写成 1、0。

每行可以选一层：每个样品（默认）、每组、全部，后面的行用前面各层的结果。求值规则在 `plotlib.formula_layers`。

>>> from plotlib import Group
>>> data = data.expandata(DataSet().form_array(np.array([[0., 6., 8.]]), ['B'] * 3, ['t', 'Re', 'Im'], 9, 3))
>>> pairs = Group(data, {'1st': {'num': [7, 9]}})
>>> steps = [('p', 'max(c1)'), ('d', 'g.s1.p - g.s0.p', 'group'), ('top', 'max(d)', 'all')]
>>> run_formula(data, steps, groups=pairs).data.tolist()
[[3.0]]
"""
import ast
import math
import re
import warnings
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from types import MappingProxyType
from typing import Any, Literal, cast

import numpy as np
from scipy import constants as _scipy_constants

from .compute import (_REDUCTIONS, ResultColumns, _checked_selection, _checked_units, _frozen_units, _merge, _view_gaps,
                      _warn_gaps, baseline, butterworth, derivative, integrate, onset, sample_views, smooth)
from .dataset import DataSet, _is_index
from .errors import PlotlibTypeError, PlotlibValueError
from .formula_layers import (LAYERS, MEMBER_REDUCTIONS, ORDERED_FUNCTIONS, Curve, FormulaLayer, LayerData, LayerScope,
                             Path, apply, common_curve, finest, real_argument, reduce_members)
from .group import Group
from .i18n import tr
from .operators.core import _is_real_number
from .operators.peak_finding import PEAK_PARTS, peak_table
from .selection import Selection

MAX_LENGTH = 1000           # 公式最多多少个字符
MAX_DEPTH = 32              # 语法树最多几层
MAX_NODES = 200             # 最多多少个表达式节点（数、名字、运算、调用）
MAX_ROWS = 32               # 分行公式最多几行
MAX_TOTAL_NODES = 500       # 分行公式各行加起来最多多少个表达式节点

_CHANNEL = re.compile(r'c(0|[1-9][0-9]*)')               # c0、c1……：只认 ASCII 数字，不收前导零
_SAMPLE_STEP = re.compile(r's(0|[1-9][0-9]*)')           # 逐层写法里的样品：s3.c1、g1.s0.c1
_GROUP_STEP = re.compile(r'g(0|[1-9][0-9]*)?')           # 逐层写法里的组：g1 是第 1 组，g 是本组
_CONSTANTS = {'pi': np.float64(np.pi), 'e': np.float64(np.e), 'inf': np.float64(np.inf),
              'nan': np.float64(np.nan)}
_CONST = 'const'                                         # 科学常数的前缀：const.k、const.F……
_BINARY = {ast.Add: np.add, ast.Sub: np.subtract, ast.Mult: np.multiply, ast.Div: np.divide, ast.Pow: np.power}
_UNARY = {ast.UAdd: np.positive, ast.USub: np.negative, ast.Not: np.logical_not}
_COMPARE = {ast.Lt: np.less, ast.LtE: np.less_equal, ast.Gt: np.greater, ast.GtE: np.greater_equal,
            ast.Eq: np.equal, ast.NotEq: np.not_equal}
_BOOL = {ast.And: np.logical_and, ast.Or: np.logical_or}
_BITWISE = (ast.BitAnd, ast.BitOr, ast.Invert)            # 提示改用 and、or、not
_Env = Mapping[Any, Any]                # 求值时的环境：{通道号: 一列, 变量: 前面行算出的值}，分层时见 LayerScope
_Calc = Callable[[_Env], Any]           # 编译出的计算函数：环境 → 一列或一个数


class FormulaError(PlotlibValueError):
    """
    公式写错了，并且能指出写错的位置。

    除了消息键和参数，还带出错处的字符位置供界面标出；分行公式另带出错的行和框。仍是 `ValueError`。

    Attributes
    ----------
    start, end : int
        出错处在那个框里的字符位置，从 0 起、左闭右开（按字符算，不是字节，算上开头的空白）；
        单个字符串的公式就是在整段原文里的位置。整个框都有问题（如空着、太长）时覆盖整个框。
    row : int or None
        分行公式出错的行，从 1 起；单个字符串的公式和输出栏的错误为 None。
    field : {'expression', 'variable', 'output'}
        出错的输入字段。表达式和变量错误的范围相对于对应行的字段，输出错误的范围相对于出错的输出名。

    Notes
    -----
    分行公式的报错文字前面说明是哪一行的哪个框，如「第 2 行表达式：……」；单个字符串的公式不加。

    Examples
    --------
    >>> from plotlib import FormulaError, parse_formula
    >>> text = '  c1^2'
    >>> try:
    ...     parse_formula(text)
    ... except FormulaError as error:
    ...     print(error.key, text[error.start:error.end])
    formula.caret c1^2
    >>> try:
    ...     parse_formula([('base', 'first(c1)'), ('d', 'c1 ^ base')])
    ... except FormulaError as error:
    ...     print(error.row, error.field, error.key)
    2 expression formula.caret
    """

    def __init__(self, key: str, start: int, end: int, /, **values: object):
        super().__init__(key, **values)
        self.start = start
        self.end = end
        self.row: int | None = None
        self.field = 'expression'

    def __str__(self) -> str:
        message = super().__str__()
        if self.field == 'output':
            return tr('formula.in_output', message=message)
        if self.row is None:
            return message
        if self.field == 'variable':
            return tr('formula.in_variable', row=self.row, message=message)
        return tr('formula.in_expression', row=self.row, message=message)


def _in_box(error: FormulaError, row: int | None, box: str) -> FormulaError:
    """给报错标上出错的行和框，原样返回。"""
    error.row, error.field = row, box
    return error


def _sample_reduction(func: Callable[[np.ndarray], object]) -> Callable[[np.ndarray], object]:
    """样品内汇总：先去掉 NaN 再交给 *func*（和 `~plotlib.compute.reduce_values` 同一套）；没有有效值时得 NaN。"""
    def reduce(values):
        values = np.asarray(values)
        values = values[~np.isnan(values)]
        return np.float64(np.nan) if values.size == 0 else func(values)
    return reduce


def _sample_percentile(values, q):
    """样品内百分位数（q 在 0～100），跳过 NaN；没有有效值时得 NaN。"""
    q = np.asarray(q)
    if q.ndim != 0 or not 0 <= q <= 100:
        raise PlotlibValueError('formula.argument_percent', name='percentile', index=2)
    values = real_argument(values, 'percentile')
    values = values[~np.isnan(values)]
    return np.float64(np.nan) if values.size == 0 else np.percentile(values, q)


def _scalar_math(func: Callable[[float], float]) -> Callable[..., object]:
    """把 `math` 里的单值函数用到整列：定义域外（如 gamma 的极点）得 NaN，上溢得 inf，都不报错。"""
    def safe(value: float) -> float:
        try:
            return func(value)
        except OverflowError:
            return math.inf
        except ValueError:
            return math.nan
    return np.vectorize(safe, otypes=[float])


def _as_columns(*arrays):
    """整列运算的参数整理成同样长的一维浮点数组（写成一个数时铺开）。"""
    arrays = [np.asarray(array) for array in arrays]
    arrays = [array.astype(np.promote_types(array.dtype, np.float64)) for array in arrays]
    return [np.atleast_1d(array) for array in np.broadcast_arrays(*arrays)]


def _scalar(value, name: str, index: int) -> float:
    """函数的设置类参数（小数位数、开关）要是一个数，不能是整列。"""
    value = np.asarray(value)
    if value.ndim != 0:
        raise PlotlibValueError('formula.argument_scalar', name=name, index=index)
    return float(value)


def _whole(value, name: str, index: int) -> int:
    """函数的整数参数（小数位数、窗口）：一个有限的整数值。"""
    value = np.asarray(value)
    if value.ndim != 0 or not np.isfinite(value) or float(value) != int(value):
        raise PlotlibValueError('formula.argument_integer', name=name, index=index)
    return int(value)


_ROUND_DIGITS = 308         # 小数位数的范围：再大 NumPy 只得 NaN，而且位数极大时很慢


def _round(x, digits=0):
    """四舍五入到 *digits* 位小数（恰在一半时取偶数，同 NumPy）；小数位数在 ±308 以内。"""
    digits = _whole(digits, 'round', 2)
    if abs(digits) > _ROUND_DIGITS:
        raise PlotlibValueError('formula.argument_digits', name='round', index=2, limit=_ROUND_DIGITS)
    return np.round(x, digits)


def _angle(z, degrees=0):
    """复数的辐角；第二个参数非 0 时得角度。"""
    return np.angle(z, deg=bool(_scalar(degrees, 'angle', 2)))


def _smooth(y, window=5):
    """居中滑动平均，同登记的计算 ``smooth`` （窗口是不小于 3 的奇数）。"""
    y, = _as_columns(y)
    return smooth(y[:, None], window=_whole(window, 'smooth', 2))[:, 0]


def _accumulate(ufunc):
    """逐行累计（如累计最大值）；写成一个数时当一行。"""
    return lambda x: ufunc.accumulate(np.atleast_1d(x))


def _index(y):
    """按参数的行数生成零基序号。标量当作一行，因此只生成 0。"""
    return np.arange(np.atleast_1d(np.asarray(y)).shape[0], dtype=np.float64)


def _derivative(y, x):
    """对 x 求导，同登记的计算 ``derivative`` （x 要严格单调）。"""
    y, x = _as_columns(y, x)
    return derivative(y[:, None], x=x)[:, 0]


def _cumtrapz(y, x):
    """梯形法累计积分，同登记的计算 ``integrate`` （第一行是 0，行数不变）。"""
    y, x = _as_columns(y, x)
    return integrate(y, x=x)


def _trapz(y, x):
    """梯形法积分，得一个数。"""
    y, x = _as_columns(y, x)
    return np.trapezoid(y, x)


def _onset(y, x, *settings):
    """起始点的 x，同登记的计算 ``onset`` 的默认算法 integral，得一个数；找不到为 NaN。

    后面依次可给平滑宽度、窗口宽度（x 的单位）和阈值（导数全幅的百分比），各是一个数；尺度要按数据试。
    """
    values = [_scalar(value, 'onset', index) for index, value in enumerate(settings, start=3)]
    smooth, window, threshold = values + [None] * (3 - len(values))
    y, x = _as_columns(y, x)
    return onset(y, x=x, smooth=smooth, window=window, threshold=5.0 if threshold is None else threshold)[0]


def _subtract_baseline(y, x, degree=2):
    """扣掉基线后的曲线，同登记的计算 ``baseline`` 的默认算法 modpoly；多项式阶数可省（默认 2）。"""
    degree = _whole(degree, 'subtract_baseline', 3)
    y, x = _as_columns(y, x)
    return y - baseline(y, x=x, degree=degree)


def _peak(part: str):
    """
    最突出的那个向上的峰的一项测量结果，见 `~plotlib.operators.peak_finding.peak_table`；没有峰时得 NaN。

    后面依次可给 x 的下限和上限，只在这一段里挑峰；写 ``-inf``、``inf`` 是那一侧不限。
    """
    name, column = f'peak_{part}', PEAK_PARTS.index(part)

    def apply(y, x, *settings):
        ends = [_scalar(value, name, index) for index, value in enumerate(settings, start=3)]
        window = (*ends, *(-math.inf, math.inf)[len(ends):])
        y, x = _as_columns(y, x)
        return peak_table(y, x=x, windows=[window])[0, column]
    return apply


def _x_at(pick: Callable[[np.ndarray], np.intp]):
    """最大（或最小）值所在行的 x：跳过 NaN，有几行一样时取第一行；没有有效值时得 NaN。"""
    def apply(y, x):
        y, x = _as_columns(y, x)
        rows = np.flatnonzero(~np.isnan(y))
        return np.float64(np.nan) if rows.size == 0 else x[rows[pick(y[rows])]]
    return apply


def _filter(kind: str):
    """滤波函数，同登记的计算 ``filter`` ：截止频率按 x 的单位换算，阶数可省（默认 4）。

    低通、高通是 ``(y, x, 截止频率[, 阶数])``，带通是 ``(y, x, 下限, 上限[, 阶数])``。
    """
    edges = 2 if kind == 'bandpass' else 1                      # 截止频率的个数

    def apply(y, x, *settings):
        cutoff = tuple(_scalar(value, kind, index) for index, value in enumerate(settings[:edges], start=3))
        order = _whole(settings[edges], kind, 3 + edges) if len(settings) > edges else 4
        y, x = _as_columns(y, x)
        return butterworth(y, x=x, kind=kind, cutoff=cutoff if edges == 2 else cutoff[0], order=order)
    return apply


def _count(values):
    """有效值个数，不算 NaN；给条件（布尔）时数成立的个数。"""
    values = np.asarray(values)
    return np.float64(np.count_nonzero(values if values.dtype == bool else ~np.isnan(values)))


def _where(condition, chosen, other=np.nan):
    """按条件逐点取值；不写第三个参数时，不满足的得 NaN。"""
    return np.where(condition, chosen, other)


def _compiled(*_):
    """占位：这几个函数在 `_compile` 里换层或按成员次序求值，不会直接调用。"""
    raise AssertionError


_PER_LAYER: dict[str, FormulaLayer] = {'per_sample': 'sample', 'per_group': 'group'}     # 把式子换到哪一层算


@dataclass(frozen=True)
class FormulaFunction:
    """
    公式里的一个函数，由 `formula_catalog` 列出。

    Attributes
    ----------
    name : str
        函数名。
    category : str
        分类，按 `formula_catalog` 的顺序：``'power'`` 幂、指数和对数，``'trigonometry'`` 三角，``'hyperbolic'`` 双曲，
        ``'rounding'`` 取整和余数，``'limit'`` 截断和比大小，``'complex'`` 复数，``'special'`` 特殊函数，
        ``'curve'`` 整列到整列，``'condition'`` 条件，``'reduction'`` 汇总，``'per_curve'`` 每条曲线得一个数，
        ``'member'`` 遍历和成员次序。
    parameters : tuple of str
        各参数的名字，都按位置写。
    required : int
        前几个参数必须写，后面的可以省。
    reduces : bool
        是否支持把多个成员的值合成一个结果。例如 ``count`` 既能统计单条曲线的有效点数，也能跨成员计数。
    across : {'sample', 'group'} or None
        函数对执行范围的最低要求。None 表示单样品也可用，``'sample'`` 要求能访问其他样品，
        ``'group'`` 还需要分组方案。该字段用于筛选入口，具体表达式仍需按所在层检查。
    example : str
        一个能直接算的例子，用通道 0、1，``'group'`` 的还要有分组。
    """

    name: str
    category: str
    parameters: tuple[str, ...]
    required: int
    reduces: bool
    across: Literal['sample', 'group'] | None
    example: str


# 分类 → {函数名: (函数, 参数[, 示例])}；加函数就在这里加一行。可以省的参数后面写问号，示例不写时是「函数名(c1)」。
# 只收结果仍是「一列」或「一个数」的：改变行数的（如 diff）、返回几个结果的（如 modf）不收。
_SECTIONS: dict[str, dict[str, tuple[Any, ...]]] = {
    'power': {  # 逐点：幂、根号、指数与对数
        'abs': (np.abs, 'x'),
        'sqrt': (np.sqrt, 'x'),
        'cbrt': (np.cbrt, 'x'),  # 负数也能开立方（(-8)**(1/3) 得 NaN）
        'square': (np.square, 'x'),
        'exp': (np.exp, 'x'),
        'exp2': (np.exp2, 'x'),
        'expm1': (np.expm1, 'x'),  # exp(x) - 1，x 很小时更准
        'log': (np.log, 'x'),
        'ln': (np.log, 'x'),
        'log2': (np.log2, 'x'),
        'log10': (np.log10, 'x'),
        'log1p': (np.log1p, 'x'),  # ln(1 + x)，x 很小时更准
    },
    'trigonometry': {  # 逐点：三角、反三角、相位与求模
        'sin': (np.sin, 'x'),
        'cos': (np.cos, 'x'),
        'tan': (np.tan, 'x'),
        'arcsin': (np.arcsin, 'x'),
        'arccos': (np.arccos, 'x'),
        'arctan': (np.arctan, 'x'),
        'arctan2': (np.arctan2, 'y x', 'arctan2(c1, c0)'),  # arctan2(y, x)，不丢象限
        'hypot': (np.hypot, 'a b', 'hypot(c0, c1)'),
        'rad2deg': (np.rad2deg, 'x'),
        'deg2rad': (np.deg2rad, 'x'),
        'sinc': (np.sinc, 'x'),  # sin(πx) / (πx)
    },
    'hyperbolic': {  # 逐点：双曲与反双曲
        'sinh': (np.sinh, 'x'),
        'cosh': (np.cosh, 'x'),
        'tanh': (np.tanh, 'x'),
        'arcsinh': (np.arcsinh, 'x'),
        'arccosh': (np.arccosh, 'x'),
        'arctanh': (np.arctanh, 'x'),
    },
    'rounding': {  # 逐点：取整与余数
        'floor': (np.floor, 'x'),
        'ceil': (np.ceil, 'x'),
        'trunc': (np.trunc, 'x'),
        'round': (_round, 'x digits?', 'round(c1, 2)'),  # round(x, 小数位数)；恰在一半时取偶数
        'mod': (np.mod, 'a b', 'mod(c1, 2)'),  # 余数和除数同号
    },
    'limit': {  # 逐点：截断、符号与比较大小
        'clip': (np.clip, 'x low high', 'clip(c1, 0, 1)'),  # clip(x, 下限, 上限)
        'maximum': (np.maximum, 'a b', 'maximum(c1, 0)'),  # 逐点取大（有 NaN 得 NaN），不是样品内汇总
        'minimum': (np.minimum, 'a b', 'minimum(c1, 0)'),
        'fmax': (np.fmax, 'a b', 'fmax(c1, 0)'),  # 逐点取大，遇 NaN 取另一个
        'fmin': (np.fmin, 'a b', 'fmin(c1, 0)'),
        'sign': (np.sign, 'x'),
        'copysign': (np.copysign, 'size sign', 'copysign(c1, c0)'),  # copysign(大小, 符号)
        'heaviside': (np.heaviside, 'x at_zero', 'heaviside(c1, 0.5)'),  # heaviside(x, x 为 0 时的值)
    },
    'complex': {  # 逐点：复数
        'real': (np.real, 'z'),
        'imag': (np.imag, 'z'),
        'conj': (np.conj, 'z'),
        'angle': (_angle, 'z degrees?', 'angle(c1, 1)'),  # angle(z, 1) 得角度
    },
    'special': {  # 逐点：特殊函数（标准库 math）
        'erf': (_scalar_math(math.erf), 'x'),
        'erfc': (_scalar_math(math.erfc), 'x'),
        'gamma': (_scalar_math(math.gamma), 'x'),
        'lgamma': (_scalar_math(math.lgamma), 'x'),
    },
    'curve': {  # 整列：累计、导数、积分、相位展开、平滑与滤波（结果仍是一列）
        'cumsum': (np.cumsum, 'x'),
        'cumprod': (np.cumprod, 'x'),
        'index': (_index, 'y'),  # index(y)：行序号 0, 1, …，没有 x 列时代替 x，如 derivative(y, index(y))
        'derivative': (_derivative, 'y x', 'derivative(c1, c0)'),  # derivative(y, x)，x 要严格单调
        'cumtrapz': (_cumtrapz, 'y x', 'cumtrapz(c1, c0)'),  # cumtrapz(y, x)，梯形累计积分，从 0 开始
        'unwrap': (lambda x: np.unwrap(np.atleast_1d(x)), 'x'),  # 相位（弧度）展开，去掉 2π 跳变
        'cummax': (_accumulate(np.maximum), 'x'),
        'cummin': (_accumulate(np.minimum), 'x'),
        'smooth': (_smooth, 'y window?', 'smooth(c1, 5)'),  # smooth(y, 窗口)，同登记的计算 smooth
        'lowpass': (_filter('lowpass'), 'y x cutoff order?', 'lowpass(c1, c0, 0.1)'),  # 同登记的计算 filter
        'highpass': (_filter('highpass'), 'y x cutoff order?', 'highpass(c1, c0, 0.1)'),
        'bandpass': (_filter('bandpass'), 'y x low high order?', 'bandpass(c1, c0, 0.05, 0.2)'),
        'subtract_baseline': (_subtract_baseline, 'y x degree?', 'subtract_baseline(c1, c0)'),  # 同登记的计算 baseline
    },
    'condition': {  # 条件与判断：比较、and、or、not、a if 条件 else b 直接写
        'where': (_where, 'condition value other?', 'where(c1 > 0, c1)'),  # 不写第三个参数时，不满足的得 NaN
        'xor': (np.logical_xor, 'a b', 'xor(c1 > 0, c0 > 1)'),
        'isnan': (np.isnan, 'x'),
        'isinf': (np.isinf, 'x'),
        'isfinite': (np.isfinite, 'x'),
    },
    'reduction': {  # 样品内汇总：跳过 NaN，结果是一个数
        'min': (_sample_reduction(_REDUCTIONS['min']), 'x'),
        'max': (_sample_reduction(_REDUCTIONS['max']), 'x'),
        'mean': (_sample_reduction(_REDUCTIONS['mean']), 'x'),
        'median': (_sample_reduction(_REDUCTIONS['median']), 'x'),
        'std': (_sample_reduction(_REDUCTIONS['std']), 'x'),  # 样本标准差（ddof=1）
        'var': (_sample_reduction(lambda values: _REDUCTIONS['std'](values) ** 2), 'x'),  # 样本方差
        'sum': (_sample_reduction(np.sum), 'x'),
        'prod': (_sample_reduction(np.prod), 'x'),
        'sem': (_sample_reduction(_REDUCTIONS['sem']), 'x'),  # 标准误差
        'rms': (_sample_reduction(lambda values: np.sqrt(np.mean(np.abs(values) ** 2))), 'x'),  # 均方根
        'ptp': (_sample_reduction(np.ptp), 'x'),  # 最大 - 最小
        'percentile': (_sample_percentile, 'x percent', 'percentile(c1, 95)'),  # percentile(x, 0～100)
        'count': (_count, 'x'),  # 有效值个数；给条件时是成立的个数
    },
    'per_curve': {  # 每条曲线得一个数，不跨成员汇总
        'first': (_sample_reduction(_REDUCTIONS['first']), 'x'),  # 第一个有效值
        'last': (_sample_reduction(_REDUCTIONS['last']), 'x'),
        'trapz': (_trapz, 'y x', 'trapz(c1, c0)'),  # trapz(y, x)，梯形积分
        'onset': (_onset, 'y x smooth? window? threshold?', 'onset(c1, c0)'),  # onset(y, x, 平滑, 窗口, 阈值%)，后三个可省
        'x_at_max': (_x_at(np.argmax), 'y x', 'x_at_max(c1, c0)'),  # x_at_max(y, x)，最大值所在行的 x
        'x_at_min': (_x_at(np.argmin), 'y x', 'x_at_min(c1, c0)'),
        'peak_x': (_peak('x'), 'y x low? high?', 'peak_x(c1, c0)'),  # 最突出的峰，后两个是 x 的范围；同登记的计算 peak_table
        'peak_height': (_peak('height'), 'y x low? high?', 'peak_height(c1, c0)'),  # 从峰两侧脚下的连线量起
        'peak_width': (_peak('width'), 'y x low? high?', 'peak_width(c1, c0)'),  # 半高宽
        'peak_area': (_peak('area'), 'y x low? high?', 'peak_area(c1, c0)'),
    },
    'member': {  # 遍历和成员次序，求值见 `plotlib.formula_layers`
        'per_sample': (_compiled, 'expression', 'mean(per_sample(max(c1)))'),  # 式子对每个样品各算一次
        'per_group': (_compiled, 'expression', 'c1 - per_group(mean(c1))'),  # 式子对每组各算一次
        'position': (_compiled, 'value'),  # 第几个，从 0 数
        'previous': (_compiled, 'value', 'c1 - previous(c1)'),  # 前一个的值，第一个得 NaN
        'running_sum': (_compiled, 'value'),  # 从第一个累加到自己
    },
}


def _listed(category: str, name: str, parameters: str, example: str = '') -> FormulaFunction:
    """函数表里一行的说明；能不能跨成员汇总、用不用到别的成员，按求值的规则定。"""
    names = parameters.split()
    across = _PER_LAYER.get(name, 'sample' if name in ORDERED_FUNCTIONS else None)
    return FormulaFunction(name, category, tuple(item.rstrip('?') for item in names),
                           sum(not item.endswith('?') for item in names), name in MEMBER_REDUCTIONS,
                           cast(Literal['sample', 'group'] | None, across), example or f'{name}(c1)')


_CATALOG = {name: _listed(category, name, *described) for category, functions in _SECTIONS.items()
            for name, (_, *described) in functions.items()}
_FUNCTIONS: dict[str, Callable[..., object]] = {name: row[0] for functions in _SECTIONS.values()
                                                for name, row in functions.items()}


def _science_constants() -> Mapping[str, float]:
    """
    建科学常数表 ``{名字: 数值}``：`scipy.constants` 直接提供的全部数值，加上它没给短名字的几个常用常数。

    只在导入时建一次。公式里的 ``const.名字`` 只查这张表，不访问 scipy 模块。
    """
    table: dict[str, float] = {
        name: np.float64(value) for name, value in vars(_scipy_constants).items()
        if not name.startswith('_') and isinstance(value, (int, float)) and not isinstance(value, bool)
        and math.isfinite(value)}
    codata = {
        'F': 'Faraday constant',
        'mu_B': 'Bohr magneton',
        'mu_N': 'nuclear magneton',
        'a_0': 'Bohr radius',
        'Z_0': 'characteristic impedance of vacuum',
        'Phi_0': 'mag. flux quantum',
        'G_0': 'conductance quantum',
        'R_K': 'von Klitzing constant',
    }
    table.update({name: np.float64(_scipy_constants.physical_constants[key][0]) for name, key in codata.items()})
    table['k_e'] = np.float64(1 / (4 * np.pi * _scipy_constants.epsilon_0))      # 库仑常数
    table['tau'] = np.float64(2 * np.pi)
    return MappingProxyType(table)


_SCIENCE = _science_constants()


def formula_constants() -> Mapping[str, float]:
    """
    公式里能用的科学常数，``{名字: 数值}``；只读。

    名字不带前缀，公式里要写成 ``const.名字``，如 ``const.k`` 是玻尔兹曼常数。名字区分大小写：
    ``const.g`` 是标准重力加速度，``const.G`` 是万有引力常数。不带前缀的 ``pi``、``e``、``inf``、``nan``
    不在这里；``e`` 是自然常数，``const.e`` 是元电荷。

    包含 `scipy.constants` 直接提供的全部数值（物理常数、单位换算和 ``milli`` 等词头），另外补充：
    ``F`` 法拉第常数、``mu_B`` 玻尔磁子、``mu_N`` 核磁子、``a_0`` 玻尔半径、``Z_0`` 真空波阻抗、
    ``Phi_0`` 磁通量子、``G_0`` 电导量子、``R_K`` 冯·克里青常数、``k_e`` 库仑常数、``tau`` （2π）。

    Returns
    -------
    mapping of str to float
        只读映射。数值都是 SI 单位；单位换算是「一个该单位等于多少 SI 单位」，如 ``hour`` 为 3600。

    Notes
    -----
    数值随安装的 SciPy 版本走。``k``、``h``、``e``、``N_A``、``c`` 是 SI 的定义值，不会变；
    ``epsilon_0``、``m_e``、``G`` 等测量值的末几位可能随版本更新。

    ``zero_Celsius`` 是 273.15，摄氏温度加上它得开尔文。``degree_Fahrenheit`` 是 5/9，只换算温差；
    华氏温度换成开尔文要写 ``(c0 - 32) * const.degree_Fahrenheit + const.zero_Celsius``。

    Examples
    --------
    >>> from plotlib import formula_constants
    >>> constants = formula_constants()
    >>> float(constants['zero_Celsius']), float(constants['hour'])
    (273.15, 3600.0)
    >>> round(float(constants['F']), 3)
    96485.332
    """
    return _SCIENCE


def formula_functions() -> Mapping[str, tuple[int, int]]:
    """
    公式里能用的函数，``{函数名: (最少参数个数, 最多参数个数)}``；只读。

    大多逐点计算；``cumsum``、``derivative(y, x)``、``cumtrapz(y, x)``、``unwrap`` 等对整列计算，结果仍是一列。
    ``index(y)`` 沿 ``y`` 的行轴生成从 0 起的序号。对单列信号求导可用 ``derivative(y, index(y))``。
    ``lowpass``、``highpass``、``bandpass`` 用 X 单位的倒数填写截止频率，最后可选填阶数。
    ``onset(y, x)`` 用积分百分比法得到一个起始点坐标，可依次追加平滑宽度、分窗宽度和阈值百分比。
    ``subtract_baseline(y, x)`` 返回扣除基线后的整列信号。第三个参数指定多项式阶数，默认值为 2。
    ``peak_x``、``peak_height``、``peak_width``、``peak_area`` 测量最突出的那个峰，可追加 X 的下限和上限，没有峰时得 NaN。
    峰高与面积以两侧峰脚的连线为基线。可将信号取反后找谷。窗口限制候选峰的位置，不指定积分端点。
    若频率通道 ``c0`` 为正，可用 ``peak_height(c1, log10(c0))`` 在对数频率轴上测量。
    使用同一横轴的 ``peak_x`` 将返回频率的常用对数。
    ``round(x, digits)`` 的小数位数是整数，范围为 -308 到 308。
    ``min max mean median std var sem rms first last sum prod ptp percentile trapz`` 是样品内汇总（跳过 NaN，``std``、``var``
    是样本统计量），结果是一个数，再和整列一起运算，如 ``c1 / max(c1)``、``c1 - first(c1)``。
    ``count`` 数有效值，给条件时数成立的个数，如 ``count(c1 > 3)``。
    ``maximum``、``minimum`` 是逐点取大、取小。``where(条件, 是, 否)`` （不写「否」时得 NaN）、``xor``、``isnan``、``isinf``、
    ``isfinite`` 和比较、``and``、``or``、``not`` 一起做筛选和分段。常数有 ``pi``、``e``、``inf``、``nan``，
    科学常数见 `formula_constants`。
    ``per_sample``、``per_group``、``position``、``previous``、``running_sum`` 用到别的成员，见 `run_formula`。
    分类、参数名和示例见 `formula_catalog`。

    Returns
    -------
    mapping of str to tuple of int
        只读映射，元组依次为最少、最多位置参数数目。

    Examples
    --------
    >>> from plotlib import formula_functions
    >>> formula_functions()['round'], formula_functions()['where']
    ((1, 2), (2, 3))
    """
    return MappingProxyType({name: (info.required, len(info.parameters)) for name, info in _CATALOG.items()})


def formula_catalog() -> Mapping[str, FormulaFunction]:
    """
    公式里能用的函数和说明，按分类排列；只读。

    构建菜单时先按 ``FormulaFunction.across`` 筛选可用函数，再按类别展示参数和示例。
    同一个函数可同时用于单条曲线和跨成员汇总，后者由 ``reduces`` 标识。
    只要参数个数时用 `formula_functions`。

    Returns
    -------
    mapping of str to FormulaFunction
        ``{函数名: 说明}``。

    Examples
    --------
    >>> from plotlib import formula_catalog
    >>> catalog = formula_catalog()
    >>> catalog['smooth'].parameters, catalog['smooth'].required, catalog['smooth'].example
    (('y', 'window'), 1, 'smooth(c1, 5)')
    >>> [name for name, info in catalog.items() if info.across]
    ['per_sample', 'per_group', 'position', 'previous', 'running_sum']
    """
    return MappingProxyType(_CATALOG)


@dataclass(frozen=True, eq=False)
class Formula:
    """
    检查过的公式，由 `parse_formula` 生成。

    Attributes
    ----------
    text : str
        原文。分行公式是等价的 Python 源码：每行一个 ``变量 = 表达式``，各框去掉首尾空白，用换行连起来。
    channels : tuple of int
        按升序去重后的固定通道号，来自各行的 ``cN`` 引用；没有时为 ``()`` 。``y`` 不算在内。
    rows : tuple of (str, str)
        分行公式的各行 ``(变量, 表达式)``，照传入的原文；单个字符串的公式为 ``()``。
    variables : tuple of str
        分行公式各行的变量名，按 Python 的规则规整（全角 ``ａ`` 写作 ``a``）；单个字符串的公式为 ``()``。
    outputs : tuple of str
        分行公式要输出的变量，规整后的名字；单个字符串的公式为 ``()``。
    uses_y : bool
        公式里有没有用 ``y``，即当前通道；用了的话，计算时要用 *each* 指定套用到哪些通道。
    layers : tuple of {'sample', 'group', 'all'}
        分行公式各行的层，和 *rows* 一一对应；单个字符串的公式为 ``()``，总是每个样品算一次。
    layered : bool
        有没有用到别的样品：有「每组」「全部」的行，用了 ``s3.c1``、``g.s0.c1`` 这样的逐层写法，或遍历、成员次序函数。
    uses_groups : bool
        计算时要不要给 *groups*：有「每组」的行，逐层写法里写了组，或用了 ``per_group``。
    member_calls : tuple of (int or None, int, int, str)
        每处遍历和成员次序函数在哪：``(行, 起, 止, 函数名)``，位置的算法同 `paths`。

    Examples
    --------
    >>> from plotlib import parse_formula
    >>> formula = parse_formula('c2 - c0 + c2')
    >>> formula.text, formula.channels
    ('c2 - c0 + c2', (0, 2))
    >>> rows = parse_formula([('base', 'first(c1)'), ('d', 'c1 - base')])
    >>> rows.text, rows.variables, rows.outputs
    ('base = first(c1)\\nd = c1 - base', ('base', 'd'), ('d',))
    >>> parse_formula('y / c0').channels, parse_formula('y / c0').uses_y
    ((0,), True)
    >>> steps = parse_formula([('p', 'max(c1)'), ('d', 'g.s1.p - g.s0.p', 'group')])
    >>> steps.layers, steps.uses_groups
    (('sample', 'group'), True)
    """

    text: str
    channels: tuple[int, ...]
    rows: tuple[tuple[str, str], ...]
    variables: tuple[str, ...]
    outputs: tuple[str, ...]
    uses_y: bool
    _steps: tuple[tuple[str, _Calc], ...] = field(repr=False)     # 依次算的 (变量, 计算函数)；单个字符串的变量是 ''
    # 单个字符串原文里每处通道写法：(起, 止, 通道号)，y 的通道号为 None
    _names: tuple[tuple[int, int, int | None], ...] = field(repr=False)
    layers: tuple[FormulaLayer, ...] = ()
    layered: bool = False
    uses_groups: bool = False
    # 每处逐层写法：(行，单个字符串为 None, 起, 止, 写法)，计算前核对样品和组是否存在
    _paths: tuple[tuple[int | None, int, int, Path], ...] = field(default=(), repr=False)
    member_calls: tuple[tuple[int | None, int, int, str], ...] = ()

    @property
    def uses_order(self) -> bool:
        """
        用没用 ``position``、``previous``、``running_sum``。

        用了时计算的 *groups* 可给可不给：给了样品在本组里排，不给时在全部样品里排。
        """
        return any(name in ORDERED_FUNCTIONS for *_, name in self.member_calls)

    @property
    def paths(self) -> tuple[tuple[int | None, int, int, Literal['sample', 'group']], ...]:
        """
        每处逐层写法在哪、从哪一层写起：``(行, 起, 止, 'sample' 或 'group')``。

        ``s3.c1`` 从样品写起，``g.avg``、``g1.s0.c1`` 从组写起。行从 1 数，单个字符串的公式为 None；
        起止是在那个框里的字符位置，从 0 起、左闭右开。
        """
        return tuple((row, start, end, 'sample' if path.group is None else 'group')
                     for row, start, end, path in self._paths)

    @property
    def layer(self) -> FormulaLayer:
        """结果是哪一层：输出里最细的一层，``'sample'``、``'group'`` 或 ``'all'``。"""
        return finest([self.layers[self.variables.index(name)] for name in self.outputs] or ['sample'])

    def default_title(self, titles: Mapping[int, str], *, y: int | None = None) -> str:
        """
        单个字符串公式结果列的默认标题：把公式里的 ``cN`` 换成通道 N 的列标题，其余照原文，去掉首尾空白。

        按解析时记下的位置替换：``c1`` 不会误伤 ``c10``，换进来的列标题里即使有 ``c2`` 也不会再被替换，
        全角写的 ``ｃ１`` 也一样换掉。标题是单行：公式原文里的换行和连续空白折成一个空格，换进来的列标题原样保留。
        分行公式的默认标题是各输出的变量名（套用通道时是 ``变量名(通道标题)``），不用这个方法。

        Parameters
        ----------
        titles : mapping of int to str
            ``{通道号: 列标题}``，要包含 ``self.channels`` 里的每个通道，用了 ``y`` 时还要包含 *y*。
        y : int, optional
            公式用了 ``y`` 时，``y`` 这一次套用的通道号，``y`` 换成它的列标题。

        Returns
        -------
        str
            展开通道标题后的显示文案，不改动公式原文。

        Raises
        ------
        ValueError
            分行公式调用（它的标题是变量名，不拼原文）。
        KeyError
            *titles* 缺少公式引用的通道；公式用了 ``y`` 却没给 *y*。

        Examples
        --------
        >>> from plotlib import parse_formula
        >>> parse_formula('c1 / c0').default_title({0: 'Freq(Hz)', 1: "Zs'(ohm)"})
        "Zs'(ohm) / Freq(Hz)"
        >>> parse_formula('y - first(y)').default_title({2: 'V'}, y=2)
        'V - first(V)'
        """
        if self.rows:
            raise PlotlibValueError('formula.title_rows')

        def single_line(piece: str) -> str:
            return re.sub(r'\s+', ' ', piece)

        pieces, cursor = [], 0
        for start, end, channel in self._names:
            key = y if channel is None else channel
            if key is None:                             # 用了 y 却没给是哪个通道
                raise KeyError('y')
            pieces += [single_line(self.text[cursor:start]), titles[key]]
            cursor = end
        return (''.join(pieces) + single_line(self.text[cursor:])).strip()

    def _evaluate(self, columns: Mapping[int, np.ndarray], rows: int, y: np.ndarray | None = None) -> np.ndarray:
        """
        按通道数值逐行求值，得 *rows* 行的二维数组：单个字符串的公式一列，分行公式每个输出一列。

        *y* 是这一次套用的通道。每次调用从新的环境开始，（样品, 通道）之间不串值；
        每行当场算出，单个数保持单个数传给后面的行。
        """
        env: dict[int | str, Any] = {**columns}
        if y is not None:
            env['y'] = y                                # 变量不能叫 y，不会和变量撞名
        value = None
        with np.errstate(all='ignore'), warnings.catch_warnings():
            warnings.simplefilter('ignore', RuntimeWarning)
            for variable, calc in self._steps:
                value = env[variable] = calc(env)
        results = [env[name] for name in self.outputs] if self.rows else [value]
        return np.column_stack([_as_column(result, rows) for result in results])


def _as_column(value: object, rows: int) -> np.ndarray:
    """一个结果整理成 *rows* 行的一列：一个数铺满，真假值存成 1、0。"""
    result = np.asarray(value)
    if result.dtype == bool:
        result = result.astype(np.float64)
    return np.broadcast_to(result, (rows,)).copy()


def parse_formula(formula: str | Iterable[tuple[str, ...]], *,
                  outputs: str | Iterable[str] | None = None) -> Formula:
    """
    检查公式，不计算。

    公式可以是一个表达式字符串，也可以是有序的 ``[(变量, 表达式), ...]``。
    后面的行可以引用前面定义的变量。表达式可以使用数字、原通道 ``cN``、当前套用通道 ``y``、
    常数 ``pi``、``e``、``inf``、``nan``、科学常数 ``const.名字`` （见 `formula_constants` ），
    以及 ``+ - * / **``、正负号、括号、
    比较 ``< <= > >= == !=`` （可以连写，如 ``10 <= c0 <= 1000`` ），``and``、``or``、``not``，
    ``a if 条件 else b``，以及 `formula_functions` 里的函数（按位置传参）。别的写法一律报错；
    写成 ``&``、``|``、``~`` 时提示逻辑运算用 ``and``、``or``、``not``。
    用别的样品的值见 `run_formula` 的说明。

    Parameters
    ----------
    formula : str or iterable of (str, str) or (str, str, str)
        公式，如 ``'sqrt(c1**2 + c2**2)'``，或 ``[('base', 'first(c1)'), ('d', 'c1 - base')]``。
        每行可以再写一层：``'sample'`` （每个样品算一次，默认）、``'group'`` （每组一次）、``'all'`` （只算一次）。
        变量名按 Python 的规则只能是单个名字，不能是 ``cN``、``y``、函数名、常数或 ``const``，各行不重复；
        只能用前面行的变量。用到别的样品时，变量也不能叫 ``g``、``g1``、``s1`` 之类。
        最多 32 行，各行合起来最多 500 个数和运算。
    outputs : str or iterable of str, optional
        分行公式要输出的变量。可传一个名字或有序、非空且无重复的名字列表。
        None 时输出末行变量。单个字符串的公式须用默认值 None。

    Returns
    -------
    Formula
        检查过的公式。

    Raises
    ------
    TypeError
        *formula* 不是字符串，也不是两三个字符串一组的行；*outputs* 不是字符串或字符串的列表。
    ValueError
        公式为空、太长、太复杂、行太多，或有语法错误、不允许的写法（含 ``#`` 注释）；写成 ``^`` 时提示幂运算用 ``**``；
        变量名、层、输出写得不对；一行算出几个成员的值却没有汇总；单个字符串的公式给了 *outputs*。
        能指出位置的错误是 `FormulaError`：``start``、``end`` 是出错处在那个框里的字符位置（从 0 起、左闭右开），
        ``row``、``field`` 是出错的行和框；报错文字里的位置从 1 数起。

    Notes
    -----
    标识符按 Python 的规则规整，例如全角的 ``ｃ１`` 等同 ``c1``。规整后的通道号由 ASCII 数字组成，
    并以 ``c0``、``c1`` 等写法引用，编号不能带前导零。

    Examples
    --------
    >>> from plotlib import parse_formula
    >>> parse_formula('c1 / max(c1)').channels
    (1,)
    >>> parse_formula([('base', 'first(c1)'), ('span', 'max(c1) - base')], outputs=['base', 'span']).outputs
    ('base', 'span')
    """
    if isinstance(formula, str):
        if outputs is not None:
            raise PlotlibValueError('formula.outputs_single')
        names: list[tuple[int, int, int | None]] = []
        places: list[tuple[int, int, Path]] = []
        calls: list[tuple[int, int, str]] = []
        calc, _ = _expression(formula, names, places, calls)
        names.sort()
        return Formula(formula, _channels(names), (), (), (), _uses_y(names), (('', calc),), tuple(names),
                       layered=bool(places or calls), uses_groups=_uses_groups(places, calls),
                       _paths=tuple((None, *place) for place in places),
                       member_calls=tuple((None, *call) for call in calls))
    rows, layers = _checked_rows(formula)
    declared: dict[str, int] = {}                       # 各行写对了的变量最早在哪一行，用来提示「在后面才定义」
    for number, (variable, _) in enumerate(rows, 1):
        if (name := _identifier(variable)[0]) is not None and not _reserved(name):
            declared.setdefault(name, number)
    earlier: dict[str, int] = {}                        # 已经定义的变量 → 行
    names, steps, total = [], [], 0
    paths: list[tuple[int | None, int, int, Path]] = []
    member_calls: list[tuple[int | None, int, int, str]] = []
    uses_groups = 'group' in layers
    layer_of: dict[str, FormulaLayer] = {}              # 已经定义的变量 → 层
    for number, ((variable, expression), layer) in enumerate(zip(rows, layers), 1):
        name = _variable(variable, number, earlier)
        later = {other: row for other, row in declared.items() if other not in earlier}
        places, calls = [], []
        try:
            calc, nodes = _expression(expression, names, places, calls, earlier, later, layer, layer_of)
            total += nodes
            if total > MAX_TOTAL_NODES:
                raise FormulaError('formula.rows_too_complex', 0, len(expression), nodes=MAX_TOTAL_NODES)
        except FormulaError as error:
            raise _in_box(error, number, 'expression') from None
        earlier[name] = number
        layer_of[name] = layer
        paths += [(number, *place) for place in places]
        member_calls += [(number, *call) for call in calls]
        uses_groups = uses_groups or _uses_groups(places, calls)
        steps.append((name, calc))
    layered = bool(paths or member_calls) or any(layer != 'sample' for layer in layers)
    if layered:                                         # 逐层写法的前缀不能再当变量名，免得一个名字两种意思
        for (variable, _), (name, number) in zip(rows, earlier.items()):
            if _SAMPLE_STEP.fullmatch(name) or _GROUP_STEP.fullmatch(name):
                raise _in_box(FormulaError('formula.variable_path', 0, len(variable), name=name), number, 'variable')
    source = '\n'.join(f'{variable.strip()} = {expression.strip()}' for variable, expression in rows)
    return Formula(source, _channels(names), rows, tuple(earlier), _outputs(outputs, earlier), _uses_y(names),
                   tuple(steps), (), layers, layered, uses_groups, tuple(paths), tuple(member_calls))


def _uses_groups(places: Iterable[tuple[int, int, Path]], calls: Iterable[tuple[int, int, str]]) -> bool:
    """一个框里有没有写到组：逐层写法里写了组，或用了 ``per_group``。"""
    return any(path.group is not None for *_, path in places) or any(name == 'per_group' for *_, name in calls)


def run_formula(sel: Selection | DataSet, formula: str | Iterable[tuple[str, ...]], *,
                outputs: str | Iterable[str] | None = None,
                each: int | np.integer | Iterable[int | np.integer] | None = None,
                units: str | Iterable[str] | None = None, label: str | Callable | None = None,
                groups: Group | None = None, x: int | Literal['index'] | None = None,
                x_tolerance: float | None = 0.0, all_name: str = 'all') -> DataSet:
    """
    对选区里的样品按公式算出结果，组成新的数据集；原数据集不变。

    默认每个样品各算各的，结果追加为新通道。使用 ``y`` 时，每个所选通道单独执行整份公式。
    分行计算中的中间值保留标量或一维数组的原形状，选入 *outputs* 的值才会转换成结果列。
    用 ``index(cN)`` 或 ``index(y)`` 可生成与该通道等长的零基序号，供求导、积分、滤波和起始点检测作为 X。

    Parameters
    ----------
    sel : Selection or DataSet
        选区：决定算哪些样品、公式能用哪些通道；直接给数据集等于选全部列。
    formula : str or iterable of (str, str) or (str, str, str)
        公式：一个表达式的字符串，或分行的 ``[(变量, 表达式[, 层]), ...]``，写法见 `parse_formula`。
    outputs : str or iterable of str, optional
        分行公式要输出的变量，按提供的顺序生成结果列。None 时输出末行变量。见 `parse_formula`。
    each : int or iterable of int, optional
        公式用了 ``y`` 时须指定一个或多个不重复的原通道号。未使用时传 None。
        结果先按 *each* 的顺序排列，再按 *outputs* 的顺序排列。每次计算里 ``cN`` 仍引用固定通道。
    units : str or iterable of str, optional
        结果列标题，可含物理单位，每个结果列一个；只有一列时可以写一个字符串，``''`` 表示明确不写标题。
        None 时单个字符串的公式把 ``cN``、``y`` 换成原列标题，分行公式用变量名，套用通道时是 ``变量名(通道标题)``。
    label : str or callable, optional
        单个字符串公式的结果列名字接在样品名后面的部分，默认 ``'formula'``，如 ``S0_formula``。
        分行公式的结果列名字是 ``样品名_变量名``，不收 *label*。
    groups : Group, optional
        分组方案。有「每组」的行、写了 ``g`` 或用了 ``per_group`` 时必须给；只用了 ``previous`` 这类成员次序函数时可以给，
        样品就在本组里排；没用到分组时不能给。组内样品都要在选区里。
    x : int or 'index', optional
        几个样品或几组的曲线放在一起算时，按哪个通道核对 X，``'index'`` 是行序号；怎么核对见 *x_tolerance*。每组或全部的结果是曲线时，
        它也是结果的通道 0。只用数时可以不给。
    x_tolerance : float or None, default: 0.0
        放在一起算的曲线，X 每一行最多可以差多少，和 X 同单位；0 只容许数值的舍入误差。
        None 是不核对 X，直接按行对应。不管哪种，行数都必须相同，不插值，结果用第一条曲线的 X。
    all_name : str, default: 'all'
        结果只有「全部」这一层时，新样品的名字。

    Returns
    -------
    DataSet
        按输出里最细的一层组成，较粗的输出铺到每个成员：

        - 每个样品：保留全部原通道，末尾追加结果列。标量结果（如 ``mean(c1)``）铺满该样品的有效行。
          逐通道套用 ``y`` 时，结果列的 ``father_idx`` 指向套用的那个通道；
        - 每组：每组一个新样品，样品号按方案顺序从 0 起，名字是组名；
        - 全部：一个新样品。

        后两种只有结果列。结果是曲线时通道 0 是 X，全是数时只有一行。
        布尔结果写为 1.0 或 0.0。公式产生的 NaN 或无穷大保留。

    Raises
    ------
    TypeError, ValueError
        公式或输出不合法（见 `parse_formula`），分行公式给了 *label*，用了 ``y`` 没给 *each* 或没用却给了，
        *each* 不是通道号、为空或重复，或函数实参、标题数目和命名参数不符合相应接口的要求；
        *x_tolerance* 不是 None 或非负的有限数；缺 *groups* 或多给了；写到的样品、组或组内位置不存在；放在一起算的曲线 X 不一致，或没有给 *x*；
        一个样品要用「本组」的值，却没编组或同时在几个组里。
    KeyError
        公式用到的通道（含 *each* 里的）不在某个样品的选区里（报错指出样品和通道）。

    Warns
    -----
    PlotlibWarning
        公式用到的通道或 *each* 里的通道中间有缺测时，算完发一条，选区里没用到的通道不算；
        键是 ``'compute.interior_gaps'``，``values['gaps']`` 同 `~plotlib.compute.interior_gaps`。

    Notes
    -----
    用别的样品的值有三种办法。

    一是逐层写：``s3.c1`` 是 3 号样品的通道 1，``g1.s0.c1`` 是第 1 组里第 0 个样品的，``g.s0.c1`` 是本组第 0 个样品的，
    ``g1.avg`` 是第 1 组的变量。组和组内位置都按方案里的顺序从 0 数。最后一段可以是通道、``y`` 或前面行的变量。

    二是给行选层，``'group'`` 每组算一次，``'all'`` 只算一次。这些行里：

    - 写下层的名字，得到各成员的值。``min``、``max``、``mean``、``median``、``std``、``var``、``sem``、``sum``、``prod``、
      ``rms``、``ptp``、``percentile``、``count`` 把各成员汇总成一个，曲线逐行汇总，跳过 NaN，所以「每组」里的 ``mean(c1)``
      是组内平均曲线；其余函数（含 ``first``、``last``）对每个成员分别算，``mean(first(c1))`` 是各样品起点的平均；
    - 参数已经是本层的一列时照常沿行汇总，``max(mean(c1))`` 是平均曲线的最大值；
    - 每行最后要得到一个结果，剩下几个成员的值时报错。

    反过来写上层的变量，得到样品所在组的那一个，或全部共用的那一个。

    三是用函数：

    - ``per_sample(式子)``、``per_group(式子)`` 把一段式子换到「每个样品」「每组」那一层去算，和单独写一行一样，
      ``mean(per_sample(max(c1)))`` 是各样品最大值的平均。括号里每个样品或每组要得到一个结果；
    - ``position(p)`` 是第几个（从 0 数），``previous(p)`` 是前一个的值，``running_sum(p)`` 从第一个累加到自己。
      括号里只写一个通道、``y`` 或前面行的变量。次序总在成员自己那一批里排，和写在哪一层无关：
      给了 *groups* 时样品在本组里排，没给时在选区的全部样品里排；组在全部组里排。
      每组首个成员的前值为 NaN。累加时跳过 NaN，缺测位置本身仍输出 NaN。

    ``cumsum`` 是沿一条曲线逐行累加，跨成员累加用 ``running_sum``。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib import DataSet, run_formula, sample_views, select
    >>> data = DataSet().form_array(np.array([[0., -3.], [1., 4.]]), ['A', 'A'], ['t (s)', 'V'], 7, 2)
    >>> masked = run_formula(select(data, 'V'), 'where(c1 > 0, c1, nan)', units='正值电压 (V)')
    >>> view = next(sample_views(masked))
    >>> view.channels, view[2].tolist()
    ((0, 1, 2), [nan, 4.0])
    >>> rows = [('base', 'first(c1)'), ('d', 'c1 - base')]
    >>> both = run_formula(data, rows, outputs=['base', 'd'])
    >>> both.names[2:], both.units[2:], both.data[:, 2:].tolist()
    (['A_base', 'A_d'], ['base', 'd'], [[-3.0, 0.0], [-3.0, 7.0]])
    >>> each = run_formula(data, 'y - first(y)', each=[0, 1])
    >>> each.units[2:], each.data[:, 2:].tolist()
    (['t (s) - first(t (s))', 'V - first(V)'], [[0.0, 0.0], [1.0, 7.0]])
    >>> by_row = run_formula(select(data, 'V'), 'derivative(c1, index(c1))')
    >>> by_row.data[:, -1].tolist()
    [7.0, 7.0]

    每个样品取最大值，组内后一个减前一个，再取各组里最大的：

    >>> from plotlib import Group
    >>> more = data
    >>> for sample, top in ((8, 9.), (9, 1.), (10, 2.)):
    ...     column = np.array([[0., 0.], [1., top]])
    ...     more = more.expandata(DataSet().form_array(column, [f'S{sample}'] * 2, ['t (s)', 'V'], sample, 2))
    >>> pairs = Group(more, {'A': {'num': [7, 8]}, 'B': {'num': [9, 10]}})
    >>> steps = [('p', 'max(c1)'), ('d', 'g.s1.p - g.s0.p', 'group'), ('top', 'max(d)', 'all')]
    >>> run_formula(more, steps, outputs='d', groups=pairs).data.tolist()
    [[5.0, 1.0]]
    >>> run_formula(more, steps, groups=pairs).data.tolist()
    [[5.0]]
    >>> average = run_formula(more, [('avg', 'mean(c1)', 'group')], groups=pairs, x=0)
    >>> average.names, average.data.tolist()
    (['A', 'A', 'B', 'B'], [[0.0, -1.5, 0.0, 0.0], [1.0, 6.5, 1.0, 1.5]])

    各样品最大值的组内平均，以及每个样品比前一个大多少：

    >>> run_formula(more, [('m', 'mean(per_sample(max(c1)))', 'group')], groups=pairs).data.tolist()
    [[6.5, 1.5]]
    >>> step = run_formula(more, [('p', 'max(c1)'), ('d', 'p - previous(p)')], groups=pairs)
    >>> [view[2][0].item() for view in sample_views(step)]
    [nan, 5.0, nan, 1.0]
    """
    parsed = parse_formula(formula, outputs=outputs)
    if parsed.rows and label is not None:
        raise PlotlibValueError('formula.label_rows')
    targets = _checked_each(each, parsed.uses_y)
    x, x_tolerance = _checked_x(x), _checked_tolerance(x_tolerance)
    if groups is not None and not isinstance(groups, Group):
        raise PlotlibTypeError('formula.groups_type', value=groups)
    if groups is not None and not (parsed.uses_groups or parsed.uses_order):
        raise PlotlibValueError('formula.groups_unused')
    sel = _checked_selection(sel)
    if parsed.layered:
        return _run_layered(parsed, sel, targets, groups, x, x_tolerance, _frozen_units(units), label, all_name)
    results = {}
    sources: dict[int, list[int] | None] = {}
    width = len(parsed.outputs) if parsed.rows else 1
    used = set(parsed.channels) | {target for target in targets if target is not None}
    gaps: list[tuple[int, int, int]] = []
    for view in sample_views(sel):
        columns = {channel: view[channel] for channel in parsed.channels}      # 没选的通道在这里报错
        gaps += _view_gaps(view, [i for i, channel in enumerate(view.channels) if channel in used], None, None)
        titles = dict(zip(view.channels, view.units))
        blocks, names, defaults = [], [], []
        for target in targets:                          # 套用 y 时每个通道各算一遍，按 each 的顺序排列
            current = None if target is None else view[target]
            blocks.append(parsed._evaluate(columns, view.values.shape[0], current))
            if parsed.rows:                             # 每个输出一列：名字「样品名_变量名」，默认标题是变量名
                suffix = '' if target is None else f'({titles[target]})'
                names += [f'{view.name}_{name}' for name in parsed.outputs]
                defaults += [name + suffix for name in parsed.outputs]
            elif units is None:
                defaults.append(parsed.default_title(titles, y=target))
        results[view.id] = ResultColumns(np.hstack(blocks), units=defaults if units is None else None,
                                         names=names or None)
        # 逐通道套用时，每个结果列指回套用的那个通道；普通公式可能用了好几个通道，对应不上
        sources[view.id] = (None if targets == (None,) else
                            [sel.dataset.column_positions[(view.id, target)] for target in targets
                             if target is not None for _ in range(width)])
    output = _merge(sel, results, units=units, label=None if parsed.rows else 'formula' if label is None else label,
                    sources=sources)
    _warn_gaps(gaps)
    return output


def _checked_x(x: object) -> int | Literal['index'] | None:
    """X 是通道号、``'index'`` 或 None，别的报错；NumPy 整数转成 int。"""
    if x is None or (isinstance(x, str) and x == 'index'):
        return cast(Literal['index'] | None, x)
    if not _is_index(x):
        raise PlotlibTypeError('compute.operation_x_type', value=x)
    return int(cast(int, x))


def _checked_tolerance(value: object) -> float | None:
    """X 允许的误差是 None 或非负的有限数。"""
    if value is None:
        return None
    if not _is_real_number(value):
        raise PlotlibTypeError('formula.x_tolerance_type', value=value)
    if not 0 <= (tolerance := float(cast(float, value))) < math.inf:
        raise PlotlibValueError('formula.x_tolerance_value', value=value)
    return tolerance


def _run_layered(parsed: Formula, sel: Selection, targets: tuple[int | None, ...], groups: Group | None,
                 x: int | Literal['index'] | None, x_tolerance: float | None, units: str | tuple[str, ...] | None,
                 label: str | Callable | None, all_name: str) -> DataSet:
    """`run_formula` 用到别的样品时的算法：按行、按层求值，再按输出里最细的一层组成数据集。"""
    source = sel.dataset
    data = LayerData(source, sample_views(sel), _group_members(parsed, groups, sel), x, x_tolerance)
    _check_places(parsed, data)
    layers: tuple[FormulaLayer, ...] = parsed.layers if parsed.rows else ('sample',)
    outputs = parsed.outputs or ('',)
    layer = parsed.layer
    found: dict[int | str, list] = {unit: [] for unit in data.units(layer)}
    with np.errstate(all='ignore'), warnings.catch_warnings():
        warnings.simplefilter('ignore', RuntimeWarning)
        for target in targets:                          # 套用 y 时每个通道各算一遍，按 each 的顺序排列
            data.begin(target)
            for (variable, calc), row_layer in zip(parsed._steps, layers):
                data.run(variable, row_layer, calc)
            for unit, columns in found.items():
                columns += [data.named(name, layer, unit) for name in outputs]
    if layer == 'sample':
        result = _sample_result(parsed, sel, data, targets, found, units, label)
    else:
        result = _unit_result(parsed, data, targets, found, units, {'all': all_name} if layer == 'all' else {})
    _warn_gaps([gap for view in data.views.values()
                for gap in _view_gaps(view, [i for i, channel in enumerate(view.channels)
                                             if (view.id, channel) in data.used], None, None)])
    return result


def _group_members(parsed: Formula, groups: Group | None, sel: Selection) -> dict[str, list[int]]:
    """公式用到的分组方案，``{组名: 样品号}``；组内样品都要在选区里。"""
    if not parsed.uses_groups and (groups is None or not parsed.uses_order):
        return {}
    if groups is None or not groups.names:
        raise PlotlibValueError('formula.groups_missing')
    available = {sel.dataset.sample_idx[column] for column in sel.columns}
    members = {name: groups.sample_ids(name) for name in groups.names}
    for name, samples in members.items():
        if missing := [sample for sample in samples if sample not in available]:
            raise PlotlibValueError('compute.group_samples_missing', group=name, missing=missing)
    return members


def _check_places(parsed: Formula, data: LayerData) -> None:
    """计算前核对逐层写法里的样品、组和组内位置都存在，报错指出是哪一处。"""
    def problem(path: Path) -> FormulaError | None:
        if path.group is None:
            if path.sample in data.views:
                return None
            return FormulaError('formula.path_sample', start, end, sample=path.sample, available=list(data.views))
        if path.group != 'own' and path.group >= len(data.group_names):
            return FormulaError('formula.path_group', start, end, group=path.group, count=len(data.group_names))
        if path.sample is None:
            return None
        chosen = data.group_names if path.group == 'own' else (data.group_names[path.group],)
        for name in chosen:                             # 写「本组」时每一组都要有这个位置
            if path.sample >= len(data.groups[name]):
                return FormulaError('formula.path_member', start, end, group=name, index=path.sample,
                                    count=len(data.groups[name]))
        return None

    for row, start, end, path in parsed._paths:
        if (error := problem(path)) is not None:
            raise _in_box(error, row, 'expression')


def _output_titles(parsed: Formula, targets: tuple[int | None, ...], titles: Mapping[int, str]) -> list[str]:
    """分行公式各结果列的默认标题：变量名，逐通道套用时后面接「(通道标题)」。"""
    return [name if target is None else f'{name}({titles[target]})' for target in targets for name in parsed.outputs]


def _sample_result(parsed: Formula, sel: Selection, data: LayerData, targets: tuple[int | None, ...],
                   found: Mapping[int | str, list], units: str | tuple[str, ...] | None,
                   label: str | Callable | None) -> DataSet:
    """每个样品一份结果：接在原通道后面，曲线要和样品自己的 X 一致。"""
    results, sources = {}, {}
    for sample, view in data.views.items():
        rows = view.values.shape[0]
        for value in found[sample]:
            if isinstance(value, Curve) and value.owner != ('sample', sample):
                common_curve([data.sample_curve(np.empty(rows), sample), value])
        block = np.column_stack([_as_column(_plain(value), rows) for value in found[sample]])
        titles = dict(zip(view.channels, view.units))
        if parsed.rows:
            names, defaults = ([f'{view.name}_{name}' for _ in targets for name in parsed.outputs],
                               _output_titles(parsed, targets, titles))
        else:                                           # 单个字符串：只引用了别的样品的通道，标题从原数据集里找
            titles = {channel: data.source.units[position]
                      for (_, channel), position in data.source.column_positions.items()}
            names, defaults = None, [parsed.default_title(titles, y=target) for target in targets]
        results[sample] = ResultColumns(block, units=defaults if units is None else None, names=names)
        sources[sample] = (None if targets == (None,) else
                           [data.source.column_positions[(sample, target)] for target in targets if target is not None
                            for _ in parsed.outputs or ('',)])
    return _merge(sel, results, units=units, label=None if parsed.rows else 'formula' if label is None else label,
                  sources=sources)


def _unit_result(parsed: Formula, data: LayerData, targets: tuple[int | None, ...], found: Mapping[int | str, list],
                 units: str | tuple[str, ...] | None, renamed: Mapping[int | str, str]) -> DataSet:
    """每组（或全部）一个新样品，只有结果列；结果是曲线时通道 0 放 X，全是数时只有一行。"""
    titles = {channel: data.source.units[position] for (_, channel), position in data.source.column_positions.items()}
    defaults = _output_titles(parsed, targets, titles)
    headers = list(defaults if units is None else _checked_units(units, len(defaults)))
    result = DataSet()
    for index, (unit, values) in enumerate(found.items()):
        base = common_curve(value for value in values if isinstance(value, Curve))
        columns: list[np.ndarray] = []
        if base is not None:
            if base.x is None:
                raise PlotlibValueError('formula.x_output')
            columns.append(base.x)
        rows = 1 if base is None else len(base.values)
        columns += [_as_column(_plain(value), rows) for value in values]
        count = len(columns)
        block = DataSet().form_array(np.column_stack(columns), [renamed.get(unit, str(unit))] * count,
                                     ([data.x_title] if base is not None else []) + headers, index, repeat_times=count)
        block.father_idx = [-1] * count                 # 由几个样品算出，没有单一来源
        block.initial_idx = [-1] * count
        result.expandata(block)
    return result


def _plain(value: Any) -> Any:
    """曲线取出数值，一个数原样返回。"""
    return value.values if isinstance(value, Curve) else value


def _checked_each(each: object, uses_y: bool) -> tuple[int | None, ...]:
    """套用的通道：用了 y 时是不重复的通道号（NumPy 整数转成 int）；没用 y 时是 ``(None,)``，只算一遍。"""
    if not uses_y:
        if each is not None:
            raise PlotlibValueError('formula.each_unused')
        return (None,)
    if each is None:
        raise PlotlibValueError('formula.each_missing')
    items: list[Any]
    if _is_index(each):
        items = [each]
    elif isinstance(each, (str, bytes)) or not isinstance(each, Iterable):
        raise PlotlibTypeError('formula.each_type', value=each)
    else:
        items = list(each)
    if not all(_is_index(item) for item in items):
        raise PlotlibTypeError('formula.each_type', value=each)
    if not items:
        raise PlotlibValueError('formula.each_empty')
    channels: list[int] = []
    for channel in map(int, items):
        if channel in channels:
            raise PlotlibValueError('formula.each_duplicate', channel=channel)
        channels.append(channel)
    return tuple(channels)


# ══════════════════════════════════════════════
# 分行公式：行、变量与输出
# ══════════════════════════════════════════════
def _checked_rows(formula: object) -> tuple[tuple[tuple[str, str], ...], tuple[FormulaLayer, ...]]:
    """分行公式的各行 ``(变量, 表达式)`` 和各行的层：至少一行、不超过上限，没写层的是每个样品。"""
    try:
        rows = list(formula)                            # type: ignore[call-overload]
    except TypeError:
        raise PlotlibTypeError('formula.type', value=formula) from None
    if not rows:
        raise PlotlibValueError('formula.empty')
    if len(rows) > MAX_ROWS:
        raise PlotlibValueError('formula.too_many_rows', count=len(rows), limit=MAX_ROWS)
    for number, row in enumerate(rows, 1):
        if not (isinstance(row, (tuple, list)) and len(row) in (2, 3) and all(isinstance(part, str) for part in row)):
            raise PlotlibTypeError('formula.row_type', row=number, value=row)
        if len(row) == 3 and row[2] not in LAYERS:
            raise PlotlibValueError('formula.row_layer', row=number, value=row[2], choices=', '.join(LAYERS))
    return (tuple((row[0], row[1]) for row in rows),
            tuple(cast(FormulaLayer, row[2]) if len(row) == 3 else 'sample' for row in rows))


def _identifier(text: str) -> tuple[str | None, int, int]:
    """
    按 Python 语法把一个框读成单个名字：``(规整后的名字, 起, 止)``，起止是去掉首尾空白那段在框里的位置。

    不是恰好一个名字时（关键字、``True``、``a.b``、带括号、带注释等）名字为 None。
    """
    body = text.strip()
    start = len(text) - len(text.lstrip())
    end = start + len(body)
    if not body or len(body) > MAX_LENGTH:
        return None, start, end
    try:
        node = ast.parse(body, mode='eval').body
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None, start, end
    whole = (isinstance(node, ast.Name) and node.col_offset == 0 and node.end_lineno == 1
             and node.end_col_offset == len(body.encode('utf-8')))      # 名字要占满整个框，后面不能跟注释
    return (node.id if whole and isinstance(node, ast.Name) else None), start, end


def _reserved(name: str) -> bool:
    """变量不能用的名字：通道 ``cN``、``y``、函数名、常数、科学常数的前缀 ``const``。"""
    return bool(_CHANNEL.fullmatch(name)) or name in ('y', _CONST) or name in _FUNCTIONS or name in _CONSTANTS


def _variable(text: str, row: int, earlier: Mapping[str, int]) -> str:
    """检查第 *row* 行的变量框，得规整后的变量名。"""
    if not text.strip():
        raise _in_box(FormulaError('formula.variable_empty', 0, len(text)), row, 'variable')
    name, start, end = _identifier(text)
    if name is None:
        raise _in_box(FormulaError('formula.variable_invalid', start, end, text=text.strip()), row, 'variable')
    if _reserved(name):
        raise _in_box(FormulaError('formula.variable_reserved', start, end, name=name), row, 'variable')
    if name in earlier:
        raise _in_box(FormulaError('formula.variable_duplicate', start, end, name=name, first=earlier[name]),
                      row, 'variable')
    return name


def _outputs(outputs: object, variables: Mapping[str, int]) -> tuple[str, ...]:
    """检查输出栏，得规整后的变量名；None 时输出最后一行。"""
    if outputs is None:
        return (list(variables)[-1],)
    try:
        items = [outputs] if isinstance(outputs, str) else list(outputs)    # type: ignore[call-overload]
    except TypeError:
        raise PlotlibTypeError('formula.outputs_type', value=outputs) from None
    if not all(isinstance(item, str) for item in items):
        raise PlotlibTypeError('formula.outputs_type', value=outputs)
    if not items:
        raise _in_box(FormulaError('formula.outputs_empty', 0, 0), None, 'output')
    chosen: list[str] = []
    for text in items:
        name, start, end = _identifier(text)
        if name is None:
            raise _in_box(FormulaError('formula.output_invalid', start, end, text=text.strip()), None, 'output')
        if name not in variables:
            raise _in_box(FormulaError('formula.output_unknown', start, end, name=name), None, 'output')
        if name in chosen:
            raise _in_box(FormulaError('formula.output_duplicate', start, end, name=name), None, 'output')
        chosen.append(name)
    return tuple(chosen)


def _channels(names: Iterable[tuple[int, int, int | None]]) -> tuple[int, ...]:
    """记下的通道写法里用到的固定通道号（不含 y），去重后从小到大。"""
    return tuple(sorted({channel for _, _, channel in names if channel is not None}))


def _uses_y(names: Iterable[tuple[int, int, int | None]]) -> bool:
    """记下的通道写法里有没有 y。"""
    return any(channel is None for _, _, channel in names)


def _expression(text: str, names: list[tuple[int, int, int | None]], places: list[tuple[int, int, Path]],
                calls: list[tuple[int, int, str]], earlier: Mapping[str, int] | None = None,
                later: Mapping[str, int] | None = None, layer: FormulaLayer = 'sample',
                layer_of: Mapping[str, FormulaLayer] | None = None) -> tuple[_Calc, int]:
    """
    检查一个表达式框，得计算函数和节点数；报错的位置是在这个框里的字符位置。

    *earlier* 是前面行定义的变量（单个字符串的公式为 None），*later* 是这一行和后面行才定义的变量，
    *layer* 是这一行的层，*layer_of* 是前面行的变量各属于哪一层。用到的通道、逐层写法、
    遍历和成员次序函数记进 *names*、*places*、*calls*。
    """
    if not text.strip():
        raise FormulaError('formula.empty', 0, len(text))
    if len(text) > MAX_LENGTH:
        raise FormulaError('formula.too_long', 0, len(text), length=len(text), limit=MAX_LENGTH)
    if (comment := text.find('#')) >= 0:               # 注释会被解析器丢掉，原文和实际计算的就对不上了
        raise FormulaError('formula.unsupported', comment, comment + 1, position=comment + 1, text='#')
    body = text.lstrip()
    lead = len(text) - len(body)                       # 开头的空白不交给解析器（否则报缩进错误），位置要加回来
    try:
        tree = ast.parse(body, mode='eval').body
    except SyntaxError as error:
        start = lead + _line_start(body, error.lineno or 1) + max((error.offset or 1) - 1, 0)
        raise FormulaError('formula.syntax', start, start + 1, detail=error.msg, position=start + 1) from None
    except (RecursionError, MemoryError):
        raise FormulaError('formula.too_complex', 0, len(text), depth=MAX_DEPTH, nodes=MAX_NODES) from None
    nodes, depth = _measure(tree)
    if nodes > MAX_NODES or depth > MAX_DEPTH:
        raise FormulaError('formula.too_complex', 0, len(text), depth=MAX_DEPTH, nodes=MAX_NODES)
    box = _Box(body, lead, names, earlier, later or {}, places, calls, layer, layer_of or {})
    calc = _compile(tree, box)                         # 节点数、深度已在上面查过，递归不会太深
    if (layer != 'sample' or places) and _member_set(tree, box) is not None:
        raise FormulaError('formula.members_left', 0, len(text))
    return calc, nodes


# ══════════════════════════════════════════════
# 编译：按白名单检查语法树，同时生成计算函数
# ══════════════════════════════════════════════
def _measure(tree: ast.expr) -> tuple[int, int]:
    """表达式节点数和最大深度（不用递归，太深的树也不会爆栈）；要在递归的 `_compile` 之前查。"""
    count, deepest, stack = 0, 0, [(tree, 1)]
    while stack:
        node, depth = stack.pop()
        count += 1
        deepest = max(deepest, depth)
        stack.extend((child, depth + 1) for child in ast.iter_child_nodes(node) if isinstance(child, ast.expr))
    return count, deepest


@dataclass(frozen=True)
class _Box:
    """正在编译的一个表达式框：去掉开头空白的原文、开头空白的字符数，以及框里的名字怎么解析。"""

    body: str
    lead: int
    names: list[tuple[int, int, int | None]]            # 记下用到的通道：(起, 止, 通道号)，起止是在框里的位置；y 记 None
    earlier: Mapping[str, int] | None                   # 前面行定义的变量 → 行；单个字符串的公式为 None
    later: Mapping[str, int]                            # 这一行和后面行才定义的变量 → 行，引用了给专门的报错
    places: list[tuple[int, int, Path]]                 # 记下用到的逐层写法：(起, 止, 写法)
    calls: list[tuple[int, int, str]]                   # 记下用到的遍历和成员次序函数：(起, 止, 函数名)
    layer: FormulaLayer                                 # 这一行的层；在 per_sample、per_group 的括号里是换到的那一层
    layer_of: Mapping[str, FormulaLayer]                # 前面行的变量 → 层


def _compile(node: ast.expr, box: _Box) -> _Calc:
    """
    检查一个节点并生成它的计算函数：每种写法一个 ``case``，检查和计算写在一处。

    不在白名单的写法报 `FormulaError`，带出错处的位置；子节点按原文顺序编译，先写错的先报。
    数字一律转成 NumPy 浮点，标量和整列走同一套运算。
    """
    match node:
        case ast.Constant(value=value):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                start, end, text = _locate(box, node)
                raise FormulaError('formula.constant', start, end, value=value, position=start + 1, text=text)
            try:
                number = np.float64(value)
            except OverflowError:                       # 超出浮点范围的整数，和 1e1000 一样当无穷大
                number = np.float64(np.inf)
            return lambda env: number
        case ast.Name(id=name):
            return _name(node, name, box)
        case ast.Attribute(value=ast.Name(id=prefix), attr=name) if prefix == _CONST:    # 取属性只放行这一种，且只查表
            if name not in _SCIENCE:
                start, end, _ = _locate(box, node)
                raise FormulaError('formula.const_unknown', start, end, name=name, position=start + 1)
            science = _SCIENCE[name]
            return lambda env: science
        case ast.Attribute() if (steps := _path_steps(node)) is not None:
            path = _path(node, steps, box)
            return lambda env: env[path]
        case ast.BinOp(left=left, op=op, right=right):
            if type(op) not in _BINARY:
                start, end, text = _locate(box, node)
                if isinstance(op, ast.BitXor):
                    raise FormulaError('formula.caret', start, end, position=start + 1, text=text)
                if isinstance(op, _BITWISE):
                    raise FormulaError('formula.bitwise', start, end, position=start + 1, text=text)
                raise FormulaError('formula.unsupported', start, end, position=start + 1, text=text)
            binary = _BINARY[type(op)]
            first, second = _compile(left, box), _compile(right, box)
            return lambda env: apply(binary, first(env), second(env))
        case ast.UnaryOp(op=op, operand=operand):
            if type(op) not in _UNARY:
                start, end, text = _locate(box, node)
                if isinstance(op, _BITWISE):
                    raise FormulaError('formula.bitwise', start, end, position=start + 1, text=text)
                raise FormulaError('formula.unsupported', start, end, position=start + 1, text=text)
            unary, inner = _UNARY[type(op)], _compile(operand, box)
            return lambda env: apply(unary, inner(env))
        case ast.Compare(left=left, ops=ops, comparators=comparators):
            if any(type(op) not in _COMPARE for op in ops):          # in、is 之类不收
                start, end, text = _locate(box, node)
                raise FormulaError('formula.unsupported', start, end, position=start + 1, text=text)
            tests = [_COMPARE[type(op)] for op in ops]
            operands = [_compile(operand, box) for operand in (left, *comparators)]

            def compare(env):
                # 链式比较 a < b < c 等于 (a < b) and (b < c)，中间的 b 只算一次
                result, current = None, operands[0](env)
                for test, operand in zip(tests, operands[1:]):
                    following = operand(env)
                    step = apply(test, current, following)
                    result = step if result is None else apply(np.logical_and, result, step)
                    current = following
                return result
            return compare
        case ast.BoolOp(op=op, values=values):                       # and、or 只有这两种
            logic = _BOOL[type(op)]
            operands = [_compile(operand, box) for operand in values]

            def combine(env):
                result = operands[0](env)
                for operand in operands[1:]:            # 逐点计算，两边都会算（不短路）
                    result = apply(logic, result, operand(env))
                return result
            return combine
        case ast.IfExp(test=test, body=chosen, orelse=other):
            yes, condition, no = (_compile(operand, box) for operand in (chosen, test, other))
            return lambda env: apply(np.where, condition(env), yes(env), no(env))
        case ast.Call(func=ast.Name(id=name) as func, args=args, keywords=keywords):
            if name not in _FUNCTIONS:
                start, end, text = _locate(box, func)
                raise FormulaError('formula.function_unknown', start, end, name=name, position=start + 1,
                                   choices=', '.join(_FUNCTIONS))
            function, least, most = _FUNCTIONS[name], _CATALOG[name].required, len(_CATALOG[name].parameters)
            expected = str(least) if least == most else f'{least}~{most}'
            if keywords or not least <= len(args) <= most or any(isinstance(arg, ast.Starred) for arg in args):
                start, end, text = _locate(box, node)
                raise FormulaError('formula.function_args', start, end, name=name, expected=expected,
                                   given=len(args) + len(keywords), position=start + 1, text=text)
            if name in _PER_LAYER:
                return _per_layer(node, name, args[0], box)
            if name in ORDERED_FUNCTIONS:
                return _ordered(node, name, args[0], box)
            arguments = [_compile(arg, box) for arg in args]
            if name in MEMBER_REDUCTIONS:
                return lambda env: reduce_members(name, function, *(argument(env) for argument in arguments))
            return lambda env: apply(function, *(argument(env) for argument in arguments))
    start, end, text = _locate(box, node)        # 其余写法（取属性、下标、lambda、:= 等）一律不收
    raise FormulaError('formula.unsupported', start, end, position=start + 1, text=text)


def _name(node: ast.Name, name: str, box: _Box) -> _Calc:
    """名字只在这里解析：依次认通道 ``cN``、当前通道 ``y``、前面行的变量、常数，都不是就报错。"""
    if found := _CHANNEL.fullmatch(name):
        channel = int(found.group(1))
        box.names.append((*_span(box, node), channel))
        return lambda env: env[channel]
    if name == 'y':                                     # 当前通道：计算时由 each 逐个给出
        box.names.append((*_span(box, node), None))
        return lambda env: env['y']
    if box.earlier is not None and name in box.earlier:
        return lambda env: env[name]
    if name in _CONSTANTS:
        constant = _CONSTANTS[name]
        return lambda env: constant
    start, end, _ = _locate(box, node)
    if _SAMPLE_STEP.fullmatch(name) or _GROUP_STEP.fullmatch(name):      # 只写了样品或组
        raise FormulaError('formula.path_incomplete', start, end, text=name, position=start + 1)
    if name == _CONST:                                  # 只写了前缀
        raise FormulaError('formula.const_name', start, end, position=start + 1)
    if name in box.later:
        raise FormulaError('formula.variable_later', start, end, name=name, defined=box.later[name],
                           position=start + 1)
    if box.earlier is not None:
        raise FormulaError('formula.name_unknown_rows', start, end, name=name, position=start + 1)
    raise FormulaError('formula.name_unknown', start, end, name=name, position=start + 1)


def _per_layer(node: ast.expr, name: str, inner: ast.expr, box: _Box) -> _Calc:
    """``per_sample(式子)``、``per_group(式子)``：式子按那一层检查和编译，每个成员要得到一个结果。"""
    layer = _PER_LAYER[name]
    box.calls.append((*_span(box, node), name))
    inside = replace(box, layer=layer)
    calc = _compile(inner, inside)
    if _member_set(inner, inside) is not None:
        start, end, text = _locate(box, inner)
        raise FormulaError('formula.per_left', start, end, name=name, text=text, position=start + 1)
    return lambda env: cast(LayerScope, env).each(layer, calc)


def _ordered(node: ast.expr, name: str, inner: ast.expr, box: _Box) -> _Calc:
    """``position(p)`` 等成员次序函数：括号里只能是一个通道、``y`` 或前面行的变量，且分得出成员。"""
    box.calls.append((*_span(box, node), name))
    key: int | str | None = None
    if isinstance(inner, ast.Name):
        _compile(inner, box)                            # 认名字、记下通道；写错的在这里报
        found = _CHANNEL.fullmatch(inner.id)
        if found:
            key = int(found.group(1))
        elif inner.id == 'y' or box.layer_of.get(inner.id, 'all') != 'all':
            key = inner.id
    if key is None:
        start, end, text = _locate(box, inner)
        raise FormulaError('formula.ordered_name', start, end, name=name, text=text, position=start + 1)
    return lambda env: cast(LayerScope, env).ordered(name, key)


def _path_steps(node: ast.expr) -> tuple[str | None, str | None, str] | None:
    """逐层写法拆成 ``(组, 样品, 最后一段)``，没写的为 None；不是这种写法时返回 None。"""
    match node:
        case ast.Attribute(value=ast.Attribute(value=ast.Name(id=group), attr=sample), attr=last):
            return (group, sample, last) if _GROUP_STEP.fullmatch(group) and _SAMPLE_STEP.fullmatch(sample) else None
        case ast.Attribute(value=ast.Name(id=first), attr=last):
            if _SAMPLE_STEP.fullmatch(first):
                return None, first, last
            if _GROUP_STEP.fullmatch(first):
                return first, None, last
    return None


def _path(node: ast.expr, steps: tuple[str | None, str | None, str], box: _Box) -> Path:
    """检查一处逐层写法并记下来：最后一段是通道、``y`` 或前面行的变量，层要对得上。"""
    first, second, last = steps
    start, end, text = _locate(box, node)
    if first == 'g' and box.layer == 'all':
        raise FormulaError('formula.path_own_group', start, end, text=text, position=start + 1)
    name: int | str
    if found := _CHANNEL.fullmatch(last):
        name = int(found.group(1))
    elif last == 'y' or (box.earlier is not None and last in box.earlier):
        name = last
    elif first is not None and second is None and _SAMPLE_STEP.fullmatch(last):         # 写到组内样品就停了
        raise FormulaError('formula.path_incomplete', start, end, text=text, position=start + 1)
    elif last in box.later:
        raise FormulaError('formula.variable_later', start, end, name=last, defined=box.later[last], position=start + 1)
    else:
        raise FormulaError('formula.path_name', start, end, text=text, name=last, position=start + 1)
    layer = 'sample' if isinstance(name, int) or name == 'y' else box.layer_of[name]
    if layer == 'all' or (layer == 'group' and second is not None):
        raise FormulaError('formula.path_layer', start, end, text=text, name=last, position=start + 1)
    if isinstance(name, int) or name == 'y':            # 默认标题只换最后一段
        tail = end - len(text[text.rindex('.') + 1:].lstrip())
        box.names.append((tail, end, name if isinstance(name, int) else None))
    group = None if first is None else 'own' if first == 'g' else int(first[1:])
    path = Path(group, None if second is None else int(second[1:]), name)
    box.places.append((start, end, path))
    return path


def _member_set(node: ast.expr, box: _Box) -> tuple | None:
    """
    一段表达式得到的是哪些成员的值：None 表示已经是一个结果。

    汇总函数把成员收成一个；其余写法里几处成员要是同一批，混用不同的成员时报错。
    """
    if isinstance(node, ast.Name):
        layer = 'sample' if _CHANNEL.fullmatch(node.id) or node.id == 'y' else box.layer_of.get(node.id)
        if layer is None or LAYERS.index(layer) >= LAYERS.index(box.layer):
            return None
        return (layer, 'own' if box.layer == 'group' else 'all')
    if (steps := _path_steps(node)) is not None:
        first, second, last = steps
        if second is not None or box.layer_of.get(last) == 'group':
            return None
        return ('sample', 'own' if first == 'g' else first)
    if isinstance(node, ast.Call):
        if isinstance(node.func, ast.Name) and (inner := _PER_LAYER.get(node.func.id)) is not None:
            if LAYERS.index(inner) >= LAYERS.index(box.layer):
                return None
            return (inner, 'own' if box.layer == 'group' else 'all')
        found = [_member_set(arg, box) for arg in node.args]
        if isinstance(node.func, ast.Name) and node.func.id in MEMBER_REDUCTIONS and found[0] is not None:
            if all(members is None for members in found[1:]):
                return None
            found = [*found, ('mixed',)]                # 汇总的设置（如百分位数）不能也是各成员的值
    else:
        found = [_member_set(child, box) for child in ast.iter_child_nodes(node) if isinstance(child, ast.expr)]
    batches = {members for members in found if members is not None}
    if len(batches) > 1:
        start, end, text = _locate(box, node)
        raise FormulaError('formula.members_mixed', start, end, text=text, position=start + 1)
    return next(iter(batches), None)


def _locate(box: _Box, node: ast.expr) -> tuple[int, int, str]:
    """节点在框里的字符位置 ``(起, 止)`` 和那一段原文。"""
    start, end = _span(box, node)
    return start, end, box.body[start - box.lead:end - box.lead]


def _span(box: _Box, node: ast.expr) -> tuple[int, int]:
    """节点在框里的字符位置（ast 给的列号按 UTF-8 字节算，这里换成字符）。"""
    def offset(line: int | None, column: int | None) -> int:
        line, column = line or 1, column or 0
        start = _line_start(box.body, line)
        text = box.body[start:].split('\n', 1)[0]
        return box.lead + start + len(text.encode('utf-8')[:column].decode('utf-8', errors='ignore'))

    return (offset(node.lineno, node.col_offset),
            offset(node.end_lineno, node.end_col_offset))


def _line_start(body: str, line: int) -> int:
    """第 *line* 行（从 1 起）在 *body* 里的起始字符位置。"""
    return sum(len(text) + 1 for text in body.split('\n')[:line - 1])
