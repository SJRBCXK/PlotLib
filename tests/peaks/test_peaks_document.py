"""寻峰程序的分析文档和结果数据集：找峰、人工修改的保留、撤销、成批动作、拟合，不需要界面。"""

import math
import traceback

import numpy as np
import pytest

from plotlib import DataSet, run_operation, select
from plotlib_peaks import analysis, results
from plotlib_peaks.document import Document, run_jobs
from plotlib_peaks.texts import PeaksError

T = np.linspace(0, 100, 1001)
F = np.logspace(-1, 7, 101)


def bump(x: np.ndarray, center: float, height: float, sigma: float) -> np.ndarray:
    return height * np.exp(-(x - center) ** 2 / (2 * sigma ** 2))


def dataset(curves: dict[int, tuple[np.ndarray, np.ndarray]], x_title: str = 't (s)', y_title: str = 'V') -> DataSet:
    """每个样品 X、Y 两列，样品号照给。"""
    data = DataSet()
    data.data = np.column_stack([column for pair in curves.values() for column in pair])
    data.names = [f'S{sample}' for sample in curves for _ in range(2)]
    data.units = [x_title, y_title] * len(curves)
    data.sample_idx = [sample for sample in curves for _ in range(2)]
    data.father_idx = data.initial_idx = [None] * len(data.names)       # type: ignore[assignment]
    data.father_idx, data.initial_idx = list(data.father_idx), list(data.initial_idx)
    return data.update_attributes()


def shifted() -> Document:
    """两个峰的位置随样品慢慢移动，5 号样品多一个小峰，9 号样品没有数据。"""
    curves = {}
    for sample, move in ((3, 0.0), (5, 1.0), (7, 2.0)):
        curves[sample] = T, bump(T, 30 + move, 4, 2) + bump(T, 60 - move, 2 + move, 3) + (sample == 5) * bump(T, 12, 0.5, 1)
    curves[9] = T, np.full(T.size, np.nan)
    return Document(dataset(curves), 'demo')


def places(document: Document, sample: int) -> dict[int, float]:
    return {peak.number: round(peak.x, 1) for peak in document.state(sample).peaks}


def test_manual_edits_survive_new_settings_and_undo():
    """改设置只换掉自动的峰：加的、改过范围的、删掉的都保留；拖动并成一步，撤销能一直退到开头。"""
    document = shifted()
    assert document.samples == (3, 5, 7, 9) and places(document, 5) == {1: 12, 2: 31, 3: 59}
    assert not document.settings.log_x and not document.can_undo
    assert document.add_peak(5, 80) == 4 and document.add_peak(5, 80.1) == 4            # 同一处不重复加
    document.set_span(5, 2, (25, 40))
    document.remove_peaks(5, [3])
    assert places(document, 5) == {1: 12, 2: 31, 3: 80}
    document.change(height=20.0)                    # 小峰不够高了；删掉的 59 也不再回来
    assert places(document, 5) == {1: 31, 2: 80} and document.state(5).peaks[0].span == (25, 40)
    assert places(document, 3) == {1: 30, 2: 60}
    document.change(height=1.0)
    assert places(document, 5) == {1: 12, 2: 31, 3: 80}

    steps = 0
    for x in (30.0, 29.0, 28.0):
        document.move_peak(3, 1, x, merge=('peak', 1))
    document.end_merge()
    assert places(document, 3)[1] == 28 and places(document, 7)[1] == 32
    document.undo()
    assert places(document, 3)[1] == 30
    document.redo()
    assert places(document, 3)[1] == 28 and document.unsaved
    while document.can_undo:
        document.undo()
        steps += 1
    assert steps == 6 and places(document, 5) == {1: 12, 2: 31, 3: 59} and not document.unsaved
    with pytest.raises(PeaksError) as caught:
        document.curve(9)
    assert caught.value.key == 'error.few_points' and document.problem(3) is None


