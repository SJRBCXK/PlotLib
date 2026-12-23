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

字体与数学表达式
~~~~~~~~~~~~~~~~

``DataPlotter(font_family=...)`` 接受单个字体族名或按优先级排列的字体族序列。
默认使用 Arial，并在本机安装常见中文字体时追加中文回退字体。
:func:`~plotlib.available_fonts` 可查询已安装的字体族，并按是否含中文字形筛选。

Matplotlib 的普通文字使用逐字形回退。对于含 MathText 表达式的标题、图例、固定刻度标签和绘图回调中的文字，
绘图器根据表达式之外的字符覆盖程度选择当前字体列表中的首选字体。
例如 ``应变 $\\epsilon$ (%)`` 中的中文及百分号会使用同一首选字体，数学表达式仍按数学排版规则显示。
绘图结束后通过原生 Matplotlib 对象添加文字时，可直接指定所需字体族。

.. code-block:: python

   from plotlib import DataPlotter, available_fonts, Layer

   chinese_fonts = available_fonts(chinese=True)
   families = ('DejaVu Sans', *chinese_fonts[:1])
   result = DataPlotter(data, font_family=families).plot(Layer(0, 1))
   result.close()

这里优先使用 Matplotlib 随附的 DejaVu Sans，并追加当前环境中的一个中文字体（如果已安装）。
指定字体只能覆盖其实际包含的字形。

折线标记
~~~~~~~~

用 :class:`~plotlib.LineStyle` 的 ``marker`` 选择标记形状，``marker_size`` 以磅为单位。
``marker=None`` 沿用下层设置，``marker="none"`` 显式关闭折线标记。
``marker_color`` 仅设置标记的颜色，绘图器仍按样品配色和分组样式设置线色。
合并后的样式没有独立标记颜色时，标记跟随线色。

下面的示例使用同一份设置绘制两个后端，得到红色叉号。再用 Plotly 的折线回调关闭标记。

.. testcode:: plots

   from matplotlib.colors import to_hex
   from plotlib import AxesFormatter, LineStyle, make_lines_formatter
   from plotlib.style import NO_MARKER

   lines = LineStyle(marker="x", marker_size=5, marker_color="#cc3300")
   layers = [Layer(0, 1)]
   mpl = DataPlotter(data, lines=lines).plot(layers, by="sample")
   artist = mpl[0].artist(0)
   print(artist.get_marker(), to_hex(artist.get_markeredgecolor()))

   plotter = DataPlotter(data, lines=lines, backend="plotly")
   plotly = plotter.plot(layers, by="sample")
   trace = plotly[0].artist(0)
   print(trace.mode, trace.marker.symbol, trace.marker.color)
   hide_markers = make_lines_formatter(LineStyle(marker=NO_MARKER), backend="plotly")
   hide_markers([trace])
   print(trace.mode)

.. testoutput:: plots

   x #cc3300
   lines+markers x #cc3300
   lines

:class:`~plotlib.Group` 的组配置也接受 ``marker="none"``。用该组画折线时隐藏标记，
用同一组画散点时使用默认标记。显式的 :class:`~plotlib.ScatterStyle` 只接受可见标记形状。

自定义虚线
~~~~~~~~~~

``linestyle`` 可以是虚线长度与间隙交替排列的序列。至少填写一对，每项为正的有限数，单位是线宽的倍数。
例如 ``(4, 2, 1, 2)`` 表示先画 4 倍线宽、留 2 倍间隙，再画 1 倍线宽、留 2 倍间隙，然后重复。
这个写法也可用于 :class:`~plotlib.Group` 的组配置。Matplotlib 按线宽缩放线型，Plotly 在转换时得到像素长度。

.. testcode:: plots

   from plotlib import LineStyle
   from plotlib.style import translate_line_style

   dashed = LineStyle(width=2, linestyle=(4, 2, 1, 2))
   print(translate_line_style(dashed, "matplotlib")["linestyle"])
   print(translate_line_style(dashed, "plotly", dpi=72)["line_dash"])

.. testoutput:: plots

   (0, (4, 2, 1, 2))
   8px,4px,2px,4px

单图编辑
--------

用 :class:`~plotlib.figure_editor.FigureEditor` 选择一张图，将整图、成员、曲线或柱状图系列的改动
打包为一次 :class:`~plotlib.figure_editor.FigurePatch`。省略的字段保留当前值，传入 ``None``
恢复该字段组的继承值。轴标题和图例文字支持传入 ``''`` 来隐藏。以下示例在第一张图中更新 Y 轴标题，
并让样品 0 只绘制前一行。

.. testcode:: plots

   from plotlib.figure_editor import FigureChanges, FigureEditor, FigurePatch, MemberChanges

   figures = DataPlotter(data).plot(by="sample")
   editor = FigureEditor.from_figures(figures, 0)
   editor.apply(FigurePatch(
       figure=FigureChanges(y_title="电压"),
       members=(MemberChanges(sample=0, rows=1),),
   ))
   updated = figures.replaced(0, editor.draw().drawn)
   print(len(updated[0].artist(0).get_xdata()), len(updated[1].artist(1).get_xdata()))
   print(editor.state().figure["y_title"].edited)
   editor.undo()
   restored = updated.replaced(0, editor.draw().drawn)
   print(len(restored[0].artist(0).get_xdata()))

