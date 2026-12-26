"""峰形拟合：峰形和换算量、初值、拟合结果和误差、背景、固定参数、报错；以及找肩峰。"""

import math

import numpy as np
import pytest

from conftest import raises_key
from plotlib.errors import PlotlibTypeError, PlotlibValueError
from plotlib.operators.peak_finding import peaks, shoulders
from plotlib.operators.peak_fitting import (Background, PeakModel, background_curve, fit_peaks, peak_curve, peak_features, peak_shapes,
                                  start_peaks)

EXTRA = {'width': 3.0, 'mix': 0.4, 'skew': 0.3, 'alpha': 0.7, 'beta': 0.6}


def _model(shape: str, position: float, height: float, **values: float) -> PeakModel:
    names = peak_shapes()[shape].parameters
    return PeakModel(shape, {'position': position, 'height': height, **{name: {**EXTRA, **values}[name] for name in names}})


def test_every_shape_matches_its_own_features():
    """每种峰形：峰顶在给定的位置和高度，半高宽、面积和直接从曲线上量的一样；参数不全、越界时报错。"""
    for name, shape in peak_shapes().items():
        log_x = shape.log_x
        peak = _model(name, 100.0, -2.0)
        center = 2.0 if log_x else 100.0
        u = center + np.linspace(-3000, 3000, 2_000_001) * (0.004 if log_x else 1.0)
        y = peak_curve(10 ** u if log_x else u, peak, log_x=log_x)
        found = peak_features(peak)
        assert u[np.argmin(y)] == pytest.approx(center, abs=0.004) and y.min() == pytest.approx(-2.0), name
        inside = u[y <= -1.0]
        assert inside[-1] - inside[0] == pytest.approx(found['width'], rel=3e-3), name
        assert np.trapezoid(y, u) == pytest.approx(found['area'], rel=2e-3), name

    debye = peak_features(PeakModel('debye', {'position': 1000.0, 'height': 5.0}))
    assert debye['strength'] == pytest.approx(10) and debye['tau'] == pytest.approx(1 / (2 * math.pi * 1000))
    # Havriliak-Negami：由松弛强度和时间直接写出复介电常数，峰形要和它的虚部一致
    peak = _model('havriliak_negami', 1e3, 2.0)
    found, f = peak_features(peak), np.logspace(-2, 8, 41)
    loss = -(found['strength'] / (1 + (2j * math.pi * f * found['tau']) ** 0.7) ** 0.6).imag
    np.testing.assert_allclose(peak_curve(f, peak, log_x=True), loss, rtol=1e-9)

    with raises_key(PlotlibValueError, 'fit.shape', value='square', choices=list(peak_shapes())):
        PeakModel('square', {})
    for values, key in (({'position': 1, 'height': 1}, 'fit.parameters'),
                        ({'position': 1, 'height': 1, 'width': 0}, 'fit.parameter_value'),
                        ({'position': math.nan, 'height': 1, 'width': 1}, 'fit.parameter_value')):
        with pytest.raises(PlotlibValueError) as caught:
            PeakModel('gaussian', values)
        assert caught.value.key == key
    with raises_key(PlotlibValueError, 'fit.fixed', shape='gaussian', names=['position', 'height', 'width'], given=['mix']):
        PeakModel('gaussian', {'position': 1, 'height': 1, 'width': 1}, frozenset({'mix'}))
    with raises_key(PlotlibValueError, 'fit.shape_log', shape='debye'):
        peak_curve([1.0], PeakModel('debye', {'position': 1.0, 'height': 1.0}))


