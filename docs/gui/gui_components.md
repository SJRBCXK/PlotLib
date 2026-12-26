# PlotLib 桌面程序：前端组件清单

> 2026-11-27。写给前端 Agent。根据 plotlib 库现有的公开接口整理，列出桌面程序需要的界面组件。
> 外观规范见 [GUI 计划 3.5.1](gui_plan.md#351-前端样式与组件规范) 和 [设计提示](gui_design_prompt.txt)。整体架构见 GUI 计划第 3 节。
> 信号名、方法名和数据类型已在 G4.5 定稿（第 4 节、`view_types.py`）；组件放在哪一页、怎么排布由前端决定。
> 前后端的往来和前端绘制计划见 [第 6 节](#6-往来记录)。

## 1. 所有组件都遵守的约定

**被动视图。** 组件只做两件事：

1. **发出操作**：用户的操作通过 Qt 信号发出去，参数只用普通 Python 数据（`str`、`int`、`float`、`bool`、`list`、`dict`、`None`）。
   组件自己不去执行操作，也不判断操作合不合法（合不合法由库在执行时报错，错误会显示在状态栏）。
2. **显示给它的数据**：提供 `set_xxx(普通数据)` 方法。数据由接线层从程序状态里读出来、转好以后交给组件。
   组件用这些方法刷新控件时，要用 `QSignalBlocker` 屏蔽自己的信号，否则「显示」会被当成「用户改了」再发出去。

**表单类组件**（一组设置项）统一提供：`values() -> dict`、`set_values(dict)`、信号 `changed(dict)`（任一项改动后发出完整的 `values()`）。

G4.5b 起，组件参数、表单返回值和画廊数据共用 [`view_types.py`](../../src/plotlib_gui/view_types.py) 的 `TypedDict`。Qt 信号继续传普通字典。显示数据用 `…Item` 或 `…Option`，表单提交和回填用 `…Values`。字段含义和适配规则见第 4 节。

**与内核的边界。** 组件通过接线层取得数据和表单初值，绘图、业务校验和数据操作交给接线层及 Session。组件可以只读复用 `plotlib.style` 的选项表（第 2 节），以及库函数签名和绘图数据类的默认值，用于下拉选项、空字段提示和新建局部草稿。首次打开表单的完整初值由接线层提供。

接线入口为 `plotlib_gui.wiring.Wiring`。每个主窗口的接线由按域协调器共同承担，组件的信号及回填接口保持一致。业务协调器的模块分工见 [GUI 计划模块表](gui_plan.md#37-模块)。预览需要应用对象时使用 `plotlib_gui.app.create_application()`，主题和字体配置由应用层调用前端已有函数。

**「不指定」是一个合法的值。** 库里大多数样式字段写 `None` 表示「不改，沿用默认」。所以：

- 下拉框第一项是「默认」，对应 `None`；
- 数字输入框可以留空，留空对应 `None`；
- 开关类用三态：默认（`None`）/ 是（`True`）/ 否（`False`）。

**`None` 的含义按字段来，不全是「默认」。** 表单发出的值和库的参数一一对应，翻译层（G4.2）按字段处理，不做统一转换。
下面这些字段的 `None` 有自己的意思，界面上的文字要按这个写：

| 字段 | 取值和含义 |
| --- | --- |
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

**组件预览。** 在源码仓库根目录运行 `python -m gui_preview.gallery` 查看单个演示状态，或运行 `python -m gui_preview._preview_all_windows` 批量生成截图。预览使用演示数据。每次完整渲染后，脚本更新对应语言和尺寸的输出目录，清理旧的编号截图。请为自留文件使用不带预览编号的名称。

### 组件文件

`panels/` 按功能组织。只在一个表单内使用的子控件跟表单放在一起，按类和文件内小节查找。跨表单使用的字段在 `form_fields.py`。主窗口在 `main_window.py`，用组件所在模块的完整路径导入。

| 文件 | 组件 |
| --- | --- |
| `catalog.py` | 数据集、组、图形三个目录页 |
| `data_views.py` | 数值预览、样品与通道表 |
| `file_dialogs.py` | 导入与导出设置 |
| `reorder.py` | 样品重排 `ReorderDialog`、统一编组工作台 `GroupWorkbenchDialog` |
| `compute.py` | 数据集计算窗口 `ComputeDialog` |
| `combine.py` | 分组计算、样品间计算和高级公式窗口 `CombineDialog` |
| `formula_editor.py` | 计算窗口的分行公式编辑区 |
| `collect.py` | 原始文件收集向导 `CollectWizard` |
| `feedback.py` | 状态栏与错误详情 |
| `form_fields.py` | 下拉、数值、颜色字段与样式示例 |
| `curve_plot_form.py` | 曲线设置、图层编辑、颜色条 |
| `bar_plot_form.py` | 柱状图设置、通道顺序、系列样式 |
| `plot_style_dialog.py` | 绘图外观、坐标轴设置和公共样式对话框 |
| `figure_window.py` | 图窗外框 |

组件画廊与演示数据在仓库根目录的 [gui_preview/gallery.py](../../gui_preview/gallery.py)。

## 2. 选项的标准写法

下拉框**显示**中文，**发出和接收**的是下面的标准值（字符串原样）。前五项可以直接读 `plotlib.style` 里对应字典的键。

| 选项 | 标准值 | 来源 |
| --- | --- | --- |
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
工程文件的交互与接线分工见 [D02](gui_plan.md#d02-detail)。

### 第一批

#### 3.1 主窗口 `MainWindow`

菜单从左到右为「文件｜数据｜分组｜分析｜绘图｜视图」。

- **菜单**：
  - 文件：新建工程、打开工程…（`*.plb`）、最近工程、保存工程、工程另存为…、导出当前图…、退出；
  - 数据：导入数据…（打开 3.2 的导入对话框）、数据预览与数据集处理…（3.23）；
  - 分组：管理分组、新建分组；
  - 分析：「计算数据…」打开内置计算页，「公式计算…」打开公式页（3.21），「起始点检测…」打开专页（3.22），「寻峰与拟合…」请求打开独立分析窗口。入口使用当前数据集；
  - 绘图：折线图…、散点图…、柱状图…：各打开对应的绘图设置窗口（3.6、3.13），折线图和散点图打开的是同一个曲线图设置，只是新图层的默认画法不同；
    设置窗口里的「绘制」按钮才真正提交；
  - 视图：显示目录（Ctrl+B）、层叠窗口、平铺窗口、关闭全部窗口。层叠按绘图区可用大小排布可见图窗，优先露出标题栏，保留最小化停靠区和活动图窗。后排图窗可点击标题栏激活。
- **快捷栏**：依次提供导入数据、数据预览、新建分组、归一化、平滑、公式、折线图、散点图和柱状图。新建分组与归一化之间、公式与折线图之间各有一条分隔线。归一化和平滑打开内置计算页并预选算子，「公式…」与分析菜单中的「公式计算…」共用动作。分析动作随当前数据集启停。快捷栏与目录页签等高，主窗口为当前语言和字号留足单行宽度。
- **左栏**：目录顶栏与绘图区顶栏等高 36 px，浅灰底和细分隔线。数据集、组、图形三枚页签通栏均分，非零时显示数据集总数（含派生项）、当前数据集实际分组总数、图形子项总数（含 Plotly 全部页、隐藏和关闭项）；零项仅显示名称。数据集页按来源层级列出**数据集名称**（3.2），组页显示选中数据集上的分组（3.4），
  图形页显示绘图结果（3.9）。**支持多个数据集并存**（用户 11-27 定）：导入的数据和以后处理产生的子数据集都是独立的数据集，导入不会替换已有的。
- **主体分区**：目录和绘图区使用水平 `QSplitter`，手柄宽 24 px、目录初始宽约 320 px。目录顶栏右端的 36×36 px 竖直图钉、视图菜单「显示目录」和 Ctrl+B 同步收起目录。收起时显示左侧独立定宽停靠列，顶部目录盒为 2 px 深色框，内高 36 px，右端为 24×36 px 水平图钉，下方 #E5EBF3 蓝灰无框预留功能区延伸至底边；绘图区与停靠列相隔 12 px。图钉悬停、按下为主蓝底白图标，键盘焦点保留细蓝框。展开恢复最近宽度及原目录页签、选区和树展开状态。折叠时管理分组和新建分组自动展开对应页。三页去重复外框，空态与组摘要及按钮保留 8 px 留白。
- **数据集树外框**：聚焦和常态均使用透明边框，选中行仍有颜色反馈，保留键盘导航。
- **中央**：`QMdiArea`，装图窗（3.8），目录折叠及调宽始终保留同一容器和既有图窗。
- **状态栏**：见 3.10。
- **信号**：新建发 `new_project_requested()`，打开与最近工程发 `open_project_requested(path)`，保存发 `save_project_requested(None)`，另存为发 `save_project_requested(path)`。
  需要选文件的操作，由主窗口弹出文件对话框，选好后带上路径发出；取消就不发。
- **方法**：`set_project(name, modified, *, partial=False, default_path=None)` 接收另存建议路径并显示工程名，未命名时传 `None`。星号和「部分恢复」互相独立。`set_action_enabled(name, bool)` 控制菜单及对应快捷按钮的可用状态，参数仍由库校验。`set_catalog_visible(visible)` 供窗口内部动作及预览统一控制目录可见性，目录回填接口保持现有契约。

- **文件动作**：`new_project`、`open_project`、`save_project`、`save_project_as` 分别对应 Ctrl+N、Ctrl+O、Ctrl+S、Ctrl+Shift+S。接线层控制启停。`set_recent_projects(paths)` 按传入顺序展示，重名附父目录，悬停显示原路径。列表为空或打开动作禁用时不可用。
- **关闭确认**：`confirm_project_close(name)` 返回 `save`、`discard` 或 `cancel`。保存为默认动作，Esc 和关闭弹窗取消切换。接线层在保存失败或另存取消时终止切换。
- **切换工程**：确认切换后在回填新目录前分别调用 `dataset_list.reset()`、`group_list.reset()`、`result_tree.reset()`，清空旧树、选区、摘要、图窗状态和滚动位置，不改变目录宽度与固定状态。工程内普通刷新继续使用原回填方法。

#### 3.2 导入对话框 `ImportDialog` 和数据集目录 `DataSetList`

从顶部菜单「数据 → 导入数据…」打开 `ImportDialog`。

- `ImportDialog`：选文件（路径）、**每个样品占几列**（整数，≥ 2，含样品名那一列；读数据必须要这个数）。点「导入」后发出
  `open_requested(path: str, columns_per_sample: int)`，主窗口以 `open_data_requested(path, columns_per_sample)` 转发。取消不发请求。导入的结果是**新增**一个数据集。
- `DataSetList` 保留最后一项选择，点空白或从空白拖动均不改变选区，多选可逐项减选。组与图形页仍可清空选区。
- `DataSetList` 在每个数据集下固定显示「样品」和「子数据集」文件夹。导入的数据在顶层，派生数据集收在父项的「子数据集」文件夹。
- 数据集名用 13 px 半粗体。容器行用浅底、线性图标与右对齐的正文字体计数，字族与图形页副信息一致。样品行和分组摘要共用固定宽度的等宽编号徽标，名称右端省略。悬停提示保留完整名称，容器计数和样品编号也可通过无障碍文本读取。
  `set_datasets(datasets: Sequence[DatasetItem])` 接收 `id`、`name` 和 `parent`。导入条目的 `parent` 为 `None`，派生条目保留父编号。父项已删除时，派生条目显示在顶层。
  可省的 `samples` 提供有序样品列表，展开时才生成样品行。空列表显示 `(0)`，缺省时不显示样品数。
  可选的 `source` 显示在悬停提示第二行。导入条目传文件路径，派生条目传父数据集名称。
- `set_current(id)` 静默设为单选。`current_id()` 取活动行所归属的数据集；切换时发出 `current_changed(id)`。刷新恢复仍存在的展开状态、选区及焦点。右键在选区内保选，点到选区外则单选该行。
- 双击样品行打开数值预览。同一数据集中的纯样品选区可从右键菜单查看数值、编组、派生或计算，目标窗口使用所选样品。选区包含同一数据集的多种节点时，可预览整个数据集。只有纯数据集选区可删除。 [D33 接口](gui_plan.md#d33-detail) · [计算窗口接口](#d06-计算窗口载荷)

#### 3.3 样品表 `SampleTable`（独立组件）

组件用于总预览。主窗口的样品入口见 [D33 数据集目录](gui_plan.md#d33-detail)。

- 显示样品和通道的**元数据**，不显示数值（数值预览在第二批，3.16）：每行一个样品，列为样品号、样品名，后面每个通道一列显示该通道的列标题（含单位）。
  `set_samples(samples: list[dict])`，元素如 `{'id': 3, 'name': 'S3'}`；`set_channels(channels: list[dict])`，元素如 `{'id': 1, 'unit': "Zs'(ohm)"}`。
  样品号可能不连续（如 0、3、4），不要假设等于行号。
- 刷新当前数据集时先调用 `set_dataset(dataset_id)` 绑定编号，再提供样品和通道。传 `None` 清除当前数据集。
- 交互支持多选样品。`selection_changed(dataset_id: int, ids: list[int])` 带上绑定的数据集编号，可用于「用选中的样品新建分组」。也可以用 `selected_ids()` 查询当前样品选择。

#### 3.4 分组列表 `GroupList`（组页，显示选中数据集上的分组）

每个数据集可以有零套或多套分组方案。每套方案属于一个数据集。

- `set_schemes(dataset_id, schemes, dataset_name="")` 回填两级树。传入所属数据集名时，页首右端省略长名并提供完整提示，空方案提示也包含名称；重置或未传名称时隐藏页首。组行显示名称、样品号列表与指定的样式小样。组条目如 `{'name': 'A', 'num': [0, 3], 'linestyle': 'dash'}`。
  `dataset_id=None` 表示没有选中数据集。
- 单选时摘要显示组名、成员数和样式小样，成员按保存顺序显示编号和样品名。多选时每组有独立小节标题，显示组名、组内成员数和已配置的颜色，接着按保存顺序列出本组全部成员。顶栏总样品数按实际编号去重。长名称可悬停看全文，成员较多时用 8 px 滚动条。
- 双击或回车编辑当前方案或组。删除和查看数值通过右键菜单，Delete 键删除选区。单删确认框显示名称，多选删除菜单和确认框显示数量。
  同一方案的纯组选区可一起查看数值或删除；纯方案选区可一起删除。右键在选区内保选，点到选区外则单选该行。
- 底部「＋ 新建分组」、数据集右键菜单、顶栏和分组主菜单共用编组入口。没有选中数据集时隐藏目录里的新建按钮。
- 顶部「分组 → 管理分组」切到当前数据集的组目录。当前没有数据集时，切到「数据集」页供选择。
- 删除分组先确认，默认和 Esc 均为取消。确认只移除分组配置，样品留在当前数据集中。
- 批量删除的清单超过 8 项时，「详情」展开全部目标，「收起详情」恢复预览。数据集和批次目录也复用此确认框。

#### 3.5 统一编组工作台 `GroupWorkbenchDialog`

- 工作台载入同一数据集的全部分组，可新增、改名、调整成员及组序、删除和修改四项样式。成员顺序也用于确定合并绘图的组首色。
- 样品可按名称自然排序、拖动换序、勾选后按组数或每组数量切分，也可手动建组。自动线型只用于新组，按当前草稿的组号续排。
- 已有样式和自定义配置随草稿保留。样式选「默认」时从提交配置中省略该键。点击「保存分组」才提交，成功后回读并保留所选分组。草稿的绑定和保存接口见 [统一编组工作台 R6](#统一编组工作台-r6)。
- 组线型的「自定义虚线」与单图编辑共用输入。虚线长度与间隙成对填写，数值为正的线宽倍数。切换分组或临时选择预设时，保留每个组的自定义草稿。未填完的自定义虚线会提示所属组，并暂停保存整份配置。

#### 3.6 曲线图设置 `CurvePlotForm`（从「绘图」菜单打开的设置窗口，表单类）

对应库的 `DataPlotter.plot(...)`。打开时由接线层用上一次提交的设置填入（`set_values`）。窗口内的修改保留为草稿，点「绘制」时才提交（G4.1 第 1 项）。

| 字段 | 控件 | 说明 |
| --- | --- | --- |
| `dataset` | 下拉 | 值为 `dataset_id`，选项由 `set_datasets` 给出。首次打开由接线层用目录选择初始化，之后以下拉选择为准。切换时发出 `dataset_changed(dataset_id)`，接线层更新通道与分组信息。X、Y 和散点启用的映射通道缺失时保留原值、标记缺失并禁用「绘制」。 |
| `by` | 三选一 | 分图方式。多图层时提示按样品分图。 |
| `merge_groups` | 勾选 | 只在 `by='group'` 时可用：所有分组画在一张图上 |
| `legend_title` | 下拉 + 文本 | 「自动」= `'auto'`，「不加」= `None`，或自定义文字（可含 `{name}`，会换成每张图的名字） |
| `layers` | 图层列表（3.7） | |
| `colorbar` | 颜色条设置 | 只在有图层用了颜色映射时可用：色带、范围（下限、上限，各自可空 = 自动）、刻度类型、标题。标题是三选一：「自动」= `None`（用颜色通道的列标题）、「无标题」= `''`、「自定义」+ 文本。关掉最后一个颜色映射时不要清空这些设置，下次再开映射还在；要不要传给库由翻译层判断 |
| `backend` | 二选一 | matplotlib / plotly |
| `accumulate` | 勾选 | 「滑块累积」位于绘图后端下方，仅 Plotly 可操作。切换到 Matplotlib 保留勾选草稿。旧值缺省为 `False`。 |

从折线或散点菜单首次打开时，通过 `default_kind` 指定画法。复用窗口时调用 `set_default_kind(kind)`，更新「添加图层」的默认画法，保留已有图层和草稿。`set_values` 和选项刷新不发操作信号。「绘制」发出 `plot_requested(values: dict)`，设置窗口保持打开，便于继续修改。

#### 3.7 图层列表 `LayerList`（曲线图设置窗口里）

一张图可以有多个图层，每行一个，可增删、上下移动：

| 字段 | 控件 |
| --- | --- |
| `x`、`y` | 通道下拉（选项由 `set_channels(channels)` 给出，同 3.3；「默认」= `None`） |
| `kind` | 折线 / 散点 |
| `side` | 左轴 / 右轴 |
| `neglog_x`、`neglog_y` | 勾选（负值取绝对值画在对数轴上） |
| `mapping` | 只在散点时可用：颜色通道（可空）、大小通道（可空）、大小范围（最小、最大直径，默认 4、16） |

`values()` 返回 `list[dict]`，元素如 `{'x': 0, 'y': 1, 'kind': 'scatter', 'side': 'left', 'neglog_x': False, 'neglog_y': False, 'mapping': {'color': 2, 'size': None, 'size_range': [4, 16]}}`，没有映射时 `'mapping': None`。

#### 3.8 图窗 `FigureWindow`（`QMdiArea` 的子窗口）

- 外框和标题栏由前端绘制。标题栏分开显示直角批号徽标和图名。系统窗口标题为 `[B1] 图名`，无批号时显示图名。标题栏双击切换最大化与还原。
- 窗口内容不由前端画：提供 `set_content(widget: QWidget)`，接线层会放进 matplotlib 画布或网页视图；
  再提供 `set_toolbar(widget: QWidget | None)`，用来放 matplotlib 的缩放、平移工具条。图窗持有插入的控件，替换时释放原控件。
- 图窗右键提供编辑、定位编辑、图窗缩放及窗口操作。「全部页」显示选页入口。Matplotlib 平移或缩放工具开启时保留工具自己的右键操作。Plotly 禁用 WebEngine 浏览器菜单，统一使用图窗菜单。Plotly 平时隐藏工具条，累积图过时时显示简短提示和打开独立页按钮，悬停可看受影响的页和设置。
- 视图菜单及快捷键作用于活动图窗。Ctrl 加滚轮在画布内等比缩放子窗口，超出绘图区时使用滚动条。缩放以图窗中心为基准，最小化时停用。
- 信号：`closed(window_id)`、`activated(window_id)`。`window_id` 由接线层在创建时给出（`set_window_id`）。
- 目录条目和窗口不是一一对应的，对应关系由接线层管（界面状态，不进 Session）：matplotlib 结果一张图一个窗口；
  Plotly 一批结果是一个多页的图，整批共用一个窗口。

#### 3.9 绘图结果目录 `ResultTree`（图形页）

- 显示两层：批次 → 图。定稿接口 `set_results(batches: Sequence[ResultItem])`，元素如
  `{'id': 2, 'title': '#2 piezo.csv · 按分组 · 9 张', 'dataset': 1, 'figures': [{'key': 'A', 'title': 'A', 'window_state': 'visible', 'active': True}, ...]}`（标题里带上画的是哪个数据集）。
  批次行从 `id` 通过 `figure.batch_tag` 生成直角批号，例如 `B2`。提供 `dataset_name` 和 `detail_label` 时，窄栏只省略数据集名，张数或 `Plotly` 保留。`title` 继续提供普通文本标题，也兼容旧条目。
  `key` 可能是字符串（分组名、`'main'`）也可能是整数（样品号）。Plotly 批次只有一条 `key=None` 的结果行，默认标题为「全部页」。
  有多张 Plotly 图时，「全部页」打开网页翻页或累积图，取决于绘图设置。只有一张时打开原图。独立页目录和编辑入口随 [D04](gui_plan.md#d04) 接入。
  `window_state` 和 `active` 由接线层按实际窗口回填。目录以实线空心图标表示可见、实心图标表示当前图窗、虚线空心图标表示隐藏，关闭的图窗不显示图标。悬停时显示对应状态。
- 窗口状态变化用 `set_window_states(states, active)` 刷新已有图形行。两项分别接收窗口管理器的 `states()` 和 `active()`，键为 `(batch_id, key)`。快照缺失的窗口视为关闭，未收录的键忽略，只有可见行显示激活状态。刷新保留当前选择、展开状态和滚动位置。批次、题名或成员有变化时用 `set_results(batches)`。
- 单击只选中，双击图形行或选中图形后按回车打开。双击组节点或点击行首箭头切换展开、折叠；选中组按回车打开整组图窗，组设置通过右键菜单进入。多选可通过回车或菜单批量打开。右键在选区内保选，点到选区外则单选该行。整组或混选按目录顺序展开、去重。
- 单选批次或图形行（含 Plotly「全部页」）时，右键或 F2 可请求重命名。改名框回填当前别名，以默认标题作占位，留空提交可恢复默认。批次别名替代目录正文，保留批号及来源提示。批次菜单在 `removed_count > 0` 时提供恢复入口。
- 纯批次选区沿用整组删除确认。单图与混选的删除确认分别列出整组和可恢复的单图；批次节点算选中其全部图形，全部页对应整组。关闭图窗保留绘图结果。接线层校验所有删除目标后一次提交。

#### 3.10 状态栏 `StatusStrip`

- `show_message(text: str, level: str = 'info', details: str = '')` 显示状态摘要。`level` 为 `'info'`、`'success'`、`'error'`。错误时「详情」发出 `details or text`，信息和成功消息清空旧详情。
- `set_busy(bool)`：正在绘图时显示忙碌状态。
- 右侧常驻：数据集概况，`set_summary(text)`。

### 第二批

#### 3.11 外观设置 `AppearanceForm`（表单类）

曲线图和柱状图设置窗口都可打开「外观与坐标轴」。外观对应 `DataPlotter(...)` 的构造参数，应用到本次绘图请求的整批图形。

外观导航固定在左侧，当前子页独立滚动。单图编辑复用此表单并将主、次刻度分为两页；独立「外观与坐标轴」保留主、次刻度并列布局。每列表单的输入控件共享左右边线。

| 分组 | 字段 |
| --- | --- |
| 整体 | 西文字体、中文回退（共同填写 `font_family`）、字号 `font_size`（磅）、字重 `font_weight`、样品配色色带 `cmap`、图尺寸 `figsize`（宽、高，英寸，可空 = 按分图方式自动）、`dpi`、只取前 N 行 `plotrange`（可空，悬停提示说明柱状图汇总也只用这些行） |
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
| --- | --- |
| `dataset` | 同 3.6 |
| `channels` | 有序通道编号列表，支持添加、移除和上下移动。切换数据集时保留缺失的通道编号并标记。 |
| `x`、`series` | 维度下拉（样品 / 分组 / 通道）；类别和系列里恰好有一个是「通道」，不对时库会报错，界面可以给默认搭配（`x='sample'`、`series='channel'`） |
| `reduce` | 汇总方法，或「不汇总」= `None` |
| `errors` | 误差棒：无 / 标准差 / 标准误差 |
| `mode` | 并排 / 堆叠 |
| `width` | 柱宽占比，(0, 1]，默认 0.8 |
| `styles` | 「系列样式」页设置填充、描边、纹理、误差棒颜色和线宽，以及端帽半长。定稿接口提交形如 `[(1, {'hatch': 'slash'}), (4, {'edge_width': 0.5})]`。样品号和通道号保留为整数，组名保留为字符串。 |
| `legend_title`、`backend` | 同 3.6 |

接线层用 `set_channels(channels)`、`set_samples(samples)` 和 `set_group_schemes(schemes)` 提供当前数据集的选项。表单回填时由接线层主动提供选项，用户切换数据集时发出 `dataset_changed(dataset_id)`。通道顺序随草稿保留，选中通道缺失时标记并禁用「绘制」。各数据集、系列维度和分组方案分别保留样式草稿，只提交当前系列中有设置的条目。

#### 3.14 导出对话框 `ExportDialog`

- Matplotlib 支持 PNG、SVG、PDF，Plotly 仅支持交互 HTML。混合后端的图片格式只用于 Matplotlib，提示 Plotly 保存为 HTML。PNG 可设置 DPI，其他格式的 DPI 为 `None`。
- `set_target(title, backend="matplotlib", *, has_figure=True, scope="figure", count=None)` 绑定标题、后端和可用范围。单图可切换整组，整组入口和多选入口固定范围。多选使用 `scope="selected"`，可附项目数量。
- 单图分开填写保存位置和文件名，切换格式只更新扩展名；浏览目录时保留文件名。整组及多选用 `set_batches` 回填有序批次元数据，单批默认放进一个可改名的子文件夹，多批可分别命名子文件夹并选用总文件夹，前后缀可选。切换范围保留各自的保存位置。
- 两种导出窗共用 `set_location`、`plan_requested(dict)`、`set_plan(plan)`。设置变化时清除旧路径错误，约 200 ms 后请求新预览，首次预览由接线初始化后回填。目标预览显示最终路径、文件数量、将新建的文件夹及覆盖状态；接线在提交时重算。单文件的目标路径在等待计划或有路径问题时留空，计划可用时优先显示路径末端的文件名，悬停可查看完整路径。
- `export_requested(dict)` 发出当前结构化设置。接线层写出成功后调用 `done(QDialog.DialogCode.Accepted)`。`set_busy(busy)` 管理设置、提交和关闭，`confirm_overwrite(count, name)` 统一询问覆盖，默认为否。取消与失败保留输入。
- 画廊与总预览包含 PNG 单图、HTML 整组和混合后端多选。

**数据导出 `DataExportDialog`** 由 `set_target(title, table_type, scopes)` 回填各范围的行列、样品数和写出资格。无筛选选项时显示只读「整表」，统计和布局说明对齐控件列。数据集默认标准宽表，输出表默认普通表，格式默认 CSV；切换格式即时更新扩展名。组合不可写时显示原因并禁用提交。画廊提供 `data-export`、`data-export-output`、`data-export-invalid`。

#### 3.15 错误详情 `ErrorDialog`

状态栏显示错误时提供「查看详情…」。错误窗口保留完整原文，支持滚动查看和复制全文。

<a id="data-preview-filter-checklist"></a>

#### 3.16 内部数值预览 `DataPreview`

主程序的「数据 → 数据预览」、数据集双击、样品及分组查看数值均进入 D40 统一数据集工作台（见第 3.23 节及 D40 接口）。`DataPreview` 仍用于编组和重排窗口内部查看数值。

预览窗口绑定打开时选中的数据集。样品和通道可分别勾选，表格实时显示同时符合两项筛选的列，保留原列顺序。表头上行是样品名，下行依次显示实际通道号的 `cN` 徽标和单位，无单位时只显示徽标。缩列时保留完整通道号，样品名与单位向右省略，悬停可查完整信息。相邻样品由竖线分隔。数值用等宽数字右对齐，缺失值用 `—`，悬停可查数值全文。

内部数值预览和 3.21 的计算结果共用筛选逻辑、数值表格和表头，各自布置筛选控件、空态和状态栏。D40 工作台使用自身的共用读写工作表及同一编号徽标。

样品和通道筛选与计算窗口共用勾选列表。单击正文选中行，`Ctrl`、`Shift` 和方向键可组合选区，双击正文切换该行勾选。点左侧复选框可更新该行或当前多选。用正文、复选框或方向键定位行后，按住 `Shift` 点击复选框可从该行批量更新区间。空格切换所选行的勾选，右键提供勾选、取消勾选和仅勾选所选。顶栏的全选、清除勾选和反选作用于整个列表。样品号和 `cN` 在行首用等宽徽标表示，悬停和收起后的摘要仍提供完整文案。

- `set_dataset(dataset_id, title)` 绑定数据集。编号变化时清除上一个数据集的列和取数函数，新数据集默认全选。
- `set_columns(columns)` 接收 `PreviewColumnItem` 序列。可用 `sample_name` 和 `unit` 提供筛选项和表头名称，缺省时显示实际编号。同一数据集重填列时保留仍存在的选择，全选状态会包含新增项。
- `set_source(row_count, read_value)` 提供行数和取数函数。模型仅在需要显示时调用 `read_value(row, sample_id, channel_id)`，行下标从 0 开始，缺失时返回 `None` 或 NaN。清空时可用 `set_source(0, None)`。

#### 3.17 独立重排工具

主窗顶部集中加载、每组列数、列结构、编组和保存。左栏是样品顺序与勾选，右栏显示当前样品的列、单位和前五行数值。自然排序保留勾选，可以恢复排序前的顺序。空态、当前样品、选中计数和操作结果使用与主程序相同的视觉状态。

「批量编组…」按打开时主窗的勾选顺序生成从 0 起的样品编号。可以按固定组数或每组样品数切分，也可以把勾选项直接添加为一组。预览按导出顺序显示组名、样品数、成员和线型。空名与重名阻止导出，关闭自动线型后线型列置灰，导出的配置省略 `linestyle`。

独立入口为 `python tools/data_reorder_qt.py`，支持 `--language en`。用 `python -m gui_preview.gallery --state reorder` 查看演示主窗。总预览包含空态、列结构、编组、重名与禁用线型、代码弹窗。 [工具代码](../../tools/data_reorder_qt.py)

#### 3.18 主程序重排 `ReorderDialog`

从数据集右键进入。左栏勾选要保留的样品，可拖动、用 Alt＋方向键换序、按名称排序、恢复排序前顺序或重置为初始顺序。当前样品显示父样品号与输出位置。数值按钮复用 `DataPreview`，按当前样品过滤。

主程序重排和编组工作台共用样品列表交互。右键点在选区内保留多选，点在选区外改为单选该行。菜单可勾选、取消勾选、仅勾选或查看所选样品的数值。查看数值按列表顺序预选所选样品，仍可切换到其他样品。多选时按空格，混合状态全部勾选，全部勾选时统一取消。

右栏可按固定组数或固定每组样品数切分全部勾选项，也可选中尚未分组的样品行后追加。预览允许修改组名、移除组和切换自动线型。空名、重名或组里含未勾选样品时保留草稿并停用提交。组序与成员序按预览提交，接线成功后关闭。 [组件代码](../../src/plotlib_gui/panels/reorder.py)

两处的分组预览都用样品号徽标和样品名逐行显示成员。超过三条时前两条与剩余数量同屏，悬停可看完整清单。组名、样品数垂直居中，标准线型用当前界面语言显示。

#### 3.19 原始文件收集 `CollectWizard`

从「数据 → 收集原始文件…」进入。左栏选源目录、文件类型、跳行与 CSV 位置，右栏按输出列序填写通道标签和从 1 开始的源列号。默认输出 `输入目录/data_Set.csv`，确认时检查重复列号、空标签和已有文件覆盖。JSON 配置的加载只回填文件类型、跳行和通道。 [组件代码](../../src/plotlib_gui/panels/collect.py)

画廊用 `--state derive` 和 `--state collect` 查看两个界面。总预览包含正常配置和冲突提示。 [总预览脚本](../../gui_preview/_preview_all_windows.py)

#### 3.20 批次编辑与单图编辑（D04）

批次编辑复用曲线与柱图表单，锁定来源数据集和绘图后端。每次应用提交当前完整表单。批次撤销和恢复由各自的历史按钮触发，出现预检跳过项时由确认窗口列出图、目标和原因。

单图编辑的曲线图分为「图形」「成员」「曲线」，柱状图分为「图形」「系列」。图形页按能力提供宽高和比例锁、轴、外观及颜色条。成员用数据集的实际样品号，支持增删和上下移动。曲线和系列的编辑控件在首次选中目标时创建，切换目标保留草稿。每次应用只提交改动。选择「沿用批次轴设置」时恢复该轴的批次设置，选择「自动」时提交明确的自动范围。

结果目录和图窗已接入编辑。成员取点范围和整图成员列表的校验错误都定位到「成员」页，并保留草稿。批次预检提示和累积过时提示用当前界面语言显示字段名称。用 `--state edit-batch`、`--state edit-figure` 和 `--state edit-bar-figure` 查看画廊中的编辑窗。 [接线接口](#d04-批次与单图编辑)

「成员」页以点号选择前 N 点或起止点，点号从 1 开始，含两端。「曲线」页选「自定义虚线」后，按虚线长度、间隙成对编辑。每个值为正的线宽倍数。保存过的多对虚线可完整回填，切换到预设后再选回自定义，保留当前草稿。

<a id="compute-preview"></a>

#### 3.21 计算窗口 `ComputeDialog`（D06）

窗口标题旁显示当前数据集和样品范围。三个计算窗口的左右栏默认按 5∶6 分配，拖动中间手柄可调宽，任一栏均不可折叠。下拉框收起时滚轮交给外层表单。左侧切换「内置计算」与「公式」，右侧结果区提供独立的样品、通道筛选和数值表格。

- 内置计算提供范数、归一化、平滑、求导、按列汇总、起点归零、缩放平移、累积积分、基线扣除和滤波。需要 X 的算子默认使用每个样品从 0 起的行序号，也可从下拉框选原通道作 X。序号模式下全部原通道均可参与计算。计算通道复用 3.16 的批量勾选，原通道选项使用相同的编号徽标。X 下拉框的「序号」预留同宽徽标位置，文字与通道名称左对齐。
- 新窗口的计算通道与公式套用通道默认不勾选，可在下拉框中全选。切换算子保留已勾选的计算通道，回填已有设置时使用保存的选择。只引用固定通道 `cN` 的公式依据公式本身取列。
- 起点归零使用首个有效值、最小值、最大值或平均值作为零点参考。缩放平移对每个所选通道先乘倍率再加偏移量，默认值为 1 和 0，支持带符号的小数和科学计数法。累积积分沿样品行序用梯形法计算。这三个算子为每个所选通道追加一个结果通道。
- 基线扣除提供端点直线、迭代多项式、SNIP 和 arPLS。切换算法后，表单仅显示和提交当前算法使用的参数，切回时保留该算法的输入。每个所选通道追加扣除后数据与基线两列，结果列标题按类型自动生成。切回单部分算子或公式时可继续使用原来的标题草稿。
- 滤波默认低通、4 阶。低通和高通用一个截止频率，带通分上下限两行，阶数为 1～10。按序号时截止频率用周期/点且小于 0.5，按原通道时用 X 单位的倒数。结果追加到所选样品的原通道之后。
- 公式可手写，也可从当前范围共有的通道插入 `cN`。函数菜单使用内核的参数个数范围，并列出乘方、比较、逻辑和条件表达式示例。
- L64 常数菜单与通道、函数共用编辑区底部插入按钮行。常用组包含数学与特殊值、基本物理、热力学与电化学、SI 词头及单位换算，条目内联双语名称和单位或换算倍率；完整列表按库登记名称动态分段，内联短名与单位。菜单使用不带 `const.` 的短名展示，实际插入、悬停及公式原文保留完整写法。表达式中有效 `const.` 前缀使用 `#94A3B8` 和约 0.76 倍正文字号，常数名保持正文样式；报错表达式恢复原字号和诊断样式，复制及粘贴使用原文。菜单与表达式悬停复用数值、名称和单位提示，数值取自 `formula_constants()`。`const.e` 为元电荷，`e` 为自然常数。插入到当前表达式选区或光标处，`const` 保留名由库诊断，前端排除其变量候选。华氏温差倍率和温标偏移分别说明。
- D35 公式编辑区使用统一底色与固定表头。等号随最长变量名对齐，长公式软折行，当前行的底线覆盖变量与表达式。变量框按 `=` 或 Tab 进入同行公式，Enter 新增下一行，Shift+Enter 在公式内换行，空行 Backspace 删除，Alt+↑ 或 Alt+↓ 移动行。悬停行尾也可移动或删除。
- 仅有一行且变量名为空时按原单式公式提交。分行时输出栏默认选择末行变量，可从已定义变量中多选。退回单式后重新分行时，输出重新跟随末行变量。插入菜单提供原通道、`y` 和当前行之前的变量。公式用到 `y` 时显示套用通道多选。诊断就地标记变量、表达式或输出栏，完整提示位于编辑区下方。
- 单结果的标题可自动生成、手动填写或设为无标题。分行公式输出多列时使用各列的自动标题。改动计算设置会清除旧预览，重新预览后才可创建子数据集。
- 每次试算默认选中全部试算样品，通道仅选参与计算的原列（含单独指定的 X）及结果列。常量公式和只有结果列的提取模式默认只显示结果。同号的原通道和结果通道分别勾选。结果列在普通表头的灰色网格上叠加上下两条蓝线，样品之间保留竖分隔线。筛选下拉、表头悬停和无障碍文本仍带「结果」说明。
- 两个筛选控件分别显示已选数和总数，底部显示可见行列与总行列。清空筛选时显示空选提示，重新勾选即可恢复表格。筛选仅影响查看范围，创建仍保存本次计算输出的全部列。预览区另报出含 NaN 或无穷大的行数，悬停可查涉及的样品。
- 参与计算的输入有中间缺测时，结果区显示受影响的样品和源通道数量，悬停按样品查看每个源通道的缺测行数。输入缺测提示可与结果中的非有限值统计同时显示。
- 「数据裁剪」保留落在 X 范围内的行。范围两端包含在内，任一端留空时该侧不限。偏移可关闭、输入固定数值或从起始点结果读取。以 `X − 偏移量` 判断范围。勾选「输出 X 减去偏移量」时结果 X 也随之对齐。输出第 0 列是 X，后续列保持选中的通道顺序。重开已保存设置时保留按样品的偏移快照及其可选来源。预览列出实际偏移，未检出的样品保留零行。
- 选择从起始点结果取值时，候选来自当前数据集生成的点结果。无候选时两框禁用，提示从用于检测的数据集打开数据裁剪。选择有效结果后，源通道可选。
- 登记的内置计算生成的默认名称将方法和所选 `cN` 通道放在父数据集名之前。目录悬停逐行列出来源、计算方式、选中的部分样品、通道和 X、计算参数及自定义标题。裁剪的偏移详情可显示起始点结果、源通道和未检出的样品。裁剪留空的范围端点显示为「不限」，重采样显示为「自动」；重采样只列生效的网格参数。
- 刷新起始点候选时，如果当前偏移仍有效，保留已生成的裁行预览。当前引用的结果或通道失效时，清空预览并禁用创建。
- 「重采样」支持线性插值和分箱平均。所有所选样品共用一个 X 网格，范围留空的一端取样品并集的相应边界。网格可自动确定、指定步长或箱宽，或者指定至少两个点的点数。选分箱平均时，界面提示先拆分往返数据。输出第 0 列为网格 X，后续列按所选通道顺序排列。范围外的 `NaN` 属于共用网格的实际结果行，仍显示并计入非有限值统计。
- 计算时若有源通道临时插值到等距网格，结果区汇总受影响的样品和通道，悬停按样品查看源通道号。筛选表格时沿用整次试算的统计，改动计算草稿后隐藏提示。

<a id="onset-diagnosis"></a>

#### 3.22 起始点检测 `OnsetDialog`（D36）

- 左栏选择批量样品范围、X、计算通道和算法，只显示该算法的参数。默认 X 为序号，从 0 开始，长度按点数填，起始点以行序号显示。选用原通道时，手填长度及起始点使用该 X 通道的单位。积分百分比与 AIC 的留空提示标出平滑 11 点、分窗 10 点。展开「更多设置」可调整安静段等参数，切换算法时保留各自草稿。
- 计算通道默认不勾选。样品范围变化时保留仍可用的勾选，新出现的通道等待用户选择。
- 右栏的样品与通道只决定当前诊断曲线。参数有效后，输入停顿约 300 ms 即更新。上图是信号及安静段，下图是判定特征与可用基线、阈值。标记区分检测点与最终起点，小波图用阶梯线，AIC 搜索区间外留白。状态显示采样间隔、重采样提示或未检出说明。参数错误在诊断区就地显示，并尽可能标出相关字段。
- 新曲线首次检出起点时自动聚焦一次，未检出时先显示全段。可手填显示范围，留空的一端沿用记录边界。「聚焦起点」查看起点附近，「全段」清空范围。同一条曲线继续调参时保留用户选定的范围，切换数据集、样品、诊断通道或 X 后重新启用首次自动聚焦。两张图的 Y 轴根据可见数据分别缩放，递减 X 保持原行序。高级参数报错会展开并滚到该字段，来源名称缩放时保留完整悬停提示。
- 在显示范围输入框上滚动鼠标滚轮，每格按当前跨度的 5% 对齐到平均点距，最少移动一个点距。按住 `Shift` 每格移动一个点距。两端停在数据边界或彼此相距一个点距处，序号模式回填整数。
- 自动聚焦和「聚焦起点」使用同一显示范围。起点前后尽量取 1:2，靠近记录边界时两侧联动缩短。起点恰在首末点时，在可用的一侧尽量保留至少四个平均点距。
- 「批量预览」按左栏选择生成每样品每通道的三个结果，列头和筛选项依次显示「原始行号」「起点 X」「起点 Y」。同时计算多个通道时，结果筛选项和表头提示还显示源通道号。结果来自同一个原始有效点，原始行号从 0 开始，跳过的非有限行也计入。按序号计算时起点 X 与原始行号相同。未检出时三列均为 NaN，并列出涉及的样品。计算设置变动后要重新预览才能创建子数据集；切换诊断对象和结果表筛选只影响查看。

#### 3.23 统一数据集工作台 `EditDatasetDialog`（D40）

- D05 在标题操作区显示当前表类型及「转为输出表／转为数据集」，底栏提供「导出数据…」。输出表若存在已确认的标题冲突，转换与保存为子数据集置灰，导出作为主操作，底栏提示原因并提供「定位标题」。未提交格编辑时显示待校验，转换和保存均可发起提交，由接线重新校验严格资格。
- 同号通道的多个标题按实际通道号汇总，悬停显示标题变体、覆盖和缺失样品。修改多标题通道时勾选「统一标题」才提交该通道，勾选后输入空串表示统一为空。未勾选时保留各样品自己的标题。输出表关闭时新增「导出…」选择，只有整表导出成功且之后未改动才解除关闭保护。画廊示例为 `data-output-workbench`。
- 数据集双击、数据预览及样品、分组查看数值打开全宽锁定工作表。主菜单及目录的「数据集处理…」展开左侧处理表单和草稿历史，并默认解锁。处理方式与处理记录共用单个直角外框，内部使用细分隔线。与编组工作台一致的水平分隔器宽 24 px，可拖动调整左侧与工作表的宽度，收起再展开时恢复原分区。干净窗口由接线复用，解锁或展开处理区时按需建立草稿。
- 八个单源操作提供起止位置及 X、删行区间、删列条件、样品和通道保留与顺序、插入序号位置以及名称和标题修改。裁切详情可查看实际源行区间和未检出项。界面数据行号和物理列号从 1 开始，行区间两端均含。
- 读写共用两层上下文工具栏、完整原值栏、工作表及状态条。上层左侧「筛选」「编辑」互斥切页，筛选后保留可见列／总列数；右侧常驻「编辑数据集」「解锁／锁定」及整表复制、粘贴，窄表收进「整表」菜单。下层筛选页显示样品、通道与来源开关，编辑页显示局部撤销重做及行列菜单。只读打开默认筛选页，解锁及处理入口进入编辑页。点击「编辑数据集」展开处理区成功后，若工作表锁定则联动解锁，已经解锁时保留当前本地编辑；收起仅改变处理区可见状态。连续处理保留用户手动选择。表头用物理列号与通道徽标，三行元数据分别显示样品号、样品名、通道标题；两行来源默认折叠且只读，新列来源记 -1。锁定和解锁时均可筛选，显示样式见 D40 接口说明。
- 单元格、行头和列头的右键菜单复用工具栏及键盘命令。局部复制、剪切、粘贴及清空映射到可见物理格，整行增删作用于整表，整表复制包含全部元数据与原始来源编码。空表可插入行列或粘贴恢复，双击列边界按有限样本调整宽度。
- 水平列头单击、拖动、Shift+点击选中可见列的完整数据区，右键未选中的列头也采用数据区选取（零行表格保留结构操作），表头按完整数据列选中状态应用主蓝底、白字及反白通道徽标。工作表左上角和表格焦点 Ctrl+A 全选可见数据区，当前格输入栏 Ctrl+A 仍全选文字。锁定态可直接复制纯数值；解锁态的剪切、清空不触及元数据。
- 数据区 Ctrl+方向键跳至连续非空块边缘或下一个非空格，Ctrl+Shift+方向键从固定锚点扩选，接续普通 Shift+方向键微调仍沿用该锚点，Ctrl+Home/End 跳至首末数据格并支持 Shift 扩选。导航跳过隐藏列，向上不进入元数据，目标自动滚入视野。只读 None 或 NaN 算空，解锁时同时将空白文本算空；数值 0、无穷和未完成的非数字输入为非空。
- 底部状态条显示选区、当前可见范围及校验错误。本地错误自动定位到物理格并展开对应来源行或隐藏列，外部 TSV 错误显示剪贴板坐标。显示精度与编辑、剪贴板和提交使用的原值分开。
- 标题右侧显示当前数据集和编辑状态。解锁时可执行处理、草稿历史撤销及保存，由接线完成整表校验、自动提交和重新解锁。底部按放弃本轮修改（仅解锁态）、关闭、保存为子数据集排列，关闭确认由接线管理。复合处理字段标签固定与首行输入中线对齐。画廊支持 `dataset-workbench`、`dataset-workbench-edit`、`dataset-workbench-filtered`、`dataset-workbench-processing`，并包含来源展开、右键菜单和错误状态。

### 以后（现在不画）

- 数据前处理：导入向导（从一个文件夹的多个文件抽列拼表）、样品挑选与排序（现有两个 Qt 工具会并入这里）；
- 计算：归一化、分组汇总等；
- Plotly 滑块的其他设置。曲线累积开关见 3.6。

#### 3.24 分组计算与样品间计算 `CombineDialog`（D47）

- D50 高级公式复用 `CombineDialog(mode="advanced")`，只显示公式编辑、样品、可选方案、X、范围、X 核对与概况、结果预览。主窗口动作 `compute_advanced` 发 `combine_requested("advanced")`。原有 `grouped` 构造方式继续可用。
- 高级公式默认不使用分组，方案变更后保留仍存在的选择，方案被删或换数据集时回到不分组。勾选的样品不会因未入组自动消失。按样品、按组、全部三层均可用，函数目录不按 `across` 过滤。分层检查传 `scope=None`，预览和创建省略 `scope`。

- 样品间计算和分组计算各有独立入口。分组页按方案顺序显示组号，组内位置自 0 起。通道初始不勾选。内置计算、组合方法和公式套用通道都按列表顺序提交，回填旧选择时同样处理。
- 两个窗口的方法页和公式页共用标签列宽。默认与紧凑尺寸下，公式编辑区随可用高度伸缩，工具栏首屏可见。长公式在行区内滚动，额外范围字段或长诊断超出窗口时允许整页滚动。组间计算默认折叠，勾选后才可选择方法和「同时输出组内结果」。关闭或组内方法不支持时隐藏参数并保留草稿，不提交组间方法、输入和输出选项。
- 样品间、分组和高级公式将相邻同层行显示为一个块，普通计算不显示块。标题不占用行号，原始行序、诊断位置、隐式样品层和显式层均保留。单行无变量且层为「每个样品」时仍按单式处理。删除最后一行清空内容并复位计算层，只有干净空行禁用删除。
- 回车和加号在本行后加同层行。标题「新块」插在整块后，样品间一键切到另一层，分组选其他两层之一。窄窗在标题更多菜单新建。标题换层作用于整块，行内更多菜单仅改本行。移动保留层，整块删除有内容时确认，不连删后续引用。
- 函数菜单读取 `formula_catalog()`。除高级公式外，先按 `across` 限定窗口，再生成分类、字母索引和示例。成员汇总取 `reduces`，含 `count` 在内共 13 项，极值定位单列。普通示例不自动改层。高级公式的三层峰高差示例替换整份公式，已有内容时先确认。
- 「与前一个比」按当前成员顺序求差值、比值或变化率。第一个成员结果缺测，组内比较不跨组，逐成员输出不再接组间计算。
- 样品间计算先选通道和取值方式，再按方法选择实际样品号。汇总使用勾选样品；两个相比只提交比较对象和参考对象，隐藏样品多选并保留原勾选。都与参考比仅从已勾选样品中取参考，取消原参考时选首个已选样品，清空时禁用参考和计算。
- 方法参数根据登记生成。整条曲线和极值位置显示 X。分组、样品间计算及分层公式默认使用通道 0，缺少时使用序号。刷新保留仍可用的选择，包括手动选择的序号。组内多项汇总接组间时须选一项作为输入；逐成员结果禁用组间。保留中间结果只提交当前可用选项。
- 两类计算共用 `ComputeWindow` 的试算、筛选和创建逻辑。右栏先展示后端展开的步骤，再按需显示结果表和未参与的样品。筛选只改变显示。只有对应草稿的试算成功后才能创建。
- `CombineRange` 共享序号、X 范围与核对设置。方法页另有 Y 范围，转换时由后端展开为掩码表达式。X 核对默认关闭，只核对行数；开启后容差与 X 同单位。概况表列出全体和组内核对，支持回填共同范围。关闭核对时只写「行数一致／行数不同」，开启后显示「对齐／未对齐」。
- 核对关闭且用到 X 时，在开关下提示 X 最大差值。只做组内计算取各组内部的最大差值，组间、样品间和公式页取全体最大差值。跳过不可比较项，零值或小于典型点距百万分之一的差值不提示。提示不影响试算与创建。
- 转成步骤在同一窗口切到公式页，保留实际样品、方案、通道和 X。普通计算仅逐样品，样品间支持样品和全部两层，分组支持三层。插入菜单按入口列出样品或分组引用。

## 4. 组件接口（G4.5 定稿）

下面的总表和规则是 2026-11-30 前后端一起定的（讨论过程见 `collab/threads.md`），之后的改动（如 `DatasetItem.source`）已同步进表。
代码以 [`view_types.py`](../../src/plotlib_gui/view_types.py) 为准，读方向在 [`views.py`](../../src/plotlib_gui/views.py)，写方向在 [`forms.py`](../../src/plotlib_gui/forms.py)。

**显示数据、分组和导出**

除明确标为可省的字段外，表中键均必填。组件接收列表的刷新方法可标为 `Sequence[条目类型]`。颜色值 `ColorValue` 为 CSS 颜色名、色号或三个整数的 RGB 列表／元组。线型值 `LineStyleValue` 为标准词或自定义虚线段长的数值列表／元组。读入时保留既有样式表示，样式对象写入冻结请求时将可变序列转成元组。

| 类型 | 字段及类型 | 语义与对应 |
| --- | --- | --- |
| `DatasetOption` | `id: int`、`name: str` | 两个绘图表单共用，对应 `DatasetEntry.id`、`.name`。 |
| `DatasetItem` | 继承 `DatasetOption`，加 `parent: int \| None` 和可选的 `source: str` | `parent` 对导入条目为 `None`，对派生条目为来源编号，找不到父项时显示在顶层。`source` 是悬停时显示的来源，可为多行，首行为来源摘要。删除确认只用首行，同名且同来源摘要时追加数据集编号。 |
| `ChannelItem` | `id: int`、`unit: str` | 样品表、绘图表单、图层列表和通道排序共用。无单位用空字符串。 |
| `SampleItem` | `id: int`、`name: str` | 样品表、柱图表单和编组工作台共用。编号可不连续，名称来自样品通道 0 对应列。 |
| `GroupOptions` | `num: list[int]` 必填。可省 `color: ColorValue`、`linestyle: LineStyleValue`、`marker: str`、`hatch: str` | 组目录读取成员和已知样式。工作台从完整分组配置回填，保留成员次序、自定义字段及样式原值。 |
| `GroupItem` | 继承 `GroupOptions`，加 `name: str` | 组列表和表单共用。组列表读取成员和样式，柱图表单只读组名，曲线图表单只用条目数。 |
| `GroupConfigValues` | `dict[str, GroupOptions]` | 重排和批量编组共用。组名键按预览行序排列，每组至少有 `num`，默认样式键省略。提交信号用 Qt 的 `object` 参数保留字典的插入顺序。 |
| `GroupPlanner` | `planner(samples, *, groups=None, size=None, linestyles=True, names=None) -> GroupConfigValues` | `samples` 和返回的 `num` 使用实际样品号。`groups` 与 `size` 恰填一个。工作台传当前草稿的组名 `names: Sequence[str]` 以续号，旧调用省略此项。输入错误以 `ValueError` 抛出，面板显示异常原文。 |
| `CollectValues` | `folder: str`、`file_type: str`、`skip_lines: int`、`channels: list[tuple[str, int]]`、`output: str` | 通道由标签和从 1 开始的源列号组成，顺序即输出列顺序。配置 JSON 对应 `file_type`、`skip_lines`、`channels` 三项。 |
| `ResultItem` | `id: int`、`title: str`、`dataset: int`、`figures: list[ResultFigureItem]`；可省 `dataset_name: str`、`detail_label: str`、`custom_name: str \| None`、`removed_count: int` | 批次行的数据集名称、副标签、自定义名称和当前分图方式下可恢复的已删除图数。旧载荷仍可回填，`title` 保留为可读标题及无障碍文本。 |
| `ResultFigureItem` | `key: int \| str \| None`、`title: str`、`window_state: Literal["visible", "hidden", "closed"]`、`active: bool`；可省 `custom_name: str \| None`、`default_title: str` | Matplotlib 使用真实图键，Plotly 每批一条「全部页」，GUI 用 `None` 标识。只有可见窗口可以激活。自定义名和默认标题分别供改名框回填和占位。 |
| `PreviewColumnItem` | `sample: int`、`channel: int`、`title: str`；可省 `sample_name: str`、`unit: str`、`channel_label: str`、`channel_source: str` | 对应 `DataSet` 中实际存在的列。面板可为表头、筛选项和提示补充 `channel_label`，缺省时沿用单位。`channel_source` 补充筛选项和提示中的源通道说明。 |
| `ExportValues` | `scope`、`format`、`dpi: int \| None`、`folder: str`、`name: str`、`root: str \| None`、`subfolders: dict[int, str \| None]`、`prefix: str`、`suffix: str` | `name` 仅单图使用，PNG 提供 DPI。整组与多选可设置前后缀；总文件夹为 `None` 时直接用保存位置，单批的子文件夹为 `None` 时直接写入其父目录。 |
| `ExportBatchItem` | `id: int`、`title: str`、`folder_name: str` | 批次编号、完整可读标题、子文件夹默认名；包括单批，按目录顺序回填。 |
| `ExportPlanValues` | `folder: str`、`files: list[ExportFileItem]`、`new_folders: list[str]`、`issue: str \| None` | 每个 `ExportFileItem` 含相对目标 `path: str` 与同名文件标志 `exists: bool`。新建文件夹相对保存位置，保存位置本身要新建时可给绝对路径；`issue` 为提示给用户的阻断原因。 |

G4.5b 定义窗口状态三态，G4.5f 接入隐藏窗口及其目录显示。最小化后仍有标题栏的窗口按可见处理。G4.5e 将结果目录导出信号改为 `export_requested(batch_id, scope, key)`。批次行发 `(batch_id, "batch", None)`，Plotly「全部页」的图形行发 `(batch_id, "figure", None)`。Plotly 的 `Batch.figures` 保存库返回的页键。接线层按批次处理「全部页」，用 `(batch_id, key)` 管理窗口与激活状态。显示标题由 GUI 文案库和数据名称组合，目录按标识符定位。[结果目录](../../src/plotlib_gui/panels/catalog.py#L296) · [库的结果键](../../src/plotlib/plotter.py#L193)

**重排与收集**

- `DataSetList.reorder_requested(dataset_id)` 按右键条目的编号发出。`ReorderDialog` 接收 `set_dataset(dataset_id, name)`、`set_samples(samples)`、`set_natural_order(order)` 和 `set_group_planner(planner)`。`submit_requested(dataset_id, samples, groups)` 声明为 `Signal(int, list, object)`，样品顺序与分组成员均使用父数据集样品号。接线可用 `set_preview_source(columns, row_count, read_value)` 传入数值预览的列和读取回调。
- `MainWindow.collect_requested()` 打开 `CollectWizard`。向导发出 `submit_requested(values)`、`save_config_requested(path, values)` 和 `load_config_requested(path)`。接线读取配置后调用 `set_config_values(file_type, skip_lines, channels)`，保留向导中的目录和输出路径。
- 接线收到提交后执行操作，成功才调用 `accept()`。失败时保留当前窗口和草稿。 [接口确认](../collab/threads/2026-12-02.md#2026-12-02--预处理工具整合--前端--确认第-3-期接口)

### 统一编组工作台 R6

- `GroupWorkbenchDialog` 复用重排组件的候选顺序、批量划分和样品数值预览。接线层设置目标数据集、样品、自然顺序、编组回调和预览数据，再用 `set_scheme(name)` 绑定方案，`set_groups(config: GroupConfigValues)` 回填该方案的有序完整配置。右上角同时显示数据集和方案，待创建时显示「新建分组方案」。重新载入后清除草稿修改状态，优先保留当前组选中项。
- `select_group(name: str | None)` 定位已有组并勾选它的成员。传 `None` 时进入新建，聚焦候选列表；无分组时默认全部取消勾选，有分组时勾选未分组样品。同一工作台载入时切组保留整份草稿。
- 「添加为新组」按列表顺序使用所有勾选样品。添加成功后清除全部勾选，保留新组成员的深蓝色多行选区，便于接着勾选下一组。定位已有组或选择「仅勾选未分组」后，列表滚动到首个勾选样品并高亮。工作台的「查看数值…」默认查看全部勾选样品和通道，清除勾选后回退至当前高亮样品。可以在打开的数值窗口中继续选择其他样品。
- `has_changes() -> bool` 检查有序分组配置是否变动。`confirm_discard() -> bool` 在有改动时询问是否放弃，调用方负责换绑。用户关窗或按 Esc 时也沿用这一确认。绑定的数据集被删时，接线层先调用 `set_dataset(None, "")` 清空绑定，再关闭窗口。
- `save_scheme_requested(dataset_id, scheme, config)` 采用 `Signal(int, object, object)`，发送方案名或 `None` 和按表格行序排列的完整配置。首次保存成功后接线绑定新方案并回读底稿；保存失败时保留草稿。
- `GroupList.set_samples(samples: Sequence[SampleItem])` 在 `set_schemes(dataset_id, schemes)` 之后调用，给摘要补全样品名。查看数值发出 `scheme_group_values_requested(dataset_id, scheme, names)`，编辑和删除也携带所属方案名。
- `DataPreview.set_selected_samples(ids: Iterable[int])` 在列元数据回填后使用，勾选指定样品及全部通道。样品编号按当前数据集中的可用项过滤。

**绘图表单与嵌套样式**

表单的 `values()`、`plot_requested`、`set_values()` 和画廊使用同一套完整外层键。接线层有适用的上次成功设置时，回填 `forms.py` 转出的值；首次打开则传入按库默认值和可用通道计算的完整初值。回填时屏蔽所写入的子控件信号，完成后刷新一次控件状态。

嵌套样式允许省略字段。初始化草稿可以是空字典，`PlotStyleButton.values()` 会按后端和轴可用性筛掉部分键，柱图的外观也没有 `lines`。这些样式字典用 `TypedDict(total=False)` 表达，省略与显式 `None` 都表示由下一层选默认。颜色条作为例外始终给出完整的四个键，其中的 `title=None` 和 `title=""` 各有独立含义。

| 类型 | 字段及类型 | 语义与对应 |
| --- | --- | --- |
| `ScatterMapValues` | `color: int \| None`、`size: int \| None`、`size_range: list[float]` | 两个通道键各自可空，范围恰好两个数，单位为磅。转为 `ScatterMap` 的范围元组。 |
| `LayerValues` | `x: int \| None`、`y: int \| None`、`kind: str`、`side: str`、`neglog_x: bool`、`neglog_y: bool`、`mapping: ScatterMapValues \| None`，可省 `id: str \| None` | 通道的 `None` 沿用全局通道。`mapping=None` 表示没有映射。层序原样转为 `CurveRequest.layers`。表单回传既有图层标识，重排时标识随图层移动。缺省或 `None` 表示待 Session 分配，接线随 D04 接入。 |
| `ColorbarValues` | `cmap: str \| None`、`limits: list[float \| None]`、`scale: str \| None`、`title: str \| None` | 范围恰好两端，端点空表示自动。两端都空可统一转为 `ColorbarStyle.limits=None`。标题的 `None` 自动取列标题，空字符串隐藏标题。无颜色映射时仍保存设置，绘图翻译按现有规则忽略该设置。 |
| `AxisValues` | 可省 `scale: str \| None`、`limits: list[float \| None] \| None`、`format: str \| None`、`scaler: float \| None`、`color: ColorValue \| None` | 对应 `AxisStyle`。范围恰好两端，某端为 `None` 表示自动，两端都空按无范围覆盖处理。 |
| `LineValues` | 可省 `width: float \| None`、`linestyle: LineStyleValue \| None`、`marker: str \| None`、`marker_size: float \| None`、`marker_color: ColorValue \| None` | 对应折线外观的 `LineStyle`，`LineEditValues` 继承。缺省或 `None` 沿用下层设置，生效样式无独立标记颜色时跟随线色。折线以 `"none"` 显式关闭标记。 |
| `FrameValues` | 可省 `width: float \| None`、`top: bool \| None`、`right: bool \| None` | 对应 `FrameStyle`。 |
| `LegendValues` | 可省 `position: str \| None`、`font_size: float \| None`、`frame: bool \| None`、`draggable: bool \| None` | 对应 `LegendStyle`。 |
| `TickValues` | 可省 `direction`、`label_font`、`minor_labels`、`minor_label_font`（`str \| None`），`minor`（`bool \| None`），`length`、`width`、`minor_length`、`minor_width`、`label_size`、`label_pad`、`minor_label_size`、`minor_label_pad`（`float \| None`） | 对应 `TickStyle`。 |
| `AppearanceValues` | 可省 `font_family: str \| list[str] \| None`、`font_weight`、`cmap`（`str \| None`），`font_size`、`plotrange`（`int \| None`），`dpi: float \| None`、`figsize: list[float \| None] \| None`、`lines: LineValues`、`frame: FrameValues`、`legend: LegendValues`、`ticks: TickValues` | 对应 `PlotAppearanceSettings`。字体留空由库选择默认字体与回退，单字体可用字符串，多字体按回退顺序给列表。字号、字重和 DPI 留空时取库默认。`figsize` 非空须为完整的宽高两值才可应用。 |
| `PlotStyleValues` | `plot_appearance: AppearanceValues`、`y_axis: AxisValues` | 柱图外观与坐标轴。 |
| `CurvePlotStyleValues` | 继承 `PlotStyleValues`，加 `x_axis: AxisValues`、`y2_axis: AxisValues` | 曲线图外观与坐标轴。无右轴图层时仍随请求提交当前后端可用的右轴设置，绘图翻译在右轴存在时应用。 |
| `CurveFormValues` | 继承 `CurvePlotStyleValues`，加 `dataset: int \| None`、`backend: str`、`legend_title: str \| None`、`by: str`、`merge_groups: bool`、`layers: list[LayerValues]`、`colorbar: ColorbarValues`，可省 `accumulate: bool` | `dataset` 转 `dataset_id`，`None` 表示界面尚未选择，不能转成已提交请求。分图方式为按组时才提交合并。图例用 `"auto"`、`None` 和自定义文字区分。`accumulate` 缺省按 `False`，仅在 Plotly 曲线结果应用，随配方保存。 [Plotly 滑块累积](gui_plan.md#plotly-滑块累积已交付) |
| `BarStyleValues` | 可省 `color`、`edge_color`、`error_color`（`ColorValue`），`edge_width`、`error_width`、`capsize`（`float`），`hatch: str` | 对应 `BarStyle`，只提交已设置的字段。 |
| `BarSeriesStyleEntry` | `tuple[int \| str, BarStyleValues]` | 两项成对，明确区分系列键与样式。建议把现有内部的二元素列表改为元组，外层仍为列表。已用 PySide6 实测 `Signal(dict)` 保留内层元组和键类型。样品／通道用整数，分组用字符串。 |
| `BarFormValues` | 继承 `PlotStyleValues`，加 `dataset: int \| None`、`backend: str`、`legend_title: str \| None`、`channels: list[int]`、`x: str`、`series: str`、`reduce: str \| None`、`errors: str \| None`、`mode: str`、`width: float`、`styles: list[BarSeriesStyleEntry]` | 对应 `BarRequest`。`reduce=None` 表示不汇总，`errors=None` 表示无误差棒。通道顺序原样传递，样式只提交当前系列，系列键跟所选维度一致。 |

按现有行为区分两种验收。纯转换用 GUI 可表达的规范化请求做 `Request → Values → Request`，检查等价设置，包括自定义颜色、样式默认值和系列键类型。实际 Qt 表单的往返检查提交给当前后端的有效设置，并另测切回原后端或重新启用右轴后能恢复窗口草稿。Plotly 下滤掉不支持的倍率、轴刻度选项、图例可拖动和次刻度独立字体等字段。库的 Python 回调型汇总等超出 GUI 字段范围的设置，需要在反向转换时明确报出，避免静默改成其他绘图设置。

**转换规则（`forms.py`）**

- `Request → Values` 产出规范形式：样式对象里为 `None` 的字段省略；颜色、线型的 tuple 转成 list；`limits` 为 `None` 时写成 `[None, None]`（颜色条）或省略（坐标轴）。
- `Values → Request` 把省略和 `None` 同样处理；list 转回 tuple；两端都空的 `limits` 转成 `None`。所以「规范化请求」往返后完全相等，`Values` 一侧往返也逐键相等。
- 顶层可省的 `CurveFormValues.accumulate`：省略按 `False` 处理；`Request → Values` 总是写出这个键（2026-12-01）。
- 超出 GUI 字段范围的设置在反向转换时报 `ValueError`，不静默丢弃。目前有两种：`LineStyle.color`（界面不开放）和回调型 `reduce`。
- 正向转换时 `dataset` 为 `None`、`figsize` 只填了一边，都报 `ValueError`，由接线层弹窗。表单最好在这两种情况下先禁用「绘制」，`forms.py` 是兜底。
- 选项值标 `str`，转成请求时由 `forms.py` 用库的 `Literal`（`typing.get_args`）检查，不合法报 `ValueError`，不在 GUI 里另抄一份选项表。
- 计算表单（D06，2026-12-08）：`compute_request` 把 `ComputeFormValues` 转成 `ComputeRequest`，list 转成 tuple，`params` 按填写顺序存成 `(参数名, 值)` 对；`step.kind` 不是 `operation`、`formula` 或 `formula_rows` 时报 `ValueError`。`compute_values` 反向转换，两个方向往返完全相等。公式（L48a，2026-12-08）：单式 `each` 转成 `FormulaStep.each`（不用 `y` 时表单不带这个键、请求为 None）；分行的 `rows`、`outputs`、`each` 按原顺序转成 `FormulaRowsStep` 的元组，`each=None` 原样保留。参数值本身由库在试算时检查。
- 分层公式与成套方法（D47，2026-12-25）：`rows` 的第三项「层」写没写都原样保留。`CombineComputeValues` 转成 `CombineStep`，各段方法存成 `(方法名, ((参数名, 值), …))`，多选参数转成元组。`x`、`group_scheme` 省略按 `None` 处理，反向转换时有值才写。请求里的分组成员快照不进表单，重新提交时按方案当时的成员计算。`range` 两端都没填时按不限处理；`x_tolerance` 为 `None` 是不核对 X，0 是只放过舍入误差；`scope` 省略时不限制公式写法。

**定稿补充**

同意保留无右轴图层时的 `y2_axis`，已同步到上方总表和组件约定。实测 `build_plotter()` 在没有右轴图层时正确绘制单轴图，加入右侧图层后会应用保存的范围。前端按定稿调整 `PlotStyleButton.values()`，Plotly 不支持的字段继续按现有规则过滤。验收覆盖无右轴提交、重新回填和恢复右轴后的范围。

转换实现补充两点。逐键往返比较针对规范化后的载荷。读取 `type Name = Literal[...]` 定义的选项时，先解包别名的 `.__value__` 再调用 `get_args()`。柱图的 `Reduction` 只取其中的字符串 `Literal` 分支，沿用库的选项来源。其余分工按上面的复核执行，教学安排在接口定稿之后。

### D04 批次与单图编辑

本节约定新窗口和接线层之间的数据。现有绘图表单入口与提交信号继续使用。编辑目标携带 Session 读取时的批次 `revision`，独立图还携带 `FigureRefValues`。 [确认帖](../collab/threads/2026-12-06.md#d04-backend-window-contract-reply)

| 类型 | 内容与约定 |
| --- | --- |
| `BatchEditTargetValues`、`FigureEditTargetValues` | `batch_id`、`revision`。单图另带 `ref`，其中 `kind` 为 `all`、`group`、`merged`、`sample`、`bars` 之一，`key` 为图的真实键。 |
| `BatchEditViewValues` | 按 `kind` 分为 `curve` 和 `bar` 两类，分别回填完整 `CurveFormValues` 和 `BarFormValues`。`data` 包含固定数据集的名称、样品、通道与绘图时的分组快照，`can_undo` 指明是否已有批次改动。 |
| `BatchEditSubmitValues` | 批次目标、`kind`、完整 `form`。现有图层随表单回传原 `id`，新增图层省略 `id`。 |
| `FigureEditViewValues` | 单图目标、`can_undo`、`figure`、`members`、`curves`、`bars`、`options`。显示值用 `EditFieldValues` 表示，含有效 `value` 和是否有单图覆盖的 `edited`。按图能力提供右轴、色条和柱图专用字段。 |
| `FigureEditOptions` | `backend`、候选 `samples`、可编辑 `axes`、`colorbar` 是否可编辑、`layer_count`、`scatter_mapping`。映射标记按图层标识返回，颜色映射禁用颜色并要求实心，大小映射禁用直径。 |
| `FigureEditSubmitValues` | 单图目标及 `patch`。补丁可包含整图和部分目标的变更，成员以 `sample` 标识，曲线以 `(sample, layer)` 标识，柱系列以 `(series, key)` 标识。样品行数为正整数 `N` 或从零开始的半开区间。 |
| `EditIssueValues` | `ref`、`target`、`fields`、`code`，可附从零开始的 `queue_index` 和本地化参数 `values`。图已消失时用 `target=("figure",)` 和 `code="figure_missing"`。 |
| `BatchEditConflictValues`、`PageMismatchValues` | 批次待确认时回 `confirmation` 和 `issues`，接线层把接受或取消交给 Session。单图保存后若累积合成失败，另回 `pages` 和 `fields`，供「全部页」展示。 |

单图补丁用缺键表达保持现状，`None` 清除整个字段的单图覆盖，`""` 隐藏标题或图例。样式字典只交改过的键。单图 `AxisEditValues.limits` 为二元组，`(None, None)` 明确表示自动范围，与现有批次轴表单的缺省规则独立。`AxisEditStateValues.range_mode` 按单图覆盖回 `inherit`、`auto` 或 `manual`，有效轴值由批次设置叠加单图设置。清除轴覆盖传整个轴字段为 `None`，也会还原该轴的其余覆盖。

批次应用、撤销和恢复共用预检。确认时使用同一候选，取消或版本过期由 Session 释放候选。批次与单图撤销独立，跳过项继续留在原单图队列。硬错误保留窗口草稿。成功时回传带新 `revision` 的窗口值。

| 接线入口 | 方法和信号 |
| --- | --- |
| `ResultTree` | 接好 `edit_batch_requested(batch_id)` 和 `edit_figure_requested(batch_id, key)` 后调用 `set_editing_enabled(True)`。`key=None` 表示打开选页窗口。 |
| `CurvePlotForm`、`BarPlotForm` | `set_batch_view(view)` 回填进入批次编辑模式。`apply_requested` 传 `BatchEditSubmitValues`，`undo_requested`、`restore_requested` 传 `BatchEditTargetValues`。编辑成功后再调用 `set_batch_view(view)` 更新版本和按钮状态。 |
| `FigureEditDialog` | `FigureEditDialog(view, parent)` 打开，`set_view(view)` 成功后回填。`apply_requested` 传 `FigureEditSubmitValues`，`undo_requested`、`restore_requested` 传 `FigureEditTargetValues`。`show_issue(issue)` 保留草稿并定位错误。 |
| `FigureWindow` | `edit_requested(window_id)` 沿用窗口内部编号。接好后调用 `set_editing_enabled(True, choose_page=…)`；画布和画布留白的双击由接线层判定，再调用 `request_edit()`。`set_page_mismatch(mismatch)` 展示累积画面过时说明并提供 `open_page_requested(window_id)`，成功刷新后传 `None` 清除提示。 |
| `BatchEditConflictDialog`、`FigurePageDialog` | 前者 `BatchEditConflictDialog(conflict, parent, titles=...)` 展示跳过项，接受或取消后仍由接线使用原 `confirmation`。后者 `FigurePageDialog(pages, parent, initial_key=..., for_edit=...)` 接收真实页键与标题，按顺序显示；接受时通过 `selected_key()` 取键。 |

### D31 界面精修

单图编辑窗默认 `620×520`、最小 `560×460`。单图外观的主刻度与次刻度分别显示，回填和提交共用 `AppearanceValues.ticks`。批次外观仍在同一页显示两栏。

折线外观和单条折线编辑都提供标记颜色与「无」标记。选「无」时保留大小和颜色草稿，暂时禁用这两个控件。单条折线的「保持组设置」继续清除该曲线的整组样式覆盖。散点曲线表单只提供可见标记。编组工作台的「无」附有散点默认标记提示。

C2 目录接线已完成。批量窗口键 `ResultWindowKey` 为 `(batch_id, figure_key)`，`figure_key=None` 表示 Plotly 的「全部页」。目录选中项展开后按目录顺序去重。图窗和编辑页的 C3 已接线，已通过第三方复验与用户验收。 [D31 验收归档](gui_plan.md#d31-detail) · [C3 接线交付](../collab/threads/2026-12-07.md#gui-refine-backend-step5b)

| 组件 | 新增方法或信号 |
| --- | --- |
| `DataSetList` | `delete_many_requested(list)` 发送数据集编号。 |
| `GroupList` | `values_many_requested(int, list)`、`delete_many_requested(int, list)` 分别传活动数据集编号和有序组名列表。 |
| `ResultTree` | `open_many_requested(list)`、`hide_many_requested(list)`、`close_many_requested(list)` 发送窗口键列表，单图关闭也发送仅含该图键的列表。`delete_batches_requested(list)` 发送批次编号列表。`export_many_requested(object)` 发送批量导出请求，载荷 `ResultExportSelection` 含 `scope`（`"batch"` 或 `"figure"`）和 `targets`（有序窗口键列表），由导出接线处理。 |
| `ResultTree`（D45） | `rename_batch_requested(int, object)` 与 `rename_figure_requested(int, object, object)` 传批次号、可选图键及别名，别名为 `None` 时恢复默认。`delete_figures_requested(list)` 传目录顺序去重后的窗口键；`restore_figures_requested(int)` 传批次号。 |
| `FigureWindow` | `set_batch_tag(tag)` 与 `setWindowTitle(title)` 独立回填，`title` 只传纯图名。宿主在初始尺寸确定后调用 `remember_default_size()`，原位刷新继续使用该基准。`zoom_by(factor)` 与 `reset_size()` 供菜单和快捷键共用。多页合成窗口的 `set_edit_sections(sections)` 传空序列。图窗用内部编号发出 `edit_section_requested(window_id, section)`、`hide_requested(window_id)`、`export_requested(window_id)`，由宿主转成窗口键，导出交由 D05 的正式导出接线。 |
| `FigureEditDialog` | `select_section(section)` 切换已有草稿的页面。公共大类为 `page`、`axes`、`appearance`，曲线图追加 `members`、`curves`，柱图追加 `bars`。缺少对应页时静默忽略。 |

组配置的标记可用 `"none"`，绘制折线时关闭标记，投影到散点时使用默认标记。显式散点样式沿用原标记集合。编组工作台随 U9 开放「无」并显示提示。

### D32 多分组方案接口

- `GroupSchemeItem` 包含方案名 `name` 和有序组条目 `groups`。组目录通过 `GroupList.set_schemes(dataset_id, schemes)` 启用两级树，`current_scheme()` 取焦点所属方案，`select_scheme(name)` 展开并定位方案。组动作带方案名，两个方案里的同名组分别处理。
- 顶部菜单、快捷栏和数据集右键的「新建分组」直接打开编组工作台，保留当前目录页。优先沿用选中的方案，其次使用第一套。没有方案时，`new_group_in_scheme_requested(int, object)` 的第二项传 `None`，首次成功保存才创建方案。组页内的「新建分组」在选中方案或其子组后启用。
- `GroupWorkbenchDialog` 先接收数据集，再用 `set_scheme(name)` 绑定方案。保存通过 `save_scheme_requested` 发送数据集编号、方案名和完整配置。方案名为 `None` 时，接线在首次保存时创建方案。同一数据集下更新绑定名保留草稿。
- `CurvePlotForm.set_group_schemes(schemes)` 更新分图选项，`BarPlotForm.set_group_schemes(schemes)` 更新 X 轴与系列选项。按方案绘图时，载荷保留原有 `group` 维度并携带 `group_scheme`。方案被移除后保留禁用项，直到用户另选；柱图系列的草稿按数据集、维度和方案保存。
- 批次表单通过 `set_batch_view` 使用 `data.group_scheme` 和 `data.groups`。有方案名时只显示该批次锁定的方案；没有方案名时隐藏分组选项。批次表单忽略实时目录刷新。

动作签名与后端接法见 [D32 接口交付](../collab/threads/2026-12-07.md#group-schemes-frontend-contract-delivery)与[表单交付](../collab/threads/2026-12-07.md#group-schemes-frontend-step4)。

### D33 数据集目录与样品动作

- `DatasetItem.samples` 可省，元素为 `SampleItem`。界面保留列表顺序，操作用实际样品号。
- `samples_preview_requested(int, list)`、`samples_group_requested(int, list)` 和 `samples_derive_requested(int, list)` 分别请求预览、编组和派生。第一个参数是所属数据集编号，第二个是按目录顺序去重的样品号。
- 回填对话框样品后，`ReorderDialog.preselect_samples(ids)` 按传入顺序排出所选样品，`GroupWorkbenchDialog.preselect_samples(ids)` 只更新勾选与定位，保留已有样品及组内成员顺序。

### D06 计算窗口载荷

| 类型 | 方向 | 字段与行为 |
| --- | --- | --- |
| `ComputeFormValues` | 面板 → 接线 | `dataset` 是绑定的数据集编号；`samples=None` 表示全部样品，列表按所选顺序传递。预览和创建使用同一份载荷。标题为 `None` 时自动生成，为 `''` 时显式清空。 |
| `OperationComputeValues` | 表单的 `step` | `kind='operation'`，传登记名、原通道号列表、X 来源及参数。通道顺序原样传递。`x` 为原通道号、`'index'`（各样品从 0 起的行序号）或 `None`（算子无需 X）。 |
| `FormulaComputeValues` | 表单的 `step` | `kind='formula'`，传 `text` 原文。使用 `y` 时另传有序的 `each` 通道列表。 |
| `FormulaRowsComputeValues` | 表单的 `step` | `kind='formula_rows'`，传有序的 `rows`（变量与表达式原文）、输出变量列表 `outputs` 和套用通道 `each`。不用 `y` 时 `each=None`。 |
| `FormulaRows` | 公式行 | `(变量, 表达式)` 或 `(变量, 表达式, 层)`。层为 `sample`、`group` 或 `all`，省略时按样品计算。 |
| `CombineComputeValues` | 表单的 `step` | `kind='combine'`，传 `channels`、`value` 和方法设置。样品间用 `among`，分组用 `within` 和可选的 `between`。每段为 `name` 与 `params`，未用方法为 `None`。多项汇总用 `feed` 选取输入，`keep` 记录中间结果。 |
| 分层计算附加字段 | 表单与视图投影 | `ComputeFormValues` 可带 `x`、`group_scheme`、`scope`、`range` 和 `x_tolerance`。试算可带 `layer`、未参与的 `omitted` 和 Y 范围内无匹配点的 `outside`。 |
| `XCheckValues`、`XOverviewValues` | 面板 ↔ 接线 | 概况请求带数据集、样品、方案、X、范围和容差。返回样品行数、X 边界、典型点距、与首样品及组内首样品的差值和核对状态、共同范围。 |
| `ComputeOperationItem` | 视图投影 → 面板 | 按登记顺序提供 `name`、`needs_x`、`mode` 和 `parameters`。参数项含名称及可省的默认值，缺少默认值表示必填，显式 `None` 表示默认值为空。可用 `parts` 按登记顺序提供多个结果部分的名字，窗口为各部分保留自动标题。 |
| `FormulaCheckValues` | 视图投影 → 面板 | `ok` 表示公式可用于当前范围。语法出错给出 `diagnostic` 的错误键、文案和可选字符范围；解析通过后提供引用的原通道号、各样品缺少的通道及可用时的自动列标题。 |
| `ComputePreviewValues` | 视图投影 → 面板 | `columns` 复用预览表头并用 `is_result` 标记结果列。数值 `rows` 取完整计算的前若干行，`row_count` 为完整表格行数，`nonfinite` 记录各样品的非有限结果行数。`resampled` 为可省的 `list[ComputeResampledItem]`，每项含样品 `id`、`name` 和已临时插值的源 `channels: list[int]`。公式和未重采样的计算填空列表。结果列可省 `source_channel: int`，表示从直接父数据集查到的源通道号。 |
| `ComputePreviewValues.gaps` | 视图投影 → 计算窗口 | 可省的 `list[ComputeGapItem]`，每项含样品 `id`、`name` 与 `channels: list[ComputeGapChannelItem]`。通道项含 `channel: int` 和 `count: int`，分别表示源通道号与内部缺测行数。没有中间缺测时填空列表。 |
| `ComputePreviewValues.offsets` | 视图投影 → 计算窗口 | 裁行时提供 `list[ComputeOffsetItem]`，每项含样品 `id`、`name` 和 `value: float \| None`。`None` 表示缺少起始点偏移，该样品保留零行。 |
| `PointSourceItem` | 视图投影 → `ComputeDialog.set_point_sources` | 继承 `DatasetOption`，加 `channels: list[int]`，表示可用点结果及其原始通道号。 |
| `ComputeDialog.set_slice_values(step)` | 接线 → 计算窗口 | 回填 `name='slice_x'` 的步骤，包括 X、选列顺序和裁行参数。先加载算子清单与当前数据集。 |

- 内置计算的通道选项复用 `ChannelItem`，按所选样品的共同可用通道提供。公式的 `cN` 始终使用原通道号。
- 公式检查的 `start`、`end` 是相对于原输入的零基字符偏移，包含起点、不含终点。无法定位时两者为 `None`。缺通道用样品编号、名称及缺失通道号列表返回。
- 追加模式显示原列和新增列。提取模式显示结果列，源行与结果行无需一一对应。预览只截取展示行数，非有限值统计基于完整结果。
- 每次预览记录当时的表单值。影响结果的设置改动后，界面清除旧预览的确认状态。提交使用确认过的设置，Session 按该设置重算并登记。

接口依据见 [Session 定稿](../collab/threads/2026-12-08.md#d06-session-proposal)。

- 接线通过 `set_source(dataset, samples, channels, selected_samples=...)` 绑定数据集和有序选区，通过 `set_operations(items)` 提供计算清单。未指定选区时按全部样品处理。
- `DataSetList.compute_requested(int)` 对右键数据集请求计算。`samples_compute_requested(int, list)` 仅对同一数据集中的纯样品选区启用，传所属数据集编号和按目录顺序去重的样品号。
- `combine_requested(str)` 传 `among` 或 `group`。接线先用 `set_methods` 传方法登记，再用 `set_source` 传数据集、样品、通道和方案。窗口发 `formula_requested(values)`，接线回填 `set_formula(values, rows, outputs, layer)` 或 `set_formula_error(values, message)`。「转成步骤」在当前窗口回填已展开的行和输出并切换页签。
- 分层检查用 `layered_check_requested(values)`，接线回填 `set_layered_check(values, check)`。单式跨样品引用使用空变量名和空输出列表。
- `x_check_requested(values)` 独立于方法和通道勾选。接线回填 `set_x_overview(values, overview)` 或 `set_x_overview_error(values, message)`，过期返回直接忽略。
- 主窗口「分析」菜单的 `compute_data` 与 `compute_formula` 发出 `compute_requested(str)`，载荷分别为 `operation` 和 `formula`。快捷栏共用 `compute_formula`，另由 `compute_normalize` 与 `compute_smooth` 发出 `compute_operation_requested(str)`，载荷分别为 `normalize` 和 `smooth`。
- 打开计算窗口时先回填算子和来源，再用 `set_mode(mode)` 选择页签。快捷算子通过 `set_operation(name)` 预选已登记的算子。已填写的参数保留，未登记的名称忽略，页签由 `set_mode` 决定。
- 父数据集改名时，`set_dataset_name(name)` 只更新显示名称，保留样品范围、通道勾选、公式草稿和已确认的预览。
- `formula_check_requested(int, object, str)` 传数据集编号、样品号列表或 `None`、公式原文。接线用 `set_formula_check(text, check)` 回填即时检查。
- `formula_rows_check_requested(int, object, object, object)` 传数据集编号、样品号列表或 `None`、有序公式行、输出变量列表。接线用 `set_formula_rows_check(rows, outputs, check)` 回填，两种检查都可返回 `uses_y`，分行解析成功时可返回有序的 `variables`。分行诊断的 `row` 从 1 起算，`field` 用于定位变量、公式或输出栏，字符偏移相对于对应输入框。 [接线约定](../collab/threads/2026-12-08.md#l48a-frontend-formula-contract)
- `preview_requested(object)` 与 `create_requested(object)` 均传 `ComputeFormValues`。接线用 `set_preview(values, preview)` 回填同一份设置的试算结果，可用 `set_busy(bool)` 管理操作中状态。创建成功后由接线关闭窗口并定位子数据集。
- 预览中补齐的空格显示「—」，实际计算得到的 NaN 显示「NaN」。紧凑表格数值保留 9 位有效数字，悬停可查完整值。首次显示时定位到第一列计算结果。

### D36 滤波与起始点检测接口

| 接口 | 方向 | 字段与行为 |
| --- | --- | --- |
| `ComputeParameterValue` | 面板 → 接线 | 带通 `cutoff` 为 `[下限, 上限]`。`slice_x` 的 `span` 为 `[起, 止]`，端点可省为 `None`，整项为 `None` 时取全量。`align` 为布尔值。`offset` 为数值、`OffsetFromPoints` 或 `OffsetBySample`。 |
| `OffsetFromPoints` | 面板 → 接线 | `kind='points'`、`dataset: int` 和 `channel: int`，引用点结果数据集与其源通道。 |
| `OffsetBySample` | 接线 ↔ `ComputeDialog.set_slice_values` | `kind='by_sample'` 和 `values`，每项为 `[样品号, 偏移或 None]`，`None` 对应未检出。可省的 `source: OffsetFromPoints` 保存用于展示的点结果和源通道。重开设置时一并回带，计算使用 `values`。 |
| `resample` 计算参数 | 面板 → 接线 | `OperationComputeValues.name='resample'`，`params` 传 `method`、`span`、`step` 和 `n`。`method` 为 `'linear'` 或 `'bin'`，`span` 允许一侧留空。`step` 和 `n` 至多一个有值，都为 `None` 时由库自动选网格。 |
| `OnsetDiagnosisValues` | 视图投影 → 面板 | `algorithm`、`feature_kind` 标示判定过程。`x`、`y`、`feature` 共用网格，保留源行序；特征的 NaN 留白。`resampled` 基于 X、Y 均有效的点。`quiet` 按 X 值升序；`level`、`band`、`detected`、`onset` 缺失用 `None`，阈值带单侧缺失也用 `None`。 |
| `OnsetDiagnosisErrorValues` | 接线 → 面板 | `key` 为错误键，`message` 为当前语言的完整提示，`field` 为参数键（通道字段可用 `x`、`channels`），未知位置为 `None`。 |

- 独立寻峰窗口的绿色虚线控制全局 X 范围，左键拖动、释放提交，范围外保留灰色曲线。蓝色积分线只调整选中的峰。「恢复默认」保留 X、Y 通道，重置共用设置。「恢复自动结果」只作用于当前样品。
- `MainWindow.peaks_requested()` 请求分析当前数据集。动作键为 `peaks`，默认禁用，由接线层随数据集选择启停。
- `GroupList.peaks_groups_requested(dataset_id, scheme, names)` 请求分析同一方案下选中的组，组名按目录顺序传递。方案节点、混选和跨方案选择不提供此入口。
- `MainWindow.onset_requested()` 请求为目录当前数据集打开 `panels.onset.OnsetDialog`。动作键为 `onset`，随数据集启停。对话框用于诊断预览和创建子数据集，可与其他计算窗口一样按父数据集追踪关闭、改名。
- `set_source(dataset, samples, channels, selected_samples=...)` 绑定来源，与 `ComputeDialog` 的签名一致。页内切换批量样品时，`scope_changed(int, object)` 发送数据集编号及样品号列表或 `None`，接线同步调用 `set_channels(channels)` 回填该范围的共同通道。空范围的面板自行清空通道。
- `diagnosis_requested(object)` 发送 `ComputeFormValues`，`step.name` 为 `onset`，只给当前一个样品和一个 Y 通道，`x` 可为原通道号或 `'index'`。`set_diagnosis(values, diagnosis)` 或 `set_diagnosis_error(values, error)` 回填原请求和结果。页面对照当前诊断请求，未检出作为正常结果显示。
- `preview_requested`、`create_requested`、`set_preview(values, preview)`、`set_busy(bool)`、`set_dataset_name(name)` 与计算窗口一致。批量试算和创建使用所选范围，诊断对象只影响图；两种请求的算法和参数取自同一份草稿。

<a id="d39-数据集处理窗口载荷"></a>
<a id="d40-统一数据集工作台载荷与接口p0-已登记"></a>

### 统一数据集工作台载荷与接口

`EditDatasetDialog` 统一处理锁定预览、表格编辑和草稿处理，接线按需创建 `DatasetDraft`。窗口内部共用 `EditTablePanel`，通过 `ContextToolbar` 切换筛选和编辑页，左侧处理区可开合及拖动调宽。D39 专用预览与双套编辑、表单模式已清理；历史接口原文见 [旧窗口归档](gui_log/2026-12-20.md#d39-legacy-contract-archive)。现行载荷如下。

D45 P1b～P1c 中，内部 `EditTablePanel.set_table(table, *, table_type="output")` 按类型建立编辑模型。工作台根据 `EditDraftState.table_type` 传入实际类型，接线沿用 `set_table(table)`。严格数据集保护全部五行元数据及物理列结构，公式栏、格编辑、剪切、清空、局部粘贴及列命令同步保护，受保护表头采用浅灰底色和转换引导。输出表模型仅保护两行来源，解锁后可编辑前三行元数据及增删列。局部粘贴涉及保护行或在数据集下需要扩列时整次拒绝，数据区行编辑、整表复制及粘贴保留。转换后重新回填编辑模型，按当前表类型刷新权限。

| 类型 | 方向 | 字段与行为 |
| --- | --- | --- |
| `WorkbenchTableValues` | 视图投影 → 面板 | `columns: list[PreviewColumnItem]`、`column_names: list[str]`、`father: list[int]`、`initial: list[int]`、`row_count: int`、`reader: CellReader`。前四个列表等长且按物理列等序，实际列名取原始名称；来源是零基位置或 -1，界面显示非负值加 1。 |
| `EditResultValues` | 视图投影 → 面板 | 继承 `WorkbenchTableValues`，加 `sample_rows: dict[int, int]`、裁切前（样品号、通道号）映射 `starts`、`ends`（内部半开区间端点，None 为未检出）、`undetected`、`x`，及与 `starts` 同键的本地化 `range_labels`。 |
| `EditFormValues` | 面板 → 接线 | 是 `OperationEditValues` 的类型别名，统一提交登记名及参数。草稿已由窗口绑定，载荷不另带数据集编号。选取顺序原样传递，由接线转换为冻结步骤。 |
| `EditOperationItem` | 视图投影 → 面板 | `name: str`、`parameters: list[EditParameterItem]`，操作及参数顺序来自登记表。 |
| `EditParameterItem` | 视图投影 → 面板 | `name`、`type: EditParameterType`、`optional: bool`；可省 `default: EditParameterValue`、`choices: list[EditScalarValue]`、`minimum: int \| float`、`none_means`（`all` 或 `omit`）、`ordered: bool`、`source`（`units` 或 `names`）、`exclude: str`（另一参数名）。 |
| `OperationEditValues` | 面板 → 接线 | `kind='operation'`、`name: str`、`params: dict[str, EditParameterValue]`。参数值可为标量、编号或文本列表、一基闭区间列表、编号到文本的映射或 `EditRowBound`，数据集参数传编号。 |
| `EditRowBound` | 表单 ↔ 接线 | `kind='unbounded'` 表示不限；`kind='row'` 带一基正整数 `row`；`kind='points'` 带点结果 `dataset`、`channel`（None 为各用自己的点）；`kind='snapshot'` 带 `values: dict[tuple[int, int], int \| None]` 及可省 `source`，键为（样品号、通道号）。字典值 None 表示已检测但未检出，缺键为未参与检测。 |
| `EditDraftState` | 视图投影 → 面板 | `base: DatasetOption`、`locked`、`dirty`、`can_undo`、`can_redo`；`samples: list[SampleItem]`、`channels: list[ChannelItem]` 是当前结果候选；`datasets: list[DatasetOption]` 是除底数据集外的已登记数据集（无候选时为 `[]`）。`point_sources: list[EditPointSourceItem]`、`points_reason: str \| None` 表示点结果候选及不可用原因。`history: list[EditHistoryItem]` 包括可重做的步骤（每项 `kind: str` 为实际登记名、`edit_table` 或 `convert_table`，本地化 `summary`），`history_index` 为已应用步数。D05 必填 `table_type: EditTableType`、`title_issue: EditTitleIssueValues \| None`、`channel_titles: list[ChannelTitlesItem]`。 |
| `EditTitleIssueValues` | 接线 → 面板 | `message: str` 本地化原因、`column: int` 零基物理列、`sample: int`、`channel: int`、`expected: str`、`unit: str`。 |
| `ChannelTitlesItem` | 接线 → 面板 | `id: int`、`titles: list[tuple[str, list[int]]]`、`missing: list[int]`，标题变体按首次出现顺序排列，样品号均为实际编号。 |
| `DataExportScopeValues` | 接线 → 面板 | `rows`、`columns`、`samples`、`issues: dict[DataExportLayout, dict[DataExportFormat, str \| None]]`，`None` 表示对应组合可写。 |
| `DataExportValues` | 面板 → 接线 | `scope: Literal["all", "visible"]`、`layout: Literal["standard", "plain"]`、`format: Literal["csv", "xlsx"]`、`folder: str`、`name: str`。 |
| `EditPointSourceItem` | 草稿状态的点结果候选 | 继承 `PointSourceItem`，加 `coverage: list[EditPointCoverage]`，每项为 `sample` 和源 `channels`，覆盖已参与检测的范围，包括未检出的通道。 |
| `CellReader` | 视图投影 → 数值表 | `Callable[[int, int, int], float \| int \| complex \| None]`，按零基行位置、样品号、通道号取值。定义迁至 `view_types.py`，`panels.data_views` 保留原导入路径。 |
| `EditTableErrorValues` | 接线 → 表格编辑器 | `key`、本地化 `message`、`field: str \| None`、`row: int \| None`、`column: int \| None`。`field` 为元数据标签或 `'data'`，`row` 为数据区零基行号，`column` 为零基列位置（不计标签列）。不能定位的字段填 None。 |

工作台表单使用一基闭区间。起点第 `r` 行转换为 `r - 1`，终点（含）第 `r` 行转换为 `r`，删行闭区间 `(a, b)` 转为 `[a - 1, b)`。按通道非空快照行号同样转换，未检出 `None` 保留；终点引用检出行 `k` 时冻结为 `k + 1`。`forms.edit_step` 将界面参数转换为冻结步骤，`forms.edit_param_value` 将库参数投影为界面值。库内冻结步骤仍采用零基半开区间，错误定位及 TSV 编码保留物理零基位置。

表格局部操作映射可见物理格，整行增删作用于全表并提示隐藏列。结构撤销重做恢复列标识、有效选区和列宽。修改元数据时保持原可见列，用户主动切换筛选再匹配。表格校验失败保留编辑文本、撤销历史，并定位隐藏列或来源行。校验通过后，单纯数据格变化保存差量编辑，结构或表头变化保存整表，等价表格不生成新步骤。

| 工作台接口 | 方向 | 约定 |
| --- | --- | --- |
| `MainWindow.edit_dataset_requested()`、`DataSetList.edit_dataset_requested(int)` | 界面 → 接线 | 菜单及右键处理入口；按当前或指定数据集进入默认解锁工作台并展开处理区。 |
| `processing_requested()` | 面板 → 接线 | 请求展开处理区域；无草稿时按当前绑定数据集创建，并回填草稿、显示处理区域。前端确认展开后，若工作表锁定，发送 `table_edit_requested()`。 |
| `processing_closed()` | 面板 → 接线 | 请求收起处理区域；仅历史为空、已退出表格编辑期且回到只读全宽视图时回收草稿。 |
| `copy_table_requested()` | 面板 → 接线 | 只读表格请求完整 TSV。接线从与当前显示一致的原数据或草稿结果按需调用 `to_table`，含全部元数据及原始来源编码。解锁编辑期由表格以完整本地原值复制，包含尚未提交的修改。 |
| `set_preview(dataset_id, title, values, *, selected_samples=None, selected_channels=None)` | 接线 → 面板 | `dataset_id: int \| None`、`title: str`、`values: WorkbenchTableValues \| None`，None 数据集时清空。预选参数为 `list[int] \| None`；None 不主动覆盖既有筛选，新数据集默认全选，空列表明确不选。有指定预选时按给定样品号及通道号选择。仅无草稿的窗口可被复用，回填时屏蔽交互信号。 |
| `set_processing_visible(visible: bool)` | 接线 → 面板 | 回填处理区域展开或收起状态，程序性更新不发出请求信号。 |
| `set_clipboard_text(text: str)` | 接线 → 面板 | 把完整 TSV 写入系统剪贴板；对应复制整表成功反馈，提示来源值使用原始编码。 |
| `set_draft(state, result)` | 接线 → 面板 | `state: EditDraftState`、`result: EditResultValues`。同步绑定草稿及结果投影；编辑期整表由 `set_table` 提供，保留有效筛选及选区。 |
| `set_base_name(name)` | 接线 → 面板 | 只更新工作台的数据集名称及悬停全文，保留当前编辑模型及未提交内容。 |
| `table_edit_requested()`、`table_finish_requested(object)`、`table_cancel_requested()`、`set_table(table)` | 双向 | 分别对应界面解锁、锁定提交、放弃本轮修改，以及进入编辑时回填完整 `TableData`。校验失败仍解锁并定位，隐藏来源行或列按需显示。 |
| `apply_requested(object)`、`undo_requested()`、`redo_requested()`、`save_requested()` | 面板 → 接线 | 解锁时处理及草稿历史撤销先提交待修改值、校验通过再执行；空编辑先取消，成功后按原编辑状态自动重新解锁。保存成功关窗，失败留窗。草稿重做有未提交有效改动时禁用，避免提前截断原重做历史。表格局部撤销重做独立。 |
| `table_changed()`、`table_value()`、`set_table_error(error)`、`set_busy(bool)`、`confirm_close(can_save, can_export=False)`、`close_requested()`、`close_confirmed()` | 双向 | 关闭时返回 `save`、`export`、`discard` 或 `keep`。取值前提交待输入值，失败保留编辑器和草稿；整表错误定位始终使用零基物理坐标，隐藏错误列先显示再定位。 |
| `convert_requested(str)`、`confirm_output(issue)`、`export_requested()`、`visible_columns()` | 双向 | 转换类型为 `dataset` 或 `output`，放宽确认默认继续编辑，导出请求关联当前工作台，实际可见物理列按显示顺序返回，整表可见为 `None`。 |
| `DataSetList.export_requested(int)` | 面板 → 接线 | 目录单个数据集右键导出，使用目标行编号。 |
| `DataSetList.rename_requested(int, str)` | 面板 → 接线 | 单个数据集右键或 F2 重命名，提交数据集编号和去除首尾空白的新名称。空名及取消不发信号。 |

#### D42 登记式处理表单

参数类型由库登记：

- `channel`、`dataset` 为单选编号，`channels`、`samples` 为多选编号；`ordered` 为真使用有序勾选。 `none_means='all'` 全选传 None、清空无效；`none_means='omit'` 清空传 None、全选传实际列表。 `exclude` 指向另一参数，若为物理通道则从选中值排除。
- `number`、`integer` 为数字，`bool` 为勾选，`choice` 为登记值选项，`text` 为字符串；缺省 `default` 表示未指定默认值，显式 None 保留其语义；可省数字或文本留空传 None，数值必须完整且满足登记下限，可省布尔使用半选表示 None。
- `row_start`、`row_end` 复用边界控件，`length` 与 `row_end` 成对合并为终点的长度模式，二者均传回；`row_ranges` 为一基闭区间，`x` 接受序号、物理通道或 None。
- `texts` 从当前结果的原始标题或列名中筛选；`channel_texts`、`sample_texts` 提交实际修改的编号到文本映射，空字符串是合法原值。
- 操作名称取 `editdataset.op_{name}`，标签优先 `editdataset.param_{name}_{parameter}` 再取 `editdataset.param_{parameter}`，选项依次尝试操作专用和 `editdataset.choice_{parameter}_{value}`。未登记文案的扩展操作使用登记名或原选项值。

回填方法 `set_operations(items: Sequence[EditOperationItem])` 由接线提供按登记顺序的操作，不发送应用请求；P2 已接入真实后端投影；列表为空时禁用应用，刷新保留仍可用的当前操作；草稿无其他数据集候选时，必填 dataset 参数的操作项置灰，候选恢复时重新启用，原选择失效则切换至首个可用操作。历史显示使用后端摘要。处理表单仅发送登记式载荷，整表编辑使用 `table_finish_requested` 直接提交 `TableData` 或 TSV 文本。详见 [D42 计划](gui_plan.md#d42-detail) 与 [后端确认](../collab/threads/2026-12-20.md#l63-backend-confirm)。

参见 [D40 计划](gui_plan.md#d40-detail) 与 [清理安排](../collab/threads/2026-12-20.md#d40-compat-cleanup-plan)。

## 5. 界面文案与多语言

> 2026-12-01 由原 `GUI_I18N_PLAN.md` 并入。逐组件迁移顺序已归档到 [GUI 日志第 4 节](gui_log/gui_log.md#4-文案逐组件迁移顺序原-gui_i18n_planmd逐组件实施顺序)。

### 文案放在哪里

界面文案的统一入口是 `src/plotlib_gui/i18n/`。项目为每种语言维护一份 UTF-8 JSON 文件，目前有 `messages/zh-CN.json` 和 `messages/en.json`。简体中文作为基准，其他语言的文案在仓库内逐条编写和校对。新增语言时添加对应文件，登记到 `LANGUAGES`，并按语言规则核对数量文案。

文案用稳定的语义键定位，例如 `workspace.menu.file` 在中文文件里对应「文件」，在英文文件里对应 `File`。组件调用 `ui_text("workspace.menu.file")` 获取当前语言的内容。应用启动时加载所选语言，缺失的条目回退到简体中文。文件选择器和颜色选择器的应用标题、文件过滤器名称也从文案库读取。选择器内置控件的文案由系统或 Qt 提供。

### 文案规则

- 统一收录菜单、按钮、标题、表头、占位文本、工具提示、无障碍名称和界面生成的状态提示。含数量、文件名或时间的提示按完整句式收录，用命名占位符传入数据。对于需要单复数区分的语言，在相应语言文件中分别维护完整句式。 [微软本地化概览](https://learn.microsoft.com/en-us/globalization/methodology/software-internationalization)
- 「取消」「关闭」等同义同用途的文字共用一条，「自动」「默认」「无标题」按控件语义使用各自的条目。菜单动词和对话框按钮使用与操作一致的短语。 [GNOME 界面文案指南](https://teams.pages.gitlab.gnome.org/Websites/developer.gnome.org-hig/guidelines/writing-style.html)
- 文件名、样品名、组名、通道单位和底层错误原文作为数据传入，保留内容。下拉框的显示标签可翻译，`scatter`、`matplotlib`、`png` 等载荷值及文件后缀保持原值。将用户可输入的 `{name}`、`{y:.2f}` 格式示例视为字面文本，和文案的格式化占位符分开处理。
- 每次迁移一个组件，逐项复核原中文与同一操作的信号参数。先用中文检查原布局，再用英文和加长的伪本地化文字检查遮挡、换行和截断。三个目录页签保持等宽，中文为 80 px。其他语言的等宽尺寸在首次对照时验证。 [微软伪本地化指南](https://learn.microsoft.com/en-us/globalization/internationalization/pseudolocalization)

### 验收

每批保留可运行的单组件画廊，并更新 `_preview_all_windows.py` 覆盖新增的可见状态。验收检查文案键查找、各语言的键与占位符、中文回退、英文长文案以及原有操作信号。发布前核对语言文件随安装包分发，并验证安装后的应用能读取这些文件。

### 启动与预览

- `plotlib-gui` 默认使用简体中文，`--language en` 可切换到英文。
  `python -m plotlib_gui` 接受相同参数。
  创建窗口前将语言同步给绘图库和预处理包。
  操作摘要按所选语言显示，错误详情保留底层异常原文。
- 重排结果的名称后缀和来源说明跟随界面语言，数据集原名照录。
- `python -m gui_preview.gallery --state curve-scatter --language en` 可单独预览英文散点设置。
- `python -m gui_preview._preview_all_windows --language en --compact --scale 1` 在最小工作台尺寸生成 1× 英文总预览。同一场景再用 `--scale 2` 检查高分屏。省略 `--compact` 可检查正常尺寸，省略 `--language en` 可检查中文。预览输出目录带相应后缀。
- Windows 字体对照在启动前设置 `PLOTLIB_GUI_FONT_MODE`。`native` 使用 Windows Qt 默认字体引擎，`hinted` 使用 FreeType，低于 125% 时采用完整 hinting，125% 起使用无 hinting。两者优先使用 Segoe UI 和 Microsoft YaHei UI。默认 `legacy` 沿用思源黑体与 FreeType。

  ```powershell
  $env:PLOTLIB_GUI_FONT_MODE = 'native'
  python -m plotlib_gui
  $env:PLOTLIB_GUI_FONT_MODE = 'hinted'
  python -m plotlib_gui
  Remove-Item Env:PLOTLIB_GUI_FONT_MODE
  ```

## 6. 往来记录

前后端的讨论、通知、确认和交付见 [前后端往来](../collab/threads.md)。前端组件绘制计划的原文见 [GUI 日志第 3 节](gui_log/gui_log.md)。
