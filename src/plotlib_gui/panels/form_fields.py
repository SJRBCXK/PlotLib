"""提供可复用的选项、数值和颜色输入部件。

表单用稳定的选项值回填和读取控件。颜色及图案小样为显示服务。
"""

from collections.abc import Iterable, Iterator, Sequence
from contextlib import ExitStack, contextmanager
from math import isfinite

from PySide6.QtCore import QLocale, QObject, QRect, QRegularExpression, QSignalBlocker, QSize, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QWheelEvent,
    QColor,
    QDoubleValidator,
    QIcon,
    QPaintEvent,
    QPainter,
    QPen,
    QRegularExpressionValidator,
    QStandardItemModel,
)
from PySide6.QtWidgets import (
    QColorDialog, QComboBox, QLineEdit, QMenu, QPushButton, QSizePolicy, QStyle, QStyleOptionButton, QWidget,
)

from plotlib.style import NO_MARKER
from plotlib_gui.i18n import ui_text
from plotlib_gui.theme.item_badge import BADGE_LABEL_ROLE, BadgeLabel, BadgeRowDelegate
from plotlib_gui.theme.qt_theme import make_input_row, make_label, plain_tooltip, render_hidpi_icon
from plotlib_gui.view_types import BatchEditDataValues, ColorValue, GroupItem, GroupSchemeItem


# Choice and number fields

@contextmanager
def blocked_signals(*controls: QObject) -> Iterator[None]:
    """在一组控件批量回填期间暂停其信号，并恢复原阻塞状态。"""
    with ExitStack() as stack:
        for control in controls:
            stack.enter_context(QSignalBlocker(control))
        yield


class ChoiceField(QComboBox):
    """按选项载荷而非显示文字存取当前值的下拉框。"""

    def wheelEvent(self, event: QWheelEvent):
        """收起时让外层表单滚动，弹层列表自行接收滚轮。"""
        if self.view().isVisible():
            super().wheelEvent(event)
        else:
            event.ignore()

    def __init__(self, choices: Iterable[tuple[str, object]] = ()):
        super().__init__()
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(8)
        for label, value in choices:
            self.addItem(label, value)

    def set_value(self, value):
        """按选项载荷选择已有行，找不到时清除当前项。"""
        self.setCurrentIndex(self.findData(value))

    def has_enabled_selection(self) -> bool:
        """检查当前项有效且可供用户选择。"""
        model = self.model()
        index = model.index(self.currentIndex(), self.modelColumn(), self.rootModelIndex())
        return index.isValid() and bool(model.flags(index) & Qt.ItemFlag.ItemIsEnabled)

    def set_choices(self, choices: Iterable[tuple[str, object]], value, missing_label: str | None = None):
        """静默回填选项，可用一条禁用提示保留缺失值。"""
        with QSignalBlocker(self):
            self.clear()
            for label, option in choices:
                self.addItem(label, option)
            index = self.findData(value)
            if index < 0 and missing_label is not None:
                index = self.count()
                self.addItem(missing_label, value)
                model = self.model()
                if isinstance(model, QStandardItemModel):
                    model.item(index).setEnabled(False)
            self.setCurrentIndex(index)


class ComputeXField(ChoiceField):
    """计算的 X 来源，行序号在原通道之前，独立于任何通道编号。"""

    def __init__(self, *, prefer_channel_zero: bool = False):
        super().__init__()
        self._prefer_channel_zero = prefer_channel_zero
        self.setObjectName("computeXChannel")
        self._badges = BadgeRowDelegate(self)
        self.setItemDelegate(self._badges)
        self.currentIndexChanged.connect(self._sync_tooltip)

    def set_channels(self, channels: dict[int, BadgeLabel]):
        """首次按窗口策略选 X，刷新保留已有选择，缺失的原通道退回序号。"""
        current = self.currentData()
        if current is None and self._prefer_channel_zero:
            current = 0
        self.set_choices([(ui_text("compute.x_index"), "index"),
                          *[(label.text, channel) for channel, label in channels.items()]],
                         current if isinstance(current, int) and current in channels else "index")
        self._badges.fit_badges(channels.values())
        self.setItemData(0, BadgeLabel("", self.itemText(0), reserve_badge_space=True), BADGE_LABEL_ROLE)
        self.setItemData(0, plain_tooltip(ui_text("compute.x_index_hint")), Qt.ItemDataRole.ToolTipRole)
        for row, label in enumerate(channels.values(), start=1):
            self.setItemData(row, label, BADGE_LABEL_ROLE)
            self.setItemData(row, plain_tooltip(label.text), Qt.ItemDataRole.ToolTipRole)
        self._sync_tooltip()

    def _sync_tooltip(self):
        self.setToolTip(self.itemData(self.currentIndex(), Qt.ItemDataRole.ToolTipRole) or "")