def test_fit_recovers_overlapping_peaks_on_each_background():
    """由大致的位置出发，还原重叠的峰和背景，包括向下的峰、对数横轴、x 递减和缺测；没有参加的行留 NaN。"""
    x = np.linspace(1, 100, 1200)
    pair = [_model('gaussian', 40, 5, width=6), _model('gaussian', 46, 2, width=6)]
    asymmetric = [_model('asymmetric', 40, 5, width=8), _model('fraser_suzuki', 70, -3, width=9, skew=-0.4)]
    f = np.logspace(-1, 7, 120)
    loss = [_model('cole_cole', 2e4, 2, alpha=0.9), _model('cole_cole', 4e5, 3, alpha=0.7)]
    cases = [
        (x, pair, Background('linear', {'offset': 1, 'slope': 0.02}), False, [40.5, 46.5]),
        (x[::-1], pair, Background('constant', {'offset': -3}), False, [40.5, 46.5]),
        (x, asymmetric, Background('power', {'scale': 4, 'exponent': 0.6}), False, [40, 70]),
        (f, loss, Background('power_constant', {'scale': 1.5, 'exponent': 0.3, 'offset': 0.2}), True, [1.5e4, 5e5]),
    ]
    for x, truth, floor, log_x, at in cases:
        y = sum((peak_curve(x, peak, log_x=log_x) for peak in truth), background_curve(x, floor, log_x=log_x))
        y[7] = np.nan
        shapes = [peak.shape for peak in truth]
        start, base = start_peaks(y, x=x, at=at, shape=shapes[0], background=floor.kind, log_x=log_x,
                                  downward=[peak.values['height'] < 0 for peak in truth])
        if shapes[1] != shapes[0]:
            start = start[0], _model(shapes[1], at[1], start[1].values['height'], width=9, skew=0)
        result = fit_peaks(y, x=x, peaks=start, background=base, log_x=log_x)
        assert result.converged and result.r_squared > 1 - 1e-9 and result.points == x.size - 1, floor.kind
        for found, wanted in zip(result.peaks, truth):
            assert found.values == pytest.approx(wanted.values, rel=1e-3, abs=1e-3), floor.kind
        assert result.background is not None and result.background.values == pytest.approx(floor.values, rel=1e-3)
        assert np.isnan(result.curve[7]) and np.nanmax(np.abs(result.curve - y)) < 1e-3

    sinking = peak_curve(f, loss[0], log_x=True) + f ** -0.3 - 0.1          # 幂律后面的常数不能为负，停在 0
    start, base = start_peaks(sinking, x=f, at=[2e4], shape='cole_cole', background='power_constant', log_x=True)
    result = fit_peaks(sinking, x=f, peaks=start, background=base, log_x=True)
    assert result.background is not None and result.background.values['offset'] == 0


def test_errors_match_scatter_and_fixed_values_stay():
    """用重复模拟的离散程度核对标准误差，分别检查固定参数与触及边界的参数如何报告。"""
    x = np.linspace(0, 50, 400)
    truth, floor = _model('pseudo_voigt', 20, 4, width=5, mix=0.5), Background('linear', {'offset': 1, 'slope': 0.03})
    clean = peak_curve(x, truth) + background_curve(x, floor)
    rng, found, errors = np.random.default_rng(3), [], []
    for _ in range(120):
        start, base = start_peaks(clean, x=x, at=[20.3], shape='pseudo_voigt', background='linear')
        result = fit_peaks(clean + 0.1 * rng.standard_normal(x.size), x=x, peaks=start, background=base)
        assert result.background is not None
        found.append([*result.peaks[0].values.values(), peak_features(result.peaks[0])['area'],
                      *result.background.values.values()])
        errors.append([*(result.errors[0][name] for name in (*truth.values, 'area')), *result.background_errors.values()])
    ratio = np.std(found, axis=0) / np.mean(errors, axis=0)
    assert ((ratio > 0.75) & (ratio < 1.3)).all(), ratio
    pulls = (np.mean(found, axis=0) - [*truth.values.values(), peak_features(truth)['area'], 1, 0.03]) / np.mean(errors, axis=0)
    assert (np.abs(pulls) < 0.5).all(), pulls

    held = PeakModel('pseudo_voigt', {'position': 19, 'height': 3, 'width': 4, 'mix': 0.5}, frozenset({'position', 'mix'}))
    result = fit_peaks(clean, x=x, peaks=[held], background=Background('linear', floor.values, frozenset({'offset'})))
    assert (result.peaks[0].values['position'], result.peaks[0].values['mix']) == (19, 0.5) and result.parameters == 3
    assert result.errors[0]['position'] == 0 and result.errors[0]['width'] > 0 and result.background_errors['offset'] == 0

    spare = [_model('gaussian', 20, 3, width=5),            # 35 处什么都没有，反而略低
             PeakModel('gaussian', {'position': 35, 'height': 1, 'width': 5}, frozenset({'position', 'width'}))]
    dip = peak_curve(x, spare[0]) - 0.1 * np.exp(-np.square(x - 35) / 8)
    result = fit_peaks(dip, x=x, peaks=spare)
    assert (1, 'height') in result.bounded and result.peaks[1].values['height'] == 0
    assert math.isnan(result.errors[1]['height']) and result.errors[0]['height'] > 0

    flat = PeakModel('gaussian', {'position': 21, 'height': 0, 'width': 5})             # 高度从 0 开始时两个方向都能到
    for sign in (1, -1):
        result = fit_peaks(sign * peak_curve(x, spare[0]), x=x, peaks=[flat])
        assert result.peaks[0].values['height'] == pytest.approx(3 * sign) and result.peaks[0].values['position'] == pytest.approx(20)

    pure = peak_curve(x, _model('gaussian', 20, 4, width=5))        # 纯高斯：混合比停在 0，面积的误差照样给，和直接用高斯时一样
    noisy = pure + 0.1 * np.random.default_rng(5).standard_normal(x.size) - 0.05 * np.exp(-np.square((x - 20) / 12))
    (mixed,), (plain,) = (fit_peaks(noisy, x=x, peaks=start_peaks(noisy, x=x, at=[20], shape=shape)[0]).errors
                          for shape in ('pseudo_voigt', 'gaussian'))
    assert math.isnan(mixed['mix']) and mixed['area'] == pytest.approx(plain['area'], rel=0.02)


