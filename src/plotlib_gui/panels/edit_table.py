"""统一数据集工作台的显示、选区、编辑缓冲和剪贴板交换。

只读模型按需读取投影的原始数值，可写模型在独立表格上保存文本差量，结构编辑通过局部撤销栈记录。
工作表前五行为元数据，数值区从其后开始；内部始终使用零基物理行列位置，界面才换算为一基位置。
筛选仅改变可见列。列头选择、全选与连续数据块导航遵循可见数据区口径，整表交换仍包含完整元数据和隐藏列。
"""

import csv
import io
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from PySide6.QtCore import QAbstractTableModel, QItemSelection, QItemSelectionModel, QModelIndex, QPersistentModelIndex, QPoint, QRect, QSize, QSignalBlocker, Qt, Signal
from PySide6.QtGui import QAction, QBrush, QColor, QFont, QFontMetrics, QKeyEvent, QKeySequence, QMouseEvent, QPaintEvent, QPainter, QPalette, QPen, QResizeEvent, QUndoCommand, QUndoStack
from PySide6.QtWidgets import (
    QApplication, QAbstractItemDelegate, QAbstractItemView, QCheckBox, QFrame, QHeaderView, QHBoxLayout, QLineEdit, QMenu,
    QPushButton, QStyle, QStyledItemDelegate, QStyleOptionViewItem, QTableView, QToolBar, QToolButton, QVBoxLayout, QWidget,
)

from plotlib import PlotlibError, TableData, format_cell, parse_cell
from plotlib_gui.i18n import ui_text
from plotlib_gui.panels.data_views import _CheckFilterButton
from plotlib_gui.theme.item_badge import BadgeLabel, draw_number_badge, number_badge_width
from plotlib_gui.theme.qt_theme import ContextToolbar, make_label
from plotlib_gui.view_types import ChannelTitlesItem, EditTableErrorValues, EditTableType, WorkbenchTableValues

_HEADERS = ("sample", "name", "unit", "father", "initial")
_DATA_START = len(_HEADERS)


def channel_title_badges(items: Sequence[ChannelTitlesItem]) -> dict[int, BadgeLabel]:
    """按同号通道汇总可见标题，并保留样品覆盖的完整悬停说明。"""
    labels: dict[int, BadgeLabel] = {}
    for item in items:
        titles = item["titles"]
        name = titles[0][0] if len(titles) == 1 else ui_text("editdataset.multiple_titles", count=len(titles))
        details = [ui_text("editdataset.title_samples", title=title or ui_text("editdataset.empty_text"),
                           samples=", ".join(map(str, samples))) for title, samples in titles]
        if item["missing"]:
            details.append(ui_text("editdataset.title_missing", samples=", ".join(map(str, item["missing"]))))
        number = f'c{item["id"]}'
        tooltip = "\n".join([f"{number} · {name}", *details]) if len(titles) > 1 or item["missing"] else None
        labels[item["id"]] = BadgeLabel(number, name, tooltip=tooltip)
    return labels
_SOURCE_ROWS = (3, 4)
_ROOT = QModelIndex()
type Cell = tuple[int, int]


@dataclass
class _Buffer:
    """当前结构快照、以物理格定位的文本差量及稳定的编辑期列标识。"""

    table: TableData
    edits: dict[Cell, str]
    column_ids: tuple[int, ...]


class _CellCommand(QUndoCommand):
    """保存一批格改动在执行前后的文本差量，无需复制整个数值数组。"""

    def __init__(self, model: "EditTableModel", before: dict[Cell, str | None], after: dict[Cell, str | None]):
        super().__init__()
        self.model = model
        self.before = before
        self.after = after

    def redo(self):
        self.model._change(self.after)

    def undo(self):
        self.model._change(self.before)


class _StructureCommand(QUndoCommand):
    """保存增删行列前后的缓冲区，使列标识与结构一并恢复。"""

    def __init__(self, model: "EditTableModel", before: _Buffer, after: _Buffer):
        super().__init__()
        self.model = model
        self.before = before
        self.after = after

    def redo(self):
        self.model._replace(self.after)

    def undo(self):
        self.model._replace(self.before)


