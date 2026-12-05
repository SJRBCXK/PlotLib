"""验证单图编辑（L41）：调用记录 origin、修改队列的类型，以及 FigureEditor 的队列和重放。

数据来自 conftest.py 的 eis_dataset：3 个样品 S0～S2，通道 0 是频率 [1, 10, 100]，
通道 1 是 Zs'（S0 为 [10, 20, 30]，S1、S2 是它的 2、3 倍），通道 2 是 Zs''（负数）。
"""
from dataclasses import FrozenInstanceError, fields

import pytest
from conftest import raises_key, xy_curves

from plotlib.group import Group
from plotlib.plot_spec import FigureRef, Layer
from plotlib.plotter import DataPlotter


def test_plot_records_origin(eis_dataset):
    """
    plot() 的结果带上本次调用的记录 CurveOrigin：
    - 数据集存引用（就是传进来的那个对象）；图层带上补齐的通道和标识；
    - 每张图的成员表和共享范围与批量计划 plan_batch 一致；
    - 图的身份 FigureRef 带分图方式：总图和合并分组的图键都是 'main'，但身份不同；
    plot_bars() 的 origin 仍是 None（柱状图的记录在第 5 步定义）。
    """
    from plotlib.figure_editor import CurveOrigin
    from plotlib.batch import plan_batch

    config = {'A': {'num': [0, 1]}, 'B': {'num': [1, 2]}}
    plotter = DataPlotter(eis_dataset, groups=Group(eis_dataset, config), plotrange=2)
    refs = {}
    for by, merge, kind, keys in [('all', False, 'all', ['main']), ('group', False, 'group', ['A', 'B']),
                                  ('group', True, 'merged', ['main']), ('sample', False, 'sample', [0, 1, 2])]:
        figures = plotter.plot(Layer(), by=by, merge_groups=merge)
        origin = figures.origin
        assert isinstance(origin, CurveOrigin), kind
        assert origin.dataset is eis_dataset
        assert origin.layers == (Layer(0, 1),) and [layer.id for layer in origin.layers] == ['#0']
        assert (origin.kind, origin.plotrange) == (kind, 2)
        assert [origin.ref(key) for key in figures] == [FigureRef(kind, key) for key in keys]

        batch = plan_batch(eis_dataset, plotter.groups if by == 'group' else None, [Layer(0, 1)], by=by,
                           merge_groups=merge, plotrange=2)
        assert origin.members == batch.members, kind
        assert origin.ranges == batch.ranges, kind
        refs[kind] = origin.ref(keys[0])
    assert refs['all'] != refs['merged']
    assert DataPlotter(eis_dataset).plot_bars(channels=[1], reduce='mean').origin is None


def test_patch_fields_default_unchanged():
    """
    修改队列的类型：每个字段默认是「这次没改」（_UNSET），目标字段除外；字段和定稿的字段表一致；对象不能修改。
    """
    from plotlib.figure_editor import _UNSET, BarChanges, CurveChanges, FigureChanges, FigurePatch, MemberChanges

    patch = FigurePatch()
    assert all(getattr(patch.figure, field.name) is _UNSET for field in fields(FigureChanges))
    assert (patch.members, patch.curves, patch.bars) == ((), (), ())
    assert [field.name for field in fields(FigureChanges)] == [
        'members', 'figsize', 'cmap', 'appearance', 'x_axis', 'y_axis', 'y2_axis', 'x_title', 'y_title',
        'y2_title', 'legend_title', 'name', 'colorbar', 'bar_mode', 'bar_width']
    for changes, targets, editable in [(MemberChanges(sample=0), ['sample'], ['rows', 'color']),
                                       (CurveChanges(sample=0, layer='L1'), ['sample', 'layer'], ['style', 'label']),
                                       (BarChanges(series='channel', key=3), ['series', 'key'], ['style', 'label'])]:
        names = [field.name for field in fields(changes)]
        assert names == targets + editable, type(changes).__name__
        assert all(getattr(changes, name) is _UNSET for name in editable)
    with pytest.raises(FrozenInstanceError):
        patch.figure = FigureChanges()      # pyright: ignore[reportAttributeAccessIssue]


# ══════════════════════════════════════════════
# FigureEditor：队列核心和计划层字段（L41 第 4a 步）
# ══════════════════════════════════════════════
def outline(spec):
    """一张图的计划里，和单图修改有关的部分：图例标题、图名、轴标题，每条曲线的 (样品号, 行数, 图例文字, 样式, 色带位置)。"""
    return (spec.legend_title, spec.name, spec.x_unit, spec.y_unit,
            [(c.sample_idx, len(c.x), c.label, c.style, c.color_position) for c in xy_curves(spec)])


