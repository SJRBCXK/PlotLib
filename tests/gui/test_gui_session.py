"""桌面程序 Session 层（plotlib_gui.session）的测试：不需要 Qt。

build_plotter 是「设置 → 库调用」的翻译；检验方法是拿同样的意思手写一遍脚本，直接调用库，两边画出的结果应当一致。
"""

import subprocess
import sys

import matplotlib.pyplot as plt
import numpy as np
import pytest

from conftest import write_samples_file
from plotlib import AxesFormatter, AxisStyle, BarStyle, ColorbarStyle, DataPlotter, Group, Layer, LineStyle
from plotlib.formatters import make_axes_formatter
from plotlib.plot_spec import ScatterMap
from plotlib_gui.requests import BarRequest, CurveRequest, PlotAppearanceSettings
from plotlib_gui.session import Session
from plotlib_gui.translate import build_plotter

UNITS = ["t(s)", "V(V)", "I(A)"]       # 通道 0、1、2


@pytest.fixture
def dataset(make_dataset):
    """4 个样品 × 5 行，各样品数值不同，通道 2 有正有负（双 Y 轴、颜色映射、柱状图都用得上）。"""
    t = np.arange(5.0)
    return make_dataset(UNITS, {f"S{i}": np.column_stack([t, (i + 1) * t, np.sin(t + i)]).tolist() for i in range(4)})


def make_groups(dataset):
    """每次新建配置字典：Group 会原地格式化传入的配置。"""
    return Group(dataset, {'A': {'num': [0, 1], 'linestyle': 'dash'}, 'B': {'num': [2, 3]}})


def summary(plotter):
    """把画出的结果整理成可比较的形式：图的键、版式、尺寸，每条曲线的类型、标签、轴、数据、线宽，各轴的范围，颜色条。"""
    out = []
    for key, drawn in plotter.figures.items():
        drawn.fig.canvas.draw()
        curves = []
        for curve, artist in zip(drawn.spec.curves, drawn.artists):
            arrays = [getattr(curve, name) for name in ('x', 'y', 'heights') if hasattr(curve, name)]
            width = np.atleast_1d(artist.get_linewidth()).tolist() if hasattr(artist, 'get_linewidth') else None
            curves.append((type(curve).__name__, curve.label, curve.axis,
                           np.round(np.concatenate(arrays), 9).tolist(), width))
        limits = {name: (ax.get_xlim(), ax.get_ylim()) for name, ax in drawn.axes.items() if name in ('left', 'right')}
        colorbar = drawn.axes['colorbar'].cmap.name if 'colorbar' in drawn.axes else None
        out.append((key, drawn.spec.layout, tuple(drawn.fig.get_size_inches()), curves, limits, colorbar))
    return out


def axes(x=None, y=None):
    return AxesFormatter(axes=make_axes_formatter(x=x, y=y))


