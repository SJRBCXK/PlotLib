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

保存数据与输出表
----------------

:meth:`~plotlib.DataSet.save` 根据路径扩展名写出 CSV 或 XLSX，返回实际文件路径。支持以下两种布局。

.. list-table::
   :header-rows: 1
   :widths: 20 45 35

   * - 布局
     - 文件内容
     - 用途
   * - ``standard``
     - 各样品占相同列数，首行记录样品名和通道标题，每样品另有一列标识。
     - 交给 ``Dataloader`` 重新读取。
   * - ``plain``
     - 前两行分别为每列的名字和标题，之后是数值。
     - 导入 Excel、Origin 等通用软件，或整理异构结果。

数据集默认使用标准宽表，输出表默认使用普通表。标准宽表按样品首次出现的顺序写出，再按通道顺序排列；
读回时 ``columns_per_sample`` 为通道数加 1，样品号、来源列索引重新编号，每个样品只保留其首列名称。
CSV 使用带 BOM 的 UTF-8，数值可精确读回。XLSX 保留 16 位有效数字，末尾全空的行无法读回。
缺测写为空单元格，无穷大写为 ``inf`` 或 ``-inf``，普通表可将复数写为文本。保存同名路径会覆盖原文件。

下面保存标准宽表并读回，再构造一个含不同标题的临时输出表。

.. testcode:: save-data

   from pathlib import Path
   from tempfile import TemporaryDirectory
   from plotlib import Dataloader, OutputTable

   data = Dataloader(4).load_data(sample_csv)
   with TemporaryDirectory() as directory:
       folder = Path(directory)
       path = data.save(folder / "standard.csv")
       restored = Dataloader(4).load_data(path)
       print(restored.names == data.names, (restored.data == data.data).all())

       # 只复制两个指定的物理列，原数据集仍完整。
       output = OutputTable.from_dataset(data, [1, 5])
       print(output.units, data.data.shape)
       error = output.dataset_error()
       if error is not None:
           print(error.key)
       print(output.save_error("plain", format="xlsx") is None)
       print(output.save(folder / "results.xlsx").name)

       # 两个样品的电压通道标题一致，可以显式转回数据集。
       voltage = OutputTable.from_dataset(data, [1, 4])
       print(voltage.dataset_error() is None, voltage.to_dataset().data.shape)

.. testoutput:: save-data

   True True
   ['V', 'mV'] (2, 6)
   dataset.unit_mismatch
   True
   results.xlsx
   True (2, 2)

:class:`~plotlib.OutputTable` 可使用相同的数据集编辑函数，并允许不同样品的同号通道具有不同标题。
``from_dataset(data, columns)`` 按零基物理列位置复制选区，省略 ``columns`` 时复制整表；
还可以用 ``from_table_data()`` 或 ``from_table()`` 读取表格。拼接操作只要有一份输入是输出表，结果即为输出表。
输出表先用 ``dataset_error()`` 检查严格转换资格，通过后可调用 ``to_dataset()`` 得到新的数据集，再进行计算、分组和绘图。

严格转换资格和文件布局资格需要分别检查。例如各样品通道数不相同的数据集依然可供计算，却未必能够写成标准宽表。
``save_error(layout, format=...)`` 检查指定布局和格式并返回具体异常或 ``None``，适合在保存前显示原因。
当工作表含有零列、标题冲突、空白样品名、标准宽表复数或超出 Excel 规格时，按返回的 ``key`` 与 ``values`` 处理。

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

:func:`~plotlib.select` 返回选区，:meth:`~plotlib.Selection.by` 在当前选区上继续筛选并返回新选区。
选区可直接传给计算接口，也可用 :meth:`~plotlib.Selection.to_dataset` 取出新的数据集。
按列位置筛选时，首次选择相对于源数据集，再筛选相对于当前选区。
下面从样品 0 和 1 中只保留列标题为 ``V`` 的通道。

.. testsetup:: data

   from plotlib import Dataloader
   data = Dataloader(4).load_data(sample_csv)

.. testcode:: data

   from plotlib import select

   selected = select(data, "samples", [0, 1]).by("V")
   print(selected.to_dataset().data.shape)

.. testoutput:: data

   (2, 2)

多个条件按书写顺序拼接，可以重复选择同一列。字符串优先匹配列名，未匹配时才按单位查找。
``select(data, [3, 1]).by(-1)`` 取的是这份选区的最后一列，即原表位置 1。
用 ``to_dataset()`` 导出时，每个样品的通道从 0 重新编号，``father_idx`` 留下各列在父表里的位置。
直接把选区传给计算接口时，计算仍使用父表中的通道号；如果原表的列已经重排，请重新建立选区。

计算与汇总
----------

:func:`~plotlib.run_operation` 按登记名对选区中的每个样品计算。
:func:`~plotlib.operations` 返回登记表，可查算子是否需要 X 通道、怎样归并结果。
下例先按各样品的最大绝对值归一化，再按样品读取新加的通道。

.. testcode:: data

   from plotlib import run_operation, sample_views

   normalized = run_operation(selected, "normalize", method="max", units="归一化电压")
   print([sample[3].round(3).tolist() for sample in sample_views(normalized)])

.. testoutput:: data

   [[1.0, 0.0], [1.0, 0.833]]

内置算子中，``norm`` 逐行合并通道；``normalize``、``smooth`` 和 ``derivative`` 逐列计算并保留行数；
``reduce`` 按列汇总，只保留结果。求导须用 ``x`` 指定原通道号，可从未选入的源列取 X。
X 的有效值须严格单调，可递增或递减，也可不等距。下例先看两列电压的差分，再看各样品的最大电压。

.. testcode:: data

   slopes = run_operation(selected, "derivative", x=0, units="dV/dt (V/s)")
   maxima = run_operation(selected, "reduce", how="max", units="最大电压 (V)")
   print([sample[3].tolist() for sample in sample_views(slopes)])
   print(maxima.data.tolist())

.. testoutput:: data

   [[-3.0, -3.0], [-1.0, -1.0]]
   [[3.0, 6.0]]

