"""在表单字典与可提交的绘图设置之间转换。

保存在会话里的请求使用库样式类型，面板只收发普通 Python 数据。转换时统一检查选项并处理可省略的样式字段。

两个方向：

- ``curve_request`` / ``bar_request``：用户点「绘制」时，把表单的值转成设置，交给 ``Session.plot``；
- ``curve_values`` / ``bar_values``：重开设置窗口时，把设置转回表单的值，交给表单的 ``set_values`` 回填；
- ``initial_curve_values`` / ``initial_bar_values``：首次打开、没有设置可以回填时，按库的默认值和数据集的通道给出完整的值；
- ``figure_patch``、``figure_ref``：单图编辑窗口提交的局部修改和图的身份 → 库的 ``FigurePatch``、``FigureRef``
  （回填方向在 ``views.figure_edit_view``）；
- ``compute_request`` / ``compute_values``：计算窗口的表单值 ↔ 计算设置（``ComputeRequest``），交给
  ``Session.preview_compute``、``Session.compute_dataset``。

嵌套样式（坐标轴、线、边框、图例、刻度、柱样式）的键与库样式类的字段同名，用一对通用函数按字段名转换
（``_style`` / ``_style_values``），只有几处特例手写。字段名是否一致由 ``tests/gui/test_gui_forms.py`` 的防漂移测试保证。

规范形式（``…_values`` 产出的样子）：

- 嵌套样式里为 None 的字段省略；颜色、线型、范围等 tuple 写成 list；
- 颜色条总是四个键，范围为 None 时写成 ``[None, None]``；顶层可省的 ``accumulate`` 也总是写出；
- 反过来转成设置时，省略和 None 同样处理，list 转回 tuple，两端都空的范围视为没填；省略 ``accumulate`` 按关闭处理。

所以「规范化的设置 → 表单值 → 设置」完全相等。表单表达不了的设置（如线的单独颜色、回调型汇总）转回表单值时报错，
不悄悄丢掉。

Raises
------
ValueError
    转成设置时：没选数据集、图尺寸只填一边、选项不在库允许的范围、柱样式的系列键混用整数和字符串；
    转回表单值时：设置里有表单表达不了的内容。
"""

from collections.abc import Mapping, Sequence
from dataclasses import fields, replace
from types import UnionType
from typing import Any, Literal, TypeAliasType, Union, cast, get_args, get_origin, get_type_hints

from plotlib.combine import CombineValue
from plotlib.editdataset import edit_operations
from plotlib.figure_editor import (AppearanceChanges, BarChanges, CurveChanges, FigureChanges, FigurePatch,
                                   MemberChanges)
from plotlib.plot_spec import (AxisStyle, BarStyle, ColorbarStyle, CurveKind, FigureRef, FrameStyle, Layer,
                               LegendStyle, LineStyle, ScatterMap, ScatterStyle, TickStyle)

from .editdataset import (DatasetSnapshot, EditOperation, EditStep, FromDataset, RowBound, RowsFromPoints, RowsSnapshot,
                          edit_operation)
from .errors import DesktopValueError
from .requests import (BarRequest, CombineStep, ComputeRequest, ComputeStep, CurveRequest, FormulaRowsStep,
                       FormulaStep, MethodSetting, OperationStep, PerSampleValues, PlotAppearanceSettings, PointOffsets,
                       ValueRange)
from .view_types import (AppearanceValues, AxisValues, BarFormValues, BarSeriesStyleEntry, BarStyleValues,
                         ColorbarValues, CombineComputeValues, CombineMethodValues, ComputeFormValues,
                         ComputeParameterValue, CurveFormValues, FormulaComputeValues,
                         FormulaRowsComputeValues, OperationComputeValues, FigureEditPatchValues, FigureKindValue, FigureRefValues,
                         LayerValues, ScatterMapValues, EditFormValues, EditRowBound, EditRowsSnapshot,
                         ValueRangeValues)

# 表单不开放的字段：设置里有值时转不回表单（界面按样品和分组配色，不给单条线指定颜色）
_EXCLUDED: dict[type, frozenset[str]] = {LineStyle: frozenset({'color'})}


# ============================================================================
# 曲线图
# ============================================================================