def test_build_plotter_matches_direct_calls(dataset):
    """同一个意思：走 build_plotter 和手写库调用，画出的结果一致。场景覆盖外观、坐标轴、右轴、颜色条的取舍和柱状图。"""
    groups = make_groups(dataset)
    xlim, y2lim = AxisStyle(limits=(0, 3)), AxisStyle(limits=(-2, 2))
    size_only = Layer(0, 1, kind='scatter', mapping=ScatterMap(size=2))
    by_color = Layer(0, 1, kind='scatter', mapping=ScatterMap(color=2))

    scenarios = [
        # 默认设置 = 脚本里什么都不写
        (CurveRequest(dataset_id=1),
         lambda: DataPlotter(dataset, groups).plot()),
        # 外观：展开一层传给构造参数，样式对象整个交过去
        # 线宽选 5：库的默认线宽就是 3，写 3 区分不出传没传
        (CurveRequest(dataset_id=1, plot_appearance=PlotAppearanceSettings(font_size=12, lines=LineStyle(width=5),
                                                                           figsize=(6, 4))),
         lambda: DataPlotter(dataset, groups, font_size=12, lines=LineStyle(width=5), figsize=(6, 4)).plot()),
        # 按分组合并、不加图例标题、X 轴范围
        (CurveRequest(dataset_id=1, by='group', merge_groups=True, legend_title=None, x_axis=xlim),
         lambda: DataPlotter(dataset, groups).plot(by='group', merge_groups=True, legend_title=None,
                                                   formatters={'left': axes(x=xlim)})),
        # 双 Y 轴：有右侧图层才给右轴回调
        (CurveRequest(dataset_id=1, layers=(Layer(0, 1), Layer(0, 2, side='right')), by='sample', y2_axis=y2lim),
         lambda: DataPlotter(dataset, groups).plot([Layer(0, 1), Layer(0, 2, side='right')], by='sample',
                                                   formatters={'left': axes(), 'right': axes(y=y2lim)})),
        # 只有大小映射：设置里的颜色条不传给库（传了库会报错）
        (CurveRequest(dataset_id=1, layers=(size_only,), colorbar=ColorbarStyle(cmap='magma')),
         lambda: DataPlotter(dataset, groups).plot(size_only)),
        # 有颜色映射：颜色条传给库
        (CurveRequest(dataset_id=1, layers=(by_color,), colorbar=ColorbarStyle(cmap='magma')),
         lambda: DataPlotter(dataset, groups).plot(by_color, colorbar=ColorbarStyle(cmap='magma'))),
        # 柱状图：成对的 styles 转成字典，只有左轴回调
        (BarRequest(dataset_id=1, channels=(1, 2), reduce='mean', errors='std',
                    styles=((1, BarStyle(color='red')),), y_axis=y2lim),
         lambda: DataPlotter(dataset, groups).plot_bars([1, 2], reduce='mean', errors='std',
                                                        styles={1: BarStyle(color='red')},
                                                        formatters={'left': axes(y=y2lim)})),
    ]
    for request, direct in scenarios:
        assert summary(build_plotter(dataset, groups, request)) == summary(direct()), request
        plt.close('all')


def sliders(fig):
    """Plotly 图上的滑块：每个滑块各档的标签和参数（可见性、标题）。"""
    return [[(step.label, step.args) for step in slider.steps] for slider in fig.layout.sliders]


def test_build_plotter_adds_plotly_sliders(dataset, make_dataset):
    """
    Plotly 的滑块和手写库调用一致。多页（GUI 用一个窗口显示整批）总带翻页滑块，累积开关决定逐页还是累积；
    单页只在开启累积、曲线多于一条时加累积的曲线滑块。Matplotlib 忽略这个开关。
    """
    groups = make_groups(dataset)
    one_sample = make_dataset(UNITS, {"S0": np.column_stack([np.arange(5.0)] * 3).tolist()}, fmt='txt')
    plotly = lambda: DataPlotter(dataset, groups, backend='plotly')
    scenarios = [   # 数据集、按什么分图、累积开关、档数（0 表示没有滑块）、手写的库调用
        (dataset, 'sample', False, 4, lambda: plotly().plot(by='sample').add_page_slider(mode='single')),
        (dataset, 'sample', True, 4, lambda: plotly().plot(by='sample').add_page_slider(mode='cumulative')),
        (dataset, 'all', False, 0, None),
        (dataset, 'all', True, 4, lambda: plotly().plot(by='all').add_slider(mode='cumulative')),
        (one_sample, 'all', True, 0, None),       # 只有一条曲线
    ]
    for data, by, accumulate, steps, direct in scenarios:
        request = CurveRequest(dataset_id=1, backend='plotly', by=by, accumulate=accumulate)
        plotter = build_plotter(data, Group(data, {}), request) if data is one_sample else \
            build_plotter(data, groups, request)
        [fig] = {id(drawn.fig): drawn.fig for drawn in plotter.figures.values()}.values()    # 各页共用一个 Figure
        built = sliders(fig)
        assert [len(slider) for slider in built] == ([steps] if steps else []), request
        if direct is not None:
            assert built == sliders(direct()), request
    # 逐页和累积的档位确实不同，上面的对照能分辨模式传没传对
    assert sliders(plotly().plot(by='sample').add_page_slider(mode='single')) != \
        sliders(plotly().plot(by='sample').add_page_slider(mode='cumulative'))
    # Matplotlib：开关打开也照常画（给它加滑块库会报错）
    for by in ('sample', 'all'):
        build_plotter(dataset, groups, CurveRequest(dataset_id=1, by=by, accumulate=True))
    plt.close('all')