``zero`` 逐列减去首个有效值、最小值、最大值或平均值。``scale`` 对每个值先乘倍率再加偏移量。
``integrate`` 沿样品行序做梯形法累积积分，``x`` 可以是原通道号或 ``'index'``。这三个算子都保留原行数。

.. testcode:: data

   zeroed = run_operation(selected, "zero", at="first")
   scaled = run_operation(selected, "scale", factor=2.0, offset=-1.0)
   integrated = run_operation(selected, "integrate", x=0)
   print([sample[3].tolist() for sample in sample_views(zeroed)])
   print([sample[3].tolist() for sample in sample_views(scaled)])
   print([sample[3].tolist() for sample in sample_views(integrated)])

.. testoutput:: data

   [[0.0, -3.0], [0.0, -1.0]]
   [[5.0, -1.0], [11.0, 9.0]]
   [[0.0, 1.5], [0.0, 5.5]]

``baseline`` 也需要 X 通道。每个输入通道依次追加扣除后的数据和估计的基线。
端点直线、迭代多项式、SNIP 和 arPLS 分别用 ``points``、``degree``、``half_window`` 和 ``lam`` 控制。
直接传数组时可以调用 :func:`plotlib.operators.baseline` 得到估计的基线。
数组算子的标准导入路径是 ``plotlib.operators``，从 ``plotlib.compute`` 导入这些函数的代码也可继续使用。

.. testcode:: data

   from numpy import allclose

   corrected = run_operation(selected, "baseline", x=0, algorithm="linear", points=1)
   reference = next(iter(sample_views(corrected)))
   print(allclose(reference[3], [0, 0]), allclose(reference[4], [3, 0]))

.. testoutput:: data

   True True

自定义计算可以遍历 :func:`~plotlib.sample_views`。样品视图的下标仍是源数据集中的通道号。
按样品号收集结果，再用 :func:`~plotlib.merge` 组成新的数据集。
``mode='append'`` 保留所选样品的全部原通道并追加等长结果；
``mode='extract'`` 只保留结果通道，适用于下例这样每个样品只得到一个值的情况。
用 ``units`` 明确指定结果列标题，或用 :class:`~plotlib.ResultColumns` 随结果提供列标题与图例名称。
各样品的结果列数须一致。提取的行数可以不同，短样品拼接时补 NaN。
追加模式按样品的有效行数对齐：只裁掉末尾在该样品全部原通道上均为 NaN 的行。
登记自定义算子后可用 :func:`~plotlib.run_operation` 按名称调用。调用时显式传入的标题优先，
其次使用算子返回的列标题，最后才套用登记模板。模板中的 ``{x}``、``{y}`` 只代入文本。
若算子为每列输入生成多个结果，可用 :func:`~plotlib.register_operation` 的 ``parts`` 给各部分命名，
同时为每部分指定一个标题模板。输出列数应等于输入通道数乘以部分数。第一个输入通道的各部分排在前面，然后是第二个通道的各部分。
这种顺序也是调用时用 ``units`` 覆盖结果标题的顺序。

.. testcode:: data

   from plotlib import merge

   averages = {sample.id: sample[1].mean() for sample in sample_views(selected)}
   result = merge(selected, averages, mode="extract", units="平均电压 (V)")
   print(result.data[0].tolist())

.. testoutput:: data

   [1.5, 5.5]

:class:`~plotlib.Group` 为样品编号赋予组名，以供绘图或计算。
自定义组内计算用 :func:`~plotlib.group_views` 取出各组成员，按组名收集结果，
再用 :func:`~plotlib.merge_groups` 归并，每组生成一个新样品。
:func:`~plotlib.reduce_groups` 则先在每个样品内按通道汇总，再在分组内汇总。
这样行数不同的样品仍各贡献一个值。下例按样品取最大电压，再计算组内均值和样品间标准误差。

.. testcode:: data

   from plotlib import Group, reduce_groups

   controls = Group(data, {"Control": {"num": [0, 1]}})
   mean, sem = reduce_groups(controls, ["mean", "sem"], within="max", channels=[1])
   print(mean.data.tolist(), sem.data.round(3).tolist())

.. testoutput:: data

   [[4.5]] [[1.5]]

自定义组结果可通过 ``merge_groups(..., x=0)`` 附上共同的 X 通道。组内 X 必须等长，
默认要求对应数值完全一致；有测量精度差异时可显式给 ``rtol``、``atol``。有效行内的 NaN 位置也须对应。
绘图的分组用法见 :doc:`plotting`。

用行序号作为 X
--------------

只记录一列信号时，需要 X 的登记算子可显式传入 ``x='index'``。每个样品独立按 ``0, 1, …, n - 1`` 编号，步长为 1。
求导、积分、基线扣除、滤波和起始点算子也支持直接在数组调用中传入 ``x='index'``。
公式中用 ``index(y)`` 生成等长的序号，例如 ``lowpass(y, index(y), 0.05)`` 或 ``onset(y, index(y))``。
按序号时，频率单位为周期/点，长度单位为点。连续有效点的奈奎斯特频率为 0.5；中间缺测时以有效点的平均间隔计算上限。
检测结果采用零基行序号坐标，有效点触发重采样时也可能落在相邻序号之间。有实际时间或位置通道时，可以选用其坐标进行数值计算。

.. testcode:: data

   import numpy as np
   from plotlib import DataSet, run_formula, run_operation

   signal_only = DataSet().form_array(np.array([[1.0], [4.0], [7.0]]), ['Signal'], ['V'], 0, repeat_times=1)
   indexed = run_operation(signal_only, 'derivative', x='index')
   expression = run_formula(signal_only, 'derivative(c0, index(c0))')
   print(indexed.data[:, -1].tolist(), indexed.units[-1])
   print(np.array_equal(indexed.data[:, -1], expression.data[:, -1]))

.. testoutput:: data

   [3.0, 3.0, 3.0] d(V)/d(index)
   True

滤波与起始点检测
----------------

