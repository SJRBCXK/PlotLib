"""提供工作台的「数据集」「组」「图形」目录。

条目按数据集编号或绘图键跟踪身份。批次结构变化时重建目录，图窗状态可以按现有行局部刷新。
"""

from collections.abc import Mapping, Sequence
from typing import Literal

from PySide6.QtCore import (
    QEvent,
    QItemSelectionModel,
    QMetaMethod,
    QModelIndex,
    QObject,
    QPersistentModelIndex,
    QPoint,
    QPointF,
    QRect,
    QSignalBlocker,
    QSize,
    Qt,
    Signal,
    SignalInstance,
)
from PySide6.QtGui import (
    QBrush, QColor, QFont, QFontDatabase, QFontMetrics, QIcon, QKeyEvent, QMouseEvent, QPainter, QPalette, QPen, QPolygonF,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QStyle,
    QStyleOptionViewItem,
    QStyledItemDelegate,
    QTreeWidget,
    QTreeWidgetItem,
    QTreeWidgetItemIterator,
    QVBoxLayout,
    QWidget,
)

from plotlib_gui.i18n import ui_count, ui_text
from plotlib_gui.panels.form_fields import preview_color, style_icon
from plotlib_gui.theme.item_badge import draw_number_badge
from plotlib_gui.theme.qt_theme import ElidedLabel, make_label, plain_tooltip, render_hidpi_icon
from plotlib_gui.view_types import (
    DatasetItem, ExportScope, FigureKey, GroupItem, GroupSchemeItem, ResultExportSelection, ResultItem,
    ResultWindowKey, SampleItem, WindowState,
)


def _connected(owner: QObject, signal: SignalInstance) -> bool:
    return owner.isSignalConnected(QMetaMethod.fromSignal(signal))


def _right_mouse(event: QEvent | None) -> bool:
    return isinstance(event, QMouseEvent) and event.button() == Qt.MouseButton.RightButton


def _select_context_row(view: QAbstractItemView, position: QPoint):
    index = view.indexAt(position)
    selection = view.selectionModel()
    if index.isValid() and not selection.isSelected(index):
        selection.setCurrentIndex(index, QItemSelectionModel.SelectionFlag.ClearAndSelect)


def _removal_dialog(parent: QWidget, title: str, prompt: str, note: str) -> QMessageBox:
    dialog = QMessageBox(parent)
    dialog.setWindowTitle(title)
    dialog.setTextFormat(Qt.TextFormat.PlainText)
    dialog.setText(prompt)
    dialog.setInformativeText(note)
    remove = dialog.addButton(ui_text("common.delete"), QMessageBox.ButtonRole.DestructiveRole)
    remove.setProperty("variant", "danger")
    # QMessageBox 在加入按钮时已经初始化了样式。
    style = remove.style()
    style.unpolish(remove)
    style.polish(remove)
    cancel = dialog.addButton(ui_text("common.cancel"), QMessageBox.ButtonRole.RejectRole)
    cancel.setProperty("variant", "neutral")
    dialog.setDefaultButton(cancel)
    dialog.setEscapeButton(cancel)
    return dialog


def _confirmed_removal(dialog: QMessageBox) -> bool:
    dialog.exec()
    button = dialog.clickedButton()
    confirmed = button is not None and dialog.buttonRole(button) == QMessageBox.ButtonRole.DestructiveRole
    dialog.deleteLater()
    return confirmed


def _ask_name(parent: QWidget, title: str, label: str, value: str, *, placeholder: str = "") -> str | None:
    dialog = QInputDialog(parent)
    dialog.setWindowTitle(title)
    dialog.setLabelText(label)
    dialog.setTextValue(value)
    if (entry := dialog.findChild(QLineEdit)) is not None:
        entry.setPlaceholderText(placeholder)
    dialog.setOkButtonText(ui_text("common.apply"))
    dialog.setCancelButtonText(ui_text("common.cancel"))
    name = dialog.textValue().strip() if dialog.exec() else None
    dialog.deleteLater()
    return name


def _many_removal_dialog(parent: QWidget, kind: str, labels: Sequence[str], note: str) -> QMessageBox:
    """预览删除目标，长清单在同一确认框内展开。"""
    count = len(labels)
    preview = "\n".join(labels[:8])
    if count > 8:
        preview += "\n" + ui_text("catalog.more_targets", count=count - 8)
    title = ui_count(f"{kind}.delete_many", count)
    dialog = _removal_dialog(parent, title, f"{title}\n\n{preview}", note)
    if count > 8:
        dialog.setDetailedText("\n".join(labels))
        details = next(button for button in dialog.buttons() if dialog.buttonRole(button) == QMessageBox.ButtonRole.ActionRole)
        expanded = False

        def update_details_label():
            label = ui_text("catalog.details_hide" if expanded else "catalog.details_show")
            details.setText(label)
            details.setAccessibleName(label)

        def toggle_details_label():
            nonlocal expanded
            expanded = not expanded
            # Qt 先切换详情区及文字，再覆盖为应用语言的文案。
            update_details_label()

        update_details_label()
        details.clicked.connect(toggle_details_label)
    return dialog


_CATALOG_ROW_INSET = 8


def _detail_font(base: QFont) -> QFont:
    """目录计数沿用正文字族，保持各目录页的视觉分量。"""
    font = QFont(base)
    font.setPixelSize(12)
    font.setWeight(QFont.Weight.Medium)
    return font


class _CatalogTree(QTreeWidget):
    enter_pressed = Signal()
    delete_pressed = Signal()
    rename_pressed = Signal()

    def __init__(self, *, keep_selection: bool = False):
        super().__init__()
        self._keep_selection = keep_selection
        self._blank_press = False
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)

    def selectionCommand(self, index: QModelIndex | QPersistentModelIndex, event: QEvent | None = None):
        flags = QItemSelectionModel.SelectionFlag
        if _right_mouse(event) or (self._keep_selection and not index.isValid()):
            return flags.NoUpdate
        command = super().selectionCommand(index, event)
        # 唯一选中的数据集仍驱动分组和计算。保留正常的多选减选及程序重置。
        if self._keep_selection and command & (flags.Toggle | flags.Deselect):
            if self.selectionModel().isSelected(index) and len(self.selectedIndexes()) == 1:
                return flags.NoUpdate
        return command

    def mousePressEvent(self, event: QMouseEvent):
        # Qt 从空白处开始框选后会直接改选区，绕开 selectionCommand。
        self._blank_press = (self._keep_selection and event.button() == Qt.MouseButton.LeftButton
                             and not self.indexAt(event.position().toPoint()).isValid())
        if not self._blank_press:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent):
        if not self._blank_press:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent):
        if self._blank_press:
            self._blank_press = False
            return
        super().mouseReleaseEvent(event)

    def selected_in_order(self) -> list[QTreeWidgetItem]:
        """按树中顺序取所选条目，包括折叠分支中保留的选择。"""
        iterator = QTreeWidgetItemIterator(self, QTreeWidgetItemIterator.IteratorFlag.Selected)
        items = []
        while (item := iterator.value()) is not None:
            items.append(item)
            iterator += 1
        return items

    def restore_selection[K](self, items: Mapping[K, QTreeWidgetItem], selected: Sequence[K], current: K | None):
        """重建后按稳定键恢复选区和独立的焦点项。"""
        surviving = [items[key] for key in selected if key in items]
        focus = items.get(current) if current is not None else None
        if focus is None and surviving:
            focus = surviving[0]
        if focus is not None:
            self.setCurrentItem(focus, 0, QItemSelectionModel.SelectionFlag.NoUpdate)
        for item in surviving:
            item.setSelected(True)

    def drawBranches(self, painter: QPainter, rect: QRect, index: QModelIndex | QPersistentModelIndex):
        """延续目录行的底色与分隔线，只在当前层级的缩进格画箭头。"""
        selected = self.selectionModel().isSelected(index)
        painter.save()
        painter.setClipRect(rect, Qt.ClipOperation.IntersectClip)
        background = index.data(Qt.ItemDataRole.BackgroundRole)
        if selected:
            painter.fillRect(rect, QColor("#1e40af"))
        else:
            painter.fillRect(rect, background if isinstance(background, QBrush) else QColor("#f8fafc"))
        if not selected:
            painter.fillRect(rect.left(), rect.bottom(), rect.width(), 1, QColor("#e5e7eb"))
        if self.model().hasChildren(index):
            rtl = self.layoutDirection() == Qt.LayoutDirection.RightToLeft
            half_cell = min(rect.width(), self.indentation()) / 2
            x = rect.left() + half_cell if rtl else rect.right() + 1 - half_cell
            y = rect.top() + rect.height() / 2
            if self.isExpanded(index):
                offsets = ((-4, -2), (0, 2.5), (4, -2))
            else:
                direction = -1 if rtl else 1
                offsets = ((-2 * direction, -4), (2.5 * direction, 0), (-2 * direction, 4))
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(QColor("#ffffff" if selected else "#64748b"), 1.6, Qt.PenStyle.SolidLine,
                                Qt.PenCapStyle.SquareCap, Qt.PenJoinStyle.MiterJoin))
            painter.drawPolyline(QPolygonF([QPointF(x + dx, y + dy) for dx, dy in offsets]))
        painter.restore()

    def keyPressEvent(self, event: QKeyEvent):
        if event.key() == Qt.Key.Key_F2 and event.modifiers() == Qt.KeyboardModifier.NoModifier:
            if not event.isAutoRepeat():
                self.rename_pressed.emit()
            event.accept()
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Delete):
            if not event.isAutoRepeat():
                signal = self.delete_pressed if event.key() == Qt.Key.Key_Delete else self.enter_pressed
                signal.emit()
            event.accept()
            return
        super().keyPressEvent(event)


