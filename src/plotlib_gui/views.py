"""将会话中的数据与绘图结果转换为面板可显示的条目。

用数据集编号、批次号和图键维持身份，界面可以单独处理同名显示、排序和可选来源。

每个函数只读、不改，每次调用现算一份新数据，接线层收到 Session 的通知后调用，再交给组件的 ``set_…`` 方法。
跟数据集有关的函数收 `DataSet` 或 `Group` 本身，不收编号：接线层自己 ``session.entry(编号)`` 取出来（读直接读）。
"""

import copy
import inspect
from math import isfinite, isnan
from collections.abc import Callable, Mapping, Sequence
from dataclasses import fields as dataclass_fields
from dataclasses import is_dataclass
from pathlib import Path
from typing import Any, Literal, cast

from plotlib.compute import operations
from plotlib.dataset import DataSet
from plotlib.errors import PlotlibError
from plotlib.formula import FormulaError, parse_formula
from plotlib.group import Group, GroupBuilder
from plotlib.plan import channel_unit, sample_name
from plotlib.plot_spec import AxisStyle, FigureRef

from .errors import DesktopError
from .forms import bar_values, curve_values, figure_ref_values
from .i18n import ui_count, ui_text
from .records import Batch, ComputePreview, DatasetEntry, DerivedSource, EditIssue, FileSource, OnsetPreview
from .requests import BarRequest, PlotRequest
from .session import Session
from .view_types import (AxisRangeMode, BatchEditDataValues, BatchEditViewValues, ChannelItem, ComputeMode,
                         ComputeNonfiniteItem, ComputeOperationItem, ComputeParameterItem, ComputePreviewColumnItem,
                         ComputePreviewValues, DatasetItem, FormulaCheckValues, FormulaDiagnosticValues,
                         FormulaMissingChannelsItem,
                         DatasetOption, EditAxisKey, EditIssueTarget, EditIssueValues, FigureEditViewValues, FigureKey,
                         GroupConfigValues, GroupItem, GroupOptions, GroupPlanner, GroupSchemeItem,
                         OnsetDiagnosisErrorValues, OnsetDiagnosisValues, PreviewColumnItem,
                         ResultFigureItem, ResultItem, SampleItem, WindowState)

type WindowKey = tuple[int, FigureKey]      # (批次编号, 图的键)；Plotly 的「全部页」键为 None


# ============================================================================
# 数据集
# ============================================================================

def dataset_options(session: Session) -> list[DatasetOption]:
    """
    生成按数据集编号排序的绘图表单下拉选项。

    同名的选项在名称后附上足以区分来源的信息。优先使用文件夹名或父数据集名，
    其次尝试完整文件夹路径，最后使用编号。其余选项和目录行只显示名称。
    """
    entries = list(session.datasets.values())
    same_name: dict[str, list[DatasetEntry]] = {}
    for entry in entries:
        same_name.setdefault(entry.name, []).append(entry)
    labels = {entry.id: entry.name for entry in entries}
    for group in same_name.values():
        if len(group) == 1:
            continue
        candidates = ([describe(session, entry) for entry in group] for describe in _SOURCE_HINTS)
        hints = next(hints for hints in candidates if len(set(hints)) == len(hints))
        for entry, hint in zip(group, hints):
            labels[entry.id] = ui_text('catalog.dataset_with_source', name=entry.name, source=hint)
    return [{'id': entry.id, 'name': labels[entry.id]} for entry in entries]


def _source_folder(session: Session, entry: DatasetEntry) -> str:
    source = entry.source
    if isinstance(source, FileSource):
        folder = Path(source.path).parent
        return folder.name or str(folder)
    parent = session.datasets.get(source.parent_id)
    return parent.name if parent is not None else f'#{source.parent_id}'


def _source_path(session: Session, entry: DatasetEntry) -> str:
    source = entry.source
    if isinstance(source, FileSource):
        return str(Path(source.path).parent)
    return f'#{source.parent_id}'


