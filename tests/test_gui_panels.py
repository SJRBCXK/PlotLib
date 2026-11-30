"""前端组件的离屏回归测试。"""

import os
import sys
from itertools import combinations

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent
from PySide6.QtGui import QAction, QTextDocument
from PySide6.QtWidgets import QApplication, QMenu, QPushButton, QToolButton, QTreeWidget

from plotlib_gui.i18n import ui_text
from plotlib_gui.main_window import MainWindow
from plotlib_gui.panels import catalog
from plotlib_gui.panels.bar_plot_form import BarPlotForm
from plotlib_gui.panels.catalog import DataSetList, ResultTree
from plotlib_gui.panels.curve_plot_form import CurvePlotForm
from plotlib_gui.panels.figure_window import FigureWindow
from plotlib_gui.theme.qt_theme import plain_tooltip, qt_application_args
from plotlib_gui.view_types import ExportScope, FigureKey


@pytest.mark.parametrize(("system", "platform", "extra_args", "use_freetype"), [
    ("win32", None, [], True),
    ("win32", "windows", [], True),
    ("win32", "offscreen", [], False),
    ("win32", "windows:fontengine=gdi", [], False),
    ("win32", None, ["-platform", "offscreen"], False),
    ("linux", None, [], False),
])
def test_qt_application_args_respect_platform_overrides(monkeypatch, system, platform, extra_args, use_freetype):
    monkeypatch.setattr(sys, "platform", system)
    if platform is None:
        monkeypatch.delenv("QT_QPA_PLATFORM", raising=False)
    else:
        monkeypatch.setenv("QT_QPA_PLATFORM", platform)
    argv = ["plotlib-gui", *extra_args]
    expected = [*argv, "-platform", "windows:fontengine=freetype"] if use_freetype else argv
    assert qt_application_args(argv) == expected


@pytest.fixture
def app():
    application = QApplication.instance() or QApplication([])
    yield application
    for widget in QApplication.topLevelWidgets():
        widget.close()
        widget.deleteLater()
    application.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    application.processEvents()


@pytest.mark.parametrize("form_type", [CurvePlotForm, BarPlotForm])
def test_plot_buttons_require_available_dataset_and_plot_content(app, form_type):
    form = form_type()
    form.set_datasets([{"id": 1, "name": "first"}])
    values = form.values()
    values["dataset"] = 1
    if form_type is BarPlotForm:
        values["channels"] = [1]
    form.set_values(values)
    assert form._plot.isEnabled()

    form.set_datasets([{"id": 2, "name": "second"}])
    assert form.values()["dataset"] == 1
    assert not form._plot.isEnabled()
    form.set_datasets([{"id": 1, "name": "first"}])
    assert form._plot.isEnabled()

    if form_type is CurvePlotForm:
        form.set_values({**form.values(), "by": "group"})
        assert not form._plot.isEnabled()
        form.set_values({**form.values(), "by": "all", "layers": form.values()["layers"] * 2})
        assert not form._plot.isEnabled()
        form.set_values({**form.values(), "by": "sample"})
        assert form._plot.isEnabled()
    else:
        form.set_values({**form.values(), "x": "channel"})
        assert not form._plot.isEnabled()
        form.set_values({**form.values(), "x": "sample", "errors": "std", "reduce": None})
        assert not form._plot.isEnabled()
        form.set_values({**form.values(), "reduce": "mean"})
        assert form._plot.isEnabled()

    empty_values = form.values()
    empty_values["layers" if form_type is CurvePlotForm else "channels"] = []
    form.set_values(empty_values)
    assert not form._plot.isEnabled()


def test_curve_form_changes_only_the_kind_of_future_layers(app):
    form = CurvePlotForm(default_kind="line")
    form.set_datasets([{"id": 1, "name": "first"}])
    form.set_values({**form.values(), "dataset": 1, "by": "sample", "legend_title": "Draft"})
    draft = form.values()
    changes = []
    form.changed.connect(changes.append)
    add = next(button for button in form.layers.findChildren(QPushButton) if button.text() == ui_text("layer.add"))

    form.set_default_kind("scatter")
    assert form.values() == draft
    assert not changes
    add.click()
    after_scatter = form.values()
    assert after_scatter["layers"][0] == draft["layers"][0]
    assert after_scatter["layers"][1]["kind"] == "scatter"
    assert {**after_scatter, "layers": draft["layers"]} == draft
    assert len(changes) == 1

    form.set_default_kind("line")
    assert form.values() == after_scatter
    assert len(changes) == 1
    add.click()
    assert [layer["kind"] for layer in form.values()["layers"]] == ["line", "scatter", "line"]