def test_editor_queue(eis_dataset):
    """
    一次「应用」改多个字段；撤销去掉最后一项，恢复清空队列，都回到对应的样子；
    校验不通过的修改报错并指出图、目标和字段，不进队列。
    """
    from plotlib.errors import PlotlibValueError
    from plotlib.figure_editor import CurveChanges, FigureChanges, FigureEditor, FigurePatch, MemberChanges

    editor = FigureEditor.from_figures(DataPlotter(eis_dataset).plot(Layer(0, 1)), 'main')
    original = outline(editor.preview().spec)
    first = FigurePatch(figure=FigureChanges(legend_title='T'))
    second = FigurePatch(figure=FigureChanges(name='全部', y_title='阻抗'),
                         members=(MemberChanges(sample=1, rows=2),),
                         curves=(CurveChanges(sample=2, layer='#0', label='第三个'),))
    editor.apply(first)
    editor.apply(second)
    assert editor.patches == (first, second)
    spec = editor.preview().spec
    assert (spec.legend_title, spec.name, spec.y_unit) == ('T', '全部', '阻抗')
    assert [(c.sample_idx, len(c.x), c.label) for c in xy_curves(spec)] == [(0, 3, 'S0'), (1, 2, 'S1'), (2, 3, '第三个')]

    editor.undo()
    assert editor.patches == (first,)
    assert outline(editor.preview().spec) == ('T',) + original[1:]
    editor.restore()
    assert editor.patches == () and outline(editor.preview().spec) == original

    with raises_key(PlotlibValueError, 'figure_editor.target_missing', figure='main', target=('member', 9),
                    field='rows'):
        editor.apply(FigurePatch(members=(MemberChanges(sample=9, rows=2),)))
    assert editor.patches == ()


def test_editor_targets_follow_layer_ids(eis_dataset):
    """
    曲线修改按「样品号 × 图层标识」找目标：
    - 批次把图层重排后重放，修改仍落在原来那条曲线上；
    - 批次删掉那个图层后重放，修改进跳过清单、不报错，留在队列里；图层回来后再重放，照常生效。
    """
    from plotlib.figure_editor import CurveChanges, FigureEditor, FigurePatch, SkippedChange
    from plotlib.plot_spec import LineStyle

    points, fit = Layer(0, 1, kind='scatter', id='pts'), Layer(0, 2, id='fit')
    plotter = DataPlotter(eis_dataset)
    editor = FigureEditor.from_figures(plotter.plot([points, fit], by='sample'), 0)
    editor.apply(FigurePatch(curves=(CurveChanges(sample=0, layer='fit', style=LineStyle(width=5)),)))

    def widths(layers):
        replay = FigureEditor.from_figures(plotter.plot(layers, by='sample'), 0, patches=editor.patches).preview()
        return [(c.layer_id, list(c.y), getattr(c.style, 'width', None)) for c in xy_curves(replay.spec)], replay.skipped

    assert widths([fit, points]) == ([('fit', [-1, -2, -3], 5), ('pts', [10, 20, 30], None)], ())
    assert widths([points]) == ([('pts', [10, 20, 30], None)],
                                (SkippedChange(0, ('curve', 0, 'fit'), ('style',), 'layer_missing'),))
    assert widths([points, fit])[0][1] == ('fit', [-1, -2, -3], 5)


def test_editor_figure_identity(eis_dataset):
    """总图和合并分组的图键都是 'main'，编辑器的身份不同；柱状图没有调用记录，不能编辑。"""
    from plotlib.errors import PlotlibValueError
    from plotlib.figure_editor import FigureEditor

    plotter = DataPlotter(eis_dataset, groups=Group(eis_dataset, {'A': {'num': [0, 1]}}))
    whole = FigureEditor.from_figures(plotter.plot(), 'main')
    merged = FigureEditor.from_figures(plotter.plot(by='group', merge_groups=True), 'main')
    assert (whole.ref, merged.ref) == (FigureRef('all', 'main'), FigureRef('merged', 'main'))
    with raises_key(PlotlibValueError, 'figure_editor.no_origin'):
        FigureEditor.from_figures(DataPlotter(eis_dataset).plot_bars(channels=[1], reduce='mean'), 'main')


