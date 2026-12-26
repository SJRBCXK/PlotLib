"""一条曲线的寻峰、基线、测量和拟合，不记状态，也不导入 Qt。

坐标约定：界面上看到的坐标叫显示坐标，横轴、纵轴可以各自取对数，数组记作 *u*、*v*；原来的单位记作 *x*、*y*。
寻峰和基线在显示坐标里做，所以对数图上的直线基线就是幂律。扣基线、量高度和面积、拟合都在原单位的纵轴上做。
"""

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from typing import Literal

import numpy as np

from plotlib.operators import baseline as library_baseline
from plotlib.operators.core import _blocks, _spread
from plotlib.operators.peak_finding import PeakDetails, peak_details, peaks, shoulders
from plotlib.operators.peak_fitting import _weights
from plotlib.operators.peak_fitting import (Background, PeakFit, PeakModel, background_curve, fit_peaks, peak_curve, peak_features,
                                  peak_shapes, start_peaks)

from .texts import PeaksError

type Mode = Literal['measure', 'fit']
type Direction = Literal['up', 'down', 'both']
type Source = Literal['auto', 'manual']

MEASURE_BASELINES = ('feet', 'zero', 'arpls', 'snip', 'anchors')
FIT_BASELINES = ('zero', 'constant', 'linear', 'power', 'power_constant', 'arpls', 'snip', 'anchors')
FITTED_BASELINES = ('constant', 'linear', 'power', 'power_constant')        # 和峰一起拟合的背景
WEIGHTS = ('equal', 'relative', 'counts')
SHAPES = tuple(peak_shapes())
MEASURES = ('position', 'height', 'width', 'area', 'left', 'right')


@dataclass(frozen=True)
class Settings:
    """
    所有样品共用的分析设置。

    Attributes
    ----------
    x : int or 'index'
        横轴的通道号，或行序号。
    y : int
        纵轴的通道号。
    log_x, log_y : bool
        显示坐标是否取对数。
    span : tuple of (float or None, float or None)
        只分析这一段 x，None 是不限。
    mode : {'measure', 'fit'}
        测量或拟合。
    direction : {'up', 'down', 'both'}
        找向上的峰、向下的峰，或两种都找。
    height : float
        最小高度，占全幅的百分之几；用自动基线时是扣掉基线之后的全幅。
    count : int or None
        最多找几个，留最突出的。
    shoulders : bool
        是否把肩峰也算进来；否则只作为「可能是峰」提示。
    measure_baseline, fit_baseline : str
        两种模式各自的基线，见 `MEASURE_BASELINES`、`FIT_BASELINES`。
    broadest : float
        自动基线（arPLS、SNIP）认为峰最宽占全长的百分之几；比这更宽的起伏算基线。
    shape : str
        峰形；单个峰可以另外指定。
    weights : {'equal', 'relative', 'counts'}
        拟合的权重。
    """

    x: int | Literal['index']
    y: int
    log_x: bool = False
    log_y: bool = False
    span: tuple[float | None, float | None] = (None, None)
    mode: Mode = 'measure'
    direction: Direction = 'up'
    height: float = 1.0
    count: int | None = None
    shoulders: bool = False
    measure_baseline: str = 'feet'
    fit_baseline: str = 'linear'
    broadest: float = 20.0
    shape: str = 'gaussian'
    weights: str = 'equal'

    @property
    def baseline(self) -> str:
        """当前模式的基线。"""
        return self.fit_baseline if self.mode == 'fit' else self.measure_baseline


@dataclass(frozen=True, eq=False)
class Curve:
    """
    整理好的一条曲线：去掉了无效行，只留所选范围，按 x 从小到大排。

    *rows* 是各点在数据集里的行号；*skipped* 是取对数时丢掉的不为正的点数。
    """

    x: np.ndarray
    y: np.ndarray
    u: np.ndarray
    v: np.ndarray
    rows: np.ndarray
    skipped: int
    log_x: bool
    log_y: bool

    def to_u(self, x: float) -> float:
        """原单位的 x → 显示坐标；不能取对数时为 NaN。"""
        return x if not self.log_x else math.log10(x) if x > 0 else math.nan

    def to_x(self, u: float) -> float:
        """显示坐标 → 原单位的 x。"""
        return 10 ** u if self.log_x else u

    def display(self, y: np.ndarray) -> np.ndarray:
        """原单位的纵轴数值 → 显示坐标；不能取对数的为 NaN。"""
        if not self.log_y:
            return y
        with np.errstate(divide='ignore', invalid='ignore'):
            return np.where(y > 0, np.log10(np.where(y > 0, y, 1.0)), np.nan)

    def nearest(self, x: float) -> int:
        """离 *x* 最近的点。"""
        return int(np.argmin(np.abs(self.u - self.to_u(x))))


