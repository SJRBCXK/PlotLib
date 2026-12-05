"""验证 DataPlotter 公开绘图入口及结果状态。

用可控数据检查绘图范围、分图、轴和回调，同时覆盖结果容器和失败时是否留下图窗。

思路（Step 5）：不看图、不比像素，而是检查 matplotlib 对象的属性。
DataPlotter 的绘图方法返回结果容器（按计划的 key 取 DrawnFigure，四种方法同一形状），测试就从这里取：
  - 线的数据        line.get_xdata() / get_ydata()
  - 线型、颜色      line.get_linestyle() / get_color()
  - 坐标轴标题      ax.get_xlabel() / get_ylabel()
  - 图例文字        [t.get_text() for t in ax.get_legend().get_texts()]
  - 当前打开的图窗  plt.get_fignums()

后端在 conftest.py 里切到了 Agg（不弹窗），每个测试结束自动 plt.close('all')。

绘图计划的分组与配色规则见 ``test_plot_plan.py``，双后端对照见 ``test_backend_parity.py``。
本文件从 Matplotlib 图形对象检查图数、颜色、样式、回调、图例、尺寸和坐标轴。

数据来自 eis_dataset：每个样品 3 列 [Frequency(Hz), Zs'(ohm), Zs''(ohm)]，
S1 = S0 × 2，S2 = S0 × 3。
"""
import re
from typing import Any, assert_type

import matplotlib.pyplot as plt
import numpy as np
import pytest
from matplotlib.collections import PathCollection
from matplotlib.colors import to_rgba
from matplotlib.container import BarContainer
from matplotlib.lines import Line2D
from numpy.typing import NDArray
from conftest import raises_key, xy_curves

from plotlib.dataset import DataSet
from plotlib.errors import PlotlibAttributeError, PlotlibKeyError, PlotlibTypeError, PlotlibValueError
from plotlib.group import Group
from plotlib.plot_spec import AxesFormatter, AxisStyle, Layer, LegendStyle, LineStyle
from plotlib.plotter import DataPlotter
from plotlib.style import Backend

FREQ, ZS_RE, ZS_IM = 0, 1, 2      # 通道号


def legend_texts(ax):
    return [t.get_text() for t in ax.get_legend().get_texts()]


# ══════════════════════════════════════════════
# by='all'：所有样品画在同一张图
# ══════════════════════════════════════════════
def test_by_all_labels(eis_dataset):
    """坐标轴标题取单位，图例取样品名。"""
    ax = DataPlotter(eis_dataset, channel_x=FREQ, channel_y=ZS_RE).plot()['main'].axes['left']

    assert ax.get_xlabel() == 'Frequency(Hz)'
    assert ax.get_ylabel() == "Zs'(ohm)"
    assert legend_texts(ax) == ['S0', 'S1', 'S2']


def test_plotrange_limits_points(eis_dataset):
    """绘图点数上限截断参与绘制的数据。"""
    figures = DataPlotter(eis_dataset, plotrange=2).plot()
    for line in figures['main'].artists:
        assert len(line.get_xdata()) == 2


def test_neglog_y(eis_dataset):
    """负对数：数据取绝对值后画，刻度文字再补回负号。Zs'' 全为负数，正好用来测。"""
    plotter = DataPlotter(eis_dataset, channel_x=FREQ, channel_y=ZS_IM)
    m = plotter.plot(Layer(neglog_y=True))['main']

    np.testing.assert_array_equal(m.artists[0].get_ydata(), [1, 2, 3])
    assert m.axes['left'].yaxis.get_major_formatter()(2.0, 0) == '-2.00'


def artist_xy(
    artist: Line2D | PathCollection | BarContainer,
) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    """统一返回浮点 NumPy 坐标数组，避免宽泛类型影响切片和数值断言。"""
    if isinstance(artist, Line2D):
        return (
            np.asarray(artist.get_xdata(), dtype=np.float64),
            np.asarray(artist.get_ydata(), dtype=np.float64),
        )
    if isinstance(artist, PathCollection):                  # scatter：点坐标在 offsets 里
        offsets: NDArray[np.float64] = np.asarray(
            artist.get_offsets(), dtype=np.float64,
        )
        return offsets[:, 0], offsets[:, 1]
    if isinstance(artist, BarContainer):                    # bar：每根柱子是一个矩形
        return (
            np.asarray([r.get_x() + r.get_width() / 2 for r in artist], dtype=np.float64),
            np.asarray([r.get_height() for r in artist], dtype=np.float64),
        )
    raise TypeError(type(artist))


@pytest.mark.parametrize("kind, artist_type", [
    ('line',    Line2D),
    ('scatter', PathCollection),
])
def test_plot_kind(eis_dataset, kind, artist_type):
    """图层的画法决定画出的对象：类型对，且画的数据也对（只查类型的话，数据全画成 0 也能通过）。"""
    figures = DataPlotter(eis_dataset, channel_x=FREQ, channel_y=ZS_RE).plot(Layer(kind=kind))

    for k, artist in enumerate(figures['main'].artists):
        assert isinstance(artist, artist_type)
        x, y = artist_xy(artist)
        np.testing.assert_allclose(x, [1, 10, 100])
        np.testing.assert_allclose(y, np.array([10, 20, 30]) * (k + 1))


@pytest.mark.parametrize("figsize, expected", [
    (None,   {'all': (10, 8), 'group': (16, 12), 'sample': (12, 8)}),     # 不传：按 by 取默认尺寸（与原各方法相同）
    ((6, 4), {'all': (6, 4),  'group': (6, 4),   'sample': (6, 4)}),      # 传了：都用它
], ids=['default', 'override'])
def test_figsize(eis_dataset, figsize, expected):
    """构造时指定的 figsize 优先。为 None 时按分图方式使用默认尺寸。"""
    plotter = DataPlotter(eis_dataset, groups=Group(eis_dataset, {'A': {'num': [0, 1]}}), figsize=figsize)
    for by, size in expected.items():
        drawn = next(iter(plotter.plot(by=by).values()))
        assert tuple(drawn.fig.get_size_inches()) == size, by


# ──────────────────────────────────────────────
# 用户格式化器
# ──────────────────────────────────────────────
def test_formatters_are_called(eis_dataset):
    """三种 formatter 都被调用，且拿到的是正确的对象。"""
    received = {}

    def axes_formatter(ax, fig):
        received['axes'] = (ax, fig)

    def lines_formatter(lines):
        received['lines'] = lines

    def legend_formatter(legends):
        received['legends'] = legends

    m = DataPlotter(eis_dataset).plot(
        formatters=AxesFormatter(axes=axes_formatter, lines=lines_formatter, legend=legend_formatter),
    )['main']

    assert received['axes'] == (m.axes['left'], m.fig)
    assert received['lines'] == m.artists
    assert received['legends'] == [m.axes['left'].get_legend()]


