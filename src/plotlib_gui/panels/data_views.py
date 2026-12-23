"""显示数据集的样品列表、通道及数值预览。

表格模型按位置读取接线提供的数据，用户筛选样品和通道时保留其真实编号。
"""

from cmath import isnan
from collections.abc import Hashable, Iterable, Sequence
from numbers import Integral
from typing import Literal

from PySide6.QtCore import (
    QAbstractItemModel,
    QAbstractTableModel,
    QEvent,
    QItemSelection,
    QItemSelectionModel,
    QModelIndex,
    QObject,
    QPersistentModelIndex,
    QPoint,
    QRect,
    QSize,
    QSignalBlocker,
    QTimer,
    Qt,
    Signal,
)
from PySide6.QtGui import (
    QColor, QContextMenuEvent, QFont, QFontMetrics, QKeyEvent, QMouseEvent, QPainter, QPalette, QResizeEvent, QShowEvent,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableView,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from plotlib_gui.i18n import ui_count, ui_text
from plotlib_gui.panels.form_fields import MenuFieldButton
from plotlib_gui.theme.item_badge import BADGE_LABEL_ROLE, BadgeLabel, BadgeRowDelegate, draw_number_badge, number_badge_width
from plotlib_gui.theme.qt_theme import (
    ElidedLabel, FormGrid, make_action_button, make_dialog_footer, make_label, plain_tooltip,
)
from plotlib_gui.view_types import CellReader as CellReader, ChannelItem, PreviewColumnItem, SampleItem


# Numeric data preview

_ROOT_INDEX = QModelIndex()
_SAMPLE_ID_ROLE = Qt.ItemDataRole.UserRole.value
_SAMPLE_NAME_ROLE = _SAMPLE_ID_ROLE + 1
_CHANNEL_LABEL_ROLE = _SAMPLE_ID_ROLE + 2
_RESULT_COLUMN_ROLE = _SAMPLE_ID_ROLE + 3
_CHANNEL_ID_ROLE = _SAMPLE_ID_ROLE + 4
_HEADER_INSET = 8


class _ValueModel(QAbstractTableModel):
    def __init__(self, parent: QWidget, *, show_nan: bool = False, precision: int = 12):
        super().__init__(parent)
        self._show_nan = show_nan
        self._precision = precision
        self._rows = 0
        self._columns: list[PreviewColumnItem] = []
        self._reader: CellReader | None = None

    def replace(self, rows: int, columns: list[PreviewColumnItem], reader: CellReader | None):
        self.beginResetModel()
        self._rows = rows
        self._columns = columns
        self._reader = reader
        self.endResetModel()

    def rowCount(self, parent: QModelIndex | QPersistentModelIndex = _ROOT_INDEX) -> int:
        return 0 if parent.isValid() else self._rows

    def columnCount(self, parent: QModelIndex | QPersistentModelIndex = _ROOT_INDEX) -> int:
        return 0 if parent.isValid() else len(self._columns)

    def data(self, index: QModelIndex | QPersistentModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        if role not in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole) or self._reader is None:
            return None

        column = self._columns[index.column()]
        value = self._reader(index.row(), column["sample"], column["channel"])
        if value is None:
            return "—"
        if isinstance(value, Integral):
            return str(value)
        if isnan(value):  # DataSet also uses NaN to pad shorter columns.
            return "NaN" if self._show_nan else "—"
        if role == Qt.ItemDataRole.ToolTipRole:
            return str(value)
        return f"{value:.{self._precision}g}"

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and 0 <= section < len(self._columns):
            column = self._columns[section]
            result = column.get("is_result") is True
            if role == _RESULT_COLUMN_ROLE:
                return result
            if role == Qt.ItemDataRole.DisplayRole:
                title = column["title"]
                return ui_text("compute.result_column", title=title) if result else title
            if role == _SAMPLE_ID_ROLE:
                return column["sample"]
            if role == _SAMPLE_NAME_ROLE:
                return column.get("sample_name") or ui_text("common.sample_no", sample=column["sample"])
            if role == _CHANNEL_LABEL_ROLE:
                return column.get("channel_label") or column.get("unit") or ""
            if role == _CHANNEL_ID_ROLE:
                return column["channel"]
            if role in (Qt.ItemDataRole.ToolTipRole, Qt.ItemDataRole.AccessibleTextRole):
                sample = ui_text("common.sample_no", sample=column["sample"])
                channel = ui_text("common.channel_no", channel=column["channel"])
                name = column.get("sample_name")
                label = column.get("channel_label") or column.get("unit")
                sample_info = f"{sample} · {name}" if name else sample
                channel_info = f"{channel} · {label}" if label else channel
                if source := column.get("channel_source"):
                    channel_info = f"{channel_info} · {source}"
                if result:
                    channel_info = ui_text("compute.result_column", title=channel_info)
                text = f"{sample_info}\n{channel_info}"
                return plain_tooltip(text) if role == Qt.ItemDataRole.ToolTipRole else text
        if orientation == Qt.Orientation.Vertical and role == Qt.ItemDataRole.DisplayRole and 0 <= section < self._rows:
            return str(section + 1)
        return None


class _PreviewHeader(QHeaderView):
    """双行表头显示样品、通道徽标和说明，以两条横线标记结果列。"""

    def __init__(self, parent: QWidget):
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.setDefaultSectionSize(156)

    def fit_channel_badges(self, columns: Sequence[PreviewColumnItem]):
        """把缩列下限设在能完整显示编号的宽度。"""
        longest = max((f"c{column['channel']}" for column in columns), key=len, default="")
        self.setMinimumSectionSize(number_badge_width([longest]) + 2 * _HEADER_INSET)

    def sizeHint(self) -> QSize:
        hint = super().sizeHint()
        hint.setHeight(sum(self._row_heights()) + 2)
        return hint

    def _row_heights(self) -> tuple[int, int]:
        font = QFont(self.font())
        font.setPixelSize(12)
        top = max(24, QFontMetrics(font).height() + 4)
        font.setPixelSize(13)
        return top, max(26, QFontMetrics(font).height() + 4)

    def paintSection(self, painter: QPainter, rect: QRect, logical_index: int):
        model = self.model()
        if model is None or not rect.isValid():
            return
        orientation = Qt.Orientation.Horizontal
        top, _ = self._row_heights()
        split_y = rect.top() + top
        channel_rect = rect.adjusted(0, top + 1, 0, -1)

        painter.save()
        painter.setClipRect(rect, Qt.ClipOperation.IntersectClip)
        painter.fillRect(rect, QColor("#f1f5f9"))
        painter.setPen(QColor("#e5e7eb"))
        painter.drawLine(rect.left(), split_y, rect.right(), split_y)
        painter.drawLine(rect.right(), rect.top(), rect.right(), rect.bottom())
        painter.setPen(QColor("#cbd5e1"))
        painter.drawLine(rect.left(), rect.bottom(), rect.right(), rect.bottom())

        if model.headerData(logical_index, orientation, _RESULT_COLUMN_ROLE):
            blue = QColor("#1e40af")
            inset = 4
            for y in (rect.top(), rect.bottom() - 1):
                painter.fillRect(QRect(rect.left() + inset, y, rect.width() - 2 * inset, 2), blue)

        # 只在相邻列所属样品不同时绘制竖分隔线。
        previous = self.logicalIndex(self.visualIndex(logical_index) - 1)
        if previous >= 0 and model.headerData(previous, orientation, _SAMPLE_ID_ROLE) != model.headerData(
            logical_index, orientation, _SAMPLE_ID_ROLE
        ):
            painter.fillRect(QRect(rect.left(), rect.top(), 2, rect.height()), QColor("#94a3b8"))

        sample_text = QRect(rect.left(), rect.top(), rect.width(), top).adjusted(_HEADER_INSET, 0, -_HEADER_INSET, 0)
        unit_text = channel_rect.adjusted(_HEADER_INSET, 0, -_HEADER_INSET, 0)
        number = f"c{model.headerData(logical_index, orientation, _CHANNEL_ID_ROLE)}"
        badge = draw_number_badge(painter, unit_text, number, selected=False, width=number_badge_width([number]))
        unit_text.setLeft(badge.right() + 1 + 6)

        font = QFont(self.font())
        for role, area, size, weight, color in (
            (_SAMPLE_NAME_ROLE, sample_text, 12, QFont.Weight.Medium, "#475569"),
            (_CHANNEL_LABEL_ROLE, unit_text, 13, QFont.Weight.DemiBold, "#0f172a"),
        ):
            font.setPixelSize(size)
            font.setWeight(weight)
            painter.setFont(font)
            painter.setPen(QColor(color))
            label = model.headerData(logical_index, orientation, role) or ""
            shown = painter.fontMetrics().elidedText(label, Qt.TextElideMode.ElideRight, max(0, area.width()))
            painter.drawText(area, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, shown)
        painter.restore()


class _FilterChecklist(QListWidget):
    """按目录的规则选中行，并独立维护用于筛选的勾选状态。"""

    checks_changed = Signal()

    def __init__(self):
        super().__init__()
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._delegate = BadgeRowDelegate(self)
        self.setItemDelegate(self._delegate)
        self._pressed_check = QPersistentModelIndex()
        self._check_anchor = QPersistentModelIndex()

    def fit_badges(self, labels: Iterable[BadgeLabel]):
        self._delegate.fit_badges(labels)

    def check_rect(self, index: QModelIndex) -> QRect:
        if not index.isValid():
            return QRect()
        option = QStyleOptionViewItem()
        self.initViewItemOption(option)
        option.widget = self
        option.rect = self.visualRect(index)
        return self._delegate.check_rect(option, index)

    def selectionCommand(self, index: QModelIndex | QPersistentModelIndex, event: QEvent | None = None):
        if isinstance(event, QMouseEvent) and event.button() == Qt.MouseButton.RightButton:
            return QItemSelectionModel.SelectionFlag.NoUpdate
        return super().selectionCommand(index, event)

    def set_checked_items(self, items: Iterable[QListWidgetItem], checked: bool, *, only: bool = False):
        targets = {self.row(item) for item in items}
        rows = range(self.count()) if only else sorted(targets)
        changed = False
        with QSignalBlocker(self):
            for row in rows:
                state = Qt.CheckState.Checked if checked and row in targets else Qt.CheckState.Unchecked
                item = self.item(row)
                if item is not None and item.checkState() != state:
                    item.setCheckState(state)
                    changed = True
        if changed:
            self.checks_changed.emit()

    def mousePressEvent(self, event: QMouseEvent):
        position = event.position().toPoint()
        index = self.indexAt(position)
        if event.button() == Qt.MouseButton.LeftButton and self.check_rect(index).contains(position):
            self._pressed_check = QPersistentModelIndex(index)
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            event.accept()
            return
        if (event.button() == Qt.MouseButton.LeftButton and index.isValid()
                and not event.modifiers() & Qt.KeyboardModifier.ShiftModifier):
            self._check_anchor = QPersistentModelIndex(index)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent):
        if event.button() == Qt.MouseButton.LeftButton and self._pressed_check.isValid():
            position = event.position().toPoint()
            index = self.indexAt(position)
            pressed, self._pressed_check = self._pressed_check, QPersistentModelIndex()
            if pressed == QPersistentModelIndex(index) and self.check_rect(index).contains(position):
                self._toggle_checkbox(index, bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier))
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _toggle_checkbox(self, index: QModelIndex, extend: bool):
        item = self.item(index.row())
        if item is None:
            return
        selection = self.selectionModel()
        if extend and not self._check_anchor.isValid():
            self._check_anchor = QPersistentModelIndex(self.currentIndex())
        if extend and self._check_anchor.isValid():
            first, last = sorted((index.row(), self._check_anchor.row()))
            interval = QItemSelection(self.model().index(first, 0), self.model().index(last, 0))
            selection.select(interval, QItemSelectionModel.SelectionFlag.ClearAndSelect)
            selection.setCurrentIndex(index, QItemSelectionModel.SelectionFlag.NoUpdate)
        else:
            self._check_anchor = QPersistentModelIndex(index)
            if not item.isSelected():
                selection.setCurrentIndex(index, QItemSelectionModel.SelectionFlag.ClearAndSelect)
        self.set_checked_items(self.selectedItems(), item.checkState() != Qt.CheckState.Checked)

    def mouseDoubleClickEvent(self, event: QMouseEvent):
        position = event.position().toPoint()
        index = self.indexAt(position)
        if event.button() == Qt.MouseButton.LeftButton and index.isValid():
            if self.check_rect(index).contains(position):
                self.mousePressEvent(event)
            else:
                item = self.item(index.row())
                if item is not None:
                    self.set_checked_items([item], item.checkState() != Qt.CheckState.Checked)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event: QKeyEvent):
        if event.key() == Qt.Key.Key_Space and event.modifiers() == Qt.KeyboardModifier.NoModifier:
            items = self.selectedItems()
            if items and not event.isAutoRepeat():
                self.set_checked_items(items, any(item.checkState() != Qt.CheckState.Checked for item in items))
            event.accept()
            return
        super().keyPressEvent(event)
        if event.modifiers() == Qt.KeyboardModifier.NoModifier and event.key() in (
            Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_Home, Qt.Key.Key_End, Qt.Key.Key_PageUp, Qt.Key.Key_PageDown,
        ):
            self._check_anchor = QPersistentModelIndex(self.currentIndex())

    def contextMenuEvent(self, event: QContextMenuEvent):
        item = self.currentItem() if event.reason() == QContextMenuEvent.Reason.Keyboard else self.itemAt(event.pos())
        if item is None:
            return
        if not item.isSelected():
            self.setCurrentItem(item, QItemSelectionModel.SelectionFlag.ClearAndSelect)
        items = self.selectedItems()
        count = len(items)
        checked = sum(item.checkState() == Qt.CheckState.Checked for item in items)
        menu = QMenu(self)
        menu.addAction(ui_count("reorder.check_selected", count),
                       lambda: self.set_checked_items(items, True)).setEnabled(checked < count)
        menu.addAction(ui_count("reorder.uncheck_selected", count),
                       lambda: self.set_checked_items(items, False)).setEnabled(checked > 0)
        menu.addAction(ui_count("reorder.check_only_selected", count), lambda: self.set_checked_items(items, True, only=True))
        menu.exec(event.globalPos())
        menu.deleteLater()
        event.accept()