@dataclass(frozen=True)
class Peak:
    """
    一个峰。

    Attributes
    ----------
    number : int
        峰号，从 1 起；不同样品里同号的峰是同一个峰。
    x : float
        峰的位置。拟合后跟着模型走。
    down : bool
        是否向下。
    source : {'auto', 'manual'}
        自动找到的，或人工加的、改过的；重新找峰时只换掉自动的。
    width : float
        找峰时估计的半高宽，显示坐标；NaN 表示不知道。
    span : tuple of float or None
        人工定的积分范围，None 为自动。
    model : PeakModel or None
        拟合用的峰形和参数；没进过拟合模式时为 None。
    origin : float
        自动找到时的位置，挪动、拟合之后仍不变；重新找峰时那里的不再算新的。没有时为 NaN。
    """

    number: int
    x: float
    down: bool = False
    source: Source = 'auto'
    width: float = math.nan
    span: tuple[float, float] | None = None
    model: PeakModel | None = None
    origin: float = math.nan


@dataclass(frozen=True)
class Quality:
    """一次拟合的质量和标准误差；*errors* 按峰号存。*bounded*、*background_bounded* 是停在取值边界上、值得留意的参数。"""

    r_squared: float
    rmse: float
    points: int
    parameters: int
    converged: bool
    errors: dict[int, dict[str, float]]
    background_errors: dict[str, float]
    bounded: frozenset[tuple[int, str]]
    background_bounded: frozenset[str] = frozenset()


@dataclass(frozen=True)
class SampleState:
    """
    一个样品的分析状态，不可修改，每次操作换一份新的。

    Attributes
    ----------
    peaks : tuple of Peak
        各峰，按位置排。
    removed : tuple of float
        人工删掉的自动峰，重新找时不再出现。
    anchors : tuple of (float, float)
        手动基线的点，原单位，按 x 排。
    background : Background or None
        和峰一起拟合的背景。
    quality : Quality or None
        拟合质量；拟合之后又改动过时为 None。
    fitted : bool
        是否拟合过，改动之后仍为 True。
    stale : bool
        设置变了，要重新找峰。
    outside : tuple of Peak
        人工改过或拟合过、但暂时不在分析范围里的峰，不显示也不参加计算；范围放开后回来。
    numbered : bool
        峰号是人定的（改过、对齐过或套用来的），重新找峰时照旧；否则总是按位置从 1 编。
    explored : tuple of (float, float)
        拟合之后只改了分析范围时，以前分析过的各段 x：这些地方的峰照旧，只在新露出来的地方找。为空时整段重新找。
    """

    peaks: tuple[Peak, ...] = ()
    removed: tuple[float, ...] = ()
    anchors: tuple[tuple[float, float], ...] = ()
    background: Background | None = None
    quality: Quality | None = None
    fitted: bool = False
    stale: bool = True
    outside: tuple[Peak, ...] = ()
    numbered: bool = False
    explored: tuple[tuple[float, float], ...] = ()

    def peak(self, number: int) -> Peak | None:
        """按峰号取峰。"""
        return next((peak for peak in self.peaks if peak.number == number), None)


@dataclass(frozen=True)
class Measured:
    """
    一个峰的测量结果，原单位；宽度和面积按显示坐标的横轴计（对数横轴时是数量级）。量不出的为 NaN。

    *base* 是这个峰的基线在 *left*、*right* 两端的值。*riding* 是骑在几号峰上，没有时为 None；骑着的峰的面积
    不算在下面那个峰里。同一个峰在有的样品里骑着、有的不骑，所以它自己怎么量和骑不骑无关，各样品才能比较。
    """

    position: float
    height: float
    width: float
    area: float
    left: float
    right: float
    base: tuple[float, float]
    riding: int | None = None


