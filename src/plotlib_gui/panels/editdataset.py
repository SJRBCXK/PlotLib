"""统一数据集工作台的预览、编辑、登记式处理表单及草稿历史。

表单按接线层投影的操作和参数描述生成，保留界面的一基闭区间和实际样品、通道编号。
窗口仅收集界面值、管理当前草稿的显示，并通过信号请求应用、撤销、重做和保存。
表格的局部编辑与选区由 ``EditTablePanel`` 维护，数据校验及草稿重放由后端完成。
"""

from collections.abc import Hashable, Sequence
from math import isfinite
from typing import cast

from PySide6.QtCore import Qt, Signal, QSignalBlocker, QRegularExpression
from PySide6.QtGui import QCloseEvent, QFont, QRegularExpressionValidator, QStandardItemModel
from PySide6.QtWidgets import (
    QApplication, QAbstractItemView, QCheckBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
    QSplitter, QVBoxLayout, QWidget,
)

from plotlib import TableData
from plotlib_gui.i18n import ui_text
from plotlib_gui.panels.data_views import _CheckFilterButton
from plotlib_gui.panels.edit_table import EditTablePanel, channel_title_badges
from plotlib_gui.panels.form_fields import ChoiceField, IntegerField, NumberField
from plotlib_gui.panels.plot_style_dialog import scroll_plot_options
from plotlib_gui.theme.item_badge import BADGE_LABEL_ROLE, BadgeLabel, BadgeRowDelegate
from plotlib_gui.theme.qt_theme import ElidedLabel, FormGrid, make_action_button, make_dialog_footer, make_input_row, make_label, make_panel, plain_tooltip
from plotlib_gui.view_types import (
    EditCloseChoice, EditDraftState, EditOperationItem, EditParameterItem, EditParameterValue,
    EditPointSourceItem, EditResultValues, EditRowBound, EditTableErrorValues, EditTitleIssueValues, OperationEditValues, WorkbenchTableValues,
)

def _filter[Key: Hashable](choices: dict[Key, BadgeLabel], *, samples: bool = False, all_selected: bool = False):
    """用候选的原值建立多选字段，编号或文本均按显示顺序传递。"""
    name = "sample" if samples else "channel"
    field = _CheckFilterButton[Key](ui_text(f"data_preview.all_{name}s"), f"data_preview.filter_none_{name}s",
                                    ui_text(f"common.{name}"), select_all_by_default=all_selected)
    field.set_options(choices, reset=True)
    return field


class _BoundField(QWidget):
    changed = Signal()

    def __init__(self, sources: Sequence[EditPointSourceItem], *, end: bool = False):
        super().__init__()
        self._sources = {source["id"]: source for source in sources}
        self._snapshot: EditRowBound | None = None
        choices = [(ui_text("editdataset.no_limit"), "unbounded"), (ui_text("editdataset.row_number"), "row")]
        if sources:
            choices.append((ui_text("editdataset.point_result"), "points"))
        if end:
            choices.append((ui_text("editdataset.fixed_length"), "length"))
        self.mode = ChoiceField(choices)
        self.number = IntegerField("1")
        self.number.set_number(1)
        self.source = ChoiceField((item["name"], item["id"]) for item in sources)
        self.channel = ChoiceField()
        self.source.setAccessibleName(ui_text("editdataset.point_result"))
        self.channel.setAccessibleName(ui_text("common.channel"))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(self.mode)
        layout.addWidget(self.number)
        layout.addWidget(self.source)
        layout.addWidget(self.channel)
        self.mode.currentIndexChanged.connect(self._sync)
        self.source.currentIndexChanged.connect(self._source_changed)
        self.number.textChanged.connect(self.changed)
        self.channel.currentIndexChanged.connect(self.changed)
        self._source_changed()
        self._sync()

    def _source_changed(self):
        item = self._sources.get(self.source.currentData())
        choices: list[tuple[str, object]] = [(ui_text("editdataset.own_point"), "each")]
        if item is not None:
            choices.extend((ui_text("common.channel_no", channel=c), c) for c in item["channels"])
        self.channel.set_choices(choices, "each")
        self.changed.emit()

    def _sync(self):
        mode = self.mode.currentData()
        pattern = r"[0-9]+" if mode == "length" else r"[0-9]*[1-9][0-9]*"
        validator = self.number.validator()
        if isinstance(validator, QRegularExpressionValidator):
            validator.setRegularExpression(QRegularExpression(pattern))
        self.number.setVisible(mode in ("row", "length"))
        self.source.setVisible(mode == "points")
        self.channel.setVisible(mode == "points")
        self.changed.emit()

    def value(self) -> tuple[EditRowBound, int | None] | None:
        """返回界面行边界及可选固定长度；输入无效时返回 None。"""
        mode = self.mode.currentData()
        if mode == "unbounded":
            return {"kind": "unbounded"}, None
        if mode == "snapshot":
            return (self._snapshot, None) if self._snapshot is not None else None
        if mode == "points":
            source = self.source.currentData()
            channel = self.channel.currentData()
            if isinstance(source, int) and self.channel.currentIndex() >= 0:
                return {"kind": "points", "dataset": source, "channel": channel if isinstance(channel, int) else None}, None
            return None
        if mode not in ("row", "length"):
            return None
        number = self.number.number()
        if number is None:
            return None
        return ({"kind": "unbounded"}, number) if mode == "length" else ({"kind": "row", "row": number}, None)

    def set_default(self, bound: EditRowBound | None, length: int | None = None):
        """回填界面口径的边界默认值及同组长度。"""
        if length is not None:
            self.mode.set_value("length")
            self.number.set_number(length)
        elif bound is not None:
            kind = bound["kind"]
            if kind == "snapshot":
                self._snapshot = bound
                self.mode.addItem(ui_text("editdataset.bound_snapshot"), "snapshot")
            self.mode.set_value(kind)
            if bound["kind"] == "row":
                self.number.set_number(bound["row"])
            elif bound["kind"] == "points":
                self.source.set_value(bound["dataset"])
                self.channel.set_value("each" if bound["channel"] is None else bound["channel"])


