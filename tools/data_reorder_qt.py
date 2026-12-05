"""独立的 Qt 样品重排工具。

`ReorderLogic` 负责读取、重排、导出和生成分组代码，界面保留勾选与顺序草稿。
`ReorderMainWindow` 将列表和对话框的操作连接到数据处理逻辑。
"""

import argparse
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, cast

import pandas as pd
import numpy as np

from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget,
    QVBoxLayout, QHBoxLayout,
    QPushButton, QLineEdit, QSpinBox, QComboBox,
    QCheckBox, QFileDialog, QMessageBox, QScrollArea,
    QSplitter, QFrame,
    QListWidget, QListWidgetItem, QAbstractItemView,
    QDialog, QPlainTextEdit, QStyledItemDelegate, QStyleOptionViewItem, QStyle,
    QHeaderView, QTableWidget, QTableWidgetItem,
)
from PySide6.QtCore import Qt, Signal, QSize, QTimer, QSignalBlocker
from PySide6.QtGui import QColor, QFontDatabase, QPainter, QCursor, QBrush

from plotlib import DataSet, GroupBuilder
from plotlib_gui.i18n import DEFAULT_LANGUAGE, LANGUAGES, set_language, ui_text
from plotlib_gui.panels.feedback import ErrorDialog, StatusStrip
from plotlib_gui.theme.qt_theme import (
    apply_theme, configure_fonts, make_dialog_footer, make_label, make_panel, plain_tooltip,
    qt_application_args,
)


def _button(key: str, *, primary: bool = False, compact: bool = True) -> QPushButton:
    button = QPushButton(ui_text(key))
    button.setProperty("variant", "primary" if primary else "neutral")
    if compact:
        button.setProperty("density", "compact")
    return button


def _panel() -> tuple[QFrame, QVBoxLayout]:
    panel = QFrame()
    panel.setProperty("role", "section")
    layout = QVBoxLayout(panel)
    layout.setContentsMargins(16, 16, 16, 16)
    layout.setSpacing(8)
    return panel, layout


def _dialog_layout(dialog: QDialog) -> QVBoxLayout:
    dialog.setProperty("role", "formDialog")
    apply_theme(dialog)
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(24, 24, 24, 24)
    layout.setSpacing(16)
    return layout


# ============================================================================
# Logic 层 — 纯 Python，不依赖 Qt
# ============================================================================