def curve_request(values: CurveFormValues) -> CurveRequest:
    """曲线图表单的值 → 曲线图设置。"""
    return _build(CurveRequest, {
        'dataset_id': _dataset_id(values['dataset']),
        'backend': values['backend'],
        'legend_title': values['legend_title'],
        'by': values['by'],
        'group_scheme': values.get('group_scheme'),          # 可省：旧表单值没有这个键，按 None 处理
        'merge_groups': values['merge_groups'],
        'accumulate': values.get('accumulate', False),      # 可省：旧表单值没有这个键，按关闭处理
        'layers': tuple(_layer(layer) for layer in values['layers']),
        'colorbar': _colorbar(values['colorbar']),
        'plot_appearance': _appearance(values['plot_appearance']),
        'x_axis': _style(AxisStyle, values['x_axis']),
        'y_axis': _style(AxisStyle, values['y_axis']),
        'y2_axis': _style(AxisStyle, values['y2_axis']),
    })


def curve_values(request: CurveRequest) -> CurveFormValues:
    """曲线图设置 → 曲线图表单的值（规范形式）。"""
    return {
        'dataset': request.dataset_id,
        'backend': request.backend,
        'legend_title': request.legend_title,
        'by': request.by,
        'group_scheme': request.group_scheme,
        'merge_groups': request.merge_groups,
        'accumulate': request.accumulate,
        'layers': [_layer_values(layer) for layer in request.layers],
        'colorbar': _colorbar_values(request.colorbar),
        'plot_appearance': _appearance_values(request.plot_appearance),
        'x_axis': cast(AxisValues, _style_values(request.x_axis)),
        'y_axis': cast(AxisValues, _style_values(request.y_axis)),
        'y2_axis': cast(AxisValues, _style_values(request.y2_axis)),
    }


def _layer(values: LayerValues) -> Layer:
    """表单的图层值 → ``Layer``；标识原样带上，缺省或 None 留给 Session 分配。"""
    mapping = values['mapping']
    return _build(Layer, {
        'x': values['x'], 'y': values['y'], 'kind': values['kind'], 'side': values['side'],
        'neglog_x': values['neglog_x'], 'neglog_y': values['neglog_y'],
        'mapping': None if mapping is None else _build(ScatterMap, {
            'color': mapping['color'], 'size': mapping['size'], 'size_range': tuple(mapping['size_range'])}),
        'id': values.get('id'),
    })


def _layer_values(layer: Layer) -> LayerValues:
    """``Layer`` → 表单的图层值；有标识时写进 ``id``（表单原样带着、不显示），没有就不写这个键。"""
    mapping: ScatterMapValues | None = None
    if layer.mapping is not None:
        mapping = {'color': layer.mapping.color, 'size': layer.mapping.size,
                   'size_range': list(layer.mapping.size_range)}
    values: LayerValues = {'x': layer.x, 'y': layer.y, 'kind': layer.kind, 'side': layer.side,
                           'neglog_x': layer.neglog_x, 'neglog_y': layer.neglog_y, 'mapping': mapping}
    if layer.id is not None:
        values['id'] = layer.id
    return values


def _colorbar(values: ColorbarValues) -> ColorbarStyle:
    # 不走通用的 _style：title 的 None（用列标题）和 ''（隐藏）含义不同，两个都要原样保留
    return _build(ColorbarStyle, {'cmap': values['cmap'], 'limits': _pair(values['limits']),
                                  'scale': values['scale'], 'title': values['title']})


def _colorbar_values(colorbar: ColorbarStyle) -> ColorbarValues:
    return {'cmap': colorbar.cmap, 'limits': list(colorbar.limits) if colorbar.limits else [None, None],
            'scale': colorbar.scale, 'title': colorbar.title}


# ============================================================================
# 柱状图
# ============================================================================

def bar_request(values: BarFormValues) -> BarRequest:
    """柱状图表单的值 → 柱状图设置。"""
    return _build(BarRequest, {
        'dataset_id': _dataset_id(values['dataset']),
        'backend': values['backend'],
        'legend_title': values['legend_title'],
        'channels': tuple(values['channels']),
        'x': values['x'],
        'series': values['series'],
        'group_scheme': values.get('group_scheme'),     # 可省：旧表单值没有这个键，按 None 处理
        'reduce': values['reduce'],
        'errors': values['errors'],
        'mode': values['mode'],
        'width': values['width'],
        'styles': _bar_styles(values['styles']),
        'plot_appearance': _appearance(values['plot_appearance']),
        'y_axis': _style(AxisStyle, values['y_axis']),
    })


