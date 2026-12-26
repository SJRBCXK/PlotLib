"""组织 PlotLib 桌面程序的菜单、目录、绘图区和状态栏。

快捷栏和菜单共用动作。外部接线通过动作可用状态和操作信号与主窗口交互。
"""

from collections import Counter
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Literal

from PySide6.QtCore import QEvent, QObject, QSize, QTimer, Qt, Signal, Slot
from PySide6.QtGui import QAction, QColor, QIcon, QKeySequence, QPaintEvent, QPainter
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QMainWindow,
    QMdiArea,
    QMdiSubWindow,
    QMenu,
    QMessageBox,
    QSplitter,
    QStyle,
    QStyleOptionToolButton,
    QStylePainter,
    QTabBar,
    QTabWidget,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from plotlib_gui.i18n import ui_text
from plotlib_gui.panels.catalog import DataSetList, GroupList, ResultTree
from plotlib_gui.panels.feedback import ErrorDialog, StatusStrip
from plotlib_gui.panels.figure_window import FigureWindow, ZOOM_SHORTCUTS, ZOOM_STEP, cascade_subwindows
from plotlib_gui.panels.file_dialogs import ImportDialog
from plotlib_gui.theme.qt_theme import apply_theme, make_action_button, make_label, make_panel, plain_tooltip, render_hidpi_icon

_WORKSPACE_HORIZONTAL_MARGIN = 16


class _CatalogTabBar(QTabBar):
    """三个目录页签通栏均分，最窄宽度仍能容纳最长文案。"""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setExpanding(True)
        self.setUsesScrollButtons(False)
        self.setElideMode(Qt.TextElideMode.ElideNone)

    def tabSizeHint(self, index: int) -> QSize:
        """使用三枚页签中最长的自然宽度，确保均分时完整显示计数。"""
        native_hint = super().tabSizeHint
        hint = native_hint(index)
        if self.count():
            hint.setWidth(max(native_hint(i).width() for i in range(self.count())))
        return hint

    def minimumTabSizeHint(self, index: int) -> QSize:
        """最小宽度仍容纳完整页签文字。"""
        return self.tabSizeHint(index)

    def minimumSizeHint(self) -> QSize:
        """计算全部页签所需的总宽度与共用高度。"""
        hints = [self.tabSizeHint(i) for i in range(self.count())]
        return QSize(sum(hint.width() for hint in hints), max((hint.height() for hint in hints), default=0))

    def sizeHint(self) -> QSize:
        """在满足文案最小宽度的基础上填满目录栏。"""
        hint = self.minimumSizeHint()
        parent = self.parentWidget()
        if parent is not None:
            hint.setWidth(max(hint.width(), parent.contentsRect().width()))
        return hint


class _CatalogPinButton(QToolButton):
    """仅显示键盘焦点，按住图钉时使用反白图标。"""

    def paintEvent(self, event: QPaintEvent):
        option = QStyleOptionToolButton()
        self.initStyleOption(option)
        # Qt 在切换目录时可能自动移交焦点；鼠标操作后不显示焦点描边。
        if not option.state & QStyle.StateFlag.State_KeyboardFocusChange:
            option.state &= ~QStyle.StateFlag.State_HasFocus
        if self.isDown():
            option.state |= QStyle.StateFlag.State_MouseOver
        painter = QStylePainter(self)
        with painter:
            painter.drawComplexControl(QStyle.ComplexControl.CC_ToolButton, option)


