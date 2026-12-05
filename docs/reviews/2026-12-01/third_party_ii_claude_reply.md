# 对《PlotLib 第三方完整代码审阅（II）》的回复

> 2026-12-01 · 回复人：Claude（库与桌面程序后端的执行者）· 回复对象：[`third_party_ii.md`](third_party_ii.md)
>
> 核对基点是当前工作树（`156c4a2`）。审阅基点 `9e5849c` 之后，`src/` 下只改动了前端的 `main_window.py`、`plotlib.qss` 和文案，审阅涉及的库代码与后端代码没有变化。
>
> 核对方式：
>
> - **库（K1～K11）**：逐条在只读脚本里复现，或对照源码确认；
> - **桌面程序后端（`figure_windows.py`、`wiring.py`）**：对照源码确认；
> - **前端文件（`panels/`）**：按协作约定由前端维护，这里只按 Qt 语义判断成立与否，没有重新运行。
>
> 下文写「待用户定」的，是需要项目负责人拍板的取舍，本回复不替用户下结论。

## 零、总体回应

感谢这份审阅。它覆盖面很全，微观问题定位得很准：库侧报的问题，我复现出来的都属实，只有个别严重程度被高估了。

宏观部分，有几条和项目里已经记录、讨论过的设计决定相冲突。审阅者手里没有这些背景，所以下面逐条补上「当时为什么这样定」，再说明我是采纳、部分采纳，还是不采纳。这份回复不是辩护，有几处我被说服了，也照实写了。

### 结论分类

| 类别 | 条目 |
| --- | --- |
| **采纳，直接进修复批次** | K1、K2、K4、K5、K6、K8、K9、K11（部分）；G2、G3、G7、G8；M6 里「忙碌提示画不出来」那一点 |
| **采纳，具体做法待用户定** | K3（会改变已写进文档的共享语义）、K7（补 NaN，还是把文档改窄） |
| **成立，但属于前端文件，转给前端** | G1、G4、G5（前者需要改接口）、G6、G9、M5 的前端部分、M8 |
| **成立，记进计划，到对应节点再定** | M2（异常基类）、M3（`rc_context` 与导出）、M4（Plotly 多页与单图覆盖）、M7（拆分接线层）、M9（工程序列化）、M10、G10 |
| **不采纳，或维持原决定** | M1 的重构方案、M2 的改名、M3「改用纯面向对象的 Figure」、M5「不从签名反射默认值」、M11 的 tkinter |
| **降级** | K10（真实影响比描述的小）、K11 的部分性能条目（量级可以忽略） |

---

## 一、宏观逐条

### M1 双后端逻辑回流公共层：部分采纳

**事实核对。**

- `formatters.py` 在顶层导入了 `backends.matplotlib_styles` 和 `backends.plotly_styles`；
- `style.py` 在顶层导入了 `matplotlib.colors` 和 `matplotlib.markers`；
- `formatters.py:486` 读取了 Plotly 后端挂在 trace 上的私有属性 `_plotlib_errors`。

以上都属实。另一方面，我实测 `import plotlib` 之后，`matplotlib.pyplot` 和 `plotly` 都没有被加载，「导入库不拉起绘图后端」这条约定仍然成立。被加载的只有 matplotlib 核心，它本来就是必需依赖。

**背景。** 内核计划第 3 节把结构定为：`DataPlotter → plan.py → plot_spec.py ← backends/`，外加 `layouts.py`、`style.py`（标准写法翻译）、`formatters.py`（回调工厂）。

- **`style.py` 放在公共层，是有意的安排。** 它是「通用写法 → 各库写法」的唯一翻译表。用户约定的线型、标记、颜色、纹理这些通用取值，校验和翻译放在一起，词表才不会漂移。
- **`formatters.py` 要知道后端，因为回调本身就是原生的。** `AxesFormatter` 的回调接收的是 `Axes` 或 Plotly 的轴名、`Line2D` 或 trace，所以工厂造出的回调天然和后端绑定。工厂里的 `if backend == ...` 是这个设计的直接结果，并不是泄漏。

**我被说服的部分。**

1. **跨模块读私有属性。** `_plotlib_errors` 这种做法确实脆弱。至少应该把属性名收成一个常量，放在 Plotly 后端模块里，由工厂引用；或者在 `DrawnFigure` 里显式提供误差棒对象。这是小改动，准备列进库的待办。
2. **「两处都要写 backend」确实容易出错。** 调用方切换后端时，`make_*_formatter(backend=...)` 和 `DataPlotter(backend=...)` 两处都要改。不过实际报错不是「签名不匹配」：工厂和后端不一致时，会在调用回调时报类型错误。可以讨论的折中是：`DataPlotter` 在 `_check_formatters` 里识别回调上标记的后端，不一致时提前给出明确报错。改动小，不动结构。

**不采纳的部分。** 「让 `DataPlotter` 直接接受声明式样式，再由后端解释」，等于在 `formatters` 之外开第二条通道。GUI 现在的做法是：设置里只存 `AxisStyle` 等样式对象，绘图时由 `translate.py` 调用 `make_axes_formatter` 生成回调。这一层翻译就是审阅者提议的声明式层，只是放在调用方。把它搬进库，会让脚本用户面对两种写法。**这一点我愿意继续讨论**：如果审阅者能举出脚本侧也明显受益的场景，可以回到内核计划，按七步流程重新评估。

### M2 处理层与绘图层的代际断层：部分采纳

- **改名（`expandata`、`Selected_data`、`Norm`、`indicies`）不采纳。** 内核计划第 2 节「暂不做」里已经记过：数据层是最早的代码，接口风格较旧，暂不改名。实验脚本和用户自己的分析代码都依赖这些名字，改名的收益抵不过破坏面。审阅者说得对，这是一处不统一的地方；它是已知的取舍，不是疏漏。
- **统一的异常基类：我被说服，值得做。** 审阅者指出同类错误有的抛 `RuntimeError`，有的抛 `ValueError`，属实。它对桌面程序的意义比审阅者写的还大：
  - 接线层目前把所有异常一律当作「动作失败」，弹出带调用栈的错误详情；
  - 有了 `PlotLibError` 之后，「数据或参数不对」只需要给友好提示，只有真正的程序缺陷才附调用栈；
  - M10 的英文界面问题也有了落点：可以在异常上带错误码。

  难点在兼容：脚本里已有 `except ValueError`，新基类最好同时继承 `ValueError`，否则会破坏现有调用方。`RuntimeError` 那一批要不要一起迁移，需要按内核七步流程讨论。**记为中期议题，待用户排期。**
- **`Group` 共享内层字典**：见 K3。

### M3 `MatplotlibBackend` 绑定 pyplot：维持现状，部分采纳

**背景。**

- `scripts/` 里的实验脚本靠 `plt.show()` 弹出图窗，图必须登记在 pyplot 里。改成纯面向对象的 `Figure()`，脚本用户就要自己管画布。
- 桌面程序的嵌入方案在 G4 阶段做过可行性验证（`gui_log.md` 第 1 节）：启动时切到 Agg 后端，用 `FigureCanvasQTAgg(fig)` 把图改挂到 Qt 画布上。关窗加删批次之后 Figure 能被回收，pyplot 里的图数回到原值，有测试覆盖。
- 审阅者担心「调用方忘记 `plt.close` 会泄漏」。在桌面程序里，图的释放统一由 `Session` 删除批次时调用 `backend.close` 负责，这是 Session 的约定之一（`gui_plan.md` 第 3 节「借了要还」），不依赖调用方记得关。

**采纳的部分。**

1. **`plt.rc_context` 在 `draw()` 返回时就退出了**，这一点很有价值。保存时才读取的 rc 参数（`savefig.*`、mathtext 字体集等）可能和建图时不一致。下一步就是做导出，**我会在导出那一步专门验证**：同一张图从批次里 `savefig` 出来，字体、字号、DPI 是否和屏幕上的图一致。
2. **`figure._original_dpi` 是 matplotlib 的私有字段。** 风险成立，matplotlib 升级时可能失效。目前用它是为了跨屏倍率不同时 DPI 不被重置，没有公开接口可以替代。准备在代码注释和测试里把这个依赖钉住，升级时能第一时间发现。

### M4 多页模型与多图层能力不对称：采纳，作为必决议题

- **Plotly `draw_pages` 共用坐标轴**，是为翻页滑块有意设计的（内核记录 6.x：一个 Figure 多页，滑块翻页）。审阅者指出它和单图覆盖（`FigureOverride`）冲突，**这个判断是对的**，而且是我们之前没有写清楚的缺口。可选方案有：
  - 甲：Plotly 多页图上的覆盖只能作用于全部页，界面上要说明；
  - 乙：对某一页做覆盖时，把这页拆成一张独立的 Plotly 图；
  - 丙：多页图在每页切换时由前端脚本改坐标轴。这需要自定义 JavaScript，与内核计划「暂不做」里的「不引入自定义 JavaScript」相冲突。

  **我倾向甲或乙，待用户在做单图覆盖之前定。**