# 区分同名数据集的来源说明，由粗到细；最后一种用编号，编号不重复，一定能区分开
_SOURCE_HINTS: tuple[Callable[[Session, DatasetEntry], str], ...] = (
    _source_folder, _source_path, lambda _session, entry: f'#{entry.id}',
)


def dataset_items(session: Session) -> list[DatasetItem]:
    """
    按会话中的登记顺序生成数据集目录条目。

    Parameters
    ----------
    session : Session
        持有导入及派生数据集的会话。

    Returns
    -------
    list of DatasetItem
        ``parent`` 对导入的数据集为 ``None``，对派生数据集为原父编号，父条目删除后仍保留编号。
        ``source`` 用于悬停提示，导入数据集显示完整文件路径，派生数据集显示父数据集名称，父项已删除时显示 ``#编号``。
        ``samples`` 为「样品」文件夹提供实际样品号和名称，按样品号排序，见 `sample_items`。
    """
    return [{'id': entry.id, 'name': entry.name, 'parent': _parent_id(entry), 'source': _source_detail(session, entry),
             'samples': sample_items(entry.dataset)}
            for entry in session.datasets.values()]


def _source_detail(session: Session, entry: DatasetEntry) -> str:
    source = entry.source
    return source.path if isinstance(source, FileSource) else _source_folder(session, entry)


def _parent_id(entry: DatasetEntry) -> int | None:
    return entry.source.parent_id if isinstance(entry.source, DerivedSource) else None


def channel_items(dataset: DataSet) -> list[ChannelItem]:
    """数据集的通道，按通道号排序；单位取该通道首列（库已校验同一通道单位一致）。"""
    return [{'id': channel, 'unit': channel_unit(dataset, channel) or ''}
            for channel in sorted(set(dataset.channel_idx))]


def sample_items(dataset: DataSet) -> list[SampleItem]:
    """数据集的样品，按样品号排序；样品名与库画图时一致，取样品通道 0 那一列的列名。"""
    positions = dataset.column_positions
    return [{'id': sample, 'name': sample_name(dataset, sample, positions=positions)}
            for sample in sorted(set(dataset.sample_idx))]


def preview_column_items(dataset: DataSet) -> list[PreviewColumnItem]:
    """数值预览的列，按数据集的列顺序；表头为「样品名 · 单位」，没有单位时用「通道 N」。"""
    positions = dataset.column_positions
    items: list[PreviewColumnItem] = []
    for sample, channel, unit in zip(dataset.sample_idx, dataset.channel_idx, dataset.units):
        name = sample_name(dataset, sample, positions=positions)
        unit = unit or ''
        items.append({'sample': sample, 'channel': channel,
                      'title': f"{name} · {unit or ui_text('common.channel_no', channel=channel)}",
                      'sample_name': name, 'unit': unit})
    return items


# ============================================================================
# 计算窗口（D06）
# ============================================================================

def compute_operation_items() -> list[ComputeOperationItem]:
    """
    库里登记的计算，按登记顺序：计算名、是否需要 x、归并方式、参数名和默认值；一列出几部分的计算另给 ``parts``。

    参数取自算子签名里除数值和 ``x`` 以外的关键字参数；没有默认值的参数不写 ``default``（调用时必须给）。
    参数的界面称呼和可选值由前端按计算名提供。
    """
    items: list[ComputeOperationItem] = []
    for name, spec in operations().items():
        parameters: list[ComputeParameterItem] = []
        for parameter in list(inspect.signature(spec.kernel).parameters.values())[1:]:
            if parameter.name == 'x' or parameter.kind not in (parameter.POSITIONAL_OR_KEYWORD, parameter.KEYWORD_ONLY):
                continue
            item: ComputeParameterItem = {'name': parameter.name}
            if parameter.default is not parameter.empty:
                item['default'] = parameter.default
            parameters.append(item)
        entry: ComputeOperationItem = {'name': name, 'needs_x': spec.needs_x, 'mode': cast(ComputeMode, spec.mode),
                                       'parameters': parameters}
        if spec.parts is not None:                  # 一列出几部分（如基线扣除的扣除后与基线），按输出顺序
            entry['parts'] = list(spec.parts)
        items.append(entry)
    return items


