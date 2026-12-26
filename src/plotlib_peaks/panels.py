"""设置面板、峰表、全部样品表和输出对话框。只显示窗口给的内容，用信号报告操作。"""

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from functools import partial

from PySide6.QtCore import QModelIndex, QPersistentModelIndex, QPoint, QSignalBlocker, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QSlider,
                               QStyledItemDelegate, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from plotlib.operators.peak_fitting import peak_shapes
from plotlib_gui.panels.form_fields import ChoiceField, IntegerField, NumberField, XRangeField, blocked_signals
from plotlib_gui.panels.plot_style_dialog import scroll_plot_options
from plotlib_gui.theme.qt_theme import (ElidedLabel, FormGrid, make_action_button, make_dialog_footer, make_input_row,
                                        make_label, make_panel, plain_tooltip)

from .analysis import FIT_BASELINES, MEASURE_BASELINES, SHAPES, WEIGHTS, Settings
from .texts import text

_VALUE = Qt.ItemDataRole.UserRole.value                 # 单元格的原始数值，编辑时填进输入框
_KEY = _VALUE + 1                                       # 单元格对应的量
_SLIDER = 200
_LABELS = 80                                            # 各小节的标签列一样宽


def number_text(value: float, digits: int = 5) -> str:
    """表格里的数值；缺测写成短横线。"""
    if not math.isfinite(value):
        return '—'
    words = format(value, f'.{digits}g')
    return f'{value:.0f}' if 'e+' in words and abs(value) < 1e7 else words


def error_text(value: float, error: float) -> str:
    """``数值 ± 误差``：误差留两位有效数字，数值写到同一位；太大太小的数共用一个指数。"""
    if not (math.isfinite(value) and math.isfinite(error)) or error <= 0:
        return number_text(value)
    size = max(abs(value), error)
    power = 0 if 1e-3 <= size < 1e7 else math.floor(math.log10(size))
    value, error = value / 10.0 ** power, error / 10.0 ** power
    digits = min(max(1 - math.floor(math.log10(error)), 0), 8)
    words = f'{value:.{digits}f} ± {error:.{digits}f}'
    return f'({words})e{power}' if power else words


def _divider() -> QWidget:
    line = make_panel('curveHeaderDivider')
    line.setFixedHeight(1)
    return line


