"""提供工作台的「数据集」「组」「图形」目录。

条目按数据集编号或绘图键跟踪身份。批次结构变化时重建目录，图窗状态可以按现有行局部刷新。
"""

from collections.abc import Mapping, Sequence

from PySide6.QtCore import (
    QEvent,
    QModelIndex,
    QPersistentModelIndex,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    QSignalBlocker,
    QSize,
    Qt,
    Signal,
)
from PySide6.QtGui import QColor, QFont, QIcon, QKeyEvent, QMouseEvent, QPainter, QPalette, QPen, QPolygonF
from PySide6.QtWidgets import (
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
    QVBoxLayout,
    QWidget,
)

from plotlib_gui.i18n import ui_count, ui_text
from plotlib_gui.panels.form_fields import style_icon
from plotlib_gui.theme.qt_theme import ElidedLabel, make_label, plain_tooltip, render_hidpi_icon
from plotlib_gui.view_types import DatasetItem, FigureKey, GroupItem, ResultItem, SampleItem, WindowState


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


class _CatalogTree(QTreeWidget):
    enter_pressed = Signal()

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
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if not event.isAutoRepeat():
                self.enter_pressed.emit()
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

    def __init__(self):
        super().__init__()
        self._items: dict[int, QTreeWidgetItem] = {}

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
        self._tree.itemDoubleClicked.connect(self._preview_item)
        self._tree.enter_pressed.connect(self._preview_selection)
        self._tree.customContextMenuRequested.connect(self._context_menu)

    def set_datasets(self, datasets: Sequence[DatasetItem]):
        """重建数据集树，并尽量保留按编号识别的当前项。"""
        current_id = self.current_id()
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

        self._content.setCurrentWidget(self._tree if self._items else self._empty)
        self.set_current(current_id)

    def set_current(self, dataset_id: int | None):
        """静默切换当前数据集，传入 None 时清除选择。"""
        with QSignalBlocker(self._tree):
            item = self._items.get(dataset_id) if dataset_id is not None else None
            if item is None:
                self._tree.setCurrentIndex(self._tree.rootIndex())
                self._tree.clearSelection()
            else:
                self._tree.setCurrentItem(item)
                self._tree.scrollToItem(item)

    def current_id(self) -> int | None:
        """返回当前选择的数据集编号或 None。"""
        items = self._tree.selectedItems()
        return items[0].data(0, Qt.ItemDataRole.UserRole) if items else None

    def _emit_current(self):
        self.current_changed.emit(self.current_id())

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
        dataset_id = item.data(0, Qt.ItemDataRole.UserRole)
        self._tree.setCurrentItem(item)
        menu = self._dataset_menu(dataset_id)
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

    def _manage_groups(self, dataset_id: int):
        item = self._items.get(dataset_id)
        if item is not None:
            self._tree.setCurrentItem(item)
            self.manage_groups_requested.emit(dataset_id)

    def _delete_confirmation(self, dataset_id: int) -> QMessageBox:
        item = self._items[dataset_id]
        name = item.text(0)
        source = item.data(0, _DATASET_SOURCE_ROLE)
        label = ui_text("catalog.dataset_with_source", name=name, source=source) if source else name
        if any(other_id != dataset_id and other.text(0) == name and other.data(0, _DATASET_SOURCE_ROLE) == source
               for other_id, other in self._items.items()):
            label = ui_text("catalog.dataset_with_id", name=label, id=dataset_id)

        return _removal_dialog(self, ui_text("catalog.delete_dataset_title"),
                               ui_text("catalog.delete_dataset_prompt", dataset=label), ui_text("catalog.delete_dataset_note"))

    def _confirm_delete(self, dataset_id: int):
        if dataset_id not in self._items:
            return
        if _confirmed_removal(self._delete_confirmation(dataset_id)):
            self.delete_requested.emit(dataset_id)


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

    def __init__(self):
        super().__init__()
        self._pressed_remove = QPersistentModelIndex()
        self.hovered_removal = QPersistentModelIndex()
        self.setMouseTracking(True)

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
        item = self.currentItem()
        if item is not None and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Delete):
            event.accept()
            if not event.isAutoRepeat():
                signal = self.delete_requested if event.key() == Qt.Key.Key_Delete else self.edit_requested
                signal.emit(item.text())
        else:
            super().keyPressEvent(event)