def test_editor_color_priority(eis_dataset):
    """
    颜色：单条曲线样式 > 成员颜色 > 组颜色 > 原色带位置 > 新成员按本图排名取色。
    A 组（样品 0、1）写了红色，B 组只有样品 2（原色带位置 2/3）。
    给 B 加入样品 1：它不是 B 原来的成员，按本图 [1, 2] 排名取 0，不用全集里的 1/3；样品 2 保留原来的 2/3。
    """
    from plotlib.figure_editor import CurveChanges, FigureChanges, FigureEditor, FigurePatch, MemberChanges
    from plotlib.plot_spec import LineStyle

    config = {'A': {'num': [0, 1], 'color': 'red'}, 'B': {'num': [2]}}
    figures = DataPlotter(eis_dataset, groups=Group(eis_dataset, config)).plot(by='group')
    editor = FigureEditor.from_figures(figures, 'A')
    editor.apply(FigurePatch(members=(MemberChanges(sample=0, color='blue'), MemberChanges(sample=1, color='blue')),
                             curves=(CurveChanges(sample=1, layer='#0', style=LineStyle(color='green')),)))
    assert [(c.sample_idx, c.style.color) for c in xy_curves(editor.preview().spec)] == [(0, 'blue'), (1, 'green')]

    editor = FigureEditor.from_figures(figures, 'B')
    editor.apply(FigurePatch(figure=FigureChanges(members=(2, 1))))
    assert [(c.sample_idx, c.style.color, c.color_position) for c in xy_curves(editor.preview().spec)] == [
        (2, None, 2 / 3), (1, None, 0.0)]


def test_editor_without_changes_matches_original(eis_dataset):
    """不做修改时，重放得到的计划和原图逐字段相同，两个后端都能照原样重画。"""
    from test_plot_plan import assert_same_spec

    from plotlib.figure_editor import FigureEditor

    for backend in ('matplotlib', 'plotly'):
        figures = DataPlotter(eis_dataset, backend=backend).plot([Layer(0, 1), Layer(0, 2, side='right')],
                                                                 by='sample')
        for key in figures:
            editor = FigureEditor.from_figures(figures, key)
            assert_same_spec(editor.preview().spec, figures[key].spec, (backend, key))
            result = editor.draw()
            assert result.skipped == () and result.drawn.renderer is figures[key].renderer
            assert_same_spec(result.drawn.spec, figures[key].spec, (backend, key))


def test_editor_hidden_text(eis_dataset):
    """
    文字写 '' 表示隐藏：图例标题、轴标题不显示，图例文字为空的曲线不进图例，两个后端一致；图名不能为空。
    """
    from plotlib.errors import PlotlibValueError
    from plotlib.figure_editor import CurveChanges, FigureChanges, FigureEditor, FigurePatch

    hide = FigurePatch(figure=FigureChanges(legend_title='', x_title=''),
                       curves=(CurveChanges(sample=1, layer='#0', label=''),))
    for backend in ('matplotlib', 'plotly'):
        figures = DataPlotter(eis_dataset, backend=backend).plot(legend_title='样品')
        editor = FigureEditor.from_figures(figures, 'main')
        editor.apply(hide)
        drawn = editor.draw().drawn
        if backend == 'matplotlib':
            legend = drawn.axes['left'].get_legend()
            shown = ([text.get_text() for text in legend.get_texts()], legend.get_title().get_text(),
                     drawn.axes['left'].get_xlabel())
        else:
            layout = drawn.fig.layout
            shown = ([trace.name for trace in drawn.fig.data if trace.showlegend is not False],
                     layout.legend.title.text or '', layout.xaxis.title.text or '')
        assert shown == (['S0', 'S2'], '', ''), backend

    with raises_key(PlotlibValueError, 'figure_editor.name_empty', figure='main'):
        editor.apply(FigurePatch(figure=FigureChanges(name='')))


