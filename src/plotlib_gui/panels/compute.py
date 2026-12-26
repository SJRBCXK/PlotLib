"""编辑计算草稿，展示公式检查与试算结果，并确认创建子数据集。"""

from collections.abc import Sequence
from typing import Literal

from PySide6.QtCore import QRegularExpression, QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtGui import QIntValidator, QRegularExpressionValidator
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QHBoxLayout, QLabel, QLineEdit, QMenu, QMessageBox, QSizePolicy, QSplitter, QStackedWidget,
    QTabWidget, QTextEdit, QVBoxLayout, QWidget,
)

from plotlib import formula_catalog
from plotlib_gui.i18n import ui_count, ui_text
from plotlib_gui.panels.data_views import FilteredNumericPreview, _CheckFilterButton
from plotlib_gui.panels.form_fields import ChoiceField, ComputeXField, IntegerField, NumberField
from plotlib_gui.panels.formula_constants import constant_menu
from plotlib_gui.panels.formula_editor import FormulaEditor
from plotlib_gui.panels.plot_style_dialog import scroll_plot_options
from plotlib_gui.panels.resample_fields import ResampleFields
from plotlib_gui.panels.slice_fields import SliceFields
from plotlib_gui.theme.item_badge import BadgeLabel
from plotlib_gui.theme.qt_theme import (
    ElidedLabel, FormGrid, make_action_button, make_dialog_footer, make_input_row, make_label, make_panel, plain_tooltip,
)
from plotlib_gui.view_types import (
    ChannelItem, ComputeFormValues, ComputeOperationItem, ComputeParameterValue, ComputePreviewValues,
    ComputeScope, DatasetOption, FormulaCheckValues, FormulaComputeValues, FormulaRows, FormulaRowsComputeValues,
    GroupItem, OperationComputeValues, PointSourceItem, SampleItem,
)

_OPERATIONS = ("norm", "normalize", "smooth", "derivative", "reduce", "zero", "scale", "integrate", "baseline", "filter",
               "slice_x", "resample")
_BASELINE_PARAMETERS = {"linear": "points", "modpoly": "degree", "snip": "half_window", "arpls": "lam"}
_EXAMPLES = (
    "c1 ** 2",
    "10 <= c0 <= 1000",
    "c0 > 0 and not isnan(c1)",
    "where(c1 > 0, log10(c1), nan)",
    "c1 if isfinite(c1) else 0",
    "c0 + const.zero_Celsius",
    "c1 / const.milli",
)


