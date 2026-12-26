"""读写 PlotLib 工程文件（``.plb``），保存数据集、分组方案和绘图批次的当前设置。

工程文件是一个 ZIP::

    project.json            版本、目录及绘图设置（UTF-8）
    data/d1.npy             数据集 1 的数值，原样保留类型、空值和复数
    data/d1.columns.json    数据集 1 每一列的样品号、名字、标题和来源列

``project.json`` 的结构就是本模块里 `_Document` 等几个 dataclass，绘图设置、单图修改和计算设置直接用各自的 dataclass。
编解码依据字段类型处理嵌套对象，缺省值和显式清除按以下规则区分。

- 默认值是 None、现在也是 None 的字段不写，整个没设置的样式不写，其余都写出。读的时候缺少的字段用默认值，
  没有默认值的报错，多出的字段报错。单图修改里「没改」不写，「清除」写 ``null``。
- 同一个位置能放几种对象时写 ``kind`` 区分，取值见 `_KINDS`。
- 列表读回来一律是元组，只有分组成员 ``num`` 保持列表。
- 非有限浮点数用带类型标记的对象表示，例如正无穷写成 ``{"float": "inf"}``。只在数值字段解析这种标记。

读写接口以 `~plotlib_gui.records.ProjectContent` 为边界，不依赖 Qt。图形由会话根据保存的设置重新绘制。
"""
import json
import math
import re
import sys
import zipfile
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import MISSING, dataclass, fields, is_dataclass
from datetime import datetime
from functools import cache
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from types import NoneType, UnionType
from typing import Any, Literal, TypeAliasType, Union, get_args, get_origin, get_type_hints

import numpy as np

from plotlib import plot_spec
from plotlib.dataset import DataSet
from plotlib.errors import PlotlibError
from plotlib.figure_editor import _UNSET, FigurePatch, _Unset
from plotlib.files import replacing
from plotlib.group import Group
from plotlib.plan import channel_unit
from plotlib.plot_spec import FigureRef, LineStyle, ScatterStyle

from .errors import DesktopValueError
from .records import (BatchRecipe, DatasetEntry, DatasetSource, DerivedSource, FigureEntry, FileSource, ProjectContent,
                      SavedBatch, StepNote)
from .requests import (BarRequest, CombineStep, ComputeRequest, CurveRequest, FormulaRowsStep, FormulaStep,
                       OperationStep, PerSampleValues, PlotRequest, PointOffsets)
from .views import edit_step_summary

SCHEMA_VERSION = 1
_FORMAT = 'plotlib-project'
_MAIN = 'project.json'
_LINE = 120             # JSON 里一行最多多少个字符，放得下的列表和对象写在一行


class ProjectError(DesktopValueError):
    """工程文件打不开或存不了。文件内容有误时，``values['path']`` 是出错的位置，如 ``batches[0].request.by``。"""


# ============================================================================
# project.json 和 columns.json 的结构
# ============================================================================

@dataclass(frozen=True)
class _NextIds:
    dataset: int
    batch: int


@dataclass(frozen=True)
class _Summary:
    """数据集概况，给直接看文件的人和程序参考，打开时不用。"""

    rows: int
    samples: int
    channels: tuple[str, ...]


@dataclass(frozen=True)
class _DerivedItem:
    """派生数据集的来源。*parents* 现在只有一个编号，写成列表是为以后记录多个来源留的。"""

    parents: tuple[int, ...]
    description: str
    compute: ComputeRequest | None = None
    edits: tuple[StepNote, ...] | None = None


@dataclass(frozen=True)
class _SchemeItem:
    name: str
    groups: tuple[dict[str, Any], ...]


@dataclass(frozen=True)
class _DatasetItem:
    id: int
    name: str
    source: FileSource | _DerivedItem
    schemes: tuple[_SchemeItem, ...] = ()
    summary: _Summary | None = None


@dataclass(frozen=True)
class _FigureItem:
    ref: FigureRef
    name: str | None = None
    removed: bool = False
    patches: tuple[FigurePatch, ...] = ()


