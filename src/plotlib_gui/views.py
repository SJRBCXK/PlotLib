"""将会话中的数据与绘图结果转换为面板可显示的条目。

用数据集编号、批次号和图键维持身份，界面可以单独处理同名显示、排序和可选来源。

每个函数只读、不改，每次调用现算一份新数据，接线层收到 Session 的通知后调用，再交给组件的 ``set_…`` 方法。
跟数据集有关的函数收 `DataSet` 或 `Group` 本身，不收编号：接线层自己 ``session.entry(编号)`` 取出来（读直接读）。
"""

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import cast

from plotlib.dataset import DataSet
from plotlib.group import Group, GroupBuilder
from plotlib.plan import channel_unit, sample_name

from .i18n import ui_count, ui_text
from .records import Batch, DatasetEntry, DerivedSource, FileSource
from .requests import BarRequest
from .session import Session
from .view_types import (ChannelItem, DatasetItem, DatasetOption, FigureKey, GroupConfigValues, GroupItem,
                         GroupOptions, GroupPlanner, PreviewColumnItem, ResultFigureItem, ResultItem, SampleItem,
                         WindowState)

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
    数据集目录：每个数据集一项，派生数据集带上父数据集的编号，悬停提示带上来源。

    Returns
    -------
    list of DatasetItem
        ``parent`` 对导入的数据集为 None，对派生的为来源编号。来源已删除时仍是原编号，
        编号只增不重用，所以它不会指到别的数据集上，目录找不到父项就显示在顶层。
        ``source`` 是悬停提示的第二行：导入的为完整文件路径，派生的为父数据集名称（父数据集已删除时为 ``#编号``）。
        悬停提示用于区分目录中的同名数据集。
    """
    return [{'id': entry.id, 'name': entry.name, 'parent': _parent_id(entry), 'source': _source_detail(session, entry)}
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
    Plotly 的一批在一个窗口里翻页显示（逐页列出留给 D04），只有一条，键为 None，名为「全部页」。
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
    return {'id': batch.id,
            'title': ui_text('result.batch_title', id=batch.id, dataset=session.entry(dataset_id).name, detail=detail),
            'dataset': dataset_id,
            'figures': figures}