def test_moved_parked_and_numbered_peaks_stay_put():
    """改设置重新找峰：挪走的峰原处不再冒出一个，删掉也不回来；范围外的人工峰收起来、放开后原样回来；人定的峰号不重排。"""
    y = bump(T, 30, 4, 2) + bump(T, 60, 3, 2)
    document = Document(dataset({0: (T, y), 1: (T, bump(T, 60, 3, 2)), 2: (T, bump(T, 30, 4, 2) + bump(T, 45, 1, 2))}), 'keep')
    document.move_peak(0, 1, 34)
    document.change(height=2.0)
    assert places(document, 0) == {1: 34, 2: 60}
    document.remove_peaks(0, [1])
    document.change(height=1.0)
    assert places(document, 0) == {1: 60}
    document.set_span(0, 1, (52, 70))
    document.add_peak(0, 85)
    document.change(span=(0.0, 50.0))
    assert places(document, 0) == {}
    document.change(span=(None, None))
    assert places(document, 0) == {1: 60, 2: 85} and document.state(0).peaks[0].span == (52, 70)

    document = Document(dataset({0: (T, y), 1: (T, bump(T, 60, 3, 2)), 2: (T, bump(T, 30, 4, 2) + bump(T, 45, 1, 2))}), 'keep')
    document.match_numbers(0)
    wanted = {0: {1: 30, 2: 60}, 1: {2: 60}, 2: {1: 30, 3: 45}}
    for changes in ({}, {'height': 2.0}, {'height': 40.0}, {'height': 1.0}):
        document.change(**changes)
        found = {sample: places(document, sample) for sample in wanted}
        if changes == {'height': 40.0}:                         # 45 处的不够高了
            assert found == {**wanted, 2: {1: 30}}
        else:
            assert found == wanted
    x = T * 1.2 - 20                                            # 换成对数横轴后，不为正的峰不在了，其余的号不变
    signs = Document(dataset({0: (x, bump(x, -5, 3, 1) + bump(x, 50, 4, 2))}), 'signs')
    signs.set_number(0, 2, 7)
    signs.change(log_x=True)
    assert places(signs, 0) == {7: 50}

    document.change(count=1)                                    # 最多一个：留最高的
    assert places(document, 0) == {1: 30}


def test_fitted_peaks_survive_a_new_range():
    """仅调整范围时保留已拟合的峰号与参数，重新纳入的旧区间和首次探索的区间分别处理。"""
    curve = bump(T, 20, 3, 2) + bump(T, 33, 0.03, 0.6) + bump(T, 45, 4, 2) + bump(T, 55, 2, 2) + bump(T, 85, 1, 2)
    document = Document(dataset({0: (T, curve), 1: (T, curve)}), 'range')
    document.change(mode='fit', span=(10.0, 70.0))
    states, failed = run_jobs([document.fit_job(0)])
    assert not failed and places(document, 0) == {1: 20, 2: 45, 3: 55}
    document.accept(states)
    document.remove_peaks(0, [3])
    document.set_value(0, 1, 'width', 7.5)                      # 看得出有没有被换成初值
    document.set_value(0, 2, 'width', 6.5)

    def widths() -> dict[float, float]:
        return {round(peak.x): round(peak.model.values['width'], 6) for peak in document.state(0).peaks if peak.model}
    for span, wanted in (((12.0, 68.0), {20: 7.5, 45: 6.5}), ((40.0, 60.0), {45: 6.5}), ((15.0, 30.0), {20: 7.5}),
                         ((10.0, 70.0), {20: 7.5, 45: 6.5})):
        document.change(span=span)
        assert widths() == wanted and document.state(0).fitted and document.state(0).quality is None, span
    document.change(span=(30.0, 36.0))                          # 收窄后小峰够高了：拟合过的地方只提示，不自动加
    assert widths() == {} and [round(item.x) for item in document.maybe(0)] == [33]
    document.change(span=(50.0, 60.0))
    assert document.maybe(0) == [] and places(document, 0) == {}        # 删掉的不提示
    document.change(span=(80.0, 95.0))                          # 没分析过的地方要找；删掉的 55 一直不回来
    assert list(widths()) == [85]
    document.change(span=(None, None))
    assert list(widths()) == [20, 45, 85] and widths()[20] == 7.5
    assert list(places(document, 1).values()) == [20, 45, 55, 85]       # 没拟合过的样品照常重新找
    document.change(span=(40.0, 60.0))
    assert list(widths()) == [45]
    document.change(shape='lorentzian')                         # 收起来的峰也跟着换峰形
    document.change(span=(None, None))
    assert {peak.model.shape for peak in document.state(0).peaks if peak.model} == {'lorentzian'}
    document.change(span=(40.0, 60.0))
    document.change(height=2.0)                                 # 换了找峰的条件：自动的重新找，人工改过的留着
    document.change(span=(None, None))
    assert not document.state(0).fitted and widths()[20] == 7.5


