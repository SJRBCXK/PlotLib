"""验证绘图请求与表单字典之间的双向转换。

用同一设置做往返转换，并和库样式字段核对，以发现新增字段未传递或语义发生改变。
"""

import inspect
from dataclasses import fields, replace

import numpy as np
import pytest

from conftest import write_samples_file
from plotlib import DataPlotter
from plotlib.plot_spec import (AxisStyle, BarStyle, ColorbarStyle, FrameStyle, Layer, LegendStyle, LineStyle,
                               ScatterMap, TickStyle)
from plotlib_gui import view_types
from plotlib_gui.forms import (bar_request, bar_values, compute_request, compute_values, curve_request, curve_values,
                               initial_bar_values, initial_curve_values)
from plotlib_gui.requests import (BarRequest, CombineStep, ComputeRequest, CurveRequest, FormulaRowsStep, FormulaStep,
                                  OperationStep, PerSampleValues, PlotAppearanceSettings, PointOffsets,
                                  ValueRange)
from plotlib_gui.session import Session

FULL_APPEARANCE = PlotAppearanceSettings(
    cmap='viridis', font_family='Times New Roman', font_size=18, font_weight='normal',
    lines=LineStyle(width=2.0, linestyle=(3.0, 5.0), marker='circle', marker_size=6.0, marker_color=(255, 0, 0)),
    frame=FrameStyle(width=1.5, top=False, right=False),
    legend=LegendStyle(position='upper left', font_size=12.0, frame=False, draggable=True),
    ticks=TickStyle(direction='in', length=6.0, minor=True, minor_labels='short', label_font='Arial', label_size=14.0),
    plotrange=100, figsize=(8.0, 6.0), dpi=150.0)


def test_requests_round_trip_through_form_values():
    """规范化的设置 → 表单值 → 设置完全相等；表单值再走一圈也逐键相等。"""
    curves = [
        CurveRequest(dataset_id=1),
        CurveRequest(dataset_id=2, backend='plotly', accumulate=True, legend_title=None, by='group', merge_groups=True,
                     group_scheme='分组方案 2',
                     layers=(Layer(0, 1),
                             Layer(0, 2, kind='scatter', side='right', neglog_y=True,
                                   mapping=ScatterMap(color=1, size=None, size_range=(3.0, 9.0)))),
                     colorbar=ColorbarStyle(cmap='plasma', limits=(None, 5.0), scale='log', title=''),
                     plot_appearance=FULL_APPEARANCE,
                     x_axis=AxisStyle(scale='log', limits=(0.1, 10.0), format='{x:.1f}', scaler=1000.0,
                                      color=(255, 0, 0)),
                     y_axis=AxisStyle(limits=(None, 3.0), color='blue'),
                     y2_axis=AxisStyle(limits=(1.0, 2.0))),
        CurveRequest(dataset_id=3, layers=(Layer(None, None),),                 # 通道用全局默认
                     colorbar=ColorbarStyle(title=None),                          # 标题 None：用列标题
                     y2_axis=AxisStyle(scale='log')),                             # 没有右侧图层也保留右轴设置
        CurveRequest(dataset_id=4, plot_appearance=replace(                       # 字体回退列表：请求里是元组
            FULL_APPEARANCE, font_family=('Times New Roman', 'SimSun'),
            ticks=TickStyle(label_font=('Arial', 'Microsoft YaHei')))),
    ]
    bars = [
        BarRequest(dataset_id=1, reduce='mean'),
        BarRequest(dataset_id=2, channels=(2, 1), x='group', series='channel', group_scheme='对照方案',
                   reduce='median', errors='sem',
                   mode='stack', width=0.5, legend_title='通道',
                   styles=((2, BarStyle(color=(0, 128, 255), edge_width=0.0, hatch='slash')),
                           (1, BarStyle(error_color='black', capsize=3.0))),
                   plot_appearance=FULL_APPEARANCE, y_axis=AxisStyle(limits=(0.0, None))),
        BarRequest(dataset_id=3, x='sample', series='group', reduce=None, errors=None,
                   styles=(('A', BarStyle(color='red')), ('B', BarStyle()))),       # 分组用字符串键；空样式
    ]
    for request in curves:
        values = curve_values(request)
        assert curve_request(values) == request, request
        assert curve_values(curve_request(values)) == values, request
    for request in bars:
        values = bar_values(request)
        assert bar_request(values) == request, request
        assert bar_values(bar_request(values)) == values, request

    # 规范形式本身：None 字段省略、tuple 写成 list、颜色条总是四个键
    values = curve_values(curves[1])
    assert values['x_axis'] == {'scale': 'log', 'limits': [0.1, 10.0], 'format': '{x:.1f}', 'scaler': 1000.0,
                                'color': [255, 0, 0]}
    assert values['colorbar'] == {'cmap': 'plasma', 'limits': [None, 5.0], 'scale': 'log', 'title': ''}
    assert curve_values(curves[0])['colorbar'] == {'cmap': None, 'limits': [None, None], 'scale': None,
                                                    'title': None}
    assert curve_values(curves[0])['plot_appearance'].get('lines') == {}       # 嵌套样式总是给出，可能为空
    assert curve_values(curves[0]).get('accumulate') is False                   # 可省的开关也总是写出
    assert 'group_scheme' in bar_values(bars[0]) and curve_values(curves[0]).get('group_scheme') is None
    old_curve, old_bar = curve_values(curves[1]), bar_values(bars[1])            # 旧表单没有这个键，按 None 处理
    del old_curve['group_scheme'], old_bar['group_scheme']
    assert curve_request(old_curve).group_scheme is None and bar_request(old_bar).group_scheme is None
    assert bar_values(bars[1])['styles'][0] == (2, {'color': [0, 128, 255], 'edge_width': 0.0, 'hatch': 'slash'})