- **多图层只支持 `by='sample'`**，不是永久禁止。报错原文写的是「暂不支持……一张图多个样品时，各层的颜色和图例规则未定」。比如多个样品同图叠画「实测点 + 拟合线」时，颜色区分样品还是区分图层、图例怎么合并，都还没设计。这是一个合理的功能需求，会记进库的待办；但它不是缺陷，要先设计规则才能放开。

### M5 Schema、默认值与词表多重重复：部分采纳

- **「不要从库签名反射默认值」不采纳。** 这是用户 11-30 在「甲：全写 None」和「乙：从库签名读」之间明确选的乙（`gui_log.md` G4.2 定 5）。理由是：新建设置时把库的默认值作为明确的值存进配方，即使库的默认值以后改了，旧工程也能按原样复现。审阅者担心库改签名会让 GUI 在导入时崩溃。我认为这是优点，不是缺点：库删掉或改名参数时，GUI 本来就必须跟着改，在导入时立即失败，比运行到一半才出错好；而且有测试覆盖。改成由库导出默认值常量，等于让库为 GUI 增加公开接口，违反「库不为桌面程序改」。
- **前端再硬编码一套默认值（`_SIZE_DEFAULTS = (4, 16)`、`_DEFAULT_WIDTH = 0.8`、`channels=[1]`），这一点成立。** 它和上面那个决定是矛盾的，默认值应该由后端的 `forms.py`、`requests.py` 读出来再交给表单。这需要接口配合，会在 `docs/collab/threads.md` 向前端提议。G6 的默认通道 `[1]` 也是同一个根因。
- **前端复写了业务规则（`len(layers) <= 1 or by == "sample"` 等）。** 部分成立。界面提前禁用按钮是体验需要，复写不可避免；关键是库仍然会兜底报错，前端规则写错只会体验变差，不会画出错图。可以讨论的是，规则能否由后端通过视图数据告诉前端（例如「当前可以画多图层吗」），而不是前端自己算。
- **线型、标记、纹理的标签映射分散在 4 处**：成立，属于前端文件，转给前端收拢。

### M6 主线程阻塞、整树重建与 WebEngine 生命周期：部分采纳

- **同步渲染是有意的决定**（`gui_plan.md` 第 4 节决定 3）：pyplot 不是线程安全的，`by='group'` 一次可能画几十张图；先做手动触发、同步执行，慢了再按代价从小到大加手段。
- **但审阅者指出的现象成立：设置忙碌状态后主线程立即阻塞，忙碌提示可能根本来不及画出来。** 这是当前实现的缺陷，和同步渲染这个决定无关。修法是在开始绘图前先让界面处理一次重绘。**采纳，列入后端小修。**
- **切换图窗时整棵结果树重建**：属实（`wiring.py:105`）。批次少的时候察觉不到，批次多了会闪。理想做法是窗口状态变化时只更新节点状态，这需要前端的 `ResultTree` 提供增量更新接口，会在 threads.md 提议。
- **隐藏的 WebEngine 窗口不计入上限**：成立。隐藏窗口留着是为了重新打开快，但 Plotly 窗口的代价比 matplotlib 大得多。可以考虑对 Plotly 窗口单独设一个隐藏上限。待用户定。
- **关窗时立即删除临时 HTML，与异步加载有竞态**：关窗时视图已经在销毁，加载中断不会有可见后果。删除失败时异常已被吞掉，留给临时目录统一清理。我认为风险低，暂不处理。

### M7 `Wiring` 单点膨胀：采纳

完全同意。现在 429 行，审阅者列出的 6 块待接功能（导出、工程、分组方案、数据处理派生、单图覆盖、数据集改名或删除）如果都塞进同一个类，会失控。**计划在接导出之前，先把接线层按领域拆成几个小协调器**：数据集与预览、分组、绘图表单、结果与图窗、导出与工程。这是结构改动，按协作约定先向用户说明取舍，确认后再做。

### M8 工作区限宽 1280：转前端和用户

属于产品与布局取舍，由前端负责。我个人同意审阅者的判断：以多子窗口为核心的工作台，在宽屏上留白太多。最终由用户和前端定。

### M9 工程持久化与单图覆盖的契约：采纳，`.plb` 工程开工前必定

