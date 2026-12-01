API 参考
========

公开入口可以直接从 ``plotlib`` 导入，例如 ``from plotlib import DataSet, DataPlotter``。
表格中带模块前缀的名称是相关数据类型和导出函数，页面中列出完整的导入路径。
初次使用时，可从 :doc:`quickstart` 运行示例，再来查参数与返回值。

.. currentmodule:: plotlib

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

.. autosummary::
   :toctree: generated
   :nosignatures:

   DataSet
   dataset.Column
   dataset.ColumnList

选择与计算
----------

.. autosummary::
   :toctree: generated
   :nosignatures:

   DataProcessLayer
   DataTransformer

``DataTransformer`` 命名回调的返回值（一个 TypedDict，不列出继承自 dict 的方法）：

.. autoclass:: plotlib.processor.TransformMetadata
   :no-members:

分组
----

.. autosummary::
   :toctree: generated
   :nosignatures:

   Group

绘图
----

``DataPlotter.plot`` 绘制折线和散点，``DataPlotter.plot_bars`` 绘制柱状图。
每个 ``DrawnFigure`` 保存原生图形、按侧别索引的坐标轴和图层对象引用。

.. autosummary::
   :toctree: generated
   :nosignatures:

   DataPlotter
   plot_spec.DrawnFigure

样式对象
--------

样式对象的空字段沿用下层。覆盖顺序依次为库默认、版式预设、绘图器全局、分组、
坐标轴格式化器。见 :doc:`plotting`。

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

从 ``plotlib.html_export`` 导入下列函数。它们接收带固定像素尺寸的原生 Plotly Figure。

.. autosummary::
   :toctree: generated
   :nosignatures:

   html_export.write_fit_html
   html_export.build_fit_html
   html_export.figure_size
