# D04 绘图结果编辑（批次与单图编辑全栈）：第三方严格复验报告（2026-12-06）

> **日期**：2026-12-06
> **审阅方**：第三方复核
> **审阅对象**：D04 全部交付改动（[前端交付帖](../../collab/threads/2026-12-06.md#d04-frontend-edit-windows)、[后端接线交付帖](../../collab/threads/2026-12-06.md#d04-backend-wiring-delivery)、[L41 API 文档交付帖](../../collab/threads/2026-12-06.md#d04-frontend-l41-docs)），涵盖桌面后端 `src/plotlib_gui/`（`records.py`、`session.py`、`forms.py`、`translate.py`、`views.py`、`figure_windows.py`、`wiring.py`）、桌面前端 `src/plotlib_gui/`（`view_types.py`、`panels/edit_dialogs.py`、`panels/edit_history.py`、`panels/figure_edit.py`、`panels/figure_edit_fields.py`、`panels/figure_window.py`、`panels/curve_plot_form.py`、`panels/bar_plot_form.py`、`panels/plot_style_dialog.py`、`panels/catalog.py`、`theme/plotlib.qss`、`i18n/messages/`）以及 `docs/api/`
> **状态**：只读复验，未改动任何源码与测试；全部缺陷均已在离屏 Qt 环境下通过最小脚本黑盒复现，供前后端各自收口。

---

## 执行摘要

D04 的整体实现质量很高：

- 批次设置栈与各图独立修改队列、候选预检与确认/取消、Matplotlib 图窗零泄漏回收、轴内双击判定、Plotly 多页单页/累积切换及过时降级、`Layer.id` 稳定透传与单调分配均运转顺畅；
- 780 项自动化测试（内核/预处理/工具 684 + 桌面 GUI 96）、`pyright src tests`、`sphinx-build -W -E`、`doctest`（13 项）与 `markdownlint-cli2` 全部零错误通过；
- 复杂场景（双 Y + 颜色/大小映射散点 + 颜色条 + `tuple` 字体 + RGB 颜色 + 柱状图 + Plotly 外观）的前后端载荷往返均未出现未改动误提交。

但在严格黑盒边界实测中检出 **4 处中危交互缺陷**（后端 3 处、前端 1 处，均只需数行代码即可修复）与 **2 条低优先级体验建议**。建议前后端按归属收口 **D1～D4** 并补上对应回归断言，再正式封板。

---

## 一、自动化门禁与主干实测

| 检查项 | 结果 | 详情 |
| --- | --- | --- |
| `pyright src tests` | **通过** | `0 errors, 0 warnings, 0 informations` |
| `pytest`（内核 + 预处理 + 工具） | **684 passed** | 全量通过 |
| `pytest`（桌面 GUI，7 个模块逐一实测） | **96 passed** | `test_gui_figure_windows`(6) / `forms`(8) / `panels`(34) / `preprocessing`(6) / `session`(16) / `views`(8) / `wiring`(18) 全部 `RC=0` |
| `sphinx-build -W -E --keep-going -b html` | **通过** | 干净全量重建 **0 警告**（16 个 `figure_editor` 参考页与 `batch` internals 页完整生成） |
| `sphinx-build -b doctest` | **通过** | **13 tests, 0 failures** |
| `python docs/api/sync_api.py --check` | **通过** | 版本 `2.0.0`，`reference.rst` 索引一致 |
| `markdownlint-cli2` | **通过** | 涉及的 10 份文档 **0 告警** |
| 中英文案目录对齐 | **通过** | 库 244 键、GUI 615 键中英完全一致；9 个跳过原因（含 `figure_missing`）全部本地化无原始键回退 |
| 资源生命周期与主干联动实测 | **通过** | 打开双图窗 → 单图编辑 → 预检取消 → 过期候选拒收 → 提交 → 撤销恢复旧单图修改 → 含候选删批次，全程 `plt.get_fignums()` 精确回收至 `0`；未改动复杂表单 `patch()` 严格为 `{}`；轴内/轴外双击、删批次关编辑窗、删图层后 `Layer.id` 单调递进（`L1, L2` → `L1, L3`）均正常 |

---

## 二、检出问题清单（均已实际复现）

| 编号 | 级别 | 归属 | 位置 | 主题 | 建议改法 |
| --- | --- | --- | --- | --- | --- |
| D1 | **中** | **后端** | [`figure_windows.py`](../../../src/plotlib_gui/figure_windows.py#L210-L225)、[`L242`](../../../src/plotlib_gui/figure_windows.py#L242) | Plotly「全部页」图窗在批次切换单图 ↔ 多页后，编辑按钮文案未同步 | 在 `FigureWindows.update()`（或 `_fill()`）补 `window.set_editing_enabled(True, choose_page=isinstance(figure, PlotlyPages))` |
| D2 | **中** | **后端** | [`wiring.py`](../../../src/plotlib_gui/wiring.py#L559-L570) | 关闭「全部页」窗口后触发累积过时，再从目录重开时丢失过时提示条与「打开独立页」按钮 | 在 `_open_figure` 打开 `key is None` 窗口后，同步调用 `self._figures.set_page_mismatch((batch_id, None), ...)` |
| D3 | **中** | **后端** | [`figure_windows.py`](../../../src/plotlib_gui/figure_windows.py#L210-L225)、[`L286`](../../../src/plotlib_gui/figure_windows.py#L286)、[`wiring.py`](../../../src/plotlib_gui/wiring.py#L597-L599) | Plotly 单页翻页模式下编辑某页后，「全部页」刷新未传 `initial_page`，画面跳回第 1 页 | `FigureWindows.update` / `_web_view` 接受可选 `initial_page` 并透传给 `build_fit_html`；`Wiring` 在单图动作时传入本次编辑的 `ref.key` |
| D4 | **中** | **前端** | [`figure_edit.py`](../../../src/plotlib_gui/panels/figure_edit.py#L546-L572) | `FigureEditDialog.show_issue()` 收到 `target=('figure',), fields=['members']` 错误时切到第 0 页（图形）而非第 1 页（成员） | 在 `else:` 分支补判 `issue["fields"] == ["members"]`（非柱状图）并切换到成员页 `self._tabs.setCurrentIndex(1)` |
| D5 | **低** | **双端** | [`wiring.py`](../../../src/plotlib_gui/wiring.py#L600-L601)、[`figure_window.py`](../../../src/plotlib_gui/panels/figure_window.py#L303-L305)、[`edit_dialogs.py`](../../../src/plotlib_gui/panels/edit_dialogs.py#L54-L55) | 过时横幅与冲突框直接显示原始图键和内部属性名（如 `1, 2`、`renderer, formatters, x_unit`、`y2_axis`） | 可按需将图键映射为页名、字段名映射为本地化标签 |
| D6 | **低** | **前端** | [`edit_history.py`](../../../src/plotlib_gui/panels/edit_history.py#L27-L53)、[`wiring.py`](../../../src/plotlib_gui/wiring.py#L606-L620) | 同批多编辑窗口并存时，任一窗口提交会重填其他窗口并清掉未应用草稿（后端交付帖已提） | 后续可为 `EditDialog` 增加 `has_changes()`，有草稿时保留草稿并在提交时由 `revision` 拦下 |

---

## 三、逐条详情与复现证据

### D1【中 · 后端 · 图窗交互】Plotly「全部页」图窗在单图 ↔ 多页切换后编辑按钮文案未同步

- **位置**：[`src/plotlib_gui/figure_windows.py`](../../../src/plotlib_gui/figure_windows.py#L210-L225)、[`L242`](../../../src/plotlib_gui/figure_windows.py#L242)
- **成因**：`_create` 在第 242 行调用了 `window.set_editing_enabled(True, choose_page=isinstance(figure, PlotlyPages))`；但 `update()` 在第 223～224 行原位替换内容时只调用了 `_release_content` 和 `_fill`，没有重新同步 `choose_page`。
- **复现**：
  1. 新建 Plotly `by='all'`（1 张图）批次并打开「全部页」窗口，按钮文案为「编辑单图」；
  2. 通过批次编辑改为 `by='sample'`（3 张图，`PlotlyPages`），原位换图后读取 `window._edit.text()`，实际仍为 `'编辑单图'`，而非期望的 `'选择要编辑的页'`；
  3. 反向由多页切回单图时，同样会残留 `'选择要编辑的页'`。
- **建议**：在 `FigureWindows.update()` 换图后（或统一放进 `_fill()`）补一句 `window.set_editing_enabled(True, choose_page=isinstance(figure, PlotlyPages))`。

### D2【中 · 后端 · 状态同步】关闭「全部页」后再重开丢失累积过时提示与「打开独立页」入口

- **位置**：[`src/plotlib_gui/wiring.py`](../../../src/plotlib_gui/wiring.py#L559-L570)
- **成因**：`_open_figure(batch_id, key)` 在 `key is None and batch.pages is not None` 分支只调用了 `self._figures.show((batch_id, key), title, batch.pages)` 并直接 `return`，未同步 `batch.page_mismatch`。只有 `_refresh_batch_edits` 里调用了 `self._figures.set_page_mismatch(...)`。
- **复现**：
  1. 新建 Plotly `by='sample'`、`accumulate=True` 批次并打开「全部页」；
  2. 关闭「全部页」窗口 `(batch_id, None)`；
  3. 对第 0 页执行单图编辑 `figsize=(5.0, 3.0)`，`batch.page_mismatch` 记录为 `PageMismatch(pages=(1, 2), fields=('figsize',))`；
  4. 再次从目录调用 `_open_figure(batch_id, None)` 打开「全部页」：实测 `fw._stale_pages.isHidden() == True` 且 `fw._open_page.isHidden() == True`，用户看到的却是修改前的过时合成画面且毫无提示。
- **建议**：抽取 `_mismatch_values(batch)` 辅助函数，在 `_open_figure`（`key is None`）和 `_refresh_batch_edits` 两处统一同步 `set_page_mismatch`。

### D3【中 · 后端 · 契约遗漏】Plotly 单页翻页编辑后刷新未停留在刚编辑的页

- **位置**：[`src/plotlib_gui/figure_windows.py`](../../../src/plotlib_gui/figure_windows.py#L210-L225)、[`L283-L290`](../../../src/plotlib_gui/figure_windows.py#L283-L290)、[`src/plotlib_gui/wiring.py`](../../../src/plotlib_gui/wiring.py#L597-L599)
- **成因**：[窗口数据接口提议](../../collab/threads/2026-12-06.md#d04-frontend-window-contract)明确约定「各页编辑成功后刷新独立窗口和翻页网页，初始页停在刚编辑的页」，且 L44 的 `build_fit_html` 已支持 `initial_page` 参数；但 `FigureWindows._web_view` 固定调用 `build_fit_html(figure, title=title, include_plotlyjs='directory')`，未接收或传递 `initial_page`。
- **复现**：新建 Plotly `by='sample'`、`accumulate=False` 批次并打开「全部页」，编辑第 2 页（`key=2`）图名后拦截 `build_fit_html` 调用参数，实际仅收到 `{'title': '#1 全部页', 'include_plotlyjs': 'directory'}`，缺少 `initial_page=2`，导致单页翻页网页每次编辑后都会跳回第 1 页。
- **建议**：`FigureWindows.update(..., *, initial_page: int | str | None = None)` 和 `_web_view` 支持可选 `initial_page`，当 `isinstance(figure, PlotlyPages)` 且 `initial_page in figure.keys` 时传给 `build_fit_html`；`Wiring` 在单图编辑/撤销/恢复时记录刚操作的 `ref.key`，由 `_refresh_batch_edits` 传给「全部页」更新。

### D4【中 · 前端 · 错误定位】`show_issue` 对 `members` 整图错误定位到错误标签页

- **位置**：[`src/plotlib_gui/panels/figure_edit.py`](../../../src/plotlib_gui/panels/figure_edit.py#L546-L572)
- **成因**：库对成员列表整体的校验错误（空成员、重复成员、多图层多成员等）返回的定位是 `target=('figure',), field='members'`。`FigureEditDialog.show_issue` 仅在 `target[0] == "member"` 时切到第 1 页（成员），其余统走 `else:` 切到第 0 页（图形设置）。
- **复现**：对双图层曲线图构造 `FigureEditDialog`，调用 `show_issue({'ref': {'kind': 'sample', 'key': 0}, 'target': ('figure',), 'fields': ['members'], 'code': 'figure_editor.invalid', ...})`，实测 `dlg._tabs.currentIndex()` 为 `0`（图形设置页），而不是 `1`（成员页）。
- **建议**：在 `show_issue` 的 `else:` 分支补判：若 `issue["fields"] == ["members"]` 且 `self._view["ref"]["kind"] != "bars"`，切到成员页 `self._tabs.setCurrentIndex(1)`。

### D5【低 · 双端 · 文案可读性】过时横幅与冲突详情直接展示内部字段名与图键

- **位置**：[`src/plotlib_gui/wiring.py`](../../../src/plotlib_gui/wiring.py#L600-L601)、[`src/plotlib_gui/panels/figure_window.py`](../../../src/plotlib_gui/panels/figure_window.py#L303-L305)、[`src/plotlib_gui/panels/edit_dialogs.py`](../../../src/plotlib_gui/panels/edit_dialogs.py#L54-L55)
- **现状**：
  - 过时横幅直接将 `batch.page_mismatch.pages`（如 `[1, 2]`，而非页名 `S1, S2`）和 `fields`（如 `['renderer', 'formatters', 'x_unit']`）以逗号拼接；
  - 批次冲突确认框的跳过原因已完整本地化，但字段名仍直接展示 `y2_axis`、`colorbar`、`rows` 等内部键。
- **建议**：非阻塞项，前后端可在收尾或后续润色时补一层页名与字段名本地化映射。

### D6【低 · 前端 · 多窗草稿保护】同批其他编辑窗口的未保存草稿保护

- **位置**：[`src/plotlib_gui/panels/edit_history.py`](../../../src/plotlib_gui/panels/edit_history.py#L27-L53)、[`src/plotlib_gui/wiring.py`](../../../src/plotlib_gui/wiring.py#L606-L620)
- **现状**：后端已在[交付帖](../../collab/threads/2026-12-06.md#d04-backend-wiring-delivery)说明，当前整批共用 `revision`，同批任一修改会直接重填同批其他已开编辑窗口（清掉未应用的草稿）。
- **建议**：非阻塞项，前端可评估给 `EditDialog` 增加 `has_changes()`，后续让接线层照编组工作台做法：无草稿自动刷新，有草稿保留并在提交时由版本校验提示。

---

## 四、总体评价与验收门槛

1. **整体质量认可**：D04 批次/单图双队列架构、候选预检、资源释放、表单双向转换、API 文档登记与测试网均已完整落地且无回归。
2. **建议修完即封板**：由**后端**修复 **D1、D2、D3**，由**前端**修复 **D4**，并各补回归测试；**D5、D6** 视排期决定随本轮一并润色或登记后续改进。
