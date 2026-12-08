"""用表达式逐样品生成一列新通道。

公式用 Python 的写法，``cN`` 表示原数据集的通道 N：

>>> import numpy as np
>>> from plotlib import DataSet, run_formula
>>> data = DataSet().form_array(np.array([[0., 3., 4.]]), ['A'] * 3, ['t', 'Re', 'Im'], 7, 3)
>>> run_formula(data, 'sqrt(c1**2 + c2**2)', units='|Z| (ohm)').data[:, -1].tolist()
[5.0]

文本先用标准库 `ast` 拆成语法树，再由这里的小求值器逐个节点计算。求值器只认识数字、``cN``、常数
（``pi``、``e``、``inf``、``nan``）、四则与乘方、正负号、比较、``and``、``or``、``not``、``a if 条件 else b``
和函数表里的函数，别的写法没有对应的处理，一律报错；全程不用 `eval`、`exec`、`compile`，
用户的文本不会被当成代码执行。计算交给 NumPy，数值口径（除零、溢出、复数）与 NumPy 一致；
比较和逻辑逐点计算，条件两边的分支都会算，结果是真假时存成 1、0。
"""
import ast
import math
import re
import warnings
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType

import numpy as np

from .compute import (_REDUCTIONS, ResultColumns, _checked_selection, derivative, merge, sample_views,
                      smooth)
from .dataset import DataSet
from .errors import PlotlibTypeError, PlotlibValueError
from .selection import Selection

MAX_LENGTH = 1000           # 公式最多多少个字符
MAX_DEPTH = 32              # 语法树最多几层
MAX_NODES = 200             # 最多多少个表达式节点（数、名字、运算、调用）

_CHANNEL = re.compile(r'c(0|[1-9][0-9]*)')               # c0、c1……：只认 ASCII 数字，不收前导零
_CONSTANTS = {'pi': np.float64(np.pi), 'e': np.float64(np.e), 'inf': np.float64(np.inf),
              'nan': np.float64(np.nan)}
_BINARY = {ast.Add: np.add, ast.Sub: np.subtract, ast.Mult: np.multiply, ast.Div: np.divide, ast.Pow: np.power}
_UNARY = {ast.UAdd: np.positive, ast.USub: np.negative, ast.Not: np.logical_not}
_COMPARE = {ast.Lt: np.less, ast.LtE: np.less_equal, ast.Gt: np.greater, ast.GtE: np.greater_equal,
            ast.Eq: np.equal, ast.NotEq: np.not_equal}
_BOOL = {ast.And: np.logical_and, ast.Or: np.logical_or}
_BITWISE = (ast.BitAnd, ast.BitOr, ast.Invert)            # 提示改用 and、or、not


class FormulaError(PlotlibValueError):
    """
    公式写错了，并且能指出写错的位置。

    除了消息键和参数，还带出错处在原文里的字符位置，供界面标出；仍是 `ValueError`。

    Attributes
    ----------
    start, end : int
        出错处的字符位置，从 0 起、左闭右开（按字符算，不是字节，算上开头的空白）。

    Examples
    --------
    >>> from plotlib import FormulaError, parse_formula
    >>> text = '  c1^2'
    >>> try:
    ...     parse_formula(text)
    ... except FormulaError as error:
    ...     print(error.key, text[error.start:error.end])
    formula.caret c1^2
    """

    def __init__(self, key: str, start: int, end: int, /, **values: object):
        super().__init__(key, **values)
        self.start = start
        self.end = end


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


def _round(x, digits=0):
    """四舍五入到 *digits* 位小数（恰在一半时取偶数，同 NumPy）。"""
    return np.round(x, _whole(digits, 'round', 2))


def _angle(z, degrees=0):
    """复数的辐角；第二个参数非 0 时得角度。"""
    return np.angle(z, deg=bool(_scalar(degrees, 'angle', 2)))


def _smooth(y, window=5):
    """居中滑动平均，同登记的计算 ``smooth``（窗口是不小于 3 的奇数）。"""
    y, = _as_columns(y)
    return smooth(y[:, None], window=_whole(window, 'smooth', 2))[:, 0]


