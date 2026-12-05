# PlotLib GUI 视觉审阅与前端精修任务单

> 2026-12-01 · 第三方监工评审。审阅对象为 [`output/plotlib-gui-all-windows/`](../../../output/plotlib-gui-all-windows/)（含 `compact`、`en` 变体）的 2× 渲染截图，以及 [`src/plotlib_gui/theme/plotlib.qss`](../../../src/plotlib_gui/theme/plotlib.qss)、[`src/plotlib_gui/main_window.py`](../../../src/plotlib_gui/main_window.py) 和 [`src/plotlib_gui/panels/`](../../../src/plotlib_gui/panels/)。
>
> 本文严格对齐 [`docs/gui/gui_design_prompt.txt`](../../gui/gui_design_prompt.txt)、[`docs/gui/gui_plan.md`](../../gui/gui_plan.md#351-前端样式与组件规范) 与 [`docs/gui/gui_components.md`](../../gui/gui_components.md)，只做**视觉与交互精细化精修**，不改变现有设计语言根基，不破坏任何前后端接口契约。
>
> 注：本轮审阅时 `output/plotlib-gui-all-windows/` 中的主窗口截图仍为上一版（含大 `PlotLib` 标题）；当前工作树的 `main_window.py` 已切换为 `quick_toolbar`，故本文同时将快捷栏纳入精修与验收范围。

---

## 一、基于截图的视觉诊断

当前界面在 **Minimalist Flat + Corporate Clean**（瑞士栅格、0 px 直角、2 px `#0F172A` 轮廓、`#1E40AF` 企业蓝、思源黑体 + SF Pro / Inter）的主体方向上已经非常稳健，但距离真正“现代、凌厉、整洁、好看”还存在 **6 处高感知短板**：

| 编号 | 涉及组件与截图 | 现状问题 | 精修方向 |
| --- | --- | --- | --- |
| V1 | `ColorField`、`GroupEditorDialog`<br>([15-bar-series-styles.png](../../../output/plotlib-gui-all-windows/15-bar-series-styles.png)、[21-axis-x.png](../../../output/plotlib-gui-all-windows/21-axis-x.png)、[08-group-new.png](../../../output/plotlib-gui-all-windows/08-group-new.png)) | 其它输入均为无框 2 px 底线左对齐，`ColorField` 却渲染为拉通整行的粗蓝方框 + 居中文字 + Fusion 右下角微小蓝三角；分组编辑器的颜色又另起一行放 `选色…` 按钮，视觉割裂。 | `ColorField` 统一为底线输入语法 + 右侧 `chevron-down.xpm` + 左对齐 14×14 px 直角色块与文本；分组编辑器颜色控件整理为紧凑同行排布。 |
| V2 | `QCheckBox`、`QTreeWidget`、`QTableView`<br>([10-curve-line.png](../../../output/plotlib-gui-all-windows/10-curve-line.png)、[04-dataset-catalog.png](../../../output/plotlib-gui-all-windows/04-dataset-catalog.png)、[05-sample-table.png](../../../output/plotlib-gui-all-windows/05-sample-table.png)) | Qt Fusion 原生圆角灰复选框、选中蓝底上几乎隐身的黑色展开三角、表格首格半透明圆角焦点框以及 `Voltage ...` 过早截断，钝化了整体锐利度。 | 自定义 0 px 直角 `QCheckBox::indicator`；替换树控件展开箭头并在选中态反白；清理表格默认焦点框并合理调整列宽。 |
| V3 | 弹窗底栏与行内工具按钮<br>([06-import.png](../../../output/plotlib-gui-all-windows/06-import.png)、[10-curve-line.png](../../../output/plotlib-gui-all-windows/10-curve-line.png)、[14-bar.png](../../../output/plotlib-gui-all-windows/14-bar.png)、[26-export-png.png](../../../output/plotlib-gui-all-windows/26-export-png.png)) | 行内工具按钮（上移/下移/删除等）和次操作按钮（取消/关闭）全是 2 px 亮蓝描边，分散了主按钮焦点；弹窗底栏按钮偏大偏重且缺少顶部分隔线；路径输入框底线与 `浏览…` 按钮基线错位。 | 引入中性描边变体 `variant="neutral"` 让 `#1E40AF` 聚焦主操作；弹窗底栏用更均衡的紧凑比例 + 1 px 顶部分隔线；对齐路径输入框与浏览按钮基线。 |
| V4 | `GroupList` 小样、`AppearanceForm` 侧栏、`CurvePlotForm` 分栏<br>([07-groups.png](../../../output/plotlib-gui-all-windows/07-groups.png)、[16-appearance.png](../../../output/plotlib-gui-all-windows/16-appearance.png)、[10-curve-line.png](../../../output/plotlib-gui-all-windows/10-curve-line.png)) | 组列表蓝底选中行右侧浮着 4 个白底小方块像贴白贴纸；外观对话框左侧导航出现“三层套框”；曲线表单顶行/双栏缺 1 px 细分隔线，折线模式下禁用的「散点映射」标题仍为纯黑。 | `style_icon` 改为透明底 + 选中态反白线条；外观二级导航贴边去框；曲线表单补 1 px 结构细线、强化小节标题层级、同步禁用标题态并贴合整数行高。 |
| V5 | `DataPreview`、`FigureWindow`、空态<br>([24-data-preview.png](../../../output/plotlib-gui-all-windows/24-data-preview.png)、[12-results-and-figures.png](../../../output/plotlib-gui-all-windows/12-results-and-figures.png)、[13-figure-minimized.png](../../../output/plotlib-gui-all-windows/13-figure-minimized.png)) | 数据预览缺失值 `—` 与数值同黑，右下角滚动条交汇处发白；图窗激活/非激活辨识度偏弱且相邻形成 4 px 粗黑线；空绘图区无极简引导。 | 缺失值降为 `#64748B`、启用等宽数字、细化 8 px 滚动条并统一交汇角背景；强化图窗激活层级并减轻非激活窗压迫感；空绘图区补极简引导文字。 |
| V6 | 目录页签、快捷栏、状态栏<br>([01-workspace.png](../../../output/plotlib-gui-all-windows/01-workspace.png)、[03-workspace-error.png](../../../output/plotlib-gui-all-windows/03-workspace-error.png)) | 左侧目录页签右侧存在不对称留白；`workspaceToolbar` 仅 1 px 灰边与主界面 2 px 深线体系脱节；状态栏错误文案与普通就绪文案同色不够醒目。 | 目录页签对称铺排；快捷栏融入 2 px 深线与精细垂直分隔线；区分状态栏 `info` / `success` / `error` 的克制语义反馈。 |

---

## 二、交给前端 Agent 的精修设计提示词

以下内容可直接作为前端精修任务输入：

```markdown
请在**严格保持现有设计语言与组件接口不变**的前提下，对 PlotLib 桌面端前端做一轮视觉精修，让整体更现代、凌厉、整洁、主次分明。

### 硬性约束（不可冲突）
1. **严格延续现有设计体系**：遵守 `docs/gui/gui_design_prompt.txt`、`docs/gui/gui_plan.md` 第 3.5.1 节与 `CLAUDE.md` 第 6 节：
   - 保留 Minimalist Flat 几何（全界面 0 px 直角、无阴影、无渐变、无位移动画、8 px 间距网格）与 Corporate Clean 色板（`#F1F5F9`、`#F8FAFC`、`#0F172A`、`#1E40AF`、`#3B82F6`、`#64748B`、`#E5E7EB`、`#10B981`）；
   - 保留思源黑体 + SF Pro / Inter 字体方案与字号层级；
   - **不修改任何组件的公开信号、方法签名、`view_types.py` 字段语义和 `i18n` 键值契约**（参考 `docs/gui/gui_components.md` 第 4 节），纯外观、样式表、自绘图标与局部布局精修；
   - 所有新增可见状态保留悬停、禁用、选中与键盘焦点反馈，不靠位移改变控件尺寸。

### 本轮精修清单（按优先级）

#### 1. 统一并锐化「颜色选择」控件（消除出戏的蓝框按钮）
- `panels/form_fields.py` 的 `ColorField`：
  - 给 `ColorField` 标记专属角色（如 `role="colorField"`），改为与 `QLineEdit` / `QComboBox` 一致的**底线输入语法**：透明底、无四周边框、`border-bottom: 2px solid #64748b`、聚焦或菜单展开时底线变 `#3b82f6`、左对齐显示色块与文字；
  - 隐藏 Qt Fusion 默认右下角小三角（`::menu-indicator`），改用与 `QComboBox::down-arrow` 一致的 `plotlibtheme:chevron-down.xpm` 右侧居中对齐；
  - 选中颜色时在左侧绘制清晰直角色块（约 14×14 px，带 1 px `#0f172a` 细框），默认态文字用 `#64748b`，有效色值用 `#0f172a`。
- `panels/group_editor.py` 的颜色字段：将「颜色下拉 + 下方 `选色…` 按钮」整理为同行紧凑排布（或与 `ColorField` 视觉齐平的底线式样），消除右侧大片悬空留白，同时完整保留「默认 / 选色 / 自定义（保持原样）」三种语义。

#### 2. 清除 Qt Fusion 原生圆角与低对比残留（统一 0 px 锐利几何）
- **自定义 `QCheckBox::indicator`**（覆盖曲线图设置、分组编辑器等所有勾选框）：
  - 16×16 px、`border-radius: 0`、未选中 `2px solid #64748b` 浅底；悬停/焦点边框 `#3b82f6`；选中态 `#1e40af` 实底 + 清晰白色直角勾图标；禁用态低对比 `#e5e7eb` 边框 / `#cbd5e1` 填充。
- **`QTreeWidget` 展开指示器与选中对比度**（数据集树、结果树）：
  - 替换 Fusion 默认发糊小三角为锐利线条箭头，确保在 `#1e40af` 蓝底选中行上图标呈白色高对比，不再隐身。
- **`QTableView`（`SampleTable`、`DataPreview`）**：
  - 去除 Fusion 默认的浅蓝圆角单元格焦点框（保持整行选中清晰和键盘焦点可见）；
  - `SampleTable` 自动适当加宽列宽避免 `Voltage (V)` 这类短单位在空间充裕时被过早截断。

#### 3. 确立按钮的“主 / 次 / 中性工具”三层视觉权重，消除满屏蓝框
- 保留主题预览与标准 `QPushButton` 的 2 px 边框、即时反色悬停和亮蓝按下反馈；
- 为**行内工具按钮**（`上移`、`下移`、`删除`、`移除`、`浏览…`、`外观与坐标轴…`）和**对话框次操作按钮**（`取消`、`关闭`）增加 `variant="neutral"` 样式：采用 `#0f172a`（或 `#64748b`）2 px 描边 + `#0f172a` 深字，悬停切 `#0f172a` 实底白字或 `#f1f5f9` 浅灰底，把 `#1e40af` 企业蓝留给真正的**主按钮**（`绘制`、`应用`、`导入`、`确定`、`新建…`、`导出`）；
- 为对话框底部按钮（`density="dialog"` 或针对 `QDialog[role="formDialog"]` 底栏）提供更贴合桌面弹窗比例的紧凑高度（如 `padding: 10px 24px`、等宽最小宽度），并在底栏上方增加 `1px solid #e5e7eb` 细分隔线，避免弹窗头轻脚重；
- 对齐 `ImportDialog` / `ExportDialog` 中路径输入框底线与右侧 `浏览…` 按钮的底部基线。

#### 4. 精修对话框内部层级、消除“框套框”
- **`PlotStyleDialog` / `AppearanceForm`**：取消左侧 `appearanceSections` 二级导航外圈的 16 px 边距和四周边框，使其贴合 Tab 内容区左、上、下内缘，仅以右侧 `1px solid #e5e7eb` 分隔内容区；选中项保持 `#1e40af` 实底白字（或清晰左侧 3 px `#1e40af` 指示条），彻底消除“三层套框”。
- **`CurvePlotForm`**：
  - 在顶部「数据集 / 绘图后端」与主体之间、主体左右两栏（图层 vs 分图与颜色条）之间分别加入 `1px solid #e5e7eb` 细分隔线；
  - 增强 `formHeading` 小节标题的瑞士栅格秩序感（如略收字号至 13–14 px、字重 700、配清晰下间距或 3 px 左侧深色短标，清晰区分于正文标签）；
  - 当折线模式禁用「散点映射」时，将 `散点映射` 小节标题一并置为禁用态 `#64748b`；
  - 调整 `layerOrder` 列表高度使其正好贴合整数行高，不露出尴尬的半截空行底线。

#### 5. 精修目录列表、数据预览、图窗外框与快捷栏细节
- **`GroupList` 样式小样（`panels/catalog.py`、`panels/form_fields.py`）**：
  - 去掉 `style_icon` 在线型、标记、纹理图标上填充的 `#f8fafc` 白色方块底（改为透明底），并为 `QIcon.Mode.Selected` 生成白色线条版本，解决蓝底选中行上像“贴白块”的问题；色块小样保留 1 px 高对比边框（选中时白边、未选中时深色边）。
- **左侧目录页签（`settingsTabs`）**：让三个页签在左栏内呈对称铺排（与 16 px 网格严格对齐或均分通栏），避免右侧出现不对称余白。
- **`DataPreview`**：
  - 缺失值 `—` 使用次级文字色 `#64748b`（通过 `ForegroundRole`），让有效数值更清晰；
  - 数值列启用等宽数字特性（tabular lining figures，如字体支持）以利小数位纵向对齐；
  - 统一表格右下角滚动条交汇区背景为 `#f1f5f9`、滚动条减细至 8 px 并使用更克制的石板灰滑块（悬停加深）。
- **`FigureWindow`（图窗外框与空态）**：
  - 强化激活窗 vs 非激活窗的视觉层级：激活窗标题文字 `#0f172a`、标题栏底边 2 px `#1e40af` 并可加左侧 3 px `#1e40af` 强调边；非激活窗标题文字降至 `#64748b`、边框在保持 2 px 直角的同时使用稍柔和的 `#475569` / `#64748b`（或更清晰的标题栏底色差），减轻相邻双窗 4 px 黑线压迫感；
  - 微调最小化停靠图窗与绘图区底边/左边的 4 px 呼吸留白；
  - 绘图区无子窗时，在 `QMdiArea` 居中绘制一行极简 `#64748b` 引导文案（纯文字、无装饰框，随首个子窗打开自动消失，同步中英文 i18n）。
- **`MainWindow` 快捷栏与状态栏**：
  - 将 `workspaceToolbar` 的外观与瑞士 2 px 深线体系对齐（清晰的 2 px `#0f172a` 轮廓或底线、细洁垂直分组分隔线、锐利悬停/按下态）；
  - 区分状态栏 `info` / `success` / `error` 的语义表现：`error` 保持克制的高对比警示（如深色主字或醒目暗红前缀提示），`success` 可轻度复用色板里的 `#10B981` 状态点/文字强调。
```

---

## 三、监工验收清单（交付后逐项复核）

前端完成精修并交付后，由监工方按以下清单逐项验图与跑测：

- [ ] **自动化测试与类型检查**：`python -m pytest -q` 全绿，`pyright src/plotlib src/plotlib_gui tests` 0 错误。
- [ ] **四套 2× 截图全部重出**：常规中文、紧凑中文（`--compact`）、常规英文（`--language en`）、紧凑英文（`--language en --compact`），无遮挡、无截断、无基线错位。
- [ ] **V1 复核**：`15-bar-series-styles.png`、`21-axis-x.png` 中 `ColorField` 与邻近输入底线齐平且无 Fusion 小三角；`08-group-new.png`、`09-group-edit.png` 颜色区紧凑对齐且保留「自定义（保持原样）」。
- [ ] **V2 复核**：`10-curve-line.png`、`09-group-edit.png` 复选框为 0 px 直角定制样式；`04-dataset-catalog.png` 选中行展开箭头高对比清晰；`05-sample-table.png` 无圆角默认焦点框且 `Voltage (V)` 完整显示。
- [ ] **V3 复核**：各弹窗主按钮（深蓝实底）与次/工具按钮（中性描边）主次分明，底栏比例协调且有 1 px 顶分隔线；`06-import.png`、`26-export-png.png` 路径底线与 `浏览…` 基线对齐。
- [ ] **V4 复核**：`07-groups.png` 选中行样式小样无白方块底；`16-appearance.png` 无“三层套框”；`10-curve-line.png` 双栏有细分隔线、禁用区标题同步置灰、图层列表无半截空行。
- [ ] **V5 复核**：`24-data-preview.png` 缺失值 `—` 呈柔和次级灰、无发白交汇角；`12-results-and-figures.png` 激活窗与非激活窗一眼可辨；`01-workspace.png` 空绘图区有极简居中引导。
- [ ] **V6 复核**：主窗口新快捷栏与 2 px 瑞士线框体系自然融合；目录三页签对称铺排；`03-workspace-error.png` 状态栏错误反馈醒目克制。
- [ ] **文档同步**：若新增了 QSS 约定（如 `variant="neutral"`、`density="dialog"`、`role="colorField"`）或新 i18n 键（如空绘图区引导文案），已按 `CLAUDE.md` 同步至 `docs/gui/gui_plan.md` 与中英文 JSON。