def compute_channel_items(dataset: DataSet, samples: Sequence[int] | None) -> list[ChannelItem]:
    """登记的计算可选的通道：*samples*（None 为全部样品）都有的通道，按通道号排序，单位同 `channel_items`。"""
    chosen = set(dataset.sample_idx) if samples is None else set(samples)
    common: set[int] | None = None
    for sample in chosen:
        own = {channel for owner, channel in zip(dataset.sample_idx, dataset.channel_idx) if owner == sample}
        common = own if common is None else common & own
    return [{'id': channel, 'unit': channel_unit(dataset, channel) or ''} for channel in sorted(common or ())]


# 整个框都有问题的错误：只给行和框，不给字符范围（空着、太长、太复杂，输出一个也没选）
_WHOLE_BOX = frozenset({'formula.empty', 'formula.too_long', 'formula.too_complex', 'formula.rows_too_complex',
                        'formula.variable_empty', 'formula.outputs_empty'})


def formula_check_values(dataset: DataSet, samples: Sequence[int] | None, text: str) -> FormulaCheckValues:
    """
    即时检查单式公式。解析错误转成库的错误键、文字、字符位置和框；通过解析时检查各样品是否具备所需通道。

    位置是相对原文、从 0 起、左闭右开的字符范围，整个公式都有问题（如为空、太长）时为 None。
    *samples* 为 None 时按全部样品检查；一个样品也没选时不算通过。
    用到数据集里根本没有的通道、或用了 ``y``（标题要看套用的通道）时，没有自动标题。
    """
    return _formula_check(dataset, samples, text, None)


def formula_rows_check_values(dataset: DataSet, samples: Sequence[int] | None, rows: Sequence[tuple[str, str]],
                              outputs: Sequence[str]) -> FormulaCheckValues:
    """
    即时检查分行公式，同 `formula_check_values`；不看套用的通道（界面用共同通道约束选择）。

    解析成功时给出按行规整的变量名、引用的固定通道和是否使用 ``y``。只有一个输出且未使用 ``y`` 时，
    检查阶段返回该变量名作为默认标题。库能定位的错误带字段和相对字段的字符偏移。
    行号从 1 起算，输出栏无行号。整框错误可只返回字段和行号。
    """
    return _formula_check(dataset, samples, list(rows), list(outputs))


def _formula_check(dataset: DataSet, samples: Sequence[int] | None, formula: str | list[tuple[str, str]],
                   outputs: list[str] | None) -> FormulaCheckValues:
    """两种公式的即时检查：*outputs* 为 None 时是单式公式。"""
    try:
        parsed = parse_formula(formula, outputs=outputs)
    except PlotlibError as error:
        diagnostic: FormulaDiagnosticValues = {'key': error.key, 'message': str(error), 'start': None, 'end': None}
        if isinstance(error, FormulaError):
            if error.key not in _WHOLE_BOX:
                diagnostic.update(start=error.start, end=error.end)
            diagnostic.update(row=error.row, field=cast(Literal['variable', 'expression', 'output'], error.field))
        return {'ok': False, 'channels': [], 'missing': [], 'default_title': None, 'diagnostic': diagnostic}
    positions = dataset.column_positions
    chosen = sorted(set(dataset.sample_idx)) if samples is None else list(samples)
    missing: list[FormulaMissingChannelsItem] = []
    for sample in chosen:
        lacking = [channel for channel in parsed.channels if (sample, channel) not in positions]
        if lacking:
            missing.append({'id': sample, 'name': sample_name(dataset, sample, positions=positions),
                            'channels': lacking})
    title = None                                        # 用了 y 时标题要看套用的通道，交给计算时的自动标题
    if parsed.rows and not parsed.uses_y and len(parsed.outputs) == 1:
        title = parsed.outputs[0]
    elif not parsed.rows and not parsed.uses_y and set(dataset.channel_idx).issuperset(parsed.channels):
        title = parsed.default_title({channel: channel_unit(dataset, channel) or '' for channel in parsed.channels})
    check: FormulaCheckValues = {'ok': bool(chosen) and not missing, 'diagnostic': None,
                                 'channels': list(parsed.channels), 'missing': missing, 'default_title': title,
                                 'uses_y': parsed.uses_y}
    if parsed.rows:
        check['variables'] = list(parsed.variables)
    return check


