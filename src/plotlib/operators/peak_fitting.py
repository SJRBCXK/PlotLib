"""峰形拟合：用几个峰加一条背景描述整条曲线，得到各峰的位置、高度、半高宽、面积和标准误差。

可将寻峰结果或人工指定的位置交给 `start_peaks` 估算初值，再用 `fit_peaks` 联合拟合。
多个峰重叠时，分量的可辨识性取决于峰形、背景、采样密度和噪声水平。

当 *log_x* 为 True 时，仍传入原始正数横坐标，模型内部按 log10(x) 计算，半高宽以十倍频程为单位。
Debye、Cole-Cole 和 Havriliak-Negami 损耗峰要求使用对数横轴。

所有峰形都用「峰顶位置」和「峰顶高度」作参数，界面上拖动峰顶就是改这两个数；介电峰的松弛强度和松弛时间由它们换算
（见 `peak_features`）。
"""
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np

from ..errors import PlotlibTypeError, PlotlibValueError
from .core import _is_finite, _is_real_number

_LN2 = math.log(2)
_LN10 = math.log(10)
_LARGEST = 40_000_000       # 点数 × 待定参数个数的上限，约合 320 MB
_WEIGHTS = ('equal', 'relative', 'counts')


# ══════════════════════════════════════════════
# 一、峰形
# ══════════════════════════════════════════════
@dataclass(frozen=True)
class PeakShape:
    """
    一种峰形，由 `peak_shapes` 列出。

    Attributes
    ----------
    name : str
        峰形的名字。
    parameters : tuple of str
        除 ``position``、``height`` 之外的参数。
    log_x : bool
        是否只能用在对数横轴上。
    limits : dict of str to (float, float)
        各参数的取值范围。``width`` 的约束由输入数据决定。

    Examples
    --------
    >>> from plotlib.operators import peak_shapes
    >>> shape = peak_shapes()['gaussian']
    >>> shape.parameters, shape.log_x
    (('width',), False)
    """

    name: str
    parameters: tuple[str, ...]
    log_x: bool
    limits: Mapping[str, tuple[float, float]]


def _gaussian(u: np.ndarray, p: Mapping[str, float]) -> np.ndarray:
    return np.exp(-np.minimum(4 * _LN2 * np.square(u / p['width']), 700.0))      # 再小就是非规格化数，算得很慢


def _lorentzian(u: np.ndarray, p: Mapping[str, float]) -> np.ndarray:
    return 1 / (1 + 4 * np.square(u / p['width']))


def _pseudo_voigt(u: np.ndarray, p: Mapping[str, float]) -> np.ndarray:
    return p['mix'] * _lorentzian(u, p) + (1 - p['mix']) * _gaussian(u, p)


def _asymmetric(u: np.ndarray, p: Mapping[str, float]) -> np.ndarray:
    """左右半高宽不同的 pseudo-Voigt；*skew* 是 (右 - 左) / (右 + 左)，总的半高宽仍是 *width*。"""
    return _pseudo_voigt(u / np.where(u < 0, 1 - p['skew'], 1 + p['skew']), p)


def _fraser_suzuki(u: np.ndarray, p: Mapping[str, float]) -> np.ndarray:
    skew = p['skew']
    if abs(skew) < 1e-6:
        return _gaussian(u, p)
    inner = 1 + 2 * math.sinh(skew) * u / p['width']            # 原式的宽度参数是 width · skew / sinh(skew)
    result = np.zeros(np.shape(u))
    own = inner > 0
    result[own] = np.exp(-_LN2 * np.square(np.log(inner[own]) / skew))
    return result


def _loss(power: np.ndarray | float, alpha: float, beta: float):
    """Havriliak-Negami 损耗（强度为 1），*power* 是 ln(ωτ)。"""
    z = np.exp(np.clip(alpha * np.asarray(power, dtype=np.float64), -300, 300))
    real, imaginary = 1 + z * math.cos(math.pi * alpha / 2), z * math.sin(math.pi * alpha / 2)
    return np.sin(beta * np.arctan2(imaginary, real)) / np.hypot(real, imaginary) ** beta


def _top_power(alpha: float, beta: float) -> float:
    """损耗峰顶处的 ln(ωτ)；beta 为 1 时是 0。"""
    unit = math.pi * alpha / (2 + 2 * beta)
    return math.log(math.sin(unit) / math.sin(unit * beta)) / alpha


def _havriliak_negami(u: np.ndarray, p: Mapping[str, float]) -> np.ndarray:
    alpha, beta = p.get('alpha', 1.0), p.get('beta', 1.0)
    top = _top_power(alpha, beta)
    return _loss(u * _LN10 + top, alpha, beta) / _loss(top, alpha, beta)


_NO_WIDTH: dict[str, tuple[float, float]] = {}
_SHAPES: dict[str, tuple[PeakShape, Callable[[np.ndarray, Mapping[str, float]], np.ndarray]]] = {
    shape.name: (shape, curve) for shape, curve in (
        (PeakShape('gaussian', ('width',), False, _NO_WIDTH), _gaussian),
        (PeakShape('lorentzian', ('width',), False, _NO_WIDTH), _lorentzian),
        (PeakShape('pseudo_voigt', ('width', 'mix'), False, {'mix': (0.0, 1.0)}), _pseudo_voigt),
        (PeakShape('asymmetric', ('width', 'skew', 'mix'), False, {'skew': (-0.95, 0.95), 'mix': (0.0, 1.0)}),
         _asymmetric),
        (PeakShape('fraser_suzuki', ('width', 'skew'), False, {'skew': (-2.0, 2.0)}), _fraser_suzuki),
        (PeakShape('debye', (), True, _NO_WIDTH), _havriliak_negami),
        (PeakShape('cole_cole', ('alpha',), True, {'alpha': (0.1, 1.0)}), _havriliak_negami),
        (PeakShape('havriliak_negami', ('alpha', 'beta'), True, {'alpha': (0.1, 1.0), 'beta': (0.1, 1.0)}),
         _havriliak_negami),
    )
}


