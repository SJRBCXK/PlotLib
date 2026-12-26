"""定义界面面板与接线适配层共享的数据字典。

类型描述数据集、分组、结果目录与表单设置。信号仍传递普通 Python 数据，字段省略的语义由相应字典约定。
"""

from collections.abc import Callable, Sequence
from typing import Literal, NotRequired, Protocol, TypedDict

type ColorValue = str | list[int] | tuple[int, int, int]
type LineStyleValue = str | list[float] | tuple[float, ...]
type FigureKey = int | str | None  # None 表示 Plotly 的「全部页」条目。
type ResultWindowKey = tuple[int, FigureKey]  # 批次编号和图键。
type WindowState = Literal["visible", "hidden", "closed"]
type ExportScope = Literal["figure", "batch", "selected"]
type ExportFormat = Literal["png", "svg", "pdf", "html"]
type EditTableType = Literal["dataset", "output"]
type DataExportScope = Literal["all", "visible"]
type DataExportLayout = Literal["standard", "plain"]
type DataExportFormat = Literal["csv", "xlsx"]


class DatasetOption(TypedDict):
    """选项控件使用的数据集编号和显示名称。"""
    id: int
    name: str


class DatasetItem(DatasetOption):
    """目录使用的数据集条目，含派生来源及可选样品列表。"""
    parent: int | None  # 导入条目为 None，派生条目保留来源数据集编号。
    source: NotRequired[str]  # 悬停显示文件路径或派生说明；多行说明的首行为来源摘要。
    samples: NotRequired[list[SampleItem]]  # 省略表示旧调用未提供样品，空列表表示零个样品。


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


class GroupSchemeItem(TypedDict):
    """数据集内的一套具名分组方案，组按保存顺序排列。"""

    name: str
    groups: list[GroupItem]


type GroupConfigValues = dict[str, GroupOptions]


class GroupPlanner(Protocol):
    """按父数据集样品号生成一份有序的编组预览。"""

    def __call__(
        self, samples: list[int], /, *, groups: int | None = None, size: int | None = None,
        linestyles: bool = True, names: Sequence[str] | None = None,
    ) -> GroupConfigValues: ...


class CollectValues(TypedDict):
    """收集源文件、按顺序选列并输出 CSV 所需的设置。"""
    folder: str
    file_type: str
    skip_lines: int
    channels: list[tuple[str, int]]  # 通道标签和从 1 开始的源列号。
    output: str


class ResultFigureItem(TypedDict):
    """批次下的图形行，带窗口状态和激活标记。"""
    key: FigureKey
    title: str
    window_state: WindowState
    active: bool  # 只有可见窗口可以处于激活状态。
    custom_name: NotRequired[str | None]  # None 表示沿用默认标题。
    default_title: NotRequired[str]


class ResultItem(TypedDict):
    """包含来源数据集和图形行的绘图批次条目。"""
    id: int
    title: str
    dataset: int
    figures: list[ResultFigureItem]
    dataset_name: NotRequired[str]  # 批次行的主标题。
    detail_label: NotRequired[str]  # 批次行的副标签，如「9 张」或 Plotly。
    custom_name: NotRequired[str | None]
    removed_count: NotRequired[int]  # 当前分图方式下已删除、可以恢复的图数。


class PreviewColumnItem(TypedDict):
    """按样品号和通道号标识数值预览中的一列。"""
    sample: int
    channel: int
    title: str
    sample_name: NotRequired[str]
    unit: NotRequired[str]
    channel_label: NotRequired[str]  # 面板可指定显示标签，单位和通道号仍按原值读取。
    channel_source: NotRequired[str]  # 筛选项和提示中的源通道说明。


type CellReader = Callable[[int, int, int], float | int | complex | None]  # 行位置、样品号、通道号。


class OffsetFromPoints(TypedDict):
    """从当前数据集的点结果中读取各样品的 X 偏移。"""

    kind: Literal["points"]
    dataset: int
    channel: int


