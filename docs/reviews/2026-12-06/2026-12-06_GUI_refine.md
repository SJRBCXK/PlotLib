# PlotLib GUI 交互与视觉精修任务书（2026-12-06 · 定稿版）

> **日期**：2026-12-06
> **审阅方**：第三方视觉与交互审查（基于用户 D04 实机验收多轮截图与反馈，逐项核查源码并经用户全部拍板定稿）
> **状态**：**已定稿，可直接排期开工**（涵盖 `U1`～`U12` 共 12 项精修）
> **视觉基线**：严格延续 **Minimalist Flat + Corporate Clean** 规范（0 px 直角、无阴影、无渐变、8 px 间距网格、高分矢量清晰度）
> **协作边界**：文件归属、接口修改顺序与交付文档严格遵循 [`CLAUDE.md`](../../../CLAUDE.md#7-前后端之间) 第 7～9 节；前后端正式回复请归档至本目录 `2026-12-06_GUI_refine_claude_reply.md` 与 `2026-12-06_GUI_refine_gpt_reply.md`。

---

## 一、精修总览与代码架构映射

| 编号 | 归属 | 涉及代码架构层 | 精修目标（已定稿） |
| --- | --- | --- | --- |
| **U1** | 前端为主 · 后端核对 | `panels/figure_window.py` | 全部图窗统一移除工具条「编辑单图 / 选择要编辑的页」按钮；解耦 `request_edit()`，Plotly 平时隐藏顶部工具条 |
| **U2** | 后端 | `figure_windows.py` | Matplotlib 图窗左键双击全画布与 `AspectHost` 留白区均可触发单图编辑；平移/缩放模式激活时防误触 |
| **U3** | 前端 + 后端 | `panels/catalog.py`、`figure_windows.py`、`wiring.py` | 图形目录批次行右键补齐「打开整批」「隐藏整批」「关闭整批窗口」，单图行补「关闭窗口」；后端批量窗口操作一次通知 |
| **U4** | 前端 + 后端 | `panels/catalog.py`、`session.py`、`wiring.py` | `DataSetList` / `GroupList` / `ResultTree` 三端目录统一 `ExtendedSelection`（`Shift`/`Ctrl` 多选、右键保选、刷新保多选）及多选右键菜单与原子批量操作 |
| **U5** | 前端为主 · 后端配合 | `panels/figure_window.py`、`panels/catalog.py`、`figure_windows.py`、`wiring.py` | 批号重构为 **`B1` 0 px 直角等宽微徽标 + 独立正文**（图窗 `[B1]  9th`；目录三段绘制），消除 `#1 9th` 视觉粘连 |
| **U6** | 前端 | `panels/figure_edit.py`、`panels/figure_edit_fields.py`、`panels/plot_style_dialog.py` | 外观「主刻度」「次刻度」拆为左侧并列导航两项；参照分组预览收紧单图编辑窗至 `620×520`（最小 `560×460`），限宽并拉齐 `宽 × 高 (in)` 左对齐 |
| **U7** | 前端 | `panels/reorder.py` | 分组预览表格「成员」列自绘 0 px 直角等宽编号微徽标 + 每行一条纵向排布（1～3 成员完整展开、超 3 项折成 `+ 其余 N 个样品`），顺手本地化「线型」列 |
| **U8** | 前端 | `i18n/messages/*.json`、`theme/plotlib.qss`、`panels/figure_edit*.py`、`panels/plot_style_dialog.py` | 中文文案统一（`保持组设置 / 组设置 / 缩放因子 / 中文字体 / 页面 / 拖动：开启/关闭`）；`_scroll` 补 `WA_StyledBackground`；强化禁用框底纹；拉齐轴页首行边距；成员「起止行」补 `起始行 / 至 / 结束行` |
| **U9** | 后端核心 + 前端 | `plotlib/`（核心）、`forms.py`、`view_types.py`、`panels/figure_edit.py`、`panels/plot_style_dialog.py` | `LineStyle` 扩展 `marker='none'`（仅折线支持，散点禁止）与独立 `marker_color`；前端折线增加「无」标记（联动置灰「标记大小」与「标记颜色」）及「标记颜色」选择器 |
| **U10** | 前端 | `panels/reorder.py` | 编组工作台与重排样品列表（`_SampleOrder`）补齐右键保选菜单（`勾选所选 / 取消勾选所选 / 仅勾选所选 / 查看所选数值…`）及多选 `Space` 键批量切换 |
| **U11** | 前端为主 · 后端配合 | `panels/figure_window.py`、`main_window.py`、`figure_windows.py` | 全部图窗（Matplotlib 与 Plotly）支持 `Ctrl++`/`Ctrl+=`、`Ctrl+-`、`Ctrl+0` 及 **`Ctrl + 鼠标滚轮`** 高清等比缩放与还原（含 `QWebEngineView` 拦截、`mdi_area` 按需滚动条与安全缩放上限） |
| **U12** | 前端为主 · 后端配合 | `panels/figure_window.py`、`panels/figure_edit.py`、`figure_windows.py`、`wiring.py` | 全部图窗补齐原生右键菜单（`编辑单图…` + 1 层 `定位编辑 ▸` 大类直达 + 缩放三项 + `导出此图…` + `隐藏/关闭窗口`），替代 Plotly 默认 Chromium 英文右键，Matplotlib 交互工具态防误触 |

---

## 二、按代码组织架构的任务拆分与执行顺序

遵循 `CLAUDE.md` 的文件维护权（`view_types.py` 由前端维护、后端提议；`src/plotlib/` 与 `src/plotlib_gui/{session,forms,figure_windows,wiring}.py` 由后端维护；`panels/`、`theme/`、`i18n/`、`gui_preview/` 由前端维护），本轮按「**第 0 步定契约 → 第 1 步前后端并行实现 → 第 2 步联调与验收**」推进，最大程度减少互等阻塞。

### 第 0 步 · 跨端契约先行（发往来帖确认后，前端先落 `view_types.py` 与 `docs/gui/gui_components.md`）

| 契约编号 | 对应条目 | 跨端接口约定 | 落点文件 |
| --- | --- | --- | --- |
| **C1** | **U9** | `LineValues`（`LineEditValues` 继承）新增可选字段 `marker_color`（类型 `ColorValue \| None`）；折线 `marker` 接受 `"none"`（散点仍不接受 `"none"`） | `view_types.py`（前端）、`forms.py`（后端） |
| **C2** | **U3 + U4** | 三端目录批量信号命名与载荷：`DataSetList` 新增 `delete_many_requested(list)`；`GroupList` 新增 `values_many_requested(list)`、`delete_many_requested(list)`；`ResultTree` 新增 `open_many_requested(list)`、`hide_many_requested(list)`、`close_many_requested(list)`、`delete_batches_requested(list)`、`export_many_requested(object)`（旧单目标信号可按需保留过渡或一步切齐，在往来帖定清） | `panels/catalog.py`（前端）、`wiring.py`（后端）、`docs/gui/gui_components.md` |
| **C3** | **U1 + U5 + U11 + U12** | `FigureWindow` 保留 `set_editing_enabled(enabled, *, choose_page=False)` 兼容签名（内部只维护状态位 `_editing_enabled`，不再显示工具条按钮）；新增 `set_batch_tag(tag: str)`（`setWindowTitle` 同步保留可读纯文本 `[B1] 9th`）；新增 `remember_default_size()`、`zoom_by(factor)`、`reset_size()`；新增 `set_edit_sections(sections)`（供右键 1 层 `定位编辑 ▸`）及图窗右键信号 `edit_section_requested(object, str)`、`export_requested(object)`、`hide_requested(object)`；`FigureEditDialog` 新增 `select_section(section: str)` | `panels/figure_window.py`、`panels/figure_edit.py`、`main_window.py`（前端）、`figure_windows.py` / `wiring.py`（后端） |

### 第 1 步 · 后端任务包（按代码模块划分）

| 工作包 | 负责文件 | 包含条目 | 核心职责 | 依赖关系 |
| --- | --- | --- | --- | --- |
| **B1 · 内核样式扩展** | `src/plotlib/plot_spec.py`、`style.py`、`plan.py`、`formatters.py`、`backends/matplotlib_backend.py`、`backends/plotly_backend.py`、`tests/kernel/` | **U9** | `LineStyle` 新增 `marker_color` 与支持 `marker='none'`（双后端 + 格式化器）；`ScatterStyle` 禁止 `'none'`；补文档字符串初稿并在交付帖说明公开 API 变化 | **零前置依赖，可立即开工** |
| **B2 · 图窗宿主与批量控制** | `src/plotlib_gui/figure_windows.py`、`tests/gui/test_gui_figure_windows.py` | **U2、U3、U5、U11、U12** | Matplotlib 全画布与 `AspectHost` 留白区双击 + 工具条模式防误触；`FigureWindows` 提供 `show_many` / `hide_many` / `close_many` 单次通知；建窗定尺寸后透传 `batch_tag`、纯图名并调用 `remember_default_size()`；透传 `set_edit_sections` 并转发图窗右键信号（`edit_section_requested` / `export_requested` / `hide_requested`），在 Matplotlib 平移/缩放工具激活时抑制图窗右键 | U2/U3 可立即开工；U5/U11/U12 依赖 C3 |
| **B3 · 会话与表单适配** | `src/plotlib_gui/session.py`、`forms.py`、`tests/gui/test_gui_session.py`、`test_gui_forms.py` | **U4、U9** | 新增原子批量删除 `Session.delete_datasets(dataset_ids)` 与 `Session.delete_groups(dataset_id, names)`；`forms.py` 放行 `LineStyle.marker_color` 与 `marker='none'` | U4 可立即开工；U9 依赖 B1 + C1 |
| **B4 · 接线层联动** | `src/plotlib_gui/wiring.py`、`tests/gui/test_gui_wiring.py` | **U3、U4、U5、U12** | 接通三端目录多选与整批窗口信号（含 `WINDOW_LIMIT=20` 截断提示、多组数据值合并预览、合并状态栏反馈）；传入批次号与纯图名；接通图窗右键的 `定位编辑`（调用 `dialog.select_section`）、`导出此图` 与 `隐藏窗口` | 依赖 B2 + B3 + C2 + C3 |

### 第 1 步 · 前端任务包（按代码模块划分）

| 工作包 | 负责文件 | 包含条目 | 核心职责 | 依赖关系 |
| --- | --- | --- | --- | --- |
| **F1 · 类型、主题与多语言** | `src/plotlib_gui/view_types.py`、`theme/plotlib.qss`、`i18n/messages/{zh-CN,en}.json` | **U3～U5、U8～U12** | 落实 C1；补 `figureBatchBadge` 样式与增强 `:disabled` 输入框底纹；完成 U8 全部中文文案统一（英文保留 `batch`/`group` 区分）及本轮新增菜单/控件/视图缩放/图窗右键文案键 | **第 0 步后立刻先落** |
| **F2 · 图窗外框与主窗视图** | `src/plotlib_gui/panels/figure_window.py`、`main_window.py`、`gui_preview/` | **U1、U5、U11、U12** | 移除工具条「编辑单图」按钮、解耦 `request_edit()`、Plotly 默认隐藏工具条；`_FigureTitleBar` 新增 `B1` 直角等宽微徽标与 `set_batch_tag()`；`FigureWindow` 实现 `zoom_by`/`reset_size`、递归子控件 `Ctrl + 滚轮` 与原生右键菜单（含 1 层 `定位编辑 ▸` 并接管 Plotly 默认右键）；`MainWindow` 视图菜单挂 `Ctrl+=`/`Ctrl+-`/`Ctrl+0` 并为 `mdi_area` 开启按需滚动条 | 依赖 F1 + C3 |
| **F3 · 三端目录面板** | `src/plotlib_gui/panels/catalog.py` | **U3、U4、U5** | `DataSetList` / `GroupList` / `ResultTree` 统一 `ExtendedSelection` + 右键保选 + 刷新保多选 + 全套多选菜单/合并确认框/`GroupList` 多选摘要；`ResultTree` 批次行三段自绘（`[B1]` 微徽标 + 文件名 + 副标签） | 依赖 F1 + C2 |
| **F4 · 单图编辑与样式弹窗** | `src/plotlib_gui/panels/figure_edit.py`、`panels/figure_edit_fields.py`、`panels/plot_style_dialog.py` | **U6、U8、U9、U12** | 主次刻度拆为左侧并列导航 6 项；窗口收紧至 `620×520`（最小 `560×460`）与控件限宽；`宽 × 高 (in)` 左对齐；`_scroll` 补 `WA_StyledBackground`；`FigureAxisEditor` 统一边距；`MemberEditor` 补 `起始行 / 至 / 结束行`；图例拖动改 `默认 / 开启 / 关闭`；折线增 `无` 标记（联动置灰大小与颜色）及 `标记颜色` 选择器；新增 `FigureEditDialog.select_section(section)` 供图窗右键直达大类页签 | **U6/U8/U12(弹窗侧) 零后端依赖可立即开工**；U9 联动字段依赖 F1（C1） |
| **F5 · 编组工作台与重排弹窗** | `src/plotlib_gui/panels/reorder.py` | **U7、U10** | 分组预览「成员」列自绘 `_GroupMembersDelegate`（0 px 直角编号微徽标 + 1～3 条完整展开、超 3 条折成 `+ 其余 N 个样品`，顺手本地化「线型」）；`_SampleOrder` 补右键保选批量勾选菜单与多选 `Space` 切换 | **零后端依赖，可立即开工** |

---

## 三、分模块详细规格（`U1`～`U12` 完整落点）

### 模块一 · 内核样式与 GUI 适配层（`src/plotlib/`、`forms.py`、`view_types.py`）

#### [U9] 折线「无标记」选项与独立「标记颜色」支持（后端核心 + 适配）

1. **背景说明**：
   - 此前未开放「标记颜色」和「无标记」，根因均在内核层：[`LineStyle`](../../../src/plotlib/plot_spec.py#L71-L108) 原先仅含 `width / color / linestyle / marker / marker_size` 且 [`translate_line_style`](../../../src/plotlib/style.py#L333-L387) 将点与线同色绑定；[`MARKERS`](../../../src/plotlib/style.py#L52-L60) 仅含 7 种形状，`None` 表示「沿用上级」，缺乏显式清除标记的 `'none'` 值。
2. **折线 `marker='none'`（显式无标记）**：
   - 允许 `LineStyle.marker` 取 `'none'`（可提供 `check_marker(..., allow_none=True)` 或 `LINE_MARKERS` 常量）；**`ScatterStyle` 仍严格禁止 `'none'`**，避免无点散点；[`plan.py`](../../../src/plotlib/plan.py#L440-L442) 的 `_scatter_style` 过滤或不透传 `'none'` 给散点。
   - **Matplotlib**：`translate_line_style` 将 `marker='none'` 翻译为 `'marker': 'none'`，显式压过 `rcParams['lines.marker']`，保证批次全局带标记时单条折线仍可清除标记。
   - **Plotly**：`style.marker == 'none'` 时 `translate_line_style` 不输出 `marker_symbol`，[`plotly_backend.py`](../../../src/plotlib/backends/plotly_backend.py#L510-L514) 折线 `mode` 回到 `'lines'`；[`make_lines_formatter`](../../../src/plotlib/formatters.py#L283-L284) 收到 `style.marker == 'none'` 时将 `trace.mode` 移除 `markers`（回到 `'lines'`）。
3. **折线独立字段 `marker_color`**：
   - `LineStyle` 新增 `marker_color: str | tuple | None = None`（`None` 保持与线同色，完全兼容旧脚本与旧工程）；`check_line_style` 复用 `check_color` 校验。
   - **Matplotlib**：`translate_line_style` 将 `marker_color` 同步翻译为 `'markerfacecolor': mc, 'markeredgecolor': mc`（同步设置填充与边色，使实心形状 `circle`/`square` 和纯线形状 `cross`/`x` 全部生效）；`Appearance.lines.marker_color` 在后端应用时同样生效（未设时不覆写默认跟随线色）。
   - **Plotly**：`translate_line_style` 优先采用 `style.marker_color`（未设时回退到 `style.color`）；[`plotly_backend.py`](../../../src/plotlib/backends/plotly_backend.py#L514) 构造 `go.Scatter` 时将 `marker_color` 合并进 `marker=dict(color=...)`（避免同时传 `marker=dict(...)` 与扁平 `marker_color=...` 触发 Plotly 重复键错误）；`make_lines_formatter` 同步支持更新 `marker_color`。
4. **GUI 类型与表单适配**：
   - 前端 [`view_types.py`](../../../src/plotlib_gui/view_types.py#L145-L152)：`LineValues` 新增 `marker_color: ColorValue | None`。
   - 后端 [`forms.py`](../../../src/plotlib_gui/forms.py#L49)：`_EXCLUDED[LineStyle]` 保持仅排除 `'color'`（批次外观线色仍走样品配色），放行 `marker_color` 与 `marker='none'` 参与表单转换与回填。

---

### 模块二 · 图窗外框、双击编辑与批号徽标（`panels/figure_window.py`、`figure_windows.py`）

#### [U1] 全部图窗统一移除工具条「编辑单图」按钮（前端）

1. **已定方案**：全部图窗（Matplotlib 与 Plotly）统一移除工具条右侧的「编辑单图 / 选择要编辑的页」按钮。Matplotlib 通过「全图双击（U2）+ 目录右键」进入单图编辑，Plotly 通过「目录右键」进入。
2. **解耦双击守卫（防坑点）**：[`FigureWindow.request_edit()`](../../../src/plotlib_gui/panels/figure_window.py#L296-L299) 原本检查 `not self._edit.isHidden()`；移除 `self._edit` 后**必须**改为检查独立状态位 `self._editing_enabled: bool`，保留 `set_editing_enabled(enabled, *, choose_page=False)` 兼容签名。
3. **工具条显隐**：`_update_toolbar_visibility()` 改为仅检查 `self._toolbar is not None or not self._stale_pages.isHidden()`——Plotly 图窗平时完全隐藏顶部工具条（多出 36 px 纵向绘图面积），仅在累积画面过时时显示过时条与「打开独立页」按钮。

#### [U2] Matplotlib 双击编辑区域覆盖全图（后端）

1. [`figure_windows.py`](../../../src/plotlib_gui/figure_windows.py#L51-L54) 将 `_double_click_axes` 改为全画布判定（如 `_double_click_canvas(event, canvas, window)`）：
   - 触发条件：`getattr(event, 'dblclick', False) and getattr(event, 'button', None) == 1`（仅左键双击，不再限制 `inaxes is not None`）；
   - **工具条模式防误触**：当 `canvas.toolbar` 存在且 `getattr(canvas.toolbar, 'mode', '')` 非空（平移/缩放工具激活）时不触发编辑。
2. **`AspectHost` 留白区全覆盖**：重写 `AspectHost.mouseDoubleClickEvent(self, event)`，当左键双击落在画布之外的居中留白区（且工具条未处于平移/缩放态）时同样调用 `window.request_edit()`。标题栏双击维持最大化/还原不变。

#### [U5] 批号视觉区分度重构：方案 A `B1` 0 px 直角等宽微徽标（前端为主 · 后端配合）

1. **已定样式**：采用 **`B1` / `B2`** 直角等宽微徽标与正文彻底分离，彻底解决 `#1 9th` / `#1 1st` 粘连成 `#19th` / `#11st` 的问题。
2. **图窗标题栏**（[`panels/figure_window.py`](../../../src/plotlib_gui/panels/figure_window.py#L129-L172) + [`theme/plotlib.qss`](../../../src/plotlib_gui/theme/plotlib.qss)）：
   - `_FigureTitleBar` 左侧新增直角微徽标 `QLabel`（`objectName="figureBatchBadge"`，固定高 `20px`、左右内边距 `6px`、`11px` 等宽 `600` 字重、0 px 直角，右侧间隔 `8px` 再接 `_title`）：
     - **活跃图窗**：背景 `#DBEAFE`、1 px 边框 `#93C5FD`、文字 `#1E3A8A`；
     - **非活跃图窗**：背景 `#E2E8F0`、1 px 边框 `#CBD5E1`、文字 `#475569`。
   - `FigureWindow` 新增 `set_batch_tag(tag: str)`（无 tag 时隐藏徽标，兼容独立预览）；`windowTitle()` 保持可读纯文本（如 `[B1] 9th`），兼容辅助功能、工具提示与既有测试。
   - **后端配合**（`figure_windows.py` / `wiring.py`）：创建/刷新图窗标题时传入批次标签（`f"B{batch_id}"`）与纯图名，不再把 `#1` 硬拼进图名正文。
3. **图形目录批次行**（[`panels/catalog.py`](../../../src/plotlib_gui/panels/catalog.py)）：
   - 在 `ResultTree` 顶层批次行上通过轻量 `QStyledItemDelegate` 分三段绘制：
     - **左侧**：`[B1]` 直角微徽标（常态 `#EFF6FF` 底 / `#BFDBFE` 边 / `#1E40AF` 字；选中高亮行反白为半透白底 + 白边白字）；
     - **中间**：数据集名（`#0F172A` / `600` 字重，宽度不足时仅省略中间文件名）；
     - **右侧**：张数/后端弱化副标签（如 `9 张` / `Plotly`，`#64748B` / `12px`，右对齐或紧随弱化，永不被长文件名挤掉）。

#### [U11] 图窗支持 `Ctrl+` / `Ctrl-` / `Ctrl+0` 及 `Ctrl + 鼠标滚轮` 高清缩放（前端为主 · 后端配合）

1. **核心原理（双后端天然高清统一）**：
   - Matplotlib 的 `ScaledCanvas + AspectHost` 会随 `FigureWindow` 尺寸动态重算逻辑 DPI，Plotly 的 `build_fit_html` 也随子窗口尺寸自适应重排；因此**直接等比缩放 `FigureWindow` 尺寸**即可让两类图窗获得完全一致的高清缩放体验，零内核与 HTML 改动。
2. **`FigureWindow` 缩放接口与边界**（[`panels/figure_window.py`](../../../src/plotlib_gui/panels/figure_window.py)）：
   - 新增 `remember_default_size()`（记录图窗初始打开尺寸，供 `Ctrl+0` 还原）、`zoom_by(factor: float)`、`reset_size()`；
   - **缩放步进与中心锚定**：键盘单步倍率 **`1.15`**（缩小为 `1 / 1.15`）；围绕图窗当前中心点缩放，同时将左上角钳制在 `>= (0, 0)` 防止标题栏跑出绘图区顶部/左侧不可拖回；
   - **最大化态衔接**：若图窗处于最大化态时触发缩小（`factor < 1`）或还原，先退出最大化（`showNormal()`）再应用目标尺寸；最小化态不响应缩放；
   - **安全上下限**：
     - 下限：不小于可读最小尺寸（如 `260×200` 且不低于 `minimumSizeHint()`）；
     - 上限：允许放大超过绘图区视口以细看局部，但**必须设安全封顶**（如不超过初始尺寸的 `3.0×` 且单边逻辑像素不超过 `2400px`），防止高分屏下 Matplotlib 离屏画布分配过大像素缓冲引起卡顿或内存暴涨。
3. **键盘快捷键（解决 `QWebEngineView` 吞键问题）**（[`main_window.py`](../../../src/plotlib_gui/main_window.py#L125-L133)）：
   - 在 `MainWindow` 的 **`视图` 菜单** 新增三个动作：`放大图窗`（`Ctrl+=`）、`缩小图窗`（`Ctrl+-`）、`还原图窗大小`（`Ctrl+0`），当存在未最小化的活跃 `FigureWindow` 时启用；
   - 为三个动作设置 `Qt.ShortcutContext.WindowShortcut`，并兼容主键盘 `Ctrl+=` / `Ctrl++`、小键盘 `Ctrl+Num++` / `Ctrl+Num+-` 与 `Ctrl+0` / `Ctrl+Num+0`，确保焦点在 Plotly 的 `QWebEngineView` 内时仍由主窗优先截获、不被 Chromium 吃掉（打开模态弹窗如单图编辑窗时不受干扰）；
   - 为 `self.mdi_area` 开启按需滚动条：`setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)` 与 `setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)`，放大超过视口时可自由滚动查看。
4. **`Ctrl + 鼠标滚轮` 统一拦截（兼顾 Matplotlib 与 Plotly `QWebEngineView`）**（[`panels/figure_window.py`](../../../src/plotlib_gui/panels/figure_window.py)）：
   - 在 `FigureWindow` 内安装轻量的 `_CtrlWheelZoomFilter`，挂在 `self._canvas_host` 以及 `set_content(widget)` 装入的 `widget` 与其全部子 `QWidget` 上，同时监听 `QEvent.Type.ChildAdded` 自动挂到后创建的子控件——**专门解决 Qt6 `QWebEngineView` 将滚轮事件直接送往内部 `focusProxy()`（`RenderWidgetHostViewQtDelegateWidget`）的问题**；
   - 仅当 `event.type() == QEvent.Type.Wheel` 且按下 `ControlModifier` 时截获：按滚轮增量 `delta = event.angleDelta().y()` 计算倍率（如 `1.15 ** (delta / 120)`，单次事件钳制在 `[0.75, 1.35]` 兼容高精度触控板），调用 `window.zoom_by(factor)` 并 `return True`（阻止事件传给 Chromium 误改网页 `zoomFactor` 或滚动 `QMdiArea`）；
   - 未按 `Ctrl` 时一律 `return False`，不干扰正常交互。
5. **后端配合**（[`figure_windows.py`](../../../src/plotlib_gui/figure_windows.py#L249-L256)）：
   - `_create` 完成子窗口初始大小调整（Matplotlib `sizeHint` / Plotly `figure_size`）并 `show()` 后，调用 `window.remember_default_size()` 记录基准尺寸。

#### [U12] 图窗精简右键菜单与 1 层「定位编辑」大类直达（前端为主 · 后端配合）

1. **已定方案（档位 A）**：为所有图窗（Matplotlib 与 Plotly）提供统一、克制的原生右键菜单，**不平铺三级子页**，只在「定位编辑」二级菜单提供 1 层大类直达；同时彻底接管 Plotly `QWebEngineView` 默认的 Chromium 英文右键菜单，为去掉工具条按钮后的 Plotly 补回顺手的窗内入口。
2. **菜单结构与顺序**（[`panels/figure_window.py`](../../../src/plotlib_gui/panels/figure_window.py)）：
   1. **`编辑单图…`**（`choose_page=True` 时显示 `选择要编辑的页…`；未启用编辑时隐藏）
   2. **`定位编辑 ▸`**（仅当 `enabled=True`、`choose_page=False` 且 `sections` 非空时显示，仅 1 层大类）：
      - 曲线图：`页面`（`"page"`）、`坐标轴`（`"axes"`）、`外观`（`"appearance"`）、`成员`（`"members"`）、`曲线`（`"curves"`）
      - 柱状图：`页面`（`"page"`）、`坐标轴`（`"axes"`）、`外观`（`"appearance"`）、`系列`（`"bars"`）
   3. 分隔线
   4. **`放大`（`Ctrl+=`）**、**`缩小`（`Ctrl+-`）**、**`还原大小`（`Ctrl+0`）**（直接调用 `zoom_by` / `reset_size`）
   5. 分隔线
   6. **`导出此图…`**（发出 `export_requested(window_id)`）
   7. **`隐藏窗口`**（发出 `hide_requested(window_id)`）、**`关闭窗口`**（调用 `self.close()`）
3. **事件拦截与防冲突边界**：
   - **Matplotlib 工具态防冲突**：当 Matplotlib 工具条处于平移/缩放激活态（`getattr(toolbar, 'mode', '')` 非空，此时右键拖动是 Matplotlib 原生缩放手势）时，**必须放行、不弹右键菜单**（可在 `FigureWindow` 接受可选回调如 `set_context_menu_guard(callable)` 或检查 `self._toolbar` 的 `mode` 属性）。
   - **Plotly 接管默认右键**：在 U11 同一套递归子控件事件过滤器中（及 `QWebEngineView.setContextMenuPolicy(CustomContextMenu)`）拦截 `QEvent.Type.ContextMenu`，阻止 Chromium 弹出自带英文菜单，改为在鼠标位置弹出上述原生 `QMenu`（弹出前激活该子窗口）。
4. **弹窗定位与接线配合**：
   - **前端 [`panels/figure_edit.py`](../../../src/plotlib_gui/panels/figure_edit.py)**：新增 `FigureEditDialog.select_section(section: str)`——`"page"` 切到 `图形 → 页面`，`"axes"` 切到 `图形` 下首个坐标轴页（曲线图为 `X 轴`，柱状图为 `左 Y 轴`），`"appearance"` 切到 `图形 → 外观`，`"members"` / `"curves"` / `"bars"` 分别切到对应一级页签（不存在时静默忽略）。
   - **后端 [`figure_windows.py`](../../../src/plotlib_gui/figure_windows.py) & [`wiring.py`](../../../src/plotlib_gui/wiring.py)**：`FigureWindows._fill` 按图种类传入 `edit_sections`（多页翻页传空）并转发 `edit_section_requested(key, section)`、`export_requested(key)`、`hide_requested(key)`；`wiring.py` 收到 `edit_section_requested` 打开或置顶 `FigureEditDialog` 后调用 `dialog.select_section(section)`，收到 `hide_requested` / `export_requested` 复用现有隐藏与导出逻辑。

---

### 模块三 · 三端目录与工作台列表交互（`panels/catalog.py`、`panels/reorder.py`、`session.py`、`figure_windows.py`、`wiring.py`）

#### [U3] 图形目录补齐「整批打开 / 整批隐藏 / 整批关闭窗口」与后端单次刷新（前端 + 后端）

1. **单批次行右键菜单顺序**（[`panels/catalog.py`](../../../src/plotlib_gui/panels/catalog.py)）：
   1. `打开整批`（该批至少有 1 张图非 `visible` 时启用；按目录顺序打开，受 `WINDOW_LIMIT=20` 限制，超出上限时只开前 20 张并在状态栏提示）
   2. `隐藏整批`（该批至少有 1 张 `visible` 窗口时启用）
   3. `关闭整批窗口`（该批至少有 1 张 `visible` 或 `hidden` 窗口时启用；仅关窗口，不删批次）
   4. 分隔线 → `编辑组设置`（见 U8 改名）、`导出整批…`
   5. 分隔线 → `删除批次`
2. **单图形行右键菜单补充**：在 `隐藏窗口` 下方补 **`关闭窗口`**（状态为 `visible` 或 `hidden` 时启用），与整批/多选动词一致。
3. **后端批量原子刷新**（[`figure_windows.py`](../../../src/plotlib_gui/figure_windows.py)）：在 `FigureWindows` 提供 `show_many(...)`、`hide_many(keys)`、`close_many(keys)`，内部执行完全部窗口动作后**仅发一次 `changed.emit()`**，避免目录树连续重绘闪烁。

#### [U4] 数据集 / 组 / 图形三端目录统一 `Shift` / `Ctrl` 多选与右键菜单（前端 + 后端）

1. **三端目录通用交互铁律**（`DataSetList._tree`、`GroupList._list`、`ResultTree._tree`）：
   - 统一启用 `QAbstractItemView.SelectionMode.ExtendedSelection`（单击单选、`Shift` 连续多选/扩缩、`Ctrl` 间隔增选/取消、点击空白清空选区）；
   - **右键保选**：右键落点 `item` 若已在当前选中集合内，保持多选集合不变；若不在当前选区内，才清空旧选区并单选 `item`；
   - **刷新保多选**：`set_datasets` / `set_groups` / `set_results` 重建节点时保存并恢复所有仍存在的选中键集合，同时保留当前焦点项。
2. **图形目录（`ResultTree`）多选菜单规则**：

   | 当前选中构成 | 右键菜单内容 |
   | --- | --- |
   | **单个图形行** | `打开/恢复`、`编辑单图`（或 `选择要编辑的页`）、`隐藏窗口`（可见时）、`关闭窗口`（可见或隐藏时）、`导出此图…` |
   | **单个批次行** | 见 U3（`打开整批`、`隐藏整批`、`关闭整批窗口` \| `编辑组设置`、`导出整批…` \| `删除批次`） |
   | **多个图形行**（允许跨批次） | `打开所选 (N)`、`隐藏所选 (N)`（有可见窗时启用）、`关闭所选窗口 (N)`（有可见/隐藏窗时启用）、`导出所选 (N)…`（按现有导出占位口径发出批量信号）；隐藏单目标「编辑单图」 |
   | **多个批次行**（如同时选中 B1、B2） | `打开所选批次 (N)`、`隐藏所选批次 (N)`、`关闭所选批次窗口 (N)`、`导出所选批次 (N)…` \| `删除所选批次 (N)`（**合并弹一次确认框**，确认后逐批关闭窗口并删除） |
   | **混合选中**（批次行 + 图形行） | 将所选批次展开为下属全部图形，与单选图形按目录顺序去重合并，提供 `打开所选 (N)`、`隐藏所选 (N)`、`关闭所选窗口 (N)`；隐藏「删除批次」「编辑」以防误操作 |

   - 快捷键：`Enter` 打开所选图形；`Delete` 仅在选中批次行时触发单/多批删除确认（仅选图形行时不误删批次）。
3. **组目录（`GroupList`）多选规则**：
   - 单选保持不变；多选 ≥ 2 个分组时：
     - 右键菜单：`查看所选数据值 (N)`（`wiring.py` 将各组 `sample_ids` 按组序去重合并，打开 `DataPreview` 一次预选） \| `删除所选分组 (N)`（**一次确认框**列出数量与组名，调用后端 **`Session.delete_groups(dataset_id, names)`** 一次性删除并只发一次 `('groups', dataset_id)` 通知）；
     - 底部摘要卡片（`_summary`）：切换为紧凑多选摘要（标题「已选 N 个分组」、去重总样品数、按顺序列出合并样品、隐藏样式小样区）；
     - `Delete` 键触发多选一次性删除确认。
4. **数据集目录（`DataSetList`）多选规则**：
   - **活动数据集语义（`current_id()`）**：多选时若 `currentItem()` 仍在选中集合内，返回该焦点项的 `dataset_id`（否则回退首个选中项，无选中返回 `None`），防止多选时右侧/下方「样品与通道」「组」面板频繁跳动；
   - 单选保持不变；多选 ≥ 2 个数据集时右键菜单隐藏单目标项，提供 **`删除所选数据集 (N)`**（合并一次确认框，支持 `Delete` 键；`Enter` 保持对当前焦点项触发数据预览）；
   - **后端原子批量删除（`Session.delete_datasets(dataset_ids)`）**：遵守「先全量预检 → 再提交 → 再通知」——去重并校验全部目标存在且**无任一数据集被现有批次引用**；只要有任意一个被占用，整批拒绝（绝不删一半）并报错标明冲突数据集与对应批次；全部通过后一次性移除并只发一次通知。

#### [U7] 分组预览表格「成员」列编号微徽标与多行完整预览（前端 `panels/reorder.py`）

1. **自绘 Delegate（`_GroupMembersDelegate`）**：
   - `成员` 列单元格保留纯文本（兼容辅助功能、排序与测试），另用自定义 `UserRole` 存入有序 `list[tuple[int, str]]`（`[(样品号, 样品名), ...]`）；
   - 每个成员独立占一行（每条高 `22px`，上下内边距各 `4px`）：
     - **左侧编号微徽标**：0 px 直角等宽标签（最小宽 `24px`、高 `18px`，11 px 等宽 `600` 字重；常态浅蓝底 `#EFF6FF` + 1 px 边 `#BFDBFE` + 深企业蓝字 `#1E40AF`；选中行反白为半透白底 + 白边白字），与 U5 批号徽标语言一致；
     - **右侧样品名**：间隔 `6px`，正文墨水色 `#0F172A`（选中行反白），单条超长时仅在本行末尾省略，绝不遮挡其他成员。
2. **自适应行高与封顶**：
   - **1～3 个成员**：逐条完整展开（1 条 `32px`、2 条 `52px`、3 条 `74px`），最常见的 2～3 样品分组一眼看全无需悬停；
   - **超过 3 个成员**：前 2 行正常逐条绘制，第 3 行绘制弱化副色汇总标签（`+ 其余 N 个样品` / `+ N more`，高 `74px` 封顶），悬停 tooltip 仍展示完整逐行清单（`[0]  样品名`）。
3. **顺带细节**：`组名` 与 `样品数` 列文字垂直居中（`AlignVCenter`）；`线型` 列顺手复用 `STYLE_LABELS["linestyle"]` 本地化文案，替代裸露的英文 `solid` / `dash`。

#### [U10] 编组工作台 / 重排样品列表右键菜单与多选空格切换（前端 `panels/reorder.py`）

1. 实现在基类 `ReorderDialog._sample_list`（`_SampleOrder`），**编组工作台与重排样品弹窗自动同时生效**：
   - 开启 `CustomContextMenu` 并遵守**右键保选**（落点在已选行内保选，落点在未选行单选该行，空白区不弹）；
   - 菜单项（设选中 `N` 行，单选时省略 `(N)`）：
     - **`勾选所选 (N)`**（选中行存在未勾选项时启用；单次 `QSignalBlocker` 批量设 `Checked` 后统一 `_refresh()`）；
     - **`取消勾选所选 (N)`**（选中行存在已勾选项时启用；批量设 `Unchecked`）；
     - **`仅勾选所选 (N)`**（选中行全 `Checked`、其余未选中行全 `Unchecked`）；
     - 分隔线 → **`查看所选数值…`**（复用 `_show_preview(..., samples=选中样品号列表)`）。
   - **多选 `Space` 键**：在 `_SampleOrder.keyPressEvent` 处理 `Qt.Key.Key_Space`，当选中行数 `> 1` 时按「存在未勾选项则全勾选，全已勾选则全取消勾选」一次性切换全部选中行。

---

### 模块四 · 单图编辑与样式弹窗（`panels/figure_edit*.py`、`panels/plot_style_dialog.py`、`theme/plotlib.qss`、`i18n/`）

#### [U6] 单图编辑窗收紧尺寸、主次刻度拆栏与页面左对齐（前端）

1. **主次刻度拆为并列左侧导航**（[`panels/plot_style_dialog.py`](../../../src/plotlib_gui/panels/plot_style_dialog.py#L142-L160)）：
   - 当 `batch_fields=False`（单图编辑模式）时，将外观页左侧导航的「刻度」拆成 **`主刻度`** 与 **`次刻度`** 两项，与其余项并列为 6 项（`页面 / 线条 / 边框 / 图例 / 主刻度 / 次刻度`）；
   - 两页控件仍注册在同一个 `self._fields["ticks"]` 字典下，`values()` / `set_values()` / `input_complete()` 零变更。
2. **参照分组预览收紧窗口与控件尺寸**（[`panels/figure_edit.py`](../../../src/plotlib_gui/panels/figure_edit.py#L209-L210)）：
   - 参照 `GroupWorkbenchDialog` 右侧分组预览面板（约 `630px` 宽）的紧凑比例，将 `FigureEditDialog` 默认尺寸从 `846×652`（最小 `740×540`）收紧至 **`620×520`**（最小 **`560×460`**），确保底部四按钮、英文长文案及成员/曲线页左右两栏均无截断；
   - 限制单栏编辑表单或短控件（数值框、短下拉）的最大宽度（单栏容器上限约 `420–460px`，短数值框如 `宽 × 高`、`线宽`、`字号`、`柱宽` 与短下拉设舒适上限），即使手动拖宽窗口也保持紧凑不拉空。
3. **`宽 × 高 (in)` 左对齐**（[`panels/figure_edit_fields.py`](../../../src/plotlib_gui/panels/figure_edit_fields.py#L71-L98)）：
   - 将 `宽 × 高 (in)` 及其下方「锁定宽高比 / 保持组设置」行并入「图形 → 页面」同一份 `FormGrid`（或统一列 0 标签宽度），使全部 6 行输入左缘严格成一条直线。

#### [U8] 文案统一、滚区背景修复、禁用底纹强化与字段细节精修（前端）

1. **中文文案统一**（[`zh-CN.json`](../../../src/plotlib_gui/i18n/messages/zh-CN.json)，英文 [`en.json`](../../../src/plotlib_gui/i18n/messages/en.json) 保持 `batch` 与 `group` 区分）：
   - **「批次设置」收口为「组设置」**：`edit.inherit` → **`保持组设置`**、`edit.inherit_axis` → **`保持组轴设置`**、`edit.restore_figure` → **`恢复组设置`**、`edit.restore_batch` → **`恢复初始组设置`**、`edit.batch` → **`编辑组设置`**、`edit.skip.members_invalid` → **`成员设置与当前组设置不兼容`**；
   - **坐标轴**：`axis.scale_factor` → **`缩放因子`**（X / 左 Y / 右 Y 共用），`axis.plotly_hint` 同步改称 `缩放因子`；
   - **外观与页面**：`appearance.font_chinese` → **`中文字体`**（同步更新 `appearance.font_chinese_hint`、`appearance.font_latin_hint`；英文可同步由 `Chinese Fallback` 改为 `Chinese Font`）；`appearance.general` → **`页面`**（同步作用于顶部子标签和外观左侧菜单首项及小节标题）；
   - **图例拖动**（[`plot_style_dialog.py`](../../../src/plotlib_gui/panels/plot_style_dialog.py#L140)）：`appearance.legend_draggable` → **`拖动`**，选项改为 `("common.default", None)`、`("common.on", True)`、`("common.off", False)`（显示 **`默认 / 开启 / 关闭`**，英文 `Default / On / Off`）。
2. **背景色与禁用框底纹修复**（修复单图编辑各页发灰、范围双框几乎隐形的根因）：
   - [`panels/figure_edit.py`](../../../src/plotlib_gui/panels/figure_edit.py#L44-L50)：`_scroll(widget)` 补上 `widget.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)`，恢复干净的 `#f8fafc` 表面色；
   - [`theme/plotlib.qss`](../../../src/plotlib_gui/theme/plotlib.qss#L823-L828)：加强 `:disabled` 输入框底纹与边框辨识度（如底色 `#eef2f6`、1 px 浅框 `#e2e8f0` + 2 px 底边 `#cbd5e1`），使「范围」双框及「保持组设置」时的禁用框清晰可辨。
3. **坐标轴页首行边距对齐**：
   - [`FigureAxisEditor`](../../../src/plotlib_gui/panels/figure_edit_fields.py#L154-L161) 统一采用 `16px` 内边距并与内嵌 `AxisForm` 对齐标签列宽（消除内嵌 `AxisForm` 重复外边距或合并为同一份 `FormGrid`），解决「范围」行紧贴边框、与下方错开 `16px` 的问题。
4. **成员页「起止行」辨识度修复**：
   - [`MemberEditor`](../../../src/plotlib_gui/panels/figure_edit_fields.py#L217-L239) 在 `self.first` 与 `self.last` 之间增加 **`至`**（`ui_text("common.to")`）分隔标签（仅 `mode == "interval"` 时显示）；在 `_refresh()` 中动态设置占位符——`first` 模式为 `前 N 行`（或 `行数`），`interval` 模式分别为 `起始行`（`edit.row_from`）和 `结束行`（`edit.row_to`），配合 U6 限制单框宽度（约 `100–120px`）。

#### [U9] 折线「无标记」联动置灰与「标记颜色」选择器（前端）

1. **「无」标记选项（仅限折线，不给散点）**：在 `FigureEditDialog` 曲线页（`state["kind"] == "line"`）与 `AppearanceForm` 线条页的 `标记` 下拉中提供：`默认`（`None`）→ **`无`（`"none"`）** → 7 种形状；散点曲线（`state["kind"] == "scatter"`）**不**包含 `无`。
2. **新增「标记颜色」选择器**：在上述两处折线表单中新增 **`标记颜色`**（`ColorField`，未选时显示 `默认` 表示跟随线色），与 `标记`、`标记大小 (pt)` 紧邻排布。
3. **联动置灰**：当 `标记` 选中 `"none"` 时，自动禁用（变灰）**`标记大小 (pt)`** 与 **`标记颜色`**；切回 `默认` 或具体形状时恢复可用（注意与「保持组设置」整块禁用复选框状态协调，不互相覆盖）。

---

## 四、验收标准与交付检查清单（按 `CLAUDE.md` 第 8～9 节）

### 1. 后端验收与交付

- [ ] **内核单测**（`U9`）：`python -m pytest tests/kernel -q` 全绿（覆盖 Matplotlib / Plotly 折线 `marker='none'` 覆盖全局标记、`marker_color` 独立着色含 `cross`/`x` 纯线标记、`make_lines_formatter`、`ScatterStyle` 拒绝 `'none'`）。
- [ ] **GUI 后端单测**（`U2`～`U5`、`U9`、`U11`、`U12`）：`tests/gui/test_gui_figure_windows.py`、`test_gui_session.py`、`test_gui_forms.py`、`test_gui_wiring.py` 逐文件全绿（覆盖全画布与留白区双击、工具条模式防误触、建窗记录默认尺寸、图窗右键 `edit_section`/`hide`/`export` 转发与大类定位、`show_many`/`hide_many`/`close_many` 单次通知、`delete_datasets` 原子占用拒绝、`delete_groups` 单次通知）。
- [ ] **静态与文档检查**：`pyright src/plotlib src/plotlib_gui src/plotlib_prep tests` 0 错误；`sphinx-build -W --keep-going -b html docs/api docs/api/_build/html` 0 警告；在往来帖注明 U9 的公开 API 变化供前端同步 `docs/api/`。
- [ ] **记录归档**：追加 `docs/kernel/kernel_log/`、`docs/gui/gui_log/`、`docs/collab/threads/2026-12-06.md` 与本目录 `2026-12-06_GUI_refine_claude_reply.md`。

### 2. 前端验收与交付

- [ ] **GUI 前端单测**（`U1`、`U3`～`U12`）：`tests/gui/test_gui_panels.py`、`test_gui_main_window.py`、`test_gui_i18n.py`、`test_gui_preview.py` 等逐文件全绿（补齐三端目录多选/右键保选、编组列表右键批量勾选与 `Space` 切换、折线无标记联动置灰与标记颜色草稿、单图编辑 `620×520` 布局与主次刻度拆栏及 `select_section`、图窗 `zoom_by`/`reset_size`/`Ctrl+滚轮`/视图菜单缩放与右键菜单测试；真实桌面需抽验 Plotly `QWebEngineView` 内 `Ctrl+=`/`Ctrl+-`/`Ctrl+0`、`Ctrl+滚轮` 不触发 Chromium 失真缩放，以及右键弹出原生菜单而非 Chromium 英文菜单）。
- [ ] **类型与多语言检查**：`pyright src/plotlib src/plotlib_gui src/plotlib_prep tests` 0 错误；`zh-CN.json` 与 `en.json` 键集合完全一致且按键排序。
- [ ] **视觉截图核对**：运行 `python -m gui_preview.gallery` 及 `python -m gui_preview._preview_all_windows`（加 `--compact` 与 `--language en`），确认以下 2× 截图无截断、无灰底割裂、无错位：
  1. 图窗标题栏 `[B1]  9th` 活跃/非活跃态与去按钮工具条；
  2. 图形目录 `[B1]` 批次行与三端目录多选态；
  3. 单图编辑窗（`620×520` 紧凑态与英文态）：`页面`、`X 轴`、`外观 → 页面 / 图例 / 主刻度 / 次刻度`、`成员`（起止行）、`曲线`（无标记置灰 + 标记颜色）；
  4. 编组工作台 / 重排弹窗：分组预览「成员」列编号微徽标 + 1～3 条展开 + >3 条折叠。
- [ ] **文档同步与归档**：更新 `docs/gui/gui_components.md`（接口总表与文案约定）、`docs/api/`（同步 U9 内核接口）、`docs/gui/gui_plan.md`、`docs/gui/gui_log/`、`tests/README.md`、`docs/collab/threads/2026-12-06.md` 及本目录 `2026-12-06_GUI_refine_gpt_reply.md`。
