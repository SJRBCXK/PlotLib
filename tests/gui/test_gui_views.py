"""验证会话记录如何转换成界面可读的目录条目。

主要检查同名项目、来源、通道信息及图窗状态在转换后是否保留。

文案按默认语言（中文）核对。
"""

from math import isnan
from typing import Any

import numpy as np

from conftest import add_groups, write_samples_file
from plotlib.combine import combine_methods
from plotlib.compute import operations
from plotlib.dataset import DataSet
from plotlib.plan import sample_name
from plotlib.errors import PlotlibTypeError, PlotlibValueError
from plotlib.operators import onset_details
from plotlib_gui import session as session_module
from plotlib_gui.errors import DesktopValueError
from plotlib_gui.records import DatasetEntry, DerivedSource, FileSource, OnsetPreview
from plotlib_gui.requests import (BarRequest, CombineStep, ComputeRequest, CurveRequest, FormulaRowsStep, FormulaStep,
                                  OperationStep, PerSampleValues, PointOffsets, ValueRange)
from plotlib_gui.session import Session
from plotlib_gui.view_types import ComputeX, FormulaRows, WindowState
from plotlib_gui.views import (WindowKey, channel_items, combine_method_items, compute_channel_items,
                               compute_operation_items, compute_preview_values, dataset_items, dataset_options,
                               formula_check_values,
                               formula_rows_check_values, group_items, group_options, group_planner,
                               layered_check_values,
                               onset_diagnosis_error_values, onset_diagnosis_values, point_source_items,
                               preview_column_items, result_items, sample_items, x_overview_values)

UNITS = ["t(s)", "V(V)", "I(A)"]       # 通道 0、1、2


def load(session, tmp_path, name, n_samples):
    """写一个 n_samples 个样品的文件（样品名 S0、S1……）并读进 Session，返回数据集编号。"""
    t = np.arange(5.0)
    samples = {f"S{i}": np.column_stack([t, (i + 1) * t, np.sin(t + i)]).tolist() for i in range(n_samples)}
    return session.load(write_samples_file(tmp_path / name, UNITS, samples), columns_per_sample=4)


def test_dataset_views_list_entries_and_parents(tmp_path):
    """下拉只有编号和名字；目录的 parent：导入为 None、派生为来源编号、来源删除后仍是原编号；source 给悬停的来源
    （导入是文件路径，不是计算得到的派生是「来源」一行加处理说明）；samples 给「样品」文件夹，同 `sample_items`。"""
    session = Session()
    first = load(session, tmp_path, "a.csv", 2)
    second = load(session, tmp_path, "b.csv", 2)
    # 直接构造已知父子关系，单独验证目录的显示数据。
    base = session.entry(first)
    for child_id, parent_id in [(10, first), (11, second)]:
        session.datasets[child_id] = DatasetEntry(id=child_id, name=f"child{child_id}", dataset=base.dataset,
                                                  schemes={}, source=DerivedSource(parent_id, "归一化"))
    session.delete_dataset(second)

    assert dataset_options(session) == [{'id': 1, 'name': 'a.csv'}, {'id': 10, 'name': 'child10'},
                                        {'id': 11, 'name': 'child11'}]
    # 悬停提示的来源依次使用文件路径、父数据集名称或已删除父数据集的编号。
    samples = sample_items(base.dataset)                    # 「样品」文件夹：三项共用同一份数据
    assert samples and dataset_items(session) == [
        {'id': 1, 'name': 'a.csv', 'parent': None, 'source': str(tmp_path / "a.csv"), 'samples': samples},
        {'id': 10, 'name': 'child10', 'parent': 1, 'source': '来源：a.csv\n归一化', 'samples': samples},
        {'id': 11, 'name': 'child11', 'parent': 2, 'source': '来源：#2\n归一化', 'samples': samples},   # 来源已删，仍是原编号
    ]


def test_dataset_items_describe_how_derived_datasets_were_computed():
    """计算得到的数据集，目录悬停逐行列出来源、计算、样品（只选了一部分时）、通道和 X、显式给出的参数、标题。
    参数名用界面文案，选项值有文案的用文案；范围留空的一端或整个范围：裁剪写「不限」，重采样写「自动」（取样品并集）；
    重采样的步长和点数二选一，只列生效的那个（都没给时只列步长「自动」）；偏移写来自哪个点结果的哪个通道，
    点结果删掉后写编号并注明已删除，没检出的样品另起一行；没有来源的偏移快照按样品列出数值。
    公式写原文和套用通道，分行公式逐行列出。"""
    session = Session()
    parent = adopt(session, step_dataset())
    onset = OperationStep('onset', (1,), x=0, params=(('algorithm', 'threshold'),))
    found = session.compute_dataset(ComputeRequest(parent, None, onset), name='起点')

    def crop(offset):
        return session.compute_dataset(ComputeRequest(parent, None, OperationStep(
            'slice_x', (1, 2), x=0, params=(('span', (0.0, None)), ('offset', offset), ('align', True)))))
    by_points = crop(PointOffsets(found, 1))
    undetected = crop(PerSampleValues(((0, 0.3), (1, None)), source=PointOffsets(found, 1)))
    plain = crop(PerSampleValues(((0, 0.3), (1, None))))
    whole = session.compute_dataset(ComputeRequest(parent, None, OperationStep(
        'slice_x', (1,), x=0, params=(('span', None),))))

    def resample(*params, samples=None, title=None):
        return session.compute_dataset(ComputeRequest(parent, samples, OperationStep(
            'resample', (2,), x='index', params=params), title=title))
    resampled = resample(('method', 'bin'), ('step', 2.0), ('n', None), ('span', (0.0, None)), samples=(1,), title='Z')
    by_count = resample(('step', None), ('n', 9), ('span', None))
    automatic = resample(('step', None), ('n', None))
    formula = session.compute_dataset(ComputeRequest(parent, None, FormulaStep('y - first(y)', each=(1, 2)), title=''))
    rows = session.compute_dataset(ComputeRequest(parent, None, FormulaRowsStep(
        (('base', 'first(c1)'), ('d', 'c1 - base')), ('d',))))
    session.add_scheme(parent, config={'g': {'num': [1, 0]}})
    layered = session.compute_dataset(ComputeRequest(parent, None, FormulaRowsStep(
        (('p', 'max(y)'), ('d', 'g.s1.p - g.s0.p', 'group'), ('top', 'max(d)', 'all')), ('top',), each=(1,)),
        group_scheme='分组方案 1'))
    pair = ('pair', (('compare', 1), ('reference', 0), ('how', 'change')))
    grouped = session.compute_dataset(ComputeRequest(parent, None, CombineStep((1, 2), within=pair), x='index',
                                                     group_scheme='分组方案 1'))
    among = session.compute_dataset(ComputeRequest(parent, None, CombineStep((1,), 'max', among=pair)))
    cut = session.compute_dataset(ComputeRequest(parent, None, FormulaRowsStep((('m', 's0.c1', 'all'),), ('m',)), x=0,
                                                 range=ValueRange('index', None, 1), x_tolerance=0.5, scope='among'))
    part = session.compute_dataset(ComputeRequest(parent, None, CombineStep((1,), 'max', among=pair),
                                                  range=ValueRange('y', -100, 100)))
    crop_head = ['来源：r', '计算：数据裁剪', '通道：c1、c2（X：c0）', 'X 范围：0 ～ 不限']
    expected = {
        by_points: crop_head + ['偏移量：「起点」的 c1', '输出 X 减去偏移量：是'],
        undetected: crop_head + ['偏移量：「起点」的 c1', '未检出：B', '输出 X 减去偏移量：是'],
        plain: crop_head + ['偏移量：A 0.3、B 未检出', '输出 X 减去偏移量：是'],
        whole: ['来源：r', '计算：数据裁剪', '通道：c1（X：c0）', 'X 范围：不限'],
        resampled: ['来源：r', '计算：重采样', '样品：B', '通道：c2（X：序号）', '方法：分箱平均', '步长：2', 'X 范围：0 ～ 自动',
                    '标题：Z'],
        by_count: ['来源：r', '计算：重采样', '通道：c2（X：序号）', '网格点数：9', 'X 范围：自动'],
        automatic: ['来源：r', '计算：重采样', '通道：c2（X：序号）', '步长：自动'],
        formula: ['来源：r', '公式：y - first(y)', '套用通道：c1、c2', '标题：无'],
        rows: ['来源：r', '分行公式（输出 d）：', '  base = first(c1)', '  d = c1 - base'],
        layered: ['来源：r', '分行公式（输出 top）：', '  p = max(y)', '  d = g.s1.p - g.s0.p（每组）', '  top = max(d)（全部）',
                  '套用通道：c1', '分组方案：分组方案 1'],
        grouped: ['来源：r', '分组计算', '分行公式（输出 within_change）：',
                  '  within_change = (g.s1.y - g.s0.y) / g.s0.y * 100（每组）', '套用通道：c1、c2', 'X：序号',
                  '分组方案：分组方案 1'],
        among: ['来源：r', '样品间计算', '分行公式（输出 among_change）：', '  value = max(y)',
                '  among_change = (s1.value - s0.value) / s0.value * 100（全部）', '套用通道：c1'],
        cut: ['来源：r', '分行公式（输出 m）：', '  m = s0.c1（全部）', 'X：c0', '范围：行序号 ≤ 1', 'X 核对：允许相差 0.5'],
        part: ['来源：r', '样品间计算', '分行公式（输出 among_change）：', '  part = where(-100 <= y <= 100, y, nan)',
               '  value = max(part)', '  among_change = (s1.value - s0.value) / s0.value * 100（全部）', '套用通道：c1',
               '范围：Y -100 ～ 100'],
    }

    def hover():
        return {item['id']: item.get('source', '').split('\n') for item in dataset_items(session)}
    assert {key: hover()[key] for key in expected} == expected
    session.delete_dataset(found)                       # 点结果删掉：写编号，注明已删除
    assert hover()[by_points][4] == f'偏移量：#{found}（已删除）的 c1'


