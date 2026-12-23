"""在父数据集的样品号上编辑重排顺序和可选分组草稿。"""

from collections import Counter
from collections.abc import Iterable, Sequence
from copy import deepcopy
from dataclasses import dataclass
from functools import partial
from typing import Literal

from PySide6.QtCore import QEvent, QItemSelectionModel, QModelIndex, QPersistentModelIndex, QPoint, QRect, QSignalBlocker, QTimer, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QDropEvent, QFont, QFontDatabase, QKeyEvent, QMouseEvent, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QFrame, QGridLayout, QHBoxLayout, QHeaderView,
    QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox, QPushButton, QScrollArea, QSizePolicy, QSpinBox, QSplitter, QStyle,
    QStyleOptionViewItem,
    QStyledItemDelegate, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from plotlib_gui.i18n import ui_count, ui_text
from plotlib_gui.panels.dash_pattern import DashPatternField
from plotlib_gui.panels.data_views import CellReader, DataPreview
from plotlib_gui.panels.form_fields import ColorField, STYLE_LABELS, style_icon
from plotlib_gui.theme.qt_theme import (
    ElidedLabel, FormGrid, make_action_button, make_dialog_footer, make_input_row, make_label, plain_tooltip,
)
from plotlib_gui.view_types import GroupConfigValues, GroupOptions, GroupPlanner, LineStyleValue, PreviewColumnItem, SampleItem


@dataclass
class _DraftGroup:
    """保留有效配置，以及可能尚未填完的虚线输入。"""

    name: str
    options: GroupOptions
    original_name: str | None = None
    dash_draft: tuple[str, ...] | None = None
    dash_incomplete: bool = False


def _linestyle_label(style: LineStyleValue) -> str:
    key = STYLE_LABELS["linestyle"].get(style) if isinstance(style, str) else None
    return ui_text(key) if key is not None else str(style)


class _SampleOrder(QListWidget):
    order_changed = Signal()
    toggle_selected_checks = Signal()

    def selectionCommand(self, index: QModelIndex | QPersistentModelIndex, event: QEvent | None = None):
        if isinstance(event, QMouseEvent) and event.button() == Qt.MouseButton.RightButton:
            # 右键选区由菜单落点确定，避免默认行为把已有多选收成单选。
            return QItemSelectionModel.SelectionFlag.NoUpdate
        return super().selectionCommand(index, event)

    def dropEvent(self, event: QDropEvent):
        super().dropEvent(event)
        if event.isAccepted():
            self.order_changed.emit()

    def keyPressEvent(self, event: QKeyEvent):
        if (event.key() == Qt.Key.Key_Space and event.modifiers() == Qt.KeyboardModifier.NoModifier
                and len(self.selectedItems()) > 1):
            if not event.isAutoRepeat():
                self.toggle_selected_checks.emit()
            event.accept()
            return
        steps = {Qt.Key.Key_Up.value: -1, Qt.Key.Key_Down.value: 1}
        if event.modifiers() == Qt.KeyboardModifier.AltModifier and (step := steps.get(event.key())) is not None:
            row = self.currentRow()
            target = row + step
            if row >= 0 and 0 <= target < self.count():
                root = self.rootIndex()
                destination = target + 1 if step > 0 else target
                if self.model().moveRow(root, row, root, destination):
                    self.order_changed.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class _GroupMembersDelegate(QStyledItemDelegate):
    """绘制组成员徽标，保留表格原有的选中背景和辅助文本。"""

    _row_heights = (32, 32, 52, 74)
    _line_height = 22

    @classmethod
    def row_height(cls, count: int) -> int:
        return cls._row_heights[min(count, 3)]

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex):
        item = QStyleOptionViewItem(option)
        self.initStyleOption(item, index)
        item.text = ""
        style = item.widget.style() if item.widget is not None else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, item, painter, item.widget)

        members: list[tuple[int, str]] = index.data(Qt.ItemDataRole.UserRole) or []
        if not members:
            return
        selected = bool(item.state & QStyle.StateFlag.State_Selected)
        members_shown = members if len(members) <= 3 else members[:2]
        align = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        mono = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        mono.setPixelSize(11)
        mono.setWeight(QFont.Weight.DemiBold)

        painter.save()
        try:
            painter.setClipRect(item.rect, Qt.ClipOperation.IntersectClip)
            painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
            painter.setFont(mono)
            badge_width = max(24, max(painter.fontMetrics().horizontalAdvance(str(sample)) for sample, _ in members_shown) + 8)
            x = item.rect.x() + 8
            lines = min(len(members), 3)
            y = item.rect.y() + (item.rect.height() - lines * self._line_height) // 2
            for sample, name in members_shown:
                badge = QRect(x, y + 2, badge_width, 18)
                painter.fillRect(badge, QColor(255, 255, 255, 42) if selected else QColor("#eff6ff"))
                painter.setPen(QColor("#ffffff" if selected else "#bfdbfe"))
                painter.drawRect(badge.adjusted(0, 0, -1, -1))
                painter.setPen(QColor("#ffffff" if selected else "#1e40af"))
                painter.setFont(mono)
                painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, str(sample))

                name_x = badge.x() + badge.width() + 6
                name_rect = QRect(name_x, y, max(0, item.rect.right() - name_x - 7), self._line_height)
                painter.setPen(QColor("#ffffff" if selected else "#0f172a"))
                painter.setFont(item.font)
                text = painter.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, name_rect.width())
                painter.drawText(name_rect, align, text)
                y += self._line_height
            if len(members) > 3:
                painter.setPen(QColor("#dbeafe" if selected else "#475569"))
                label = ui_text("reorder.members_more", count=len(members) - len(members_shown))
                rect = QRect(x, y, max(0, item.rect.width() - 16), self._line_height)
                text = painter.fontMetrics().elidedText(label, Qt.TextElideMode.ElideRight, rect.width())
                painter.drawText(rect, align, text)
        finally:
            painter.restore()


