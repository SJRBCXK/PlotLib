"""提供工作台的「数据集」「组」「图形」目录。

条目按数据集编号或绘图键跟踪身份。批次结构变化时重建目录，图窗状态可以按现有行局部刷新。
"""

from collections.abc import Mapping, Sequence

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
    QRectF,
    QSignalBlocker,
    QSize,
    Qt,
    Signal,
    SignalInstance,
)
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QKeyEvent, QMouseEvent, QPainter, QPalette, QPen, QPolygonF
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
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
from plotlib_gui.panels.form_fields import style_icon
from plotlib_gui.theme.qt_theme import ElidedLabel, make_label, plain_tooltip, render_hidpi_icon
from plotlib_gui.view_types import (
    DatasetItem, ExportScope, FigureKey, GroupItem, ResultExportSelection, ResultItem, ResultWindowKey, SampleItem, WindowState,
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


class _CatalogTree(QTreeWidget):
    enter_pressed = Signal()
    delete_pressed = Signal()

    def __init__(self):
        super().__init__()
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)

    def selectionCommand(self, index: QModelIndex | QPersistentModelIndex, event: QEvent | None = None):
        if _right_mouse(event):
            return QItemSelectionModel.SelectionFlag.NoUpdate
        return super().selectionCommand(index, event)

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
        painter.fillRect(rect, QColor("#1e40af" if selected else "#f8fafc"))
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
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Delete):
            if not event.isAutoRepeat():
                signal = self.delete_pressed if event.key() == Qt.Key.Key_Delete else self.enter_pressed
                signal.emit()
            event.accept()
            return
        super().keyPressEvent(event)


# Datasets

_DATASET_SOURCE_ROLE = Qt.ItemDataRole.UserRole + 1