登记的 ``filter`` 对选定通道做零相位巴特沃斯滤波，保留原通道并追加结果。
默认低通。低通和高通指定一个 ``cutoff``，带通以 ``(下限, 上限)`` 指定两个截止频率。
截止频率使用 X 单位的倒数，X 为秒时输入赫兹。设有效点的平均采样间隔为 Δx，各截止频率须小于 ``0.5 / Δx``。阶数 ``order`` 为 1～10，默认 4。
数组可以直接传给 :func:`~plotlib.operators.butterworth`，公式里可以写 ``lowpass(y, x, fc)``、
``highpass(y, x, fc)`` 或 ``bandpass(y, x, f1, f2)``，最后还可以加阶数。

滤波、起始点检测和基线扣除的 ``snip``、``arpls`` 使用等距网格。先选取 X、Y 均有限的行，
有效间隔与平均间隔的相对差超过 ``1e-6`` 时，临时线性插值到等距网格，保持有效点数和首末 X。
滤波和基线计算的结果再插回原 X。使用 :func:`~plotlib.operators.uniform_grid` 可检查网格，
返回的 :class:`~plotlib.operators.UniformGrid` 包含 ``x``、``y``、原始 ``rows`` 和插值标志 ``resampled``。
:func:`~plotlib.resampled_channels` 用与 :func:`~plotlib.run_operation` 相同的参数预查会插值的源列，返回 ``(样品号, 源通道号)``。

.. testcode:: data

   import numpy as np
   from plotlib import DataSet, resampled_channels, select
   from plotlib.operators import uniform_grid

   x = np.array([0., 0.5, 1.5, 2.])
   y = np.array([0., 1., 3., 4.])
   grid = uniform_grid(y, x)
   record = DataSet().form_array(np.column_stack([x, y]), ['Run'] * 2, ['Time (s)', 'Signal (V)'],
                                 0, repeat_times=2)
   signal_columns = select(record, 'Signal (V)')
   print(grid.resampled, grid.rows.tolist())
   print(resampled_channels(signal_columns, 'filter', x=0, cutoff=0.2))

.. testoutput:: data

   True [0, 1, 2, 3]
   ((0, 1),)

登记的 ``onset`` 为每个所选样品的每个计算通道输出三列，依次为原始行号、起点 X、起点 Y。行号从 0 开始，跳过的非有限行也计入。未检出时三列均为 NaN。
数组算子 :func:`~plotlib.operators.onset` 可同时处理多列，:func:`~plotlib.operators.onset_details` 可检查一列的信号、特征和判定点。
检测先选取 X 与信号值均有限的点，必要时插值到等距网格。报告的起始点取 X 最接近网格判定结果的真实数据行，诊断曲线仍可查看等距网格上的判定过程。
下例对低通结果做起始点检测，并用同一列单独生成诊断。

.. testcode:: data

   import numpy as np
   from plotlib import DataSet, run_formula, run_operation, sample_views, select
   from plotlib.operators import onset_details

   time = np.linspace(0, 2, 201)
   signal = 1 - np.exp(-8 * np.maximum(time - 0.55, 0))
   relaxation = DataSet().form_array(np.column_stack([time, signal]), ['Relaxation'] * 2,
                                     ['Time (s)', 'Signal (V)'], 0, repeat_times=2)
   signal_columns = select(relaxation, 'Signal (V)')
   filtered = run_operation(signal_columns, 'filter', x=0, cutoff=8, units='Filtered signal (V)')
   onsets = run_operation(select(filtered, 'Filtered signal (V)'), 'onset', x=0)
   diagnosis = onset_details(next(sample_views(filtered))[2], x=time)
   print(filtered.data.shape, onsets.data.shape)
   row, x0, y0 = onsets.data[0]
   print(bool(np.isclose(x0, diagnosis.onset) and np.isclose(y0, filtered.data[int(row), -1])))

.. testoutput:: data

   (201, 3) (1, 3)
   True

用 :func:`~plotlib.points` 将起始点结果按 ``(样品号, 源通道号)`` 取回。
它根据结果列的 ``father_idx`` 查找直接来源，并核对每个点对应源数据中的实际行。
每项 :class:`~plotlib.Points` 提供 ``rows``、``x`` 和 ``y`` 数组，未检出时数组为空。
``father_idx`` 是父数据集中的列位置，可通过父数据集的 ``channel_idx`` 换成源通道号。
单一来源可追溯时，``initial_idx`` 继续指向最初的列。没有单一来源的计算结果列（如普通公式输出）两个字段均为 ``-1``，
使用这两项做索引前应先检查该标记。
这里的起始点从滤波后数据计算，因此传入 ``filtered``。滤波追加的信号是源通道 2。

.. testcode:: data

   from plotlib import points

   point = points(onsets, filtered)[(0, 2)]
   print(point.rows.tolist() == [int(row)], np.allclose(point.x, [x0]), np.allclose(point.y, [y0]))

.. testoutput:: data

   True True True

.. list-table::
   :header-rows: 1
   :widths: 24 76

   * - 算法
     - 用法
   * - ``integral``
     - 默认的积分百分比法，适合平缓离开基线的弛豫曲线。根据采样率调 ``smooth``、``window`` 与 ``threshold``。
   * - ``threshold``
     - 适合有可辨安静段的信号。可给 ``direction``、噪声倍数 ``h`` 和数值、导数或能量特征。
   * - ``aic``
     - 适合起点前后方差明显不同的信号。先用积分法粗定，查看诊断 AIC 曲线上的谷底。
   * - ``wavelet``
     - 适合阶跃或明显折点。由小波各层的响应定位，可调 ``levels`` 与噪声倍数 ``h``。

要沿样品自己的起始点对齐时间轴，可以用分行公式。``onset(y, x)`` 用积分百分比法，
也可依次给平滑宽度、分窗宽度和判定阈值，长度用 X 的单位。下例根据滤波信号的起点对齐时间轴，只输出平移后的时间轴。

.. testcode:: data

   aligned = run_formula(filtered, [('t0', 'onset(c2, c0)'), ('t', 'c0 - t0')], outputs=['t'])
   print(np.isclose(aligned.data[0, -1], -diagnosis.onset))

.. testoutput:: data

   True

按 X 裁行与重采样
-----------------