def test_reset_settings_and_whole_curve():
    """恢复默认只动共用设置，通道和人工的峰不变，算一步；范围太窄不能分析时，整条曲线仍取得到。"""
    document = Document(dataset({0: (F, 1 / F + bump(np.log10(F), 3, 1, 0.5))}, 'f (Hz)'), 'defaults')
    first = document.settings
    assert first.log_x and first.shape == 'cole_cole'
    document.add_peak(0, 1e5)
    document.change(mode='fit', log_x=False, log_y=True, span=(1.0, 1.01), count=3, weights='relative', shape='lorentzian')
    assert document.problem(0) is not None
    whole = document.whole(0)
    assert whole.x.size == F.size and whole.log_y and not whole.log_x
    document.reset_settings()
    assert document.settings == first and document.whole(0) is document.curve(0)
    assert any(peak.source == 'manual' for peak in document.state(0).peaks)
    document.undo()
    assert document.settings.count == 3


def test_peaks_can_be_measured_anywhere():
    """峰放在曲线上哪里、用哪种基线都能量；改位置、改对数横轴后包不住峰的范围恢复自动；改了设置不会拿到旧基线。"""
    x = T[::2]
    y = bump(x, 30, 4, 2) + bump(x, 60, 2, 3) + 0.2 + 0.01 * np.random.default_rng(0).standard_normal(x.size)
    document = Document(dataset({0: (x, y)}), 'any')
    for kind in analysis.MEASURE_BASELINES:
        document.change(measure_baseline=kind)
        for place in np.arange(2, 98, 1.6):
            document.move_peak(0, 1, float(place))
            assert 1 <= len(document.measured(0)) <= 2, (kind, place)
    document = Document(dataset({0: (T, bump(T, 30, 4, 2))}), 'span')
    document.set_span(0, 1, (28, 32))
    document.change(mode='fit')
    document.set_value(0, 1, 'position', 35)
    document.change(mode='measure')
    assert document.state(0).peaks[0].span is None and document.measured(0)[1].position == pytest.approx(35, abs=0.5)
    document.set_span(0, 1, (0, 50))
    document.change(log_x=True)
    assert document.measured(0)[1].left > 0

    wavy = 0.02 * T + bump(T, 30, 1, 1) - bump(T, 70, 0.5, 4)
    document = Document(dataset({0: (T, wavy)}), 'fresh')
    for changes in ({'direction': 'both', 'measure_baseline': 'arpls', 'height': 60.0}, {'height': 1.0}, {'broadest': 5.0},
                    {'direction': 'down'}, {'direction': 'up', 'broadest': 40.0}):
        document.change(**changes)
        document.measured(0)
        again = analysis.base_curve(document.curve(0), 'arpls', document.settings, ())
        np.testing.assert_array_equal(document.base(0), again)
        assert str(document.measured(0)) == str(analysis.measure(document.curve(0), document.state(0), document.settings))


