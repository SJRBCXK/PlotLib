"""PlotLib 桌面程序的主窗口。启动入口见 ``plotlib_gui.__main__``。"""

from collections.abc import Callable

from PySide6.QtCore import Signal
from PySide6.QtGui import QAction, QResizeEvent
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QMainWindow,
    QMdiArea,
    QMenu,
    QSpacerItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from plotlib_gui.i18n import ui_text
from plotlib_gui.panels.catalog import DataSetList, GroupList, ResultTree
from plotlib_gui.panels.feedback import ErrorDialog, StatusStrip
from plotlib_gui.panels.file_dialogs import ImportDialog
from plotlib_gui.theme.qt_theme import apply_theme, make_label, make_panel


class MainWindow(QMainWindow):
    open_project_requested = Signal(str)
    save_project_requested = Signal(object)
    export_requested = Signal()
    import_requested = Signal()
    open_data_requested = Signal(str, int)
    data_preview_requested = Signal()
    new_group_requested = Signal()
    save_group_config_requested = Signal()
    load_group_config_requested = Signal()
    plot_form_requested = Signal(str)

    def __init__(self):
        super().__init__()
        self.resize(1240, 800)
        self.setMinimumSize(860, 620)

        self._actions: dict[str, QAction] = {}
        self._compact_workspace = False
        self.title_label = make_label("", "display")
        self.mdi_area = QMdiArea()
        self.mdi_area.setObjectName("plotMdiArea")
        self.status_strip = StatusStrip()
        self.status_strip.error_details_requested.connect(self._show_error_details)
        self.dataset_list = DataSetList()
        self.group_list = GroupList()
        self.result_tree = ResultTree()
        self.import_dialog = ImportDialog(self)
        self.import_requested.connect(self.import_dialog.open)
        self.import_dialog.open_requested.connect(self.open_data_requested.emit)
        self.build_workspace()
        self.build_menu_bar()
        self.setStatusBar(self.status_strip)
        self.set_title("PlotLib")
        apply_theme(self)

    def set_title(self, title: str):
        self.setWindowTitle(title)
        self.title_label.setText(title)

    def set_action_enabled(self, name: str, enabled: bool):
        self._actions[name].setEnabled(enabled)

    def _show_error_details(self, text: str):
        dialog = ErrorDialog(self)
        dialog.set_text(text)
        dialog.open()

    def build_menu_bar(self):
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
        self._add_action(data_menu, "data_preview", ui_text("common.data_preview"), self.data_preview_requested.emit)

        group_menu = menu_bar.addMenu(ui_text("workspace.menu.groups"))
        self._add_action(group_menu, "new_group", ui_text("workspace.new_group_action"), self.new_group_requested.emit)
        group_menu.addSeparator()
        self._add_action(
            group_menu, "save_group_config", ui_text("workspace.save_group_config"), self.save_group_config_requested.emit,
        )
        self._add_action(
            group_menu, "load_group_config", ui_text("workspace.load_group_config"), self.load_group_config_requested.emit,
        )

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
        self._add_action(view_menu, "cascade_windows", ui_text("workspace.cascade_windows"), self.mdi_area.cascadeSubWindows)
        self._add_action(view_menu, "tile_windows", ui_text("workspace.tile_windows"), self.mdi_area.tileSubWindows)
        view_menu.addSeparator()
        self._add_action(
            view_menu, "close_all_windows", ui_text("workspace.close_all_windows"), self.mdi_area.closeAllSubWindows,
        )
        view_menu.aboutToShow.connect(self._refresh_window_actions)

    def _add_action(
        self, menu: QMenu, name: str, text: str, handler: Callable[[], object], *, enabled: bool = False,
    ):
        action = menu.addAction(text)
        action.triggered.connect(lambda: handler())
        action.setEnabled(enabled)
        self._actions[name] = action

    def _refresh_window_actions(self):
        windows = self.mdi_area.subWindowList()
        has_visible = any(window.isVisible() for window in windows)
        for name in ("cascade_windows", "tile_windows"):
            self.set_action_enabled(name, has_visible)
        self.set_action_enabled("close_all_windows", bool(windows))

    def _choose_project(self):
        path, _ = QFileDialog.getOpenFileName(self, ui_text("workspace.open_project"), "", ui_text("filters.project"))
        if path:
            self.open_project_requested.emit(path)

    def _choose_project_destination(self):
        path, _ = QFileDialog.getSaveFileName(self, ui_text("workspace.save_project_as"), "", ui_text("filters.project"))
        if path:
            self.save_project_requested.emit(path)

    def build_workspace(self):
        workspace = QWidget()
        workspace.setObjectName("workspace")
        self.setCentralWidget(workspace)

        stage = QWidget()
        stage.setMaximumWidth(1280)
        centered = QHBoxLayout(workspace)
        centered.setContentsMargins(0, 0, 0, 0)
        centered.setSpacing(0)
        centered.addStretch()
        centered.addWidget(stage, 1)
        centered.addStretch()

        self._stage_layout = QVBoxLayout(stage)
        self._stage_layout.setContentsMargins(24, 32, 24, 32)
        self._stage_layout.setSpacing(0)
        self._stage_layout.addWidget(self.title_label)
        self._title_gap = QSpacerItem(0, 24)
        self._stage_layout.addItem(self._title_gap)
        divider = make_panel("sectionRule")
        divider.setFixedHeight(2)
        self._stage_layout.addWidget(divider)
        self._workspace_gap = QSpacerItem(0, 32)
        self._stage_layout.addItem(self._workspace_gap)

        body = QHBoxLayout()
        body.setSpacing(24)
        self._stage_layout.addLayout(body, 1)

        body.addWidget(self.build_settings_panel(), 3)
        body.addWidget(self.build_plot_panel(), 9)

    def resizeEvent(self, event: QResizeEvent):
        super().resizeEvent(event)
        compact = event.size().height() < 720
        if compact == self._compact_workspace:
            return
        self._compact_workspace = compact
        margin = 12 if compact else 32
        self._stage_layout.setContentsMargins(24, margin, 24, margin)
        self._title_gap.changeSize(0, 8 if compact else 24)
        self._workspace_gap.changeSize(0, 12 if compact else 32)
        catalog_padding = 8 if compact else 16
        self._catalog_heading.setContentsMargins(16, catalog_padding, 16, catalog_padding)
        self._stage_layout.invalidate()

    def build_settings_panel(self):
        settings = make_panel("settingsPanel")
        settings.setMinimumWidth(276)
        settings_layout = QVBoxLayout(settings)
        settings_layout.setContentsMargins(0, 0, 0, 0)
        settings_layout.setSpacing(0)
        self._catalog_heading = make_label(ui_text("workspace.catalog"), "heading")
        self._catalog_heading.setContentsMargins(16, 16, 16, 16)
        settings_layout.addWidget(self._catalog_heading)

        self.catalog_tabs = tabs = QTabWidget()
        tabs.setObjectName("settingsTabs")
        tabs.addTab(self.build_dataset_page(), ui_text("common.dataset"))
        self.group_list.setObjectName("groupPage")
        self.group_list.setProperty("role", "catalogPage")
        tabs.addTab(self.group_list, ui_text("workspace.groups_tab"))

        self.result_tree.setObjectName("resultPage")
        self.result_tree.setProperty("role", "catalogPage")
        tabs.addTab(self.result_tree, ui_text("workspace.figures_tab"))

        settings_layout.addWidget(tabs, 1)
        return settings

    def build_dataset_page(self):
        page = QWidget()
        page.setObjectName("datasetPage")
        page.setProperty("role", "catalogPage")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(16, 12, 16, 16)
        layout.addWidget(self.dataset_list)
        return page

    def build_plot_panel(self):
        panel = make_panel("plotPanel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        header = make_panel("plotHeader")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(24, 12, 24, 12)
        header_layout.addWidget(make_label(ui_text("workspace.plot_area"), "heading"))
        layout.addWidget(header)
        layout.addWidget(self.mdi_area, 1)
        return panel