:func:`~plotlib.operators.slice_x` 保留 ``x - offset`` 落入闭区间的真实行，沿用原始行序。
范围任一端为 ``None`` 时该侧不限。往返曲线在范围内的各段都会保留。排除 X 非有限的行，保留信号缺测。
``align=True``（默认）输出减去偏移量后的 X。设为 ``False`` 时仍按相同的范围裁行，输出原 X。
结果第 0 列是 X，其后是选中的通道。通过 :func:`~plotlib.run_operation` 调用时，可按样品号给 ``offset``。

下例复用前面的起始点结果，以滤波后的信号为裁行对象。起始点来自同一份滤波数据，偏移量与裁行 X 均以秒计。
:func:`~plotlib.point_offsets` 取每个样品在指定源通道上的第一个点。未检出的样品偏移为 NaN，裁行结果为零行。

.. testcode:: data

   from plotlib import point_offsets

   offsets = point_offsets(points(onsets, filtered), 2)
   clipped = run_operation(select(filtered, filtered.units[-1]), 'slice_x', x=0,
                           span=(0.0, 0.02), offset=offsets)
   print(clipped.data[:, 0].round(2).tolist())

.. testoutput:: data

   [0.0, 0.01, 0.02]

:func:`~plotlib.operators.resample` 在新的递增 X 网格上输出信号。指定 ``step``（间隔或箱宽）或 ``n``（点数），
两者只填一项。两项均省略时，线性插值使用有效 X 间隔的中位数，分箱平均通过留一交叉验证选箱宽。
用 :func:`~plotlib.run_operation` 调用 ``'resample'`` 时，所选样品共用一个网格。``span`` 的两端默认取样品 X 并集的边界，
自动选择的间隔或箱宽在样品间取最小值。若一端留空，补上数据边界后范围反置，结果为零行。范围只有一个点时请省略 ``n``。

- ``method='linear'`` 在各列自己的有效点之间插值。相邻的相同 X 取有限信号值的平均，合并后的 X 须严格单调。
  缺测行两侧分段插值。网格越出样品 X 范围时保留网格坐标，信号值为 NaN。
- ``method='bin'`` 按网格点周围左闭右开的区间取有限值的平均，空箱为 NaN。往返曲线应先拆成单程，避免把两支混在同一箱。
  显式传入多点 ``grid`` 时，箱宽由网格间隔决定。单点分箱网格需要用 ``step`` 给出箱宽。

分箱重采样可保留复数信号。将结果用于绘图时，若信号有非零虚部，请先选取实部、虚部或幅值。
公式中的 ``percentile`` 也要求实数输入。

下面两个样品的 X 范围不同，调用登记算子生成共用网格。各样品的第 0 列是同一组 X，随后是重采样后的信号。

.. testcode:: data

   measurements = DataSet()
   for sample, x in [(0, np.array([0., 1., 2.])), (1, np.array([1., 2., 3.]))]:
       part = DataSet().form_array(np.column_stack([x, x * 10]), [f'S{sample}'] * 2,
                                   ['Time (s)', 'Signal (V)'], sample, repeat_times=2)
       measurements.expandata(part)
   gridded = run_operation(select(measurements, 'Signal (V)'), 'resample', x=0, step=1.0)
   print(gridded.data.tolist())

.. testoutput:: data

   [[0.0, 0.0, 0.0, nan], [1.0, 10.0, 1.0, 10.0], [2.0, 20.0, 2.0, 20.0], [3.0, nan, 3.0, 30.0]]

.. _peak-workflow:

寻峰、测量和拟合
----------------

想找出峰所在的采样点，用 :func:`~plotlib.operators.peaks`。想报告峰高、半高宽或面积，用
:func:`~plotlib.operators.peak_table`。需要把重叠信号分解成多个模型分量时，再做拟合。

下面用一条带常数背景的高斯曲线说明三个步骤。第一个窗口覆盖峰顶，第二个窗口没有峰。
指定窗口后，输出顺序与窗口顺序一致。保留空窗口的 NaN 可以避免后续峰号错位。

.. testcode:: peak-workflow

   import numpy as np
   from plotlib.operators import PEAK_PARTS, peaks, peak_table

   x = np.linspace(0, 10, 401)
   signal = np.exp(-0.5 * ((x - 4) / 0.6) ** 2)
   y = signal + 1
   positions = peaks(y, x=x, windows=[(2, 6), (7, 9)])
   print(positions.tolist())
   measurement = dict(zip(PEAK_PARTS, peak_table(y, x=x)[0]))
   print(int(measurement["index"]), round(float(measurement["width"]), 3))

.. testoutput:: peak-workflow

   [4.0, nan]
   160 1.413

``index`` 从 0 开始，对应原始数组的行。峰表中的 ``x`` 由峰顶附近的点估算，可能位于两行之间。
默认从峰两侧的基线量取高度，面积按该基线积分。限制窗口或保留峰数只筛选输出，
邻峰仍参与积分区间的划分。用 :func:`~plotlib.operators.peak_details` 可查看基线端点与候选峰。

下面排除空窗口，以实测峰位初始化高斯峰和常数背景。拟合前也可手动给出多个初始位置。
拟合后先检查收敛状态和触及参数边界的列表，再结合残差判断模型是否合适。

.. testcode:: peak-workflow

   from plotlib.operators import start_peaks, fit_peaks

   initial, background = start_peaks(y, x=x, at=positions[np.isfinite(positions)],
                                     background="constant")
   result = fit_peaks(y, x=x, peaks=initial, background=background)
   print(result.converged, result.bounded)
   print(round(float(result.peaks[0].values["position"]), 3))
   residual = y - result.curve

.. testoutput:: peak-workflow

   True ()
   4.0

检查参与计算的中间缺测
----------------------

:func:`~plotlib.interior_gaps` 按列统计开头和末尾连续 NaN 之间的缺测行，返回 ``(样品号, 原通道号, 缺测行数)``。
它排除整列 NaN、无穷大和跨样品补位。可以指定 X 通道一并检查；按行序号作 X 时没有额外的缺测列。
:func:`~plotlib.run_operation` 和 :func:`~plotlib.run_formula` 成功计算后，若参与计算的输入有中间缺测，会发出一条
:class:`~plotlib.PlotlibWarning`。用 ``warning.key`` 识别 ``'compute.interior_gaps'``，用 ``warning.values['gaps']`` 读取明细。
计算规则由所用算子或公式决定。

