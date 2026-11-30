"""Edit a draft for a group bound to one dataset."""

import re

from collections.abc import Sequence
from typing import Literal, cast

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QColorDialog,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from plotlib.style import HATCHES, LINESTYLES, MARKERS
from plotlib_gui.i18n import ui_text
from plotlib_gui.panels.form_fields import preview_color, style_icon
from plotlib_gui.theme.qt_theme import make_label, plain_tooltip
from plotlib_gui.view_types import (
    ColorValue, GroupChanges, GroupConfigValues, GroupOptions, LineStyleValue, SampleItem,
)

type _StyleField = Literal["color", "linestyle", "marker", "hatch"]

_STYLE_OPTIONS: dict[_StyleField, tuple[str, ...]] = {
    "color": (),
    "linestyle": tuple(LINESTYLES),
    "marker": tuple(MARKERS),
    "hatch": tuple(HATCHES),
}
_STYLE_LABELS = {
    "solid": "line.solid", "dash": "line.dash", "dot": "line.dot", "dashdot": "line.dash_dot",
    "circle": "marker.circle", "square": "marker.square",
    "triangle-up": "marker.triangle_up", "triangle-down": "marker.triangle_down",
    "diamond": "marker.diamond", "cross": "marker.plus", "x": "marker.cross",
    "slash": "hatch.slash", "backslash": "hatch.backslash",
    "vertical": "hatch.vertical", "horizontal": "hatch.horizontal", "none": "hatch.none",
}
_HATCH_LABELS = {"dot": "hatch.dot", "cross": "hatch.cross", "x": "hatch.diagonal_cross"}
_ORIGINAL = "keep-original"


class GroupEditorDialog(QDialog):
    accepted_config = Signal(int, dict)
    accepted_edit = Signal(int, str, dict)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(ui_text("group_editor.new"))
        self.setProperty("role", "formDialog")
        self.setMinimumWidth(620)
        self._dataset_id: int | None = None
        self._editing_name: str | None = None
        self._samples: list[SampleItem] = []
        self._original_members: list[int] = []
        self._changes: dict[_StyleField, str | None] = {}
        self._original_color: ColorValue | None = None

        self._title = make_label(ui_text("group_editor.new"), "heading")
        self._name = QLineEdit()
        self._name.setPlaceholderText(ui_text("group_editor.name_placeholder"))
        name_label = QLabel(ui_text("group_editor.name"))
        name_label.setBuddy(self._name)
        name_row = QHBoxLayout()
        name_row.setSpacing(16)
        name_row.addWidget(name_label)
        name_row.addWidget(self._name, 1)

        self._members = QListWidget()
        self._members.setObjectName("groupMembers")
        self._members.setAccessibleName(ui_text("group_editor.members"))
        self._members.setUniformItemSizes(True)
        self._members.setMinimumHeight(184)
        self._members.currentRowChanged.connect(self._update_order_buttons)
        self._up = QPushButton(ui_text("common.move_up"))
        self._down = QPushButton(ui_text("common.move_down"))
        self._up.clicked.connect(lambda: self._move_member(-1))
        self._down.clicked.connect(lambda: self._move_member(1))
        order_row = QHBoxLayout()
        order_row.setSpacing(8)
        for button in (self._up, self._down):
            button.setProperty("density", "compact")
            order_row.addWidget(button)
        order_row.addStretch()

        members_layout = QVBoxLayout()
        members_layout.setSpacing(8)
        members_layout.addWidget(make_label(ui_text("group_editor.members"), "formHeading"))
        members_layout.addWidget(self._members, 1)
        members_layout.addLayout(order_row)

        self._styles: dict[_StyleField, QComboBox] = {}
        for field in _STYLE_OPTIONS:
            combo = QComboBox()
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
            combo.activated.connect(lambda _index, key=field: self._style_changed(cast(_StyleField, key)))
            self._styles[field] = combo
            self._fill_style(field, None)

        color_button = QPushButton(ui_text("common.color_picker"))
        color_button.setProperty("density", "compact")
        color_button.clicked.connect(self._pick_color)
        color_layout = QVBoxLayout()
        color_layout.setSpacing(8)
        color_layout.addWidget(self._styles["color"])
        color_layout.addWidget(color_button, alignment=Qt.AlignmentFlag.AlignLeft)

        style_form = QFormLayout()
        style_form.setHorizontalSpacing(12)
        style_form.setVerticalSpacing(8)
        color_label = QLabel(ui_text("common.color"))
        color_label.setBuddy(self._styles["color"])
        style_form.addRow(color_label, color_layout)
        style_form.addRow(ui_text("common.line_style"), self._styles["linestyle"])
        style_form.addRow(ui_text("common.marker"), self._styles["marker"])
        style_form.addRow(ui_text("common.hatch"), self._styles["hatch"])
        style_layout = QVBoxLayout()
        style_layout.setSpacing(8)
        style_layout.addWidget(make_label(ui_text("group_editor.style"), "formHeading"))
        style_layout.addLayout(style_form)
        style_layout.addStretch()

        columns = QHBoxLayout()
        columns.setSpacing(24)
        columns.addLayout(members_layout, 1)
        columns.addLayout(style_layout, 1)

        cancel = QPushButton(ui_text("common.cancel"))
        cancel.clicked.connect(self.reject)
        self._submit = QPushButton(ui_text("common.confirm"))
        self._submit.setProperty("variant", "primary")
        self._submit.setDefault(True)
        self._submit.setEnabled(False)
        self._submit.clicked.connect(self.accept)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch()
        buttons.addWidget(cancel)
        buttons.addWidget(self._submit)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(16)
        layout.addWidget(self._title)
        layout.addLayout(name_row)
        layout.addLayout(columns, 1)
        layout.addLayout(buttons)
        self._update_order_buttons()

    def set_dataset(self, dataset_id: int):
        self._dataset_id = dataset_id
        self._submit.setEnabled(True)

    def set_samples(self, samples: Sequence[SampleItem]):
        checked = self._checked_ids() if self._members.count() else self._original_members
        self._samples = list(samples)
        self._fill_members(checked)

    def set_values(self, name: str, options: GroupOptions):
        self._editing_name = name
        self._original_members = list(options["num"])
        self._original_color = options.get("color")
        self._changes.clear()
        self.setWindowTitle(ui_text("group_editor.edit"))
        self._title.setText(ui_text("group_editor.edit"))
        self._name.setReadOnly(True)
        with QSignalBlocker(self._name):
            self._name.setText(name)
        self._fill_members(self._original_members)
        for field in self._styles:
            self._fill_style(field, options.get(field))

    def accept(self):
        dataset_id = self._dataset_id
        if dataset_id is None:
            return
        members = self._checked_ids()
        name = self._editing_name
        draft_name = self._name.text()
        style_changes = self._changes.copy()
        super().accept()
        if name is None:
            options: GroupOptions = {"num": members}
            for field, value in style_changes.items():
                if value is not None:
                    options[field] = value
            config: GroupConfigValues = {draft_name: options}
            self.accepted_config.emit(dataset_id, config)
        else:
            changes: GroupChanges = {}
            for field, value in style_changes.items():
                changes[field] = value
            if members != self._original_members:
                changes["num"] = members
            self.accepted_edit.emit(dataset_id, name, changes)

    def _fill_members(self, checked: list[int]):
        sample_names = {sample["id"]: sample["name"] for sample in self._samples}
        checked_ids = set(checked)
        with QSignalBlocker(self._members):
            self._members.clear()
            for sample_id in dict.fromkeys([*checked, *sample_names]):
                sample_name = sample_names.get(sample_id, "")
                item = QListWidgetItem(f"{sample_id}   {sample_name}".rstrip())
                item.setData(Qt.ItemDataRole.UserRole, sample_id)
                item.setToolTip(plain_tooltip(item.text()))
                item.setCheckState(Qt.CheckState.Checked if sample_id in checked_ids else Qt.CheckState.Unchecked)
                self._members.addItem(item)
        self._update_order_buttons()

    def _checked_ids(self) -> list[int]:
        items = (self._members.item(row) for row in range(self._members.count()))
        return [item.data(Qt.ItemDataRole.UserRole) for item in items if item.checkState() == Qt.CheckState.Checked]

    def _move_member(self, offset: int):
        row = self._members.currentRow()
        destination = row + offset
        if row >= 0 and 0 <= destination < self._members.count():
            item = self._members.takeItem(row)
            self._members.insertItem(destination, item)
            self._members.setCurrentItem(item)

    def _update_order_buttons(self):
        row = self._members.currentRow()
        self._up.setEnabled(row > 0)
        self._down.setEnabled(0 <= row < self._members.count() - 1)

    def _fill_style(self, field: _StyleField, value: ColorValue | LineStyleValue | None):
        combo = self._styles[field]
        with QSignalBlocker(combo):
            combo.clear()
            combo.addItem(ui_text("common.default"), None)
            for option in _STYLE_OPTIONS[field]:
                hatch_key = _HATCH_LABELS.get(option) if field == "hatch" else None
                key = hatch_key or _STYLE_LABELS.get(option)
                label = ui_text(key) if key else option
                combo.addItem(style_icon(field, option), label, option)

            if value is None:
                return
            index = combo.findData(value) if isinstance(value, str) else -1
            if index == -1:
                if field == "color" and isinstance(value, str) and re.fullmatch(r"#[\da-fA-F]{6}", value, re.ASCII):
                    combo.addItem(style_icon(field, value), value, value)
                else:
                    combo.addItem(ui_text("common.custom_keep"), _ORIGINAL)
                index = combo.count() - 1
            combo.setCurrentIndex(index)

    def _style_changed(self, field: _StyleField):
        value = self._styles[field].currentData()
        if value == _ORIGINAL:
            self._changes.pop(field, None)
        else:
            self._changes[field] = value

    def _pick_color(self):
        combo = self._styles["color"]
        value = combo.currentData()
        initial = preview_color(self._original_color if value == _ORIGINAL else value)
        color = QColorDialog.getColor(initial, self, ui_text("group_editor.choose_color"))
        if color.isValid():
            hex_color = color.name()
            with QSignalBlocker(combo):
                index = combo.findData(hex_color)
                if index == -1:
                    combo.addItem(style_icon("color", hex_color), hex_color, hex_color)
                    index = combo.count() - 1
                combo.setCurrentIndex(index)
            self._style_changed("color")
