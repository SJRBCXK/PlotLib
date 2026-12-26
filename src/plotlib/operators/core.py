"""接收数值数组并返回数组的计算函数。

输入是一张「行 × 通道」的表，一维输入视为单通道。可直接调用这些函数处理数组，
也可通过 `~plotlib.run_operation` 按登记名在数据集上逐样品计算，由计算层处理选列、标题和归并。

>>> from plotlib.operators import normalize
>>> normalize([[-4.0], [2.0], [1.0]])
array([[-1.  ],
       [ 0.5 ],
       [ 0.25]])
"""
import math
import warnings
from collections.abc import Sequence
from dataclasses import dataclass, replace

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from ..dataset import _as_real, _is_index
from ..errors import PlotlibTypeError, PlotlibValueError


def _as_table(values, name: str) -> tuple[np.ndarray, bool]:
    """逐列算子的输入整理成二维（一维当一列），至少双精度；返回 ``(二维数组, 原来是否一维)``。"""
    data = np.asarray(values)
    if data.ndim not in (1, 2):
        raise PlotlibValueError('compute.values_dims', name=name, shape=data.shape)
    data = data.astype(np.promote_types(data.dtype, np.float64))
    return (data[:, None], True) if data.ndim == 1 else (data, False)


def _row_norm(data: np.ndarray, order: int) -> np.ndarray:
    """
    通过缩放逐行计算 ``(Σ|x|^order)^(1/order)``，减少中间运算的上溢和下溢。

    取模前将实数和整数提升到至少 ``float64``，将复数提升到至少 ``complex128``。
    对有限的非零缩放因子 *m*，按 ``m · (Σ(|x|/m)^order)^(1/order)`` 计算。
    正阶取行内最大模，负阶取最小模，使求和中的各项不超过 1。
    含 NaN 的行返回 NaN。正阶时，含无穷大的行返回无穷大，全零行返回 0。
    负阶时，全为无穷大的行返回无穷大，含 0 的行返回 0。
    """
    values = np.asarray(data)
    wide = np.complex128 if np.iscomplexobj(values) else np.float64
    x = np.abs(values.astype(np.promote_types(values.dtype, wide)))
    if x.shape[1] == 0:
        return np.zeros(x.shape[0])
    scale = np.max(x, axis=1) if order > 0 else np.min(x, axis=1)
    # 负阶时，溢出为无穷大的比值对求和的贡献为 0。
    with np.errstate(invalid='ignore', divide='ignore', over='ignore'):
        ratio = np.where(scale[:, None] > 0, x / scale[:, None], 0.0)
        norm = scale * np.sum(ratio ** order, axis=1) ** (1 / order)
    return np.where(np.isinf(scale), np.inf, norm)


def norm(values, *, order: int | np.integer = 2) -> np.ndarray:
    """
    逐行计算各列的范数，结果是一列。

    第 i 行的结果为 ``(Σ|x_ij|^order)^(1/order)``，如阻抗的模 ``|Z| = sqrt(Zs'^2 + Zs''^2)``。
    计算时按行内最大（负阶时最小）的模缩放，减少幂运算中的上溢和下溢；含 NaN 的行结果为 NaN。

    Parameters
    ----------
    values : array_like
        二维数组（行 × 列），如 `SampleView.values`；一维数组当作一列。
    order : int, default: 2
        非零整数阶数（NumPy 整数也行），可以为负。2 对应欧几里得范数。

    Returns
    -------
    numpy.ndarray
        一维数组，每行一个值。

    Raises
    ------
    TypeError
        *order* 不是整数（小数、``bool``、字符串都不算）。
    ValueError
        *order* 为 0；*values* 不是一维或二维数组。

    Examples
    --------
    >>> from plotlib import norm
    >>> norm([[3.0, 4.0], [6.0, 8.0]])
    array([ 5., 10.])
    """
    if not _is_index(order):
        raise PlotlibTypeError('compute.norm_order_type', value=order, type=type(order).__name__)
    if order == 0:
        raise PlotlibValueError('compute.norm_order_zero')
    data = np.asarray(values)
    if data.ndim not in (1, 2):
        raise PlotlibValueError('compute.norm_dims', shape=data.shape)
    return _row_norm(data.reshape(-1, 1) if data.ndim == 1 else data, int(order))


_NORMALIZE_METHODS = ('max', 'minmax')


def normalize(values, *, method: str = 'max') -> np.ndarray:
    """
    逐列归一化，行数不变。

    NaN 不参与找最大、最小，结果里原样保留。全零（``'max'``）或常数（``'minmax'``）的列没法归一化，结果为 NaN。

    Parameters
    ----------
    values : array_like
        二维数组（行 × 列），如 `SampleView.values`；一维数组当一列，结果也是一维。
    method : {'max', 'minmax'}, default: 'max'
        - ``'max'``：除以该列绝对值（复数取模）的最大值，有限实数结果在 -1 ~ 1，复数结果的模不超过 1；
        - ``'minmax'``：``(y - 最小) / (最大 - 最小)``，结果在 0 ~ 1，只收实数。

    Returns
    -------
    numpy.ndarray
        和 *values* 形状相同。

    Raises
    ------
    ValueError
        *method* 不认识；*values* 不是一维或二维。
    TypeError
        ``'minmax'`` 遇到复数。

    Examples
    --------
    >>> from plotlib.compute import normalize
    >>> normalize([[-4.0], [2.0], [1.0]])
    array([[-1.  ],
           [ 0.5 ],
           [ 0.25]])
    """
    if method not in _NORMALIZE_METHODS:
        raise PlotlibValueError('compute.normalize_method', method=method, choices=list(_NORMALIZE_METHODS))
    data, flat = _as_table(values, 'normalize')
    if method == 'minmax' and np.iscomplexobj(data):
        raise PlotlibTypeError('compute.normalize_complex')
    if data.shape[0] == 0:                                      # 全是 NaN 的样品裁完是 0 行：没有最大值可找
        return data[:, 0] if flat else data
    with np.errstate(invalid='ignore', divide='ignore'), warnings.catch_warnings():
        warnings.simplefilter('ignore', RuntimeWarning)         # 全是 NaN 的列：nanmax 会警告，结果照样是 NaN
        if method == 'max':
            scale = np.nanmax(np.abs(data), axis=0)
            result = data / np.where(scale > 0, scale, np.nan)
        else:
            low, high = np.nanmin(data, axis=0), np.nanmax(data, axis=0)
            span = high - low
            result = (data - low) / np.where(span > 0, span, np.nan)
    return result[:, 0] if flat else result