def test_editor_members_and_rows():
    """
    成员可以增删和换顺序，行数可以改；新成员的值超出批次的共享范围时，直径截到 size_range 两端。
    数据见 conftest 的 map_data：A 组只有样品 3，大小 [0, 5]，批次的尺寸边界是 0～5；
    加入样品 0（大小 10）后，直径截到上限 16，而不是外推出 √496 ≈ 22.27。
    """
    from conftest import map_data

    from plotlib.figure_editor import FigureChanges, FigureEditor, FigurePatch, MemberChanges
    from plotlib.plot_spec import ScatterMap, ScatterSpec

    data = map_data()
    figures = DataPlotter(data, groups=Group(data, {'A': {'num': [3]}})).plot(
        Layer(0, 1, kind='scatter', mapping=ScatterMap(size=2)), by='group')
    editor = FigureEditor.from_figures(figures, 'A')
    editor.apply(FigurePatch(figure=FigureChanges(members=(0, 3)), members=(MemberChanges(sample=3, rows=1),)))
    points = [(c.sample_idx, list(c.x), [round(float(d), 2) for d in c.sizes])
              for c in xy_curves(editor.preview().spec) if isinstance(c, ScatterSpec) and c.sizes is not None]
    assert points == [(0, [1, 2], [16, 16]), (3, [1], [4])]

    editor.apply(FigurePatch(figure=FigureChanges(members=(3,))))
    assert [c.sample_idx for c in xy_curves(editor.preview().spec)] == [3]
    editor.apply(FigurePatch(figure=FigureChanges(members=None)))       # 清除：回到批次的成员
    assert [c.sample_idx for c in xy_curves(editor.preview().spec)] == [3]


def test_editor_validation(eis_dataset):
    """
    追加前校验，报错指出图、目标和字段：成员不能为空、不能重复、样品要在数据集里；
    多个图层只能用在单个成员的图上；曲线样式要和图层画法一致；目标要在这张图里；
    没有右侧图层不能改右轴，没有颜色映射不能改颜色条；尺寸要是两个正数。
    """
    from plotlib.errors import PlotlibValueError
    from plotlib.figure_editor import CurveChanges, FigureChanges, FigureEditor, FigurePatch
    from plotlib.plot_spec import AxisStyle, ColorbarStyle, ScatterStyle

    editor = FigureEditor.from_figures(DataPlotter(eis_dataset).plot(), 'main')
    for patch, key, target, field in [
        (FigurePatch(figure=FigureChanges(members=())), 'figure_editor.invalid', ('figure',), 'members'),
        (FigurePatch(figure=FigureChanges(members=(0, 0))), 'figure_editor.invalid', ('figure',), 'members'),
        (FigurePatch(figure=FigureChanges(members=(0, 7))), 'figure_editor.invalid', ('figure',), 'members'),
        (FigurePatch(curves=(CurveChanges(sample=0, layer='#0', style=ScatterStyle(marker='square')),)),
         'figure_editor.style_kind', ('curve', 0, '#0'), 'style'),
        (FigurePatch(curves=(CurveChanges(sample=0, layer='other', label='x'),)),
         'figure_editor.target_missing', ('curve', 0, 'other'), 'label'),
        (FigurePatch(figure=FigureChanges(y2_axis=AxisStyle(scale='log'))), 'figure_editor.no_right_axis',
         ('figure',), 'y2_axis'),
        (FigurePatch(figure=FigureChanges(y2_title='右')), 'figure_editor.no_right_axis', ('figure',), 'y2_title'),
        (FigurePatch(figure=FigureChanges(colorbar=ColorbarStyle(cmap='magma'))), 'figure_editor.no_colorbar',
         ('figure',), 'colorbar'),
        (FigurePatch(figure=FigureChanges(figsize=(0, 3))), 'figure_editor.invalid', ('figure',), 'figsize'),
    ]:
        with raises_key(PlotlibValueError, key, figure='main', target=target, field=field):
            editor.apply(patch)
    assert editor.patches == ()

    layered = FigureEditor.from_figures(DataPlotter(eis_dataset).plot([Layer(0, 1), Layer(0, 2)], by='sample'), 0)
    with raises_key(PlotlibValueError, 'figure_editor.invalid', figure=0, target=('figure',),
                    field='members'):
        layered.apply(FigurePatch(figure=FigureChanges(members=(0, 1))))


# ══════════════════════════════════════════════
# FigureEditor：渲染层字段和回填（L41 第 4b 步）
# ══════════════════════════════════════════════
BACKENDS = ('matplotlib', 'plotly')


def axis_limits(drawn):
    """画出的图的 (X 范围, Y 范围)，两个后端统一成 tuple；Plotly 没设范围时是 None。"""
    if drawn.renderer.name == 'matplotlib':
        ax = drawn.axes['left']
        return tuple(ax.get_xlim()), tuple(ax.get_ylim())
    layout = drawn.fig.layout
    return tuple(layout.xaxis.range or ()) or None, tuple(layout.yaxis.range or ()) or None