# Datasets

_DATASET_SOURCE_SUMMARY_ROLE = Qt.ItemDataRole.UserRole + 1
_DATASET_ROW_ROLE = Qt.ItemDataRole.UserRole + 2
_DATASET_COUNT_ROLE = Qt.ItemDataRole.UserRole + 3
type _DatasetRowKey = tuple[Literal["dataset", "samples", "derived"], int] | tuple[Literal["sample"], int, int]


class _DatasetRow(QStyledItemDelegate):
    """按实体、容器和样品分配字号及行内空间，沿用目录的选中和焦点样式。"""

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex):
        key: _DatasetRowKey = index.data(_DATASET_ROW_ROLE)
        kind = key[0]
        item = QStyleOptionViewItem(option)
        self.initStyleOption(item, index)
        name, item.text = item.text, ""
        style = item.widget.style() if item.widget is not None else QApplication.style()
        selected = bool(item.state & QStyle.StateFlag.State_Selected)
        if not selected and item.backgroundBrush.style() != Qt.BrushStyle.NoBrush:
            painter.fillRect(item.rect, item.backgroundBrush)
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, item, painter, item.widget)

        rect = item.rect.adjusted(_CATALOG_ROW_INSET, 0, -_CATALOG_ROW_INSET, 0)
        align = Qt.AlignmentFlag.AlignVCenter
        font = QFont(item.font)
        font.setPixelSize(13)
        font.setWeight(QFont.Weight.DemiBold if kind == "dataset" else QFont.Weight.Normal)
        ink = "#0f172a"

        painter.save()
        try:
            painter.setClipRect(item.rect, Qt.ClipOperation.IntersectClip)
            painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
            if kind == "samples" or kind == "derived":
                count: int | None = index.data(_DATASET_COUNT_ROLE)
                self._draw_folder_icon(painter, rect, kind, selected)
                rect.adjust(20, 0, 0, 0)
                if count is not None:
                    painter.setFont(_detail_font(item.font))
                    painter.setPen(QColor("#dbeafe" if selected else "#475569" if count else "#64748b"))
                    painter.drawText(rect, Qt.AlignmentFlag.AlignRight | align, str(count))
                    rect.adjust(0, 0, -painter.fontMetrics().horizontalAdvance(str(count)) - 8, 0)
                font.setPixelSize(12)
                font.setWeight(QFont.Weight.Medium)
                ink = "#64748b" if count == 0 else "#475569"
            elif key[0] == "sample":
                badge = draw_number_badge(painter, rect, str(key[2]), selected)
                rect.setLeft(badge.right() + 1 + 8)

            painter.setFont(font)
            painter.setPen(QColor("#ffffff" if selected else ink))
            label = painter.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, max(0, rect.width()))
            painter.drawText(rect, Qt.AlignmentFlag.AlignLeft | align, label)
        finally:
            painter.restore()

    @staticmethod
    def _draw_folder_icon(painter: QPainter, rect: QRect, kind: Literal["samples", "derived"], selected: bool):
        x, y = rect.x(), rect.y() + (rect.height() - 12) // 2
        ink = QColor("#ffffff" if selected else "#64748b")
        if kind == "samples":
            for dy in (2, 5, 8):
                painter.fillRect(x + 1, y + dy, 2, 1, ink)
                painter.fillRect(x + 5, y + dy, 6, 1, ink)
        else:
            painter.fillRect(x + 2, y + 1, 1, 10, ink)
            painter.fillRect(x + 3, y + 5, 6, 1, ink)
            painter.fillRect(x + 3, y + 10, 6, 1, ink)
            painter.fillRect(x + 9, y + 4, 2, 3, ink)
            painter.fillRect(x + 9, y + 9, 2, 3, ink)


