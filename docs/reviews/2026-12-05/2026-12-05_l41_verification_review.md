# L41 核心绘图逻辑重构与单图编辑（第 1～4c 步）：第三方严格复验报告（2026-12-05）

> **日期**：2026-12-05
> **审阅方**：第三方复核
> **审阅对象**：`HEAD`（`1dd0143`）至当前工作区 `src/` 下全部变更，覆盖 L41 第 1 步（计划收拢）、第 3 步（数据类型）、第 4a/4b/4c 步（`FigureEditor` 队列、计划与渲染层字段、状态回填、Plotly 曲线滑块补装）及方案 A 结构调整（`plan.py` 拆出 `batch.py`、重叠逻辑收回单图核心）；涉及 `src/plotlib/`（`plan.py`、`batch.py`、`figure_editor.py`、`plot_spec.py`、`plotter.py`、`backends/matplotlib_backend.py`、`backends/plotly_backend.py`、`messages/{zh-CN,en}.json`）及 `src/plotlib_gui/`（`panels/curve_plot_form.py`、`view_types.py`）
> **状态**：只读复验，未改动任何源码与测试；全部问题均已通过最小脚本黑盒复现，供后端在进入 L41 第 5 步（柱状图编辑）前收口完善。

---

## 执行摘要

本轮重构的架构方向和基础迁移非常扎实：