def bar_values(request: BarRequest) -> BarFormValues:
    """柱状图设置 → 柱状图表单的值（规范形式）。"""
    if callable(request.reduce):
        raise DesktopValueError('error.form.reducer_callable')
    styles: list[BarSeriesStyleEntry] = [(key, cast(BarStyleValues, _style_values(style)))
                                         for key, style in request.styles]
    return {
        'dataset': request.dataset_id,
        'backend': request.backend,
        'legend_title': request.legend_title,
        'channels': list(request.channels),
        'x': request.x,
        'series': request.series,
        'group_scheme': request.group_scheme,
        'reduce': request.reduce,
        'errors': request.errors,
        'mode': request.mode,
        'width': request.width,
        'styles': styles,
        'plot_appearance': _appearance_values(request.plot_appearance),
        'y_axis': cast(AxisValues, _style_values(request.y_axis)),
    }


def _bar_styles(entries: list[BarSeriesStyleEntry]) -> tuple[tuple[int, BarStyle], ...] | tuple[tuple[str, BarStyle], ...]:
    pairs = tuple((key, _style(BarStyle, style)) for key, style in entries)
    keys = [key for key, _ in pairs]
    # bool 是 int 的子类，单独排除
    if all(isinstance(key, int) and not isinstance(key, bool) for key in keys):
        return cast(tuple[tuple[int, BarStyle], ...], pairs)
    if all(isinstance(key, str) for key in keys):
        return cast(tuple[tuple[str, BarStyle], ...], pairs)
    raise ValueError(f"柱样式的系列键要么全是整数（样品、通道），要么全是字符串（分组），不能混用：{keys}")


# ============================================================================
# 单图编辑：表单局部修改转为内核补丁
# ============================================================================

def figure_ref(values: FigureRefValues) -> FigureRef:
    """图的身份：表单值 → ``FigureRef``。"""
    return FigureRef(values['kind'], values['key'])


def figure_ref_values(ref: FigureRef) -> FigureRefValues:
    """图的身份：``FigureRef`` → 表单值。"""
    return {'kind': cast(FigureKindValue, ref.kind), 'key': ref.key}


def figure_patch(values: FigureEditPatchValues, layer_kinds: Mapping[str, CurveKind]) -> FigurePatch:
    """
    单图编辑窗口提交的局部修改 → ``FigurePatch``。

    缺键沿用已有修改，``None`` 清除整个字段的单图覆盖，文字字段传 ``''`` 表示隐藏。
    轴和颜色条范围按二元组传递，保留 ``(None, None)`` 的双端自动语义。
    曲线样式按 *layer_kinds* （``{图层标识: 画法}``）选 ``LineStyle`` 或 ``ScatterStyle``；标识不在里面时按折线，
    由编辑器报目标不在。值合不合法由编辑器校验。
    """
    figure = cast(Mapping[str, Any], values.get('figure', {}))
    changes = {name: _figure_change(name, value) for name, value in figure.items()}
    return FigurePatch(
        figure=FigureChanges(**changes),
        members=tuple(MemberChanges(sample=member['sample'],
                                    **{name: _tuplify_all(value) for name, value in member.items() if name != 'sample'})
                      for member in values.get('members', [])),
        curves=tuple(CurveChanges(sample=curve['sample'], layer=curve['layer'],
                                  **_edit_target(curve, ScatterStyle if layer_kinds.get(curve['layer']) == 'scatter'
                                                 else LineStyle))
                     for curve in values.get('curves', [])),
        bars=tuple(BarChanges(series=bar['series'], key=bar['key'], **_edit_target(bar, BarStyle))
                   for bar in values.get('bars', [])),
    )


_FIGURE_STYLES: dict[str, type] = {'x_axis': AxisStyle, 'y_axis': AxisStyle, 'y2_axis': AxisStyle,
                                   'colorbar': ColorbarStyle}


def _figure_change(name: str, value: Any) -> Any:
    """整张图的一个字段：None 照传（清除）；轴、颜色条、外观换成库的对象；其余 list 转 tuple。"""
    if value is None:
        return None
    if name in _FIGURE_STYLES:
        return _edit_style(_FIGURE_STYLES[name], value)
    if name == 'appearance':
        return AppearanceChanges(**{key: _style(_NESTED_APPEARANCE[key], item) if key in _NESTED_APPEARANCE
                                    else _tuplify_all(item) for key, item in value.items() if item is not None})
    return _tuplify_all(value)