class DataSetList(QWidget):
    """以数据集编号跟踪目录项，并提供数据集操作入口。"""
    current_changed = Signal(object)  # int or None
    preview_requested = Signal(int)
    reorder_requested = Signal(int)
    manage_groups_requested = Signal(int)
    new_group_requested = Signal(int)
    delete_requested = Signal(int)
    delete_many_requested = Signal(list)

    def __init__(self):
        super().__init__()
        self._items: dict[int, QTreeWidgetItem] = {}
        self._last_current: int | None = None

        self._tree = _CatalogTree()
        self._tree.setObjectName("datasetTree")
        self._tree.setAccessibleName(ui_text("catalog.dataset_tree"))
        self._tree.setHeaderHidden(True)
        self._tree.setUniformRowHeights(True)
        self._tree.setIndentation(16)
        self._tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._tree.setTextElideMode(Qt.TextElideMode.ElideRight)
        self._tree.setAllColumnsShowFocus(True)
        self._tree.setExpandsOnDoubleClick(False)
        self._tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

        self._empty = make_label(ui_text("catalog.no_datasets"), "empty")
        self._empty.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self._content = QStackedWidget()
        self._content.addWidget(self._empty)
        self._content.addWidget(self._tree)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._content)

        self._tree.itemSelectionChanged.connect(self._emit_current)
        self._tree.currentItemChanged.connect(self._emit_current)
        self._tree.itemDoubleClicked.connect(self._preview_item)
        self._tree.enter_pressed.connect(self._preview_selection)
        self._tree.delete_pressed.connect(self._delete_selection)
        self._tree.customContextMenuRequested.connect(self._context_menu)

    def set_datasets(self, datasets: Sequence[DatasetItem]):
        """重建数据集树，静默恢复所选编号及焦点。"""
        focus = self._tree.currentItem()
        focused_id = focus.data(0, Qt.ItemDataRole.UserRole) if focus is not None else None
        selected = self._selected_ids()
        expanded = {dataset_id: item.isExpanded() for dataset_id, item in self._items.items()}
        with QSignalBlocker(self._tree):
            self._tree.clear()
            entries = {dataset["id"]: dataset for dataset in datasets}
            self._items = {}
            for dataset_id, dataset in entries.items():
                name = dataset["name"]
                source = dataset.get("source")
                item = QTreeWidgetItem([name])
                item.setData(0, Qt.ItemDataRole.UserRole, dataset_id)
                item.setData(0, _DATASET_SOURCE_ROLE, source)
                item.setToolTip(0, plain_tooltip(f"{name}\n{source}" if source else name))
                self._items[dataset_id] = item

            for dataset_id, item in self._items.items():
                parent_id = entries[dataset_id]["parent"]
                parent = self._items.get(parent_id) if parent_id is not None else None
                if parent is None:
                    self._tree.addTopLevelItem(item)
                else:
                    parent.addChild(item)

            for dataset_id, item in self._items.items():
                item.setExpanded(expanded.get(dataset_id, True))
            self._tree.restore_selection(self._items, selected, focused_id)

        self._content.setCurrentWidget(self._tree if self._items else self._empty)
        self._last_current = self.current_id()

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
        return next(iter(self._selected_ids()), None)

    def _selected_ids(self) -> list[int]:
        return [item.data(0, Qt.ItemDataRole.UserRole) for item in self._tree.selected_in_order()]

    def _emit_current(self):
        current = self.current_id()
        if current != self._last_current:
            self._last_current = current
            self.current_changed.emit(current)

    def _preview_item(self, item: QTreeWidgetItem):
        self.preview_requested.emit(item.data(0, Qt.ItemDataRole.UserRole))

    def _preview_selection(self):
        dataset_id = self.current_id()
        if dataset_id is not None:
            self.preview_requested.emit(dataset_id)

    def _context_menu(self, position: QPoint):
        item = self._tree.itemAt(position)
        if item is None:
            return
        _select_context_row(self._tree, position)
        selected = self._selected_ids()
        if not selected:
            return
        menu = self._dataset_menu(selected[0]) if len(selected) == 1 else self._datasets_menu(selected)
        menu.exec(self._tree.viewport().mapToGlobal(position))
        menu.deleteLater()

    def _dataset_menu(self, dataset_id: int) -> QMenu:
        menu = QMenu(self)
        menu.addAction(ui_text("common.data_preview"), lambda: self.preview_requested.emit(dataset_id))
        menu.addAction(ui_text("derive.action"), lambda: self.reorder_requested.emit(dataset_id))
        menu.addAction(ui_text("catalog.manage_groups"), lambda: self._manage_groups(dataset_id))
        menu.addAction(ui_text("workspace.new_group_action"), lambda: self.new_group_requested.emit(dataset_id))
        menu.addSeparator()
        menu.addAction(ui_text("catalog.delete_dataset"), lambda: self._confirm_delete(dataset_id))
        return menu

    def _datasets_menu(self, dataset_ids: list[int]) -> QMenu:
        menu = QMenu(self)
        delete = menu.addAction(ui_count("catalog.delete_many", len(dataset_ids)),
                                lambda: self._confirm_delete_many(dataset_ids))
        delete.setEnabled(_connected(self, self.delete_many_requested))
        return menu

    def _manage_groups(self, dataset_id: int):
        item = self._items.get(dataset_id)
        if item is not None:
            self._tree.setCurrentItem(item)
            self.manage_groups_requested.emit(dataset_id)

    def _dataset_label(self, dataset_id: int) -> str:
        item = self._items[dataset_id]
        name = item.text(0)
        source = item.data(0, _DATASET_SOURCE_ROLE)
        label = ui_text("catalog.dataset_with_source", name=name, source=source) if source else name
        if any(other_id != dataset_id and other.text(0) == name and other.data(0, _DATASET_SOURCE_ROLE) == source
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
_STYLE_LABELS = {
    "color": "common.color", "linestyle": "common.line_style", "marker": "common.marker", "hatch": "common.hatch",
}


class _GroupRow(QStyledItemDelegate):
    _action_width = 36

    @staticmethod
    def delete_rect(row: QRect) -> QRect:
        size = 24
        left = row.right() + 1 - (_GroupRow._action_width + size) // 2
        return QRect(left, row.top() + (row.height() - size) // 2, size, size)

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex) -> QSize:
        return QSize(0, 54)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex):
        item = QStyleOptionViewItem(option)
        self.initStyleOption(item, index)
        item.text = ""
        style = item.widget.style() if item.widget is not None else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, item, painter, item.widget)

        painter.save()
        try:
            painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
            painter.setClipRect(option.rect)
            rect = option.rect.adjusted(8, 6, -(self._action_width + 8), -6)
            selected = bool(option.state & QStyle.StateFlag.State_Selected)
            text_color = QPalette.ColorRole.HighlightedText if selected else QPalette.ColorRole.Text
            painter.setPen(option.palette.color(text_color))
            font = QFont(item.font)
            font.setWeight(QFont.Weight.DemiBold)
            painter.setFont(font)
            icons: list[QIcon] = index.data(_ICONS_ROLE)
            name_width = max(0, rect.width() - 24 * len(icons))
            align = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            name = painter.fontMetrics().elidedText(index.data(), Qt.TextElideMode.ElideRight, name_width)
            painter.drawText(QRect(rect.x(), rect.y(), name_width, 20), align, name)
            icon_mode = QIcon.Mode.Selected if selected else QIcon.Mode.Normal
            for offset, icon in enumerate(reversed(icons)):
                icon.paint(painter, rect.right() - 20 - 24 * offset, rect.y(), 20, 20, mode=icon_mode)

            font.setWeight(QFont.Weight.Normal)
            font.setPixelSize(13)
            painter.setFont(font)
            if not selected:
                painter.setPen(option.palette.color(QPalette.ColorRole.PlaceholderText))
            members = painter.fontMetrics().elidedText(index.data(_MEMBERS_ROLE), Qt.TextElideMode.ElideRight, rect.width())
            painter.drawText(QRect(rect.x(), rect.y() + 23, rect.width(), 18), align, members)
            view = self.parent()
            hovered = (isinstance(view, _GroupRows) and index == view.hovered_removal
                       and bool(option.state & QStyle.StateFlag.State_MouseOver))
            self._paint_delete(painter, option.rect, selected=selected, hovered=hovered)
        finally:
            painter.restore()

    def _paint_delete(self, painter: QPainter, row: QRect, *, selected: bool, hovered: bool):
        divider = QColor(255, 255, 255, 90) if selected else QColor("#e2e8f0")
        painter.fillRect(row.right() - self._action_width, row.top() + 8, 1, row.height() - 16, divider)
        button = self.delete_rect(row)
        if selected:
            background = QColor("#9f2d20") if hovered else QColor(Qt.GlobalColor.transparent)
            outline = QColor(255, 255, 255, 255 if hovered else 140)
            ink = QColor("#ffffff")
        else:
            background = QColor("#fef2f2" if hovered else "#f8fafc")
            outline = QColor("#9f2d20" if hovered else "#cbd5e1")
            ink = QColor("#9f2d20" if hovered else "#64748b")
        painter.fillRect(button.adjusted(1, 1, -1, -1), background)
        for edge in (
            QRect(button.left(), button.top(), button.width(), 1),
            QRect(button.left(), button.bottom(), button.width(), 1),
            QRect(button.left(), button.top() + 1, 1, button.height() - 2),
            QRect(button.right(), button.top() + 1, 1, button.height() - 2),
        ):
            painter.fillRect(edge, outline)
        center = QRectF(button).center()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(ink, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap))
        painter.drawLine(center + QPointF(-4, -4), center + QPointF(4, 4))
        painter.drawLine(center + QPointF(-4, 4), center + QPointF(4, -4))


