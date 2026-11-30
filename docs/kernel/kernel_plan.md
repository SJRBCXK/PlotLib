# PlotLib 内核计划

> plotlib 库（内核）的现状文档：协作方式、原则、架构、路线、待办。执行记录和已完成阶段的设计原文在 `kernel/kernel_log.md`。
> 由原 `STRUCTURE_REVIEW.md`、`BACKEND_PLAN.md` 合并（11-23），11-27 由 `WORK_PLAN.md` 改名为 `KERNEL_WORK_PLAN.md`，12-01 按领域整理为本文和 `kernel_log.md`。桌面程序另见 `gui/gui_plan.md`。
> 用词按 `glossary.md`：样品（一次测量）、通道（样品内的列）、分组（若干样品的集合）。
> 新的规划写进第 4、5 节；做完一步，把记录追加到 `kernel/kernel_log.md` 第 1 节，并更新顶部状态和第 5 节进度表。

**当前状态（2026-12-01）**：plotlib 1.0.0；第 4 节「柱状图、散点图」和步骤 8「脚本可复现」都已完成，步骤 9、10 转到桌面程序（`gui/gui_plan.md`）。提交状态以 git 为准。
**下一步**：「字体列表，中文自动回退」（第 6 节待办，桌面程序图里中文缺字等它）；第三方完整审阅（II）里库的问题待和用户排期（`reviews/third_party_ii.md`）。

---

## 1. 协作方式

用户的要求：**逻辑与架构修改必须让用户知晓并学习清楚，不能在用户没弄懂的情况下把改动做完。**机械性、可自动验证的工作直接做。
6.6b 起的分工是「用户定、执行者写、用户看 diff」。

每个逻辑小节按七个动作走，一次只走一个小节：

| 动作 | 做什么 |
| ---- | ------ |
| 讲 | 用几句话说明这一节解决什么问题、为什么现在做 |
| 读 | 指出要读的代码（文件 + 函数名），回答问题 |
| 定 | 列出要用户决定的事，给出建议和理由，等用户定下来；用户改了主意就按用户的来，并写回本文 |
| 测 | 先写测试，先确认它在改之前是失败的 |
| 改 | 实现；每处行为变化都讲清原因 |
| 验 | `python -m pytest -q`、`pyright src/plotlib tests`、`sphinx-build -W --keep-going -b html docs/api docs/api/_build/html`，逐条对照验收条件 |
| 记 | 更新本文顶部状态、第 5 节进度表，把执行记录追加到 `kernel/kernel_log.md` 第 1 节 |

其他约定：

- 设计取舍属于用户：给一次理由，之后按用户的决定执行；不连环提问，测试期望一次列好再确认。
- **测试要克制**（2026-11-23 用户定）：「能保证运行就行」。一类行为一条测试，场景在测试里循环，不逐个 parametrize；
  边界和回归作为同一测试里的断言保留。重构途中旧测试是安全网；结构变了以后，测已消失结构或多层重复的测试经用户同意清理。
- 修改代码用编辑工具逐处修改，让用户能看到 diff；注释和文档用中文。文档字符串按 numpydoc（英文节标题、中文正文），不写开发历史。
- `scripts/` 里的脚本由 `tests/test_scripts.py` 覆盖（造小数据调用 `main(path, show=False)`）；不要直接运行脚本（`path=None` 会弹文件对话框）。
- 是否提交、何时提交由用户决定，执行者不提醒、不自己提交（用户明确要求时除外）。
- 不跨步骤，不顺手修本文没列出的问题；发现了就记下来告诉用户。本文与代码不一致时以代码为准，并告诉用户。

## 2. 目标与原则

**目标**：同一份数据、同一套绘图模式（普通叠加、分组、逐样品关系图、双 Y 轴，以及第 4 节的柱状图、散点图），
可以选择不同 backend 渲染：matplotlib 出静态图，Plotly 出交互图 / HTML。只保留一个绘图器作为数据与模式入口，配多个渲染实现。

**原则**（原 BACKEND_PLAN 第 3 节，未经重新讨论不要改动）：

