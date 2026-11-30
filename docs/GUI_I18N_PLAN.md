# PlotLib GUI 文案与多语言迁移计划

## 文案放在哪里

界面文案的统一入口是 `src/plotlib_gui/i18n/`。项目为每种语言维护一份 UTF-8 JSON 文件，目前有 `messages/zh-CN.json` 和 `messages/en.json`。简体中文作为基准，其他语言的文案在仓库内逐条编写和校对。新增语言时添加对应文件，登记到 `LANGUAGES`，并按语言规则核对数量文案。

文案用稳定的语义键定位，例如 `workspace.menu.file` 在中文文件里对应「文件」，在英文文件里对应 `File`。组件调用 `ui_text("workspace.menu.file")` 获取当前语言的内容。应用启动时加载所选语言，缺失的条目回退到简体中文。文件选择器和颜色选择器的应用标题、文件过滤器名称也从文案库读取。选择器内置控件的文案由系统或 Qt 提供。

## 文案规则

- 统一收录菜单、按钮、标题、表头、占位文本、工具提示、无障碍名称和界面生成的状态提示。含数量、文件名或时间的提示按完整句式收录，用命名占位符传入数据。对于需要单复数区分的语言，在相应语言文件中分别维护完整句式。 [微软本地化概览](https://learn.microsoft.com/en-us/globalization/methodology/software-internationalization)
- 「取消」「关闭」等同义同用途的文字共用一条，「自动」「默认」「无标题」按控件语义使用各自的条目。菜单动词和对话框按钮使用与操作一致的短语。 [GNOME 界面文案指南](https://teams.pages.gitlab.gnome.org/Websites/developer.gnome.org-hig/guidelines/writing-style.html)
- 文件名、样品名、组名、通道单位和底层错误原文作为数据传入，保留内容。下拉框的显示标签可翻译，`scatter`、`matplotlib`、`png` 等载荷值及文件后缀保持原值。将用户可输入的 `{name}`、`{y:.2f}` 格式示例视为字面文本，和文案的格式化占位符分开处理。
- 每次迁移一个组件，逐项复核原中文与同一操作的信号参数。先用中文检查原布局，再用英文和加长的伪本地化文字检查遮挡、换行和截断。三个目录页签保持等宽，中文为 80 px。其他语言的等宽尺寸在首次对照时验证。 [微软伪本地化指南](https://learn.microsoft.com/en-us/globalization/internationalization/pseudolocalization)

## 逐组件实施顺序

| 顺序 | 组件 | 优先收录和验收 |
|---|---|---|
| 1 | `MainWindow` | 窗口与菜单、目录页签、工程路径选择。先确定共享操作词，跑通中文回退和英文目录。 |
| 2 | `StatusStrip` | 就绪、忙碌、完成、错误、数据计数及详情入口。验证窄窗口状态仍能读懂。 |
| 3 | `ImportDialog` | 文件类型筛选、路径与每样品列数、取消和导入。核对文件类型与信号载荷。 |
| 4 | `DataSetList`、`SampleTable` | 分别迁移空目录说明和元数据表头，保留名称和样品编号。 |
| 5 | `GroupList` | 迁移操作、空态、样品编号摘要和样式说明，检查自绘行的文字宽度。 |
| 6 | `GroupEditorDialog`、`ColorField` | 先迁移分组编辑器，再迁移通用选色按钮。复核默认、自定义值和重置。 |
| 7 | `LayerList`、`CurvePlotForm` | 先迁移图层和缺失通道提示，再迁移分图、后端、图例及颜色条。复核三态标题。 |
| 8 | `FigureWindow`、`ResultTree` | 先迁移窗口按钮及无障碍名称，再迁移批次状态、菜单和计数。检验图形与批次键。 |
| 9 | `ChannelOrder`、`BarSeriesStyles`、`BarPlotForm` | 依次迁移通道操作、系列样式和柱状图表单。复核系列键类型和通道顺序。 |
| 10 | `AppearanceForm`、`AxisForm`、`PlotStyleDialog` | 依次迁移外观、单轴和共用对话框的字段与提示。检验后端限制和草稿行为。 |
| 11 | `DataPreview` | 筛选、空态、计数和访问名称。验证单位、缺失值及长表头。 |
| 12 | `ExportDialog`、`ErrorDialog` | 分别迁移格式标签、文件和目录选择、按钮与复制反馈。验证导出参数和复制原文。 |
| 13 | 组件画廊和总预览脚本 | 将演示提示和预览说明同样收录。用总预览核对每个组件的中文、英文和紧凑布局。 |

每批保留可运行的单组件画廊，并更新 `_preview_all_windows.py` 覆盖新增的可见状态。验收检查文案键查找、各语言的键与占位符、中文回退、英文长文案以及原有操作信号。发布前核对语言文件随安装包分发，并验证安装后的应用能读取这些文件。

## 启动与预览

- `plotlib-gui` 默认启动简体中文界面。使用 `plotlib-gui --language en` 启动英文界面，模块入口 `python -m plotlib_gui` 接受相同参数。
- `python -m plotlib_gui.panels.gallery --state curve-scatter --language en` 可单独预览英文散点设置。
- `python -m plotlib_gui._preview_all_windows --language en --compact` 在最小工作台尺寸生成英文总预览。省略 `--compact` 可检查正常尺寸，省略 `--language en` 可检查中文。预览输出目录带相应后缀。
