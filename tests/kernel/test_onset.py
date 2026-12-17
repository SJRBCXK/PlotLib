"""以已知起点的合成信号验证各算法的定位误差，以实际压电弛豫数据验证默认参数。

验证集统一用 x = 0～2 秒、2001 个点（1 ms 一个点），起点在 0.6 s，变化幅度 1：
    step 阶跃、ramp 斜坡（0.4 s 升满）、exp 指数上升（时间常数 0.08 s）、relax 突升后弛豫（时间常数 0.3 s）、
    smooth S 形（0.2 s 升满，起点处一阶导数连续）、slow 慢指数（时间常数 0.4 s）、burst 爆发（均值不变、方差变大）。
噪声是固定种子的白噪声，漂移是整段线性上升 0.1；「先低通」是加噪声后用 butterworth 低通。

integral 和 aic 的判据是相对的（不估计噪声），尺度要按数据给：这套验证集用 SCALE（平滑 0.161 s、
窗口 0.025 s、阈值 25%）。默认设置（11 点、10 点、5%）用 50 Hz 的压电弛豫样例验证。
合成信号的起点都是明确的拐角，SCALE 里用 locate='knee'（外推起始点）；默认的 'departure' 见专门的测试。
"""
import warnings
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from conftest import raises_key

from plotlib.compute import butterworth, onset, onset_details, run_operation
from plotlib.dataset import DataSet
from plotlib.errors import PlotlibTypeError, PlotlibValueError
from plotlib.selection import select

nan, inf = np.nan, np.inf
T0 = 0.6
t = np.linspace(0, 2, 2001)
SCALE: dict[str, Any] = {'smooth': 0.161, 'window': 0.025, 'threshold': 25, 'locate': 'knee'}   # 这套验证集的尺度
PIEZO = Path(__file__).parent / 'data' / 'piezo_relax_onset.csv'


def clean(name: str, x: np.ndarray = t) -> np.ndarray:
    """不带噪声的信号，起点 T0。"""
    u = np.clip(x - T0, 0, None)
    s = np.clip(u / 0.2, 0, 1)
    return {
        'step': (x >= T0) * 1.0,
        'ramp': np.clip(u / 0.4, 0, 1),
        'exp': 1 - np.exp(-u / 0.08),
        'relax': np.where(x >= T0, np.exp(-u / 0.3), 0.0),
        'smooth': 3 * s ** 2 - 2 * s ** 3,
        'slow': 1 - np.exp(-u / 0.4),
    }[name]


def signal(name: str, noise: float, drift: float = 0.0, seed: int = 1, x: np.ndarray = t,
           lowpass: float | None = None) -> np.ndarray:
    """带噪声和漂移的信号；burst 是 0.6～1.1 s 的随机爆发叠在噪声上；给 *lowpass* 时最后低通（Hz）。"""
    rng = np.random.default_rng(seed)
    if name == 'burst':
        y = noise * rng.standard_normal(x.size)
        inside = (x >= T0) & (x < T0 + 0.5)
        y[inside] += rng.standard_normal(inside.sum()) * np.sin(np.pi * (x[inside] - T0) / 0.5) ** 0.5
    else:
        y = clean(name, x) + noise * rng.standard_normal(x.size)
    y = y + drift * x / x[-1]
    return y if lowpass is None else butterworth(y, x=x, cutoff=lowpass)


