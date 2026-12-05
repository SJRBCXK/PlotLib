"""定义会话中的数据集条目、绘图配方和批次结果。

配方保存重画所需的输入，渲染对象与后端实例由绘图批次持有。
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING

from plotlib.dataset import DataSet
from plotlib.group import Group
from plotlib.plot_spec import AxisStyle

if TYPE_CHECKING:
    from plotlib.backends.matplotlib_backend import MatplotlibFigures
    from plotlib.backends.plotly_backend import PlotlyFigures, PlotlyPages

from .requests import PlotRequest


# ============================================================================
# 数据集条目：Session 里每个数据集一条
# ============================================================================

@dataclass(frozen=True)
class FileSource:
    """数据集来自导入的文件。数据本身存进工程文件，这里记下当初怎么读的。"""

    path: str
    columns_per_sample: int


@dataclass(frozen=True)
class DerivedSource:
    """数据集由另一个数据集处理得到。数据本身存进工程文件，这里只作说明。"""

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
# 绘图批次：配方（写进工程文件）+ 结果（只在内存里）
# ============================================================================

@dataclass(frozen=True)
class FigureOverride:
    """单张图的坐标轴覆盖（双击图修改），叠在整批的坐标轴设置上面；字段为空表示不覆盖。"""

    x_axis: AxisStyle = AxisStyle()
    y_axis: AxisStyle = AxisStyle()
    y2_axis: AxisStyle = AxisStyle()


@dataclass(frozen=True)
class BatchRecipe:
    """重画一批图所需的全部输入，写进工程文件。

    ``groups_config`` 是绘图那一刻 ``Group.to_config()`` 的快照（新字典）。字典本身可变，
    冻结管不到它的内部，所以 Session 只读它、重画时用它重建 `Group`，不交给别处修改。
    画的是哪个数据集只记在 ``request`` 里，``dataset_id`` 是从它读的便捷属性，不另存一份。
    """

    groups_config: dict[str, dict]
    request: PlotRequest
    overrides: tuple[tuple[int | str, FigureOverride], ...] = ()     # 图的键 → 单张覆盖

    @property
    def dataset_id(self) -> int:
        """这批图画的数据集编号。"""
        return self.request.dataset_id


@dataclass
class Batch:
    """一批绘图结果：身份、配方和结果。

    ``figures`` 是库返回的结果容器，``pages`` 是 Plotly 多张图时的翻页结果（「全部页」窗口显示它），其余情况为 None。
    两者只在内存里，不进工程文件；打开工程时按配方重画。释放这批图时，每张图交给画它的后端 ``renderer.close``。
    """

    id: int
    created: datetime
    recipe: BatchRecipe
    figures: MatplotlibFigures | PlotlyFigures = field(repr=False)
    pages: PlotlyPages | None = field(default=None, repr=False)