class ReorderLogic:
    """数据加载、重排、导出的纯逻辑。"""

    def __init__(self):
        self.file_path: str | None = None
        self.data: pd.DataFrame | None = None
        self.names: list[Any] | None = None
        self.units: list[Any] | None = None
        self.columns_per_group: int = 4
        self.original_columns_per_group: int = 4
        self.is_new_format: bool = False
        self.group_column_structure: list[dict] | None = None
        self.header_skip_states: dict[int, bool] = {}

    def load_file(self, file_path: str, columns_per_group: int) -> tuple[int, list[str]]:
        """
        加载文件，返回 (组数, 组名列表)。

        Raises ValueError 如果文件有问题。
        """
        ext = file_path.lower().split('.')[-1]
        if ext in ('xlsx', 'xls'):
            df = pd.read_excel(file_path, header=None)
        else:
            for enc in ('utf-8-sig', 'gbk', 'gb2312'):
                try:
                    df = pd.read_csv(file_path, low_memory=False, header=None, encoding=enc)
                    break
                except UnicodeDecodeError:
                    continue
            else:
                raise ValueError("无法读取文件（编码不支持）")

        if df.empty or len(df) < 2:
            raise ValueError("文件为空或数据行数不足（至少需要 2 行）")
        if len(df.columns) == 0:
            raise ValueError("文件没有任何列数据")
        if columns_per_group <= 0:
            raise ValueError("每组列数必须大于 0")

        self.file_path = file_path
        self.columns_per_group = columns_per_group
        self.original_columns_per_group = columns_per_group
        self.group_column_structure = None
        self.header_skip_states = {}

        # 检测格式
        try:
            pd.to_numeric(df.iloc[1, 0], errors='raise')
            self.is_new_format = True
        except (ValueError, TypeError, IndexError):
            self.is_new_format = False

        if self.is_new_format:
            self.units = df.iloc[0].tolist()
            self.names = names = df.iloc[0].tolist()
            self.data = df.iloc[1:].reset_index(drop=True).apply(pd.to_numeric, errors='coerce')  # type: ignore
        else:
            self.units = df.iloc[0].tolist()
            self.names = names = df.iloc[1].tolist()
            self.data = df.iloc[2:].reset_index(drop=True).apply(pd.to_numeric, errors='coerce')  # type: ignore

        total_cols = len(df.columns)
        num_groups = total_cols // columns_per_group
        remainder = total_cols % columns_per_group

        # 构建组名列表（读局部变量 names：类型检查器只知道属性 self.names 可能是 None）
        group_names = []
        for i in range(num_groups):
            col_idx = columns_per_group * i
            name = names[col_idx] if col_idx < len(names) else f"列组 {i}"
            group_names.append(str(name))

        if remainder > 0:
            return num_groups, group_names  # 调用者可以发出警告

        return num_groups, group_names

    def get_group_detail(self, original_idx: int, current_pos: int) -> str:
        """获取指定组的详细信息文本。"""
        if self.data is None or self.names is None:
            return ""

        col_start = self.columns_per_group * original_idx
        lines = [
            ui_text("reorder.detail_position", position=current_pos + 1, original=original_idx + 1),
            ui_text("reorder.detail_range", start=col_start + 1, end=col_start + self.columns_per_group),
            "",
        ]

        for offset in range(self.columns_per_group):
            col_idx = col_start + offset
            if col_idx < len(self.names):
                lines.append(ui_text("reorder.detail_column", index=col_idx + 1, name=self.names[col_idx]))
                if self.units:
                    lines.append(ui_text("reorder.detail_unit", unit=self.units[col_idx]))
                col_data = self.data.iloc[:5, col_idx]
                values = "  ·  ".join("—" if pd.isna(value) else str(value) for value in col_data)
                if values:
                    lines.append(ui_text("reorder.detail_values", values=values))
                lines.append("")

        return "\n".join(lines)

    def save_reordered(self, save_path: str, selected_order: list[int]):
        """按照选中顺序保存数据。"""
        if self.file_path is None:
            raise RuntimeError("未加载文件")

        ext = self.file_path.lower().split('.')[-1]
        if ext in ('xlsx', 'xls'):
            df_original = pd.read_excel(self.file_path, header=None)
        else:
            for enc in ('utf-8-sig', 'gbk', 'gb2312'):
                try:
                    df_original = pd.read_csv(self.file_path, low_memory=False, header=None, encoding=enc)
                    break
                except UnicodeDecodeError:
                    continue
            else:
                raise ValueError("无法读取原始文件")

        new_columns = []
        for group_idx in selected_order:
            col_start = self.original_columns_per_group * group_idx
            if self.group_column_structure is not None:
                for col_info in self.group_column_structure:
                    if col_info['enabled']:
                        col_idx = col_start + col_info['index']
                        if col_idx < len(df_original.columns):
                            new_columns.append(df_original.iloc[:, col_idx])
            else:
                for offset in range(self.columns_per_group):
                    col_idx = col_start + offset
                    if col_idx < len(df_original.columns):
                        new_columns.append(df_original.iloc[:, col_idx])

        if not new_columns:
            raise ValueError("没有有效的数据列可以保存")

        df_reordered = pd.concat(new_columns, axis=1)
        df_reordered.columns = range(len(new_columns))

        # 更新表头行
        def _collect_header(source: list) -> list:
            row = []
            for group_idx in selected_order:
                col_start = self.original_columns_per_group * group_idx
                if self.group_column_structure is not None:
                    for col_info in self.group_column_structure:
                        if col_info['enabled']:
                            idx = col_start + col_info['index']
                            if idx < len(source):
                                row.append(source[idx])
                            else:
                                row.append(f"列{len(row)}")
                else:
                    for offset in range(self.columns_per_group):
                        idx = col_start + offset
                        if idx < len(source):
                            row.append(source[idx])
                        else:
                            row.append(f"列{len(row)}")
            return row

        if self.is_new_format:
            # 新格式：第 0 行是名称/单位（names 和 units 相同）
            if self.names:
                new_row = _collect_header(self.names)
                df_reordered.iloc[0] = new_row[:len(df_reordered.columns)]
        else:
            # 旧格式：第 0 行是单位，第 1 行是名称
            if self.units:
                units_row = _collect_header(self.units)
                df_reordered.iloc[0] = units_row[:len(df_reordered.columns)]
            if self.names:
                names_row = _collect_header(self.names)
                df_reordered.iloc[1] = names_row[:len(df_reordered.columns)]

        save_ext = save_path.lower().split('.')[-1]
        if save_ext == 'xlsx':
            df_reordered.to_excel(save_path, index=False, header=False)
        else:
            df_reordered.to_csv(save_path, index=False, header=False, encoding='utf-8-sig')

    @staticmethod
    def group_builder(samples: Mapping[int, str]) -> GroupBuilder:
        """仅用样品编号和名称构造供排序与编组使用的零行数据集。"""
        dataset = DataSet()
        count = len(samples)
        dataset.data = np.empty((0, count))
        dataset.names = list(samples.values())
        dataset.units = [''] * count
        dataset.sample_idx = list(samples)
        dataset.father_idx = list(range(count))
        dataset.initial_idx = list(range(count))
        dataset.update_attributes()
        return GroupBuilder(dataset)

    @classmethod
    def group_config(cls, user_groups: Sequence[Sequence[int]], *, linestyles: bool = True) -> dict[str, dict]:
        """按库的默认组名与线型组装已经划定的有序成员。"""
        # 每个草稿组一条占位样品，让库生成组名和线型。手动追加可让一个样品属于多组。
        placeholders = {index: str(index) for index in range(len(user_groups))}
        config = cls.group_builder(placeholders).split(list(placeholders), size=1, linestyles=linestyles)
        for options, members in zip(config.values(), user_groups, strict=True):
            options['num'] = list(members)
        return config

    @classmethod
    def generate_groups_code(cls, user_groups: list[list[int]]) -> str:
        """生成采用默认组名和线型的脚本配置。"""
        return GroupBuilder.to_code(cls.group_config(user_groups))


# ============================================================================
# View 层 — 带边框和序号的可拖拽列表
# ============================================================================

class PositionDelegate(QStyledItemDelegate):
    """在勾选框左侧显示可编辑的位置序号。"""

    NUMBER_WIDTH = 48

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index):
        # 先画默认内容（勾选框 + 文本）
        content = QStyleOptionViewItem(option)
        self.initStyleOption(content, index)
        content.text = str(index.data(Qt.ItemDataRole.UserRole + 1))
        content.rect = option.rect.adjusted(self.NUMBER_WIDTH, 0, 0, 0)
        super().paint(painter, content, index)
        painter.save()
        number_rect = option.rect.adjusted(0, 0, 0, 0)
        number_rect.setWidth(self.NUMBER_WIDTH)
        if option.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(number_rect, option.palette.highlight())
            painter.setPen(option.palette.highlightedText().color())
        else:
            painter.setPen(QColor("#64748b"))
        painter.drawText(number_rect, Qt.AlignmentFlag.AlignCenter, str(index.row() + 1))
        if not (option.state & QStyle.StateFlag.State_Selected):
            painter.setPen(QColor("#e5e7eb"))
            painter.drawLine(number_rect.bottomLeft(), number_rect.bottomRight())
        painter.restore()

    def createEditor(self, parent, option, index):
        editor = QSpinBox(parent)
        editor.setRange(1, index.model().rowCount())
        editor.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        editor.setKeyboardTracking(False)
        return editor

    def setEditorData(self, editor, index):
        editor.setValue(index.row() + 1)
        editor.selectAll()

    def setModelData(self, editor, model, index):
        editor.interpretText()
        # 委托由列表创建，Qt 的类型标注只写到 QObject。
        cast(CheckableListWidget, self.parent()).move_item(index.row(), editor.value() - 1)

    def updateEditorGeometry(self, editor, option, index):
        rect = option.rect.adjusted(2, 2, 0, -2)
        rect.setWidth(self.NUMBER_WIDTH - 4)
        editor.setGeometry(rect)

    def sizeHint(self, option: QStyleOptionViewItem, index) -> QSize:
        size = super().sizeHint(option, index)
        return QSize(size.width() + self.NUMBER_WIDTH, max(size.height(), 32))