1. **职责分层**：取数 → 绘图 → 格式化，三者分开。不要把取数和渲染绑在一起。
2. **模式只实现一次**：分组顺序、重复样品去重、样式归属、曲线属于哪张图 / 哪个轴，都在公共层（绘图计划）决定，不在每个 backend 各写一份。
3. **滑块是画完之后的可选交互**，不是一种新的绘图模式。它只控制已有曲线的显隐，不重新取数，也不做 Python 端计算。
4. **公共配置翻译，原生回调不翻译**：常用设置用样式对象（标准写法），由各 backend 翻译；
   `ax.spines`、`FuncFormatter`、`fig.update_*` 这类原生操作保留为各后端自己的回调，使用原生回调就表示这部分不保证跨后端兼容。
5. **扩展能力显式检查**：某个 backend 不支持的功能要明确报错，不要悄悄忽略或改成别的效果。
6. **回调统一约定**：接收对象并原地修改，返回值忽略。执行顺序固定为：默认格式 → 用户 formatter → 保存结果。
7. **翻译不只是改参数名**：例如 Plotly 对数轴的 `range` 用 log10 值，需要 backend 换算；`scaler` 只改变刻度显示，不等于把数据乘以系数。

**补充原则**（2026-11-23 用户要求，依据当天几轮第三方审查补充；11-24 按审查「修复收益与维护成本」一节放宽，
用户定：边缘情况不追求面面俱到。同样未经重新讨论不要改动）：

**先看值不值得修**：按使用频率、出错后果、修复成本决定投入，下面 8～14 都在这个前提下执行。

- 会**静默**算错、读错、画错的（数值、单位、样品归属、图上的数据）：即使少见也修，并核对最终结果、跑全量测试；
- 改一两行就能堵住的边界（如 `np.asarray` 收标量、空 `tickformat`）：顺手修，一条针对性断言即可；
- 罕见组合要加层次、专用流程或依赖库的私有接口才能做到的：先问有没有实际用途；没有就用后端原生默认行为，
  在文档字符串里写明适用范围，不为它长期背维护负担。收窄已公开的行为要当接口变更处理。

8. **以实际状态为准**：回调先读后端对象的实际状态，不按我们记的推断；前面的回调（含原生回调）改过什么都要认。
   后端会丢掉的信息（如空心后丢的填充色）才由我们另记一份，作为补充。逐点的值（颜色数组）整组读写，不只看第一个。
9. **写法的三种含义分清**：字段没写 = 保持现状；写了值 = 改成这个值；明确写「自动」（如 `limits` 的 `None` 端）= 交回后端自动计算，
   之后加的数据也要能撑开。任意先后组合回调时都按这三条解释；空值（如 `tickformat=''`）与没写相同。
10. **两个后端效果对齐**：常用的公共写法在两个后端效果一致；后端语义不同（单侧范围、线形标记）由翻译层补齐。
    补齐成本高的（见上面「先看值不值得修」）用后端原生行为，差异写进这个选项的文档字符串，或按原则 5 报错。
11. **尽早报错**：单个字段的错误在创建样式或翻译时报（格式字符串先试格式化一次、尺寸拒绝 NaN 和无穷大），
    不拖到渲染、保存图片或导出时才报；选项之间的组合冲突（如 Plotly 对数轴的 `tickformat` 与 `minor_labels='short'`）
    在回调都执行完、最终配置确定后再查。
12. **失败不留半成品**：一次操作要么全部生效，要么什么都不变。先在局部算好、校验通过再写回（`select`、`update_attributes` 的列索引）；
    画图出错时关掉这次建的图窗，`self.figures` 保持上一次的结果。
13. **现读不缓存，入口同校验**：持有数据集的对象每次读数据集的当前状态（先 `ensure_updated`），不在创建时复制引用；
    同一件事的不同入口（按位置取列、按 `Column` 取列）走同一套校验，校验各自读取的数据集。
    位置、样品号、通道号分清：负数位置在入口换成真实位置；`father_idx` 记直接来源、`initial_idx` 记原始位置；
    分配新样品号时在源数据集当前的、实际输入的、已有结果的样品号里查重。
14. **数值稳健**：计算前提升到足够的精度（整数、单精度、`complex64` → 双精度，精度更高的不降），保留类型的语义（复数取模），
    避免中间步骤溢出或下溢（按阶数选缩放）。改数值算法时，用随机数据与原公式对照。

