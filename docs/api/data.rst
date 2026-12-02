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

.. _collect-raw-files:

收集原始文件
------------

当各样品分别存于不同文件时，可用 ``plotlib_prep`` 按指定列拼接出上述表格。
原始文件可用 CSV、TXT、XLSX 或 XLS 格式。
每个输入文件生成一个样品块，文件名用作样品名，通道标签用作单位。
:func:`~plotlib_prep.list_files` 用不区分大小写的文件名通配符筛选文件，如 ``"Run*.csv"``，
再按文件名排序。将输出路径加入 ``exclude``，
可在把产物写回输入目录时避免下一次扫描重复收集它。源文件列号从 1 开始。

:func:`~plotlib_prep.read_raw` 支持带 BOM 的 UTF-8 文本。跳过开头的行后，按首个非空行识别
分隔符，优先判断制表符、分号和逗号，再按连续空白分隔，也可读取单列数字。
没有数据行时，读单个文件返回空列表，批量收集则会在错误消息中列出无数据的文件名。

下面用两个临时 CSV 收集时间与电压。生成表格的每个样品块有一列标识和两个通道，
因此用 ``Dataloader(3)`` 读取。

.. testcode:: collect

   from pathlib import Path
   from tempfile import TemporaryDirectory
   from plotlib import Dataloader
   from plotlib_prep import CollectConfig, collect, list_files, write_table

   with TemporaryDirectory() as directory:
       folder = Path(directory)
       (folder / "Run1.csv").write_text("Time,Voltage\n0,0.2\n1,0.5\n", encoding="utf-8")
       (folder / "Run2.csv").write_text("Time,Voltage\n0,0.3\n1,0.7\n", encoding="utf-8")
       output = folder / "data_Set.csv"
       config = CollectConfig(channels=[("时间 (s)", 1), ("电压 (V)", 2)], skip_lines=1)
       files = list_files(folder, config.file_type, exclude=[output])
       table = collect(files, config.channels, skip_lines=config.skip_lines)
       write_table(table, output)
       data = Dataloader(len(config.channels) + 1).load_data(output)
       print(data.data.tolist())

.. testoutput:: collect

   [[0.0, 0.2, 0.0, 0.3], [1.0, 0.5, 1.0, 0.7]]

:class:`~plotlib_prep.CollectConfig` 可将文件名通配符、跳行数及通道设置保存为 JSON。
源列号必须是从 1 开始的整数，跳行数必须是非负整数。旧配置省略 ``skip_lines`` 时按 0 处理。

选择列与样品
------------

以下选列、计算和编组的示例使用 :doc:`quickstart` 中载入的 ``data``。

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

批量编组
--------

:class:`~plotlib.GroupBuilder` 可以按样品名排序，再沿给定顺序切分。自然排序按数值比较名称里的
数字，因此 ``S2`` 排在 ``S10`` 前。比较时忽略文字大小写和末尾一层已识别的数据文件扩展名。
比较结果相同的样品保留输入顺序，返回值仍为原数据集的样品编号。
``groups`` 指定组数，余数从前往后分配。``size`` 指定每组样品数，最后一组保留剩余样品。
下面按名称将两个样品分成两组，成员仍用原数据集中的样品编号。

.. testcode:: data

   from plotlib import Group, GroupBuilder

   builder = GroupBuilder(data)
   order = builder.natural_order([1, 0])
   config = builder.split(order, groups=2, linestyles=False)
   groups = Group(data, config)
   print(groups.names)
   print(groups.sample_ids("1st"))

.. testoutput:: data

   ['1st', '2nd']
   [0]

``linestyles=False`` 省略配置中的线型，让各组沿用绘图默认值。需要把配置放进脚本时，
可用 :meth:`~plotlib.GroupBuilder.to_code` 生成 ``groups = {...}``。

向已有分组追加时，用 :meth:`~plotlib.GroupBuilder.next_start` 计算起点，再传给
:meth:`~plotlib.GroupBuilder.split` 的 ``start``。如果已有 ``1st``、``3rd`` 和自定义组名
「对照组」，新组从 ``4th`` 开始，首组的自动线型为 ``dot``。

.. testcode:: data

   existing = Group(data, {
       "1st": {"num": [0]},
       "3rd": {"num": [1]},
       "对照组": {"num": [0]},
   })
   start = GroupBuilder.next_start(existing.names)
   new_groups = builder.split(order, size=2, start=start)
   existing.add(new_groups)
   print(existing.names)
   print(new_groups["4th"])

.. testoutput:: data

   ['1st', '3rd', '对照组', '4th']
   {'num': [0, 1], 'linestyle': 'dot'}