def test_layer_ids_pass_through_forms():
    """
    图层标识在设置与表单值之间原样往返。已有标识写入 ``id``，省略时由 Session 分配。
    ``Layer`` 比较相等时不看标识，所以这里逐个核对标识本身。
    """
    request = CurveRequest(dataset_id=1, layers=(Layer(0, 1, id='L1'), Layer(0, 2), Layer(0, 2, id='L7')))
    values = curve_values(request)
    assert [layer.get('id', '缺') for layer in values['layers']] == ['L1', '缺', 'L7']
    assert [layer.id for layer in curve_request(values).layers] == ['L1', None, 'L7']
    values['layers'][1]['id'] = None                        # 面板写了 None：同样表示交给 Session 分配
    assert [layer.id for layer in curve_request(values).layers] == ['L1', None, 'L7']


def test_figure_patch_from_edit_values():
    """
    单图编辑窗口的局部修改转换成 ``FigurePatch`` 时保留字段语义：
    - 缺键是没改（``_UNSET``），None 是清除单图修改，``''`` 是隐藏；
    - list 转成 tuple；轴和颜色条范围的 ``(None, None)`` 原样保留，表示两端自动，不当成没填；
    - 曲线样式按图层画法选 ``LineStyle`` 或 ``ScatterStyle``（标识不在这批图里时按折线，由编辑器报目标不在）；
      折线的 ``marker='none'`` 和 ``marker_color`` 原样带上；
    - 图的身份和表单值来回转换。
    """
    from plotlib.figure_editor import (AppearanceChanges, BarChanges, CurveChanges, FigureChanges, FigurePatch,
                                       MemberChanges)
    from plotlib.plot_spec import FigureRef, ScatterStyle
    from plotlib_gui.forms import figure_patch, figure_ref, figure_ref_values

    values: view_types.FigureEditPatchValues = {
        'figure': {'name': '新名', 'figsize': (5.0, 3.0), 'cmap': None, 'x_title': '', 'members': (2, 0),
                   'appearance': {'font_size': 10, 'font_family': ['Arial', 'SimSun'], 'lines': {'width': 2.0}},
                   'x_axis': {'limits': (None, None)}, 'y_axis': {'limits': (0.0, None), 'color': [255, 0, 0]},
                   'colorbar': {'limits': (None, None), 'title': ''}},
        'members': [{'sample': 0, 'rows': (2, 8), 'color': [0, 0, 255]}, {'sample': 2, 'rows': None}],
        'curves': [{'sample': 0, 'layer': 'L1', 'style': {'width': 2.0, 'color': 'red'}, 'label': ''},
                   {'sample': 0, 'layer': 'L2', 'style': {'marker': 'square', 'filled': False}},
                   {'sample': 0, 'layer': 'L9', 'style': None},
                   {'sample': 1, 'layer': 'L1', 'style': {'marker': 'none', 'marker_color': [0, 0, 255]}}],
        'bars': [{'series': 'channel', 'key': 1, 'style': {'hatch': 'dot', 'edge_color': [0, 0, 0]}, 'label': None}],
    }
    assert figure_patch(values, {'L1': 'line', 'L2': 'scatter'}) == FigurePatch(
        figure=FigureChanges(name='新名', figsize=(5.0, 3.0), cmap=None, x_title='', members=(2, 0),
                             appearance=AppearanceChanges(font_size=10, font_family=('Arial', 'SimSun'),
                                                          lines=LineStyle(width=2.0)),
                             x_axis=AxisStyle(limits=(None, None)), y_axis=AxisStyle(limits=(0.0, None),
                                                                                     color=(255, 0, 0)),
                             colorbar=ColorbarStyle(limits=(None, None), title='')),
        members=(MemberChanges(sample=0, rows=(2, 8), color=(0, 0, 255)), MemberChanges(sample=2, rows=None)),
        curves=(CurveChanges(sample=0, layer='L1', style=LineStyle(width=2.0, color='red'), label=''),
                CurveChanges(sample=0, layer='L2', style=ScatterStyle(marker='square', filled=False)),
                CurveChanges(sample=0, layer='L9', style=None),
                CurveChanges(sample=1, layer='L1', style=LineStyle(marker='none', marker_color=(0, 0, 255)))),
        bars=(BarChanges(series='channel', key=1, style=BarStyle(hatch='dot', edge_color=(0, 0, 0)), label=None),))
    assert figure_patch({}, {}) == FigurePatch()

    for ref, ref_values in [(FigureRef('merged', 'main'), {'kind': 'merged', 'key': 'main'}),
                            (FigureRef('sample', 0), {'kind': 'sample', 'key': 0})]:
        assert figure_ref_values(ref) == ref_values and figure_ref(ref_values) == ref