def smooth(values, *, window: int = 5) -> np.ndarray:
    """
    逐列居中滑动平均，行数不变。

    第 i 行的窗口以该行为中心，前后各取至多 ``window // 2`` 行。两端缺少的行不参与平均。
    半窗达到总行数减一时，每一行的窗口都覆盖整列。窗口内有 NaN 时，该行结果为 NaN。

    Parameters
    ----------
    values : array_like
        二维数组（行 × 列）；一维数组当一列，结果也是一维。
    window : int, default: 5
        窗口行数，不小于 3 的奇数。

    Returns
    -------
    numpy.ndarray
        和 *values* 形状相同。

    Raises
    ------
    TypeError
        *window* 不是整数（``bool``、小数都不算）。
    ValueError
        *window* 是偶数或小于 3；*values* 不是一维或二维。

    Examples
    --------
    >>> from plotlib.compute import smooth
    >>> smooth([[1.0], [2.0], [4.0], [8.0]], window=3)
    array([[1.5       ],
           [2.33333333],
           [4.66666667],
           [6.        ]])
    """
    if not _is_index(window):
        raise PlotlibTypeError('compute.smooth_window_type', value=window)
    if window < 3 or window % 2 == 0:
        raise PlotlibValueError('compute.smooth_window', value=window)
    data, flat = _as_table(values, 'smooth')
    if data.shape[0] == 0:
        return data[:, 0] if flat else data
    half = min(int(window) // 2, data.shape[0] - 1)                    # 半窗超过行数 - 1 时每行都已盖住整列，结果相同
    size = 2 * half + 1
    padded = np.pad(data, ((half, half), (0, 0)))                       # 两端补 0，只算总和
    counts = np.pad(np.ones(data.shape[0]), half)                       # 每个窗口里实际有几行
    sums = sliding_window_view(padded, size, axis=0).sum(axis=-1)
    sizes = sliding_window_view(counts, size).sum(axis=-1)
    result = sums / sizes[:, None]
    return result[:, 0] if flat else result


_ZERO_REFERENCES = ('first', 'min', 'max', 'mean')


def zero(values, *, at='first') -> np.ndarray:
    """
    逐列减去一个参考值，让曲线从 0 起或以某个值为零点，行数不变。

    NaN 不参与找参考值，结果里原样保留；全是 NaN 的列参考值也是 NaN，结果全为 NaN。

    Parameters
    ----------
    values : array_like
        二维数组（行 × 列）；一维数组当一列，结果也是一维。
    at : {'first', 'min', 'max', 'mean'}, default: 'first'
        参考值：

        - ``'first'``：该列第一个不是 NaN 的值（如让拉伸曲线的位移从 0 起）；
        - ``'min'``、``'max'``：该列的最小值、最大值，只收实数；
        - ``'mean'``：该列的平均值。

        复数没有大小顺序，只能用 ``'first'`` 或 ``'mean'``，整条曲线在复平面上平移。

    Returns
    -------
    numpy.ndarray
        和 *values* 形状相同。

    Raises
    ------
    ValueError
        *at* 不认识；*values* 不是一维或二维。
    TypeError
        ``'min'`` 或 ``'max'`` 遇到复数。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib.operators import zero
    >>> zero([[np.nan], [2.0], [1.0], [6.0]])
    array([[nan],
           [ 0.],
           [-1.],
           [ 4.]])
    >>> zero([1.0, 3.0, 5.0], at='mean')
    array([-2.,  0.,  2.])
    """
    if at not in _ZERO_REFERENCES:
        raise PlotlibValueError('compute.zero_at', at=at, choices=list(_ZERO_REFERENCES))
    data, flat = _as_table(values, 'zero')
    if np.iscomplexobj(data) and at in ('min', 'max'):
        raise PlotlibTypeError('compute.zero_complex', at=at)
    if data.shape[0] == 0:                                      # 全是 NaN 的样品裁完是 0 行：没有参考值可找
        return data[:, 0] if flat else data
    with np.errstate(invalid='ignore', divide='ignore'), warnings.catch_warnings():
        warnings.simplefilter('ignore', RuntimeWarning)         # 全是 NaN 的列：nanmin 等会警告，结果照样是 NaN
        if at == 'first':
            valid = ~np.isnan(data)
            rows = valid.argmax(axis=0)                         # 每列第一个有效值的行号（全无效时为 0）
            ref = data[rows, np.arange(data.shape[1])]
            ref = np.where(valid.any(axis=0), ref, np.nan)      # 全是 NaN 的列不靠碰巧，明确给 NaN
        elif at == 'min':
            ref = np.nanmin(data, axis=0)
        elif at == 'max':
            ref = np.nanmax(data, axis=0)
        else:
            ref = np.nanmean(data, axis=0)
        result = data - ref                                     # 无穷大减无穷大得 NaN，同样不警告
    return result[:, 0] if flat else result


def derivative(values, *, x) -> np.ndarray:
    """
    逐列对 x 求导，行数不变。

    用 `numpy.gradient`：中间各行用相邻两点的二阶差分（x 可以不等距），两端用一阶差分。

    Parameters
    ----------
    values : array_like
        二维数组（行 × 列）；一维数组当一列，结果也是一维。
    x : array_like or 'index'
        一维，长度等于行数；去掉 NaN 后至少 2 个值，且严格单调（递增或递减都行，隔着 NaN 也不能折返）。
        写 ``'index'`` 时按行序号 0, 1, …（步长 1）。

    Returns
    -------
    numpy.ndarray
        和 *values* 形状相同。

    Raises
    ------
    ValueError
        不到 2 行；*x* 不是一维、长度与行数不匹配、有效值不到 2 个、有重复值或不单调；*values* 不是一维或二维。
    TypeError
        *x* 是复数，或写成 ``'index'`` 以外的字符串。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib.compute import derivative
    >>> x = np.array([0.0, 1.0, 3.0, 4.0])
    >>> derivative((x ** 2)[:, None], x=x)[:, 0]
    array([1., 2., 6., 7.])
    """
    data, flat = _as_table(values, 'derivative')
    if data.shape[0] < 2:
        raise PlotlibValueError('compute.derivative_rows', count=data.shape[0])
    x = _as_x(x, data.shape[0], 'derivative')
    with np.errstate(invalid='ignore'):                         # 重复的 inf 相减得 NaN，下面照样判为不单调
        steps = np.diff(x[~np.isnan(x)])                        # 先去掉 NaN 再看相邻：隔着 NaN 折返也算
    if steps.size == 0 or not ((steps > 0).all() or (steps < 0).all()):
        raise PlotlibValueError('compute.derivative_x_monotonic')
    result = np.gradient(data, x, axis=0)
    return result[:, 0] if flat else result


def _is_real_number(value) -> bool:
    """整数或浮点数（含 NumPy 的），不算 bool 和复数。"""
    return isinstance(value, (int, float, np.integer, np.floating)) and not isinstance(value, bool)


def _is_finite(value) -> bool:
    """实数是不是有限值；超出浮点范围的整数（如 ``10 ** 400``）不算。"""
    try:
        return math.isfinite(float(value))
    except OverflowError:
        return False


def scale(values, *, factor: float = 1.0, offset: float = 0.0) -> np.ndarray:
    """
    计算 ``values * factor + offset``，保持输入形状。

    可用于换单位、整体平移或翻转。NaN 原样保留，支持复数输入。
    通过 `~plotlib.run_operation` 换算单位时，可用 *units* 指定新的列标题。

    Parameters
    ----------
    values : array_like
        二维数组（行 × 列）；一维数组当一列，结果也是一维。
    factor : float, default: 1.0
        乘数，有限实数。
    offset : float, default: 0.0
        乘完再加的数，有限实数。

    Returns
    -------
    numpy.ndarray
        和 *values* 形状相同。

    Raises
    ------
    TypeError
        *factor* 或 *offset* 不是实数（``bool``、复数、字符串都不算）。
    ValueError
        *factor* 或 *offset* 是无穷大、NaN 或超出浮点范围；*values* 不是一维或二维。

    Examples
    --------
    >>> from plotlib.operators import scale
    >>> scale([0.5, 1.0, 2.0], factor=1000)
    array([ 500., 1000., 2000.])
    >>> scale([1.0, 2.0], factor=-1, offset=0.5)
    array([-0.5, -1.5])
    """
    for name, value in (('factor', factor), ('offset', offset)):
        if not _is_real_number(value):
            raise PlotlibTypeError('compute.scale_type', name=name, value=value)
        if not _is_finite(value):
            raise PlotlibValueError('compute.scale_finite', name=name, value=value)
    data, flat = _as_table(values, 'scale')
    with np.errstate(over='ignore', invalid='ignore'):          # 超出范围得无穷大、inf × 0 得 NaN，照常给出
        result = data * factor + offset
    return result[:, 0] if flat else result


def _as_x(x, rows: int, name: str) -> np.ndarray:
    """算子的 x：一维实数（虚部全是 0 的复数也算）、长度等于行数，至少双精度；``'index'`` 是行序号 0, 1, …, rows − 1。"""
    if isinstance(x, str):
        if x != 'index':
            raise PlotlibTypeError('compute.x_text', name=name, value=x)
        return np.arange(rows, dtype=np.float64)
    x = np.asarray(x)
    if x.ndim != 1 or x.shape[0] != rows:
        raise PlotlibValueError('compute.x_shape', name=name, rows=rows, shape=x.shape)
    x = _as_real(x)
    if x is None:
        raise PlotlibTypeError('compute.x_complex', name=name)
    return x.astype(np.promote_types(x.dtype, np.float64))


def integrate(values, *, x) -> np.ndarray:
    """
    沿输入行序逐列对 x 做梯形法累积积分。

    第 i 行是从第 0 行积到第 i 行的有符号面积。相邻行按
    ``(y[k] + y[k+1]) / 2 * (x[k+1] - x[k])`` 累加。x 可不等距、重复或折返，差值保留原符号。
    第一行在 x 和 y 都非 NaN 时为 0。对每列，从首次出现 NaN 的行起结果为 NaN。
    零行输入返回同形状的空数组。

    Parameters
    ----------
    values : array_like
        二维数组（行 × 列）；一维数组当一列，结果也是一维。
    x : array_like or 'index'
        一维实数数组，长度等于行数。写 ``'index'`` 时按行序号 0, 1, …（步长 1）。

    Returns
    -------
    numpy.ndarray
        和 *values* 形状相同。

    Raises
    ------
    ValueError
        *x* 不是一维或长度不等于行数；*values* 不是一维或二维。
    TypeError
        *x* 是复数，或写成 ``'index'`` 以外的字符串。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib.operators import integrate
    >>> integrate([0.0, 1.0, 9.0, 16.0], x=np.array([0.0, 1.0, 3.0, 4.0]))
    array([ 0. ,  0.5, 10.5, 23. ])
    >>> np.isnan(integrate([np.nan, 1.0], x=[0.0, 1.0])).tolist()
    [True, True]
    """
    data, flat = _as_table(values, 'integrate')
    x = _as_x(x, data.shape[0], 'integrate')
    if data.shape[0] == 0:
        return data[:, 0] if flat else data
    with np.errstate(over='ignore', invalid='ignore'):          # 超出范围得无穷大、inf - inf 得 NaN，照常给出
        areas = (data[1:] + data[:-1]) / 2 * np.diff(x)[:, None]
    start = np.zeros((1, data.shape[1]), dtype=areas.dtype)
    start[0, np.isnan(data[0]) | np.isnan(x[0])] = np.nan       # 第 0 行就缺值：从这一行起都是 NaN
    result = np.concatenate([start, np.cumsum(areas, axis=0)])
    return result[:, 0] if flat else result


# ── 基线扣除 ──────────────────────────────────────
_BASELINE_ALGORITHMS = ('linear', 'modpoly', 'snip', 'arpls')
_BASELINE_GRIDDED = ('snip', 'arpls')          # 按相邻点算、假设等距的两种


def baseline(values, *, x, algorithm: str = 'modpoly', points: int = 5, degree: int = 2, half_window: int = 20,
             lam: float = 1e5) -> np.ndarray:
    """
    逐列估计基线，返回与输入同形状的基线数组。

    每列只使用 x 和 y 都有限的行，缺失或非有限的行在基线中记为 NaN。数据不足以拟合时，该列均为 NaN。
    只校验所选算法的参数。拟合前将每列按最大绝对值缩放，拟合后恢复量级，以减少中间计算上溢和下溢。
    数组调用可用 ``values - baseline(...)`` 求扣除后的值。用 ``run_operation(..., 'baseline')`` 时，
    每个输入通道依次追加扣除后的数据和基线。

    Parameters
    ----------
    values : array_like
        二维数组（行 × 列），只收实数；一维数组当一列，结果也是一维。
    x : array_like or 'index'
        一维实数数组，长度等于行数；写 ``'index'`` 时按行序号 0, 1, …（步长 1）。``'linear'``、``'modpoly'`` 按 x 拟合。
        ``'snip'``、``'arpls'`` 按相邻点算，要求有限值严格单调；有效行不等距时（包括 y 中间缺测留下的空洞）
        先插值到等距网格（见 `uniform_grid`）算基线，再插回原来的 x。
    algorithm : {'linear', 'modpoly', 'snip', 'arpls'}, default: 'modpoly'
        - ``'linear'``：端点直线。开头、末尾各 *points* 个有效点的平均连成直线，适合基线大致平直的数据；
        - ``'modpoly'``：迭代多项式（Lieber 与 Mahadevan-Jansen，2003）。用 *degree* 阶多项式拟合，
          把高出拟合线的点压到拟合线上再拟合，直到拟合线几乎不变；适合基线弯曲、峰较窄的光谱；
        - ``'snip'``：SNIP 削峰（Ryan 等，1988）。每个点和左右相隔 k 行的两点平均比较、取较小者，
          k 从 *half_window* 逐步减到 1（Morháč 等 1997 的递减窗口，峰肩不留尖刺），峰被逐层削平；
          *half_window* 要大于最宽的峰的半宽（按网格点数，等距时就是行数）；
        - ``'arpls'``：非对称重加权惩罚最小二乘（Baek 等，2015）。求一条平滑曲线，峰上方的点权重随残差自动变小；
          *lam* 越大越平滑。用 SciPy 的稀疏矩阵求解。
    points : int, default: 5
        ``'linear'`` 两端各取几个有效点平均，不小于 1。
    degree : int, default: 2
        ``'modpoly'`` 的多项式阶数，不小于 0。
    half_window : int, default: 20
        ``'snip'`` 的最大半宽（网格点数，等距时就是行数），不小于 1。
    lam : float, default: 1e5
        ``'arpls'`` 的平滑度，有限正数。合适的值和点数有关：点少或基线弯得厉害时调小（几百个点常用 1e2～1e4）。

    Returns
    -------
    numpy.ndarray
        和 *values* 形状相同。

    Raises
    ------
    ValueError
        *algorithm* 不认识；所选算法的参数超出范围；*x* 不是一维或长度不等于行数；*values* 不是一维或二维；
        ``'snip'``、``'arpls'`` 时 *x* 的有限值不严格单调。
    TypeError
        所选算法的参数类型不对（整数参数不收 ``bool`` 和小数）；*values* 或 *x* 是复数；*x* 写成 ``'index'`` 以外的字符串。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib.operators import baseline
    >>> x = np.arange(6.0)
    >>> y = x + np.array([0.0, 0.0, 5.0, 0.0, 0.0, 0.0])        # 直线 y = x 上一个尖峰
    >>> baseline(y, x=x, algorithm='linear', points=2)
    array([0., 1., 2., 3., 4., 5.])
    """
    if algorithm not in _BASELINE_ALGORITHMS:
        raise PlotlibValueError('compute.baseline_algorithm', algorithm=algorithm, choices=list(_BASELINE_ALGORITHMS))
    # 逐个校验算法参数，以便错误消息指出具体参数，双语检查也能识别对应的键。
    if algorithm == 'linear':
        if not _is_index(points):
            raise PlotlibTypeError('compute.baseline_points', value=points)
        if points < 1:
            raise PlotlibValueError('compute.baseline_points', value=points)
    elif algorithm == 'modpoly':
        if not _is_index(degree):
            raise PlotlibTypeError('compute.baseline_degree', value=degree)
        if degree < 0:
            raise PlotlibValueError('compute.baseline_degree', value=degree)
    elif algorithm == 'snip':
        if not _is_index(half_window):
            raise PlotlibTypeError('compute.baseline_half_window', value=half_window)
        if half_window < 1:
            raise PlotlibValueError('compute.baseline_half_window', value=half_window)
    else:
        if not _is_real_number(lam):
            raise PlotlibTypeError('compute.baseline_lam', value=lam)
        if not (_is_finite(lam) and lam > 0):
            raise PlotlibValueError('compute.baseline_lam', value=lam)
    data, flat = _as_table(values, 'baseline')
    if np.iscomplexobj(data):
        raise PlotlibTypeError('compute.baseline_complex', algorithm=algorithm)
    x = _as_x(x, data.shape[0], 'baseline')
    gridded = algorithm in _BASELINE_GRIDDED
    if gridded and not _strictly_monotonic(x):
        raise PlotlibValueError('compute.baseline_x_monotonic', algorithm=algorithm)
    result = np.full(data.shape, np.nan)
    for column in range(data.shape[1]):
        valid = np.isfinite(data[:, column]) & np.isfinite(x)
        y_valid, x_valid = data[valid, column], x[valid]
        size = float(np.abs(y_valid).max()) if y_valid.size else 0.0
        size = size if size > 0 else 1.0
        y_valid = y_valid / size                    # 缩到 1 附近再算：几种算法都和量级成比例，避免平方溢出
        if algorithm == 'linear':
            found = _linear_baseline(x_valid, y_valid, int(points))
        elif algorithm == 'modpoly':
            found = _modpoly_baseline(x_valid, y_valid, int(degree))
        else:                                       # 按相邻点算的两种：不等距时在等距网格上算、再插回原来的 x
            grid = _uniform_grid(y_valid, x_valid)
            on_grid = (_snip_baseline(grid.y, int(half_window)) if algorithm == 'snip'
                       else _arpls_baseline(grid.y, float(lam)))
            found = None if on_grid is None else _back_to_rows(grid, on_grid, x_valid)
        if found is not None:
            result[valid, column] = found * size
    return result[:, 0] if flat else result


def _linear_baseline(x: np.ndarray, y: np.ndarray, points: int) -> np.ndarray | None:
    """端点直线；有效点不到 2 × *points* 或两端的 x 平均相同时为 None。"""
    if y.size < 2 * points:
        return None
    x0, y0 = x[:points].mean(), y[:points].mean()
    x1, y1 = x[-points:].mean(), y[-points:].mean()
    if x1 == x0:
        return None
    return y0 + (x - x0) * (y1 - y0) / (x1 - x0)


def _modpoly_baseline(x: np.ndarray, y: np.ndarray, degree: int, tol: float = 1e-3,
                      max_iter: int = 250) -> np.ndarray | None:
    """迭代多项式：拟合 → 高出拟合线的点压到拟合线上 → 再拟合，拟合线的相对变化小于 *tol* 时停。"""
    if y.size <= degree or np.ptp(x) == 0:
        return None
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', np.exceptions.RankWarning)     # 点少、阶数高时拟合病态，结果照样可用
        work = y.copy()
        fit = np.polynomial.Polynomial.fit(x, work, degree)(x)          # fit 会把 x 映射到 [-1, 1]，高阶也稳定
        for _ in range(max_iter):
            work = np.minimum(work, fit)
            new = np.polynomial.Polynomial.fit(x, work, degree)(x)
            change = np.linalg.norm(new - fit) / max(float(np.linalg.norm(fit)), np.finfo(float).tiny)
            fit = new
            if change < tol:
                break
    return fit


def _snip_baseline(y: np.ndarray, half_window: int) -> np.ndarray | None:
    """SNIP 削峰：k 从 *half_window*（最大到 (行数 - 1) // 2）减到 1，每个点取自己和左右相隔 k 的两点平均中较小的那个
    （两端 k 行不动）。窗口从大到小削，峰肩不会留下尖刺（Morháč 等，1997）。

    不到 3 个点时一个点也削不了，结果只是原数据，给 None。
    """
    if y.size < 3:
        return None
    found = y.copy()
    rows = found.size
    for k in range(min(half_window, (rows - 1) // 2), 0, -1):
        found[k:rows - k] = np.minimum(found[k:rows - k], (found[:rows - 2 * k] + found[2 * k:]) / 2)
    return found


_STIFFEST = 1e10            # lam 再大，方程组就病态得算不准


def _blocks(rows: int, lam: float) -> tuple[int, float]:
    """
    光滑曲线的方程 ``(W + lam·DᵀD) z = W y`` 要几个点并成一个来解，和并点后的 lam。

    方程组随 lam 变得病态，双精度算不准；这时曲线在很多点上都近乎直线，几个点并成一个再解，结果一样。
    弯曲尺度按点数的四次方计，所以每 k 个点并一个，lam 除以 k⁴。最少并成 8 块，这时 lam 到了上限就已经是直线，不再加大。
    """
    count = max(1, min(math.ceil((lam / _STIFFEST) ** 0.25), rows // 8))
    return count, min(lam / count ** 4, _STIFFEST)


def _spread(found: np.ndarray, count: int, rows: int) -> np.ndarray:
    """并点后的曲线 → 原来的各点：按各块的中点线性插值，两端顺着延长。"""
    if count == 1:
        return found
    centers = np.arange(found.size) * count + (count - 1) / 2
    places = np.arange(rows)
    result = np.interp(places, centers, found)
    for end, near, outer in ((0, 1, places < centers[0]), (-1, -2, places > centers[-1])):
        result[outer] = found[end] + (found[end] - found[near]) / (centers[end] - centers[near]) * (places[outer] - centers[end])
    return result


def _arpls_baseline(y: np.ndarray, lam: float, tol: float = 1e-3, max_iter: int = 50) -> np.ndarray | None:
    """arPLS：解 (W + lam·DᵀD) z = W y（D 是二阶差分），按负残差的均值和标准差更新权重，权重的相对变化小于 *tol* 时停。"""
    from scipy import sparse                                          # 用到时才导入，不拖慢 import plotlib
    from scipy.sparse.linalg import spsolve

    if y.size < 3:
        return None
    whole = y.size
    count, lam = _blocks(whole, lam)
    if count > 1:
        y = y[:whole // count * count].reshape(-1, count).mean(axis=1)
    rows = y.size
    identity = sparse.csr_array(sparse.eye_array(rows))
    difference = identity[:-2] - 2 * identity[1:-1] + identity[2:]     # 二阶差分：每行 y[i] - 2y[i+1] + y[i+2]
    penalty = lam * (difference.T @ difference)
    weights = np.ones(rows)
    found = y
    for _ in range(max_iter):
        found = spsolve((sparse.diags_array(weights) + penalty).tocsc(), weights * y)
        residual = y - found
        below = residual[residual < 0]
        if below.size < 2 or below.std() == 0:                       # 没有噪声可估计：停在当前结果
            break
        mean, std = below.mean(), below.std()
        with np.errstate(over='ignore'):                              # 远高于基线的点：exp 溢出，权重为 0
            new = 1 / (1 + np.exp(2 * (residual - (2 * std - mean)) / std))
        change = np.linalg.norm(weights - new) / np.linalg.norm(weights)
        weights = new
        if change < tol:
            break
    return _spread(np.asarray(found, dtype=float), count, whole)


def _corrected_and_baseline(values, *, x, algorithm: str = 'modpoly', points: int = 5, degree: int = 2,
                            half_window: int = 20, lam: float = 1e5) -> np.ndarray:
    """登记的基线扣除用的算子：每个输入列给出「扣除后」「基线」两列，按列交错排（参数同 `baseline`）。"""
    data, _ = _as_table(values, 'baseline')
    found = baseline(data, x=x, algorithm=algorithm, points=points, degree=degree, half_window=half_window, lam=lam)
    with np.errstate(over='ignore', invalid='ignore'):
        corrected = data - found
    return np.stack([corrected, found], axis=2).reshape(data.shape[0], data.shape[1] * 2)   # 0 行时列数也要写明


# ── 等距网格 ──────────────────────────────────
# 滤波、起始点检测、SNIP 和 arPLS 基线都假设相邻点间隔相同。x 不等距时先插值到等距网格算，结果再回到真实行；
# 网格只在计算过程里用，不进数据集。
_UNIFORM_RTOL = 1e-6        # 相邻 x 的间隔和平均间隔差得比这小时算等距，直接算、不插值


@dataclass(frozen=True)
class UniformGrid:
    """
    一列数据整理到等距网格的结果，由 `uniform_grid` 给出，供检查插值、画对照图；只在计算过程里用，不进数据集。

    Attributes
    ----------
    x : numpy.ndarray
        网格的 x，点数等于有效行数，首末点和有效行的首末 x 相同，行序沿用输入（x 递减时网格也递减）。
        没有插值时就是有效行的 x。
    y : numpy.ndarray
        网格上的值：插值时是有效行按 x 线性插值的结果，否则就是有效行的值。
    rows : numpy.ndarray
        有效行（x 和 y 都有限）在输入里的行号，从 0 数，整数。
    resampled : bool
        是否插值过。有效行的 x 间隔和平均间隔的相对差超过 1e-6 时插值；有效点不到 3 个时只有一个间隔，总是等距、不插值。
    """

    x: np.ndarray
    y: np.ndarray
    rows: np.ndarray
    resampled: bool


def uniform_grid(y, x) -> UniformGrid:
    """
    把一列数据整理到等距网格：只用 x 和 y 都有限的行，间隔不相等时线性插值到同样点数的等距网格。

    滤波（`butterworth`）、起始点检测（`onset`）和基线扣除的 ``'snip'``、``'arpls'`` 都在这个网格上算，
    结果再回到真实行。y 中间缺测时，剩下的有效行隔着空洞也会变得不等距。

    Parameters
    ----------
    y : array_like
        一维实数数组。
    x : array_like or 'index'
        一维实数数组，长度等于 *y*；有限值要严格单调（递增或递减都行，隔着无效值也不能折返）。
        写 ``'index'`` 时按行序号 0, 1, …（步长 1）。

    Returns
    -------
    UniformGrid
        网格的 x、网格上的值、有效行的行号，以及是否插值过。

    Raises
    ------
    ValueError
        *y* 不是一维；*x* 不是一维或长度不等于 *y*；*x* 的有限值不严格单调。
    TypeError
        *y* 或 *x* 是复数；*x* 写成 ``'index'`` 以外的字符串。

    Examples
    --------
    >>> from plotlib.operators import uniform_grid
    >>> grid = uniform_grid([0.0, 1.0, 2.0, 10.0, 20.0], [0.0, 0.5, 1.0, 3.0, 4.0])   # 前密后疏
    >>> grid.resampled, grid.x.tolist(), grid.y.tolist(), grid.rows.tolist()
    (True, [0.0, 1.0, 2.0, 3.0, 4.0], [0.0, 2.0, 6.0, 10.0, 20.0], [0, 1, 2, 3, 4])
    """
    y = np.asarray(y)
    if y.ndim != 1:
        raise PlotlibValueError('compute.uniform_grid_values', shape=y.shape)
    if np.iscomplexobj(y):
        raise PlotlibTypeError('compute.uniform_grid_complex')
    x = _as_x(x, y.shape[0], 'uniform_grid')
    if not _strictly_monotonic(x):
        raise PlotlibValueError('compute.uniform_grid_x_monotonic')
    return _uniform_grid(y.astype(np.promote_types(y.dtype, np.float64)), x)


def _strictly_monotonic(x: np.ndarray) -> bool:
    """x 的有限值是否严格单调：先去掉无效值再看相邻，隔着无效值折返也不算。"""
    with np.errstate(over='ignore'):                            # 相邻差溢出成无穷大时符号仍然对，不用提示
        steps = np.diff(x[np.isfinite(x)])
    return not steps.size or bool((steps > 0).all() or (steps < 0).all())


def _uniform_grid(y: np.ndarray, x: np.ndarray) -> UniformGrid:
    """`uniform_grid` 的计算部分（不再检查输入）：x 已检查过严格单调，y 可以是复数。"""
    rows = np.flatnonzero(np.isfinite(y) & np.isfinite(x))
    y, x = y[rows], x[rows]
    count = rows.shape[0]
    if count < 3:                                              # 不到两个间隔：总是等距（也免得两端跨度溢出）
        return UniformGrid(x=x, y=y, rows=rows, resampled=False)
    with np.errstate(over='ignore'):                            # 相邻两点的跨度真超出浮点范围时为无穷，按不等距处理
        step = x[-1] / (count - 1) - x[0] / (count - 1)         # 先除再减，跨度接近浮点上限也不溢出；x 递减时为负
        gaps = np.diff(x)
    if np.abs(gaps - step).max() <= _UNIFORM_RTOL * abs(step):
        return UniformGrid(x=x, y=y, rows=rows, resampled=False)
    grid = x[0] + step * np.arange(count)
    grid[-1] = x[-1]                                            # 末点对齐，插回时不越界
    values = np.interp(grid, x, y) if step > 0 else np.interp(grid[::-1], x[::-1], y[::-1])[::-1]
    return UniformGrid(x=grid, y=values, rows=rows, resampled=True)


def _back_to_rows(grid: UniformGrid, values: np.ndarray, x: np.ndarray) -> np.ndarray:
    """把网格上算出的 *values* 插回有效行原来的 *x*（就是 ``原 x[grid.rows]``）；没插值过时原样返回。"""
    if not grid.resampled:
        return values
    if grid.x[-1] > grid.x[0]:
        return np.interp(x, grid.x, values)
    return np.interp(x[::-1], grid.x[::-1], values[::-1])[::-1]


# ── 按 x 裁行 ─────────────────────────────────
def _as_float(value) -> float:
    """实数转成浮点数；超出浮点范围的整数（如 ``10 ** 400``）按同号的无穷大，不漏出 OverflowError。"""
    try:
        return float(value)
    except OverflowError:
        return math.inf if value > 0 else -math.inf


def _checked_span(span) -> tuple[float, float]:
    """x 的范围 ``(起, 止)``：None 是全量，一端写 None 是那一侧不设限；返回两端（不设限的一侧是无穷）。"""
    if span is None:
        return -math.inf, math.inf
    if not isinstance(span, (tuple, list)) or len(span) != 2 or not all(
            end is None or _is_real_number(end) for end in span):
        raise PlotlibTypeError('compute.span_type', value=span)
    start, stop = (-math.inf if span[0] is None else _as_float(span[0]), math.inf if span[1] is None else _as_float(span[1]))
    if math.isnan(start) or math.isnan(stop):
        raise PlotlibValueError('compute.span_nan', value=span)
    if start > stop:
        raise PlotlibValueError('compute.span_order', start=start, stop=stop)
    return start, stop


def slice_x(values, *, x, span: Sequence[float | None] | None = None, offset: float = 0.0,
            align: bool = True) -> np.ndarray:
    """
    按 x 裁出一段真实行：保留 ``x − offset`` 落在 *span* 里的行，两端都包含，行序不变，不插值。

    不要求 x 单调：x 来回时（如正扫和反扫），落在范围里的几段都会保留。
    范围两端按数据本身放宽一点点，吃掉浮点误差：典型点间隔（相邻 x 之差的中位数）的 1e-6，
    x 数值很大时（如时间戳）不小于这一行 ``x − offset`` 的舍入误差。比如 ``linspace`` 生成的 x 上，
    端点正好在某个点上时这个点照样保留；差出千分之一个间隔的点不会收进来。
    x 不是有限值（NaN、无穷大）的行去掉；窗口里某个通道是 NaN 的行原样保留。
    *offset* 是 NaN 或无穷大、窗口里没有点时得 0 行。超出浮点范围的整数（偏移或范围端点）按同号的无穷大处理。
    用 `~plotlib.run_operation` 时登记名是 ``'slice_x'``，*offset* 可以按样品给 ``{样品号: 值}``，
    比如用 `~plotlib.compute.point_offsets` 取各样品起始点的 x，让每个样品从自己的起点开始。

    Parameters
    ----------
    values : array_like
        二维数组（行 × 列）；一维数组当一列。
    x : array_like or 'index'
        一维实数数组，长度等于行数。写 ``'index'`` 时按行序号 0, 1, …（步长 1）。
    span : tuple of (float or None), optional
        区间 ``(起, 止)`` 与 x 同单位，按 ``x − offset`` 比较。一端为 None 时该侧不限，整个参数为 None 时保留所有有效 X 行。
    offset : float, default: 0.0
        先从 x 减去的数，比如这个样品的起点。
    align : bool, default: True
        为真时输出 ``x − offset`` ，使偏移参考点对齐到 0。否则输出原来的 x。

    Returns
    -------
    numpy.ndarray
        二维数组：第 0 列是新的 x，后面依次是各列在保留行上的值。一维输入也给两列。

    Raises
    ------
    TypeError
        *span* 不是 None 或两个数（None）；*offset* 不是实数（``bool``、复数、字符串都不算）；
        *x* 是复数，或写成 ``'index'`` 以外的字符串。
    ValueError
        *span* 有 NaN 或起点大于终点；*x* 不是一维或长度不等于行数；*values* 不是一维或二维。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib.operators import slice_x
    >>> x = np.array([0.0, 1.0, 2.0, 3.0, 4.0])
    >>> slice_x(x * 10, x=x, span=(0, 1), offset=2)              # 从 x = 2 起取 1 个单位，起点对齐到 0
    array([[ 0., 20.],
           [ 1., 30.]])
    >>> slice_x(x * 10, x=x, span=(0, 1), offset=2, align=False)
    array([[ 2., 20.],
           [ 3., 30.]])
    """
    data, _ = _as_table(values, 'slice_x')
    x = _as_x(x, data.shape[0], 'slice_x')
    start, stop = _checked_span(span)
    if not _is_real_number(offset):
        raise PlotlibTypeError('compute.slice_offset', value=offset)
    with np.errstate(invalid='ignore', over='ignore'):         # NaN、无穷大的偏移让全部行都不是有限值，得 0 行
        shifted = x - _as_float(offset)
        valid = np.isfinite(shifted)
        tolerance = _span_tolerance(x, valid, _as_float(offset))
        keep = valid & (shifted >= start - tolerance) & (shifted <= stop + tolerance)
    new_x = shifted[keep] if align else x[keep]
    return np.column_stack([new_x.astype(data.dtype), data[keep]])


_SPAN_RTOL = 1e-6           # 范围端点按典型点间隔放宽的比例


def _span_tolerance(x: np.ndarray, valid: np.ndarray, offset: float) -> np.ndarray:
    """
    每一行判断范围时两端各放宽多少，按数据本身算：``max(1e-6 × 典型点间隔, 4 × 机器精度 × 这一行 x 和偏移的数值量级)``。

    典型点间隔是相邻有效 x 之差（取绝对值、去掉 0）的中位数，个别离群值撑不大它。前一项吃掉 ``linspace``
    这类生成误差；后一项是这一行 ``x − offset`` 的舍入误差，照顾 x 数值很大（如时间戳）的情况，
    按行算，离群的行不影响别的行。两项都远小于实际的点间隔。
    """
    with np.errstate(over='ignore', invalid='ignore'):
        steps = np.abs(np.diff(x[valid]))
    steps = steps[np.isfinite(steps) & (steps > 0)]
    typical = float(np.median(steps)) if steps.size else 0.0
    rounding = 4 * np.finfo(np.float64).eps * np.maximum(np.abs(x), abs(offset))
    return np.maximum(_SPAN_RTOL * typical, rounding)


# ── 重采样 ──────────────────────────────────
_RESAMPLE_METHODS = ('linear', 'bin')
_BIN_FACTORS = (1, 1.5, 2, 3, 4, 6, 8)      # 交叉验证的候选箱宽 = 基数 × 这些倍数，之后每次翻倍


def resample(values, *, x, step: float | None = None, n: int | None = None,
             span: Sequence[float | None] | None = None, method: str = 'linear', grid=None) -> np.ndarray:
    """
    把一个样品的各列重采样到递增的 X 网格上，结果行与网格点一一对应。

    网格默认覆盖有效 x 的全部范围，*span* 可以限定一段（同 `slice_x` 的写法）。*n* 给点数，*step* 给步长
    （从下界按整数倍取点，最后一点只差浮点误差时也算在内），只能给一个；都不给时：

    - ``'linear'``：步长取有效 x 间隔（去掉 0）的中位数，取 12 位有效数字，免得 ``linspace`` 差值的浮点误差进网格；
    - ``'bin'``：箱宽用留一交叉验证选。候选是上面的基数乘以 1、1.5、2、3、4、6、8，之后每次翻倍，最大到至少分成
      2 个箱；每个点用同箱其余点的平均去预测它，能预测的点不到一半的候选不算；每列选误差最小的，几列取最窄的。
      噪声前后相关时会选得偏窄，嫌不够平滑就显式给 *step*。

    两种方法：

    - ``'linear'``：y 当作 x 的函数，各列用自己的有效点线性插值。相邻 x 完全相同的行先合并，y 取有限值的平均；
      合并后 x 要严格单调（递增递减都行）。某列两个相邻有效点在原表里隔着别的行（这一列缺测，或 x 不是有限值）时，
      两点之间的网格点为 NaN，不跨过缺测插值。
    - ``'bin'``：网格点 g 管 ``[g − h/2, g + h/2)``，h 是网格间隔；落进来的真实点各列取有限值的平均，空箱为 NaN。
      不看行序、不要求单调，适合有抖动的单程数据；一个样品里有往返两支时会混在一起平均，先分段再用。

    线性插值不外推，网格超出有效点范围时信号为 NaN。网格点和 x 的端点、有效点只差浮点误差时按落在上面算
    （容差同 `slice_x`，按数据本身算），比如 ``3 × 0.1 = 0.30000000000000004`` 仍取 x = 0.3 那一点。
    用 `~plotlib.run_operation` 时登记名是 ``'resample'``，
    各样品共用一个网格：默认范围取全部样品 x 的并集，默认步长、箱宽在全部样品里取最小的。

    Parameters
    ----------
    values : array_like
        二维数组（行 × 列）；一维数组当一列。
    x : array_like or 'index'
        一维实数数组，长度等于行数。写 ``'index'`` 时按行序号 0, 1, …（步长 1）。不是有限值的行不用。
    step : float, optional
        网格步长（分箱时就是箱宽），正的有限实数。
    n : int, optional
        网格点数，至少 2；范围只有一个点时不能给。
    span : tuple of (float or None), optional
        网格的范围 ``(起, 止)``，一端写 None 时那一端取有效 x 的最小或最大值。None 时取有效 x 的全部范围。
        若填入一端、自动补齐另一端后起点大于终点，网格为空，结果为 0 行。
    method : {'linear', 'bin'}, default: 'linear'
        线性插值或分箱平均。
    grid : array_like, optional
        直接给网格：一维、有限、严格递增，空的时结果 0 行；分箱时还要等距，箱宽就是网格间隔，
        只有一个点时要给 *step* 当箱宽。显式网格不使用 *n*、*span* 生成点，仍会校验 *n*、*step*，两者只能给一个。
        *step* 仅在分箱且网格只有一个点时决定箱宽。
        `~plotlib.run_operation` 按全部样品算好后经这里传入。

    Returns
    -------
    numpy.ndarray
        二维数组：第 0 列是网格，后面依次是各列重采样的值。

    Raises
    ------
    TypeError
        *step* 不是实数；*n* 不是整数（``bool`` 不算）；*span* 写法不对；*x* 是复数或写成 ``'index'`` 以外的字符串。
    ValueError
        *step* 不是正的有限值；*n* 小于 2；*step*、*n* 都给了；范围只有一个点却给了 *n*；
        网格点数超过 1 亿；*method* 不认识；*grid* 不合要求；
        *span* 有 NaN 或起点大于终点；没有有效的 x；默认步长或箱宽定不出来；``'linear'`` 时合并后的 x 不严格单调
        （报错带上最大回撤占 x 范围的比例，供判断是噪声抖动还是往返扫描）；*x* 形状不对；*values* 不是一维或二维。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib.operators import resample
    >>> x = np.array([0.0, 1.0, 3.0])
    >>> resample(x * 2, x=x, step=1)                  # 3 → 6 之间按直线补上 x = 2
    array([[0., 0.],
           [1., 2.],
           [2., 4.],
           [3., 6.]])
    >>> resample([1.0, 3.0, 5.0, 7.0], x=[0.0, 0.2, 1.0, 1.1], step=1, method='bin')
    array([[0., 2.],
           [1., 6.]])
    >>> resample([10., 20., 30., 40.], x=[0., 0.5, 1., 2.], grid=[0., 1., 2.], step=0.5, method='bin')
    array([[ 0., 10.],
           [ 1., 25.],
           [ 2., 40.]])
    >>> resample([1., 2.], x=[0., 1.], span=(None, -1.), method='bin').shape
    (0, 2)
    """
    data, _ = _as_table(values, 'resample')
    x = _as_x(x, data.shape[0], 'resample')
    if method not in _RESAMPLE_METHODS:
        raise PlotlibValueError('compute.resample_method', value=method, choices=', '.join(map(repr, _RESAMPLE_METHODS)))
    step = _checked_resample_step(step, n)
    if grid is None:
        grid, step = _resample_grid([x], [data], step, n, span, method)
    else:
        grid = _checked_resample_grid(grid, method)
    if method == 'linear':
        result = _resample_linear(data, x, grid)
    elif grid.size == 0:                                        # 范围和数据不重叠：0 行
        result = np.full((0, data.shape[1]), np.nan, dtype=data.dtype)
    else:
        result = _resample_bin(data, x, grid, _bin_width(grid, step))
    return np.column_stack([grid.astype(result.dtype), result])


def _resample_prepare(xs: Sequence[np.ndarray], tables: Sequence[np.ndarray], params: dict) -> dict:
    """
    登记的 ``'resample'`` 的跨样品准备：按全部样品算一个共用网格交给每个样品；调用时自己给了 *grid* 就不算。

    分箱的网格只有一个点时，箱宽定不出来，把选出的箱宽当 *step* 一起交下去。
    """
    if params.get('grid') is not None:
        return {}
    method = params.get('method', 'linear')
    if method not in _RESAMPLE_METHODS:
        raise PlotlibValueError('compute.resample_method', value=method, choices=', '.join(map(repr, _RESAMPLE_METHODS)))
    step = _checked_resample_step(params.get('step'), params.get('n'))
    xs = [_as_x(x, table.shape[0], 'resample') for x, table in zip(xs, tables)]
    grid, width = _resample_grid(xs, tables, step, params.get('n'), params.get('span'), method)
    if method == 'bin' and grid.size == 1:
        return {'grid': grid, 'step': width}
    return {'grid': grid}


def _checked_resample_step(step, n) -> float | None:
    """检查 *step*、*n*：只能给一个；*step* 是正的有限实数，*n* 是至少 2 的整数。返回浮点的步长或 None。"""
    if step is not None and n is not None:
        raise PlotlibValueError('compute.resample_step_n')
    if n is not None:
        if not _is_index(n):
            raise PlotlibTypeError('compute.resample_n', value=n)
        if n < 2:
            raise PlotlibValueError('compute.resample_n', value=n)
    if step is None:
        return None
    if not _is_real_number(step):
        raise PlotlibTypeError('compute.resample_step', value=step)
    if not (_is_finite(step) and step > 0):
        raise PlotlibValueError('compute.resample_step', value=step)
    return float(step)


def _checked_resample_grid(grid, method: str) -> np.ndarray:
    """直接给的网格：一维、有限、严格递增（空的也行，结果 0 行）；分箱时还要等距。"""
    values = np.asarray(grid)
    if (values.ndim != 1 or np.iscomplexobj(values) or values.dtype.kind not in 'iuf'
            or not np.isfinite(values).all()):
        raise PlotlibValueError('compute.resample_grid', value=grid)
    values = values.astype(np.float64)
    with np.errstate(over='ignore', invalid='ignore'):          # 跨度超出浮点范围时差值是无穷，照样算递增
        gaps = np.diff(values)
    if (gaps <= 0).any():
        raise PlotlibValueError('compute.resample_grid', value=grid)
    if method == 'bin' and values.size > 2:
        gaps = np.diff(values / 2)                              # 减半再差：跨度超出浮点范围也不溢出，比例不变
        if np.abs(gaps - gaps.mean()).max() > _UNIFORM_RTOL * gaps.mean():
            raise PlotlibValueError('compute.resample_grid', value=grid)
    return values


_MAX_GRID_POINTS = 10 ** 8      # 重采样网格的点数上限


def _resample_grid(xs: Sequence[np.ndarray], tables: Sequence[np.ndarray], step: float | None, n: int | None,
                   span, method: str) -> tuple[np.ndarray, float | None]:
    """
    几个样品共用的网格：范围默认取有效 x 的并集；给 *n*、*step* 照用，否则默认步长或交叉验证的箱宽取最小的。

    返回 ``(网格, 步长)``，步长是实际用的（给了 *n* 时为 None）。范围只有一个点时网格只有一个点，不能给 *n*。
    """
    start, stop = _checked_span(span)
    finite = [x[np.isfinite(x)] for x in xs]
    if not any(values.size for values in finite):
        raise PlotlibValueError('compute.resample_no_x')
    low = start if math.isfinite(start) else min(float(values.min()) for values in finite if values.size)
    high = stop if math.isfinite(stop) else max(float(values.max()) for values in finite if values.size)
    if low > high:                                              # 范围和数据不重叠：网格是空的
        return np.empty(0), step
    if n is not None:
        if low == high:                                         # n 个点挤在一处，网格不再严格递增
            raise PlotlibValueError('compute.resample_n_point', value=low, n=n)
        _check_grid_count(n)
        t = np.arange(n) / (n - 1)
        return low * (1 - t) + high * t, None                   # 不用 linspace：high − low 可能溢出
    if step is None:
        base = min((value for value in (_typical_step(values) for values in finite) if value > 0), default=0.0)
        if base <= 0:
            raise PlotlibValueError('compute.resample_step_auto')
        base = float(f'{base:.12g}')                            # 自动步长取 12 位有效数字：linspace 的差值误差不进网格
        step = base if method == 'linear' else _cv_width(xs, tables, base, low, high)
    steps = float(_scaled_offset(high, low, step))
    _check_grid_count(steps + 1)
    count = int(math.floor(steps + _SPAN_RTOL)) + 1             # 末点只差浮点误差时也算在内
    with np.errstate(over='ignore', invalid='ignore'):
        grid = low + step * np.arange(count)
        if not np.isfinite(grid).all():                         # step × k 溢出：减半算再翻倍（乘除 2 不丢精度）
            grid = (low / 2 + step / 2 * np.arange(count)) * 2
    return grid, step


def _check_grid_count(count: float) -> None:
    """网格点数超过上限时报错，免得内存不够；算出来是无穷大的也在这里拦下。"""
    if count > _MAX_GRID_POINTS:
        raise PlotlibValueError('compute.resample_count', count=float(count), limit=_MAX_GRID_POINTS)


def _scaled_offset(x, low: float, width: float):
    """``(x − low) / width``；差值溢出成无穷时（跨度超出浮点范围）改成先除再减。和 *x* 同形。"""
    with np.errstate(over='ignore', invalid='ignore'):
        offset = np.subtract(x, low) / width
        far = np.isinf(offset) & np.isfinite(x)
        if np.any(far):
            offset = np.where(far, np.divide(x, width) - low / width, offset)
    return offset


def _typical_step(x: np.ndarray) -> float:
    """有效 x 的典型间隔：相邻差的绝对值去掉 0 后的中位数；不到两个不同的值时为 0。"""
    with np.errstate(over='ignore', invalid='ignore'):
        steps = np.abs(np.diff(x))
    steps = np.sort(steps[np.isfinite(steps) & (steps > 0)])
    if not steps.size:
        return 0.0
    middle = steps.size // 2                                    # 中位数；偶数个时两数各取一半再加，极大的间隔也不溢出
    return float(steps[middle]) if steps.size % 2 else float(steps[middle - 1] / 2 + steps[middle] / 2)


def _bin_width(grid: np.ndarray, step: float | None) -> float:
    """
    分箱的箱宽：网格至少两个点时就是网格间隔（取平均），*step* 不再使用——箱号按网格间隔对应到网格点，
    两者不一致会把数据放到别的网格点上；只有一个网格点时用 *step*，没给就报错。
    """
    if grid.size >= 2:
        return float(_scaled_offset(grid[-1], float(grid[0]), grid.size - 1))
    if step is None:
        raise PlotlibValueError('compute.resample_grid', value=grid.tolist())
    return step


def _resample_linear(data: np.ndarray, x: np.ndarray, grid: np.ndarray) -> np.ndarray:
    """线性模式：相邻相同 x 合并取平均，合并后严格单调，各列插值，原表行号不相邻的两点之间不插值。"""
    out = np.full((grid.size, data.shape[1]), np.nan, dtype=data.dtype)
    rows = np.flatnonzero(np.isfinite(x))
    if rows.size == 0 or grid.size == 0:
        return out
    xs = x[rows]
    starts = np.flatnonzero(np.r_[True, xs[1:] != xs[:-1]])     # 相邻相同 x 合成一段
    ends = np.r_[starts[1:], xs.size]
    run_x, first, last = xs[starts], rows[starts], rows[ends - 1]
    if run_x.size >= 2:
        with np.errstate(over='ignore'):                        # 跨度超出浮点范围时差值是无穷，符号照样对
            steps = np.diff(run_x)
        if not ((steps > 0).all() or (steps < 0).all()):
            raise PlotlibValueError('compute.resample_x_monotonic', ratio=_retreat_ratio(run_x))
    flip = run_x.size >= 2 and run_x[-1] < run_x[0]
    # 判断网格点在不在 x 范围里、是不是正好落在有效点上时留一点容差（同 slice_x，按数据本身算），
    # 免得 3 × 0.1 = 0.30000000000000004 这样的浮点误差把端点上的网格点算成范围外
    tolerance = np.maximum(_SPAN_RTOL * _typical_step(xs), 4 * np.finfo(np.float64).eps * np.abs(grid))
    for column in range(data.shape[1]):
        y = data[rows, column]
        ok = np.isfinite(y)
        sums = np.add.reduceat(np.where(ok, y, 0), starts)
        counts = np.add.reduceat(ok.astype(np.int64), starts)
        valid = counts > 0
        if not valid.any():
            continue
        vx, vy = run_x[valid], sums[valid] / counts[valid]
        broken = first[valid][1:] - last[valid][:-1] > 1        # 相邻两段在原表里隔着别的行（行序方向）
        if flip:
            vx, vy, broken = vx[::-1], vy[::-1], broken[::-1]
        near = (grid >= vx[0] - tolerance) & (grid <= vx[-1] + tolerance)
        spot = np.clip(grid, vx[0], vx[-1])
        values = np.full(grid.shape, np.nan, dtype=out.dtype)
        values[near] = np.interp(spot[near], vx, vy)
        if broken.any():                                        # 断口里的网格点（不在有效点上）不插值
            left = np.clip(np.searchsorted(vx, spot, side='right') - 1, 0, vx.size - 2)
            on_point = ((np.abs(grid - vx[left]) <= tolerance) | (np.abs(grid - vx[left + 1]) <= tolerance))
            values[near & broken[left] & ~on_point] = np.nan
        out[:, column] = values
    return out


def _retreat_ratio(x: np.ndarray) -> float:
    """最大回撤占 x 范围的比例：沿递增方向记历史最高、沿递减方向记历史最低，两个方向的最大回撤取小的。"""
    up = float(np.max(np.maximum.accumulate(x) - x))
    down = float(np.max(x - np.minimum.accumulate(x)))
    width = float(x.max() - x.min())
    return min(up, down) / width if width > 0 else 0.0


def _bin_position(x: np.ndarray, low: float, width: float) -> np.ndarray:
    """每个 x 落进第几个箱（浮点，还没取整）：箱 k 是 ``[low + k·h − h/2, low + k·h + h/2)``。"""
    return np.floor(_scaled_offset(x, low, width) + 0.5)


def _resample_bin(data: np.ndarray, x: np.ndarray, grid: np.ndarray, width: float) -> np.ndarray:
    """分箱模式：落进每个箱的真实点各列取有限值的平均，空箱 NaN。"""
    out = np.full((grid.size, data.shape[1]), np.nan, dtype=data.dtype)
    if grid.size == 0:
        return out
    with np.errstate(invalid='ignore'):                         # x 不是有限值时箱号是 NaN，下面不算它
        position = _bin_position(x, float(grid[0]), width)
        inside = np.isfinite(x) & (position >= 0) & (position < grid.size)
    index = np.where(inside, position, 0).astype(np.int64)      # 先筛掉网格外的再取整：极大的 x 转整数会溢出
    for column in range(data.shape[1]):
        y = data[:, column]
        use = inside & np.isfinite(y)
        counts = np.bincount(index[use], minlength=grid.size)
        sums = np.bincount(index[use], weights=np.real(y[use]), minlength=grid.size).astype(data.dtype)
        if np.iscomplexobj(data):
            sums = sums + 1j * np.bincount(index[use], weights=np.imag(y[use]), minlength=grid.size)
        with np.errstate(invalid='ignore', divide='ignore'):
            out[:, column] = np.where(counts > 0, sums / np.maximum(counts, 1), np.nan)
    return out


def _cv_width(xs: Sequence[np.ndarray], tables: Sequence[np.ndarray], base: float, low: float, high: float) -> float:
    """留一交叉验证选箱宽：每个样品的每一列各选误差最小的候选，取最窄的；一列也选不出时报错。"""
    candidates = _bin_candidates(base, high / 2 - low / 2)    # 先减半再相减：跨度超出浮点范围也不溢出成无穷
    chosen = []
    for x, table in zip(xs, tables):
        for column in range(table.shape[1]):
            use = np.isfinite(x) & np.isfinite(table[:, column]) & (x >= low) & (x <= high)
            if use.sum() >= 2:
                best = _best_width(x[use], table[use, column], candidates, low)
                if best is not None:
                    chosen.append(best)
    if not chosen:
        raise PlotlibValueError('compute.resample_bin_width')
    return min(chosen)


def _bin_candidates(base: float, limit: float) -> list[float]:
    """候选箱宽：基数乘以 1、1.5、2、3、4、6、8，之后每次翻倍，不超过 *limit*（至少分成 2 个箱）；一个也没有时只有基数。"""
    found, k = [], 0
    while True:
        factor = _BIN_FACTORS[k] if k < len(_BIN_FACTORS) else _BIN_FACTORS[-1] * 2.0 ** (k - len(_BIN_FACTORS) + 1)
        if base * factor > limit:
            return found or [base]
        found.append(base * factor)
        k += 1


def _best_width(x: np.ndarray, y: np.ndarray, candidates: Sequence[float], low: float) -> float | None:
    """一列数据的最佳箱宽：同箱其余点的平均预测每个点，能预测的点不到一半的候选不算，取误差最小的。"""
    best, best_error = None, math.inf
    for width in candidates:
        # 箱号按值编成 0、1、2……：窄箱宽配大跨度时箱号可能超出 int64，不直接转整数
        index = np.unique(_bin_position(x, low, width), return_inverse=True)[1].ravel()
        counts = np.bincount(index)
        sums = np.bincount(index, weights=np.real(y)) + (1j * np.bincount(index, weights=np.imag(y))
                                                         if np.iscomplexobj(y) else 0)
        size = counts[index]
        predictable = size >= 2
        if predictable.sum() * 2 < x.size:
            continue
        guess = (sums[index][predictable] - y[predictable]) / (size[predictable] - 1)
        error = float(np.mean(np.abs(y[predictable] - guess) ** 2))
        if error < best_error:
            best, best_error = width, error
    return best


# ── 滤波 ──────────────────────────────────────
_FILTER_KINDS = ('lowpass', 'highpass', 'bandpass')
_FILTER_MAX_ORDER = 10


def butterworth(values, *, x, kind: str = 'lowpass', cutoff: float | np.floating | Sequence[float] | np.ndarray,
                order: int | np.integer = 4) -> np.ndarray:
    """
    逐列做零相位巴特沃斯滤波，行数不变。

    用 `scipy.signal.butter` 设计二阶节滤波器，再用 `scipy.signal.sosfiltfilt` 正反各滤一遍。
    双向滤波抵消相位偏移，分贝衰减为单向的两倍。两端各用「有效点数减一」个点做奇对称延拓，以减轻边缘瞬态。
    截止频率按 X 的单位换算。X 以秒计时频率用 Hz，以毫秒计时频率用 kHz。

    每列只用 x 和 y 都有限的行，其余行结果为 NaN；有效点不到 2 个的列整列为 NaN。
    采样间隔取有效 x 的平均间隔；间隔不均匀（相对差超过 1e-6）时，
    先线性插值到同样点数的等距网格（见 `uniform_grid`），滤完再插值回原来的 x。插值会带来误差，信号每个周期的点数越少误差越大。复数的实部、虚部分开滤。

    Parameters
    ----------
    values : array_like
        二维数组（行 × 列）；一维数组当一列，结果也是一维。
    x : array_like or 'index'
        一维实数数组，长度等于行数；有限值要严格单调（递增或递减都行，隔着无效值也不能折返）。
        写 ``'index'`` 时按行序号 0, 1, …（步长 1），截止频率的单位为周期/点。连续有效点的奈奎斯特频率为 0.5；
        信号中间缺测时，仍按保留下来的行序号计算平均间隔和上限。
    kind : {'lowpass', 'highpass', 'bandpass'}, default: 'lowpass'
        低通保留截止频率以下，高通保留以上，带通保留两个截止频率之间。
    cutoff : float or sequence of float
        截止频率（按单向滤波的 -3 dB 点定义），单位为 X 单位的倒数。低通和高通给一个正数。
        带通给长度为 2 的一维列表、元组或数组，顺序为 ``(下限, 上限)``。下限须小于上限，各频率须小于奈奎斯特频率。
    order : int, default: 4
        阶数，1～10。阶数越高过渡带越陡，两端的过渡也越长。

    Returns
    -------
    numpy.ndarray
        和 *values* 形状相同。

    Raises
    ------
    ValueError
        *kind* 不认识；*cutoff* 不是正的有限数，带通的下限不小于上限，不低于某列的奈奎斯特频率，
        或低到滤波器在数值上算不出来（约为奈奎斯特频率的 1e-9，这时先降采样）；*order* 超出 1～10；
        *x* 不是一维、长度与行数不匹配或不单调；*values* 不是一维或二维。
    TypeError
        *cutoff* 的个数或类型不对；*order* 不是整数（不收 ``bool`` 和小数）；*x* 是复数，
        或写成 ``'index'`` 以外的字符串。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib.operators import butterworth
    >>> t = np.linspace(0, 2, 2001)                                  # 秒，1 ms 一个点
    >>> slow, fast = np.sin(2 * np.pi * t), np.sin(2 * np.pi * 50 * t)
    >>> kept = butterworth(slow + fast, x=t, cutoff=10)               # 低通 10 Hz，去掉 50 Hz
    >>> bool(np.abs(kept - slow).max() < 1e-3)
    True
    >>> by_row = butterworth(slow + fast, x='index', cutoff=0.01)    # 10 Hz × 0.001 s/点
    >>> np.allclose(by_row, kept)
    True
    """
    if not isinstance(kind, str) or kind not in _FILTER_KINDS:
        raise PlotlibValueError('compute.filter_kind', value=kind, choices=list(_FILTER_KINDS))
    edges = _filter_edges(kind, cutoff)
    if not _is_index(order):
        raise PlotlibTypeError('compute.filter_order', value=order, limit=_FILTER_MAX_ORDER)
    if not 1 <= order <= _FILTER_MAX_ORDER:
        raise PlotlibValueError('compute.filter_order', value=order, limit=_FILTER_MAX_ORDER)
    data, flat = _as_table(values, 'butterworth')
    x = _as_x(x, data.shape[0], 'butterworth')
    if not _strictly_monotonic(x):
        raise PlotlibValueError('compute.filter_x_monotonic')
    result = np.full(data.shape, np.nan, dtype=np.result_type(data.dtype, np.float64))
    for column in range(data.shape[1]):
        grid = _uniform_grid(data[:, column], x)
        if grid.rows.shape[0] >= 2:
            filtered = _butterworth_grid(grid, kind, edges, int(order))
            result[grid.rows, column] = _back_to_rows(grid, filtered, x[grid.rows])
    return result[:, 0] if flat else result


def _filter_edges(kind: str, cutoff) -> tuple[float, ...]:
    """检查截止频率：低通、高通一个正数，带通两个正数且下限小于上限；返回各截止频率。"""
    if kind == 'bandpass':
        pair = isinstance(cutoff, (tuple, list, np.ndarray)) and np.ndim(cutoff) == 1 and len(cutoff) == 2
        if not (pair and all(_is_real_number(edge) for edge in cutoff)):
            raise PlotlibTypeError('compute.filter_cutoff', kind=kind, value=cutoff)
        edges = tuple(cutoff)
    else:
        if not _is_real_number(cutoff):
            raise PlotlibTypeError('compute.filter_cutoff', kind=kind, value=cutoff)
        edges = (cutoff,)
    if not all(_is_finite(edge) and edge > 0 for edge in edges) or (len(edges) == 2 and edges[0] >= edges[1]):
        raise PlotlibValueError('compute.filter_cutoff', kind=kind, value=cutoff)
    return tuple(float(edge) for edge in edges)


def _butterworth_grid(grid: UniformGrid, kind: str, edges: tuple[float, ...], order: int) -> np.ndarray:
    """一列等距网格上的滤波（至少 2 个点），返回网格上的结果。"""
    from scipy import signal                                    # 用到时才导入，不拖慢 import plotlib
    count = grid.x.shape[0]
    with np.errstate(over='ignore'):                            # 跨度真超出浮点范围时间隔是无穷，奈奎斯特频率为 0
        step = grid.x[-1] / (count - 1) - grid.x[0] / (count - 1)   # 网格间隔，先除再减，跨度接近上限也不溢出
    nyquist = 0.5 / abs(step)
    if max(edges) >= nyquist:
        raise PlotlibValueError('compute.filter_nyquist', value=max(edges), nyquist=nyquist)
    sos = signal.butter(order, [edge / nyquist for edge in edges] if len(edges) == 2 else edges[0] / nyquist,
                        btype=kind, output='sos')
    try:
        return signal.sosfiltfilt(sos, grid.y, padlen=count - 1)
    except np.linalg.LinAlgError:                               # 截止频率只有奈奎斯特频率的 1e-9 左右时，初值的方程奇异
        raise PlotlibValueError('compute.filter_unstable', value=min(edges), nyquist=nyquist) from None


# ── 起始点检测 ──────────────────────────────────
# 起始点与诊断共用等距网格和判定逻辑。检测点用于定位候选区间，最终起点由所选算法在区间内确定。
_ONSET_ALGORITHMS = ('integral', 'threshold', 'aic', 'wavelet')
_ONSET_DIRECTIONS = ('both', 'up', 'down')
_ONSET_FEATURES = ('value', 'derivative', 'energy')
_ONSET_LOCATES = ('departure', 'knee')
_ONSET_MIN_POINTS = 16      # 有效点再少就不找（平滑、分窗、两段拟合都没有余地）
_ONSET_MAX_LEVELS = 10
_WAVELET_FLOOR = 1e-3       # 小波每层的噪声估计不低于该层最大系数的这个比例：没有噪声时，支撑尾端的小系数不算显著
_SG_ORDER = 3               # Savitzky-Golay 平滑的多项式阶数。
_INTEGRAL_SMOOTH = 11       # 积分法与 AIC 的默认平滑点数，以 50 Hz 压电弛豫样例为参考。
_INTEGRAL_WINDOW = 10       # 默认分窗点数，同时用于判定偏离需要持续的长度。


@dataclass(frozen=True)
class OnsetDetails:
    """
    一列数据的起始点判定过程，由 `onset_details` 给出，供脚本检查、画诊断图。

    信号和特征共享一份 X 网格，顺序沿用输入行序。先剔除 X 或信号非有限的行，有效点不等距时再做线性插值。

    Attributes
    ----------
    algorithm : str
        用的算法。
    x, y : numpy.ndarray
        网格上的 x 和信号。
    feature : numpy.ndarray
        判定用的特征曲线，和 *x* 一样长：``'integral'`` 是平滑后的导数，``'threshold'`` 是所选特征，
        ``'aic'`` 是各分界点的 AIC 值（窗口外为 NaN），``'wavelet'`` 是每个点超过噪声门槛的层数。
    quiet : tuple of float
        安静段的 X 边界 ``(起, 止)``，按输入行序给出。止点是半开区间后的第一个点，触及末尾时取最后一个点。
        判定不出时两项均为 NaN。
    level : float
        特征在安静段的基线；``'aic'``、``'wavelet'`` 没有，为 NaN。
    band : tuple of float
        阈值带 ``(下, 上)``：特征持续落在带外才算检测到；只找一个方向时另一侧为无穷。
        ``'aic'``、``'wavelet'`` 的两项均为 NaN。
    detected : float
        检测点的 x（精修之前）；``'aic'`` 是粗定点。找不到为 NaN。
    onset : float
        起始点的 x，和 `onset` 的结果相同，是真实数据点（不等距时可能不在网格上）；找不到为 NaN。
    """
    algorithm: str
    x: np.ndarray
    y: np.ndarray
    feature: np.ndarray
    quiet: tuple[float, float]
    level: float
    band: tuple[float, float]
    detected: float
    onset: float


@dataclass(frozen=True)
class _Found:
    """网格上的判定结果（都是下标）；没找到时 detected、onset 为 None。"""
    feature: np.ndarray
    quiet: tuple[int, int] | None = None
    level: float = np.nan
    band: tuple[float, float] = (np.nan, np.nan)
    detected: int | None = None
    onset: int | None = None


def onset(values, *, x, algorithm: str = 'integral', direction: str = 'both', baseline: float | None = None,
          smooth: float | None = None, h: float | None = None, feature: str = 'value', hold: float | None = None,
          window: float | None = None, quiet: float = 1.0, threshold: float = 5.0, locate: str = 'departure',
          wavelet: str = 'sym4', levels: int | np.integer = 6) -> np.ndarray:
    """
    逐列检测信号的起始点，返回对应的 X 坐标。未检出时返回 NaN。

    四种算法分两派：``'integral'``、``'aic'`` 的判据相对于信号自身的变化量，不估计噪声，对滤过的、量化的数据
    同样适用，但尺度（*smooth*、*window*、*threshold*）要按数据试，也不能用来判断「有没有变化」（纯噪声里也会
    给出最显著的一次变化）；``'threshold'``、``'wavelet'`` 按噪声统计判定，参数可以由数据自己定，没有变化时通常得 NaN
    （2001 个点的白噪声上实测：数值、导数特征几乎不误报，小波约 2%，能量特征约 9%），但要求噪声估得准：

    - ``'integral'`` （默认）：积分百分比法。平滑后求导，导数按 *window* 分窗求均值，
      相邻窗均值之差取绝对值后累积（向上、向下的偏离都算，找的是第一次偏离），到总量的 *quiet* % 之前算安静段；
      导数连续 *window* 偏离安静段的基线超过 *threshold* % 全幅处为检测点。适合「静止 → 变化」的信号
      （阶跃、斜坡、弛豫、压电响应），不怕线性漂移。起点之前至少要有「半个平滑窗口 + 一个窗口」长的安静段。
      阈值相对于整条记录的全幅，记录里后面有更大的变化（如卸载）时阈值跟着变大，需要时先截取；
    - ``'threshold'`` ：基线阈值法（Hodges 与 Bui，1996）。*feature* 选数值、导数或 TKEO 能量
      （Kaiser，1990，适合均值不变、幅度突然变大的爆发信号），持续 *hold* 越出「基线 ± h 倍噪声」处为检测点。
      安静段由两段均值模型粗定，再用检测结果迭代修正。粗定假设记录里只有一次主要变化，记录里还有加载、卸载等
      别的大变化时，最显著的分界可能不在起点，这时手动给 *baseline*；
    - ``'aic'`` ：Maeda（1985）的 AIC 拾取，按「前后两段各自平稳」的模型寻找最可能的分界点。
      先用 ``'integral'`` （同样的 *smooth*、*window*、*quiet*、*threshold*）粗定，再从记录开头到粗定点后留出余量的区间内寻找 AIC 最小值。
      适合阶跃、方差突变（爆发），噪声大时仍准；对缓慢的变化偏晚；
    - ``'wavelet'`` ：平稳小波变换（PyWavelets）的多尺度检测。每层系数超过 h 倍噪声即标记，
      相邻两层在随尺度放大的容差内都被标记的最早位置为检测点（真实的突变和折点跨尺度存在，噪声通常不会）。
      对阶跃、折点灵敏，不怕噪声和线性漂移；看不出起点处一阶导数连续的 S 形变化，也会被孤立的尖峰触发。
      每层的噪声估计不低于该层最大系数的千分之一，没有噪声的数据也能用；噪声小于一个量化刻度的数据
      （读数只在零星几个点跳一格）会把这些跳动当成变化，这时用 ``'integral'``。

    ``'integral'``、``'threshold'``、``'wavelet'`` 的检测点因为要越过阈值而偏晚，平滑也会把变化往前摊；
    最后在检测点附近用网格上的未平滑信号拟合局部模型，定出起点。数值、导数特征用「两段直线」（左右各一条，残差最小的分界点，
    即安静段延长线和变化段切线的交点，工程上的外推起始点），能量特征用两段方差（AIC）。
    变化是慢慢弯起来时，外推起始点比曲线刚开始弯的地方晚一点，``'integral'`` 默认再和往回走的点取中点（见 *locate*）。

    长度类参数（*baseline*、*smooth*、*hold*、*window*）都用 x 的单位，内部按平均采样间隔换算成点数。
    每列只用 X 和 Y 都有限的行。采样不等间距时先线性插值到等距网格（见 `uniform_grid`）再判定，起点换成 x 离网格起点最近的
    真实数据点，和网格起点相差不到一个点距；等距时网格就是原始数据，不插值。登记的计算 ``onset``
    每列给出这个点的行号、x、y 三列，行号从 0 数，跳过的非有限行也算在内。
    有效点不到 16 个或信号为常数时返回 NaN。
    方向按行序：「向上」是数值沿行序变大。不用随机数，同样的输入总得到同样的结果。

    Parameters
    ----------
    values : array_like
        二维数组（行 × 列），只收实数；一维数组当一列。
    x : array_like or 'index'
        一维实数数组，长度等于行数；有限值要严格单调（递增或递减都行）。
        写 ``'index'`` 时用剔除缺测前的零基行序号作为 X，长度类参数以点计。
        结果沿用该坐标，取自输入里的真实数据点；中间缺测引起重采样时也映射回最近的有效行。
    algorithm : {'integral', 'threshold', 'aic', 'wavelet'}, default: 'integral'
        见上。只校验所选算法用到的参数。
    direction : {'both', 'up', 'down'}, default: 'both'
        ``'threshold'``、``'wavelet'`` 只找向上的变化、向下的变化，或两者。``'integral'``、``'aic'`` 找第一次偏离，
        不分方向，不用这个参数。
    baseline : float, optional
        安静段的长度：数据开头这一段 x 范围。不给时按算法自动判定。
    smooth : float, optional
        三阶 Savitzky-Golay 平滑窗口宽度，不到 5 个点时按 5 个点计算。不给时：
        ``'integral'``、``'aic'`` 默认 11 个点，其他采样率可结合诊断曲线调整；
        ``'threshold'`` 取「导数的噪声带不超过导数峰值的 10%」的最小宽度，最多是数据长度的 1/10。
        ``'wavelet'`` 不用。
    h : float, optional
        ``'threshold'``、``'wavelet'`` 的阈值是噪声的几倍。不给时用普适阈值 √(2 ln n) （Donoho 与 Johnstone，1994；n 是点数，
        2000 个点时约 3.9），数据越长越严，纯噪声里误报的机会不随长度变多。
    feature : {'value', 'derivative', 'energy'}, default: 'value'
        ``'threshold'`` 的特征：平滑后的数值、平滑后的导数（不怕线性漂移）、TKEO 能量的滑动平均
        （窗口至少 2h² 个点，抑制能量的重尾噪声）。
    hold : float, optional
        ``'threshold'`` 要求特征持续越过阈值的长度。不给时取平滑宽度，导数特征取一半（阶跃的导数只是一个尖峰）。
    window : float, optional
        ``'integral'``、``'aic'`` 的分窗宽度，同时用于判定偏离需要持续的长度。
        默认 10 个点。可参考特征曲线调整，阶跃信号的窗口应短于平滑导数峰的宽度，避免把变化段的峰值摊平。
    quiet : float, default: 1.0
        ``'integral'``、``'aic'`` 判定安静段的累积百分比，须大于 0 且小于 100。
    threshold : float, default: 5.0
        ``'integral'``、``'aic'`` 的阈值，按平滑导数的第 1 和第 99 百分位数之差的百分比填写，须大于 0 且小于 100。
    locate : {'departure', 'knee'}, default: 'departure'
        ``'integral'`` 最后怎么定位（``'aic'`` 的粗定也用它）。往回走到导数回到基线水平的点偏早
        （平滑把变化往前摊，约半个平滑窗口），两段直线交点在慢慢弯起来的信号上偏晚（找的是拐角）：

        - ``'departure'`` ：取两者的中点（往回走的点更晚时取它），两个方向相反的偏差互相抵消，贴近第一次偏离；
          尖锐的起点（阶跃）上会早约 1/4 个平滑窗口；
        - ``'knee'`` ：两段直线交点，即外推起始点，适合阶跃这类尖锐的起点。
    wavelet : str, default: 'sym4'
        ``'wavelet'`` 用的离散小波，见 ``pywt.wavelist(kind='discrete')``。
    levels : int, default: 6
        ``'wavelet'`` 的分解层数，1～10；最粗一层的尺度不超过数据长度的 1/8，数据短时自动减少。

    Returns
    -------
    numpy.ndarray
        形状 ``(1, 列数)``，每列一个起点的 x，取自输入里的真实数据点；一维输入得形状 ``(1,)``。

    Raises
    ------
    ValueError
        *algorithm*、*direction*、*feature*、*locate* 不认识；长度、*h* 不是正的有限数；百分比不在 0 和 100 之间；
        小波名不认识；*levels* 超出 1～10；*x* 不是一维、长度与行数不匹配或不单调；*values* 不是一维或二维。
    TypeError
        参数类型不对（整数参数不收 ``bool`` 和小数）；*values* 或 *x* 是复数；*x* 写成 ``'index'`` 以外的字符串。

    See Also
    --------
    onset_details : 同样的判定，给出特征曲线、安静段和阈值，用来检查结果。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib.operators import onset
    >>> t = np.linspace(0, 2, 2001)                                   # 秒
    >>> y = np.where(t >= 0.6, 1 - np.exp(-(t - 0.6) / 0.08), 0.0)    # 0.6 s 开始的指数上升
    >>> y = y + 0.02 * np.random.default_rng(0).standard_normal(t.size)
    >>> found = onset(y, x=t, smooth=0.16, window=0.025, threshold=25)   # 尺度按数据试：1 kHz、噪声较大
    >>> bool(abs(found[0] - 0.6) < 0.02)
    True
    """
    settings = _onset_settings(algorithm=algorithm, direction=direction, baseline=baseline, smooth=smooth, h=h,
                               feature=feature, hold=hold, window=window, quiet=quiet, threshold=threshold,
                               locate=locate, wavelet=wavelet, levels=levels)
    data, flat, x = _onset_inputs(values, x, 'onset')
    result = np.full((1, data.shape[1]), np.nan)
    for column in range(data.shape[1]):
        row = _onset_row(data[:, column], x, settings)
        if row is not None:
            result[0, column] = x[row]
    return result[:, 0] if flat else result


def _onset_points(values, *, x, algorithm: str = 'integral', direction: str = 'both', baseline: float | None = None,
                  smooth: float | None = None, h: float | None = None, feature: str = 'value',
                  hold: float | None = None, window: float | None = None, quiet: float = 1.0, threshold: float = 5.0,
                  locate: str = 'departure', wavelet: str = 'sym4', levels: int | np.integer = 6) -> np.ndarray:
    """登记的起始点检测用的算子：每个输入列给出起点所在的行号、x、y 三列，按列交错排，形状 ``(1, 3 × 列数)``；
    行号从 0 数，跳过的非有限行也算；未检出时三列都是 NaN（参数同 `onset`）。"""
    settings = _onset_settings(algorithm=algorithm, direction=direction, baseline=baseline, smooth=smooth, h=h,
                               feature=feature, hold=hold, window=window, quiet=quiet, threshold=threshold,
                               locate=locate, wavelet=wavelet, levels=levels)
    data, _, x = _onset_inputs(values, x, 'onset')
    result = np.full((1, data.shape[1] * 3), np.nan)
    for column in range(data.shape[1]):
        row = _onset_row(data[:, column], x, settings)
        if row is not None:
            result[0, 3 * column:3 * column + 3] = (row, x[row], data[row, column])
    return result


def _onset_row(y: np.ndarray, x: np.ndarray, settings: dict) -> int | None:
    """一列的起点所在的原始行号；没找到为 None。判定在等距网格上做：x 等距时网格就是有效行，
    不等距时取 x 离网格起点最近的有效行（网格第 k 点不是原始第 k 行）。"""
    grid, _, found = _onset_column(y, x, settings)
    return None if found.onset is None else _nearest_row(y, x, grid[found.onset])


def _nearest_row(y: np.ndarray, x: np.ndarray, at: float) -> int:
    """x、y 都有限的行里，x 离 *at* 最近的那一行的原始行号（一样近时取前一行）。"""
    valid = np.flatnonzero(np.isfinite(y) & np.isfinite(x))
    with np.errstate(over='ignore'):                            # 两端的 x 接近浮点上限时差值可能溢出成无穷
        return int(valid[np.argmin(np.abs(x[valid] - at))])


def onset_details(values, *, x, algorithm: str = 'integral', direction: str = 'both', baseline: float | None = None,
                  smooth: float | None = None, h: float | None = None, feature: str = 'value',
                  hold: float | None = None, window: float | None = None, quiet: float = 1.0,
                  threshold: float = 5.0, locate: str = 'departure', wavelet: str = 'sym4',
                  levels: int | np.integer = 6) -> OnsetDetails:
    """
    一列数据的起始点判定过程：网格、特征曲线、安静段、基线与阈值带、检测点和起点。

    使用 `onset` 的同一套判定规则。调参时可在信号曲线上标注安静段和起点，再用特征曲线检查检测点与阈值的关系。

    Parameters
    ----------
    values : array_like
        一维数组，或只有一列的二维数组。
    x : array_like or 'index'
        实数坐标数组，或用 ``'index'`` 采用输入的零基行序号。与 `onset` 一致。
    algorithm, direction, baseline, smooth, h, feature, hold, window, quiet, threshold, locate, wavelet, levels
        同 `onset`。

    Returns
    -------
    OnsetDetails
        判定过程；未检出时保留可用曲线，``onset`` 为 NaN。各标量和区间的缺失值见 `OnsetDetails`。

    Raises
    ------
    ValueError
        *values* 不止一列；其余同 `onset`。
    TypeError
        同 `onset`。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib.operators import onset_details
    >>> t = np.linspace(0, 2, 2001)
    >>> y = (t >= 0.6) + 0.02 * np.random.default_rng(0).standard_normal(t.size)
    >>> found = onset_details(y, x=t, smooth=0.16, window=0.025, threshold=25, locate='knee')   # 阶跃：用拐角
    >>> round(float(found.onset), 3), found.feature.shape
    (0.6, (2001,))
    >>> flat = onset_details(np.zeros(32), x='index')
    >>> flat.x.size, bool(np.isnan(flat.onset)), bool(np.isnan(flat.feature).all())
    (32, True, True)
    """
    settings = _onset_settings(algorithm=algorithm, direction=direction, baseline=baseline, smooth=smooth, h=h,
                               feature=feature, hold=hold, window=window, quiet=quiet, threshold=threshold,
                               locate=locate, wavelet=wavelet, levels=levels)
    data, _, x = _onset_inputs(values, x, 'onset_details')
    if data.shape[1] != 1:
        raise PlotlibValueError('compute.onset_details_column', shape=data.shape)
    grid, signal, found = _onset_column(data[:, 0], x, settings)

    def at(index: int | None) -> float:
        return float(grid[index]) if index is not None else np.nan

    # 安静段是半开区间，止于下一个点；给的安静段比记录还长时止于最后一个点
    quiet_x = ((at(found.quiet[0]), at(min(found.quiet[1], grid.shape[0] - 1))) if found.quiet is not None
               else (np.nan, np.nan))
    onset_x = np.nan if found.onset is None else float(x[_nearest_row(data[:, 0], x, grid[found.onset])])
    return OnsetDetails(algorithm=settings['algorithm'], x=grid, y=signal, feature=found.feature, quiet=quiet_x,
                        level=float(found.level), band=(float(found.band[0]), float(found.band[1])),
                        detected=at(found.detected), onset=onset_x)


def _onset_settings(*, algorithm, direction, baseline, smooth, h, feature='value', hold=None, window=None, quiet=1.0,
                    threshold=5.0, locate='departure', wavelet='sym4', levels: int | np.integer = 6) -> dict:
    """检查起始点检测的参数（只查所选算法用到的），整理成字典。"""
    if not isinstance(algorithm, str) or algorithm not in _ONSET_ALGORITHMS:
        raise PlotlibValueError('compute.onset_algorithm', value=algorithm, choices=list(_ONSET_ALGORITHMS))
    _check_onset_length('baseline', baseline)
    if algorithm != 'wavelet':
        _check_onset_length('smooth', smooth)
    statistical = algorithm in ('threshold', 'wavelet')         # 按噪声判定的两种才有方向和倍数
    if statistical:
        if not isinstance(direction, str) or direction not in _ONSET_DIRECTIONS:
            raise PlotlibValueError('compute.onset_direction', value=direction, choices=list(_ONSET_DIRECTIONS))
        if h is not None and not _is_real_number(h):
            raise PlotlibTypeError('compute.onset_h', value=h)
        if h is not None and not (_is_finite(h) and h > 0):
            raise PlotlibValueError('compute.onset_h', value=h)
    settings = {'algorithm': algorithm, 'direction': direction if statistical else 'both', 'baseline': baseline,
                'smooth': None if algorithm == 'wavelet' else smooth, 'h': h if statistical else None,
                'feature': 'value', 'hold': None, 'window': None, 'quiet': 1.0, 'threshold': 5.0,
                'locate': 'departure', 'wavelet': 'sym4', 'levels': 6}
    if algorithm == 'threshold':
        if not isinstance(feature, str) or feature not in _ONSET_FEATURES:
            raise PlotlibValueError('compute.onset_feature', value=feature, choices=list(_ONSET_FEATURES))
        _check_onset_length('hold', hold)
        settings.update(feature=feature, hold=hold)
    elif algorithm in ('integral', 'aic'):                     # aic 用 integral 粗定，收同样的参数
        _check_onset_length('window', window)
        _check_onset_percent('quiet', quiet)
        _check_onset_percent('threshold', threshold)
        if not isinstance(locate, str) or locate not in _ONSET_LOCATES:
            raise PlotlibValueError('compute.onset_locate', value=locate, choices=list(_ONSET_LOCATES))
        settings.update(window=window, quiet=float(quiet), threshold=float(threshold), locate=locate)
    elif algorithm == 'wavelet':
        import pywt                                             # 用到时才导入，不拖慢 import plotlib
        if not isinstance(wavelet, str) or wavelet not in pywt.wavelist(kind='discrete'):  # pyright: ignore[reportAttributeAccessIssue]
            raise PlotlibValueError('compute.onset_wavelet', value=wavelet)
        if not _is_index(levels):
            raise PlotlibTypeError('compute.onset_levels', value=levels, limit=_ONSET_MAX_LEVELS)
        if not 1 <= levels <= _ONSET_MAX_LEVELS:
            raise PlotlibValueError('compute.onset_levels', value=levels, limit=_ONSET_MAX_LEVELS)
        settings.update(wavelet=wavelet, levels=int(levels))
    return settings


def _check_onset_length(name: str, value) -> None:
    """长度类参数：None，或正的有限实数（x 的单位）。"""
    if value is None:
        return
    if not _is_real_number(value):
        raise PlotlibTypeError('compute.onset_length', name=name, value=value)
    if not (_is_finite(value) and value > 0):
        raise PlotlibValueError('compute.onset_length', name=name, value=value)


def _check_onset_percent(name: str, value) -> None:
    """百分比参数：0 和 100 之间（不含两端）的实数。"""
    if not _is_real_number(value):
        raise PlotlibTypeError('compute.onset_percent', name=name, value=value)
    if not (_is_finite(value) and 0 < value < 100):
        raise PlotlibValueError('compute.onset_percent', name=name, value=value)


def _onset_inputs(values, x, name: str) -> tuple[np.ndarray, bool, np.ndarray]:
    """整理数值和 x：只收实数，x 的有限值严格单调。"""
    data, flat = _as_table(values, name)
    if np.iscomplexobj(data):
        raise PlotlibTypeError('compute.onset_complex')
    x = _as_x(x, data.shape[0], name)
    if not _strictly_monotonic(x):
        raise PlotlibValueError('compute.onset_x_monotonic')
    return data.astype(np.float64), flat, x


def _onset_column(y: np.ndarray, x: np.ndarray, settings: dict) -> tuple[np.ndarray, np.ndarray, _Found]:
    """一列：整理到网格，按算法判定；点太少或是常数时什么也不找。返回 (网格 x, 网格上的信号, 判定)。

    判定在幅值缩放到 1 以内的信号上做，平方、方差、对数不会上溢或下溢；乘的是 2 的整数次幂，浮点运算逐位等比，
    幅值正常时结果和不缩放完全相同。判定给出的特征曲线、基线和阈值带再换回原信号的单位。
    """
    found_grid = _uniform_grid(y, x)
    grid, signal = found_grid.x, found_grid.y
    count = signal.shape[0]
    if count < _ONSET_MIN_POINTS or signal.min() == signal.max():
        return grid, signal, _Found(feature=np.full(count, np.nan))
    exponent = math.frexp(float(np.max(np.abs(signal))))[1]     # 最大幅值 = m·2^exponent，0.5 ≤ m < 1
    scaled = np.ldexp(signal, -exponent)
    scale = _OnsetScale(scaled, grid, settings)
    algorithm = settings['algorithm']
    if algorithm == 'integral':
        found = _onset_integral(scaled, scale, settings)
    elif algorithm == 'threshold':
        found = _onset_threshold(scaled, scale, settings)
    elif algorithm == 'aic':
        found = _onset_aic(scaled, scale, settings)
    else:
        found = _onset_wavelet(scaled, scale, settings)
    return grid, signal, _in_units(found, settings, exponent)


def _in_units(found: _Found, settings: dict, exponent: int) -> _Found:
    """把缩放后的判定换回原信号的单位：信号乘过 2^−exponent，数值、导数特征乘回 2^exponent，能量（平方）乘回
    4^exponent；AIC 各段的方差都乘过 4^−exponent，整体加回 (n − 1)·ln 4^exponent；小波的特征是层数，不用换。"""
    algorithm = settings['algorithm']
    if algorithm == 'wavelet' or exponent == 0:
        return found
    if algorithm == 'aic':                                      # 分界点 k = 2～n−2，有限值有 n − 3 个
        return replace(found, feature=found.feature + (np.isfinite(found.feature).sum() + 2) * exponent * math.log(4))
    power = 2 * exponent if settings['feature'] == 'energy' else exponent
    with np.errstate(over='ignore'):                            # 原单位的能量可能超出浮点范围，那就是无穷
        return replace(found, feature=np.ldexp(found.feature, power), level=float(np.ldexp(found.level, power)),
                       band=(float(np.ldexp(found.band[0], power)), float(np.ldexp(found.band[1], power))))


class _OnsetScale:
    """一列在网格上的尺度：点数、采样间隔、阈值倍数、平滑宽度和安静段长度（点数）。"""

    def __init__(self, signal: np.ndarray, grid: np.ndarray, settings: dict):
        self.count = signal.shape[0]
        self.step = abs(float(grid[-1] / (self.count - 1) - grid[0] / (self.count - 1)))   # 先除再减，不溢出
        self.h = settings['h'] if settings['h'] is not None else math.sqrt(2 * math.log(self.count))
        largest = self.count if self.count % 2 else self.count - 1           # 平滑窗口是奇数，不超过点数
        self.cap = max(5, min(_odd(self.count // 10), largest))
        if settings['smooth'] is not None:
            self.width = min(max(5, _odd(self.points(settings['smooth']))), largest)
        elif settings['algorithm'] in ('integral', 'aic'):      # 纯相对的判据不估噪声，尺度用起手值
            self.width = min(_INTEGRAL_SMOOTH, largest)
        else:
            self.width = _auto_width(signal, self.h, self.cap)
        self.edge = self.width // 2
        baseline = settings['baseline']
        self.quiet = None if baseline is None else min(max(5, round(self.points(baseline))), self.count)

    def points(self, length: float) -> float:
        """x 的长度换算成点数。"""
        return length / self.step


def _odd(value: float) -> int:
    """不小于 *value* 的奇数。"""
    whole = int(math.ceil(value))
    return whole if whole % 2 else whole + 1


def _robust(values: np.ndarray) -> tuple[float, float]:
    """中位数和由 MAD 换算的标准差（正态时无偏）；MAD 为 0 时退回标准差。"""
    center = float(np.median(values))
    spread = float(np.median(np.abs(values - center))) / 0.6745
    return center, spread if spread > 0 else float(np.std(values))


def _quiet_level(curve: np.ndarray, quiet: tuple[int, int], width: int, smoothed_noise: float | None) -> tuple[float, float]:
    """特征在安静段的基线和噪声。

    平滑后相邻点高度相关，安静段不到平滑宽度的 10 倍时独立样本太少，噪声估不稳；这时改用全段的白噪声
    按平滑系数换算出的 *smoothed_noise* （能量特征没有换算关系，仍用安静段）。
    """
    level, noise = _robust(curve[quiet[0]:quiet[1]])
    if smoothed_noise is not None and quiet[1] - quiet[0] < 10 * width:
        noise = smoothed_noise
    return level, noise


def _smoothed_noise(signal: np.ndarray, scale: '_OnsetScale', feature: str) -> float | None:
    """白噪声经 Savitzky-Golay 平滑（求导）后的标准差：白噪声标准差 × 系数的范数（求导再除以采样间隔）。"""
    from scipy.signal import savgol_coeffs
    if feature == 'energy':
        return None
    deriv = 1 if feature == 'derivative' else 0
    gain = float(np.linalg.norm(savgol_coeffs(scale.width, _SG_ORDER, deriv=deriv, use='dot')))
    return _white_noise(signal) * gain / (scale.step if deriv else 1.0)


def _white_noise(signal: np.ndarray) -> float:
    """噪声的标准差：间隔 k = 1、2、4……个点的差分各求稳健标准差，除以 √2 后取最大，k 最多到点数的 1/50。

    白噪声各个间隔结果一样；滤过的噪声相邻点相关，一阶差分几乎抵消了它，间隔超过相关长度后才显出真实大小。
    漂移让同一间隔的差分整体平移，被中位数减掉；台阶和变化段只占少数差分。MAD 为 0（量化数据）时退回标准差。
    """
    largest, lag = max(1, signal.shape[0] // 50), 1
    noise = 0.0
    while lag <= largest:
        noise = max(noise, _robust(signal[lag:] - signal[:-lag])[1] / math.sqrt(2))
        lag *= 2
    return noise


def _savgol(signal: np.ndarray, width: int, deriv: int = 0, delta: float = 1.0) -> np.ndarray:
    """三阶 Savitzky-Golay 平滑（求导），同 ``scipy.signal.savgol_filter`` 的 ``mode='interp'``。

    窗口大时直接卷积是 O(n·w)，10⁵ 个点、10⁴ 宽的窗口要一秒；这时中段改用分段 FFT 卷积，两端各半个窗口
    仍用 SciPy 的多项式拟合，结果和 ``savgol_filter`` 相同。
    """
    from scipy.signal import oaconvolve, savgol_coeffs, savgol_filter
    count = signal.shape[0]
    if width <= 101 or count < 4 * width:
        return np.asarray(savgol_filter(signal, width, _SG_ORDER, deriv=deriv, delta=delta))
    half = width // 2
    result = np.empty(count)
    result[half:count - half] = oaconvolve(signal, savgol_coeffs(width, _SG_ORDER, deriv=deriv, delta=delta,
                                                                use='conv'), mode='valid')
    result[:half] = np.asarray(savgol_filter(signal[:width], width, _SG_ORDER, deriv=deriv, delta=delta))[:half]
    result[count - half:] = np.asarray(savgol_filter(signal[-width:], width, _SG_ORDER, deriv=deriv,
                                                     delta=delta))[-half:]
    return result


def _auto_width(signal: np.ndarray, h: float, cap: int) -> int:
    """最小的 Savitzky-Golay 窗口，使导数的噪声带（h 倍）不超过导数峰值的 10%，即能分辨 10% 的变化。"""
    from scipy.signal import savgol_coeffs                      # 用到时才导入，不拖慢 import plotlib
    noise = _white_noise(signal)
    width = 5
    while width < cap:
        band = h * noise * float(np.linalg.norm(savgol_coeffs(width, _SG_ORDER, deriv=1, use='dot')))
        peak = float(np.max(np.abs(_savgol(signal, width, deriv=1))))
        if band <= 0.1 * peak:
            return width
        width = _odd(width * 1.3)
    return cap


def _deviation(feature: np.ndarray, level: float, direction: str) -> np.ndarray:
    """特征偏离基线的量，按方向取符号：向上看变大的部分，向下看变小的部分，两者看绝对值。"""
    if direction == 'up':
        return feature - level
    if direction == 'down':
        return level - feature
    return np.abs(feature - level)


def _band(level: float, width: float, direction: str) -> tuple[float, float]:
    """阈值带 (下, 上)：只找一个方向时另一侧为无穷。"""
    return (level - width if direction != 'up' else -np.inf, level + width if direction != 'down' else np.inf)


def _first_run(mask: np.ndarray, hold: int, start: int) -> int | None:
    """从 *start* 起第一段连续 *hold* 个 True 的起点；没有为 None。"""
    hold = max(int(hold), 1)
    if start >= mask.shape[0]:
        return None
    counts = np.concatenate([[0], np.cumsum(mask[start:], dtype=np.int64)])
    full = np.flatnonzero(counts[hold:] - counts[:-hold] == hold)
    return None if full.size == 0 else start + int(full[0])


def _walk_back(deviation: np.ndarray, index: int, floor: float, stop: int) -> int:
    """从检测点往回走，停在最后一个偏离不超过 *floor* （一倍噪声）的点之后。"""
    while index > stop and deviation[index - 1] > floor:
        index -= 1
    return index


def _two_segments(feature: np.ndarray) -> int:
    """两段常数模型：让两段残差平方和最小的分界点（没有参数），用来粗定安静段。"""
    count = feature.shape[0]
    centered = feature - feature.mean()
    first, second = np.cumsum(centered), np.cumsum(centered ** 2)
    k = np.arange(2, count - 1)
    left = second[k - 1] - first[k - 1] ** 2 / k
    right = (second[-1] - second[k - 1]) - (first[-1] - first[k - 1]) ** 2 / (count - k)
    return int(k[np.argmin(left + right)])


def _aic_curve(segment: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Maeda AIC：AIC(k) = k·ln var(前 k 个) + (n − k − 1)·ln var(其余)，用累积和一遍算完；返回 (k, AIC)。"""
    count = segment.shape[0]
    centered = segment - segment.mean()
    first, second = np.cumsum(centered), np.cumsum(centered ** 2)
    k = np.arange(2, count - 1)
    left = second[k - 1] / k - (first[k - 1] / k) ** 2
    right = (second[-1] - second[k - 1]) / (count - k) - ((first[-1] - first[k - 1]) / (count - k)) ** 2
    floor = (1e-12 * max(float(np.max(np.abs(centered))), np.finfo(float).tiny)) ** 2   # 没有噪声的一段方差为 0
    return k, k * np.log(np.maximum(left, 0) + floor) + (count - k - 1) * np.log(np.maximum(right, 0) + floor)


def _two_lines(segment: np.ndarray) -> int:
    """两段直线模型：左右各拟合一条直线（可以不相连），残差平方和最小的分界点。阶跃、折点、带漂移的都能拟合。"""
    count = segment.shape[0]
    j = np.arange(count, dtype=float)
    values = segment - segment.mean()
    sums = [np.concatenate([[0.0], np.cumsum(v)]) for v in (np.ones(count), j, j * j, values, j * values,
                                                               values * values)]

    def residual(start: np.ndarray, stop: np.ndarray) -> np.ndarray:
        n, sx, sxx, sy, sxy, syy = (s[stop] - s[start] for s in sums)
        spread = n * sxx - sx * sx
        slope = np.divide(n * sxy - sx * sy, spread, out=np.zeros_like(spread), where=spread > 0)
        intercept = (sy - slope * sx) / n
        return (syy - 2 * intercept * sy - 2 * slope * sxy + n * intercept ** 2 + 2 * intercept * slope * sx
                + slope ** 2 * sxx)

    k = np.arange(3, count - 2)
    return int(k[np.argmin(residual(np.zeros_like(k), k) + residual(k, np.full_like(k, count)))])


def _refine(signal: np.ndarray, first: int, last: int, reach: int, model: str) -> int:
    """在 [first − reach, last + reach) 里用原始数据拟合局部模型定起点：'line' 两段直线，'variance' 两段方差。

    *first* 是往回走到的点（可能走过头），*last* 是检测点（偏晚），起点在两者之间，两边再各留 *reach* 的余量。
    """
    start, stop = max(0, first - reach), min(signal.shape[0], last + reach)
    if stop - start < 8:
        return first
    segment = signal[start:stop]
    if model == 'variance':
        k, curve = _aic_curve(segment)
        return start + int(k[np.argmin(curve)])
    return start + _two_lines(segment)


def _onset_feature(signal: np.ndarray, scale: _OnsetScale, feature: str) -> tuple[np.ndarray, int]:
    """特征曲线和它用的平滑宽度（点数）。"""
    if feature == 'value':
        return _savgol(signal, scale.width), scale.width
    if feature == 'derivative':
        return _savgol(signal, scale.width, deriv=1, delta=scale.step), scale.width
    from scipy.ndimage import uniform_filter1d
    energy = np.empty_like(signal)                              # TKEO：ψ[n] = y[n]² − y[n−1]·y[n+1]
    energy[1:-1] = signal[1:-1] ** 2 - signal[:-2] * signal[2:]
    energy[0], energy[-1] = energy[1], energy[-2]
    width = min(max(scale.width, _odd(2 * scale.h ** 2)), scale.count)
    return uniform_filter1d(energy, width, mode='nearest'), width


def _hold_points(scale: _OnsetScale, settings: dict, width: int) -> int:
    """持续越过阈值要求的点数：给了 hold 就换算，否则取平滑宽度（导数特征取一半）。"""
    if settings['hold'] is not None:
        return max(2, round(scale.points(settings['hold'])))
    return width if settings['feature'] != 'derivative' else max(width // 2, 2)


def _settled(found: _Found) -> _Found:
    """安静段止于起点（精修可能把起点挪到原来安静段的末端之前）。"""
    if found.onset is None or found.quiet is None or found.quiet[1] <= found.onset:
        return found
    quiet = (min(found.quiet[0], found.onset - 1), found.onset) if found.onset > 0 else None   # 起点在第一个点：没有安静段
    return _Found(feature=found.feature, quiet=quiet, level=found.level, band=found.band, detected=found.detected,
                  onset=found.onset)


def _onset_threshold(signal: np.ndarray, scale: _OnsetScale, settings: dict) -> _Found:
    """基线阈值法：安静段（给定，或两段均值粗定后迭代）上估基线和噪声，持续越过阈值处检测，再精修。"""
    feature = settings['feature']
    curve, width = _onset_feature(signal, scale, feature)
    edge = width // 2
    hold = _hold_points(scale, settings, width)
    if scale.quiet is not None:
        quiet_end, rounds = scale.quiet, 1
    elif scale.count - 2 * edge < 4:                            # 平滑窗口差不多和记录一样长，两段模型没有余地
        return _Found(feature=curve)
    else:
        quiet_end, rounds = edge + _two_segments(curve[edge:scale.count - edge]), 3
    found = _Found(feature=curve)
    smoothed = _smoothed_noise(signal, scale, feature)
    for _ in range(rounds):
        quiet = (edge, max(quiet_end, edge + 5))
        level, noise = _quiet_level(curve, quiet, width, smoothed)
        band = _band(level, scale.h * noise, settings['direction'])
        deviation = _deviation(curve, level, settings['direction'])
        detected = _first_run(deviation > scale.h * noise, hold, edge)
        if detected is None:
            found = _Found(feature=curve, quiet=quiet, level=level, band=band)
            break
        start = _walk_back(deviation, detected, noise, edge)
        found = _Found(feature=curve, quiet=quiet, level=level, band=band, detected=detected,
                       onset=_refine(signal, start, detected, width, 'variance' if feature == 'energy' else 'line'))
        quiet_end = start - edge
    return _settled(found)


def _onset_integral(signal: np.ndarray, scale: _OnsetScale, settings: dict) -> _Found:
    """累积积分法（用户的流程）：不估计噪声，每个判断都相对于信号自身的变化量。

    导数分窗求均值，相邻窗均值之差取绝对值后累积（向上、向下的偏离都算，找的是第一次偏离），到总量的 quiet%
    之前算安静段；阈值是 threshold% × 导数的全幅（1～99 分位数之差）。导数连续 window 个点越过阈值处检测，
    顺着检测点的方向往回走到导数最后一次回到基线水平的地方，再在附近用两段直线精修。
    """
    width, edge = scale.width, scale.edge
    derivative = _savgol(signal, width, deriv=1, delta=scale.step)
    window = (max(2, round(scale.points(settings['window']))) if settings['window'] is not None
              else _INTEGRAL_WINDOW)
    stop = scale.count - edge                                   # 两端各半个平滑窗口受边界影响，不用
    if scale.quiet is not None:
        quiet = (edge, max(scale.quiet, edge + 5))
    else:
        count = (stop - edge) // window
        if count < 3:
            return _Found(feature=derivative)
        means = derivative[edge:edge + count * window].reshape(count, window).mean(axis=1)
        jumps = np.abs(np.diff(means))
        if jumps.sum() == 0:
            return _Found(feature=derivative)
        reached = int(np.argmax(np.cumsum(jumps) / jumps.sum() >= settings['quiet'] / 100))
        quiet = (edge, edge + max(reached, 1) * window)         # 第 reached 窗到下一窗变了：它之前的窗算安静
        if quiet[1] - quiet[0] < 5:
            quiet = (edge, edge + 5)
    level = float(np.median(derivative[quiet[0]:quiet[1]]))
    low, high = np.percentile(derivative[edge:stop], [1, 99])
    reach = settings['threshold'] / 100 * float(high - low)
    band = _band(level, reach, 'both')                          # 找第一次偏离，不分方向
    deviation = _deviation(derivative, level, 'both')
    detected = _first_run(deviation > reach, window, quiet[0])
    if detected is None:
        return _Found(feature=derivative, quiet=quiet, level=level, band=band)
    sign = 1.0 if derivative[detected] >= level else -1.0
    start = detected
    while start > edge and sign * (derivative[start - 1] - level) > 0:     # 往回走到导数回到基线水平
        start -= 1
    knee = _refine(signal, start, detected, width, 'line')
    if settings['locate'] == 'knee':
        found = knee
    else:   # 往回走的点偏早（平滑把变化往前摊），拐角偏晚（慢慢弯起来时），取中点；往回走的点更晚时取它
        found = start if start > knee else (start + knee) // 2
    return _settled(_Found(feature=derivative, quiet=quiet, level=level, band=band, detected=detected, onset=found))


def _onset_aic(signal: np.ndarray, scale: _OnsetScale, settings: dict) -> _Found:
    """AIC 拾取：先用累积积分法（同样的参数）粗定，在 [0, 粗定点 + 余量) 里找 AIC 最小的分界点。"""
    coarse = _onset_integral(signal, scale, settings)
    curve = np.full(scale.count, np.nan)
    if coarse.onset is None:
        return _Found(feature=curve)
    stop = min(scale.count, coarse.onset + max(coarse.onset // 2, scale.width))
    k, values = _aic_curve(signal[:stop])
    curve[k] = values
    best = int(k[np.argmin(values)])
    return _Found(feature=curve, quiet=(0, best), detected=coarse.onset, onset=best)


def _onset_wavelet(signal: np.ndarray, scale: _OnsetScale, settings: dict) -> _Found:
    """平稳小波多尺度检测：相邻两层在随尺度放大的容差内都超过 h 倍噪声的最早位置，按方向检查后精修。"""
    import pywt
    count = scale.count
    levels = max(1, min(settings['levels'], int(math.log2(count)) - 3))    # 最粗一层的尺度不超过长度的 1/8
    name = settings['wavelet']
    block = 2 ** levels
    # 两端镜像延拓：平稳小波按周期处理，首尾接缝会像突变（PyWavelets 用星号导出，pyright 看不到它的属性）
    side = len(pywt.Wavelet(name).dec_lo) * block  # pyright: ignore[reportAttributeAccessIssue]
    total = int(math.ceil((count + 2 * side) / block) * block)
    padded = np.pad(signal, (side, total - count - side), mode='symmetric')
    details = pywt.swt(padded, name, level=levels, trim_approx=True, norm=True)[:0:-1]   # 由细到粗
    probe = (np.arange(total) >= total // 2).astype(float)       # 单位阶跃的响应峰值定各层的位置偏移
    shifts = [int(np.argmax(np.abs(c))) - total // 2
              for c in pywt.swt(probe, name, level=levels, trim_approx=True, norm=True)[:0:-1]]
    marked, grown = [], []
    for level, (coefficients, shift) in enumerate(zip(details, shifts)):
        coefficients = np.roll(coefficients, -shift)[side:side + count]
        reference = coefficients if scale.quiet is None else coefficients[:scale.quiet]
        noise = max(_robust(reference)[1], _WAVELET_FLOOR * float(np.max(np.abs(coefficients))))
        mark = np.abs(coefficients) > scale.h * noise
        reach = 2 ** level
        marked.append(mark)
        grown.append(np.convolve(mark, np.ones(2 * reach + 1), mode='same') > 0)
    curve = np.sum(marked, axis=0).astype(float)
    pairs = [grown[level] & grown[level + 1] for level in range(levels - 1)] if levels > 1 else grown
    hits = np.any(pairs, axis=0)
    position = 0
    while True:
        candidates = np.flatnonzero(hits[position:])
        if candidates.size == 0:
            return _Found(feature=curve)
        detected = position + int(candidates[0])
        finest = next(level for level, pair in enumerate(pairs) if pair[detected])
        reach = max(2 ** (finest + 2), 8)
        start = _refine(signal, detected, detected + reach, reach, 'line')
        before, after = signal[max(0, start - reach):start], signal[start:start + reach]
        rise = float(np.median(after) - np.median(before)) if before.size and after.size else 0.0
        direction = settings['direction']                       # 前后一样高（孤立的尖峰）时只找一个方向都不算
        if direction == 'both' or (rise > 0 if direction == 'up' else rise < 0):
            end = start if scale.quiet is None else min(scale.quiet, start)
            return _settled(_Found(feature=curve, quiet=(0, end) if end > 0 else None, detected=detected,
                                   onset=start))
        position = detected + reach
