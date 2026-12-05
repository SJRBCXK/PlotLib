"""定义会话中的数据集条目、绘图配方和批次结果。

配方保存重画所需的输入，渲染对象与后端实例由绘图批次持有。
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING

from plotlib.dataset import DataSet
from plotlib.group import Group
from plotlib.plot_spec import FigureRef

if TYPE_CHECKING:
    from plotlib.figure_editor import FigurePatch, SkippedChange
    from plotlib.backends.matplotlib_backend import MatplotlibFigures
    from plotlib.backends.plotly_backend import PlotlyFigures, PlotlyPages

from .requests import PlotRequest


# ============================================================================
# 数据集条目：Session 里每个数据集一条
# ============================================================================

@dataclass(frozen=True)
class FileSource:
    """记录导入文件的路径及每个样品所占的列数。数据由对应条目持有。"""

    path: str
    columns_per_sample: int


@dataclass(frozen=True)
class DerivedSource:
    """记录派生数据集的父条目编号及处理说明。"""

    parent_id: int
    description: str        # 如「归一化」「分组计算：rev_camp」


type DatasetSource = FileSource | DerivedSource


@dataclass(frozen=True)
class DatasetEntry:
    """Session 里的一个数据集：编号、名字、数据、它自己的分组、来源。

    ``dataset`` 从不原地修改：处理数据总是产生新的条目，所以旧批次记着的编号永远指向画图时的数据。
    ``groups`` 由 `Group` 的接口原地修改；批次在绘图时另存一份配置快照，不受之后的修改影响。
    改名等操作用 ``replace`` 换一个新条目。
    """

    id: int
    name: str
    dataset: DataSet
    groups: Group
    source: DatasetSource


# ============================================================================
# 绘图批次：用于重画的配方和当前渲染结果
# ============================================================================

@dataclass(frozen=True)
class BatchRecipe:
    """重画一批图所需的设置、分组快照和修改历史。

    ``groups_config`` 是绘图那一刻 ``Group.to_config()`` 的快照（新字典）。字典本身可变，
    冻结管不到它的内部，所以 Session 只读它、重画时用它重建 `Group`，不交给别处修改。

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


@dataclass
class Batch:
    """一批绘图结果：身份、配方和结果。

    ``figures`` 是库返回的结果容器，``pages`` 是 Plotly 多张图时的翻页结果（「全部页」窗口显示它），其余情况为 None。
    两者都是内存中的渲染结果，重画依赖 ``recipe``。释放这批图时由各图的 ``renderer.close`` 处理。
    ``revision`` 是这批的版本号，每次成功的批次或单图修改加一；编辑窗口提交时带着读取时的版本，过期的提交不接受。
    ``page_mismatch`` 不为 None 时，有页的单图修改让累积翻页合成失败，``pages`` 还是修改前的合成（已过时）。
    """

    id: int
    created: datetime
    recipe: BatchRecipe
    figures: MatplotlibFigures | PlotlyFigures = field(repr=False)
    pages: PlotlyPages | None = field(default=None, repr=False)
    revision: int = 0
    page_mismatch: PageMismatch | None = None