class _CheckFilterButton[Key: Hashable](MenuFieldButton):
    """在同一个菜单内连续勾选数据编号，并汇报所选范围。"""

    selection_changed = Signal()

    def __init__(self, all_label: str, empty_key: str, accessible_name: str, *, count_only: bool = False,
                 select_all_by_default: bool = True):
        super().__init__()
        self.setProperty("role", "filterField")
        self.setAccessibleName(accessible_name)
        self.setAutoDefault(False)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(112)
        self._all_label = all_label
        self._empty_key = empty_key
        self._count_only = count_only
        self._caption = ""
        self._select_all_by_default = select_all_by_default
        self._all_selected = select_all_by_default
        self._items: dict[Key, QListWidgetItem] = {}

        self._menu = QMenu(self)
        self._menu.setObjectName("filterPopup")
        self._list = _FilterChecklist()
        self._list.setProperty("role", "filterChecklist")
        self._list.setAccessibleName(accessible_name)
        self._list.setUniformItemSizes(True)
        self._list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.setMaximumHeight(260)

        actions = QHBoxLayout()
        actions.setSpacing(6)
        for key, handler in (
            ("reorder.select_all", lambda: self.set_selected(self._items)),
            ("reorder.clear", lambda: self.set_selected(())),
            ("reorder.invert", lambda: self.set_selected(self._items.keys() - self.selected())),
        ):
            button = make_action_button(ui_text(key), compact=True)
            button.clicked.connect(handler)
            actions.addWidget(button)
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)
        layout.addLayout(actions)
        layout.addWidget(self._list)
        action = QWidgetAction(self._menu)
        action.setDefaultWidget(panel)
        self._menu.addAction(action)
        self._menu.aboutToShow.connect(self._prepare_popup)
        self._list.itemChanged.connect(self._selection_updated)
        self._list.checks_changed.connect(self._selection_updated)
        self.setMenu(self._menu)
        self.set_options({}, reset=True)

    def set_options(self, choices: dict[Key, BadgeLabel], *, reset: bool = False):
        """刷新候选。输入通道按已勾编号保留，查看筛选可让全选继续覆盖新候选。"""
        if not reset and list(choices.items()) == [(key, item.data(BADGE_LABEL_ROLE)) for key, item in self._items.items()]:
            return
        if reset:
            self._all_selected = self._select_all_by_default
        if self._select_all_by_default and self._all_selected:
            selected = set(choices)
        else:
            selected = set() if reset else self.selected()
        self._list.fit_badges(choices.values())
        with QSignalBlocker(self._list):
            self._items.clear()
            self._list.clear()
            for key, label in choices.items():
                item = QListWidgetItem(label.text)
                item.setData(BADGE_LABEL_ROLE, label)
                item.setData(Qt.ItemDataRole.AccessibleTextRole, label.text)
                item.setToolTip(plain_tooltip(label.tooltip or label.text))
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Checked if key in selected else Qt.CheckState.Unchecked)
                self._list.addItem(item)
                self._items[key] = item
        self.setEnabled(bool(choices))
        self._sync_label()

    def selected(self) -> set[Key]:
        return {key for key, item in self._items.items() if item.checkState() == Qt.CheckState.Checked}

    def selected_in_order(self) -> list[Key]:
        """按候选的显示顺序返回选中原值，供处理表单生成参数列表。"""
        return [key for key, item in self._items.items() if item.checkState() == Qt.CheckState.Checked]

    def set_selected(self, keys: Iterable[Key]):
        """按原编号设置选中项，一次批量变更只发送一次信号。"""
        items = [self._items[key] for key in self._items.keys() & set(keys)]
        self._list.set_checked_items(items, True, only=True)

    def _selection_updated(self):
        self._sync_label()
        self.selection_changed.emit()

    def _sync_label(self):
        labels = [item.text() for item in self._items.values() if item.checkState() == Qt.CheckState.Checked]
        total = len(self._items)
        if total:
            self._all_selected = len(labels) == total
        if not total:
            self._caption = self._all_label
        elif self._all_selected:
            self._caption = ui_text("data_preview.filter_all", label=self._all_label, total=total)
        elif len(labels) == 1:
            self._caption = labels[0]
        elif labels:
            self._caption = ui_text("data_preview.filter_count", selected=len(labels), total=total)
        else:
            self._caption = ui_text(self._empty_key, total=total)
        self.setAccessibleDescription(self._caption)
        self.setToolTip(plain_tooltip("\n".join(labels) or self._caption))
        if self._count_only:
            self._caption = f"{len(labels):,} / {total:,}" if total else "—"
        self._elide_caption()

    def _elide_caption(self):
        self.setText(self.fontMetrics().elidedText(self._caption, Qt.TextElideMode.ElideRight, max(0, self.width() - 36)))

    def resizeEvent(self, event: QResizeEvent):
        super().resizeEvent(event)
        self._elide_caption()

    def _prepare_popup(self):
        self._menu.setMinimumWidth(max(260, self.width()))
        row_height = self._list.sizeHintForRow(0)
        viewport = max(1, self._list.count()) * max(28, row_height)
        self._list.setFixedHeight(min(260, viewport + 2))
        if self._list.currentRow() < 0:
            self._list.setCurrentRow(0)
        QTimer.singleShot(0, self._list, self._list.setFocus)