class DataSetList(QWidget):
    """展示数据集、样品及派生层级，按稳定编号提交目录动作。

    样品展开时生成行。样品动作提交所属数据集编号及按目录顺序去重的实际样品号。
    """
    current_changed = Signal(object)  # int or None
    count_changed = Signal(int)
    preview_requested = Signal(int)
    reorder_requested = Signal(int)
    edit_dataset_requested = Signal(int)
    export_requested = Signal(int)
    rename_requested = Signal(int, str)
    manage_groups_requested = Signal(int)
    create_group_requested = Signal(int)
    compute_requested = Signal(int)
    samples_preview_requested = Signal(int, list)
    samples_group_requested = Signal(int, list)
    samples_derive_requested = Signal(int, list)
    samples_compute_requested = Signal(int, list)
    delete_requested = Signal(int)
    delete_many_requested = Signal(list)

    def __init__(self):
        super().__init__()
        self._items: dict[int, QTreeWidgetItem] = {}
        self._rows: dict[_DatasetRowKey, QTreeWidgetItem] = {}
        self._samples: dict[int, list[SampleItem]] = {}
        self._last_current: int | None = None

        self._tree = _CatalogTree(keep_selection=True)
        self._tree.setObjectName("datasetTree")
        self._tree.setAccessibleName(ui_text("catalog.dataset_tree"))
        self._tree.setHeaderHidden(True)
        self._tree.setUniformRowHeights(True)
        self._tree.setIndentation(16)
        self._tree.setItemDelegate(_DatasetRow(self._tree))
        self._tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._tree.setTextElideMode(Qt.TextElideMode.ElideRight)
        self._tree.setAllColumnsShowFocus(True)
        self._tree.setExpandsOnDoubleClick(False)
        self._tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

        self._empty = make_label(ui_text("catalog.no_datasets"), "empty")
        self._empty.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self._empty.setContentsMargins(8, 8, 8, 8)
        self._empty.setWordWrap(True)
        self._content = QStackedWidget()
        self._content.addWidget(self._empty)
        self._content.addWidget(self._tree)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._content)

        self._tree.itemSelectionChanged.connect(self._emit_current)
        self._tree.currentItemChanged.connect(self._emit_current)
        self._tree.itemDoubleClicked.connect(self._preview_item)
        self._tree.itemExpanded.connect(self._populate_samples)
        self._tree.enter_pressed.connect(self._preview_selection)
        self._tree.delete_pressed.connect(self._delete_selection)
        self._tree.rename_pressed.connect(self._rename_selection)
        self._tree.customContextMenuRequested.connect(self._context_menu)

    def reset(self):
        """切换工程前清除旧树和样品缓存，避免复用相同编号的选区。"""
        self.set_datasets([])
        self._tree.scrollToTop()

    def set_datasets(self, datasets: Sequence[DatasetItem]):
        """重建目录，按稳定键恢复仍存在的展开项、选区和焦点。

        只有父条目仍在目录内时才把派生项放进其「子数据集」文件夹。
        省略 ``samples`` 的条目仍显示「样品」文件夹，未提供的数量留空。
        """
        focus = self._tree.currentItem()
        focused_key = self._row_key(focus) if focus is not None else None
        selected = self._selected_keys()
        expanded: dict[_DatasetRowKey, bool] = {
            key: item.isExpanded() for key, item in self._rows.items() if key[0] != "sample"
        }
        restore_samples = {key[1] for key in [*selected, focused_key] if key is not None and key[0] == "sample"}
        with QSignalBlocker(self._tree):
            self._tree.clear()
            entries = {dataset["id"]: dataset for dataset in datasets}
            self._items.clear()
            self._rows.clear()
            self._samples = {dataset_id: dataset["samples"] for dataset_id, dataset in entries.items()
                             if "samples" in dataset}
            for dataset_id, dataset in entries.items():
                name = dataset["name"]
                source = dataset.get("source")
                item = self._make_row(("dataset", dataset_id), name)
                item.setData(0, _DATASET_SOURCE_SUMMARY_ROLE, source.partition("\n")[0] if source else None)
                item.setToolTip(0, plain_tooltip(f"{name}\n{source}" if source else name))
                self._items[dataset_id] = item
                samples = self._samples.get(dataset_id)
                folder = self._make_row(("samples", dataset_id), ui_text("catalog.samples_folder"))
                self._set_folder_count(folder, None if samples is None else len(samples))
                if samples:
                    folder.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
                item.addChild(folder)
                item.addChild(self._make_row(("derived", dataset_id), ui_text("catalog.derived_folder")))

            for dataset_id, item in self._items.items():
                parent_id = entries[dataset_id]["parent"]
                parent = self._rows.get(("derived", parent_id)) if parent_id is not None else None
                if parent is None:
                    self._tree.addTopLevelItem(item)
                else:
                    parent.addChild(item)

            for key, item in tuple(self._rows.items()):
                kind = key[0]
                is_expanded = expanded.get(key, kind != "samples")
                if kind == "derived":
                    self._set_folder_count(item, item.childCount())
                elif kind == "samples" and (is_expanded or key[1] in restore_samples):
                    self._populate_samples(item)
                item.setExpanded(is_expanded)
            self._tree.restore_selection(self._rows, selected, focused_key)

        self._content.setCurrentWidget(self._tree if self._items else self._empty)
        self._last_current = self.current_id()
        self.count_changed.emit(len(self._items))

    @staticmethod
    def _row_key(item: QTreeWidgetItem) -> _DatasetRowKey:
        return item.data(0, _DATASET_ROW_ROLE)

    @staticmethod
    def _set_folder_count(item: QTreeWidgetItem, count: int | None):
        """分开绘制容器名与计数，悬停和无障碍文本保留完整标签。"""
        name = item.text(0)
        label = name if count is None else ui_text("catalog.folder_count", name=name, count=count)
        item.setBackground(0, QBrush(QColor("#f1f5f9")))
        item.setData(0, _DATASET_COUNT_ROLE, count)
        item.setData(0, Qt.ItemDataRole.AccessibleTextRole, label)
        item.setToolTip(0, plain_tooltip(label))

    def _make_row(self, key: _DatasetRowKey, label: str) -> QTreeWidgetItem:
        item = QTreeWidgetItem([label])
        item.setData(0, _DATASET_ROW_ROLE, key)
        item.setData(0, Qt.ItemDataRole.UserRole, key[1])
        self._rows[key] = item
        return item

    def _populate_samples(self, folder: QTreeWidgetItem):
        """按需生成样品行，也可在目录重建时恢复折叠分支内的选择。"""
        kind, dataset_id, *_ = self._row_key(folder)
        if kind != "samples" or folder.childCount():
            return
        for sample in self._samples.get(dataset_id, []):
            item = self._make_row(("sample", dataset_id, sample["id"]), sample["name"])
            label = ui_text("catalog.sample_item", sample=sample["id"], name=sample["name"])
            item.setData(0, Qt.ItemDataRole.AccessibleTextRole, label)
            item.setToolTip(0, plain_tooltip(label))
            folder.addChild(item)

    def set_current(self, dataset_id: int | None):
        """静默切换当前数据集，传入 None 时清除选择。"""
        with QSignalBlocker(self._tree):
            item = self._items.get(dataset_id) if dataset_id is not None else None
            if item is None:
                self._tree.setCurrentIndex(self._tree.rootIndex())
                self._tree.clearSelection()
            else:
                self._tree.setCurrentItem(item, 0, QItemSelectionModel.SelectionFlag.ClearAndSelect)
                self._tree.scrollToItem(item)
        self._last_current = self.current_id()

    def current_id(self) -> int | None:
        """返回选中的焦点项，焦点在选区外时取目录首个选中项。"""
        focus = self._tree.currentItem()
        if focus is not None and focus.isSelected():
            return focus.data(0, Qt.ItemDataRole.UserRole)
        return next((key[1] for key in self._selected_keys()), None)

    def _selected_keys(self) -> list[_DatasetRowKey]:
        return [self._row_key(item) for item in self._tree.selected_in_order()]

    def _selected_ids(self) -> list[int]:
        keys = self._selected_keys()
        return [key[1] for key in keys] if all(key[0] == "dataset" for key in keys) else []

    def _emit_current(self):
        current = self.current_id()
        if current != self._last_current:
            self._last_current = current
            self.current_changed.emit(current)

    def _preview_item(self, item: QTreeWidgetItem):
        key = self._row_key(item)
        if key[0] == "sample":
            self.samples_preview_requested.emit(key[1], [key[2]])
        elif key[0] == "dataset":
            self.preview_requested.emit(key[1])
        else:
            item.setExpanded(not item.isExpanded())

    def _preview_selection(self):
        keys = self._selected_keys()
        if not keys:
            return
        if all(key[0] == "sample" for key in keys):
            if (targets := self._sample_targets(keys)) is not None:
                self.samples_preview_requested.emit(*targets)
        elif all(key[0] == "dataset" for key in keys) or len({key[1] for key in keys}) == 1:
            if (dataset_id := self.current_id()) is not None:
                self.preview_requested.emit(dataset_id)

    def _rename_selection(self):
        keys = self._selected_keys()
        if len(keys) == 1 and keys[0][0] == "dataset":
            self._rename_dataset(keys[0][1])

    def _rename_dataset(self, dataset_id: int):
        item = self._items.get(dataset_id)
        if item is None or not _connected(self, self.rename_requested):
            return
        current = item.text(0)
        name = _ask_name(self, ui_text("catalog.rename_dataset"), ui_text("catalog.dataset_name"), current)
        if name and name != current and dataset_id in self._items:
            self.rename_requested.emit(dataset_id, name)

    def _context_menu(self, position: QPoint):
        item = self._tree.itemAt(position)
        if item is None:
            return
        _select_context_row(self._tree, position)
        if (menu := self._selection_menu(self._selected_keys())) is not None:
            menu.exec(self._tree.viewport().mapToGlobal(position))
            menu.deleteLater()

    def _selection_menu(self, keys: list[_DatasetRowKey]) -> QMenu | None:
        if not keys:
            return None
        if all(key[0] == "dataset" for key in keys):
            ids = [key[1] for key in keys]
            return self._dataset_menu(ids[0]) if len(ids) == 1 else self._datasets_menu(ids)
        if all(key[0] == "sample" for key in keys):
            return self._sample_menu(self._sample_targets(keys))
        dataset_id = keys[0][1]
        if all(key[1] == dataset_id for key in keys):
            menu = QMenu(self)
            menu.addAction(ui_text("common.data_preview"), lambda: self.preview_requested.emit(dataset_id))
            return menu
        return None

    @staticmethod
    def _sample_targets(keys: list[_DatasetRowKey]) -> tuple[int, list[int]] | None:
        dataset_id = keys[0][1]
        if any(key[1] != dataset_id for key in keys):
            return None
        return dataset_id, list(dict.fromkeys(key[2] for key in keys if key[0] == "sample"))

    def _sample_menu(self, targets: tuple[int, list[int]] | None) -> QMenu:
        menu = QMenu(self)
        for label, signal in (
            ("catalog.samples_preview", self.samples_preview_requested),
            ("catalog.samples_group", self.samples_group_requested),
            ("catalog.samples_derive", self.samples_derive_requested),
            ("catalog.samples_compute", self.samples_compute_requested),
        ):
            action = menu.addAction(ui_text(label))
            action.setEnabled(targets is not None and _connected(self, signal))
            if targets is not None:
                action.triggered.connect(lambda _checked=False, request=signal: request.emit(*targets))
        return menu

    def _dataset_menu(self, dataset_id: int) -> QMenu:
        menu = QMenu(self)
        menu.addAction(ui_text("common.data_preview"), lambda: self.preview_requested.emit(dataset_id))
        edit = menu.addAction(ui_text("editdataset.action"), lambda: self.edit_dataset_requested.emit(dataset_id))
        edit.setEnabled(_connected(self, self.edit_dataset_requested))
        menu.addAction(ui_text("derive.action"), lambda: self.reorder_requested.emit(dataset_id))
        menu.addAction(ui_text("catalog.manage_groups"),
                       lambda: self._request_group_action(dataset_id, self.manage_groups_requested))
        menu.addAction(ui_text("workspace.new_group_action"),
                       lambda: self._request_group_action(dataset_id, self.create_group_requested))
        compute = menu.addAction(ui_text("catalog.compute"), lambda: self.compute_requested.emit(dataset_id))
        compute.setEnabled(_connected(self, self.compute_requested))
        menu.addSeparator()
        export = menu.addAction(ui_text("catalog.export_data"), lambda: self.export_requested.emit(dataset_id))
        export.setEnabled(_connected(self, self.export_requested))
        rename = menu.addAction(ui_text("catalog.rename_dataset"), lambda: self._rename_dataset(dataset_id))
        rename.setEnabled(_connected(self, self.rename_requested))
        menu.addAction(ui_text("catalog.delete_dataset"), lambda: self._confirm_delete(dataset_id))
        return menu

    def _datasets_menu(self, dataset_ids: list[int]) -> QMenu:
        menu = QMenu(self)
        delete = menu.addAction(ui_count("catalog.delete_many", len(dataset_ids)),
                                lambda: self._confirm_delete_many(dataset_ids))
        delete.setEnabled(_connected(self, self.delete_many_requested))
        return menu

    def _request_group_action(self, dataset_id: int, signal: SignalInstance):
        item = self._items.get(dataset_id)
        if item is not None:
            self._tree.setCurrentItem(item)
            signal.emit(dataset_id)

    def _dataset_label(self, dataset_id: int) -> str:
        item = self._items[dataset_id]
        name = item.text(0)
        source = item.data(0, _DATASET_SOURCE_SUMMARY_ROLE)
        label = ui_text("catalog.dataset_with_source", name=name, source=source) if source else name
        if any(other_id != dataset_id and other.text(0) == name and other.data(0, _DATASET_SOURCE_SUMMARY_ROLE) == source
               for other_id, other in self._items.items()):
            label = ui_text("catalog.dataset_with_id", name=label, id=dataset_id)

        return label

    def _delete_confirmation(self, dataset_id: int) -> QMessageBox:
        return _removal_dialog(self, ui_text("catalog.delete_dataset_title"),
                               ui_text("catalog.delete_dataset_prompt", dataset=self._dataset_label(dataset_id)),
                               ui_text("catalog.delete_dataset_note"))

    def _confirm_delete(self, dataset_id: int):
        if dataset_id not in self._items:
            return
        if _confirmed_removal(self._delete_confirmation(dataset_id)):
            self.delete_requested.emit(dataset_id)

    def _confirm_delete_many(self, dataset_ids: list[int]):
        if not _connected(self, self.delete_many_requested) or not self._items.keys() >= set(dataset_ids):
            return
        labels = [self._dataset_label(dataset_id) for dataset_id in dataset_ids]
        dialog = _many_removal_dialog(self, "catalog", labels, ui_text("catalog.delete_dataset_note"))
        if _confirmed_removal(dialog):
            self.delete_many_requested.emit(dataset_ids)

    def _delete_selection(self):
        selected = self._selected_ids()
        if len(selected) == 1:
            self._confirm_delete(selected[0])
        elif selected:
            self._confirm_delete_many(selected)


