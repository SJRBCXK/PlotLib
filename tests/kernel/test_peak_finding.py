"""``plotlib.operators.peak_finding``：找峰和测量。

数据都是已知峰位、峰高、宽度的模拟曲线，期望值取自构造时的真值；随机数固定种子。
"""
import numpy as np
import pytest

from conftest import raises_key

from plotlib.compute import operations, points, run_operation, sample_views
from plotlib.dataset import DataSet
from plotlib.errors import PlotlibTypeError, PlotlibValueError
from plotlib.operators.peak_finding import PEAK_PARTS, peak_details, peak_table, peaks
from plotlib.selection import select

X = np.linspace(0, 100, 2001)
nan = np.nan


def curve(*tops: tuple[float, float, float], x: np.ndarray = X, noise: float = 0.0, seed: int = 0) -> np.ndarray:
    """几个高斯峰 ``(位置, 高度, σ)`` 叠加，加白噪声。"""
    y = sum((height * np.exp(-(x - at) ** 2 / (2 * width ** 2)) for at, height, width in tops), np.zeros(x.size))
    return y + noise * np.random.default_rng(seed).normal(size=x.size)


THREE = ((20.0, 1.0, 1.0), (45.0, 1.0, 1.5), (75.0, 1.0, 0.8))


def assert_found(found: np.ndarray, wanted, within: float = 0.5, note: str = '') -> None:
    """找到的个数相同，位置相差不超过 *within*。"""
    assert found.size == len(wanted), (note, found)
    np.testing.assert_allclose(found, wanted, atol=within, err_msg=note)


def test_peaks_found_in_many_backgrounds():
    """同一组默认参数：噪声、斜坡、弯背景、宽窄混合、大小悬殊、挨得近、计数数据、仪器平滑过的数据都一个不多一个不少。"""
    rng = np.random.default_rng(3)
    at = [top[0] for top in THREE]
    lines = sum(height / (1 + ((X - place) / 0.15) ** 2) for place, height in ((20, 900), (28, 250), (33, 80), (47, 400)))
    kernel = np.exp(-np.arange(-8, 9) ** 2 / 8)
    red = np.convolve(rng.normal(size=X.size), kernel / np.linalg.norm(kernel), mode='same')
    cases = {
        '没有噪声': (curve(*THREE), at),
        '噪声是峰高的四分之一': (curve(*THREE, noise=0.25), at),
        '斜坡': (curve(*THREE, noise=0.05) + 0.05 * X, at),
        '弯背景': (curve(*THREE, noise=0.05) + 4 * np.exp(-X / 30), at),
        '宽窄混合': (curve((15, 1, 0.25), (30, 0.8, 4), (55, 1, 0.4), (80, 0.8, 6), noise=0.05), [15, 30, 55, 80]),
        '大小悬殊': (curve((20, 1, 1), (45, 0.05, 1), (75, 0.1, 1), noise=0.01), [20, 45, 75]),
        '挨得近': (curve((40, 1, 1), (43, 0.7, 1), noise=0.03), [40, 43]),
        '密集': (curve(*((place, 1, 0.8) for place in range(4, 100, 4)), noise=0.03), list(range(4, 100, 4))),
        '计数': (rng.poisson(lines + 120 * np.exp(-X / 40) + 20).astype(float), [20, 28, 33, 47]),
        '仪器平滑过': (curve(*THREE) + 0.05 * red, at),
        '数值接近浮点上限': (1.7e308 * (1.8 * curve(*THREE) - 0.9), at),
        '前一段噪声大': (curve((85, 0.15, 1), noise=0.01) + np.where(X < 65, 0.3, 0) * rng.normal(size=X.size), [85]),
        '读数一格很粗': (np.round(curve(*THREE, noise=0.01) / 0.05) * 0.05, at),
    }
    for note, (y, wanted) in cases.items():
        assert_found(peaks(y, x=X), wanted, 1.2, note)
    rows = np.arange(300)                                                                # 短而密的计数谱：峰占了一大半
    tops = (840, 420, 810, 430, 740, 820, 240, 2100, 1000, 270, 1500, 800, 1100, 600, 1160, 830, 230)
    crowded = 100 + sum(top * np.exp(-(rows - 12 - 17 * k) ** 2 / (2 * 2.4 ** 2)) for k, top in enumerate(tops))
    assert_found(peaks(rng.poisson(crowded), x='index', height=0.5), 12 + 17 * np.arange(17), 2)
    packed = 100 + sum(top * np.exp(-(rows - 12 - 11 * k) ** 2 / (2 * 2.4 ** 2)) for k, top in enumerate(tops + tops[:8]))
    assert peaks(rng.poisson(packed), x='index', height=0.5).size >= 19                   # 一个挨一个，25 个里最小的几个会被并掉
    few = np.linspace(0, 100, 60)
    assert_found(peaks(curve((25, 1, 5), (70, 1, 6), x=few, noise=0.05), x=few), [25, 70], 3)
    assert_found(peaks([0, 1, 3, 1, 0, 2, 0], x='index'), [2, 5], 0)                      # 点很少：只看高度
    for period in (10, 40, 200):                                                         # 密集的信号不能当成噪声
        found = peaks(np.sin(2 * np.pi * np.arange(2001) / period), x='index')
        assert abs(found.size - 2001 / period) < 2, period