def test_catalog_shows_dataset_source_only_in_tooltip(app):
    catalog_page = DataSetList()
    name = "data.csv"
    source = "G:/Data/A & B/data.csv"
    catalog_page.set_datasets([
        {"id": 1, "name": name, "parent": None, "source": source},
        {"id": 2, "name": "Derived", "parent": 1, "source": name},
        {"id": 3, "name": name, "parent": None},
    ])
    tree = catalog_page.findChild(QTreeWidget)
    assert tree is not None
    first, other = tree.topLevelItem(0), tree.topLevelItem(1)
    assert first is not None and other is not None
    child = first.child(0)
    assert child is not None
    assert first.text(0) == other.text(0) == name
    assert child.text(0) == "Derived"
    document = QTextDocument()
    document.setHtml(first.toolTip(0))
    assert document.toPlainText() == f"{name}\n{source}"
    document.setHtml(child.toolTip(0))
    assert document.toPlainText() == f"Derived\n{name}"
    assert other.toolTip(0) == name


def test_result_tree_distinguishes_export_scope_and_window_state(app, monkeypatch):
    panel = ResultTree()
    panel.set_results([{
        "id": 1, "dataset": 1, "title": "Plotly",
        "figures": [
            {"key": None, "title": "All pages", "window_state": "hidden", "active": False},
            {"key": 0, "title": "Visible", "window_state": "visible", "active": False},
            {"key": 1, "title": "Closed", "window_state": "closed", "active": False},
        ],
    }])
    panel.resize(360, 280)
    panel.show()
    app.processEvents()
    tree = panel._tree
    batch = tree.topLevelItem(0)
    assert batch is not None
    hidden, visible, closed = (batch.child(index) for index in range(3))
    assert hidden is not None and visible is not None and closed is not None
    assert ui_text("result.hidden") in hidden.toolTip(0)
    assert ui_text("result.open") in visible.toolTip(0)
    assert ui_text("result.closed") in closed.toolTip(0)

    exports: list[tuple[int, ExportScope, FigureKey]] = []
    hides: list[tuple[int, FigureKey]] = []
    panel.export_requested.connect(lambda batch_id, scope, key: exports.append((batch_id, scope, key)))
    panel.hide_requested.connect(lambda batch_id, key: hides.append((batch_id, key)))
    actions: list[str] = []
    label = ""

    class TestMenu(QMenu):
        def exec(self, *args, **kwargs) -> QAction:
            items = self.actions()
            actions[:] = [item.text() for item in items]
            action = next(action for action in items if action.text() == label)
            action.trigger()
            return action

    monkeypatch.setattr(catalog, "QMenu", TestMenu)
    for item, key in ((hidden, "result.export_figure"), (batch, "result.export_batch"), (closed, "result.reopen")):
        label = ui_text(key)
        panel._context_menu(tree.visualItemRect(item).center())
        assert ui_text("result.hide_window") not in actions

    label = ui_text("result.hide_window")
    panel._context_menu(tree.visualItemRect(visible).center())

    assert exports == [(1, "figure", None), (1, "batch", None)]
    assert hides == [(1, 0)]


def test_minimized_windows_fit_and_hidden_windows_can_close(app):
    window = MainWindow()
    window.resize(window.minimumSize())
    window.show()
    app.processEvents()
    windows = [FigureWindow(str(number)) for number in range(20)]
    for figure in windows:
        window.mdi_area.addSubWindow(figure)
        figure.resize(260, 160)
        figure.show()
        figure.showMinimized()
    app.processEvents()
    viewport = window.mdi_area.viewport().rect()
    geometries = [figure.geometry() for figure in windows]
    assert all(viewport.contains(geometry) for geometry in geometries)
    assert all(not first.intersects(second) for first, second in combinations(geometries, 2))

    for figure in windows:
        figure.hide()
    window._refresh_window_actions()
    assert not window._actions["tile_windows"].isEnabled()
    assert window._actions["close_all_windows"].isEnabled()
    window._actions["close_all_windows"].trigger()
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert not window.mdi_area.subWindowList()


def test_workspace_shortcuts_fit_and_share_menu_state(app):
    window = MainWindow()
    window.resize(window.minimumSize())
    window.show()
    app.processEvents()

    toolbar = window.quick_toolbar
    assert toolbar.height() == window.catalog_tabs.tabBar().height()
    actions = [action for action in toolbar.actions() if not action.isSeparator()]
    assert len(actions) == 6
    for action in actions:
        button = toolbar.widgetForAction(action)
        assert isinstance(button, QToolButton)
        assert button.isVisible()
        assert toolbar.rect().contains(button.geometry())

    line_action = window._actions["plot_line"]
    line_button = toolbar.widgetForAction(line_action)
    assert isinstance(line_button, QToolButton)
    assert line_button.defaultAction() is line_action
    assert not line_button.isEnabled()
    plot_kinds = []
    window.plot_form_requested.connect(plot_kinds.append)
    window.set_action_enabled("plot_line", True)
    line_button.click()
    assert plot_kinds == ["line"]


def test_multiline_tooltips_keep_literal_text():
    text = "<b>Sample</b> &  Control\nSecond line"
    document = QTextDocument()
    document.setHtml(plain_tooltip(text))
    assert document.toPlainText() == text