def peak_shapes() -> dict[str, PeakShape]:
    """
    返回按名称索引的峰形定义，包括各峰形的附加参数和横轴要求。

    Returns
    -------
    dict of str to PeakShape
        名字对应的峰形：

        - ``gaussian``、``lorentzian``：高斯、洛伦兹；
        - ``pseudo_voigt``：两者按 *mix* 混合（1 为纯洛伦兹），XRD、拉曼常用；
        - ``asymmetric``：左右宽度不同的 pseudo-Voigt，*skew* 为正时右边宽；
        - ``fraser_suzuki``：不对称高斯，DTG、DSC 常用，*skew* 为正时右边拖尾；
        - ``debye``、``cole_cole``、``havriliak_negami``：介电损耗峰，*alpha* 越小峰越宽，*beta* 越小高频一侧越缓。

    Examples
    --------
    >>> from plotlib.operators import peak_shapes
    >>> peak_shapes()['havriliak_negami'].parameters
    ('alpha', 'beta')
    """
    return {name: shape for name, (shape, _) in _SHAPES.items()}


@dataclass(frozen=True)
class PeakModel:
    """
    一个峰：峰形、各参数的值，以及拟合时固定不动的参数。

    Parameters
    ----------
    shape : str
        峰形，见 `peak_shapes`。
    values : dict of str to float
        各参数的值，必须写全。``position`` 是峰顶的 x（对数横轴时也写原来的 x）；``height`` 是峰顶高度，向下的峰为负，
        为 0 时拟合不限方向；
        ``width`` 是半高宽，对数横轴时以数量级为单位。
    fixed : frozenset of str, optional
        拟合时保持不变的参数名。

    Raises
    ------
    ValueError
        峰形不认识；参数缺少、多余、不是有限数，或超出取值范围；固定了没有的参数。

    Examples
    --------
    >>> from plotlib.operators import PeakModel
    >>> peak = PeakModel('gaussian', {'position': 30, 'height': 2, 'width': 4})
    >>> peak.values['width']
    4.0
    """

    shape: str
    values: Mapping[str, float]
    fixed: frozenset[str] = field(default_factory=frozenset)

    def __post_init__(self):
        if self.shape not in _SHAPES:
            raise PlotlibValueError('fit.shape', value=self.shape, choices=list(_SHAPES))
        shape = _SHAPES[self.shape][0]
        names = ('position', 'height', *shape.parameters)
        if set(self.values) != set(names):
            raise PlotlibValueError('fit.parameters', shape=self.shape, names=list(names), given=list(self.values))
        if unknown := sorted(set(self.fixed) - set(names)):
            raise PlotlibValueError('fit.fixed', shape=self.shape, names=list(names), given=unknown)
        for name in names:
            value = self.values[name]
            low, high = shape.limits.get(name, (-math.inf, math.inf))
            valid = _is_real_number(value) and _is_finite(value) and low <= value <= high
            if not valid or name == 'width' and value <= 0:
                raise PlotlibValueError('fit.parameter_value', name=name, value=value,
                                        low=0 if name == 'width' else low, high=high)
        object.__setattr__(self, 'values', {name: float(self.values[name]) for name in names})
        object.__setattr__(self, 'fixed', frozenset(self.fixed))


def _axis(x: np.ndarray, log_x: bool) -> np.ndarray:
    """拟合用的横轴：对数横轴时取 log10，不是正数的点为 NaN。"""
    if not log_x:
        return x
    with np.errstate(divide='ignore', invalid='ignore'):
        return np.where(x > 0, np.log10(np.where(x > 0, x, 1.0)), np.nan)


def _checked_model(peak: PeakModel, log_x: bool) -> None:
    """介电峰只能用在对数横轴；对数横轴上的位置要是正数。"""
    if _SHAPES[peak.shape][0].log_x and not log_x:
        raise PlotlibValueError('fit.shape_log', shape=peak.shape)
    if log_x and peak.values['position'] <= 0:
        raise PlotlibValueError('fit.position_log', value=peak.values['position'])


def peak_curve(x, peak: PeakModel, *, log_x: bool = False) -> np.ndarray:
    """
    一个峰在各 x 处的值，不含背景。

    Parameters
    ----------
    x : array_like
        实数。对数横轴时不是正数的位置得到 NaN。
    peak : PeakModel
        峰。
    log_x : bool, default: False
        峰形是否建在 log10(x) 上。

    Returns
    -------
    numpy.ndarray
        和 *x* 同形状。

    Raises
    ------
    ValueError
        介电峰没有配对数横轴，或对数横轴上峰的位置不是正数。

    Examples
    --------
    >>> from plotlib.operators import PeakModel, peak_curve
    >>> peak = PeakModel('gaussian', {'position': 30, 'height': 2, 'width': 4})
    >>> peak_curve([28, 30, 32], peak).round(6).tolist()       # 半高宽是 4，两侧各走 2 降到一半
    [1.0, 2.0, 1.0]
    """
    _checked_model(peak, log_x)
    center = math.log10(peak.values['position']) if log_x else peak.values['position']
    return peak.values['height'] * _unit_curve(_axis(np.asarray(x, dtype=np.float64), log_x) - center, peak.shape,
                                              peak.values)


def _unit_curve(offset: np.ndarray, shape: str, values: Mapping[str, float]) -> np.ndarray:
    """峰顶高度为 1、位于 0 的峰形。"""
    with np.errstate(over='ignore', under='ignore'):
        return _SHAPES[shape][1](offset, values)


def _unit_area(shape: str, p: Mapping[str, float]) -> float:
    """峰顶高度为 1 时整个峰的面积。"""
    gaussian, lorentzian = math.sqrt(math.pi / _LN2) / 2, math.pi / 2
    if shape == 'gaussian':
        return gaussian * p['width']
    if shape == 'lorentzian':
        return lorentzian * p['width']
    if shape in ('pseudo_voigt', 'asymmetric'):
        return (p['mix'] * lorentzian + (1 - p['mix']) * gaussian) * p['width']
    if shape == 'fraser_suzuki':
        skew = p['skew']
        ratio = skew / math.sinh(skew) if abs(skew) > 1e-6 else 1.0
        return gaussian * p['width'] * ratio * math.exp(skew ** 2 / (4 * _LN2))
    alpha, beta = p.get('alpha', 1.0), p.get('beta', 1.0)
    return math.pi / (2 * _LN10) / float(_loss(_top_power(alpha, beta), alpha, beta))