def test_dataset_options_tell_same_names_apart(tmp_path):
    """下拉里同名的数据集补上来源，依次试文件夹名 → 文件夹路径 → 编号；不重名的只显示名称。"""
    def option_names(paths):
        session = Session()
        for path in paths:
            path.parent.mkdir(parents=True, exist_ok=True)
            load(session, path.parent, path.name, 1)
        return [option['name'] for option in dataset_options(session)]

    a, b = tmp_path / "x" / "A", tmp_path / "y" / "A"
    scenarios = [
        ([a / "data.csv", a / "other.csv"], ["data.csv", "other.csv"]),                     # 不重名：只有名称
        ([a / "data.csv", tmp_path / "B" / "data.csv"], ["data.csv · A", "data.csv · B"]),    # 文件夹名能区分
        ([a / "data.csv", b / "data.csv"], [f"data.csv · {a}", f"data.csv · {b}"]),          # 文件夹同名：用路径
        ([a / "data.csv", a / "data.csv"], ["data.csv · #1", "data.csv · #2"]),              # 同一个文件读两次：用编号
    ]
    for paths, expected in scenarios:
        assert option_names(paths) == expected, paths


def test_dataset_content_views_match_library(tmp_path):
    """通道、样品、预览列：编号、单位、样品名与库一致；预览表头没有单位时用「通道 N」。"""
    session = Session()
    dataset = session.entry(load(session, tmp_path, "a.csv", 3)).dataset

    assert channel_items(dataset) == [{'id': 0, 'unit': 't(s)'}, {'id': 1, 'unit': 'V(V)'}, {'id': 2, 'unit': 'I(A)'}]
    assert sample_items(dataset) == [{'id': i, 'name': sample_name(dataset, i)} for i in range(3)]
    assert [item['name'] for item in sample_items(dataset)] == ['S0', 'S1', 'S2']

    columns = preview_column_items(dataset)
    assert [(c['sample'], c['channel']) for c in columns] == list(zip(dataset.sample_idx, dataset.channel_idx))
    assert columns[1] == {'sample': 0, 'channel': 1, 'title': 'S0 · V(V)', 'sample_name': 'S0', 'unit': 'V(V)'}
    dataset.units = ['' if channel == 1 else unit for channel, unit in zip(dataset.channel_idx, dataset.units)]
    assert preview_column_items(dataset)[1]['title'] == 'S0 · 通道 1'
    assert channel_items(dataset)[1] == {'id': 1, 'unit': ''}


def test_group_views_pass_members_and_known_styles(tmp_path):
    """分组：成员按配置顺序；只带编辑器认识的四个样式键，没设置的不出现，自定义字段不进界面。"""
    session = Session()
    dataset_id = load(session, tmp_path, "a.csv", 4)
    add_groups(session, dataset_id, {'A': {'num': [3, 0], 'color': (255, 0, 0), 'linestyle': (3, 5),
                                         'marker': 'circle', 'hatch': 'slash', 'note': '自定义'},
                                   'B': {'num': [1]}})
    groups = session.entry(dataset_id).schemes['分组方案 1']

    cases = [
        ('A', {'num': [3, 0], 'color': (255, 0, 0), 'linestyle': (3, 5), 'marker': 'circle', 'hatch': 'slash'}),
        ('B', {'num': [1]}),
    ]
    for name, expected in cases:
        assert group_options(groups, name) == expected, name
    assert group_items(groups) == [{'name': name, **expected} for name, expected in cases]


def test_dataset_source_from_unknown_compute(tmp_path):
    """来源里的计算名、方法名不认识时（来自别的版本），这一行写登记时的说明，参数照列，别的条目不受影响。"""
    session = Session()
    parent = load(session, tmp_path, 'r.csv', 2)
    session.rename_dataset(parent, 'r')
    steps = (OperationStep('future', channels=(1,), x=0, params=(('depth', 3),)),
             CombineStep((1,), value='curve', among=('future', ())))
    for number, step in enumerate(steps, start=2):
        session.datasets[number] = DatasetEntry(number, 'd', session.entry(parent).dataset, {}, DerivedSource(
            parent, '计算：新算法', compute=ComputeRequest(parent, None, step)))
    sources = [item.get('source', '').split('\n') for item in dataset_items(session)]
    assert sources[1:] == [['来源：r', '计算：新算法', '通道：c1（X：c0）', 'depth：3'],
                           ['来源：r', '计算：新算法', '套用通道：c1']]


def test_group_scheme_items_follow_scheme_order(tmp_path):
    """组目录的两级条目：方案按建立顺序（改名不挪位置），组按方案里的顺序；没有方案或数据集不存在时为空列表。"""
    from plotlib_gui.views import group_scheme_items

    session = Session()
    dataset_id = load(session, tmp_path, "a.csv", 3)
    assert group_scheme_items(session, dataset_id) == [] and group_scheme_items(session, 99) == []
    first = session.add_scheme(dataset_id, config={'B': {'num': [1]}, 'A': {'num': [0], 'marker': 'circle'}})
    session.add_scheme(dataset_id)
    session.rename_scheme(dataset_id, first, '对照')
    assert group_scheme_items(session, dataset_id) == [
        {'name': '对照', 'groups': [{'name': 'B', 'num': [1]}, {'name': 'A', 'num': [0], 'marker': 'circle'}]},
        {'name': '分组方案 2', 'groups': []},
    ]