def test_panel_values_in_other_forms_convert_the_same():
    """面板发来的值不一定是规范形式：省略的键（含滑块累积）、显式 None、两端都空的范围、tuple，都转成同一个设置。"""
    loose: view_types.CurveFormValues = {
        'dataset': 1, 'backend': 'matplotlib', 'legend_title': 'auto', 'by': 'all', 'merge_groups': False,
        'layers': [{'x': 0, 'y': 1, 'kind': 'line', 'side': 'left', 'neglog_x': False, 'neglog_y': False,
                    'mapping': None}],
        'colorbar': {'cmap': None, 'limits': [None, None], 'scale': None, 'title': None},
        'plot_appearance': {'font_size': None, 'cmap': None, 'figsize': [None, None], 'lines': {'width': None},
                            'frame': {}},
        'x_axis': {'scale': None, 'limits': [None, None], 'color': (255, 0, 0)},
        'y_axis': {'limits': None},
        'y2_axis': {},
    }
    assert curve_request(loose) == CurveRequest(dataset_id=1, x_axis=AxisStyle(color=(255, 0, 0)))


def test_converted_requests_plot(tmp_path):
    """表单值转出的设置能直接交给 Session 画图。"""
    session = Session()
    t = np.arange(5.0)
    samples = {f"S{i}": np.column_stack([t, (i + 1) * t, np.sin(t + i)]).tolist() for i in range(2)}
    dataset_id = session.load(write_samples_file(tmp_path / "a.csv", ["t(s)", "V(V)", "I(A)"], samples), 4)
    requests = [
        CurveRequest(dataset_id=dataset_id, by='sample', plot_appearance=FULL_APPEARANCE,
                     layers=(Layer(0, 1), Layer(0, 2, kind='scatter', side='right',
                                                mapping=ScatterMap(color=1, size_range=(3.0, 9.0))))),
        CurveRequest(dataset_id=dataset_id, plot_appearance=replace(           # 折线的「无」标记和标记颜色
            FULL_APPEARANCE, lines=LineStyle(marker='none', marker_color='red'))),
        BarRequest(dataset_id=dataset_id, channels=(1, 2), reduce='mean', errors='std',
                   styles=((1, BarStyle(color=(0, 128, 255))),)),
    ]
    for request in requests:
        converted = (curve_request(curve_values(request)) if isinstance(request, CurveRequest)
                     else bar_request(bar_values(request)))
        batch_id = session.plot(converted)
        assert session.batches[batch_id].recipe.request == request
        session.delete_batch(batch_id)


