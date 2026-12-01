"""显示数据集的样品列表、通道及数值预览。

表格模型按位置读取接线提供的数据，用户筛选样品和通道时保留其真实编号。
"""

from cmath import isnan
from collections.abc import Callable, Sequence
from numbers import Integral

from PySide6.QtCore import (
    QAbstractTableModel,
    QItemSelection,
    QItemSelectionModel,
    QModelIndex,
    QPersistentModelIndex,
    QSignalBlocker,
    Qt,
    Signal,
)
from PySide6.QtGui import QColor, QPalette, QShowEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QPushButton,
    QStackedWidget,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from plotlib_gui.i18n import ui_count, ui_text
from plotlib_gui.panels.form_fields import ChoiceField
from plotlib_gui.theme.qt_theme import ElidedLabel, make_dialog_footer, make_label, plain_tooltip
from plotlib_gui.view_types import ChannelItem, PreviewColumnItem, SampleItem


# Numeric data preview

type CellReader = Callable[[int, int, int], float | int | complex | None]
_ROOT_INDEX = QModelIndex()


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
        if role not in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            return None
        if orientation == Qt.Orientation.Horizontal and 0 <= section < len(self._columns):
            title = self._columns[section]["title"]
            return plain_tooltip(title) if role == Qt.ItemDataRole.ToolTipRole else title
        if orientation == Qt.Orientation.Vertical and 0 <= section < self._rows:
            return str(section + 1)
        return None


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

        self._sample = ChoiceField([(ui_text("data_preview.all_samples"), None)])
        self._channel = ChoiceField([(ui_text("data_preview.all_channels"), None)])
        samples = QFormLayout()
        samples.setHorizontalSpacing(12)
        samples.addRow(ui_text("common.sample"), self._sample)
        channels = QFormLayout()
        channels.setHorizontalSpacing(12)
        channels.addRow(ui_text("common.channel"), self._channel)
        filters = QHBoxLayout()
        filters.setSpacing(24)
        filters.addLayout(samples, 1)
        filters.addLayout(channels, 1)

        self._model = _ValueModel(self)
        self._table = QTableView()
        self._table.setObjectName("dataPreviewTable")
        self._table.setAccessibleName(ui_text("data_preview.values"))
        self._table.setModel(self._model)
        self._table.setItemDelegate(_ValueDelegate(self._table))
        self._table.setAlternatingRowColors(True)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self._table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerItem)
        self._table.setWordWrap(False)
        header = self._table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setTextElideMode(Qt.TextElideMode.ElideRight)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setDefaultSectionSize(184)
        header.setFixedHeight(32)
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
        self._sample.currentIndexChanged.connect(self._refresh_table)
        self._channel.currentIndexChanged.connect(self._refresh_table)
        self._refresh_table()

    def set_dataset(self, dataset_id: int | None, title: str = ""):
        """切换预览对象，并在数据集改变时清空原来的列和数据源。"""
        if self._dataset_id != dataset_id:
            self._dataset_id = dataset_id
            self._rows = 0
            self._reader = None
            self.set_columns([])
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
        for combo, choices, all_label in (
            (self._sample, samples, ui_text("data_preview.all_samples")), (self._channel, channels, ui_text("data_preview.all_channels")),
        ):
            selected = combo.currentData()
            value = selected if selected in choices else None
            combo.set_choices([(all_label, None), *((label, key) for key, label in choices.items())], value)
            combo.setEnabled(bool(choices))
        self._refresh_table()

    def set_source(self, row_count: int, read_value: CellReader | None):
        """设置可读行数和单元格回调，传入 None 清空数值预览。"""
        self._rows = row_count if read_value is not None else 0
        self._reader = read_value
        self._refresh_table()

    def _refresh_table(self):
        sample = self._sample.currentData()
        channel = self._channel.currentData()
        columns = [
            column for column in self._columns
            if (sample is None or column["sample"] == sample) and (channel is None or column["channel"] == channel)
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
