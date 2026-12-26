"""多样品实验数据处理和批量绘图。

脚本可以从此处导入公开接口。文件导入和计算产生的 `DataSet` 都可直接传给 `DataPlotter`。

PlotLib 按样品和通道组织数据，并通过共同的绘图接口生成 Matplotlib 静态图或 Plotly 交互图。
主要接口包括：

- `Dataloader`：读取按样品排列的数据文件，得到 `DataSet`；
- `DataSet`：按「样品 × 通道」组织的数据容器，`DataSet.save` 写成 CSV 或 XLSX 文件；
- `OutputTable`：只用于输出的表，不要求同一通道的标题一致，可以用同一套处理函数任意拼装后写成文件；
- `select`：按样品、列名、单位或位置选列，得到不可修改的选区 `Selection`，可用 `Selection.by` 再筛、
  `Selection.to_dataset` 导出子数据集；
- `sample_views`、`group_views`：逐样品、按组遍历选区，脚本在循环里调用自己的回调；
  `merge`、`merge_groups` 把结果组成新的数据集（结果可以用 `ResultColumns` 带上单位和名字）；
  `points` 把点结果（如起始点）按样品和源通道读回源数据的行号、x、y（`Points`），
  `point_offsets` 取各样品第一个点的 x，当按 x 裁行（``'slice_x'``）的按样品偏移；
  `norm` 逐行求范数，`reduce_groups` 按组汇总（组内均值、标准误差等）；
- `run_operation`：按登记名对每个样品做计算（库内部走同一套循环和归并），`register_operation` 登记新的计算，
  `operations` 列出已登记的计算（`OperationSpec`），`resampled_channels` 列出会先插值到等距网格的输入列，
  `interior_gaps` 列出中间有缺测的输入列（`run_operation`、`run_formula` 算完会就此发 `PlotlibWarning`）；
- `run_formula`：按公式（如 ``'sqrt(c1**2 + c2**2)'``，``cN`` 是原通道号）对每个样品算出一列，
  `parse_formula` 只检查不计算（得到 `Formula`，写错时报 `FormulaError` 并指出位置），
  `formula_functions` 列出公式里能用的函数，`formula_catalog` 另给分类、参数名和示例，`formula_constants` 列出能写成 ``const.名字`` 的科学常数；
  公式的每行可以选每个样品、每组或全部一层，也可以用 ``s3.c1``、``g.s0.c1`` 取别的样品的值，
  或用 ``per_sample``、``previous`` 等函数遍历和按次序取；
- `combine`：用成套方法把几个样品放在一起算（汇总、两个相比、都与参考比、与前一个比），样品间、组内、组间通用，
  `combine_methods` 列出方法和参数，`combine_formula` 写出对应的分层公式；
- `Group`：样品分组，用于分组绘图和按组计算；
- `GroupBuilder`：批量编排分组配置，按样品名自然排序，按组数或每组数量切分，生成组名、线型和脚本代码；
- `DataPlotter`：通过 `plot` 绘制折线和散点。用 `Layer` 指定各图层的通道、画法和 Y 轴，
  用 `ScatterMap` 将通道值映射到散点颜色或大小。`plot_bars` 支持并排或堆叠的柱状图及误差棒。
- `LineStyle`、`ScatterStyle`、`BarStyle`、`ColorbarStyle`、`AxisStyle`、`FrameStyle`、`LegendStyle`、`TickStyle`：
  折线、散点、柱状图、颜色条、坐标轴、边框、图例、刻度的样式；
- `make_axes_formatter`、`make_lines_formatter`、`make_scatter_formatter`、`make_bar_formatter`、`make_legend_formatter`：
  单根轴、折线、散点、柱状图、图例的格式化回调；
- `available_fonts`：列出 Matplotlib 能用的字体（可只列含中文字形的），供 ``font_family`` 选用。
- `set_language`：库的报错和提示用英文（默认）还是简体中文；
- `PlotlibError`：库报错的基类，带键 ``key`` 和参数 ``values``，程序按键区分情形，不依赖文字；
  `PlotlibWarning`：库的提醒（计算照常完成），同样带 ``key`` 和 ``values``。

Examples
--------
>>> import numpy as np
>>> from plotlib import DataSet, run_operation, select
>>> data = DataSet().form_array(np.array([[0., 2.], [1., 4.]]), ['Run A'] * 2, ['t (s)', 'V'], 7, 2)
>>> output = run_operation(select(data, 'V'), 'normalize', units='V / max(|V|)')
>>> output.data.tolist()
[[0.0, 2.0, 0.5], [1.0, 4.0, 1.0]]
"""
from .dataset import DataSet
from .dataloader import Dataloader, NoFileSelected
from .compute import (OperationSpec, Points, ResultColumns, group_views, interior_gaps, merge, merge_groups, norm,
                      operations, point_offsets, point_rows, points, reduce_groups, register_operation, resampled_channels,
                      run_operation, sample_views)
