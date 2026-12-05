# PlotLib GUI 前端视觉精修指导文档（2026-12-03）

> 2026-12-03 · 第三方视觉精修指导（基于用户实机截图提出的两类共性问题，逐一排查全库前端源码后形成的**全应用统一整改指令**）。
>
> 审阅与修改范围覆盖 [`src/plotlib_gui/theme/plotlib.qss`](../../../src/plotlib_gui/theme/plotlib.qss)、[`src/plotlib_gui/theme/qt_theme.py`](../../../src/plotlib_gui/theme/qt_theme.py)、[`src/plotlib_gui/main_window.py`](../../../src/plotlib_gui/main_window.py) 及 [`src/plotlib_gui/panels/`](../../../src/plotlib_gui/panels/) 下相关界面模块。本文严格延续 [`docs/gui/gui_design_prompt.txt`](../../gui/gui_design_prompt.txt)、[`docs/gui/gui_plan.md`](../../gui/gui_plan.md#351-前端样式与组件规范) 与 [`CLAUDE.md`](../../../CLAUDE.md#6-桌面程序前端主窗口组件样式文案) 的设计体系：
>
> - 保持 **Minimalist Flat + Corporate Clean** 基调（全界面 0 px 直角、无阴影、无渐变、无位移动画、8 px 间距网格）；
> - **不改动**任何组件的公开信号、方法签名、`view_types.py` 数据契约与 `i18n` 键值语义；
> - 悬停、聚焦、禁用、只读与键盘 Tab / 方向键导航保持完整可用；
> - 前端回复归档至本目录 `2026-12-03_GUI_refine_gpt_reply.md`。
>
> 注：本文按精修条目顺延编号（`R1`、`R2`…），后续如有新的页面精修继续按同格式追加。

---

## 一、精修总览（全应用共性根治）

经对照用户截图与实测复现排查全部前端源码，整理出以下七项精修与重构条目（**R1～R7 全部已交付并通过复验**；R6 仅余第 4 步旧组件清理按既有协作节奏收口）：

| 编号 | 覆盖范围 | 根因诊断 | 全应用统一目标 |
| --- | --- | --- | --- |
| **R1** | **全应用所有表单与行内按钮行**（8 个面板文件 + [`theme/qt_theme.py`](../../../src/plotlib_gui/theme/qt_theme.py) + [`theme/plotlib.qss`](../../../src/plotlib_gui/theme/plotlib.qss)） | 1. 实测 Qt 6 `QFormLayout` 会把标签固定按单行首行顶排，**即使设 `setLabelAlignment(AlignBottom)` 标签底边仍悬空高于输入框底边约 10 px**；<br>2. 各面板标签字号不统一：`collect.py` 用 `make_label(..., "label")`（13 px / 500），其余 6 个面板传纯字符串或裸 `QLabel`（16 px / 400）；<br>3. `collect.py` 中「输入目录」独自竖排在上方，与下方左置标签割裂；<br>4. 全应用 8 处「输入框 + 行内按钮/连接词」的 `QHBoxLayout` 均未设 `AlignBottom`，且按钮与输入框高度不匹配。 | 在 `qt_theme.py` 提供统一的底边对齐表单网格工具（基于 `QGridLayout`），全应用所有表单标签统一采用 `role="label"`（13 px / 500）且底边与对应输入控件 2 px 底线像素级对齐；全部行内按钮（`浏览…`、`…`、`添加`、`分组`）与范围连接词 `至` 统一 `AlignBottom` 且行内按钮与输入框等高（约 32 px）。（✅ 已复验） |
| **R2** | **全应用所有表单输入控件**（`QLineEdit`、`QComboBox`、`ChoiceField`、`NumberField`、`IntegerField`、`QSpinBox`、`ColorField`）<br>[`theme/plotlib.qss`](../../../src/plotlib_gui/theme/plotlib.qss) · [`theme/qt_theme.py`](../../../src/plotlib_gui/theme/qt_theme.py) | 1. 输入框背景 `transparent`（透出 `#F8FAFC`）、文字继承 `#0F172A` 黑色与 16 px 界面正文无衬线字体，与静态标题/标签缺乏一眼区分度；<br>2. `QLineEdit` / `QComboBox` 全局 `padding: 12px 0` 导致文字悬空距底线过远，而 `QSpinBox` 是 `padding: 6px 4px`（左缩进多 4 px、高度差 3 px），部分弹窗单独覆盖 `padding: 6px 0` 进一步造成全应用割裂。 | 统一赋予冷灰蓝微沉底纹（常态 `#F1F5F9` / 悬停 `#E9EFF6` / 聚焦 `#EFF6FF`）、深企业蓝墨水文字（`#1E3A8A`）与 14 px 等宽技术字体（`Menlo`/`Consolas` + 思源黑体中文回退）；统一将底部内边距压紧至 `3px`、左内边距统一 `8px`、控件总高统一至 `32px`，所有输入控件同高、左齐、贴底。（✅ 已复验） |
| **R3** | **「视图 → 层叠窗口」图窗尺寸越界与标题栏遮挡**<br>[`panels/figure_window.py`](../../../src/plotlib_gui/panels/figure_window.py) · [`main_window.py`](../../../src/plotlib_gui/main_window.py) · [`tests/gui/test_gui_panels.py`](../../../tests/gui/test_gui_panels.py) | `main_window.py` 直接绑定 Qt 原生 `QMdiArea.cascadeSubWindows()`，Qt 内部会强制把子窗口重置为 `sizeHint()` 且不裁剪至绘图区视口（300 DPI 图窗 `sizeHint` 高达 `2404×1879`，连 100 DPI 的 `804×679` 也超出 `872×604` 视口），同时因无边框自绘标题栏使 Qt 默认纵向步距仅 `20px`，遮挡了 36 px 标题栏的一半。 | 在前端 `panels/figure_window.py` 实现 `cascade_subwindows(area)` 并在 `main_window.py` 替换原生调用：按当前绘图区视口按比例计算统一层叠尺寸并做硬边界裁剪（绝不超出视口）、纵向步距对齐自绘标题栏（`38–40px`）完整露出每张图的标题栏、超界自动折回下一叠，并补自动化回归测试。（✅ 已复验） |
| **R4** | **错误详情弹窗、确认通知弹窗与状态通知条的文字与排版精修**<br>[`panels/feedback.py`](../../../src/plotlib_gui/panels/feedback.py) · [`panels/catalog.py`](../../../src/plotlib_gui/panels/catalog.py) · [`theme/plotlib.qss`](../../../src/plotlib_gui/theme/plotlib.qss) · [`i18n/messages/*.json`](../../../src/plotlib_gui/i18n/messages/) | 1. `ErrorDialog` 把人类可读错误摘要和 Python 调用栈全塞进一个未设等宽字体的 `QPlainTextEdit`，零层次、行距挤、`~~~^^` 指示符全错位、默认焦点框套满整块区域且缺 8 px 滚动条；<br>2. `QMessageBox`（删除确认、覆盖确认）完全无主题 QSS，继承了 16×32 px 巨型展示按钮且「删除 / 取消」同为蓝框蓝字主次不分、正文无主副层次；<br>3. `StatusStrip` 在报错/成功时底色与顶边不变、扁平缺乏识别度，「查看详情…」与右侧摘要紧贴无分隔线。 | 为 `ErrorDialog` 建立「顶部暗红竖条摘要卡 + 下方 13 px 等宽 1.45× 行高轻量语义着色完整日志（保持 `toPlainText()` 原文不变兼容所有测试）」两段式结构；为 `QMessageBox` 补齐主题边框、主副文案层级与 `variant="danger"` 危险按钮样式；为 `StatusStrip` 按 `info/success/error` 施加克制语义底纹、顶边与分隔线。（✅ 已复验） |
| **R5** | **数据预览双行表头（样品名 / 单位分行）与多选勾选筛选**<br>[`panels/data_views.py`](../../../src/plotlib_gui/panels/data_views.py) · [`theme/plotlib.qss`](../../../src/plotlib_gui/theme/plotlib.qss) · [`i18n/messages/*.json`](../../../src/plotlib_gui/i18n/messages/) · [`gui_preview/_preview_all_windows.py`](../../../gui_preview/_preview_all_windows.py) | 1. `DataPreview` 当前使用单行表头 `样品名 · 单位`，真实长样品名（如 `AI_100uA_1h-rev-ne...`）直接把后半段通道单位彻底挤掉，相邻 5 列看起来完全一样；<br>2. 顶部「样品 / 通道」为单选下拉，只能看「全部」或「单个」，无法同时勾选对比多个样品或多个指定通道。 | 不改动后端 `PreviewColumnItem`（已带 `sample_name`、`unit`）：将水平表头改为每列独立的两行结构（上行样品名、下行单位，各自独立省略）+ 跨样品首列微强化左边界竖线；将「样品 / 通道」升级为带 `全选 / 清空 / 反选`、点击不关闭、实时刷新的多选勾选下拉控件。（✅ 已复验） |
| **R6** | **编组目录栏大改版与「统一编组工作台」架构重构**<br>[`panels/catalog.py`](../../../src/plotlib_gui/panels/catalog.py) · [`panels/reorder.py`](../../../src/plotlib_gui/panels/reorder.py) · [`panels/form_fields.py`](../../../src/plotlib_gui/panels/form_fields.py) · [`panels/group_editor.py`](../../../src/plotlib_gui/panels/group_editor.py) · [`wiring.py`](../../../src/plotlib_gui/wiring.py) · [`session.py`](../../../src/plotlib_gui/session.py) | 1. `GroupList` 顶部留有占空间的「编辑… / 删除」两按钮、缺右键菜单、缺快速新建入口、且遗漏 8 px 定制滚动条；<br>2. 现有 `GroupEditorDialog` 与 `GroupCreateDialog` 两套工具割裂；<br>3. 首轮交付实机验收发现 5 项视觉与交互细节（`R6-P1～P5`）。 | 目录栏重构 + 统一编组工作台（含后端 `replace_groups` 原子同步与唯一工作台接线）及 `R6-P1～P5` 精修均已交付并通过复验；可按协作线程进入第 4 步旧组件清理。（✅ 已复验） |
| **R7** | **目录树分支箭头、图窗状态标记及全应用低分图标的矢量 / 高分重绘**<br>[`panels/catalog.py`](../../../src/plotlib_gui/panels/catalog.py) · [`panels/figure_window.py`](../../../src/plotlib_gui/panels/figure_window.py) · [`panels/form_fields.py`](../../../src/plotlib_gui/panels/form_fields.py) · [`theme/qt_theme.py`](../../../src/plotlib_gui/theme/qt_theme.py) · [`theme/plotlib.qss`](../../../src/plotlib_gui/theme/plotlib.qss) · [`pyproject.toml`](../../../pyproject.toml) | 1. 现有 `chevron-*.xpm`（`11×6`）与 `check-mark.xpm`（`11×9`）均为 **1-bit、1× 低分辨率无抗锯齿位图**，在 Windows 125% / 150% / 200% DPI 缩放屏上直接拉伸出明显锯齿发虚；<br>2. `ResultTree._window_indicator`（以及 `_window_icon`、`style_icon`）使用单倍率 1× `QPixmap`（无 `devicePixelRatio`）+ `1.5px` 半像素圆/斜角笔刷，导致实机里图形目录的窗口状态方块发糊且呈圆角（违背 0 px 直角规范）；<br>3. 目录树分支列缺少底部行分隔线，导致每行底线在左端断开。 | `_CatalogTree` 重写 `drawBranches()` 按实机 DPI 矢量直绘锐利折线箭头并贯通底部分隔线；新增 `render_hidpi_icon()` 多倍率（1×/2×/3×）像素对齐 0 px 直角重绘 `_window_indicator`、`_window_icon` 与 `style_icon`；彻底淘汰全部 1-bit `.xpm`，改用 3× 抗锯齿 PNG 替换 QSS 勾号与下拉/步进箭头（已实测本机 PySide6 不含 Qt SVG 图像插件，不可在 QSS 中直接引用 `.svg`）。（✅ 已复验） |

---

## 二、逐项源码定位与明确修改指导

### R1 · 全应用表单标签、行内按钮与输入框底边统一对齐

#### 1. Qt 6 布局行为实测结论（务必避坑）

在本仓库 Python + PySide6 环境离屏实测验证：

- **`QFormLayout.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom)` 无效**：`QFormLayout` 仍将 13 px 标签限制在行顶区域（实测 `label.bottom = 32`，对应 `QLineEdit.bottom = 42`，悬空 10 px）；
- 若仅靠把 `QLabel` 垂直策略改为 `Expanding` 强行拉伸，在带多余垂直空间的容器里标签会抢占纵向拉伸空间；
- **可靠方案**：使用 `QGridLayout`，列 0 放标签并传 `Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom`，列 1 放控件或子布局并传 `AlignBottom`（且外层保留 `addStretch()`）。实测 `QLabel`、`QLineEdit`、`QComboBox`、`QSpinBox`、`QPushButton` 的 `geometry().bottom()` **误差严格为 0 px**，且不抢占垂直空间。

#### 2. 在 [`src/plotlib_gui/theme/qt_theme.py`](../../../src/plotlib_gui/theme/qt_theme.py) 新增通用对齐表单辅助工具

为避免在 8 个面板中重复手写大量 `QGridLayout` 样板代码，在 `qt_theme.py` 新增一组轻量通用辅助函数（或 `FormGrid(QGridLayout)` 小封装，仅前端内部复用，不影响任何对外接口）：

```python
class FormGrid(QGridLayout):
    """两列左对齐、标签与控件底边严格平齐的表单网格。"""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        horizontal_spacing: int = 12,
        vertical_spacing: int = 8,
    ):
        super().__init__(parent)
        self.setContentsMargins(0, 0, 0, 0)
        self.setHorizontalSpacing(horizontal_spacing)
        self.setVerticalSpacing(vertical_spacing)
        self.setColumnStretch(0, 0)
        self.setColumnStretch(1, 1)

    def add_row(
        self,
        label: str | QLabel | None,
        field: QWidget | QLayout,
        *,
        stretch_field: bool = True,
    ) -> QLabel | None:
        row = self.rowCount()
        label_widget: QLabel | None = None
        if isinstance(label, str) and label:
            label_widget = make_label(label, "label")
        elif isinstance(label, QLabel):
            label_widget = label
            if not label_widget.property("role"):
                label_widget.setProperty("role", "label")
        if label_widget is not None:
            if isinstance(field, QWidget):
                label_widget.setBuddy(field)
            self.addWidget(label_widget, row, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom)

        if isinstance(field, QWidget):
            align = Qt.AlignmentFlag.AlignBottom if stretch_field else (
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom
            )
            self.addWidget(field, row, 1, align)
        else:
            self.addLayout(field, row, 1)
        return label_widget

    def add_span(self, widget: QWidget):
        """跨两列放置小节标题、复选框或提示文字。"""
        self.addWidget(widget, self.rowCount(), 0, 1, 2)
```

> **实现注意**：
>
> 1. 当 `label` 为 `""` 或 `None` 时（如条件显隐的自定义图例标题 `self._legend_title`、颜色条标题 `self._title`、状态提示 `self._group_status`），第 0 列不插入空 `QLabel`，确保控件隐藏时整行高度自动归零，不留空隙；
> 2. 若 2× 截图复核发现 `QLabel[role="label"]` 因字体降部（descent）在视觉上比输入框 2 px 底线低/高 1–2 px，在 `plotlib.qss` 里统一对 `QLabel[role="label"]` 设 `padding-bottom: 1px;` 或 `2px;` 一次性校准全应用所有表单标签，不要在单个面板里写硬编码高度。

#### 3. 统一行内按钮高度与底边对齐（[`theme/plotlib.qss`](../../../src/plotlib_gui/theme/plotlib.qss)）

- 统一紧凑按钮与浏览按钮高度，使其与 R2 新输入控件（总高 ~32 px）一致：

  ```css
  QPushButton[density="compact"] {
      padding: 4px 10px;
      font-size: 14px;
      min-height: 20px;
  }

  QPushButton[role="browseButton"] {
      padding: 4px 12px;
      font-size: 14px;
      min-height: 20px;
  }
  ```

  （`20px + 4*2 padding + 2*2 border = 32px`，与 32 px 输入框上下沿平齐；配合布局内 `Qt.AlignmentFlag.AlignBottom`，底边误差严格为 0 px。）
- 所有和输入控件并排的水平行（`QHBoxLayout`），所有成员控件均显式传 `Qt.AlignmentFlag.AlignBottom`。

#### 4. 全应用 8 个面板逐文件对齐改造清单

1. **[`panels/collect.py`](../../../src/plotlib_gui/panels/collect.py)（`CollectWizard`）**
   - **`_source_panel()`（L79-L107）**：
     - 取消上方单独的 `folder_label` + 下方 `options = QFormLayout()` 两段结构，全部合并进一个 `FormGrid(horizontal_spacing=12, vertical_spacing=12)`；
     - 第 0 行：`输入目录` + `folder = QHBoxLayout()`（`self._folder` `stretch=1, AlignBottom` + `browse` `role="browseButton", AlignBottom`）；
     - 第 1 行：`文件类型` + `self._file_type`（`stretch_field=False`，统一固定宽如 `setFixedWidth(160)`）；
     - 第 2 行：`跳过开头行数` + `self._skip`（`stretch_field=False`，同宽 `setFixedWidth(160)`），消除原 `CSV` 短、`0` 长的错落感；
     - 左右分栏伸缩比（L48-L49）由 `5 : 6` 微调为 `6 : 6`，保障「输入目录」左置后长路径仍宽敞可读；
     - 路径变化时同步 `self._folder.setToolTip(plain_tooltip(self._folder.text()))` 与 `self._output.setToolTip(plain_tooltip(self._output.text()))`。
   - **`_output_panel()`（L142-L153）**：
     - `browse.setProperty("role", "browseButton")`；
     - `location.addWidget(self._output, 1, Qt.AlignmentFlag.AlignBottom)`；
     - `location.addWidget(browse, 0, Qt.AlignmentFlag.AlignBottom)`。

2. **[`panels/file_dialogs.py`](../../../src/plotlib_gui/panels/file_dialogs.py)（`ImportDialog`、`ExportDialog`）**
   - **`ImportDialog`（L40-L68）**：
     - `path_row`：`self._path`（`1, AlignBottom`）+ `browse`（`0, AlignBottom`）；
     - `form = QFormLayout()` 替换为 `FormGrid(horizontal_spacing=16, vertical_spacing=12)`，`文件`、`每个样品占列数` 均走 `add_row(...)`（统一 13 px `role="label"` + 贴底），`hint` 走 `add_span(hint)`；`self._columns` 保持 `setFixedWidth(112)`、`stretch_field=False`。
   - **`ExportDialog`（L138-L166）**：
     - `path_row`：`self._path`（`1, AlignBottom`）+ `browse`（`0, AlignBottom`）；
     - `form = QFormLayout()` 替换为 `FormGrid(horizontal_spacing=16, vertical_spacing=12)`，保留 `self._path_label` 引用（以 `make_label(ui_text("export.file"), "label")` 传入 `add_row` 供 `_refresh_scope()` 动态改文案），`self._dpi` 保持 `setFixedWidth(112)`、`stretch_field=False`。

3. **[`panels/group_editor.py`](../../../src/plotlib_gui/panels/group_editor.py)（`GroupEditorDialog`）**
   - **`name_row`（L64-L71）**：`name_label = make_label(ui_text("group_editor.name"), "label")`，`name_row.addWidget(name_label, 0, Qt.AlignmentFlag.AlignBottom)`、`name_row.addWidget(self._name, 1, Qt.AlignmentFlag.AlignBottom)`；
   - **`color_layout`（L105-L115）**：`color_layout.addWidget(self._styles["color"], 1, Qt.AlignmentFlag.AlignBottom)`、`color_layout.addWidget(color_button, 0, Qt.AlignmentFlag.AlignBottom)`；
   - **`style_form`（L117-L125）**：`QFormLayout()` 替换为 `FormGrid(horizontal_spacing=12, vertical_spacing=8)`，4 行样式统一走 `add_row(...)`。

4. **[`panels/curve_plot_form.py`](../../../src/plotlib_gui/panels/curve_plot_form.py)（`_LayerEditor`、`_ColorbarFields`、`CurvePlotForm`）**
   - **`_LayerEditor`（L80-L123）**：
     - `axes`、`y_axes`、`mapping_form` 均替换为 `FormGrid(horizontal_spacing=8, vertical_spacing=8)`（`self._neg_x` / `self._neg_y` 走 `add_span`）；
     - `size_range`（L109-L113）：`self._small`（`1, AlignBottom`）、`make_label(ui_text("common.to"), "label")`（`0, AlignBottom`）、`self._large`（`1, AlignBottom`）。
   - **`_ColorbarFields`（L378-L399）**：
     - `limits`（L378-L382）：`self._lower`、`make_label(ui_text("common.to"), "label")`、`self._upper` 均 `AlignBottom`；
     - `form` 替换为 `FormGrid(self, horizontal_spacing=12, vertical_spacing=8)`，条件显隐的 `self._title` 用 `form.add_row(None, self._title)`。
   - **`CurvePlotForm`（L458-L492）**：
     - `dataset_form`、`backend_form`、`plot_options` 均替换为 `FormGrid`；
     - `backend_controls`（L461-L464）：`self._backend`（`1, AlignBottom`）与 `self._accumulate`（`0, AlignBottom`；确保复选框文字基线与下拉框底线视觉齐平）；
     - `plot_options` 中 `self._merge_groups` 走 `add_span`，`self._group_status` 与 `self._legend_title` 走 `add_row(None, ...)`。

5. **[`panels/bar_plot_form.py`](../../../src/plotlib_gui/panels/bar_plot_form.py)（`ChannelOrder`、`BarSeriesStyles`、`BarPlotForm`）**
   - **`ChannelOrder`（L61-L64）**：`pick.addWidget(self._picker, 1, Qt.AlignmentFlag.AlignBottom)`、`pick.addWidget(self._add, 0, Qt.AlignmentFlag.AlignBottom)`；
   - **`BarSeriesStyles`（L208-L243）**：`heading`、`bars`、`errors` 均替换为 `FormGrid(horizontal_spacing=12, vertical_spacing=8)`（小节标题走 `add_span`）；
   - **`BarPlotForm`（L371-L413）**：`dataset_form`、`backend_form`、`settings` 均替换为 `FormGrid`（小节标题与 `self._hint` 走 `add_span`，`self._legend_title` 走 `add_row(None, ...)`）。

6. **[`panels/plot_style_dialog.py`](../../../src/plotlib_gui/panels/plot_style_dialog.py)（`AppearanceForm`、`AxisForm`）**
   - **`AppearanceForm._add_page()`（L196-L209）**：每栏 `QFormLayout` 替换为 `FormGrid(horizontal_spacing=12, vertical_spacing=8)`（小节标题走 `add_span`），并在外层每栏下方加 `addStretch()`（防止行数较少页纵向拉散各行间距！）；
   - **`AxisForm`（L249-L273）**：
     - `limits`（L249-L253）：`self._lower`、`make_label(ui_text("common.to"), "label")`、`self._upper` 均 `AlignBottom`；
     - `form` 替换为 `FormGrid(horizontal_spacing=16, vertical_spacing=8)`。

7. **[`panels/data_views.py`](../../../src/plotlib_gui/panels/data_views.py)（`DataPreview`）**
   - 顶部筛选行（L131-L140）：`samples`、`channels` 两个 `QFormLayout` 替换为 `FormGrid(horizontal_spacing=12)`（或直接用单行 `QHBoxLayout` + 两个 `make_label(..., "label")` 均 `AlignBottom`），确保「样品」「通道」标签与筛选下拉框底边平齐。

8. **[`panels/reorder.py`](../../../src/plotlib_gui/panels/reorder.py)（`ReorderDialog`、`GroupCreateDialog`）**
   - 分组工具行 `controls`（L195-L210）：
     - `controls.addWidget(self._mode, 0, Qt.AlignmentFlag.AlignBottom)`；
     - `controls.addWidget(self._amount, 0, Qt.AlignmentFlag.AlignBottom)`；
     - `controls.addWidget(self._apply_grouping, 0, Qt.AlignmentFlag.AlignBottom)`；
     - 消除下拉框、数字步进框、`分组` 按钮三者底边参差不齐的问题。

---

### R2 · 全应用表单输入控件统一视觉升级（底纹、字体、颜色与贴底间距）

#### 1. 现状与源码根因

- **输入内容与界面骨架无区分度**（[`plotlib.qss` L6-L9](../../../src/plotlib_gui/theme/plotlib.qss#L6-L9)、[`L626-L632`](../../../src/plotlib_gui/theme/plotlib.qss#L626-L632)、[`L727-L753`](../../../src/plotlib_gui/theme/plotlib.qss#L727-L753)）：
  - `QLineEdit`、`QComboBox`、`QSpinBox`、`ColorField` 均为 `background-color: transparent`（直接透出 `#F8FAFC` 卡片底），文字继承 `#0F172A` 黑色与 16 px 界面正文无衬线字体；
  - 填好的路径、参数、下拉选项与静态标题/标签几乎同色同字体，第一眼分辨不出哪里是可编辑输入值。
- **文字与底边间距过大且控件间不统一**：
  - `QLineEdit` / `QComboBox` 默认 `padding: 12px 0`（底距 12 px、左距 0 px，总高 ~48 px）；
  - `QSpinBox` 为 `padding: 6px 4px`（底距 6 px、左距 **4 px**，总高 ~35 px）；
  - `curvePlotForm` / `barPlotForm` / `plotStyleDialog` 在 L775-L781 单独写了 `padding: 6px 0`，漏掉了 `collectWizard`、`ImportDialog`、`ExportDialog`、`GroupEditorDialog`、`DataPreview`、`ReorderDialog`。

#### 2. 全应用统一输入视觉规范（Minimalist Flat + Corporate Clean）

| 视觉属性 | 精确取值 | 设计理由 |
| --- | --- | --- |
| **输入字体** | `"SF Mono", "Menlo", "Cascadia Mono", "Consolas", "Source Han Sans SC", "Source Han Sans CN", "Microsoft YaHei UI", monospace` | 界面骨架保留无衬线比例字（Inter + 思源黑体），输入内容统一用**等宽技术字**（Windows 本机已验证存在 `Menlo`、`Consolas` 与 `Source Han Sans CN`）：路径中的 `/ \ : .` 与 `0/O`、`1/l/I` 清晰可辨，数值天然等宽对齐；中文输入自动平滑回退思源黑体。 |
| **输入字号** | `14px` | 搭配 13 px 表单标签与 14 px 数据表，层次精准且长路径单行多显示约 15% 字符。 |
| **常态底纹** | `#F1F5F9` | 直接复用色板浅蓝灰，在 `#F8FAFC` 面板表面形成克制的「微沉输入槽」，0 px 直角无外框，完全契合 Minimalist Flat 以纯色块建层级的理念。 |
| **悬停态** | 背景 `#E9EFF6` + 底线 `2px solid #475569` | 鼠标移入即刻提示可交互。 |
| **聚焦态** | 背景 `#EFF6FF` + 底线 `2px solid #3B82F6` | 与激活图窗标题栏 `#E9EFFB` 同色系，当前编辑槽位一眼锁定。 |
| **输入文字色** | `#1E3A8A`（深企业蓝墨水） | 相对 `#F1F5F9` 对比度 ~9.6:1、相对 `#EFF6FF` ~9.3:1（超 WCAG AAA）；与 `#0F172A` 黑色标签形成鲜明「骨架 vs 数值」区分，同时比 `#1E40AF` 主按钮更沉稳耐看、不抢主操作权重。 |
| **占位符色** | `#94A3B8`（通过 `qt_theme.py` `QPalette.ColorRole.PlaceholderText` 设置） | 与已填值的 `#1E3A8A` 明确区分，避免「默认 / 自动」占位提示误看成已填内容。 |
| **禁用态** | 背景 `#F1F5F9` / 文字 `#64748B` / 底线 `2px solid #E5E7EB` | 清晰降权表示不可用。 |
| **只读态（`QLineEdit:read-only`）** | 背景 `#F1F5F9` / 文字 `#64748B` / 底线 `1px solid #CBD5E1` | 如编辑分组时的只读组名框，一眼区分不可修改。 |
| **统一几何（贴底 + 同高）** | 左内边距统一 `8px`、底内边距压紧至 `3px`（`QSpinBox` `2px` 补偿内部框高），总高统一为 **32 px** | 文字稳稳“坐”在 2 px 底线上方，不悬空、不裁切 `g/y/p` 降部，所有输入控件左起线和总高完全齐平。 |

#### 3. 明确 QSS 与主题代码修改指令

1. **统一 `QLineEdit` 与 `QComboBox`（[`plotlib.qss` L727-L781](../../../src/plotlib_gui/theme/plotlib.qss#L727-L781)）**：
   - 删除原 L775-L781 针对部分弹窗的旧 `padding: 6px 0` 特殊覆盖，统一改为全局规则：

   ```css
   QLineEdit, QComboBox {
       background-color: #f1f5f9;
       color: #1e3a8a;
       font-family: "SF Mono", "Menlo", "Cascadia Mono", "Consolas",
                    "Source Han Sans SC", "Source Han Sans CN", "Microsoft YaHei UI", monospace;
       font-size: 14px;
       border: 0;
       border-bottom: 2px solid #64748b;
       border-radius: 0;
       padding: 5px 8px 3px 8px;
       min-height: 22px;
       selection-background-color: #1e40af;
       selection-color: #ffffff;
   }

   QLineEdit:hover:enabled, QComboBox:hover:enabled {
       background-color: #e9eff6;
       border-bottom-color: #475569;
   }

   QLineEdit:focus, QComboBox:focus, QComboBox:on {
       background-color: #eff6ff;
       border-bottom-color: #3b82f6;
   }

   QLineEdit:disabled, QComboBox:disabled {
       background-color: #f1f5f9;
       color: #64748b;
       border-bottom-color: #e5e7eb;
   }

   QLineEdit:read-only {
       background-color: #f1f5f9;
       color: #64748b;
       border-bottom: 1px solid #cbd5e1;
   }

   QComboBox {
       padding: 5px 28px 3px 8px;
   }

   QComboBox::drop-down {
       subcontrol-origin: border;
       subcontrol-position: center right;
       width: 24px;
       border: 0;
   }
   ```

   - 同步 `QComboBox QAbstractItemView`（L768-L773）补充 `font-size: 14px;` 与收起态协调。

2. **统一 `QSpinBox`（[`plotlib.qss` L626-L662](../../../src/plotlib_gui/theme/plotlib.qss#L626-L662)）**：
   - 经离屏实测，Qt 6 `QSpinBox` 内部会额外附加约 3 px 控件框架高度，故用 `padding: 4px 26px 2px 8px; min-height: 21px;` 使其最终渲染总高（32 px）、左内边距（8 px）与文字底距和 `QLineEdit` / `QComboBox` 完全一致：

   ```css
   QDialog[role="formDialog"] QSpinBox, QFrame#reorderToolbar QSpinBox {
       background-color: #f1f5f9;
       color: #1e3a8a;
       font-family: "SF Mono", "Menlo", "Cascadia Mono", "Consolas",
                    "Source Han Sans SC", "Source Han Sans CN", "Microsoft YaHei UI", monospace;
       font-size: 14px;
       border: 0;
       border-bottom: 2px solid #64748b;
       border-radius: 0;
       padding: 4px 26px 2px 8px;
       min-height: 21px;
       selection-background-color: #1e40af;
       selection-color: #ffffff;
   }

   QDialog[role="formDialog"] QSpinBox:hover:enabled,
   QFrame#reorderToolbar QSpinBox:hover:enabled {
       background-color: #e9eff6;
       border-bottom-color: #475569;
   }

   QDialog[role="formDialog"] QSpinBox:focus,
   QFrame#reorderToolbar QSpinBox:focus {
       background-color: #eff6ff;
       border-bottom-color: #3b82f6;
   }

   QDialog[role="formDialog"] QSpinBox:disabled,
   QFrame#reorderToolbar QSpinBox:disabled {
       background-color: #f1f5f9;
       color: #64748b;
       border-bottom-color: #e5e7eb;
   }
   ```

   - `QDialog[role="formDialog"] QSpinBox::up-button` / `::down-button` 改为 `subcontrol-origin: border; width: 24px; border: 0;`，确保箭头在 32 px 高度内居中不压底线；
   - **保护现有例外规则**（须继续位于上述全局规则之后）：
     - L671-L674 `QFrame#reorderToolbar QSpinBox` 保持工具栏紧凑内边距；
     - L717-L725 `QTableWidget[role="collectChannels"] QSpinBox` 保持单元格内 `border-bottom-color: transparent` 与 `padding: 4px 8px`（自然继承 `#1e3a8a` 与等宽数字，视觉更统一）。

3. **同步对齐 `QPushButton[role="colorField"]`（[`plotlib.qss` L592-L622](../../../src/plotlib_gui/theme/plotlib.qss#L592-L622)）**：
   - 使 `ColorField` 与邻近 `QLineEdit` / `QComboBox` 外观完全统一：

     ```css
     QPushButton[role="colorField"] {
         background-color: #f1f5f9;
         border: 0;
         border-bottom: 2px solid #64748b;
         color: #64748b;
         font-family: "SF Mono", "Menlo", "Cascadia Mono", "Consolas",
                      "Source Han Sans SC", "Source Han Sans CN", "Microsoft YaHei UI", monospace;
         font-size: 14px;
         padding: 5px 28px 3px 8px;
         min-height: 22px;
         text-align: left;
         font-weight: 400;
     }

     QPushButton[role="colorField"][hasValue="true"] {
         color: #1e3a8a;
     }

     QPushButton[role="colorField"]:hover:enabled {
         background-color: #e9eff6;
         border-bottom-color: #475569;
     }

     QPushButton[role="colorField"]:pressed:enabled,
     QPushButton[role="colorField"]:focus {
         background-color: #eff6ff;
         border-bottom-color: #3b82f6;
     }

     QPushButton[role="colorField"]:disabled {
         background-color: #f1f5f9;
         color: #64748b;
         border-bottom-color: #e5e7eb;
     }
     ```

4. **设置全局 Placeholder 颜色（[`src/plotlib_gui/theme/qt_theme.py`](../../../src/plotlib_gui/theme/qt_theme.py)）**：
   - 在 `apply_theme(window)` 中为 `window`（及/或在 `configure_fonts(app)` 中为 `app`）同步设置 `QPalette.ColorRole.PlaceholderText` 为 `QColor("#94a3b8")`，确保「默认 / 自动 / 占位提示」与已填值的 `#1E3A8A` 清晰分层，不会发暗混淆。

---

### R3 · 「视图 → 层叠窗口」图窗尺寸越界与标题栏遮挡修复

#### 1. 源码根因与实测复现数据

并非手动写错了层叠窗口的尺寸参数，而是**直接调用了 Qt 原生 `QMdiArea.cascadeSubWindows()`**：

- [`main_window.py` L124](../../../src/plotlib_gui/main_window.py#L124)：`self._add_action(view_menu, "cascade_windows", ..., self.mdi_area.cascadeSubWindows)`；
- Qt 原生 `cascadeSubWindows()` 内部会对每个子窗口强行执行 `window.resize(window.sizeHint())` 且**不裁剪至 `QMdiArea` 视口边界**；
- 后端 `ScaledCanvas.sizeHint()`（[`figure_windows.py` L64-L66](../../../src/plotlib_gui/figure_windows.py#L64-L66)）返回的是图的原始像素尺寸 `inches * base_dpi`（如 8×6 英寸图在 300 DPI 下为 `2400×1800`），叠加自绘标题栏与工具条后远超绘图区视口；
- 同时因 `FigureWindow` 采用 `FramelessWindowHint` + 36 px 自绘标题栏（[`figure_window.py` L36、L191](../../../src/plotlib_gui/panels/figure_window.py#L36)），Qt 原生层叠器不知道标题栏高度，纵向步距只偏移 20 px，把后方窗口的标题栏遮掉将近一半。

**在当前工作树实测复现结果**（主窗口 `1240×800`，`QMdiArea` 视口 `872×604`）：

- `show()` 刚打开时：三张图窗均为 `640×480`（正常落在视口内）；
- 点击 `cascadeSubWindows()` 后：
  - `Fig 1 (dpi=100)`：`pos=(0, 0)`、`size=804×679`（底边 `678 > 604`，**已越界**）
  - `Fig 2 (dpi=150)`：`pos=(10, 20)`、`size=1204×979`（右边 `1213 > 872`、底边 `998 > 604`，**严重越界**，且 `dy=20` 遮住 Fig 1 标题栏）
  - `Fig 3 (dpi=300)`：`pos=(20, 40)`、`size=2404×1879`（右边 `2423`、底边 `1918`，**右下角缩放手柄完全飞出视口**）
- 另实测 `tileSubWindows()`（平铺窗口）表现正常（三窗均严格落在 `872×604` 内），无需改动。

#### 2. 明确修改要求（纯前端文件即可闭环，不涉及后端 `figure_windows.py`）

1. **在 [`src/plotlib_gui/panels/figure_window.py`](../../../src/plotlib_gui/panels/figure_window.py) 新增 `cascade_subwindows(area: QMdiArea)`**（紧邻已有的 `_arrange_minimized(area)`，二者出于完全相同的无边框自绘标题栏原因）：
   - **筛选参与层叠的窗口**：按 `area.subWindowList(QMdiArea.WindowOrder.StackingOrder)`（自然保留当前激活窗口处于最顶层）筛选 `window.isVisible() and not window.isMinimized()` 的窗口；**绝不触碰**隐藏窗口（`FigureWindows.hide()` 隐藏的图窗）与最小化窗口；若某参与窗口处于最大化状态，先调用 `window.showNormal()`；
   - **计算可用视口区域**：取 `viewport = area.viewport().size()`，若存在可见最小化图标行，可预留最小化停靠区高度（至少保证 `avail_h = max(min_h, vh - reserved_minimized_h)`），确保视口有效（`vw > 0 and vh > 0`）；
   - **计算统一层叠尺寸与阶梯步距**：
     - 步距对齐 8 px 栅格与 36 px 自绘标题栏：`_CASCADE_STEP_X = 32`、`_CASCADE_STEP_Y = _TITLE_HEIGHT + 4`（即 `40px`，完整露出后方窗口的 2 px 顶边 + 36 px 标题栏 + 2 px 呼吸间隙，所有标题与关闭/最大化按钮均可直接点击）；
     - 基准单窗尺寸按当前视口比例计算（不采用原始 `sizeHint()`），并受子窗口 `minimumSizeHint()` 与视口上限双约束：

       ```python
       min_w = max((w.minimumSizeHint().width() for w in windows), default=240)
       min_h = max((w.minimumSizeHint().height() for w in windows), default=180)
       ratio_w, ratio_h = (0.82, 0.85) if len(windows) == 1 else (0.74, 0.78)
       win_w = min(vw, max(min_w, round(vw * ratio_w)))
       win_h = min(avail_h, max(min_h, round(avail_h * ratio_h)))
       ```

       （在 `872×604` 常规视口下多窗约 `645×471`，与刚打开时的 `640×480` 观感一致；在 `860×620` 紧凑主窗口下自动缩至约 `385×343`，同样绝不越界。）
   - **阶梯排布 + 超界折回 + 硬边界裁剪**：
     - 从 `(x, y) = (0, 0)` 开始递增；每放一个窗口前，若 `x + win_w > vw` 或 `y + win_h > avail_h`，则折回下一叠（例如先重置 `y = 0` 并尝试右移起始列；若右移后仍放不下则回到 `(0, 0)`）；
     - 落位前做**硬边界兜底裁剪**，数学上杜绝任何越界可能：

       ```python
       x = min(x, max(0, vw - win_w))
       y = min(y, max(0, avail_h - win_h))
       window.setGeometry(x, y, win_w, win_h)
       window.raise_()
       ```

     - 若存在最小化窗口，末尾调用一次 `_arrange_minimized(area)` 保持底边停靠整齐；若原先有当前激活窗口，最后恢复其激活态。
2. **更新 [`src/plotlib_gui/main_window.py` L124](../../../src/plotlib_gui/main_window.py#L124)**：
   - 将 `"cascade_windows"` 动作回调从 `self.mdi_area.cascadeSubWindows` 改为调用 `lambda: cascade_subwindows(self.mdi_area)`（或 `MainWindow._cascade_windows` 方法内部调用 `cascade_subwindows(self.mdi_area)`）。
3. **补充自动化回归测试（[`tests/gui/test_gui_panels.py`](../../../tests/gui/test_gui_panels.py)）**：
   - 参考同文件 L533 的 `tile_windows` 测试，新增一条 `cascade_windows` 测试：放入多个高 `sizeHint()`（如 `QSize(2400, 1800)`，模拟 300 DPI 图窗）的 `FigureWindow`（并混合测试最大化窗口、隐藏窗口、最小化窗口），触发 `window._actions["cascade_windows"].trigger()`，断言：
     - 所有参与层叠的窗口均为非最大化，且 `viewport.rect().contains(sub.geometry())` 全为 `True`（宽、高、右缘、底缘均不越界）；
     - 相邻未折回窗口的纵向位移 `>= _TITLE_HEIGHT`（标题栏完整露出）；
     - 隐藏窗口保持隐藏、最小化窗口保持最小化。

---

### R4 · 错误详情弹窗、确认通知弹窗与状态通知条的文字与排版精修

#### 1. 截图现状与源码定位

结合用户上传的「错误详情」实机截图，以及预览图 [`06-dataset-delete-confirmation.png`](../../../output/gui-input-refine-2026-12-03/zh-CN/06-dataset-delete-confirmation.png) 和 [`03-workspace-error.png`](../../../output/gui-input-refine-2026-12-03/zh-CN/03-workspace-error.png)，三类反馈界面普遍存在**扁平、缺层级、信息不易扫读**问题：

1. **错误详情弹窗 `ErrorDialog`（[`panels/feedback.py` L98-L143](../../../src/plotlib_gui/panels/feedback.py#L98-L143)、[`plotlib.qss` L106-L117](../../../src/plotlib_gui/theme/plotlib.qss#L106-L117)）**：
   - 人类可读的报错结论（如 `导入失败：同一通道的单位不一致…`）与十几行 Python `Traceback` 全部混在同一个 `QPlainTextEdit#errorDetailsText` 里，打开后满屏同色黑字，第一眼抓不到重点；
   - `#errorDetailsText` 未设置等宽字体，导致 Python 3.14 的 `~~~~~~~~~~~~~~^^` 错误位置波浪线全部错位，且未设呼吸行距、内边距仅 `8px`，文本挤成扁平一团；
   - 打开弹窗时默认焦点落在只读 `QPlainTextEdit` 上，给整个大框套了一圈生硬的 `1px solid #3b82f6` 细蓝框；同时 `#errorDetailsText` 未接入 8 px 扁平滚动条样式，默认尺寸 `640×360` 偏小；
   - **关键测试契约（务必保持）**：[`tests/gui/test_gui_wiring.py` L86-L87、L498、L529](../../../tests/gui/test_gui_wiring.py#L86-L87) 通过 `dialog.findChild(QPlainTextEdit).toPlainText()` 断言其等于完整的 `status_error(window)`（包含摘要与调用栈）。因此 **`QPlainTextEdit#errorDetailsText` 内部必须继续保留完整原始 `text`，视觉层级通过「上方新增摘要卡 + 下方原文等宽排版与纯视觉语法着色」实现，零破坏任何前后端接口与既有测试**。

2. **确认 / 通知弹窗 `QMessageBox`（[`panels/catalog.py` L184-L201](../../../src/plotlib_gui/panels/catalog.py#L184-L201)、[`panels/collect.py` L278-L282](../../../src/plotlib_gui/panels/collect.py#L278-L282)）**：
   - [`plotlib.qss`](../../../src/plotlib_gui/theme/plotlib.qss) 中完全没有 `QMessageBox` 样式规则，导致弹窗呈 Qt 默认灰底无边框；
   - 按钮直接继承全局展示页大按钮（`padding: 16px 32px; color: #1e40af; border: 2px solid #1e40af`），巨型按钮比提示文字还大，且「删除」和「取消」完全同款蓝框白底、主次不分；
   - 正文一整段 16 px 堆砌，缺少「主问题（醒目加粗）+ 补充说明（如『源文件会保留』次级灰）」的信息层级；
   - **关键测试契约（务必保持）**：[`tests/gui/test_gui_panels.py` L371-L398](../../../tests/gui/test_gui_panels.py#L371-L398) monkeypatch 了 `catalog.QMessageBox` 并断言 `self.text()` 包含数据集名、来源路径与 `#编号`，且 `defaultButton()`/`escapeButton()` 为 `RejectRole`；[`tests/gui/test_gui_preprocessing.py` L161-L164](../../../tests/gui/test_gui_preprocessing.py#L161-L164) monkeypatch 了 `QMessageBox.question`。因此继续保留 `QMessageBox` 类与调用方式，通过 QSS 主题化与 `setInformativeText` / 按钮 `variant` 完成视觉重构。

3. **底部状态通知条 `StatusStrip`（[`panels/feedback.py` L23-L94](../../../src/plotlib_gui/panels/feedback.py#L23-L94)、[`plotlib.qss` L92-L104](../../../src/plotlib_gui/theme/plotlib.qss#L92-L104)）**：
   - 错误态与成功态仅文字换色，状态栏背景色和顶边颜色完全不变，视觉反馈扁平、不够醒目；
   - `查看详情…` 按钮（`#errorDetailsButton`）与右侧 `18 个样品 · 3 个通道 · 2,000 行` 摘要直接相邻，缺少细竖分隔线，容易粘连。

#### 2. 明确修改要求（纯前端文件闭环）

##### A. 精修 `ErrorDialog`（[`panels/feedback.py`](../../../src/plotlib_gui/panels/feedback.py)、[`theme/plotlib.qss`](../../../src/plotlib_gui/theme/plotlib.qss)、[`i18n/messages/*.json`](../../../src/plotlib_gui/i18n/messages/)）

1. **结构升级为「标题栏 + 错误摘要卡 + 完整详情原文区 + 底栏」**：
   - **默认尺寸**：`resize(720, 440)`、`setMinimumSize(480, 300)`，无需最大化即可清晰看完常见调用栈；
   - **标题行**：`QHBoxLayout` 左侧为 24 px 标题 `错误详情`，紧邻一枚极简 0 px 直角语义徽章 `QLabel#errorBadge`（文案如 `错误` / `ERROR`，`background-color: #9f2d20; color: #ffffff; font-size: 12px; font-weight: 700; padding: 3px 8px;`），立刻确立警示层级；
   - **顶部错误摘要卡（`QFrame#errorSummaryCard`）**：
     - 样式：`background-color: #fef2f2; border: 1px solid #fecaca; border-left: 4px solid #9f2d20; border-radius: 0;`（Minimalist Flat 0 px 直角 + 左侧 4 px 暗红语义条）；
     - 内部上下两行（内边距 `12px 14px`，间距 `4px`）：
       - 顶部小标签 `error.summary_label`（中文 `错误摘要` / 英文 `Summary`，`12px / 600`，`#9f2d20`）；
       - 正文 `QLabel#errorSummaryText`（`15px / 600`，`#0f172a`，`setWordWrap(True)`，`setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)`），由 `set_text(text)` 自动取 `text.strip().split("\n\n", 1)[0]` 填入；
   - **下方完整详情区**：
     - 上方配小节标头 `error.details_heading`（中文 `完整详情与调用栈` / 英文 `Full Details & Traceback`，`role="label"` 13 px / 600，`#475569`）；
     - `QPlainTextEdit#errorDetailsText` 仍通过 `setPlainText(text)` 保留**一字不差的完整原始文本**（100% 保持 `toPlainText() == full_text`）；
     - **字体与排版**：

       ```css
       QPlainTextEdit#errorDetailsText {
           background-color: #f1f5f9;
           color: #0f172a;
           font-family: "SF Mono", "Menlo", "Cascadia Mono", "Consolas",
                        "Source Han Sans SC", "Source Han Sans CN", "Microsoft YaHei UI", monospace;
           font-size: 13px;
           border: 1px solid #cbd5e1;
           border-radius: 0;
           padding: 12px 14px;
           selection-background-color: #1e40af;
           selection-color: #ffffff;
       }
       ```

     - **行距增强**：在 `set_text()` 设置文本后，对 `self._text.document()` 施加 `QTextBlockFormat` 行高 `setLineHeight(145, QTextBlockFormat.LineHeightTypes.ProportionalHeight)`，让每行栈帧有充足垂直呼吸空间；
     - **纯视觉轻量语义高亮（`QSyntaxHighlighter`，绝不修改文本内容）**：为 `self._text.document()` 挂载一个轻量 `_ErrorHighlighter(QSyntaxHighlighter)`：
       - `File "...", line N, in ...` 栈帧定位行 → `#64748b`（石板灰退后降噪）；
       - `Traceback (most recent call last):` 行 → `#64748b` + `600` 字重；
       - 仅含空格与 `~` / `^` 的指示行 → `~` 用 `#94a3b8`、`^` 用 `#9f2d20` 加粗；
       - 异常结尾行（匹配 `^[A-Za-z_][A-Za-z0-9_.]*(?:Error|Exception|Warning|Exit)\b.*`）→ `#9f2d20` + `600` 加粗；
       - 实际代码行与普通说明行 → 保持 `#0f172a` 清晰深墨。
     - **默认焦点与滚动条**：
       - 将 `close` 按钮设为 `close.setDefault(True)` 并在打开时聚焦 `close`（避免只读文本框一打开就套整圈刺眼蓝框，按 `Enter` / `Esc` 均可直接关闭）；
       - 将 `QPlainTextEdit#errorDetailsText QScrollBar:vertical` / `:horizontal` 纳入 `plotlib.qss` 统一的 8 px 无箭头扁平滚动条样式（含 `::handle`、`::add-line`、`::sub-line`、`::add-page`、`::sub-page`）。

##### B. 精修确认 / 通知弹窗 `QMessageBox`（[`theme/plotlib.qss`](../../../src/plotlib_gui/theme/plotlib.qss)、[`panels/catalog.py`](../../../src/plotlib_gui/panels/catalog.py)、[`i18n/messages/*.json`](../../../src/plotlib_gui/i18n/messages/)）

1. **在 `plotlib.qss` 新增危险按钮变体与完整 `QMessageBox` 主题样式**：

   ```css
   QPushButton[variant="danger"] {
       background-color: #9f2d20;
       color: #ffffff;
       border-color: #9f2d20;
   }

   QPushButton[variant="danger"]:hover:enabled {
       background-color: #f8fafc;
       color: #9f2d20;
   }

   QPushButton[variant="danger"]:pressed:enabled {
       background-color: #7f1d1d;
       color: #ffffff;
       border-color: #7f1d1d;
   }

   QPushButton[variant="danger"]:focus {
       border-color: #3b82f6;
   }

   QMessageBox {
       background-color: #f8fafc;
       border: 2px solid #0f172a;
       border-radius: 0;
   }

   QMessageBox QLabel#qt_msgbox_label {
       color: #0f172a;
       font-size: 15px;
       font-weight: 600;
       min-width: 340px;
       padding: 6px 4px 2px 4px;
   }

   QMessageBox QLabel#qt_msgbox_informativelabel {
       color: #64748b;
       font-size: 13px;
       font-weight: 400;
       padding: 2px 4px 8px 4px;
   }

   QMessageBox QPushButton {
       padding: 8px 18px;
       min-width: 72px;
       font-size: 14px;
   }
   ```

2. **在 [`panels/catalog.py` L193-L201](../../../src/plotlib_gui/panels/catalog.py#L193-L201) `_delete_confirmation()` 与组删除确认中统一分层文案与按钮权重**：
   - **数据集删除确认**：将原 `catalog.delete_dataset_prompt` 拆分为主问题（`dialog.setText(...)`，仍完整包含数据集名、来源路径与 `#编号`，确保 [`test_gui_panels.py` L397](../../../tests/gui/test_gui_panels.py#L397) 原样通过）与次级说明 `dialog.setInformativeText(ui_text("catalog.delete_dataset_note"))`（中文 `仅从当前工作区移除，磁盘上的源文件不会被删除。` / 英文 `The dataset is removed from this workspace only; source files on disk are kept.`）；
   - **分组删除确认**：`GroupList` 执行删除（含 R6 行尾小 `×` 与右键菜单删除）同样弹出同款 `QMessageBox` 确认（主问题写明组名，次级说明提示「仅删除该分组定义，数据集内的样品和已绘图形不受影响」），防止误触直接丢组；
   - 两处确认弹窗统一把破坏性「删除」按钮设 `variant="danger"`、「取消」按钮设 `variant="neutral"`，并保持 `cancel` 为 `defaultButton` 和 `escapeButton`；
   - **顺带补漏（实机截图发现）**：[`plotlib.qss` L377-L430](../../../src/plotlib_gui/theme/plotlib.qss#L377-L430) 漏掉了 `QListWidget#groupList QScrollBar:vertical`，导致组目录栏在实机中仍显示原生带上下箭头的灰色滚动条；一并把 `QListWidget#groupList QScrollBar:vertical` 纳入 8 px 无箭头扁平滚动条规则。
3. **覆盖确认弹窗（[`panels/collect.py` L278-L282](../../../src/plotlib_gui/panels/collect.py#L278-L282)）**：保留 `QMessageBox.question(...)` 调用不变（兼容测试桩），自动继承上述 `QMessageBox` 主题样式与紧凑按钮比例。

##### C. 精修底部状态通知条 `StatusStrip`（[`panels/feedback.py`](../../../src/plotlib_gui/panels/feedback.py)、[`theme/plotlib.qss`](../../../src/plotlib_gui/theme/plotlib.qss)）

1. **同步 `level` 属性到 `StatusStrip` 自身**：在 `StatusStrip.show_message()` 中除更新 `self._message` 的 `level` 外，同步设置 `self.setProperty("level", level)` 并 `unpolish` / `polish` / `update`：

   ```css
   QStatusBar#statusStrip[level="success"] {
       background-color: #ecfdf5;
       border-top-color: #047857;
   }

   QStatusBar#statusStrip[level="error"] {
       background-color: #fef2f2;
       border-top-color: #9f2d20;
   }
   ```

2. **优化「查看详情…」按钮与右侧摘要分隔**：
   - `#errorDetailsButton` 在错误条上采用醒目克制的红边白底按钮：

     ```css
     QPushButton#errorDetailsButton {
         background-color: #ffffff;
         color: #9f2d20;
         border: 1px solid #9f2d20;
         padding: 3px 10px;
         font-size: 13px;
         font-weight: 600;
     }

     QPushButton#errorDetailsButton:hover:enabled {
         background-color: #9f2d20;
         color: #ffffff;
     }
     ```

   - 在 `self._details`（或 `self._busy`）与 `self._summary` 之间加入一条 1 px × 16 px 细竖分隔线（`QFrame#statusDivider`，`background-color: #cbd5e1`），右侧摘要加 `padding-left: 8px`，彻底消除截图 `03-workspace-error.png` 中 `查看详情…` 与 `18 个样品` 紧贴粘连的问题。

---

### R5 · 数据预览双行表头（样品名 / 单位分行）与多选勾选筛选

#### 1. 实机截图现状、源码定位与取舍说明

在真实科研数据（如 162 列 EIS 数据 `data_Set_test.csv`）的实机截图中暴露出两处高感知痛点：

- **单行表头截断导致所有列无法分辨**（[`views.py` L114-L124](../../../src/plotlib_gui/views.py#L114-L124)、[`panels/data_views.py` L88-L96、L153-L158](../../../src/plotlib_gui/panels/data_views.py#L88-L96)）：
  - 当前表头直接显示单行 `title = f"{name} · {unit}"`（高度 `32px`）。真实样品名较长时（`AI_100uA_1h-rev-ne...`），`ElideRight` 把末尾的通道单位完全截掉，相邻 5 列全都显示成相同的 `AI_100uA_1h-rev-ne...`，根本看不出哪列是频率、实部还是虚部；
  - **为何采用「每列独立双行表头」而非「跨列合并单元格」**：
    1. `QHeaderView` 原生不支持跨列合并，筛选/拖拽列宽/隐藏列后维护动态合并跨度逻辑复杂且容易错位；
    2. 面对上百列数据时，横向滚过样品首列后，合并单元格里的样品名会被滚出左侧视野，后几列反而彻底丢失归属；
    3. 每列独立两行（类似 OriginPro 的 Long Name + Units）+ **在跨入新样品的首列画清晰左侧边界竖线**，既完全避免合并单元格复杂度，又在任意滚动位置和任意筛选组合下都一眼看清「每列属于哪个样品、单位是什么」。
- **单选下拉无法对比多样品 / 多通道**（[`panels/data_views.py` L129-L140、L227-L234](../../../src/plotlib_gui/panels/data_views.py#L129-L140)）：
  - 当前 `self._sample` / `self._channel` 是单选 `ChoiceField`，只能选「全部」或「某 1 个」，无法勾选对比 2–3 个样品或仅看其中 3 个指定通道。
- **接口零变动确认**：[`PreviewColumnItem`](../../../src/plotlib_gui/view_types.py#L101-L108) 已经包含 `sample`、`channel`、`title`、`sample_name`、`unit` 全部字段，**本项纯前端在 [`panels/data_views.py`](../../../src/plotlib_gui/panels/data_views.py) 即可完整落地，不改任何后端代码与共享类型**。

#### 2. 明确修改要求（纯前端闭环）

##### A. 两行式水平表头 `_PreviewHeader(QHeaderView)`（[`panels/data_views.py`](../../../src/plotlib_gui/panels/data_views.py)）

1. **模型提供两行数据角色**：
   - 在 `_ValueModel` 中补充两套轻量只读访问（或自定义角色 `_SAMPLE_HEADER_ROLE` / `_UNIT_HEADER_ROLE`）：
     - **上行（样品名称）**：优先取 `column.get("sample_name")`，为空时回退 `ui_text("common.sample_no", sample=column["sample"])`（需要区分同名或强调编号时可统一在悬停 tooltip 显示完整编号 + 完整样品名）；
     - **下行（通道单位）**：优先取 `column.get("unit")`，为空时回退 `ui_text("common.channel_no", channel=column["channel"])`；
     - `DisplayRole` 仍保持原有 `title`（或 `f"{sample_label}\n{unit_label}"`），`ToolTipRole` 显示清晰的多行完整信息（`f"{sample_no} · {sample_name}\n{channel_no} · {unit}"`，经 `plain_tooltip` 转义）。
2. **自定义两行表头绘制 `_PreviewHeader(QHeaderView)`**：
   - `setFixedHeight(52)`（上行 `24px` 放样品名 + 1 px `#E5E7EB` 中间细横分隔线 + 下行 `27px` 放单位，让单位紧贴下方数值列，对齐 Origin 阅读直觉）；
   - **视觉层次与独立省略**：
     - 上行（样品名）：`12px`、字重 `500`、次级墨色 `#475569`，左右内距 `8px`，独立 `ElideRight` 省略，绝不侵占下行空间；
     - 下行（通道单位）：`13px`、字重 `600`、主墨色 `#0F172A`，左右内距 `8px`，独立 `ElideRight` 省略，保证 `Frequency (Hz)`、`Zp'(ohm)` 等单位完整醒目；
     - **跨样品分组边界线**：当 `logicalIndex > 0` 且当前列 `sample` 与前一列 `sample` 不同时，在当前表头左缘画 `2px solid #94A3B8` 分组边界竖线（同行表头底色也可按样品切换极淡交替 `#F1F5F9` / `#E9EFF6`，零合并复杂度即可一眼区分不同样品块！）；其余列间维持 `1px solid #E5E7EB`；表头底边画 `1px solid #CBD5E1`；
   - **左上角角标与默认列宽**：
     - 表格左上角（`QTableCornerButton` 或行号列顶部）可与 52 px 表头高度自然对齐，背景 `#F1F5F9`；
     - 默认列宽可由 `184` 优化为 `156`（仍支持用户手动拖拽调宽 `Interactive`），单屏可多浏览 1–2 列数据。

##### B. 样品 / 通道多选勾选筛选器 `_CheckFilterButton`（[`panels/data_views.py`](../../../src/plotlib_gui/panels/data_views.py)、[`theme/plotlib.qss`](../../../src/plotlib_gui/theme/plotlib.qss)）

1. **触发控件外观与 R2 完全统一**：
   - 外观采用 `QPushButton[role="filterField"]`，复刻 R2 统一输入下拉视觉语法：
     - 常态 `#F1F5F9` 底纹 + `2px solid #64748b` 底线 + `#1E3A8A` 14 px 文字 + 右侧 `chevron-down.xpm` 箭头 + 总高 `32px`（`padding: 5px 28px 3px 8px; min-height: 22px; text-align: left;`）；
     - 悬停 `#E9EFF6` / 底线 `#475569`；菜单展开或聚焦 `#EFF6FF` / 底线 `#3B82F6`；禁用态 `#F1F5F9` / `#64748b` / 底线 `#E5E7EB`；
     - 放入 `FormGrid` 与左侧「样品」「通道」13 px 标签严格底边对齐。
   - **摘要文案规则**（同步中英文 i18n，带完整已选列表悬停 tooltip）：
     - 全选：`全部样品 (27)` / `全部通道 (6)`（英文 `All Samples (27)` / `All Channels (6)`）；
     - 仅选 1 项：直接显示该项名称（如 `0 · AI_100uA_1h…` / `0 · Frequency(Hz)`，按宽度省略）；
     - 选多项：`已选 3 / 27 项`（英文 `3 / 27 selected`）；
     - 全未选：`未选样品 (0 / 27)` / `未选通道 (0 / 6)`（英文 `0 / 27 selected`），此时表格切到已有空态 `data_preview.empty_selection`。
2. **弹出多选面板交互设计**：
   - 使用 `QMenu` 承载单个 `QWidgetAction`（或 `Qt.WindowType.Popup` 无边框 `QFrame#filterPopup`，`background-color: #f8fafc; border: 2px solid #0f172a; border-radius: 0;`），宽度至少与触发按钮等宽（如 `min-width: 260px`），**点击列表内复选框时绝不自动关闭弹窗**，允许连续勾选多个项目，点面板外或按 `Esc` 收起；
   - **顶部快捷操作栏**（`border-bottom: 1px solid #e5e7eb; padding: 6px 8px;`）：三个极紧凑中性按钮 `全选`、`清空`、`反选`（复用既有 `reorder.select_all` / `reorder.clear` / `reorder.invert` 文案键或同步新增，避免重复造键！）；
   - **勾选列表**（`QListWidget[role="filterChecklist"]`）：
     - 复用 `plotlib.qss` 既有 0 px 直角复选框指示器样式（`QListWidget[role="filterChecklist"]::indicator`）与 8 px 扁平滚动条；
     - `max-height: 260px`，支持鼠标滚轮与键盘 `↑/↓` + `Space` 切换勾选；
     - 每行单击项文字区域或勾选框均可便捷切换状态（或点击文字同步切换勾选态），每项提供完整名称 tooltip；
   - **实时刷新与状态保持**：
     - 任意勾选变化实时触发 `DataPreview._refresh_table()`，过滤条件改为 `column["sample"] in selected_samples and column["channel"] in selected_channels`；
     - `set_columns(columns)` 时：新数据集（或原先处于全选态）默认全选；同一数据集刷新列时保留仍存在的已勾选项；
     - 提供 `set_selected(keys: Iterable[int])` 方法，同步更新 [`gui_preview/_preview_all_windows.py` L130-L132](../../../gui_preview/_preview_all_windows.py#L130-L132) 让 `28-data-preview-filtered.png` 直观展示多选勾选筛选效果（如勾选 2 个样品 + 2 个通道）。

---

### R6（下一步规划）· 编组目录栏大改版与「统一编组工作台」架构分析

> **协作提示（对齐 `CLAUDE.md` 第 3、7 节）**：R6 涉及用户核心操作流、共享接口及前后端职责（清理旧 `GroupEditorDialog`、在 `Session` 补齐整批分组同步接口），因此先在本节给出完整功能设计与架构取舍分析，**待用户拍板并在 `docs/collab/threads/2026-12-03.md` 前后端确认接口后再实施**。

#### 1. 编组目录栏 `GroupList` 界面与交互重构（[`panels/catalog.py` L227-L357](../../../src/plotlib_gui/panels/catalog.py#L227-L357)）

基于实机截图与用户明确需求，重构「组」页签使其与「数据集」页签一样简洁直接：

1. **移除顶部「编辑…」「删除」按钮栏**（删除 L278-L287 的 `toolbar`），列表直接从顶部开始，释放垂直空间并消除冗余控件。
2. **补齐 8 px 扁平滚动条**：把 `QListWidget#groupList QScrollBar:vertical` 纳入 `plotlib.qss` 统一的 8 px 无箭头滚动条规则（解决截图右侧原生灰滚动条问题）。
3. **每行组卡片（`_GroupRow`）的视觉与交互升级**：
   - **双击行**：打开编组编辑（进入下节统一的编组工作台并定位选中该组）；
   - **行尾最右侧小 `×` 删除热区**：每行右侧预留 `24×24 px` 紧凑删除图标区（常规态淡石板灰 `#94A3B8` 或悬停该行时显现，悬停 `×` 时切暗红 `#9F2D20`，选中行白底反色；样式小样图标向左顺移 `26 px` 避让，绝不拥挤），单击 `×` 弹出 R4 风格删除确认弹窗；
   - **右键菜单（对齐数据集右键习惯）**：在任意组行右键弹出菜单，包含：
     - `预览组内容`（打开/刷新组预览浮窗，或一键按该组样品打开数值预览）
     - `编辑分组…`
     - 分隔线
     - `删除分组`（走 R4 删除确认弹窗）
   - **单击 / 悬浮预览组内容小窗**：
     - 在绘图区左上角（或紧邻左侧目录栏右缘）展示轻量 0 px 直角预览浮窗（`#F8FAFC` 底 + `2px solid #0F172A` 框，不抢焦点、不遮挡目录栏操作）：
       - 显示内容：组名 + 样式标签（颜色块 / 线型 / 标记 / 纹理）+ 完整成员列表（每条含 `样品编号 · 完整样品名`，突破目前列表行里只能看到 `样品 0、1` 的局限）+ 一键「查看该组数值…」（直接以 R5 多选勾选态打开 `DataPreview` 仅勾选该组样品）；
       - **交互建议**：推荐**「单击选中时在绘图区贴边显示可关闭/失焦隐藏的轻量预览卡（或悬停延迟 ~350 ms 浮出、移出即收起）」**，避免鼠标快速划过组列表时浮窗疯狂闪烁挡住右侧已打开的图表；
       - **数据补充**：目前 `GroupList.set_groups()` 只收到 `GroupItem`（只有 `num: list[int]`，没有样品名）；只需给 `GroupList` 新增一个只读 `set_samples(samples: Sequence[SampleItem])`（接线层刷新当前数据集时顺手同步），即可显示完整样品名，**零改动 `view_types.py`**。
4. **列表最下方固定「+ 新建分组」大加号卡片**：
   - 当已选中数据集时，在组列表最下方放置与组行同宽、高 `48–52 px` 的 0 px 直角卡片按钮（`#F8FAFC` / `#F1F5F9` 浅底 + `2px dashed #64748B` 描边，悬停切 `#EFF6FF` + `#1E40AF` 边框与加号，居中绘制简洁 `+` 线条图标 + 无障碍名/提示「新建分组」）；
   - 无分组时该 `+` 卡片直接显示在空态提示下方，点击立即新建分组；未选中数据集时隐藏。

#### 2. 核心架构分析：能否清理旧 `GroupEditorDialog`，把「预览 + 编辑 + 新建」统一归并到批量编组工具？

对照当前源码（[`group_editor.py`](../../../src/plotlib_gui/panels/group_editor.py)、[`reorder.py`](../../../src/plotlib_gui/panels/reorder.py)、[`wiring.py` L264-L327](../../../src/plotlib_gui/wiring.py#L264-L327)、[`session.py` L235-L264](../../../src/plotlib_gui/session.py#L235-L264)）逐项核对两套工具的能力矩阵：

| 能力 | 现有批量编组 (`GroupCreateDialog`, `reorder.py`) | 旧单组编辑器 (`GroupEditorDialog`, `group_editor.py`) |
| --- | --- | --- |
| 样品自然排序 + 拖拽/键盘调序 | ✅ 支持 | ⚠️ 仅支持 `上移/下移` |
| 单样品数值预览（「查看数值…」） | ✅ 支持 | ❌ 无 |
| 批量切分（固定组数 / 每组数量）与一次建多组 | ✅ 支持 | ❌ 仅单组 |
| 展示「当前已有全部组」与「未分组 / 已被删组样品」 | ❌ **当前缺失**（打开为空草稿，只做追加 `add_group`） | ❌ **当前缺失**（只看单个组，不知其余组归属） |
| 编辑单组 4 项样式（颜色 / 线型 / 标记 / 纹理）及保留未知样式 | ❌ **当前缺失**（仅有「自动线型」开关） | ✅ 完整支持（含 `_ORIGINAL` 保留原样语义） |
| 一次提交增、删、改名、改成员、改样式 | ❌ 后端目前只有 `add_group` / `edit_group`（不能改名）/ `delete_group` | ⚠️ 仅单组 `edit_group` |

**分析结论：用户的判断方向非常正确——将「预览、编辑、新建」统一进升级版批量编组工作台并清理旧 `GroupEditorDialog` 在产品体验和代码整洁度上都是最优解！** 但为避免退化现有功能，必须同时补齐以下 **3 块关键能力**：

1. **补齐 ① · 载入已有全部分组 + 清晰标识「未分组 / 已删组样品」（直击当前最大痛点）**：
   - 在 `GroupCreateDialog`（可升级/命名为统一编组模式，复用 `ReorderDialog` 基座）打开时，不再从空草稿开始，而是**载入该数据集当前已有的全部分组**到右侧分组表；
   - 左侧样品列表每一项右侧/副文清晰标出所属组（如 `1st`、`2nd`），**不属于任何组的样品（包括刚在目录栏点 `×` 删掉分组后释放出来的样品）显式标记为「未分组」**，并在左侧操作栏增加一个「仅选未分组」快捷按钮（点击即一键勾选所有未分组样品，随后可直接「批量划分」追加新组或「添加为新组」）；
   - 双击组目录某组进入时，自动在右侧分组表高亮选中该组，左侧同步可查看其成员与数值；点击底部 `+` 进入时，自动聚焦新建/未分组样品；
   - 右侧分组表增加「用当前勾选更新选中组成员」操作，实现真正的成员增删改。

2. **补齐 ② · 保留 4 项单组样式覆盖能力（绝不因删旧弹窗丢失样式编辑）**：
   - 在右侧分组表下方新增一块紧凑的**「选中组样式」2×2 `FormGrid` 区**：`颜色 [下拉 + …]`、`线型`、`标记`、`纹理`（直接复用 R1/R2 视觉组件与 `GroupEditorDialog` 的 `_ORIGINAL` 保留未知样式逻辑）；
   - 当右侧选中某一行分组时，下方 4 个控件实时回填并修改该组样式，表格「样式」列同步显示样式小样或线型摘要；未选中任何组时禁用。
   - **这样一来，旧 `GroupEditorDialog` 的全部功能被 100% 覆盖且大幅超越，可以彻底删除 [`panels/group_editor.py`](../../../src/plotlib_gui/panels/group_editor.py) 及其多余接线与预览状态**（同步更新 `docs/gui/gui_components.md`、`gui_preview/` 与测试）。

3. **补齐 ③ · 后端新增 1 个原子动作 `Session.replace_groups(dataset_id, config)`（须按 `CLAUDE.md` 第 7 节先发往来帖确认）**：
   - 原因：统一工作台允许用户在同一次会话里同时完成「删旧组 + 改组名 + 调成员 + 改样式 + 批量加新组」，现有 `add_group` / `edit_group` 无法原子表达（尤其 `edit_group` 不支持改组名，拆分多次调用还可能出现中间态重名冲突）；
   - 设计：`Session.replace_groups(dataset_id, config: dict)` 严格遵守 `CLAUDE.md` 第 5 节「先算好、再提交、再通知」：先用 `Group(entry.dataset, copy.deepcopy(config))` 整体构建并校验（失败时原分组分毫不改），校验通过后替换 `entry.groups` 并发出一次 `'groups'` 通知；
   - `GroupList` 行尾 `×` 删除仍继续走 `Session.delete_group(dataset_id, name)`（轻量单步操作）。

#### 3. 两种落地节奏取舍（供用户拍板）

- **方案甲（推荐 · 一步到位统一架构）**：
  1. 先在 `docs/collab/threads/2026-12-03.md` 发提议帖，后端补 `Session.replace_groups(dataset_id, config)` 与接线（改动很小，~30 行 + 单测）；
  2. 前端同步完成 R6-A（`GroupList` 目录栏改版 + 预览小窗 + 底部大 `+` 卡片）与 R6-B（统一编组工作台：载入已有组 + 未分组标识 + 2×2 单组样式区），并彻底清理旧 `GroupEditorDialog`。
  - *优点*：一步消除两套工具分裂，彻底解决未分组样品与样式编辑痛点，无过渡代码垃圾。
- **方案乙（两步渐进 · 纯前端先行）**：
  1. 先纯前端落地 R6-A（`GroupList` 目录栏改版、行尾 `×` + R4 删除确认、右键菜单、组预览浮窗、底部大 `+` 卡片、8 px 滚动条），此时双击暂仍开旧 `GroupEditorDialog`，大 `+` 开 `GroupCreateDialog`；
  2. 待后端合入 `replace_groups` 后再执行第二步合并工作台并删除 `GroupEditorDialog`。
  - *优点*：前端零等待立刻开工，风险分段可控。

---

### R7 · 目录树分支箭头、图窗状态标记及全应用低分图标的矢量 / 高分重绘

#### 1. 实机截图根因定位与环境实测避坑

对照用户上传的图形目录实机放大截图与全库图标源码，问题根因完全清晰（且全应用共用同一套低分位图根因）：

1. **展开 / 折叠箭头与复选框勾号全部来自 1-bit 低分 XPM 位图**：
   - [`theme/chevron-down.xpm`](../../../src/plotlib_gui/theme/chevron-down.xpm)、`chevron-right.xpm`、`chevron-up.xpm`、`chevron-*-light.xpm` 均为 **`11×6` 像素、1-bit 无透明通道**的 XPM；[`theme/check-mark.xpm`](../../../src/plotlib_gui/theme/check-mark.xpm) 为 **`11×9` 1-bit** XPM；
   - 在 Windows 125% / 150% / 200% DPI 缩放屏上，Qt 对 1× 无抗锯齿位图做拉伸，直接产生严重锯齿与发虚；
   - 此外 [`QTreeWidget#datasetTree`](../../../src/plotlib_gui/theme/plotlib.qss#L349) / `#resultTree` 的 `::branch` 区域未画底部 `1px solid #e5e7eb`，导致实机截图中父节点行底部分隔线在左端断开一截。
2. **图形目录窗口状态标记（截图中的 `□` / `■`）与另外两处自绘图标都是单倍率 1× `QPixmap` + 模糊圆角笔刷**：
   - [`panels/catalog.py` L385-L399](../../../src/plotlib_gui/panels/catalog.py#L385-L399) `_window_indicator()` 直接 `QPixmap(16, 16)`（未设 `devicePixelRatio`）并用 `QPen(ink, 1.5)` 默认连接样式画矩形——1.5 px 半像素笔刷 + 缩放拉伸导致 `9th` 的蓝色方块四角发圆糊边、`1st`–`8th` 的空心框发虚像模糊复选框，明显违背 Minimalist Flat 的 0 px 锐利直角规范；
   - 同类 1× 模糊 `QPixmap` 还存在于 [`panels/figure_window.py` L44](../../../src/plotlib_gui/panels/figure_window.py#L44)（图窗标题栏最小化/最大化/关闭按钮图标）与 [`panels/form_fields.py` L165](../../../src/plotlib_gui/panels/form_fields.py#L165)（色块/线型/标记/纹理样式小样）。
3. **本机 PySide6 环境实测避坑结论（务必遵守）**：
   - 已在本仓库 Python 3.14 + PySide6 环境实测：`QImageReader.supportedImageFormats()` **不包含 `svg`**（不支持在 QSS `image: url(...)` 中直接使用 `.svg` 文件，否则图标将显示为空白）；
   - 同时实测 `QDir.setSearchPaths` 自定义前缀不会自动按 `@2x` 后缀选图；
   - **可靠零依赖方案**：① 树控件分支箭头用 **`QPainter` 矢量直绘**；② Python 生成的 `QIcon` 用 **1× / 2× / 3× 多倍率 `QPixmap`（显式 `setDevicePixelRatio`）**；③ QSS 中 `image: url(...)` 使用 **3× 高分辨率带 Alpha 抗锯齿 PNG**（配合 QSS 固定逻辑 `width` / `height`，在 1×～3× 屏上均平滑清晰）。

#### 2. 明确修改要求

##### A. 矢量重绘目录树分支区 `_CatalogTree.drawBranches()`（[`panels/catalog.py`](../../../src/plotlib_gui/panels/catalog.py)、[`theme/plotlib.qss`](../../../src/plotlib_gui/theme/plotlib.qss)）

- 在已有的 `_CatalogTree(QTreeWidget)` 中重写 `drawBranches(self, painter: QPainter, rect: QRect, index: QModelIndex)`：
  1. **背景与选中态无缝贯通**：检查 `self.selectionModel().isSelected(index)`，选中行填 `#1e40af`，未选中填 `#f8fafc`；
  2. **补齐连续底部分隔线**：在 `rect.bottom()` 绘 1 px `#e5e7eb` 横线（选中行不画灰线，与行主体浑然一体），彻底消除父节点左侧底线断口；
  3. **矢量直绘锐利折线箭头**：当 `self.model().hasChildren(index)` 时，在 `rect` 居中开启 `QPainter.RenderHint.Antialiasing`，以 `QPen(QColor("#ffffff" if selected else "#64748b"), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap, Qt.PenJoinStyle.MiterJoin)` 绘制直角折线（展开态向下 `v` 宽 8 × 高 4.5；折叠态向右 `>` 宽 4.5 × 高 8）；
  4. **清理旧 QSS**：移除 [`plotlib.qss`](../../../src/plotlib_gui/theme/plotlib.qss) 中 `QTreeWidget#datasetTree::branch:has-children:*` 与 `QTreeWidget#resultTree::branch:has-children:*` 的 4 条 `.xpm` `image:` 规则（同时可一并删除不再使用的 `chevron-right.xpm`、`chevron-right-light.xpm`、`chevron-down-light.xpm`）。

##### B. 统一 HiDPI 多倍率 0 px 直角图标助手 `render_hidpi_icon()`（[`theme/qt_theme.py`](../../../src/plotlib_gui/theme/qt_theme.py) + 3 处自绘图标）

- 在 [`qt_theme.py`](../../../src/plotlib_gui/theme/qt_theme.py) 新增共享辅助函数：

  ```python
  def render_hidpi_icon(
      width: int,
      height: int,
      draw: Callable[[QPainter, QIcon.Mode], None],
      modes: Sequence[QIcon.Mode] = (QIcon.Mode.Normal,),
  ) -> QIcon:
      """按 1× / 2× / 3× 逻辑缩放生成清晰 HiDPI QIcon，避免高分屏位图发虚。"""
      icon = QIcon()
      for mode in modes:
          for scale in (1, 2, 3):
              pixmap = QPixmap(width * scale, height * scale)
              pixmap.setDevicePixelRatio(scale)
              pixmap.fill(Qt.GlobalColor.transparent)
              with QPainter(pixmap) as painter:
                  draw(painter, mode)
              icon.addPixmap(pixmap, mode)
      return icon
  ```

- **重绘 `ResultTree._window_indicator()`（[`panels/catalog.py` L385-L399](../../../src/plotlib_gui/panels/catalog.py#L385-L399)）**：
  - 使用 `render_hidpi_icon(16, 16, ..., modes=(QIcon.Mode.Normal, QIcon.Mode.Selected))`，**横竖矩形直线关闭 AA 并用整数像素坐标 `fillRect` 拼框**（杜绝任何 1.5 px 半像素糊边和圆角！），按 Minimalist Flat 语义绘制极锐利的**「迷你窗口图标」**（一眼区分于普通复选框！）：
    - **已打开（非激活）**：`12×10`（左上角 `(2, 3)`）纯直角 1 px/2 px 外框 + 顶部 2 px 实色标题栏条（常规 `#64748b`，选中 `#ffffff`）；
    - **当前激活（`active=True`）**：同尺寸 `12×10` 纯直角实心块（常规 `#1e40af` 实底，或 2 px `#1e40af` 外框 + 顶部 3 px 实条 + `#dbeafe` 浅蓝内腔；推荐纯实心 `#1e40af` 块带内部 1 px 白/浅蓝顶条或干净纯实心 `fillRect(2, 3, 12, 10)`，选中行反白 `#ffffff`），**四个角严格 0 px 刀切直角**；
    - **已隐藏（`hidden=True`）**：同尺寸 `12×10` 像素对齐清晰虚线外框（用精确 `fillRect` 段绘或 `FlatCap` 整数坐标画虚线）；
    - **已关闭（`active is None`）**：透明占位，保持文字左缘对齐。
- **同步升级另两处 1× 模糊图标**：
  - [`panels/figure_window.py` L41-L59](../../../src/plotlib_gui/panels/figure_window.py#L41-L59) `_window_icon()` 改走 `render_hidpi_icon(16, 16, ...)`（`minimize` / `maximize` / `restore` 横竖线关闭 AA 用整数像素对齐、`close` 对角 `×` 开启 AA + `SquareCap`）；
  - [`panels/form_fields.py` L156-L190](../../../src/plotlib_gui/panels/form_fields.py#L156-L190) `style_icon()` 改走 `render_hidpi_icon(20, 20, ...)`（色块 0 px 直角无糊边、线型/标记/纹理在 2×/3× 屏下彻底清晰）。

##### C. 淘汰全应用 1-bit `.xpm`，替换为 3× 抗锯齿 PNG（[`theme/`](../../../src/plotlib_gui/theme/)、[`theme/plotlib.qss`](../../../src/plotlib_gui/theme/plotlib.qss)、[`pyproject.toml`](../../../pyproject.toml)）

1. 用确定性 `QPainter` 脚本（按 3× 像素渲染、开启 `Antialiasing` + `SquareCap` + `MiterJoin`）生成以下 3 枚高清透明背景 PNG，取代全部 6 枚 1-bit `.xpm`：
   - `theme/check-mark.png`（`36×36` px 供 `12×12` 勾选指示器使用：白色 `#ffffff` 锐利直角对勾，居中留合理边距，彻底消除复选框勾号锯齿）；
   - `theme/chevron-down.png`（`33×18` px 供 `11×6` 下拉/步进向下箭头使用：`#64748b` 清晰锐利折线）；
   - `theme/chevron-up.png`（`33×18` px 供 `11×6` 步进向上箭头使用：`#64748b` 清晰锐利折线）。
2. 更新 [`theme/plotlib.qss`](../../../src/plotlib_gui/theme/plotlib.qss) 中全部 `url(plotlibtheme:*.xpm)` 引用为对应的 `.png`（并顺手补上 R5 留下的 1 行微精修：`QTableView#dataPreviewTable QHeaderView { background-color: #f1f5f9; }`，消除少列筛选时表头最右侧暖灰延长区）。
3. **打包清单同步（遵循 `CLAUDE.md` 第 7 节）**：`pyproject.toml` 为前后端共用文件，修改 [`pyproject.toml` L52](../../../pyproject.toml#L52) 将 `plotlib_gui = ["theme/*.qss", "theme/*.xpm"]` 更新为 `plotlib_gui = ["theme/*.qss", "theme/*.png"]` 前，先在 `docs/collab/threads/2026-12-03.md` 留一句简短通知；同时删除已淘汰的 `theme/*.xpm` 文件。

---

## 三、涉及文件快速核对表

| 文件 | 改动摘要 |
| --- | --- |
| [`src/plotlib_gui/theme/qt_theme.py`](../../../src/plotlib_gui/theme/qt_theme.py) | （R1/R2 ✅）`FormGrid` 与 `PlaceholderText`；<br>（R7）新增 `render_hidpi_icon()` 多倍率（1×/2×/3×）高分屏图标绘制助手。 |
| [`src/plotlib_gui/theme/plotlib.qss`](../../../src/plotlib_gui/theme/plotlib.qss) | （R1/R2/R4/R5 ✅）已完成；<br>（R7）移除树分支 4 条 `.xpm` 规则、其余 `*.xpm` 引用全部切换为 3× 抗锯齿 `*.png`；顺手补 `QTableView#dataPreviewTable QHeaderView { background-color: #f1f5f9; }`；<br>（R6 下一步）新增组预览浮窗与底部 `+` 新建卡片样式。 |
| [`src/plotlib_gui/theme/*.png`](../../../src/plotlib_gui/theme/) · [`pyproject.toml`](../../../pyproject.toml) | （R7）以 3× 抗锯齿 `check-mark.png`、`chevron-down.png`、`chevron-up.png` 取代全部 6 枚 1-bit `.xpm`，并按第 7 节通知后同步 `pyproject.toml` L52 `package-data`。 |
| [`src/plotlib_gui/panels/collect.py`](../../../src/plotlib_gui/panels/collect.py) | （R1/R2 ✅）`_source_panel` 合并为 `FormGrid`，浏览按钮贴底、分栏 `6:6`、补完整路径悬停提示。 |
| [`src/plotlib_gui/panels/file_dialogs.py`](../../../src/plotlib_gui/panels/file_dialogs.py) | （R1/R2 ✅）`ImportDialog`、`ExportDialog` 换用 `FormGrid` 与 `make_input_row`。 |
| [`src/plotlib_gui/panels/group_editor.py`](../../../src/plotlib_gui/panels/group_editor.py) | （R1/R2 ✅）`name_row`、`color_layout` 贴底；`style_form` 换用 `FormGrid`；（R6 方案甲确认后）合并进统一编组工作台并退役清理。 |
| [`src/plotlib_gui/panels/curve_plot_form.py`](../../../src/plotlib_gui/panels/curve_plot_form.py) | （R1/R2 ✅）全部表单换用 `FormGrid`，范围与后端行贴底。 |
| [`src/plotlib_gui/panels/bar_plot_form.py`](../../../src/plotlib_gui/panels/bar_plot_form.py) | （R1/R2 ✅）`ChannelOrder` 挑选行贴底；全部表单换用 `FormGrid`。 |
| [`src/plotlib_gui/panels/plot_style_dialog.py`](../../../src/plotlib_gui/panels/plot_style_dialog.py) | （R1/R2 ✅）`AppearanceForm`、`AxisForm` 换用 `FormGrid`。 |
| [`src/plotlib_gui/panels/data_views.py`](../../../src/plotlib_gui/panels/data_views.py) | （R1/R2/R5 ✅）两行式水平表头 `_PreviewHeader` 与多选勾选筛选 `_CheckFilterButton`。 |
| [`src/plotlib_gui/panels/reorder.py`](../../../src/plotlib_gui/panels/reorder.py) | （R1/R2 ✅）分组控制行贴底对齐；<br>（R6 下一步）升级为统一编组工作台：载入已有分组、标出未分组样品、支持成员更新与 2×2 单组样式编辑区。 |
| [`src/plotlib_gui/panels/figure_window.py`](../../../src/plotlib_gui/panels/figure_window.py) | （R3 ✅）`cascade_subwindows(area)`；<br>（R7）`_window_icon()` 升级为 `render_hidpi_icon()` 多倍率清晰绘制。 |
| [`src/plotlib_gui/panels/form_fields.py`](../../../src/plotlib_gui/panels/form_fields.py) | （R7）`style_icon()` 升级为 `render_hidpi_icon()` 多倍率清晰绘制。 |
| [`src/plotlib_gui/main_window.py`](../../../src/plotlib_gui/main_window.py) | （R3 ✅）L124「层叠窗口」动作改接 `cascade_subwindows(self.mdi_area)`。 |
| [`src/plotlib_gui/panels/feedback.py`](../../../src/plotlib_gui/panels/feedback.py) | （R4 ✅）`ErrorDialog` 分层排版与高亮、`StatusStrip` 语义底纹与竖分隔线。 |
| [`src/plotlib_gui/panels/catalog.py`](../../../src/plotlib_gui/panels/catalog.py) | （R4 ✅）数据集与分组删除确认弹窗；<br>（R7）`_CatalogTree.drawBranches()` 矢量直绘锐利箭头与贯通底线；`_window_indicator()` 改用 `render_hidpi_icon()` 0 px 直角迷你窗口重绘；<br>（R6 下一步）`GroupList` 目录栏重构。 |
| [`src/plotlib_gui/session.py`](../../../src/plotlib_gui/session.py) · [`wiring.py`](../../../src/plotlib_gui/wiring.py) | （R6 方案甲 · 后端协作）新增原子 `Session.replace_groups(dataset_id, config)` 动作及接线，并在 `GroupList` 同步 `samples` 供预览浮窗显示完整样品名。 |
| [`src/plotlib_gui/i18n/messages/zh-CN.json`](../../../src/plotlib_gui/i18n/messages/zh-CN.json) · [`en.json`](../../../src/plotlib_gui/i18n/messages/en.json) | （R4/R5 ✅）已完成；（R6）组预览/右键/新建与未分组提示双语键。 |
| [`gui_preview/_preview_all_windows.py`](../../../gui_preview/_preview_all_windows.py) | （R5 ✅）已完成；（R6）更新组目录与统一编组工作台预览。 |
| [`tests/gui/test_gui_panels.py`](../../../tests/gui/test_gui_panels.py) | （R3/R4/R5 ✅）已完成；（R7）补 HiDPI 图标多倍率与 `ResultTree` 图标检查；（R6）组目录交互与统一编组工作台测试。 |
| [`docs/gui/gui_plan.md`](../../gui/gui_plan.md#351-前端样式与组件规范) | 第 3.5.1 节同步记录各项规范更新。 |

---

## 四、验收清单（交付后逐项复核）

- [x] **自动化检查（R1/R2 范围）**：`pyright src/plotlib_gui tests/gui` 0 错误；`tests/gui/test_gui_panels.py`、`tests/gui/test_gui_preprocessing.py` 27 项全过，`tests/gui/test_gui_wiring.py` 13 项全过（离屏 WebEngine 偶发 GPU 上下文崩溃为已知环境问题，与本批改动无关）。
- [x] **四套 2× 截图全量重出**：已复核 [`output/gui-input-refine-2026-12-03/`](../../../output/gui-input-refine-2026-12-03/) 下中英文常规/紧凑截图及前后对比图、7 态输入状态图、主题预览图，无截断、无遮挡、无异常拉伸空隙。
- [x] **R1 全应用对齐复核**（已逐图实查 `collect-before-after`、`curve-before-after`、`08-import`、`11-group-edit`、`17-bar`、`18-bar-series-styles`、`20-appearance-lines`、`24-axis-x`、`27-data-preview`、`29-export-png`、`33-derive-samples`、`zh-CN-compact/35-collect-raw-files`、`en-compact/35-collect-raw-files`、`en-compact/12-curve-line`）：
  - 全应用所有表单标签统一 13 px / 500，文字底边与右侧输入控件 2 px 底线像素级平齐，无上浮；
  - 全部行内按钮（`浏览…`、`…`、`添加`、`重新划分`）上下沿及底边均与同行输入控件严格平齐；
  - `CollectWizard`「输入目录 / 文件类型 / 跳过开头行数」三行左齐、底齐、下拉与步进同宽 160 px，完整路径已同步悬停提示；
  - `AppearanceForm` 少量字段页（如线条页）贴顶紧凑不纵向扯散；条件隐藏字段收起不留空行。
- [x] **R2 全应用输入视觉复核**：
  - `input-states-2x.png` 与各窗实查确认：`#F1F5F9` 底纹、`#EFF6FF` + `#3B82F6` 聚焦态、`#1E3A8A` 深蓝墨水 + 14 px 等宽字体（带思源黑体中文回退）、`#94A3B8` 占位符、`#CBD5E1` 1 px 只读底线（`padding-bottom: 4px` 保持 32 px 等高）全部到位；
  - `QLineEdit`、`QComboBox`、`QSpinBox`、`ColorField` 文字距底边紧凑一致、左缩进 8 px 一致、总高 32 px 一致；
  - `collectChannels` 表格内列号 `QSpinBox` 与 `reorderToolbar` 工具栏 `QSpinBox` 专用规则完好保留；
  - 中英文混排及 `g / y / p` 降部字符无任何底部裁切。
- [x] **R3 层叠窗口复核**（✅ 2026-12-03 通过复验）：
  - 实查 [`zh-CN/18-figures-cascade.png`](../../../output/gui-refine-r34-2026-12-03/zh-CN/18-figures-cascade.png) 与 [`zh-CN-compact/18-figures-cascade.png`](../../../output/gui-refine-r34-2026-12-03/zh-CN-compact/18-figures-cascade.png)：常规与紧凑主窗口下三张图窗均完整落在绘图区视口内，右下角缩放手柄清晰可见，每张后排图窗的 36 px 标题栏完整露出；
  - 代码复核 `cascade_subwindows()` 兼顾了最小化停靠区上边界、多列分排、空间不足自动收紧步距、隐藏/最小化保持与激活窗恢复；`test_gui_panels.py` 回归测试全过，Pyright 0 错误。
- [x] **R4 错误详情、确认通知弹窗与状态通知条复核**（✅ 2026-12-03 修订后全部通过复验）：
  - [x] `03-workspace-success.png` / `04-workspace-error.png`：成功极浅绿底 + 2 px 绿顶边、错误极浅红底 + 2 px 红顶边 + 红边白底 `查看详情…` + 1 px 竖分隔线均到位；
  - [x] `07-dataset-delete-confirmation.png` 与 `11-group-delete-confirmation.png`：数据集和分组删除确认均采用白底 2 px 深框、主副文案层级、「删除」暗红危险钮 vs 「取消」中性默认钮；
  - [x] `zh-CN/37-error-details.png` 与 `en/37-error-details.png`：滚动条已严丝合缝贴合外框，12 px 文档内留白清晰，`ValueError` 行完整露出不再被遮挡；
  - [x] `QListWidget#groupList QScrollBar:vertical` 已接入 8 px 扁平滚动条；
  - [x] 兼容性：`test_gui_panels.py` + `test_gui_preprocessing.py` 32 项、`test_gui_wiring.py` 13 项全绿，`ErrorDialog` 原文与复制一致。
- [x] **R5 数据预览双行表头与多选勾选筛选复核**（✅ 2026-12-03 通过复验）：
  - 实查 [`zh-CN/31-data-preview.png`](../../../output/gui-refine-r5-2026-12-03/zh-CN/31-data-preview.png)、[`zh-CN/32-data-preview-filtered.png`](../../../output/gui-refine-r5-2026-12-03/zh-CN/32-data-preview-filtered.png)、[`zh-CN/33-data-preview-sample-filter.png`](../../../output/gui-refine-r5-2026-12-03/zh-CN/33-data-preview-sample-filter.png)、[`zh-CN/34-data-preview-empty-selection.png`](../../../output/gui-refine-r5-2026-12-03/zh-CN/34-data-preview-empty-selection.png)、[`eis-many-samples-popup.png`](../../../output/gui-refine-r5-2026-12-03/eis-many-samples-popup.png) 以及英文紧凑变体：
  - 两行表头上行样品名、下行单位各自独立省略，长样品名 `AI_100uA_1h-rev-neg...` 绝不挤掉 `Time (s)` / `Voltage (V)` / `Frequency (Hz)` / `Force (N)`，跨样品首列有清晰的 2 px 边界竖线与极淡交替底色；
  - 样品/通道多选勾选弹窗 0 px 直角、配 `全选 / 清除勾选 / 反选`、连续勾选不自动关闭并实时刷新交集、全取消切换空态提示、计数摘要与 R2 底纹外观完美一致；新增单测通过、Pyright 0 错误。
- [x] **R6 编组目录栏大改版、统一编组工作台与 R6-P1～P5 精修复核**（✅ 2026-12-04 全部通过复验）：
  - 组目录栏已移除顶部「编辑… / 删除」按钮，改为底部固定分层摘要卡（`#f1f5f9` 标题条 + 计数 + 样式小样 + 等宽双列成员列表 + 8 px 滚动条）、双击/回车编辑、行尾独立 36 px 竖线隔离区 + 垂直居中 24 px 方框 `×` 删除（带 R4 确认弹窗及悬停手型光标）、全功能右键菜单与底部大 `+` 卡片；
  - 统一编组工作台载入已有全部分组、清晰标识多组归属与未分组样品、按钮排布规整（左栏 2×2 等宽网格 + 右栏单排「根据勾选更新此组」）、查看数值默认预选全部勾选样品、`ColorField` 与 `_CheckFilterButton` 左内边距 0 px 对齐 `QComboBox`，后端 `Session.replace_groups` 原子校验与唯一工作台接线全部验证通过；可进入第 4 步旧组件清理。
- [x] **R7 目录树箭头、图窗状态标记与全应用高分图标重绘复核**（✅ 2026-12-03 通过复验）：
  - 实查 [`output/gui-refine-r7-2026-12-03/`](../../../output/gui-refine-r7-2026-12-03/) 下 `05-dataset-catalog.png`、`17-results-and-figures.png`、`38-figure-hidden.png`、`10-groups.png`、`33-data-preview-sample-filter.png`、`32-data-preview-filtered.png`：
  - 数据集栏与图形栏分支展开/折叠箭头为矢量直绘锐利折线、选中行反白高对比、父节点底部分隔线从左到右无缝贯通；
  - 图形栏 `ResultTree` 窗口状态图标为 0 px 刀切直角迷你窗口（激活纯实心蓝块、打开带 2 px 顶栏空心框、隐藏像素对齐虚线框，零圆角糊边）；
  - 全应用复选框白色勾号、下拉/步进箭头、图窗标题栏图标、样式小样在高分屏下均锐利清晰；全库 `.xpm` 残留为 0，[`pyproject.toml` L52](../../../pyproject.toml#L52) 已同步为 `theme/*.png`；数据预览表头右端延展区已同步为 `#f1f5f9`。
- [x] **主题预览与文档同步（R1～R7 范围）**：`theme-preview-2x.png` 视觉协调；`docs/gui/gui_plan.md` 3.5.1、`docs/gui/gui_log/2026-12-03.md`、`docs/gui/gui_log/2026-12-04.md`、`docs/reviews/README.md` 与 `2026-12-03_GUI_refine_gpt_reply.md` 均已同步归档。

---

## 五、R1 / R2 复验结论（2026-12-03）

**结论：R1、R2 全部通过复验，可以直接合入使用。**

- **亮点**：前端除严格落实 `FormGrid` + `make_input_row` 和全套输入视觉配方外，还主动补了三处极细致的细节：
  1. `QLineEdit:read-only` 底线改为 1 px 时同步把 `padding-bottom` 补为 4 px，保持 32 px 总高零抖动；
  2. `QSpinBox::down-button` 增加 `margin-bottom: 2px`，避免悬停背景盖住 2 px 底线；
  3. Windows 离屏环境未枚举系统 `Consolas` 时自动从 `WINDIR/Fonts/consola.ttf` 注册，同时曲线设置最小宽度微调至 848 px 保障英文紧凑布局不截断。
- **非阻塞观察**：英文紧凑最小窗宽（`810 px`）下，`CollectWizard` 因 `Skip Leading Rows` 标签较长导致 `Source Folder` 输入框偏窄（已配完整路径悬停提示，常规中文及常规英文均充裕，无需返工）。
- **待办**：R3 已通过复验；R4 留 2 处极小收尾（`#errorDetailsText` 滚条贴边不遮字 + `groupList` 滚条与组删除确认）可随 R5 顺手修完；R5、R6 按用户节奏推进。

---

## 六、R3 / R4 复验结论（2026-12-03）

- **R3（层叠窗口）**：**✅ 全部通过复验**。常规与紧凑主窗口 2× 截图（[`zh-CN/18-figures-cascade.png`](../../../output/gui-refine-r34-2026-12-03/zh-CN/18-figures-cascade.png)、[`zh-CN-compact/18-figures-cascade.png`](../../../output/gui-refine-r34-2026-12-03/zh-CN-compact/18-figures-cascade.png)）表现干净利落，所有图窗均在视口内、缩放手柄可见、后排 36 px 标题栏完整露出；`cascade_subwindows()` 还优雅兼容了最小化停靠区与多列折回；测试全绿、Pyright 0 错误。
- **R4（错误详情与通知反馈）**：**⚠️ 主体效果非常出色，需 2 处极小收尾**：
  1. **必修（2 行代码）**：`QPlainTextEdit#errorDetailsText` 在 [`plotlib.qss` L156](../../../src/plotlib_gui/theme/plotlib.qss#L156) 写了 `padding: 10px 12px`，导致 Qt 把横纵滚动条向内推了 10–12 px 浮在框内，在 [`en/34-error-details.png`](../../../output/gui-refine-r34-2026-12-03/en/34-error-details.png) 中横向滚条压住了 `ValueError` 行底半截文字。改为 QSS 设 `padding: 0;` + [`feedback.py`](../../../src/plotlib_gui/panels/feedback.py) 中设 `self._text.document().setDocumentMargin(12)`，即可让滚动条严格贴合边框且保留文本四周 12 px 留白；
  2. **补齐（因 16:36 新增补充项的时间差）**：在 [`plotlib.qss`](../../../src/plotlib_gui/theme/plotlib.qss) 补上 `QListWidget#groupList QScrollBar:vertical` 8 px 扁平滚动条，并在 `GroupList._delete_group()` 接入同款 R4 删除确认弹窗（可和 R5 一起做）。
- **验证结果**：`pyright src/plotlib_gui tests/gui` 0 错误；`test_gui_panels.py` + `test_gui_preprocessing.py` **30 passed**；`test_gui_wiring.py` **13 passed**。

---

## 七、R5 与 R4 复验修订结论（2026-12-03）

**结论：R1～R5 全部通过复验，可以直接合入使用。**

- **R4 两处收尾已完全闭环**：
  - [`zh-CN/37-error-details.png`](../../../output/gui-refine-r5-2026-12-03/zh-CN/37-error-details.png) 与 [`en/37-error-details.png`](../../../output/gui-refine-r5-2026-12-03/en/37-error-details.png) 中横纵滚动条已完全贴合边框，12 px 文档内距清朗，`ValueError` 行完整清晰无遮挡；
  - [`zh-CN/11-group-delete-confirmation.png`](../../../output/gui-refine-r5-2026-12-03/zh-CN/11-group-delete-confirmation.png) 与数据集删除确认风格完全统一；`QListWidget#groupList QScrollBar:vertical` 已接入 8 px 扁平滚动条。
- **R5 数据预览表现优异**：
  - 双行表头（上行样品名、下行单位独立省略 + 跨样品 2 px 边界竖线 + 极淡交替底色）彻底解决长样品名挤掉单位的痛点；
  - 多选勾选筛选（[`eis-many-samples-popup.png`](../../../output/gui-refine-r5-2026-12-03/eis-many-samples-popup.png)、[`zh-CN/32-data-preview-filtered.png`](../../../output/gui-refine-r5-2026-12-03/zh-CN/32-data-preview-filtered.png)、[`zh-CN/34-data-preview-empty-selection.png`](../../../output/gui-refine-r5-2026-12-03/zh-CN/34-data-preview-empty-selection.png)）在中英文常规及紧凑态均整洁无截断；
  - **1 处极细微非阻塞观察**：筛选后仅剩少量列（如 `32-data-preview-filtered.png` 仅 4 列）时，水平表头最右侧空白延长区仍为 Qt 默认浅暖灰，日后可在 `plotlib.qss` 顺手加一行 `QTableView#dataPreviewTable QHeaderView { background-color: #f1f5f9; }` 统一成冷灰蓝底，不影响本批通过。
- **验证结果**：`pyright src/plotlib_gui tests/gui` **0 错误**；`test_gui_panels.py` + `test_gui_preprocessing.py` **32 passed**；`test_gui_wiring.py` **13 passed**。
- **下一步**：见 R7 复验与 R6 规划。

---

## 八、R7 高分屏图标重绘复验结论（2026-12-03）

**结论：R7 全部通过复验（至此 R1～R5、R7 已全部闭环通过，前端在用量耗尽前已将代码、静态资源、四套 2× 预览、回复文档及 `gui_log` 完整收尾）。**

- **源码与资源复核**：
  - [`src/plotlib_gui/panels/catalog.py`](../../../src/plotlib_gui/panels/catalog.py#L74-L96) `_CatalogTree.drawBranches()`：矢量直绘锐利折线箭头（含多级缩进与 RTL 方向兼容）、选中行反白贯通，并补齐了父节点左侧 1 px 连续底部分隔线；
  - [`src/plotlib_gui/panels/catalog.py`](../../../src/plotlib_gui/panels/catalog.py#L410-L431) `_window_indicator()`：已接入 `render_hidpi_icon(16, 16, ...)`，纯整数 `fillRect` 绘出 0 px 刀切直角迷你窗口（激活实心 `#1e40af`、已打开带 2 px 顶栏空心框、已隐藏像素对齐虚线框、已关闭空白占位，选中态统一反白）；
  - [`src/plotlib_gui/theme/`](../../../src/plotlib_gui/theme/)：6 枚旧 1-bit `.xpm` 已彻底清除，替换为 3× 抗锯齿 PNG（`check-mark.png`、`chevron-down.png`、`chevron-up.png`）；全库 `.xpm` 残留扫描为 **0**；[`pyproject.toml` L52](../../../pyproject.toml#L52) 已同步更新为 `plotlib_gui = ["theme/*.qss", "theme/*.png"]`。
- **2× 离屏截图实查**（[`output/gui-refine-r7-2026-12-03/zh-CN/`](../../../output/gui-refine-r7-2026-12-03/zh-CN/)）：
  - [`05-dataset-catalog.png`](../../../output/gui-refine-r7-2026-12-03/zh-CN/05-dataset-catalog.png) 与 [`17-results-and-figures.png`](../../../output/gui-refine-r7-2026-12-03/zh-CN/17-results-and-figures.png)：目录树展开/折叠箭头锐利、选中行反白清晰、行底线从左至右无断口；图形栏窗口图标和图窗标题栏图标（`—`、`□`、`×`）均零锯齿；
  - [`38-figure-hidden.png`](../../../output/gui-refine-r7-2026-12-03/zh-CN/38-figure-hidden.png) 与 [`10-groups.png`](../../../output/gui-refine-r7-2026-12-03/zh-CN/10-groups.png)：隐藏图窗虚线迷你窗框像素对齐、组样式小样在 2× 下清晰锐利；
  - [`33-data-preview-sample-filter.png`](../../../output/gui-refine-r7-2026-12-03/zh-CN/33-data-preview-sample-filter.png) 与 [`32-data-preview-filtered.png`](../../../output/gui-refine-r7-2026-12-03/zh-CN/32-data-preview-filtered.png)：勾选框内白色对勾与下拉箭头平滑抗锯齿，同时顺手修好了 R5 留下的表头右端延展区底色（统一 `#f1f5f9`）。
- **全量自动化验证结果（由第三方代跑完成）**：
  - `pyright src/plotlib src/plotlib_gui src/plotlib_prep tests`：**0 errors, 0 warnings, 0 informations**；
  - GUI 单元测试（`test_gui_panels.py`、`test_gui_preprocessing.py`、`test_gui_figure_windows.py`、`test_gui_forms.py`、`test_gui_session.py`、`test_gui_views.py`）：**60 passed**（8.21s）；
  - GUI 接线测试（`test_gui_wiring.py`）：**13 passed**（含离屏 `--disable-gpu`）；
  - 核心/预处理/工具全量非渲染测试（`pytest -m "not render" tests/kernel tests/prep tests/tools`）：**632 passed, 8 deselected**（59.32s）；
  - **去重合计：705 passed, 0 failed**。
- **待人工点验与下一步**：
  - 前端在回复文档中备注的「Windows 实机 DPI 缩放（125%/150%）及选中态」建议重启本地 GUI 窗口顺眼核对一遍；
  - R6 验收与精修见下文第九节。

---

## 九、R6 统一编组工作台首轮验收与 R6-精修指令（2026-12-04）

### 1. R6 第 1～3 步代码与自动化验收结论

**功能与架构结论：✅ R6 第 1 步（后端保存动作）、第 2 步（前端统一工作台与组目录重构）、第 3 步（后端唯一工作台接线）核心代码与逻辑全部通过验收。**

- **代码审查核对**：
  - [`session.py` L261-289](../../../src/plotlib_gui/session.py#L261-L289) `Session.replace_groups()`：底稿按有序列表比较（捕获组序变化），先整份构造并校验新 `Group`、通过后再用 `replace()` 原子替换并单次发 `'groups'` 通知，严格遵守「先算好、再提交、再通知」；
  - [`views.py` L156-185](../../../src/plotlib_gui/views.py#L156-L185) `group_planner(..., names=...)`：支持按工作台当前草稿组名计算 `GroupBuilder.next_start`，彻底避免换掉 `Group` 后旧引用过期的问题；
  - [`wiring.py` L150-176、L275-340](../../../src/plotlib_gui/wiring.py#L275-L340)：全局唯一 `GroupWorkbenchDialog`、同数据集只换选中组保草稿、换数据集调用 `confirm_discard()`、外部改动保护（干净重读、有改动保草稿交底稿拦截）、删数据集先清空草稿再关窗、保存成功回读并保留原选中组（含改名场景），状态机严密无漏洞；
  - [`panels/reorder.py` L576-860](../../../src/plotlib_gui/panels/reorder.py#L576-L860) `GroupWorkbenchDialog`：支持样品跨组归属显示、`仅勾选未分组`、成员顺序与组序调整、4 项样式覆盖与自定义键/未知样式保留、行内改名实时触发脏状态检测。
- **全量自动化验证（第三方实跑通过）**：
  - `pyright src/plotlib src/plotlib_gui src/plotlib_prep tests`：**0 errors, 0 warnings, 0 informations**；
  - GUI 全量 7 个测试文件（含新增唯一工作台接线测试与面板测试）：**76 passed**（10.86s）；
  - 内核 + 预处理 + 工具非渲染全量测试（`pytest -m "not render" tests/kernel tests/prep tests/tools`）：**633 passed, 8 deselected**（55.18s）；
  - **合计：709 passed, 0 failed**。

### 2. R6-精修指令（合并用户实机反馈 + 审查补充，纯前端可一次闭环）

对照用户 3 张实机截图与 [`output/gui-refine-r6-2026-12-03/`](../../../output/gui-refine-r6-2026-12-03/) 2× 预览及源码，以下 **5 项精修（R6-P1～P5）**均不涉及后端接口变动，请前端在本轮一并修改到位后再进入第 4 步旧组件清理：

#### R6-P1 · 组目录行尾 `×` 删除区视觉隔离与垂直居中空心方框按键（[`panels/catalog.py` L266-372](../../../src/plotlib_gui/panels/catalog.py#L266-L372)）

- **实机问题**：当前 `delete_rect` 为 `QRect(row.right() - 28, row.top() + 4, 24, 24)`，仅在行顶右侧紧贴样式小样画了一个 6×6 px 的裸 `×`，既没有竖线隔离也没有按键框体，与左侧的线型小样（`—`、`--`）及叉号标记（`×`）高度一致、颜色一致，极易混淆成「第 5 个样式图标」；另外 `_GroupRows` 虽开了 `setMouseTracking(True)`，但未重写 `mouseMoveEvent` / `leaveEvent` 触发局部重绘，且 `paint()` 中 `mapFromGlobal` 用了 `option.widget` 而非 `viewport()` 坐标。
- **精确修改要求**：
  1. **右侧独立删除槽 + 1 px 竖线隔离**：在每行右侧划出固定 **`36 px` 宽**的操作列（`divider_x = row.right() - 36`），沿 `divider_x` 绘制 1 px 细竖分隔线，上下各留 `8 px` 呼吸边距（`y` 从 `row.top() + 8` 到 `row.bottom() - 8`；未选中态 `#e2e8f0`，选中态 `QColor(255, 255, 255, 90)`）；
  2. **垂直居中 24×24 px 的 0 px 直角空心方框 `×` 按键**：
     - `delete_rect(row)` 改为整行 `54 px` 高度中**严格垂直居中**：`QRect(row.right() - 30, row.top() + (row.height() - 24) // 2, 24, 24)`（距右缘 6 px、距竖线 6 px）；
     - 关闭 AA 用整数坐标 `fillRect` 绘 1 px 锐利 0 px 直角边框（杜绝半像素糊边），内部开启 AA 以 `1.5 px`、`SquareCap` 绘 `center ± 4 px`（8×8 px）清晰 `×`：
       - **未选中常态**：底色 `#f8fafc`，1 px 边框 `#cbd5e1`，`×` 色 `#64748b`；
       - **未选中悬停 `×`**：底色 `#fef2f2`，1 px 边框 `#9f2d20`，`×` 色 `#9f2d20`（明确危险操作语义）；
       - **选中行常态**：透明底，1 px 边框 `QColor(255, 255, 255, 140)`，`×` 色 `#ffffff`；
       - **选中行悬停 `×`**：底色 `#9f2d20`，1 px 边框 `#ffffff`，`×` 色 `#ffffff`；
  3. **左侧内容避让与悬停实时重绘**：
     - 样式小样组左移至竖分隔线以左 `8 px`（最右一枚小样左缘 `divider_x - 8 - 20`），`name_width` 与第二行 `members` 文本宽均限制在 `divider_x - 8 - rect.x()` 内，防止成员文字越过竖线；
     - 在 `_GroupRows` 补 `mouseMoveEvent` / `leaveEvent` 记录当前悬停删除热区的行，移入/移出 `delete_rect` 时局部刷新对应行并切 `PointingHandCursor`，`paint()` 中悬停判断统一基于 `viewport()` 坐标（或直接读 `_GroupRows` 悬停状态）。

#### R6-P2 · 组目录底部固定预览框（摘要卡）分层排版与等宽数据样式（[`panels/catalog.py` L404-506](../../../src/plotlib_gui/panels/catalog.py#L404-L506)、[`theme/plotlib.qss` L378-382、L461-519](../../../src/plotlib_gui/theme/plotlib.qss#L378-L382)）

- **实机问题**：当前固定预览框标题行与成员列表混在同一白底中无底纹分层、无分隔线，成员文本用普通正文无衬线字体直接拼 `0 · AI_100uA_1h-rev-neg.txt` 缺乏层次感，下方常留大段空白；且 `QListWidget#groupSummaryMembers` 遗漏在 `plotlib.qss` 的 8 px 扁平滚动条规则外，成员多于 3 个时会回退到原生带箭头灰滚动条。
- **精确修改要求**（参照 R4 错误摘要卡 + R2 输入框/日志等宽数据排版）：
  1. **上下两段清晰分层**：外框 `QFrame#groupSummaryCard`（保持 `2px solid #0f172a` 0 px 直角，外布局 `contentsMargins(0, 0, 0, 0)`、`spacing(0)`）：
     - **顶部标题条**（`QFrame#groupSummaryHeader`）：浅灰蓝底 `#f1f5f9` + 底部 `1px solid #cbd5e1` 分隔线 + `padding: 6px 10px`；左侧显示组名（`14px`、`font-weight: 600`、`#0f172a`）+ 次级成员计数（如 `2 个样品` / `2 samples`，`12px`、`#64748b`），右侧放样式小样（20×20，间距 `4px`）；
     - **下方成员区**（`QListWidget#groupSummaryMembers`）：白/极浅底 `#f8fafc`，采用与输入框及错误日志一致的**等宽数据字体栈**（`"SF Mono", "Menlo", "Cascadia Mono", "Consolas", ..., "Source Han Sans CN", monospace`），`13px`；
  2. **成员行层次与行高**：
     - 给 `_summary_members` 配轻量行绘制（或格式化 delegate）：每行高 `24px`、底边 `1px solid #e5e7eb` 淡分隔线（或极淡交替行 `#f8fafc` / `#f1f5f9`）；左侧固定宽度编号徽标区（宽 `26–28px`，浅蓝灰底 `#e9eff6` 或右对齐深蓝 `#1e40af` `font-weight: 600` 仅放样品号如 `0`、`1`）+ `8px` 间距 + 右侧完整样品名（主墨色 `#0f172a`、`ElideRight` + 完整悬停 tooltip），彻底区分「样品编号」与「样品名称」；
     - 列表高度按成员数在 `52px`～`96px` 间自适应（或紧凑贴合 `min(max(count, 2), 4) * 24 + 4` px），避免 2 个样品下方留大片空白；
  3. **补齐 8 px 扁平滚动条**：把 `QListWidget#groupSummaryMembers QScrollBar:vertical`（及其 `::handle`、`::add-line`、`::sub-line`、`::add-page`、`::sub-page`）纳入 `plotlib.qss` 8 px 无箭头扁平滚动条规则。

#### R6-P3 · 编组工作台按钮对齐成规整矩形/单排 + 文案改为「根据勾选更新此组」（[`panels/reorder.py` L146-254、L589-649](../../../src/plotlib_gui/panels/reorder.py#L589-L649)、[`i18n/messages/*.json`](../../../src/plotlib_gui/i18n/messages/)）

- **实机问题**：左侧样品栏下方的 `全选`、`清除勾选`、`反选` 与下一行孤零零的 `仅勾选未分组` 宽窄参差；右侧分组栏下方的 `添加为新组`、`移除组` 与下一行的 `用勾选更新成员`、`上移`、`下移` 分散两行四角，缺乏秩序感。
- **精确修改要求**：
  1. **左侧「样品」栏选择按钮 → 规整 `2×2` 等宽满幅矩形网格**（`QGridLayout`，`spacing = 8`，两列 `setColumnStretch(0, 1)` / `setColumnStretch(1, 1)`，每个按钮横向 `Expanding` 与上方列表左右框线严格对齐）：
     - 第 1 行：`[ 全选 ]` | `[ 清除勾选 ]`
     - 第 2 行：`[ 反选 ]` | `[ 仅勾选未分组 ]`（英文可保持 `Only Ungrouped` / `Check only ungrouped`，确保紧凑窗不截断）；
     - 顺手将列表上方的 `[ 按名称排序 ]` | `[ 重置顺序 ]` 也改为同宽 `1:1` 满幅双列，上下框线首尾严丝合缝构成规整矩形；
  2. **右侧「分组」栏操作按钮 → 合并为整齐单排**（在 `GroupWorkbenchDialog` 中，把 `添加为新组`、`根据勾选更新此组`、`移除组` 与右侧 `上移`、`下移` 统一放入同一行 `QHBoxLayout`，`spacing = 8`，中段用 `addStretch(1)` 分隔左右语义组；既视觉规整零散乱，又释放一整行高度给分组表格）：
     - 中文文案总宽实测约 `450 px`（右栏紧凑内宽 `494 px` 绰绰有余）；
     - 英文文案建议同步精简紧凑以保证 `en-compact` 单排不溢出：`Add Group`、`Update Group`、`Remove`、`Up`、`Down`（按钮 `toolTip` 保留完整说明）；若保留长文案则将工作台 `minimumWidth` 微增至容纳单排或改用严格满幅的 2 行对齐网格，务必以中英文常规+紧凑 2× 截图实测零截断为准；
  3. **文案修改**：
     - [`zh-CN.json`](../../../src/plotlib_gui/i18n/messages/zh-CN.json)：`"group_workbench.update_members"` 改为 **`"根据勾选更新此组"`**；
     - [`en.json`](../../../src/plotlib_gui/i18n/messages/en.json)：同步更新为 `"Update Group"`（tooltip `"group_workbench.member_order"` 保持完整描述不变）。

#### R6-P4 · 从组目录进入工作台时「查看数值…」默认打开已勾选样品（含左下角联动）（[`panels/reorder.py` L361-371、L508-525、L666-678](../../../src/plotlib_gui/panels/reorder.py#L666-L678)）

- **实机问题**：通过「组」目录双击某组（例如 `实验组`，成员为 `Run6, Run1`）进入工作台时，左侧复选框已正确勾选 `Run6, Run1`，但列表高亮焦点仍停在首行 `Run10 · Reference`（样品 0，并不在 `实验组` 内！），左下角仍显示 `Run10 · Reference / 样品 0`，点「查看数值…」只打开样品 0 的单列数据，违和感极强。
- **推荐交互逻辑（仅作用于 `GroupWorkbenchDialog`，保持 `ReorderDialog` 原行为及单测不变）**：
  1. **`GroupWorkbenchDialog._open_preview()` 重写为「优先查看已勾选样品」**：
     - 读取 `targets = self._checked_samples()`；若为空（用户刚点「清除勾选」），回退到当前高亮焦点行 `[self._sample_id(current)]`；若均为空则禁用按钮；
     - 创建 `DataPreview(self)` 时传入**完整 `self._preview_columns`**，并调用 **`dialog.set_selected_samples(targets)`**（窗口标题显示数据集名或当前选中组名），使弹窗默认展示**全部已勾选样品（刚进入某组时即该组全部成员）的所有通道**，同时允许用户在预览窗内通过 R5 多选下拉自由勾选/对比其他样品！
  2. **左下角摘要区与列表滚动同步联动**：
     - `select_group(name)` 在勾选目标样品后，自动将 `self._sample_list` 滚动并定位当前行到**首个勾选样品**（若无勾选则保留首位），大数据集下不用手动翻找成员；
     - 在 `GroupWorkbenchDialog._refresh()` 中，左下角摘要区改为反映即将预览的范围：当有勾选样品时，标题行显示如 `已勾选 2 个样品`（仅 1 个时直接显示样品名），副文列出前几项编号/名称或选中组提示，点击 `查看数值…` 所见即所得；无勾选时回退显示当前焦点样品；
     - **兼容性**：`ReorderDialog`（创建派生数据集）的 `_open_preview` 保持只看当前焦点单样品，确保 [`tests/gui/test_gui_preprocessing.py`](../../../tests/gui/test_gui_preprocessing.py#L86-L90) 既有测试零破坏，同时为 `GroupWorkbenchDialog` 新增一条预览已勾选多样品的单测。

#### R6-P5 · 根治「颜色」`ColorField`（「默认」）与「标记」「纹理」左内边距错位 7 px（[`panels/form_fields.py` L193-238](../../../src/plotlib_gui/panels/form_fields.py#L193-L238)、[`panels/data_views.py` L182-234](../../../src/plotlib_gui/panels/data_views.py#L182-L234)）

- **实测根因（Qt 6 `QStyleSheetStyle` 经典缺陷）**：
  - 已在本仓库 Python + PySide6 环境实测确认：只要 `QPushButton` 调用了 `setMenu(menu)` 并配 `::menu-indicator`，Qt 的 `QStyleSheetStyle` 在绘制 `CE_PushButtonLabel` 时会**完全忽略 QSS 的 `padding-left: 8px`**！
  - 实测像素坐标：`QComboBox`（「标记」「纹理」「线型」）的「默认」起始于 **`x = 8, y = 9`**；而 `ColorField`（「颜色」）的「默认」紧贴左缘起始于 **`x = 1, y = 9`**（左偏整整 **7 px**！），带色块时同样左偏 7 px（`x = 4` vs `11`）；同源控件 `DataPreview` 的 `_CheckFilterButton`（同样是 `QPushButton` + `setMenu`）也存在完全相同的 7 px 左偏。
- **精确零误差解法（已在本机实测 `min_x = 8, min_y = 9, max_y = 18` 与 `QComboBox` 0 px 误差，且右端 `chevron-down.png` 正常绘制）**：
  - 在 `ColorField`（及 `_CheckFilterButton`，或抽成 `qt_theme.py` 一个轻量 `paint_menu_field_button(button, painter)` 共享助手）重写 `paintEvent`：

    ```python
    def paintEvent(self, event):
        option = QStyleOptionButton()
        self.initStyleOption(option)
        with QPainter(self) as painter:
            self.style().drawControl(QStyle.ControlElement.CE_PushButtonBevel, option, painter, self)
            option.features &= ~QStyleOptionButton.ButtonFeature.HasMenu
            option.rect = self.rect().adjusted(8, 5, -28, -5)
            self.style().drawControl(QStyle.ControlElement.CE_PushButtonLabel, option, painter, self)
    ```

  - 保留 QSS 的背景、悬停/聚焦/禁用状态、2 px 底线与右侧下拉箭头，同时让 `ColorField` 与 `_CheckFilterButton` 的图标与文字左缘严格对齐 `x = 8`（与所有 `QComboBox` / `QLineEdit` 0 px 对齐）；在 `test_gui_forms.py` 或 `test_gui_panels.py` 中可顺手补一条截图/几何回归检查。

### 3. 下一阶段收口顺序

1. 前端按 `R6-P1～P5` 完成本轮精修，重出 `output/gui-refine-r6-polish-2026-12-04/`（✅ 已交付并通过复验，见第 4 节）；
2. 按 [`docs/collab/threads/2026-12-04.md`](../../collab/threads/2026-12-04.md#L30) 执行第 4 步旧组件清理（前端删 `GroupEditorDialog`、`GroupCreateDialog` 及废弃文案键，后端删 `Session.add_group` / `edit_group`）。

### 4. R6-P1～P5 复验结论（2026-12-04）

**结论：✅ R6-P1～P5 全部通过复验（至此本轮全部精修条目 R1～R7 全部通过复验，可以直接进入 R6 第 4 步旧组件清理）。**

- **2× 截图与代码逐项核对**（[`output/gui-refine-r6-polish-2026-12-04/`](../../../output/gui-refine-r6-polish-2026-12-04/)）：
  - **R6-P1（行尾删除区）**：[`zh-CN/10-groups.png`](../../../output/gui-refine-r6-polish-2026-12-04/zh-CN/10-groups.png)、[`en/10-groups.png`](../../../output/gui-refine-r6-polish-2026-12-04/en/10-groups.png)、[`zh-CN-compact/51-groups-summary-scroll.png`](../../../output/gui-refine-r6-polish-2026-12-04/zh-CN-compact/51-groups-summary-scroll.png) 中独立 36 px 删除列、上下留白 1 px 竖分隔线、垂直居中 24×24 px 0 px 方框 `×` 清晰锐利，彻底与线型/标记小样分离；`_GroupRows` 已补 `mouseMoveEvent` / `leaveEvent` / `scrollContentsBy` 局部重绘与 `PointingHandCursor` 切换；
  - **R6-P2（固定摘要卡）**：浅灰蓝 `#f1f5f9` 标题条 + 次级成员计数 + 样式小样 + 等宽双列成员列表（淡蓝灰编号徽标 + 完整样品名 + 淡行分隔线）层次非常清晰；2 样品紧凑无大块留白，7 样品（`51-groups-summary-scroll.png`）限高 4 行并出现 8 px 扁平滚动条；
  - **R6-P3（工作台按钮对齐与文案）**：[`zh-CN/14-group-workbench.png`](../../../output/gui-refine-r6-polish-2026-12-04/zh-CN/14-group-workbench.png)、[`zh-CN-compact/14-group-workbench.png`](../../../output/gui-refine-r6-polish-2026-12-04/zh-CN-compact/14-group-workbench.png)、[`en-compact/14-group-workbench.png`](../../../output/gui-refine-r6-polish-2026-12-04/en-compact/14-group-workbench.png) 中左栏排序/重置 1:1 满幅、勾选 2×2 等宽矩形严丝合缝，右栏 5 按钮单排齐整零截断，中文按钮已改为「根据勾选更新此组」；
  - **R6-P4（查看数值默认预选勾选样品）**：[`zh-CN/52-group-workbench-values.png`](../../../output/gui-refine-r6-polish-2026-12-04/zh-CN/52-group-workbench-values.png) 与 [`en-compact/52-group-workbench-values.png`](../../../output/gui-refine-r6-polish-2026-12-04/en-compact/52-group-workbench-values.png) 确认选组后自动滚动高亮首个成员、左下角显示「已勾选 2 个样品 / 样品 4, 8」，点「查看数值…」默认打开该组全部已勾选样品及全部通道（仍可在弹窗内自由加减样品），派生重排保持原单样品预览不变；
  - **R6-P5（`ColorField` 与 `_CheckFilterButton` 左内距 0 px 对齐）**：[`zh-CN/15-group-workbench-new.png`](../../../output/gui-refine-r6-polish-2026-12-04/zh-CN/15-group-workbench-new.png) 中「颜色」的「默认」与「标记」的「默认」像素级严丝合缝左齐，`52-group-workbench-values.png` 中筛选按钮文字左内距同样恢复 8 px 对齐。
- **1 处极细微非阻塞顺手建议（可留第 4 步顺手改 1 行）**：
  - [`panels/reorder.py` L798-799](../../../src/plotlib_gui/panels/reorder.py#L798-L799) `_check_ungrouped()` 目前只勾选未分组样品而未调用 `_select_members(...)` 移动蓝色高亮，因此在 [`zh-CN/15-group-workbench-new.png`](../../../output/gui-refine-r6-polish-2026-12-04/zh-CN/15-group-workbench-new.png) 里由已有组切到新建状态时，勾选的是 `Run4 · 未分组`（左下角预览摘要也已正确显示 `Run4 · Treated / 样品 11`），但列表蓝色高亮行仍停留在之前的 `Run6` 上。第 4 步清理时可顺手将 `_check_ungrouped()` 改为 `self._select_members(list(self._names.keys() - self._group_membership().keys()))`，体验就彻底 100% 一致了。
- **自动化复跑结果**：
  - `pyright src/plotlib src/plotlib_gui src/plotlib_prep tests`：**0 errors, 0 warnings, 0 informations**；
  - GUI 全量 7 个测试文件：**78 passed**（10.59s）；`tests/tools`：**8 passed**（0.21s）。