def test_onset_algorithms_find_known_start():
    """每种算法在主打的信号上找回起点（误差单位是秒，1 ms 一个点）：
    - integral（默认，给合适的尺度）：阶跃、斜坡、指数、弛豫、S 形、慢指数，噪声 0.01～0.05，有没有漂移、
      先低通 100 Hz 或 20 Hz 都行（判据相对于信号自身的变化量，不管噪声是白的还是滤过的）；
    - threshold：数值特征在没有漂移时同样准，导数特征不怕漂移，能量特征抓爆发；
    - aic（同样的尺度粗定）：阶跃和弛豫在噪声 0.2 时仍精确，爆发（方差突变）也行；
    - wavelet：阶跃、弛豫、指数，噪声 0.01～0.2、有漂移也行；完全没有噪声时（加上斜坡，给不给安静段）也行。
    同样的输入总得到同样的结果。"""
    tolerance = {'step': 0.003, 'relax': 0.003, 'exp': 0.02, 'ramp': 0.03, 'slow': 0.03, 'smooth': 0.04}
    every = ('step', 'relax', 'exp', 'ramp', 'slow', 'smooth')
    cases: list[tuple[dict[str, Any], tuple[str, ...], tuple[float, ...], tuple[float, ...], float | None]] = [
        # (参数, 信号, 噪声, 漂移, 低通)
        (SCALE, every, (0.01, 0.05), (0.0, 0.1), None),
        (SCALE, every, (0.05,), (0.0,), 100),
        (SCALE, every, (0.05,), (0.0,), 20),
        ({'algorithm': 'threshold'}, every, (0.01, 0.05), (0.0,), None),
        ({'algorithm': 'threshold', 'feature': 'derivative'}, ('step', 'relax', 'exp', 'smooth'), (0.01, 0.05),
         (0.0, 0.1), None),
        ({'algorithm': 'aic', **SCALE}, ('step', 'relax'), (0.01, 0.05, 0.2), (0.0, 0.1), None),
        ({'algorithm': 'aic', **SCALE}, ('exp',), (0.01, 0.05), (0.0,), None),
        ({'algorithm': 'wavelet'}, ('step', 'relax', 'exp'), (0.01, 0.05), (0.0, 0.1), None),
        ({'algorithm': 'wavelet'}, ('step', 'relax'), (0.2,), (0.0, 0.1), None),
        ({'algorithm': 'wavelet'}, ('step', 'relax', 'exp', 'ramp'), (0.0,), (0.0,), None),
        ({'algorithm': 'wavelet', 'baseline': 0.4}, ('step', 'relax', 'exp', 'ramp'), (0.0,), (0.0,), None),
    ]
    for kwargs, names, noises, drifts, lowpass in cases:
        for name in names:
            for noise in noises:
                for drift in drifts:
                    y = signal(name, noise, drift, lowpass=lowpass)
                    found = onset(y, x=t, **kwargs)
                    assert found.shape == (1,)
                    label = f'{kwargs} {name} noise={noise} drift={drift} lowpass={lowpass}: {found[0]}'
                    assert abs(found[0] - T0) <= tolerance[name], label
                    assert onset(y, x=t, **kwargs)[0] == found[0], label         # 不用随机数，结果可重复
    bursts: list[dict[str, Any]] = [{'algorithm': 'threshold', 'feature': 'energy'}, {'algorithm': 'aic', **SCALE}]
    for kwargs in bursts:
        for seed in range(4):
            found = onset(signal('burst', 0.05, seed=seed), x=t, **kwargs)[0]
            assert abs(found - T0) <= 0.02, (kwargs, seed, found)


def test_onset_finds_real_loading_start():
    """以 50 Hz 的压电弛豫样例核对默认积分法，首次偏离和外推拐点都应落在目测值的两个采样点内。

    样例位移分辨率为 1e-5 mm，加载前安静段约 0.3 s。relax-1 的力通道在主加载前还有一个小台阶，
    台阶前只记录了 7 个点，短于默认平滑与分窗需要的安静段。这个通道的数据保留，跳过参考值断言。
    """
    data = pd.read_csv(PIEZO)
    expected = {   # 样品: ((力, 位移) 的第一次偏离, (力, 位移) 的拐角)，单位 s
        'Mg10-1mm-relax-1': ((None, 0.31), (None, 0.38)),
        'Mg10-1mm-relax-7': ((0.39, 0.31), (0.40, 0.38)),
        'Mg10-1mm-relax-20': ((0.39, 0.31), (0.40, 0.38)),
        'Mg10-rev-1mm-relax-5': ((0.39, 0.32), (0.42, 0.40)),
        'Mg10-revback-4mm-relax-1': ((0.31, 0.29), (0.32, 0.34)),
    }
    for name, (departures, knees) in expected.items():
        sample = data[data['sample'] == name]
        x = np.asarray(sample['t_s'], dtype=float)
        for column, departure, knee in zip(('force_N', 'displacement_mm'), departures, knees):
            if departure is None:
                continue
            y = np.asarray(sample[column], dtype=float)
            found = onset(y, x=x)[0]
            assert abs(found - departure) <= 0.04, (name, column, 'departure', found)
            found = onset(y, x=x, locate='knee')[0]
            assert abs(found - knee) <= 0.04, (name, column, 'knee', found)