class GroupSchemeChoices:
    """为分图方式或柱图维度提供带方案身份的分组选项。"""

    _PREFIX = "group:"

    def __init__(self, dimensions: Sequence[tuple[str, str]]):
        self._dimensions = dimensions
        self.clear()

    def clear(self):
        """切换数据集时清除上一个数据集的选项和分组。"""
        self._schemes: dict[str, list[GroupItem]] = {}

    def set_schemes(self, schemes: Sequence[GroupSchemeItem]):
        """按目录顺序提供可明确选择的分组方案。"""
        self._schemes = {scheme["name"]: scheme["groups"] for scheme in schemes}

    def set_batch(self, data: BatchEditDataValues, scheme: str | None) -> str:
        """用批次快照替换实时目录，返回锁定方案的提示。"""
        self._schemes = {scheme: data["groups"]} if scheme is not None else {}
        return (ui_text("group_scheme.batch_locked", name=scheme) if scheme is not None
                else ui_text("group_scheme.batch_unused"))

    def groups(self, scheme: str | None) -> list[GroupItem]:
        """返回指定方案的组。"""
        return self._schemes.get(scheme, []) if scheme is not None else []

    @classmethod
    def option(cls, dimension: str, scheme: str | None) -> str:
        """生成内部选项值，区分维度值与任意方案名。"""
        return cls._PREFIX + scheme if dimension == "group" and scheme is not None else dimension

    @classmethod
    def selection(cls, field: ChoiceField) -> tuple[str, str | None]:
        """把当前选项拆成绘图维度和可省的方案名。"""
        value = field.currentData() or ""
        if value.startswith(cls._PREFIX):
            return "group", value[len(cls._PREFIX):]
        return value, None

    def refill(self, field: ChoiceField, value: str | None = None):
        """静默更新下拉，已删除的方案以禁用项留在原草稿中。"""
        option: str = (field.currentData() or "") if value is None else value
        choices: list[tuple[str, object]] = []
        for label, dimension in self._dimensions:
            if dimension == "group":
                choices.extend((ui_text("group_scheme.option", name=name), self.option(dimension, name))
                               for name in self._schemes)
            else:
                choices.append((ui_text(label), dimension))
        missing = None
        if option == "group":
            missing = ui_text("group_scheme.choose" if self._schemes else "group_scheme.empty")
        elif option.startswith(self._PREFIX):
            missing = ui_text("group_scheme.unavailable", name=option[len(self._PREFIX):])
        field.set_choices(choices, option, missing)
        field.setToolTip(plain_tooltip(field.currentText()))
        for index in range(field.count()):
            field.setItemData(index, plain_tooltip(field.itemText(index)), Qt.ItemDataRole.ToolTipRole)


class NumberField(QLineEdit):
    """可选的浮点输入，支持科学计数法和点作小数分隔符。"""
    def __init__(self, placeholder: str):
        super().__init__()
        self.setPlaceholderText(placeholder)
        validator = QDoubleValidator(self)
        validator.setNotation(QDoubleValidator.Notation.ScientificNotation)
        locale = QLocale.c()
        locale.setNumberOptions(QLocale.NumberOption.RejectGroupSeparator)
        validator.setLocale(locale)
        self.setValidator(validator)

    def number(self) -> float | None:
        """返回完整数值，空字段或未编辑完整时返回 None。"""
        return float(self.text()) if self.text() and self.hasAcceptableInput() else None

    def set_number(self, value: float | None):
        """填入数值，None 对应空输入。"""
        self.setText("" if value is None else str(value))

    def input_complete(self) -> bool:
        """判断字段为空或已经形成可解析的浮点数。"""
        return not self.text() or self.hasAcceptableInput()