def test_editor_axes(eis_dataset):
    """
    轴的修改生成回调，接在批次回调之后：改了 X 轴范围，批次回调设的 Y 轴范围照旧；清除后 X 轴回到批次。两个后端一样。
    """
    from plotlib import make_axes_formatter
    from plotlib.figure_editor import FigureChanges, FigureEditor, FigurePatch
    from plotlib.plot_spec import AxesFormatter, AxisStyle

    for backend in BACKENDS:
        batch = AxesFormatter(axes=make_axes_formatter(y=AxisStyle(limits=(0, 100)), backend=backend))
        figures = DataPlotter(eis_dataset, backend=backend).plot(formatters=batch)
        editor = FigureEditor.from_figures(figures, 'main')
        editor.apply(FigurePatch(figure=FigureChanges(x_axis=AxisStyle(limits=(2, 50)))))
        assert axis_limits(editor.draw().drawn) == ((2, 50), (0, 100)), backend
        editor.apply(FigurePatch(figure=FigureChanges(x_axis=None)))
        x_range, y_range = axis_limits(editor.draw().drawn)
        assert x_range != (2, 50) and y_range == (0, 100), backend


def test_editor_appearance_cmap_figsize(eis_dataset):
    """
    外观、色带和尺寸：用合并后的设置新建后端来画，外观按字段合并，没写的沿用批次（字号 14）；
    两次修改外观，后面的只覆盖它写了的字段；原图的后端不受影响。
    """
    from typing import Any, cast

    from plotlib.figure_editor import AppearanceChanges, FigureChanges, FigureEditor, FigurePatch
    from plotlib.plot_spec import FrameStyle

    for backend in BACKENDS:
        plotter = DataPlotter(eis_dataset, backend=backend, font_size=14, figsize=(6, 4))
        editor = FigureEditor.from_figures(plotter.plot(), 'main')
        editor.apply(FigurePatch(figure=FigureChanges(
            figsize=(5, 3), cmap='viridis', appearance=AppearanceChanges(font_weight='normal', frame=FrameStyle(width=1)))))
        editor.apply(FigurePatch(figure=FigureChanges(appearance=AppearanceChanges(font_size=10))))
        drawn = editor.draw().drawn
        renderer = cast(Any, drawn.renderer)
        assert renderer is not plotter.backend
        assert (renderer.cmap_name, drawn.figsize) == ('viridis', (5, 3)), backend
        appearance = renderer.appearance
        assert (appearance.font_size, appearance.font_weight, appearance.frame.width) == (10, 'normal', 1), backend
        original = cast(Any, plotter.backend)
        assert (original.cmap_name, original.appearance.font_size, original.appearance.font_weight) == (
            'plasma', 14, 'bold')
        if backend == 'matplotlib':
            assert tuple(drawn.fig.get_size_inches()) == (5, 3)


def test_editor_colorbar():
    """
    颜色条按字段合并：只换色带时范围沿用批次的共享范围 1～40；再写范围就用写的；清除后回到批次。
    数据见 conftest 的 map_data（只映射颜色时，大小缺失的那一行照画，范围算上它的 40）。
    """
    from conftest import map_data

    from plotlib.figure_editor import FigureChanges, FigureEditor, FigurePatch
    from plotlib.plot_spec import ColorbarStyle, ScatterMap

    figures = DataPlotter(map_data()).plot(Layer(0, 1, kind='scatter', mapping=ScatterMap(color=3)))
    editor = FigureEditor.from_figures(figures, 'main')
    batch = figures['main'].spec.colorbar
    assert batch == ColorbarStyle(cmap='viridis', limits=(1, 40), scale='linear', title='T(K)')
    editor.apply(FigurePatch(figure=FigureChanges(colorbar=ColorbarStyle(cmap='magma'))))
    assert editor.preview().spec.colorbar == ColorbarStyle(cmap='magma', limits=(1, 40), scale='linear', title='T(K)')
    editor.apply(FigurePatch(figure=FigureChanges(colorbar=ColorbarStyle(limits=(0, 10)))))
    assert editor.preview().spec.colorbar == ColorbarStyle(cmap='magma', limits=(0, 10), scale='linear',
                                                           title='T(K)')
    editor.apply(FigurePatch(figure=FigureChanges(colorbar=None)))
    assert editor.preview().spec.colorbar == batch


