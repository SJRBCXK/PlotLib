"""GUI 组件与适配层之间共用的数据类型。"""

from typing import Literal, NotRequired, TypedDict

type ColorValue = str | list[int] | tuple[int, int, int]
type LineStyleValue = str | list[float] | tuple[float, ...]
type FigureKey = int | str | None  # None 表示 Plotly 的「全部页」条目。
type WindowState = Literal["visible", "hidden", "closed"]
type ExportScope = Literal["figure", "batch"]
type ExportFormat = Literal["png", "svg", "pdf", "html"]


class DatasetOption(TypedDict):
    id: int
    name: str


class DatasetItem(DatasetOption):
    parent: int | None  # 导入条目为 None，派生条目保留来源数据集编号。
    source: NotRequired[str]  # 悬停显示的文件路径或父数据集名称。


class ChannelItem(TypedDict):
    id: int
    unit: str


class SampleItem(TypedDict):
    id: int
    name: str  # 取该样品通道 0 对应的列名。


class GroupOptions(TypedDict):
    num: list[int]  # 按分组指定顺序排列的样品编号。
    color: NotRequired[ColorValue]
    linestyle: NotRequired[LineStyleValue]
    marker: NotRequired[str]
    hatch: NotRequired[str]


class GroupItem(GroupOptions):
    name: str


type GroupConfigValues = dict[str, GroupOptions]


class GroupChanges(TypedDict, total=False):
    """省略字段表示保持原值。样式值为 None 表示清除覆盖。"""

    num: list[int]
    color: ColorValue | None
    linestyle: LineStyleValue | None
    marker: str | None
    hatch: str | None


class ResultFigureItem(TypedDict):
    key: FigureKey
    title: str
    window_state: WindowState
    active: bool  # 只有可见窗口可以处于激活状态。


class ResultItem(TypedDict):
    id: int
    title: str
    dataset: int
    figures: list[ResultFigureItem]


class PreviewColumnItem(TypedDict):
    sample: int
    channel: int
    title: str
    sample_name: NotRequired[str]
    unit: NotRequired[str]


class ExportValues(TypedDict):
    scope: ExportScope
    format: ExportFormat
    dpi: int | None  # 仅 PNG 使用。
    path: str  # 单张图用文件路径，整批用目录路径。


class ScatterMapValues(TypedDict):
    color: int | None  # None 表示关闭颜色映射。
    size: int | None  # None 表示关闭大小映射。
    size_range: list[float]  # 最小和最大直径，单位为磅。


class LayerValues(TypedDict):
    x: int | None  # None 表示沿用全局 X 通道。
    y: int | None  # None 表示沿用全局 Y 通道。
    kind: str
    side: str
    neglog_x: bool
    neglog_y: bool
    mapping: ScatterMapValues | None


class ColorbarValues(TypedDict):
    cmap: str | None
    limits: list[float | None]  # 两个端点；端点为 None 时取自动值。
    scale: str | None
    title: str | None  # None 表示使用通道标题，空字符串表示隐藏标题。


class AxisValues(TypedDict, total=False):
    scale: str | None
    limits: list[float | None] | None  # 两端都为 None 时沿用原有范围。
    format: str | None
    scaler: float | None
    color: ColorValue | None


class LineValues(TypedDict, total=False):
    width: float | None
    linestyle: LineStyleValue | None
    marker: str | None
    marker_size: float | None


class FrameValues(TypedDict, total=False):
    width: float | None
    top: bool | None
    right: bool | None


class LegendValues(TypedDict, total=False):
    position: str | None
    font_size: float | None
    frame: bool | None
    draggable: bool | None


class TickValues(TypedDict, total=False):
    direction: str | None
    length: float | None
    width: float | None
    minor: bool | None
    minor_length: float | None
    minor_width: float | None
    label_font: str | None
    label_size: float | None
    label_pad: float | None
    minor_labels: str | None
    minor_label_font: str | None
    minor_label_size: float | None
    minor_label_pad: float | None


class AppearanceValues(TypedDict, total=False):
    """字段省略或为 None 时采用对应的绘图默认值。"""

    cmap: str | None
    font_family: str | None
    font_size: int | None
    font_weight: str | None
    lines: LineValues
    frame: FrameValues
    legend: LegendValues
    ticks: TickValues
    plotrange: int | None  # None 表示保留全部数据点。
    figsize: list[float | None] | None  # 设置图尺寸时必须同时填写宽和高。
    dpi: float | None


class PlotStyleValues(TypedDict):
    plot_appearance: AppearanceValues
    y_axis: AxisValues


class CurvePlotStyleValues(PlotStyleValues):
    x_axis: AxisValues
    y2_axis: AxisValues  # 没有右轴图层时仍保留该设置。


class CurveFormValues(CurvePlotStyleValues):
    dataset: int | None  # None 表示表单尚未选择数据集。
    backend: str
    legend_title: str | None  # "auto" 表示自动，None 表示无标题，其余为自定义文字。
    by: str
    merge_groups: bool
    accumulate: NotRequired[bool]  # Plotly 滑块累积；省略时按关闭处理。
    layers: list[LayerValues]
    colorbar: ColorbarValues


class BarStyleValues(TypedDict, total=False):
    color: ColorValue
    edge_color: ColorValue
    edge_width: float
    hatch: str
    error_color: ColorValue
    error_width: float
    capsize: float


type BarSeriesStyleEntry = tuple[int | str, BarStyleValues]


class BarFormValues(PlotStyleValues):
    dataset: int | None  # None 表示表单尚未选择数据集。
    backend: str
    legend_title: str | None  # "auto" 表示自动，None 表示无标题，其余为自定义文字。
    channels: list[int]
    x: str
    series: str
    reduce: str | None  # None 表示不汇总。
    errors: str | None  # None 表示无误差棒。
    mode: str
    width: float
    styles: list[BarSeriesStyleEntry]
