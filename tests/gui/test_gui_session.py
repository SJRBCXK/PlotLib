"""验证桌面会话的状态变更、通知和后端依赖边界。

以会话操作作为入口检查提交与回滚。需要核对导入边界时用独立解释器检查 Qt 模块。

draw_request 是「设置 → 库调用」的翻译；检验方法是拿同样的意思手写一遍脚本，直接调用库，两边画出的结果应当一致。
"""

import subprocess
import sys
import warnings
from dataclasses import replace
from typing import Literal

import matplotlib.pyplot as plt
import numpy as np
import pytest

from conftest import add_groups, raises_key, write_samples_file
from plotlib import (AxesFormatter, AxisStyle, BarStyle, ColorbarStyle, DataPlotter, Group, Layer, LineStyle,
                     Selection, combine, point_offsets, points, run_formula, run_operation, select)
from plotlib.formatters import make_axes_formatter
from plotlib.operators import uniform_grid
from plotlib.dataset import DataSet
from plotlib.editdataset import crop_rows
from plotlib.errors import PlotlibValueError, PlotlibWarning
from plotlib.plan import sample_name
from plotlib.plot_spec import FigureRef, ScatterMap
from plotlib_gui.records import DatasetEntry, DerivedSource, FileSource
from plotlib_gui.requests import (BarRequest, CombineStep, ComputeRequest, CurveRequest, FormulaRow, FormulaRowsStep,
                                  FormulaStep, OperationStep, PerSampleValues, PlotAppearanceSettings, PointOffsets, ValueRange)
from plotlib_gui.errors import DesktopKeyError, DesktopValueError, FormulaScopeError
from plotlib_gui.session import Session
from plotlib_gui.translate import draw_request