class _TableModel(QAbstractTableModel):
    """工作表的显示规则；原值读取由只读和可写模型各自负责。"""

    def text(self, row: int, column: int) -> str:
        """返回指定模型坐标的完整文本，用于编辑及复制。"""
        raise NotImplementedError

    def display_text(self, row: int, column: int) -> str:
        """显示文本中的来源列号换算为一基，-1 保持原值。"""
        text = self.text(row, column)
        if row in _SOURCE_ROWS and int(text) >= 0:
            return str(int(text) + 1)
        return text

    def channel(self, column: int) -> int | None:
        """返回物理列对应的样品内通道号，尚无法确定时返回 None。"""
        return None

    def is_data_empty(self, row: int, column: int) -> bool:
        """判断有效数据区的原始值是否为空，避免格式化显示文字。"""
        raise NotImplementedError

    def data_edge(self, row: int, column: int, *, vertical: bool, candidates: Sequence[int]) -> int:
        """沿按导航方向排列的可见候选位置查找数据块边界。

        当前格及相邻格均非空时跳至连续块的末端；其他情况下找下一个非空格，
        找不到时返回该方向最后的可见位置。返回值是模型中的物理行或列编号。
        """
        if not candidates:
            return row if vertical else column

        def empty(position: int) -> bool:
            return self.is_data_empty(position, column) if vertical else self.is_data_empty(row, position)

        first = candidates[0]
        first_empty = empty(first)
        if not self.is_data_empty(row, column) and not first_empty:
            previous = first
            for position in candidates[1:]:
                if empty(position):
                    return previous
                previous = position
            return previous
        if not first_empty:
            return first
        for position in candidates[1:]:
            if not empty(position):
                return position
        return candidates[-1]

    def data(self, index, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row, column = index.row(), index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            return self.display_text(row, column)
        if role == Qt.ItemDataRole.EditRole:
            return self.text(row, column)
        if role == Qt.ItemDataRole.ToolTipRole:
            return self.display_text(row, column) if row in _SOURCE_ROWS else self.text(row, column)
        if row in _SOURCE_ROWS:
            if role == Qt.ItemDataRole.ForegroundRole:
                return QColor("#64748b")
            if role == Qt.ItemDataRole.BackgroundRole:
                return QColor("#f1f5f9")
        if row < _SOURCE_ROWS[0] and role == Qt.ItemDataRole.BackgroundRole:
            return QColor("#eef2f7")
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return (Qt.AlignmentFlag.AlignLeft if row in (1, 2) else Qt.AlignmentFlag.AlignRight) | Qt.AlignmentFlag.AlignVCenter
        return None

    def headerData(self, section, orientation, role: int = Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.TextAlignmentRole and orientation == Qt.Orientation.Vertical:
            return (Qt.AlignmentFlag.AlignLeft if section < _DATA_START else Qt.AlignmentFlag.AlignRight) | Qt.AlignmentFlag.AlignVCenter
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if orientation == Qt.Orientation.Vertical:
            return ui_text(f"editdataset.header_{_HEADERS[section]}") if section < _DATA_START else str(section - _DATA_START + 1)
        channel = self.channel(section)
        return str(section + 1) if channel is None else f"{section + 1}    c{channel}"


class ReadOnlyTableModel(_TableModel):
    """通过 ``WorkbenchTableValues.reader`` 按格读取原始值，不构造整表数值副本。

    元数据与通道号取自有序投影，数值精简为 12 位有效数字显示，编辑及复制读取完整值。
    """

    def __init__(self, values: WorkbenchTableValues, parent=None):
        super().__init__(parent)
        self.values = values

    def rowCount(self, parent: QModelIndex | QPersistentModelIndex = _ROOT) -> int:
        return 0 if parent.isValid() else _DATA_START + self.values["row_count"]

    def columnCount(self, parent: QModelIndex | QPersistentModelIndex = _ROOT) -> int:
        return 0 if parent.isValid() else len(self.values["columns"])

    def channel(self, column: int) -> int | None:
        return self.values["columns"][column]["channel"]

    def _number(self, row: int, column: int):
        item = self.values["columns"][column]
        return self.values["reader"](row - _DATA_START, item["sample"], item["channel"])

    def is_data_empty(self, row: int, column: int) -> bool:
        """只读投影中缺失值 None 和 NaN 均为空格。"""
        value = self._number(row, column)
        return value is None or value != value

    def text(self, row: int, column: int) -> str:
        item = self.values["columns"][column]
        if row < _DATA_START:
            fields = (item["sample"], self.values["column_names"][column], item.get("unit", ""),
                      self.values["father"][column], self.values["initial"][column])
            return str(fields[row])
        value = self._number(row, column)
        return "" if value is None else format_cell(value)

    def display_text(self, row: int, column: int) -> str:
        if row >= _DATA_START:
            value = self._number(row, column)
            return "" if value is None or np.isnan(value) else f"{value:.12g}"
        return super().display_text(row, column)


class EditTableModel(_TableModel):
    """按需格式化数值，编辑文本只记录变化的单元格。

    结构变更产生新的数值缓冲区，旧缓冲区保留在本次编辑的撤销栈中。
    原始数组始终保持不变，元数据与数据格共用零基列位置。
    数据集保护全部元数据和物理列结构。输出表保留来源行保护，允许编辑其他元数据和调整列结构。
    """

    cells_changed = Signal(object)

    def __init__(self, table: TableData, parent=None, *, table_type: EditTableType = "output"):
        super().__init__(parent)
        self._table_type = table_type
        self._initial = table
        self._buffer = _Buffer(table, {}, tuple(range(len(table.samples))))
        self._next_column_id = len(table.samples)
        self.undo_stack = QUndoStack(self)
        self._channels: list[int | None] = []
        self._update_channels()

    def _update_channels(self):
        counts: dict[int, int] = {}
        channels: list[int | None] = []
        for column in range(self.columnCount()):
            try:
                sample = int(self.text(0, column))
            except ValueError:
                channels.append(None)
                continue
            if sample < 0:
                channels.append(None)
                continue
            channel = counts.get(sample, 0)
            channels.append(channel)
            counts[sample] = channel + 1
        self._channels = channels

    def channel(self, column: int) -> int | None:
        return self._channels[column]

    @property
    def column_ids(self) -> tuple[int, ...]:
        """编辑期列标识随结构撤销重做保留，不进入数据集。"""
        return self._buffer.column_ids

    def rowCount(self, parent: QModelIndex | QPersistentModelIndex = _ROOT) -> int:
        return 0 if parent.isValid() else _DATA_START + self._buffer.table.values.shape[0]

    def columnCount(self, parent: QModelIndex | QPersistentModelIndex = _ROOT) -> int:
        return 0 if parent.isValid() else len(self._buffer.table.samples)

    def _original(self, row: int, column: int) -> str:
        table = self._buffer.table
        if row < _DATA_START:
            fields = (table.samples, table.names, table.units, table.father, table.initial)
            values = fields[row]
            return str(values[column]) if values is not None else "-1"
        return format_cell(table.values[row - _DATA_START, column])

    def text(self, row: int, column: int) -> str:
        value = self._buffer.edits.get((row, column))
        return self._original(row, column) if value is None else value

    def is_data_empty(self, row: int, column: int) -> bool:
        """优先检查编辑差量，再检查原始数组；未通过校验的输入仍占据当前格。"""
        text = self._buffer.edits.get((row, column))
        if text is not None:
            try:
                value = parse_cell(text)
            except PlotlibError:
                return False  # 尚未提交的非数字文本仍是用户输入的有效占位。
            return value != value
        value = self._buffer.table.values[row - _DATA_START, column]
        return bool(value != value)

    def display_text(self, row: int, column: int) -> str:
        if row >= _DATA_START and (row, column) not in self._buffer.edits:
            value = self._buffer.table.values[row - _DATA_START, column]
            return "" if np.isnan(value) else f"{value:.12g}"
        return super().display_text(row, column)

    def flags(self, index):
        flags = super().flags(index)
        return flags | Qt.ItemFlag.ItemIsEditable if index.isValid() and index.row() not in self.protected_rows else flags

    def data(self, index, role: int = Qt.ItemDataRole.DisplayRole):
        if index.isValid() and index.row() < _SOURCE_ROWS[0] and not self.allows_column_edits:
            if role == Qt.ItemDataRole.BackgroundRole:
                return QColor("#f1f5f9")
            if role == Qt.ItemDataRole.ToolTipRole:
                return f'{self.text(index.row(), index.column())}\n{ui_text("editdataset.table_structure_protected")}'
        return super().data(index, role)

    @property
    def protected_rows(self) -> tuple[int, ...]:
        """严格数据集保护全部元数据，输出表只保护来源行。"""
        return tuple(range(_DATA_START)) if self._table_type == "dataset" else _SOURCE_ROWS

    @property
    def allows_column_edits(self) -> bool:
        """仅输出表允许改变物理列结构。"""
        return self._table_type == "output"

    def setData(self, index, value, role: int = Qt.ItemDataRole.EditRole) -> bool:
        if role != Qt.ItemDataRole.EditRole or not index.isValid() or index.row() in self.protected_rows:
            return False
        self.edit_cells({(index.row(), index.column()): str(value)})
        return True

    def edit_cells(self, changes: dict[Cell, str]):
        """将一批物理格编辑合并为一次撤销操作；涉及受保护行时拒绝整批。"""
        protected = self.protected_rows
        if any(row in protected for row, _ in changes):
            return
        before: dict[Cell, str | None] = {}
        after: dict[Cell, str | None] = {}
        for (row, column), value in changes.items():
            if not (0 <= row < self.rowCount() and 0 <= column < self.columnCount()):
                continue
            if self.text(row, column) == value:
                continue
            key = row, column
            before[key] = self._buffer.edits.get(key)
            after[key] = None if value == self._original(row, column) else value
        if before:
            self.undo_stack.push(_CellCommand(self, before, after))

    def _change(self, changes: dict[Cell, str | None]):
        for key, value in changes.items():
            if value is None:
                self._buffer.edits.pop(key, None)
            else:
                self._buffer.edits[key] = value
        rows, columns = zip(*changes)
        if 0 in rows:
            self._update_channels()
            self.headerDataChanged.emit(Qt.Orientation.Horizontal, 0, self.columnCount() - 1)
        self.dataChanged.emit(self.index(min(rows), min(columns)), self.index(max(rows), max(columns)))
        self.cells_changed.emit(changes)

    def _replace(self, buffer: _Buffer):
        self.beginResetModel()
        self._buffer = _Buffer(buffer.table, buffer.edits.copy(), buffer.column_ids)
        self._update_channels()
        self.endResetModel()

    def changed(self) -> bool:
        """判断缓冲是否包含未恢复的格差量或结构改动。"""
        return bool(self._buffer.edits) or self._buffer.table is not self._initial

    def resize_axis(self, axis: int, position: int, count: int, *, insert: bool, anchor: int | None = None):
        """在数值区增删行；允许列结构编辑时，元数据与列一同移动。"""
        if axis == 1 and not self.allows_column_edits:
            return
        table = self._buffer.table
        size = table.values.shape[axis]
        if count <= 0 or not 0 <= position <= size or (not insert and position + count > size):
            return
        if axis == 1 and not insert:
            self.delete_columns(list(range(position, position + count)))
            return
        before = _Buffer(table, self._buffer.edits.copy(), self.column_ids)
        if insert:
            shape = list(table.values.shape)
            shape[axis] = count
            blank = np.full(shape, np.nan, dtype=np.result_type(table.values.dtype, np.float64))
            left, right = np.split(table.values, [position], axis=axis)
            values = np.concatenate((left, blank, right), axis=axis)
        else:
            values = np.delete(table.values, range(position, position + count), axis=axis)

        def columns(items: tuple, fill):
            if axis == 0:
                return items
            return (items[:position] + (fill,) * count + items[position:] if insert
                    else items[:position] + items[position + count:])

        neighbour = max(0, min(position - 1 if anchor is None else anchor, len(table.samples) - 1))
        sample = table.samples[neighbour] if table.samples else 0
        name = table.names[neighbour] if table.names else ""
        if axis == 1 and table.samples:
            try:
                edited_sample = int(self.text(0, neighbour))
                if edited_sample >= 0:
                    sample = edited_sample
            except ValueError:
                pass
            name = self.text(1, neighbour)
        new = TableData(columns(table.samples, sample),
                        columns(table.names, name),
                        columns(table.units, ""), columns(table.father or (-1,) * size, -1) if axis == 1 else table.father,
                        columns(table.initial or (-1,) * size, -1) if axis == 1 else table.initial, values)
        shifted: dict[Cell, str] = {}
        for (row, column), value in before.edits.items():
            if axis == 0 and row < _DATA_START:
                shifted[row, column] = value
                continue
            index = row - _DATA_START if axis == 0 else column
            if not insert and position <= index < position + count:
                continue
            if index >= position:
                delta = count if insert else -count
                row, column = (row + delta, column) if axis == 0 else (row, column + delta)
            shifted[row, column] = value
        ids = before.column_ids
        if axis == 1:
            added = tuple(range(self._next_column_id, self._next_column_id + count))
            self._next_column_id += count
            ids = ids[:position] + added + ids[position:]
        self.undo_stack.push(_StructureCommand(self, before, _Buffer(new, shifted, ids)))

    def delete_columns(self, columns: list[int]):
        """输出表一次删除指定物理列，保留未选及隐藏列、文本和来源。"""
        if not self.allows_column_edits:
            return
        table = self._buffer.table
        removed = set(columns)
        keep = [column for column in range(self.columnCount()) if column not in removed]
        if len(keep) == self.columnCount():
            return
        before = _Buffer(table, self._buffer.edits.copy(), self.column_ids)
        mapping = {old: new for new, old in enumerate(keep)}
        def selected(items: tuple) -> tuple:
            return tuple(items[column] for column in keep)
        new = TableData(selected(table.samples), selected(table.names), selected(table.units),
                        selected(table.father or (-1,) * self.columnCount()),
                        selected(table.initial or (-1,) * self.columnCount()),
                        table.values[:, keep])
        shifted = {(row, mapping[column]): text for (row, column), text in before.edits.items() if column in mapping}
        self.undo_stack.push(_StructureCommand(self, before, _Buffer(new, shifted, selected(before.column_ids))))

    def table_text(self) -> str:
        """按物理列顺序导出完整 TSV，保留来源与尚未校验的文本。"""
        buffer = io.StringIO()
        writer = csv.writer(buffer, dialect="excel-tab")
        for row in range(self.rowCount()):
            label = _HEADERS[row] if row < _DATA_START else ""
            writer.writerow([label, *(self.text(row, column) for column in range(self.columnCount()))])
        return buffer.getvalue()

    def table_value(self) -> TableData | str:
        """生成待校验整表；无效文本保留在 TSV 中，由后端给出具体位置。"""
        table = self._buffer.table
        values = np.array(table.values, dtype=np.complex128 if np.iscomplexobj(table.values) else np.float64)
        try:
            samples = tuple(int(self.text(0, column)) for column in range(self.columnCount()))
            for (row, column), text in self._buffer.edits.items():
                if row >= _DATA_START:
                    value = parse_cell(text)
                    if isinstance(value, complex) and not np.iscomplexobj(values):
                        values = values.astype(np.complex128)
                    values[row - _DATA_START, column] = value
        except (PlotlibError, ValueError):
            return self.table_text()
        return TableData(samples, tuple(self.text(1, c) for c in range(self.columnCount())),
                         tuple(self.text(2, c) for c in range(self.columnCount())), table.father, table.initial, values)


class _WorkbenchHeader(QHeaderView):
    """单行表头显示物理列号、通道徽标以及可见样品边界。

    单击、拖动和 Shift 点击产生列选择请求，列宽手柄仍交给 Qt 原生调整逻辑。
    仅当列的数据区完整选中时绘制选中态。
    """

    data_columns_requested = Signal(int, int)

    def __init__(self, parent: QWidget):
        super().__init__(Qt.Orientation.Horizontal, parent)
        self._badge_width = number_badge_width(())
        self._column_anchor: int | None = None
        self._drag_anchor: int | None = None
        self._drag_column: int | None = None
        self.setSectionsClickable(True)

    def data_column_selected(self, column: int) -> bool:
        """数据区全列被选中时高亮表头，元数据行不计入。"""
        model = self.model()
        selection = self.selectionModel()
        if model is None or selection is None or not 0 <= column < model.columnCount() or model.rowCount() <= _DATA_START:
            return False
        ranges = selection.selection()
        return any(span.left() <= column <= span.right() and span.top() <= _DATA_START
                   and span.bottom() == model.rowCount() - 1 for span in (ranges.at(i) for i in range(ranges.count())))

    def _on_resize_handle(self, column: int, x: int) -> bool:
        margin = self.style().pixelMetric(QStyle.PixelMetric.PM_HeaderGripMargin, None, self)
        left = self.sectionViewportPosition(column)
        if x >= left + self.sectionSize(column) - margin:
            return self.sectionResizeMode(column) == QHeaderView.ResizeMode.Interactive
        if x < left + margin:
            for visual in range(self.visualIndex(column) - 1, -1, -1):
                previous = self.logicalIndex(visual)
                if not self.isSectionHidden(previous):
                    return self.sectionResizeMode(previous) == QHeaderView.ResizeMode.Interactive
        return False

    def mousePressEvent(self, event: QMouseEvent):
        x = event.position().toPoint().x()
        column = self.logicalIndexAt(x)
        if event.button() != Qt.MouseButton.LeftButton or column < 0 or self._on_resize_handle(column, x):
            super().mousePressEvent(event)
            return
        anchor = column
        if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            if self._column_anchor is not None and self.data_column_selected(self._column_anchor):
                anchor = self._column_anchor
            else:
                current = self.selectionModel().currentIndex()
                if current.isValid() and not self.isSectionHidden(current.column()):
                    anchor = current.column()
        self._column_anchor = self._drag_anchor = anchor
        self._drag_column = column
        self.data_columns_requested.emit(anchor, column)
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent):
        if self._drag_anchor is None:
            super().mouseMoveEvent(event)
            return
        column = self.logicalIndexAt(event.position().toPoint().x())
        if column >= 0 and column != self._drag_column:
            self._drag_column = column
            self.data_columns_requested.emit(self._drag_anchor, column)
        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent):
        if self._drag_anchor is not None and event.button() == Qt.MouseButton.LeftButton:
            column = self.logicalIndexAt(event.position().toPoint().x())
            if column >= 0 and column != self._drag_column:
                self.data_columns_requested.emit(self._drag_anchor, column)
            self._drag_anchor = None
            self._drag_column = None
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _number_font(self) -> QFont:
        font = QFont(self.font())
        font.setPixelSize(13)
        font.setWeight(QFont.Weight.DemiBold)
        return font

    def fit_numbers(self, model: _TableModel):
        channels = (model.channel(column) for column in range(model.columnCount()))
        self._badge_width = number_badge_width(f"c{channel}" for channel in channels if channel is not None)
        number_width = QFontMetrics(self._number_font()).horizontalAdvance(str(model.columnCount()))
        self.setMinimumSectionSize(number_width + self._badge_width + 24)

    def sizeHint(self) -> QSize:
        hint = super().sizeHint()
        model = self.model()
        if isinstance(model, _TableModel):
            hint.setHeight(max(28, QFontMetrics(self._number_font()).height() + 8))
        return hint

    def sample_boundary(self, column: int) -> bool:
        """只比较相邻的可见物理列，隐藏列不产生额外分隔线。"""
        model = self.model()
        if not isinstance(model, _TableModel):
            return False
        for position in range(self.visualIndex(column) - 1, -1, -1):
            previous = self.logicalIndex(position)
            if not self.isSectionHidden(previous):
                return model.text(0, previous) != model.text(0, column)
        return False

    def paintSection(self, painter: QPainter, rect: QRect, logical_index: int):
        model = self.model()
        if not isinstance(model, _TableModel) or not rect.isValid():
            super().paintSection(painter, rect, logical_index)
            return
        painter.save()
        painter.setClipRect(rect, Qt.ClipOperation.IntersectClip)
        selected = self.data_column_selected(logical_index)
        painter.fillRect(rect, QColor("#1e40af" if selected else "#f1f5f9"))
        painter.setPen(QColor("#dbeafe" if selected else "#e5e7eb"))
        painter.drawLine(rect.right(), rect.top(), rect.right(), rect.bottom())
        painter.drawLine(rect.left(), rect.bottom(), rect.right(), rect.bottom())
        if self.sample_boundary(logical_index):
            painter.fillRect(QRect(rect.left(), rect.top(), 2, rect.height()), QColor("#94a3b8"))
        painter.setFont(self._number_font())
        painter.setPen(QColor("#ffffff" if selected else "#0f172a"))
        number = str(logical_index + 1)
        channel = model.channel(logical_index)
        if channel is None:
            painter.drawText(rect.adjusted(8, 0, -8, 0), Qt.AlignmentFlag.AlignCenter, number)
        else:
            number_width = painter.fontMetrics().horizontalAdvance(number)
            left = rect.left() + max(8, (rect.width() - number_width - 8 - self._badge_width) // 2)
            number_rect = QRect(left, rect.top(), number_width, rect.height())
            painter.drawText(number_rect, Qt.AlignmentFlag.AlignCenter, number)
            badge_rect = QRect(number_rect.right() + 9, rect.top(), self._badge_width, rect.height())
            draw_number_badge(painter, badge_rect, f"c{channel}", selected=selected, width=self._badge_width)
        painter.restore()


class _EditView(QTableView):
    command = Signal(str)

    def __init__(self):
        super().__init__()
        self._navigation_anchor = QPersistentModelIndex()
        self._navigation_head = QPersistentModelIndex()

    def _remember_anchor(self, anchor: QModelIndex, head: QModelIndex):
        self._navigation_anchor = QPersistentModelIndex(anchor)
        self._navigation_head = QPersistentModelIndex(head)

    def _anchor_index(self) -> QModelIndex:
        model = self.model()
        anchor = self._navigation_anchor
        if model is None or not anchor.isValid() or anchor.model() != model:
            return QModelIndex()
        return model.index(anchor.row(), anchor.column())

    def _anchor_for(self, current: QModelIndex) -> QModelIndex:
        anchor = self._anchor_index()
        if (self._navigation_head == current and anchor.isValid() and not self.isColumnHidden(anchor.column())
                and self.selectionModel().isSelected(anchor)):
            return anchor
        return current

    def mousePressEvent(self, event: QMouseEvent):
        anchor = self._anchor_for(self.currentIndex()) if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else QModelIndex()
        super().mousePressEvent(event)
        if event.button() == Qt.MouseButton.LeftButton:
            current = self.currentIndex()
            self._remember_anchor(anchor if anchor.isValid() else current, current)

    def mouseReleaseEvent(self, event: QMouseEvent):
        super().mouseReleaseEvent(event)
        if event.button() == Qt.MouseButton.LeftButton:
            current = self.currentIndex()
            anchor = self._anchor_index()
            self._remember_anchor(anchor if anchor.isValid() else current, current)

    def _select_data_rectangle(self, top: int, left: int, bottom: int, right: int, current: QModelIndex):
        """以物理列连续区间构建选区，跳过被筛选隐藏的列。"""
        model = self.model()
        if model is None:
            return
        selection = self.selectionModel()
        columns = [column for column in range(left, right + 1) if not self.isColumnHidden(column)]
        if top > bottom or not columns:
            selection.clear()
            return
        rectangle = QItemSelection()
        first = last = columns[0]
        for column in columns[1:]:
            if column != last + 1:
                rectangle.select(model.index(top, first), model.index(bottom, last))
                first = column
            last = column
        rectangle.select(model.index(top, first), model.index(bottom, last))
        selection.setCurrentIndex(current, QItemSelectionModel.SelectionFlag.NoUpdate)
        selection.select(rectangle, QItemSelectionModel.SelectionFlag.ClearAndSelect)

    def select_data_columns(self, first: int, last: int):
        """选择两端物理列之间的全部可见数据格，并更新导航锚点。"""
        model = self.model()
        if model is None:
            return
        row = max(_DATA_START, self.currentIndex().row())
        self.setFocus()
        self._select_data_rectangle(_DATA_START, min(first, last), model.rowCount() - 1, max(first, last), model.index(row, last))
        current = self.currentIndex()
        self._remember_anchor(current, current)

    def selectAll(self):
        """工作表全选只选可见数据，保留独立的整表交换功能。"""
        model = self.model()
        if model is None:
            return
        self.setFocus()
        visible = [column for column in range(model.columnCount()) if not self.isColumnHidden(column)]
        current = self.currentIndex()
        if visible and (not current.isValid() or current.row() < _DATA_START or self.isColumnHidden(current.column())):
            current = model.index(_DATA_START, visible[0])
        self._select_data_rectangle(_DATA_START, 0, model.rowCount() - 1, model.columnCount() - 1, current)
        current = self.currentIndex()
        self._remember_anchor(current, current)

    def _navigate_data(self, key: Qt.Key, extend: bool) -> bool:
        """处理 Excel 风格数据区跳转，连续扩选始终以原锚点为起点。"""
        model = self.model()
        if not isinstance(model, _TableModel):
            return False
        visible = [column for column in range(model.columnCount()) if not self.isColumnHidden(column)]
        if not visible or model.rowCount() <= _DATA_START:
            self.selectionModel().clear()
            return True
        current = self.currentIndex()
        row, column = current.row(), current.column()
        if key == Qt.Key.Key_Home:
            row, column = _DATA_START, visible[0]
        elif key == Qt.Key.Key_End:
            row, column = model.rowCount() - 1, visible[-1]
        elif not current.isValid() or row < _DATA_START or column not in visible:
            return False
        elif key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            step = -1 if key == Qt.Key.Key_Up else 1
            boundary = _DATA_START - 1 if step == -1 else model.rowCount()
            row = model.data_edge(row, column, vertical=True, candidates=range(row + step, boundary, step))
        else:
            position = visible.index(column)
            candidates = visible[:position][::-1] if key == Qt.Key.Key_Left else visible[position + 1:]
            column = model.data_edge(row, column, vertical=False, candidates=candidates)
        target = model.index(row, column)
        if extend:
            anchor = self._anchor_for(current)
            if not anchor.isValid() or self.isColumnHidden(anchor.column()):
                anchor = target
            elif anchor.row() < _DATA_START:
                anchor = model.index(_DATA_START, anchor.column())
            self._select_data_rectangle(min(anchor.row(), row), min(anchor.column(), column),
                                        max(anchor.row(), row), max(anchor.column(), column), target)
            self._remember_anchor(anchor, target)
        else:
            self.selectionModel().setCurrentIndex(target, QItemSelectionModel.SelectionFlag.ClearAndSelect)
            self._remember_anchor(target, target)
        self.scrollTo(target)
        return True

    def metadata_boundary(self) -> int:
        """返回当前最后一条可见元数据行的位置，供分隔线绘制。"""
        return _SOURCE_ROWS[0] - 1 if self.isRowHidden(_SOURCE_ROWS[0]) else _DATA_START - 1

    def paintEvent(self, event: QPaintEvent):
        super().paintEvent(event)
        model = self.model()
        if model is None or model.rowCount() < _DATA_START:
            return
        row = self.metadata_boundary()
        y = self.rowViewportPosition(row) + self.rowHeight(row) - 1
        painter = QPainter(self.viewport())
        header = self.horizontalHeader()
        if isinstance(header, _WorkbenchHeader) and isinstance(model, _TableModel):
            bottom = min(self.viewport().height(), self.rowViewportPosition(model.rowCount() - 1) + self.rowHeight(model.rowCount() - 1))
            for visual in range(max(0, header.visualIndexAt(0)), header.count()):
                column = header.logicalIndex(visual)
                if header.isSectionHidden(column):
                    continue
                x = self.columnViewportPosition(column)
                if x >= self.viewport().width():
                    break
                if x >= 0 and header.sample_boundary(column):
                    painter.fillRect(QRect(x, 0, 2, max(0, bottom)), QColor("#94a3b8"))
        if 0 <= y < self.viewport().height():
            painter.setPen(QPen(QColor("#64748b"), 2))
            painter.drawLine(0, y, self.viewport().width(), y)
        painter.end()

    def keyPressEvent(self, event: QKeyEvent):
        modifiers = event.modifiers()
        if (modifiers & Qt.KeyboardModifier.ControlModifier and not modifiers & (Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier)
                and event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Home, Qt.Key.Key_End)):
            if self._navigate_data(Qt.Key(event.key()), bool(modifiers & Qt.KeyboardModifier.ShiftModifier)):
                event.accept()
                return
        for key, command in ((QKeySequence.StandardKey.Copy, "copy"), (QKeySequence.StandardKey.Cut, "cut"),
                             (QKeySequence.StandardKey.Paste, "paste"), (QKeySequence.StandardKey.Undo, "undo"),
                             (QKeySequence.StandardKey.Redo, "redo"), (QKeySequence.StandardKey.Delete, "clear")):
            if event.matches(key):
                self.command.emit(command)
                return
        previous = self.currentIndex()
        anchor = self._anchor_for(previous) if modifiers & Qt.KeyboardModifier.ShiftModifier else QModelIndex()
        super().keyPressEvent(event)
        current = self.currentIndex()
        if (modifiers & Qt.KeyboardModifier.ShiftModifier
                and not modifiers & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier)
                and event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_Left, Qt.Key.Key_Right)
                and anchor.isValid() and current.isValid() and anchor.row() >= _DATA_START and current.row() >= _DATA_START):
            # Qt 的普通 Shift 扩选不能直接复用自定义跳转锚点，按同一矩形口径恢复选区。
            self._select_data_rectangle(min(anchor.row(), current.row()), min(anchor.column(), current.column()),
                                        max(anchor.row(), current.row()), max(anchor.column(), current.column()), current)
        if current != previous:
            self._remember_anchor(anchor if anchor.isValid() else current, current)