def _full_width(shape: str, p: Mapping[str, float]) -> float:
    """半高宽；介电峰没有现成的式子，两侧各用二分法找。"""
    if 'width' in p:
        return p['width']
    total = 0.0
    for side in (-1, 1):
        low, high = 0.0, 1.0
        while float(_unit_curve(np.array([side * high]), shape, p)[0]) > 0.5:
            high *= 2
        for _ in range(50):
            middle = (low + high) / 2
            low, high = (middle, high) if float(_unit_curve(np.array([side * middle]), shape, p)[0]) > 0.5 else (low, middle)
        total += high
    return total


def peak_features(peak: PeakModel) -> dict[str, float]:
    """
    从单峰模型计算半高宽、全峰面积及适用的介电松弛参数。

    Parameters
    ----------
    peak : PeakModel
        峰。

    Returns
    -------
    dict of str to float
        所有峰形都有 ``width`` （半高宽）和 ``area`` （模型全峰面积，包含采样区间外的尾部）。
        介电峰另有 ``strength`` （松弛强度 Δε）和 ``tau`` （松弛时间，单位是 x 的倒数除以 2π：x 为 Hz 时是秒）。
        对数横轴时宽度和面积按数量级计，即对 log10(x) 积分。

    Examples
    --------
    >>> from plotlib.operators import PeakModel, peak_features
    >>> found = peak_features(PeakModel('debye', {'position': 1000, 'height': 5}))
    >>> round(found['strength'], 6), round(found['width'], 3)
    (10.0, 1.144)
    """
    values = peak.values
    found = {'width': _full_width(peak.shape, values), 'area': values['height'] * _unit_area(peak.shape, values)}
    if _SHAPES[peak.shape][0].log_x:
        alpha, beta = values.get('alpha', 1.0), values.get('beta', 1.0)
        top = _top_power(alpha, beta)
        found['strength'] = values['height'] / float(_loss(top, alpha, beta))
        found['tau'] = math.exp(top) / (2 * math.pi * values['position']) if values['position'] > 0 else math.nan
    return found


# ══════════════════════════════════════════════
# 二、背景
# ══════════════════════════════════════════════
_BACKGROUNDS: dict[str, tuple[str, ...]] = {
    'constant': ('offset',), 'linear': ('offset', 'slope'),
    'power': ('scale', 'exponent'), 'power_constant': ('scale', 'exponent', 'offset'),
}
_EXPONENTS = (0.02, 3.0)


@dataclass(frozen=True)
class Background:
    """
    和峰一起拟合的背景。

    Parameters
    ----------
    kind : {'constant', 'linear', 'power', 'power_constant'}
        常数 ``offset``；直线 ``offset + slope · x`` （对数横轴时 x 换成 log10(x)）；幂律 ``scale · x^(-exponent)``，
        用于介电损耗的直流电导项（指数为 1）和电极极化；幂律加常数，常数不小于 0。
    values : dict of str to float
        各参数的值。
    fixed : frozenset of str, optional
        拟合时保持不变的参数名，例如把电导项的 ``exponent`` 固定为 1。

    Raises
    ------
    ValueError
        种类不认识；参数缺少、多余或不是有限数；固定了没有的参数。

    Examples
    --------
    >>> from plotlib.operators import Background, background_curve
    >>> background_curve([1, 10, 100], Background('power', {'scale': 5, 'exponent': 1})).tolist()
    [5.0, 0.5, 0.05]
    """

    kind: str
    values: Mapping[str, float]
    fixed: frozenset[str] = field(default_factory=frozenset)

    def __post_init__(self):
        if self.kind not in _BACKGROUNDS:
            raise PlotlibValueError('fit.background', value=self.kind, choices=list(_BACKGROUNDS))
        names = _BACKGROUNDS[self.kind]
        if set(self.values) != set(names):
            raise PlotlibValueError('fit.parameters', shape=self.kind, names=list(names), given=list(self.values))
        if unknown := sorted(set(self.fixed) - set(names)):
            raise PlotlibValueError('fit.fixed', shape=self.kind, names=list(names), given=unknown)
        for name in names:
            if not (_is_real_number(self.values[name]) and _is_finite(self.values[name])):
                raise PlotlibValueError('fit.parameter_value', name=name, value=self.values[name], low=-math.inf,
                                        high=math.inf)
        object.__setattr__(self, 'values', {name: float(self.values[name]) for name in names})
        object.__setattr__(self, 'fixed', frozenset(self.fixed))


def background_curve(x, background: Background, *, log_x: bool = False) -> np.ndarray:
    """
    背景在各 x 处的值。

    Parameters
    ----------
    x : array_like
        实数；幂律背景在不是正数的位置得到 NaN。
    background : Background
        背景。
    log_x : bool, default: False
        直线背景是否建在 log10(x) 上；对幂律没有影响。

    Returns
    -------
    numpy.ndarray
        和 *x* 同形状。

    Examples
    --------
    >>> from plotlib.operators import Background, background_curve
    >>> background_curve([1, 100], Background('linear', {'offset': 1, 'slope': 2}), log_x=True).tolist()
    [1.0, 5.0]
    """
    values = background.values
    x = np.asarray(x, dtype=np.float64)
    result = np.full(x.shape, values.get('offset', 0.0))
    if background.kind == 'linear':
        result = result + values['slope'] * _axis(x, log_x)
    if 'scale' in values:
        with np.errstate(over='ignore'):
            result = result + values['scale'] * 10 ** (-values['exponent'] * _axis(x, True))
    return result


