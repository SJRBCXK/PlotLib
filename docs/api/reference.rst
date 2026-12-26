API 参考
========

绘图和数据处理的公开入口从 ``plotlib`` 导入，例如 ``from plotlib import DataSet, DataPlotter``。
原始文件收集接口从 ``plotlib_prep`` 导入。带子模块前缀的条目可按相应页面的完整路径导入。
初次使用时，可从 :doc:`quickstart` 运行示例，再来查参数与返回值。

.. currentmodule:: plotlib

.. _library-language:

语言与异常
----------

库默认用英文显示报错和提示。脚本可调用 :func:`set_language` 在英文（``en``）和简体中文（``zh-CN``）之间切换。
简体中文翻译缺少某个键时，使用英文。桌面程序启动时将界面语言同步给库。

使用 :class:`PlotlibError` 捕获库异常。用 ``error.key`` 判断具体出错情形，
用 ``error.values`` 读取相关参数，用 ``str(error)`` 按当前语言生成供人阅读的消息。

.. testcode:: library-errors

   from plotlib import Dataloader, PlotlibError

   try:
       Dataloader(columns_per_sample=0)
   except PlotlibError as error:
       print(error.key, error.values["value"])
       print(isinstance(error, ValueError))

.. testoutput:: library-errors

   dataloader.columns_per_sample 0
   True

需要捕获某一类错误时，现有的 ``except ValueError`` 等写法继续适用。
``plotlib.errors`` 中的 ``PlotlibValueError``、``PlotlibTypeError``、``PlotlibRuntimeError``、
``PlotlibIndexError``、``PlotlibKeyError``、``PlotlibAttributeError``、``PlotlibNotImplementedError`` 和 ``PlotlibImportError``
同时继承 :class:`PlotlibError` 和对应的 Python 内置异常。
:class:`NoFileSelected` 也继承 :class:`PlotlibError`，可单独捕获取消文件选择的情形。

.. autosummary::
   :toctree: generated
   :nosignatures:

   set_language
   PlotlibError
   PlotlibWarning

读取数据
--------

加载器识别 CSV、Excel 和空白分隔的文本表格。文件的列布局见 :doc:`data`。

.. autosummary::
   :toctree: generated
   :nosignatures:

   Dataloader
   NoFileSelected

数据容器
--------

``DataSet`` 可用于计算、分组与绘图；``OutputTable`` 用于编辑与导出异构列。两者均支持
``save()`` 和 ``save_error()``。保存布局与转换示例见 :doc:`data`。

.. autosummary::
   :toctree: generated
   :nosignatures:

   DataSet
   OutputTable
   dataset.Column
   dataset.ColumnList

选择
----

从 :func:`select` 得到 :class:`Selection`，保留源数据集及所选列的顺序。
按样品号、通道标题和列位置选择的示例见 :doc:`data`。

.. autosummary::
   :toctree: generated
   :nosignatures:

   select
   Selection

计算与归并
----------

用样品视图编写自己的计算，或通过登记名调用算子。两种用法都能把结果归并为新数据集。
逐列运算可直接使用下方的数组算子。若需要按样品取通道、生成列标题并归并结果，
使用 :func:`run_operation`。

.. autosummary::
   :toctree: generated
   :nosignatures:

   sample_views
   group_views
   compute.SampleView
   ResultColumns
   merge
   merge_groups
   norm
   compute.normalize
   compute.smooth
   compute.derivative
   compute.reduce_columns
   points
   Points
   point_offsets
   point_rows
   reduce_groups
   run_operation
   resampled_channels
   interior_gaps
   operations
   register_operation
   OperationSpec

.. currentmodule:: plotlib.operators

数组算子
--------

以下对象均可从 ``plotlib.operators`` 导入。数组接口不依赖桌面程序，也不修改数据集的分组方案。

.. autosummary::
   :toctree: generated
   :nosignatures:

   norm
   normalize
   smooth
   derivative
   zero
   scale
   integrate
   baseline
   uniform_grid
   UniformGrid
   butterworth
   onset
   onset_details
   OnsetDetails
   slice_x
   resample

寻峰与测量
----------

:func:`peaks` 返回实测点的横坐标，:func:`peak_table` 估算峰顶并测量各峰。
需要核查噪声、候选峰或基线时使用 :func:`peak_details`。完整示例见 :ref:`peak-workflow`。