def _accumulate(ufunc):
    """逐行累计（如累计最大值）；写成一个数时当一行。"""
    return lambda x: ufunc.accumulate(np.atleast_1d(x))


def _derivative(y, x):
    """对 x 求导，同登记的计算 ``derivative``（x 要严格单调）。"""
    y, x = _as_columns(y, x)
    return derivative(y[:, None], x=x)[:, 0]


def _cumtrapz(y, x):
    """梯形法累计积分，第一行是 0，行数不变。"""
    y, x = _as_columns(y, x)
    if y.size == 0:
        return y
    return np.concatenate([[0.0], np.cumsum((y[1:] + y[:-1]) / 2 * np.diff(x))])


def _trapz(y, x):
    """梯形法积分，得一个数。"""
    y, x = _as_columns(y, x)
    return np.trapezoid(y, x)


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
    # 整列：累计、导数、积分、相位展开（结果仍是一列）
    'cumsum': (np.cumsum, 1, 1),
    'cumprod': (np.cumprod, 1, 1),
    'derivative': (_derivative, 2, 2),  # derivative(y, x)，x 要严格单调
    'cumtrapz': (_cumtrapz, 2, 2),      # cumtrapz(y, x)，梯形累计积分，从 0 开始
    'unwrap': (lambda x: np.unwrap(np.atleast_1d(x)), 1, 1),   # 相位（弧度）展开，去掉 2π 跳变
    'cummax': (_accumulate(np.maximum), 1, 1),
    'cummin': (_accumulate(np.minimum), 1, 1),
    'smooth': (_smooth, 1, 2),          # smooth(y, 窗口)，同登记的计算 smooth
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
}


def formula_functions() -> Mapping[str, tuple[int, int]]:
    """
    公式里能用的函数，``{函数名: (最少参数个数, 最多参数个数)}``；只读。

    大多逐点计算；``cumsum``、``derivative(y, x)``、``cumtrapz(y, x)``、``unwrap`` 等对整列计算，结果仍是一列；
    ``min max mean median std var sem rms first last sum prod ptp percentile trapz`` 是样品内汇总（跳过 NaN，``std``、``var``
    是样本统计量），结果是一个数，再和整列一起运算，如 ``c1 / max(c1)``、``c1 - first(c1)``。
    ``maximum``、``minimum`` 是逐点取大、取小。``where(条件, 是, 否)``、``xor``、``isnan``、``isinf``、
    ``isfinite`` 和比较、``and``、``or``、``not`` 一起做筛选和分段。常数有 ``pi``、``e``、``inf``、``nan``。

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
        原文。
    channels : tuple of int
        用到的原通道号，去重后从小到大；常量公式为 ``()``。

    Examples
    --------
    >>> from plotlib import parse_formula
    >>> formula = parse_formula('c2 - c0 + c2')
    >>> formula.text, formula.channels
    ('c2 - c0 + c2', (0, 2))
    """

    text: str
    channels: tuple[int, ...]
    _tree: ast.expr
    _names: tuple[tuple[int, int, int], ...]          # 原文里每处通道写法：(起, 止, 通道号)

    def default_title(self, titles: Mapping[int, str]) -> str:
        """
        结果列的默认标题：把公式里的 ``cN`` 换成通道 N 的列标题，其余照原文，去掉首尾空白。

        按解析时记下的位置替换：``c1`` 不会误伤 ``c10``，换进来的列标题里即使有 ``c2`` 也不会再被替换，
        全角写的 ``ｃ１`` 也一样换掉。标题是单行：公式原文里的换行和连续空白折成一个空格，换进来的列标题原样保留。

        Parameters
        ----------
        titles : mapping of int to str
            ``{通道号: 列标题}``，要包含 ``self.channels`` 里的每个通道。

        Returns
        -------
        str
            展开通道标题后的显示文案，不改动公式原文。

        Raises
        ------
        KeyError
            *titles* 缺少公式引用的通道。

        Examples
        --------
        >>> from plotlib import parse_formula
        >>> parse_formula('c1 / c0').default_title({0: 'Freq(Hz)', 1: "Zs'(ohm)"})
        "Zs'(ohm) / Freq(Hz)"
        """
        def single_line(piece: str) -> str:
            return re.sub(r'\s+', ' ', piece)

        pieces, cursor = [], 0
        for start, end, channel in self._names:
            pieces += [single_line(self.text[cursor:start]), titles[channel]]
            cursor = end
        return (''.join(pieces) + single_line(self.text[cursor:])).strip()

    def _evaluate(self, columns: Mapping[int, np.ndarray], rows: int) -> np.ndarray:
        """按通道数值求值，结果整理成一列 *rows* 行（一个数时铺满）。"""
        with np.errstate(all='ignore'), warnings.catch_warnings():
            warnings.simplefilter('ignore', RuntimeWarning)
            result = np.asarray(_calc(self._tree, columns))
        if result.dtype == bool:                        # 比较、判断的结果存成 1、0
            result = result.astype(np.float64)
        return np.broadcast_to(result, (rows,)).copy()