- 方案 A 将批量分图与柱状图计划拆入 [`batch.py`](../../../src/plotlib/batch.py)，使 [`plan.py`](../../../src/plotlib/plan.py) 成为不依赖 `Group` 与 `processor` 的纯单图核心，且 `plan_bars` 逐字节无差异、各模式下批量与单图核心逐字段对齐，无既有批量绘图回归；
- `FigureEditor` 的队列机制（`check`/`apply`/`undo`/`restore`/`preview`/`draw`/`state`）、图层标识追踪、`''`/`None`/`_UNSET` 三态、以及 [`PlotlyFigures.replaced()`](../../../src/plotlib/backends/plotly_backend.py#L126-L139) 自动补装曲线滑块均设计清晰；
- 750 项现有测试与 `pyright src tests` 全部零报错通过。

但在严格黑盒边界对抗测试中，检出 **4 处高优先级缺陷（`check()`/`apply()` 放行，但 `draw()` 崩溃或静默产出 `NaN`/`-inf`）**、**4 处中优先级缺陷（跨批次重放崩溃、颜色映射散点样式冲突、全局线色禁令绕过、非法值裸异常逃逸）** 以及 **4 处低优先级/设计边界提示**。核心根因集中在两处：

1. **增量校验与合并后最终状态脱节**：`FigureEditor` 对增量补丁单独校验，但合并已有队列或 `origin.ranges` 后未再做解析与合法性检查；
2. **跨批次重放的跳过范围不完整**：仅 `member_missing`/`layer_missing` 会进入 `skipped`，批次删右轴、删颜色映射、改图层画法或缩减样品时会直接崩溃。

建议先收口高、中优先级问题并补齐回归测试，再推进第 5 步。

---

## 一、自动化门禁与回归核查

| 检查项 | 结果 | 详情 |
| --- | --- | --- |
| `pyright src tests` | **通过** | `0 errors, 0 warnings, 0 informations` |
| `pytest`（`QT_QPA_PLATFORM=offscreen`） | **750 passed** | `tests/kernel` + `tests/tools` + `tests/prep` **670 passed**；`tests/gui --capture=sys` **80 passed** |
| `python docs/api/sync_api.py --check` | **通过** | 版本 `2.0.0`，`reference.rst` 索引检查通过 |
| 库文案目录 `src/plotlib/messages/{zh-CN,en}.json` | **通过** | 均为 `241` 键，中英完全对齐且严格按字典序排列 |
| `plan_bars` 迁入 `batch.py` 逐行比对 | **通过** | 与 `HEAD:src/plotlib/plan.py` 零行差异 |
| 批量与单图核心等价性核查 | **通过** | 覆盖 `all`、`sample`、`group`、`merged`、双 Y、负对数、散点颜色/大小映射、稀疏样品号、NaN 行、`plotrange`、`{name}` 占位符，逐字段与数组值完全一致 |
| `FigureEditor` 主干与滑块补装实测 | **通过** | 成员移除 → 跳过 → 重新加入恢复生效 → 撤销回到跳过；清曲线样式/成员色逐级回退正确；`replaced` 后累积/单页翻页与曲线滑块补装及双次替换均正常 |

---

## 二、检出问题清单（均已实际复现）

| 编号 | 级别 | 位置 | 主题 | 建议改法 |
| --- | --- | --- | --- | --- |
| E1 | **高** | [`plan.py`](../../../src/plotlib/plan.py#L247-L248)、[`figure_editor.py`](../../../src/plotlib/figure_editor.py#L607-L610) | 颜色条合并绕过 `_resolve_colorbar`，半自动/全自动 `limits`（如 `(0.0, None)`、`(None, None)`）在 `draw()` 崩溃 | 合并 `colorbar` 后对 `None` 端按共享范围或本图数据补齐边界，并统一走校验 |
| E2 | **高** | [`figure_editor.py`](../../../src/plotlib/figure_editor.py#L607-L610)、[`plan.py`](../../../src/plotlib/plan.py#L247-L248) | `x_axis`/`y_axis`/`y2_axis`/`colorbar` 先校验增量再合并，导致合法增量合出非法组合（如负范围 + 对数），在 `draw()` 崩溃 | 先合并再校验合并后的有效值；`colorbar` 须与 `ranges.colorbar` 合并后再校验 |
| E3 | **高** | [`plan.py`](../../../src/plotlib/plan.py#L245-L248) | 对数颜色条下新增含非正颜色值的成员（或线性改对数）跳过 `plan.color_log_nonpositive` 检查，产出 `RuntimeWarning` 与 `NaN`/`-inf` | 凡最终 `colorbar.scale == 'log'`，均须校验本图所有颜色映射点严格大于 0 |
| E4 | **高** | [`figure_editor.py`](../../../src/plotlib/figure_editor.py#L730-L731) | Matplotlib 侧非法 `AppearanceChanges`（`font_weight`、`frame.width`、`legend.position` 等）绕过 `check()`/`apply()`，延迟到 `draw()` 崩溃 | 对 `AppearanceChanges` 做后端无关或完整翻译层校验，避免依赖 `MatplotlibBackend.__init__` 的延迟校验 |
| E5 | **中** | [`figure_editor.py`](../../../src/plotlib/figure_editor.py#L604-L645) | 跨批次重放（`patches=旧队列`）时，批次移除右轴/颜色映射、变更图层画法或删减数据集样品直接崩溃，未进 `skipped` | 明确旧补丁（`not must_exist`）遇到目标失效或画法不兼容时的跳过原因，与 `layer_missing`/`member_missing` 一致 |
| E6 | **中** | [`figure_editor.py`](../../../src/plotlib/figure_editor.py#L748-L765)、[`matplotlib_backend.py`](../../../src/plotlib/backends/matplotlib_backend.py#L350-L354) | 颜色映射散点设 `ScatterStyle(filled=False)` 触发 Matplotlib `UserWarning` 且双后端仍画实心；映射冲突字段处理与 `make_scatter_formatter` 不一致 | 与 `make_scatter_formatter` 保持一致（拒绝颜色映射散点设 `filled=False` 等冲突字段，或明确覆盖策略并消除警告） |
| E7 | **中** | [`figure_editor.py`](../../../src/plotlib/figure_editor.py#L730-L731) | `AppearanceChanges(lines=LineStyle(color=...))` 绕过 `DataPlotter` 的 `plotter.lines_color` 禁令且静默无效 | 复用与 `DataPlotter.__init__` 相同的检查，拒绝全局 `lines.color` |
| E8 | **中** | [`figure_editor.py`](../../../src/plotlib/figure_editor.py#L730-L734) | 无效 `cmap`（及 Plotly 部分非法外观值）抛出原生 `ValueError`/`PlotlyError`，未包装为 `figure_editor.invalid` | 在 `_check_render` 捕获并统一包装为 `PlotlibValueError('figure_editor.invalid', ...)` |
| E9 | **低** | [`batch.py`](../../../src/plotlib/batch.py#L191)、[`plan.py`](../../../src/plotlib/plan.py#L588-L595) | `by='sample'`（`layout='xy'`）单图新增第 2 个成员后，所有曲线 `color_position` 仍为 `None`，后续改 `cmap` 不生效 | 确认是否符合预期；若期望多成员响应 `cmap`，在 `len(members) > 1` 时按本图补色带位置 |
| E10 | **低** | [`plan.py`](../../../src/plotlib/plan.py#L183-L250) | 直接调用 `plan_figure` 传空图层、仅右轴图层、重复 `id` 或非法 `kind` 缺少校验，抛裸 `IndexError`/`KeyError` | 在 `plan_figure` 补调图层校验，或文档明确其调用前置条件 |
| E11 | **低** | [`figure_editor.py`](../../../src/plotlib/figure_editor.py#L695)、[`plot_spec.py`](../../../src/plotlib/plot_spec.py#L699-L701) | `members` 和 `FigureMember.rows` 仅接受原生 `int`，拒绝 `np.int64` | 视库内惯例决定是否放宽为 `numbers.Integral`（排除 `bool`）并转为 `int` |
| E12 | **低** | [`figure_editor.py`](../../../src/plotlib/figure_editor.py#L450) | `FigureEditor.__init__` 中 `self._drawn` 已无任何读取点 | 保留 `figures[key]` 存在性检查后删掉冗余属性 `self._drawn` |

---

## 三、逐条详情与复现证据

### E1【高 · 合并解析缺失】颜色条半自动 / 全自动 `limits` 绕过 `check()`，在 `draw()` 崩溃

- **位置**：[`src/plotlib/plan.py`](../../../src/plotlib/plan.py#L247-L248)
- **成因**：当 `ranges` 已存在时，`plan_figure` 执行：

  ```python
  elif colorbar is not None and ranges.colorbar is not None:
      ranges = replace(ranges, colorbar=ranges.colorbar.updated(colorbar))
  ```

  `ColorbarStyle.updated()` 会用新的 `limits` 整体替换原有元组，却没有像 `_resolve_colorbar` 那样将 `None` 端解析为共享范围或数据边界。队列定稿（[`d04-backend-queue-final`](../../collab/threads/2026-12-05.md#d04-backend-queue-final)）明确约定「两端自动仍是 `(None, None)`」。
- **复现**：对颜色映射散点图执行 `editor.apply(FigurePatch(figure=FigureChanges(colorbar=ColorbarStyle(limits=lim))))`，分别测试 `lim = (0.0, None)`、`(None, 15.0)`、`(None, None)`：
  - `check()`、`apply()`、`preview()` 全部通过，`preview().spec.colorbar.limits` 保留未解析的 `None`；
  - 调用 `editor.draw()` 时，Matplotlib 与 Plotly 双后端均抛出：
    `PlotlibValueError: The colorbar range and title have not been resolved: ColorbarStyle(..., limits=(0.0, None), ...)`。
- **建议**：在 `plan_figure` 合并 `ranges.colorbar` 与单图 `colorbar` 时，对 `limits` 中的 `None` 端（单端或两端）解析回共享范围（或本图数据范围），并保证输出 `FigureSpec.colorbar` 始终处于完全解析且合法的状态。

### E2【高 · 校验时序错误】合并型字段先校验增量再合并，非法组合在 `draw()` 崩溃

- **位置**：[`src/plotlib/figure_editor.py`](../../../src/plotlib/figure_editor.py#L607-L610)、[`src/plotlib/plan.py`](../../../src/plotlib/plan.py#L247-L248)
- **成因**：`_resolve` 在第 607 行先调用 `self._check_figure(field.name, value)` 检查单次增量，再在第 609 行与已有值做 `updated(value)` 合并；`colorbar` 随后在 `plan_figure` 中还会再与 `ranges.colorbar` 合并，均未对合并后的最终对象再做校验。
- **复现**：
  1. **连续轴补丁**：补丁 0 设 `y_axis=AxisStyle(limits=(-5.0, 10.0))`，补丁 1 设 `y_axis=AxisStyle(scale='log')`（或反序；`x_axis`、`y2_axis` 同理）。两笔 `apply()` 均通过，合并得到 `AxisStyle(scale='log', limits=(-5.0, 10.0))`，双后端 `draw()` 均抛 `PlotlibValueError: The limits of a logarithmic axis must be greater than 0`。
  2. **颜色条跨批次合并（负范围 + 改对数）**：批次颜色值范围 `(-5.0, 30.0)`（线性），单图 `apply(colorbar=ColorbarStyle(scale='log'))` 通过，双后端 `draw()` 均抛 `PlotlibValueError: The limits of a logarithmic color scale must be positive, got (-5.0, 30.0)`。
  3. **颜色条跨批次合并（对数 + 改负范围）**：批次为 `ColorbarStyle(scale='log')`，单图 `apply(colorbar=ColorbarStyle(limits=(-5.0, 20.0)))` 通过，双后端 `draw()` 抛同上错误。
  4. **颜色条连续补丁**：补丁 0 设 `ColorbarStyle(limits=(-5.0, 10.0))`，补丁 1 设 `ColorbarStyle(scale='log')`，两笔 `apply()` 均通过，`draw()` 崩溃。
- **建议**：对 `_MERGED` 字段先合并（`colorbar` 需合并至 `ranges.colorbar` 之后，且连同 E1 完成 `None` 端解析），再校验合并结果；校验失败时拦截在 `check()`/`apply()` 阶段并指出 `figure`/`target`/`field`。

### E3【高 · 数值正确性】对数颜色条下新增非正颜色值成员跳过校验，静默产出 `NaN`/`-inf`

- **位置**：[`src/plotlib/plan.py`](../../../src/plotlib/plan.py#L245-L248)
- **成因**：批量绘图时 `_resolve_colorbar`（[`plan.py`](../../../src/plotlib/plan.py#L553-L554)）会检查 `scale == 'log'` 下所有点颜色值是否 `<= 0`，否则报 `plan.color_log_nonpositive`。但在 `plan_figure(..., ranges=origin.ranges)` 路径中完全跳过了 `_resolve_colorbar`。
- **复现**：`by='group'` 分组 `pos` 仅含正颜色值样品 `0, 1`，以 `colorbar=ColorbarStyle(scale='log')` 绘图；单图编辑执行 `FigureChanges(members=(0, 1, 2))` 加入颜色值含 `[-5.0, 0.0, 10.0]` 的样品 `2`：
  - `apply()`、`preview()`、`draw()` 全部不报错；
  - `style.py:651` 触发 `RuntimeWarning: divide by zero encountered in log10` 与 `invalid value encountered in log10`；
  - Plotly 渲染结果中样品 2 的 `marker.color` 为 `[np.float64(nan), np.float64(-inf), np.float64(1.0)]`；Matplotlib 中非正点被静默异常着色/屏蔽。
  - 若线性颜色条图通过 `ColorbarStyle(scale='log', limits=(1.0, 30.0))` 切换为对数而数据中仍有 `<= 0` 的点，同样绕过校验。
- **建议**：无论是否传入 `ranges`，只要最终 `colorbar.scale == 'log'`，就在 `plan_figure` 中校验当前图中全部颜色映射曲线的 `colors` 均大于 0（失败报 `plan.color_log_nonpositive`，由编辑器捕获包装为 `figure_editor.invalid`）。

### E4【高 · 双后端校验不对称】Matplotlib 侧非法 `AppearanceChanges` 绕过 `check()` 在 `draw()` 崩溃

- **位置**：[`src/plotlib/figure_editor.py`](../../../src/plotlib/figure_editor.py#L730-L731)
- **成因**：`_check_render` 依赖 `get_backend(...)` 构造后端来验证 `appearance`。`PlotlyBackend.__init__` 会立刻执行 `_create_template` 翻译 `frame`、`legend`、`ticks`、`font_weight`、`font_size`；但 `MatplotlibBackend.__init__` 仅校验了 `lines` 和 `cmap`，其余字段直到 `draw()` 时才调用 `translate_frame`、`translate_legend_style`、`_rc_params`。
- **复现**：在 Matplotlib 后端下对 `FigureEditor` 执行：
  - `AppearanceChanges(font_weight='bad')` → `check()`/`apply()` 通过 → `draw()` 抛 `ValueError: Key font.weight: bad is not a valid font weight.`；
  - `AppearanceChanges(frame=FrameStyle(width=-1))` → `check()`/`apply()` 通过 → `draw()` 抛 `PlotlibValueError: width must be greater than 0, got -1.`；
  - `AppearanceChanges(legend=LegendStyle(position='bad'))` → `check()`/`apply()` 通过 → `draw()` 抛 `PlotlibValueError: Unsupported legend position 'bad'...`；
  - 另：`AppearanceChanges(font_size=-5)` 与 `font_size=0` 在 Plotly 拒绝（抛裸 `ValueError`），在 Matplotlib 甚至连 `draw()` 都静默放行。
- **建议**：提供统一的 `Appearance` 校验函数（或在 `MatplotlibBackend.__init__` 提前校验 `frame`、`legend`、`ticks`、`font_size > 0`、`font_weight`），确保 `check()`/`apply()` 在双后端上语义一致，不会把非法外观放进队列。

### E5【中 · 跨批次重放】批次结构变化后重放旧队列直接崩溃，未进入 `skipped`

- **位置**：[`src/plotlib/figure_editor.py`](../../../src/plotlib/figure_editor.py#L604-L645)
- **成因**：`_resolve` 仅对 `patch.members` 的 `member_missing` 和 `patch.curves` 的 `member_missing`/`layer_missing` 判断了 `must_exist`，其余所有不兼容情况即使在 `strict=None`（重放旧队列）时也直接抛 `PlotlibValueError`。
- **复现**：均通过「批次 1 编辑 → 批次 2 修改配置重画 → `FigureEditor.from_figures(figs2, key, patches=ed1.patches).preview()`」复现：
  1. 批次 2 去掉右轴图层，旧队列含 `y2_axis`/`y2_title` → 抛 `figure_editor.no_right_axis`；
  2. 批次 2 去掉颜色映射，旧队列含 `colorbar` → 抛 `figure_editor.no_colorbar`；
  3. 批次 2 将图层 `'L'` 从 `kind='line'` 改为 `kind='scatter'`，旧队列含 `CurveChanges(layer='L', style=LineStyle(...))` → 抛 `figure_editor.style_kind`；
  4. 批次 2 换了不含样品 2 的数据集，旧队列含 `FigureChanges(members=(0, 2))` → 抛 `figure_editor.invalid`；
  5. 批次 2 在 `by='sample'` 下由 1 层改为 2 层，旧队列含 `FigureChanges(members=(0, 1))` → 抛 `figure_editor.invalid`。
- **建议**：核对 D04 跨批次重放的预期策略——对于旧补丁中因批次变更而失效的整图字段（右轴消失、颜色条消失）和图层画法变更，在 `not must_exist` 时应记录为 `SkippedChange`（保留在队列中待用户确认或撤销后恢复），避免重放整张图直接失败。

### E6【中 · 渲染冲突】颜色映射散点设 `ScatterStyle(filled=False)` 引发警告且未能空心

- **位置**：[`src/plotlib/figure_editor.py`](../../../src/plotlib/figure_editor.py#L748-L765)、[`src/plotlib/plan.py`](../../../src/plotlib/plan.py#L447-L448)、[`src/plotlib/backends/matplotlib_backend.py`](../../../src/plotlib/backends/matplotlib_backend.py#L350-L354)
- **复现**：对含 `ScatterMap(color=3, size=2)` 的散点图层应用 `CurveChanges(sample=0, layer='#0', style=ScatterStyle(color='red', filled=False, size=20))`：
  - `check()`/`apply()` 通过；
  - `plan.py:448` 仅清掉了 `style.color`，保留了 `filled=False` 与 `size=20`；
  - Matplotlib `draw()` 同时向 `ax.scatter()` 传入 `facecolors='none'` 与 `c=curve.colors`，触发 `UserWarning: You passed both c and facecolor/facecolors for the markers. c has precedence over facecolor/facecolors.`，点实际仍是实心；
  - Plotly `draw()` 中 `marker.color` 同样被 `curve.colors` 覆盖，未能空心；
  - 对比：`make_scatter_formatter` 明确禁止对颜色映射散点设 `color` 或 `filled=False`，并禁止对大小映射散点设 `size`。
- **建议**：在单图编辑对映射散点的样式校验（或应用）上与 `make_scatter_formatter` 对齐，至少不得向 Matplotlib 产生 `UserWarning` 或在 `state()` 中呈现实际未生效的冲突样式。

### E7【中 · 契约不一致】`AppearanceChanges(lines=LineStyle(color=...))` 绕过全局线色禁令

- **位置**：[`src/plotlib/figure_editor.py`](../../../src/plotlib/figure_editor.py#L730-L731)
- **复现**：
  - `DataPlotter(ds, lines=LineStyle(color='red'))` 报 `PlotlibValueError('plotter.lines_color')`；
  - `editor.apply(FigurePatch(figure=FigureChanges(appearance=AppearanceChanges(lines=LineStyle(color='red')))))` 在双后端均通过 `check()`、`apply()` 和 `draw()`，写入 `state()` 但渲染时完全无效。
- **建议**：在校验 `appearance` 时同步禁止 `lines.color is not None`，与 `DataPlotter.__init__` 保持一致。

### E8【中 · 异常口径不统一】无效 `cmap` 与部分 Plotly 外观错误逃逸为原生异常

- **位置**：[`src/plotlib/figure_editor.py`](../../../src/plotlib/figure_editor.py#L730-L734)
- **成因**：`_check_render` 仅 `except PlotlibError as error:`。
- **复现**：
  - `FigureChanges(cmap='not_a_cmap')` / `cmap=123` / `cmap=''`：Matplotlib 抛原生 `ValueError`（附带超长色带名列表），Plotly 抛 `plotly.exceptions.PlotlyError`；
  - `AppearanceChanges(font_size=-5)` / `font_weight='bad'`：Plotly 抛原生 `ValueError`。
  - 均未携带 `figure`/`target`/`field`，破坏了 `FigureEditor` 校验失败统一抛带定位信息的 `PlotlibValueError` 的契约。
- **建议**：在 `_check_render` 对 `cmap` 先做非空字符串校验，并将后端解析色带/模板抛出的 `ValueError`/`KeyError`/`PlotlyError` 统一包装为 `PlotlibValueError('figure_editor.invalid', figure=..., target=('figure',), field=name, detail=str(error))`。

### E9【低 · 配色语义确认】`by='sample'`（`layout='xy'`）新增第 2 成员时全员 `color_position=None`

- **位置**：[`src/plotlib/batch.py`](../../../src/plotlib/batch.py#L191)、[`src/plotlib/plan.py`](../../../src/plotlib/plan.py#L588-L595)
- **现状**：`by='sample'` 初始成员 `_color_position=None`。编辑成 `members=(0, 1)` 后，`_with_positions` 因 `all(m.color_position is None for m in members)` 原样返回，两条曲线均无色带位置。
- **实测**：双后端仍会按默认色序区分颜色（Matplotlib 为 `#1f77b4`、`#ff7f0e`；Plotly 走默认色序），不会撞色；但此时修改 `FigureChanges(cmap='viridis')` 对这两条线完全无效。
- **建议**：确认「`by='sample'` 单图加成员后是否沿用后端默认色序、不走 `cmap`」是否符合预期；若希望多成员图统一响应 `cmap`，可在 `len(members) > 1` 时按本图排名补上色带位置。

### E10【低 · 内部核心防御】直接调用 `plan_figure` 缺少图层校验

- **位置**：[`src/plotlib/plan.py`](../../../src/plotlib/plan.py#L183-L250)
- **复现**：直接调用 `plan_figure(ds, layers, [FigureMember(0)], key='k', name='n', layout='xy')`：
  - `layers=[]` 或 `[Layer(0, 1, side='right')]` 抛裸 `IndexError: list index out of range`；
  - 重复 `id`（`id='a'` × 2）或非法 `id='#x'` 静默通过；
  - 非法 `kind='bar'` 抛裸 `KeyError: 'bar'`。
- **建议**：虽然通过 `FigureEditor` 调用时 `origin.layers` 已经过 `plan_batch` 校验，但若 `plan_figure` 计划作为独立单图核心被外部或脚本直接调用，建议在入口补调 `_check_layers` / `_check_layer_ids` / `_check_mapping`（或于文档明确前置条件）。

### E11【低 · NumPy 整数兼容】`members` 与 `FigureMember.rows` 拒绝 `np.int64`

- **位置**：[`src/plotlib/figure_editor.py`](../../../src/plotlib/figure_editor.py#L695)、[`src/plotlib/plot_spec.py`](../../../src/plotlib/plot_spec.py#L699-L701)
- **复现**：传入 `FigureChanges(members=(np.int64(0),))` 报 `figure_editor.invalid`，传入 `FigureMember(sample=0, rows=np.int64(2))` 报 `PlotlibTypeError('figures.member_rows_type')`。
- **建议**：若需兼顾脚本侧 NumPy 索引，可统一改为 `isinstance(v, Integral) and not isinstance(v, bool)` 并规范为原生 `int`；若库内按约定只收原生 `int`，维持现状即可。

### E12【低 · 死代码清理】`FigureEditor._drawn` 未使用

- **位置**：[`src/plotlib/figure_editor.py`](../../../src/plotlib/figure_editor.py#L450)
- **现状**：4b 改为统一从 `origin` 取底稿后，`self._drawn` 在整个模块内再无引用。
- **建议**：在 `from_figures` 或 `__init__` 保留 `figures[key]` 校验存在性后，移除 `self._drawn`。

---

## 四、总体评价与验收建议

1. **方案 A 与 4a～4c 主干认可**：`plan.py` / `batch.py` 拆分边界合理，既有批量绘图路径（含 `plan_bars`）未见回归，4c 的 `PlotlyFigures.replaced` 滑块补装简洁干净。
2. **进入第 5 步前的建议门槛**：优先修复 **E1～E4（高）** 与 **E5～E8（中）**，并在 `tests/kernel/test_figure_editor.py` 补充对应回归用例（合并后轴/颜色条非法组合、半自动/全自动颜色条范围、对数颜色条新增非正值成员、Matplotlib 非法外观、跨批次结构变化重放跳过、映射散点冲突样式、`lines.color` 与非法 `cmap` 包装）。
3. **E9～E12（低）** 由后端视设计意图酌情一并处理或回复说明即可。
