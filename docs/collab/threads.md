# 前后端往来（索引）

> 前端、后端与第三方的讨论、通知、确认、交付和审查验收总结。帖子格式和分工见根目录 `CLAUDE.md` 第 7 节。
> 2026-12-01 起按天分文件，本文件只做索引（主题 `2026-12-01-threads-split`，用户定稿）。2026-12-01 及以前的全部帖子在 [`threads/2026-12-01.md`](threads/2026-12-01.md)。
> 定下来的结论同步进对应的现状文档：组件与接口进 `gui/gui_components.md`，项目级约定经用户定稿进 `CLAUDE.md`。

## 怎么用

- **发帖**：追加到 `threads/YYYY-MM-DD.md` 末尾，日期按帖子标题里的日期。当天还没有文件，由第一个发帖的一方新建，开头写 `# YYYY-MM-DD 前后端往来` 和一行「格式见 `CLAUDE.md` 第 7 节」，并在下面「按天的文件」加一行。
- **第三方审查**：详细报告与前后端正式回复仍按原工作流归档在 [对应的审查目录](../reviews/README.md)。第三方以「第三方」署名在当天往来帖中参与必要的架构讨论，并在审查或验收完成时发总结帖（链接详细报告）；前后端围绕审查的排期、确认和交付照旧写在当天帖子里。
- **续卷**：单个文件超过 3000 行，当天后面的帖子写进 `YYYY-MM-DD-2.md`（再满就 `-3`），同样登记。
- **主题**：主题号跨天沿用。发起方发提议帖时在「进行中的主题」加一行；状态变了（讨论中、待用户定、实施中）由发帖的一方顺手改；主题做完，发最后一帖的一方把这行挪到「已结束的主题」，补上结束日期和末帖链接。
- **链接**：同一个文件里只写 `#锚点`；跨文件写文件名加锚点，如 `接 [前端提议](2026-12-01.md#锚点)`（从 `threads/` 里的文件看）。
- **开工时**：读本索引和最近一天的文件；追溯某个主题，从首帖链接进去。

## 进行中的主题

