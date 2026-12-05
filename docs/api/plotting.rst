绘图、样式和导出
================

:class:`~plotlib.DataPlotter` 接收 :class:`~plotlib.DataSet`。折线和散点用
:meth:`~plotlib.DataPlotter.plot`，柱状图用 :meth:`~plotlib.DataPlotter.plot_bars`。
两种方法都返回本次绘图的只读结果容器。按图键取出 :class:`~plotlib.plot_spec.DrawnFigure`，
再通过 ``.fig`` 访问原生图形。复用同一个绘图器时，每次调用返回各自的结果容器。

静态类型检查时，给 ``backend`` 传入 ``"matplotlib"`` 或 ``"plotly"`` 字面量，
可分别推断出 ``MatplotlibFigures`` 或 ``PlotlyFigures``。动态选择后端时，把变量标注为
``plotlib.style.Backend``，即 ``Literal["matplotlib", "plotly"]``。此时返回类型是两者的联合，
可用 ``isinstance`` 收窄。普通 ``str`` 变量需先校验并收窄为 ``Backend`` 才能通过类型检查。

从 1.0 升级时，请把 ``plotter.plot(...).figures[key]`` 改为 ``plotter.plot(...)[key]``。
原先分两步调用的代码可以用 ``figures = plotter.plot(...)`` 接住结果，再读取 ``figures[key]``。
``plot_bars()`` 同样迁移。Matplotlib 的结果可用 ``figures.close()`` 关闭其中的所有图窗。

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
   print(list(result[0].axes))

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
   axis = bars["main"].axes["left"]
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

使用 ``backend="plotly"`` 生成交互图。每个图键都对应一张独立图。
绘图结果只有一张图时，调用 ``PlotlyFigures.add_slider()`` 给它添加曲线滑块，返回原生 Figure。
``single`` 显示当前曲线，默认的 ``cumulative`` 从第一条累积到当前曲线。

.. testcode:: plots

   from plotlib.html_export import build_fit_html

   interactive = DataPlotter(data, backend="plotly").plot().add_slider(mode="single")
   print(len(interactive.layout.sliders[0].steps))
   html = build_fit_html(interactive, title="样品曲线")
   print("<title>样品曲线</title>" in html)

.. testoutput:: plots

   2
   True

结果有两张或更多张图时，调用 ``PlotlyFigures.add_page_slider()`` 得到 ``PlotlyPages``。
默认的 ``single`` 在网页中一次显示一张独立图，每页保留自己的坐标轴、单位和尺寸，``pages.fig`` 为 ``None``。
``cumulative`` 将各页重画到一张共享坐标轴的图 ``pages.fig``。第一档只显示第一页，之后每档在前一档上叠加一页。
各页的轴、单位和外观等整图设置必须兼容。``slider_formatter`` 用于曲线滑块和累积翻页。
直接对空的 ``PlotlyFigures`` 调用 ``add_page_slider()`` 会抛出 ``PlotlibRuntimeError``，
错误键为 ``figures.page_slider_empty``。

.. testcode:: plots

   figures = DataPlotter(data, backend="plotly").plot(by="sample")
   pages = figures.add_page_slider()
   print(pages.keys, pages.fig is None)
   html = build_fit_html(pages, initial_page=1)
   print('id="pager-range"' in html)

   stacked = figures.add_page_slider(mode="cumulative")
   steps = stacked.fig.layout.sliders[0].steps
   print([list(step.args[0]["visible"]) for step in steps])

.. testoutput:: plots

   (0, 1) True
   True
   [[True, False], [True, True]]

使用 :func:`~plotlib.html_export.write_fit_html` 将原生 Figure 或 ``PlotlyPages`` 保存为可离线打开的网页。
默认内嵌 Plotly.js，页面按图形的固定宽高等比缩放，可附加 HTML 侧栏。
导出翻页结果时，可用 ``initial_page`` 指定打开时显示的图键。省略 ``title`` 时，
网页标题随 :ref:`库语言 <library-language>` 选择。

.. code-block:: python

   from plotlib.html_export import write_fit_html

   write_fit_html(interactive, "curves.html", title="样品曲线")
   write_fit_html(pages, "pages.html", initial_page=1)