# ══════════════════════════════════════════════
# 三、数据和初值
# ══════════════════════════════════════════════
def _fit_inputs(values, x, base, log_x: bool) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """整理成 ``(有效行, 拟合用的横轴, 数值, 给定的基线)``，按横轴从小到大排。"""
    y, x = np.asarray(values), np.asarray(x)
    if np.iscomplexobj(y) or np.iscomplexobj(x):
        raise PlotlibTypeError('fit.complex')
    y, x = y.astype(np.float64), x.astype(np.float64)
    if y.ndim == 2 and y.shape[1] == 1:
        y = y[:, 0]
    if y.ndim != 1 or x.shape != y.shape:
        raise PlotlibValueError('fit.data_shape', values=y.shape, x=x.shape)
    base = np.zeros(y.shape) if base is None else np.asarray(base, dtype=np.float64)
    if base.shape != y.shape:
        raise PlotlibValueError('fit.base_shape', values=y.shape, base=base.shape)
    axis = _axis(x, log_x)
    rows = np.flatnonzero(np.isfinite(axis) & np.isfinite(y) & np.isfinite(base))
    rows = rows[np.argsort(axis[rows], kind='stable')]
    return rows, axis[rows], y[rows], base[rows]


def _weights(y: np.ndarray, weights: str) -> np.ndarray:
    """各点残差乘的系数。"""
    if not isinstance(weights, str) or weights not in _WEIGHTS:
        raise PlotlibValueError('fit.weights', value=weights, choices=list(_WEIGHTS))
    if weights == 'equal':
        return np.ones(y.size)
    size = np.abs(y)
    floor = 1e-6 * float(size.max(initial=0.0)) or 1.0          # 接近零的点不能独占权重
    if weights == 'relative' and (y > 0).any() and (y < 0).any():
        # 正负都有时，数值在零附近只剩噪声，相对误差没有意义：以符号少的那一边的大小作噪声，小于它三倍的都按三倍算
        few = y[y < 0] if np.count_nonzero(y < 0) <= np.count_nonzero(y > 0) else y[y > 0]
        floor = max(floor, 3 * float(np.sqrt(np.mean(np.square(few)))))
    return 1 / (np.maximum(size, floor) if weights == 'relative' else np.sqrt(np.maximum(size, max(floor, 1.0))))


def start_peaks(values, *, x, at: Sequence[float], shape: str = 'gaussian', background: str | None = None,
                base=None, log_x: bool = False, weights: str = 'equal', widths: Sequence[float] | None = None,
                downward: Sequence[bool] | None = None) -> tuple[tuple[PeakModel, ...], Background | None]:
    """
    由峰的位置估计拟合的初值。

    宽度从曲线量出，或由 *widths* 给；高度和背景在宽度定下后一起解一次线性最小二乘，所以重叠的峰也能分到合理的高度。

    Parameters
    ----------
    values, x : array_like
        一条曲线，长度相同；无效行会跳过。
    at : sequence of float
        各峰的 x。
    shape : str, default: 'gaussian'
        峰形，见 `peak_shapes`。
    background : str, optional
        一起拟合的背景种类，见 `Background`；省略时没有。
    base : array_like, optional
        已经定好的基线，长度同 *x*，拟合时先减掉。
    log_x : bool, default: False
        峰形是否建在 log10(x) 上。
    weights : {'equal', 'relative', 'counts'}, default: 'equal'
        同 `fit_peaks`。
    widths : sequence of float, optional
        各峰半高宽的估计，和 *at* 一一对应；NaN 的由曲线量。对数横轴时以数量级为单位。
    downward : sequence of bool, optional
        各峰是否向下，省略时都向上。

    Returns
    -------
    peaks : tuple of PeakModel
        和 *at* 一一对应。
    background : Background or None
        背景的初值。

    Raises
    ------
    ValueError
        没有峰；有效点不到 3 个；*widths*、*downward* 和 *at* 个数不同；峰形、背景、权重不认识，或峰形不能用在这种横轴。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib.operators import start_peaks
    >>> x = np.linspace(0, 10, 201)
    >>> y = 3 * np.exp(-(x - 4) ** 2) + 1
    >>> (peak,), base = start_peaks(y, x=x, at=[4], background='constant')
    >>> round(peak.values['height']), round(base.values['offset'])
    (3, 1)
    """
    if shape not in _SHAPES:
        raise PlotlibValueError('fit.shape', value=shape, choices=list(_SHAPES))
    if _SHAPES[shape][0].log_x and not log_x:
        raise PlotlibValueError('fit.shape_log', shape=shape)
    if background is not None and background not in _BACKGROUNDS:
        raise PlotlibValueError('fit.background', value=background, choices=list(_BACKGROUNDS))
    places = [float(place) for place in at]
    if not places:
        raise PlotlibValueError('fit.no_peaks')
    for name, given in (('widths', widths), ('downward', downward)):
        if given is not None and len(given) != len(places):
            raise PlotlibValueError('fit.count', name=name, count=len(places), given=len(given))
    _, axis, y, base_values = _fit_inputs(values, x, base, log_x)
    if axis.size < 3:
        raise PlotlibValueError('fit.few_points', points=axis.size, parameters=2)
    if log_x and min(places) <= 0:
        raise PlotlibValueError('fit.position_log', value=min(places))
    centers = [math.log10(place) if log_x else place for place in places]
    signs = [-1.0 if down else 1.0 for down in (downward if downward is not None else [False] * len(places))]
    known = [math.nan] * len(places) if widths is None else [float(width) for width in widths]
    lifted, scale = y - base_values, _weights(y, weights)
    wide = [width if math.isfinite(width) and width > 0 else _curve_width(axis, sign * lifted, center, centers)
            for width, center, sign in zip(known, centers, signs)]
    models = [_first_values(shape, place, width) for place, width in zip(places, wide)]
    columns = [sign * _unit_curve(axis - center, shape, model.values) for sign, center, model in zip(signs, centers, models)]
    heights, found = _first_heights(axis, lifted, scale, columns, background, log_x)
    least = 1e-3 * float(np.ptp(lifted)) or 1.0                 # 高度为 0 时宽度就不起作用了，留一点让拟合能动
    return tuple(replace(model, values={**model.values, 'height': sign * max(float(height), least)})
                 for model, sign, height in zip(models, signs, heights)), found