.. testcode:: data

   import warnings
   from plotlib import PlotlibWarning, interior_gaps

   missing = DataSet().form_array(np.array([[np.nan, 0.], [1., 1.], [np.nan, 2.], [3., 3.]]),
                                  ['A', 'A'], ['V', 'I'], 0, repeat_times=2)
   print(interior_gaps(missing))
   with warnings.catch_warnings(record=True) as captured:
       warnings.simplefilter('always', PlotlibWarning)
       result = run_formula(missing, 'c0 * 2')
   print(captured[0].message.key, captured[0].message.values['gaps'])

.. testoutput:: data

   ((0, 0, 1),)
   compute.interior_gaps ((0, 0, 1),)

.. _edit-dataset:

裁切与编辑数据集
----------------

:func:`~plotlib.trim_rows` 按各样品、通道的行位置保留数据，行号从 0 开始。区间左闭右开，
例如 ``start=2, end=5`` 保留第 2、3、4 行。也可以指定 ``length`` 从起点截取固定长度。
默认在各样品的通道 0 生成从零开始的序号列。传入原 X 通道号可按其等距步长生成从零开始的物理 X，
``x=None`` 省略新列。未选择的通道保留原有数据。

下面模拟两个信号在不同的行达到起始点，分别从第 1 行和第 2 行裁切并向上对齐。
较短的列以 NaN 补齐。实际检测后可通过 :func:`~plotlib.points` 和 :func:`~plotlib.point_rows` 获取行号字典。

.. testcode:: edit-dataset

   import numpy as np
   from plotlib import DataSet, trim_rows, pick_channels, to_table, from_table

   raw = DataSet().form_array(
       np.array([[10., 100.], [11., 101.], [12., 102.], [13., 103.]]),
       ['A', 'A'], ['V', 'F'], 0, 2,
   )
   aligned = trim_rows(raw, start={(0, 0): 1, (0, 1): 2})
   print(aligned.units)
   print(aligned.data.tolist())
   print(aligned.father_idx)
   selected = pick_channels(aligned, [0, 2])
   print(selected.units)

.. testoutput:: edit-dataset

   ['index', 'V', 'F']
   [[0.0, 11.0, 102.0], [1.0, 12.0, 103.0], [2.0, 13.0, nan]]
   [-1, 0, 1]
   ['index', 'F']

边界参数整体为 ``None`` 时表示该端不限。行号字典的值为 ``None`` 表示该通道参与检测但没有检出点，
裁切结果保留这一列并置为空；字典没有所需通道的键时会报错。
其余编辑操作也返回独立的新数据集。:func:`~plotlib.delete_rows` 删除样品整行，
:func:`~plotlib.delete_channels` 删除符合全部给定条件的列，:func:`~plotlib.pick_samples` 按选定顺序重编样品号。
若要修改元数据，使用 :func:`~plotlib.set_units` 或 :func:`~plotlib.rename_samples`；也可通过
:func:`~plotlib.insert_index` 插入序号列，用 :func:`~plotlib.join_samples` 拼接多份数据集。
保留列的 ``father_idx``、``initial_idx`` 沿用输入数据集的值，合成列记为 -1。

下面演示从检测结果中取得实际行号。使用 ``length`` 限制裁出的行数，输出序号从 0 开始。

.. testcode:: edit-dataset

   from plotlib import point_rows, points, run_operation, select

   t = np.linspace(0, 2, 201)
   signal = DataSet().form_array(
       np.column_stack([t, (t >= 0.6) * 1.0]), ['A', 'A'], ['t (s)', 'V'], 0, 2,
   )
   found = points(run_operation(select(signal, 'V'), 'onset', x=0, algorithm='threshold'), signal)
   starts = point_rows(found)
   print(starts)
   cut = trim_rows(signal, start=starts, length=3, channels=[1], x=0)
   print(cut.data[:, 1].tolist())
   print(np.allclose(cut.data[:, 0], [0., 0.01, 0.02]))

.. testoutput:: edit-dataset

   {(0, 1): 60}
   [1.0, 1.0, 1.0]
   True

按数值筛行与排序
~~~~~~~~~~~~~~~~

:func:`~plotlib.mask_rows` 根据每个样品指定通道的数值保留或删除整行，两个边界均包含，至少指定一端。
指定通道上的 NaN 视为范围外。:func:`~plotlib.sort_rows` 按指定通道对样品的所有列共同排序，
相同值保持原顺序，NaN 始终排在末尾。:func:`~plotlib.drop_empty_rows` 清理有效数据区内的缺测行，
``how='all'`` 删除所检查通道全部缺测的行，``how='any'`` 删除其中任意一个通道缺测的行。
这些操作保留列及来源，独立处理每个样品。短样品仍按需要补齐 NaN；末尾补齐的空行不参与筛选和排序。
通过 ``samples`` 可限定处理的样品号。

.. testcode:: edit-dataset

   from plotlib import mask_rows, sort_rows, drop_empty_rows

   unordered = DataSet().form_array(
       np.array([[2., 7.], [0., 5.], [np.nan, np.nan], [1., 50.]]),
       ['A', 'A'], ['t (s)', 'V'], 0, 2,
   )
   cleaned = drop_empty_rows(unordered)
   filtered = mask_rows(cleaned, 1, high=10.)
   ordered = sort_rows(filtered, 0)
   print(ordered.data.tolist())

.. testoutput:: edit-dataset

   [[0.0, 5.0], [2.0, 7.0]]

拆分与拼接
~~~~~~~~~~

多条信号共享 X 时，:func:`~plotlib.split_channels` 将每个样品拆成若干独立的 (X, Y) 样品，
新通道分别编号 0 和 1。输入的 Y 通道标题不一致时须显式指定 ``y_unit``；样品名称仍包含原 Y 标题。
:func:`~plotlib.join_samples` 依照输入数据集顺序追加样品并重编样品号，
:func:`~plotlib.join_columns` 则要求各输入的样品号集合一致，以样品号对齐通道。
后者保留第一份数据集的样品顺序和名称，通道依输入顺序追加；行从 0 对齐，短列末尾补齐 NaN。
库函数沿用各输入的来源索引；桌面程序拼接时将来自其他数据集的列来源记为 -1，以当前草稿的底数据集为参照。