class CheckableListWidget(QListWidget):
    """
    支持拖拽排序、勾选和编辑位置的列表。

    每个 item 存储:
      - Qt.UserRole: original_idx (int)
      - Qt.UserRole+1: 原始名称 (str)
      - Qt.CheckStateRole: 勾选状态
    """

    item_clicked = Signal(int, int)  # (original_idx, current_row)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setDragDropMode(QAbstractItemView.DragDropMode.NoDragDrop)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._pressed_item = None
        self._press_pos = None
        self._dragging = False
        self._scroll_timer = QTimer(self)
        self._scroll_timer.setInterval(50)
        self._scroll_timer.timeout.connect(self._drag_tick)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setProperty("role", "reorderChecklist")
        self.setItemDelegate(PositionDelegate(self))
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setAutoScroll(True)
        self.setAutoScrollMargin(40)
        self.currentRowChanged.connect(self._on_row_changed)
        self.model().modelAboutToBeReset.connect(self._finish_drag)

    def mousePressEvent(self, event):
        super().mousePressEvent(event)
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position().toPoint()
            item = self.itemAt(pos)
            # 只从名称区域拖动，序号和勾选框保留各自的操作。
            if item and pos.x() > self.visualItemRect(item).left() + PositionDelegate.NUMBER_WIDTH + 24:
                self._pressed_item = item
                self._press_pos = pos

    def mouseDoubleClickEvent(self, event):
        pos = event.position().toPoint()
        index = self.indexAt(pos)
        if index.isValid() and pos.x() < self.visualRect(index).left() + PositionDelegate.NUMBER_WIDTH:
            self._finish_drag()
            self.edit(index)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def mouseMoveEvent(self, event):
        if self._pressed_item is not None and event.buttons() & Qt.MouseButton.LeftButton:
            pos = event.position().toPoint()
            if not self._dragging and (pos - self._press_pos).manhattanLength() >= QApplication.startDragDistance():
                self._dragging = True
                self._scroll_timer.start()
            if self._dragging:
                self._snap_to_position(pos)
                event.accept()
                return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        was_dragging = self._dragging
        self._finish_drag()
        if was_dragging:
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def _finish_drag(self):
        self._scroll_timer.stop()
        self._pressed_item = None
        self._press_pos = None
        self._dragging = False

    def _drag_tick(self):
        pos = self.viewport().mapFromGlobal(QCursor.pos())
        bar = self.verticalScrollBar()
        if pos.y() < 40:
            bar.setValue(bar.value() - 20)
        elif pos.y() > self.viewport().height() - 40:
            bar.setValue(bar.value() + 20)
        self._snap_to_position(pos)

    def _snap_to_position(self, pos):
        if self._pressed_item is None:
            return
        source = self.row(self._pressed_item)
        target = source
        for row in range(self.count()):
            center = self.visualItemRect(self.item(row)).center().y()
            if row < source and pos.y() < center:
                target = row
                break
            if row > source and pos.y() > center:
                target = row
        self.move_item(source, target)

    def move_item(self, source: int, target: int):
        """插入目标位置（零起始），拖动和序号编辑共用。"""
        if source == target or not (0 <= source < self.count() and 0 <= target < self.count()):
            return
        # 使用模型移动以保留 item、勾选状态和编辑器的持久索引。
        root = self.rootIndex()
        destination = target + 1 if target > source else target
        self.model().moveRows(root, source, 1, root, destination)
        self.setCurrentRow(target)
        self.viewport().update()
        self._on_row_changed(target)

    def add_item(self, text: str, original_idx: int, checked: bool = True):
        display_text = text
        item = QListWidgetItem(display_text)
        item.setToolTip(plain_tooltip(text))
        item.setData(Qt.ItemDataRole.UserRole, original_idx)
        item.setData(Qt.ItemDataRole.UserRole + 1, text)  # 保存原始名称
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEditable)
        item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        self.addItem(item)

    def get_checked_indices(self) -> list[int]:
        """返回勾选项的 original_idx 列表（按当前显示顺序）。用于保存数据。"""
        result = []
        for i in range(self.count()):
            item = self.item(i)
            if item and item.checkState() == Qt.CheckState.Checked:
                result.append(item.data(Qt.ItemDataRole.UserRole))
        return result

    def get_checked_positions(self) -> list[int]:
        """返回勾选项的当前列表行号，均从零开始。"""
        result = []
        for i in range(self.count()):
            item = self.item(i)
            if item and item.checkState() == Qt.CheckState.Checked:
                result.append(i)
        return result

    def get_all_indices(self) -> list[int]:
        """返回所有项的 original_idx 列表。"""
        return [self.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.count()) if self.item(i)]

    def sample_names(self) -> dict[int, str]:
        """按当前显示顺序返回编号与样品名。"""
        return {item.data(Qt.ItemDataRole.UserRole): item.data(Qt.ItemDataRole.UserRole + 1)
                for row in range(self.count()) if (item := self.item(row)) is not None}

    def set_order(self, order: Sequence[int]):
        """按样品编号重排列，保留各样品的勾选和当前选中项。"""
        names = self.sample_names()
        checked = set(self.get_checked_indices())
        current = self.currentItem()
        current_id = current.data(Qt.ItemDataRole.UserRole) if current is not None else None
        self._finish_drag()
        with QSignalBlocker(self):
            self.clear()
            for row, sample in enumerate(order):
                self.add_item(names[sample], sample, checked=sample in checked)
                if sample == current_id:
                    self.setCurrentRow(row)
        self._on_row_changed(self.currentRow())

    def set_all_checked(self, checked: bool):
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        for i in range(self.count()):
            item = self.item(i)
            if item:
                item.setCheckState(state)

    def invert_checks(self):
        for i in range(self.count()):
            item = self.item(i)
            if item:
                item.setCheckState(
                    Qt.CheckState.Unchecked if item.checkState() == Qt.CheckState.Checked
                    else Qt.CheckState.Checked
                )

    def _on_row_changed(self, row: int):
        if row < 0:
            return
        item = self.item(row)
        if item:
            self.item_clicked.emit(item.data(Qt.ItemDataRole.UserRole), row)


# ============================================================================
# View 层 — 编辑组结构对话框
# ============================================================================

