"""验证桌面会话的状态变更、通知和后端依赖边界。

以会话操作作为入口检查提交与回滚。需要核对导入边界时用独立解释器检查 Qt 模块。

draw_request 是「设置 → 库调用」的翻译；检验方法是拿同样的意思手写一遍脚本，直接调用库，两边画出的结果应当一致。
"""

import subprocess
import sys

import matplotlib.pyplot as plt
import numpy as np
import pytest

from conftest import add_groups, write_samples_file
from plotlib import AxesFormatter, AxisStyle, BarStyle, ColorbarStyle, DataPlotter, Group, Layer, LineStyle
from plotlib.formatters import make_axes_formatter
from plotlib.plan import sample_name
from plotlib.plot_spec import ScatterMap
from plotlib_gui.records import DerivedSource
from plotlib_gui.requests import BarRequest, CurveRequest, PlotAppearanceSettings
from plotlib_gui.session import Session
from plotlib_gui.translate import draw_request

UNITS = ["t(s)", "V(V)", "I(A)"]       # 通道 0、1、2


@pytest.fixture
def dataset(make_dataset):
    """4 个样品 × 5 行，各样品数值不同，通道 2 有正有负（双 Y 轴、颜色映射、柱状图都用得上）。"""
    t = np.arange(5.0)
    return make_dataset(UNITS, {f"S{i}": np.column_stack([t, (i + 1) * t, np.sin(t + i)]).tolist() for i in range(4)})


def make_groups(dataset):
    """每次新建配置字典：Group 会原地格式化传入的配置。"""
    return Group(dataset, {'A': {'num': [0, 1], 'linestyle': 'dash'}, 'B': {'num': [2, 3]}})


def summary(figures):
    """把画出的结果整理成可比较的形式：图的键、版式、尺寸，每条曲线的类型、标签、轴、数据、线宽，各轴的范围，颜色条。"""
    out = []
    for key, drawn in figures.items():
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


def test_draw_request_matches_direct_calls(dataset):
    """同一个意思：走 draw_request 和手写库调用，画出的结果一致。场景覆盖外观、坐标轴、右轴、颜色条的取舍和柱状图。"""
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
        figures, pages = draw_request(dataset, groups, request)
        assert pages is None and summary(figures) == summary(direct()), request
        plt.close('all')


def sliders(fig):
    """Plotly 图上的滑块：每个滑块各档的标签和参数（可见性、标题）。"""
    return [[(step.label, step.args) for step in slider.steps] for slider in fig.layout.sliders]


def test_draw_request_adds_plotly_sliders(dataset, make_dataset):
    """
    Plotly 的翻页和滑块与手写库调用一致。多张图（GUI 用一个「全部页」窗口显示整批）总要翻页：累积开关关时单页翻页
    （各页就是结果里的独立图，不加滑块），开时累积翻页（合成图带翻页滑块）；只有一张图时，只在开启累积、
    曲线多于一条时给它加累积的曲线滑块。Matplotlib 忽略这个开关。
    """
    groups = make_groups(dataset)
    one_sample = make_dataset(UNITS, {"S0": np.column_stack([np.arange(5.0)] * 3).tolist()}, fmt='txt')
    plotly = lambda: DataPlotter(dataset, groups, backend='plotly')

    def draw(data, by, accumulate):
        request = CurveRequest(dataset_id=1, backend='plotly', by=by, accumulate=accumulate)
        return draw_request(data, Group(data, {}) if data is one_sample else groups, request)

    figures, pages = draw(dataset, 'sample', False)
    assert pages is not None and (pages.mode, pages.fig) == ('single', None)
    assert all(page is drawn.fig for page, drawn in zip(pages.figures, figures.values()))
    assert len(pages.figures) == 4 and all(sliders(page) == [] for page in pages.figures)
    _, pages = draw(dataset, 'sample', True)
    assert pages is not None and pages.mode == 'cumulative'
    built = sliders(pages.fig)
    assert [len(slider) for slider in built] == [4]
    assert built == sliders(plotly().plot(by='sample').add_page_slider(mode='cumulative').fig)

    scenarios = [   # 数据集、累积开关、档数（0 表示没有滑块）、手写的库调用；都按 by='all' 画成一张图
        (dataset, False, 0, None),
        (dataset, True, 4, lambda: plotly().plot(by='all').add_slider(mode='cumulative')),
        (one_sample, True, 0, None),       # 只有一条曲线
    ]
    for data, accumulate, steps, direct in scenarios:
        figures, pages = draw(data, 'all', accumulate)
        [drawn] = figures.values()
        built = sliders(drawn.fig)
        assert pages is None and [len(slider) for slider in built] == ([steps] if steps else []), accumulate
        if direct is not None:
            assert built == sliders(direct()), accumulate
    # Matplotlib：开关打开也照常画（给它加滑块库会报错）
    for by in ('sample', 'all'):
        figures, pages = draw_request(dataset, groups, CurveRequest(dataset_id=1, by=by, accumulate=True))
        assert pages is None and figures.backend_name == 'matplotlib'
    plt.close('all')


