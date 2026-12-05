# PlotLib 桌面程序记录

> 桌面程序「怎么走到现在的」：每一步做了什么、为什么，教学、讨论和实验的过程。现状见 [桌面程序计划](../gui_plan.md)，组件与接口见 [组件清单](../gui_components.md)。
> 正文是从原 `GUI_WORK_PLAN.md`、`GUI_COMPONENTS.md`、`GUI_I18N_PLAN.md` 整体搬来的**原文**（只换了每一块的大标题）。原文里的「第 8 节」「第 4 节」等指原文件的章节，按下面各块的标题对照。
> 前后端讨论见 [往来索引](../../collab/threads.md)。2026-12-02 起新增执行记录查 [按日索引](README.md)。

## 1. 执行记录（原 `GUI_WORK_PLAN.md` 第 8 节）

### G0：初步架构（2026-11-27）

讨论顺序：执行者先给出分层建议和原则 → 用户要求从教学角度重讲 → 用户问 Session 是否必须（原以为回调直接映射到库方法）
→ 用户问成熟软件的做法和性能 → 用户担心层数太多、是否符合规范。

结论：

- Session 不是必须的，但 GUI 的参数是分时间、分控件设的，总要有地方攒起来；几个面板共用数据，所以单独成一层（用户同意）。
- 取消单独的 controller 层，主窗口负责接线；规矩定为「读直接读、改走 Session」和「不写只转发的方法」。
- 实测 Session 一层的开销可以忽略（3.6），真正的开销在 matplotlib 栅格化。

### G1：待定决定（2026-11-27）

- 1、3 按建议；4 用户改为 Origin 式多窗口、最多同时 10 个。执行者实测内存后确认：限制窗口数就够，图数不用限制。
- 5 用户问浏览器依赖有多大：查到 PySide6 Addons 已带 QtWebEngine，不需要新依赖，于是改为可以内嵌。
- 7 用户定 `.plb` 扩展名（内容 JSON）。
- 6 用户定：不影响框架就推后。判断不影响，但引出决定 8（替换数据集时重建分组），这个规则与两个工具无关，本来就要定。
- 4a 用户定追加；4b 用户问成熟软件怎么处理、提出「只为看得见的窗口保留像素缓冲、分级存储」的优化思路，先定为先进先出关最早打开的窗口；
  随后用户定做到窗口时试分级存储，成了就调大上限。
- 用户定界面全部交给前端 Agent，分组区随数据集显示（骨架「数据集」页已有 `groupSection`）；约定写进 3.5。

### G2：挪目录（2026-11-27，621 passed，pyright 0 错误）

用户确认前端 Agent 空闲后执行。全部用 `git mv`，前端未提交的修改（`__main__.py`、`plotlib.qss`）随文件带过去。

- `gui/` → `src/plotlib_gui/`：原 `__main__.py` 改名 `main_window.py`，`main()` 拆到新的 `__main__.py`；
  `qt_theme.py`、`preview_theme.py`、`plotlib.qss`、`chevron-down.xpm`、`.gitignore`、`fonts/`（未跟踪，直接移动）进 `theme/`，
  `theme/` 新增 `__init__.py`；`design_prompt.txt` → `docs/GUI_DESIGN_PROMPT.txt`（里面的字体路径同步改）。
- 去掉 `if __package__` 分支，改为绝对导入。`qt_theme.THEME_DIR` 按自身位置取目录，qss、图标、字体和它在同一个目录，不用改。
- `pyproject.toml`：`[project.gui-scripts] plotlib-gui = "plotlib_gui.__main__:main"`（Windows 下不弹控制台）；
  package-data 加 `plotlib_gui = ["theme/*.qss", "theme/*.xpm"]`，字体不随包。
  第一次写时把 `[project.gui-scripts]` 插在了 optional-dependencies 中间（后面的 `docs` / `analysis` / `test` 会归错表），已挪到表后，用 `tomllib` 核对过。
- 重装 `pip install -e ".[interactive,analysis,gui,test]"`：版本 1.0.0，`plotlib-gui.exe` 已生成。
- 核对：`import plotlib` 不加载 PySide6；offscreen 下建主窗口、套样式表、跑事件循环后正常退出（字体回退到 Inter，五个菜单都在）；
  `pyright src/plotlib src/plotlib_gui tests` 0 错误；621 passed。

### 前端反馈与多数据集（2026-11-27）

- 前端 Agent 审阅组件清单提了 6 条，全部采纳（菜单恢复「数据」、绘图设置从「绘图」菜单打开、导入统一、编辑分组锁定组名、面板统一由接线层喂数据、目录与窗口的对应由接线层管）；
  第二轮 3 条：重置样式要删键而不是写 `None`、颜色条标题三态并且只在有颜色映射时传给库、设置窗口的提交时机（归入 G4.1 第 1 项由用户定）。答复都写在 `GUI_COMPONENTS.md` 第 4 节。
- 用户定支持多数据集（G4.1 第 6 项）：处理数据产生的子数据集和原数据不兼容，必须共存。决定 8 随之改为「子数据集要不要继承来源的分组」。
- 前端第三轮：组件按数据集编号绑定（编号由 Session 分配、只增不减、不重用，信号都带编号）；指出 `Group.apply` 只返回 `DataSet`，执行者之前在决定 8 里记错，已改正。

### 前端绘制计划存档（2026-11-27）

用户确认两批组件和绘制顺序。各步用假数据独立预览。前端做好容器、控件、控件内交互、操作信号和刷新接口，在 G4.5 接到 Session。下次先搭主窗口、`QMdiArea` 图窗区和状态栏。 [组件绘制计划](../gui_components.md)

### 前端第 1 步「工作台」（2026-11-29）

- 主窗口按组件清单布置五个菜单和三张等宽目录标签页。绘图区使用 `QMdiArea`，视图菜单可层叠、平铺和关闭子窗口。
- 状态栏支持消息、忙碌提示和数据摘要。长消息在窗口变窄时省略，悬停显示全文。
- `python -m plotlib_gui.panels.gallery --state windows` 可查看两个演示窗口。也可用 `empty`、`busy` 和 `error` 预览其余状态。第 1 步使用 Qt 默认标题栏，第 5 步已换成 `FigureWindow`。
- 已通过离屏启动、菜单信号、窗口排列和最小尺寸下的长错误布局检查。操作信号留待 G4.5 接到 Session。

### 前端第 2 步「数据集页」（2026-11-29）

- 数据集页只显示名称，按来源关系组织成树。选择信号带数据集编号，样品表作为独立组件保留。
- 导入框从顶部「数据 → 导入数据…」打开，提交时主窗口发出文件路径和每样品列数。
- `python -m plotlib_gui.panels.gallery --state dataset` 演示数据集目录。将 `dataset` 改成 `import` 可直接预览导入框。读文件留待 G4.5 接线。
- 已离屏检查 1240 × 800 和 860 × 620 布局、导入取消与提交、多级数据集树、非连续样品号多选及静默刷新。全量测试 621 项通过，GUI 类型检查 0 错误。

### 前端第 3 步「组页」（2026-11-30）

- 组页按当前数据集展示组名、成员编号和样式小样，提供新建、编辑、删除请求。无选中数据集和选中空分组的数据集分别显示对应的提示。
- 编辑器绑定打开时的数据集编号。成员按勾选后的列表顺序提交。编辑已有分组时锁定组名，保留未改动的自定义样式，显式选回「默认」时发出 `None`。
- `python -m plotlib_gui.panels.gallery --state groups` 预览组页。用 `group-new` 或 `group-edit` 可直达相应对话框。分组操作通过信号提交，G4.5 接到 Session。
- 通过离屏布局、成员重排、取消、样式重置、自定义值保留及切换数据集后的提交检查。全量测试 621 项通过，GUI 类型检查 0 错误。

### 前端第 4 步「曲线图设置」（2026-11-30）

- 折线图和散点图共用设置窗口，菜单入口决定新增图层的默认画法。图层支持增删、重排、选择通道与左右轴，并提供散点颜色与大小映射。
- 切换数据集时保留缺失通道的原编号并标记。颜色条可设自动、无标题或自定义标题，关闭颜色映射时保留颜色条草稿。点「绘制」发出完整设置，G4.5 接到 Session。
- `python -m plotlib_gui.panels.gallery --state curve-line` 和 `--state curve-scatter` 可预览两个入口。已验证静默回填、图层顺序、颜色条三态、草稿恢复和矮窗口滚动。全量测试 621 项通过，GUI 类型检查 0 错误。

### 前端第 5 步「图窗与结果目录」（2026-11-30）

- 图窗有统一的外框、标题和三种窗口按钮，支持拖动、缩放与原生 MDI 排列。最小化后，标题条留在绘图区底部，可从标题条或目录还原。
- 「图形」页按批次列出单张图或 Plotly 的「全部页」条目。单击只选中，双击或回车打开或激活。目录回显窗口状态，右键发出导出和删除批次请求。
- `python -m plotlib_gui.panels.gallery --state results` 可从绘图菜单提交假数据，查看占位结果并关闭、重开图窗。实际绘图、真实画布和 Session 接线留在 G4.5。
- 已离屏验证常规及最小窗口布局、窗口拖动与缩放、最小化和还原、目录键盘动作、关闭和重开，以及假数据从设置到结果的流程。全量测试 621 项通过，GUI 类型检查 0 错误。

### 前端第 6 步「柱状图设置」（2026-11-30）

- 支持有序通道、类别和系列、并排或堆叠、柱宽、汇总方式、误差棒、图例和后端。切换数据集时会标出缺失的通道。
- 系列样式按数据集和系列维度保留草稿，提交当前系列的选项。使用有序键值对保留样品号、通道号和组名的类型。
- `python -m plotlib_gui.panels.gallery --state bar` 可预览。也可从 `--state results` 的「绘图 → 柱状图…」提交设置并查看占位结果。实际绘图和 Session 接线留在 G4.5。
- 已离屏验证通道重排、数据集切换、样式保留、提交与矮窗口滚动。全量测试 621 项通过，GUI 类型检查 0 错误。

### 前端第 7 步「外观与坐标轴」（2026-11-30）

- 曲线图和柱状图设置窗口都可打开外观与坐标轴表单。曲线图支持配置 X、左 Y 和右 Y 轴，柱状图支持配置 Y 轴。
- 外观与轴设置先应用到本地草稿，绘制时随整份请求提交。后端和图层切换时保留暂时不可用的字段，提交内容按当前后端和图层生成。
- `python -m plotlib_gui.panels.gallery --state appearance` 可预览。已验证默认和显式开关、回填、取消与应用、限制字段恢复及矮窗口滚动。全量测试 621 项通过，GUI 类型检查 0 错误。

### 前端第 8 步「数值预览」（2026-11-30）

- 只读宽表支持样品与通道筛选、单位表头、缺失值、完整数值的悬停提示和横纵滚动。筛选时保留当前可见行位置。
- 模型接收列描述、总行数和取数函数。针对 50,000 行 × 20 列的离屏验证，首次显示和跳到第 41,001 行各读取了 75 个单元格。
- `python -m plotlib_gui.panels.gallery --state data-preview` 可查看假数据。正式菜单与真实数据的接线留在 G4.5。全量测试 621 项通过，GUI 类型检查 0 错误。

### 前端第 9 步「导出与错误详情」（2026-11-30）

- 导出表单支持当前图或整批、PNG／SVG／PDF、Plotly 的交互 HTML，以及 PNG 的 DPI。当前图使用文件路径，整批使用目录路径。实际导出按既定路线在 G4 后接通。
- 状态栏报错时可查看完整详情，详情窗口支持滚动和复制全文。已验证复制结果与错误原文一致。
- 画廊新增 `export`、`export-plotly`、`error-details`。总预览脚本生成 28 张截图。全量测试 623 项通过，GUI 类型检查 0 错误。

### G4.1 练习 1（2026-11-29）

用户答：a、b 状态（导入设置 / 同 a），c、d 状态，e 状态（格式回调），f 状态（绘图数据设置），g 派生数据（调用修改方法时用这些实例），h 状态（图栏位），i 动作，j 派生数据（图窗）。
c、d、i、f 正确；讨论后更正：a、b 是动作参数（b 被 `Group` 吸收，a 作为数据集来源记下，工程文件重读数据要用）；e 是派生（真正的设置是 `AxisStyle`）；
g 是一次性工具、不保存，但要留下后端对象；h 是新类别「结果」（在 Session、不进工程文件、按配方重画）；j 是界面状态（内容和窗口分开）。
用户的体会：原来把所有设置都想成「照 JSON 文件存着」；结论是这个直觉对应工程文件这一层（存档视图），内存里和界面上还要分得更细。已写进 5.0。

### G4.1 练习 2（2026-11-29）

用户答：1 状态（选中是界面状态）、2 状态、3 状态、4 界面状态、5 暂存、6 界面状态，全部正确。
补充一层：1～3 的**源头**是状态，组件里显示的那份是接线层现算的**派生数据**（如样品数读 `dataset.num_samples`），派生数据只在显示时现算，
不在任何地方存第二份（不要有 `entry.n_samples`）；面板手里的是一张「照片」，Session 一通知就重拍——这就是被动视图。6 更细地说是瞬态：
接线层调用 `plot()` 前打开、在 `finally` 里关掉，不保存。

### G4.1 练习 3 与定（2026-11-29～30）

用户答：数据集、分组（源数据）必须存，绘图数据和格式相关的动作参数也必须存，其他没有了。
讨论：考点是「存引用还是存当时的样子」——`Group` 原地修改，存引用会跟着变，所以存配置快照；数据集太大不宜每批复制，存编号，前提是 Session 从不原地修改数据集、
被引用时不能悄悄删掉；`PlotRequest` 已冻结，存引用即快照。补上用户漏的：批次自己的编号和时间；只在内存里的图和后端对象。
定：G4.1 第 1 项用户选甲（窗口本地编辑、点「绘制」提交）；第 2、3、4 项按建议；第 5 项用户同意（分组快照 + 数据集编号 + 不原地修改数据集）。
用户另提两点：数据要整个存进工程文件（可迁移），决定 7 改，格式待定（决定 7a）；频繁调整的设置希望双击图即改即刷新（决定 9，待定）。

