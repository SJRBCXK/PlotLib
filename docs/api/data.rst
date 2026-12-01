处理样品与通道
==============

:class:`~plotlib.DataSet` 以二维矩阵存放数值，列元数据记录样品名、单位、样品号和通道号。
一列在矩阵中的位置随拼接、选列和排序而变化。拿到样品号和通道号时，可使用
``data.column_positions[(sample, channel)]`` 查找列位置。

表格格式
--------

:class:`~plotlib.Dataloader` 读取 CSV、Excel（``.xlsx`` 和 ``.xls``）及空白分隔的
``.txt``、``.dat``。表格按样品横向排列，各样品占相同列数。每个样品块的首列是标识列，
其余列是数值通道。首行给出样品名和通道单位，从第二行起读取数值。空缺数据读成 ``NaN``。
下面的例子使用 :doc:`quickstart` 中载入的 ``data``。

选择列与样品
------------

:meth:`~plotlib.DataProcessLayer.select` 把选列结果存入 ``Selected_data``，
可接着调用 :meth:`~plotlib.DataProcessLayer.by` 筛选当前结果。以下从样品 0 和 1 中只保留单位为 ``V`` 的通道。

.. testsetup:: data

   from plotlib import Dataloader
   data = Dataloader(4).load_data(sample_csv)

.. testcode:: data

   from plotlib import DataProcessLayer

   selected = DataProcessLayer(data).select("samples", [0, 1]).by("V").Selected_data
   print(selected.data.shape)

.. testoutput:: data

   (2, 2)

计算与汇总
----------

``for sample in data`` 逐样品生成子数据集。对单个样品使用
:meth:`~plotlib.DataTransformer.apply` 运行自定义函数，使用
:meth:`~plotlib.DataTransformer.Norm` 逐行计算范数，或使用
:meth:`~plotlib.DataTransformer.Reduce` 将每列汇总为一个值。
下例求选中通道在两个样品中的均值。

.. testcode:: data

   from plotlib import DataTransformer

   averages = [float(DataTransformer(sample).Reduce("mean").data[0, 0]) for sample in selected]
   print(averages)

.. testoutput:: data

   [1.5, 5.5]

:class:`~plotlib.Group` 为样品编号赋予组名，以供绘图或计算。
:meth:`~plotlib.Group.apply` 把一组的样品传给同一个计算函数，生成新的结果样品。
:meth:`~plotlib.Group.reduce` 先汇总每个样品，再按组汇总。绘图的分组用法见 :doc:`plotting`。