class OffsetBySample(TypedDict):
    """数据裁剪的偏移快照，可附带用于显示的点结果来源。"""

    kind: Literal["by_sample"]
    values: list[list[int | float | None]]  # 每项为 [样品号, 偏移或 None]。
    source: NotRequired[OffsetFromPoints]  # 用 values 参与计算，来源失效时仍可使用快照。


class PointSourceItem(DatasetOption):
    """可为当前数据集提供偏移的点结果及其源通道。"""

    channels: list[int]


type ComputeParameterValue = str | int | float | bool | list[float] | list[float | None] | OffsetFromPoints | OffsetBySample | None
type ComputeMode = Literal["append", "extract"]
type ComputeX = int | Literal["index"] | None


class OperationComputeValues(TypedDict):
    """内置计算的登记名、原通道号与参数。"""

    kind: Literal["operation"]
    name: str
    channels: list[int]  # 按用户选择顺序传递。
    x: ComputeX  # 原通道号、从零起的行序号或无需 X。
    params: dict[str, ComputeParameterValue]


class FormulaComputeValues(TypedDict):
    """公式原文，引用的通道由内核解析。"""

    kind: Literal["formula"]
    text: str
    each: NotRequired[list[int]]  # 仅在使用 y 时填写。


type FormulaLayer = Literal["sample", "group", "all"]
type ComputeScope = Literal["sample", "among", "group"]
type FormulaRows = list[tuple[str, str] | tuple[str, str, FormulaLayer]]  # 省略层时按每个样品执行。


class ValueRangeValues(TypedDict):
    """取值前的闭区间，序号从 0 起，缺省一端表示该侧不限。"""

    by: Literal["index", "x", "y"]
    low: float | None
    high: float | None


class XCheckValues(TypedDict):
    """按当前范围和核对方式请求 X 概况，独立于计算通道和方法。"""

    dataset: int
    samples: list[int] | None
    x: ComputeX
    range: ValueRangeValues | None
    x_tolerance: float | None  # None 只比较行数，0 仅容许舍入误差。
    group_scheme: str | None


class LayeredCheckValues(XCheckValues):
    """分层公式检查绑定输入、执行范围与窗口允许的写法。"""

    rows: FormulaRows
    outputs: list[str]
    scope: ComputeScope | None  # 高级公式不限制层或成员引用。


class XSampleItem(SampleItem):
    """一条样品曲线裁切后的 X 概况，差值相对首个样品或本组首个样品。"""

    group: str | None
    rows: int
    low: float | None
    high: float | None
    step: float | None
    difference: float | None
    matches: bool
    group_difference: float | None
    group_matches: bool | None


class XOverviewValues(TypedDict):
    """按样品或组序排列的核对结果，common 为 X 的共同区间。"""

    samples: list[XSampleItem]
    matches: bool
    group_matches: bool | None
    common: list[float] | None


class CombineParameterItem(TypedDict):
    """库登记的参数。成员候选由当前样品范围或分组方案提供。"""

    name: str
    type: Literal["choice", "choices", "member"]
    choices: list[str]


class CombineMethodItem(TypedDict):
    """一种可用于样品间、组内或组间计算的方法。"""

    name: str
    per_member: bool  # 每个成员各得一个结果，组内使用时不能继续做组间计算。
    parameters: list[CombineParameterItem]


class CombineMethodValues(TypedDict):
    """单段设置，只提交当前方法的参数。"""

    name: str
    params: dict[str, int | str | list[str]]


class CombineComputeValues(TypedDict):
    """按通道套用同一套方法。样品间单独执行，组间接在组内之后。"""

    kind: Literal["combine"]
    channels: list[int]
    value: str
    among: CombineMethodValues | None
    within: CombineMethodValues | None
    between: CombineMethodValues | None
    feed: str | None  # 组内多项汇总时选一项供组间计算。
    keep: list[Literal["value", "within"]]  # 除末步外额外保留的结果。