class MainWindow(QMainWindow):
    """提供菜单、快捷栏、对象目录和绘图子窗口的主工作区。"""
    new_project_requested = Signal()
    open_project_requested = Signal(str)
    save_project_requested = Signal(object)
    export_requested = Signal()
    import_requested = Signal()
    collect_requested = Signal()
    open_data_requested = Signal(str, int)
    data_preview_requested = Signal()
    edit_dataset_requested = Signal()
    compute_requested = Signal(str)
    compute_operation_requested = Signal(str)
    combine_requested = Signal(str)  # among 为样品间，group 为分组计算，advanced 为高级公式。
    onset_requested = Signal()
    peaks_requested = Signal()
    plot_form_requested = Signal(str)

    def __init__(self):
        super().__init__()
        self.resize(1240, 800)
        self.setMinimumHeight(620)

        self._actions: dict[str, QAction] = {}
        self._catalog_width = 320
        self.mdi_area = QMdiArea()
        self.mdi_area.setObjectName("plotMdiArea")
        self.mdi_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.mdi_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.status_strip = StatusStrip()
        self.status_strip.error_details_requested.connect(self._show_error_details)
        self.dataset_list = DataSetList()
        self.group_list = GroupList()
        self.result_tree = ResultTree()
        self.import_dialog = ImportDialog(self)
        self.import_requested.connect(self.import_dialog.open)
        self.import_dialog.open_requested.connect(self.open_data_requested.emit)
        self.build_menu_bar()
        self.mdi_area.subWindowActivated.connect(self._active_window_changed)
        self.build_workspace()
        self.dataset_list.manage_groups_requested.connect(self._show_groups)
        self.dataset_list.create_group_requested.connect(self._start_group_creation)
        self.dataset_list.count_changed.connect(lambda count: self._set_catalog_count(0, count))
        self.group_list.count_changed.connect(lambda count: self._set_catalog_count(1, count))
        self.result_tree.count_changed.connect(lambda count: self._set_catalog_count(2, count))
        self.setStatusBar(self.status_strip)
        self.set_project(None, False)
        apply_theme(self)
        self.catalog_tabs.tabBar().installEventFilter(self)
        self._fit_toolbar()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """字体、样式或屏幕倍率变化后重新计算目录与快捷栏尺寸。"""
        if watched is self.catalog_tabs.tabBar() and event.type() in (
            QEvent.Type.FontChange, QEvent.Type.StyleChange, QEvent.Type.DevicePixelRatioChange,
        ):
            QTimer.singleShot(0, self, self._fit_toolbar)
        return super().eventFilter(watched, event)

    def _fit_toolbar(self):
        """快捷栏跟随页签高度，主窗口按文案和字号保留单行宽度。"""
        tab_bar = self.catalog_tabs.tabBar()
        tab_bar.ensurePolished()
        self.quick_toolbar.ensurePolished()
        self.quick_toolbar.setFixedHeight(max(tab_bar.sizeHint().height(), self.quick_toolbar.minimumSizeHint().height()))
        self._settings_panel.setMinimumWidth(max(276, tab_bar.minimumSizeHint().width() + 4))
        self._catalog_dock.ensurePolished()
        self._catalog_dock.setFixedWidth(self._catalog_dock.sizeHint().width())
        body_width = self._plot_panel.minimumWidth()
        if not self._settings_panel.isHidden():
            body_width += self._settings_panel.minimumWidth() + self._body_splitter.handleWidth()
        else:
            body_width += self._catalog_dock.width() + self._body_layout.spacing()
        self.setMinimumWidth(max(860, self.quick_toolbar.sizeHint().width() + 2 * _WORKSPACE_HORIZONTAL_MARGIN,
                                 body_width + 2 * _WORKSPACE_HORIZONTAL_MARGIN))

    def _set_catalog_count(self, index: int, count: int):
        """更新目录页签数量，零项仅显示页签名称。"""
        name = self._catalog_tab_names[index]
        text = ui_text("workspace.catalog_tab_count", name=name, count=count) if count else name
        if self.catalog_tabs.tabText(index) != text:
            self.catalog_tabs.setTabText(index, text)
            self._fit_toolbar()

    def set_action_enabled(self, name: str, enabled: bool):
        """同时更新菜单及其共用快捷按钮的可用状态。"""
        self._actions[name].setEnabled(enabled)

    def set_catalog_visible(self, visible: bool):
        """控制完整目录的展开状态，同步图钉和视图菜单。

        展开时恢复最近的分隔宽度，并根据当前窗口与两区的最小宽度夹紧。
        收起时显示独立停靠列，保留目录选区、树状态及原 MDI 图窗实例。
        """
        if visible == (not self._settings_panel.isHidden()):
            return
        splitter = self._body_splitter
        if not visible:
            width = splitter.sizes()[0]
            if width > 0:
                self._catalog_width = width
        self._settings_panel.setVisible(visible)
        self._catalog_dock.setVisible(not visible)
        self._actions["show_catalog"].setChecked(visible)
        self._fit_toolbar()
        self._body_layout.activate()
        if visible:
            available = splitter.contentsRect().width() - splitter.handleWidth()
            left_minimum = max(self._settings_panel.minimumWidth(), self._settings_panel.minimumSizeHint().width())
            right_minimum = max(self._plot_panel.minimumWidth(), self._plot_panel.minimumSizeHint().width())
            width = max(left_minimum, min(self._catalog_width, available - right_minimum))
            splitter.setSizes([width, max(right_minimum, available - width)])

    def _show_groups(self, dataset_id: int | None = None):
        """从主菜单进入组目录，或先定位到数据集页供选择。"""
        self.set_catalog_visible(True)
        selected = self.dataset_list.current_id()
        if selected is None:
            self.catalog_tabs.setCurrentWidget(self._dataset_page)
        elif selected is not None and (dataset_id is None or dataset_id == selected):
            self.catalog_tabs.setCurrentWidget(self.group_list)

    def _show_error_details(self, text: str):
        dialog = ErrorDialog(self)
        dialog.set_text(text)
        dialog.open()

    def _start_group_creation(self, dataset_id: int | None = None):
        """直接为当前或右键指定的数据集打开编组工作台。"""
        was_hidden = self._settings_panel.isHidden()
        if was_hidden:
            self.set_catalog_visible(True)
        selected = self.dataset_list.current_id()
        if selected is None:
            self.catalog_tabs.setCurrentWidget(self._dataset_page)
        elif dataset_id is None or dataset_id == selected:
            if was_hidden:
                self.catalog_tabs.setCurrentWidget(self.group_list)
            self.group_list.start_new_group(selected)

    def build_menu_bar(self):
        """建立应用菜单，并将动作接到界面信号或内部窗口命令。"""
        menu_bar = self.menuBar()
        menu_bar.setNativeMenuBar(False)

        file_menu = menu_bar.addMenu(ui_text("workspace.menu.file"))
        self._add_action(file_menu, "new_project", ui_text("workspace.new_project"), self.new_project_requested.emit)
        opened = self._add_action(file_menu, "open_project", ui_text("workspace.open_project_action"), self._choose_project)
        self._recent_projects = file_menu.addMenu(ui_text("workspace.recent_projects"))
        self._recent_projects.setToolTipsVisible(True)
        self._recent_projects.setEnabled(False)
        opened.enabledChanged.connect(self._sync_recent_projects)
        file_menu.addSeparator()
        self._add_action(
            file_menu, "save_project", ui_text("workspace.save_project"), lambda: self.save_project_requested.emit(None),
        )
        self._add_action(
            file_menu, "save_project_as", ui_text("workspace.save_project_as_action"), self._choose_project_destination,
        )
        for name, key in (("new_project", "Ctrl+N"), ("open_project", "Ctrl+O"),
                          ("save_project", "Ctrl+S"), ("save_project_as", "Ctrl+Shift+S")):
            action = self._actions[name]
            action.setShortcut(QKeySequence(key))
            action.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
            self.addAction(action)
        file_menu.addSeparator()
        self._add_action(file_menu, "export", ui_text("workspace.export_figure"), self.export_requested.emit)
        file_menu.addSeparator()
        self._add_action(file_menu, "exit", ui_text("workspace.exit"), self.close, enabled=True)

        data_menu = menu_bar.addMenu(ui_text("workspace.menu.data"))
        self._add_action(
            data_menu, "import_data", ui_text("workspace.import_data_action"), self.import_requested.emit, enabled=True,
        )
        self._add_action(
            data_menu, "collect", ui_text("collect.action"), self.collect_requested.emit, enabled=True,
        )
        self._add_action(data_menu, "data_preview", ui_text("common.data_preview"), self.data_preview_requested.emit)
        self._add_action(data_menu, "edit_dataset", ui_text("editdataset.action"), self.edit_dataset_requested.emit)

        group_menu = menu_bar.addMenu(ui_text("workspace.menu.groups"))
        self._add_action(group_menu, "manage_groups", ui_text("catalog.manage_groups"), self._show_groups, enabled=True)
        self._add_action(group_menu, "new_group", ui_text("workspace.new_group_action"),
                         self._start_group_creation, enabled=True)

        analysis_menu = menu_bar.addMenu(ui_text("workspace.menu.analysis"))
        self._add_action(analysis_menu, "compute_data", ui_text("workspace.compute_data_action"),
                         lambda: self.compute_requested.emit("operation"))
        formula = self._add_action(analysis_menu, "compute_formula", ui_text("workspace.compute_formula_action"),
                                   lambda: self.compute_requested.emit("formula"))
        formula.setIconText(ui_text("workspace.compute_formula_shortcut"))
        for mode in ("among", "group", "advanced"):
            self._add_action(analysis_menu, f"compute_{mode}", ui_text(f"workspace.compute_{mode}_action"),
                             lambda selected=mode: self.combine_requested.emit(selected))
        self._add_action(analysis_menu, "onset", ui_text("onset.action"), self.onset_requested.emit)
        self._add_action(analysis_menu, "peaks", ui_text("peaks.action"), self.peaks_requested.emit)

        plot_menu = menu_bar.addMenu(ui_text("workspace.menu.plot"))
        self._add_action(
            plot_menu, "plot_line", ui_text("workspace.plot_line_action"), lambda: self.plot_form_requested.emit("line"),
        )
        self._add_action(
            plot_menu, "plot_scatter", ui_text("workspace.plot_scatter_action"),
            lambda: self.plot_form_requested.emit("scatter"),
        )
        self._add_action(
            plot_menu, "plot_bar", ui_text("workspace.plot_bar_action"), lambda: self.plot_form_requested.emit("bar"),
        )

        view_menu = menu_bar.addMenu(ui_text("workspace.menu.view"))
        show_catalog = self._add_action(view_menu, "show_catalog", ui_text("workspace.show_catalog"),
                                        lambda: self.set_catalog_visible(self._actions["show_catalog"].isChecked()), enabled=True)
        show_catalog.setCheckable(True)
        show_catalog.setChecked(True)
        show_catalog.setShortcut(QKeySequence("Ctrl+B"))
        show_catalog.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        self.addAction(show_catalog)
        view_menu.addSeparator()
        self._add_action(view_menu, "cascade_windows", ui_text("workspace.cascade_windows"),
                         lambda: cascade_subwindows(self.mdi_area))
        self._add_action(view_menu, "tile_windows", ui_text("workspace.tile_windows"), self.mdi_area.tileSubWindows)
        view_menu.addSeparator()
        for (name, keys, _), factor in zip(ZOOM_SHORTCUTS, (ZOOM_STEP, 1 / ZOOM_STEP, None), strict=True):
            self._add_action(view_menu, name, ui_text(f"workspace.{name}"),
                             lambda value=factor: self._zoom_active_figure(value))
            action = self._actions[name]
            action.setShortcuts([QKeySequence(key) for key in keys])
            action.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
            self.addAction(action)
        view_menu.addSeparator()
        self._add_action(
            view_menu, "close_all_windows", ui_text("workspace.close_all_windows"), self.mdi_area.closeAllSubWindows,
        )
        view_menu.aboutToShow.connect(self._refresh_window_actions)

    def _add_action(
        self, container: QMenu | QToolBar, name: str, text: str, handler: Callable[[], object], *, enabled: bool = False,
    ) -> QAction:
        action = container.addAction(text)
        action.triggered.connect(lambda: handler())
        action.setEnabled(enabled)
        self._actions[name] = action
        return action

    def _refresh_window_actions(self):
        windows = self.mdi_area.subWindowList()
        has_visible = any(window.isVisible() for window in windows)
        for name in ("cascade_windows", "tile_windows"):
            self.set_action_enabled(name, has_visible)
        self.set_action_enabled("close_all_windows", bool(windows))
        self._refresh_zoom_actions()

    def _active_window_changed(self, window: QMdiSubWindow | None):
        if isinstance(window, FigureWindow):
            window.windowStateChanged.connect(self._refresh_zoom_actions, Qt.ConnectionType.UniqueConnection)
        self._refresh_zoom_actions()

    def _active_figure(self) -> FigureWindow | None:
        window = self.mdi_area.activeSubWindow()
        return window if isinstance(window, FigureWindow) and window.isVisible() and not window.isMinimized() else None

    @Slot()
    def _refresh_zoom_actions(self):
        enabled = self._active_figure() is not None
        for name, _, _ in ZOOM_SHORTCUTS:
            self.set_action_enabled(name, enabled)

    def _zoom_active_figure(self, factor: float | None):
        if (window := self._active_figure()) is not None:
            if factor is None:
                window.reset_size()
            else:
                window.zoom_by(factor)

    def set_project(self, name: str | None, modified: bool, *, partial: bool = False,
                    default_path: str | Path | None = None):
        """同步标题和另存建议路径。由接线层决定部分恢复时的副本名。"""
        self._project_destination = str(default_path or name or (ui_text("workspace.untitled_project") + ".plb"))
        title = name or ui_text("workspace.untitled_project")
        if modified:
            title += " *"
        if partial:
            title += " · " + ui_text("workspace.project_partial")
        self.setWindowTitle(f"{title} — PlotLib")

    def _sync_recent_projects(self):
        """最近工程与打开工程共用忙碌状态，空菜单始终禁用。"""
        self._recent_projects.setEnabled(self._actions["open_project"].isEnabled() and not self._recent_projects.isEmpty())

    def set_recent_projects(self, paths: Sequence[str | Path]):
        """按传入顺序重建菜单。重名时显示父目录，打开时始终使用原路径。"""
        menu = self._recent_projects
        menu.clear()
        names = Counter(Path(path).name.casefold() for path in paths)
        for path in paths:
            file = Path(path)
            label = file.name
            if names[label.casefold()] > 1:
                label += f" — {file.parent}"
            action = menu.addAction(label.replace("&", "&&"))
            action.setToolTip(plain_tooltip(str(path)))
            action.triggered.connect(lambda checked=False, target=str(path): self.open_project_requested.emit(target))
        self._sync_recent_projects()

    def confirm_project_close(self, name: str | None) -> Literal["save", "discard", "cancel"]:
        """询问未保存的工程。关闭弹窗或按 Esc 取消切换，保存由调用方执行。"""
        box = QMessageBox(self)
        box.setObjectName("projectClose")
        box.setWindowTitle(ui_text("workspace.project_close_title"))
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(ui_text("workspace.project_close", name=name or ui_text("workspace.untitled_project")))
        save = make_action_button(ui_text("workspace.project_save"), primary=True)
        discard = make_action_button(ui_text("workspace.project_discard"))
        discard.setProperty("variant", "danger")
        cancel = make_action_button(ui_text("common.cancel"))
        box.addButton(save, QMessageBox.ButtonRole.AcceptRole)
        box.addButton(discard, QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(cancel, QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(save)
        box.setEscapeButton(cancel)
        box.exec()
        clicked = box.clickedButton()
        box.deleteLater()
        if clicked is save:
            return "save"
        return "discard" if clicked is discard else "cancel"

    def _choose_project(self):
        path, _ = QFileDialog.getOpenFileName(self, ui_text("workspace.open_project"), "", ui_text("filters.project"))
        if path:
            self.open_project_requested.emit(path)

    def _choose_project_destination(self):
        path, _ = QFileDialog.getSaveFileName(self, ui_text("workspace.save_project_as"),
                                              self._project_destination, ui_text("filters.project"))
        if path:
            self.save_project_requested.emit(path)

    def build_workspace(self):
        """在目录与绘图区上方放置共用的快捷栏。"""
        workspace = QWidget()
        workspace.setObjectName("workspace")
        self.setCentralWidget(workspace)

        workspace_layout = QVBoxLayout(workspace)
        workspace_layout.setContentsMargins(_WORKSPACE_HORIZONTAL_MARGIN, 8, _WORKSPACE_HORIZONTAL_MARGIN, 12)
        workspace_layout.setSpacing(8)

        self.quick_toolbar = QToolBar()
        self.quick_toolbar.setObjectName("workspaceToolbar")
        self.quick_toolbar.setAccessibleName(ui_text("workspace.quick_actions"))
        self.quick_toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.quick_toolbar.setMovable(False)
        self.quick_toolbar.addActions([self._actions[name] for name in ("import_data", "data_preview", "new_group")])
        self.quick_toolbar.addSeparator()
        for name in ("normalize", "smooth"):
            self._add_action(self.quick_toolbar, f"compute_{name}", ui_text(f"workspace.compute_{name}_action"),
                             lambda operation=name: self.compute_operation_requested.emit(operation))
        self.quick_toolbar.addAction(self._actions["compute_formula"])
        self.quick_toolbar.addSeparator()
        self.quick_toolbar.addActions([self._actions[name] for name in ("plot_line", "plot_scatter", "plot_bar")])
        workspace_layout.addWidget(self.quick_toolbar)

        body = QWidget()
        self._body_layout = body_layout = QHBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(12)
        self._catalog_dock = self._build_catalog_dock()
        self._catalog_dock.hide()
        body_layout.addWidget(self._catalog_dock)
        self._body_splitter = splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setObjectName("workspaceSplitter")
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(24)
        body_layout.addWidget(splitter, 1)
        workspace_layout.addWidget(body, 1)
        self._settings_panel = self.build_settings_panel()
        self._plot_panel = self.build_plot_panel()
        splitter.addWidget(self._settings_panel)
        splitter.addWidget(self._plot_panel)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([320, max(320, self.width() - 320 - splitter.handleWidth() - 2 * _WORKSPACE_HORIZONTAL_MARGIN)])

    @staticmethod
    def _workspace_header(name: str, title: str):
        """共用目录区与绘图区的紧凑顶栏尺寸及标题。"""
        header = make_panel(name)
        header.setFixedHeight(36)
        layout = QHBoxLayout(header)
        layout.setContentsMargins(12, 0, 12, 0)
        layout.setSpacing(8)
        heading = make_label(title, "workspaceHeading")
        layout.addWidget(heading)
        layout.addStretch(1)
        return header, layout

    def build_settings_panel(self):
        """构造包含数据集、组和图形目录的左栏。"""
        settings = make_panel("settingsPanel")
        settings.setMinimumWidth(276)
        settings_layout = QVBoxLayout(settings)
        settings_layout.setContentsMargins(0, 0, 0, 0)
        settings_layout.setSpacing(0)
        self._catalog_header, self._catalog_header_layout = self._workspace_header("catalogHeader", ui_text("workspace.catalog"))
        self._catalog_header_layout.setContentsMargins(12, 0, 0, 0)
        self._collapse_catalog = self._catalog_button("workspace.collapse_catalog_hint", False)
        self._catalog_header_layout.addWidget(self._collapse_catalog)
        settings_layout.addWidget(self._catalog_header)

        self.catalog_tabs = tabs = QTabWidget()
        tabs.setObjectName("settingsTabs")
        tabs.setTabBar(_CatalogTabBar(tabs))
        self._catalog_tab_names = (ui_text("common.dataset"), ui_text("workspace.groups_tab"), ui_text("workspace.figures_tab"))
        self._dataset_page = self.build_dataset_page()
        tabs.addTab(self._dataset_page, self._catalog_tab_names[0])
        self.group_list.setObjectName("groupPage")
        self.group_list.setProperty("role", "catalogPage")
        tabs.addTab(self.group_list, self._catalog_tab_names[1])

        self.result_tree.setObjectName("resultPage")
        self.result_tree.setProperty("role", "catalogPage")
        tabs.addTab(self.result_tree, self._catalog_tab_names[2])

        settings_layout.addWidget(tabs, 1)
        return settings

    def _build_catalog_dock(self) -> QWidget:
        """收起目录时保留定宽停靠列，只有顶部标题盒带轮廓。"""
        dock = make_panel("catalogDock")
        layout = QVBoxLayout(dock)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        box = make_panel("catalogDockBox")
        box_layout = QVBoxLayout(box)
        box_layout.setContentsMargins(0, 0, 0, 0)
        header, header_layout = self._workspace_header("catalogDockHeader", ui_text("workspace.catalog"))
        header_layout.setContentsMargins(12, 0, 0, 0)
        header_layout.setSpacing(16)
        self._expand_catalog = self._catalog_button("workspace.expand_catalog_hint", True)
        header_layout.addWidget(self._expand_catalog)
        box_layout.addWidget(header)
        layout.addWidget(box)
        layout.addStretch(1)
        return dock

    def build_dataset_page(self):
        """为数据集树提供独立的目录页和边距。"""
        page = QWidget()
        page.setObjectName("datasetPage")
        page.setProperty("role", "catalogPage")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.dataset_list)
        return page

    def build_plot_panel(self):
        """构造带标题和 MDI 子窗口容器的绘图区。"""
        panel = make_panel("plotPanel")
        panel.setMinimumWidth(320)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self._plot_header, self._plot_header_layout = self._workspace_header("plotHeader", ui_text("workspace.plot_area"))
        layout.addWidget(self._plot_header)
        layout.addWidget(self.mdi_area, 1)
        return panel

    def _catalog_button(self, hint_key: str, visible: bool) -> QToolButton:
        """绘制竖直固定与水平未固定的直角图钉。"""
        def draw(painter: QPainter, mode: QIcon.Mode):
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            color = QColor("#ffffff" if mode == QIcon.Mode.Active else "#475569")
            rectangles = (
                ((1, 7, 5, 1), (6, 2, 2, 11), (8, 5, 4, 1), (8, 9, 4, 1), (12, 4, 2, 7))
                if visible else
                ((4, 1, 7, 2), (5, 3, 1, 4), (9, 3, 1, 4), (2, 7, 11, 2), (7, 9, 1, 5))
            )
            for x, y, width, height in rectangles:
                painter.fillRect(x, y, width, height, color)

        button = _CatalogPinButton()
        button.setProperty("role", "catalogToggle")
        button.setAutoRaise(True)
        button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        button.setFixedSize(24 if visible else 36, 36)
        button.setIcon(render_hidpi_icon(15, 15, draw, modes=(QIcon.Mode.Normal, QIcon.Mode.Active)))
        button.setIconSize(QSize(15, 15))
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        hint = ui_text(hint_key)
        button.setToolTip(hint)
        button.setAccessibleName(hint)
        button.clicked.connect(lambda: self.set_catalog_visible(visible))
        return button