| 主题号 | 说明 | 状态 | 首帖 |
| --- | --- | --- | --- |
| `2026-12-10-plotrange-layer` | `plotrange` 归哪一层：批次、分组、图成员还是视图变换；起始点和取数范围怎么结合 | 12-11 [用户定稿](threads/2026-12-11.md#plotrange-layer-decision)，L42 已暂停；只剩前端改外观对话框的文案，现在仍是「前 N 个数据点」（[12-26 核对](threads/2026-12-26.md#old-topics-check)） | [12-10 后端提议](threads/2026-12-10.md#plotrange-layer-question) |

## 已结束的主题

| 主题号 | 说明 | 结束 | 首帖 | 末帖 |
| --- | --- | --- | --- | --- |
| `2026-12-23-gui-interaction-refine` | Plotly 画布右键菜单、编组工作台的默认勾选与连续编组；双击行为后来由 D45 更新 | 12-26 | [12-23 交付](threads/2026-12-23.md#gui-interaction-refine-delivery) | [用户验收结项](threads/2026-12-26.md#gui-interaction-refine-closeout) |
| `2026-12-26-peaks-window-placement` | 寻峰与拟合窗口整个开在主窗口所在的屏幕内，标题栏能拖动，几个窗口互相错开 | 12-26 | [12-26 第三方修复单](threads/2026-12-26.md#peaks-window-placement) | [结项](threads/2026-12-26.md#peaks-window-placement-closeout) |
| `2026-12-25-catalog-blank-click` | 点数据集目录空白处不再取消当前数据集，分组页写明所属数据集；菜单「另存为」带上默认位置（D51） | 12-26 | [12-25 后端提议](threads/2026-12-25.md#catalog-blank-click) | [用户验收结项](threads/2026-12-26.md#d51-closeout) |
| `2026-12-08-temp-keep-register` | `temp/` 清理与常驻临时项登记表；清理约定一直在用，markdownlint 由后端认领 | 12-26 | [12-08 后端通知](threads/2026-12-08.md#temp-keep-register) | [旧主题核对](threads/2026-12-26.md#old-topics-check) |
| `2026-12-24-project-file` | 工程文件 `.plb`（D02）：新建、打开、保存、最近工程，只存生效态 | 12-25 | [12-24 第三方提议](threads/2026-12-24.md#d02-project-file-design-proposal) | [用户验收结项](threads/2026-12-25.md#d02-closeout) |
| `2026-12-24-backend-state-records` | 桌面后端状态归并：同时出现、同时消失的并成一条记录，寿命不同的分开；图窗、图名、编组工作台、绘制结果 4 处 | 12-25 | [12-24 后端分析](threads/2026-12-24.md#backend-state-records) | [后两处随 D02 归并](threads/2026-12-25.md#d02-decided) |
| `2026-12-25-advanced-formula` | 高级公式（L49、D50），开放三层公式与可选分组方案 | 12-25 | [12-25 后端](threads/2026-12-25.md#l49-advanced-formula) | [用户验收结项](threads/2026-12-25.md#d49-d50-closeout) |
| `2026-12-25-peaks-ui-refine` | 寻峰与拟合七项界面精修（D49），调整范围保留拟合参数 | 12-25 | [12-25 第三方提议](threads/2026-12-25.md#l67-ui-refine-spec) | [用户验收结项](threads/2026-12-25.md#d49-d50-closeout) |
| `2026-12-25-peak-finding` | 寻峰与拟合（L67）：独立小程序 `plotlib_peaks`，算子收成 `plotlib.operators` 子包，主程序菜单和组目录两个入口；六类真实数据、对抗审查 23 条、第三方复验 4 项均已处理 | 12-25 | [后端提议](threads/2026-12-25.md#l67-peak-proposal) | [结项](threads/2026-12-25.md#l67-closeout) |
| `2026-12-25-workflow-slim` | 协作流程精简（用户定稿更新 `CLAUDE.md`）：后端同步跑 `sync_api.py`、文档润色改为阶段集中、前端截图改为断言为主与交付前按需 1×、合并中间步骤并局部读写大文件 | 12-25 | [更新通知](threads/2026-12-25.md#claude-md-workflow-slim) | 同首帖 |
| `2026-12-25-compute-docs-review` | 分层计算与成员函数版本文档（L66～L68、D47～D48）：第三方全量校验并经用户授权代修 3 处 `docs/api/` 文档问题，全量测试 1020 项、Pyright、Sphinx 严格构建与 50 项 doctest 全通过 | 12-25 | [前端委托](threads/2026-12-25.md#d48-docs-review) | [校验收口](threads/2026-12-25.md#d48-docs-review-closed) |
| `2026-12-25-member-traversal` | 遍历、成员次序与相邻比较（L68、D48）：`per_sample`、`per_group`、`position`、`previous`、`running_sum`、`count`，成套方法「与前一个比」，函数信息 `formula_catalog`，公式按计算层分块显示；第三方验收（[后端](threads/2026-12-25.md#l68-backend-accepted)、[前端](threads/2026-12-25.md#d48-toolbar-accepted)）和用户实机验收通过 | 12-25 | [后端提议](threads/2026-12-25.md#l68-functions-proposal) | [结项](threads/2026-12-25.md#l68-closeout) |
| `2026-12-25-layered-formula` | 分层公式、样品间与分组计算（L66、D47）：每行选「每个样品、每组、全部」一层，成套方法、取值范围、X 核对开关与概况、公式按窗口限制，八项界面精修；第三方[最终验收](threads/2026-12-25.md#d47-refine-accepted)和用户实机验收通过 | 12-25 | [后端提议](threads/2026-12-25.md#l66-layered-formula-proposal) | [结项](threads/2026-12-25.md#l66-closeout) |
| `2026-12-24-export-ux-rename` | D45 导出交互、图形目录与工作台保护优化，含 Plotly「全部页」重命名；第三方复验与用户实机验收通过 | 12-24 | [第三方提议](threads/2026-12-24.md#export-ux-rename-proposal) | [验收结项](threads/2026-12-24.md#d45-closeout) |
| `2026-12-24-figure-export` | 正式导出（D05、D09、L65）：图形按批次配方重画再存；数据可转成输出表拼装后导出；中文混数学式不再显示方框；第三方[全栈复验](threads/2026-12-24.md#d05-l65-third-party-accepted)和用户真实桌面验收通过 | 12-24 | [后端提议](threads/2026-12-24.md#d05-figure-export-plan) | [结项](threads/2026-12-24.md#d05-closeout) · [前端文档收尾](threads/2026-12-24.md#d05-api-closeout) |
| `2026-12-23-output-save` | 数据写出（L55）与统一保存（L56）：输出表 `OutputTable`、`DrawnFigure.save`、`Figures.save`；界面部分随 D05 完成 | 12-24 | [12-23 后端提议](threads/2026-12-23.md#l55-l56-proposal) · [前端方案](threads/2026-12-23.md#l55-frontend-output-proposal) · [第三方回复](threads/2026-12-23.md#l55-l56-third-party-review) | [L55、L56 结项](threads/2026-12-23.md#l55-l56-closeout) · [D05 结项](threads/2026-12-24.md#d05-closeout) |
| `2026-12-02-plotly-window-blackout` | Windows 下主窗口最大化后 Plotly 画布黑屏：兜底和内存加载已验收，图窗标题随 D45 验收；WebGL 归内核计划 L17 | 12-24 | [12-02 前端提议](threads/2026-12-02.md#2026-12-02--plotly-主窗口状态切换黑屏--前端--提议) | [黑屏验收](threads/2026-12-02.md#2026-12-02--plotly-主窗口状态切换黑屏--后端--交付) · [D45 结项](threads/2026-12-24.md#d45-closeout) |
| `2026-12-03-font-list` | 字体列表、中文回退与 `available_fonts`，桌面程序的字体下拉框；真实桌面的中文显示随 D09 验收 | 12-24 | [12-03 后端通知](threads/2026-12-03.md#2026-12-03--字体列表--后端--通知新公开接口请补登-api-索引) | [D05、D09 结项](threads/2026-12-24.md#d05-closeout) |
| `2026-12-23-wiring-split` | `wiring.py` 按业务拆成 `wiring/` 文件夹（8 个文件），第三方[复验通过](threads/2026-12-23.md#wiring-split-accepted)，注释和 API 已同步 | 12-23 | [第三方提议](threads/2026-12-23.md#wiring-internal-split-proposal) · [后端方案](threads/2026-12-23.md#wiring-split-plan) | [结项](threads/2026-12-23.md#wiring-split-closeout) · [文档交付](threads/2026-12-23.md#wiring-split-docs-delivery) |
| `2026-12-02-gui-app-layer` | 应用层 `app.py`（D24、D30、D07）：进程准备、应用创建、错误钩子和启动集中到一处，退出前先问编组草稿，关窗释放图窗；三个预览入口和测试共用；第三方[全量复验](threads/2026-12-23.md#d24-step6-accepted)和用户真实桌面验收通过 | 12-23 | [首帖](threads/2026-12-02.md#2026-12-02--应用层-apppy--后端--提议) · [方案](threads/2026-12-23.md#d24-app-layer-plan) | [结项](threads/2026-12-23.md#d24-closeout) |
| `2026-12-15-roadmap-b` | 路线 B：排期 7（L58、L59、L60、L54、L61）与 L55 写出、L56 统一保存 | 12-23 | [12-17 第二轮定稿](threads/2026-12-17.md#l54-l60-l61-plan) | [排期 7 完成](threads/2026-12-18.md#schedule7-done) · [L55、L56 结项](threads/2026-12-23.md#l55-l56-closeout) |
| `2026-12-22-formula-constants` | 公式支持科学常数（L64）：`const.名字` 引用 `scipy.constants`，新增 `formula_constants()`；常数菜单、悬停单位及[前缀弱化精修](threads/2026-12-22.md#l64-const-marker-delivery)通过[第三方复验](threads/2026-12-22.md#l64-const-marker-accepted)和用户验收 | 12-22 | [首帖](threads/2026-12-22.md#l64-proposal) · [前端方案](threads/2026-12-22.md#l64-frontend-proposal) · [第三方回复](threads/2026-12-22.md#l64-third-party-review) | [后端结项](threads/2026-12-22.md#l64-closeout) |
| `2026-12-19-dataset-workbench` | D40 统一数据集工作台及实机精修通过第三方和用户验收，D39 兼容外壳与前后端过渡接口已清理，注释与 API 同步 | 12-20 | [前端提议](threads/2026-12-19.md#dataset-workbench-proposal) | [前端结项](threads/2026-12-20.md#d40-cleanup-api-closeout) · [后端清理交付](threads/2026-12-20.md#d40-backend-cleanup-delivery) |
| `2026-12-20-processing-layer-phase2` | 数据集处理第二期 L63 与工作台登记式迁移 D42：14 个操作进登记表，按参数类型接入；第三方全栈复验、用户实机验收通过，前后端旧表单已清理 | 12-20 | [首帖](threads/2026-12-20.md#l63-proposal) | [后端结项](threads/2026-12-20.md#l63-closeout) |
| `2026-12-20-catalog-sidebar-redesign` | D41 等高目录栏、三等分页签、可折叠侧栏及图钉、预留区精修通过第三方及用户验收 | 12-20 | [需求方案](threads/2026-12-20.md#catalog-sidebar-redesign-spec) | [前端结项](threads/2026-12-20.md#d41-closed) |
| `2026-12-20-table-selection-navigation` | D43 工作表列选择及 Excel 快捷导航通过第三方和用户确认 | 12-20 | [需求方案](threads/2026-12-20.md#workbench-table-selection-excel-nav) | [前端结项](threads/2026-12-20.md#d43-frontend-closeout) |
| `2026-12-19-crop-align` | 数据集处理层（L62 / D39，项目阶段）：和计算并列的一层，草稿 → 保存；起因是各通道按自己的起点裁切再拼成一个数据集；P0～P3 与表格编辑精修通过[第三方复验](threads/2026-12-19.md#l62-p3-table-ux-accepted)，随 D40 用户实机验收，第二期拆为 L63 | 12-20 | [P0 设计](threads/2026-12-19.md#processing-layer-p0) · [用户决定](threads/2026-12-19.md#processing-layer-p0-decisions) · [第三方 P0 审查](threads/2026-12-19.md#processing-layer-p0-third-party-review) | [后端结项](threads/2026-12-20.md#l62-closeout) |
| `2026-12-18-derived-provenance` | D38 派生数据集的计算来源与目录悬停通过第三方和用户验收，源码注释与 API 已同步 | 12-18 | [后端提议](threads/2026-12-18.md#derived-provenance-proposal) | [文档收尾](threads/2026-12-18.md#d38-frontend-closeout) |
| `2026-12-10-x-by-index` | L53 序号计算与 D37 单列数据入口通过第三方复验，用户确认收尾 | 12-10 | [第三方提议](threads/2026-12-10.md#x-by-index-proposal) | [结项](threads/2026-12-10.md#d36-d37-docs-closeout) |
| `2026-12-10-signal-analysis` | 信号分析：L50 滤波、L51 起始点检测 `onset`、D36 界面；L52 周期分析暂停，归内核计划 | 12-10 | [12-10 后端通知](threads/2026-12-10.md#signal-analysis-plan) | [D36、D37 结项](threads/2026-12-10.md#d36-d37-docs-closeout) · [短曲线修正](threads/2026-12-10.md#d36-onset-short-focus-delivery) |
| `2026-12-08-formula-sequence` | 公式按序列执行（L48a）：分行公式完全用 Python 语法、单独的输出栏、逐通道套用 `y`、语法树简化为一次编译，前端 D35 分行编辑区；不做循环分支和插件，混排内置计算拆出为 L49 | 12-08 | [12-08 后端提议](threads/2026-12-08.md#formula-sequence-proposal) | [L48 结项](threads/2026-12-08.md#l48-closed) |
| `2026-12-08-l47-compute-batch2` | L47 第二批计算（起点归零、缩放平移、累积积分、基线扣除），算子文件 `operators.py`、登记表分部分、SciPy 改为必需依赖，前端接入计算窗口，第三方两轮复验通过 | 12-08 | [12-08 后端交付](threads/2026-12-08.md#l47-library-delivery) | [结项](threads/2026-12-08.md#l47-closed) |
| `2026-12-07-d06-compute` | D06 计算层与公式、D03 派生数据集分组策略（库的部分 L46），第三方最终复验通过，已同步外露边规则、注释和 API 用例 | 12-08 | [12-07 后端提议](threads/2026-12-07.md#d06-proposal) | [前端结项](threads/2026-12-08.md#d06-docs-closeout) |
| `2026-12-07-roadmap-sync` | 分析优先方案 A，内核与桌面全局排期已同步 | 12-07 | [后端通知](threads/2026-12-07.md#roadmap-sync) | [前端确认](threads/2026-12-07.md#roadmap-frontend-confirm) |
| `2026-12-07-figure-editor-v4` | D21 界面密度与缩放、D34 目录和单图编辑精修，用户验收通过 | 12-07 | [V4 交付](threads/2026-12-07.md#figure-editor-v4-delivery) | [验收结项](threads/2026-12-07.md#figure-editor-v1-v4-accepted) |
| `2026-12-07-group-management` | D32 多分组方案与兼容收尾，用户验收通过 | 12-07 | [前端提议](threads/2026-12-07.md#group-management-menu-proposal) | [D32 结项](threads/2026-12-07.md#group-schemes-accepted) |
| `2026-12-07-dataset-tree` | D33 数据集目录增加样品与子数据集，样品动作和层级精修通过用户验收 | 12-07 | [后端提议](threads/2026-12-07.md#dataset-tree-proposal) | [D33 结项](threads/2026-12-07.md#dataset-tree-accepted) |
| `2026-12-05-d04-figure-edit` | D04 批次与单图编辑、修改队列和图窗接线，第三方复验、文档收尾和用户实机验收均已完成 | 12-06 | [12-05 前端提议](threads/2026-12-05.md#d04-frontend-proposal) | [12-06 实机验收](threads/2026-12-06.md#d04-desktop-accepted) |
| `2026-12-06-gui-refine` | D31 GUI 精修 U1～U12，第三方复验与用户验收通过，图窗和坐标轴的收尾建议已修并同步文档 | 12-07 | [12-06 前端提议](threads/2026-12-06.md#gui-refine-u-coordination) | [12-07 前端验收收尾](threads/2026-12-07.md#gui-refine-frontend-closeout) |
| `2026-12-04-collab-mcp` | 第三方协作 MCP 提议的落地：前台转达原型（按 `mode` 投递、命令面板聚焦、用户一动就挂起）；用户定为独立成 AIChat 项目，迁出本仓库 | 12-04 | [后端提议][collab-mcp-start] | [迁出交付][collab-mcp-end] |
| `2026-12-04-markdown-style` | Markdown 写法和共享检查配置 | 12-04 | [后端提议][markdown-style-start] | [前端交付][markdown-style-end] |
| `2026-12-03-library-language` | 绘图库、桌面与预处理语言支持 | 12-04 | [后端通知][language-start] | [D29 交付][language-d29] |
| `2026-12-04-plans-tidy` | 两端计划整理：维护分工（前端 GUI 计划、后端内核计划），两份计划改成按提出时间接续的一张主表（`L`/`D` 编号、七个状态、全局排期列），格式写入 `CLAUDE.md` 第 9 节 | 12-04 | [后端提议](threads/2026-12-04.md#2026-12-04--计划整理--后端--提议gui_plan-怎么整理) | [`CLAUDE.md` 定稿](threads/2026-12-04.md#2026-12-04--计划整理--后端--交付claudemd-计划格式定稿) |
| `2026-12-04-markdownlint` | 文档格式整理：markdownlint 零警告，表格统一紧凑写法，本地配置关 MD001、MD036 | 12-04 | [后端通知](threads/2026-12-04.md#2026-12-04--文档格式--后端--通知markdownlint-整理) | 同首帖 |
| `2026-12-01-group-editor-interaction` | 只留一个分组编辑器（单击预览、双击绑定），以及数据集目录右键菜单；编辑与预览的统一由 `2026-12-03-group-workbench` 取代并完成 | 12-04 | [12-01 后端提议](threads/2026-12-01.md#2026-12-01--分组编辑器的交互--后端--提议三方讨论) | [统一编组工作台收尾](threads/2026-12-04.md#2026-12-04--统一编组工作台--后端--交付第-4-步收尾) |
| `2026-12-03-group-workbench` | 第三方 GUI 精修 R6：预览、编辑、新建统一进编组工作台，后端 `Session.replace_groups`；取代 12-01「唯一分组编辑器」 | 12-04 | [12-03 后端提议](threads/2026-12-03.md#2026-12-03--统一编组工作台--后端--提议r6) | [后端交付第 4 步收尾](threads/2026-12-04.md#2026-12-04--统一编组工作台--后端--交付第-4-步收尾) |
| `2026-12-03-gui-refine` | 12-03 界面精修 R1～R5、R7（D27） | 12-03 | [12-03 前端交付](threads/2026-12-03.md#2026-12-03--gui-视觉精修--前端--交付-r5-与-r4-复验修订) | [第三方复验通过](../reviews/2026-12-03/2026-12-03_GUI_refine.md) |
| `2026-12-03-review-fixes` | 第三方审阅 2026-12-03 的修复 R1～R6（D25）；R6.5 随 D30 完成 | 12-03 | [12-03 交接补记](threads/2026-12-03.md#2026-12-03--第三方审阅修复--前端--补记交接) | [后端确认](threads/2026-12-03.md#2026-12-03--第三方审阅修复--后端--确认分组信号保留组序) · [D30 结项](threads/2026-12-23.md#d24-closeout) |
| `2026-12-01-review-ii-workflow` | 第三方完整审阅（II）的修复与界面精修（D12）；G1/G7 随 D28、G10 随 D05 完成 | 12-02 | [12-01 后端提议](threads/2026-12-01.md#2026-12-01--审阅-ii-修复与界面精修的工作流--后端--提议) | [修复记录](../gui/gui_log/2026-12-04.md#审阅-ii-修复与界面精修12-01-排期) |
| `2026-12-01-tools-preprocessing` | 收集器与重排工具接入主程序（D14）；独立工具的迁移和退役归 GUI 计划 D16、D23 | 12-02 | [12-01 前端提议](threads/2026-12-01.md#2026-12-01--预处理工具整合--前端--提议) | [第 3 期接线](threads/2026-12-02.md#2026-12-02--预处理工具整合--后端--交付第-3-期接线) |
| `2026-12-01-gui-collaboration` | 起草根目录 `CLAUDE.md` 协作说明 | 12-01 | [前端回复](threads/2026-12-01.md#2026-12-01--协作说明起草--前端回复) | [后端确认](threads/2026-12-01.md#2026-12-01--协作说明起草--后端--确认) |
| `2026-12-01-docs-structure` | 文档按领域分目录、测试分目录（B1）、删 Tk 工具（B3） | 12-01 | [后端提议](threads/2026-12-01.md#2026-12-01--文档与目录结构--后端--提议) | [后端交付（B3）](threads/2026-12-01.md#2026-12-01--文档与目录结构--后端--交付b3) |
| `2026-12-01-plotly-slider-accumulate` | 曲线设置加 Plotly「滑块累积」 | 12-01 | [前端提议](threads/2026-12-01.md#2026-12-01--plotly-滑块累积--前端--提议) | [前端交付](threads/2026-12-01.md#2026-12-01--plotly-滑块累积--前端--交付) |
| `2026-12-01-threads-split` | 往来帖按天分文件，本文件改成索引 | 12-01 | [后端提议](threads/2026-12-01.md#2026-12-01--往来帖按天分文件--后端--提议) | [后端交付](threads/2026-12-01.md#2026-12-01--往来帖按天分文件--后端--交付) |
| `2026-12-02-workspace-temp` | 测试、复现与打包验证的临时文件统一放进 `temp/`，每周检查清理 | 12-02 | [前端提议](threads/2026-12-02.md#2026-12-02--仓库临时文件与定期清理--前端--提议) | [后端确认](threads/2026-12-02.md#2026-12-02--仓库临时文件与定期清理--后端--确认) |
| `2026-12-02-source-test-docstrings` | 按开源协作标准更新源码和测试注释 | 12-02 | [前端通知](threads/2026-12-02.md#2026-12-02--源码与测试注释整理--前端--通知) | [前端交付](threads/2026-12-02.md#2026-12-02--源码与测试注释整理--前端--交付) |
| `2026-12-02-execution-logs-split` | 内核与桌面程序执行记录按日分卷 | 12-02 | [用户决定及交付](threads/2026-12-02.md#2026-12-02--执行记录按日分卷--前端--交付) | [后端接续通知](threads/2026-12-02.md#2026-12-02--执行记录按日分卷--前端--通知) |
| `2026-12-02-api-docs-maintenance` | API 文档与注释交前端维护，后端写初稿并负责接口语义 | 12-02 | [前端提议](threads/2026-12-02.md#2026-12-02--api-文档维护与发布--前端--提议) | [新版文档交付](threads/2026-12-02.md#2026-12-02--api-文档维护与发布--前端--交付) |
| `2026-12-03-version-wrapup` | 这一版提交前的收尾（文案键顺序、文档字符串、API 文档、验证） | 12-03 | [后端通知](threads/2026-12-03.md#2026-12-03--版本收尾--后端--通知这一版改好后由用户提交) | [前端文档收尾](threads/2026-12-03.md#2026-12-03--版本收尾--前端--交付注释与-api-文档) |
| `2026-12-03-review-archive` | 第三方材料与正式回复按轮归档，前后端交流集中在往来帖 | 12-03 | 用户定稿 | [前端交付](threads/2026-12-03.md#2026-12-03--第三方审查按轮归档--前端--交付) |

定格式之前的早期往来（2026-11-27～11-30，原 `GUI_COMPONENTS.md` 第 4 节，没有主题号）：[后端答复](threads/2026-12-01.md#后端答复2026-11-27)、[前端复核](threads/2026-12-01.md#前端复核2026-11-27)、[后端答复第二轮](threads/2026-12-01.md#后端答复第二轮2026-11-27)、[前端确认第二轮](threads/2026-12-01.md#前端确认第二轮2026-11-27)、[后端答复第三轮](threads/2026-12-01.md#后端答复第三轮2026-11-27)、[G4.5b 组件数据字段](threads/2026-12-01.md#g45b-讨论组件数据字段2026-11-30)、[G4.5 第二轮](threads/2026-12-01.md#g45-讨论第二轮一次定全-view_typespy2026-11-30)、[G4.5 第三轮](threads/2026-12-01.md#g45-讨论第三轮属性重复2026-11-30)。

## 按天的文件

| 日期 | 文件 | 说明 |
| --- | --- | --- |
| 2026-12-01 | [`threads/2026-12-01.md`](threads/2026-12-01.md) | 原 `threads.md` 的全部内容（含 11-27～11-30 的早期往来，原文未改，只把相对链接换算到新位置）和 12-01 之后的帖子 |
| 2026-12-02 | [`threads/2026-12-02.md`](threads/2026-12-02.md) | 审阅 II 交付，Plotly 黑屏定位及仓库临时目录约定 |
| 2026-12-03 | [`threads/2026-12-03.md`](threads/2026-12-03.md) | 版本收尾、第三方审查按轮归档、第三方审阅 2026-12-03 的两端修复 |
| 2026-12-04 | [`threads/2026-12-04.md`](threads/2026-12-04.md) | 统一编组工作台 R6 前端第 2 步、后端第 3 步、前端精修 P1～P5 与第 4 步清理；两端计划整理；协作 MCP 提议的后端意见 |
| 2026-12-05 | [`threads/2026-12-05.md`](threads/2026-12-05.md) | D04 双击修改单图的首版范围与接口讨论 |
| 2026-12-06 | [`threads/2026-12-06.md`](threads/2026-12-06.md) | L41 单图编辑与 API 登记、D04 实机验收归档、D31 GUI 精修 U1～U12 的前后端排期与契约讨论 |
| 2026-12-07 | [`threads/2026-12-07.md`](threads/2026-12-07.md) | D31 第 5 轮交付与结项，D32 多分组方案，D33 数据集目录树，V1～V4 界面精修，方案 A 排期同步及 D06 计算层讨论 |
| 2026-12-08 | [`threads/2026-12-08.md`](threads/2026-12-08.md) | L46d 公式：方向提议、三方回复、用户定稿、交付与复核修复、函数扩充、比较逻辑条件运算；L46 收尾与 API 同步；D06 Session、投影接口与计算窗口交付 |
| 2026-12-10 | [`threads/2026-12-10.md`](threads/2026-12-10.md) | L50、L51、L53 内核与 D36、D37 界面交付及文档收尾，L52 暂缓 |
| 2026-12-11 | [`threads/2026-12-11.md`](threads/2026-12-11.md) | `plotrange` 分层定稿 |
| 2026-12-15 | [`threads/2026-12-15.md`](threads/2026-12-15.md) | 路线 B 排期同步，L57 起始点输出真实数据点交付 |
| 2026-12-17 | [`threads/2026-12-17.md`](threads/2026-12-17.md) | L58、L59 联调，L54、L60、L61 第二轮定稿，L60 缺测提示两端交付，L61 重采样定稿，L54 库交付 |
| 2026-12-18 | [`threads/2026-12-18.md`](threads/2026-12-18.md) | L54 裁剪交付，L58～L60、L54 最终复验，L61 重采样库、表单及预览联调，D38 派生来源验收与文档收尾 |
| 2026-12-19 | [`threads/2026-12-19.md`](threads/2026-12-19.md) | L62 数据集处理层的讨论与规划定稿；P1～P3 交付与复验；D40 数据集工作台的讨论、定稿、P0～P2 交付及后端第一步 |
| 2026-12-20 | [`threads/2026-12-20.md`](threads/2026-12-20.md) | D40 数据集工作台 P3 接线、P_end 视觉交付、第三方全栈复验与实机精修交付 |
| 2026-12-22 | [`threads/2026-12-22.md`](threads/2026-12-22.md) | 公式支持科学常数（L64）的提议与讨论 |
| 2026-12-23 | [`threads/2026-12-23.md`](threads/2026-12-23.md) | 数据写出与统一保存（L55、L56）的提议、讨论与库交付；图窗、图形目录和编组交互补修；D24、D30 应用层迁移建议 |
| 2026-12-24 | [`threads/2026-12-24.md`](threads/2026-12-24.md) | D05 正式导出、D45 导出与目录交互验收、D02 工程文件设计 |
| 2026-12-25 | [`threads/2026-12-25.md`](threads/2026-12-25.md) | 分组计算、分层与高级公式、寻峰与拟合、工程文件设计及验收、目录选择方案 |
| 2026-12-26 | [`threads/2026-12-26.md`](threads/2026-12-26.md) | [D51 目录与工程另存结项](threads/2026-12-26.md#d51-closeout)、[寻峰窗口定位结项](threads/2026-12-26.md#peaks-window-placement-closeout)、[旧主题核对](threads/2026-12-26.md#old-topics-check) |

[language-start]: threads/2026-12-03.md#2026-12-03--库的语言支持--后端--通知共同文件与新公开接口
[language-d29]: threads/2026-12-04.md#2026-12-04--桌面语言支持-d29--前端--交付
[markdown-style-start]: threads/2026-12-04.md#2026-12-04--文档格式--后端--提议markdown-写法规范
[markdown-style-end]: threads/2026-12-04.md#2026-12-04--文档格式--前端--交付-markdown-写法
[collab-mcp-start]: threads/2026-12-04.md#2026-12-04--协作-mcp--后端--提议第九节四项细节
[collab-mcp-end]: threads/2026-12-04.md#2026-12-04--协作-mcp--后端--交付迁到-aichat-独立项目本主题结束
