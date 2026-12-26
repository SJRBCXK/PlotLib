"""寻峰：找出各列的峰，测量峰高、半高宽和面积。

分成两步，中间可以由人修改：

- `peaks` 找峰的位置，按噪声判断一处起伏是不是峰；
- `peak_table` 在给定的位置测量，位置和左右边界都可以手动给。

没有自己峰顶的肩峰由 `shoulders` 另找，要靠 `~plotlib.operators.peak_fitting` 拟合才能分开测量。

`peak_details` 给出判定过程，供界面标在曲线上。登记的计算 ``peaks`` 每个峰给出行号、x、y 三列，
和 ``onset`` 一样可以用 `~plotlib.points` 读回；登记的计算 ``peak_table`` 给出测量结果。
"""
import math
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from functools import cached_property

import numpy as np

from ..dataset import _is_index
from ..errors import PlotlibTypeError, PlotlibValueError
from .core import (_as_table, _as_x, _checked_span, _is_finite, _is_real_number, _nearest_row, _strictly_monotonic,
                   _uniform_grid)

PEAK_PARTS = ('index', 'x', 'height', 'width', 'area', 'left', 'right')      # `peak_table` 每个峰的各项

_DIRECTIONS = ('up', 'down')
_BASELINES = ('feet', 'zero')
_FEW_POINTS = 30            # 有效点再少，噪声和峰分不开，只按高度判断
_MARGIN = 1.1               # 自动阈值比理论值再高一成，抵消噪声估计自身的误差
_SCALE_STEP = 1.5           # 相邻两级平滑宽度的比
_QUARTILE = 0.31864         # 标准正态绝对值的下四分位数
_CORRELATION = np.linspace(0, 12, 121)       # 噪声相关长度的候选（高斯核宽，点数）
_REACH = 2.2                # 从峰顶向两边各找多少倍半高宽，作为两脚的范围
_CLEAR = 10                 # 量宽度时，高度是噪声的这么多倍才可信：峰顶是挑出来的最高点，两脚是最低点，都偏向一边
_WEAK = 0.75                # 显著性到阈值的这个比例，算「可能是峰」；再低就全是噪声


@dataclass(frozen=True)
class PeakDetails:
    """
    单列信号的寻峰诊断结果，包含判定所用的网格、候选峰和测量表。

    Attributes
    ----------
    x, y : numpy.ndarray
        实际判定用的 x 和信号：去掉了无效行，x 不等距时已插值到等距网格。
    noise : numpy.ndarray
        各点附近的噪声标准差，和 *x* 一样长。有效点不到 30 个时不估计，只计读数的一格。
    peaks : numpy.ndarray
        找到的峰的 x，按行序；取自真实数据点，和 `peaks` 的结果相同。按窗口找时每个窗口一个，没有的为 NaN。
    prominence : numpy.ndarray
        各峰的突出度：峰顶比两侧较高的那个谷底高出多少，和 *peaks* 一一对应。
    weak : numpy.ndarray
        没有选中、但接近阈值的位置的 x，可以人工确认后补上：显著性在阈值的四分之三以上，或高度不够，或排名靠后，
        或不在窗口里。高度不到最小高度四分之一的不算。
    table : numpy.ndarray
        各峰的测量结果，每个峰一行，各列见 `peak_table`。
    baselines : numpy.ndarray
        各峰的基线，每个峰一行 ``(左 x, 左 y, 右 x, 右 y)``，两点连线就是基线。相连的峰在同一条直线上。
    parents : numpy.ndarray
        窄峰所在的宽峰索引，从 0 开始。没有对应宽峰时为 -1。宽峰的积分结果已扣除窄峰面积。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib.operators import peak_details
    >>> x = np.linspace(0, 10, 401)
    >>> detail = peak_details(np.exp(-0.5 * ((x - 4) / 0.6) ** 2), x=x)
    >>> detail.peaks.tolist(), detail.table.shape
    ([4.0], (1, 7))
    """

    x: np.ndarray
    y: np.ndarray
    noise: np.ndarray
    peaks: np.ndarray
    prominence: np.ndarray
    weak: np.ndarray
    table: np.ndarray
    baselines: np.ndarray
    parents: np.ndarray


def peaks(values, *, x, direction: str = 'up', height: float = 1.0, h: float | None = None,
          count: int | np.integer | None = None,
          windows: Iterable[Sequence[float | None]] | None = None) -> np.ndarray:
    """
    逐列找峰，返回各峰的 X 坐标。

    一处起伏要同时满足两条才算峰：明显高过噪声（*h*），占全幅的比例够大（*height*）。噪声由数据自己估计，
    各处可以不同，所以计数型的数据（强度越大起伏越大）也适用；仪器已经平滑过的数据按相关长度修正。

    先检查原信号，再逐步增加高斯平滑宽度，以兼顾窄峰和受噪声干扰的宽峰。孤立的单点尖刺按异常值处理。
    返回的峰位对应有效采样点。若需要采样点之间的峰顶估计，使用 `peak_table` 的 ``x`` 列。

    无独立极大值的肩峰可用 `shoulders` 检查。采样过疏时可能漏掉密集峰；
    信号经过强平滑或存在缓慢漂移时，建议结合原始曲线复核结果，必要时提高 *height*。

    Parameters
    ----------
    values : array_like
        二维数组（行 × 列），只收实数；一维数组当一列。
    x : array_like or 'index'
        一维实数数组，长度等于行数；有限值要严格单调。写 ``'index'`` 时用零基行序号。
        不等距时先线性插值到等距网格（见 `~plotlib.operators.uniform_grid`）再找，位置换回最近的真实数据点。
    direction : {'up', 'down'}, default: 'up'
        找向上的峰，或向下的谷。
    height : float, default: 1.0
        最小突出度，占这一列全幅（最大减最小）的百分比，0 到 100 之间；0 是不限。
        突出度是峰顶比两侧较高的那个谷底高出多少，和基线高低无关。
    h : float, optional
        突出度至少是噪声的几倍。不给时自动取：平滑宽度为 s 个点时是 ``2.2 √(2 ln(n / s))``，
        2000 个点不平滑时约 8.6。纯噪声从谷到峰的起伏就有约 8 倍标准差，所以比常用的 3、5 倍大。
    count : int, optional
        最多留几个，留突出度最大的，仍按行序排列。不能和 *windows* 一起用。
    windows : iterable of (float or None, float or None), optional
        按窗口找：``(下限, 上限)`` 是 x 的范围，两端都包含，None 是不限。每个窗口取突出度最大的一个峰，
        结果第 k 行总是第 k 个窗口，没有时为 NaN，所以不同样品的同一个峰能对上。

    Returns
    -------
    numpy.ndarray
        形状 ``(峰数, 列数)``，按行序；各列峰数不同时用 NaN 补齐，都没有峰时 0 行。一维输入得一维数组。

    Raises
    ------
    ValueError
        *direction* 不认识；*height* 不在 0 到 100 之间；*h* 不是正的有限数；*count* 小于 1，或和 *windows* 一起给；
        *windows* 为空或下限大于上限；*x* 长度不对或不单调；*values* 不是一维或二维。
    TypeError
        参数类型不对；*values* 或 *x* 是复数。

    See Also
    --------
    peak_table : 测量峰高、半高宽和面积。
    peak_details : 判定过程和基线，用来检查结果。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib.operators import peaks
    >>> x = np.linspace(0, 100, 2001)
    >>> y = np.exp(-(x - 30) ** 2 / 4) + 0.4 * np.exp(-(x - 70) ** 2 / 18) + 0.005 * x     # 两个峰，带斜坡
    >>> y = y + 0.1 * np.random.default_rng(0).standard_normal(x.size)
    >>> peaks(y, x=x).round(0).tolist()
    [30.0, 70.0]
    >>> peaks(y, x=x, windows=[(60, 80), (0, 20)]).round(0).tolist()       # 每个窗口一行
    [70.0, nan]
    """
    settings = _peak_settings(direction=direction, height=height, h=h, count=count, windows=windows)
    data, flat, x = _peak_inputs(values, x, 'peaks')
    found = [_Column(data[:, column], x, settings) for column in range(data.shape[1])]
    result = _stacked([column.positions()[:, None] for column in found], 1)
    return result[:, 0] if flat else result


