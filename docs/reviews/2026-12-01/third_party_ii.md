# PlotLib 第三方完整代码审阅（II）

> 2026-12-01 · 审查对象为 `9e5849c` 及当前工作树下的全部源码（[`src/plotlib/`](../../../src/plotlib/__init__.py) 约 6,100 行、[`src/plotlib_gui/`](../../../src/plotlib_gui/__main__.py) 约 5,600 行），并对照 [`CLAUDE.md`](../../../CLAUDE.md)、[`pyproject.toml`](../../../pyproject.toml) 与前序审查记录 [`ThirdPary_review.md`](../2026-11-20/third_party.md)。
>
> 本文从**宏观架构结论**入手，再逐层深入到**库内核与桌面程序的微观代码级缺陷**，所有微观缺陷均已在只读环境中对照源码或实际运行复现。本次审阅仅产出报告，未修改任何源码。

## 执行摘要

PlotLib 在「规划与渲染解耦（`plan.py` → `plot_spec.py` ← `backends/`）」「样式层级合并（`StyleLayer.updated`）」「桌面端 `Session` 不导入 Qt、先算再提交再通知」这三条主干设计上已经非常扎实。

但在完整通读两套代码后，当前工程的核心风险不再是单个模块能不能跑通，而是**架构边界上的几处结构性摩擦**，以及由它们派生出的一批**边界校验漏网、状态未回滚与 Qt 交互缺陷**：

1. **库内核侧**：双后端细节倒灌进了顶层公共模块（`style.py`、`formatters.py`）；数据处理层与绘图层存在明显的“两代 API”断层；`MatplotlibBackend` 绑定 `pyplot` 全局状态机导致桌面嵌入不得不使用导入期副作用和私有属性 hack；Plotly 多页合图共享坐标轴的模型将在未来单图覆盖（`FigureOverride`）时遇到硬冲突。
2. **桌面程序侧**：Schema、默认值、业务规则与后端能力矩阵在库、GUI 后端、GUI 前端之间存在三到四重重复；导入与绘图在 Qt 主线程同步阻塞；结果树高频全量重建；`Wiring` 正向单一上帝协调器膨胀；部分对话框在校验前提前销毁窗口或误用 `QSignalBlocker(self)`。
3. **跨层演进侧**：工程持久化（`BatchRecipe`）和单图覆盖（`FigureOverride`）尚未在库接口层建立稳定的序列化与单图样式落点；国际化在库异常边界处断裂；`requires-python >= 3.14` 门槛偏高且预览脚手架混入发行包。

---

## 一、宏观架构审阅

### 宏观问题总览

| 编号 | 层面 | 问题主题 | 核心影响 | 建议处理时机 |
| --- | --- | --- | --- | --- |
| M1 | 库内核 | 双后端逻辑回流公共层，`formatters` 提前绑定后端 | 公共层膨胀、换后端易错、GUI 被迫另造请求层 | 架构演进优先 |
| M2 | 库内核 | 处理层与绘图层存在代际断层（状态机、命名、异常体系） | 封装泄漏、无法区分业务错误与程序缺陷 | 规划至下个内核小版本 |
| M3 | 库内核 | `MatplotlibBackend` 绑定 `pyplot` 全局状态机 | GUI 被迫用导入副作用与私有属性 hack，存在内存泄漏风险 | 中期高收益重构 |
| M4 | 库内核 | 双后端“多页模型”与“多图层能力”不对称 | 冲击未来 `FigureOverride` 与多样品叠层科研需求 | **落地单图覆盖前必决** |
| M5 | 桌面程序 | Schema、默认值、校验规则与样式词表多重重复 | 每次扩展能力需改 4～5 处，规则易漂移 | 接入新功能前收拢 |
| M6 | 桌面程序 | 主线程同步阻塞、高频整树重建与 WebEngine 生命周期 | 大数据导入/绘图假死、点击切窗闪烁、隐藏页占内存 | 随性能与稳定性打磨 |
| M7 | 桌面程序 | `Wiring` 单点膨胀风险与未闭合的状态边界 | 后续 6 块功能接入后维护成本陡增 | **接入剩余功能前拆分** |
| M8 | 桌面程序 | 工作台居中限宽容器（`maxWidth=1280`）的桌面端取舍 | 大屏下 MDI 多图平铺空间被白边挤压 | 产品体验确认 |
| M9 | 跨层演进 | 工程持久化与 `FigureOverride` 缺少稳定契约 | 工程读写与重画容易被迫写脆弱兼容代码 | **G5 导出/工程前必决** |
| M10 | 跨层演进 | 国际化在库异常边界断裂 | 英文界面下出现“英文外框 + 中文库报错” | 明确产品预期 |
| M11 | 工程打包 | `requires-python >= 3.14`、预览代码入包、`tkinter` 残留 | 限制科学计算用户安装，发行包职责不够纯粹 | 择机清理 |