class FormulaRowsComputeValues(TypedDict):
    """分行公式的原始行、输出变量和套用通道。"""

    kind: Literal["formula_rows"]
    rows: FormulaRows
    outputs: list[str]  # 每次求值时按此顺序输出。
    each: list[int] | None  # 使用 y 时按通道顺序各执行一次；否则为 None。


class ComputeFormValues(TypedDict):
    """预览和创建子数据集共用的计算表单。"""

    dataset: int
    samples: list[int] | None  # None 表示全部样品。列表按所选样品顺序传递。
    step: OperationComputeValues | FormulaComputeValues | FormulaRowsComputeValues | CombineComputeValues
    title: str | None  # None 使用自动标题；空字符串显式隐藏结果列标题。
    x: NotRequired[ComputeX]  # 成套方法或分层公式的 X，内置计算沿用 step.x。
    group_scheme: NotRequired[str | None]  # 方案快照由 Session 生成。
    range: NotRequired[ValueRangeValues | None]
    x_tolerance: NotRequired[float | None]
    scope: NotRequired[ComputeScope]  # 省略时兼容不限制写法的旧请求。


class ComputeParameterItem(TypedDict):
    """计算参数的登记名及默认值。缺省 default 表示调用时必须提供。"""

    name: str
    default: NotRequired[ComputeParameterValue]


class ComputeOperationItem(TypedDict):
    """登记的计算能力。参数标签、选项和控件由前端提供。"""

    name: str
    needs_x: bool
    mode: ComputeMode
    parameters: list[ComputeParameterItem]
    parts: NotRequired[list[str] | None]  # 多部分结果的登记名，按输出顺序排列。


class FormulaDiagnosticValues(TypedDict):
    """位置是相对输入字段的字符范围，左闭右开。整框错误可只给字段。"""

    key: str
    message: str
    start: int | None
    end: int | None
    row: NotRequired[int | None]  # 从 1 起算；单式或输出错误无行号。
    field: NotRequired[Literal["variable", "expression", "output"]]


class FormulaMissingChannelsItem(SampleItem):
    """指定样品缺少的原通道号。"""

    channels: list[int]


class FormulaCheckValues(TypedDict):
    """当前公式在所选样品上的即时检查结果。"""

    ok: bool
    diagnostic: FormulaDiagnosticValues | None
    channels: list[int]  # 固定引用的 cN 通道；y 的通道由提交时的 each 指定。
    missing: list[FormulaMissingChannelsItem]
    default_title: str | None  # 检查阶段可推断的单列标题；用到 y 时等试算生成。
    uses_y: NotRequired[bool]
    variables: NotRequired[list[str]]  # 分行解析成功时按行返回规整后的变量名。
    layered: NotRequired[bool]  # 需要跨样品计算时显示 X。
    uses_groups: NotRequired[bool]  # 需要分组时显示方案选择。


class ComputePreviewColumnItem(PreviewColumnItem):
    """复用样品与通道表头，并注明此列是否由计算产生。"""

    is_result: bool
    source_channel: NotRequired[int]  # 经确认的源通道号（cN）。


class ComputeNonfiniteItem(SampleItem):
    """完整试算中该样品的结果列出现非有限值的行数。"""

    rows: int


class ComputeResampledItem(SampleItem):
    """同一样品中，计算时临时插值到等距网格的源通道。"""

    channels: list[int]


class ComputeGapChannelItem(TypedDict):
    """一条源通道及其内部缺测行数。"""

    channel: int
    count: int


class ComputeGapItem(SampleItem):
    """同一样品中参与计算且有内部缺测的源通道。"""

    channels: list[ComputeGapChannelItem]


class ComputeOffsetItem(SampleItem):
    """裁行时某个样品实际采用的偏移。"""

    value: float | None