class _ValueDelegate(QStyledItemDelegate):
    def initStyleOption(self, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex):
        super().initStyleOption(option, index)
        if option.text == "—":
            option.palette.setColor(QPalette.ColorRole.Text, QColor("#64748b"))


class NumericPreviewTable(QTableView):
    """共用的只读数值表，按样品和通道显示表头与完整提示。"""

    def __init__(self, *, show_nan: bool = False, precision: int = 12):
        super().__init__()
        self.setObjectName("dataPreviewTable")
        self.setAccessibleName(ui_text("data_preview.values"))
        self._preview_header = _PreviewHeader(self)
        self.setHorizontalHeader(self._preview_header)
        self._values_model = _ValueModel(self, show_nan=show_nan, precision=precision)
        self.setModel(self._values_model)
        self.setItemDelegate(_ValueDelegate(self))
        self.setAlternatingRowColors(True)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerItem)
        self.setWordWrap(False)
        row_header = self.verticalHeader()
        row_header.setDefaultAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row_header.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        row_header.setMinimumSectionSize(26)

    def replace(self, rows: int, columns: Sequence[PreviewColumnItem], reader: CellReader | None):
        """一次刷新表头与数据源。"""
        self._preview_header.fit_channel_badges(columns)
        self._values_model.replace(rows, list(columns), reader)