class _GroupSummaryMember(QStyledItemDelegate):
    """将实际样品编号与名称分列，保留默认提示和可访问文本。"""

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex) -> QSize:
        return QSize(0, 24)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex):
        row = option.rect
        painter.save()
        painter.setClipRect(row)
        painter.fillRect(row.left(), row.bottom(), row.width(), 1, QColor("#e5e7eb"))
        badge = QRect(row.left() + 8, row.top() + 3, 28, row.height() - 6)
        painter.fillRect(badge, QColor("#e9eff6"))
        font = QFont(option.font)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor("#1e40af"))
        number = painter.fontMetrics().elidedText(str(index.data(_SAMPLE_NUMBER_ROLE)), Qt.TextElideMode.ElideLeft, 24)
        painter.drawText(badge.adjusted(0, 0, -2, 0), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, number)
        painter.setFont(option.font)
        painter.setPen(QColor("#0f172a"))
        text = QRect(badge.right() + 9, row.top(), max(0, row.right() - badge.right() - 16), row.height())
        name = painter.fontMetrics().elidedText(index.data(_SAMPLE_NAME_ROLE), Qt.TextElideMode.ElideRight, text.width())
        painter.drawText(text, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, name)
        painter.restore()


class _GroupRows(QListWidget):
    edit_requested = Signal(str)
    delete_requested = Signal(str)
    delete_pressed = Signal()

    def __init__(self):
        super().__init__()
        self._pressed_remove = QPersistentModelIndex()
        self.hovered_removal = QPersistentModelIndex()
        self.setMouseTracking(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)

    def selectionCommand(self, index: QModelIndex | QPersistentModelIndex, event: QEvent | None = None):
        if _right_mouse(event):
            return QItemSelectionModel.SelectionFlag.NoUpdate
        return super().selectionCommand(index, event)

    def _item_at_delete(self, point: QPoint) -> QListWidgetItem | None:
        item = self.itemAt(point)
        if item is not None and _GroupRow.delete_rect(self.visualItemRect(item)).contains(point):
            return item
        return None

    def _delete_target(self, event: QMouseEvent) -> QListWidgetItem | None:
        return self._item_at_delete(event.position().toPoint()) if event.button() == Qt.MouseButton.LeftButton else None

    def _set_delete_hover(self, index: QPersistentModelIndex):
        previous = self.hovered_removal
        if previous == index:
            return
        self.hovered_removal = index
        for changed in (previous, index):
            if changed.isValid():
                self.viewport().update(self.visualRect(changed))
        if index.isValid():
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self.viewport().unsetCursor()

    def mouseMoveEvent(self, event: QMouseEvent):
        item = self._item_at_delete(event.position().toPoint())
        self._set_delete_hover(QPersistentModelIndex(self.indexFromItem(item)) if item is not None else QPersistentModelIndex())
        super().mouseMoveEvent(event)

    def leaveEvent(self, event: QEvent):
        self._set_delete_hover(QPersistentModelIndex())
        super().leaveEvent(event)

    def scrollContentsBy(self, dx: int, dy: int):
        self._set_delete_hover(QPersistentModelIndex())
        super().scrollContentsBy(dx, dy)

    def mousePressEvent(self, event: QMouseEvent):
        if (item := self._delete_target(event)) is not None:
            self._pressed_remove = QPersistentModelIndex(self.indexFromItem(item))
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent):
        index, self._pressed_remove = self._pressed_remove, QPersistentModelIndex()
        if index.isValid():
            event.accept()
            if (item := self._delete_target(event)) is not None and self.indexFromItem(item) == index:
                self.delete_requested.emit(item.text())
        else:
            super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent):
        if self._delete_target(event) is not None:
            event.accept()
        elif (item := self.itemAt(event.position().toPoint())) is not None and event.button() == Qt.MouseButton.LeftButton:
            event.accept()
            self.edit_requested.emit(item.text())
        else:
            super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event: QKeyEvent):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Delete):
            event.accept()
            if not event.isAutoRepeat():
                if event.key() == Qt.Key.Key_Delete:
                    self.delete_pressed.emit()
                else:
                    items = self.selectedItems()
                    if len(items) == 1:
                        self.edit_requested.emit(items[0].text())
        else:
            super().keyPressEvent(event)