def test_legend_follows_lines_formatter(eis_dataset):
    """
    回归测试：图例句柄是「创建时」的线条样式快照。
    lines_formatter 改了线型后必须重建图例，否则图例还是实线、和图对不上。
    """
    def dashed(lines):
        for line in lines:
            line.set_linestyle('--')

    ax = DataPlotter(eis_dataset).plot(formatters=AxesFormatter(lines=dashed))['main'].axes['left']
    assert [h.get_linestyle() for h in ax.get_legend().legend_handles] == ['--'] * 3


@pytest.mark.parametrize("by", ['all', 'sample'])
def test_legend_stays_in_place_after_lines_formatter(eis_dataset, by):
    """
    线条回调触发图例重建时，图例的位置和拖动设置保持不变。
    曾把已是像素坐标的锚点再按坐标轴换算一次，图例被移到画布外几十万像素处。渲染后才看得出来。
    """
    def legend_after_draw(**kwargs):
        drawn = next(iter(DataPlotter(eis_dataset).plot(by=by, **kwargs).values()))
        drawn.fig.canvas.draw()
        legend = drawn.axes['left'].get_legend()
        return legend.get_window_extent().p0, legend.get_draggable()

    before, draggable_before = legend_after_draw()
    after, draggable_after = legend_after_draw(formatters=AxesFormatter(lines=lambda lines: None))
    np.testing.assert_allclose(after, before)
    assert draggable_after == draggable_before


# ══════════════════════════════════════════════
# by='group'：把计划画对（分组规则本身在 test_plot_plan.py；
# 分组参数的约定在 test_backend_parity.py 里对两个绘图器一起测）
# ══════════════════════════════════════════════
def make_groups(dataset):
    """每次新建：Group 会原地格式化传入的配置，不能让测试共用同一个字典。"""
    return Group(dataset, {
        'A': {'num': [0, 1], 'linestyle': 'dash'},
        'B': {'num': [1, 2], 'linestyle': 'dot'},   # 样品 1 被 A、B 共用
    })


@pytest.mark.parametrize("merge, expected", [
    (False, {'A': [0, 1], 'B': [1, 2]}),
    (True,  {'main': [0, 1, 2]}),
], ids=['separate', 'merge'])
def test_one_figure_per_spec(eis_dataset, merge, expected):
    """计划里每张 FigureSpec 画成一张 matplotlib 图：figures 的键是 FigureSpec.key，每张图的线与计划的曲线一一对应。"""
    figures = DataPlotter(eis_dataset, groups=make_groups(eis_dataset)).plot(by='group', merge_groups=merge)

    assert {key: [c.sample_idx for c in xy_curves(drawn)] for key, drawn in figures.items()} == expected
    assert len(plt.get_fignums()) == len(expected)


@pytest.mark.parametrize("style, expected", [
    ({'linestyle': 'dash'},  {'linestyle': '--'}),
    ({'marker': 'circle'},   {'marker': 'o'}),
    ({'color': (255, 0, 0)}, {'color': (1.0, 0.0, 0.0, 1.0)}),
    ({'color': '#00ff00'},   {'color': (0.0, 1.0, 0.0, 1.0)}),
    ({},                     {'linestyle': '-', 'marker': 'None'}),   # 没写：linestyle 默认实线、无标记
], ids=['dash', 'marker', 'rgb', 'hex', 'no-style'])
def test_group_style_translated(eis_dataset, style, expected):
    """
    分组写了的样式翻译成 matplotlib 原生值、应用到这组的线上（标准写法 → style.translate_*(v, 'matplotlib')）。
    哪种模式下哪条线用谁的样式是计划的规则（test_plot_plan.py），这里只用分离模式。
    自定义虚线的翻译见 test_style.py（matplotlib 的 get_linestyle 对任何虚线都返回 '--'，看不出段长）。
    """
    groups = Group(eis_dataset, {'A': {'num': [0, 1], **style}})
    lines = DataPlotter(eis_dataset, groups=groups).plot(by='group')['A'].artists
    getters = {
        'linestyle': lambda line: line.get_linestyle(),
        'marker':    lambda line: line.get_marker(),
        'color':     lambda line: to_rgba(line.get_color()),
    }
    for line in lines:
        for field, value in expected.items():
            assert getters[field](line) == value, field


@pytest.mark.parametrize("linestyle, expected", [
    ('solid', '-'),
    ('dot',   ':'),
])
def test_group_without_linestyle_uses_default_linestyle(eis_dataset, linestyle, expected):
    """分组没写线型时用绘图器的全局线型 lines=LineStyle(linestyle=...)（经 rc_context 生效）。"""
    groups = Group(eis_dataset, {'A': {'num': [0, 1]}})
    figures = DataPlotter(eis_dataset, groups=groups, lines=LineStyle(linestyle=linestyle)).plot(by='group')
    assert all(a.get_linestyle() == expected for a in figures['A'].artists)


def test_global_lines_and_standard_words(eis_dataset):
    """
    全局的线 lines=LineStyle(...)（原 line_width / linestyle 参数）：默认实线、线宽 3；只写要改的，其余沿用默认；
    只收标准写法（后端写法 '-' 报错）；不收颜色（颜色按样品配色）。
    """
    lines = DataPlotter(eis_dataset).plot()['main'].artists
    assert all((line.get_linestyle(), line.get_linewidth()) == ('-', 3) for line in lines)

    lines = DataPlotter(eis_dataset, lines=LineStyle(linestyle='dash')).plot()['main'].artists
    assert all((line.get_linestyle(), line.get_linewidth()) == ('--', 3) for line in lines)

    with pytest.raises(ValueError):
        DataPlotter(eis_dataset, lines=LineStyle(linestyle='-'))
    with raises_key(PlotlibValueError, 'plotter.lines_color'):
        DataPlotter(eis_dataset, lines=LineStyle(color='red'))


def test_lines_formatter_overrides_group_style(eis_dataset):
    """优先级：默认样式 < 分组样式 < 用户 formatter（formatter 最后执行）。"""
    from plotlib.formatters import make_lines_formatter
    figures = DataPlotter(eis_dataset, groups=make_groups(eis_dataset)).plot(
        by='group',
        formatters=AxesFormatter(lines=make_lines_formatter(LineStyle(linestyle='dashdot'))),
    )
    for drawn in figures.values():
        assert all(a.get_linestyle() == '-.' for a in drawn.artists)