# ══════════════════════════════════════════════
# 一、曲线
# ══════════════════════════════════════════════
def make_curve(x: np.ndarray, y: np.ndarray, settings: Settings) -> Curve:
    """
    整理一条曲线。

    Raises
    ------
    PeaksError
        数据是复数；x 来回变化，或同一个 x 有几个不同的值；有效点不到 5 个。
    """
    if np.iscomplexobj(x) or np.iscomplexobj(y):
        raise PeaksError('error.complex')
    finite = np.isfinite(x) & np.isfinite(y)
    low, high = settings.span
    inside = finite & (x >= (-math.inf if low is None else low)) & (x <= (math.inf if high is None else high))
    usable = inside & ((x > 0) | (not settings.log_x)) & ((y > 0) | (not settings.log_y))
    rows = np.flatnonzero(usable)
    if rows.size < 5:
        raise PeaksError('error.few_points', count=int(rows.size))
    step = np.diff(x[rows])
    if not ((step > 0).all() or (step < 0).all()):
        raise PeaksError('error.x_order')
    rows = rows if step[0] > 0 else rows[::-1]
    x, y = x[rows].astype(np.float64), y[rows].astype(np.float64)
    return Curve(x, y, np.log10(x) if settings.log_x else x, np.log10(y) if settings.log_y else y, rows,
                 int(inside.sum() - usable.sum()), settings.log_x, settings.log_y)


def prefers_log(x: np.ndarray) -> bool:
    """横轴是否更适合取对数：全为正，跨度超过 30 倍，而且取对数后点的间隔更均匀。"""
    x = np.sort(x[np.isfinite(x)])
    if x.size < 5 or x[0] <= 0 or x[-1] < 30 * x[0]:
        return False
    def uneven(values: np.ndarray) -> float:
        step = np.diff(values)
        return float(np.std(step) / np.mean(step)) if np.mean(step) > 0 else math.inf
    return uneven(np.log10(x)) < uneven(x)


# ══════════════════════════════════════════════
# 二、寻峰
# ══════════════════════════════════════════════
@dataclass(frozen=True)
class Found:
    """一处找到的峰；*top* 为 False 的是肩峰。*rise* 是突出度，肩峰为 0。"""

    x: float
    down: bool
    top: bool
    width: float = math.nan
    rise: float = 0.0


def finding(settings: Settings) -> Settings:
    """
    只留下影响寻峰的设置，其余换成固定值；两份设置的结果相等时，找到的峰也一样。

    自动基线（arPLS、SNIP）只看曲线就能定，所以先扣掉再找，斜坡上的峰才不会漏。上下都有峰时自动基线反过来要靠峰来定，不扣。
    """
    subtracted = settings.baseline in ('arpls', 'snip') and settings.direction != 'both'
    return replace(settings, mode='measure', measure_baseline=settings.baseline if subtracted else 'zero', fit_baseline='zero',
                   broadest=settings.broadest if subtracted else 20.0, shape='gaussian', weights='equal')