class _OrderedChoice(QWidget):
    changed = Signal()

    def __init__(self, values: dict[int, BadgeLabel], selected: list[int] | None = None):
        super().__init__()
        self.list = QListWidget()
        self.list.setProperty("role", "reorderChecklist")
        self.list.setMinimumHeight(92)
        self.list.setMaximumHeight(174)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setTextElideMode(Qt.TextElideMode.ElideRight)
        delegate = BadgeRowDelegate(self.list)
        delegate.fit_badges(values.values())
        self.list.setItemDelegate(delegate)
        self.list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        chosen = list(values) if selected is None else [key for key in selected if key in values]
        order = dict.fromkeys([*chosen, *values])
        for key in order:
            label = values[key]
            item = QListWidgetItem(label.text)
            item.setData(BADGE_LABEL_ROLE, label)
            item.setToolTip(plain_tooltip(label.tooltip or label.text))
            item.setData(Qt.ItemDataRole.UserRole, key)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsDragEnabled)
            item.setCheckState(Qt.CheckState.Checked if key in chosen else Qt.CheckState.Unchecked)
            self.list.addItem(item)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(self.list)
        for pairs in ((("reorder.select_all", lambda: self._check(True)), ("reorder.clear", lambda: self._check(False))),
                      (("editdataset.move_up", lambda: self._move(-1)), ("editdataset.move_down", lambda: self._move(1)))):
            actions = QHBoxLayout()
            for label, handler in pairs:
                button = make_action_button(ui_text(label), compact=True)
                button.clicked.connect(handler)
                actions.addWidget(button)
            layout.addLayout(actions)
        self.list.itemChanged.connect(self.changed)
        self.list.model().rowsMoved.connect(self.changed)

    def _check(self, checked: bool):
        with QSignalBlocker(self.list):
            for row in range(self.list.count()):
                self.list.item(row).setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        self.changed.emit()

    def _move(self, delta: int):
        row = self.list.currentRow()
        if row >= 0 and 0 <= row + delta < self.list.count():
            item = self.list.takeItem(row)
            self.list.insertItem(row + delta, item)
            self.list.setCurrentItem(item)
            self.changed.emit()

    def values(self) -> list[int]:
        """按列表中当前顺序返回勾选的实际编号。"""
        return [self.list.item(row).data(Qt.ItemDataRole.UserRole) for row in range(self.list.count())
                if self.list.item(row).checkState() == Qt.CheckState.Checked]


class _Ranges(QWidget):
    changed = Signal()

    def __init__(self, ranges: list[tuple[int, int]] | None = None):
        super().__init__()
        self._fields: list[tuple[QWidget, IntegerField, IntegerField]] = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self._rows = QVBoxLayout()
        self._rows.setSpacing(6)
        layout.addLayout(self._rows)
        add = make_action_button(ui_text("editdataset.add_range"), compact=True)
        add.clicked.connect(lambda: self._add())
        layout.addWidget(add)
        for start, end in ranges or [(1, 1)]:
            self._add(start, end)

    def _add(self, start_value: int = 1, end_value: int = 1):
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        start, end = IntegerField("1"), IntegerField("1")
        start.set_number(start_value)
        end.set_number(end_value)
        for field in (start, end):
            validator = field.validator()
            if isinstance(validator, QRegularExpressionValidator):
                validator.setRegularExpression(QRegularExpression(r"[0-9]*[1-9][0-9]*"))
        start.setAccessibleName(ui_text("editdataset.start"))
        end.setAccessibleName(ui_text("editdataset.end_inclusive"))
        remove = make_action_button("−", compact=True)
        remove.setToolTip(ui_text("editdataset.remove_range"))
        remove.setAccessibleName(ui_text("editdataset.remove_range"))
        remove.clicked.connect(lambda: self._remove(row))
        layout.addWidget(start, 1)
        layout.addWidget(make_label("–", "status"))
        layout.addWidget(end, 1)
        layout.addWidget(remove)
        self._rows.addWidget(row)
        self._fields.append((row, start, end))
        start.textChanged.connect(self.changed)
        end.textChanged.connect(self.changed)
        self.changed.emit()

    def _remove(self, row: QWidget):
        if len(self._fields) > 1:
            self._fields = [entry for entry in self._fields if entry[0] is not row]
            self._rows.removeWidget(row)
            row.deleteLater()
            self.changed.emit()

    def values(self) -> list[tuple[int, int]] | None:
        """收集一基闭区间，任一行范围无效时返回 None。"""
        values = []
        for _, start, end in self._fields:
            a, b = start.number(), end.number()
            if a is None or b is None or a > b:
                return None
            values.append((a, b))
        return values


def _registered_label(fallback: str, *keys: str) -> str:
    """允许用户登记的处理操作直接显示尚未收录的名称。"""
    for key in keys:
        try:
            return ui_text(key)
        except KeyError:
            continue
    return fallback