class GroupList(QWidget):
    """按当前数据集显示分组及其样式小样。"""
    edit_requested = Signal(int, str)
    delete_requested = Signal(int, str)
    values_requested = Signal(int, str)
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
        current = self._selected_name() if dataset_id == self._dataset_id else None
        if dataset_id != self._dataset_id:
            self._sample_names.clear()
        self._dataset_id = dataset_id
        self._groups = {group["name"]: group for group in groups}
        with QSignalBlocker(self._list):
            self._list._set_delete_hover(QPersistentModelIndex())
            self._list.clear()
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
                        self._list.setCurrentItem(item)

        self._empty.setText(ui_text("common.select_dataset_first") if dataset_id is None else ui_text("groups.empty"))
        self._content.setCurrentWidget(self._list if self._list.count() else self._empty)
        self._new.setVisible(dataset_id is not None)
        self._refresh_summary()

    def set_samples(self, samples: Sequence[SampleItem]):
        """更新当前数据集的样品名，按分组成员顺序显示摘要。"""
        self._sample_names = {sample["id"]: sample["name"] for sample in samples}
        self._refresh_summary()

    def _selected_name(self) -> str | None:
        items = self._list.selectedItems()
        return items[0].text() if items else None

    def _refresh_summary(self):
        name = self._selected_name()
        group = self._groups.get(name) if name is not None else None
        self._summary.setVisible(group is not None)
        self._summary_members.clear()
        if group is None:
            return
        self._summary_name.set_full_text(group["name"])
        self._summary_count.setText(ui_count("group_workbench.sample_count", len(group["num"])))
        self._summary_members.setFixedHeight(min(96, max(52, len(group["num"]) * 24 + 4)))
        for sample in group["num"]:
            sample_name = self._sample_names.get(sample)
            label = f"{sample} · {sample_name}" if sample_name is not None else ui_text("common.sample_no", sample=sample)
            item = QListWidgetItem(label, self._summary_members)
            item.setData(_SAMPLE_NUMBER_ROLE, sample)
            item.setData(_SAMPLE_NAME_ROLE, sample_name or "")
            item.setToolTip(plain_tooltip(label))
        for field, swatch in zip(_STYLE_LABELS, self._style_swatches, strict=True):
            value = group.get(field)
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
        meta = self.metaObject()
        values.setEnabled(self.isSignalConnected(meta.method(meta.indexOfSignal("values_requested(int,QString)"))))
        menu.addAction(ui_text("groups.edit"), lambda: self.edit_requested.emit(dataset_id, name))
        menu.addSeparator()
        menu.addAction(ui_text("common.delete"), lambda: self._delete_group(name, dataset_id))
        return menu

    def _show_group_menu(self, pos: QPoint):
        item = self._list.itemAt(pos)
        if item is not None and self._dataset_id is not None:
            self._list.setCurrentItem(item)
            menu = self._group_menu(self._dataset_id, item.text())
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


# Figure results

_ID_ROLE = Qt.ItemDataRole.UserRole
_WINDOW_STATE_ROLE = _ID_ROLE + 1
type _RowKey = tuple[int] | tuple[int, FigureKey]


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
    hide_requested = Signal(int, object)
    delete_batch_requested = Signal(int)
    export_requested = Signal(int, str, object)  # batch ID, export scope, figure key
    edit_batch_requested = Signal(int)
    edit_figure_requested = Signal(int, object)

    def __init__(self):
        super().__init__()
        self._editing_enabled = False
        self._rows: dict[_RowKey, QTreeWidgetItem] = {}
        self._window_statuses: dict[tuple[int, FigureKey], tuple[WindowState, bool]] = {}
        self._open_icon = _window_indicator(False)
        self._active_icon = _window_indicator(True)
        self._hidden_icon = _window_indicator(False, hidden=True)
        self._closed_icon = _window_indicator(None)
        self._tree = _CatalogTree()
        self._tree.setObjectName("resultTree")
        self._tree.setAccessibleName(ui_text("result.catalog"))
        self._tree.setHeaderHidden(True)
        self._tree.setUniformRowHeights(True)
        self._tree.setIndentation(16)
        self._tree.setAllColumnsShowFocus(True)
        self._tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._tree.setTextElideMode(Qt.TextElideMode.ElideRight)
        self._tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._tree.customContextMenuRequested.connect(self._context_menu)
        self._tree.itemDoubleClicked.connect(self._request_open)
        self._tree.enter_pressed.connect(self._open_selection)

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

            if current in self._rows:
                self._tree.setCurrentItem(self._rows[current])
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
        items = self._tree.selectedItems()
        if items:
            self._request_open(items[0])

    def _context_menu(self, position: QPoint):
        item = self._tree.itemAt(position)
        key = self._row_key(item)
        if item is None or key is None:
            return
        self._tree.setCurrentItem(item)
        menu = QMenu(self)
        if len(key) == 2:
            batch_id, figure_key = key
            menu.addAction(ui_text("result.reopen"), lambda: self.open_requested.emit(batch_id, figure_key))
            if self._editing_enabled:
                label = "edit.choose_page" if figure_key is None else "edit.figure"
                menu.addAction(ui_text(label), lambda: self.edit_figure_requested.emit(batch_id, figure_key))
            if item.data(0, _WINDOW_STATE_ROLE) == "visible":
                menu.addAction(ui_text("result.hide_window"), lambda: self.hide_requested.emit(batch_id, figure_key))
            menu.addAction(ui_text("result.export_figure"), lambda: self.export_requested.emit(batch_id, "figure", figure_key))
        else:
            batch_id = key[0]
            if self._editing_enabled:
                menu.addAction(ui_text("edit.batch"), lambda: self.edit_batch_requested.emit(batch_id))
            menu.addAction(ui_text("result.export_batch"), lambda: self.export_requested.emit(batch_id, "batch", None))
            menu.addSeparator()
            menu.addAction(ui_text("result.delete_batch"), lambda: self.delete_batch_requested.emit(batch_id))
        menu.exec(self._tree.viewport().mapToGlobal(position))
        menu.deleteLater()