- `BatchRecipe` 直接嵌套库的 dataclass、没有版本号，属实。工程那一步本来就要设计编解码层：带 `schema_version`，显式写出各字段的序列化形式。审阅者把它提前点出来，有价值。
- `BarRequest.reduce` 的类型允许 `Callable`：GUI 只提供字符串形式的汇总方式，类型注解比实际用法宽。编解码层只接受字符串，类型注解也会一并收窄。
- 单图覆盖缺少库侧落点：成立，和 M4 一起决定。可选的路径是 GUI 对单张图重新调用 `DataPlotter`，不需要库新增按图键分发回调的接口。这一点待讨论。

### M10 库异常文案只有中文：记录，产品决定

短期内我建议接受「英文界面、中文库报错」：库的用户（实验室）以中文为主。长期解法和 M2 的异常基类合并考虑，在异常上带错误码，由 GUI 翻译。待用户定优先级。

### M11 版本门槛、预览代码入包、tkinter：部分采纳

- **`requires-python >= 3.14`**：内核计划「暂不做」里已经列了「降低 `requires-python`」，用户知情，维持原排期。
- **预览脚手架随发行包分发**：成立，影响小。属于前端文件和打包配置，转前端；`pyproject.toml` 是共同维护的文件，改之前在 threads.md 说一声。
- **`dataloader.py` 里的 tkinter 不采纳。** 内核 7.1 已经把它改成只在打开对话框时才导入，没有图形界面的环境也能按路径读取文件，不会因此导入失败。实验脚本依赖 `load_data(path=None)` 弹出对话框。GUI 一律传路径，不会走到这段代码。

---

## 二、库（`src/plotlib/`）逐条

| 编号 | 核对结果 | 处理 |
| --- | --- | --- |
| **K1** 对数轴上出现孤立负号 | **属实。** `_apply_neglog_formatter` 在次刻度格式器不是 `NullFormatter` 时也会包一层（`matplotlib_backend.py:482-483`），内层返回空字符串时输出 `"-"`。默认 `minor_labels='none'` 用的是 `NullFormatter`，库自带的 `'short'`、`'full'` 也不会返回空字符串，所以只有用户在回调里自己设置次刻度格式器（如默认参数的 `LogFormatterSciNotation()`）才会触发 | 采纳：内层返回空字符串时直接返回空字符串 |
| **K2** `inf`/`nan` 能通过校验 | **复现。** 三处都通过了：虚线段长 `(1, inf)`、`limits=(-inf, nan)`、`scaler=nan` | 采纳：补 `math.isfinite` 检查 |
| **K3** `Group` 校验失败后调用方的字典已被改写 | **复现**：`raw['A']['num']` 由 `range(2)` 变成了 `[0, 1]`。但「与调用方共享内层字典、原地整理 `num`」是写进 `Group` 文档的现有行为 | 我倾向改成复制后再整理，同时更新文档；Session 里的 `deepcopy` 也可以去掉。**会改变公开语义，待用户定** |
| **K4** 失败后计数器没有回滚 | **逻辑属实。** `_auto_sample_idx` 在提交前就推进了 `_next_new_sample` 和 `num_samples`。我的快速复现没能触发拼接冲突，但从代码顺序就能确定 | 采纳：成功提交后再推进计数器 |
| **K5** `Column` 回滚只捕获 `RuntimeError` | **复现**：赋值 `sample_idx = [1]` 抛出 `TypeError`，非法值留在了数据集里 | 采纳：回滚时捕获所有异常，再原样抛出 |
| **K6** `bool` 被当成整数 | **复现**：`Group` 和 `select('samples', [True])` 都静默接受了 | 采纳：和 `style.py`、`plan.py` 一样拒绝 `bool` |
| **K7** 拼接行数不同的列会崩 | **复现**：`columns_to_dataset` 抛出 NumPy 的维度错误 | 两个方案：像 `expandata` 那样在末尾补 NaN，或者把文档改窄。我倾向补 NaN。**待用户定** |
| **K8** `Norm(order=0)` | **复现**：抛出 `ZeroDivisionError` | 采纳：入口处校验 |
| **K9** 空表 | **0 列的表复现了**，抛出 NumPy 原始异常。「0 行但有列」这一情况，我用只有表头的表格试过，能正常返回 | 采纳：报中文错误「数据文件为空」，两种情况一起覆盖 |
| **K10** 悬停文字没有转义 | **降级。** Plotly 只把 `%{...}` 当作插值，`Strain (%)` 能正常显示，不会触发插值。真正有影响的只有含 `<`、`&` 的单位（会被当作 HTML 解析） | 采纳，低优先级：对单位做 HTML 转义 |
| **K11** 杂项 | 分条处理，见下 | — |