class GroupStructureDialog(QDialog):
    """编辑组内列结构：勾选保留/删除列，修改表头。"""

    def __init__(self, logic: ReorderLogic, parent=None):
        super().__init__(parent)
        title = ui_text("reorder.structure_title")
        self.setWindowTitle(title)
        self.resize(860, 560)
        self.setMinimumSize(690, 460)
        self.logic = logic

        layout = _dialog_layout(self)
        layout.addWidget(make_label(title, "heading"))

        top_layout = QHBoxLayout()
        top_layout.setSpacing(8)
        cols_label = make_label(ui_text("reorder.columns"), "label")
        top_layout.addWidget(cols_label)
        self.cols_spin = QSpinBox()
        cols_label.setBuddy(self.cols_spin)
        self.cols_spin.setRange(1, 100)
        self.cols_spin.setValue(logic.columns_per_group)
        top_layout.addWidget(self.cols_spin)
        self.refresh_btn = _button("reorder.refresh")
        top_layout.addWidget(self.refresh_btn)
        top_layout.addStretch()
        layout.addLayout(top_layout)

        self.info_label = make_label("", "status")
        self.info_label.setWordWrap(True)
        layout.addWidget(self.info_label)

        split = QSplitter(Qt.Orientation.Horizontal)
        split.setHandleWidth(24)
        split.setChildrenCollapsible(False)
        columns_panel, columns_layout = _panel()
        columns_layout.addWidget(make_label(ui_text("reorder.structure_columns"), "formHeading"))
        self.struct_list = CheckableListWidget()
        self.struct_list.setAccessibleName(ui_text("reorder.structure_columns"))
        self.struct_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        columns_layout.addWidget(self.struct_list, 1)
        split.addWidget(columns_panel)

        headers_panel, headers_layout = _panel()
        headers_layout.addWidget(make_label(ui_text("reorder.headers"), "formHeading"))
        scroll = QScrollArea()
        scroll.setObjectName("reorderHeaders")
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        content = QWidget()
        content.setProperty("role", "catalogPage")
        self.header_layout = QVBoxLayout(content)
        self.header_layout.setContentsMargins(0, 0, 8, 0)
        self.header_layout.setSpacing(8)
        self.header_layout.addStretch()
        scroll.setWidget(content)
        headers_layout.addWidget(scroll, 1)
        split.addWidget(headers_panel)
        split.setSizes([280, 480])
        layout.addWidget(split, 1)

        footer, buttons = make_dialog_footer()
        self.save_btn = _button("reorder.apply", primary=True, compact=False)
        self.reset_btn = _button("reorder.restore_columns", compact=False)
        self.cancel_btn = _button("common.cancel", compact=False)
        buttons.addWidget(self.reset_btn)
        buttons.addStretch()
        buttons.addWidget(self.cancel_btn)
        buttons.addWidget(self.save_btn)
        layout.addWidget(footer)

        # 存储表头输入控件
        self._header_widgets: list[dict] = []
        self._header_frames: list[QWidget] = []

        # 信号连接
        self.refresh_btn.clicked.connect(self._refresh_all)
        self.save_btn.clicked.connect(self._on_save)
        self.reset_btn.clicked.connect(self._on_reset)
        self.cancel_btn.clicked.connect(self.reject)
        self.struct_list.model().dataChanged.connect(self._update_header_inputs)

        # 初始化
        self._update_structure_list()
        self._update_header_inputs()

    def _update_structure_list(self):
        """根据当前列数更新结构列表。"""
        cols = self.cols_spin.value()
        self.info_label.setText(ui_text("reorder.structure_hint", count=cols))

        # 保存当前勾选状态
        current_state = {}
        for i in range(self.struct_list.count()):
            item = self.struct_list.item(i)
            if item:
                current_state[item.data(Qt.ItemDataRole.UserRole)] = \
                    item.checkState() == Qt.CheckState.Checked

        self.struct_list.clear()

        # 构建结构
        if (self.logic.group_column_structure is not None
                and len(self.logic.group_column_structure) == cols):
            structure = self.logic.group_column_structure
        else:
            structure = []
            for i in range(cols):
                old_col = None
                if self.logic.group_column_structure is not None:
                    for col in self.logic.group_column_structure:
                        if col['index'] == i:
                            old_col = col
                            break
                if old_col:
                    structure.append(old_col.copy())
                else:
                    structure.append({'index': i, 'name': ui_text("reorder.column_default", index=i), 'enabled': True})

        for col_info in structure:
            index = col_info['index']
            label = ui_text("reorder.column", index=index)
            name = col_info['name']
            text = label if name == ui_text("reorder.column_default", index=index) else f"{label}: {name}"
            checked = current_state.get(index, col_info['enabled'])
            self.struct_list.add_item(text, index, checked=checked)

    def _update_header_inputs(self):
        """根据勾选保留的列更新表头输入框。"""
        # 清空旧控件
        for frame in self._header_frames:
            frame.setParent(None)  # type: ignore
            frame.deleteLater()
        self._header_widgets.clear()
        self._header_frames.clear()

        if self.logic.data is None or self.logic.names is None:
            return

        for i in range(self.struct_list.count()):
            item = self.struct_list.item(i)
            if not item or item.checkState() != Qt.CheckState.Checked:
                continue

            original_col_idx = item.data(Qt.ItemDataRole.UserRole)
            row_widget = QWidget()
            row_layout = QHBoxLayout(row_widget)
            row_layout.setContentsMargins(0, 0, 0, 0)
            row_layout.setSpacing(8)

            label = make_label(ui_text("reorder.column", index=original_col_idx), "label")
            label.setMinimumWidth(64)
            row_layout.addWidget(label)

            current_value = (self.logic.names[original_col_idx]
                             if original_col_idx < len(self.logic.names)
                             else f"列{original_col_idx}")
            entry = QLineEdit(str(current_value))
            entry.setCursorPosition(0)
            label.setBuddy(entry)
            row_layout.addWidget(entry)

            saved_skip = self.logic.header_skip_states.get(original_col_idx, False)
            skip_cb = QCheckBox(ui_text("reorder.keep_header"))
            skip_cb.setChecked(saved_skip)
            row_layout.addWidget(skip_cb)

            self.header_layout.insertWidget(self.header_layout.count() - 1, row_widget)
            self._header_frames.append(row_widget)
            self._header_widgets.append({
                'entry': entry,
                'skip': skip_cb,
                'original_col_idx': original_col_idx
            })

    def _refresh_all(self):
        self._update_structure_list()
        self._update_header_inputs()

    def _on_reset(self):
        self.struct_list.set_all_checked(True)
        self._update_header_inputs()

    def _on_save(self):
        """保存结构和表头修改。"""
        # 收集结构
        new_structure = []
        for i in range(self.struct_list.count()):
            item = self.struct_list.item(i)
            if not item:
                continue
            idx = item.data(Qt.ItemDataRole.UserRole)
            raw_name = item.data(Qt.ItemDataRole.UserRole + 1)
            # 从显示文本中提取 name 部分
            name_part = raw_name.split(': ', 1)[1] if ': ' in raw_name else ui_text("reorder.column_default", index=idx)
            new_structure.append({
                'index': idx,
                'name': name_part,
                'enabled': item.checkState() == Qt.CheckState.Checked
            })
        self.logic.group_column_structure = new_structure

        # 应用表头修改（用原始步长定位，因为 names 布局未变）
        original_step = self.logic.original_columns_per_group
        total_cols = self.cols_spin.value()
        if self._header_widgets and self.logic.data is not None and self.logic.names is not None:
            num_groups = len(self.logic.data.columns) // original_step  # type: ignore

            for widget_dict in self._header_widgets:
                skip = widget_dict['skip'].isChecked()
                col_idx = widget_dict['original_col_idx']
                self.logic.header_skip_states[col_idx] = skip

                if skip:
                    continue

                new_header = widget_dict['entry'].text().strip()
                if new_header:
                    for group_idx in range(num_groups):
                        target_idx = group_idx * original_step + col_idx
                        if target_idx < len(self.logic.names):
                            self.logic.names[target_idx] = new_header
                            if self.logic.is_new_format and self.logic.units and target_idx < len(self.logic.units):
                                self.logic.units[target_idx] = new_header

        # 更新列数
        enabled_count = sum(1 for col in new_structure if col['enabled'])
        self.logic.original_columns_per_group = total_cols
        self.logic.columns_per_group = total_cols

        QMessageBox.information(self, ui_text("reorder.structure_updated"),
                                ui_text("reorder.structure_saved", kept=enabled_count, removed=total_cols - enabled_count))
        self.accept()