def test_curves_without_peaks_give_nothing():
    """纯噪声、台阶、衰减、直线、常数、单点尖刺、一格的读数跳动都没有峰。"""
    total = 0
    for seed in range(20):
        noise = np.random.default_rng(seed).normal(size=X.size)
        jumps = np.round(noise * 0.15) * 0.1
        for y in (noise, (X > 50) + 0.03 * noise, np.exp(-X / 20) + 0.01 * noise, 0.1 * X, np.ones(X.size), jumps):
            total += peaks(y, x=X).size
        spiked = 0.03 * noise
        spiked[[300, 900, 1500]] += 2
        total += peaks(spiked, x=X).size
    assert total <= 2                                           # 140 条曲线合计
    short = [peaks(np.random.default_rng(seed).normal(size=200), x='index').size for seed in range(200)]
    assert sum(short) <= 4                                      # 很短的曲线：两端能平均的点少，噪声更大
    assert peaks(np.array([]), x=np.array([])).size == peaks([1.0, 2.0], x=[0, 1]).size == peaks([nan] * 5, x='index').size == 0


def test_peak_position_is_a_real_row():
    """检查不等距、递减和含缺测的输入。寻峰返回原始采样位置，反转信号后峰谷互换。"""
    y = curve(*THREE, noise=0.05)
    straight = peaks(y, x=X)
    np.testing.assert_array_equal(peaks(y[::-1], x=X[::-1]), straight[::-1])
    np.testing.assert_array_equal(peaks(5 - y, x=X, direction='down'), straight)
    keep = np.random.default_rng(1).random(X.size) > 0.3
    assert_found(peaks(y[keep], x=X[keep]), [20, 45, 75])
    assert np.isin(peaks(y[keep], x=X[keep]), X[keep]).all()
    holed = y.copy()
    holed[[100, 700, 701, 1200]] = nan
    assert_found(peaks(holed, x=X), [20, 45, 75])
    both = peaks(np.column_stack([y, curve((50, 1, 2))]), x=X)                             # 各列峰数不同
    assert both.shape == (3, 2) and np.isnan(both[1:, 1]).all() and both[0, 1] == 50


def test_peaks_can_be_filtered():
    """高度百分比、噪声倍数、个数都能筛；窗口每个一行，取窗口里突出度最大的，没有时为 NaN。"""
    y = curve((20, 1, 1), (40, 0.3, 1), (60, 0.1, 1), (80, 0.6, 1), noise=0.01)
    for settings, wanted in (({}, [20, 40, 60, 80]), ({'height': 20}, [20, 40, 80]), ({'height': 50}, [20, 80]),
                             ({'count': 2}, [20, 80]), ({'count': 9}, [20, 40, 60, 80]), ({'h': 60}, [20, 40, 80])):
        assert_found(peaks(y, x=X, **settings), wanted, note=str(settings))     # type: ignore[arg-type]
    found = peaks(y, x=X, windows=[(70, None), (30, 65), (25, 35), (None, 30)])
    np.testing.assert_allclose(found, [80, 40, nan, 20], atol=0.5)
    details = peak_details(y, x=X, height=50)
    assert_found(details.peaks, [20, 80])
    assert_found(details.weak, [40, 60])                        # 不够高的列为「可能是峰」
    assert_found(peak_details(y, x=X, height=90).weak, [40, 80])        # 高度不到阈值四分之一的不列
    np.testing.assert_allclose(details.prominence, [1, 0.6], atol=0.05)
    assert np.median(details.noise) == pytest.approx(0.01, rel=0.15) and details.noise.size == details.x.size == X.size
    faint = peak_details(curve((50, 0.03, 0.3), noise=0.01, seed=2), x=X, h=12)
    assert faint.peaks.size == 0 and faint.weak.size == 1 and abs(faint.weak[0] - 50) < 1      # 显著性不够的也列出


