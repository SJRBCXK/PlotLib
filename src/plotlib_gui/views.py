"""将会话中的数据与绘图结果转换为面板可显示的条目。

用数据集编号、批次号和图键维持身份，界面可以单独处理同名显示、排序和可选来源。

每个函数只读、不改，每次调用现算一份新数据，接线层收到 Session 的通知后调用，再交给组件的 ``set_…`` 方法。
跟数据集有关的函数收 `DataSet` 或 `Group` 本身，不收编号：接线层自己 ``session.entry(编号)`` 取出来（读直接读）。
"""

import copy
import inspect
from math import isfinite, isnan
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import fields as dataclass_fields
from dataclasses import is_dataclass
from pathlib import Path
from typing import Any, Literal, cast

import numpy as np

from plotlib.combine import combine_methods
from plotlib.compute import operations, points
from plotlib.dataset import DataSet
from plotlib.editdataset import EditParameter, edit_operations
from plotlib.errors import PlotlibError
from plotlib.formula import Formula, FormulaError, parse_formula
from plotlib.group import Group, GroupBuilder
from plotlib.output_table import OutputTable
from plotlib.plan import channel_unit, sample_name
from plotlib.plot_spec import AxisStyle, FigureRef

from .editdataset import (ConvertTable, DatasetDraft, DatasetSnapshot, EditOperation, EditStep, EditTable, FromDataset,
                          RowBound, RowsFromPoints, RowsSnapshot)
from .errors import DesktopError, FormulaScopeError
from .forms import bar_values, curve_values, edit_param_value, figure_ref_values, value_range
from .i18n import ui_count, ui_text
from .records import (Batch, ComputePreview, DatasetEntry, DerivedSource, EditIssue, EditPreview, FileSource,
                      OnsetPreview, StepNote)
from .requests import (BarRequest, CombineStep, ComputeRequest, ComputeScope, FormulaRow, FormulaRowsStep, FormulaStep,
                       OperationStep, PerSampleValues, PlotRequest, ValueRange, combine_step_formula)