def test_measurements_use_each_baseline():
    """五种基线量出来的峰高；两脚基线和扣掉的背景一致；对数纵轴上直线基线是幂律，高度仍按原单位。"""
    x, floor = T, 3 + 0.05 * T
    document = Document(dataset({0: (x, floor + bump(x, 50, 4, 2))}), 'one')
    for kind, wanted in (('feet', 4), ('zero', 4 + 5.5), ('arpls', 4), ('snip', 4), ('anchors', 4)):
        document.change(measure_baseline=kind)
        found = document.measured(0)[1]
        assert found.height == pytest.approx(wanted, rel=0.03), kind
        assert found.position == pytest.approx(50, abs=0.1), kind
        if kind != 'zero':
            assert found.width == pytest.approx(2 * 2.3548, rel=0.04) and found.area == pytest.approx(4 * 2 * 2.5066, rel=0.05), kind
    document.set_anchors(0, [(0, 3), (50, 7.5), (100, 8)])
    assert document.measured(0)[1].height == pytest.approx(2, rel=0.03)
    document.change(log_y=True)
    with pytest.raises(PeaksError) as caught:
        document.set_anchors(0, [(0, 3), (50, 0)])
    assert caught.value.key == 'error.anchor_log'
    document.change(log_y=False)
    document.set_anchors(0, [(0, -1), (100, 0)])            # 换成对数后画不出的点不用，退回两端
    document.change(log_y=True)
    assert document.measured(0)[1].height == pytest.approx(9.5 - 24 ** 0.5, rel=0.02)      # 对数图上直线的中点是几何平均
    document.change(log_y=False)
    document.set_anchors(0, [(0, 3), (50, 7.5), (100, 8)])
    document.set_span(0, 1, (45, 52))
    assert (document.measured(0)[1].left, document.measured(0)[1].right) == (45, 52)

    nested = Document(dataset({0: (T, bump(T, 50, 3, 12) + bump(T, 60, 1, 0.4))}), 'nested')
    nested.change(measure_baseline='zero')                  # 骑在宽峰上的窄峰只量自己那一段，不会延到宽峰的尾巴上
    for log_y, kind in ((False, 'zero'), (False, 'anchors'), (True, 'zero')):
        nested.change(log_y=log_y, measure_baseline=kind)
        wide, narrow = nested.measured(0)[1], nested.measured(0)[2]
        assert narrow.right < 63 and narrow.riding == 1 and wide.riding is None, (log_y, kind)
        assert narrow.height == pytest.approx(1 + 3 * math.exp(-100 / 288), rel=0.06), (log_y, kind)
        assert wide.area + narrow.area == pytest.approx(3 * 12 * 2.5066 + 0.4 * 2.5066, rel=0.01), (log_y, kind)
        assert wide.area < 3 * 12 * 2.5066 - 1, (log_y, kind)       # 窄峰那一段整个归窄峰

    tail = 3 * np.exp(-np.abs(T - 10) / np.where(T > 10, 12, 0.5)) - bump(T, 80, 1, 4)              # 陡升慢降，后面跟着一个负峰
    document = Document(dataset({0: (T, tail)}), 'tail')
    document.change(direction='both', measure_baseline='zero')
    first, second = document.measured(0)[1], document.measured(0)[2]
    assert first.height == pytest.approx(3, rel=0.03) and first.area == pytest.approx(37.5, rel=0.03)
    assert second.area == pytest.approx(-4 * 2.5066, rel=0.05) and second.left == pytest.approx(66, abs=3)

    law = 1e4 * F ** -0.6
    document = Document(dataset({0: (F, law * (1 + 3 * np.exp(-np.log10(F / 1e3) ** 2 / 0.18)))}, 'f (Hz)', 'loss'), 'log')
    assert document.settings.log_x
    document.change(log_y=True)
    found = document.measured(0)[1]
    assert found.position == pytest.approx(1e3, rel=0.1) and found.height == pytest.approx(3 * 1e4 * 1e3 ** -0.6, rel=0.12)

    both = Document(dataset({0: (T, 0.01 * T + bump(T, 30, 1, 2) - bump(T, 70, 2, 3)),
                             1: (T, bump(T, 2, 1, 0.5) - bump(T, 70, 0.3, 9)),             # 峰紧挨着起点
                             2: (T, bump(T, 40, 0.4, 3) - bump(T, 20, 1, 3) - bump(T, 60, 1, 3)),       # 正负交替
                             3: (T, bump(T, 40, 2, 5) + bump(T, 60, 2, 5))}), 'both')         # 两峰之间的谷不算
    both.change(direction='both', measure_baseline='arpls')
    assert [(round(peak.x), peak.down) for peak in both.state(0).peaks] == [(30, False), (70, True)]
    assert [round(found.height, 1) for found in both.measured(0).values()] == [1.0, -2.0]
    assert [(round(peak.x), peak.down) for peak in both.state(1).peaks] == [(2, False), (70, True)]
    assert analysis.default_anchors(both.curve(1))[0][1] == pytest.approx(0, abs=0.05)           # 端点不被它抬高
    assert [(round(peak.x), peak.down) for peak in both.state(2).peaks] == [(20, True), (40, False), (60, True)]
    assert [(round(peak.x), peak.down) for peak in both.state(3).peaks] == [(40, False), (60, False)]