def test_by_group_without_groups_raises(eis_dataset):
    """
    按组绘图要求至少一个分组。
    """
    with raises_key(PlotlibValueError, 'plan.by_group_without_groups'):
        DataPlotter(eis_dataset).plot(by='group')


# ══════════════════════════════════════════════
# 按样品分图时，每个样品对应一张图。
# ══════════════════════════════════════════════
def test_by_sample_xy(eis_dataset):
    """按样品分图时使用对应的 X、Y 通道。"""
    figures = DataPlotter(eis_dataset).plot(Layer(ZS_RE, ZS_IM), by='sample')

    assert list(figures) == [0, 1, 2]           # 以样品号为键
    s1 = figures[1]
    np.testing.assert_array_equal(s1.artist(1).get_xdata(), [20, 40, 60])
    np.testing.assert_array_equal(s1.artist(1).get_ydata(), [-2, -4, -6])
    assert s1.axes['left'].get_xlabel() == "Zs'(ohm)"
    assert s1.axes['left'].get_ylabel() == "Zs''(ohm)"


def test_by_sample_keeps_default_color(eis_dataset):
    """一张图只有一条线，不按样品换色：仍是 matplotlib 默认颜色序列的第一个色（计划里色带位置为 None）。"""
    figures = DataPlotter(eis_dataset).plot(Layer(ZS_RE, ZS_IM), by='sample')
    for drawn in figures.values():
        [line] = drawn.artists
        assert to_rgba(line.get_color()) == to_rgba('#1f77b4')


@pytest.mark.parametrize("figsize, expected", [
    (None,   (12, 8)),       # 不传：与以前相同
    ((6, 4), (6, 4)),        # 传了：xy 与双 Y 轴也用它（以前写死 (12, 8)，忽略了 figsize）
], ids=['default', 'override'])
def test_figsize_xy_and_dual_y(eis_dataset, figsize, expected):
    """显式图形尺寸同时适用于 XY 和双 Y 轴图。"""
    plotter = DataPlotter(eis_dataset, figsize=figsize)
    xy = plotter.plot(Layer(ZS_RE, ZS_IM), by='sample')[0].fig
    assert tuple(xy.get_size_inches()) == expected
    dual = plotter.plot([Layer(0, 1), Layer(FREQ, ZS_IM, side='right')], by='sample')[0].fig
    assert tuple(dual.get_size_inches()) == expected


# ══════════════════════════════════════════════
# 每个样品一张双 Y 轴图
# ══════════════════════════════════════════════
def test_dual_y(eis_dataset):
    # 两侧故意用不同的 X 列：用同一列的话，右轴错用左轴的 X 也看不出来
    """双 Y 轴曲线分别绑定正确的 X、Y 通道和坐标轴。"""
    figures = DataPlotter(eis_dataset).plot([Layer(FREQ, ZS_RE), Layer(ZS_RE, ZS_IM, side='right')], by='sample')

    assert list(figures) == [0, 1, 2]
    s0 = figures[0]
    np.testing.assert_array_equal(s0.artist(0).get_xdata(), [1, 10, 100])
    np.testing.assert_array_equal(s0.artist(0).get_ydata(), [10, 20, 30])
    np.testing.assert_array_equal(s0.artist(0, 'right').get_xdata(), [10, 20, 30])
    np.testing.assert_array_equal(s0.artist(0, 'right').get_ydata(), [-1, -2, -3])
    assert s0.artist(0).get_color() == 'red'
    assert s0.artist(0, 'right').get_color() == 'blue'
    assert s0.axes['right'].get_shared_x_axes().joined(s0.axes['left'], s0.axes['right'])   # 共享 X 轴
    assert len(plt.get_fignums()) == 3                                  # twinx 不新建图窗


def test_dual_y_figure_formatter(eis_dataset):
    """整图回调 (fig, axes)：每个样品调用一次，拿到这张图和左右两根轴（原 custom_formatter(ax1, ax2, fig)）。"""
    received = []
    figures = DataPlotter(eis_dataset).plot(
        [Layer(0, 1), Layer(FREQ, ZS_IM, side='right')],
        by='sample',
        figure_formatter=lambda fig, axes: received.append((fig, axes)),
    )
    assert len(received) == 3
    first = figures[0]
    assert received[0] == (first.fig, first.axes) and set(first.axes) == {'left', 'right'}


# ══════════════════════════════════════════════
# 结果形状（6.5）：四种方法都是 {计划的 key: DrawnFigure}
# ══════════════════════════════════════════════
def test_artist_lookup_by_sample(eis_dataset):
    """
    按样品号（和轴）取线：分组图里同一样品可在多张图；双 Y 轴图里同一样品有左右两条线，靠 axis 区分。
    找不到 → KeyError。
    """
    group = DataPlotter(eis_dataset, groups=make_groups(eis_dataset)).plot(by='group')
    np.testing.assert_array_equal(group['B'].artist(1).get_ydata(), [20, 40, 60])

    dual = DataPlotter(eis_dataset).plot([Layer(0, 1), Layer(FREQ, ZS_IM, side='right')], by='sample')[0]
    assert dual.artist(0).get_color() == 'red'
    assert dual.artist(0, 'right').get_color() == 'blue'

    with pytest.raises(KeyError):
        group['A'].artist(2)            # 样品 2 不在 A 组


def test_group_color_applies_to_scatter(eis_dataset):
    """
    分组颜色在绘制时应用于折线和散点。
    以前只对折线生效（先用色带色画，再只给折线覆盖样式）。柱状图的颜色在 plot_bars（第 4 节第二步）测。
    """
    groups = Group(eis_dataset, {'A': {'num': [0, 1], 'color': (255, 0, 0)}})
    artist = DataPlotter(eis_dataset, groups=groups).plot(Layer(kind='scatter'), by='group')['A'].artist(0)
    np.testing.assert_allclose(artist.get_facecolor()[0][:3], (1.0, 0.0, 0.0))


# ══════════════════════════════════════════════
# 配色：计划给的色带位置 → matplotlib 颜色（位置怎么算见 test_plan_helpers.py、test_plot_plan.py）
# sparse_dataset 的样品号是 0、5、9
# ══════════════════════════════════════════════
PLASMA = plt.get_cmap('plasma')       # DataPlotter 默认色带