type _ChannelFilterKey = int | tuple[Literal["result"], int]


def _channel_filter_key(column: PreviewColumnItem) -> _ChannelFilterKey:
    # 列数不同的样品可能用同一个编号分别表示原通道和结果通道。
    channel = column["channel"]
    return ("result", channel) if column.get("is_result") else channel


class FilteredNumericPreview(QObject):
    """将样品与通道筛选应用到数值表格，各窗口自行布置控件及状态信息。"""

    refreshed = Signal()

    def __init__(
        self, parent: QWidget, *, show_nan: bool = False, precision: int = 12, compact_filters: bool = False,
    ):
        super().__init__(parent)
        self.sample = _CheckFilterButton[int](
            ui_text("data_preview.all_samples"), "data_preview.filter_none_samples", ui_text("common.sample"),
            count_only=compact_filters,
        )
        self.channel = _CheckFilterButton[_ChannelFilterKey](
            ui_text("data_preview.all_channels"), "data_preview.filter_none_channels", ui_text("common.channel"),
            count_only=compact_filters,
        )
        self.table = NumericPreviewTable(show_nan=show_nan, precision=precision)
        self.columns: list[PreviewColumnItem] = []
        self.visible_columns: list[PreviewColumnItem] = []
        self.rows = 0
        self.reader: CellReader | None = None
        self.sample.selection_changed.connect(self._refresh)
        self.channel.selection_changed.connect(self._refresh)

    def set_columns(
        self, columns: Sequence[PreviewColumnItem], *, reset: bool = False, input_channels: set[int] | None = None,
    ):
        """回填列筛选项。传入试算输入通道时，样品全选，通道只勾选输入和结果。"""
        self.columns = [column.copy() for column in columns]
        samples: dict[int, BadgeLabel] = {}
        channels: dict[_ChannelFilterKey, BadgeLabel] = {}
        for column in self.columns:
            sample = column["sample"]
            channel = column["channel"]
            key = _channel_filter_key(column)
            label = column.get("channel_label") or column.get("unit") or ""
            if source := column.get("channel_source"):
                label = f"{source} · {label}" if label else source
            if isinstance(key, tuple):
                label = ui_text("compute.result_column", title=label or ui_text("common.channel_no", channel=channel))
            samples.setdefault(sample, BadgeLabel(str(sample), column.get("sample_name") or ""))
            channels.setdefault(key, BadgeLabel(f"c{channel}", label))
        reset = reset or input_channels is not None
        self.sample.set_options(samples, reset=reset)
        self.channel.set_options(channels, reset=reset)
        if input_channels is not None:
            with QSignalBlocker(self.channel):
                self.channel.set_selected(key for key in channels if isinstance(key, tuple) or key in input_channels)
        self._refresh()

    def set_source(self, rows: int, reader: CellReader | None):
        """更换取数回调，继续用原样品和通道编号读取单元格。"""
        self.rows = rows if reader is not None else 0
        self.reader = reader
        self._refresh()

    def replace(
        self, columns: Sequence[PreviewColumnItem], rows: int, reader: CellReader, *, input_channels: set[int],
    ):
        """同时更新试算的列和取数回调，避免新列使用旧的取数位置。"""
        self.rows = rows
        self.reader = reader
        self.set_columns(columns, input_channels=input_channels)

    def select_samples(self, ids: Iterable[int]):
        """按样品预选列，同时恢复全部通道。"""
        with QSignalBlocker(self.sample), QSignalBlocker(self.channel):
            self.sample.set_selected(ids)
            self.channel.set_selected(_channel_filter_key(column) for column in self.columns)
        self._refresh()

    def clear(self):
        self.rows = 0
        self.reader = None
        self.set_columns([], reset=True)

    def _refresh(self):
        samples = self.sample.selected()
        channels = self.channel.selected()
        self.visible_columns = [
            column for column in self.columns
            if column["sample"] in samples and _channel_filter_key(column) in channels
        ]
        previous_row = self.table.rowAt(0)
        self.table.replace(self.rows, self.visible_columns, self.reader)
        if self.visible_columns and self.rows and previous_row > 0:
            model = self.table.model()
            if model is not None:
                self.table.scrollTo(model.index(min(previous_row, self.rows - 1), 0),
                                    QAbstractItemView.ScrollHint.PositionAtTop)
        self.refreshed.emit()


