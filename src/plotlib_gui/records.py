"""定义会话中的数据集条目、派生来源、数据集处理结果和绘图批次记录。

派生来源记录创建数据集的操作及必要的摘要，绘图配方保存重画所需的输入，渲染对象与后端实例由绘图批次持有。
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, cast

from plotlib.dataset import DataSet, _require_dataset
from plotlib.formula_layers import FormulaLayer
from plotlib.group import Group
from plotlib.plot_spec import FigureRef

if TYPE_CHECKING:
    from plotlib.figure_editor import BarOrigin, CurveOrigin, FigurePatch, SkippedChange
    from plotlib.operators import OnsetDetails
    from plotlib.backends.matplotlib_backend import MatplotlibFigures
    from plotlib.backends.plotly_backend import PlotlyFigures, PlotlyPages

    from .editdataset import EditStep

from .requests import ComputeRequest, PlotRequest


# ============================================================================
# 数据集条目：Session 里每个数据集一条
# ============================================================================

@dataclass(frozen=True)
class FileSource:
    """记录导入文件的路径及每个样品所占的列数。数据由对应条目持有。"""

    path: str
    columns_per_sample: int


@dataclass(frozen=True)
class StepNote:
    """从工程文件读回的一步处理说明。文件里只存文字，*kind* 是步骤的登记名，*summary* 是保存时的说明。"""

    kind: str
    summary: str


@dataclass(frozen=True)
class DerivedSource:
    """记录派生数据集的父条目编号、处理说明和计算配方。

    父条目删除后，派生数据仍由自己的条目持有。目录用保留的父编号提示来源。
    ``compute`` 是算出这个数据集的计算设置（重排得到的为 None）；数据算完就固定，打开工程时不按它重算。
    ``edits`` 是数据集处理保存时的步骤（别的派生为 None），去掉了表格编辑的数值和拼接的数据集，只供显示，不能凭它重建数据。
    从工程文件打开的是 `StepNote`。
    """

    parent_id: int
    description: str        # 如「重排」「计算：归一化」「公式：c1 / max(c1)」
    compute: ComputeRequest | None = None
    edits: tuple[EditStep | StepNote, ...] | None = None


type DatasetSource = FileSource | DerivedSource


@dataclass(frozen=True)
class DatasetEntry:
    """会话中的数据集、具名分组方案及来源。

    ``dataset`` 从不原地修改：处理数据总是产生新的条目，所以旧批次记着的编号永远指向画图时的数据。
    ``schemes`` 将方案名映射到 ``Group``，按建立顺序排列，空字典表示尚无方案。增删方案、改名和整份保存都会替换映射。
    只删除方案内的分组时，会话在校验所有组名后更新对应的 ``Group``。已绘图批次各自持有配置快照。
    改名等操作用 ``replace`` 换一个新条目。
    输出表（`~plotlib.OutputTable`）不能登记，报 `TypeError`。
    """

    id: int
    name: str
    dataset: DataSet
    schemes: dict[str, Group]
    source: DatasetSource

    def __post_init__(self):
        _require_dataset(self.dataset)      # 目录里的数据都能画图和计算，输出表不登记


@dataclass(frozen=True)
class EditPreview:
    """
    数据集处理草稿的当前结果（`~plotlib_gui.editdataset.DatasetDraft` 的各个动作返回它），不登记进 Session。

    Attributes
    ----------
    dataset : DataSet
        草稿当前的结果。
    locked : bool
        是否正在表格编辑（草稿锁定）。
    position : int
        已应用的步数，0 是底数据集。
    history : tuple of EditStep
        全部步骤，按时间排列，包含可重做的部分。
    sample_rows : tuple of (int, int)
        ``(样品号, 有效行数)``：结果里各样品去掉末尾全 NaN 行后的行数，按样品在结果里的顺序。
    starts, ends : tuple of ((int, int), int or None)
        最近一步是裁行时，各（样品, 通道）实际裁到的起止行（裁前编号，半开区间；终点不设限时是该列的有效行数，
        超出时截到有效行数）；没检出为 None。别的步骤为空。
    undetected : tuple of (int, int)
        最近一步裁行里没检出的（样品, 通道）。
    x : int, 'index' or None
        最近一步裁行的 X 写法；别的步骤为 None。
    """

    dataset: DataSet
    locked: bool
    position: int
    history: tuple[EditStep, ...]
    sample_rows: tuple[tuple[int, int], ...]
    starts: tuple[tuple[tuple[int, int], int | None], ...] = ()
    ends: tuple[tuple[tuple[int, int], int | None], ...] = ()
    undetected: tuple[tuple[int, int], ...] = ()
    x: int | str | None = None


@dataclass(frozen=True)
class ComputePreview:
    """
    计算的试算结果（`~plotlib_gui.session.Session.preview_compute`），不登记进 Session。

    Attributes
    ----------
    dataset : DataSet
        用完整输入算出的数据集。使用同一份设置和不变的输入提交内置算子或公式时，可得到相同结果。
    new_columns : tuple of int
        计算产生的列在 *dataset* 里的位置：追加方式是各样品接在自己原通道后面的那些，提取方式是全部。
    sample_rows : tuple of (int, int)
        ``(样品号, 行数)``：各样品实际的结果行数，按样品在 *dataset* 里的顺序。超出的行是拼接补位。
        输出新 X 的算子以最后一个有限的 X 确定行数。重采样落在样品范围外的共用网格点仍是结果行。
    nonfinite : tuple of (int, int)
        ``(样品号, 行数)``：实际结果中至少一列新增通道出现 NaN 或无穷大的行数；
        同行只计一次，只列有非有限值的样品。
    resampled : tuple of (int, int)
        ``(样品号, 源通道号)``：提交时会先插值到等距网格再计算的输入列（滤波、起始点检测，以及 snip、arpls 基线
        遇到不等距的 x 或中间缺测时），按样品和通道顺序。滤波和基线回到原 X，起始点检测返回对应的真实数据行。
        显式重采样生成新 X，按自己的网格规则计算，与这里统计的临时插值无关。
    source_channels : tuple of (int, int)
        ``(列位置, 源通道号)``：*dataset* 里有单一来源的结果列，以及它在父数据集里的源通道号（由 ``father_idx`` 查出，
        样品号一致）。对应不上来源的结果列（``father_idx`` 为 -1）不列出。
    gaps : tuple of (int, int, int)
        ``(样品号, 源通道号, 缺测行数)``：参与计算的输入列中间（不在开头、末尾连续段里）的 NaN 行数，
        取自库在计算后发出的 `plotlib.PlotlibWarning`，规则见 `plotlib.interior_gaps`；公式只统计用到的通道。
    offsets : tuple of (int, float or None)
        ``(样品号, 偏移)``：按 X 裁行时各样品实际用的偏移（参数是按样品的快照，包括从点结果换来的），
        None 表示没检出、这个样品得 0 行；偏移是一个数或不是裁行时为空。
    source : DataSet
        父数据集。*gaps*、*omitted* 里是它的样品号；结果是每组或全部时，*dataset* 的样品号另从 0 编。
    layer : {'sample', 'group', 'all'}
        结果是每个样品、每组还是全部一个样品。
    omitted : tuple of int
        在计算范围里却没编组、因此没参与分组计算的样品号。
    outside : tuple of (int, int)
        ``(样品号, 通道号)``：限定了 Y 范围，却一个点都不在范围里的样品和通道；汇总时会跳过它们。
    """

    dataset: DataSet
    new_columns: tuple[int, ...]
    sample_rows: tuple[tuple[int, int], ...]
    nonfinite: tuple[tuple[int, int], ...]
    source: DataSet
    resampled: tuple[tuple[int, int], ...] = ()
    source_channels: tuple[tuple[int, int], ...] = ()
    gaps: tuple[tuple[int, int, int], ...] = ()
    offsets: tuple[tuple[int, float | None], ...] = ()
    layer: FormulaLayer = 'sample'
    omitted: tuple[int, ...] = ()
    outside: tuple[tuple[int, int], ...] = ()


@dataclass(frozen=True)
class XSample:
    """
    一个样品的 X 概况，见 `XOverview`。

    Attributes
    ----------
    sample : int
        样品号。
    group : str or None
        所在的组；没有按分组看时为 None。
    rows : int
        行数，限定范围后的。
    low, high : float or None
        X 的最小、最大有限值，没有时为 None。
    step : float or None
        典型点间隔：相邻 X 之差（取绝对值、去掉 0）的中位数。
    difference, group_difference : float or None
        X 和第一个样品、和本组第一个样品逐行最大差多少；行数不同或没法比时为 None。
    matches, group_matches : bool
        按当前的核对设置，能不能和第一个样品、和本组第一个样品逐行算。没有按分组看时两组值相同。
    """

    sample: int
    group: str | None
    rows: int
    low: float | None
    high: float | None
    step: float | None
    difference: float | None
    matches: bool
    group_difference: float | None
    group_matches: bool


@dataclass(frozen=True)
class XOverview:
    """
    计算前看各样品的 X 能不能对上（`~plotlib_gui.session.Session.x_overview`）。

    Attributes
    ----------
    samples : tuple of XSample
        按分组看时按组序和组内顺序，同一样品在几个组里时各列一次；否则按样品顺序。
    common : (float, float) or None
        各样品的 X 共有的一段；没有重叠或有样品没有 X 时为 None。
    """

    samples: tuple[XSample, ...]
    common: tuple[float, float] | None


@dataclass(frozen=True)
class OnsetPreview:
    """
    一条曲线的起始点诊断（`~plotlib_gui.session.Session.preview_onset`），不登记进 Session。

    Attributes
    ----------
    details : plotlib.operators.OnsetDetails
        库给出的判定过程：等距网格上的 x、信号和特征曲线，安静段、基线、阈值带、检测点和起点。
    resampled : bool
        判定前是否插值到了等距网格：只看 x、y 都有限的行，它们的 x 不等距时为真
        （x 等距但 y 中间缺测也可能为真）。
    """

    details: OnsetDetails
    resampled: bool


# ============================================================================
# 绘图批次：用于重画的配方和当前渲染结果
# ============================================================================

@dataclass(frozen=True)
class BatchRecipe:
    """重画一批图所需的设置、分组快照和修改历史。

    ``groups_config`` 是绘图那一刻所用分组方案 ``Group.to_config()`` 的快照（新字典），``group_scheme`` 是那套方案
    当时的名字。首次绘图没用分组时，两者分别为空字典和 ``None``。按分组重画时，会话用快照重建 ``Group``，
    因此后来修改、重命名或删除方案均不影响批次。会话按只读数据持有快照。

    批次设置栈与各图修改队列分别保存和撤销：

    - ``requests`` 是批次的设置栈：第一份是首次绘图的设置，最后一份是当前生效的；批次撤销去掉最后一份。
    - ``figure_patches`` 是各图的单图修改队列 ``{图的身份: (FigurePatch, ...)}``，按应用的先后排列。
      批次修改让某项的目标暂时不在时，这项仍留在队列里，目标回来后照常生效。字典只读，改动时换一份新的。
    - ``next_layer`` 是下一个要分配的图层编号（标识写成 ``'L<编号>'``），只增不减：撤销后再新建的图层
      也拿新标识，旧的单图修改不会接到它身上。

    画的是哪个数据集只记在设置里，``request``、``dataset_id`` 是从它读的便捷属性，不另存一份。
    """

    groups_config: dict[str, dict]
    requests: tuple[PlotRequest, ...]
    figure_patches: dict[FigureRef, tuple[FigurePatch, ...]] = field(default_factory=dict)
    next_layer: int = 1
    group_scheme: str | None = None

    @property
    def request(self) -> PlotRequest:
        """当前生效的批次设置（设置栈的最后一份）。"""
        return self.requests[-1]

    @property
    def dataset_id(self) -> int:
        """这批图画的数据集编号。"""
        return self.request.dataset_id


@dataclass(frozen=True)
class PageMismatch:
    """
    单图修改后 Plotly 累积翻页合成失败：和第一页设置不同的页，以及不同的设置名。

    取自库报错 ``figures.page_mismatch`` 的 ``pages``、``fields``；修改本身照常提交，「全部页」显示的合成已过时。
    """

    pages: tuple[int | str, ...]
    fields: tuple[str, ...]


@dataclass(frozen=True)
class BatchDrawing:
    """
    按配方画出的一份结果，不可变：重画、换图都换一份新的。

    Attributes
    ----------
    figures : MatplotlibFigures or PlotlyFigures
        库返回的结果容器。
    pages : PlotlyPages or None
        Plotly 多张图时的翻页结果（「全部页」窗口显示它），其余情况为 None。
    mismatch : PageMismatch or None
        不为 None 时，有页的单图修改让累积翻页合成失败，*pages* 还是修改前的合成（已过时）。
    """

    figures: MatplotlibFigures | PlotlyFigures
    pages: PlotlyPages | None = None
    mismatch: PageMismatch | None = None

    def release(self) -> None:
        """释放全部图；Plotly 的图不占资源，关闭什么也不做。"""
        for drawn in self.figures.values():
            drawn.renderer.close(drawn)


@dataclass(frozen=True)
class FigureEditOutcome:
    """单图编辑成功后的附带结果：重放时目标不在、跳过的旧修改，以及累积合成失败的页（没有则为 None）。"""

    skipped: tuple[SkippedChange, ...]
    mismatch: PageMismatch | None


@dataclass(frozen=True)
class EditIssue:
    """
    批次修改会让某张图的单图修改暂时不生效的一项（批次预检的跳过清单）。

    Parameters
    ----------
    ref : FigureRef
        单图修改属于哪张图。
    target, fields, reason, index
        同库的 `~plotlib.figure_editor.SkippedChange`：目标、跳过的字段、原因、队列里第几项。
        整张图在新批次里消失时，``target`` 为 ``('figure',)``、``fields`` 为空、``reason`` 为 ``'figure_missing'``、
        ``index`` 为 None（这张图的全部修改都不生效）。
    """

    ref: FigureRef
    target: tuple
    fields: tuple[str, ...]
    reason: str
    index: int | None = None


@dataclass(frozen=True)
class BatchProposal:
    """
    批次修改（应用、撤销、恢复）的预检结果。

    ``confirmation`` 为 None 表示没有单图修改被跳过，已经直接提交；否则候选留在 Session 里，
    用这个标识确认（``Session.commit_batch``）或取消（``Session.cancel_batch``），``issues`` 是会跳过的单图修改。
    ``mismatch`` 是候选的 Plotly 累积翻页合成失败的页和设置，没有则为 None。
    """

    confirmation: str | None
    issues: tuple[EditIssue, ...]
    mismatch: PageMismatch | None


@dataclass(frozen=True)
class FigureEntry:
    """
    一张图在结果目录里的状态：叫什么、列不列出来。只影响显示和导出的名字，不影响怎么画。

    Attributes
    ----------
    name : str or None
        用户起的名字；None 表示用默认名，默认名随数据和界面语言现算。
    removed : bool
        用户从目录删掉了。图仍在批次的结果里，重画时也照画，恢复时不用重画。
    """

    name: str | None = None
    removed: bool = False


@dataclass
class Batch:
    """一批绘图结果：身份、配方、目录状态和结果。

    ``drawing`` 是内存中的渲染结果，重画依赖 ``recipe``；``figures``、``pages``、``page_mismatch`` 是从它读的便捷属性。
    ``revision`` 是这批的版本号，每次成功的批次或单图修改加一；编辑窗口提交时带着读取时的版本，过期的提交不接受。

    ``name`` 是用户给这批起的名字，None 表示用数据集名。``entries`` 是各图的目录状态，只存改过的，按图的身份记：
    换了分图方式后暂时不在的图，状态留着，换回来照常生效。``pages_name`` 是 Plotly「全部页」的名字，它不是某一张图，
    所以单独记，None 表示用默认名。三者不属于配方，改动不重画、不增加 ``revision``。
    字典只读，改动时换一份新的。
    """

    id: int
    created: datetime
    recipe: BatchRecipe
    drawing: BatchDrawing = field(repr=False)
    revision: int = 0
    name: str | None = None
    entries: dict[FigureRef, FigureEntry] = field(default_factory=dict)
    pages_name: str | None = None

    @property
    def figures(self) -> MatplotlibFigures | PlotlyFigures:
        """这批的结果容器。"""
        return self.drawing.figures

    @property
    def pages(self) -> PlotlyPages | None:
        """翻页结果，见 `BatchDrawing`。"""
        return self.drawing.pages

    @property
    def page_mismatch(self) -> PageMismatch | None:
        """累积翻页合成失败的页和设置，见 `BatchDrawing`。"""
        return self.drawing.mismatch

    def ref(self, key: int | str) -> FigureRef:
        """图 *key* 的身份（分图方式加图键）；这批现在没有这张图时报 `KeyError`。"""
        return cast('CurveOrigin | BarOrigin', self.figures.origin).ref(key)

    def entry(self, key: int | str) -> FigureEntry:
        """图 *key* 的目录状态，没改过时是默认值。"""
        return self.entries.get(self.ref(key), FigureEntry())

    @property
    def listed(self) -> list[int | str]:
        """没从目录删掉的图键，按结果里的顺序。"""
        return [key for key in self.figures if not self.entry(key).removed]

    @property
    def removed(self) -> list[int | str]:
        """从目录删掉、现在的分图方式下有的图键。别的分图方式下删掉的不算，换回去时才在这里。"""
        return [key for key in self.figures if self.entry(key).removed]


# ============================================================================
# 工程内容：存进工程文件的部分
# ============================================================================

@dataclass(frozen=True)
class SavedBatch:
    """一批图存进工程的部分：配方只留当前设置，没有画好的图。字段同 `Batch`。"""

    id: int
    created: datetime
    recipe: BatchRecipe
    name: str | None = None
    entries: dict[FigureRef, FigureEntry] = field(default_factory=dict)
    pages_name: str | None = None


@dataclass(frozen=True)
class ProjectContent:
    """
    工程的持久化内容，由 `~plotlib_gui.project.write_project` 写入、`~plotlib_gui.project.read_project` 读取。

    Attributes
    ----------
    datasets : tuple of DatasetEntry
        数据集，按目录顺序。
    batches : tuple of SavedBatch
        绘图批次，按目录顺序。
    next_dataset_id, next_batch_id : int
        下一个要用的编号，编号只增不重用。
    """

    datasets: tuple[DatasetEntry, ...] = ()
    batches: tuple[SavedBatch, ...] = ()
    next_dataset_id: int = 1
    next_batch_id: int = 1


@dataclass(frozen=True)
class BatchFailure:
    """打开工程时画不出来的一批，和画图时的报错。"""

    batch: SavedBatch
    error: Exception


@dataclass(frozen=True)
class PreparedProject:
    """
    `~plotlib_gui.session.Session.prepare` 返回的候选工程。放弃切换时需调用 `release` 释放图形。

    Attributes
    ----------
    content : ProjectContent
        准备时用的内容。
    batches : tuple of Batch
        画好的批次。
    failures : tuple of BatchFailure
        画不出来的批次，换进会话时不包括它们。
    """

    content: ProjectContent
    batches: tuple[Batch, ...]
    failures: tuple[BatchFailure, ...] = ()

    def release(self) -> None:
        """不换了：释放画好的图。"""
        for batch in self.batches:
            batch.drawing.release()