def test_build_plotter_passes_library_errors_through(dataset):
    """不合法的设置由库报错，原样传上来；失败不留图。"""
    empty = Group(dataset, {})
    cases = [
        (empty, CurveRequest(dataset_id=1, by='group')),                                   # 按分组画却没有分组
        (empty, CurveRequest(dataset_id=1, layers=(Layer(0, 1), Layer(0, 2, side='right')))),   # 右侧图层只能配 by='sample'
        (empty, BarRequest(dataset_id=1, x='group')),                                        # 柱状图按分组却没有分组
    ]
    for groups, request in cases:
        before = plt.get_fignums()
        with pytest.raises(ValueError):
            build_plotter(dataset, groups, request)
        assert plt.get_fignums() == before, request


# ----------------------------------------------------------------------------
# Session 的动作：先算好 → 再提交 → 再通知
# ----------------------------------------------------------------------------

def write_file(tmp_path, name, n_samples):
    """写一个 n_samples 个样品的数据文件（每样品 3 个通道 + 1 列样品名），返回路径。"""
    t = np.arange(5.0)
    samples = {f"S{i}": np.column_stack([t, (i + 1) * t, np.sin(t + i)]).tolist() for i in range(n_samples)}
    return write_samples_file(tmp_path / name, UNITS, samples)


def test_session_actions_commit_then_notify(tmp_path):
    """成功：状态先改好、再发对的通知；失败：异常原样抛出，状态不变、不通知、不留图。编号只增、失败不占用。"""
    session = Session()
    heard = []
    session.subscribe(lambda topic, item_id: heard.append((topic, item_id, len(session.batches))))
    path = write_file(tmp_path, 'a.csv', 4)

    # 成功的动作：通知时状态已经改好（第三项记下收到通知那一刻的批次数）
    assert session.load(path, columns_per_sample=4) == 1
    assert session.entry(1).name == 'a.csv' and session.entry(1).groups.names == []
    request = CurveRequest(dataset_id=1)
    assert session.plot(request) == 1
    assert session.batches[1].recipe.request is request and session.last_curve is request
    assert session.last_bar is None
    assert heard == [('datasets', 1, 0), ('batches', 1, 1), ('request', None, 1)]

    # 失败的动作：每种都检查状态、通知、图窗都没变
    def snapshot():
        return (dict(session.datasets), dict(session.batches), session.last_curve, session.last_bar,
                len(heard), plt.get_fignums())

    failures = [
        (lambda: session.load(tmp_path / 'missing.csv', columns_per_sample=4), Exception),   # 文件不存在
        (lambda: session.plot(CurveRequest(dataset_id=9)), KeyError),                         # 没有这个数据集
        (lambda: session.plot(CurveRequest(dataset_id=1, by='group')), ValueError),           # 库报错：没有分组
        (lambda: session.plot(BarRequest(dataset_id=1, x='group')), ValueError),
    ]
    for action, error in failures:
        before = snapshot()
        with pytest.raises(error):
            action()
        assert snapshot() == before

    # 失败没有占用编号：下一个仍是 2
    assert session.load(path, columns_per_sample=4) == 2
    assert session.plot(BarRequest(dataset_id=2, channels=(1, 2), reduce='mean')) == 2
    assert session.last_bar is not None and session.last_curve is request     # 柱状图不改曲线图的「上次设置」


def test_batch_redraws_with_groups_at_plot_time(tmp_path):
    """画 A → 改分组、导入 B → 按 A 的配方重画：用的还是画 A 时的数据和分组（前端提出的验收）。"""
    session = Session()
    a = session.load(write_file(tmp_path, 'a.csv', 4), columns_per_sample=4)
    session.entry(a).groups.add({'A': {'num': [0, 1], 'linestyle': 'dash'}})
    batch_id = session.plot(CurveRequest(dataset_id=a, by='group'))
    drawn_then = summary(DataPlotterLike(session.batches[batch_id].figures))

    # 画完以后改分组（原地修改）、再导入一个不同的数据集
    session.entry(a).groups.set({'A': {'num': [2, 3], 'linestyle': 'dot'}})
    session.entry(a).groups.add({'B': {'num': [0]}})
    session.load(write_file(tmp_path, 'b.csv', 2), columns_per_sample=4)

    recipe = session.batches[batch_id].recipe
    assert recipe.groups_config == {'A': {'num': [0, 1], 'linestyle': 'dash'}}     # 快照没有跟着变
    entry = session.entry(recipe.dataset_id)
    redrawn = build_plotter(entry.dataset, Group(entry.dataset, recipe.groups_config), recipe.request)
    assert summary(redrawn) == drawn_then


