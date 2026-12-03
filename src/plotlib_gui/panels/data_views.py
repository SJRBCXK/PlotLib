"""显示数据集的样品列表、通道及数值预览。

表格模型按位置读取接线提供的数据，用户筛选样品和通道时保留其真实编号。
"""

from cmath import isnan
from collections.abc import Callable, Iterable, Sequence
from numbers import Integral

from PySide6.QtCore import (
    QAbstractItemModel,
    QAbstractTableModel,
    QEvent,
    QItemSelection,
    QItemSelectionModel,
    QModelIndex,
    QPersistentModelIndex,
    QRect,
    QSignalBlocker,
    QTimer,
    Qt,
    Signal,
)
from PySide6.QtGui import QColor, QFont, QMouseEvent, QPainter, QPalette, QResizeEvent, QShowEvent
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
from plotlib_gui.theme.qt_theme import ElidedLabel, FormGrid, make_action_button, make_dialog_footer, make_label, plain_tooltip
from plotlib_gui.view_types import ChannelItem, PreviewColumnItem, SampleItem


# Numeric data preview

type CellReader = Callable[[int, int, int], float | int | complex | None]
_ROOT_INDEX = QModelIndex()
_SAMPLE_ID_ROLE = Qt.ItemDataRole.UserRole.value
_SAMPLE_NAME_ROLE = _SAMPLE_ID_ROLE + 1
_CHANNEL_UNIT_ROLE = _SAMPLE_ID_ROLE + 2


class _ValueModel(QAbstractTableModel):
    def __init__(self, parent: QWidget):
        super().__init__(parent)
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
            return "—"
        if role == Qt.ItemDataRole.ToolTipRole:
            return str(value)
        return f"{value:.12g}"

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and 0 <= section < len(self._columns):
            column = self._columns[section]
            if role == Qt.ItemDataRole.DisplayRole:
                return column["title"]
            if role == _SAMPLE_ID_ROLE:
                return column["sample"]
            if role == _SAMPLE_NAME_ROLE:
                return column.get("sample_name") or ui_text("common.sample_no", sample=column["sample"])
            if role == _CHANNEL_UNIT_ROLE:
                return column.get("unit") or ui_text("common.channel_no", channel=column["channel"])
            if role == Qt.ItemDataRole.ToolTipRole:
                sample = ui_text("common.sample_no", sample=column["sample"])
                channel = ui_text("common.channel_no", channel=column["channel"])
                name, unit = column.get("sample_name"), column.get("unit")
                sample_info = f"{sample} · {name}" if name else sample
                channel_info = f"{channel} · {unit}" if unit else channel
                return plain_tooltip(f"{sample_info}\n{channel_info}")
        if orientation == Qt.Orientation.Vertical and role == Qt.ItemDataRole.DisplayRole and 0 <= section < self._rows:
            return str(section + 1)
        return None


class _PreviewHeader(QHeaderView):
    """每列独立显示样品与单位，缩窄列宽时各自省略。"""

    def __init__(self, parent: QWidget):
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.setDefaultSectionSize(156)
        self.setFixedHeight(52)

    def paintSection(self, painter: QPainter, rect: QRect, logical_index: int):
        model = self.model()
        if model is None or not rect.isValid():
            return
        orientation = Qt.Orientation.Horizontal
        previous = self.visualIndex(logical_index) - 1
        previous_sample = model.headerData(self.logicalIndex(previous), orientation, _SAMPLE_ID_ROLE) if previous >= 0 else None
        sample = model.headerData(logical_index, orientation, _SAMPLE_ID_ROLE)
        split_y = rect.top() + 24

        painter.save()
        painter.setClipRect(rect, Qt.ClipOperation.IntersectClip)
        painter.fillRect(rect, QColor("#f1f5f9"))
        painter.setPen(QColor("#e5e7eb"))
        painter.drawLine(rect.left(), split_y, rect.right(), split_y)
        painter.drawLine(rect.right(), rect.top(), rect.right(), rect.bottom())
        painter.setPen(QColor("#cbd5e1"))
        painter.drawLine(rect.left(), rect.bottom(), rect.right(), rect.bottom())
        if previous_sample is not None and sample != previous_sample:
            painter.fillRect(QRect(rect.left(), rect.top(), 2, rect.height()), QColor("#94a3b8"))

        text_width = max(0, rect.width() - 16)
        font = QFont(self.font())
        for role, y, height, size, weight, color in (
            (_SAMPLE_NAME_ROLE, rect.top(), 24, 12, QFont.Weight.Medium, "#475569"),
            (_CHANNEL_UNIT_ROLE, split_y + 1, 26, 13, QFont.Weight.DemiBold, "#0f172a"),
        ):
            font.setPixelSize(size)
            font.setWeight(weight)
            painter.setFont(font)
            painter.setPen(QColor(color))
            label = model.headerData(logical_index, orientation, role) or ""
            shown = painter.fontMetrics().elidedText(label, Qt.TextElideMode.ElideRight, text_width)
            painter.drawText(QRect(rect.left() + 8, y, text_width, height),
                             Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, shown)
        painter.restore()