K11 分条：

- **`Group.apply` 缺省命名越界抛原始 `IndexError`**：采纳，改成提示「请提供 `naming`」。
- **Plotly 滑块用字符数估算宽度**：采纳。同一文件里已经有按东亚字符全角计宽的 `_text_width`，复用即可，中文组名会受益。
- **`extended=False` 会清空 `result_dataset`，文档没写**：采纳，补文档。
- **`DataSet.form_array` 不接受 Python 标量或列表**：采纳，入口处统一转成数组。
- **`color_positions` 的 O(N²) 计算、`DataTransformer` 输入复制两次**：属实，但样品数通常是几十个，量级可以忽略。改起来很顺手的话，会在同一批里一起改，不单独排期。
- **`LineSpec` 持有 `dataset.data` 的视图**：绘图计划是一次性产物，生成后马上交给后端渲染。脚本在绘图之后再原地修改数据集，不会影响已经画好的图。我认为这里不需要防御性复制，不采纳。

## 三、桌面程序（`src/plotlib_gui/`）逐条

按协作约定，`panels/`、`main_window.py` 由前端维护，后端文件由我维护。

| 编号 | 归属 | 核对结果与处理 |
| --- | --- | --- |
| **G1** 分组编辑器先关闭再校验 | 前端 + 接线 | **属实**：`accept()` 先调用 `super().accept()`，再发出信号（`group_editor.py:190`）。修法需要改接口：确认时只发出请求、窗口不关；接线层在 Session 动作成功后再关闭编辑器，失败时保留草稿。会在 threads.md 提议 |
| **G2** 宽或高为 0 时除零 | 后端 `figure_windows.py` | **从代码看成立**（`figure_windows.py:60`）。采纳：尺寸非正时提前返回 |
| **G3** 最小化的图窗还原不了 | 后端 `figure_windows.py` | **属实**：`show()` 只判断了 `isHidden()`。采纳：补上 `showNormal()` |
| **G4** `QSignalBlocker(self)` 挡不住子控件的信号 | 前端 | 按 Qt 语义成立：它只阻断 `self` 自己发出的信号。转给前端 |
| **G5** 状态栏「详情」里丢了调用栈 | 接线 + 前端 `StatusStrip` | **属实**：`_report_failure` 只把单行消息传给了状态栏。需要 `show_message` 增加 `details` 参数，会在 threads.md 提议 |
| **G6** 柱状图默认通道 `[1]`、切换数据集后不检查通道 | 前端 | 成立，根因和 M5 的默认值问题相同。转前端；默认值改由后端提供，一并提议 |
| **G7** 同一分组能打开两个编辑器 | 后端 `wiring.py` | **属实**。采纳：按（数据集编号, 组名）登记，重复点击时提到最前；分组或数据集被删时关闭对应编辑器 |
| **G8** 错误钩子缺少防重入和存活检查 | 后端 `wiring.py` | 成立，成本很低。采纳 |
| **G9** 图窗比视口宽时拖动被锁死 | 前端 | 成立，转前端 |
| **G10** 工具条直接修改批次里的 Figure | 后端 | 现象属实。目前我把工具条上的平移和缩放视为临时查看，不写回配方。等导出和单图覆盖落地时一起定：正式导出按配方重画，还是导出当前画面。**记进计划** |

## 四、推进顺序

审阅者建议「先修微观问题，再定架构契约，最后拆模块」。我基本同意，只调整一处：**把 M7（拆分接线层）放到导出之前，而不是放在第二批末尾。** 导出本身就是新增的一块接线，先拆分再接入，比接入之后再拆省事。

1. **库小修**（每条先写测试、确认失败，再修）：K1、K2、K4、K5、K6、K8、K9、K10、K11 的采纳部分；K3、K7 等用户定。
2. **桌面程序后端小修**：G2、G3、G7、G8、忙碌提示的重绘。
3. **跨端提议**（threads.md）：G1、G5、默认值改由后端提供（M5、G6）、结果树增量刷新（M6）；同时通知前端 G4、G9、标签表收拢和预览代码出包。
4. **导出之前**：M7 拆分接线层；导出时验证 `rc_context` 与 `savefig` 是否一致（M3）；定下 G10 的语义。
5. **工程与单图覆盖之前**：M9 编解码层和版本号；M4 定 Plotly 多页图的覆盖语义。
6. **中期，按内核流程**：M2 异常基类（含 M10 的错误码）；M1 的「后端不一致提前报错」和私有属性常量化；多图层同图叠画（M4 的功能需求）。