# ══════════════════════════════════════════════
# 负对数刻度（取绝对值在计划里；刻度文字补负号是 matplotlib 的事）
# ══════════════════════════════════════════════
# 一个负号 + 数字：线性轴的负号由 matplotlib 的格式器写（Unicode 的 '−'），对数轴是加在前面的 '-'；
# 刻度 0 取负还是 '0'。双负号（如 '-−2.5'）不匹配。
NEGATIVE_NUMBER = r'0(\.0+)?|[-−]\d+(\.\d+)?'


def test_neglog_x(eis_dataset):
    """
    X 轴负对数：用 Zs''（全负）当 X。多线图横轴没有预设格式，用的是 matplotlib 默认格式器：
    它要渲染时收到刻度位置才写得出数字，所以先渲染再看刻度文字。
    """
    plotter = DataPlotter(eis_dataset, channel_x=ZS_IM, channel_y=ZS_RE)
    m = plotter.plot(Layer(neglog_x=True))['main']

    np.testing.assert_array_equal(m.artists[0].get_xdata(), [1, 2, 3])
    m.fig.canvas.draw()
    labels = [label.get_text() for label in m.axes['left'].get_xticklabels() if label.get_text()]
    assert labels and all(re.fullmatch(NEGATIVE_NUMBER, text) for text in labels)


def test_neglog_both_axes_keep_their_own_format(eis_dataset):
    """
    两轴同时负对数时各用各的格式。两轴格式故意设成不同，否则看不出区别。
    回归：X、Y 的 lambda 曾共用一个变量（闭包晚绑定），X 轴用上了 Y 轴的格式。
    """
    from plotlib.formatters import make_axes_formatter

    fmt = make_axes_formatter(x=AxisStyle(format='{x:.1f}'), y=AxisStyle(format='{y:.3f}'))
    ax = DataPlotter(eis_dataset, channel_x=ZS_IM, channel_y=ZS_IM).plot(
        Layer(neglog_x=True, neglog_y=True),
        formatters=AxesFormatter(axes=fmt),
    )['main'].axes['left']

    assert ax.xaxis.get_major_formatter()(2.0, 0) == '-2.0'
    assert ax.yaxis.get_major_formatter()(2.0, 0) == '-2.000'


@pytest.mark.parametrize("draw, axis", [
    (lambda ds: DataPlotter(ds).plot(Layer(ZS_IM, ZS_RE, neglog_x=True), by='sample'), 'x'),
    (lambda ds: DataPlotter(ds).plot(
        [Layer(FREQ, ZS_IM, neglog_y=True), Layer(FREQ, ZS_RE, side='right')],
        by='sample',
    ), 'y'),
    (lambda ds: DataPlotter(ds).plot(
        [Layer(ZS_IM, ZS_RE, neglog_x=True), Layer(ZS_IM, ZS_RE, side='right', neglog_x=True)],
        by='sample',
    ), 'x'),
], ids=['xy_x', 'dual_y_left_y', 'dual_y_shared_x'])
def test_neglog_ticks_render_numbers(eis_dataset, draw, axis):
    """
    使用 Matplotlib 的默认刻度格式时，负对数主刻度只显示一个负号。
    曾只包装了默认格式器的调用，它收不到本轮的刻度位置，渲染出来只剩 '-'。
    双 Y 轴左右共用 X 轴：只加一次负号（'x2' 在约定里是上轴，不作用在共用的 X 轴上，与 Plotly 一致）。
    """
    drawn = draw(eis_dataset)[0]
    drawn.fig.canvas.draw()
    texts = [t.get_text() for t in getattr(drawn.axes['left'], f'get_{axis}ticklabels')() if t.get_text()]
    assert texts and all(re.fullmatch(NEGATIVE_NUMBER, t) for t in texts), texts


def test_neglog_log_axis_has_no_lone_minus():
    """
    负对数轴保留空标签，数值标签只加一个负号。

    取八个数量级的范围，使 Matplotlib 的默认对数格式器跳过大多数次刻度标签，
    以检验这些位置不会留下孤立的负号。
    """
    from matplotlib.ticker import LogFormatterSciNotation

    from plotlib.dataset import DataSet

    data = np.column_stack([np.arange(9.0), -np.logspace(-2, 6, 9)])
    dataset = DataSet().form_array(data, ['S', 'S'], ['t(s)', 'V(V)'], 0, repeat_times=2)

    def log_y(ax, _fig):
        ax.set_yscale('log')
        ax.yaxis.set_minor_formatter(LogFormatterSciNotation())

    drawn = next(iter(DataPlotter(dataset).plot(Layer(0, 1, neglog_y=True),
                                                formatters=AxesFormatter(axes=log_y)).values()))
    drawn.fig.canvas.draw()
    texts = [label.get_text() for label in drawn.axes['left'].get_yticklabels(which='both')]
    assert '' in texts and '-' not in texts, texts          # 确实有空标签，并且没被补成孤立的负号
    numbers = [text for text in texts if text]
    assert numbers and all(text.startswith('-') and not text.startswith('--') for text in numbers), numbers


# ══════════════════════════════════════════════
# matplotlib 后端（6.6）：DataPlotter 只管「生成计划 → 交给后端 → 存结果」，画图全在后端
# ══════════════════════════════════════════════
def test_backend_draws_only_from_plan():
    """
    后端只读计划：手工写一张 FigureSpec（不经过数据集、分组），交给后端画，
    画出的数据、标签、颜色、轴标题就是计划写的。6.7 的 Plotly 后端照同一形状测。
    """
    from plotlib.backends.matplotlib_backend import MatplotlibBackend
    from plotlib.plot_spec import Appearance, FigureSpec, LineSpec

    spec = FigureSpec(key='hand', x_unit='X(u)', y_unit='Y(u)', curves=[
        LineSpec(sample_idx=7, x=np.array([0, 1, 2]), y=np.array([3, 4, 5]), label='手写一',
                 group_name=None, color_position=None, style=LineStyle(color=(255, 0, 0))),
        LineSpec(sample_idx=8, x=np.array([0, 1, 2]), y=np.array([6, 7, 8]), label='手写二',
                 group_name=None, color_position=0.5),
    ])
    drawn = MatplotlibBackend(Appearance(), cmap=None).draw(spec, figsize=(6, 4))

    assert drawn.spec is spec
    first, second = drawn.artist(7), drawn.artist(8)
    np.testing.assert_array_equal(first.get_ydata(), [3, 4, 5])
    assert first.get_label() == '手写一'
    assert to_rgba(first.get_color()) == (1.0, 0.0, 0.0, 1.0)                 # 计划写的颜色
    np.testing.assert_allclose(to_rgba(second.get_color()), PLASMA(0.5))      # 计划给的色带位置
    assert drawn.axes['left'].get_xlabel() == 'X(u)'
    assert tuple(drawn.fig.get_size_inches()) == (6, 4)


