# 绘图结果与单图编辑重构：第三方架构审阅意见（2026-12-05）

> **日期**：2026-12-05
> **审阅方**：第三方复核
> **审阅对象**：[`2026-12-05_figures_refactor_claude_discuss.md`](2026-12-05_figures_refactor_claude_discuss.md)（后端讨论稿），并对照 [`2026-12-05.md`](../../collab/threads/2026-12-05.md) 与当前源码 [`plotter.py`](../../../src/plotlib/plotter.py)、[`plan.py`](../../../src/plotlib/plan.py)、[`plot_spec.py`](../../../src/plotlib/plot_spec.py)、[`backends/`](../../../src/plotlib/backends/__init__.py)、[`records.py`](../../../src/plotlib_gui/records.py)、[`translate.py`](../../../src/plotlib_gui/translate.py)
> **状态**：首轮第三方评审意见，未改动任何源码与既有文档，供用户、后端（Claude）与前端（Codex）多轮商讨拍板。

---

## 执行摘要

后端讨论稿对根因的诊断非常准确：**P1（`DataPlotter` 兼任计划器与结果仓库）**、**P2（Plotly 多张计划默认合成单 Figure）**、**P3（`DrawnFigure` 不知道谁画的、怎么画的）** 确实是阻塞单图编辑（L41 / D04）与结果复用的三个结构症结。先做 **L44（结果与 plotter 分离 + Plotly 一键一图）**、再做 **L41（单图编辑）**、最后落地 **D04（桌面端交互）** 的三阶段切分也非常稳妥。

但从全库源码与长期演进（尤其是即将到来的 L42 视图变换与 D05 正式导出）审视，当前草案有 **4 处必须在定稿前收敛的核心架构问题**：

1. **C2 甲与 E11 存在语义冲突**：`draw_pages` 只能接受一份渲染参数，若某页经单图编辑改了外观、尺寸或坐标轴后再调用 `add_page_slider()`，该页的渲染覆盖会被静默抹掉；必须先定义「异构页合成」的硬契约。
2. **E3「永久复制 `plan_figures`」会带来高昂的双份维护债**：单图计划不认识 `Group` / `by` / `merge_groups` 的方向完全正确，但复制代码只适合作为 L41 起步的临时过渡，务必在 L42（视图变换）开工前收拢为「无组单图核心 + 薄批量包装」。
3. **E1 + E2 不建议要求 `plotter.figure(figures, key)` 双参数入口**：链式调用 `DataPlotter(...).plot(...)` 会丢弃 `plotter`，且双参数容易传错配对；建议让 `Figures` 携带对后端完全不透明的冻结来源 `origin`，单图编辑直接从结果容器或 `(dataset, config)` 构造。
4. **E6 与 E7 存在破坏「无改动重画一致性」的细节漏洞**：E6 优先级漏掉了隐藏字段「原色带位置」，E7 未保留全局气泡尺寸的 2 个边界浮点数，导致用户仅修改坐标轴或标题时颜色与气泡大小发生漂移。

---

## 一、四项核心架构意见

### 1. C2 甲（重画合成）与 E11（单页编辑后再合成）的异构页边界