def test_initial_form_values():
    """
    首次打开表单的初值：全部字段取库的默认值，只按数据集换掉通道。库的默认通道不在数据集里时取第一个存在的通道，
    曲线的 Y 尽量和 X 不同；曲线首个图层的画法跟着入口。转回设置后等于「库默认值的设置只换掉图层或通道」。
    """
    scenarios = [   # 数据集编号、数据集的通道、曲线首个图层 (X, Y)、柱状图通道
        (3, [0, 1, 2], (0, 1), (1,)),
        (3, [0], (0, 0), (0,)),
        (3, [2, 3], (2, 3), (2,)),
        (None, [], (0, 1), (1,)),       # 没有选中数据集：用库的默认通道
    ]
    for dataset_id, channels, (x, y), bar_channels in scenarios:
        for kind in ('line', 'scatter'):
            curve = initial_curve_values(dataset_id, channels, kind)
            assert curve['dataset'] == dataset_id
            curve['dataset'] = 0        # 没有数据集的初值转不成设置，换一个编号再比
            assert curve_request(curve) == CurveRequest(dataset_id=0, layers=(Layer(x, y, kind=kind),)), (channels, kind)
        bar = initial_bar_values(dataset_id, channels)
        assert bar['dataset'] == dataset_id
        bar['dataset'] = 0
        assert bar_request(bar) == BarRequest(dataset_id=0, channels=bar_channels), channels


def test_invalid_values_raise_value_error():
    """转成设置时：没选数据集、图尺寸只填一边、选项不在库的范围、系列键混用；转回表单时：表单表达不了的设置。"""
    base = curve_values(CurveRequest(dataset_id=1))
    bar = bar_values(BarRequest(dataset_id=1, reduce='mean'))
    to_request = [
        (curve_request, {**base, 'dataset': None}, '还没有选择数据集'),
        (curve_request, {**base, 'plot_appearance': {'figsize': [8.0, None]}}, '图尺寸'),
        (curve_request, {**base, 'by': 'everything'}, 'CurveRequest.by'),
        (curve_request, {**base, 'backend': 'bokeh'}, 'CurveRequest.backend'),
        (curve_request, {**base, 'layers': [{**base['layers'][0], 'kind': 'bar'}]}, 'Layer.kind'),
        (curve_request, {**base, 'x_axis': {'scale': 'loglog'}}, 'AxisStyle.scale'),
        (curve_request, {**base, 'colorbar': {**base['colorbar'], 'scale': 'sqrt'}}, 'ColorbarStyle.scale'),
        (curve_request, {**base, 'plot_appearance': {'ticks': {'direction': 'up'}}}, 'TickStyle.direction'),
        (bar_request, {**bar, 'reduce': 'avg'}, 'BarRequest.reduce'),
        (bar_request, {**bar, 'errors': 'var'}, 'BarRequest.errors'),
        (bar_request, {**bar, 'mode': 'overlay'}, 'BarRequest.mode'),
        (bar_request, {**bar, 'styles': [(1, {}), ('A', {})]}, '系列键'),
        (bar_request, {**bar, 'styles': [(True, {})]}, '系列键'),
    ]
    for convert, values, message in to_request:
        with pytest.raises(ValueError, match=message):
            convert(values)

    to_values = [
        (curve_values, CurveRequest(dataset_id=1, plot_appearance=PlotAppearanceSettings(
            lines=LineStyle(color='red'))), 'LineStyle.color'),
        (bar_values, BarRequest(dataset_id=1, reduce=np.mean), 'Python 函数'),
    ]
    for convert, request, message in to_values:
        with pytest.raises(ValueError, match=message):
            convert(request)