def _edit_target(change: Mapping[str, Any], style_type: type) -> dict[str, Any]:
    """成员以外的目标（曲线、柱系列）写了的 ``style``、``label``：样式换成 *style_type*，None 照传。"""
    result: dict[str, Any] = {}
    if 'style' in change:
        result['style'] = None if change['style'] is None else _edit_style(style_type, change['style'])
    if 'label' in change:
        result['label'] = change['label']
    return result


def _edit_style[S](cls: type[S], values: Mapping[str, Any]) -> S:
    """单图修改里的样式字典 → 样式对象：只收写了的字段，list 和 tuple 原样转成 tuple（两端都空的范围也保留）。"""
    return _build(cls, {name: _tuplify_all(value) for name, value in values.items() if value is not None})


def _tuplify_all(value: Any) -> Any:
    """list → tuple，tuple 原样；和 `_tuplify` 不同，两端都空的范围也保留成 ``(None, None)``。"""
    return tuple(value) if isinstance(value, list) else value


# ============================================================================
# 计算窗口的草稿与会话请求
# ============================================================================

def compute_request(values: ComputeFormValues) -> ComputeRequest:
    """将草稿转为计算请求，保留样品、通道、参数、公式各行、输出和套用通道的顺序。

    公式原文原样带入，行带不带「层」也照原样。None 表示全部样品、自动标题或没有套用通道，空标题由空字符串表示。
    公式和成套方法用的 X、分组方案名、范围、X 允许误差和所在窗口可以省略，省略按 None 处理；分组的成员由 Session 计算时填。
    参数里的列表（如带通的一对截止频率）存成元组，设置保持不可变。
    这里只转换数据结构，参数值和公式在计算时校验。
    """
    step = values['step']
    computed: ComputeStep
    if step['kind'] == 'operation':
        computed = OperationStep(name=step['name'], channels=tuple(step['channels']), x=step['x'],
                                 params=tuple((name, _step_param(name, value)) for name, value in step['params'].items()))
    elif step['kind'] == 'formula':
        each = step.get('each')
        computed = FormulaStep(text=step['text'], each=None if each is None else tuple(each))
    elif step['kind'] == 'formula_rows':
        computed = FormulaRowsStep(rows=tuple(step['rows']),
                                   outputs=tuple(step['outputs']),
                                   each=None if step['each'] is None else tuple(step['each']))
    elif step['kind'] == 'combine':
        computed = CombineStep(channels=tuple(step['channels']), value=cast(CombineValue, step['value']),
                               among=_method(step['among']), within=_method(step['within']),
                               between=_method(step['between']), feed=step['feed'], keep=tuple(step['keep']))
    else:
        raise DesktopValueError('error.form.option_invalid', field='ComputeFormValues.step.kind',
                                value=step['kind'], choices="'operation', 'formula', 'formula_rows', 'combine'")
    samples = values['samples']
    return ComputeRequest(dataset_id=values['dataset'], samples=None if samples is None else tuple(samples),
                          step=computed, title=values['title'], x=values.get('x'),
                          group_scheme=values.get('group_scheme'), range=value_range(values.get('range')),
                          x_tolerance=values.get('x_tolerance'), scope=values.get('scope'))