def test_onset_locate_choices():
    """integral 的定位：'knee' 是两段直线交点（拐角），尖锐的起点上精确；默认的 'departure' 在往回走到导数回到
    基线的点（偏早约半个平滑窗口）和拐角之间取中点（往回走的点更晚时取它），所以尖锐的起点上早约 1/4 个平滑窗口；
    写错报错。"""
    for name in ('step', 'relax'):
        y = signal(name, 0.05)
        knee = onset(y, x=t, **SCALE)[0]
        departure = onset(y, x=t, **{**SCALE, 'locate': 'departure'})[0]
        assert abs(knee - T0) <= 0.003, name
        assert -0.161 / 2 <= departure - T0 <= -0.01, (name, departure)     # 早，但不超过半个平滑窗口
    with raises_key(PlotlibValueError, 'compute.onset_locate', value='middle'):
        onset(signal('step', 0.05), x=t, locate='middle')


def test_onset_ignores_what_is_not_a_start():
    """常数、全是 NaN 时各算法都得 NaN，不报错、不警告；纯噪声时 threshold、wavelet 得 NaN，integral、aic 的判据
    是相对的（没有绝对尺度），会给出噪声里最显著的一次变化，所以不能用它们判断「有没有变化」。
    起点前的单个尖峰骗不过 integral、数值阈值和 AIC；threshold、wavelet 只找向上时向下的阶跃不算，找向下或
    两个方向都行，没有噪声的单个尖峰前后一样高，只找一个方向时都不算；integral 找第一次偏离，不分方向；
    逐列各算各的。"""
    algorithms: list[dict[str, Any]] = [dict(SCALE), {'algorithm': 'threshold'},
                                        {'algorithm': 'threshold', 'feature': 'derivative'},
                                        {'algorithm': 'threshold', 'feature': 'energy'}, {'algorithm': 'aic', **SCALE},
                                        {'algorithm': 'wavelet'}]
    noise = signal('step', 0.05) - clean('step')
    with warnings.catch_warnings():
        warnings.simplefilter('error')
        for kwargs in algorithms:
            for y in (np.zeros(t.size), np.full(t.size, nan)):
                assert np.isnan(onset(y, x=t, **kwargs)).all(), kwargs
            found = onset(noise, x=t, **kwargs)[0]
            relative = kwargs.get('algorithm', 'integral') in ('integral', 'aic')
            assert np.isfinite(found) if relative else np.isnan(found), kwargs
    spiked = signal('step', 0.05)
    spiked[300] += 1.0
    steady: list[dict[str, Any]] = [dict(SCALE), {'algorithm': 'threshold'}, {'algorithm': 'aic', **SCALE}]
    for kwargs in steady:
        assert abs(onset(spiked, x=t, **kwargs)[0] - T0) <= 0.003, kwargs
    down = 1 - signal('step', 0.05)
    directed: list[dict[str, Any]] = [{'algorithm': 'threshold'}, {'algorithm': 'wavelet'}]
    for kwargs in directed:
        assert np.isnan(onset(down, x=t, direction='up', **kwargs)[0]), kwargs
        for direction in ('down', 'both'):
            assert abs(onset(down, x=t, direction=direction, **kwargs)[0] - T0) <= 0.003, (kwargs, direction)
    spike = np.zeros(t.size)
    spike[600] = 1.0
    for direction in ('up', 'down'):
        assert np.isnan(onset(spike, x=t, algorithm='wavelet', direction=direction)[0]), direction
    for kwargs in (dict(SCALE), {'algorithm': 'aic', **SCALE}):
        for direction in ('up', 'down'):
            assert abs(onset(down, x=t, direction=direction, **kwargs)[0] - T0) <= 0.003, (kwargs, direction)
    both = onset(np.column_stack([signal('step', 0.05), np.zeros(t.size), signal('relax', 0.05)]), x=t, **SCALE)
    assert both.shape == (1, 3) and np.isnan(both[0, 1])
    np.testing.assert_allclose(both[0, [0, 2]], [T0, T0], atol=0.003)


