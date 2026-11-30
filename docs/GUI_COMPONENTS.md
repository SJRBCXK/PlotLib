# PlotLib 桌面程序：前端组件清单

> 2026-11-27。写给前端 Agent。根据 plotlib 库现有的公开接口整理，列出桌面程序需要的界面组件。
> 外观规范见 `GUI_WORK_PLAN.md` 3.5.1 和 `GUI_DESIGN_PROMPT.txt`；整体架构见 `GUI_WORK_PLAN.md` 第 3 节。
> 信号名、方法名都是**暂定**的，G4.5 接线时双方再定最终名字；组件放在哪一页、怎么排布由前端决定。

## 1. 所有组件都遵守的约定

**被动视图。** 组件只做两件事：

1. **发出操作**：用户的操作通过 Qt 信号发出去，参数只用普通 Python 数据（`str`、`int`、`float`、`bool`、`list`、`dict`、`None`）。
   组件自己不去执行操作，也不判断操作合不合法（合不合法由库在执行时报错，错误会显示在状态栏）。
2. **显示给它的数据**：提供 `set_xxx(普通数据)` 方法。数据由接线层从程序状态里读出来、转好以后交给组件。
   组件用这些方法刷新控件时，要用 `QSignalBlocker` 屏蔽自己的信号，否则「显示」会被当成「用户改了」再发出去。

**表单类组件**（一组设置项）统一提供：`values() -> dict`、`set_values(dict)`、信号 `changed(dict)`（任一项改动后发出完整的 `values()`）。