def measured(y: np.ndarray, **settings) -> list[dict[str, float]]:
    """测量结果按名字取。"""
    return [dict(zip(PEAK_PARTS, row)) for row in peak_table(y, x=X, **settings)]


def test_peak_table_measures_known_shapes():
    """峰高、半高宽、面积和构造时的真值一致：平、斜的背景，宽窄不同，向下的谷；从零量起时背景算在内。"""
    for at, height, width in ((30.0, 1.0, 1.5), (50.0, 3.0, 8.0), (70.0, 2.0, 0.15)):
        for slope in (0.0, 0.02):
            for sign in (1, -1):
                y = sign * (curve((at, height, width), noise=0.005) + slope * X)
                (found,) = measured(y, direction='up' if sign > 0 else 'down', height=5)
                assert found['x'] == pytest.approx(at, abs=0.1 * width + slope * width ** 2 / height)
                assert found['height'] == pytest.approx(sign * height, rel=0.03)
                assert found['width'] == pytest.approx(2.3548 * width, rel=0.05)
                assert found['area'] == pytest.approx(sign * height * width * np.sqrt(2 * np.pi), rel=0.05)
                assert found['left'] < at - 2 * width and found['right'] > at + 2 * width
    lifted = curve((50, 1, 2)) + 5
    (feet,), (zero,) = measured(lifted), measured(lifted, baseline='zero')
    assert feet['height'] == pytest.approx(1, rel=0.01) and zero['height'] == pytest.approx(6, rel=0.01)
    assert zero['area'] == pytest.approx(feet['area'] + 5 * (zero['right'] - zero['left']), rel=0.01)
    backwards = peak_table(curve((30, 1, 2), (70, 2, 2))[::-1], x=X[::-1])
    np.testing.assert_allclose(backwards[::-1, 1:], peak_table(curve((30, 1, 2), (70, 2, 2)), x=X)[:, 1:], rtol=1e-6)


def test_touching_peaks_share_one_baseline():
    """挨在一起的峰共用一条基线，在谷底分开，面积合起来不重不漏；降不到半高的一侧量不出宽度。"""
    y = curve((48, 1, 1), (51, 1, 1)) + 0.01 * X
    details = peak_details(y, x=X)
    first, second = (dict(zip(PEAK_PARTS, row)) for row in details.table)
    assert first['right'] == second['left'] == pytest.approx(49.5, abs=0.1)
    assert first['area'] + second['area'] == pytest.approx(2 * np.sqrt(2 * np.pi), rel=0.02)
    assert np.isnan(first['width']) and np.isnan(second['width'])
    slopes = (details.baselines[:, 3] - details.baselines[:, 1]) / (details.baselines[:, 2] - details.baselines[:, 0])
    np.testing.assert_allclose(slopes, 0.01, atol=0.002)
    chain = peak_details(curve(*((place, 1, 0.8) for place in (40, 42.5, 45, 47.5))), x=X)          # 四个连成一串
    np.testing.assert_allclose(chain.baselines[:, [1, 3]], 0, atol=0.02)
    assert (chain.table[1:, 5] == chain.table[:-1, 6]).all()
    hump = peak_table(curve((45, 3, 15), (50, 1, 0.4)), x=X, windows=[(49, 51)])            # 大鼓包上的窄峰
    np.testing.assert_allclose(hump[0, 1:4], [50, 1, 0.942], rtol=0.06)
    wide, narrow = peak_table(curve((45, 3, 12), (60, 1, 0.4)), x=X)                        # 鼓包不被窄峰截断
    np.testing.assert_allclose(wide[1:4], [45, 3, 28.3], rtol=0.06)
    np.testing.assert_allclose(narrow[1:4], [60, 1, 0.942], rtol=0.06)
    close = peak_table(curve((45, 1, 5), (43, 9, 0.2)), x=X, at=[43, 46])                   # 窄峰又高又近，不混进鼓包的高度
    np.testing.assert_allclose(close[:, 2], [9, 0.98], rtol=0.06)
    alone = peak_table(curve((30, 1, 1), (60, 1, 1)), x=X)
    np.testing.assert_allclose(alone[0, 2:5], alone[1, 2:5], rtol=1e-3)                      # 离得远：互不影响