对应的测试约定（仍守「测试要克制」，验收深度按风险定）：

- 写测试前先写清一条能手算的样例：输入、预期输出、出错时抛什么、失败后对象是什么状态；
- 用有区分度的数据：稀疏、无序的样品号，数值不对称的列，不同单位（如样品号 0、3 再追加 4）；
- bug 大多藏在组合里：每种回调留一条组合测试，在测试里循环几种「先 A 再 B」（含原生回调夹在中间、逐点数组）；
- 断言用户看得到的结果：涉及刻度文字、偏移、格式的先 `canvas.draw()` 再检查，Plotly 的轴范围用 Kaleido 渲染核对；两个后端都测；
- 回归测试要先确认在修复前是失败的；覆盖率只用来找没跑到的分支，验收看输出和失败后的状态。

**用户偏好**（设计时参照）：依赖显式（`functools.partial`）；数据流在调用处看得见；接口统一；可调的渲染值要显式（如 dpi），不写死魔法数；
自由传参，不给特殊情况加多余限制；结构一致性（一个主题一个样式对象）。

**暂不做**：

- 不自动翻译任意 matplotlib 回调；不引入 Dash 或自定义 JavaScript（如滑块的任意区间筛选）；
- 不把峰值汇总图这类特殊绘图强行纳入普通多线模式；
- `names`、`units` 改名；降低 `requires-python`；
- DataSet 的元数据不合成「元数据表」（用户 2026-11-23 定：平行列表是有意的设计，见 3.3）。

## 3. 当前架构

> 2026-11-20 定稿（步骤 6），之后的增补随记录更新。以后改结构要重新讨论。

```text
Dataloader → DataSet → 按需 select / by / DataTransformer / Group.apply
        │              │
        │              ▼
        │        Group(dataset, config)：分组的唯一主人（3.1）
        ▼              ▼
DataPlotter(dataset, groups, channel_x, channel_y, 外观样式对象, figsize, dpi, backend)   ← 唯一入口（plotter.py）
   plot_multiline / plot_groups / plot_scatter / plot_xy / plot_dual_y：计划 → _render → figures；add_slider / add_page_slider（Plotly）
        │ ① 生成计划（plan.py：规则；每份计划取一次 dataset.column_positions）
        ▼
   list[FigureSpec]（plot_spec.py：约定）
   图：key、名字、单位、neglog、版式；线：数据、标签、色带位置、样式（标准写法）、画法、左 / 右轴
        │ ② backend.draw(spec, figsize, formatters, figure_formatter)
   ┌────┴─────────────────────┐
   ▼                          ▼
MatplotlibBackend          PlotlyBackend          （backends/：只管渲染，两份逐段对应）
   读：layouts.py（排版预设）、style.py（翻译层：标准写法 → 原生值，按 dpi 换算单位）
   用：matplotlib_styles.py / plotly_styles.py（把样式用到图上，后端与格式化器共用）
        │ ③ 交回 DrawnFigure(spec, fig, axes, artists)
        ▼
DataPlotter.figures = {FigureSpec.key: DrawnFigure}；取线 figures[key].artist(样品号, 轴)
   （多张计划时 Plotly 用 draw_pages 画成一个 Figure 多页；add_slider 一条线一档，add_page_slider 一页一档）
```

