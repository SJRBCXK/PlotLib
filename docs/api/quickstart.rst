快速开始
========

安装
----

需要 Python 3.14 或更新版本。在克隆后的仓库根目录运行以下命令。

.. code-block:: bash

   python -m pip install -e .

如需 Plotly 交互图和 HTML 导出，安装 ``.[interactive]``。要启动桌面程序，
安装 ``.[gui]``，详见 :doc:`desktop`。

读取两个样品
------------

下载 :download:`two-samples.csv <examples/two-samples.csv>`，从保存该文件的目录运行示例。
每个样品含一列标识和三个数据通道，所以 ``columns_per_sample=4``。
标识列只为首行提供样品名。读入后，样品号和数据通道号分别从零开始。

.. literalinclude:: examples/two-samples.csv
   :language: text

.. code-block:: python

   from plotlib import Dataloader

   data = Dataloader(columns_per_sample=4).load_data("two-samples.csv")

.. testsetup:: quickstart

   from plotlib import Dataloader
   data = Dataloader(columns_per_sample=4).load_data(sample_csv)

两个样品各有三个通道，结果包含两行、六列。使用
:attr:`~plotlib.DataSet.column_positions` 可以按样品号和通道号找到矩阵中的列。

.. testcode:: quickstart

   print(data.data.shape)
   print(data.column_positions[(1, 0)])

.. testoutput:: quickstart

   (2, 6)
   3

绘制并保存第一张图
------------------

把通道 0 作为 X，通道 1 作为 Y。默认将两个样品绘制到同一坐标轴。
在脚本中可调用 ``plt.show()`` 显示窗口，也可调用绘图结果的 ``save()`` 保存图片。

.. testcode:: quickstart

   from plotlib import DataPlotter

   figures = DataPlotter(data, channel_x=0, channel_y=1).plot()
   figure = figures["main"].fig
   print(len(figure.axes[0].lines))

.. testoutput:: quickstart

   2

.. code-block:: python

   figures["main"].save("curves.png", dpi=150)

需要将数据写回可重新读取的标准宽表时，调用 ``data.save("data.csv")``。

如需从每个样品的独立文件整理宽表，或在绘图前筛选、计算和编组，见 :doc:`data`。
要加图层、按分组出图或生成交互页面，见 :doc:`plotting`。
