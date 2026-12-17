# PlotLib 现有 API 能力评估与下一步必需接口分析

发起日期：2026-12-15 · 作者：第三方审查 · 基线版本：`plotlib 2.0.0`（截至提交 `66cac19`，含 L46–L51、L53、D35–D37 及 2026-12-11 `plotrange` 定稿）。

> **核心结论**：当前后端公开 API 已经越过了“功能组合临界点”——**L42（视图变换）、L43（本批追加新图）和 L49（混合步骤序列）都不再是必需品**，强做只会维护第二套平行复杂度。真正还缺、靠现有组合绕不过去的核心 API 其实只有 **3～4 个点**；把它们收口后，更值得把精力转向桌面端的**正式导出（D05）与工程文件（D02）**完成产品闭环。

---

## 一、现有 API 版图：已经强到什么程度？

PlotLib 目前已经建成一条完整的六层管道（全仓 837+ 测试、Pyright 0 错误、中英文双语与错误键体系）：

```mermaid
flowchart LR
    A["1. 预处理与接入: plotlib_prep / Dataloader / DataSet"] --> B["2. 选区与遍历: select / sample_views / group_views"]
    B --> C["3. 算子与公式: 11 个内置算子 + 79 函数分行公式"]
    C --> D["4. 归并与编组: merge / merge_groups / Group / GroupBuilder"]
    D --> E["5. 双后端绘图: DataPlotter.plot / plot_bars"]
    E --> F["6. 单图编辑与导出: FigureEditor / html_export"]
    F -. "缺口: DataSet 写出 / DrawnFigure.save / D05 / D02" .-> A
```