.. testcode:: edit-dataset

   from plotlib import split_channels, join_columns, join_samples

   curves = DataSet().form_array(
       np.array([[0., 5., 7.], [1., 6., 8.]]), ['A'] * 3,
       ['t (s)', 'V1', 'V2'], 0, 3,
   )
   pairs = split_channels(curves, 0, y_unit='V')
   print(pairs.sample_idx, pairs.channel_idx, pairs.names)
   print(pairs.data.tolist())
   time = pick_channels(curves, [0])
   voltage = pick_channels(curves, [1, 2])
   print(join_columns([time, voltage]).units)
   print(join_samples([time, time]).sample_idx)

.. testoutput:: edit-dataset

   [0, 0, 1, 1] [0, 1, 0, 1] ['A · V1', 'A · V1', 'A · V2', 'A · V2']
   [[0.0, 5.0, 0.0, 7.0], [1.0, 6.0, 1.0, 8.0]]
   ['t (s)', 'V1', 'V2']
   [0, 1]

登记自定义处理操作
~~~~~~~~~~~~~~~~~~

:func:`~plotlib.edit_operations` 返回按登记顺序排列的只读映射。每项 :class:`~plotlib.EditSpec`
含实际函数、参数描述、从函数签名取得的默认值及处理后的行和编号保持条件。
:func:`~plotlib.register_edit` 接收以数据集为首个位置参数、其他参数可按关键字传递的函数。
每个参数用 :class:`~plotlib.EditParameter` 描述，按界面显示顺序排列。
桌面工作台在同一 Python 进程中读取登记表，并按参数类型生成控件；函数本身仍负责检查实际输入和返回新数据集。
``keeps_rows`` 与 ``keeps_ids`` 均为真时，工作台可继续引用原数据集的点结果，因此须按操作实际行为填写。

下面登记一个保留不超过给定阈值的整行处理函数，并通过登记表调用。

.. testcode:: edit-dataset

   from plotlib import EditParameter, edit_operations, register_edit

   def keep_below(dataset, channel, high=10.0):
       return mask_rows(dataset, channel, high=high)

   register_edit(
       'keep_below', keep_below,
       parameters=[EditParameter('channel', 'channel'), EditParameter('high', 'number')],
       keeps_rows=False, keeps_ids=True,
   )
   spec = edit_operations()['keep_below']
   print(dict(spec.defaults))
   print(spec.function(cleaned, channel=1).data.tolist())

.. testoutput:: edit-dataset

   {'high': 10.0}
   [[2.0, 7.0], [0.0, 5.0]]

表格编辑与剪贴板
~~~~~~~~~~~~~~~~

:func:`~plotlib.to_table` 输出含 ``sample``、``name``、``unit`` 元数据行的制表符文本，默认附带
``father``、``initial`` 来源行，可与外部表格交换。修改数值和元数据之后用 :func:`~plotlib.from_table` 转回并校验。
空格对应 NaN，科学记数法及正负无穷均可读回，复数用单个文本格表示（例如 ``1.5+2j``）。
末尾全空的数据行统一去掉；从 Excel 复制的数字精度以剪贴板实际提供的文本为准。

.. testcode:: edit-dataset

   from plotlib import to_table_data, format_cell, parse_cell, from_table_data

   restored = from_table(to_table(selected))
   print(restored.units, restored.father_idx)
   table = to_table_data(restored)
   table.values[0, 1] = parse_cell('1.25e2')
   print(format_cell(from_table_data(table).data[0, 1]))

.. testoutput:: edit-dataset

   ['index', 'F'] [-1, 1]
   125.0

程序内直接使用 :func:`~plotlib.to_table_data` 获得独立的数值副本及列元数据，避免整表文本转换。
单个单元格的文本输入和输出分别使用 :func:`~plotlib.parse_cell` 和 :func:`~plotlib.format_cell`。
最后由 :func:`~plotlib.from_table_data` 校验并构造数据集。表头与数值列数须对应，
同一通道在不同样品中的标题也须满足数据集的校验规则。

文本和结构化表格均保留样品号、列顺序以及零基来源位置，通道号由样品内的列顺序确定，来源缺失用 -1 表示。
表头列数可以为零，数值区可以为零行。若需要将工作表与外部剪贴板往返，使用上述转换接口，保留元数据顺序和原始数值精度。
桌面程序用一基行列号显示位置，详细交互见 :doc:`desktop`。

用公式生成通道
--------------

:func:`~plotlib.run_formula` 默认对选区内的每个样品执行同一份公式，将结果列追加到该样品。分行公式还可按组或对全部成员求值。
下面的单式公式为每个样品追加一列。
``c0``、``c1`` 等指源数据集中的通道号，与选区的列顺序无关。每个所选样品都须包含公式引用的通道。
省略 ``units`` 时，库把公式中的通道号展开为原列标题，作为结果列标题。
提供 ``units`` 可指定绘图用的轴标题。例如无量纲结果可填「归一化电压」，明确留空可传 ``units=''``。

.. testcode:: data

   from plotlib import parse_formula, run_formula

   text = "where(c1 >= 3, c1, nan)"
   formula = parse_formula(text)
   print(formula.channels)
   print(formula.default_title({1: "V"}))
   masked = run_formula(selected, text, units="筛选后电压 (V)")
   print([sample[3].tolist() for sample in sample_views(masked)])

.. testoutput:: data

   (1,)
   where(V >= 3, V, nan)
   [[3.0, nan], [6.0, 5.0]]