class ComputePreviewValues(TypedDict):
    """完整试算的表格节选与非有限值统计。"""

    columns: list[ComputePreviewColumnItem]
    rows: list[list[int | float | complex | None]]  # 按行排列，列顺序与表头相同。
    row_count: int  # 完整表格的行数，用来区分已显示和总行数。
    nonfinite: list[ComputeNonfiniteItem]
    resampled: NotRequired[list[ComputeResampledItem]]  # 兼容尚未提供重采样统计的预览。
    gaps: NotRequired[list[ComputeGapItem]]  # 兼容尚未提供输入缺测统计的预览。
    offsets: NotRequired[list[ComputeOffsetItem]]  # 裁行时回填；None 偏移表示该样品保留零行。
    layer: NotRequired[FormulaLayer]  # 结果中最细的输出层。
    omitted: NotRequired[list[SampleItem]]  # 没有参加分组计算的样品。
    outside: NotRequired[list[FormulaMissingChannelsItem]]  # Y 范围内没有匹配点的样品和通道。


class EditUnboundedRows(TypedDict):
    """这一端没有裁切边界。"""

    kind: Literal["unbounded"]


class EditFixedRow(TypedDict):
    """所有选中通道使用同一个行号。

    工作台表单使用从 1 开始的行号，由表单转换函数换算为内部边界。
    """

    kind: Literal["row"]
    row: int


class EditRowsFromPoints(TypedDict):
    """引用点结果；channel 为 None 时使用各通道自己的点。"""

    kind: Literal["points"]
    dataset: int
    channel: int | None


class EditRowsSnapshot(TypedDict):
    """按通道给定或从历史回填的表单行号，来源引用用于显示。

    工作台中的非空行号均为一基、起止均含，与内部冻结快照区分。
    """

    kind: Literal["snapshot"]
    values: dict[tuple[int, int], int | None]  # (样品号, 通道号) → 行号；None 为未检出。
    source: NotRequired[EditRowsFromPoints]


type EditRowBound = EditUnboundedRows | EditFixedRow | EditRowsFromPoints | EditRowsSnapshot


type EditParameterType = Literal["channel", "channels", "samples", "number", "integer", "bool", "choice", "text",
                                 "texts", "channel_texts", "sample_texts", "row_start", "row_end", "row_ranges",
                                 "length", "x", "dataset"]
type EditScalarValue = str | int | float | bool | None
type EditParameterValue = (EditScalarValue | list[int] | list[str] | list[tuple[int, int]]
                           | dict[int, str] | EditRowBound)


class EditParameterItem(TypedDict):
    """处理参数的界面投影，按登记类型创建控件并取回原值。"""

    name: str
    type: EditParameterType
    optional: bool  # 参数是否接受 None；缺省 default 表示函数未指定默认值。
    default: NotRequired[EditParameterValue]
    choices: NotRequired[list[EditScalarValue]]
    minimum: NotRequired[int | float]
    none_means: NotRequired[Literal["all", "omit"]]
    ordered: NotRequired[bool]
    source: NotRequired[Literal["units", "names"]]
    exclude: NotRequired[str]  # 另一参数名，其选中的实际通道号应从当前多选中排除。


class EditOperationItem(TypedDict):
    """登记的处理能力，参数按界面显示顺序排列。"""

    name: str
    parameters: list[EditParameterItem]


class OperationEditValues(TypedDict):
    """通用处理表单，行号为一基闭区间，数据集引用使用登记编号。"""

    kind: Literal["operation"]
    name: str
    params: dict[str, EditParameterValue]


# 工作台处理只提交登记式参数，表格编辑由独立信号直接提交 TableData 或 TSV。
type EditFormValues = OperationEditValues
type EditStepKind = str  # 实际登记名，或 edit_table；允许脚本扩展的操作。
type EditCloseChoice = Literal["save", "export", "discard", "keep"]


class EditPointCoverage(TypedDict):
    """某个样品在点结果中参与过检测的源通道。"""

    sample: int
    channels: list[int]  # 包括参与检测但未检出的通道。


class EditPointSourceItem(PointSourceItem):
    """点结果候选及实际检测范围，供逐通道裁切选择。"""

    coverage: list[EditPointCoverage]