UNITS = ["t(s)", "V(V)", "I(A)"]       # 通道 0、1、2
S1 = '分组方案 1'      # add_groups 建的第一套分组方案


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
    assert session.entry(1).name == 'a.csv' and session.entry(1).schemes == {}
    request = CurveRequest(dataset_id=1)
    assert session.plot(request) == 1
    assert session.batches[1].recipe.request == request and session.last_curve == request   # 图层补了标识
    assert session.last_bar is None
    assert heard == [('datasets', 1, 0), ('batches', 1, 1), ('request', None, 1)]

    # 失败的动作：每种都检查状态、通知、图窗都没变
    def snapshot():
        return (dict(session.datasets), dict(session.batches), session.last_curve, session.last_bar,
                len(heard), plt.get_fignums())

    failures = [
        (lambda: session.load(tmp_path / 'missing.csv', columns_per_sample=4), Exception),   # 文件不存在
        (lambda: session.plot(CurveRequest(dataset_id=9)), KeyError),                         # 没有这个数据集
        (lambda: session.plot(CurveRequest(dataset_id=1, by='group')), ValueError),           # 按分组画却没指明方案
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
    assert session.last_bar is not None and session.last_curve == request     # 柱状图不改曲线图的「上次设置」


def test_plot_assigns_layer_ids(tmp_path):
    """
    首次绘图时会话为缺少标识的图层分配 ``L1``、``L2`` 等连续编号：
    - 已有的标识原样保留，新分配的接在已有的 ``L`` 编号后面，不重复；
    - 补好标识的设置就是批次的第一份设置，也是「上次提交的设置」，画出的图层带着同样的标识；
    - 批次记录：设置栈只有这一份，各图队列为空，下一个编号记在配方里，版本从 0 开始；
    - 柱状图没有图层，设置原样保存。
    """
    session = Session()
    session.load(write_file(tmp_path, 'a.csv', 4), columns_per_sample=4)

    def ids(request):
        assert isinstance(request, CurveRequest)
        return [layer.id for layer in request.layers]

    batch_id = session.plot(CurveRequest(dataset_id=1, by='sample',
                                         layers=(Layer(0, 1), Layer(0, 2, side='right'))))
    batch = session.batches[batch_id]
    assert ids(batch.recipe.request) == ['L1', 'L2']
    assert batch.recipe.requests == (batch.recipe.request,) and batch.recipe.request is session.last_curve
    assert [layer.id for layer in batch.figures.origin.layers] == ['L1', 'L2']  # pyright: ignore[reportAttributeAccessIssue]
    assert (batch.recipe.figure_patches, batch.recipe.next_layer, batch.revision) == ({}, 3, 0)

    kept = session.batches[session.plot(CurveRequest(dataset_id=1, by='sample',
                                                     layers=(Layer(0, 1, id='L5'), Layer(0, 2))))]
    assert ids(kept.recipe.request) == ['L5', 'L6'] and kept.recipe.next_layer == 7

    bars = BarRequest(dataset_id=1, channels=(1, 2), reduce='mean')
    assert session.batches[session.plot(bars)].recipe.request is bars


def test_edit_figure_apply_undo_restore(tmp_path):
    """
    应用、撤销和恢复从批次底稿重画目标图，保留同容器中的其他图。
    这张图的修改队列记在配方里，版本加一，旧图释放，通知一次 ``('batches', 批次号)``。
    失败（版本过期、图的身份对不上、修改不合法、撤销或恢复空队列）：报错，配方、图、版本、通知、图窗都不变。
    """
    from conftest import xy_curves
    from plotlib.errors import PlotlibError
    from plotlib.figure_editor import FigureChanges, FigurePatch, MemberChanges
    from plotlib.plot_spec import FigureRef
    from plotlib_gui.records import FigureEditOutcome

    session = Session()
    session.load(write_file(tmp_path, 'a.csv', 4), columns_per_sample=4)
    batch_id = session.plot(CurveRequest(dataset_id=1, by='sample'))
    batch = session.batches[batch_id]
    heard = []
    session.subscribe(lambda topic, item_id: heard.append((topic, item_id)))
    ref, original = FigureRef('sample', 1), batch.figures[1]
    others = {key: batch.figures[key] for key in (0, 2, 3)}

    first = FigurePatch(figure=FigureChanges(name='样品一'), members=(MemberChanges(sample=1, rows=2),))
    assert session.edit_figure(batch_id, 0, ref, first) == FigureEditOutcome(skipped=(), mismatch=None)
    edited = batch.figures[1]
    assert edited.spec.name == '样品一' and [len(curve.x) for curve in xy_curves(edited)] == [2]
    assert all(batch.figures[key] is drawn for key, drawn in others.items())
    assert (batch.recipe.figure_patches, batch.revision, heard) == ({ref: (first,)}, 1, [('batches', batch_id)])
    assert not plt.fignum_exists(original.fig.number) and plt.fignum_exists(edited.fig.number)

    second = FigurePatch(figure=FigureChanges(legend_title=''))
    session.edit_figure(batch_id, 1, ref, second)
    session.undo_figure(batch_id, 2, ref)
    assert (batch.recipe.figure_patches, batch.figures[1].spec.name, batch.revision) == ({ref: (first,)}, '样品一', 3)
    session.restore_figure(batch_id, 3, ref)
    assert (batch.recipe.figure_patches, batch.figures[1].spec.name, batch.revision) == ({}, 'S1', 4)

    def snapshot():
        return batch.recipe, dict(batch.figures), batch.revision, len(heard), plt.get_fignums()

    failures = [
        (lambda: session.edit_figure(batch_id, 3, ref, first), ValueError),                         # 版本过期
        (lambda: session.edit_figure(batch_id, 4, FigureRef('all', 1), first), KeyError),          # 分图方式不对
        (lambda: session.edit_figure(batch_id, 4, FigureRef('sample', 9), first), KeyError),        # 没有这张图
        (lambda: session.edit_figure(batch_id, 4, ref, FigurePatch(figure=FigureChanges(name=''))), ValueError),
        (lambda: session.undo_figure(batch_id, 4, ref), PlotlibError),                              # 队列是空的
        (lambda: session.restore_figure(batch_id, 4, ref), PlotlibError),
    ]
    for action, error in failures:
        before = snapshot()
        with pytest.raises(error):
            action()
        assert snapshot() == before


def test_edit_figure_recomposes_plotly_pages(tmp_path):
    """
    Plotly 多页：单图修改后按批次的累积开关重新合成「全部页」。整张图层面的修改让累积合成失败时，
    修改照常提交，回传并记下受影响的页和设置，「全部页」保留旧的合成（已过时）；恢复后重新合成、清掉记录。
    只有一张图并加了累积曲线滑块时，换图后滑块自动补装。
    """
    from plotlib.figure_editor import FigureChanges, FigurePatch, MemberChanges
    from plotlib.plot_spec import FigureRef
    from plotlib_gui.records import PageMismatch

    session = Session()
    session.load(write_file(tmp_path, 'a.csv', 4), columns_per_sample=4)
    batch_id = session.plot(CurveRequest(dataset_id=1, backend='plotly', by='sample', accumulate=True))
    batch, ref = session.batches[batch_id], FigureRef('sample', 1)

    session.edit_figure(batch_id, 0, ref, FigurePatch(figure=FigureChanges(name='乙')))
    assert batch.pages is not None and (batch.pages.mode, batch.pages.labels) == ('cumulative', ('S0', '乙', 'S2', 'S3'))
    assert batch.page_mismatch is None
    stale = batch.pages
    outcome = session.edit_figure(batch_id, 1, ref, FigurePatch(figure=FigureChanges(figsize=(5.0, 3.0))))
    assert outcome.mismatch == batch.page_mismatch == PageMismatch(pages=(1,), fields=('figsize',))
    assert batch.pages is stale and batch.figures[1].figsize == (5.0, 3.0)
    with session.redrawn_batch(batch_id) as (_, pages):
        assert pages is None        # 合成不了，不给过时的
    session.restore_figure(batch_id, 2, ref)
    assert batch.page_mismatch is None and batch.pages is not stale and batch.pages.labels[1] == 'S1'
    with session.redrawn_batch(batch_id) as (_, pages):
        assert pages is not None and pages is not batch.pages and pages.labels == batch.pages.labels

    single = session.plot(CurveRequest(dataset_id=1, backend='plotly', accumulate=True))
    session.edit_figure(single, 0, FigureRef('all', 'main'), FigurePatch(members=(MemberChanges(sample=0, rows=2),)))
    assert len(session.batches[single].figures['main'].fig.layout.sliders) == 1


def sample_batch(tmp_path):
    """4 个样品、每个样品一张图（图层 L1）的 Session，返回 (session, 批次号, 每次通知的记录)。"""
    session = Session()
    session.load(write_file(tmp_path, 'a.csv', 4), columns_per_sample=4)
    batch_id = session.plot(CurveRequest(dataset_id=1, by='sample'))
    heard = []
    session.subscribe(lambda topic, item_id: heard.append((topic, item_id)))
    return session, batch_id, heard


def test_batch_edit_commits_without_skips(tmp_path):
    """
    批次编辑在所有单图改动都可重放时直接提交：
    - 新设置压进设置栈，新图层接着分配标识（撤销后也不重用），整批重画，各图的单图修改照常重放；
    - 版本加一、旧图全部释放、通知一次；
    - 撤销去掉最后一份设置，恢复回到第一份设置；单图队列一项不动（两类撤销互相独立）。
    """
    from dataclasses import replace

    from conftest import xy_curves
    from plotlib.figure_editor import FigurePatch, MemberChanges
    from plotlib.plot_spec import FigureRef
    from plotlib_gui.records import BatchProposal

    session, batch_id, heard = sample_batch(tmp_path)
    batch = session.batches[batch_id]
    ref, rows = FigureRef('sample', 1), FigurePatch(members=(MemberChanges(sample=1, rows=2),))
    session.edit_figure(batch_id, 0, ref, rows)
    first = batch.recipe.request
    assert isinstance(first, CurveRequest)
    old_numbers = [drawn.fig.number for drawn in batch.figures.values()]
    heard.clear()

    def ids():
        request = batch.recipe.request
        assert isinstance(request, CurveRequest)
        return [layer.id for layer in request.layers]

    two_layers = replace(first, layers=(*first.layers, Layer(0, 2, side='right')))
    assert session.propose_batch(batch_id, 1, two_layers) == BatchProposal(confirmation=None, issues=(), mismatch=None)
    assert (len(batch.recipe.requests), ids(), batch.recipe.next_layer, batch.revision) == (2, ['L1', 'L2'], 3, 2)
    assert batch.recipe.figure_patches == {ref: (rows,)}
    assert [len(curve.x) for curve in xy_curves(batch.figures[1])] == [2, 2]       # 单图修改照常重放到两层上
    assert not any(plt.fignum_exists(number) for number in old_numbers) and heard == [('batches', batch_id)]

    assert session.propose_batch_undo(batch_id, 2).confirmation is None
    assert (len(batch.recipe.requests), ids(), batch.revision) == (1, ['L1'], 3)
    assert [len(curve.x) for curve in xy_curves(batch.figures[1])] == [2]
    session.propose_batch(batch_id, 3, two_layers)
    assert ids() == ['L1', 'L3']                                                  # L2 不重用
    session.propose_batch(batch_id, 4, replace(first, legend_title='T'))
    assert session.propose_batch_restore(batch_id, 5).confirmation is None
    assert (batch.recipe.requests, batch.recipe.figure_patches, batch.revision) == ((first,), {ref: (rows,)}, 6)


def test_batch_edit_confirms_skips_with_the_same_candidate(tmp_path):
    """
    批次编辑让单图修改被跳过时先不提交：返回确认标识和跳过清单（按图的身份，整张图消失记 ``figure_missing``），
    批次、图、版本、通知都不变，候选只在 Session 里。确认时换上同一个候选；取消、候选过期都释放候选的图。
    之后撤销批次修改让目标回来，被跳过的单图修改照常生效。
    """
    from dataclasses import replace

    from plotlib.figure_editor import CurveChanges, FigureChanges, FigurePatch
    from plotlib.plot_spec import FigureRef
    from plotlib_gui.records import EditIssue

    session, batch_id, heard = sample_batch(tmp_path)
    batch = session.batches[batch_id]
    one, two = FigureRef('sample', 1), FigureRef('sample', 2)
    session.edit_figure(batch_id, 0, one, FigurePatch(figure=FigureChanges(name='样品一')))
    session.edit_figure(batch_id, 1, two, FigurePatch(curves=(CurveChanges(sample=2, layer='L1', label='乙'),)))
    first = batch.recipe.request
    assert isinstance(first, CurveRequest)
    heard.clear()

    def snapshot():
        return batch.recipe, dict(batch.figures), batch.revision, len(heard)

    before, figures_before = snapshot(), plt.get_fignums()
    proposal = session.propose_batch(batch_id, 2, replace(first, by='all'))
    assert proposal.confirmation is not None and proposal.issues == (
        EditIssue(ref=one, target=('figure',), fields=(), reason='figure_missing'),
        EditIssue(ref=two, target=('figure',), fields=(), reason='figure_missing'))
    assert snapshot() == before and len(plt.get_fignums()) > len(figures_before)
    session.cancel_batch(proposal.confirmation)
    assert plt.get_fignums() == figures_before
    with pytest.raises(KeyError):
        session.commit_batch(proposal.confirmation)                                 # 取消后不能再确认

    proposal = session.propose_batch(batch_id, 2, replace(first, layers=(Layer(0, 2),)))   # 删掉 L1、新建 L2
    assert proposal.issues == (EditIssue(ref=two, target=('curve', 2, 'L1'), fields=('label',), reason='layer_missing',
                                         index=0),)
    assert proposal.confirmation is not None
    candidate = session.candidate_figures(proposal.confirmation)
    session.commit_batch(proposal.confirmation)
    assert all(batch.figures[key] is drawn for key, drawn in candidate.items())   # 换上的就是候选
    assert (len(batch.recipe.requests), batch.revision, heard) == (2, 3, [('batches', batch_id)])
    assert set(batch.recipe.figure_patches) == {one, two}                         # 单图队列一项不动

    assert session.propose_batch_undo(batch_id, 3).confirmation is None           # L1 回来了，不再跳过
    assert [curve.label for curve in batch.figures[2].spec.curves] == ['乙'] and batch.figures[1].spec.name == '样品一'

    proposal = session.propose_batch(batch_id, 4, replace(first, by='all'))
    session.edit_figure(batch_id, 4, one, FigurePatch(figure=FigureChanges(name='另一个')))   # 批次在确认前又改了
    fignums = plt.get_fignums()
    assert proposal.confirmation is not None
    with pytest.raises(ValueError):
        session.commit_batch(proposal.confirmation)
    assert len(plt.get_fignums()) < len(fignums) and batch.revision == 5           # 过期的候选已释放，批次不变


def test_batch_edit_rejects_changes_it_cannot_make(tmp_path):
    """
    批次编辑不能换数据集、后端或图的种类；设置不合法（库报错）、版本过期、没有可撤销的设置时报错。
    失败时批次、版本、通知不变，也不留候选的图。
    """
    from dataclasses import replace

    session, batch_id, heard = sample_batch(tmp_path)
    session.load(write_file(tmp_path, 'b.csv', 4), columns_per_sample=4)
    batch = session.batches[batch_id]
    first = batch.recipe.request
    heard.clear()
    failures = [
        lambda: session.propose_batch(batch_id, 0, replace(first, dataset_id=2)),
        lambda: session.propose_batch(batch_id, 0, replace(first, backend='plotly')),
        lambda: session.propose_batch(batch_id, 0, BarRequest(dataset_id=1, reduce='mean')),
        lambda: session.propose_batch(batch_id, 0, replace(first, by='group')),        # 没用分组的批次不能改成按分组
        lambda: session.propose_batch(batch_id, 1, replace(first, legend_title='T')),  # 版本过期
        lambda: session.propose_batch_undo(batch_id, 0),                               # 只有一份设置
        lambda: session.propose_batch_restore(batch_id, 0),
    ]
    for action in failures:
        before = (batch.recipe, dict(batch.figures), batch.revision, len(heard), plt.get_fignums())
        with pytest.raises(ValueError):
            action()
        assert (batch.recipe, dict(batch.figures), batch.revision, len(heard), plt.get_fignums()) == before


def test_derive_dataset_reorders_and_renumbers(tmp_path):
    """重排登记成派生数据集：按给定顺序取整个样品、重新编号 0、1……，数据和单位跟着样品走，
    列的来源指回父数据集，没有分组方案；只通知一次。出错时报错、Session 不变、不通知、不占编号。"""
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
    assert entry.schemes == {}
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
    """重排时一并编组：分组存成派生数据集的第一套方案「分组方案 1」（名字可由调用方给）；分组按父数据集的样品号写，
    Session 按位置换成新编号，组序、组内顺序和样式不变；空分组不建方案。
    分组不合法时整个动作失败，不留没有分组的派生数据集，也不改调用方的字典。"""
    session = Session()
    heard = []
    session.subscribe(lambda topic, item_id: heard.append((topic, item_id)))
    session.load(write_file(tmp_path, 'a.csv', 4), columns_per_sample=4)
    heard.clear()

    groups = {'1st': {'num': [0, 3], 'linestyle': 'dash'}, '2nd': {'num': [1]}}
    assert session.derive_dataset(1, [3, 1, 0], groups=groups) == 2          # 新编号：3→0、1→1、0→2
    assert list(session.entry(2).schemes) == ['分组方案 1']
    derived = session.entry(2).schemes['分组方案 1']
    assert derived.names == ['1st', '2nd']
    assert derived.sample_ids('1st') == [2, 0]
    assert derived.sample_ids('2nd') == [1]
    assert derived.options('1st') == {'linestyle': 'dash'}
    assert groups == {'1st': {'num': [0, 3], 'linestyle': 'dash'}, '2nd': {'num': [1]}}   # 调用方的字典没变
    assert heard == [('datasets', 2), ('groups', 2)]

    heard.clear()
    assert session.derive_dataset(1, [0], groups={}) == 3                   # 空分组：和不传一样
    assert session.entry(3).schemes == {} and heard == [('datasets', 3)]
    dataset_id = session.derive_dataset(1, [0], groups={'A': {'num': 0}}, scheme_name=lambda n: f'Grouping scheme {n}')
    assert list(session.entry(dataset_id).schemes) == ['Grouping scheme 1']

    # Group 认的其他 num 写法也按父样品号换算（3→0、1→1、0→2）
    other_forms = [(3, [0]), (np.int64(0), [2]), (range(2), [2, 1]), (np.array([1, 3]), [1, 0]), ((3, 0), [0, 2])]
    for num, expected in other_forms:
        dataset_id = session.derive_dataset(1, [3, 1, 0], groups={'A': {'num': num}})
        assert session.entry(dataset_id).schemes['分组方案 1'].sample_ids('A') == expected, num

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


def positions(dataset, samples, channels):
    """按样品、再按通道的顺序，取这些列在数据集里的位置。"""
    return tuple(dataset.column_positions[(sample, channel)] for sample in samples for channel in channels)


def test_compute_dataset_registers_a_child_like_the_library(tmp_path):
    """登记的计算和公式都登记成子数据集：数据和直接调用库完全相同，来源记着这份设置，每次先后通知数据集和分组。
    样品号不变，父数据集的分组方案复制一份，去掉没参与的样品，空了的组和方案不留。
    样品不写就是全部，写了按写的顺序；登记的计算只用选的通道，公式能用所选样品的全部通道；
    单式公式的套用通道、分行公式的行、输出和套用通道原样交给库。"""
    session = Session()
    heard = []
    session.subscribe(lambda topic, item_id: heard.append((topic, item_id)))
    session.load(write_file(tmp_path, 'a.csv', 4), columns_per_sample=4)
    session.add_scheme(1, config={'G': {'num': [0, 1], 'color': 'red'}, 'H': {'num': [3]}})
    session.add_scheme(1, config={'K': {'num': [3]}})
    parent = session.entry(1).dataset
    heard.clear()
    every = (0, 1, 2, 3)
    cases = [   # (设置, 直接调用库)
        (ComputeRequest(1, (2, 0), OperationStep('normalize', channels=(1, 2))),
         lambda: run_operation(Selection(parent, positions(parent, (2, 0), (1, 2))), 'normalize')),
        (ComputeRequest(1, None, OperationStep('derivative', channels=(1,), x=0)),
         lambda: run_operation(Selection(parent, positions(parent, every, (1,))), 'derivative', x=0)),
        (ComputeRequest(1, None, OperationStep('derivative', channels=(0, 1), x='index')),        # 按行序号
         lambda: run_operation(Selection(parent, positions(parent, every, (0, 1))), 'derivative', x='index')),
        (ComputeRequest(1, (1,), OperationStep('smooth', channels=(2,), params=(('window', 3),)), title='I 平滑'),
         lambda: run_operation(Selection(parent, positions(parent, (1,), (2,))), 'smooth', window=3, units='I 平滑')),
        (ComputeRequest(1, None, OperationStep('reduce', channels=(1, 2), params=(('how', 'max'),))),
         lambda: run_operation(Selection(parent, positions(parent, every, (1, 2))), 'reduce', how='max')),
        (ComputeRequest(1, (3, 1), FormulaStep('c1 / max(c1)')),
         lambda: run_formula(Selection(parent, positions(parent, (3, 1), (0, 1, 2))), 'c1 / max(c1)')),
        (ComputeRequest(1, None, FormulaStep('y - first(y)', each=(2, 1))),
         lambda: run_formula(Selection(parent, positions(parent, every, (0, 1, 2))), 'y - first(y)', each=[2, 1])),
        (ComputeRequest(1, (1,), FormulaRowsStep((('base', 'first(c1)'), ('d', 'c1 - base')), ('d', 'base'))),
         lambda: run_formula(Selection(parent, positions(parent, (1,), (0, 1, 2))),
                             [('base', 'first(c1)'), ('d', 'c1 - base')], outputs=['d', 'base'])),
        (ComputeRequest(1, None, FormulaRowsStep((('d', 'y - first(y)'),), ('d',), each=(1, 2))),
         lambda: run_formula(Selection(parent, positions(parent, every, (0, 1, 2))), [('d', 'y - first(y)')],
                             outputs=['d'], each=[1, 2])),
    ]
    second = '分组方案 2'
    kept_groups = {None: {S1: {'G': [0, 1], 'H': [3]}, second: {'K': [3]}}, (2, 0): {S1: {'G': [0]}},
                   (1,): {S1: {'G': [1]}}, (3, 1): {S1: {'G': [1], 'H': [3]}, second: {'K': [3]}}}
    for number, (request, library) in enumerate(cases, start=2):
        assert session.compute_dataset(request) == number
        entry, expected = session.entry(number), library()
        assert heard == [(topic, n) for n in range(2, number + 1) for topic in ('datasets', 'groups')]
        assert entry.source == DerivedSource(parent_id=1, description='计算', compute=request)
        assert entry.name == 'a.csv（计算）'
        kept = {scheme: {name: groups.sample_ids(name) for name in groups} for scheme, groups in entry.schemes.items()}
        assert kept == kept_groups[request.samples]
        assert entry.schemes[S1].color('G') == 'red' and entry.schemes[S1].dataset is entry.dataset
        np.testing.assert_array_equal(entry.dataset.data, expected.data)
        for field in ('sample_idx', 'channel_idx', 'units', 'names', 'father_idx'):
            assert getattr(entry.dataset, field) == getattr(expected, field), (request.step, field)
    # 手算核对一处：样品 2 的 V = 3t = 0, 3, 6, 9, 12，归一化后除以 12，排在最前面
    first = session.entry(2).dataset
    assert first.sample_idx[0] == 2
    np.testing.assert_allclose(first.data[:, first.column_positions[(2, 3)]], [0, 0.25, 0.5, 0.75, 1])
    # 名字和说明由接线层传入
    named_id = len(cases) + 2
    assert session.compute_dataset(cases[0][0], name='归一化', description='计算：归一化') == named_id
    named = session.entry(named_id)
    assert isinstance(named.source, DerivedSource)
    assert (named.name, named.source.description) == ('归一化', '计算：归一化')
    assert sorted(set(parent.sample_idx)) == [0, 1, 2, 3] and session.entry(1).schemes     # 父数据集不变


def test_compute_range_and_x_check(tmp_path):
    """限定范围：行序号、X 先裁行再算，结果等于对裁好的数据直接算，保留原通道的结果也是裁过的，样品号和分组照旧；
    Y 把范围外的值当缺测，一个点都没有的（样品, 通道）在试算里列出。范围里没有数据的样品报错，只看参与计算的样品。
    X 核对按设置传给库；分组窗口的公式只算编了组的样品。来源记下这些设置，悬停能看到。"""
    session = Session()
    session.load(write_file(tmp_path, 'a.csv', 3), columns_per_sample=4)
    parent = session.entry(1).dataset
    session.add_scheme(1, config={'A': {'num': [1, 0]}}, scheme_name=lambda n: '方案')
    against, mean = ('reference', (('reference', 0), ('how', 'diff'))), ('summary', (('stats', ('mean',)),))
    t = parent.data[:, 0]
    spans: list = [(ValueRange('index', 1, 3), (1, 3), 'index'), (ValueRange('x', t[2], None), (t[2], None), 0)]
    for span, bounds, x in spans:
        request = ComputeRequest(1, None, CombineStep((1, 2), among=against), x=0, range=span, x_tolerance=0)
        entry = session.entry(session.compute_dataset(request))
        expected = combine(crop_rows(parent, bounds, x=x), [1, 2], x=0, among=(against[0], dict(against[1])))
        np.testing.assert_array_equal(entry.dataset.data, expected.data)
        assert entry.dataset.sample_idx == expected.sample_idx and entry.dataset.father_idx == expected.father_idx
        assert list(entry.schemes) == ['方案'] and entry.dataset.data.shape[0] < parent.data.shape[0]
        assert isinstance(entry.source, DerivedSource) and entry.source.compute == request
        assert session.preview_compute(request).sample_rows == tuple((s, entry.dataset.data.shape[0]) for s in range(3))

    top = [parent.data[:, parent.column_positions[(s, 1)]].max() for s in range(3)]
    limit = (top[1] + top[2]) / 2                               # 只有样品 2 的通道 1 够得到
    masked = ComputeRequest(1, None, CombineStep((1,), 'max', among=mean), range=ValueRange('y', limit, None))
    preview = session.preview_compute(masked)
    assert preview.dataset.data.tolist() == [[top[2]]] and preview.outside == ((0, 1), (1, 1))
    grouped = replace(masked, step=CombineStep((1,), 'max', within=mean), group_scheme='方案')
    assert session.preview_compute(grouped).outside == ((0, 1), (1, 1))

    # 样品 2 的 X 整体错开：核对时报错，不核对或误差够大时能算；裁空的样品报错，没编组的不算
    moved = parent.sample_idx.index(2)
    parent.data[:, moved] += 100
    average = ComputeRequest(1, None, CombineStep((1,), among=mean), x=0)
    for tolerance, fits in ((0, False), (100, True), (None, True)):
        request = replace(average, x_tolerance=tolerance)
        if fits:
            session.check_compute(request)
            session.preview_compute(request)
        else:
            for call in (session.check_compute, session.preview_compute):
                with raises_key(PlotlibValueError, 'formula.x_mismatch'):
                    call(request)
    early = replace(average, range=ValueRange('x', None, 50))
    with pytest.raises(DesktopValueError) as caught:
        session.preview_compute(early)
    assert (caught.value.key, caught.value.values) == ('error.session.range_empty', {'samples': '2'})
    session.check_compute(replace(early, step=CombineStep((1,), within=mean), group_scheme='方案'))
    rows = FormulaRowsStep((('m', 'max(c1)'),), ('m',))
    formula = replace(early, step=rows, scope='group', group_scheme='方案')
    result = session.preview_compute(formula)
    assert sorted(set(result.dataset.sample_idx)) == [0, 1] and result.omitted == (2,)
    for wrong, key in ((replace(formula, scope='among', step=FormulaStep('max(g.s0.c1)')), 'error.formula.scope_among'),
                       (replace(early, x=None), 'error.session.range_x_required'),
                       (replace(early, x=None, step=rows), 'error.session.range_x_required'),
                       (replace(formula, range=ValueRange('y', 0, 1)), 'error.session.range_y_formula')):
        with pytest.raises(ValueError) as caught:
            session.preview_compute(wrong)
        assert caught.value.key == key, wrong                   # type: ignore[attr-defined]


def test_member_functions_follow_window_scope(tmp_path):
    """遍历和成员次序函数：计算数据都不能用，样品间不能按组；分组窗口在本组里排，样品间按所选样品排。"""
    session = Session()
    session.load(write_file(tmp_path, 'a.csv', 4), columns_per_sample=4)
    session.add_scheme(1, config={'A': {'num': [2, 0]}, 'B': {'num': [1, 3]}}, scheme_name=lambda n: '方案')
    parent = session.entry(1).dataset
    top = {s: parent.data[:, parent.column_positions[(s, 1)]].max() for s in range(4)}

    def steps(request: ComputeRequest) -> dict[int, float]:
        output = session.preview_compute(request).dataset
        return {s: output.data[0, output.column_positions[(s, 3)]] for s in range(4)}

    rows = FormulaRowsStep((('p', 'max(c1)'), ('d', 'p - previous(p)')), ('d',))
    grouped = ComputeRequest(1, None, rows, scope='group', group_scheme='方案')
    np.testing.assert_allclose(list(steps(grouped).values()), [top[0] - top[2], np.nan, np.nan, top[3] - top[1]])
    np.testing.assert_allclose(list(steps(replace(grouped, scope=None)).values()), list(steps(grouped).values()))
    among = ComputeRequest(1, None, rows, scope='among')
    want = [np.nan, top[1] - top[0], top[2] - top[1], top[3] - top[2]]
    np.testing.assert_allclose(list(steps(among).values()), want)
    method = ComputeRequest(1, None, CombineStep((1,), 'max', among=('previous', (('how', 'diff'),))))
    np.testing.assert_allclose(list(steps(method).values()), want)
    session.preview_compute(replace(grouped, step=FormulaStep('c1 - per_group(mean(c1))'), x=0))
    mixed = replace(grouped, scope=None, step=FormulaRowsStep(     # 不限制：样品号、组和三种层一起用，别的窗口都不收
        (('p', 'max(c1) - max(s0.c1)', 'sample'), ('d', 'p - g.s0.p', 'sample'), ('w', 'max(p)', 'group'), ('t', 'max(w)', 'all')),
        ('d', 't')))
    output = session.preview_compute(mixed).dataset
    first = {0: 2, 1: 1, 2: 2, 3: 1}
    for s in range(4):
        np.testing.assert_allclose(output.data[0, output.column_positions[(s, 3)]], top[s] - top[first[s]])
        np.testing.assert_allclose(output.data[0, output.column_positions[(s, 4)]], max(top.values()) - top[0])
    for scope in ('sample', 'among', 'group'):
        with pytest.raises(FormulaScopeError):
            session.check_compute(replace(mixed, scope=scope))
    for request, key, marked in (
            (replace(among, scope='sample'), 'error.formula.scope_sample', (2, 4, 15)),
            (replace(among, scope='sample', step=FormulaStep('per_sample(max(c1))')), 'error.formula.scope_sample', (None, 0, 19)),
            (replace(among, step=FormulaStep('1 + per_group(mean(c1))')), 'error.formula.scope_among', (None, 4, 23))):
        with pytest.raises(FormulaScopeError) as caught:
            session.check_compute(request)
        error = caught.value
        assert (error.key, (error.row, error.start, error.end)) == (key, marked)


def test_compute_together_uses_group_snapshot(tmp_path):
    """分层公式和成套方法：数据和直接调用库相同；来源存着分组快照，方案改成员、删除后按它重算仍得到原结果；
    每组、全部一个样品的结果没有分组方案，每个样品的结果带上方案。"""
    session = Session()
    session.load(write_file(tmp_path, 'a.csv', 5), columns_per_sample=4)
    config = {'A': {'num': [1, 0]}, 'B': {'num': [2, 3]}}
    session.add_scheme(1, config=config, scheme_name=lambda n: '方案')
    parent = session.entry(1).dataset
    groups = Group(parent, config)
    pair = ('pair', (('compare', 1), ('reference', 0), ('how', 'diff')))
    against = ('reference', (('reference', 0), ('how', 'ratio')))
    stats = ('summary', (('stats', ('max', 'min')),))
    lib_pair, lib_against, lib_stats = ((name, dict(params)) for name, params in (pair, against, stats))
    rows: tuple[FormulaRow, ...] = (('p', 'max(y)'), ('d', 'g.s1.p - g.s0.p', 'group'), ('top', 'max(d)', 'all'))
    chosen = select(parent, 'samples', [4, 1, 0])
    typical = CombineStep((1, 2), 'max', within=pair, between=stats, keep=('within',))
    average = FormulaRowsStep((('avg', 'mean(c1)', 'group'),), ('avg',))
    cases = [   # (设置, 直接调用库, 结果是哪一层)
        (ComputeRequest(1, None, typical, group_scheme='方案'),
         lambda: combine(parent, [1, 2], 'max', within=lib_pair, between=lib_stats, keep=['within'], groups=groups),
         'group'),
        (ComputeRequest(1, None, CombineStep((1,), within=against), x=0, group_scheme='方案'),
         lambda: combine(parent, 1, x=0, within=lib_against, groups=groups), 'sample'),
        (ComputeRequest(1, (4, 1, 0), CombineStep((2,), 'mean', among=stats), group_scheme='用不到'),
         lambda: combine(chosen, 2, 'mean', among=lib_stats, all_name='全部'), 'all'),
        (ComputeRequest(1, None, FormulaRowsStep(rows, ('d', 'top'), each=(1, 2)), group_scheme='方案'),
         lambda: run_formula(parent, rows, outputs=['d', 'top'], each=[1, 2], groups=groups), 'group'),
        (ComputeRequest(1, (0, 1), FormulaStep('c1 - s0.c1'), x='index'),
         lambda: run_formula(select(parent, 'samples', [0, 1]), 'c1 - s0.c1', x='index'), 'sample'),
        (ComputeRequest(1, None, average, x=0, group_scheme='方案'),
         lambda: run_formula(parent, average.rows, groups=groups, x=0), 'group'),
    ]
    stored = []
    for request, library, layer in cases:
        preview = session.preview_compute(request)
        entry, expected = session.entry(session.compute_dataset(request)), library()
        for result in (preview.dataset, entry.dataset):
            np.testing.assert_array_equal(result.data, expected.data)
            for field in ('sample_idx', 'channel_idx', 'units', 'names', 'father_idx'):
                assert getattr(result, field) == getattr(expected, field), (request.step, field)
        assert preview.layer == layer and list(entry.schemes) == (['方案'] if layer == 'sample' else [])
        assert isinstance(entry.source, DerivedSource) and entry.source.compute is not None
        uses = request.group_scheme == '方案'
        assert entry.source.compute == replace(request, group_scheme='方案' if uses else None,
                                               groups=(('A', (1, 0)), ('B', (2, 3))) if uses else ())
        stored.append((entry.source.compute, entry.dataset.data))
    assert session.preview_compute(cases[0][0]).omitted == (4,)                         # 没编组的样品不参与
    assert session.preview_compute(cases[2][0]).omitted == ()
    # 标题只改结果列，曲线结果的 X 列照旧；全是空值也算结果的行
    titled = session.preview_compute(replace(cases[5][0], title='平均 (V)'))
    assert titled.dataset.units == ['t(s)', '平均 (V)'] * 2 and titled.sample_rows == ((0, 5), (1, 5))
    for text, x, lines in (('mean(c1) * nan', 0, 5), ('nan', None, 1)):
        empty = session.preview_compute(ComputeRequest(1, None, FormulaRowsStep((('v', text, 'all'),), ('v',)), x=x))
        assert (empty.sample_rows, empty.nonfinite) == (((0, lines),), ((0, lines),))

    changed = {'A': {'num': [4]}}
    session.replace_groups(1, changed, base=session.entry(1).schemes['方案'].to_config(), scheme='方案')
    for request, data in stored:                                                         # 重算用存下的快照
        np.testing.assert_array_equal(session.preview_compute(request).dataset.data, data)
    session.delete_schemes(1, ['方案'])
    before = list(session.datasets)

    def step(*args, **settings):
        return ComputeRequest(1, None, CombineStep(*args, **settings))
    required = 'error.session.compute_scheme_required'
    for request, error, key in [
            (cases[0][0], KeyError, 'error.session.scheme_missing'),
            (replace(cases[0][0], group_scheme=None), ValueError, required),
            (replace(cases[3][0], group_scheme=None), ValueError, required),
            (step((), 'max', among=stats), ValueError, 'error.session.compute_channels_empty'),
            (step((9,), 'max', among=stats), ValueError, 'error.session.channels_missing'),
            (step((1,), among=stats), ValueError, 'combine.x_needed'),
            (step((1,), 'max'), ValueError, 'combine.steps_missing')]:
        for action in (session.preview_compute, session.compute_dataset):
            with pytest.raises(error) as caught:
                action(request)
            assert getattr(caught.value, 'key', None) == key and list(session.datasets) == before


def adopt(session, dataset):
    """直接把数据集登记成条目。读文件做不出各样品通道数不同、或某个通道整列为空的数据集，只在测试里这样做。"""
    dataset_id = session._next_dataset_id
    session.datasets[dataset_id] = DatasetEntry(dataset_id, 'r', dataset, {}, FileSource('r.csv', 0))
    session._next_dataset_id += 1
    return dataset_id


def uneven_dataset(second_channel):
    """样品 0（A）有通道 0、1，通道 1 是 *second_channel*；样品 1（B）有通道 0、1、2。各 2 行。"""
    dataset = DataSet()
    dataset.expandata(DataSet().form_array(np.column_stack([[1.0, 2.0], second_channel]), ['A'] * 2,
                                           ['t', 'V'], 0, repeat_times=2))
    dataset.expandata(DataSet().form_array(np.array([[1.0, 5.0, 7.0], [2.0, 6.0, 8.0]]), ['B'] * 3,
                                           ['t', 'V', 'I'], 1, repeat_times=3))
    return dataset


def shifted_dataset():
    """样品 0（A）的 x 是 0～3、样品 1（B）的 x 是 1～4，各 4 行；通道 1 是 100 倍的 x。"""
    dataset = DataSet()
    for sample, (name, start) in enumerate((('A', 0.0), ('B', 1.0))):
        x = start + np.arange(4.0)
        dataset.expandata(DataSet().form_array(np.column_stack([x, 100 * x]), [name] * 2, ['t', 'V'], sample,
                                               repeat_times=2))
    return dataset


def test_preview_compute_matches_commit_without_touching_session(tmp_path):
    """预览用完整输入算，结果和提交后登记的相同；不登记、不通知、不占编号。
    还给出新增的列（按结果里的位置，追加方式按各样品自己的原通道认）、每个样品的结果行数，
    和结果不是有限值的行数（只列有这种行的样品；提取结果整行是 NaN 也算，不当成拼接补的空行）。
    重采样各样品共用一个网格，行数都是网格点数，范围外的 NaN 是结果的一部分。"""
    session = Session()
    heard = []
    session.load(write_file(tmp_path, 'a.csv', 3), columns_per_sample=4)
    uneven = adopt(session, uneven_dataset([3.0, 4.0]))
    empty = adopt(session, uneven_dataset([np.nan, np.nan]))
    shifted = adopt(session, shifted_dataset())
    session.subscribe(lambda topic, item_id: heard.append((topic, item_id)))
    cases = [   # (设置, 新增列的通道号, 各样品行数, 非有限值的行数)
        (ComputeRequest(1, None, FormulaStep('1 / c0 + c1')), [3, 3, 3],
         ((0, 5), (1, 5), (2, 5)), ((0, 1), (1, 1), (2, 1))),                        # t = 0 那行得 inf
        (ComputeRequest(1, (2, 0), FormulaStep('c1')), [3, 3], ((2, 5), (0, 5)), ()),
        (ComputeRequest(1, None, FormulaRowsStep((('a', 'c1'), ('b', '2 * a')), ('a', 'b'))), [3, 4] * 3,   # 两个输出
         ((0, 5), (1, 5), (2, 5)), ()),
        (ComputeRequest(1, None, OperationStep('reduce', channels=(1, 2))), [0, 1] * 3,    # 提取：结果全是新的
         ((0, 1), (1, 1), (2, 1)), ()),
        # 只选样品 A：新列是 A 的通道 2，和没选的样品 B 的原通道 2 同号，也要认出来
        (ComputeRequest(uneven, (0,), FormulaStep('1 / (c1 - c1)'), title='X'), [2], ((0, 2),), ((0, 2),)),
        # A 的通道 1 整列为空：汇总得一行 NaN，这一行是结果
        (ComputeRequest(empty, (0,), OperationStep('reduce', channels=(1,))), [0], ((0, 1),), ((0, 1),)),
        # 共用网格 0～4、间隔 0.5：A 在 3.5、4 处，B 在 0、0.5 处超出自己的 x 范围
        (ComputeRequest(shifted, None, OperationStep('resample', channels=(1,), x=0, params=(('step', 0.5),))),
         [0, 1] * 2, ((0, 9), (1, 9)), ((0, 2), (1, 2))),
        # 裁到 2～4：A 剩 2、3 两行，B 剩 2、3、4 三行，A 末尾那行是拼接补的
        (ComputeRequest(shifted, None, OperationStep('slice_x', channels=(1,), x=0, params=(('span', (2.0, 4.0)),))),
         [0, 1] * 2, ((0, 2), (1, 3)), ()),
    ]
    for request, channels, rows, nonfinite in cases:
        preview = session.preview_compute(request)
        result = preview.dataset
        assert [result.channel_idx[i] for i in preview.new_columns] == channels, request.step
        assert (preview.sample_rows, preview.nonfinite) == (rows, nonfinite), request.step
        if request.title is not None:
            assert {result.units[i] for i in preview.new_columns} == {request.title}
        assert (heard, sorted(session.datasets)) == ([], [1, uneven, empty, shifted])
        committed = session.compute_dataset(request)
        np.testing.assert_array_equal(result.data, session.entry(committed).dataset.data)
        session.delete_dataset(committed)
        heard.clear()


def test_compute_failures_leave_session_unchanged(tmp_path):
    """写错的设置在试算和提交时都报错：样品、通道由 Session 检查，计算名、参数、x、公式由库检查。
    Session 不变、不通知，失败也不占编号。"""
    session = Session()
    heard = []
    session.load(write_file(tmp_path, 'a.csv', 4), columns_per_sample=4)
    session.subscribe(lambda topic, item_id: heard.append((topic, item_id)))
    formula, normalize = FormulaStep('c1'), OperationStep('normalize', channels=(1,))
    failures = [   # (设置, 错误类型)
        (ComputeRequest(9, None, formula), KeyError),                                  # 没有这个数据集
        (ComputeRequest(1, (), formula), ValueError),                                  # 一个样品都没选
        (ComputeRequest(1, (0, 0), formula), ValueError),                              # 样品重复
        (ComputeRequest(1, (7,), formula), ValueError),                                # 没有这个样品
        (ComputeRequest(1, (True,), formula), TypeError),                              # bool 不算样品号
        (ComputeRequest(1, None, OperationStep('normalize', channels=())), ValueError),     # 没选通道
        (ComputeRequest(1, None, OperationStep('normalize', channels=(5,))), ValueError),   # 没有这个通道
        (ComputeRequest(1, None, OperationStep('normalize', channels=(1.0,))), TypeError),  # type: ignore[arg-type]  # 通道号不是整数
        (ComputeRequest(1, None, OperationStep('nope', channels=(1,))), ValueError),        # 库：没有这个计算
        (ComputeRequest(1, None, OperationStep('derivative', channels=(1,))), ValueError),  # 库：缺 x
        (ComputeRequest(1, None, OperationStep('smooth', channels=(1,), params=(('size', 3),))), TypeError),
        (ComputeRequest(1, None, FormulaStep('c1 +')), ValueError),                     # 库：公式语法
        (ComputeRequest(1, None, FormulaStep('c9')), KeyError),                         # 库：公式用到没有的通道
        (ComputeRequest(1, None, FormulaStep('y')), ValueError),                        # 库：用了 y 没给套用通道
        (ComputeRequest(1, None, FormulaStep('y', each=(9,))), KeyError),               # 库：套用的通道没有
        (ComputeRequest(1, None, FormulaRowsStep((('a', 'c1'),), ('b',))), ValueError),   # 库：输出没定义
    ]
    for request, error in failures:
        for action in (session.preview_compute, session.compute_dataset):
            with pytest.raises(error):
                action(request)
            assert (list(session.datasets), heard) == ([1], []), (request, action.__name__)
    assert session.compute_dataset(ComputeRequest(1, None, normalize)) == 2          # 失败没有占用编号


def onset_dataset():
    """三个样品，通道 0 是 x（秒）、通道 1 是 0.6 s 起的阶跃加噪声、通道 2 是同一阶跃的两倍：
    样品 0 等距；样品 1 的 x 等距、y 中间缺 10 个点（剩下的点不等距）；样品 2 的 x 本身不等距。"""
    rng = np.random.default_rng(0)
    even = np.linspace(0, 2, 401)
    uneven = np.sort(np.concatenate([[0.0, 2.0], rng.uniform(0, 2, 399)]))
    dataset = DataSet()
    for sample, x in enumerate((even, even, uneven)):
        y = (x >= 0.6) + 0.02 * rng.standard_normal(x.size)
        if sample == 1:
            y[100:110] = np.nan
        dataset.expandata(DataSet().form_array(np.column_stack([x, y, 2 * y]), [f'S{sample}'] * 3,
                                               ['t (s)', 'V', 'W'], sample, repeat_times=3))
    return dataset


def test_preview_onset_matches_batch_without_touching_session():
    """对照相同样品和通道的诊断与批量起点，核对缺测或不等距坐标触发的插值标记。

    按零基序号计算时，通道 0 仍可作为 Y。所有试算均应保留原有数据目录和通知状态。
    """
    session = Session()
    heard = []
    dataset_id = adopt(session, onset_dataset())
    session.subscribe(lambda topic, item_id: heard.append((topic, item_id)))
    params = (('algorithm', 'threshold'),)
    batch = session.preview_compute(ComputeRequest(dataset_id, None, OperationStep('onset', (1, 2), x=0, params=params)))
    for sample, resampled in ((0, False), (1, True), (2, True)):
        for channel in (1, 2):
            preview = session.preview_onset(
                ComputeRequest(dataset_id, (sample,), OperationStep('onset', (channel,), x=0, params=params)))
            # 提取结果的通道从 0 重新编号，每个输入通道依次给出行号、x、y：源通道 1、2 的 x → 结果通道 1、4
            expected = batch.dataset.data[0, batch.dataset.column_positions[(sample, 3 * (channel - 1) + 1)]]
            assert preview.details.onset == expected and abs(expected - 0.6) <= 0.02, (sample, channel)
            assert preview.details.algorithm == 'threshold'
            assert preview.resampled is resampled, (sample, channel)
    by_row = (('algorithm', 'threshold'),)                    # 按行序号：通道 0 也能当计算通道
    rows = session.preview_compute(ComputeRequest(dataset_id, (0,), OperationStep('onset', (0, 1), x='index',
                                                                                 params=by_row)))
    preview = session.preview_onset(ComputeRequest(dataset_id, (0,), OperationStep('onset', (1,), x='index',
                                                                                    params=by_row)))
    assert preview.details.onset == rows.dataset.data[0, rows.dataset.column_positions[(0, 4)]]
    assert abs(preview.details.onset - 120) <= 4 and preview.resampled is False     # 0.6 s × 200 点/s
    assert session.preview_onset(ComputeRequest(dataset_id, (0,), OperationStep('onset', (0,), x='index'))) is not None
    assert (heard, sorted(session.datasets)) == ([], [dataset_id])


def test_preview_compute_marks_resampled_inputs():
    """计算预览列出提交时会插值到等距网格的（样品, 源通道）：只有需要等距的计算（滤波、起始点、snip、arpls 基线），
    x 不等距或 y 中间缺测都算，按行序号时只看缺测；其他计算和公式为空；预览不改 Session。"""
    session = Session()
    dataset_id = adopt(session, onset_dataset())

    def resampled(step, samples=None):
        return session.preview_compute(ComputeRequest(dataset_id, samples, step)).resampled

    every = ((1, 1), (1, 2), (2, 1), (2, 2))
    assert resampled(OperationStep('filter', (1, 2), x=0, params=(('cutoff', 5),))) == every
    assert resampled(OperationStep('onset', (1, 2), x=0)) == every
    assert resampled(OperationStep('baseline', (1, 2), x=0, params=(('algorithm', 'snip'),))) == every
    assert resampled(OperationStep('baseline', (1, 2), x=0)) == ()                        # 默认 modpoly
    assert resampled(OperationStep('filter', (1,), x=0, params=(('cutoff', 5),)), (0, 2)) == ((2, 1),)
    assert resampled(OperationStep('filter', (0, 1), x='index', params=(('cutoff', 0.1),))) == ((1, 1),)
    assert resampled(OperationStep('normalize', (1, 2))) == ()
    assert resampled(FormulaStep('lowpass(c1, c0, 5)')) == ()
    assert list(session.datasets) == [dataset_id]


def test_compute_takes_in_interior_gap_warnings():
    """输入中间缺测：预览从库算完后发的 PlotlibWarning 取出（样品, 源通道, 行数）。登记的计算统计所选通道和 x 列，
    公式只统计用到的通道，没有缺测为空；预览和提交都把这条警告接住，不再外漏；预览不改 Session。"""
    session = Session()
    dataset_id = adopt(session, onset_dataset())                 # 样品 1 的通道 1、2 中间各缺 10 行

    def quiet(call):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter('always')
            result = call()
        assert not [w for w in caught if issubclass(w.category, PlotlibWarning)]
        return result

    def gaps(step, samples=None):
        return quiet(lambda: session.preview_compute(ComputeRequest(dataset_id, samples, step))).gaps

    assert gaps(OperationStep('derivative', (1, 2), x=0)) == ((1, 1, 10), (1, 2, 10))
    assert gaps(OperationStep('reduce', (2,), params=(('how', 'max'),))) == ((1, 2, 10),)     # 提取方式另量行数
    assert gaps(OperationStep('derivative', (1,), x=0), (0, 2)) == ()
    assert gaps(FormulaStep('c2 * 2')) == ((1, 2, 10),)
    assert gaps(FormulaStep('c0 + 1')) == ()
    assert list(session.datasets) == [dataset_id]
    quiet(lambda: session.compute_dataset(ComputeRequest(dataset_id, None, OperationStep('derivative', (1,), x=0))))


def test_slice_x_offsets_from_point_results_become_a_snapshot():
    """按 X 裁行的偏移从点结果取：预览和提交都在计算前用 points、point_offsets 换成按样品的偏移，结果和直接调库相同，
    预览列出各样品实际用的偏移；派生记录只存数值快照（旁边记下来自哪个点结果，只用于显示），点结果删掉后照样能重算；
    快照里 None 是没检出（这个样品 0 行）。
    点结果不存在、对不上当前数据集、源通道不在、所选样品没有偏移时报错，Session 不变。"""
    session = Session()
    parent = onset_dataset()
    dataset_id = adopt(session, parent)
    onset = OperationStep('onset', (1, 2), x=0, params=(('algorithm', 'threshold'),))
    onset_id = session.compute_dataset(ComputeRequest(dataset_id, None, onset))
    expected = point_offsets(points(session.entry(onset_id).dataset, parent), 2)

    def slicing(offset, samples=None):
        return ComputeRequest(dataset_id, samples, OperationStep('slice_x', (1, 2), x=0,
                                                                 params=(('span', (0.0, 0.1)), ('offset', offset))))

    preview = session.preview_compute(slicing(PointOffsets(onset_id, 2)))
    with pytest.warns(PlotlibWarning):                                  # 样品 1 中间缺测：直接调库会提醒
        direct = run_operation(select(parent, 'V', 'W'), 'slice_x', x=0, span=(0.0, 0.1), offset=expected)
    np.testing.assert_array_equal(preview.dataset.data, direct.data)
    assert preview.offsets == tuple(expected.items())
    assert session.preview_compute(ComputeRequest(dataset_id, None, onset)).offsets == ()   # 不是按样品偏移就没有
    child_id = session.compute_dataset(slicing(PointOffsets(onset_id, 2)))
    stored = session.entry(child_id).source
    assert isinstance(stored, DerivedSource) and stored.compute == slicing(PerSampleValues(tuple(expected.items()),
                                                                                         source=PointOffsets(onset_id, 2)))
    session.delete_dataset(onset_id)                                    # 点结果删掉：快照照样重算出同样的数据
    assert stored.compute is not None
    np.testing.assert_array_equal(session.preview_compute(stored.compute).dataset.data, direct.data)
    missing = session.preview_compute(slicing(PerSampleValues(((0, expected[0]), (1, None), (2, expected[2])))))
    assert dict(missing.sample_rows)[1] == 0 and dict(missing.offsets)[1] is None

    other = onset_dataset()
    other.data[:, other.column_positions[(1, 1)]] += 1.0                # 数值不同：点结果对不上当前数据集
    other_id = adopt(session, other)
    foreign = session.compute_dataset(ComputeRequest(other_id, None, onset))
    partial_id = session.compute_dataset(ComputeRequest(dataset_id, (0,), onset))
    before = list(session.datasets)
    failures = [   # (偏移, 样品, 错误类型, 键)
        (PointOffsets(999, 1), None, DesktopKeyError, 'error.session.dataset_missing'),
        (PointOffsets(foreign, 1), None, PlotlibValueError, 'compute.points_mismatch'),
        (PointOffsets(partial_id, 3), None, PlotlibValueError, 'compute.point_offsets_channel'),
        (PointOffsets(partial_id, 1), None, PlotlibValueError, 'compute.per_sample_missing'),
    ]
    for offset, samples, error, key in failures:
        for action in (session.preview_compute, session.compute_dataset):
            with pytest.raises(error) as caught:
                action(slicing(offset, samples))
            assert caught.value.key == key, (offset, action.__name__)
    assert list(session.datasets) == before


def test_preview_uniform_grid_gives_the_single_curve_grid():
    """单条曲线的等距网格：和库的 uniform_grid 对同样的 x、y 结果相同（取行和批量计算一致），按行序号时 x 是序号；
    样品不是一个、通道不是一个、不是登记的计算、没给 x、通道就是 x 都报 error.session.grid_single；
    样品、通道不存在同批量计算；不改 Session。"""
    session = Session()
    dataset = onset_dataset()
    dataset_id = adopt(session, dataset)
    cases: list[tuple[int, int | Literal['index'], bool]] = [(0, 0, False), (1, 0, True), (2, 0, True),
                                                            (2, 'index', False)]
    for sample, x, resampled in cases:
        grid = session.preview_uniform_grid(ComputeRequest(dataset_id, (sample,), OperationStep('filter', (1,), x=x)))
        y = dataset.data[:, dataset.column_positions[(sample, 1)]]
        x_values = (np.arange(y.size, dtype=float) if x == 'index'
                    else dataset.data[:, dataset.column_positions[(sample, 0)]])
        expected = uniform_grid(y, x_values)
        assert grid.resampled is resampled, (sample, x)
        for got, want in ((grid.x, expected.x), (grid.y, expected.y), (grid.rows, expected.rows)):
            np.testing.assert_array_equal(got, want, err_msg=str((sample, x)))
    single = OperationStep('filter', (1,), x=0)
    failures = [   # (设置, 错误类型, 键)
        (ComputeRequest(dataset_id, None, single), ValueError, 'error.session.grid_single'),
        (ComputeRequest(dataset_id, (0, 1), single), ValueError, 'error.session.grid_single'),
        (ComputeRequest(dataset_id, (0,), OperationStep('filter', (1, 2), x=0)), ValueError,
         'error.session.grid_single'),
        (ComputeRequest(dataset_id, (0,), FormulaStep('c1')), ValueError, 'error.session.grid_single'),
        (ComputeRequest(dataset_id, (0,), OperationStep('normalize', (1,))), ValueError, 'error.session.grid_single'),
        (ComputeRequest(dataset_id, (0,), OperationStep('filter', (0,), x=0)), ValueError,
         'error.session.grid_single'),
        (ComputeRequest(dataset_id, (7,), single), ValueError, 'error.session.samples_missing'),
        (ComputeRequest(dataset_id, (0,), OperationStep('filter', (5,), x=0)), ValueError,
         'error.session.channels_missing'),
    ]
    for request, error, key in failures:
        with pytest.raises(error) as caught:
            session.preview_uniform_grid(request)
        assert getattr(caught.value, 'key', None) == key, (request, str(caught.value))
    assert list(session.datasets) == [dataset_id]


def test_preview_onset_checks_the_single_curve():
    """诊断只看一条曲线：样品不写（全部）或不止一个、通道不止一个、算子不是 onset、没给 x、通道就是 x，
    都报 error.session.onset_single；样品、通道、x 不存在或类型不对同批量计算；参数写错报库的错误。"""
    session = Session()
    dataset_id = adopt(session, onset_dataset())
    onset_step = OperationStep('onset', (1,), x=0)
    failures = [   # (设置, 错误类型, 键)
        (ComputeRequest(dataset_id, None, onset_step), ValueError, 'error.session.onset_single'),
        (ComputeRequest(dataset_id, (0, 1), onset_step), ValueError, 'error.session.onset_single'),
        (ComputeRequest(dataset_id, (0,), OperationStep('onset', (1, 2), x=0)), ValueError,
         'error.session.onset_single'),
        (ComputeRequest(dataset_id, (0,), OperationStep('normalize', (1,))), ValueError, 'error.session.onset_single'),
        (ComputeRequest(dataset_id, (0,), FormulaStep('c1')), ValueError, 'error.session.onset_single'),
        (ComputeRequest(dataset_id, (0,), OperationStep('onset', (1,))), ValueError, 'error.session.onset_single'),
        (ComputeRequest(dataset_id, (0,), OperationStep('onset', (0,), x=0)), ValueError,
         'error.session.onset_single'),
        (ComputeRequest(dataset_id, (7,), onset_step), ValueError, 'error.session.samples_missing'),
        (ComputeRequest(dataset_id, (0,), OperationStep('onset', (5,), x=0)), ValueError,
         'error.session.channels_missing'),
        (ComputeRequest(dataset_id, (0,), OperationStep('onset', (1,), x=5)), ValueError,
         'error.session.channels_missing'),
        (ComputeRequest(dataset_id, (0,), OperationStep('onset', (1,), x=True)), TypeError,  # type: ignore[arg-type]
         'error.session.channel_id_type'),
        (ComputeRequest(dataset_id, (0,), OperationStep('onset', (1,), x=0, params=(('smooth', -1),))), ValueError,
         'compute.onset_length'),
    ]
    for request, error, key in failures:
        with pytest.raises(error) as caught:
            session.preview_onset(request)
        assert getattr(caught.value, 'key', None) == key, (request, str(caught.value))


def test_figure_names_follow_the_figure_not_the_key(tmp_path):
    """
    批次和图的名字只影响显示：去掉首尾空白，空白恢复默认且不留记录，没变时不通知，不重画、不增加版本。
    图名按图的身份记：合并图和总图的图键都是 'main'，换了分图方式名字不会串过去，换回来还在。
    """
    session = Session()
    a = session.load(write_file(tmp_path, 'a.csv', 2), columns_per_sample=4)
    add_groups(session, a, {'A': {'num': [0]}, 'B': {'num': [1]}})
    request = CurveRequest(dataset_id=a, by='group', group_scheme=S1, merge_groups=True)
    batch_id = session.plot(request)
    batch, drawn = session.batches[batch_id], session.batches[batch_id].figures
    heard = []
    session.subscribe(lambda topic, item: heard.append((topic, item)))

    merged = batch.ref('main')
    session.rename_batch(batch_id, '  对比 ')
    session.rename_figure(batch_id, merged, ' 合并图 ')
    assert (batch.name, batch.entry('main').name) == ('对比', '合并图')
    assert heard == [('entries', batch_id)] * 2 and batch.figures is drawn and batch.revision == 0
    session.rename_batch(batch_id, '对比')
    session.rename_figure(batch_id, merged, '合并图')
    assert len(heard) == 2

    session.propose_batch(batch_id, 0, CurveRequest(dataset_id=a, group_scheme=S1))
    assert batch.ref('main') == FigureRef('all', 'main') and batch.entry('main').name is None
    with pytest.raises(KeyError):
        session.rename_figure(batch_id, merged, '现在没有合并图')
    session.propose_batch_undo(batch_id, 1)
    assert batch.entry('main').name == '合并图'

    session.rename_batch(batch_id, '  ')
    session.rename_figure(batch_id, merged, None)
    assert batch.name is None and batch.entries == {}

    # Plotly 的「全部页」：名字单独记，不影响各页；别的后端没有它
    web = session.plot(CurveRequest(dataset_id=a, by='sample', backend='plotly'))
    heard.clear()
    session.rename_figure(web, None, ' 总览 ')
    session.rename_figure(web, None, '总览')
    assert session.batches[web].pages_name == '总览' and session.batches[web].entries == {}
    assert heard == [('entries', web)] and session.batches[web].revision == 0
    session.rename_figure(web, None, ' ')
    assert session.batches[web].pages_name is None
    with pytest.raises(ValueError):
        session.rename_figure(batch_id, None, '没有全部页')


def test_remove_and_restore_figures(tmp_path):
    """
    从目录删图可以跨批次，按批次判断：列出的图全选中的整批删掉并释放，其余只标记。目标有一项不对就什么都不改。
    标记的图重画后也不列出来，恢复出来的是重画后的样子，名字还在；Plotly 不能只删几页，全选时整批删掉。
    """
    session = Session()
    a = session.load(write_file(tmp_path, 'a.csv', 3), columns_per_sample=4)
    request = CurveRequest(dataset_id=a, by='sample')
    first, second = session.plot(request), session.plot(request)
    pages = session.plot(CurveRequest(dataset_id=a, by='sample', backend='plotly'))
    batch = session.batches[second]
    heard = []
    session.subscribe(lambda topic, item: heard.append((topic, item)))

    def targets(batch_id, *keys):
        return [(batch_id, session.batches[batch_id].ref(key)) for key in keys]

    whole = targets(first, 0, 1, 2)
    for bad, error in (([*whole, (99, batch.ref(0))], KeyError), ([*whole, (second, FigureRef('group', 0))], KeyError),
                       ([*whole, *targets(pages, 1)], ValueError)):
        with pytest.raises(error):
            session.remove_figures(bad)
    assert list(session.batches) == [first, second, pages] and heard == []

    session.rename_figure(second, batch.ref(1), '样品 A')
    heard.clear()
    open_figures = len(plt.get_fignums())
    session.remove_figures([*whole, *targets(second, 1, 1)])
    assert list(session.batches) == [second, pages] and len(plt.get_fignums()) == open_figures - 3
    assert batch.listed == [0, 2] and heard == [('batches', first), ('entries', second)] and batch.revision == 0
    with pytest.raises(KeyError):
        session.remove_figures(targets(second, 1))                  # 已经删掉的不在目录里

    session.propose_batch(second, 0, CurveRequest(
        dataset_id=a, by='sample', plot_appearance=PlotAppearanceSettings(lines=LineStyle(width=7))))
    assert batch.listed == [0, 2]
    heard.clear()
    session.restore_figures(second)
    session.restore_figures(second)                                 # 没有可恢复的：不通知
    assert batch.listed == [0, 1, 2] and heard == [('entries', second)]
    assert batch.entry(1).name == '样品 A' and batch.figures[1].artists[0].get_linewidth() == 7

    # 删图后换了分图方式：删掉的图现在没有，不算进可恢复的，恢复不动它；换回来仍是删掉的，这时才能恢复
    session.remove_figures(targets(second, 1))
    session.propose_batch(second, batch.revision, CurveRequest(dataset_id=a))
    assert batch.removed == [] and batch.listed == ['main']
    heard.clear()
    session.restore_figures(second)
    assert heard == []
    session.propose_batch_undo(second, batch.revision)
    assert (batch.removed, batch.listed) == ([1], [0, 2])

    assert session.emptied_batches([*targets(second, 0, 2), *targets(pages, 0, 1, 2)]) == [second, pages]
    session.remove_figures([*targets(second, 0, 2), *targets(pages, 0, 1, 2)])      # 剩下的全选中：整批删掉
    assert session.batches == {}


def test_batch_redraws_with_groups_at_plot_time(tmp_path):
    """画 A → 改分组、导入 B → 按 A 的配方重画：用的还是画 A 时的数据和分组（前端提出的验收）。"""
    session = Session()
    a = session.load(write_file(tmp_path, 'a.csv', 4), columns_per_sample=4)
    scheme = session.add_scheme(a, config={'A': {'num': [0, 1], 'linestyle': 'dash'}})
    batch_id = session.plot(CurveRequest(dataset_id=a, by='group', group_scheme=scheme))
    drawn_then = summary(session.batches[batch_id].figures)

    # 画完以后改分组（原地修改）、再导入一个不同的数据集
    session.entry(a).schemes[scheme].set({'A': {'num': [2, 3], 'linestyle': 'dot'}})
    session.entry(a).schemes[scheme].add({'B': {'num': [0]}})
    session.load(write_file(tmp_path, 'b.csv', 2), columns_per_sample=4)

    recipe = session.batches[batch_id].recipe
    assert recipe.groups_config == {'A': {'num': [0, 1], 'linestyle': 'dash'}}     # 快照没有跟着变
    with session.redrawn_batch(batch_id) as (redrawn, pages):
        assert summary(redrawn) == drawn_then and pages is None


def test_redrawn_batch_ignores_what_the_window_shows(tmp_path):
    """导出用的重画带着单图修改，不受窗口里缩放的影响；批次不变、不通知，用完（含中途出错）就释放。"""
    from plotlib.figure_editor import FigureChanges, FigurePatch
    from plotlib.plot_spec import FigureRef

    session, batch_id, heard = sample_batch(tmp_path)
    session.edit_figure(batch_id, 0, FigureRef('sample', 1), FigurePatch(figure=FigureChanges(name='乙')))
    batch = session.batches[batch_id]
    expected = summary(batch.figures)
    batch.figures[1].axes['left'].set_xlim(1, 2)        # 工具条放大
    heard.clear()
    before = plt.get_fignums()
    with session.redrawn_batch(batch_id) as (redrawn, _):
        assert summary(redrawn) == expected and redrawn[1].spec.name == '乙'
        assert all(redrawn[key].fig is not batch.figures[key].fig for key in batch.figures)
    assert plt.get_fignums() == before
    with pytest.raises(OSError), session.redrawn_batch(batch_id):
        raise OSError
    assert plt.get_fignums() == before
    assert (batch.revision, heard, batch.figures[1].axes['left'].get_xlim()) == (1, [], (1, 2))
    with pytest.raises(DesktopKeyError), session.redrawn_batch(99):
        pass


def test_plot_snapshots_the_chosen_scheme_and_batch_keeps_it(tmp_path):
    """
    画图按 ``group_scheme`` 取分组方案，批次只快照这一套并记下方案名；按分组画却没指明方案时报错，不用分组时快照为空。
    批次编辑不能换方案，没用分组的批次也不能改成按分组；用了分组的批次照常改设置，方案改名或删掉后仍按快照重画。
    """
    from dataclasses import replace

    session = Session()
    heard = []
    session.subscribe(lambda topic, item_id: heard.append((topic, item_id)))
    a = session.load(write_file(tmp_path, 'a.csv', 4), columns_per_sample=4)
    first = session.add_scheme(a, config={'A': {'num': [0, 1]}})
    second = session.add_scheme(a, config={'B': {'num': [2]}, 'C': {'num': [3]}})

    def drawn(batch_id):
        recipe = session.batches[batch_id].recipe
        return recipe.group_scheme, recipe.groups_config, list(session.batches[batch_id].figures)

    chosen = session.plot(CurveRequest(dataset_id=a, by='group', group_scheme=second))
    assert drawn(chosen) == (second, {'B': {'num': [2]}, 'C': {'num': [3]}}, ['B', 'C'])
    by_sample = session.plot(CurveRequest(dataset_id=a, group_scheme=second))
    assert drawn(by_sample)[:2] == (None, {})
    bars = session.plot(BarRequest(dataset_id=a, x='group', reduce='mean', group_scheme=second))
    assert drawn(bars)[:2] == (second, {'B': {'num': [2]}, 'C': {'num': [3]}})
    plain_bars = session.plot(BarRequest(dataset_id=a, reduce='mean', group_scheme=second))
    assert drawn(plain_bars)[:2] == (None, {})

    def refused(action, error, key, **values):
        before = (dict(session.batches), {i: (b.recipe, b.revision) for i, b in session.batches.items()},
                  list(heard), plt.get_fignums())
        with pytest.raises(error) as caught:
            action()
        assert (caught.value.key, {name: caught.value.values[name] for name in values}) == (key, values)
        assert (dict(session.batches), {i: (b.recipe, b.revision) for i, b in session.batches.items()},
                list(heard), plt.get_fignums()) == before

    refused(lambda: session.plot(CurveRequest(dataset_id=a, by='group', group_scheme='无')), KeyError,
            'error.session.scheme_missing', scheme='无')
    for unnamed in (CurveRequest(dataset_id=a, by='group'), BarRequest(dataset_id=a, series='group', x='channel')):
        refused(lambda: session.plot(unnamed), ValueError, 'error.session.scheme_required')
    group_request = session.batches[chosen].recipe.request
    refused(lambda: session.propose_batch(chosen, 0, replace(group_request, group_scheme=first)), ValueError,
            'error.session.batch_scheme_fixed')
    for batch_id in (by_sample, plain_bars):
        request = session.batches[batch_id].recipe.request
        grouped = replace(request, by='group') if isinstance(request, CurveRequest) else replace(request, x='group')
        refused(lambda: session.propose_batch(batch_id, 0, grouped), ValueError, 'error.session.batch_scheme_fixed')

    # 没用分组的批次照常改别的设置；表单留着的方案名不起作用
    session.propose_batch(by_sample, 0, replace(session.batches[by_sample].recipe.request, legend_title='T'))
    assert drawn(by_sample)[:2] == (None, {})

    # 方案改名、删掉后，用了分组的批次仍按快照改设置：换成按样品再换回按分组，图还是 B、C
    session.rename_scheme(a, second, '改过的名字')
    session.delete_schemes(a, ['改过的名字'])
    session.propose_batch(chosen, 0, replace(group_request, by='sample', group_scheme=None))
    session.propose_batch(chosen, 1, replace(group_request, legend_title='T', group_scheme=second))
    assert drawn(chosen) == (second, {'B': {'num': [2]}, 'C': {'num': [3]}}, ['B', 'C'])


def test_session_dataset_group_batch_actions(tmp_path):
    """改名 / 删除数据集、删除分组、删除批次：成功时改好再通知，失败时状态和通知都不变。"""
    session = Session()
    heard = []
    session.subscribe(lambda topic, item_id: heard.append((topic, item_id)))
    a = session.load(write_file(tmp_path, 'a.csv', 4), columns_per_sample=4)
    heard.clear()

    def unchanged(action, error):
        """失败的动作：异常原样抛出，分组、条目、批次、通知都不变。"""
        before = (session.entry(a).schemes[S1].to_config(), dict(session.datasets), dict(session.batches), list(heard))
        with pytest.raises(error):
            action()
        assert (session.entry(a).schemes[S1].to_config(), dict(session.datasets), dict(session.batches), list(heard)) == before

    # 分组：删除（新建、修改由编组工作台整份保存，见 test_replace_groups_checks_base_then_swaps）
    add_groups(session, a, {'A': {'num': [0, 1]}, 'B': {'num': [2]}})
    heard.clear()
    unchanged(lambda: session.delete_groups(a, ['Z'], scheme=S1), ValueError)          # 没有这个分组
    session.delete_groups(a, ['A'], scheme=S1)
    assert session.entry(a).schemes[S1].names == ['B']
    assert heard == [('groups', a)]
    session.delete_groups(a, ['B'], scheme=S1)
    heard.clear()

    # 数据集改名：换成新条目，数据和分组还是原来的对象
    old = session.entry(a)
    session.rename_dataset(a, ' 第一次测量 ')
    assert session.entry(a).name == '第一次测量' and session.entry(a).dataset is old.dataset
    unchanged(lambda: session.rename_dataset(a, '  '), ValueError)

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


def test_bulk_deletes_check_all_then_notify_once(tmp_path):
    """
    批量删除分组、批次、数据集：先查全部目标，任何一个不行就整次拒绝（状态和通知都不变，不删一半）；
    全部通过后一次删完，只通知一次。重复的目标只算一次，空列表什么也不做。
    数据集被批次引用时报出冲突的数据集和批次：只有一个冲突沿用单个删除的报错，几个冲突一起报。
    """
    session = Session()
    heard = []
    session.subscribe(lambda topic, item_id: heard.append((topic, item_id)))
    a, b, c = (session.load(write_file(tmp_path, f'{name}.csv', 4), columns_per_sample=4) for name in 'abc')
    add_groups(session, a, {'A': {'num': [0]}, 'B': {'num': [1], 'note': '对照'}, 'C': {'num': [2]}})
    figures_before = plt.get_fignums()
    b1 = session.plot(CurveRequest(dataset_id=b, by='sample'))
    b2 = session.plot(CurveRequest(dataset_id=c))
    heard.clear()

    def refused(action, error, key, **values):
        before = (session.entry(a).schemes[S1].to_config(), dict(session.datasets), dict(session.batches), list(heard))
        with pytest.raises(error) as caught:
            action()
        assert (caught.value.key, {name: caught.value.values[name] for name in values}) == (key, values)
        assert (session.entry(a).schemes[S1].to_config(), dict(session.datasets), dict(session.batches), list(heard)) == before

    refused(lambda: session.delete_groups(a, ['A', 'Z'], scheme=S1), ValueError, 'group.not_found', group='Z')
    refused(lambda: session.delete_batches([b1, 99]), KeyError, 'error.session.batch_missing', batch_id=99)
    refused(lambda: session.delete_datasets([a, 99]), KeyError, 'error.session.dataset_missing', dataset_id=99)
    refused(lambda: session.delete_datasets([a, b]), ValueError, 'error.session.dataset_in_use',
            dataset_id=b, batches=[b1])
    refused(lambda: session.delete_datasets([c, a, b]), ValueError, 'error.session.datasets_in_use',
            datasets=[b, c], batches=[b1, b2])

    for nothing in (lambda: session.delete_groups(a, [], scheme=S1), lambda: session.delete_batches([]),
                    lambda: session.delete_datasets([])):
        nothing()
    assert heard == []

    session.delete_groups(a, ['C', 'A', 'C'], scheme=S1)
    assert session.entry(a).schemes[S1].to_config() == {'B': {'num': [1], 'note': '对照'}}
    session.delete_batches([b2, b1, b2])
    assert session.batches == {} and plt.get_fignums() == figures_before      # 图都已释放
    session.delete_datasets([c, a, b])
    assert session.datasets == {}
    assert heard == [('groups', a), ('batches', None), ('datasets', None)]


def test_replace_groups_checks_base_then_swaps(tmp_path):
    """整份替换分组：当前分组与底稿（含组序）一致才换，一次通知；底稿过期或配置无效时分组不变、不通知。"""
    session = Session()
    heard = []
    session.subscribe(lambda topic, item_id: heard.append((topic, item_id)))
    a = session.load(write_file(tmp_path, 'a.csv', 4), columns_per_sample=4)
    add_groups(session, a, {'A': {'num': [0, 1], 'note': '对照'}, 'B': {'num': [2]}})
    base = session.entry(a).schemes[S1].to_config()
    heard.clear()

    def saved():
        return list(session.entry(a).schemes[S1].to_config().items())     # 带组序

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
            session.replace_groups(a, config, base=stale, scheme=S1)
        assert saved() == before and heard == [], config

    # 成功：改名（A → 对照组，自定义字段跟着走）、改样式、调组序、样品跨组重叠、删掉 B
    config = {'新组': {'num': (3, 0), 'linestyle': 'dash'},
              '对照组': {'num': [0, 1], 'note': '对照', 'color': '#1e40af'}}
    session.replace_groups(a, config, base=base, scheme=S1)
    assert saved() == [('新组', {'num': [3, 0], 'linestyle': 'dash'}),
                       ('对照组', {'num': [0, 1], 'note': '对照', 'color': '#1e40af'})]
    assert config['新组']['num'] == (3, 0)                            # 调用方的字典不被改动
    assert heard == [('groups', a)]

    # 换过一次后，旧底稿就过期了
    with pytest.raises(ValueError):
        session.replace_groups(a, base, base=base, scheme=S1)


def test_group_schemes_add_copy_rename_delete(tmp_path):
    """
    分组方案：读入的数据集没有方案；新建按「分组方案 N」取最小的未用编号，可带配置一次建好；复制得到互不影响的一套；
    改名去掉首尾空白、保持方案顺序；批量删除先查全部，可以删光。每次成功只通知一次，
    失败时方案和通知都不变，带配置新建失败也不留下空方案。
    """
    session = Session()
    heard = []
    session.subscribe(lambda topic, item_id: heard.append((topic, item_id)))
    a = session.load(write_file(tmp_path, 'a.csv', 4), columns_per_sample=4)
    assert session.entry(a).schemes == {}
    heard.clear()

    def schemes():
        return [(name, group.to_config()) for name, group in session.entry(a).schemes.items()]     # 带方案顺序

    def refused(action, error, key, **values):
        before = (schemes(), list(heard))
        with pytest.raises(error) as caught:
            action()
        assert (caught.value.key, {name: caught.value.values[name] for name in values}) == (key, values)
        assert (schemes(), list(heard)) == before

    # 新建：空方案、带配置、复制、调用方给的命名
    assert session.add_scheme(a) == '分组方案 1'
    assert session.add_scheme(a, config={'A': {'num': [0, 1], 'linestyle': 'dash'}}) == '分组方案 2'
    assert session.add_scheme(a, copy_from='分组方案 2') == '分组方案 3'
    assert session.add_scheme(a, scheme_name=lambda n: f'Grouping scheme {n}') == 'Grouping scheme 1'
    copied, source = session.entry(a).schemes['分组方案 3'], session.entry(a).schemes['分组方案 2']
    copied.delete('A')
    assert source.to_config() == {'A': {'num': [0, 1], 'linestyle': 'dash'}}      # 复制品改了，原方案不动

    # 改名：去掉首尾空白，位置不变；改成原名什么也不做；之后新建补上空出来的编号
    session.rename_scheme(a, '分组方案 1', '  对照  ')
    session.rename_scheme(a, '对照', ' 对照 ')
    assert session.add_scheme(a) == '分组方案 1'
    assert [name for name, _ in schemes()] == ['对照', '分组方案 2', '分组方案 3', 'Grouping scheme 1', '分组方案 1']

    refused(lambda: session.add_scheme(a, config={'A': {'num': [9]}}), ValueError, 'group.num_unknown')
    refused(lambda: session.add_scheme(a, copy_from='无'), KeyError, 'error.session.scheme_missing', scheme='无')
    refused(lambda: session.add_scheme(99), KeyError, 'error.session.dataset_missing', dataset_id=99)
    refused(lambda: session.rename_scheme(a, '无', '新'), KeyError, 'error.session.scheme_missing', scheme='无')
    refused(lambda: session.rename_scheme(a, '对照', '  '), ValueError, 'error.session.scheme_name_empty')
    refused(lambda: session.rename_scheme(a, '对照', ' 分组方案 2 '), ValueError, 'error.session.scheme_exists',
            scheme='分组方案 2')
    refused(lambda: session.delete_schemes(a, ['对照', '无']), KeyError, 'error.session.scheme_missing', scheme='无')
    session.delete_schemes(a, [])

    # 批量删除：重复的只算一次；可以删光
    session.delete_schemes(a, ['分组方案 3', '对照', '分组方案 3'])
    assert [name for name, _ in schemes()] == ['分组方案 2', 'Grouping scheme 1', '分组方案 1']
    session.delete_schemes(a, ['分组方案 2', 'Grouping scheme 1', '分组方案 1'])
    assert session.entry(a).schemes == {}
    assert heard == [('groups', a)] * 8     # 新建四次、改名一次（改成原名不算）、再新建一次、删除两次


def test_group_actions_target_one_scheme(tmp_path):
    """
    整份替换和删除分组只改 ``scheme`` 指定的那套，底稿也按那套比较；方案不存在时报错、什么都不改。
    """
    session = Session()
    heard = []
    session.subscribe(lambda topic, item_id: heard.append((topic, item_id)))
    a = session.load(write_file(tmp_path, 'a.csv', 4), columns_per_sample=4)
    first = session.add_scheme(a, config={'A': {'num': [0]}, 'B': {'num': [1]}})
    second = session.add_scheme(a, config={'A': {'num': [2, 3]}})
    heard.clear()

    def schemes():
        return {name: group.to_config() for name, group in session.entry(a).schemes.items()}

    def refused(action, error, key, **values):
        before = (schemes(), list(heard))
        with pytest.raises(error) as caught:
            action()
        assert (caught.value.key, {name: caught.value.values[name] for name in values}) == (key, values)
        assert (schemes(), list(heard)) == before

    session.delete_groups(a, ['A'], scheme=second)
    assert schemes() == {first: {'A': {'num': [0]}, 'B': {'num': [1]}}, second: {}}
    session.replace_groups(a, {'C': {'num': [3]}}, base={}, scheme=second)
    assert schemes() == {first: {'A': {'num': [0]}, 'B': {'num': [1]}}, second: {'C': {'num': [3]}}}

    refused(lambda: session.replace_groups(a, {'C': {'num': [0]}}, base=schemes()[first], scheme=second),
            ValueError, 'error.session.groups_changed')
    refused(lambda: session.replace_groups(a, {}, base={}, scheme='无'), KeyError,
            'error.session.scheme_missing', scheme='无')
    refused(lambda: session.delete_groups(a, ['A'], scheme='无'), KeyError, 'error.session.scheme_missing', scheme='无')
    refused(lambda: session.delete_groups(a, ['C'], scheme=first), ValueError, 'group.not_found', group='C')
    assert heard == [('groups', a)] * 2


def test_backend_modules_do_not_load_qt():
    """后端不导入 Qt 的那几层（设置、记录、翻译、Session、读写转换、共享类型）连同传递依赖都不加载 PySide6。

    使用独立进程观察模块导入后的状态，避免其余测试预先加载的 Qt 干扰结果。
    """
    modules = ['requests', 'records', 'translate', 'session', 'views', 'forms', 'view_types']
    code = '; '.join(['import sys', *(f'import plotlib_gui.{name}' for name in modules),
                      "print(sorted(m for m in sys.modules if m.split('.')[0] == 'PySide6'))"])
    result = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, check=True)
    assert result.stdout.strip() == '[]'