class XRangeField(QWidget):
    """编辑可以留空任一端的 X 范围。"""

    changed = Signal()

    def __init__(self, placeholder: str):
        super().__init__()
        self.start = NumberField(placeholder)
        self.stop = NumberField(placeholder)
        self.start.setAccessibleName(ui_text("compute.slice_start"))
        self.stop.setAccessibleName(ui_text("compute.slice_stop"))
        row = make_input_row((self.start, 1), (make_label("–", "label"), 0), (self.stop, 1))
        row.setContentsMargins(0, 0, 0, 0)
        self.setLayout(row)
        self.start.textChanged.connect(self.changed)
        self.stop.textChanged.connect(self.changed)

    def bounds(self) -> list[float | None] | None:
        """返回两个可空端点。输入未完成、非有限或次序反转时返回 None。"""
        low, high = self.start.number(), self.stop.number()
        if not self.start.input_complete() or not self.stop.input_complete():
            return None
        if any(value is not None and not isfinite(value) for value in (low, high)):
            return None
        if low is not None and high is not None and low > high:
            return None
        return [low, high]


class IntegerField(QLineEdit):
    """可选的非负整数输入。"""
    def __init__(self, placeholder: str):
        super().__init__()
        self.setPlaceholderText(placeholder)
        self.setValidator(QRegularExpressionValidator(QRegularExpression(r"[0-9]+"), self))

    def number(self) -> int | None:
        """返回完整整数，空字段或未编辑完整时返回 None。"""
        return int(self.text()) if self.text() and self.hasAcceptableInput() else None

    def set_number(self, value: int | None):
        """填入整数，None 对应空输入。"""
        self.setText("" if value is None else str(value))

    def input_complete(self) -> bool:
        """判断字段为空或已经形成可解析的整数。"""
        return not self.text() or self.hasAcceptableInput()


# Style samples

STYLE_LABELS = {
    "linestyle": {"solid": "line.solid", "dash": "line.dash", "dot": "line.dot", "dashdot": "line.dash_dot"},
    "marker": {
        NO_MARKER: "marker.none",
        "circle": "marker.circle", "square": "marker.square", "triangle-up": "marker.triangle_up",
        "triangle-down": "marker.triangle_down", "diamond": "marker.diamond", "cross": "marker.plus",
        "x": "marker.cross",
    },
    "hatch": {
        "slash": "hatch.slash", "backslash": "hatch.backslash", "vertical": "hatch.vertical",
        "horizontal": "hatch.horizontal", "dot": "hatch.dot", "cross": "hatch.cross",
        "x": "hatch.diagonal_cross", "none": "hatch.none",
    },
}

_LINE_STYLES = {
    "solid": Qt.PenStyle.SolidLine, "dash": Qt.PenStyle.DashLine,
    "dot": Qt.PenStyle.DotLine, "dashdot": Qt.PenStyle.DashDotLine,
}
_MARKERS = {
    NO_MARKER: "",
    "circle": "●", "square": "■", "triangle-up": "▲", "triangle-down": "▼",
    "diamond": "◆", "cross": "+", "x": "×",
}
_HATCHES = {
    "slash": Qt.BrushStyle.BDiagPattern, "backslash": Qt.BrushStyle.FDiagPattern,
    "vertical": Qt.BrushStyle.VerPattern, "horizontal": Qt.BrushStyle.HorPattern,
    "cross": Qt.BrushStyle.CrossPattern, "x": Qt.BrushStyle.DiagCrossPattern,
    "dot": Qt.BrushStyle.Dense7Pattern, "none": Qt.BrushStyle.NoBrush,
}


def preview_color(value) -> QColor:
    """把颜色文字或 RGB 三元组转换成 Qt 预览颜色。"""
    if isinstance(value, str):
        return QColor(value)
    if isinstance(value, (list, tuple)) and len(value) == 3:
        return QColor(*value)
    return QColor()


