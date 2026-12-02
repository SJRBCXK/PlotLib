API 参考
========

绘图和数据处理的公开入口从 ``plotlib`` 导入，例如 ``from plotlib import DataSet, DataPlotter``。
原始文件收集接口从 ``plotlib_prep`` 导入。带子模块前缀的条目可按相应页面的完整路径导入。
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

``Group`` 保存样品分组。``GroupBuilder`` 可按名称自然排序、切分样品与生成续编配置。见 :doc:`data`。

.. autosummary::
   :toctree: generated
   :nosignatures:

   Group
   GroupBuilder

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

原始文件收集
------------

从 ``plotlib_prep`` 导入下列接口。收集结果可用 ``plotlib.Dataloader`` 读取。
完整示例见 :ref:`collect-raw-files`。

.. currentmodule:: plotlib_prep

.. autosummary::
   :toctree: generated
   :nosignatures:

   list_files
   read_raw
   collect
   write_table
   CollectConfig
