"""在父数据集的样品号上编辑重排顺序和可选分组草稿。"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from PySide6.QtCore import QItemSelectionModel, QSignalBlocker, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QDropEvent, QKeyEvent
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QFrame, QHBoxLayout, QHeaderView,
    QListWidget, QListWidgetItem, QSpinBox, QSplitter, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from plotlib_gui.i18n import ui_text
from plotlib_gui.panels.data_views import CellReader, DataPreview
from plotlib_gui.theme.qt_theme import ElidedLabel, make_action_button, make_dialog_footer, make_label, plain_tooltip
from plotlib_gui.view_types import GroupConfigValues, GroupOptions, GroupPlanner, PreviewColumnItem, SampleItem


@dataclass
class _DraftGroup:
    name: str
    options: GroupOptions


class _SampleOrder(QListWidget):
    order_changed = Signal()

    def dropEvent(self, event: QDropEvent):
        super().dropEvent(event)
        if event.isAccepted():
            self.order_changed.emit()

    def keyPressEvent(self, event: QKeyEvent):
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


class ReorderDialog(QDialog):
    """提交有序的父样品号和编组配置，成功后由接线层关闭。"""

    # Qt 会重排 dict 参数的键，通过 object 传递分组配置以保留组序。
    submit_requested = Signal(int, list, object)

    def __init__(self, parent: QWidget | None = None, *, for_existing_dataset: bool = False):
        super().__init__(parent)
        self._for_existing_dataset = for_existing_dataset
        self._existing_names: set[str] = set()
        title = ui_text("reorder.group_title" if for_existing_dataset else "derive.title")
        self.setWindowTitle(title)
        self.setObjectName("groupCreateDialog" if for_existing_dataset else "reorderDialog")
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
        hint = make_label(ui_text("group_create.dataset_hint" if for_existing_dataset else "derive.dataset_hint"), "status")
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
        self._submit = make_action_button(ui_text("group_create.submit" if for_existing_dataset else "derive.submit"), primary=True)
        self._submit.setDefault(True)
        self._submit.clicked.connect(self._submit_draft)
        buttons.addWidget(self._submit)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(16)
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
        hint = make_label(ui_text("group_create.sample_hint" if self._for_existing_dataset else "derive.hint"), "status")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        order_actions = QHBoxLayout()
        order_actions.setSpacing(8)
        self._sort = make_action_button(ui_text("reorder.sort"), compact=True)
        self._sort.clicked.connect(self._sort_or_restore)
        self._reset = make_action_button(ui_text("reorder.reset"), compact=True)
        self._reset.clicked.connect(self._reset_order)
        order_actions.addWidget(self._sort)
        order_actions.addWidget(self._reset)
        order_actions.addStretch()
        layout.addLayout(order_actions)

        self._sample_list = _SampleOrder()
        self._sample_list.setProperty("role", "reorderChecklist")
        self._sample_list.setAccessibleName(ui_text("reorder.samples"))
        self._sample_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._sample_list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self._sample_list.setDragDropOverwriteMode(False)
        self._sample_list.setDefaultDropAction(Qt.DropAction.MoveAction)
        self._sample_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._sample_list.itemChanged.connect(self._refresh)
        self._sample_list.currentItemChanged.connect(self._refresh)
        self._sample_list.itemSelectionChanged.connect(self._refresh)
        self._sample_list.order_changed.connect(self._order_changed)
        layout.addWidget(self._sample_list, 1)

        selection = QHBoxLayout()
        selection.setSpacing(8)
        for key, state in (("reorder.select_all", True), ("reorder.clear", False), ("reorder.invert", None)):
            button = make_action_button(ui_text(key), compact=True)
            button.clicked.connect(lambda _clicked=False, state=state: self._set_checked(state))
            selection.addWidget(button)
        selection.addStretch()
        layout.addLayout(selection)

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
        hint = make_label(ui_text("derive.group_hint"), "status")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        controls = QHBoxLayout()
        controls.setSpacing(8)
        self._mode = QComboBox()
        self._mode.setAccessibleName(ui_text("reorder.group_method"))
        self._mode.addItem(ui_text("reorder.fixed_size"), "size")
        self._mode.addItem(ui_text("reorder.fixed_count"), "groups")
        self._mode.currentIndexChanged.connect(self._refresh)
        self._amount = QSpinBox()
        self._amount.setRange(1, 1)
        self._apply_grouping = make_action_button(ui_text("reorder.split"), compact=True)
        self._apply_grouping.clicked.connect(self._split_groups)
        controls.addWidget(self._mode)
        controls.addWidget(self._amount)
        controls.addWidget(self._apply_grouping)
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
        header = self._groups.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        for column, width in ((0, 104), (1, 61), (3, 84)):
            self._groups.setColumnWidth(column, width)
        self._groups.itemChanged.connect(self._group_edited)
        self._groups.itemSelectionChanged.connect(self._refresh)
        layout.addWidget(self._groups, 1)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self._add_group = make_action_button(ui_text("reorder.add_group"), compact=True)
        self._add_group.setToolTip(ui_text("derive.manual_hint"))
        self._add_group.clicked.connect(self._append_group)
        self._remove_group = make_action_button(ui_text("derive.remove_group"), compact=True)
        self._remove_group.clicked.connect(self._delete_group)
        actions.addWidget(self._add_group)
        actions.addWidget(self._remove_group)
        actions.addStretch()
        layout.addLayout(actions)
        return panel

    def set_dataset(self, dataset_id: int, name: str):
        """同一编号时更新来源名称并保留草稿，切换编号时清除原数据和草稿。"""
        if dataset_id != self._dataset:
            self._natural.clear()
            self._existing_names.clear()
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
        with QSignalBlocker(self._sample_list):
            for item in self._sample_items():
                keep = item.checkState() != Qt.CheckState.Checked if checked is None else checked
                item.setCheckState(Qt.CheckState.Checked if keep else Qt.CheckState.Unchecked)
        self._refresh()

    def _order_changed(self):
        positions = {sample: index for index, sample in enumerate(self._ordered_samples())}
        for group in self._draft:
            group.options["num"].sort(key=positions.__getitem__)
        self._render_groups()

    def _open_preview(self):
        item = self._sample_list.currentItem()
        if item is None or self._preview_reader is None:
            return
        sample = self._sample_id(item)
        dialog = DataPreview(self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.set_dataset(self._dataset, self._names[sample])
        dialog.set_columns([column for column in self._preview_columns if column["sample"] == sample])
        dialog.set_source(self._preview_rows, self._preview_reader)
        dialog.open()

    def _plan(
        self, samples: list[int], *, groups: int | None = None, size: int | None = None,
    ) -> GroupConfigValues | None:
        if self._planner is None or not samples:
            return None
        try:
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
            self._draft = [_DraftGroup(name, {**options, "num": options["num"].copy()}) for name, options in plan.items()]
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
        show_styles = self._linestyles.isChecked()
        with QSignalBlocker(self._groups):
            self._groups.setRowCount(len(self._draft))
            for row, group in enumerate(self._draft):
                self._groups.setItem(row, 0, QTableWidgetItem(group.name))
                members = [f"{sample} · {self._names[sample]}" for sample in group.options["num"]]
                style = str(group.options.get("linestyle", "—")) if show_styles else "—"
                for column, label in ((1, str(len(members))), (2, ", ".join(members)), (3, style)):
                    cell = QTableWidgetItem(label)
                    flags = Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled
                    if column == 3 and not show_styles:
                        flags &= ~Qt.ItemFlag.ItemIsEnabled
                    cell.setFlags(flags)
                    cell.setToolTip(plain_tooltip("\n".join(members) if column == 2 else label))
                    self._groups.setItem(row, column, cell)
        self._refresh()

    def _group_edited(self, item: QTableWidgetItem):
        if item.column() == 0:
            self._draft[item.row()].name = item.text()
            self._refresh()

    def _validation(self, checked: set[int]) -> str:
        names = Counter(group.name.strip() for group in self._draft)
        duplicates = [name for name, count in names.items() if name and count > 1]
        taken = [name for name in names if name in self._existing_names]
        with QSignalBlocker(self._groups):
            for row, group in enumerate(self._draft):
                name = group.name.strip()
                cell = self._groups.item(row, 0)
                if cell is not None:
                    error = (not name or names[name] > 1 or name in self._existing_names
                             or not checked.issuperset(group.options["num"]))
                    cell.setForeground(QBrush(QColor("#9f2d20")) if error else QBrush())
        if duplicates:
            return ui_text("reorder.duplicate_names", names=", ".join(duplicates))
        if taken:
            return ui_text("group_create.existing_names", names=", ".join(taken))
        if "" in names:
            return ui_text("reorder.empty_name")
        for group in self._draft:
            if not checked.issuperset(group.options["num"]):
                return ui_text("derive.group_unchecked", name=group.name)
        return ""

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
        self._apply_grouping.setText(ui_text("derive.regroup" if self._draft else "reorder.split"))
        self._add_group.setEnabled(has_planner and bool(self._manual_samples()))
        self._remove_group.setEnabled(0 <= self._groups.currentRow() < len(self._draft))
        self._sort.setEnabled(len(self._natural) > 1 and set(self._natural) == self._names.keys())
        self._sort.setText(ui_text("reorder.undo_sort" if self._before_sort is not None else "reorder.sort"))
        self._reset.setEnabled(self._initial != self._ordered_samples())
        has_groups = bool(self._draft) or not self._for_existing_dataset
        self._submit.setEnabled(self._dataset is not None and bool(checked) and has_groups and not error)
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
            if self._for_existing_dataset:
                self._sample_detail.setText(ui_text("common.sample_no", sample=sample))
            elif sample in checked:
                self._sample_detail.setText(ui_text("derive.detail_position", id=sample, position=checked.index(sample) + 1))
            else:
                self._sample_detail.setText(ui_text("derive.detail_excluded", id=sample))
            self._preview.setEnabled(self._preview_reader is not None and any(
                column["sample"] == sample for column in self._preview_columns
            ))

    def _submit_draft(self):
        if self._dataset is None or not self._submit.isEnabled():
            return
        config: GroupConfigValues = {}
        for group in self._draft:
            options: GroupOptions = {**group.options, "num": group.options["num"].copy()}
            if not self._linestyles.isChecked() and "linestyle" in options:
                del options["linestyle"]
            config[group.name.strip()] = options
        self._emit_submission(self._dataset, config)

    def _emit_submission(self, dataset_id: int, config: GroupConfigValues):
        self.submit_requested.emit(dataset_id, self._checked_samples(), config)


class GroupCreateDialog(ReorderDialog):
    """在当前数据集上批量新增分组，按预览行序和原样品号提交。"""

    create_requested = Signal(int, object)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent, for_existing_dataset=True)

    def set_existing_group_names(self, names: Sequence[str]):
        """更新重名校验基准，保留已有草稿。"""
        self._existing_names = set(names)
        self._refresh()

    def _emit_submission(self, dataset_id: int, config: GroupConfigValues):
        self.create_requested.emit(dataset_id, config)