def test_onset_follows_x():
    """起点按 x 给出：x 换成毫秒、长度参数也换成毫秒时结果相同；x='index' 按行序号找，长度参数是点数，结果是行号，
    写成别的字符串报错；不等距 x 插值到等距网格后照样找到，起点换成 x 最近的真实数据点（诊断的 onset 相同）；
    x 递减时按行序找（结果仍是 x 的值）；x 或 y 不是有限值的行跳过；有效点太少得 NaN；0 行照常；
    手动给安静段长度；x 要严格单调。"""
    y = signal('exp', 0.02)
    found = onset(y, x=t, **SCALE)[0]
    ms = onset(y, x=t * 1000, smooth=161, window=25, threshold=25, locate='knee')[0]
    assert abs(ms / 1000 - found) < 1e-9
    rows = onset(y, x='index', smooth=161, window=25, threshold=25, locate='knee')[0]     # 按行序号：长度是点数
    assert rows == onset(y, x=np.arange(t.size), smooth=161, window=25, threshold=25, locate='knee')[0]
    assert abs(rows - found * 1000) < 1e-6 and rows == round(rows)
    assert np.array_equal(onset_details(y, x='index', **SCALE).x, np.arange(t.size))
    for function in (onset, onset_details):
        with raises_key(PlotlibTypeError, 'compute.x_text', name=function.__name__, value='rows'):
            function(y, x='rows')
    assert abs(onset(y, x=t * 1000, smooth=41, baseline=300)[0] / 1000
               - onset(y, x=t, smooth=0.041, baseline=0.3)[0]) < 1e-9
    rng = np.random.default_rng(0)
    uneven = np.sort(np.concatenate([[0.0, 2.0], rng.uniform(0, 2, 2999)]))
    for locate in ('knee', 'departure'):
        settings: dict[str, Any] = SCALE | {'locate': locate}
        found = onset(signal('exp', 0.02, x=uneven), x=uneven, **settings)[0]
        assert abs(found - T0) <= 0.02 and found in uneven, locate                     # 真实数据点，不是网格点
        details = onset_details(signal('exp', 0.02, x=uneven), x=uneven, **settings)
        assert details.onset == found and abs(details.detected - found) < 0.1, locate
    dense_then_sparse = np.concatenate([np.linspace(0, 1, 1500, endpoint=False), np.linspace(1, 2, 501)])
    found = onset(signal('step', 0.02, x=dense_then_sparse), x=dense_then_sparse, **SCALE)[0]
    assert found in dense_then_sparse and abs(found - T0) <= 0.003                    # 网格第 k 点不是原始第 k 行
    backward = 2 - t                                                    # 行序上从 2 s 走到 0 s，起点在 x = 1.4
    assert abs(onset(signal('step', 0.02), x=backward, **SCALE)[0] - (2 - T0)) <= 0.003
    holed = signal('step', 0.02)
    holed[[100, 700]] = nan
    holed_x = t.copy()
    holed_x[[200, 900]] = inf
    assert abs(onset(holed, x=holed_x, **SCALE)[0] - T0) <= 0.003
    assert np.isnan(onset(np.arange(10.0), x=np.arange(10.0))[0])            # 点太少
    assert onset(np.empty((0, 2)), x=np.empty(0)).shape == (1, 2)
    assert np.isnan(onset(np.empty((0, 2)), x=np.empty(0))).all()
    assert abs(onset(signal('step', 0.05), x=t, baseline=0.5, **SCALE)[0] - T0) <= 0.003
    for bad in ([0.0, 1.0, 1.0, 2.0], [0.0, 1.0, 0.5, 2.0], [0.0, 1.0, nan, 0.5, 2.0]):
        with raises_key(PlotlibValueError, 'compute.onset_x_monotonic'):
            onset(np.ones(len(bad)), x=np.array(bad))


