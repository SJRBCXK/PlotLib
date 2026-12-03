绘图、样式和导出
================

:class:`~plotlib.DataPlotter` 接收 :class:`~plotlib.DataSet`。折线和散点用
:meth:`~plotlib.DataPlotter.plot`，柱状图用 :meth:`~plotlib.DataPlotter.plot_bars`。
两种方法均返回绘图器。每次绘图后可从 ``plotter.figures`` 读取该次结果。

折线与散点图层
--------------

通过 :class:`~plotlib.Layer` 设置 X/Y 通道和画法。每样品一张图时可以传入多个图层，
列表顺序决定绘制顺序。设置 ``side="right"`` 可使用右 Y 轴，至少保留一个左侧图层。
散点可给 ``mapping`` 传入
:class:`~plotlib.ScatterMap`，将另一通道映射到颜色或大小。同次绘图中的颜色映射共享取值范围。

下面继续使用 :doc:`quickstart` 中的 ``data``。通道 0 是时间，通道 1 是电压，
通道 2 的单位为 mV。

.. testsetup:: plots

   from plotlib import Dataloader
   data = Dataloader(4).load_data(sample_csv)

.. testcode:: plots

   from plotlib import DataPlotter, Layer

   layers = [Layer(0, 1), Layer(0, 2, kind="scatter", side="right")]
   result = DataPlotter(data).plot(layers, by="sample")
   print(list(result.figures[0].axes))

.. testoutput:: plots

   ['left', 'right']

分组与柱状图
------------

把 :class:`~plotlib.Group` 传给绘图器后，``by="group"`` 按组分图，
搭配 ``merge_groups=True`` 可把各组汇到一张图。``by="sample"`` 每样品一张，
``by="all"`` 则在同一图上绘制所有样品。
按组绘图时，分组顺序沿用配置中字典键的次序，组内样品沿用各组 ``num`` 的次序。

柱状图的类别和系列中，一维是通道，另一维是样品或分组。下例用通道 1 的列均值作为柱高。
使用 ``errors="std"`` 时，按样品绘图使用列内数据计算样本标准差，按组绘图使用组内各样品的汇总值。

.. testcode:: plots

   bars = DataPlotter(data).plot_bars(channels=[1], reduce="mean", errors="std")
   axis = bars.figures["main"].axes["left"]
   print([float(bar.get_height()) for bar in axis.patches])

.. testoutput:: plots

   [1.5, 5.5]

样式与回调
----------

样式按库默认、版式、绘图器全局样式、分组样式、格式化器的顺序叠加，每层只覆盖给定字段。
用 :class:`~plotlib.AxesFormatter` 将坐标轴、折线、散点、柱状图或图例回调组合到相应轴。
使用 Plotly 时，库的格式化器工厂也要传入 ``backend="plotly"``。

.. code-block:: python

   from plotlib import AxesFormatter, AxisStyle, make_axes_formatter

   axes = make_axes_formatter(y=AxisStyle(limits=(0, None)))
   DataPlotter(data).plot(formatters=AxesFormatter(axes=axes))

交互滑块与 HTML
---------------

使用 ``backend="plotly"`` 生成交互图。单页图用 :meth:`~plotlib.DataPlotter.add_slider`，
按样品或分组分出的多页图用 :meth:`~plotlib.DataPlotter.add_page_slider`。
两种滑块都返回原生 Figure。``single`` 显示当前档，``cumulative`` 从第一档累积到当前档。
多页图共享坐标轴，整图回调作用于共享的 Figure。

.. testcode:: plots

   from plotlib.html_export import build_fit_html

   interactive = DataPlotter(data, backend="plotly").plot().add_slider(mode="single")
   print(len(interactive.layout.sliders[0].steps))
   html = build_fit_html(interactive, title="样品曲线")
   print("<title>样品曲线</title>" in html)

.. testoutput:: plots

   2
   True

下面把两个样品分别作为一页。累积模式在第一档显示样品 0，在第二档同时显示两个样品。

.. testcode:: plots

   pages = DataPlotter(data, backend="plotly").plot(by="sample").add_page_slider(mode="cumulative")
   steps = pages.layout.sliders[0].steps
   print([list(step.args[0]["visible"]) for step in steps])

.. testoutput:: plots

   [[True, False], [True, True]]

使用 :func:`~plotlib.html_export.write_fit_html` 将 Figure 保存为可离线打开的网页。
默认内嵌 Plotly.js，页面会按图形的固定宽高同比缩放，可附加 HTML 侧栏。
省略 ``title`` 时，网页标题随 :ref:`库语言 <library-language>` 选择。也可以像示例一样指定标题。

.. code-block:: python

   from plotlib.html_export import write_fit_html

   write_fit_html(interactive, "curves.html", title="样品曲线")