class ReorderDialog(QDialog):
    """提交有序的父样品号和编组配置，成功后由接线层关闭。"""

    # Qt 会重排 dict 参数的键，通过 object 传递分组配置以保留组序。
    submit_requested = Signal(int, list, object)
    _is_workbench = False

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        title_key = "group_workbench.title" if self._is_workbench else "derive.title"
        title = ui_text(title_key)
        self.setWindowTitle(title)
        self.setObjectName("groupWorkbenchDialog" if self._is_workbench else "reorderDialog")
        self.setProperty("role", "formDialog")
        self.resize(1080, 660)
        self.setMinimumSize(905, 570)

        self._dataset: int | None = None
        self._dataset_name = ""
        self._names: dict[int, str] = {}
        self._initial: list[int] = []
        self._natural: list[int] = []
        self._before_sort: list[int] | None = None
        self._planner: GroupPlanner | None = None
        self._draft: list[_DraftGroup] = []
        self._planner_error = ""
        self._preview_columns: list[PreviewColumnItem] = []
        self._preview_rows = 0
        self._preview_reader: CellReader | None = None

        self._source = ElidedLabel()
        self._source.setProperty("role", "status")
        self._source.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        heading = QHBoxLayout()
        heading.setSpacing(16)
        heading.addWidget(make_label(title, "heading"))
        heading.addWidget(self._source, 1)
        hint_key = "group_workbench.dataset_hint" if self._is_workbench else "derive.dataset_hint"
        hint = make_label(ui_text(hint_key), "status")
        hint.setWordWrap(True)

        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        split.setHandleWidth(24)
        split.addWidget(self._sample_panel())
        split.addWidget(self._group_panel())
        split.setSizes([380, 630])

        self._summary = make_label("", "status")
        self._summary.setWordWrap(True)
        footer, buttons = make_dialog_footer()
        buttons.addWidget(self._summary, 1)
        cancel = make_action_button(ui_text("common.cancel"))
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        submit_key = "group_workbench.save" if self._is_workbench else "derive.submit"
        self._submit = make_action_button(ui_text(submit_key), primary=True)
        self._submit.setDefault(True)
        self._submit.clicked.connect(self._submit_draft)
        buttons.addWidget(self._submit)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(8)
        layout.addLayout(heading)
        layout.addWidget(hint)
        layout.addWidget(split, 1)
        layout.addWidget(footer)
        self._refresh()

    def _sample_panel(self) -> QFrame:
        panel = QFrame()
        panel.setProperty("role", "section")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(8)
        layout.addWidget(make_label(ui_text("reorder.samples"), "formHeading"))
        hint = make_label(ui_text("group_workbench.sample_hint" if self._is_workbench else "derive.hint"), "status")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        order_actions = QHBoxLayout()
        order_actions.setSpacing(8)
        self._sort = make_action_button(ui_text("reorder.sort"), compact=True)
        self._sort.clicked.connect(self._sort_or_restore)
        self._reset = make_action_button(ui_text("reorder.reset"), compact=True)
        self._reset.clicked.connect(self._reset_order)
        if self._is_workbench:
            for button in (self._sort, self._reset):
                button.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
                order_actions.addWidget(button, 1)
        else:
            order_actions.addWidget(self._sort)
            order_actions.addWidget(self._reset)
            order_actions.addStretch()
        layout.addLayout(order_actions)

        self._sample_list = _SampleOrder()
        self._sample_list.setProperty("role", "reorderChecklist")
        self._sample_list.setAccessibleName(ui_text("reorder.samples"))
        self._sample_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._sample_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._sample_list.customContextMenuRequested.connect(self._open_sample_menu)
        self._sample_list.toggle_selected_checks.connect(self._toggle_selected_checks)
        self._sample_list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self._sample_list.setDragDropOverwriteMode(False)
        self._sample_list.setDefaultDropAction(Qt.DropAction.MoveAction)
        self._sample_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._sample_list.itemChanged.connect(self._refresh)
        self._sample_list.currentItemChanged.connect(self._refresh)
        self._sample_list.itemSelectionChanged.connect(self._refresh)
        self._sample_list.order_changed.connect(self._order_changed)
        layout.addWidget(self._sample_list, 1)

        layout.addLayout(self._sample_actions())

        self._sample_name = ElidedLabel()
        self._sample_name.setProperty("role", "formHeading")
        self._sample_detail = make_label("", "status")
        details = QHBoxLayout()
        details.setSpacing(8)
        details.addWidget(self._sample_detail, 1)
        self._preview = make_action_button(ui_text("derive.sample_values"), compact=True)
        self._preview.clicked.connect(self._open_preview)
        details.addWidget(self._preview)
        layout.addWidget(self._sample_name)
        layout.addLayout(details)
        return panel

    def _check_buttons(self) -> list[QPushButton]:
        buttons: list[QPushButton] = []
        for key, state in (("reorder.select_all", True), ("reorder.clear", False), ("reorder.invert", None)):
            button = make_action_button(ui_text(key), compact=True)
            button.clicked.connect(lambda _clicked=False, state=state: self._set_checked(state))
            buttons.append(button)
        return buttons

    def _sample_actions(self) -> QHBoxLayout | QGridLayout:
        selection = QHBoxLayout()
        selection.setSpacing(8)
        for button in self._check_buttons():
            selection.addWidget(button)
        selection.addStretch()
        return selection

    def _group_panel(self) -> QFrame:
        panel = QFrame()
        panel.setProperty("role", "section")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(8)
        heading = QHBoxLayout()
        heading.setSpacing(8)
        heading.addWidget(make_label(ui_text("derive.grouping"), "formHeading"))
        heading.addStretch()
        self._linestyles = QCheckBox(ui_text("reorder.auto_linestyles"))
        self._linestyles.setChecked(True)
        self._linestyles.toggled.connect(self._update_styles)
        heading.addWidget(self._linestyles)
        layout.addLayout(heading)
        hint = make_label(ui_text("group_workbench.group_hint" if self._is_workbench else "derive.group_hint"), "status")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self._mode = QComboBox()
        self._mode.setAccessibleName(ui_text("reorder.group_method"))
        self._mode.addItem(ui_text("reorder.fixed_size"), "size")
        self._mode.addItem(ui_text("reorder.fixed_count"), "groups")
        self._mode.currentIndexChanged.connect(self._refresh)
        self._amount = QSpinBox()
        self._amount.setRange(1, 1)
        self._apply_grouping = make_action_button(ui_text("reorder.split"), compact=True)
        self._apply_grouping.clicked.connect(self._split_groups)
        controls = make_input_row((self._mode, 0), (self._amount, 0), (self._apply_grouping, 0))
        controls.addStretch()
        layout.addLayout(controls)

        self._groups = QTableWidget(0, 4)
        self._groups.setProperty("role", "reorderTable")
        self._groups.setAccessibleName(ui_text("reorder.group_preview"))
        self._groups.setHorizontalHeaderLabels([ui_text(key) for key in (
            "reorder.group_name", "reorder.samples_count", "reorder.members", "reorder.linestyle",
        )])
        self._groups.setWordWrap(False)
        self._groups.verticalHeader().hide()
        self._groups.verticalHeader().setDefaultSectionSize(32)
        self._groups.setItemDelegateForColumn(2, _GroupMembersDelegate(self._groups))
        header = self._groups.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        for column, width in ((0, 104), (1, 61), (3, 84)):
            self._groups.setColumnWidth(column, width)
        self._groups.itemChanged.connect(self._group_edited)
        self._groups.itemSelectionChanged.connect(self._refresh)
        layout.addWidget(self._groups, 1)

        self._add_group = make_action_button(ui_text("reorder.add_group"), compact=True)
        self._add_group.setToolTip(ui_text("group_workbench.member_order" if self._is_workbench else "derive.manual_hint"))
        self._add_group.clicked.connect(self._append_group)
        self._remove_group = make_action_button(ui_text("derive.remove_group"), compact=True)
        self._remove_group.clicked.connect(self._delete_group)
        layout.addLayout(self._group_actions())
        return panel

    def _group_actions(self) -> QHBoxLayout:
        actions = QHBoxLayout()
        actions.setSpacing(8)
        actions.addWidget(self._add_group)
        actions.addWidget(self._remove_group)
        actions.addStretch()
        return actions

    def set_dataset(self, dataset_id: int | None, name: str):
        """同一编号时更新来源名称并保留草稿，切换编号时清除原数据和草稿。"""
        if dataset_id != self._dataset:
            self._natural.clear()
            self._planner = None
            self.set_preview_source([], 0, None)
            self.set_samples([])
        self._dataset = dataset_id
        self._dataset_name = name
        self._source.set_full_text(name)
        self._refresh()

    def set_samples(self, samples: Sequence[SampleItem]):
        """用父样品号填充列表，并按传入次序初始化。"""
        self._names = {sample["id"]: sample["name"] for sample in samples}
        self._initial = list(self._names)
        self._before_sort = None
        self._draft.clear()
        self._planner_error = ""
        self._set_order(self._initial, reset_checked=True)

    def set_natural_order(self, order: list[int]):
        """回填接线层计算的自然排序结果。"""
        self._natural = order.copy()
        self._refresh()

    def preselect_samples(self, ids: Sequence[int]):
        """按传入的实际样品号顺序排在前面并勾选，忽略重复和未知编号。

        其余样品取消勾选并保留相对顺序，用户仍可调整重排顺序和选区。
        """
        checked = dict.fromkeys(sample for sample in ids if sample in self._names)
        order = [*checked, *(sample for sample in self._ordered_samples() if sample not in checked)]
        self._before_sort = None
        self._set_order(order)
        self._check_samples(checked, select=True)

    def set_group_planner(self, planner: GroupPlanner):
        """注入按父样品号切分的配置生成回调。"""
        self._planner = planner
        self._refresh()

    def set_preview_source(self, columns: Sequence[PreviewColumnItem], row_count: int, read_value: CellReader | None):
        """提供数值预览的列元数据和单元格读取回调。"""
        self._preview_columns = [column.copy() for column in columns]
        self._preview_rows = row_count
        self._preview_reader = read_value
        self._refresh()

    @staticmethod
    def _sample_id(item: QListWidgetItem) -> int:
        return item.data(Qt.ItemDataRole.UserRole)

    def _sample_items(self) -> list[QListWidgetItem]:
        return [self._sample_list.item(row) for row in range(self._sample_list.count())]

    def _ordered_samples(self) -> list[int]:
        return [self._sample_id(item) for item in self._sample_items()]

    def _checked_samples(self) -> list[int]:
        return [self._sample_id(item) for item in self._sample_items() if item.checkState() == Qt.CheckState.Checked]

    def _set_order(self, order: Sequence[int], *, reset_checked: bool = False):
        current = self._sample_list.currentItem()
        focused_id = self._sample_id(current) if current is not None else None
        checked = set(order) if reset_checked else set(self._checked_samples())
        selected = {self._sample_id(item) for item in self._sample_list.selectedItems()}
        with QSignalBlocker(self._sample_list):
            self._sample_list.clear()
            for sample in order:
                name = self._names[sample]
                item = QListWidgetItem(name, self._sample_list)
                item.setData(Qt.ItemDataRole.UserRole, sample)
                item.setToolTip(plain_tooltip(ui_text("common.sample_no", sample=sample) + " · " + name))
                item.setFlags((item.flags() | Qt.ItemFlag.ItemIsDragEnabled) & ~Qt.ItemFlag.ItemIsDropEnabled)
                item.setCheckState(Qt.CheckState.Checked if sample in checked else Qt.CheckState.Unchecked)
                item.setSelected(sample in selected)
                if sample == focused_id:
                    self._sample_list.setCurrentItem(item, QItemSelectionModel.SelectionFlag.NoUpdate)
            if order and self._sample_list.currentItem() is None:
                self._sample_list.setCurrentRow(0)
        self._order_changed()

    def _sort_or_restore(self):
        if self._before_sort is None:
            self._before_sort = self._ordered_samples()
            self._set_order(self._natural)
        else:
            order, self._before_sort = self._before_sort, None
            self._set_order(order)

    def _reset_order(self):
        self._before_sort = None
        self._set_order(self._initial)

    def _set_checked(self, checked: bool | None):
        self._set_check_state(self._sample_items(), checked)

    def _set_check_state(self, items: Iterable[QListWidgetItem], checked: bool | None):
        with QSignalBlocker(self._sample_list):
            for item in items:
                keep = item.checkState() != Qt.CheckState.Checked if checked is None else checked
                item.setCheckState(Qt.CheckState.Checked if keep else Qt.CheckState.Unchecked)
        self._refresh()

    def _toggle_selected_checks(self):
        items = self._sample_list.selectedItems()
        checked = any(item.checkState() != Qt.CheckState.Checked for item in items)
        self._set_check_state(items, checked)

    def _check_samples(self, ids: Iterable[int], *, select: bool = False):
        wanted = set(ids)
        with QSignalBlocker(self._sample_list):
            first = None
            for item in self._sample_items():
                checked = self._sample_id(item) in wanted
                item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
                if select:
                    item.setSelected(checked)
                    if checked and first is None:
                        first = item
            if first is not None:
                self._sample_list.setCurrentItem(first, QItemSelectionModel.SelectionFlag.NoUpdate)
                self._sample_list.scrollToItem(first)
        self._refresh()

    def _order_changed(self):
        positions = {sample: index for index, sample in enumerate(self._ordered_samples())}
        for group in self._draft:
            group.options["num"].sort(key=positions.__getitem__)
        self._render_groups()

    def _open_sample_menu(self, position: QPoint):
        if (menu := self._sample_menu(position)) is not None:
            menu.exec(self._sample_list.viewport().mapToGlobal(position))
            menu.deleteLater()

    def _sample_menu(self, position: QPoint) -> QMenu | None:
        item = self._sample_list.itemAt(position)
        if item is None:
            return None
        if not item.isSelected():
            self._sample_list.setCurrentItem(item, QItemSelectionModel.SelectionFlag.ClearAndSelect)
        items = [item for item in self._sample_items() if item.isSelected()]
        samples = [self._sample_id(item) for item in items]
        checked_count = sum(item.checkState() == Qt.CheckState.Checked for item in items)
        suffix = "one" if len(items) == 1 else "other"
        menu = QMenu(self)
        menu.addAction(ui_text(f"reorder.check_selected.{suffix}", count=len(items)),
                       lambda: self._set_check_state(items, True)).setEnabled(checked_count < len(items))
        menu.addAction(ui_text(f"reorder.uncheck_selected.{suffix}", count=len(items)),
                       lambda: self._set_check_state(items, False)).setEnabled(checked_count > 0)
        menu.addAction(ui_text(f"reorder.check_only_selected.{suffix}", count=len(items)),
                       lambda: self._check_samples(samples))
        menu.addSeparator()
        targets = set(samples)
        menu.addAction(ui_text("reorder.preview_selected"), lambda: self._preview_selection(samples)).setEnabled(
            self._preview_reader is not None and any(column["sample"] in targets for column in self._preview_columns)
        )
        return menu

    def _preview_selection(self, samples: Sequence[int]):
        positions = {sample: index for index, sample in enumerate(self._ordered_samples())}
        columns = sorted(self._preview_columns, key=lambda column: positions.get(column["sample"], len(positions)))
        self._show_preview(self._dataset_name, columns, samples=samples)

    def _open_preview(self):
        item = self._sample_list.currentItem()
        if item is None:
            return
        sample = self._sample_id(item)
        self._show_preview(self._names[sample], [column for column in self._preview_columns if column["sample"] == sample])

    def _show_preview(self, title: str, columns: Sequence[PreviewColumnItem], *, samples: Sequence[int] | None = None):
        if self._preview_reader is None or not columns:
            return
        dialog = DataPreview(self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.set_dataset(self._dataset, title)
        dialog.set_columns(columns)
        dialog.set_source(self._preview_rows, self._preview_reader)
        if samples is not None:
            dialog.set_selected_samples(samples)
        dialog.open()

    def _plan(
        self, samples: list[int], *, groups: int | None = None, size: int | None = None,
    ) -> GroupConfigValues | None:
        if self._planner is None or not samples:
            return None
        try:
            if self._is_workbench:
                plan = self._planner(samples, groups=groups, size=size, linestyles=self._linestyles.isChecked(),
                                     names=[group.name for group in self._draft])
            else:
                plan = self._planner(samples, groups=groups, size=size, linestyles=self._linestyles.isChecked())
        except ValueError as error:
            self._planner_error = str(error)
            self._refresh()
            return None
        self._planner_error = ""
        return plan

    def _split_groups(self):
        amount = self._amount.value()
        samples = self._checked_samples()
        plan = self._plan(samples, groups=amount) if self._mode.currentData() == "groups" else self._plan(samples, size=amount)
        if plan is not None:
            if not self._is_workbench:
                self._draft.clear()
            self._draft.extend(_DraftGroup(name, deepcopy(options)) for name, options in plan.items())
            self._render_groups()

    def _manual_samples(self) -> list[int]:
        assigned = {sample for group in self._draft for sample in group.options["num"]}
        selected = {self._sample_id(item) for item in self._sample_list.selectedItems()}
        return [sample for sample in self._checked_samples() if sample in selected and sample not in assigned]

    def _append_group(self):
        samples = self._manual_samples()
        if samples and (plan := self._plan(self._initial[:len(self._draft) + 1], size=1)):
            used = {group.name.strip() for group in self._draft}
            name = next(name for name in reversed(plan) if name not in used)
            options: GroupOptions = {**plan[name], "num": samples}
            self._draft.append(_DraftGroup(name, options))
            self._render_groups()

    def _delete_group(self):
        row = self._groups.currentRow()
        if 0 <= row < len(self._draft):
            del self._draft[row]
            self._planner_error = ""
            self._update_styles()

    def _update_styles(self):
        if self._linestyles.isChecked() and self._draft:
            plan = self._plan(self._initial[:len(self._draft)], size=1)
            if plan is not None:
                for group, options in zip(self._draft, plan.values(), strict=True):
                    if "linestyle" in options:
                        group.options["linestyle"] = options["linestyle"]
        self._render_groups()

    def _render_groups(self):
        show_styles = self._is_workbench or self._linestyles.isChecked()
        with QSignalBlocker(self._groups):
            self._groups.setRowCount(len(self._draft))
            for row, group in enumerate(self._draft):
                align = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
                name_cell = QTableWidgetItem(group.name)
                name_cell.setTextAlignment(align)
                self._groups.setItem(row, 0, name_cell)
                members = [(sample, self._names.get(sample, "")) for sample in group.options["num"]]
                plain = [f"{sample} · {name}" if sample in self._names else str(sample) for sample, name in members]
                style = group.options.get("linestyle", "—") if show_styles else "—"
                line_label = _linestyle_label(style)
                for column, label in ((1, str(len(members))), (2, ", ".join(plain)), (3, line_label)):
                    cell = QTableWidgetItem(label)
                    cell.setTextAlignment(align)
                    flags = Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled
                    if column == 3 and not show_styles:
                        flags &= ~Qt.ItemFlag.ItemIsEnabled
                    cell.setFlags(flags)
                    if column == 2:
                        cell.setData(Qt.ItemDataRole.UserRole, members)
                        cell.setToolTip(plain_tooltip("\n".join(f"[{sample}]  {name}" for sample, name in members)))
                    else:
                        cell.setToolTip(plain_tooltip(label))
                    self._groups.setItem(row, column, cell)
                self._groups.setRowHeight(row, _GroupMembersDelegate.row_height(len(members)))
        self._refresh()

    def _group_edited(self, item: QTableWidgetItem):
        if item.column() == 0:
            self._draft[item.row()].name = item.text()
            self._refresh()

    def _validation(self, checked: set[int]) -> str:
        names = Counter(self._config_name(group) for group in self._draft)
        duplicates = [name for name, count in names.items() if name and count > 1]
        with QSignalBlocker(self._groups):
            for row, group in enumerate(self._draft):
                name = self._config_name(group)
                cell = self._groups.item(row, 0)
                if cell is not None:
                    error = (not name.strip() or names[name] > 1
                             or (not self._is_workbench and not checked.issuperset(group.options["num"])))
                    cell.setForeground(QBrush(QColor("#9f2d20")) if error else QBrush())
        if duplicates:
            return ui_text("reorder.duplicate_names", names=", ".join(duplicates))
        if any(not name.strip() for name in names):
            return ui_text("reorder.empty_name")
        if not self._is_workbench:
            for group in self._draft:
                if not checked.issuperset(group.options["num"]):
                    return ui_text("derive.group_unchecked", name=group.name)
        return ""

    def _config_name(self, group: _DraftGroup) -> str:
        return group.name if self._is_workbench else group.name.strip()

    def _refresh(self):
        checked = self._checked_samples()
        has_planner = self._planner is not None
        error = self._validation(set(checked))
        group_count = self._mode.currentData() == "groups"
        self._amount.setAccessibleName(ui_text("reorder.fixed_count" if group_count else "reorder.fixed_size"))
        if checked:
            self._amount.setMaximum(len(checked) if group_count else len(self._names))
        self._amount.setEnabled(has_planner and bool(checked))
        self._apply_grouping.setEnabled(has_planner and bool(checked))
        regroup = bool(self._draft) and not self._is_workbench
        self._apply_grouping.setText(ui_text("derive.regroup" if regroup else "reorder.split"))
        self._add_group.setEnabled(has_planner and bool(self._manual_samples()))
        self._remove_group.setEnabled(0 <= self._groups.currentRow() < len(self._draft))
        self._sort.setEnabled(len(self._natural) > 1 and set(self._natural) == self._names.keys())
        self._sort.setText(ui_text("reorder.undo_sort" if self._before_sort is not None else "reorder.sort"))
        self._reset.setEnabled(self._initial != self._ordered_samples())
        self._submit.setEnabled(self._dataset is not None and self._has_submittable_draft(checked) and not error)
        message = error or self._planner_error
        level = "error" if message else "info"
        if self._summary.property("level") != level:
            self._summary.setProperty("level", level)
            self._summary.style().unpolish(self._summary)
            self._summary.style().polish(self._summary)
        self._summary.setText(message or ui_text("reorder.group_summary", selected=len(checked), groups=len(self._draft)))

        current = self._sample_list.currentItem()
        if current is None:
            self._sample_name.set_full_text("")
            self._sample_detail.setText(ui_text("derive.details_empty"))
            self._preview.setEnabled(False)
        else:
            sample = self._sample_id(current)
            self._sample_name.set_full_text(self._names[sample])
            if self._is_workbench:
                self._sample_detail.setText(ui_text("common.sample_no", sample=sample))
            elif sample in checked:
                self._sample_detail.setText(ui_text("derive.detail_position", id=sample, position=checked.index(sample) + 1))
            else:
                self._sample_detail.setText(ui_text("derive.detail_excluded", id=sample))
            self._preview.setEnabled(self._preview_reader is not None and any(
                column["sample"] == sample for column in self._preview_columns
            ))

    def _has_submittable_draft(self, checked: list[int]) -> bool:
        return bool(checked)

    def _submit_draft(self):
        if self._dataset is None or not self._submit.isEnabled():
            return
        config: GroupConfigValues = {}
        for group in self._draft:
            options: GroupOptions = {**group.options, "num": group.options["num"].copy()}
            if not self._linestyles.isChecked() and "linestyle" in options:
                del options["linestyle"]
            config[group.name.strip()] = options
        self.submit_requested.emit(self._dataset, self._checked_samples(), config)


type _GroupStyle = Literal["color", "marker", "hatch"]
_KEEP_STYLE = "keep-original"


class _GroupNameDelegate(QStyledItemDelegate):
    name_edited = Signal()

    def createEditor(self, parent: QWidget, option: QStyleOptionViewItem,
                     index: QModelIndex | QPersistentModelIndex) -> QWidget:
        editor = super().createEditor(parent, option, index)
        if isinstance(editor, QLineEdit):
            editor.textEdited.connect(lambda _text: self.name_edited.emit())
        return editor


class GroupWorkbenchDialog(ReorderDialog):
    """维护指定数据集及分组方案的有序草稿，交给接线层一次保存。

    方案名为 ``None`` 时编辑待创建的草稿。应用已保存配置或切换绑定时，由接线层重新加载草稿。
    """

    save_scheme_requested = Signal(int, object, object)  # 数据集编号、方案名或 None、完整配置
    _is_workbench = True

    def __init__(self, parent: QWidget | None = None):
        self._saved: GroupConfigValues = {}
        self._dash_group: _DraftGroup | None = None
        self._scheme: str | None = None
        super().__init__(parent)
        self.setMinimumSize(955, 660)
        self.resize(1080, 690)

    def _sample_actions(self) -> QGridLayout:
        layout = QGridLayout()
        layout.setSpacing(8)
        for column in range(2):
            layout.setColumnStretch(column, 1)
        self._select_ungrouped = make_action_button(ui_text("group_workbench.select_ungrouped"), compact=True)
        self._select_ungrouped.clicked.connect(self._check_ungrouped)
        for index, button in enumerate([*self._check_buttons(), self._select_ungrouped]):
            button.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            layout.addWidget(button, index // 2, index % 2)
        return layout

    def _group_actions(self) -> QHBoxLayout:
        actions = QHBoxLayout()
        actions.setSpacing(8)
        self._remove_group.setText(ui_text("group_workbench.remove_group"))
        self._remove_group.setToolTip(ui_text("derive.remove_group"))
        self._update_members = make_action_button(ui_text("group_workbench.update_members"), compact=True)
        self._update_members.setToolTip(ui_text("group_workbench.member_order"))
        self._update_members.clicked.connect(self._use_checked_members)
        for button in (self._add_group, self._update_members, self._remove_group):
            actions.addWidget(button)
        actions.addStretch(1)
        self._move_up = make_action_button(ui_text("group_workbench.move_up"), compact=True)
        self._move_down = make_action_button(ui_text("group_workbench.move_down"), compact=True)
        self._move_up.setToolTip(ui_text("common.move_up"))
        self._move_down.setToolTip(ui_text("common.move_down"))
        self._move_up.clicked.connect(lambda: self._move_group(-1))
        self._move_down.clicked.connect(lambda: self._move_group(1))
        actions.addWidget(self._move_up)
        actions.addWidget(self._move_down)
        return actions

    def _group_panel(self) -> QFrame:
        panel = super()._group_panel()
        layout = panel.layout()
        assert isinstance(layout, QVBoxLayout)
        self._groups.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._groups.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._groups.setMinimumHeight(92)
        names = _GroupNameDelegate(self._groups)
        names.name_edited.connect(self._refresh)
        names.closeEditor.connect(lambda *_: QTimer.singleShot(0, self, self._refresh))
        self._groups.setItemDelegateForColumn(0, names)
        self._groups.currentCellChanged.connect(self._group_row_changed)

        self._style_panel = QWidget()
        styles = QHBoxLayout(self._style_panel)
        styles.setContentsMargins(0, 0, 0, 0)
        styles.setSpacing(16)
        left, right = FormGrid(), FormGrid()
        self._color = ColorField()
        self._color.changed.connect(lambda value: self._set_group_style("color", value))
        left.add_row(ui_text("common.color"), self._color)
        self._dash = DashPatternField()
        self._dash.mode.setAccessibleName(ui_text("common.line_style"))
        self._dash.changed.connect(self._read_dash)
        self._style_fields: dict[_GroupStyle, QComboBox] = {}
        fields: tuple[tuple[_GroupStyle, str, FormGrid], ...] = (
            ("marker", "common.marker", left),
            ("hatch", "common.hatch", right),
        )
        for field, key, form in fields:
            combo = QComboBox()
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(8)
            combo.activated.connect(partial(self._read_style, field))
            form.add_row(ui_text(key), combo)
            self._style_fields[field] = combo
        right.add_row(ui_text("common.line_style"), self._dash.mode)
        self._dash_scroll = QScrollArea()
        self._dash_scroll.setObjectName("plotStyleScroll")
        self._dash_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._dash_scroll.setWidgetResizable(True)
        self._dash_scroll.setWidget(self._dash)
        self._dash_scroll.viewport().setAutoFillBackground(False)
        self._dash.setAutoFillBackground(False)
        self._dash_scroll.hide()
        right.add_row(None, self._dash_scroll)
        styles.addLayout(left, 1)
        styles.addLayout(right, 1)
        styles.setAlignment(left, Qt.AlignmentFlag.AlignTop)
        styles.setAlignment(right, Qt.AlignmentFlag.AlignTop)
        layout.addWidget(make_label(ui_text("group_workbench.style"), "formHeading"))
        layout.addWidget(self._style_panel)
        return panel

    def set_dataset(self, dataset_id: int | None, name: str):
        """切换绑定时清空旧分组。同一编号只更新标题。"""
        if dataset_id != self._dataset:
            self._saved.clear()
            self._scheme = None
        super().set_dataset(dataset_id, name)
        self._update_source()

    def set_scheme(self, name: str | None):
        """在绑定数据集后指定方案。None 表示保存时新建方案。"""
        self._scheme = name
        self._update_source()

    def _update_source(self):
        if self._dataset is None:
            self._source.set_full_text("")
            return
        scheme = self._scheme if self._scheme is not None else ui_text("group_scheme.new")
        self._source.set_full_text(ui_text("group_workbench.source", dataset=self._dataset_name, scheme=scheme))

    def set_groups(self, config: GroupConfigValues):
        """以保存结果重新建立底稿，优先保留当前选中的组。"""
        selected = self._current_group()
        self._saved = deepcopy(config)
        self._draft = [_DraftGroup(name, deepcopy(options), original_name=name) for name, options in config.items()]
        self._planner_error = ""
        self._render_groups()
        self.select_group(selected.name if selected is not None else None)

    def set_samples(self, samples: Sequence[SampleItem]):
        """载入样品时默认取消勾选，已有组或显式预选由接线层定位。"""
        super().set_samples(samples)
        self._set_checked(False)

    def select_group(self, name: str | None):
        """定位已有组；空方案默认不勾选，有分组时新建勾选未分组样品。"""
        row = next((index for index, group in enumerate(self._draft) if group.name == name), -1)
        with QSignalBlocker(self._groups):
            self._groups.setCurrentCell(row, 0 if row >= 0 else -1)
        if row >= 0 and (item := self._groups.item(row, 0)) is not None:
            self._groups.scrollToItem(item)
            self._select_members(self._draft[row].options["num"])
        else:
            if self._draft:
                self._check_ungrouped()
            else:
                self._check_samples([], select=True)
            self._sample_list.setFocus()
        self._fill_group_styles()

    def preselect_samples(self, ids: Sequence[int]):
        """替换样品勾选并定位列表中的首个勾选项，保留样品和组内顺序。"""
        self._check_samples(ids, select=True)

    def has_changes(self) -> bool:
        """比较组序、成员序、已知样式和配置键。"""
        if [self._config_name(group) for group in self._draft] != list(self._saved):
            return True
        for group in self._draft:
            saved = self._saved[group.name]
            style, saved_style = group.options.get("linestyle"), saved.get("linestyle")
            if isinstance(style, (list, tuple)) and isinstance(saved_style, (list, tuple)):
                style, saved_style = tuple(style), tuple(saved_style)
            # 自定义字段随原来的分组行保留。名字和组序相同的行也可能被换过。
            if (
                group.dash_incomplete
                or group.original_name != group.name
                or group.options.keys() != saved.keys()
                or style != saved_style
                or any(group.options.get(key) != saved.get(key) for key in ("num", "color", "marker", "hatch"))
            ):
                return True
        return False

    def confirm_discard(self) -> bool:
        """有未保存的修改时询问一次，由调用方执行关窗或换绑。"""
        if not self.has_changes():
            return True
        dialog = QMessageBox(self)
        dialog.setWindowTitle(ui_text("group_workbench.title"))
        dialog.setText(ui_text("group_workbench.discard_prompt"))
        discard = dialog.addButton(ui_text("group_workbench.discard"), QMessageBox.ButtonRole.DestructiveRole)
        keep = dialog.addButton(ui_text("group_workbench.keep_editing"), QMessageBox.ButtonRole.RejectRole)
        keep.setProperty("variant", "neutral")
        discard.setProperty("variant", "danger")
        dialog.setDefaultButton(keep)
        dialog.setEscapeButton(keep)
        dialog.exec()
        accepted = dialog.clickedButton() is discard
        dialog.deleteLater()
        return accepted

    def reject(self):
        self._commit_group_name()
        if self.confirm_discard():
            super().reject()

    def _name_editor(self) -> QLineEdit | None:
        index = self._groups.model().index(self._groups.currentRow(), 0)
        editor = self._groups.indexWidget(index)
        return editor if isinstance(editor, QLineEdit) and not editor.isHidden() else None

    def _config_name(self, group: _DraftGroup) -> str:
        if group is self._current_group() and (editor := self._name_editor()) is not None:
            return editor.text()
        return group.name

    def _commit_group_name(self):
        if (editor := self._name_editor()) is not None:
            self._groups.commitData(editor)

    def _current_group(self) -> _DraftGroup | None:
        row = self._groups.currentRow()
        return self._draft[row] if 0 <= row < len(self._draft) else None

    def _group_row_changed(self, row: int, _column: int, previous: int, _previous_column: int):
        if row != previous:
            if (group := self._current_group()) is not None:
                self._select_members(group.options["num"])
            self._fill_group_styles()

    def _select_members(self, members: Iterable[int]):
        self._check_samples(members)
        first = next((item for item in self._sample_items() if item.checkState() == Qt.CheckState.Checked), None)
        if first is not None:
            self._sample_list.setCurrentItem(first, QItemSelectionModel.SelectionFlag.ClearAndSelect)
            self._sample_list.scrollToItem(first)

    def _preview_targets(self, checked: list[int]) -> list[int]:
        current = self._sample_list.currentItem()
        return checked or ([self._sample_id(current)] if current is not None else [])

    def _open_preview(self):
        targets = self._preview_targets(self._checked_samples())
        if targets:
            group = self._current_group()
            title = group.name if group is not None else self._dataset_name
            self._show_preview(title, self._preview_columns, samples=targets)

    def _group_membership(self) -> dict[int, list[str]]:
        groups: dict[int, list[str]] = {}
        for group in self._draft:
            for sample in group.options["num"]:
                groups.setdefault(sample, []).append(group.name)
        return groups

    def _check_ungrouped(self):
        self._select_members(self._names.keys() - self._group_membership().keys())

    def _update_membership_labels(self):
        groups = self._group_membership()
        with QSignalBlocker(self._sample_list):
            for item in self._sample_items():
                sample = self._sample_id(item)
                membership = " / ".join(groups.get(sample, ())) or ui_text("group_workbench.ungrouped")
                item.setText(f"{self._names[sample]} · {membership}")
                item.setToolTip(plain_tooltip(f"{sample} · {self._names[sample]}\n{membership}"))

    def _use_checked_members(self):
        group = self._current_group()
        members = self._checked_samples()
        if group is not None and members:
            group.options["num"] = members
            self._render_groups()

    def _move_group(self, offset: int):
        row = self._groups.currentRow()
        target = row + offset
        if 0 <= row < len(self._draft) and 0 <= target < len(self._draft):
            self._draft.insert(target, self._draft.pop(row))
            with QSignalBlocker(self._groups):
                self._groups.setCurrentCell(target, 0)
            self._render_groups()

    def _update_styles(self):
        # 自动线型只供后续生成，切换开关时保留草稿里的样式。
        self._refresh()

    def _order_changed(self):
        self._render_groups()

    def _manual_samples(self) -> list[int]:
        return self._checked_samples()

    def _append_group(self):
        if plan := self._plan(self._manual_samples(), groups=1):
            self._draft.extend(_DraftGroup(name, deepcopy(options)) for name, options in plan.items())
            self._render_groups()
            name = next(iter(plan))
            self.select_group(name)
            # 高亮刚加入的成员，清空勾选以便继续添加下一组。
            self._check_samples(plan[name]["num"], select=True)
            self._set_checked(False)

    def _delete_group(self):
        row = self._groups.currentRow()
        if 0 <= row < len(self._draft):
            del self._draft[row]
            self._planner_error = ""
            self._render_groups()

    def _render_groups(self):
        super()._render_groups()
        self._update_membership_labels()
        self._fill_group_styles()

    def _group_edited(self, item: QTableWidgetItem):
        super()._group_edited(item)
        if item.column() == 0:
            self._update_membership_labels()

    def _fill_group_styles(self):
        group = self._current_group()
        options = group.options if group is not None else None
        self._style_panel.setEnabled(options is not None)
        self._color.set_value(options.get("color") if options is not None else None)
        if group is not self._dash_group:
            self._dash_group = group
            if group is None:
                self._dash.set_value(None)
            else:
                style = "custom" if group.dash_incomplete else group.options.get("linestyle")
                self._dash.set_value(style, draft=group.dash_draft)
            self._resize_dash_editor()
            self._dash_scroll.verticalScrollBar().setValue(0)
            QTimer.singleShot(0, self, self._reveal_group_row)
        for field, combo in self._style_fields.items():
            active = options.get(field) if options is not None else None
            with QSignalBlocker(combo):
                combo.clear()
                combo.setToolTip(ui_text("group_workbench.marker_none_hint") if field == "marker" else "")
                combo.addItem(ui_text("common.default"), None)
                for value, label in STYLE_LABELS[field].items():
                    combo.addItem(style_icon(field, value), ui_text(label), value)
                if active is not None:
                    index = combo.findData(active) if isinstance(active, str) else -1
                    if index < 0:
                        combo.addItem(style_icon(field, active), ui_text("group_workbench.custom"), _KEEP_STYLE)
                        combo.setToolTip(plain_tooltip(f"{ui_text('common.custom_keep')} · {active}"))
                        index = combo.count() - 1
                    combo.setCurrentIndex(index)

    def _resize_dash_editor(self):
        visible = self._dash.mode.currentData() == "custom" and self._dash_group is not None
        if visible:
            self._dash_scroll.setFixedHeight(min(146, self._dash.sizeHint().height()))
        self._dash_scroll.setVisible(visible)

    def _reveal_group_row(self):
        if (item := self._groups.item(self._groups.currentRow(), 0)) is not None:
            self._groups.scrollToItem(item, QAbstractItemView.ScrollHint.EnsureVisible)

    def _read_dash(self):
        group = self._dash_group
        if group is None:
            return
        self._resize_dash_editor()
        if self._dash.mode.currentData() == "custom":
            group.dash_draft = self._dash.draft()
        group.dash_incomplete = not self._dash.input_complete()
        if not group.dash_incomplete:
            value = self._dash.value()
            if value is None:
                group.options.pop("linestyle", None)
            else:
                group.options["linestyle"] = value
            if (cell := self._groups.item(self._groups.currentRow(), 3)) is not None:
                label = _linestyle_label(group.options.get("linestyle", "—"))
                cell.setText(label)
                cell.setToolTip(plain_tooltip(label))
        self._refresh()

    def _read_style(self, field: _GroupStyle, _index: int):
        value = self._style_fields[field].currentData()
        if value != _KEEP_STYLE:
            self._set_group_style(field, value)

    def _set_group_style(self, field: _GroupStyle, value: str | None):
        if (group := self._current_group()) is not None:
            if value is None:
                if field in group.options:
                    del group.options[field]
            else:
                group.options[field] = value
            self._render_groups()

    def _refresh(self):
        super()._refresh()
        group = self._current_group()
        checked = self._checked_samples()
        targets = set(self._preview_targets(checked))
        self._preview.setEnabled(self._preview_reader is not None and any(
            column["sample"] in targets for column in self._preview_columns
        ))
        if checked:
            member_names = "\n".join(f"{sample} · {self._names[sample]}" for sample in checked)
            title = self._names[checked[0]] if len(checked) == 1 else ui_count("group_workbench.checked", len(checked))
            self._sample_name.set_full_text(title)
            numbers = ", ".join(map(str, checked[:3])) + (" …" if len(checked) > 3 else "")
            self._sample_detail.setText(ui_text("groups.members", samples=numbers))
            self._sample_detail.setToolTip(plain_tooltip(member_names))
        else:
            self._sample_detail.setToolTip("")
        self._select_ungrouped.setEnabled(bool(self._names))
        self._update_members.setEnabled(group is not None and bool(checked))
        row = self._groups.currentRow()
        self._move_up.setEnabled(row > 0)
        self._move_down.setEnabled(0 <= row < len(self._draft) - 1)

    def _has_submittable_draft(self, checked: list[int]) -> bool:
        return self.has_changes()

    def _validation(self, checked: set[int]) -> str:
        error = super()._validation(checked)
        if error:
            return error
        return next((ui_text("group_workbench.invalid_dash", name=group.name)
                     for group in self._draft if group.dash_incomplete), "")

    def _submit_draft(self):
        self._commit_group_name()
        if self._dataset is not None and self._submit.isEnabled():
            config = {group.name: deepcopy(group.options) for group in self._draft}
            self.save_scheme_requested.emit(self._dataset, self._scheme, config)