# ============================================================================
# View 层 — 分组选择对话框
# ============================================================================

class GroupSelectionDialog(QDialog):
    """为本次准备导出的样品生成分组草稿和脚本代码。"""

    def __init__(self, sample_names: Sequence[str], parent=None):
        super().__init__(parent)
        title = ui_text("reorder.group_title")
        self.setWindowTitle(title)
        self.resize(1040, 620)
        self.setMinimumSize(820, 500)
        self._sample_names = list(sample_names)
        self._builder = ReorderLogic.group_builder(dict(enumerate(self._sample_names)))
        self.user_groups: list[list[int]] = []

        layout = _dialog_layout(self)
        layout.addWidget(make_label(title, "heading"))
        hint = make_label(ui_text("reorder.group_hint"), "status")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setHandleWidth(24)
        splitter.setChildrenCollapsible(False)
        samples_box, samples_layout = _panel()
        samples_layout.addWidget(make_label(ui_text("reorder.samples"), "formHeading"))
        self.list_widget = QListWidget()
        self.list_widget.setProperty("role", "reorderChecklist")
        self.list_widget.setAccessibleName(ui_text("reorder.samples"))
        for sample, name in enumerate(self._sample_names):
            label = f"{sample} · {name}"
            item = QListWidgetItem(label, self.list_widget)
            item.setCheckState(Qt.CheckState.Checked)
            item.setToolTip(plain_tooltip(label))
        samples_layout.addWidget(self.list_widget)
        selection_actions = QHBoxLayout()
        selection_actions.setSpacing(8)
        for key, checked in (("reorder.select_all", True), ("reorder.clear", False)):
            button = _button(key)
            button.clicked.connect(lambda _pressed=False, value=checked: self._set_checked(value))
            selection_actions.addWidget(button)
        selection_actions.addStretch()
        samples_layout.addLayout(selection_actions)
        splitter.addWidget(samples_box)

        preview_box, preview_layout = _panel()
        preview_header = QHBoxLayout()
        preview_header.setSpacing(8)
        preview_header.addWidget(make_label(ui_text("reorder.group_preview"), "formHeading"))
        preview_header.addStretch()
        self.linestyles_check = QCheckBox(ui_text("reorder.auto_linestyles"))
        self.linestyles_check.setChecked(True)
        preview_header.addWidget(self.linestyles_check)
        preview_layout.addLayout(preview_header)
        self.preview = QTableWidget(0, 4)
        self.preview.setProperty("role", "reorderTable")
        self.preview.setAccessibleName(ui_text("reorder.group_preview"))
        self.preview.setHorizontalHeaderLabels([ui_text(key) for key in (
            "reorder.group_name", "reorder.samples_count", "reorder.members", "reorder.linestyle",
        )])
        for column in range(self.preview.columnCount()):
            header_item = self.preview.horizontalHeaderItem(column)
            if header_item is not None:
                header_item.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.preview.verticalHeader().hide()
        self.preview.verticalHeader().setDefaultSectionSize(32)
        self.preview.setWordWrap(False)
        header = self.preview.horizontalHeader()
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.preview.setColumnWidth(0, 110)
        self.preview.setColumnWidth(1, 62)
        self.preview.setColumnWidth(3, 86)
        preview_layout.addWidget(self.preview)
        self.groups_label = make_label("", "status")
        self.groups_label.setWordWrap(True)
        preview_layout.addWidget(self.groups_label)
        splitter.addWidget(preview_box)
        splitter.setSizes([310, 660])
        layout.addWidget(splitter, stretch=1)

        group_actions = QHBoxLayout()
        group_actions.setSpacing(8)
        self.group_mode = QComboBox()
        self.group_mode.setAccessibleName(ui_text("reorder.group_method"))
        self.group_mode.addItem(ui_text("reorder.fixed_size"), 'size')
        self.group_mode.addItem(ui_text("reorder.fixed_count"), 'groups')
        group_actions.addWidget(self.group_mode)
        self.group_count = QSpinBox()
        group_actions.addWidget(self.group_count)
        self.split_btn = _button("reorder.split")
        group_actions.addWidget(self.split_btn)
        self.add_btn = _button("reorder.add_group")
        group_actions.addWidget(self.add_btn)
        group_actions.addStretch()
        layout.insertLayout(2, group_actions)

        footer, buttons = make_dialog_footer()
        buttons.addStretch()
        self.finish_btn = _button("reorder.finish", primary=True, compact=False)
        self.cancel_btn = _button("common.cancel", compact=False)
        buttons.addWidget(self.cancel_btn)
        buttons.addWidget(self.finish_btn)
        layout.addWidget(footer)

        self.add_btn.clicked.connect(self._on_add_group)
        self.split_btn.clicked.connect(self._on_split)
        self.finish_btn.clicked.connect(self._on_finish)
        self.cancel_btn.clicked.connect(self.reject)
        self.group_mode.currentIndexChanged.connect(self._update_controls)
        self.list_widget.itemChanged.connect(self._update_controls)
        self.preview.itemChanged.connect(self._update_controls)
        self.linestyles_check.toggled.connect(self._update_preview)
        self._update_preview()

    def _selected_samples(self) -> list[int]:
        return [row for row in range(self.list_widget.count())
                if self.list_widget.item(row).checkState() == Qt.CheckState.Checked]

    def _set_checked(self, checked: bool):
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        with QSignalBlocker(self.list_widget):
            for row in range(self.list_widget.count()):
                self.list_widget.item(row).setCheckState(state)
        self._update_controls()

    def _append_groups(self, groups: list[list[int]]):
        self.user_groups.extend(groups)
        self._set_checked(False)
        self._update_preview()

    def _on_split(self):
        selected = self._selected_samples()
        count = self.group_count.value()
        if self.group_mode.currentData() == 'groups':
            config = self._builder.split(selected, groups=count, linestyles=False)
        else:
            config = self._builder.split(selected, size=count, linestyles=False)
        if config:
            self._append_groups([options['num'] for options in config.values()])

    def _on_add_group(self):
        selected = self._selected_samples()
        if not selected:
            return
        if selected in self.user_groups:
            QMessageBox.warning(self, ui_text("reorder.group_title"), ui_text("reorder.members_exist"))
            return
        self._append_groups([selected])

    def _on_finish(self):
        if not self.finish_btn.isEnabled():
            return
        selected = self._selected_samples()
        if selected:
            reply = QMessageBox.question(
                self, ui_text("reorder.group_title"), ui_text("reorder.add_remaining", count=len(selected)),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No | QMessageBox.StandardButton.Cancel
            )
            if reply == QMessageBox.StandardButton.Cancel:
                return
            if reply == QMessageBox.StandardButton.Yes:
                self._append_groups([selected])

        if not self.user_groups:
            QMessageBox.warning(self, ui_text("reorder.group_title"), ui_text("reorder.no_groups"))
            return
        if self.finish_btn.isEnabled():
            self.accept()

    def _update_preview(self):
        linestyles = self.linestyles_check.isChecked()
        config = ReorderLogic.group_config(self.user_groups, linestyles=linestyles)
        with QSignalBlocker(self.preview):
            self.preview.setRowCount(len(config))
            for row, (name, options) in enumerate(config.items()):
                if self.preview.item(row, 0) is None:
                    self.preview.setItem(row, 0, QTableWidgetItem(name))
                members = [f"{sample} · {self._sample_names[sample]}" for sample in options['num']]
                for column, text in ((1, str(len(members))), (2, ", ".join(members)),
                                     (3, str(options.get('linestyle', '—')))):
                    item = QTableWidgetItem(text)
                    flags = Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled
                    if column == 3 and not linestyles:
                        flags &= ~Qt.ItemFlag.ItemIsEnabled
                    item.setFlags(flags)
                    if column == 2:
                        item.setToolTip(plain_tooltip("\n".join(members)))
                    self.preview.setItem(row, column, item)
        self._update_controls()

    def _draft_names(self) -> list[str]:
        return [item.text().strip() for row in range(self.preview.rowCount())
                if (item := self.preview.item(row, 0)) is not None]

    def _update_controls(self):
        names = self._draft_names()
        counts = Counter(names)
        conflicts = [name for name, count in counts.items() if name and count > 1]
        selected = len(self._selected_samples())
        limit = selected if self.group_mode.currentData() == 'groups' else len(self._sample_names)
        count_key = "reorder.fixed_count" if self.group_mode.currentData() == 'groups' else "reorder.fixed_size"
        self.group_count.setAccessibleName(ui_text(count_key))
        if selected:
            self.group_count.setRange(1, limit)
        self.group_count.setEnabled(bool(selected))
        self.split_btn.setEnabled(bool(selected))
        self.add_btn.setEnabled(bool(selected))
        self.finish_btn.setEnabled(bool(names or selected) and '' not in counts and not conflicts)

        with QSignalBlocker(self.preview):
            for row, name in enumerate(names):
                item = self.preview.item(row, 0)
                if item is not None:
                    problem = not name or counts[name] > 1
                    item.setForeground(QBrush(QColor("#9f2d20")) if problem else QBrush())
                    item.setToolTip(ui_text("reorder.invalid_name") if problem else "")
        if conflicts:
            message = ui_text("reorder.duplicate_names", names=", ".join(conflicts))
        elif '' in counts:
            message = ui_text("reorder.empty_name")
        else:
            message = ui_text("reorder.group_summary", selected=selected, groups=len(names))
        level = "error" if conflicts or '' in counts else "info"
        if self.groups_label.property("level") != level:
            self.groups_label.setProperty("level", level)
            style = self.groups_label.style()
            style.unpolish(self.groups_label)
            style.polish(self.groups_label)
        self.groups_label.setText(message)

    def get_code(self) -> str:
        """按预览顺序导出已校验的组名、成员和线型。"""
        names = self._draft_names()
        if '' in names or len(set(names)) != len(names):
            raise ValueError(ui_text("reorder.invalid_name"))
        defaults = ReorderLogic.group_config(self.user_groups, linestyles=self.linestyles_check.isChecked())
        return GroupBuilder.to_code(dict(zip(names, defaults.values(), strict=True)))