def test_group_planner_continues_after_given_names(tmp_path):
    """编组函数：不传组名时从 1st、实线开始；传入编组工作台草稿里的组名时，组名和线型都接在最大的标准序数组后面，
    每次调用按当次传入的组名算。"""
    session = Session()
    dataset_id = load(session, tmp_path, "a.csv", 6)
    plan = group_planner(session.entry(dataset_id).dataset)

    assert plan([5, 4], groups=2) == {
        "1st": {"num": [5], "linestyle": "solid"}, "2nd": {"num": [4], "linestyle": "dash"}}
    assert list(plan([0, 1], groups=2, names=[])) == ["1st", "2nd"]      # 草稿里还没有分组
    names = ["1st", "3rd", "对照"]
    assert plan([5, 4], groups=2, names=names) == {                       # 接在 3rd 后面，线型是第 4、5 种
        "4th": {"num": [5], "linestyle": "dot"}, "5th": {"num": [4], "linestyle": (3, 5)}}
    assert plan([5], groups=1, linestyles=False, names=names) == {"4th": {"num": [5]}}
    assert list(plan([5, 4], groups=2, names=["1st", "对照"])) == ["2nd", "3rd"]


def test_result_items_titles_and_window_states(tmp_path):
    """结果目录：各种批次的标题、数据集名和副标签以及图条目；窗口状态默认关闭，只有可见窗口能标为激活。"""
    session = Session()
    dataset_id = load(session, tmp_path, "a.csv", 2)
    add_groups(session, dataset_id, {'A': {'num': [0, 1]}})
    session.plot(CurveRequest(dataset_id=dataset_id, by='sample'))                     # 批次 1：按样品，2 张
    session.plot(CurveRequest(dataset_id=dataset_id))                                  # 批次 2：全部样品一张
    session.plot(BarRequest(dataset_id=dataset_id, reduce='mean'))                     # 批次 3：柱状图
    session.plot(CurveRequest(dataset_id=dataset_id, by='sample', backend='plotly'))   # 批次 4：Plotly 多页
    session.plot(CurveRequest(dataset_id=dataset_id, by='group', group_scheme='分组方案 1'))   # 批次 5：按分组
    windows: dict[WindowKey, WindowState] = {(1, 0): 'visible', (1, 1): 'hidden', (4, None): 'visible'}

    cases = [
        (None, {1: ('#1 a.csv · 2 张', [(0, 'S0', 'visible', False), (1, 'S1', 'hidden', False)]),
                4: ('#4 a.csv · Plotly', [(None, '全部页', 'visible', False)])}),
        ((1, 0), {1: ('#1 a.csv · 2 张', [(0, 'S0', 'visible', True), (1, 'S1', 'hidden', False)])}),
        ((1, 1), {1: ('#1 a.csv · 2 张', [(0, 'S0', 'visible', False), (1, 'S1', 'hidden', False)])}),  # 隐藏的不算激活
        ((4, None), {4: ('#4 a.csv · Plotly', [(None, '全部页', 'visible', True)])}),
    ]
    for active, expected in cases:
        items = {item['id']: item for item in result_items(session, windows, active)}
        assert list(items) == [1, 2, 3, 4, 5]
        assert all(item['dataset'] == dataset_id for item in items.values())
        for batch_id, (title, figures) in expected.items():
            assert items[batch_id]['title'] == title, (active, batch_id)
            assert [(f['key'], f['title'], f['window_state'], f['active']) for f in items[batch_id]['figures']] \
                == figures, (active, batch_id)

    items = {item['id']: item for item in result_items(session, {}, None)}
    single = [(items[i]['title'], [(f['title'], f['window_state']) for f in items[i]['figures']]) for i in (2, 3, 5)]
    assert single == [('#2 a.csv · 1 张', [('曲线图', 'closed')]),           # 画在一张图上：用图类型作标题
                      ('#3 a.csv · 1 张', [('柱状图', 'closed')]),
                      ('#5 a.csv · 1 张', [('A', 'closed')])]               # 按分组：组名
    # 批次行分开绘制的正文和副标签（批号由前端从 id 生成）：数据集名，张数或 Plotly
    assert [(item.get('dataset_name'), item.get('detail_label')) for item in items.values()] ==         [('a.csv', '2 张'), ('a.csv', '1 张'), ('a.csv', '1 张'), ('a.csv', 'Plotly'), ('a.csv', '1 张')]

    # 起过名、删掉的图：标题用新名字，张数只算列出的；「全部页」也能起名
    session.rename_batch(1, '对比')
    session.rename_figure(1, session.batches[1].ref(1), '甲')
    session.remove_figures([(1, session.batches[1].ref(0))])
    session.rename_batch(4, '网页')
    session.rename_figure(4, None, '总览')
    items = {item['id']: item for item in result_items(session, {}, None)}
    assert [(items[i]['title'], [f['title'] for f in items[i]['figures']]) for i in (1, 4)] == [
        ('#1 对比 · 1 张', ['甲']), ('#4 网页 · Plotly', ['总览'])]
    assert [(item.get('custom_name'), item.get('dataset_name'), item.get('removed_count'))
            for item in (items[1], items[2])] == [('对比', 'a.csv', 1), (None, 'a.csv', 0)]
    assert [(f.get('custom_name'), f.get('default_title')) for i in (1, 4) for f in items[i]['figures']] \
        == [('甲', 'S1'), ('总览', '全部页')]


def test_figure_edit_view_fills_effective_values(tmp_path):
    """
    单图编辑窗口回填有效值及其来源：
    - 身份、版本、能否撤销；整图字段给有效值和是否来自单图修改；
    - 轴的有效值是批次设置按字段叠加单图修改，范围取值方式分沿用批次、自动、手动；只给这张图有的轴；
    - 成员、曲线（按图层标识，单条颜色也回填）、选项（候选样品、轴、颜色条、图层数、映射占用）；
    - 柱状图：整图字段有 ``bar_mode``、``bar_width``，轴只有 ``y_axis``，系列按维度和原键，没有成员和曲线。
    """
    from plotlib.figure_editor import CurveChanges, FigureChanges, FigurePatch
    from plotlib.plot_spec import AxisStyle, FigureRef, Layer, LineStyle, ScatterMap
    from plotlib_gui.views import figure_edit_view

    session = Session()
    dataset_id = load(session, tmp_path, "a.csv", 3)
    layers = (Layer(0, 1, kind='scatter', mapping=ScatterMap(color=2)), Layer(0, 2, side='right'))
    batch_id = session.plot(CurveRequest(dataset_id=dataset_id, by='sample', layers=layers,
                                         x_axis=AxisStyle(format='{x:.1f}'), y_axis=AxisStyle(limits=(0.0, 10.0),
                                                                                              color='blue')))
    ref = FigureRef('sample', 1)
    session.edit_figure(batch_id, 0, ref, FigurePatch(
        figure=FigureChanges(y_axis=AxisStyle(limits=(None, None)), y2_axis=AxisStyle(limits=(-1.0, 1.0)), x_title=''),
        curves=(CurveChanges(sample=1, layer='L2', style=LineStyle(color='red')),)))

    view = figure_edit_view(session, batch_id, ref)
    assert (view['batch_id'], view['revision'], view['ref'], view['can_undo']) == (
        batch_id, 1, {'kind': 'sample', 'key': 1}, True)
    figure = view['figure']
    assert 'x_axis' in figure and 'y2_axis' in figure and 'colorbar' in figure and 'bar_mode' not in figure
    assert figure.get('x_axis') == {'value': {'format': '{x:.1f}'}, 'edited': False, 'range_mode': 'inherit'}
    assert figure['y_axis'] == {'value': {'limits': (None, None), 'color': 'blue'}, 'edited': True, 'range_mode': 'auto'}
    assert figure.get('y2_axis') == {'value': {'limits': (-1.0, 1.0)}, 'edited': True, 'range_mode': 'manual'}
    assert (figure['x_title'], figure.get('members'), figure['name']) == (
        {'value': '', 'edited': True}, {'value': (1,), 'edited': False}, {'value': 'S1', 'edited': False})
    assert view['members'] == {1: {'rows': {'value': None, 'edited': False}, 'color': {'value': None, 'edited': False}}}
    assert [(curve['layer'], curve['kind'], curve['style'], curve['label']['edited']) for curve in view['curves']] == [
        ('L1', 'scatter', {'value': {}, 'edited': False}, False),
        ('L2', 'line', {'value': {'color': 'red'}, 'edited': True}, False)]
    assert view['options'] == {
        'backend': 'matplotlib', 'samples': sample_items(session.entry(dataset_id).dataset),
        'axes': ['x_axis', 'y_axis', 'y2_axis'], 'colorbar': True, 'layer_count': 2,
        'scatter_mapping': {'L1': {'color_mapped': True, 'size_mapped': False}}}
    assert view['bars'] == []

    bars = session.plot(BarRequest(dataset_id=dataset_id, channels=(1, 2), reduce='mean', mode='stack',
                                   y_axis=AxisStyle(limits=(0.0, None))))
    view = figure_edit_view(session, bars, FigureRef('bars', 'main'))
    figure = view['figure']
    assert figure.get('bar_mode') == {'value': 'stack', 'edited': False} and 'x_axis' not in figure
    assert figure['y_axis'] == {'value': {'limits': (0.0, None)}, 'edited': False, 'range_mode': 'inherit'}
    assert [(bar['series'], bar['key'], bar['style']) for bar in view['bars']] == [
        ('channel', 1, {'value': {}, 'edited': False}), ('channel', 2, {'value': {}, 'edited': False})]
    assert (view['members'], view['curves'], view['can_undo']) == ({}, [], False)
    assert (view['options']['axes'], view['options']['colorbar'], view['options']['layer_count']) == (['y_axis'], False, 0)


