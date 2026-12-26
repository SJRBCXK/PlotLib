"""分析文档：一份数据集、共用设置、每个样品的峰，以及撤销历史。不导入 Qt。

重新寻峰时保留人工增删与调整。仅改变分析范围时，已拟合的峰可暂存到范围外，
放宽范围后恢复峰号及参数。旧拟合质量不再适用于新区间，需重新拟合。
每个动作先算好新状态，再作为一步记进历史；出错时文档不变。
"""

import math
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace

import numpy as np

from plotlib import DataSet, PlotlibError
from plotlib.operators.peak_fitting import PeakModel, peak_features, peak_shapes

from . import analysis
from .analysis import Curve, FitJob, Found, Measured, Peak, SampleState, Settings
from .texts import PeaksError

_REFIND = {'x', 'y', 'log_x', 'log_y', 'span', 'direction', 'height', 'count', 'shoulders'}     # 改了要重新找峰
_MODELS = {'x', 'y', 'log_x', 'fit_baseline', 'weights', 'span', 'broadest'}                       # 改了拟合就过时
_HISTORY = 200
_LAST_NUMBER = 999          # 峰参数表的行数等于最大的峰号


@dataclass(frozen=True)
class _Snapshot:
    settings: Settings
    states: dict[int, SampleState]