def test_draw_request_passes_library_errors_through(dataset):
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
            draw_request(dataset, groups, request)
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


def test_derive_dataset_reorders_and_renumbers(tmp_path):
    """重排登记成派生数据集：按给定顺序取整个样品、重新编号 0、1……，数据和单位跟着样品走，
    列的来源指回父数据集，分组为空；只通知一次。出错时报错、Session 不变、不通知、不占编号。"""
    session = Session()
    heard = []
    session.subscribe(lambda topic, item_id: heard.append((topic, item_id)))
    session.load(write_file(tmp_path, 'a.csv', 4), columns_per_sample=4)
    parent = session.entry(1).dataset
    heard.clear()

    assert session.derive_dataset(1, [3, 0]) == 2
    entry = session.entry(2)
    derived = entry.dataset
    assert heard == [('datasets', 2)]
    assert entry.name == 'a.csv（重排）'
    assert entry.source == DerivedSource(parent_id=1, description='重排')
    assert entry.groups.names == []
    assert sorted(set(derived.sample_idx)) == [0, 1]                         # 重新编号
    assert [sample_name(derived, sample) for sample in (0, 1)] == ['S3', 'S0']   # 按给定顺序
    for new, old in [(0, 3), (1, 0)]:
        for channel in range(3):
            new_col = derived.column_positions[(new, channel)]
            old_col = parent.column_positions[(old, channel)]
            assert np.array_equal(derived.data[:, new_col], parent.data[:, old_col]), (new, channel)
            assert derived.units[new_col] == parent.units[old_col]
            assert derived.father_idx[new_col] == old_col                     # 溯源：指回父数据集的列
    assert sorted(set(parent.sample_idx)) == [0, 1, 2, 3]                     # 父数据集不变

    before = (dict(session.datasets), len(heard))
    failures = [(9, [0], KeyError),          # 没有这个父数据集
                (1, [0, 7], ValueError),     # 没有这个样品
                (1, [1, 1], ValueError),     # 样品重复
                (1, [], ValueError),         # 一个样品都没选
                (1, [True, False], TypeError),   # bool 不算样品号（True 会被当成样品 1）
                (1, [0.0], TypeError)]       # 浮点不算样品号
    for parent_id, samples, error in failures:
        with pytest.raises(error):
            session.derive_dataset(parent_id, samples)
        assert (dict(session.datasets), len(heard)) == before, samples
    assert session.derive_dataset(1, [2]) == 3                                # 失败没有占用编号


def test_derive_dataset_with_groups(tmp_path):
    """重排时一并编组：分组按父数据集的样品号写，Session 按位置换成新编号，组序、组内顺序和样式不变；
    分组不合法时整个动作失败，不留没有分组的派生数据集，也不改调用方的字典。"""
    session = Session()
    heard = []
    session.subscribe(lambda topic, item_id: heard.append((topic, item_id)))
    session.load(write_file(tmp_path, 'a.csv', 4), columns_per_sample=4)
    heard.clear()

    groups = {'1st': {'num': [0, 3], 'linestyle': 'dash'}, '2nd': {'num': [1]}}
    assert session.derive_dataset(1, [3, 1, 0], groups=groups) == 2          # 新编号：3→0、1→1、0→2
    derived = session.entry(2).groups
    assert derived.names == ['1st', '2nd']
    assert derived.sample_ids('1st') == [2, 0]
    assert derived.sample_ids('2nd') == [1]
    assert derived.options('1st') == {'linestyle': 'dash'}
    assert groups == {'1st': {'num': [0, 3], 'linestyle': 'dash'}, '2nd': {'num': [1]}}   # 调用方的字典没变
    assert heard == [('datasets', 2), ('groups', 2)]

    heard.clear()
    assert session.derive_dataset(1, [0], groups={}) == 3                   # 空分组：和不传一样
    assert session.entry(3).groups.names == [] and heard == [('datasets', 3)]

    # Group 认的其他 num 写法也按父样品号换算（3→0、1→1、0→2）
    other_forms = [(3, [0]), (np.int64(0), [2]), (range(2), [2, 1]), (np.array([1, 3]), [1, 0]), ((3, 0), [0, 2])]
    for num, expected in other_forms:
        dataset_id = session.derive_dataset(1, [3, 1, 0], groups={'A': {'num': num}})
        assert session.entry(dataset_id).groups.sample_ids('A') == expected, num

    before = (dict(session.datasets), len(heard))
    next_id = max(session.datasets) + 1
    failures = [{'A': {'num': [0, 2]}},                     # 样品 2 不在这次重排里
                {'A': {'num': 2}},                          # 单个整数写法：同样不在
                {'A': {'num': range(1, 3)}},                # range 写法：含样品 2
                {'A': {'num': []}},                         # 空组（库报错）
                {'A': {'num': [0], 'linestyle': 'wavy'}},   # 线型不认识（库报错）
                {'A': {'linestyle': 'dash'}}]               # 缺 num（库报错）
    for bad in failures:
        with pytest.raises(ValueError):
            session.derive_dataset(1, [3, 1, 0], groups=bad)
        assert (dict(session.datasets), len(heard)) == before, bad
    assert session.derive_dataset(1, [2]) == next_id                          # 失败没有占用编号