| 层次 | 已有公开能力 | 关键源码 | 组合上限 |
| --- | --- | --- | --- |
| **接入与数据容器** | 多格式原始文件收集（TXT/CSV/XLSX，自动分隔符、去 BOM）、标准多样品宽表读入、自动结构校验 | [collector.py](../../../src/plotlib_prep/collector.py)、[dataloader.py](../../../src/plotlib/dataloader.py)、[dataset.py](../../../src/plotlib/dataset.py) | 读入极稳；**但 `DataSet` 缺少写出接口** |
| **选区与自定义遍历** | 按样品/名/单位/位置筛列、逐样品与按组遍历、结果拼装与自定义算子登记 | [selection.py](../../../src/plotlib/selection.py)、[compute.py](../../../src/plotlib/compute.py) | 脚本里可挂载**任意 NumPy / SciPy 逻辑**，已完全开放 |
| **内置算子（11 个）** | `norm`、`normalize`、`smooth`、`derivative`、`reduce`、`zero`、`scale`、`integrate`、`baseline`（4 法 + `parts`）、`filter`（低/高/带通）、`onset`（4 算法 + `onset_details`），全部支持 `x='index'` | [operators.py](../../../src/plotlib/operators.py)、[compute.py](../../../src/plotlib/compute.py#L1164-L1175) | 覆盖信号前处理与起始点核心需求 |
| **公式引擎（79 函数）** | 分行序列求值、多输出列、逐通道 `y`、条件 `where`、15 种样品内汇总、直接内置 `smooth`/`lowpass`/`highpass`/`bandpass`/`derivative`/`cumtrapz`/`onset`/`index` | [formula.py](../../../src/plotlib/formula.py#L251-L345) | 桌面端无需写 Python 即可拼出多步计算；**硬边界是“不改变行数、无优化/寻峰”** |
| **分组与汇总** | `Group`（重叠分组+样式）、`GroupBuilder`（自然排序+批量切分+续编）、`reduce_groups`（单值汇总+误差） | [group.py](../../../src/plotlib/group.py)、[compute.py](../../../src/plotlib/compute.py#L1024-L1034) | 标量柱图汇总完备；**缺跨样品对齐 X 网格的平均曲线** |
| **双后端绘图与编辑** | 折线/散点/双 Y/`ScatterMap`/柱状图、Matplotlib + Plotly 统一标准样式、`FigureEditor` 单图/批次修改队列与成员级 `rows`/`color` 覆写 | [plotter.py](../../../src/plotlib/plotter.py)、[plot_spec.py](../../../src/plotlib/plot_spec.py)、[figure_editor.py](../../../src/plotlib/figure_editor.py) | 绘图与编辑架构已成熟；**缺大数据 WebGL、标记稀疏和统一安全保存口** |

---

## 二、为什么 L42、L43、L49 现在没必要急着写？

对照 [kernel_plan.md](../../kernel/kernel_plan.md#L64-L72) 与 [2026-12-11.md](../../collab/threads/2026-12-11.md#plotrange-layer-decision) 重新核算成本收益：

| 排期项 | 当初立项背景 | 现在已有 API 的替代路径 | 强做的新增隐性成本 | 建议处置 |
| --- | --- | --- | --- | --- |
| **L42 · 视图变换**（原排期 7） | 12-05 立项时，L46–L51 和桌面计算窗口都还没建起来 | 归一化、平滑、求导、滤波、归零、缩放、基线、起点对齐全部能通过内置计算或 2～4 行分行公式派生子数据集；子数据集还能天然复用到柱状图、数据预览和二次计算 | 相当于在 `plot_spec` / `plan` / `batch` / `figure_editor` / `requests` / 单图编辑 UI / `.plb` 工程文件里**把计算体系平行维护第二遍**，还要处理与 `FigureMember.rows` 的先后顺序、单位改写、共享色阶重算与错误回传 | **降级为「暂缓 / 取消」**；其中真正高频的「按起点对齐 + 按 X 区间裁行」，改在**数据层用一个小算子**实现，复杂度不到 L42 的 1/5 |
| **L43 · 本批追加新图**（原排期 8） | 12-05 设想在同一批次里混放不同配置的图 | 同一数据集或派生子数据集直接新开一个批次即可；结果目录已按批次清晰树状展示，各自独立编辑、撤销、删除 | 批次级编辑（改外观/改分组）如何作用于异构追加图、Plotly 翻页合成如何兼顾、工程文件格式翻倍复杂 | **建议直接取消 / 搁置** |
| **L49 · 计算步骤序列**（未排期） | 从 L48 拆出的内置计算与公式混排 | 79 个公式函数已涵盖滤波/平滑/求导/积分/起点，90% 连续计算在分行公式内一步搞定；只有串接 `baseline`（arPLS/SNIP）等少数算子时走两步派生 | 需要新增步骤有向图编排、中间多列结果引用规则与整套新表单 | **继续搁置**，真出现高频 3 步以上混排再议 |

> **关于 12-11 刚写进 L42 的「按起点对齐 + 按 X 窗口截取」**：如果 L42 取消/暂缓，这个真实需求并不丢——反倒下沉成数据集层一个轻量的**裁窗/对齐小算子**（见下文 Tier 1 第 2 项）更划算：写一次算子，折线图、散点图、柱状图、数据预览、CSV 导出全部自动受益，完全不用动 `plan.py` / `batch.py` / `figure_editor.py` 一行代码。

---

## 三、深度排查：靠现有组合「真做不到」或「极其别扭」的 API 缺口

按科研工作流逐环节核查，把剩下所有可能的新接口分为四级：

### Tier 1：真正必需的基础 API（缺环，靠现有组合绕不开，性价比最高）

#### 1. `DataSet` 数据写出接口（`save_dataset` / `DataSet.to_csv` / `to_excel`）——最硬的缺口

- **现状铁证**：核查 [dataset.py](../../../src/plotlib/dataset.py) 全部方法，目前只有 `Dataloader` 读入，**完全没有公开写出方法**（`plotlib_prep.write_table` 位于上游预处理包，只认 `Table` 结构）。
- **为什么组合不出来**：用户做完滤波、基线扣除、起始点提取表或分行公式后，想把结果保存发给同事、导入 Origin/Excel 或下次用 `Dataloader` 读回，必须自己手工拼装 `data` / `names` / `units` / `sample_idx` 并在每个样品前补空标识列，极易写错格式导致无法回读。
- **杠杆效应**：一套极简的写出接口（支持标准 PlotLib 宽表无损往返 + 可选普通 CSV/XLSX），同时解决**脚本导出结果**、**桌面 D05 数据表导出**与 **D23 独立重排工具退役前的“派生数据集另存”**三个问题。

#### 2. 按物理 X 裁行与统一 X 网格重采样（`slice_x` / `resample`）——补齐“改行数”与“组平均波形”断层

- **现状铁证**：
  - [formula.py](../../../src/plotlib/formula.py#L250) 明确限制公式只产同长列或标量，用 `where((t >= -0.5) & (t <= 2), c1, nan)` 只能留着几千行全 NaN 的空壳（影响导出、预览表和滚动）；
  - [compute.py](../../../src/plotlib/compute.py#L1024-L1034) 的 `reduce_groups` 只支持把每个样品压成**单个标量**再按组统计；想画科研论文里最常见的**「同组多样品对齐起点后的平均波形 ± 标准差/标准误」**，现有 API 缺少把各样品插值到共同 X 网格的这一步（不同样品起始偏移不同、采样率略异时，按行号求平均会完全错位）。
- **建议做法（极轻，不引入 L42）**：
  - `slice_x`：按 X 区间 `(start, stop)` 真正裁行（可选按某列/标量结果或直接减偏移，顺手自然替代原先想塞进 L42 的“起点附近一段”）；
  - `resample`：把多样品统一插值到指定 X 网格（起止、步长或点数；越界填 NaN 不外推），之后用 `group_views` + `merge_groups` 或扩展按行组汇总即可直接产出**组平均曲线 + 误差列**。

#### 3. 统一且不丢失字体/样式的安全保存口（`DrawnFigure.save` / `Figures.save`）——修补 M3 并统一双后端导出

- **现状铁证**：[plot_spec.py](../../../src/plotlib/plot_spec.py#L807-L960) 中 `DrawnFigure` 和 `Figures` 都没有 `.save()` 方法。脚本里 Matplotlib 必须调原生 `drawn.fig.savefig(...)`（会踩**审阅 II M3**：建图时的 `plt.rc_context` 已退出，保存延迟渲染数学字/中文字体回退可能读到全局配置）；Plotly 又得单独记 `plotlib.html_export.write_fit_html(...)`。
- **价值**：补上 `drawn.save(path, ...)`（内部补齐 Matplotlib `rc_context` 保存、Plotly 统一转交 `write_fit_html`），脚本保存体验大幅提升，桌面端 **D05 正式导出** 也能直接复用，零重复代码。

#### 4. 绘图层两个纯渲染硬需求（高频大数据量时无法靠数据组合替代）

- **L17 · Plotly WebGL（`scattergl`）**：实测 33 曲线 × 47 万点在 SVG 下达 10 MB、卡顿数秒；前端已完成兼容性全测，库侧只需按整图提供显式 WebGL 开关 + 不兼容样式自动回退 SVG，风险低、体验收益极高。
- **L20 · 折线标记稀疏（`markevery`）**：高频采样曲线开 marker 必然糊成实心带，且不能靠删除数据点绕过，必须在 `LineStyle` 与双后端翻译层支持（Matplotlib 原生 `markevery`，Plotly 在绘制 marker trace 时按步长切片）。

---

### Tier 2：按实际科研场景「用到再做」的增强 API（先不急）

| 候选 API | 为什么现有公式组合不出来 | 什么时候值得做 |
| --- | --- | --- |
| **曲线拟合 `fit`**（线性 / 多项式 / 指数 / 高斯） | 公式 AST 有意不做循环和非线性优化（`curve_fit`）；可复用现有 `parts` 机制一次输出拟合曲线 + 残差 + 参数/`R²` 表 | 当在桌面端频繁做衰减时间常数拟合、直线斜率/`R²` 或高斯峰拟合时 |
| **寻峰 `peaks`**（基于 `scipy.signal.find_peaks`） | 改变行数（每样品峰个数不同）且需峰高/峰距/显著度/半峰宽计算 | 当有拉曼、XRD、循环冲击多峰提取需求时 |
| **误差阴影带（`fill_between`）+ L37 多图层多样品叠画** | `Layer` 目前仅支持 `line` / `scatter`，多图层仅限 `by='sample'` | 与「组平均波形 ± 误差带」和「多样品实测点 + 拟合线」强绑定，**等上面两条启动后再一起补** |

---

### Tier 3：桌面端产品化收官项（决定能否长期日常托付）

砍掉原排期 7（L42）和 8（L43）后，[gui_plan.md](../../gui/gui_plan.md#L28-L68) 中真正高价值的主线精简为 **3 步收官**：

1. **D24 + D30（应用层 `app.py` 与 `PageServer` 缓存，顺手排查 D07 接线测试偶发访问冲突）** + 前端顺手把 `plotrange` 文案正名为「只取前 N 行」（[2026-12-11 定稿](../../collab/threads/2026-12-11.md#plotrange-layer-decision)第 4 条）；
2. **D05 + D09（正式导出：静态图 + HTML + 数据表 + Windows 实机中文字体验收）**；
3. **D02（`.plb` 工程打开与保存，压轴收官）** + 小清理（L33 外观默认值去重、L30 打包发布元数据、D23 独立重排工具退役评估）。

---

### Tier 4：明确建议「不做 / 无限期搁置」的清单

- **L42 视图变换 / L43 本批追加新图 / L49 混合步骤序列**：与现有计算层和多批次模型高度重叠；
- **L52 周期分析**：强领域特化，留在脚本用 `sample_views` 自由组合最合适；
- **长尾微调（L18、L19、L21、L22、L25、L28、L29、L31、L35、L36、L40）**：全部维持「真遇到具体痛点再开」，不主动消耗精力。

---

## 四、推荐的下一步三条路线（待用户拍板）

| 路线 | 包含内容 | 适合什么目标 |
| --- | --- | --- |
| **路线 A：极简收官（最快变成日常顺手软件）** | 取消/暂缓 L42、L43；库只补 **`DataSet` 写出** + **`DrawnFigure.save`（修 M3）** + **L17 WebGL**；直接推进 **D24/D30 → D05/D09（正式导出）→ D02（工程文件）** | 对当前计算与分析能力已满意，最想早日把桌面软件收成可保存工程、可正式导出图和表的稳定工具 |
| **路线 B：分析闭环再收官（推荐）** | 在路线 A 基础上，库侧再补 **`slice_x` + `resample`**（解决起始点裁窗 + 组平均波形，零 L42 复杂度）和可选 **L20 `markevery`**，再进 D24 → D05 → D02 | 希望“起始点对齐裁窗”和“同组平均曲线”都能开箱即用，同时彻底告别 L42 的架构负担 |
| **路线 C：扩展科研算子库** | 在路线 B 基础上，再补 **`fit`（拟合）** / **`peaks`（寻峰）** 与误差带绘图（L37） | 准备把 PlotLib 当作 Origin 的长期主力替代品，不仅做前处理和起始点，还要覆盖拟合与寻峰 |