可用 ``**`` 写幂，用 ``10 <= c0 <= 1000`` 写链式比较，用 ``and``、``or``、``not`` 逐点组合条件。
``a if cond else b`` 与 ``where(cond, a, b)`` 都会计算两个分支，再按条件取值。
用 ``isnan(c1)`` 判断缺失值。比较或判断作为整条公式时，结果写入 ``1.0`` 或 ``0.0``。
``mean(c1)`` 等样品内汇总跳过 NaN，单个结果按样品的有效行数铺满。
公式保留运算产生的 NaN 和无穷大。公式引用的通道必须在每个样品的选区内，包括条件表达式两端引用的通道。
常量公式没有通道依赖，也为每个样品追加一列。
:func:`~plotlib.formula_functions` 返回只读的函数与参数个数范围，例如 ``round`` 对应 ``(1, 2)``。
构建函数菜单时，用 :func:`~plotlib.formula_catalog` 获取按类别排列的 :class:`~plotlib.FormulaFunction`。
``across`` 表示入口要求，``reduces`` 表示能否跨成员汇总。两者相互独立。

.. testcode:: layered

   from plotlib import formula_catalog

   catalog = formula_catalog()
   print(catalog["where"].parameters, catalog["where"].required)
   print(catalog["count"].across, catalog["count"].reduces)

.. testoutput:: layered

   ('condition', 'value', 'other') 2
   None True

:func:`~plotlib.parse_formula` 只检查公式。能定位的错误通过 :class:`~plotlib.FormulaError` 的
``start`` 和 ``end`` 给出对应输入内的字符范围，从 0 起计，含起点、不含终点。

科学常数与单位换算
~~~~~~~~~~~~~~~~~~

:func:`~plotlib.formula_constants` 返回科学常数的只读名称与数值映射。公式中用 ``const.名字`` 引用，名称区分大小写。
其中 ``const.k`` 为玻尔兹曼常数（J/K），``const.F`` 为法拉第常数（C/mol），``const.e`` 为元电荷（C）。
直接写 ``e`` 仍表示自然常数。``pi``、``inf`` 和 ``nan`` 的原写法也继续有效。

常数来自当前安装的 SciPy，少数测量值可能随版本更新。单位换算常数给出从对应单位到 SI 单位的倍率，例如
``const.eV`` 为一个电子伏对应的焦耳数，``const.milli`` 为毫的倍率，``const.hour`` 为一小时的秒数。
公式按数值计算，输入列的单位及结果标题由调用者确定。

.. testcode:: data

   from plotlib import formula_constants, run_formula

   constants = formula_constants()
   print(float(constants['hour']), float(constants['milli']))
   voltage_mv = run_formula(selected, 'c1 / const.milli', units='电压 (mV)')
   print([sample[3].tolist() for sample in sample_views(voltage_mv)])

.. testoutput:: data

   3600.0 0.001
   [[3000.0, 0.0], [6000.0, 5000.0]]

温标换算需考虑偏移量。摄氏度转开尔文可写 ``c0 + const.zero_Celsius``，华氏度转开尔文可写
``(c0 - 32) * const.degree_Fahrenheit + const.zero_Celsius``；``const.degree_Fahrenheit`` 仅表示温差倍率。

分行公式与逐通道套用
~~~~~~~~~~~~~~~~~~~~

分行公式传入有序的 ``(变量名, 表达式)`` 对。后面的表达式可以引用前面已定义的变量。
中间标量保持标量，仍可作为 ``round`` 等函数的参数。只有 ``outputs`` 指定的变量成为结果列，
省略时取末行变量。分行错误可从 ``FormulaError.row`` 读取行号（从 1 起），
用 ``field`` 区分变量名、表达式与输出声明。

公式可以用 ``y`` 指代当前通道，再用 ``each`` 指定一个或多个原通道号。每个样品对每个指定通道各算一遍，
同一次计算里的 ``cN`` 仍指固定通道。输出先按 ``each`` 中的通道顺序，再按 ``outputs`` 中的变量顺序排列。
下面以样品 0 为例，分别计算时间和电压的首值与偏移值。

.. testcode:: data

   rows = [("base", "first(y)"), ("shifted", "y - base")]
   derived = run_formula(data, rows, outputs=["base", "shifted"], each=[0, 1])
   reference = next(sample_views(derived))
   print([reference[channel].tolist() for channel in (3, 4, 5, 6)])

.. testoutput:: data

   [[0.0, 0.0], [0.0, 1.0], [3.0, 3.0], [0.0, -3.0]]

分行结果默认以变量名为标题，逐通道套用时显示为「变量名(通道标题)」。若用 ``units`` 覆盖标题，
请按结果顺序提供每一列的标题。单式公式也可以使用 ``y`` 与 ``each``，默认标题会把 ``y`` 展开为各自的源列标题。
原先按关键字传公式的调用请将 ``text=`` 改为 ``formula=``；按位置传入的写法照常使用。

下面检查一个在第二行提前使用变量的公式。错误范围相对于第二行的表达式，可直接用来定位原文。

.. testcode:: data

   from plotlib import FormulaError

   rows = [("base", "first(c1)"), ("shifted", "c1 - origin"), ("origin", "mean(c1)")]
   try:
       parse_formula(rows)
   except FormulaError as error:
       expression = rows[error.row - 1][1]
       print(error.row, error.field, expression[error.start:error.end])

.. testoutput:: data

   2 expression origin

按样品和分组计算
~~~~~~~~~~~~~~~~

分行公式的第三项指定执行层。省略或填 ``"sample"`` 时每个样品算一次，
``"group"`` 每组算一次，``"all"`` 只算一次。组内位置按分组保存顺序从 0 开始。
例如 ``g.s1.v`` 取当前组第二个成员的变量 ``v``，``s3.c1`` 取 3 号样品的通道 1。
逐点运算要求行数一致。库中 ``x_tolerance`` 默认是 0，只允许舍入误差。可指定与 X 同单位的绝对容差，
或传 ``None`` 仅按行对应。只比较各样品的标量极值时，允许原曲线长度不同。
用 :func:`~plotlib.crop_rows` 可先按序号或 X 闭区间裁切各样品的全部通道，保留原通道号与样品号。
方法的 ``y_range`` 则在取值前将范围外的点视为缺测，保留原行位置。

下面先取每个样品的电压最大值，再求每组第二个样品与第一个样品的差，
最后输出组间最小差和最大差。用 :func:`~plotlib.combine_formula` 可查看展开的步骤，
用 :func:`~plotlib.combine` 直接计算。