class GroupList(QWidget):
    """按当前数据集显示分组及其样式小样。"""
    edit_requested = Signal(int, str)
    delete_requested = Signal(int, str)
    delete_many_requested = Signal(int, list)
    values_requested = Signal(int, str)
    values_many_requested = Signal(int, list)
    new_group_requested = Signal(int)

    def __init__(self):
        super().__init__()
        self._dataset_id: int | None = None

        self._groups: dict[str, GroupItem] = {}
        self._sample_names: dict[int, str] = {}

        self._list = _GroupRows()
        self._list.setObjectName("groupList")
        self._list.setAccessibleName(ui_text("groups.list"))
        self._list.setUniformItemSizes(True)
        self._list.setItemDelegate(_GroupRow(self._list))
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._list.customContextMenuRequested.connect(self._show_group_menu)
        self._list.edit_requested.connect(self._edit_group)
        self._list.delete_requested.connect(self._delete_group)
        self._list.delete_pressed.connect(self._delete_selection)
        self._empty = make_label("", "empty")
        self._empty.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self._content = QStackedWidget()
        self._content.addWidget(self._empty)
        self._content.addWidget(self._list)

        self._summary = QFrame()
        self._summary.setObjectName("groupSummaryCard")
        header = QFrame()
        header.setObjectName("groupSummaryHeader")
        self._summary_name = ElidedLabel()
        self._summary_name.setObjectName("groupSummaryName")
        self._summary_count = QLabel()
        self._summary_count.setObjectName("groupSummaryCount")
        self._summary_members = QListWidget()
        self._summary_members.setObjectName("groupSummaryMembers")
        self._summary_members.setAccessibleName(ui_text("group_workbench.members"))
        self._summary_members.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._summary_members.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._summary_members.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        self._summary_members.setUniformItemSizes(True)
        self._summary_members.setItemDelegate(_GroupSummaryMember(self._summary_members))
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
        self._new.setFixedHeight(48)
        self._new.clicked.connect(self._new_group)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 16)
        layout.setSpacing(8)
        layout.addWidget(self._content, 1)
        layout.addWidget(self._summary)
        layout.addWidget(self._new)

        self._list.itemSelectionChanged.connect(self._refresh_summary)
        self.set_groups(None, [])

    def set_groups(self, dataset_id: int | None, groups: Sequence[GroupItem]):
        """以指定数据集为上下文更新分组列表。"""
        same_dataset = dataset_id == self._dataset_id
        current_item = self._list.currentItem() if same_dataset else None
        current = current_item.text() if current_item is not None else None
        selected = set(self._selected_names()) if same_dataset else set()
        if not same_dataset:
            self._sample_names.clear()
        self._dataset_id = dataset_id
        self._groups = {group["name"]: group for group in groups}
        with QSignalBlocker(self._list):
            self._list._set_delete_hover(QPersistentModelIndex())
            self._list.clear()
            restored: list[QListWidgetItem] = []
            focus = None
            if dataset_id is not None:
                for group in groups:
                    name = group["name"]
                    samples = ui_text("groups.sample_separator").join(map(str, group["num"]))
                    members = ui_text("groups.members", samples=samples)
                    styles = [(field, value) for field in _STYLE_LABELS if (value := group.get(field)) is not None]
                    details = [f"{ui_text(_STYLE_LABELS[field])} {value}" for field, value in styles]
                    item = QListWidgetItem(name)
                    item.setData(_MEMBERS_ROLE, members)
                    item.setData(_ICONS_ROLE, [style_icon(field, value) for field, value in styles])
                    item.setToolTip(plain_tooltip("\n".join([name, members, *details])))
                    accessible_text = ui_text("groups.accessible_separator").join([name, members, *details])
                    item.setData(Qt.ItemDataRole.AccessibleTextRole, accessible_text)
                    self._list.addItem(item)
                    if name == current:
                        focus = item
                    if name in selected:
                        restored.append(item)
                if focus is None and restored:
                    focus = restored[0]
                if focus is not None:
                    self._list.setCurrentItem(focus, QItemSelectionModel.SelectionFlag.NoUpdate)
                for item in restored:
                    item.setSelected(True)

        self._empty.setText(ui_text("common.select_dataset_first") if dataset_id is None else ui_text("groups.empty"))
        self._content.setCurrentWidget(self._list if self._list.count() else self._empty)
        self._new.setVisible(dataset_id is not None)
        self._refresh_summary()

    def set_samples(self, samples: Sequence[SampleItem]):
        """更新当前数据集的样品名，按分组成员顺序显示摘要。"""
        self._sample_names = {sample["id"]: sample["name"] for sample in samples}
        self._refresh_summary()

    def _selected_name(self) -> str | None:
        focus = self._list.currentItem()
        return focus.text() if focus is not None and focus.isSelected() else next(iter(self._selected_names()), None)

    def _selected_names(self) -> list[str]:
        items = (self._list.item(row) for row in range(self._list.count()))
        return [item.text() for item in items if item.isSelected()]

    def _refresh_summary(self):
        names = self._selected_names()
        self._summary.setVisible(bool(names))
        self._summary_members.clear()
        if not names:
            return
        group = self._groups[names[0]] if len(names) == 1 else None
        samples = group["num"] if group is not None else list(
            dict.fromkeys(sample for name in names for sample in self._groups[name]["num"])
        )
        title = group["name"] if group is not None else ui_count("groups.selected", len(names))
        self._summary_name.set_full_text(title)
        self._summary_count.setText(ui_count("group_workbench.sample_count", len(samples)))
        self._summary_members.setFixedHeight(min(96, max(52, len(samples) * 24 + 4)))
        for sample in samples:
            sample_name = self._sample_names.get(sample)
            label = f"{sample} · {sample_name}" if sample_name is not None else ui_text("common.sample_no", sample=sample)
            item = QListWidgetItem(label, self._summary_members)
            item.setData(_SAMPLE_NUMBER_ROLE, sample)
            item.setData(_SAMPLE_NAME_ROLE, sample_name or "")
            item.setToolTip(plain_tooltip(label))
        for field, swatch in zip(_STYLE_LABELS, self._style_swatches, strict=True):
            value = group.get(field) if group is not None else None
            swatch.setVisible(value is not None)
            if value is not None:
                swatch.setPixmap(style_icon(field, value).pixmap(swatch.size(), max(2.0, swatch.devicePixelRatioF())))
                swatch.setToolTip(plain_tooltip(f"{ui_text(_STYLE_LABELS[field])} · {value}"))

    def _edit_group(self, name: str):
        if self._dataset_id is not None:
            self.edit_requested.emit(self._dataset_id, name)

    def _new_group(self):
        if self._dataset_id is not None:
            self.new_group_requested.emit(self._dataset_id)

    def _group_menu(self, dataset_id: int, name: str) -> QMenu:
        menu = QMenu(self)
        values = menu.addAction(ui_text("group_workbench.values"), lambda: self.values_requested.emit(dataset_id, name))
        values.setEnabled(_connected(self, self.values_requested))
        menu.addAction(ui_text("groups.edit"), lambda: self.edit_requested.emit(dataset_id, name))
        menu.addSeparator()
        menu.addAction(ui_text("common.delete"), lambda: self._delete_group(name, dataset_id))
        return menu

    def _groups_menu(self, dataset_id: int, names: list[str]) -> QMenu:
        menu = QMenu(self)
        values = menu.addAction(ui_count("groups.values_many", len(names)),
                                lambda: self.values_many_requested.emit(dataset_id, names))
        values.setEnabled(_connected(self, self.values_many_requested))
        menu.addSeparator()
        delete = menu.addAction(ui_count("groups.delete_many", len(names)), lambda: self._delete_groups(dataset_id, names))
        delete.setEnabled(_connected(self, self.delete_many_requested))
        return menu

    def _show_group_menu(self, pos: QPoint):
        item = self._list.itemAt(pos)
        if item is not None and self._dataset_id is not None:
            _select_context_row(self._list, pos)
            selected = self._selected_names()
            if not selected:
                return
            menu = (self._group_menu(self._dataset_id, selected[0]) if len(selected) == 1
                    else self._groups_menu(self._dataset_id, selected))
            menu.aboutToHide.connect(menu.deleteLater)
            menu.popup(self._list.viewport().mapToGlobal(pos))

    def _delete_confirmation(self, name: str) -> QMessageBox:
        return _removal_dialog(self, ui_text("groups.delete_title"), ui_text("groups.delete_prompt", name=name),
                               ui_text("groups.delete_note"))

    def _delete_group(self, name: str, dataset_id: int | None = None):
        target = self._dataset_id if dataset_id is None else dataset_id
        if target is None or target != self._dataset_id:
            return
        if _confirmed_removal(self._delete_confirmation(name)) and target == self._dataset_id:
            self.delete_requested.emit(target, name)

    def _delete_groups(self, dataset_id: int, names: list[str]):
        if (dataset_id != self._dataset_id or not _connected(self, self.delete_many_requested)
                or not self._groups.keys() >= set(names)):
            return
        dialog = _many_removal_dialog(self, "groups", names, ui_text("groups.delete_note"))
        if _confirmed_removal(dialog) and dataset_id == self._dataset_id:
            self.delete_many_requested.emit(dataset_id, names)

    def _delete_selection(self):
        selected = self._selected_names()
        if len(selected) == 1:
            self._delete_group(selected[0])
        elif selected and self._dataset_id is not None:
            self._delete_groups(self._dataset_id, selected)