def find(curve: Curve, settings: Settings, base: np.ndarray | None = None) -> tuple[list[Found], list[Found]]:
    """按设置找峰，返回 ``(选中的, 可能是峰的)``，都按 x 排。*base* 是要先扣掉的基线，原单位。"""
    if base is not None:
        curve = replace(curve, v=curve.v - curve.display(base))
    chosen: list[Found] = []
    maybe: list[Found] = []
    line = np.interp(curve.u, *_ends(curve.u, curve.v)) if settings.direction == 'both' else None
    for down in {'up': (False,), 'down': (True,), 'both': (False, True)}[settings.direction]:
        direction = 'down' if down else 'up'
        details = peak_details(curve.v, x=curve.u, direction=direction, height=settings.height)
        tops = [Found(curve.to_x(float(place)), down, True, float(width), float(rise))
                for place, width, rise in zip(details.peaks, details.table[:, 3], details.prominence)]
        weak = [Found(curve.to_x(float(place)), down, True) for place in details.weak]
        if line is not None:                    # 两种都找时，两个峰之间的谷不能当成向下的峰；正负交替的信号峰离直线可以很近
            def stands(item: Found) -> bool:
                index = curve.nearest(item.x)
                return (line[index] - curve.v[index] if down else curve.v[index] - line[index]) >= 0.2 * item.rise
            tops, weak = [item for item in tops if stands(item)], []
        chosen += tops
        maybe += weak
        if line is not None:                    # 峰的两脚必然向另一边拱，两种都找时不看肩峰
            continue
        side = [Found(curve.to_x(float(place)), down, False, float(width))
                for place, width in shoulders(curve.v, x=curve.u, direction=direction, height=settings.height)]
        if settings.shoulders:
            chosen += side
        else:
            maybe += side
    if settings.count is not None and len(chosen) > settings.count:
        ranked = sorted(chosen, key=lambda item: -item.rise)
        chosen, maybe = ranked[:settings.count], maybe + ranked[settings.count:]
    taken = {item.x for item in chosen}
    return (sorted(chosen, key=lambda item: item.x),
            sorted({item.x: item for item in maybe if item.x not in taken}.values(), key=lambda item: item.x))


