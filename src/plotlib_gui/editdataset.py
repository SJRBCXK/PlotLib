"""
数据集处理的草稿：把库的纯编辑函数（`plotlib.editdataset`）包成可撤销、可保存的步骤。

草稿只是数据集编辑的中间态，不进 Session；保存时由 `~plotlib_gui.session.Session.add_edited_dataset`
按步骤从底数据集重算，登记成派生数据集，步骤作为来源一起传出。本模块不导入 Qt。

处理操作的步骤是冻结的 `EditOperation`：库登记表（`plotlib.edit_operations`）里的登记名加参数，套用时按名字调库函数；
表格编辑是 `EditTable`。引用点结果的裁切（`RowsFromPoints`）和拼接引用的数据集（`FromDataset`）在草稿应用时
换成快照（`RowsSnapshot`、`DatasetSnapshot`），之后重放只用快照，原数据集删掉也不影响。

草稿默认使用严格的数据集，也可以通过 `ConvertTable` 转成 `~plotlib.OutputTable`。
输出表允许同号通道使用不同标题，仍可继续编辑、撤销、重做及导出；保存为子数据集时需要通过严格校验。
"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any, ClassVar, Literal, Self, cast

import numpy as np

from plotlib import editdataset as lib
from plotlib.compute import point_rows, points
from plotlib.dataset import DataSet
from plotlib.editdataset import TableData
from plotlib.errors import PlotlibError
from plotlib.output_table import OutputTable

from .errors import DesktopError, DesktopValueError
from .records import EditPreview

if TYPE_CHECKING:
    from .session import Session

_CACHE_STEPS = 5                    # 结果缓存最多几份（不含底数据集）
_CACHE_BYTES = 64 * 1024 * 1024     # 结果缓存的数值总字节上限；当前结果总是留着


# ── 点结果的行号 ─────────────────────────────────
@dataclass(frozen=True)
class RowsFromPoints:
    """
    裁行的起止行从点结果取（如起始点）：草稿应用时换成 `RowsSnapshot`。

    Attributes
    ----------
    dataset_id : int
        点结果数据集的编号，要是从草稿的底数据集算出来的。
    channel : int or None
        None 时各通道用自己的点；写通道号时，每个样品的各通道都用这个源通道的点。
    offset : int, default 0
        换成快照时加在检出行上的行数（没检出仍是 None）。工作台的终点「含点所在的行」写 1：半开区间的终点
        落在点的下一行；起点写 0。内部半开边界按快照原值重放。
    """

    dataset_id: int
    channel: int | None = None
    offset: int = 0


@dataclass(frozen=True)
class RowsSnapshot:
    """
    按（样品, 通道）的行号快照；草稿和派生记录存的都是它，不依赖点结果数据集还在不在。

    Attributes
    ----------
    values : tuple of ((int, int), int or None)
        ``((样品号, 通道号), 行号)``；None 表示没检出，这一列裁成空列。
    source : RowsFromPoints or None
        快照取自哪个点结果，只用于显示来源；重放只用 *values*。
    """

    values: tuple[tuple[tuple[int, int], int | None], ...]
    source: RowsFromPoints | None = None


type RowBound = int | RowsFromPoints | RowsSnapshot | None


# ── 拼接引用的数据集 ─────────────────────────────
@dataclass(frozen=True)
class FromDataset:
    """
    拼接时引用的另一个数据集：草稿应用时换成 `DatasetSnapshot`。

    Attributes
    ----------
    dataset_id : int
        数据集编号。
    """

    dataset_id: int


@dataclass(frozen=True)
class DatasetSnapshot:
    """
    拼接用的另一个数据集。草稿和派生记录存的都是它，那个数据集之后删掉也不影响重放。

    *dataset* 和原数据集共用数值，只把父列、原始列都记成 -1：拼进来的列不来自底数据集，也可能来自别的原始文件。
    比较时只看编号。

    Attributes
    ----------
    dataset_id : int
        原数据集的编号，只用于显示来源。
    dataset : DataSet
        拼接用的数据。
    """

    dataset_id: int
    dataset: DataSet = field(compare=False, repr=False)


# ── 步骤 ─────────────────────────────────────────
class _Plain:
    """
    没有引用的步骤：`resolved` 原样返回。

    每个步骤有 ``kind`` （登记名）、``keeps_rows`` （每行的位置和数值都不变）、``keeps_ids``
    （样品号、通道号都不变），方法 ``resolved(session, dataset)`` （把对会话的引用换成快照，*dataset* 是套用这一步
    之前的结果）和 ``apply(dataset)`` （调库函数，返回新数据集）。``keeps_rows``、``keeps_ids`` 都为真的步骤之后，
    起始点等点结果还能对上结果数据集。
    """

    def resolved(self, session: Session, dataset: DataSet) -> Self:
        """无需解析会话引用时，返回当前冻结步骤。"""
        return self


@dataclass(frozen=True)
class EditOperation:
    """
    一步处理操作：库登记表（`plotlib.edit_operations`）里的一项加上参数，套用时按登记名调库函数。

    参数是库的写法（行号从 0 数、半开区间），只存写了的，没写的用库函数的默认值；按登记表的参数顺序存成
    ``((参数名, 值), …)``，列表存成元组、字典存成 ``((键, 值), …)``。裁行的边界还可以是点结果引用
    `RowsFromPoints`（草稿应用时换成 `RowsSnapshot`），拼接的数据集是 `FromDataset`（换成 `DatasetSnapshot`）。
    用 `edit_operation` 生成。``keeps_rows``、``keeps_ids`` 取登记表的值，含义见 `_Plain`。

    Attributes
    ----------
    name : str
        登记名。
    params : tuple of (str, object)
        写了的参数。
    """

    name: str
    params: tuple[tuple[str, Any], ...] = ()

    @property
    def kind(self) -> str:
        """登记名，和 `EditTable` 的 ``kind`` 一样用来区分步骤。"""
        return self.name

    @property
    def spec(self) -> lib.EditSpec:
        """登记表里的这一项。"""
        return _spec(self.name)

    @property
    def keeps_rows(self) -> bool:
        """从库登记表查询操作是否保持数据行的位置与数值。"""
        return self.spec.keeps_rows

    @property
    def keeps_ids(self) -> bool:
        """从库登记表查询操作是否保持样品及通道的编号关系。"""
        return self.spec.keeps_ids

    def value(self, name: str) -> Any:
        """参数 *name* 的值：写了的用写的，没写的用库函数的默认值（没有默认值时为 None）。"""
        return dict(self.params).get(name, self.spec.defaults.get(name))

    def listed_channels(self, dataset: DataSet) -> list[int]:
        """
        按通道给的行号涉及哪些通道（点结果换成快照时只留这些）。

        登记表里 ``channels`` 类型的参数写了就是它；没写时是全部通道，去掉它的 ``exclude`` 参数选中的通道
        （如裁行的 X 通道），按通道号排。
        """
        for parameter in self.spec.parameters:
            if parameter.type != 'channels':
                continue
            chosen = self.value(parameter.name)
            if chosen is not None:
                return list(chosen)
            excluded = self.value(parameter.exclude) if parameter.exclude is not None else None
            x_channel = excluded if isinstance(excluded, int) and not isinstance(excluded, bool) else None
            return sorted(set(dataset.channel_idx) - {x_channel})
        return sorted(set(dataset.channel_idx))

    def resolved(self, session: Session, dataset: DataSet) -> EditOperation:
        """引用换成快照：点结果引用按 `listed_channels` 读出行号，数据集引用换成 `DatasetSnapshot`。"""
        params = []
        for key, value in self.params:
            if isinstance(value, RowsFromPoints):
                value = _snapshot(session, dataset, value, self.listed_channels(dataset))
            elif isinstance(value, FromDataset):
                value = DatasetSnapshot(value.dataset_id, _detached(session.entry(value.dataset_id).dataset))
            params.append((key, value))
        return replace(self, params=tuple(params))

    def apply(self, dataset: DataSet) -> DataSet:
        """将冻结参数还原为库函数接受的值，生成独立的处理结果。"""
        spec = self.spec
        types = _types(spec)
        return spec.function(dataset, **{key: _library_value(types[key], value) for key, value in self.params})


def edit_operation(name: str, **params: Any) -> EditOperation:
    """
    根据登记名及库参数生成处理步骤。

    Parameters
    ----------
    name : str
        `~plotlib.edit_operations` 中的操作名称。
    **params : object
        按库函数签名提供的参数，行号遵循零基半开区间。

    Returns
    -------
    EditOperation
        按登记顺序冻结参数的步骤。字典形式的裁行边界保存为 `RowsSnapshot`，
        拼接数据集的编号保存为 `FromDataset`，应用时再解析为快照。

    Raises
    ------
    DesktopValueError
        登记名或参数名不在登记表中。参数取值由库函数在应用时校验。
    """
    types = _types(_spec(name))
    unknown = [key for key in params if key not in types]
    if unknown:
        raise DesktopValueError('error.form.option_invalid', field=f'{name}.params', value=unknown,
                                choices=', '.join(types))
    return EditOperation(name, tuple((key, _frozen(kind, params[key])) for key, kind in types.items() if key in params))


def _spec(name: str) -> lib.EditSpec:
    """登记表里的一项；没有登记的名字报错。"""
    spec = lib.edit_operations().get(name)
    if spec is None:
        raise DesktopValueError('error.form.option_invalid', field='EditOperation.name', value=name,
                                choices=', '.join(lib.edit_operations()))
    return spec


def _types(spec: lib.EditSpec) -> dict[str, str]:
    """参数名 → 类型，按登记表的顺序。"""
    return {parameter.name: parameter.type for parameter in spec.parameters}


def _frozen(kind: str, value: Any) -> Any:
    """参数存进步骤的写法：字典、列表换成元组（裁行边界的字典换成快照，数据集编号换成引用）。"""
    if isinstance(value, Mapping):
        if kind in ('row_start', 'row_end'):
            return RowsSnapshot(values=tuple(value.items()))
        return tuple(value.items())
    if kind == 'dataset' and isinstance(value, int) and not isinstance(value, bool):
        return FromDataset(value)
    if isinstance(value, list):
        return tuple(tuple(item) if isinstance(item, list) else item for item in value)
    return value


def _library_value(kind: str, value: Any) -> Any:
    """交给库函数的写法：快照换成字典或数据集；还没换成快照的引用报错。"""
    if kind in ('row_start', 'row_end'):
        return _library_bound(value)
    if isinstance(value, FromDataset):
        raise DesktopValueError('error.editdataset.dataset_unresolved')
    if isinstance(value, DatasetSnapshot):
        return value.dataset
    if kind in ('channel_texts', 'sample_texts') and isinstance(value, tuple):
        return dict(value)
    return value


@dataclass(frozen=True)
class EditTable(_Plain):
    """
    一次表格编辑的结果，只记改动：列和表头都没变时记 *cells* 和 *rows*，否则存整表 *table*。

    Attributes
    ----------
    cells : tuple of (int, int, float or complex) or None
        ``(行, 列, 新值)``：改过的数据格，行列从 0 数（列不算标签列）；NaN 是清空。
    rows : int or None
        改完以后的数据行数（末尾增删行也算只改格子）。
    table : TableData or None
        改了列或表头时的整表。
    shape : (int, int) or None
        整表的形状。
    cell_count : int or None
        改过的格数，只有派生记录里有。派生记录去掉 *cells* 和 *table*，只留格数、行数或形状，这样的步骤只供显示，不能重放。
    """

    cells: tuple[tuple[int, int, float | complex], ...] | None = None
    rows: int | None = None
    table: TableData | None = None
    shape: tuple[int, int] | None = None
    cell_count: int | None = None

    kind: ClassVar[str] = 'edit_table'
    keeps_rows: ClassVar[bool] = False

    @property
    def keeps_ids(self) -> bool:            # type: ignore[override]
        """只改格子时样品号、通道号不变；整表时可能变。"""
        return self.table is None and self.cells is not None

    def apply(self, dataset: DataSet) -> DataSet:
        """重放完整表格或数值差量；仅为来源说明保留的步骤不可重放。"""
        if self.table is not None:
            return _parsed(self.table, output=isinstance(dataset, OutputTable))
        if self.cells is None or self.rows is None:
            raise DesktopValueError('error.editdataset.not_replayable')
        table = lib.to_table_data(dataset)
        complex_cells = any(isinstance(value, complex) for _, _, value in self.cells)
        dtype = np.complex128 if complex_cells or np.iscomplexobj(table.values) else np.float64
        values = np.full((self.rows, table.values.shape[1]), np.nan, dtype=dtype)
        kept = min(self.rows, table.values.shape[0])
        values[:kept] = table.values[:kept]
        for row, column, value in self.cells:
            values[row, column] = value
        return _parsed(replace(table, values=values), output=isinstance(dataset, OutputTable))


type TableType = Literal['dataset', 'output']


@dataclass(frozen=True)
class ConvertTable(_Plain):
    """
    转换草稿的表类型，执行时检查目标类型的结构约束。

    标题不一致的操作可以在转换为输出表后应用。转换和操作作为同一历史步骤，撤销一次即恢复两者之前的状态。

    Attributes
    ----------
    to : {'dataset', 'output'}
        转换后的表类型。
    step : EditOperation or EditTable or None
        转换后立即应用的可选处理或表格编辑步骤。
    """

    to: TableType
    step: EditOperation | EditTable | None = None

    kind: ClassVar[str] = 'convert_table'

    @property
    def keeps_rows(self) -> bool:
        """转换不动数据，看接着做的一步。"""
        return self.step is None or self.step.keeps_rows

    @property
    def keeps_ids(self) -> bool:
        """转换不动编号，看接着做的一步。"""
        return self.step is None or self.step.keeps_ids

    def resolved(self, session: Session, dataset: DataSet) -> ConvertTable:
        """接着做的一步换成快照。"""
        return self if self.step is None else replace(self, step=self.step.resolved(session, dataset))

    def apply(self, dataset: DataSet) -> DataSet:
        """换类型，再套用接着做的一步。"""
        if self.to == 'output':
            dataset = OutputTable.from_dataset(dataset)
        elif isinstance(dataset, OutputTable):
            dataset = dataset.to_dataset()
        return dataset if self.step is None else self.step.apply(dataset)


type EditStep = EditOperation | EditTable | ConvertTable
"""草稿的一步，见 `_Plain` 的说明。"""


def display_step(step: EditStep) -> EditStep:
    """
    生成用于派生来源说明的步骤：去掉数据，只留说明要用的内容。

    表格编辑只留改过的格数和行数，或整表的形状；拼接的数据集只留编号。来源跟着数据集一直留在会话里，
    留着这些数据会多占内存，被拼接的数据集删除后也不能释放。
    """
    if isinstance(step, EditTable):
        return replace(step, table=None, cells=None, cell_count=None if step.cells is None else len(step.cells))
    if isinstance(step, ConvertTable):
        return step if step.step is None else replace(step, step=cast('EditOperation | EditTable', display_step(step.step)))
    return replace(step, params=tuple((key, FromDataset(value.dataset_id) if isinstance(value, DatasetSnapshot) else value)
                                      for key, value in step.params))


def _parsed(table: TableData | str, *, output: bool) -> DataSet:
    """解析表格对象或制表符文本；输出表仅放宽同号通道标题一致性约束。"""
    if isinstance(table, str):
        return OutputTable.from_table(table) if output else lib.from_table(table)
    return OutputTable.from_table_data(table) if output else lib.from_table_data(table)

def table_step(before: TableData, after: TableData) -> EditTable | None:
    """
    比较表格编辑前后的两份表，得出这一步；没有改动时返回 None。

    两份表都按库的规则整理过（`plotlib.to_table_data`：末尾全空的行去掉，复数缺测统一成 NaN）。
    列数、样品号、名字、标题、来源都没变时只记改过的格子和新的行数（末尾增删行也是这样，删掉的行不记成格子）；
    否则存整表。
    """
    same_header = (before.values.shape[1] == after.values.shape[1]
                   and (before.samples, before.names, before.units, before.father, before.initial)
                   == (after.samples, after.names, after.units, after.father, after.initial))
    if not same_header:
        return EditTable(table=after, shape=(int(after.values.shape[0]), int(after.values.shape[1])))
    rows = int(after.values.shape[0])
    old, new = _padded(before.values[:rows], rows), after.values     # 删掉的末尾行靠新的行数截掉，不记成格子
    changed = ~((old == new) | (np.isnan(old) & np.isnan(new)))
    if not changed.any() and before.values.shape[0] == rows:
        return None
    cells = tuple((int(row), int(column), new[row, column].item()) for row, column in zip(*np.nonzero(changed)))
    return EditTable(cells=cells, rows=rows)


def _padded(values: np.ndarray, rows: int) -> np.ndarray:
    """末尾补 NaN 到 *rows* 行（复数保持复数）。"""
    if values.shape[0] == rows:
        return values
    out = np.full((rows, values.shape[1]), np.nan, dtype=values.dtype)
    out[:values.shape[0]] = values
    return out


def _snapshot(session: Session, dataset: DataSet, reference: RowsFromPoints, listed: list[int]) -> RowsSnapshot:
    """从点结果读出各（样品, 通道）的行号：库的 `points` 先核对点确实是 *dataset* 的行；检出行加上引用的 ``offset``。"""
    found = points(session.entry(reference.dataset_id).dataset, dataset)
    found_rows = point_rows(found, None if reference.channel is None else [reference.channel])  # 没有这个源通道时库报错
    rows = {key: None if row is None else row + reference.offset for key, row in found_rows.items()}
    if reference.channel is None:
        values = tuple((key, row) for key, row in rows.items() if key[1] in listed)
    else:
        values = tuple(((sample, channel), rows[(sample, reference.channel)])
                       for sample in dict.fromkeys(dataset.sample_idx) if (sample, reference.channel) in rows
                       for channel in listed)
    return RowsSnapshot(values=values, source=reference)


def _library_bound(bound: RowBound):
    """交给库的边界：快照换成字典；还没换成快照的引用报错。"""
    if isinstance(bound, RowsFromPoints):
        raise DesktopValueError('error.editdataset.unresolved')
    if isinstance(bound, RowsSnapshot):
        return dict(bound.values)
    return bound


# ── 草稿 ─────────────────────────────────────────
class DatasetDraft:
    """
    一个数据集的处理草稿：底数据集加一串步骤和当前位置，可撤销、重做和表格编辑。

    草稿通过 Session 读取底数据集、裁切引用的点结果及拼接数据集，保存交给
    `~plotlib_gui.session.Session.add_edited_dataset`。已建立的草稿保留底数据集以及应用时冻结的行号和数据集快照，
    原目录条目删除后仍可重放已应用的步骤。
    各个动作先算好再改状态，出错时草稿不变。

    打开时给底数据集套一层壳（不复制数值）：``father_idx`` 是各列在底数据集里的位置，``initial_idx`` 不变。
    库的编辑函数原样带着来源，所以保存出的派生数据集的 ``father_idx`` 指向它的父数据集。

    表的类型记在历史里：`convert` 或带 ``as_output=True`` 的动作转成输出表，之后的步骤和表格编辑都沿用，
    撤销、重做时跟着历史位置变。

    Parameters
    ----------
    session : Session
        会话。
    dataset_id : int
        底数据集的编号。
    """

    def __init__(self, session: Session, dataset_id: int):
        entry = session.entry(dataset_id)
        self._session = session
        self.base_id = dataset_id
        self._base_name = entry.name       # 底数据集删掉以后用
        self.base = anchored(entry.dataset)
        self._history: list[EditStep] = []
        self._position = 0
        self._cache: OrderedDict[int, DataSet] = OrderedDict()
        self._editing: TableData | None = None          # 表格编辑开始时交出去的表；None 表示没在编辑

    # ── 状态 ──
    @property
    def base_name(self) -> str:
        """底数据集现在的名字；已经删掉时用最后一次读到的名字。"""
        entry = self._session.datasets.get(self.base_id)
        if entry is not None:
            self._base_name = entry.name
        return self._base_name

    @property
    def history(self) -> tuple[EditStep, ...]:
        """全部步骤，按时间排列，包含可重做的部分。"""
        return tuple(self._history)

    @property
    def steps(self) -> tuple[EditStep, ...]:
        """已应用的步骤。"""
        return tuple(self._history[:self._position])

    @property
    def position(self) -> int:
        """已应用的步数，0 是底数据集。"""
        return self._position

    @property
    def current(self) -> DataSet:
        """当前结果。"""
        return self._result_at(self._position)

    @property
    def locked(self) -> bool:
        """是否持有待提交的完整编辑表格，对应工作台界面的解锁状态。"""
        return self._editing is not None

    @property
    def dirty(self) -> bool:
        """有没有已应用的步骤（有才能保存）。"""
        return self._position > 0

    @property
    def can_undo(self) -> bool:
        """草稿允许撤销且至少有一步已应用时为真。"""
        return not self.locked and self._position > 0

    @property
    def can_redo(self) -> bool:
        """草稿允许重做且历史当前位置之后还有步骤时为真。"""
        return not self.locked and self._position < len(self._history)

    @property
    def table_type(self) -> TableType:
        """当前结果是数据集还是输出表。"""
        return 'output' if isinstance(self.current, OutputTable) else 'dataset'

    @property
    def points_usable(self) -> bool:
        """已应用的步骤都保留行和编号时，底数据集的点结果还能对上当前结果；输出表不能引用点结果。"""
        return self.table_type == 'dataset' and all(step.keeps_rows and step.keeps_ids for step in self.steps)

    # ── 动作 ──
    def apply(self, step: EditStep, *, as_output: bool = False) -> EditPreview:
        """
        应用一步（撤销过的部分丢掉），返回新的预览。

        引用先换成快照（点结果、拼接的数据集）；起始点已经不可用时报错。库报错时草稿不变。

        Parameters
        ----------
        step : EditStep
            要应用的步骤。
        as_output : bool, default False
            先转成输出表再应用，两件事记成一步；已经是输出表时没有区别。用在 `output_issue` 说明可以放宽之后。
        """
        self._check_unlocked()
        resolved, result = self._applied(step, as_output=as_output)
        self._commit(resolved, result)
        return self.preview()

    def convert(self, to: TableType) -> EditPreview:
        """
        转换表类型并记录历史。类型已经一致时直接返回当前预览。

        Parameters
        ----------
        to : {'dataset', 'output'}
            目标表类型。

        Returns
        -------
        EditPreview
            转换后的草稿预览。

        Raises
        ------
        DesktopValueError
            草稿正在进行表格编辑。
        PlotlibError
            转回数据集时仍有标题冲突（``dataset.unit_mismatch``），草稿保持原状态。
        """
        self._check_unlocked()
        return self.preview() if to == self.table_type else self.apply(ConvertTable(to))

    def output_issue(self, change: EditStep | TableData | str) -> PlotlibError | None:
        """
        *change* 不能用在数据集上时，查是不是只因为同一通道的标题不一致，能不能改成输出表继续。

        在输出表上试算同一个改动，草稿不变。

        Parameters
        ----------
        change : EditStep or TableData or str
            没能应用的步骤，或没能完成的表格编辑。

        Returns
        -------
        PlotlibError or None
            可以放宽时是第一处标题冲突（``dataset.unit_mismatch``，列位置、样品号按改动后的表）；
            已经是输出表，或在输出表上也不行时是 None，照原来的报错处理。
        """
        if self.table_type == 'output':
            return None
        try:
            if isinstance(change, (TableData, str)):
                result = _parsed(change, output=True)
            else:
                _, result = self._applied(change, as_output=True)
        except (PlotlibError, DesktopError):
            return None
        return result.dataset_error() if isinstance(result, OutputTable) else None

    def undo(self) -> EditPreview:
        """撤销一步。"""
        self._check_unlocked()
        if self._position == 0:
            raise DesktopValueError('error.editdataset.no_undo')
        self._result_at(self._position - 1)
        self._position -= 1
        return self.preview()

    def redo(self) -> EditPreview:
        """重做一步。"""
        self._check_unlocked()
        if self._position == len(self._history):
            raise DesktopValueError('error.editdataset.no_redo')
        self._result_at(self._position + 1)
        self._position += 1
        return self.preview()

    def preview(self) -> EditPreview:
        """当前结果的预览；最近一步是裁行时带上起止行明细。"""
        dataset = self.current
        preview = EditPreview(dataset=dataset, locked=self.locked, position=self._position, history=self.history,
                              sample_rows=_sample_rows(dataset))
        last = self._history[self._position - 1] if self._position else None
        if isinstance(last, EditOperation) and last.name == 'trim_rows':
            starts, ends, undetected = _trim_details(self._result_at(self._position - 1), last)
            preview = replace(preview, starts=starts, ends=ends, undetected=undetected, x=last.value('x'))
        return preview

    def begin_table_edit(self) -> TableData:
        """开始表格编辑并锁定草稿历史，返回包含来源元数据的独立数值副本。"""
        self._check_unlocked()
        table = lib.to_table_data(self.current)
        table.values.setflags(write=False)                         # 留作对比的原表只读
        self._editing = table
        return replace(table, values=table.values.copy())          # 交出去的是副本，表格控件可以直接改

    def finish_table_edit(self, table: TableData | str, *, as_output: bool = False) -> EditPreview:
        """
        完成表格编辑：库校验通过后和编辑前比较，有改动就加一步 `EditTable`，然后解锁。

        *table* 是表格控件的 `TableData` 或制表符文本。校验不过时库报错（带出错位置），草稿保持锁定、不加步骤。
        当前是输出表时结果也是输出表；*as_output* 为真时先转成输出表，和这次编辑记成一步。
        """
        if self._editing is None:
            raise DesktopValueError('error.editdataset.not_editing')
        edited = _parsed(table, output=as_output or self.table_type == 'output')
        step = table_step(self._editing, lib.to_table_data(edited))
        if step is not None:
            self._commit(*self._applied(step, as_output=as_output))
        self._editing = None
        return self.preview()

    def cancel_table_edit(self) -> EditPreview:
        """取消表格编辑：丢掉表格里的改动，解锁。"""
        if self._editing is None:
            raise DesktopValueError('error.editdataset.not_editing')
        self._editing = None
        return self.preview()

    def steps_to_save(self) -> tuple[EditStep, ...]:
        """
        保存要用的步骤；锁定时或没有步骤时报错。底数据集是 `base`。

        当前是输出表时附加一步转回数据集。调用方重放步骤时执行严格校验，草稿自身历史保持原样。
        """
        self._check_unlocked()
        if not self.dirty:
            raise DesktopValueError('error.editdataset.unchanged')
        return self.steps if self.table_type == 'dataset' else (*self.steps, ConvertTable('dataset'))

    # ── 内部 ──
    def _check_unlocked(self) -> None:
        if self._editing is not None:
            raise DesktopValueError('error.editdataset.locked')

    def _applied(self, step: EditStep, *, as_output: bool) -> tuple[EditStep, DataSet]:
        """在当前结果上试算一步，返回换成快照的步骤和结果；不改草稿。"""
        if isinstance(step, EditOperation) and any(isinstance(value, RowsFromPoints) for _, value in step.params):
            if not self.points_usable:
                raise DesktopValueError('error.editdataset.points_output' if self.table_type == 'output'
                                        else 'error.editdataset.points_unusable')
        before = self.current
        if as_output and self.table_type == 'dataset' and not isinstance(step, ConvertTable):
            step = ConvertTable('output', step)
        resolved = step.resolved(self._session, before)
        return resolved, resolved.apply(before)

    def _commit(self, step: EditStep, result: DataSet) -> None:
        """记下新的一步：丢掉可重做的部分和它们的缓存。"""
        del self._history[self._position:]
        for position in [p for p in self._cache if p > self._position]:
            del self._cache[position]
        self._history.append(step)
        self._position += 1
        self._remember(self._position, result)

    def _result_at(self, position: int) -> DataSet:
        """第 *position* 步之后的结果：有缓存直接用，否则从最近的缓存（或底数据集）重放。"""
        if position == 0:
            return self.base
        if position in self._cache:
            self._cache.move_to_end(position)
            return self._cache[position]
        start = max((p for p in self._cache if p < position), default=0)
        result = self._result_at(start)
        for step in self._history[start:position]:
            result = step.apply(result)
        self._remember(position, result)
        return result

    def _remember(self, position: int, result: DataSet) -> None:
        """放进缓存，超出份数或字节上限时丢掉最久没用的（刚放进去的这份总是留着）。"""
        self._cache[position] = result
        self._cache.move_to_end(position)
        while len(self._cache) > 1 and (len(self._cache) > _CACHE_STEPS
                                        or sum(r.data.nbytes for r in self._cache.values()) > _CACHE_BYTES):
            self._cache.popitem(last=False)


def anchored(dataset: DataSet) -> DataSet:
    """套壳：同一份数值，``father_idx`` 换成各列的位置，其余元数据复制（库的编辑原样带着来源，结果就指向这份数据）。"""
    dataset = dataset.ensure_updated()
    out = DataSet()
    out.data = dataset.data
    out.names, out.units, out.sample_idx = list(dataset.names), list(dataset.units), list(dataset.sample_idx)
    out.father_idx = list(range(dataset.data.shape[1]))
    out.initial_idx = list(dataset.initial_idx)
    return out.update_attributes()


def _valid_length(values: np.ndarray) -> int:
    """一列去掉末尾 NaN 后的行数（复数任一分量是 NaN 算缺测）。"""
    filled = np.flatnonzero(~np.isnan(values))
    return int(filled[-1]) + 1 if filled.size else 0


def _sample_rows(dataset: DataSet) -> tuple[tuple[int, int], ...]:
    """各样品的有效行数：这个样品所有列里最长的有效行数，按样品第一次出现的顺序。"""
    rows: dict[int, int] = {}
    for position, sample in enumerate(dataset.sample_idx):
        rows[sample] = max(rows.get(sample, 0), _valid_length(dataset.data[:, position]))
    return tuple(rows.items())


def _detached(dataset: DataSet) -> DataSet:
    """拼接用的副本：同一份数值，父列、原始列都记 -1，其余元数据复制。"""
    dataset = dataset.ensure_updated()
    out = DataSet()
    out.data = dataset.data
    out.names, out.units, out.sample_idx = list(dataset.names), list(dataset.units), list(dataset.sample_idx)
    out.father_idx = [-1] * dataset.data.shape[1]
    out.initial_idx = [-1] * dataset.data.shape[1]
    return out.update_attributes()


def _trim_details(before: DataSet, step: EditOperation):
    """一步裁行实际裁到的起止行（裁前编号）和没检出的（样品, 通道）。"""
    listed = step.listed_channels(before)
    start, end = (_library_bound(step.value(name)) for name in ('start', 'end'))
    length = step.value('length')
    starts, ends, undetected = [], [], []
    for position, (sample, channel) in enumerate(zip(before.sample_idx, before.channel_idx)):
        if channel not in listed:
            continue
        key = (sample, channel)
        first = start.get(key) if isinstance(start, dict) else start
        last = end.get(key) if isinstance(end, dict) else end
        if (isinstance(start, dict) and first is None) or (isinstance(end, dict) and last is None):
            starts.append((key, None))
            ends.append((key, None))
            undetected.append(key)
            continue
        valid = _valid_length(before.data[:, position])
        first = 0 if first is None else first
        if length is not None:
            last = first + length
        last = valid if last is None else last
        starts.append((key, min(first, valid)))
        ends.append((key, min(last, valid)))
    return tuple(starts), tuple(ends), tuple(undetected)