class _RegisteredOperationFields(QWidget):
    """依据登记参数类型、约束及默认值生成处理字段。

    候选编号来自当前草稿，长度与终点共用边界控件，选列可排除另一个参数选择的 X。
    自定义登记项沿用相同的控件及收集逻辑，参数以界面口径统一交由接线层转换。
    """

    changed = Signal()

    def __init__(self, operation: EditOperationItem, state: EditDraftState, result: EditResultValues):
        super().__init__()
        self.operation = operation
        self._parameters = operation["parameters"]
        self._fields: dict[str, QWidget] = {}
        self._choice_counts: dict[str, int] = {}
        self._mappings: dict[str, dict[int, tuple[str, QLineEdit, QCheckBox | None]]] = {}
        self._samples = {item["id"]: BadgeLabel(str(item["id"]), item["name"]) for item in state["samples"]}
        self._channels = {item["id"]: BadgeLabel(f'c{item["id"]}', item["unit"]) for item in state["channels"]}
        title_items = state["channel_titles"]
        if state["table_type"] == "output" and title_items:
            self._channels = channel_title_badges(title_items)
        self._mixed_channels = {item["id"] for item in title_items if len(item["titles"]) > 1}
        self._length = next((parameter for parameter in self._parameters if parameter["type"] == "length"), None)
        self.form = FormGrid()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addLayout(self.form)
        for parameter in self._parameters:
            name, kind = parameter["name"], parameter["type"]
            if kind == "length":
                continue
            if kind in ("channel_texts", "sample_texts"):
                self._add_mapping(parameter)
                continue
            label = _registered_label(name, f'editdataset.param_{operation["name"]}_{name}', f"editdataset.param_{name}")
            field = self._make_field(parameter, state, result)
            self._fields[name] = field
            if isinstance(field, _OrderedChoice):
                layout.addWidget(field)
            else:
                anchor = field.mode if isinstance(field, _BoundField) else field._fields[0][0] if isinstance(field, _Ranges) else None
                self.form.add_row(label, field, label_anchor=anchor)
            field.setAccessibleName(label)
        if any(parameter["type"] in ("row_start", "row_end") for parameter in self._parameters):
            hint = make_label(state["points_reason"] or (ui_text("editdataset.no_points") if not state["point_sources"] else ""), "status")
            hint.setWordWrap(True)
            layout.addWidget(hint)
        if self._parameters and all(parameter.get("none_means") == "omit" for parameter in self._parameters):
            hint = make_label(ui_text("editdataset.omit_filter_hint"), "status")
            hint.setWordWrap(True)
            layout.addWidget(hint)
        layout.addStretch(1)

    def _add_mapping(self, parameter: EditParameterItem):
        choices = self._channels if parameter["type"] == "channel_texts" else self._samples
        default = parameter.get("default")
        mapping: dict[int, tuple[str, QLineEdit, QCheckBox | None]] = {}
        for key, label in choices.items():
            text = cast(dict[int, str], default).get(key, label.name) if isinstance(default, dict) else label.name
            field = QLineEdit(str(text))
            field.setToolTip(plain_tooltip(label.tooltip or label.name))
            unify = None
            if parameter["type"] == "channel_texts" and key in self._mixed_channels:
                unify = QCheckBox(ui_text("editdataset.unify_title"))
                initial = isinstance(default, dict) and key in default
                field.setText(str(text) if initial else "")
                field.setPlaceholderText(ui_text("editdataset.keep_titles"))
                field.setEnabled(initial)
                unify.setChecked(initial)
                unify.setToolTip(plain_tooltip(label.tooltip or label.name))
                unify.toggled.connect(field.setEnabled)
                unify.toggled.connect(self.changed)
                self.form.add_row(label.number, make_input_row((unify, 0), (field, 1)))
            else:
                self.form.add_row(label.number, field)
            mapping[key] = label.name, field, unify
            field.textChanged.connect(self.changed)
        self._mappings[parameter["name"]] = mapping

    def _make_field(self, parameter: EditParameterItem, state: EditDraftState, result: EditResultValues) -> QWidget:
        kind, name = parameter["type"], parameter["name"]
        default = parameter.get("default")
        if kind in ("row_start", "row_end"):
            field = _BoundField(state["point_sources"], end=kind == "row_end" and self._length is not None)
            length = self._length.get("default") if kind == "row_end" and self._length is not None else None
            field.set_default(cast(EditRowBound | None, default), cast(int | None, length))
            if not parameter["optional"] and default is None and length is None:
                field.mode.set_value("row")
            field.changed.connect(self.changed)
            return field
        if kind == "row_ranges":
            ranges = _Ranges(cast(list[tuple[int, int]] | None, default))
            ranges.changed.connect(self.changed)
            return ranges
        if kind in ("channels", "samples") and parameter.get("ordered"):
            options = self._channels if kind == "channels" else self._samples
            self._choice_counts[name] = len(options)
            order = _OrderedChoice(options, cast(list[int] | None, default))
            order.changed.connect(self.changed)
            return order
        if kind in ("channels", "samples", "texts"):
            if kind == "texts":
                texts = result["column_names"] if parameter.get("source") == "names" else [column.get("unit", "") for column in result["columns"]]
                text_options = {text: BadgeLabel("", text or ui_text("editdataset.empty_text")) for text in texts}
                text_selection = _filter(text_options, all_selected=parameter.get("none_means") == "all")
                self._choice_counts[name] = len(text_options)
                if isinstance(default, list):
                    text_selection.set_selected(cast(list[str], default))
                text_selection.selection_changed.connect(self.changed)
                return text_selection
            else:
                options = self._samples if kind == "samples" else self._channels
                selection = _filter(options, samples=kind == "samples", all_selected=parameter.get("none_means") == "all")
            self._choice_counts[name] = len(options)
            if isinstance(default, list):
                selection.set_selected(cast(list[int], default))
            selection.selection_changed.connect(self.changed)
            return selection
        if kind in ("channel", "dataset", "choice", "x"):
            return self._choice_field(parameter, state)
        if kind == "bool":
            checkbox = QCheckBox()
            if parameter["optional"]:
                checkbox.setTristate(True)
            checkbox.setCheckState(Qt.CheckState.PartiallyChecked if default is None and parameter["optional"]
                                   else Qt.CheckState.Checked if default else Qt.CheckState.Unchecked)
            checkbox.checkStateChanged.connect(self.changed)
            return checkbox
        if kind in ("number", "integer"):
            placeholder = ui_text("editdataset.no_limit") if parameter["optional"] else ""
            number = NumberField(placeholder) if kind == "number" else IntegerField(placeholder)
            if isinstance(number, IntegerField) and parameter.get("minimum", -1) < 0:
                number.setValidator(QRegularExpressionValidator(QRegularExpression(r"[+-]?[0-9]+"), number))
            number.setText("" if default is None else str(default))
            number.textChanged.connect(self.changed)
            return number
        text = QLineEdit("" if default is None else str(default))
        if parameter["optional"]:
            text.setPlaceholderText(ui_text("common.default"))
        text.textChanged.connect(self.changed)
        return text

    def _choice_field(self, parameter: EditParameterItem, state: EditDraftState) -> ChoiceField:
        kind, name = parameter["type"], parameter["name"]
        choices: list[tuple[str, object]] = []
        if kind == "x":
            choices.append((ui_text("compute.x_index"), "index"))
        if parameter["optional"]:
            choices.append((ui_text("editdataset.x_none" if kind == "x" else "common.none"), None))
        if kind in ("channel", "x"):
            choices.extend((label.text, key) for key, label in self._channels.items())
        elif kind == "dataset":
            choices.extend((item["name"], item["id"]) for item in state["datasets"])
        else:
            for value in parameter.get("choices", []):
                if value is None and parameter["optional"]:
                    continue
                label = _registered_label(str(value), f'editdataset.choice_{self.operation["name"]}_{name}_{value}',
                                          f"editdataset.choice_{name}_{value}")
                choices.append((label, value))
        field = ChoiceField(choices)
        if kind in ("channel", "x"):
            for key, label in self._channels.items():
                index = field.findData(key)
                if index >= 0 and label.tooltip:
                    field.setItemData(index, plain_tooltip(label.tooltip), Qt.ItemDataRole.ToolTipRole)
        if "default" in parameter:
            field.set_value(parameter["default"])
        field.currentIndexChanged.connect(self.changed)
        return field

    def value(self) -> OperationEditValues | None:
        """收集有效参数为通用操作载荷，缺失必填项或输入无效时返回 None。"""
        params: dict[str, EditParameterValue] = {}
        for parameter in self._parameters:
            name, kind = parameter["name"], parameter["type"]
            if kind == "length":
                continue
            field = self._fields.get(name)
            if isinstance(field, _BoundField):
                bound = field.value()
                if bound is None or (not parameter["optional"] and bound[0]["kind"] == "unbounded" and bound[1] is None):
                    return None
                params[name] = bound[0]
                if kind == "row_end" and self._length is not None:
                    params[self._length["name"]] = bound[1]
            elif isinstance(field, _Ranges):
                ranges = field.values()
                if ranges is None:
                    return None
                params[name] = ranges
            elif isinstance(field, (_OrderedChoice, _CheckFilterButton)):
                params[name] = field.values() if isinstance(field, _OrderedChoice) else field.selected_in_order()
            elif isinstance(field, ChoiceField):
                if not field.has_enabled_selection():
                    return None
                params[name] = field.currentData()
            elif isinstance(field, QCheckBox):
                params[name] = None if field.checkState() == Qt.CheckState.PartiallyChecked else field.isChecked()
            elif isinstance(field, (NumberField, IntegerField)):
                number = field.number()
                if number is None:
                    if field.text() or not parameter["optional"]:
                        return None
                elif (isinstance(number, float) and not isfinite(number)) or ("minimum" in parameter and number < parameter["minimum"]):
                    return None
                params[name] = number
            elif isinstance(field, QLineEdit):
                params[name] = None if parameter["optional"] and not field.text() else field.text()
            elif name in self._mappings:
                mapping = {key: widget.text() for key, (original, widget, unify) in self._mappings[name].items()
                           if (unify.isChecked() if unify is not None else widget.text() != original)}
                if not mapping and not parameter["optional"]:
                    return None
                params[name] = mapping or None
        for parameter in self._parameters:
            name = parameter["name"]
            field = self._fields.get(name)
            if not isinstance(field, (_OrderedChoice, _CheckFilterButton)):
                continue
            selected = cast(list[int] | list[str], params[name])
            excluded = params.get(parameter.get("exclude", ""))
            filtered = [value for value in selected if value != excluded] if isinstance(excluded, int) else selected
            mode = parameter.get("none_means")
            if not filtered and mode != "omit":
                return None
            if mode == "all" and len(selected) == self._choice_counts.get(name):
                params[name] = None
            elif mode == "omit" and not filtered:
                params[name] = None
            else:
                params[name] = cast(list[int] | list[str], filtered)
        bounds = {parameter["type"]: cast(EditRowBound, params[parameter["name"]]) for parameter in self._parameters
                  if parameter["type"] in ("row_start", "row_end")}
        start, end = bounds.get("row_start"), bounds.get("row_end")
        if start is not None and end is not None and start["kind"] == "row" and end["kind"] == "row":
            if start["row"] > end["row"]:
                return None
        return {"kind": "operation", "name": self.operation["name"], "params": params}