| 模块 | 职责 | 依赖 |
|---|---|---|
| `dataset.py` | `DataSet`（数值矩阵 + 平行的列元数据列表）、`Column` / `ColumnList` 视图；检查点 `update_attributes`、使用时自动检查 `ensure_updated`、列位置索引 `column_positions`（3.3） | numpy |
| `dataloader.py` | `Dataloader(columns_per_sample=N).load_data(path=None)`；取消选择抛 `NoFileSelected`；读入后走检查点，状态记 `'loaded'` | dataset、pandas |
| `processor.py` | 选列 `DataProcessLayer`（`select` / `by` / `getdata`）、变换 `DataTransformer`（`apply` / `Norm`） | dataset |
| `group.py` | `Group`：分组的唯一主人，校验、读写接口、`apply` 分组计算（3.1） | dataset、style |
| `plotter.py` | `DataPlotter`：唯一入口。选计划函数、定默认尺寸、把用户回调按轴打包、交给后端、存结果；不导入绘图库 | plan、plot_spec、backends |
| `plan.py` | 规则：`plan_multiline_figures` / `plan_scatter_figures`（共用 `_plan_samples`）/ `plan_xy_figures` / `plan_dual_y_figures`，以及 `color_positions`、`resolve_groups`、取数（按列位置索引）；画法只决定建哪种 spec、怎么读分组样式（`_KINDS`） | plot_spec、DataSet、Group |
| `plot_spec.py` | 约定：样式对象 `LineStyle` / `ScatterStyle` / `AxisStyle` / `FrameStyle` / `LegendStyle` / `TickStyle` 与库默认 `DEFAULT_*`；曲线 `CurveBase` → `LineSpec` / `ScatterSpec`（并集 `Curve`，画法由类型决定）、`FigureSpec`、`DrawnFigure`、`Appearance`、`AxesFormatter`；不含规则、不导入绘图库 | numpy |
| `layouts.py` | 排版预设：每种版式的图例、边框、各轴（刻度格式、着色）、边距；`resolve_*` 是唯一写叠加顺序的地方（库默认 < 预设 < 全局 < 分组 < 格式化器） | plot_spec |
| `style.py` | 翻译层：线型 / 标记 / 颜色 / 图例位置 / 刻度格式 / 刻度的标准写法 → 各后端原生值；磅、英寸按 dpi 换算 | plot_spec |
| `backends/` | `get_backend(name, appearance, cmap)`；`MatplotlibBackend`、`PlotlyBackend`：`draw`（一张计划一张图），Plotly 另有 `draw_pages`、`add_slider` / `add_page_slider`；`matplotlib_styles.py`（应用翻译好的样式）、`plotly_styles.py`（收样式对象、应用时才翻译：dpi、对数轴边界、`apply_log_format`）；只依赖约定 | plot_spec、layouts、style |
| `formatters.py` | 用户回调工厂 `make_axes_formatter(x=, y=, frame=, ticks=, custom=)`、`make_lines_formatter(LineStyle, custom=)`、`make_legend_formatter(LegendStyle, custom=)`、`combine_formatters`；按 `backend` 参数区分 | style、*_styles |
| `html_export.py` | 把 Plotly Figure 导出成随窗口缩放的 HTML | plotly |

依赖只朝一个方向：入口 → 计划 → 约定 ← 后端；后端不认识 `DataSet`、`Group`、`DataPlotter`，也不依赖规则。
`import plotlib` 不加载 Plotly 和 pyplot：后端在 `get_backend` 里用到时才导入。

公开接口的命名（2026-11-20 统一）：构造参数 `dataset`、`channel_x` / `channel_y`、样式对象 `lines` / `frame` / `legend` / `ticks`、`dpi`、`backend`；
方法名「plot_ + 版式」；方法参数 `neglog_x` / `neglog_y`（双 Y 轴再有 `neglog_x2` / `neglog_y2`）、`plot_kind`（双 Y 轴 `plot_kinds`）、
双 Y 轴 `left=(X, Y)` / `right=(X, Y)`、按轴回调 `axes_formatter` 等（右轴 `right_axes_formatter` 等）、整图回调 `figure_formatter(fig, axes)`。

**文档**：文档字符串（numpydoc）→ `docs/api/`（Sphinx + pydata-sphinx-theme）。`docs/api/sync_api.py` 在构建前从 `pyproject.toml` 读版本、
把 `plotlib.__all__` 新增的名字登记进 `reference.rst`；push 到 main 后 `.github/workflows/docs.yml` 构建（`-W`）并发布到 GitHub Pages。

### 3.1 分组输入约定（`Group`，2026-11-18 定稿）

分组（若干样品组成的、有名字的集合）只由 `Group` 解析和校验；后端只通过下面的接口读取，不自己解析配置字典。

**配置写法（唯一一种）**：`{分组名: {'num': 样品号, 其余字段...}}`。`num` 可写 int / list / tuple / range / ndarray；
样式字段 `linestyle` / `marker` / `color` 只收标准写法（3.2），创建时校验、原样保存；其余字段不检查，原样保存。
简写 `{'A': [0, 1]}` 不支持，报 `TypeError` 并提示正确写法。字段拼写不检查（`options` 返回全部字段，写错一眼能看出）。

