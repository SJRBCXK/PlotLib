"""验证单图编辑的调用记录、修改队列、两种后端重画和 Plotly 滑块。

数据来自 conftest.py 的 eis_dataset：3 个样品 S0～S2，通道 0 是频率 [1, 10, 100]，
通道 1 是 Zs'（S0 为 [10, 20, 30]，S1、S2 是它的 2、3 倍），通道 2 是 Zs''（负数）。
"""
from dataclasses import FrozenInstanceError, fields

import pytest
from conftest import bar_specs, raises_key, xy_curves

from plotlib.group import Group
from plotlib.plot_spec import FigureRef, Layer
from plotlib.plotter import DataPlotter


def test_plot_records_origin(eis_dataset):
    """
    plot() 的结果带上本次调用的记录 CurveOrigin：
    - 数据集存引用（就是传进来的那个对象）；图层带上补齐的通道和标识；
    - 每张图的成员表和共享范围与批量计划 plan_batch 一致；
    - 图的身份 FigureRef 带分图方式：总图和合并分组的图键都是 'main'，但身份不同。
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
# 修改队列与单图计划字段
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
    """
    总图、合并分组和柱状图的图键都是 'main'，编辑器的身份各不相同；
    不是绘图方法返回的容器（没有调用记录）不能编辑。
    """
    from plotlib.errors import PlotlibValueError
    from plotlib.figure_editor import FigureEditor

    plotter = DataPlotter(eis_dataset, groups=Group(eis_dataset, {'A': {'num': [0, 1]}}))
    whole = FigureEditor.from_figures(plotter.plot(), 'main')
    merged = FigureEditor.from_figures(plotter.plot(by='group', merge_groups=True), 'main')
    bars = FigureEditor.from_figures(plotter.plot_bars(channels=[1], reduce='mean'), 'main')
    assert (whole.ref, merged.ref, bars.ref) == (FigureRef('all', 'main'), FigureRef('merged', 'main'),
                                                 FigureRef('bars', 'main'))
    bare = plotter.backend.collect([plotter.plot()['main']])
    with raises_key(PlotlibValueError, 'figure_editor.no_origin'):
        FigureEditor.from_figures(bare, 'main')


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
# 渲染参数与有效值回填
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
# 换图后保留曲线滑块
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


def test_editor_line_marker_none_and_back(eis_dataset):
    """
    批次全局带菱形标记时，单图把一条折线改成 'none' 就不画标记；撤销后回到批次的菱形；
    再改成方块加红色标记也照常生效（线色仍是样品配色）。两个后端一样。
    """
    from matplotlib.colors import to_hex

    from plotlib.figure_editor import CurveChanges, FigureEditor, FigurePatch
    from plotlib.plot_spec import LineStyle
    from plotlib.style import Backend

    def restyle(style):
        return FigurePatch(curves=(CurveChanges(sample=0, layer='#0', style=style),))

    cases: tuple[tuple[Backend, str, str, str], ...] = (('matplotlib', 'D', 's', '#ff0000'),
                                                         ('plotly', 'diamond', 'square', 'red'))
    for backend, diamond, square, red in cases:
        figures = DataPlotter(eis_dataset, backend=backend, lines=LineStyle(marker='diamond')).plot()
        editor = FigureEditor.from_figures(figures, 'main')

        def shown():
            artist = editor.draw().drawn.artist(0)
            if backend == 'matplotlib':
                return artist.get_marker(), to_hex(artist.get_markerfacecolor()), to_hex(artist.get_color())
            marker = artist.marker.symbol if 'markers' in artist.mode else 'none'
            return marker, artist.marker.color, artist.line.color

        line_color = shown()[2]
        editor.apply(restyle(LineStyle(marker='none')))
        assert shown()[0] == 'none', backend
        editor.undo()
        assert shown()[0] == diamond, backend
        editor.apply(restyle(LineStyle(marker='square', marker_color='red')))
        assert shown() == (square, red, line_color), backend


def test_editor_new_members_take_positions_in_sample_figures(eis_dataset):
    """E9：按样品分图的图（原本不按色带取色）加了第二个成员后，按本图排名补上色带位置，改色带才有效。"""
    import numpy as np

    from plotlib.figure_editor import FigureChanges, FigureEditor, FigurePatch

    editor = FigureEditor.from_figures(DataPlotter(eis_dataset).plot(by='sample'), 0)
    numpy_members = (np.int64(0), 1)      # E11：NumPy 整数也收
    editor.apply(FigurePatch(figure=FigureChanges(members=numpy_members)))     # pyright: ignore[reportArgumentType]
    assert [(c.sample_idx, c.color_position) for c in xy_curves(editor.preview().spec)] == [(0, 0.0), (1, 0.5)]


# ══════════════════════════════════════════════
# 柱状图编辑
# 柱状图的数据：类别是样品 S0～S2，系列是通道 1、2，每格取均值（通道 1 为 20、40、60），误差棒是多行之间的标准差
# ══════════════════════════════════════════════
def bar_figures(dataset, **kwargs):
    """dataset 上的柱状图；*kwargs* 里 backend 交给 DataPlotter，其余交给 plot_bars。"""
    backend = kwargs.pop('backend', 'matplotlib')
    return DataPlotter(dataset, backend=backend).plot_bars(channels=[1, 2], reduce='mean', errors='std', **kwargs)


def test_bar_editor_without_changes_matches_original(eis_dataset):
    """
    plot_bars() 的结果带上调用记录 BarOrigin，身份是 FigureRef('bars', 'main')；
    不做修改时重放的计划和原图逐字段相同，两个后端都用原来的后端和尺寸照原样重画。
    """
    from test_plot_plan import assert_same_spec

    from plotlib.figure_editor import BarOrigin, FigureEditor

    for backend in BACKENDS:
        figures = bar_figures(eis_dataset, backend=backend)
        assert isinstance(figures.origin, BarOrigin), backend
        editor = FigureEditor.from_figures(figures, 'main')
        assert editor.ref == FigureRef('bars', 'main')
        assert_same_spec(editor.preview().spec, figures['main'].spec, backend)
        result = editor.draw()
        assert result.skipped == () and result.drawn.renderer is figures['main'].renderer
        assert result.drawn.figsize == figures['main'].figsize == (10, 8)
        assert_same_spec(result.drawn.spec, figures['main'].spec, backend)


def test_bar_editor_series_and_layout(eis_dataset):
    """
    系列样式按字段合并在批次样式之上（单图修改 > 批次 styles > 组的颜色和纹理），图例文字替换；
    并排或堆叠、柱宽替换；轴标题和图例标题照常改。柱高、误差、类别不变；清除样式回到批次。
    """
    import numpy as np

    from plotlib.figure_editor import BarChanges, FigureChanges, FigureEditor, FigurePatch
    from plotlib.plot_spec import BarStyle

    figures = bar_figures(eis_dataset, styles={1: BarStyle(edge_color='black')})
    original = figures['main'].spec
    editor = FigureEditor.from_figures(figures, 'main')
    editor.apply(FigurePatch(figure=FigureChanges(bar_mode='stack', bar_width=0.5, y_title='阻抗', legend_title='通道'),
                             bars=(BarChanges(series='channel', key=1, style=BarStyle(color='red'), label='实部'),)))
    editor.apply(FigurePatch(bars=(BarChanges(series='channel', key=1, style=BarStyle(hatch='dot')),)))
    spec = editor.preview().spec
    assert (spec.y_unit, spec.legend_title) == ('阻抗', '通道')
    assert [(b.key, b.label, b.style, b.mode, b.width) for b in bar_specs(spec)] == [
        (1, '实部', BarStyle(color='red', edge_color='black', hatch='dot'), 'stack', 0.5),
        (2, original.curves[1].label, BarStyle(), 'stack', 0.5)]
    for edited, base in zip(bar_specs(spec), bar_specs(original)):
        assert edited.errors is not None and base.errors is not None
        assert np.array_equal(edited.heights, base.heights) and np.array_equal(edited.errors, base.errors)
        assert edited.categories == base.categories == ['S0', 'S1', 'S2']
    assert list(bar_specs(spec)[0].heights) == [20, 40, 60]

    editor.apply(FigurePatch(bars=(BarChanges(series='channel', key=1, style=None),)))
    assert [b.style for b in bar_specs(editor.preview().spec)] == [BarStyle(edge_color='black'), BarStyle()]

    groups = Group(eis_dataset, {'A': {'num': [0, 1], 'color': 'red'}, 'B': {'num': [2]}})
    figures = DataPlotter(eis_dataset, groups=groups).plot_bars(channels=[1], x='channel', series='group',
                                                                reduce='mean')
    editor = FigureEditor.from_figures(figures, 'main')
    editor.apply(FigurePatch(bars=(BarChanges(series='group', key='A', style=BarStyle(hatch='dot')),
                                   BarChanges(series='group', key='B', style=BarStyle(color='blue')))))
    assert [(b.key, b.style.color, b.style.hatch) for b in bar_specs(editor.preview().spec)] == [
        ('A', 'red', 'dot'), ('B', 'blue', None)]


def test_bar_editor_validation(eis_dataset):
    """
    柱状图只开放适用的字段：成员、X 轴（类别轴）、右轴、颜色条，以及成员和曲线的修改写了都报错；
    曲线图不能写柱状图的字段。mode、width 照 plot_bars 的规则校验；系列要在这张图里，样式要是合法的 BarStyle，
    图例文字要是字符串。报错都指出图、目标和字段，不进队列。
    """
    from plotlib.errors import PlotlibValueError
    from plotlib.figure_editor import (BarChanges, CurveChanges, FigureChanges, FigureEditor, FigurePatch,
                                       MemberChanges)
    from plotlib.plot_spec import AxisStyle, BarStyle, ColorbarStyle, LineStyle

    editor = FigureEditor.from_figures(bar_figures(eis_dataset), 'main')
    series = ('bar', 'channel', 1)
    for patch, key, target, field in [
        (FigurePatch(figure=FigureChanges(members=(0,))), 'figure_editor.not_for_bars', ('figure',), 'members'),
        (FigurePatch(figure=FigureChanges(x_axis=AxisStyle(scale='log'))), 'figure_editor.not_for_bars',
         ('figure',), 'x_axis'),
        (FigurePatch(figure=FigureChanges(y2_axis=AxisStyle())), 'figure_editor.not_for_bars', ('figure',), 'y2_axis'),
        (FigurePatch(figure=FigureChanges(y2_title='右')), 'figure_editor.not_for_bars', ('figure',), 'y2_title'),
        (FigurePatch(figure=FigureChanges(colorbar=ColorbarStyle())), 'figure_editor.not_for_bars',
         ('figure',), 'colorbar'),
        (FigurePatch(members=(MemberChanges(sample=0, rows=2),)), 'figure_editor.not_for_bars', ('member', 0), 'rows'),
        (FigurePatch(curves=(CurveChanges(sample=0, layer='#0', label='x'),)), 'figure_editor.not_for_bars',
         ('curve', 0, '#0'), 'label'),
        (FigurePatch(figure=FigureChanges(bar_mode='side')), 'figure_editor.invalid', ('figure',), 'bar_mode'),  # pyright: ignore[reportArgumentType]
        (FigurePatch(figure=FigureChanges(bar_width=0)), 'figure_editor.invalid', ('figure',), 'bar_width'),
        (FigurePatch(figure=FigureChanges(bar_width=1.5)), 'figure_editor.invalid', ('figure',), 'bar_width'),
        (FigurePatch(figure=FigureChanges(bar_width=True)), 'figure_editor.invalid', ('figure',), 'bar_width'),
        (FigurePatch(bars=(BarChanges(series='channel', key=9, label='x'),)), 'figure_editor.target_missing',
         ('bar', 'channel', 9), 'label'),
        (FigurePatch(bars=(BarChanges(series='sample', key=0, label='x'),)), 'figure_editor.target_missing',
         ('bar', 'sample', 0), 'label'),
        (FigurePatch(bars=(BarChanges(series='channel', key=1, style=LineStyle()),)),  # pyright: ignore[reportArgumentType]
         'figure_editor.invalid', series, 'style'),
        (FigurePatch(bars=(BarChanges(series='channel', key=1, style=BarStyle(hatch='bad')),)),
         'figure_editor.invalid', series, 'style'),
        (FigurePatch(bars=(BarChanges(series='channel', key=1, label=3),)),  # pyright: ignore[reportArgumentType]
         'figure_editor.text_type', series, 'label'),
    ]:
        with raises_key(PlotlibValueError, key, figure='main', target=target, field=field):
            editor.apply(patch)
    assert editor.patches == ()

    curves = FigureEditor.from_figures(DataPlotter(eis_dataset).plot(), 'main')
    for patch, target, field in [
        (FigurePatch(figure=FigureChanges(bar_mode='stack')), ('figure',), 'bar_mode'),
        (FigurePatch(figure=FigureChanges(bar_width=0.5)), ('figure',), 'bar_width'),
        (FigurePatch(bars=(BarChanges(series='channel', key=1, label='x'),)), series, 'label'),
    ]:
        with raises_key(PlotlibValueError, 'figure_editor.bars_only', figure='main', target=target, field=field):
            curves.apply(patch)
    assert curves.patches == ()


def test_bar_editor_replay_skips_missing_series(eis_dataset):
    """批次换了通道或系列维度后重放旧队列，目标系列不在的修改进跳过清单（series_missing），其余照常生效。"""
    from plotlib.figure_editor import BarChanges, FigureChanges, FigureEditor, FigurePatch, SkippedChange
    from plotlib.plot_spec import BarStyle

    editor = FigureEditor.from_figures(bar_figures(eis_dataset), 'main')
    editor.apply(FigurePatch(figure=FigureChanges(bar_width=0.5),
                             bars=(BarChanges(series='channel', key=2, style=BarStyle(hatch='dot'), label='虚部'),)))
    plotter = DataPlotter(eis_dataset)
    for figures in (plotter.plot_bars(channels=[1], reduce='mean'),
                    plotter.plot_bars(channels=[1, 2], x='channel', series='sample', reduce='mean')):
        replay = FigureEditor.from_figures(figures, 'main', patches=editor.patches).preview()
        assert replay.skipped == (SkippedChange(0, ('bar', 'channel', 2), ('style', 'label'), 'series_missing'),)
        assert {b.width for b in bar_specs(replay.spec)} == {0.5}


def test_bar_editor_draw(eis_dataset):
    """
    重画柱状图，两个后端一致：图例文字写 '' 的系列不进图例；堆叠和柱宽照改后的画；
    Y 轴修改生成回调、接在批次回调之后。
    """
    from plotlib.figure_editor import BarChanges, FigureChanges, FigureEditor, FigurePatch
    from plotlib.plot_spec import AxisStyle

    for backend in BACKENDS:
        figures = bar_figures(eis_dataset, backend=backend)
        editor = FigureEditor.from_figures(figures, 'main')
        editor.apply(FigurePatch(figure=FigureChanges(bar_mode='stack', bar_width=0.5,
                                                      y_axis=AxisStyle(limits=(-100, 100))),
                                 bars=(BarChanges(series='channel', key=1, label=''),)))
        drawn = editor.draw().drawn
        if backend == 'matplotlib':
            legend = [text.get_text() for text in drawn.axes['left'].get_legend().get_texts()]
            widths = {patch.get_width() for container in (drawn.artist(1), drawn.artist(2)) for patch in container}
            layout = None
        else:
            legend = [trace.name for trace in drawn.fig.data if trace.type == 'bar' and trace.showlegend is not False]
            widths = {1 - drawn.fig.layout.bargap}
            layout = drawn.fig.layout.barmode
        assert legend == [figures['main'].spec.curves[1].label], backend
        assert widths == {0.5} and layout in (None, 'relative'), backend
        assert axis_limits(drawn)[1] == (-100, 100), backend


def test_bar_editor_state(eis_dataset):
    """
    柱状图的回填：整张图给出适用的字段（含 bar_mode、bar_width），每个系列给出维度、键、样式和图例文字，
    以及它们是否来自单图修改；没有成员和曲线。
    """
    from plotlib.figure_editor import BarChanges, FieldState, FigureChanges, FigureEditor, FigurePatch
    from plotlib.plot_spec import BarStyle

    figures = bar_figures(eis_dataset, styles={2: BarStyle(hatch='x')}, mode='stack')
    editor = FigureEditor.from_figures(figures, 'main')
    editor.apply(FigurePatch(figure=FigureChanges(bar_width=0.5),
                             bars=(BarChanges(series='channel', key=1, style=BarStyle(color='red'), label=''),)))
    state = editor.state()
    assert set(state.figure) == {'figsize', 'cmap', 'appearance', 'y_axis', 'x_title', 'y_title', 'legend_title',
                                 'name', 'bar_mode', 'bar_width'}
    assert (state.figure['bar_mode'], state.figure['bar_width']) == (FieldState('stack', False), FieldState(0.5, True))
    assert (state.members, state.curves) == ({}, ())
    assert [(b.series, b.key, b.style, b.label) for b in state.bars] == [
        ('channel', 1, FieldState(BarStyle(color='red'), True), FieldState('', True)),
        ('channel', 2, FieldState(BarStyle(hatch='x'), False), FieldState(figures['main'].spec.curves[1].label, False))]


# ══════════════════════════════════════════════
# Plotly 独立页编辑和重新合成
# 多页：编辑非首页，换进容器后重新合成
# ══════════════════════════════════════════════
def plotly_pages(dataset):
    """Plotly 按组分图，三组三页，A、B、C 依次是样品 0、1、2。"""
    groups = Group(dataset, {'A': {'num': [0]}, 'B': {'num': [1]}, 'C': {'num': [2]}})
    return DataPlotter(dataset, groups=groups, backend='plotly').plot(by='group')


def test_page_edit_then_recompose(eis_dataset):
    """
    编辑非首页 B 的成员、行数、图名、图例标题和曲线样式，换进容器后重新合成：
    单页模式各页就是容器里的图，累积模式的合成图带着修改，档位标签和图例标题用 B 的新值；原容器不变。
    """
    from typing import cast

    from plotlib.figure_editor import CurveChanges, FigureChanges, FigureEditor, FigurePatch, MemberChanges
    from plotlib.plot_spec import LineStyle

    figures = plotly_pages(eis_dataset)
    editor = FigureEditor.from_figures(figures, 'B')
    editor.apply(FigurePatch(figure=FigureChanges(members=(1, 0), name='乙', legend_title='第二组'),
                             members=(MemberChanges(sample=1, rows=2),),
                             curves=(CurveChanges(sample=0, layer='#0', style=LineStyle(width=6)),)))
    edited = figures.replaced('B', editor.draw().drawn)

    single = edited.add_page_slider()
    assert single.labels == ('A', '乙', 'C')
    assert [page is drawn.fig for page, drawn in zip(single.figures, edited.values())] == [True] * 3

    stacked = edited.add_page_slider('cumulative')
    fig = stacked.fig
    assert fig is not None and stacked.labels == ('A', '乙', 'C')
    traces = cast(tuple, fig.data)
    assert [(trace.name, len(trace.x)) for trace in traces] == [('S0', 3), ('S1', 2), ('S0', 3), ('S2', 3)]
    width = edited['B'].fig.data[1].line.width              # B 页的样品 0 改了线宽，别的线沿用模板
    assert width is not None and [trace.line.width for trace in traces] == [None, None, width, None]
    steps = fig.to_dict()['layout']['sliders'][0]['steps']
    assert [step['label'] for step in steps] == ['A', '乙', 'C']
    assert steps[1]['args'][1]['legend.title.text'] == '第二组'
    assert [trace.name for trace in figures['B'].fig.data] == ['S1']        # 原容器不变


def test_page_edit_figure_level_blocks_cumulative(eis_dataset):
    """
    整张图层面的修改只能留在单页：改了的页累积合成时报错，列出是哪几页、哪几项设置（第一页为准），
    单页模式照常；清除修改后又能合成。改的是第一页时，列出其余各页。
    每个样品一页（双 Y 轴，三页 0、1、2），编辑第 1 页；改颜色条的那组左轴是颜色映射散点。
    """
    from plotlib.errors import PlotlibValueError
    from plotlib.figure_editor import AppearanceChanges, FigureChanges, FigureEditor, FigurePatch
    from plotlib.plot_spec import AxisStyle, ColorbarStyle, ScatterMap

    plotter = DataPlotter(eis_dataset, backend='plotly')
    plain = plotter.plot([Layer(0, 1), Layer(0, 2, side='right')], by='sample')
    mapped = plotter.plot([Layer(0, 1, kind='scatter', mapping=ScatterMap(color=0)), Layer(0, 2, side='right')],
                          by='sample')
    cases = [('figsize', (5, 3), 'figsize'), ('cmap', 'viridis', 'renderer'),
             ('appearance', AppearanceChanges(font_size=10), 'renderer'),
             ('x_axis', AxisStyle(scale='log'), 'formatters'), ('y_axis', AxisStyle(limits=(0, 100)), 'formatters'),
             ('y2_axis', AxisStyle(limits=(-100, 0)), 'formatters'),
             ('x_title', '频率', 'x_unit'), ('y_title', '实部', 'y_unit'), ('y2_title', '虚部', 'y2_unit'),
             ('colorbar', ColorbarStyle(cmap='magma'), 'colorbar')]
    for name, value, setting in cases:
        figures = mapped if name == 'colorbar' else plain
        editor = FigureEditor.from_figures(figures, 1)
        editor.apply(FigurePatch(figure=FigureChanges(**{name: value})))
        edited = figures.replaced(1, editor.draw().drawn)
        with raises_key(PlotlibValueError, 'figures.page_mismatch', pages=[1], first=0, fields=[setting]):
            edited.add_page_slider('cumulative')
        assert edited.add_page_slider().figures[1] is edited[1].fig, name

        editor.apply(FigurePatch(figure=FigureChanges(**{name: None})))
        assert figures.replaced(1, editor.draw().drawn).add_page_slider('cumulative').fig is not None, name

    editor = FigureEditor.from_figures(plain, 0)
    editor.apply(FigurePatch(figure=FigureChanges(figsize=(5, 3), x_title='频率')))
    with raises_key(PlotlibValueError, 'figures.page_mismatch', pages=[1, 2], first=0,
                    fields=['figsize', 'x_unit']):
        plain.replaced(0, editor.draw().drawn).add_page_slider('cumulative')


# ══════════════════════════════════════════════
# 第三方复验（12-06，第 5、6 步）的回归
# ══════════════════════════════════════════════
def test_editor_bool_targets_are_not_keys(eis_dataset):
    """
    布尔值不是样品号或系列键（True == 1、False == 0，但不能借此命中样品 1、0 或通道 1），
    和 _is_sample、_is_int、html_export 的初始页同一口径：新修改报目标不在，重放旧队列时进跳过清单。
    """
    import numpy as np

    from plotlib.errors import PlotlibValueError
    from plotlib.figure_editor import (BarChanges, CurveChanges, FigureEditor, FigurePatch, MemberChanges,
                                       SkippedChange)

    curves = FigureEditor.from_figures(DataPlotter(eis_dataset).plot(), 'main')
    bars = FigureEditor.from_figures(bar_figures(eis_dataset), 'main')
    for editor, patch, target, field in [
        (curves, FigurePatch(members=(MemberChanges(sample=True, rows=2),)), ('member', True), 'rows'),
        (curves, FigurePatch(members=(MemberChanges(sample=np.bool_(False), color='red'),)),  # pyright: ignore[reportArgumentType]
         ('member', np.bool_(False)), 'color'),
        (curves, FigurePatch(curves=(CurveChanges(sample=False, layer='#0', label='x'),)), ('curve', False, '#0'),
         'label'),
        (bars, FigurePatch(bars=(BarChanges(series='channel', key=True, label='x'),)), ('bar', 'channel', True),
         'label'),
    ]:
        with raises_key(PlotlibValueError, 'figure_editor.target_missing', figure='main', target=target, field=field):
            editor.apply(patch)
    assert curves.patches == bars.patches == ()

    queued = (FigurePatch(bars=(BarChanges(series='channel', key=True, label='x'),)),)
    assert FigureEditor.from_figures(bar_figures(eis_dataset), 'main', patches=queued).preview().skipped == (
        SkippedChange(0, ('bar', 'channel', True), ('label',), 'series_missing'),)