def test_peaks_are_found_after_the_automatic_baseline():
    """陡坡上的峰没有自己的峰顶，扣掉自动基线后才找得到；换基线、换模式会重新找，但拟合好的样品保持原样。"""
    y = 40 * np.exp(-T / 25) + bump(T, 20, 1.5, 2) + bump(T, 70, 3, 2)
    document = Document(dataset({0: (T, y), 1: (T, y)}), 'slope')

    def where(sample: int) -> list[int]:
        return [round(peak.x) for peak in document.state(sample).peaks]

    assert where(0) == [70]
    document.change(measure_baseline='snip')
    assert where(0) == [20, 70]
    document.change(mode='fit')                     # 拟合用的是直线基线，不先扣
    assert where(0) == [70]
    document.change(fit_baseline='snip')
    results_, failed = run_jobs([document.fit_job(0)])
    document.accept(results_)
    fitted = places(document, 0)
    document.change(fit_baseline='linear')
    assert not failed and len(fitted) == 2 and places(document, 0) == fitted and where(1) == [70]
    assert document.state(0).quality is None

    document = Document(dataset({0: (T, bump(T, 50, 4, 3) - 0.1 * bump(T, 50, 4, 9))}), 'pure')
    document.change(mode='fit', shape='pseudo_voigt', fit_baseline='zero')
    document.accept(run_jobs([document.fit_job(0)])[0])
    quality = document.state(0).quality
    assert document.values(0)[1]['mix'] == 0 and quality is not None and not quality.bounded     # 纯高斯是正常结果，不标红