**创建时**：逐个分组校验（是否字典 → 有无 `num` → 类型 → 元素是否整数 → 是否为空 → 是否重复 → 是否在数据集中），类型错报 `TypeError`、值错报 `ValueError`，
信息带分组名。样品号每次现查（先自动检查数据集），不存快照。**原地格式化**（用户决定）：把每个分组配置里的 `num` 改为 `list[int]`。

**读接口**（都返回副本）：`names`、`for name in group`、`sample_ids(name)`（保持书写顺序，顺序就是角色）、`options(name)`、
`linestyle` / `marker` / `color(name)`、`to_config()`。**修改接口**（先校验全部再改，返回 `self`）：`add` / `set` / `delete`。
**计算**：`group.apply(callback, select, naming)`，每个分组的结果成为新样品，不传 `naming` 时名为「组名_函数名」。

**绘图器的约定**：`groups` 只接受 `Group` 对象，且必须建在同一个数据集上（`is`）；不传时为空 `Group`，退回普通多线图。
配色用 `color_positions(dataset.sample_idx)`，按整个数据集排名一次；合并模式的组首色 = `sample_ids(name)[0]` 的颜色。
样式优先级：默认 < 预设 < `DataPlotter` 全局 < 分组 < `lines_formatter`。图例显示样品名（计划里的曲线带 `group_name`，改不改由用户定，至今未改）。

### 3.2 样式的标准写法（`style.py`，2026-11-18 定稿，11-20 样式对象化）

程序入口（样式对象、分组配置、formatter 工厂）只接受一套与后端无关的标准写法，不认识就报错，也不替用户改写；后端渲染时由翻译层翻译。

| 字段 | 标准写法 | matplotlib | Plotly |
|---|---|---|---|
| 线型 | `'solid'`、`'dash'`、`'dot'`、`'dashdot'` | `'-'`、`'--'`、`':'`、`'-.'` | 同名 |
| 自定义虚线 | `(实线长, 空白长, ...)`，正数、偶数个，单位是线宽的倍数 | `(0, (…))` | `'9px,15px'`（段长 × 线宽） |
| 标记 | `'circle'`、`'square'`、`'triangle-up'`、`'triangle-down'`、`'diamond'`、`'cross'`、`'x'` | `'o'`、`'s'`、`'^'`、`'v'`、`'D'`、`'+'`、`'x'` | 同名 |
| 颜色 | CSS 颜色名、`'#rrggbb'`、RGB 三个 0~255 的整数 | 原样 / ÷255 | 原样 / `'rgb(r,g,b)'` |

加新词：在 `style.py` 的表里加一行，两个后端各写一个原生值。样式对象的字段默认 None 表示「不改，沿用下面一层」。

### 3.3 数据集约定（`DataSet`，2026-11-23）

- **平行列表是有意的设计**（用户定）：`names`、`units`、`sample_idx` 等可以整列替换、分步修改，中途允许暂时不一致；
  `update_attributes()` 是统一的检查点：补全编号、重算派生属性（`channel_idx`、`num_samples`、`column_positions`）、校验长度和「同一通道各样品单位相同」。
- **使用时自动检查**（用户在 5 种做法里选定）：检查点记下快照（列数 + 7 个元数据列表的副本）；使用数据集的入口先调用 `ensure_updated()`，
  列表变了就自动执行完整的检查点。入口：`column_positions`、`Column.channel_idx`、各 `plan_*`、`Group` 校验、`select` / `getdata`、
  `DataTransformer()`、`iter` / `for sample in dataset`、`sort_columns`。**新增使用数据集的入口时，开头要先调用 `ensure_updated()`。**
- **列视图是带保护的入口**：`column.sample_idx = …`、`column.unit = …` 改完即校验，失败时恢复值和状态；直接改列表是不校验的自由入口。
- **列位置索引** `column_positions`：只读 `{(样品号, 通道号): 列位置}`，在检查点里原地重建；随用随取（直接改了列表、还没被使用前视图是旧的）。
- 快照不用哈希：CPython 里 `hash(-1) == hash(-2)`；快照占数值矩阵的比例约 7 ÷ 行数，与列数无关。