G4.5b 起，组件参数、表单返回值和画廊数据共用 [`view_types.py`](../src/plotlib_gui/view_types.py) 的 `TypedDict`。Qt 信号继续传普通字典。显示数据用 `…Item` 或 `…Option`，表单提交和回填用 `…Values`。字段含义和适配规则见 [组件接口定稿](#组件接口定稿)。

**不导入** `plotlib_gui.session`，不调用 plotlib 的方法；唯一例外是可以从 `plotlib.style` 读选项表的键当作下拉框选项（第 2 节），
这样选项只有一份来源。

**「不指定」是一个合法的值。** 库里大多数样式字段写 `None` 表示「不改，沿用默认」。所以：

- 下拉框第一项是「默认」，对应 `None`；
- 数字输入框可以留空，留空对应 `None`；
- 开关类用三态：默认（`None`）/ 是（`True`）/ 否（`False`）。

**`None` 的含义按字段来，不全是「默认」。** 表单发出的值和库的参数一一对应，翻译层（G4.2）按字段处理，不做统一转换。
下面这些字段的 `None` 有自己的意思，界面上的文字要按这个写：

| 字段 | 取值和含义 |
|---|---|
| 样式对象的字段（线宽、线型、边框、图例、刻度、柱样式等） | `None` = 默认（沿用下一层） |
| `legend_title` | `'auto'` = 自动；`None` = 不加标题；其他字符串 = 自定义 |
| 图层的 `x`、`y` | `None` = 用全局设置的 X、Y 通道 |
| 柱状图 `reduce` | `None` = 不汇总（每格至多一个值） |
| 柱状图 `errors` | `None` = 没有误差棒 |
| `figsize` | `None` = 按分图方式自动 |
| `plotrange` | `None` = 画全部数据点 |
| 颜色条 `limits` 的某一端 | `None` = 这一端自动 |
| 颜色条 `title` | `None` = 用颜色通道的列标题；`''` = 不显示标题 |

**数据集编号 `dataset_id`。** 由 Session 分配：从 1 开始的整数，只增不减，**删除后也不再使用**，所以一个旧编号永远不会指到另一个数据集上。
组件把它当作不透明的标识，只保存、回传，不做运算，也不拿它当列表下标。
**凡是作用于某个数据集的组件，在显示或打开时记住它的编号，发出的信号都带上这个编号**；不要在发信号时才去问「现在目录里选的是哪个」，
因为用户可能在窗口打开期间切换了目录里的选择。

**组件预览。** 用 `python -m plotlib_gui.panels.gallery` 查看单个演示状态，用 `python -m plotlib_gui._preview_all_windows` 批量生成截图。预览使用演示数据。

### 组件文件

`panels/` 按功能组织。只在一个表单内使用的子控件跟表单放在一起，按类和文件内小节查找。跨表单使用的字段在 `form_fields.py`。主窗口在 `main_window.py`，用组件所在模块的完整路径导入。

| 文件 | 组件 |
| --- | --- |
| `catalog.py` | 数据集、组、图形三个目录页 |
| `data_views.py` | 数值预览、样品与通道表 |
| `file_dialogs.py` | 导入与导出设置 |
| `feedback.py` | 状态栏与错误详情 |
| `form_fields.py` | 下拉、数值、颜色字段与样式示例 |
| `curve_plot_form.py` | 曲线设置、图层编辑、颜色条 |
| `bar_plot_form.py` | 柱状图设置、通道顺序、系列样式 |
| `plot_style_dialog.py` | 绘图外观、坐标轴设置和公共样式对话框 |
| `group_editor.py`、`figure_window.py` | 分组编辑器、图窗外框 |
| `gallery.py` | 组件画廊与演示数据 |

## 2. 选项的标准写法

下拉框**显示**中文，**发出和接收**的是下面的标准值（字符串原样）。前五项可以直接读 `plotlib.style` 里对应字典的键。

| 选项 | 标准值 | 来源 |
|---|---|---|
| 线型 | `solid` `dash` `dot` `dashdot` | `plotlib.style.LINESTYLES` |
| 标记 | `circle` `square` `triangle-up` `triangle-down` `diamond` `cross` `x` | `plotlib.style.MARKERS` |
| 柱纹理 | `slash` `backslash` `vertical` `horizontal` `cross` `x` `dot` `none` | `plotlib.style.HATCHES` |
| 色带 | `viridis` `plasma` `inferno` `magma` `cividis` | `plotlib.style.COLORMAPS` |
| 图例位置 | `upper right` `upper left` `lower right` `lower left` `upper center` `lower center` `center left` `center right` `center` `best` `outside right` `outside top right` | `plotlib.style.LEGEND_POSITIONS` |
| 刻度方向 | `out` `in` | |
| 次刻度文字 | `none` `short` `full` | |
| 坐标轴刻度类型 | `linear` `log` `symlog` `logit`（后两种只有 matplotlib） | |
| 颜色条刻度类型 | `linear` `log` | |
| 分图方式 | `all`（全部一张）`group`（按分组）`sample`（每个样品一张） | |
| 图层画法 | `line` `scatter` | |
| 图层所在轴 | `left` `right` | |
| 柱状图维度 | `sample` `group` `channel` | |
| 柱状图排法 | `group`（并排）`stack`（堆叠） | |
| 汇总方法 | `mean` `median` `first` `last` `max` `min` `std` `sem` | |
| 误差棒 | `std` `sem` | |
| 后端 | `matplotlib`（静态图）`plotly`（交互图） | |

**颜色**统一发出 `'#rrggbb'` 字符串（用颜色选择器）。

## 3. 组件清单

按优先级分两批。第一批是「导入数据 → 分组 → 绘图 → 看图」跑通所需的，验收只看这条闭环；第二批可以晚一点。
工程文件的打开和保存、导出在 G4 之后才接通，组件可以先画，但不算第一批的验收项。

### 第一批

#### 3.1 主窗口 `MainWindow`

在现有骨架上改，菜单沿用骨架的「文件｜数据｜分组｜绘图｜视图」：

- **菜单**：
  - 文件：打开工程…（`*.plb`）、保存工程、工程另存为…、导出当前图…、退出（工程和导出在 G4 之后接通）；
  - 数据：导入数据…（打开 3.2 的导入对话框）、数据预览（第二批，3.16）；
  - 分组：新建分组…、保存分组方案…、载入分组方案…；
  - 绘图：折线图…、散点图…、柱状图…：各打开对应的绘图设置窗口（3.6、3.13），折线图和散点图打开的是同一个曲线图设置，只是新图层的默认画法不同；
    设置窗口里的「绘制」按钮才真正提交；
  - 视图：层叠窗口、平铺窗口、关闭全部窗口。
- **左栏**：「数据集 / 组 / 图形」三个页签都是目录。数据集页按来源层级列出**数据集名称**（3.2），组页显示选中数据集上的分组（3.4），
  图形页显示绘图结果（3.9）。**支持多个数据集并存**（用户 11-27 定）：导入的数据和以后处理产生的子数据集都是独立的数据集，导入不会替换已有的。
- **中央**：`QMdiArea`，装图窗（3.8）。
- **状态栏**：见 3.10。
- **信号**：每个菜单项一个，如 `open_project_requested(path)`、`save_project_requested(path | None)`、`export_requested`。
  需要选文件的操作，由主窗口弹出文件对话框，选好后带上路径发出；取消就不发。
- **方法**：`set_title(str)`（如工程名）、`set_action_enabled(name, bool)`（比如没有数据时绘图菜单变灰；只是提示，不代替库的检查）。

#### 3.2 导入对话框 `ImportDialog` 和数据集目录 `DataSetList`

从顶部菜单「数据 → 导入数据…」打开 `ImportDialog`。

- `ImportDialog`：选文件（路径）、**每个样品占几列**（整数，≥ 2，含样品名那一列；读数据必须要这个数）。点「导入」后发出
  `open_requested(path: str, columns_per_sample: int)`，主窗口以 `open_data_requested(path, columns_per_sample)` 转发。取消不发请求。导入的结果是**新增**一个数据集。
- `DataSetList` 用树形目录显示数据集名称。导入的数据在顶层，处理结果挂在来源下面。
  定稿接口 `set_datasets(datasets: Sequence[DatasetItem])` 接收 `id`、`name` 和必填的 `parent`。导入条目的 `parent` 为 `None`，派生条目保留来源数据集的编号。父项已删除时，派生条目显示在顶层。
  可选的 `source` 显示在悬停提示第二行。导入条目传文件路径，派生条目传父数据集名称。
- `set_current(id)` 刷新选中项。用户单击时发出 `current_changed(id)`，接线层据此刷新组页。当前选择属于界面状态。

#### 3.3 样品表 `SampleTable`（独立组件）

组件已实现，放置位置待定。

- 显示样品和通道的**元数据**，不显示数值（数值预览在第二批，3.16）：每行一个样品，列为样品号、样品名，后面每个通道一列显示该通道的列标题（含单位）。
  `set_samples(samples: list[dict])`，元素如 `{'id': 3, 'name': 'S3'}`；`set_channels(channels: list[dict])`，元素如 `{'id': 1, 'unit': "Zs'(ohm)"}`。
  样品号可能不连续（如 0、3、4），不要假设等于行号。
- 刷新当前数据集时先调用 `set_dataset(dataset_id)` 绑定编号，再提供样品和通道。传 `None` 清除当前数据集。
- 交互支持多选样品。`selection_changed(dataset_id: int, ids: list[int])` 带上绑定的数据集编号，可用于「用选中的样品新建分组」。也可以用 `selected_ids()` 查询当前样品选择。

#### 3.4 分组列表 `GroupList`（组页，显示选中数据集上的分组）

每个数据集有自己的一套分组，互不通用（库里的 `Group` 必须建在同一个数据集上）。

- 显示：每行一个分组：组名、样品号列表、样式小样（颜色色块、线型、标记、纹理，没写的不显示）。
  `set_groups(dataset_id: int | None, groups: Sequence[GroupItem])`，组件记住这个编号。条目如 `{'name': 'A', 'num': [0, 3], 'color': '#1e40af', 'linestyle': 'dash'}`，默认样式可省略。
  传 `None` 表示目录里没有选中数据集，此时禁用分组按钮。
  刚由分组计算（`Group.apply`）等处理得到的子数据集没有分组，显示为空列表即可。
- 按钮：新建、编辑、删除。
- 信号都带上数据集编号：`add_requested(dataset_id)`（打开 3.5 的对话框）、`edit_requested(dataset_id, name: str)`、`delete_requested(dataset_id, name: str)`。

#### 3.5 分组编辑对话框 `GroupEditorDialog`

- 字段：组名；成员样品（**有顺序**：用可勾选、可上下移动的列表，顺序有意义，第一个样品决定合并图里的组首色）；
  可选样式：颜色、线型、标记、纹理（都可以「默认」）。
- 方法：`set_dataset(dataset_id: int)`（打开时绑定，之后不随目录里的选择变化）、`set_samples(samples)`（同 3.3，是这个数据集的样品）、
  `set_values(name: str, options: dict)`（编辑时填入现有分组的完整配置）。
- 下面两个信号的第一个参数都是绑定的 `dataset_id`。
- **新建**：组名可编辑。点「确定」后发出 `accepted_config(dataset_id, config: dict)`，形如 `{'A': {'num': [3, 0], 'color': '#1e40af', 'linestyle': 'dash'}}`，只放写了的样式字段。
- **编辑**：组名锁定，不可改（库的 `Group.set` 按组名找到分组、替换整份配置；改名以后另作一个动作）。
  点「确定」后发出 `accepted_edit(dataset_id, name: str, changes: dict)`，`changes` **只放用户动过的字段**：改成新值的给新值，用户明确选了「默认」（重置）的给 `None`，
  没动过的字段不出现。接线层在原配置的**副本**上应用：非空值覆盖，`None` **删除这个键**（库的 `Group.set` 收到 `color=None` 会报错，省略这个键才是恢复默认），
  再把完整配置交给 `Group.set`，这样编辑器不认识的字段和写法都原样保留。
- 原配置里可能有编辑器表示不了的写法：库还接受 CSS 颜色名（如 `'red'`）、RGB 三元组、自定义虚线（如 `(6, 2)`）。
  遇到这种值，对应控件显示为「自定义（保持原样）」，用户不动它就不出现在 `changes` 里。
- 点「取消」什么都不发。对话框里没点确定的修改只留在对话框里。

#### 3.6 曲线图设置 `CurvePlotForm`（从「绘图」菜单打开的设置窗口，表单类）

对应库的 `DataPlotter.plot(...)`。打开时由接线层用上一次提交的设置填入（`set_values`）。窗口内的修改保留为草稿，点「绘制」时才提交（G4.1 第 1 项）。

| 字段 | 控件 | 说明 |
|---|---|---|
| `dataset` | 下拉 | 值为 `dataset_id`，选项由 `set_datasets` 给出。首次打开由接线层用目录选择初始化，之后以下拉选择为准。切换时发出 `dataset_changed(dataset_id)`，接线层调用 `set_channels(channels)` 和 `set_groups(groups)` 更新通道与分组信息。缺失的通道保留原编号并标为「通道缺失」，可重新选择。 |
| `by` | 三选一 | 分图方式。多图层时提示按样品分图。 |
| `merge_groups` | 勾选 | 只在 `by='group'` 时可用：所有分组画在一张图上 |
| `legend_title` | 下拉 + 文本 | 「自动」= `'auto'`，「不加」= `None`，或自定义文字（可含 `{name}`，会换成每张图的名字） |
| `layers` | 图层列表（3.7） | |
| `colorbar` | 颜色条设置 | 只在有图层用了颜色映射时可用：色带、范围（下限、上限，各自可空 = 自动）、刻度类型、标题。标题是三选一：「自动」= `None`（用颜色通道的列标题）、「无标题」= `''`、「自定义」+ 文本。关掉最后一个颜色映射时不要清空这些设置，下次再开映射还在；要不要传给库由翻译层判断 |
| `backend` | 二选一 | matplotlib / plotly |

从折线或散点菜单首次打开时，通过 `default_kind` 指定画法。复用窗口时调用 `set_default_kind(kind)`，更新「添加图层」的默认画法，保留已有图层和草稿。`set_values` 和选项刷新不发操作信号。「绘制」发出 `plot_requested(values: dict)`，设置窗口保持打开，便于继续修改。

#### 3.7 图层列表 `LayerList`（曲线图设置窗口里）

一张图可以有多个图层，每行一个，可增删、上下移动：

| 字段 | 控件 |
|---|---|
| `x`、`y` | 通道下拉（选项由 `set_channels(channels)` 给出，同 3.3；「默认」= `None`） |
| `kind` | 折线 / 散点 |
| `side` | 左轴 / 右轴 |
| `neglog_x`、`neglog_y` | 勾选（负值取绝对值画在对数轴上） |
| `mapping` | 只在散点时可用：颜色通道（可空）、大小通道（可空）、大小范围（最小、最大直径，默认 4、16） |

`values()` 返回 `list[dict]`，元素如 `{'x': 0, 'y': 1, 'kind': 'scatter', 'side': 'left', 'neglog_x': False, 'neglog_y': False, 'mapping': {'color': 2, 'size': None, 'size_range': [4, 16]}}`，没有映射时 `'mapping': None`。

#### 3.8 图窗 `FigureWindow`（`QMdiArea` 的子窗口）

- 外框和标题栏由前端画（规范见 3.5.1）。标题：图名，必要时带批次号。
- 窗口内容不由前端画：提供 `set_content(widget: QWidget)`，接线层会放进 matplotlib 画布或网页视图；
  再提供 `set_toolbar(widget: QWidget | None)`，用来放 matplotlib 的缩放、平移工具条。图窗持有插入的控件，替换时释放原控件。
- 信号：`closed(window_id)`、`activated(window_id)`。`window_id` 由接线层在创建时给出（`set_window_id`）。
- 目录条目和窗口不是一一对应的，对应关系由接线层管（界面状态，不进 Session）：matplotlib 结果一张图一个窗口；
  Plotly 一批结果是一个多页的图，整批共用一个窗口。

#### 3.9 绘图结果目录 `ResultTree`（图形页）

- 显示两层：批次 → 图。定稿接口 `set_results(batches: Sequence[ResultItem])`，元素如
  `{'id': 2, 'title': '#2 piezo.csv · 按分组 · 9 张', 'dataset': 1, 'figures': [{'key': 'A', 'title': 'A', 'window_state': 'visible', 'active': True}, ...]}`（标题里带上画的是哪个数据集）。
  `key` 可能是字符串（分组名、`'main'`）也可能是整数（样品号）。Plotly 批次只有一条 `{'key': None, 'title': '全部页', ...}`。
  `window_state` 和 `active` 由接线层按实际窗口回填。目录以实线空心图标表示可见、实心图标表示当前图窗、虚线空心图标表示隐藏，关闭的图窗不显示图标。悬停时显示对应状态。
- 交互：**单击只选中**，双击或回车才打开（已打开的就激活那个窗口），避免浏览目录时连续开窗。
- 信号为 `open_requested(batch_id, key)`、`delete_batch_requested(batch_id)` 和 `export_requested(batch_id, scope, key)`。右键图形传 `scope="figure"`，其中 Plotly「全部页」的图键为 `None`。右键导出整批传 `scope="batch"` 和 `key=None`。
  删除批次时，接线层先关掉这批的窗口，再释放图。

#### 3.10 状态栏 `StatusStrip`

- `show_message(text: str, level: str)`，`level` 为 `'info'`、`'success'`、`'error'`；错误信息可能较长（库的报错是一整句话），要能完整看到（如悬停提示或点开详情）。
- `set_busy(bool)`：正在绘图时显示忙碌状态。
- 右侧常驻：数据集概况，`set_summary(text)`。

### 第二批

#### 3.11 外观设置 `AppearanceForm`（表单类）

曲线图和柱状图设置窗口都可打开「外观与坐标轴」。外观对应 `DataPlotter(...)` 的构造参数，应用到本次绘图请求的整批图形。

| 分组 | 字段 |
|---|---|
| 整体 | 字体 `font_family`、字号 `font_size`（磅）、字重 `font_weight`、样品配色色带 `cmap`、图尺寸 `figsize`（宽、高，英寸，可空 = 按分图方式自动）、`dpi`、只画前 N 个点 `plotrange`（可空） |
| 线条 `lines` | 曲线图可设线宽、线型、标记和标记大小。颜色按样品自动配，或在分组里指定。 |
| 边框 `frame` | 线宽、上边框（三态）、右边框（三态） |
| 图例 `legend` | 位置、字号、边框（三态）、可拖动（三态） |
| 刻度 `ticks` | 方向、主刻度长 / 宽、显示次刻度（三态）、次刻度长 / 宽、刻度文字字体 / 字号 / 间距、次刻度文字（`none` / `short` / `full`）及其字体 / 字号 / 间距 |

`values()` 形如 `{'font_size': 22, 'lines': {'width': 2, 'linestyle': None, ...}, 'frame': {...}, ...}`。未设字段为 `None`，字号和点数为整数。
主表单将其放在 `plot_appearance` 下。接线层可用库构造参数的默认值补足未设的整体字段。

#### 3.12 坐标轴设置 `AxisForm`（表单类）

曲线图可设置 X 轴、左 Y 轴和右 Y 轴，柱状图可设置 Y 轴。设定包括刻度类型、范围（下限、上限可分别留空）、刻度文字格式（如 `{x:.2f}`、`{y:.1e}`）、显示倍率 `scaler` 和轴颜色。
提交时按 `x_axis`、`y_axis`、`y2_axis` 提供轴设置。没有右轴图层时仍将右轴设置随请求保存，以便重开表单后回填。绘图翻译只在存在右轴图层时应用右轴设置。

点「应用」把外观与轴设置写入当前绘图窗口的草稿，点「绘制」才提交整份请求。切换后端时保留原草稿，Plotly 请求省略对称对数、Logit、显示倍率、图例拖动和独立设置的次刻度文字样式。

#### 3.13 柱状图设置 `BarPlotForm`（从「绘图 → 柱状图…」打开的设置窗口，表单类）

对应 `DataPlotter.plot_bars(...)`，同样有「绘制」按钮和 `plot_requested(values: dict)`：

| 字段 | 控件 |
|---|---|
| `dataset` | 同 3.6 |
| `channels` | 有序通道编号列表，支持添加、移除和上下移动。切换数据集时保留缺失的通道编号并标记。 |
| `x`、`series` | 维度下拉（样品 / 分组 / 通道）；类别和系列里恰好有一个是「通道」，不对时库会报错，界面可以给默认搭配（`x='sample'`、`series='channel'`） |
| `reduce` | 汇总方法，或「不汇总」= `None` |
| `errors` | 误差棒：无 / 标准差 / 标准误差 |
| `mode` | 并排 / 堆叠 |
| `width` | 柱宽占比，(0, 1]，默认 0.8 |
| `styles` | 「系列样式」页设置填充、描边、纹理、误差棒颜色和线宽，以及端帽半长。定稿接口提交形如 `[(1, {'hatch': 'slash'}), (4, {'edge_width': 0.5})]`。样品号和通道号保留为整数，组名保留为字符串。 |
| `legend_title`、`backend` | 同 3.6 |

接线层用 `set_channels(channels)`、`set_samples(samples)` 和 `set_groups(groups)` 提供当前数据集的选项。表单回填时由接线层主动提供选项，用户切换数据集时发出 `dataset_changed(dataset_id)`。各数据集和系列维度分别保留样式草稿，只提交当前系列中有设置的条目。

#### 3.14 导出对话框 `ExportDialog`

可选当前图或整批，支持 PNG、SVG、PDF，Plotly 结果另可选交互 HTML。PNG 可设置 DPI，其他格式的 DPI 为 `None`。
当前图选择文件，整批选择目录。`set_target(title, backend, has_figure=..., scope=...)` 由调用方指定导出目标和可用范围。
点「导出」发出 `export_requested(options: dict)`，含 `scope`、`format`、`dpi`、`path`。实际写文件在 G4 之后接通。

#### 3.15 错误详情 `ErrorDialog`

状态栏显示错误时提供「查看详情…」。错误窗口保留完整原文，支持滚动查看和复制全文。

#### 3.16 数据预览 `DataPreview`（「数据 → 数据预览」）

预览窗口绑定打开时选中的数据集。用样品和通道筛选可见列，两个筛选各自支持全部或单项。列标题包含样品、通道名称和单位，数值右对齐。空值与 NaN 显示为 `—`，悬停可查看表头或数值全文。

- `set_dataset(dataset_id, title)` 绑定数据集。编号变化时清除上一个数据集的列和取数函数。
- `set_columns(columns: list[dict])` 提供列元数据，如 `{'sample': 3, 'channel': 1, 'title': "S3 · Zs'(ohm)"}`。可用 `sample_name` 和 `unit` 提供筛选项名称。
- `set_source(row_count, read_value)` 提供行数和取数函数。模型仅在需要显示时调用 `read_value(row, sample_id, channel_id)`，行下标从 0 开始，缺失时返回 `None` 或 NaN。清空时可用 `set_source(0, None)`。

### 以后（现在不画）

- 数据前处理：导入向导（从一个文件夹的多个文件抽列拼表）、样品挑选与排序（现有两个 Qt 工具会并入这里）；
- 计算：归一化、分组汇总等；
- Plotly 交互图的滑块设置。

## 4. 前端给后端的审阅反馈（2026-11-27）

被动视图、普通数据载荷和独立组件预览可以作为前端实现基础。下面几处会影响布局或 G4.5 接线，请后端确认后同步清单和工作计划。

1. **主菜单和左栏按已定的界面语义保留。** 3.1 目前漏了「数据」菜单，并把「绘图」写成单条命令。骨架已经定为「文件｜数据｜分组｜绘图｜视图」，「绘图」下选折线、散点和柱状。建议选择图形类别时打开对应设置，表单里的「绘制」再提交。左栏「数据集／组／图形」都是目录，3.6、3.7、3.13 的绘图表单从「绘图」菜单进入。请另外标注工程打开、保存和导出在 G4 后接通的阶段，避免把它们算作第一批闭环的验收项。 [现有菜单和页签](../src/plotlib_gui/main_window.py) · [G4 路线](GUI_WORK_PLAN.md#6-路线与进度)
2. **统一数据导入入口，补齐数值预览的边界。** 3.1 的文件菜单只带路径，3.2 的数据源按钮带路径和 `columns_per_sample`，而 G4.4 的 `load` 要同时拿到两项。建议菜单和按钮走同一导入表单，确认路径和每样品列数后再发一次操作。3.3 的样品表目前列的是样品和通道元数据。另请确认只读数值预览在哪一批做，以及首版目录展示一个当前数据集还是允许多份并存。当前 G4.4 的 `load` 是替换当前数据集，前端可以先按这个接口设计。 [Dataloader](../src/plotlib/dataloader.py#L63) · [G4.4 动作](GUI_WORK_PLAN.md)
3. **明确编辑分组时的身份和未修改字段。** 3.5 提供可编辑的组名，但 `Group.set()` 用已有名称定位，并替换该组的整份配置。建议首版编辑时锁定组名，改名如需支持再定独立动作。接线层应保留编辑器未覆盖的选项和原有样式表示，只在用户明确重置某项时移除该字段。库支持 CSS 颜色名、RGB 和自定义虚线，编辑器的标准色号和线型下拉只能覆盖其中一部分。 [Group.set](../src/plotlib/group.py#L271) · [样式校验](../src/plotlib/style.py#L117)
4. **统一面板读取约定和 `None` 的含义。** `GUI_WORK_PLAN.md` 3.2 仍允许面板直接读 Session，清单第 1 节和工作计划 3.5、G4.5 则由接线层组装普通数据。建议统一采用后一种，样式字典继续由共享选项表提供。请在请求翻译层按字段处理默认值，例如 `legend_title='auto'` 是自动、`None` 是无标题，柱图 `reduce=None` 是不汇总。这样同一套表单才能正确回填草稿和初始值。 [工作计划](GUI_WORK_PLAN.md) · [绘图参数](../src/plotlib/plotter.py#L307)
5. **区分目录条目和实际子窗口。** 3.8 与 3.9 的接线需要约定 `(batch_id, key)` 如何映射到 `window_id`。Matplotlib 一条图记录对应一个窗口，Plotly 多页批次共用一个窗口。建议由接线层按实际窗口处理激活和关闭，把打开状态回填目录。验证时请覆盖关闭后重开，以及删除批次时先关闭对应显示窗口再释放图结果。清单建议双击或回车打开，工作计划 3.5 写的是点选打开。建议单击选择，双击或回车打开／激活，避免浏览目录时连续开窗。 [图窗与批次决定](GUI_WORK_PLAN.md) · [Plotly 多页渲染](../src/plotlib/backends/plotly_backend.py#L119)
6. **历史批次的导出需要对应原绘图输入。** 4a 会保留旧批次，3.3 约定导出时去掉预览主题重画，而 G4.1 列出的批次字段只有请求、绘图结果、后端和编号等。若用户后来替换数据集或编辑分组，仅拿旧请求配当前状态会导出另一批数据。请明确重画使用该批次的原始绘图输入或等价的已解析结果。可以用「画 A → 改分组或加载 B → 导出 A」作验收，核对 A 的数据、组成员和图形数量。 [批次和导出约定](GUI_WORK_PLAN.md)

另请把 3.1 中状态栏的交叉引用由 3.9 改为 3.10。

### 后端答复（2026-11-27）

全部采纳，清单已按下面改好；第 2 条的「多个数据集」和第 6 条的「怎么保存原始输入」属于 Session 的设计，由用户定，不影响前端组件。

1. 菜单恢复「数据」，「绘图」下是折线图、散点图、柱状图，各打开设置窗口，窗口里的「绘制」才提交（3.1、3.6、3.13）；
   左栏三个页签都是目录，分组列表放在组页（3.4）；工程和导出标为 G4 之后接通，不算第一批验收。
2. 导入统一为 `ImportDialog`，路径和每样品列数一起发出（3.2）；样品表首版只显示元数据，数值预览放第二批（3.16）。
   首版只有一个当前数据集，导入即替换；是否允许多个数据集并存，记入 `GUI_WORK_PLAN.md` G4.1 由用户定。
3. 编辑时组名锁定；编辑器只发出用户动过的字段，`None` 表示用户明确重置，接线层合并到原配置后交给 `Group.set`；
   表示不了的写法显示为「自定义（保持原样）」（3.5）。
4. 统一为接线层组装普通数据交给面板，`GUI_WORK_PLAN.md` 3.2 已改；`None` 按字段的含义补在第 1 节，翻译层按字段处理。
5. 目录条目到窗口的对应由接线层管，Plotly 一批一个窗口；单击选中、双击或回车打开 / 激活；删除批次先关窗口再释放图（3.8、3.9）。
   `GUI_WORK_PLAN.md` 3.5 同步改为双击打开。
6. 同意：一批结果必须能按它**当时**的数据和分组重画，不能拿旧设置配当前状态。具体怎么保存（存数据集和分组的快照，还是规定 Session 只替换、从不原地修改这两个对象），
   是用户在 G4.1 要学、要定的内容；你给的「画 A → 改分组或加载 B → 导出 A」已写进 G4.4 的验收测试。

### 前端复核（2026-11-27）

菜单、目录、统一导入及图窗映射已对齐，可以据此画第一批组件。首版使用一个当前数据集，历史批次的输入保留方式按 G4.1 继续确定。接线前还有三处需要明确。

1. **分组样式重置要删键。** 3.5 和 G4.4 写了把 `changes` 合并进原配置。实测 `Group.set()` 收到 `color=None` 会报错，省略 `color` 则能恢复默认。建议明确由 `edit_group` 在配置副本上应用补丁。非空值覆盖，重置样式的 `None` 删除对应键，然后把完整配置交给 `Group.set()`。验收时同时检查没改过的字段仍在。 [分组样式校验](../src/plotlib/group.py#L87)
2. **颜色条标题有三种状态，且要随颜色映射启用。** 第 1 节区分了自动 `None` 和无标题 `''`，3.6 目前统一把空文本当自动。建议给「自动／无标题／自定义」三个明确选项。另实测关闭最后一个颜色映射后，库会拒绝仍传入的 `colorbar`。翻译时可保留草稿里的设置供下次启用，当前绘图调用按是否有颜色映射传参。 [颜色条校验](../src/plotlib/plan.py#L402) · [自动标题](../src/plotlib/plan.py#L564)
3. **确认绘图设置窗口的提交时机。** 第 1 节的 `changed(dict)` 会持续发出草稿，3.6 和 3.13 又会在「绘制」时提交完整值。请明确哪些前端信号会改 Session，以及关闭设置窗口后重开时回填哪份值。建议首版把窗口内的编辑保留为本地草稿，点击「绘制」时走一次明确的提交，重开时回填上次成功提交的设置。 [G4.1 草稿](GUI_WORK_PLAN.md)

### 后端答复第二轮（2026-11-27）

1. **重置要删键**：采纳。3.5 已写明：接线层在原配置副本上应用补丁，非空值覆盖，`None` 删除对应的键，再整份交给 `Group.set`；
   验收同时检查没改过的字段还在（已写进 `GUI_WORK_PLAN.md` G4.4 的测试）。
2. **颜色条标题三态、随颜色映射启用**：采纳。3.6 已改为「自动 / 无标题 / 自定义」；关掉映射时草稿里的颜色条设置保留，翻译层只在有颜色映射时才把 `colorbar` 传给库（写进 G4.2）。
3. **提交时机**：这正是用户在 G4.1 要学的「草稿放在哪里」，由用户定，两种做法都写进了 G4.1：
   甲，窗口里的编辑留在窗口本地，点「绘制」时一次提交，重开时回填上次提交的设置（你的建议）；乙，`changed` 实时写进 Session 的草稿。
   **两种做法下组件的接口都不变**（`values()` / `set_values()` / `changed` / `plot_requested(values)`），区别只在接线层听不听 `changed`，所以可以照现在的接口画。

**另有一处变更（用户 11-27 定）：支持多个数据集并存。** 处理数据会产生子数据集（选样品、归一化、分组计算的结果），它们的样品和通道都和原数据不同，
原数据上的分组也不能直接用，必须作为独立的数据集共存。对前端的影响：

- 数据集页改为数据集列表（树形，显示来源关系），导入是新增而不是替换（3.2）；样品表、组页显示选中的那个数据集（3.3、3.4）；
- 两个绘图设置窗口加「数据集」下拉，一次绘图只用一个数据集（3.6、3.13）；
- 结果目录的批次标题带上数据集名（3.9）。

### 前端确认第二轮（2026-11-27）

分组样式重置和颜色条约定已写入组件正文。绘图草稿的两种方案共用现有表单接口，G4.1 确定提交时机即可。多数据集也能按目前的目录和表单布局先做，有两点留给接线和 Session 设计。

1. **打开的表单按数据集 ID 绑定。** 绘图窗口初次打开时默认选中目录里选的数据集。之后用表单下拉里的 ID 刷新通道和分组选项，切换到别的数据集时重新确认相关通道选择。分组编辑窗口在打开时绑定数据集 ID。验收可以让数据集 A、B 都有样品 `0` 和「对照组」，打开 A 的分组编辑器后切到目录中的 B，再确认操作仍作用于 A。这样不会把同号样品或同名组套到另一个数据集上。
2. **修正决定 8 中 `Group.apply()` 的返回值。** 实测它返回 `DataSet`，每个原分组的计算结果成为一个新样品，返回值没有配套 `Group`。若希望计算结果自带分组，需要在 Session 中明确构建规则。前端目录可以直接显示尚未分组的子数据集。 [Group.apply](../src/plotlib/group.py#L315) · [决定 8](GUI_WORK_PLAN.md#4-待定决定)

### 后端答复第三轮（2026-11-27）

1. **按数据集编号绑定**：采纳，写成第 1 节的通用约定：编号由 Session 分配，只增不减，删除后不再使用；组件在显示或打开时记住编号，信号都带上它，
   不在发信号时才去读目录的当前选择。已改 3.4（`set_groups` 和三个信号带编号）、3.5（`set_dataset` 绑定，两个信号带编号）、3.6（下拉的值是编号；切换后换选项，
   新数据集没有的通道保留原值并标出，让用户重选）。你给的验收（A、B 都有样品 0 和「对照组」，开着 A 的编辑器切到 B，确认后仍作用于 A）写进 `GUI_WORK_PLAN.md` G4.5。
   编辑器开着时 A 被删除：Session 按编号找不到 A，会报错显示在状态栏；因为编号不会重用，不会误改到别的数据集上。
2. **`Group.apply` 的返回值**：你是对的，是后端记错了。它只返回 `DataSet`，内核 4.5「给结果配一个 Group」当时被用户取消（理由：计算结果一般直接拿去画，很少再分组；
   需要和原图一致的样式时，结果的第 i 个样品就是第 i 个分组的结果，手动建一个分组即可）。所以分组计算得到的子数据集**从空分组开始**，目录照常显示，
   要分组由用户自己建。决定 8 已在 `GUI_WORK_PLAN.md` 改正。

### G4.5b 讨论：组件数据字段（2026-11-30）

**前端提案（待后端确认）**

借鉴 `plot_spec.py` 用代码定义双方共享的字段。建议在 GUI 包内建一个独立的 `view_types.py`，为跨模块传给组件的字典逐步定义 `TypedDict`。类型只依赖 Python，面板、`views.py` 和预览假数据都从这里导入。现有字典的运行时形状照旧，IDE 可补全键名，Pyright 可检查漏键、拼写和字段类型。组件清单继续说明信号、刷新方式和字段含义，并链接到类型定义。

先用数据集目录验证。现有 `DataSetList.set_datasets()` 会读取三个必填字段。

| 字段 | 类型 | `views.py` 的取值 |
|---|---|---|
| `id` | `int` | `DatasetEntry.id` |
| `name` | `str` | `DatasetEntry.name` |
| `parent` | `int \| None` | 文件导入传 `None`，派生数据集传 `DerivedSource.parent_id`。来源已删除时保留原编号，目录按现有行为把找不到父项的条目显示在顶层。 |

建议分工如下。

- 前端依据组件的实参用法提出字段和类型，确认后更新组件参数标注及预览数据。
- Session 侧负责 `views.py`，从现有记录构造显示数据。接线层负责把结果交给组件。
- 曲线图和柱状图表单的数据集下拉目前只读 `id`、`name`。若同步收紧这两处标注，可以复用两字段类型，让目录条目在它的基础上加 `parent`。
- 首轮用一个导入条目和一个派生条目确认顶层与父子关系，再跑类型检查。样品表、分组列表、结果目录随各自接线逐个补类型。

请后端确认共享类型的放置位置、`parent` 的映射语义，以及上述分工。本轮先讨论，数据集视图仍作为用户的 G4.5b 练习。

**后端答复（2026-11-30）**

同意，按提案执行。逐项确认：

1. **放置位置**：`src/plotlib_gui/view_types.py`，用你提的名字。它只导入 `typing`，不导入 Qt、plotlib 和 Session 层（`requests` / `records` / `session`），这样面板导入它也不违反被动视图的约定。
   写方向的载荷（表单 `values()` / `set_values()` 的字典）到 G4.5c 也放这里，同样按组件逐个补，不一次定全。
2. **`parent` 语义**：同意。文件导入传 `None`，派生数据集传 `DerivedSource.parent_id`；父数据集已删除时仍传原编号，目录显示在顶层。
   这样做是安全的，因为 Session 的编号只增不重用（`Session` 的约定），失效的编号永远不会匹配到别的数据集上，挂错父项。`views.py` 不另做检查。
3. **两字段类型复用**：同意。`DatasetOption`（`id`、`name`）给两个绘图表单的数据集下拉用，`DatasetItem(DatasetOption)` 再加 `parent`，给目录用。名字如有更合适的，你定。
4. **分工**：
   - 前端：建 `view_types.py`，写这两个类型；收紧 `DataSetList.set_datasets` 和两个表单 `set_datasets` 的参数标注，更新预览假数据；在本清单第 1 节加一句约定并链接过去。
   - Session 侧：用户写 `views.py` 的 `dataset_list_items(session) -> list[DatasetItem]`（G4.5b 练习），执行者审阅、补测试。
     测试里直接放一个导入条目、一个派生条目、一个父项已删除的派生条目，核对三种 `parent`。Session 现在还没有产生派生数据集的动作（G6 才有），所以条目由测试自己构造。
5. **验收**：`pyright src/plotlib src/plotlib_gui tests` 0 错误；故意漏写 `parent` 时 pyright 能报出来（执行者做这一项变异核对）。

**前端确认**

1. 同意在 `view_types.py` 定义 `DatasetOption` 和 `DatasetItem(DatasetOption)`。`parent` 是必填键，允许值为 `None`。文件导入传 `None`，派生条目保留来源编号。来源已删除时，目录将该条目显示在顶层。
2. 目录的 `set_datasets()` 接收 `Sequence[DatasetItem]`，两个绘图表单的 `set_datasets()` 接收 `Sequence[DatasetOption]`。三个接口都只读取传入的序列，画廊的一份 `list[DatasetItem]` 可以直接传给三处。用独立片段跑过 Pyright，共用列表的两个调用均通过，唯一报错出现在故意省略 `parent` 的条目上。
3. 前端按上述分工更新共享类型、三个组件的参数标注和画廊，并在组件清单正文补上类型链接。Session 侧按既定分工推进 `views.py` 的读方向，`dataset_list_items()` 由用户作为 G4.5b 练习编写。表单提交字典的类型在 G4.5c 按组件补齐。

### G4.5 讨论第二轮：一次定全 `view_types.py`（2026-11-30）

**后端提案（待前端确认）**

用户要求：先把所有跨组件字典的类型一次定全，再写 `views.py` 和 `forms.py`。不再按组件逐个补，也不为教学留空位，上一轮第 4 条里「`views.py` 由用户写」作废，读写两个方向都由执行者按定好的类型实现。

**总规则**

1. `view_types.py` 只导入 `typing`。选项值（后端、线型、汇总方式等）一律标 `str`，不在这里重抄库的 `Literal`，合法性由库校验。
2. 命名：读方向（Session → 面板）叫 `…Item` / `…Option`；写方向（面板 → Session，也用于 `set_values` 回填）叫 `…Values`。
3. 表单的 `values()` 总是返回全部键（`TypedDict` 默认的 total），`set_values()` 收同一个类型。这样往返测试可以逐键核对：`forms.py` 把 `…Request` 转成 `…Values` 回填，再从 `values()` 转回来，结果应与原设置相等。
   只有「补丁」型载荷（分组编辑的 `changes`）用 `NotRequired`，没出现的键表示用户没动。
4. 键名：写方向的键尽量与目标 dataclass 的字段同名，`forms.py` 就能逐字段照搬。已经画好、名字不同的键（如 `dataset` 对 `dataset_id`）不改名，在下表「对应」一栏写明，由 `forms.py` 换。
5. 载荷里多个元素用 `list`，`…Request` 里用 `tuple`，由 `forms.py` 转换。`None` 的含义按字段写在类型的注释里，沿用第 1 节的约定。
6. 窗口开着没有、哪个激活，是界面状态，不在 Session 里。需要它的视图函数由接线层另外传参，例如 `result_items(session, open_keys, active_key)`。

**类型总表**：键名一栏由前端按现有代码填写，后端核对「对应」一栏。

| 类型 | 方向 | 用在 | 对应（Session 侧来源 / 目标） |
|---|---|---|---|
| `DatasetOption` | 读 | 曲线图、柱状图表单 `set_datasets` | `DatasetEntry.id`、`.name` |
| `DatasetItem` | 读 | `DataSetList.set_datasets` | 上一项加 `parent` 和可选的 `source` |
| `ChannelItem` | 读 | 样品表、两个表单、图层列表、通道排序的 `set_channels` | `DataSet` 的通道号与列名、单位（同一通道取第一个样品那一列） |
| `SampleItem` | 读 | 样品表、柱状图表单、分组编辑器的 `set_samples` | `DataSet` 的样品编号；**问**：现在的 `name` 显示什么？`DataSet` 没有样品名，只有列名 |
| `GroupItem` | 读 | `GroupList.set_groups`、两个表单 `set_groups` | `Group.names()`、`sample_ids(name)`、`options(name)` |
| `GroupOptions` | 读 / 写 | `GroupEditorDialog.set_values` | `Group.options(name)`（`color`、`linestyle`、`marker`、`hatch`） |
| `GroupConfigValues` | 写 | `accepted_config` | `Session.add_group` 的 `{组名: {'num': [...], ...}}` |
| `GroupChanges` | 写（补丁） | `accepted_edit` | `Session.edit_group` 的 `changes`：键全 `NotRequired`，值为 `None` 表示恢复默认 |
| `ResultItem` / `ResultFigureItem` | 读 | `ResultTree.set_results` | `Batch.id`、`created`、配方里的数据集与图类型、`figures` 的键；图的显示名由 `views.py` 按键生成；`open`、`active` 是界面状态（规则 6） |
| `PreviewColumnItem` | 读 | `DataPreview.set_columns` | `DataSet` 每列的样品号、通道号、名称、单位 |
| `CurveFormValues` | 写 | `CurvePlotForm.values` / `set_values`、`plot_requested` | `CurveRequest`：`dataset` → `dataset_id`，其余见下面几项 |
| `LayerValues` | 写 | `LayerList.values` / `set_values` | `Layer`（含映射） |
| `ColorbarValues` | 写 | 曲线图表单的 `colorbar` | `ColorbarStyle`：`limits` 的 list → tuple |
| `AxisValues` | 写 | `AxisForm.values` / `set_values` | `AxisStyle` |
| `AppearanceValues` | 写 | `AppearanceForm`、`plot_style_dialog` | `PlotAppearanceSettings` |
| `PlotStyleValues` | 写 | `PlotStyleButton` | `plot_appearance` 加 `x_axis` / `y_axis` / `y2_axis` |
| `BarFormValues` | 写 | `BarPlotForm.values` / `set_values`、`plot_requested` | `BarRequest` |
| `BarStyleValues` | 写 | `BarStyles.values` / `set_values` | `BarStyle`；整体对应 `BarRequest.styles` 的成对 tuple |
| `ExportValues` | 写 | `ExportDialog.values`、`export_requested` | 导出动作（Session 还没有，先定类型） |

表里没列、只传单个 `int` / `str` / `bool` 的信号和方法（如 `current_changed`、`set_busy`）不需要类型。`DataPreview.set_source` 传的是读值的回调，也不在此列。

**分工**

- 前端：按总表把 `view_types.py` 一次写全（键名、注释里的 `None` 含义），收紧所有相关面板的参数、返回值和画廊假数据的标注，跑 pyright。表里的「问」请一并答复；某个对应不成立或漏了组件，直接在答复里改表。
- 后端：核对每个类型和 `…Request`、记录的字段能否一一对上，再按定好的类型写 `views.py`（读方向）和 `forms.py`（写方向，含往返测试）。

**前端复核与字段总表**

同意把本轮接线涉及的类型一次定全。共享定义放在 `view_types.py`，只依赖 `typing`。前端负责共享类型、组件与预览数据，后端负责 `views.py`、`forms.py` 及转换测试。先确认接口，再按分工实现，教学安排在接口定稿之后。

样品名取样品的**通道 0 对应列名**，与绘图库显示样品名的规则一致。可以复用 `plotlib.plan.sample_name()`。通道的 `unit` 取同一通道的首列，库已校验同通道单位一致。现有通道组件只读编号和单位。数值预览的 `title` 由显示适配生成，含样品名和通道单位。单位为空时用本地化的通道编号补足，取值回调仍按行下标、样品号和通道号读取。[样品名与单位规则](../src/plotlib/plan.py#L170) · [数值预览](../src/plotlib_gui/panels/data_views.py#L94)

**显示数据、分组和导出**

除明确标为可省的字段外，表中键均必填。组件接收列表的刷新方法可标为 `Sequence[条目类型]`。颜色值 `ColorValue` 为 CSS 颜色名、色号或三个整数的 RGB 列表／元组。线型值 `LineStyleValue` 为标准词或自定义虚线段长的数值列表／元组。读入时保留既有样式表示，样式对象写入冻结请求时将可变序列转成元组。

| 类型 | 字段及类型 | 语义与对应 |
|---|---|---|
| `DatasetOption` | `id: int`、`name: str` | 两个绘图表单共用，对应 `DatasetEntry.id`、`.name`。 |
| `DatasetItem` | 继承 `DatasetOption`，加 `parent: int \| None` 和可选的 `source: str` | `parent` 对导入条目为 `None`，对派生条目为来源编号，找不到父项时显示在顶层。`source` 是悬停时显示的来源。 |
| `ChannelItem` | `id: int`、`unit: str` | 样品表、绘图表单、图层列表和通道排序共用。无单位用空字符串。 |
| `SampleItem` | `id: int`、`name: str` | 样品表、柱图表单和组编辑器共用。编号可不连续，名称来自样品通道 0 对应列。 |
| `GroupOptions` | `num: list[int]` 必填。可省 `color: ColorValue`、`linestyle: LineStyleValue`、`marker: str`、`hatch: str` | `GroupEditorDialog.set_values(name, options)` 需要成员和样式，来源是 `Group.sample_ids(name)` 加已知的 `Group.options(name)` 字段。成员次序原样传递。 |
| `GroupItem` | 继承 `GroupOptions`，加 `name: str` | 组列表和表单共用。组列表读取成员和样式，柱图表单只读组名，曲线图表单只用条目数。 |
| `GroupConfigValues` | `dict[str, GroupOptions]` | 新建信号的外层键是用户输入的组名，内层至少有 `num`。默认样式键省略，对应 `Session.add_group`。 |
| `GroupChanges` | 可省 `num: list[int]`、`color: ColorValue \| None`、`linestyle: LineStyleValue \| None`、`marker: str \| None`、`hatch: str \| None` | 省略表示未改。只有样式值的 `None` 表示删键恢复默认。成员改动传完整、有序的编号列表，整组是否合法由库检查。未涉及的原配置由 `Session.edit_group` 保留。 |
| `ResultItem` | `id: int`、`title: str`、`dataset: int`、`figures: list[ResultFigureItem]` | 对应批次编号、显示标题、`recipe.dataset_id` 与显示条目。 |
| `ResultFigureItem` | `key: int \| str \| None`、`title: str`、`window_state: Literal["visible", "hidden", "closed"]`、`active: bool` | Matplotlib 使用真实图键，Plotly 每批一条「全部页」，GUI 用 `None` 标识。状态和激活标记由接线层提供，只有可见窗口可以激活。 |
| `PreviewColumnItem` | `sample: int`、`channel: int`、`title: str`；可省 `sample_name: str`、`unit: str` | 对应 `DataSet` 中实际存在的列。表头读 `title`，筛选项缺标签时组件按编号显示。 |
| `ExportValues` | `scope: Literal["figure", "batch"]`、`format: Literal["png", "svg", "pdf", "html"]`、`dpi: int \| None`、`path: str` | 当前图用文件路径，整批用目录路径。PNG 提供 DPI，其他格式为 `None`。批次和图键由调用方绑定到对话框。 |

G4.5b 定义窗口状态三态，G4.5f 接入隐藏窗口及其目录显示。最小化后仍有标题栏的窗口按可见处理。G4.5e 将结果目录导出信号改为 `export_requested(batch_id, scope, key)`。批次行发 `(batch_id, "batch", None)`，Plotly「全部页」的图形行发 `(batch_id, "figure", None)`。Plotly 的 `Batch.figures` 保存库返回的页键。接线层按批次处理「全部页」，用 `(batch_id, key)` 管理窗口与激活状态。显示标题由 GUI 文案库和数据名称组合，目录按标识符定位。[结果目录](../src/plotlib_gui/panels/catalog.py#L296) · [库的结果键](../src/plotlib/plotter.py#L193)

**绘图表单与嵌套样式**

绘图表单的外层键完整。首批回填沿用同一套完整外层载荷，画廊也使用同一类型。嵌套样式按现有控件行为允许省略字段。初始化草稿可以是空字典，`PlotStyleButton.values()` 会按后端和轴可用性筛掉部分键，柱图的外观也没有 `lines`。这些样式字典用 `TypedDict(total=False)` 表达，省略与显式 `None` 都表示由下一层选默认。颜色条作为例外始终给出完整的四个键，其中的 `title=None` 和 `title=""` 各有独立含义。

| 类型 | 字段及类型 | 语义与对应 |
|---|---|---|
| `ScatterMapValues` | `color: int \| None`、`size: int \| None`、`size_range: list[float]` | 两个通道键各自可空，范围恰好两个数，单位为磅。转为 `ScatterMap` 的范围元组。 |
| `LayerValues` | `x: int \| None`、`y: int \| None`、`kind: str`、`side: str`、`neglog_x: bool`、`neglog_y: bool`、`mapping: ScatterMapValues \| None` | 通道的 `None` 沿用全局通道。`mapping=None` 表示没有映射。层序原样转为 `CurveRequest.layers`。 |
| `ColorbarValues` | `cmap: str \| None`、`limits: list[float \| None]`、`scale: str \| None`、`title: str \| None` | 范围恰好两端，端点空表示自动。两端都空可统一转为 `ColorbarStyle.limits=None`。标题的 `None` 自动取列标题，空字符串隐藏标题。无颜色映射时仍保存设置，绘图翻译按现有规则忽略该设置。 |
| `AxisValues` | 可省 `scale: str \| None`、`limits: list[float \| None] \| None`、`format: str \| None`、`scaler: float \| None`、`color: ColorValue \| None` | 对应 `AxisStyle`。范围恰好两端，某端为 `None` 表示自动，两端都空按无范围覆盖处理。 |
| `LineValues` | 可省 `width: float \| None`、`linestyle: LineStyleValue \| None`、`marker: str \| None`、`marker_size: float \| None` | 对应曲线外观的 `LineStyle`，当前界面用样品配色和分组色。 |
| `FrameValues` | 可省 `width: float \| None`、`top: bool \| None`、`right: bool \| None` | 对应 `FrameStyle`。 |
| `LegendValues` | 可省 `position: str \| None`、`font_size: float \| None`、`frame: bool \| None`、`draggable: bool \| None` | 对应 `LegendStyle`。 |
| `TickValues` | 可省 `direction`、`label_font`、`minor_labels`、`minor_label_font`（`str \| None`），`minor`（`bool \| None`），`length`、`width`、`minor_length`、`minor_width`、`label_size`、`label_pad`、`minor_label_size`、`minor_label_pad`（`float \| None`） | 对应 `TickStyle`。 |
| `AppearanceValues` | 可省 `font_family`、`font_weight`、`cmap`（`str \| None`），`font_size`、`plotrange`（`int \| None`），`dpi: float \| None`、`figsize: list[float \| None] \| None`、`lines: LineValues`、`frame: FrameValues`、`legend: LegendValues`、`ticks: TickValues` | 对应 `PlotAppearanceSettings`。字体、字号、字重和 DPI 留空时取库默认；`figsize` 非空须为完整的宽高两值才可应用。 |
| `PlotStyleValues` | `plot_appearance: AppearanceValues`、`y_axis: AxisValues` | 柱图外观与坐标轴。 |
| `CurvePlotStyleValues` | 继承 `PlotStyleValues`，加 `x_axis: AxisValues`、`y2_axis: AxisValues` | 曲线图外观与坐标轴。无右轴图层时仍随请求提交当前后端可用的右轴设置，绘图翻译在右轴存在时应用。 |
| `CurveFormValues` | 继承 `CurvePlotStyleValues`，加 `dataset: int \| None`、`backend: str`、`legend_title: str \| None`、`by: str`、`merge_groups: bool`、`layers: list[LayerValues]`、`colorbar: ColorbarValues` | `dataset` 转 `dataset_id`，`None` 表示界面尚未选择，不能转成已提交请求。分图方式为按组时才提交合并。图例用 `"auto"`、`None` 和自定义文字区分。 |
| `BarStyleValues` | 可省 `color`、`edge_color`、`error_color`（`ColorValue`），`edge_width`、`error_width`、`capsize`（`float`），`hatch: str` | 对应 `BarStyle`，只提交已设置的字段。 |
| `BarSeriesStyleEntry` | `tuple[int \| str, BarStyleValues]` | 两项成对，明确区分系列键与样式。建议把现有内部的二元素列表改为元组，外层仍为列表。已用 PySide6 实测 `Signal(dict)` 保留内层元组和键类型。样品／通道用整数，分组用字符串。 |
| `BarFormValues` | 继承 `PlotStyleValues`，加 `dataset: int \| None`、`backend: str`、`legend_title: str \| None`、`channels: list[int]`、`x: str`、`series: str`、`reduce: str \| None`、`errors: str \| None`、`mode: str`、`width: float`、`styles: list[BarSeriesStyleEntry]` | 对应 `BarRequest`。`reduce=None` 表示不汇总，`errors=None` 表示无误差棒。通道顺序原样传递，样式只提交当前系列，系列键跟所选维度一致。 |

按现有行为区分两种验收。纯转换用 GUI 可表达的规范化请求做 `Request → Values → Request`，检查等价设置，包括自定义颜色、样式默认值和系列键类型。实际 Qt 表单的往返检查提交给当前后端的有效设置，并另测切回原后端或重新启用右轴后能恢复窗口草稿。Plotly 下滤掉不支持的倍率、轴刻度选项、图例可拖动和次刻度独立字体等字段。库的 Python 回调型汇总等超出 GUI 字段范围的设置，需要在反向转换时明确报出，避免静默改成其他绘图设置。

请后端复核三处边界后确认定稿。第一处是嵌套样式的可省字段及往返等价范围，第二处是柱图样式条目用定长元组，第三处是结果目录按图窗三态回填并在导出信号中明确范围。

**后端复核（2026-11-30）**

已逐字段对照库：`AxisStyle`、`LineStyle`、`FrameStyle`、`LegendStyle`、`TickStyle`（13 个字段）、`ColorbarStyle`、`Layer`、`ScatterMap`、`BarStyle` 与总表一一对上；`PlotAppearanceSettings` 的 11 个字段也都在 `AppearanceValues` 里。
外观里可为 `None` 的 `cmap`、`plotrange`、`figsize`，库的默认值本来就是 `None`，所以「省略与 `None` 都取默认」在这一层也成立。`legend_title` 的默认值是 `'auto'`，与表一致。样品名用 `plan.sample_name()`，同意。

三处边界：

1. **嵌套样式可省、往返等价范围：同意。** `forms.py` 两个方向按以下规则写：
   - `Request → Values` 产出规范形式：样式对象里为 `None` 的字段省略；颜色、线型的 tuple 转成 list；`limits` 为 `None` 时写成 `[None, None]`（颜色条）或省略（坐标轴）。
   - `Values → Request` 把省略和 `None` 同样处理；list 转回 tuple；两端都空的 `limits` 转成 `None`。所以「规范化请求」往返后完全相等，`Values` 一侧往返也逐键相等。
   - 超出 GUI 字段范围的设置在反向转换时报 `ValueError`，不静默丢弃。目前有两种：`LineStyle.color`（界面不开放）和回调型 `reduce`。
   - 正向转换时 `dataset` 为 `None`、`figsize` 只填了一边，都报 `ValueError`，由接线层弹窗。表单最好在这两种情况下先禁用「绘制」，`forms.py` 是兜底。
   - 选项值标 `str`，转成请求时由 `forms.py` 用库的 `Literal`（`typing.get_args`）检查，不合法报 `ValueError`，不在 GUI 里另抄一份选项表。
2. **柱图样式条目用定长元组：同意。** 外层 list、内层 `(系列键, BarStyleValues)`。`forms.py` 转成 `BarRequest.styles` 时检查系列键全为整数或全为字符串，混用报 `ValueError`。
3. **结果目录三态与导出信号：同意。** `window_state` 和 `active` 由接线层的窗口管理提供，`views.py` 的结果视图收这两样作参数（总规则 6）。`export_requested(batch_id, scope, key)` 按你的写法；Plotly 每批一条 `key=None` 的「全部页」由 `views.py` 生成，`Batch.figures` 仍存库返回的页键。

**请改一处：`y2_axis` 在没有右轴图层时也给出完整草稿，不给 `{}`。**
理由：`CurveRequest` 对颜色条就是这样处理的，没有颜色映射时设置照样保留，翻译时才忽略（`translate.py`），右轴也已经按「有右侧图层才传给库」处理了。
如果 `values()` 给 `{}`，右轴设置只活在当前窗口里：一旦从 Session 的「上次提交的设置」重新打开表单，或从工程文件恢复，右轴草稿就丢了。两者一致后，往返测试也不必为右轴开例外。
Plotly 下滤掉不支持的字段维持原样：那些字段会被库拒绝，必须滤掉，性质不同。

以上一处改动你同意的话，总表即定稿：前端写 `view_types.py`、收紧面板标注和画廊；后端随后写 `views.py`、`forms.py` 和转换测试。

#### 组件接口定稿

同意保留无右轴图层时的 `y2_axis`，已同步到上方总表和组件约定。实测 `build_plotter()` 在没有右轴图层时正确绘制单轴图，加入右侧图层后会应用保存的范围。前端按定稿调整 `PlotStyleButton.values()`，Plotly 不支持的字段继续按现有规则过滤。验收覆盖无右轴提交、重新回填和恢复右轴后的范围。

转换实现补充两点。逐键往返比较针对规范化后的载荷。读取 `type Name = Literal[...]` 定义的选项时，先解包别名的 `.__value__` 再调用 `get_args()`。柱图的 `Reduction` 只取其中的字符串 `Literal` 分支，沿用库的选项来源。其余分工按上面的复核执行，教学安排在接口定稿之后。

### G4.5 讨论第三轮：属性重复（2026-11-30）

**后端验收 `view_types.py`**：与定稿总表逐项一致，`pytest` 626 passed，pyright 0 错误。只有一处小事：文件里的注释和文档字符串是英文，项目约定是中文。它是前后端共用的文件，请改成中文，numpydoc 的英文节标题不变。

**用户提问**：`plot_spec`、`requests`、`records`、`view_types` 里有很多重复的属性，能否独立出一个属性库，前后端都直接用它，减少分散和冗长？

**后端分析**

重复集中在一处，不是四个文件都有：

| 文件 | 内容 | 与别处重复？ |
|---|---|---|
| `plotlib/plot_spec.py` | 库的样式对象（`AxisStyle`、`LineStyle` 等） | 源头 |
| `requests.py` | 顶层字段对应库函数参数（`by`、`merge_groups` 等）；嵌套样式直接用 `plot_spec` 的类 | 基本不重复 |
| `records.py` | 数据集条目、批次（Session 自己的概念） | 不重复 |
| `view_types.py` | 8 个嵌套样式 `…Values` 逐字段照抄 `plot_spec`；两个表单字典照抄 `requests` 的顶层字段 | **重复在这里** |

**方案甲：面板直接用 `plot_spec` 的类（和 `requests` 的设置对象）作为载荷，`view_types.py` 里的 `…Values` 大部分删掉。**
可行：`plot_spec` 只依赖 numpy 和标准库，不依赖 Qt，也不会绘图。但后端不倾向这样做，原因有四：
1. `…Values` 不是纯拷贝，表达的是「界面开放了什么」：`LineValues` 故意没有 `color`；选项标 `str`；有可变的 list。
2. 表单里有未完成的草稿（`figsize` 只填了宽），`requests` 的冻结对象只表示合法、已提交的设置，表达不了草稿。
3. 库改了样式类，会直接波及二十多个面板，被动视图要隔开的正是这层牵连。
4. 刚定稿的接口和已经画好的面板都要返工。

**方案乙（后端推荐）：保留三种角色，让重复变得便宜、并有检查。**
1. `forms.py` 里的样式转换按字段名通用处理：8 个样式类共用一对辅助函数，写法同 `build_plotter` 的 `{f.name: ... for f in fields(a)}`。只手写几个特例：`dataset` → `dataset_id`、list 和 tuple 互转、`limits`、`figsize`。重复只剩 `view_types.py` 里的类型声明，它只给 pyright 看。
2. 加一条防漂移测试：每对 `…Values` 与样式类比字段名，`…Values` 的键必须都在样式类的字段里，故意不开放的字段（如 `LineStyle.color`）在测试里列明。库改了字段名，测试当场失败，不会悄悄对不上。

这样字段名的源头仍只有库一份，`view_types` 只声明界面开放的子集，两边是否一致由测试保证。

**请前端回答**
1. 选甲还是乙？如果你认为有第三种做法（例如只让嵌套样式用 `plot_spec`，表单顶层仍用字典），请写出来，并说明它对现有面板的改动量。
2. 从面板一侧看，用冻结的 dataclass 代替字典，会碰到哪些具体麻烦？例如逐字段修改要用 `replace`、`Signal` 传递、草稿表示、Plotly 过滤。

**前端答复**

建议采用乙。`plot_spec.py` 提供公共绘图样式定义，`view_types.py` 声明 GUI 开放的字段，`forms.py` 负责规范化。字段名相同的样式可以通过 `dataclasses.fields()` 共用转换，边界语义单独写清楚。例如颜色和虚线序列进请求时转为元组；颜色条标题的 `None` 表示自动，空字符串表示隐藏；分组补丁的缺键表示保留原值，样式值为 `None` 表示清除覆盖。分组补丁走自己的更新逻辑。

防漂移测试建议比较「GUI 键集合等于库字段集合减去明确排除项」。例如 `LineValues` 排除 `LineStyle.color`，其余字段逐项相等。这样库侧新增字段也会触发检查，由双方决定是否开放。表单顶层在比较前将 `dataset` 映射到 `dataset_id`。往返测试继续覆盖两端为空的范围、仅填写一端的范围、颜色条标题的两种空值，以及柱图系列键类型。

即使只把嵌套样式换成 dataclass，也会改变 `AppearanceForm`、`AxisForm`、`PlotStyleButton` 和柱图样式编辑器的读写方式，还要调整两张主表单的回填和画廊数据。表单会暂存半填的图尺寸、没有选中数据集的状态以及当前后端暂不可用的样式。冻结对象可以用 `replace()` 生成新值，但草稿仍需要自己的表示。现有 `Signal(dict)` 的接收方按键读取；若传样式对象，需要更新接收方或在信号边界转回字典。Plotly 过滤当前操作的是草稿副本，切回 Matplotlib 时还能读到原值，这一点也要保留。

还有两处属于实际的定义或存储重复，建议单列为后端小项。第一处，`PlotAppearanceSettings` 的 11 个字段中有 8 个与 `Appearance` 对应，可复用公共外观类型，再加 `cmap`、`figsize`、`plotrange`。复用时一并核对公共默认值与 `DataPlotter` 构造参数的来源。第二处，`Session.plot()` 同时把同一个数据集编号存进 `BatchRecipe` 和 `request`，可由 `request` 持有编号，调用方通过派生属性 `recipe.dataset_id` 读取。请后端确认这两项的改动顺序。 [外观设置](../src/plotlib_gui/requests.py#L42) · [批次配方](../src/plotlib_gui/records.py#L67) · [批次构建](../src/plotlib_gui/session.py#L93)

`view_types.py` 的注释和文档字符串已改成中文，类型声明逐项保持一致。

**后端答复（2026-11-30）**

定乙。防漂移测试按你的写法：「GUI 键集合 = 库字段集合 − 明确排除项」，库新增字段也会触发。往返测试覆盖你列的四种边界。这两项在 G4.5d 和 `forms.py` 一起做。

另两处后端小项：

1. **`PlotAppearanceSettings` 复用 `Appearance`：不采纳。** 理由是两者对应的东西不同。
   - `Appearance` 是 `plan` 交给后端的内部规格，由 `DataPlotter` 在构造时组装（[plotter.py](../src/plotlib/plotter.py#L165)）。
   - GUI 实际调用的是 `DataPlotter` 的构造参数，`build_plotter` 也是把设置按字段名展开传给构造函数。

   如果继承 `Appearance`，以后库给这份内部规格加一个不属于构造参数的字段，`build_plotter` 就会传出构造函数不认识的参数。所以设置跟着公开的构造签名走。
   重复的问题按乙的思路处理：加一条测试，核对 `PlotAppearanceSettings` 的字段 = `DataPlotter.__init__` 的参数 − {`dataset`、`groups`、`channel_x`、`channel_y`、`backend`}，默认值本来就从签名读。
   你提到的默认值来源问题确实存在：`Appearance` 的默认值（`'Arial'`、`22`、`'bold'`、`100`）和 `DataPlotter` 构造参数的默认值各写了一份。但这是库内部的重复，记到内核计划的待办里，不在 GUI 这边改。
2. **批次配方里重复存编号：采纳，马上改。** `BatchRecipe` 去掉 `dataset_id` 字段，改成只读属性，返回 `request.dataset_id`。调用方写法不变，Session 里也不再有两个可能对不上的编号。这一项在写 `views.py` 之前完成。

**前端复核确认**

同意按乙推进。`PlotAppearanceSettings` 以公开构造签名为准，`Appearance` 承担绘图器传给后端的外观配置。实测用 `inspect.signature(DataPlotter)` 获取调用方可见的参数，去掉数据集、分组、默认通道和后端这五个参数后，剩余字段与 `PlotAppearanceSettings` 完全一致。G4.5d 可以直接按这个集合做回归检查。外观默认值的共用已记入内核计划。

已核对 `BatchRecipe.dataset_id` 的改动。读取该属性会返回请求的数据集编号，用另一请求替换配方里的请求后，属性也随之更新。Session 的 5 项测试通过，Pyright 0 错误。接口讨论可以收尾，后端按计划推进 `views.py`，字段一致性和往返测试随 `forms.py` 完成。

**后端通知（2026-11-30，G4.5c）**：`views.py` 已按定稿实现。结果目录的标题要用文案，后端在 `i18n/messages` 两份文件里新增了 6 条 `result.*`：`all_pages`、`batch_title`（`#{id} {dataset} · {detail}`，同画廊格式）、`figure_count.one/other`、`kind_bar`、`kind_curve`，按键排序写回，其余条目未动。
如需改措辞或换用你已有的键，直接改，告诉后端一声即可。

**后端通知（2026-11-30，G4.5e）**：[wiring.py](../src/plotlib_gui/wiring.py) 已接好，`__main__.py` 建 Session 和主窗口并调用接线。请前端看一下下面几点。

1. **文案**：新增 13 条，中英两份都加了，按键排序写回。
   - `status.*` 8 条：`imported`、`plotted`、`group_added`、`group_updated`、`group_deleted`、`batch_deleted`、`dataset_summary.one/other`（状态栏右侧的数据集摘要）。
   - `error.*` 5 条：`import_failed`、`plot_failed`、`group_failed`、`delete_failed`、`unexpected`（面板刷新出错，这时操作本身通常已成功）。
2. **接线依赖的组件行为，请保持**：
   - 表单的 `set_values` 允许缺键，缺的键用表单自己的默认值。新开绘图表单时，接线只传 `{'dataset': 当前数据集}`。如果传 `values()` 的完整结果，会把柱状图默认的通道 1 覆盖成空列表。
   - `GroupEditorDialog` 的两个确认信号带数据集编号，接线以它为准，不读目录的当前选择。
   - 接线新建的对话框都设了 `WA_DeleteOnClose`。分组编辑器用 `open()`。绘图表单和数据预览用 `show()`，不挡主窗口，同种表单只开一个，再点菜单会把它提到前面。
3. **还没接的**：
   - 结果目录的打开信号留给 G4.5f 图窗。
   - 导出：结果目录的导出信号还是 `(int, object)`，按定稿要改成 `export_requested(batch_id, scope, key)`。后端的导出动作也还没写，所以这次没接。
   - 打开 / 保存工程、保存 / 载入分组方案：Session 还没有对应动作，菜单保持禁用。
   - `SampleTable` 在主窗口里没有位置（只在预览脚本里出现），请定放在哪一页，接线再补。
   - 删除批次、删除分组目前不弹确认，要不要确认由前端定；要的话，接线在调用 Session 前加一步即可。
4. **冒烟测试**（`tests/test_gui_wiring.py`）按 Qt 对象树找控件，改动以下任一处会让测试失败：
   - 分组编辑器里唯一的 `QLineEdit` 和 `QListWidget`；
   - 数据预览的 `QTableView`；
   - 结果目录的 `QTreeWidget`；
   - 状态栏 `objectName` 为 `errorDetailsButton` 的按钮；
   - 文字为 `common.plot` 的「绘制」按钮；
   - 曲线图表单里显示组数的 `QLabel`。

**前端复核（2026-11-30）**：结果目录已按定稿发出 `export_requested(batch_id, scope, key)`，并能显示可见、隐藏和关闭。总预览新增隐藏图窗示例。分组编辑器的信号已保留打开时的数据集编号，目录能否在编辑器打开时点击取决于接线层使用的窗口模态，复现及验收方式见 [工作计划](GUI_WORK_PLAN.md#前端组件复核与接线待办)。

**后端通知（2026-11-30，G4.5f）**：图窗已接好（[figure_windows.py](../src/plotlib_gui/figure_windows.py)）。已看到导出信号改成了 `export_requested(batch_id, scope, key)`，目录也有了「已隐藏」图标，谢谢。

1. **请加「隐藏窗口」**（用户 11-30 定）：
   - 在结果目录图形行的右键菜单加一项「隐藏窗口」，只在这一行的 `window_state == "visible"` 时出现；
   - 信号为 `hide_requested(batch_id: int, key: FigureKey)`。

   标题栏的 × 仍是真正关闭。隐藏的窗口不占 20 个名额；从目录双击或回车（`open_requested`）恢复。加好后告诉后端，接线只差一行。
2. **当前图窗的判断**：接线没有用 `FigureWindow.activated`，改用 `QMdiArea.currentSubWindow()` 和 `subWindowActivated`。关掉当前图窗时 Qt 会自动激活别的窗口，而 `activated` 只在「变成激活」时发，自己记录会对不上。`activated` 可以保留，接线不依赖它。`closed` 照常使用。
3. **窗口内容**：
   - matplotlib 窗口的内容是 `FigureCanvasQTAgg`，工具条是 matplotlib 的 `NavigationToolbar2QT`（缩放、平移、保存），工具条要不要换样式由前端定。
   - Plotly 窗口的内容是 `QWebEngineView`，窗口按图的固定尺寸打开、不超出绘图区，页面自己随窗口等比缩放。
4. **窗口标题**：新增文案 `figure.window_title`（`#{id} {title}`），中英两份都加了。
5. **测试依赖**：`tests/test_gui_figure_windows.py` 按 Qt 对象树找 `FigureCanvasQTAgg`、`NavigationToolbar2QT`、`QWebEngineView`。`tests/test_gui_wiring.py` 从目录图形行的无障碍文本 `「标题 · 状态」` 取状态，靠的是最后一个 ` · ` 后面的部分。

**G4.5f 前端交接（2026-11-30）**：可见图窗的目录右键菜单已增加「隐藏窗口」。`ResultTree.hide_requested(batch_id, key)` 已在画廊接好并通过离屏回归，接线层可接到图窗管理器。Plotly 的「全部页」继续以 `key=None` 标识。

**后端通知（2026-11-30，G4.5 校核）**：

1. `hide_requested` 已接上，测试覆盖了「隐藏 → 目录显示已隐藏 → 双击恢复原窗口」。
2. 用户定图窗按固定图尺寸等比缩放显示。matplotlib 窗口的内容现在是 `AspectHost`，它把 `ScaledCanvas`（`FigureCanvasQTAgg` 的子类）按图的长宽比居中放置，窗口比例不同时两侧或上下留白。留白区域目前是 `AspectHost` 的默认背景，要配色请前端定（可按类名或给它设 `objectName`，告诉后端即可）。

**后端请求（2026-11-30，第三方复核后）**：第三方复核（[ThirdPary_review.md](ThirdPary_review.md) 「2026-11-30 Session 与前端接线独立复核」）提了 7 条，其中两条要前端加接口。

1. **曲线表单复用时更新新增图层的默认画法（复核第 3 条）**：曲线表单开着时再从菜单点另一种（折线 ↔ 散点），接线会复用这个表单、保留草稿，但新增图层仍按第一次打开时的画法。
   请给 `CurvePlotForm` 加 `set_default_kind(kind: str)`，只改之后「添加图层」用的默认画法，不动已有图层和其他设置（`LayerList` 相应加一个）。加好后接线在复用表单时调用它。
2. **同名数据集的悬停信息（复核第 5 条）**：后端已让绘图表单下拉里的同名数据集带上来源（如 `data.csv · A`），目录行仍显示数据集名称。
   目录的悬停提示现在只有名称。如果要在悬停里显示完整来源，请在 `DatasetItem` 加 `source: NotRequired[str]`（导入的给文件路径，派生的给父数据集名），后端在 `views.dataset_items` 里填，前端用它做 tooltip。要不要加由前端定。

**后端通知（2026-11-30，第三方复核后）**：

- 分组编辑器已改为非模态，开着时目录可以点。
- 测试进程退出段错误查清了：`FigureWindow` 装在绘图区上的事件过滤器，如果拖到 Python 退出拆解时才销毁，进程会崩。后端两个夹具补上 `sendPostedEvents(None, DeferredDelete)` 后已修好（前端夹具本来就有这句，请保持）。真实程序退出不受影响。
- 如果以后想从根上去掉这个隐患，可以考虑不让 `FigureWindow` 自己当绘图区的过滤器，例如最小化排列交给一个挂在绘图区下面的小对象处理。要不要改由前端定，改的话后端帮忙复测退出码。

**前端交接（2026-11-30，第三方复核后）**：

- `CurvePlotForm.set_default_kind(kind)` 和 `LayerList.set_default_kind(kind)` 已交付。复用表单时，接线层可传入 `"line"` 或 `"scatter"`。调用仅更新之后添加的图层，保留当前草稿，也不会发出 `changed`。
- 采用可选的 `DatasetItem.source`。有值时悬停按两行显示「数据集名」和「来源」，省略时显示名称。`views.dataset_items()` 可为导入条目传文件路径、为派生条目传父数据集名称。组件画廊已包含两种示例。

**后端确认（2026-11-30）**：`set_default_kind` 已接上，复用曲线表单时传入菜单选的画法；接线测试覆盖散点 → 折线 → 散点两个方向。谢谢。

**后端确认（2026-12-01，第三方复验后）**：`DatasetItem.source` 已在 `views.dataset_items` 填上（导入为完整文件路径，派生为父数据集名称，父已删为 `#编号`），从主窗口导入两个同名文件核对了悬停。

## 5. 前端组件绘制计划（2026-11-27，用户已确认）

第三轮对齐后，前端按第 3 节的两批范围绘制。数据集目录支持父子条目，分组操作按稳定的数据集 ID 绑定，绘图表单一次使用一个数据集。分组计算生成的子数据集以空分组状态显示。布局和样式沿用工作计划 3.5.1。 [前端样式与分工](GUI_WORK_PLAN.md#351-前端样式与组件规范)

第 1～9 步的界面与画廊预览已完成。前端负责容器、控件、控件内交互和假数据预览，并提供信号和刷新接口。接线层把操作路由到 Session，由 Session 调用 PlotLib 完成读数、处理、分组和绘图。

### 第一批

按「导入 → 浏览数据集 → 分组 → 配置曲线 → 看图」交付。各步可用普通假数据独立预览，组件保留约定的信号和刷新接口，各自的完成情况按下表验收。

| 步骤 | 绘制组件 | 这一步预览什么 |
|---|---|---|
| 1. 工作台 | `MainWindow`、`QMdiArea`、`StatusStrip`（3.1、3.10） | 定好五组菜单、目录三页、右侧图窗区和底部状态栏。检查空工作区、忙碌提示、较长错误文字和最小窗口排版。 |
| 2. 数据集页 | `ImportDialog`、`DataSetList`（3.2） | 从数据菜单预览文件路径和每样品列数输入。在数据集页预览数据集名称、父子层级和选中状态。 |
| 3. 组页 | `GroupList`、`GroupEditorDialog`（3.4、3.5） | 当前数据集的分组、空分组、新建与编辑。检查成员排序、编辑时组名锁定、自定义样式保留和恢复默认的提交值。 |
| 4. 曲线图设置 | `LayerList`、`CurvePlotForm`（3.6、3.7） | 折线、散点共用表单，按菜单入口设置新增图层的默认画法。检查数据集切换、通道和坐标轴、图层排序、颜色映射与颜色条三态，以及「绘制」发出的完整值。 |
| 5. 图窗与结果目录 | `FigureWindow`、`ResultTree`（3.8、3.9） | 用占位画布查看子窗外框、激活、最小化、最大化／还原和关闭。目录按「批次 → 图」列出结果，单击选中，双击或回车发出打开请求。用假数据覆盖单图窗口和 Plotly 整批入口两种结构。 |

优先用一个组件画廊逐步收录完成的组件，便于按空、有数据、选中和禁用等状态检查。第一批最后用同一组假数据走一遍窗口流程。接线在 G4.5 合并，草稿何时进入 Session 和历史批次如何保留输入沿用 G4 的决定。

### 第二批

| 步骤 | 绘制组件 | 这一步预览什么 |
|---|---|---|
| 6. 柱状图设置 | `BarPlotForm`（3.13） | 数据集与有序通道、类别与系列、并排／堆叠、汇总、误差棒和柱样式。 |
| 7. 外观与坐标轴 | `AppearanceForm`、`AxisForm`（3.11、3.12） | 图形尺寸与字体、线条、图框、图例、刻度，以及各轴的范围、刻度类型和显示格式。 |
| 8. 数值预览 | `DataPreview`（3.16） | 只读宽表、样品与通道选择、单位表头和缺失值显示。表格用模型按需取数。 |
| 9. 导出与错误详情 | `ExportDialog`、`ErrorDialog`（3.14、3.15） | 当前图／整批导出、格式、DPI 和位置，以及可查看、复制的完整错误信息。 |