def test_picking_peaks_does_not_change_their_measures():
    """按个数、窗口只挑几个峰时，没挑的邻峰仍占着自己那一段：结果就是全部峰的表里对应的那几行。"""
    for gap in (6, 8, 10, 15):                                          # 挨得越近，把邻峰算进来差得越多
        y = curve((40, 3, 2), (40 + gap, 2, 2))
        every = peak_table(y, x=X)
        assert len(every) == 2 and every[0, 4] == pytest.approx(3 * 2 * np.sqrt(2 * np.pi), rel=0.05)
        np.testing.assert_array_equal(peak_table(y, x=X, count=1), every[:1])
        picked = peak_table(y, x=X, windows=[(40 + gap - 1, None), (0, 10), (None, 41)])
        np.testing.assert_array_equal(picked, [every[1], [np.nan] * 7, every[0]])
    y = curve((45, 3, 15), (50, 1, 0.4))                                # 大鼓包上骑着窄峰：反着挑，骑在谁上跟着换
    every = peak_details(y, x=X)
    swapped = peak_details(y, x=X, windows=[(49.5, 50.5), (30, 49)])
    assert every.parents.tolist() == [-1, 0] and swapped.parents.tolist() == [1, -1]
    np.testing.assert_array_equal(swapped.table, every.table[::-1])
    assert peak_details(y, x=X, count=1).parents.tolist() == [-1]


def test_flat_tops_and_nested_areas():
    """平顶的峰取中点；骑在宽峰上的窄峰，面积只算一次，合起来是总面积；从零量起时窄峰的数值和骑不骑无关。"""
    flat = np.minimum(curve((50, 2, 5)), 1.0)
    details = peak_details(flat, x=X)
    assert details.peaks[0] == pytest.approx(50, abs=0.05) and details.table[0, 1] == pytest.approx(50, abs=0.05)

    y = curve((50, 3, 12), (60, 1, 0.4), (40, 0.8, 0.4))
    for baseline in ('feet', 'zero'):
        details = peak_details(y, x=X, baseline=baseline)
        assert details.parents.tolist() == [1, -1, 1], baseline
        _, places, heights, widths, areas = details.table.T[:5]
        np.testing.assert_allclose(places, [40, 50, 60], atol=0.1, err_msg=baseline)
        assert heights[1] == pytest.approx(3, rel=0.02) and widths[1] == pytest.approx(12 * 2.3548, rel=0.05), baseline
        if baseline == 'feet':
            np.testing.assert_allclose(heights[[0, 2]], [0.8, 1], rtol=0.05)
            np.testing.assert_allclose(widths[[0, 2]], 0.4 * 2.3548, rtol=0.05)
            assert areas[1] == pytest.approx(3 * 12 * np.sqrt(2 * np.pi), rel=0.01)
        else:
            np.testing.assert_allclose(heights[[0, 2]], y[[800, 1200]], rtol=0.01)
            for line in (0, 2):
                inside = (X >= details.table[line, 5] - 1e-9) & (X <= details.table[line, 6] + 1e-9)
                assert areas[line] == pytest.approx(np.trapezoid(y[inside], X[inside]), rel=1e-6)
        assert areas.sum() == pytest.approx(np.trapezoid(y, X), rel=0.01), baseline


def test_manual_places_and_ranges():
    """人工给峰位时不再找也不移动，保持给的顺序；给范围时按那两端连线积分，None 的仍自动定。"""
    y = curve((30, 1, 2), (60, 1, 2)) + 1
    table = peak_table(y, x=X, at=[60.3, nan, 30], bounds=[(58, 62), None, None])
    np.testing.assert_allclose(table[[0, 2], 0], [1206, 600])
    assert np.isnan(table[1]).all() and table[0, 5:].tolist() == [58, 62]
    inside = (X >= 58) & (X <= 62)
    chord = np.interp(X[inside], [58, 62], [y[1160], y[1240]])
    assert table[0, 4] == pytest.approx(np.trapezoid(y[inside] - chord, X[inside]), rel=0.03)
    np.testing.assert_allclose(table[2], peak_table(y, x=X, windows=[(20, 40)])[0])
    details = peak_details(y, x=X, at=[30])
    assert details.peaks.tolist() == [30] and and_near(details.weak, 60)


def and_near(found: np.ndarray, place: float) -> bool:
    """只有一个，且在 *place* 附近。"""
    return found.size == 1 and abs(found[0] - place) < 0.5