def test_backend_choice(eis_dataset):
    """默认使用 Matplotlib，支持选择 Plotly，并报告无效的后端名。"""
    assert DataPlotter(eis_dataset).backend.name == 'matplotlib'
    assert DataPlotter(eis_dataset, backend='plotly').backend.name == 'plotly'
    with pytest.raises(ValueError, match='matplotlib'):
        DataPlotter(eis_dataset, backend='pie')  # pyright: ignore[reportArgumentType, reportCallIssue]


def test_font_family_lists(eis_dataset, monkeypatch):
    """
    字体写一个名字或一串名字，按顺序逐字回退：matplotlib 收列表，Plotly 收逗号分隔的字体串。
    不写时是 Arial 加本机的中文字体；写了就原样用，不补中文回退；空的、不是字符串的报错。
    """
    from plotlib import fonts

    monkeypatch.setattr(fonts, '_family_names', lambda: {'Arial', 'Microsoft YaHei', 'SimHei'})
    cases = [
        ({}, ['Arial', 'Microsoft YaHei'], 'Arial, Microsoft YaHei'),
        ({'font_family': 'Times New Roman'}, ['Times New Roman'], 'Times New Roman'),
        ({'font_family': ('Times New Roman', 'SimSun')}, ['Times New Roman', 'SimSun'], 'Times New Roman, SimSun'),
        ({'font_family': ['Arial']}, ['Arial'], 'Arial'),
    ]
    for kwargs, rc, css in cases:
        matplotlib: Any = DataPlotter(eis_dataset, **kwargs).backend
        assert matplotlib.rc_params['font.family'] == rc, kwargs
        plotly: Any = DataPlotter(eis_dataset, backend='plotly', **kwargs).backend
        assert plotly.template.layout.font.family == css, kwargs

    bad_values = [('', ValueError), ([], ValueError), (['Arial', ' '], ValueError),
                  (5, TypeError), (['Arial', 3], TypeError), (b'Arial', TypeError)]
    for bad, error in bad_values:
        with pytest.raises(error, match='font_family'):
            DataPlotter(eis_dataset, font_family=bad)


def test_appearance_translated_to_rc_params():
    """
    外观参数是后端无关的公共参数（Appearance），由 matplotlib 后端翻译成 rc_params；
    样式对象按「库默认 < 用户写的那一层」叠加（只写线型，线宽仍是默认 3）。
    """
    from plotlib.backends.matplotlib_backend import MatplotlibBackend
    from plotlib.plot_spec import Appearance, FrameStyle, LegendStyle

    backend = MatplotlibBackend(Appearance(font_size=30, lines=LineStyle(linestyle='dash'),
                                           frame=FrameStyle(width=2), legend=LegendStyle(font_size=12)), cmap=None)
    assert backend.rc_params['font.size'] == 30
    assert backend.rc_params['lines.linestyle'] == '--'           # 标准写法翻译成 matplotlib 原生值
    assert backend.rc_params['lines.linewidth'] == 3              # 没写：库默认
    assert backend.rc_params['axes.linewidth'] == 2
    assert backend.rc_params['legend.fontsize'] == backend.rc_params['legend.title_fontsize'] == 12


# ══════════════════════════════════════════════
# 默认排版（6.6b 起由 layouts.py 的排版预设决定）：改之前先写好，保证抽成预设后图不变
# ══════════════════════════════════════════════
def draw_layout(dataset, layout):
    """按版式各画一张图，返回 (DrawnFigure, 左轴, 右轴或 None)。"""
    plotter = DataPlotter(dataset, channel_x=FREQ, channel_y=ZS_RE)
    drawn = {
        'multiline': lambda: plotter.plot()['main'],
        'xy':        lambda: plotter.plot(Layer(ZS_RE, ZS_IM), by='sample')[0],
        'dual_y':    lambda: plotter.plot([Layer(0, 1), Layer(FREQ, ZS_IM, side='right')], by='sample')[0],
    }[layout]()
    return drawn, drawn.axes['left'], drawn.axes.get('right')


@pytest.mark.parametrize("layout, legend_loc, draggable", [
    ('multiline', 6, True),       # 6 = 'center left'，配合 bbox (1, 0.5) 放在图外右侧
    ('xy',        4, False),      # 4 = 'lower right'
    ('dual_y',    4, False),      # 'lower right' 配合 bbox (1, 1.02)：图外上方、右对齐（位置见下一条测试）
])
def test_layout_legend(eis_dataset, layout, legend_loc, draggable):
    """图例：多线图放图外右侧且可拖动；xy 在右下角；双 Y 轴在图外上方。一张图只有一个图例，建在左轴上。"""
    _, left, right = draw_layout(eis_dataset, layout)
    legend = left.get_legend()
    assert legend._loc == legend_loc
    assert legend.get_draggable() == draggable
    if right is not None:
        assert right.get_legend() is None


@pytest.mark.parametrize("layout, axis, value, text", [
    ('multiline', 'y',  1.234,  '1.23'),
    ('xy',        'y',  1.234,  '1.2340'),
    ('dual_y',    'y2', 1.234,  '1.2340'),
])
def test_layout_tick_format(eis_dataset, layout, axis, value, text):
    """刻度格式：多线图 y 两位小数；xy 的 y、双 Y 轴的右轴四位小数。"""
    _, left, right = draw_layout(eis_dataset, layout)
    target = {'x': left.xaxis, 'y': left.yaxis, 'y2': right.yaxis if right else None}[axis]
    assert target.get_major_formatter()(value, 0) == text


@pytest.mark.parametrize("layout, side, value", [
    ('multiline', 'left',  0.18),
    ('multiline', 'right', 0.75),
    ('xy',        'left',  0.18),
    ('dual_y',    'right', 0.85),
    ('dual_y',    'top',   0.85),     # 上边给图外上方的图例让位
])
def test_layout_margins(eis_dataset, layout, side, value):
    """边距：绘图区边界占画布的比例（多线图右边给图例让位，多线图和 xy 左边给 Y 轴刻度文字和标题留位）。"""
    drawn, _, _ = draw_layout(eis_dataset, layout)
    assert getattr(drawn.fig.subplotpars, side) == pytest.approx(value)