def peak_table(values, *, x, at: Iterable[float] | None = None,
               bounds: Iterable[Sequence[float] | None] | None = None, baseline: str = 'feet', direction: str = 'up',
               height: float = 1.0, h: float | None = None, count: int | np.integer | None = None,
               windows: Iterable[Sequence[float | None]] | None = None) -> np.ndarray:
    """
    测量各峰的位置、高度、半高宽和面积。

    默认先按 `peaks` 找峰再测量；给了 *at* 就直接在这些位置测量，不再找。

    基线是峰两侧脚下的连线：从峰顶向两边各 2.2 倍半高宽的范围内，取从下方托住曲线的那条切线，端点用附近几点的平均。
    挨在一起的峰共用一条基线，在谷底竖直分开。范围有限，所以弯曲的背景上也只扣掉峰附近的一段。
    *count* 和 *windows* 仅筛选输出。所有达到阈值的相邻峰均参与划分积分区间，单独选取某个峰不会改变其测量值。

    Parameters
    ----------
    values, x, direction, height, h, count, windows
        同 `peaks`。
    at : iterable of float, optional
        峰的 x，如人工改过的位置，取最近的有效行，不会自动移到峰顶。结果按给的顺序，NaN 得一行 NaN。
        指定 *at* 后忽略 *height*、*h*、*count* 和 *windows*。
    bounds : iterable of (float, float) or None, optional
        人工定的积分范围 ``(左, 右)``，和 *at* 一一对应；某一项为 None 时那个峰自动定。基线是曲线在两端的连线。
    baseline : {'feet', 'zero'}, default: 'feet'
        从哪里量高度和面积：两脚连线，或零（已经扣过基线的数据）。骑在宽峰上的窄峰（范围整个落在宽峰的范围里，宽度不到它的
        三分之一）照样量，它的面积从宽峰里减掉，所以各峰的面积不会重复。从零量起时，窄峰那一段整个归窄峰。

    Returns
    -------
    numpy.ndarray
        形状 ``(峰数, 7 × 列数)``，每个输入列依次给出 `PEAK_PARTS` 的 7 项，各列峰数不同时用 NaN 补齐：

        - ``index``：峰所在的行号，从 0 数；
        - ``x``：峰顶位置，由峰顶附近的抛物线定出，可以落在两行之间；
        - ``height``：峰顶到基线的高度，向下的谷是负数；
        - ``width``：半高宽，已扣除内部平滑带来的展宽。和邻峰挨得太近、有一侧降不到半高时为 NaN；
        - ``area``：积分范围内曲线和基线之间的面积（梯形法），向下的谷是负数。骑在上面的窄峰不算在内；
        - ``left``、``right``：积分范围的两端，``left`` 总是较小的 x。

    Raises
    ------
    ValueError
        同 `peaks`；*baseline* 不认识；只给了 *bounds* 没给 *at*，或两者个数不同；范围的左端不小于右端，或没有包住峰。
    TypeError
        同 `peaks`；*at* 不是实数的列表；*bounds* 的某一项不是两个实数或 None。

    Notes
    -----
    用模拟的高斯峰检验（噪声为峰高的 1%～10%，平或斜的背景），高度、半高宽和面积平均偏差约 3% 以内。
    拖尾很长的洛伦兹峰，尾巴伸到积分范围外，又抬高了基线，面积约少四分之一，高度约少 5%。
    重叠峰按谷底分开，不做峰形拟合；要准确分离，用 `~plotlib.operators.peak_fitting.fit_peaks`。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib.operators import peak_table
    >>> x = np.linspace(0, 100, 2001)
    >>> y = 3 * np.exp(-(x - 30) ** 2 / 8) + 5                     # 高 3，半高宽 4.71，面积 15.04
    >>> index, center, height, width, area, left, right = peak_table(y, x=x)[0]
    >>> int(index), [round(float(value), 1) for value in (center, height, width, area)]
    (600, [30.0, 3.0, 4.7, 15.0])
    >>> peak_table(y, x=x, at=[30], bounds=[(28, 32)])[0, 5:].round(6).tolist()          # 人工定范围
    [28.0, 32.0]
    """
    settings = _peak_settings(direction=direction, height=height, h=h, count=count, windows=windows)
    given = _given_peaks(at, bounds)
    if not isinstance(baseline, str) or baseline not in _BASELINES:
        raise PlotlibValueError('compute.peaks_baseline', value=baseline, choices=list(_BASELINES))
    data, _, x = _peak_inputs(values, x, 'peak_table')
    blocks = [_Column(data[:, column], x, settings, given).table(baseline)[0] for column in range(data.shape[1])]
    return _stacked(blocks, len(PEAK_PARTS))


def peak_details(values, *, x, at: Iterable[float] | None = None,
                 bounds: Iterable[Sequence[float] | None] | None = None, baseline: str = 'feet',
                 direction: str = 'up', height: float = 1.0, h: float | None = None,
                 count: int | np.integer | None = None,
                 windows: Iterable[Sequence[float | None]] | None = None, search: bool = True) -> PeakDetails:
    """
    一列数据的寻峰过程：噪声、找到的峰、可能漏掉的峰、测量结果和基线。

    Parameters
    ----------
    values : array_like
        一维数组，或只有一列的二维数组。
    x, at, bounds, baseline, direction, height, h, count, windows
        同 `peak_table`。
    search : bool, default: True
        给了 *at* 时是否仍找一遍峰。为 False 时只测量，快一些，这时 ``prominence`` 全为 NaN，``weak`` 为空。

    Returns
    -------
    PeakDetails
        判定过程。给了 *at* 时 ``peaks`` 就是这些位置，``weak`` 仍按其余设置给出没包括进来的峰。

    Raises
    ------
    ValueError
        *values* 不止一列；其余同 `peak_table`。
    TypeError
        同 `peak_table`。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib.operators import peak_details
    >>> x = np.linspace(0, 100, 2001)
    >>> y = np.exp(-(x - 30) ** 2 / 4) + 0.3 * np.exp(-(x - 70) ** 2 / 4)
    >>> found = peak_details(y, x=x, height=50)
    >>> found.peaks.round(3).tolist(), found.weak.round(3).tolist()        # 70 处的峰只是不够高
    ([30.0], [70.0])
    """
    settings = _peak_settings(direction=direction, height=height, h=h, count=count, windows=windows)
    given = _given_peaks(at, bounds)
    if not isinstance(baseline, str) or baseline not in _BASELINES:
        raise PlotlibValueError('compute.peaks_baseline', value=baseline, choices=list(_BASELINES))
    data, _, x = _peak_inputs(values, x, 'peak_details')
    if data.shape[1] != 1:
        raise PlotlibValueError('compute.peaks_details_column', shape=data.shape)
    column = _Column(data[:, 0], x, settings, given)
    table, lines, parents = column.table(baseline)
    places = column.positions()
    found = search or given is None
    return PeakDetails(x=column.x, y=column.y, noise=column.noise * abs(column.unit), peaks=places,
                       prominence=column.prominences() if found else np.full(places.size, np.nan),
                       weak=column.weak() if found else np.empty(0), table=table, baselines=lines,
                       parents=parents)