def compute_values(request: ComputeRequest) -> ComputeFormValues:
    """从已记录的计算请求恢复界面草稿，保留自动标题与显式空标题的区别；单式公式没有套用通道时不带 ``each``；
    参数里的元组转回列表。X、分组方案名、范围、X 允许误差和所在窗口有值才写。分组的成员快照不进表单：重新提交时按方案那时的成员计算。"""
    step = request.step
    form_step: OperationComputeValues | FormulaComputeValues | FormulaRowsComputeValues | CombineComputeValues
    if isinstance(step, OperationStep):
        form_step = {'kind': 'operation', 'name': step.name, 'channels': list(step.channels), 'x': step.x,
                     'params': {name: _form_param(value) for name, value in step.params}}
    elif isinstance(step, FormulaStep):
        form_step = {'kind': 'formula', 'text': step.text}
        if step.each is not None:
            form_step['each'] = list(step.each)
    elif isinstance(step, CombineStep):
        form_step = {'kind': 'combine', 'channels': list(step.channels), 'value': step.value,
                     'among': _method_values(step.among), 'within': _method_values(step.within),
                     'between': _method_values(step.between), 'feed': step.feed, 'keep': list(step.keep)}
    else:
        form_step = {'kind': 'formula_rows', 'rows': list(step.rows), 'outputs': list(step.outputs),
                     'each': None if step.each is None else list(step.each)}
    values: ComputeFormValues = {'dataset': request.dataset_id, 'step': form_step, 'title': request.title,
                                 'samples': None if request.samples is None else list(request.samples)}
    if request.x is not None:
        values['x'] = request.x
    if request.group_scheme is not None:
        values['group_scheme'] = request.group_scheme
    if request.range is not None:
        values['range'] = {'by': request.range.by, 'low': request.range.low, 'high': request.range.high}
    if request.x_tolerance is not None:
        values['x_tolerance'] = request.x_tolerance
    if request.scope is not None:
        values['scope'] = request.scope
    return values


def value_range(values: ValueRangeValues | None) -> ValueRange | None:
    """范围的表单值 → 设置；两端都没填时是不限定，返回 None。"""
    if values is None or (values['low'] is None and values['high'] is None):
        return None
    if values['by'] not in ('index', 'x', 'y'):
        raise DesktopValueError('error.form.option_invalid', field='ValueRangeValues.by', value=values['by'],
                                choices="'index', 'x', 'y'")
    return ValueRange(values['by'], values['low'], values['high'])


def _method(values: CombineMethodValues | None) -> MethodSetting | None:
    """一段成套方法的表单值 → 设置：参数按表单顺序，多选的列表存成元组。"""
    if values is None:
        return None
    return values['name'], tuple((name, tuple(value) if isinstance(value, list) else value)
                                 for name, value in values['params'].items())


def _method_values(setting: MethodSetting | None) -> CombineMethodValues | None:
    """`_method` 的反方向。"""
    if setting is None:
        return None
    return {'name': setting[0], 'params': {name: list(value) if isinstance(value, tuple) else value
                                           for name, value in setting[1]}}


def _step_param(name: str, value: ComputeParameterValue) -> Any:
    """表单里的一个计算参数 → 设置里的值：列表存成元组；裁行偏移的两种字典换成 `PointOffsets`、`PerSampleValues`。"""
    if isinstance(value, list):
        return tuple(value)
    if not isinstance(value, dict):
        return value
    kind = value.get('kind')
    if kind == 'points' and {'dataset', 'channel'} <= value.keys():
        return PointOffsets(dataset_id=value['dataset'], channel=value['channel'])     # type: ignore[typeddict-item]
    if kind == 'by_sample' and 'values' in value:
        source = value.get('source')                    # 快照的来源只用于显示，写法同从点结果取
        if source is not None:
            source = _step_param(name, source)          # type: ignore[arg-type]
            if not isinstance(source, PointOffsets):
                raise DesktopValueError('error.form.option_invalid', field=f'OperationComputeValues.params.{name}',
                                        value=value, choices="{'kind': 'points', 'dataset', 'channel'}")
        return PerSampleValues(tuple((int(sample), None if item is None else float(item))   # type: ignore[arg-type]
                                     for sample, item in value['values']),             # type: ignore[typeddict-item]
                               source=source)
    raise DesktopValueError('error.form.option_invalid', field=f'OperationComputeValues.params.{name}',
                            value=value, choices="{'kind': 'points', 'dataset', 'channel'}, "
                                                 "{'kind': 'by_sample', 'values'}")


def _form_param(value: Any) -> ComputeParameterValue:
    """设置里的一个计算参数 → 表单值：元组转回列表，`PointOffsets`、`PerSampleValues` 转回对应的字典。"""
    if isinstance(value, PointOffsets):
        return {'kind': 'points', 'dataset': value.dataset_id, 'channel': value.channel}
    if isinstance(value, PerSampleValues):
        snapshot: ComputeParameterValue = {'kind': 'by_sample', 'values': [[sample, item] for sample, item in value.values]}
        if value.source is not None:
            snapshot['source'] = _form_param(value.source)     # type: ignore[typeddict-item]
        return snapshot
    return list(value) if isinstance(value, tuple) else value