from .editdataset import (EditParameter, EditSpec, TableData, crop_rows, delete_channels, delete_rows,
                          drop_empty_rows, edit_operations, format_cell, from_table, from_table_data,
                          insert_index, join_columns,
                          join_samples, mask_rows, parse_cell, pick_channels, pick_samples, register_edit,
                          rename_samples, set_units, sort_rows, split_channels, to_table, to_table_data, trim_rows)
from .output_table import OutputTable
from .combine import CombineFormula, CombineMethod, CombineParameter, combine, combine_formula, combine_methods
from .formula import (Formula, FormulaError, FormulaFunction, formula_catalog, formula_constants, formula_functions,
                      parse_formula, run_formula)
from .selection import Selection, select
from .plotter import DataPlotter
from .formatters import (
    combine_formatters,
    make_axes_formatter,
    make_bar_formatter,
    make_legend_formatter,
    make_lines_formatter,
    make_scatter_formatter,
)
from .errors import PlotlibError, PlotlibWarning
from .fonts import available_fonts
from .group import Group, GroupBuilder
from .i18n import set_language
from .plan import color_positions
from .plot_spec import (AxesFormatter, AxisStyle, BarStyle, ColorbarStyle, FrameStyle, Layer, LegendStyle, LineStyle,
                        ScatterMap, ScatterStyle, TickStyle)

__all__ = [
    'DataSet',
    'OutputTable',
    'Dataloader',
    'NoFileSelected',
    'select',
    'Selection',
    'sample_views',
    'group_views',
    'merge',
    'merge_groups',
    'ResultColumns',
    'points',
    'Points',
    'point_offsets',
    'point_rows',
    'norm',
    'reduce_groups',
    'run_operation',
    'resampled_channels',
    'interior_gaps',
    'register_operation',
    'operations',
    'OperationSpec',
    # 数据集处理（纯编辑）
    'trim_rows',
    'delete_rows',
    'delete_channels',
    'pick_channels',
    'pick_samples',
    'insert_index',
    'set_units',
    'rename_samples',
    'mask_rows',
    'crop_rows',
    'sort_rows',
    'drop_empty_rows',
    'split_channels',
    'join_samples',
    'join_columns',
    'register_edit',
    'edit_operations',
    'EditSpec',
    'EditParameter',
    'to_table',
    'from_table',
    'to_table_data',
    'from_table_data',
    'TableData',
    'format_cell',
    'parse_cell',
    'run_formula',
    'parse_formula',
    'Formula',
    'FormulaError',
    'formula_constants',
    'FormulaFunction',
    'formula_catalog',
    'formula_functions',
    # 几个样品放在一起算
    'combine',
    'combine_formula',
    'combine_methods',
    'CombineFormula',
    'CombineMethod',
    'CombineParameter',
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
    # 报错的语言、异常基类与警告
    'set_language',
    'PlotlibError',
    'PlotlibWarning',
]

