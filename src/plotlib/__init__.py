"""多样品实验数据处理和批量绘图。

脚本可以从此处导入公开接口。文件导入和计算产生的 `DataSet` 都可直接传给 `DataPlotter`。

PlotLib 按样品和通道组织数据，并通过共同的绘图接口生成 Matplotlib 静态图或 Plotly 交互图。
主要接口包括：

- `Dataloader`：读取按样品排列的数据文件，得到 `DataSet`；
- `DataSet`：按「样品 × 通道」组织的数据容器；
- `DataProcessLayer`：按样品、列名、单位选列；
- `DataTransformer`：逐样品计算（自定义函数、范数、每列汇总成一个值）；
- `Group`：样品分组，用于分组绘图和逐分组计算（含组内汇总）；
- `GroupBuilder`：批量编排分组配置，按样品名自然排序，按组数或每组数量切分，生成组名、线型和脚本代码；
- `DataPlotter`：通过 `plot` 绘制折线和散点。用 `Layer` 指定各图层的通道、画法和 Y 轴，
  用 `ScatterMap` 将通道值映射到散点颜色或大小。`plot_bars` 支持并排或堆叠的柱状图及误差棒。
- `LineStyle`、`ScatterStyle`、`BarStyle`、`ColorbarStyle`、`AxisStyle`、`FrameStyle`、`LegendStyle`、`TickStyle`：
  折线、散点、柱状图、颜色条、坐标轴、边框、图例、刻度的样式；
- `make_axes_formatter`、`make_lines_formatter`、`make_scatter_formatter`、`make_bar_formatter`、`make_legend_formatter`：
  单根轴、折线、散点、柱状图、图例的格式化回调；
- `available_fonts`：列出 Matplotlib 能用的字体（可只列含中文字形的），供 ``font_family`` 选用。
- `set_language`：库的报错和提示用英文（默认）还是简体中文；
- `PlotlibError`：库报错的基类，带键 ``key`` 和参数 ``values``，程序按键区分情形，不依赖文字。

Examples
--------
>>> from plotlib import Dataloader, DataPlotter, AxesFormatter, AxisStyle, make_axes_formatter
>>> data = Dataloader(columns_per_sample=4).load_data('eis.csv')
>>> fmt = make_axes_formatter(x=AxisStyle(scale='log'))
>>> DataPlotter(data, channel_x=0, channel_y=1).plot(formatters=AxesFormatter(axes=fmt))
"""
from .dataset import DataSet
from .dataloader import Dataloader, NoFileSelected
from .processor import DataProcessLayer, DataTransformer
from .plotter import DataPlotter
from .formatters import (
    combine_formatters,
    make_axes_formatter,
    make_bar_formatter,
    make_legend_formatter,
    make_lines_formatter,
    make_scatter_formatter,
)
from .errors import PlotlibError
from .fonts import available_fonts
from .group import Group, GroupBuilder
from .i18n import set_language
from .plan import color_positions
from .plot_spec import (AxesFormatter, AxisStyle, BarStyle, ColorbarStyle, FrameStyle, Layer, LegendStyle, LineStyle,
                        ScatterMap, ScatterStyle, TickStyle)

__all__ = [
    'DataSet',
    'Dataloader',
    'NoFileSelected',
    'DataProcessLayer',
    'DataTransformer',
    'DataPlotter',
    'make_axes_formatter',
    'make_lines_formatter',
    'make_scatter_formatter',
    'make_bar_formatter',
    'make_legend_formatter',
    'combine_formatters',
    'Group',
    'GroupBuilder',
    # 绘图的图层与按轴回调
    'Layer',
    'ScatterMap',
    'AxesFormatter',
    # 公共样式对象
    'AxisStyle',
    'FrameStyle',
    'LegendStyle',
    'LineStyle',
    'ScatterStyle',
    'BarStyle',
    'ColorbarStyle',
    'TickStyle',
    # 字体清单
    'available_fonts',
    # 报错的语言与异常基类
    'set_language',
    'PlotlibError',
]