- **现状对照**：[`plotly_backend.py`](../../../src/plotlib/backends/plotly_backend.py#L121-L200) 的 `draw_pages(specs, figsize, formatters, figure_formatter)` 全程共用一个 `self`（模板与色带）、一个 `figsize`、一套 `formatters` 与一个 `figure_formatter`，且版式、轴单位和负对数均取 `specs[0]`。
- **冲突场景**：按 B1，每张 `DrawnFigure` 各自持有 `(renderer, figsize, formatters, figure_formatter)`。当用户在 L41/D04 中把第 2 页改成了对数 Y 轴、不同字号或不同轴范围，用 `figures.replaced(key2, new_drawn2)` 换回 `PlotlyFigures` 后，再调用 `add_page_slider()`：
  - 若 `add_page_slider()` 按 `pages[0]` 的参数调 `draw_pages`，第 2 页的外观和轴修改会被**静默覆盖**，仅剩 `spec.curves` 里的数据/成员改动生效；
  - 这与「任意单图可独立修改外观与坐标轴」的预期直接矛盾。
- **建议**：
  1. **C2 仍选甲（复用 `draw_pages`）**。相比乙（拼装已有 trace），甲天然复用颜色条 `xpad` 估算、堆叠误差棒、整图回调（如参考线）和对数刻度后处理，风险低得多。
  2. **给 `add_page_slider()` 立硬契约**：在合成前检查各页的 `(renderer, figsize, formatters, figure_formatter)`（或核心渲染身份）是否一致；不一致时直接抛出明确 `ValueError`（或允许调用方在 `add_page_slider(..., formatters=..., figsize=...)` 中显式指定共轴参数），绝不静默丢弃单页改动。
  3. **对 D04 的正面启发**：既然 L44 后 Plotly 已经是一键一图，桌面端不必强迫用户只在“共轴翻页合图”里编辑单页：
     - 编辑「页级属性」（成员、行数、自定义色、图例标题、页名）→ 单页图与翻页合图均可无缝同步；
     - 编辑「共轴属性」（外观、坐标轴、图尺寸）→ 在翻页合图上标明「应用到全部页」统一重画，若单独打开某页为独立窗口则允许该页脱离合图独立覆盖。

### 2. E3「复制 `plan_figures`」只作临时脚手架，L42 前应收拢为单一事实来源

- **认同的部分**：用户提出「单图计划里不要出现 `Group`、`by`、`merge_groups`」的直觉非常准确。解耦批次分组与单图曲线生成，能让单图模型非常干净。
- **担忧的部分**：[`plan.py`](../../../src/plotlib/plan.py#L218-L335) 中的 `plan_figures` 含图层校验、双轴单位、负对数轴、散点颜色/大小映射与色条解析。如果永久维护 `plan.py` 与 `figure_plan.py` 两份平行逻辑：
  - 接下来紧接着就要做的 **L42（视图变换：归一化、平滑、求导）** 必须在两处同步实现；
  - 未来任何新画法、新映射、新校验规则或 Bug 修复都要双份维护；
  - 一致性测试只能事后报警，不能消除重复劳动（草案 E7 已经因为不改 `plan.py` 出现了第一处行为分叉）。
- **建议方案（两步走）**：
  - **架构终态**：把「无 `Group` 的单图计划 `plan_figure(dataset, members, layers, ...)`」做成底层唯一核心；`plan_figures` 退化为薄批量包装——负责分图产出每张图的 `list[FigureMember]`、逐图调用 `plan_figure`、再做跨图共享的色条与尺寸归一化。
  - **保守落地节奏**：若 L41 起步阶段希望零风险推进，可先在新模块把无 `Group` 的 `plan_figure` 写通、用全量测试核对一致，随后立刻把 `plan_figures` 重构为调用 `plan_figure`（701 条现成测试直接作为强回归网），**在 L42 动工前完成合并**。

### 3. E1 + E2：让结果容器承载不透明 `origin`，摆脱 `plotter.figure(figures, key)` 双参数耦合

- **问题**：PlotLib 脚本侧高频使用链式写法：
  ```python
  figs = DataPlotter(data, groups=g, backend='plotly').plot(by='sample')
  ```
  链式调用返回 `figs` 后，`DataPlotter` 实例已经丢弃。如果单图编辑必须通过 `plotter.figure(figs, key)` 进入，会导致：
  1. 链式用法无法继续编辑单图，被迫拆成两行保留 `plotter`；
  2. 传错配对（`plotter_A.figure(figs_from_B, key)`）成为额外错误面。
- **建议**：
  1. **支持 E1 甲，但进一步解耦 `plotter`**：`DataPlotter` 在 `plot()` / `plot_bars()` 返回结果前，把本次调用的冻结来源快照（`dataset`、`layers`、`plotrange`、`legend_title`、`colorbar`、各图初始 `FigureMember` 及共享映射边界）作为不透明对象 `origin: Any = None` 挂在 `Figures` 上。
  2. **严守分层**：`Figures` 基类与 `backends` 仅透传/保留 `origin`，**绝不读取其内容，也不导入 `plan` / `figure_plan`**。这样不违背「后端不认识计划」的原则。
  3. **统一入口**：单图编辑器提供 `FigureEditor.from_figures(figs, key)`（单参数即可启动，无需保留 `plotter`），同时保留完全独立的 `FigureEditor(dataset, config)` 构造方式。
  4. **内存与 GC 核对**：脚本中 `figs` 释放时即释放对 `dataset` 的引用；桌面端 `Session` 本来就禁止删除被 `Batch` 引用的数据集，随 `Batch` 删除一起释放，无额外泄漏风险。
  5. **补齐 `renderer.cmap_name`**：后端构造时顺手保存 `cmap_name: str | None`（仅一个字符串），避免单图编辑时还要回头找 `plotter` 问色带名。

### 4. E6 颜色优先级与 E7 尺寸范围的一致性漏洞

- **E6（隐藏原色带位置未参与回退）**：
  - 草案 E4 在 `FigureMember` 存了隐藏字段「颜色位置」，但 E6 写的优先级是「自定义 > 隐藏的原样式颜色 > **按这张图自己的成员排名取色** > 版式预设色」。
  - **反例**：10 个样品按组绘制，第 2 组含样品 `8, 9`（在整批色带中位于 `0.89, 1.0`）。若按草案 E6，用户双击第 2 组哪怕只改 Y 轴范围，样品 `8, 9` 会按 2 个成员重排变成 `0.0, 1.0`，颜色瞬间跳变，直接违反第七节风险 #3（无改动重画与原图一致）。
  - **修正顺序**：`自定义 color` > `隐藏原组颜色` > **`隐藏原色带位置`** > `新加成员按本图排名取色` > `版式预设色`。
- **E7（气泡图尺寸范围丢了 2 个浮点数）**：
  - 按样品画多张气泡图（`ScatterMap(size=3)`）时，批量计划按全集算好了大小标尺。若不把该图层的原始值边界 `(min_val, max_val)` 记进来源/配置，双击某张图仅改轴标签就会导致该图气泡整体缩放变形，破坏跨图可比性。
  - **建议**：在批次来源/单图配置中保存各大小映射层的 `(min_val, max_val)`（仅 2 个浮点数）；仅当用户修改该层 `size` 通道或 `size_range` 时按本图重新计算。

---

## 二、第五节决策清单逐项评审

图例：✅ 同意 · ⚠️ 建议微调 · ❌ 不建议 · 💬 供用户/前端拍板。

### A. 结果与 plotter 分离（L44）

| # | 审阅意见 | 说明 |
| --- | --- | --- |
| A1 | ✅ 同意 | 根治 P1，使 `DataPlotter` 成为无状态可复用计划器 |
| A2 | ✅ 同意 | `Figures` / `MatplotlibFigures` / `PlotlyFigures` 命名直白清晰，彻底消灭 `NotImplementedError` |
| A3 | ✅ 同意 | 后端 `collect(drawn, *, origin=None)` 打包容器，`_render` 不认识具体容器类 |
| A4 | ✅ 同意 | 链式写法 `plot(...).add_slider()` 语义更正、迁移成本低 |
| A5 | ⚠️ 建议 T1 + 补第 3 条重载 | 见第三节第 1 条；需覆盖 `backend: Backend` 变量场景，先跑 Pyright 与 Sphinx 冒烟 |
| A6 | ✅ 同意直接升 2.0.0 | 不留弃用 `plotter.figures`，避免破坏 A1 的无状态与内存收益；补一节简短迁移说明 |
| A7 | ✅ 同意 | `replaced(key, drawn)` 返回新容器，保持只读映射语义（同时保留原 `origin`） |
| A8 | ✅ 同意 | `MatplotlibFigures.close()` 关全部，单张用 `drawn.renderer.close(drawn)`；桌面端换图注意先脱画布再 `close` |

### B. 结果自描述（L44）

| # | 审阅意见 | 说明 |
| --- | --- | --- |
| B1 | ⚠️ 同意，补两条不可变约束 | `renderer` 构造后视为只读并记录 `cmap_name`；`DrawnFigure` 保存 `dict(formatters)` 浅拷贝，防外部原地篡改 |
| B2 | ⚠️ 可用极简 `Protocol` | 保持 `plot_spec.py` 不导入 `backends`；若在 `plot_spec.py` 定义极简 `Renderer` `Protocol` 替代裸 `Any`，可兼顾零反向依赖与静态检查 |

### C. Plotly 一键一图（L44）

| # | 审阅意见 | 说明 |
| --- | --- | --- |
| C1 | ✅ 同意 | 彻底统一双后端结果形状，脚本侧不再出现“第 2 页以后看不到” |
| C2 | ⚠️ 选甲，但必须定异构页规则 | 复用 `draw_pages` 明显优于自写 `combine_pages`；见第一节第 1 条，需检查或明确异构页处理 |
| C3 | ✅ 同意 | `add_page_slider()` 返回新合成 `go.Figure`，容器保持一键一图 |
| C4 | ✅ 同意，写明原地修改语义 | `add_slider()` 原地改单页 `fig` 符合现有链式习惯，在文档注明会修改 `figures[key].fig` |

### D. 迁移（L44）

| # | 审阅意见 | 说明 |
| --- | --- | --- |
| D1 | ✅ 同意 | 186 处 `.figures` 机械迁移 + 补「单页与合成图逐页一致」断言 |
| D2 | ✅ 同意 | 同步源码、脚本、docstring 与 README，确保 Sphinx `-W` 零警告 |
| D3 | ✅ 同意 | `Batch` 去掉 `backend`，存 `figures` + 可选多页合成图；界面行为在 L44 阶段保持零变化 |
| D4 | ✅ 同意 | 按协作分工由后端发详细迁移帖、前端更新 `docs/api/` |

### E. 单图编辑（L41）

| # | 审阅意见 | 说明 |
| --- | --- | --- |
| E1 | ⚠️ 选甲 + 去 `plotter` 依赖 | 用不透明 `origin` 挂在 `Figures` 上，见第一节第 3 条 |
| E2 | ⚠️ 建议改单参数入口 | 用 `FigureEditor.from_figures(figs, key)` 替代 `plotter.figure(figs, key)`，兼容链式调用 |
| E3 | ⚠️ 仅作临时过渡 | 见第一节第 2 条，L42 前务必统一为无组单图核心 + 薄批量包装 |
| E4 | ⚠️ 同意，确认成员样式范围 | `_group_style` 用 `repr=False` 且保留 `init=True`（让 `replace` 复制）很稳妥；请用户确认单成员未来是否也需独立覆盖 `linestyle`/`marker` |
| E5 | 💬 推荐支持起止行切片 | 建议直接支持 `int | tuple[int | None, int | None] | None`（兼容前 `N` 行，同时满足压电/电化学去开头瞬态行需求），实现仅数行 |
| E6 | ❌ 需修正回退顺序 | 必须保留「隐藏原色带位置」在「按本图排名取色」之前，见第一节第 4 条 |
| E7 | ❌ 建议保留尺寸边界 | 多存 2 个浮点数 `(min_val, max_val)` 守住气泡图无改动重画一致性，见第一节第 4 条 |
| E8 | ✅ 同意 | 成员非空、不重复、多图层仅限单成员，与 L37 一致 |
| E9 | ✅ 同意 | 外观或 `cmap` 变化才新建后端；返回新 `DrawnFigure` 由调用方用 `replaced` 换入 |
| E10 | ✅ 同意 | 单页滑块元数据挂在结果/编辑器上，压电累积滑块逐条调行数后自动补装很实用 |
| E11 | ⚠️ 依赖 C2 异构页契约 | 页级修改重合成畅通；若改动了外观/轴，需与 C2 规则对齐 |
| E12 | ✅ 同意 | 柱状图仅开放格式与样式、直接替换 `BarSpec` 重渲染，投入产出比最高 |
| E13 | ✅ 同意 | `samples=[...]` 与整图 `plotrange=...` 便捷写法贴合脚本场景 |

### F & G. 桌面程序与流程

| # | 审阅意见 | 说明 |
| --- | --- | --- |
| F1–F4 | 💬 方向赞同，待前端细化 | 留待 L44、L41 边界定稿后由前后端围绕组件表单与 Plotly 选页/单页开窗细谈 |
| G1–G2 | ✅ 强烈同意先独立闭环 L44 | 建议 L44 单独成一版交付验收，不被 L41/D04 的交互细节拖长变更面 |

---

## 三、对第八节七个重点问题的集中答复

1. **A5 与 A6（类型与兼容）**：
   - **A5 选 T1**，并增加第 3 条兜底重载应对变量参数（如 [`translate.py`](../../../src/plotlib_gui/translate.py#L36) 的 `backend=request.backend`，类型为 `Backend`）。开工前先用最小脚本验证两点：Pyright 对 `Literal`、变量 `Backend`、普通 `str` 的推断，以及 Sphinx `autodoc` 对带 `@overload` 的 `__init__` 渲染是否整洁。
   - **A6 选直接升 2.0.0**，不保留弃用 `plotter.figures`，保持 A1 干净彻底。
2. **C2（重画 vs 合并 trace）**：
   - **选甲（`draw_pages` 重画）**。乙方案需要自己处理 `colorbar.xpad`、整图回调添加的参考线/注释、堆叠柱误差 trace 与对数刻度格式，脆弱度远高于画两遍的成本。甲方案唯一要注意的就是第一节第 1 条指出的**异构页检查/契约**。
3. **E1（`Figures` 挂调用记录是否违背分层）**：
   - 只要在约定层将其定义为不透明元数据 `origin: Any = None`、后端永不读取且不反向导入规划层，就不破坏分层；同时还能省掉 `plotter.figure(figs, key)` 的双参数耦合，保住链式写法。
4. **B1（`DrawnFigure` 持 `renderer` 的循环引用 / 序列化 / 多线程）**：
   - **循环引用**：核查了 [`MatplotlibBackend.__init__`](../../../src/plotlib/backends/matplotlib_backend.py#L57-L83) 与 [`PlotlyBackend.__init__`](../../../src/plotlib/backends/plotly_backend.py#L78-L90)，两者均不保存任何图形或 `DrawnFigure` 引用，是严格 DAG，无循环引用。
   - **序列化**：`DrawnFigure` 已持有原生图与 Python 回调，本就不参与 `.plb` 工程序列化；持久化只走 `BatchRecipe` / `FigureOverride` 纯数据层，无冲突。
   - **多线程**：`MatplotlibBackend` 因 `pyplot` 全局状态本就非线程安全；`PlotlyBackend` 渲染期只读模板与色带，不引入新的线程风险。
5. **E3（复制计划函数的维护成本）**：
   - 长期并存成本偏高，尤其紧接着还有 L42（视图变换）。建议 L41 原型跑通并过全量测试后，趁热将 `plan_figures` 收拢到无组 `plan_figure` 之上。
6. **F 组（前端交互）**：
   - 交由前端（Codex）结合现有表单组件细化；架构层面仅补充一点：Plotly 一键一图落地后，桌面端可评估是否允许在结果目录里**既能打开「全部页（滑块）」，也能打开单页独立窗口**，把共轴编辑与单页编辑自然分开。
7. **整体分层有无遗漏或放错层**：
   - **建议补齐**：
     1. 后端实例构造后不可变的契约 + `renderer.cmap_name` 属性 + `DrawnFigure.formatters` 浅拷贝；
     2. `add_page_slider()` 遇到异构页时的明确行为；
     3. 桌面端 `MatplotlibFigures.replaced` 换图时的释放顺序（先从 `FigureWindow` 卸载 `ScaledCanvas` 并 `restore()`，再 `old_drawn.renderer.close(old_drawn)`）。

---

## 四、建议的下一轮收敛顺序

1. **先敲定 L44（可立即冻结并独立交付 2.0.0）**：确认 A5（先跑 20 行 Pyright + Sphinx 验证）、A6（升 2.0.0）、B1/B2（`renderer` 不可变与 `Protocol`）、C2 异构页检查规则。
2. **再敲定 L41 边界**：确认 E1/E2（`origin` + `FigureEditor.from_figures`）、E3（是否按「先独立跑通、L42 前收拢回单一来源」推进）、E5（是否一步支持起止行切片）、E6/E7 修正。
3. **等前端回复 F 组后**，三方最后对齐一次 D04 接口契约，再进入分阶段实施。