def test_fit_holds_for_narrow_peaks_small_offsets_and_far_axes():
    """点很多时的窄峰、很小的常数不会被当成停在边界；横轴平移、缩放只改位置和宽度的单位，不影响结果。"""
    x, rng = np.arange(11001.0), np.random.default_rng(0)
    y = peak_curve(x, _model('gaussian', 5000, 5, width=3)) + 0.01 * rng.standard_normal(x.size)
    result = fit_peaks(y, x=x, peaks=start_peaks(y, x=x, at=[5000])[0])
    assert result.peaks[0].values['width'] == pytest.approx(3, rel=0.01) and not result.bounded

    f = np.logspace(-1, 7, 101)
    floor = Background('power_constant', {'scale': 10.0, 'exponent': 1.0, 'offset': 0.15})
    y = background_curve(f, floor, log_x=True) + peak_curve(f, _model('cole_cole', 1e5, 0.3, alpha=0.8), log_x=True)
    start, base = start_peaks(y, x=f, at=[1e5], shape='cole_cole', background='power_constant', log_x=True, weights='relative')
    result = fit_peaks(y, x=f, peaks=start, background=base, log_x=True, weights='relative')
    assert result.background is not None and result.background.values['offset'] == pytest.approx(0.15, rel=1e-3)
    noisy = (y - 0.15) * (1 + 0.002 * rng.standard_normal(f.size)) - 0.002            # 没有常数，还略低：停在 0 上
    result = fit_peaks(noisy, x=f, peaks=start, background=base, log_x=True, weights='relative')
    assert (-1, 'offset') in result.bounded and result.background is not None and result.background.values['offset'] == 0

    near = np.linspace(0, 100, 1001)
    y = (peak_curve(near, _model('gaussian', 40, 3, width=6)) + peak_curve(near, _model('gaussian', 47, 1.5, width=6))
         + 0.5 + 0.01 * near + 0.01 * rng.standard_normal(near.size))
    for shift, stretch in ((0, 1), (1.7e9, 1), (0, 1e-9), (0, 1e12)):
        far = near * stretch + shift
        start, base = start_peaks(y, x=far, at=[40.6 * stretch + shift, 46.4 * stretch + shift], background='linear')
        result = fit_peaks(y, x=far, peaks=start, background=base)
        for peak, errors, place, height in zip(result.peaks, result.errors, (40, 47), (3, 1.5)):
            assert (peak.values['position'] - shift) / stretch == pytest.approx(place, abs=0.03), (shift, stretch)
            assert peak.values['height'] == pytest.approx(height, abs=0.02), (shift, stretch)
            assert errors['width'] / stretch < 0.05, (shift, stretch)