# Figure results

_ID_ROLE = Qt.ItemDataRole.UserRole
_WINDOW_STATE_ROLE = _ID_ROLE + 1
_BATCH_DISPLAY_ROLE = _ID_ROLE + 2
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
        content = item.rect.adjusted(8, 0, -8, 0)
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
            detail_font = QFont(item.font)
            detail_font.setPixelSize(12)
            detail_font.setWeight(QFont.Weight.Normal)
            painter.setFont(detail_font)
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
    open_many_requested = Signal(list)
    hide_requested = Signal(int, object)
    hide_many_requested = Signal(list)
    close_many_requested = Signal(list)
    delete_batch_requested = Signal(int)
    delete_batches_requested = Signal(list)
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
        self._tree.setAllColumnsShowFocus(True)
        self._tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._tree.setTextElideMode(Qt.TextElideMode.ElideRight)
        self._tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._tree.customContextMenuRequested.connect(self._context_menu)
        self._tree.itemDoubleClicked.connect(self._request_open)
        self._tree.enter_pressed.connect(self._open_selection)
        self._tree.delete_pressed.connect(self._delete_selection)

        self._empty = make_label(ui_text("result.empty"), "empty")
        self._empty.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self._content = QStackedWidget()
        self._content.addWidget(self._empty)
        self._content.addWidget(self._tree)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 16)
        layout.addWidget(self._content)

    def set_editing_enabled(self, enabled: bool):
        """在接线层具备编辑动作后显示批次和图形编辑入口。"""
        self._editing_enabled = enabled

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
                root = QTreeWidgetItem([title])
                root.setData(0, _ID_ROLE, batch_id)
                root.setToolTip(0, plain_tooltip(title))
                root.setData(0, Qt.ItemDataRole.AccessibleTextRole, title)
                tag = ui_text("figure.batch_tag", id=batch_id)
                root.setData(0, _BATCH_DISPLAY_ROLE, [tag, batch.get("dataset_name", title), batch.get("detail_label", "")])
                root.setFont(0, font)
                self._tree.addTopLevelItem(root)
                self._rows[(batch_id,)] = root

                for figure in batch["figures"]:
                    key = figure["key"]
                    title = figure["title"]
                    item = QTreeWidgetItem(root, [title])
                    item.setData(0, _ID_ROLE, key)
                    state = figure["window_state"]
                    active = state == "visible" and figure["active"]
                    self._render_window_state(item, state, active)
                    self._rows[(batch_id, key)] = item
                    if state != "closed":
                        self._window_statuses[(batch_id, key)] = (state, active)
                root.setExpanded(expanded.get((batch_id,), True))

            self._tree.restore_selection(self._rows, selected, current)
        self._content.setCurrentWidget(self._tree if batches else self._empty)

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

    def _request_open(self, item: QTreeWidgetItem):
        key = self._row_key(item)
        if key is not None and len(key) == 2:
            self.open_requested.emit(*key)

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
            menu.addSeparator()
            label = ui_text("result.delete_batch") if len(batch_ids) == 1 else ui_count("result.delete_many", len(batch_ids))
            remove = menu.addAction(label, lambda: self._confirm_delete_batches(batch_ids))
            signal = self.delete_batch_requested if len(batch_ids) == 1 else self.delete_batches_requested
            remove.setEnabled(_connected(self, signal))
        elif only_figures:
            menu.addSeparator()
            self._add_export_action(menu, "figure", targets)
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