def test_editor_reedit_after_replace(eis_dataset):
    """
    编辑后的图换进容器，再从新容器打开编辑器：底稿仍是批次的。恢复后重画，计划、尺寸、后端和回调都等于原图。
    """
    from test_plot_plan import assert_same_spec

    from plotlib.figure_editor import AppearanceChanges, FigureChanges, FigureEditor, FigurePatch
    from plotlib.plot_spec import AxisStyle

    for backend in BACKENDS:
        figures = DataPlotter(eis_dataset, backend=backend).plot(by='sample')
        editor = FigureEditor.from_figures(figures, 0)
        editor.apply(FigurePatch(figure=FigureChanges(name='新名', figsize=(5, 3), x_axis=AxisStyle(scale='log'),
                                                      appearance=AppearanceChanges(font_size=10))))
        edited = figures.replaced(0, editor.draw().drawn)
        again = FigureEditor.from_figures(edited, 0, patches=editor.patches)
        again.restore()
        drawn, original = again.draw().drawn, figures[0]
        assert_same_spec(drawn.spec, original.spec, backend)
        assert (drawn.figsize, drawn.renderer, drawn.formatters, drawn.figure_formatter) == (
            original.figsize, original.renderer, original.formatters, original.figure_formatter), backend


def test_editor_state(eis_dataset):
    """
    回填：每个字段给出有效值，以及它是否来自单图修改。
    A 组（样品 0、1）写了红色，批次 plotrange=2，单层折线的图例标题默认不加。
    """
    from plotlib.figure_editor import (CurveChanges, FieldState, FigureChanges, FigureEditor, FigurePatch,
                                       MemberChanges)
    from plotlib.plot_spec import AxisStyle, LineStyle

    plotter = DataPlotter(eis_dataset, groups=Group(eis_dataset, {'A': {'num': [0, 1], 'color': 'red'}}), plotrange=2)
    editor = FigureEditor.from_figures(plotter.plot(by='group'), 'A')
    state = editor.state()
    assert (state.figure['name'], state.figure['legend_title'], state.figure['members']) == (
        FieldState('A', False), FieldState('', False), FieldState((0, 1), False))
    assert state.members[0] == {'rows': FieldState(2, False), 'color': FieldState('red', False)}

    editor.apply(FigurePatch(figure=FigureChanges(legend_title='', x_axis=AxisStyle(scale='log')),
                             members=(MemberChanges(sample=1, rows=(1, 3), color='blue'),),
                             curves=(CurveChanges(sample=0, layer='#0', label='甲'),)))
    state = editor.state()
    assert state.figure['legend_title'] == FieldState('', True)
    assert (state.figure['x_axis'], state.figure['y_axis']) == (FieldState(AxisStyle(scale='log'), True),
                                                                FieldState(AxisStyle(), False))
    assert state.figure['figsize'] == FieldState(editor.draw().drawn.figsize, False)
    assert state.members[1] == {'rows': FieldState((1, 3), True), 'color': FieldState('blue', True)}
    assert [(c.sample, c.layer, c.kind, c.label, c.style) for c in state.curves] == [
        (0, '#0', 'line', FieldState('甲', True), FieldState(LineStyle(color='red'), False)),
        (1, '#0', 'line', FieldState('S1', False), FieldState(LineStyle(color='blue'), False))]


# ══════════════════════════════════════════════
# 曲线滑块补装（L41 第 4c 步）
# ══════════════════════════════════════════════
def test_curve_slider_reinstalled_after_replace(eis_dataset):
    """
    Plotly 单张图加了曲线滑块后，编辑重画的图换进容器时，按原来的模式和格式回调自动补装滑块，档位按新图的曲线算；
    补装记录跟着新容器走，再换一次图也照样补装；没加过滑块的容器换图时不加。
    （计划里的压电用例：累积滑块下逐条改行数，滑块随之更新。）
    """
    from plotlib.figure_editor import FigureEditor, FigurePatch, MemberChanges

    def prefix(slider):
        slider.currentvalue.prefix = '样品：'

    figures = DataPlotter(eis_dataset, backend='plotly').plot()
    figures.add_slider('cumulative', slider_formatter=prefix)
    editor = FigureEditor.from_figures(figures, 'main')
    editor.apply(FigurePatch(members=(MemberChanges(sample=1, rows=2),)))
    replaced = figures.replaced('main', editor.draw().drawn)
    fig = replaced['main'].fig
    [slider] = fig.layout.sliders
    assert [list(step.args[0]['visible']) for step in slider.steps] == [
        [True, False, False], [True, True, False], [True, True, True]]
    assert slider.currentvalue.prefix == '样品：'
    assert [len(trace.x) for trace in fig.data] == [3, 2, 3]
    assert len(replaced.replaced('main', editor.draw().drawn)['main'].fig.layout.sliders) == 1

    plain = DataPlotter(eis_dataset, backend='plotly').plot()
    redrawn = FigureEditor.from_figures(plain, 'main').draw().drawn
    assert plain.replaced('main', redrawn)['main'].fig.layout.sliders == ()