def test_compute_requests_round_trip_through_form_values():
    """计算设置 ↔ 计算表单值：内置计算、单式公式（可带套用通道）、分行公式，样品全部或指定顺序、标题三种写法都原样往返；
    参数、行、输出、套用通道都按填写顺序；单式公式没用 y 时表单不带 each；带通的一对截止频率在表单里是列表、
    存进设置是元组；偏移快照记着的点结果来源也往返；不认识的计算方式报错。
    带层的行、成套方法、X、分组方案名、范围、X 允许误差和所在窗口也原样往返，没有值时表单不写；分组快照不进表单。"""
    requests = [
        ComputeRequest(1, None, OperationStep('normalize', channels=(2, 1))),
        ComputeRequest(2, (3, 0), OperationStep('smooth', channels=(1,), params=(('window', 7),)), title='V 平滑'),
        ComputeRequest(3, None, OperationStep('derivative', channels=(1,), x=0), title=''),
        ComputeRequest(4, (1,), FormulaStep('c1 / max(c1)')),
        ComputeRequest(5, None, FormulaStep('y - first(y)', each=(2, 1))),
        ComputeRequest(6, (0,), FormulaRowsStep((('base', 'first(c1)'), ('d', 'c1 - base')), ('d', 'base')), title=''),
        ComputeRequest(7, None, FormulaRowsStep((('d', 'y - first(y)'),), ('d',), each=(1,))),
        ComputeRequest(8, None, OperationStep('filter', channels=(1,), x=0,
                                              params=(('kind', 'bandpass'), ('cutoff', (5.0, 60.0))))),
        ComputeRequest(9, None, OperationStep('slice_x', channels=(1, 2), x=0, params=(
            ('span', (0.0, None)), ('offset', PointOffsets(3, 1)), ('align', True)))),
        ComputeRequest(10, (0, 1), OperationStep('slice_x', channels=(1,), x='index', params=(
            ('span', None), ('offset', PerSampleValues(((0, 0.5), (1, None))))))),
        ComputeRequest(11, None, OperationStep('slice_x', channels=(2,), x=0, params=(
            ('offset', PerSampleValues(((0, 0.5),), source=PointOffsets(3, 2))),))),
        ComputeRequest(12, None, FormulaRowsStep((('p', 'max(y)'), ('d', 'g.s1.p - g.s0.p', 'group')), ('d',), each=(1,)),
                       x='index', group_scheme='方案'),
        ComputeRequest(13, None, CombineStep((2, 1), 'x_at_max', feed='std', keep=('within', 'value'),
                                             within=('summary', (('stats', ('mean', 'std')),)),
                                             between=('pair', (('compare', 1), ('reference', 0), ('how', 'ratio')))),
                       x=0, group_scheme='方案'),
        ComputeRequest(15, None, FormulaRowsStep((('d', 'c1 - s0.c1'),), ('d',)), x=0, range=ValueRange('x', 0.5, None),
                       x_tolerance=0, scope='among'),
        ComputeRequest(14, (3, 1), CombineStep((1,), 'max', among=('reference', (('reference', 3), ('how', 'diff'))))),
    ]
    for request in requests:
        values = compute_values(request)
        assert compute_request(values) == request
    # 裁行：范围两端可空；偏移的引用和按样品快照各有表单写法，None 表示那个样品没检出
    assert compute_values(requests[8])['step']['params'] == {     # type: ignore[typeddict-item]
        'span': [0.0, None], 'offset': {'kind': 'points', 'dataset': 3, 'channel': 1}, 'align': True}
    assert compute_values(requests[9])['step']['params'] == {     # type: ignore[typeddict-item]
        'span': None, 'offset': {'kind': 'by_sample', 'values': [[0, 0.5], [1, None]]}}
    assert compute_values(requests[10])['step']['params'] == {'offset': {    # type: ignore[typeddict-item]
        'kind': 'by_sample', 'values': [[0, 0.5]], 'source': {'kind': 'points', 'dataset': 3, 'channel': 2}}}
    slicing = compute_values(requests[8])
    for offset in ({'kind': 'nearest', 'dataset': 3, 'channel': 1}, {'kind': 'points', 'dataset': 3},
                   {'kind': 'by_sample', 'values': [[0, 1.0]], 'source': {'kind': 'points', 'dataset': 3}}):
        with pytest.raises(ValueError, match='offset'):
            compute_request({**slicing, 'step': {**slicing['step'], 'params': {'offset': offset}}})  # type: ignore[typeddict-item]
    bandpass = compute_values(requests[7])['step']
    assert bandpass['params']['cutoff'] == [5.0, 60.0]  # type: ignore[typeddict-item]  # 表单里是列表
    stored = compute_request({**compute_values(requests[7]), 'step': {**bandpass, 'params': {'cutoff': [1.0, 2.0]}}})  # type: ignore[typeddict-item]
    assert isinstance(stored.step, OperationStep) and stored.step.params == (('cutoff', (1.0, 2.0)),)   # 存成元组
    assert compute_values(requests[1]) == {
        'dataset': 2, 'samples': [3, 0], 'title': 'V 平滑',
        'step': {'kind': 'operation', 'name': 'smooth', 'channels': [1], 'x': None, 'params': {'window': 7}}}
    assert compute_values(requests[3])['step'] == {'kind': 'formula', 'text': 'c1 / max(c1)'}
    assert compute_values(requests[4])['step'] == {'kind': 'formula', 'text': 'y - first(y)', 'each': [2, 1]}
    assert compute_values(requests[5])['step'] == {'kind': 'formula_rows', 'rows': [('base', 'first(c1)'),
                                                                                    ('d', 'c1 - base')],
                                                   'outputs': ['d', 'base'], 'each': None}
    assert compute_values(requests[6])['step']['each'] == [1]  # type: ignore[typeddict-item]
    assert compute_values(requests[12]) == {
        'dataset': 13, 'samples': None, 'title': None, 'x': 0, 'group_scheme': '方案',
        'step': {'kind': 'combine', 'channels': [2, 1], 'value': 'x_at_max', 'among': None,
                 'within': {'name': 'summary', 'params': {'stats': ['mean', 'std']}},
                 'between': {'name': 'pair', 'params': {'compare': 1, 'reference': 0, 'how': 'ratio'}},
                 'feed': 'std', 'keep': ['within', 'value']}}
    assert compute_values(requests[13]).get('range') == {'by': 'x', 'low': 0.5, 'high': None}
    assert not {'x', 'group_scheme', 'range', 'x_tolerance', 'scope'} & set(compute_values(requests[14]))
    unlimited = {**compute_values(requests[13]), 'range': {'by': 'x', 'low': None, 'high': None}}
    assert compute_request(unlimited).range is None             # type: ignore[arg-type]  # 两端都没填就是不限
    assert compute_request(compute_values(replace(requests[12], groups=(('A', (0, 1)),)))) == requests[12]
    values = compute_values(requests[0])
    with pytest.raises(ValueError, match='kind'):
        compute_request({**values, 'step': {**values['step'], 'kind': 'script'}})  # type: ignore[typeddict-item]