def _curve_width(axis: np.ndarray, y: np.ndarray, center: float, centers: Sequence[float]) -> float:
    """
    从曲线量半高宽：两侧各走到半高，取较窄一侧的两倍；邻峰或背景太高、两侧都到不了时，取邻峰距离的一半。
    """
    top = int(np.argmin(np.abs(axis - center)))
    others = [other for other in centers if other != center]
    span = float(axis[-1] - axis[0])
    nearest = min((abs(other - center) for other in others), default=span)
    sides = []
    for step in (-1, 1):
        below = np.flatnonzero(y[top::step] <= y[top] / 2)
        if below.size and below[0]:
            sides.append(abs(float(axis[top + step * int(below[0])]) - center))
    halves = [half for half in sides if half < nearest]
    if halves:
        width = 2 * min(halves)
    else:
        width = nearest / 2 if others else span / 6
    step = span / max(axis.size - 1, 1)
    return float(np.clip(width, 2 * step, span))


def _first_values(shape: str, place: float, width: float) -> PeakModel:
    """按宽度给出各参数的初值，高度先写 1。"""
    values = {'position': place, 'height': 1.0}
    for name in _SHAPES[shape][0].parameters:
        values[name] = {'width': width, 'mix': 0.5, 'skew': 0.0, 'beta': 0.9,
                        'alpha': float(np.clip(1.144 / width, 0.4, 0.95))}[name]
    return PeakModel(shape, values)