# ============================================================================
# View 层 — 代码展示对话框
# ============================================================================

class CodeDialog(QDialog):
    """显示生成的代码，支持复制。"""

    def __init__(self, code: str, parent=None):
        super().__init__(parent)
        title = ui_text("reorder.code_title")
        self.setWindowTitle(title)
        self.resize(660, 430)
        self.setMinimumSize(470, 320)

        layout = _dialog_layout(self)
        layout.addWidget(make_label(title, "heading"))

        self.text_edit = QPlainTextEdit(code)
        self.text_edit.setProperty("role", "reorderText")
        self.text_edit.setAccessibleName(title)
        self.text_edit.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.text_edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        layout.addWidget(self.text_edit, stretch=1)

        footer, buttons = make_dialog_footer()
        copy_btn = _button("reorder.copy", primary=True, compact=False)
        close_btn = _button("common.close", compact=False)
        copy_status = make_label("", "status")
        copy_status.setProperty("level", "success")
        buttons.addWidget(copy_status)
        buttons.addStretch()
        buttons.addWidget(close_btn)
        buttons.addWidget(copy_btn)
        layout.addWidget(footer)

        copy_btn.clicked.connect(lambda: (
            QApplication.clipboard().setText(self.text_edit.toPlainText()),
            copy_status.setText(ui_text("reorder.copied")),
        ))
        self.text_edit.textChanged.connect(copy_status.clear)
        close_btn.clicked.connect(self.accept)