def test_batch_edit_view_and_issues(tmp_path):
    """
    批次编辑窗口回填图的种类、带图层标识的有效表单值、
    固定的数据集和样品、通道、绘图时的分组快照（之后改了分组也不变）、版本、能否撤销。
    跳过项转成窗口要的值 ``edit_issue_values``：图的身份、目标、字段、原因，有队列序号时带上。
    """
    from dataclasses import replace

    from plotlib.plot_spec import FigureRef
    from plotlib_gui.forms import curve_values
    from plotlib_gui.records import EditIssue
    from plotlib_gui.views import batch_edit_view, edit_issue_values

    session = Session()
    dataset_id = load(session, tmp_path, "a.csv", 3)
    add_groups(session, dataset_id, {'A': {'num': [0, 1]}})
    batch_id = session.plot(CurveRequest(dataset_id=dataset_id, by='group', group_scheme='分组方案 1'))
    add_groups(session, dataset_id, {'B': {'num': [2]}})                            # 画完以后加的组不出现
    request = session.batches[batch_id].recipe.request
    assert isinstance(request, CurveRequest)

    view = batch_edit_view(session, batch_id)
    assert view['kind'] == 'curve' and view['form'] == curve_values(request)
    assert view['form']['layers'][0].get('id') == 'L1'
    dataset = session.entry(dataset_id).dataset
    assert view['data'] == {'dataset': {'id': dataset_id, 'name': 'a.csv'}, 'samples': sample_items(dataset),
                            'channels': channel_items(dataset), 'groups': [{'name': 'A', 'num': [0, 1]}],
                            'group_scheme': '分组方案 1'}
    assert (view['batch_id'], view['revision'], view['can_undo']) == (batch_id, 0, False)

    session.propose_batch(batch_id, 0, replace(request, legend_title='T'))
    assert batch_edit_view(session, batch_id)['can_undo'] is True
    session.rename_scheme(dataset_id, '分组方案 1', '改名')                                 # 显示的仍是画图时的名字
    assert batch_edit_view(session, batch_id)['data'].get('group_scheme') == '分组方案 1'

    bars = session.plot(BarRequest(dataset_id=dataset_id, reduce='mean'))
    bar_view = batch_edit_view(session, bars)
    assert bar_view['kind'] == 'bar' and bar_view['data']['groups'] == []
    assert 'group_scheme' in bar_view['data'] and bar_view['data'].get('group_scheme') is None   # 没用分组

    issues = [EditIssue(ref=FigureRef('group', 'A'), target=('figure',), fields=(), reason='figure_missing'),
              EditIssue(ref=FigureRef('sample', 2), target=('curve', 2, 'L1'), fields=('label',), reason='layer_missing',
                        index=3)]
    assert [edit_issue_values(issue) for issue in issues] == [
        {'ref': {'kind': 'group', 'key': 'A'}, 'target': ('figure',), 'fields': [], 'code': 'figure_missing'},
        {'ref': {'kind': 'sample', 'key': 2}, 'target': ('curve', 2, 'L1'), 'fields': ['label'],
         'code': 'layer_missing', 'queue_index': 3}]


# ----------------------------------------------------------------------------
# D06 计算窗口：计算清单、可选通道、公式检查、预览表格
# ----------------------------------------------------------------------------

def uneven_dataset():
    """样品 0（A）有通道 0、1；样品 1（B）有通道 0、1、2；各 2 行。读文件做不出各样品通道数不同的数据集。"""
    dataset = DataSet()
    dataset.expandata(DataSet().form_array(np.array([[1.0, 3.0], [2.0, 4.0]]), ['A'] * 2, ['t', 'V'], 0,
                                           repeat_times=2))
    dataset.expandata(DataSet().form_array(np.array([[1.0, 5.0, 7.0], [2.0, 6.0, 8.0]]), ['B'] * 3,
                                           ['t', 'V', 'I'], 1, repeat_times=3))
    return dataset


def test_compute_operation_and_channel_items(tmp_path):
    """计算清单按登记顺序，给出是否需要 x、归并方式、参数名和默认值（没有默认值的不写 default，x 不算参数）；
    一列出几部分的计算按输出顺序给出 parts，其余不写；可选通道是所选样品都有的通道。"""
    items = {item['name']: item for item in compute_operation_items()}
    assert list(items) == [name for name in operations()]
    assert items['derivative'] == {'name': 'derivative', 'needs_x': True, 'mode': 'append', 'parameters': []}
    assert items['baseline'].get('parts') == ['corrected', 'baseline']
    assert items['smooth']['parameters'] == [{'name': 'window', 'default': 5}]
    assert items['reduce'] == {'name': 'reduce', 'needs_x': False, 'mode': 'extract',
                               'parameters': [{'name': 'how', 'default': 'mean'}]}
    assert items['norm']['parameters'] == [{'name': 'order', 'default': 2}]

    session = Session()
    dataset = session.entry(load(session, tmp_path, 'a.csv', 2)).dataset
    assert compute_channel_items(dataset, None) == channel_items(dataset)
    uneven = uneven_dataset()
    assert [item['id'] for item in compute_channel_items(uneven, None)] == [0, 1]       # B 的通道 2 不是共有的
    assert compute_channel_items(uneven, [1]) == [{'id': 0, 'unit': 't'}, {'id': 1, 'unit': 'V'},
                                                  {'id': 2, 'unit': 'I'}]


