# L44 结果容器重构：第三方严格复验报告（2026-12-05）

> **日期**：2026-12-05
> **审阅方**：第三方复核
> **审阅对象**：后端 L44 全部交付改动（[`L44 交付帖`](../../collab/threads/2026-12-05.md#d04-backend-l44-delivery)），涵盖 `pyproject.toml`（`2.0.0`）、`src/plotlib/`（`plotter.py`、`plot_spec.py`、`backends/`、`html_export.py`、`templates/pages_shell.html`、`errors.py`、`messages/`）以及桌面后端 `src/plotlib_gui/`（`records.py`、`session.py`、`translate.py`、`views.py`、`wiring.py`、`figure_windows.py`）
> **状态**：只读复验，未改动任何源码与测试；全部缺陷均已黑盒复现，供后端收口完善。

---

## 执行摘要

L44 的核心重构质量很高：结果容器与 `DataPlotter` 彻底解耦、Plotly 一键一图与单页独立翻页网页模板设计干净、无 Plotly 环境下使用 Matplotlib 的可选依赖隔离实测通过、桌面端 `Batch` / `Session` / `FigureWindows` 迁移平稳、727 项测试与 Pyright 全部零错误通过。

但在严格黑盒边界实测中检出 **3 处中危细节缺陷** 与 **2 处低危边界缺口**（均只需数行即可修复），建议后端在启动 L41 前收口完善；同时需由前端同步完成 `docs/api/` 中 4 处旧示例更新以恢复 `sphinx-build -b doctest`。

---

## 一、自动化门禁与核心契约实测

| 检查项 | 结果 | 详情 |
| --- | --- | --- |
| `pyright src tests` | **通过** | `0 errors, 0 warnings, 0 informations` |
| `pytest`（`QT_QPA_PLATFORM=offscreen`） | **727 passed** | `tests/kernel` + `tests/tools` + `tests/prep` **648 passed**；`tests/gui --capture=sys` **79 passed** |
| `sphinx-build -W --keep-going -b html docs/api docs/api/_build/html` | **通过** | 严格模式零警告 |
| `python docs/api/sync_api.py --check` | **通过** | 版本 `2.0.0`，`__all__` 与 `reference.rst` 一致 |
| `sphinx-build -b doctest docs/api docs/api/_build/doctest` | **4 failed（已知待前端）** | 仅 `plotting.rst`（3 处）与 `quickstart.rst`（1 处）的旧 `.figures` / `pages.layout` 示例，与交付帖清单完全吻合 |
| 库文案目录 `src/plotlib/messages/{zh-CN,en}.json` | **通过** | 均为 `218` 键，完全对齐且严格按字典序排列 |
| 无 Plotly 环境隔离 | **通过** | 子进程通过 `sys.meta_path` 拦截 `plotly` 导入后，`import plotlib`、`DataPlotter(ds).plot()`、`figs.close()` 全部正常且未加载 `plotly` |
| L44 核心契约黑盒测试 | **通过** | 同一 plotter 复用画两次互不覆盖、`formatters` 浅拷贝隔离、异构页在 `single` 模式通过而在 `cumulative` 模式精确报 `figures.page_mismatch`（定位页键 `1`）、累积模式 `initial_page=2` 不修改原合成图 `pages.fig` |

---

## 二、检出问题清单（均已实际复现）

| 编号 | 级别 | 位置 | 主题 | 建议改法 |
| --- | --- | --- | --- | --- |
| V1 | **中** | [`plotly_backend.py`](../../../src/plotlib/backends/plotly_backend.py#L204-L217) | `PlotlyFigures.add_page_slider()` 漏判空容器（`len == 0`） | 改为 `if len(self) < 2:`，统一报 `PlotlibRuntimeError` |
| V2 | **中** | [`plotter.py`](../../../src/plotlib/plotter.py#L150-L169) | `DataPlotter.__init__` 第 3 条重载只收 `Backend`，拒绝普通 `str` 变量 | 第 3 条重载改为 `backend: str = ...`，与实现签名和交付帖口径一致 |
| V3 | **中** | [`pages_shell.html`](../../../src/plotlib/templates/pages_shell.html#L153-L157)、[`html_export.py`](../../../src/plotlib/html_export.py#L214-L229) | 单页翻页模板缺 `.plotly-graph-div` 类名；`_plotlyjs_tag` 对非法字符串静默内嵌 4.8 MB 脚本 | `mount()` 加 `div.className = "plotly-graph-div"`；`_plotlyjs_tag` 校验非法字符串参数 |
| V4 | **低** | [`backends/__init__.py`](../../../src/plotlib/backends/__init__.py#L15-L33) | `ReadOnlyAfterInit` 未重写 `__delattr__`，`del backend.cmap_name` 可绕过只读保护 | 补 `__delattr__`，同样抛 `PlotlibAttributeError('backends.read_only', name=name)` |
| V5 | **低** | [`html_export.py`](../../../src/plotlib/html_export.py#L184-L190)、[`pages_shell.html`](../../../src/plotlib/templates/pages_shell.html#L12) | `initial_page=True` 隐式命中键 `1`；单页模板硬编码 `<html lang="zh-CN">` | `_page_index` 拦截 `bool`；模板根 `lang` 按当前库语言动态填入 |

---

## 三、逐条详情与复现证据

### V1【中 · 边界崩溃】`PlotlyFigures.add_page_slider()` 漏判空容器

- **位置**：[`src/plotlib/backends/plotly_backend.py`](../../../src/plotlib/backends/plotly_backend.py#L204-L217)
- **现状**：第 204 行仅判断 `if len(self) == 1:`（对比 `add_slider` 第 150 行是 `if len(self) != 1:`）。
- **复现**：
  - `PlotlyFigures({}).add_page_slider('single')` 静默返回空的 `PlotlyPages(keys=(), labels=(), mode='single', figures=(), fig=None)`，随后传入 `build_fit_html` 或桌面 `_first_figure` 时崩 `IndexError`；
  - `PlotlyFigures({}).add_page_slider('cumulative')` 在第 217 行 `first = pages[0]` 直接抛裸 **`IndexError: list index out of range`**。
- **建议**：改为 `if len(self) < 2:`（并视需要明确 0 页与 1 页的提示信息或统一报 `PlotlibRuntimeError`）。

### V2【中 · 类型重载与口径脱节】`DataPlotter.__init__` 第 3 条重载拒绝普通 `str` 变量

- **位置**：[`src/plotlib/plotter.py`](../../../src/plotlib/plotter.py#L150-L169)
- **现状**：交付帖与实现签名（第 187 行 `backend: str = 'matplotlib'`）均说明「`backend` 是普通 `str` 变量时，返回类型是两种容器的联合」，但第 3 条 `@overload` 第 168 行写成 `backend: Backend = ...`（即 `Literal['matplotlib', 'plotly']`）。
- **复现**：独立脚本中执行 `def check(ds: DataSet, plain_str: str): DataPlotter(ds, backend=plain_str)`，Pyright 返回退出码 `1` 并报 2 个类型错误（`str` 不可分配给 `Backend`）。
- **建议**：将第 3 条重载的 `backend` 参数类型改为 `str`，即可同时兼容字面量、`Backend` 变量和普通 `str` 变量。

### V3【中 · 导出契约与参数校验】`pages_shell.html` 缺 `.plotly-graph-div`，`_plotlyjs_tag` 吞掉拼错字符串

- **位置**：[`src/plotlib/templates/pages_shell.html`](../../../src/plotlib/templates/pages_shell.html#L153-L157)、[`src/plotlib/html_export.py`](../../../src/plotlib/html_export.py#L214-L229)
- **复现**：
  1. [`html_export.py`](../../../src/plotlib/html_export.py#L286) 文档明确承诺 *"面板脚本可通过 `.plotly-graph-div` 选择图形"*。单图与累积模式走 `fig.to_html()` 会生成 `class="plotly-graph-div"`，但 `pages_shell.html` 的 `mount()` 创建的是裸 `<div>`，实测导出的单页翻页 HTML 中不含 `plotly-graph-div`，导致带 `side_html` 的交互脚本找不到图形节点。
  2. `build_fit_html(pages_single, include_plotlyjs="bogus_option")` 因非空字符串为真值，直接落入 `if include_plotlyjs:` 静默内嵌了 **4,829,221 字节** 的完整 `plotly.js`。
- **建议**：
  1. 在 `pages_shell.html` 的 `mount()` 中补一行 `div.className = "plotly-graph-div"`。
  2. 在 `_plotlyjs_tag` 中对未识别的非 `.js` 字符串显式抛出 `PlotlibValueError`（仅接受 `bool`、`'cdn'`、`'directory'` 或以 `.js` 结尾的脚本地址），避免拼错参数时静默产出近 5 MB HTML。

### V4【低 · 只读防线补全】`ReadOnlyAfterInit` 未重写 `__delattr__`

- **位置**：[`src/plotlib/backends/__init__.py`](../../../src/plotlib/backends/__init__.py#L15-L33)
- **复现**：`p.backend.cmap_name = 'viridis'` 正确抛出 `PlotlibAttributeError`，但 `del p.backend.cmap_name` 直接成功删除了已封印后端的属性。
- **建议**：补充 `__delattr__`，在 `self._sealed` 为真时同样抛出 `PlotlibAttributeError('backends.read_only', name=name)`。

### V5【低 · 细微边界】`initial_page` 布尔隐式匹配与模板 `lang` 属性

- **复现**：
  1. `pages.keys == (0, 1, 2)` 时，`build_fit_html(pages, initial_page=True)` 因 Python 中 `True == 1` 静默命中了键 `1`（[`_page_index`](../../../src/plotlib/html_export.py#L184-L190) 可增加 `isinstance(initial_page, bool)` 排除，避免 `bool` 混充整型图键）。
  2. 切换 `set_language('en')` 后，翻页条文案已正确输出 `Page {current} of {total}`，但 [`pages_shell.html`](../../../src/plotlib/templates/pages_shell.html#L12) 根元素仍硬编码 `<html lang="zh-CN">`（与原 `ppt_fit_shell.html` 一致；可按当前语言动态填入）。

---

## 四、监工结论与附议

1. **后端收口**：修完 **V1–V4**（外加 V5 顺手处理）并补齐对应回归测试后，后端 L44 即可完全闭环签收，放心进入 L41。
2. **前端配套**：需尽快按交付帖更新 `docs/api/plotting.rst`、`quickstart.rst`、`reference.rst` 中的 4 处旧示例，使 `sphinx-build -b doctest` 恢复全绿。
3. **关于顶层导出（回应交付帖待定项）**：赞同后端建议——`PlotlyFigures` 与 `PlotlyPages` **不要**从 `plotlib` 顶层导出，以守住「未安装 Plotly 时仍可正常导入并使用 Matplotlib」的零依赖底线；文档参考页按完整模块路径登记即可。