class DataPlotterLike:
    """summary 只读 figures；批次里存的是 figures，不是 DataPlotter。"""

    def __init__(self, figures):
        self.figures = figures


def test_session_dataset_group_batch_actions(tmp_path):
    """改名 / 删除数据集、分组的增删改、删除批次：成功时改好再通知，失败时状态和通知都不变。"""
    session = Session()
    heard = []
    session.subscribe(lambda topic, item_id: heard.append((topic, item_id)))
    a = session.load(write_file(tmp_path, 'a.csv', 4), columns_per_sample=4)
    heard.clear()

    def unchanged(action, error):
        """失败的动作：异常原样抛出，分组、条目、批次、通知都不变。"""
        before = (session.entry(a).groups.to_config(), dict(session.datasets), dict(session.batches), list(heard))
        with pytest.raises(error):
            action()
        assert (session.entry(a).groups.to_config(), dict(session.datasets), dict(session.batches), list(heard)) == before

    # 分组：新增（调用方的字典不被改动）、编辑（补丁：None 删键，没动过的和自定义字段保留）、删除
    config = {'A': {'num': (0, 1), 'linestyle': 'dash', 'color': '#1e40af', 'note': '对照'}}
    session.add_group(a, config)
    assert config['A']['num'] == (0, 1)
    session.edit_group(a, 'A', {'color': None, 'marker': 'circle'})
    assert session.entry(a).groups.to_config() == {
        'A': {'num': [0, 1], 'linestyle': 'dash', 'note': '对照', 'marker': 'circle'}}
    unchanged(lambda: session.add_group(a, {'A': {'num': [2]}}), ValueError)           # 组名已存在
    unchanged(lambda: session.edit_group(a, 'A', {'linestyle': 'wavy'}), ValueError)   # 不认识的线型
    unchanged(lambda: session.edit_group(a, 'Z', {}), ValueError)                      # 没有这个分组
    session.delete_group(a, 'A')
    assert session.entry(a).groups.names == []
    assert heard == [('groups', a)] * 3

    # 数据集改名：换成新条目，数据和分组还是原来的对象
    old = session.entry(a)
    session.rename_dataset(a, '第一次测量')
    assert session.entry(a).name == '第一次测量' and session.entry(a).dataset is old.dataset

    # 被批次引用的数据集不能删；删掉批次（图被释放）之后才能删；编号不重用
    figures_before = plt.get_fignums()
    batch_id = session.plot(CurveRequest(dataset_id=a, by='sample'))
    assert len(plt.get_fignums()) == len(figures_before) + 4
    unchanged(lambda: session.delete_dataset(a), ValueError)
    heard.clear()
    session.delete_batch(batch_id)
    assert batch_id not in session.batches and plt.get_fignums() == figures_before
    unchanged(lambda: session.delete_batch(batch_id), KeyError)
    session.delete_dataset(a)
    assert heard == [('batches', batch_id), ('datasets', a)]
    with pytest.raises(KeyError):
        session.entry(a)
    assert session.load(write_file(tmp_path, 'b.csv', 2), columns_per_sample=4) == a + 1


def test_backend_modules_do_not_load_qt():
    """后端不导入 Qt 的那几层（设置、记录、翻译、Session、读写转换、共享类型）连同传递依赖都不加载 PySide6。

    在新进程里导入，免得被同一个测试进程里别的测试先加载的 Qt 干扰。这条边界原来只靠约定，
    用户 2026-12-01 定：目录先不拆 ``core/``，用这条测试守住它。
    """
    modules = ['requests', 'records', 'translate', 'session', 'views', 'forms', 'view_types']
    code = '; '.join(['import sys', *(f'import plotlib_gui.{name}' for name in modules),
                      "print(sorted(m for m in sys.modules if m.split('.')[0] == 'PySide6'))"])
    result = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, check=True)
    assert result.stdout.strip() == '[]'