# Groups

_MEMBERS_ROLE = Qt.ItemDataRole.UserRole
_ICONS_ROLE = Qt.ItemDataRole.UserRole + 1
_SAMPLE_NUMBER_ROLE = Qt.ItemDataRole.UserRole
_SAMPLE_NAME_ROLE = Qt.ItemDataRole.UserRole + 1
_SUMMARY_SECTION_ROLE = Qt.ItemDataRole.UserRole + 2
_STYLE_LABELS = {
    "color": "common.color", "linestyle": "common.line_style", "marker": "common.marker", "hatch": "common.hatch",
}


class _GroupRow(QStyledItemDelegate):
    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex) -> QSize:
        return QSize(0, 54) if index.data(_MEMBERS_ROLE) is not None else super().sizeHint(option, index)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex):
        if index.data(_MEMBERS_ROLE) is None:
            super().paint(painter, option, index)
            return
        item = QStyleOptionViewItem(option)
        self.initStyleOption(item, index)
        item.text = ""
        style = item.widget.style() if item.widget is not None else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, item, painter, item.widget)

        painter.save()
        try:
            painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
            painter.setClipRect(option.rect)
            rect = option.rect.adjusted(8, 6, -8, -6)
            selected = bool(option.state & QStyle.StateFlag.State_Selected)
            text_color = QPalette.ColorRole.HighlightedText if selected else QPalette.ColorRole.Text
            painter.setPen(option.palette.color(text_color))
            font = QFont(item.font)
            font.setPixelSize(13)
            font.setWeight(QFont.Weight.Normal)
            painter.setFont(font)
            icons: list[QIcon] = index.data(_ICONS_ROLE)
            name_width = max(0, rect.width() - 24 * len(icons))
            align = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            name = painter.fontMetrics().elidedText(index.data(), Qt.TextElideMode.ElideRight, name_width)
            painter.drawText(QRect(rect.x(), rect.y(), name_width, 20), align, name)
            icon_mode = QIcon.Mode.Selected if selected else QIcon.Mode.Normal
            for offset, icon in enumerate(reversed(icons)):
                icon.paint(painter, rect.right() - 20 - 24 * offset, rect.y(), 20, 20, mode=icon_mode)

            painter.setPen(QColor("#dbeafe" if selected else "#64748b"))
            members = painter.fontMetrics().elidedText(index.data(_MEMBERS_ROLE), Qt.TextElideMode.ElideRight, rect.width())
            painter.drawText(QRect(rect.x(), rect.y() + 23, rect.width(), 18), align, members)
        finally:
            painter.restore()


class _GroupSummaryRow(QStyledItemDelegate):
    """绘制分组小节标题与带编号的样品行。"""

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex) -> QSize:
        if index.data(_SUMMARY_SECTION_ROLE) is not None:
            return QSize(0, max(20, QFontMetrics(_detail_font(option.font)).height() + 3))
        return QSize(0, max(24, option.fontMetrics.height() + 4))

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex):
        row = option.rect
        painter.save()
        painter.setClipRect(row)
        content = row.adjusted(_CATALOG_ROW_INSET, 0, -_CATALOG_ROW_INSET, 0)
        section = index.data(_SUMMARY_SECTION_ROLE)
        if section is None:
            painter.fillRect(row.left(), row.bottom(), row.width(), 1, QColor("#e5e7eb"))
            badge = draw_number_badge(painter, content, str(index.data(_SAMPLE_NUMBER_ROLE)), selected=False)
            painter.setFont(option.font)
            painter.setPen(QColor("#0f172a"))
            content.setLeft(badge.right() + 1 + 8)
            title = index.data(_SAMPLE_NAME_ROLE)
        else:
            count, color = section
            self._draw_section(painter, row, content, option.font, str(count), color)
            title = index.data()
        name = painter.fontMetrics().elidedText(title, Qt.TextElideMode.ElideRight, max(0, content.width()))
        painter.drawText(content, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, name)
        painter.restore()

    @staticmethod
    def _draw_section(painter: QPainter, row: QRect, content: QRect, base: QFont, count: str, color: QColor):
        painter.fillRect(row, QColor("#f1f5f9"))
        painter.fillRect(row.left(), row.top(), row.width(), 1, QColor("#cbd5e1"))
        font = _detail_font(base)
        painter.setFont(font)
        painter.setPen(QColor("#475569"))
        painter.drawText(content, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, count)
        content.adjust(0, 0, -painter.fontMetrics().horizontalAdvance(count) - 8, 0)
        if color.isValid():
            swatch = QRect(content.right() - 9, content.center().y() - 4, 10, 10)
            painter.fillRect(swatch, color)
            content.adjust(0, 0, -18, 0)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor("#334155"))


class _GroupSummaryList(QListWidget):
    """让摘要按实际行高增长，超过上限时保留滚动。"""

    def sizeHint(self) -> QSize:
        height = 4
        for row in range(self.count()):
            height += self.sizeHintForRow(row)
            if height >= self.maximumHeight():
                break
        return QSize(super().sizeHint().width(), max(52, min(height, self.maximumHeight())))


type _SchemeRowKey = tuple[str] | tuple[str, str]