from .session import Session, check_scope
from .view_types import (AxisRangeMode, BatchEditDataValues, BatchEditViewValues, ChannelItem, ChannelTitlesItem,
                         CombineMethodItem, CombineParameterItem, ComputeGapChannelItem,
                         ComputeGapItem, ComputeMode, ComputeNonfiniteItem, ComputeX, ComputeOperationItem, ComputeParameterItem,
                         ComputePreviewColumnItem, ComputePreviewValues, ComputeResampledItem, DatasetItem,
                         FormulaCheckValues, FormulaDiagnosticValues, FormulaRows,
                         FormulaMissingChannelsItem, LayeredCheckValues, DataExportFormat, DataExportLayout, DataExportScopeValues,
                         DatasetOption, EditAxisKey, EditDraftState, EditIssueTarget, EditIssueValues,
                         EditOperationItem, EditParameterItem,
                         EditPointCoverage, EditPointSourceItem, EditResultValues, EditTableErrorValues,
                         EditTitleIssueValues,
                         FigureEditViewValues, FigureKey,
                         GroupConfigValues, GroupItem, GroupOptions, GroupPlanner, GroupSchemeItem,
                         OnsetDiagnosisErrorValues, OnsetDiagnosisValues, PointSourceItem, PreviewColumnItem,
                         ResultFigureItem, ResultItem, SampleItem, WindowState, WorkbenchTableValues, XCheckValues,
                         XOverviewValues, XSampleItem)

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
        ``source`` 用于悬停提示。导入数据集显示文件路径。派生数据集首行显示父数据集名称（已删除时用 ``#编号``），
        后续行显示处理说明或计算设置。目录可用首行作为简短来源摘要。
        ``samples`` 为「样品」文件夹提供实际样品号和名称，按样品号排序，见 `sample_items`。
    """
    return [{'id': entry.id, 'name': entry.name, 'parent': _parent_id(entry), 'source': _source_detail(session, entry),
             'samples': sample_items(entry.dataset)}
            for entry in session.datasets.values()]


def _source_detail(session: Session, entry: DatasetEntry) -> str:
    """
    悬停的来源：导入的是文件路径；派生的逐行写来源和怎么来的。

    计算得到的列出设置（见 `_compute_lines`），数据集处理保存的列出各步的说明（见 `edit_step_summary`，
    和数据集工作台一样行号从 1 数）。
    """
    source = entry.source
    if isinstance(source, FileSource):
        return source.path
    lines = [ui_text('provenance.source', name=_source_folder(session, entry))]
    if source.edits is not None:                                # 数据集处理：说明加逐步的处理说明
        lines += [source.description] + [edit_step_summary(step) for step in source.edits]
    elif source.compute is None:
        lines.append(source.description)
    else:
        lines += _compute_lines(session, entry, source.compute, source.description)
    return '\n'.join(lines)


def _compute_lines(session: Session, entry: DatasetEntry, request: ComputeRequest, description: str) -> list[str]:
    """
    计算设置的悬停文字：计算或公式、样品（只选了一部分时）、通道和 X、显式给出的参数、标题，一项一行。

    计算或成套方法不认识时（来自别的版本），这一行改用登记时存下的 *description*。
    """
    step = request.step
    lines: list[str] = []
    if isinstance(step, FormulaStep):
        lines.append(ui_text('compute.source_formula', formula=' '.join(step.text.split())))
    elif isinstance(step, FormulaRowsStep):
        lines += _formula_row_lines(step.rows, step.outputs)
    elif isinstance(step, CombineStep):                         # 列出实际算的公式，和按它计算的是同一份
        lines.append(ui_text('compute.source_among' if step.among is not None else 'compute.source_grouped'))
        try:
            formula = combine_step_formula(step, request.x, request.y_range)
        except (KeyError, ValueError):
            lines = [description]
        else:
            lines += _formula_row_lines(formula.rows, formula.outputs)
    else:
        operation = _first_text((f'compute.op_{step.name}',), '')
        lines.append(ui_text('compute.source_operation', operation=operation) if operation else description)
    if request.samples is not None:
        lines.append(ui_text('provenance.samples', samples=_joined(_sample_label(entry, s) for s in request.samples)))
    if isinstance(step, OperationStep):
        channels = _joined(f'c{channel}' for channel in step.channels)
        if step.x is None:
            lines.append(ui_text('provenance.channels', channels=channels))
        else:
            x = ui_text('compute.x_index') if step.x == 'index' else f'c{step.x}'
            lines.append(ui_text('provenance.channels_x', channels=channels, x=x))
        given = dict(step.params)
        for name, value in step.params:
            if value is None and _overridden(step.name, name, given):
                continue
            lines += _param_lines(session, entry, step.name, name, value)
    else:
        each = step.channels if isinstance(step, CombineStep) else step.each
        if each is not None:
            lines.append(ui_text('provenance.each', channels=_joined(f'c{channel}' for channel in each)))
        if request.x is not None:
            x = ui_text('compute.x_index') if request.x == 'index' else f'c{request.x}'
            lines.append(ui_text('provenance.x', x=x))
        if request.group_scheme is not None:
            lines.append(ui_text('provenance.group_scheme', scheme=request.group_scheme))
        if request.range is not None:
            lines.append(ui_text(f'provenance.range_{request.range.by}',
                                 range=_range_text(request.range.low, request.range.high)))
        if request.x_tolerance is not None:
            lines.append(ui_text('provenance.x_tolerance', value=_number(request.x_tolerance)))
    if request.title is not None:
        lines.append(ui_text('provenance.title', title=request.title or ui_text('common.none')))
    return lines


def _range_text(low: float | None, high: float | None) -> str:
    """一段范围：两端都有时写起止，只有一端时写不小于或不大于。"""
    if low is None or high is None:
        return f'≥ {_number(low)}' if high is None else f'≤ {_number(high)}'
    return ui_text('provenance.range', start=_number(low), stop=_number(high))


def _formula_row_lines(rows: Iterable[FormulaRow], outputs: Iterable[str]) -> list[str]:
    """分行公式的悬停文字：每行一个「变量 = 表达式」，每组、全部的行注明层。"""
    lines = [ui_text('provenance.formula_rows', outputs=_joined(outputs))]
    for name, text, *layer in rows:
        line = f'  {name} = {" ".join(text.split())}'
        if layer == ['group']:
            line = ui_text('provenance.formula_row_group', row=line)
        elif layer == ['all']:
            line = ui_text('provenance.formula_row_all', row=line)
        lines.append(line)
    return lines


# 只能给一个的参数：表单两个都传，没选的为 None
_EXCLUSIVE_PARAMS = {'resample': ('step', 'n')}


def _overridden(operation: str, name: str, given: Mapping[str, Any]) -> bool:
    """判断悬停说明是否略去值为 None 的互斥参数。

    显式指定一项时略去另一项。都留空时用第一项显示一次「自动」。
    """
    group = _EXCLUSIVE_PARAMS.get(operation, ())
    if name not in group:
        return False
    chosen = [other for other in group if given.get(other) is not None]
    return bool(chosen) or group.index(name) > 0


def _param_lines(session: Session, entry: DatasetEntry, operation: str, name: str, value: Any) -> list[str]:
    """一个参数的悬停文字：参数名用界面文案；偏移快照写来源（另起一行写没检出的样品），没有来源时按样品列数值。"""
    label = _first_text((f'compute.param_{name}', f'compute.{operation}_{name}', f'{operation}.param_{name}'), name)
    if not isinstance(value, PerSampleValues):
        return [ui_text('provenance.param', label=label, value=_param_value(operation, name, value))]
    if value.source is None:
        text = _joined(f'{_sample_label(entry, sample)} {_number(item)}' for sample, item in value.values)
        return [ui_text('provenance.param', label=label, value=text)]
    found = session.datasets.get(value.source.dataset_id)
    if found is None:
        text = ui_text('provenance.points_deleted', id=value.source.dataset_id, channel=value.source.channel)
    else:
        text = ui_text('provenance.points', dataset=found.name, channel=value.source.channel)
    lines = [ui_text('provenance.param', label=label, value=text)]
    missing = [sample for sample, item in value.values if item is None]
    if missing:
        lines.append(ui_text('provenance.undetected', samples=_joined(_sample_label(entry, s) for s in missing)))
    return lines


def _param_value(operation: str, name: str, value: Any) -> str:
    """
    参数值：选项有界面文案的用文案，真假写是否，数写成 ``:g``，一对数写成范围；留空写「自动」。

    裁剪的范围留空（整个或一端）写「不限」：留空的一端就是不设限。重采样的留空按样品并集定，仍写「自动」。
    """
    empty = ui_text('compute.slice_unbounded' if (operation, name) == ('slice_x', 'span') else 'common.auto')
    if value is None:
        return empty
    if isinstance(value, bool):
        return ui_text('common.yes' if value else 'common.no')
    if isinstance(value, str):
        return _first_text((f'compute.{operation}_{name}_{value}', f'compute.{operation}_{value}',
                            f'{operation}.{name}_{value}', f'{operation}.option_{value}'), value)
    if isinstance(value, tuple) and len(value) == 2:
        start, stop = (empty if end is None else _number(end) for end in value)
        return ui_text('provenance.range', start=start, stop=stop)
    if isinstance(value, tuple):
        return _joined(_number(item) for item in value)
    return _number(value)


def _number(value: Any) -> str:
    """数写成 ``:g``，None 写「未检出」（偏移快照里没有值的样品），其他原样。"""
    if value is None:
        return ui_text('provenance.no_value')
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return f'{value:g}'
    return str(value)


def _first_text(keys: Sequence[str], fallback: str) -> str:
    """按顺序取第一个有文案的键；都没有时用 *fallback*（参数名或选项值原样）。"""
    for key in keys:
        try:
            return ui_text(key)
        except KeyError:
            continue
    return fallback


def _joined(items: Iterable[str]) -> str:
    return ui_text('provenance.separator').join(items)


def _sample_label(entry: DatasetEntry, sample: int) -> str:
    """样品名取自派生数据集本身（父数据集可能已删）；这里没有这个样品时写编号。"""
    if sample in set(entry.dataset.sample_idx):
        return sample_name(entry.dataset, sample)
    return f'#{sample}'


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


def combine_method_items() -> list[CombineMethodItem]:
    """库里登记的成套方法和参数，按登记顺序；称呼由前端按名字提供。"""
    items: list[CombineMethodItem] = []
    for method in combine_methods().values():
        parameters: list[CombineParameterItem] = [{'name': p.name, 'type': p.type, 'choices': list(p.choices)}
                                                  for p in method.parameters]
        items.append({'name': method.name, 'per_member': method.per_member, 'parameters': parameters})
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


def formula_check_values(dataset: DataSet, samples: Sequence[int] | None, text: str,
                         scope: ComputeScope | None = None) -> FormulaCheckValues:
    """
    即时检查单式公式。解析错误转成库的错误键、文字、字符位置和框；通过解析时检查各样品是否具备所需通道。

    位置是相对原文、从 0 起、左闭右开的字符范围，整个公式都有问题（如为空、太长）时为 None。
    *samples* 为 None 时按全部样品检查；一个样品也没选时不算通过。
    用到数据集里根本没有的通道、或用了 ``y``（标题要看套用的通道）时，没有自动标题。
    *scope* 是公式所在的窗口，写法超出时放进诊断，见 `~plotlib_gui.requests.ComputeRequest`。
    用到别的样品或分组时 ``layered``、``uses_groups`` 为真，要另用 `layered_check_values` 检查。
    """
    return _formula_check(dataset, samples, text, None, scope)[0]


def formula_rows_check_values(dataset: DataSet, samples: Sequence[int] | None, rows: FormulaRows,
                              outputs: Sequence[str], scope: ComputeScope | None = None) -> FormulaCheckValues:
    """
    即时检查分行公式，同 `formula_check_values`；不看套用的通道（界面用共同通道约束选择）。

    解析成功时给出按行规整的变量名、引用的固定通道和是否使用 ``y``。只有一个输出且未使用 ``y`` 时，
    检查阶段返回该变量名作为默认标题。库能定位的错误带字段和相对字段的字符偏移。
    行号从 1 起算，输出栏无行号。整框错误可只返回字段和行号。
    """
    return _formula_check(dataset, samples, list(rows), list(outputs), scope)[0]


def layered_check_values(session: Session, values: LayeredCheckValues) -> FormulaCheckValues:
    """
    检查样品间、分组和高级公式。先解析表达式，再按需调用 `Session.check_compute` 校验数据范围。
    高级公式传入的 ``scope=None`` 允许使用全部层，是否按组取值仍取决于显式选择的方案。

    *values* 是窗口的请求：数据集、样品、各行、输出、X、范围、X 允许误差、分组方案和所在窗口。
    只有一行、变量为空、按每个样品算时，按单式公式检查，输出不用。
    样品、组或组内位置不存在，缺通道，没选方案，X 不一致等都放在 ``diagnostic`` 里，能定位的带行和字符范围。
    各样品需要的通道可能不同（如 ``s3.c5`` 只要 3 号样品有通道 5），所以缺通道不逐个样品列出，``missing`` 为空。
    用了 ``y`` 时用第一个可套用的通道检查，没有可套用的通道时只查写法。
    """
    dataset = session.entry(values['dataset']).dataset
    samples, rows, x = values['samples'], values['rows'], values['x']
    outputs, scope, span = values['outputs'], values['scope'], value_range(values['range'])
    single = len(rows) == 1 and not rows[0][0].strip() and (len(rows[0]) == 2 or rows[0][2] == 'sample')
    check, parsed = _formula_check(dataset, samples, rows[0][1] if single else list(rows),
                                   None if single else list(outputs), scope)
    if parsed is None or not (parsed.layered or span is not None or scope == 'group'):
        return check                                    # 只算单个样品的公式，查写法和通道就够了
    check['missing'] = []
    check['ok'] = samples is None or bool(samples)
    each = [item['id'] for item in compute_channel_items(dataset, samples) if item['id'] != x][:1]
    if not check['ok'] or (parsed.uses_y and not each):
        return check
    chosen = tuple(each) if parsed.uses_y else None
    step = (FormulaStep(rows[0][1], each=chosen) if single else
            FormulaRowsStep(tuple(rows), tuple(outputs), each=chosen))
    try:
        session.check_compute(ComputeRequest(values['dataset'], None if samples is None else tuple(samples), step, x=x,
                                             group_scheme=values['group_scheme'], range=span,
                                             x_tolerance=values['x_tolerance'], scope=scope))
    except (PlotlibError, DesktopError) as error:
        check['ok'] = False
        check['diagnostic'] = _formula_diagnostic(error)
    return check


def x_overview_values(session: Session, values: XCheckValues) -> XOverviewValues:
    """
    计算前的 X 概况：窗口请求（数据集、样品、X、范围、X 允许误差、分组方案）→ 各样品的行数、X 范围和能不能对上。

    只在每组内部比较的计算看 ``group_matches``，几组或全部样品一起算时看 ``matches``；没有按分组看时前者为 None。
    ``common`` 是各样品 X 共有的一段，可以直接填进 X 范围。
    """
    dataset = session.entry(values['dataset']).dataset
    grouped = values['group_scheme'] is not None
    overview = session.x_overview(values['dataset'], values['samples'], x=values['x'],
                                  span=value_range(values['range']), x_tolerance=values['x_tolerance'],
                                  group_scheme=values['group_scheme'])
    positions = dataset.column_positions
    samples: list[XSampleItem] = [{
        'id': item.sample, 'name': sample_name(dataset, item.sample, positions=positions), 'group': item.group,
        'rows': item.rows, 'low': item.low, 'high': item.high, 'step': item.step,
        'difference': item.difference, 'matches': item.matches,
        'group_difference': item.group_difference if grouped else None,
        'group_matches': item.group_matches if grouped else None} for item in overview.samples]
    return {'samples': samples, 'matches': all(item.matches for item in overview.samples),
            'group_matches': all(item.group_matches for item in overview.samples) if grouped else None,
            'common': None if overview.common is None else list(overview.common)}


def _formula_diagnostic(error: PlotlibError | DesktopError) -> FormulaDiagnosticValues:
    """公式的报错 → 诊断：能定位的带行、框和字符范围。"""
    diagnostic: FormulaDiagnosticValues = {'key': error.key, 'message': str(error), 'start': None, 'end': None}
    if isinstance(error, FormulaScopeError):
        diagnostic.update(row=error.row, field='expression', start=error.start, end=error.end)
    if isinstance(error, FormulaError):
        if error.key not in _WHOLE_BOX:
            diagnostic.update(start=error.start, end=error.end)
        diagnostic.update(row=error.row, field=cast(Literal['variable', 'expression', 'output'], error.field))
    return diagnostic


def _formula_check(dataset: DataSet, samples: Sequence[int] | None, formula: str | FormulaRows,
                   outputs: list[str] | None, scope: ComputeScope | None) -> tuple[FormulaCheckValues, Formula | None]:
    """两种公式的即时检查和解析结果（写错时为 None）；*outputs* 为 None 时是单式公式。"""
    try:
        parsed = parse_formula(formula, outputs=outputs)
        check_scope(parsed, scope)
    except (PlotlibError, DesktopError) as error:
        return {'ok': False, 'channels': [], 'missing': [], 'default_title': None,
                'diagnostic': _formula_diagnostic(error)}, None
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
                                 'uses_y': parsed.uses_y, 'layered': parsed.layered, 'uses_groups': parsed.uses_groups}
    if parsed.rows:
        check['variables'] = list(parsed.variables)
    return check, parsed


def compute_preview_values(preview: ComputePreview, rows: int = 20) -> ComputePreviewValues:
    """
    从完整试算中取前 *rows* 行，保留全部列的原顺序和总行数。

    用列位置标记结果列，避免不同样品恰好共用同一通道号时把原列也标成结果。
    对拼接填充的格子写入 None，计算得到的 NaN 和无穷大原样保留。
    非有限值统计来自完整试算，截取可见行不影响统计。
    按样品偏移裁行时另给 ``offsets``：各样品实际用的偏移，None 表示没检出；别的计算不带这个字段。
    重采样的（样品, 源通道）按样品归并，保持 Session 给出的样品和通道顺序；没有插值时为空列表。
    输入中间缺测的（样品, 源通道, 行数）同样按样品归并，通道项带行数；没有缺测时为空列表。
    有单一来源的结果列带 ``source_channel``；原通道和对应不上来源的结果列不带。
    ``layer`` 是结果的层；分组计算里有没编组的样品时另给 ``omitted``，名字从父数据集取。
    限定了 Y 范围而有样品的通道一个点都没有时，另给 ``outside``。
    """
    dataset = preview.dataset
    results = set(preview.new_columns)
    columns: list[ComputePreviewColumnItem] = [{**item, 'is_result': i in results}
                                               for i, item in enumerate(preview_column_items(dataset))]
    for position, channel in preview.source_channels:          # 有单一来源的结果列带上源通道号
        columns[position]['source_channel'] = channel
    total = int(dataset.data.shape[0])
    limits: dict[int, int] = dict(preview.sample_rows)
    column_rows = [limits.get(owner, total) for owner in dataset.sample_idx]     # 每列所属样品的结果行数
    table = [[dataset.data[row, i].item() if row < limit else None for i, limit in enumerate(column_rows)]
             for row in range(min(rows, total))]
    positions = dataset.column_positions
    nonfinite: list[ComputeNonfiniteItem] = [
        {'id': sample, 'name': sample_name(dataset, sample, positions=positions), 'rows': count}
        for sample, count in preview.nonfinite]
    grouped: dict[int, list[int]] = {}
    for sample, channel in preview.resampled:
        grouped.setdefault(sample, []).append(channel)
    resampled: list[ComputeResampledItem] = [
        {'id': sample, 'name': sample_name(dataset, sample, positions=positions), 'channels': channels}
        for sample, channels in grouped.items()]
    gap_channels: dict[int, list[ComputeGapChannelItem]] = {}
    source_positions = preview.source.column_positions
    for sample, channel, count in preview.gaps:
        gap_channels.setdefault(sample, []).append({'channel': channel, 'count': count})
    gaps: list[ComputeGapItem] = [
        {'id': sample, 'name': sample_name(preview.source, sample, positions=source_positions), 'channels': channels}
        for sample, channels in gap_channels.items()]           # 缺测的是输入，名字从父数据集取
    values: ComputePreviewValues = {'columns': columns, 'rows': table, 'row_count': total, 'nonfinite': nonfinite,
                                    'resampled': resampled, 'gaps': gaps, 'layer': preview.layer}
    if preview.omitted:
        values['omitted'] = [{'id': sample, 'name': sample_name(preview.source, sample, positions=source_positions)}
                             for sample in preview.omitted]
    if preview.outside:                                         # 限定了 Y 范围，却一个点都没有的样品和通道
        outside: dict[int, list[int]] = {}
        for sample, channel in preview.outside:
            outside.setdefault(sample, []).append(channel)
        values['outside'] = [
            {'id': sample, 'name': sample_name(preview.source, sample, positions=source_positions),
             'channels': channels}
            for sample, channels in outside.items()]
    if preview.offsets:                                         # 按样品偏移裁行时才有：各样品实际用的偏移
        values['offsets'] = [{'id': sample, 'name': sample_name(dataset, sample, positions=positions), 'value': value}
                             for sample, value in preview.offsets]
    return values


def point_source_items(session: Session, dataset_id: int) -> list[PointSourceItem]:
    """
    能给这个数据集当裁行偏移的点结果：父数据集是它、库的 `plotlib.points` 能读出来的派生数据集，按编号。

    每项带显示名（同下拉框，同名时补来源）和点所在的源通道号（从小到大）。数据集不存在时为空。
    起始点结果之外，以后寻峰这类每个源通道三列的点结果也自动在内。
    """
    parent = session.datasets.get(dataset_id)
    if parent is None:
        return []
    names = {option['id']: option['name'] for option in dataset_options(session)}
    items: list[PointSourceItem] = []
    for entry in session.datasets.values():
        if not (isinstance(entry.source, DerivedSource) and entry.source.parent_id == dataset_id):
            continue
        try:
            found = points(entry.dataset, parent.dataset)
        except PlotlibError:                                    # 不是点结果，或对不上这个数据集
            continue
        if found:
            items.append({'id': entry.id, 'name': names[entry.id],
                          'channels': sorted({channel for _, channel in found})})
    return items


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


def figure_title(batch: Batch, key: FigureKey) -> str:
    """
    一张图的名字：用户起的名字，没起过时用默认名。目录、图窗标题、选页框、提示和导出文件名都从这里取。

    键为 ``None`` 的是 Plotly 的「全部页」，整批的名字由 `batch_title` 给。
    """
    return custom_figure_name(batch, key) or default_figure_title(batch, key)


def custom_figure_name(batch: Batch, key: FigureKey) -> str | None:
    """用户给一张图（或 Plotly 的「全部页」）起的名字，没起过时为 None。"""
    return batch.pages_name if key is None else batch.entry(key).name


def default_figure_title(batch: Batch, key: FigureKey) -> str:
    """没起过名时的图名：样品名或组名；没有名字的图，一批只有一张时用图类型，有几张时用图键。"""
    if key is None:
        return ui_text('result.all_pages')
    if name := batch.figures[key].spec.name:
        return name
    if len(batch.figures) > 1:
        return str(key)
    return ui_text('result.kind_bar' if isinstance(batch.recipe.request, BarRequest) else 'result.kind_curve')


def figure_titles(batch: Batch) -> dict[FigureKey, str]:
    """
    一批结果在目录里列出的条目：``{图的键: 图名}``，一个条目对应一个窗口，不含从目录删掉的图。

    Matplotlib 一张图一条。Plotly 批次在目录显示键为 ``None`` 的「全部页」；独立页仍使用结果容器里的真实图键，
    用于选页、打开和编辑。
    """
    keys: list[FigureKey] = [None] if batch.recipe.request.backend == 'plotly' else [*batch.listed]
    return {key: figure_title(batch, key) for key in keys}


def batch_title(session: Session, batch: Batch) -> str:
    """一批的完整标题：编号、名字（没起过时用数据集名）和列出的图数（Plotly 写后端名）。"""
    return ui_text('result.batch_title', id=batch.id,
                   dataset=batch.name or session.entry(batch.recipe.dataset_id).name, detail=_batch_detail(batch))


def _batch_detail(batch: Batch) -> str:
    plotly = batch.recipe.request.backend == 'plotly'
    return 'Plotly' if plotly else ui_count('result.figure_count', len(figure_titles(batch)))


def _result_item(session: Session, batch: Batch, windows: Mapping[WindowKey, WindowState],
                 active: WindowKey | None) -> ResultItem:
    titles = figure_titles(batch)
    figures: list[ResultFigureItem] = []
    for key, title in titles.items():
        state = windows.get((batch.id, key), 'closed')
        figures.append({'key': key, 'title': title, 'window_state': state,
                        'active': state == 'visible' and active == (batch.id, key),
                        'custom_name': custom_figure_name(batch, key),
                        'default_title': default_figure_title(batch, key)})
    dataset_id = batch.recipe.dataset_id
    name = session.entry(dataset_id).name
    # title 是拼好的整行（提示、无障碍和兼容用）；dataset_name、detail_label 给目录分开绘制正文和副标签
    return {'id': batch.id,
            'title': batch_title(session, batch),
            'dataset': dataset_id,
            'figures': figures,
            'dataset_name': name,
            'detail_label': _batch_detail(batch),
            'custom_name': batch.name,
            'removed_count': len(batch.removed)}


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


# ============================================================================
# 数据集工作台（L62 / D40）
# ============================================================================

def edit_operation_items() -> list[EditOperationItem]:
    """
    按登记顺序将库处理操作投影成工作台的表单描述。

    每个参数包含名称、类型、是否接受 None 及显式登记的约束，包括可选值、下限、顺序、候选来源和排除关系。
    函数签名存在默认值时提供 ``default``，按 `~plotlib_gui.forms.edit_param_value` 转换为界面值，None 原样保留。
    返回值包含当前进程通过 `plotlib.register_edit` 新增的操作，前端使用同一套字段生成逻辑。
    """
    items: list[EditOperationItem] = []
    for spec in edit_operations().values():
        parameters: list[EditParameterItem] = []
        for parameter in spec.parameters:
            item: EditParameterItem = {'name': parameter.name, 'type': parameter.type, 'optional': parameter.optional}
            if parameter.name in spec.defaults:
                default = spec.defaults[parameter.name]
                item['default'] = None if default is None else edit_param_value(parameter.type, default)
            if parameter.choices:
                item['choices'] = list(parameter.choices)
            if parameter.minimum is not None:
                item['minimum'] = parameter.minimum
            if parameter.none_means is not None:
                item['none_means'] = parameter.none_means
            if parameter.ordered:
                item['ordered'] = True
            if parameter.source is not None:
                item['source'] = parameter.source
            if parameter.exclude is not None:
                item['exclude'] = parameter.exclude
            parameters.append(item)
        items.append({'name': spec.name, 'parameters': parameters})
    return items


def edit_draft_state(session: Session, draft: DatasetDraft) -> EditDraftState:
    """
    数据集处理草稿的状态：底数据集、锁定与能否撤销重做、当前结果的样品和通道、能用的点结果、拼接的候选数据集、
    历史和位置。

    点结果只在 ``draft.points_usable`` 时列出：底数据集的派生数据集里，库的 `plotlib.points` 能对上当前结果的，
    每项带源通道和各样品参与检测的通道（含没检出的）。不可用时列表为空，``points_reason`` 给出原因。
    拼接的候选（``datasets``）是底数据集以外的已登记数据集，写法同 `dataset_options`。
    历史包含可重做的步骤，说明见 `edit_step_summary`；``history_index`` 是已应用的步数。
    ``table_type``、``title_issue``、``channel_titles`` 始终提供，分别表示当前表类型、
    已提交结果的首处标题冲突及输出表的多标题通道候选。尚未提交的格编辑由工作台独立维护。
    """
    current = draft.current
    usable = draft.points_usable
    issue = current.dataset_error() if isinstance(current, OutputTable) else None
    return {'base': {'id': draft.base_id, 'name': draft.base_name}, 'locked': draft.locked, 'dirty': draft.dirty,
            'can_undo': draft.can_undo, 'can_redo': draft.can_redo,
            'samples': sample_items(current), 'channels': channel_items(current),
            'point_sources': _edit_point_sources(session, draft.base_id, current) if usable else [],
            'points_reason': None if usable else ui_text('editdataset.points_output' if draft.table_type == 'output'
                                                         else 'editdataset.points_changed'),
            'datasets': [option for option in dataset_options(session) if option['id'] != draft.base_id],
            'history': [{'kind': step.kind, 'summary': edit_step_summary(step)}  # type: ignore[typeddict-item]
                        for step in draft.history],
            'history_index': draft.position,
            'table_type': draft.table_type,
            'title_issue': title_issue_values(issue) if issue is not None else None,
            'channel_titles': _channel_titles(current) if isinstance(current, OutputTable) else []}


def title_issue_values(error: PlotlibError) -> EditTitleIssueValues:
    """同一通道标题不一致的报错（``dataset.unit_mismatch``）给窗口说明和定位；列位置从 0 数，文字里从 1 数。"""
    values = error.values
    return {'message': _table_error_text(error) or str(error), 'column': cast(int, values['column']),
            'sample': cast(int, values['sample']), 'channel': cast(int, values['channel']),
            'expected': str(values['expected']), 'unit': str(values['unit'])}


def _channel_titles(dataset: DataSet) -> list[ChannelTitlesItem]:
    """输出表的通道候选：每个通道有哪些标题、各是哪些样品用的，以及没有这个通道的样品。"""
    samples = list(dict.fromkeys(dataset.sample_idx))
    titles: dict[int, dict[str, list[int]]] = {}
    for sample, channel, unit in zip(dataset.sample_idx, dataset.channel_idx, dataset.units):
        titles.setdefault(channel, {}).setdefault(unit, []).append(sample)
    return [{'id': channel, 'titles': list(found.items()),
             'missing': [sample for sample in samples if not any(sample in used for used in found.values())]}
            for channel, found in sorted(titles.items())]


def data_export_scope(dataset: DataSet) -> DataExportScopeValues:
    """
    一份要导出的数据：行列数、样品数，以及各布局、格式写不写得出（原因按界面语言，能写为 None）。

    资格由库的 `plotlib.DataSet.save_error` 判断；报错文字换成界面的说法，行号、列号从 1 数。
    """
    def reason(layout: DataExportLayout, table_format: DataExportFormat) -> str | None:
        error = dataset.save_error(layout, format=table_format)
        return None if error is None else _save_error_text(error)

    return {'rows': int(dataset.data.shape[0]), 'columns': len(dataset.names), 'samples': len(set(dataset.sample_idx)),
            'issues': {layout: {table_format: reason(layout, table_format) for table_format in DATA_EXPORT_FORMATS}
                       for layout in DATA_EXPORT_LAYOUTS}}


DATA_EXPORT_LAYOUTS: tuple[DataExportLayout, ...] = ('standard', 'plain')
DATA_EXPORT_FORMATS: tuple[DataExportFormat, ...] = ('csv', 'xlsx')


def _save_error_text(error: PlotlibError) -> str:
    """写不出文件的原因：有界面文案的（``data_export.issue_*``）用它，其余用表格报错的文案或库的原文。"""
    values = dict(error.values)
    for name in ('row', 'column'):
        if isinstance(position := values.get(name), int):
            values[name] = position + 1
    if (row_name := _TABLE_ROW_NAMES.get(str(values.get('field')))) is not None:
        values['field'] = ui_text(row_name)
    try:
        return ui_text(f"data_export.issue_{error.key.removeprefix('save.')}", **values)
    except KeyError:
        return _table_error_text(error) or str(error)


def _edit_point_sources(session: Session, base_id: int, current: DataSet) -> list[EditPointSourceItem]:
    """底数据集的点结果里能对上 *current* 的，按编号；底数据集删了也照找（看派生记录的父编号）。"""
    names = {option['id']: option['name'] for option in dataset_options(session)}
    items: list[EditPointSourceItem] = []
    for entry in session.datasets.values():
        if not (isinstance(entry.source, DerivedSource) and entry.source.parent_id == base_id):
            continue
        try:
            found = points(entry.dataset, current)
        except PlotlibError:                                    # 不是点结果，或对不上当前结果
            continue
        if not found:
            continue
        coverage: dict[int, list[int]] = {}
        for sample, channel in found:
            coverage.setdefault(sample, []).append(channel)
        items.append({'id': entry.id, 'name': names[entry.id], 'channels': sorted({c for _, c in found}),
                      'coverage': [EditPointCoverage(sample=sample, channels=sorted(channels))
                                   for sample, channels in coverage.items()]})
    return items


def workbench_table_values(dataset: DataSet) -> WorkbenchTableValues:
    """
    已登记数据集给数据集工作台的只读表格：全部列、和列等序的实际列名、父列和原始列（内部编码，
    非负是列位置、-1 是没有来源）、总行数、按需取数（同 `edit_result_values`：末尾补齐的格子为 None）。
    """
    return _table_values(dataset)


def _table_values(dataset: DataSet) -> WorkbenchTableValues:
    """工作台表格的共用部分；列、来源和取数回调来自同一份数据集。"""
    positions = dict(dataset.column_positions)
    data = dataset.data
    limits = []
    for column in range(data.shape[1]):
        filled = np.flatnonzero(~np.isnan(data[:, column]))
        limits.append(int(filled[-1]) + 1 if filled.size else 0)

    def reader(row: int, sample: int, channel: int) -> float | int | complex | None:
        position = positions.get((sample, channel))
        if position is None or not 0 <= row < limits[position]:
            return None
        return data[row, position].item()

    return {'columns': preview_column_items(dataset), 'column_names': list(dataset.names),
            'father': [int(i) for i in dataset.father_idx], 'initial': [int(i) for i in dataset.initial_idx],
            'row_count': int(data.shape[0]), 'reader': reader}


def edit_result_values(preview: EditPreview) -> EditResultValues:
    """
    草稿结果给结果视图：全部列、总行数、按需取数，以及最近一步裁行的明细（别的步骤为空、``x`` 为 None）。
    ``column_names`` 是和 ``columns`` 同序的实际列名（``dataset.names``），供按名字筛选；``father``、``initial``
    是各列的来源（父列指向草稿的底数据集，见 `workbench_table_values`）。

    取数 ``reader(行, 样品号, 通道号)``：超出这一列有效行数（末尾补齐的 NaN）、没有这一列时为 None，
    列中间的 NaN 和无穷原样给出。列和取数回调来自同一份结果。

    ``range_labels`` 是工作台显示的各列裁切区间（和 ``starts`` 同键），按界面口径从 1 数、两头都含：
    「第 a～b 行」，只有一行时「第 a 行」，裁空时「（空）」，没检出时「未检出」。
    """
    labels: dict[tuple[int, int], str] = {}
    ends = dict(preview.ends)
    for key, start in preview.starts:
        end = ends.get(key)
        if start is None or end is None:
            labels[key] = ui_text('editdataset.undetected')
        elif end <= start:
            labels[key] = ui_text('editdataset.empty_text')
        elif end - start == 1:
            labels[key] = ui_text('editdataset.bound_row', row=end)
        else:
            labels[key] = ui_text('editdataset.range_rows', start=start + 1, end=end)
    return {**_table_values(preview.dataset),
            'sample_rows': dict(preview.sample_rows), 'starts': dict(preview.starts), 'ends': dict(preview.ends),
            'undetected': list(preview.undetected), 'x': cast(ComputeX, preview.x), 'range_labels': labels}


def edit_table_error_values(error: PlotlibError | DesktopError) -> EditTableErrorValues:
    """
    表格提交失败的报错给表格定位：库的报错参数按报错键换成统一的（field, row, column）。

    数据格不是数、一行比表头宽 → ``('data', 行, 列)``；数据行标签格不空 → ``('label', 行, None)``；
    样品号 → ``('sample', None, 列)``；来源、名字、标题 → ``(那一行, None, 列)``；同一通道标题对不上 →
    ``('unit', None, 列)``；表头整体写错等没法定位的都为 None。行列从 0 数，列不算标签列。

    能定位的报错文字由界面按界面口径重新生成（行号、列号从 1 数，行名用表格里的称呼），定位坐标照旧从 0 数；
    没法定位的报错用库的原文。
    """
    values = error.values
    field: str | None = None
    row = column = None
    if error.key in ('editdataset.table_cell', 'editdataset.table_width'):
        field, row, column = 'data', values['row'], values['column']
    elif error.key == 'editdataset.table_row_label':
        field, row = 'label', values['row']
    elif error.key == 'editdataset.table_sample':
        field, column = 'sample', values['column']
    elif error.key in ('editdataset.table_lineage', 'editdataset.table_text'):
        field, column = str(values['field']), values['column']
    elif error.key == 'dataset.unit_mismatch':
        field, column = 'unit', values['column']
    message = _table_error_text(error)
    return {'key': error.key, 'message': str(error) if message is None else message, 'field': field,
            'row': cast(int | None, row), 'column': cast(int | None, column)}


_TABLE_ERROR_TEXTS = {      # 库的表格报错键 → 界面的文案键（行号、列号从 1 数）
    'editdataset.table_cell': 'editdataset.error_cell',
    'editdataset.table_width': 'editdataset.error_width',
    'editdataset.table_row_label': 'editdataset.error_row_label',
    'editdataset.table_sample': 'editdataset.error_sample',
    'editdataset.table_lineage': 'editdataset.error_lineage',
    'editdataset.table_text': 'editdataset.error_text',
    'dataset.unit_mismatch': 'editdataset.error_unit_mismatch',
}
_TABLE_ROW_NAMES = {'sample': 'editdataset.header_sample', 'name': 'editdataset.header_name',
                    'unit': 'editdataset.header_unit', 'father': 'editdataset.header_father',
                    'initial': 'editdataset.header_initial'}


def _table_error_text(error: PlotlibError | DesktopError) -> str | None:
    """能定位的表格报错按界面口径重写；行、列加 1，``field`` 换成表格里的行名。不认识的键为 None。"""
    key = _TABLE_ERROR_TEXTS.get(error.key)
    if key is None:
        return None
    values = dict(error.values)
    for name in ('row', 'column'):
        position = values.get(name)
        if isinstance(position, int):
            values[name] = position + 1
    if 'field' in values:
        row_name = _TABLE_ROW_NAMES.get(str(values['field']))
        values['field'] = values['field'] if row_name is None else ui_text(row_name)
    return ui_text(key, **values)


def edit_step_summary(step: EditStep | StepNote) -> str:
    """
    一步数据集处理的说明（当前界面语言），草稿历史和目录悬停共用。

    处理操作按登记名取文案模板 ``editdataset.summary_<登记名>``，参数按类型写成文字（见 `_param_text`）：
    行号按界面口径（起点第 s + 1 行，终点第 e 行，删第 a + 1～b 行），通道写 ``cN``，没写的取库函数的默认值。
    几项内置操作的模板要拼条件或分情况，由 `_SUMMARY_COMPOSERS` 组句；没有模板的（脚本登记的）写成
    「登记名：参数 = 值，…」，只列写了的参数。从工程文件读回的步骤直接用存下的文字。
    """
    if isinstance(step, StepNote):
        return step.summary
    if isinstance(step, ConvertTable):
        if step.step is not None:
            return ui_text('editdataset.summary_convert_then', step=edit_step_summary(step.step))
        return ui_text(f'editdataset.summary_to_{step.to}')
    if isinstance(step, EditTable):
        count = step.cell_count if step.cells is None else len(step.cells)      # 派生记录里只留了格数
        if count is not None and step.rows is not None:
            return ui_text('editdataset.summary_edit_cells', count=count, rows=step.rows)
        rows, columns = step.shape if step.shape is not None else (0, 0)
        return ui_text('editdataset.summary_edit_table', rows=rows, columns=columns)
    texts = {parameter.name: _param_text(parameter, step.value(parameter.name)) for parameter in step.spec.parameters}
    compose = _SUMMARY_COMPOSERS.get(step.name)
    if compose is not None:
        return compose(step, texts)
    try:
        return ui_text(f'editdataset.summary_{step.name}', **texts)
    except KeyError:                                # 没有模板（或模板用了别的占位符）：通用写法
        return ui_text('editdataset.summary_operation', name=step.name,
                       params=_joined(f'{key} = {texts[key]}' for key, _ in step.params))


def _param_text(parameter: EditParameter, value: Any) -> str:
    """一个参数写成说明里的文字，按参数类型；None 按类型写「不限」「全部样品」「不加」等。"""
    kind = parameter.type
    if value is None:
        if kind == 'samples':
            return ui_text('editdataset.all_samples')
        if kind == 'channels':
            return ui_text('editdataset.all_channels' if parameter.exclude is not None else 'editdataset.every_channel')
        if kind == 'x':
            return ui_text('editdataset.x_none')
        if kind == 'text':
            return ui_text('editdataset.value_unchanged')
        return ui_text('editdataset.bound_unbounded')
    if kind == 'x':
        return ui_text('compute.x_index') if value == 'index' else f'c{value}'
    if kind == 'choice':                            # 选项优先用本地化文字（脚本登记的操作也能命中）
        return _choice_text(parameter.name, value)
    if isinstance(value, str):
        return value if value or kind != 'text' else ui_text('editdataset.empty_text')
    if kind == 'channel':
        return f'c{value}'
    if kind == 'channels':
        return _joined(f'c{channel}' for channel in value)
    if kind in ('samples', 'texts'):
        return _joined(map(str, value))
    if kind == 'bool':
        return ui_text('editdataset.value_yes' if value else 'editdataset.value_no')
    if kind == 'channel_texts':
        return _joined(f'c{channel} → {text}' for channel, text in value)
    if kind == 'sample_texts':
        return _joined(f'{sample} → {text}' for sample, text in value)
    if kind == 'row_start':
        return _bound_text(value, shift=1)
    if kind == 'row_end':
        return _bound_text(value)
    if kind == 'row_ranges':
        return _joined(str(start + 1) if end - start == 1 else f'{start + 1}～{end}'
                       for start, end in value if end > start)
    if isinstance(value, (FromDataset, DatasetSnapshot)):
        return f'#{value.dataset_id}'
    return str(value)


def _choice_text(parameter: str, value: object) -> str:
    """选项的显示文字：``editdataset.choice_<参数>_<值>``，没有这个键时写原值。"""
    try:
        return ui_text(f'editdataset.choice_{parameter}_{value}')
    except KeyError:
        return str(value)


def _trim_summary(step: EditOperation, texts: dict[str, str]) -> str:
    length = step.value('length')
    end = texts['end'] if length is None else ui_text('editdataset.bound_length', length=length)
    return ui_text('editdataset.summary_trim_rows', channels=texts['channels'], start=texts['start'], end=end,
                   x=texts['x'])


def _delete_rows_summary(step: EditOperation, texts: dict[str, str]) -> str:
    if step.value('samples') is None:
        return ui_text('editdataset.summary_delete_rows', ranges=texts['ranges'])
    return ui_text('editdataset.summary_delete_rows_samples', ranges=texts['ranges'], samples=texts['samples'])


def _delete_channels_summary(step: EditOperation, texts: dict[str, str]) -> str:
    conditions = [ui_text(f'editdataset.cond_{name}', values=texts[name])
                  for name in ('samples', 'channels', 'units', 'names') if step.value(name) is not None]
    return ui_text('editdataset.summary_delete_channels', conditions=_joined(conditions))


def _mask_rows_summary(step: EditOperation, texts: dict[str, str]) -> str:
    key = 'editdataset.summary_mask_rows_keep' if step.value('keep') else 'editdataset.summary_mask_rows_drop'
    return ui_text(key, channel=texts['channel'], low=texts['low'], high=texts['high'], samples=texts['samples'])


def _sort_rows_summary(step: EditOperation, texts: dict[str, str]) -> str:
    order = ui_text('editdataset.order_descending' if step.value('descending') else 'editdataset.order_ascending')
    return ui_text('editdataset.summary_sort_rows', channel=texts['channel'], order=order, samples=texts['samples'])


_SUMMARY_COMPOSERS: dict[str, Callable[[EditOperation, dict[str, str]], str]] = {
    'trim_rows': _trim_summary,
    'delete_rows': _delete_rows_summary,
    'delete_channels': _delete_channels_summary,
    'set_units': lambda step, texts: ui_text('editdataset.summary_set_units', changes=texts['units']),
    'rename_samples': lambda step, texts: ui_text('editdataset.summary_rename_samples', changes=texts['names']),
    'mask_rows': _mask_rows_summary,
    'sort_rows': _sort_rows_summary,
    'drop_empty_rows': lambda step, texts: ui_text('editdataset.summary_drop_empty_rows',
                                                   how=_choice_text('how', step.value('how')),
                                                   channels=texts['channels'], samples=texts['samples']),
}


def _bound_text(bound: RowBound, *, shift: int = 0) -> str:
    """裁行边界的说明：不限、第几行（加上 *shift*）、点结果（显示来源编号）或按通道的行号快照。"""
    source = bound.source if isinstance(bound, RowsSnapshot) else bound
    if isinstance(source, RowsFromPoints):
        if source.channel is None:
            return ui_text('editdataset.bound_points', dataset=source.dataset_id)
        return ui_text('editdataset.bound_points_channel', dataset=source.dataset_id, channel=source.channel)
    if isinstance(bound, RowsSnapshot):
        return ui_text('editdataset.bound_rows')
    if not isinstance(bound, int):
        return ui_text('editdataset.bound_unbounded')
    return ui_text('editdataset.bound_row', row=bound + shift)
