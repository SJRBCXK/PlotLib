"""单图编辑中的局部输入和字段级草稿。"""

from collections.abc import Iterable
from math import isfinite
from typing import cast

from PySide6.QtCore import Qt
from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import QCheckBox, QComboBox, QLineEdit, QVBoxLayout, QWidget

from plotlib_gui.i18n import ui_choices, ui_text
from plotlib_gui.panels.form_fields import STYLE_LABELS, ChoiceField, ColorField, IntegerField, NumberField, blocked_signals
from plotlib_gui.panels.plot_style_dialog import AxisForm
from plotlib_gui.theme.qt_theme import FormGrid, make_input_row, make_label
from plotlib_gui.view_types import AxisEditStateValues, AxisEditValues, EditLimits, MemberEditChanges, MemberEditStateValues


def changed_settings(current: dict[str, object], original: dict[str, object]) -> dict[str, object]:
    """比较控件的规范化值。样式的空字段沿用原值，清除用整组覆盖操作。"""
    changes = {}
    for key, value in current.items():
        previous = original.get(key)
        if isinstance(value, dict) and isinstance(previous, dict):
            value = changed_settings(value, previous)
            if not value:
                continue
        if value is not None and value != previous:
            changes[key] = value
    return changes


def style_choices(field: str, values: Iterable[str]) -> ChoiceField:
    """使用绘图表单已有的样式与显示名称。"""
    labels = STYLE_LABELS[field]
    return ChoiceField([(ui_text("common.default"), None), *((ui_text(labels[v]), v) for v in values)])


class TextOverride(QWidget):
    """编辑可隐藏的图中文字，并区分隐藏、继承和自定义文字。"""

    def __init__(self, value: str | None, edited: bool, *, hideable: bool = True):
        super().__init__()
        choices = [("edit.inherit", "inherit"), ("common.custom", "custom")]
        if hideable:
            choices.append(("edit.hide_text", "hide"))
        self.mode = ChoiceField(ui_choices(choices))
        self.mode.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.text = QLineEdit(value or "")
        self.text.setCursorPosition(0)
        self.setToolTip(self.text.text())
        self.text.textChanged.connect(self.setToolTip)
        self._initial = "inherit" if not edited else "hide" if hideable and value == "" else "custom"
        self._value = value or ""
        self._hideable = hideable
        self.mode.set_value(self._initial)
        self.mode.currentIndexChanged.connect(lambda: self.text.setEnabled(self.mode.currentData() == "custom"))
        self.text.setEnabled(self._initial == "custom")
        layout = make_input_row((self.mode, 0), (self.text, 1))
        layout.setContentsMargins(0, 0, 0, 0)
        self.setLayout(layout)

    def changed(self) -> bool:
        mode = self.mode.currentData()
        return mode != self._initial or mode == "custom" and self.text.text() != self._value

    def value(self) -> str | None:
        mode = self.mode.currentData()
        if mode == "inherit":
            return None
        return "" if mode == "hide" else self.text.text()

    def input_complete(self) -> bool:
        return self._hideable or self.mode.currentData() != "custom" or bool(self.text.text().strip())


class FigureSizeEditor:
    """编辑图宽和图高，可在当前草稿内锁定最近的有效比例。"""

    def __init__(self, size: tuple[float, float], edited: bool, form: FormGrid):
        self.width_field, self.height_field = NumberField(""), NumberField("")
        self.width_field.setMaximumWidth(112)
        self.height_field.setMaximumWidth(112)
        self.width_field.setAccessibleName(ui_text("appearance.figure_width"))
        self.height_field.setAccessibleName(ui_text("appearance.figure_height"))
        self.width_field.set_number(size[0])
        self.height_field.set_number(size[1])
        self.lock = QCheckBox(ui_text("edit.keep_ratio"))
        self.reset = QCheckBox(ui_text("edit.inherit"))
        self.reset.setVisible(edited)
        self._original = size
        self._ratio = size[0] / size[1]
        self._last_valid = size
        self.lock.toggled.connect(self._lock_current_ratio)
        self.reset.toggled.connect(self.width_field.setDisabled)
        self.reset.toggled.connect(self.height_field.setDisabled)
        self.reset.toggled.connect(self.lock.setDisabled)
        self.width_field.textChanged.connect(lambda: self._resize(self.width_field, self.height_field, 1 / self._ratio))
        self.height_field.textChanged.connect(lambda: self._resize(self.height_field, self.width_field, self._ratio))
        fields = make_input_row(
            (self.width_field, 1), (make_label("×", "label"), 0), (self.height_field, 1),
        )
        fields.addStretch()
        form.add_row(ui_text("edit.size"), fields)
        form.add_row(None, make_input_row((self.lock, 0), (self.reset, 0)))

    def _lock_current_ratio(self, checked: bool):
        if checked:
            self._ratio = self._last_valid[0] / self._last_valid[1]

    def _resize(self, source: NumberField, destination: NumberField, multiplier: float):
        value = source.number()
        if self.lock.isChecked() and value is not None and value > 0 and isfinite(value * multiplier):
            with blocked_signals(destination):
                destination.set_number(float(f"{value * multiplier:.12g}"))
        size = self.value()
        if size is not None and all(isfinite(dimension) and dimension > 0 for dimension in size):
            self._last_valid = size

    def value(self) -> tuple[float, float] | None:
        width, height = self.width_field.number(), self.height_field.number()
        return None if self.reset.isChecked() or width is None or height is None else (width, height)

    def input_complete(self) -> bool:
        size = self.value()
        return self.reset.isChecked() or size is not None and all(isfinite(d) and d > 0 for d in size)

    def changed(self) -> bool:
        return self.value() != self._original


class FigureAxisEditor(QWidget):
    """分别编辑自动或手动范围，以及刻度格式等轴设置。

    选择恢复批次轴设置时清除整根轴的单图覆盖。双空端点明确表示自动范围。
    """

    def __init__(self, state: AxisEditStateValues, direction: str, backend: str):
        super().__init__()
        self._mode = state["range_mode"]
        inherit_label = "edit.inherit" if self._mode == "inherit" else "edit.inherit_axis"
        self.mode = ChoiceField(ui_choices((
            (inherit_label, "inherit"), ("common.auto", "auto"), ("edit.manual_range", "manual"),
        )))
        self.mode.set_value(self._mode)
        self.lower_field = NumberField(ui_text("common.auto"))
        self.upper = NumberField(ui_text("common.auto"))
        self.lower_field.setAccessibleName(ui_text("axis.lower"))
        self.upper.setAccessibleName(ui_text("axis.upper"))
        self._limits = state["value"].get("limits", (None, None))
        self.lower_field.set_number(self._limits[0])
        self.upper.set_number(self._limits[1])
        self._reset = QCheckBox(ui_text("edit.inherit_axis"))
        self._reset.setVisible(state["edited"])
        self._style = AxisForm(direction, show_limits=False)
        self._style.set_backend(backend)
        initial = state["value"]
        self._style.set_values({"scale": initial.get("scale"), "format": initial.get("format"),
                                "scaler": initial.get("scaler"), "color": initial.get("color")})
        self._original = dict(self._style.values())
        self._range_form = form = FormGrid(horizontal_spacing=16)
        form.add_row(ui_text("common.range"), self.mode)
        form.add_row(None, make_input_row((self.lower_field, 1), (make_label(ui_text("common.to"), "label"), 0), (self.upper, 1)))
        form.add_span(self._reset)
        settings = QWidget()
        settings.setMaximumWidth(440)
        rows = QVBoxLayout(settings)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(8)
        rows.addLayout(form)
        rows.addWidget(self._style)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.addWidget(settings, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addStretch()
        self.mode.currentIndexChanged.connect(self._refresh)
        self._reset.toggled.connect(self._refresh)
        self._refresh()

    def showEvent(self, event: QShowEvent):
        """用主题生效后的标签尺寸对齐范围行和轴设置。"""
        super().showEvent(event)
        self._style.align_labels(self._range_form)

    def _clears_axis(self) -> bool:
        return self._reset.isChecked() or self.mode.currentData() == "inherit" and self._mode != "inherit"

    def _refresh(self):
        manual = self.mode.currentData() == "manual" and not self._reset.isChecked()
        self.lower_field.setEnabled(manual)
        self.upper.setEnabled(manual)
        self.mode.setEnabled(not self._reset.isChecked())
        self._style.setEnabled(not self._clears_axis())
        if self.mode.currentData() == "inherit" and self._mode != "inherit":
            self.mode.setToolTip(ui_text("edit.inherit_axis"))
        else:
            self.mode.setToolTip("")

    def input_complete(self) -> bool:
        if self._clears_axis():
            return True
        if self.mode.currentData() == "manual":
            if not all(field.input_complete() for field in (self.lower_field, self.upper)):
                return False
            if self.lower_field.number() is None and self.upper.number() is None:
                return False
        return self._style.input_complete()

    def changes(self) -> AxisEditValues | None:
        """只返回有改动的轴字段。返回 None 表示清除整个轴覆盖。"""
        if self._clears_axis():
            return None
        changes = cast(AxisEditValues, changed_settings(dict(self._style.values()), self._original))
        mode = self.mode.currentData()
        limits: EditLimits = (self.lower_field.number(), self.upper.number()) if mode == "manual" else (None, None)
        if mode != "inherit" and (mode != self._mode or limits != self._limits):
            changes["limits"] = limits
        return changes


class MemberEditor(QWidget):
    """回填成员行数和颜色，提交时把一基闭区间转成零基半开区间。"""

    def __init__(self, sample: int, state: MemberEditStateValues | None):
        super().__init__()
        self._sample = sample
        rows = state["rows"]["value"] if state is not None else None
        self._rows = rows
        self._mode = "inherit"
        if state is not None and state["rows"]["edited"]:
            self._mode = "interval" if isinstance(rows, tuple) else "first"
        self.mode = ChoiceField(ui_choices((
            ("edit.inherit", "inherit"), ("edit.first_rows", "first"), ("edit.row_interval", "interval"),
        )))
        self.mode.set_value(self._mode)
        self.first = IntegerField("")
        self.last = IntegerField("")
        self.first.setMaximumWidth(112)
        self.last.setMaximumWidth(112)
        self._to = make_label(ui_text("common.to"), "label")
        self.first.set_number(rows[0] + 1 if isinstance(rows, tuple) else rows)
        self.last.set_number(rows[1] if isinstance(rows, tuple) else None)
        self.last.setAccessibleName(ui_text("edit.row_to"))
        self.last.setPlaceholderText(ui_text("edit.row_to"))
        self._color = ColorField()
        self._color.set_value(state["color"]["value"] if state is not None else None)
        self._initial_color = self._color.value()
        form = FormGrid()
        form.add_row(ui_text("edit.rows"), self.mode)
        endpoints = make_input_row((self.first, 1), (self._to, 0), (self.last, 1))
        endpoints.addStretch()
        form.add_row(None, endpoints)
        form.add_row(ui_text("common.color"), self._color)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addStretch()
        self.mode.currentIndexChanged.connect(self._refresh)
        self._refresh()

    def _refresh(self):
        mode = self.mode.currentData()
        self.first.setPlaceholderText(ui_text("edit.first_rows" if mode == "first" else "edit.row_from"))
        self.first.setAccessibleName(self.first.placeholderText())
        self.first.setVisible(mode != "inherit")
        self._to.setVisible(mode == "interval")
        self.last.setVisible(mode == "interval")

    def input_complete(self) -> bool:
        mode, first, last = self.mode.currentData(), self.first.number(), self.last.number()
        return mode == "inherit" or bool(first and (mode == "first" or last and last >= first))

    def changes(self) -> MemberEditChanges:
        """构造成员补丁，保留实际样品号并转换用户输入的行号。"""
        changes: MemberEditChanges = {"sample": self._sample}
        mode, first, last = self.mode.currentData(), self.first.number(), self.last.number()
        rows = (first - 1, last) if mode == "interval" and first and last else first if mode == "first" else None
        if mode != self._mode or mode != "inherit" and rows != self._rows:
            changes["rows"] = rows
        color = self._color.value()
        if color != self._initial_color:
            changes["color"] = color
        return changes