class GroupList(QWidget):
    """按当前数据集展示「方案 → 组」目录和所选组的样品摘要。

    方案及分组动作都携带数据集编号。需要目标方案的组动作另带方案名，允许不同方案内使用同一组名。
    """
    add_scheme_requested = Signal(int)
    count_changed = Signal(int)
    edit_scheme_requested = Signal(int, str)
    rename_scheme_requested = Signal(int, str, str)
    copy_scheme_requested = Signal(int, str)
    delete_schemes_requested = Signal(int, list)
    new_group_in_scheme_requested = Signal(int, object)  # 方案名或待创建草稿的 None。
    edit_group_in_scheme_requested = Signal(int, str, str)
    scheme_group_values_requested = Signal(int, str, list)
    peaks_groups_requested = Signal(int, str, list)
    delete_scheme_groups_requested = Signal(int, str, list)

    def __init__(self):
        super().__init__()
        self._dataset_id: int | None = None

        self._sample_names: dict[int, str] = {}
        self._scheme_rows: dict[_SchemeRowKey, QTreeWidgetItem] = {}
        self._scheme_groups: dict[tuple[str, str], GroupItem] = {}

        self._dataset_name = ElidedLabel()
        self._dataset_name.setObjectName("groupDatasetName")
        self._dataset_name.setContentsMargins(8, 6, 8, 6)
        self._scheme_tree = _CatalogTree()
        self._scheme_tree.setObjectName("groupSchemeTree")
        self._scheme_tree.setAccessibleName(ui_text("group_scheme.directory"))
        self._scheme_tree.setHeaderHidden(True)
        self._scheme_tree.setIndentation(16)
        self._scheme_tree.setItemDelegate(_GroupRow(self._scheme_tree))
        self._scheme_tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scheme_tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._scheme_tree.customContextMenuRequested.connect(self._show_scheme_menu)
        self._scheme_tree.enter_pressed.connect(self._edit_scheme_selection)
        self._scheme_tree.delete_pressed.connect(self._delete_scheme_selection)
        self._scheme_tree.itemDoubleClicked.connect(lambda item, _: self._edit_scheme_row(self._scheme_key(item)))
        self._scheme_tree.itemSelectionChanged.connect(self._refresh_summary)
        self._empty = make_label("", "empty")
        self._empty.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self._empty.setContentsMargins(8, 8, 8, 8)
        self._empty.setWordWrap(True)
        self._content = QStackedWidget()
        self._content.addWidget(self._empty)
        self._content.addWidget(self._scheme_tree)

        self._summary = QFrame()
        self._summary.setObjectName("groupSummaryCard")
        header = QFrame()
        header.setObjectName("groupSummaryHeader")
        self._summary_name = ElidedLabel()
        self._summary_name.setObjectName("groupSummaryName")
        self._summary_count = QLabel()
        self._summary_count.setObjectName("groupSummaryCount")
        self._summary_members = _GroupSummaryList()
        self._summary_members.setObjectName("groupSummaryMembers")
        self._summary_members.setAccessibleName(ui_text("group_workbench.members"))
        self._summary_members.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._summary_members.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._summary_members.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        self._summary_members.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._summary_members.setMinimumHeight(52)
        self._summary_members.setItemDelegate(_GroupSummaryRow(self._summary_members))
        self._summary_styles = QHBoxLayout()
        self._summary_styles.setSpacing(4)
        self._style_swatches: list[QLabel] = []
        for _ in _STYLE_LABELS:
            icon = QLabel()
            icon.setFixedSize(20, 20)
            self._summary_styles.addWidget(icon)
            self._style_swatches.append(icon)
        summary_heading = QHBoxLayout(header)
        summary_heading.setContentsMargins(10, 6, 10, 6)
        summary_heading.setSpacing(8)
        summary_heading.addWidget(self._summary_name, 1)
        summary_heading.addWidget(self._summary_count)
        summary_heading.addLayout(self._summary_styles)
        summary_layout = QVBoxLayout(self._summary)
        summary_layout.setContentsMargins(0, 0, 0, 0)
        summary_layout.setSpacing(0)
        summary_layout.addWidget(header)
        summary_layout.addWidget(self._summary_members)

        self._new = QPushButton(ui_text("group_workbench.new"))
        self._new.setObjectName("groupNewCard")
        self._new.setProperty("density", "compact")
        self._new.clicked.connect(self._new_group)
        self._new_scheme = QPushButton(ui_text("group_scheme.new"))
        self._new_scheme.setObjectName("groupNewScheme")
        self._new_scheme.setProperty("density", "compact")
        self._new_scheme.setProperty("variant", "neutral")
        self._new_scheme.clicked.connect(self._add_scheme)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._dataset_name)
        layout.addWidget(self._content, 1)
        self._controls = QWidget()
        controls = QVBoxLayout(self._controls)
        controls.setContentsMargins(8, 8, 8, 8)
        controls.setSpacing(8)
        controls.addWidget(self._summary)
        controls.addWidget(self._new)
        controls.addWidget(self._new_scheme)
        layout.addWidget(self._controls)

        self.set_schemes(None, [])

    def reset(self):
        """解除方案与旧数据集的绑定，清空成员摘要和样式提示。"""
        self.set_schemes(None, [])
        self._sample_names.clear()
        self._scheme_tree.scrollToTop()
        self._summary_name.set_full_text("")
        self._summary_count.clear()
        for swatch in self._style_swatches:
            swatch.clear()
            swatch.setToolTip("")

    def set_schemes(self, dataset_id: int | None, schemes: Sequence[GroupSchemeItem], dataset_name: str = "") -> None:
        """按编号恢复同一数据集的选区和展开状态，改名时同步更新页首与空态。"""
        dataset_name = dataset_name if dataset_id is not None else ""
        self._dataset_name.set_full_text(dataset_name)
        self._dataset_name.setVisible(bool(dataset_name))
        same_dataset = dataset_id == self._dataset_id
        tree = self._scheme_tree
        selected = self._selected_scheme_keys() if same_dataset else []
        focus_item = tree.currentItem() if same_dataset else None
        focus = self._scheme_key(focus_item) if focus_item is not None else None
        expanded = {key[0]: row.isExpanded() for key, row in self._scheme_rows.items() if len(key) == 1} if same_dataset else {}
        if dataset_id != self._dataset_id:
            self._sample_names.clear()
        self._dataset_id = dataset_id
        self._scheme_rows.clear()
        self._scheme_groups.clear()
        with QSignalBlocker(tree):
            tree.clear()
            for scheme in schemes if dataset_id is not None else ():
                name = scheme["name"]
                root = QTreeWidgetItem(tree, [name])
                root.setToolTip(0, plain_tooltip(name))
                font = root.font(0)
                font.setWeight(QFont.Weight.DemiBold)
                root.setFont(0, font)
                self._scheme_rows[(name,)] = root
                for group in scheme["groups"]:
                    group_key = name, group["name"]
                    row = QTreeWidgetItem(root, [group["name"]])
                    for role, value in self._group_display(group):
                        row.setData(0, role, value)
                    self._scheme_rows[group_key] = row
                    self._scheme_groups[group_key] = group
                root.setExpanded(expanded.get(name, True))
            tree.restore_selection(self._scheme_rows, selected, focus)
        if dataset_id is None:
            message = ui_text("common.select_dataset_first")
        elif dataset_name:
            message = ui_text("group_scheme.empty_dataset", name=dataset_name)
        else:
            message = ui_text("group_scheme.empty")
        self._empty.setText(message)
        self._content.setCurrentWidget(tree if self._scheme_rows else self._empty)
        self._new.setVisible(dataset_id is not None)
        self._new_scheme.setVisible(dataset_id is not None)
        self._controls.setVisible(dataset_id is not None)
        self._refresh_summary()
        self.count_changed.emit(len(self._scheme_groups))

    @staticmethod
    def _group_display(group: GroupItem) -> list[tuple[int, object]]:
        samples = ui_text("groups.sample_separator").join(map(str, group["num"]))
        members = ui_text("groups.members", samples=samples)
        styles = [(field, value) for field in _STYLE_LABELS if (value := group.get(field)) is not None]
        details = [group["name"], members, *(f"{ui_text(_STYLE_LABELS[field])} {value}" for field, value in styles)]
        return [
            (_MEMBERS_ROLE, members),
            (_ICONS_ROLE, [style_icon(field, value) for field, value in styles]),
            (Qt.ItemDataRole.ToolTipRole, plain_tooltip("\n".join(details))),
            (Qt.ItemDataRole.AccessibleTextRole, ui_text("groups.accessible_separator").join(details)),
        ]

    @staticmethod
    def _scheme_key(item: QTreeWidgetItem) -> _SchemeRowKey:
        parent = item.parent()
        return (parent.text(0), item.text(0)) if parent is not None else (item.text(0),)

    def _selected_scheme_keys(self) -> list[_SchemeRowKey]:
        return [self._scheme_key(item) for item in self._scheme_tree.selected_in_order()]

    def _selected_scheme_groups(self, keys: Sequence[_SchemeRowKey]) -> list[tuple[str, str]]:
        groups = [key for key in keys if len(key) == 2]
        if len(groups) == len(keys) and len({key[0] for key in groups}) == 1:
            return groups
        return []

    def _current_scheme_key(self) -> _SchemeRowKey | None:
        focus = self._scheme_tree.currentItem()
        if focus is not None and focus.isSelected():
            return self._scheme_key(focus)
        return next(iter(self._selected_scheme_keys()), None)

    def current_scheme(self) -> str | None:
        """返回组页当前选中方案，组行返回自己的方案。"""
        key = self._current_scheme_key()
        return key[0] if key is not None else None

    def select_scheme(self, name: str):
        """选择现有方案，用于新建、复制或改名后的定位。"""
        if (row := self._scheme_rows.get((name,))) is not None:
            self._scheme_tree.setCurrentItem(row, 0, QItemSelectionModel.SelectionFlag.ClearAndSelect)
            self._scheme_tree.scrollToItem(row)

    def start_new_group(self, dataset_id: int):
        """优先使用选中的方案或首套方案，空目录只请求待创建草稿。"""
        if dataset_id != self._dataset_id:
            return
        if self.current_scheme() is None:
            first = self._scheme_tree.topLevelItem(0)
            if first is None:
                self.new_group_in_scheme_requested.emit(dataset_id, None)
                return
            self.select_scheme(first.text(0))
        self._new_group()

    def set_samples(self, samples: Sequence[SampleItem]):
        """更新当前数据集的样品名，按分组成员顺序显示摘要。"""
        self._sample_names = {sample["id"]: sample["name"] for sample in samples}
        self._refresh_summary()

    def _refresh_summary(self):
        can_add = self.current_scheme() is not None
        self._new.setEnabled(can_add)
        self._new.setAccessibleDescription("" if can_add else ui_text("group_scheme.choose"))
        groups = [self._scheme_groups[key] for key in self._selected_scheme_groups(self._selected_scheme_keys())]
        self._summary.setVisible(bool(groups))
        self._summary_members.clear()
        if not groups:
            return
        group = groups[0] if len(groups) == 1 else None
        samples = {sample for details in groups for sample in details["num"]}
        title = group["name"] if group is not None else ui_count("groups.selected", len(groups))
        self._summary_name.set_full_text(title)
        self._summary_count.setText(ui_count("group_workbench.sample_count", len(samples)))
        for details in groups:
            if group is None:
                self._add_summary_section(details)
            for sample in details["num"]:
                self._add_summary_sample(sample)
        self._summary_members.setMaximumHeight(136 if group is None else 96)
        self._summary_members.updateGeometry()
        for field, swatch in zip(_STYLE_LABELS, self._style_swatches, strict=True):
            value = group.get(field) if group is not None else None
            swatch.setVisible(value is not None)
            if value is not None:
                swatch.setPixmap(style_icon(field, value).pixmap(swatch.size(), max(2.0, swatch.devicePixelRatioF())))
                swatch.setToolTip(plain_tooltip(f"{ui_text(_STYLE_LABELS[field])} · {value}"))

    def _add_summary_section(self, group: GroupItem):
        count = len(group["num"])
        item = QListWidgetItem(group["name"], self._summary_members)
        item.setFlags(Qt.ItemFlag.ItemIsEnabled)
        item.setData(_SUMMARY_SECTION_ROLE, (count, preview_color(group.get("color"))))
        label = ui_text("groups.accessible_separator").join((group["name"], ui_count("group_workbench.sample_count", count)))
        item.setData(Qt.ItemDataRole.AccessibleTextRole, label)
        item.setToolTip(plain_tooltip(label))

    def _add_summary_sample(self, sample: int):
        name = self._sample_names.get(sample)
        label = f"{sample} · {name}" if name is not None else ui_text("common.sample_no", sample=sample)
        item = QListWidgetItem(label, self._summary_members)
        item.setData(_SAMPLE_NUMBER_ROLE, sample)
        item.setData(_SAMPLE_NAME_ROLE, name or "")
        item.setToolTip(plain_tooltip(label))

    def _new_group(self):
        if self._dataset_id is not None and (scheme := self.current_scheme()) is not None:
            self.new_group_in_scheme_requested.emit(self._dataset_id, scheme)

    def _add_scheme(self):
        if self._dataset_id is not None:
            self.add_scheme_requested.emit(self._dataset_id)

    def _edit_scheme_row(self, key: _SchemeRowKey):
        if self._dataset_id is not None and key in self._scheme_rows:
            if len(key) == 1:
                self.edit_scheme_requested.emit(self._dataset_id, key[0])
            else:
                self.edit_group_in_scheme_requested.emit(self._dataset_id, *key)

    def _edit_scheme_selection(self):
        if (key := self._current_scheme_key()) is not None:
            self._edit_scheme_row(key)

    def _rename_scheme(self, dataset_id: int, name: str):
        dialog = QInputDialog(self)
        title = ui_text("group_scheme.rename")
        dialog.setWindowTitle(title)
        dialog.setLabelText(ui_text("group_scheme.name"))
        dialog.setTextValue(name)
        dialog.setOkButtonText(ui_text("common.apply"))
        dialog.setCancelButtonText(ui_text("common.cancel"))
        if dialog.exec() and dataset_id == self._dataset_id:
            self.rename_scheme_requested.emit(dataset_id, name, dialog.textValue())
        dialog.deleteLater()

    def _scheme_menu(self) -> QMenu | None:
        dataset_id = self._dataset_id
        keys = self._selected_scheme_keys()
        if dataset_id is None or not keys:
            return None
        groups = self._selected_scheme_groups(keys)
        if not groups and any(len(key) == 2 for key in keys):
            return None
        menu = QMenu(self)
        if groups:
            scheme = groups[0][0]
            names = [key[1] for key in groups]
            label = ui_count("groups.values_many", len(groups)) if len(groups) > 1 else ui_text("group_workbench.values")
            menu.addAction(label, lambda: self.scheme_group_values_requested.emit(dataset_id, scheme, names))
            peaks = menu.addAction(
                ui_text("peaks.action"), lambda: self.peaks_groups_requested.emit(dataset_id, scheme, names),
            )
            peaks.setEnabled(_connected(self, self.peaks_groups_requested))
            if len(groups) == 1:
                menu.addAction(ui_text("groups.edit"), lambda: self._edit_scheme_row(groups[0]))
        elif len(keys) == 1:
            scheme = keys[0][0]
            menu.addAction(ui_text("group_scheme.edit"), lambda: self._edit_scheme_row((scheme,)))
            menu.addAction(ui_text("group_workbench.new"), lambda: self.new_group_in_scheme_requested.emit(dataset_id, scheme))
            menu.addAction(ui_text("group_scheme.rename"), lambda: self._rename_scheme(dataset_id, scheme))
            menu.addAction(ui_text("group_scheme.copy"), lambda: self.copy_scheme_requested.emit(dataset_id, scheme))
        if menu.actions():
            menu.addSeparator()
        namespace = "groups" if groups else "group_scheme"
        label = ui_count(f"{namespace}.delete_many", len(keys)) if len(keys) > 1 else ui_text("common.delete")
        delete = menu.addAction(label, lambda: self._confirm_scheme_removal(dataset_id, keys))
        delete.setEnabled(_connected(self, self.delete_scheme_groups_requested if groups else self.delete_schemes_requested))
        return menu

    def _show_scheme_menu(self, pos: QPoint):
        if self._scheme_tree.itemAt(pos) is not None:
            _select_context_row(self._scheme_tree, pos)
            if (menu := self._scheme_menu()) is not None:
                menu.aboutToHide.connect(menu.deleteLater)
                menu.popup(self._scheme_tree.viewport().mapToGlobal(pos))

    def _delete_scheme_selection(self):
        if self._dataset_id is not None:
            self._confirm_scheme_removal(self._dataset_id, self._selected_scheme_keys())

    def _confirm_scheme_removal(self, dataset_id: int, keys: list[_SchemeRowKey]):
        if dataset_id != self._dataset_id or not keys or not self._scheme_rows.keys() >= set(keys):
            return
        groups = self._selected_scheme_groups(keys)
        if groups:
            signal, namespace = self.delete_scheme_groups_requested, "groups"
            names = [key[1] for key in groups]
            args = (dataset_id, groups[0][0], names)
        elif all(len(key) == 1 for key in keys):
            signal, namespace = self.delete_schemes_requested, "group_scheme"
            names = [key[0] for key in keys]
            args = (dataset_id, names)
        else:
            return
        if not _connected(self, signal):
            return
        dialog = self._scheme_removal_dialog(namespace, names)
        if _confirmed_removal(dialog) and dataset_id == self._dataset_id and self._scheme_rows.keys() >= set(keys):
            signal.emit(*args)

    def _scheme_removal_dialog(self, namespace: str, names: list[str]) -> QMessageBox:
        note = ui_text(f"{namespace}.delete_note")
        if len(names) == 1:
            return _removal_dialog(self, ui_text(f"{namespace}.delete_title"),
                                   ui_text(f"{namespace}.delete_prompt", name=names[0]), note)
        return _many_removal_dialog(self, namespace, names, note)