# ══════════════════════════════════════════════
# 第三方复验（2026-12-05_l41_verification_review）的回归
# ══════════════════════════════════════════════
def mapped_figures(**kwargs):
    """map_data 上的颜色映射散点（颜色通道 3），批次的颜色条范围 1～40。"""
    from conftest import map_data

    from plotlib.plot_spec import ScatterMap

    data = map_data()
    return DataPlotter(data, **kwargs).plot(Layer(0, 1, kind='scatter', mapping=ScatterMap(color=3)))


def test_editor_checks_merged_values(eis_dataset):
    """
    E1～E3：颜色条和轴先合并再校验。颜色条范围写一端或两端自动时，空的那端沿用批次的共享范围；
    合并出「对数 + 非正范围」、对数色标下有非正颜色值，都在 apply 时报错并定位到字段，不留到 draw。
    """
    from plotlib.errors import PlotlibValueError
    from plotlib.figure_editor import FigureChanges, FigureEditor, FigurePatch
    from plotlib.plot_spec import AxisStyle, ColorbarStyle

    for limits, expected in [((0.5, None), (0.5, 40)), ((None, 15.0), (1, 15.0)), ((None, None), (1, 40))]:
        editor = FigureEditor.from_figures(mapped_figures(), 'main')
        editor.apply(FigurePatch(figure=FigureChanges(colorbar=ColorbarStyle(limits=limits))))
        colorbar = editor.draw().drawn.spec.colorbar
        assert colorbar is not None and colorbar.limits == expected, limits

    editor = FigureEditor.from_figures(DataPlotter(eis_dataset).plot(), 'main')
    editor.apply(FigurePatch(figure=FigureChanges(y_axis=AxisStyle(limits=(-5.0, 10.0)))))
    with raises_key(PlotlibValueError, 'figure_editor.invalid', figure='main', field='y_axis'):
        editor.apply(FigurePatch(figure=FigureChanges(y_axis=AxisStyle(scale='log'))))

    editor = FigureEditor.from_figures(mapped_figures(), 'main')
    editor.apply(FigurePatch(figure=FigureChanges(colorbar=ColorbarStyle(limits=(-5.0, 10.0)))))
    with raises_key(PlotlibValueError, 'figure_editor.invalid', figure='main', field='colorbar'):
        editor.apply(FigurePatch(figure=FigureChanges(colorbar=ColorbarStyle(scale='log'))))
    assert len(editor.patches) == 1

    from conftest import map_data

    from plotlib.plot_spec import ScatterMap

    data = map_data()
    data.data[0, 3] = -2.0                      # 样品 3 的第一个颜色值改成负数；样品 0 的颜色值都是正的
    figures = DataPlotter(data, groups=Group(data, {'pos': {'num': [0]}})).plot(
        Layer(0, 1, kind='scatter', mapping=ScatterMap(color=3)), by='group', colorbar=ColorbarStyle(scale='log'))
    editor = FigureEditor.from_figures(figures, 'pos')
    with raises_key(PlotlibValueError, 'figure_editor.invalid', figure='pos', field='colorbar'):
        editor.apply(FigurePatch(figure=FigureChanges(members=(0, 3))))


def test_editor_checks_appearance_and_cmap(eis_dataset):
    """
    E4、E7、E8：非法外观和色带在 apply 时报错（两个后端一致），定位到字段；不能写全局线色；
    后端自己的异常也包成 figure_editor.invalid。
    """
    from plotlib.errors import PlotlibValueError
    from plotlib.figure_editor import AppearanceChanges, FigureChanges, FigureEditor, FigurePatch
    from plotlib.plot_spec import FrameStyle, LegendStyle, LineStyle

    cases = [('appearance', AppearanceChanges(font_weight='bad')),
             ('appearance', AppearanceChanges(frame=FrameStyle(width=-1))),
             ('appearance', AppearanceChanges(legend=LegendStyle(position='bad'))),      # pyright: ignore[reportArgumentType]
             ('appearance', AppearanceChanges(font_size=-5)),
             ('appearance', AppearanceChanges(lines=LineStyle(color='red'))),
             ('cmap', 'not_a_cmap'), ('cmap', ''), ('cmap', 123)]
    for backend in BACKENDS:
        editor = FigureEditor.from_figures(DataPlotter(eis_dataset, backend=backend).plot(), 'main')
        for field, value in cases:
            with raises_key(PlotlibValueError, 'figure_editor.invalid', figure='main', field=field):
                editor.apply(FigurePatch(figure=FigureChanges(**{field: value})))
        assert editor.patches == (), backend