def test_copy_match_and_fit_all_samples():
    """套用时各样品找自己的峰顶、峰号照旧；按位置对齐峰号；全部拟合后参数正确，失败的样品说明原因。"""
    document = shifted()
    document.match_numbers(3)
    assert places(document, 5) == {3: 12, 1: 31, 2: 59} and places(document, 7) == {1: 32, 2: 58}
    document.remove_peaks(7, [1, 2])
    document.add_peak(7, 90)                        # 离得太远，不是同一个峰，另外编号
    document.match_numbers(3)
    assert places(document, 7) == {3: 90}
    document.undo()
    document.undo()
    document.undo()
    document.change(mode='fit')
    document.add_peak(3, 80)
    document.set_fixed(3, 3, 'position', True)
    assert document.copy_to_all(3) == [9]
    assert places(document, 5) == {1: 31, 2: 59, 3: 80} and places(document, 7) == {1: 32, 2: 58, 3: 80}
    document.change(height=0.5)                     # 重新找峰，套用时没有的 12 不会冒出来
    assert places(document, 5) == {1: 31, 2: 59, 3: 80}
    model = document.state(7).peaks[1].model
    assert model is not None and model.values['height'] == pytest.approx(4, rel=0.1)            # 高度换成自己的
    assert document.state(7).peaks[2].model is not None and 'position' in document.state(7).peaks[2].model.fixed   # type: ignore[union-attr]

    jobs = [document.fit_job(sample) for sample in (3, 5, 7)]
    done, failed = run_jobs(jobs)
    assert not failed
    before = document.state(5)
    document.accept(done)
    quality = document.state(7).quality
    assert quality is not None and quality.r_squared > 0.999 and set(quality.errors) == {1, 2, 3}
    values = document.values(7)
    assert values[2]['position'] == pytest.approx(58, abs=0.01) and values[2]['height'] == pytest.approx(4, rel=1e-3)
    document.undo()
    assert document.state(5) is before and document.state(7).quality is None        # 一次全部拟合是一步
    document.redo()

    document.set_value(5, 1, 'width', 9.0)
    assert document.state(5).quality is None and document.state(5).fitted and document.state(3).quality is not None
    document.set_shape(5, [2], 'lorentzian')
    document.change(shape='pseudo_voigt')           # 单独换过峰形的不跟着变
    assert [peak.model.shape for peak in document.state(5).peaks if peak.model] == ['pseudo_voigt', 'lorentzian', 'pseudo_voigt']
    with pytest.raises(PeaksError) as caught:
        document.set_value(5, 1, 'position', 1e4)
    assert caught.value.key == 'error.outside'
    document.remove_peaks(5, [1, 2, 3])
    with pytest.raises(PeaksError) as caught:
        document.fit_job(5)
    assert caught.value.key == 'error.no_peaks'


def test_residual_peak_and_directions():
    """从残差补峰：全是向下的峰时补向下的，按相对误差时小处的残差也算数；对齐峰号时只和同方向的配。"""
    document = Document(dataset({0: (T, -bump(T, 30, 4, 3) - bump(T, 60, 2, 3))}), 'down')
    document.change(direction='down', mode='fit', fit_baseline='zero')
    document.remove_peaks(0, [2])
    document.accept(run_jobs([document.fit_job(0, extra=True)])[0])
    assert places(document, 0) == {1: 30, 2: 60} and all(peak.down for peak in document.state(0).peaks)

    y = 0.01 + bump(T, 30, 100, 3) * (1 + 0.02 * np.sin(T)) + bump(T, 70, 0.05, 3)
    for weights, wanted in (('equal', False), ('relative', True)):
        document = Document(dataset({0: (T, y)}), 'small')
        document.change(mode='fit', fit_baseline='constant', weights=weights)
        found = run_jobs([document.fit_job(0, extra=True)])[0][0]
        assert any(abs(peak.x - 70) < 1 for peak in found.peaks) == wanted, weights

    y = bump(T, 30, 2, 2) - bump(T, 60, 2, 2)
    document = Document(dataset({0: (T, y), 1: (T, -y)}), 'signs')
    document.change(direction='both')
    document.match_numbers(0)
    assert places(document, 1) == {3: 30, 4: 60}


def test_dielectric_defaults_and_extra_peak():
    """频率谱默认用对数横轴、Cole-Cole 和幂律加常数；没有找到的第二个峰能从残差补上，拟合后还原松弛强度和时间。"""
    def loss(center: float, strength: float, alpha: float) -> np.ndarray:
        return -(strength / (1 + (1j * F / center) ** alpha)).imag
    y = loss(2e4, 4, 0.9) + loss(4e5, 5, 0.75) + 1.5 * F ** -0.3 + 0.2
    document = Document(dataset({0: (F, y)}, 'Frequency (Hz)', 'tan d'), 'loss')
    settings = document.settings
    assert settings.log_x and (settings.shape, settings.fit_baseline) == ('cole_cole', 'power_constant')
    document.change(mode='fit')
    assert len(document.state(0).peaks) == 1
    for extra in (False, True):
        done, failed = run_jobs([document.fit_job(0, extra=extra)])
        assert not failed
        document.accept(done)
    values = document.values(0)
    assert [round(values[number]['strength'], 2) for number in sorted(values, key=lambda n: values[n]['position'])] == [4, 5]
    first = min(values.values(), key=lambda own: own['position'])
    assert first['tau'] == pytest.approx(1 / (2 * math.pi * 2e4), rel=1e-3)
    for title, seconds in (('f (kHz)', 1e-3), ('Frequency/MHz', 1e-6)):         # 频率带前缀时，时间仍是秒
        other = Document(dataset({0: (F, y)}, title, 'tan d'), 'unit')
        other.change(mode='fit')
        table = results.peak_table(other)
        own = other.values(0)[1]
        assert table.units[table.units.index('tau (s)')] and own['tau'] == pytest.approx(
            seconds / (2 * math.pi * own['position']), rel=1e-6)
    document.change(log_x=False)                    # 介电峰形不能用在线性横轴
    assert document.settings.shape == 'gaussian' and all(peak.model and peak.model.shape == 'gaussian'
                                                         for peak in document.state(0).peaks)


