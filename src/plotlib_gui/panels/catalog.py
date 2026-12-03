"""提供工作台的「数据集」「组」「图形」目录。

条目按数据集编号或绘图键跟踪身份。批次结构变化时重建目录，图窗状态可以按现有行局部刷新。
"""

from collections.abc import Mapping, Sequence

from PySide6.QtCore import (
    QModelIndex,
    QPersistentModelIndex,
    QPoint,
    QPointF,
    QRect,
    QSignalBlocker,
    QSize,
    Qt,
    Signal,
)
from PySide6.QtGui import QColor, QFont, QIcon, QKeyEvent, QPainter, QPalette, QPen, QPolygonF
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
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

from plotlib_gui.i18n import ui_text
from plotlib_gui.panels.form_fields import style_icon
from plotlib_gui.theme.qt_theme import make_label, plain_tooltip, render_hidpi_icon
from plotlib_gui.view_types import DatasetItem, FigureKey, GroupItem, ResultItem, WindowState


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

        dialog = QMessageBox(self)
        dialog.setWindowTitle(ui_text("catalog.delete_dataset_title"))
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText(ui_text("catalog.delete_dataset_prompt", dataset=label))
        dialog.addButton(ui_text("common.delete"), QMessageBox.ButtonRole.DestructiveRole)
        cancel = dialog.addButton(ui_text("common.cancel"), QMessageBox.ButtonRole.RejectRole)
        dialog.setDefaultButton(cancel)
        dialog.setEscapeButton(cancel)
        return dialog

    def _confirm_delete(self, dataset_id: int):
        if dataset_id not in self._items:
            return
        dialog = self._delete_confirmation(dataset_id)
        dialog.exec()
        button = dialog.clickedButton()
        confirmed = button is not None and dialog.buttonRole(button) == QMessageBox.ButtonRole.DestructiveRole
        dialog.deleteLater()
        if confirmed:
            self.delete_requested.emit(dataset_id)


# Groups

_MEMBERS_ROLE = Qt.ItemDataRole.UserRole
_ICONS_ROLE = Qt.ItemDataRole.UserRole + 1
_STYLE_LABELS = {
    "color": "common.color", "linestyle": "common.line_style", "marker": "common.marker", "hatch": "common.hatch",
}


class _GroupRow(QStyledItemDelegate):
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
            rect = option.rect.adjusted(8, 6, -8, -6)
            selected = bool(option.state & QStyle.StateFlag.State_Selected)
            text_color = QPalette.ColorRole.HighlightedText if selected else QPalette.ColorRole.Text
            painter.setPen(option.palette.color(text_color))
            font = QFont(item.font)
            font.setWeight(QFont.Weight.DemiBold)
            painter.setFont(font)
            icons: list[QIcon] = index.data(_ICONS_ROLE)
            name_width = rect.width() - 24 * len(icons)
            align = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            name = painter.fontMetrics().elidedText(index.data(), Qt.TextElideMode.ElideRight, name_width)
            painter.drawText(QRect(rect.x(), rect.y(), name_width, 20), align, name)
            icon_mode = QIcon.Mode.Selected if selected else QIcon.Mode.Normal
            for offset, icon in enumerate(reversed(icons)):
                icon.paint(painter, rect.right() - 19 - 24 * offset, rect.y(), 20, 20, mode=icon_mode)

            font.setWeight(QFont.Weight.Normal)
            font.setPixelSize(13)
            painter.setFont(font)
            if not selected:
                painter.setPen(option.palette.color(QPalette.ColorRole.PlaceholderText))
            members = painter.fontMetrics().elidedText(index.data(_MEMBERS_ROLE), Qt.TextElideMode.ElideRight, rect.width())
            painter.drawText(QRect(rect.x(), rect.y() + 23, rect.width(), 18), align, members)
        finally:
            painter.restore()


class GroupList(QWidget):
    """按当前数据集显示分组及其样式小样。"""
    edit_requested = Signal(int, str)
    delete_requested = Signal(int, str)

    def __init__(self):
        super().__init__()
        self._dataset_id: int | None = None

        self._edit = QPushButton(ui_text("groups.edit"))
        self._delete = QPushButton(ui_text("common.delete"))
        self._edit.setProperty("variant", "neutral")
        self._delete.setProperty("variant", "neutral")
        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        for button in (self._edit, self._delete):
            button.setProperty("density", "compact")
            toolbar.addWidget(button)
        toolbar.addStretch()

        self._list = QListWidget()
        self._list.setObjectName("groupList")
        self._list.setAccessibleName(ui_text("groups.list"))
        self._list.setUniformItemSizes(True)
        self._list.setItemDelegate(_GroupRow(self._list))
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._empty = make_label("", "empty")
        self._empty.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self._content = QStackedWidget()
        self._content.addWidget(self._empty)
        self._content.addWidget(self._list)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 16)
        layout.setSpacing(8)
        layout.addLayout(toolbar)
        layout.addWidget(self._content, 1)

        self._edit.clicked.connect(self._edit_group)
        self._delete.clicked.connect(self._delete_group)
        self._list.itemSelectionChanged.connect(self._update_buttons)
        self.set_groups(None, [])

    def set_groups(self, dataset_id: int | None, groups: Sequence[GroupItem]):
        """以指定数据集为上下文更新分组列表。"""
        current = self._selected_name() if dataset_id == self._dataset_id else None
        self._dataset_id = dataset_id
        with QSignalBlocker(self._list):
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
        self._update_buttons()

    def _selected_name(self) -> str | None:
        items = self._list.selectedItems()
        return items[0].text() if items else None

    def _update_buttons(self):
        selected = self._selected_name() is not None
        self._edit.setEnabled(selected)
        self._delete.setEnabled(selected)

    def _edit_group(self):
        name = self._selected_name()
        if self._dataset_id is not None and name is not None:
            self.edit_requested.emit(self._dataset_id, name)

    def _delete_group(self):
        name = self._selected_name()
        if self._dataset_id is not None and name is not None:
            self.delete_requested.emit(self._dataset_id, name)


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

    def __init__(self):
        super().__init__()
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
            if item.data(0, _WINDOW_STATE_ROLE) == "visible":
                menu.addAction(ui_text("result.hide_window"), lambda: self.hide_requested.emit(batch_id, figure_key))
            menu.addAction(ui_text("result.export_figure"), lambda: self.export_requested.emit(batch_id, "figure", figure_key))
        else:
            batch_id = key[0]
            menu.addAction(ui_text("result.export_batch"), lambda: self.export_requested.emit(batch_id, "batch", None))
            menu.addSeparator()
            menu.addAction(ui_text("result.delete_batch"), lambda: self.delete_batch_requested.emit(batch_id))
        menu.exec(self._tree.viewport().mapToGlobal(position))
        menu.deleteLater()