## 4. 柱状图、散点图（2026-11-23 设计，已完成）

设计讨论原文在 `kernel/kernel_log.md` 第 2 节。下面是仍然有效的约定，细节以代码和原文为准：

- **样式对象按画法拆开**：`LineStyle`（折线）、`ScatterStyle`（散点，`filled=False` 画空心点）、`BarStyle`（柱：填充、描边、纹理、误差棒外观）；分组配置按画法检查字段，线条回调按画法分派（原文 4.2）。
- **计划层的曲线按画法拆开**：`CurveBase` 下分 `LineSpec`、`ScatterSpec`、`BarSpec`，画法由类型决定，后端用 `match` 分派；计划决定「画什么」，后端决定柱「怎么摆」（原文 4.3）。
- **柱状图是一张表**：类别 × 系列，两个维度从样品、分组、通道中选，恰好一个是通道；入口 `plot_bars`（原文 4.4）。
- **散点的第三通道映射**：`ScatterMap` 把一个通道映射到颜色、一个映射到大小，颜色映射配颜色条 `ColorbarStyle`（原文 4.5）。
- **轴线位置（蝴蝶图）用回调**，库不加专门功能（原文 4.6）。
- **统一绘图入口**：曲线类绘图只有一个 `plot(layers, by, merge_groups, ...)`，成员、轴结构、画法三件事分开；柱状图另有 `plot_bars`（原文 4.8）。

## 5. 路线与进度

| 步骤 | 内容 | 性质 | 状态 |
| ---- | ---- | ---- | ---- |
| 1 | 定词汇表：样品、通道、分组 | 讨论 | ✅ 2026-11-16（`docs/glossary.md`），基线 206 → 209 |
| 2 | 第一层改名：`group` → `sample` | 机械 | ✅ 2026-11-16 |
| 3 | 稀疏样品号配色 `color_positions` | 逻辑，小 | ✅ 2026-11-17，218 |
| 4 | `Group` 成为分组的唯一主人（4.1 校验、4.2 绘图器只认 `Group`、4.3 样式约定、4.4 结果带分组名；4.5 取消） | 逻辑，中 | ✅ 2026-11-18，355 |
| 5 | 交互图接上 `Group`，两个绘图器共用取数 | 机械 + 逻辑 | ✅ 2026-11-18，364 |
| 6 | 绘图计划与后端（6.1 ~ 6.8）：计划 → 两个后端 → 统一入口；之后第三方审查修复、`TickStyle`、样式对象化 | 架构，大 | ✅ 2026-11-20，520（`55576fb`） |
| 7 | 补接口缺口：`Dataloader`、逐样品遍历、`sort_columns`；之后全面评审、1.0 发布前复审 | 逻辑，小 | ✅ 2026-11-20，564，**plotlib 1.0.0**（`5b14df5`） |
| 1.0 之后 | 文档字符串 numpydoc + API 文档；Plotly 对数轴格式；API 文档发布与同步；DataSet 列视图校验、列位置索引、使用时自动检查；测试精简 | 逻辑 + 文档 | ✅ 2026-11-23，573（`0098a2f`） |
| **柱 / 散** | **第 4 节：样式对象与 spec 拆分、柱状图、散点映射** | 架构 + 逻辑 | ⏳ 第一步 ✅、统一入口 `plot` ✅、第二步柱状图 ✅（611，`79999cc`）；第三步散点映射 ✅（618，`4af0514`）；第四步 README 示例 ✅（未提交） |
| 8 | 让脚本可复现（见下） | 逻辑，小 | ✅ 2026-11-26，619（未提交） |
| 9 | 工具收敛（Tk / Qt）：先由用户决定维护哪一套，再提取共用逻辑层 | 待定 | 11-26 用户定只保留 Qt；并入步骤 10 |
| 10 | 桌面程序：把 `learning/gui` 学到的内容做成真正的应用 | 转出 | 11-26 用户定方向：数据前处理（Qt 工具）、编组、绘图整合进一个 GUI；11-27 起在 `gui/gui_plan.md` 推进 |

