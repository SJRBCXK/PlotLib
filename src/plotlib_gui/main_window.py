"""组织 PlotLib 桌面程序的菜单、目录、绘图区和状态栏。

快捷栏和菜单共用动作。外部接线通过动作可用状态和操作信号与主窗口交互。
"""

from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, QTimer, Qt, Signal, Slot
from PySide6.QtGui import QAction, QKeySequence, QResizeEvent
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QMainWindow,
    QMdiArea,
    QMdiSubWindow,
    QMenu,
    QTabWidget,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from plotlib_gui.i18n import ui_text
from plotlib_gui.panels.catalog import DataSetList, GroupList, ResultTree
from plotlib_gui.panels.feedback import ErrorDialog, StatusStrip
from plotlib_gui.panels.figure_window import FigureWindow, ZOOM_SHORTCUTS, ZOOM_STEP, cascade_subwindows
from plotlib_gui.panels.file_dialogs import ImportDialog
from plotlib_gui.theme.qt_theme import apply_theme, make_label, make_panel

_WORKSPACE_HORIZONTAL_MARGIN = 16


class MainWindow(QMainWindow):
    """提供菜单、快捷栏、对象目录和绘图子窗口的主工作区。"""
    open_project_requested = Signal(str)
    save_project_requested = Signal(object)
    export_requested = Signal()
    import_requested = Signal()
    collect_requested = Signal()
    open_data_requested = Signal(str, int)
    data_preview_requested = Signal()
    compute_requested = Signal(str)
    compute_operation_requested = Signal(str)
    onset_requested = Signal()
    plot_form_requested = Signal(str)

    def __init__(self):
        super().__init__()
        self.resize(1240, 800)
        self.setMinimumHeight(620)

        self._actions: dict[str, QAction] = {}
        self._compact_workspace = False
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
        self.setStatusBar(self.status_strip)
        self.setWindowTitle("PlotLib")
        apply_theme(self)
        self.catalog_tabs.tabBar().installEventFilter(self)
        self._fit_toolbar()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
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
        self.setMinimumWidth(max(860, self.quick_toolbar.sizeHint().width() + 2 * _WORKSPACE_HORIZONTAL_MARGIN))

    def set_action_enabled(self, name: str, enabled: bool):
        """同时更新菜单及其共用快捷按钮的可用状态。"""
        self._actions[name].setEnabled(enabled)

    def _show_groups(self, dataset_id: int | None = None):
        """从主菜单进入组目录，或先定位到数据集页供选择。"""
        selected = self.dataset_list.current_id()
        if selected is None and dataset_id is None:
            self.catalog_tabs.setCurrentWidget(self._dataset_page)
        elif selected is not None and (dataset_id is None or dataset_id == selected):
            self.catalog_tabs.setCurrentWidget(self.group_list)

    def _show_error_details(self, text: str):
        dialog = ErrorDialog(self)
        dialog.set_text(text)
        dialog.open()

    def _start_group_creation(self, dataset_id: int | None = None):
        """直接为当前或右键指定的数据集打开编组工作台。"""
        selected = self.dataset_list.current_id()
        if selected is None:
            self.catalog_tabs.setCurrentWidget(self._dataset_page)
        elif dataset_id is None or dataset_id == selected:
            self.group_list.start_new_group(selected)

    def build_menu_bar(self):
        """建立应用菜单，并将动作接到界面信号或内部窗口命令。"""
        menu_bar = self.menuBar()
        menu_bar.setNativeMenuBar(False)

        file_menu = menu_bar.addMenu(ui_text("workspace.menu.file"))
        self._add_action(file_menu, "open_project", ui_text("workspace.open_project_action"), self._choose_project)
        self._add_action(
            file_menu, "save_project", ui_text("workspace.save_project"), lambda: self.save_project_requested.emit(None),
        )
        self._add_action(
            file_menu, "save_project_as", ui_text("workspace.save_project_as_action"), self._choose_project_destination,
        )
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
        self._add_action(analysis_menu, "onset", ui_text("onset.action"), self.onset_requested.emit)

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

    def _choose_project(self):
        path, _ = QFileDialog.getOpenFileName(self, ui_text("workspace.open_project"), "", ui_text("filters.project"))
        if path:
            self.open_project_requested.emit(path)

    def _choose_project_destination(self):
        path, _ = QFileDialog.getSaveFileName(self, ui_text("workspace.save_project_as"), "", ui_text("filters.project"))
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

        body = QHBoxLayout()
        body.setSpacing(16)
        workspace_layout.addLayout(body, 1)

        body.addWidget(self.build_settings_panel(), 3)
        body.addWidget(self.build_plot_panel(), 9)

    def resizeEvent(self, event: QResizeEvent):
        """在窗口较矮时缩小目录标题周围的留白。"""
        super().resizeEvent(event)
        compact = event.size().height() < 720
        if compact == self._compact_workspace:
            return
        self._compact_workspace = compact
        catalog_padding = 8 if compact else 16
        self._catalog_heading.setContentsMargins(16, catalog_padding, 16, catalog_padding)

    def build_settings_panel(self):
        """构造包含数据集、组和图形目录的左栏。"""
        settings = make_panel("settingsPanel")
        settings.setMinimumWidth(276)
        settings.setMaximumWidth(360)
        settings_layout = QVBoxLayout(settings)
        settings_layout.setContentsMargins(0, 0, 0, 0)
        settings_layout.setSpacing(0)
        self._catalog_heading = make_label(ui_text("workspace.catalog"), "heading")
        self._catalog_heading.setContentsMargins(16, 16, 16, 16)
        settings_layout.addWidget(self._catalog_heading)

        self.catalog_tabs = tabs = QTabWidget()
        tabs.setObjectName("settingsTabs")
        self._dataset_page = self.build_dataset_page()
        tabs.addTab(self._dataset_page, ui_text("common.dataset"))
        self.group_list.setObjectName("groupPage")
        self.group_list.setProperty("role", "catalogPage")
        tabs.addTab(self.group_list, ui_text("workspace.groups_tab"))

        self.result_tree.setObjectName("resultPage")
        self.result_tree.setProperty("role", "catalogPage")
        tabs.addTab(self.result_tree, ui_text("workspace.figures_tab"))

        settings_layout.addWidget(tabs, 1)
        return settings

    def build_dataset_page(self):
        """为数据集树提供独立的目录页和边距。"""
        page = QWidget()
        page.setObjectName("datasetPage")
        page.setProperty("role", "catalogPage")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(16, 12, 16, 16)
        layout.addWidget(self.dataset_list)
        return page

    def build_plot_panel(self):
        """构造带标题和 MDI 子窗口容器的绘图区。"""
        panel = make_panel("plotPanel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        header = make_panel("plotHeader")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(16, 8, 16, 8)
        header_layout.addWidget(make_label(ui_text("workspace.plot_area"), "heading"))
        layout.addWidget(header)
        layout.addWidget(self.mdi_area, 1)
        return panel