# ============================================================================
# 首次打开的初值
# ============================================================================

def edit_step(values: EditFormValues) -> EditStep:
    """
    将登记式处理表单转换为草稿中的 `EditOperation`。

    ``values`` 包含 ``operation`` 类型、登记名和界面参数，按登记参数类型转换，见 `operation_step`。
    其他类型会触发 ``error.form.option_invalid``。整表提交通过 ``DatasetDraft.finish_table_edit`` 独立处理。
    """
    if values['kind'] != 'operation':
        raise DesktopValueError('error.form.option_invalid', field='EditFormValues.kind', value=values['kind'],
                                choices="'operation'")
    return operation_step(values['name'], values['params'])


def operation_step(name: str, params: Mapping[str, Any]) -> EditOperation:
    """
    将登记式处理参数转换为库函数使用的坐标及冻结引用。

    表单里的行号采用一基闭区间。``row_start`` 的第 r 行转换为 r - 1，``row_end`` 的
    第 r 行换成半开终点 r，``row_ranges`` 的第 a～b 行换成 ``(a - 1, b)``，按通道给定的行号同样换算（None 不变）。
    边界写 ``unbounded`` 是 None，``points`` 换成 `RowsFromPoints`（终点含点所在的行，``offset=1``），``snapshot``
    换成 `RowsSnapshot`；``dataset`` 类型的数据集编号换成 `FromDataset`。行号不是从 1 起的整数
    （``error.form.row_number``）、删行范围写错或倒过来（``error.form.row_range``）在这里报错；不认识的登记名或
    参数名报 ``error.form.option_invalid``；别的参数原样交给库在应用时检查。
    """
    spec = edit_operations().get(name)
    if spec is None:
        raise DesktopValueError('error.form.option_invalid', field='EditOperation.name', value=name,
                                choices=', '.join(edit_operations()))
    types = {parameter.name: parameter.type for parameter in spec.parameters}
    return edit_operation(name, **{key: _edit_library_param(types.get(key), value) for key, value in params.items()})


def _edit_library_param(kind: str | None, value: Any) -> Any:
    """一个表单参数 → 库的写法：只有行号类型要换算（见 `operation_step`），别的原样。"""
    if kind == 'row_start':
        return _edit_bound(value, end=False)
    if kind == 'row_end':
        return _edit_bound(value, end=True)
    if kind == 'row_ranges':
        return tuple(_library_range(item) for item in value)
    return value


def edit_param_value(kind: str, value: Any) -> Any:
    """
    将库参数值转换为表单值，用于登记表默认值投影及参数回填。

    与 `operation_step` 的输入转换对应：行号恢复为一基闭区间，冻结的序列和映射还原为列表或字典，
    拼接的数据集引用还原为会话编号。
    """
    if kind == 'row_start':
        return _edit_bound_values(value, end=False)
    if kind == 'row_end':
        return _edit_bound_values(value, end=True)
    if kind == 'row_ranges':
        return [(start + 1, end) for start, end in value]
    if kind in ('channel_texts', 'sample_texts'):
        return dict(value)
    if isinstance(value, (FromDataset, DatasetSnapshot)):
        return value.dataset_id
    if isinstance(value, tuple):
        return list(value)
    return value


def _edit_bound(values: EditRowBound, *, end: bool) -> RowBound:
    """裁行边界的表单值 → 步骤里的写法，按界面口径换算；*end* 区分起点、终点（见 `edit_step`）。"""
    if values['kind'] == 'unbounded':
        return None
    offset = 1 if end else 0                        # 终点含点所在的行
    if values['kind'] == 'row':
        return _library_row(values['row'], end=end)
    if values['kind'] == 'points':
        return RowsFromPoints(dataset_id=values['dataset'], channel=values['channel'], offset=offset)
    if values['kind'] != 'snapshot':
        raise DesktopValueError('error.form.option_invalid', field='EditRowBound.kind', value=values['kind'],
                                choices="'unbounded', 'row', 'points', 'snapshot'")
    source = values.get('source')
    rows = values['values'].items()
    return RowsSnapshot(values=tuple((key, None if row is None else _library_row(row, end=end)) for key, row in rows),
                        source=None if source is None else RowsFromPoints(source['dataset'], source['channel'],
                                                                          offset=offset))


