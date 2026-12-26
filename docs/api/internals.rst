内部结构（给开发者）
====================

本页介绍内核和桌面程序的分层。公开签名与调用约定见 :doc:`reference`。
下方源码参考介绍内部实现，公开对象的参数与示例集中在 API 参考。

内核数据流
----------

``dataloader`` 负责文件读取，``dataset`` 定义按样品和通道访问的容器与列视图，
``selection`` 按条件建立选区，保存源数据集和原表列位置。
``compute`` 提供样品视图、登记算子和结果归并。
``operators`` 将逐列计算、寻峰测量和峰形拟合分别放在 ``core``、``peak_finding``、``peak_fitting`` 中。
``formula`` 解析表达式，``formula_layers`` 处理样品、组和全体之间的引用，``combine`` 将组合方法展开为分层公式。
``editdataset`` 负责生成独立的编辑结果，保留列来源，并提供表格文本和结构化数据的往返校验。
``group`` 管理样品分组与配置，不负责执行计算。

柱图与分组汇总共享通道归约规则。以下两个辅助接口说明柱高与误差值的统计口径。

.. autofunction:: plotlib.compute.reduce_values

.. autofunction:: plotlib.compute.reduce_with_error

``plotter`` 组织绘图流程。``batch`` 按批次解析分组、安排各页并准备共享范围，
``plan`` 将单张曲线图的成员与图层解析为 ``FigureSpec``。Matplotlib 和 Plotly 后端
读取同一组规格，为每张计划生成 ``DrawnFigure``，再将本次结果打包成按图键访问的容器。
``figure_editor`` 利用结果容器保留的绘图来源重建目标图，重放单图修改后走同一渲染路径。
``layouts`` 提供版式默认值，``style`` 与
``backends/*_styles.py`` 将公共样式应用到原生对象，``formatters`` 提供回调工厂。
``html_export`` 将原生 Plotly Figure 或显式生成的翻页结果转换为可等比缩放的 HTML。

原始文件预处理
--------------

``plotlib_prep`` 读取单个原始文件、按所选通道将多文件整理为标准 CSV，并读写收集配置。
该包依赖 pandas，能在无 Qt 的脚本中使用。产物按 :doc:`data` 的表格约定交给
``plotlib.Dataloader``，桌面程序也用这条路径导入收集结果。

桌面程序的数据流
----------------

``src/plotlib_gui/`` 通过与脚本相同的库接口绘图。启动入口 ``__main__`` 解析语言与 Qt 参数，
由 ``app.run`` 建立应用、窗口、会话和接线，组件通过信号提交用户操作。组件数据与文案的维护入口见
`桌面程序组件文档 <https://github.com/SJRBCXK/PlotLib/blob/main/docs/gui/gui_components.md>`__。

独立的 ``plotlib_peaks`` 也可以从命令行启动。主程序通过 ``wiring.peaks`` 按需打开窗口，
传入所选数据集或组对应的样品。窗口内由 ``Document`` 管理共用设置、逐样品结果与撤销历史，
``analysis`` 调用数组算子，``canvas`` 只绘制场景并发出编辑请求。输出时 ``results`` 将结果整理成
``Result``，主程序按 ``same_samples`` 决定是否沿用分组，并将曲线来源映射回原数据集。

.. list-table::
   :widths: 37 63
   :header-rows: 1

   * - 模块
     - 职责
   * - ``main_window``、``panels``
     - 组织布局、保持表单草稿并发出 Qt 信号。
   * - ``app``
     - 准备进程、创建或复用 Qt 应用、同步三套语言、配置字体和样式、安装进程级错误钩子。
   * - ``wiring``
     - 每个主窗口的接线总装与按业务划分的协调器。统一接收 Session 通知，按既定顺序刷新目录和窗口，管理退出确认。
   * - ``figure_windows``
     - 管理 MDI 图窗、窗口标识和画布挂载，关闭时释放页面或还原独立图形画布。
   * - ``web_pages``
     - 通过 ``plotlib://`` 向内嵌浏览器提供内存中的 Plotly 页面。页面在图窗关闭时释放，Plotly.js 由进程共用。
   * - ``session``、``requests``、``records``
     - 管理数据、绘图请求和批次。会话不依赖 Qt。批次设置栈与各图的修改队列分别保存在批次配方。
   * - ``editdataset``
     - 管理数据集处理草稿、冻结步骤、结果缓存及表格编辑快照。该模块不依赖 Qt。
   * - ``forms``、``views``、``translate``、``view_types``
     - 转换界面值、绘图请求和显示数据。``translate.draw_request`` 返回结果容器和可选的 Plotly 翻页结果。
   * - ``i18n``、``theme``
     - 加载语言、Qt 样式、字体和图标资源。

应用初始化与接线分工
~~~~~~~~~~~~~~~~~~~~

一个进程使用一个 ``QApplication``。``app.prepare_process()`` 在创建应用前准备 Matplotlib Agg 后端及 WebEngine 协议，
可重复调用。``app.create_application(argv=None, *, language=...)`` 返回配置好的应用对象，已有应用时复用实例。
主程序、开发预览与 GUI 测试共用该入口，样式与字体按应用初始化一次，语言可随入口参数切换。

以下是开发独立主窗口时的组装方式。预览调用同一应用入口后可自行创建示例面板，或控制截图流程。

.. code-block:: python

   from plotlib_gui.app import create_application, install_error_hook
   from plotlib_gui.main_window import MainWindow
   from plotlib_gui.session import Session
   from plotlib_gui.wiring import Wiring

   app = create_application(language="zh-CN")
   session = Session()
   window = MainWindow()
   wiring = Wiring(session, window)
   install_error_hook(window)
   window.show()
   app.exec()

``Wiring`` 仍从 ``plotlib_gui.wiring`` 导入。每个主窗口对应一套协调器及图窗管理器，分工如下。

.. list-table::
   :widths: 35 65
   :header-rows: 1

   * - 接线模块
     - 职责
   * - ``wiring.__init__``
     - ``Wiring`` 总装、``SessionBridge`` 通知桥、目录刷新与主窗口退出确认。
   * - ``wiring.project``
     - ``ProjectWiring`` 管理工程路径、保存确认、最近工程和部分恢复保护。
   * - ``wiring.common``
     - ``WiringPart`` 共用基类、操作反馈、只读预览来源及图窗标题等辅助函数。
   * - ``wiring.datasets``
     - 数据集导入、删除、收集向导、样品重排和派生。
   * - ``wiring.editdataset``
     - 数据集工作台的窗口绑定、表格编辑、处理草稿、保存及关闭流程。
   * - ``wiring.groups``
     - 分组方案管理、编组工作台及数值查看入口。
   * - ``wiring.analysis``
     - 计算、公式检查、起始点诊断、预览和子数据集创建。
   * - ``wiring.plotting``
     - 绘图表单、图形目录动作、批次删除及图窗的打开、隐藏和关闭。
   * - ``wiring.figure_edit``
     - 批次编辑、单图编辑、历史动作及独立页的打开与刷新。
   * - ``wiring.export``
     - 正式导出的目标路径、按配方重画、覆盖确认与文件写出。

业务协调器继承 ``WiringPart``，作为 ``Wiring`` 的 Qt 子对象。组目录查看数值由总装注入
``EditDatasetWiring.open_view``，单图编辑打开独立页则注入 ``PlotWiring.show_figures``。
各协调器共用 Session 和主窗口，通过回调完成跨域操作，避免形成模块之间的循环依赖。

``SessionBridge`` 将 Session 的话题通知转换为 Qt 信号，载荷只含变化对象编号，接收方读取最新会话状态。
通知的连接顺序由总装统一确定。关闭主窗口时先确认编组草稿，再逐个处理数据集工作台；再检查工程是否需要保存。所有确认通过后关闭子对话框及图窗。
业务动作失败由 ``wiring.common.report_error`` 显示详情，界面刷新中的未处理异常交给 ``app.install_error_hook`` 安装的钩子。

工程文件与会话切换
~~~~~~~~~~~~~~~~~~

``plotlib_gui.project`` 读写版本化的 ZIP 文件。目录、编号和批次设置存入 ``project.json``，
每个数据集分别保存数值数组和列信息。例如编号 1 对应 ``data/d1.npy`` 和 ``data/d1.columns.json``。
批次只保存当前生效的绘图设置和单图修改，打开时重新绘制。

保存时，``Session.content()`` 引用会话内的数据集和配方。调用方应在下一次修改前用
``write_project`` 写入同目录临时文件，替换目标成功后才调用 ``Session.mark_saved()``。
读取时可先独立检查文件，不必创建 Qt 窗口：

.. code-block:: python

   from plotlib_gui.project import read_project

   content = read_project("实验记录/样品 A.plb")
   for entry in content.datasets:
       print(entry.id, entry.name)

``read_project`` 校验文件结构，``Session.prepare`` 在当前会话之外重绘批次。
准备成功并确认切换后，接线层关闭旧图窗、重置三个目录，再用 ``Session.replace`` 换入候选工程。
即使两个工程使用相同编号，旧选区也不会迁移。放弃候选工程时调用 ``PreparedProject.release()`` 释放图形。
若 ``failures`` 非空，接线层列出失败批次并保护原路径；此状态独立于会话的修改标记。

目录与工作台
~~~~~~~~~~~~

``views.dataset_items`` 为每个数据集投影稳定的数据集编号、父编号和样品列表。数据集目录从这些条目构造
「样品」和「子数据集」两个界面节点，展开时生成样品行。预览、编组和派生信号携带所属数据集编号与按目录排序的实际样品号。
派生来源由 ``DerivedSource`` 记录，父数据集删除后，目录将仍存在的派生条目显示在顶层。

``MainWindow`` 统一管理三页目录、实际对象计数和可见性。展开态使用水平 ``QSplitter``，收起态隐藏完整目录与拖动手柄，
在布局左侧显示定宽停靠列；恢复时将记忆宽度限制在当前窗口允许的区间。两个图钉与菜单动作操作同一状态，
复用原目录树和 ``QMdiArea`` 实例。图钉由共享高 DPI 图标生成器绘制，键盘焦点反馈由 Qt 的键盘焦点状态决定。

数据集工作台通过 ``EditDatasetDialog`` 和 ``EditTablePanel`` 承载同一个只读及可写工作表。
接线层管理窗口绑定和草稿生命周期；干净的只读窗口可复用并随目录刷新，开始编辑或展开处理区时才建立 ``DatasetDraft``。
``views.workbench_table_values`` 只投影有序列元数据、来源位置和按格读取函数，避免为只读预览构建整表副本。
解锁时 ``DatasetDraft.begin_table_edit`` 返回独立的 ``TableData``，工作表模型记录待修改文本及结构变化。
草稿的 ``locked`` 标志表示表格正在编辑，界面此时处于解锁状态。

``EditFormValues`` 采用界面的一基闭区间，``forms.edit_step`` 按登记参数类型转换为冻结步骤，``forms.edit_param_value`` 将库参数投影为界面值。
处理操作共用 ``OperationEditValues`` 载荷，整表编辑由独立信号提交。
``views.edit_operation_items`` 从 ``plotlib.edit_operations`` 投影参数类型、函数默认值及控件约束，
由 ``_RegisteredOperationFields`` 生成字段并收集值。``EditOperation`` 按登记顺序冻结参数，调用实际库函数；
库登记表控制操作语义，前端依据投影控制输入行为。脚本新增登记项时无需逐个建立专用表单类型。
点结果用作裁切终点时冻结为检出行加 1。错误定位保留零基物理坐标，工作台显示时换算为一基位置。
整表复制、粘贴及来源编码保留库的原始坐标，筛选仅改变列的可见性和局部操作映射。
``_EditView`` 的列头选区、全选和 Ctrl 导航限定于数据区及可见列，读取模型原始值判空。
Shift 扩选使用同一锚点生成矩形选区，隐藏列跳过，元数据和整表交换仍由各自的操作处理。

``DatasetDraft`` 按顺序冻结和应用处理步骤，保存有限的中间结果缓存，撤销重做通过历史位置和快照重建结果。
拼接的数据集引用应用时转换为 ``DatasetSnapshot``，将外部列的父列和原始列来源标为 -1。
表格提交先使用库校验，数值局部编辑以差量 ``EditTable`` 记录，列结构或元数据变化时保存完整表格。
解锁态执行处理、草稿撤销重做或保存时，接线先提交有效的本轮编辑；需要继续编辑时重新取得完整表格。
``Session.add_edited_dataset`` 按冻结步骤重放并登记带 ``DerivedSource.edits`` 的派生数据集，保存成功才通知目录。
已建立的草稿独立于目录条目的后续删除，保存时保留父数据集编号与列来源。

输出表通过 ``ConvertTable`` 纳入同一冻结步骤序列，转换与引发标题冲突的操作可作为一个历史步骤重放。
``DatasetDraft.output_issue`` 在独立的输出表结果上试算失败的编辑，确认可放宽的标题问题。
``edit_draft_state`` 始终投影当前表类型、已提交的首处标题冲突和各通道标题变体。
工作台编辑尚未提交时，转换或保存命令先提交当前格内容，再校验严格数据集资格。
``steps_to_save`` 为输出表在步骤序列末尾附加转回数据集的操作，保留草稿原历史。

``EditDatasetWiring`` 在打开导出对话框前获取当前工作表快照，包含有效而未提交的格编辑；
格式校验失败时将坐标交给工作表，恢复隐藏的错误列并定位。导出范围使用实际物理列位置，
按范围投影各布局及文件格式的写出资格。整表导出成功后记录该次内容，关闭输出表时比较当前内容，
可见列导出不参与关闭资格判断。

``DatasetEntry.schemes`` 按建立顺序保存数据集内的具名分组方案。编组工作台按数据集和方案绑定草稿，
交回整套有序配置。新方案的首次保存由 ``Session.add_scheme`` 一次完成，现有方案的保存由 ``Session.replace_groups``
先比较载入时的底稿，再整体替换。重排工具按预览行顺序提交父样品号及可选分组配置，会话在登记派生数据集时换算成员编号。
原始文件收集向导只收集参数，由接线层负责生成 CSV 和导入数据集。

计算窗口从常用入口接收数据集及可选的有序样品号。表单通过 ``forms.compute_request`` 生成
``ComputeRequest``，步骤记录算子登记名和参数、单式公式原文，或分行公式的有序输入及输出变量。使用 ``y`` 时，
公式步骤同时保存所选的套用通道。试算和创建使用同一请求结构。分行公式的中间变量属于本次求值，
只有选作输出的变量会追加为子数据集的结果列。来源记录保存用户填写的参数和公式。
``Session.preview_compute`` 在完整样品上计算，返回结果矩阵、新增列位置、每个样品实际行数和非有限值统计；
它不登记条目、不分配编号、不通知目录。 ``views.compute_preview_values`` 默认只投影前 20 行，
用 ``None`` 表示根据各样品结果行数判定的补位，保留计算产生的 NaN。右栏筛选只改变可见列。
对返回新 X 的算子，会话从每个样品的结果 X 列确定最后一行。重采样的共用网格在样品范围外仍有 X，信号 NaN 仍计入预览。
裁行结果长度可以因样品而异，拼接时补出的行不计入结果统计。

``Session.compute_dataset`` 重新执行计算，成功后才登记带 ``DerivedSource.compute`` 的子数据集并通知目录。
相同计算请求和不变的输入下，内置算子或公式的结果与试算一致。附带的请求可以用于后续重算，
子数据集在登记时固定，并保留父数据集来源。样品号不变时复制父数据集的分组方案，剔除未参与的样品及空组、空方案；
每组或全部层的结果样品号从 0 重编，分组方案为空。

需要 X 的算子在 ``OperationStep.x`` 中保存原通道号或 ``'index'``。后者按每个样品的有效行范围生成零基序号。
带通滤波的上下限在表单中是两元素列表，``forms.compute_request`` 将它冻结为元组，``forms.compute_values`` 回填成列表。

``ComputePreview.resampled`` 记录计算时临时插值的 ``(样品号, 源通道号)``。计算窗口接收按样品汇总的通道列表。
``Session.preview_uniform_grid`` 可读取一条曲线的诊断网格，使用所请求的单个样品、单个信号通道及对应 X。
``ComputePreview.gaps`` 记录库成功计算后报告的 ``(样品号, 源通道号, 缺测行数)``，与输出非有限值统计分开。
视图把每个样品的缺测按源通道归并。新增列有直接来源时，通过 ``father_idx`` 查得源通道号，投影为 ``source_channel``。

数据裁剪表单可传固定偏移、点结果数据集与源通道（``PointOffsets``），或已保存的按样品偏移（``PerSampleValues``）。
会话校验点结果和来源数据集的关系，并在试算或提交时解析为按样品的偏移值。创建的子数据集把数值快照存入 ``DerivedSource.compute``，
供回填原设置。``PerSampleValues.source`` 可记录点结果编号与源通道，供目录说明使用。即使点结果移除，快照仍可用于计算。
快照中的 ``None`` 表示未检出，调用库时转为 NaN。
重采样表单用 ``step`` 或 ``n`` 表示指定间隔或点数，将不适用的参数设为 ``None``。共用网格由库在逐样品计算前生成。
``views.dataset_items`` 为派生条目生成多行悬停说明，首行是来源摘要。裁剪的空范围端点显示为「不限」，重采样显示为「自动」。
重采样只列生效的网格设置。自动确定网格时显示一次「步长：自动」。

``Session.preview_onset`` 对一个样品的一个 Y 通道生成只读诊断，X 来源和算法参数沿用批量请求。是否重采样由 X、Y 都有限的有效点决定。
``views.onset_diagnosis_values`` 将诊断转为界面载荷，保留特征曲线里的 NaN 断点，将缺失的标记或单边阈值转为 ``None``。
诊断视窗只在窗口里缩放缓存曲线。批量预览和创建仍用完整的计算范围。

以下示例沿用 :doc:`quickstart` 的示例 CSV，``sample_csv`` 指向该文件，运行时无需启动桌面窗口。

.. testcode:: desktop_session

   from plotlib_gui.session import Session
   from plotlib_gui.views import dataset_items

   session = Session()
   parent = session.load(sample_csv, columns_per_sample=4)
   scheme = session.add_scheme(parent, config={"对照组": {"num": [0]}})
   child = session.derive_dataset(parent, [1, 0], groups={"对照组": {"num": [0]}})
   assert session.entry(parent).schemes[scheme].sample_ids("对照组") == [0]
   assert session.entry(child).schemes["分组方案 1"].sample_ids("对照组") == [1]
   assert [item["parent"] for item in dataset_items(session)] == [None, parent]
   session.delete_dataset(parent)
   assert [item["id"] for item in dataset_items(session)] == [child]

.. testcode:: desktop_compute

   from plotlib_gui.requests import ComputeRequest, OperationStep
   from plotlib_gui.session import Session
   from plotlib_gui.views import compute_preview_values

   session = Session()
   parent = session.load(sample_csv, columns_per_sample=4)
   session.add_scheme(parent, config={"Control": {"num": [1]}})
   request = ComputeRequest(parent, (1,), OperationStep("normalize", (1,)), "相对电压")
   preview = session.preview_compute(request)
   assert list(session.datasets) == [parent]
   assert preview.new_columns == (3,) and preview.sample_rows == ((1, 2),)
   view = compute_preview_values(preview, rows=1)
   assert view["rows"] == [[0.0, 6.0, 8.0, 1.0]] and view["row_count"] == 2
   child = session.compute_dataset(request)
   entry = session.entry(child)
   assert entry.source.compute == request
   assert entry.schemes["分组方案 1"].sample_ids("Control") == [1]
   assert entry.dataset.data.tolist() == preview.dataset.data.tolist()

分行公式使用 ``FormulaRowsStep``。示例选择样品 1 的两个通道，每个通道输出首值和相对首值的变化。
显示层往返保留行、输出和通道顺序，子数据集记录同一份请求。

.. testcode:: desktop_compute

   from plotlib_gui.forms import compute_request, compute_values
   from plotlib_gui.requests import FormulaRowsStep

   rows = (("base", "first(y)"), ("shifted", "y - base"))
   step = FormulaRowsStep(rows, outputs=("base", "shifted"), each=(1, 2))
   request = ComputeRequest(parent, (1,), step)
   assert compute_request(compute_values(request)) == request
   preview = session.preview_compute(request)
   assert preview.new_columns == (3, 4, 5, 6)
   assert preview.dataset.units[-4:] == ["base(V)", "shifted(V)", "base(mV)", "shifted(mV)"]
   child = session.compute_dataset(request)
   entry = session.entry(child)
   assert entry.source.compute == request
   assert entry.dataset.data[:, -4:].tolist() == [[6.0, 0.0, 8.0, 0.0], [6.0, -1.0, 8.0, 4.0]]
   assert entry.dataset.data.tolist() == preview.dataset.data.tolist()

以下示例读入单列信号。用相同请求验证诊断、批量预览与派生数据集保留的计算设置。

.. testcode:: desktop_onset

   from pathlib import Path
   from tempfile import TemporaryDirectory

   import numpy as np

   from plotlib_gui.requests import ComputeRequest, OperationStep
   from plotlib_gui.session import Session
   from plotlib_gui.views import onset_diagnosis_values

   session = Session()
   rows = np.arange(201.0)
   signal = 1 - np.exp(-np.maximum(rows - 40, 0) / 10)
   with TemporaryDirectory() as folder:
       path = Path(folder) / 'signal.csv'
       path.write_text('Ramp,Voltage (V)\n' + '\n'.join(f',{value:.12g}' for value in signal), encoding='utf-8')
       parent = session.load(path, columns_per_sample=2)

   request = ComputeRequest(parent, (0,), OperationStep('onset', (0,), x='index'))
   diagnosis = onset_diagnosis_values(session.preview_onset(request))
   preview = session.preview_compute(request)
   assert list(session.datasets) == [parent]
   row, x0, y0 = preview.dataset.data[0]
   assert diagnosis['onset'] is not None and diagnosis['onset'] == x0 == row
   assert np.isclose(y0, signal[int(row)])
   assert preview.dataset.units == ['index', 'index', 'Voltage (V)']
   entry = session.entry(session.compute_dataset(request))
   assert entry.source.compute == request
   assert np.array_equal(entry.dataset.data, preview.dataset.data)

按分组绘图时，``BatchRecipe`` 保存所用方案名和配置快照。批次编辑只读取这份快照，因此方案改名或删除后仍能重画。
编辑窗口保留表单草稿并提交读取时的批次版本。单图编辑由会话重画并替换目标图，批次编辑先绘制候选结果，
按图重放原有修改。存在跳过项时，用户确认后会话安装该候选，取消或版本过期时释放候选资源。
绘图结果提交成功后，接线层更新目录、刷新图窗及编辑表单。Plotly 独立翻页按真实图键恢复当前页，
累积合成不兼容时为旧画面显示过时提示。

批量图窗动作使用有序的 ``(批次编号, 图键)``。Plotly 的「全部页」以 ``None`` 作为图键。
图窗管理器在一次动作结束后集中通知目录更新。批量删除先校验所有目标，再一次提交会话状态。
关闭图窗时释放窗口内容，批次结果仍由会话持有。

``Session.redrawn_batch`` 以上下文管理器提供按当前配方另行创建的图形及可用的 Plotly 翻页结果。
退出上下文释放临时图形，批次版本、显示中的图窗及会话通知均保持原状态。
``ExportWiring`` 将单图、整批与多选目录目标转为明确的文件路径，统一检查覆盖，按批次重画并逐文件写出。
图形和数据导出共享忙碌状态、进度、覆盖检查与失败报告；底层文件写出使用临时文件和原子替换保护单个目标。
跨多个文件的写出逐个完成，中途失败时报告已经成功的数量。
面板 ``ExportDialog`` 和 ``DataExportDialog`` 只管理输入与确认信号，
实际文件写出成功后由接线层关闭对话框。

编组工作台与单图编辑使用同一自定义虚线控件。控件把交替的虚线长度与间隙提交为 ``linestyle`` 元组。
图窗的「定位编辑」发送稳定的章节键，接线层可在已打开的编辑窗切换页面并保留草稿。

组件画廊与整窗预览在 ``gui_preview/``，实验脚本在 ``scripts/``，Qt 预处理工具在
``tools/``。内核、预处理、桌面和独立工具的测试放在 ``tests/kernel/``、``tests/prep/``、
``tests/gui/`` 和 ``tests/tools/``。

plan：单图规划
--------------

.. automodule:: plotlib.plan
   :members:
   :private-members:
   :no-index-entry:

batch：批次规划
---------------

.. automodule:: plotlib.batch
   :members:
   :no-index-entry:

``plot_spec``：绘图约定
-----------------------

.. automodule:: plotlib.plot_spec
   :members:
   :exclude-members: AxesFormatter, AxisStyle, BarStyle, ColorbarStyle, DrawnFigure, Figures, FrameStyle, Layer,
                     LegendStyle, LineStyle, ScatterMap, ScatterStyle, TickStyle
   :no-index-entry:

layouts：版式预设
-----------------

.. automodule:: plotlib.layouts
   :members:
   :no-index-entry:

style：翻译层
-------------

.. automodule:: plotlib.style
   :members:
   :exclude-members: NO_MARKER, check_marker, check_line_style, translate_line_style
   :no-index-entry:

backends：后端
--------------

.. automodule:: plotlib.backends
   :members:
   :no-index-entry:

.. automodule:: plotlib.backends.matplotlib_backend
   :members:
   :private-members:
   :exclude-members: MatplotlibFigures
   :no-index-entry:

.. automodule:: plotlib.backends.matplotlib_styles
   :members:
   :no-index-entry:

.. automodule:: plotlib.backends.plotly_backend
   :members:
   :private-members:
   :exclude-members: PlotlyFigures, PlotlyPages
   :no-index-entry:

.. automodule:: plotlib.backends.plotly_styles
   :members:
   :no-index-entry:
