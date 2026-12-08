"""提供曲线编辑与编组工作台共用的自定义虚线输入。"""

from math import isfinite

from PySide6.QtCore import QSignalBlocker, QTimer, Signal
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import QGridLayout, QPushButton, QScrollArea, QVBoxLayout, QWidget

from plotlib.style import LINESTYLES
from plotlib_gui.i18n import ui_text
from plotlib_gui.panels.form_fields import STYLE_LABELS, ChoiceField, NumberField, style_icon
from plotlib_gui.theme.qt_theme import make_input_row, make_label
from plotlib_gui.view_types import LineStyleValue


_DEFAULT_DASH = ("5", "5")


class DashPatternField(QWidget):
    """编辑以线宽为单位的有序虚线段，切换预设时保留自定义草稿。"""

    changed = Signal()

    def __init__(self, value: LineStyleValue | None = None):
        super().__init__()
        self.mode = ChoiceField([(ui_text("common.default"), None)])
        for preset in LINESTYLES:
            self.mode.addItem(style_icon("linestyle", preset), ui_text(STYLE_LABELS["linestyle"][preset]), preset)
        self.mode.addItem(ui_text("line.dash_custom"), "custom")
        self._pairs: list[tuple[NumberField, NumberField]] = []
        self._reveal_actions = False
        self._grid = QGridLayout()
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(8)
        for column, key in enumerate(("line.dash_length", "line.dash_gap")):
            self._grid.setColumnStretch(column, 1)
            self._grid.addWidget(make_label(ui_text(key), "label"), 0, column)
        self._add = self._pair_button("+", "line.dash_add")
        self._remove = self._pair_button("−", "line.dash_remove")
        self._add.clicked.connect(self._add_pair)
        self._remove.clicked.connect(self._remove_pair)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addLayout(self._grid)
        actions = make_input_row((self._add, 0), (self._remove, 0), (make_label(ui_text("line.dash_unit"), "empty"), 0))
        actions.addStretch()
        layout.addLayout(actions)

        self.mode.currentIndexChanged.connect(self._mode_changed)
        self.mode.activated.connect(self._reveal)
        self.set_value(value)

    def set_value(self, value: LineStyleValue | None, *, draft: tuple[str, ...] | None = None):
        """静默回填线型和可选的未完成草稿。"""
        self._reveal_actions = False
        for pair in self._pairs:
            self._drop_fields(pair)
        self._pairs.clear()
        mode = "custom" if isinstance(value, (list, tuple)) else value
        segments = draft or (tuple(map(str, value)) if isinstance(value, (list, tuple)) else _DEFAULT_DASH)
        for length, gap in zip(segments[::2], segments[1::2], strict=True):
            self._append_pair(length, gap)
        with QSignalBlocker(self.mode):
            self.mode.set_value(mode)
        self.setVisible(mode == "custom")

    def draft(self) -> tuple[str, ...]:
        """保留输入原文，切换分组后可继续编辑未完成的数值。"""
        return tuple(field.text() for pair in self._pairs for field in pair)

    def _add_pair(self):
        self._reveal_actions = True
        self._append_pair(*_DEFAULT_DASH)
        self.changed.emit()

    def resizeEvent(self, event: QResizeEvent):
        super().resizeEvent(event)
        # 扩展完成后再滚动，使用按钮在新布局中的位置。
        if self._reveal_actions and event.size().height() > event.oldSize().height():
            self._reveal_actions = False
            self._reveal_widget(self._add)

    def _pair_button(self, text: str, label_key: str) -> QPushButton:
        button = QPushButton(text)
        button.setProperty("variant", "neutral")
        button.setProperty("density", "compact")
        button.setAutoDefault(False)
        button.setMinimumSize(28, 28)
        button.setAccessibleName(ui_text(label_key))
        button.setToolTip(ui_text(label_key))
        return button

    def _append_pair(self, length: str, gap: str):
        row = len(self._pairs) + 1
        dash, space = NumberField(""), NumberField("")
        for column, (field, number, label) in enumerate((
            (dash, length, "line.dash_length"), (space, gap, "line.dash_gap"),
        )):
            field.setAccessibleName(ui_text("line.dash_field", label=ui_text(label), number=row))
            field.setText(number)
            field.textChanged.connect(lambda _: self.changed.emit())
            self._grid.addWidget(field, row, column)
        self._pairs.append((dash, space))
        self._remove.setEnabled(row > 1)

    def _remove_pair(self):
        if len(self._pairs) == 1:
            return
        self._drop_fields(self._pairs.pop())
        self._remove.setEnabled(len(self._pairs) > 1)
        self.changed.emit()

    def _drop_fields(self, pair: tuple[NumberField, NumberField]):
        for field in pair:
            self._grid.removeWidget(field)
            field.hide()
            field.deleteLater()

    def _mode_changed(self):
        self.setVisible(self.mode.currentData() == "custom")
        self.changed.emit()

    def _reveal(self):
        if not self.isHidden():
            self._reveal_widget(self._pairs[0][0])

    def _reveal_widget(self, widget: QWidget):
        parent = self.parentWidget()
        while parent is not None and not isinstance(parent, QScrollArea):
            parent = parent.parentWidget()
        if isinstance(parent, QScrollArea):
            QTimer.singleShot(0, self, lambda: parent.ensureWidgetVisible(widget, 0, 8))

    def value(self) -> LineStyleValue | None:
        """输出预设词或按虚线、间隙交替排列的数值元组。"""
        mode = self.mode.currentData()
        if mode != "custom":
            return mode
        lengths = []
        for pair in self._pairs:
            for field in pair:
                value = field.number()
                if value is None or not isfinite(value) or value <= 0:
                    return None
                lengths.append(value)
        return tuple(lengths)

    def input_complete(self) -> bool:
        """自定义虚线要求每一段长度和间隙都是正的有限数值。"""
        return self.mode.currentData() != "custom" or self.value() is not None