@dataclass(frozen=True)
class _BatchItem:
    id: int
    created: datetime
    request: PlotRequest
    name: str | None = None
    pages_name: str | None = None
    group_scheme: str | None = None
    groups: tuple[dict[str, Any], ...] = ()
    next_layer: int = 1
    figures: tuple[_FigureItem, ...] = ()


@dataclass(frozen=True)
class _Document:
    format: str
    schema_version: int
    next_ids: _NextIds
    datasets: tuple[_DatasetItem, ...] = ()
    batches: tuple[_BatchItem, ...] = ()
    plotlib_version: str | None = None
    saved: datetime | None = None


@dataclass(frozen=True)
class _ColumnItem:
    sample: int
    name: str
    title: str
    father: int
    initial: int


@dataclass(frozen=True)
class _ColumnsDocument:
    columns: tuple[_ColumnItem, ...]


_KINDS: dict[type, str] = {
    CurveRequest: 'curve', BarRequest: 'bar',
    OperationStep: 'operation', FormulaStep: 'formula', FormulaRowsStep: 'formula_rows', CombineStep: 'combine',
    LineStyle: 'line', ScatterStyle: 'scatter',
    PerSampleValues: 'by_sample', PointOffsets: 'points',
    FileSource: 'file', _DerivedItem: 'derived',
}
_FREE_KINDS = {_KINDS[cls]: cls for cls in (PerSampleValues, PointOffsets)}     # 能出现在计算参数里的对象

# 旧版本的 project.json 升到下一版：{旧版本号: 函数}，逐版调用
_UPGRADES: dict[int, Callable[[dict[str, Any]], dict[str, Any]]] = {}


# ============================================================================
# 公开接口
# ============================================================================