def test_layout_y_title_inside_figure():
    """
    默认字号（22 磅）下，Y 刻度文字是预设格式的 4 位整数（多线图 ``8000.00``、xy ``8000.0000``）或负数（``-800.00``）时，
    渲染后 Y 轴标题仍在图内，不被左边裁掉。
    """
    for ymax in (8000, -800):
        data = DataSet().form_array(np.column_stack([np.arange(5.0), np.linspace(0, ymax, 5)]),
                                    ['S0'] * 2, ['x', 'Y(unit)'], 0, repeat_times=2)
        plotter = DataPlotter(data)
        for layout, drawn in (('multiline', plotter.plot()['main']),
                              ('xy', plotter.plot(Layer(0, 1), by='sample')[0])):
            drawn.fig.canvas.draw()
            title = drawn.axes['left'].yaxis.label.get_window_extent()
            assert title.x0 >= 0, (layout, ymax, title.x0)


def test_layout_dual_y_axis_colors(eis_dataset):
    """双 Y 轴：左轴（标题、刻度文字、轴线）红，右轴蓝；两条线也是红、蓝。"""
    drawn, left, right = draw_layout(eis_dataset, 'dual_y')
    assert right is not None                    # 双 Y 轴图一定有右轴；也让类型检查器知道
    red, blue = to_rgba('red'), to_rgba('blue')
    assert to_rgba(left.yaxis.label.get_color()) == red
    assert to_rgba(right.yaxis.label.get_color()) == blue
    assert to_rgba(left.spines['left'].get_edgecolor()) == red
    assert to_rgba(right.spines['right'].get_edgecolor()) == blue
    assert to_rgba(left.yaxis.get_ticklabels()[0].get_color()) == red
    assert to_rgba(drawn.artist(0).get_color()) == red
    assert to_rgba(drawn.artist(0, 'right').get_color()) == blue


@pytest.mark.parametrize("layout, top, right", [
    ('multiline', False, False),      # 默认隐藏上、右边框
    ('xy',        False, False),
    ('dual_y',    True,  True),       # 双 Y 轴显示完整边框
])
def test_layout_frame(eis_dataset, layout, top, right):
    """边框（FrameStyle）：多线、xy 只有左边和下边；双 Y 轴画完整的框，右边是右轴自己的（蓝色）轴线。"""
    _, left, right_ax = draw_layout(eis_dataset, layout)
    assert left.spines['top'].get_visible() == top
    if right_ax is None:
        assert left.spines['right'].get_visible() == right
    else:
        assert right_ax.spines['right'].get_visible()
        assert to_rgba(right_ax.spines['right'].get_edgecolor()) == to_rgba('blue')
        assert not right_ax.spines['left'].get_visible()          # 不盖住左轴的红色轴线


def test_global_styles_override_preset(eis_dataset):
    """
    DataPlotter 里写的全局样式盖过版式预设（库默认 < 预设 < 全局）：
    多线图预设无框、图例在图外右侧；全局写了 top=True、position='upper left' 就照全局画，没写的（拖动）仍用预设。
    """
    from plotlib.plot_spec import FrameStyle

    ax = DataPlotter(eis_dataset, frame=FrameStyle(top=True), legend=LegendStyle(position='upper left')).plot()['main'].axes['left']
    assert ax.spines['top'].get_visible() and not ax.spines['right'].get_visible()
    legend = ax.get_legend()
    assert legend._loc == 2 and legend.get_draggable()        # 2 = 'upper left'；拖动来自预设


def test_axes_formatter_keeps_preset_tick_format(eis_dataset):
    """
    轴工厂只改写了的：只把 X 轴改成对数，Y 轴仍是多线图预设的两位小数。
    回归（样式对象化时修）：工厂曾总是调用 set_yscale('linear')，把预设的刻度格式重置成自动格式。
    多线图预设不给 X 轴写格式（X 轴常改成对数轴，两位小数会把 1e-3 写成 0.00），对数轴用 matplotlib 默认的 10 的幂。
    """
    from matplotlib.ticker import LogFormatterSciNotation

    from plotlib.formatters import make_axes_formatter

    ax = DataPlotter(eis_dataset).plot(
        formatters=AxesFormatter(axes=make_axes_formatter(x=AxisStyle(scale='log'))),
    )['main'].axes['left']
    assert ax.get_xscale() == 'log'
    assert isinstance(ax.xaxis.get_major_formatter(), LogFormatterSciNotation)
    assert ax.yaxis.get_major_formatter()(1.234, 0) == '1.23'


def test_layout_dual_y_legend(eis_dataset):
    """
    双 Y 轴图例：左右两条线都进图例（红、蓝），每条写自己的单位，
    图例标题是样品名；放在绘图区上方、右边与绘图区对齐，整个在画布内。渲染后才知道位置，先 draw。
    """
    drawn, left, right = draw_layout(eis_dataset, 'dual_y')
    assert right is not None
    drawn.fig.canvas.draw()
    legend = left.get_legend()

    assert right.get_legend() is None                       # 仍只有一个图例，建在左轴上
    assert legend.get_title().get_text() == 'S0'
    assert [t.get_text() for t in legend.get_texts()] == ["Zs'(ohm)", "Zs''(ohm)"]
    assert [to_rgba(h.get_color()) for h in legend.legend_handles] == [to_rgba('red'), to_rgba('blue')]
    box, plot_area = legend.get_window_extent(), left.get_window_extent()
    assert box.y0 >= plot_area.y1                           # 在绘图区上方
    assert box.x1 == pytest.approx(plot_area.x1, abs=2)     # 右边对齐
    assert box.y1 <= drawn.fig.bbox.y1                      # 没有超出画布


def test_dual_y_legend_follows_right_lines_and_keeps_legend_formatter(eis_dataset):
    """
    图例里有右线：右轴的 lines_formatter 改了线色，图例跟着变；左轴 legend_formatter 设的字号、图例标题不能被重建冲掉。
    所以各轴的轴、线回调都执行完、图例按需重建一次之后，才调用图例回调。
    """
    from plotlib.formatters import make_legend_formatter, make_lines_formatter

    drawn = DataPlotter(eis_dataset).plot(
        [Layer(0, 1), Layer(FREQ, ZS_IM, side='right')],
        by='sample',
        formatters={
            'left': AxesFormatter(legend=make_legend_formatter(LegendStyle(font_size=7))),
            'right': AxesFormatter(lines=make_lines_formatter(LineStyle(color='green'))),
        },
    )[0]
    legend = drawn.axes['left'].get_legend()

    assert [h.get_color() for h in legend.legend_handles] == ['red', 'green']
    assert [t.get_fontsize() for t in legend.get_texts()] == [7, 7]
    assert legend.get_title().get_text() == 'S0'


