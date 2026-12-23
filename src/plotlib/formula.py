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
"""
import ast
import math
import re
import warnings
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

import numpy as np
from scipy import constants as _scipy_constants

from .compute import (_REDUCTIONS, ResultColumns, _checked_selection, _merge, _view_gaps, _warn_gaps, butterworth,
                      derivative, integrate, onset, sample_views, smooth)
from .dataset import DataSet, _is_index
from .errors import PlotlibTypeError, PlotlibValueError
from .i18n import tr
from .selection import Selection

MAX_LENGTH = 1000           # 公式最多多少个字符
MAX_DEPTH = 32              # 语法树最多几层
MAX_NODES = 200             # 最多多少个表达式节点（数、名字、运算、调用）
MAX_ROWS = 32               # 分行公式最多几行
MAX_TOTAL_NODES = 500       # 分行公式各行加起来最多多少个表达式节点

_CHANNEL = re.compile(r'c(0|[1-9][0-9]*)')               # c0、c1……：只认 ASCII 数字，不收前导零
_CONSTANTS = {'pi': np.float64(np.pi), 'e': np.float64(np.e), 'inf': np.float64(np.inf),
              'nan': np.float64(np.nan)}
_CONST = 'const'                                         # 科学常数的前缀：const.k、const.F……
_BINARY = {ast.Add: np.add, ast.Sub: np.subtract, ast.Mult: np.multiply, ast.Div: np.divide, ast.Pow: np.power}
_UNARY = {ast.UAdd: np.positive, ast.USub: np.negative, ast.Not: np.logical_not}
_COMPARE = {ast.Lt: np.less, ast.LtE: np.less_equal, ast.Gt: np.greater, ast.GtE: np.greater_equal,
            ast.Eq: np.equal, ast.NotEq: np.not_equal}
_BOOL = {ast.And: np.logical_and, ast.Or: np.logical_or}
_BITWISE = (ast.BitAnd, ast.BitOr, ast.Invert)            # 提示改用 and、or、not
_Env = Mapping[int | str, Any]          # 求值时的环境：{通道号: 一列, 变量: 前面行算出的值}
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
    values = np.asarray(values)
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


# 函数名 → (函数, 最少参数个数, 最多参数个数)；加函数就在这里加一行。
# 只收结果仍是「一列」或「一个数」的：改变行数的（如 diff）、返回几个结果的（如 modf）不收。
_FUNCTIONS: dict[str, tuple[Callable[..., object], int, int]] = {
    # 逐点：幂、根号、指数与对数
    'abs': (np.abs, 1, 1),
    'sqrt': (np.sqrt, 1, 1),
    'cbrt': (np.cbrt, 1, 1),            # 负数也能开立方（(-8)**(1/3) 得 NaN）
    'square': (np.square, 1, 1),
    'exp': (np.exp, 1, 1),
    'exp2': (np.exp2, 1, 1),
    'expm1': (np.expm1, 1, 1),          # exp(x) - 1，x 很小时更准
    'log': (np.log, 1, 1),
    'ln': (np.log, 1, 1),
    'log2': (np.log2, 1, 1),
    'log10': (np.log10, 1, 1),
    'log1p': (np.log1p, 1, 1),          # ln(1 + x)，x 很小时更准
    # 逐点：三角、反三角、相位与求模
    'sin': (np.sin, 1, 1),
    'cos': (np.cos, 1, 1),
    'tan': (np.tan, 1, 1),
    'arcsin': (np.arcsin, 1, 1),
    'arccos': (np.arccos, 1, 1),
    'arctan': (np.arctan, 1, 1),
    'arctan2': (np.arctan2, 2, 2),      # arctan2(y, x)，不丢象限
    'hypot': (np.hypot, 2, 2),
    'rad2deg': (np.rad2deg, 1, 1),
    'deg2rad': (np.deg2rad, 1, 1),
    'sinc': (np.sinc, 1, 1),            # sin(πx) / (πx)
    # 逐点：双曲与反双曲
    'sinh': (np.sinh, 1, 1),
    'cosh': (np.cosh, 1, 1),
    'tanh': (np.tanh, 1, 1),
    'arcsinh': (np.arcsinh, 1, 1),
    'arccosh': (np.arccosh, 1, 1),
    'arctanh': (np.arctanh, 1, 1),
    # 逐点：取整与余数
    'floor': (np.floor, 1, 1),
    'ceil': (np.ceil, 1, 1),
    'trunc': (np.trunc, 1, 1),
    'round': (_round, 1, 2),            # round(x, 小数位数)；恰在一半时取偶数
    'mod': (np.mod, 2, 2),              # 余数和除数同号
    # 逐点：截断、符号与比较大小
    'clip': (np.clip, 3, 3),            # clip(x, 下限, 上限)
    'maximum': (np.maximum, 2, 2),      # 逐点取大（有 NaN 得 NaN），不是样品内汇总
    'minimum': (np.minimum, 2, 2),
    'fmax': (np.fmax, 2, 2),            # 逐点取大，遇 NaN 取另一个
    'fmin': (np.fmin, 2, 2),
    'sign': (np.sign, 1, 1),
    'copysign': (np.copysign, 2, 2),    # copysign(大小, 符号)
    'heaviside': (np.heaviside, 2, 2),  # heaviside(x, x 为 0 时的值)
    # 逐点：复数
    'real': (np.real, 1, 1),
    'imag': (np.imag, 1, 1),
    'conj': (np.conj, 1, 1),
    'angle': (_angle, 1, 2),            # angle(z, 1) 得角度
    # 逐点：特殊函数（标准库 math）
    'erf': (_scalar_math(math.erf), 1, 1),
    'erfc': (_scalar_math(math.erfc), 1, 1),
    'gamma': (_scalar_math(math.gamma), 1, 1),
    'lgamma': (_scalar_math(math.lgamma), 1, 1),
    # 整列：累计、导数、积分、相位展开、平滑与滤波（结果仍是一列）
    'cumsum': (np.cumsum, 1, 1),
    'cumprod': (np.cumprod, 1, 1),
    'index': (_index, 1, 1),            # index(y)：行序号 0, 1, …，没有 x 列时代替 x，如 derivative(y, index(y))
    'derivative': (_derivative, 2, 2),  # derivative(y, x)，x 要严格单调
    'cumtrapz': (_cumtrapz, 2, 2),      # cumtrapz(y, x)，梯形累计积分，从 0 开始
    'unwrap': (lambda x: np.unwrap(np.atleast_1d(x)), 1, 1),   # 相位（弧度）展开，去掉 2π 跳变
    'cummax': (_accumulate(np.maximum), 1, 1),
    'cummin': (_accumulate(np.minimum), 1, 1),
    'smooth': (_smooth, 1, 2),          # smooth(y, 窗口)，同登记的计算 smooth
    'lowpass': (_filter('lowpass'), 3, 4),      # lowpass(y, x, 截止频率, 阶数)，同登记的计算 filter
    'highpass': (_filter('highpass'), 3, 4),
    'bandpass': (_filter('bandpass'), 4, 5),    # bandpass(y, x, 下限, 上限, 阶数)
    # 条件与判断：比较、and、or、not、a if 条件 else b 直接写
    'where': (np.where, 3, 3),          # where(条件, 是, 否)
    'xor': (np.logical_xor, 2, 2),
    'isnan': (np.isnan, 1, 1),
    'isinf': (np.isinf, 1, 1),
    'isfinite': (np.isfinite, 1, 1),
    # 样品内汇总：跳过 NaN，结果是一个数
    'min': (_sample_reduction(_REDUCTIONS['min']), 1, 1),
    'max': (_sample_reduction(_REDUCTIONS['max']), 1, 1),
    'mean': (_sample_reduction(_REDUCTIONS['mean']), 1, 1),
    'median': (_sample_reduction(_REDUCTIONS['median']), 1, 1),
    'std': (_sample_reduction(_REDUCTIONS['std']), 1, 1),        # 样本标准差（ddof=1）
    'var': (_sample_reduction(lambda values: _REDUCTIONS['std'](values) ** 2), 1, 1),   # 样本方差
    'first': (_sample_reduction(_REDUCTIONS['first']), 1, 1),    # 第一个有效值
    'last': (_sample_reduction(_REDUCTIONS['last']), 1, 1),
    'sum': (_sample_reduction(np.sum), 1, 1),
    'prod': (_sample_reduction(np.prod), 1, 1),
    'sem': (_sample_reduction(_REDUCTIONS['sem']), 1, 1),        # 标准误差
    'rms': (_sample_reduction(lambda values: np.sqrt(np.mean(np.abs(values) ** 2))), 1, 1),   # 均方根
    'ptp': (_sample_reduction(np.ptp), 1, 1),                    # 最大 - 最小
    'percentile': (_sample_percentile, 2, 2),                    # percentile(x, 0～100)
    'trapz': (_trapz, 2, 2),                                     # trapz(y, x)，梯形积分
    'onset': (_onset, 2, 5),                                     # onset(y, x, 平滑, 窗口, 阈值%)，后三个可省
}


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
    ``round(x, digits)`` 的小数位数是整数，范围为 -308 到 308。
    ``min max mean median std var sem rms first last sum prod ptp percentile trapz`` 是样品内汇总（跳过 NaN，``std``、``var``
    是样本统计量），结果是一个数，再和整列一起运算，如 ``c1 / max(c1)``、``c1 - first(c1)``。
    ``maximum``、``minimum`` 是逐点取大、取小。``where(条件, 是, 否)``、``xor``、``isnan``、``isinf``、
    ``isfinite`` 和比较、``and``、``or``、``not`` 一起做筛选和分段。常数有 ``pi``、``e``、``inf``、``nan``，
    科学常数见 `formula_constants`。

    Returns
    -------
    mapping of str to tuple of int
        只读映射，元组依次为最少、最多位置参数数目。

    Examples
    --------
    >>> from plotlib import formula_functions
    >>> formula_functions()['round'], formula_functions()['where']
    ((1, 2), (3, 3))
    """
    return MappingProxyType({name: (least, most) for name, (_, least, most) in _FUNCTIONS.items()})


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