# ============================================================================
# Signal/Slot 层 — 主窗口
# ============================================================================

class ReorderMainWindow(QMainWindow):
    """数据重排序主窗口。"""

    def __init__(self):
        super().__init__()
        self.setWindowTitle(ui_text("reorder.title"))
        self.resize(1120, 700)
        self.setMinimumSize(850, 520)

        self.logic = ReorderLogic()
        self._order_before_sort: list[int] | None = None
        self._setup_ui()
        self._connect_signals()
        apply_theme(self)

    def _setup_ui(self):
        workspace = QWidget()
        workspace.setObjectName("workspace")
        self.setCentralWidget(workspace)
        layout = QVBoxLayout(workspace)
        layout.setContentsMargins(24, 16, 24, 16)
        layout.setSpacing(16)

        toolbar = make_panel("reorderToolbar")
        toolbar.setProperty("role", "section")
        controls = QHBoxLayout(toolbar)
        controls.setContentsMargins(8, 4, 8, 4)
        controls.setSpacing(8)
        self.load_btn = _button("reorder.load")
        controls.addWidget(self.load_btn)
        separator = QFrame()
        separator.setFrameShape(QFrame.Shape.VLine)
        separator.setObjectName("reorderDivider")
        controls.addWidget(separator)
        columns = make_label(ui_text("reorder.columns"), "label")
        controls.addWidget(columns)
        self.cols_spin = QSpinBox()
        columns.setBuddy(self.cols_spin)
        self.cols_spin.setRange(1, 100)
        self.cols_spin.setValue(4)
        controls.addWidget(self.cols_spin)
        self.edit_struct_btn = _button("reorder.structure")
        controls.addWidget(self.edit_struct_btn)
        controls.addStretch()
        self.export_groups_btn = _button("reorder.group_action")
        self.save_btn = _button("reorder.save", primary=True)
        controls.addWidget(self.export_groups_btn)
        controls.addWidget(self.save_btn)
        layout.addWidget(toolbar)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setHandleWidth(24)
        splitter.setChildrenCollapsible(False)
        left_group, left_layout = _panel()
        left_layout.addWidget(make_label(ui_text("reorder.samples"), "heading"))
        hint = make_label(ui_text("reorder.reorder_hint"), "status")
        hint.setWordWrap(True)
        left_layout.addWidget(hint)
        order_actions = QHBoxLayout()
        order_actions.setSpacing(8)
        self.sort_btn = _button("reorder.sort")
        self.sort_btn.setEnabled(False)
        self.reset_btn = _button("reorder.reset")
        order_actions.addWidget(self.sort_btn)
        order_actions.addWidget(self.reset_btn)
        order_actions.addStretch()
        left_layout.addLayout(order_actions)
        self.list_widget = CheckableListWidget()
        self.list_widget.setAccessibleName(ui_text("reorder.samples"))
        self.list_widget.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        left_layout.addWidget(self.list_widget, 1)
        selection_actions = QHBoxLayout()
        selection_actions.setSpacing(8)
        self.select_all_btn = _button("reorder.select_all")
        self.deselect_all_btn = _button("reorder.clear")
        self.invert_btn = _button("reorder.invert")
        for button in (self.select_all_btn, self.deselect_all_btn, self.invert_btn):
            selection_actions.addWidget(button)
        selection_actions.addStretch()
        left_layout.addLayout(selection_actions)
        splitter.addWidget(left_group)

        right_group, right_layout = _panel()
        detail_title = ui_text("reorder.sample_detail")
        right_layout.addWidget(make_label(detail_title, "heading"))
        self.detail_text = QPlainTextEdit()
        self.detail_text.setProperty("role", "reorderText")
        self.detail_text.setAccessibleName(detail_title)
        self.detail_text.setReadOnly(True)
        self.detail_text.setPlaceholderText(ui_text("reorder.select_sample"))
        right_layout.addWidget(self.detail_text, 1)
        splitter.addWidget(right_group)
        splitter.setSizes([400, 672])
        layout.addWidget(splitter, 1)
        layout.setAlignment(toolbar, Qt.AlignmentFlag.AlignTop)

        self.status_bar = StatusStrip()
        self.status_bar.error_details_requested.connect(self._show_error_details)
        self.setStatusBar(self.status_bar)
        self._update_actions()

    def _connect_signals(self):
        self.load_btn.clicked.connect(self._on_load)
        self.save_btn.clicked.connect(self._on_save)
        self.reset_btn.clicked.connect(self._on_reset)
        self.sort_btn.clicked.connect(self._on_sort_by_name)
        self.edit_struct_btn.clicked.connect(self._on_edit_structure)
        self.select_all_btn.clicked.connect(lambda: self._set_selection(True))
        self.deselect_all_btn.clicked.connect(lambda: self._set_selection(False))
        self.invert_btn.clicked.connect(lambda: self._set_selection(None))
        self.export_groups_btn.clicked.connect(self._on_export_groups)
        self.list_widget.item_clicked.connect(self._on_item_clicked)
        self.list_widget.itemChanged.connect(self._update_actions)

    def _set_selection(self, checked: bool | None):
        with QSignalBlocker(self.list_widget):
            if checked is None:
                self.list_widget.invert_checks()
            else:
                self.list_widget.set_all_checked(checked)
        self._update_actions()

    def _update_actions(self):
        total = self.list_widget.count()
        selected = len(self.list_widget.get_checked_indices())
        self.edit_struct_btn.setEnabled(self.logic.data is not None)
        self.reset_btn.setEnabled(total > 1)
        self.select_all_btn.setEnabled(selected < total)
        self.deselect_all_btn.setEnabled(selected > 0)
        self.invert_btn.setEnabled(total > 0)
        self.export_groups_btn.setEnabled(selected > 0)
        self.save_btn.setEnabled(selected > 0)
        summary = (ui_text("reorder.selection_summary", selected=selected, total=total)
                   if self.logic.data is not None else ui_text("status.no_dataset"))
        self.status_bar.set_summary(summary)

    def _show_error_details(self, details: str):
        dialog = ErrorDialog(self)
        dialog.set_text(details)
        dialog.open()

    # ---- Slots ----

    def _on_load(self):
        path, _ = QFileDialog.getOpenFileName(
            self, ui_text("reorder.open_title"), "", ui_text("reorder.open_filter"),
        )
        if not path:
            return

        try:
            num_groups, group_names = self.logic.load_file(path, self.cols_spin.value())

            # 检查余数
            total_cols = len(self.logic.data.columns) if self.logic.data is not None else 0  # type: ignore
            remainder = total_cols % self.cols_spin.value()
            if remainder > 0:
                QMessageBox.warning(self, ui_text("reorder.title"), ui_text("reorder.trailing_columns",
                                    total=total_cols, columns=self.cols_spin.value(), remainder=remainder))

            self._populate_list(group_names)

            file_name = Path(path).name
            self.status_bar.show_message(ui_text("reorder.loaded", name=file_name, count=num_groups), "success")

        except Exception as e:
            self.status_bar.show_message(ui_text("reorder.load_failed"), "error", str(e))

    def _populate_list(self, group_names: list[str]):
        """填充列表（加载或结构编辑后刷新）。"""
        with QSignalBlocker(self.list_widget):
            self.list_widget.clear()
            for i, name in enumerate(group_names):
                self.list_widget.add_item(name, i)
            if group_names:
                self.list_widget.setCurrentRow(0)
        if group_names:
            self._on_item_clicked(0, 0)
        else:
            self.detail_text.clear()
        self._order_before_sort = None
        self.sort_btn.setText(ui_text("reorder.sort"))
        self.sort_btn.setEnabled(len(group_names) > 1)
        self._update_actions()

    def _on_sort_by_name(self):
        """按样品名排序，也可恢复点击排序前的顺序。"""
        if self._order_before_sort is not None:
            self.list_widget.set_order(self._order_before_sort)
            self._order_before_sort = None
            self.sort_btn.setText(ui_text("reorder.sort"))
            self.status_bar.show_message(ui_text("reorder.order_restored"))
            return

        names = self.list_widget.sample_names()
        previous = list(names)
        order = ReorderLogic.group_builder(names).natural_order(previous)
        self.list_widget.set_order(order)
        self._order_before_sort = previous
        self.sort_btn.setText(ui_text("reorder.undo_sort"))
        self.status_bar.show_message(ui_text("reorder.sorted"))

    def _on_save(self):
        selected = self.list_widget.get_checked_indices()
        if not selected:
            self.status_bar.show_message(ui_text("reorder.select_for_output"), "error")
            return

        save_path, _ = QFileDialog.getSaveFileName(
            self, ui_text("reorder.save_title"), "", ui_text("reorder.save_filter"),
        )
        if not save_path:
            return

        try:
            self.logic.save_reordered(save_path, selected)

            self.status_bar.show_message(ui_text("reorder.saved", count=len(selected), path=save_path), "success")
        except Exception as e:
            self.status_bar.show_message(ui_text("reorder.save_failed"), "error", str(e))

    def _on_reset(self):
        if self.logic.data is None or self.logic.names is None:
            self.status_bar.show_message(ui_text("reorder.load_first"), "error")
            return

        cols = self.logic.columns_per_group
        num_groups = len(self.logic.data.columns) // cols  # type: ignore
        group_names = []
        for i in range(num_groups):
            col_idx = cols * i
            name = str(self.logic.names[col_idx]) if col_idx < len(self.logic.names) else f"列组 {i}"
            group_names.append(name)
        self._populate_list(group_names)
        self.status_bar.show_message(ui_text("reorder.order_reset"))

    def _on_edit_structure(self):
        """打开编辑组结构对话框。"""
        if self.logic.data is None:
            self.status_bar.show_message(ui_text("reorder.load_first"), "error")
            return

        dlg = GroupStructureDialog(self.logic, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            # 刷新主列表
            if self.logic.names is not None and self.logic.data is not None:
                num_groups = len(self.logic.data.columns) // self.logic.original_columns_per_group  # type: ignore
                group_names = []
                for i in range(num_groups):
                    col_idx = self.logic.original_columns_per_group * i
                    name = (str(self.logic.names[col_idx])
                            if col_idx < len(self.logic.names) else f"列组 {i}")
                    group_names.append(name)
                self._populate_list(group_names)

            self.cols_spin.setValue(self.logic.columns_per_group)
            self.status_bar.show_message(ui_text("reorder.structure_updated"), "success")

    def _on_item_clicked(self, original_idx: int, current_row: int):
        detail = self.logic.get_group_detail(original_idx, current_row)
        self.detail_text.setPlainText(detail)

    def _on_export_groups(self):
        if self.logic.data is None:
            self.status_bar.show_message(ui_text("reorder.load_first"), "error")
            return

        selected = self.list_widget.get_checked_indices()
        if not selected:
            self.status_bar.show_message(ui_text("reorder.select_for_output"), "error")
            return
        names = self.list_widget.sample_names()
        dlg = GroupSelectionDialog([names[sample] for sample in selected], self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            code = dlg.get_code()
            CodeDialog(code, self).exec()


# ============================================================================
# 入口
# ============================================================================

def main():
    """解析界面语言和 Qt 参数，启动独立样品重排工具。"""
    parser = argparse.ArgumentParser()
    parser.add_argument("--language", choices=LANGUAGES, default=DEFAULT_LANGUAGE)
    args, qt_args = parser.parse_known_args()
    set_language(args.language)
    app = QApplication(qt_application_args([sys.argv[0], *qt_args]))
    app.setStyle("Fusion")
    configure_fonts(app)
    window = ReorderMainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