def write_project(content: ProjectContent, path: str | Path) -> None:
    """
    把 *content* 写成工程文件。先写同目录的临时文件再替换，出错时原有的文件不变。

    Parameters
    ----------
    content : ProjectContent
        要存的内容，由 `~plotlib_gui.session.Session.content` 给出。
    path : str or Path
        文件路径，已有的会被替换。

    Raises
    ------
    ProjectError
        设置无法编码，或写入内容未通过回读校验。
    OSError
        写不进去，如文件夹不存在、磁盘已满。
    """
    text = _dumps(_encode(_document(content), ''))
    _decode(_loads(text.encode('utf-8', 'surrogatepass'), _MAIN), _Document, '')    # 写之前确认读得回来
    with replacing(Path(path)) as temporary, zipfile.ZipFile(temporary, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(_MAIN, text.encode('utf-8', 'surrogatepass'))
        for entry in content.datasets:
            dataset = entry.dataset.ensure_updated()
            columns = _ColumnsDocument(tuple(
                _ColumnItem(int(sample), str(name), str(title), int(father), int(initial)) for
                sample, name, title, father, initial in zip(dataset.sample_idx, dataset.names, dataset.units,
                                                            dataset.father_idx, dataset.initial_idx)))
            archive.writestr(_columns_name(entry.id), _dumps(_encode(columns, '')).encode('utf-8', 'surrogatepass'))
            info = zipfile.ZipInfo(_data_name(entry.id), datetime.now().timetuple()[:6])
            info.compress_type, info.compress_level = zipfile.ZIP_DEFLATED, 1       # 数值压得再狠也小不了多少，只会慢
            with archive.open(info, 'w', force_zip64=True) as stream:
                np.lib.format.write_array(stream, np.asarray(dataset.data), allow_pickle=False)


def read_project(path: str | Path) -> ProjectContent:
    """
    读出工程文件的内容并校验，不画图。

    Parameters
    ----------
    path : str or Path
        工程文件。

    Returns
    -------
    ProjectContent
        数据集带着分组方案，批次只有配方和目录状态。交给 `~plotlib_gui.session.Session.prepare` 画图。

    Raises
    ------
    ProjectError
        不是工程文件（``error.project.not_project``）、由更新版本的程序保存（``error.project.newer``）、
        文件损坏（``error.project.damaged``）或内容有误，后一种说明位置。
    OSError
        文件不存在或没有权限。
    """
    path = Path(path)
    try:
        archive = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        raise ProjectError('error.project.not_project', name=path.name) from None
    with archive:
        if _MAIN not in archive.namelist():
            raise ProjectError('error.project.not_project', name=path.name)
        raw = _loads(_member(archive, _MAIN), _MAIN)
        if not isinstance(raw, dict) or raw.get('format') != _FORMAT:
            raise ProjectError('error.project.not_project', name=path.name)
        document: _Document = _decode(_upgraded(raw), _Document, '')
        _check_ids(document)
        datasets = tuple(_dataset_entry(archive, item, f'datasets[{index}]')
                         for index, item in enumerate(document.datasets))
    batches = tuple(_saved_batch(item, f'batches[{index}]') for index, item in enumerate(document.batches))
    return ProjectContent(datasets=datasets, batches=batches, next_dataset_id=document.next_ids.dataset,
                          next_batch_id=document.next_ids.batch)


# ============================================================================
# 会话记录 ↔ 文件结构
# ============================================================================

def _data_name(dataset_id: int) -> str:
    return f'data/d{dataset_id}.npy'


def _columns_name(dataset_id: int) -> str:
    return f'data/d{dataset_id}.columns.json'


def _library_version() -> str | None:
    """装着的 PlotLib 版本，直接从源码目录运行、没安装时为 None。"""
    try:
        return version('plotlib')
    except PackageNotFoundError:
        return None


def _document(content: ProjectContent) -> _Document:
    """会话内容 → `_Document`。"""
    return _Document(format=_FORMAT, schema_version=SCHEMA_VERSION, plotlib_version=_library_version(),
                     saved=datetime.now().astimezone().replace(microsecond=0),
                     next_ids=_NextIds(content.next_dataset_id, content.next_batch_id),
                     datasets=tuple(_dataset_item(entry) for entry in content.datasets),
                     batches=tuple(_batch_item(batch) for batch in content.batches))


def _dataset_item(entry: DatasetEntry) -> _DatasetItem:
    dataset = entry.dataset.ensure_updated()
    summary = _Summary(rows=dataset.data.shape[0], samples=len(set(dataset.sample_idx)),
                       channels=tuple(channel_unit(dataset, channel) for channel in sorted(set(dataset.channel_idx))))
    schemes = tuple(_SchemeItem(name, _group_items(groups.to_config())) for name, groups in entry.schemes.items())
    return _DatasetItem(id=entry.id, name=entry.name, summary=summary, source=_source_item(entry.source),
                        schemes=schemes)


def _source_item(source: DatasetSource) -> FileSource | _DerivedItem:
    """派生来源的处理步骤换成说明文字：步骤只供显示，不能凭它重算。"""
    if isinstance(source, FileSource):
        return source
    edits = None if source.edits is None else tuple(StepNote(step.kind, edit_step_summary(step)) for step in source.edits)
    return _DerivedItem(parents=(source.parent_id,), description=source.description, compute=source.compute,
                        edits=edits)


def _batch_item(batch: SavedBatch) -> _BatchItem:
    recipe = batch.recipe
    refs = dict.fromkeys([*recipe.figure_patches, *batch.entries])      # 改过图或改过名字、删过的
    figures = []
    for ref in refs:
        entry = batch.entries.get(ref, FigureEntry())
        figures.append(_FigureItem(ref, entry.name, entry.removed, recipe.figure_patches.get(ref, ())))
    return _BatchItem(id=batch.id, created=batch.created, name=batch.name, pages_name=batch.pages_name,
                      group_scheme=recipe.group_scheme, groups=_group_items(recipe.groups_config),
                      next_layer=recipe.next_layer, request=recipe.request, figures=tuple(figures))


def _group_items(config: dict[str, dict]) -> tuple[dict[str, Any], ...]:
    """分组配置 → 按顺序的列表，组名写在 ``name`` 里。"""
    for name, options in config.items():
        if 'name' in options:
            raise ProjectError('error.project.unsupported', path=f'groups[{name!r}].name', type='name')
    return tuple({'name': name, **options} for name, options in config.items())


def _group_config(items: Iterable[dict[str, Any]], path: str) -> dict[str, dict]:
    """`_group_items` 的反向，组名不能重复；成员和样式由 `Group` 校验。"""
    config: dict[str, dict] = {}
    for index, item in enumerate(items):
        where = f'{path}[{index}]'
        options = dict(item)
        if 'name' not in options:
            raise ProjectError('error.project.field_missing', path=f'{where}.name')
        name = options.pop('name')
        if not isinstance(name, str):
            raise _wrong(f'{where}.name', name)
        if name in config:
            raise ProjectError('error.project.duplicate', path=f'{where}.name', value=name)
        if isinstance(options.get('num'), tuple):
            options['num'] = list(options['num'])
        config[name] = options
    return config


def _dataset_entry(archive: zipfile.ZipFile, item: _DatasetItem, path: str) -> DatasetEntry:
    """读出一个数据集的数值和列信息，建好分组方案。"""
    member = _columns_name(item.id)
    columns: _ColumnsDocument = _decode(_loads(_member(archive, member), member), _ColumnsDocument, member)
    values = _read_values(archive, _data_name(item.id))
    if values.shape[1] != len(columns.columns):
        raise ProjectError('error.project.columns_mismatch', path=member, columns=len(columns.columns),
                           values=values.shape[1])
    dataset = DataSet()
    dataset.data = values
    dataset.names = [column.name for column in columns.columns]
    dataset.units = [column.title for column in columns.columns]
    dataset.sample_idx = [column.sample for column in columns.columns]
    dataset.father_idx = [column.father for column in columns.columns]
    dataset.initial_idx = [column.initial for column in columns.columns]
    with _library_errors(member):
        dataset.update_attributes()
    schemes: dict[str, Group] = {}
    for index, scheme in enumerate(item.schemes):
        where = f'{path}.schemes[{index}]'
        if scheme.name in schemes:
            raise ProjectError('error.project.duplicate', path=f'{where}.name', value=scheme.name)
        with _library_errors(f'{where}.groups'):
            schemes[scheme.name] = Group(dataset, _group_config(scheme.groups, f'{where}.groups'))
    source = item.source
    if isinstance(source, _DerivedItem):
        if len(source.parents) != 1:
            raise _wrong(f'{path}.source.parents', source.parents)
        source = DerivedSource(parent_id=source.parents[0], description=source.description, compute=source.compute,
                               edits=source.edits)
    return DatasetEntry(id=item.id, name=item.name, dataset=dataset, schemes=schemes, source=source)


def _saved_batch(item: _BatchItem, path: str) -> SavedBatch:
    patches: dict[FigureRef, tuple[FigurePatch, ...]] = {}
    entries: dict[FigureRef, FigureEntry] = {}
    seen: set[FigureRef] = set()
    for index, figure in enumerate(item.figures):
        if figure.ref in seen:
            raise ProjectError('error.project.duplicate', path=f'{path}.figures[{index}].ref', value=figure.ref.key)
        seen.add(figure.ref)
        if figure.patches:
            patches[figure.ref] = figure.patches
        if figure.name is not None or figure.removed:
            entries[figure.ref] = FigureEntry(figure.name, figure.removed)
    recipe = BatchRecipe(groups_config=_group_config(item.groups, f'{path}.groups'), requests=(item.request,),
                         figure_patches=patches, next_layer=item.next_layer, group_scheme=item.group_scheme)
    return SavedBatch(id=item.id, created=item.created, recipe=recipe, name=item.name, entries=entries,
                      pages_name=item.pages_name)


def _check_ids(document: _Document) -> None:
    """编号不重复，「下一个编号」都比用过的大，免得以后新建的对象撞上旧编号。"""
    for name, key, items, following in (('datasets', 'dataset', document.datasets, document.next_ids.dataset),
                                        ('batches', 'batch', document.batches, document.next_ids.batch)):
        seen: set[int] = set()
        for index, item in enumerate(items):
            if item.id < 1:
                raise _wrong(f'{name}[{index}].id', item.id)
            if item.id in seen:
                raise ProjectError('error.project.duplicate', path=f'{name}[{index}].id', value=item.id)
            seen.add(item.id)
        lowest = max(seen, default=0) + 1
        if following < lowest:
            raise ProjectError('error.project.next_id', path=f'next_ids.{key}', value=following, lowest=lowest)
    for index, batch in enumerate(document.batches):
        layers = batch.request.layers if isinstance(batch.request, CurveRequest) else ()
        used = [int(found[1]) for layer in layers if layer.id and (found := re.fullmatch(r'L([0-9]+)', layer.id))]
        lowest = max(used, default=0) + 1
        if batch.next_layer < lowest:
            raise ProjectError('error.project.next_id', path=f'batches[{index}].next_layer', value=batch.next_layer,
                               lowest=lowest)


# ============================================================================
# ZIP 和 JSON
# ============================================================================

@contextmanager
def _damage(member: str) -> Iterator[None]:
    """
    读 *member* 时的压缩、校验和格式错误，统一报成文件损坏。

    坏掉的内容会让 ZIP、JSON 和 NumPy 各处报出不同的异常，不逐个列；读磁盘出错和内存不够与内容无关，照原样抛出。
    """
    try:
        yield
    except (OSError, MemoryError, ProjectError):
        raise
    except KeyError:
        raise ProjectError('error.project.member_missing', member=member) from None
    except Exception as error:
        raise ProjectError('error.project.damaged', member=member, detail=error) from error


@contextmanager
def _library_errors(path: str) -> Iterator[None]:
    """库的校验报错补上在文件里的位置。"""
    try:
        yield
    except PlotlibError as error:
        raise ProjectError('error.project.invalid', path=path, detail=error) from error


def _member(archive: zipfile.ZipFile, name: str) -> bytes:
    with _damage(name):
        return archive.read(name)


def _read_values(archive: zipfile.ZipFile, name: str) -> np.ndarray:
    """读出一个数据集的数值：只收二维的数，不收对象数组。读到结尾，让 ZIP 核对校验和。"""
    with _damage(name), archive.open(name) as stream:
        values = np.lib.format.read_array(stream, allow_pickle=False)
        extra = stream.read(1)
    if extra or values.ndim != 2 or values.dtype.kind not in 'biufc':
        raise ProjectError('error.project.values', path=name, shape=values.shape, type=values.dtype)
    return values


def _loads(raw: bytes, member: str) -> Any:
    def constant(text: str) -> None:
        raise ValueError(text)          # JSON 标准里没有 NaN 和 Infinity

    with _damage(member):
        return json.loads(raw, parse_constant=constant)


def _dumps(value: Any, indent: str = '') -> str:
    """写成 JSON：一行放得下的列表和对象不换行，方便人看。"""
    line = json.dumps(value, ensure_ascii=False, allow_nan=False)
    if not value or not isinstance(value, (list, dict)) or (indent and len(indent) + len(line) <= _LINE):
        return line                     # 最外层总是展开
    inner = indent + '  '
    if isinstance(value, dict):
        items = [f'{json.dumps(key, ensure_ascii=False)}: {_dumps(item, inner)}' for key, item in value.items()]
        opening, closing = '{', '}'
    else:
        items = [_dumps(item, inner) for item in value]
        opening, closing = '[', ']'
    body = ',\n'.join(inner + item for item in items)
    return f'{opening}\n{body}\n{indent}{closing}'


def _upgraded(raw: dict[str, Any]) -> dict[str, Any]:
    """旧版本的内容逐版升到现在的版本；比程序新的不打开。"""
    schema = raw.get('schema_version')
    if type(schema) is not int or schema < 1:
        raise _wrong('schema_version', schema)
    if schema > SCHEMA_VERSION:
        raise ProjectError('error.project.newer', version=schema, supported=SCHEMA_VERSION)
    for old in range(schema, SCHEMA_VERSION):
        raw = {**_UPGRADES[old](raw), 'schema_version': old + 1}
    return raw


# ============================================================================
# 按 dataclass 的字段类型编码、解码
# ============================================================================

@cache
def _hints(cls: type) -> dict[str, Any]:
    """dataclass 各字段的类型。有的模块只在类型检查时导入绘图约定里的名字，求值时补上。"""
    return get_type_hints(cls, globalns={**vars(plot_spec), **vars(sys.modules[cls.__module__])})


@cache
def _alternatives(annotation: Any) -> tuple[Any, ...]:
    """类型展开成并列的几种：解开 ``type`` 别名（包括带参数的 ``Change[T]``）和联合类型。"""
    if isinstance(annotation, TypeAliasType):
        return _alternatives(annotation.__value__)
    origin = get_origin(annotation)
    if isinstance(origin, TypeAliasType):
        return _alternatives(origin.__value__[get_args(annotation)])
    if origin in (Union, UnionType):
        return tuple(part for option in get_args(annotation) for part in _alternatives(option))
    return (annotation,)


def _objects(annotation: Any) -> dict[str, type]:
    """这个位置能放的 dataclass，不止一种时按 ``kind`` 索引，只有一种或没有时为空。"""
    classes = [option for option in _alternatives(annotation) if is_dataclass(option)]
    return {_KINDS[cls]: cls for cls in classes} if len(classes) > 1 else {}    # type: ignore[index]


@cache
def _needs_kind(annotation: Any) -> bool:
    """写这个位置（或它的列表元素）里的对象时要不要带 ``kind``：能放几种，或什么都能放。"""
    if _objects(annotation):
        return True
    return any(option is Any or (get_origin(option) in (tuple, dict) and any(map(_needs_kind, get_args(option))))
               for option in _alternatives(annotation))


def _encode(value: Any, path: str, kind: bool = False) -> Any:
    """值 → JSON 能写的内容，*kind* 为真时对象带上种类。"""
    if isinstance(value, np.generic):
        value = value.item()
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else {'float': repr(value)}
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, (tuple, list)):
        return [_encode(item, f'{path}[{index}]', kind) for index, item in enumerate(value)]
    if isinstance(value, dict) and all(isinstance(key, str) for key in value):
        return {key: _encode(item, _join(path, key), kind) for key, item in value.items()}
    cls = type(value)
    if not is_dataclass(cls) or (kind and cls not in _KINDS):
        raise ProjectError('error.project.unsupported', path=path, type=cls.__name__)
    out: dict[str, Any] = {'kind': _KINDS[cls]} if kind else {}
    for field in fields(cls):
        item = getattr(value, field.name)
        if item is _UNSET or (item is None and field.default is None):
            continue
        encoded = _encode(item, _join(path, field.name), _needs_kind(_hints(cls)[field.name]))
        if encoded == {} and is_dataclass(field.default):       # 整个没设置的样式
            continue
        out[field.name] = encoded
    return out