def test_weights_fixed_base_and_early_stop():
    """按相对误差加权时，跨几个数量级的小峰也拟合得好；给定的基线先扣掉；中途叫停时标明没有收敛。"""
    f = np.logspace(0, 6, 200)
    truth = [_model('cole_cole', 1e2, 1e4, alpha=0.9), _model('cole_cole', 1e5, 5.0, alpha=0.8)]
    clean = sum((peak_curve(f, peak, log_x=True) for peak in truth), np.zeros(f.size))
    y = clean * (1 + 0.01 * np.random.default_rng(1).standard_normal(f.size))
    found, wrong = {}, {}
    for weights in ('equal', 'relative'):
        start, _ = start_peaks(y, x=f, at=[1e2, 1e5], shape='cole_cole', log_x=True, weights=weights)
        result = fit_peaks(y, x=f, peaks=start, log_x=True, weights=weights)
        found[weights], wrong[weights] = result.peaks[1].values['height'], result.errors[1]['height']
    assert found['relative'] == pytest.approx(5, abs=4 * wrong['relative'])
    assert wrong['relative'] < 0.5 and not wrong['equal'] < 5           # 不加权时，小峰完全定不出来

    x = np.linspace(0, 10, 300)
    shape, heights = np.exp(-np.square(x - 5)), []              # 只放开高度，各种权重的结果和 R² 有现成的公式
    z = 100 * shape + 20 + 5 * np.sin(3 * x)
    held = PeakModel('gaussian', {'position': 5, 'height': 90, 'width': 2 * math.sqrt(math.log(2))}, frozenset({'position', 'width'}))
    for weights, square in (('equal', np.ones(x.size)), ('counts', 1 / z), ('relative', 1 / z ** 2)):
        result = fit_peaks(z, x=x, peaks=[held], base=np.full(x.size, 20.0), weights=weights)
        height = np.sum(square * shape * (z - 20)) / np.sum(square * shape ** 2)
        middle = np.average(z - 20, weights=square)
        wanted = 1 - np.sum(square * (z - 20 - height * shape) ** 2) / np.sum(square * (z - 20 - middle) ** 2)
        assert result.peaks[0].values['height'] == pytest.approx(height, rel=1e-6), weights
        assert result.r_squared == pytest.approx(wanted, rel=1e-6), weights
        heights.append(height)
    assert np.ptp(heights) > 0.1

    z = 4 * np.exp(-4 * math.log(2) * np.square((x - 5) / 0.6)) + 0.04 * np.random.default_rng(2).standard_normal(x.size)
    start, _ = start_peaks(z, x=x, at=[5], weights='relative')  # 在零上下起伏的底子不能独占权重
    assert fit_peaks(z, x=x, peaks=start, weights='relative').peaks[0].values['height'] == pytest.approx(4, abs=0.2)

    result = fit_peaks(peak_curve(f, _model('debye', 1e3, 2), log_x=True) + 0.01 * np.sin(np.arange(f.size) ** 2), x=f, log_x=True,
                       peaks=[_model('debye', 1.1e3, 1.8)])
    (peak,), (errors,) = result.peaks, result.errors            # Debye：强度是峰高的两倍，时间和频率成反比
    assert errors['strength'] == pytest.approx(2 * errors['height'], rel=1e-3)
    assert errors['tau'] / peak_features(peak)['tau'] == pytest.approx(errors['position'] / peak.values['position'], rel=1e-3)

    wavy, peak = np.sin(x), _model('gaussian', 5, 2, width=1)
    start, none = start_peaks(peak_curve(x, peak) + wavy, x=x, at=[5.1], base=wavy)
    result = fit_peaks(peak_curve(x, peak) + wavy, x=x, peaks=start, base=wavy)
    assert none is None and result.peaks[0].values == pytest.approx(peak.values, rel=1e-6)
    np.testing.assert_allclose(result.curve, peak_curve(x, peak) + wavy, atol=1e-6)

    calls: list[int] = []
    result = fit_peaks(y, x=f, peaks=[_model('cole_cole', 90, 9e3, alpha=0.6)], log_x=True,
                       stopped=lambda: bool(calls.append(1)) or len(calls) >= 2)
    assert len(calls) == 2 and not result.converged