def parse_formula(text: str) -> Formula:
    """
    检查公式，不计算。

    能写的：数字，``cN``（原通道号 N，不收前导零），常数 ``pi``、``e``、``inf``、``nan``，``+ - * / **``，正负号，括号，
    比较 ``< <= > >= == !=``（可以连写，如 ``10 <= c0 <= 1000``），``and``、``or``、``not``，
    ``a if 条件 else b``，以及 `formula_functions` 里的函数（按位置传参）。别的写法一律报错；
    写成 ``&``、``|``、``~`` 时提示逻辑运算用 ``and``、``or``、``not``。

    Parameters
    ----------
    text : str
        公式，如 ``'sqrt(c1**2 + c2**2)'``。

    Returns
    -------
    Formula
        检查过的公式。

    Raises
    ------
    TypeError
        *text* 不是字符串。
    ValueError
        公式为空、太长、太复杂，或有语法错误、不允许的写法（含 ``#`` 注释）；写成 ``^`` 时提示幂运算用 ``**``。
        能指出位置的错误是 `FormulaError`（``start``、``end`` 属性是出错处的字符位置，从 0 起、左闭右开），
        报错文字里的位置从 1 数起。

    Notes
    -----
    写法按 Python 的规则规整：全角的 ``ｃ１`` 等同 ``c1``；通道号只认 ASCII 数字。

    Examples
    --------
    >>> from plotlib import parse_formula
    >>> parse_formula('c1 / max(c1)').channels
    (1,)
    """
    if not isinstance(text, str):
        raise PlotlibTypeError('formula.type', value=text)
    if not text.strip():
        raise PlotlibValueError('formula.empty')
    if len(text) > MAX_LENGTH:
        raise PlotlibValueError('formula.too_long', length=len(text), limit=MAX_LENGTH)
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
        raise PlotlibValueError('formula.too_complex', depth=MAX_DEPTH, nodes=MAX_NODES) from None
    nodes, depth = _measure(tree)
    if nodes > MAX_NODES or depth > MAX_DEPTH:
        raise PlotlibValueError('formula.too_complex', depth=MAX_DEPTH, nodes=MAX_NODES)
    names: list[tuple[int, int, int]] = []
    _check(tree, body, lead, names)
    names.sort()
    return Formula(text, tuple(sorted({channel for _, _, channel in names})), tree, tuple(names))