class _CheckDelegate(QStyledItemDelegate):
    def editorEvent(self, event: QEvent, model: QAbstractItemModel, option: QStyleOptionViewItem,
                    index: QModelIndex | QPersistentModelIndex) -> bool:
        if (event.type() == QEvent.Type.MouseButtonRelease and isinstance(event, QMouseEvent)
                and event.button() == Qt.MouseButton.LeftButton and option.rect.contains(event.position().toPoint())
                and index.flags() & Qt.ItemFlag.ItemIsUserCheckable):
            checked = index.data(Qt.ItemDataRole.CheckStateRole) == Qt.CheckState.Checked.value
            state = Qt.CheckState.Unchecked if checked else Qt.CheckState.Checked
            return model.setData(index, state.value, Qt.ItemDataRole.CheckStateRole)
        return super().editorEvent(event, model, option, index)


class _CheckFilterButton(MenuFieldButton):
    """在同一个菜单内连续勾选数据编号，并汇报所选范围。"""

    selection_changed = Signal()

    def __init__(self, all_label: str, empty_key: str, accessible_name: str):
        super().__init__()
        self.setProperty("role", "filterField")
        self.setAccessibleName(accessible_name)
        self.setAutoDefault(False)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(112)
        self._all_label = all_label
        self._empty_key = empty_key
        self._caption = ""
        self._all_selected = True
        self._items: dict[int, QListWidgetItem] = {}

        self._menu = QMenu(self)
        self._menu.setObjectName("filterPopup")
        self._list = QListWidget()
        self._list.setProperty("role", "filterChecklist")
        self._list.setAccessibleName(accessible_name)
        self._list.setItemDelegate(_CheckDelegate(self._list))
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
        self.setMenu(self._menu)
        self.set_options({}, reset=True)

    def set_options(self, choices: dict[int, str], *, reset: bool = False):
        if not reset and list(choices.items()) == [(key, item.text()) for key, item in self._items.items()]:
            return
        self._all_selected = self._all_selected or reset
        selected = set(choices) if self._all_selected else self.selected()
        with QSignalBlocker(self._list):
            self._items.clear()
            self._list.clear()
            for key, label in choices.items():
                item = QListWidgetItem(label)
                item.setToolTip(plain_tooltip(label))
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Checked if key in selected else Qt.CheckState.Unchecked)
                self._list.addItem(item)
                self._items[key] = item
        self.setEnabled(bool(choices))
        self._sync_label()

    def selected(self) -> set[int]:
        return {key for key, item in self._items.items() if item.checkState() == Qt.CheckState.Checked}

    def set_selected(self, keys: Iterable[int]):
        """按原编号设置选中项，一次批量变更只发送一次信号。"""
        selected = self._items.keys() & set(keys)
        if selected == self.selected():
            return
        with QSignalBlocker(self._list):
            for key, item in self._items.items():
                item.setCheckState(Qt.CheckState.Checked if key in selected else Qt.CheckState.Unchecked)
        self._selection_updated()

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
        self.setToolTip(plain_tooltip("\n".join(labels)))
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
        self._columns: list[PreviewColumnItem] = []
        self._rows = 0
        self._reader: CellReader | None = None

        self._dataset_name = ElidedLabel()
        self._dataset_name.setObjectName("dataPreviewName")
        self._dataset_name.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        heading = QHBoxLayout()
        heading.setSpacing(16)
        heading.addWidget(make_label(ui_text("common.data_preview"), "heading"))
        heading.addWidget(self._dataset_name, 1)

        self._sample = _CheckFilterButton(ui_text("data_preview.all_samples"), "data_preview.filter_none_samples",
                                          ui_text("common.sample"))
        self._channel = _CheckFilterButton(ui_text("data_preview.all_channels"), "data_preview.filter_none_channels",
                                           ui_text("common.channel"))
        samples = FormGrid()
        samples.add_row(ui_text("common.sample"), self._sample)
        channels = FormGrid()
        channels.add_row(ui_text("common.channel"), self._channel)
        filters = QHBoxLayout()
        filters.setSpacing(24)
        filters.addLayout(samples, 1)
        filters.addLayout(channels, 1)

        self._model = _ValueModel(self)
        self._table = QTableView()
        self._table.setObjectName("dataPreviewTable")
        self._table.setAccessibleName(ui_text("data_preview.values"))
        self._table.setHorizontalHeader(_PreviewHeader(self._table))
        self._table.setModel(self._model)
        self._table.setItemDelegate(_ValueDelegate(self._table))
        self._table.setAlternatingRowColors(True)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self._table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerItem)
        self._table.setWordWrap(False)
        row_header = self._table.verticalHeader()
        row_header.setDefaultAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row_header.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        row_header.setDefaultSectionSize(28)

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
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)
        layout.addLayout(heading)
        layout.addLayout(filters)
        layout.addWidget(self._content, 1)
        layout.addWidget(footer)
        self._sample.selection_changed.connect(self._refresh_table)
        self._channel.selection_changed.connect(self._refresh_table)
        self._refresh_table()

    def set_dataset(self, dataset_id: int | None, title: str = ""):
        """切换预览对象，并在数据集改变时清空原来的列和数据源。"""
        if self._dataset_id != dataset_id:
            self._dataset_id = dataset_id
            self._rows = 0
            self._reader = None
            self._columns = []
            self._sample.set_options({}, reset=True)
            self._channel.set_options({}, reset=True)
            self._refresh_table()
        self._dataset_name.set_full_text(title if dataset_id is not None else "")

    def set_columns(self, columns: Sequence[PreviewColumnItem]):
        """回填列元数据，并更新按实际样品和通道编号筛选的选项。"""
        self._columns = [column.copy() for column in columns]
        samples: dict[int, str] = {}
        channels: dict[int, str] = {}
        for column in self._columns:
            sample = column["sample"]
            channel = column["channel"]
            sample_name = column.get("sample_name")
            unit = column.get("unit")
            samples.setdefault(sample, f"{sample} · {sample_name}" if sample_name else ui_text("common.sample_no", sample=sample))
            channels.setdefault(channel, f"{channel} · {unit}" if unit else ui_text("common.channel_no", channel=channel))
        self._sample.set_options(samples)
        self._channel.set_options(channels)
        self._refresh_table()

    def set_source(self, row_count: int, read_value: CellReader | None):
        """设置可读行数和单元格回调，传入 None 清空数值预览。"""
        self._rows = row_count if read_value is not None else 0
        self._reader = read_value
        self._refresh_table()

    def set_selected_samples(self, ids: Iterable[int]):
        """按样品号预选数值列，并选中全部可用通道。"""
        with QSignalBlocker(self._sample), QSignalBlocker(self._channel):
            self._sample.set_selected(ids)
            self._channel.set_selected(column["channel"] for column in self._columns)
        self._refresh_table()

    def _refresh_table(self):
        samples = self._sample.selected()
        channels = self._channel.selected()
        columns = [
            column for column in self._columns
            if column["sample"] in samples and column["channel"] in channels
        ]
        previous_row = self._table.rowAt(0)
        self._model.replace(self._rows, columns, self._reader)
        has_values = self._rows > 0 and bool(columns)
        self._content.setCurrentWidget(self._table if has_values else self._empty)
        if has_values and previous_row > 0:
            index = self._model.index(min(previous_row, self._rows - 1), 0)
            self._table.scrollTo(index, QAbstractItemView.ScrollHint.PositionAtTop)
        if self._dataset_id is None:
            message = ui_text("data_preview.choose_dataset")
        elif self._rows == 0:
            message = ui_text("data_preview.empty_dataset")
        else:
            message = ui_text("data_preview.empty_selection")
        self._empty.setText(message)
        self._summary.setText(ui_count("data_preview.summary", self._rows, columns=len(columns), total=len(self._columns)))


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
        self._table.verticalHeader().setDefaultSectionSize(28)
        header = self._table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setDefaultSectionSize(92)
        header.setFixedHeight(28)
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
