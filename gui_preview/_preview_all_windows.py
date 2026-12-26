"""用示例数据渲染 PlotLib 界面预览。

从仓库根目录运行 ``python -m gui_preview._preview_all_windows``。
用 ``--language en`` 切换英文，用 ``--compact`` 检查最小窗口，用 ``--scale 1`` 生成原尺寸截图。
PNG 输出到 ``output/plotlib-gui-all-windows/`` 或带语言、尺寸后缀的同级目录。
"""

import argparse
import os
import re
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtCore import QCoreApplication, QEvent, QItemSelectionModel, QPoint, Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QLineEdit,
    QListWidget,
    QMenu,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from gui_preview.gallery import build_preview, build_reorder_preview
from plotlib.style import NO_MARKER
from plotlib_gui.app import create_application
from plotlib_gui.i18n import DEFAULT_LANGUAGE, LANGUAGES, ui_count, ui_text
from plotlib_gui.main_window import MainWindow
from plotlib_gui.panels.bar_plot_form import BarPlotForm
from plotlib_gui.panels.collect import CollectWizard
from plotlib_gui.panels.combine import CombineDialog
from plotlib_gui.panels.compute import ComputeDialog
from plotlib_gui.panels.editdataset import EditDatasetDialog, _BoundField, _Ranges, _RegisteredOperationFields
from plotlib_gui.panels.onset import OnsetDialog
from plotlib_gui.panels.curve_plot_form import CurvePlotForm
from plotlib_gui.panels.data_views import DataPreview, SampleTable
from plotlib_gui.panels.data_views import _CheckFilterButton
from plotlib_gui.panels.edit_dialogs import BatchEditConflictDialog, FigurePageDialog
from plotlib_gui.panels.feedback import ErrorDialog
from plotlib_gui.panels.figure_edit import FigureEditDialog
from plotlib_gui.panels.dash_pattern import DashPatternField
from plotlib_gui.panels.figure_window import FigureWindow
from plotlib_gui.panels.file_dialogs import DataExportDialog, ExportDialog, ImportDialog
from plotlib_gui.panels.plot_style_dialog import PlotStyleDialog
from plotlib_gui.panels.reorder import GroupWorkbenchDialog, ReorderDialog
from plotlib_gui.theme.qt_theme import make_label
from tools.data_reorder_qt import CodeDialog, GroupSelectionDialog, GroupStructureDialog, ReorderMainWindow

_PREVIEW_SCALE = 2
_PREVIEW_FILENAME = re.compile(r"[0-9]{2,}-[a-z0-9]+(?:-[a-z0-9]+)*\.png")
_PREVIEWS = (
    ("empty", "workspace", None),
    ("busy", "workspace-busy", None),
    ("success", "workspace-success", None),
    ("error", "workspace-error", None),
    ("dataset", "dataset-catalog", None),
    ("dataset-tree", "dataset-sample-tree", None),
    ("import", "import", ImportDialog),
    ("groups", "groups", None),
    ("group-schemes", "group-schemes", None),
    ("group-workbench", "group-workbench", GroupWorkbenchDialog),
    ("curve-line", "curve-line", CurvePlotForm),
    ("curve-scatter", "curve-scatter", CurvePlotForm),
    ("curve-plotly", "curve-plotly-accumulate", CurvePlotForm),
    ("curve-schemes", "curve-schemes", CurvePlotForm),
    ("results", "results-and-figures", None),
    ("results-cascade", "figures-cascade", None),
    ("bar", "bar", BarPlotForm),
    ("bar-schemes", "bar-schemes", BarPlotForm),
    ("edit-batch", "edit-batch", CurvePlotForm),
    ("edit-bar-batch", "edit-bar-batch", BarPlotForm),
    ("edit-figure", "edit-figure", FigureEditDialog),
    ("edit-bar-figure", "edit-bar-figure", FigureEditDialog),
    ("edit-conflict", "edit-conflict", BatchEditConflictDialog),
    ("edit-pages", "edit-pages", FigurePageDialog),
    ("appearance", "appearance", PlotStyleDialog),
    ("data-preview", "data-preview", EditDatasetDialog),
    ("edit-dataset", "edit-dataset", EditDatasetDialog),
    ("edit-dataset-table", "edit-dataset-table", EditDatasetDialog),
    ("dataset-workbench", "dataset-workbench", EditDatasetDialog),
    ("dataset-workbench-edit", "dataset-workbench-edit", EditDatasetDialog),
    ("dataset-workbench-filtered", "dataset-workbench-filtered", EditDatasetDialog),
    ("dataset-workbench-processing", "dataset-workbench-processing", EditDatasetDialog),
    ("data-output-workbench", "data-output-workbench", EditDatasetDialog),
    ("data-export", "data-export", DataExportDialog),
    ("data-export-output", "data-export-output", DataExportDialog),
    ("data-export-invalid", "data-export-invalid", DataExportDialog),
    ("export", "export-png", ExportDialog),
    ("export-plotly", "export-html-batch", ExportDialog),
    ("export-mixed", "export-mixed-selection", ExportDialog),
    ("error-details", "error-details", ErrorDialog),
    ("results-hidden", "figure-hidden", None),
    ("derive", "derive-samples", ReorderDialog),
    ("collect", "collect-raw-files", CollectWizard),
    ("analysis-shortcuts", "analysis-shortcuts", None),
    ("compute-operation", "compute-operation", ComputeDialog),
    ("compute-filter", "compute-filter", ComputeDialog),
    ("compute-gaps", "compute-gaps", ComputeDialog),
    ("compute-slice", "compute-slice", ComputeDialog),
    ("compute-resample", "compute-resample", ComputeDialog),
    ("compute-group", "compute-group", CombineDialog),
    ("compute-among", "compute-among", CombineDialog),
    ("onset", "onset", OnsetDialog),
    ("compute-formula", "compute-formula", ComputeDialog),
    ("compute-formula-rows", "compute-formula-rows", ComputeDialog),
    ("compute-error", "compute-error", ComputeDialog),
    ("compute-checklist", "compute-checklist", ComputeDialog),
)