def _ends(u: np.ndarray, v: np.ndarray) -> tuple[list[float], list[float]]:
    """
    两端各取几个点平均，得到端点直线。

    取的点数够把噪声压到全幅的 1% 就行，最多 3%：取多了，紧挨着端点的峰会把它抬高。
    """
    noise = float(np.median(np.abs(np.diff(v, 2)))) / (0.6745 * math.sqrt(6))
    needed = (100 * noise / (float(np.ptp(v)) or 1.0)) ** 2
    few = int(np.clip(math.ceil(needed), 3 if u.size >= 100 else 1, max(1, u.size // 33)))
    return [float(u[:few].mean()), float(u[-few:].mean())], [float(v[:few].mean()), float(v[-few:].mean())]


def snapped(curve: Curve, x: float, reach: float, down: bool) -> float:
    """在 *x* 左右 *reach* （显示坐标）以内找峰顶；没有像样的峰时取最高（最低）点，那一点在边上时就用 *x* 本身。"""
    center = curve.to_u(x)
    found = peaks(curve.v, x=curve.u, direction='down' if down else 'up', height=0, h=3,
                  windows=[(center - reach, center + reach)])[0]
    if np.isfinite(found):
        return curve.to_x(float(found))
    inside = np.flatnonzero(np.abs(curve.u - center) <= reach)
    if inside.size >= 3:
        best = int(np.argmin(curve.v[inside]) if down else np.argmax(curve.v[inside]))
        if 0 < best < inside.size - 1:
            return float(curve.x[inside[best]])
    return float(curve.x[curve.nearest(x)])


# ══════════════════════════════════════════════
# 三、基线
# ══════════════════════════════════════════════
def base_curve(curve: Curve, kind: str, settings: Settings, anchors: Sequence[tuple[float, float]]) -> np.ndarray | None:
    """事先定好的基线，原单位；``feet``、``zero`` 和参加拟合的背景没有，返回 None。"""
    if kind == 'anchors':
        usable = [point for point in anchors if point[1] > 0 or not curve.log_y]        # 对数纵轴上画不出的点不用
        return _through(curve, usable or default_anchors(curve))
    if kind not in ('arpls', 'snip'):
        return None
    points = max(3.0, settings.broadest / 100 * curve.u.size)
    if settings.direction == 'both':
        return _original(curve, _outside_peaks(curve, settings, max(1.0, (points / 2) ** 4)))
    sign = -1.0 if settings.direction == 'down' else 1.0
    if kind == 'snip':
        found = library_baseline(sign * curve.v, x=curve.u, algorithm='snip', half_window=max(1, round(points)))
    else:                                       # arPLS 的 lam 和弯曲尺度（点数）的四次方成正比
        found = library_baseline(sign * curve.v, x=curve.u, algorithm='arpls', lam=max(1.0, (points / 2) ** 4))
    return _original(curve, sign * found)


def _through_points(v: np.ndarray, weight: np.ndarray, lam: float) -> np.ndarray:
    """只经过 *weight* 不为 0 的点的光滑曲线；点多时先并点，理由见 `~plotlib.operators.core` 里 arPLS 的说明。"""
    from scipy import sparse
    from scipy.sparse.linalg import spsolve
    count, lam = _blocks(v.size, lam)
    whole = v.size // count
    mass = weight[:whole * count].reshape(-1, count).sum(axis=1)
    level = (weight * v)[:whole * count].reshape(-1, count).sum(axis=1) / np.maximum(mass, 1)
    if np.count_nonzero(mass) < 2:
        mass[[0, -1]], level[[0, -1]] = 1, v[[0, -1]]
    unit = sparse.csr_array(sparse.eye_array(whole))
    bend = unit[:-2] - 2 * unit[1:-1] + unit[2:]
    found = spsolve((sparse.diags_array(mass / count) + lam * (bend.T @ bend)).tocsc(), mass / count * level)
    return _spread(np.asarray(found), count, v.size)


def _outside_peaks(curve: Curve, settings: Settings, lam: float) -> np.ndarray:
    """
    上下都有峰时的自动基线，显示坐标：挖掉各峰两脚之间的点，其余的点用光滑曲线连起来。

    arPLS 和 SNIP 都假设峰只朝一边，另一边的峰会把基线拖过去，所以这里不用它们。
    """
    weight = np.ones(curve.u.size)
    chosen, _ = find(curve, settings)
    for down in (False, True):
        at = [curve.to_u(item.x) for item in chosen if item.down == down]
        if at:
            table = peak_details(curve.v, x=curve.u, at=at, direction='down' if down else 'up', search=False).table
            for left, right in table[:, 5:7]:
                weight[(curve.u > left) & (curve.u < right)] = 0
    return _through_points(curve.v, weight, lam)


def _original(curve: Curve, v: np.ndarray) -> np.ndarray:
    """显示坐标的纵轴数值 → 原单位。"""
    return 10 ** v if curve.log_y else v


def default_anchors(curve: Curve) -> tuple[tuple[float, float], ...]:
    """手动基线起步的两个点：两端附近的平均。"""
    places, levels = _ends(curve.u, curve.v)
    return tuple((curve.to_x(u), 10 ** v if curve.log_y else v) for u, v in zip(places, levels))


def _through(curve: Curve, points: Sequence[tuple[float, float]]) -> np.ndarray:
    """穿过各点的基线：两个点是直线，三个以上是不会过冲的光滑曲线；首末点之外保持水平。"""
    from scipy.interpolate import PchipInterpolator
    known = {}
    for x, y in points:
        u, v = curve.to_u(x), float(curve.display(np.array([y]))[0])
        if math.isfinite(u) and math.isfinite(v):
            known[u] = v
    if not known:
        return np.zeros(curve.u.size)
    u, v = np.array(sorted(known)), np.array([known[key] for key in sorted(known)])
    inside = np.clip(curve.u, u[0], u[-1])
    return _original(curve, np.interp(inside, u, v) if u.size < 3 else PchipInterpolator(u, v)(inside))


# ══════════════════════════════════════════════
# 四、测量
# ══════════════════════════════════════════════
def measure(curve: Curve, state: SampleState, settings: Settings) -> dict[int, Measured]:
    """
    按测量模式的基线量各峰，按峰号给出。

    范围通常是两脚之间，越过基线的部分不要。零和手动取的基线是人明确定下的，范围就一直到曲线回到基线，或到相邻峰的谷底，
    拖得很长的尾巴也算进去；自动基线不往外延，免得把没扣干净的背景算进来。骑在宽峰上的窄峰见 `Measured`。
    """
    result: dict[int, Measured] = {}
    kind = settings.measure_baseline
    base = base_curve(curve, kind, settings, state.anchors)
    lifted = curve.v if base is None or curve.log_y else curve.y - base
    for down in (False, True):
        own = [peak for peak in state.peaks if peak.down == down and math.isfinite(curve.to_u(peak.x))]
        if not own:
            continue
        spans = [None if peak.span is None or not curve.x[0] <= peak.span[0] < curve.x[curve.nearest(peak.x)] < peak.span[1]
                 else (curve.to_u(peak.span[0]), curve.to_u(peak.span[1])) for peak in own]          # 包不住峰的范围不用
        def measured(limits: list[tuple[float, float] | None]) -> PeakDetails:
            return peak_details(lifted, x=curve.u, at=[curve.to_u(peak.x) for peak in own], bounds=limits,
                                direction='down' if down else 'up', baseline='feet' if kind == 'feet' else 'zero',
                                search=False)
        details = measured(spans)
        if kind != 'feet' and not curve.log_y:
            wider = _to_baseline(curve.u, -lifted if down else lifted, [curve.nearest(peak.x) for peak in own],
                                 details, spans, kind in ('zero', 'anchors'))
            details = details if wider == spans else measured(wider)
        whole = {}
        for peak, row, line, parent in zip(own, details.table, details.baselines, details.parents):
            if not np.isfinite(row[1]):
                continue
            index, left, right = int(row[0]), int(np.argmin(np.abs(curve.u - row[5]))), int(np.argmin(np.abs(curve.u - row[6])))
            if kind == 'feet':
                floor = _original(curve, np.interp(curve.u, line[[0, 2]], line[[1, 3]]))
            else:
                floor = base if base is not None else np.zeros(curve.u.size)
            ends = float(floor[left]), float(floor[right])
            place, bounds = curve.to_x(float(row[1])), (float(curve.x[left]), float(curve.x[right]))
            if curve.log_y:                     # 位置和范围在对数图上定，高度、宽度、面积回到原单位量
                height, width, area = _on_linear(curve, floor, index, left, right)
            else:
                height, width, area = float(row[2]), float(row[3]), float(row[4])
            whole[peak.number] = area
            result[peak.number] = Measured(place, height, width, area, *bounds, ends,
                                           own[parent].number if parent >= 0 else None)
        for number in whole if curve.log_y else ():             # 线性纵轴时库里已经减过
            parent = result[number].riding
            if parent is not None and parent in whole:
                result[parent] = replace(result[parent], area=result[parent].area - whole[number])
    return result


def _to_baseline(u: np.ndarray, signal: np.ndarray, tops: list[int], details: PeakDetails,
                 spans: list[tuple[float, float] | None], extend: bool) -> list[tuple[float, float] | None]:
    """
    从已知的基线量起时各峰的范围：越过基线的部分不要；*extend* 时，两脚处还高出基线就接着往外，到回到基线或相邻峰的谷底为止。
    骑在宽峰上的窄峰不动。

    *signal* 已经扣掉基线，峰总是向上；*tops* 是各峰在哪一点。人工定的范围不动；不用改的留 None。
    """
    result = list(spans)
    for place, (top, row, span, parent) in enumerate(zip(tops, details.table, spans, details.parents)):
        if span is not None or parent >= 0 or not np.isfinite(row[5:7]).all() or signal[top] <= 0:
            continue
        feet = [int(np.argmin(np.abs(u - end))) for end in row[5:7]]
        ends = list(feet)
        near = max(1, (feet[1] - feet[0]) // 20)
        for side, step in enumerate((-1, 1)):
            if extend:
                ends[side] = _outward(signal, top, ends[side], step, near, tops)
            total = np.cumsum(signal[np.arange(top, ends[side] + step, step)])
            if total.max() - total[-1] > 0.005 * total.max():       # 走到了基线另一边，退回来
                ends[side] = top + step * int(np.argmax(total))
        if ends != feet and ends[0] < top < ends[1]:
            result[place] = float(u[ends[0]]), float(u[ends[1]])
    return result


def _outward(signal: np.ndarray, top: int, foot: int, step: int, near: int, tops: list[int]) -> int:
    """从峰脚往外走到信号回到基线（峰高的 0.2%）或相邻峰的谷底；*near* 个点平均后再比，免得停在噪声上。"""
    others = [other for other in tops if (other - foot) * step > 0]
    edge = min(others, key=lambda other: abs(other - top)) if others else 0 if step < 0 else signal.size - 1
    path = np.arange(foot, edge + step, step)
    if others:
        path = path[:int(np.argmin(signal[path])) + 1]
    sums = np.concatenate([[0.0], np.cumsum(signal[path])])
    count = np.minimum(np.arange(path.size) + near, path.size)
    level = (sums[count] - sums[:path.size]) / (count - np.arange(path.size))
    low = np.flatnonzero(level <= 0.002 * signal[top])
    return int(path[low[0]] if low.size else path[-1])


def _on_linear(curve: Curve, floor: np.ndarray, top: int, left: int, right: int) -> tuple[float, float, float]:
    """在原单位的纵轴上量高度、半高宽和面积；有一侧降不到半高时宽度为 NaN。"""
    lifted = curve.y - floor
    height = float(lifted[top])
    ends = []
    for step, stop in ((-1, left), (1, right)):
        side = np.arange(top, stop + step, step)
        below = np.flatnonzero(lifted[side] / height <= 0.5) if height else np.empty(0, dtype=int)
        if not below.size:
            ends.append(math.nan)
            continue
        after, before = side[below[0]], side[below[0] - 1]
        share = (lifted[before] - height / 2) / (lifted[before] - lifted[after])
        ends.append(float(curve.u[before] + share * (curve.u[after] - curve.u[before])))
    part = slice(left, right + 1)
    return height, ends[1] - ends[0], float(np.trapezoid(lifted[part], curve.u[part]))


# ══════════════════════════════════════════════
# 五、拟合
# ══════════════════════════════════════════════
@dataclass(frozen=True)
class FitJob:
    """一条曲线的拟合任务：带齐所需的数据，可以放到别的线程算。"""

    sample: int
    curve: Curve
    state: SampleState
    base: np.ndarray | None
    background: str | None
    weights: str
    extra: bool = field(default=False)

    def run(self, stopped: Callable[[], bool] | None = None) -> SampleState:
        """
        拟合，返回新的状态；*extra* 时先在残差最大的地方补一个峰。*stopped* 返回 True 时尽快停下，结果不算收敛。

        Raises
        ------
        PeaksError, plotlib.PlotlibError
            没有峰，或数据、参数不能拟合。
        """
        state = self.state
        if self.extra:
            state = with_residual_peak(self.curve, state, self.base, self.weights)
        models = [peak.model for peak in state.peaks]
        if not models:
            raise PeaksError('error.no_peaks')
        assert all(model is not None for model in models), '拟合前要先估计初值'
        result = fit_peaks(self.curve.y, x=self.curve.x, peaks=[self._raised(peak) for peak in state.peaks],
                           background=state.background, base=self.base, log_x=self.curve.log_x, weights=self.weights, stopped=stopped)
        return fitted_state(state, result)


    def _raised(self, peak: Peak) -> PeakModel:
        """高度为 0 的峰（上次拟合压到了 0）给一点高度，方向按 *peak* 的，否则看不出朝哪边。"""
        assert peak.model is not None
        if peak.model.values['height'] or 'height' in peak.model.fixed:
            return peak.model
        little = 1e-3 * float(np.ptp(self.curve.y))
        return replace(peak.model, values={**peak.model.values, 'height': -little if peak.down else little})


def with_models(curve: Curve, state: SampleState, base: np.ndarray | None, settings: Settings) -> SampleState:
    """给还没有模型的峰和背景估计初值；已经有的保持原样。"""
    background = settings.fit_baseline if settings.fit_baseline in FITTED_BASELINES else None
    known = [peak for peak in state.peaks if peak.model is not None]
    new = [peak for peak in state.peaks if peak.model is None]
    floor = state.background if state.background is not None and state.background.kind == background else None
    if not new:
        if floor is None and background is not None and state.peaks:
            _, floor = start_peaks(curve.y, x=curve.x, at=[peak.x for peak in state.peaks], shape='gaussian',
                                   background=background, base=base, log_x=curve.log_x, weights=settings.weights,
                                   widths=[peak_features(peak.model)['width'] for peak in known if peak.model],
                                   downward=[peak.down for peak in state.peaks])
        return replace(state, background=floor)
    done = np.zeros(curve.x.size) if base is None else base.copy()
    for peak in known:
        assert peak.model is not None
        done += peak_curve(curve.x, peak.model, log_x=curve.log_x)
    if known and floor is not None:
        done += background_curve(curve.x, floor, log_x=curve.log_x)
    models, found = start_peaks(curve.y, x=curve.x, at=[peak.x for peak in new], shape=settings.shape,
                                background=None if known and floor is not None else background, base=done,
                                log_x=curve.log_x, weights=settings.weights, widths=[peak.width for peak in new],
                                downward=[peak.down for peak in new])
    made = {peak.number: model for peak, model in zip(new, models)}
    return replace(state, background=floor if known and floor is not None else found,
                   peaks=tuple(replace(peak, model=made.get(peak.number, peak.model)) for peak in state.peaks))


def kept_span(span: tuple[float, float] | None, x: float) -> tuple[float, float] | None:
    """峰挪到 *x* 之后，原来定的积分范围还包得住就留着，否则恢复自动。"""
    return span if span is not None and span[0] < x < span[1] else None


def _natural(name: str, value: float) -> bool:
    """形状参数停在这个边界上是不是正常结果：纯高斯、纯洛伦兹，或退化成 Debye、Cole-Cole。"""
    return name == 'mix' or name in ('alpha', 'beta') and value == 1


def fitted_state(state: SampleState, result: PeakFit) -> SampleState:
    """把拟合结果写回状态。"""
    numbers = [peak.number for peak in state.peaks]
    quality = Quality(result.r_squared, result.rmse, result.points, result.parameters, result.converged,
                      dict(zip(numbers, result.errors)), result.background_errors,
                      frozenset((numbers[owner], name) for owner, name in result.bounded
                                if owner >= 0 and not _natural(name, result.peaks[owner].values[name])),
                      frozenset(name for owner, name in result.bounded if owner < 0 and name != 'offset'))
    moved = tuple(replace(peak, x=model.values['position'], model=model, span=kept_span(peak.span, model.values['position']))
                  for peak, model in zip(state.peaks, result.peaks))
    return replace(state, peaks=tuple(sorted(moved, key=lambda peak: peak.x)), background=result.background,
                   quality=quality, fitted=True)


def model_curves(curve: Curve, state: SampleState, base: np.ndarray | None,
                 x: np.ndarray | None = None) -> tuple[np.ndarray, dict[int, np.ndarray], np.ndarray]:
    """
    当前参数画出的 ``(背景, 各峰, 总和)``，原单位；各峰不含背景。

    给了 *x* 时在这些位置算，好画出光滑的曲线；固定基线按线性插值。
    """
    places = curve.x if x is None else x
    floor = np.zeros(places.size)
    if base is not None:
        floor = base.copy() if x is None else np.interp([curve.to_u(value) for value in places], curve.u, base)
    if state.background is not None:
        floor = floor + background_curve(places, state.background, log_x=curve.log_x)
    parts = {peak.number: peak_curve(places, peak.model, log_x=curve.log_x)
             for peak in state.peaks if peak.model is not None}
    return floor, parts, floor + sum(parts.values(), np.zeros(places.size))


def with_residual_peak(curve: Curve, state: SampleState, base: np.ndarray | None, weights: str) -> SampleState:
    """在残差最大的一段隆起处补一个峰，峰形同最近的峰。"""
    _, _, total = model_curves(curve, state, base)
    left = (curve.y - total) * _weights(curve.y, weights)       # 和拟合用同样的权重看残差
    down = bool(state.peaks) and all(peak.down for peak in state.peaks)
    signal = -left if down else left
    details = peak_details(signal, x=curve.u, height=0)
    if details.peaks.size:
        best = int(np.nanargmax(details.prominence))
        u, width = float(details.peaks[best]), float(details.table[best, 3])
    else:
        u, width = float(curve.u[int(np.argmax(signal))]), math.nan
    place = curve.to_x(u)
    if not math.isfinite(width):
        width = float(np.ptp(curve.u)) / 12
    near = min(state.peaks, key=lambda peak: abs(curve.to_u(peak.x) - u), default=None)
    shape = near.model.shape if near is not None and near.model is not None else 'gaussian'
    (model,), _ = start_peaks(curve.y, x=curve.x, at=[place], shape=shape, base=total, log_x=curve.log_x,
                              weights=weights, widths=[width], downward=[down])
    number = max((peak.number for peak in (*state.peaks, *state.outside)), default=0) + 1
    peak = Peak(number, place, down, 'manual', width, None, model)
    return replace(state, peaks=tuple(sorted((*state.peaks, peak), key=lambda item: item.x)))