def run_formula(sel: Selection | DataSet, text: str, *, units: str | Iterable[str] | None = None,
                label: str | Callable | None = None) -> DataSet:
    """
    对选区里的每个样品按公式算出一列，追加为新通道，组成新的数据集；原数据集不变。

    和脚本里手写 `sample_views` 循环、再 `~plotlib.compute.merge` 相同。

    Parameters
    ----------
    sel : Selection or DataSet
        选区：决定算哪些样品、公式能用哪些通道；直接给数据集等于选全部列。
    text : str
        公式，写法见 `parse_formula`。
    units : str or iterable of str, optional
        结果列标题，可含物理单位。传字符串或仅含一个字符串的可迭代对象。
        None 时把公式里的 ``cN`` 换成原列标题，``''`` 表示明确不写标题。
    label : str or callable, optional
        结果列名字接在样品名后面的部分，默认 ``'formula'``，如 ``S0_formula``。

    Returns
    -------
    DataSet
        每个所选样品保留全部原通道，末尾追加结果列。标量结果（如 ``mean(c1)``）铺满该样品的有效行，
        布尔结果写为 1.0 或 0.0。公式产生的 NaN 或无穷大保留。

    Raises
    ------
    TypeError, ValueError
        公式不合法（见 `parse_formula`），或函数实参、标题数目和命名参数不符合相应接口的要求。
    KeyError
        公式用到的通道不在某个样品的选区里（报错指出样品和通道）。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib import DataSet, run_formula, sample_views, select
    >>> data = DataSet().form_array(np.array([[0., -3.], [1., 4.]]), ['A', 'A'], ['t (s)', 'V'], 7, 2)
    >>> masked = run_formula(select(data, 'V'), 'where(c1 > 0, c1, nan)', units='正值电压 (V)')
    >>> view = next(sample_views(masked))
    >>> view.channels, view[2].tolist()
    ((0, 1, 2), [nan, 4.0])
    """
    formula = parse_formula(text)
    sel = _checked_selection(sel)
    results = {}
    for view in sample_views(sel):
        columns = {channel: view[channel] for channel in formula.channels}     # 没选的通道在这里报错
        values = formula._evaluate(columns, view.values.shape[0])
        title = formula.default_title(dict(zip(view.channels, view.units))) if units is None else None
        results[view.id] = ResultColumns(values, units=title)
    return merge(sel, results, units=units, label='formula' if label is None else label)


# ══════════════════════════════════════════════
# 检查与求值：两边认的节点一一对应
# ══════════════════════════════════════════════
def _measure(tree: ast.expr) -> tuple[int, int]:
    """表达式节点数和最大深度（不用递归，太深的树也不会爆栈）。"""
    count, deepest, stack = 0, 0, [(tree, 1)]
    while stack:
        node, depth = stack.pop()
        count += 1
        deepest = max(deepest, depth)
        stack.extend((child, depth + 1) for child in ast.iter_child_nodes(node) if isinstance(child, ast.expr))
    return count, deepest


def _check(node: ast.expr, body: str, lead: int, names: list[tuple[int, int, int]]) -> None:
    """逐个节点核对白名单，记下用到的通道；不认识的写法报 `FormulaError`，带出错处的位置。"""
    match node:
        case ast.Constant(value=value):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                start, end, text = _locate(body, lead, node)
                raise FormulaError('formula.constant', start, end, value=value, position=start + 1, text=text)
        case ast.Name(id=name):
            if found := _CHANNEL.fullmatch(name):
                names.append((*_span(body, lead, node), int(found.group(1))))
            elif name not in _CONSTANTS:
                start, end, text = _locate(body, lead, node)
                raise FormulaError('formula.name_unknown', start, end, name=name, position=start + 1)
        case ast.BinOp(left=left, op=op, right=right):
            if type(op) not in _BINARY:
                start, end, text = _locate(body, lead, node)
                if isinstance(op, ast.BitXor):
                    raise FormulaError('formula.caret', start, end, position=start + 1, text=text)
                if isinstance(op, _BITWISE):
                    raise FormulaError('formula.bitwise', start, end, position=start + 1, text=text)
                raise FormulaError('formula.unsupported', start, end, position=start + 1, text=text)
            _check(left, body, lead, names)
            _check(right, body, lead, names)
        case ast.UnaryOp(op=op, operand=operand):
            if type(op) not in _UNARY:
                start, end, text = _locate(body, lead, node)
                if isinstance(op, _BITWISE):
                    raise FormulaError('formula.bitwise', start, end, position=start + 1, text=text)
                raise FormulaError('formula.unsupported', start, end, position=start + 1, text=text)
            _check(operand, body, lead, names)
        case ast.Compare(left=left, ops=ops, comparators=comparators):
            if any(type(op) not in _COMPARE for op in ops):          # in、is 之类不收
                start, end, text = _locate(body, lead, node)
                raise FormulaError('formula.unsupported', start, end, position=start + 1, text=text)
            for operand in (left, *comparators):
                _check(operand, body, lead, names)
        case ast.BoolOp(values=values):                              # and、or 只有这两种
            for operand in values:
                _check(operand, body, lead, names)
        case ast.IfExp(test=test, body=chosen, orelse=other):
            for operand in (chosen, test, other):
                _check(operand, body, lead, names)
        case ast.Call(func=ast.Name(id=name) as func, args=args, keywords=keywords):
            if name not in _FUNCTIONS:
                start, end, text = _locate(body, lead, func)
                raise FormulaError('formula.function_unknown', start, end, name=name, position=start + 1,
                                   choices=', '.join(_FUNCTIONS))
            _, least, most = _FUNCTIONS[name]
            expected = str(least) if least == most else f'{least}~{most}'
            if keywords or not least <= len(args) <= most or any(isinstance(arg, ast.Starred) for arg in args):
                start, end, text = _locate(body, lead, node)
                raise FormulaError('formula.function_args', start, end, name=name, expected=expected,
                                   given=len(args) + len(keywords), position=start + 1, text=text)
            for arg in args:
                _check(arg, body, lead, names)
        case _:
            start, end, text = _locate(body, lead, node)
            raise FormulaError('formula.unsupported', start, end, position=start + 1, text=text)