# ══════════════════════════════════════════════
# 从渲染结果验证全局 TickStyle 和坐标轴回调中设置的单轴覆盖。
# ══════════════════════════════════════════════
def drawn_ticks(drawn, side='left', axis='x'):
    """渲染后取一根轴的 (主刻度, 次刻度位置, 次刻度文字)。"""
    drawn.fig.canvas.draw()
    target = getattr(drawn.axes[side], f'{axis}axis')
    labels = [t.get_text() for t in target.get_minorticklabels() if t.get_text()]
    return target.get_major_ticks(), list(target.get_minorticklocs()), labels


def test_ticks_default(eis_dataset):
    """默认：主刻度 6 × 3 磅、朝外；线性轴也显示次刻度（3 磅长），次刻度不写文字。"""
    major, minor_locs, minor_labels = drawn_ticks(DataPlotter(eis_dataset).plot()['main'])
    assert {(t.tick1line.get_markersize(), t.tick1line.get_markeredgewidth()) for t in major} == {(6, 3)}
    assert minor_locs
    assert minor_labels == []


def test_ticks_global_settings(eis_dataset):
    """DataPlotter(ticks=...) 只写要改的，其余沿用默认：主刻度长 10（宽仍 3），刻度文字 12 磅 serif。"""
    from plotlib.plot_spec import TickStyle

    drawn = DataPlotter(eis_dataset, ticks=TickStyle(length=10, label_size=12, label_font='serif')).plot()['main']
    major, _, _ = drawn_ticks(drawn)
    assert {(t.tick1line.get_markersize(), t.tick1line.get_markeredgewidth()) for t in major} == {(10, 3)}
    label = drawn.axes['left'].xaxis.get_ticklabels()[0]
    assert label.get_fontsize() == 12 and label.get_fontfamily() == ['serif']


def test_ticks_local_minor_on_log_axis_overrides_global(eis_dataset):
    """
    全局关掉次刻度、单根轴改成对数并写 minor=True：这根轴显示次刻度（单轴 formatter 盖过全局）。
    回归（1.0 发布前复审）：对数轴要显示次刻度时只「保留默认定位器」，它仍算默认值，后端补全局设置时又被关掉。
    """
    from plotlib.formatters import make_axes_formatter
    from plotlib.plot_spec import TickStyle

    drawn = DataPlotter(eis_dataset, ticks=TickStyle(minor=False)).plot(
        formatters=AxesFormatter(axes=make_axes_formatter(x=AxisStyle(scale='log'), ticks=TickStyle(minor=True))),
    )['main']
    assert drawn_ticks(drawn, axis='x')[1] != []          # 对数轴
    assert drawn_ticks(drawn, axis='y')[1] != []          # 轴工厂的 ticks 管这根轴的 X、Y 两个方向（线性轴本来就没问题）


def test_ticks_minor_switch_survives_scale_change(eis_dataset):
    """
    关掉次刻度后，轴工厂把 X 轴改成对数也不会冒出次刻度：
    改刻度类型时 matplotlib 会把次刻度的定位器重置成默认值，后端在用户回调之后补上全局设置（只补还是默认值的）。
    """
    from plotlib.formatters import make_axes_formatter
    from plotlib.plot_spec import TickStyle

    drawn = DataPlotter(eis_dataset, ticks=TickStyle(minor=False)).plot(
        formatters=AxesFormatter(axes=make_axes_formatter(x=AxisStyle(scale='log'))),
    )['main']
    assert drawn_ticks(drawn, axis='x')[1] == []
    assert drawn_ticks(drawn, axis='y')[1] == []


@pytest.mark.parametrize("minor_labels, check", [
    ('none',  lambda labels: labels == []),
    ('short', lambda labels: labels and set(labels) <= set('23456789')),     # 对数轴只写首位数字：2、3 … 9
    ('full',  lambda labels: len(labels) >= 8),                              # 每个次刻度都写完整数值
])
def test_minor_labels_on_log_axis(eis_dataset, minor_labels, check):
    """次刻度文字（对数轴，频率 1 ~ 100）：none 不写；short 只写首位数字；full 写完整数值。"""
    from plotlib.formatters import make_axes_formatter
    from plotlib.plot_spec import TickStyle

    drawn = DataPlotter(eis_dataset, ticks=TickStyle(minor_labels=minor_labels)).plot(
        formatters=AxesFormatter(axes=make_axes_formatter(x=AxisStyle(scale='log'))),
    )['main']
    labels = drawn_ticks(drawn, axis='x')[2]
    assert check(labels), labels


def test_minor_labels_style_matplotlib_only(eis_dataset):
    """
    matplotlib 的次刻度文字可以单独设字号（Plotly 不行，见 test_plotly_backend.py）；线性轴上 full 也能写文字。
    线性轴上的 short 不写（首位数字只在对数轴上有意义，与 Plotly 一致；曾等同 full，画出来每个次刻度都标数、挤成一片）。
    """
    from plotlib.plot_spec import TickStyle

    drawn = DataPlotter(eis_dataset, ticks=TickStyle(minor_labels='full', minor_label_size=8)).plot()['main']
    _, _, labels = drawn_ticks(drawn, axis='y')
    assert labels
    sizes = {t.get_fontsize() for t in drawn.axes['left'].yaxis.get_minorticklabels() if t.get_text()}
    assert sizes == {8}

    short = DataPlotter(eis_dataset, ticks=TickStyle(minor_labels='short')).plot()['main']
    assert drawn_ticks(short, axis='y')[2] == []


def test_appearance_dpi(eis_dataset):
    """dpi 是显式的外观参数（默认 100，与 matplotlib 默认相同）：matplotlib 设成 figure.dpi；DataPlotter 有同名参数。"""
    from plotlib.backends.matplotlib_backend import MatplotlibBackend
    from plotlib.plot_spec import Appearance

    assert Appearance().dpi == 100
    assert MatplotlibBackend(Appearance(dpi=150), cmap=None).rc_params['figure.dpi'] == 150
    fig = DataPlotter(eis_dataset, dpi=150).plot()['main'].fig
    assert fig.dpi == 150


