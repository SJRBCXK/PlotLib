# GUI 视觉精修建议（2026-12-07 · 排期下一轮）

> 编写方：第三方审查（Antigravity） · 承接范围：前端（主责）、用户实机核对（V3 字体渲染 A/B）
>
> 前置基线：D31、D32（多分组方案）、D33（数据集目录树）均已于 2026-12-07 通过第三方全量验收（827 项测试、Pyright 0 错误、Sphinx 严格构建通过）。本单汇总用户在 D33 实机试用中提出的三项视觉精修与缩放适配项，供下一轮集中实施。

---

## 一、精修清单总览

| 编号 | 事项 | 涉及范围 | 优先级 | 性质 |
| --- | --- | --- | --- | --- |
| **V1** | 分组多选预览显示组名 | `GroupList` 摘要区（`panels/catalog.py`） | P1 | 交互与视觉体验 |
| **V2** | 「样品」「子数据集」右侧计数清晰度提升 | `DataSetList` 容器行（`panels/catalog.py`） | P1 | 视觉一致性 |
| **V3** | 全局界面缩放密度收紧 + 100%（1×）全倍率清晰度适配（联动 [D21](../../gui/gui_plan.md#d21-detail)） | 字体引擎、全局 QSS 尺码、动态行高、1×/2× 预览门禁（`qt_theme.py`、`plotlib.qss`、`_preview_all_windows.py`） | P0 | 整体缩放与清晰度 |
| **V4** | 单图编辑与外观表单对齐、去锯齿、修滚动结构 | `FigureEditDialog`、`AppearanceForm`（`panels/figure_edit.py`、`panels/plot_style_dialog.py`） | P0 | D31 遗留布局精修 |

> **实施建议**：先统一敲定 **V3（整体界面密度与字体基线）**，再按新基线一次性落实 **V4（单图编辑与表单齐边）+ V1 + V2**，避免在旧偏大字号下改完布局、缩完字号又重调一遍。

---

## 二、逐项详细方案与验收标准

### V1 · 分组多选预览显示组名

**现状与痛点**

- 当前「组」页多选多个分组时，底部摘要框（`已选 N 个分组 · M 个样品`）仅在去重样品列表间画了一条 `2 px` 横线，未标明各段样品分别属于哪个分组。
- 实际工程中样品名常较长（如 `Al_100uA_1h-rev-neg.txt`），几乎占满整行宽度，不宜在样品行尾部硬挤组名标签。

**设计方案（推荐方案 A1：紧凑分组小节标题行）**

1. **单选态不变**：顶栏已完整显示组名、样品数与样式小样，下方继续直接列成员。
2. **多选态改用分组小节标题条**：
   - 将现有 `2 px` 纯横线升级为 **20 px 高的紧凑小节条**，沿用「数据集」页容器行的 Swiss 浅灰条视觉语言：
     - 底纹：`#F1F5F9`；顶沿加 `1 px #CBD5E1` 分隔线（首组可省顶沿线或贴紧顶栏底线）；
     - 左侧：**组名**（`12 px`、`DemiBold (600)`、`#334155`，长名右省略，悬停看完整组名）；
     - 右侧：**该组样式色块（若配置了颜色，10×10 px 直角小块）+ 成员数**（`12 px`、`Medium (500)`、`#475569`，与目录计数风格一致）。
   - 小节条下方紧跟该组的样品行，继续复用统一的行首固定宽等宽编号徽标（`#E9EFF6` 底 + `#1E40AF` 右对齐编号）+ 样品名，不侵占长文件名的水平宽度。
3. **成员展开规则与高度**：
   - **每组列出完整成员**：多选时每个小节按该组保存顺序完整展示本组成员，避免因某样品与前组重叠被隐藏而造成“某组看起来少样品”的误解；摘要框顶栏继续显示去重后的总样品数（如 `已选 4 个分组 · 8 个样品`）。
   - **多选最大高度微调**：单选保持现行紧凑高度；多选时摘要列表最大高度从 `96 px` 适度放宽至 **`128–136 px`**（可一次看清约 2 个分组小节与 4–5 行样品，不明显挤占上方方案树空间）。
   - 小节条设为不可选中（`NoItemFlags` 或仅保留 `ItemIsEnabled`），不干扰滚动与无障碍读屏；悬停提示与无障碍文本保留组名与成员数。

**验收标准**

- 多选 2 个及以上分组（含存在重叠样品的组合）时，每个选中组均按目录顺序出现独立小节头与完整成员，顶栏总样品数仍为去重计数。
- 长组名与长样品名均右端优雅省略且悬停显示全文，无重叠与裁切。
- 中英文、常规与紧凑预览均验证通过。

---

### V2 · 「样品」「子数据集」右侧计数清晰度提升

**现状与痛点**

- 「图形」页右侧的 `9 张` 使用与正文一致的无衬线字体（思源黑体 / Inter），笔画饱满清晰；
- 「数据集」页「样品」「子数据集」容器行右侧的 `18`、`0` 使用了系统等宽字体（`FixedFont` / `Consolas` 常规字重 + `#64748B`），在 `#F1F5F9` 浅灰底上笔画过细、发淡，视觉显著弱于「图形」页。

**修改方案**

- 在 `src/plotlib_gui/panels/catalog.py` 的 `_DatasetRow.paint` 中：
  - 容器行右侧计数不再使用 `QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)`，改为继承 **`QFont(item.font)`**（与 `_ResultBatchRow` 的 `9 张` 保持同一字族）；
  - 字号保持 `12 px`，字重提升至 **`Medium (500)`**；
  - 颜色：非零计数用 **`#475569`**，零项空容器用 `#64748B`（选中态保持 `#DBEAFE`），实现清晰可读的同时仍低于主节点 `#0F172A` 的层级权重。
- 规范文件 [gui_design_prompt.txt](../../gui/gui_design_prompt.txt) 已同步更新该条字体规则。

**验收标准**

- 实机与 2× 预览对比「数据集」页容器计数与「图形」页 `9 张`，字形清晰度与视觉分量完全一致。

---

### V3 · 全局界面缩放密度收紧 + 100%（1×）全倍率清晰度适配（联动 D21）

**问题根因（已从源码确认）**

当前 UI 界面仅针对 Qt Chrome（菜单、目录、对话框、控件），与导出图形 / Plotly 图窗渲染独立。用户在实机发现两重痛点——「整体控件偏胖、窗口装不下」且「切回 100% 缩放发虚并截字」，源于三处叠加因素：

1. **全局尺码偏大（需要整体等比收紧一档）**：[plotlib.qss](../../../src/plotlib_gui/theme/plotlib.qss#L6-L9) 根字号写为 `16 px`、页签/菜单/对话框留白偏大（`24 px` 外边距、`12–16 px` 行距、`32 px` 输入框、`48 px` 底部大按钮），导致在 150% 缩放下显得臃肿，而在紧凑对话框（如 `620×520` 的「编辑单图」）里光标题与两层页签就吃掉约 `195 px` 高度，只剩 ~`300 px` 内容区，六七行表单就装不下。
2. **1× 字体渲染发虚**：[qt_theme.py](../../../src/plotlib_gui/theme/qt_theme.py#L20-L26) 为稳定可变字重思源黑体（`SourceHanSansCN-VF.otf`），在 Windows 上强制传入 `-platform windows:fontengine=freetype`。高分屏（150% / 200%）像素密，灰度抗锯齿观感良好；但在 100%（96 DPI）下失去 Windows 原生 DirectWrite / ClearType 次像素渲染，且可变 OTF 在 12–13 px 下缺乏低 DPI hinting，导致发糊、笔画粗细不均。
3. **1× 控件文字裁切与预览盲区**：思源黑体 CJK 行框偏高，在 1× 整数像素取整后的实际行高/字宽容易撞上硬编码的 `setFixedHeight` 及大 `padding`；且 [gui_preview/_preview_all_windows.py](../../../gui_preview/_preview_all_windows.py#L46) 目前只出 `2×` 截图，从未验过 `1×` 画面；热切换系统缩放时缓存高度也不会重算。

**分步实施规划**

1. **步骤 3.1 · 建立 1×/2× 双倍率诊断与全局尺度表**：
   - 给 `gui_preview/_preview_all_windows.py` 增加 `--scale` 参数（支持 `1` 与 `2`），先生成 1× 截图并与 100% 实机重启画面比对，列出全部截字控件；
   - 将全局视觉尺度整体收紧约 **15%–20%**（具体像素以实机 100% + 150% 预览微调）：
     - 根字号 / 正文：`16 px → 13 px`（标签 `12–13 px`，次级说明 `12 px`，对话框主标题 `18–20 px`）；
     - 输入框与紧凑按钮：由固定 `32 px` 改为 `minimumHeight: 28 px`（基于 `fontMetrics().height()` 留足上下余量，绝不硬截字）；
     - 菜单栏、页签栏、对话框外边距与表单行距：外边距 `24 → 16 px`，表单行距 `12–16 → 8–10 px`，页签内边距同步收紧，大幅释放有效内容高度。
2. **步骤 3.2 · 100% 字体清晰度 A/B 定稿（用户实机拍板）**：
   - **首选方向（方案 A）**：取消强制 `windows:fontengine=freetype`，恢复 Windows 原生 **DirectWrite + ClearType**；将可变字体 `SourceHanSansCN-VF.otf` 替换为**静态字重文件（Regular + SemiBold）**（或在 DPR < 1.25 时中文优先使用系统 `Microsoft YaHei UI` + 西文 `Segoe UI`，高分屏用思源黑体）。
   - **备选方向（方案 B）**：改用带低 DPI hinting 的静态 TTF 字体，按屏幕 DPR 动态切换 `HintingPreference`（1× 开启 `PreferFullHinting`，高分屏保持无 hinting）。
   - 做最小实机对比截屏，由用户在 100% 与 150% 下目视选定其一。
3. **步骤 3.3 · 清理脆性固定像素高度 + 固化双倍率门禁**：
   - 排查全部 `setFixedHeight` / 硬写行高与垂直 `padding`，改为 `minimumHeight` 或按 `fontMetrics().height()` 动态计算；
   - 核对跨屏拖动 / 热切 DPI 时的高度与图标重绘（收口 [D21](../../gui/gui_plan.md#d21-detail)）；
   - 将 **1×（100%）+ 2×（200%）** 紧凑预览同时纳入视觉验收门禁。

---

### V4 · 单图编辑器全页精修（对齐、去锯齿、修滚动、释高度）

> 覆盖「编辑单图」的**全部页面与子页**（曲线图的 `页面 / X 轴 / 左·右 Y 轴 / 外观 6 子页 / 颜色条 / 成员 / 曲线`，以及柱状图的 `页面 / 左 Y 轴 / 外观 6 子页 / 系列`），一并连带修复共用 `AppearanceForm` 的独立「外观与坐标轴」弹窗。

#### 1. 逐页实测问题清单（源码 + 实机/2× 截图全量核对）

| 页面 / 范围 | 位置 | 实测问题 |
| --- | --- | --- |
| **整窗外框** | `figure_edit.py` L227–259 | 窗口系统标题栏已有「编辑单图」，内部又放了 `24 px` 大标题 + `16 px` 间距，叠加两层页签与底栏吃掉 ~`195 px` 垂直高度，留给内容区只剩 ~`300 px`，常规 6–7 行表单全部被迫出滚动条。 |
| **图形 → 页面**（曲线 & 柱图） | `figure_edit.py` L318、L337–352；`figure_edit_fields.py` L81–82、L102 | ① `fields.setMaximumWidth(440)` 靠左停靠，右边空出 ~`150 px` 死白，左侧 `图名` 输入框里的长标题却被截断；② `宽 × 高` 硬限 `112 px` + `addStretch()`，柱图的 `bar_mode`（`180 px`）和 `bar_width`（`136 px`）各写不同限宽，与上方 `样品配色` 右缘参差不齐。 |
| **图形 → X 轴 / 左 Y 轴 / 右 Y 轴** | `figure_edit_fields.py` L165、L173 | `settings.setMaximumWidth(440)` 靠左停靠，右侧留出大片死白，空间利用率失衡。 |
| **图形 → 外观（6 个子页）** | `plot_style_dialog.py` L256–277；`figure_edit.py` L370–374 | ① 紧凑模式下按控件类型分设 `136 / 208 / 无上限` 三档 `maximumWidth`，且传 `stretch_field=False` 让 `FormGrid` 退回各控件 `sizeHint()`——`ColorField`（继承 `QPushButton`）直接缩成 ~`75 px` 小块，导致「线条」5 行冒出 3 种宽度、「次刻度」7 行与「边框」3 行呈明显锯齿；② 外层用 `_scroll(appearance)` 把整个 `AppearanceForm`（含左侧导航和 `QStackedWidget`）整块包住，高度按最高子页算，导致仅 3 行的「边框」页也挂着多余滚动条、滚动时左侧导航漂移、顶部 `显示次刻度` 贴边被压。 |
| **图形 → 颜色条** | `figure_edit.py` L375–390 | `colorbar_layout` 未设 `16 px` 内容边距（走 Qt 默认 `9 px`），与「页面」「X/Y 轴」的留白不统一。 |
| **成员** | `figure_edit_fields.py` L237–238、L250 | `first` / `last` 硬限 `112 px` + `addStretch()`；选「前 N 点」仅显示单框时缩成 `112 px` 短截，与上下满宽的 `取点范围` 和 `颜色` 框右缘不齐。 |
| **曲线 & 柱图系列** | `figure_edit.py` L89–94、L119–144 | ① `_SeriesEditor._add` 单独给 `NumberField` 设 `setMaximumWidth(136)` 且 `stretch_field=False`，导致曲线的 `线宽`、`标记大小` 和柱图的 `描边宽度`、`误差棒线宽`、`帽宽` 全部缩成锯齿短截；② `图例文字` 单独用 `heading = FormGrid()` 跨列放顶上，导致 `保持组设置 + 文本` 左缘顶在标签列、与下方 `颜色/线型` 控件列完全错位，且多占一行垂直高度，滚动时顶部 `图例文字` 被切半行；③ 自定义虚线 `DashPatternField` 的两列输入框未拉齐到同栏宽，展开多对时底部 `+ / -` 按钮易被滚出裁半。 |

#### 2. 给前端的统一整改规范（按项落实）

1. **全页铁律：同列输入严格齐边，彻底清除分档限宽与 `stretch_field=False`**（已同步写入 [gui_design_prompt.txt](../../gui/gui_design_prompt.txt#L27)）：
   - 删除 `plot_style_dialog.py` L256–261、`figure_edit.py` L137/L143/L337–350、`figure_edit_fields.py` L81–82/L102/L237–238/L250 中的全部按控件类型限宽（`112 / 136 / 180 / 208 px`）、多余 `addStretch()` 与 `stretch_field=False`；
   - 确保 `MenuFieldButton` / `ColorField` 水平 `QSizePolicy` 为 `Expanding`（不再按 `"默认"` 字宽缩成短块）；
   - 双输入组合行（`宽 × 高`、`自动 至 自动`、`起止点`、`自定义虚线` 长度/间隙两列）各自内部均分撑满同一栏宽，单输入时直接占满同一栏宽，使每一页的输入列左右两条边线笔直对齐。
2. **取消呆板 `440 px` 贴左硬限，让单列表单随窗口自然舒展**：
   - 删除 `figure_edit.py` L318、L352，`figure_edit_fields.py` L165、L173，`plot_style_dialog.py` L269–270、L276–277 的 `440 px` 贴左限制与尾部 `addStretch()`；
   - 在合理默认窗宽（配合 V3 收紧尺度后约 `580–620 px`）下，表单列自然填满可用宽度（左右留统一 `16 px` 边距），既消除图 3 右侧 1/3 死白，又让 `图名` / `图例文字` 文本框获得充足显示空间；
   - 「颜色条」页同步补齐 `16 px` 内容边距。
3. **统一「曲线 / 系列」页的 `图例文字` 排布**：
   - 取消 `_SeriesEditor` 顶部单独的 `heading = FormGrid()`，直接将 `图例文字` 并入同一个 `self._form.add_row(ui_text("edit.legend_text"), self.label)`（与「页面」页的 `图名 / 标题` 排法完全一致），使上下控件左缘成一条直线，并直接省出一整行垂直高度。
4. **重构「外观」页滚动结构，消除假滚动条**：
   - `figure_edit.py` L374 去掉外层的 `_scroll(appearance)`，改在 `AppearanceForm._add_page` 内部把**每个子页各自放进独立 `QScrollArea`**；
   - 左侧 `页面 / 线条 / 边框 / 图例 / 主刻度 / 次刻度` 导航条固定不滚动；短页（如 3 行的「边框」、5 行的「线条」）彻底不再受最高子页影响而出现无用滚动条，长页独立滚动且顶部留足 `12–16 px` 呼吸空间、不压半行字。
5. **释放单图编辑窗垂直空间，常规页一屏装全**：
   - 去掉 `FigureEditDialog` 内部与系统窗口标题栏重复的 `24 px` 大标题「编辑单图」（或在 V3 全局尺度下大幅压缩顶栏高度与两层页签内边距、表单行距收紧至 `8 px`），让「页面」「X/Y 轴」「外观 6 子页」「成员」「曲线」「系列」在默认窗口高度下全部**一屏完整可见、无多余滚动条、无顶部/底部半行裁切**（仅在极矮窗口或展开多行自定义虚线时触发平滑滚动）。

#### 3. 验收标准（逐页清零）

- 曲线单图编辑 10+ 视图与柱图单图编辑全部视图，**每一页同列所有输入框左右边缘笔直对齐、零锯齿**；
- 「外观 → 边框 / 线条 / 次刻度」「曲线」「系列」「页面」「左 Y 轴」在默认尺寸下**一屏完整可见，无多余滚动条、无半行文字被截**；
- 独立「外观与坐标轴」弹窗同步复核，无布局退化；
- 在 **1×（100%）与 2×（200%）** 中英文常规与紧凑预览中逐页核对通过。

---

## 三、建议推进节奏

1. **第 1 步（先定整体缩放基线 — V3.1 + V3.2）**：补齐 `--scale 1` 预览，敲定 Windows 100% 字体渲染方案（DirectWrite + 静态字重 A/B 实机确认）和全局收紧一档后的字号/行高/间距尺码表。
2. **第 2 步（按新基线一次性精修 — V3.3 + V4 + V1 + V2）**：
   - 应用新全局尺度与动态高度（V3.3）；
   - 彻底拉齐单图编辑与外观表单、修好外观页滚动结构并消除多余滚动条（V4）；
   - 补齐分组多选小节标题行（V1）与数据集容器计数清晰度（V2）。
3. **第 3 步（双倍率总验收）**：第三方跑通全量测试 + **1× 与 2×** 中英文紧凑预览逐页验收 + 实机 100% / 150% 抽查，收口本轮与 D21。

---

## 四、第三方全量复验结论（2026-12-07）

**验收结果：✅ 全部通过（V1～V4 达标放行）**

### 1. 自动化门禁与构建结果

- **内核 / 预处理 / 工具**：`pytest -q tests/kernel tests/prep tests/tools` → **693 passed**。
- **GUI 离屏测试（7 份逐文件运行）**：**134 passed**（`figure_windows` 10 · `forms` 8 · `panels` 51 · `preprocessing` 11 · `session` 20 · `views` 9 · `wiring` 25），全部一次通过。
- **类型检查与文档构建**：`pyright src/plotlib src/plotlib_gui src/plotlib_prep tests` **0 errors / 0 warnings**；`docs/api/sync_api.py --check` 与 `sphinx-build -W -E` **0 warnings**；`zh-CN.json` / `en.json` 键集一致且严格排序；改动 Markdown 文档 `markdownlint-cli2` **0 issues**。
- **双倍率视觉预览**：`gui_preview._preview_all_windows` 分别渲染中常规 2× 与英紧凑 1×（各 99 张）并逐页抽查通过。

### 2. V1～V4 逐项核对

| 编号 | 核对结果 | 代码与视觉依据 |
| --- | --- | --- |
| **V1** | ✅ 通过 | `panels/catalog.py`（`_GroupSummaryRow`、`_GroupSummaryList`）多选摘要以 `20 px` 浅灰小节条显示组名、颜色小块和成员数，按组列出完整成员，顶栏保留去重总样品数；2× 预览 `15-groups-multiselect-summary.png` 清晰无遮挡。 |
| **V2** | ✅ 通过 | `panels/catalog.py` 抽取共用 `_detail_font`（`12 px Medium` 正文字体），`_DatasetRow` 与 `_ResultBatchRow` 统一使用；`10-dataset-sample-tree.png` 中计数清晰度与「图形」页完全一致。 |
| **V3** | ✅ 通过 | 正文收紧至 `13 px`、标准输入按内容 `minimumHeight: 28 px` 撑开、图标补齐 `1 / 1.25 / 1.5 / 2 / 3` 倍率，新增 `--scale 1` 预览与 `PLOTLIB_GUI_FONT_MODE`（`legacy / native / hinted`）对照能力；1× 英紧凑预览（`41-edit-figure.png`、`53-edit-figure-curves.png`）无文字裁切。 |
| **V4** | ✅ 通过 | `plot_style_dialog.py`、`figure_edit.py`、`figure_edit_fields.py`、`form_fields.py`、`dash_pattern.py` 全面移除按控件类型的分档限宽、`440 px` 贴左硬限与 `stretch_field=False`；`MenuFieldButton` 设水平 `Expanding`；`图例文字` 并入主 `FormGrid` 且 `_reset_style` 保持其独立可编辑与映射/标记锁定；「外观」页左导航固定、右子页各自独立 `QScrollArea`；移除重复内标题。逐页核对 `41 页面`、`46 线条`、`47 边框`、`50 次刻度`、`52 成员`、`53 曲线`、`54 自定义虚线`、`64 柱图系列`，全部左右齐边、零锯齿、一屏装全无多余滚动条。 |

### 3. 非阻塞备注（供 D21 字体模式定稿时参考）

- `src/plotlib_gui/theme/qt_theme.py`（`_WindowHinting`）在 `PLOTLIB_GUI_FONT_MODE=hinted` 下将 `watched`（`QWidget`）写入 `window.setProperty("plotlibHintingWidget", watched)` 并在 `window.screenChanged` lambda 中强引用 `watched`。当前默认模式为 `legacy` 不受影响；后续若定稿默认启用 `hinted`，建议改用 `weakref.ref(watched)` 并配合 `shiboken6.isValid(...)`，避免 `WA_DeleteOnClose` 对话框形成引用环。