# ══════════════════════════════════════════════
# 一、设置
# ══════════════════════════════════════════════
class SettingsPanel(QWidget):
    """
    管理所有样品共用的通道、分析范围、基线、寻峰与拟合设置。折叠寻峰区只改变显示。

    `changed` 发出 ``(字段名, 新值)``，字段名同 `~plotlib_peaks.analysis.Settings`；滑块拖动过程中连续发出，松手时发
    `settled`。
    """

    changed = Signal(str, object)
    settled = Signal()
    view_range_requested = Signal()
    anchor_mode_changed = Signal(bool)
    anchors_reset_requested = Signal()
    background_edited = Signal(str, float)
    background_fixed = Signal(str, bool)

    def __init__(self):
        super().__init__()
        self._settings: Settings | None = None
        self._rules = [_divider() for _ in range(3)]
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)
        self._find_section = self._finding()
        self._find_toggle = make_action_button('', compact=True)
        self._find_toggle.setCheckable(True)
        self._find_toggle.toggled.connect(self._expand_finding)
        self._find_toggle.setChecked(True)
        for index, section in enumerate((self._data(), self._baseline(), self._fitting(), self._find_toggle)):
            if index:
                layout.addWidget(self._rules[index - 1])
            layout.addWidget(section)
        layout.addWidget(self._find_section)
        layout.addStretch(1)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self._body = body
        scroll = scroll_plot_options(body)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(scroll)

    def needed_width(self) -> int:
        """不截断内容所需的宽度，含竖向滚动条。"""
        return max(330, self._body.minimumSizeHint().width() + 12)

    @staticmethod
    def _section(title: str) -> tuple[QWidget, FormGrid]:
        section = QWidget()
        layout = QVBoxLayout(section)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        if title != 'settings.finding':
            layout.addWidget(make_label(text(title), 'formHeading'))
        form = FormGrid()
        form.setColumnMinimumWidth(0, _LABELS)
        layout.addLayout(form)
        return section, form

    def _choice(self, name: str, choices: Sequence[tuple[str, object]]) -> ChoiceField:
        field_ = ChoiceField(choices)
        field_.currentIndexChanged.connect(lambda _: self._emit(name, field_.currentData()))
        return field_

    def _emit(self, name: str, value: object) -> None:
        if self._settings is not None and getattr(self._settings, name) != value:
            self.changed.emit(name, value)

    def _data(self) -> QWidget:
        section, form = self._section('settings.data')
        self._x, self._y = self._choice('x', ()), self._choice('y', ())
        for source in (self._x, self._y):
            source.setMinimumContentsLength(4)
        self._log_x, self._log_y = (self._choice(name, [(text('settings.scale_linear', axis=axis), False),
                                                        (text('settings.scale_log', axis=axis), True)])
                                    for name, axis in (('log_x', 'X'), ('log_y', 'Y')))
        for scale, name in ((self._log_x, 'settings.scale_x'), (self._log_y, 'settings.scale_y')):
            scale.setMinimumContentsLength(4)
            scale.setAccessibleName(text(name))
        form.add_row('X', self._x)
        form.add_row('Y', self._y)
        form.add_row(text('settings.scale'), make_input_row((self._log_x, 1), (self._log_y, 1)))
        self._span = XRangeField(text('settings.span_all'))
        for end in (self._span.start, self._span.stop):
            end.editingFinished.connect(self._span_edited)
        self._span.setToolTip(plain_tooltip(text('settings.span_hint')))
        form.add_row(text('settings.span'), self._span)
        use, clear = (make_action_button(text(key), compact=True) for key in ('settings.span_view', 'settings.span_clear'))
        use.setToolTip(plain_tooltip(text('settings.span_view_hint')))
        use.clicked.connect(self.view_range_requested)
        clear.clicked.connect(lambda: self._emit('span', (None, None)))
        self._use_view, self._clear_span = use, clear
        form.add_row(None, make_input_row((use, 0), (clear, 0), (QWidget(), 1)))
        return section

    def _span_edited(self) -> None:
        bounds = self._span.bounds()
        if bounds is not None:
            self._emit('span', tuple(bounds))

    def _baseline(self) -> QWidget:
        section, form = self._section('settings.baseline')
        self._baselines = {
            'measure': self._choice('measure_baseline', [(text(f'baseline.{name}'), name) for name in MEASURE_BASELINES]),
            'fit': self._choice('fit_baseline', [(text(f'baseline.{name}'), name) for name in FIT_BASELINES])}
        holder = QWidget()
        both = make_input_row(*((field_, 1) for field_ in self._baselines.values()), spacing=0)
        both.setContentsMargins(0, 0, 0, 0)
        holder.setLayout(both)
        form.add_row(text('settings.method'), holder)
        self._baseline_hint = make_label('', 'empty')
        self._baseline_hint.setWordWrap(True)
        form.add_span(self._baseline_hint)
        self._broadest = NumberField('20')
        self._broadest.editingFinished.connect(self._broadest_edited)
        self._broadest_label = make_label(text('settings.broadest'), 'label')
        self._broadest_label.setToolTip(plain_tooltip(text('settings.broadest_hint')))
        form.add_row(self._broadest_label, self._broadest)
        self.anchor_button = make_action_button(text('settings.edit_anchors'), compact=True)
        self.anchor_button.setCheckable(True)
        self.anchor_button.setStyleSheet(
            'QPushButton:checked:enabled { background: #1e40af; color: white; border-color: #1e40af; }'
            'QPushButton:checked:hover:enabled { background: white; color: #1e40af; }'
        )
        self.anchor_button.toggled.connect(self.anchor_mode_changed)
        self._reset_anchors = make_action_button(text('settings.reset_anchors'), compact=True)
        self._reset_anchors.clicked.connect(self.anchors_reset_requested)
        self._anchor_row = QWidget()
        row = QHBoxLayout(self._anchor_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        row.addWidget(self.anchor_button)
        row.addWidget(self._reset_anchors)
        row.addStretch(1)
        form.add_row(None, self._anchor_row)
        self._background: dict[str, tuple[QLabel, NumberField, QCheckBox, QWidget]] = {}
        for name in ('scale', 'exponent', 'offset', 'slope'):
            value, fixed = NumberField(''), QCheckBox(text('settings.fixed'))
            value.editingFinished.connect(partial(self._background_edited, name))
            fixed.toggled.connect(partial(self.background_fixed.emit, name))
            holder = QWidget()
            inner = make_input_row((value, 1), (fixed, 0))
            inner.setContentsMargins(0, 0, 0, 0)
            holder.setLayout(inner)
            label = make_label(text(f'background.{name}'), 'label')
            form.add_row(label, holder)
            self._background[name] = label, value, fixed, holder
        return section

    def _broadest_edited(self) -> None:
        value = self._broadest.number()
        if value is not None and 1 <= value <= 100:
            self._emit('broadest', value)
        elif self._settings is not None:
            self._broadest.set_number(self._settings.broadest)

    def _background_edited(self, name: str) -> None:
        value = self._background[name][1]
        number = value.number()
        if number is not None and value.isModified():
            value.setModified(False)
            self.background_edited.emit(name, number)

    def _expand_finding(self, expanded: bool) -> None:
        self._find_section.setVisible(expanded)
        self._find_toggle.setText(('−  ' if expanded else '+  ') + text('settings.finding'))

    def _finding(self) -> QWidget:
        section, form = self._section('settings.finding')
        self._direction = self._choice('direction', [(text(f'direction.{name}'), name) for name in ('up', 'down', 'both')])
        form.add_row(text('settings.direction'), self._direction)
        self._height = NumberField('1')
        self._height.setFixedWidth(64)
        self._height.editingFinished.connect(self._height_edited)
        self._slider = QSlider(Qt.Orientation.Horizontal)
        self._slider.setRange(0, _SLIDER)
        self._slider.setAccessibleName(text('settings.height'))
        self._slider.valueChanged.connect(self._slid)
        self._slider.sliderReleased.connect(self.settled)
        label = make_label(text('settings.height'), 'label')
        label.setToolTip(plain_tooltip(text('settings.height_hint')))
        form.add_row(label, make_input_row((self._slider, 1), (self._height, 0)))
        self._count = IntegerField(text('settings.count_all'))
        self._count.editingFinished.connect(self._count_edited)
        form.add_row(text('settings.count'), self._count)
        self._shoulders = QCheckBox(text('settings.shoulders'))
        self._shoulders.setToolTip(plain_tooltip(text('settings.shoulders_hint')))
        self._shoulders.toggled.connect(lambda checked: self._emit('shoulders', checked))
        form.add_span(self._shoulders)
        return section

    def _slid(self, place: int) -> None:
        value = float(f'{(place / _SLIDER) ** 2 * 50:.2g}')         # 小的一头要调得细
        with blocked_signals(self._height):
            self._height.set_number(value)
        self._emit('height', value)
        if not self._slider.isSliderDown():
            self.settled.emit()

    def _height_edited(self) -> None:
        value = self._height.number()
        if value is not None and 0 <= value < 100:
            self._emit('height', value)
            self.settled.emit()                 # 键入一次算一步，不和下一次并在一起
        elif self._settings is not None:
            self._height.set_number(self._settings.height)

    def _count_edited(self) -> None:
        value = self._count.number()
        if value == 0:
            self._count.clear()
        self._emit('count', value or None)

    def _fitting(self) -> QWidget:
        self._fit_section, form = self._section('settings.fitting')
        self._shape = self._choice('shape', ())
        label = make_label(text('settings.shape'), 'label')
        label.setToolTip(plain_tooltip(text('settings.shape_hint')))
        form.add_row(label, self._shape)
        self._weights = self._choice('weights', [(text(f'weights.{name}'), name) for name in WEIGHTS])
        form.add_row(text('settings.weights'), self._weights)
        self._weights_hint = make_label('', 'empty')
        self._weights_hint.setWordWrap(True)
        form.add_span(self._weights_hint)
        return self._fit_section

    def set_settings(self, settings: Settings, channels: dict[int, str]) -> None:
        """回填全部设置，不发信号。"""
        fitting = settings.mode == 'fit'
        if self._settings is None or self._settings.mode != settings.mode:
            self._find_toggle.setChecked(not fitting)
        self._settings = settings
        items = [(f'c{channel} · {title}', channel) for channel, title in channels.items()]
        with blocked_signals(self._x, self._y, self._log_x, self._log_y, self._span, self._direction, self._height, self._slider,
                             self._count, self._shoulders, self._shape, self._weights, self._broadest, self.anchor_button,
                             *self._baselines.values()):
            self._x.set_choices([(text('settings.index'), 'index'), *items], settings.x)
            self._y.set_choices(items, settings.y)
            for field_ in (self._x, self._y):
                field_.setToolTip(plain_tooltip(field_.currentText()))
            self._log_x.set_value(settings.log_x)
            self._log_y.set_value(settings.log_y)
            for end, value in zip((self._span.start, self._span.stop), settings.span):
                end.setText('' if value is None else number_text(value, 6))
                end.setCursorPosition(0)
            for mode, field_ in self._baselines.items():
                field_.setVisible(mode == settings.mode)
                field_.set_value(settings.fit_baseline if mode == 'fit' else settings.measure_baseline)
            self._broadest.set_number(settings.broadest)
            self._direction.set_value(settings.direction)
            self._height.set_number(settings.height)
            if not self._slider.isSliderDown():
                self._slider.setValue(round(math.sqrt(min(settings.height, 50) / 50) * _SLIDER))
            self._count.set_number(settings.count)
            self._shoulders.setChecked(settings.shoulders)
            shapes = peak_shapes()
            self._shape.set_choices([(text(f'shape.{name}'), name) for name in SHAPES
                                     if settings.log_x or not shapes[name].log_x], settings.shape)
            self._weights.set_value(settings.weights)
            if settings.baseline != 'anchors':
                self.anchor_button.setChecked(False)
        self._baseline_hint.setText(text(f'baseline.{settings.baseline}_hint'))
        self._weights_hint.setText(text(f'weights.{settings.weights}_hint'))
        automatic = settings.baseline in ('arpls', 'snip')
        self._broadest.setVisible(automatic)
        self._broadest_label.setVisible(automatic)
        self._anchor_row.setVisible(settings.baseline == 'anchors')
        self._shoulders.setEnabled(settings.direction != 'both')
        self._fit_section.setVisible(fitting)
        self._rules[1].setVisible(fitting)
        self._clear_span.setEnabled(settings.span != (None, None))

    def set_background(self, values: dict[str, float], fixed: frozenset[str], errors: dict[str, float]) -> None:
        """回填一起拟合的背景参数，空字典时全部收起。"""
        for name, (label, value, check, holder) in self._background.items():
            shown = name in values
            label.setVisible(shown)
            holder.setVisible(shown)
            if not shown:
                continue
            with blocked_signals(value, check):
                value.setText(number_text(values[name]))
                value.setModified(False)
                value.setCursorPosition(0)
                check.setChecked(name in fixed)
            error = errors.get(name, math.nan)
            value.setToolTip(f'± {number_text(error, 2)}' if math.isfinite(error) else '')

    def set_view_available(self, available: bool) -> None:
        """图上放大过，才能把视野当作分析范围。"""
        self._use_view.setEnabled(available)


# ══════════════════════════════════════════════
# 二、表格
# ══════════════════════════════════════════════
@dataclass(frozen=True)
class Cell:
    """
    峰表单元格的数值、显示格式和编辑权限。

    *value* 是原始数值；*error* 是标准误差；*key* 给出时可以编辑；*fixed* 是拟合时固定；*note* 是提示，*wrong* 时用醒目颜色。
    """

    value: float | None = None
    label: str | None = None
    error: float = math.nan
    key: str | None = None
    fixed: bool = False
    note: str = ''
    wrong: bool = False

    def shown(self) -> str:
        if self.label is not None:
            return self.label
        if self.value is None:
            return ''
        words = number_text(self.value)
        if self.fixed:
            return f'{words} {text("table.fixed_mark")}'
        return error_text(self.value, self.error)


class _ValueDelegate(QStyledItemDelegate):
    """编辑时只放原始数值，确认后交给表格发信号，不直接改单元格。"""

    def __init__(self, table: PeakTable):
        super().__init__(table)
        self._table = table

    def createEditor(self, parent, option, index):
        return QLineEdit(parent)

    def setEditorData(self, editor: QWidget, index: QModelIndex | QPersistentModelIndex) -> None:
        assert isinstance(editor, QLineEdit)
        value = index.data(_VALUE)
        editor.setText('' if value is None else format(value, '.8g'))
        editor.selectAll()

    def setModelData(self, editor: QWidget, model, index: QModelIndex | QPersistentModelIndex) -> None:
        assert isinstance(editor, QLineEdit)
        if editor.isModified():
            number = model.index(index.row(), 0).data(_VALUE)
            self._table.value_edited.emit(number, index.data(_KEY), editor.text())


class _Table(QTableWidget):
    """两张表共用的外观：整行选中，表头可拖宽。"""

    def __init__(self):
        super().__init__(0, 0)
        self.setObjectName('dataPreviewTable')
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(28)
        self.horizontalHeader().setHighlightSections(False)
        self.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.setWordWrap(False)
        self._titles: tuple[str, ...] = ()

    def _set_columns(self, titles: Sequence[str], widths: Sequence[int]) -> None:
        """换表头；列没变时保留用户拖过的宽度。"""
        if tuple(titles) == self._titles:
            return
        self._titles = tuple(titles)
        self.setColumnCount(len(titles))
        self.setHorizontalHeaderLabels(list(titles))
        for column, (title, width) in enumerate(zip(titles, widths)):
            header = self.horizontalHeaderItem(column)
            if header is not None:
                header.setToolTip(plain_tooltip(title))
            self.setColumnWidth(column, max(width, self.fontMetrics().horizontalAdvance(title) + 28))
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.horizontalHeader().setStretchLastSection(True)

    def _put(self, row: int, column: int, cell: Cell) -> None:
        item = QTableWidgetItem(cell.shown())
        flags = Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled
        item.setFlags(flags | Qt.ItemFlag.ItemIsEditable if cell.key is not None else flags)
        item.setData(_VALUE, cell.value)
        item.setData(_KEY, cell.key)
        item.setToolTip(plain_tooltip(cell.note or cell.shown()))
        if cell.key is not None:
            item.setForeground(QColor('#1e40af'))
            if cell.fixed:
                item.setBackground(QColor('#e9eff6'))
        if cell.wrong:
            item.setForeground(QColor('#9f2d20'))
        self.setItem(row, column, item)

    def _widen(self) -> None:
        """内容放不下的列加宽；只加宽不收窄，不打乱用户拖过的宽度。"""
        metrics = self.fontMetrics()
        for column in range(self.columnCount()):
            items = (self.item(row, column) for row in range(self.rowCount()))
            need = max((metrics.horizontalAdvance(item.text()) for item in items if item is not None), default=0) + 28
            if self.columnWidth(column) < min(need, 320):
                self.setColumnWidth(column, min(need, 320))


class PeakTable(_Table):
    """当前样品的峰，每行一个；第一列是峰号。"""

    value_edited = Signal(int, str, str)        # 峰号、量、输入的文字
    peaks_selected = Signal(list)
    menu_requested = Signal(int, object, QPoint)            # 峰号、量或 None、屏幕位置
    delete_requested = Signal()

    def __init__(self):
        super().__init__()
        self.setAccessibleName(text('table.peaks'))
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed)
        self.setItemDelegate(_ValueDelegate(self))
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        self.itemSelectionChanged.connect(lambda: self.peaks_selected.emit(self.selected()))

    def set_rows(self, titles: Sequence[str], rows: Sequence[Sequence[Cell]], selected: Sequence[int]) -> None:
        """换内容并恢复选中的峰，不发选中信号。"""
        with QSignalBlocker(self):
            self._set_columns(titles, [52, 118, *[132] * (len(titles) - 2)])
            self.setRowCount(len(rows))
            for row, cells in enumerate(rows):
                for column, cell in enumerate(cells):
                    self._put(row, column, cell)
            self._widen()
        self.set_selected(selected)

    def selected(self) -> list[int]:
        """选中的峰号。"""
        return [int(index.data(_VALUE)) for index in self.selectionModel().selectedRows()]

    def set_selected(self, numbers: Sequence[int]) -> None:
        """按峰号选中行，不发信号。"""
        if sorted(self.selected()) == sorted(numbers):
            return
        with QSignalBlocker(self), QSignalBlocker(self.selectionModel()):
            mode = self.selectionMode()
            self.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
            self.clearSelection()
            for row in range(self.rowCount()):
                item = self.item(row, 0)
                if item is not None and item.data(_VALUE) in numbers:
                    self.selectRow(row)
                    self.scrollToItem(item)
            self.setSelectionMode(mode)
        self.viewport().update()

    def _menu(self, spot: QPoint) -> None:
        item = self.itemAt(spot)
        if item is None:
            return
        number = item.data(_VALUE) if item.column() == 0 else self.model().index(item.row(), 0).data(_VALUE)
        if number not in self.selected():
            self.selectRow(item.row())
        self.menu_requested.emit(int(number), item.data(_KEY), self.viewport().mapToGlobal(spot))

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and self.state() != QAbstractItemView.State.EditingState:
            self.delete_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)