def shoulders(values, *, x, direction: str = 'up', height: float = 3.0) -> np.ndarray:
    """
    找一列数据里的肩峰：贴在大峰或斜坡上、没有自己峰顶的峰。

    肩峰处曲线向上拱，所以在曲率（负的二阶导数）上是一个峰。曲率放大噪声，这里仍用 `peaks` 的办法，从细到粗平滑着找。
    找到的只是候选，要由拟合结果判断是不是真的有这个峰。

    Parameters
    ----------
    values : array_like
        一维数组，或只有一列的二维数组。
    x, direction
        同 `peaks`。
    height : float, default: 3.0
        由曲率推算的峰高至少占全幅的百分之几，0 到 100 之间。

    Returns
    -------
    numpy.ndarray
        每个肩峰一行 ``(x, 大致的半高宽)``，按行序。`peaks` 能找到的峰不在里面。

    Raises
    ------
    ValueError, TypeError
        同 `peaks`；*values* 不止一列。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib.operators import peaks, shoulders
    >>> x = np.linspace(0, 10, 401)
    >>> y = 5 * np.exp(-(x - 4) ** 2 / 0.72) + 2 * np.exp(-(x - 5.4) ** 2 / 0.72)
    >>> peaks(y, x=x).round(1).tolist(), shoulders(y, x=x)[:, 0].round(1).tolist()      # 位置是大致的
    ([4.0], [5.6])
    """
    settings = _peak_settings(direction=direction, height=height, h=None, count=None, windows=None)
    data, _, x = _peak_inputs(values, x, 'shoulders')
    if data.shape[1] != 1:
        raise PlotlibValueError('compute.peaks_details_column', shape=data.shape)
    column = _Column(data[:, 0], x, settings)
    count = column.signal.size
    if count < 7:
        return np.empty((0, 2))
    bend = np.zeros(count)
    bend[1:-1] = -np.diff(column.signal, 2)
    bend[[0, -1]] = bend[[1, -2]]
    least = height / 100 * float(np.ptp(column.signal))
    places: list[tuple[int, int]] = []                          # (位置, 向上拱的一段有几个点)
    for peak in _scale_space(bend, column.noise, column.correlation, None, 1.2, _bend_left):
        curve = _smoothed(bend, 0.35 * (peak.right - peak.left) / 2.355)
        if curve[peak.index] <= 0 or min(peak.index, count - 1 - peak.index) < 3:
            continue
        left, right = _above(curve, 0.0, peak.index, 0, count - 1)
        lobe = right - left + 1
        own = abs(peak.index - min((known.index for known in column.candidates), default=-count,
                                   key=lambda top: abs(top - peak.index))) <= 1
        if own or peak.prominence * lobe ** 2 / 8 >= least:     # 高斯峰的峰高是曲率乘 σ²，这一段长 2σ；取一半，偏严
            places.append((peak.index, lobe))
    for known in column.candidates:                             # 有峰顶的峰在曲率上也是一个峰，认领离它最近的那个
        nearest = min(places, default=None, key=lambda place: abs(place[0] - known.index))
        if nearest is not None and abs(nearest[0] - known.index) <= nearest[1]:
            places.remove(nearest)
    step = abs(float(column.x[1] - column.x[0]))
    found = [(float(column.raw_x[_nearest_row(column.raw, column.raw_x, column.x[index])]), lobe / 0.85 * step)
             for index, lobe in places]                         # 高斯峰向上拱的一段是半高宽的 0.85 倍
    return np.array(found, dtype=np.float64).reshape(-1, 2)


def _peak_points(values, *, x, direction: str = 'up', height: float = 1.0, h: float | None = None,
                 count: int | np.integer | None = None,
                 windows: Iterable[Sequence[float | None]] | None = None) -> np.ndarray:
    """登记的寻峰用的算子：每个输入列给出各峰的行号、x、y 三列，按列交错排，每个峰一行；不够的行是 NaN（参数同 `peaks`）。"""
    settings = _peak_settings(direction=direction, height=height, h=h, count=count, windows=windows)
    data, _, x = _peak_inputs(values, x, 'peaks')
    blocks = []
    for column in range(data.shape[1]):
        rows = _Column(data[:, column], x, settings).rows()
        blocks.append(np.array([(np.nan,) * 3 if row is None else (row, x[row], data[row, column]) for row in rows],
                               dtype=np.float64).reshape(-1, 3))
    return _stacked(blocks, 3)


def _stacked(blocks: list[np.ndarray], width: int) -> np.ndarray:
    """各列的结果左右并排，行数不同时用 NaN 补齐。"""
    result = np.full((max((block.shape[0] for block in blocks), default=0), width * len(blocks)), np.nan)
    for index, block in enumerate(blocks):
        result[:block.shape[0], width * index:width * (index + 1)] = block
    return result


# ══════════════════════════════════════════════
# 一、检查参数
# ══════════════════════════════════════════════
@dataclass(frozen=True)
class _Settings:
    """检查过的寻峰参数。"""

    direction: str
    height: float
    h: float | None
    count: int | None
    windows: tuple[tuple[float, float], ...] | None


type _Given = tuple[tuple[float, ...], tuple[tuple[float, float] | None, ...]]      # 人工给的位置和范围