def _edit_bound_values(bound: RowBound, *, end: bool) -> EditRowBound:
    """`_edit_bound` 的反方向：换回界面口径，点结果引用的 ``offset`` 不进表单。"""
    if bound is None:
        return {'kind': 'unbounded'}
    if isinstance(bound, RowsFromPoints):
        return {'kind': 'points', 'dataset': bound.dataset_id, 'channel': bound.channel}
    shift = 0 if end else 1                         # 起点换回从 1 数；半开终点就是两头都含的界面终点
    if isinstance(bound, RowsSnapshot):
        snapshot: EditRowsSnapshot = {'kind': 'snapshot',
                                      'values': {key: None if row is None else row + shift for key, row in bound.values}}
        if bound.source is not None:
            snapshot['source'] = {'kind': 'points', 'dataset': bound.source.dataset_id, 'channel': bound.source.channel}
        return snapshot
    return {'kind': 'row', 'row': bound + shift}


def _library_row(row: object, *, end: bool) -> int:
    """表单的一个行号（从 1 数、两头都含）→ 库的写法：起点 r - 1，半开终点 r。"""
    if not isinstance(row, int) or isinstance(row, bool) or row < 1:
        raise DesktopValueError('error.form.row_number', value=row)
    return row if end else row - 1


def _library_range(item: object) -> tuple[int, int]:
    """表单的删行范围（第 a～b 行，从 1 数、两头都含）→ 库的半开区间 ``(a - 1, b)``。"""
    if (not isinstance(item, (tuple, list)) or len(item) != 2
            or not all(isinstance(row, int) and not isinstance(row, bool) and row >= 1 for row in item)
            or item[0] > item[1]):
        raise DesktopValueError('error.form.row_range', value=item)
    return item[0] - 1, item[1]


def initial_curve_values(dataset_id: int | None, channels: Sequence[int], kind: CurveKind) -> CurveFormValues:
    """
    首次打开曲线图表单（没有上次的设置可以回填）时的值。

    全部字段取 `CurveRequest` 的默认值，也就是库的默认值；只按数据集换掉首个图层的通道，画法跟着入口（*kind*）。
    库的默认通道不在 *channels* 里时取第一个存在的通道；Y 尽量和 X 不同，只有一个通道时两者相同。
    *channels* 为空（没有选中数据集）时用库的默认通道。
    """
    default = CurveRequest(dataset_id=0).layers[0]
    x = _available(default.x, channels)
    y = _available(default.y, [channel for channel in channels if channel != x] or channels)
    values = curve_values(CurveRequest(dataset_id=0, layers=(Layer(x, y, kind=kind),)))
    values['dataset'] = dataset_id      # 设置必须写明数据集编号，先用占位的 0 建，转成表单值后再换成真实的（可能是 None）
    return values


def initial_bar_values(dataset_id: int | None, channels: Sequence[int]) -> BarFormValues:
    """
    首次打开柱状图表单时的值。

    全部字段取 `BarRequest` 的默认值；库的默认通道不在 *channels* 里时取第一个存在的通道，*channels* 为空时照用。
    """
    default = BarRequest(dataset_id=0)
    values = bar_values(replace(default, channels=tuple(_available(channel, channels) for channel in default.channels)))
    values['dataset'] = dataset_id
    return values


def _available(preferred: int | None, channels: Sequence[int]) -> int | None:
    """*preferred* 在 *channels* 里（或 *channels* 为空）时照用，否则取 *channels* 的第一个。"""
    return preferred if not channels or preferred in channels else channels[0]


# ============================================================================
# 外观（两种图共用）
# ============================================================================

_NESTED_APPEARANCE: dict[str, type] = {'lines': LineStyle, 'frame': FrameStyle, 'legend': LegendStyle,
                                       'ticks': TickStyle}


def _appearance(values: AppearanceValues) -> PlotAppearanceSettings:
    """
    省略或 None 的数值字段取 `PlotAppearanceSettings` 的默认值（即库的默认值）；四个嵌套样式按通用规则转换。
    字体回退列表（``font_family`` 为 list）转成 tuple，和请求的规范形式一致。
    """
    data = cast(Mapping[str, Any], values)
    kwargs: dict[str, Any] = {}
    for name, value in data.items():
        if name in _NESTED_APPEARANCE:
            kwargs[name] = _style(_NESTED_APPEARANCE[name], value)
        elif name == 'figsize':
            kwargs[name] = _figsize(value)
        elif value is not None:
            kwargs[name] = _tuplify(value)      # 字体回退列表：表单里是 list，请求里存 tuple
    return _build(PlotAppearanceSettings, {k: v for k, v in kwargs.items() if v is not None})