class DataPreview(QDialog):
    """通过接线提供的列元数据和单元格读取回调显示一个数据集。"""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(ui_text("common.data_preview"))
        self.setObjectName("dataPreview")
        self.setProperty("role", "formDialog")
        self.setMinimumSize(660, 400)
        self.resize(980, 640)
        self._dataset_id: int | None = None
        self._preview = FilteredNumericPreview(self)

        self._dataset_name = ElidedLabel()
        self._dataset_name.setObjectName("dataPreviewName")
        self._dataset_name.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        heading = QHBoxLayout()
        heading.setSpacing(16)
        heading.addWidget(make_label(ui_text("common.data_preview"), "heading"))
        heading.addWidget(self._dataset_name, 1)

        self._sample = self._preview.sample
        self._channel = self._preview.channel
        samples = FormGrid()
        samples.add_row(ui_text("common.sample"), self._sample)
        channels = FormGrid()
        channels.add_row(ui_text("common.channel"), self._channel)
        filters = QHBoxLayout()
        filters.setSpacing(24)
        filters.addLayout(samples, 1)
        filters.addLayout(channels, 1)

        self._table = self._preview.table

        self._empty = make_label("", "empty")
        self._empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._content = QStackedWidget()
        self._content.addWidget(self._empty)
        self._content.addWidget(self._table)

        self._summary = make_label("", "status")
        close = QPushButton(ui_text("common.close"))
        close.setProperty("density", "compact")
        close.setProperty("variant", "neutral")
        close.setAutoDefault(False)
        close.clicked.connect(self.close)
        footer, buttons = make_dialog_footer()
        buttons.addWidget(self._summary, 1)
        buttons.addWidget(close)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(8)
        layout.addLayout(heading)
        layout.addLayout(filters)
        layout.addWidget(self._content, 1)
        layout.addWidget(footer)
        self._preview.refreshed.connect(self._sync_preview)
        self._sync_preview()

    def set_dataset(self, dataset_id: int | None, title: str = ""):
        """切换预览对象，并在数据集改变时清空原来的列和数据源。"""
        if self._dataset_id != dataset_id:
            self._dataset_id = dataset_id
            self._preview.clear()
        self._dataset_name.set_full_text(title if dataset_id is not None else "")

    def set_columns(self, columns: Sequence[PreviewColumnItem]):
        """回填列元数据，并更新按实际样品和通道编号筛选的选项。"""
        self._preview.set_columns(columns)

    def set_source(self, row_count: int, read_value: CellReader | None):
        """设置可读行数和单元格回调，传入 None 清空数值预览。"""
        self._preview.set_source(row_count, read_value)

    def set_selected_samples(self, ids: Iterable[int]):
        """按样品号预选数值列，并选中全部可用通道。"""
        self._preview.select_samples(ids)

    def _sync_preview(self):
        rows = self._preview.rows
        columns = len(self._preview.visible_columns)
        self._content.setCurrentWidget(self._table if rows and columns else self._empty)
        if self._dataset_id is None:
            message = ui_text("data_preview.choose_dataset")
        elif rows == 0:
            message = ui_text("data_preview.empty_dataset")
        else:
            message = ui_text("data_preview.empty_selection")
        self._empty.setText(message)
        self._summary.setText(ui_count("data_preview.summary", rows, columns=columns, total=len(self._preview.columns)))