class EditDatasetDialog(QDialog):
    """数据集工作台的被动视图，统一只读查看、表格编辑及处理步骤。

    接线负责窗口复用、草稿创建、操作提交与关闭确认。工作表按需读取只读数值，
    解锁后由接线提供完整编辑表，处理区可独立开合并保留用户调整的分区宽度。
    """

    apply_requested = Signal(object)
    undo_requested = Signal()
    redo_requested = Signal()
    table_edit_requested = Signal()
    table_finish_requested = Signal(object)
    table_cancel_requested = Signal()
    save_requested = Signal()
    convert_requested = Signal(str)
    export_requested = Signal()
    close_requested = Signal()
    processing_requested = Signal()
    processing_closed = Signal()
    copy_table_requested = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("editDatasetDialog")
        self.setProperty("role", "formDialog")
        self.setWindowTitle(ui_text("editdataset.workbench"))
        self.setMinimumSize(860, 620)
        self.resize(1100, 680)
        self._state: EditDraftState | None = None
        self._result: EditResultValues | None = None
        self._fields: _RegisteredOperationFields | None = None
        self._operations: dict[str, EditOperationItem] = {}
        self._busy = False
        self._editing = False
        self._confirmed_close = False
        self._dataset_id: int | None = None
        self._processing_visible = False
        self._select_edit_context = False

        self._source = ElidedLabel()
        self._source.setObjectName("dataPreviewName")
        self._source.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._status = make_label("", "status")
        self._table_type_label = make_label("", "status")
        self._convert = make_action_button(ui_text("editdataset.convert_to_output"), compact=True)
        self._convert.clicked.connect(self._request_conversion)
        heading = QHBoxLayout()
        heading.addWidget(make_label(ui_text("editdataset.workbench"), "heading"))
        heading.addStretch(1)
        heading.addWidget(self._source, 2)
        heading.addWidget(self._table_type_label)
        heading.addWidget(self._convert)
        heading.addWidget(self._status)

        self._operation = ChoiceField()
        self._operation.setObjectName("editDatasetOperation")
        self._operation.currentIndexChanged.connect(self._rebuild_form)
        settings = QWidget()
        settings_layout = QVBoxLayout(settings)
        settings_layout.setContentsMargins(0, 0, 0, 0)
        settings_layout.setSpacing(8)
        settings_layout.addWidget(make_label(ui_text("editdataset.operation"), "formHeading"))
        settings_layout.addWidget(self._operation)
        self._form_host = QWidget()
        self._form_layout = QVBoxLayout(self._form_host)
        self._form_layout.setContentsMargins(0, 0, 0, 0)
        settings_layout.addWidget(scroll_plot_options(self._form_host), 1)
        self._apply = make_action_button(ui_text("editdataset.apply_step"))
        self._apply.clicked.connect(self._request_apply)
        settings_layout.addWidget(self._apply)

        history = QWidget()
        history_layout = QVBoxLayout(history)
        history_layout.setContentsMargins(0, 0, 0, 0)
        history_layout.setSpacing(8)
        history_layout.addWidget(make_label(ui_text("editdataset.history"), "formHeading"))
        self._history = QListWidget()
        self._history.setProperty("role", "editHistory")
        self._history.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self._history.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._history.setTextElideMode(Qt.TextElideMode.ElideRight)
        self._history.setMinimumHeight(64)
        history_layout.addWidget(self._history, 1)
        history_actions = QHBoxLayout()
        self._undo = make_action_button(ui_text("editdataset.table_undo"), compact=True)
        self._redo = make_action_button(ui_text("editdataset.table_redo"), compact=True)
        self._undo.clicked.connect(self.undo_requested.emit)
        self._redo.clicked.connect(self.redo_requested.emit)
        history_actions.addWidget(self._undo)
        history_actions.addWidget(self._redo)
        self._details = make_action_button(ui_text("editdataset.details"), compact=True)
        self._details.clicked.connect(self._show_details)
        history_actions.addWidget(self._details)
        history_layout.addLayout(history_actions)
        self._left = make_panel("editDatasetProcessing")
        self._left.setProperty("role", "section")
        left = QVBoxLayout(self._left)
        left.setContentsMargins(12, 12, 12, 12)
        left.setSpacing(12)
        left.addWidget(settings, 5)
        rule = make_panel("editDatasetHistoryRule")
        rule.setFixedHeight(1)
        left.addWidget(rule)
        left.addWidget(history, 2)

        self._body = body = QSplitter(Qt.Orientation.Horizontal)
        body.setChildrenCollapsible(False)
        body.setHandleWidth(24)
        body.addWidget(self._left)
        self._editor = EditTablePanel()
        body.addWidget(self._editor)
        body.setSizes([380, 630])
        self._left.hide()
        self._editor.external_finish_requested.connect(self.table_finish_requested.emit)
        self._editor.copy_table_requested.connect(self.copy_table_requested.emit)
        self._editor.edit_state_changed.connect(self._sync_buttons)
        self._close = make_action_button(ui_text("common.close"))
        self._edit = make_action_button(ui_text("editdataset.workbench_unlock"))
        self._save = make_action_button(ui_text("editdataset.save"), primary=True)
        self._export = make_action_button(ui_text("catalog.export_data"))
        self._output_notice = ElidedLabel()
        self._output_notice.setProperty("role", "status")
        self._locate_issue = make_action_button(ui_text("editdataset.locate_title_issue"), compact=True)
        self._locate_issue.clicked.connect(self._locate_title_issue)
        self._cancel = make_action_button(ui_text("editdataset.workbench_discard_edit"))
        self._finish = make_action_button(ui_text("editdataset.workbench_lock"))
        self._finish.setProperty("active", True)
        self._processing = make_action_button(ui_text("editdataset.workbench_processing"))
        self._processing.setProperty("outlined", True)
        self._processing.setCheckable(True)
        self._editor.set_mode_buttons(self._processing, self._edit, self._finish)
        self._processing.clicked.connect(self._request_processing)
        self._close.clicked.connect(self.close_requested.emit)
        self._edit.clicked.connect(self._request_unlock)
        self._save.clicked.connect(self.save_requested.emit)
        self._export.clicked.connect(self.export_requested.emit)
        self._cancel.clicked.connect(self.table_cancel_requested.emit)
        self._finish.clicked.connect(self._finish_table)
        footer, actions = make_dialog_footer()
        actions.addWidget(self._output_notice, 1)
        actions.addWidget(self._locate_issue)
        for button in (self._cancel, self._close, self._export, self._save):
            actions.addWidget(button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)
        layout.addLayout(heading)
        layout.addWidget(body, 1)
        layout.addWidget(footer)
        self._sync_buttons()

    def set_operations(self, items: Sequence[EditOperationItem]):
        """回填已登记操作，保留可用的当前选择并静默重建参数区。"""
        operations = {item["name"]: item for item in items}
        if list(operations.items()) == list(self._operations.items()):
            return
        self._operations = operations
        current = self._operation.currentData()
        choices = [(_registered_label(name, f"editdataset.op_{name}"), name) for name in operations]
        self._operation.set_choices(choices, current if current in operations else next(iter(operations), None))
        self._rebuild_form()

    def set_preview(self, dataset_id: int | None, title: str, values: WorkbenchTableValues | None, *,
                    selected_samples: list[int] | None = None, selected_channels: list[int] | None = None):
        """绑定已登记的数据集或清空干净窗口，回到锁定的只读工作表。"""
        reset = self._dataset_id != dataset_id
        self._dataset_id = dataset_id
        self._state = None
        self._result = None
        self._editing = False
        self.set_base_name(title)
        self._processing_visible = False
        self._left.hide()
        self._processing.setChecked(False)
        self._editor.set_preview(values, reset=reset, selected_samples=selected_samples, selected_channels=selected_channels)
        self._editor.select_context(editing=False)
        self._select_edit_context = True
        self._sync_buttons()

    def set_processing_visible(self, visible: bool):
        """接线回填处理区域状态。"""
        if visible and not self._processing_visible and not self._editing:
            self._select_edit_context = True
        self._processing_visible = visible
        self._left.setVisible(visible)
        self._processing.setChecked(visible)
        self._processing.setToolTip(ui_text("editdataset.workbench_hide_processing" if visible else "editdataset.workbench_processing"))
        self._sync_buttons()

    def set_base_name(self, name: str):
        """只刷新数据集名称，保留当前工作表、选区和未提交编辑。"""
        self._source.set_full_text(name)

    def _request_processing(self):
        if self._processing_visible:
            self.processing_closed.emit()
        else:
            self.processing_requested.emit()
            # 接线确认处理区已展开后，再按需要进入同一草稿的表格编辑期。
            if self._processing_visible and not self._editing:
                self._request_unlock()
        self._processing.setChecked(self._processing_visible)

    def _request_unlock(self):
        self._select_edit_context = True
        self.table_edit_requested.emit()

    def set_clipboard_text(self, text: str):
        """由接线生成的整表原始 TSV 写入剪贴板。"""
        QApplication.clipboard().setText(text)
        self._editor.copy_completed()

    def set_draft(self, state: EditDraftState, result: EditResultValues):
        """同步同一草稿状态与结果；界面锁定时切回轻量只读投影。"""
        self._state, self._result = state, result
        self.set_base_name(state["base"]["name"])
        self._editing = state["locked"]
        if not self._editing:
            self._editor.set_preview(result)
        self._history.clear()
        self._history.addItem(ui_text("editdataset.initial"))
        for entry in state["history"]:
            item = QListWidgetItem(entry["summary"])
            item.setToolTip(plain_tooltip(entry["summary"]))
            self._history.addItem(item)
        current = self._history.item(state["history_index"])
        if current is not None:
            font = current.font()
            font.setWeight(QFont.Weight.DemiBold)
            current.setFont(font)
            current.setText(f"●  {current.text()}")
        for row in range(state["history_index"] + 1, self._history.count()):
            self._history.item(row).setFlags(Qt.ItemFlag.ItemIsSelectable)
        self._rebuild_form()
        self._details.setVisible(bool(result["starts"] or result["sample_rows"]))
        self._sync_buttons()

    def set_table(self, table: TableData):
        """进入界面解锁状态，以完整表格支持可见列的局部编辑。"""
        table_type = self._state["table_type"] if self._state is not None else "dataset"
        self._editor.set_table(table, table_type=table_type)
        self._editing = True
        if self._select_edit_context:
            self._editor.select_context(editing=True)
            self._select_edit_context = False
        self._sync_buttons()

    def set_table_error(self, error: EditTableErrorValues):
        """定位接线返回的校验错误，保留当前编辑及未提交文本。"""
        self._editor.set_error(error)
        self._sync_buttons()

    def visible_columns(self) -> list[int] | None:
        """返回筛选后的实际可见物理列，整表可见时返回 None。"""
        return self._editor.visible_columns()

    def _request_conversion(self):
        table_type = self._state["table_type"] if self._state is not None else "dataset"
        self.convert_requested.emit("dataset" if table_type == "output" else "output")

    def _locate_title_issue(self):
        if self._state is not None and (issue := self._state["title_issue"]) is not None:
            self._editor.set_error({"key": "dataset.unit_mismatch", "message": issue["message"],
                                    "field": "unit", "row": None, "column": issue["column"]})

    def confirm_output(self, issue: EditTitleIssueValues) -> bool:
        """确认是否将标题冲突的本轮操作作为输出表继续，默认继续编辑。"""
        dialog = QMessageBox(self)
        dialog.setWindowTitle(ui_text("editdataset.confirm_output_title"))
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText(ui_text("editdataset.confirm_output_prompt", message=issue["message"]))
        convert = dialog.addButton(ui_text("editdataset.confirm_output_continue"), QMessageBox.ButtonRole.AcceptRole)
        keep = dialog.addButton(ui_text("editdataset.confirm_output_keep"), QMessageBox.ButtonRole.RejectRole)
        convert.setProperty("variant", "primary")
        keep.setProperty("variant", "neutral")
        dialog.setDefaultButton(keep)
        dialog.setEscapeButton(keep)
        dialog.exec()
        confirmed = dialog.clickedButton() is convert
        dialog.deleteLater()
        return confirmed

    def table_changed(self) -> bool:
        """先提交当前输入框中的文本，再判断本轮表格是否发生有效修改。"""
        self._editor.commit_editor()
        return self._editing and self._editor.model is not None and self._editor.model.changed()

    def table_value(self) -> TableData | str | None:
        """返回解锁期完整表格；含无效输入时保留 TSV 原文供后端定位。"""
        if not self._editing or self._editor.model is None:
            return None
        self._editor.commit_editor()
        return self._editor.model.table_value()

    def _close_confirmation(self, can_save: bool, can_export: bool = False) -> QMessageBox:
        dialog = QMessageBox(self)
        dialog.setWindowTitle(ui_text("editdataset.workbench"))
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText(ui_text("editdataset.close_output_prompt" if can_export else "editdataset.close_prompt"))
        if can_save:
            dialog.addButton(ui_text("editdataset.close_save"), QMessageBox.ButtonRole.AcceptRole)
        if can_export:
            dialog.addButton(ui_text("editdataset.close_export"), QMessageBox.ButtonRole.YesRole)
        discard = dialog.addButton(ui_text("editdataset.close_discard"), QMessageBox.ButtonRole.DestructiveRole)
        keep = dialog.addButton(ui_text("editdataset.close_keep"), QMessageBox.ButtonRole.RejectRole)
        discard.setProperty("variant", "danger")
        style = discard.style()
        style.unpolish(discard)
        style.polish(discard)
        for button in dialog.buttons():
            button.ensurePolished()
        width = max(button.fontMetrics().horizontalAdvance(button.text()) + 28 for button in dialog.buttons())
        for button in dialog.buttons():
            button.setMinimumWidth(width)
        dialog.setDefaultButton(keep)
        dialog.setEscapeButton(keep)
        return dialog

    def confirm_close(self, can_save: bool, can_export: bool = False) -> EditCloseChoice:
        """询问未保存改动的处置方式，由接线执行保存或关闭。"""
        dialog = self._close_confirmation(can_save, can_export)
        dialog.exec()
        clicked = dialog.clickedButton()
        role = dialog.buttonRole(clicked) if clicked is not None else QMessageBox.ButtonRole.RejectRole
        dialog.deleteLater()
        if role == QMessageBox.ButtonRole.AcceptRole:
            return "save"
        if role == QMessageBox.ButtonRole.YesRole:
            return "export"
        if role == QMessageBox.ButtonRole.DestructiveRole:
            return "discard"
        return "keep"

    def set_busy(self, busy: bool):
        """更新处理期间的操作可用状态。"""
        self._busy = busy
        self._sync_buttons()

    def close_confirmed(self):
        """接线确认关闭或保存成功后结束窗口。"""
        self._confirmed_close = True
        self.accept()

    def reject(self):
        if self._confirmed_close:
            super().reject()
        else:
            self.close_requested.emit()

    def closeEvent(self, event: QCloseEvent):
        if self._confirmed_close:
            super().closeEvent(event)
        else:
            event.ignore()
            self.close_requested.emit()

    def _sync_operation_availability(self):
        """没有其他数据集时禁用需要必填数据集参数的登记操作。"""
        if self._state is None:
            return
        model = self._operation.model()
        if not isinstance(model, QStandardItemModel):
            return
        has_candidates = bool(self._state["datasets"])
        with QSignalBlocker(self._operation):
            enabled_rows = []
            for row in range(self._operation.count()):
                operation = self._operations[self._operation.itemData(row)]
                requires_dataset = any(parameter["type"] == "dataset" and not parameter["optional"]
                                       for parameter in operation["parameters"])
                enabled = has_candidates or not requires_dataset
                model.item(row).setEnabled(enabled)
                if enabled:
                    enabled_rows.append(row)
            if not self._operation.has_enabled_selection():
                self._operation.setCurrentIndex(enabled_rows[0] if enabled_rows else -1)

    def _rebuild_form(self):
        if self._state is None or self._result is None:
            return
        self._sync_operation_availability()
        if self._fields is not None:
            self._fields.hide()
            self._form_layout.removeWidget(self._fields)
            self._fields.deleteLater()
        name = self._operation.currentData()
        operation = self._operations.get(name)
        self._fields = _RegisteredOperationFields(operation, self._state, self._result) if operation is not None else None
        if self._fields is None:
            self._sync_buttons()
            return
        self._form_layout.addWidget(self._fields)
        self._fields.changed.connect(self._sync_buttons)
        self._sync_buttons()

    def _sync_buttons(self):
        """界面解锁不阻断草稿命令，接线执行自动提交与重新解锁。"""
        state = self._state
        available = not self._busy
        pending = self._editing and self._editor.has_pending_changes()
        has_history = state is not None and state["history_index"] > 0
        can_redo = state is not None and state["history_index"] < len(state["history"])
        self._left.setEnabled(available and state is not None)
        self._editor.setEnabled(available)
        self._apply.setEnabled(available and state is not None and self._fields is not None and self._fields.value() is not None)
        self._undo.setEnabled(available and (has_history or pending))
        self._redo.setEnabled(available and can_redo and not pending)
        self._redo.setToolTip(ui_text("editdataset.workbench_redo_pending") if can_redo and pending else "")
        self._processing.setEnabled(available and self._dataset_id is not None)
        self._edit.setVisible(not self._editing)
        self._edit.setEnabled(available and self._editor._preview_model is not None)
        self._save.show()
        output = state is not None and state["table_type"] == "output"
        issue = state["title_issue"] if state is not None else None
        # 未提交的改格可能已解决标题冲突，允许接线先提交再校验严格资格。
        blocking_issue = issue if not pending else None
        issue_tooltip = plain_tooltip(blocking_issue["message"]) if blocking_issue is not None else ""
        has_table = self._editor._active_model is not None
        self._save.setEnabled(available and blocking_issue is None and (pending or bool(state and state["dirty"])))
        self._save.setToolTip(issue_tooltip)
        self._table_type_label.setText(ui_text("editdataset.table_type_output" if output else "editdataset.table_type_dataset"))
        self._table_type_label.setVisible(has_table)
        self._convert.setText(ui_text("editdataset.convert_to_dataset" if output else "editdataset.convert_to_output"))
        self._convert.setVisible(has_table)
        self._convert.setEnabled(available and has_table and blocking_issue is None)
        self._convert.setToolTip(issue_tooltip)
        self._export.setEnabled(available and has_table)
        if output:
            notice = "editdataset.output_pending" if pending else "editdataset.output_unavailable" if issue is not None else "editdataset.output_ready"
            message = ui_text(notice)
            detail = issue["message"] if issue is not None else ""
            self._output_notice.set_full_text(f"{message} · {detail}" if detail and not pending else message)
            self._output_notice.setToolTip(issue_tooltip)
        else:
            self._output_notice.set_full_text("")
            self._output_notice.setToolTip("")
        self._locate_issue.setVisible(output and issue is not None)
        self._locate_issue.setEnabled(available and not pending)
        export_primary = output and blocking_issue is not None
        for button, primary in ((self._export, export_primary), (self._save, not export_primary)):
            variant = "primary" if primary else "neutral"
            if button.property("variant") != variant:
                button.setProperty("variant", variant)
                button.style().unpolish(button)
                button.style().polish(button)
        self._close.setEnabled(available)
        for button in (self._cancel, self._finish):
            button.setVisible(self._editing)
            button.setEnabled(available and self._editor.model is not None)
        if self._editing:
            status = "editdataset.locked"
        elif state is not None:
            status = "editdataset.dirty" if state["dirty"] else "editdataset.workbench_draft_state"
        else:
            status = "editdataset.workbench_readonly_state"
        self._status.setText(ui_text(status) if self._dataset_id is not None else "")

    def _request_apply(self):
        if self._fields is not None and not self._busy:
            values = self._fields.value()
            if values is not None:
                self.apply_requested.emit(values)

    def _finish_table(self):
        if not self._busy and (value := self.table_value()) is not None:
            self.table_finish_requested.emit(value)

    def _show_details(self):
        if self._result is None:
            return
        result = self._result
        dialog = QDialog(self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.setProperty("role", "formDialog")
        dialog.setWindowTitle(ui_text("editdataset.details"))
        dialog.resize(520, 340)
        rows = QListWidget()
        for sample, count in result["sample_rows"].items():
            rows.addItem(ui_text("editdataset.sample_rows", sample=sample, rows=count))
        for (sample, channel), text in result["range_labels"].items():
            rows.addItem(ui_text("editdataset.trim_detail", sample=sample, channel=channel, span=text))
        layout = QVBoxLayout(dialog)
        layout.addWidget(rows, 1)
        close = make_action_button(ui_text("common.close"))
        close.clicked.connect(dialog.accept)
        layout.addWidget(close)
        dialog.open()