# Figure results

_ID_ROLE = Qt.ItemDataRole.UserRole
_WINDOW_STATE_ROLE = _ID_ROLE + 1
_BATCH_DISPLAY_ROLE = _ID_ROLE + 2
_CUSTOM_NAME_ROLE = _ID_ROLE + 3
_DEFAULT_NAME_ROLE = _ID_ROLE + 4
_REMOVED_COUNT_ROLE = _ID_ROLE + 5
type _RowKey = tuple[int] | ResultWindowKey


class _ResultBatchRow(QStyledItemDelegate):
    """给批次号及副标签保留空间，长数据集名只在正文位置省略。"""

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex):
        parts = index.data(_BATCH_DISPLAY_ROLE)
        if parts is None:
            super().paint(painter, option, index)
            return
        badge, name, detail = parts
        item = QStyleOptionViewItem(option)
        self.initStyleOption(item, index)
        item.text = ""
        style = item.widget.style() if item.widget is not None else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, item, painter, item.widget)

        selected = bool(item.state & QStyle.StateFlag.State_Selected)
        align = Qt.AlignmentFlag.AlignVCenter
        content = item.rect.adjusted(_CATALOG_ROW_INSET, 0, -_CATALOG_ROW_INSET, 0)
        painter.save()
        try:
            painter.setClipRect(item.rect, Qt.ClipOperation.IntersectClip)
            painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
            font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
            font.setPixelSize(11)
            font.setWeight(QFont.Weight.DemiBold)
            painter.setFont(font)
            width = max(24, painter.fontMetrics().horizontalAdvance(badge) + 12)
            tag = QRect(content.x(), content.y() + (content.height() - 20) // 2, width, 20)
            painter.fillRect(tag, QColor(255, 255, 255, 42) if selected else QColor("#eff6ff"))
            painter.setPen(QColor("#ffffff" if selected else "#bfdbfe"))
            painter.drawRect(tag.adjusted(0, 0, -1, -1))
            painter.setPen(QColor("#ffffff" if selected else "#1e40af"))
            painter.drawText(tag, Qt.AlignmentFlag.AlignCenter, badge)

            text_x = tag.x() + tag.width() + 8
            available = max(0, content.right() + 1 - text_x)
            painter.setFont(_detail_font(item.font))
            detail_width = min(available, painter.fontMetrics().horizontalAdvance(detail))
            if detail_width:
                suffix = QRect(content.right() + 1 - detail_width, content.y(), detail_width, content.height())
                painter.setPen(QColor("#dbeafe" if selected else "#64748b"))
                suffix_text = painter.fontMetrics().elidedText(detail, Qt.TextElideMode.ElideRight, detail_width)
                painter.drawText(suffix, align | Qt.AlignmentFlag.AlignRight, suffix_text)

            painter.setFont(item.font)
            painter.setPen(QColor("#ffffff" if selected else "#0f172a"))
            width = max(0, available - detail_width - (8 if detail_width else 0))
            label = QRect(text_x, content.y(), width, content.height())
            text = painter.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, width)
            painter.drawText(label, align | Qt.AlignmentFlag.AlignLeft, text)
        finally:
            painter.restore()