# Sample and channel table

class _SampleModel(QAbstractTableModel):
    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.samples: list[SampleItem] = []
        self.channels: list[ChannelItem] = []

    def replace(self, samples: Sequence[SampleItem], channels: Sequence[ChannelItem]):
        self.beginResetModel()
        self.samples = list(samples)
        self.channels = list(channels)
        self.endResetModel()

    def rowCount(self, parent: QModelIndex | QPersistentModelIndex = _ROOT_INDEX) -> int:
        return 0 if parent.isValid() else len(self.samples)

    def columnCount(self, parent: QModelIndex | QPersistentModelIndex = _ROOT_INDEX) -> int:
        return 0 if parent.isValid() else 2 + len(self.channels)

    def data(self, index: QModelIndex | QPersistentModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        column = index.column()
        if role == Qt.ItemDataRole.TextAlignmentRole and column == 0:
            return Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        if role not in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            return None
        sample = self.samples[index.row()]
        if column == 0:
            return sample["id"]
        text = sample["name"] if column == 1 else self.channels[column - 2]["unit"] or "—"
        return plain_tooltip(text) if role == Qt.ItemDataRole.ToolTipRole else text

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole):
        if orientation != Qt.Orientation.Horizontal or role != Qt.ItemDataRole.DisplayRole:
            return None
        if section < 2:
            return (ui_text("sample_table.sample_id"), ui_text("sample_table.sample_name"))[section]
        return ui_text("common.channel_no", channel=self.channels[section - 2]['id'])