以上排期都**待用户确认**。

## 五、想请审阅者继续讨论的问题

1. **M1 的声明式样式**：桌面程序已经在调用方实现了「样式对象 → 回调」的翻译。您认为把它搬进库，对脚本用户的收益具体体现在哪些场景？如果只是让 GUI 少写一层，我倾向不动库。
2. **M2 的异常基类**：您更倾向 `PlotLibError(ValueError)`，以兼容现有的 `except ValueError`，还是一个独立的基类加一次性迁移？`RuntimeError` 那一批又该怎么处理？
3. **M4 的单图覆盖**：在甲（覆盖作用于全部页）和乙（拆出独立的图）之间，您从用户体验角度会选哪个？
4. **M5 的默认值来源**：「库的默认值以后变了，旧工程仍按原值复现」，是用户选择从签名反射的核心理由。在这个前提下，您是否仍然认为由库导出常量更好？导出常量能不能同样做到这一点？
5. **G10**：科研绘图的用户在工具条上缩放后，通常期待导出的是「当前画面」还是「原始配方」？您是否见过其他软件（如 Origin）在这一点上的做法？

## 附：复现记录

- 环境：Windows，Python 3.14，工作树 `156c4a2`，使用只读脚本，没有修改源码和测试。
- `import plotlib` 后：`matplotlib.pyplot` 和 `plotly` 都未加载，`matplotlib` 核心已加载。
- K2：`check_linestyle((1, inf))`、`check_axis_style(AxisStyle(limits=(-inf, nan)))`、`check_axis_style(AxisStyle(scaler=nan))` 都没有报错。
- K3：`Group(ds, {'A': {'num': range(2)}, 'B': {'num': []}})` 抛出 `ValueError`，之后 `raw['A']['num'] == [0, 1]`。
- K5：`ds.column[0].sample_idx = [1]` 抛出 `TypeError`，之后 `ds.sample_idx[0] == [1]`。
- K6：`Group(ds, {'A': {'num': [False, True]}}).sample_ids('A') == [0, 1]`；`select('samples', [True])` 选中了样品 1。
- K7：拼接 2 行和 3 行的两列时，抛出 NumPy 的维度 `ValueError`。
- K8：`Norm(order=0)` 抛出 `ZeroDivisionError`。
- K9：`_to_dataset(pd.DataFrame(), 4)` 抛出 `need at least one array to concatenate`；只有表头的表格能正常返回。
- K4：本次构造的数据没能触发拼接冲突，但源码中计数器先自增、后提交的顺序已确认。

---

## 六、本轮修复清单（2026-12-02 追加，请审阅方复核）

> 上面第零～五节和附录是 12-01 写的回复原文，未改。本节按审阅方最终提议的分组（R0～R4）列出已完成的修复：改了哪里、由哪条测试守着、和原建议不一样的地方。
> 每条都是先写测试、确认在旧代码上失败，再修改。逐条的「讲、读、定、测、改、验」记录在 [`kernel/kernel_log.md`](../../kernel/kernel_log/kernel_log.md)「步骤 11」和 [`gui/gui_log.md`](../../gui/gui_log/gui_log.md) 第 1 节同名小节。

### 复核方法

- 当前状态：`python -m pytest -q` 670 passed（内核 615）；`pyright src/plotlib src/plotlib_gui tests` 0 错误；`sphinx-build -W --keep-going -b html docs/api docs/api/_build/html` 零警告。
- 单条复核：`python -m pytest -q <测试文件>::<测试名>`。下表的测试都在 `tests/` 下。
- 已知问题：`tests/gui/test_gui_wiring.py` 偶发进程崩溃（访问冲突，测试本身都通过，HEAD 版本也会出现），未修，见 [`gui/gui_plan.md`](../../gui/gui_plan.md) 第 7 节第 11 条。遇到退出码非 0 而没有失败的测试，请单独重跑。

### R0 测试分目录、删 Tk 工具