class EditHistoryItem(TypedDict):
    """草稿的一步操作摘要，不携带整表数值。"""

    kind: EditStepKind
    summary: str  # 接线按当前语言生成的步骤摘要。


class EditTitleIssueValues(TypedDict):
    """同号通道标题不一致的首处冲突和零基物理列位置。"""
    message: str
    column: int
    sample: int
    channel: int
    expected: str
    unit: str


class ChannelTitlesItem(TypedDict):
    """同号通道的标题变体、覆盖样品与缺失样品。"""
    id: int
    titles: list[tuple[str, list[int]]]
    missing: list[int]


class EditDraftState(TypedDict):
    """当前草稿的底数据集、表类型、保存资格、表单候选和历史位置。"""

    base: DatasetOption
    locked: bool  # 草稿处于表格编辑期，对应界面解锁。
    dirty: bool
    can_undo: bool
    can_redo: bool
    samples: list[SampleItem]
    channels: list[ChannelItem]
    point_sources: list[EditPointSourceItem]
    datasets: list[DatasetOption]  # 拼接候选，除底数据集外的已登记数据集。
    points_reason: str | None  # 起始点候选不可用的本地化原因。
    history: list[EditHistoryItem]  # 按时间排列，包含可重做的步骤。
    history_index: int  # 已应用的步数，0 表示初始状态。
    table_type: EditTableType
    title_issue: EditTitleIssueValues | None  # 已提交结果的首处标题冲突，无冲突时为 None。
    channel_titles: list[ChannelTitlesItem]  # 输出表的标题变体；严格数据集为空列表。


class WorkbenchTableValues(TypedDict):
    """数据集工作台只读结果的完整轻量投影。

    ``columns``、``column_names``、``father`` 和 ``initial`` 等序等长；
    来源列位置使用原始零基编码，-1 表示无来源。reader 的行索引仍从 0 开始。
    """

    columns: list[PreviewColumnItem]
    column_names: list[str]  # 与 columns 等序的原始列名，用于精确名称筛选。
    row_count: int
    reader: CellReader
    father: list[int]
    initial: list[int]


class EditResultValues(WorkbenchTableValues):
    """同一份草稿结果的完整工作表投影与最近一步裁切明细。"""

    sample_rows: dict[int, int]  # 当前结果中各样品的有效行数。
    starts: dict[tuple[int, int], int | None]  # 键为裁切前的样品及通道号，值为零基起始行，None 为未检出。
    ends: dict[tuple[int, int], int | None]  # 半开区间终点；未检出为 None。
    undetected: list[tuple[int, int]]  # 参加裁切但未检出的源样品、通道。
    x: ComputeX  # 最近一步裁切的 X 方式，没有裁切时为 None。
    range_labels: dict[tuple[int, int], str]  # 与 starts 同键的一基闭区间显示文本（含未检出）。




class EditTableErrorValues(TypedDict):
    """表格提交失败的本地化提示和可定位位置。"""

    key: str
    message: str
    field: str | None  # 元数据标签或 data，不能定位时为 None。
    row: int | None  # 数据区零基行号；元数据标签行无此坐标。
    column: int | None  # 零基列位置，不计标签列。


class OnsetDiagnosisValues(TypedDict):
    """单条起始点诊断，三条数组共用诊断网格，保留源数据行序。"""

    algorithm: str
    feature_kind: Literal["derivative", "value", "energy", "aic", "levels"]
    x: list[float]
    y: list[float]
    feature: list[float]  # AIC 的搜索区间外为 NaN。
    resampled: bool
    quiet: list[float] | None  # 安静段按 X 值从小到大排列。
    level: float | None
    band: list[float | None] | None  # 单侧阈值的另一侧为 None。
    detected: float | None
    onset: float | None  # 未检出时仍返回可用曲线。


class OnsetDiagnosisErrorValues(TypedDict):
    """就地显示的诊断错误，可定位到登记参数或输入通道。"""

    key: str
    message: str
    field: str | None