def test_onset_survives_extremes():
    """数值的极端情况不报错、不警告：
    - 幅值 1e±200 时各算法的起点和幅值 1 时相同（误差不超过一个点），onset_details 的特征曲线、基线和阈值带
      仍是原信号的单位（能量是平方，AIC 只差一个常数）；
    - 记录很短、平滑窗口比记录还长时用平滑的算法得 NaN；
    - 给的安静段比整条记录还长时，onset_details 的安静段止于最后一个点；
    - x 的跨度接近浮点上限时照样找到。"""
    y = signal('exp', 0.02)
    burst = signal('burst', 0.05)
    every: list[dict[str, Any]] = [dict(SCALE), {'algorithm': 'threshold'},
                                   {'algorithm': 'threshold', 'feature': 'derivative'},
                                   {'algorithm': 'threshold', 'feature': 'energy'}, {'algorithm': 'aic', **SCALE},
                                   {'algorithm': 'wavelet'}]
    with warnings.catch_warnings():
        warnings.simplefilter('error')
        for kwargs in every:
            base = burst if kwargs.get('feature') == 'energy' else y
            plain = onset_details(base, x=t, **kwargs)
            for factor in (1e200, 1e-200):
                assert abs(onset(base * factor, x=t, **kwargs)[0] - plain.onset) <= 0.001, (kwargs, factor)
            for factor in (1e150, 1e-150):                      # 能量是平方，1e±200 的平方超出浮点范围
                scaled = onset_details(base * factor, x=t, **kwargs)
                algorithm = kwargs.get('algorithm', 'integral')
                if algorithm == 'aic':                          # 方差乘 factor²：AIC 整体加 (n − 1)·ln factor²
                    shift = scaled.feature - plain.feature
                    finite = np.isfinite(shift)
                    np.testing.assert_allclose(shift[finite], (finite.sum() + 2) * np.log(factor ** 2), rtol=1e-9)
                    continue
                power = 0 if algorithm == 'wavelet' else 2 if kwargs.get('feature') == 'energy' else 1
                np.testing.assert_allclose(scaled.feature, plain.feature * factor ** power, rtol=1e-9,
                                           err_msg=str(kwargs))
                np.testing.assert_allclose([scaled.level, *scaled.band],
                                           np.array([plain.level, *plain.band]) * factor ** power, rtol=1e-9)
        for count in (16, 20, 32):
            x = np.linspace(0, 1, count)
            short = (x > 0.5) + 0.01 * np.random.default_rng(0).standard_normal(count)
            for kwargs in every[:-1]:                           # wavelet 不用平滑
                assert np.isnan(onset(short, x=x, **{**kwargs, 'smooth': 1.0})[0]), (count, kwargs)
        noise = signal('step', 0.05) - clean('step')
        for kwargs in every:
            found = onset_details(noise, x=t, baseline=5, **kwargs)
            assert np.isnan(found.quiet[1]) or found.quiet[1] <= t[-1], kwargs
        huge = (t - 1) * 1e308                                  # x 的跨度接近浮点上限，起点在 x = −0.4e308
        statistical: list[dict[str, Any]] = [{'algorithm': 'threshold'}, {'algorithm': 'wavelet'}]
        for kwargs in statistical:
            assert abs(onset(signal('step', 0.02), x=huge, **kwargs)[0] / 1e308 - (T0 - 1)) <= 0.003, kwargs