### G4.2 前半：设置的数据结构（2026-11-30）

- 练习 1（库参数逐个过）：用户答 `dataset`、`groups` 不存、其余构造参数都进设置；`plot` 只列了 `merge_groups`、`legend_title`、`colorbar`（漏了 `layers`、`by`）；
  `styles`、`formatters`、`figure_formatter` 不进、走「设置 → Session → 生成 formatter → 后端」。讨论后：设置存 `dataset_id`，分组在绘图时快照进批次；
  `channel_x` / `channel_y` 与图层重复、不存；回调不进但原料（`AxisStyle`）进；`figure_formatter` 只用于预览、不进；`styles` 是样式对象、可以直接存。
- 练习 2：用户写 `PlotAppearanceSettings`、`CurveRequest`、`BarRequest` 初版（外观作为一个字段嵌进请求，好）；审阅指出导入位置、缺默认值、`linewidth` 与 `lines.width` 重复、
  照抄库的宽松类型、`BarRequest` 缺字段。用户问轴设置怎么写：样式对象都是原料，区别只在库的入口——`lines` 等是构造参数，`AxisStyle` 只能经 `make_axes_formatter` 变成回调，所以设置里存 `AxisStyle`。
- 用户问「库里已有默认值，再传会不会冲突」：运行时不冲突（传了就用传的），隐患是照抄的数会走样；定乙（G4.2 第 5 项）。
- 执行者按审阅意见和乙改成定版：`src/plotlib_gui/session.py`，两个请求共用 `_PlotRequest`（`kw_only`），`dataset_id` 必填；pyright 0 错误，默认值核对与库一致，冻结、`replace`、`==` 行为正确。

### G4.2 后半：数据集条目、批次、翻译函数（2026-11-30，623 passed，pyright 0 错误）

- 执行者写数据集条目和批次（用户要求）：`FileSource` / `DerivedSource`（来源）、`DatasetEntry`（冻结；`dataset` 不原地修改，`groups` 由 `Group` 接口原地改）；
  配方和结果分成两个类——`BatchRecipe`（冻结，写进工程文件：数据集编号、分组配置快照、设置、单张覆盖 `FigureOverride`）、`Batch`（编号、时间、配方 + 只在内存里的图和后端对象）。
  `groups_config` 是普通字典，冻结管不到内部，靠约定只读。Plotly 后端没有 `close`（图是普通对象，自动回收），释放时同库的 `_render` 用 `getattr` 判断。
- `build_plotter`：用户写了第 1 步（外观设置用 `fields` 展开一层传给构造参数）后觉得参数解析太复杂，执行者写完其余。
  讨论过两个疑问：「库默认值 → GUI 读 → 再传回库」不是循环（读的是签名、在新建设置时；传的是用户的选择、在绘图时；数据只朝一个方向流），
  `build_plotter` 是库「关键字参数」接口与 GUI「设置对象」之间的适配层，同 `style.py` 的角色；`fields(a)` / `f.name` / `getattr` / `**` 怎么把外观设置展开成关键字参数。
- 类型检查暴露 `styles` 写得不准：库要的键要么全是整数、要么全是字符串，设置改为 `tuple[tuple[int, BarStyle], ...] | tuple[tuple[str, BarStyle], ...]`；`dict(...)` 会把两种键合成 `int | str`，用 `cast` 说明。
- 测试（`tests/test_gui_session.py`，2 条）：7 个场景对照手写库调用；不合法设置由库报错、原样传上来、不留图。另核对 `summary` 有区分度：漏传 X 轴范围、线宽、图尺寸、颜色条、合并分组都能被抓到——
  第一次线宽写 3 与库默认相同、区分不出，改为 5。

### G4.3 通信（2026-11-30，进行中）

- 读 `step3_signals.py`：用户答出信号（`clicked` 等）和槽（三个 `on_` 方法）、按钮不知道槽；补充 `connect` 就是订阅、信号可以带参数、「不知道谁在听」的意义（同一个 Session 服务界面、测试、以后的网页版）。
- 练习 `learning/gui/step5_observer.py`：第一版 `subscribe` 只打印、`notify` 把话题当回调登记；第二版建了名册但 `notify` 仍遍历话题、登记话题；
  讲清「听众是函数、话题是消息」（群聊：拉人进群 vs 往群里发消息）、`callback(topic)` 才是调用后第三版正确。用户的总结：subscribe 登记函数名册，notify 调用所有函数。
  卡点是「函数本身也是值」，与 `connect(self.f)`、`formatters` 回调、`lambda` 同一个道理。
- 三个思考题：顺序不该依赖（面板自己读 Session）；听众报错若往上抛会把成功的动作误报成失败；窗口关了回调还在会刷新已销毁的对象、拖住内存。
  两个小实验确认 Qt 信号已经处理好后两个问题，于是定「桥」（G4.3 第 4 项）。第 2～5 项已定，第 1 项（话题粒度）待用户确认。
- 第 1 项（话题）用户同意四个话题；问计算层要不要考虑：结论是不需要新话题（计算总是新增子数据集），计算层本身记为后续步骤 G6。G4.3 完成。

### G4.4 前半：Session 骨架、`load`、`plot`（2026-11-30，625 passed，pyright 0 错误）

- 定：动作先写成方法；被批次引用的数据集不能删；绘图失败不更新「上次提交的设置」；草稿合法性交给库。决定 8 留到 G6。
- 用户问公式要不要存：存公式文本、不存编译出的函数；数据整个存进工程，打开工程不执行公式（记进 G6）。
- 执行者写 `Session` 骨架（名册 `subscribe` / `_notify`、`entry`、编号计数器）和示范动作 `load`（标出 ①先算好 ②再提交 ③再通知）。
  用户觉得调用一层套一层难找：讲了 `session.py` 五段的地图（三段是「名词」、两段是「动词」）、`plot` 的调用树只看第一层、信任已测过的函数，
  以及 VS Code 的悬停、F12、Alt+F12、Shift+F12、Ctrl+Shift+O、Shift+Alt+H；拆文件（设置 / 条目和批次 / 翻译 / Session）留待用户决定。
- 用户写 `plot` 初版：结构、编号「先看再用」、快照在画图前都对；漏了把批次放进 `self.batches`（结果丢失、图泄漏）和 `'request'` 通知。
  第二版补上前者；执行者补上后者并加注释、对齐格式。
- 测试 2 条：动作的三步规矩（成功先改状态再通知、四种失败状态 / 通知 / 图窗都不变、编号失败不占用、柱状图不改曲线图的上次设置）；
  画 A → 改分组、导入 B → 按配方重画仍是画 A 时的分组（前端提出的验收）。变异核对：漏放批次、漏发通知、存分组引用、提前占用编号，四种都会被抓到。

### G4.4 后半：其余动作（2026-11-30，626 passed，pyright 0 错误）

用户要求执行者写完（上下文快满，之后压缩）。都按「先算好 → 再提交 → 再通知」：
`delete_batch`（移出后对每张图 `backend.close`，Plotly 没有 close 就跳过；接线层先关窗口）；`rename_dataset`（`replace` 换新条目）；
`delete_dataset`（被批次引用时报错并列出批次编号）；`add_group`（传配置的深拷贝给 `Group.add`，免得库原地整理改到调用方的字典）；
`edit_group`（`{'num': sample_ids, **options}` 副本上打补丁，None 删键，再整份交给 `Group.set`）；`delete_group`。`Group` 的 add / set 本身先校验全部再改，所以失败时分组不动。
测试 1 条（`test_session_dataset_group_batch_actions`）：分组增删改与三种失败、改名保留数据与分组对象、被引用不能删、删批次图被释放、编号不重用。

### G4.5a：拆文件（2026-11-30，626 passed，pyright 0 错误）

纯机械移动，内容一字未改：`requests.py`（`_lib_default`、`PlotAppearanceSettings`、`_PlotRequest`、`CurveRequest`、`BarRequest`、`PlotRequest`、`BarErrorKind`）、
`records.py`（`FileSource`、`DerivedSource`、`DatasetEntry`、`FigureOverride`、`BatchRecipe`、`Batch`）、`translate.py`（`build_plotter`、`_axes`、`_bar_styles`）、
`session.py` 只留 `Topic`、`Listener`、`Session`。依赖单向：`requests` ← `records` ← `session`，`requests` ← `translate` ← `session`。测试改为从新模块导入。

### G3：图窗小实验（2026-11-30）

脚本在执行者的临时目录，不进仓库，结论在 G4.5f 合并进 `wiring.py`。用 `Session.load` / `Session.plot` 画图（12 个样品、每个 2000 点、按样品分图 12 张），`QT_QPA_PLATFORM=offscreen`。

- **matplotlib 进子窗口：可行。** 程序启动时先 `matplotlib.use('Agg')`，库用 pyplot 建的图不会自己弹窗；`FigureCanvasQTAgg(drawn.fig)` 把图改挂到 Qt 画布上，放进 `QMdiArea.addSubWindow`。截图核对确实画出了图。
  画 12 张约 60 ms，建窗并首次显示约 45 ms／个。
- **关闭与释放：可行，没有泄漏。** 子窗口关闭（`addSubWindow` 默认带 `WA_DeleteOnClose`），再 `Session.delete_batch`（`backend.close` → `plt.close`）后，Figure、画布、`RendererAgg`、`Line2D` 全部为 0，pyplot 无剩余图。
  连开连关 40 轮，进程内存前 10 轮涨到约 +80 MB 后持平（字体、文字排版等缓存和分配器留存），不是泄漏。
  另见：关掉的子窗口在 C++ 层已删除，但 PySide 的父窗口包装对象仍引用它们的 Python 空壳（每个几百字节），可忽略。
- **分级存储：做得到，但收益很小。** 隐藏窗口时把图改挂一个没画过的 `FigureCanvasAgg`、销毁 Qt 画布，就释放了像素缓冲；恢复时新建 `FigureCanvasQTAgg`，约 19 ms／个，画面正常。
  可像素缓冲只有「宽 × 高 × 4 字节」：600×450 的窗口 0.95 MB，1200×900 的 3.97 MB。释放后进程内存也不立刻下降（分配器留着下次复用）。
  结论：10 个窗口的像素缓冲最多几十 MB，分级存储省不了多少，**上限是否调大、要不要做分级存储，待用户定**（决定 4b）。
- **Plotly 进子窗口：可行，但不能用 `setHtml`。** 12 页是同一个 `go.Figure`。`build_fit_html` 的页面内嵌 plotly.js，有 5.1 MB，超过 `setHtml` 的 2 MB 上限，结果 `loadFinished=False`，页面空白。
  写成临时文件再 `load(QUrl.fromLocalFile(...))` 就正常：首次（含启动 Chromium）约 0.9 s，之后约 0.5 s。本进程 +79 MB，`QtWebEngineProcess` 约 120 MB，与决定 5 的估计相符。
  G4.5f 可再试一种省空间的做法：plotly.js 只写一份到临时目录，页面用 `include_plotlyjs='directory'` 引用它，页面本身很小，可以 `setHtml(html, baseUrl)`。
  `QWebEngineView` 必须在建 `QApplication` 之前导入；offscreen 下 Chromium 会打印一串 GPU 报错，不影响结果，真实窗口下到 G4.5f 再看。

### G4.5c：`views.py` 读方向（2026-11-30，630 passed，pyright 0 错误）

8 个函数，都只读、每次现算：`dataset_options`、`dataset_items`（收 Session）；`channel_items`、`sample_items`、`preview_column_items`（收 `DataSet`）；`group_options`、`group_items`（收 `Group`）；
`result_items(session, windows, active)`（窗口状态是界面状态，由接线层传入，没列出的图算 `'closed'`，只有可见窗口能激活）。跟数据集有关的函数收对象本身不收编号，接线层自己 `session.entry(...)`。

- 样品名用库的 `plan.sample_name`、通道单位用 `plan.channel_unit`，与画图时一致；分组只带编辑器认识的四个样式键，其余字段由 `Session.edit_group` 打补丁时保留。
- 图的显示名取库的 `FigureSpec.name`（样品名或组名）；画在一张图上（全部样品、合并分组、柱状图）时为 None，用图类型作标题；Plotly 一批只列一条键为 None 的「全部页」。
- 文案库新增 6 条 `result.*`（中英两份，按键排序写回）：`all_pages`、`batch_title`（`#{id} {dataset} · {detail}`，同画廊格式）、`figure_count.one/other`、`kind_bar`、`kind_curve`。
- 测试 4 条（`tests/test_gui_views.py`）。变异核对 9 种抓到 8 种；漏掉的「通道单位按通道号取列」在样品 0 的列恰好是通道 0、1、2 的数据上与正确写法等价，不为它造特殊数据。
- 用户之前的练习草稿 `dataset_list_items` 由正式的 `dataset_items` 取代（用户 11-30 定：练习不占项目结构）。

### G4.5d：`forms.py` 写方向 + 方案乙（2026-11-30，635 passed，pyright 0 错误）

四个公开函数：`curve_request` / `bar_request`（表单值 → 设置，点「绘制」时用）、`curve_values` / `bar_values`（设置 → 表单值，重开窗口回填时用）。