def _calc(node: ast.expr, columns: Mapping[int, np.ndarray]):
    """求值：只处理 `_check` 放行的节点。数字一律转成 NumPy 浮点，标量和整列走同一套运算。"""
    match node:
        case ast.Constant(value=int() | float() as value):
            try:
                return np.float64(value)
            except OverflowError:                       # 超出浮点范围的整数，和 1e1000 一样当无穷大
                return np.float64(np.inf)
        case ast.Name(id=name):
            if found := _CHANNEL.fullmatch(name):
                return columns[int(found.group(1))]
            return _CONSTANTS[name]
        case ast.BinOp(left=left, op=op, right=right):
            return _BINARY[type(op)](_calc(left, columns), _calc(right, columns))
        case ast.UnaryOp(op=op, operand=operand):
            return _UNARY[type(op)](_calc(operand, columns))
        case ast.Compare(left=left, ops=ops, comparators=comparators):
            # 链式比较 a < b < c 等于 (a < b) and (b < c)，中间的 b 只算一次
            result, current = None, _calc(left, columns)
            for op, comparator in zip(ops, comparators):
                following = _calc(comparator, columns)
                step = _COMPARE[type(op)](current, following)
                result = step if result is None else np.logical_and(result, step)
                current = following
            return result
        case ast.BoolOp(op=op, values=values):
            result = _calc(values[0], columns)
            for operand in values[1:]:                  # 逐点计算，两边都会算（不短路）
                result = _BOOL[type(op)](result, _calc(operand, columns))
            return result
        case ast.IfExp(test=test, body=chosen, orelse=other):
            return np.where(_calc(test, columns), _calc(chosen, columns), _calc(other, columns))
        case ast.Call(func=ast.Name(id=name), args=args):
            return _FUNCTIONS[name][0](*(_calc(arg, columns) for arg in args))
    raise AssertionError(f'未检查的节点 {ast.dump(node)}')            # parse_formula 已经拦下，走不到这里


def _locate(body: str, lead: int, node: ast.expr) -> tuple[int, int, str]:
    """节点在原文里的字符位置 ``(起, 止)`` 和那一段原文。"""
    start, end = _span(body, lead, node)
    return start, end, body[start - lead:end - lead]


def _span(body: str, lead: int, node: ast.expr) -> tuple[int, int]:
    """节点在原文里的字符位置（ast 给的列号按 UTF-8 字节算，这里换成字符）。"""
    def offset(line: int | None, column: int | None) -> int:
        line, column = line or 1, column or 0
        start = _line_start(body, line)
        text = body[start:].split('\n', 1)[0]
        return lead + start + len(text.encode('utf-8')[:column].decode('utf-8', errors='ignore'))

    return (offset(node.lineno, node.col_offset),
            offset(node.end_lineno, node.end_col_offset))


def _line_start(body: str, line: int) -> int:
    """第 *line* 行（从 1 起）在 *body* 里的起始字符位置。"""
    return sum(len(text) + 1 for text in body.split('\n')[:line - 1])
