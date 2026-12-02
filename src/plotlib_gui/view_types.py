"""定义界面面板与接线适配层共享的数据字典。

类型描述数据集、分组、结果目录与表单设置。信号仍传递普通 Python 数据，字段省略的语义由相应字典约定。
"""

from typing import Literal, NotRequired, Protocol, TypedDict

type ColorValue = str | list[int] | tuple[int, int, int]
type LineStyleValue = str | list[float] | tuple[float, ...]
type FigureKey = int | str | None  # None 表示 Plotly 的「全部页」条目。
type WindowState = Literal["visible", "hidden", "closed"]
type ExportScope = Literal["figure", "batch"]
type ExportFormat = Literal["png", "svg", "pdf", "html"]


class DatasetOption(TypedDict):
    """选项控件使用的数据集编号和显示名称。"""
    id: int
    name: str


class DatasetItem(DatasetOption):
    """目录使用的数据集条目，带父数据集编号及可选来源。"""
    parent: int | None  # 导入条目为 None，派生条目保留来源数据集编号。
    source: NotRequired[str]  # 悬停显示的文件路径或父数据集名称。


class ChannelItem(TypedDict):
    """用数据集内部的通道号及单位标识一条通道。"""
    id: int
    unit: str


class SampleItem(TypedDict):
    """用实际样品号及显示名称标识一个样品。"""
    id: int
    name: str  # 取该样品通道 0 对应的列名。


class GroupOptions(TypedDict):
    """按顺序记录分组成员及可选样式字段。"""
    num: list[int]  # 按分组指定顺序排列的样品编号。
    color: NotRequired[ColorValue]
    linestyle: NotRequired[LineStyleValue]
    marker: NotRequired[str]
    hatch: NotRequired[str]


class GroupItem(GroupOptions):
    """分组列表使用的具名分组配置。"""
    name: str


type GroupConfigValues = dict[str, GroupOptions]


class GroupPlanner(Protocol):
    """按父数据集样品号生成一份有序的编组预览。"""

    def __call__(
        self, samples: list[int], /, *, groups: int | None = None, size: int | None = None,
        linestyles: bool = True,
    ) -> GroupConfigValues: ...


class CollectValues(TypedDict):
    """收集源文件、按顺序选列并输出 CSV 所需的设置。"""
    folder: str
    file_type: str
    skip_lines: int
    channels: list[tuple[str, int]]  # 通道标签和从 1 开始的源列号。
    output: str


class GroupChanges(TypedDict, total=False):
    """省略字段表示保持原值。样式值为 None 表示清除覆盖。"""

    num: list[int]
    color: ColorValue | None
    linestyle: LineStyleValue | None
    marker: str | None
    hatch: str | None


class ResultFigureItem(TypedDict):
    """批次下的图形行，带窗口状态和激活标记。"""
    key: FigureKey
    title: str
    window_state: WindowState
    active: bool  # 只有可见窗口可以处于激活状态。


class ResultItem(TypedDict):
    """包含来源数据集和图形行的绘图批次条目。"""
    id: int
    title: str
    dataset: int
    figures: list[ResultFigureItem]


class PreviewColumnItem(TypedDict):
    """按样品号和通道号标识数值预览中的一列。"""
    sample: int
    channel: int
    title: str
    sample_name: NotRequired[str]
    unit: NotRequired[str]


class ExportValues(TypedDict):
    """提交导出所需的范围、格式、分辨率及路径。"""
    scope: ExportScope
    format: ExportFormat
    dpi: int | None  # 仅 PNG 使用。
    path: str  # 单张图用文件路径，整批用目录路径。


class ScatterMapValues(TypedDict):
    """散点颜色和直径可分别绑定的通道及直径范围。"""
    color: int | None  # None 表示关闭颜色映射。
    size: int | None  # None 表示关闭大小映射。
    size_range: list[float]  # 最小和最大直径，单位为磅。


class LayerValues(TypedDict):
    """单个曲线图层的取数通道、画法、轴归属和散点映射。"""
    x: int | None  # None 表示沿用全局 X 通道。
    y: int | None  # None 表示沿用全局 Y 通道。
    kind: str
    side: str
    neglog_x: bool
    neglog_y: bool
    mapping: ScatterMapValues | None


class ColorbarValues(TypedDict):
    """提交颜色条的色带、范围、尺度及标题设置。"""
    cmap: str | None
    limits: list[float | None]  # 两个端点；端点为 None 时取自动值。
    scale: str | None
    title: str | None  # None 表示使用通道标题，空字符串表示隐藏标题。


class AxisValues(TypedDict, total=False):
    """单轴的可选范围、格式、尺度及着色覆盖。"""
    scale: str | None
    limits: list[float | None] | None  # 两端都为 None 时沿用原有范围。
    format: str | None
    scaler: float | None
    color: ColorValue | None


class LineValues(TypedDict, total=False):
    """曲线外观的可选线宽、线型及标记。"""
    width: float | None
    linestyle: LineStyleValue | None
    marker: str | None
    marker_size: float | None


class FrameValues(TypedDict, total=False):
    """图形边框的可选边宽和边线开关。"""
    width: float | None
    top: bool | None
    right: bool | None


class LegendValues(TypedDict, total=False):
    """图例位置、字号及交互性的可选设置。"""
    position: str | None
    font_size: float | None
    frame: bool | None
    draggable: bool | None


class TickValues(TypedDict, total=False):
    """主次刻度、刻度文字及其尺寸和格式选项。"""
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
    """共享图形外观和左 Y 轴设置的表单数据。"""
    plot_appearance: AppearanceValues
    y_axis: AxisValues


class CurvePlotStyleValues(PlotStyleValues):
    """在共享外观上增加 X 轴和右 Y 轴设置。"""
    x_axis: AxisValues
    y2_axis: AxisValues  # 没有右轴图层时仍保留该设置。


class CurveFormValues(CurvePlotStyleValues):
    """曲线绘图表单提交的图层、配色和分图设置。"""
    dataset: int | None  # None 表示表单尚未选择数据集。
    backend: str
    legend_title: str | None  # "auto" 表示自动，None 表示无标题，其余为自定义文字。
    by: str
    merge_groups: bool
    accumulate: NotRequired[bool]  # Plotly 滑块累积；省略时按关闭处理。
    layers: list[LayerValues]
    colorbar: ColorbarValues


class BarStyleValues(TypedDict, total=False):
    """柱体填充、描边、纹理及误差棒的可选设置。"""
    color: ColorValue
    edge_color: ColorValue
    edge_width: float
    hatch: str
    error_color: ColorValue
    error_width: float
    capsize: float


type BarSeriesStyleEntry = tuple[int | str, BarStyleValues]


class BarFormValues(PlotStyleValues):
    """柱状图表单提交的通道顺序、汇总和系列样式。"""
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