class ComputeWindow(QDialog):
    """计算窗口共用的标题、结果筛选、试算确认和提交行为。"""

    preview_requested = Signal(object)  # ComputeFormValues。
    create_requested = Signal(object)  # 最近一次成功试算对应的 ComputeFormValues。

    def __init__(self, parent: QWidget | None, *, title: str):
        super().__init__(parent)
        self.setObjectName("computeDialog")
        self.setProperty("role", "formDialog")
        self.setWindowTitle(title)
        self.setMinimumSize(768, 480)
        self.resize(960, 540)
        self._dataset_id: int | None = None
        self._samples: list[int] | None = None
        self._has_samples = False
        self._confirmed: ComputeFormValues | None = None
        self._busy = False
        self._source = ElidedLabel()
        self._source.setObjectName("dataPreviewName")
        self._source.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._scope = make_label("", "status")
        self._scope.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        heading = QHBoxLayout()
        heading.setSpacing(16)
        heading.addWidget(make_label(title, "heading"))
        heading.addStretch(1)
        heading.addWidget(self._source, 2)
        heading.addWidget(self._scope)

        self._settings = QVBoxLayout()
        self._settings.setSpacing(12)
        self._result_preview = FilteredNumericPreview(self, show_nan=True, precision=6, compact_filters=True)
        self._result_rows = 0
        self._result_sample = self._result_preview.sample
        self._result_channel = self._result_preview.channel
        filters = QHBoxLayout()
        filters.setSpacing(8)
        for key, field in (("common.sample", self._result_sample), ("common.channel", self._result_channel)):
            field.setMinimumWidth(80)
            form = FormGrid()
            form.add_row(ui_text(key), field)
            filters.addLayout(form, 1)

        self._table = self._result_preview.table
        self._table.horizontalHeader().setDefaultSectionSize(144)
        self._empty = make_label(ui_text("compute.preview_hint"), "empty")
        self._empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty.setWordWrap(True)
        self._content = QStackedWidget()
        self._content.addWidget(self._empty)
        self._content.addWidget(self._table)
        self._result_status = make_label("", "status")
        self._result_status.setWordWrap(True)
        self._result_preview.refreshed.connect(self._sync_result_preview)
        self._outside = make_label("", "status")
        self._outside.hide()
        self._omitted = make_label("", "status")
        self._omitted.hide()
        self._result_layer = make_label("", "status")
        self._result_layer.hide()
        self._gaps = make_label("", "status")
        self._gaps.setWordWrap(True)
        self._gaps.hide()
        self._nonfinite = make_label("", "status")
        self._nonfinite.setProperty("level", "error")
        self._nonfinite.setWordWrap(True)
        self._nonfinite.hide()
        self._resampled = make_label("", "status")
        self._resampled.setWordWrap(True)
        self._resampled.hide()
        self._offsets = make_label("", "status")
        self._offsets.setWordWrap(True)
        self._offsets.hide()
        results = make_panel("computePreview")
        results.setProperty("role", "section")
        result_layout = QVBoxLayout(results)
        result_layout.setContentsMargins(12, 12, 12, 12)
        result_layout.setSpacing(8)
        self._result_heading = make_label(ui_text("compute.result"), "formHeading")
        self._result_filters = QWidget()
        filters.setContentsMargins(0, 0, 0, 0)
        self._result_filters.setLayout(filters)
        result_layout.addWidget(self._result_heading)
        result_layout.addWidget(self._result_filters)
        result_layout.addWidget(self._content, 1)
        result_layout.addWidget(self._result_status)
        result_layout.addWidget(self._result_layer)
        result_layout.addWidget(self._omitted)
        result_layout.addWidget(self._outside)
        result_layout.addWidget(self._offsets)
        result_layout.addWidget(self._gaps)
        result_layout.addWidget(self._nonfinite)
        result_layout.addWidget(self._resampled)

        settings = QWidget()
        self._settings.setContentsMargins(0, 0, 0, 0)
        settings.setLayout(self._settings)
        settings.setMinimumWidth(320)
        results.setMinimumWidth(310)
        self._splitter = QSplitter(Qt.Orientation.Horizontal)
        self._splitter.setChildrenCollapsible(False)
        self._splitter.setHandleWidth(24)
        self._splitter.addWidget(settings)
        self._splitter.addWidget(results)
        self._splitter.setSizes([500, 600])
        close = make_action_button(ui_text("common.close"))
        close.clicked.connect(self.reject)
        self._preview_button = make_action_button(ui_text("compute.preview"))
        self._create_button = make_action_button(ui_text("compute.create"), primary=True)
        self._preview_button.clicked.connect(self._request_preview)
        self._create_button.clicked.connect(self._request_create)
        footer, actions = make_dialog_footer()
        self._actions = actions
        actions.addStretch(1)
        actions.addWidget(close)
        actions.addWidget(self._preview_button)
        actions.addWidget(self._create_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)
        layout.addLayout(heading)
        layout.addWidget(self._splitter, 1)
        layout.addWidget(footer)

    def _values(self) -> ComputeFormValues | None:
        raise NotImplementedError

    def _sync_controls(self):
        current = self._values()
        self._preview_button.setEnabled(current is not None and not self._busy)
        self._create_button.setEnabled(current is not None and current == self._confirmed and not self._busy)

    def _draft_changed(self):
        if self._confirmed is not None:
            self._confirmed = None
            self._result_rows = 0
            self._result_preview.clear()
            self._omitted.hide()
            self._outside.hide()
            self._result_layer.hide()
            self._gaps.hide()
            self._nonfinite.hide()
            self._resampled.hide()
            self._offsets.hide()
        self._sync_controls()

    def set_dataset_name(self, name: str):
        """只更新显示名称，保留计算草稿、样品范围和当前预览。"""
        self._source.set_full_text(name)

    def set_busy(self, busy: bool):
        """计算期间禁用试算和创建；动作失败时保留当前草稿。"""
        self._busy = busy
        self._sync_controls()

    def _request_preview(self):
        values = self._values()
        if values is not None and self._preview_button.isEnabled():
            self.preview_requested.emit(values)

    def _request_create(self):
        values = self._values()
        if values is not None and self._create_button.isEnabled():
            self.create_requested.emit(values)

    def _preview_inputs(self, values: ComputeFormValues) -> set[int]:
        """确定默认显示的输入通道。结果通道始终由预览表保留。"""
        step = values["step"]
        if step["kind"] == "operation":
            inputs = set(step["channels"])
            x = step["x"]
        else:
            inputs = set(step["channels"]) if step["kind"] == "combine" else set(step.get("each") or ())
            x = values.get("x")
        if isinstance(x, int):
            inputs.add(x)
        return inputs

    def set_preview(self, values: ComputeFormValues, preview: ComputePreviewValues):
        """确认草稿对应的试算，默认显示全部样品的输入与结果通道。

        右栏筛选只变更显示范围，创建使用确认时的计算草稿。
        """
        if values != self._values():
            return
        self._confirmed = values
        columns = preview["columns"]
        rows = preview["rows"]
        positions = {(column["sample"], column["channel"]): i for i, column in enumerate(columns)}
        inputs = self._preview_inputs(values)
        outside = preview.get("outside", [])
        self._outside.setText(ui_text("combine.outside", count=len(outside)) if outside else "")
        self._outside.setToolTip(plain_tooltip("\n".join(
            f'{item["id"]} · {item["name"]} · ' + ", ".join(f"c{n}" for n in item["channels"]) for item in outside
        )))
        self._outside.setVisible(bool(outside))
        omitted = preview.get("omitted", [])
        self._omitted.setText(ui_text("combine.omitted", count=len(omitted)) if omitted else "")
        self._omitted.setToolTip(plain_tooltip("\n".join(f'{item["id"]} · {item["name"]}' for item in omitted)))
        self._omitted.setVisible(bool(omitted))
        layer = preview.get("layer")
        self._result_layer.setText(ui_text("combine.output", layer=ui_text(f"combine.layer_{layer}")) if layer else "")
        self._result_layer.setVisible(layer is not None)
        self._result_rows = preview["row_count"]
        self._result_preview.replace(
            columns, len(rows), lambda row, sample, channel: rows[row][positions[sample, channel]],
            input_channels=inputs,
        )
        self._table.scrollToTop()
        QTimer.singleShot(0, self, lambda: self._reveal_result() if self._confirmed is values else None)
        gaps = preview.get("gaps", [])
        gap_channels = sum(len(item["channels"]) for item in gaps)
        self._gaps.setText(ui_text("compute.input_gaps", samples=len(gaps), channels=gap_channels) if gaps else "")
        gap_details = []
        for sample in gaps:
            channels = ", ".join(
                ui_count("compute.gap_channel", item["count"], channel=f'c{item["channel"]}')
                for item in sample["channels"]
            )
            gap_details.append(f'{sample["id"]} · {sample["name"]} · {channels}')
        self._gaps.setToolTip(plain_tooltip("\n".join(gap_details)))
        self._gaps.setVisible(bool(gaps))
        nonfinite = preview["nonfinite"]
        self._nonfinite.setText(ui_count("compute.nonfinite", sum(item["rows"] for item in nonfinite),
                                         samples=len(nonfinite)))
        self._nonfinite.setToolTip(plain_tooltip("\n".join(ui_count("compute.nonfinite_sample", item["rows"],
                                                                    sample=item["name"]) for item in nonfinite)))
        self._nonfinite.setVisible(bool(nonfinite))
        resampled = preview.get("resampled", [])
        channel_count = sum(len(item["channels"]) for item in resampled)
        summary = ui_text("compute.resampled", samples=len(resampled), channels=channel_count)
        self._resampled.setText(summary if resampled else "")
        details = [f'{item["id"]} · {item["name"]} · ' + ", ".join(f"c{channel}" for channel in item["channels"])
                   for item in resampled]
        self._resampled.setToolTip(plain_tooltip("\n".join(details)))
        self._resampled.setVisible(bool(resampled))
        offsets = preview.get("offsets", [])
        missing = sum(item["value"] is None for item in offsets)
        self._offsets.setText(ui_text("compute.slice_offset_summary", samples=len(offsets), missing=missing))
        offset_details = []
        for item in offsets:
            value = item["value"]
            detail = ui_text("compute.slice_offset_missing") if value is None else format(value, ".12g")
            offset_details.append(f'{item["id"]} · {item["name"]} · {detail}')
        self._offsets.setToolTip(plain_tooltip("\n".join(offset_details)))
        self._offsets.setVisible(bool(offsets))
        self._sync_controls()

    def _sync_result_preview(self):
        shown_rows = self._result_preview.rows
        shown_columns = len(self._result_preview.visible_columns)
        self._content.setCurrentWidget(self._table if shown_rows and shown_columns else self._empty)
        if self._confirmed is None:
            self._empty.setText(ui_text("compute.preview_hint"))
            self._result_status.clear()
            self._result_status.setToolTip("")
            return
        self._empty.setText(ui_text("data_preview.empty_selection" if shown_rows else "data_preview.empty_dataset"))
        self._result_status.setText(ui_text(
            "compute.preview_rows", shown=shown_rows if shown_columns else 0, total=self._result_rows,
            columns=shown_columns, total_columns=len(self._result_preview.columns),
        ))
        self._result_status.setToolTip(ui_text("compute.preview_filter_hint"))

    def _reveal_result(self):
        """首次展示时仅在首个结果列超出当前视野的情况下定位。"""
        model = self._table.model()
        header = self._table.horizontalHeader()
        for i, column in enumerate(self._result_preview.visible_columns):
            if column.get("is_result") and model is not None:
                left = header.sectionViewportPosition(i)
                if left < 0 or left + header.sectionSize(i) > self._table.viewport().width():
                    self._table.scrollTo(model.index(0, i), QAbstractItemView.ScrollHint.PositionAtCenter)
                break