def test_registered_peaks_follow_each_sample():
    """登记的两种计算：点结果能用 `points` 读回；各样品可以给不同的窗口和位置，峰数不同时用 NaN 补齐。"""
    data = DataSet()
    tops = {4: ((20.0, 1.0, 1.0), (60.0, 2.0, 1.0)), 7: ((25.0, 3.0, 1.0),)}
    for sample, shape in tops.items():
        data.expandata(DataSet().form_array(np.column_stack([X, curve(*shape, noise=0.01)]), [f'S{sample}'] * 2,
                                            ['t (s)', 'V'], sample, 2))
    chosen = select(data, 'V')
    found = points(run_operation(chosen, 'peaks', x=0), data)
    assert {key: point.x.round().tolist() for key, point in found.items()} == {(4, 1): [20, 60], (7, 1): [25]}
    np.testing.assert_array_equal(found[4, 1].y, data.data[found[4, 1].rows, 1])
    aligned = points(run_operation(chosen, 'peaks', x=0, windows={4: [(50, 70)], 7: [(20, 30)]}), data)
    assert [point.x.round().tolist() for point in aligned.values()] == [[60], [25]]

    table = run_operation(chosen, 'peak_table', x=0, windows=[(10, 30), (50, 70)])
    assert table.units[:7] == ['index', 't (s)', 'height(V)', 'width(t (s))', '∫(V)d(t (s))', 't (s)', 't (s)']
    heights = {view.id: view[2] for view in sample_views(table)}
    np.testing.assert_allclose(table.data[:, table.column_positions[(4, 2)]], [1, 2], atol=0.05)
    np.testing.assert_allclose(table.data[:, table.column_positions[(7, 2)]], [3, nan], atol=0.05)
    assert set(heights) == {4, 7} and operations()['peak_table'].parts == PEAK_PARTS
    manual = run_operation(chosen, 'peak_table', x=0, at={4: [60], 7: [25, 26]})
    np.testing.assert_allclose(manual.data[:, manual.column_positions[(7, 0)]], [500, 520])


def test_peak_settings_are_checked():
    """参数写错都报错，不悄悄换成别的。"""
    y = curve((50, 1, 2))
    cases: list = [
        ({'direction': 'both'}, PlotlibValueError, 'direction'), ({'height': 100}, PlotlibValueError, 'height'),
        ({'height': '1'}, PlotlibTypeError, 'height'), ({'height': -1}, PlotlibValueError, 'height'),
        ({'h': 0}, PlotlibValueError, 'h'), ({'h': True}, PlotlibTypeError, 'h'),
        ({'count': 0}, PlotlibValueError, 'count'), ({'count': 1.5}, PlotlibTypeError, 'count'),
        ({'count': 1, 'windows': [(0, 1)]}, PlotlibValueError, 'count_windows'),
        ({'windows': []}, PlotlibValueError, 'windows_empty'), ({'windows': 3}, PlotlibTypeError, 'windows'),
    ]
    for settings, error, key in cases:
        with raises_key(error, f'compute.peaks_{key}'):
            peaks(y, x=X, **settings)
    with raises_key(PlotlibValueError, 'compute.span_order'):
        peaks(y, x=X, windows=[(2, 1)])
    manual: list = [
        ({'baseline': 'line'}, PlotlibValueError, 'baseline'), ({'bounds': [(1, 2)]}, PlotlibValueError, 'bounds_alone'),
        ({'at': 'a'}, PlotlibTypeError, 'at'), ({'at': [None]}, PlotlibTypeError, 'at'),
        ({'at': [50], 'bounds': [(1, 2), None]}, PlotlibValueError, 'bounds_count'),
        ({'at': [50], 'bounds': [(60, 40)]}, PlotlibValueError, 'bounds_order'),
        ({'at': [50], 'bounds': [(51, 60)]}, PlotlibValueError, 'bounds_outside'),
        ({'at': [50], 'bounds': [(1,)]}, PlotlibTypeError, 'bounds'), ({'at': [50], 'bounds': 3}, PlotlibTypeError, 'bounds'),
    ]
    for settings, error, key in manual:
        for call in (peak_table, peak_details):
            with raises_key(error, f'compute.peaks_{key}'):
                call(y, x=X, **settings)
    with raises_key(PlotlibValueError, 'compute.peaks_details_column'):
        peak_details(np.column_stack([y, y]), x=X)
    with raises_key(PlotlibValueError, 'compute.peaks_x_monotonic'):
        peaks(y, x=np.zeros(X.size))
    with raises_key(PlotlibTypeError, 'compute.peaks_complex'):
        peaks(y + 1j, x=X)
