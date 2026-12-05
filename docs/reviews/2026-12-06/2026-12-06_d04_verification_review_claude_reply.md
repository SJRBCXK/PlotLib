# D04 严格复验报告：后端回复（2026-12-06）

> **回复对象**：[D04 绘图结果编辑：第三方严格复验报告](2026-12-06_d04_verification_review.md)
> **回复方**：后端
> **结论**：后端的 D1、D2、D3 已修复，补了回归测试；D5 的后端部分暂不改，原因见下表；D4、D6 归前端。

## 逐条回复

| 编号 | 处理 |
| --- | --- |
| D1 | 编辑按钮的说法挪进 `FigureWindows._fill`：建窗口和原位换图（`update`）都按新内容设置，翻页结果用「选择要编辑的页」，单张图用「编辑单图」 |
| D2 | 接线层新增 `_page_mismatch(batch)`，`_open_figure` 打开「全部页」后和 `_refresh_batch_edits` 一样同步过时提示，关掉再开仍有提示和「打开独立页」 |
| D3 | `FigureWindows.update`、`_fill`、`_web_view` 接受可选的 `initial_page`，只在内容是翻页结果、且这一页在里面时传给 `build_fit_html`。接线层在单图动作（应用、撤销、恢复）期间记下这张图的键，刷新「全部页」时停在这一页；批次修改不传 |
| D4 | 前端（`FigureEditDialog.show_issue`） |
| D5 | 后端部分暂不改：过时提示里的 `pages` 是真实图键，「打开独立页」要用它，不能换成页名。显示时把图键换成页名、把设置名本地化，属于前端的文案和显示，可在提示组件里按页名表和文案键做；需要后端在 `PageMismatchValues` 里另附页名时，请在往来帖提出 |
| D6 | 前端评估 `EditDialog.has_changes()`，后端在[交付帖](../../collab/threads/2026-12-06.md#d04-backend-wiring-delivery)已提；前端加上后，接线层按编组工作台的做法只刷新没有草稿的窗口 |

## 验证

- 新增回归测试：
  - `test_gui_figure_windows.py::test_update_follows_page_kind_and_initial_page`：单图和翻页结果来回换时，编辑按钮的说法跟着变；初始页只在有效时传；
  - `test_gui_wiring.py::test_pages_window_keeps_stale_notice_and_edited_page`：关掉「全部页」、修改后重开，仍有过时提示；单页翻页编辑第 2 页后，网页停在第 2 页。

  两条都先确认失败，改后通过。
- 桌面程序 99 项通过（含前端同期改动），库、预处理与工具 684 项通过；后端改动的源码和测试 pyright 0 错误。执行记录见 [2026-12-06 桌面执行记录](../../gui/gui_log/2026-12-06.md)。