def _appearance_values(appearance: PlotAppearanceSettings) -> AppearanceValues:
    """数值字段为 None 的省略；四个嵌套样式总是给出（可能是空字典）。"""
    result: dict[str, Any] = {}
    for f in fields(appearance):
        value = getattr(appearance, f.name)
        if f.name in _NESTED_APPEARANCE:
            result[f.name] = _style_values(value)
        elif value is not None:
            result[f.name] = _listify(value)
    return cast(AppearanceValues, result)


def _figsize(value: list[float | None] | None) -> tuple[float, float] | None:
    pair = _pair(value)
    if pair is not None and (len(pair) != 2 or None in pair):
        raise DesktopValueError('error.form.size_incomplete', size=value)
    return cast(tuple[float, float] | None, pair)


# ============================================================================
# 通用部分：按字段名转换嵌套样式、检查选项
# ============================================================================

def _style[S](cls: type[S], values: Mapping[str, Any]) -> S:
    """
    表单字典 → 样式对象：省略和 None 都表示不设（样式类的默认值就是 None），list 转成 tuple，两端都空的范围视为没填。

    键必须是样式类的字段，多出的键由样式类的构造函数报 TypeError（属于程序错误，不是用户输入错误）。
    """
    kwargs = {name: _tuplify(value) for name, value in values.items()}
    return _build(cls, {name: value for name, value in kwargs.items() if value is not None})


def _style_values(style: object) -> dict[str, Any]:
    """样式对象 → 表单字典（规范形式）：只写值不为 None 的字段，tuple 写成 list。表单不开放的字段有值时报错。"""
    excluded = _EXCLUDED.get(type(style), frozenset())
    result: dict[str, Any] = {}
    for f in fields(cast(Any, style)):
        value = getattr(style, f.name)
        if value is None:
            continue
        if f.name in excluded:
            raise ValueError(f"{type(style).__name__}.{f.name} 在界面上不开放，设置里的值 {value!r} 无法回填到表单")
        result[f.name] = _listify(value)
    return result


def _build[T](cls: type[T], kwargs: dict[str, Any]) -> T:
    """检查选项字段的值在库允许的范围内，再构造对象；不在范围内时报 ValueError，说明可选的值。"""
    hints = get_type_hints(cls)
    for name, value in kwargs.items():
        allowed = _options(hints[name])
        if allowed is not None and value is not None and not callable(value) and value not in allowed:
            raise DesktopValueError('error.form.option_invalid', field=f'{cls.__name__}.{name}',
                                    value=value, choices=', '.join(map(repr, allowed)))
    return cls(**kwargs)


def _options(tp: Any) -> tuple | None:
    """
    类型里允许的字符串选项；不是选项类型时返回 None。

    解开 ``type X = Literal[...]`` 别名（``.__value__``）和 ``X | None``；``Reduction`` 这种
    「Literal | Callable」只取 Literal 分支，Callable 分支（Python 函数）不在这里检查。
    """
    if isinstance(tp, TypeAliasType):
        return _options(tp.__value__)
    if get_origin(tp) is Literal:
        return get_args(tp)
    if isinstance(tp, UnionType) or get_origin(tp) is Union:
        found = [options for arg in get_args(tp) if (options := _options(arg)) is not None]
        return tuple(option for options in found for option in options) if found else None
    return None


def _dataset_id(dataset: int | None) -> int:
    if dataset is None:
        raise DesktopValueError('error.form.dataset_required')
    return dataset


def _pair(value: list | tuple | None) -> tuple | None:
    """范围类的两个值：None 或两端都空 → None（没填）；否则转成 tuple。"""
    if value is None or all(item is None for item in value):
        return None
    return tuple(value)


def _tuplify(value: Any) -> Any:
    """表单里的 list（颜色、虚线、范围）→ 设置里的 tuple；两端都空的范围 → None。"""
    return _pair(value) if isinstance(value, list) else value


def _listify(value: Any) -> Any:
    return list(value) if isinstance(value, tuple) else value