class SampleTable(QWidget):
    """显示数据集的样品与通道摘要，并支持按样品编号选择。"""
    selection_changed = Signal(int, list)  # dataset_id and sample IDs

    def __init__(self):
        super().__init__()
        self._dataset_id: int | None = None
        self._model = _SampleModel(self)
        self._table = QTableView()
        self._table.setObjectName("sampleTable")
        self._table.setAccessibleName(ui_text("sample_table.title"))
        self._table.setMinimumHeight(96)
        self._table.setModel(self._model)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self._table.verticalHeader().hide()
        self._table.verticalHeader().setMinimumSectionSize(26)
        header = self._table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setDefaultSectionSize(92)
        header.setMinimumHeight(26)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(True)
        self._table.selectionModel().selectionChanged.connect(self._emit_selection)

        self._empty = make_label(ui_text("sample_table.empty_without_dataset"), "empty")
        self._empty.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self._content = QStackedWidget()
        self._content.addWidget(self._empty)
        self._content.addWidget(self._table)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._content)

    def set_dataset(self, dataset_id: int | None):
        """切换样品表对应的数据集，并清空旧数据集的样品和通道。"""
        if self._dataset_id != dataset_id:
            self._dataset_id = dataset_id
            self._replace([], [], set())

    def set_samples(self, samples: Sequence[SampleItem]):
        """替换样品列表，并保留仍存在的样品选择。"""
        self._replace(samples, self._model.channels, set(self.selected_ids()))

    def set_channels(self, channels: Sequence[ChannelItem]):
        """设置用于表头摘要的通道信息。"""
        self._replace(self._model.samples, channels, set(self.selected_ids()))

    def selected_ids(self) -> list[int]:
        """按当前选择返回实际样品编号。"""
        rows = sorted(index.row() for index in self._table.selectionModel().selectedRows())
        return [self._model.samples[row]["id"] for row in rows]

    def showEvent(self, event: QShowEvent):
        """表格显示时，按字体和标题内容调整列宽。"""
        super().showEvent(event)
        self._fit_headers()

    def _replace(self, samples: Sequence[SampleItem], channels: Sequence[ChannelItem], selected: set[int]):
        selection_model = self._table.selectionModel()
        with QSignalBlocker(selection_model):
            self._model.replace(samples, channels)
            self._table.setColumnWidth(0, 56)
            self._table.setColumnWidth(1, 64)
            self._fit_headers()
            if selected:
                selection = QItemSelection()
                for row, sample in enumerate(samples):
                    if sample["id"] in selected:
                        first = self._model.index(row, 0)
                        selection.select(first, self._model.index(row, self._model.columnCount() - 1))
                selection_model.select(selection, QItemSelectionModel.SelectionFlag.Select)

        empty_key = "sample_table.empty_without_dataset" if self._dataset_id is None else "sample_table.empty_dataset"
        self._empty.setText(ui_text(empty_key))
        self._content.setCurrentWidget(self._table if samples else self._empty)

    def _fit_headers(self):
        header = self._table.horizontalHeader()
        metrics = self._table.fontMetrics()
        for section in range(header.count()):
            width = header.sectionSizeHint(section)
            if section >= 2:
                unit = self._model.channels[section - 2]["unit"]
                width = max(width, min(metrics.horizontalAdvance(unit) + 24, 224))
            if self._table.columnWidth(section) < width:
                self._table.setColumnWidth(section, width)

    def _emit_selection(self):
        if self._dataset_id is not None:
            self.selection_changed.emit(self._dataset_id, self.selected_ids())