def _decode(value: Any, annotation: Any, path: str) -> Any:
    """JSON 内容 → *annotation* 类型的值；不符合时报错并给出位置。"""
    options = [option for option in _alternatives(annotation) if option is not _Unset]
    if value is None:
        if NoneType in options or Any in options:
            return None
        raise _wrong(path, value)
    kinds = _objects(annotation)
    if kinds and isinstance(value, dict):
        found = value.get('kind')
        if not isinstance(found, str) or found not in kinds:
            raise ProjectError('error.project.field_choice', path=_join(path, 'kind'), value=found,
                               choices=', '.join(kinds))
        return _decode_object({key: item for key, item in value.items() if key != 'kind'}, kinds[found], path)
    errors = []
    for option in options:
        if option is NoneType:
            continue
        try:
            return _decode_one(value, option, path)
        except ProjectError as error:
            errors.append(error)
    # 几种写法都不符合：有一种已经对上了外层、只是里面写错时，报里面的位置
    deepest = max(errors, key=lambda error: len(str(error.values['path'])), default=None)
    if deepest is None or (len(errors) > 1 and deepest.values['path'] == path):
        raise _wrong(path, value)
    raise deepest


def _decode_one(value: Any, option: Any, path: str) -> Any:
    """按一种确定的类型解码。"""
    origin, args = get_origin(option), get_args(option)
    if option is Any:
        return _decode_free(value, path)
    if origin is Literal:
        for choice in args:
            if type(choice) is type(value) and choice == value:
                return choice
        raise ProjectError('error.project.field_choice', path=path, value=value, choices=', '.join(map(str, args)))
    if option is tuple or origin in (tuple, Sequence):
        if not isinstance(value, list):
            raise _wrong(path, value)
        if not args:                                            # 颜色、自定义虚线只写了 tuple
            types: Iterable[Any] = [Any] * len(value)
        elif origin is Sequence or args[-1] is Ellipsis:
            types = [args[0]] * len(value)
        else:
            types = args
            if len(args) != len(value):
                raise _wrong(path, value)
        return tuple(_decode(item, kind, f'{path}[{index}]') for index, (item, kind) in enumerate(zip(value, types)))
    if origin is dict:
        if not isinstance(value, dict):
            raise _wrong(path, value)
        return {key: _decode(item, args[1], _join(path, key)) for key, item in value.items()}
    if is_dataclass(option):
        if not isinstance(value, dict):
            raise _wrong(path, value)
        return _decode_object(value, option, path)          # type: ignore[arg-type]
    if option is datetime and isinstance(value, str):
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            raise _wrong(path, value) from None
    if option is float:
        if (number := _special_float(value)) is not None:
            return number
        if type(value) in (int, float):
            return value
    if option in (int, str, bool) and type(value) is option:
        return value
    raise _wrong(path, value)