def test_editor_replay_skips_batch_changes(eis_dataset):
    """
    E5：批次改了结构后重放旧队列，失效的修改进跳过清单、不报错：
    右轴没了、颜色映射没了、图层画法变了、成员不合法（多图层只能一个成员）。
    """
    from conftest import map_data

    from plotlib.figure_editor import CurveChanges, FigureChanges, FigureEditor, FigurePatch, SkippedChange
    from plotlib.plot_spec import AxisStyle, ColorbarStyle, LineStyle

    def replay(first, second, key, patch):
        editor = FigureEditor.from_figures(first, key)
        editor.apply(patch)
        return FigureEditor.from_figures(second, key, patches=editor.patches).preview().skipped

    plotter = DataPlotter(eis_dataset)
    both = [Layer(0, 1, id='L'), Layer(0, 2, side='right', id='R')]
    assert replay(plotter.plot(both, by='sample'), plotter.plot([Layer(0, 1, id='L')], by='sample'), 0,
                  FigurePatch(figure=FigureChanges(y2_axis=AxisStyle(scale='log'), y2_title='右'))) == (
        SkippedChange(0, ('figure',), ('y2_axis',), 'axis_missing'),
        SkippedChange(0, ('figure',), ('y2_title',), 'axis_missing'))
    unmapped = DataPlotter(map_data()).plot(Layer(0, 1, kind='scatter'))
    assert replay(mapped_figures(), unmapped, 'main',
                  FigurePatch(figure=FigureChanges(colorbar=ColorbarStyle(cmap='magma'))))[0].reason == \
        'colorbar_missing'
    assert replay(plotter.plot(Layer(0, 1, id='L')), plotter.plot(Layer(0, 1, kind='scatter', id='L')), 'main',
                  FigurePatch(curves=(CurveChanges(sample=0, layer='L', style=LineStyle(width=2)),)))[0].reason == \
        'kind_changed'
    assert replay(plotter.plot(Layer(0, 1, id='L'), by='sample'), plotter.plot(both, by='sample'), 0,
                  FigurePatch(figure=FigureChanges(members=(0, 1))))[0].reason == 'members_invalid'


def test_editor_mapped_scatter_style():
    """E6：颜色映射的散点不能改颜色或改成空心，和 make_scatter_formatter 的规则一致。"""
    from plotlib.errors import PlotlibValueError
    from plotlib.figure_editor import CurveChanges, FigureEditor, FigurePatch
    from plotlib.plot_spec import ScatterStyle

    editor = FigureEditor.from_figures(mapped_figures(), 'main')
    for style in (ScatterStyle(color='red'), ScatterStyle(filled=False)):
        with raises_key(PlotlibValueError, 'figure_editor.invalid', figure='main', target=('curve', 0, '#0'),
                        field='style'):
            editor.apply(FigurePatch(curves=(CurveChanges(sample=0, layer='#0', style=style),)))
    editor.apply(FigurePatch(curves=(CurveChanges(sample=0, layer='#0', style=ScatterStyle(marker='square')),)))


def test_editor_new_members_take_positions_in_sample_figures(eis_dataset):
    """E9：按样品分图的图（原本不按色带取色）加了第二个成员后，按本图排名补上色带位置，改色带才有效。"""
    import numpy as np

    from plotlib.figure_editor import FigureChanges, FigureEditor, FigurePatch

    editor = FigureEditor.from_figures(DataPlotter(eis_dataset).plot(by='sample'), 0)
    numpy_members = (np.int64(0), 1)      # E11：NumPy 整数也收
    editor.apply(FigurePatch(figure=FigureChanges(members=numpy_members)))     # pyright: ignore[reportArgumentType]
    assert [(c.sample_idx, c.color_position) for c in xy_curves(editor.preview().spec)] == [(0, 0.0), (1, 0.5)]