def test_formula_check_values_report_errors_as_data():
    """公式检查不抛异常：写错时给库的错误键、文字、字符位置（整个框都有问题时为 None）和框；
    写对时给用到的通道、各样品缺的通道、自动标题（用到数据集里没有的通道、或用了 y 时没有）和是否用了 y。"""
    uneven = uneven_dataset()
    assert formula_check_values(uneven, None, 'c1 / max(c1)') == {
        'ok': True, 'diagnostic': None, 'channels': [1], 'missing': [], 'default_title': 'V / max(V)', 'uses_y': False,
        'layered': False, 'uses_groups': False}
    assert formula_check_values(uneven, None, 'y / c0') == {      # 标题要看套用的通道，这里给不出
        'ok': True, 'diagnostic': None, 'channels': [0], 'missing': [], 'default_title': None, 'uses_y': True,
        'layered': False, 'uses_groups': False}
    caret = formula_check_values(uneven, None, 'c1 ^ 2')
    assert caret['diagnostic'] is not None
    assert (caret['ok'], caret['diagnostic']['key'], caret['diagnostic']['start'], caret['diagnostic']['end']) == (
        False, 'formula.caret', 0, 6)
    assert '**' in caret['diagnostic']['message'] and caret['channels'] == [] and caret['default_title'] is None
    empty = formula_check_values(uneven, None, '  ')
    assert empty['diagnostic'] is not None
    assert empty['diagnostic'] == {'key': 'formula.empty', 'message': empty['diagnostic']['message'],
                                   'start': None, 'end': None, 'row': None, 'field': 'expression'}
    assert formula_check_values(uneven, None, 'c2 + c1') == {
        'ok': False, 'diagnostic': None, 'channels': [1, 2], 'missing': [{'id': 0, 'name': 'A', 'channels': [2]}],
        'default_title': 'I + V', 'uses_y': False, 'layered': False, 'uses_groups': False}
    assert formula_check_values(uneven, [1], 'c2 + c1')['ok']                         # 只选 B：不缺
    assert not formula_check_values(uneven, [], 'c1')['ok']                           # 一个样品也没选：不能算
    assert formula_check_values(uneven, None, 'c9')['default_title'] is None


def test_formula_rows_check_values_locate_rows_and_boxes():
    """分行公式检查同单式：写对时另给规整后的变量名（按行）、是否用了 y，只有一个输出且没用 y 时标题是变量名；
    写错时诊断带行（从 1 起，输出栏为 None）和框，位置是那个框里的偏移，整个框都有问题时为 None；
    不对应某个框的错误（如行太多）不带行和框。"""
    uneven = uneven_dataset()
    rows: FormulaRows = [('ｂａｓｅ', 'first(c1)'), ('d', 'c2 - base')]
    assert formula_rows_check_values(uneven, None, rows, ['d']) == {
        'ok': False, 'diagnostic': None, 'channels': [1, 2], 'missing': [{'id': 0, 'name': 'A', 'channels': [2]}],
        'default_title': 'd', 'uses_y': False, 'layered': False, 'uses_groups': False, 'variables': ['base', 'd']}
    assert formula_rows_check_values(uneven, [1], rows, ['d', 'base'])['ok']           # 只选 B：不缺
    assert formula_rows_check_values(uneven, [1], rows, ['d', 'base'])['default_title'] is None   # 几个输出
    assert formula_rows_check_values(uneven, None, [('d', 'y - c0')], ['d']).get('uses_y')
    assert formula_rows_check_values(uneven, None, [('d', 'y - c0')], ['d'])['default_title'] is None
    cases = [   # (各行, 输出, 键, 起, 止, 行, 框)
        ([('a', 'c1'), ('b', 'a ^ 2')], ['b'], 'formula.caret', 0, 5, 2, 'expression'),
        ([('if', 'c1')], ['if'], 'formula.variable_invalid', 0, 2, 1, 'variable'),
        ([('a', 'c1')], ['zz'], 'formula.output_unknown', 0, 2, None, 'output'),
        ([('a', 'c1'), ('b', '  ')], ['a'], 'formula.empty', None, None, 2, 'expression'),     # 整个框：不给范围
        ([('', 'c1')], ['a'], 'formula.variable_empty', None, None, 1, 'variable'),
        ([('a', 'c1')], [], 'formula.outputs_empty', None, None, None, 'output'),
    ]
    for formula, outputs, key, start, end, row, box in cases:
        check = formula_rows_check_values(uneven, None, formula, outputs)
        diagnostic = check['diagnostic']
        assert diagnostic is not None and not check['ok'] and check['channels'] == [], formula
        assert diagnostic == {'key': key, 'message': diagnostic['message'], 'start': start, 'end': end, 'row': row,
                              'field': box}, formula
    many = formula_rows_check_values(uneven, None, [(f'v{i}', 'c1') for i in range(33)], ['v0'])['diagnostic']
    assert many is not None and set(many) == {'key', 'message', 'start', 'end'} and many['key'] == 'formula.too_many_rows'