def test_results_are_plain_datasets():
    """三种结果的样品号、行、标题和数值；能直接接着算；拟合模式附误差；曲线的行和原数据对得上。"""
    document = shifted()
    document.match_numbers(3)
    table = results.peak_table(document)
    assert table.num_samples == 3 and table.units[:7] == ['peak', 't (s)', 'height(V)', 'FWHM(t (s))', '∫(V)d(t (s))',
                                                          'left(t (s))', 'right(t (s))']
    assert table.data.shape == (3, 21) and sorted(set(table.sample_idx)) == [3, 5, 7]
    heights = table.data[:, [table.column_positions[sample, 2] for sample in (3, 5, 7)]]
    np.testing.assert_allclose(heights, [[4, 4, 4], [2, 3, 4], [np.nan, 0.5, np.nan]], rtol=0.02)
    assert run_operation(select(table, 'height(V)'), 'reduce', how='max').num_samples == 3
    trend = results.summary_by_peak(document)
    assert trend.sample_idx[::7] == [1, 2, 3] and trend.names[::7] == ['P1', 'P2', 'P3']
    np.testing.assert_allclose(trend.data[:, :2], [[3, 30], [5, 31], [7, 32]], atol=0.01)

    made = [results.result(document, kind) for kind in ('peaks', 'summary', 'curves')]     # 9 号没有数据，三种结果都不含它
    assert [sorted(set(item.dataset.sample_idx)) for item in made] == [[3, 5, 7], [1, 2, 3], [3, 5, 7]]
    assert made[1].dataset.data[:, 0].tolist() == [3, 5, 7] and [item.same_samples for item in made] == [True, False, True]
    document.remove_peaks(5, [1, 2, 3])                     # 有数据但没有峰的留着，整块空
    assert sorted(set(results.peak_table(document).sample_idx)) == [3, 5, 7]
    document.undo()

    document.change(mode='fit')
    document.accept(run_jobs([document.fit_job(sample) for sample in (3, 5, 7)])[0])
    fitted = results.peak_table(document)
    assert fitted.units[5] == 'error(t (s))' and np.isfinite(fitted.data[0, 5])
    assert results.peak_table(document, errors=False).units[-1] == '∫(V)d(t (s))'
    for sample in (3, 5, 7):                        # 每列误差对应自己的峰和量，改峰号后跟着换
        document.set_number(sample, 1, 2)
        for number, errors in document.errors(sample).items():
            for name, channel in (('position', 5), ('height', 6), ('width', 7), ('area', 8)):
                got = results.peak_table(document)
                assert got.data[number - 1, got.column_positions[sample, channel]] == errors[name]
    assert document.errors(3)[2]['width'] != document.errors(3)[1]['width']
    before = {round(peak.x): document.errors(3)[peak.number] for peak in document.state(3).peaks}
    document.set_number(3, 1, 2)
    assert before == {round(peak.x): document.errors(3)[peak.number] for peak in document.state(3).peaks}
    document.undo()
    for _ in range(3):
        document.undo()

    document.set_number(5, 1, 3)                    # 对齐峰号后误差也跟着换
    before = {round(peak.x): document.errors(5)[peak.number] for peak in document.state(5).peaks}
    document.match_numbers(3)
    assert places(document, 5) == {3: 12, 1: 31, 2: 59}
    assert before == {round(peak.x): document.errors(5)[peak.number] for peak in document.state(5).peaks}

    x = T[::-1].copy()                              # 递减的 X、中间缺测、范围以外：曲线表仍和原数据逐行对应
    x[100:120] = np.nan
    back = Document(dataset({0: (x, bump(x, 30, 4, 2) + 1)}), 'back')
    back.change(span=(10.0, 90.0), measure_baseline='anchors')
    table = results.curve_table(back).data
    np.testing.assert_array_equal(table[:, 0], x)
    inside = np.isfinite(table[:, 3])
    np.testing.assert_array_equal(inside, (x >= 10) & (x <= 90))
    np.testing.assert_allclose(table[inside, 2] + table[inside, 3], table[inside, 1], atol=1e-12)
    peak = Document(dataset({0: (F, np.exp(-np.square(np.log10(F / 1e3))))}, 'f (Hz)', 'loss'), 'title')
    assert results.peak_table(peak).units[3:5] == ['FWHM(decades)', '∫(loss)d(log10(f (Hz)))']

    curves = results.curve_table(document)
    own = {title: curves.data[:, position] for position, title in enumerate(curves.units[:8])}
    assert list(own)[2:] == ['background(V)', 'fit(V)', 'residual(V)', 'P1(V)', 'P2(V)', 'P3(V)']
    np.testing.assert_allclose(own['fit(V)'] + own['residual(V)'], own['V'], atol=1e-12)
    np.testing.assert_allclose(own['background(V)'] + own['P1(V)'] + own['P2(V)'], own['fit(V)'], atol=1e-12)
    assert np.isnan(own['P3(V)']).all() and curves.father_idx[:3] == [0, 1, -1]