def test_failed_plot_closes_its_figure(eis_dataset):
    """回调出错时，这次调用新建的图窗（含已画好的前几张）都要关掉，批量绘图里捕获异常重试不会积累图窗。"""
    def boom(_points):
        raise RuntimeError('boom')

    def boom_on_second(_points, calls=[]):
        calls.append(1)
        if len(calls) == 2:                 # 分组画两张图：第一张画好了，第二张出错
            raise RuntimeError('boom')

    grouped = DataPlotter(eis_dataset, groups=Group(eis_dataset, {'A': {'num': [0]}, 'B': {'num': [1]}}))
    before = plt.get_fignums()
    for plot in (lambda: DataPlotter(eis_dataset).plot(Layer(kind='scatter'), formatters=AxesFormatter(scatter=boom)),
                 lambda: grouped.plot(
                     Layer(kind='scatter'),
                     by='group',
                     formatters=AxesFormatter(scatter=boom_on_second),
                 )):
        with pytest.raises(RuntimeError, match='boom'):
            plot()
        assert plt.get_fignums() == before


# ══════════════════════════════════════════════
# 结果容器（L44）：绘图方法返回按后端划分的结果，plotter 不存结果
# ══════════════════════════════════════════════
BACKENDS: tuple[Backend, ...] = ('matplotlib', 'plotly')


def test_plot_returns_backend_figures(eis_dataset):
    """
    两种绘图方法按后端返回结果容器，plotter 上不留结果和滑块方法。
    后端名是字面量时得到具体的容器类型，是变量时得到联合类型（``assert_type`` 由 pyright 检查）。
    """
    from plotlib.backends.matplotlib_backend import MatplotlibFigures
    from plotlib.backends.plotly_backend import PlotlyFigures

    assert_type(DataPlotter(eis_dataset).plot(), MatplotlibFigures)
    assert_type(DataPlotter(eis_dataset, backend='plotly').plot_bars(0, reduce='mean'), PlotlyFigures)
    for backend, expected in zip(BACKENDS, (MatplotlibFigures, PlotlyFigures)):
        plotter = DataPlotter(eis_dataset, backend=backend)
        assert_type(plotter.plot(), MatplotlibFigures | PlotlyFigures)
        for figures, keys in ((plotter.plot(), ['main']), (plotter.plot(Layer(ZS_RE, ZS_IM), by='sample'), [0, 1, 2]),
                              (plotter.plot_bars(0, reduce='mean'), ['main'])):
            assert type(figures) is expected, backend
            assert list(figures) == keys
        for name in ('figures', 'add_slider', 'add_page_slider'):
            assert not hasattr(plotter, name), (backend, name)


def test_repeated_plots_are_independent(eis_dataset):
    """同一个 plotter 用同一个键画两次：两次是不同的图，第一次的结果原样保留，Matplotlib 的图窗也没被关掉。"""
    for backend in BACKENDS:
        plotter = DataPlotter(eis_dataset, backend=backend)
        first = plotter.plot()
        first_fig = first['main'].fig
        second = plotter.plot(Layer(FREQ, ZS_IM))

        assert second['main'].fig is not first_fig
        assert first['main'].fig is first_fig
        assert (first['main'].spec.y_unit, second['main'].spec.y_unit) == ("Zs'(ohm)", "Zs''(ohm)")
        if backend == 'matplotlib':
            assert plt.fignum_exists(first_fig.number)


def test_drawn_figure_describes_itself(eis_dataset):
    """
    每张结果记下画它的后端（带色带名，构造后不能改也不能删属性）、图尺寸、轴回调和整图回调。
    轴回调存一份浅拷贝：画完再改传入的字典，结果不变。
    """
    def figure_formatter(_fig, _axes):
        return None

    for backend in BACKENDS:
        fmt = AxesFormatter(lines=lambda _lines: None)
        formatters = {'left': fmt}
        plotter = DataPlotter(eis_dataset, cmap='viridis', figsize=(6, 4), backend=backend)
        drawn = plotter.plot(formatters=formatters, figure_formatter=figure_formatter)['main']
        formatters['left'] = AxesFormatter()

        assert drawn.renderer is plotter.backend
        assert drawn.renderer.cmap_name == 'viridis'
        assert drawn.figsize == (6, 4)
        assert drawn.formatters == {'left': fmt}
        assert drawn.figure_formatter is figure_formatter
        with raises_key(PlotlibAttributeError, 'backends.read_only', name='cmap_name'):
            plotter.backend.cmap_name = 'jet'    # pyright: ignore[reportAttributeAccessIssue]
        with raises_key(PlotlibAttributeError, 'backends.read_only', name='cmap_name'):
            del plotter.backend.cmap_name        # pyright: ignore[reportAttributeAccessIssue]
        assert drawn.renderer.cmap_name == 'viridis'      # 删不掉，属性还在

        default = DataPlotter(eis_dataset, backend=backend).plot(Layer(ZS_RE, ZS_IM), by='sample')[0]
        assert (default.renderer.cmap_name, default.figsize) == ('plasma', (12, 8))     # 没写时的色带和 by='sample' 的尺寸


def test_replaced(eis_dataset):
    """
    换图返回新容器：键的顺序、``origin`` 和容器类型不变，原容器不受影响；容器本身不能直接改。
    未知的键、另一个后端画的图都会报错。
    """
    plotter = DataPlotter(eis_dataset)
    marker = object()
    figures = plotter.backend.collect(list(plotter.plot(Layer(ZS_RE, ZS_IM), by='sample').values()), origin=marker)
    other = plotter.plot(Layer(FREQ, ZS_IM), by='sample')

    new = figures.replaced(1, other[1])
    assert type(new) is type(figures)
    assert list(new) == [0, 1, 2]
    assert all(a is b for a, b in zip(new.values(), (figures[0], other[1], figures[2])))
    assert new.origin is marker
    assert figures[1] is not other[1]
    with pytest.raises(TypeError):
        figures[1] = other[1]    # pyright: ignore[reportIndexIssue]

    with raises_key(PlotlibKeyError, 'figures.unknown_key', figure=9):
        figures.replaced(9, other[0])
    plotly_drawn = DataPlotter(eis_dataset, backend='plotly').plot(Layer(ZS_RE, ZS_IM), by='sample')[1]
    with raises_key(PlotlibTypeError, 'figures.backend_mismatch'):
        figures.replaced(1, plotly_drawn)


def test_close_releases_all(eis_dataset):
    """单张图用画它的后端关掉；``MatplotlibFigures.close()`` 关掉容器里的全部图窗，已关的再关也不报错。"""
    figures = DataPlotter(eis_dataset).plot(Layer(ZS_RE, ZS_IM), by='sample')
    numbers = [drawn.fig.number for drawn in figures.values()]

    figures[0].renderer.close(figures[0])
    assert [plt.fignum_exists(n) for n in numbers] == [False, True, True]
    figures.close()
    assert not any(plt.fignum_exists(n) for n in numbers)