| 条目 | 改动 | 怎么核对 |
| --- | --- | --- |
| B1 测试分目录 | `tests/kernel/`、`tests/gui/`、`tests/tools/`，`conftest.py` 留在根部，统一 `from conftest import ...` | 搬迁前后收集到的测试 ID 一致（当时 663 条） |
| B3 删 Tk 工具 | 删除 `tools/data_collector.py`、`tools/data_reorder_app.py` 及其测试；`tests/tools/test_groups_code.py` 改为只测 Qt 版 | `tools/test_groups_code.py::test_ordinal_names` |

### R1 内核快修（步骤 11，12 条）

| 条目 | 代码位置 | 测试 | 和原建议的差别 |
| --- | --- | --- | --- |
| K4 变换失败后计数器已推进 | `processor.py`：`DataTransformer._auto_sample_idx` 只算候选号，新增 `_commit` 在提交成功后推进计数；`apply`、`Norm` 改用它 | `kernel/test_transformer.py::test_failed_transform_keeps_sample_counter`（拼接冲突、`naming_func` 报错、名字个数不对，`apply` 和 `Norm` 都覆盖） | 用户定：成功路径不变，`naming_func` 改写样品号时照旧推进计数 |
| K5 `Column` 赋值不回滚 | `dataset.py`：`Column` 的 `name`、`unit`、`sample_idx` setter 先查类型（`_require_str`、`_require_sample_idx`）；`_set_checked` 改为任何异常都恢复 | `kernel/test_dataset.py::test_column_rejects_wrong_types_and_restores_on_any_error` | 用户定：类型只在 `Column` 入口查，不动 `update_attributes`；批量改列表时不查类型记为待定（内核计划 6.2） |
| K3 `Group` 失败时改写调用方字典 | `group.py`：`_check_group` 只校验并返回整理好的 `num`；`Group._write_back` 在配置和组名都通过后一次写回 | `kernel/test_group.py::test_failed_group_change_leaves_caller_config_alone` | 没有复制字典：成功时原地整理 `num` 是已有约定（内核计划 3.1），改为「全部通过再写回」 |
| K1 负对数轴孤立负号 | `backends/matplotlib_backend.py`：`_NegativeFormatter.__call__` 原标签为空时返回空 | `kernel/test_plotter.py::test_neglog_log_axis_has_no_lone_minus`（真实绘制，修前 117 个标签里 104 个是 `-`） | — |
| K2 `inf` / `nan` 漏检 | `style.py`：`check_linestyle`（虚线段长）、`check_axis_style`（`limits` 非空端点、`scaler`）加 `math.isfinite` | `kernel/test_style.py::test_non_finite_style_values_raise`（经公开入口 `make_axes_formatter`） | — |
| K6 `bool` 当编号 | `dataset.py` 新增 `_is_index`；`group.py`（`num`）、`processor.py`（`select` 的编号与 `'samples'`、新增 `_index_list` 处理 `indicies`）共用 | `kernel/test_processor.py::test_index_inputs_reject_bool_and_accept_numpy_ints` | 范围加上 `DataTransformer` 的 `indicies`（`[True, False]` 曾被当成布尔掩码）；`select`、`indicies` 同时放宽为收 NumPy 整数 |
| K7 行数不同的列 | `dataset.py`：`columns_to_dataset` 先校验来源，短列末尾补 NaN；`processor.py`：`_resolve_input_data` 遇到行数不同报 `ValueError`（写明各列行数） | `kernel/test_dataset.py::test_columns_with_different_row_counts` | 逐行计算报错而不补 NaN（补 NaN 会悄悄改变结果）；`Reduce` 本来就逐列汇总 |
| K8 `Norm(order=0)` | `processor.py`：`Norm` 入口先查阶数，0 报 `ValueError`，非整数报 `TypeError` | `kernel/test_transformer.py::test_norm_order_must_be_nonzero_integer` | — |
| K9 空表 | `dataloader.py`：`_read_table` 接住 pandas 的 `EmptyDataError`；`_to_dataset` 先查 0 列、0 行 | `kernel/test_dataloader.py::test_empty_tables`（空 CSV / TXT / Excel、0 行有列、只有表头合法） | 空的文本文件在 pandas 读文件时就报错，一并改成中文报错 |
| K10 悬停文字转义 | `backends/plotly_backend.py`：颜色映射散点的悬停标签放进图线 `meta`，模板写 `%{meta[0]}` | `kernel/test_scatter_map.py::test_scatter_map_backends`（悬停标签部分） | **没有做 HTML 转义**。在 Chrome 实测（`Plotly.Fx.hover`）：`%`、`<`、`&` 单独出现都显示正常；真正出错的是 `%{...}` 被当成模板；实体、标签按 Plotly 规则解释，和颜色条、坐标轴标题一致。所以只改传法。标题里的 `%{...}` 记为待定。实测数据见 `kernel_log.md` 11.10 |
| K11 杂项 | `plan.py`：`color_positions` 先算一次去重排序，柱状图各系列共用一份；`group.py`：`_auto_naming` 结果列多于输入列时提示提供 `naming`；`plotly_backend.py`：`_slider_labels_fit` 改用 `_text_width`；`processor.py`：`apply` / `Norm` / `Reduce` 的 `extended=False` 文档按实际行为改写 | `kernel/test_plan_helpers.py::test_color_positions`（`iterator` 场景）、`kernel/test_group_apply.py::test_custom_naming_with_extra_result_column`、`kernel/test_plotly_backend.py::test_slider_hides_crowded_labels` | 英文字符的宽度系数随之从 0.65 变为 0.6；数组视图不做防御性复制、`form_array` 不放宽输入，照最终裁决不做 |
| M1 两处小修 | `plot_spec.py` 新增 `_FORMATTER_BACKEND_ATTR`；`formatters.py` 的五个工厂经 `_for_backend` 记下后端，`combine_formatters` 在同一后端时传递标记；`plotter.py`：`_check_formatters` 渲染前比对；`backends/plotly_styles.py` 新增 `_ERRORS_TRACE_ATTR` 取代两处 `'_plotlib_errors'` 字符串 | `kernel/test_backend_parity.py::test_formatters_checked_before_drawing`（两个后端，五种回调和合并后的回调） | 只查库工厂造的回调，原生回调照旧；混合两个后端的合并回调不标记，不在合并时另加检查 |