> 说明：`DataSet` 平行列表设计在 [`CLAUDE.md`](../../../CLAUDE.md#L39) 中已明确作为有意设计保留，本文不对其提出合并建议。

---

### （一）库内核（`src/plotlib/`）的宏观问题

#### M1. 依赖方向回流：双后端逻辑倒灌进了公共层

[`CLAUDE.md`](../../../CLAUDE.md#L36) 给出的目标是 `DataPlotter → plan.py → plot_spec.py ← backends/`（后端单向依赖约定），但当前实现形成了公共层与后端之间的网状耦合：

- [`src/plotlib/style.py`](../../../src/plotlib/style.py) 全文 1,172 行（全库最大单文件），混合了三类本应分离的职责：
  1. 后端无关的值校验（`check_color`、`check_linestyle` 等）；
  2. Matplotlib 与 Plotly 的全部原生参数翻译（`translate_*`）；
  3. 渲染期 monkey-patch 到原生图形对象上的运行期状态钩子（`_FILL_ATTR = '_plotlib_fill'`、`_MAPPED_ATTR = '_plotlib_mapped'`、[`log_colorbar_ticks`](../../../src/plotlib/style.py#L653)、[`is_line_marker`](../../../src/plotlib/style.py#L598)），并在模块顶层无条件导入 `matplotlib.colors` 与 `matplotlib.markers`（[style.py#L32-L33](../../../src/plotlib/style.py#L32-L33)）。
- [`src/plotlib/formatters.py`](../../../src/plotlib/formatters.py#L56-L66) 位于核心层，却直接导入了 `backends.matplotlib_styles` 和 `backends.plotly_styles`，每个工厂内部都是 `if backend == "matplotlib": ... else: ...` 分支，还直接操作 Plotly 后端挂在 trace 上的私有属性 `trace._plotlib_errors`（[formatters.py#L486](../../../src/plotlib/formatters.py#L486)）。
- **设计上的直接后果**：`make_*_formatter(..., backend=...)` 要求调用方在构造回调时提前绑定后端字符串，而 `DataPlotter(..., backend=...)` 又绑定一次。用户切后端时一旦漏改其中一个，运行时才会以签名不匹配的方式崩溃；连自家 GUI 也不得不在 [`requests.py`](../../../src/plotlib_gui/requests.py#L80-L82) 里把 `x_axis`/`y_axis`/`y2_axis` 存成后端无关的 `AxisStyle`，再由 [`translate.py`](../../../src/plotlib_gui/translate.py#L37-L40) 临时转成回调。

**宏观建议**：将 `style.py` 拆为「纯校验 + 词表（公共层）」与「各后端翻译器（下沉到 `backends/`）」；让 `DataPlotter` / `AxesFormatter` 接受后端无关的声明式样式对象（`AxisStyle`/`LineStyle`/`ScatterStyle`/`BarStyle`/`LegendStyle`），由所选后端在渲染时统一解释，`custom` 回调则保持为明确的原生逃生舱。

#### M2. 数据处理层与绘图层存在“代际断层”

对比 [`dataset.py`](../../../src/plotlib/dataset.py)、[`processor.py`](../../../src/plotlib/processor.py)、[`group.py`](../../../src/plotlib/group.py) 与后期完成的 [`plot_spec.py`](../../../src/plotlib/plot_spec.py)、[`plan.py`](../../../src/plotlib/plan.py)、[`plotter.py`](../../../src/plotlib/plotter.py)，两部分在范式上明显脱节：

- **可变状态机 vs 冻结纯数据**：绘图层采用冻结 dataclass 和无副作用规划函数；处理层则大量采用隐式可变状态（`DataTransformer` 默认 `extended=True` 静默累积 `self.result_dataset`；`DataProcessLayer.by` 依赖易碎的 `called_select` 标志位；[`DataSet.form_array`](../../../src/plotlib/dataset.py#L641) 与 [`columns_to_dataset`](../../../src/plotlib/dataset.py#L546) 以实例方法形式承担工厂职责）。
- **封装泄漏**：[`Group`](../../../src/plotlib/group.py#L122-L124) 明确与调用方共享内层分组字典并原地修改 `num`，导致外部修改原字典即可绕过 `Group` 校验；GUI 的 [`Session.add_group`](../../../src/plotlib_gui/session.py#L148-L149) 只能靠 `copy.deepcopy` 自我防御。
- **命名与异常体系不统一**：公开接口混杂 `expandata`、`Selected_data`、`Norm`/`Reduce`（首字母大写）与 `apply`（小写），且参数拼写错误 `indicies`（[processor.py#L643](../../../src/plotlib/processor.py#L643)）已固化为公开参数名。异常方面，同样是“缺少样品/通道/校验失败”，[`dataset.py`](../../../src/plotlib/dataset.py#L426) 与 [`plan.py` 曲线侧](../../../src/plotlib/plan.py#L166) 抛 `RuntimeError`，而 [`group.py`](../../../src/plotlib/group.py#L82) 与 [`plan.py` 柱状图侧](../../../src/plotlib/plan.py#L717) 抛 `ValueError`。缺乏统一的库异常基类（如 `PlotLibError`）让上层无法区分“预期内的数据/参数错误”与“内部 Bug”。

#### M3. `MatplotlibBackend` 绑定 `pyplot` 全局状态机，带来嵌入式集成摩擦

[`matplotlib_backend.py`](../../../src/plotlib/backends/matplotlib_backend.py#L122-L148) 通过 `plt.subplots()`、`plt.rc_context()` 和 `plt.close()` 建图与管理生命周期，而非纯面向对象的 `matplotlib.figure.Figure` + `FigureCanvasAgg`。这直接把复杂度转嫁给了所有非脚本宿主（首先是 `plotlib_gui`）：

- [`figure_windows.py`](../../../src/plotlib_gui/figure_windows.py#L17-L20) 必须在模块顶层执行全局副作用 `matplotlib.use('Agg')`，严格依赖导入顺序；
- 图窗打开时必须把 `Figure` 强行改挂到 `ScaledCanvas(FigureCanvasQTAgg)`，关闭时再手动 [`restore()`](../../../src/plotlib_gui/figure_windows.py#L70-L80) 挂回 `FigureCanvasAgg`，并读写 Matplotlib 内部私有字段 `figure._original_dpi`（[figure_windows.py#L61](../../../src/plotlib_gui/figure_windows.py#L61)）；
- `pyplot` 全局 `Gcf` 会强引用所有未 `plt.close()` 的图，导致调用方忘记释放即发生内存泄漏；同时 `plt.rc_context` 在 `draw()` 返回时即退出，任何延迟到 `savefig()` 或画布绘制阶段才读取 `rcParams` 的属性（如默认保存 DPI、mathtext 字体集）都可能与建图时不一致。

#### M4. 双后端“多页模型”与“多图层能力”的结构性不对称

- **多页模型分裂**：Matplotlib 为每张 `FigureSpec` 生成独立 `Figure`；Plotly 的 [`draw_pages`](../../../src/plotlib/backends/plotly_backend.py#L119-L198) 将多张图合入同一个 `go.Figure`，并规定「各页共用坐标轴、单位、版式和负对数设置」。这已经迫使 GUI 在 [`views.py`](../../../src/plotlib_gui/views.py#L186-L189) 中把两套后端的结果目录裂成两种键模型（Matplotlib 按 `key`，Plotly 特判成 `None -> 全部页`）。更严重的是，[`records.py`](../../../src/plotlib_gui/records.py#L58-L77) 已规划「单张图坐标轴覆盖（`FigureOverride`）」，而 Plotly 单 Figure 多页模式**在结构上无法表达“不同页拥有不同坐标轴范围/刻度类型”**。
- **多图层能力受限**：[`plan.py`](../../../src/plotlib/plan.py#L367-L369) 将多图层硬性限定在 `by='sample'`，多样品同图叠画实测点+拟合线、或多组双 Y 轴对比均被阻断。

---

### （二）桌面程序（`src/plotlib_gui/`）的宏观问题

#### M5. Schema、默认值、校验规则与样式词表存在多重重复

目前同一套绘图配置与约束被镜像成了四层：

1. 库内核：[`plot_spec.py`](../../../src/plotlib/plot_spec.py) 的 dataclass 与 [`plan.py`](../../../src/plotlib/plan.py) / [`style.py`](../../../src/plotlib/style.py) 的规则；
2. GUI 后端：[`requests.py`](../../../src/plotlib_gui/requests.py) 与 [`forms.py`](../../../src/plotlib_gui/forms.py) 的双向转换；
3. GUI 接口契约：[`view_types.py`](../../../src/plotlib_gui/view_types.py) 的 18 个 `TypedDict`；
4. 前端表单控件：[`curve_plot_form.py`](../../../src/plotlib_gui/panels/curve_plot_form.py)、[`bar_plot_form.py`](../../../src/plotlib_gui/panels/bar_plot_form.py)、[`plot_style_dialog.py`](../../../src/plotlib_gui/panels/plot_style_dialog.py)、[`group_editor.py`](../../../src/plotlib_gui/panels/group_editor.py)。

具体表现出的漂移风险：

- **业务规则在前端复写**：例如 `len(layers) <= 1 or by == "sample"`（[curve_plot_form.py#L587](../../../src/plotlib_gui/panels/curve_plot_form.py#L587)）、柱状图维度互斥与误差棒需配均值（[bar_plot_form.py#L557-L562](../../../src/plotlib_gui/panels/bar_plot_form.py#L557-L562)）、Plotly 不支持字段列表与读值静默裁剪（[plot_style_dialog.py#L48](../../../src/plotlib_gui/panels/plot_style_dialog.py#L48)、[plot_style_dialog.py#L458-L466](../../../src/plotlib_gui/panels/plot_style_dialog.py#L458-L466)）。
- **默认值“唯一源头”在前端失效**：[`requests.py`](../../../src/plotlib_gui/requests.py#L26-L36) 刻意通过 `_lib_default` 从库签名取默认值，但 [`curve_plot_form.py`](../../../src/plotlib_gui/panels/curve_plot_form.py#L44)（`_SIZE_DEFAULTS = (4, 16)`、`default_layer` 的 `x=None, y=None`）和 [`bar_plot_form.py`](../../../src/plotlib_gui/panels/bar_plot_form.py#L335)（`_DEFAULT_WIDTH = 0.8`、`channels=[1]`）仍各自硬编码了第二套默认值。
- **样式标签映射散落 4 处**：线型/标记/纹理的 i18n 键表分别重复定义在 [`group_editor.py`](../../../src/plotlib_gui/panels/group_editor.py#L40-L48)、[`bar_plot_form.py`](../../../src/plotlib_gui/panels/bar_plot_form.py#L181-L184)、[`plot_style_dialog.py`](../../../src/plotlib_gui/panels/plot_style_dialog.py#L34-L47) 与 [`form_fields.py`](../../../src/plotlib_gui/panels/form_fields.py#L96-L109)。

#### M6. 主线程同步阻塞、高频整树重建与资源生命周期风险

- **同步阻塞 UI 线程**：[`wiring.py`](../../../src/plotlib_gui/wiring.py#L180-L185) 的文件读取（如大 Excel 表）和 [`_plot`](../../../src/plotlib_gui/wiring.py#L344-L360) 的统计与渲染全部运行在 Qt 主线程。`_plot` 虽然设置了 `status.set_busy(True)` 和 `WaitCursor`，但主线程立刻同步阻塞，事件循环来不及刷新界面，用户往往看不到忙碌提示且窗口假死。
- **切窗即全量重建结果树**：[`wiring.py`](../../../src/plotlib_gui/wiring.py#L105) 将 `FigureWindows.changed` 直接连到 `_refresh_results`，而 [`ResultTree.set_results`](../../../src/plotlib_gui/panels/catalog.py#L334-L379) 每次都 `clear()` 后全量销毁并重建所有树节点。哪怕用户在 MDI 区只是点一下切换当前激活图窗，整个结果树都会重建一遍。
- **内存与 WebEngine 生命周期**：`Session.batches` 永久持有所有未删除批次的完整图形对象；`WINDOW_LIMIT = 20` 不计入隐藏窗口（[figure_windows.py#L38](../../../src/plotlib_gui/figure_windows.py#L38)），隐藏的 `QWebEngineView` 会持续占用 Chromium 渲染进程内存；同时关窗时在 [`_forget`](../../../src/plotlib_gui/figure_windows.py#L228-L229) 中立即删除本地临时 HTML 文件，与 `QWebEngineView` 的异步加载存在潜在竞态。

#### M7. `Wiring` 的单点协调器膨胀风险

[`wiring.py`](../../../src/plotlib_gui/wiring.py) 当前已达 429 行，但代码里已经能看到大量尚未接入的预留入口：

- [`main_window.py`](../../../src/plotlib_gui/main_window.py#L27-L35)：工程打开/保存/另存、导出、分组配置保存/加载；
- [`catalog.py`](../../../src/plotlib_gui/panels/catalog.py#L302) 与 [`file_dialogs.py`](../../../src/plotlib_gui/panels/file_dialogs.py#L115)：`ResultTree.export_requested` 与 `ExportDialog`；
- [`data_views.py`](../../../src/plotlib_gui/panels/data_views.py#L276)：`SampleTable`（目前仅在预览脚手架中使用）；
- [`records.py`](../../../src/plotlib_gui/records.py#L27-L63)：`DerivedSource`（数据处理派生）与 `FigureOverride`（单图覆盖）；
- [`session.py`](../../../src/plotlib_gui/session.py#L127-L143)：`rename_dataset`、`delete_dataset` 与无人监听的 `'request'` 话题。

若上述 6 块功能全部继续塞进单一 `Wiring` 类与 4 个极粗粒度的无退订 `Session` 话题，接线层很快会超过千行并变成高回归风险单点。建议在接入下一批功能前，先按领域拆出小型协调器（如数据集/预览、分组、绘图/表单、结果/导出、工程持久化）。

#### M8. 工作台“网页式限宽容器”布局取舍

[`main_window.py`](../../../src/plotlib_gui/main_window.py#L156-L163) 对中央工作台 `stage` 设置了 `setMaximumWidth(1280)` 并两侧 `addStretch()` 居中。对文档型网页这是常见版式，但对以 `QMdiArea` 为核心、需要平铺对比多张高分辨率科研图的桌面工作台而言，在 1920/2K/4K 屏上会让大片屏幕沦为空白留边，挤压图窗显示空间。该取舍值得结合真实多图对比场景再审视。

---

### （三）跨层演进与工程打包的宏观问题

#### M9. 工程持久化与 `FigureOverride` 的契约缺口

- **`BatchRecipe` 序列化缺乏稳定边界**：[`records.py`](../../../src/plotlib_gui/records.py#L67-L78) 将 `BatchRecipe` 定位为写入工程文件的持久化载荷，但它直接嵌套了库内部 dataclass、允许 `Callable` 的 `BarRequest.reduce` 以及自由字典 `groups_config`，缺乏版本化 Schema 与显式编解码层。
- **反射库签名的脆弱性**：[`requests.py`](../../../src/plotlib_gui/requests.py#L26-L36) 通过 `inspect.signature` 反射 `DataPlotter.__init__`/`plot`/`plot_bars` 的参数默认值。一旦库重构参数签名（例如改用 `Appearance` 聚合参数或关键字转发），GUI 在 **import 阶段**就会崩溃。由库显式导出一份默认值常量比反射函数签名稳健得多。
- **`FigureOverride` 缺少库侧落点**：[`DataPlotter.plot`](../../../src/plotlib/plotter.py#L307-L315) 的 `formatters` 作用在整批所有图上，目前没有按 `FigureSpec.key` 差异化应用轴样式的公开通道；叠加 M4 的 Plotly 多页共享轴限制，未来落地双击调轴与工程重画时会遇到架构卡口。

#### M10. 国际化在库异常边界处断裂

GUI 维护了完整的中英文目录（[`src/plotlib_gui/i18n/`](../../../src/plotlib_gui/i18n/__init__.py)），但 `plotlib` 所有报错文案均硬编码为简体中文，且 [`wiring.py`](../../../src/plotlib_gui/wiring.py#L390) 将异常原文直接拼进界面提示。在 `--language en` 下触发导入或绘图失败时，用户会看到英文标题包裹中文报错。需在宏观上决定：是明确接受该行为，还是后续为库异常引入结构化错误码。

#### M11. Python 版本门槛与发行包边界

- **版本门槛偏高**：[`pyproject.toml`](../../../pyproject.toml#L9) 声明 `requires-python = ">=3.14"`，注释显示核心动因仅为类内免引号自引用标注（PEP 649）。在科学计算与 Qt 生态中，Python 3.12/3.13 仍是主力环境，仅为了省去 `from __future__ import annotations` 而将门槛锁死在 3.14 的收益成本比偏低（PEP 695 `type` 与泛型函数语法只需 `>=3.12`）。
- **预览脚本混入运行时包**：[`_preview_all_windows.py`](../../../src/plotlib_gui/_preview_all_windows.py)、[`panels/gallery.py`](../../../src/plotlib_gui/panels/gallery.py) 与 [`theme/preview_theme.py`](../../../src/plotlib_gui/theme/preview_theme.py) 位于 `src/plotlib_gui/` 下，会随 wheel 一起分发给最终用户。
- **纯数据加载器残留 `tkinter` 弹窗**：[`dataloader.py`](../../../src/plotlib/dataloader.py#L82-L116) 内置了 `tkinter` 文件选择对话框，使核心数据层混入了交互 UI 职责。

---

## 二、深入微观层面：`src/plotlib` 代码级问题与边界缺陷

以下问题均按源码位置定位，并通过只读 Python 复现确认。

### 高优先级（正确性、数据完整性、可视化失真）

#### K1. `_NegativeFormatter` 在对数轴空白刻度处渲染出大量孤立负号 `"-"`

- **位置**：[`src/plotlib/backends/matplotlib_backend.py#L526-L530`](../../../src/plotlib/backends/matplotlib_backend.py#L526-L530)
- **现象与复现**：对数轴上 `_negate_values()` 为 `False`，`__call__` 无条件返回 `f"-{self.inner(x, pos)}"`。当内层格式器（如 Matplotlib 默认的 `LogFormatterSciNotation()` 在隐藏部分次刻度标签时）返回空字符串 `""`，包装器会输出 `"-"`。在 `1e-2`～`1e6` 对数范围、对次刻度使用默认 `LogFormatterSciNotation()` 且 `neglog_y=True` 时，实际渲染出 **104 个孤立的 `"-"` 标签**。
- **建议**：先取 `text = self.inner(x, pos)`，若 `not text` 直接返回 `""`，再拼接负号。

#### K2. `check_linestyle` 与 `check_axis_style` 漏检 `inf` / `nan`

- **位置**：[`src/plotlib/style.py#L138`](../../../src/plotlib/style.py#L138)、[`src/plotlib/style.py#L845-L853`](../../../src/plotlib/style.py#L845-L853)
- **现象与复现**：`_check_positive` 正确使用了 `math.isfinite`，但以下三处遗漏：
  1. `check_linestyle((1, float('inf')))` 因 `inf > 0` 为真而**通过校验**（Plotly 会翻译成 `'2px,infpx'`，Matplotlib 渲染异常）；
  2. `check_axis_style(AxisStyle(limits=(float('-inf'), float('nan'))), 'matplotlib')` **通过校验**；
  3. `check_axis_style(AxisStyle(scaler=float('nan')), 'matplotlib')`（及 `inf`）**通过校验**。
- **建议**：对虚线段长、坐标轴 `limits` 非空端点与 `scaler` 统一增加 `math.isfinite` 检查。

#### K3. `Group` 批量校验失败时已原地污染调用方输入字典

- **位置**：[`src/plotlib/group.py#L95`](../../../src/plotlib/group.py#L95)、[`src/plotlib/group.py#L173-L176`](../../../src/plotlib/group.py#L173-L176)
- **现象与复现**：传入 `raw = {'A': {'num': range(2)}, 'B': {'num': []}}` 调用 `Group(ds, raw)`（或 `groups.add(raw)`），尽管因 `'B'` 无效抛出 `ValueError`，但调用方 `raw['A']['num']` 已被原地改写为 `[0, 1]`（类型为 `list` 而非原来的 `range`）。
- **建议**：`_check_group` 先构造新字典副本再写入规范化后的 `num`，不要原地修改调用方传入的字典，同时也可顺带消除 M2 中外部修改原字典绕过校验的封装漏洞。

#### K4. `DataTransformer` 累加失败时状态未完整回滚

- **位置**：[`src/plotlib/processor.py#L714-L715`](../../../src/plotlib/processor.py#L714-L715)、[`src/plotlib/processor.py#L781-L782`](../../../src/plotlib/processor.py#L781-L782)、[`src/plotlib/processor.py#L1045-L1047`](../../../src/plotlib/processor.py#L1045-L1047)
- **现象与复现**：`_auto_sample_idx` 在 `_cal_pipe` 阶段就自增了 `self._next_new_sample` 和 `self.num_samples`。随后如果 `self.result_dataset.expandata(local_dataset)` 因通道单位冲突抛出 `RuntimeError`，复现可见 `(self._next_new_sample, self.num_samples)` 已从 `(1, 1)` 泄漏变为 `(2, 2)`，违反「失败不改状态」约定。
- **建议**：仅在 `expandata` 成功提交后再推进 `_next_new_sample` 和 `num_samples`。

#### K5. `Column._set_checked` 仅捕获 `RuntimeError`，非哈希/非法类型赋值不回滚

- **位置**：[`src/plotlib/dataset.py#L86-L99`](../../../src/plotlib/dataset.py#L86-L99)
- **现象**：`_set_checked` 只写 `except RuntimeError:`。若执行 `dataset.column[0].sample_idx = [1]`，`_get_channel_idx` 在 `counter.get(g, 0)` 处抛出 `TypeError: unhashable type: 'list'`，绕过回滚逻辑，导致 `dataset.sample_idx[0]` 永久残留非法值 `[1]`。
- **建议**：回滚应捕获 `Exception`（或校验前先验证合法类型）。

### 中优先级（边界输入崩溃、契约与文档不符）

#### K6. `Group` 与 `DataProcessLayer` 未排除 `bool`（`bool` 是 `int`/`Integral` 子类）

- **位置**：[`src/plotlib/group.py#L58-L64`](../../../src/plotlib/group.py#L58-L64)、[`src/plotlib/processor.py#L162`](../../../src/plotlib/processor.py#L162)、[`#L198`](../../../src/plotlib/processor.py#L198)、[`#L204`](../../../src/plotlib/processor.py#L204)、[`#L875`](../../../src/plotlib/processor.py#L875)、[`#L971`](../../../src/plotlib/processor.py#L971)
- **现象与复现**：`Group(ds, {'A': {'num': [False, True]}})` 通过校验并被静默转为 `[0, 1]`；`DataProcessLayer(ds).select('samples', [True])` 静默选中样品 `1`。而 `style.py` 与 `plan.py` 均显式排除了 `bool`，库内约束不一致。
- **建议**：统一用辅助函数拦截 `isinstance(x, bool)`。

#### K7. `DataSet.columns_to_dataset` 与 `DataTransformer._resolve_input_data` 不支持跨数据集不同行数拼接

- **位置**：[`src/plotlib/dataset.py#L564`](../../../src/plotlib/dataset.py#L564)、[`src/plotlib/processor.py#L959`](../../../src/plotlib/processor.py#L959)
- **现象与复现**：`columns_to_dataset` 文档明确说明“要添加的列，可来自其他数据集”，但实现直接调用 `np.column_stack([col.data for col in columns])`；当两列分别来自 2 行和 3 行的数据集时直接抛 NumPy 维度异常 `ValueError`，未像 `expandata` 那样末尾补 `NaN`（也未先对来源数据集调用 `ensure_updated()`）。`DataTransformer._resolve_input_data` 传入跨数据集不同行数的 `column` 时同理崩溃（而 `Reduce` 第 848 行专门做了兼容）。

#### K8. `DataTransformer.Norm(order=0)` 缺少参数校验

- **位置**：[`src/plotlib/processor.py#L341-L361`](../../../src/plotlib/processor.py#L341-L361)、[`#L726-L770`](../../../src/plotlib/processor.py#L726-L770)
- **现象与复现**：文档声明 `order` 为“非零整数阶数”，但入口未校验，`DataTransformer(ds).Norm(order=0)` 直接在 `1 / order` 抛出原始 `ZeroDivisionError`。

#### K9. `Dataloader._to_dataset` 遇到空表格抛原始 NumPy 异常

- **位置**：[`src/plotlib/dataloader.py#L190-L213`](../../../src/plotlib/dataloader.py#L190-L213)
- **现象与复现**：对 0 列空表（如空 Excel sheet），`0 % columns_per_sample == 0` 绕过整除校验，执行到 `np.hstack([])` 抛出 `ValueError: need at least one array to concatenate`；对 0 行有列表则在 `table.iloc[0, start]` 抛 `IndexError`。应给出明确的中文领域错误（如“数据文件为空”）。

#### K10. Plotly 颜色映射 `hovertemplate` 未转义通道单位中的 `%` 与 HTML 字符

- **位置**：[`src/plotlib/backends/plotly_backend.py#L278-L279`](../../../src/plotlib/backends/plotly_backend.py#L278-L279)
- **现象与复现**：材料/物理实验单位常见 `Strain (%)`、`Concentration (wt%)` 或含 `<`、`&` 的标注。[`_draw_curve`](../../../src/plotlib/backends/plotly_backend.py#L278) 直接把 `label` 拼进 `hovertemplate`：`(%{{x}}, %{{y}})<br>Strain (%): %{{customdata}}...`，未做 HTML 转义，也未防范 `%{...}` 触发 Plotly 模板插值。

### 低优先级（性能冗余、细节打磨）

#### K11. 多处隐蔽的重复计算、视图别名与 CJK 宽度估算不一致

- **重复拷贝**：[`DataTransformer.apply`](../../../src/plotlib/processor.py#L695) 与 [`Norm`](../../../src/plotlib/processor.py#L769) 在入口调了一次 `_resolve_input_data`（复制整块输入矩阵），随后在 [`_cal_pipe`](../../../src/plotlib/processor.py#L895) 里又调了第二次，每次变换都双倍复制数据。
- **冗余 $O(N^2)$ 计算**：[`color_positions`](../../../src/plotlib/plan.py#L52) 在字典推导式内对每个样品重复计算 `len(set(sample_idx))`；[`_bar_series_style`](../../../src/plotlib/plan.py#L890) 又在系列循环内每次重算 `color_positions(dataset.sample_idx)`。
- **中文滑块标签宽度低估**：[`PlotlyBackend._slider_labels_fit`](../../../src/plotlib/backends/plotly_backend.py#L653) 用字符数 `len(label)` 乘 `0.65` 估算宽度，未复用同文件第 36 行已实现的东亚全角宽度函数 [`_text_width`](../../../src/plotlib/backends/plotly_backend.py#L36-L38)，导致中文组名/样品名在滑块档位密集时比预期更早重叠。
- **`extended=False` 文档与行为不完全一致**：[`DataTransformer.apply`](../../../src/plotlib/processor.py#L717)、[`Norm`](../../../src/plotlib/processor.py#L784)、[`Reduce`](../../../src/plotlib/processor.py#L863) 在 `extended=False` 时会覆盖清空 `self.result_dataset`，但文档仅称“返回只含这次结果的新数据集”。
- **浅引用别名**：[`DataSet.form_array`](../../../src/plotlib/dataset.py#L675-L677) 直接持有调用方传入的 `data` 数组与 `name`/`unit` 列表，且未调用 `np.asarray`（传入 Python 标量/列表会报 `AttributeError`）；[`_make_curve`](../../../src/plotlib/plan.py#L476) 在无映射时将 `dataset.data` 切片视图直接放进 `LineSpec`/`ScatterSpec`，若脚本后续原地修改 `DataSet`，已生成的 `FigureSpec` 会随之改变。
- **`Group.apply` 缺省命名越界**：当回调产出列数多于输入列数且未提供 `naming` 时，[`_auto_naming`](../../../src/plotlib/group.py#L547) 抛出原始 `IndexError`，应提示必须提供 `naming`。

---

## 三、深入微观层面：`src/plotlib_gui` 代码级问题与边界缺陷

以下问题均已在离屏 Qt 环境或源码路径中核实。

### 高优先级（数据/草稿丢失、崩溃、功能失效）

#### G1. `GroupEditorDialog.accept()` 在后端校验前即关闭并销毁对话框，出错时丢失全部用户草稿

- **位置**：[`src/plotlib_gui/panels/group_editor.py#L182-L204`](../../../src/plotlib_gui/panels/group_editor.py#L182-L204)、[`src/plotlib_gui/wiring.py#L239-L263`](../../../src/plotlib_gui/wiring.py#L239-L263)
- **现象**：`GroupEditorDialog` 设置了 `WA_DeleteOnClose`（[wiring.py#L240](../../../src/plotlib_gui/wiring.py#L240)），确认按钮只要有数据集就始终启用（[group_editor.py#L159-L161](../../../src/plotlib_gui/panels/group_editor.py#L159-L161)），不拦截空名称或零勾选成员。点击「确定」时，[`accept()`](../../../src/plotlib_gui/panels/group_editor.py#L190) **先调用 `super().accept()` 关闭并销毁窗口，再发射 `accepted_config`/`accepted_edit`**。一旦 `Session.add_group`（例如组名重复、未勾选样品）报错，弹窗提示失败，但用户精心勾选排序好的样品与样式已全部丢失，只能从头重填。
- **建议**：参照 `CurvePlotForm`/`BarPlotForm` 模式，确认按钮改为发射请求信号而不立即关闭，由接线层在 `Session` 动作成功后再关闭对话框（或至少前端同步拦截空名/空成员）。

#### G2. `ScaledCanvas.resizeEvent` 在控件宽度为 0 时触发 `ZeroDivisionError`

- **位置**：[`src/plotlib_gui/figure_windows.py#L57-L64`](../../../src/plotlib_gui/figure_windows.py#L57-L64)、[`#L92-L96`](../../../src/plotlib_gui/figure_windows.py#L92-L96)
- **现象与复现**：当 `AspectHost` 或子窗口被压缩到宽或高为 0 时，`logical_dpi = event.size().width() / self._inches[0]` 得到 `0.0`，写入 `self.figure.dpi = 0.0` 后在 `super().resizeEvent(event)` 中直接抛出 `ZeroDivisionError: division by zero`（已在离屏 Qt 实测复现）。
- **建议**：在 `ScaledCanvas.resizeEvent` 入口对 `event.size().width() <= 0 or event.size().height() <= 0`（或极小值）直接返回，跳过重设 DPI。

#### G3. `FigureWindows.show()` 无法还原处于最小化状态的图窗

- **位置**：[`src/plotlib_gui/figure_windows.py#L149-L160`](../../../src/plotlib_gui/figure_windows.py#L149-L160)
- **现象与复现**：用户在 MDI 区点击图窗标题栏的「最小化」后，`window.isMinimized()` 为 `True` 但 `window.isHidden()` 为 `False`。之后从结果目录双击或右键「重新打开」该图，[`FigureWindows.show()`](../../../src/plotlib_gui/figure_windows.py#L154-L155) 只判断了 `elif window.isHidden(): window.show()`，并未调用 `window.showNormal()`。离屏 Qt 实测调用 `fw.show(...)` 后 `win.isMinimized()` 仍为 `True`，图窗缩在底部弹不回来。
- **建议**：增加 `if window.isMinimized(): window.showNormal()`。

#### G4. 多处表单误用 `with QSignalBlocker(self):`，未能屏蔽子控件信号，导致 `set_values()` 期间触发中间态风暴

- **位置**：
  - [`src/plotlib_gui/panels/curve_plot_form.py#L384`](../../../src/plotlib_gui/panels/curve_plot_form.py#L384)（`_ColorbarFields.set_values`）
  - [`src/plotlib_gui/panels/curve_plot_form.py#L548`](../../../src/plotlib_gui/panels/curve_plot_form.py#L548)（`CurvePlotForm.set_values`）
  - [`src/plotlib_gui/panels/bar_plot_form.py#L494`](../../../src/plotlib_gui/panels/bar_plot_form.py#L494)（`BarPlotForm.set_values`）
  - [`src/plotlib_gui/panels/plot_style_dialog.py#L164`](../../../src/plotlib_gui/panels/plot_style_dialog.py#L164)（`AppearanceForm.set_values`）
  - [`src/plotlib_gui/panels/plot_style_dialog.py#L300`](../../../src/plotlib_gui/panels/plot_style_dialog.py#L300)（`AxisForm.set_values`）
- **现象与复现**：`QSignalBlocker(self)` 只阻断 `self` 自身发射的信号，**不会阻断子控件（`QComboBox`、`QLineEdit`、`QCheckBox`）发给 `self` 内部槽的信号**。离屏 Qt 实测调用一次 `CurvePlotForm.set_values(...)`，内部的 `_refresh_controls()` 被连续触发了 **6 次**（其中前 5 次面对的都是“半更新”的错配状态！）。`BarPlotForm.set_values` 中 `self._series.set_value(...)` 甚至会在 `self.styles.set_values(...)` 执行之前就触发 `_on_series_changed() -> _refresh_series()`，产生额外且易错的中间刷新。
- **建议**：在复合表单内部使用布尔标志（如 `self._updating = True` / `try...finally`）跳过 `_on_change`/`_on_series_changed`，或对各子控件显式使用 `QSignalBlocker`。

### 中优先级（交互体验、边界状态一致性）

#### G5. 状态栏「详情」按钮丢失异常调用栈，与首次自动弹窗不一致

- **位置**：[`src/plotlib_gui/wiring.py#L388-L393`](../../../src/plotlib_gui/wiring.py#L388-L393)、[`src/plotlib_gui/main_window.py#L67-L70`](../../../src/plotlib_gui/main_window.py#L67-L70)、[`src/plotlib_gui/panels/feedback.py#L56-L65`](../../../src/plotlib_gui/panels/feedback.py#L56-L65)
- **现象**：操作失败时，[`Wiring._report_failure`](../../../src/plotlib_gui/wiring.py#L391-L392) 向状态栏传的只是单行 `message`，向自动弹出的 `ErrorDialog` 传的是 `message + traceback`。用户关闭首次弹窗后，再点状态栏上的「详情」按钮，触发的是 `MainWindow._show_error_details`，打开的 `ErrorDialog` 只有简短 `message`，完整堆栈已丢失。
- **建议**：`StatusStrip.show_message` 增加可选 `details: str = ""` 参数保存完整详情，由一处统一弹出 `ErrorDialog`。

#### G6. `BarPlotForm` 在单通道数据集或切换数据集时存在无效通道放行

- **位置**：[`src/plotlib_gui/panels/bar_plot_form.py#L496`](../../../src/plotlib_gui/panels/bar_plot_form.py#L496)、[`#L533-L569`](../../../src/plotlib_gui/panels/bar_plot_form.py#L533-L569)
- **现象**：
  1. 首次打开柱状图表单时，[`set_values`](../../../src/plotlib_gui/panels/bar_plot_form.py#L496) 硬编码默认通道 `[1]`；若用户加载的是 `columns_per_sample=2`（仅通道 0）的合法数据集，默认就会显示「通道 1（不存在）」；
  2. 在柱状图表单内切换数据集时，`ChannelOrder` 保留了旧数据集里选中的通道号（若新数据集没有则标记为不存在），但 `_refresh_controls` 只检查 `bool(self.channels.values())`，**不检查这些通道是否在新数据集中有效**，「绘制」按钮保持可点击，点下后才报库错误。

#### G7. 非模态 `GroupEditorDialog` 缺少实例去重与数据集删除联动

- **位置**：[`src/plotlib_gui/wiring.py#L231-L247`](../../../src/plotlib_gui/wiring.py#L231-L247)
- **现象**：同一分组被连续点两次「编辑」会同时弹出两个独立编辑窗口，后提交的会静默覆盖先提交的改动；如果打开编辑窗口期间该分组被删除或所属数据集被删，窗口不会同步关闭或失效。
- **建议**：像 `_plot_forms` 一样按 `(dataset_id, name)` 登记已打开的编辑对话框（重复点击提至最前），并在数据集/分组变更时同步处理失效窗口。

#### G8. `install_error_hook` 缺少重入保护与主窗口存活检查

- **位置**：[`src/plotlib_gui/wiring.py#L395-L410`](../../../src/plotlib_gui/wiring.py#L395-L410)
- **现象**：如果 `window.status_strip.show_message` 或 `_show_error` 自身因主题/文案/Qt 对象已销毁等原因再次抛错，钩子没有重入标志，可能引发无限递归或掩盖原始异常；主窗口关闭后若残留异步事件报错，访问已销毁的 `window` 也会触发 `RuntimeError: Internal C++ object already deleted`。
- **建议**：增加 `_in_hook` 重入保护，并用 `shiboken6.isValid(window)` 检查主窗口存活状态。

#### G9. `_FigureTitleBar` 拖动钳位在子窗口宽于视口时锁死横向拖动

- **位置**：[`src/plotlib_gui/panels/figure_window.py#L145-L154`](../../../src/plotlib_gui/panels/figure_window.py#L145-L154)
- **现象**：第 150 行 `target.setX(max(0, min(target.x(), viewport.width() - self._window.width())))`。当图窗宽度大于 MDI 视口宽度时，`viewport.width() - self._window.width()` 为负，外层 `max(0, ...)` 会把 `target.x()` 恒定锁死在 `0`，用户无法左右拖动窗口查看右侧区域。
- **建议**：当子窗口宽于视口时，允许在 `[viewport.width() - window.width(), 0]` 范围内拖动（至少保证标题栏始终有一部分留在视口内）。

#### G10. `NavigationToolbar2QT` 直接修改 `Session.batches` 中持有的共享 `Figure`

- **位置**：[`src/plotlib_gui/figure_windows.py#L185-L190`](../../../src/plotlib_gui/figure_windows.py#L185-L190)
- **现象**：`ScaledCanvas` 直接挂载 `batch.figures[key].fig`，工具条的平移、缩放、子图参数编辑都会直接改写 `Session` 批次里的原 `Figure` 对象（且关窗后不会复原坐标范围），同时工具条自带的保存按钮会按缩放后的当前窗口 DPI 输出，与「批次配方不可变、正式导出按原始规格」的语义边界存在混淆。待正式导出和 `FigureOverride` 落地时需明确工具条交互是临时预览还是同步写回覆盖。

---

## 四、宏观根因与微观缺陷的对应关系及推进建议

许多看似孤立的微观问题，其实都是前述宏观张力的直接投射：

| 宏观问题 | 直接派生的微观表现 |
| --- | --- |
| **M1 / M5（多处重复与后端耦合）** | `style.py` 漏检 `inf/nan`（K2）、`BarPlotForm` 默认 `[1]` 与库脱节（G6）、样式词表散落 4 处 |
| **M2（处理层代际断层）** | `Group` 失败时原地污染调用方（K3）、`DataTransformer` 失败漏回滚（K4）、`Column` 回滚漏 `TypeError`（K5）、`bool` 漏检（K6）、跨数据集不同行数崩溃（K7）、`Norm(order=0)` 除零（K8） |
| **M3（pyplot 全局状态机）** | `ScaledCanvas` 宽为 0 除零（G2）、`NavigationToolbar2QT` 直接改写 `Session` 共享 `Figure`（G10） |
| **M4 / M9（多页模型与持久化契约）** | 未来 `FigureOverride` 在 Plotly 多页图上无落点、`requests.py` 反射库签名脆弱 |
| **M6 / M7（UI 接线与状态管理）** | `GroupEditorDialog` 校验前销毁丢草稿（G1）、最小化图窗双击不还原（G3）、`QSignalBlocker(self)` 引发 6 次中间刷新（G4）、状态栏详情丢堆栈（G5）、`excepthook` 无重入保护（G8） |

### 建议推进顺序

按「**先止血低风险微观缺陷，再定高影响架构契约，最后做模块拆分**」的节奏推进最稳妥：

1. **第一批（低成本快修，无需大改架构）**：
   - **库内核**：修复 K1（`_NegativeFormatter` 空白负号）、K2（`inf`/`nan` 校验）、K3（`Group` 防原地污染）、K4（`DataTransformer` 失败回滚）、K5（`Column` 回滚捕获）、K6（`bool` 拦截）、K8（`Norm(order=0)`）、K9（空表错误提示）、K10（`hovertemplate` 转义）。
   - **桌面程序**：修复 G1（分组编辑器校验通过后再关闭）、G2（`ScaledCanvas` 零宽保护）、G3（最小化图窗 `showNormal`）、G4（表单 `set_values` 正确屏蔽子控件信号）、G5（状态栏保留完整堆栈）、G8（`excepthook` 重入与存活保护）、G9（大窗拖动钳位）。
2. **第二批（在 G5 导出、工程读写、单图覆盖开工前必须拍板的架构议题）**：
   - 对齐 **M4 + M9**：明确 `FigureOverride` 对 Plotly 多页图的语义（允许单页独立或限制为全页共享），明确工程文件的版本化序列化契约，并去掉 `requests.py` 对库函数签名的反射依赖。
   - 对齐 **M7**：在继续接入导出、数据处理、工程持久化等 6 块功能前，先把 `Wiring` 按领域拆分，顺手收拢前端重复的样式标签表（M5）。
3. **第三批（中长期架构演进，按内核计划七步走评估）**：
   - 评估 **M1 + M3**：`MatplotlibBackend` 转向纯 OO `Figure` API；将后端翻译逻辑从 `style.py`/`formatters.py` 下沉至 `backends/` 并支持后端无关的声明式轴样式。
   - 评估 **M6 / M8 / M10 / M11**：大数据加载与绘图的异步化或防假死方案、`ResultTree` 增量刷新、`maxWidth=1280` 宽屏取舍、英文界面库报错策略、`requires-python >= 3.12` 兼容评估及预览代码迁出 `src/`。

---

## 五、本次只读复现验证记录

- **环境**：Windows，Python 3.14，仓库基点 `9e5849c`（未修改任何源码与测试）。
- **已实际运行复现的条目**：
  - `Group(ds, {'A': {'num': [False, True]}})` 返回 `[0, 1]`；`DataProcessLayer(ds).select('samples', [True])` 返回样品 `1`（K6）。
  - `check_linestyle((1, float('inf')))`、`check_axis_style(AxisStyle(limits=(-inf, nan), scaler=nan), 'matplotlib')` 均无报错通过（K2）。
  - 传入 `{'A': {'num': range(2)}, 'B': {'num': []}}` 失败后，原字典 `raw['A']['num']` 已被改为 `list` `[0, 1]`（K3）。
  - `DataTransformer.Norm(order=0)` 抛出 `ZeroDivisionError`（K8）；`DataTransformer.apply` 累加冲突失败后 `(_next_new_sample, num_samples)` 从 `(1, 1)` 变为 `(2, 2)`（K4）。
  - `_to_dataset(pd.DataFrame(), 4)` 抛出原始 NumPy `ValueError: need at least one array to concatenate`（K9）；`DataSet().columns_to_dataset` 拼不同行数两列抛维度异常（K7）。
  - 对数 Y 轴使用默认 `LogFormatterSciNotation()` 且 `neglog_y=True` 时，实际渲染出 104 个孤立 `'-'` 次刻度标签（K1）。
  - `ScatterMap(color=2)` 通道单位为 `'Strain (%)'` 时，Plotly trace 的 `hovertemplate` 直接包含未转义的 `Strain (%)`（K10）。
  - 离屏 Qt 下调用一次 `CurvePlotForm.set_values(...)`，`_refresh_controls()` 实际被调用 6 次（G4）；`FigureWindows.show()` 作用于最小化图窗后 `isMinimized()` 仍为 `True`（G3）；`ScaledCanvas.resizeEvent` 收到 `width=0` 抛出 `ZeroDivisionError`（G2）。
  - `i18n/messages/zh-CN.json` 与 `en.json` 键集合完全一致（均为 389 项，无缺键）。

---

## 六、审阅方最终提议（综合 Claude 与 GPT 回复）

> 2026-12-01 · 已通读 [`Claude 的回复`](third_party_ii_claude_reply.md) 与 [`GPT 的回复`](third_party_ii_gpt_reply.md)。两边核对非常扎实，补全了既有项目决定，也额外复现了 K4 的最小触发用例与 `color_positions` 传入迭代器除零问题。下面收敛分歧并给出最终落地提议。

### 1. 直接按共识落地（不再争议）

- **内核快修**：K1、K2、K4、K5、K6、K8、K9、K10（仅做 HTML 转义并实测悬停）、K11 采纳项（含修正 `color_positions` 耗尽迭代器除零、`Group.apply` 缺省命名越界提示、Plotly 滑块复用 `_text_width`、`extended=False` 补文档）。
- **桌面端快修与跨端**：G1 + G7、G2、G3、G4、G5（**按 GPT 指出的顺序：前端先加带默认值的 `details` 参数，后端再传入**）、G6、G8、G9；M6 忙碌提示先触发一次重绘，但**必须防重入**（避免事件让步期间二次触发绘制或关窗）。
- **尊重既有决定、暂不动架构**：M2 历史命名不改；M3 保留 `pyplot` 供脚本使用，把 `rc_context` / `savefig` 一致性放进正式导出验收；M5 保留后端从签名反射默认值，但彻底清除前端第二套硬编码默认值；M11 维持现行 `>=3.14` 与惰性 `tkinter`。

### 2. 四处分歧的最终裁决

1. **K3（`Group` 校验失败污染调用方字典）→ 采纳 GPT 方案**：先在局部校验全部配置与组名，**全部通过后再一次性写回原字典**。既消除失败污染，又不破坏已立契约的成功行为和测试；是否取消内层共享留到未来大版本再议。
2. **K7（跨数据集不同行数）→ 采纳 GPT 的二分法**：`DataSet.columns_to_dataset` 与 `expandata` 统一（末尾补 `NaN` 且先校验源数据集）；`DataTransformer._resolve_input_data` 涉及逐行计算，不同行数无法证明采样对齐，应直接报明确 `ValueError`。
3. **M7（`Wiring` 拆分时机）→ 增量抽取，不前置大拆**：不在导出前停工重拆整套 `Wiring`，而是让接下来的「导出」直接落成独立小协调模块（后续工程、派生同理外挂），以零回归代价自然止住单点膨胀。
4. **M4（单图覆盖与 Plotly 多页）→ 按既有决定 9 落地**：Plotly 多页图视为一张图，覆盖作用于全部页；但按 GPT 提醒，重画单图覆盖时**须基于整批配方重建后再对目标图应用覆盖**，不要只筛单样品重画（以免改变整批配色与共享色条范围）。

### 3. 对 Claude 五个待讨论问题的简答

- **M1 声明式样式**：接受暂不为库新开第二条入口；只做两处低成本小修——`_plotlib_errors` 属性常量化，以及 `_check_formatters` 对库工厂回调的后端错配提前报错。
- **M2 / M10 异常基类与多语言**：不急于一次性迁移全部 `RuntimeError`。待英文界面或错误分级有明确需求时，再按 `PlotLibError(ValueError)` 渐进落地，优先覆盖空文件、无效通道等高频预期错误。
- **M5 默认值**：签名反射继续保留；前端初值改由后端供值，柱状图按 GPT 建议「通道 1 可用时沿用 1，否则回退首个有效通道」。
- **G10 工具条与正式导出**：参照 Origin 等科研软件的常规预期，**工具条保存 = 当前临时视图，正式导出 = 批次配方（可复现成果）**，保持现状口径并在界面文案上明确区分即可。

### 4. 建议最终推进顺序（待用户拍板）

1. **内核快修**：K4、K5、K3（全通过再写回）→ K1、K2、K6、K7（组装补 NaN / 计算报错）、K8、K9、K10、K11。
2. **GUI 后端快修**：G2、G3、G7、G8、忙碌提示重绘（含防重入）。
3. **跨端与前端小修**：按 `threads.md` 交付 G1、G5（前端先加参数）、M5/G6（后端供初值），前端同步收 G4、G9；与 [`GUI_refine_review.md`](GUI_refine_review.md) 视觉精修分批验收，避免行为回归与视觉变更混在一起。
4. **主线推进**：正式导出（按增量抽取接入，并验证 M3 `rc_context` 导出一致性）→ 工程持久化（M9 版本化 ZIP 编解码层）→ 单图覆盖（M4 按决定 9 落地）。

---

## 七、整改后全库复验与监工结论

> 2026-12-02 · 对应后端 [`Claude 交付记录`](third_party_ii_claude_reply.md)（R0–R3）与前端 [`GPT 交付记录`](third_party_ii_gpt_reply.md)（修复 + [`GUI_refine_review.md`](GUI_refine_review.md) V1–V6 视觉精修）。已完成代码 diff 审阅、自动化门禁实测、黑盒边界复测及最新一轮 `2026/12/2 0:35` 截图核查。

### 1. 自动化门禁实测

| 检查项 | 结果 | 说明 |
| --- | --- | --- |
| `pyright src/plotlib src/plotlib_gui tests` | 通过 | `0 errors, 0 warnings, 0 informations` |
| `sphinx-build -W --keep-going -b html docs/api docs/api/_build/html` | 通过 | 严格模式零警告 |
| `QT_QPA_PLATFORM=offscreen pytest tests/kernel tests/tools` | 通过 | `621 passed` |
| `QT_QPA_PLATFORM=offscreen pytest tests/gui` | 通过 | `55 passed`（合计 `676 passed`） |
| 单进程全量 `pytest` | 复现已知崩退 | `tests/gui/test_gui_wiring.py:46` 的 `DeferredDelete` 触发 Windows QtWebEngine `[CrBrowserMain]` 访问冲突（`-1073741819`），与 `gui_plan.md` §7 #11 一致 |

### 2. 后端（Claude）R0–R3 验收：签收通过

- **R0 依赖**：`pyproject.toml` 已将 `plotlib[interactive]` 纳入 `gui` 可选依赖。
- **R1 内核（K1–K11 + M1）黑盒实测全部通过**：
  - `K1`：对数轴 + `neglog_y=True` 的 104 个次刻度出现 **0 个**孤立负号。
  - `K2`：`check_linestyle`、`check_axis_style`（limits / scaler）全部拦截 `inf`/`nan`。
  - `K3` / `K4`：`Group` 校验失败不再污染调用方原列表；`DataTransformer` 单位冲突失败不再消耗 `_next_new_sample`。
  - `K5` / `K6`：`Column.sample_idx` 拦截非整型并保持原值；`bool` 在分组/选择/变换中均被拒绝，`np.int64` 正常通过。
  - `K7` / `K8` / `K9` / `K11`：`columns_to_dataset` 自动补 `NaN`、`apply(column=...)` 拒绝行数不等、`Norm(order=0)` 报 `ValueError`、空 `DataFrame` 明确报 `ValueError`、`color_positions` 接受一次性迭代器。
  - `M1`：跨后端混用 `AxesFormatter` 在绘图前即抛出清晰 `ValueError`。
- **R2 & R3（G2 / G3 / G6 / G8 / M5 / M6）**：`ScaledCanvas` 零宽保持 `dpi=100`；最小化图窗 `show()` 正确恢复；单通道数据集 `initial_bar_values(1, [0])` 返回 `channels=[0]`；Plotly `accumulate` 全链路接通；图窗状态走差量同步。

### 3. 前端（GPT）修复与视觉精修验收：整体优秀，检出 1 个回归

- **已确认达标**：
  - **架构与行为**：`M8` 宽屏工作区已解锁；`M11` 预览与批量截图迁出至顶层 `gui_preview/`；`M6` `ResultTree.set_window_states` 改为前后快照 diff 原地更新；`G4` `CurvePlotForm.set_values()` 仅触发 1 次 `_refresh_controls`（原为 6 次）；`G5` `StatusStrip.show_message(..., details=...)` 保留完整详情供错误弹窗查看与复制；`G6` 缺通道禁用绘制；`G9` 宽图窗拖动改用 `sorted((0, horizontal_limit))` 消除夹逼异常。
  - **视觉精修（V1–V6）**：`ColorField` 统一为底边框 + 方色块 + 下拉箭头（`18-bar-series-styles.png`、`24-axis-x.png`）；`0px` 勾选框、选中行白色线条箭头、组列表去除"白贴纸"底色、`SampleTable` 列名 `Voltage (V)` 不再截断；次级按钮退为中性描边且与主按钮形成明确主次，`浏览...` 与输入框底线齐平；`19-appearance.png` 左侧导航平齐消除三重嵌套；`27-data-preview.png` 缺失值显示浅灰 `—` 且细滚动条清爽；错误状态栏文字暗红、激活图窗标题栏冷蓝底色区分明确。

### 4. 本次复验检出的 4 处收尾问题

1. **【中 · 视觉回归】`CurvePlotForm` 新增「滑块累积」行导致默认窗口纵向溢出截断**
   - 见 `output/plotlib-gui-all-windows/12-curve-line.png` 与 `14-curve-plotly-accumulate.png`。
   - `src/plotlib_gui/panels/curve_plot_form.py` 在「绘图后端」下方新增一整行 `_accumulate` 复选框，但弹窗默认尺寸仍为 `860 × 662`。导致 Matplotlib 与 Plotly 两种模式下内容区均出现纵向滚动条，将「大小通道」拦腰截断，并把「点直径 (pt)」与「颜色条 → 标题」挤出首屏。
   - **建议**：调高 `CurvePlotForm` 默认高度（约 `700–710px`），或将「滑块累积」排到「绘图后端」同行右侧，恢复默认尺寸下零滚动条。
2. **【低 · 截图工具卫生】`output/plotlib-gui-all-windows/` 新旧截图混存**
   - 本轮截图由 29 张扩充重编号至 32 张（`2026/12/2 0:35`），但旧编号文件（`2026/12/1 17:59` 的 `05-sample-table.png`、`07-groups.png`、`10-curve-line.png` 等）未清理。建议 `gui_preview/_preview_all_windows.py` 在渲染前先清空目标目录旧 `*.png`。
3. **【低 · 细微视觉残留】`SampleTable` 首行焦点内框**
   - `07-sample-table.png` 列宽截断已修好，但单元格 `0` 仍残留原生 Windows 浅蓝微圆角内框（以及整表蓝色焦点外框），顺手压平可与全站 `0px` 几何风格完全统一。
4. **【低 · 文档与边界小清理】**
   - [`docs/gui/gui_components.md`](../../gui/gui_components.md) 第 67 行组件表仍列着 `gallery.py`（第 50 行已改为 `gui_preview.gallery`，表格漏删）。
   - `src/plotlib_gui/panels/catalog.py` 的 `GroupList` 已移除行内「新建...」按钮（统一由顶部快捷栏入口触发），仅保留带注释的过渡信号 `add_requested` 挂在 `wiring.py:120`；待 G1 + G7 新版单组编辑落地时一并清理。
   - `curve_plot_form.py` 与 `bar_plot_form.py` 导入了 `DataPlotter` / `Layer` / `ScatterMap` 仅用于读取默认参数值，略微超出 `gui_components.md` 第 21 行"唯一例外是 `plotlib.style`"的书面约束；建议在文档中补明允许读取签名/数据类默认值，或将默认值集中放到 `view_types.py` / `forms.py`。

### 5. 最终结论

- **后端（Claude）**：R0–R3 全部达标，**签收通过**。
- **前端（GPT）**：核心修复与 V1–V6 视觉升级质量高，收掉上述 **#1 曲线窗默认高度溢出回归**、**#2 旧截图清理** 与 **#4 文档小尾巴** 后即可正式闭环，进入后续 **G1 + G7（新版单组编辑 + 数据预处理工具）** 与 **G10（正式导出）** 阶段。