class ResultExportSelection(TypedDict):
    """目录多选的目标及原始范围（figure 或 batch）。按批次导出时图键为 None。"""
    scope: ExportScope
    targets: list[ResultWindowKey]


class ExportValues(TypedDict):
    """图形导出的范围、格式和命名设置，由接线层解析成实际目标。"""
    scope: ExportScope
    format: ExportFormat
    dpi: int | None  # 仅 PNG 使用。
    folder: str
    name: str  # 单图文件名，不含扩展名。
    root: str | None  # None 表示直接使用保存目录作为批量导出的父目录。
    subfolders: dict[int, str | None]  # 单批可用 None 直接写入父目录。
    prefix: str
    suffix: str


class ExportBatchItem(TypedDict):
    """批量导出时用于识别批次和回填子文件夹的元数据。"""
    id: int
    title: str
    folder_name: str


class ExportFileItem(TypedDict):
    """相对保存位置的文件路径及覆盖状态。"""
    path: str
    exists: bool


class ExportPlanValues(TypedDict):
    """按实际写出规则计算的目标预览，有阻断原因时由 ``issue`` 说明。"""
    folder: str
    files: list[ExportFileItem]
    new_folders: list[str]
    issue: str | None


class DataExportScopeValues(TypedDict):
    """选定列范围的表尺寸和各布局、格式组合的写出资格。"""
    rows: int
    columns: int
    samples: int
    issues: dict[DataExportLayout, dict[DataExportFormat, str | None]]  # None 表示组合可写，否则为本地化原因。


class DataExportValues(TypedDict):
    """数据导出请求，范围选取和写出均由接线层执行。"""
    scope: DataExportScope
    layout: DataExportLayout
    format: DataExportFormat
    folder: str
    name: str  # 文件名，不含由格式决定的扩展名。


class ScatterMapValues(TypedDict):
    """散点颜色和直径可分别绑定的通道及直径范围。"""
    color: int | None  # None 表示关闭颜色映射。
    size: int | None  # None 表示关闭大小映射。
    size_range: list[float]  # 最小和最大直径，单位为磅。


class LayerValues(TypedDict):
    """单个曲线图层的取数通道、画法、轴归属、散点映射和标识。"""
    id: NotRequired[str | None]  # 缺省或 None 时由 Session 分配。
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
    marker: str | None  # 折线用 "none" 明确关闭标记，None 沿用下层设置。
    marker_size: float | None
    marker_color: ColorValue | None  # 无独立颜色时，标记跟随线色。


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


class FigureAppearanceValues(TypedDict, total=False):
    """批次和单图都支持的字体、线条、边框、图例与刻度设置。"""
    font_family: str | list[str] | None
    font_size: int | None
    font_weight: str | None
    lines: LineValues
    frame: FrameValues
    legend: LegendValues
    ticks: TickValues


class AppearanceValues(FigureAppearanceValues, total=False):
    """绘图表单的外观值。省略字段时沿用对应的绘图默认值。"""
    cmap: str | None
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
    group_scheme: NotRequired[str | None]  # 兼容旧表单。仅按组绘图时使用。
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
    group_scheme: NotRequired[str | None]  # 分组作为 X 轴或系列时使用。
    reduce: str | None  # None 表示不汇总。
    errors: str | None  # None 表示无误差棒。
    mode: str
    width: float
    styles: list[BarSeriesStyleEntry]


type EditFigureKey = int | str
type FigureKindValue = Literal["all", "group", "merged", "sample", "bars"]
type BarDimensionValue = Literal["sample", "group", "channel"]
type BarModeValue = Literal["group", "stack"]
type EditAxisKey = Literal["x_axis", "y_axis", "y2_axis"]
type EditLimits = tuple[float | None, float | None]
type AxisRangeMode = Literal["inherit", "auto", "manual"]
type MemberRows = int | tuple[int, int]


class FigureRefValues(TypedDict):
    """标识批次内的独立图，保留分图类别以区分同名图键。"""
    kind: FigureKindValue
    key: EditFigureKey