def test_onset_checks_parameters():
    """参数：只查所选算法用得到的（aic 用 integral 粗定，查同样的参数；方向和 h 只有 threshold、wavelet 用）；
    方式、方向、特征只认列出的几种；
    长度（x 的单位）和倍数是正的有限实数或 None；百分比在 0 和 100 之间；小波名要是 PyWavelets 的离散小波，
    层数是 1～10 的整数；复数报错。"""
    y = signal('step', 0.05)
    calls: list[tuple[dict[str, Any], type, str, dict[str, Any]]] = [   # (参数, 错误类型, 键, 要核对的参数)
        ({'algorithm': 'cusum'}, PlotlibValueError, 'compute.onset_algorithm', {'value': 'cusum'}),
        ({'algorithm': 'threshold', 'direction': 'left'}, PlotlibValueError, 'compute.onset_direction',
         {'value': 'left'}),
        ({'algorithm': 'wavelet', 'direction': 1}, PlotlibValueError, 'compute.onset_direction', {'value': 1}),
        ({'algorithm': 'threshold', 'feature': 'slope'}, PlotlibValueError, 'compute.onset_feature',
         {'value': 'slope'}),
        ({'baseline': 0}, PlotlibValueError, 'compute.onset_length', {'name': 'baseline', 'value': 0}),
        ({'smooth': -1}, PlotlibValueError, 'compute.onset_length', {'name': 'smooth'}),
        ({'smooth': inf}, PlotlibValueError, 'compute.onset_length', {'name': 'smooth'}),
        ({'smooth': '5'}, PlotlibTypeError, 'compute.onset_length', {'name': 'smooth'}),
        ({'window': True}, PlotlibTypeError, 'compute.onset_length', {'name': 'window'}),
        ({'algorithm': 'aic', 'window': -1}, PlotlibValueError, 'compute.onset_length', {'name': 'window'}),
        ({'algorithm': 'threshold', 'hold': 0}, PlotlibValueError, 'compute.onset_length', {'name': 'hold'}),
        ({'algorithm': 'threshold', 'h': 0}, PlotlibValueError, 'compute.onset_h', {'value': 0}),
        ({'algorithm': 'wavelet', 'h': 'big'}, PlotlibTypeError, 'compute.onset_h', {'value': 'big'}),
        ({'quiet': 0}, PlotlibValueError, 'compute.onset_percent', {'name': 'quiet', 'value': 0}),
        ({'quiet': 100}, PlotlibValueError, 'compute.onset_percent', {'name': 'quiet'}),
        ({'threshold': 150}, PlotlibValueError, 'compute.onset_percent', {'name': 'threshold'}),
        ({'threshold': [5]}, PlotlibTypeError, 'compute.onset_percent', {'name': 'threshold'}),
        ({'algorithm': 'aic', 'quiet': 0}, PlotlibValueError, 'compute.onset_percent', {'name': 'quiet'}),
        ({'algorithm': 'aic', 'locate': 1}, PlotlibValueError, 'compute.onset_locate', {'value': 1}),
        ({'algorithm': 'wavelet', 'wavelet': 'morl'}, PlotlibValueError, 'compute.onset_wavelet', {'value': 'morl'}),
        ({'algorithm': 'wavelet', 'levels': 0}, PlotlibValueError, 'compute.onset_levels', {'value': 0}),
        ({'algorithm': 'wavelet', 'levels': 2.5}, PlotlibTypeError, 'compute.onset_levels', {'value': 2.5}),
    ]
    for kwargs, error, key, given in calls:
        with raises_key(error, key, **given):
            onset(y, x=t, **kwargs)
    onset(y, x=t, algorithm='aic', feature='slope', hold=-1, wavelet='morl', levels=0, h=-1,
          direction='left')                                                                 # 用不到的不查
    onset(y, x=t, h=-1, direction='left')
    onset(y, x=t, algorithm='threshold', locate='middle')
    onset(y, x=t, algorithm='wavelet', smooth=-1, window=-1, quiet=0, threshold=0, locate='middle')
    with raises_key(PlotlibTypeError, 'compute.onset_complex'):
        onset(y + 1j, x=t)