def style_icon(field: str, value) -> QIcon:
    """为普通态和选中态生成多倍率样式小样。"""
    style_name = value if isinstance(value, str) else ""

    def draw(painter: QPainter, mode: QIcon.Mode) -> None:
        ink = QColor("#ffffff" if mode == QIcon.Mode.Selected else "#0f172a")
        if field == "color" and (color := preview_color(value)).isValid():
            rect = QRect(3, 3, 14, 14)
            painter.fillRect(rect, ink)
            painter.fillRect(rect.adjusted(1, 1, -1, -1), color)
            return

        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(ink)
        if field == "linestyle":
            pen = QPen(ink, 1.5)
            if isinstance(value, (list, tuple)):
                pen.setDashPattern([float(length) for length in value])
            else:
                pen.setStyle(_LINE_STYLES.get(style_name, Qt.PenStyle.DashLine))
            painter.setPen(pen)
            painter.drawLine(2, 10, 18, 10)
        elif field == "hatch":
            painter.setBrush(QBrush(ink, _HATCHES.get(style_name, Qt.BrushStyle.NoBrush)))
            painter.drawRect(QRect(3, 3, 13, 13))
        else:
            marker = _MARKERS.get(style_name, "…") if field == "marker" else "…"
            painter.drawText(QRect(0, 0, 20, 20), Qt.AlignmentFlag.AlignCenter, marker)

    return render_hidpi_icon(20, 20, draw, modes=(QIcon.Mode.Normal, QIcon.Mode.Selected))


# Color field

class MenuFieldButton(QPushButton):
    """让带菜单的输入按钮与同排下拉框对齐。"""

    def __init__(self):
        super().__init__()
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def paintEvent(self, event: QPaintEvent):
        option = QStyleOptionButton()
        self.initStyleOption(option)
        style = self.style()
        with QPainter(self) as painter:
            style.drawControl(QStyle.ControlElement.CE_PushButtonBevel, option, painter, self)
            # Qt 会忽略菜单按钮标签的左内距。保留外框和箭头，单独定位标签。
            option.features &= ~QStyleOptionButton.ButtonFeature.HasMenu
            option.rect = self.rect().adjusted(8, 3, -28, -5)
            option.text = option.text.replace("&", "&&")
            style.drawControl(QStyle.ControlElement.CE_PushButtonLabel, option, painter, self)


class ColorField(MenuFieldButton):
    """保存可选颜色，并用按钮展示当前样式小样。"""
    changed = Signal(object)

    def __init__(self, *, default_hint: str = ""):
        super().__init__()
        self._value: ColorValue | None = None
        self._default_hint = default_hint
        self.setProperty("role", "colorField")
        self.setIconSize(QSize(20, 20))
        menu = QMenu(self)
        menu.addAction(ui_text("common.default"), lambda: self._change(None))
        menu.addAction(ui_text("common.color_picker"), self._choose)
        self.setMenu(menu)
        self.set_value(None)

    def value(self) -> ColorValue | None:
        """返回当前颜色覆盖，None 表示采用默认。"""
        return self._value

    def set_value(self, value: ColorValue | None):
        """回填颜色并刷新预览按钮。"""
        self._value = value
        has_value = value is not None
        if self.property("hasValue") != has_value:
            self.setProperty("hasValue", has_value)
            self.style().unpolish(self)
            self.style().polish(self)
            self.update()
        if value is None:
            self.setText(ui_text("common.default"))
            self.setIcon(QIcon())
            self.setToolTip(plain_tooltip(self._default_hint))
        else:
            color = preview_color(value)
            self.setText(color.name() if color.isValid() else ui_text("common.custom"))
            self.setIcon(style_icon("color", value))
            self.setToolTip(plain_tooltip(str(value)))

    def _choose(self):
        color = QColorDialog.getColor(preview_color(self._value), self, ui_text("common.choose_color"))
        if color.isValid():
            self._change(color.name())

    def _change(self, value: ColorValue | None):
        self.set_value(value)
        self.changed.emit(value)


class LineMarkerFields:
    """共用折线标记的大小、颜色和启用状态。禁用时保留各控件的值。"""

    def __init__(self, marker: ChoiceField, *, size_placeholder: str):
        self.marker = marker
        self.size = NumberField(size_placeholder)
        self.color = ColorField(default_hint=ui_text("appearance.marker_color_hint"))
        self.color.setAccessibleName(ui_text("appearance.marker_color"))
        self._editable = True
        self.marker.currentIndexChanged.connect(self.refresh)
        self.refresh()

    def refresh(self):
        """切换标记后更新子控件。在屏蔽信号回填后也显式调用。"""
        enabled = self._editable and self.marker.currentData() != NO_MARKER
        self.size.setEnabled(enabled)
        self.color.setEnabled(enabled)

    def set_editable(self, editable: bool):
        """在恢复整组样式时同步锁定标记大小和颜色。"""
        self._editable = editable
        self.refresh()