class _TableDelegate(QStyledItemDelegate):
    """绘制可见元数据分界和当前错误单元格。"""

    def __init__(self, table: QTableView, panel: "EditTablePanel"):
        super().__init__(table)
        self._panel = panel

    def createEditor(self, parent, option, index):
        editor = super().createEditor(parent, option, index)
        if isinstance(editor, QLineEdit):
            editor.textChanged.connect(self._panel._sync_actions)
        return editor

    def initStyleOption(self, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex):
        super().initStyleOption(option, index)
        if index.row() in (1, 2, *_SOURCE_ROWS):
            font = QFont(option.font)
            font.setPixelSize(13 if index.row() == 2 else 12)
            font.setWeight(QFont.Weight.DemiBold if index.row() == 2 else QFont.Weight.Medium)
            option.font = font
            option.fontMetrics = QFontMetrics(font)
            option.palette.setColor(QPalette.ColorRole.Text, QColor("#0f172a" if index.row() == 2 else "#475569"))
        model = self._panel.model
        if model is not None and index.row() in model.protected_rows:
            option.palette.setColor(QPalette.ColorRole.Text, QColor("#64748b"))
        if self._panel._error_cell == (index.row(), index.column()) and not option.state & QStyle.StateFlag.State_Selected:
            option.backgroundBrush = QBrush(QColor("#fef2f2"))

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex):
        marked = self._panel._error_cell == (index.row(), index.column())
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        if index.row() < _DATA_START or (marked and not selected):
            # 样式表的交替底色会覆盖 BackgroundRole，元数据和错误格需要显式绘制。
            styled = QStyleOptionViewItem(option)
            self.initStyleOption(styled, index)
            painter.save()
            painter.fillRect(styled.rect, QColor("#1e40af") if selected else styled.backgroundBrush)
            painter.setFont(styled.font)
            painter.setPen(QColor("#ffffff") if selected else QColor("#64748b") if index.row() in _SOURCE_ROWS else styled.palette.color(QPalette.ColorRole.Text))
            text_rect = styled.rect.adjusted(8, 0, -8, 0)
            text = painter.fontMetrics().elidedText(styled.text, Qt.TextElideMode.ElideRight, text_rect.width())
            painter.drawText(text_rect, styled.displayAlignment, text)
            painter.restore()
        else:
            super().paint(painter, option, index)
        if marked:
            painter.save()
            painter.setPen(QPen(QColor("#9f2d20"), 2))
            painter.drawRect(option.rect.adjusted(1, 1, -1, -1))
            painter.restore()