def _window_indicator(active: bool | None, *, hidden: bool = False) -> QIcon:
    def draw(painter: QPainter, mode: QIcon.Mode):
        if active is None:
            return
        normal_ink = "#1e40af" if active else "#64748b"
        ink = QColor("#ffffff" if mode == QIcon.Mode.Selected else normal_ink)
        if active:
            painter.fillRect(2, 3, 12, 10, ink)
        elif hidden:
            for x in (2, 6, 10):
                painter.fillRect(x, 3, 2, 1, ink)
                painter.fillRect(x, 12, 2, 1, ink)
            for y in (3, 7, 11):
                painter.fillRect(2, y, 1, 2, ink)
                painter.fillRect(13, y, 1, 2, ink)
        else:
            painter.fillRect(2, 3, 12, 2, ink)
            painter.fillRect(2, 5, 1, 7, ink)
            painter.fillRect(13, 5, 1, 7, ink)
            painter.fillRect(2, 12, 12, 1, ink)

    return render_hidpi_icon(16, 16, draw, modes=(QIcon.Mode.Normal, QIcon.Mode.Selected))


class ResultTree(QWidget):
    """显示绘图批次和图形，并提供对应的目录操作。"""
    open_requested = Signal(int, object)
    count_changed = Signal(int)
    open_many_requested = Signal(list)
    hide_requested = Signal(int, object)
    hide_many_requested = Signal(list)
    close_many_requested = Signal(list)
    delete_batch_requested = Signal(int)
    delete_batches_requested = Signal(list)
    delete_figures_requested = Signal(list)
    restore_figures_requested = Signal(int)
    rename_batch_requested = Signal(int, object)
    rename_figure_requested = Signal(int, object, object)  # 批号、图键（全部页为 None）、别名（None 恢复默认）。
    export_requested = Signal(int, str, object)  # batch ID, export scope, figure key
    export_many_requested = Signal(object)  # ResultExportSelection
    edit_batch_requested = Signal(int)
    edit_figure_requested = Signal(int, object)

    def __init__(self):
        super().__init__()
        self._editing_enabled = False
        self._rows: dict[_RowKey, QTreeWidgetItem] = {}
        self._window_statuses: dict[ResultWindowKey, tuple[WindowState, bool]] = {}
        self._open_icon = _window_indicator(False)
        self._active_icon = _window_indicator(True)
        self._hidden_icon = _window_indicator(False, hidden=True)
        self._closed_icon = _window_indicator(None)
        self._tree = _CatalogTree()
        self._tree.setObjectName("resultTree")
        self._tree.setAccessibleName(ui_text("result.catalog"))
        self._tree.setHeaderHidden(True)
        self._tree.setUniformRowHeights(True)
        self._tree.setItemDelegate(_ResultBatchRow(self._tree))
        self._tree.setIndentation(16)
        self._tree.setExpandsOnDoubleClick(False)
        self._tree.setAllColumnsShowFocus(True)
        self._tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._tree.setTextElideMode(Qt.TextElideMode.ElideRight)
        self._tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._tree.customContextMenuRequested.connect(self._context_menu)
        self._tree.itemDoubleClicked.connect(self._double_click_item)
        self._tree.enter_pressed.connect(self._open_selection)
        self._tree.delete_pressed.connect(self._delete_selection)
        self._tree.rename_pressed.connect(self._rename_selection)

        self._empty = make_label(ui_text("result.empty"), "empty")
        self._empty.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self._empty.setContentsMargins(8, 8, 8, 8)
        self._empty.setWordWrap(True)
        self._content = QStackedWidget()
        self._content.addWidget(self._empty)
        self._content.addWidget(self._tree)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._content)

    def set_editing_enabled(self, enabled: bool):
        """在接线层具备编辑动作后显示批次和图形编辑入口。"""
        self._editing_enabled = enabled

    def reset(self):
        """丢弃旧批次的选择、展开和图窗状态，保留编辑入口的接线能力。"""
        self.set_results([])
        self._tree.scrollToTop()

    def set_results(self, batches: Sequence[ResultItem]):
        """重建批次及图形行，并恢复仍在目录中的选择与展开状态。"""
        current = self._row_key(self._tree.currentItem())
        selected = self._selected_keys()
        expanded = {key: item.isExpanded() for key, item in self._rows.items() if len(key) == 1}
        font = self._tree.font()
        font.setWeight(QFont.Weight.DemiBold)
        with QSignalBlocker(self._tree):
            self._tree.clear()
            self._rows.clear()
            self._window_statuses.clear()
            for batch in batches:
                batch_id = batch["id"]
                title = batch["title"]
                default_name = batch.get("dataset_name", title)
                custom_name = batch.get("custom_name")
                root = QTreeWidgetItem([title])
                root.setData(0, _ID_ROLE, batch_id)
                root.setData(0, _CUSTOM_NAME_ROLE, custom_name)
                root.setData(0, _DEFAULT_NAME_ROLE, default_name)
                root.setData(0, _REMOVED_COUNT_ROLE, batch.get("removed_count", 0))
                description = f"{title}\n{default_name}" if custom_name and default_name not in title else title
                root.setToolTip(0, plain_tooltip(description))
                root.setData(0, Qt.ItemDataRole.AccessibleTextRole, description)
                tag = ui_text("figure.batch_tag", id=batch_id)
                root.setData(0, _BATCH_DISPLAY_ROLE, [tag, custom_name or default_name, batch.get("detail_label", "")])
                root.setFont(0, font)
                self._tree.addTopLevelItem(root)
                self._rows[(batch_id,)] = root

                for figure in batch["figures"]:
                    key = figure["key"]
                    title = figure["title"]
                    item = QTreeWidgetItem(root, [title])
                    item.setData(0, _ID_ROLE, key)
                    item.setData(0, _CUSTOM_NAME_ROLE, figure.get("custom_name"))
                    item.setData(0, _DEFAULT_NAME_ROLE, figure.get("default_title", title))
                    state = figure["window_state"]
                    active = state == "visible" and figure["active"]
                    self._render_window_state(item, state, active)
                    self._rows[(batch_id, key)] = item
                    if state != "closed":
                        self._window_statuses[(batch_id, key)] = (state, active)
                root.setExpanded(expanded.get((batch_id,), True))

            self._tree.restore_selection(self._rows, selected, current)
        self._content.setCurrentWidget(self._tree if batches else self._empty)
        self.count_changed.emit(sum(len(batch["figures"]) for batch in batches))

    def set_window_states(
        self, states: Mapping[tuple[int, FigureKey], WindowState], active: tuple[int, FigureKey] | None,
    ):
        """更新现有图形行。快照省略的窗口视为关闭。"""
        previous = self._window_statuses
        current: dict[tuple[int, FigureKey], tuple[WindowState, bool]] = {
            key: (state, state == "visible" and key == active)
            for key, state in states.items()
            if state != "closed" and key in self._rows
        }
        closed: tuple[WindowState, bool] = ("closed", False)
        with QSignalBlocker(self._tree):
            for key in previous.keys() | current.keys():
                status = current.get(key, closed)
                if previous.get(key, closed) != status:
                    self._render_window_state(self._rows[key], *status)
        self._window_statuses = current

    def _render_window_state(self, item: QTreeWidgetItem, state: WindowState, active: bool):
        if state == "closed":
            icon, label = self._closed_icon, ui_text("result.closed")
        elif state == "hidden":
            icon, label = self._hidden_icon, ui_text("result.hidden")
        elif active:
            icon, label = self._active_icon, ui_text("result.active")
        else:
            icon, label = self._open_icon, ui_text("result.open")
        description = f"{item.text(0)} · {label}"
        item.setData(0, _WINDOW_STATE_ROLE, state)
        item.setIcon(0, icon)
        item.setToolTip(0, plain_tooltip(description))
        item.setData(0, Qt.ItemDataRole.AccessibleTextRole, description)

    def _row_key(self, item: QTreeWidgetItem | None) -> _RowKey | None:
        if item is None:
            return None
        parent = item.parent()
        value = item.data(0, _ID_ROLE)
        if parent is None:
            return (value,)
        return parent.data(0, _ID_ROLE), value

    def _double_click_item(self, item: QTreeWidgetItem):
        """批次行切换展开状态，单图行打开对应窗口。"""
        key = self._row_key(item)
        if key is None:
            return
        if len(key) == 2:
            self.open_requested.emit(*key)
        else:
            item.setExpanded(not item.isExpanded())

    def _open_selection(self):
        keys = self._selected_keys()
        if len(keys) == 1 and len(keys[0]) == 2:
            self.open_requested.emit(*keys[0])
        elif targets := self._figure_targets(keys):
            self.open_many_requested.emit(targets)

    def _selected_keys(self) -> list[_RowKey]:
        return [key for key, item in self._rows.items() if item.isSelected()]

    def _figure_targets(self, keys: Sequence[_RowKey]) -> list[ResultWindowKey]:
        selected = set(keys)
        return [key for key in self._rows if len(key) == 2 and (key in selected or (key[0],) in selected)]

    def _rename_selection(self):
        keys = self._selected_keys()
        if len(keys) == 1:
            self._rename_entry(keys[0])

    def _rename_entry(self, key: _RowKey):
        item = self._rows.get(key)
        batch = len(key) == 1
        signal = self.rename_batch_requested if batch else self.rename_figure_requested
        if item is None or not _connected(self, signal):
            return
        current = item.data(0, _CUSTOM_NAME_ROLE)
        name = _ask_name(self, ui_text("result.rename"), ui_text("result.rename_label"), current or "",
                         placeholder=item.data(0, _DEFAULT_NAME_ROLE))
        if name is not None and (name or None) != current and key in self._rows:
            signal.emit(*key, name or None)

    def _add_rename_action(self, menu: QMenu, key: _RowKey):
        signal = self.rename_batch_requested if len(key) == 1 else self.rename_figure_requested
        action = menu.addAction(ui_text("result.rename"), lambda: self._rename_entry(key))
        action.setEnabled(_connected(self, signal))

    def _single_figure_menu(self, key: ResultWindowKey) -> QMenu:
        menu = QMenu(self)
        batch_id, figure_key = key
        menu.addAction(ui_text("result.reopen"), lambda: self.open_requested.emit(batch_id, figure_key))
        if self._editing_enabled:
            label = "edit.choose_page" if figure_key is None else "edit.figure"
            menu.addAction(ui_text(label), lambda: self.edit_figure_requested.emit(batch_id, figure_key))
        state = self._rows[key].data(0, _WINDOW_STATE_ROLE)
        if state == "visible":
            menu.addAction(ui_text("result.hide_window"), lambda: self.hide_requested.emit(batch_id, figure_key))
        if state != "closed":
            action = menu.addAction(ui_text("result.close_window"), lambda: self.close_many_requested.emit([key]))
            action.setEnabled(_connected(self, self.close_many_requested))
        self._add_export_action(menu, "figure", [key])
        self._add_rename_action(menu, key)
        self._add_delete_figures_action(menu, [key])
        return menu

    def _result_menu(self, keys: list[_RowKey]) -> QMenu:
        if len(keys) == 1 and len(keys[0]) == 2:
            return self._single_figure_menu(keys[0])
        menu = QMenu(self)
        targets = self._figure_targets(keys)
        only_batches = all(len(key) == 1 for key in keys)
        only_figures = all(len(key) == 2 for key in keys)
        if only_batches and len(keys) == 1:
            labels = [ui_text(f"result.{action}_batch_windows") for action in ("open", "hide", "close")]
        else:
            suffix = "batches" if only_batches else "many"
            count = len(keys) if only_batches else len(targets)
            labels = [ui_text(f"result.{action}_{suffix}", count=count) for action in ("open", "hide", "close")]
        self._add_window_actions(menu, targets, labels)
        if only_batches:
            batch_ids = [key[0] for key in keys]
            menu.addSeparator()
            if self._editing_enabled and len(batch_ids) == 1:
                menu.addAction(ui_text("edit.batch"), lambda: self.edit_batch_requested.emit(batch_ids[0]))
            self._add_export_action(menu, "batch", [(batch_id, None) for batch_id in batch_ids])
            if len(batch_ids) == 1:
                self._add_rename_action(menu, (batch_ids[0],))
                count = self._rows[(batch_ids[0],)].data(0, _REMOVED_COUNT_ROLE)
                if count:
                    restore = menu.addAction(ui_text("result.restore_removed", count=count),
                                             lambda: self.restore_figures_requested.emit(batch_ids[0]))
                    restore.setEnabled(_connected(self, self.restore_figures_requested))
            menu.addSeparator()
            label = ui_text("result.delete_batch") if len(batch_ids) == 1 else ui_count("result.delete_many", len(batch_ids))
            remove = menu.addAction(label, lambda: self._confirm_delete_batches(batch_ids))
            signal = self.delete_batch_requested if len(batch_ids) == 1 else self.delete_batches_requested
            remove.setEnabled(_connected(self, signal))
        elif only_figures:
            menu.addSeparator()
            self._add_export_action(menu, "figure", targets)
            self._add_delete_figures_action(menu, keys)
        elif _connected(self, self.delete_figures_requested):
            menu.addSeparator()
            self._add_delete_figures_action(menu, keys)
        return menu

    def _add_window_actions(self, menu: QMenu, targets: list[ResultWindowKey], labels: Sequence[str]):
        states = [self._rows[key].data(0, _WINDOW_STATE_ROLE) for key in targets]
        actions = (
            (self.open_many_requested, any(state != "visible" for state in states)),
            (self.hide_many_requested, "visible" in states),
            (self.close_many_requested, any(state != "closed" for state in states)),
        )
        for label, (signal, enabled) in zip(labels, actions, strict=True):
            action = menu.addAction(label, lambda target_signal=signal: target_signal.emit(targets))
            action.setEnabled(enabled and _connected(self, signal))

    def _add_export_action(self, menu: QMenu, scope: ExportScope, targets: list[ResultWindowKey]):
        if len(targets) == 1:
            batch_id, key = targets[0]
            signal = self.export_requested
            label = ui_text(f"result.export_{scope}")
            action = menu.addAction(label, lambda: signal.emit(batch_id, scope, key))
        else:
            signal = self.export_many_requested
            values: ResultExportSelection = {"scope": scope, "targets": targets}
            label = ui_text(f"result.export_{scope}_many", count=len(targets))
            action = menu.addAction(label, lambda: signal.emit(values))
        action.setEnabled(bool(targets) and _connected(self, signal))

    def _delete_selection(self):
        keys = self._selected_keys()
        if keys and all(len(key) == 1 for key in keys):
            self._confirm_delete_batches([key[0] for key in keys])
        else:
            self._confirm_delete_figures(keys)

    def _add_delete_figures_action(self, menu: QMenu, keys: list[_RowKey]):
        action = menu.addAction(ui_text("result.delete_figures"), lambda: self._confirm_delete_figures(keys))
        action.setEnabled(_connected(self, self.delete_figures_requested) and
                          all(len(key) == 2 or self._rows[key].childCount() > 0 for key in keys))

    def _confirm_delete_figures(self, keys: list[_RowKey]):
        if not _connected(self, self.delete_figures_requested):
            return
        if any(key not in self._rows or (len(key) == 1 and not self._rows[key].childCount()) for key in keys):
            return
        targets = self._figure_targets(keys)
        if not targets:
            return
        by_batch: dict[int, list[ResultWindowKey]] = {}
        for key in targets:
            by_batch.setdefault(key[0], []).append(key)
        groups, figures = [], []
        for batch_id, selected in by_batch.items():
            root = self._rows[(batch_id,)]
            if len(selected) == root.childCount():
                groups.append(ui_text("result.delete_target_batch", title=root.text(0)))
            else:
                figures.extend(ui_text("result.delete_target_figure", batch=root.text(0), title=self._rows[key].text(0))
                               for key in selected)
        dialog = _many_removal_dialog(self, "result.figure", groups + figures, ui_text("result.delete_figures_note"))
        if _confirmed_removal(dialog):
            self.delete_figures_requested.emit(targets)

    def _confirm_delete_batches(self, batch_ids: list[int]):
        signal = self.delete_batch_requested if len(batch_ids) == 1 else self.delete_batches_requested
        if not _connected(self, signal):
            return
        labels = [self._rows[(batch_id,)].text(0) for batch_id in batch_ids if (batch_id,) in self._rows]
        if len(labels) != len(batch_ids):
            return
        note = ui_text("result.delete_batch_note")
        if len(batch_ids) == 1:
            dialog = _removal_dialog(self, ui_text("result.delete_batch"),
                                     ui_text("result.delete_batch_prompt", batch=labels[0]), note)
        else:
            dialog = _many_removal_dialog(self, "result", labels, note)
        if _confirmed_removal(dialog):
            if len(batch_ids) == 1:
                self.delete_batch_requested.emit(batch_ids[0])
            else:
                self.delete_batches_requested.emit(batch_ids)

    def _context_menu(self, position: QPoint):
        if self._tree.itemAt(position) is None:
            return
        _select_context_row(self._tree, position)
        keys = self._selected_keys()
        if not keys:
            return
        menu = self._result_menu(keys)
        menu.exec(self._tree.viewport().mapToGlobal(position))
        menu.deleteLater()