.. testcode:: layered

   import numpy as np
   from plotlib import DataSet, Group, combine, combine_formula, run_formula

   data = DataSet()
   for i, top in enumerate([2, 5, 3, 10]):
       values = np.array([[0, 0], [1, top]], dtype=float)
       data.expandata(DataSet().form_array(values, [str(i)] * 2, ["Time (s)", "V"], i, repeat_times=2))
   groups = Group(data, {"A": {"num": [0, 1]}, "B": {"num": [2, 3]}})
   methods = dict(within=("pair", {"compare": 1, "reference": 0, "how": "diff"}),
                  between=("summary", {"stats": ["min", "max"]}))
   steps = combine_formula("max", **methods)
   result = combine(data, 1, "max", groups=groups, **methods)
   by_rows = run_formula(data, steps.rows, outputs=steps.outputs, each=[1], groups=groups)
   print(steps.layer, result.data.tolist())
   np.testing.assert_allclose(result.data, by_rows.data)

.. testoutput:: layered

   all [[3.0, 7.0]]

遍历与相邻比较
~~~~~~~~~~~~~~

沿用上例的两组电压曲线。先取每个样品的峰值，再求组内均值时，每个样品只贡献一个值。
如果直接在组层写 ``mean(c1)``，得到的则是按对应行求平均的曲线。

.. testcode:: layered

   peaks = [("p", "max(c1)"), ("avg", "mean(p)", "group")]
   average = run_formula(data, peaks, outputs="avg", groups=groups)
   inline = [("avg", "mean(per_sample(max(c1)))", "group")]
   np.testing.assert_allclose(average.data, run_formula(data, inline, groups=groups).data)
   print(average.data.tolist())

.. testoutput:: layered

   [[3.5, 6.5]]

``per_sample`` 和 ``per_group`` 分别在每个样品或每组内计算括号中的表达式，再由外层汇总。
``count(p > 3)`` 统计条件成立的成员数，``where(p > 3, p)`` 将其余值置为缺测。

比较相邻样品时，可用 ``within=("previous", {"how": "diff"})``，也可以显式写出以下步骤。
样品按分组方案中的次序排列，每组首个样品没有前一个成员，因此差值为缺测。

.. testcode:: layered

   from plotlib import sample_views

   rows = [("p", "max(c1)"), ("delta", "p - previous(p)")]
   changes = run_formula(data, rows, outputs="delta", groups=groups)
   print([sample[2][0].item() for sample in sample_views(changes)])

.. testoutput:: layered

   [nan, 3.0, nan, 7.0]

``position(p)`` 从 0 开始计数。未指定分组时，样品按选区顺序排列。
``running_sum(p)`` 沿成员次序累加，``cumsum(c1)`` 沿单条曲线的行累加。
成员次序函数只接受通道、``y`` 或已定义的变量。要比较复杂表达式，请先把它赋给变量。

.. _peak-formula:

用分层公式比较各组的峰高差
--------------------------

下例构造四个样品，每个样品的通道 0 是时间，通道 1 是电压。先对每条曲线提取一个峰高，
再在各组内求最大峰高与最小峰高之差，最后比较两组的差值。

.. testcode:: peak-workflow

   from plotlib import DataSet, Group, run_formula

   data = DataSet()
   for i, height in enumerate([2, 5, 3, 10]):
       values = np.column_stack((x, height * signal))
       sample = DataSet().form_array(values, [str(i)] * 2, ["Time (s)", "V"], i, repeat_times=2)
       data.expandata(sample)
   groups = Group(data, {"A": {"num": [0, 1]}, "B": {"num": [2, 3]}})
   rows = [
       ("h", "peak_height(c1, c0)", "sample"),
       ("d", "max(h) - min(h)", "group"),
       ("top", "max(d)", "all"),
   ]
   result = run_formula(data, rows, outputs="top", groups=groups)
   print(round(float(result.data[0, 0]), 3))

.. testoutput:: peak-workflow

   7.0

``peak_x``、``peak_height``、``peak_width`` 和 ``peak_area`` 分别返回峰位、峰高、半高宽和面积。
每个函数只取指定 X 闭区间内突出度最大的上峰，找不到时返回 NaN。省略边界时搜索整条曲线。
例如 ``peak_area(subtract_baseline(c1, c0), c0, 2, 6)`` 先扣除多项式基线，再在区间内选峰。
``subtract_baseline`` 默认使用二阶多项式，第三个参数可指定阶数。窗口限制选峰位置，不指定积分端点。

频率跨越多个数量级时，可对正频率用 ``peak_height(c1, log10(c0))``。
这会改变分析所用的横坐标。此时 ``peak_x`` 返回频率的常用对数，窗口上下限也要用对数值；
半高宽以十倍频程计，面积按对数频率积分。要按 Hz 报告峰位，可用 ``10 ** peak_x(c1, log10(c0))``。

从旧计算接口迁移
----------------

.. list-table::
   :widths: 35 65
   :header-rows: 1

   * - 旧接口
     - 当前写法
   * - ``DataProcessLayer``、``Selected_data``
     - ``select(data, ...).by(...)`` 得到选区，需要子数据集时用 ``to_dataset()``。
   * - ``DataTransformer.apply``
     - 用 ``sample_views`` 循环调用函数，再用 ``merge`` 归并。
   * - ``DataTransformer.Norm``、``DataTransformer.Reduce``
     - 用 ``run_operation`` 调用 ``norm`` 或 ``reduce``，或在自定义计算中直接调用相应算子。
   * - ``Group.apply``、``Group.reduce``
     - 自定义计算用 ``group_views`` 加 ``merge_groups``，按组汇总用 ``reduce_groups``。

旧的 ``plotlib.processor`` 模块已经移除。依赖异常键的调用方应按新模块核对对应错误。
选择错误使用 ``selection.*``，数值计算使用 ``compute.*``，表达式错误使用 ``formula.*``。
追溯列位置时，链式筛选导出的 ``father_idx`` 指向最初传给 ``select`` 的数据集。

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