def test_form_types_match_library_fields():
    """防漂移：表单字典的键 = 库的字段 − 界面不开放的字段；库加了或改了字段，这里当场失败，由前后端决定是否开放。"""
    pairs = [
        (view_types.AxisValues, AxisStyle, set()),
        (view_types.LineValues, LineStyle, {'color'}),            # 界面按样品、分组配色，不给单条线指定颜色
        (view_types.FrameValues, FrameStyle, set()),
        (view_types.LegendValues, LegendStyle, set()),
        (view_types.TickValues, TickStyle, set()),
        (view_types.BarStyleValues, BarStyle, set()),
        (view_types.ColorbarValues, ColorbarStyle, set()),
        (view_types.ScatterMapValues, ScatterMap, set()),
        (view_types.LayerValues, Layer, set()),
        (view_types.AppearanceValues, PlotAppearanceSettings, set()),
    ]
    for values_type, cls, excluded in pairs:
        assert keys(values_type) == {f.name for f in fields(cls)} - excluded, values_type.__name__

    # 表单顶层：dataset 对应 dataset_id，其余同名
    for values_type, cls in [(view_types.CurveFormValues, CurveRequest), (view_types.BarFormValues, BarRequest)]:
        renamed = {'dataset_id' if key == 'dataset' else key for key in keys(values_type)}
        assert renamed == {f.name for f in fields(cls)}, values_type.__name__

    # 计算步骤：表单 = 请求字段 + 区分种类的 kind
    for values_type, cls in [(view_types.OperationComputeValues, OperationStep),
                             (view_types.FormulaComputeValues, FormulaStep),
                             (view_types.FormulaRowsComputeValues, FormulaRowsStep),
                             (view_types.CombineComputeValues, CombineStep)]:
        assert keys(values_type) - {'kind'} == {f.name for f in fields(cls)}, values_type.__name__
    assert keys(view_types.ComputeFormValues) == ({f.name for f in fields(ComputeRequest)} - {'dataset_id', 'groups'}
                                                  | {'dataset'})        # 分组快照由 Session 填，不进表单

    # 外观设置 = DataPlotter 的构造参数 − 数据集、分组、两个默认通道、后端
    params = set(inspect.signature(DataPlotter).parameters) - {'dataset', 'groups', 'channel_x', 'channel_y', 'backend'}
    assert {f.name for f in fields(PlotAppearanceSettings)} == params


def keys(typed_dict: type) -> set[str]:
    """TypedDict 的全部键（必填和可省，含继承来的）。"""
    return set(typed_dict.__required_keys__) | set(typed_dict.__optional_keys__)