- **方案乙落地**：8 个嵌套样式共用 `_style`（字典 → 样式对象）和 `_style_values`（样式对象 → 字典），按字段名照搬；手写的只有 `dataset` ↔ `dataset_id`、图层与散点映射、颜色条（`title` 的 None 和 `''` 要分开）、外观（`figsize` 半填报错、数值字段省略时取默认）、柱样式的系列键。
- **选项检查**：`_build` 用 `get_type_hints` 读目标类的字段类型，`_options` 解开 `type` 别名（`.__value__`）和 `X | None`，`Reduction` 只取 Literal 分支；顶层和嵌套样式都走这一个函数，GUI 里不另抄选项表。
- **规范形式**：None 字段省略、tuple 写成 list、颜色条总是四个键、范围为空写 `[None, None]`；反向时省略和 None 同样处理、list 转回 tuple、两端都空的范围视为没填。
- **不开放的字段**（`LineStyle.color`、回调型汇总）在转回表单时报 `ValueError`，不悄悄丢掉。
- 测试 5 条（`tests/test_gui_forms.py`）：往返相等、非规范写法、转出的设置能画图、错误输入、防漂移（含 `PlotAppearanceSettings` = `DataPlotter` 构造参数 − 5 个）。变异核对 15 种全部抓到。
- Qt 表单本身的往返（`set_values` 后 `values()` 是否一致、切后端后恢复草稿）属于面板行为，留到 G4.5e 的 offscreen 冒烟测试里一起看。

### G4.5e：`wiring.py` 桥与接线（2026-11-30，640 passed，pyright 0 错误）

`wiring.py` 是唯一同时认识 Qt 和 Session 的模块，有两个类和一个函数。`__main__.py` 改为建 `Session`、`MainWindow`，再 `Wiring(session, window)` 和 `install_error_hook(window)`。

- **`SessionBridge`**：Session 名册上唯一的听众，把 `(话题, 编号)` 转成四个 Qt 信号（`datasets_changed` 等）。Session 没有退订，桥和 Session 都活到程序退出。
- **`Wiring`**：挂在主窗口下，随窗口销毁。
  - 读方向：每个面板一个槽，一个面板刷新出错不耽误其他面板。各槽都用 `views.py` 现算数据。
  - 改方向：每个动作 `try` 住 Session 调用，失败时状态栏记一条，并弹出 `ErrorDialog`（附调用栈）。
  - 界面状态都在这里：开着的绘图表单（每种一个）、数据预览绑定的数据集。
- **两种失败实测分开了**：刷新槽里抛的异常由 PySide 交给 `sys.excepthook`，`emit` 正常返回，动作照样成功。`install_error_hook` 让这类错误弹「界面出错」，并提示用户核对。
- **绘图表单**：新开时回填 `last_curve` / `last_bar`（决定 1 甲）。曲线图只在上次的图层里有菜单选的那种图时才回填，否则给新表单，只预选目录里的当前数据集。
  `set_values` 时表单屏蔽自己的信号，所以接线在回填后手动供一次通道、分组、样品。
- **分组编辑器**：数据集编号随确认信号带回，不读目录当前选择。测试验证了编辑器开着时切到 B，改动仍落在 A。
- **数据预览**：只交列信息和一个按格读值的函数（`data[row, column_positions[(样品, 通道)]]`），表格滚到哪读到哪。
- 文案新增 13 条（`status.*` 8 条、`error.*` 5 条）。
- **测试 5 条**（`tests/test_gui_wiring.py`）：
  - 导入与分组流程；
  - 编辑器保留自己的数据集；
  - 两种表单的提交、复用、关闭重开回填（Qt 表单往返：回填后 `values()` 转回设置与上次提交的相等，含 Plotly 和按分组）；
  - 6 种动作失败；
  - 刷新出错走钩子而不是报动作失败。
- **变异核对 16 种全部抓到**。第一轮漏的两种已补测试：一是桥把分组通知转成数据集通知，分组页照样会刷新，只有开着的表单收不到新分组；二是预览按（通道, 样品）读反，原来挑的格子恰好对称。
- **G4.5e 交接项**：图窗与结果目录打开（G4.5f），导出动作，工程和分组方案的读写（Session 还没有动作），`SampleTable` 的主窗口入口。

### 前端组件复核与接线待办

- 两类绘图表单只在选中了可用数据集且包含可绘制内容时允许提交。紧凑布局下验证了 20 个最小化图窗互不重叠，全部图窗隐藏时仍可执行「全部关闭」。数据相关的标题和提示按原文显示。
- 结果目录已按定稿提供可见、隐藏、关闭三态及独立的图形与批次导出信号。接线时按 `scope` 分支，Plotly 的「全部页」和「导出整批」都可能传 `key=None`。可见图形的右键菜单已新增「隐藏窗口」，发出 `hide_requested(batch_id, key)` 交给接线层处理。
- **分组编辑窗口待接线修正**。Qt 离屏复现中，`Wiring._open_group_editor()` 调用 `editor.open()` 会使编辑器成为窗口模态，挡住主窗口的目录。现有测试通过代码切换了目录选择，覆盖了数据集绑定，但还需要验证实际点击。接线层可用非模态的 `editor.show()`，保留 `WA_DeleteOnClose` 和打开时的数据集编号。验收时从 A 打开编辑器，在目录中实际点击 B，再确认修改仍提交给 A。

### G4.5f：图窗（2026-11-30，650 passed，pyright 0 错误）

新模块 `figure_windows.py`，只认识 Qt 和画好的图，不认识 Session。接线层从批次里取图、取标题交给它，它的 `changed` 信号再接回结果目录的刷新。

- **用户 11-30 定**：隐藏从结果目录右键「隐藏窗口」触发（前端加信号），标题栏 × 仍是真正关闭；隐藏的窗口**不占** 20 个名额。
- **名额与队列**：`_queue` 只放可见窗口（最小化算可见），按打开或恢复的先后排；超过 20 个就关掉队首。隐藏时移出队列，恢复时重新排到队尾。
- **当前图窗不另记**：查询用 `QMdiArea.currentSubWindow()`，变化通知用 `subWindowActivated`。
  一开始用 `FigureWindow.activated` 自己记，测试发现关掉当前图窗后 Qt 会自动激活下一个，自己记的就对不上了（那个信号只在「变成激活」时发）。改用 `currentSubWindow` 而不是 `activeSubWindow`，是因为程序失去焦点时后者会变成空。
- **窗口内容**：matplotlib 图用 `FigureCanvasQTAgg(fig)` 改挂到 Qt 画布上，配 `NavigationToolbar2QT`。Plotly 用 `build_fit_html(..., include_plotlyjs='directory')` 把页面写进临时目录再 `load`，plotly.js 只写一份，关窗时删页面文件。
  导入本模块时先 `matplotlib.use('Agg')`，并导入 `QWebEngineView`。程序入口在顶部导入接线，所以两件事都发生在建 `QApplication` 之前。
- **翻页滑块放在 `translate.build_plotter`**：Plotly 多页结果画完就 `add_page_slider()`。滑块按 trace 身份定位、只能改原图，放在翻译层加，批次里存的就是完整的图，图窗只读不改。
- **接线**：画完先报成功再开窗（开窗出错算「界面出错」，不算绘图失败），一批超过上限只开前 20 个；目录双击或回车走 `open_requested`。删批次时先 `close_batch` 再 `Session.delete_batch`。
  图名抽成 `views.figure_titles(batch)`，目录和窗口标题共用；窗口标题新增文案 `figure.window_title`（`#{id} {title}`）。
- **测试**：
  - 新增 `tests/test_gui_figure_windows.py` 3 条：三态、名额与当前图窗，删批次关窗，两种后端的内容。
  - `test_gui_wiring.py` 加 1 条：画完开窗、目录跟随、重开、删批次交还图。
  - `test_gui_session.py` 加 1 条：Plotly 翻页滑块。
  - 程序入口在 offscreen 下实际启动过一次，正常退出，matplotlib 后端为 Agg。
- **变异核对 18 种全部抓到。** 第一轮「不加翻页滑块」显示抓到，单独复现时其实没抓到，当时没有测试覆盖滑块。补了测试后确实能抓到；连跑 5 遍未复现偶发失败。
- **留意（导出时处理）**：`FigureCanvasQTAgg` 会随窗口大小改图的英寸尺寸，批次里的图会跟着窗口变。导出时要按设置里的 `figsize` 恢复，或者导出前另存尺寸。

### G4.5 校核与检验（2026-11-30，650 passed，pyright 0 错误）

- **接上隐藏**：前端交来 `ResultTree.hide_requested(batch_id, key)`（只在可见行的右键菜单出现），接到 `FigureWindows.hide`。
  接线测试加了「隐藏 → 目录显示已隐藏 → 双击恢复，恢复的是原来那个窗口对象」。去掉这行接线时测试能抓到。
- **代码通读 `wiring.py`**：没有发现问题。核对过的边界：
  - 预览中的数据集被删时预览会清空；
  - 表单按 Esc 关掉也走 `finished`；
  - 窗口关闭后重开会新建画布；
  - 「关闭全部窗口」连隐藏的一起关，经 `closed` 信号注销（前端测试也覆盖了）。
- **端到端检验**：offscreen 下走主窗口的真实信号，造了 6 个样品的电滞回线数据。流程是导入 → 编辑器建两个分组 → 按分组画曲线 → 柱状图 → Plotly 按样品画 → 隐藏一个窗口 → 平铺 → 截图。
  全程没有错误弹窗；三批结果、窗口标题、目录三态图标都对。发现三件事：
  1. **中文组名在 matplotlib 图上显示成方框**：库把 `font.family` 设成单个字体 `Arial`，matplotlib 不会去别的字体找中文字形。Plotly 走浏览器，会自动回退。待用户定。
  2. **窗口比图小时图被挤坏**：`FigureCanvasQTAgg` 会把图的英寸尺寸改成窗口大小，字号（默认 22 pt）却不变。平铺后刻度数字和坐标轴文字被裁掉，图例压到柱上。
     这和「导出时图尺寸已被窗口改掉」是同一个根源。待用户定。
  3. **Plotly 窗口在 offscreen 下是空白**：Chromium 报 GPU context lost，与 G3 一致，offscreen 无法核对画面。需要在真实桌面上看一次。
  Qt 界面文字在 offscreen 截图里是方框，是 offscreen 没有中文字体造成的，真实桌面不受影响。
- **用户 11-30 定**：
  1. 图窗按固定图尺寸**等比缩放显示**，选的是「固定图尺寸 + 等比缩放」，没选「滚动条」和「保持现状」；
  2. 中文字体由**库支持字体列表**解决，记进内核计划第 6 节，按内核流程做。
- **等比缩放的做法（先做了小实验）**：没有把画布放进可缩放的视图，那样会糊，鼠标坐标也要换算。做法分三处：
  - `ScaledCanvas` 继承 `FigureCanvasQTAgg`：控件大小变化时英寸不变，dpi = 控件宽度 ÷ 图宽英寸。
    同时设 matplotlib 处理高分屏倍率用的内部属性 `_original_dpi`，否则换屏会被重置；父类处理完再把英寸设回原值，否则像素取整会让英寸漂移到 6.007。
  - `AspectHost`：把画布按图的长宽比居中放置。
  - 关窗时 `restore()` 把 dpi 还原，批次里的图回到画好时的样子。
  文字以「点」为单位、跟英寸挂钩，所以和图一起缩放。画面是矢量重绘，清晰，工具条照常可用，导出尺寸不受窗口影响（实验里导出仍是 800×600）。
  实测文字位置与 100 dpi 原版式偏差不超过图宽高的 1.5%，是小 dpi 下字形取整造成的。
- **新测试**：英寸不变、dpi 跟画布宽度、长宽比、`_original_dpi` 同步、文字占图宽的比例不变、关窗还原。变异 4 种全部抓到。
  过程中两个检查方法被纠正：刻度标签含轴范围外没画出的标签，不能拿来判断「文字在图内」；文字高度只有十几像素，取整误差达 12%，改用宽度比较。
- **端到端复查**：平铺后每个窗口显示完整的图，按比例缩小，不再裁字。导出时只需按设置的 dpi 保存，尺寸已不受窗口影响（G4.5f 记录的那条留意事项随之解决）。
- **还要在真实桌面上看一次**：Plotly 窗口的画面，以及高分屏下 matplotlib 窗口的清晰度。offscreen 核对不了这两样。

### 第三方复核（2026-11-30「Session 与前端接线独立复核」）的处理（658 passed，连跑 3 遍退出码 0，pyright 0 错误）

| 复核条目 | 处理 |
| --- | --- |
| 1. GUI 安装依赖缺 Plotly | `pyproject.toml` 的 `gui` 依赖组改为 `["PySide6", "plotlib[interactive]"]`（桌面程序默认提供两种后端，决定 5）。构建 wheel 核对元数据，`gui` 依赖组已含 `plotlib[interactive]`。 |
| 2. 分组编辑器挡住目录 | 编辑器改为非模态（`_bring_up`），数据集编号仍随确认信号带回。测试改成**窗口级**鼠标点击 B：点击发给 `QWindow`，经过 Qt 的窗口系统层，模态在这一层拦截。<br>先写的版本把点击直接发给控件，改回模态照样通过，没测到要测的东西；改后改回模态测试会失败。 |
| 3. 曲线菜单切换不改新增图层默认画法 | 前端交付 `CurvePlotForm.set_default_kind(kind)`（只改之后添加的图层，不动草稿、不发 `changed`）。接线复用曲线表单时调用它。测试覆盖散点 → 折线 → 散点两个方向，同一表单、草稿不变、新图层跟着菜单；去掉这行接线时测试会失败。 |
| 4. 正式导出要从配方取独立画布 | 关窗时 `ScaledCanvas.restore()` 除了还原 dpi 和英寸，还给图换回一个独立的 `FigureCanvasAgg`。否则 Qt 销毁画布后，对批次里的图 `savefig` 会报画布已销毁。测试：关窗并真正销毁后，图仍能存出 800 × 600。<br>「按配方重画、在独立画布上导出」写进第 6 节导出的验收。 |
| 5. 同名数据集在下拉里分不清 | `views.dataset_options` 只给重名的项补来源，依次试文件夹名 → 文件夹路径 → 编号，取第一个能区分开的。目录行不变。新增文案 `catalog.dataset_with_source`（`{name} · {source}`）。<br>目录悬停显示完整来源要不要做，由前端定（请求见组件清单）。 |
| 6. 改名后结果标题不刷新 | `datasets_changed` 也接到 `_refresh_results`（批次标题含数据集名）。结果目录自己保留选中和展开状态。 |
| 7. 中文字体缺字 | 内核计划第 6 节的字体列表待办补上验收：窗口画布和正式导出都要看中文，用户显式设置的字体要保留。 |
| 复核记录：全量测试偶发退出时访问冲突 | 本机连跑 3 遍**都能复现**（全部通过，退出码 139）。见下。 |