def test_layered_check_values_report_what_cannot_run(monkeypatch):
    """分层检查：能算时给出是否用到别的样品、分组和 y；写错、样品或组内位置不存在、没选方案、缺通道、X 不一致都放进诊断，
    能定位的带行和范围。只要引用到的样品有那个通道就能算。只有一行、没有变量名时按单式检查。
    数据多时先算开头几行，那里算不了的用完整数据再确认，不误报。"""
    session = Session()
    dataset = DataSet()
    for sample, (rows, channels) in enumerate([(4, 3), (4, 3), (4, 2), (3, 2)]):    # 样品 0、1 多一个通道 2，样品 3 短一行
        x = np.arange(float(rows)) + (sample == 2)                                      # 样品 2 的 X 错开 1
        block = np.column_stack([x] * channels)
        dataset.expandata(DataSet().form_array(block, [f'S{sample}'] * channels, ['t', 'V', 'I'][:channels], sample,
                                               repeat_times=channels))
    session.datasets[1] = DatasetEntry(1, 'a', dataset, {}, FileSource('a', 2))
    session.add_scheme(1, config={'A': {'num': [0, 1]}, 'B': {'num': [2]}}, scheme_name=lambda n: '方案')

    def run_check(samples, rows, outputs, x, scheme, *, span=None, tolerance=None, scope: Any = 'group'):
        return layered_check_values(session, {
            'dataset': 1, 'samples': samples, 'rows': rows, 'outputs': outputs, 'x': x, 'group_scheme': scheme,
            'range': span, 'x_tolerance': tolerance, 'scope': scope})         # scope 为 None 是不限制写法

    typical = [('p', 'max(y)'), ('m', 'mean(p)', 'group'), ('top', 'max(m)', 'all')]
    cases = [   # (样品, 各行, 输出, X, 方案, 错误键, 行, 起, 止)
        (None, typical, ['top'], 'index', '方案', None, None, None, None),
        (None, [('v', 'max(s0.c2) - max(s1.c1)', 'all')], ['v'], None, None, None, None, None, None),     # 样品 2、3 没有通道 2
        ([0, 1], [('', 'c1 - s0.c1')], [], 0, None, None, None, None, None),
        (None, typical, ['top'], None, None, 'error.session.compute_scheme_required', None, None, None),
        (None, [('d', 'max(g.s1.c1)', 'group')], ['d'], None, '方案', 'formula.path_member', 1, 4, 11),
        ([0, 1], [('a', '1'), ('d', 'max(s3.c1) + a')], ['d'], None, None, 'formula.path_sample', 2, 4, 9),
        ([0, 2], [('d', 'c1 - s0.c1')], ['d'], 0, None, 'formula.x_mismatch', None, None, None),
        ([0, 2], [('d', 'c1 - s0.c1')], ['d'], None, None, 'formula.x_needed', None, None, None),
        (None, [('d', 'g.c1', 'all')], ['d'], None, '方案', 'formula.path_own_group', 1, 0, 4),
    ]
    for limit in (10 ** 6, 0):                          # 第二遍：先算开头几行
        monkeypatch.setattr(session_module, '_CHECK_VALUES', limit)
        for samples, rows, outputs, x, scheme, key, row, start, end in cases:
            check = run_check(samples, rows, outputs, x, scheme, tolerance=0, scope=None)
            diagnostic = check['diagnostic']
            assert check['ok'] == (key is None) and check['missing'] == [], (rows, diagnostic)
            if key is None:
                assert diagnostic is None and check.get('layered'), rows
            else:
                assert diagnostic is not None and diagnostic['key'] == key, (rows, diagnostic)
                assert (diagnostic.get('row'), diagnostic['start'], diagnostic['end']) == (row, start, end), rows
    lacking = run_check(None, [('d', 's2.c2 - 1')], ['d'], 0, None, scope=None)
    assert not lacking['ok'] and lacking['diagnostic'] is not None
    check = run_check(None, typical, ['top'], 'index', '方案')
    assert (check.get('uses_groups'), check.get('uses_y'), check.get('variables')) == (True, True, ['p', 'm', 'top'])
    assert not run_check([], [('', 's0.c1 - s0.c1')], [], 0, None, scope=None)['ok']      # 一个样品也没选
    plain = run_check(None, [('d', 'c2')], ['d'], 'index', None, scope=None)             # 没用到别的样品
    assert plain == formula_rows_check_values(dataset, None, [('d', 'c2')], ['d']) and plain['missing']

    # 不核对 X 时只要行数相同；限定范围后首尾不齐的也能算；范围里没有数据时指出样品
    shifted: FormulaRows = [('v', 'max(s0.c1 - s2.c1)', 'all')]
    uneven: FormulaRows = [('v', 'max(s0.c1 - s3.c1)', 'all')]
    assert run_check([0, 2], shifted, ['v'], 0, None, scope=None)['ok']
    for span, key in ((None, 'formula.x_mismatch'), ({'by': 'index', 'low': None, 'high': 2}, None),
                      ({'by': 'x', 'low': 1, 'high': 2}, None), ({'by': 'x', 'low': None, 'high': None}, 'formula.x_mismatch'),
                      ({'by': 'x', 'low': 3, 'high': None}, 'error.session.range_empty'),
                      ({'by': 'y', 'low': 0, 'high': 1}, 'error.session.range_y_formula')):
        diagnostic = run_check(None, uneven, ['v'], 0, None, span=span, tolerance=0, scope='among')['diagnostic']
        assert (None if diagnostic is None else diagnostic['key']) == key, span

    # 公式的写法按所在窗口限制，指出是哪一处；分组窗口只算编了组的样品
    scopes: list = [   # (窗口, 各行, 错误键, 行, 起, 止)
        ('sample', [('v', 'c1 - s0.c1')], 'error.formula.scope_sample', 1, 5, 10),
        ('sample', [('v', 'c1'), ('m', 'max(v)', 'all')], 'error.formula.scope_sample_layer', 2, None, None),
        ('among', [('v', 'max(s0.c1) + max(g1.s0.c1)')], 'error.formula.scope_among', 1, 17, 25),
        ('among', [('v', 'max(c1)', 'group')], 'error.formula.scope_among_layer', 1, None, None),
        ('group', [('a', 'max(g0.s0.c1)'), ('v', 'a - max(s0.c1)')], 'error.formula.scope_group', 2, 8, 13),
        ('sample', [('v', 'c1')], None, None, None, None),
        ('among', [('v', 'max(s0.c1)', 'all')], None, None, None, None),
        ('group', [('v', 'max(c2)', 'group'), ('m', 'max(v)', 'all')], 'compute.channel_not_selected', None, None, None),
        ('group', [('v', 'max(c1)', 'group'), ('m', 'max(v)', 'all')], None, None, None, None),
    ]
    for scope, rows, key, row, start, end in scopes:
        diagnostic = run_check(None, rows, [rows[-1][0]], 0, '方案', scope=scope)['diagnostic']
        found = None if diagnostic is None else (diagnostic['key'], diagnostic.get('row'), diagnostic['start'],
                                                 diagnostic['end'])
        assert found == (None if key is None else (key, row, start, end)), (scope, rows)
    single = formula_check_values(dataset, None, 's0.c1', 'sample')['diagnostic']
    assert single is not None and (single['key'], single.get('row')) == ('error.formula.scope_sample', None)

    # 开头几行算不了时不直接下结论，用完整数据再算一次
    def too_short(dataset, rows):
        raise ValueError(rows)

    monkeypatch.setattr(session_module, '_first_rows', too_short)
    assert run_check([0, 1], [('', 'c1 - s0.c1')], [], 0, None, scope=None)['ok']
    assert combine_method_items()[1] == {'name': 'pair', 'per_member': False, 'parameters': [
        {'name': 'compare', 'type': 'member', 'choices': []}, {'name': 'reference', 'type': 'member', 'choices': []},
        {'name': 'how', 'type': 'choice', 'choices': ['diff', 'ratio', 'change']}]}
    assert [item['name'] for item in combine_method_items()] == list(combine_methods())


def test_x_overview_values_show_whether_samples_line_up():
    """计算前的 X 概况：各样品裁切后的行数、X 范围、点间隔，和第一个样品、本组第一个样品差多少，按当前设置能不能逐行算，
    以及共有的一段。不核对时只看行数；没有点的样品行数为 0；按分组看时按组列，没编组的不列。"""
    session = Session()
    dataset = DataSet()
    for sample, (start, rows) in enumerate([(0.0, 11), (0.0, 13), (0.5, 11), (0.5, 11), (90.0, 3)]):
        x = start + np.arange(rows) * 0.5
        dataset.expandata(DataSet().form_array(np.column_stack([x, x]), [f'S{sample}'] * 2, ['t', 'V'], sample,
                                               repeat_times=2))
    session.datasets[1] = DatasetEntry(1, 'a', dataset, {}, FileSource('a', 2))
    session.add_scheme(1, config={'A': {'num': [3, 2]}, 'B': {'num': [0, 1]}}, scheme_name=lambda n: '方案')

    def overview(samples=None, *, x: ComputeX = 0, span=None, tolerance=None, scheme=None):
        return x_overview_values(session, {'dataset': 1, 'samples': samples, 'x': x, 'range': span,
                                           'x_tolerance': tolerance, 'group_scheme': scheme})

    plain = overview([0, 1, 2])
    assert plain['samples'][1] == {'id': 1, 'name': 'S1', 'group': None, 'rows': 13, 'low': 0.0, 'high': 6.0, 'step': 0.5,
                                   'difference': None, 'matches': False, 'group_difference': None, 'group_matches': None}
    assert [(s['difference'], s['matches']) for s in plain['samples']] == [(0.0, True), (None, False), (0.5, True)]
    assert (plain['matches'], plain['group_matches'], plain['common']) == (False, None, [0.5, 5.0])
    for tolerance, fits in ((0, False), (0.4, False), (0.5, True), (None, True)):
        assert overview([0, 2], tolerance=tolerance)['matches'] == fits, tolerance

    cut = overview([0, 1, 2], span={'by': 'x', 'low': 0.5, 'high': 5}, tolerance=0)         # 裁到共有的一段就对得上
    assert cut['matches'] and [s['rows'] for s in cut['samples']] == [10, 10, 10]
    empty = overview(span={'by': 'x', 'low': None, 'high': 10})
    assert (empty['samples'][4]['rows'], empty['samples'][4]['low'], empty['samples'][4]['matches']) == (0, None, False)
    assert empty['common'] is None and not empty['matches']
    by_row = overview([0, 2], x='index', tolerance=0)
    assert by_row['matches'] and by_row['samples'][1]['high'] == 10

    grouped = overview(tolerance=0, scheme='方案')
    assert [(s['group'], s['id'], s['matches'], s['group_matches'], s['group_difference']) for s in grouped['samples']] == [
        ('A', 3, True, True, 0.0), ('A', 2, True, True, 0.0), ('B', 0, False, True, 0.0), ('B', 1, False, False, None)]
    assert (grouped['matches'], grouped['group_matches']) == (False, False)
    assert overview([3, 2, 0], tolerance=0, scheme='方案')['group_matches'] is True


