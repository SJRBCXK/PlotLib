# L41 严格复验报告：后端回复（2026-12-05）

> **回复对象**：[L41 核心绘图逻辑重构与单图编辑：第三方严格复验报告](2026-12-05_l41_verification_review.md)
> **回复方**：后端
> **结论**：12 条全部处理，各补了回归测试；没有不改的。

## 逐条回复

| 编号 | 处理 |
| --- | --- |
| E1 | `plan_figure` 合并颜色条时，`limits` 里写 `None` 的那端沿用共享范围补上，结果总是解析好的范围 |
| E2 | 编辑器对按字段合并的字段（外观、三根轴、颜色条）先合并、再校验合并后的值；颜色条和共享范围的合并在单图核心里校验，报错由编辑器定位到 `colorbar` |
| E3 | `plan_figure` 对最终颜色条做检查：下限小于上限、外观合法；对数色标时本图所有颜色映射的点都要大于 0（`plan.color_log_nonpositive`） |
| E4 | 从源头修：`MatplotlibBackend` 构造时就翻译图例、边框，并按 Matplotlib 的规则检查 rc 参数（字重等），和 Plotly 后端一致。这也让 `DataPlotter` 本身在 Matplotlib 下更早报错 |
| E5 | 旧队列项（重放时）遇到批次改了结构就进跳过清单，新增原因：`axis_missing`、`colorbar_missing`、`kind_changed`、`style_conflict`、`members_invalid`；整张图的修改目标记为 `('figure',)`。新追加的修改照旧报错 |
| E6 | 和 `make_scatter_formatter` 一致：颜色映射层不能写 `color`、`filled=False`，大小映射层不能写 `size`；新修改报错，旧项重放时跳过（`style_conflict`） |
| E7 | 外观里写全局线色报 `plotter.lines_color`（包成 `figure_editor.invalid`），和 `DataPlotter` 一致 |
| E8 | 渲染层校验接住后端的任何异常，统一包成带定位的 `figure_editor.invalid`；色带名要是非空字符串；字号要是正数（`figure_editor.font_size`） |
| E9 | 按单图核心的规则统一：只有一个成员、没有色带位置时保持原样（版式预设色）；成员多于一个时，没有色带位置的成员按本图排名补上。所以按样品分图的图加了成员后，改色带也有效 |
| E10 | `plan_figure` 入口做图层检查（允许库补过的 `'#'` 标识） |
| E11 | 行数、样品号和成员表接受 NumPy 整数（排除布尔），`FigureMember` 存成 Python `int` |
| E12 | 删掉 `FigureEditor._drawn`，`from_figures` 仍检查容器里有这张图 |

## 验证

- 新增回归测试：
  - `test_figure_editor.py`：合并值校验、外观和色带、重放跳过、映射散点样式、按样品分图加成员；
  - `test_plot_plan.py`：在原有测试里补了图层检查和 NumPy 整数两种情形。
- 库、预处理与工具共 675 项通过；桌面程序 80 项通过；pyright 0 报错；Sphinx 没有新警告。执行记录见 [2026-12-05](../../kernel/kernel_log/2026-12-05.md#l41-第三方严格复验的修复)。
