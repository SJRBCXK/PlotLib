"""单图编辑窗口。窗口保留草稿，绘图、预检和历史由会话处理。"""

from collections.abc import Callable, Mapping
from typing import cast

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QHBoxLayout, QListWidget, QListWidgetItem, QPushButton, QScrollArea, QStackedWidget, QTabWidget,
    QVBoxLayout, QWidget,
)

from plotlib.errors import PlotlibError
from plotlib.style import COLORMAPS, HATCHES, MARKERS, NO_MARKER
from plotlib_gui.i18n import ui_choices, ui_text
from plotlib_gui.panels.curve_plot_form import ColorbarFields
from plotlib_gui.panels.dash_pattern import DashPatternField
from plotlib_gui.panels.edit_history import EditDialog
from plotlib_gui.panels.figure_edit_fields import (
    FigureAxisEditor, FigureSizeEditor, MemberEditor, TextOverride, changed_settings, style_choices,
)
from plotlib_gui.panels.form_fields import ChoiceField, ColorField, LineMarkerFields, NumberField
from plotlib_gui.panels.plot_style_dialog import AppearanceForm, scroll_plot_options
from plotlib_gui.theme.qt_theme import FormGrid, make_dialog_footer, make_input_row, make_label
from plotlib_gui.view_types import (
    BarDimensionValue, BarEditChanges, BarEditStateValues, BarModeValue, BarStyleValues, ColorValue, ColorbarEditValues,
    CurveEditChanges, CurveEditStateValues, EditAxisKey, EditFieldValues, EditFigureKey, EditIssueValues,
    FigureAppearanceValues, FigureEditChanges,
    FigureEditPatchValues, FigureEditSubmitValues, FigureEditTargetValues, FigureEditViewValues, LineEditValues, LineStyleValue,
    ScatterEditOptions, ScatterEditValues,
)

_AXIS_LABELS = {"x_axis": "axis.x", "y_axis": "axis.y_left", "y2_axis": "axis.y_right"}
_TITLE_LABELS = {"name": "edit.name", "x_title": "edit.x_title", "y_title": "edit.y_title",
                 "y2_title": "edit.y2_title", "legend_title": "common.legend_title"}
type _StyleControl = ChoiceField | ColorField | NumberField | DashPatternField


def _button(label: str, variant: str = "neutral") -> QPushButton:
    button = QPushButton(ui_text(label))
    button.setProperty("variant", variant)
    button.setAutoDefault(False)
    return button


def _style_field_value(field: _StyleControl) -> object:
    if isinstance(field, ChoiceField):
        return field.currentData()
    if isinstance(field, NumberField):
        return field.number()
    return field.value()