def _child[W: QWidget](parent: QWidget, kind: type[W], name: str = "") -> W:
    widget = parent.findChild(kind, name) if name else parent.findChild(kind)
    if widget is None:
        raise RuntimeError(ui_text("preview.component_missing", widget=name or kind.__name__))
    return widget


def _sample_table(window: MainWindow) -> QDialog:
    dialog = QDialog(window)
    dialog.setWindowTitle(ui_text("sample_table.title"))
    dialog.setProperty("role", "formDialog")
    dialog.resize(660, 320)
    table = SampleTable()
    table.set_dataset(1)
    table.set_samples([{"id": number, "name": f"S{number}"} for number in (0, 3, 8)])
    table.set_channels([
        {"id": 0, "unit": "Time (s)"}, {"id": 1, "unit": "Voltage (V)"}, {"id": 4, "unit": "Force (N)"},
    ])
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(24, 24, 24, 24)
    layout.addWidget(make_label(ui_text("sample_table.title"), "heading"))
    layout.addWidget(table, 1)
    dialog.show()
    return dialog


def _capture_sample_menu(dialog: ReorderDialog, name: str, capture: Callable[[str, QWidget], None]):
    samples = dialog._sample_list
    samples.setCurrentRow(0, QItemSelectionModel.SelectionFlag.ClearAndSelect)
    samples.item(0).setCheckState(Qt.CheckState.Checked)
    samples.item(1).setSelected(True)
    samples.item(1).setCheckState(Qt.CheckState.Unchecked)
    samples.scrollToItem(samples.item(0))
    position = samples.visualItemRect(samples.item(0)).center()
    if (menu := dialog._sample_menu(position)) is not None:
        menu.popup(samples.viewport().mapToGlobal(position))
        capture(name, menu)
        menu.close()
        menu.deleteLater()


def _capture_menu(menu: QMenu, name: str, capture: Callable[[str, QWidget], None]):
    parent = menu.parentWidget()
    if parent is not None:
        menu.popup(parent.mapToGlobal(QPoint(12, 12)))
    capture(name, menu)
    menu.close()
    menu.deleteLater()


def _capture_checklist(field: _CheckFilterButton, rows: tuple[int, ...], name: str, capture: Callable[[str, QWidget], None]):
    menu = field.menu()
    assert menu is not None
    menu.popup(field.mapToGlobal(QPoint(0, field.height())))
    view = field._list
    view.setCurrentRow(rows[0], QItemSelectionModel.SelectionFlag.ClearAndSelect)
    for row in rows:
        item = view.item(row)
        assert item is not None
        item.setSelected(True)
    view.scrollToItem(view.item(rows[-1]))
    capture(name, menu)
    menu.close()