class Document:
    """
    一份数据集的寻峰和拟合。

    Parameters
    ----------
    dataset : DataSet
        要分析的数据，不会被修改。
    name : str
        数据集的名字，用于标题和结果的名字。

    Raises
    ------
    PeaksError
        没有样品，或没有一个样品有两个以上通道。

    Attributes
    ----------
    settings : Settings
        所有样品共用的设置。
    samples : tuple of int
        能分析的样品号，按数据集里的次序。
    """

    def __init__(self, dataset: DataSet, name: str):
        self.dataset = dataset.ensure_updated()
        self.name = name
        positions = dataset.column_positions
        self._channels: dict[int, list[int]] = {}
        for sample, channel in positions:
            self._channels.setdefault(sample, []).append(channel)
        self.samples = tuple(sample for sample, channels in self._channels.items() if len(channels) > 1)
        if not self.samples:
            raise PeaksError('error.no_samples')
        self._now = _Snapshot(self._first_settings(), {})
        self._undo: list[_Snapshot] = []
        self._redo: list[_Snapshot] = []
        self._merging: object = None
        self._curves: dict[int, tuple[Settings, Curve | PeaksError]] = {}
        self._found: dict[int, tuple[Settings, tuple[list[Found], list[Found]]]] = {}
        self._bases: dict[int, tuple[object, np.ndarray | None]] = {}
        self._measured: dict[int, tuple[object, dict[int, Measured]]] = {}
        self.exported: _Snapshot | None = None

    # ── 数据集 ──
    @property
    def settings(self) -> Settings:
        return self._now.settings

    def channels(self) -> dict[int, str]:
        """能选的通道号和标题：各样品都有的那些。"""
        shared = set.intersection(*(set(self._channels[sample]) for sample in self.samples))
        first = self.samples[0]
        return {channel: str(self.dataset.units[self.dataset.column_positions[first, channel]])
                for channel in sorted(shared)}

    def sample_name(self, sample: int) -> str:
        """样品的名字。"""
        return str(self.dataset.names[self.dataset.column_positions[sample, self._channels[sample][0]]])

    def title(self, channel: int | str) -> str:
        """通道的标题；行序号没有标题。"""
        return 'index' if channel == 'index' else self.channels().get(int(channel), '')

    def raw(self, sample: int, channel: int | str) -> np.ndarray:
        """一个样品的一个通道，全部行。"""
        if channel == 'index':
            return np.arange(self.dataset.data.shape[0], dtype=np.float64)
        return self.dataset.data[:, self.dataset.column_positions[sample, int(channel)]]

    def _first_settings(self) -> Settings:
        channels = list(self.channels())
        x: int | str = channels[0] if len(channels) > 1 else 'index'
        return self._default_settings(x, channels[1] if len(channels) > 1 else channels[0])

    def _default_settings(self, x: int | str, y: int) -> Settings:
        """这两个通道的默认设置；横轴取不取对数看数据。"""
        log_x = x != 'index' and analysis.prefers_log(self.raw(self.samples[0], x))
        settings = Settings(x=x, y=y, log_x=log_x)      # type: ignore[arg-type]
        return replace(settings, **_shape_defaults(log_x))

    # ── 当前结果 ──
    def curve(self, sample: int) -> Curve:
        """
        整理好的曲线。

        Raises
        ------
        PeaksError
            这个样品的数据不能分析。
        """
        settings = self.settings
        key = Settings(x=settings.x, y=settings.y, log_x=settings.log_x, log_y=settings.log_y, span=settings.span)
        known = self._curves.get(sample)
        if known is None or known[0] != key:
            try:
                found: Curve | PeaksError = analysis.make_curve(self.raw(sample, settings.x), self.raw(sample, settings.y), key)
            except PeaksError as exc:
                found = exc
            known = self._curves[sample] = key, found
        if isinstance(known[1], PeaksError):
            raise known[1].with_traceback(None)         # 同一个异常反复抛，回溯会越积越长
        return known[1]

    def whole(self, sample: int) -> Curve:
        """
        返回不受分析区间限制的曲线，沿用当前通道、刻度和有效点规则，供画布显示选区外的数据。

        Raises
        ------
        PeaksError
            这个样品的数据不能分析。
        """
        settings = self.settings
        if settings.span == (None, None):
            return self.curve(sample)
        return analysis.make_curve(self.raw(sample, settings.x), self.raw(sample, settings.y),
                                   replace(settings, span=(None, None)))

    def problem(self, sample: int) -> PeaksError | None:
        """这个样品为什么不能分析；能分析时为 None。"""
        try:
            self.curve(sample)
        except PeaksError as exc:
            return exc
        return None

    def candidates(self, sample: int) -> tuple[list[Found], list[Found]]:
        """自动找到的 ``(选中的, 可能是峰的)``。"""
        key = analysis.finding(self.settings)
        known = self._found.get(sample)
        if known is None or known[0] != key:
            base = self.base(sample) if key.baseline != 'zero' else None
            known = self._found[sample] = key, analysis.find(self.curve(sample), key, base)
        return known[1]

    def state(self, sample: int) -> SampleState:
        """
        这个样品当前的峰；设置变过时先重新找，拟合模式下补上初值。这两步是推出来的，不进历史。

        Raises
        ------
        PeaksError
            这个样品的数据不能分析。
        """
        state = self._now.states.get(sample, SampleState())
        curve = self.curve(sample)
        if state.stale:
            state = self._refound(sample, curve, state)
        if self.settings.mode == 'fit':
            state = self._modelled(sample, curve, state)
        self._now.states[sample] = state
        return state

    def _modelled(self, sample: int, curve: Curve, state: SampleState) -> SampleState:
        kind = self.settings.fit_baseline
        wanted = kind if kind in analysis.FITTED_BASELINES else None
        ready = (state.background.kind if state.background is not None else None) == wanted or not state.peaks
        if ready and all(peak.model is not None for peak in state.peaks):
            return state
        return analysis.with_models(curve, state, self.base(sample, state), self.settings)

    def _refound(self, sample: int, curve: Curve, state: SampleState) -> SampleState:
        """
        换掉自动的峰，保留人工的；和人工的峰（现在的位置，或自动找到时的位置）、删掉的位置重合的不要。

        人工的峰不在分析范围里时先收起来。峰号是人定的时候，人工的峰和还在原处的自动峰保持原号，新找到的往后编。
        拟合之后只改了范围时（`SampleState.explored` 不为空），自动的峰也这样保留，只在没分析过的地方找新的。
        """
        fitted = bool(state.explored)
        held = [peak for peak in (*state.peaks, *state.outside) if fitted or peak.source == 'manual']
        kept = [peak for peak in held if curve.x[0] <= peak.x <= curve.x[-1]]
        near = self._near(curve)
        busy = [(curve.to_u(place), near) for place in (*(peak.x for peak in kept), *state.removed)]
        busy += [(curve.to_u(peak.origin), max(near, 0.25 * peak.width if math.isfinite(peak.width) else 0)) for peak in kept]
        new = [Peak(0, item.x, item.down, 'auto', item.width, origin=item.x) for item in self.candidates(sample)[0]
               if not any(abs(curve.to_u(item.x) - place) <= reach for place, reach in busy)
               and not any(low <= item.x <= high for low, high in state.explored)]
        if state.numbered:
            old = [] if fitted else [peak for peak in state.peaks if peak.source == 'auto']
            last = max((peak.number for one in (state, *self._now.states.values()) for peak in (*one.peaks, *one.outside)),
                       default=0)                           # 别的样品用过的号也避开，免得不同的峰排到同一行
            taken: set[int] = set()
            for place, peak in enumerate(kept):         # 收起来的峰回来时，它的号可能已经被用掉
                if peak.number in taken:
                    last += 1
                    kept[place] = replace(peak, number=last)
                taken.add(kept[place].number)
            for place, peak in enumerate(new):
                same = min((other for other in old if other.down == peak.down and math.isfinite(curve.to_u(other.origin))), default=None,
                           key=lambda other: abs(curve.to_u(other.origin) - curve.to_u(peak.x)))
                if same is not None and abs(curve.to_u(same.origin) - curve.to_u(peak.x)) <= max(near, 0.25 * peak.width):
                    old.remove(same)
                if same is not None and same not in old and same.number not in taken:
                    number = same.number
                else:
                    number = last = last + 1
                taken.add(number)
                new[place] = replace(peak, number=number)
            peaks = _sorted([*kept, *new])
        else:
            peaks = _numbered([*kept, *new])
        return replace(state, peaks=peaks, stale=False,
                       outside=tuple(peak for peak in held if not curve.x[0] <= peak.x <= curve.x[-1]),
                       quality=None, fitted=fitted)

    def _near(self, curve: Curve) -> float:
        """两个位置多近算同一处：全长的 0.4%，至少一个半点距。"""
        return max(0.004 * float(np.ptp(curve.u)), 1.5 * float(np.median(np.diff(curve.u))))

    def maybe(self, sample: int) -> list[Found]:
        """可能是峰、还没有采用的位置；拟合后改了范围时，新达到标准但没有自动加进来的也算。"""
        curve, state = self.curve(sample), self.state(sample)
        near = 2 * self._near(curve)
        busy = [curve.to_u(peak.x) for peak in state.peaks]
        chosen, weak = self.candidates(sample)
        if state.explored:
            gone = [curve.to_u(place) for place in state.removed]
            weak = sorted([*weak, *(item for item in chosen if not any(abs(curve.to_u(item.x) - place) <= near for place in gone))],
                          key=lambda item: item.x)
        return [item for item in weak
                if not any(abs(curve.to_u(item.x) - place) <= near for place in busy)]

    def base(self, sample: int, state: SampleState | None = None) -> np.ndarray | None:
        """当前模式下事先定好的基线，原单位；没有时为 None。"""
        settings = self.settings
        state = self._now.states.get(sample, SampleState()) if state is None else state
        curve = self.curve(sample)
        # 两种方向都找时，自动基线要先找峰，所以影响寻峰的设置也算
        key = (curve, settings.baseline, settings.broadest, settings.direction, state.anchors,
               analysis.finding(settings) if settings.direction == 'both' else None)
        known = self._bases.get(sample)
        if known is None or known[0] != key:
            known = self._bases[sample] = key, analysis.base_curve(curve, settings.baseline, settings, state.anchors)
        return known[1]

    def measured(self, sample: int) -> dict[int, Measured]:
        """各峰的测量结果，按峰号。"""
        settings, state, curve = self.settings, self.state(sample), self.curve(sample)
        key = (curve, settings.measure_baseline, settings.broadest, settings.direction, state.anchors,
               analysis.finding(settings) if settings.direction == 'both' else None,
               tuple((peak.number, peak.x, peak.down, peak.span) for peak in state.peaks))
        known = self._measured.get(sample)
        if known is None or known[0] != key:
            known = self._measured[sample] = key, analysis.measure(curve, state, settings)
        return known[1]

    def values(self, sample: int) -> dict[int, dict[str, float]]:
        """各峰在当前模式下的数值：测量结果，或模型的参数和换算量。"""
        if self.settings.mode == 'measure':
            return {number: {name: getattr(found, name) for name in analysis.MEASURES}
                    for number, found in self.measured(sample).items()}
        return {peak.number: self._timed({**peak_features(peak.model), **peak.model.values})
                for peak in self.state(sample).peaks if peak.model is not None}

    def errors(self, sample: int) -> dict[int, dict[str, float]]:
        """拟合的标准误差，按峰号，各量和 `values` 的单位相同；没有有效的拟合时为空。"""
        quality = self.state(sample).quality
        return {} if quality is None else {number: self._timed(own) for number, own in quality.errors.items()}

    @property
    def time_unit(self) -> tuple[float, str]:
        """松弛时间换算成秒要乘的数和单位；横轴标题里认不出频率单位时不换算，单位写成 ``1/(2π·标题)``。"""
        title = self.title(self.settings.x)
        found = re.search(r'(?<![A-Za-z])([mkKMGT]?)[Hh][Zz](?![A-Za-z])', title)
        if found is None:
            return 1.0, f'1/(2π·{title})'
        return 1 / {'m': 1e-3, '': 1.0, 'k': 1e3, 'K': 1e3, 'M': 1e6, 'G': 1e9, 'T': 1e12}[found[1]], 's'

    def _timed(self, values: Mapping[str, float]) -> dict[str, float]:
        return {name: value * self.time_unit[0] if name == 'tau' else value for name, value in values.items()}

    # ── 历史 ──
    def _commit(self, settings: Settings, states: dict[int, SampleState], merge: object = None) -> None:
        """记下一步。连续两步的 *merge* 相同时并成一步，拖动时用。"""
        if merge is None or merge != self._merging:
            self._undo.append(_Snapshot(self._now.settings, dict(self._now.states)))
            del self._undo[:-_HISTORY]
        self._merging = merge
        self._redo.clear()
        self._now = _Snapshot(settings, states)

    def _put(self, sample: int, state: SampleState, merge: object = None) -> None:
        self._commit(self.settings, {**self._now.states, sample: state}, merge)

    def end_merge(self) -> None:
        """拖动结束，之后的动作另起一步。"""
        self._merging = None

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    def undo(self) -> None:
        """撤销一步。"""
        if self._undo:
            self._redo.append(self._now)
            self._now = self._undo.pop()
            self._merging = None

    def redo(self) -> None:
        """重做一步。"""
        if self._redo:
            self._undo.append(self._now)
            self._now = self._redo.pop()
            self._merging = None

    @property
    def unsaved(self) -> bool:
        """有没有动过、又还没输出过的结果。"""
        return bool(self._undo) and self._now is not self.exported

    def mark_exported(self) -> None:
        """当前结果已经输出。"""
        self.exported = self._now

    # ── 设置 ──
    def change(self, merge: object = None, **changes) -> None:
        """
        改设置。影响找峰的会让各样品重新找，只影响拟合的让拟合结果过时。
        自动基线也影响找峰，但已经拟合过的样品不因为换了基线或模式就重新找，免得丢掉拟合好的峰。
        改范围时，拟合过的峰也保留：范围外的收起来，放开后带着参数回来，只在以前没分析过的地方找新的峰。

        换峰形时，各样品里还是原来那种峰形的峰一起换。横轴改成对数或线性时，峰形和拟合基线换成适合的默认值；换了通道就丢掉原来的峰。
        横轴不全为正时不能用幂律背景：直接选它会报错，因为换横轴、换范围造成的则改用直线。

        Raises
        ------
        PeaksError
            选了幂律背景，而横轴不全为正。文档不变。
        """
        old = self.settings
        if 'x' in changes and 'log_x' not in changes:
            x = changes['x']
            changes['log_x'] = x != 'index' and analysis.prefers_log(self.raw(self.samples[0], x))
        settings = replace(old, **changes)
        if settings.log_x != old.log_x:
            settings = replace(settings, **{key: value for key, value in _shape_defaults(settings.log_x).items()
                                            if key not in changes})
        if settings.fit_baseline.startswith('power') and not self._all_positive(settings):
            if 'fit_baseline' in changes:
                raise PeaksError('error.power_x')
            settings = replace(settings, fit_baseline='linear')
        if settings == old:
            return
        changed = {name for name in vars(old) if getattr(old, name) != getattr(settings, name)}
        other_base = analysis.finding(settings) != analysis.finding(old)
        states = dict(self._now.states)
        for sample, state in states.items():
            if changed & {'x', 'y'}:
                state = SampleState()
            elif 'log_x' in changed:            # 宽度的单位变了，模型不能留
                def blank(peaks: tuple[Peak, ...]) -> tuple[Peak, ...]:
                    return tuple(replace(peak, model=None, width=math.nan, span=None if peak.span is None or (
                        settings.log_x and peak.span[0] <= 0) else peak.span) for peak in peaks)
                state = replace(state, stale=True, background=None, quality=None, fitted=False, peaks=blank(state.peaks),
                                outside=blank(state.outside), explored=())
            else:
                if changed & _REFIND == {'span'} and state.fitted and (state.explored or not state.stale):
                    low, high = old.span
                    state = replace(state, stale=True, explored=(*state.explored, (
                        -math.inf if low is None else low, math.inf if high is None else high)))
                elif changed & _REFIND or other_base and not state.fitted:
                    state = replace(state, stale=True, explored=())
                if changed & (_REFIND | _MODELS):
                    state = replace(state, quality=None)
                if 'shape' in changed:          # 还是原来那种峰形的一起换，单独改过的不动；收起来的也换
                    peaks, outside = (tuple(peak if peak.model is None or peak.model.shape != old.shape else
                                            replace(peak, model=_reshaped(peak.model, settings.shape)) for peak in some)
                                      for some in (state.peaks, state.outside))
                    state = replace(state, outside=outside)
                    state = state if peaks == state.peaks else replace(state, peaks=peaks, quality=None)
            states[sample] = state
        self._commit(settings, states, merge)

    def reset_settings(self) -> None:
        """除了 X、Y 通道，共用设置（包括模式）都恢复默认，算一步；各样品的人工修改照 `change` 的规则保留。"""
        self.change(**vars(self._default_settings(self.settings.x, self.settings.y)))

    def _all_positive(self, settings: Settings) -> bool:
        """按 *settings* 取的横轴是不是都大于 0；不能分析的样品不管。"""
        if settings.log_x:
            return True
        for sample in self.samples:
            try:
                curve = analysis.make_curve(self.raw(sample, settings.x), self.raw(sample, settings.y), settings)
            except PeaksError:
                continue
            if curve.x[0] <= 0:
                return False
        return True

    # ── 改一个样品的峰 ──
    def add_peak(self, sample: int, x: float, *, snap: float | None = None, down: bool | None = None,
                 width: float = math.nan) -> int:
        """
        加一个峰，返回峰号。

        *snap* 是吸附的范围（显示坐标），省略时就放在离 *x* 最近的点上。*down* 省略时按设置，两种都找时看曲线朝哪边鼓。
        """
        curve, state = self.curve(sample), self.state(sample)
        if not math.isfinite(curve.to_u(x)):
            raise PeaksError('error.outside')
        if down is None:
            down = self.settings.direction == 'down' or self.settings.direction == 'both' and _hollow(curve, x)
        place = analysis.snapped(curve, x, snap, down) if snap else float(curve.x[curve.nearest(x)])
        near = self._near(curve)
        for peak in state.peaks:                # 已经有了：不重复加
            if abs(curve.to_u(peak.x) - curve.to_u(place)) <= near and peak.down == down:
                return peak.number
        number = max((peak.number for peak in state.peaks), default=0) + 1
        removed = tuple(old for old in state.removed if abs(curve.to_u(old) - curve.to_u(place)) > 2 * near)
        state = replace(state, removed=removed, quality=None,
                        peaks=_sorted((*state.peaks, Peak(number, place, down, 'manual', width, origin=place))))
        self._put(sample, _renumbered(state) if self._natural(sample) else state)
        return next(peak.number for peak in self.state(sample).peaks if peak.x == place or abs(
            curve.to_u(peak.x) - curve.to_u(place)) <= near)

    def _natural(self, sample: int) -> bool:
        """峰号是不是按位置顺排的；人工编过号就不再自动重排。"""
        state = self.state(sample)
        return not state.numbered and [peak.number for peak in state.peaks] == list(range(1, len(state.peaks) + 1))

    def remove_peaks(self, sample: int, numbers: Iterable[int]) -> None:
        """删掉几个峰，自动的以后也不再找出来。"""
        state, gone = self.state(sample), set(numbers)
        dropped = [peak for peak in state.peaks if peak.number in gone]
        if not dropped:
            return
        natural = self._natural(sample)
        state = replace(state, peaks=tuple(peak for peak in state.peaks if peak.number not in gone), quality=None,
                        removed=(*state.removed, *(place for peak in dropped for place in dict.fromkeys((peak.x, peak.origin))
                                                   if math.isfinite(place))))
        self._put(sample, _renumbered(state) if natural else state)

    def move_peak(self, sample: int, number: int, x: float, *, height: float | None = None, merge: object = None) -> None:
        """把峰挪到 *x*，超出曲线时停在两端；拟合模式下可以同时改高度。挪过的峰算人工的。"""
        if not math.isfinite(x):
            raise PeaksError('error.number')
        curve = self.curve(sample)
        x = min(max(x, float(curve.x[0])), float(curve.x[-1]))
        if self.settings.mode == 'measure':
            x = float(curve.x[curve.nearest(x)])

        def moved(peak: Peak) -> Peak:
            model = peak.model
            if model is not None:
                values = {**model.values, 'position': x}
                if height is not None and height != 0:
                    values['height'] = height
                model = replace(model, values=values)
            return replace(peak, x=x, span=analysis.kept_span(peak.span, x), model=model, source='manual')
        self._edit(sample, number, moved, merge)

    def set_span(self, sample: int, number: int, span: tuple[float, float] | None, merge: object = None) -> None:
        """定积分范围，两端要把峰顶包在里面；None 恢复自动。"""
        if span is not None:
            curve, peak = self.curve(sample), self.state(sample).peak(number)
            if peak is None:
                return
            index = curve.nearest(peak.x)
            low, high = curve.nearest(min(span)), curve.nearest(max(span))
            low, high = min(low, index - 1), max(high, index + 1)
            if low < 0 or high >= curve.x.size:
                raise PeaksError('error.span')
            span = float(curve.x[low]), float(curve.x[high])
        self._edit(sample, number, lambda peak: replace(peak, span=span, source='manual' if span else peak.source), merge,
                   refit=False)

    def set_value(self, sample: int, number: int, name: str, value: float, merge: object = None) -> None:
        """
        改模型的一个参数，超出允许范围时取边界。

        Raises
        ------
        PeaksError
            不是有限数；位置不在曲线范围内；宽度不是正数。
        """
        if not math.isfinite(value):
            raise PeaksError('error.number')
        if name == 'position':
            curve = self.curve(sample)
            if not curve.x[0] <= value <= curve.x[-1]:
                raise PeaksError('error.outside')
        if name == 'width' and value <= 0:
            raise PeaksError('error.width')

        def changed(peak: Peak) -> Peak:
            assert peak.model is not None
            low, high = peak_shapes()[peak.model.shape].limits.get(name, (-math.inf, math.inf))
            model = replace(peak.model, values={**peak.model.values, name: min(max(value, low), high)})
            down = value < 0 if name == 'height' and value else peak.down
            place = model.values['position']
            return replace(peak, model=model, x=place, source='manual', down=down, span=analysis.kept_span(peak.span, place))
        self._edit(sample, number, changed, merge)

    def set_fixed(self, sample: int, number: int, name: str, fixed: bool) -> None:
        """拟合时固定或放开一个参数。"""
        def changed(peak: Peak) -> Peak:
            assert peak.model is not None
            names = peak.model.fixed | {name} if fixed else peak.model.fixed - {name}
            return replace(peak, model=replace(peak.model, fixed=names), source='manual')
        self._edit(sample, number, changed)

    def set_shape(self, sample: int, numbers: Iterable[int], shape: str) -> None:
        """换峰形，位置、高度和宽度沿用。"""
        chosen, state = set(numbers), self.state(sample)

        def changed(peak: Peak) -> Peak:
            if peak.number not in chosen or peak.model is None or peak.model.shape == shape:
                return peak
            return replace(peak, model=_reshaped(peak.model, shape), source='manual')
        peaks = tuple(changed(peak) for peak in state.peaks)
        if peaks != state.peaks:
            self._put(sample, replace(state, peaks=peaks, quality=None))

    def set_background_value(self, sample: int, name: str, value: float) -> None:
        """改背景的一个参数。"""
        state = self.state(sample)
        if state.background is None or not math.isfinite(value) or name == 'scale' and value <= 0:
            raise PeaksError('error.number')
        self._put(sample, replace(state, quality=None, background=replace(
            state.background, values={**state.background.values, name: value})))

    def set_background_fixed(self, sample: int, name: str, fixed: bool) -> None:
        """拟合时固定或放开背景的一个参数。"""
        state = self.state(sample)
        if state.background is not None:
            names = state.background.fixed | {name} if fixed else state.background.fixed - {name}
            self._put(sample, replace(state, quality=None, background=replace(state.background, fixed=names)))

    def set_number(self, sample: int, number: int, new: int) -> None:
        """改峰号；新号已经有峰用时两个对换。"""
        if not 1 <= new <= _LAST_NUMBER:
            raise PeaksError('error.peak_number', last=_LAST_NUMBER)
        state = self.state(sample)
        if new == number or state.peak(number) is None:
            return
        swap = {number: new, new: number}
        quality = state.quality
        if quality is not None:
            quality = replace(quality, errors={swap.get(key, key): own for key, own in quality.errors.items()},
                              bounded=frozenset((swap.get(key, key), name) for key, name in quality.bounded))
        self._put(sample, replace(state, quality=quality, numbered=True, peaks=tuple(
            replace(peak, number=swap.get(peak.number, peak.number)) for peak in state.peaks)))

    def _edit(self, sample: int, number: int, change, merge: object = None, refit: bool = True) -> None:
        """改一个峰；*refit* 为 True 时拟合结果过时。"""
        state = self.state(sample)
        peaks = _sorted(change(peak) if peak.number == number else peak for peak in state.peaks)
        if peaks != state.peaks:
            self._put(sample, replace(state, peaks=peaks, quality=None if refit else state.quality), merge)

    def reset(self, sample: int) -> None:
        """清掉这个样品的全部人工修改和拟合，回到自动结果；手动基线的点保留。"""
        self._put(sample, SampleState(anchors=self.state(sample).anchors))

    # ── 手动基线 ──
    def anchors(self, sample: int) -> tuple[tuple[float, float], ...]:
        """手动基线的点；还没有放过时是两端起步的两个。"""
        return self._now.states.get(sample, SampleState()).anchors or analysis.default_anchors(self.curve(sample))

    def set_anchors(self, sample: int, anchors: Sequence[tuple[float, float]], merge: object = None) -> None:
        """
        换掉手动基线的全部点。

        Raises
        ------
        PeaksError
            纵轴取对数时有不为正的点。
        """
        if self.settings.log_y and any(y <= 0 for _, y in anchors):
            raise PeaksError('error.anchor_log')
        self._put(sample, replace(self.state(sample), anchors=tuple(sorted(anchors)), quality=None), merge)

    # ── 成批 ──
    def copy_to_all(self, sample: int, *, snap: bool = True) -> list[int]:
        """
        把这个样品的峰套用到其他样品，峰号照旧；返回数据不能分析、跳过的样品号。

        各样品原来的峰都换掉。*snap* 时，每个峰先在原位置左右半个峰宽内找自己的峰顶，找不到就留在原位置。
        手动基线的点按横轴位置照搬，高度取各样品自己曲线上的值。
        """
        source, first = self.state(sample), self.curve(sample)
        widths = {number: values.get('width', math.nan) for number, values in self.values(sample).items()}
        states, skipped = dict(self._now.states), []
        for other in self.samples:
            if other == sample:
                continue
            if self.problem(other) is not None:
                skipped.append(other)
                continue
            curve = self.curve(other)
            peaks = []
            for peak in source.peaks:
                if not curve.x[0] <= peak.x <= curve.x[-1]:
                    continue
                width = widths.get(peak.number, math.nan)
                width = width if math.isfinite(width) else peak.width if math.isfinite(peak.width) else 10 * self._near(curve)
                place = _own_top(curve, peak, width / 2) if snap else None
                x = peak.x if place is None else place
                peaks.append(replace(peak, x=x, source='manual', width=width, span=None, origin=math.nan,
                                     model=None if peak.model is None else replace(
                                         peak.model, values={**peak.model.values, 'position': x})))
            anchors = tuple((x, float(curve.y[curve.nearest(x)])) for x, _ in source.anchors
                            if first.x[0] <= x <= first.x[-1] and math.isfinite(curve.to_u(x)))
            state = SampleState(peaks=_sorted(peaks), anchors=anchors, stale=False, numbered=True,
                                removed=tuple(item.x for item in self.candidates(other)[0]))
            states[other] = self._rescaled(curve, other, state) if self.settings.mode == 'fit' else state
        states[sample] = replace(source, numbered=True)
        self._commit(self.settings, states)
        return skipped

    def _rescaled(self, curve: Curve, sample: int, state: SampleState) -> SampleState:
        """套用来的模型换成这个样品自己的高度和背景，形状参数和固定标记沿用。"""
        blank = replace(state, peaks=tuple(replace(peak, model=None) for peak in state.peaks), background=None)
        if not blank.peaks:
            return blank
        started = analysis.with_models(curve, blank, self.base(sample, blank), self.settings)
        peaks = []
        for peak, new in zip(state.peaks, started.peaks):
            assert new.model is not None
            if peak.model is None:
                peaks.append(new)
                continue
            keep = {} if 'height' not in peak.model.fixed else {'height': peak.model.values['height']}
            peaks.append(replace(peak, model=replace(peak.model, values={
                **peak.model.values, 'height': new.model.values['height'], **keep})))
        source = started.background
        return replace(started, peaks=tuple(peaks), background=source)

    def match_numbers(self, sample: int) -> None:
        """
        其他样品的峰按位置对到这个样品，换成同样的峰号。

        一一配对，距离以两个峰里较宽的半高宽为单位，超过它的不配。不配的代价和刚好够得着一样大，所以位置相同的总是先配上。
        没配上的接着往后编。
        """
        from scipy.optimize import linear_sum_assignment
        wanted, states = self.state(sample), dict(self._now.states)
        target = self.curve(sample)
        for other in self.samples:
            if other == sample or self.problem(other) is not None:
                continue
            state, curve = self.state(other), self.curve(other)
            if not state.peaks or not wanted.peaks:
                continue
            own, goals = self._widths(other), self._widths(sample)
            cost = np.array([[min(abs(curve.to_u(peak.x) - target.to_u(goal.x)) / max(own[peak.number], goals[goal.number]), 1.0)
                              if peak.down == goal.down else 1.0 for goal in wanted.peaks] for peak in state.peaks])
            pairs = {int(row): wanted.peaks[column].number for row, column in zip(*linear_sum_assignment(cost))
                     if cost[row, column] < 1}
            spare = max(peak.number for peak in wanted.peaks)
            swap = {}
            for row, peak in enumerate(state.peaks):
                if row not in pairs:
                    spare += 1
                swap[peak.number] = pairs.get(row, spare)
            quality = state.quality
            if quality is not None:
                quality = replace(quality, errors={swap[key]: own for key, own in quality.errors.items()},
                                  bounded=frozenset((swap[key], name) for key, name in quality.bounded))
            states[other] = replace(state, quality=quality, numbered=True, peaks=tuple(
                replace(peak, number=swap[peak.number]) for peak in state.peaks))
        states[sample] = replace(wanted, numbered=True)
        if states != self._now.states:
            self._commit(self.settings, states)

    def _widths(self, sample: int) -> dict[int, float]:
        """各峰的半高宽，按峰号；量不出的用找峰时的估计，至少是全长的 2%。"""
        least, values = 0.02 * float(np.ptp(self.curve(sample).u)), self.values(sample)
        found = {}
        for peak in self.state(sample).peaks:
            known = (values.get(peak.number, {}).get('width', math.nan), peak.width)
            found[peak.number] = max([least, *(width for width in known[:1 if math.isfinite(known[0]) else 2]
                                              if math.isfinite(width))])
        return found

    # ── 拟合 ──
    def fit_job(self, sample: int, *, extra: bool = False) -> FitJob:
        """
        一个样品的拟合任务；*extra* 时先按残差补一个峰。

        Raises
        ------
        PeaksError
            数据不能分析，或还没有峰。
        """
        curve, state = self.curve(sample), self.state(sample)
        if not state.peaks:
            raise PeaksError('error.no_peaks')
        kind = self.settings.fit_baseline
        return FitJob(sample, curve, state, self.base(sample, state),
                      kind if kind in analysis.FITTED_BASELINES else None, self.settings.weights, extra)

    def accept(self, results: dict[int, SampleState]) -> None:
        """收下拟合结果，几个样品一起算一步。"""
        if results:
            self._commit(self.settings, {**self._now.states, **results})


