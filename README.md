# PlotLib

PlotLib 是一个用于多样品实验数据处理和批量绘图的 Python 库。它按「样品 × 通道」组织数据，支持按条件选列、逐样品变换和分组计算，并使用同一套绘图接口生成 Matplotlib 静态图和 Plotly 交互图。

[在线 API 文档](https://sjrbcxk.github.io/PlotLib/)

## 安装

需要 Python 3.14 或更新版本。克隆仓库后可使用可编辑模式安装。

```bash
git clone https://github.com/SJRBCXK/PlotLib.git
cd PlotLib
python -m pip install -e .
```

基础依赖包括 Matplotlib、NumPy、pandas、SciPy、PyWavelets，以及读取 Excel 文件所需的 openpyxl 和 xlrd。可选依赖可以组合安装，例如 `python -m pip install -e ".[interactive,test]"`。

| 可选依赖 | 用途 |
| --- | --- |
| `interactive` | 启用 Plotly 后端和交互式 HTML 导出 |
| `gui` | 安装 PySide6 和 Plotly，供桌面程序 `plotlib-gui` 和 `tools/` 中的 Qt 工具使用 |
| `test` | 运行测试和覆盖率检查。Plotly 渲染测试需要本机安装 Chrome |
| `docs` | 使用 Sphinx 生成 API 文档 |

## 快速开始

以下示例读取每个样品占 6 列的文件（含 1 列标识），并在同一坐标系中绘制全部样品。通道号从 `0` 开始，仅计算数据列。

```python
import matplotlib.pyplot as plt

from plotlib import Dataloader, DataPlotter

data = Dataloader(columns_per_sample=6).load_data("experiment.csv")
DataPlotter(data, channel_x=0, channel_y=1).plot()
plt.show()
```

省略 `load_data()` 的路径参数可打开文件选择对话框。取消选择会引发 `NoFileSelected`。从仓库根目录运行示例时，项目的 `matplotlibrc` 默认使用 `TkAgg`。

## 输入数据

支持 `.csv`、`.xlsx`、`.xls`、`.txt` 和 `.dat` 文件，扩展名不区分大小写。文件按列横向排列样品。每个样品占相同列数，第一列为标识列，其余为数据列。首行记录样品名和通道单位，从第二行起读取数据。下表的表头用于说明列的用途，无需写入文件。

| 标识列 | 通道 0 | 通道 1 | 标识列 | 通道 0 | 通道 1 |
| --- | --- | --- | --- | --- | --- |
| Sample 1 | Hz | Ohm | Sample 2 | Hz | Ohm |
| | 1000 | 50.2 | | 1000 | 48.7 |
| | 2000 | 44.9 | | 2000 | 42.1 |

这个示例对应 `columns_per_sample=3`。同一通道在各样品中的单位应一致。`Dataloader.load_data()` 返回 `DataSet`，其中 `data` 是数值矩阵，`names`、`units`、`sample_idx` 和 `channel_idx` 分别记录各列的样品名、单位、样品号和通道号。

### 选择与变换

`select()` 选择数据列，返回不可修改的选区；`by()` 在选区的结果里继续筛选，返回新的选区。用 `to_dataset()` 导出子数据集。

```python
from plotlib import select

selected = select(data, "samples", [0, 1]).by("Ohm").to_dataset()
```

选择条件可以是 `"all"`、`"samples"` 加样品号列表、列名、单位或列索引。传入多个条件时按输入顺序组合选列。

`for sample in dataset` 逐样品返回子数据集，等同于 `dataset.iter("samples")`。`dataset.column` 提供按列访问的视图，也可以通过 `dataset.iter()` 按名称、单位或通道遍历。

计算写成脚本里的显式循环：`sample_views()` 逐样品给出选中通道的数值（`values`，已去掉末尾补齐的 NaN），回调算出结果，`merge()` 把结果组成新的数据集，原数据集不变。

```python
from plotlib import merge, norm, sample_views, select

sel = select(data, "Zs'(ohm)", "Zs''(ohm)")
results = {sample.id: norm(sample.values) for sample in sample_views(sel)}
data_with_z = merge(sel, results, units="|Z|(ohm)", label="norm")
```

- `merge()` 默认保留每个样品的全部原通道，把结果追加为新通道；行数会变的结果（如找峰）用 `mode="extract"`，只留结果列。
- 自定义回调的结果要写明单位（`units=`，无量纲写 `''`），也可以返回 `ResultColumns(data, units=..., names=...)` 逐列给出。
- 新列默认以样品名命名，`label` 会接在后面，如 `S0_norm`。
- 需要把同一分组的几个样品放在一起算时，用 `group_views()` 逐组循环，再用 `merge_groups()` 组成每组一个新样品；给出 `x=` 时自动带上 x 通道，并检查组内各样品的 x 一致。组内汇总（均值、标准误差等）用 `reduce_groups()`。

常用计算已登记在库里，按名字调用，库内部走同样的循环和归并：

```python
from plotlib import run_operation, select

data_with_z = run_operation(select(data, "Zs'(ohm)", "Zs''(ohm)"), "norm", units="|Z|(ohm)")
```

- 结果列的标题默认按登记的占位模板生成（如 `|Zs'(ohm), Zs''(ohm)|`），用 `units=` 写成实际单位。
- 需要 X 的计算可指定原通道号，也可用 `x='index'` 按各样品从 0 起的行序号计算。选择原通道作 X 时，其余所选通道作为 Y。
- 内置计算包括范数 `norm`、归一化 `normalize`、平滑 `smooth`、求导 `derivative`、起点归零 `zero`、缩放平移 `scale`、累积积分 `integrate`、基线扣除 `baseline` 和滤波 `filter`。按列汇总 `reduce` 和起始点检测 `onset` 为每个样品提取一行结果。
- `operations()` 列出已登记的计算，`register_operation()` 登记新的计算。

单式公式用 `cN` 引用原通道。例如用两个通道计算阻抗的模。

```python
from plotlib import run_formula

data_with_z = run_formula(data, "sqrt(c1**2 + c2**2)", units="|Z|(ohm)")
```

- 能写数字、`cN`、常数 `pi`、`e`、`inf`、`nan`，`+ - * / **`、正负号，
  比较（可以连写，如 `10 <= c0 <= 1000`）、`and`、`or`、`not`、`a if 条件 else b`，
  以及 `formula_functions()` 列出的函数（返回最少、最多参数个数）：
  - 逐点的 `sqrt`、`ln`、`log10`、`arctan2`、`round`、`clip`、`erf`、`gamma` 等；
  - 整列的 `cumsum`、`derivative(y, x)`、`cumtrapz(y, x)`、`smooth(y, 窗口)`、`unwrap`；
  - `index(y)` 生成行序号，可写成 `derivative(c0, index(c0))` 对单列数据求导；
  - 筛选和分段的 `where(条件, 是, 否)`、`isnan`、`xor` 等，如 `where(isnan(c1), 0, c1)`；
  - 跳过 NaN 的样品内汇总 `max`、`first`、`std`、`percentile`、`trapz(y, x)` 等（如 `c1 / first(c1)`）。
- 比较和判断的结果存成 1、0。别的写法一律报错，不会当作代码执行。
- 分行公式传入有序的 `(变量名, 表达式)` 对，后面的行可以引用已定义的变量。用 `outputs` 选择结果列，省略时选末行变量。
- 用 `y` 指代当前通道，再通过 `each` 指定套用通道，可以对多个原通道分别执行同一份公式。
- `parse_formula()` 可提前检查公式。能定位的错误会给出字段内字符范围，分行公式还报告行号和字段。

桌面程序可从 **分析** 菜单打开内置计算、公式和起始点检测。试算默认显示参与计算的通道和结果列，预览筛选只影响查看范围。确认后可把完整计算结果保存为子数据集。 [数据处理指南](docs/api/data.rst) · [桌面程序指南](docs/api/desktop.rst)

## 绘图

`plot()` 用 `by` 指定样品的分图方式，用 `layers` 指定各样品绘制的图层。`Layer(x, y, kind, side)` 的前两个参数指定 X、Y 通道，`kind` 选择折线（`'line'`）或散点（`'scatter'`），`side` 选择左轴（`'left'`）或右轴（`'right'`）。省略通道时使用构造 `DataPlotter` 时指定的 `channel_x` 和 `channel_y`。

| `by` | 用途 | 图的键 | 默认尺寸（英寸） |
| --- | --- | --- | --- |
| `'all'`（默认） | 在同一坐标系中绘制所有样品 | `'main'` | 10 × 8 |
| `'group'` | 按组绘制。`merge_groups=True` 时将各组合并到同一张图 | 组名或 `'main'` | 16 × 12 |
| `'sample'` | 每个样品一张图，如显示两个通道之间的关系 | 样品号 | 12 × 8 |

```python
from plotlib import DataPlotter, Layer

plotter = DataPlotter(data, channel_x=0, channel_y=1)
plotter.plot()                                      # 全部样品一张折线图
plotter.plot(Layer(kind="scatter"))                 # 同样的两个通道画成散点
plotter.plot(Layer(1, 2), by="sample")              # 每个样品一张：通道 1 对通道 2
plotter.plot([Layer(0, 1, kind="scatter"), Layer(0, 3)], by="sample")   # 每个样品：实测点 + 拟合线
```

绘制多个图层时须使用 `by='sample'`。每条曲线的图例条目采用对应 Y 通道的列标题，图例标题默认使用样品名。

`DataPlotter(figsize=(宽, 高), dpi=100)` 可统一指定图尺寸和绘图分辨率。`plotrange` 可限制每条曲线使用的数据点数。
`plot()` 和 `plot_bars()` 返回本次绘图的结果容器。每次调用各有一份结果，可按图键取出 `DrawnFigure`。
例如，`figures = plotter.plot()` 之后，用 `figures["main"].fig` 取得默认总图的原生图形。
Matplotlib 的结果用完可调用 `figures.close()` 关闭其中的所有图窗。

### 分组绘图

`Group` 在创建时校验样品号。分组对象与绘图器使用同一个 `DataSet`。

```python
from plotlib import DataPlotter, Group

groups = Group(data, {
    "Group A": {"num": [0, 1], "linestyle": "solid"},
    "Group B": {"num": [2, 3], "linestyle": "dash", "marker": "circle", "color": "red"},
})

plotter = DataPlotter(data, groups=groups, channel_x=0, channel_y=1)
plotter.plot(by="group", legend_title="{name}")
```

分组线型适用于折线，标记适用于折线和散点。指定的分组颜色应用于组内样品，启用散点颜色映射时由映射值决定点色。
合并绘图时，重复出现的样品采用第一个所属分组的样式。未指定分组颜色时，合并图按各组首个样品的颜色配色，独立分组图按样品配色。

### 散点颜色与大小映射

在散点图层中用 `ScatterMap` 指定颜色或大小通道。以下示例假设通道 0 是正值频率，通道 1、2 分别是实部和虚部。

```python
from plotlib import ColorbarStyle, DataPlotter, Layer, ScatterMap

plotter = DataPlotter(data)
plotter.plot(
    Layer(1, 2, kind="scatter", mapping=ScatterMap(color=0)),
    colorbar=ColorbarStyle(scale="log"),
)
```

一次 `plot()` 仅支持一个颜色映射图层，各张图共用颜色范围。默认线性着色，颜色条标题取颜色通道的列标题。设置 `limits=(下限, 上限)` 可固定范围，某一端也可设为 `None` 以自动取值。对数色标要求用于着色的值和范围端点均为正。

`ScatterMap(size=3, size_range=(4, 16))` 将通道 3 映射为散点大小。映射值与点的面积呈线性关系，`size_range` 指定最小和最大直径，单位为磅。颜色和大小可同时映射。

如需自定义颜色条，可在整图回调中读取 `axes['colorbar']`。Matplotlib 返回 `Colorbar` 对象，Plotly 返回布局中的轴名 `'coloraxis'`。

图例按样品列出，不说明点的大小对应的数值。需要大小图例时可在整图回调中自行添加。以下为 Matplotlib 示例，按面积线性的规则由数值算出直径：

```python
import numpy as np
from matplotlib.lines import Line2D

lo, hi = 4, 16                                           # 与 ScatterMap 的 size_range 相同
values = data.data[:, np.array(data.channel_idx) == 3]   # 大小通道的全部数据
values = values[~np.isnan(values)]

def size_legend(fig, axes):
    if values.size == 0:                                 # 没有有效值时不添加大小图例
        return
    vmin, vmax = values.min(), values.max()
    if vmin == vmax:                                     # 数值全部相同时，点取面积区间的中点
        levels, diameters = [vmin], [np.sqrt((lo**2 + hi**2) / 2)]
    else:                                                # 直径的平方随数值线性变化
        levels = np.linspace(vmin, vmax, 3)
        diameters = np.sqrt(lo**2 + (levels - vmin) / (vmax - vmin) * (hi**2 - lo**2))
    ax = axes["left"]
    samples = ax.get_legend()                            # 先取出样品图例，添加大小图例后再放回
    handles = [Line2D([], [], linestyle="none", marker="o", markersize=d, color="gray", label=f"{v:.3g}")
               for v, d in zip(levels, diameters)]
    ax.legend(handles=handles, title="S(%)", loc="lower right")
    if samples is not None:
        ax.add_artist(samples)

plotter.plot(Layer(1, 2, kind="scatter", mapping=ScatterMap(size=3)), figure_formatter=size_legend)
```

大小范围按实际画出的点计算。数据含有 X、Y 非有限值，或设置了 `plotrange` 时，`vmin`、`vmax` 应从画出的点中取得。

### 双 Y 轴和图例

```python
from plotlib import AxesFormatter, AxisStyle, DataPlotter, Layer, make_axes_formatter

DataPlotter(data).plot(
    [Layer(0, 2),                   # 左侧曲线的 X、Y 通道
     Layer(3, 4, side="right")],    # 右侧曲线的 X、Y 通道
    by="sample",
    formatters={"right": AxesFormatter(axes=make_axes_formatter(y=AxisStyle(scale="log")))},
)
```

双 Y 轴图的两条曲线可以取自不同的 X 通道，这些通道的数据应能在同一 X 轴上解释。默认将左、右 Y 轴及其对应曲线分别设为红色和蓝色，整图使用一个图例。回调按轴打包成 `AxesFormatter`，用 `{"left": ..., "right": ...}` 分别给两侧；图例回调只能放在左侧。X 轴两侧共用，任一侧改 X 都作用在同一根轴上。

`legend_title` 中的 `{name}` 在分组独立绘制时替换为组名，每个样品一张图时替换为样品名；多线图和合并分组图会原样显示传入的文本。默认 `'auto'`：一个样品画多个图层（如双 Y 轴图）时使用样品名，否则不加标题；传入 `None` 可隐藏标题。

### 柱状图

`plot_bars()` 将数据排成一张表：X 轴上的类别是一维，每个类别中并排或堆叠的系列是另一维，系列显示在图例中。两维中恰有一维是通道，另一维是样品或分组。

| `x` | `series` | 用途 |
| --- | --- | --- |
| `'sample'`（默认） | `'channel'`（默认） | 每个样品一组柱，比较该样品的各项指标 |
| `'channel'` | `'sample'` | 每个通道一组柱，比较各样品 |
| `'channel'` | `'group'` | 每个通道一组柱，比较各分组 |
| `'group'` | `'channel'` | 每个分组一组柱，比较该分组的各项指标 |

```python
from plotlib import BarStyle, DataPlotter

plotter = DataPlotter(data, groups=groups)
plotter.plot_bars([1, 2], reduce="mean", errors="std")           # 柱高取各列均值，误差棒为多行之间的标准差
plotter.plot_bars([1, 2], x="channel", series="group", reduce="max", errors="sem")
plotter.plot_bars([1, 2], reduce="mean", mode="stack", styles={   # 黑白堆叠图，用纹理区分通道
    1: BarStyle(color="white", edge_color="black", hatch="slash"),
    2: BarStyle(color="white", edge_color="black", hatch="dot"),
})
```

- `reduce` 将每格的多行数据汇总为柱高，可选值见 `plotlib.compute.reduce_values`。省略时每格至多一个有效值。涉及分组时，先汇总每个样品，再对组内各样品取均值。
- `errors` 绘制对称误差棒。`'std'` 和 `'sem'` 在分组时以组内各样品的汇总值计算，按样品绘制时以同一列的多行数据计算，并要求 `reduce='mean'`。按样品绘制还可以用 `{值通道: 误差通道}` 指定误差来源。
- `mode='stack'` 时正负值分别累加。叠加的通道应单位相同。
- `styles` 传入一个 `BarStyle` 时作用于全部系列，传入 `{系列键: BarStyle}` 时逐个指定。键为样品号、通道号或组名。误差棒端帽长度 `capsize` 只能在这里设置。

柱状图使用单个 Y 轴，结果容器里只有一张图 `figures["main"]`。若要在绘制过程中调整系列样式，可向 `plot_bars()` 传入 `formatters=AxesFormatter(bars=make_bar_formatter(...))`。Y 轴标题使用共用的通道列标题，列标题不一致时留空。

## 样式与格式化

通过 `DataPlotter` 设置全局样式，通过格式化器更新图中指定坐标轴、曲线和图例。每层只覆盖明确提供的字段。样式优先级由低到高依次为库默认值、版式预设、`DataPlotter` 全局设置、分组样式和格式化器。

| 样式对象 | 主要字段 | 使用位置 |
| --- | --- | --- |
| `LineStyle` | `width`、`color`、`linestyle`、`marker`、`marker_size` | `DataPlotter(lines=...)` 和 `make_lines_formatter()`。全局颜色由样品配色决定，单组或单轴曲线颜色可单独配置 |
| `ScatterStyle` | `color`、`marker`、`size`、`filled`、`edge_color`、`edge_width`、`alpha` | `make_scatter_formatter()` |
| `BarStyle` | `color`、`edge_color`、`edge_width`、`hatch`、`error_color`、`error_width`、`capsize` | `plot_bars(styles=...)` 和 `make_bar_formatter()` |
| `ColorbarStyle` | `cmap`、`limits`、`scale`、`title` | `plot(colorbar=...)` |
| `AxisStyle` | `scale`、`limits`、`format`、`scaler`、`color` | `make_axes_formatter(x=..., y=...)` |
| `FrameStyle` | `width`、`top`、`right` | `DataPlotter(frame=...)` 和 `make_axes_formatter(frame=...)` |
| `LegendStyle` | `position`、`font_size`、`frame`、`draggable` | `DataPlotter(legend=...)` 和 `make_legend_formatter()` |
| `TickStyle` | 主、次刻度的方向、尺寸及标签 | `DataPlotter(ticks=...)` 和 `make_axes_formatter(ticks=...)` |

线宽、长度和字号以磅为单位。Plotly 按 `dpi` 将它们转换为像素，例如默认的 10 × 8 英寸多线图对应 1000 × 800 像素。
默认线宽和轴线宽度均为 3 磅，图例字号为 10 磅。双 Y 轴图默认显示完整边框。

### 样式取值

- 线型可选 `'solid'`、`'dash'`、`'dot'`、`'dashdot'`，也可以用 `(3, 5)` 等元组自定义虚线。虚线段长和间隔以线宽的倍数表示。
- 标记可选 `'circle'`、`'square'`、`'triangle-up'`、`'triangle-down'`、`'diamond'`、`'cross'` 和 `'x'`。
- 颜色支持 CSS 颜色名、`'#rrggbb'` 或由三个 0–255 整数组成的 RGB 元组。
- 图内图例位置支持 `'upper right'`、`'upper left'`、`'lower right'`、`'lower left'`、`'upper center'`、`'lower center'`、`'center left'`、`'center right'`、`'center'` 和 `'best'`。图外支持 `'outside right'` 和 `'outside top right'`。

PlotLib 会把这些跨后端取值转换为绘图库的原生参数。无效取值会引发异常。

### 刻度

| 字段 | 含义 | 默认 |
| --- | --- | --- |
| `direction` | 主、次刻度朝外 `'out'` 或朝内 `'in'` | `'out'` |
| `length` / `width` | 主刻度的长度和线宽 | 6 / 3 磅 |
| `minor` | 是否显示次刻度线 | `True` |
| `minor_length` / `minor_width` | 次刻度的长度和线宽 | 3 / 3 磅 |
| `label_font` / `label_size` / `label_pad` | 刻度标签的字体、字号及与刻度线的间距 | 字体、字号沿用全局设置，间距采用后端默认值 |
| `minor_labels` | `'none'` 隐藏标签，`'short'` 在对数轴显示首位数字，`'full'` 显示完整数值 | `'none'` |
| `minor_label_font` / `minor_label_size` / `minor_label_pad` | 单独设置次刻度标签的字体、字号和间距，仅 Matplotlib 支持 | 沿用主刻度标签样式 |

Plotly 仅在对数轴上支持次刻度标签。对数轴同时使用显式 `AxisStyle.format` 和 `minor_labels='none'` 时，PlotLib 默认每个数量级放置一个主刻度。局部放大到不含整数量级的范围时，可能看不到主刻度标签。若要自定义主刻度间距，可在 Plotly 的 `custom` 回调中设置 `dtick` 或 `tickmode`。Plotly 对数轴的显式格式与 `minor_labels='short'` 同时使用会在绘图时引发 `ValueError`。

### 格式化器

```python
from plotlib import (
    AxesFormatter, AxisStyle, DataPlotter, FrameStyle, LegendStyle, LineStyle, TickStyle,
    make_axes_formatter, make_legend_formatter, make_lines_formatter,
)

axes_fmt = make_axes_formatter(
    x=AxisStyle(scale="log", limits=(0.001, 100), format="{x:.2e}"),
    y=AxisStyle(limits=(0, None), format="{y:.1f}"),
    frame=FrameStyle(top=True, right=True),
    custom=[lambda ax, fig: ax.grid(True)],
)
lines_fmt = make_lines_formatter(LineStyle(width=2, linestyle="dash", marker="circle"))
legend_fmt = make_legend_formatter(LegendStyle(position="upper right", font_size=12))

DataPlotter(data, ticks=TickStyle(length=8)).plot(
    formatters=AxesFormatter(axes=axes_fmt, lines=lines_fmt, legend=legend_fmt),
)
```

`AxisStyle.limits` 使用数据坐标，`None` 表示该侧边界自动计算。对数轴的显式边界必须为正值。`AxisStyle.scaler` 只缩放 Matplotlib 的刻度显示值。

格式化器按轴打包成 `AxesFormatter(axes=..., lines=..., scatter=..., legend=...)`，交给 `plot(formatters=...)`：只给一个时作用于左轴，`{"left": ..., "right": ...}` 分别给两侧。柱状图用 `plot_bars(formatters=AxesFormatter(axes=..., bars=..., legend=...))`，只有左轴。坐标轴格式化器在 Matplotlib 中接收 `(ax, fig)`，在 Plotly 中接收 `(轴名, fig)`，例如 `('yaxis2', fig)`。曲线和图例格式化器分别接收对象序列。通过工厂的 `custom` 参数传入的曲线或图例回调，会在样式应用后逐个接收原生对象。同类回调可用 `combine_formatters()` 按顺序组合。

`figure_formatter(fig, axes)` 在各轴回调之后执行。`axes` 按 `'left'` 和 `'right'` 索引，值为 Matplotlib 的轴对象或 Plotly 的轴名。

### 轴线过原点（蝴蝶图）

蝴蝶曲线等数据跨越四个象限时，可在坐标轴回调中用原生代码移动轴线。

```python
from plotlib import AxesFormatter, DataPlotter, make_axes_formatter

def origin_axes(ax, fig):            # Matplotlib：轴线移到原点，刻度随之移动
    for side in ("left", "bottom"):
        ax.spines[side].set_position("zero")
    ax.spines[["top", "right"]].set_visible(False)
    ax.xaxis.set_label_coords(0.5, -0.08)       # 坐标轴标题留在图框外侧，不随轴线移动
    ax.yaxis.set_label_coords(-0.1, 0.5)

def zero_lines(axis, fig):           # Plotly：零线划分四象限，刻度留在外框
    fig.update_xaxes(zeroline=True, zerolinecolor="black", zerolinewidth=1.5)
    fig.update_yaxes(zeroline=True, zerolinecolor="black", zerolinewidth=1.5)

DataPlotter(data).plot(formatters=AxesFormatter(axes=make_axes_formatter(custom=[origin_axes])))
DataPlotter(data, backend="plotly").plot(
    formatters=AxesFormatter(axes=make_axes_formatter(custom=[zero_lines], backend="plotly")),
)
```

Plotly 不能把轴线固定在某个数据值上，示例改用零线。零线在缩放和平移时跟随数据。

## Plotly 交互图与 HTML 导出

安装 `interactive` 后，可使用 `backend='plotly'` 生成交互图。格式化器也应指定相同的后端。

```python
from plotlib import AxesFormatter, AxisStyle, Dataloader, DataPlotter, make_axes_formatter
from plotlib.html_export import write_fit_html

data = Dataloader(columns_per_sample=6).load_data("piezo.csv")
axes_fmt = make_axes_formatter(
    x=AxisStyle(scale="log", limits=(0.001, None), format="{x:.0e}"),
    backend="plotly",
)
plotter = DataPlotter(data, channel_x=2, channel_y=4, plotrange=300, backend="plotly")
fig = plotter.plot(formatters=AxesFormatter(axes=axes_fmt)).add_slider(mode="cumulative")
write_fit_html(fig, "plot.html", title="压电极化测试")
```

### 滑块和分页

Plotly 的结果和 Matplotlib 一样，每个图键是一张独立的图。

`add_slider()` 为只有一张图的结果添加曲线滑块，一个档位对应一条曲线，默认模式为 `'cumulative'`（从第一条累加到当前这条），`'single'` 只显示当前这条。它原地修改那张图并返回 `go.Figure`。

分组独立绘制（`by='group'`）和每个样品一张（`by='sample'`）的多张图用 `add_page_slider()` 翻页，返回 `PlotlyPages`：

- `'single'`（默认）：每页就是那张独立的图，保留自己的坐标轴、单位和尺寸。交给 `write_fit_html()` 输出翻页网页，网页底部的翻页条一次显示一页。
- `'cumulative'`：各页重画进一张合成图 `pages.fig`，第 i 档把第一页到第 i 页叠在同一套坐标轴上。合成图共用坐标轴和外观。若各页的图尺寸、版式等整图设置不兼容，报错会列出受影响的页键和设置。

`slider_formatter` 调整 Plotly 滑块的外观，用于曲线滑块和累积翻页。单页翻页的控件由网页统一绘制。
Plotly 滑块切换时，整图回调附加的参考线等保留各自的可见性。

```python
pages = DataPlotter(data, backend="plotly").plot(Layer(1, 2), by="sample").add_page_slider()
write_fit_html(pages, "pages.html", initial_page=2)    # 打开时停在样品 2
```

绘图后可以从 `plotlib.figure_editor` 导入 `FigureEditor`，按图键修改指定结果的轴标题、图幅或样式等设置。桌面程序也提供批次与单图编辑。 [绘图指南](docs/api/plotting.rst) · [桌面程序指南](docs/api/desktop.rst)

桌面正式导出支持按当前批次配方重画并写出 Matplotlib 图片或 Plotly HTML，也可从数据集目录及工作台将整表或当前可见列导出为 CSV、XLSX。工作台支持转换输出表，整理不同通道标题的列并导出。 [桌面程序指南](docs/api/desktop.rst)

### 后端限制

Plotly 支持 `'linear'` 和 `'log'`，刻度格式支持 `.Nf`、`.Ne`、`.Ng` 和 `.N%`，其中 `N` 为精度。`scaler` 和单独设置次刻度标签样式仅由 Matplotlib 支持。Plotly 图例的拖动设置通过 `fig.show(config=...)` 或导出时的 `config` 传入显示端。

### 离线页面

`write_fit_html()` 默认内嵌 Plotly.js。页面按图的固定像素尺寸排版，并随宿主窗口等比缩放和居中。可通过 `side_html` 附加右侧面板，通过 `side_width` 和 `gap` 设置面板宽度和间距。面板脚本可监听 `plotly_sliderchange` 事件。传入 `PlotlyPages` 时，单页翻页输出翻页网页（Plotly.js 只引入一份，打开时只画当前页），累积翻页输出合成图，`initial_page` 指定打开时停在哪一页。 [联动面板示例](scripts/assets/piezo_panel.html)

## 实验示例

### 电化学阻抗谱

以下示例假设每个样品占 8 列，通道 5 为阻抗实部，通道 6 为阻抗虚部。`Layer(neglog_y=True)` 会绘制 Y 数据的绝对值，并为刻度标签添加负号。

```python
import matplotlib.pyplot as plt

from plotlib import AxesFormatter, AxisStyle, Dataloader, DataPlotter, Group, Layer, make_axes_formatter

data = Dataloader(columns_per_sample=8).load_data("eis.csv")
axes_fmt = make_axes_formatter(
    x=AxisStyle(format="{x:.1e}"),
    y=AxisStyle(format="{y:.1e}"),
)
groups = Group(data, {
    "Group A": {"num": [0, 1], "linestyle": "solid"},
    "Group B": {"num": [2, 3], "linestyle": "dash"},
})
plotter = DataPlotter(data, groups=groups, channel_x=5, channel_y=6)
plotter.plot(Layer(neglog_y=True), formatters=AxesFormatter(axes=axes_fmt))
plotter.plot(Layer(neglog_y=True), by="group", formatters=AxesFormatter(axes=axes_fmt))
plt.show()
```

### 压电测试

以下示例先绘制位移与电压的关系，再生成一个双 Y 轴图，对照两者随时间的变化。通道 0 和 3 分别是位移记录与电压记录的时间通道。

```python
import matplotlib.pyplot as plt

from plotlib import AxesFormatter, AxisStyle, Dataloader, DataPlotter, Layer, make_axes_formatter

data = Dataloader(columns_per_sample=6).load_data("piezo.csv")
axes_fmt = make_axes_formatter(
    x=AxisStyle(scale="log", limits=(0.001, None), format="{x:.1e}"),
    y=AxisStyle(format="{y:.1e}", scaler=10),
)
plotter = DataPlotter(data, channel_x=2, channel_y=4, plotrange=299)
plotter.plot(formatters=AxesFormatter(axes=axes_fmt))
plotter.plot([Layer(0, 2), Layer(3, 4, side="right")], by="sample")
plt.show()
```

更多用法见 [实验脚本](scripts/)。直接运行脚本（如 `python scripts/eis_bode.py`）时弹窗选择数据文件；在代码中可调用 `main(path, show=False)` 指定文件并且不显示图窗。

## 项目结构

| 路径 | 内容 |
| --- | --- |
| `src/plotlib/` | 数据读取、选择与变换、分组、绘图计划及公开接口 |
| `src/plotlib/backends/` | Matplotlib 和 Plotly 渲染及样式应用 |
| `src/plotlib_gui/` | 桌面程序（开发中）：安装 `gui` 依赖后用 `plotlib-gui` 启动 |
| `scripts/` | 阻抗谱、压电和拉伸实验的示例脚本 |
| `tools/` | 使用 Qt 的数据预处理工具 |
| `learning/` | GUI 和测试相关的学习示例 |
| `docs/` | 开发文档：计划、记录、组件清单、词汇表、第三方复核和 API 文档源文件。 [文档地图](docs/README.md) |
| `CLAUDE.md` | 项目分工、测试与文档维护约定 |
| `tests/` | 自动化测试。 [测试说明](tests/README.md) |

## API 文档

在线文档包含快速开始、数据与绘图指南、API 参考、桌面程序和内部结构。参考页从源码的 numpydoc 文档字符串生成。 [在线文档](https://sjrbcxk.github.io/PlotLib/)

```bash
python -m pip install -e ".[docs,interactive]"
sphinx-build -W --keep-going -b html docs/api docs/api/_build/html
```

在仓库根目录运行上述命令，再打开 `docs/api/_build/html/index.html`。索引更新、示例验证和发布步骤见 [API 文档维护说明](docs/api/README.md)。

## 许可证

[MIT](LICENSE)。