def _peak_settings(*, direction, height, h, count, windows) -> _Settings:
    """检查寻峰的参数，整理成 `_Settings`。"""
    if not isinstance(direction, str) or direction not in _DIRECTIONS:
        raise PlotlibValueError('compute.peaks_direction', value=direction, choices=list(_DIRECTIONS))
    if not _is_real_number(height):
        raise PlotlibTypeError('compute.peaks_height', value=height)
    if not (_is_finite(height) and 0 <= height < 100):
        raise PlotlibValueError('compute.peaks_height', value=height)
    if h is not None and not _is_real_number(h):
        raise PlotlibTypeError('compute.peaks_h', value=h)
    if h is not None and not (_is_finite(h) and h > 0):
        raise PlotlibValueError('compute.peaks_h', value=h)
    if count is not None and not _is_index(count):
        raise PlotlibTypeError('compute.peaks_count', value=count)
    if count is not None and count < 1:
        raise PlotlibValueError('compute.peaks_count', value=count)
    spans = None
    if windows is not None:
        if count is not None:
            raise PlotlibValueError('compute.peaks_count_windows')
        if isinstance(windows, (str, bytes)) or not isinstance(windows, Iterable):
            raise PlotlibTypeError('compute.peaks_windows', value=windows)
        spans = tuple(_checked_span(window) for window in windows)
        if not spans:
            raise PlotlibValueError('compute.peaks_windows_empty')
    return _Settings(direction, float(height), None if h is None else float(h),
                     None if count is None else int(count), spans)


def _given_peaks(at, bounds) -> _Given | None:
    """检查人工给的峰位和积分范围；没给峰位时为 None。"""
    if at is None:
        if bounds is not None:
            raise PlotlibValueError('compute.peaks_bounds_alone')
        return None
    if _is_real_number(at):
        at = [at]
    items = list(at) if isinstance(at, Iterable) and not isinstance(at, (str, bytes)) else [at]
    if not all(_is_real_number(place) for place in items):
        raise PlotlibTypeError('compute.peaks_at', value=at)
    places = [float(place) for place in items]
    if bounds is None:
        return tuple(places), (None,) * len(places)
    if isinstance(bounds, (str, bytes)) or not isinstance(bounds, Iterable):
        raise PlotlibTypeError('compute.peaks_bounds', value=bounds)
    ranges: list[tuple[float, float] | None] = []
    for item in bounds:
        if item is None:
            ranges.append(None)
            continue
        ends = tuple(item) if isinstance(item, Iterable) and not isinstance(item, (str, bytes)) else ()
        if len(ends) != 2 or not all(_is_real_number(end) for end in ends):
            raise PlotlibTypeError('compute.peaks_bounds', value=item)
        low, high = map(float, ends)
        if not low < high:
            raise PlotlibValueError('compute.peaks_bounds_order', low=low, high=high)
        ranges.append((low, high))
    if len(ranges) != len(places):
        raise PlotlibValueError('compute.peaks_bounds_count', count=len(places), given=len(ranges))
    for place, own in zip(places, ranges):
        if own is not None and not own[0] < place < own[1]:
            raise PlotlibValueError('compute.peaks_bounds_outside', at=place, low=own[0], high=own[1])
    return tuple(places), tuple(ranges)


def _peak_inputs(values, x, name: str) -> tuple[np.ndarray, bool, np.ndarray]:
    """整理数值和 x：只收实数，x 的有限值严格单调。"""
    data, flat = _as_table(values, name)
    if np.iscomplexobj(data):
        raise PlotlibTypeError('compute.peaks_complex')
    x = _as_x(x, data.shape[0], name)
    if not _strictly_monotonic(x):
        raise PlotlibValueError('compute.peaks_x_monotonic')
    return data.astype(np.float64), flat, x


# ══════════════════════════════════════════════
# 二、一列的寻峰和测量
# ══════════════════════════════════════════════
@dataclass(frozen=True)
class _Peak:
    """网格上的一个峰：峰顶的位置、突出度，以及半高以上的范围。"""

    index: int
    prominence: float
    left: int
    right: int


