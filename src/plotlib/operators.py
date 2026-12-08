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

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from .dataset import _is_index
from .errors import PlotlibTypeError, PlotlibValueError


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
    x : array_like
        一维，长度等于行数；去掉 NaN 后至少 2 个值，且严格单调（递增或递减都行，隔着 NaN 也不能折返）。

    Returns
    -------
    numpy.ndarray
        和 *values* 形状相同。

    Raises
    ------
    ValueError
        不到 2 行；*x* 不是一维、长度与行数不匹配、有效值不到 2 个、有重复值或不单调；*values* 不是一维或二维。
    TypeError
        *x* 是复数。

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
    """算子的 x：一维实数、长度等于行数，至少双精度。"""
    x = np.asarray(x)
    if x.ndim != 1 or x.shape[0] != rows:
        raise PlotlibValueError('compute.x_shape', name=name, rows=rows, shape=x.shape)
    if np.iscomplexobj(x):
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
    x : array_like
        一维实数数组，长度等于行数。

    Returns
    -------
    numpy.ndarray
        和 *values* 形状相同。

    Raises
    ------
    ValueError
        *x* 不是一维或长度不等于行数；*values* 不是一维或二维。
    TypeError
        *x* 是复数。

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
    x : array_like
        一维实数数组，长度等于行数。``'linear'``、``'modpoly'`` 按 x 拟合。
        ``'snip'``、``'arpls'`` 将保留的点等距处理，x 用于筛选有效行。
    algorithm : {'linear', 'modpoly', 'snip', 'arpls'}, default: 'modpoly'
        - ``'linear'``：端点直线。开头、末尾各 *points* 个有效点的平均连成直线，适合基线大致平直的数据；
        - ``'modpoly'``：迭代多项式（Lieber 与 Mahadevan-Jansen，2003）。用 *degree* 阶多项式拟合，
          把高出拟合线的点压到拟合线上再拟合，直到拟合线几乎不变；适合基线弯曲、峰较窄的光谱；
        - ``'snip'``：SNIP 削峰（Ryan 等，1988）。每个点和左右相隔 k 行的两点平均比较、取较小者，
          k 从 *half_window* 逐步减到 1（Morháč 等 1997 的递减窗口，峰肩不留尖刺），峰被逐层削平；
          *half_window* 要大于最宽的峰的半宽（按行数）；
        - ``'arpls'``：非对称重加权惩罚最小二乘（Baek 等，2015）。求一条平滑曲线，峰上方的点权重随残差自动变小；
          *lam* 越大越平滑。用 SciPy 的稀疏矩阵求解。
    points : int, default: 5
        ``'linear'`` 两端各取几个有效点平均，不小于 1。
    degree : int, default: 2
        ``'modpoly'`` 的多项式阶数，不小于 0。
    half_window : int, default: 20
        ``'snip'`` 的最大半宽（行数），不小于 1。
    lam : float, default: 1e5
        ``'arpls'`` 的平滑度，有限正数。合适的值和点数有关：点少或基线弯得厉害时调小（几百个点常用 1e2～1e4）。

    Returns
    -------
    numpy.ndarray
        和 *values* 形状相同。

    Raises
    ------
    ValueError
        *algorithm* 不认识；所选算法的参数超出范围；*x* 不是一维或长度不等于行数；*values* 不是一维或二维。
    TypeError
        所选算法的参数类型不对（整数参数不收 ``bool`` 和小数）；*values* 或 *x* 是复数。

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
        elif algorithm == 'snip':
            found = _snip_baseline(y_valid, int(half_window))
        else:
            found = _arpls_baseline(y_valid, float(lam))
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


def _arpls_baseline(y: np.ndarray, lam: float, tol: float = 1e-3, max_iter: int = 50) -> np.ndarray | None:
    """arPLS：解 (W + lam·DᵀD) z = W y（D 是二阶差分），按负残差的均值和标准差更新权重，权重的相对变化小于 *tol* 时停。"""
    from scipy import sparse                                          # 用到时才导入，不拖慢 import plotlib
    from scipy.sparse.linalg import spsolve

    rows = y.size
    if rows < 3:
        return None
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
    return np.asarray(found, dtype=float)


def _corrected_and_baseline(values, *, x, algorithm: str = 'modpoly', points: int = 5, degree: int = 2,
                            half_window: int = 20, lam: float = 1e5) -> np.ndarray:
    """登记的基线扣除用的算子：每个输入列给出「扣除后」「基线」两列，按列交错排（参数同 `baseline`）。"""
    data, _ = _as_table(values, 'baseline')
    found = baseline(data, x=x, algorithm=algorithm, points=points, degree=degree, half_window=half_window, lam=lam)
    with np.errstate(over='ignore', invalid='ignore'):
        corrected = data - found
    return np.stack([corrected, found], axis=2).reshape(data.shape[0], data.shape[1] * 2)   # 0 行时列数也要写明