def test_onset_details_describe_the_decision():
    """onset_details 给出判定过程：等距网格上的 x、y 和特征曲线，安静段、基线和阈值带，检测点和精修后的起点；
    起点和 onset 相同；integral 的阈值带包住基线和安静段里的特征；找不到时起点为 NaN，其余照给。"""
    every: list[dict[str, Any]] = [dict(SCALE), {'algorithm': 'threshold'},
                                   {'algorithm': 'threshold', 'feature': 'energy'}, {'algorithm': 'aic', **SCALE},
                                   {'algorithm': 'wavelet'}]
    for kwargs in every:
        y = signal('burst', 0.05) if kwargs.get('feature') == 'energy' else signal('exp', 0.02)
        found = onset_details(y, x=t, **kwargs)
        assert found.algorithm == kwargs.get('algorithm', 'integral')
        assert found.x.shape == found.y.shape == found.feature.shape == t.shape, kwargs
        assert found.onset == onset(y, x=t, **kwargs)[0], kwargs
        assert found.x[0] <= found.quiet[0] < found.quiet[1] <= found.onset, kwargs
        assert np.isfinite(found.detected), kwargs
    found = onset_details(signal('exp', 0.02), x=t, **SCALE)
    inside = (found.x >= found.quiet[0]) & (found.x < found.quiet[1])
    low, high = found.band
    assert low < found.level < high
    assert (found.feature[inside] > low).mean() > 0.99 and (found.feature[inside] < high).mean() > 0.99
    assert abs(found.onset - found.detected) < 0.05             # 检测点在起点附近（平滑会让它偏早或偏晚）
    missing = onset_details(signal('step', 0.05) - clean('step'), x=t, algorithm='threshold')
    assert np.isnan(missing.onset) and np.isnan(missing.detected) and missing.feature.shape == t.shape


def test_onset_operation_gives_point_of_each_start():
    """登记的 onset：提取方式，每个样品每个通道给出起点的行号、x、y 三列，是同一个真实数据点；
    行号按原始行数（跳过的非有限行也算），标题依次是 index、x 的标题、y 的标题；未检出三列都是 NaN；参数照传；
    采样率不同、x 不等距的样品各按自己的 x 找；x='index' 时 x 列就是行号。"""
    uneven = np.concatenate([np.linspace(0, 1, 1500, endpoint=False), np.linspace(1, 2, 501)])
    ds = DataSet()
    for k, x in enumerate((t, np.linspace(0, 2, 4001), uneven)):
        y, z = signal('step', 0.05, x=x), signal('relax', 0.05, x=x)
        y[:3] = nan                                              # 开头 3 行不是有限值：检测时跳过，行号照算
        flat = np.ones_like(x) if k == 2 else z                  # 常数：未检出
        ds.expandata(DataSet().form_array(np.column_stack([x, y, flat]), [f'S{k}'] * 3, ['t(s)', 'y(V)', 'z(V)'], k,
                                          repeat_times=3))
    out = run_operation(select(ds, 'y(V)', 'z(V)'), 'onset', x=0, **SCALE)
    assert out.names == [f'S{k}_{part}' for k in range(3) for _ in range(2) for part in ('index', 'x', 'y')]
    assert out.units == ['index', 't(s)', 'y(V)', 'index', 't(s)', 'z(V)'] * 3
    assert out.sample_idx == [k for k in range(3) for _ in range(6)] and out.channel_idx == list(range(6)) * 3
    assert out.data.shape[0] == 1
    for k in range(3):
        x = ds.data[:, ds.column_positions[(k, 0)]]
        for channel in (1, 2):
            index, at_x, at_y = out.data[0, 6 * k + 3 * (channel - 1):][:3]
            if k == 2 and channel == 2:
                assert np.isnan([index, at_x, at_y]).all()
                continue
            assert index == int(index) and index >= 3, (k, channel)
            column = ds.data[:, ds.column_positions[(k, channel)]]
            assert (at_x, at_y) == (x[int(index)], column[int(index)]), (k, channel)
            assert abs(at_x - T0) <= 0.003, (k, channel)
            assert at_x == onset(column, x=x, **SCALE)[0], (k, channel)              # 和数组算子的 x 相同
    rows = run_operation(select(ds, 'y(V)'), 'onset', x='index', smooth=161, window=25, threshold=25, locate='knee')
    assert rows.units[:3] == ['index', 'index', 'y(V)']
    assert rows.data[0, 0] == rows.data[0, 1] and abs(rows.data[0, 0] - 600) <= 3