**步骤 8：让脚本可复现。** 脚本现在导入即执行、数据靠弹窗选，改了库之后只能逐个手动点。
改法：每个脚本的主体包进 `main(path=None)`，末尾 `if __name__ == "__main__": main()`，路径交给 `load_data(path)`。
测试：每个脚本一条冒烟测试，用 conftest 的 `make_dataset` 造列数相符的小数据（压电 6 列、EIS 8 或 10 列、拉伸 5 列，列标题和脚本里 `select(...)` 用到的一致），
调用 `main(path)`，断言能跑完、图的数量符合预期。教学点：`plt.show()` 在测试里怎么处理。

**11-26 用户定（全部按建议）：**

- `plt.show()`：`main(path=None, show=True)`，测试传 `show=False`（甲；不用 monkeypatch 藏在测试里，GUI 等别处调用也能不弹窗）。
  测试的 Agg 后端没有窗口，`plt.show()` 不阻塞但会发 UserWarning。`piezo_interactive.py` 没有 `plt.show()`，改为 `main(path=None, output=OUTPUT_HTML)`。
- 模块顶层的常量、分组配置、格式化器、自定义函数留在原处（纯定义，导入不画图）；只把加载、计算、绘图包进 `main`。
  命名、空分节、注释掉的备用方案等写法不动。
- `test` 依赖加 `plotlib[analysis]`（scipy），Bode 脚本也被测试覆盖。
- Bode 脚本全部样品无峰时 `IndexError` → 顺手修：没有峰时跳过汇总图和柱状图，打印一句提示。多峰取第一个（`reduce='first'`）不动；
  EIS `rev_camp` 按行配对只在注释里写明前提（各样品频率相同、按行对齐），不改逻辑。
- `select_demo.py` 也包进 `main`，冒烟测试只断言能跑完。
- 测试里临时调高 matplotlib 的 20 张图提醒线（压电脚本约 49 张图）；完成后第 1 节「不运行脚本、用 ast 检查导入」改为跑 `tests/test_scripts.py`。

**测试期望（1 条，`tests/test_scripts.py::test_scripts_run`，场景在测试里循环）：** 每个脚本写一个列数、列标题与脚本一致的小 CSV，`main(path, show=False)` 跑完，
图的数量（按样品数、分组数手算）：

| 脚本 | 样品数 | 图数 |
| --- | --- | --- |
| `piezo` | 10（分组用到样品 9） | 6 张多线 + 2 张分组 + 1 张合并 + 4 × 10 张逐样品 = 49 |
| `eis_nyquist` | 18（分组用到样品 17） | 1 + 9 分组 + 18 + 18 双轴 + 1 张模 + 9 张组间差 = 56 |
| `eis_bode`（有峰） | 18 | 1 + 9 分组 + 1 张电导率比 + 1 张模 + 1 张峰汇总 + 1 张峰柱状图 = 14 |
| `eis_bode`（全部无峰） | 18 | 12，并打印提示 |
| `tensile` | 3 | 3 |
| `select_demo` | 10 | 0 |
| `piezo_interactive` | 3 | 0，HTML 写进临时目录 |

导入脚本模块本身不画图、不弹窗（导入后图数为 0）。

**测试基线变化**：206 → 209 → 218 → 236 → 242 → 350 → 354 → 355 → 359 → 364 → 370 → 374 → 385 → 426 → 428 → 438 → 451 → 472 → 484 → 507 → 520 → 539
→ 547 → 550 → 549 → 564（1.0.0）→ 572 → 605 → 573（2026-11-23 精简）。

各步骤里用户做出的、与建议不同的决定，见 `kernel/kernel_log.md` 第 1 节对应小节和附录 B 的原进度表。

## 6. 待办与遗留问题

- **柱状图、散点图的格式化从 `draw` 独立出去**（11-20 记录）→ 已并入第 4 节。
- **多线版式（matplotlib）的 Y 轴标题可能被左边裁掉**（11-25 做散点映射时出图发现，与映射无关）：预设只设了右边距，
  默认 22 磅粗体、刻度文字较长（如 `800.00`）时左边距不够。→ 11-26 已处理：用户定固定边距（字号只能通过 `DataPlotter(font_size=...)` 改，
  脚本都不改），多线图和 xy 左边距 0.18（记录见 `kernel/kernel_log.md` 第 1 节）。