class _CellEntry(QLineEdit):
    cancel_requested = Signal()
    command = Signal(str)

    def keyPressEvent(self, event: QKeyEvent):
        if event.key() == Qt.Key.Key_Escape:
            self.cancel_requested.emit()
            event.accept()
            return
        for key, command in ((QKeySequence.StandardKey.Undo, "undo"), (QKeySequence.StandardKey.Redo, "redo")):
            if event.matches(key):
                self.command.emit(command)
                event.accept()
                return
        super().keyPressEvent(event)


class EditTablePanel(QFrame):
    """只读投影与完整编辑表共用的工作表控件。

    筛选映射到可见物理列，局部编辑及剪贴板操作保留隐藏列。数据行及来源位置一基显示，
    数值编辑、内部定位和整表编码使用原值。局部撤销栈只属于本次表格编辑。
    """

    external_finish_requested = Signal(str)
    copy_table_requested = Signal()
    edit_state_changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("editTablePanel")
        self.setProperty("role", "section")
        self.model: EditTableModel | None = None
        self._preview_model: ReadOnlyTableModel | None = None
        self._column_visibility: dict[int, bool] = {}
        self._column_widths: dict[int, int] = {}
        self._intentional_empty = False
        self._saved_column_ids: tuple[int, ...] | None = None
        self._saved_current_id: int | None = None
        self._resetting = False
        self._saved_selection: tuple[int, int, int, int] | None = None
        self._saved_current: Cell | None = None
        self._error_cell: Cell | None = None
        self._external_submission = False
        self._entry_index = QPersistentModelIndex()
        self._entry_dirty = False
        self._last_pending = False
        self.table = _EditView()
        self.table.setObjectName("dataPreviewTable")
        self._header = _WorkbenchHeader(self.table)
        self.table.setHorizontalHeader(self._header)
        self._header.data_columns_requested.connect(self.table.select_data_columns)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ContiguousSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(False)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setResizeContentsPrecision(128)
        self.table.horizontalHeader().setDefaultSectionSize(156)
        self.table.verticalHeader().setDefaultSectionSize(30)
        self.table.setAccessibleName(ui_text("editdataset.table"))
        self.table.setItemDelegate(_TableDelegate(self.table, self))
        entry_bar = QFrame()
        entry_bar.setObjectName("editTableEntry")
        self._coordinate = make_label("", "status")
        self._coordinate.setObjectName("editTableCoordinate")
        self._coordinate.setMinimumWidth(112)
        self._cell_entry = _CellEntry()
        self._cell_entry.setObjectName("editTableCellEntry")
        self._cell_entry.setAccessibleName(ui_text("editdataset.table_current_cell"))
        self._cell_entry.setReadOnly(True)
        self._cell_entry.textChanged.connect(self._entry_changed)
        self._cell_entry.editingFinished.connect(self._commit_entry)
        self._cell_entry.returnPressed.connect(self._accept_entry)
        self._cell_entry.cancel_requested.connect(self._cancel_entry)
        self._cell_entry.command.connect(self._command)
        entry_layout = QHBoxLayout(entry_bar)
        entry_layout.setContentsMargins(8, 3, 8, 3)
        entry_layout.setSpacing(8)
        entry_layout.addWidget(self._coordinate)
        entry_layout.addWidget(self._cell_entry, 1)
        self._status = QFrame()
        self._status.setObjectName("editTableStatus")
        self._message = make_label("", "status")
        self._message.setWordWrap(True)
        self._selection_info = make_label("", "status")
        status_layout = QHBoxLayout(self._status)
        status_layout.setContentsMargins(8, 5, 8, 5)
        status_layout.setSpacing(8)
        status_layout.addWidget(self._message, 1)
        status_layout.addWidget(self._selection_info)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self._filters = QWidget()
        self._sample_filter = _CheckFilterButton[int](
            ui_text("data_preview.all_samples"), "data_preview.filter_none_samples", ui_text("common.sample"), count_only=True)
        self._channel_filter = _CheckFilterButton[int](
            ui_text("data_preview.all_channels"), "data_preview.filter_none_channels", ui_text("common.channel"), count_only=True)
        filter_layout = QHBoxLayout(self._filters)
        filter_layout.setContentsMargins(8, 4, 8, 4)
        filter_layout.setSpacing(8)
        for key, field in (("common.sample", self._sample_filter), ("common.channel", self._channel_filter)):
            filter_layout.addWidget(make_label(ui_text(key), "label"))
            filter_layout.addWidget(field, 1)
            field.selection_changed.connect(self._apply_filters)
        self._show_sources = QCheckBox(ui_text("editdataset.table_show_sources"))
        self._show_sources.toggled.connect(self._apply_source_visibility)
        filter_layout.addWidget(self._show_sources)
        self._actions: dict[str, QAction] = {}
        for command in ("copy", "cut", "paste", "clear", "undo", "redo", "insert_rows", "insert_rows_below",
                        "delete_rows", "clear_rows", "copy_row", "insert_columns", "insert_columns_right",
                        "delete_columns", "copy_column", "fit_column", "fit_all", "copy_table", "paste_table"):
            key = "editdataset.workbench_paste_table" if command == "paste_table" else f"editdataset.table_{command}"
            action = QAction(ui_text(key), self)
            action.setObjectName(command)
            action.triggered.connect(lambda checked=False, name=command: self._command(name))
            self._actions[command] = action
        for command, key in (("copy", QKeySequence.StandardKey.Copy), ("cut", QKeySequence.StandardKey.Cut),
                             ("paste", QKeySequence.StandardKey.Paste), ("clear", QKeySequence.StandardKey.Delete),
                             ("undo", QKeySequence.StandardKey.Undo), ("redo", QKeySequence.StandardKey.Redo)):
            action = self._actions[command]
            action.setShortcuts(QKeySequence.keyBindings(key))
            action.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
            action.setShortcutVisibleInContextMenu(True)

        self._toolbar = toolbar = QToolBar(self)
        toolbar.setObjectName("editTableToolbar")
        toolbar.setMovable(False)
        toolbar.setFloatable(False)
        toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        toolbar.addAction(self._actions["undo"])
        toolbar.addAction(self._actions["redo"])
        toolbar.addSeparator()
        self._menu_buttons: dict[str, QToolButton] = {}
        for name, commands in (("rows", ("insert_rows", "insert_rows_below", "delete_rows", "clear_rows")),
                               ("columns", ("insert_columns", "insert_columns_right", "delete_columns", "fit_all"))):
            button = QToolButton(toolbar)
            button.setProperty("role", "tableMenu")
            button.setText(ui_text(f"editdataset.table_{name}"))
            button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            button.setMenu(self._menu((commands,)))
            toolbar.addWidget(button)
            self._menu_buttons[name] = button
        self._context_toolbar = ContextToolbar(self)
        self._filter_tab = self._context_toolbar.add_page(ui_text("editdataset.workbench_filter"), self._filters)
        self._context_toolbar.add_page(ui_text("editdataset.workbench_edit"), toolbar)
        self._table_actions = QToolBar()
        self._table_actions.setObjectName("contextTableActions")
        self._table_actions.setMovable(False)
        self._table_actions.setFloatable(False)
        self._table_actions.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self._table_actions.addAction(self._actions["copy_table"])
        self._table_actions.addAction(self._actions["paste_table"])
        whole = QToolButton(self._table_actions)
        whole.setProperty("role", "tableMenu")
        whole.setText(ui_text("editdataset.workbench_whole_table"))
        whole.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        whole.setMenu(self._menu((("copy_table", "paste_table"),)))
        self._whole_action = self._table_actions.addWidget(whole)
        self._whole_action.setVisible(False)
        self._context_toolbar.action_layout.addWidget(self._table_actions)
        layout.addWidget(self._context_toolbar)
        self._actions["copy_table"].setToolTip(ui_text("editdataset.workbench_copy_hint"))
        self._actions["paste_table"].setToolTip(ui_text("editdataset.table_paste_table_hint"))
        layout.addWidget(entry_bar)
        layout.addWidget(self.table, 1)
        layout.addWidget(self._status)
        self.table.command.connect(self._command)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._open_cell_menu)
        for axis, header in ((0, self.table.verticalHeader()), (1, self.table.horizontalHeader())):
            header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            header.customContextMenuRequested.connect(lambda point, axis=axis: self._open_header_menu(axis, point))
        self.table.horizontalHeader().sectionHandleDoubleClicked.connect(self._fit_column)
        QApplication.clipboard().dataChanged.connect(self._sync_actions)
        self._sync_actions()

    @property
    def _active_model(self) -> _TableModel | None:
        return self.model if self.model is not None else self._preview_model

    def _install_model(self, model: _TableModel, *, preserve: bool,
                       selected_samples: list[int] | None = None, selected_channels: list[int] | None = None):
        previous = self._active_model
        intentional_empty = self._intentional_empty
        same_columns = (preserve and previous is not None
                        and previous.columnCount() == model.columnCount()
                        and all(previous.text(0, c) == model.text(0, c) and previous.channel(c) == model.channel(c)
                                for c in range(model.columnCount())))
        previous_visible = self._visible_columns(0, previous.columnCount() - 1) if same_columns and previous is not None else []
        widths = ([self.table.columnWidth(column) for column in range(previous.columnCount())]
                  if preserve and previous is not None else [])
        scroll = (self.table.horizontalScrollBar().value(), self.table.verticalScrollBar().value())
        if preserve and previous is not None:
            self._capture_selection()
        else:
            self._resetting = True
            self._saved_selection = None
            self._saved_current = None
        # 新模型的列标识属于新的编辑会话，跨换模以物理位置恢复。
        self._saved_column_ids = None
        self._saved_current_id = None
        self._column_visibility.clear()
        self._column_widths.clear()
        self._entry_index = QPersistentModelIndex()
        self._entry_dirty = False
        self.model = model if isinstance(model, EditTableModel) else None
        self._preview_model = model if isinstance(model, ReadOnlyTableModel) else None
        self.table.setModel(model)
        self._fit_workbench_headers()
        if previous is not None:
            previous.deleteLater()
        if isinstance(model, EditTableModel):
            model.undo_stack.canUndoChanged.connect(self._sync_actions)
            model.undo_stack.canRedoChanged.connect(self._sync_actions)
            model.modelAboutToBeReset.connect(self._capture_selection)
            model.modelReset.connect(self._restore_selection)
            model.cells_changed.connect(self._cells_updated)
        self.table.selectionModel().selectionChanged.connect(self._selection_updated)
        self.table.selectionModel().currentChanged.connect(self._current_changed)
        if not preserve:
            self._show_sources.setChecked(False)
        self._apply_source_visibility()
        for column in range(model.columnCount()):
            self.table.setColumnHidden(column, False)
            if column < len(widths) and widths[column] > 0:
                self.table.setColumnWidth(column, widths[column])
        self._filters.setEnabled(True)
        recovered = False
        self._refresh_filter_options(reset=not preserve, selected_samples=selected_samples,
                                     selected_channels=selected_channels)
        if same_columns and selected_samples is None and selected_channels is None:
            self._show_columns(previous_visible)
        else:
            self._apply_filters()
            if (preserve and previous is not None and not intentional_empty and selected_samples is None
                    and selected_channels is None and model.columnCount()
                    and not self._visible_columns(0, model.columnCount() - 1)):
                self._refresh_filter_options(reset=True)
                self._show_columns(list(range(model.columnCount())))
                recovered = True
        if preserve and self._saved_selection is not None:
            self._restore_selection()
            self.table.horizontalScrollBar().setValue(scroll[0])
            self.table.verticalScrollBar().setValue(scroll[1])
        else:
            visible = self._visible_columns(0, model.columnCount() - 1)
            first = model.index(_DATA_START, visible[0]) if visible and model.rowCount() > _DATA_START else QModelIndex()
            self.table.setCurrentIndex(first)
            self._resetting = False
        self._clear_error()
        if recovered:
            self._set_status(ui_text("editdataset.workbench_filter_reset"))
        self._sync_entry()
        self._selection_updated()

    def set_preview(self, values: WorkbenchTableValues | None, *, reset: bool = False,
                    selected_samples: list[int] | None = None, selected_channels: list[int] | None = None):
        """仅回填轻量投影，在同一视图中按需读取原值。"""
        self._sync_toolbar_layout()
        if values is None:
            self.clear_table()
            return
        self._install_model(ReadOnlyTableModel(values, self.table), preserve=not reset,
                            selected_samples=selected_samples, selected_channels=selected_channels)

    def set_mode_buttons(self, processing: QPushButton, unlock: QPushButton, lock: QPushButton):
        """在常驻操作栏放置由外层窗口管理的三个模式按钮。"""
        for index, button in enumerate((processing, unlock, lock)):
            button.setProperty("role", "contextAction")
            button.setProperty("variant", None)
            self._context_toolbar.action_layout.insertWidget(index, button)
            button.style().unpolish(button)
            button.style().polish(button)
        width = max(unlock.sizeHint().width(), lock.sizeHint().width())
        unlock.setMinimumWidth(width)
        lock.setMinimumWidth(width)

    def select_context(self, *, editing: bool):
        """工作台首次打开或进入编辑期时选择对应页。"""
        self._context_toolbar.select(int(editing))

    def _fit_workbench_headers(self):
        model = self._active_model
        if model is not None:
            self._header.fit_numbers(model)
            for row in range(min(_DATA_START, model.rowCount())):
                self.table.setRowHeight(row, 26)

    def _refresh_filter_options(self, *, reset: bool = False, selected_samples: list[int] | None = None,
                                selected_channels: list[int] | None = None):
        model = self._active_model
        if model is None:
            return
        samples: dict[int, BadgeLabel] = {}
        channel_titles: dict[int, dict[str, list[int]]] = {}
        for column in range(model.columnCount()):
            channel = model.channel(column)
            if channel is None:
                continue
            sample = int(model.text(0, column))
            samples.setdefault(sample, BadgeLabel(str(sample), model.text(1, column)))
            channel_titles.setdefault(channel, {}).setdefault(model.text(2, column), []).append(sample)
        titles: list[ChannelTitlesItem] = []
        for channel, variants in channel_titles.items():
            covered = {sample for ids in variants.values() for sample in ids}
            titles.append({"id": channel, "titles": list(variants.items()),
                           "missing": [sample for sample in samples if sample not in covered]})
        channels = channel_title_badges(titles)
        with QSignalBlocker(self._sample_filter), QSignalBlocker(self._channel_filter):
            self._sample_filter.set_options(samples, reset=reset)
            self._channel_filter.set_options(channels, reset=reset)
            if selected_samples is not None:
                self._sample_filter.set_selected(selected_samples)
            if selected_channels is not None:
                self._channel_filter.set_selected(selected_channels)

    def copy_completed(self):
        """整表复制完成后的原始来源编码提示。"""
        self._set_status(ui_text("editdataset.workbench_copied"))

    def resizeEvent(self, event: QResizeEvent):
        super().resizeEvent(event)
        self._sync_toolbar_layout()

    def _sync_toolbar_layout(self):
        """窄工作表将整表操作收进菜单，避免处理区展开时操作被裁切。"""
        compact = self.width() < 720
        direct = self._actions["copy_table"] in self._table_actions.actions()
        if compact == direct:
            for command in ("copy_table", "paste_table"):
                action = self._actions[command]
                if compact:
                    self._table_actions.removeAction(action)
                else:
                    self._table_actions.addAction(action)
        self._whole_action.setVisible(compact)

    def _apply_filters(self):
        model = self._active_model
        if model is None:
            return
        if not self._resetting:
            self.commit_editor()
        samples = self._sample_filter.selected()
        channels = self._channel_filter.selected()
        visible = [column for column in range(model.columnCount())
                   if model.channel(column) in channels and int(model.text(0, column)) in samples]
        self._intentional_empty = not visible and bool(model.columnCount())
        self._show_columns(visible)

    def _show_columns(self, visible: list[int]):
        model = self._active_model
        if model is None:
            return
        visible_set = set(visible)
        for column in range(model.columnCount()):
            self.table.setColumnHidden(column, column not in visible_set)
        if isinstance(model, EditTableModel):
            self._column_visibility.update({id_: column in visible_set for column, id_ in enumerate(model.column_ids)})
        if visible:
            self._intentional_empty = False
        current = self.table.currentIndex()
        if current.isValid() and self.table.isColumnHidden(current.column()):
            self.table.clearSelection()
            self.table.setCurrentIndex(model.index(current.row(), visible[0]) if visible else QModelIndex())
        elif not current.isValid():
            if visible and model.rowCount() > _DATA_START:
                self.table.setCurrentIndex(model.index(_DATA_START, visible[0]))
        elif self.table.selectionModel().hasSelection():
            top, left, bottom, right = self._bounds()
            if top >= _DATA_START:
                self.table._select_data_rectangle(top, left, bottom, right, current)
        self._sync_entry()
        self._selection_updated()

    def set_table(self, table: TableData, *, table_type: EditTableType = "output"):
        """用完整表格进入可写状态，尽可能保留筛选、来源行、列宽与选区。"""
        self._install_model(EditTableModel(table, self.table, table_type=table_type), preserve=True)

    def clear_table(self):
        """释放当前模型，清空筛选、列宽记忆及错误定位。"""
        self._entry_index = QPersistentModelIndex()
        self._entry_dirty = False
        previous = self._active_model
        if previous is not None:
            self.model = None
            self._preview_model = None
            self.table.setModel(None)
            previous.deleteLater()
        self._filters.setEnabled(False)
        self._column_visibility.clear()
        self._column_widths.clear()
        self._intentional_empty = False
        with QSignalBlocker(self._sample_filter), QSignalBlocker(self._channel_filter):
            self._sample_filter.set_options({}, reset=True)
            self._channel_filter.set_options({}, reset=True)
        self._clear_error()
        self._sync_entry()
        self._selection_updated()

    def _menu(self, groups: tuple[tuple[str, ...], ...]) -> QMenu:
        menu = QMenu(self)
        menu.setToolTipsVisible(True)
        for group in groups:
            if not menu.isEmpty():
                menu.addSeparator()
            for command in group:
                menu.addAction(self._actions[command])
        return menu

    def _apply_source_visibility(self):
        model = self._active_model
        if model is None:
            return
        for row in _SOURCE_ROWS:
            self.table.setRowHidden(row, not self._show_sources.isChecked())
        index = self.table.currentIndex()
        if index.isValid() and self.table.isRowHidden(index.row()):
            row = _DATA_START if model.rowCount() > _DATA_START else _SOURCE_ROWS[0] - 1
            self.table.setCurrentIndex(model.index(row, index.column()))
        self.table.viewport().update()
        self._selection_updated()

    def _capture_selection(self):
        self._resetting = True
        self._saved_selection = self._bounds()
        index = self.table.currentIndex()
        self._saved_current = (index.row(), index.column()) if index.isValid() else None
        if self.model is not None:
            ids = self.model.column_ids
            _, left, _, right = self._saved_selection
            self._saved_column_ids = tuple(ids[column] for column in self._visible_columns(left, min(right, len(ids) - 1)))
            self._saved_current_id = ids[index.column()] if index.isValid() else None
            self._column_widths.update({id_: self.table.columnWidth(column) for column, id_ in enumerate(ids)
                                        if not self.table.isColumnHidden(column)})
        else:
            self._saved_column_ids = None
            self._saved_current_id = None

    def _restore_selection(self):
        model = self._active_model
        if model is None:
            return
        self._fit_workbench_headers()
        self._apply_source_visibility()
        recovered = False
        if isinstance(model, EditTableModel) and self._saved_column_ids is not None:
            self._refresh_filter_options()
            visible = [column for column, id_ in enumerate(model.column_ids) if self._column_visibility.get(id_, True)]
            if not visible and model.columnCount() and not self._intentional_empty:
                self._refresh_filter_options(reset=True)
                visible = list(range(model.columnCount()))
                recovered = True
            self._show_columns(visible)
            for column in visible:
                if width := self._column_widths.get(model.column_ids[column]):
                    self.table.setColumnWidth(column, width)
        empty_data_selection = (model.rowCount() == _DATA_START and self._saved_selection is not None
                                and self._saved_selection[0] >= _DATA_START)
        visible_columns = self._visible_columns(0, model.columnCount() - 1)
        if visible_columns and self._saved_selection is not None and not empty_data_selection:
            top, left, bottom, right = self._saved_selection
            top, bottom = (min(row, model.rowCount() - 1) for row in (top, bottom))
            left, right = (min(column, model.columnCount() - 1) for column in (left, right))
            selected_columns = self._visible_columns(left, right)
            if isinstance(model, EditTableModel) and self._saved_column_ids is not None:
                selected_ids = set(self._saved_column_ids)
                surviving = [column for column in visible_columns if model.column_ids[column] in selected_ids]
                if surviving:
                    selected_columns = surviving
            if not selected_columns:
                selected_columns = visible_columns[:1]
            left, right = selected_columns[0], selected_columns[-1]
            rows = self._visible_rows(top, bottom)
            if not rows:
                rows = [_SOURCE_ROWS[0] - 1]
            row, column = self._saved_current or (rows[0], left)
            if isinstance(model, EditTableModel) and self._saved_current_id is not None and self._saved_current_id in model.column_ids:
                column = model.column_ids.index(self._saved_current_id)
            row = min(max(row, rows[0]), rows[-1])
            if self.table.isRowHidden(row):
                row = rows[0]
            column = min(selected_columns, key=lambda item: abs(item - column))
            index = model.index(row, column)
            if rows[0] >= _DATA_START:
                self.table._select_data_rectangle(rows[0], left, rows[-1], right, index)
            else:
                selection = self.table.selectionModel()
                selection.select(QItemSelection(model.index(rows[0], left), model.index(rows[-1], right)),
                                 QItemSelectionModel.SelectionFlag.ClearAndSelect)
                selection.setCurrentIndex(index, QItemSelectionModel.SelectionFlag.NoUpdate)
            self.table.scrollTo(index)
        else:
            self.table.selectionModel().clear()
        self._resetting = False
        self._clear_error()
        if recovered:
            self._set_status(ui_text("editdataset.workbench_filter_reset"))
        self._sync_entry()
        self._selection_updated()

    def _visible_rows(self, top: int, bottom: int) -> list[int]:
        return [row for row in range(top, bottom + 1) if self._show_sources.isChecked() or row not in _SOURCE_ROWS]

    def _visible_columns(self, left: int, right: int) -> list[int]:
        model = self._active_model
        if model is None:
            return []
        return [column for column in range(max(0, left), min(right + 1, model.columnCount()))
                if not self.table.isColumnHidden(column)]

    def visible_columns(self) -> list[int] | None:
        """返回实际可见物理列，全部可见时返回 None。"""
        model = self._active_model
        if model is None:
            return None
        visible = self._visible_columns(0, model.columnCount() - 1)
        return visible if len(visible) != model.columnCount() else None

    def _selection_updated(self, *_):
        if self._resetting:
            return
        self._header.viewport().update()
        model = self._active_model
        if model is None:
            self._selection_info.clear()
        else:
            top, left, bottom, right = self._bounds()
            row_count = bottom - top + 1 - sum(top <= row <= bottom for row in _SOURCE_ROWS if self.table.isRowHidden(row))
            column_count = len(self._visible_columns(left, right))
            if model.columnCount() and row_count * column_count > 1:
                self._selection_info.setText(ui_text("editdataset.table_selection", rows=row_count, columns=column_count))
            else:
                visible = len(self._visible_columns(0, model.columnCount() - 1))
                if visible != model.columnCount():
                    self._selection_info.setText(ui_text("editdataset.workbench_table_size", rows=model.rowCount() - _DATA_START,
                                                         visible=visible, total=model.columnCount()))
                else:
                    self._selection_info.setText(ui_text("editdataset.table_size", rows=model.rowCount() - _DATA_START,
                                                         columns=visible))
        self._sync_actions()

    def _set_status(self, text: str, *, error: bool = False):
        self._message.setText(text)
        level = "error" if error else "normal"
        if self._status.property("level") != level:
            self._status.setProperty("level", level)
            for widget in (self._status, self._message, self._selection_info):
                style = widget.style()
                style.unpolish(widget)
                style.polish(widget)

    def _normal_status(self):
        if self._active_model is None:
            key = "data_preview.choose_dataset"
        else:
            key = "editdataset.workbench_readonly" if self._preview_model is not None else "editdataset.workbench_editing"
        self._set_status(ui_text(key))

    def _clear_error(self):
        self._error_cell = None
        self.table.viewport().update()
        self._normal_status()

    def _position_text(self, row: int, column: int) -> str:
        if row < _DATA_START:
            label = ui_text(f"editdataset.header_{_HEADERS[row]}")
            return ui_text("editdataset.table_position_meta", label=label, column=column + 1)
        return ui_text("editdataset.table_position_data", row=row - _DATA_START + 1, column=column + 1)

    def _sync_entry(self):
        model = self._active_model
        index = self.table.currentIndex()
        self._entry_index = QPersistentModelIndex(index)
        self._entry_dirty = False
        self._cell_entry.setToolTip("")
        valid = model is not None and index.isValid()
        with QSignalBlocker(self._cell_entry):
            if valid and model is not None:
                self._coordinate.setText(self._position_text(index.row(), index.column()))
                self._cell_entry.setText(model.display_text(index.row(), index.column()) if index.row() in _SOURCE_ROWS
                                         else model.text(index.row(), index.column()))
                self._cell_entry.setReadOnly(not bool(model.flags(index) & Qt.ItemFlag.ItemIsEditable))
                if self.model is not None and index.row() in self.model.protected_rows:
                    key = "editdataset.table_protected" if self.model.allows_column_edits else "editdataset.table_structure_protected"
                    self._cell_entry.setToolTip(ui_text(key))
            else:
                self._coordinate.setText(ui_text("editdataset.table_empty"))
                self._cell_entry.clear()
                self._cell_entry.setReadOnly(True)

    def _entry_changed(self):
        self._entry_dirty = not self._cell_entry.isReadOnly()
        self._sync_actions()

    def _commit_entry(self):
        if not self._entry_dirty:
            return
        self._entry_dirty = False
        if self.model is not None and self._entry_index.isValid() and self._entry_index.model() is self.model:
            index = self.model.index(self._entry_index.row(), self._entry_index.column())
            self.model.setData(index, self._cell_entry.text())
        self._sync_actions()

    def _cancel_entry(self):
        self._sync_entry()
        self._sync_actions()

    def _accept_entry(self):
        self._commit_entry()
        model = self.model
        index = self.table.currentIndex()
        if model is None or not index.isValid() or self._cell_entry.isReadOnly():
            return
        for row in range(index.row() + 1, model.rowCount()):
            target = model.index(row, index.column())
            if not self.table.isRowHidden(row) and model.flags(target) & Qt.ItemFlag.ItemIsEditable:
                self.table.setCurrentIndex(target)
                self.table.scrollTo(target)
                break

    def _current_changed(self, *_):
        if not self._resetting:
            self._commit_entry()
            self._sync_entry()
            self._selection_updated()

    def _cells_updated(self, changes: dict[Cell, str | None]):
        if any(row < _SOURCE_ROWS[0] for row, _ in changes):
            # 修改元数据仅更新候选，保持眼前物理列，等用户主动调整筛选再匹配。
            self._refresh_filter_options()
            self._fit_workbench_headers()
            self.table.viewport().update()
        if self._error_cell is None or self._error_cell in changes:
            self._clear_error()
        index = self.table.currentIndex()
        if not self._entry_dirty and index.isValid() and (index.row(), index.column()) in changes:
            self._sync_entry()
        self._sync_actions()

    def commit_editor(self):
        """读取当前正在编辑的单元格，提交文本后再判断或导出整表。"""
        editor = self.table.indexWidget(self.table.currentIndex())
        if isinstance(editor, QLineEdit) and not editor.isHidden():
            self.table.commitData(editor)
            self.table.closeEditor(editor, QAbstractItemDelegate.EndEditHint.NoHint)
        self._commit_entry()

    def has_pending_changes(self) -> bool:
        """判断本轮编辑是否有改动，含尚未提交的当前格输入。"""
        model = self.model
        if model is None:
            return False
        if model.changed():
            return True
        if self._entry_dirty and self._entry_index.isValid():
            return self._cell_entry.text() != model.text(self._entry_index.row(), self._entry_index.column())
        current = self.table.currentIndex()
        editor = self.table.indexWidget(current)
        return bool(current.isValid() and isinstance(editor, QLineEdit) and not editor.isHidden()
                    and editor.text() != model.text(current.row(), current.column()))

    def set_error(self, error: EditTableErrorValues):
        """显示校验错误，并在有效的内部表格坐标处定位和高亮。

        必要时展开隐藏来源行或错误列。外部整表提交的坐标仅用于状态提示，
        因该表格尚未安装到当前模型。
        """
        self._error_cell = None
        field = error["field"]
        row = _HEADERS.index(field) if field in _HEADERS else (
            error["row"] + _DATA_START if error["row"] is not None else -1)
        column = error["column"]
        if self._external_submission:
            message = error["message"]
            if row >= 0 and column is not None:
                message = ui_text("editdataset.table_external_error_at", position=self._position_text(row, column), error=message)
            elif error["row"] is not None:
                position = ui_text("editdataset.table_position_row", row=error["row"] + 1)
                message = ui_text("editdataset.table_external_error_at", position=position, error=message)
            elif column is not None:
                position = ui_text("editdataset.table_position_column", column=column + 1)
                message = ui_text("editdataset.table_external_error_at", position=position, error=message)
            else:
                message = ui_text("editdataset.table_external_error", error=message)
            self._set_status(message, error=True)
        else:
            if (model := self._active_model) is not None and (row >= 0 or column is not None):
                if row in _SOURCE_ROWS:
                    self._show_sources.setChecked(True)
                visible = self._visible_columns(0, model.columnCount() - 1)
                if column is not None and 0 <= column < model.columnCount() and column not in visible:
                    self._show_columns(sorted(set(visible) | {column}))
                elif column is None and not visible and model.columnCount():
                    self._show_columns([0])
                    visible = [0]
                target_row = row if row >= 0 else min(_DATA_START, model.rowCount() - 1)
                target_column = column if column is not None else visible[0] if visible else -1
                index = model.index(target_row, target_column)
                if index.isValid():
                    if column is not None and row >= 0:
                        self._error_cell = (row, column)
                    self.table.setCurrentIndex(index)
                    self.table.scrollTo(index)
            self._set_status(error["message"], error=True)
        self.table.viewport().update()

    def _bounds(self) -> tuple[int, int, int, int]:
        selection = self.table.selectionModel().selection()
        if selection.count():
            ranges = [selection.at(index) for index in range(selection.count())]
            return min(r.top() for r in ranges), min(r.left() for r in ranges), max(r.bottom() for r in ranges), max(r.right() for r in ranges)
        index = self.table.currentIndex()
        if not index.isValid():
            return _DATA_START, 0, _DATA_START, 0
        return index.row(), index.column(), index.row(), index.column()

    def _sync_actions(self):
        pending = self.has_pending_changes()
        if pending != self._last_pending:
            self._last_pending = pending
            self.edit_state_changed.emit()
        model = self._active_model
        if model is None:
            self._filter_tab.setText(ui_text("editdataset.workbench_filter"))
            for action in self._actions.values():
                action.setEnabled(False)
            for button in self._menu_buttons.values():
                button.setEnabled(False)
            self._show_sources.setEnabled(False)
            self._whole_action.setEnabled(False)
            return
        self._show_sources.setEnabled(True)
        self._whole_action.setEnabled(True)
        structure_protected = isinstance(model, EditTableModel) and not model.allows_column_edits
        hint = ui_text("editdataset.table_structure_protected") if structure_protected else ""
        self._menu_buttons["columns"].setToolTip(hint)
        for command in ("insert_columns", "insert_columns_right", "delete_columns"):
            self._actions[command].setToolTip(hint)
        top, left, bottom, right = self._bounds()
        visible_count = len(self._visible_columns(0, model.columnCount() - 1))
        title = (ui_text("editdataset.workbench_filter_active", visible=visible_count, total=model.columnCount())
                 if visible_count < model.columnCount() else ui_text("editdataset.workbench_filter"))
        if self._filter_tab.text() != title:
            self._filter_tab.setText(title)
        has_cells = bool(self._visible_columns(left, right) and
                         (self.table.currentIndex().isValid() or self.table.selectionModel().hasSelection()))
        if isinstance(model, ReadOnlyTableModel):
            enabled = {"copy", "copy_row", "copy_column", "fit_column"} if has_cells else set()
            enabled.add("copy_table")
            if visible_count:
                enabled.add("fit_all")
            for command, action in self._actions.items():
                action.setEnabled(command in enabled)
            self._menu_buttons["rows"].setEnabled(False)
            self._menu_buttons["columns"].setEnabled(bool(visible_count))
            return
        assert isinstance(model, EditTableModel)
        for button in self._menu_buttons.values():
            button.setEnabled(True)
        self._menu_buttons["columns"].setEnabled(model.allows_column_edits or bool(visible_count))
        hidden = visible_count < model.columnCount()
        for command in ("insert_rows", "insert_rows_below", "delete_rows"):
            label = ui_text(f"editdataset.table_{command}")
            self._actions[command].setText(ui_text("editdataset.workbench_hidden_rows", action=label) if hidden else label)
        protected = any(top <= row <= bottom and not self.table.isRowHidden(row) for row in model.protected_rows)
        data_selection = has_cells and top >= _DATA_START
        empty = not model.columnCount() or model.rowCount() == _DATA_START
        mime = QApplication.clipboard().mimeData()
        has_text = mime is not None and mime.hasText()
        options = {
            "undo": self._entry_dirty or model.undo_stack.canUndo(), "redo": not self._entry_dirty and model.undo_stack.canRedo(),
            "copy": has_cells, "cut": has_cells and not protected, "clear": has_cells and not protected,
            "paste": has_text and not protected and (has_cells or empty and (bool(visible_count) or not model.columnCount())),
            "copy_table": True, "paste_table": has_text,
            "insert_rows": data_selection or empty, "insert_rows_below": data_selection or empty,
            "delete_rows": data_selection, "clear_rows": data_selection, "copy_row": has_cells,
            "insert_columns": model.allows_column_edits, "insert_columns_right": model.allows_column_edits,
            "delete_columns": has_cells and model.allows_column_edits,
            "copy_column": has_cells, "fit_column": has_cells, "fit_all": bool(visible_count),
        }
        for command, action in self._actions.items():
            action.setEnabled(options[command])

    def _cell_menu(self, point: QPoint) -> QMenu:
        model = self._active_model
        if model is None:
            return self._menu(())
        index = self.table.indexAt(point)
        if not index.isValid():
            if not model.columnCount() or model.rowCount() == _DATA_START:
                self.table.selectionModel().clear()
                self._sync_actions()
                return self._menu((("paste", "paste_table"), ("insert_rows", "insert_columns"), ("undo", "redo")))
            return self._menu(())
        selection = self.table.selectionModel()
        flag = QItemSelectionModel.SelectionFlag.NoUpdate if selection.isSelected(index) else QItemSelectionModel.SelectionFlag.ClearAndSelect
        selection.setCurrentIndex(index, flag)
        self._sync_actions()
        return self._menu((("copy", "cut", "paste", "clear"), ("insert_rows", "insert_rows_below", "delete_rows"),
                           ("insert_columns", "insert_columns_right", "delete_columns")))

    def _header_menu(self, axis: int, point: QPoint) -> QMenu:
        model = self._active_model
        if model is None:
            return self._menu(())
        header = self.table.verticalHeader() if axis == 0 else self.table.horizontalHeader()
        section = header.logicalIndexAt(point)
        if section < 0 or not model.columnCount():
            return self._cell_menu(QPoint(-1, -1))
        selection = self.table.selectionModel()
        if axis == 0:
            visible = self._visible_columns(0, model.columnCount() - 1)
            if not visible:
                return self._menu(())
            index = model.index(section, visible[0])
            already = selection.isRowSelected(section, _ROOT)
            flag = QItemSelectionModel.SelectionFlag.Rows
            groups = (("copy_row",),) if section < _DATA_START else (
                ("insert_rows", "insert_rows_below", "delete_rows", "clear_rows"), ("copy_row",))
        else:
            row = _DATA_START if model.rowCount() > _DATA_START else 0
            index = model.index(row, section)
            already = selection.isColumnSelected(section, _ROOT) or self._header.data_column_selected(section)
            flag = QItemSelectionModel.SelectionFlag.Columns
            groups = (("insert_columns", "insert_columns_right", "delete_columns"), ("copy_column",), ("fit_column", "fit_all"))
        if not already:
            if axis == 1 and model.rowCount() > _DATA_START:
                self.table.select_data_columns(section, section)
            else:
                selection.select(index, QItemSelectionModel.SelectionFlag.ClearAndSelect | flag)
        selection.setCurrentIndex(index, QItemSelectionModel.SelectionFlag.NoUpdate)
        self._sync_actions()
        return self._menu(groups)

    def _open_cell_menu(self, point: QPoint):
        self._popup(self._cell_menu(point), self.table.viewport().mapToGlobal(point))

    def _open_header_menu(self, axis: int, point: QPoint):
        header = self.table.verticalHeader() if axis == 0 else self.table.horizontalHeader()
        self._popup(self._header_menu(axis, point), header.viewport().mapToGlobal(point))

    def _popup(self, menu: QMenu, global_pos: QPoint):
        if menu.isEmpty():
            menu.deleteLater()
            return
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(global_pos)

    def _fit_column(self, column: int):
        model = self._active_model
        if model is None or not 0 <= column < model.columnCount():
            return
        first = self.table.rowAt(0)
        last = self.table.rowAt(self.table.viewport().height() - 1)
        top = max(0, first)
        bottom = min(model.rowCount() - 1, top + 199, last if last >= 0 else model.rowCount() - 1)
        visible = self._visible_rows(top, bottom)
        # 包含当前可见行以及均匀抽取的数据行，避免全部列逐格扫描。
        rows = set(visible[:200]) | set(self._visible_rows(0, _DATA_START - 1))
        rows.update(range(_DATA_START, model.rowCount(), max(1, (model.rowCount() - _DATA_START + 127) // 128)))
        metrics = self.table.fontMetrics()
        width = self.table.horizontalHeader().fontMetrics().horizontalAdvance(str(model.headerData(column, Qt.Orientation.Horizontal)))
        for row in rows:
            width = max(width, metrics.horizontalAdvance(str(model.data(model.index(row, column)))))
            if width >= 300:
                break
        self.table.setColumnWidth(column, min(320, max(96, width + 20)))

    def _paste(self, text: str, top: int, left: int):
        model = self.model
        if model is None:
            return
        try:
            rows = list(csv.reader(io.StringIO(text), dialect="excel-tab", strict=True))
        except csv.Error:
            self._set_status(ui_text("editdataset.table_bad_clipboard"), error=True)
            return
        if not rows or not max(map(len, rows)):
            return
        targets = []
        row = top
        while len(targets) < len(rows):
            if self._show_sources.isChecked() or row not in _SOURCE_ROWS:
                targets.append(row)
            row += 1
        if any(row in model.protected_rows for row in targets):
            key = "editdataset.table_protected" if model.allows_column_edits else "editdataset.table_structure_protected"
            self._set_status(ui_text(key), error=True)
            return
        extra_rows = max(0, targets[-1] + 1 - model.rowCount())
        columns = self._visible_columns(left, model.columnCount() - 1)
        extra_columns = max(0, max(map(len, rows)) - len(columns))
        if extra_columns and not model.allows_column_edits:
            self._set_status(ui_text("editdataset.table_structure_protected"), error=True)
            return
        if extra_rows or extra_columns:
            model.undo_stack.beginMacro(ui_text("editdataset.table_paste"))
        try:
            if extra_rows:
                model.resize_axis(0, model.rowCount() - _DATA_START, extra_rows, insert=True)
            if extra_columns:
                end = model.columnCount()
                anchor = columns[0] if columns else None
                model.resize_axis(1, end, extra_columns, insert=True, anchor=anchor)
                columns += list(range(end, end + extra_columns))
            model.edit_cells({(row, columns[column]): value for row, items in zip(targets, rows)
                              for column, value in enumerate(items)})
        finally:
            if extra_rows or extra_columns:
                model.undo_stack.endMacro()

    def _command(self, command: str):
        model = self._active_model
        if model is None:
            return
        self.commit_editor()
        self._sync_actions()
        if not self._actions[command].isEnabled():
            if isinstance(model, EditTableModel):
                top, _, bottom, _ = self._bounds()
                if command in ("cut", "clear", "paste") and any(
                    top <= row <= bottom and not self.table.isRowHidden(row) for row in model.protected_rows
                ):
                    key = "editdataset.table_protected" if model.allows_column_edits else "editdataset.table_structure_protected"
                    self._set_status(ui_text(key), error=True)
                elif command in ("insert_columns", "insert_columns_right", "delete_columns") and not model.allows_column_edits:
                    self._set_status(ui_text("editdataset.table_structure_protected"), error=True)
            return
        top, left, bottom, right = self._bounds()
        clipboard = QApplication.clipboard()
        if isinstance(model, ReadOnlyTableModel):
            if command == "copy_table":
                self.copy_table_requested.emit()
            elif command in ("copy", "copy_row", "copy_column"):
                if command == "copy_row":
                    left, right = 0, model.columnCount() - 1
                elif command == "copy_column":
                    top, bottom = 0, model.rowCount() - 1
                buffer = io.StringIO()
                writer = csv.writer(buffer, dialect="excel-tab")
                columns = self._visible_columns(left, right)
                for row in self._visible_rows(top, bottom):
                    writer.writerow([model.text(row, column) for column in columns])
                clipboard.setText(buffer.getvalue())
            elif command == "fit_column":
                self._fit_column(self.table.currentIndex().column())
            elif command == "fit_all":
                for column in self._visible_columns(0, model.columnCount() - 1):
                    self._fit_column(column)
            return
        assert isinstance(model, EditTableModel)
        if command in ("undo", "redo"):
            (model.undo_stack.undo if command == "undo" else model.undo_stack.redo)()
        elif command == "copy_table":
            clipboard.setText(model.table_text())
            self.copy_completed()
        elif command == "paste_table":
            if clipboard.text():
                self._external_submission = True
                try:
                    self.external_finish_requested.emit(clipboard.text())
                finally:
                    self._external_submission = False
        elif command in ("copy", "copy_row", "copy_column", "cut", "clear", "clear_rows"):
            if command in ("copy_row", "clear_rows"):
                left, right = 0, model.columnCount() - 1
            elif command == "copy_column":
                top, bottom = 0, model.rowCount() - 1
            rows = self._visible_rows(top, bottom)
            columns = self._visible_columns(left, right)
            if command in ("copy", "copy_row", "copy_column", "cut"):
                buffer = io.StringIO()
                writer = csv.writer(buffer, dialect="excel-tab")
                for row in rows:
                    writer.writerow([model.text(row, col) for col in columns])
                clipboard.setText(buffer.getvalue())
            if command in ("cut", "clear", "clear_rows"):
                model.edit_cells({(row, col): "" for row in rows for col in columns})
        elif command == "paste":
            self._paste(clipboard.text(), top, left)
        elif command in ("insert_rows", "insert_rows_below"):
            position = top - _DATA_START if command == "insert_rows" else bottom - _DATA_START + 1
            model.resize_axis(0, min(model.rowCount() - _DATA_START, max(0, position)), 1, insert=True)
        elif command == "delete_rows":
            model.resize_axis(0, top - _DATA_START, bottom - top + 1, insert=False)
        elif command in ("insert_columns", "insert_columns_right"):
            columns = self._visible_columns(left, right)
            anchor = (columns[0] if command == "insert_columns" else columns[-1]) if columns else None
            position = (anchor if command == "insert_columns" else anchor + 1) if anchor is not None else model.columnCount()
            model.resize_axis(1, position, 1, insert=True, anchor=anchor)
        elif command == "delete_columns":
            model.delete_columns(self._visible_columns(left, right))
        elif command == "fit_column":
            self._fit_column(self.table.currentIndex().column())
        elif command == "fit_all":
            for column in self._visible_columns(0, model.columnCount() - 1):
                self._fit_column(column)