.. testoutput:: plots

   1 2
   True
   2

``state()`` 提供当前有效值和继承状态。``undo()`` 撤销最近一次提交，``restore()`` 清空这张图的修改队列。
这两个操作更新队列，随后可用 ``draw()`` 重画。``replaced()`` 返回同类型的新容器，保留原图键顺序，
并复用其余图。Matplotlib 的多个容器可能引用同一张图，关闭结果前应先完成对共享图的使用。

如果重新绘制了批次，可将 ``editor.patches`` 传入 ``from_figures(..., patches=...)`` 重放。
按 ``editor.ref`` 的分图方式和图键匹配新旧目标，避免将一类 ``'main'`` 图的改动应用到另一类。
需要跨批次定位图层时，为 ``Layer(id=...)`` 指定稳定标识。省略时由库按位置分配标识，调整图层顺序可能改变其对应关系。
渲染前可用 ``preview().skipped`` 查看目标消失或已不适用的旧改动。新修改由 ``check()`` 或 ``apply()`` 校验，
校验失败时队列保留原状。``state()`` 的轴样式值反映单图覆盖，批次的轴回调设置由调用方保存。

保存单图与整组
--------------

:meth:`~plotlib.plot_spec.DrawnFigure.save` 按文件扩展名保存当前绘图结果。
Matplotlib 支持 PNG、SVG、PDF 等图片格式，可指定 ``dpi`` 和 ``transparent``。
省略分辨率时使用绘图器的设置，图片像素尺寸由图尺寸和分辨率决定。Plotly 保存为离线 HTML，
无需设置图片分辨率或透明背景。

:meth:`~plotlib.plot_spec.Figures.save` 把本次绘图结果分别写入同一目录，自动创建目录，
按样品名、组名或图键确定文件名，并处理非法字符与重名。省略格式时，Matplotlib 默认 PNG，Plotly 默认 HTML。
方法返回与图键顺序一致的文件路径列表，同名文件会覆盖。

.. testcode:: plots

   from pathlib import Path
   from tempfile import TemporaryDirectory

   static_figures = DataPlotter(data).plot(by="sample")
   with TemporaryDirectory() as directory:
       folder = Path(directory)
       path = static_figures[0].save(folder / "reference.png", dpi=150)
       paths = static_figures.save(folder / "samples", format="svg")
       print(path.is_file(), len(paths), all(p.suffix == ".svg" for p in paths))

.. testoutput:: plots

   True 2 True

保存自定义 Matplotlib 选项时，可以通过 ``drawn.fig.savefig()`` 调用原生接口。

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

独立 Plotly 图使用 ``DrawnFigure.save()`` 写出网页；翻页结果使用
:meth:`~plotlib.backends.plotly_backend.PlotlyPages.save`，可按图键指定初始页 ``initial_page``。
网页内嵌 Plotly.js，离线可用，随窗口等比缩放。

.. testcode:: plots

   with TemporaryDirectory() as directory:
       folder = Path(directory)
       path = figures[0].save(folder / "reference.html")
       combined = pages.save(folder / "pages.html", initial_page=1)
       print(path.is_file(), combined.is_file())

.. testoutput:: plots

   True True

已有原生 Figure（例如曲线滑块），或希望自定义网页标题、HTML 侧栏时，可使用
:func:`~plotlib.html_export.write_fit_html`。省略 ``title`` 时，网页标题随 :ref:`库语言 <library-language>` 选择。

.. code-block:: python

   from plotlib.html_export import write_fit_html

   write_fit_html(interactive, "curves.html", title="样品曲线")
   write_fit_html(pages, "pages.html", initial_page=1)

编辑一张 Plotly 图后，用 ``replaced()`` 替换目标页，再从新容器生成翻页结果。
独立翻页会保留改过的尺寸和标题，累积翻页要求共享整图设置。合成不兼容时会报告
``figures.page_mismatch``，报错值中的 ``pages`` 是与第一页不一致的图键，``fields`` 是不一致的设置字段。

.. testcode:: plots

   from plotlib import PlotlibError

   key = 1
   page_editor = FigureEditor.from_figures(figures, key)
   page_editor.apply(FigurePatch(figure=FigureChanges(figsize=(5, 3))))
   updated_pages = figures.replaced(key, page_editor.draw().drawn)
   print(updated_pages.add_page_slider(mode="single").keys)
   try:
       updated_pages.add_page_slider(mode="cumulative")
   except PlotlibError as error:
       print(error.key, error.values["pages"], "figsize" in error.values["fields"])

.. testoutput:: plots

   (0, 1)
   figures.page_mismatch [1] True