def test_unusable_input_is_named():
    """写错的参数和不能拟合的数据，报错指明是哪一种。"""
    x, y = np.arange(10.0), np.ones(10)
    peak = _model('gaussian', 5, 1)
    for call, key in (
            (lambda: fit_peaks(y, x=x, peaks=[]), 'fit.no_peaks'),
            (lambda: fit_peaks(y, x=x[:5], peaks=[peak]), 'fit.data_shape'),
            (lambda: fit_peaks(y, x=x, peaks=[peak], base=y[:3]), 'fit.base_shape'),
            (lambda: fit_peaks(y, x=x, peaks=[peak], weights='none'), 'fit.weights'),
            (lambda: fit_peaks(y[:4], x=x[:4], peaks=[peak, peak]), 'fit.few_points'),
            (lambda: fit_peaks(y, x=x, peaks=[peak], background=Background('power', {'scale': 1, 'exponent': 1})), 'fit.power_x'),
            (lambda: fit_peaks(y, x=x + 1, peaks=[peak], background=Background('power', {'scale': 0, 'exponent': 1})),
             'fit.power_scale'),
            (lambda: fit_peaks(np.ones(200_000), x=np.arange(200_000.0), peaks=[_model('gaussian', k, 1) for k in range(1, 90)]),
             'fit.too_large'),
            (lambda: start_peaks(y, x=x, at=[5], widths=[1, 2]), 'fit.count'),
            (lambda: start_peaks(y, x=x, at=[5], shape='debye'), 'fit.shape_log'),
            (lambda: start_peaks(y, x=x, at=[-5], shape='debye', log_x=True), 'fit.position_log'),
            (lambda: Background('cubic', {}), 'fit.background')):
        with pytest.raises(PlotlibValueError) as caught:
            call()
        assert caught.value.key == key and str(caught.value)
    for call, key in ((lambda: fit_peaks(y * 1j, x=x, peaks=[peak]), 'fit.complex'),
                      (lambda: fit_peaks(y, x=x, peaks=['peak']), 'fit.peak_type')):          # type: ignore[list-item]
        with pytest.raises(PlotlibTypeError) as caught:
            call()
        assert caught.value.key == key


def test_shoulders_find_what_peaks_cannot():
    """肩峰的位置和宽度大致对；有自己峰顶的峰、单个峰的两翼、斜坡和纯噪声都不算；向下的同样能找。"""
    x = np.linspace(0, 100, 2001)

    def bump(center: float, height: float, sigma: float) -> np.ndarray:
        return height * np.exp(-(x - center) ** 2 / (2 * sigma ** 2))

    hidden = bump(30, 1, 3) + bump(36.5, 0.4, 3) + bump(70, 0.8, 4)
    assert len(peaks(hidden, x=x)) == 2
    for sign, direction in ((1, 'up'), (-1, 'down')):
        for order in (slice(None), slice(None, None, -1)):
            (place, width), = shoulders(sign * hidden[order], x=x[order], direction=direction)
            assert place == pytest.approx(36.5, abs=1.5) and 3 < width < 9
    for plain in (bump(30, 1, 3) + bump(70, 0.8, 4), 1 / (1 + ((x - 50) / 2) ** 2), 0.3 * x, np.zeros(x.size)):
        assert shoulders(plain, x=x).shape == (0, 2)
    noisy = sum(len(shoulders(np.random.default_rng(seed).standard_normal(1000), x='index')) for seed in range(20))
    assert noisy <= 2
    with raises_key(PlotlibValueError, 'compute.peaks_details_column', shape=(10, 2)):
        shoulders(np.zeros((10, 2)), x='index')