def test_batch_redraws_with_groups_at_plot_time(tmp_path):
    """画 A → 改分组、导入 B → 按 A 的配方重画：用的还是画 A 时的数据和分组（前端提出的验收）。"""
    session = Session()
    a = session.load(write_file(tmp_path, 'a.csv', 4), columns_per_sample=4)
    session.entry(a).groups.add({'A': {'num': [0, 1], 'linestyle': 'dash'}})
    batch_id = session.plot(CurveRequest(dataset_id=a, by='group'))
    drawn_then = summary(session.batches[batch_id].figures)

    # 画完以后改分组（原地修改）、再导入一个不同的数据集
    session.entry(a).groups.set({'A': {'num': [2, 3], 'linestyle': 'dot'}})
    session.entry(a).groups.add({'B': {'num': [0]}})
    session.load(write_file(tmp_path, 'b.csv', 2), columns_per_sample=4)

    recipe = session.batches[batch_id].recipe
    assert recipe.groups_config == {'A': {'num': [0, 1], 'linestyle': 'dash'}}     # 快照没有跟着变
    entry = session.entry(recipe.dataset_id)
    redrawn, _ = draw_request(entry.dataset, Group(entry.dataset, recipe.groups_config), recipe.request)
    assert summary(redrawn) == drawn_then


def test_session_dataset_group_batch_actions(tmp_path):
    """改名 / 删除数据集、删除分组、删除批次：成功时改好再通知，失败时状态和通知都不变。"""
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

    # 分组：删除（新建、修改由编组工作台整份保存，见 test_replace_groups_checks_base_then_swaps）
    add_groups(session, a, {'A': {'num': [0, 1]}, 'B': {'num': [2]}})
    heard.clear()
    unchanged(lambda: session.delete_group(a, 'Z'), ValueError)                       # 没有这个分组
    session.delete_group(a, 'A')
    assert session.entry(a).groups.names == ['B']
    assert heard == [('groups', a)]
    session.delete_group(a, 'B')
    heard.clear()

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


def test_replace_groups_checks_base_then_swaps(tmp_path):
    """整份替换分组：当前分组与底稿（含组序）一致才换，一次通知；底稿过期或配置无效时分组不变、不通知。"""
    session = Session()
    heard = []
    session.subscribe(lambda topic, item_id: heard.append((topic, item_id)))
    a = session.load(write_file(tmp_path, 'a.csv', 4), columns_per_sample=4)
    add_groups(session, a, {'A': {'num': [0, 1], 'note': '对照'}, 'B': {'num': [2]}})
    base = session.entry(a).groups.to_config()
    heard.clear()

    def saved():
        return list(session.entry(a).groups.to_config().items())     # 带组序

    # 失败：分组、通知都不变
    reordered = dict(reversed(base.items()))                         # 内容相同、组序不同，也算已在别处修改
    failures = [
        ({'A': {'num': [0]}}, {'A': base['A']}),                     # 底稿里有 B，当前没有：别处删了 B
        ({'A': {'num': [0]}}, reordered),
        ({'A': {'num': [9]}}, base),                                 # 样品不存在，库报错
        ({'A': {'num': [0], 'linestyle': 'wavy'}}, base),            # 不认识的线型
    ]
    for config, stale in failures:
        before = saved()
        with pytest.raises(ValueError):
            session.replace_groups(a, config, base=stale)
        assert saved() == before and heard == [], config

    # 成功：改名（A → 对照组，自定义字段跟着走）、改样式、调组序、样品跨组重叠、删掉 B
    config = {'新组': {'num': (3, 0), 'linestyle': 'dash'},
              '对照组': {'num': [0, 1], 'note': '对照', 'color': '#1e40af'}}
    session.replace_groups(a, config, base=base)
    assert saved() == [('新组', {'num': [3, 0], 'linestyle': 'dash'}),
                       ('对照组', {'num': [0, 1], 'note': '对照', 'color': '#1e40af'})]
    assert config['新组']['num'] == (3, 0)                            # 调用方的字典不被改动
    assert heard == [('groups', a)]

    # 换过一次后，旧底稿就过期了
    with pytest.raises(ValueError):
        session.replace_groups(a, base, base=base)


def test_backend_modules_do_not_load_qt():
    """后端不导入 Qt 的那几层（设置、记录、翻译、Session、读写转换、共享类型）连同传递依赖都不加载 PySide6。

    使用独立进程观察模块导入后的状态，避免其余测试预先加载的 Qt 干扰结果。
    """
    modules = ['requests', 'records', 'translate', 'session', 'views', 'forms', 'view_types']
    code = '; '.join(['import sys', *(f'import plotlib_gui.{name}' for name in modules),
                      "print(sorted(m for m in sys.modules if m.split('.')[0] == 'PySide6'))"])
    result = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, check=True)
    assert result.stdout.strip() == '[]'
