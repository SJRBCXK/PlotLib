内部结构（给开发者）
====================

本页介绍内核和桌面程序的分层。公开签名与调用约定见 :doc:`reference`。
下方源码参考介绍内部实现，公开对象的参数与示例集中在 API 参考。

内核数据流
----------

``dataloader`` 负责文件读取，``dataset`` 定义按样品和通道访问的容器与列视图，
``processor`` 和 ``group`` 提供选择、计算和分组。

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

``src/plotlib_gui/`` 通过与脚本相同的库接口绘图。启动入口 ``__main__`` 组装窗口、
会话和接线，组件通过信号提交用户操作。组件数据与文案的维护入口见
`桌面程序组件文档 <https://github.com/SJRBCXK/PlotLib/blob/main/docs/gui/gui_components.md>`__。

.. list-table::
   :widths: 37 63
   :header-rows: 1

   * - 模块
     - 职责
   * - ``main_window``、``panels``
     - 组织布局、保持表单草稿并发出 Qt 信号。
   * - ``wiring``、``figure_windows``
     - 把界面动作交给会话，更新目录、反馈和桌面图窗。
   * - ``web_pages``
     - 通过 ``plotlib://`` 向内嵌浏览器提供内存中的 Plotly 页面。页面在图窗关闭时释放，Plotly.js 由进程共用。
   * - ``session``、``requests``、``records``
     - 管理数据、绘图请求和批次。会话不依赖 Qt。批次设置栈与各图的修改队列分别保存在批次配方。
   * - ``forms``、``views``、``translate``、``view_types``
     - 转换界面值、绘图请求和显示数据。``translate.draw_request`` 返回结果容器和可选的 Plotly 翻页结果。
   * - ``i18n``、``theme``
     - 加载语言、Qt 样式、字体和图标资源。

``views.dataset_items`` 为每个数据集投影稳定的数据集编号、父编号和样品列表。数据集目录从这些条目构造
「样品」和「子数据集」两个界面节点，展开时生成样品行。预览、编组和派生信号携带所属数据集编号与按目录排序的实际样品号。
派生来源由 ``DerivedSource`` 记录，父数据集删除后，目录将仍存在的派生条目显示在顶层。

``DatasetEntry.schemes`` 按建立顺序保存数据集内的具名分组方案。编组工作台按数据集和方案绑定草稿，
交回整套有序配置。新方案的首次保存由 ``Session.add_scheme`` 一次完成，现有方案的保存由 ``Session.replace_groups``
先比较载入时的底稿，再整体替换。重排工具按预览行顺序提交父样品号及可选分组配置，会话在登记派生数据集时换算成员编号。
原始文件收集向导只收集参数，由接线层负责生成 CSV 和导入数据集。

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

按分组绘图时，``BatchRecipe`` 保存所用方案名和配置快照。批次编辑只读取这份快照，因此方案改名或删除后仍能重画。
编辑窗口保留表单草稿并提交读取时的批次版本。单图编辑由会话重画并替换目标图，批次编辑先绘制候选结果，
按图重放原有修改。存在跳过项时，用户确认后会话安装该候选，取消或版本过期时释放候选资源。
绘图结果提交成功后，接线层更新目录、刷新图窗及编辑表单。Plotly 独立翻页按真实图键恢复当前页，
累积合成不兼容时为旧画面显示过时提示。

批量图窗动作使用有序的 ``(批次编号, 图键)``。Plotly 的「全部页」以 ``None`` 作为图键。
图窗管理器在一次动作结束后集中通知目录更新。批量删除先校验所有目标，再一次提交会话状态。
关闭图窗时释放窗口内容，批次结果仍由会话持有。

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