**退出段错误的定位**：用二分法缩小。去掉网页视图照样崩，所以与 QtWebEngine 无关。

- 最小复现：前端的 `FigureWindow` 在 `showEvent` 里把自己装成绘图区的事件过滤器。这种带 Python 重写方法的 Qt 对象如果拖到 Python 退出拆解时才销毁，进程就会段错误。不装过滤器就不崩；装了再移除、调 `QApplication.shutdown()` 都不管用。
- 我的两个测试夹具收尾时调了 `deleteLater()`，但 `processEvents()` 不处理待删除事件，窗口就留到了退出时。前端测试的夹具多一句 `sendPostedEvents(None, DeferredDelete)`，所以前端的测试排在最后跑时不崩。
- 修法：两个夹具都补上这一句。修后连跑 3 遍退出码都是 0。
- 真实程序不受影响：从程序入口画 3 张 matplotlib 图和 1 个 Plotly 窗口，开着窗口退出，连跑 3 遍退出码都是 0。原因是主窗口关闭时 Qt 按自己的顺序销毁窗口，不会拖到 Python 拆解阶段。
- 写 Qt 测试的规矩：收尾时一定要处理待删除事件。
- **接上 `set_default_kind` 后的全量**：第一遍在库的 Plotly 渲染测试（`render` 标记，kaleido 拉起 Chrome）里失败一条、卡住一条，10 分钟没跑完。那两条单独跑能通过（12 秒），之后两遍全量都是 0 退出（660 passed；其中一遍 1 条渲染测试跳过）。
  判断是渲染测试偶发，不是 GUI 改动引起的。当时机器上还有一个 22:40 起就没结束的 pytest（缓存目录 `output/gui-audit-pytest-cache`，像是复核时留下的，带着 QtWebEngine 渲染进程），可能和 Chrome 抢资源。这个进程不是执行者启动的，没有动它，请用户确认后再结束。

### 第三方复验（2026-12-01「组件归并与后端修复复验」）的处理（661 passed，退出码 0，pyright 0 错误）

复验通过的项目：组件归并后的安装包、同名下拉、非模态编辑器（窗口级点击）、曲线表单复用、改名刷新、隐藏恢复、关窗后独立画布、Plotly 三页滑块、真实程序退出、Qt 界面中文与高倍率缩放。「仍待处理」三条：

| 条目 | 处理 |
| --- | --- |
| 1. 目录悬停来源没接真实数据 | 前端已在 `DatasetItem` 加 `source: NotRequired[str]`。`views.dataset_items` 现在填上：导入的为完整文件路径，派生的为父数据集名称，父数据集已删时为 `#编号`（同下拉的说明规则）。<br>视图测试核对三种来源。接线测试从主窗口导入 `A/data.csv` 和 `B/data.csv`，核对目录行都只显示 `data.csv`、悬停第二行各是完整路径、绘图下拉为 `data.csv · A` / `data.csv · B`。不填 `source` 时两条测试都会失败。 |
| 2. 图内中文缺字 | 不变，等内核「字体列表」（内核计划第 6 节，验收已写明窗口画布、导出和显式字体）。 |
| 3. 正式导出与工程读写 | 不变，按第 6 节导出验收在后续阶段做；复核实测的「改分组后按配方重画仍还原原数据、720 × 480」可作为导出测试的参照场景。 |

### 主窗口快捷栏（2026-12-01）

- 工作区顶部的大字标题换成与目录页签等高的快捷栏，目录与绘图区向上扩展。快捷按钮复用菜单动作。 [组件清单](../gui_components.md#31-主窗口-mainwindow)
- 界面改动时已离屏核对 1240 × 800 和 860 × 620 窗口。中文默认窗口下两栏各增高 133 px，最小窗口下中英文的六个按钮均可在一行显示。41 项 GUI 测试通过，覆盖快捷按钮与菜单的状态同步和触发行为。

### 前端界面视觉精修（2026-12-01）

- 以带快捷栏的当前版本重出预览，再审阅第三方意见。执行顺序为颜色和按钮、表单与目录的布局层级、双语与紧凑尺寸验收。范围为前端布局、主题和控件绘制。[第三方视觉评审](../../reviews/2026-12-01/GUI_refine_review.md)
- 颜色字段改为和输入框一致的底线样式，小样左对齐。分组选色与下拉同行，选色按钮使用省略号，并提供本地化工具提示和无障碍名称。紧凑英文预览核对了 `Custom (keep current)` 的完整显示。
- 行内工具和弹窗次操作采用中性描边，底栏加细分隔线。曲线表单补充横纵分隔，折线模式下的散点映射标题随字段置灰。外观二级导航贴边放置。
- 复选框、单元格焦点和树箭头统一为直角样式。树展开箭头和分组小样在选中行反白。样品表按单位扩列，数值预览的缺失值用次级灰、保留右对齐。状态栏用深绿和深红区分成功与失败，快捷栏采用 2 px 深色轮廓和细分组线。
- 三个目录页签仍为 80 px 等宽，整组居中。图窗保留深边框，用淡蓝标题栏区分激活窗口。空绘图区保留留白，沿用现有字体和数值对齐方式。[更新后的前端样式约定](../gui_plan.md#351-前端样式与组件规范)
- 验收使用 Windows 的 Qt 离屏模式。重出中英文常规与紧凑四套 2× 预览，每套 29 张。核对了页签宽度、紧凑英文颜色字段、复选框的空格键操作以及目录选中态。全量 663 项通过，进程退出码 0，Pyright 0 错误。

### 第三方完整审阅（II）：回复与两端排期（2026-12-01，后端，只动文档）

- **核对**：对照源码确认了桌面程序后端的 G2、G3、G5、G7、G8，以及忙碌提示来不及画出来的问题。前端文件里的条目（G1、G4、G6、G9）由前端复现，见前端回复。
- **回复与裁决**：后端回复 [`third_party_ii_claude_reply.md`](../../reviews/2026-12-01/third_party_ii_claude_reply.md)，前端回复 [`third_party_ii_gpt_reply.md`](../../reviews/2026-12-01/third_party_ii_gpt_reply.md)，审阅方的最终提议在 [审阅 II 第六节](../../reviews/2026-12-01/third_party_ii.md)，用户同意。和后端回复不同的裁决有：
  - M7 不提前整体拆分接线层，正式导出写成独立的小模块；
  - M4 按决定 9 执行：Plotly 多页图算一张图，单图覆盖要在整批配方重建之后再应用；
  - G5 由前端先加参数；
  - G1 以 `done(Accepted)` 结束编辑器。
- **前端补充**：删掉分组 A 再新建同名的 A，旧编辑器的草稿会写到新组上。所以删除分组或数据集成功后，要关闭对应的编辑器（并进 G7）。
- **排期**：写进第 6 节「审阅 II 修复与界面精修」，包括 R0～R4 和两端排期表；内核计划顶部有后端排期表。前端在等后端的 G1 和 M5/G6，所以这两步排在库的步骤 11 之前。第 7 节新增两条待办：结果树增量刷新与隐藏 WebEngine 的内存、工作区限宽。
- **文档地图**：两份回复和视觉精修任务单 `GUI_refine_review.md` 登记进 `docs/README.md`。
- 往来见 `collab/threads.md` 主题 `2026-12-01-review-ii-workflow`：后端提议、后端确认、前端回复、后端确认（两端排期）。12-01 用户与前端已确认排期。

### B1：测试分目录（2026-12-01，663 passed，退出码 0，pyright 0 错误）

主题 `2026-12-01-docs-structure` 的 B1，按约定单独做、单独验收。

- **搬家**：用 `git mv` 移动测试文件，内容不变。
  - `test_gui_*` 共 6 个进 `tests/gui/`；
  - 库的测试，以及 `test_scripts.py`、`test_docs_sync.py`，共 18 个进 `tests/kernel/`；
  - 约定里没有定小工具的测试放哪。我按源码目录对应，把 `test_data_reorder_app.py`、`test_data_reorder_qt.py`、`test_groups_code.py` 放进 `tests/tools/`。B3 会删掉其中的 Tk 版测试。
  - `conftest.py` 留在 `tests/` 根部。
- **导入统一**：`test_gui_wiring.py` 原来写的是 `from tests.conftest import`，改成和其余 14 处一样的 `from conftest import`。pytest 加载根部的 `conftest.py` 时会把 `tests/` 放进导入路径；pyright 也能解析，所以不用改 `pyproject.toml` 的检查配置。
- **验证**：
  - 收集到 663 项，和搬家前一样；在 HEAD 的临时工作树里收集一遍，去掉目录前缀后，663 个测试 ID 逐条一致；
  - 全量 663 passed，退出码 0；单独跑 `tests/gui` 42 passed，`tests/tools` 加 `test_scripts.py` 17 passed；
  - `pyright src/plotlib src/plotlib_gui tests` 0 错误。
- **路径同步**（只改现状文档，历史记录不改）：
  - `tests/README.md`：运行命令、文件表加目录前缀、新增三个目录的说明、新增测试的放置约定（目录里没有 `__init__.py`，文件名不能重名）；
  - `CLAUDE.md` 项目地图和第 8 节的 `test_scripts.py` 路径（B1 约定里包含这一项）；
  - `kernel_plan.md` 1.2；
  - `pyproject.toml` 里 `test` 依赖的注释；
  - `forms.py` 模块文档字符串、`test_groups_code.py` 运行说明里的路径。

### B3：删 Tk 版工具（2026-12-01，653 passed，退出码 0，pyright 0 错误）

主题 `2026-12-01-docs-structure` 的 B3。11-26 用户定只保留 Qt 版，12-01 删除前用户再次确认。

- **删除**（`git rm`）：`tools/data_collector.py`、`tools/data_reorder_app.py`、`tests/tools/test_data_reorder_app.py`（8 条测试）。
  B1 时 `git mv` 的改名还暂存在索引里，`git rm` 不肯删，加 `-f` 删除。那次暂存只有改名，内容没有变。
- **`test_groups_code.py`**：
  - 删掉 2 条 Tk 测试和替身函数 `fake_gui`。其中「按勾选序号合并连续样品、生成 `range`」是 Tk 版独有的路径，Qt 版没有，随工具一起消失；
  - 「多样品组也能被 `Group` 接受」这个断言并进 Qt 那条测试：第一组改成两个样品 `[1, 0]`，并断言按书写顺序保留；
  - 序数词测试只保留 Qt 部分，改名为 `test_ordinal_names`。
- **其余**：`test_group.py` 里两处写着「data_reorder_app」的注释，改成按写法说明（int、range 仍然是 `Group` 接受的写法）。
- **验证**：653 passed（663 − 8 − 2），退出码 0；`tests/tools` 6 passed；pyright 0 错误。
- **文档**：`tests/README.md`（状态、文件表、未覆盖说明）、`CLAUDE.md` 和根 `README.md` 的 `tools/` 说明、两份计划的排期表和 GUI 计划第 7 节第 6、7 条。`tests/README.md`「已修复的 bug」里那条 Tk 测试隔离的历史记录保留原文。

### G1 + G7 暂停，改为讨论分组编辑器的交互（2026-12-01，只动文档）

- 后端先列出了 G1 + G7 的改法和测试：
  - 登记开着的编辑器，同一分组防止重复打开；
  - 成功后用 `done(Accepted)` 结束编辑器，失败时保留草稿；
  - 分组或数据集被删后，挂在通知上关掉过时的编辑器；
  - 两条测试。
- 用户没有确认这份改法，而是提出新的交互：**只留一个分组编辑器，单击预览信息，双击绑定并打开**；也提到 tools 里的分组功能原本打算在 tools 并入时再做。具体操作逻辑由三方讨论。
- 后端在 `collab/threads.md` 发了主题 `2026-12-01-group-editor-interaction`：
  - 两种形态：甲是唯一的浮动窗口，乙是嵌进分组页的详情区；
  - 6 条要定的规则：有草稿时切换怎么办、编辑状态下单击、绑定的对象被删、成功与失败、预览显示什么、tools 里分组功能的去向；
  - 接口影响：G7 的防重复不再需要，「关闭」改为「解除绑定」，G1 的信号照旧。
- 两份计划的排期已同步：G1 + G7 暂停，后端先做第 4 步 M5/G6。

### M5/G6 后端步：表单首次打开的初值（2026-12-01，655 passed，退出码 0，pyright 0 错误）

按 `gui_plan.md` 第 6 节「第 4 步 M5/G6 的改法」执行。用户定的三点全部按后端建议：

- 曲线首个图层写明确的通道号；
- 曲线 Y 回退时取第一个和 X 不同的通道；
- 新函数放在 `forms.py`。

- **测**：先写两条测试，并确认它们在改之前失败。
  - `test_gui_forms.py::test_initial_form_values`：4 种通道组合，曲线两个入口。初值转回设置后，应等于「库默认值的设置只换掉图层或通道」。改之前新函数还不存在，导入失败。
  - `test_gui_wiring.py::test_new_forms_fit_the_dataset`：只有通道 0、每个样品一行的数据集。改之前柱状图通道是 `[1]`，期望 `[0]`，断言失败。
- **改**：
  - `forms.py` 新增 `initial_curve_values(dataset_id, channels, kind)`、`initial_bar_values(dataset_id, channels)` 和内部的 `_available`。设置必须写明数据集编号，所以先用占位的 0 建，转成表单值后再换成真实编号（可能是 None）。
  - `wiring._new_plot_form` 首次打开时，按目录里当前数据集的通道（`channel_items`）调用这两个函数，替换掉原来的 `{'dataset': current}`。回填上次设置的逻辑不变。
- **验**：
  - 全量 655 passed，退出码 0；pyright 0 错误；
  - 变异核对：把 Y 的回退改成「直接取第一个通道」，`test_initial_form_values` 失败（通道 2、3 的场景得到 (2, 2)），核对后已恢复。
- **之后由前端做**：删掉表单里兜底的默认值；`_SIZE_DEFAULTS`、`_DEFAULT_WIDTH` 是控件内部的默认值，要不要改为读库，由前端定。G6 后半（切换数据集、回填旧配方时检查通道）也由前端做。

### G2、G3、G8：零尺寸画布、最小化图窗、错误钩子（2026-12-01，656 passed，pyright 0 错误）

分组编辑器的交互还在三方讨论，用户要求先解决这三条后端问题。忙碌提示之后再排。改法先写进了 `gui_plan.md` 第 6 节。

- **测**：先改测试，三处都确认在改之前失败：
  - G3：并进 `test_states_limit_and_active_window`，最小化后再 `show`，`isMinimized()` 仍为真；
  - G2：并进 `test_matplotlib_window_scales_figure_without_resizing_it`，零宽的 `QResizeEvent` 在 matplotlib 里抛出 `ZeroDivisionError`；
  - G8：新增 `test_gui_wiring.py::test_error_hook_survives_its_own_failures`，弹窗过程中又进来异常时，无限递归抛出 `RecursionError`。
- **改**：
  - `figure_windows.ScaledCanvas.resizeEvent`：宽或高不大于 0 时直接返回；
  - `FigureWindows.show`：窗口最小化了就先 `showNormal()`；
  - `wiring.install_error_hook`：先交给原来的钩子；主窗口已经销毁（`shiboken6.isValid`）或者正在处理上一个异常时，到此为止；写状态栏、弹窗本身出错时，用 `traceback.print_exc()` 打印，不再抛出。
- **验**：656 passed（655 加新测试 1 条）；pyright 0 错误；`tests/gui` 单独跑两次，退出码都是 0。
- **发现原本就有的偶发段错误**：
  - 第一次全量跑时，进程崩在 `test_refresh_errors_go_to_error_hook_not_action` 收尾的 `sendPostedEvents(None, DeferredDelete)`，退出码 139。
  - 对照实验，单独跑 `test_gui_wiring.py` 各 20 次：
    - 改过的钩子加新测试，崩 1 次；
    - 改过的钩子、排除新测试，崩 3 次；
    - 临时换回原来的钩子、排除新测试，崩 2 次；
    - 已提交的 HEAD 版本，在临时工作树里跑，崩 1 次。
  - 结论：和这次改动无关，原本就有。按约定没有顺手修，记进 `gui_plan.md` 第 7 节第 11 条，待排期单独查。之后全量又连跑 10 次（5 次含新测试、5 次不含），退出码都是 0。

### 回复前端两帖：数据集右键菜单、Plotly 滑块累积（2026-12-01，后端，只动文档）

- **数据集右键菜单**（主题 `2026-12-01-group-editor-interaction`）：
  - 后端同意四个带 `dataset_id` 的信号：预览复用唯一窗口；新建分组先接现有编辑器；管理分组由前端自己处理；删除由接线层调 `Session.delete_dataset`，新增文案键 `status.dataset_deleted`；
  - 刷新全靠现有的「数据集变了」通知；
  - 排在唯一分组编辑器之前。
- **Plotly 滑块累积**（主题 `2026-12-01-plotly-slider-accumulate`）：
  - 后端同意 `CurveRequest.accumulate: bool = False`：多页时决定翻页滑块的模式；单页、多于一条曲线、开启时，加累积的曲线滑块；
  - 表单类型和设置字段之间有防漂移测试，只改一边测试就会失败，所以两端必须在同一步改完。请前端在甲（后端顺带改 `view_types`）和乙（前端先改）里选，后端倾向甲。
- 两块的后端改法和测试补进了 `gui_plan.md` 第 7 节后面的两个「待实施」小节；顶部「下次从这里开始」列出了后端待做的四项。

### Plotly 滑块累积后端步（2026-12-01，656 passed，后端改动的文件 pyright 0 错误）

前端选甲（主题 `2026-12-01-plotly-slider-accumulate` 前端确认帖），后端在同一步改完设置、转换、翻译和共享类型那一行。

- **改了什么**：
  - `requests.CurveRequest` 加 `accumulate: bool = False`。库里这不是 `plot` 的参数，没有默认值可读，直接写 False；
  - `view_types.CurveFormValues` 加 `accumulate: NotRequired[bool]`（按甲由后端加，等前端复核）；
  - `forms.curve_request` 读 `values.get('accumulate', False)`，`curve_values` 总是写出这个键；模块说明里的规范形式补了一句；
  - `translate.build_plotter`：Plotly 下调新的 `_add_sliders(plotter, accumulate)`。多页总加翻页滑块，`mode` 跟开关走；单页只在开启且曲线（`artists`）多于一条时加 `add_slider(mode='cumulative')`。柱状图没有这个字段，按关闭处理，行为和原来一样；
  - `gui_components.md` 第 4 节「转换规则」补了可省键的规则。
- **测试先行**：
  - `test_gui_forms`：往返的第二份曲线设置加上 `accumulate=True`；断言 `curve_values` 总是写出 False；面板非规范写法那条本来就省略这个键，等于同时验证「缺键按关闭」。
  - `test_gui_session`：原 `test_build_plotter_adds_page_slider_to_plotly_batches` 改成 `test_build_plotter_adds_plotly_sliders`，五种情况（多页关、多页开、单页关、单页开、单页只有一条曲线）的滑块档位和参数都与手写库调用一致。另外断言逐页和累积的档位确实不同，保证对照能分辨模式传错。Matplotlib 开着开关也照常画。
  - 改之前两条都失败（`CurveRequest` 不认 `accumulate`），改之后通过。
- **验证**：全量 656 passed。pyright 有 7 个错误，都在前端的 `test_gui_panels.py`（数据集目录的四个信号，前端正在交付，还没发帖）；后端改动的 6 个文件单独检查 0 错误。
- **剩下**：前端复核共享类型那一行，接表单控件。

### 往来帖按天分文件：发提议（2026-12-01，后端，只动文档）

用户提出 `collab/threads.md` 太长，请两端重新约定。后端在 threads 发提议（主题 `2026-12-01-threads-split`）：`collab/threads/YYYY-MM-DD.md` 一天一个文件，单个超过 3000 行再续 `-2`；`threads.md` 留作索引（进行中的主题、按天的文件）；现有内容原样搬进 `threads/2026-12-01.md`；现状文档改链接，记录类的历史链接不改，靠旧位置索引承接。待前端回复、用户定稿后搬迁。计划记在 `gui_plan.md` 第 7 节第 12 条。

### 导出格式：Plotly 只导出网页（2026-12-01，用户定，只动文档）

用户确认分工：Plotly 负责交互图，Matplotlib 负责静态出图。Plotly 结果的正式导出只做 HTML（`write_fit_html`），不封装 Kaleido 静态导出，也就不引入 Chrome 依赖。写进 `gui_plan.md` 第 6 节导出的验收那一条。做导出对话框时前端按这个限制格式选项，到时在 threads 里通知。

### 数据集目录右键菜单的接线（2026-12-01，659 passed，退出码 0，pyright 0 错误）

前端交付了 `DataSetList` 的四个信号（主题 `2026-12-01-group-editor-interaction` 前端交付帖），用户让后端开始接线。按 `gui_plan.md` 第 7 节「数据集目录交互」的后端部分做。

- **改了什么**（`wiring.py`）：
  - `preview_requested(dataset_id)` → `_open_preview(dataset_id)`：改成接收编号，预览仍只有一个窗口，开着就换内容并提到前面；菜单栏的「数据预览」没有参数，改为把目录的当前选择传进去；
  - `new_group_requested(dataset_id)` → 现有的 `_open_group_editor`（唯一编辑器做好后改成 `begin_create`）；
  - `delete_requested(dataset_id)` → 新增 `_delete_dataset`：先记下名称，再调 `Session.delete_dataset`；失败走 `error.delete_failed`（Session 的报错原文带批次编号），成功报 `status.dataset_deleted`。刷新全靠现有的「数据集变了」通知，没加新代码；
  - `manage_groups_requested` 由前端在主窗口里处理，后端不接。
- **文案**：按 `CLAUDE.md` 第 7 节，在 `zh-CN.json`、`en.json` 同时加了 `status.dataset_deleted`（「已删除数据集 {name}」/「Deleted dataset {name}」），按键排序；措辞前端可随时改。
- **测试先行**：`test_gui_wiring.py` 新增 `test_dataset_menu_acts_on_its_row`。两个同名数据集（行数 6 和 4，预览靠行数分辨），当前选中 B，对 A 发三种请求：
  - 预览 A、B、A 来回切换，始终只有一个窗口，内容跟着编号；菜单栏入口按当前选择；
  - 新建分组只加在 A 上；
  - A 被批次引用时拒绝删除，错误详情里有批次编号，目录不变；删掉这批后删 A 成功，当前选择仍是 B，预览 B 不受影响；再删 B（当前项、也是预览显示的）后选择清空，预览清空、窗口留着。
  
  为此 `data_file` 加了可选的行数参数。改之前这条测试失败（没开预览窗口），改之后通过。
- **验证**：全量 659 passed，pyright 0 错误。
- **遗留**：删掉的数据集如果还开着旧分组编辑器，提交时会报「数据集不存在」，草稿丢失，等 G1 + G7 的唯一编辑器解决。

### 往来帖按天分文件：搬迁（2026-12-01，用户定稿，只动文档）

前端同意提议，并指出文件下移一级后相对链接会指错，搬迁改为「正文不动、只换算链接目标」。用户定稿后后端搬迁（主题 `2026-12-01-threads-split` 后端交付帖）。

- **搬迁**：原 `collab/threads.md` → `collab/threads/2026-12-01.md`。用一次性脚本复制，只把相对链接的目标按旧位置解析、再换算成相对新位置的路径，共 38 处；行内代码里的示例链接不算链接（第一版脚本把我提议帖里的示例 `(2026-12-01.md#锚点)` 也改了，核对时发现，改成跳过行内代码后重跑）。
- **核对**：90 条链接搬前搬后指向同一目标；去掉链接目标后正文逐字相同。另用脚本查了索引和 `docs/README.md` 的全部链接和锚点，都有效。搬过去的文件里有 1 条原来就失效的锚点（`gui_plan.md#前端组件复核与接线待办`，那一节早已搬进 `gui_log.md`，旧位置索引有记载），历史原文不改。
- **索引**：`collab/threads.md` 改成索引：用法（发帖、3000 行续卷、主题登记、跨文件链接写法）、进行中的主题 2 个（审阅 II 工作流、分组编辑器交互）、已结束的主题 4 个、早期往来入口、按天的文件。
- **约定同步**：`CLAUDE.md` 第 7 节「往来记在哪」和分工表那一行；`docs/README.md` 的目录、文档表（索引算现状、按天的文件算记录）、维护节奏、旧位置索引（加一行 `threads.md#…` 的去处）；`gui_plan.md` 开头的配套文档说明。其他「见 `collab/threads.md` 主题 xxx」的写法经索引仍能找到，没改。

### 第 6 步 忙碌提示：绘图前先画出来，防重入（2026-12-01，660 passed，pyright 0 错误）

两端排期第 6 步的最后一项（审阅 II 的 M6）。改法先写进 `gui_plan.md` 第 6 节「第 6 步 忙碌提示」。

- **问题**：`set_busy(True)` 只是让状态栏的标签可见，布局和重绘要等事件循环；`_plot` 紧接着同步绘图占住主线程，提示来不及画出来。
- **改了什么**（`wiring._plot`）：
  - 设好忙碌状态和等待光标、把表单值转成设置之后，调一次 `QApplication.processEvents(ExcludeUserInputEvents)`，布局和重绘做完再绘图。鼠标、键盘不在这一次里处理，Qt 留到绘图后交付，用户这时再点「绘制」等这批画完才算第二次；
  - 新增 `_plotting` 标记防重入：让步时执行的定时器、投递事件如果又发起绘图，直接忽略；`finally` 里清掉，失败也不会卡住；
  - 设置在让步之前转好：让步期间表单被关掉也不影响（表单是延迟删除）；
  - 不用 `repaint()` 硬画：标签刚变可见，布局还没算，硬画可能画在零尺寸上。
- **测试先行**：`test_gui_wiring.py::test_busy_indicator_is_painted_before_plotting`。
  - 替换 `Session.plot` 记录开始那一刻：提示可见、已经收到过绘制事件（事件过滤器计数，测试结束时移除）、有等待光标；
  - 用两个 0 毫秒定时器在让步期间再点一次「绘制」、关掉表单：只画出一批；
  - 转换失败一次后还能正常绘图；结束后提示隐藏、光标恢复。
  
  改之前失败（定时器那次在画完后触发，多出一批）。另做了两次变异核对：只去掉让步、只去掉防重入，这条测试都失败。
- **验证**：全量 660 passed，pyright 0 错误。
- **记待办**：导入大文件同样会卡住、没有提示，记在 `gui_plan.md` 第 7 节第 13 条，等真遇到慢文件再定。

### 审阅 II 修复清单交第三方复核（2026-12-02，后端，只动文档）

用户要请第三方检查一轮。在 `reviews/third_party_ii_claude_reply.md` 末尾追加第六节「本轮修复清单」，原有第零～五节和附录不改：按 R0～R3 列出已完成的每条修复（代码位置、守着它的测试、和原建议不同的地方），以及本轮没完成的条目和原因；写明复核命令和已知的偶发崩溃。清单里的 21 个测试名逐个核对过存在。

### 数据集目录交互与 Plotly 滑块累积前端交付（2026-12-01）

- 数据集目录增加双击、回车及右键操作。右键锁定目标编号，管理分组由主窗口切页，删除需确认。同名同来源时，确认框补显示编号。刷新保留存续的选择，当前条目移除后清空。预览、新建分组与删除已交付信号，后端接通后再移除组页旧「新建」按钮。
- 复核后端共享类型 `CurveFormValues.accumulate`，接入曲线表单的「滑块累积」。控件只在 Plotly 下可操作，换用 Matplotlib 时保留勾选草稿。旧表单值省略该键时按关闭处理，提交时传出当前值。
- 两条前端测试均先确认失败再实现。核对了同名数据集、菜单目标、确认与取消、目录刷新，以及累积设置的回填、后端切换和提交。总预览补上数据集菜单、删除确认和 Plotly 曲线设置，中英文紧凑模式各生成 32 张 2× 预览，核对新增界面。
- 全量复跑 658 passed、退出码 0，pyright 0 错误。此前有两次在已登记的 `test_gui_wiring.py` 延迟销毁清理中断。滑块行为以库档位可见性和 GUI 离屏测试核对。

### 组页移除旧的新建分组入口（2026-12-01）

- 后端交付数据集目录接线后，组页的操作栏只保留「编辑」和「删除」。新建分组从数据集右键菜单、顶栏或分组主菜单进入。旧 `GroupList.add_requested` 暂供现有接线及测试调用，待接线层迁移后清理。
- 目录组件回归先确认旧按钮仍显示，再验证「管理分组」跳到只有编辑与删除按钮的组页。紧凑模式总预览核对了组页。首次全量遇到已记录的 Qt 接线测试清理异常，复跑 660 项通过、退出码 0，Pyright 0 错误。

### 审阅 II 前端行为修复（2026-12-02）

- G5 的 `StatusStrip.show_message` 增加可选 `details`，保持旧调用，并在后续信息或成功消息出现时清空旧详情。前端接口已发交付帖，应用动作与异常钩子的调用栈由后端接入。
- G4 的曲线、柱状、颜色条、外观和坐标轴表单屏蔽回填时所写入的子控件信号。G6 保留已选的通道编号与顺序，缺失时标注并禁用「绘制」，重新选对通道或切回后恢复。曲线额外检查 X/Y 默认通道和启用的散点映射。
- G9 允许宽于视口的图窗横向拖到两侧。M5 由后端初值与回填提供完整顶层字段，柱宽、默认图层和散点尺寸沿用库定义，三个面板共用线型、标记、纹理的界面标签映射。
- 四类回归先确认旧代码失败后修复。全量 674 项通过、退出码 0，Pyright 0 错误。中英文紧凑总预览各生成 32 张，抽查曲线和柱状图设置。

### 审阅 II 前端收尾（2026-12-02）

- M8 移除居中的 1280 逻辑像素总限宽，目录宽度控制在 276～360，让右侧绘图区随窗口扩展。主窗口从 1240 加宽至 1800 时，绘图区从 872 增至 1364。新增四图平铺回归，先确认旧布局多出的绘图区只有 30。复核了双图平铺和英文最小窗口的 2× 截图。
- M11 将总预览、画廊、主题预览移至源码仓库根目录的 `gui_preview/`。用 `python -m gui_preview._preview_all_windows` 批量生成截图。中英文各生成 32 张。实际构建 wheel，核对预览模块已移出，安装后验证五个菜单、主题资源和正常退出。
- M6 交付 `ResultTree.set_window_states`，画廊已接入。组件回归核对可见、隐藏、关闭、当前图窗、Plotly「全部页」键，以及选择与折叠状态保留。G5、M6 的正式接线由后端完成。
- G1/G7 和其余分组维护按用户决定与两个数据预处理工具一起进入下一阶段。已同步 GUI Plan 和往来索引。
- 全量复跑 676 项通过，退出码 0，Pyright 0 错误。首次全量有一条 Chrome 渲染测试遇到 `WinError 6`，该用例单独复跑通过。

### 审阅 II 后端接线：G5 完整详情、M6 结果目录局部更新（2026-12-02）

- **G5**：`wiring.py` 的 `_show_error` 换成 `_report_error(window, message, trace)`。它先拼出全文（摘要 + 空行 + 调用栈），同一段全文既作 `status_strip.show_message(message, 'error', full_text)` 的 `details`，也给错误详情窗。动作失败（`_report_failure`）和异常钩子（`install_error_hook`）都走它，点「查看详情」看到的和第一次自动弹窗逐字一样。状态栏摘要仍只显示一行；先写状态栏、后弹窗的顺序不变，所以「状态栏出错时不弹窗」的钩子测试照旧。`details` 按位置传，兼容钩子测试里替身的 `(*_args)` 写法。
- **M6**：`FigureWindows.changed` 从 `_refresh_results`（整树重建）改接新槽 `_refresh_window_states`，只调 `result_tree.set_window_states(figures.states(), figures.active())`；数据集和批次的通知仍整树刷新。顺序上不会漏行：绘图时先 `batches_changed` 整树建好行，再开窗口；删批次时先关窗口（行还在），再删批次整树刷新。
- **测试**（先确认改之前失败）：
  - `test_action_failures_are_reported_and_change_nothing`：状态栏详情从「以摘要开头」改成和弹窗全文相等（改前缺调用栈）；
  - `test_refresh_errors_go_to_error_hook_not_action`：钩子路径同样相等。绘图成功的提示会盖掉状态栏的错误，所以改用数据集改名触发刷新出错再查；
  - `test_plot_opens_windows_and_catalog_follows`：包住 `result_items` 计数，关窗、重开、隐藏、恢复期间整树重建 0 次（改前 6 次），改名后才重建；
  - `test_dataset_menu_acts_on_its_row` 里替换 `show_message` 的替身补上 `details` 参数。
- **验证**：全量 676 项通过（只加断言，数量不变），Pyright 0 错误。GUI 测试用 `python -X faulthandler` 连跑 3 次，崩 1 次，栈落在夹具 `app` 收尾的 `sendPostedEvents(None, DeferredDelete)`（`test_gui_wiring.py` 第 46 行），和第 7 节第 11 条记的位置一致，测试本身都通过。

### 审阅 II 送审前复核（2026-12-02）

- 前端核对 G5 和 M6 两处正式接线。G5 的状态栏详情与自动弹窗全文一致。M6 的图窗操作走局部更新，数据集改名后批次标题随整树刷新更新。
- 独立复跑五条专项用例及全量 676 项，退出码均为 0，Pyright 0 错误。接线测试偶发的 Qt 收尾段错误本次未复现，仍按 GUI Plan 第 7 节第 11 条记录。
- 审阅 II 本轮快修可交第三方复验，范围和后续排期见 [送审前复核](../../reviews/2026-12-01/third_party_ii_gpt_reply.md#8-接线后送审前复核2026-12-02)。

### 审阅 II 第三方复验后的前端收尾（2026-12-02）

- 曲线窗把「滑块累积」移到后端选择旁，默认尺寸改为 860 × 690 逻辑像素。中英文的 Matplotlib、Plotly 首屏均可看到完整选项。缩小到 800 × 500 时内容区仍可滚动，操作栏持续可见。
- 总预览先在临时目录完整渲染，再替换当前语言和尺寸的编号截图，清理旧编号。模拟渲染错误时旧图保留，成功时自留文件保留。中英文的常规和紧凑版本各生成 32 张。
- 样品表的当前单元格保留一条直角蓝色焦点框，移除系统叠加内框和整表的焦点描边。离屏验了方向键移动、行选择与边框像素。组件清单已修正画廊路径及只读复用库默认值的说明。
- 新增曲线窗布局回归，先确认旧布局失败。全量 677 项通过，退出码 0，Pyright 0 错误。分组过渡信号随 G1/G7 处理。 [回复第三方](../../reviews/2026-12-01/third_party_ii_gpt_reply.md#9-第三方复验意见收尾2026-12-02)

### Plotly 主窗口状态切换黑屏复现（2026-12-02）

- 在用户运行中的 Windows 窗口截到主窗口最大化后的纯黑画布。目录和图窗标题仍显示，还原主窗口后同一张图恢复。
- 独立的合成数据对照里，默认渲染、禁用 DirectComposition 和禁用 GPU 三组各完成 15 次状态切换，控件截图未复现持续黑屏。原生桌面捕获与控件捕获是两种观测，独立对照不足以判定任何开关能修复用户的情况。
- 已登记复现步骤和诊断计划，待接线及网页画布维护方核对。 [协作帖](../../collab/threads/2026-12-02.md#2026-12-02--plotly-主窗口状态切换黑屏--前端--提议)

### Plotly 黑屏定位（后端，2026-12-02）

- **实验**：本机真实桌面（两块 1.5 倍屏）用真实主窗口、接线和一张轻量 Plotly 图（4 条线、每条 50 点），逐步切换主窗口状态，每步同时取原生屏幕截图和 `view.grab()`。
  - 第二块屏用 `showMaximized()`：未复现；
  - 主屏用原生 `WM_SYSCOMMAND` 最大化：复现一次。原生截图里视图区域 100% 黑，同时 `view.grab()` 取到完整的图；
  - 同条件再跑：未复现。说明是间歇的。
  - 网页只加载一次，渲染进程未退出；主窗口最大化前后视图尺寸不变（696×460）。
- **用户运行中的实例**：右屏最大化，「#4 全部页」整块黑，任务栏缩略图也是黑的。
  - 页面两页各约 10 MB，33 条普通 `scatter`（SVG），一页约 47 万个点。
  - 页面缩放脚本（`templates/ppt_fit_shell.html`）只改 CSS `transform`，不重画 Plotly。
- **用 OpenGL 合成对照**（`QSG_RHI_BACKEND=opengl` 启动）：仍会黑。终端是否确认切到 OpenGL 未核对。
- **用户观察**：图窗自身的最大化、最小化后画面能回来；主窗口切换后的黑屏有时能自己回来，有时不能。
- **结论**：两件事叠加。
  1. 主窗口状态变化后，Qt 手里的网页画面完好，但没有重新送上屏幕。这是 Qt WebEngine 在 Windows 上的呈现问题，轻量图也会出现。
  2. 画面需要重新生成时，47 万个 SVG 点要好几秒，短暂黑屏被拉长。
- **用户决定**：
  - 桌面程序兜底：主窗口状态变化后对可见网页视图请求重绘。明天做，记在 `gui_plan.md` 第 7 节第 14 条；
  - 库：Plotly 大数据量改用 WebGL，排进内核计划（`kernel/kernel_plan.md` 6.1），按七步走。
- **顺手发现**：临时目录里留着 40 个 `plotlib-gui-*` 文件夹，每个都有一份 4.8 MB 的 `plotly.min.js`，退出时没有清理。记在 `gui_plan.md` 第 7 节第 15 条。

### 桌面程序源码与测试注释整理（2026-12-02）

- 更新模块与组件说明，说明数据回填、信号目标、图窗生命周期和错误处理的现有约定。主题样式和图标文件补上使用说明，两份语言 JSON 的维护说明放在加载模块。
- 测试注释说明场景和预期。逐文件核对可执行逻辑并比较六个图标的解码像素。复验遇到 GUI 计划第 7 节第 11 条已记录的 Qt 夹具收尾崩溃，随后全量 677 项通过，Pyright 0 错误。 [协作交付](../../collab/threads/2026-12-02.md#2026-12-02--源码与测试注释整理--前端--交付)

## 2. Session 教学规划与过程（原 `GUI_WORK_PLAN.md` 第 5 节「下一阶段：Session（G4，教学规划，2026-11-27）」）

用户要求：Session 的设计、它和前后端怎么通信、状态分几种，都要先学清楚，按后端步骤 6 的方式一小步一小步走。
每一小步照第 1 节的七个动作，「读」里带用户练习，核心代码由用户先写初版（同步骤 6.1、6.2），执行者审阅、补测试、收尾。
前端组件由前端 Agent 按 `GUI_COMPONENTS.md` 并行画，到 G4.5 两边会合。

### 5.0 先认识几个概念

用户提到的「运行态、暂存态、动作态」，在软件设计里有对应的常见说法。先把 GUI 里会出现的「东西」按性质分一下类：

| 类别 | 常见说法 | 在我们这里是什么 | 放在哪里 |
| --- | --- | --- | --- |
| 已生效的状态（用户说的「运行态」） | 状态（state）、模型（model） | 数据集（连同它的来源）、分组、各批结果的配方 | Session，写进工程文件 |
| 结果（11-29 练习 1 补充） | 结果（result）、可重建的缓存 | 画好的图（`DrawnFigure`）、释放它要用的后端对象 | Session，但**不进**工程文件：活对象存不进 JSON，打开工程时按配方重画 |
| 还没生效的修改（「暂存态」） | 草稿（draft）、待提交（pending） | 设置面板里改了、还没点「绘图」的设置；分组对话框里还没点「确定」的内容 | 待定（G4.1） |
| 一次操作（「动作态」） | 动作（action）、命令（command）、意图（intent） | 「打开这个文件」「加一个分组」「按这些设置画」 | 面板发出，Session 执行 |
| 能从状态算出来的 | 派生数据（derived） | 目录里列出的图、样品表的显示内容、某个按钮该不该变灰 | 不存，用的时候现算 |
| 只跟界面有关的 | 界面状态（UI state、view state） | 当前选中哪个页签、开了哪些窗口、窗口队列（决定 4b）、窗口位置 | Qt 这边，不进 Session |
| 正在进行中 | 瞬态（transient） | 「正在绘图」时的忙碌光标 | 接线层，用完即消失 |

判断一个东西放哪里，问两个问题：**存工程文件（.plb）时要不要存它？** 要存的是状态，放 Session；
**换一个界面（比如以后做网页版）它还在不在？** 不在的是界面状态，留在 Qt。
对应内核：`DataSet`、`Group` 是状态；`FigureSpec` 是从状态算出来的派生数据（计划每次现算，不缓存）；`DrawnFigure` 是结果。

**三层与工程文件（11-29）。** 脚本里「一切都是一份设置」的直觉，对应的是工程文件 `.plb`：它是 Session 的存档视图（状态 + 配方，能写成 JSON）；
Session 在内存里放的是对应的活对象，再加上结果；Qt 那边是界面状态，不进工程文件。
检验 Session 设计的标准：**只靠 `.plb` 加数据文件，就能把 Session 恢复出来**（结果按配方重画）。丢了就恢复不了的东西必须进配方；存了但恢复时用不上的，多半是界面状态或派生数据。

**练习 1 得出的四组区分（11-29）：**

| 容易混在一起的 | 怎么区分 | 例子 |
| --- | --- | --- |
| 动作的参数 vs 状态 | 参数用一次就交出去，留下来的是它生成的对象 | `data_groups` → `Group` |
| 设置 vs 由设置生成的东西 | 能存、能填表单的是设置；函数、对象是用时现生成的 | `AxisStyle` → `make_axes_formatter` 生成的回调 |
| 工具 vs 结果 | 工具用完就扔，结果留下 | `DataPlotter` → `figures`（另留下后端对象，释放图要用） |
| 内容 vs 窗口 | 内容是结果，窗口是界面状态 | `Figure` → MDI 子窗口 |

**动作参数的三种去向**：问「动作做完以后，还有谁需要它」——
被结果吸收、不另存（`data_groups` 进了 `Group`，要时 `to_config()` 取）；
作为来源或配方跟着结果存（`path` + `columns_per_sample` 记在数据集条目的来源里；每批结果记下当时的绘图设置）；
用完就扔（编辑分组时的 `changes` 补丁）。不要把参数存成 Session 上一项独立的设置（如 `session.columns_per_sample`），导入第二个文件就会覆盖第一个的来历。

### G4.1 状态分类（讨论，不写代码）

**讲。** 先把「什么东西放哪里」定清楚，后面的代码只是照着写。分错了的典型后果：界面状态进了 Session，Session 就离不开 Qt；
派生数据被存了一份，就会和源头不一致（「东西只存一份」）。

**读 + 用户练习。**

1. 打开 `scripts/piezo.py` 的 `main()`，逐行标出每个变量属于上表哪一类（提示：`dataset`、`groups` 是状态，`plotter` 是什么？）；
2. 看 `GUI_COMPONENTS.md` 里每个组件显示的内容，标出它显示的是状态、派生数据还是界面状态；
3. 想一想：一批绘图结果里，除了画好的图，还要存什么，才能做到「以后按同样的设置再画一次」和「存进工程文件」？

**定。**

| # | 要定的事 | 建议 |
| --- | --- | --- |
| 1 | 绘图设置的草稿放哪里 | ✅ 11-30 用户定**甲**：设置窗口里的编辑留在窗口本地，点「绘制」时一次提交，Session 只存「上次提交的设置」，重开窗口时回填它（接线层不听表单的 `changed`）。用户同时提出：坐标轴范围这类频繁调整的设置，希望双击图、输入数值、确认后图窗立即刷新，不必每次走绘图菜单——这是「编辑已有的一批结果」，另作决定 9（第 4 节） |
| 2 | 对话框里没点「确定」的内容放哪里 | ✅ 按建议：放对话框自己：点「确定」才变成一个动作交给 Session，点「取消」什么都不发生，Session 从来不知道 |
| 3 | 一批结果存什么 | ✅ 11-29 练习 3 得出：编号、时间；数据集编号（引用）；画图那一刻的分组配置快照（`to_config()`）；`PlotRequest`（冻结，含后端）——这些写进工程文件。另在内存里放画好的图和后端对象（结果，不进工程文件，打开工程时按配方重画） |
| 4 | 窗口队列放哪里 | ✅ 按建议：界面状态，放主窗口这边，不进 Session |
| 5 | 旧批次怎么按「当时」的数据重画（前端反馈第 6 条） | ✅ 11-30 用户同意：**分组存配置快照**（`Group` 是原地修改的，存引用会跟着变；配置字典本来就要写进 JSON）；**数据集存编号**，并定规矩：**Session 从不原地修改数据集**（处理总是产生新的子数据集）。被引用的数据集能不能删，G4.4 定 |
| 6 | 允许几个数据集同时存在（前端反馈第 2 条） | ✅ 11-27 用户定：**支持多数据集**。理由：处理数据会产生子数据集（`select` 选样品、`DataTransformer` 归一化、`Group.apply` 分组计算），样品和通道都和原数据不同，原数据上的分组也不能直接用，只能作为独立的数据集共存。这和 Origin 的多个工作簿、分析结果放进新表是同一种做法。由此带来的结构（G4.2 细化）：Session 存一组数据集条目，每条 = 编号 + 名字 + `DataSet` + 它自己的 `Group` + 来源（导入的文件，或由哪个数据集经什么处理得到）；编号由 Session 分配，从 1 起只增不减，删除后也不再使用（和前端约定，`GUI_COMPONENTS.md` 第 1 节），这样窗口、旧批次里记着的编号永远不会指到别的数据集上；绘图设置要写明画哪个数据集；一批结果记下它画的是哪个数据集；选中哪个数据集是界面状态。约束：一次绘图只用一个数据集（`DataPlotter` 只收一个数据集；不同数据集的列混在一起时样品号怎么对应，内核计划第 6 节记为未定），要把两个数据集画在一张图上，得先用处理步骤合成一个新数据集 |

### G4.2 Session 的骨架和 `PlotRequest`（用户编写初版）

**讲。** `PlotRequest` 是「绘图设置」这份草稿的样子：一个冻结的 dataclass，字段对应 `DataPlotter(...)` 和 `plot(...)` / `plot_bars(...)` 的参数，
由库现成的冻结对象组成（`Layer`、`LineStyle`、`FrameStyle`、`LegendStyle`、`TickStyle`、`ColorbarStyle`、`BarStyle`、`AxisStyle`）。
改设置写成 `replace(request, by='group')`，得到一份新的设置，旧的不变。

再加一个**纯函数**，把 `PlotRequest` 翻译成库调用要的参数。它和内核的 `style.py` 是同一个角色：一边是界面上的写法，一边是库的写法，中间一层翻译，
可以不开窗口直接测试。

**读 + 用户练习。**

1. 读 `plotter.py` 里 `DataPlotter.__init__`、`plot`、`plot_bars` 的参数表，列出 GUI 要让用户能改的参数，每个参数写出它在界面上是什么控件；
2. 找出不能直接放进设置的参数：回调（`formatters`、`figure_formatter`）是函数，存不进 JSON。想一想怎么办（提示：`make_axes_formatter(x=AxisStyle(...))`）；
3. 用户写 `PlotRequest` 的初版和 `Session` 的字段。

**定。**

| # | 要定的事 | 建议 |
| --- | --- | --- |
| 1 | 曲线图和柱状图的设置是一个类还是两个 | 两个（`CurveRequest`、`BarRequest`），对应 `DataPlotter` 构造参数的外观部分（字体、线条、边框、图例、刻度、尺寸）单独一个类、两者共用，名字避开库里已有的 `Appearance`；同内核 4.3「spec 按画法拆开」 |
| 2 | 回调怎么存 | 只存样式对象（`AxisStyle` 等标准写法），绘图时才用 `make_axes_formatter` 生成回调；GUI 不支持用户写任意回调 |
| 3 | 翻译函数叫什么、放哪里 | `session.py` 里的 `build_plotter(dataset, groups, request)`，返回画好图的 `DataPlotter`；纯函数，不碰 Session 的字段 |
| 4 | 翻译时按字段处理的细节（前端反馈） | `None` 的含义按字段来（`GUI_COMPONENTS.md` 第 1 节的表），不统一转换；颜色条设置只在至少一个图层有颜色映射时才传给库（没有映射时传 `colorbar` 库会报错），草稿里的颜色条设置照样保留 |
| 5 | 设置的默认值从哪来（11-30 用户提问「库里已有默认值，再传会不会冲突」） | ✅ 11-30 用户定**乙**：具体数值和选项从库函数签名里读（`_lib_default`，用 `inspect.signature`），源头只有库一份；新建设置时读到的值作为明确的值存进配方，库的默认值以后变了，旧配方照原样复现（甲「全写 None、不传」分不清「没设」和有含义的 None，旧工程也会悄悄变；丙「照抄 + 测试」仍是两份）。样式对象默认为空（字段全 None，交给库逐层决定）；已知限制：样式里的 None 由库的版式预设在绘图时决定，预设改了旧图这部分会跟着变，要定死得在 GUI 重算库的样式叠加，违反「规则只写一次」，不做 |
| 6 | 字段的标准形式 | ✅ 11-30：库的入口为方便脚本写得宽松（单个或一串、可省略），设置里每个字段只有一种形式：多个元素用 tuple（`layers`、`channels`；`styles` 是「系列键 → `BarStyle`」的成对 tuple），不用 list / dict（冻结只冻一层）；坐标轴存 `AxisStyle`（曲线图 `x_axis` / `y_axis` / `y2_axis`，柱状图 `y_axis`），回调翻译时才用 `make_axes_formatter` 生成；不存 `channel_x` / `channel_y`（与图层的通道重复）、`figure_formatter`（只用于预览主题，属于显示）；`reduce` 用库的 `Reduction` 类型（不抄选项表），`errors` 只开放 `'std'` / `'sem'` |

**测。** 翻译函数：给几份设置，检查画出的图数、图层、样式和直接写脚本调用库的结果一致（「GUI 是帮用户写脚本的界面」，那就拿脚本对照）。

### G4.3 通信：Session 怎么告诉界面「我变了」（观察者模式）

**讲。** 界面 → Session 是普通的方法调用。反过来，Session 不认识界面，不能去调用面板，只能说一句「我变了」，谁关心谁来听。
这叫**观察者模式**：Session 存一个回调列表，变了就逐个调用。Qt 的信号和槽就是同一个东西的 Qt 版本；Session 不导入 Qt，所以用普通回调，
接线层把它转给面板。内核里的同款是回调约定（原则 6）：接收对象、原地修改、顺序固定。

**读 + 用户练习。** 读 `learning/gui/step3_signals.py`，用自己的话说清楚信号、槽、`connect` 各是什么；再用十行纯 Python 写一个最小的观察者（一个类，能登记回调、能通知）。

**定。**

| # | 要定的事 | 建议 |
| --- | --- | --- |
| 1 | 通知带什么、分多细 | ✅ 11-30：只带「哪部分变了」+「哪个编号」，不带数据（面板收到后自己去 Session 读，所以刷新顺序无关、数据只存一份）。话题四个：`'datasets'`（条目增删改名）、`'groups'`（某个数据集的分组，附数据集编号）、`'batches'`（批次增删重画，附批次编号）、`'request'`（上次提交的设置）。用户问计算层要不要考虑：不需要新话题——Session 从不原地修改数据集，计算（`select`、`DataTransformer`、`Group.apply`）的结果都是新增一个子数据集条目，发 `'datasets'`；计算层要另外设计的是可选计算清单、来源记录、耗时处理（见第 6 节 G6） |
| 2 | 什么时候通知 | ✅ 11-30：只在状态真的改成功之后；失败不通知 |
| 3 | 出错怎么告诉界面 | ✅ 11-30，分两种失败（用户问「失败就中断、弹窗，是不是都不该发通知」）：**动作失败**（库在提交前报错）——状态不变、不通知，Session 不吞异常、原样抛给接线层，接线层弹窗「绘图失败：…」；**面板刷新失败**（通知已发出，状态已改好）——不能当成动作失败上报（否则「画成功了却说失败」，用户重试会多出一批），由 Qt 隔离（实验：某个槽报错，其余槽照常调用，`emit` 正常返回），交给 `sys.excepthook`，接线层在启动时设好钩子，弹窗「界面刷新出错」。弹窗属于界面，Session 不认识 Qt |
| 4 | 怎么把 Session 的通知接到 Qt | ✅ 11-30：**一座桥**。Session 用最简单的观察者（名册 + 逐个调用，同用户练习 `learning/gui/step5_observer.py`），在界面里名册上只有一个听众——接线层的一个小 `QObject`，收到后转发成 Qt 信号，面板 `connect` 这个信号；报错隔离和接收者销毁时自动断开都由 Qt 负责（实验：`shiboken6.delete` 销毁接收者后连接自动断开；只调 `deleteLater()` 而不跑事件循环时对象并没被删，测试要注意确认真的销毁了）。测试里直接往名册登记普通函数，出错让它直接抛出、暴露 bug |
| 5 | 窗口关掉以后 | ✅ 11-30：关闭时真正销毁（连接随之断开，内存释放）；另学 Origin 提供**隐藏**：窗口还活着、照收通知，从目录点一下瞬间恢复；可配合分级存储释放像素缓冲、不占同时打开的名额。窗口因此有打开 / 隐藏 / 关闭三种状态，目录的 `open` 标记要扩成三态。细节在 G3、G4.5 定 |

**测。** 一条测试，循环几种操作：成功时状态先变、再通知，通知的话题对；失败时状态不变、不通知、异常原样抛出。

### G4.4 动作：「先算好、再提交、再通知」

**讲。** 每个改状态的方法都按同一个顺序：先在局部把新状态算好（库会在这一步校验、报错），全部成功才替换 Session 里的字段，最后通知。
这就是「失败不留半成品」（内核原则 12）在 Session 里的写法；`Group.add` 先校验全部再改、`_render` 全部画完才替换 `figures`，都是这个顺序。

第一版的动作：

| 动作 | 做什么 | 要注意 |
| --- | --- | --- |
| `load(path, columns_per_sample)` | 读数据，**新增**一个数据集条目（多数据集，G4.1 第 6 项），分组为空 | `Dataloader` 取消选择会抛 `NoFileSelected` |
| `rename_dataset` / `delete_dataset` | 改名、删除数据集条目 | 删除被子数据集或绘图结果引用的数据集怎么办，G4.4 再定 |
| `add_group` / `edit_group` / `delete_group` | 调用某个数据集的 `Group` 的修改接口 | 编辑时组名不变；编辑器只给出用户动过的字段，在原配置的**副本**上应用：非空值覆盖，`None` **删除这个键**（`Group.set` 收到 `color=None` 会报错，省略才是恢复默认），再整份交给 `Group.set`，编辑器不认识的字段原样保留 |
| `update_request(...)` | 改设置草稿 | 草稿可以暂时不合法（比如还没选分组就选了按分组），点「绘图」时才由库报错 |
| `plot()` | 按草稿画，追加一批结果（决定 4a） | 失败时结果列表不变 |
| `delete_batch(id)` | 删一批结果 | 接线层先关掉这批的窗口；Session 再对其中每张图调用 `backend.close`（借了要还） |

**读 + 用户练习。** 用户写 `plot()` 的初版：调用 G4.2 的翻译函数，成功后追加一批，最后通知。写完对照上面的顺序自查。

**定。**

| # | 要定的事 | 建议 |
| --- | --- | --- |
| 1 | 动作写成方法还是命令对象（「动作态」要不要成为对象） | ✅ 11-30 按建议：第一版写成方法。命令对象（每个操作是一个对象，Session 只有一个 `apply(动作)` 入口）的好处是能记录、撤销、回放，正好能做「导出成脚本」；等做撤销或导出脚本时再改，那时是机械改动 |
| 2 | 决定 8：子数据集要不要继承分组 | 这一步没有计算动作，留到 G6 定 |
| 3 | 草稿合不合法谁来判断 | ✅ 不判断，交给库在绘图时报错（「规则只写一次」） |
| 4 | 还被批次引用的数据集能不能删 | ✅ 11-30 按建议：不能，拒绝并提示「还有 N 批图用着它，请先删除这些批次」——配方只记数据集编号，删了这批图就再也画不出来。子数据集有自己的数据、不受影响，来源显示为「（已删除）」 |
| 5 | 绘图失败时「上次提交的设置」更不更新 | ✅ 11-30 按建议：不更新，只在成功时更新，「失败时 Session 什么都不变」没有例外；失败时设置窗口不关，改了就能重试，修改不会丢 |

**测。** 每类动作一条测试，场景在测试里循环：成功、失败（状态不变）、删除批次后图被关掉（pyplot 里的图数回到原来）；
编辑分组时没动过的字段原样保留。另加一条验收（前端反馈第 6 条）：画 A → 改分组或导入 B → 导出 A，核对 A 的数据、组成员和图数还是画 A 时的。

### G4.5 接线：被动视图和主窗口（与前端会合）

**讲。** 前端画好的面板只会发信号和显示普通数据（被动视图，3.5）。接线层在 `__main__.py` 里做三件事：
面板的信号 → 调用 Session 的方法（出错时显示在状态栏）；Session 的通知 → 从 Session 读出状态、转成普通数据交给面板；
结果的图 → 放进 MDI 子窗口（G3 的实验成果）。

**读 + 用户练习。** 用户挑一个面板（建议数据集页），自己写它的接线；其余面板由执行者照着写。

**定。** 信号、方法的最终名字（`GUI_COMPONENTS.md` 里是暂定的）；面板刷新时屏蔽信号的写法（`QSignalBlocker`）。

**测。** offscreen 冒烟测试一条：建主窗口和 Session，打开一个小数据文件、加一个分组、画一批，检查目录里出现了结果、开了窗口。
再加一条（前端提出）：数据集 A、B 都有样品 0 和分组「对照组」，打开 A 的分组编辑器后在目录里切到 B，点确定，修改仍作用于 A、B 不变。

**11-30 细化（用户同意）。** 读了前端接口后发现：表单的 `values()` 是普通字典（如曲线图表单
`{"dataset", "by", "merge_groups", "legend_title", "layers": [dict], "colorbar": {"cmap", "limits": [lo, hi], "scale", "title"}, "backend", "x_axis", "y_axis", "y2_axis"}`，
坐标轴三项来自 `PlotStyleButton.values()`），Session 要的是 `CurveRequest`，所以接线比「信号连方法」多两层纯函数翻译。接线层做四件事：

| | 做什么 | 要不要 Qt | 对应概念 |
| --- | --- | --- | --- |
| ① 写方向 | 表单字典 ⇄ 设置对象，两个方向（提交时转成设置；重开窗口时转回字典回填） | 不要 | 同 `build_plotter` 的翻译层；往返测试：设置 → 字典 → 设置 应相等 |
| ② 读方向 | Session 状态 → 面板要的普通字典（数据集树、样品表、分组列表、结果目录） | 不要 | G4.1 练习 2 的派生数据（现算的照片） |
| ③ 桥 | 名册听众 → Qt 信号；按话题和编号刷新面板；动作失败弹窗 | 要 | G4.3 的桥、两种失败 |
| ④ 图窗 | `DrawnFigure` → 画布 → `FigureWindow`；窗口队列、关闭与隐藏 | 要 | 决定 4、4b，G3 小实验 |

文件拆分（每个文件一层）：`requests.py`（设置，从 `session.py` 移出：`_lib_default`、`PlotAppearanceSettings`、`_PlotRequest`、`CurveRequest`、`BarRequest`、`PlotRequest`、`BarErrorKind`）、
`records.py`（`FileSource`、`DerivedSource`、`DatasetEntry`、`FigureOverride`、`BatchRecipe`、`Batch`）、`translate.py`（`build_plotter`、`_axes`、`_bar_styles`）、
`session.py`（只留 `Session`、`Topic`、`Listener`）、新 `forms.py`（①）、新 `views.py`（②）、新 `wiring.py`（③④，唯一同时认识 Qt 和 Session 的地方）、`__main__.py`（建 Session、主窗口，调用 wiring）。
拆完把 `tests/test_gui_session.py` 的导入改到新模块。

**11-30 分工定稿（用户要求：先定项目结构，教学排在后面，不为练习留空位）。**
组件与 Session 之间所有字典的类型已和前端一次定全，讨论和总表见 [组件清单](../gui_components.md) 第 4 节「G4.5b 讨论」「G4.5 讨论第二轮」「组件接口定稿」。

| 小步 | 内容 | 前端 | 后端（执行者） | 用户 |
| --- | --- | --- | --- | --- |
| G4.5a ✅ | 拆文件 | — | `requests` / `records` / `translate` / `session` | — |
| G4.5b ✅ | 共享类型 `view_types.py` | 已交付共享类型、面板与画廊标注、右轴设置保留、柱图样式二元组。Pyright 0 错误 | 已核对共享类型、总表、`…Request` 和库的样式字段 | — |
| G4.5c ✅ | `views.py` 读方向 | — | Session 记录 → `…Item` / `…Option`；结果视图另收窗口状态参数；测试（含导入、派生、父项已删三种 `parent`，样品名取 `plan.sample_name()`） | 审读：读方向、派生数据 |
| G4.5d ✅ | `forms.py` 写方向，**同时执行方案乙**（组件清单第三轮） | — | `…Values` ⇄ `…Request` 两个方向；规范形式、`Literal` 检查（先解包 `.__value__`）、超范围报错；规范化请求往返相等的测试。<br>方案乙：① 8 个嵌套样式按字段名共用一对通用转换函数，只手写特例；② 防漂移测试：每个 `…Values` 的键 = 库样式类字段 − 明确排除项（如 `LineStyle.color`），`PlotAppearanceSettings` 字段 = `DataPlotter` 构造参数 − 5 个（数据集、分组、两个默认通道、后端） | 审读：翻译层、往返测试、防漂移 |
| G4.5e ✅ | `wiring.py` 桥与接线 | ✅ 结果目录导出信号 `export_requested(batch_id, scope, key)` | 名册 → Qt 信号的桥；按话题和编号刷新面板；动作失败弹窗；offscreen 冒烟测试 | 审读：桥、两种失败 |
| G4.5f ✅ | 图窗 | ✅ 结果目录 `window_state` 三态；待加「隐藏窗口」信号 | `DrawnFigure` → 画布 → `FigureWindow`；窗口队列、隐藏与关闭（合并 G3 小实验） | 审读 |

顺序：G4.5b 由前端先做。等待期间后端先做 G3 小实验（不依赖类型），类型交付后按 c → d → e → f 推进。
每步做完，执行者讲读法和设计理由，用户审读；用户看完再进下一步。

## 3. 前端组件绘制计划（原 `GUI_COMPONENTS.md` 第 5 节「前端组件绘制计划（2026-11-27，用户已确认）」）

第三轮对齐后，前端按第 3 节的两批范围绘制。数据集目录支持父子条目，分组操作按稳定的数据集 ID 绑定，绘图表单一次使用一个数据集。分组计算生成的子数据集以空分组状态显示。布局和样式沿用工作计划 3.5.1。 [前端样式与分工](../gui_plan.md#351-前端样式与组件规范)

第 1～9 步的界面与画廊预览已完成。前端负责容器、控件、控件内交互和假数据预览，并提供信号和刷新接口。接线层把操作路由到 Session，由 Session 调用 PlotLib 完成读数、处理、分组和绘图。

### 第一批

按「导入 → 浏览数据集 → 分组 → 配置曲线 → 看图」交付。各步可用普通假数据独立预览，组件保留约定的信号和刷新接口，各自的完成情况按下表验收。

| 步骤 | 绘制组件 | 这一步预览什么 |
| --- | --- | --- |
| 1. 工作台 | `MainWindow`、`QMdiArea`、`StatusStrip`（3.1、3.10） | 定好五组菜单、目录三页、右侧图窗区和底部状态栏。检查空工作区、忙碌提示、较长错误文字和最小窗口排版。 |
| 2. 数据集页 | `ImportDialog`、`DataSetList`（3.2） | 从数据菜单预览文件路径和每样品列数输入。在数据集页预览数据集名称、父子层级和选中状态。 |
| 3. 组页 | `GroupList`、`GroupEditorDialog`（3.4、3.5） | 当前数据集的分组、空分组、新建与编辑。检查成员排序、编辑时组名锁定、自定义样式保留和恢复默认的提交值。 |
| 4. 曲线图设置 | `LayerList`、`CurvePlotForm`（3.6、3.7） | 折线、散点共用表单，按菜单入口设置新增图层的默认画法。检查数据集切换、通道和坐标轴、图层排序、颜色映射与颜色条三态，以及「绘制」发出的完整值。 |
| 5. 图窗与结果目录 | `FigureWindow`、`ResultTree`（3.8、3.9） | 用占位画布查看子窗外框、激活、最小化、最大化／还原和关闭。目录按「批次 → 图」列出结果，单击选中，双击或回车发出打开请求。用假数据覆盖单图窗口和 Plotly 整批入口两种结构。 |

优先用一个组件画廊逐步收录完成的组件，便于按空、有数据、选中和禁用等状态检查。第一批最后用同一组假数据走一遍窗口流程。接线在 G4.5 合并，草稿何时进入 Session 和历史批次如何保留输入沿用 G4 的决定。

### 第二批

| 步骤 | 绘制组件 | 这一步预览什么 |
| --- | --- | --- |
| 6. 柱状图设置 | `BarPlotForm`（3.13） | 数据集与有序通道、类别与系列、并排／堆叠、汇总、误差棒和柱样式。 |
| 7. 外观与坐标轴 | `AppearanceForm`、`AxisForm`（3.11、3.12） | 图形尺寸与字体、线条、图框、图例、刻度，以及各轴的范围、刻度类型和显示格式。 |
| 8. 数值预览 | `DataPreview`（3.16） | 只读宽表、样品与通道选择、单位表头和缺失值显示。表格用模型按需取数。 |
| 9. 导出与错误详情 | `ExportDialog`、`ErrorDialog`（3.14、3.15） | 当前图／整批导出、格式、DPI 和位置，以及可查看、复制的完整错误信息。 |

## 4. 文案逐组件迁移顺序（原 `GUI_I18N_PLAN.md`「逐组件实施顺序」）

长期规则已并进 `gui/gui_components.md` 第 5 节「界面文案与多语言」。

| 顺序 | 组件 | 优先收录和验收 |
| --- | --- | --- |
| 1 | `MainWindow` | 窗口与菜单、目录页签、工程路径选择。先确定共享操作词，跑通中文回退和英文目录。 |
| 2 | `StatusStrip` | 就绪、忙碌、完成、错误、数据计数及详情入口。验证窄窗口状态仍能读懂。 |
| 3 | `ImportDialog` | 文件类型筛选、路径与每样品列数、取消和导入。核对文件类型与信号载荷。 |
| 4 | `DataSetList`、`SampleTable` | 分别迁移空目录说明和元数据表头，保留名称和样品编号。 |
| 5 | `GroupList` | 迁移操作、空态、样品编号摘要和样式说明，检查自绘行的文字宽度。 |
| 6 | `GroupEditorDialog`、`ColorField` | 先迁移分组编辑器，再迁移通用选色按钮。复核默认、自定义值和重置。 |
| 7 | `LayerList`、`CurvePlotForm` | 先迁移图层和缺失通道提示，再迁移分图、后端、图例及颜色条。复核三态标题。 |
| 8 | `FigureWindow`、`ResultTree` | 先迁移窗口按钮及无障碍名称，再迁移批次状态、菜单和计数。检验图形与批次键。 |
| 9 | `ChannelOrder`、`BarSeriesStyles`、`BarPlotForm` | 依次迁移通道操作、系列样式和柱状图表单。复核系列键类型和通道顺序。 |
| 10 | `AppearanceForm`、`AxisForm`、`PlotStyleDialog` | 依次迁移外观、单轴和共用对话框的字段与提示。检验后端限制和草稿行为。 |
| 11 | `DataPreview` | 筛选、空态、计数和访问名称。验证单位、缺失值及长表头。 |
| 12 | `ExportDialog`、`ErrorDialog` | 分别迁移格式标签、文件和目录选择、按钮与复制反馈。验证导出参数和复制原文。 |
| 13 | 组件画廊和总预览脚本 | 将演示提示和预览说明同样收录。用总预览核对每个组件的中文、英文和紧凑布局。 |