.. autosummary::
   :toctree: generated
   :nosignatures:

   peaks
   peak_table
   peak_details
   PeakDetails
   shoulders

.. autodata:: PEAK_PARTS

   :func:`peak_table` 每个输入列对应的七个字段，按返回顺序排列。

峰形与拟合
----------

从 :func:`start_peaks` 估算初值，再用 :func:`fit_peaks` 联合拟合多个峰和背景。
:func:`peak_curve` 与 :func:`background_curve` 可分别重建各个分量。

.. autosummary::
   :toctree: generated
   :nosignatures:

   peak_shapes
   PeakShape
   PeakModel
   Background
   peak_curve
   background_curve
   peak_features
   start_peaks
   fit_peaks
   PeakFit

.. currentmodule:: plotlib

数据集编辑与表格互通
--------------------

编辑函数返回新的数据集，保留原列的来源索引。按行裁切、删行、筛选与排序、选择及拆分样品与通道、修改标题和样品名称可连续组合。
拼接函数支持追加样品或按样品号对齐通道。使用 :func:`edit_operations` 查看登记的处理操作及参数，
并通过 :func:`register_edit` 登记自定义操作。
使用 :func:`to_table` 和 :func:`from_table` 往返制表符文本，程序中的可编辑表格可使用 :class:`TableData`。
行区间、列来源和数值转换规则见 :doc:`data`。

.. autosummary::
   :toctree: generated
   :nosignatures:

   trim_rows
   delete_rows
   delete_channels
   pick_channels
   pick_samples
   insert_index
   set_units
   rename_samples
   mask_rows
   crop_rows
   sort_rows
   drop_empty_rows
   split_channels
   join_samples
   join_columns
   EditParameter
   EditSpec
   register_edit
   edit_operations
   TableData
   to_table_data
   from_table_data
   to_table
   from_table
   format_cell
   parse_cell

公式
----

:func:`run_formula` 支持单式、分行和逐通道套用，按请求顺序向每个样品追加结果列。
:func:`parse_formula` 可在计算前检查表达式、分行引用和输出变量。用 :func:`formula_functions`
查看支持的函数及其参数个数范围，用 :func:`formula_constants` 查看 ``const.名字`` 命名空间中的科学常数。示例见 :doc:`data`。

分行公式可按样品、分组或全部成员执行。用 :func:`combine_methods` 查看可用方法，
:func:`combine_formula` 展开计算步骤，:func:`combine` 直接计算。
公式函数 ``x_at_max(y, x)`` 和 ``x_at_min(y, x)`` 返回极值所在行的 X。

公式函数 ``index(y)`` 生成与 ``y`` 等长的行序号，按样品从 0 开始。将它作为 X，可对单列信号求导、积分、滤波或检测起始点。
例如 ``derivative(c0, index(c0))`` 或 ``onset(c0, index(c0))``。

.. autosummary::
   :toctree: generated
   :nosignatures:

   run_formula
   parse_formula
   Formula
   FormulaError
   formula_functions
   formula_constants
   combine
   combine_formula
   combine_methods
   CombineFormula
   CombineMethod
   CombineParameter
   FormulaFunction
   formula_catalog

分组
----

``Group`` 保存样品分组。``GroupBuilder`` 可按名称自然排序、切分样品与生成续编配置。见 :doc:`data`。

.. autosummary::
   :toctree: generated
   :nosignatures:

   Group
   GroupBuilder

绘图
----

``DataPlotter.plot`` 绘制折线和散点，``DataPlotter.plot_bars`` 绘制柱状图。
两者返回按图键访问的结果容器，Matplotlib 对应 :class:`~plotlib.backends.matplotlib_backend.MatplotlibFigures`，
Plotly 对应 :class:`~plotlib.backends.plotly_backend.PlotlyFigures`。每个 ``DrawnFigure`` 保存原生图形、
按侧别索引的坐标轴、图层对象引用及渲染参数。Plotly 的翻页结果由 :class:`~plotlib.backends.plotly_backend.PlotlyPages` 表示。
结果类型的导入路径见下表。使用方式和 1.0 写法的迁移示例见 :doc:`plotting`。

使用 ``DrawnFigure.save()`` 保存单图，``Figures.save()`` 将一批图分别保存到目录，
``PlotlyPages.save()`` 将翻页结果保存为一个网页。