- **子集与全集颜色一致**（暂不做）：配色按本次绘图的数据集排名，从全集挑部分样品单独画时颜色与画全集时不同；这是有意的默认（子集对比度更好）。
  需要时给绘图器加可选参数（如 `color_reference=全集样品号`）。
- **Plotly 上轴 `x2`**；参照脚本做「前端模板」。
- **Plotly 次刻度文字字号**：Plotly 没有这个属性，只能在导出的 HTML 里用 JS 改；真需要时作为 `html_export` 的增强。
- **标记过密**：数据点很密时标记会糊成一片，以后可能需要 `markevery` 类参数；分组配置可考虑支持 `width` / `marker_size`。
- **作用在绘图计划上的样式调整**（方向）：画之前按标准写法改某条曲线的样式，两个 backend 都生效（现在的 `lines_formatter` 是原生回调，只对一个 backend 有效）。
- **多线图预设的 Y 轴 `'{y:.2f}'`**：Y 轴改成对数轴时同样会把小数写成 0.00（X 轴已于 11-23 去掉预设格式，Y 轴用户定暂不改）。
- **超大列数**：到十万、百万列时，DataSet 的 Python 列表和逐列循环会成为瓶颈，届时元数据改用 NumPy 数组、校验向量化（11-23 实测记录）。
- **发布**：PyPI 发行名；sdist 是否打包测试。
- **logit / symlog 次刻度的私有接口（✅ 11-26 用户定放宽，已删，记录见 `kernel/kernel_log.md` 第 1 节）**：11-23 审查 ⑪ 的修复借了 matplotlib 私有的 `axis._scale`。
  按第 2 节「先看值不值得修」可以放宽成：这类轴开次刻度时不动定位器，保留刻度类型的原生默认（默认绘图配置下的问题照样解决），
  代价是「先关次刻度再打开」在这类轴上打不开，写进文档字符串。建议放宽；改动是删掉 `_scale_minor_locator`、测试改一条。
- **来自不同数据集的列混用时样品号怎么解释（未定）**：`apply(column=[...])` 的列可以来自别的数据集，两边的样品 0 未必是同一个样品；
  现在按「样品号相同就是同一样品」处理。审查建议把规则写进接口说明和测试，遇到实际用法再定。
- **matplotlib `Axes.grouped_bar`**（3.11 新增，2026-11-23 查）：目前是临时接口（provisional），只有并排、没有堆叠和 `yerr`；
  转正并支持堆叠后，可考虑把 matplotlib 后端的柱子摆放换成它（届时依赖要升到 `matplotlib>=3.11`）。
- **字体支持列表，中文自动回退**（2026-11-30，用户定，GUI 端到端检验时发现）：`font_family` 现在只收一个字体名，Matplotlib 后端设成 `font.family = 'Arial'` 后不会去别的字体找中文字形，中文组名、样品名显示成方框。Plotly 走浏览器，会自动回退。
  做法：`font_family` 接受 `str | Sequence[str]`（如 `('Arial', 'Microsoft YaHei')`），Matplotlib 传列表（3.6 起支持按字形逐个回退），Plotly 拼成 CSS 字体串；默认值是否改成带中文回退的列表一并定。按内核流程做（讲 → 定 → 做 → 测），GUI 之后把外观默认值换成列表。
  验收（第三方复核 2026-11-30 第 7 条）：窗口画布和正式导出都要看中文的分组名、样品名和轴标题；用户显式设置的字体要保留，不被回退列表覆盖。
- **外观默认值写了两份**（2026-11-30，GUI 前端审阅时发现）：`plot_spec.Appearance` 的默认值（`'Arial'`、`22`、`'bold'`、`100`）
  和 `DataPlotter.__init__` 同名参数的默认值各写一份，改一处忘了另一处就会不一致。可选做法：构造参数的默认值引用 `Appearance` 的类属性，
  或加一条测试核对两边相等。GUI 的设置只读 `DataPlotter` 的签名，不受影响。

## 7. 执行记录

执行记录在 `kernel/kernel_log.md` 第 1 节（原本文第 7 节，原文整段搬过去，小节标题不变）。