def compute_preview_values(preview: ComputePreview, rows: int = 20) -> ComputePreviewValues:
    """
    从完整试算中取前 *rows* 行，保留全部列的原顺序和总行数。

    用列位置标记结果列，避免不同样品恰好共用同一通道号时把原列也标成结果。
    对拼接填充的格子写入 None，计算得到的 NaN 和无穷大原样保留。
    非有限值统计来自完整试算，截取可见行不影响统计。
    """
    dataset = preview.dataset
    results = set(preview.new_columns)
    columns: list[ComputePreviewColumnItem] = [{**item, 'is_result': i in results}
                                               for i, item in enumerate(preview_column_items(dataset))]
    total = int(dataset.data.shape[0])
    limits: dict[int, int] = dict(preview.sample_rows)
    column_rows = [limits.get(owner, total) for owner in dataset.sample_idx]     # 每列所属样品的结果行数
    table = [[dataset.data[row, i].item() if row < limit else None for i, limit in enumerate(column_rows)]
             for row in range(min(rows, total))]
    positions = dataset.column_positions
    nonfinite: list[ComputeNonfiniteItem] = [
        {'id': sample, 'name': sample_name(dataset, sample, positions=positions), 'rows': count}
        for sample, count in preview.nonfinite]
    return {'columns': columns, 'rows': table, 'row_count': total, 'nonfinite': nonfinite}


type OnsetFeatureKind = Literal['derivative', 'value', 'energy', 'aic', 'levels']
_ONSET_FEATURE_KINDS: dict[str, OnsetFeatureKind] = {'integral': 'derivative', 'aic': 'aic', 'wavelet': 'levels'}
# 报错键 → 页面上对应的参数；长度、百分比的报错带着参数名
_ONSET_ERROR_FIELDS = {'compute.onset_h': 'h', 'compute.onset_levels': 'levels', 'compute.onset_wavelet': 'wavelet',
                       'compute.onset_direction': 'direction', 'compute.onset_feature': 'feature',
                       'compute.onset_locate': 'locate', 'compute.onset_algorithm': 'algorithm'}


def onset_diagnosis_values(preview: OnsetPreview, feature: str = 'value') -> OnsetDiagnosisValues:
    """
    把一条曲线的起始点诊断转成页面用的普通数据。

    曲线是等距网格上的 float 列表，保留原数据的行序，AIC 搜索区间外的 NaN 原样保留；标量的 NaN、无穷转成 None。
    特征种类按算法定，``'threshold'`` 用请求里的 *feature* 参数。安静段按 x 从小到大给出；
    只找一个方向时阈值带的另一侧为 None，``'aic'``、``'wavelet'`` 没有基线和阈值带。
    """
    details = preview.details
    algorithm = details.algorithm
    kind = _ONSET_FEATURE_KINDS.get(algorithm, cast(OnsetFeatureKind, feature))
    quiet = None if any(isnan(edge) for edge in details.quiet) else sorted(float(edge) for edge in details.quiet)
    band = None if all(isnan(edge) for edge in details.band) else [_finite_or_none(edge) for edge in details.band]
    return {'algorithm': algorithm, 'feature_kind': kind, 'x': details.x.tolist(), 'y': details.y.tolist(),
            'feature': details.feature.astype(float).tolist(), 'resampled': preview.resampled, 'quiet': quiet,
            'level': _finite_or_none(details.level), 'band': band, 'detected': _finite_or_none(details.detected),
            'onset': _finite_or_none(details.onset)}


def onset_diagnosis_error_values(error: PlotlibError | DesktopError) -> OnsetDiagnosisErrorValues:
    """
    诊断的报错交给页面就地显示：报错键、当前语言的完整文字和对应的参数名。

    长度、百分比的报错用报错里的参数名，其余参数按报错键对应；样品、通道这类桌面报错对应不到参数，为 None。
    """
    name = error.values.get('name') if error.key in ('compute.onset_length', 'compute.onset_percent') else None
    field = name if isinstance(name, str) else _ONSET_ERROR_FIELDS.get(error.key)
    return {'key': error.key, 'message': str(error), 'field': field}


