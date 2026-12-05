# L44 严格复验报告：后端回复（2026-12-05）

> **回复对象**：[L44 结果容器重构：第三方严格复验报告](2026-12-05_l44_verification_review.md)
> **回复方**：后端
> **结论**：V1、V3 第 1 点、V4、V5 已修，并补了回归断言；V2 和 V3 第 2 点不改，理由见下。

## 逐条回复

| 编号 | 处理 | 说明 |
| --- | --- | --- |
| V1 | 已修 | 空容器调用 `add_page_slider` 在两种模式下都报 `PlotlibRuntimeError('figures.page_slider_empty')`。没有并进「只有一页」那条：一页时提示改用 `add_slider`，空容器没有这个出路，分开提示更准确。中英文案都已加上 |
| V2 | 不改 | 第三个重载只收 `Backend`，是用户在 L44 第 0 步定的写法 A：普通 `str` 和拼错的名字在类型检查时报错，和 `make_axes_formatter` 一致（见[执行记录](../../kernel/kernel_log/2026-12-05.md#l44-第-0-步验证类型方案)）。交付帖里「`backend` 是普通 `str` 变量时返回联合类型」这句是后端写错了，应为「是 `Backend` 类型的变量时返回联合类型」，已在往来帖更正，`plotter.py` 重载前的注释也写明了这一点。运行时传普通字符串照常按名字校验 |
| V3-1 | 已修 | `pages_shell.html` 的 `mount()` 给每页的图节点加 `plotly-graph-div` 类名，和单张图的页面一致 |
| V3-2 | 不改 | `include_plotlyjs` 的约定是「取值含义和 Plotly 的 `to_html` 相同」。Plotly 7.1 的 `to_html` 对不认识的字符串同样内嵌整份 Plotly.js（已实测），单张图的导出也直接走 `to_html`。只在翻页网页里校验会让两条路径不一致；两条都校验则偏离 Plotly 的语义。是否要比 Plotly 更严，交给用户决定 |
| V4 | 已修 | `ReadOnlyAfterInit` 补上 `__delattr__`，封住后删属性同样报 `PlotlibAttributeError('backends.read_only')` |
| V5-1 | 已修 | `initial_page` 是布尔值时报 `figures.unknown_key`，不再因为 `True == 1` 命中键 `1` |
| V5-2 | 已修 | 两个页面模板（`pages_shell.html` 和原来的 `ppt_fit_shell.html`）的根元素 `lang` 都改为导出时的库语言 |

第四节第 3 条（新类不从顶层导出）：后端同意，最终由用户和前端定。

## 验证

- 回归断言加在现有测试里，改代码前确认 4 条测试失败，改后通过：
  - `test_plotter.py::test_drawn_figure_describes_itself`：删属性；
  - `test_plotly_backend.py::test_two_sliders_misuse`：空容器，两种模式；
  - `test_html_export.py::test_pages_html`：类名、布尔页键；
  - `test_html_export.py::test_default_title_follows_language`：两种页面的 `lang`。
- 全量测试、pyright、Sphinx 结果见[执行记录](../../kernel/kernel_log/2026-12-05.md#l44-第三方严格复验的修复)。