def _decode_object(value: dict[str, Any], cls: type, path: str) -> Any:
    """按字段解码一个 dataclass：多出的字段报错，缺少的用默认值，没有默认值的报错。"""
    hints = _hints(cls)
    known = {field.name: field for field in fields(cls)}
    for name in value:
        if name not in known:
            raise ProjectError('error.project.field_unknown', path=_join(path, name))
    for name, field in known.items():
        if name not in value and field.default is MISSING and field.default_factory is MISSING:
            raise ProjectError('error.project.field_missing', path=_join(path, name))
    items = {name: _decode(item, hints[name], _join(path, name)) for name, item in value.items()}
    with _library_errors(path):
        return cls(**items)


def _decode_free(value: Any, path: str) -> Any:
    """类型不固定的位置（计算参数、分组的字段）：列表换成元组，认得的对象还原，其余原样。"""
    if isinstance(value, list):
        return tuple(_decode_free(item, f'{path}[{index}]') for index, item in enumerate(value))
    if not isinstance(value, dict):
        return value
    if (number := _special_float(value)) is not None:
        return number
    kind = value.get('kind')
    if isinstance(kind, str) and kind in _FREE_KINDS:
        return _decode_object({key: item for key, item in value.items() if key != 'kind'}, _FREE_KINDS[kind], path)
    return {key: _decode_free(item, _join(path, key)) for key, item in value.items()}


def _special_float(value: Any) -> float | None:
    """``{"float": "inf"}`` 这样写的无穷大和 NaN；不是这种写法时返回 None。"""
    if isinstance(value, dict) and len(value) == 1 and value.get('float') in ('inf', '-inf', 'nan'):
        return float(value['float'])
    return None


def _join(path: str, name: str) -> str:
    """位置后面接字段名；``project.json`` 的最外层不写前缀。"""
    return f'{path}.{name}' if path else name


def _wrong(path: str, value: object) -> ProjectError:
    return ProjectError('error.project.field_value', path=path, value=value)