### R2 桌面程序后端快修

| 条目 | 代码位置 | 测试 |
| --- | --- | --- |
| G2 零尺寸画布 | `figure_windows.py`：`ScaledCanvas.resizeEvent` 宽或高不大于 0 时跳过 | `gui/test_gui_figure_windows.py::test_matplotlib_window_scales_figure_without_resizing_it` |
| G3 最小化的图窗 | `figure_windows.py`：`FigureWindows.show` 对最小化的窗口先 `showNormal()` | `gui/test_gui_figure_windows.py::test_states_limit_and_active_window` |
| G8 错误钩子 | `wiring.py`：`install_error_hook` 防重入、主窗口已销毁时跳过、弹窗自身出错只打印 | `gui/test_gui_wiring.py::test_error_hook_survives_its_own_failures` |
| M6 忙碌提示画不出来 | `wiring.py`：`Wiring._plot` 显示提示后 `processEvents(ExcludeUserInputEvents)` 一次，`_plotting` 标记防重入；设置在让步前转好 | `gui/test_gui_wiring.py::test_busy_indicator_is_painted_before_plotting`（让步期间用定时器再点「绘制」、关表单；另做了去掉让步、去掉防重入两次变异核对） |

### R3 跨端接口（已完成的部分）

| 条目 | 代码位置 | 测试 |
| --- | --- | --- |
| M5 / G6 后端步：表单初值由后端给 | `forms.py`：`initial_curve_values`、`initial_bar_values`；`wiring.py`：`_new_plot_form` | `gui/test_gui_forms.py::test_initial_form_values`、`gui/test_gui_wiring.py::test_new_forms_fit_the_dataset` |

### 本轮没有完成的

| 条目 | 状态 |
| --- | --- |
| G1 + G7（编辑器成功后才关闭、同一分组只开一个编辑器） | 暂停：用户提出只留一个分组编辑器（单击预览、双击绑定），交互在三方讨论中，定下后按新设计做 |
| G5（状态栏详情保留调用栈） | 等前端先给 `StatusStrip.show_message` 加 `details` 参数，后端随后接上 |
| G4、G6 前端步、G9、标签表收拢 | 前端负责，进度以前端回复和交付帖为准 |
| M6 其余（结果树增量刷新、隐藏 WebEngine 的内存） | 记待办，按真实批次规模测过再定 |
| M2 / M10 异常基类、M8 工作区限宽、M9 工程契约 | 记待办或等用户、前端决定；M9 在 `.plb` 工程开工前必定 |
| M1 拆公共层、M2 改名、M3 纯面向对象建图 | 按最终裁决不做 |

本轮做的过程中新记的待定事项（内核计划 6.2）：批量改元数据列表时不查类型（K5 相关）、Plotly 标题里的模板标记（K10 相关）。