def test_compute_preview_values_mark_results_and_padding(tmp_path):
    """预览表格：表头同数据预览，结果列标出来；只取前几行，总行数照实；拼接补的空格是 None，算出来的 NaN 保留；
    非有限值按样品给出样品名和行数。"""
    session = Session()
    dataset_id = load(session, tmp_path, 'a.csv', 2)
    preview = session.preview_compute(ComputeRequest(dataset_id, None, FormulaStep('1 / c0')))
    values = compute_preview_values(preview, rows=2)
    assert values['row_count'] == 5 and len(values['rows']) == 2
    columns = values['columns']
    assert [(c['sample'], c['channel'], c['is_result']) for c in columns] == [
        (0, 0, False), (0, 1, False), (0, 2, False), (0, 3, True),
        (1, 0, False), (1, 1, False), (1, 2, False), (1, 3, True)]
    assert columns[3]['title'] == 'S0 · 1 / t(s)'
    assert values['rows'][1][3] == 1.0 and values['rows'][0][3] == float('inf')
    assert values['nonfinite'] == [{'id': 0, 'name': 'S0', 'rows': 1}, {'id': 1, 'name': 'S1', 'rows': 1}]

    padded = adopt(session, _padded())
    shown = compute_preview_values(session.preview_compute(ComputeRequest(padded, None, FormulaStep('c1 * 2'))))
    assert shown['row_count'] == 3
    assert shown['rows'] == [[0.0, 1.0, 2.0, 0.0, 7.0, 14.0],
                             [1.0, 2.0, 4.0, None, None, None],                       # 样品 B 只有 1 行：补的是 None
                             [2.0, 3.0, 6.0, None, None, None]]
    nan_result = compute_preview_values(session.preview_compute(ComputeRequest(padded, None, FormulaStep('c1 * nan'))))
    computed = nan_result['rows'][0][5]
    assert isinstance(computed, float) and isnan(computed) and nan_result['rows'][1][5] is None   # 算出来的 NaN 保留
    reduced = compute_preview_values(session.preview_compute(
        ComputeRequest(padded, None, OperationStep('reduce', channels=(1,)))))
    assert reduced['rows'] == [[2.0, 7.0]]                                            # 提取：每个样品一行


def test_compute_preview_values_give_result_source_channels():
    """结果列带源通道号（来自 father_idx，通道号和列位置不同时也对）；原通道、对应不上来源的结果列不带。"""
    t = np.linspace(0, 1, 101)
    dataset = DataSet()
    for sample in range(2):
        step = (t >= 0.4) + 0.0
        dataset.expandata(DataSet().form_array(np.column_stack([t, t, step, 2 * step]), [f'S{sample}'] * 4,
                                               ['x(s)', 'pad', 'y(V)', 'z(V)'], sample, repeat_times=4))
    session = Session()
    dataset_id = adopt(session, dataset)

    def sources(step):
        values = compute_preview_values(session.preview_compute(ComputeRequest(dataset_id, None, step)))
        return [(c['sample'], c['channel'], c.get('source_channel')) for c in values['columns'] if c['is_result']]

    onset = sources(OperationStep('onset', (3, 2), x=0, params=(('algorithm', 'threshold'),)))
    assert onset == [(s, c, 3 if c < 3 else 2) for s in (0, 1) for c in range(6)]
    assert sources(FormulaStep('c2 + c3')) == [(0, 4, None), (1, 4, None)]
    values = compute_preview_values(session.preview_compute(ComputeRequest(dataset_id, None, FormulaStep('c2 * 2'))))
    assert all('source_channel' not in c for c in values['columns'] if not c['is_result'])


def test_compute_preview_values_group_resampled_channels_by_sample():
    """重采样提示：Session 给的（样品, 源通道）按样品归并，带样品名，按样品顺序；不插值的计算和公式是空列表。"""
    t = np.linspace(0, 1, 50)
    uneven = np.concatenate([np.linspace(0, 0.5, 40, endpoint=False), np.linspace(0.5, 1, 10)])
    dataset = DataSet()
    for sample, (name, x) in enumerate((('A', t), ('B', uneven))):
        y, z = np.sin(6 * x), np.cos(6 * x)
        if sample == 0:
            z[20] = np.nan                                       # 等距样品只有 z 有空洞
        dataset.expandata(DataSet().form_array(np.column_stack([x, y, z]), [name] * 3, ['t(s)', 'y(V)', 'z(V)'],
                                               sample, repeat_times=3))
    session = Session()
    dataset_id = adopt(session, dataset)

    def shown(step):
        values = compute_preview_values(session.preview_compute(ComputeRequest(dataset_id, None, step)))
        assert 'resampled' in values                             # 后端总是给出，前端缺省时按空列表处理
        return values['resampled']

    assert shown(OperationStep('filter', (1, 2), x=0, params=(('cutoff', 5),))) == [
        {'id': 0, 'name': 'A', 'channels': [2]}, {'id': 1, 'name': 'B', 'channels': [1, 2]}]
    assert shown(OperationStep('normalize', (1, 2))) == []
    assert shown(FormulaStep('c1 * 2')) == []


def test_compute_preview_values_group_input_gaps_by_sample():
    """输入中间缺测：Session 给的（样品, 源通道, 行数）按样品归并，带样品名，按样品顺序，通道项带行数；
    没有缺测时是空列表。"""
    dataset = DataSet()
    for sample, name in enumerate(('A', 'B')):
        x = np.linspace(0, 1, 30)
        y, z = np.sin(6 * x), np.cos(6 * x)
        if sample == 0:
            y[10:13] = np.nan                                    # 连续 3 行
            z[20] = np.nan
        else:
            z[5] = np.nan
        dataset.expandata(DataSet().form_array(np.column_stack([x, y, z]), [name] * 3, ['t(s)', 'y(V)', 'z(V)'],
                                               sample, repeat_times=3))
    session = Session()
    dataset_id = adopt(session, dataset)

    def shown(step):
        values = compute_preview_values(session.preview_compute(ComputeRequest(dataset_id, None, step)))
        assert 'gaps' in values                                  # 后端总是给出，前端缺省时按空列表处理
        return values['gaps']

    assert shown(OperationStep('normalize', (1, 2))) == [
        {'id': 0, 'name': 'A', 'channels': [{'channel': 1, 'count': 3}, {'channel': 2, 'count': 1}]},
        {'id': 1, 'name': 'B', 'channels': [{'channel': 2, 'count': 1}]}]
    assert shown(FormulaStep('c0 + 1')) == []
    # 每组一个样品时，结果的样品 0 是组名，缺测的样品名仍从父数据集取
    session.add_scheme(dataset_id, config={'组': {'num': [1, 0]}})
    grouped = ComputeRequest(dataset_id, None, CombineStep((1,), 'max', within=('summary', (('stats', ('mean',)),))),
                             group_scheme='分组方案 1')
    values = compute_preview_values(session.preview_compute(grouped))
    assert values.get('gaps') == [{'id': 0, 'name': 'A', 'channels': [{'channel': 1, 'count': 3}]}]
    assert [column.get('sample_name') for column in values['columns']] == ['组']


def step_dataset(shift: float = 0.0) -> DataSet:
    """两个样品 A、B：通道 0 是 t（0～1 s，101 行），通道 1 在 0.3 s、0.5 s 起阶跃，通道 2 是它的两倍。"""
    dataset = DataSet()
    t = np.linspace(0, 1, 101)
    for sample, (name, start) in enumerate((('A', 0.3), ('B', 0.5))):
        y = (t >= start) + shift
        dataset.expandata(DataSet().form_array(np.column_stack([t, y, 2 * y]), [name] * 3, ['t(s)', 'y(V)', 'z(V)'],
                                               sample, repeat_times=3))
    return dataset