class BatchEditDataValues(TypedDict):
    """批次表单使用的来源名称、样品、通道和绘图分组快照。"""
    dataset: DatasetOption
    samples: list[SampleItem]
    channels: list[ChannelItem]
    groups: list[GroupItem]
    group_scheme: NotRequired[str | None]  # 画图时的方案名。缺省为旧批次，None 表示未使用分组。


class BatchEditTargetValues(TypedDict):
    """批次标识和读取时的版本。应用、撤销和恢复共用这份目标。"""
    batch_id: int
    revision: int


class CurveBatchEditSubmitValues(BatchEditTargetValues):
    """应用一份完整的曲线绘图设置。"""
    kind: Literal["curve"]
    form: CurveFormValues


class BarBatchEditSubmitValues(BatchEditTargetValues):
    """应用一份完整的柱状图绘图设置。"""
    kind: Literal["bar"]
    form: BarFormValues


type BatchEditSubmitValues = CurveBatchEditSubmitValues | BarBatchEditSubmitValues


class CurveBatchEditViewValues(CurveBatchEditSubmitValues):
    """回填当前生效的曲线批次设置及历史状态。"""
    data: BatchEditDataValues
    can_undo: bool


class BarBatchEditViewValues(BarBatchEditSubmitValues):
    """回填当前生效的柱状图批次设置及历史状态。"""
    data: BatchEditDataValues
    can_undo: bool


type BatchEditViewValues = CurveBatchEditViewValues | BarBatchEditViewValues


class EditFieldValues[T](TypedDict):
    """一个有效值及它是否含有单图覆盖。"""
    value: T
    edited: bool


class AxisEditValues(TypedDict, total=False):
    """单图轴设置。显式双空端点表示两端自动。"""
    scale: str
    limits: EditLimits
    format: str
    scaler: float
    color: ColorValue


class AxisEditStateValues(EditFieldValues[AxisEditValues]):
    """合并批次和单图设置后的轴值，以及单图范围的取值方式。"""
    range_mode: AxisRangeMode


class ColorbarEditValues(TypedDict, total=False):
    """颜色条样式，缺键保留已有设置，空标题隐藏标题。"""
    cmap: str
    limits: EditLimits
    scale: str
    title: str


class LineEditValues(LineValues, total=False):
    """单条折线的样式可另外覆盖其颜色。"""
    color: ColorValue


class ScatterEditValues(TypedDict, total=False):
    """单条散点曲线可覆盖的样式字段。"""
    color: ColorValue
    marker: str
    size: float
    filled: bool
    edge_color: ColorValue
    edge_width: float
    alpha: float


class FigureEditFields(TypedDict):
    """各类图的整图有效值，条件字段只在图支持时提供。"""
    name: EditFieldValues[str | None]
    figsize: EditFieldValues[tuple[float, float]]
    cmap: EditFieldValues[str]
    appearance: EditFieldValues[FigureAppearanceValues]
    x_title: EditFieldValues[str | None]
    y_title: EditFieldValues[str | None]
    legend_title: EditFieldValues[str]
    y_axis: AxisEditStateValues
    x_axis: NotRequired[AxisEditStateValues]
    y2_axis: NotRequired[AxisEditStateValues]
    y2_title: NotRequired[EditFieldValues[str | None]]
    colorbar: NotRequired[EditFieldValues[ColorbarEditValues]]
    members: NotRequired[EditFieldValues[tuple[int, ...]]]
    bar_mode: NotRequired[EditFieldValues[BarModeValue]]
    bar_width: NotRequired[EditFieldValues[float]]


class MemberEditStateValues(TypedDict):
    """一个样品在本图生效的取行规则和配色。"""
    rows: EditFieldValues[MemberRows | None]
    color: EditFieldValues[ColorValue | None]


class CurveEditStateValues(TypedDict):
    """按实际样品号和图层标识回填的曲线样式及图例。"""
    sample: int
    layer: str
    kind: Literal["line", "scatter"]
    style: EditFieldValues[LineEditValues | ScatterEditValues]
    label: EditFieldValues[str]