.. autosummary::
   :toctree: generated
   :nosignatures:

   DataPlotter
   plot_spec.Figures
   backends.matplotlib_backend.MatplotlibFigures
   backends.plotly_backend.PlotlyFigures
   backends.plotly_backend.PlotlyPages
   plot_spec.DrawnFigure
   available_fonts

单图编辑
--------

从 ``plotlib.figure_editor`` 导入编辑器及其载荷类型。编辑器从已有绘图结果重建一张图，
按顺序应用每次提交的改动。用 :doc:`plotting` 中的单图编辑示例了解读取当前值、替换和撤销的用法。

.. autosummary::
   :toctree: generated
   :nosignatures:

   figure_editor.FigureEditor
   figure_editor.FigurePatch
   figure_editor.FigureChanges
   figure_editor.AppearanceChanges
   figure_editor.MemberChanges
   figure_editor.CurveChanges
   figure_editor.BarChanges
   figure_editor.EditPlan
   figure_editor.EditResult
   figure_editor.EditState
   figure_editor.FieldState
   figure_editor.CurveState
   figure_editor.BarState
   figure_editor.SkippedChange
   figure_editor.CurveOrigin
   figure_editor.BarOrigin

样式对象
--------

样式对象的空字段沿用下层。覆盖顺序依次为库默认、版式预设、绘图器全局、分组、
坐标轴格式化器。见 :doc:`plotting`。

折线用 ``marker="none"`` 显式隐藏标记。显示标记时可用 ``marker_color`` 单独设置颜色。
组配置中的 ``"none"`` 同时适用于折线与散点的分组投影，绘制散点时回到默认标记。

.. autosummary::
   :toctree: generated
   :nosignatures:

   LineStyle
   ScatterStyle
   BarStyle
   ColorbarStyle
   AxisStyle
   FrameStyle
   LegendStyle
   TickStyle

样式校验与翻译
~~~~~~~~~~~~~~

以下接口从 ``plotlib.style`` 导入。用 ``NO_MARKER`` 可表达与字符串 ``"none"`` 一致的折线样式。

.. autosummary::
   :toctree: generated
   :nosignatures:

   style.NO_MARKER
   style.check_marker
   style.check_line_style
   style.translate_line_style

图层与按轴回调
--------------

``DataPlotter.plot`` 的 *layers* 指定每个图层的通道、画法和 Y 轴。散点图层通过 ``ScatterMap`` 选择颜色或大小通道。
同一次绘图的各张图共享颜色范围，颜色条外观由 ``ColorbarStyle`` 配置。

``AxesFormatter`` 按轴配置坐标轴、折线、散点、柱状图和图例的回调。

.. autosummary::
   :toctree: generated
   :nosignatures:

   Layer
   ScatterMap
   AxesFormatter

格式化回调
----------

.. autosummary::
   :toctree: generated
   :nosignatures:

   make_axes_formatter
   make_lines_formatter
   make_scatter_formatter
   make_bar_formatter
   make_legend_formatter
   combine_formatters

导出 HTML
---------

从 ``plotlib.html_export`` 导入下列函数。``build_fit_html`` 和 ``write_fit_html`` 接收带固定像素尺寸的
原生 Plotly Figure，也接收 ``add_page_slider()`` 返回的 ``PlotlyPages``。``figure_size`` 读取单张原生图形的尺寸。
省略 ``title`` 或传入 ``None`` 时，网页标题随 :ref:`库语言 <library-language>` 选择
「Plotly figure」或「Plotly 图表」。显式传入的标题按原文显示。

.. autosummary::
   :toctree: generated
   :nosignatures:

   html_export.write_fit_html
   html_export.build_fit_html
   html_export.figure_size

原始文件收集
------------

从 ``plotlib_prep`` 导入下列接口。收集结果可用 ``plotlib.Dataloader`` 读取。
完整示例见 :ref:`collect-raw-files`。

.. currentmodule:: plotlib_prep

预处理包默认以简体中文报告输入错误。脚本可用 :func:`set_language` 切换语言；桌面程序在启动时统一设置。

.. autosummary::
   :toctree: generated
   :nosignatures:

   list_files
   read_raw
   collect
   write_table
   set_language
   CollectConfig