def _capture_variants(window: MainWindow, state: str, capture: Callable[[str, QWidget], None]):
    if state == "analysis-shortcuts":
        menu_bar = window.menuBar()
        action = next(item for item in menu_bar.actions() if item.text() == ui_text("workspace.menu.analysis"))
        menu = action.menu()
        assert isinstance(menu, QMenu)
        menu.popup(menu_bar.mapToGlobal(menu_bar.actionGeometry(action).bottomLeft()))
        capture("analysis-menu", menu)
        menu.close()
    elif state == "dataset":
        splitter = window._body_splitter
        sizes = splitter.sizes()
        width = min(460, sum(sizes) - window._plot_panel.minimumWidth())
        splitter.setSizes([width, sum(sizes) - width])
        capture("dataset-catalog-wide", window)
        QTest.mouseMove(window._collapse_catalog, window._collapse_catalog.rect().center())
        capture("dataset-catalog-pin-hover", window)
        QTest.mouseMove(window._plot_header, window._plot_header.rect().center())
        window.set_catalog_visible(False)
        capture("dataset-catalog-folded", window)
        QTest.mouseMove(window._expand_catalog, window._expand_catalog.rect().center())
        capture("dataset-catalog-folded-pin-hover", window)
        QTest.mouseMove(window._plot_header, window._plot_header.rect().center())
        window.set_catalog_visible(True)
        splitter.setSizes(sizes)
        dataset_id = window.dataset_list.current_id()
        if dataset_id is not None:
            menu = window.dataset_list._dataset_menu(dataset_id)
            menu.show()
            capture("dataset-context-menu", menu)
            menu.close()
            menu.deleteLater()
            confirmation = window.dataset_list._delete_confirmation(dataset_id)
            confirmation.show()
            capture("dataset-delete-confirmation", confirmation)
            confirmation.reject()
        capture("sample-table", _sample_table(window))
        panel = window.dataset_list
        available = list(panel._items.values())[:2]
        panel._tree.clearSelection()
        for row in available:
            row.setSelected(True)
        _capture_menu(panel._datasets_menu(panel._selected_ids()), "dataset-multiselect-menu", capture)
    elif state == "dataset-tree":
        panel = window.dataset_list
        if (menu := panel._selection_menu(panel._selected_keys())) is not None:
            _capture_menu(menu, "dataset-sample-menu", capture)
    elif state == "groups":
        panel = window.group_list
        tree = panel._scheme_tree
        root = tree.topLevelItem(0)
        if root is not None:
            first, second = root.child(0), root.child(1)
            assert first is not None and second is not None
            confirmation = panel._scheme_removal_dialog("groups", [first.text(0)])
            confirmation.show()
            capture("group-delete-confirmation", confirmation)
            confirmation.reject()
            confirmation.deleteLater()
            tree.setCurrentItem(first, 0, QItemSelectionModel.SelectionFlag.ClearAndSelect)
            second.setSelected(True)
            capture("groups-multiselect-summary", window)
            menu = panel._scheme_menu()
            assert menu is not None
            _capture_menu(menu, "groups-multiselect-menu", capture)
    elif state == "group-workbench":
        dialog = _child(window, GroupWorkbenchDialog)
        dialog.select_group("Dash example")
        capture("group-workbench-custom-dash", dialog)
        dialog.select_group(None)
        capture("group-workbench-new", dialog)
        _capture_sample_menu(dialog, "group-workbench-sample-menu", capture)
        dialog.set_scheme(None)
        dialog.set_groups({})
        capture("group-workbench-new-scheme", dialog)
    elif state == "results":
        window.set_catalog_visible(False)
        capture("results-catalog-folded", window)
        window.set_catalog_visible(True)
        first_window, second_window = window.mdi_area.subWindowList()[:2]
        if isinstance(first_window, FigureWindow) and isinstance(second_window, FigureWindow):
            _capture_menu(first_window._context_menu(), "figure-context-menu", capture)
            _capture_menu(second_window._context_menu(), "plotly-context-menu", capture)
            second_window.set_page_mismatch({"pages": [7], "fields": ["figsize"]})
            capture("plotly-stale-toolbar", window)
            second_window.set_page_mismatch(None)
        window.mdi_area.subWindowList()[0].showMinimized()
        capture("figure-minimized", window)
        panel = window.result_tree
        first, second = panel._tree.topLevelItem(0), panel._tree.topLevelItem(1)
        assert first is not None and second is not None
        panel._tree.setCurrentItem(first, 0, QItemSelectionModel.SelectionFlag.ClearAndSelect)
        second.setSelected(True)
        capture("results-batch-selection", window)
        _capture_menu(panel._result_menu(panel._selected_keys()), "results-batch-menu", capture)
        second.setSelected(False)
        second.child(0).setSelected(True)
        _capture_menu(panel._result_menu(panel._selected_keys()), "results-mixed-selection-menu", capture)
    elif state == "bar":
        dialog = _child(window, BarPlotForm)
        _child(dialog, QTabWidget, "barSettingsTabs").setCurrentIndex(1)
        capture("bar-series-styles", dialog)
    elif state in ("edit-figure", "edit-bar-figure"):
        dialog = _child(window, FigureEditDialog)
        tabs = dialog._details
        for index, key in enumerate(dialog._axes, start=1):
            tabs.setCurrentIndex(index)
            capture(f"{state}-{key.replace('_', '-')}", dialog)
        for index in range(tabs.count()):
            if tabs.tabText(index) == ui_text("plot_style.appearance"):
                tabs.setCurrentIndex(index)
                break
        sections = _child(dialog, QListWidget, "appearanceSections")
        names = ("appearance-page", "lines", "frame", "legend", "major-ticks", "minor-ticks")
        if state == "edit-bar-figure":
            names = (names[0], *names[2:])
        for row, name in enumerate(names):
            sections.setCurrentRow(row)
            capture(f"{state}-{name}", dialog)
        if dialog._colorbar is not None:
            tabs.setCurrentIndex(tabs.count() - 1)
            capture(f"{state}-colorbar", dialog)
        dialog._tabs.setCurrentIndex(1)
        if state == "edit-figure":
            members = dialog._member_editors
            member = members.get(members.keys()[0])
            member.mode.set_value("interval")
        capture(f"{state}-members" if state == "edit-figure" else f"{state}-series", dialog)
        if state == "edit-figure":
            dialog._tabs.setCurrentIndex(2)
            capture("edit-figure-curves", dialog)
            line_key = (7, "layer-8")
            dialog._curve_editors.select(line_key)
            editor = dialog._curve_editors.get(line_key)
            page = dialog._curve_editors._pages[line_key]
            dash = editor._style_fields["linestyle"]
            if isinstance(dash, DashPatternField):
                page.ensureWidgetVisible(dash._add, 0, 12)
                capture("edit-figure-custom-dash", dialog)
            markers = editor._line_markers
            assert markers is not None
            page.ensureWidgetVisible(markers.color, 0, 8)
            capture("edit-figure-line-markers", dialog)
            markers.marker.set_value(NO_MARKER)
            capture("edit-figure-no-markers", dialog)
    elif state == "appearance":
        dialog = _child(window, PlotStyleDialog)
        settings = dialog.appearance.values()
        dialog.appearance.set_values({**settings, "font_family": None})
        capture("appearance-font-default", dialog)
        dialog.appearance.set_values(settings)
        sections = _child(dialog, QListWidget, "appearanceSections")
        for row, name in enumerate(("lines", "frame", "legend", "ticks"), start=1):
            sections.setCurrentRow(row)
            capture(f"appearance-{name}", dialog)
        sections.setCurrentRow(1)
        dialog.appearance.set_values({
            **settings, "lines": {**settings.get("lines", {}), "marker": NO_MARKER, "marker_size": 5, "marker_color": "#1e40af"},
        })
        capture("appearance-no-markers", dialog)
        dialog.appearance.set_values(settings)
        tabs = _child(dialog, QTabWidget, "plotStyleTabs")
        for index, name in enumerate(("x", "y-left", "y-right"), start=1):
            tabs.setCurrentIndex(index)
            capture(f"axis-{name}", dialog)
    elif state == "data-preview":
        dialog = _child(window, EditDatasetDialog)
        editor = dialog._editor
        editor._sample_filter.set_selected([0, 1])
        editor._channel_filter.set_selected([0, 2])
        capture("data-preview-filtered", dialog)
        _capture_checklist(editor._sample_filter, (0, 1), "data-preview-sample-filter", capture)
        _capture_checklist(editor._channel_filter, (0, 1), "data-preview-channel-filter", capture)
        editor._channel_filter.set_selected([])
        capture("data-preview-empty-selection", dialog)
        editor._sample_filter.set_selected([0, 1])
        editor._channel_filter.set_selected([0, 1, 2])
        header = editor.table.horizontalHeader()
        for column in range(6):
            header.resizeSection(column, header.minimumSectionSize())
        capture("data-preview-channel-badges", dialog)
    elif state == "edit-dataset":
        dialog = _child(window, EditDatasetDialog)
        confirmation = dialog._close_confirmation(True)
        confirmation.show()
        capture("edit-dataset-close-confirmation", confirmation)
        confirmation.close()
        confirmation.deleteLater()
    elif state in ("dataset-workbench", "dataset-workbench-edit"):
        dialog = _child(window, EditDatasetDialog)
        editor = dialog._editor
        table = editor.table
        model = table.model()
        assert model is not None
        editor._show_sources.setChecked(True)
        table.select_data_columns(0, 1)
        capture(f"{state}-column-selection", dialog)
        editor._channel_filter.set_selected([0, 2])
        table.setCurrentIndex(model.index(5, 0))
        table._navigate_data(Qt.Key.Key_Down, True)
        table._navigate_data(Qt.Key.Key_Right, True)
        capture(f"{state}-excel-expansion", dialog)
    elif state == "edit-dataset-table":
        dialog = _child(window, EditDatasetDialog)
        editor = dialog._editor
        model = editor.model
        assert model is not None
        editor.select_context(editing=False)
        editor._show_sources.setChecked(True)
        capture("edit-dataset-table-sources", dialog)
        editor._show_sources.setChecked(False)
        editor._sample_filter.set_selected([1])
        editor.select_context(editing=True)
        capture("edit-dataset-table-filtered", dialog)
        editor._sample_filter.set_selected([0, 1])
        index = model.index(5, 1)
        editor.table.setCurrentIndex(index)
        point = editor.table.visualRect(index).center()
        menu = editor._cell_menu(point)
        menu.popup(editor.table.viewport().mapToGlobal(point))
        capture("edit-dataset-table-context-menu", menu)
        menu.close()
        menu.deleteLater()
        header = editor.table.horizontalHeader()
        point = QPoint(header.sectionViewportPosition(1) + 8, header.height() // 2)
        menu = editor._header_menu(1, point)
        menu.popup(header.viewport().mapToGlobal(point))
        capture("edit-dataset-table-column-menu", menu)
        menu.close()
        menu.deleteLater()
        editor.table.setCurrentIndex(index)
        model.setData(index, "invalid")
        dialog._finish.click()
        capture("edit-dataset-table-error", dialog)
    elif state == "dataset-workbench-processing":
        dialog = _child(window, EditDatasetDialog)
        editor = dialog._editor
        sizes = dialog._body.sizes()
        dialog._body.setSizes([max(0, sizes[0] - 40), sizes[1] + 40])
        capture("dataset-workbench-processing-split", dialog)
        dialog._body.setSizes(sizes)
        editor.select_context(editing=False)
        editor._sample_filter.set_selected([1])
        capture("dataset-workbench-processing-filtered", dialog)
        editor._sample_filter.set_selected([0, 1])
        editor.select_context(editing=True)
        fields = dialog._fields
        assert isinstance(fields, _RegisteredOperationFields)
        start = fields._fields["start"]
        end = fields._fields["end"]
        assert isinstance(start, _BoundField) and isinstance(end, _BoundField)
        start.mode.set_value("row")
        end.mode.set_value("length")
        capture("dataset-workbench-processing-expanded", dialog)
        dialog._operation.set_value("delete_rows")
        fields = dialog._fields
        assert isinstance(fields, _RegisteredOperationFields)
        ranges = fields._fields["ranges"]
        assert isinstance(ranges, _Ranges)
        ranges._add()
        capture("dataset-workbench-processing-ranges", dialog)
        for operation in ("mask_rows", "sort_rows", "drop_empty_rows", "split_channels", "join_samples", "join_columns"):
            dialog._operation.set_value(operation)
            capture(f"dataset-workbench-{operation.replace('_', '-')}", dialog)
    elif state == "compute-operation":
        dialog = _child(window, ComputeDialog)
        _capture_checklist(dialog._result_channel, (1,), "compute-result-channel-filter", capture)
        dialog._result_sample.set_selected([])
        capture("compute-result-empty-selection", dialog)
        dialog.set_operation("scale")
        for name, text in (("factor", "2.5"), ("offset", "-1")):
            _, field = dialog._parameters[name]
            assert isinstance(field, QLineEdit)
            field.setText(text)
        dialog._preview_button.click()
        capture("compute-scale", dialog)
        dialog.set_operation("zero")
        dialog._preview_button.click()
        capture("compute-zero", dialog)
        dialog.set_operation("integrate")
        dialog._x.set_value(0)
        dialog._preview_button.click()
        capture("compute-integrate", dialog)
        dialog.set_operation("baseline")
        dialog._preview_button.click()
        capture("compute-baseline", dialog)
    elif state == "compute-filter":
        dialog = _child(window, ComputeDialog)
        dialog._x.set_value("index")
        dialog._channels.set_selected([1])
        dialog._preview_button.click()
        capture("compute-filter-index", dialog)
    elif state == "compute-resample":
        dialog = _child(window, ComputeDialog)
        dialog._resample_fields.method.set_value("bin")
        dialog._resample_fields.mode.set_value("n")
        dialog._resample_fields.n.setText("16")
        dialog._preview_button.click()
        capture("compute-resample-bin", dialog)
    elif state in ("compute-group", "compute-among"):
        dialog = _child(window, CombineDialog)
        dialog._range.kind.set_value("x")
        dialog._range._bounds["x"].start.setText("0.2")
        dialog._range.check.setChecked(True)
        capture(f"{state}-range", dialog)
        dialog._range.overview.click()
        capture(f"{state}-x-overview", dialog._overview)
        dialog._overview.close()
        dialog._preview_button.click()
        capture(f"{state}-preview", dialog)
        dialog._steps_button.click()
        capture(f"{state}-formula", dialog)
        dialog._mode.setCurrentIndex(0)
        if state == "compute-among":
            dialog._samples_field.set_selected([1, 3, 4])
            capture("compute-among-reference", dialog)
            dialog._among.method.set_value("pair")
            capture("compute-among-pair", dialog)
            dialog._among.method.set_value("summary")
            capture("compute-among-summary", dialog)
    elif state == "onset":
        dialog = _child(window, OnsetDialog)
        capture("onset-focus", dialog)
        dialog._preview_button.click()
        capture("onset-results", dialog)
        dialog._tabs.setCurrentIndex(0)
        dialog._x.set_value("index")
        dialog._channels.set_selected([1])
        dialog._timer.stop()
        dialog._request_diagnosis()
        capture("onset-index", dialog)
    elif state == "compute-formula-rows":
        dialog = _child(window, ComputeDialog)
        sheet = dialog._formula_editor
        sheet.rows[1].expression.setPlainText("max(y) - missing")
        sheet.rows[1].expression.setFocus()
        capture("compute-formula-row-error", dialog)
        dialog.set_formula_rows([("scale", "const.milli"), ("result", "c1 / scale")])
        capture("compute-formula-constants", dialog)
        button = dialog._insert_constant
        menu = button.menu()
        assert menu is not None
        menu.popup(button.mapToGlobal(QPoint(0, button.height())))
        capture("compute-constants-menu", menu)
        menu.close()
        actions = menu.actions()
        thermal = next(action.menu() for action in actions if action.text() == ui_text("compute.constants_group.thermal"))
        assert isinstance(thermal, QMenu)
        thermal.popup(button.mapToGlobal(QPoint(0, button.height())))
        capture("compute-constants-thermal-menu", thermal)
        thermal.close()
        dialog.set_formula_rows([("scale", "const.milli"), ("result", "c1 / const.K")])
        capture("compute-constants-invalid", dialog)
    elif state == "compute-checklist":
        dialog = _child(window, ComputeDialog)
        _capture_checklist(dialog._channels, (0, 2, 3), "compute-channel-filter", capture)
        _capture_checklist(dialog._channels, (9, 10, 11), "compute-channel-filter-double-digit", capture)
        dialog._x.showPopup()
        capture("compute-x-channel", dialog._x.view().window())
        dialog._x.hidePopup()
    elif state == "derive":
        dialog = _child(window, ReorderDialog)
        dialog._linestyles.setChecked(False)
        first, second = dialog._groups.item(0, 0), dialog._groups.item(1, 0)
        if first is not None and second is not None:
            second.setText(first.text())
        capture("derive-group-conflict", dialog)
        _capture_sample_menu(dialog, "derive-sample-menu", capture)
    elif state == "collect":
        dialog = _child(window, CollectWizard)
        dialog.set_config_values("*.txt", 3, [("Time (s)", 1), ("Voltage (V)", 1)])
        capture("collect-channel-conflict", dialog)


def _capture_reorder(capture: Callable[[str, QWidget], None], *, compact: bool):
    empty = ReorderMainWindow()
    window = build_reorder_preview()
    names = list(window.list_widget.sample_names().values())
    groups = GroupSelectionDialog(names, window)
    groups.group_mode.setCurrentIndex(1)
    groups.group_count.setValue(2)
    groups.split_btn.click()
    code = CodeDialog(groups.get_code(), window)
    columns = GroupStructureDialog(window.logic, window)
    try:
        for name, widget in (("reorder-empty", empty), ("reorder", window), ("reorder-columns", columns),
                             ("reorder-groups", groups), ("reorder-code", code)):
            if compact:
                widget.resize(widget.minimumSizeHint().expandedTo(widget.minimumSize()))
            widget.show()
            capture(name, widget)
            if widget is groups:
                groups.linestyles_check.setChecked(False)
                first, second = groups.preview.item(0, 0), groups.preview.item(1, 0)
                if first is not None and second is not None:
                    second.setText(first.text())
                capture("reorder-groups-conflict", groups)
            if isinstance(widget, QDialog):
                widget.hide()
    finally:
        for widget in (empty, window):
            widget.close()
            widget.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _close_preview_window(app: QApplication, window: MainWindow):
    for dialog in reversed(window.findChildren(QDialog)):
        if dialog.isVisible():
            if isinstance(dialog, EditDatasetDialog):
                # 画廊仅使用隔离示例，关闭时直接丢弃本次截图的草稿。
                dialog.close_confirmed()
            else:
                dialog.reject()
    window.close()
    window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()


def _capture_group_polish(app: QApplication, capture: Callable[[str, QWidget], None], *, compact: bool):
    window = build_preview("groups")
    if compact:
        window.resize(window.minimumSize())
    window.show()
    try:
        panel = window.group_list
        panel.set_schemes(1, [{"name": "Reference", "groups": [
            {"name": "Run series", "num": [0, 4, 1, 5, 2, 6, 3], "linestyle": "dash"},
            {"name": "Repeated samples in a grouping scheme with a long name", "num": [4, 0], "color": "#008080"},
        ]}], "piezo.csv")
        panel.set_samples([{"id": sample, "name": f"Run{sample} · AI_100uA_1h-rev-negative-repeat.csv"}
                           for sample in range(7)])
        root = panel._scheme_tree.topLevelItem(0)
        assert root is not None
        panel._scheme_tree.setCurrentItem(root.child(0))
        app.processEvents()
        panel._summary_members.scrollToBottom()
        capture("groups-summary-scroll", window)
        panel._scheme_tree.setCurrentItem(root.child(1), 0, QItemSelectionModel.SelectionFlag.ClearAndSelect)
        root.child(0).setSelected(True)
        panel._summary_members.scrollToTop()
        capture("groups-overlap-sections", window)
        panel._summary_members.scrollToBottom()
        capture("groups-overlap-members", window)
    finally:
        _close_preview_window(app, window)

    window = build_preview("group-workbench")
    if compact:
        window.resize(window.minimumSize())
    window.show()
    try:
        app.processEvents()
        workbench = _child(window, GroupWorkbenchDialog)
        if compact:
            workbench.resize(workbench.minimumSizeHint().expandedTo(workbench.minimumSize()))
        workbench._preview.click()
        preview = _child(workbench, DataPreview)
        if compact:
            preview.resize(preview.minimumSizeHint().expandedTo(preview.minimumSize()))
        capture("group-workbench-values", preview)
    finally:
        _close_preview_window(app, window)


def _render_previews(app: QApplication, output: Path, *, compact: bool, scale: int = _PREVIEW_SCALE) -> list[Path]:
    saved: list[Path] = []

    def capture(name: str, widget: QWidget):
        app.processEvents()
        app.processEvents()
        path = output / f"{len(saved) + 1:02d}-{name}.png"
        if not widget.isVisible():
            raise RuntimeError(ui_text("preview.component_hidden", path=path))
        # 提高输出像素密度，保留组件的逻辑尺寸。
        image = QImage(widget.size() * scale, QImage.Format.Format_ARGB32_Premultiplied)
        image.setDevicePixelRatio(scale)
        image.fill(0)
        widget.render(image)
        if not image.save(str(path)):
            raise RuntimeError(ui_text("preview.capture_failed", path=path))
        saved.append(path)

    for state, name, dialog_type in _PREVIEWS:
        window = build_preview(state)
        if compact:
            window.resize(window.minimumSize())
        window.show()
        try:
            if state == "import":
                window.import_dialog.set_path("G:/data/piezo.csv")
                window.import_dialog.set_columns_per_sample(4)
                window.import_requested.emit()
            app.processEvents()
            if state == "groups":
                tree = window.group_list._scheme_tree
                root = tree.topLevelItem(0)
                assert root is not None
                tree.setCurrentItem(root.child(0))
            widget = _child(window, dialog_type) if dialog_type is not None else window
            if compact and state in ("curve-schemes", "bar-schemes"):
                minimum = widget.minimumSizeHint().expandedTo(widget.minimumSize())
                widget.resize(minimum.width(), max(minimum.height(), 480))
            elif compact and state in ("compute-formula", "compute-formula-rows", "compute-error", "compute-filter",
                                       "compute-group", "compute-among",
                                       "compute-gaps", "compute-slice", "compute-resample", "onset", "data-preview", "edit-dataset", "edit-dataset-table",
                                       "dataset-workbench", "dataset-workbench-edit", "dataset-workbench-filtered",
                                       "dataset-workbench-processing", "data-output-workbench"):
                widget.resize(widget.minimumSize())
            elif compact and state in ("appearance", "derive", "collect", "error-details", "group-workbench",
                                       "edit-batch", "edit-bar-batch", "edit-figure", "edit-bar-figure",
                                       "compute-operation", "compute-checklist", "data-export", "data-export-output", "data-export-invalid"):
                widget.resize(widget.minimumSizeHint().expandedTo(widget.minimumSize()))
            capture(name, widget)
            _capture_variants(window, state, capture)
        finally:
            _close_preview_window(app, window)

    _capture_reorder(capture, compact=compact)
    _capture_group_polish(app, capture, compact=compact)
    return saved


def main() -> int:
    """批量渲染指定语言、尺寸的示例，并替换已生成的截图。"""
    parser = argparse.ArgumentParser()
    parser.add_argument("--language", choices=LANGUAGES, default=DEFAULT_LANGUAGE)
    parser.add_argument("--compact", action="store_true")
    parser.add_argument("--scale", type=int, choices=(1, 2), default=_PREVIEW_SCALE)
    args = parser.parse_args()
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = create_application([__file__], language=args.language)
    app.setQuitOnLastWindowClosed(False)
    suffix = "" if args.language == DEFAULT_LANGUAGE else f"-{args.language}"
    if args.compact:
        suffix += "-compact"
    if args.scale != _PREVIEW_SCALE:
        suffix += f"-{args.scale}x"
    output = Path(f"output/plotlib-gui-all-windows{suffix}").resolve()
    output.mkdir(parents=True, exist_ok=True)

    # 先完成整批渲染，避免中途出错时留下新旧截图混用。
    with TemporaryDirectory(prefix=".previews-", dir=output) as temporary:
        saved = _render_previews(app, Path(temporary), compact=args.compact, scale=args.scale)
        names = {path.name for path in saved}
        for path in saved:
            path.replace(output / path.name)
        for old in output.iterdir():
            if old.is_file() and _PREVIEW_FILENAME.fullmatch(old.name) and old.name not in names:
                old.unlink()

    print(ui_count("preview.generated", len(saved), path=output))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
