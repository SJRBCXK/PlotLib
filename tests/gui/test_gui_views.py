"""验证会话记录如何转换成界面可读的目录条目。

主要检查同名项目、来源、通道信息及图窗状态在转换后是否保留。

文案按默认语言（中文）核对。
"""

import numpy as np

from conftest import write_samples_file
from plotlib.plan import sample_name
from plotlib_gui.records import DatasetEntry, DerivedSource
from plotlib_gui.requests import BarRequest, CurveRequest
from plotlib_gui.session import Session
from plotlib_gui.view_types import WindowState
from plotlib_gui.views import (WindowKey, channel_items, dataset_items, dataset_options, group_items, group_options,
                               group_planner, preview_column_items, result_items, sample_items)

UNITS = ["t(s)", "V(V)", "I(A)"]       # 通道 0、1、2


def load(session, tmp_path, name, n_samples):
    """写一个 n_samples 个样品的文件（样品名 S0、S1……）并读进 Session，返回数据集编号。"""
    t = np.arange(5.0)
    samples = {f"S{i}": np.column_stack([t, (i + 1) * t, np.sin(t + i)]).tolist() for i in range(n_samples)}
    return session.load(write_samples_file(tmp_path / name, UNITS, samples), columns_per_sample=4)


def test_dataset_views_list_entries_and_parents(tmp_path):
    """下拉只有编号和名字；目录的 parent：导入为 None、派生为来源编号、来源删除后仍是原编号；source 给悬停的来源。"""
    session = Session()
    first = load(session, tmp_path, "a.csv", 2)
    second = load(session, tmp_path, "b.csv", 2)
    # 直接构造已知父子关系，单独验证目录的显示数据。
    base = session.entry(first)
    for child_id, parent_id in [(10, first), (11, second)]:
        session.datasets[child_id] = DatasetEntry(id=child_id, name=f"child{child_id}", dataset=base.dataset,
                                                  groups=base.groups, source=DerivedSource(parent_id, "归一化"))
    session.delete_dataset(second)

    assert dataset_options(session) == [{'id': 1, 'name': 'a.csv'}, {'id': 10, 'name': 'child10'},
                                        {'id': 11, 'name': 'child11'}]
    # 悬停提示的来源依次使用文件路径、父数据集名称或已删除父数据集的编号。
    assert dataset_items(session) == [{'id': 1, 'name': 'a.csv', 'parent': None, 'source': str(tmp_path / "a.csv")},
                                      {'id': 10, 'name': 'child10', 'parent': 1, 'source': 'a.csv'},
                                      {'id': 11, 'name': 'child11', 'parent': 2, 'source': '#2'}]  # 来源已删，仍是原编号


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
    session.add_group(dataset_id, {'A': {'num': [3, 0], 'color': (255, 0, 0), 'linestyle': (3, 5),
                                         'marker': 'circle', 'hatch': 'slash', 'note': '自定义'},
                                   'B': {'num': [1]}})
    groups = session.entry(dataset_id).groups

    cases = [
        ('A', {'num': [3, 0], 'color': (255, 0, 0), 'linestyle': (3, 5), 'marker': 'circle', 'hatch': 'slash'}),
        ('B', {'num': [1]}),
    ]
    for name, expected in cases:
        assert group_options(groups, name) == expected, name
    assert group_items(groups) == [{'name': name, **expected} for name, expected in cases]


def test_group_planner_continues_after_existing_groups(tmp_path):
    """编组函数：新数据集从 1st、实线开始；向已有分组续编时，组名和线型都接在最大的标准序数组后面，
    每次调用按当时的组名算（对话框开着时别处增删分组也跟着变）。"""
    session = Session()
    dataset_id = load(session, tmp_path, "a.csv", 6)
    entry = session.entry(dataset_id)

    assert group_planner(entry.dataset)([5, 4], groups=2) == {
        "1st": {"num": [5], "linestyle": "solid"}, "2nd": {"num": [4], "linestyle": "dash"}}

    plan = group_planner(entry.dataset, existing_groups=entry.groups)
    assert list(plan([0, 1], groups=2)) == ["1st", "2nd"]                # 还没有分组
    session.add_group(dataset_id, {"1st": {"num": [0]}, "3rd": {"num": [1]}, "对照": {"num": [2]}})
    assert plan([5, 4], groups=2) == {                                    # 接在 3rd 后面，线型是第 4、5 种
        "4th": {"num": [5], "linestyle": "dot"}, "5th": {"num": [4], "linestyle": (3, 5)}}
    assert plan([5], groups=1, linestyles=False) == {"4th": {"num": [5]}}


def test_result_items_titles_and_window_states(tmp_path):
    """结果目录：各种批次的标题和图条目；窗口状态默认关闭，只有可见窗口能标为激活。"""
    session = Session()
    dataset_id = load(session, tmp_path, "a.csv", 2)
    session.add_group(dataset_id, {'A': {'num': [0, 1]}})
    session.plot(CurveRequest(dataset_id=dataset_id, by='sample'))                     # 批次 1：按样品，2 张
    session.plot(CurveRequest(dataset_id=dataset_id))                                  # 批次 2：全部样品一张
    session.plot(BarRequest(dataset_id=dataset_id, reduce='mean'))                     # 批次 3：柱状图
    session.plot(CurveRequest(dataset_id=dataset_id, by='sample', backend='plotly'))   # 批次 4：Plotly 多页
    session.plot(CurveRequest(dataset_id=dataset_id, by='group'))                      # 批次 5：按分组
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
