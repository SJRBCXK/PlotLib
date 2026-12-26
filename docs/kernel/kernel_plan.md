# PlotLib 内核计划

> plotlib 库（内核）的计划：主表、约定、架构、未完成事项的详情。后端维护；桌面程序另见 `gui/gui_plan.md`（前端维护）。执行记录和归档原文见 [内核日志索引](kernel_log/README.md)。
> 格式（2026-12-04 用户定，主题 `2026-12-04-plans-tidy`）：一张主表按「提出」日期往下接，新事项只加在末尾，做完不挪位置，只改状态、填完成日期；编号稳定不重用（库 `L`、桌面程序 `D`）；「排期」列是两份计划共用的全局执行序号，没排期的写「—」。长内容放正文，完成后原文归档到当日执行记录。
> 用词按 `glossary.md`：样品（一次测量）、通道（样品内的列）、分组（若干样品的集合）。

**当前状态（2026-12-25）**：plotlib 2.0.0。排期 6（L46、D06、D03）、L47、L48 于 12-08 完成。12-10 用户插入的信号分析做完：[L50](#l50) 滤波、[L51](#l51) 起始点检测、[L53](#l53) 按行序号计算，界面是前端 D36、D37；[L52](#l52) 周期分析暂缓。12-11 定了 `plotrange` 的分层（见 [L42 详情](#l42)）。12-15 第三方做了[接口与路线分析](../reviews/2026-12-15/2026-12-15_api_and_roadmap_analysis.md)，用户选路线 B：L42 暂停、L43 取消，新增 L54～L56。排期 7（[L58](#l58)、[L59](#l59)、[L60](#l60)、[L54](#l54)、[L61](#l61)）12-18 完成。排期 8 [L62](#l62) 数据集处理层 P0～P3 和排期 9 数据集工作台（前端 [D40](../gui/gui_plan.md#d40)，后端做接线）12-20 经第三方全栈复验、用户实机验收，前后端过渡接口已清理；L62 的第二期拆出为 [L63](#l63)，用户定先补、排期 10，同日经第三方全栈复验、用户实机验收后结项（前端为 D42）。12-22 插入排期 10.75 的 [L64](#l64) 公式支持科学常数，当天完成并验收。12-23 排期 11 的 [L55](#l55)、[L56](#l56) 数据写出与统一保存，当天完成并验收；新登记 [L65](kernel_log/2026-12-24.md#l65-details)。12-24 排期 13 开工，L65、图形导出和数据导出同日做完并验收，排期 13 完成；同日插入排期 13.5 的 D45，做完并验收。12-25 插入排期 13.75 的 [L66](#l66) 分层公式与分组计算，以及排期 13.8 的 [L68](#l68) 遍历与相邻比较，都在当天完成并验收。排期 13.9 的 [L67](#l67) 寻峰与拟合程序、排期 13.95 的 [L49](#l49) 高级公式也在 12-25 完成并验收。排期 14 的 D02 工程文件同日完成并验收，主线排期全部做完。最近一次全量测试（12-25）：1083 项通过，pyright 0 错误，Sphinx 0 警告。

**下一项**：

- 排期 8 ✅、9 ✅（12-20）：[L62](#l62) 数据集处理层 P0～P3（[详情原文](kernel_log/2026-12-20.md#l62-details)）和数据集工作台 D40（[P3 接线](kernel_log/2026-12-20.md#d40-p3-wiring)、[过渡参数收拢](kernel_log/2026-12-20.md#d40-workbench-cleanup)、[前端结项帖](../collab/threads/2026-12-20.md#d40-cleanup-api-closeout)）。
- 排期 10 ✅（12-20）：[L63](#l63) 数据集处理层第二期（处理操作登记表，新旧 14 个操作都按参数类型接入；前端为 D42；[详情原文](kernel_log/2026-12-20.md#l63-details)、[结项记录](kernel_log/2026-12-20.md#l63-closeout)）。
- 排期 10.75 ✅（12-22）：[L64](#l64) 公式支持科学常数（[详情原文](kernel_log/2026-12-22.md#l64-details)、[结项记录](kernel_log/2026-12-22.md#l64-closeout)）。
- 排期 11 ✅（12-23）：[L55](#l55) 数据写出、[L56](#l56) 统一保存（[结项记录](kernel_log/2026-12-23.md#l55-l56-closeout)）。
- 排期 12 ✅（12-23）：D24 + D30 应用层、D07 测试崩溃（[结项记录](../gui/gui_log/2026-12-23.md#d24-closeout)）。
- 排期 12.5 ✅（12-23）：接线层按业务拆成 `wiring/`（[记录](../gui/gui_log/2026-12-23.md#wiring-split)）。
- 排期 13 ✅（12-24）：D05 图形和数据的正式导出、D09 中文显示、L65 中文混数学式（[结项记录](../gui/gui_log/2026-12-24.md#d05-closeout)、[结项帖](../collab/threads/2026-12-24.md#d05-closeout)）。
- 排期 13.5 ✅（12-24）：前端 D45 导出交互优化与图形目录重命名，后端归并了图窗登记和图名（[结项记录](../gui/gui_log/2026-12-24.md#d45-closeout)、[结项帖](../collab/threads/2026-12-24.md#d45-closeout)、[归并依据](../collab/threads/2026-12-24.md#backend-state-records)）。
- 排期 13.75 ✅（12-25）：[L66](#l66) 分层公式、样品间与分组计算，前端为 D47（[结项记录](kernel_log/2026-12-25.md#l66-closeout)、[结项帖](../collab/threads/2026-12-25.md#l66-closeout)）。
- 排期 13.8 ✅（12-25）：[L68](#l68) 遍历、成员次序与相邻比较，前端为 D48（[结项记录](kernel_log/2026-12-25.md#l68-closeout)、[结项帖](../collab/threads/2026-12-25.md#l68-closeout)）。
- 排期 13.9 ✅（12-25）：[L67](#l67) 寻峰与拟合程序 `plotlib_peaks`，算子收成 `operators/` 子包（[结项记录](kernel_log/2026-12-25.md#l67-closeout)、[结项帖](../collab/threads/2026-12-25.md#l67-closeout)）。
- 排期 13.95 ✅（12-25）：[L49](#l49) 高级公式，前端为 D50（[结项记录](kernel_log/2026-12-25.md#l49-closeout)、[结项帖](../collab/threads/2026-12-25.md#d49-d50-closeout)）。
- 排期 14 ✅（12-25）：D02 工程文件 `.plb`，新建、打开、保存、最近工程（[结项记录](../gui/gui_log/2026-12-25.md#d02-closeout)、[结项帖](../collab/threads/2026-12-25.md#d02-closeout)）；做之前的通读检查另修了 [L69](#l69)、[L70](#l70)。
- 主线排期到这里全部做完，后面做什么由用户定。[L17](#l17) WebGL、[L20](#l20) 标记稀疏不占排期。完整顺序看两份计划的「排期」列（12-15 [同步帖](../collab/threads/2026-12-15.md#roadmap-b)）。
- 未排期、待讨论：多数据集组合窗口（拼接独立出工作台，要定的事见 [L63 归档「六、拼接的界面」](kernel_log/2026-12-20.md#l63-details)）；L62 留下的「以后再议」——衍生列做成公式自动更新、新算子按「前端纯调用」回审解耦；分组方案改用固定编号、名字只作显示（前端 D46，[状态归并帖第 4 节](../collab/threads/2026-12-24.md#backend-state-records)）。

---

## 1. 主表

状态：⬜ 未开始 · 💬 讨论中 · 🔨 进行中 · 👀 待验收 · ✅ 完成 · ⏸ 暂停 · ✖ 取消。日期都是 2026 年。

| 编号 | 提出 | 事项 | 负责方 | 状态 | 排期 | 完成日期 | 进度／下一步 | 详情／依据 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| L01 | 11-16 | 定词汇表：样品、通道、分组 | 后端 | ✅ 完成 | — | 11-16 | `docs/glossary.md`，基线 206 → 209 | [归档](kernel_log/kernel_log.md) |
| L02 | 11-16 | 第一层改名：`group` → `sample` | 后端 | ✅ 完成 | — | 11-16 | | [归档](kernel_log/kernel_log.md) |
| L03 | 11-16 | 稀疏样品号配色 `color_positions` | 后端 | ✅ 完成 | — | 11-17 | 218 | [归档](kernel_log/kernel_log.md) |
| L04 | 11-16 | `Group` 成为分组的唯一主人（4.1～4.4；4.5 取消） | 后端 | ✅ 完成 | — | 11-18 | 355 | [归档](kernel_log/kernel_log.md) |
| L05 | 11-16 | 交互图接上 `Group`，两个绘图器共用取数 | 后端 | ✅ 完成 | — | 11-18 | 364 | [归档](kernel_log/kernel_log.md) |
| L06 | 11-16 | 绘图计划与后端（6.1～6.8），之后第三方审查修复、`TickStyle`、样式对象化 | 后端 | ✅ 完成 | — | 11-20 | 520（`55576fb`） | [归档](kernel_log/kernel_log.md) |
| L07 | 11-16 | 补接口缺口：`Dataloader`、逐样品遍历、`sort_columns`；全面评审、1.0 发布前复审 | 后端 | ✅ 完成 | — | 11-20 | 564，**plotlib 1.0.0**（`5b14df5`） | [归档](kernel_log/kernel_log.md) |
| L08 | 11-16 | 让脚本可复现 | 后端 | ✅ 完成 | — | 11-26 | 619 | [归档](kernel_log/kernel_log.md)「步骤 8」 |
| L09 | 11-16 | 工具收敛（Tk / Qt） | 两端 | ✅ 完成 | — | 12-01 | 11-26 用户定只保留 Qt、并入 L10；Tk 版 12-01 删除 | [GUI 计划](../gui/gui_plan.md) |
| L10 | 11-18 | 桌面程序：把 `learning/gui` 学到的内容做成真正的应用 | 两端 | ✅ 完成 | — | 11-27 | 转到 GUI 计划推进 | [GUI 计划](../gui/gui_plan.md) |
| L18 | 11-18 | 作用在绘图计划上的样式调整（两个后端都生效） | 后端 | ⬜ 未开始 | — | | 方向，待有需求 | [详情](#l18) |
| L19 | 11-18 | 子集与全集颜色一致 | 后端 | ⏸ 暂停 | — | | 有意的默认，需要时加可选参数 | [详情](#l19) |
| L20 | 11-18 | 标记过密（`markevery` 类参数） | 后端 | ⬜ 未开始 | — | | | [详情](#l20) |
| L21 | 11-20 | Plotly 上轴 `x2` | 后端 | ⬜ 未开始 | — | | 参照脚本做前端模板 | [详情](#l21) |
| L22 | 11-20 | Plotly 次刻度文字字号 | 后端 | ⏸ 暂停 | — | | 真需要时作为 `html_export` 增强 | [详情](#l22) |
| L23 | 11-20 | 柱状图、散点图的格式化从 `draw` 独立出去 | 后端 | ✅ 完成 | — | 11-26 | 并入 L26 一起完成 | [12-04 归档](kernel_log/2026-12-04.md#原-63-已处理) |
| L24 | 11-23 | 1.0 之后：numpydoc 文档字符串与 API 文档、Plotly 对数轴格式、文档发布与同步、DataSet 列视图校验与使用时自动检查、测试精简 | 后端 | ✅ 完成 | — | 11-23 | 573（`0098a2f`） | [归档](kernel_log/kernel_log.md)「1.0 之后」 |
| L25 | 11-23 | 换用 matplotlib `Axes.grouped_bar` | 后端 | ⏸ 暂停 | — | | 等它转正并支持堆叠 | [详情](#l25) |
| L26 | 11-23 | 柱状图、散点图：样式对象与 spec 拆分、统一入口 `plot`、柱状图、散点映射、README 示例 | 后端 | ✅ 完成 | — | 11-26 | 611（`79999cc`）、618（`4af0514`） | [归档](kernel_log/kernel_log.md) 第 2 节；约定见 3.4 |
| L27 | 11-23 | logit / symlog 次刻度不借 matplotlib 私有接口 | 后端 | ✅ 完成 | — | 11-26 | 用户定放宽，已删 | [12-04 归档](kernel_log/2026-12-04.md#原-63-已处理) |
| L28 | 11-24 | 不同数据集的列混用时样品号怎么解释 | 后端 | ⬜ 未开始 | — | | 遇到实际用法再定 | [详情](#l28) |
| L29 | 11-24 | 超大列数（十万、百万列） | 后端 | ⏸ 暂停 | — | | 到这个规模再改 NumPy 元数据 | [详情](#l29) |
| L30 | 11-24 | 发布：PyPI 发行名、sdist 是否打包测试 | 后端 | ⬜ 未开始 | — | | | [详情](#l30) |
| L31 | 11-24 | 多线图预设的 Y 轴 `'{y:.2f}'` | 后端 | ⏸ 暂停 | — | | 用户定暂不改 | [详情](#l31) |
| L32 | 11-25 | 多线版式的 Y 轴标题被左边裁掉 | 后端 | ✅ 完成 | — | 11-26 | 固定左边距 0.18 | [12-04 归档](kernel_log/2026-12-04.md#原-63-已处理) |
| L15 | 11-30 | 字体列表，中文自动回退（`fonts.py`、`available_fonts`） | 后端 | ✅ 完成 | — | 12-03 | 709 | [执行记录](kernel_log/2026-12-03.md#步骤-15字体列表中文自动回退2026-12-03) |
| L33 | 11-30 | 外观默认值写了两份（`Appearance` 与 `DataPlotter`） | 后端 | ⬜ 未开始 | — | | 引用类属性或加一条核对测试 | [详情](#l33) |
| L11 | 12-01 | 审阅 II 内核快修（K1～K11、M1 两处） | 后端 | ✅ 完成 | — | 12-01 | 670 | [归档](kernel_log/kernel_log.md)「步骤 11」 |
| L34 | 12-01 | 统一的库异常基类 | 后端 | ✅ 完成 | — | 12-03 | 随 L16 落地主体；桌面程序按 `key` 区分错误类别未做 | [12-04 归档](kernel_log/2026-12-04.md#原-63-已处理) |
| L35 | 12-01 | Plotly 标题里的模板标记 `%{...}` | 后端 | ⏸ 暂停 | — | | 真遇到再说 | [详情](#l35) |
| L36 | 12-01 | 批量改元数据列表时不查类型 | 后端 | ⬜ 未开始 | — | | 单独讨论 | [详情](#l36) |
| L37 | 12-01 | 多图层同图叠画 | 后端 | ⏸ 暂停 | — | | 等有明确的科研用例 | [详情](#l37) |
| L12 | 12-02 | 样品名称自然排序与批量编组：`GroupBuilder` | 后端 | ✅ 完成 | — | 12-02 | 682 | [执行记录](kernel_log/2026-12-02.md#步骤-12groupbuilder样品名称自然排序与批量编组2026-12-02) |
| L13 | 12-02 | 批量编组续编：`split(start=)`、`next_start` | 后端 | ✅ 完成 | — | 12-02 | 698 | [执行记录](kernel_log/2026-12-02.md#步骤-13批量编组续编2026-12-02) |
| L17 | 12-02 | Plotly 大数据量改用 WebGL | 后端 | ⬜ 未开始 | — | | 不占排期，随时插空做（12-07 第三方路线）；先走「讲、读、定」 | [详情](#l17) |
| L38 | 12-02 | 文档维护：核对源码文档字符串、导出示例和测试注释 | 前端 | ✅ 完成 | — | 12-02 | 677 | [归档](kernel_log/kernel_log.md) |
| L39 | 12-02 | 文档站点：使用指南、API 参考、桌面程序说明和发布流程 | 前端 | ✅ 完成 | — | 12-02 | | [执行记录](kernel_log/2026-12-02.md#更新-api-文档站点与发布流程) |
| L40 | 12-02 | 跨数据集的分组名 | 后端 | ⬜ 未开始 | — | | 跨数据集一起画图时再定规则 | [详情](#l40) |
| L14 | 12-03 | 第三方审阅 12-03 的 R5.1：`GroupBuilder.split` 参数校验 | 后端 | ✅ 完成 | — | 12-03 | 700 | [执行记录](kernel_log/2026-12-03.md#步骤-14groupbuildersplit-参数校验2026-12-03) |
| L16 | 12-03 | 语言支持：按键查表、默认英文、`PlotlibError` 带键（① 试点、② 全库） | 后端 | ✅ 完成 | — | 12-03 | 714；桌面后端与预处理包的部分（原第 ③ 步）是 GUI 计划的 [D29](../gui/gui_plan.md#d29) | [执行记录](kernel_log/2026-12-03.md) |
| L41 | 12-05 | 单图编辑：计划收拢成单图核心加批量包装，`FigureEditor.from_figures`，单图修改队列 | 后端 | ✅ 完成 | 2 | 12-06 | 684 + 80；新模块 `batch`、`figure_editor`，柱状图编辑、Plotly 页编辑；两轮第三方复验已修；[交付帖](../collab/threads/2026-12-06.md#d04-backend-l41-delivery)；用户验收 | [执行记录](kernel_log/2026-12-05.md#l41-第-1-步计划收拢)起，[详情原文](kernel_log/2026-12-06.md#l41-详情原文12-06-归档) |
| L42 | 12-05 | 视图变换：图层或单图配置里的预定义变换（归一化、平滑、求导等），只存名字和参数 | 后端 | ⏸ 暂停 | — | | 12-15 用户定暂停（[第三方路线分析](../reviews/2026-12-15/2026-12-15_api_and_roadmap_analysis.md)）：和计算层、派生数据集重叠；12-11 的两个起始点候选改由数据层的 [L54](#l54) 做 | [详情](#l42) |
| L43 | 12-05 | 本批追加新图：在同一原始数据集上按一份新配置加一张图 | 两端 | ✖ 取消 | — | | 12-15 用户定取消：同一数据集或派生数据集另开一批即可 | [详情](#l43) |
| L44 | 12-05 | 绘图结果与 plotter 分离：`plot()` 返回按后端划分的结果容器，Plotly 一键一图，翻页显式合成，升 2.0.0 | 后端 | ✅ 完成 | 2 | 12-05 | 727，**plotlib 2.0.0**；[交付帖附迁移对照表](../collab/threads/2026-12-05.md#d04-backend-l44-delivery)；用户验收通过 | [执行记录](kernel_log/2026-12-05.md#l44-第-0-步验证类型方案)起至[验收与归档](kernel_log/2026-12-05.md#l44-验收与归档)，详情原文[已归档](kernel_log/2026-12-05.md#l44-详情原文12-05-归档) |
| L45 | 12-06 | 折线「无标记」和独立的「标记颜色」：`LineStyle.marker` 接受 `'none'`，新增 `LineStyle.marker_color`（第三方 GUI 精修 U9） | 后端 | ✅ 完成 | 3 | 12-06 | 693 + 100 通过，pyright 0，Sphinx 零警告；[交付帖](../collab/threads/2026-12-06.md#l45-backend-delivery)；用户验收 | [执行记录](kernel_log/2026-12-06.md#l45-实现折线无标记和标记颜色)，[详情原文](kernel_log/2026-12-07.md#l45-详情原文12-07-归档) |
| L46 | 12-07 | 计算算子与公式求值：D06 的通用数值算子和安全公式求值放进库，L42 复用；只存算子名加参数、公式文本 | 后端 | ✅ 完成 | 6 | 12-08 | L46a 选择层、L46b 计算层、L46c 计算登记表与首批计算、L46d 公式（78 个函数，含比较、逻辑与条件）均经第三方验收，[复验通过](../collab/threads/2026-12-08.md#l46d-third-party-final-accepted)；记录见 [12-07](kernel_log/2026-12-07.md#l46a-选择层无状态选区12-07)、[12-08](kernel_log/2026-12-08.md#l46d-1-公式解析与求值12-08)，详情原文[归档](kernel_log/2026-12-08.md#l46-收尾计划详情与顶部原文归档12-08) | [详情](#l46) |
| L47 | 12-08 | 第二批计算：起点归零、缩放平移、累积积分、基线扣除（端点直线、迭代多项式、SNIP、SciPy 的 arPLS） | 后端 | ✅ 完成 | — | 12-08 | 用户 12-08 插在 L42 之前；`zero` 由用户自己写；算子拆到 `operators.py`，登记表加 `parts`，SciPy 改为必需依赖；第三方审查 8 项已修，内核与桌面两轮复验通过（[内核](../collab/threads/2026-12-08.md#l47-kernel-accepted)、[全栈](../collab/threads/2026-12-08.md#l47-desktop-accepted)），全仓 805 通过 | [执行记录](kernel_log/2026-12-08.md#l47-第二批计算起点归零缩放平移累积积分12-08)起，[详情原文](kernel_log/2026-12-08.md#l47-详情原文12-08-归档) |
| L48 | 12-08 | 公式按序列执行：一行一个「变量 + 表达式」按顺序算，单独的输出栏可填几个变量；逐通道套用（`y`）；不做循环和分支语句 | 两端 | ✅ 完成 | — | 12-08 | 用户 12-08 定稿并修订（[修订帖](../collab/threads/2026-12-08.md#formula-sequence-rows)），输入完全用 Python 语法；库四步（语法树简化、分行与输出、逐通道 `y`、桌面后端）测试先行，第三方库复验 1 中 2 低已修，[全栈验收](../collab/threads/2026-12-08.md#l48a-fullstack-review)全仓 809 通过，前端 D35 修完输出选择残留后结项；L48b 拆出为 L49 | [执行记录](kernel_log/2026-12-08.md#l48a-第-1-步公式语法树简化为编译一次12-08)起，[详情原文](kernel_log/2026-12-08.md#l48-详情原文12-08-归档) |
| L49 | 12-08 | 高级公式：不限写法的公式窗口，加扣基线和取峰的公式函数（原「计算步骤序列」） | 后端，窗口和菜单前端 | ✅ 完成 | 13.95 | 2026-12-25 | 12-25 用户定稿：不做步骤列表，沿用公式编辑器；库、前端窗口（D50）和接线已交付，[第三方验收通过](../collab/threads/2026-12-25.md#d49-d50-fullstack-accepted)，用户验收，**L49 结项**（[结项记录](kernel_log/2026-12-25.md#l49-closeout)） | [详情原文](kernel_log/2026-12-25.md#l49-details) |
| L50 | 12-10 | 滤波：低通、高通、带通（零相位巴特沃斯），截止频率按 x 的单位换算 | 后端 | ✅ 完成 | — | 2026-12-10 | 12-10 库这边完成：`operators.butterworth`、登记名 `filter`、公式函数 `lowpass`、`highpass`、`bandpass`，815 项通过（[执行记录](kernel_log/2026-12-10.md#l50-滤波12-10)）；复验的两处边界已修，库部分 12-10 [第三方验收](../collab/threads/2026-12-10.md#l50-l51-kernel-accepted)通过；计算窗口表单和 API 文档交前端（[交付帖](../collab/threads/2026-12-10.md#l50-filter-delivery)） | [详情](#l50) |
| L51 | 12-10 | 起始点检测 `onset`：`threshold`、`integral`（用户的积分百分比法）、`aic`、`wavelet` 四种算法（多事件的 `onsets` 用户 12-10 删除，见详情） | 后端 | ✅ 完成 | — | 2026-12-10 | 12-10 四步一次做完（用户让直接做完整的，之后逐个算法审查）：`onset`、`onset_details`、登记名 `onset`、公式函数 `onset(y, x[, 平滑, 窗口, 阈值])`；`onsets` 做完后用户审查时删除；审查 `integral` 后改回纯相对的判据（尺度靠试，起手值按用户数据定），加真实数据回归样例，823 项通过（[执行记录](kernel_log/2026-12-10.md#l51-起始点检测12-10)）；和原方案不同的地方见记录的「与计划的出入」；用户审查完四种算法；第三方复验 2 高 4 中 2 低全部修复，`integral`、`aic` 去掉方向，小波加噪声下限 1e-3（用户定），825 项通过（[修复记录](kernel_log/2026-12-10.md#l51-第三方复验修复12-10)），库部分 12-10 [第三方验收](../collab/threads/2026-12-10.md#l50-l51-kernel-accepted)通过；表单、API 参考交前端，诊断图待定（[通知帖](../collab/threads/2026-12-10.md#signal-analysis-ui)） | [详情](#l51) |
| L52 | 12-10 | 周期分析：主周期、切周期、逐周期统计、同步平均、正弦拟合 | 后端 | ⏸ 暂停 | — | | 用户 12-10 提出，同日定暂缓：周期信号种类太多，原脚本只针对压电的一次测试，做成专门模块容易被误解为通用算法；有明确需求时再讨论（[记录](kernel_log/2026-12-10.md#l52-暂缓12-10)） | [详情](#l52) |
| L53 | 12-10 | 需要 x 的计算可显式按行序号：`x='index'` | 后端 | ✅ 完成 | — | 2026-12-10 | 用户 12-10 提出、定方案（显式声明，没给 x 仍报缺 x，[回帖](../collab/threads/2026-12-10.md#x-by-index-plan)）；12-10 库的 5 个算子、`run_operation`、公式 `index(y)` 和桌面后端做完，836 项通过（[执行记录](kernel_log/2026-12-10.md#l53-需要-x-的计算可显式按行序号12-10)），12-10 [第三方验收](../collab/threads/2026-12-10.md#x-by-index-backend-accepted)通过；界面由前端 D37 接入（[前端交付](../collab/threads/2026-12-10.md#x-by-index-frontend-delivery)） | [详情](#l53) |
| L54 | 12-15 | 按 X 裁行 `slice_x`：起点附近裁一段；登记表扩展「输出带新 x 列」「参数按样品给」，`point_offsets`、范围参数 `span`（重采样拆出为 [L61](#l61)） | 后端，表单前端 | ✅ 完成 | 7 | 2026-12-18 | 12-17 用户两轮定稿（[回帖](../collab/threads/2026-12-17.md#l54-l60-l61-plan)），开工细节同日定；12-17 第 1 步库做完（[执行记录](kernel_log/2026-12-17.md#l54-step1)、[交付帖](../collab/threads/2026-12-17.md#l54-step1-delivery)），范围端点容差同日按用户意见补上；12-18 第 2 步桌面程序做完（[执行记录](kernel_log/2026-12-18.md#l54-step2)、[交付帖](../collab/threads/2026-12-18.md#l54-step2-delivery)），前端表单已交付；和 L58～L60 一起待第三方[复验](../collab/threads/2026-12-18.md#l58-l60-l54-review-request)；12-18 第三方[全栈复验通过](../collab/threads/2026-12-18.md#l58-l60-l54-third-party-review)，3 项边界建议当天[修完](../collab/threads/2026-12-18.md#l58-l60-l54-review-fixes)；12-18 用户桌面验收 | [详情](#l54) |
| L55 | 12-15 | 数据写出：标准宽表能被 `Dataloader` 原样读回，另有普通表；输出表 `OutputTable`（`DataSet` 的子类）可自由拼装，出口处才校验 | 后端 | ✅ 完成 | 11 | 2026-12-23 | 第三方 12-15 路线 B，用户定；D05 导出数据表复用；先「讲」；12-19 排期 8 → 9（L62 提前）；同日 9 → 10（数据集工作台插在 L62 之后，[用户定](../collab/threads/2026-12-19.md#dataset-workbench-user-decisions)）；12-20 10 → 11（先补 L63，[提议帖](../collab/threads/2026-12-20.md#l63-proposal)）；12-23 讲方案，用户定输出表复用编辑方法、`DataSet` 做父类，发帖请前端、第三方看（[提议帖](../collab/threads/2026-12-23.md#l55-l56-proposal)）；同日三方讨论后定稿，库完成（[执行记录](kernel_log/2026-12-23.md#l55-library)、[交付帖](../collab/threads/2026-12-23.md#l55-l56-library-delivery)）；前端已登记 API（[交付](../collab/threads/2026-12-23.md#l55-l56-api-delivery)），全量复跑通过；[第三方复验通过](../collab/threads/2026-12-23.md#l55-l56-library-accepted)，2 处 P2 建议已修（[记录](kernel_log/2026-12-23.md#l55-l56-p2)）；同日用户验收，**结项**（[结项记录](kernel_log/2026-12-23.md#l55-l56-closeout)） | [详情原文](kernel_log/2026-12-23.md#l55-details) |
| L56 | 12-15 | 统一保存 `DrawnFigure.save`、`Figures.save`：Matplotlib 按绘图器的设置存、不受全局 `savefig.*` 影响，Plotly 转交 `write_fit_html` | 后端 | ✅ 完成 | 11 | 2026-12-23 | 第三方 12-15 路线 B，用户定；落实审阅 II M3「导出时核对 `rc_context`」；D05 复用；先「讲」；12-19 排期 8 → 9（L62 提前）；同日 9 → 10（数据集工作台插在 L62 之后，[用户定](../collab/threads/2026-12-19.md#dataset-workbench-user-decisions)）；12-20 10 → 11（先补 L63，[提议帖](../collab/threads/2026-12-20.md#l63-proposal)）；12-23 用户定稿（[提议帖](../collab/threads/2026-12-23.md#l55-l56-proposal)）；同日库完成（[执行记录](kernel_log/2026-12-23.md#l56-library)）；[第三方复验通过](../collab/threads/2026-12-23.md#l55-l56-library-accepted)，2 处 P2 建议已修（[记录](kernel_log/2026-12-23.md#l55-l56-p2)）；同日用户验收，**结项**（[结项记录](kernel_log/2026-12-23.md#l55-l56-closeout)） | [详情原文](kernel_log/2026-12-23.md#l56-details) |
| L57 | 12-15 | 起始点输出真实数据点：登记的 `onset` 每个通道给出行号、x、y 三列；x 不等距时起点取离网格起点最近的真实行 | 后端 | ✅ 完成 | — | 2026-12-15 | 12-15 做完，839 项通过，pyright 0 错误，Sphinx 零警告（[执行记录](kernel_log/2026-12-15.md#l57)）；前端改了结果表和 API 文档，12-15 [第三方全栈验收](../collab/threads/2026-12-15.md#l57-accepted)通过，待用户桌面确认（[交付帖](../collab/threads/2026-12-15.md#l57-delivery)）；12-18 用户验收 | [详情](#l57) |
| L58 | 12-17 | 等距处理统一：公开 `uniform_grid` 与临时容器 `UniformGrid`；`baseline` 的 `snip`、`arpls` 不等距时插值；计算预览标出重采样的样品和通道 | 后端，提示前端 | ✅ 完成 | 7 | 2026-12-17 | 12-17 库、Session、`views` 和前端提示全部接通（[执行记录](kernel_log/2026-12-17.md#l58)、[接通帖](../collab/threads/2026-12-17.md#l58-views-delivery)），待第三方复验；12-18 第三方[全栈复验通过](../collab/threads/2026-12-18.md#l58-l60-l54-third-party-review)，3 项边界建议当天[修完](../collab/threads/2026-12-18.md#l58-l60-l54-review-fixes)；12-18 用户桌面验收 | [详情](#l58) |
| L59 | 12-17 | 点结果与源数据的关联：计算结果列的 `father_idx` 指向源列；工具函数 `points` 按样品和源通道取出行号、x、y | 后端 | ✅ 完成 | 7 | 2026-12-17 | 12-17 做完（[执行记录](kernel_log/2026-12-17.md#l59)、[交付帖](../collab/threads/2026-12-17.md#l59-delivery)）；前端已登记 API；无来源标 -1、预览填 `source_channel` 也已接通，待第三方复验；12-18 第三方[全栈复验通过](../collab/threads/2026-12-18.md#l58-l60-l54-third-party-review)，3 项边界建议当天[修完](../collab/threads/2026-12-18.md#l58-l60-l54-review-fixes)；12-18 用户桌面验收 | [详情](#l59) |
| L60 | 12-17 | 计算输入的中间缺测提示：取数据列时找出中间（不在开头、末尾连续段的）NaN，算完给一条提示、不中断；新警告类 `PlotlibWarning`，计算预览列出 | 后端，提示前端 | ✅ 完成 | 7 | 2026-12-17 | 12-17 库、Session、`views` 做完（[执行记录](kernel_log/2026-12-17.md#l60)、[交付帖](../collab/threads/2026-12-17.md#l60-delivery)），[前端联调通过](../collab/threads/2026-12-17.md#l60-frontend-connected)，可交第三方复验；API 登记随大版本；12-18 第三方[全栈复验通过](../collab/threads/2026-12-18.md#l58-l60-l54-third-party-review)，3 项边界建议当天[修完](../collab/threads/2026-12-18.md#l58-l60-l54-review-fixes)；12-18 用户桌面验收 | [详情](#l60) |
| L61 | 12-17 | 重采样 `resample`：只按 x（可以是序号），`method='linear'` 严格单调插值、`method='bin'` 分箱平均；不做按路程 | 后端，表单前端 | ✅ 完成 | 7 | 2026-12-18 | 12-17 第三方讨论后用户定（[回帖](../collab/threads/2026-12-17.md#l61-resample-decision)）；12-18 开工细节用户定，同日第 1 步库做完（[执行记录](kernel_log/2026-12-18.md#l61-step1)、[交付帖](../collab/threads/2026-12-18.md#l61-step1-delivery)）；同日前端交付表单，后端修了共用网格的预览行数（[执行记录](kernel_log/2026-12-18.md#l61-preview-rows)），前端复验通过；第三方审查报的 5 项库问题已修（[执行记录](kernel_log/2026-12-18.md#l61-review-fixes)）；同日第三方复核通过（[复核帖](../collab/threads/2026-12-18.md#l61-final-accepted)）、用户验收 | [详情](#l61) |
| L62 | 12-19 | 数据集处理层（项目阶段）：和「计算」并列的一层，草稿 → 保存；第一期 8 个库操作 + `point_rows`，动因场景是各通道按自己的起点裁切、从序号 0 开始拼成一个数据集 | 后端，界面前端 | ✅ 完成 | 8 | 2026-12-20 | 12-19 用户提出，推翻 12-18「不做按通道对齐」；不做显式多步计算；发帖请前端、第三方讨论（[讨论帖](../collab/threads/2026-12-19.md#crop-align-discussion)）；12-19 用户定排在排期 8（L55、L56）之后，导出做完接着设计工程文件，具体序号随后和前端同步（[同步帖](../collab/threads/2026-12-19.md#crop-align-schedule)）；12-19 用户定做成整层数据集处理，分期 P0～P5 定稿（[定稿帖](../collab/threads/2026-12-19.md#processing-layer-plan)）；同日用户更正排期：P0～P3 为排期 8，排在 L55、L56 之前（[改排期帖](../collab/threads/2026-12-19.md#processing-layer-reschedule)）；12-19 P0 设计用户定，发帖请第三方审查、前端评估表格控件（[P0 设计帖](../collab/threads/2026-12-19.md#processing-layer-p0)）；12-19 前端评估后用户定：Qt 表格、行号半开区间、复数写成文本、表格编辑只记改动（[回帖](../collab/threads/2026-12-19.md#processing-layer-p0-decisions)）；同日第三方正式审查提 5 条，按后端做法收口，**P0 定稿**（[定稿帖](../collab/threads/2026-12-19.md#processing-layer-p0-final)）；同日 P1 第 1 步 `point_rows`、`trim_rows`、`delete_rows` 完成（[执行记录](kernel_log/2026-12-19.md#l62-p1-step1)）；第 2 步通道和样品类 7 个函数完成（[执行记录](kernel_log/2026-12-19.md#l62-p1-step2)）；第 3 步外部表格互通完成（[执行记录](kernel_log/2026-12-19.md#l62-p1-step3)），**P1 库核心交付**（[交付帖](../collab/threads/2026-12-19.md#l62-p1-delivery)）；前端已登记 `docs/api/` 和 `view_types`；第三方审查 6 项已修（[执行记录](kernel_log/2026-12-19.md#l62-p1-review-fixes)、[复核帖](../collab/threads/2026-12-19.md#l62-p1-review-fixes)）；同日第三方[复验通过](../collab/threads/2026-12-19.md#l62-p1-final-accepted)、用户验收，**P1 ✅**；同日 P2 桌面后端按用户定的方案完成（[执行记录](kernel_log/2026-12-19.md#l62-p2)、[交付帖](../collab/threads/2026-12-19.md#l62-p2-delivery)）；第三方审查 4 项已修、用户定允许空表（[复核帖](../collab/threads/2026-12-19.md#l62-p2-review-fixes)）；同日第三方[复验通过](../collab/threads/2026-12-19.md#l62-p2-final-accepted)；前端交 P3 窗口（[组件交付帖](../collab/threads/2026-12-19.md#l62-p3-frontend-delivery)），用户定 P3 接线方案（见详情「P3 接线方案」）；同日接线第一步完成，除有改动时关窗和退出程序外都已接上（[执行记录](kernel_log/2026-12-19.md#l62-p3-wiring)、[交付帖](../collab/threads/2026-12-19.md#l62-p3-wiring-step1)），前端交关闭与退出接口后接上关窗和退出（[执行记录](kernel_log/2026-12-19.md#l62-p3-close)），**P3 接线交付**（[交付帖](../collab/threads/2026-12-19.md#l62-p3-wiring-delivery)），等第三方全栈复验、用户桌面验收；12-20 随 D40 第三方全栈复验通过、用户实机验收，**P0～P3 ✅**（P4、P5 之后再排）；同日后端收拢 D40 的 `workbench` 过渡参数（[执行记录](kernel_log/2026-12-20.md#d40-workbench-cleanup)），**L62 结项**，P4、P5 拆出为 [L63](#l63) | [详情原文](kernel_log/2026-12-20.md#l62-details) |
| L63 | 12-20 | 数据集处理层第二期（原 L62 的 P4、P5）：第二批操作 `mask_rows`、`sort_rows`、`drop_empty_rows`、`split_channels`、`join_columns`；收敛「数据重排」、`slice_x`、`set_values` | 后端，界面前端 | ✅ 完成 | 10 | 2026-12-20 | 12-20 L62 结项时拆出；同日用户定先补、排期 10，新操作接入要像计算一样顺畅，后端提议处理操作登记表（[提议帖](../collab/threads/2026-12-20.md#l63-proposal)）；同日用户定第一期也迁入、第二批语义和原 P5，前端登记 D42，后端确认契约、出实施计划（拼接属于工作台、这次做）；同日第 1 步库的登记表与第二批操作完成（[执行记录](kernel_log/2026-12-20.md#l63-step1)、[交付帖](../collab/threads/2026-12-20.md#l63-step1-delivery)）；第三方审库 2 项 P1、1 项 P2 已修（[执行记录](kernel_log/2026-12-20.md#l63-step1-review-fixes)、[补修帖](../collab/threads/2026-12-20.md#l63-step1-review-fixes)），同日第三方[复验通过](../collab/threads/2026-12-20.md#l63-step1-accepted)；第 2 步上半（通用步骤、按类型换算和换快照、步骤说明、`derive_dataset` 收敛）完成（[执行记录](kernel_log/2026-12-20.md#l63-step2a)、[交付帖](../collab/threads/2026-12-20.md#l63-step2a-delivery)）；前端交 D42 类型和通用表单后，第 2 步下半（投影、通用表单入口、候选数据集、接线回填）完成（[执行记录](kernel_log/2026-12-20.md#l63-step2b)、[交付帖](../collab/threads/2026-12-20.md#l63-step2b-delivery)）；前端交 P2 真实接线，第三方[全栈复验通过](../collab/threads/2026-12-20.md#l63-d42-full-accepted)（922 项），同日用户实机验收通过，后端删旧 8 种表单换算并改第三方提的 2 处非阻塞建议（[执行记录](kernel_log/2026-12-20.md#l63-cleanup)、[交付帖](../collab/threads/2026-12-20.md#l63-cleanup-delivery)），等前端清理旧表单类型；`join_columns`、桌面开放 `join_samples` 要多来源派生记录，和 D02 一起设计；开工前先「讲」；同日前端删旧表单类型（[前端结项帖](../collab/threads/2026-12-20.md#d42-cleanup-delivery)），后端复查全过，**L63 结项**（[结项记录](kernel_log/2026-12-20.md#l63-closeout)）；拼接仍按 D42 的方式留在工作台里（只有一个数据集时置灰），多数据集组合窗口另行讨论 | [详情原文](kernel_log/2026-12-20.md#l63-details) |
| L64 | 12-22 | 公式支持科学常数：`const.名字` 引用 `scipy.constants` 的常数，新增公开函数 `formula_constants` | 后端，常数菜单前端 | ✅ 完成 | 10.75 | 2026-12-22 | 12-22 用户提出；后端建议加 `const.` 前缀、导入时建只读表，排在 L55、L56 之前；发帖请前端、第三方讨论（[提议帖](../collab/threads/2026-12-22.md#l64-proposal)）；同日三方意见一致，用户定稿：常数全收、现在就做；库部分完成（[执行记录](kernel_log/2026-12-22.md#l64-library)、[交付帖](../collab/threads/2026-12-22.md#l64-library-delivery)），前端登记 API、加常数菜单和悬停（[前端交付](../collab/threads/2026-12-22.md#l64-frontend-delivery)），第三方[全栈复验通过](../collab/threads/2026-12-22.md#l64-full-accepted)；前端按用户意见做了前缀视觉精修，[复验通过](../collab/threads/2026-12-22.md#l64-const-marker-accepted)；同日用户实机验收，**L64 结项**（[结项记录](kernel_log/2026-12-22.md#l64-closeout)） | [详情原文](kernel_log/2026-12-22.md#l64-details) |
| L65 | 12-23 | Matplotlib 标签里中文和数学式混写时，中文显示成方框 | 后端 | ✅ 完成 | 13 | 2026-12-24 | 12-23 讲 L56 时实测发现，与保存无关；用户定和 D09 一起做；12-24 用户定用公开功能换字体顺序，同日做完（[执行记录](kernel_log/2026-12-24.md#l65-math-fonts)、[交付帖](../collab/threads/2026-12-24.md#l65-delivery)），第三方[复验通过](../collab/threads/2026-12-24.md#d05-l65-third-party-accepted)；同日用户在真实桌面验收，**L65 结项**（[结项记录](kernel_log/2026-12-24.md#l65-closeout)） | [详情原文](kernel_log/2026-12-24.md#l65-details) |
| L66 | 12-25 | 分层公式：分行公式每行可选「每个样品、每组、全部」一层，样品间、组内、组间计算自由组合、按行执行；成套方法 `combine` | 后端，界面前端 | ✅ 完成 | 13.75 | 2026-12-25 | 12-25 用户试用后提出，排在 D02 前面；三方意见同日收口，用户定稿；**P1 库、P2 请求与 Session 已交付**（[库](kernel_log/2026-12-25.md#l66-library)、[桌面后端](../gui/gui_log/2026-12-25.md#d47-session)、[字段提议](../collab/threads/2026-12-25.md#l66-session-delivery)），表单转换与接线已交付（[记录](../gui/gui_log/2026-12-25.md#d47-wiring)）；用户实机反馈后加了范围、X 核对开关和 X 概况，前端做了八项精修，[第三方验收通过](../collab/threads/2026-12-25.md#d47-refine-accepted)，同日用户实机验收，**L66 结项**（[结项记录](kernel_log/2026-12-25.md#l66-closeout)）；寻峰拆出为 [L67](#l67)，按成员顺序计算拆出为 [L68](#l68) | [详情原文](kernel_log/2026-12-25.md#l66-details) |
| L67 | 12-25 | 寻峰与拟合：库的算子，加独立小程序 `plotlib_peaks`，和主程序只用数据集来往 | 后端，菜单入口前端 | ✅ 完成 | 13.9 | 2026-12-25 | 从 L66 拆出；用户定为独立小程序，寻峰和拟合都做。算子收进 `operators/` 子包，用六类真实数据试过，修完对抗审查 23 条和第三方复验 4 项，前端加了菜单和组目录入口；[第三方验收通过](../collab/threads/2026-12-25.md#l67-wired-accepted)，**L67 结项**（[结项记录](kernel_log/2026-12-25.md#l67-closeout)） | [详情原文](kernel_log/2026-12-25.md#l67-details) |
| L68 | 12-25 | 遍历、成员次序与相邻比较：公式函数 `per_sample`、`per_group`、`position`、`previous`、`running_sum`、`count`，成套方法「与前一个比」，函数信息接口 | 后端，界面前端 | ✅ 完成 | 13.8 | 2026-12-25 | 从 L66 实机反馈拆出；12-25 用户[定稿](../collab/threads/2026-12-25.md#l68-decision)；库和桌面后端已交付（[库](kernel_log/2026-12-25.md#l68-library)、[桌面后端](../gui/gui_log/2026-12-25.md#l68-backend)），前端做了菜单和循环块（D48），第三方分两次验收通过（[后端](../collab/threads/2026-12-25.md#l68-backend-accepted)、[前端](../collab/threads/2026-12-25.md#d48-toolbar-accepted)），同日用户实机验收，**L68 结项**（[结项记录](kernel_log/2026-12-25.md#l68-closeout)） | [详情原文](kernel_log/2026-12-25.md#l68-details) |
| <a id="l69"></a>L69 | 12-25 | Matplotlib 两处画不出来的情况：数学式写错、双对数轴遇上空列 | 后端 | ✅ 完成 | — | 2026-12-25 | 做工程文件前的[通读检查](../gui/gui_log/2026-12-25.md#d02-code-audit)查出（A1、A2），用户定先修；同日做完（[执行记录](kernel_log/2026-12-25.md#l69)），[第三方复验](../collab/threads/2026-12-25.md#d02-blueprint-and-audit-review)通过，**结项** | — |
| <a id="l70"></a>L70 | 12-25 | 复数画图和计算的统一规则，重采样网格的点数上限 | 后端 | ✅ 完成 | — | 2026-12-25 | 同一次检查的 A7、A8，用户定接着改；同日做完（[执行记录](kernel_log/2026-12-25.md#l70)），[第三方复验](../collab/threads/2026-12-25.md#d02-blueprint-and-audit-review)通过，**结项** | — |

## 2. 约定

<a id="11-七个动作"></a>

### 2.1 七个动作

用户的要求：**逻辑与架构修改必须让用户知晓并学习清楚，不能在用户没弄懂的情况下把改动做完。**机械性、可自动验证的工作直接做。
6.6b 起（2026-11-20）的分工是「用户定、执行者写、用户看 diff」。

每个逻辑小节按七个动作走，一次只走一个小节：

| 动作 | 做什么 |
| --- | --- |
| 讲 | 用几句话说明这一节解决什么问题、为什么现在做 |
| 读 | 指出要读的代码（文件 + 函数名），回答问题 |
| 定 | 列出要用户决定的事，给出建议和理由，等用户定下来；用户改了主意就按用户的来，并写回本文 |
| 测 | 先写测试，先确认它在改之前是失败的 |
| 改 | 实现；每处行为变化都讲清原因 |
| 验 | `python -m pytest -q`、`pyright src/plotlib tests`、`sphinx-build -W --keep-going -b html docs/api docs/api/_build/html`，逐条对照验收条件 |
| 记 | 更新本文顶部状态、第 5 节进度表，把执行记录追加到 [内核日志](kernel_log/README.md) 的当日分卷 |

### 2.2 其他约定

- 设计取舍属于用户：给一次理由，之后按用户的决定执行；不连环提问，测试期望一次列好再确认。
- **测试要克制**（2026-11-23 用户定）：「能保证运行就行」。一类行为一条测试，场景在测试里循环，不逐个 parametrize；
  边界和回归作为同一测试里的断言保留。重构途中旧测试是安全网；结构变了以后，测已消失结构或多层重复的测试经用户同意清理。
- 修改代码用编辑工具逐处修改，让用户能看到 diff；注释和文档用中文。文档字符串按 numpydoc（英文节标题、中文正文），不写开发历史。
- `scripts/` 里的脚本由 `tests/kernel/test_scripts.py` 覆盖（造小数据调用 `main(path, show=False)`）；不要直接运行脚本（`path=None` 会弹文件对话框）。
- 是否提交、何时提交由用户决定，执行者不提醒、不自己提交（用户明确要求时除外）。
- 不跨步骤，不顺手修本文没列出的问题；发现了就记下来告诉用户。本文与代码不一致时以代码为准，并告诉用户。
- **计划先行**（2026-12-01 用户定）：排期、顺序、范围有变动，先写进本文（库）或 `gui/gui_plan.md`（桌面程序），再动手；做完登记进对应的 `*_log.md`。

### 2.3 目标

同一份数据、同一套绘图模式（普通叠加、分组、逐样品关系图、双 Y 轴，以及第 4 节的柱状图、散点图），
可以选择不同 backend 渲染：matplotlib 出静态图，Plotly 出交互图 / HTML。只保留一个绘图器作为数据与模式入口，配多个渲染实现。

### 2.4 原则（原 BACKEND_PLAN 第 3 节，2026-11-16）

未经重新讨论不要改动。

1. **职责分层**：取数 → 绘图 → 格式化，三者分开。不要把取数和渲染绑在一起。
2. **模式只实现一次**：分组顺序、重复样品去重、样式归属、曲线属于哪张图 / 哪个轴，都在公共层（绘图计划）决定，不在每个 backend 各写一份。
3. **滑块是画完之后的可选交互**，不是一种新的绘图模式。它只控制已有曲线的显隐，不重新取数，也不做 Python 端计算。
4. **公共配置翻译，原生回调不翻译**：常用设置用样式对象（标准写法），由各 backend 翻译；
   `ax.spines`、`FuncFormatter`、`fig.update_*` 这类原生操作保留为各后端自己的回调，使用原生回调就表示这部分不保证跨后端兼容。
5. **扩展能力显式检查**：某个 backend 不支持的功能要明确报错，不要悄悄忽略或改成别的效果。
6. **回调统一约定**：接收对象并原地修改，返回值忽略。执行顺序固定为：默认格式 → 用户 formatter → 保存结果。
7. **翻译不只是改参数名**：例如 Plotly 对数轴的 `range` 用 log10 值，需要 backend 换算；`scaler` 只改变刻度显示，不等于把数据乘以系数。

### 2.5 补充原则（2026-11-23，11-24 放宽）

2026-11-23 用户要求，依据当天几轮第三方审查补充；11-24 按审查「修复收益与维护成本」一节放宽，
用户定：边缘情况不追求面面俱到。同样未经重新讨论不要改动。

**先看值不值得修**：按使用频率、出错后果、修复成本决定投入，下面 8～14 都在这个前提下执行。

- 会**静默**算错、读错、画错的（数值、单位、样品归属、图上的数据）：即使少见也修，并核对最终结果、跑全量测试；
- 改一两行就能堵住的边界（如 `np.asarray` 收标量、空 `tickformat`）：顺手修，一条针对性断言即可；
- 罕见组合要加层次、专用流程或依赖库的私有接口才能做到的：先问有没有实际用途；没有就用后端原生默认行为，
  在文档字符串里写明适用范围，不为它长期背维护负担。收窄已公开的行为要当接口变更处理。

<!-- markdownlint-disable MD029 原则接着 2.4 的 1～7 编号，别处按号引用 -->
8. **以实际状态为准**：回调先读后端对象的实际状态，不按我们记的推断；前面的回调（含原生回调）改过什么都要认。
   后端会丢掉的信息（如空心后丢的填充色）才由我们另记一份，作为补充。逐点的值（颜色数组）整组读写，不只看第一个。
9. **写法的三种含义分清**：字段没写 = 保持现状；写了值 = 改成这个值；明确写「自动」（如 `limits` 的 `None` 端）= 交回后端自动计算，
   之后加的数据也要能撑开。任意先后组合回调时都按这三条解释；空值（如 `tickformat=''`）与没写相同。
10. **两个后端效果对齐**：常用的公共写法在两个后端效果一致；后端语义不同（单侧范围、线形标记）由翻译层补齐。
    补齐成本高的（见上面「先看值不值得修」）用后端原生行为，差异写进这个选项的文档字符串，或按原则 5 报错。
11. **尽早报错**：单个字段的错误在创建样式或翻译时报（格式字符串先试格式化一次、尺寸拒绝 NaN 和无穷大），
    不拖到渲染、保存图片或导出时才报；选项之间的组合冲突（如 Plotly 对数轴的 `tickformat` 与 `minor_labels='short'`）
    在回调都执行完、最终配置确定后再查。
12. **失败不留半成品**：一次操作要么全部生效，要么什么都不变。先在局部算好、校验通过再写回（`select`、`update_attributes` 的列索引）；
    画图出错时关掉这次建的图窗，`self.figures` 保持上一次的结果。
13. **现读不缓存，入口同校验**：持有数据集的对象每次读数据集的当前状态（先 `ensure_updated`），不在创建时复制引用；
    同一件事的不同入口（按位置取列、按 `Column` 取列）走同一套校验，校验各自读取的数据集。
    位置、样品号、通道号分清：负数位置在入口换成真实位置；`father_idx` 记直接来源、`initial_idx` 记原始位置；
    分配新样品号时在源数据集当前的、实际输入的、已有结果的样品号里查重。
14. **数值稳健**：计算前提升到足够的精度（整数、单精度、`complex64` → 双精度，精度更高的不降），保留类型的语义（复数取模），
    避免中间步骤溢出或下溢（按阶数选缩放）。改数值算法时，用随机数据与原公式对照。
<!-- markdownlint-enable MD029 -->

### 2.6 测试约定（2026-11-23）

仍守「测试要克制」，验收深度按风险定：

- 写测试前先写清一条能手算的样例：输入、预期输出、出错时抛什么、失败后对象是什么状态；
- 用有区分度的数据：稀疏、无序的样品号，数值不对称的列，不同单位（如样品号 0、3 再追加 4）；
- bug 大多藏在组合里：每种回调留一条组合测试，在测试里循环几种「先 A 再 B」（含原生回调夹在中间、逐点数组）；
- 断言用户看得到的结果：涉及刻度文字、偏移、格式的先 `canvas.draw()` 再检查，Plotly 的轴范围用 Kaleido 渲染核对；两个后端都测；
- 回归测试要先确认在修复前是失败的；覆盖率只用来找没跑到的分支，验收看输出和失败后的状态。

### 2.7 用户偏好（2026-11-24）

设计时参照：依赖显式（`functools.partial`）；数据流在调用处看得见；接口统一；可调的渲染值要显式（如 dpi），不写死魔法数；
自由传参，不给特殊情况加多余限制；结构一致性（一个主题一个样式对象）。

### 2.8 暂不做（2026-11-18 起）

- 不自动翻译任意 matplotlib 回调；不引入 Dash 或自定义 JavaScript（如滑块的任意区间筛选）；
- 不把峰值汇总图这类特殊绘图强行纳入普通多线模式；
- `names`、`units` 改名；降低 `requires-python`；
- DataSet 的元数据不合成「元数据表」（用户 2026-11-23 定：平行列表是有意的设计，见 3.3）。

审阅 II 之后**仍然有效的「不做」**（理由见两份回复和审阅方裁决）：

- 公共层不拆，不为声明式样式在库里开第二个入口（M1）；
- 数据层不改名（M2）；
- 不改用纯面向对象的 Figure 建图（M3；导出一致性在桌面程序的导出那一步验收）；
- 数组视图不做防御性复制，`form_array` 不放宽输入类型，等有实际需求再说（K11）。

## 3. 当前架构（2026-11-20 定稿）

> 2026-11-20 定稿（步骤 6），之后的增补随记录更新。以后改结构要重新讨论。

### 3.0 数据流与模块（2026-11-20 定稿，2026-12-01 按现有代码更新，12-04 补新模块）

```text
Dataloader → DataSet → 按需 select / by → sample_views / group_views 显式循环 → merge / merge_groups；reduce_groups
        │              │
        │              ▼
        │        Group(dataset, config)：分组的唯一主人（3.1）
        ▼              ▼
DataPlotter(dataset, groups, cmap, 字体, 外观样式对象, plotrange, channel_x, channel_y, figsize, dpi, backend)   ← 唯一入口（plotter.py）
   plot(layers, by, merge_groups, formatters, figure_formatter, legend_title, colorbar)：曲线类（折线、散点、双 Y 轴）
   plot_bars(channels, x, series, reduce, errors, mode, width, styles, formatters, figure_formatter, legend_title)：柱状图
   → 计划 → _render → figures；add_slider / add_page_slider（Plotly）
        │ ① 生成计划（batch.py：plan_batch 按组 / 样品分图、抄组样式快照、逐张调用 plan.py 的单图核心 plan_figure、统一算共享范围；plan_bars；版式由规则决定：有右侧图层 → dual_y，by='sample' → xy，其余 → multiline，柱状图 → bars）
        ▼
   list[FigureSpec]（plot_spec.py：约定）
   图：key、名字、单位、neglog、版式、图例标题、颜色条；曲线：LineSpec / ScatterSpec / BarSpec（数据、标签、色带位置、样式、左 / 右轴）
        │ ② backend.draw(spec, figsize, formatters, figure_formatter)；多张计划时 Plotly 用 draw_pages
   ┌────┴─────────────────────┐
   ▼                          ▼
MatplotlibBackend          PlotlyBackend          （backends/：只管渲染，两份逐段对应）
   读：layouts.py（排版预设）、style.py（翻译层：标准写法 → 原生值，按 dpi 换算单位）
   用：matplotlib_styles.py / plotly_styles.py（把样式用到图上，后端与格式化器共用）、bar_layout.py（堆叠柱的底边）
        │ ③ 交回 DrawnFigure(spec, fig, axes, artists)
        ▼
DataPlotter.figures = {FigureSpec.key: DrawnFigure}；取对象 figures[key].artist(样品号或系列键, 轴)
   （多张计划时 Plotly 画成一个 Figure 多页；add_slider 一条线一档，add_page_slider 一页一档）
```

| 模块 | 职责 | 依赖 |
| --- | --- | --- |
| `dataset.py` | `DataSet`（数值矩阵 + 平行的列元数据列表）、`Column` / `ColumnList` 视图；检查点 `update_attributes`、使用时自动检查 `ensure_updated`、列位置索引 `column_positions`（3.3） | numpy |
| `dataloader.py` | `Dataloader(columns_per_sample=N).load_data(path=None)`；取消选择抛 `NoFileSelected`；读入后走检查点，状态记 `'loaded'` | dataset、pandas |
| `selection.py` | 选列（L46a）：`select(data, *条件)` 返回不可修改的选区 `Selection`（原数据集 + 有序的原表列位置），`by` 在选区里再筛、`to_dataset` 导出子数据集 | dataset |
| `compute.py` | 计算层（L46b）：样品视图 `SampleView` / `sample_views` / `group_views`，回调结果 `ResultColumns`，归并 `merge`（append / extract）/ `merge_groups`，计算登记表（`register_operation`，L47 起支持一列出几部分的 `parts`）与内置计算的登记，按组汇总 `reduce_groups`；汇总方式 `Reduction` 与 `reduce_values` / `reduce_with_error`（分组汇总和柱状图共用）；12-08 按节重排，框架在前、登记在末尾 | dataset、selection、group、operators |
| `formula.py` | 公式（L46d、L48、L64、L66、L68）：白名单语法检查、编译、`run_formula`；分行公式每行可选一层，逐层写法 `s3.c1`、`g.s0.c1` | compute、formula_layers、group、SciPy |
| `formula_layers.py` | 分层公式的数值部分（L66）：每个样品、每组、全部三层怎么取值，曲线自带 X 并核对，跨成员汇总、换层求值和成员次序（L68）；不认识语法 | compute（`SampleView`）、dataset |
| `operators/peak_finding.py` | 寻峰（L67）：`peaks` 找位置、`shoulders` 找肩峰、`peak_table` 测量、`peak_details` 判定过程；登记的计算 `peaks`、`peak_table` 在 compute 里登记 | operators、dataset、SciPy |
| `operators/peak_fitting.py` | 峰形拟合（L67）：`peak_shapes`、`PeakModel`、`Background`，`start_peaks` 估初值，`fit_peaks` 拟合并给标准误差 | operators、SciPy |
| `combine.py` | 成套方法（L66、L68）：汇总、两个相比、都与参考比、与前一个比，样品间、组内、组间通用；只写出分层公式，再交给 `run_formula` | formula、group、selection |
| `operators/core.py` | 算子（L47，12-08 从 `compute.py` 拆出；12-25 改成子包 `operators/`，原来的导入写法照旧）：逐列的纯数值算法 `norm`、`normalize`、`smooth`、`zero`、`derivative`、`scale`、`integrate`、`baseline`（端点直线、迭代多项式、SNIP、arPLS），不认识数据集和登记表；`compute` 导入后登记，`plotlib.compute.*` 的写法照旧可用 | dataset（`_is_index`）；arPLS 用到时才导入 SciPy |
| `group.py` | `Group`：分组的唯一主人，校验、读写接口（3.1）；按组计算在 `compute.py`；`GroupBuilder`：样品名称自然排序、切分成分组配置、续编、生成脚本代码（步骤 12、13） | dataset、style |
| `plotter.py` | `DataPlotter`：唯一入口。补齐图层通道、定默认尺寸、把用户回调按轴打包成 `AxesFormatter`、交给后端、存结果；不导入绘图库 | plan、plot_spec、backends、layouts |
| `batch.py` | 批次（2026-12-05 L41 拆出）：`plan_batch` / `plan_figures`（曲线类：`by`、`merge_groups` 分图，取色带位置，抄组样式快照，逐张调用 `plan_figure`，统一算共享范围）、`plan_bars`（类别 × 系列的表、汇总与误差）、`resolve_groups`；计划模块里唯一认识 `Group` 的 | plan、plot_spec、DataSet、Group、compute、style |
| `plan.py` | 单图核心：`plan_figure`（按成员表和图层生成一张图，单图设置、单图检查、应用共享范围），图层检查，共享范围的计算和应用，`color_positions`，取数（按列位置索引）；不认识 `Group` | plot_spec、DataSet、style |
| `figure_editor.py` | 单图编辑（L41）：调用记录 `CurveOrigin`、修改队列 `FigurePatch`、`FigureEditor`（重放、跳过、校验定位、渲染层、回填），重画调 `plan_figure` | plan、plot_spec、backends、formatters、style |
| `plot_spec.py` | 约定：样式对象 `LineStyle` / `ScatterStyle` / `BarStyle` / `ColorbarStyle` / `AxisStyle` / `FrameStyle` / `LegendStyle` / `TickStyle` 与库默认 `DEFAULT_*`；图层 `Layer`、散点映射 `ScatterMap`；曲线 `CurveBase` → `LineSpec` / `ScatterSpec` / `BarSpec`（并集 `Curve`，画法由类型决定）、`FigureSpec`、`DrawnFigure`、`Appearance`、`AxesFormatter`；不含规则、不导入绘图库 | numpy |
| `layouts.py` | 排版预设 `LAYOUTS`（multiline、xy、dual_y、bars）：每种版式的图例、边框、各轴（刻度格式、着色）、边距；`resolve_*` 是唯一写叠加顺序的地方（库默认 < 预设 < 全局 < 分组 < 格式化器） | plot_spec |
| `style.py` | 校验与翻译层：线型 / 标记 / 颜色 / 纹理 / 色带 / 图例位置 / 刻度格式 / 刻度的标准写法 → 各后端原生值；磅、英寸按 dpi 换算；颜色条的取值与对数刻度 | plot_spec、matplotlib.colors |
| `backends/` | `get_backend(name, appearance, cmap)`；`MatplotlibBackend`、`PlotlyBackend`：`draw`（一张计划一张图）、`close`，Plotly 另有 `draw_pages`、`add_slider` / `add_page_slider`；`matplotlib_styles.py`（应用翻译好的样式）、`plotly_styles.py`（收样式对象、应用时才翻译：dpi、对数轴边界、`apply_log_format`）、`bar_layout.py`（堆叠底边，两个后端共用）；只依赖约定 | plot_spec、layouts、style |
| `formatters.py` | 用户回调工厂 `make_axes_formatter(x=, y=, frame=, ticks=, custom=)`、`make_lines_formatter`、`make_scatter_formatter`、`make_bar_formatter`、`make_legend_formatter`、`combine_formatters`；按 `backend` 参数区分 | style、*_styles |
| `html_export.py` | 把 Plotly Figure 导出成随窗口缩放的 HTML；省略标题时按库的语言取默认标题 | plotly、i18n |
| `fonts.py` | `available_fonts(chinese=False)`；默认字体列表（Arial 加本机第一个中文字体），由 `DataPlotter` 在 `font_family=None` 时使用（步骤 15） | matplotlib.font_manager |
| `i18n.py`、`messages/*.json` | `set_language`、`tr`：按键查报错和提示，默认英文，简体中文缺键回退英文（步骤 16） | errors |
| `errors.py` | `PlotlibError`（`key`、`values`，转成字符串时按当前语言格式化）及带内置类型的子类 `PlotlibValueError` 等（步骤 16） | i18n |

依赖只朝一个方向：入口 → 计划 → 约定 ← 后端；后端不认识 `DataSet`、`Group`、`DataPlotter`，也不依赖规则。
`import plotlib` 不加载 Plotly 和 pyplot：后端在 `get_backend` 里用到时才导入。

### 3.0.1 公开命名与 API 文档（2026-11-20 统一，2026-11-24 统一入口）

公开接口的命名：构造参数 `dataset`、`groups`、`channel_x` / `channel_y`、样式对象 `lines` / `frame` / `legend` / `ticks`、`dpi`、`backend`。
曲线类只有一个 `plot`（4.8）：图层 `Layer(x, y, kind, side, neglog_x, neglog_y, mapping)` 写通道、画法（`'line'` / `'scatter'`）、挂哪根 Y 轴；
`by` 定哪些样品进哪张图（`'all'` / `'group'` / `'sample'`）。柱状图是 `plot_bars`。
回调按轴打包：`formatters = AxesFormatter(axes=, lines=, scatter=, bars=, legend=)` 作用于左轴，或 `{'left': ..., 'right': ...}`；整图回调 `figure_formatter(fig, axes)`。
12-02 之后新增、从 `plotlib` 顶层导出的公开对象：`GroupBuilder`（步骤 12、13）、`available_fonts`（步骤 15）、`set_language` 和 `PlotlibError`（步骤 16）；`reference.rst` 已由前端登记。

**文档**：Sphinx 从 numpydoc 文档字符串生成 API 参考，版本从 `pyproject.toml` 读取。`docs/api/sync_api.py` 补登记新增公开对象，构建时检查索引。PR 运行文档检查与构建，`main` 的相应改动通过检查后部署到 GitHub Pages。 [维护说明](../api/README.md)

### 3.1 分组输入约定（`Group`，2026-11-18 定稿）

分组（若干样品组成的、有名字的集合）只由 `Group` 解析和校验；后端只通过下面的接口读取，不自己解析配置字典。

**配置写法（唯一一种）**：`{分组名: {'num': 样品号, 其余字段...}}`。`num` 可写 int / list / tuple / range / ndarray；
样式字段 `linestyle` / `marker` / `color` 只收标准写法（3.2），创建时校验、原样保存；其余字段不检查，原样保存。
简写 `{'A': [0, 1]}` 不支持，报 `TypeError` 并提示正确写法。字段拼写不检查（`options` 返回全部字段，写错一眼能看出）。

**创建时**：逐个分组校验（是否字典 → 有无 `num` → 类型 → 元素是否整数 → 是否为空 → 是否重复 → 是否在数据集中），类型错报 `TypeError`、值错报 `ValueError`，
信息带分组名。样品号每次现查（先自动检查数据集），不存快照。**原地格式化**（用户决定）：把每个分组配置里的 `num` 改为 `list[int]`。

**读接口**（都返回副本）：`names`、`for name in group`、`sample_ids(name)`（保持书写顺序，顺序就是角色）、`options(name)`、
`linestyle` / `marker` / `color(name)`、`to_config()`。**修改接口**（先校验全部再改，返回 `self`）：`add` / `set` / `delete`。
**计算**（L46b 起在 `compute.py`）：`group_views` 逐组给出样品视图，`merge_groups` 每组生成一个新样品；`label` 传函数时名字是「组名_函数名」。组内汇总用 `reduce_groups`。

**绘图器的约定**：`groups` 只接受 `Group` 对象，且必须建在同一个数据集上（`is`）；不传时为空 `Group`，退回普通多线图。
配色用 `color_positions(dataset.sample_idx)`，按整个数据集排名一次；合并模式的组首色 = `sample_ids(name)[0]` 的颜色。
样式优先级：默认 < 预设 < `DataPlotter` 全局 < 分组 < `lines_formatter`。图例显示样品名（计划里的曲线带 `group_name`，改不改由用户定，至今未改）。

### 3.2 样式的标准写法（`style.py`，2026-11-18 定稿，11-20 样式对象化）

程序入口（样式对象、分组配置、formatter 工厂）只接受一套与后端无关的标准写法，不认识就报错，也不替用户改写；后端渲染时由翻译层翻译。

| 字段 | 标准写法 | matplotlib | Plotly |
| --- | --- | --- | --- |
| 线型 | `'solid'`、`'dash'`、`'dot'`、`'dashdot'` | `'-'`、`'--'`、`':'`、`'-.'` | 同名 |
| 自定义虚线 | `(实线长, 空白长, ...)`，正数、偶数个，单位是线宽的倍数 | `(0, (…))` | `'9px,15px'`（段长 × 线宽） |
| 标记 | `'circle'`、`'square'`、`'triangle-up'`、`'triangle-down'`、`'diamond'`、`'cross'`、`'x'` | `'o'`、`'s'`、`'^'`、`'v'`、`'D'`、`'+'`、`'x'` | 同名 |
| 颜色 | CSS 颜色名、`'#rrggbb'`、RGB 三个 0~255 的整数 | 原样 / ÷255 | 原样 / `'rgb(r,g,b)'` |

加新词：在 `style.py` 的表里加一行，两个后端各写一个原生值。样式对象的字段默认 None 表示「不改，沿用下面一层」。

### 3.3 数据集约定（`DataSet`，2026-11-23）

- **平行列表是有意的设计**（用户定）：`names`、`units`、`sample_idx` 等可以整列替换、分步修改，中途允许暂时不一致；
  `update_attributes()` 是统一的检查点：补全编号、重算派生属性（`channel_idx`、`num_samples`、`column_positions`）、校验长度和「同一通道各样品单位相同」。
- **使用时自动检查**（用户在 5 种做法里选定）：检查点记下快照（列数 + 7 个元数据列表的副本）；使用数据集的入口先调用 `ensure_updated()`，
  列表变了就自动执行完整的检查点。入口：`column_positions`、`Column.channel_idx`、各 `plan_*`、`Group` 校验、`select` / `Selection`、
  `sample_views`、`iter` / `for sample in dataset`、`sort_columns`。**新增使用数据集的入口时，开头要先调用 `ensure_updated()`。**
- **列视图是带保护的入口**：`column.sample_idx = …`、`column.unit = …` 改完即校验，失败时恢复值和状态；直接改列表是不校验的自由入口。
- **列位置索引** `column_positions`：只读 `{(样品号, 通道号): 列位置}`，在检查点里原地重建；随用随取（直接改了列表、还没被使用前视图是旧的）。
- 快照不用哈希：CPython 里 `hash(-1) == hash(-2)`；快照占数值矩阵的比例约 7 ÷ 行数，与列数无关。

### 3.4 柱状图、散点图（2026-11-23 设计，已完成）

设计讨论原文在 [内核历史归档](kernel_log/kernel_log.md) 第 2 节。下面是仍然有效的约定，细节以代码和原文为准：

- **样式对象按画法拆开**：`LineStyle`（折线）、`ScatterStyle`（散点，`filled=False` 画空心点）、`BarStyle`（柱：填充、描边、纹理、误差棒外观）；分组配置按画法检查字段，线条回调按画法分派（原文 4.2）。
- **计划层的曲线按画法拆开**：`CurveBase` 下分 `LineSpec`、`ScatterSpec`、`BarSpec`，画法由类型决定，后端用 `match` 分派；计划决定「画什么」，后端决定柱「怎么摆」（原文 4.3）。
- **柱状图是一张表**：类别 × 系列，两个维度从样品、分组、通道中选，恰好一个是通道；入口 `plot_bars`（原文 4.4）。
- **散点的第三通道映射**：`ScatterMap` 把一个通道映射到颜色、一个映射到大小，颜色映射配颜色条 `ColorbarStyle`（原文 4.5）。
- **轴线位置（蝴蝶图）用回调**，库不加专门功能（原文 4.6）。
- **统一绘图入口**：曲线类绘图只有一个 `plot(layers, by, merge_groups, ...)`，成员、轴结构、画法三件事分开；柱状图另有 `plot_bars`（原文 4.8）。

## 4. 详情

只放主表里还没完成的事项，标题是「编号 · 名称」；做完后原文归档到当日执行记录，主表那一行改链执行记录。

<a id="plotly-大数据量改用-webgl2026-12-02用户定排进路线"></a>
<a id="l17"></a>

### L17 · Plotly 大数据量改用 WebGL（2026-12-02，用户定排进路线）

桌面程序定位 Plotly 窗口黑屏时发现（GUI 计划 [D22](../gui/gui_plan.md#d22)）：用户的一个批次 33 条曲线、一页约 47 万个点，Plotly 后端全部用普通 `scatter`（SVG），页面约 10 MB，每次重新出画面要好几秒。Plotly 官方建议一万点以上用 `scattergl`（WebGL）。
做之前按七步走「讲、读、定」，要定的问题：

- 怎么切换：按单条曲线的点数、整张图的总点数，还是让调用方显式指定，阈值取多少；
- 样式差异：`scattergl` 的线型、标记、填充有哪些不支持，和现有 `style.py` 标准写法的对应关系；
- 导出和滑块：静态图导出（kaleido）、曲线滑块和翻页滑块在 WebGL 下的表现，浏览器对同一页 WebGL 上下文个数的限制（多子图时）；
- 测试：计划层或后端层断言曲线类型，不靠渲染。
验收：用户那份大批次在桌面程序里切换、缩放流畅；小数据的图和现有输出保持不变。
参考：前端 12-02 的兼容性检测（[往来帖](../collab/threads/2026-12-02.md#2026-12-02--plotly-主窗口状态切换黑屏--前端--交付webgl-兼容性检测)），逐项对照了模板线宽、空心标记、自定义虚线和 `spline` 被拒、日期轴断点下 WebGL 曲线被隐藏、叠放顺序、两种滑块、Kaleido 矢量导出里混入位图。建议默认保留 SVG，提供显式 WebGL 选项，按整张图选择，遇到不兼容的样式整图回退 SVG。「讲、读、定」时和用户一起看。

<a id="作用在绘图计划上的样式调整2026-11-18方向"></a>
<a id="l18"></a>

### L18 · 作用在绘图计划上的样式调整（2026-11-18，方向）

画之前按标准写法改某条曲线的样式，两个 backend 都生效（现在的 `lines_formatter` 是原生回调，只对一个 backend 有效）。

<a id="子集与全集颜色一致2026-11-18暂不做"></a>
<a id="l19"></a>

### L19 · 子集与全集颜色一致（2026-11-18，暂不做）

配色按本次绘图的数据集排名，从全集挑部分样品单独画时颜色与画全集时不同；这是有意的默认（子集对比度更好）。
需要时给绘图器加可选参数（如 `color_reference=全集样品号`）。

<a id="标记过密2026-11-18"></a>
<a id="l20"></a>

### L20 · 标记过密（2026-11-18）

数据点很密时标记会糊成一片，以后可能需要 `markevery` 类参数；分组配置可考虑支持 `width` / `marker_size`。

<a id="plotly-上轴-x22026-11-20"></a>
<a id="l21"></a>

### L21 · Plotly 上轴 `x2`（2026-11-20）

参照脚本做「前端模板」。

<a id="plotly-次刻度文字字号2026-11-20"></a>
<a id="l22"></a>

### L22 · Plotly 次刻度文字字号（2026-11-20）

Plotly 没有这个属性，只能在导出的 HTML 里用 JS 改；真需要时作为 `html_export` 的增强。

<a id="matplotlib-axesgrouped_bar2026-11-23-查"></a>
<a id="l25"></a>

### L25 · matplotlib `Axes.grouped_bar`（2026-11-23 查）

3.11 新增，目前是临时接口（provisional），只有并排、没有堆叠和 `yerr`；
转正并支持堆叠后，可考虑把 matplotlib 后端的柱子摆放换成它（届时依赖要升到 `matplotlib>=3.11`）。

<a id="来自不同数据集的列混用时样品号怎么解释2026-11-24未定"></a>
<a id="l28"></a>

### L28 · 来自不同数据集的列混用时样品号怎么解释（2026-11-24，未定）

`apply(column=[...])` 的列可以来自别的数据集，两边的样品 0 未必是同一个样品；
现在按「样品号相同就是同一样品」处理。审查建议把规则写进接口说明和测试，遇到实际用法再定。

<a id="超大列数2026-11-24"></a>
<a id="l29"></a>

### L29 · 超大列数（2026-11-24）

到十万、百万列时，DataSet 的 Python 列表和逐列循环会成为瓶颈，届时元数据改用 NumPy 数组、校验向量化（11-23 实测记录）。

<a id="发布2026-11-24"></a>
<a id="l30"></a>

### L30 · 发布（2026-11-24）

PyPI 发行名；sdist 是否打包测试。

<a id="多线图预设的-y-轴-y2f2026-11-24"></a>
<a id="l31"></a>

### L31 · 多线图预设的 Y 轴 `'{y:.2f}'`（2026-11-24）

Y 轴改成对数轴时同样会把小数写成 0.00（X 轴已于 11-23 去掉预设格式，Y 轴用户定暂不改）。

<a id="外观默认值写了两份2026-11-30gui-前端审阅时发现"></a>
<a id="l33"></a>

### L33 · 外观默认值写了两份（2026-11-30，GUI 前端审阅时发现）

`plot_spec.Appearance` 的默认值（`'Arial'`、`22`、`'bold'`、`100`）
和 `DataPlotter.__init__` 同名参数的默认值各写一份，改一处忘了另一处就会不一致。可选做法：构造参数的默认值引用 `Appearance` 的类属性，
或加一条测试核对两边相等。GUI 的设置只读 `DataPlotter` 的签名，不受影响。
12-04 核对：字号、字重、dpi 仍是两份；字体在步骤 15 后已不同，`DataPlotter(font_family=None)` 换算成「Arial 加本机中文字体」，`Appearance` 的 `'Arial'` 只在直接构造它时用到，做这条时一并看。

<a id="plotly-标题里的模板标记2026-12-01做-1110-时发现"></a>
<a id="l35"></a>

### L35 · Plotly 标题里的模板标记（2026-12-01，做 11.10 时发现）

Chrome 实测：颜色条标题会把单位里的 `%{...}` 替换掉（`T %{y} K` 显示成 `T  K`），坐标轴、图例标题很可能也一样。单位里写模板标记几乎碰不到，11.10 只改了悬停（用户定甲），标题要不要处理等真遇到再说。

<a id="批量改元数据列表时不查类型2026-12-01做-112-时发现"></a>
<a id="l36"></a>

### L36 · 批量改元数据列表时不查类型（2026-12-01，做 11.2 时发现）

`update_attributes` 只查长度和同通道单位，不查类型：直接写 `ds.sample_idx[0] = 'x'`（或 `1.5`、`True`）再调用它，不报错，`True` 还会把两个样品并成一个。11.2 只在 `Column` 的赋值入口查类型（用户定甲）。要不要在统一检查点里查，牵涉 `form_array`、`expandata`、读文件等所有路径，以及 `expandata` 只在 `RuntimeError` 时恢复，单独讨论。

<a id="多图层同图叠画2026-12-01审阅-ii-的-m4"></a>
<a id="l37"></a>

### L37 · 多图层同图叠画（2026-12-01，审阅 II 的 M4）

现在多个图层只能配 `by='sample'`（一张图里有多个样品时，各层的颜色和图例规则还没定）。
比如多个样品同图叠画「实测点 + 拟合线」，等有明确的科研用例时，再定颜色、图例和共享轴的规则。

<a id="跨数据集的分组名2026-12-02用户提出后面讨论"></a>
<a id="l40"></a>

### L40 · 跨数据集的分组名（2026-12-02，用户提出，后面讨论）

组名现在按数据集各自校验：不同数据集、派生数据集都可以有同名的组（如都有 `1st`）。以后若要跨数据集一起画图或对比（同名组是否视为同一组、图例怎么区分），需要再定规则。做批量编组时用户提出，先记下。

<a id="l42"></a>

### L42 · 视图变换（2026-12-05，用户定方向）

> **2026-12-15 用户定暂停**（[第三方路线分析](../reviews/2026-12-15/2026-12-15_api_and_roadmap_analysis.md)、[后端回复](../reviews/2026-12-15/2026-12-15_api_and_roadmap_analysis_claude_reply.md)）。12-05 定这一层时，计算窗口、公式和派生数据集都还没有。现在这些都有了，再做视图变换，等于把计算体系在绘图、单图编辑和工程文件里再维护一遍。下面 12-11 的两个起始点候选改由数据层的 [L54](#l54) 实现：真正裁掉行，同样解决窗外点影响 Y 轴的问题，柱状图、预览和导出也能直接用。「`plotrange` 的分层不变」一节仍然有效，只有其中「数据集层截取算子先不登记」一条由 L54 取代。以后如果需要「只对这张图临时归一化」这类快捷开关，再从这里重开。

计算分两层（用户 12-05 定）：

- **视图变换**放在单图配置层。它不改变数据形状，只决定这张图怎么看，比如归一化、平移缩放、单位换算、平滑、求导，和现有的 `neglog_x`、`neglog_y` 一样，每次从原始数据重新算。
- **数据计算**放在数据集层，即 GUI 计划 D06 的计算层。它会产生新的样品或通道，或要在别处复用，比如拟合、找峰、组内平均、公式生成新列。

视图变换只存「名字加参数」，不存函数，这样能写进工程文件。L41 完成后再讨论变换清单和放在图层还是配置里。

**候选变换：起始点与取数范围**（2026-12-11 用户定，讨论见 [`plotrange` 归哪一层](../collab/threads/2026-12-10.md#plotrange-layer-question)、[第三方评估](../collab/threads/2026-12-10.md#plotrange-layer-assessment)）。

- **按起点对齐**：复用 L51 `onset` 的参数，每条曲线各自算出起点 x0，令 x′ = x − x0。
- **按 X 窗口截取**：参数是 `(lo, hi)`，按当前的 x 去掉窗外的点。和起点对齐串联使用，就是「只看每个样品起点附近一段」。
- 两步要能单独用，也能组合。不能只靠坐标轴范围遮住窗外部分，因为窗外的点仍会参与 Y 轴自动缩放、批次共享的色阶和大小范围，Plotly 也要多传这些点。
- X 窗口截取会减少点数，是上面「不改变数据形状」的例外。但它只作用于这张图，不产生新数据，所以仍归视图层。
- 开工时要定：成员行数 `FigureMember.rows` 按行号取数，X 窗口截取按 x 值筛，两者的先后顺序。倾向先按成员行数取原始行，再做视图变换。

**`plotrange` 的分层不变**（同上，用户定）：

- 批次的 `plotrange` 给默认的行切片；`FigureMember.rows` 让个别样品例外；分组不管行范围。
- 画图入口不收按样品的字典。
- 柱状图汇总只按批次的 `plotrange` 取数，视图变换只作用于曲线和散点。要按每个样品起点后的一段做汇总，先在数据集计算层派生子数据集。
- 数据集层的「按 X 区间或相对起点截取」算子先不登记，现在用公式 `where` 就能做到，用得多再补。
- 桌面程序外观对话框里的「前 N 个数据点」容易被理解成只影响显示，已请前端调整文案和位置（[回帖](../collab/threads/2026-12-11.md#plotrange-layer-decision)）。

<a id="l43"></a>

### L43 · 本批追加新图（2026-12-05，用户提出）

> **2026-12-15 用户定取消**（[第三方路线分析](../reviews/2026-12-15/2026-12-15_api_and_roadmap_analysis.md)）。同一数据集或派生数据集另开一批就能做到，结果目录已按批次分开，各自编辑、撤销、删除。

在同一个原始数据集上，按一份新配置往现有批次里加一张图，比如「同样的样品，归一化后」。一批只对应一个原始数据集，数据计算的结果要画成新的一批。牵涉结果目录和窗口怎么显示，前端也要参与，等 L41 和 D04 跑通后讨论。

<a id="l46"></a>

### L46 · 计算算子与公式求值（2026-12-07 提出，12-08 完成）

已完成。库里的计算分三层：`selection.py`（选）、`compute.py`（样品视图、归并、计算登记表与内置计算）、`formula.py`（公式，白名单求值）；桌面程序只存「计算名加参数」或公式文本。方案、分步细节和讨论链接的原文见 [12-08 归档](kernel_log/2026-12-08.md#l46-收尾计划详情与顶部原文归档12-08)。

<a id="l47"></a>

### L47 · 第二批计算（2026-12-08 提出，12-08 完成）

已完成。四个计算 `zero`、`scale`、`integrate`、`baseline` 登记在库里；独立的数值算法都在 `operators.py`，`compute.py` 导入后登记；登记表支持一列出几部分（`parts`）；SciPy 改为必需依赖。方案和分步细节的原文见 [12-08 归档](kernel_log/2026-12-08.md#l47-详情原文12-08-归档)。

<a id="l48"></a>

### L48 · 公式按序列执行（2026-12-08 提出，12-08 完成）

已完成（L48a）。公式可以分行写，一行一个「变量 = 表达式」，完全用 Python 语法，后面的行用前面行的结果；单独的输出栏选几个变量，每个一列；表达式里的 `y` 是当前通道，用 `each` 逐通道套用；检查和求值合成一次编译（`_compile`）。桌面程序计算窗口的分行编辑区是 D35。不做公式里的循环和分支语句、不做自定义算子插件（用户 12-08 定）。方案、实施步骤的原文见 [12-08 归档](kernel_log/2026-12-08.md#l48-详情原文12-08-归档)。原定的 L48b 拆出为 [L49](#l49)。

<a id="l49"></a>

### L49 · 高级公式（2026-12-08 提出，12-25 完成）

已完成、同日验收。公式函数的算法只在 `operators/` 一份；高级公式窗口用 `scope=None`，每行的层保留。重采样会改变行数，仍先单独算。详情原文见 [12-25 归档](kernel_log/2026-12-25.md#l49-details)。

<a id="l50"></a>

### L50 · 滤波（2026-12-10，用户定）

起始点检测和周期分析的公共前处理。用户原来的 MATLAB 脚本用 FFT 把某个频率以上或以下的分量直接置零再逆变换，硬截断会在时域产生振铃；改为零相位巴特沃斯滤波（`scipy.signal.butter` + `sosfiltfilt`）。

- 登记为追加方式的计算 `filter`：`kind` 取 `'lowpass'`、`'highpass'`、`'bandpass'`，截止频率按 x 的单位换算（x 是秒时单位是 Hz），阶数可调；
- x 要严格单调；采样不等间距时先插值到等间距网格，算完映射回原来的 x；
- 公式里另给对应函数（名字实施时定）。
- 起始点函数不负责滤波，职责分开：先滤波、看结果、再找起点。

<a id="l51"></a>

### L51 · 起始点检测 `onset`（2026-12-10，用户定）

用户原有的弛豫信号处理（MATLAB，`relaxation/new`）里有一个自己试出来的「积分百分比」起始点算法：窗口化导数的变化量累积到 1% 之前算安静段，作为基线，导数持续偏离基线超过阈值处为起始点。用户 12-10 提出做成库的一个功能，并提供多种算法。后端调研了肌电、心电、地震拾取和通用变点检测的方法（[通知帖](../collab/threads/2026-12-10.md#signal-analysis-plan)附出处），常见方法多数是「特征曲线 + 判决规则」，可分五类：基线阈值类、滑窗统计比值类（STA/LTA、峰度）、两段模型类（AIC、AGLR、CUSUM、两段直线）、累积积分类（积分轮廓、用户的积分百分比法）、多尺度时频类（小波模极大值），另有学习类不做。

**支持四种**（每类一个，适合离线找单个起点）：

| `algorithm` | 类别 | 用在哪 |
| --- | --- | --- |
| `'threshold'` | 基线阈值 | 通用的经典做法；特征可选数值本身、导数（平滑信号）、TKEO 能量（爆发型信号） |
| `'integral'`（默认） | 累积积分 | 用户的方法，安静段自动判定；「静→变」型信号，如弛豫、压电响应 |
| `'aic'` | 两段模型 | Maeda AIC，几乎没有参数；阶跃、方差突变、低信噪比 |
| `'wavelet'` | 多尺度 | 平稳小波模极大值；噪声大、有漂移、形状复杂的信号 |

不做：STA/LTA 和峰度（为长记录里的多事件触发设计）、AGLR（要设分布模型、计算重）、CUSUM（和阈值类相近，多一个漂移参数）、多变点分割（是「分段」不是「起点」）、两段直线（有需求再加）。

**公共框架**（`operators.py`）：

- `onset(values, *, x, algorithm='integral', ...)`：逐列计算，返回每列起始点的 x 值，找不到为 NaN、不报错；登记为提取方式的计算，每个通道一个数；
- 公式函数 `onset(y, x)` 用默认算法，配合分行公式平移对齐（`t0 = onset(c1, c0)`、`t = c0 - t0`）；
- `onset_details(...)` 给出特征曲线、基线范围、阈值和判定点，供脚本、测试，以后桌面程序预览时画出；
- 参数一律用 x 的单位（平滑窗口、判定窗口、持续时间），内部按中位间距换算成点数；采样不等间距时内部插值到等间距；
- 安静段 `baseline=None` 时自动判定，给一个数时取开头这段 x 范围。自动判定尽量不靠外参（用户 12-10 提出，后端用合成信号试过，脚本在 `temp/l50/knee_probe.py`）：先用无参数的方法定一个肯定已在变化里的锚点（信号累积轮廓离首尾连线最远，或两段均值模型），再用数据估噪声（一阶差分的 MAD）、基线（起点前数据的中位数，迭代重估）、阈值（普适阈值 √(2 ln n)·σ）和平滑宽度（按噪声与变化幅度之比），从锚点往回找最后一个还在噪声带里的点。试验结论：阶跃、指数、斜坡、慢起在噪声 0.3 内大多偏差几十个点以内；弛豫型（升后回落）不适合「前后两个水平」模型，锚点要改用导数能量。去不掉的只有「信号模型」这一个选择，由 `algorithm`、`feature` 承担；锚点特征、居中平滑的偏差修正由验证集定；`quiet`、`threshold` 等仍可手动覆盖；
- 内置平滑只用 Savitzky-Golay（`scipy.signal.savgol_filter`），不负责滤波（见 L50）；`direction` 可选向上、向下或两者；NaN 行跳过。

**各算法要点**：

- `threshold`：安静段上求特征的均值 μ 和标准差 σ，特征在 μ ± hσ 之外持续 `hold` 的第一个点；默认 h = 3；参数 `feature`、`h`、`hold`。
- `integral`：按用户原流程，修掉原脚本的问题：找不到时返回 NaN（原来 `idx_start` 未定义就报错）；基线斜率接近 0 时不再做斜率比（原来除以零，微调悄悄失效），改为和基线噪声比较；忽略的前两窗和基线取法对齐（原来下标错开两窗）；阈值改用导数 1～99 分位数的范围（原来最大减最小，会被末尾尖峰抬高）；写死的常数开放成参数或写明理由。参数 `window`（原脚本的「滑动窗口宽度」，x 的单位）、`quiet`（判定安静段的累积百分比，默认 1%；原脚本写死，电压信号 1%、力信号原型 5%，这里开放）、`threshold`（原脚本界面上的「拐点判断阈值」，导数全幅的百分比，电压、压力各填一个）、`smooth`（原脚本的「平滑窗口宽度」）。
- `aic`：AIC(k) = k·ln var(x[:k]) + (N − k − 1)·ln var(x[k:])，取最小值，用累积和一遍算完；为满足「只有一个变化」，默认先用阈值法粗定、再在粗定点之前的区间里精修。
- `wavelet`：PyWavelets 的平稳小波变换（`pywt.swt`），长度不是 2 的若干次方的倍数时先镜像补齐；每层噪声用 MAD/0.6745 估计，系数超过 k 倍噪声即标记；至少 m 层在随尺度放大的容差内都被标记的最早位置，回到最细一层定位。参数 `wavelet='sym4'`、`levels=4`、`k=3`。SciPy 新版已删掉 `scipy.signal.cwt`，小波只能靠 PyWavelets，用户 12-10 定改为必需依赖（改 `pyproject.toml` 前已在通知帖说明）。
- ~~`onsets`（多事件）~~：12-10 做过一版（固定安静带，离开并持续 `hold` 算事件开始、回到带内并持续 `hold` 算结束，加不应期），只适合事件之间回到同一基线的脉冲串；用户真实的多事件数据是台阶式加载或叠着超低频无规则基线波动，都不成立，用户 12-10 定删除，等有真实数据再做。用户倾向的做法：**先模糊切片（粗分出每个事件所在的区间），再在每段里用单起点 `onset` 精确定位**，比在一条信号上嵌套循环找事件好；后端试过的「导数减去局部背景斜率（滑动中位数）」可作为切片的候选（`temp/l51/stairs_probe.py`）。

**12-10 审查后改回纯相对的 `integral`（用户定）**：

- 用户指出累积积分法的核心是用分窗平均和「相对总变化量的百分比」抹掉局部噪声，后端在 12-10 第一版里加的噪声估计和这个思路相反。实测也证明噪声估计有害：
  - 先低通再找起点时，一阶差分把噪声低估 4～20 倍，导致误报和漏报；
  - 用户真实数据（`G:\Data\Piezo\251103\foece_matched\origin_reordered.csv`，50 Hz）的位移有量化、电压是预处理过的，同样大量提前误报；
  - 原型和对比脚本在 `temp/l51/relative_*.py`、`temp/l51/real/compare.py`。
- `integral` 不再估计噪声：
  - 窗均值之差取绝对值后累积，到总量的 `quiet` %（默认 1%）之前算安静段。取绝对值是用户有意的设计：向上、向下的偏离都算，找的是**第一次偏离**，不是主变化；
  - 阈值是 `threshold` %（默认 5%）× 导数第 1～99 百分位数之差；
  - 导数连续 `window` 个点越过阈值的第一个点为检测点；
  - 从检测点往回走到导数最后一次回到基线水平的地方，再用两段直线精修。
- 保留第一版的这些修正：安静段对齐（原脚本错开两窗）、两端各丢半个平滑窗口、全幅改用 1～99 百分位数、找不到返回 NaN、去掉「斜率比 1.5」。
- 尺度只能试出来，用户 12-10 认可：
  - 合成验证集（1 kHz、噪声大）上合适的平滑约 160 点，用户数据（50 Hz、噪声小、安静段只有约 20 点）上约 11 点，按记录长度的比例和按噪声都定不出通用默认值；
  - `smooth`、`window` 用 x 的单位，不给时取起手值 11 点、10 点（在用户数据上与目测一致）；
  - 调参靠 `onset_details` 和以后桌面程序的诊断图。
- `aic` 的粗定改用同样参数的 `integral`，所以 `aic` 也收 `window`、`quiet`、`threshold`。
- `threshold` 算法属于「噪声统计」一派，保留噪声模型，但噪声估计改为多个间隔差分的 MAD 取最大（滤过的噪声在间隔超过相关长度后才显出真实大小），MAD 为 0（量化数据）时退回标准差。
- 验证集：
  - 合成信号显式传入合适的尺度；
  - 加「先低通再找起点」的情况；
  - 用户真实数据挑 5 个样品的力和位移，截取前 10 秒复制进 `tests/kernel/data/`，作为回归样例，允许两个采样点的误差。电压的结果随截取长度变化（阈值相对整条记录的全幅），所以不收。
- 定位（用户 12-10 定）：用最通用的两段直线精修，也就是外推起始点（切线交点），靠参数调，不必一次拟合到位。试过的「数值跑出安静段自己的包络」在真实数据上更贴近第一次偏离，但假设多、在合成数据上全部误报，不采用。
- 公式函数改为 `onset(y, x[, 平滑, 窗口, 阈值])`，尺度也能在公式里给。
- 定位做成参数 `locate`（用户 12-10 提出规则、定默认）：
  - B = 往回走到导数回到基线水平的点，偏早约半个平滑窗口（平滑把变化往前摊）；
  - K = 两段直线交点，在慢慢弯起来的信号上偏晚（找的是拐角）；
  - `'departure'`（默认）：B 在 K 之后取 B，否则取 B、K 的中点，两个方向相反的偏差互相抵消，贴近「第一次偏离」。在用户数据上 13/14 条在两个采样点以内，只用 K 时是 6/14；
  - `'knee'`：只用 K，即外推起始点，适合阶跃这类尖锐的起点。`'departure'` 在尖锐起点上会早约 1/4 个平滑窗口；
  - 原以为「K 不会晚于检测点」，实测 87% 的情况下 K 晚于检测点（检测点也被平滑摊早了），不影响规则本身。
- 纯相对的判据在纯噪声里也会给出一个点，不能用来判断「有没有变化」，这一点写进文档。
- `threshold` 审查（12-10）：在用户真实数据上失败，原因是安静段的粗定（两段均值模型）假设「一段安静 + 一次变化」，而用户的记录是「短安静 → 加载 → 保持 → 卸载 → 弛豫」，最显著的分界落在加载中间或卸载处，噪声估计本身没问题。后端提了从左边递归二分等改法，用户定**保持经典做法不改**：`integral` 才是主打（用户的独创方法），`threshold` 作为经典参照，文档写明它假设记录里只有一次主要变化，多次变化时手动给 `baseline`。

**验证集**（先写测试再写算法）：合成阶跃、斜坡、指数弛豫、S 形、爆发型信号，配不同信噪比、基线漂移和尖峰，起始点已知、随机数种子固定；每种算法在主打的信号类别上达到精度要求，文档给「该选哪种」的对照表；再加用户真实的弛豫数据作回归样例。

**分步**：① 公共框架、自动安静段、`threshold`、`integral`、验证集、登记和公式函数 → ② `aic` → ③ `wavelet`（加 PyWavelets 依赖）→ ④ `onsets`（做完后删除，见上）。

**和桌面程序深度结合**（用户 12-10 提出，库做完后和前端一起设计）：每次检测完自动画一张最简单的诊断图，用户一看就知道效果，改参数马上重算。库这边提前保证三点：`onset_details` 给出每个样品的原信号、特征曲线、安静段、基线与阈值带、起点（和锚点），前端直接画；单个样品毫秒级，验证集里顺带测耗时；不用随机数，同样的参数总得到同样的结果，预览和创建一致。诊断图放哪、怎么调参、多样品怎么翻看由前端定。

<a id="l52"></a>

### L52 · 周期分析（2026-12-10，用户定）

> **12-10 用户定暂缓。** 周期信号种类太多，原脚本只针对压电的一次测试；做成专门模块，后来的人容易误解为通用算法。下面的方案留作参考，有明确需求时重新讨论。

参考用户原有的周期处理脚本（MATLAB，`cycle`）：FFT 低通后求自相关得主周期；从手填的起始点按固定周期长度切 N 段，每段算「最大减最小」和「(最大 + 最小)/2」再平均；FFT 硬截断分出高频和低频；不同信号按全局最大值的位置循环移位对齐。改进点：起点自动、每个周期的边界实测（固定长度往后推会越切越偏）、幅值用拟合（「最大减最小」对噪声敏感）、滤波见 L50、对齐不循环移位（会把尾部转到开头）。原脚本另有一处笔误：`Period_compensation2` 用错了信号。

| 功能 | 做法 | 结果 |
| --- | --- | --- |
| 主周期 `period` | 自相关（默认）、FFT 主频，或过零点间隔的中位数 | 每个通道一个数 |
| 切周期 `cycles` | 按过平均值的上升沿（带回差防抖），或按峰值（`find_peaks`，最小间距约 0.7 个周期） | 每个周期一行：起点、终点、周期长 |
| 逐周期统计 | 每个周期的峰峰值、中点、均值、最大、最小 | 每个周期一行，另给平均和标准差 |
| 同步平均 | 每个周期重采样到相同点数后叠加平均 | 以相位 0～1 为 x 的平均波形 |
| 正弦拟合 `harmonic` | 主频上最小二乘拟合 A·sin(2πft + φ) + C（锁相放大器的原理） | 幅值、相位、偏置；两通道相位差直接相减 |

- 结果大多是「每个周期一行」，用提取方式，各样品行数可以不同；主周期、拟合结果每个通道一个数，同汇总。
- 公式函数：`period(y, x)`，以及正弦拟合的幅值、相位函数（名字实施时定），公式里就能算相位差、幅值比。
- 对齐不跨样品：每个样品各找参考点（起始点或第一个上升过零点），用公式把自己的时间轴减掉它。
- 只用 SciPy（`signal.correlate`、`find_peaks`、`butter`、`sosfiltfilt`），不新增依赖。
- 验证集：已知周期、幅值、相位的正弦和三角波，加噪声、漂移和频率轻微抖动。

<a id="l53"></a>

### L53 · 需要 x 的计算可显式按行序号（2026-12-10，用户定）

需求：单列数据（没有 x 列，只按采样顺序排列）也能用需要 x 的计算。第三方转达并列了排查清单（[提议](../collab/threads/2026-12-10.md#x-by-index-proposal)），后端盘点后用户逐项定：

- **显式声明**：x 写 `'index'` 表示按行序号 `0, 1, …, n−1`，步长 1。没给 x 仍报 `compute.operation_x_missing`，写成别的字符串报错；None 的含义不变。「序号」作默认只在界面层：X 下拉第一项是「序号」并默认选中，提交的是 `x='index'`。
- **范围**：
  - 库的 5 个需要 x 的算子，`derivative`、`integrate`、`baseline`、`butterworth`、`onset` 和 `onset_details`，都收 `'index'`；
  - `run_operation` 的 `x` 收通道号或 `'index'`，给自定义算子的是序号数组；
  - `merge_groups` 不改，不给 x 就是不带 x 列。
- **序号从 0 起**，和样品号、通道号一致。
- **标题**：模板里的 `{x}` 固定写 `index`，不随界面语言，如 `d(V)/d(index)`、`∫(V)d(index)`；起始点结果的单位是 `index`。
- **公式**：新增 `index(y)` 给出当前样品的行序号，写成 `derivative(y, index(y))`。不做省略 x 的写法，规则只有一条。
- **起始点保留 x**：用户问过「起始点只允许序号」，后端建议保留。x 等距时两者结果一一对应；x 不等距时按 x 插值才是物理上正确的，按序号会把不等距的点当成等距。L53 照「保留 x、加 `'index'`」做，要不要再限制由用户另定。
- **桌面后端**：
  - `OperationStep.x` 加 `'index'`；
  - `preview_onset` 收 `'index'`，「计算通道不能和 x 相同」只在 x 是通道时检查；
  - 共享类型 `OperationComputeValues.x` 由前端先改，界面由前端跟进。
- **不做**：绘图按序号画（曲线图的 x 通道），以后另开。

## 5. 记录索引与测试基线

[内核日志索引](kernel_log/README.md) 列出按日期追加的执行记录和历史归档。原计划第 7 节的内容在 [内核历史归档](kernel_log/kernel_log.md) 第 1 节。

**L11 审阅 II 内核快修**：

12 条（K1～K11、M1 两处小修）12-01 全部完成，测试 663 → 670。计划原文（含用户在 11.1、11.2、11.6、11.10 的决定）和逐条执行记录见 [内核历史归档](kernel_log/kernel_log.md) 第 1 节「步骤 11：审阅 II 内核快修」。

**L08 让脚本可复现**：

计划原文（改法、11-26 用户决定、各脚本的预期图数）和执行记录见 [内核历史归档](kernel_log/kernel_log.md) 第 1 节「步骤 8：让脚本可复现」。

### 测试基线

206 → 209 → 218 → 236 → 242 → 350 → 354 → 355 → 359 → 364 → 370 → 374 → 385 → 426 → 428 → 438 → 451 → 472 → 484 → 507 → 520 → 539
→ 547 → 550 → 549 → 564（1.0.0）→ 572 → 605 → 573（2026-11-23 精简）。
之后测试里加进了桌面程序，改记全量：663（2026-12-01 测试分目录后）→ 670（步骤 11 完成，其中内核 615）→ 682（步骤 12）→ 698（步骤 13）→ 701（第三方审阅 12-03 修复）→ 709（步骤 15）→ 714（步骤 16 ①②）→ 717（2026-12-04，统一编组工作台第 3 步；库、预处理与工具 633，`render` 8，桌面程序 76）→ 719（同日前端第 4 步清理）→ 727（2026-12-05，L44 完成，**plotlib 2.0.0**）。

### 历史小节索引

整理计划时搬走的小节在这里留旧锚点，旧链接跳到这里后可以再点进归档原文。原第 6 节「待办与遗留问题」的未完成条目都进了主表和第 4 节「详情」。

<a id="l41"></a>

- L41 单图编辑：12-06 完成，详情原文见 [2026-12-06 执行记录](kernel_log/2026-12-06.md#l41-详情原文12-06-归档)

<a id="l45"></a>

- L45 折线无标记和标记颜色：12-06 完成，详情原文见 [2026-12-07 执行记录](kernel_log/2026-12-07.md#l45-详情原文12-07-归档)

<a id="l44"></a>

- L44 绘图结果与 plotter 分离：12-05 完成，详情原文见 [2026-12-05 执行记录](kernel_log/2026-12-05.md#l44-详情原文12-05-归档)

<a id="l54"></a>

- L54 按 X 裁行：12-18 完成、12-18 用户验收，详情原文见 [2026-12-18 执行记录](kernel_log/2026-12-18.md#l54-details)

<a id="l58"></a>

- L58 等距处理统一：12-17 完成、12-18 用户验收，详情原文见 [2026-12-18 执行记录](kernel_log/2026-12-18.md#l58-details)

<a id="l59"></a>

- L59 点结果与源数据的关联：12-17 完成、12-18 用户验收，详情原文见 [2026-12-18 执行记录](kernel_log/2026-12-18.md#l59-details)

<a id="l60"></a>

- L60 计算输入的中间缺测提示：12-17 完成、12-18 用户验收，详情原文见 [2026-12-18 执行记录](kernel_log/2026-12-18.md#l60-details)

<a id="l57"></a>

- L57 起始点输出真实数据点：12-15 完成、12-18 用户验收，详情原文见 [2026-12-18 执行记录](kernel_log/2026-12-18.md#l57-details)

<a id="l61"></a>

- L61 重采样：12-18 完成、同日第三方复核和用户验收，详情原文见 [2026-12-18 执行记录](kernel_log/2026-12-18.md#l61-details)

<a id="l62"></a>

- L62 数据集处理层 P0～P3：12-20 完成、同日用户验收，详情原文见 [2026-12-20 执行记录](kernel_log/2026-12-20.md#l62-details)；第二期拆出为 [L63](#l63)

<a id="l63"></a>

- L63 数据集处理层第二期：12-20 完成、同日用户验收，详情原文见 [2026-12-20 执行记录](kernel_log/2026-12-20.md#l63-details)

<a id="l64"></a>

- L64 公式支持科学常数：12-22 完成、同日用户验收，详情原文见 [2026-12-22 执行记录](kernel_log/2026-12-22.md#l64-details)

<a id="l55"></a>

- L55 数据写出与输出表 `OutputTable`：12-23 完成、同日用户验收，详情原文见 [2026-12-23 执行记录](kernel_log/2026-12-23.md#l55-details)；D05 接线时后端要补的 3 处见[契约核对](../collab/threads/2026-12-23.md#d05-p0-backend-check)，关闭保护见[用户决定](../collab/threads/2026-12-23.md#d05-export-close-decision)

<a id="l56"></a>

- L56 统一保存：12-23 完成、同日用户验收，详情原文见 [2026-12-23 执行记录](kernel_log/2026-12-23.md#l56-details)

<a id="l66"></a>

- L66 分层公式、样品间与分组计算：12-25 完成、同日用户验收，详情原文见 [2026-12-25 执行记录](kernel_log/2026-12-25.md#l66-details)

<a id="l68"></a>

- L68 遍历、成员次序与相邻比较：12-25 完成、同日用户验收，详情原文见 [2026-12-25 执行记录](kernel_log/2026-12-25.md#l68-details)

<a id="l67"></a>

- L67 寻峰与拟合程序：12-25 完成、第三方验收，详情原文见 [2026-12-25 执行记录](kernel_log/2026-12-25.md#l67-details)。

<a id="6-待办与遗留问题"></a>
<a id="61-已排进路线的"></a>
<a id="62-记下待定的"></a>

- 原第 6 节、6.1、6.2：未完成的条目见 [主表](#1-主表) 和 [详情](#4-详情)

<a id="51-进度表更新于-2026-12-04"></a>
<a id="51-进度表更新于-2026-12-02"></a>

- [5.1 进度表](kernel_log/2026-12-04.md#51-进度表更新于-2026-12-04)

<a id="52-后端排期2026-12-01用户与前端已确认"></a>

- [5.2 后端排期（12-01 两端排期）](kernel_log/2026-12-04.md#52-后端排期2026-12-01用户与前端已确认)

<a id="52-后端排期2026-12-04-整理用户确认"></a>
<a id="52-后端排期2026-12-04-整理顺序待用户确认"></a>

- [5.2 后端排期（12-04 两端合表）](kernel_log/2026-12-04.md#52-后端排期2026-12-04-整理用户确认)

<a id="字体支持列表中文自动回退2026-11-30用户定"></a>

- [6.1 字体支持列表，中文自动回退（L15）](kernel_log/2026-12-04.md#字体支持列表中文自动回退2026-11-30用户定)

<a id="批量编组续编2026-12-02用户定-12-02-完成进度表步骤-13"></a>

- [6.1 批量编组续编（L13）](kernel_log/2026-12-04.md#批量编组续编2026-12-02用户定-12-02-完成进度表步骤-13)

<a id="样品名称自然排序与批量编组2026-12-02用户定进库-12-02-完成进度表步骤-12"></a>

- [6.1 样品名称自然排序与批量编组（L12）](kernel_log/2026-12-04.md#样品名称自然排序与批量编组2026-12-02用户定进库-12-02-完成进度表步骤-12)

<a id="库与桌面后端的语言支持2026-12-03用户定排在字体列表之后单独做"></a>

- [6.1 库与桌面后端的语言支持（L16）](kernel_log/2026-12-04.md#库与桌面后端的语言支持2026-12-03用户定排在字体列表之后单独做)

<a id="语言支持第-③-步桌面后端与预处理包2026-12-03-定后端排期-52-第-3-项"></a>

- [6.1 语言支持第 ③ 步（改由 GUI 计划 D29 登记）](kernel_log/2026-12-04.md#语言支持第-③-步桌面后端与预处理包2026-12-03-定后端排期-52-第-3-项)

<a id="统一的库异常基类2026-12-01审阅-ii-的-m2m10"></a>

- [6.2 统一的库异常基类（L34）](kernel_log/2026-12-04.md#统一的库异常基类2026-12-01审阅-ii-的-m2m10)

<a id="63-已处理留作索引"></a>

- [6.3 已处理](kernel_log/2026-12-04.md#63-已处理留作索引)

<a id="统一的库异常基类-2026-12-03步骤-16-落地主体"></a>

- [6.3 统一的库异常基类（✅，L34）](kernel_log/2026-12-04.md#统一的库异常基类-2026-12-03步骤-16-落地主体)

<a id="logit--symlog-次刻度的私有接口-2026-11-26用户定放宽已删"></a>

- [6.3 logit / symlog 次刻度的私有接口（L27）](kernel_log/2026-12-04.md#logit--symlog-次刻度的私有接口-2026-11-26用户定放宽已删)

<a id="多线版式matplotlib的-y-轴标题可能被左边裁掉-2026-11-26"></a>

- [6.3 多线版式的 Y 轴标题被左边裁掉（L32）](kernel_log/2026-12-04.md#多线版式matplotlib的-y-轴标题可能被左边裁掉-2026-11-26)

<a id="柱状图散点图的格式化从-draw-独立出去2026-11-20-记录"></a>

- [6.3 柱状图、散点图的格式化从 draw 独立出去（L23）](kernel_log/2026-12-04.md#柱状图散点图的格式化从-draw-独立出去2026-11-20-记录)