def _finite_or_none(value: float) -> float | None:
    """有限的数转成 float，NaN 和无穷为 None。"""
    return float(value) if isfinite(value) else None


# ============================================================================
# 分组
# ============================================================================

def group_options(groups: Group, name: str) -> GroupOptions:
    """
    一个分组的成员和样式，给组目录的样式小样和固定摘要。

    只带界面认识的四个样式键。分组配置里的其他字段不经过组目录；
    编组工作台载入的是完整配置（``Group.to_config()``），保存时原样带回。
    """
    options = groups.options(name)
    result: GroupOptions = {'num': groups.sample_ids(name)}
    if 'color' in options:
        result['color'] = options['color']
    if 'linestyle' in options:
        result['linestyle'] = options['linestyle']
    if 'marker' in options:
        result['marker'] = options['marker']
    if 'hatch' in options:
        result['hatch'] = options['hatch']
    return result


def group_items(groups: Group) -> list[GroupItem]:
    """分组列表：每个分组一项，按分组的定义顺序。"""
    return [{'name': name, **group_options(groups, name)} for name in groups.names]


def group_scheme_items(session: Session, dataset_id: int | None) -> list[GroupSchemeItem]:
    """提供组目录和绘图表单共用的方案及分组条目。

    方案按建立顺序排列，组按方案保存的顺序排列。未指定数据集、数据集不存在或尚无方案时返回空列表。
    """
    entry = session.datasets.get(dataset_id) if dataset_id is not None else None
    if entry is None:
        return []
    return [{'name': name, 'groups': group_items(groups)} for name, groups in entry.schemes.items()]


def group_planner(dataset: DataSet) -> GroupPlanner:
    """
    生成供编组预览调用的分组配置函数。

    Parameters
    ----------
    dataset : DataSet
        提供样品号的源数据集。

    Returns
    -------
    GroupPlanner
        按接收的样品次序和切分参数生成配置。配置保留源样品号，参数异常由
        ``GroupBuilder.split`` 原样抛出。调用时传 ``names``（编组工作台草稿里的组名），
        用 ``GroupBuilder.next_start`` 算出组名和自动线型的共同起点；不传时从第 1 组开始。
        每次调用按当次传入的组名算，不绑定某个 `Group`（整份保存会换掉 `Group` 对象）。
    """
    builder = GroupBuilder(dataset)

    def plan(samples: list[int], /, *, groups: int | None = None, size: int | None = None,
             linestyles: bool = True, names: Sequence[str] | None = None) -> GroupConfigValues:
        start = GroupBuilder.next_start(names) if names is not None else 1
        config = builder.split(samples, groups=groups, size=size, linestyles=linestyles, start=start)
        return cast(GroupConfigValues, config)

    return plan


# ============================================================================
# 绘图结果
# ============================================================================

def result_items(session: Session, windows: Mapping[WindowKey, WindowState],
                 active: WindowKey | None) -> list[ResultItem]:
    """
    结果目录：每批一项，下面列出这批的图。

    Parameters
    ----------
    session : Session
    windows : Mapping
        ``{(批次编号, 图的键): 窗口状态}``，由接线层的窗口管理提供；没列出的图视为 ``'closed'``。
    active : tuple or None
        当前激活的窗口 ``(批次编号, 图的键)``；只有状态为 ``'visible'`` 的窗口才标为激活。

    Returns
    -------
    list of ResultItem
        Matplotlib 的批次按图的键逐张列出；Plotly 的一批在一个「全部页」窗口里翻页显示，只列一条键为 None 的「全部页」。
    """
    return [_result_item(session, batch, windows, active) for batch in session.batches.values()]