class _SeriesEditor(QWidget):
    """编辑曲线或柱状图系列的局部样式。

    由散点图层映射控制的字段保持只读，只有用户改动的样式字段进入补丁。
    """

    def __init__(self, state: CurveEditStateValues | BarEditStateValues, mapping: ScatterEditOptions | None = None):
        super().__init__()
        self._style_fields: dict[str, _StyleControl] = {}
        self._mapped: set[str] = set()
        self._line_markers: LineMarkerFields | None = None
        self._form = FormGrid()
        self.label = TextOverride(**state["label"], compact=True)
        title = make_label(ui_text("edit.legend_text"), "label")
        self._form.add_row(title, self.label)
        title.setBuddy(self.label.text)
        style: Mapping[str, object] = state["style"]["value"]
        self._add("color", "common.color", ColorField(), style)
        if "kind" not in state:
            self._add("edge_color", "bar_styles.edge", ColorField(), style)
            self._add("edge_width", "bar_styles.outline_width", NumberField(""), style)
            self._add("hatch", "common.hatch", style_choices("hatch", HATCHES), style)
            self._add("error_color", "bar_styles.error_color", ColorField(), style)
            self._add("error_width", "common.line_width", NumberField(""), style)
            self._add("capsize", "bar_styles.cap_size", NumberField(""), style)
        else:
            choices = (NO_MARKER, *MARKERS) if state["kind"] == "line" else MARKERS
            marker = style_choices("marker", choices)
            if state["kind"] == "line":
                self._add("width", "common.line_width", NumberField(""), style)
                dash = DashPatternField(cast(LineStyleValue | None, style.get("linestyle")))
                label = ui_text("common.line_style")
                dash.mode.setAccessibleName(label)
                self._form.add_row(label, dash.mode)
                self._form.add_row(None, dash)
                self._style_fields["linestyle"] = dash
                self._add("marker", "common.marker", marker, style)
                self._line_markers = line_markers = LineMarkerFields(marker, size_placeholder="")
                self._add("marker_size", "appearance.marker_size", line_markers.size, style)
                self._add("marker_color", "appearance.marker_color", line_markers.color, style)
            else:
                self._add("marker", "common.marker", marker, style)
                self._add("size", "appearance.marker_size", NumberField(""), style)
                self._add("edge_color", "bar_styles.edge", ColorField(), style)
                self._add("edge_width", "bar_styles.outline_width", NumberField(""), style)
                self._add("alpha", "edit.opacity", NumberField(""), style)
                self._add("filled", "edit.fill", ChoiceField(ui_choices((
                    ("common.default", None), ("common.yes", True), ("common.no", False),
                ))), style)
                if mapping is not None and mapping["color_mapped"]:
                    self._mapped.update(("color", "filled"))
                    for field in (self._style_fields["color"], self._style_fields["filled"]):
                        field.setToolTip(ui_text("edit.color_mapping"))
                if mapping is not None and mapping["size_mapped"]:
                    self._mapped.add("size")
                    self._style_fields["size"].setToolTip(ui_text("edit.size_mapping"))
        self._original = {key: _style_field_value(field) for key, field in self._style_fields.items()}
        self._reset = QCheckBox(ui_text("edit.inherit"))
        self._reset.setVisible(state["style"]["edited"])
        self._reset.toggled.connect(self._reset_style)
        self._reset_style(False)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addLayout(self._form)
        layout.addWidget(self._reset)
        layout.addStretch()

    def _add(self, key: str, label_key: str, field: ChoiceField | ColorField | NumberField, style: Mapping[str, object]):
        value = style.get(key)
        label = ui_text(label_key)
        if isinstance(field, ColorField):
            field.set_value(cast(ColorValue | None, value))
        elif isinstance(field, NumberField):
            field.set_number(cast(float | None, value))
        else:
            options = [(field.itemText(i), field.itemData(i)) for i in range(field.count())]
            field.set_choices(options, value, str(value) if value is not None else None)
        field.setAccessibleName(label)
        self._form.add_row(label, field)
        self._style_fields[key] = field

    def _reset_style(self, reset: bool):
        """保持图例文字可独立编辑，同时保留映射和标记的禁用规则。"""
        for key, field in self._style_fields.items():
            field.setDisabled(reset or key in self._mapped)
            if isinstance(field, DashPatternField):
                field.mode.setDisabled(reset)
        if self._line_markers is not None:
            self._line_markers.set_editable(not reset)

    def changes(self) -> dict[str, object] | None:
        if self._reset.isChecked():
            return None
        return changed_settings({name: _style_field_value(field) for name, field in self._style_fields.items()}, self._original)

    def input_complete(self) -> bool:
        return all(field.input_complete() for field in self._style_fields.values()
                   if isinstance(field, (NumberField, DashPatternField)) and field.isEnabled())