class _Column:
    """
    一列数据：整理到等距网格，找峰（或采用人工给的位置），再测量。

    内部信号除以 *unit* （2 的整数次幂，带方向的符号），使幅值不到 2、要找的总是向上的峰；给出结果时乘回。
    """

    def __init__(self, y: np.ndarray, x: np.ndarray, settings: _Settings, given: _Given | None = None):
        grid = _uniform_grid(y, x)
        self.raw, self.raw_x = y, x
        self.x, self.y = grid.x, grid.y
        self.settings, self.given = settings, given
        largest = float(np.max(np.abs(self.y), initial=0.0))
        self.unit = math.ldexp(1.0, math.frexp(largest)[1] - 1) * (1 if settings.direction == 'up' else -1)
        self.signal = self.y / self.unit
        self.noise, self.correlation = _noise(self.signal)
        self.chosen: list[int | None] = self._chosen() if given is None else [self._index(place) for place in given[0]]

    def _index(self, place: float) -> int | None:
        """人工给的 x 对应网格上哪一点；NaN 或没有有效点时为 None。"""
        return int(np.argmin(np.abs(self.x - place))) if self.x.size and math.isfinite(place) else None

    @cached_property
    def candidates(self) -> list[_Peak]:
        """显著的峰，按位置排；人工给了位置时用不到就不找。"""
        return self._found(1.0)

    def _found(self, factor: float) -> list[_Peak]:
        """突出度达到噪声阈值 *factor* 倍的峰，按位置排；这里还不管高度、个数和窗口。"""
        if self.signal.size < 3:
            return []
        return _scale_space(self.signal, self.noise, self.correlation, self.settings.h, factor)

    def _floor(self) -> float:
        """最小高度，内部信号的单位。"""
        return self.settings.height / 100 * float(np.ptp(self.signal)) if self.signal.size else 0.0

    def _tall(self) -> list[_Peak]:
        """够高的峰，按突出度从大到小排；还不管个数和窗口。"""
        floor = self._floor()
        return sorted((peak for peak in self.candidates if peak.prominence >= floor), key=lambda peak: -peak.prominence)

    def _chosen(self) -> list[int | None]:
        """按高度、个数或窗口选出的峰，按行序；按窗口时每个窗口一个，没有时为 None。"""
        kept = self._tall()
        if self.settings.windows is None:
            return [*sorted(peak.index for peak in kept[:self.settings.count])]
        return [next((peak.index for peak in kept if low <= self.x[peak.index] <= high), None)
                for low, high in self.settings.windows]

    def _row(self, index: int | None) -> int | None:
        """网格上的一点对应原数据的哪一行。"""
        return None if index is None else _nearest_row(self.raw, self.raw_x, self.x[index])

    def rows(self) -> list[int | None]:
        """各峰在原数据里的行号。"""
        return [self._row(index) for index in self.chosen]

    def positions(self) -> np.ndarray:
        """各峰的 x，取自原数据。"""
        return np.array([np.nan if row is None else self.raw_x[row] for row in self.rows()], dtype=np.float64)

    def prominences(self) -> np.ndarray:
        """各峰的突出度，单位同原数据，总是正数；人工给的位置不是候选时为 NaN。"""
        known = {peak.index: peak.prominence for peak in self.candidates}
        return np.array([np.nan if index is None else known.get(index, np.nan) for index in self.chosen],
                        dtype=np.float64) * abs(self.unit)

    def weak(self) -> np.ndarray:
        """没有选中的候选的 x：放宽阈值再找一遍，去掉已经选中的那些峰上的小起伏和太矮的。"""
        floor = self._floor() / 4
        taken = [peak for peak in self.candidates if peak.index in self.chosen]
        others = [peak for peak in self.candidates if peak.index not in self.chosen]
        others += [peak for peak in self._found(_WEAK)
                   if not any(known.left <= peak.index <= known.right for known in self.candidates)]
        rows = [_nearest_row(self.raw, self.raw_x, self.x[peak.index]) for peak in others
                if peak.prominence >= floor and not any(known.left <= peak.index <= known.right for known in taken)]
        return self.raw_x[np.array(sorted(set(rows)), dtype=np.int64)]

    def table(self, baseline: str) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """
        各峰的测量结果、基线两端和骑在第几个峰上；没有的峰整行 NaN。

        自动找的峰先全部一起测量，再取出按个数或窗口选中的：没选中的邻峰仍然占着自己那一段，不会算进选中的峰。
        """
        if self.given is not None:
            return self._measure(self.chosen, self.given[1], baseline)
        every = sorted(peak.index for peak in self._tall())
        table, lines, parents = self._measure(every, (None,) * len(every), baseline)
        picked = [None if index is None else every.index(index) for index in self.chosen]
        place = {line: at for at, line in reversed([*enumerate(picked)]) if line is not None}
        result = (np.full((len(picked), len(PEAK_PARTS)), np.nan), np.full((len(picked), 4), np.nan),
                  np.full(len(picked), -1))
        for at, line in enumerate(picked):
            if line is not None:
                result[0][at], result[1][at] = table[line], lines[line]
                result[2][at] = place.get(int(parents[line]), -1)
        return result

    def _measure(self, chosen: Sequence[int | None], ranges: Sequence[tuple[float, float] | None],
                 baseline: str) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """把 *chosen* 当作全部的峰来测量，给了积分范围的按范围；返回同 `table`。"""
        table = np.full((len(chosen), len(PEAK_PARTS)), np.nan)
        lines = np.full((len(chosen), 4), np.nan)
        parents = np.full(len(chosen), -1)
        if self.x.size < 3:
            return table, lines, parents
        feet = _footed(self.signal, self.noise, self.correlation, sorted({index for index in chosen if index is not None}))
        spans: dict[int, _Span] = {}
        for line, (index, limits) in enumerate(zip(chosen, ranges)):
            if index is None:
                continue
            span = feet[index]
            if limits is not None:
                low, high = sorted(int(np.argmin(np.abs(self.x - end))) for end in limits)
                span = _between(self.signal, index, low, high, max(1, min(round(0.1 * span.width), (high - low) // 6)))
            spans[line] = span
        riding = _riding(spans)
        for line, (index, limits) in enumerate(zip(chosen, ranges)):
            row = self._row(index)
            if index is None or row is None:
                continue
            span, zero = spans[line], baseline == 'zero'
            if limits is not None:
                floor = 0.0 if zero else span.offset + span.slope * index
                span = replace(span, crest=_crest(float(self.noise[index]), float(self.signal[index]) - floor, span.width,
                                                  math.inf, self.correlation))
            found = _measured(self.x, self.signal, index, span, zero)
            table[line] = (row, found.x, found.height * self.unit, found.width, found.area * self.unit, *found.ends)
            lines[line] = (found.line[0], found.line[1] * self.unit, found.line[2], found.line[3] * self.unit)
        whole = table[:, 4].copy()
        for line, parent in riding.items():
            parents[line] = parent
            table[parent, 4] -= whole[line]
        return table, lines, parents


# ══════════════════════════════════════════════
# 三、噪声
# ══════════════════════════════════════════════
def _noise(y: np.ndarray) -> tuple[np.ndarray, float]:
    """
    各点附近的噪声标准差，和噪声的相关长度（高斯核宽，点数；白噪声为 0）。

    用二阶差分绝对值的下四分位数估计：斜坡完全抵消，峰占到大半的点也不受影响。间隔 k 个点取差分：白噪声各种间隔一样大；
    仪器平滑过的噪声随 k 变大，超过相关长度后不再变；信号自身的弯曲按 k² 一直变大。所以只有「先变大、后停下」才当作
    相关噪声，而且各种间隔的大小要整串符合理论值（见 `_filtered_noise`）；密集的峰凑巧停下时对不上，仍按白噪声算。
    """
    count = y.size
    quantum = _reading_step(y) / math.sqrt(12)                                  # 读数的一格带来的误差
    if count < _FEW_POINTS:
        return np.full(count, quantum), 0.0
    levels = {lag: _curvature(y, lag) for lag in (1, 2, 4, 8, 16, 32) if lag == 1 or 2 * lag < count // 4}
    white, (whole, correlation) = levels[1], _filtered_noise(levels, 0.2 * float(np.ptp(y)))
    local = _local_quartile(np.abs(np.diff(y, 2)), max(101, count // 8)) / _QUARTILE / math.sqrt(6)
    local = np.concatenate([local[:1], local, local[-1:]])                      # 二阶差分两端各少一点
    return np.maximum(local * (whole / white if white > 0 else 1.0), quantum), correlation


def _reading_step(y: np.ndarray) -> float:
    """读数的一格：相邻两点最小的非零差。连续取值的数据里这个数很小，不起作用。"""
    steps = np.abs(np.diff(y))
    steps = steps[steps > 1e-9 * np.ptp(y)] if y.size else steps
    return float(steps.min()) if steps.size else 0.0


def _curvature(y: np.ndarray, lag: int) -> float:
    """间隔 *lag* 个点的二阶差分换算出的噪声标准差。"""
    return float(np.percentile(np.abs(y[2 * lag:] - 2 * y[lag:-lag] + y[:-2 * lag]), 25)) / _QUARTILE / math.sqrt(6)


def _filtered_noise(levels: dict[int, float], most: float) -> tuple[float, float]:
    """
    从各种间隔的大小 *levels* 认出仪器平滑过的噪声，返回 ``(噪声标准差, 相关长度)``；认不出时按白噪声，相关长度为 0。

    找到不再变大的那个间隔，把到它为止的各项和「白噪声经高斯平滑」的理论值比，每一项都差不到四分之一才算。
    超过 *most* 的不算噪声。
    """
    white = levels[1]
    for lag in list(levels)[:-1]:
        if levels[2 * lag] > 1.35 * levels[lag]:
            continue
        used = [gap for gap in levels if gap <= 2 * lag]
        measured = np.log(np.maximum([levels[gap] for gap in used], 1e-300))
        wanted = np.log(np.sqrt(np.maximum([_spread(gap) for gap in used], 1e-12) / 6))        # 间隔 × 候选长度
        gaps = measured[:, None] - wanted
        whole = (gaps.max(axis=0) + gaps.min(axis=0)) / 2
        misfit = np.abs(gaps - whole).max(axis=0)
        best = int(np.argmin(misfit))
        level = math.exp(float(whole[best]))
        if level > 1.1 * white and level <= most and misfit[best] < math.log(1.25):
            return level, float(_CORRELATION[best])
        break
    return white, 0.0


def _spread(gap: int) -> np.ndarray:
    """各候选相关长度下，间隔 *gap* 点的二阶差分的方差（噪声方差为 1）。"""
    def alike(distance: int) -> np.ndarray:
        return np.exp(-distance ** 2 / (4 * np.maximum(_CORRELATION, 1e-9) ** 2))
    return 6 - 8 * alike(gap) + 2 * alike(2 * gap)


def _local_quartile(values: np.ndarray, span: int) -> np.ndarray:
    """
    各点附近 *span* 个值的下四分位数：在几十个位置上算，中间线性插值；两端的窗口移进数据内，不重复端点。

    每个位置看偏左、居中、偏右三个窗口，取最大的：噪声突然变大或变小的交界处，居中的窗口会混进安静的一侧而偏小。
    """
    count, span = values.size, min(span, values.size)
    centers = np.unique(np.linspace(0, count - 1, min(count, 65)).round().astype(int))
    levels = [[np.percentile(values[start:start + span], 25) for start in np.clip(centers - shift, 0, count - span)]
              for shift in (span - 1, span // 2, 0)]
    return np.interp(np.arange(count), centers, np.max(levels, axis=0))


# ══════════════════════════════════════════════
# 四、在各级平滑下找峰
# ══════════════════════════════════════════════
def _smoothed(y: np.ndarray, sigma: float) -> np.ndarray:
    """高斯平滑，*sigma* 是核宽（点数），不到 0.6 时原样返回；两端按镜像补点。核很宽时用 FFT。"""
    from scipy.ndimage import gaussian_filter1d                 # 用到时才导入，不拖慢 import plotlib
    if sigma < 0.6:
        return y
    if sigma < 30:
        return np.asarray(gaussian_filter1d(y, sigma, mode='reflect'))
    from scipy.signal import oaconvolve
    kernel = _kernel(sigma)
    padded = np.pad(y, kernel.size // 2, mode='symmetric')
    return np.asarray(oaconvolve(padded, kernel, mode='valid'))


def _kernel(sigma: float) -> np.ndarray:
    """截到 4 倍核宽的高斯核，和为 1。"""
    reach = int(4 * sigma + 0.5)
    kernel = np.exp(-np.arange(-reach, reach + 1) ** 2 / (2 * sigma ** 2)) if sigma > 0 else np.ones(1)
    return kernel / kernel.sum()


def _kernel_left(sigma: float, correlation: float) -> float:
    """平滑后噪声剩下几分之几；噪声本来就相关时，平滑的作用小一些。"""
    if sigma < 0.6:
        return 1.0
    return float(np.linalg.norm(_kernel(math.hypot(sigma, correlation))) / np.linalg.norm(_kernel(correlation)))


def _bend_left(sigma: float, correlation: float) -> float:
    """二阶差分再平滑后，噪声是原来的几倍。宽度加大时降得比 `_kernel_left` 快得多，因为相邻的二阶差分大多互相抵消。"""
    kernel = _kernel(math.hypot(sigma if sigma >= 0.6 else 0.0, correlation))
    return float(np.linalg.norm(np.diff(np.pad(kernel, 2), 2)) / np.linalg.norm(_kernel(correlation)))


def _scale_space(y: np.ndarray, noise: np.ndarray, correlation: float, h: float | None, factor: float,
                 left: Callable[[float, float], float] = _kernel_left) -> list[_Peak]:
    """
    从细到粗逐级平滑，收下每一级里显著的峰，按位置排。

    一级里显著的峰以它们之间的谷底划分地盘，地盘里已经有更细一级收下的峰时是同一个峰，不重复收。
    所以挨得近的两个峰在细的一级分开收下后，粗的一级把它们并成一个也不影响。
    *left* 给出平滑后噪声剩下几分之几。
    """
    from scipy.ndimage import median_filter
    from scipy.signal import find_peaks
    count = y.size
    calm = np.asarray(median_filter(y, 3, mode='nearest'))      # 去掉单点尖刺的信号
    tiny = max(1e-9 * float(np.ptp(y)), 1.5 * _reading_step(y))         # 浮点误差和一格读数的跳动不算起伏
    found: list[tuple[int, float, float]] = []                  # (位置, 突出度, 平滑宽度)
    sigma = 0.0
    while sigma <= max(count / 16, 0.0):
        curve = _smoothed(y, sigma)
        tops, about = find_peaks(curve, prominence=tiny)
        if not tops.size:
            break
        rise = about['prominences']
        free = max(count / max(sigma, correlation, 1), 3)       # 互不相关的点大约有多少
        limit = h if h is not None else 2 * _MARGIN * math.sqrt(2 * math.log(free))
        real = _smoothed(calm, sigma)[tops] - (curve[tops] - rise) >= 0.5 * rise
        if count < _FEW_POINTS:                                 # 点很少时，一个点就可能是一个峰
            real = np.ones(tops.size, dtype=bool)
        need = np.maximum(factor * limit * left(sigma, correlation) * noise[tops], tiny)
        passed = real & (rise >= need)
        passed[passed] = _parted(curve, tops[passed], need[passed])
        tops, rise = tops[passed], rise[passed]
        cuts = _valleys(curve, tops)
        known = np.array([item[0] for item in found])
        for top, amount, low, high in zip(tops, rise, cuts[:-1], cuts[1:]):
            if not ((known >= low) & (known <= high)).any():
                found.append((int(top), float(amount), sigma))
        sigma = 1.0 if sigma == 0 else sigma * _SCALE_STEP
    found.sort()
    tops = np.array([index for index, *_ in found])
    located: dict[int, _Peak] = {}
    levels: dict[float, tuple[np.ndarray, np.ndarray]] = {}     # 各级平滑后的曲线和谷底，同一级的峰共用
    for place, (index, amount, own) in enumerate(found):
        if own not in levels:
            curve = _smoothed(y, own)
            levels[own] = curve, _valleys(curve, tops)
        curve, cuts = levels[own]
        peak = _located(y, curve, noise, correlation, index, amount, int(cuts[place]), int(cuts[place + 1]), left)
        located[peak.index] = peak
    return [located[index] for index in sorted(located)]


def _parted(curve: np.ndarray, tops: np.ndarray, need: np.ndarray) -> np.ndarray:
    """
    相邻两峰之间的谷够不够深，不够时只留高的一个，一样高时留前一个。

    突出度已经保证了高低不同的两峰之间有够深的谷；高度正好相等的两个顶（读数的一格很粗时常见）不在此列，要另查。
    """
    kept: list[int] = []
    for index, top in enumerate(tops):
        if kept:
            last = tops[kept[-1]]
            if min(curve[last], curve[top]) - curve[last:top + 1].min() < need[index]:
                if curve[top] > curve[last]:
                    kept[-1] = index
                continue
        kept.append(index)
    return np.isin(np.arange(tops.size), kept)


def _valleys(curve: np.ndarray, tops: np.ndarray) -> np.ndarray:
    """相邻峰之间的谷底，连同首末两点；一共比峰多一个。"""
    if tops.size < 2:
        return np.array([0, curve.size - 1], dtype=np.int64)
    lowest = np.minimum.reduceat(curve, tops)[:-1]              # 各段含左峰、不含右峰
    owner = np.repeat(np.arange(tops.size - 1), np.diff(tops))
    hits = np.flatnonzero(curve[tops[0]:tops[-1]] == lowest[owner])
    _, first = np.unique(owner[hits], return_index=True)        # 有几个一样低的点时取最左边的
    between = np.where(curve[tops[1:]] < lowest, tops[1:], tops[0] + hits[first])
    return np.array([0, *between, curve.size - 1], dtype=np.int64)


def _located(y: np.ndarray, curve: np.ndarray, noise: np.ndarray, correlation: float, index: int, prominence: float,
             low: int, high: int, remains: Callable[[float, float], float]) -> _Peak:
    """
    重新定准峰顶，限制在左右谷底 *low*、*high* 之间。*curve* 是收下这个峰的那一级平滑后的曲线。

    在半高范围内取最高点。平滑只用到噪声降到峰高的 2% 为止，最多 0.7 倍峰宽，免得不对称的峰被带偏。
    """
    foot = max(curve[low:index + 1].min(), curve[index:high + 1].min())
    left, right = _above(curve, (curve[index] + foot) / 2, index, low, high)
    most = 0.7 * (right - left) / 2.355
    width = 0.0
    while width < most and noise[index] * remains(width, correlation) > 0.02 * (curve[index] - foot):
        width = max(0.6, 1.3 * width)
    width = min(width, most)
    while True:
        part = _smoothed(y, width)[left:right + 1]
        first = int(np.argmax(part))
        lower = np.flatnonzero(part[first:] < part[first])      # 平顶（如信号饱和）取这一段的中点
        top = left + first + ((int(lower[0]) if lower.size else part.size - first) - 1) // 2
        if left < top < right or width < 0.6:
            return _Peak(top, prominence, left, right)
        width /= 1.5


def _above(curve: np.ndarray, level: float, index: int, low: int, high: int) -> tuple[int, int]:
    """从 *index* 向两边走，*curve* 一直高于 *level* 的范围，不越过 *low*、*high*。"""
    below = np.flatnonzero(curve[low:index] <= level)
    left = low + int(below[-1]) + 1 if below.size else low
    below = np.flatnonzero(curve[index + 1:high + 1] <= level)
    return left, index + int(below[0]) if below.size else high


# ══════════════════════════════════════════════
# 五、测量
# ══════════════════════════════════════════════
@dataclass(frozen=True)
class _Measured:
    """一个峰的测量结果；*line* 是基线两端 ``(x, y, x, y)``。"""

    x: float
    height: float
    width: float
    area: float
    ends: tuple[float, float]
    line: tuple[float, float, float, float]


@dataclass(frozen=True)
class _Span:
    """
    一个峰的积分范围 *low* 到 *high*、大致的半高宽，以及基线（点数的一次函数：斜率、截距）。

    *crest* 是峰顶两侧各取几个点来定峰顶的位置和高度。
    """

    low: int
    high: int
    width: float
    slope: float
    offset: float
    crest: int

    def line(self, count: int) -> np.ndarray:
        """各点的基线。"""
        return self.offset + self.slope * np.arange(count)


def _footed(y: np.ndarray, noise: np.ndarray, correlation: float, tops: Sequence[int]) -> dict[int, _Span]:
    """
    给每个峰定出两脚和基线。

    挨着的峰归成一片，整片一起找下凸包，所以同一段切线上的峰用同一条基线，在谷底分开。
    大鼓包不会被它上面的窄峰截断，两个范围重叠；窄峰的面积由 `_riding` 从鼓包里减掉。
    脚的位置取决于半高宽，半高宽又要从基线量起，所以先估一个宽度（见 `_grown_width`），再来回算几次。
    """
    calm = _smoothed(y, 1.0 if y.size >= 50 else 0.0)
    cuts = _valleys(calm, np.asarray(tops))
    spans: dict[int, _Span] = {}
    widths = [_grown_width(y, float(noise[top]), correlation, top, int(cuts[place]), int(cuts[place + 1]))
              for place, top in enumerate(tops)]
    for _ in range(6):
        before = list(widths)
        for first, stop in _clusters(tops, widths):
            group = range(first, stop)
            low = max(min(round(tops[k] - _REACH * widths[k]) for k in group), _limit(calm, tops, before, first, -1))
            high = min(max(round(tops[k] + _REACH * widths[k]) for k in group), _limit(calm, tops, before, stop - 1, 1))
            narrow = min(widths[k] for k in group)
            hull = _lower_hull(_smoothed(y, 0.35 * narrow / 2.355), low, high)
            for k in group:
                left = max((index for index in hull if index < tops[k]), default=low)
                right = min((index for index in hull if index > tops[k]), default=high)
                rise = float(y[tops[k]] - max(y[left], y[right]))
                span = _between(y, tops[k], left, right, _averaged(float(noise[tops[k]]), rise, 0.3 * narrow))
                low_k = max(left, _limit(calm, tops, before, k, -1))
                high_k = min(right, _limit(calm, tops, before, k, 1))
                lifted = _smoothed(y, 0.35 * widths[k] / 2.355) - span.line(y.size)
                widths[k] = _full_width(lifted, lifted[tops[k]] / 2, tops[k], low_k, high_k)
                # 鼓包上的窄峰不能混进鼓包的峰顶
                room = min((abs(tops[j] - tops[k]) - 1.5 * widths[j] for j in range(len(tops))
                            if 3 * widths[j] < widths[k]), default=math.inf)
                crest = _crest(float(noise[tops[k]]), float(lifted[tops[k]]), widths[k], room, correlation)
                spans[tops[k]] = _Span(low_k, high_k, widths[k], span.slope, span.offset, crest)
        if all(abs(new - old) < 0.02 * old for new, old in zip(widths, before)):
            break
    return spans


def _riding(spans: dict[int, _Span]) -> dict[int, int]:
    """
    骑在宽峰上的窄峰：``{窄峰: 直接托着它的宽峰}``，都是 *spans* 的键。

    范围整个落在宽峰里、宽度不到它的三分之一才算；和 `_limit`、`_clusters` 里宽窄悬殊的标准一致。
    """
    found = {}
    for one, own in spans.items():
        under = [(span.high - span.low, other) for other, span in spans.items()
                 if span.low <= own.low and own.high <= span.high and 3 * own.width < span.width]
        if under:
            found[one] = min(under)[1]
    return found


def _crest(noise: float, height: float, width: float, room: float, correlation: float) -> int:
    """
    定峰顶时两侧各取几个点作二次拟合：够把位置的误差压到半高宽的 2%、高度的误差压到 1% 就行，最多半高宽的四分之一，不超过 *room*。

    取多了，不对称的峰会被带偏。
    """
    most = min(0.25 * width, room)
    if height > noise:
        rough = noise / height
        most = min(most, max((16 * width * rough) ** (2 / 3), (100 * rough) ** 2 / 2) * max(correlation, 1.0) + 2)
    return max(1, round(most))


def _averaged(noise: float, rise: float, most: float) -> int:
    """
    脚的高度取两边各几个点平均：够把噪声压到峰高的 1% 就行，最多 *most* 个。

    点数少、噪声小的曲线直接用那一点，否则陡的地方会被平均得偏高。
    """
    needed = (100 * noise / rise) ** 2 / 2 if rise > 0 else math.inf
    return int(min(math.ceil(needed) if needed < most else round(most), max(round(most), 1)))


def _limit(curve: np.ndarray, tops: Sequence[int], widths: Sequence[float], place: int, step: int) -> int:
    """一个峰向左（*step* 为 -1）或向右最远到哪：和邻峰之间的谷底，没有邻峰时是数据的一端。比它窄三倍以上的邻峰不算。"""
    other = place + step
    while 0 <= other < len(tops) and 3 * widths[other] < widths[place]:
        other += step
    end = tops[other] if 0 <= other < len(tops) else 0 if step < 0 else curve.size - 1
    low, high = min(tops[place], end), max(tops[place], end)
    return low + int(np.argmin(curve[low:high + 1])) if 0 <= other < len(tops) else end


def _grown_width(y: np.ndarray, noise: float, correlation: float, top: int, low: int, high: int) -> float:
    """
    一个峰大致的半高宽（点数）：从很窄开始，按当前宽度取两脚、量半高宽，变宽就换成新的再量，直到不再变宽。

    从窄往宽找，所以大鼓包上的窄峰停在窄峰自己的宽度。高度还没明显超过噪声时先放宽，免得停在噪声上。
    """
    width = 4.0
    while True:
        reach, sigma = max(2, round(_REACH * width)), 0.35 * width / 2.355
        left, right = max(low, top - reach), min(high, top + reach)
        margin = int(4 * sigma) + 1
        start = max(left - margin, 0)
        curve = _smoothed(y[start:right + margin + 1], sigma)[left - start:right - start + 1]
        place = top - left
        hull = _lower_hull(curve, 0, curve.size - 1)
        one = max((index for index in hull if index < place), default=0)
        two = min((index for index in hull if index > place), default=curve.size - 1)
        lifted = curve - curve[one] - (curve[two] - curve[one]) * (np.arange(curve.size) - one) / max(two - one, 1)
        found = _full_width(lifted, lifted[place] / 2, place, one, two)
        if left == low and right == high:                       # 已经看到了整个范围
            return found
        clear = lifted[place] >= _CLEAR * noise * _kernel_left(sigma, correlation)
        if clear and found <= 1.05 * width:
            return found
        width = max(found, 1.2 * width) if clear else 1.5 * width


def _clusters(tops: Sequence[int], widths: Sequence[float]) -> list[tuple[int, int]]:
    """
    挨着的峰归成一片：相邻两峰的距离不超过较宽那个的找脚范围，宽度也相近。返回各片的起止下标，不含止。

    宽度差三倍以上的不归在一起：大鼓包上的窄峰要从鼓包的表面量起。
    """
    def apart(k: int) -> bool:
        narrow, wide = sorted((widths[k - 1], widths[k]))
        return tops[k] - tops[k - 1] > _REACH * wide or wide > 3 * narrow

    starts = [0] + [k for k in range(1, len(tops)) if apart(k)]
    return list(zip(starts, [*starts[1:], len(tops)])) if tops else []


def _between(y: np.ndarray, top: int, low: int, high: int, near: int) -> _Span:
    """范围 *low* 到 *high* 两端的连线作基线，每端取附近 *near* 个点以内的平均。"""
    ends = []
    for end in (low, high):
        own = slice(max(end - near, 0), end + near + 1)
        ends.append((float(np.arange(y.size)[own].mean()), float(y[own].mean())))
    (one, first), (two, second) = ends
    slope = (second - first) / (two - one) if two > one else 0.0
    line = first + slope * (np.arange(y.size) - one)
    lifted = y - line
    width = _full_width(lifted, lifted[top] / 2, top, low, high)
    return _Span(low, high, width, slope, first - slope * one, max(1, round(0.25 * width)))


def _measured(x: np.ndarray, y: np.ndarray, top: int, span: _Span, zero: bool) -> _Measured:
    """在给定的范围和基线下测量 *top* 处的峰；*zero* 时范围不变，只是改从零量起。"""
    low, high, width = span.low, span.high, span.width
    base = np.zeros(y.size) if zero else span.line(y.size)
    sigma = 0.35 * width / 2.355
    sigma = sigma if sigma >= 0.6 else 0.0
    step = float(x[-1] - x[0]) / (x.size - 1)
    near = slice(max(top - span.crest, low), min(top + span.crest, high) + 1)
    offset, crown = np.arange(near.start, near.stop) - top, (y - base)[near]
    shift, height = 0.0, float(crown.max())
    if offset.size >= 3:
        bend, slope, center = np.polyfit(offset, crown, 2)
        if bend < 0:
            shift = float(np.clip(-slope / (2 * bend), offset[0], offset[-1]))
            height = float(center + slope * shift + bend * shift ** 2)
    lifted = _smoothed(y, sigma) - base
    level = float(lifted[near].max()) / 2
    before, after = _crossing(lifted, level, top, low, -1), _crossing(lifted, level, top, high, 1)
    spread = math.sqrt(max((after - before) ** 2 - (2.355 * sigma) ** 2, 0.0)) * abs(step)      # 扣掉平滑的展宽
    inside = slice(low, high + 1)
    area = float(np.trapezoid((y - base)[inside], x[inside])) * (1 if step > 0 else -1)
    outer = sorted((low, high), key=lambda index: x[index])
    return _Measured(float(x[top]) + shift * step, height, spread, area, (float(x[outer[0]]), float(x[outer[1]])),
                     (float(x[outer[0]]), float(base[outer[0]]), float(x[outer[1]]), float(base[outer[1]])))


def _full_width(curve: np.ndarray, level: float, top: int, low: int, high: int) -> float:
    """半高处的宽度（点数）；有一侧降不到半高时按另一侧的两倍算，都降不到时是整个范围。只用来定范围，不作结果。"""
    before, after = _crossing(curve, level, top, low, -1), _crossing(curve, level, top, high, 1)
    halves = [half for half in (top - before, after - top) if not math.isnan(half)]
    return max(sum(halves) * 2 / len(halves), 1.0) if halves else float(max(high - low, 1))


def _crossing(curve: np.ndarray, level: float, top: int, end: int, step: int) -> float:
    """从峰顶向一侧走，曲线降到 *level* 的位置（两点之间线性插值）；走到 *end* 还没降到时为 NaN。"""
    side = curve[top:end + 1] if step > 0 else curve[end:top + 1][::-1]
    below = np.flatnonzero(side <= level)
    if not below.size or below[0] == 0:
        return math.nan
    index = int(below[0])
    return top + step * (index - 1 + float((side[index - 1] - level) / (side[index - 1] - side[index])))


def _lower_hull(curve: np.ndarray, low: int, high: int) -> list[int]:
    """*low* 到 *high* 之间曲线下凸包的顶点：从下方托住曲线的折线。"""
    hull = [low]
    for index in range(low + 1, high + 1):
        while len(hull) > 1 and ((curve[hull[-1]] - curve[hull[-2]]) * (index - hull[-2])
                                 >= (curve[index] - curve[hull[-2]]) * (hull[-1] - hull[-2])):
            hull.pop()
        hull.append(index)
    return hull