def test_point_source_items_list_point_results_of_this_dataset():
    """点结果候选：父数据集是这个数据集、库的 points 能读出来的派生数据集，带显示名和源通道号（从小到大），按编号；
    普通计算结果、别的数据集算出的点结果、导入的数据集都不算；数据集不存在时为空。"""
    session = Session()
    parent_id = adopt(session, step_dataset())
    other_id = adopt(session, step_dataset(shift=5.0))
    onset = OperationStep('onset', (2, 1), x=0, params=(('algorithm', 'threshold'),))
    first = session.compute_dataset(ComputeRequest(parent_id, None, onset))
    session.compute_dataset(ComputeRequest(parent_id, None, OperationStep('normalize', (1,))))
    session.compute_dataset(ComputeRequest(other_id, None, onset))
    second = session.compute_dataset(ComputeRequest(parent_id, (1,), OperationStep('onset', (1,), x=0)))
    names = {option['id']: option['name'] for option in dataset_options(session)}
    assert point_source_items(session, parent_id) == [{'id': first, 'name': names[first], 'channels': [1, 2]},
                                                      {'id': second, 'name': names[second], 'channels': [1]}]
    assert point_source_items(session, 999) == []


def test_compute_preview_values_list_the_offsets_used():
    """裁行预览：按样品的偏移带样品名、按样品顺序，没检出是 None；不是按样品偏移的计算不带这个字段。"""
    session = Session()
    dataset_id = adopt(session, step_dataset())
    step = OperationStep('slice_x', (1,), x=0, params=(('offset', PerSampleValues(((0, 0.3), (1, None)))),))
    values = compute_preview_values(session.preview_compute(ComputeRequest(dataset_id, None, step)))
    assert values['offsets'] == [{'id': 0, 'name': 'A', 'value': 0.3},          # type: ignore[typeddict-item]
                                 {'id': 1, 'name': 'B', 'value': None}]
    plain = OperationStep('slice_x', (1,), x=0, params=(('offset', 0.3),))
    assert 'offsets' not in compute_preview_values(session.preview_compute(ComputeRequest(dataset_id, None, plain)))



def test_onset_diagnosis_values_are_plain_data():
    """起始点诊断交给页面的是普通 Python 数据：曲线是 float 列表（AIC 搜索区间外的 NaN 保留），标量的 NaN、无穷是 None；
    特征种类按算法（threshold 按所选特征）；安静段按 x 从小到大；单方向的阈值带另一侧为 None，aic、wavelet 没有带；
    未检出时起点、检测点为 None，曲线照给；插值标记照 Session 给的。"""
    t = np.linspace(0, 2, 801)
    rng = np.random.default_rng(0)
    step = (t >= 0.6) + 0.02 * rng.standard_normal(t.size)
    cases = [   # (参数, 信号, x, 特征种类)
        ({'smooth': 0.161, 'window': 0.025, 'threshold': 25}, step, t, 'derivative'),
        ({'algorithm': 'threshold', 'direction': 'up'}, step, t, 'value'),
        ({'algorithm': 'threshold', 'feature': 'energy'}, step, t, 'energy'),
        ({'algorithm': 'aic', 'smooth': 0.161, 'window': 0.025, 'threshold': 25}, step, t, 'aic'),
        ({'algorithm': 'wavelet'}, step, t, 'levels'),
        ({'algorithm': 'threshold'}, step[::-1], 2 - t, 'value'),                 # x 递减
    ]
    for kwargs, y, x, kind in cases:
        details = onset_details(y, x=x, **kwargs)
        values = onset_diagnosis_values(OnsetPreview(details, resampled=False), kwargs.get('feature', 'value'))
        label = str(kwargs)
        assert values['algorithm'] == details.algorithm and values['feature_kind'] == kind, label
        assert values['resampled'] is False
        for name in ('x', 'y', 'feature'):
            assert len(values[name]) == x.size and all(type(v) is float for v in values[name]), (label, name)
        assert values['x'] == details.x.tolist(), label
        assert values['onset'] == float(details.onset) and values['detected'] == float(details.detected), label
        quiet = values['quiet']
        assert quiet is not None and quiet == sorted(quiet) and set(quiet) == set(details.quiet), label
        if kind in ('aic', 'levels'):
            assert values['level'] is None and values['band'] is None, label
        else:
            assert values['level'] == details.level, label
    assert any(isnan(v) for v in onset_diagnosis_values(
        OnsetPreview(onset_details(step, x=t, **cases[3][0]), resampled=True))['feature'])     # AIC 区间外
    up = onset_diagnosis_values(OnsetPreview(onset_details(step, x=t, **cases[1][0]), resampled=True))
    assert up['band'] is not None and up['band'][0] is None and isinstance(up['band'][1], float)
    assert up['resampled'] is True
    both = onset_diagnosis_values(OnsetPreview(onset_details(step, x=t, **cases[0][0]), resampled=False))
    assert both['band'] is not None and all(isinstance(edge, float) for edge in both['band'])
    noise = onset_diagnosis_values(OnsetPreview(onset_details(step - (t >= 0.6), x=t, algorithm='threshold'),
                                                resampled=False))
    assert noise['onset'] is None and noise['detected'] is None and len(noise['feature']) == t.size


def test_onset_diagnosis_errors_point_at_fields():
    """诊断报错交给页面：键、当前语言的完整文字，能对应到参数的给出参数名（长度、百分比按报错里的名字），
    对应不到的为 None。"""
    t = np.linspace(0, 2, 801)
    y = (t >= 0.6) * 1.0
    cases = [   # (参数, 键, 字段)
        ({'smooth': -1}, 'compute.onset_length', 'smooth'),
        ({'algorithm': 'threshold', 'hold': 0}, 'compute.onset_length', 'hold'),
        ({'quiet': 0}, 'compute.onset_percent', 'quiet'),
        ({'threshold': 150}, 'compute.onset_percent', 'threshold'),
        ({'algorithm': 'wavelet', 'h': -1}, 'compute.onset_h', 'h'),
        ({'algorithm': 'wavelet', 'levels': 0}, 'compute.onset_levels', 'levels'),
        ({'algorithm': 'wavelet', 'wavelet': 'morl'}, 'compute.onset_wavelet', 'wavelet'),
        ({'algorithm': 'threshold', 'direction': 'left'}, 'compute.onset_direction', 'direction'),
        ({'algorithm': 'threshold', 'feature': 'slope'}, 'compute.onset_feature', 'feature'),
        ({'locate': 'middle'}, 'compute.onset_locate', 'locate'),
        ({'algorithm': 'cusum'}, 'compute.onset_algorithm', 'algorithm'),
    ]
    for kwargs, key, field in cases:
        try:
            onset_details(y, x=t, **kwargs)
        except (PlotlibValueError, PlotlibTypeError) as error:
            values = onset_diagnosis_error_values(error)
            assert values == {'key': key, 'message': str(error), 'field': field}, kwargs
        else:
            raise AssertionError(kwargs)
    single = DesktopValueError('error.session.onset_single')
    assert onset_diagnosis_error_values(single) == {'key': 'error.session.onset_single', 'message': str(single),
                                                    'field': None}

def adopt(session, dataset):
    """直接把数据集登记成条目（读文件做不出各样品行数、通道数不同的数据集，只在测试里这样做）。"""
    dataset_id = session._next_dataset_id
    session.datasets[dataset_id] = DatasetEntry(dataset_id, 'r', dataset, {}, FileSource('r.csv', 0))
    session._next_dataset_id += 1
    return dataset_id


def _padded():
    """样品 0 有 3 行、样品 1 只有 1 行：拼接后样品 1 末尾补 2 行 NaN。"""
    dataset = DataSet()
    dataset.expandata(DataSet().form_array(np.array([[0.0, 1.0], [1.0, 2.0], [2.0, 3.0]]), ['A'] * 2,
                                           ['t', 'V'], 0, repeat_times=2))
    dataset.expandata(DataSet().form_array(np.array([[0.0, 7.0]]), ['B'] * 2, ['t', 'V'], 1, repeat_times=2))
    return dataset