class FormulaWindow(ComputeWindow):
    """各计算入口共用公式编辑、插入菜单、诊断和输出选择。"""

    def __init__(self, parent: QWidget | None, *, title: str, scope: ComputeScope | None):
        super().__init__(parent, title=title)
        self._formula_scope: ComputeScope | None = scope
        self._mode = QTabWidget()
        self._mode.setProperty("role", "figureEditTabs")
        self._formula_channels: dict[int, BadgeLabel] = {}
        self._sample_names: dict[int, str] = {}
        self._formula_groups: list[GroupItem] = []
        self._outputs_explicit: list[str] | None = None
        self._formula_output_keys: list[str] = []
        self._check: FormulaCheckValues | None = None

    def _build_formula_tab(self) -> QWidget:
        self._formula_editor = FormulaEditor(scope=self._formula_scope)
        self._insert_channel = make_action_button(ui_text("common.channel"), compact=True)
        self._insert_channel.setAccessibleName(ui_text("compute.insert_channel"))
        self._insert_channel.setToolTip(plain_tooltip(ui_text("compute.insert_channel")))
        channel_menu = QMenu(self._insert_channel)
        channel_menu.aboutToShow.connect(self._update_channel_menu)
        self._insert_channel.setMenu(channel_menu)
        self._formula_editor.set_tab_end(self._insert_channel)
        functions = make_action_button(ui_text("compute.functions"), compact=True)
        functions.setAccessibleName(ui_text("compute.functions_accessible"))
        functions.setMenu(self._function_menu(functions))
        self._insert_constant = make_action_button(ui_text("compute.constants"), compact=True)
        self._insert_constant.setAccessibleName(ui_text("compute.constants_accessible"))
        self._insert_constant.setMenu(constant_menu(self._insert_constant, self._insert))
        for button in (self._insert_channel, functions, self._insert_constant):
            button.setProperty("role", "formulaInsert")
        self._add_formula_row = make_action_button("+", compact=True)
        self._add_formula_row.setAccessibleName(ui_text("compute.add_formula_row"))
        self._add_formula_row.setToolTip(plain_tooltip(ui_text("compute.add_formula_row")))
        self._add_formula_row.clicked.connect(self._formula_editor.add_after_current)
        self._formula_outputs_label = make_label(ui_text("compute.formula_outputs"), "label")
        self._formula_outputs = _CheckFilterButton[str](
            ui_text("compute.formula_outputs_all"), "compute.formula_outputs_empty", ui_text("compute.formula_outputs"),
        )
        self._formula_outputs.setObjectName("formulaOutputs")
        self._formula_each_label = make_label(ui_text("compute.formula_each"), "label")
        self._formula_each = _CheckFilterButton[int](
            ui_text("data_preview.all_channels"), "data_preview.filter_none_channels", ui_text("compute.formula_each"),
            select_all_by_default=False,
        )
        self._formula_status = make_label("", "status")
        self._formula_status.setWordWrap(True)
        self._formula_status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._formula_status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        spacing = 8 if self._formula_scope == "sample" else 4
        form = FormGrid(vertical_spacing=spacing)
        form.add_row(self._formula_outputs_label, self._formula_outputs)
        form.add_row(self._formula_each_label, self._formula_each)
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(spacing)
        layout.addWidget(self._formula_editor, 1)
        layout.addLayout(make_input_row((self._insert_channel, 1), (functions, 1), (self._insert_constant, 1), (self._add_formula_row, 0), spacing=4))
        layout.addLayout(form)
        layout.addWidget(self._formula_status)
        self._formula_editor.changed.connect(self._formula_changed)
        self._formula_outputs.selection_changed.connect(self._formula_outputs_changed)
        self._formula_each.selection_changed.connect(self._draft_changed)
        self._sync_formula_fields()
        self._formula_status.hide()
        return tab

    def _function_menu(self, parent: QWidget) -> QMenu:
        """按窗口权限生成菜单。插入示例保留当前行的层，表达式是否合法由公式检查决定。"""
        menu = QMenu(parent)
        examples = menu.addMenu(ui_text("compute.examples"))
        if self._formula_scope is None:
            examples.addAction(ui_text("compute.advanced_example"), self._advanced_example)
        references = {
            None: ("c1 - s0.c1", "c1 - g.s0.c1", "g1.avg - g0.avg"),
            "sample": (),
            "among": ("c1 - s0.c1", "s1.c1 / s0.c1", "mean(c1)", "x_at_max(c1, c0)"),
            "group": ("c1 - g.s0.c1", "g.s1.c1 - g.s0.c1", "mean(c1)", "g1.avg - g0.avg", "g0.s0.c1"),
        }[self._formula_scope]
        for text in (*references, *_EXAMPLES):
            examples.addAction(text).triggered.connect(lambda _checked=False, value=text: self._insert(value))

        # 先按窗口权限过滤，分类、示例和字母索引使用同一份名单。
        allowed = {"sample": {None}, "among": {None, "sample"}, "group": {None, "sample", "group"}}
        functions = {name: info for name, info in formula_catalog().items()
                     if self._formula_scope is None or info.across in allowed[self._formula_scope]}

        def add_function(section: QMenu, name: str):
            info = functions[name]
            minimum, maximum = info.required, len(info.parameters)
            count = str(minimum) if minimum == maximum else f"{minimum}–{maximum}"
            action = section.addAction(ui_text("compute.function_entry", name=name, count=count))
            args = ", ".join(arg if i < minimum else f"[{arg}]" for i, arg in enumerate(info.parameters))
            section.setToolTipsVisible(True)
            action.setData(name)
            action.setToolTip(f"{name}({args})\n{info.example}")
            action.triggered.connect(lambda _checked=False: self._insert(f"{name}()", inside=True))

        by_category = menu.addMenu(ui_text("compute.categories"))
        catalog_examples = examples.addMenu(ui_text("compute.catalog_examples"))
        for category in dict.fromkeys(info.category for info in functions.values()):
            label = ui_text(f"compute.category.{category}")
            items = by_category.addMenu(label)
            demos = catalog_examples.addMenu(label)
            demos.setToolTipsVisible(True)
            for name, info in functions.items():
                if info.category != category:
                    continue
                add_function(items, name)
                demo = demos.addAction(info.example)
                demo.setData(name)
                if name in ("per_sample", "per_group"):
                    demo.setToolTip(ui_text("compute.sample_hint" if name == "per_sample" else "compute.group_hint"))
                demo.triggered.connect(lambda _checked=False, value=info.example: self._insert(value))

        if self._formula_scope != "sample":
            key = "compute.sample_functions" if self._formula_scope == "among" else "compute.group_functions"
            members = menu.addMenu(ui_text(key))
            members.addSection(ui_text("compute.category.member"))
            for name, info in functions.items():
                if info.category == "member":
                    add_function(members, name)
            members.addSection(ui_text("compute.member_reductions"))
            for name in sorted(key for key, info in functions.items() if info.reduces):
                add_function(members, name)
            # 定位函数逐条曲线取值，不会像汇总函数一样合并多个成员。
            members.addSection(ui_text("compute.curve_positions"))
            for name in ("x_at_max", "x_at_min"):
                add_function(members, name)
        menu.addSeparator()
        for first, last in (("a", "f"), ("g", "l"), ("m", "r"), ("s", "z")):
            section = menu.addMenu(f"{first.upper()}–{last.upper()}")
            for name in sorted(functions):
                if first <= name[0] <= last:
                    add_function(section, name)
        return menu

    def _advanced_example(self):
        """整组插入一份跨层示例，保留当前通道、样品范围和用户选择的方案。"""
        if any(name.strip() or expression.strip() for name, expression, *_ in self._formula_editor.values()):
            if QMessageBox.question(self, self.windowTitle(), ui_text("compute.advanced_replace"),
                                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
        self.set_formula_rows([("h", "peak_height(c1, c0)", "sample"), ("d", "max(h) - min(h)", "group"),
                               ("top", "max(d)", "all")], outputs=["top"])

    def _insert(self, text: str, *, inside: bool = False):
        self._formula_editor.insert(text, inside=inside)

    @property
    def _formula(self) -> QTextEdit:
        """首行表达式。单式公式和分行公式复用同一编辑区。"""
        return self._formula_editor.rows[0].expression

    def set_formula_rows(self, rows: FormulaRows, *, outputs: Sequence[str] | None = None,
                         each: Sequence[int] | None = None):
        """回填原始行、显式输出和套用通道。输出为 None 时跟随末行变量。"""
        self._outputs_explicit = None if outputs is None else list(outputs)
        if each is not None:
            with QSignalBlocker(self._formula_each):
                self._formula_each.set_selected(each)
        self._formula_editor.set_rows(rows)

    def _update_channel_menu(self):
        menu = self._insert_channel.menu()
        if menu is None:
            return
        menu.clear()
        for channel, label in self._formula_channels.items():
            menu.addAction(label.text).triggered.connect(lambda _checked=False, id_=channel: self._insert(f"c{id_}"))
        if self._formula_channels:
            menu.addSeparator()
        menu.addAction(ui_text("compute.formula_current_channel")).triggered.connect(lambda: self._insert("y"))
        names = self._formula_editor.variables()
        if self._check is not None:
            names = self._check.get("variables", names)
        previous = dict.fromkeys(name for name in names[:self._formula_editor.active_index]
                                 if name.isidentifier() and name != "const")
        if previous:
            menu.addSeparator()
            for name in previous:
                menu.addAction(name).triggered.connect(lambda _checked=False, value=name: self._insert(value))
        self._add_reference_menus(menu, list(previous))

    def _add_reference_menus(self, menu: QMenu, variables: list[str]):
        """按实际编号或组内位置插入路径，末段也可选当前通道或已有变量。"""
        if self._formula_scope == "sample" or not self._sample_names:
            return
        references = [(label.text, f"c{channel}") for channel, label in self._formula_channels.items()]
        references.append((ui_text("compute.formula_current_channel"), "y"))
        references.extend((name, name) for name in variables)

        def add_paths(target: QMenu, prefix: str):
            for label, suffix in references:
                target.addAction(label).triggered.connect(
                    lambda _checked=False, path=f"{prefix}.{suffix}": self._insert(path))

        menu.addSeparator()
        if self._formula_scope in ("among", None):
            samples = menu.addMenu(ui_text("common.sample"))
            for id_, name in self._sample_names.items():
                add_paths(samples.addMenu(f"s{id_} · {name}"), f"s{id_}")
        if not self._formula_groups:
            return
        groups = menu.addMenu(ui_text("common.group"))
        current = groups.addMenu(ui_text("combine.current_group"))
        add_paths(current, "g")
        for position in range(min(len(group["num"]) for group in self._formula_groups)):
            add_paths(current.addMenu(f"s{position}"), f"g.s{position}")
        for index, group in enumerate(self._formula_groups):
            target = groups.addMenu(f'g{index} · {group["name"]}')
            add_paths(target, f"g{index}")
            for position, id_ in enumerate(group["num"]):
                member = target.addMenu(f"s{position} · {self._sample_names.get(id_, str(id_))}")
                add_paths(member, f"g{index}.s{position}")

    def _apply_formula_check(self, check: FormulaCheckValues):
        self._check = check
        diagnostic = check["diagnostic"]
        self._formula_editor.set_diagnostic(diagnostic)
        self._mark_formula_outputs(diagnostic is not None and diagnostic.get("field") == "output")
        self._sync_formula_fields()
        details = "\n".join(ui_text("compute.missing_channels", sample=item["name"],
                                    channels=", ".join(f"c{n}" for n in item["channels"]))
                            for item in check["missing"])
        if diagnostic is not None:
            message = diagnostic["message"]
        elif details:
            message = details.splitlines()[0]
            if len(check["missing"]) > 1:
                message = ui_count("compute.missing_samples", len(check["missing"]))
        else:
            message = ""
        self._set_formula_status(message, details or message)
        self._sync_controls()

    def _mark_formula_outputs(self, invalid: bool):
        self._formula_outputs.setProperty("invalid", invalid)
        style = self._formula_outputs.style()
        style.unpolish(self._formula_outputs)
        style.polish(self._formula_outputs)

    def _sync_formula_fields(self):
        output_visible = not self._formula_editor.single
        each_visible = self._check is not None and self._check.get("uses_y", False)
        self._formula_outputs_label.setVisible(output_visible)
        self._formula_outputs.setVisible(output_visible)
        self._formula_each_label.setVisible(each_visible)
        self._formula_each.setVisible(each_visible)
        self._add_formula_row.setEnabled(self._formula_editor.can_add)

    def _sync_formula_outputs(self):
        """从草稿提取候选变量，同时保留待用户修正的已选输出。"""
        names = self._formula_editor.variables()
        choices = {name: BadgeLabel("", name) for name in names if name.isidentifier() and name != "const"}
        if self._outputs_explicit is None:
            selected = [names[-1]] if names[-1] in choices else []
        else:
            selected = self._outputs_explicit
            for name in selected:
                choices.setdefault(name, BadgeLabel("", ui_text("compute.formula_output_missing", name=name)))
        self._formula_output_keys = list(choices)
        with QSignalBlocker(self._formula_outputs):
            self._formula_outputs.set_options(choices)
            self._formula_outputs.set_selected(selected)

    def _selected_formula_outputs(self) -> list[str]:
        selected = self._formula_outputs.selected()
        return [name for name in self._formula_output_keys if name in selected]

    def _formula_outputs_changed(self):
        self._outputs_explicit = self._selected_formula_outputs()
        self._formula_changed()

    def _set_formula_status(self, text: str, details: str = ""):
        self._formula_status.setText(text)
        self._formula_status.setToolTip(plain_tooltip(details))
        self._formula_status.setProperty("level", "error" if text else "")
        style = self._formula_status.style()
        style.unpolish(self._formula_status)
        style.polish(self._formula_status)
        self._formula_status.setVisible(bool(text))

    def _formula_changed(self):
        self._check = None
        self._formula_editor.set_diagnostic(None)
        self._mark_formula_outputs(False)
        self._set_formula_status("")
        if self._formula_editor.single:
            # 回到单式即结束本次分行编辑，下一份分行公式从默认输出开始。
            self._outputs_explicit = None
        self._sync_formula_outputs()
        self._sync_formula_fields()
        self._draft_changed()
        if not self._formula_active() or self._dataset_id is None:
            return
        self._request_formula_check()

    def _formula_active(self) -> bool:
        """高级公式只有公式页，其余窗口的公式位于第二页。"""
        return self._formula_scope is None or self._mode.currentIndex() == 1

    def _request_formula_check(self):
        raise NotImplementedError

    def _selected_formula_channels(self) -> list[int]:
        checked = self._formula_each.selected()
        return [channel for channel in self._formula_channels if channel in checked]

    def _formula_values(self) -> FormulaComputeValues | FormulaRowsComputeValues | None:
        if self._check is None or not self._check["ok"]:
            return None
        each = self._selected_formula_channels() if self._check.get("uses_y") else None
        if each == []:
            return None
        if self._formula_editor.single:
            values: FormulaComputeValues = {"kind": "formula", "text": self._formula.toPlainText()}
            if each is not None:
                values["each"] = each
            return values
        outputs = self._selected_formula_outputs()
        if not outputs:
            return None
        return {"kind": "formula_rows", "rows": self._formula_editor.values(), "outputs": outputs, "each": each}


class ComputeDialog(FormulaWindow):
    """用同一份计算草稿请求试算和创建子数据集，业务动作通过信号交给接线层。"""

    formula_check_requested = Signal(int, object, str)  # 数据集编号、有序样品号或 None、公式原文。
    formula_rows_check_requested = Signal(int, object, object, object)  # 数据集编号、样品范围、行、输出。

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent, title=ui_text("compute.window"), scope="sample")
        self._operations: dict[str, ComputeOperationItem] = {}
        self._title_draft = ""

        self._mode.addTab(self._build_operation_tab(), ui_text("compute.operation"))
        self._mode.addTab(self._build_formula_tab(), ui_text("compute.formula"))
        self._title_mode = ChoiceField([
            (ui_text("common.auto"), "auto"),
            (ui_text("common.custom"), "custom"),
            (ui_text("compute.title_none"), "none"),
        ])
        self._title_mode.setSizeAdjustPolicy(ChoiceField.SizeAdjustPolicy.AdjustToContents)
        self._title_mode.setAccessibleName(ui_text("compute.title_mode"))
        self._title = QLineEdit()
        self._title.setAccessibleName(ui_text("compute.title"))
        self._title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self._title_by_part = make_label(ui_text("compute.title_by_part"), "status")
        self._title_by_part.setWordWrap(True)
        title_form = FormGrid()
        title_form.add_row(
            ui_text("compute.title"), make_input_row((self._title_mode, 0), (self._title, 1), (self._title_by_part, 1)),
        )
        self._settings.addWidget(self._mode, 1)
        self._settings.addLayout(title_form)

        self._operation.currentIndexChanged.connect(self._change_operation)
        self._channels.selection_changed.connect(self._draft_changed)
        self._x.currentIndexChanged.connect(self._draft_changed)
        for name, fields in self._x_output_fields.items():
            fields.changed.connect(lambda operation=name: self._change_x_output_fields(operation))
        for name, (_, field) in self._parameters.items():
            if isinstance(field, ChoiceField):
                change = self._change_operation if name in ("algorithm", "kind") else self._draft_changed
                field.currentIndexChanged.connect(change)
            else:
                field.textChanged.connect(self._draft_changed)
        self._mode.currentChanged.connect(self._change_mode)
        self._title_mode.currentIndexChanged.connect(self._draft_changed)
        self._title.textEdited.connect(self._edit_title)
        self._change_operation()

    def _build_operation_tab(self) -> QWidget:
        self._operation = ChoiceField()
        self._x = ComputeXField()
        self._channels = _CheckFilterButton[int](
            ui_text("data_preview.all_channels"), "data_preview.filter_none_channels", ui_text("compute.channels"),
            select_all_by_default=False,
        )
        self._x_label = make_label(ui_text("compute.x"), "label")
        form = FormGrid(vertical_spacing=8)
        form.add_row(ui_text("compute.operation_name"), self._operation)
        form.add_row(ui_text("compute.channels"), self._channels)
        form.add_row(self._x_label, self._x)
        self._x_hint = make_label(ui_text("compute.x_hint"), "status")
        self._x_hint.setWordWrap(True)
        form.add_span(self._x_hint)
        method = ChoiceField([(ui_text(f"compute.normalize_{key}"), key) for key in ("max", "minmax")])
        reduce = ChoiceField([(ui_text(f"bar.reduce_{key}"), key)
                              for key in ("mean", "median", "min", "max", "first", "last")]
                             + [(ui_text("bar.std"), "std"), (ui_text("bar.sem"), "sem")])
        reference = ChoiceField([(ui_text(f"bar.reduce_{key}"), key) for key in ("first", "min", "max", "mean")])
        self._baseline_algorithm = ChoiceField(
            [(ui_text(f"compute.baseline_{key}"), key) for key in _BASELINE_PARAMETERS],
        )
        self._filter_kind = ChoiceField([(ui_text(f"compute.filter_{kind}"), kind)
                                         for kind in ("lowpass", "highpass", "bandpass")])
        self._filter_cutoff = NumberField("")
        self._filter_cutoff_high = NumberField("")
        filter_order = IntegerField("")
        filter_order.setValidator(QIntValidator(1, 10, filter_order))
        order, window = QLineEdit(), QLineEdit()
        for field in (order, window):
            field.setValidator(QRegularExpressionValidator(QRegularExpression(r"[+-]?[0-9]+"), field))
        self._parameters: dict[str, tuple[QLabel, ChoiceField | QLineEdit]] = {}
        for name, field in (
            ("method", method), ("how", reduce), ("order", order), ("window", window),
            ("at", reference), ("factor", NumberField("")), ("offset", NumberField("")),
            ("algorithm", self._baseline_algorithm), ("points", IntegerField("")), ("degree", IntegerField("")),
            ("half_window", IntegerField("")), ("lam", NumberField("")),
            ("kind", self._filter_kind), ("cutoff", self._filter_cutoff),
            ("cutoff_high", self._filter_cutoff_high), ("filter_order", filter_order),
        ):
            label = make_label(ui_text(f"compute.param_{name}"), "label")
            form.add_row(label, field)
            self._parameters[name] = (label, field)
        self._filter_hint = make_label(ui_text("compute.filter_units"), "status")
        self._filter_hint.setWordWrap(True)
        form.add_span(self._filter_hint)
        self._slice = SliceFields(self, form)
        self._resample_fields = ResampleFields(self, form)
        self._x_output_fields = {"slice_x": self._slice, "resample": self._resample_fields}
        return scroll_plot_options(self._tab(form))

    @staticmethod
    def _tab(form: FormGrid) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.addLayout(form)
        layout.addStretch(1)
        return tab

    def set_operations(self, operations: Sequence[ComputeOperationItem]):
        """设置计算清单，保留仍可用的选择。"""
        self._operations = {item["name"]: item for item in operations if item["name"] in _OPERATIONS}
        choices = [(ui_text(f"compute.op_{name}"), name) for name in self._operations]
        current = self._operation.currentData()
        self._operation.set_choices(choices, current if current in self._operations else next(iter(self._operations), None))
        for item in self._operations.values():
            if item["name"] in self._x_output_fields:
                continue
            for parameter in item["parameters"]:
                name = parameter["name"]
                if item["name"] == "filter" and name == "order":
                    name = "filter_order"
                if name in self._parameters and "default" in parameter:
                    _, field = self._parameters[name]
                    value = parameter["default"]
                    if isinstance(field, ChoiceField):
                        field.set_value(value)
                    else:
                        field.setText("" if value is None else str(value))
        self._change_operation()

    def set_mode(self, mode: Literal["operation", "formula"]) -> None:
        """切换计算页签，保留各页已填写的参数。"""
        self._mode.setCurrentIndex(0 if mode == "operation" else 1)

    def set_operation(self, name: str) -> None:
        """按登记名预选算子，保留页签和参数草稿。"""
        if name in self._operations:
            self._operation.set_value(name)

    def set_point_sources(self, items: Sequence[PointSourceItem]):
        """回填当前数据集可用于偏移的点结果。"""
        self._slice.set_sources(items)

    def set_slice_values(self, step: OperationComputeValues):
        """重开裁行步骤，保留原通道选择并按列表顺序提交，恢复 X 和偏移快照。"""
        if step["name"] != "slice_x" or "slice_x" not in self._operations:
            return
        self.set_mode("operation")
        self.set_operation("slice_x")
        self._x.set_value(step["x"])
        self._channels.set_selected(step["channels"])
        self._slice.set_values(step["params"])

    def set_source(
        self, dataset: DatasetOption, samples: Sequence[SampleItem], channels: Sequence[ChannelItem], *,
        selected_samples: Sequence[int] | None = None,
    ):
        """绑定数据集和样品范围，清空计算通道及公式套用通道的勾选。"""
        if self._dataset_id is not None and self._dataset_id != dataset["id"]:
            self._slice.set_sources((), reset=True)
        self._dataset_id = dataset["id"]
        self._samples = None if selected_samples is None else list(selected_samples)
        names = {sample["id"]: sample["name"] for sample in samples}
        chosen = list(names) if self._samples is None else self._samples
        self._has_samples = bool(chosen)
        self.set_dataset_name(dataset["name"])
        scope = ui_count("compute.sample_count", len(chosen))
        if self._samples is None:
            scope = ui_text("compute.all_samples", count=len(chosen))
        self._scope.setText(scope)
        self._scope.setToolTip(plain_tooltip("\n".join(names[id_] for id_ in chosen if id_ in names)))
        choices = {channel["id"]: BadgeLabel(f'c{channel["id"]}', channel["unit"]) for channel in channels}
        self._channels.set_options(choices, reset=True)
        self._x.set_channels(choices)
        self._formula_channels = choices
        self._formula_each.set_options(choices, reset=True)
        self._update_channel_menu()
        self._formula_changed()

    def set_formula_check(self, text: str, check: FormulaCheckValues):
        """回填当前公式的诊断、通道和默认列标题；过期的检查结果直接丢弃。"""
        if self._mode.currentIndex() != 1 or not self._formula_editor.single or text != self._formula.toPlainText():
            return
        self._apply_formula_check(check)

    def set_formula_rows_check(self, rows: FormulaRows, outputs: list[str], check: FormulaCheckValues):
        """按当前分行草稿回填检查结果，跳过旧草稿的反馈。"""
        if self._mode.currentIndex() != 1 or self._formula_editor.single:
            return
        if rows == self._formula_editor.values() and outputs == self._selected_formula_outputs():
            self._apply_formula_check(check)

    def _request_formula_check(self):
        samples = None if self._samples is None else self._samples.copy()
        if self._formula_editor.single:
            text = self._formula.toPlainText()
            if text.strip():
                self.formula_check_requested.emit(self._dataset_id, samples, text)
        else:
            self.formula_rows_check_requested.emit(self._dataset_id, samples, self._formula_editor.values(),
                                                   self._selected_formula_outputs())

    def _change_mode(self):
        self._formula_changed()
        if self._mode.currentIndex() == 1:
            self._formula_editor.focus_expression()

    def _change_x_output_fields(self, operation: str):
        if self._mode.currentIndex() == 0 and self._operation.currentData() == operation:
            self._draft_changed()

    def _change_operation(self):
        operation = self._operation.currentData()
        item = self._operations.get(operation)
        needs_x = item is not None and item["needs_x"]
        for widget in (self._x, self._x_label):
            widget.setVisible(needs_x)
        is_filter = operation == "filter"
        has_x_output_fields = operation in self._x_output_fields
        self._x_hint.setVisible(needs_x and not (is_filter or has_x_output_fields))
        active = self._active_parameters(item) if item is not None and not has_x_output_fields else ()
        self._filter_hint.setVisible(is_filter)
        for name, output_fields in self._x_output_fields.items():
            output_fields.set_visible(name == operation)
        self._parameters["cutoff"][0].setText(ui_text(
            "compute.param_cutoff_low" if self._filter_kind.currentData() == "bandpass" else "compute.param_cutoff",
        ))
        for name, (label, field) in self._parameters.items():
            label.setVisible(name in active)
            field.setVisible(name in active)
        self._draft_changed()

    def _active_parameters(self, item: ComputeOperationItem) -> list[str]:
        """让可见字段和提交字段共用同一份参数清单。"""
        names = [parameter["name"] for parameter in item["parameters"]]
        if item["name"] == "baseline":
            active = _BASELINE_PARAMETERS.get(self._baseline_algorithm.currentData())
            return [name for name in names if name in ("algorithm", active)]
        if item["name"] == "filter":
            fields = ["kind", "cutoff"]
            if self._filter_kind.currentData() == "bandpass":
                fields.append("cutoff_high")
            return [*fields, "filter_order"]
        return names

    def _operation_values(self) -> OperationComputeValues | None:
        item = self._operations.get(self._operation.currentData())
        if item is None:
            return None
        x = self._x.currentData() if item["needs_x"] else None
        channels = [channel for channel in self._channels.selected_in_order() if channel != x]
        if not channels or (item["needs_x"] and x is None):
            return None
        if fields := self._x_output_fields.get(item["name"]):
            output_params = fields.values()
            if output_params is None:
                return None
            return {"kind": "operation", "name": item["name"], "channels": channels, "x": x, "params": output_params}
        params: dict[str, ComputeParameterValue] = {}
        for name in self._active_parameters(item):
            if name not in self._parameters:
                return None
            _, field = self._parameters[name]
            if isinstance(field, ChoiceField):
                if not field.has_enabled_selection():
                    return None
                params[name] = field.currentData()
            elif isinstance(field, NumberField):
                number = field.number()
                if number is None:
                    return None
                params[name] = number
            else:
                if not field.hasAcceptableInput():
                    return None
                try:
                    params[name] = int(field.text())
                except ValueError:
                    return None
        if item["name"] == "filter":
            params["order"] = params.pop("filter_order")
            if params["kind"] == "bandpass":
                low, high = params["cutoff"], params.pop("cutoff_high")
                assert isinstance(low, float) and isinstance(high, float)
                params["cutoff"] = [low, high]
        return {"kind": "operation", "name": item["name"], "channels": channels, "x": x, "params": params}

    def _values(self) -> ComputeFormValues | None:
        if self._dataset_id is None or not self._has_samples:
            return None
        step: OperationComputeValues | FormulaComputeValues | FormulaRowsComputeValues | None
        if self._mode.currentIndex() == 1:
            step = self._formula_values()
        else:
            step = self._operation_values()
        if step is None:
            return None
        title_mode = "auto" if self._uses_part_titles() else self._title_mode.currentData()
        title = None
        if title_mode == "custom":
            title = self._title.text()
            if not title.strip():
                return None
        elif title_mode == "none":
            title = ""
        samples = None if self._samples is None else self._samples.copy()
        values: ComputeFormValues = {"dataset": self._dataset_id, "samples": samples, "step": step, "title": title}
        if self._mode.currentIndex() == 1:
            values["scope"] = "sample"
        return values

    def _uses_part_titles(self) -> bool:
        """多部分算子和多列公式使用各结果的默认标题。"""
        if self._mode.currentIndex() == 1:
            outputs = 1 if self._formula_editor.single else len(self._selected_formula_outputs())
            channels = len(self._selected_formula_channels()) if self._check and self._check.get("uses_y") else 1
            return outputs * channels > 1
        item = self._operations.get(self._operation.currentData())
        if item is None:
            return False
        if item["name"] in self._x_output_fields:
            return True
        parts = item.get("parts")
        # 旧的视图投影尚未提供 parts 时，基线扣除仍需保留两部分的自动标题。
        return item["name"] == "baseline" if parts is None else len(parts) > 1

    def _sync_controls(self):
        by_index = self._x.currentData() == "index"
        self._x_hint.setText(ui_text("compute.x_index_hint" if by_index else "compute.x_hint"))
        self._filter_hint.setText(ui_text("compute.filter_units_index" if by_index else "compute.filter_units"))
        part_titles = self._uses_part_titles()
        self._title_mode.setVisible(not part_titles)
        self._title.setVisible(not part_titles)
        self._title_by_part.setVisible(part_titles)
        outputs_x = self._mode.currentIndex() == 0 and self._operation.currentData() in self._x_output_fields
        self._title_by_part.setText(ui_text("compute.slice_title" if outputs_x else "compute.title_by_part"))
        title_mode = self._title_mode.currentData()
        suggestion = self._check["default_title"] if self._check is not None else None
        title_text = self._title_draft if title_mode == "custom" else ""
        if self._title.text() != title_text:
            with QSignalBlocker(self._title):
                self._title.setText(title_text)
        self._title.setReadOnly(title_mode != "custom")
        self._title.setEnabled(title_mode != "none")
        placeholder = "" if title_mode == "none" else suggestion or ui_text("compute.title_auto_hint")
        self._title.setPlaceholderText(placeholder)
        self._title.setToolTip(plain_tooltip(placeholder))
        super()._sync_controls()

    def _preview_inputs(self, values: ComputeFormValues) -> set[int]:
        inputs = super()._preview_inputs(values)
        if values["step"]["kind"] in ("formula", "formula_rows") and self._check is not None:
            inputs.update(self._check["channels"])
        return inputs

    def _edit_title(self, text: str):
        self._title_draft = text
        self._draft_changed()
