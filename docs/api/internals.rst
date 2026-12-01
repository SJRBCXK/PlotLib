内部结构（给开发者）
====================

本页介绍内核和桌面程序的分层。公开签名与调用约定见 :doc:`reference`。
下方源码参考保留内部实现说明，公开对象的搜索索引来自 API 参考。

内核数据流
----------

``dataloader`` 负责文件读取，``dataset`` 定义按样品和通道访问的容器与列视图，
``processor`` 和 ``group`` 提供选择、计算和分组。

``plotter`` 用 ``plan`` 将数据与请求转为 ``FigureSpec``。Matplotlib 和 Plotly 后端
读取同一组规格，返回 ``DrawnFigure``。``layouts`` 提供版式默认值，``style`` 与
``backends/*_styles.py`` 将公共样式应用到原生对象，``formatters`` 提供回调工厂。
``html_export`` 把 Plotly Figure 放入固定尺寸的网页外壳。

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
     - 连接界面动作，更新目录、反馈和桌面图窗。
   * - ``session``、``requests``、``records``
     - 管理数据、绘图请求和批次。会话不依赖 Qt。
   * - ``forms``、``views``、``translate``、``view_types``
     - 转换界面值、绘图请求和显示数据，记录其字段结构。
   * - ``i18n``、``theme``
     - 加载语言、Qt 样式、字体和图标资源。

组件画廊与整窗预览在 ``gui_preview/``，实验脚本在 ``scripts/``，Qt 预处理工具在
``tools/``。测试按 ``tests/kernel/``、``tests/gui/`` 和 ``tests/tools/`` 组织。

plan：绘图规则
--------------

.. automodule:: plotlib.plan
   :members:
   :private-members:
   :no-index:

``plot_spec``：绘图约定
-----------------------

.. automodule:: plotlib.plot_spec
   :members:
   :no-index:

layouts：版式预设
-----------------

.. automodule:: plotlib.layouts
   :members:
   :no-index:

style：翻译层
-------------

.. automodule:: plotlib.style
   :members:
   :no-index:

backends：后端
--------------

.. automodule:: plotlib.backends
   :members:
   :no-index:

.. automodule:: plotlib.backends.matplotlib_backend
   :members:
   :private-members:
   :no-index:

.. automodule:: plotlib.backends.matplotlib_styles
   :members:
   :no-index:

.. automodule:: plotlib.backends.plotly_backend
   :members:
   :private-members:
   :no-index:

.. automodule:: plotlib.backends.plotly_styles
   :members:
   :no-index:
