# 代码地图

> 2026-12-25 通读代码后整理，同日改成第二版：细到每个文件和关键方法。
> 同一类东西写一个代表，不列全部方法。为什么这样设计见 [内核计划第 3 节](kernel/kernel_plan.md#3-当前架构2026-11-20-定稿)和[桌面程序计划第 3 节](gui/gui_plan.md#3-架构2026-11-27-初步定稿)；和代码不一致时以代码为准。

怎么查：想知道整体怎么串，看第 1、2 节；想找某个文件里的关键方法，看第 3～9 节；想改一样东西，直接看[第 12 节](#12-想改什么去哪里)。

## 1. 一眼看全

```text
原始文件 ─ plotlib_prep ─┐
标准宽表 ────────────────┴→ Dataloader → DataSet ──────────────────────────────┐
                                           │                                   │
          operators/（纯数组）→ compute / formula / combine / editdataset       │
                                           │ 都返回新的 DataSet                 │
                                           ▼                                   ▼
                        DataPlotter → batch / plan → FigureSpec → backends → Figures
                                           ▲                                   ▲
                                           │ translate.draw_request            │ FigureEditor（单图修改）
                                           │                                   │
  面板 ─信号→ wiring ─动作→ Session ───────┴───────────────────────────────────┘
   ▲                         │ 通知（话题，编号）
   └─ views（记录 → 表单值）─┘        plotlib_peaks 只和 wiring/peaks 交换 DataSet
```

| 包 | 职责 | 可以依赖 |
| --- | --- | --- |
| `plotlib` | 读数、计算、绘图计划、两个绘图后端 | 不认识桌面程序 |
| `plotlib_prep` | 把原始文件收集成标准宽表 | 只有 pandas |
| `plotlib_gui` | 桌面程序 | `plotlib`、`plotlib_prep`、Qt |
| `plotlib_peaks` | 寻峰与拟合的独立窗口 | `plotlib` 和桌面程序的公共控件、主题、语言 |

依赖只往下走：`panels` 不认识 `Session`，`Session` 不认识 Qt，后端不认识 `DataSet`。

## 2. 七条主要调用链

**导入**

```text
MainWindow.open_data_requested → DatasetWiring._load → Session.load → Dataloader.load_data → _to_dataset
  → 登记 DatasetEntry → 通知 datasets → Wiring._refresh_dataset_list → views.dataset_items → DataSetList.set_datasets
```

**计算**（计算、样品间、分组、高级公式、起始点窗口共用）

```text
窗口 preview_requested → AnalysisWiring._preview_compute → forms.compute_request → Session.preview_compute
窗口 create_requested  → AnalysisWiring._compute         → forms.compute_request → Session.compute_dataset
  Session._resolved    引用换成快照（点结果 → PerSampleValues，方案 → groups）
  Session._computed    登记的计算 → run_operation；公式 → run_formula；成套方法 → combine → run_formula
  _kept_schemes        能继承的分组方案换算成员号后带给子数据集
```

**数据集处理**

```text
EditDatasetDialog.apply_requested → EditDatasetWiring._apply_edit → forms.edit_step → DatasetDraft.apply
  → EditOperation.resolved（引用换快照）→ EditOperation.apply → 登记表里的库函数
保存 → EditDatasetWiring._save_edit → Session.add_edited_dataset（从底数据集重放一遍）
```

**绘图**

```text
CurvePlotForm.plot_requested → PlotWiring._plot → forms.curve_request → Session.plot
  → translate.draw_request → DataPlotter.plot → plan_batch → plan 的各步 → FigureSpec
  → DataPlotter._render → MatplotlibBackend.draw 或 PlotlyBackend.draw → collect → Figures
  → 存 Batch(recipe, drawing) → PlotWiring.show_figures → FigureWindows.show_many
```

**改图**

```text
改一张：FigureEditDialog.apply_requested → FigureEditWiring._apply_figure → forms.figure_patch
        → Session.edit_figure → FigureEditor.apply、draw → Figures.replaced → FigureWindows.update
改整批：批次表单 → FigureEditWiring._apply_batch → Session.propose_batch → _draw_recipe（重画并重放单图修改）
        没有冲突 → _install 换上；有冲突 → 弹窗确认 → commit_batch 或 cancel_batch
```

**导出**

```text
ExportDialog.plan_requested   → ExportWiring：figure_files、check_files 算出目标文件 → set_plan 预览
ExportDialog.export_requested → ExportWiring._write → Session.redrawn_batch 按配方重画 → DrawnFigure.save
数据：DataExportDialog → ExportWiring.open_data → DataSet.save
```

**工程**

```text
打开：MainWindow.open_project_requested → ProjectWiring.open → project.read_project（读、校验）
      → confirm_close（问草稿，再问工程）→ Session.prepare（画好全部批次）
      → _switch：Wiring._close_children → 三个目录 reset() → Session.replace
保存：save_project_requested → ProjectWiring.save → Session.content → project.write_project → mark_saved
```

## 3. 库：数据（`src/plotlib/`）

```text
dataset.py            数值表和列信息，所有计算、绘图的共同输入
  DataSet
    data, names, units                    (行, 列) 数组；每列的样品名、列标题
    sample_idx, channel_idx               每列的样品号；在样品里是第几列（算出来的）
    father_idx, initial_idx               来自上一级、最初数据集的第几列，没有单一来源记 -1
    column_positions                      {(样品号, 通道号): 列位置}，按编号取列都用它
    update_attributes()                   统一检查点：长度、标题一致、算通道号
    ensure_updated()                      使用前调用，列表被改过才重新检查
    columns_to_dataset(), expandata()     取列组成子数据集；左右拼接，行数不同补 NaN
    save(), save_error()                  写 CSV、XLSX；先问能不能写
  Column                                  一列的可读写视图，改标题和样品号时会检查
output_table.py       OutputTable(DataSet)：不查标题一致，只用于拼装导出
    from_dataset(), to_dataset(), dataset_error()
dataloader.py         Dataloader(columns_per_sample).load_data(path) 读标准宽表
selection.py          select(dataset, 条件…) → Selection(dataset, columns)；by() 再筛，to_dataset() 导出
group.py              分组
  Group               一套有序分组 {组名: {'num': 样品号, 样式…}}
    names, sample_ids(), options(), to_config()     读，都返回副本
    add(), set(), delete()                          改，先全部校验再改
  GroupBuilder        natural_order() 按名字自然排序；split() 自动切分
files.py              replacing() 先写临时文件再替换；file_names() 得到合法不重复的文件名
fonts.py              available_fonts()；fullest_first() 中文混数学式时选字体
errors.py, i18n.py    PlotlibError(key, values) 按当前语言显示；tr() 查文案
```

## 4. 库：计算（`src/plotlib/`）

四种计算的结果都是新的 `DataSet`。登记表是扩展点，桌面程序按它生成菜单和表单。

```text
operators/            只收数组，算法只在这里写一份
  core.py             normalize, smooth, zero, scale, derivative, integrate   逐列小算子
                      baseline, butterworth, onset / onset_details            基线、滤波、起始点
                      slice_x, resample                                       按 X 裁行、重采样
                      uniform_grid                                            不等距 X 先插值到等距网格
  peak_finding.py     peaks, peak_table, peak_details, shoulders              找峰、测量、判定过程、肩峰
  peak_fitting.py     start_peaks → fit_peaks → PeakFit                       估初值、拟合、标准误差
                      PeakModel, Background, peak_shapes()                    峰、背景、可用峰形
compute.py            逐样品套用算子
  sample_views(), group_views()           逐样品、逐组取出 SampleView，已裁掉末尾补的行
  ResultColumns, merge(), merge_groups()  自定义计算的返回值，归并回 DataSet
  OperationSpec, register_operation(), operations()     计算登记表
  run_operation(sel, 名字, x=…, **参数)   桌面程序调用的入口
  resampled_channels(), interior_gaps()   哪些通道会被插值、中间缺几行，给预览用
  points(), point_rows(), point_offsets() 把起始点一类的结果核对回源数据的行
  reduce_values(), reduce_groups()        汇总；柱状图和分组共用
formula.py            公式
  parse_formula() → Formula               只检查和编译，不碰数据；含用到的通道、变量、层
  run_formula()                           计算；用到别的样品时转 _run_layered
  _SECTIONS, formula_catalog()            函数表（加函数在这里加一行）→ FormulaFunction
  FormulaError                            带行号、框和字符位置，供界面定位
formula_layers.py     每个样品、每组、全部三层
  Curve, Members                          带 X 的曲线；一批成员的值
  LayerData                               取值、换层 each()、按次序 ordered()
  reduce_members(), common_curve(), same_x()            跨成员汇总、核对 X
combine.py            combine(), combine_formula()：成套方法先写成分层公式再算；combine_methods() 登记表
editdataset.py        改数据集
  trim_rows, delete_rows, mask_rows, crop_rows, sort_rows, drop_empty_rows              按行
  delete_channels, pick_channels, pick_samples, split_channels, set_units, rename_samples   按列
  join_samples, join_columns                                                            拼接
  TableData, to_table_data(), from_table_data(), to_table(), from_table()               和表格、剪贴板互换
  EditSpec, register_edit(), edit_operations()                                          处理登记表
  _assembled()                            全部操作最后都从这里组成新数据集
```

## 5. 库：绘图（`src/plotlib/`）

```text
plotter.py            DataPlotter：唯一入口
    plot(layers, by=…, merge_groups=…)    曲线、散点、双 Y 轴
    plot_bars(channels, x=…, series=…)    柱状图
    _render()                             逐张交给后端，中途失败时释放已画的
batch.py              一次调用分成几张图
    plan_batch()                          选成员 _split → 取数 → 共享范围 → [FigureSpec]
    plan_bars()                           汇总成一张表 → 一个 FigureSpec
plan.py               一张图的规则
    plan_figure()                         单图核心，单图修改重画也走它
    _check_layers(), _make_curve()        图层校验；一个成员 × 一个图层 → 一条曲线
    _shared_ranges(), _apply_ranges()     颜色条、散点大小在一批图之间共用范围
    sample_name(), channel_unit(), color_positions()     取名、取标题、色带位置，桌面程序也用
plot_spec.py          两头的约定，后端只认这里的类型
    LineStyle 等 8 个样式类               字段为 None 是没写；updated() 按字段叠加
    Layer, ScatterMap                     画哪两个通道、颜色和大小映射
    FigureSpec, LineSpec                  一张图、一条曲线的计划（另有 ScatterSpec、BarSpec）
    DrawnFigure                           spec, fig, axes, artists；artist() 按样品取对象，save()
    Figures                               一批图；origin 记着调用，replaced() 换一张，save() 写文件夹
    FigureRef(kind, key)                  一张图的身份
backends/
    get_backend()                         按名字取后端，用到时才导入
    matplotlib_backend.py                 MatplotlibBackend：draw → _draw_on，save，close
    plotly_backend.py                     PlotlyBackend：draw → draw_pages，add_slider
                                          PlotlyFigures.add_page_slider() → PlotlyPages
    matplotlib_styles.py, plotly_styles.py    apply_axis() 等，把样式落到图上
    bar_layout.py                         stack_bottoms() 堆叠柱的底边
style.py              check_*() 校验标准写法；translate_*() 翻成后端原生值，磅换像素
layouts.py            LAYOUTS 四种版式预设；resolve_legend(), resolve_frame() 决定叠加顺序
formatters.py         make_axes_formatter() 等，由样式生成画图后的回调
figure_editor.py      改一张图
    CurveOrigin, BarOrigin                批次画图时的记录：数据、图层、成员、共享范围
    FigurePatch                           一次修改：FigureChanges, MemberChanges, CurveChanges, BarChanges
    _UNSET 和 None                        没改 / 清除，两者不同
    FigureEditor                          apply() 校验后入队，undo(), restore(), draw(), state() 回填
    _resolve()                            重放队列；目标不在时记成 SkippedChange，不报错
html_export.py        build_fit_html() 把 Plotly 图包成随窗口缩放的网页
```

## 6. 桌面程序：不导入 Qt 的后端（`src/plotlib_gui/`）

```text
session.py            Session：程序状态的唯一主人
  状态                datasets, batches, last_curve, last_bar, 下一个编号, _candidates
  subscribe(), _notify(话题, 编号)        话题：datasets, groups, batches, entries, request
  数据集              load(), derive_dataset(), compute_dataset(), add_edited_dataset(),
                      add_result_dataset(), rename_dataset(), delete_datasets()
  只算不登记          preview_compute(), check_compute(), x_overview(), preview_onset()
  分组方案            add_scheme(), replace_groups(), rename_scheme(), delete_schemes(), delete_groups()
  批次                plot(), propose_batch(), commit_batch(), cancel_batch(), delete_batches()
  单图                figure_editor(), edit_figure(), undo_figure(), restore_figure()
  目录状态            rename_batch(), rename_figure(), remove_figures(), restore_figures()
  导出                redrawn_batch()      按配方重画一份，用完释放
  工程                content() 取出，prepare() 画好，replace() 换入，changed, mark_saved()
  内部关键            _draw_recipe()       配方 → 图，重放单图修改；改批次、导出、打开工程都用它
  写法                先算好 → 再提交 → 再通知，中途失败状态不变
project.py            工程文件 .plb 的读写，不认识 Session
  write_project(), read_project()         中间是 records.ProjectContent
  _Document 等        project.json 的结构；_encode(), _decode() 按字段类型自动转换
  _KINDS, _UPGRADES   同一处能放几种对象时的种类名；旧版本逐版升级
records.py            会话里存的东西
  DatasetEntry        id, name, dataset, schemes, source
  FileSource / DerivedSource              path / parent_id, description, compute, edits
  Batch               怎么画 recipe；目录状态 name, pages_name, entries；结果 drawing（BatchDrawing）, revision
  BatchRecipe         groups_config, requests（设置栈，最后一份生效）, figure_patches, next_layer, group_scheme
  ComputePreview, EditPreview, XOverview  给窗口看的试算结果
requests.py           界面提交的设置，全部不可修改
  CurveRequest, BarRequest                一次绘图；外观在 PlotAppearanceSettings
  ComputeRequest                          一次计算：样品、步骤、X、范围、分组快照、写法限制
  OperationStep, FormulaStep, FormulaRowsStep, CombineStep     四种计算步骤
  PointOffsets → PerSampleValues          引用 → 提交时的快照
editdataset.py        数据集工作台的草稿
  DatasetDraft        apply(), undo(), redo(), convert(), begin_table_edit(), finish_table_edit(), steps_to_save()
  EditOperation, EditTable, ConvertTable  三种步骤：登记的操作、改格子、和输出表互换
  RowsFromPoints → RowsSnapshot           引用 → 快照，同上
forms.py              表单值 ⇄ 请求：curve_request / curve_values，compute_request / compute_values，figure_patch
views.py              记录 → 界面要显示的值
  dataset_items(), group_scheme_items(), result_items()        三个目录
  compute_preview_values(), layered_check_values()             计算窗口
  figure_edit_view(), batch_edit_view()                        编辑窗口回填
  edit_draft_state(), edit_step_summary()                      工作台
  figure_title(), batch_title()                                图和批次的显示名，全程序只在这里算
translate.py          draw_request(dataset, groups, request) → 调 DataPlotter；compose_pages() 合成翻页
errors.py             DesktopError 及子类，按界面语言显示
```

## 7. 桌面程序：接线和图窗（`src/plotlib_gui/`）

每个分块是 `WiringPart` 的子类，只拿到 `Session`、主窗口和用得到的回调，互不导入。

```text
app.py                create_application() 进程准备、语言、字体；run() 建窗口和接线；install_error_hook()
wiring/__init__.py    SessionBridge       Session 的通知 → Qt 信号
                      Wiring              组装各块，决定谁先刷新
                        _refresh_dataset_list(), _refresh_group_list(), _refresh_results()
                        _confirm_drafts(), _close_children()   退出和换工程共用：问草稿，关全部窗口
wiring/common.py      WiringPart          _show_dataset(), _make_current(), _report_success(), _report_failure()
wiring/datasets.py    DatasetWiring       _load(), _collect(), _reorder(), 改名和删除
wiring/groups.py      GroupWiring         _open_workbench(), _save_scheme()；绑定数据集、方案和载入时的底稿
wiring/analysis.py    AnalysisWiring      open_compute(), _preview_compute(), _compute(), _check_layered()
wiring/editdataset.py EditDatasetWiring   open_view(), _open_edit(), _step_edit(), _save_edit(), _close_edit()
                      _Bench              一个工作台窗口：dataset_id, draft, processing, exported
wiring/plotting.py    PlotWiring          _open_plot_form(), _plot(), show_figures(), _delete_figures()
wiring/figure_edit.py FigureEditWiring    refresh(), _open_batch_editor(), _open_figure_editor(), _run_batch_action()
wiring/export.py      ExportWiring        open_data(), _write()；figure_files(), check_files() 预览和写出共用
wiring/project.py     ProjectWiring       new(), open(), save(), confirm_close()；当前文件、部分恢复、最近工程
wiring/peaks.py       PeaksWiring         open_current(), open_groups(), _register() 把结果登记成子数据集
figure_windows.py     FigureWindows       不认识 Session，按 (批次, 图键) 管图窗
                        show_many(), update(), hide(), close_many(), states(), active()
                        _evict()          可见窗口超过上限时关最早的
                      ScaledCanvas        随窗口缩放的 Matplotlib 画布；restore() 关窗时还原尺寸
web_pages.py          PageServer          用内存里的 plotlib:// 页面显示 Plotly
```

## 8. 桌面程序：面板（`src/plotlib_gui/`）

面板是被动视图，都是同一个样子：`set_*()` 填内容，`values()` 取表单值，信号报告操作。下面只写每一类的代表。

| 类别 | 代表 | 填进去、发出来的关键方法和信号 | 同类 |
| --- | --- | --- | --- |
| 主窗口 | `MainWindow`（`main_window.py`） | `set_action_enabled()`、`set_catalog_visible()`；菜单动作都是信号，如 `compute_requested` | — |
| 目录 | `DataSetList`（`panels/catalog.py`） | `set_datasets()`、`current_id()`、`set_current()`；`current_changed`、`preview_requested` | `GroupList`、`ResultTree` |
| 绘图表单 | `CurvePlotForm`（`panels/curve_plot_form.py`） | `set_datasets()`、`set_channels()`、`set_batch_view()`；`plot_requested`、`apply_requested` | `BarPlotForm` |
| 外观 | `PlotStyleButton`（`panels/plot_style_dialog.py`） | 存草稿，`open_editor()` 打开 `PlotStyleDialog` | `AppearanceForm`、`AxisForm` |
| 计算窗口 | `ComputeWindow` → `FormulaWindow` → `ComputeDialog`（`panels/compute.py`） | `set_source()`、`set_preview()`；`preview_requested`、`create_requested`；改了草稿旧试算就作废 | `CombineDialog`（样品间、分组、高级公式）、`OnsetDialog` |
| 公式编辑 | `FormulaEditor`（`panels/formula_editor.py`） | `values()`、`set_rows()`、`insert()`、`set_diagnostic()` 标出错的字符 | `formula_constants.py` 的常数菜单 |
| 数据集工作台 | `EditDatasetDialog`（`panels/editdataset.py`） | `set_preview()` 只读、`set_draft()` 草稿、`set_table()` 可编辑；`apply_requested`、`save_requested` | `_RegisteredOperationFields` 按登记表生成表单 |
| 工作表 | `EditTablePanel`（`panels/edit_table.py`） | `ReadOnlyTableModel` 按格取数；`EditTableModel` 只记改过的格子，`table_value()` 交回整表 | — |
| 编组和重排 | `GroupWorkbenchDialog`（`panels/reorder.py`） | `set_scheme()`、`set_groups()`、`has_changes()`、`confirm_discard()`；`save_scheme_requested` | `ReorderDialog` |
| 单图编辑 | `FigureEditDialog`（`panels/figure_edit.py`） | `set_view()`、`patch()` 只取改过的字段、`show_issue()` 定位出错处；`apply_requested` | `panels/figure_edit_fields.py` 的局部控件 |
| 图窗外框 | `FigureWindow`（`panels/figure_window.py`） | `set_content()`、`set_toolbar()`、`zoom_by()`；`edit_requested`、`closed` | `cascade_subwindows()` |
| 文件对话框 | `ExportDialog`（`panels/file_dialogs.py`） | `set_plan()` 显示将写的文件；`plan_requested`、`export_requested` | `ImportDialog`、`DataExportDialog`、`CollectWizard` |
| 数值预览 | `FilteredNumericPreview`（`panels/data_views.py`） | `replace()`、`select_samples()` | `DataPreview`、`_CheckFilterButton` 多选下拉 |
| 小控件 | `ChoiceField`（`panels/form_fields.py`） | `set_choices()` 找不到原值时留一条禁用项；`set_value()` | `NumberField`、`ColorField`、`GroupSchemeChoices` |
| 反馈 | `StatusStrip`、`ErrorDialog`（`panels/feedback.py`） | `show_message()`、`set_busy()`；`set_text()` | `panels/edit_dialogs.py` 的冲突确认 |

三个共用的地方：`view_types.py` 写清面板和接线之间每种字典的字段；`i18n/` 的 `ui_text()`、`ui_count()` 取文案；`theme/qt_theme.py` 的 `apply_theme()`、`FormGrid`、`make_action_button()` 管样式和布局。

## 9. 寻峰程序和预处理

```text
src/plotlib_peaks/
  analysis.py         不记状态的计算
    Settings, SampleState, Peak           共用设置；一个样品的分析状态；一个峰
    make_curve(), find(), base_curve()    整理曲线、找峰、定基线
    measure(), FitJob.run(), model_curves()     测量；拟合，可放到线程；画模型
  document.py         Document：一份数据集的分析文档，不导入 Qt
    change() 改设置, state(), measured()        按需重算，结果有缓存
    add_peak(), move_peak(), set_value()        改峰，每步可撤销；undo(), redo()
    copy_to_all(), match_numbers(), fit_job(), accept()     成批和拟合
  results.py          result() → Result：峰表、按峰汇总、曲线三种，都是 DataSet
  canvas.py           PeakCanvas.show_scene(Scene)；拖动变成信号
  panels.py           SettingsPanel, PeakTable, Overview, OutputDialog
  window.py           PeakWindow：set_dataset(), fit(), may_close()；dataset_ready 交给主程序
src/plotlib_prep/
  collector.py        list_files() → collect() → write_table()；CollectConfig 存取配置
```

## 10. 用什么认一个东西

| 对象 | 身份 | 注意 |
| --- | --- | --- |
| 数据集、批次 | 会话内的编号 | 删掉也不重用，来源说明里可能还引用着 |
| 样品 | 数据集内的样品号 | 不是样品名，名字可以重复 |
| 通道 | 样品内的第几列 | 删列以后后面的号会前移 |
| 分组方案 | **名字** | 唯一用名字当身份的，改名要通知绑定它的窗口 |
| 图 | `FigureRef` | 换分图方式后是另一张图，旧的名字和删除标记仍留着 |
| 图层 | `Layer.id`（`L1`、`L2`…） | 批次内不重用，单图修改靠它对上 |
| 图窗 | `(批次编号, 图键)` | Plotly 的「全部页」键是 `None` |

## 11. 东西活多久

| 寿命 | 有什么 | 归谁 |
| --- | --- | --- |
| 软件 | 语言、字体、错误钩子、内存网页服务；最近工程（写进用户配置） | `app.py`、`web_pages.py`、`wiring/project.py` |
| 工程 | 数据集、方案、批次配方、图名和删除标记、下一个编号 | `Session` |
| 窗口 | 图窗、对话框、各种草稿、寻峰分析 | `FigureWindows`、`wiring/`、`plotlib_peaks` |
| 一次动作 | 待确认的批次修改、正式导出时重画的图 | `Session._candidates`、`redrawn_batch()` |

几条贯穿全局的规则：

- 登记过的数据集不再改动，每次处理都得到新的一份。
- 请求、配方、记录大多不可修改，改就是换一份新的，所以旧批次不受后来改分组的影响。
- 凡是引用别的数据集的地方，提交时都换成快照，对方删掉也不影响。
- 动作失败由接线弹「…失败」；界面刷新出错走错误钩子，弹「界面出错」。

## 12. 想改什么，去哪里

| 想做的事 | 要动的地方 |
| --- | --- |
| 加一个计算 | `operators/core.py` 写算法 → `compute.py` 第七节 `register_operation` → `panels/compute.py` 的 `_OPERATIONS` 加上名字，新参数加控件 → 两份界面文案 |
| 加一个公式函数 | `formula.py` 的 `_SECTIONS` 加一行，菜单自动出现 |
| 加一种数据集处理 | `editdataset.py` 写函数，在 `_register_builtins` 登记，补说明文案 |
| 加一种成套方法 | `combine.py` 末尾 `_register`，补文案 |
| 加一个样式字段 | `plot_spec.py` 的样式类 → `style.py` 的校验和翻译 → 两个后端 → `view_types.py` 和外观表单 |
| 改图怎么分、配色规则 | `batch.py`、`plan.py`，不动后端 |
| 改某个后端画出的样子 | `backends/` 里对应的一个；标准写法不变 |
| 单图编辑多开放一项 | `figure_editor.py` 的 `FigureChanges` 和检查 → `forms.figure_patch` → `views.figure_edit_view` → `FigureEditDialog` |
| 加一个菜单动作 | `MainWindow` 加信号和动作 → 对应的 `wiring/` 分块连上 → 需要时 `Session` 加动作 |
| 加一种结果给目录显示 | `records.py` → `views.py` → `view_types.py` → `panels/catalog.py` |
| 寻峰程序多输出一种结果 | `plotlib_peaks/results.py` 的 `result()`，主程序不用改 |

测试按同样的分法放：`tests/kernel/` 对库，`tests/gui/` 对桌面程序，`tests/peaks/`、`tests/prep/` 对另外两个包；每个文件保证什么见 [`tests/README.md`](../tests/README.md)。