class _Targets[K, V: QWidget](QWidget):
    """列表随目标排列，仅为访问过的目标创建控件并保留其草稿。"""

    def __init__(self, names: Mapping[K, str], build: Callable[[K], V], label: str):
        super().__init__()
        self._build = build
        self._names = names
        self._editors: dict[K, V] = {}
        self._pages: dict[K, QScrollArea] = {}
        self.list = QListWidget()
        self.list.setObjectName("editTargets")
        self.list.setAccessibleName(label)
        self.list.setMinimumHeight(32)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self._stack = QStackedWidget()
        self._stack.setMinimumWidth(248)
        self._empty = QWidget()
        self._stack.addWidget(self._empty)
        self.side = QVBoxLayout()
        self.side.addWidget(self.list)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 8)
        layout.setSpacing(16)
        layout.addLayout(self.side, 1)
        layout.addWidget(self._stack, 3)
        self.list.currentItemChanged.connect(self._selected)

    def add(self, key: K):
        item = QListWidgetItem(self._names[key])
        item.setToolTip(self._names[key])
        item.setData(Qt.ItemDataRole.UserRole, key)
        self.list.addItem(item)

    def get(self, key: K) -> V:
        if key not in self._editors:
            self._editors[key] = self._build(key)
            self._pages[key] = scroll_plot_options(self._editors[key])
            self._stack.addWidget(self._pages[key])
        return self._editors[key]

    def _selected(self, item: QListWidgetItem | None):
        if item is None:
            self._stack.setCurrentWidget(self._empty)
            return
        key = item.data(Qt.ItemDataRole.UserRole)
        self.get(key)
        self._stack.setCurrentWidget(self._pages[key])

    def keys(self) -> list[K]:
        return [self.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.list.count())]

    def visited(self) -> list[tuple[K, V]]:
        return [(key, self._editors[key]) for key in self.keys() if key in self._editors]

    def select(self, key: K):
        keys = self.keys()
        if key in keys:
            self.list.setCurrentRow(keys.index(key))


class FigureEditDialog(EditDialog[FigureEditTargetValues]):
    """从一张图的有效状态回填控件，草稿只保存在窗口中。

    应用时提交实际改动，连同图标识和读到的批次版本交给接线层。
    """

    def __init__(self, view: FigureEditViewValues, parent: QWidget | None = None):
        super().__init__(parent, restore_key="edit.restore_figure")
        self.setObjectName("figureEditDialog")
        self.setProperty("role", "formDialog")
        self.setMinimumSize(560, 460)
        self.resize(620, 552)
        self.setWindowTitle(ui_text("edit.figure"))
        self._tabs = QTabWidget()
        self._tabs.setProperty("role", "figureEditTabs")
        self._status = make_label("", "empty")
        self._status.setTextFormat(Qt.TextFormat.PlainText)
        self._status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._status.setWordWrap(True)
        self._status.hide()
        self._apply = _button("common.apply", "primary")
        self._apply.setDefault(True)
        self._apply.clicked.connect(self._submit)
        close = _button("common.close")
        close.clicked.connect(self.reject)
        self._history.undo.setToolTip(self._history.undo.text())
        self._history.undo.setText(ui_text("edit.undo_figure"))
        for button in (self._history.undo, self._history.restore, close, self._apply):
            button.setProperty("density", "compact")
        close.setMinimumWidth(80)
        self._apply.setMinimumWidth(80)
        footer, actions = make_dialog_footer()
        actions.addWidget(self._history)
        actions.addStretch()
        actions.addWidget(close)
        actions.addWidget(self._apply)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(8)
        layout.addWidget(self._tabs, 1)
        layout.addWidget(self._status)
        layout.addWidget(footer)
        self.set_view(view)

    def set_view(self, view: FigureEditViewValues):
        """以当前批次版本和有效值重建控件，尽量保留所选标签页。"""
        self._view = view
        self._set_edit_target({"batch_id": view["batch_id"], "revision": view["revision"], "ref": view["ref"].copy()},
                              view["can_undo"])
        current_tab = self._tabs.currentIndex()
        current_detail = self._details.currentIndex() if self._tabs.count() else 0
        while self._tabs.count():
            page = self._tabs.widget(0)
            self._tabs.removeTab(0)
            if page is not None:
                page.deleteLater()
        self._tabs.addTab(self._figure_page(), ui_text("edit.figure_settings"))
        if view["ref"]["kind"] == "bars":
            self._add_bars()
        else:
            self._add_members()
            self._add_curves()
        self._tabs.setCurrentIndex(max(0, min(current_tab, self._tabs.count() - 1)))
        self._details.setCurrentIndex(min(current_detail, self._details.count() - 1))
        self._show_status("")

    def select_section(self, section: str):
        """按图窗传来的章节键切换标签页，保留现有草稿。"""
        if section == "page":
            self._tabs.setCurrentIndex(0)
            self._details.setCurrentIndex(0)
        elif section == "axes":
            if (axis := next(iter(self._axes.values()), None)) is not None:
                self._tabs.setCurrentIndex(0)
                self._select_detail(axis)
        elif section == "appearance":
            self._tabs.setCurrentIndex(0)
            self._select_detail(self._appearance)
        else:
            top_tabs = {"bars": 1} if self._view["ref"]["kind"] == "bars" else {"members": 1, "curves": 2}
            if section in top_tabs:
                self._tabs.setCurrentIndex(top_tabs[section])

    def _select_detail(self, widget: QWidget):
        for index in range(self._details.count()):
            page = self._details.widget(index)
            if page is not None and (page is widget or page.isAncestorOf(widget)):
                self._details.setCurrentIndex(index)
                break

    def _figure_page(self) -> QWidget:
        settings = self._view["figure"]
        pages = QTabWidget()
        pages.setObjectName("plotStyleTabs")
        self._details = pages
        self._titles: dict[str, TextOverride] = {}
        common = QWidget()
        layout = QVBoxLayout(common)
        layout.setContentsMargins(16, 16, 16, 16)
        form = FormGrid()
        for key, label in _TITLE_LABELS.items():
            if key in settings:
                value = cast(EditFieldValues[str | None], settings[key])
                self._titles[key] = TextOverride(**value, hideable=key != "name")
                self._titles[key].text.setAccessibleName(ui_text(label))
                form.add_row(ui_text(label), self._titles[key])
        self._cmap = ChoiceField((name, name) for name in COLORMAPS)
        self._cmap.set_value(settings["cmap"]["value"])
        self._reset_cmap = QCheckBox(ui_text("edit.inherit"))
        self._reset_cmap.setVisible(settings["cmap"]["edited"])
        self._reset_cmap.toggled.connect(self._cmap.setDisabled)
        form.add_row(ui_text("appearance.sample_color"), self._cmap)
        form.add_row(None, self._reset_cmap)
        size = settings["figsize"]
        self._size = FigureSizeEditor(size["value"], size["edited"], form)
        if "bar_mode" in settings and "bar_width" in settings:
            self._bar_mode = ChoiceField(ui_choices((("bar.mode_group", "group"), ("bar.mode_stack", "stack"))))
            self._bar_mode.set_value(settings["bar_mode"]["value"])
            self._bar_width = NumberField("")
            self._bar_width.set_number(settings["bar_width"]["value"])
            self._reset_bar_mode = QCheckBox(ui_text("edit.inherit"))
            self._reset_bar_width = QCheckBox(ui_text("edit.inherit"))
            for key, field, reset, label in (
                ("bar_mode", self._bar_mode, self._reset_bar_mode, "bar.mode"),
                ("bar_width", self._bar_width, self._reset_bar_width, "bar.width"),
            ):
                reset.setVisible(settings[key]["edited"])
                reset.toggled.connect(field.setDisabled)
                form.add_row(ui_text(label), field)
                form.add_row(None, reset)
        layout.addLayout(form)
        layout.addStretch()
        pages.addTab(scroll_plot_options(common), ui_text("appearance.general"))
        self._axes: dict[EditAxisKey, FigureAxisEditor] = {}
        options = self._view["options"]
        for key in options["axes"]:
            axis_state = settings.get(key)
            if axis_state is not None:
                axis = FigureAxisEditor(axis_state, "x" if key == "x_axis" else "y", options["backend"])
                self._axes[key] = axis
                pages.addTab(scroll_plot_options(axis), ui_text(_AXIS_LABELS[key]))
        self._appearance = AppearanceForm(include_lines=self._view["ref"]["kind"] != "bars", batch_fields=False)
        self._appearance.set_backend(options["backend"])
        self._appearance.set_values({**settings["appearance"]["value"]})
        self._original_appearance = dict(self._appearance.values())
        self._reset_appearance = QCheckBox(ui_text("edit.inherit"))
        self._reset_appearance.setVisible(settings["appearance"]["edited"])
        self._reset_appearance.toggled.connect(self._appearance.setDisabled)
        appearance = QWidget()
        appearance_layout = QVBoxLayout(appearance)
        appearance_layout.setContentsMargins(0, 0, 0, 0)
        appearance_layout.setSpacing(0)
        appearance_layout.addWidget(self._appearance, 1)
        self._reset_appearance.setContentsMargins(16, 4, 16, 8)
        appearance_layout.addWidget(self._reset_appearance)
        pages.addTab(appearance, ui_text("plot_style.appearance"))
        self._colorbar: ColorbarFields | None = None
        if options["colorbar"] and "colorbar" in settings:
            self._colorbar = ColorbarFields()
            bar = settings["colorbar"]["value"]
            self._colorbar.set_values({"cmap": bar.get("cmap"), "scale": bar.get("scale"), "title": bar.get("title"),
                                       "limits": list(bar.get("limits", (None, None)))})
            self._original_colorbar = dict(self._colorbar.values())
            self._reset_colorbar = QCheckBox(ui_text("edit.inherit"))
            self._reset_colorbar.setVisible(settings["colorbar"]["edited"])
            self._reset_colorbar.toggled.connect(self._colorbar.setDisabled)
            colorbar = QWidget()
            colorbar_layout = QVBoxLayout(colorbar)
            colorbar_layout.setContentsMargins(16, 16, 16, 16)
            colorbar_layout.setSpacing(8)
            colorbar_layout.addWidget(self._colorbar)
            colorbar_layout.addWidget(self._reset_colorbar)
            colorbar_layout.addStretch()
            pages.addTab(scroll_plot_options(colorbar), ui_text("curve.colorbar"))
        return pages

    def _sample_names(self) -> dict[int, str]:
        return {item["id"]: item["name"] or ui_text("common.sample_no", sample=item["id"])
                for item in self._view["options"]["samples"]}

    def _add_members(self):
        state = self._view["members"]
        samples = self._sample_names()
        for sample in state:
            samples.setdefault(sample, ui_text("common.sample_no", sample=sample))
        self._member_editors = _Targets(samples, lambda key: MemberEditor(key, state.get(key)), ui_text("edit.members"))
        members = self._member_editors
        member_state = self._view["figure"].get("members")
        self._original_members = member_state["value"] if member_state is not None else tuple(state)
        for key in self._original_members:
            members.add(key)
        self._member_pick = ChoiceField()
        self._member_pick.setAccessibleName(ui_text("edit.choose_member"))
        self._member_pick.currentTextChanged.connect(self._member_pick.setToolTip)
        self._member_add = _button("common.add")
        self._member_add.setProperty("density", "compact")
        self._member_add.clicked.connect(self._include_member)
        self._member_pick.currentIndexChanged.connect(self._sync_add_member)
        members.side.addLayout(make_input_row((self._member_pick, 1), (self._member_add, 0)))
        move_up, move_down, remove = (_button(key) for key in ("common.move_up", "common.move_down", "common.remove"))
        for button in (move_up, move_down, remove):
            button.setProperty("density", "compact")
        move_up.clicked.connect(lambda: self._move_member(-1))
        move_down.clicked.connect(lambda: self._move_member(1))
        remove.clicked.connect(self._remove_member)
        members.side.addLayout(make_input_row((move_up, 1), (move_down, 1)))
        members.side.addWidget(remove)
        hint = make_label(ui_text("edit.layer_member_limit"), "empty")
        hint.setWordWrap(True)
        if self._view["options"]["layer_count"] > 1:
            members.side.addWidget(hint)
        self._reset_members = QCheckBox(ui_text("edit.inherit"))
        self._reset_members.setVisible(member_state is not None and member_state["edited"])
        self._reset_members.toggled.connect(members.setDisabled)
        self._reset_members.setContentsMargins(16, 0, 16, 8)
        section = QWidget()
        layout = QVBoxLayout(section)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(members, 1)
        layout.addWidget(self._reset_members)
        members.list.setCurrentRow(0)
        self._sync_member_choices()
        self._tabs.addTab(section, ui_text("edit.members"))

    def _sync_member_choices(self):
        members = self._member_editors.keys()
        choices = [(name, key) for key, name in self._sample_names().items() if key not in members]
        prompt = ui_text("edit.member_prompt")
        self._member_pick.set_choices([(prompt, None), *choices], None)
        self._member_pick.setToolTip(ui_text("edit.choose_member"))
        self._member_pick.setEnabled(bool(choices) and (not members or self._view["options"]["layer_count"] == 1))
        self._sync_add_member()

    def _sync_add_member(self):
        self._member_add.setEnabled(self._member_pick.isEnabled() and self._member_pick.currentData() is not None)

    def _include_member(self):
        key = self._member_pick.currentData()
        if isinstance(key, int):
            self._member_editors.add(key)
            self._member_editors.select(key)
            self._sync_member_choices()

    def _remove_member(self):
        listing = self._member_editors.list
        row = listing.currentRow()
        if row >= 0:
            listing.takeItem(row)
            self._sync_member_choices()

    def _move_member(self, step: int):
        listing = self._member_editors.list
        row = listing.currentRow()
        if row >= 0 and 0 <= row + step < listing.count():
            listing.insertItem(row + step, listing.takeItem(row))
            listing.setCurrentRow(row + step)

    def _add_curves(self):
        samples = self._sample_names()
        data = {(item["sample"], item["layer"]): item for item in self._view["curves"]}
        labels = {key: ui_text("edit.curve", sample=samples.get(key[0], str(key[0])), layer=key[1]) for key in data}
        mappings = self._view["options"]["scatter_mapping"]
        self._curve_editors = _Targets(labels, lambda key: _SeriesEditor(data[key], mappings.get(key[1])), ui_text("edit.curves"))
        for key in data:
            self._curve_editors.add(key)
        self._curve_editors.list.setCurrentRow(0)
        tab = self._tabs.addTab(self._curve_editors, ui_text("edit.curves"))
        self._reset_members.toggled.connect(lambda checked: self._tabs.setTabEnabled(tab, not checked))

    def _add_bars(self):
        data: dict[tuple[BarDimensionValue, EditFigureKey], BarEditStateValues] = {
            (item["series"], item["key"]): item for item in self._view["bars"]
        }
        labels = {key: item["label"]["value"] or str(key[1]) for key, item in data.items()}
        self._bar_editors = _Targets[tuple[BarDimensionValue, EditFigureKey], _SeriesEditor](
            labels, lambda key: _SeriesEditor(data[key]), ui_text("bar.series"),
        )
        for key in data:
            self._bar_editors.add(key)
        self._bar_editors.list.setCurrentRow(0)
        self._tabs.addTab(self._bar_editors, ui_text("bar.series"))

    def _figure_patch(self) -> FigureEditChanges:
        original = self._view["figure"]
        changes = cast(FigureEditChanges, {key: widget.value() for key, widget in self._titles.items() if widget.changed()})
        if self._size.changed():
            changes["figsize"] = self._size.value()
        cmap = self._cmap.currentData()
        if self._reset_cmap.isChecked() or cmap != original["cmap"]["value"]:
            changes["cmap"] = None if self._reset_cmap.isChecked() else cmap
        appearance = changed_settings(dict(self._appearance.values()), self._original_appearance)
        if self._reset_appearance.isChecked() or appearance:
            changes["appearance"] = None if self._reset_appearance.isChecked() else cast(FigureAppearanceValues, appearance)
        for key, axis in self._axes.items():
            value = axis.changes()
            if value or value is None:
                changes[key] = value
        if "bar_mode" in original and "bar_width" in original:
            mode: BarModeValue = self._bar_mode.currentData()
            if self._reset_bar_mode.isChecked() or mode != original["bar_mode"]["value"]:
                changes["bar_mode"] = None if self._reset_bar_mode.isChecked() else mode
            width = self._bar_width.number()
            if self._reset_bar_width.isChecked() or width != original["bar_width"]["value"]:
                changes["bar_width"] = None if self._reset_bar_width.isChecked() else width
        if self._colorbar is not None:
            colorbar = changed_settings(dict(self._colorbar.values()), self._original_colorbar)
            if "limits" in colorbar:
                colorbar["limits"] = tuple(self._colorbar.values()["limits"])
            if self._reset_colorbar.isChecked() or colorbar:
                changes["colorbar"] = None if self._reset_colorbar.isChecked() else cast(ColorbarEditValues, colorbar)
        return changes

    def patch(self) -> FigureEditPatchValues:
        """构造当前草稿的局部补丁，保持未改字段和其他目标的设置。"""
        patch: FigureEditPatchValues = {}
        changes = self._figure_patch()
        if self._view["ref"]["kind"] == "bars":
            bars: list[BarEditChanges] = []
            for (series, key), editor in self._bar_editors.visited():
                item: BarEditChanges = {"series": series, "key": key}
                style = editor.changes()
                if style or style is None:
                    item["style"] = cast(BarStyleValues | None, style)
                if editor.label.changed():
                    item["label"] = editor.label.value()
                if len(item) > 2:
                    bars.append(item)
            if bars:
                patch["bars"] = bars
        else:
            member_keys = tuple(self._member_editors.keys())
            if self._reset_members.isChecked():
                changes["members"] = None
            elif member_keys != self._original_members:
                changes["members"] = member_keys
            if not self._reset_members.isChecked():
                members = [member for _, editor in self._member_editors.visited() if len(member := editor.changes()) > 1]
                if members:
                    patch["members"] = members
                curves: list[CurveEditChanges] = []
                for (sample, layer), editor in self._curve_editors.visited():
                    if sample not in member_keys:
                        continue
                    curve: CurveEditChanges = {"sample": sample, "layer": layer}
                    style = editor.changes()
                    if style or style is None:
                        curve["style"] = cast(LineEditValues | ScatterEditValues | None, style)
                    if editor.label.changed():
                        curve["label"] = editor.label.value()
                    if len(curve) > 2:
                        curves.append(curve)
                if curves:
                    patch["curves"] = curves
        if changes:
            patch["figure"] = changes
        return patch

    def _input_error(self) -> str:
        if not self._size.input_complete():
            return ui_text("edit.invalid_size")
        if not all(field.input_complete() for field in self._titles.values()):
            return ui_text("edit.name_required")
        forms = [*self._axes.values(), self._appearance]
        if self._colorbar is not None and not self._reset_colorbar.isChecked():
            forms.append(self._colorbar)
        if self._view["ref"]["kind"] == "bars":
            if not self._reset_bar_width.isChecked() and (self._bar_width.number() is None or not self._bar_width.input_complete()):
                return ui_text("common.number_incomplete")
            forms.extend(editor for _, editor in self._bar_editors.visited())
        elif not self._reset_members.isChecked():
            if not self._member_editors.keys():
                return ui_text("edit.members_required")
            forms.extend(editor for _, editor in self._member_editors.visited())
            sample_keys = set(self._member_editors.keys())
            forms.extend(editor for (sample, _), editor in self._curve_editors.visited() if sample in sample_keys)
        return "" if all(form.input_complete() for form in forms) else ui_text("common.number_incomplete")

    def _submit(self):
        message = self._input_error()
        self._show_status(message)
        if message or self._edit_target is None:
            return
        patch = self.patch()
        if patch:
            values: FigureEditSubmitValues = {**self._edit_target, "patch": patch}
            self.apply_requested.emit(values)

    def _show_status(self, text: str):
        self._status.setText(text)
        self._status.setVisible(bool(text))

    def show_issue(self, issue: EditIssueValues):
        """显示校验错误，定位对应目标并保留已有草稿。"""
        target = issue["target"]
        if target[0] == "member":
            self._tabs.setCurrentIndex(1)
            self._member_editors.select(target[1])
        elif target[0] == "curve":
            self._tabs.setCurrentIndex(2)
            self._curve_editors.select((target[1], target[2]))
        elif target[0] == "bar":
            self._tabs.setCurrentIndex(1)
            self._bar_editors.select((target[1], target[2]))
        elif "members" in issue["fields"] and self._view["ref"]["kind"] != "bars":
            self._tabs.setCurrentIndex(1)
        else:
            self._tabs.setCurrentIndex(0)
            if issue["fields"]:
                field = issue["fields"][0]
                widget = self._axes.get(cast(EditAxisKey, field))
                if widget is None:
                    widget = self._colorbar if field == "colorbar" else self._appearance if field == "appearance" else None
                if widget is not None:
                    self._select_detail(widget)
                else:
                    self._details.setCurrentIndex(0)
        try:
            message = str(PlotlibError(issue["code"], **issue.get("values", {})))
        except KeyError:
            message = " · ".join([issue["code"], *issue["fields"]])
        self._show_status(message)