@dataclass(frozen=True)
class OverviewRow:
    """全部样品表的一行；*values* 按峰号，*issue* 是这个样品不能分析或拟合失败的原因。"""

    sample: int
    name: str
    count: int | None = None
    quality: str = ''
    poor: bool = False
    values: dict[int, float] = field(default_factory=dict)
    issue: str = ''


class Overview(QWidget):
    """每行一个样品，各列是同一个量在各号峰的值，用来横向比较。"""

    sample_chosen = Signal(int)
    quantity_changed = Signal()

    def __init__(self):
        super().__init__()
        self.quantity = ChoiceField()
        self.quantity.currentIndexChanged.connect(self.quantity_changed)
        self._summary = make_label('', 'status')
        label = make_label(text('overview.quantity'), 'label')
        label.setBuddy(self.quantity)
        self.quantity.setMinimumWidth(180)
        bar = QHBoxLayout()
        bar.setSpacing(8)
        for widget, stretch in ((label, 0), (self.quantity, 0), (self._summary, 1)):
            bar.addWidget(widget, stretch)
        self.table = _Table()
        self.table.setAccessibleName(text('table.overview'))
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.itemSelectionChanged.connect(self._chosen)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)
        layout.addLayout(bar)
        layout.addWidget(self.table, 1)

    def set_quantities(self, names: Sequence[tuple[str, str]]) -> None:
        """换可以比较的量，仍有的保留选中，否则选第一个。"""
        current = self.quantity.currentData()
        known = [name for _, name in names]
        self.quantity.set_choices(names, current if current in known else known[0] if known else None)

    def set_rows(self, rows: Sequence[OverviewRow], current: int | None, *, fitting: bool) -> None:
        """换内容；*fitting* 时多一列拟合质量。"""
        numbers = sorted({number for row in rows for number in row.values})
        titles = [text('table.sample_number'), text('table.sample'), text('table.peak_count'),
                  *([text('table.quality')] if fitting else []), *(f'P{number}' for number in numbers)]
        table = self.table
        with QSignalBlocker(table):
            table._set_columns(titles, [52, 220, 56, *([90] if fitting else []), *[110] * len(numbers)])
            table.setRowCount(len(rows))
            for line, row in enumerate(rows):
                bad = bool(row.issue)
                cells = [Cell(row.sample, str(row.sample)), Cell(label=row.name, note=row.issue or row.name, wrong=bad),
                         Cell(label='—' if row.count is None else str(row.count), note=row.issue)]
                if fitting:
                    cells.append(Cell(label=row.quality or '—', wrong=row.poor, note=row.issue))
                cells += [Cell(row.values.get(number, math.nan)) for number in numbers]
                for column, cell in enumerate(cells):
                    table._put(line, column, cell)
            table._widen()
        self.set_current(current)

    def set_summary(self, words: str) -> None:
        """表格上方右侧的一句统计。"""
        self._summary.setText(words)

    def set_current(self, sample: int | None) -> None:
        """标出当前样品，不发信号。"""
        with QSignalBlocker(self.table), QSignalBlocker(self.table.selectionModel()):
            self.table.clearSelection()
            for row in range(self.table.rowCount()):
                item = self.table.item(row, 0)
                if item is not None and item.data(_VALUE) == sample:
                    self.table.selectRow(row)
                    self.table.scrollToItem(item)
        self.table.viewport().update()

    def _chosen(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        if rows:
            self.sample_chosen.emit(int(rows[0].data(_VALUE)))


# ══════════════════════════════════════════════
# 三、输出
# ══════════════════════════════════════════════
RESULTS = ('peaks', 'summary', 'curves')


class OutputDialog(QDialog):
    """选要输出哪几种结果，交给主程序或存成文件。"""

    send_requested = Signal(list, bool)         # 结果种类、是否带误差
    save_requested = Signal(list, bool, str)    # 另有格式 'csv' 或 'xlsx'

    def __init__(self, parent: QWidget, name: str, *, fitting: bool, hosted: bool, notes: Sequence[str]):
        super().__init__(parent)
        self.setProperty('role', 'formDialog')
        self.setWindowTitle(text('output.title'))
        self.setMinimumWidth(460)
        source = ElidedLabel()
        source.setObjectName('dataPreviewName')
        source.set_full_text(name)
        self._kinds: dict[str, QCheckBox] = {}
        body = QVBoxLayout()
        body.setSpacing(4)
        for kind in RESULTS:
            check = QCheckBox(text(f'output.{kind}'))
            check.setChecked(kind == 'peaks')
            check.toggled.connect(self._refresh)
            hint = make_label(text(f'output.{kind}_hint'), 'empty')
            hint.setWordWrap(True)
            hint.setContentsMargins(22, 0, 0, 6)
            body.addWidget(check)
            body.addWidget(hint)
            self._kinds[kind] = check
        self._errors = QCheckBox(text('output.errors'))
        self._errors.setChecked(True)
        self._errors.setVisible(fitting)
        self._format = ChoiceField((('CSV', 'csv'), ('XLSX', 'xlsx')))
        form = FormGrid()
        form.add_row(text('output.format'), self._format, stretch_field=False)
        warning = make_label('\n'.join(notes), 'status')
        warning.setProperty('level', 'error')
        warning.setWordWrap(True)
        warning.setVisible(bool(notes))

        footer, actions = make_dialog_footer()
        cancel = make_action_button(text('output.cancel'))
        cancel.clicked.connect(self.reject)
        self._save = make_action_button(text('output.save'), primary=not hosted)
        self._save.clicked.connect(lambda: self.save_requested.emit(self.kinds(), self.with_errors(), self._format.currentData()))
        self._send = make_action_button(text('output.send'), primary=True)
        self._send.clicked.connect(lambda: self.send_requested.emit(self.kinds(), self.with_errors()))
        self._send.setVisible(hosted)
        actions.addStretch(1)
        for button in (cancel, self._save, self._send):
            actions.addWidget(button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)
        layout.addWidget(make_label(text('output.title'), 'heading'))
        layout.addWidget(source)
        layout.addLayout(body)
        layout.addWidget(self._errors)
        layout.addWidget(_divider())
        layout.addLayout(form)
        layout.addWidget(warning)
        layout.addWidget(footer)

    def kinds(self) -> list[str]:
        """勾选的结果种类。"""
        return [kind for kind, check in self._kinds.items() if check.isChecked()]

    def with_errors(self) -> bool:
        """是否附上标准误差。"""
        return self._errors.isChecked()

    def _refresh(self) -> None:
        for button in (self._save, self._send):
            button.setEnabled(bool(self.kinds()))