def figure_titles(batch: Batch) -> dict[FigureKey, str]:
    """
    一批结果在目录里列出的条目：``{图的键: 图名}``，一个条目对应一个窗口。

    Matplotlib 一张图一条，图名是样品名或组名；画在一张图上（全部样品、合并分组、柱状图）时没有名字，用图类型。
    Plotly 批次在目录显示键为 ``None`` 的「全部页」。独立页仍使用结果容器里的真实图键，用于选页、打开和编辑。
    """
    request = batch.recipe.request
    if request.backend == 'plotly':
        return {None: ui_text('result.all_pages')}
    kind = ui_text('result.kind_bar' if isinstance(request, BarRequest) else 'result.kind_curve')
    return {key: drawn.spec.name or kind for key, drawn in batch.figures.items()}


def _result_item(session: Session, batch: Batch, windows: Mapping[WindowKey, WindowState],
                 active: WindowKey | None) -> ResultItem:
    titles = figure_titles(batch)
    plotly = batch.recipe.request.backend == 'plotly'
    detail = 'Plotly' if plotly else ui_count('result.figure_count', len(titles))
    figures: list[ResultFigureItem] = []
    for key, title in titles.items():
        state = windows.get((batch.id, key), 'closed')
        figures.append({'key': key, 'title': title, 'window_state': state,
                        'active': state == 'visible' and active == (batch.id, key)})
    dataset_id = batch.recipe.dataset_id
    name = session.entry(dataset_id).name
    # title 是拼好的整行（提示、无障碍和兼容用）；dataset_name、detail_label 给目录分开绘制正文和副标签
    return {'id': batch.id,
            'title': ui_text('result.batch_title', id=batch.id, dataset=name, detail=detail),
            'dataset': dataset_id,
            'figures': figures,
            'dataset_name': name,
            'detail_label': detail}


# ============================================================================
# 编辑窗口回填
# ============================================================================

_AXES: tuple[EditAxisKey, ...] = ('x_axis', 'y_axis', 'y2_axis')


def figure_edit_view(session: Session, batch_id: int, ref: FigureRef) -> FigureEditViewValues:
    """
    单图编辑窗口的回填：批次 *batch_id* 里图 *ref* 当前每个字段的有效值，以及它是否来自单图修改。

    - 轴的有效值是批次设置（``CurveRequest`` / ``BarRequest`` 的 ``x_axis`` 等）按字段叠加单图修改，
      和库重画时的合并方式相同；``range_mode`` 按单图修改的 ``limits`` 分：没写是 ``'inherit'``，
      ``(None, None)`` 是 ``'auto'``，其余是 ``'manual'``。
    - 只给这张图有的字段：曲线图有 X 轴，有右侧图层才有右轴和右轴标题，有颜色映射才有颜色条；
      柱状图只有 Y 轴，另有 ``bar_mode``、``bar_width``。
    - 样式、范围、颜色里的 tuple 原样保留（``(None, None)`` 的范围要和「没写」分开）。

    Raises
    ------
    KeyError
        没有这个批次或这张图。
    """
    batch = session.batches[batch_id]
    editor = session.figure_editor(batch_id, ref)
    state = editor.state()
    request = batch.recipe.request
    axes = _edit_axes(request)
    figure: dict[str, Any] = {}
    for name, field in state.figure.items():
        if name in _AXES:
            if name in axes:
                figure[name] = {'value': _plain(getattr(request, name).updated(field.value)), 'edited': field.edited,
                                'range_mode': _range_mode(field.value)}
        elif name == 'y2_title' and 'y2_axis' not in axes or name == 'colorbar' and field.value is None:
            continue
        elif name in ('colorbar', 'appearance'):
            figure[name] = {'value': _plain(field.value), 'edited': field.edited}
        else:
            figure[name] = {'value': field.value, 'edited': field.edited}
    mapped = {layer.id: {'color_mapped': layer.mapping.color is not None, 'size_mapped': layer.mapping.size is not None}
              for layer in getattr(request, 'layers', ())
              if layer.id is not None and layer.kind == 'scatter' and layer.mapping is not None}
    return cast(FigureEditViewValues, {
        'batch_id': batch_id,
        'revision': batch.revision,
        'ref': figure_ref_values(ref),
        'figure': figure,
        'members': {sample: {name: {'value': value.value, 'edited': value.edited} for name, value in fields.items()}
                    for sample, fields in state.members.items()},
        'curves': [{'sample': curve.sample, 'layer': curve.layer, 'kind': curve.kind,
                    'style': {'value': _plain(curve.style.value), 'edited': curve.style.edited},
                    'label': {'value': curve.label.value, 'edited': curve.label.edited}} for curve in state.curves],
        'bars': [{'series': bar.series, 'key': bar.key,
                  'style': {'value': _plain(bar.style.value), 'edited': bar.style.edited},
                  'label': {'value': bar.label.value, 'edited': bar.label.edited}} for bar in state.bars],
        'options': {'backend': request.backend,
                    'samples': sample_items(session.entry(request.dataset_id).dataset),
                    'axes': list(axes),
                    'colorbar': 'colorbar' in figure,
                    'layer_count': len(getattr(request, 'layers', ())),
                    'scatter_mapping': mapped},
        'can_undo': bool(editor.patches),
    })


