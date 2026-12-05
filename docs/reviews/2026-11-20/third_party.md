# PlotLib 第三方代码审查

> 历次审查按工作树和提交记录。近期问题与后续建议见 [2026-11-23 复查与设计建议](#2026-11-23-复查与设计建议)。

2026-11-20 · 审查对象为 `main` 工作树，基点 `e0799fd`，包含尚未提交的后端重构。审查覆盖 `src/plotlib/`、`tests/` 和 `scripts/`，并核对了两份规划文档、包配置和上游数据归集工具。

**PlotLib 已实现以 DataSet 和 Group 为基础、面向多样品批处理的双后端绘图 API。** 同一份实验数据可以经过选择、分组计算和绘图计划，交给 Matplotlib 或 Plotly。通用性成立于约定好的“样品 × 通道”表格和公共绘图配置。入口可能少读样品，EIS 脚本可能配错频点，部分公共配置切换后端后还会改变图上的量程与标注。

## 四项目标的判定

| 目标 | 当前判断 | 可验证的边界 |
| --- | --- | --- |
| 通用格式入口 | **规定表格布局内已实现。** 相同的两样品数据分别写成 CSV、XLSX、XLS、TXT、DAT，五次读取均得到相同的数值矩阵、样品名、列标题、样品号和通道号。 | 每个样品占固定列宽，第一列标识样品，其余列首行给出通道标题。原始仪器表可先用归集工具选列并拼成此格式。绘图格式也有公共入口，线型、标记、颜色等使用标准写法，原生回调按后端编写。[读取器](../../../src/plotlib/dataloader.py#L19) · [归集工具](../../../tools/data_collector.py#L110) · [样式约定](../../kernel/kernel_plan.md#L103) |
| 以 DataSet、Group 为基础 | **已实现。** DataSet 持有数据及列元信息，Group 维护具名、有序的样品集合。计算和绘图能共用同一个 Group，绘图入口会拒绝来自另一份 DataSet 的 Group。 | Group 可省略。分组计算按配置顺序把样品交给回调，每组产生一个新样品。分组绘图的重复样品归属和顺序由计划层决定一次。[分组计算](../../../src/plotlib/group.py#L225) · [数据集身份检查](../../../src/plotlib/plan.py#L23) · [合并规则](../../../src/plotlib/plan.py#L212) |
| 植根于批量处理 | **单数据集内已实现，多文件分析流程部分实现。** 一次调用能叠加全部样品、按组出图或逐样品出图，Group.apply 能批量计算。 | 上游工具能遍历目录并归集多个文件。六个分析脚本仍各自在模块顶层加载一个输入，逐样品变换重复出现，交互脚本使用固定输出名。连续运行不同输入需要调用方编排。[目录归集](../../../tools/data_collector.py#L65) · [逐样品迭代](../../../src/plotlib/dataset.py#L335) · [交互脚本输出](../../../scripts/piezo_interactive.py#L9) |
| 多后端绘图界面 | **Python API 已实现。** 同一个 DataPlotter 提供多线、分组、逐样品 XY 和双 Y 轴四种方法，分组又有合并和分离两种模式。两个后端读取相同的 FigureSpec，返回相同形状的 DrawnFigure。 | 已有跨后端测试覆盖五个场景的图键、曲线数量、标签、顺序及坐标。最终坐标轴、图例和交互还要各自验收。Plotly 曲线滑块与 HTML 导出可用，分组翻页待做。若“界面”指桌面绘图应用，结构评估将它列为步骤 10。[绘图入口](../../../src/plotlib/plotter.py#L132) · [计划与结果](../../../src/plotlib/plot_spec.py#L26) · [跨后端断言](../../../tests/test_backend_parity.py#L70) · [桌面路线](../../kernel/kernel_plan.md#L1007) |

## 应优先修复的问题

以下问题在当前工作树通过公开入口或实际脚本复现。优先级按“读取或计算出错误数据”“绘图能否正确表达结果”“批量运行能否完成”判断。

### 1. 读取器会静默丢样品，也可能把上一份数据当作本次结果

两个样品、每样品 49 列，同时正确传入宽度 49 和系数 `1/49`。98 列通过整除检查，但 `int(98 * (1/49))` 得到 1，最终只有第一个样品的 48 个通道。后续维度校验沿用这个错误的样品数，仍会通过。另一个复现是同一 loader 先读合法 CSV，再将 `file_path` 改为 `other.json` 并调用 `load_data()`。未知后缀没有读取分支，缓存的上一个 DataFrame 被重新解析成“成功”的结果。[格式分派和计数](../../../src/plotlib/dataloader.py#L145) · [事后校验](../../../src/plotlib/dataloader.py#L195)

**建议并入步骤 7.1。** 以每样品列宽为唯一参数，整除校验后用整数除法计数。每次读取使用本次调用的局部表，对未知后缀立即报错，并接受直接传入的路径。验收至少包括两个 49 列样品都被读入、同一实例依次读 A/坏后缀/B、大小写后缀，以及选文件时取消不会终止宿主程序。Tk 可延至打开对话框时导入，方便仅装有数据处理依赖的环境使用。[当前对话框](../../../src/plotlib/dataloader.py#L73) · [现有错误格式测试](../../../tests/test_dataloader.py#L108) · [7.1 设计](../../kernel/kernel_plan.md#L953)

### 2. 两个 EIS 脚本按行配对，频率变化后仍会输出结果

Bode 的电导率比和 Nyquist 的阻抗差都按行相除或相减，并直接复制第一个样品的频率。假设两个样品分别在频率 `[100, 10]`、`[10, 100]` 上测得 `[1, 10]`、`[2, 20]`。实测 Bode 回调给出比值 `[2, 2]`。按第一个样品的频率顺序配对，结果应为 `[20, 0.2]`。Bode 也没有为结果指定 `naming`，使无量纲比值继承了输入的 `S/cm` 列标题，并被用作轴标题。[Bode 比值](../../../scripts/eis_bode.py#L135) · [Nyquist 差值](../../../scripts/eis_nyquist.py#L206) · [单位继承](../../../src/plotlib/group.py#L376)

**建议在 EIS 回调中处理频率，在 Group 中保留通用计算能力。** 对相同频点的逆序扫描可先对齐。对缺失、重复或不同的频点，在确定实验配对规则前应指出出错的样品对。Bode 显式标出比值无量纲，频率列保留 Hz。回归测试同时断言数值、频率、单位和最终轴标题。

### 3. 无峰样品会中断批处理，失败的拼接还会改变原数据集

单调的损耗角正切序列会返回形状为 `(0, 2)` 的峰表。它有两个通道，只是没有峰。下一次拼接时，`expandata` 因 `self.data.size == 0` 替换了原矩阵，却继续追加旧元数据，最终报维度不匹配。另一条路径是追加同一通道标题冲突的新样品，方法先修改目标再校验，抛错后目标已包含此次追加的列。多峰结果也需要明确选峰规则。测试序列找到幅值 3、4 两个峰，摘要图固定取第 0 行，只画出幅值 3。[数据集拼接](../../../src/plotlib/dataset.py#L181) · [峰值提取与汇总](../../../scripts/eis_bode.py#L175)

**建议分两层验收。** 容器按列数区分“尚无列”和“有列、零行”，在更新目标前验证待拼接的数据和元信息。测试首样品无峰、全部无峰，以及失败后原对象可继续正确追加。脚本需明确展示全部峰还是某一代表峰，并为无峰样品定义可读的输出。

### 4. 同名的右轴格式参数在两个后端有不同的作用范围

用 `plot_dual_y` 只给右轴配置范围 10～25、线色绿色。Matplotlib 保持左轴原范围和红线，右侧单独变更。Plotly 把两个 Y 轴都设为 10～25、两条线都设为绿色。原因是 Plotly 按左右轴遍历回调时始终传入整个 Figure，公共工厂再更新全部 Y 轴或全部 Scatter。另一条边界是 Matplotlib 的双 Y 布局仅创建左图例，对右侧调用图例字号工厂时会收到 `None` 并报错。[Plotly 回调分发](../../../src/plotlib/backends/plotly_backend.py#L89) · [轴工厂](../../../src/plotlib/formatters.py#L207) · [线工厂](../../../src/plotlib/formatters.py#L293) · [Matplotlib 图例](../../../src/plotlib/backends/matplotlib_backend.py#L158)

**建议把规划中的“目标轴”提升为正确性修复。** 公共工厂应能定位具体轴和所属曲线，原生整图回调继续接收 Figure。用左右量程相差一个数量级的样例，分别断言两侧的范围、线色，并让不支持的图例目标给出明确结果。

### 5. Matplotlib 对象属性正确时，最终图上的刻度和图例仍可能不可读

- **负号刻度丢失数值。** 两点负 X 数据使用 `plot_xy(neglog_x=True)`，调用 Agg 的 `canvas.draw()` 后，X 刻度文字全部为 `-`。当前包装函数直接调用原 ScalarFormatter，原 formatter 没有收到本轮刻度位置。双 Y 图同时启用两个 X 标志还可能重复添加负号。应在实际绘制后断言数字及负号，并只处理一次共享 X 轴。[负号刻度实现](../../../src/plotlib/backends/matplotlib_backend.py#L230) · [现有负号测试](../../../tests/test_plotter.py#L419)
- **更新线样式会把图例移出画布。** 在 1000 × 800 像素的图上使用 `lines_formatter` 后，图例左下角从约 `(757, 383)` 移到 `(468882, 244011)`。重建图例时，已经转换过的包围框又被当作锚点转换。两个 EIS 脚本的分组图都使用这一入口。验收需要同时检查图例句柄样式和渲染后的图例位置。[图例重建](../../../src/plotlib/backends/matplotlib_backend.py#L220) · [当前样式断言](../../../tests/test_plotter.py#L170) · [Bode 分组图](../../../scripts/eis_bode.py#L118)

## 对照 backend plan 和 structure review 的进度

| 原定事项 | 当前工作树 | 建议验收点 |
| --- | --- | --- |
| 步骤 1～5、6.1～6.7，统一分组、计划、结果和后端 | 架构主干已成立。旧 InteractivePlotter 已移除，`import plotlib` 实测未加载 pyplot 或 Plotly。4.5“结果自动配 Group”已明确取消。 | 保留“入口 → 计划 → 两个渲染器”分工，在公共工厂和后端补上上述行为断言。[结构确认](../../kernel/kernel_plan.md#L894) · [后端工厂](../../../src/plotlib/backends/__init__.py#L12) |
| 6.8，Plotly 分组翻页 | **待实现。** 分离模式当前每组一个独立 Figure。`add_slider` 控制单张图中的曲线，尚无 `add_group_slider`。旧入口的 10 条 xfail 随迁移删除，进度总表仍保留旧标记说明。 | 按已定设计将每个 FigureSpec 作为一页。用交叠分组验证页内顺序和样式、初始可见性、滑块掩码和两类滑块的误用提示。跨后端按页比较，不再假设两边原生 Figure 数量相同。[6.8 验收约定](../../kernel/kernel_plan.md#L913) · [当前滑块](../../../src/plotlib/plotter.py#L147) · [现有对照测试](../../../tests/test_backend_parity.py#L77) |
| 7.1～7.3，数据入口、逐样品变换、公开排序 | **仍待完成。** 当前 4 个脚本共有 5 处 `iter('samples')` 循环手工拼接，两个 EIS 脚本还直接调用私有列排序。现有 Group.apply 已能做组内多样品运算。 | 7.1 同时修正读取正确性。7.2 用手写循环作参照，验证逐样品变换保留原样品号、顺序、列标题和数值，包括零行结果。7.3 给现有排序一个公开入口。[7.2 与 7.3](../../kernel/kernel_plan.md#L978) · [Bode 调用](../../../scripts/eis_bode.py#L158) · [Nyquist 调用](../../../scripts/eis_nyquist.py#L184) |
| 8，脚本可复现 | **人工控制输入后可跑，尚无常规脚本测试。** 脚本在导入时开始工作，交互脚本会向当前目录的 `output/output.html` 写入。 | 提取可传路径的 `main`，给有导出的脚本传输出路径，保留现有交互用法。用仓库测试运行六个样例，再串行处理两个输入，检查结果可区分。[步骤 8](../../kernel/kernel_plan.md#L996) · [测试范围说明](../../../tests/README.md#L322) |

## 其余值得排期的改进

- **Plotly 最低版本。** 包声明 `plotly>=6.1`，后端初始化模板时无条件写入 `minorloglabels`。上游文档标明该字段从 6.3 开始提供。本轮在 7.1.0 运行，低版本结论来自依赖声明、调用路径和上游版本说明。可提高下限或为旧版本省略该字段，给声明的最低版本加一次构造和绘图测试。[包配置](../../../pyproject.toml#L19) · [模板](../../../src/plotlib/backends/plotly_backend.py#L207) · [Plotly 版本说明](https://plotly.com/python/log-plot/#controlling-minor-log-labels)
- **批量取列随样品数二次增长。** 每样品两通道、只生成普通多线计划时，50、100、200 个样品分别产生 5,053、20,103、80,203 次列视图访问。每条线都从头寻找 X、Y，计算色带位置时还对每个样品重建集合。可在每次建计划时建立一次“样品号、通道号 → 列”的索引并复用有序样品表。用访问次数和输出等价性验收，避免硬件计时干扰。[取数与配色](../../../src/plotlib/plan.py#L19)
- **选样和改单位会绕过部分约束。** 只有样品 0 时，`select('samples', [0, 7])` 成功返回 0。直接改一个样品的 `Column.unit` 也能打破同通道列标题一致的约定，绘图仍用第一列标题标整条轴。建议明确选择缺失编号时的语义，为统一修改通道标题或拒绝冲突提供公开路径。[选择逻辑](../../../src/plotlib/processor.py#L165) · [单位 setter](../../../src/plotlib/dataset.py#L50) · [计划取轴标题](../../../src/plotlib/plan.py#L66) · [术语约定](../../glossary.md#L22)
- **补齐公共样式的适用范围。** 分组 `color` 已用于线、散点和柱，分组 `marker` 用于散点时仍被忽略。Plotly 的线工厂给纯散点指定 `linecolor` 时改的是隐藏的线色，点仍显示原色。两种后端的轴工厂还都会写死刻度宽度 3。建议按画法核对实际可见的属性，并让工厂缺省值保留构造器的 `tick_width`。规划中的 Plotly 上 X 轴和跨后端组合 formatter 可独立排期。[分组样式](../../../src/plotlib/backends/plotly_backend.py#L79) · [刻度宽度](../../../src/plotlib/formatters.py#L137) · [散点格式](../../../src/plotlib/formatters.py#L279) · [已知待办](../../kernel/kernel_plan.md#L188)

## 本次验证记录

- **仓库测试。** Windows，Python 3.14.3、Matplotlib 3.10.8、Plotly 7.1.0。运行 `python -m pytest -q -p no:cacheprovider -ra`，指定独立临时目录，得到 **428 passed**，无跳过或预期失败。其中 6 项通过 Kaleido 实际渲染 Plotly.js 以检查轴界。另以 `--cov=plotlib --cov-branch` 重跑仍全部通过，语句与分支合并覆盖率为 **96%**。现有文件格式参数化测试覆盖 CSV、XLSX、TXT，本轮额外使用小型旧版二进制 XLS 和空白分隔 DAT 验证相同布局。[格式用例](../../../tests/test_dataloader.py#L61) · [渲染用例](../../../tests/test_formatters.py#L225)
- **从文件到两种图。** 写入三样品 CSV，以有交叠的 `[2, 0]` 与 `[0, 1]` 建组，按书写顺序计算“第二个减第一个”。将结果 DataSet 直接绘图，两边实际 artist/trace 都得到 `[-7, -14]`、`[3, 6]`。Matplotlib 完成画布渲染，Plotly 加单曲线滑块后生成 HTML。这条链同时核对了样品角色、派生元数据和曲线数值。
- **六个现有脚本。** 在临时目录写真实 CSV，运行原脚本，仅替换文件选择和 `plt.show()`，Matplotlib 使用 Agg。两类 EIS 各用 18 个样品，压电和选择示例各 10 个，拉伸 2 个。Bode、Nyquist、压电静态、拉伸分别生成 **13、56、49、2** 张图。选择示例完成计算，压电交互脚本写出并读回含 **10 条 trace、10 档滑块**的 HTML。脚本验证覆盖文件读写和图对象，使用合成数据，未人工操作桌面窗口或浏览器中的侧栏联动。

**建议顺序。** 先修复丢样品、EIS 错配与误标、零行拼接，并用最终渲染结果锁定刻度、图例和右轴行为。随后按 6.8 的既定设计实现分组翻页，将步骤 7～8 的路径入口和脚本测试接入日常回归。现有计划层和两个渲染器可以承载这些修改。

## 55576fb 复审

2026-11-20 · 对照上一版 `d41d98f` 与当前版 `55576fb`。提交涉及 30 个文件。在独立临时目录运行两个提交的完整测试，旧版 **428 项通过**，新版 **520 项通过**。使用相同的合成数据对照加载、拼接、右轴回调和分页结果，另外用 Matplotlib Agg 检查实际刻度文字和图例位置、用 Kaleido 核对 Plotly 的实际坐标范围。

**现有分层可以保留。** 本次统一的是样式对象及其叠加顺序。选列、分组和画什么图仍由 `DataPlotter` 与计划层决定，后端负责把样式应用到实际图上。优先补的回归是数字样品名、Plotly 全局标记和分步设置对数轴范围。

### 两版的关键变化

| 模块 | `d41d98f` | `55576fb` |
| --- | --- | --- |
| 样式接口 | 构造器和格式化器接收各自的散参数，预设用图例位置、刻度格式和轴色等独立字段。 | 公共样式按主题归入 `LineStyle`、`AxisStyle`、`FrameStyle`、`LegendStyle` 和 `TickStyle`。图例和边框按库默认、版式预设、用户显式设置依次叠加。分组字段在计划层转成 `LineStyle`。Plotly 的线宽、标记大小和图例字号按磅输入，再按 DPI 换算。[样式定义](../../../src/plotlib/plot_spec.py#L35) · [预设叠加](../../../src/plotlib/layouts.py#L57) · [分组转换](../../../src/plotlib/plan.py#L260) |
| 回调与双 Y 轴 | Plotly 的三个格式回调都接收整个 Figure，单独设置右轴范围会同时修改左轴。双 Y 轴图例只收左线。 | 轴回调接收轴名和 Figure，线回调接收对应的 trace 列表，图例回调接收共享图例。实测只给右轴设 `(10, 25)`，左轴保留自动范围。两条线都进图例，各标对应通道标题，图例标题默认是样品名。旧版自定义回调 `fn(fig)` 需要按用途调整签名。[回调分发](../../../src/plotlib/backends/plotly_backend.py#L218) · [双轴计划](../../../src/plotlib/plan.py#L151) |
| Plotly 多页结果 | 每份计划生成一个独立的 Figure。 | 分组分离、逐样品 XY 和逐样品双 Y 轴共用一个 Figure，默认只显示第一页。两样品实测仍有两个 `DrawnFigure`，底层 Figure 数量和整图回调次数都从 2 变成 1。原来逐项遍历 `figures` 导出独立图的代码需要按新语义迁移。翻页由 `add_page_slider()` 提供。[页面分发](../../../src/plotlib/plotter.py#L138) · [多页渲染](../../../src/plotlib/backends/plotly_backend.py#L70) |
| 数据层 | 两个各占 49 列的样品只读入一个。加载器复用遇到未知后缀会返回上一份数据。零行样品插在首位会破坏拼接。 | 三项均复测通过。两样品读入 96 个数据列，未知后缀抛 `ValueError`，零行样品的两列保留并在拼接时补 `NaN`。单位冲突时目标数据和列元数据恢复到拼接前。[文件读取与计数](../../../src/plotlib/dataloader.py#L150) · [拼接与恢复](../../../src/plotlib/dataset.py#L181) |
| 渲染与依赖 | Matplotlib 负号刻度可能只显示 `-`，线回调触发的图例重建可能把图例移出画布。包声明 Plotly 最低版本为 6.1。 | 同一用例实际渲染后，负号刻度显示数值，线回调前后图例位置一致。包声明的 Plotly 下限已改为 6.3，本次运行的版本为 7.1.0。[Matplotlib 图例](../../../src/plotlib/backends/matplotlib_backend.py#L199) · [负号刻度](../../../src/plotlib/backends/matplotlib_backend.py#L279) · [依赖声明](../../../pyproject.toml#L23) |

### 已复现的回归

1. **高｜数字样品名会中断双 Y 轴和 Plotly 翻页。** 同一份 CSV 用 `101`、`102` 作样品名，读取后样品名为浮点数。旧版两个后端都能画双 Y 轴。新版替换图例标题的 `{name}` 时直接传入数字，两个后端都抛 `TypeError`。新版 Plotly 的逐样品 XY 可以生成图，调用 `add_page_slider()` 时又会对数字取长度而报错。建议在计划层统一生成显示用的样品名，回归测试覆盖真实 CSV 和两个后端。[图例标题](../../../src/plotlib/plan.py#L209) · [滑块标签](../../../src/plotlib/backends/plotly_backend.py#L383)
2. **高｜Plotly 全局标记使绘图器无法初始化。** `DataPlotter(..., backend='plotly', lines=LineStyle(marker='diamond'))` 在创建模板时重复传入 `marker_symbol`。修复后需要检验折线实际显示标记，因为仅有标记样式的纯线 trace 还需要显示标记的绘制模式。[模板构造](../../../src/plotlib/backends/plotly_backend.py#L303) · [折线绘制模式](../../../src/plotlib/backends/plotly_backend.py#L165)
3. **高｜Plotly 对数轴分步设置范围会使用错误单位。** 同一个 `AxisStyle` 设置 `scale='log'` 和 `limits=(10, 1000)` 时，实际对数坐标范围为 `(1, 3)`。用 `combine_formatters` 先设对数尺度、再设相同范围，实际渲染为 `(10, 1000)`。范围需要在应用时结合轴的当前尺度换算。分别测试双端范围和单端范围，并直接断言渲染结果。[回调构造](../../../src/plotlib/formatters.py#L126) · [范围转换](../../../src/plotlib/style.py#L356)
4. **中｜分页会隐藏整图回调添加的共享参考线。** 通过 `figure_formatter` 添加的参考线在安装滑块前可见。安装后，实测所有档位都把它设为隐藏。滑块只从各页计划登记的曲线生成可见性。应为共享辅助 trace 明确保留规则，并验证翻页前后可见性。[分页滑块](../../../src/plotlib/backends/plotly_backend.py#L341)

### 尚未闭环的行为

- **柱图改色问题在两版都存在。** 把公共线条格式化器传给柱图并指定颜色，Matplotlib 抛 `AttributeError`，Plotly 保持原色。分组配色能在建图时给柱图设置颜色。[线条格式化器](../../../src/plotlib/formatters.py#L213)
- **Bode 脚本仍需处理全部样品无峰。** 旧版在拼接时中断，新版容器可以拼接完毕，但脚本随后固定读取峰值表的第 0 行，仍抛 `IndexError`。EIS 频点对齐、比值单位和选峰规则继续按原计划单独处理。[峰值汇总](../../../scripts/eis_bode.py#L172) · [审查修复范围](../../kernel/kernel_plan.md#L914)

## 1.0 发布前复审和建议 diff

2026-11-20 · 审查对象为 `55576fb` 之后的当前 1.0.0 工作树。本轮逐文件读过 `src/` 和 `tests/`，基线为 **549 项测试通过，覆盖率 96%**。用独立安装的 wheel 验证了 Matplotlib、Plotly、滑块和 HTML 导出。以下 diff 是待实施的建议，针对性用例在临时进程中验证过。源码和仓库测试尚未应用这些修改。

### 1. XYY 共用 X 轴的约定

`plot_dual_y()` 按样品 ID 生成图，同一幅图的左右曲线来自同一样品。左右可以读取不同的 X 通道 ID，例如压电脚本分别取位移时间和电压时间。这两列可以有各自的采样点，共轴要求它们表达相同物理量、使用相同单位，并采用相容的轴变换。实测同一样品的左右 X 列分别用秒和毫秒时，两个后端都会原样绘制各自的数值，并用左侧单位标轴。建议继续支持两个 X 通道，按上述约定选择输入。多样品叠图的通道标题通常由 `DataSet` 校验，手动单独修改某列单位仍能绕过这一校验。[双 Y 绘图计划](../../../src/plotlib/plan.py#L151) · [压电脚本](../../../scripts/piezo.py#L159) · [通道单位校验](../../../src/plotlib/dataset.py#L273)

### 2. 批量选样和新样品编号

`select('samples', [0, 77])` 遇到不存在的 77 时应报告缺失编号。自动分配样品号时同时考虑累计结果，保留显式指定编号的合并语义。验收用例包括先显式写入样品 2、再触发自动分配，输出编号为 `[2, 3]`。由 `naming_func` 指定样品 2 后再调用 `Norm(new_sample=True)`，结果也应为 `[2, 3]`。[选样入口](../../../src/plotlib/processor.py#L151) · [编号分配](../../../src/plotlib/processor.py#L594)

```diff
--- a/src/plotlib/processor.py
+++ b/src/plotlib/processor.py
@@
                         sample_idx_list = list(select_rc[i+1])
+                        missing = set(sample_idx_list).difference(dataset_for_select.sample_idx)
+                        if missing:
+                            raise ValueError(f"找不到样品号：{sorted(missing)}")
                         varlist_idx = [idx
@@
         elif new_sample:
-            data_sample_idx = self._next_new_sample
-            self._next_new_sample += 1
+            max_result_id = max(
+                (idx for idx in self.result_dataset.sample_idx if idx is not None),
+                default=-1,
+            )
+            data_sample_idx = max(self._next_new_sample, max_result_id + 1)
+            self._next_new_sample = data_sample_idx + 1
             self.num_samples += 1
```

### 3. 保留表头文本，数值缺失继续转成 NaN

Pandas 的默认缺失值规则会把样品名 `NA` 或列标题 `N/A` 变成缺失值。读取阶段保留表头原样，数值区继续由现有的 `pd.to_numeric(errors='coerce')` 转换。样品名为空时建议报告其在文件中的列号。验收用例覆盖 `NA`、`N/A`、`001`、空样品名和数值区的缺失值。[文件读取与转换](../../../src/plotlib/dataloader.py#L139)

```diff
--- a/src/plotlib/dataloader.py
+++ b/src/plotlib/dataloader.py
@@
     if suffix == '.csv':
-        return pd.read_csv(path, low_memory=False, header=None, dtype=str)
+        return pd.read_csv(path, low_memory=False, header=None, dtype=str, keep_default_na=False)
     if suffix in ('.xlsx', '.xls'):
-        return pd.read_excel(path, header=None, dtype=str)
+        return pd.read_excel(path, header=None, dtype=str, keep_default_na=False)
@@
-        return pd.read_csv(path, sep=r'\s+', header=None, dtype=str)
+        return pd.read_csv(path, sep=r'\s+', header=None, dtype=str, keep_default_na=False)
@@
-    dataset.names = [table.iloc[0, start] for start in starts for _ in range(channels)]
+    sample_names = table.iloc[0, list(starts)].tolist()
+    for column, name in zip(starts, sample_names):
+        if not isinstance(name, str) or not name.strip():
+            raise ValueError(f"第 {column + 1} 列的样品名为空。")
+    dataset.names = [name for name in sample_names for _ in range(channels)]
```

### 4. Plotly 的刻度间距和轴范围

`TickStyle(label_pad=4)` 在 Plotly 6.3.0 和 7.1.0 都能复现校验错误，`ticklabelstandoff` 需要整数像素。显式传入 `limits` 时，本次两个端点替换原来的范围，`None` 的一侧恢复自动。只改 `scale` 时，仍按新轴类型换算原来的边界。[刻度转换](../../../src/plotlib/style.py#L545) · [轴范围更新](../../../src/plotlib/backends/plotly_styles.py#L33)

```diff
--- a/src/plotlib/style.py
+++ b/src/plotlib/style.py
@@
     if ticks.label_pad is not None:
-        native['ticklabelstandoff'] = px(ticks.label_pad)
+        native['ticklabelstandoff'] = round(px(ticks.label_pad))

--- a/src/plotlib/backends/plotly_styles.py
+++ b/src/plotlib/backends/plotly_styles.py
@@
-    if is_log != was_log:
+    native = translate_axis_style(style, 'plotly', letter, log=is_log)
+    if style.limits is not None:
+        native.setdefault('range', None)
+        native.setdefault('autorange', True)
+        native['autorangeoptions'] = (
+            {'minallowed': None, 'maxallowed': None}
+            | native.get('autorangeoptions', {})
+        )
+    elif is_log != was_log:
         _convert_bounds(current, _to_log if is_log else _from_log)
-    fig.update_layout({axis: translate_axis_style(style, 'plotly', letter, log=is_log)})
+    fig.update_layout({axis: native})
```

把刻度转换用例中的 `ticklabelstandoff` 单独断言为 `round(5 * PX)`，再通过绘图器或格式化器验证能应用到实际 Figure。范围回归用 Kaleido 核对 `(5, None) → (None, 30)` 时下界恢复自动，以及 `(-1, 30) → log + (1, 30)` 时成功采用新范围。[刻度用例](../../../tests/test_style.py#L398) · [范围渲染用例](../../../tests/test_formatters.py#L349)

### 发布判断与其余已知事项

现有架构可以定型。建议落实上面第 2～4 条，在最终提交上重跑测试并重新构建发布包，第 1 条沿用同一样品、X 通道可分别指定的约定。

- **PyPI。** `plotlib` 已由另一个项目占用，公开版本为 `0.3`。若发布到 PyPI，需确定发行名。项目名与 Python 导入名可以保留。[PyPI 上的 plotlib](https://pypi.org/project/plotlib/)
- **源码发行包。** 本轮的 `sdist` 能重建 wheel，但附带的测试因缺少 `tests/conftest.py` 和 `tools/` 而出现 4 项收集错误。若源码包要支持运行测试，应包含这两处。
- **低优先级边界。** 单位冲突导致 `expandata()` 回滚时，数据和列元数据恢复，但原先的 `status='loaded'` 会变成 `'written'`。Matplotlib 对数轴的局部 `TickStyle(minor=True)` 也可能无法覆盖全局 `minor=False`。这两项在当前工作树均已复现，可单独补回归。[拼接回滚](../../../src/plotlib/dataset.py#L200) · [次刻度覆盖](../../../src/plotlib/backends/matplotlib_styles.py#L110)
- **原计划中的后续工作。** 柱图和散点图的格式化，以及步骤 8 的脚本可复现性、EIS 频点对齐和 Bode 无峰处理，继续按原计划排期。[脚本处理范围](../../kernel/kernel_plan.md#L914) · [已排期的格式化事项](../../kernel/kernel_plan.md#L1081) · [步骤 8](../../kernel/kernel_plan.md#L1218)

## 2026-11-23 复查与设计建议

本轮审查覆盖 `src/plotlib/`。最初复现 14 项问题。后续复查又发现，新增样品后的编号分配、两种取列入口的校验、双端自动范围恢复，以及范数的复数和负阶计算均有额外的边界需要验证。最终工作树通过 591 项测试，历次复现用例均通过。

问题集中在组件交界处。计算本身正确时，结果仍可能被归到错误样品。坐标范围第一次计算正确时，后续添加的曲线仍可能被裁掉。建议保留 `DataSet → 筛选与变换 → 绘图计划 → 渲染后端` 的分层，明确各层拥有的数据、更新生效的时机以及调用者能观察到的结果。

### 修复收益与维护成本

按实际使用频率、出错后果和修复成本决定投入。为边缘场景增加长期维护负担前，先确认它是否属于公开接口承诺。

- **优先保护实验数据和图示的正确性。** 样品号撞号、排序后取到旧列、失败后留下部分结果，都可能让批处理继续运行并生成错误结果。即使触发频率不高，也值得通过统一取列和先校验后更新来解决。
- **低成本的边界处理可以保留。** 用 `np.asarray` 统一处理回调的标量和数组，用一个判断识别空 `tickformat`，就能覆盖公开接口中的行为。`complex64` 的极端幅值很少见，现有的统一类型提升能处理该用例，单个回归测试就足以保护这一行为。
- **用支持范围控制高成本的边缘组合。** 为罕见样式组合引入额外层次、专用流程或多个版本分支前，先判断是否有实际用途。例如，若自定义非线性轴需要依赖绘图库私有接口来追求精细的次刻度效果，可优先采用原生默认定位，并说明适用范围。收窄已公开的行为时，应按接口变更评估兼容性。

### 按功能选用的设计原则

| 设计点 | 约定 | 对应问题 |
| --- | --- | --- |
| **一次取列使用同一份数据与元数据** | `DataSet` 管理当前列顺序及派生索引。变换和绘图在操作开始时校验源数据，解析出本次使用的数据、单位、样品号和列位置。按位置与按 `Column` 取列遵守同一套校验。`Column` 来自多个数据集时，分别校验其来源。结果的默认元数据从本次已解析的输入推导，并允许调用方显式覆盖。 | 排序后仍读取旧列，按 `Column` 取列绕过单位校验。 |
| **区分样品号、通道号与列位置** | 负索引在入口转换为非负位置。`father_idx` 记录直接来源，`initial_idx` 保留原始列位置。分配新样品号时，以当前源数据、实际输入及已有结果为范围查重。使用独立数据集的列时，应明确相同样品号如何解释，并将规则写入接口说明和测试。 | 跨样品计算被合并到样品 0，源数据追加后撞号，来源索引指向错误层级。 |
| **校验完成后再更新结果** | 有状态操作先构造候选结果并完整校验，再更新公开状态。筛选失败后保留上一次结果及继续筛选的能力。索引校验失败后，已有视图保留上次成功的映射。绘图失败时关闭本次调用创建的图窗，并保留上一次成功的绘图结果。 | 筛选失败后留下部分结果，索引视图读到未通过校验的映射，批量绘图失败后残留图窗。 |
| **明确数值类型与结果形状** | 在计算入口明确接受的类型、维度和参数范围。对标量、一维数组和二维数组统一约定结果形状。对范数这类运算，分别考虑整数平方、复数取模、阶数正负，以及零、NaN 和无穷大。判断稳定性时同时检查最终结果、中间值的类型和缩放方式。 | Python 标量返回值报错，整数平方溢出，复数虚部丢失，负阶下溢，`complex64` 取模溢出。 |
| **公共样式定义意图，后端负责实现** | 先为省略、显式清除、指定值定义语义，再交给后端转换。轴范围要明确本次计算和后续添加数据时的行为。入口校验单字段取值，回调完成后校验最终配置中的选项组合。两个后端能表达的公共行为采用相同约定，原生差异写进对应选项的说明。 | 两端恢复自动后新增曲线仍被裁掉，Plotly 将空 `tickformat` 当成显式格式，非线性轴采用线性次刻度。 |
| **格式器组合保留逐点样式** | 在同一属性允许标量和数组时，明确两种形式各自的输入和保留规则。散点切换空心与实心时保留逐点填充色。只改透明度或形状时保留当前颜色。两个后端各自处理原生对象，按相同的用户操作验证结果。 | Matplotlib 恢复填充时丢失逐点颜色，Plotly 将颜色数组用于标量条件判断。 |

### 开发与验收

1. **实现前写清成功条件和失败后的状态。** 对新入口或行为变更，用一条可手算的样例写明输入、预期输出、异常和重试结果。例如，样品号为 `0`、`3`，创建变换器后再追加样品 `4`，跨样品计算应分配 `5`。断言结果数值、样品号与单位。源数据和结果的检查分别放在各自的责任层。
2. **用有区分度的数据检查状态转换。** 使用稀疏且无序的样品号、数值不对称的列和不同单位，覆盖筛选失败后重试、排序或追加后再次取列、格式器连续覆盖。把已复现问题和最接近的边界放在同一组参数化用例，便于看出同一次修复对其他输入的影响。[筛选用例](../../../tests/test_processor.py) · [变换用例](../../../tests/test_transformer.py)
3. **跨后端比较用户看到的结果。** 计划层断言选中了哪一列、轴归属以及完整的 X/Y 数据。后端层用 Matplotlib 的 `canvas.draw()` 和现有的 Kaleido 渲染测试核对轴范围、刻度文字、图例位置和点样式。对样式组合同时断言被修改的对象以及同图中其他对象的预期状态。绘图回调失败时，额外检查已打开图窗的数量和已保存的图。[后端对照](../../../tests/test_backend_parity.py) · [刻度与范围用例](../../../tests/test_formatters.py)
4. **按风险决定验收深度。** 从公开入口复现受影响的行为，选择最有区分度的相邻用例。会静默改变数值、单位、样品归属或图示的改动，应核对最终结果并运行全量测试。简单边界可用一条针对性断言覆盖。覆盖率用于定位未执行的分支，验收以输出和失败后状态的断言为准。

**建议落地顺序。** 下次修改数据层时，优先统一取列、元数据解析和结果更新的约定。下次增加画法或格式参数时，在样式定义中写明省略、覆盖和清除规则，并用实际渲染结果验收。按功能逐步落实到现有模块和测试。

## 2026-11-30 Session 与前端接线独立复核

本轮覆盖 G4 到 G4.5 的 Session 动作、绘图请求与表单回填、主窗口接线、结果目录及图窗。使用独立生成的小型 CSV，在 Windows 上从主窗口菜单和按钮走实际流程，并对照 Session 里的批次配方和图对象。导出和工程读写按现有路线作为后续功能验收。[GUI 工作计划](../../gui/gui_plan.md#L236)

### 已验证的流程

| 前端操作 | 验证结果 |
| --- | --- |
| 从菜单导入两个数据集，再开数值预览 | 两份同名 CSV 得到独立的编号。第二份数据有 5 行、4 个数值列，预览第 4 行的首个 Y 值为 `106`，与原文件一致。 |
| 按组绘图后修改组成员 | 之前的批次仍保存绘图时的成员 `[0]`。用批次配方重画，得到原样品的 Y 值 `[0, 2, 4, 6, 8]`，并恢复原图尺寸与轴范围。 |
| 隐藏、恢复、关闭和删除图窗 | 目录显示对应状态。隐藏后恢复沿用同一个窗口。关闭后可从目录重建画布。删除批次同时移除结果目录项和窗口。 |
| Plotly 按样品绘制三页 | 一个窗口和一个「全部页」条目。允许 QtWebEngine 启动渲染进程后，在页面内读到三个滑块步进和初始页 `0`。隐藏再恢复保留原网页对象，删除批次清理页面文件。受限环境的普通本地 HTML 对照页同样无法加载。 |
| 模块和发行包 | 干净进程可导入 `Session`、`forms` 和 `views`，未加载 PySide6。隔离构建的 wheel 包含 GUI 启动命令、QSS、两个箭头图标和中英文文案。 |

### 复现问题与验收建议

1. **GUI 安装依赖缺失。** wheel 的 `gui` extra 只声明 PySide6，Plotly 由 `interactive` extra 声明。模拟环境缺少 Plotly 时，核心库和 Session 都能导入，但 `plotlib_gui.__main__ → wiring → figure_windows` 在创建主窗口之前因导入 Plotly 而失败，Matplotlib 用户也无法启动。若桌面程序默认提供两种绘图后端，可让 `gui` extra 一并安装 Plotly，并在只安装 `.[gui]` 的环境里验收程序入口。若要支持只装 Matplotlib 的桌面程序，则需延迟导入并在界面对 Plotly 选项做可用性处理。[安装配置](../../../pyproject.toml#L20) · [图窗依赖](../../../src/plotlib_gui/figure_windows.py#L20)

2. **分组编辑窗口会挡住目录。** 从 A 打开分组编辑器后，Qt 窗口级鼠标点击 B，当前选择仍是 A。关掉编辑器后，同一个位置可以切到 B。现有回归用 `set_current()` 切换，覆盖的是提交绑定的数据集编号。按既定验收，可从接线层用非模态窗口，保留打开时捕获的 ID，再补「实际点击 B 后确认，修改落在 A」的测试。[接线](../../../src/plotlib_gui/wiring.py#L230) · [现有测试](../../../tests/test_gui_wiring.py#L144)

3. **曲线菜单切换未更新新增图层的默认画法。** 打开「折线图」，保留窗口，再从菜单点「散点图」并添加图层，前后两层仍都是折线。共用曲线表单并保留草稿符合当前约定。复用时应把这次菜单选择传给新增图层的默认值，同时保留现有图层与设置。反向从散点切到折线也应验收。[前端约定](../../gui/gui_plan.md#L525) · [表单复用](../../../src/plotlib_gui/wiring.py#L275) · [新增图层](../../../src/plotlib_gui/panels/curve_plot_form.py#L286)

4. **正式导出需要从批次配方取得独立画布。** 在最新的 `ScaledCanvas` 上，缩放窗口后图的物理尺寸保持 `6 × 4` 英寸。直接保存当前共享 Figure 时，PNG 仍会随窗口从 `720 × 480` 像素变为 `578 × 385` 或 `398 × 265` 像素。关闭窗口并完成 Qt 对象销毁后，对批次内同一个 Figure 执行 `savefig()` 会报 `ScaledCanvas` 已销毁。用批次保存的数据集、分组快照和请求重画，则能恢复原样品、物理尺寸及轴范围，并生成 PNG。这条在接正式导出时验收，覆盖窗口打开、缩放、隐藏、关闭，以及绘图后改组或切换到另一个数据集。工具条保存当前视图的行为也需要与正式导出区分清楚。[缩放画布](../../../src/plotlib_gui/figure_windows.py#L42) · [批次配方](../../../src/plotlib_gui/records.py#L67)

5. **同名数据集在表单中难以区分。** 导入 `A/data.csv` 和 `B/data.csv` 时，目录和绘图下拉都显示两条 `data.csv`，当前提示也只有文件名。编号保证操作落到选中的条目，但两份数据的数值可以完全不同。可在同名时为下拉和悬停信息补上可辨识的来源，目录行继续显示数据集名称。[视图转换](../../../src/plotlib_gui/views.py#L27) · [目录提示](../../../src/plotlib_gui/panels/catalog.py#L70)

6. **数据集改名后，已有批次仍显示旧名，直到下一次图窗事件。** 用 `Session.rename_dataset()` 改名后，结果标题仍是旧名。隐藏图窗触发结果刷新后，标题才变成新名。将重命名接入 GUI 时应同时刷新结果标题，保持当前选中项、展开状态和图窗编号。[改名动作](../../../src/plotlib_gui/session.py#L127) · [刷新接线](../../../src/plotlib_gui/wiring.py#L97) · [结果标题](../../../src/plotlib_gui/views.py#L154)

7. **Matplotlib 的中文组名缺字。** 以「对照组」为类别提交柱图，实际绘制画布时，X 轴标签的字体族只有 `Arial`，三个中文字形均报缺失。本机已安装中文字体。按已定的库字体列表方案验收时，应同时看窗口画布和正式导出中的中文分组、样品及轴标题，并保留用户显式设置的字体。[前端字体规范](../../gui/gui_design_prompt.txt#L7) · [现有观察](../../gui/gui_plan.md#L738)

### 上线前的前端验收

- 先验证按文档安装 GUI 后可启动，再关闭分组窗口模态和曲线菜单默认值这两个交互问题。
- 正式导出接线时，从文件菜单、图形行和批次行分别打开导出对话框。Plotly 的图形行「全部页」和批次行都可传 `key=None`，按 `scope` 区分。当前文件菜单中的导出项禁用，结果目录的导出信号没有打开对话框。工程读写、分组方案读写按既定路线验收。[导出信号](../../../src/plotlib_gui/panels/catalog.py#L398) · [后续路线](../../gui/gui_plan.md#L424)

### 复核记录

- 全量 pytest 报告 `651 passed`，其中一次复跑在输出汇总后以 Windows 访问冲突 `0xC0000005` 退出。排除 8 项标记为 `render` 的用例后，`643 passed`，退出码为 0。GUI 与 Session 相关的六个测试文件单独重跑 `30 passed`，退出码为 0。通过程序入口分别画 Matplotlib 和 Plotly，保留图窗并关闭主窗口，两个独立进程的退出码也均为 0。现有证据将访问冲突定位到全量测试进程退出阶段，具体来源待查。`pyright src/plotlib src/plotlib_gui tests` 为 0 错误。[Session 测试](../../../tests/test_gui_session.py) · [接线测试](../../../tests/test_gui_wiring.py) · [图窗测试](../../../tests/test_gui_figure_windows.py)
- 本轮的实测使用 Windows 离屏 Qt。跨显示器的高 DPI 切换和真实桌面的视觉检查仍按工作计划验收。[后续验收](../../gui/gui_plan.md#L28)

## 2026-12-01 组件归并与后端修复复验

本轮从当前工作区复验 `panels/` 归并后的主程序、Session 接线、图窗和发行包。用两份同名但数值不同的 CSV 走菜单和按钮，切换目录时把鼠标事件交给顶层 `QWindow`，并用独立进程核对 Plotly 页面和程序退出。[组件文件索引](../../gui/gui_components.md#组件文件) · [后端处理记录](../../gui/gui_plan.md#L771)

### 复验通过

| 项目 | 实测结果 |
| --- | --- |
| 组件结构和安装入口 | 当前 12 个组件模块均收入隔离构建的 wheel，源码、测试和文档已更新旧模块路径。wheel 同时包含中英文文案、QSS 和图标。`gui` extra 通过 `plotlib[interactive]` 声明 Plotly。从解包 wheel 分别用中英文启动，五个菜单、三个目录页和样式均正常，进程退出码为 0。单独导入内核及 `Session`、`forms`、`views` 未加载 PySide6。 |
| 导入、数值预览和同名下拉 | 从导入对话框读入 `A/data.csv` 和 `B/data.csv`，两份数据编号独立。目录行均为 `data.csv`，绘图下拉出现 `data.csv · A`、`data.csv · B`。B 的预览为 5 行、4 列，第 4 行首个 Y 值为 `106`。 |
| 分组编辑器和曲线表单 | 打开 A 的分组编辑器后，实际点击目录可切到 B。确认后改动落在 A，B 的分组保持原状。已打开折线表单时，改用散点菜单再切回折线，始终复用同一表单。新增图层依次按散点、折线创建，已有图层、数据集和图例草稿均保留。 |
| Matplotlib 图窗和结果目录 | 改名后，已有批次标题立即更新，保留选中图形和展开状态。右键「隐藏窗口」后可用回车恢复原窗口。把 `6 × 4` 英寸图缩小再关窗，Qt 画布销毁后回到独立 Agg 画布，仍可保存 `720 × 480` PNG。删除批次同时移除结果和窗口。 |
| Plotly 与真实程序退出 | 通过程序入口连续绘制 Matplotlib 和三页 Plotly。Plotly 只生成一个「全部页」目录项和一个网页窗口，实际 QtWebEngine 页面读到三个滑块步进。隐藏恢复沿用原网页对象。保持两种画布打开并关闭主窗口，退出码为 0。 |
| Qt 界面中文与预览 | Windows 原生 Qt 中，混排的中文使用思源黑体，英文字母和数字使用本机回退字体 Inter。在指定 `QT_SCALE_FACTOR=1.5` 的进程中，实际设备像素比为 2.25，主窗口成功渲染。中英文的常规和紧凑尺寸各生成 29 张预览，共 116 张。 |

### 目录悬停来源复验通过（2026-12-01）

首轮复验时两条悬停提示都只有 `data.csv`。修复后，`views.dataset_items()` 已提供 `source`。通过主窗口的导入接线加载 `A/data.csv` 与 `B/data.csv`，两条目录行均只显示文件名，悬停第二行分别显示各自路径，绘图下拉显示 `data.csv · A` 与 `data.csv · B`。视图测试同时确认派生条目显示父数据集名，父项删除后显示 `#编号`。[视图适配](../../../src/plotlib_gui/views.py#L73) · [视图测试](../../../tests/test_gui_views.py#L27) · [接线测试](../../../tests/test_gui_wiring.py#L163)

### 后续阶段验收

- **图内中文仍有缺字。** Qt 界面文字已验证。将「对照组」作为 Matplotlib 柱图类别实际绘制时，仍使用 `Arial`，三个中文字形均报缺失。按内核计划验收字体列表时，需覆盖窗口画布与导出图，并核对显式字体设置。[内核验收](../../kernel/kernel_plan.md#L651)
- **正式导出和工程读写。** 本轮实测关窗后的对象保存已恢复。另改动原分组，再用历史批次的配方重画，仍还原原样品的 Y 值 `[0, 2, 4, 6, 8]` 并生成 `720 × 480` PNG。正式导出仍需验证文件菜单、图形行和批次行的三个入口，以及 Plotly 用 `scope` 区分的两种导出范围。[导出验收](../../gui/gui_plan.md#L444)

### 验证记录

- 初次复验独立运行全量 pytest，`660 passed`，Python 退出码为 0。`pyright src/plotlib src/plotlib_gui tests` 为 0 错误。另执行了含真实菜单操作的独立工作台用例和包含 QtWebEngine 渲染、双后端关窗的进程用例，均通过。
- 悬停来源接通后，独立复跑视图、接线和目录组件的相关用例，`3 passed`，退出码为 0。后端处理记录报告全量 `661 passed`、退出码 0、Pyright 0 错误。[后端处理记录](../../gui/gui_plan.md#L795)
- Qt 原生缩放验证使用固定倍率。多显示器之间实际拖动窗口的清晰度与布局仍按工作计划在真实桌面验收。[桌面验收](../../gui/gui_plan.md#L29)