def _shape_defaults(log_x: bool) -> dict[str, str]:
    """新加的峰和拟合基线的默认值：对数横轴当作介电谱。"""
    return ({'shape': 'cole_cole', 'fit_baseline': 'power_constant'} if log_x
            else {'shape': 'gaussian', 'fit_baseline': 'linear'})


def _sorted(peaks: Iterable[Peak]) -> tuple[Peak, ...]:
    return tuple(sorted(peaks, key=lambda peak: peak.x))


def _numbered(peaks: Iterable[Peak]) -> tuple[Peak, ...]:
    """按位置从 1 编号。"""
    return tuple(replace(peak, number=number) for number, peak in enumerate(_sorted(peaks), start=1))


def _renumbered(state: SampleState) -> SampleState:
    return replace(state, peaks=_numbered(state.peaks))


def _hollow(curve: Curve, x: float) -> bool:
    """曲线在 *x* 附近是向下凹的谷，还是向上鼓。"""
    index, reach = curve.nearest(x), max(2, curve.u.size // 40)
    part = curve.v[max(index - reach, 0):index + reach + 1]
    return bool(part.size > 2 and curve.v[index] < (part[0] + part[-1]) / 2)


def _own_top(curve: Curve, peak: Peak, reach: float) -> float | None:
    """这条曲线在 *peak* 附近自己的峰顶；没有时为 None。"""
    from plotlib.operators.peak_finding import peaks
    center = curve.to_u(peak.x)
    found = float(peaks(curve.v, x=curve.u, direction='down' if peak.down else 'up', height=0,
                        windows=[(center - reach, center + reach)])[0])
    return curve.to_x(found) if math.isfinite(found) else None


def _reshaped(model: PeakModel, shape: str) -> PeakModel:
    """换一种峰形，位置、高度、半高宽尽量不变。"""
    width, limits = peak_features(model)['width'], peak_shapes()[shape].limits
    defaults = {'width': width, 'mix': 0.5, 'skew': 0.0, 'beta': 0.9, 'alpha': float(np.clip(1.144 / width, 0.4, 0.95))}
    values = {'position': model.values['position'], 'height': model.values['height']}
    for name in peak_shapes()[shape].parameters:
        low, high = limits.get(name, (-math.inf, math.inf))
        values[name] = min(max(model.values.get(name, defaults[name]), low), high)
    return PeakModel(shape, values, frozenset(model.fixed & set(values)))


def run_jobs(jobs: Iterable[FitJob]) -> tuple[dict[int, SampleState], dict[int, Exception]]:
    """依次拟合，返回 ``(成功的, 失败的)``；一个样品失败不影响别的。"""
    done: dict[int, SampleState] = {}
    failed: dict[int, Exception] = {}
    for job in jobs:
        try:
            done[job.sample] = job.run()
        except (PeaksError, PlotlibError, np.linalg.LinAlgError) as exc:
            failed[job.sample] = exc
    return done, failed