def _first_heights(axis: np.ndarray, y: np.ndarray, scale: np.ndarray, columns: list[np.ndarray], background: str | None,
                   log_x: bool) -> tuple[np.ndarray, Background | None]:
    """宽度定下后，高度（不为负）和背景一起解线性最小二乘；幂律的指数在几个值里挑残差最小的。"""
    from scipy.optimize import lsq_linear

    def solved(extra: list[np.ndarray], lower: list[float]) -> tuple[np.ndarray, float]:
        table = np.column_stack([*columns, *extra]) * scale[:, None]
        size = np.linalg.norm(table, axis=0)
        size[size == 0] = 1.0
        result = lsq_linear(table / size, y * scale, bounds=([0.0] * len(columns) + lower, np.inf))
        return result.x / size, float(result.cost)

    ones, count = np.ones(axis.size), len(columns)
    if background is None:
        return solved([], [])[0], None
    if background in ('constant', 'linear'):
        middle = float(axis[axis.size // 2])                    # 横轴离零点很远时，常数和斜率要绕中点才分得开
        extra = [ones] if background == 'constant' else [ones, axis - middle]
        found, _ = solved(extra, [-np.inf] * len(extra))
        if background == 'linear':
            found[count] -= found[count + 1] * middle
        return found[:count], Background(background, dict(zip(_BACKGROUNDS[background], map(float, found[count:]))))
    logs = axis if log_x else _axis(axis, True)
    if not np.isfinite(logs).all():
        raise PlotlibValueError('fit.power_x')
    best: tuple[np.ndarray, float, float] | None = None
    for exponent in (0.1, 0.2, 0.35, 0.5, 0.7, 0.85, 1.0, 1.25, 1.6, 2.0):
        with np.errstate(over='ignore', under='ignore'):
            power = 10 ** (-exponent * (logs - logs[0]))
        extra = [power] if background == 'power' else [power, ones]
        found, cost = solved(extra, [0.0] * len(extra))
        if best is None or cost < best[1]:
            best = found, cost, exponent
    assert best is not None
    found, _, exponent = best
    least = 1e-6 * float(np.abs(y).max(initial=0.0)) or 1e-6
    values = {'scale': max(float(found[count]), least) * 10 ** (exponent * float(logs[0])), 'exponent': exponent}
    if background == 'power_constant':
        values['offset'] = float(found[count + 1])
    return found[:count], Background(background, values)


# ══════════════════════════════════════════════
# 四、拟合
# ══════════════════════════════════════════════
@dataclass(frozen=True)
class PeakFit:
    """
    一条曲线的拟合结果，由 `fit_peaks` 给出。

    Attributes
    ----------
    peaks : tuple of PeakModel
        拟合后的各峰，次序和 `fit_peaks` 的 *peaks* 相同。
    errors : tuple of dict
        各峰参数和 `peak_features` 各量的标准误差。固定的参数为 0；停在取值边界上的、数据定不出来的为 NaN。
        形状参数停在边界上时（如 *mix* 为 0，即纯高斯），面积等换算量的误差把它当作已知的定值。
    background : Background or None
        拟合后的背景。
    background_errors : dict of str to float
        背景参数的标准误差。
    curve : numpy.ndarray
        拟合曲线（峰、背景、给定基线之和），长度同输入；没有参加拟合的行为 NaN。
    r_squared : float
        决定系数，按权重计算；1 是完全吻合。
    rmse : float
        残差的均方根，单位同数据，不加权。
    points : int
        参加拟合的点数。
    parameters : int
        待定参数的个数。
    converged : bool
        是否收敛；为 False 时结果只能参考。
    bounded : tuple of (int, str)
        达到约束边界的参数，以 ``(峰索引, 参数名)`` 表示。峰索引从 0 开始，-1 表示背景。
        建议结合残差检查峰数、峰形及初始参数。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib.operators import fit_peaks, start_peaks
    >>> x = np.linspace(0, 10, 401)
    >>> y = 1 + np.exp(-0.5 * ((x - 4) / 0.6) ** 2)
    >>> initial, base = start_peaks(y, x=x, at=[4], background='constant')
    >>> fit = fit_peaks(y, x=x, peaks=initial, background=base)
    >>> fit.converged, round(float(fit.peaks[0].values['position']), 3)
    (True, 4.0)
    """

    peaks: tuple[PeakModel, ...]
    errors: tuple[dict[str, float], ...]
    background: Background | None
    background_errors: dict[str, float]
    curve: np.ndarray
    r_squared: float
    rmse: float
    points: int
    parameters: int
    converged: bool
    bounded: tuple[tuple[int, str], ...]


@dataclass(frozen=True)
class _Slot:
    """参数向量里的一个待定参数：属于第几个峰（背景为 -1）、名字、初值、范围，以及拟合时以多大为一个单位。"""

    owner: int
    name: str
    start: float
    low: float
    high: float
    unit: float

    def edge(self, value: float) -> float | None:
        """*value* 可能停在哪个边界上：离得不到取值范围的万分之一；高度的边界只算零。都不靠近时为 None。"""
        if self.name == 'height':
            return 0.0 if 0 in (self.low, self.high) and abs(value) <= 1e-4 * max(abs(self.low), abs(self.high)) else None
        size, end = self.high - self.low, min((self.low, self.high), key=lambda end: abs(end - value))
        return end if math.isfinite(size) and abs(end - value) <= 1e-4 * size else None


class _Problem:
    """
    把峰和背景排成参数向量，算残差和导数。

    位置用拟合的横轴（对数横轴时是 log10），从横轴中点量起，横轴离零点很远（如时间戳）时才不丢精度；直线背景的常数同样
    换成中点处的值，除非常数或斜率固定。幂律背景的系数换成横轴起点处的值再取对数，免得和指数分不开。
    改一个峰的参数只影响这个峰的曲线，所以导数逐个峰算，不用反复算整条曲线。
    """

    def __init__(self, axis: np.ndarray, y: np.ndarray, scale: np.ndarray, peaks: Sequence[PeakModel],
                 background: Background | None, log_x: bool):
        self.middle = float(axis[axis.size // 2])
        self.axis, self.y, self.scale = axis - self.middle, y, scale
        self.peaks, self.background, self.log_x = peaks, background, log_x
        self.turn = 0.0 if background is None or background.fixed & {'offset', 'slope'} else self.middle
        self.logs = axis if log_x else _axis(axis, True)
        self.origin = float(self.logs[0]) if self.logs.size else 0.0
        self.base = [self._inner(peak) for peak in peaks]
        self.floor = self._inner_background()
        self.slots = [*self._peak_slots(), *self._background_slots()]

    def _inner(self, peak: PeakModel) -> dict[str, float]:
        place = peak.values['position']
        return {**peak.values, 'position': (math.log10(place) if self.log_x else place) - self.middle}

    def _inner_background(self) -> dict[str, float]:
        if self.background is None:
            return {}
        values = dict(self.background.values)
        if 'scale' in values:
            if values['scale'] <= 0:
                raise PlotlibValueError('fit.power_scale', value=values['scale'])
            values['scale'] = math.log(values['scale']) - values['exponent'] * self.origin * _LN10
        if 'slope' in values:
            values['offset'] += values['slope'] * self.turn
        return values

    def _peak_slots(self) -> list[_Slot]:
        span = float(self.axis[-1] - self.axis[0])
        step = span / max(self.axis.size - 1, 1)
        largest = 20 * float(np.ptp(self.y)) or 1.0
        slots = []
        for owner, (peak, values) in enumerate(zip(self.peaks, self.base)):
            limits = _SHAPES[peak.shape][0].limits
            own = _full_width(peak.shape, values)
            ranges = {'position': (max(values['position'] - own, self.axis[0]), min(values['position'] + own, self.axis[-1])),
                      'height': (0.0 if values['height'] > 0 else -largest, 0.0 if values['height'] < 0 else largest),
                      'width': (min(step, own / 2), max(2 * span, 2 * own)), **limits}
            units = {'position': own, 'width': own, 'height': largest / 20}
            for name, value in values.items():
                if name not in peak.fixed:
                    low, high = map(float, ranges[name])
                    if name == 'position' and not low < value < high:       # 人工放在数据范围外或边上的峰
                        low, high = value - own, value + own
                    slots.append(_Slot(owner, name, value, low, high, units.get(name, 1.0)))
        return slots

    def _background_slots(self) -> list[_Slot]:
        if self.background is None:
            return []
        size = max(float(np.abs(self.y).max()), 1e-300)
        ranges = {'exponent': _EXPONENTS, 'scale': (math.log(size) - 30, math.log(size) + 3)}      # 横轴起点处的值，取过对数
        if self.background.kind == 'power_constant':
            # 常数不能为负：负的常数会和幂律、峰的长尾互相抵消，拆出很大又没有意义的峰
            ranges['offset'] = (0.0, 20 * size)
        limits = {name: ranges.get(name, (-math.inf, math.inf)) for name in self.floor}
        units = {'offset': size, 'slope': size / (float(self.axis[-1] - self.axis[0]) or 1.0)}
        return [_Slot(-1, name, min(max(value, limits[name][0]), limits[name][1]), *limits[name], units.get(name, 1.0))
                for name, value in self.floor.items() if name not in self.background.fixed]

    def unpacked(self, vector: np.ndarray) -> tuple[list[dict[str, float]], dict[str, float]]:
        """参数向量 → 各峰和背景的参数。"""
        peaks, floor = [dict(values) for values in self.base], dict(self.floor)
        for slot, value in zip(self.slots, vector):
            (floor if slot.owner < 0 else peaks[slot.owner])[slot.name] = float(value)
        return peaks, floor

    def peak(self, owner: int, values: Mapping[str, float]) -> np.ndarray:
        return values['height'] * _unit_curve(self.axis - values['position'], self.peaks[owner].shape, values)

    def floor_curve(self, values: Mapping[str, float]) -> np.ndarray:
        result = np.full(self.axis.size, values.get('offset', 0.0))
        if 'slope' in values:
            result = result + values['slope'] * (self.axis + (self.middle - self.turn))
        if 'scale' in values:
            result = result + np.exp(np.clip(values['scale'] - values['exponent'] * (self.logs - self.origin) * _LN10,
                                             -700, 700))
        return result

    def model(self, vector: np.ndarray) -> np.ndarray:
        """整条拟合曲线，不含给定的基线。"""
        peaks, floor = self.unpacked(vector)
        return sum((self.peak(owner, values) for owner, values in enumerate(peaks)), self.floor_curve(floor))

    def residual(self, vector: np.ndarray) -> np.ndarray:
        return (self.model(vector) - self.y) * self.scale

    def settled(self, vector: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """
        把停在边界上的参数放到边界上，返回 ``(新的参数, 哪些在边界上)``。

        求解器只会逼近边界。离边界近还不算数，要放上去以后残差几乎不变（不到 0.1 个标准误差）：很窄的峰、很小的常数
        虽然离边界近，放上去结果就错了。
        """
        found, edge = vector.copy(), np.zeros(vector.size, dtype=bool)
        cost = float(np.sum(np.square(self.residual(found))))
        allowed = max(0.01 * cost / max(self.y.size - vector.size, 1), 1e-14 * float(np.sum(np.square(self.y * self.scale))))
        for index, slot in enumerate(self.slots):
            end = slot.edge(found[index])
            if end is None:
                continue
            tried = found.copy()
            tried[index] = end
            if float(np.sum(np.square(self.residual(tried)))) <= cost + allowed:
                found, edge[index] = tried, True
        return found, edge

    def jacobian(self, vector: np.ndarray) -> np.ndarray:
        """残差对各参数的导数：高度和线性背景用解析式，其余用中心差分。"""
        peaks, floor = self.unpacked(vector)
        table = np.empty((self.axis.size, len(self.slots)))
        for column, (slot, value) in enumerate(zip(self.slots, vector)):
            own = floor if slot.owner < 0 else peaks[slot.owner]
            def curve(values: Mapping[str, float]) -> np.ndarray:
                return self.floor_curve(values) if slot.owner < 0 else self.peak(slot.owner, values)
            if slot.name == 'height':
                table[:, column] = curve({**own, 'height': 1.0})
                continue
            size = (own['width'] if slot.name in ('position', 'width') and 'width' in own else
                    slot.unit if slot.name in ('offset', 'slope') else max(abs(value), 0.1))
            step = 1e-5 * size
            above, below = min(value + step, slot.high), max(value - step, slot.low)
            table[:, column] = (curve({**own, slot.name: above}) - curve({**own, slot.name: below})) / (above - below)
        return table * self.scale[:, None]

    def finished(self, vector: np.ndarray) -> tuple[tuple[PeakModel, ...], Background | None]:
        """参数向量 → 对外的峰和背景。"""
        peaks, floor = self.unpacked(vector)
        return tuple(self.finished_peak(owner, values) for owner, values in enumerate(peaks)), self.finished_floor(floor)

    def finished_peak(self, owner: int, values: Mapping[str, float]) -> PeakModel:
        """一个峰的内部参数 → 对外的峰。"""
        if 'position' in self.peaks[owner].fixed:               # 平移来回一次会差最后一位，固定的照原样
            place = self.peaks[owner].values['position']
        else:
            place = values['position'] + self.middle
            place = 10 ** place if self.log_x else place
        return replace(self.peaks[owner], values={**values, 'position': place})

    def finished_floor(self, floor: dict[str, float]) -> Background | None:
        """背景的内部参数 → 对外的背景。"""
        if self.background is None:
            return None
        if 'scale' in floor:
            floor['scale'] = math.exp(min(floor['scale'] + floor['exponent'] * self.origin * _LN10, 700))
        if 'slope' in floor:
            floor['offset'] -= floor['slope'] * self.turn
        return replace(self.background, values=floor)


def fit_peaks(values, *, x, peaks: Sequence[PeakModel], background: Background | None = None, base=None,
              log_x: bool = False, weights: str = 'equal', max_steps: int = 200,
              stopped: Callable[[], bool] | None = None) -> PeakFit:
    """
    使用带约束的最小二乘法联合拟合一条曲线的峰和背景。

    峰位相对初值最多移动一个半高宽。除非初始高度为 0，否则拟合保留峰的方向。
    可用 `start_peaks` 估算初值。若峰位偏差过大，应先校正初值再拟合。

    Parameters
    ----------
    values, x : array_like
        一条曲线，长度相同，次序不限；NaN 和对数横轴上不是正数的行不参加。
    peaks : sequence of PeakModel
        各峰的初值，可以混用不同峰形。
    background : Background, optional
        一起拟合的背景。
    base : array_like, optional
        已经定好的基线，长度同 *x*，先减掉再拟合。
    log_x : bool, default: False
        峰形是否建在 log10(x) 上。
    weights : {'equal', 'relative', 'counts'}, default: 'equal'
        各点的权重。``'equal'`` 一视同仁；``'relative'`` 按相对误差，数据跨几个数量级时小的部分也能拟合好，
        不适合在零上下起伏的数据；
        ``'counts'`` 按计数的平方根，用于 X 射线等计数型数据。
    max_steps : int, default: 200
        最多迭代多少步。
    stopped : callable, optional
        每步之后调用一次，返回 True 就停在当前结果，``converged`` 为 False。用于在界面上中断很慢的拟合。

    Returns
    -------
    PeakFit
        拟合结果和标准误差。

    Raises
    ------
    ValueError
        没有峰；有效点数不多于待定参数；数据太大（点数乘参数超过四千万，先缩小范围或减少峰）；
        数据、基线长度不一致；权重不认识；峰形或幂律背景不能用在这种横轴。
    TypeError
        数据是复数；*peaks* 里不是 `PeakModel`。

    Notes
    -----
    标准误差由残差估计，只反映噪声，前提是峰形选对了。残差明显成波浪形时，说明峰形或峰的个数不对，误差偏小。

    Examples
    --------
    两个重叠的峰，第二个没有自己的峰顶：

    >>> import numpy as np
    >>> from plotlib.operators import fit_peaks, start_peaks
    >>> x = np.linspace(0, 10, 401)
    >>> y = 5 * np.exp(-(x - 4) ** 2 / 0.72) + 2 * np.exp(-(x - 5.2) ** 2 / 0.72) + 1
    >>> start, base = start_peaks(y, x=x, at=[4, 5.3], background='constant')
    >>> result = fit_peaks(y, x=x, peaks=start, background=base)
    >>> [round(peak.values['position'], 3) for peak in result.peaks], round(result.r_squared, 6)
    ([4.0, 5.2], 1.0)
    """
    from scipy.optimize import least_squares
    peaks = tuple(peaks)
    if not peaks:
        raise PlotlibValueError('fit.no_peaks')
    for peak in peaks:
        if not isinstance(peak, PeakModel):
            raise PlotlibTypeError('fit.peak_type', type=type(peak).__name__)
        _checked_model(peak, log_x)
    rows, axis, y, base_values = _fit_inputs(values, x, base, log_x)
    if background is not None and 'scale' in background.values and not log_x and axis.size and axis[0] <= 0:
        raise PlotlibValueError('fit.power_x')
    if axis.size < 3 or axis[0] == axis[-1]:
        raise PlotlibValueError('fit.few_points', points=axis.size, parameters=2)
    scale = _weights(y, weights)
    size = float(np.max(np.abs((y - base_values) * scale))) or 1.0      # 归一化，免得数值太小时提前停下
    problem = _Problem(axis, y - base_values, scale / size, peaks, background, log_x)
    slots = problem.slots
    if axis.size <= len(slots):
        raise PlotlibValueError('fit.few_points', points=axis.size, parameters=len(slots))
    if axis.size * len(slots) > _LARGEST:
        raise PlotlibValueError('fit.too_large', points=axis.size, parameters=len(slots))
    low, high = (np.array([getattr(slot, name) for slot in slots]) for name in ('low', 'high'))
    vector = np.array([slot.start for slot in slots])
    converged = True
    if slots:
        inside = np.where(np.isfinite(high - low), 1e-6 * (high - low), 0.0)        # 初值不能正好在边界上

        def after(intermediate_result) -> None:
            if stopped is not None and stopped():
                raise StopIteration

        # 每个参数都从初值量起、以自己的单位计，停下来的判据才对大小悬殊的参数一视同仁
        start, unit = np.clip(vector, low + inside, high - inside), np.array([slot.unit for slot in slots])
        slope: Any = lambda moved: problem.jacobian(start + moved * unit) * unit       # SciPy 的类型说明里漏了可以是函数
        result = least_squares(lambda moved: problem.residual(start + moved * unit), np.zeros(vector.size), slope,
                               bounds=((low - start) / unit, (high - start) / unit), x_scale='jac', max_nfev=max_steps,
                               ftol=1e-6, xtol=1e-6, gtol=1e-8, callback=after)
        vector, converged = np.clip(start + result.x * unit, low, high), bool(result.status > 0)
    vector, edge = problem.settled(vector)
    models, floor = problem.finished(vector)
    curve = np.full(np.shape(np.asarray(values).reshape(-1)), np.nan)
    fitted = problem.model(vector)
    curve[rows] = fitted + base_values
    residual = y - base_values - fitted
    covariance = _covariance(problem, vector, edge, axis.size)
    errors, floor_errors = _errors(problem, vector, covariance, edge)
    middle = float(np.average(y - base_values, weights=scale ** 2))
    total = float(np.sum(np.square((y - base_values - middle) * scale)))
    r_squared = 1 - float(np.sum(np.square(residual * scale))) / total if total > 0 else math.nan
    return PeakFit(peaks=models, errors=errors, background=floor, background_errors=floor_errors, curve=curve,
                   r_squared=r_squared, rmse=float(np.sqrt(np.mean(np.square(residual)))), points=int(axis.size),
                   parameters=len(slots), converged=converged,
                   bounded=tuple((slot.owner, slot.name) for slot, own in zip(slots, edge) if own))


def _covariance(problem: _Problem, vector: np.ndarray, edge: np.ndarray, points: int) -> np.ndarray:
    """待定参数的协方差；停在边界上的和数据定不出来的为 NaN。"""
    count = vector.size
    result = np.full((count, count), np.nan)
    free = np.flatnonzero(~edge)
    if not free.size:
        return result
    table = problem.jacobian(vector)[:, free]
    size = np.linalg.norm(table, axis=0)
    alive = size > 0
    free, table, size = free[alive], table[:, alive] / size[alive], size[alive]
    if not free.size:
        return result
    _, singular, axes = np.linalg.svd(table, full_matrices=False)
    variance = float(np.sum(np.square(problem.residual(vector)))) / (points - count)
    if singular[-1] <= 1e-9 * singular[0]:
        return result
    inverse = (axes.T / singular ** 2) @ axes
    result[np.ix_(free, free)] = inverse * variance / np.outer(size, size)
    return result


def _errors(problem: _Problem, vector: np.ndarray, covariance: np.ndarray, edge: np.ndarray
            ) -> tuple[tuple[dict[str, float], ...], dict[str, float]]:
    """各峰参数、换算量和背景参数的标准误差，由协方差按一阶展开传递；停在边界上的形状参数对换算量当定值。"""
    def outputs(part: np.ndarray, owner: int) -> dict[str, float]:
        values = {**(problem.floor if owner < 0 else problem.base[owner]),
                  **{problem.slots[index].name: float(value) for index, value in zip(own, part)}}
        if owner < 0:
            floor = problem.finished_floor(values)
            return dict(floor.values) if floor is not None else {}
        model = problem.finished_peak(owner, values)
        return {**peak_features(model), **model.values}

    found = []
    for owner in (*range(len(problem.peaks)), -1):
        own = np.array([index for index, slot in enumerate(problem.slots) if slot.owner == owner], dtype=np.int64)
        center = outputs(vector[own], owner)
        table = np.zeros((len(center), own.size))
        for column, index in enumerate(own):
            slot = problem.slots[index]
            step = 1e-6 * max(abs(vector[index]), 1e-3 * min(slot.high - slot.low, 1e6))
            ends = []
            for value in (min(vector[index] + step, slot.high), max(vector[index] - step, slot.low)):
                part = vector[own].copy()
                part[column] = value
                ends.append((value, outputs(part, owner)))
            (above, upper), (below, lower) = ends
            table[:, column] = [(upper[name] - lower[name]) / (above - below) if above > below else np.nan for name in center]
        shared = covariance[np.ix_(own, own)]
        shaped = _SHAPES[problem.peaks[owner].shape][0].limits if owner >= 0 else {}
        held = {problem.slots[index].name: column for column, index in enumerate(own)
                if edge[index] and problem.slots[index].name in shaped}
        row = {}
        for name, slope in zip(center, table):
            if name not in held:
                slope[list(held.values())] = 0
            used = np.flatnonzero(slope != 0)                   # 和这个量无关的参数定不出来也不影响它
            row[name] = float(np.sqrt(max(slope[used] @ shared[np.ix_(used, used)] @ slope[used], 0))) if used.size else 0.0
        found.append(row)
    return tuple(found[:-1]), found[-1]