def parse_formula(formula: str | Iterable[tuple[str, str]], *,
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

    Parameters
    ----------
    formula : str or iterable of (str, str)
        公式，如 ``'sqrt(c1**2 + c2**2)'``，或 ``[('base', 'first(c1)'), ('d', 'c1 - base')]``。
        变量名按 Python 的规则只能是单个名字，不能是 ``cN``、``y``、函数名、常数或 ``const``，各行不重复；
        只能用前面行的变量。最多 32 行，各行合起来最多 500 个数和运算。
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
        *formula* 不是字符串，也不是两个字符串一组的行；*outputs* 不是字符串或字符串的列表。
    ValueError
        公式为空、太长、太复杂、行太多，或有语法错误、不允许的写法（含 ``#`` 注释）；写成 ``^`` 时提示幂运算用 ``**``；
        变量名、输出写得不对；单个字符串的公式给了 *outputs*。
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
        calc, _ = _expression(formula, names)
        names.sort()
        return Formula(formula, _channels(names), (), (), (), _uses_y(names), (('', calc),), tuple(names))
    rows = _checked_rows(formula)
    declared: dict[str, int] = {}                       # 各行写对了的变量最早在哪一行，用来提示「在后面才定义」
    for number, (variable, _) in enumerate(rows, 1):
        if (name := _identifier(variable)[0]) is not None and not _reserved(name):
            declared.setdefault(name, number)
    earlier: dict[str, int] = {}                        # 已经定义的变量 → 行
    names, steps, total = [], [], 0
    for number, (variable, expression) in enumerate(rows, 1):
        name = _variable(variable, number, earlier)
        later = {other: row for other, row in declared.items() if other not in earlier}
        try:
            calc, nodes = _expression(expression, names, earlier, later)
            total += nodes
            if total > MAX_TOTAL_NODES:
                raise FormulaError('formula.rows_too_complex', 0, len(expression), nodes=MAX_TOTAL_NODES)
        except FormulaError as error:
            raise _in_box(error, number, 'expression') from None
        earlier[name] = number
        steps.append((name, calc))
    source = '\n'.join(f'{variable.strip()} = {expression.strip()}' for variable, expression in rows)
    return Formula(source, _channels(names), rows, tuple(earlier), _outputs(outputs, earlier), _uses_y(names),
                   tuple(steps), ())


def run_formula(sel: Selection | DataSet, formula: str | Iterable[tuple[str, str]], *,
                outputs: str | Iterable[str] | None = None,
                each: int | np.integer | Iterable[int | np.integer] | None = None,
                units: str | Iterable[str] | None = None, label: str | Callable | None = None) -> DataSet:
    """
    对选区里的每个样品按公式算出结果，追加为新通道，组成新的数据集；原数据集不变。

    公式按样品独立求值。使用 ``y`` 时，每个所选通道单独执行整份公式。
    分行计算中的中间值保留标量或一维数组的原形状，选入 *outputs* 的值才会转换成结果列。
    用 ``index(cN)`` 或 ``index(y)`` 可生成与该通道等长的零基序号，供求导、积分、滤波和起始点检测作为 X。

    Parameters
    ----------
    sel : Selection or DataSet
        选区：决定算哪些样品、公式能用哪些通道；直接给数据集等于选全部列。
    formula : str or iterable of (str, str)
        公式：一个表达式的字符串，或分行的 ``[(变量, 表达式), ...]``，写法见 `parse_formula`。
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

    Returns
    -------
    DataSet
        每个所选样品保留全部原通道，末尾追加结果列。标量结果（如 ``mean(c1)``）铺满该样品的有效行，
        布尔结果写为 1.0 或 0.0。公式产生的 NaN 或无穷大保留。
        逐通道套用 ``y`` 时，结果列的 ``father_idx`` 指向套用的那个通道。

    Raises
    ------
    TypeError, ValueError
        公式或输出不合法（见 `parse_formula`），分行公式给了 *label*，用了 ``y`` 没给 *each* 或没用却给了，
        *each* 不是通道号、为空或重复，或函数实参、标题数目和命名参数不符合相应接口的要求。
    KeyError
        公式用到的通道（含 *each* 里的）不在某个样品的选区里（报错指出样品和通道）。

    Warns
    -----
    PlotlibWarning
        公式用到的通道或 *each* 里的通道中间有缺测时，算完发一条，选区里没用到的通道不算；
        键是 ``'compute.interior_gaps'``，``values['gaps']`` 同 `~plotlib.compute.interior_gaps`。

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
    """
    parsed = parse_formula(formula, outputs=outputs)
    if parsed.rows and label is not None:
        raise PlotlibValueError('formula.label_rows')
    targets = _checked_each(each, parsed.uses_y)
    sel = _checked_selection(sel)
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
def _checked_rows(formula: object) -> tuple[tuple[str, str], ...]:
    """分行公式的各行：至少一行、不超过上限，每行是 (变量, 表达式) 两个字符串。"""
    try:
        rows = list(formula)                            # type: ignore[call-overload]
    except TypeError:
        raise PlotlibTypeError('formula.type', value=formula) from None
    if not rows:
        raise PlotlibValueError('formula.empty')
    if len(rows) > MAX_ROWS:
        raise PlotlibValueError('formula.too_many_rows', count=len(rows), limit=MAX_ROWS)
    for number, row in enumerate(rows, 1):
        if not (isinstance(row, (tuple, list)) and len(row) == 2 and all(isinstance(part, str) for part in row)):
            raise PlotlibTypeError('formula.row_type', row=number, value=row)
    return tuple((variable, expression) for variable, expression in rows)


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


def _expression(text: str, names: list[tuple[int, int, int | None]], earlier: Mapping[str, int] | None = None,
                later: Mapping[str, int] | None = None) -> tuple[_Calc, int]:
    """
    检查一个表达式框，得计算函数和节点数；报错的位置是在这个框里的字符位置。

    *earlier* 是前面行定义的变量（单个字符串的公式为 None），*later* 是这一行和后面行才定义的变量。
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
    box = _Box(body, lead, names, earlier, later or {})
    return _compile(tree, box), nodes                  # 节点数、深度已在上面查过，递归不会太深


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
            return lambda env: binary(first(env), second(env))
        case ast.UnaryOp(op=op, operand=operand):
            if type(op) not in _UNARY:
                start, end, text = _locate(box, node)
                if isinstance(op, _BITWISE):
                    raise FormulaError('formula.bitwise', start, end, position=start + 1, text=text)
                raise FormulaError('formula.unsupported', start, end, position=start + 1, text=text)
            unary, inner = _UNARY[type(op)], _compile(operand, box)
            return lambda env: unary(inner(env))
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
                    step = test(current, following)
                    result = step if result is None else np.logical_and(result, step)
                    current = following
                return result
            return compare
        case ast.BoolOp(op=op, values=values):                       # and、or 只有这两种
            logic = _BOOL[type(op)]
            operands = [_compile(operand, box) for operand in values]

            def combine(env):
                result = operands[0](env)
                for operand in operands[1:]:            # 逐点计算，两边都会算（不短路）
                    result = logic(result, operand(env))
                return result
            return combine
        case ast.IfExp(test=test, body=chosen, orelse=other):
            yes, condition, no = (_compile(operand, box) for operand in (chosen, test, other))
            return lambda env: np.where(condition(env), yes(env), no(env))
        case ast.Call(func=ast.Name(id=name) as func, args=args, keywords=keywords):
            if name not in _FUNCTIONS:
                start, end, text = _locate(box, func)
                raise FormulaError('formula.function_unknown', start, end, name=name, position=start + 1,
                                   choices=', '.join(_FUNCTIONS))
            function, least, most = _FUNCTIONS[name]
            expected = str(least) if least == most else f'{least}~{most}'
            if keywords or not least <= len(args) <= most or any(isinstance(arg, ast.Starred) for arg in args):
                start, end, text = _locate(box, node)
                raise FormulaError('formula.function_args', start, end, name=name, expected=expected,
                                   given=len(args) + len(keywords), position=start + 1, text=text)
            arguments = [_compile(arg, box) for arg in args]
            return lambda env: function(*(argument(env) for argument in arguments))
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
    if name == _CONST:                                  # 只写了前缀
        raise FormulaError('formula.const_name', start, end, position=start + 1)
    if name in box.later:
        raise FormulaError('formula.variable_later', start, end, name=name, defined=box.later[name],
                           position=start + 1)
    if box.earlier is not None:
        raise FormulaError('formula.name_unknown_rows', start, end, name=name, position=start + 1)
    raise FormulaError('formula.name_unknown', start, end, name=name, position=start + 1)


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