class BarEditStateValues(TypedDict):
    """按系列维度和原键回填的柱系列样式及图例。"""
    series: BarDimensionValue
    key: EditFigureKey
    style: EditFieldValues[BarStyleValues]
    label: EditFieldValues[str]


class ScatterEditOptions(TypedDict):
    """散点的映射占用。颜色映射要求使用实心标记。"""
    color_mapped: bool
    size_mapped: bool


class FigureEditOptions(TypedDict):
    """当前结果可选择的样品和可用的单图控件。"""
    backend: Literal["matplotlib", "plotly"]
    samples: list[SampleItem]
    axes: list[EditAxisKey]
    colorbar: bool
    layer_count: int
    scatter_mapping: dict[str, ScatterEditOptions]  # 按稳定图层标识查找。


class FigureEditTargetValues(BatchEditTargetValues):
    """单图编辑所需的批次版本和独立图身份。"""
    ref: FigureRefValues


class FigureEditViewValues(FigureEditTargetValues):
    """当前生效的单图值、控件选项和历史状态。"""
    figure: FigureEditFields
    members: dict[int, MemberEditStateValues]
    curves: list[CurveEditStateValues]
    bars: list[BarEditStateValues]
    options: FigureEditOptions
    can_undo: bool


class FigureEditChanges(TypedDict, total=False):
    """已改动的整图字段。缺键保持现状，None 清除整个字段的覆盖。"""
    name: str | None
    figsize: tuple[float, float] | None
    cmap: str | None
    appearance: FigureAppearanceValues | None
    x_axis: AxisEditValues | None
    y_axis: AxisEditValues | None
    y2_axis: AxisEditValues | None
    x_title: str | None
    y_title: str | None
    y2_title: str | None
    legend_title: str | None
    colorbar: ColorbarEditValues | None
    members: tuple[int, ...] | None
    bar_mode: BarModeValue | None
    bar_width: float | None


class MemberEditChanges(TypedDict):
    """按样品号提交新的取行规则或颜色。"""
    sample: int
    rows: NotRequired[MemberRows | None]
    color: NotRequired[ColorValue | None]


class CurveEditChanges(TypedDict):
    """按样品号和图层标识提交曲线覆盖。"""
    sample: int
    layer: str
    style: NotRequired[LineEditValues | ScatterEditValues | None]
    label: NotRequired[str | None]


class BarEditChanges(TypedDict):
    """按系列维度和系列原键提交柱系列覆盖。"""
    series: BarDimensionValue
    key: EditFigureKey
    style: NotRequired[BarStyleValues | None]
    label: NotRequired[str | None]


class FigureEditPatchValues(TypedDict, total=False):
    """一次应用包含的四类变更，省略未改动的目标。"""
    figure: FigureEditChanges
    members: list[MemberEditChanges]
    curves: list[CurveEditChanges]
    bars: list[BarEditChanges]


class FigureEditSubmitValues(FigureEditTargetValues):
    """把一份局部修改提交给目标图。"""
    patch: FigureEditPatchValues


type EditIssueTarget = (tuple[Literal["figure"]] | tuple[Literal["member"], int]
                        | tuple[Literal["curve"], int, str] | tuple[Literal["bar"], BarDimensionValue, EditFigureKey])


class EditIssueValues(TypedDict):
    """供界面定位的预检跳过项或单图字段错误。"""
    ref: FigureRefValues
    target: EditIssueTarget
    fields: list[str]
    code: str
    queue_index: NotRequired[int]  # 从 0 开始。
    values: NotRequired[dict[str, object]]  # 本地化所需的错误参数。


class BatchEditConflictValues(TypedDict):
    """待确认的批次候选及它会暂时跳过的单图修改。"""
    confirmation: str
    issues: list[EditIssueValues]


class PageMismatchValues(TypedDict):
    """累积合成失效时涉及的真实页键与整图设置名，供过时提示显示。"""
    pages: list[EditFigureKey]
    fields: list[str]