def test_unusable_data_is_named():
    """来回变化的 X、复数、取对数后没有正数、只有一个通道：说明原因。横轴有 0 时不能选幂律，文档不变；峰号有上限。"""
    zero = Document(dataset({0: (T, bump(T, 30, 4, 2))}), 'zero')
    zero.change(mode='fit')
    for call, key in ((lambda: zero.change(fit_baseline='power'), 'error.power_x'),
                      (lambda: zero.set_number(0, 1, 300_000), 'error.peak_number'),
                      (lambda: zero.move_peak(0, 1, math.nan), 'error.number')):
        with pytest.raises(PeaksError) as caught:
            call()
        assert caught.value.key == key
    zero.change(span=(1.0, None))
    zero.change(fit_baseline='power')
    zero.change(span=(None, None))                  # 放开范围后又有 0：改用直线
    assert zero.settings.fit_baseline == 'linear' and places(zero, 0) == {1: 30}

    zigzag = Document(dataset({0: (np.r_[T[:500], T[:501]], bump(T, 50, 1, 5))}), 'zigzag')
    problems = [zigzag.problem(0) for _ in range(50)]
    assert problems[-1] is not None and len(traceback.extract_tb(problems[-1].__traceback__)) < 5        # 回溯不越积越长
    assert getattr(zigzag.problem(0), 'key', None) == 'error.x_order'
    minus = Document(dataset({0: (T, -1 - bump(T, 50, 1, 5))}), 'minus')
    minus.change(log_y=True)
    assert getattr(minus.problem(0), 'key', None) == 'error.few_points'
    with pytest.raises(PeaksError) as caught:
        analysis.make_curve(T, T * 1j, minus.settings)
    assert caught.value.key == 'error.complex'
    with pytest.raises(PeaksError) as caught:
        Document(DataSet().form_array(np.ones((5, 1)), ['A'], ['V'], 0), 'single')
    assert caught.value.key == 'error.no_samples'
    empty = Document(dataset({0: (T, np.zeros(T.size))}), 'flat')
    with pytest.raises(PeaksError) as caught:
        results.peak_table(empty)
    assert caught.value.key == 'error.no_results'