def _edit_axes(request: PlotRequest) -> tuple[EditAxisKey, ...]:
    """这批图有的轴：柱状图只有 Y 轴；曲线图有 X、Y 轴，有右侧图层时加右轴。"""
    if isinstance(request, BarRequest):
        return ('y_axis',)
    return _AXES if any(layer.side == 'right' for layer in request.layers) else _AXES[:2]


def _range_mode(own: AxisStyle) -> AxisRangeMode:
    """单图修改里轴范围的写法：没写是沿用批次，两端都空是自动，其余是手动。"""
    if own.limits is None:
        return 'inherit'
    return 'auto' if own.limits == (None, None) else 'manual'


def _plain(style: object) -> dict[str, Any]:
    """样式对象 → 字典：只写值不为 None 的字段，嵌套的样式对象同样转换，tuple 原样保留。"""
    result: dict[str, Any] = {}
    for f in dataclass_fields(cast(Any, style)):
        value = getattr(style, f.name)
        if value is None or f.name == 'dpi':        # dpi 跟着批次，单图不开放
            continue
        result[f.name] = _plain(value) if is_dataclass(value) else value
    return result


def batch_edit_view(session: Session, batch_id: int) -> BatchEditViewValues:
    """
    批次编辑窗口的回填：当前生效的完整表单值（图层带标识），以及固定的数据集、样品、通道和绘图时的分组快照。

    分组用批次存的快照，``group_scheme`` 是画图时那套方案的名字（没用分组时为 None），画完以后方案再怎么改、
    改名或删除都不影响这批图；``can_undo`` 表示设置栈里有更早的设置。

    Raises
    ------
    KeyError
        批次不存在，或原始数据集已不存在。
    """
    batch = session.batches[batch_id]
    request = batch.recipe.request
    entry = session.entry(request.dataset_id)
    data: BatchEditDataValues = {
        'dataset': {'id': entry.id, 'name': entry.name},
        'samples': sample_items(entry.dataset),
        'channels': channel_items(entry.dataset),
        'groups': group_items(Group(entry.dataset, copy.deepcopy(batch.recipe.groups_config))),
        'group_scheme': batch.recipe.group_scheme,
    }
    common = {'batch_id': batch_id, 'revision': batch.revision, 'data': data,
              'can_undo': len(batch.recipe.requests) > 1}
    if isinstance(request, BarRequest):
        return cast(BatchEditViewValues, {**common, 'kind': 'bar', 'form': bar_values(request)})
    return cast(BatchEditViewValues, {**common, 'kind': 'curve', 'form': curve_values(request)})


def edit_issue_values(issue: EditIssue) -> EditIssueValues:
    """批次预检的一项跳过 → 窗口要的值：图的身份、目标、字段、原因（``code``），有队列序号时带 ``queue_index``。"""
    values: EditIssueValues = {'ref': figure_ref_values(issue.ref), 'target': cast(EditIssueTarget, issue.target),
                               'fields': list(issue.fields), 'code': issue.reason}
    if issue.index is not None:
        values['queue_index'] = issue.index
    return values
