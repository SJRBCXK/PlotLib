"""验证桌面程序前端组件的离屏交互和回填。

用合成条目检查控件尺寸、按钮可用性、数据身份和信号。真实接线的状态传播由接线测试覆盖。
"""

import os
import sys
from itertools import combinations
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, QItemSelectionModel, QPoint, QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import (
    QAction, QColor, QContextMenuEvent, QIcon, QImage, QMouseEvent, QPainter, QPalette, QTextDocument, QWheelEvent,
)
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QFileDialog, QFrame, QLabel, QLineEdit, QListWidget, QMenu, QMessageBox, QPlainTextEdit, QPushButton,
    QScrollArea, QSplitter, QStyle, QStyleOptionButton, QTableView, QTextEdit, QToolButton, QTreeWidget, QTreeWidgetItem, QWidget,
)

from plotlib_gui import i18n
from plotlib_gui.app import create_application
from plotlib_gui.i18n import ui_count, ui_text
from plotlib_gui.main_window import MainWindow
from plotlib_gui.panels import catalog, data_views
from plotlib_gui.panels import plot_style_dialog
from plotlib_gui.panels.bar_plot_form import BarPlotForm
from plotlib_gui.panels.catalog import DataSetList, GroupList, ResultTree
from plotlib_gui.panels.curve_plot_form import CurvePlotForm
from plotlib_gui.panels.data_views import DataPreview, _CheckFilterButton
from plotlib_gui.panels.feedback import ErrorDialog, StatusStrip
from plotlib_gui.panels.file_dialogs import DataExportDialog, ExportDialog
from plotlib_gui.panels.figure_window import FigureWindow, _window_icon
from plotlib_gui.panels.form_fields import ColorField, style_icon
from plotlib_gui.panels.plot_style_dialog import AppearanceForm, AxisForm
from plotlib_gui.theme.qt_theme import apply_theme, configure_fonts, draw_marked_cell_frame, plain_tooltip, qt_application_args
from plotlib_gui.view_types import (
    AppearanceValues, BatchEditDataValues, ChannelItem, ComputePreviewColumnItem, CurveEditStateValues, DataExportScopeValues, DatasetItem,
    EditIssueTarget, ExportPlanValues, ExportScope, FigureEditViewValues, FigureKey, GroupItem, GroupSchemeItem, LayerValues,
    PreviewColumnItem, ResultItem,
)


@pytest.mark.parametrize(("system", "platform", "extra_args", "use_freetype"), [
    ("win32", None, [], True),
    ("win32", "windows", [], True),
    ("win32", "offscreen", [], False),
    ("win32", "windows:fontengine=gdi", [], False),
    ("win32", None, ["-platform", "offscreen"], False),
    ("linux", None, [], False),
])
def test_qt_application_args_respect_platform_overrides(monkeypatch, system, platform, extra_args, use_freetype):
    """平台由参数或环境变量显式指定时，启动器沿用该设置。"""
    monkeypatch.setattr(sys, "platform", system)
    monkeypatch.delenv("PLOTLIB_GUI_FONT_MODE", raising=False)
    if platform is None:
        monkeypatch.delenv("QT_QPA_PLATFORM", raising=False)
    else:
        monkeypatch.setenv("QT_QPA_PLATFORM", platform)
    argv = ["plotlib-gui", *extra_args]
    expected = [*argv, "-platform", "windows:fontengine=freetype"] if use_freetype else argv
    assert qt_application_args(argv) == expected
    if use_freetype:
        monkeypatch.setenv("PLOTLIB_GUI_FONT_MODE", "native")
        assert qt_application_args(argv) == argv
        monkeypatch.setenv("PLOTLIB_GUI_FONT_MODE", "hinted")
        assert qt_application_args(argv) == expected


@pytest.fixture
def app():
    application = create_application(["test"])
    yield application
    for widget in QApplication.topLevelWidgets():
        # 子窗口及弹出菜单由所属父窗口销毁，避免重复排入 DeferredDelete。
        if widget.parentWidget() is None:
            widget.close()
            widget.deleteLater()
    application.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    application.processEvents()


def test_batch_edit_forms_submit_current_revision_and_keep_plot_separate(app):
    """批次回填锁定来源和绘图后端，编辑信号携带当前版本。"""
    data: BatchEditDataValues = {
        "dataset": {"id": 42, "name": "试样"},
        "channels": [{"id": 0, "unit": "s"}, {"id": 1, "unit": "V"}],
        "samples": [{"id": 7, "name": "样品 7"}],
        "groups": [],
    }
    for form in (CurvePlotForm(), BarPlotForm()):
        if isinstance(form, CurvePlotForm):
            curve_values = form.values()
            curve_values["dataset"] = 42
            curve_values["layers"][0]["id"] = "layer-7"
            form.set_batch_view({"batch_id": 2, "revision": 3, "kind": "curve", "data": data,
                                 "form": curve_values, "can_undo": True})
        else:
            bar_values = form.values()
            bar_values["dataset"] = 42
            bar_values["channels"] = [1]
            form.set_batch_view({"batch_id": 2, "revision": 3, "kind": "bar", "data": data,
                                 "form": bar_values, "can_undo": True})
        applied, plotted, undone, restored = [], [], [], []
        form.apply_requested.connect(applied.append)
        form.plot_requested.connect(plotted.append)
        form.undo_requested.connect(undone.append)
        form.restore_requested.connect(restored.append)
        assert not form._dataset.isEnabled() and not form._backend.isEnabled()
        form._plot.click()
        form._history.undo.click()
        form._history.restore.click()
        assert plotted == []
        assert applied == [{"batch_id": 2, "revision": 3,
                            "kind": "curve" if isinstance(form, CurvePlotForm) else "bar", "form": form.values()}]
        assert undone == restored == [{"batch_id": 2, "revision": 3}]
        if isinstance(form, CurvePlotForm):
            assert form.values()["layers"][0].get("id") == "layer-7"


def test_plot_forms_scope_group_options_and_drafts_to_the_selected_scheme(app):
    """同名组的样式按方案存放；所选方案消失时保留提示并暂停提交。"""
    reference: GroupSchemeItem = {"name": "Reference", "groups": [{"name": "Control", "num": [7]}]}
    experiment: GroupSchemeItem = {"name": "Experiment", "groups": [
        {"name": "Control", "num": [8]}, {"name": "Stress", "num": [9]},
    ]}

    def choose(field: QComboBox, name: str):
        index = next(index for index in range(field.count()) if name in field.itemText(index))
        field.setCurrentIndex(index)

    for form in (CurvePlotForm(), BarPlotForm()):
        form.set_datasets([{"id": 42, "name": "Dataset"}, {"id": 43, "name": "Other"}])
        channels: list[ChannelItem] = [{"id": 0, "unit": "s"}, {"id": 1, "unit": "V"}]
        form.set_channels(channels)
        if isinstance(form, CurvePlotForm):
            values = form.values()
            values.update(dataset=42, by="group", group_scheme="Experiment")
            form.set_values(values)
            choice = form._by
        else:
            values = form.values()
            values.update(dataset=42, channels=[1], x="channel", series="group", group_scheme="Experiment",
                          styles=[("Control", {"edge_width": 2.5})])
            form.set_values(values)
            choice = form._series
        assert form.values().get("group_scheme") == "Experiment"
        changes = []
        form.changed.connect(changes.append)
        form.set_group_schemes([reference, experiment])
        assert changes == []
        assert form._plot.isEnabled()
        assert form.values().get("group_scheme") == "Experiment"
        if isinstance(form, CurvePlotForm):
            assert form._group_status.text() == i18n.ui_count("curve.groups_count", 2)
            assert form.values()["by"] == "group"
        else:
            assert form.values()["series"] == "group"
            assert form.styles._series.count() == 2
            assert form.values()["styles"] == [("Control", {"edge_width": 2.5})]
        choose(choice, "Reference")
        assert form.values().get("group_scheme") == "Reference"
        if isinstance(form, BarPlotForm):
            assert form.values()["styles"] == []
            assert form.styles._series.count() == 1
        choose(choice, "Experiment")
        form.set_group_schemes([reference])
        assert form.values().get("group_scheme") == "Experiment"
        assert not choice.has_enabled_selection() and not form._plot.isEnabled()
        form.set_group_schemes([reference, experiment])
        assert form._plot.isEnabled()
        if isinstance(form, BarPlotForm):
            assert form.values()["styles"] == [("Control", {"edge_width": 2.5})]
            form._series.set_value("channel")
            choose(form._x, "Reference")
            assert form.values()["x"] == "group" and form.values().get("group_scheme") == "Reference"
        form._dataset.set_value(43)
        assert not form.values().get("group_scheme")
        assert all("Experiment" not in choice.itemText(index) for index in range(choice.count()))
        form.set_group_schemes([reference])
        assert not form.values().get("group_scheme") and not form._plot.isEnabled()


def test_batch_group_choices_use_only_the_recorded_scheme(app):
    """批次显示绘制时的方案，实时目录的刷新不替换快照。"""
    data: BatchEditDataValues = {
        "dataset": {"id": 42, "name": "Dataset"},
        "channels": [{"id": 0, "unit": "s"}, {"id": 1, "unit": "V"}],
        "samples": [{"id": 7, "name": "Sample 7"}],
        "groups": [{"name": "Control", "num": [7]}],
        "group_scheme": "At plot time",
    }
    for form in (CurvePlotForm(), BarPlotForm()):
        if isinstance(form, CurvePlotForm):
            curve = form.values()
            curve.update(dataset=42, by="group")
            form.set_batch_view({"batch_id": 2, "revision": 1, "kind": "curve",
                                 "form": curve, "data": data, "can_undo": False})
            choice = form._by
        else:
            bar = form.values()
            bar.update(dataset=42, channels=[1], x="group", series="channel")
            form.set_batch_view({"batch_id": 2, "revision": 1, "kind": "bar",
                                 "form": bar, "data": data, "can_undo": False})
            choice = form._x
        form.set_group_schemes([{"name": "Live scheme", "groups": []}])
        assert "At plot time" in choice.currentText()
        assert "At plot time" in form._batch_scheme_status.text()
        assert not form._batch_scheme_status.isHidden()
        assert all("Live scheme" not in choice.itemText(index) for index in range(choice.count()))
        assert form.values().get("group_scheme") == "At plot time"
        assert form._plot.isEnabled()
        ungrouped: BatchEditDataValues = {**data, "groups": [], "group_scheme": None}
        if isinstance(form, CurvePlotForm):
            ungrouped_curve = form.values()
            ungrouped_curve["by"] = "sample"
            form.set_batch_view({"batch_id": 3, "revision": 0, "kind": "curve",
                                 "form": ungrouped_curve, "data": ungrouped, "can_undo": False})
        else:
            ungrouped_bar = form.values()
            ungrouped_bar["x"] = "sample"
            form.set_batch_view({"batch_id": 3, "revision": 0, "kind": "bar",
                                 "form": ungrouped_bar, "data": ungrouped, "can_undo": False})
            assert form._series.findData("group") == -1
        assert choice.findData("group") == -1
        assert all("At plot time" not in choice.itemText(index) for index in range(choice.count()))
        assert not form.values().get("group_scheme")
        assert form._plot.isEnabled()


def test_single_figure_edits_only_submit_intentional_overrides(app):
    """单图使用稳定目标，宽高锁、自动范围和空图例各有明确语义。"""
    from plotlib_gui.panels.figure_edit import FigureEditDialog
    from plotlib_gui.panels.dash_pattern import DashPatternField

    view: FigureEditViewValues = {
        "batch_id": 5, "revision": 2, "ref": {"kind": "sample", "key": 7}, "can_undo": True,
        "figure": {
            "name": {"value": "样品 7", "edited": False}, "figsize": {"value": (8, 4), "edited": False},
            "cmap": {"value": "viridis", "edited": False}, "appearance": {"value": {}, "edited": False},
            "x_title": {"value": "Time", "edited": False}, "y_title": {"value": "V", "edited": False},
            "legend_title": {"value": "Legend", "edited": False},
            "y_axis": {"value": {"limits": (0, 100), "scale": "linear"}, "edited": False, "range_mode": "inherit"},
            "members": {"value": (7,), "edited": False},
        },
        "members": {7: {"rows": {"value": 100, "edited": False}, "color": {"value": None, "edited": False}}},
        "curves": [{"sample": 7, "layer": "layer-7", "kind": "line", "style": {"value": {"width": 2}, "edited": False},
                    "label": {"value": "Sample 7", "edited": False}}],
        "bars": [],
        "options": {"backend": "matplotlib", "axes": ["y_axis"], "colorbar": False, "layer_count": 1,
                    "samples": [{"id": 7, "name": "样品 7"}], "scatter_mapping": {}},
    }
    dialog = FigureEditDialog(view)
    assert dialog.minimumSize() == QSize(560, 460)
    assert dialog.size() == QSize(620, 552)
    assert dialog.patch() == {}
    dialog._size.lock.setChecked(True)
    dialog._size.width_field.set_number(12)
    dialog._axes["y_axis"].mode.set_value("auto")
    dialog._titles["legend_title"].mode.set_value("hide")
    member = dialog._member_editors.get(7)
    member.mode.set_value("first")
    assert member.first.placeholderText() == ui_text("edit.first_rows")
    assert member.last.isHidden()
    member.mode.set_value("interval")
    assert member.first.placeholderText() == ui_text("edit.row_from")
    assert member.last.placeholderText() == ui_text("edit.row_to")
    member.first.set_number(3)
    member.last.set_number(8)
    applied = []
    dialog.apply_requested.connect(applied.append)
    dialog._apply.click()
    assert applied == [{"batch_id": 5, "revision": 2, "ref": {"kind": "sample", "key": 7}, "patch": {
        "figure": {"figsize": (12, 6), "y_axis": {"limits": (None, None)}, "legend_title": ""},
        "members": [{"sample": 7, "rows": (2, 8)}],
    }}]
    for section, tab, detail in (("appearance", 0, 2), ("curves", 2, 2), ("axes", 0, 1), ("page", 0, 0)):
        dialog.select_section(section)
        assert (dialog._tabs.currentIndex(), dialog._details.currentIndex()) == (tab, detail)
        assert dialog.patch() == applied[0]["patch"]
    cases: list[tuple[EditIssueTarget, str]] = [(("member", 7), "rows"), (("figure",), "members")]
    for target, field in cases:
        dialog._tabs.setCurrentIndex(0)
        dialog.show_issue({"ref": view["ref"], "target": target, "fields": [field], "code": "figure_editor.invalid"})
        assert dialog._tabs.currentIndex() == 1
        assert dialog.patch() == applied[0]["patch"]

    try:
        for language in i18n.LANGUAGES:
            i18n.set_language(language)
            compact = FigureEditDialog({**view, "options": {**view["options"], "layer_count": 2}})
            apply_theme(compact)
            compact.resize(compact.minimumSize())
            compact.show()
            app.processEvents()
            assert compact.size() == QSize(560, 460)
            assert compact.minimumSizeHint().height() <= 460
            for button in (compact._history.undo, compact._history.restore, compact._apply):
                # 紧凑主题两侧各留 10 px 内边距和 2 px 边框。
                assert button.width() >= button.fontMetrics().horizontalAdvance(button.text()) + 24
            origin = QPoint(0, 0)
            def edges(field: QWidget) -> tuple[int, int]:
                left = field.mapTo(compact, origin).x()
                return left, left + field.width()

            assert compact._size.width_field.mapTo(compact, origin).x() == (
                compact._titles["name"].mode.mapTo(compact, origin).x()
            )
            assert edges(compact._titles["name"]) == edges(compact._cmap) == (
                edges(compact._size.width_field)[0], edges(compact._size.height_field)[1]
            )
            compact.select_section("axes")
            app.processEvents()
            axis = compact._axes["y_axis"]
            assert axis.isVisible()
            controls = (axis.mode, axis.lower_field, axis._style._scale, axis._style._format,
                        axis._style._scaler, axis._style._color)
            assert len({field.mapTo(compact, origin).x() for field in controls}) == 1
            assert edges(axis.mode) == edges(axis._style._color) == (edges(axis.lower_field)[0], edges(axis.upper)[1])
            compact.select_section("members")
            sample = compact._member_editors.get(7)
            for mode in ("first", "interval"):
                sample.mode.set_value(mode)
                app.processEvents()
                last = sample.first if mode == "first" else sample.last
                assert edges(sample.mode) == edges(sample._color) == (edges(sample.first)[0], edges(last)[1])
            compact.select_section("curves")
            app.processEvents()
            series = compact._curve_editors.get((7, "layer-7"))
            assert len({edges(field) for field in (series.label, series._style_fields["color"],
                                                  series._style_fields["width"])}) == 1
            dash = series._style_fields["linestyle"]
            assert isinstance(dash, DashPatternField)
            dash.mode.set_value("custom")
            app.processEvents()
            page = compact._curve_editors._pages[(7, "layer-7")]
            page.ensureWidgetVisible(dash._add)
            for _ in range(3):
                dash._add.click()
                QTest.qWait(10)
                viewport = page.viewport()
                pos = dash._add.mapTo(viewport, origin)
                assert viewport.rect().contains(pos + QPoint(0, dash._add.height() - 1))
            compact.close()
    finally:
        i18n.set_language(i18n.DEFAULT_LANGUAGE)


def test_single_figure_appearance_splits_ticks_without_changing_payload(app):
    """主次刻度按模式展示并在子页内滚动，两种布局提交相同设置。"""
    settings: AppearanceValues = {"ticks": {"direction": "in", "length": 3.0, "minor": True, "minor_length": 1.5}}
    roundtrips = []
    for batch_fields, page_count in ((True, 5), (False, 6)):
        form = AppearanceForm(batch_fields=batch_fields)
        expected = [ui_text("appearance.tick_title")] if batch_fields else [
            ui_text("appearance.tick_settings"), ui_text("appearance.minor_tick_settings"),
        ]
        assert form._sections.count() == page_count
        if batch_fields:                                        # 取行上限会截掉数据，提示里说清楚也影响柱状图汇总
            limit = form._fields["overall"]["plotrange"]
            assert limit.toolTip() == limit.accessibleDescription() == ui_text("appearance.point_limit_hint")
        assert [form._sections.item(row).text() for row in range(4, page_count)] == expected
        form.set_values(settings)
        ticks = form.values().get("ticks", {})
        assert {key: value for key, value in ticks.items() if value is not None} == settings["ticks"]
        roundtrips.append(ticks)
        assert form.input_complete()
        apply_theme(form)
        form.resize(660, 200)
        form.show()
        form._sections.setCurrentRow(page_count - 1)
        app.processEvents()
        ticks_page = form._pages.currentWidget()
        assert isinstance(ticks_page, QScrollArea) and ticks_page.verticalScrollBar().maximum() > 0
        nav = form._sections.geometry()
        ticks_page.verticalScrollBar().setValue(ticks_page.verticalScrollBar().maximum())
        assert form._sections.geometry() == nav
        form._sections.setCurrentRow(2)
        app.processEvents()
        frame_page = form._pages.currentWidget()
        assert isinstance(frame_page, QScrollArea) and frame_page.verticalScrollBar().maximum() == 0
        form.close()
    assert roundtrips[0] == roundtrips[1]


def test_line_marker_fields_keep_drafts_and_only_accept_no_marker_on_lines(app):
    """折线标记显式关闭时保留颜色和大小，回填、切换及整组清除各有独立语义。"""
    from plotlib.style import NO_MARKER
    from plotlib_gui.panels.figure_edit import _SeriesEditor
    from plotlib_gui.panels.form_fields import ChoiceField, NumberField

    for batch_fields in (True, False):
        form = AppearanceForm(batch_fields=batch_fields)
        updates = []
        form.changed.connect(updates.append)
        form.set_values({"lines": {"marker": NO_MARKER, "marker_size": 6.0, "marker_color": [10, 20, 30]}})
        fields = form._fields["lines"]
        marker, size, color = fields["marker"], fields["marker_size"], fields["marker_color"]
        assert isinstance(marker, ChoiceField) and isinstance(size, NumberField) and isinstance(color, ColorField)
        assert marker.itemData(0) is None and marker.itemData(1) == NO_MARKER
        assert not size.isEnabled() and not color.isEnabled() and updates == []
        assert form.values().get("lines", {}).get("marker_color") == [10, 20, 30]
        marker.set_value(None)
        assert size.isEnabled() and size.number() == 6 and color.isEnabled() and color.value() == [10, 20, 30]
        menu = color.menu()
        assert menu is not None
        menu.actions()[0].trigger()
        assert updates[-1]["lines"]["marker_color"] is None
        size.setText("-")
        assert not form.input_complete()
        marker.set_value(NO_MARKER)
        assert form.input_complete()
        marker.set_value("x")
        assert size.text() == "-" and not form.input_complete()

    state: CurveEditStateValues = {
        "sample": 7, "layer": "layer-7", "kind": "line",
        "style": {"value": {"marker": "square", "marker_color": "red", "marker_size": 4}, "edited": True},
        "label": {"value": "Run 7", "edited": False},
    }
    editor = _SeriesEditor(state)
    marker = editor._style_fields["marker"]
    size, color = editor._style_fields["marker_size"], editor._style_fields["marker_color"]
    assert isinstance(marker, ChoiceField) and isinstance(size, NumberField) and isinstance(color, ColorField)
    color.set_value("#008080")
    size.set_number(7)
    marker.set_value(NO_MARKER)
    assert not size.isEnabled() and not color.isEnabled()
    assert editor.changes() == {"marker": NO_MARKER, "marker_size": 7, "marker_color": "#008080"}
    editor._reset.setChecked(True)
    marker.set_value("cross")
    assert editor.changes() is None and not size.isEnabled() and not color.isEnabled()
    assert editor.label.mode.isEnabled()
    editor._reset.setChecked(False)
    assert size.isEnabled() and color.isEnabled() and color.value() == "#008080"
    marker.set_value(None)
    assert editor.changes() == {"marker_size": 7, "marker_color": "#008080"}

    scatter = _SeriesEditor({**state, "kind": "scatter", "style": {"value": {"marker": "square"}, "edited": False}})
    scatter_marker = scatter._style_fields["marker"]
    assert isinstance(scatter_marker, ChoiceField) and scatter_marker.findData(NO_MARKER) == -1
    assert "marker_color" not in scatter._style_fields


def test_curve_custom_dash_restores_saved_pairs_and_validates_draft(app):
    """自定义虚线能从普通线型切回，按原顺序提交完整的长度与间隙。"""
    from plotlib_gui.panels.figure_edit import _SeriesEditor
    from plotlib_gui.panels.dash_pattern import DashPatternField

    state: CurveEditStateValues = {
        "sample": 7, "layer": "layer-7", "kind": "line",
        "style": {"value": {"linestyle": [5, 2, 1, 3]}, "edited": True},
        "label": {"value": "Run 7", "edited": False},
    }
    editor = _SeriesEditor(state)
    dash = editor._style_fields["linestyle"]
    assert isinstance(dash, DashPatternField)
    assert dash.value() == (5, 2, 1, 3) and editor.changes() == {}
    dash.mode.set_value("dashdot")
    assert dash.isHidden() and editor.changes() == {"linestyle": "dashdot"}
    dash.mode.set_value("custom")
    assert not dash.isHidden() and editor.changes() == {}

    dash._add.click()
    dash._pairs[0][0].setText("4.5")
    dash._pairs[1][1].clear()
    assert not editor.input_complete()
    dash.mode.set_value("solid")
    assert editor.input_complete()
    dash.mode.set_value("custom")
    assert not editor.input_complete()
    dash._pairs[1][1].setText("0")
    assert not editor.input_complete()
    dash._pairs[1][1].setText("6")
    assert editor.changes() == {"linestyle": (4.5, 2, 1, 6, 5, 5)}
    dash._remove.click()
    assert editor.input_complete()
    assert editor.changes() == {"linestyle": (4.5, 2, 1, 6)}


def test_edit_feedback_localizes_fields_in_conflicts_and_stale_pages(app):
    """冲突框和过时横幅使用界面字段名称，新字段仍可定位。"""
    from plotlib_gui.panels.edit_dialogs import BatchEditConflictDialog

    try:
        for language in i18n.LANGUAGES:
            i18n.set_language(language)
            conflict = BatchEditConflictDialog({"confirmation": "test", "issues": [
                {"ref": {"kind": "sample", "key": 7}, "target": ("figure",), "fields": ["y2_axis", "future_field"],
                 "code": "axis_missing"},
            ]}, titles={7: "S07"})
            details = conflict.findChild(QPlainTextEdit)
            assert details is not None
            assert ui_text("axis.y_right") in details.toPlainText()
            assert "S07" in details.toPlainText() and "future_field" in details.toPlainText()
            window = FigureWindow()
            window.set_page_mismatch({"pages": [7], "fields": ["figsize", "x_unit", "renderer", "formatters"]})
            text = window._stale_pages.accessibleName()
            assert ui_text("edit.size") in text and ui_text("edit.x_title") in text
            assert ui_text("edit.field.renderer") in text and ui_text("edit.field.formatters") in text
            assert all(field not in text for field in ("figsize", "x_unit", "renderer", "formatters"))
            window.set_page_mismatch(None)
            assert window._stale_pages.isHidden() and window._open_page.isHidden()
    finally:
        i18n.set_language(i18n.DEFAULT_LANGUAGE)


def test_catalog_branches_keep_the_row_divider_and_nested_expand_target(app):
    """分支区延续行样式，嵌套箭头留在 Qt 的原展开格里。"""
    tree = catalog._CatalogTree()
    tree.setObjectName("datasetTree")
    tree.setIndentation(16)
    tree.setHeaderHidden(True)
    apply_theme(tree)
    dataset = QTreeWidgetItem(tree, ["Dataset"])
    derived = QTreeWidgetItem(dataset, ["Derived"])
    QTreeWidgetItem(derived, ["Derived again"])
    tree.expandAll()
    tree.show()
    app.processEvents()
    index = tree.indexFromItem(derived)
    rect = QRect(0, 0, 32, 28)

    def branches():
        image = QImage(rect.size(), QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        with QPainter(image) as painter:
            tree.drawBranches(painter, rect, index)
        return image

    image = branches()
    assert image.pixelColor(1, rect.bottom()).name() == "#e5e7eb"
    ink_columns = {x for x in range(rect.width()) for y in range(rect.bottom())
                   if image.pixelColor(x, y).name() != "#f8fafc"}
    assert ink_columns and min(ink_columns) >= tree.indentation()
    tree.setCurrentItem(derived)
    selected = branches()
    assert selected.pixelColor(1, rect.bottom()).name() == "#1e40af"
    assert any(selected.pixelColor(x, y).name() == "#ffffff"
               for x in range(16, 32) for y in range(rect.bottom()))
    row = tree.visualItemRect(derived)
    QTest.mouseClick(tree.viewport(), Qt.MouseButton.LeftButton,
                     pos=QPoint(row.left() - tree.indentation() // 2, row.center().y()))
    assert dataset.isExpanded() and not derived.isExpanded()


def test_display_icons_supply_fractional_dpi_and_distinct_window_states(app):
    """高分屏像素跟随缩放，图窗状态和选中反白仍可明确区分。"""
    active = catalog._window_indicator(True)
    opened = catalog._window_indicator(False)
    hidden = catalog._window_indicator(False, hidden=True)
    closed = catalog._window_indicator(None)
    for icon, size in ((active, 16), (opened, 16), (hidden, 16), (closed, 16),
                       (_window_icon("close"), 16), (style_icon("color", "#3b82f6"), 20),
                       (style_icon("linestyle", [4, 2]), 20)):
        for ratio in (1.0, 1.25, 1.5, 2.0, 3.0):
            pixmap = icon.pixmap(QSize(size, size), ratio)
            assert pixmap.size() == QSize(int(size * ratio), int(size * ratio))
            assert pixmap.devicePixelRatio() == ratio

    size = QSize(16, 16)
    assert active.pixmap(size).toImage().pixelColor(8, 8).name() == "#1e40af"
    assert active.pixmap(size, QIcon.Mode.Selected).toImage().pixelColor(8, 8).name() == "#ffffff"
    assert opened.pixmap(size).toImage().pixelColor(8, 8).alpha() == 0
    assert opened.pixmap(size).toImage().pixelColor(2, 3).alpha() == 255
    assert hidden.pixmap(size).toImage().pixelColor(4, 3).alpha() == 0
    assert closed.pixmap(size).toImage().pixelColor(2, 3).alpha() == 0


def test_appearance_font_choices_keep_fallback_order_and_preserve_saved_values(app, monkeypatch):
    """分别选择西文和中文后保证回退顺序，静默回填缺失字体和旧设置。"""
    monkeypatch.setattr(plot_style_dialog, "available_fonts", lambda chinese=False: ["CJK"] if chinese else ["Latin", "CJK"])
    form = AppearanceForm()
    latin = form.findChild(QComboBox, "appearanceLatinFont")
    chinese = form.findChild(QComboBox, "appearanceChineseFont")
    assert latin is not None and chinese is not None
    assert latin.findData("Latin") > 0 and chinese.findData("Latin") == -1
    assert form.values().get("font_family") is None

    emitted = []
    form.changed.connect(emitted.append)
    for saved in ("Legacy", ["Latin"], ["Legacy", "Missing CJK", "Last Resort"]):
        form.set_values({"font_family": saved})
        assert form.values().get("font_family") == saved
    assert latin.currentText() == "Legacy" and chinese.currentText() == "Missing CJK"
    assert emitted == []

    form.set_values({})
    chinese.setCurrentIndex(chinese.findData("CJK"))
    assert emitted[-1]["font_family"] == ["Arial", "CJK"]
    latin.setCurrentIndex(latin.findData("Latin"))
    assert emitted[-1]["font_family"] == ["Latin", "CJK"]
    chinese.setCurrentIndex(0)
    assert emitted[-1]["font_family"] == "Latin"
    latin.setCurrentIndex(0)
    assert emitted[-1]["font_family"] is None


@pytest.mark.parametrize("form_type", [CurvePlotForm, BarPlotForm])
def test_plot_buttons_require_available_dataset_and_plot_content(app, form_type):
    """绘图按钮只在数据集可用且提交内容完整时启用。"""
    form = form_type()
    form.set_datasets([{"id": 1, "name": "first"}])
    form.set_channels([{"id": 0, "unit": ""}, {"id": 1, "unit": ""}])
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
    """切换曲线入口只影响新增图层的画法。"""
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


def test_curve_form_preserves_plotly_accumulate_draft(app):
    """旧草稿默认关闭累积，切换后端后保留已选的 Plotly 累积选项。"""
    form = CurvePlotForm()
    form.set_datasets([{"id": 1, "name": "data.csv"}])
    form.set_channels([{"id": 0, "unit": ""}, {"id": 1, "unit": ""}])
    old_values = form.values()
    old_values.pop("accumulate", None)
    old_values["dataset"] = 1
    form.set_values(old_values)
    assert not form._accumulate.isEnabled() and form.values().get("accumulate") is False

    changes = []
    requests = []
    form.changed.connect(changes.append)
    form.plot_requested.connect(requests.append)
    form._backend.set_value("plotly")
    assert form._accumulate.isEnabled()
    form._accumulate.click()
    assert changes[-1]["accumulate"] is True

    form._backend.set_value("matplotlib")
    assert not form._accumulate.isEnabled() and form.values().get("accumulate") is True
    form._backend.set_value("plotly")
    assert form._accumulate.isEnabled() and form._accumulate.isChecked()
    form._plot.click()
    assert len(requests) == 1 and requests[0]["accumulate"] is True

    change_count = len(changes)
    form.set_values({**old_values, "backend": "plotly", "accumulate": True})
    assert form._accumulate.isEnabled() and form._accumulate.isChecked()
    form.set_values(old_values)
    assert not form._accumulate.isEnabled() and form.values().get("accumulate") is False
    assert len(changes) == change_count


def test_curve_form_preserves_layer_ids_when_reordering(app):
    """图层回填和提交沿用原标识，删除后新建的图层等待分配标识。"""
    form = CurvePlotForm()
    form.set_datasets([{"id": 1, "name": "data.csv"}])
    form.set_channels([{"id": 0, "unit": ""}, {"id": 1, "unit": ""}])
    values = form.values()
    [layer] = values["layers"]
    form.set_values({**values, "dataset": 1, "by": "sample", "layers": [
        {**layer, "id": "L1", "y": 0}, {**layer, "id": "L2", "y": 1},
    ]})
    assert [layer.get("id") for layer in form.values()["layers"]] == ["L1", "L2"]

    form.layers._down.click()
    requests = []
    form.plot_requested.connect(requests.append)
    form._plot.click()
    assert [(layer.get("id"), layer["y"]) for layer in requests[0]["layers"]] == [("L2", 1), ("L1", 0)]

    form.layers._remove.click()
    add = next(button for button in form.layers.findChildren(QPushButton) if button.text() == ui_text("layer.add"))
    add.click()
    assert [layer.get("id") for layer in form.values()["layers"]] == ["L2", None]


def test_curve_form_default_size_shows_all_controls(app, monkeypatch):
    """默认表单大小能容纳主要绘图选项和底部按钮。"""
    original_font = app.font()
    configure_fonts(app)
    theme_font = app.font()
    app.setFont(original_font)
    for language in i18n.LANGUAGES:
        monkeypatch.setattr(i18n, "_language", language)
        form = CurvePlotForm(default_kind="scatter")
        form.setFont(theme_font)
        apply_theme(form)
        form.set_datasets([{"id": 1, "name": "data.csv"}])
        form.set_channels([{"id": 0, "unit": "Time (s)"}, {"id": 1, "unit": "Voltage (V)"}])
        values = form.values()
        values.update(dataset=1, by="sample", legend_title="{name}")
        values["layers"][0]["mapping"] = {"color": 1, "size": 1, "size_range": [4, 16]}
        form.set_values(values)
        form.show()
        scroll = form.findChild(QScrollArea, "curveOptions")
        assert scroll is not None
        for backend in ("matplotlib", "plotly"):
            form._backend.set_value(backend)
            app.processEvents()
            assert scroll.verticalScrollBar().maximum() == 0, (language, backend)
            assert form._backend.geometry().top() <= form._accumulate.geometry().center().y()
            assert form._accumulate.geometry().center().y() <= form._backend.geometry().bottom()
            assert form._accumulate.width() >= form._accumulate.minimumSizeHint().width()

        form.resize(form.minimumWidth(), 500)
        app.processEvents()
        assert scroll.verticalScrollBar().maximum() > 0
        assert form._plot.isVisible()
        form.close()


def test_plot_form_refill_quiets_child_controls(app):
    """静默回填也阻止子控件发出选择、文字和开关变化信号。"""
    curve = CurvePlotForm()
    bar = BarPlotForm()
    appearance = AppearanceForm()
    axis = AxisForm()
    child_changes: list[object] = []
    curve._by.currentIndexChanged.connect(child_changes.append)
    curve._colorbar._title.textChanged.connect(child_changes.append)
    bar._series.currentIndexChanged.connect(child_changes.append)
    appearance._fig_width.textChanged.connect(child_changes.append)
    axis._lower.textChanged.connect(child_changes.append)

    curve_values = curve.values()
    curve.set_values({**curve_values, "by": "sample", "colorbar": {**curve_values["colorbar"], "title": "浓度"}})
    bar.set_values({**bar.values(), "series": "sample", "legend_title": "批次"})
    appearance.set_values({"figsize": [8.0, 6.0]})
    axis.set_values({"limits": [0.5, 4.0]})
    assert not child_changes
    assert curve.values()["by"] == "sample" and curve.values()["colorbar"]["title"] == "浓度"
    assert not curve._colorbar._title.isHidden()
    assert bar.values()["series"] == "sample" and not bar._legend_title.isHidden()
    assert appearance.values().get("figsize") == [8.0, 6.0]
    assert axis.values().get("limits") == [0.5, 4.0]

    changes: list[dict] = []
    curve.changed.connect(changes.append)
    curve._by.set_value("all")
    assert len(changes) == 1 and changes[0]["by"] == "all"


def test_plot_forms_keep_missing_channels_and_block_submission(app):
    """缺失通道的原编号保留在草稿里，同时阻止提交。"""
    first: list[ChannelItem] = [{"id": channel, "unit": ""} for channel in (0, 1, 3, 4)]
    second: list[ChannelItem] = [{"id": channel, "unit": ""} for channel in (0, 2)]
    curve = CurvePlotForm()
    bar = BarPlotForm()
    for form in (curve, bar):
        form.set_datasets([{"id": 1, "name": "first"}, {"id": 2, "name": "second"}])
        form.set_channels(first)
        form.dataset_changed.connect(lambda dataset_id, form=form: form.set_channels(first if dataset_id == 1 else second))

    layer: LayerValues = {**curve.values()["layers"][0], "x": 0, "y": 1, "kind": "scatter",
                          "mapping": {"color": 3, "size": 4, "size_range": [5, 10]}}
    curve.set_values({**curve.values(), "dataset": 1, "layers": [layer]})
    bar.set_values({**bar.values(), "dataset": 1, "channels": [1, 0]})
    for form, hint in ((curve, curve._group_status), (bar, bar._hint)):
        original = {**form.values(), "dataset": 2}
        assert form._plot.isEnabled()
        form._dataset.set_value(2)
        assert form.values() == original
        assert hint.text() == ui_text("common.channels_missing")
        assert not form._plot.isEnabled()
        form._dataset.set_value(1)
        assert form._plot.isEnabled()

    curve._dataset.set_value(2)
    missing: tuple[LayerValues, ...] = (
        {**layer, "y": None, "mapping": None},
        {**layer, "y": 2},
        {**layer, "y": 2, "mapping": {"color": 0, "size": 4, "size_range": [5, 10]}},
    )
    for missing_layer in missing:
        curve.set_values({**curve.values(), "layers": [missing_layer]})
        assert not curve._plot.isEnabled()
    curve.set_values({**curve.values(), "layers": [{**layer, "y": 2, "kind": "line"}]})
    assert curve._plot.isEnabled()


def test_catalog_shows_dataset_source_only_in_tooltip(app):
    """目录保留名称和多行悬停来源，删除确认使用首行来源并区分同名条目。"""
    catalog_page = DataSetList()
    name = "data.csv"
    source = "G:/Data/A & B/data.csv"
    derived_source = f"来源：{name}\n计算：数据裁剪\n通道：1（X：行序号）\n范围：0 ～ 2"
    catalog_page.set_datasets([
        {"id": 1, "name": name, "parent": None, "source": source},
        {"id": 2, "name": "Derived", "parent": 1, "source": derived_source},
        {"id": 3, "name": name, "parent": None},
        {"id": 4, "name": "Derived", "parent": 1, "source": derived_source.replace("0 ～ 2", "0 ～ 5")},
    ])
    tree = catalog_page.findChild(QTreeWidget)
    assert tree is not None
    first, other = tree.topLevelItem(0), tree.topLevelItem(1)
    assert first is not None and other is not None
    derived = first.child(1)
    assert derived is not None
    child = derived.child(0)
    assert child is not None
    assert first.text(0) == other.text(0) == name
    assert child.text(0) == "Derived"
    document = QTextDocument()
    document.setHtml(first.toolTip(0))
    assert document.toPlainText() == f"{name}\n{source}"
    document.setHtml(child.toolTip(0))
    assert document.toPlainText() == f"Derived\n{derived_source}"
    summary = ui_text("catalog.dataset_with_source", name="Derived", source=f"来源：{name}")
    assert catalog_page._dataset_label(2) == ui_text("catalog.dataset_with_id", name=summary, id=2)
    assert other.toolTip(0) == name


def test_dataset_catalog_folders_and_sample_actions_preserve_identity(app, monkeypatch):
    """样品行延迟生成，显示名称与无障碍标签分开，目录动作保留实际编号及所属数据集。"""
    panel = DataSetList()
    entries: list[DatasetItem] = [
        {"id": 7, "name": "Runs", "parent": None, "samples": [{"id": 8, "name": "B"}, {"id": 3, "name": "A"}]},
        {"id": 9, "name": "Runs", "parent": 7, "source": "parent.csv", "samples": [{"id": 3, "name": "Child sample"}]},
        {"id": 12, "name": "Old entry", "parent": None},
        {"id": 15, "name": "Empty entry", "parent": None, "samples": []},
    ]
    panel.set_datasets(entries)
    tree = panel._tree
    root = panel._items[7]
    samples, children = root.child(0), root.child(1)
    assert samples is not None and children is not None
    assert samples.childCount() == 0 and not samples.isExpanded()
    assert children.child(0) is panel._items[9]
    assert panel._items[12].child(0).text(0) == ui_text("catalog.samples_folder")
    document = QTextDocument()
    for folder, label, count in ((samples, "catalog.samples_folder", 2), (children, "catalog.derived_folder", 1),
                                 (panel._items[15].child(0), "catalog.samples_folder", 0),
                                 (panel._items[9].child(1), "catalog.derived_folder", 0)):
        name = ui_text(label)
        full_label = ui_text("catalog.folder_count", name=name, count=count)
        assert folder.text(0) == name
        assert folder.data(0, Qt.ItemDataRole.AccessibleTextRole) == full_label
        document.setHtml(folder.toolTip(0))
        assert document.toPlainText() == full_label

    actions = []
    panel.current_changed.connect(lambda dataset_id: actions.append(("current", dataset_id)))
    panel.samples_preview_requested.connect(lambda *args: actions.append(("preview", *args)))
    panel.samples_group_requested.connect(lambda *args: actions.append(("group", *args)))
    panel.samples_derive_requested.connect(lambda *args: actions.append(("derive", *args)))
    panel.samples_compute_requested.connect(lambda *args: actions.append(("compute", *args)))
    panel.preview_requested.connect(lambda dataset_id: actions.append(("dataset_preview", dataset_id)))
    panel.delete_requested.connect(lambda dataset_id: actions.append(("delete", dataset_id)))
    monkeypatch.setattr(catalog, "_confirmed_removal", lambda _dialog: True)
    tree.setCurrentItem(samples, 0, QItemSelectionModel.SelectionFlag.ClearAndSelect)
    assert panel.current_id() == 7 and actions == [("current", 7)]
    samples.setExpanded(True)
    first, second = samples.child(0), samples.child(1)
    assert first.text(0) == "B" and second.text(0) == "A"
    assert first.data(0, Qt.ItemDataRole.AccessibleTextRole) == "8 · B"
    document.setHtml(second.toolTip(0))
    assert document.toPlainText() == "3 · A"
    tree.setCurrentItem(second, 0, QItemSelectionModel.SelectionFlag.ClearAndSelect)
    first.setSelected(True)
    menu = panel._selection_menu(panel._selected_keys())
    assert menu is not None
    for action in menu.actions():
        action.trigger()
    assert actions[1:] == [
        ("preview", 7, [8, 3]), ("group", 7, [8, 3]), ("derive", 7, [8, 3]), ("compute", 7, [8, 3]),
    ]

    samples.setExpanded(False)
    panel.set_datasets(entries)
    samples = panel._items[7].child(0)
    assert not samples.isExpanded()
    assert tree.currentItem() is samples.child(1) and panel.current_id() == 7
    assert [item.text(0) for item in tree.selected_in_order()] == ["B", "A"]
    panel._items[7].setSelected(True)
    menu = panel._selection_menu(panel._selected_keys())
    assert menu is not None
    menu.actions()[0].trigger()
    panel._delete_selection()
    assert actions[-1] == ("dataset_preview", 7)

    child_samples = panel._items[9].child(0)
    child_samples.setExpanded(True)
    panel._items[7].setSelected(False)
    child_samples.child(0).setSelected(True)
    menu = panel._selection_menu(panel._selected_keys())
    assert menu is not None and len(menu.actions()) == 4
    assert all(not action.isEnabled() for action in menu.actions())
    panel.set_datasets(entries[1:])
    assert tree.topLevelItem(0) is panel._items[9]
    assert "parent.csv" in panel._items[9].toolTip(0)


def test_dataset_catalog_rename_targets_one_dataset(app, monkeypatch):
    """F2 和菜单按稳定编号改名，样品、多选、空名及取消均不提交。"""
    panel = catalog.DataSetList()
    panel.set_datasets([
        {"id": 4, "name": "Same.csv", "parent": None, "samples": [{"id": 0, "name": "Sample"}]},
        {"id": 9, "name": "Same.csv", "parent": None},
    ])
    renamed: list[tuple[int, str]] = []
    panel.rename_requested.connect(lambda dataset_id, name: renamed.append((dataset_id, name)))
    tree = panel._tree
    first, second = tree.topLevelItem(0), tree.topLevelItem(1)
    assert first is not None and second is not None
    opened: list[str] = []
    value, accepted = "  First  ", True

    def edit(dialog):
        opened.append(dialog.textValue())
        dialog.setTextValue(value)
        return int(accepted)

    monkeypatch.setattr(catalog.QInputDialog, "exec", edit)
    panel.set_current(4)
    QTest.keyClick(tree, Qt.Key.Key_F2)
    menu = panel._dataset_menu(9)
    rename = next(action for action in menu.actions() if action.text() == ui_text("catalog.rename_dataset"))
    value = "Second"
    rename.trigger()
    assert renamed == [(4, "First"), (9, "Second")]
    assert opened == ["Same.csv", "Same.csv"]

    value = "   "
    QTest.keyClick(tree, Qt.Key.Key_F2)
    value, accepted = "Canceled", False
    QTest.keyClick(tree, Qt.Key.Key_F2)
    second.setSelected(True)
    QTest.keyClick(tree, Qt.Key.Key_F2)
    samples = first.child(0)
    assert samples is not None
    samples.setExpanded(True)
    sample = samples.child(0)
    assert sample is not None
    tree.setCurrentItem(sample, 0, QItemSelectionModel.SelectionFlag.ClearAndSelect)
    QTest.keyClick(tree, Qt.Key.Key_F2)
    assert len(opened) == 4 and renamed == [(4, "First"), (9, "Second")]


def test_dataset_catalog_actions_keep_their_target(app, monkeypatch):
    """目录动作沿用操作触发时的目标编号。"""
    window = MainWindow()
    panel = window.dataset_list
    first: DatasetItem = {"id": 4, "name": "data.csv", "parent": None, "source": "G:/Data/A & B/data.csv"}
    second: DatasetItem = {**first, "id": 9}
    panel.set_datasets([first, second])
    window.show()
    app.processEvents()
    tree = panel.findChild(QTreeWidget)
    assert tree is not None
    first_row, second_row = tree.topLevelItem(0), tree.topLevelItem(1)
    assert first_row is not None and second_row is not None
    first_pos = tree.visualItemRect(first_row).center()
    second_pos = tree.visualItemRect(second_row).center()

    selection: list[int | None] = []
    operations: list[tuple[str, int]] = []
    panel.current_changed.connect(selection.append)
    panel.preview_requested.connect(lambda dataset_id: operations.append(("preview", dataset_id)))
    panel.manage_groups_requested.connect(lambda dataset_id: operations.append(("groups", dataset_id)))
    panel.create_group_requested.connect(lambda dataset_id: operations.append(("create", dataset_id)))
    panel.compute_requested.connect(lambda dataset_id: operations.append(("compute", dataset_id)))
    panel.delete_requested.connect(lambda dataset_id: operations.append(("delete", dataset_id)))
    QTest.mouseClick(tree.viewport(), Qt.MouseButton.LeftButton, pos=first_pos)
    assert panel.current_id() == 4 and not operations
    QTest.keyClick(tree, Qt.Key.Key_Return)
    QTest.mouseClick(tree.viewport(), Qt.MouseButton.LeftButton, pos=second_pos)
    QTest.mouseDClick(tree.viewport(), Qt.MouseButton.LeftButton, pos=second_pos)
    assert operations == [("preview", 4), ("preview", 9)]

    menu_targets: list[int | None] = []
    confirmations: list[str] = []
    action_label = ""
    confirm = False

    class MenuProbe(QMenu):
        def exec(self, *args, **kwargs) -> QAction:
            menu_targets.append(panel.current_id())
            action = next(action for action in self.actions() if action.text() == action_label)
            if action_label in (ui_text("workspace.new_group_action"), ui_text("catalog.compute")):
                panel.set_current(4)
            action.trigger()
            return action

    class ConfirmationProbe(QMessageBox):
        def exec(self) -> int:
            confirmations.append(self.text())
            cancel = self.defaultButton()
            assert cancel is not None and self.buttonRole(cancel) == QMessageBox.ButtonRole.RejectRole
            assert self.escapeButton() == cancel
            assert self.informativeText() == ui_text("catalog.delete_dataset_note")
            assert cancel.property("variant") == "neutral"
            delete = next(button for button in self.buttons() if self.buttonRole(button) == QMessageBox.ButtonRole.DestructiveRole)
            assert delete.property("variant") == "danger"
            assert delete.palette().color(QPalette.ColorRole.Button).name() == "#9f2d20"
            role = QMessageBox.ButtonRole.DestructiveRole if confirm else QMessageBox.ButtonRole.RejectRole
            next(button for button in self.buttons() if self.buttonRole(button) == role).click()
            return self.result()

    monkeypatch.setattr(catalog, "QMenu", MenuProbe)
    monkeypatch.setattr(catalog, "QMessageBox", ConfirmationProbe)
    for key in ("common.data_preview", "catalog.manage_groups", "workspace.new_group_action", "catalog.compute",
                "catalog.delete_dataset"):
        window.catalog_tabs.setCurrentWidget(window._dataset_page)
        panel.set_current(4)
        action_label = ui_text(key)
        tree.customContextMenuRequested.emit(second_pos)
        if key == "workspace.new_group_action":
            assert window.catalog_tabs.currentWidget() is window._dataset_page
            assert panel.current_id() == 9
        if key == "catalog.manage_groups":
            assert window.catalog_tabs.currentWidget() is window.group_list
            assert panel.current_id() == 9
            window.group_list.set_schemes(9, [])
            assert [button.text() for button in window.group_list.findChildren(QPushButton) if not button.isHidden()] == [
                ui_text("group_workbench.new"),
                ui_text("group_scheme.new"),
            ]

    assert menu_targets == [9, 9, 9, 9, 9]
    assert panel.current_id() == 9
    assert operations == [
        ("preview", 4), ("preview", 9), ("preview", 9), ("groups", 9), ("create", 9), ("compute", 9),
    ]
    assert len(confirmations) == 1 and all(part in confirmations[0] for part in ("data.csv", "A & B", "#9"))

    confirm = True
    tree.customContextMenuRequested.emit(second_pos)
    tree.customContextMenuRequested.emit(QPoint(second_pos.x(), tree.viewport().height() - 2))
    assert menu_targets == [9, 9, 9, 9, 9, 9]
    assert operations[-1] == ("delete", 9) and operations.count(("delete", 9)) == 1
    assert selection[:2] == [4, 9]
    last_selection = selection[:]
    panel.set_datasets([second])
    assert panel.current_id() == 9
    panel.set_datasets([first])
    assert panel.current_id() is None and selection == last_selection


def test_data_export_dialog_keeps_layout_and_checks_each_scope(app):
    """整表与可见列独立校验，布局不可写时不自动替换，提交后保留输入。"""
    catalog_panel = DataSetList()
    dataset_requests = []
    catalog_panel.export_requested.connect(dataset_requests.append)
    menu = catalog_panel._dataset_menu(19)
    action = next(action for action in menu.actions() if action.text() == ui_text("catalog.export_data"))
    assert action.isEnabled()
    action.trigger()
    assert dataset_requests == [19]
    dialog = DataExportDialog()
    all_scope: DataExportScopeValues = {"rows": 8, "columns": 4, "samples": 2,
                                       "issues": {"standard": {"csv": "Different titles", "xlsx": "Different titles"},
                                                  "plain": {"csv": None, "xlsx": "Excel limit"}}}
    visible: DataExportScopeValues = {"rows": 8, "columns": 2, "samples": 1,
                                     "issues": {"standard": {"csv": None, "xlsx": None}, "plain": {"csv": None, "xlsx": None}}}
    dialog.set_target("Runs", "dataset", {"all": all_scope, "visible": visible})
    dialog.set_location("G:/exports", "runs")
    assert dialog.values()["layout"] == "standard" and not dialog._submit.isEnabled()
    assert dialog._issue.text() == "Different titles"
    dialog._scope.set_value("visible")
    assert dialog._submit.isEnabled() and dialog._scope.currentData() == "visible"
    dialog._format.set_value("xlsx")
    assert dialog.values()["name"] == "runs" and dialog._extension.text() == ".xlsx"
    assert not dialog._path.text()
    dialog.set_plan({"folder": "G:/exports", "files": [{"path": "runs.xlsx", "exists": False}],
                     "new_folders": [], "issue": None})
    assert Path(dialog._path.text()) == Path("G:/exports/runs.xlsx")
    dialog._scope.set_value("all")
    dialog._layout.set_value("plain")
    assert not dialog._submit.isEnabled() and dialog._issue.text() == "Excel limit"
    dialog._format.set_value("csv")
    dialog.show()
    requests = []
    dialog.export_requested.connect(requests.append)
    dialog.accept()
    assert requests == [dialog.values()]
    assert (requests[0]["scope"], requests[0]["name"], requests[0]["folder"]) == ("all", "runs", "G:/exports")
    assert "path" not in requests[0]
    assert dialog.isVisible()
    dialog.set_target("Output", "output", {"all": all_scope})
    assert dialog.values()["layout"] == "plain" and dialog._scope.isHidden() and not dialog._whole_scope.isHidden()
    dialog.set_location("G:/exports", "relative")
    assert (dialog.values()["folder"], dialog.values()["name"]) == ("G:/exports", "relative")
    dialog.set_busy(True)
    dialog.reject()
    assert dialog.isVisible() and not dialog._submit.isEnabled()
    dialog.set_busy(False)
    assert dialog._submit.isEnabled()


def test_structured_export_preview_and_batch_folder_drafts(app):
    """回填不触发预览，编辑清除旧路径错误，范围切换保留名称和目录设置。"""
    dialog = ExportDialog()
    requests = []
    dialog.plan_requested.connect(requests.append)
    dialog.set_target("B7 Trial")
    dialog.set_batches([{"id": 7, "title": "B7 Trial", "folder_name": "Trial"}])
    dialog.set_location("G:/exports", "Curve")
    QTest.qWait(210)
    assert requests == [] and not dialog._path.text()
    dialog.set_plan({"folder": "G:/exports", "files": [], "new_folders": [], "issue": "Invalid folder"})
    assert not dialog._submit.isEnabled() and not dialog._path.text()
    dialog._folder.setText("G:/new")
    assert dialog._submit.isEnabled()
    QTest.qWait(230)
    assert len(requests) == 1 and requests[0]["folder"] == "G:/new" and requests[0]["name"] == "Curve"
    assert "path" not in requests[0]
    resolved = "G:/" + "long-folder/" * 12 + "new"
    plan: ExportPlanValues = {"folder": resolved, "files": [{"path": "Curve.png", "exists": True}],
                              "new_folders": [], "issue": None}
    dialog.set_plan(plan)
    target = dialog._path.text()
    assert Path(target) == Path(resolved) / "Curve.png"
    assert dialog._path.cursorPosition() == len(target) and dialog._path.toolTip() == target
    dialog.set_plan({**plan, "issue": "Target is a folder"})
    assert not dialog._path.text() and not dialog._path.toolTip() and not dialog._submit.isEnabled()
    dialog.set_plan(plan)
    dialog._folder.clear()
    assert not dialog._path.text() and not dialog._submit.isEnabled()
    dialog._folder.setText("G:/new")
    dialog._scope.set_value("batch")
    assert dialog.values()["folder"] == "G:/exports" and dialog.values()["subfolders"] == {7: "Trial"}
    dialog._subfolder_name.setText("Updated")
    dialog._scope.set_value("figure")
    assert dialog.values()["folder"] == "G:/new" and dialog.values()["name"] == "Curve"
    dialog._scope.set_value("batch")
    assert dialog.values()["subfolders"] == {7: "Updated"}

    dialog.set_target("B7 + B8", scope="selected", count=2)
    dialog.set_batches([{"id": 7, "title": "B7 Trial", "folder_name": "Trial"},
                        {"id": 8, "title": "B8 Trial", "folder_name": "Trial"}])
    dialog.set_location("G:/exports")
    dialog._batch_names[8].setText("Other")
    dialog._use_root.setChecked(True)
    dialog._root_name.setText("Series")
    dialog._prefix.setText("test-")
    dialog._suffix.setText("-raw")
    values = dialog.values()
    assert (values["root"], values["prefix"], values["suffix"]) == ("Series", "test-", "-raw")
    assert values["subfolders"] == {7: "Trial", 8: "Other"}
    try:
        for language in i18n.LANGUAGES:
            i18n.set_language(language)
            dialog.set_plan({"folder": "G:/exports", "files": [{"path": "Series/Trial/test-Curve-raw.png", "exists": True}],
                             "new_folders": ["Series/Trial"], "issue": None})
            item = dialog._preview.topLevelItem(0)
            assert dialog._preview.topLevelItemCount() == 1 and item is not None
            assert item.text(1) == ui_text("export.overwrite_mark")
            assert ui_count("export.preview_count", 1) in dialog._plan_summary.text()
    finally:
        i18n.set_language(i18n.DEFAULT_LANGUAGE)
    dialog.show()
    dialog.resize(dialog.minimumSize())
    app.processEvents()
    assert dialog._batch_table.geometry().bottom() < dialog._affixes.geometry().top()


def test_figure_export_dialog_scopes_formats_and_submission(app):
    """图形导出按后端限制格式，单图路径同步扩展名，各范围独立保留路径，成功关闭由接线控制。"""
    dialog = ExportDialog()
    dialog.set_target("Matplotlib", "matplotlib")
    dialog.set_location("G:/exports", "curve.png")
    dialog.set_format("svg")
    assert dialog._extension.text() == ".svg" and dialog.values()["name"] == "curve"
    dialog.set_location("G:/exports/batch", scope="batch")
    dialog._scope.set_value("batch")
    dialog.set_format("pdf")
    assert dialog.values()["folder"] == "G:/exports/batch"
    dialog._scope.set_value("figure")
    assert dialog._extension.text() == ".pdf" and dialog.values()["name"] == "curve"
    dialog.set_target("Plotly", "plotly")
    dialog.set_location("G:/exports", "pages.png")
    values = dialog.values()
    assert (values["scope"], values["format"], values["dpi"], values["name"]) == ("figure", "html", None, "pages")
    assert dialog._extension.text() == ".html" and values["folder"] == "G:/exports"
    assert dialog._format.count() == 1 and not dialog._dpi.isEnabled()
    dialog.set_location("G:/exports/batch", scope="batch")
    dialog._scope.set_value("batch")
    assert dialog.values()["folder"] == "G:/exports/batch"
    dialog._scope.set_value("figure")
    assert (dialog.values()["folder"], dialog.values()["name"]) == ("G:/exports", "pages")
    dialog.set_target("Mixed", "mixed", scope="selected", count=3)
    assert dialog._scope.count() == 1 and "3" in dialog._scope.currentText()
    assert dialog._format.findData("html") == -1 and dialog._format.count() == 3
    dialog.set_location("G:/exports")
    values = dialog.values()
    assert (values["scope"], values["format"], values["dpi"], values["folder"]) == ("selected", "png", 300, "G:/exports")
    dialog.set_format("svg")
    assert dialog.values()["dpi"] is None
    dialog.show()
    emitted = []
    dialog.export_requested.connect(emitted.append)
    dialog.accept()
    assert emitted == [dialog.values()] and dialog.isVisible()
    dialog.set_busy(True)
    dialog.accept()
    dialog.reject()
    dialog.close()
    assert len(emitted) == 1 and dialog.isVisible()
    dialog.set_busy(False)
    assert dialog._submit.isEnabled() and dialog.values()["folder"] == "G:/exports"
    dialog.done(QDialog.DialogCode.Accepted)
    assert not dialog.isVisible()


def test_figure_export_browse_and_overwrite_confirmation(app, monkeypatch):
    """目录浏览保留文件名，统一覆盖确认默认否。"""
    dialog = ExportDialog()
    dialog.set_location("G:/previous", "curve")
    calls = []

    def choose(_parent, _title, folder):
        calls.append(folder)
        return "G:/exports"

    monkeypatch.setattr(QFileDialog, "getExistingDirectory", choose)
    dialog._browse()
    assert calls == ["G:/previous"]
    assert (dialog.values()["folder"], dialog.values()["name"]) == ("G:/exports", "curve")
    confirm = False

    def exec_message(box):
        assert "3" in box.text() and "A&B.png" in box.text()
        assert box.textFormat() == Qt.TextFormat.PlainText
        assert box.defaultButton().text() == ui_text("common.no")
        button = next(button for button in box.buttons() if button.text() == ui_text("common.yes" if confirm else "common.no"))
        button.click()
        return 0

    monkeypatch.setattr(QMessageBox, "exec", exec_message)
    assert not dialog.confirm_overwrite(3, "A&B.png")
    confirm = True
    assert dialog.confirm_overwrite(3, "A&B.png")
    assert (dialog.values()["folder"], dialog.values()["name"]) == ("G:/exports", "curve")


def test_result_tree_distinguishes_export_scope_and_window_state(app, monkeypatch):
    """图形操作区分单图与整批，双击批次只切换展开状态，回车打开整批。"""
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
    batch_edits: list[int] = []
    figure_edits: list[tuple[int, FigureKey]] = []
    panel.edit_batch_requested.connect(batch_edits.append)
    panel.edit_figure_requested.connect(lambda batch_id, key: figure_edits.append((batch_id, key)))
    panel.set_editing_enabled(True)
    for item, edit_key in ((batch, "edit.batch"), (visible, "edit.figure"), (hidden, "edit.choose_page")):
        label = ui_text(edit_key)
        panel._context_menu(tree.visualItemRect(item).center())
    assert batch_edits == [1]
    assert figure_edits == [(1, 0), (1, None)]

    opens = []
    panel.open_many_requested.connect(lambda keys: opens.append(("batch", keys)))
    panel.edit_batch_requested.connect(lambda batch_id: opens.append(("edit", batch_id)))
    panel.open_requested.connect(lambda batch_id, key: opens.append(("figure", (batch_id, key))))
    batch.setExpanded(True)
    tree.itemDoubleClicked.emit(batch, 0)
    assert not batch.isExpanded() and opens == []
    tree.itemDoubleClicked.emit(batch, 0)
    assert batch.isExpanded() and opens == []
    tree.itemDoubleClicked.emit(visible, 0)
    assert opens == [("figure", (1, 0))]
    tree.clearSelection()
    tree.setCurrentItem(batch)
    QTest.keyClick(tree, Qt.Key.Key_Return)
    assert opens == [("figure", (1, 0)), ("batch", [(1, None), (1, 0), (1, 1)])]
    assert not tree.expandsOnDoubleClick()
    from plotlib_gui.panels.edit_dialogs import FigurePageDialog

    chooser = FigurePageDialog([(7, "同名页"), ("7", "同名页")], initial_key="7")
    assert chooser.selected_key() == "7"


def test_result_window_states_update_rows_without_resetting_tree(app):
    """窗口状态局部刷新保留原行对象、选择和折叠状态。"""
    panel = ResultTree()
    results: list[ResultItem] = [
        {"id": 1, "title": "Plotly", "dataset": 1, "figures": [
            {"key": None, "title": "All pages", "window_state": "visible", "active": True},
        ]},
        {"id": 2, "title": "Matplotlib", "dataset": 1, "figures": [
            {"key": 0, "title": "Sample", "window_state": "visible", "active": False},
        ]},
    ]
    panel.set_results(results)
    tree = panel._tree
    plotly_batch = tree.topLevelItem(0)
    matplotlib_batch = tree.topLevelItem(1)
    assert plotly_batch is not None and matplotlib_batch is not None
    plotly = plotly_batch.child(0)
    sample = matplotlib_batch.child(0)
    plotly_batch.setExpanded(False)
    tree.setCurrentItem(sample)
    resets = []
    tree.model().modelReset.connect(lambda: resets.append(True))

    panel.set_window_states({(1, None): "hidden", (2, 0): "visible", (9, 0): "visible"}, (2, 0))
    assert plotly.data(0, catalog._WINDOW_STATE_ROLE) == "hidden"
    assert plotly.icon(0).cacheKey() == panel._hidden_icon.cacheKey()
    assert sample.icon(0).cacheKey() == panel._active_icon.cacheKey()

    panel.set_window_states({(2, 0): "visible"}, None)
    assert plotly.data(0, catalog._WINDOW_STATE_ROLE) == "closed"
    assert plotly.icon(0).cacheKey() == panel._closed_icon.cacheKey()
    assert sample.icon(0).cacheKey() == panel._open_icon.cacheKey()
    assert sample.data(0, Qt.ItemDataRole.AccessibleTextRole) == f"Sample · {ui_text('result.open')}"
    assert tree.topLevelItemCount() == 2
    assert tree.currentItem() is sample
    assert not plotly_batch.isExpanded()
    assert not resets


def test_dataset_multiselect_restores_focus_and_submits_one_batch(app, monkeypatch):
    """活动项随选中焦点变化，刷新保留数据集身份，键盘删除只确认一次。"""
    panel = DataSetList()
    datasets: list[DatasetItem] = [
        {"id": 7, "name": "Parent", "parent": None}, {"id": 3, "name": "Independent", "parent": None},
        {"id": 9, "name": "Child", "parent": 7},
    ]
    panel.set_datasets(datasets)
    panel.resize(320, 240)
    panel.show()
    tree = panel._tree

    def click(dataset_id: int, modifier: Qt.KeyboardModifier):
        QTest.mouseClick(tree.viewport(), Qt.MouseButton.LeftButton, modifier,
                         tree.visualItemRect(panel._items[dataset_id]).center())

    click(7, Qt.KeyboardModifier.NoModifier)
    click(3, Qt.KeyboardModifier.ShiftModifier)
    keys = panel._selected_keys()
    assert {key[1] for key in keys if key[0] == "dataset"} == {7, 9, 3}
    assert any(key[0] == "samples" for key in keys) and panel.current_id() == 3
    assert panel._selection_menu(keys) is None and panel._selected_ids() == []
    click(7, Qt.KeyboardModifier.NoModifier)
    click(3, Qt.KeyboardModifier.ControlModifier)
    click(9, Qt.KeyboardModifier.ControlModifier)
    click(9, Qt.KeyboardModifier.ControlModifier)
    assert panel.current_id() == 7
    panel.set_datasets(datasets)
    assert panel._selected_ids() == [7, 3] and panel.current_id() == 7
    assert tree.currentItem() is panel._items[9]

    class MenuProbe(QMenu):
        def exec(self, *args, **kwargs) -> QAction:
            return self.actions()[0]

    monkeypatch.setattr(catalog, "QMenu", MenuProbe)
    for dataset_id, expected in ((3, [7, 3]), (9, [9])):
        point = tree.visualItemRect(panel._items[dataset_id]).center()
        QTest.mouseClick(tree.viewport(), Qt.MouseButton.RightButton, pos=point)
        panel._context_menu(point)
        assert panel._selected_ids() == expected
    click(7, Qt.KeyboardModifier.NoModifier)
    click(3, Qt.KeyboardModifier.ControlModifier)
    requests, previews, prompts = [], [], []
    panel.delete_many_requested.connect(requests.append)
    panel.preview_requested.connect(previews.append)
    monkeypatch.setattr(catalog, "_confirmed_removal", lambda dialog: prompts.append(dialog.text()) or True)
    QTest.keyClick(tree, Qt.Key.Key_Return)
    QTest.keyClick(tree, Qt.Key.Key_Delete)
    assert previews == [3] and requests == [[7, 3]]
    assert len(prompts) == 1 and "Parent" in prompts[0] and "Independent" in prompts[0]
    QTest.mouseClick(tree.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(12, tree.viewport().height() - 2))
    assert panel.current_id() == 3 and panel._selected_ids() == [7, 3]


def test_group_scheme_directory_scopes_same_named_groups_and_preserves_selection(app, monkeypatch):
    """按方案定位同名组，刷新保选，混选和跨方案组选区不能删除。"""
    from plotlib_gui.view_types import GroupSchemeItem

    panel = GroupList()
    schemes: list[GroupSchemeItem] = [
        {"name": "A", "groups": [{"name": "Control", "num": [1]}]},
        {"name": "B", "groups": [{"name": "Control", "num": [8]}, {"name": "Stress", "num": [3, 8]}]},
    ]
    signals, prompts = [], []
    panel.scheme_group_values_requested.connect(lambda *args: signals.append(("values", args)))
    panel.delete_scheme_groups_requested.connect(lambda *args: signals.append(("delete_groups", args)))
    panel.delete_schemes_requested.connect(lambda *args: signals.append(("delete_schemes", args)))
    created = []
    panel.new_group_in_scheme_requested.connect(lambda *args: created.append(args))
    monkeypatch.setattr(catalog, "_confirmed_removal", lambda dialog: prompts.append(dialog.text()) or True)
    panel.set_schemes(14, [])
    assert not panel._new.isEnabled() and panel._new_scheme.isEnabled()
    panel.set_schemes(14, schemes)
    assert not panel._new.isEnabled()
    panel._new.click()
    panel.select_scheme("B")
    tree = panel._scheme_tree
    root = tree.topLevelItem(1)
    assert root is not None and panel.current_scheme() == "B"
    assert panel._new.isEnabled()
    panel._new.click()
    control, stress = root.child(0), root.child(1)
    assert control is not None and stress is not None
    tree.setCurrentItem(stress, 0, QItemSelectionModel.SelectionFlag.ClearAndSelect)
    panel._new.click()
    assert created == [(14, "B"), (14, "B")]
    control.setSelected(True)
    root.setExpanded(False)
    panel.set_schemes(14, schemes)
    root = tree.topLevelItem(1)
    assert root is not None and not root.isExpanded()
    assert [item.text(0) for item in tree.selected_in_order()] == ["Control", "Stress"]
    assert [panel._summary_members.item(row).data(catalog._SAMPLE_NUMBER_ROLE) for row in (1, 3)] == [8, 3]
    menu = panel._scheme_menu()
    assert menu is not None
    menu.actions()[0].trigger()
    QTest.keyClick(tree, Qt.Key.Key_Delete)
    assert signals == [("values", (14, "B", ["Control", "Stress"])),
                       ("delete_groups", (14, "B", ["Control", "Stress"]))]
    other = tree.topLevelItem(0)
    assert other is not None and (other_group := other.child(0)) is not None
    other_group.setSelected(True)
    QTest.keyClick(tree, Qt.Key.Key_Delete)
    root.setSelected(True)
    QTest.keyClick(tree, Qt.Key.Key_Delete)
    assert len(prompts) == 1
    panel.select_scheme("B")
    other.setSelected(True)
    QTest.keyClick(tree, Qt.Key.Key_Delete)
    assert signals[-1] == ("delete_schemes", (14, ["A", "B"]))
    panel.set_schemes(15, schemes)
    assert panel.current_scheme() is None and tree.selectedItems() == [] and not panel._new.isEnabled()


def test_group_scheme_button_leaves_room_for_the_label(app, monkeypatch):
    """按主题实际提供的绘制区域检查中英文按钮文字。"""
    for language in ("zh-CN", "en"):
        monkeypatch.setattr(i18n, "_language", language)
        panel = GroupList()
        apply_theme(panel)
        panel.resize(272, 380)
        panel.set_schemes(14, [])
        panel.show()
        app.processEvents()
        button = panel._new_scheme
        option = QStyleOptionButton()
        button.initStyleOption(option)
        contents = button.style().subElementRect(QStyle.SubElement.SE_PushButtonContents, option, button)
        metrics = button.fontMetrics()
        assert contents.height() >= metrics.height()
        assert contents.width() >= metrics.horizontalAdvance(button.text())
        assert button.height() == panel._new.height()
        panel.close()


def test_group_preview_draws_sections_and_keeps_all_members(app):
    """每组有可读标题和完整成员，只有顶栏对重叠样品去重。"""
    panel = GroupList()
    apply_theme(panel)
    panel.resize(272, 380)
    panel.set_schemes(14, [{"name": "Reference", "groups": [
        {"name": "Long & overlapping group name", "num": [0, 1], "color": "#008080"},
        {"name": "Overlap", "num": [0]},
        {"name": "Last", "num": [1, 2, 3]},
    ]}])
    tree = panel._scheme_tree
    root = tree.topLevelItem(0)
    assert root is not None
    for i in range(root.childCount()):
        root.child(i).setSelected(True)
    panel.show()
    app.processEvents()
    members = panel._summary_members
    assert [members.item(i).data(catalog._SAMPLE_NUMBER_ROLE) for i in range(members.count())] == [
        None, 0, 1, None, 0, None, 1, 2, 3,
    ]
    assert panel._summary_count.text() == i18n.ui_count("group_workbench.sample_count", 4)
    assert members.height() == 136
    first = members.item(0)
    title = first.data(Qt.ItemDataRole.AccessibleTextRole)
    assert "Long & overlapping group name" in title and i18n.ui_count("group_workbench.sample_count", 2) in title
    assert first.toolTip() == plain_tooltip(title)
    assert not first.flags() & Qt.ItemFlag.ItemIsSelectable
    image = members.viewport().grab().toImage()
    scale = image.devicePixelRatio()
    x = int((members.viewport().width() - 4) * scale)
    for i in (0, 3):
        top = members.visualItemRect(members.item(i)).top()
        assert image.pixelColor(x, int((top + 0.5) * scale)).name() == "#cbd5e1"
        assert image.pixelColor(x, int((top + 1.5) * scale)).name() == "#f1f5f9"


def test_group_multiselect_merges_summary_and_emits_ordered_names(app, monkeypatch):
    """组摘要按组序显示样品，刷新保选，切换数据集清除旧选区。"""
    panel = GroupList()
    groups: list[GroupItem] = [{"name": "Ref", "num": [8, 2], "linestyle": "solid"}, {"name": "Run", "num": [2, 6]}]
    schemes: list[GroupSchemeItem] = [{"name": "Scheme", "groups": groups}]
    panel.set_schemes(17, schemes)
    view = panel._scheme_tree
    root = view.topLevelItem(0)
    assert root is not None
    view.setCurrentItem(root.child(1), 0, QItemSelectionModel.SelectionFlag.ClearAndSelect)
    root.child(0).setSelected(True)
    panel.set_schemes(17, schemes)
    root = view.topLevelItem(0)
    assert root is not None and view.currentItem() is root.child(1) and len(view.selectedItems()) == 2
    assert [panel._summary_members.item(i).data(catalog._SAMPLE_NUMBER_ROLE) for i in range(6)] == [None, 8, 2, None, 2, 6]
    assert all(swatch.isHidden() for swatch in panel._style_swatches)
    previews, deletions, prompts, peaks = [], [], [], []
    panel.peaks_groups_requested.connect(lambda *args: peaks.append(args))
    panel.scheme_group_values_requested.connect(lambda *args: previews.append(args))
    panel.delete_scheme_groups_requested.connect(lambda *args: deletions.append(args))
    monkeypatch.setattr(catalog, "_confirmed_removal", lambda dialog: prompts.append(dialog.text()) or True)
    menu = panel._scheme_menu()
    assert menu is not None and menu.actions()[-1].text() == i18n.ui_count("groups.delete_many", 2)
    menu.actions()[0].trigger()
    next(action for action in menu.actions() if action.text() == ui_text("peaks.action")).trigger()
    QTest.keyClick(view, Qt.Key.Key_Delete)
    assert previews == peaks == deletions == [(17, "Scheme", ["Ref", "Run"])]
    assert len(prompts) == 1 and "Ref" in prompts[0] and "Run" in prompts[0]
    panel.set_schemes(26, schemes)
    assert not view.selectedItems()


def test_batch_removal_details_toggle_uses_application_language(app):
    """长清单的详情按钮随界面语言切换，展开和收起都保留确认框。"""
    panel = GroupList()
    labels = [f"Group {number}" for number in range(1, 10)]
    try:
        for language, show, hide in (("zh-CN", "详情", "收起详情"), ("en", "Details", "Collapse")):
            i18n.set_language(language)
            dialog = catalog._many_removal_dialog(panel, "groups", labels, ui_text("groups.delete_note"))
            assert dialog.defaultButton().text() == ui_text("common.cancel")
            assert dialog.escapeButton() == dialog.defaultButton()
            button = next(b for b in dialog.buttons() if dialog.buttonRole(b) == QMessageBox.ButtonRole.ActionRole)
            details = dialog.findChild(QTextEdit)
            assert isinstance(details, QTextEdit)
            dialog.show()
            assert not details.isVisible() and button.text() == show
            button.click()
            assert dialog.isVisible() and details.isVisible() and button.text() == hide
            assert details.toPlainText().splitlines() == labels
            button.click()
            assert dialog.isVisible() and not details.isVisible() and button.text() == show
            dialog.close()
            dialog.deleteLater()
    finally:
        i18n.set_language(i18n.DEFAULT_LANGUAGE)


def test_result_multiselect_mixed_targets_and_batch_confirmation(app, monkeypatch):
    """结果树按目录顺序展开去重，只有纯批次选区能触发删除。"""
    panel = ResultTree()
    results: list[ResultItem] = [
        {"id": 7, "title": "#7 Dataset · 2", "dataset": 1, "dataset_name": "Dataset", "detail_label": "2", "figures": [
            {"key": 4, "title": "Visible", "window_state": "visible", "active": True},
            {"key": 5, "title": "Closed", "window_state": "closed", "active": False},
        ]},
        {"id": 2, "title": "Plotly", "dataset": 1, "figures": [
            {"key": None, "title": "All pages", "window_state": "hidden", "active": False},
        ]},
    ]
    panel.set_results(results)
    tree = panel._tree
    first, second = tree.topLevelItem(0), tree.topLevelItem(1)
    assert first is not None and second is not None
    tree.setCurrentItem(second.child(0), 0, QItemSelectionModel.SelectionFlag.ClearAndSelect)
    first.child(0).setSelected(True)
    first.setSelected(True)
    panel.set_results(results)
    first, second = tree.topLevelItem(0), tree.topLevelItem(1)
    assert first is not None and second is not None
    assert tree.currentItem() is second.child(0) and len(tree.selectedItems()) == 3
    assert first.text(0) == "#7 Dataset · 2" and first.data(0, catalog._BATCH_DISPLAY_ROLE) == ["B7", "Dataset", "2"]
    opened, hidden, closed, deleted, prompts = [], [], [], [], []
    panel.open_many_requested.connect(opened.append)
    panel.hide_many_requested.connect(hidden.append)
    panel.close_many_requested.connect(closed.append)
    panel.delete_batches_requested.connect(deleted.append)
    monkeypatch.setattr(catalog, "_confirmed_removal", lambda dialog: prompts.append(dialog.text()) or True)
    menu = panel._result_menu(panel._selected_keys())
    assert len(menu.actions()) == 3
    menu.actions()[1].trigger()
    menu.actions()[2].trigger()
    QTest.keyClick(tree, Qt.Key.Key_Return)
    QTest.keyClick(tree, Qt.Key.Key_Delete)
    assert opened == hidden == closed == [[(7, 4), (7, 5), (2, None)]]
    assert deleted == prompts == []
    tree.setCurrentItem(second, 0, QItemSelectionModel.SelectionFlag.ClearAndSelect)
    first.setSelected(True)
    menu = panel._result_menu(panel._selected_keys())
    export_label = ui_text("result.export_batch_many", count=2)
    assert not next(action for action in menu.actions() if action.text() == export_label).isEnabled()
    exported = []
    panel.export_many_requested.connect(exported.append)
    menu = panel._result_menu(panel._selected_keys())
    next(action for action in menu.actions() if action.text() == export_label).trigger()
    assert exported == [{"scope": "batch", "targets": [(7, None), (2, None)]}]
    QTest.keyClick(tree, Qt.Key.Key_Delete)
    assert deleted == [[7, 2]] and len(prompts) == 1
    menu = panel._result_menu([(2, None)])
    next(action for action in menu.actions() if action.text() == ui_text("result.close_window")).trigger()
    assert closed[-1] == [(2, None)]


def test_result_catalog_rename_remove_and_restore(app, monkeypatch):
    """改名保留图键，Plotly 全部页以 None 标识。混选删除区分整组和单图，恢复按批次提交。"""
    panel = ResultTree()
    results: list[ResultItem] = [
        {"id": 7, "title": "B7 Runs", "dataset": 1, "dataset_name": "Runs", "custom_name": "Trial",
         "removed_count": 2, "figures": [
             {"key": 4, "title": "Alias", "default_title": "Default", "custom_name": "Alias",
              "window_state": "closed", "active": False},
             {"key": 5, "title": "Other", "window_state": "closed", "active": False},
         ]},
        {"id": 2, "title": "B2 Plotly", "dataset": 1, "figures": [
            {"key": None, "title": "All pages", "default_title": "All pages",
             "window_state": "closed", "active": False},
        ]},
    ]
    panel.set_results(results)
    tree = panel._tree
    root = panel._rows[(7,)]
    assert root.data(0, catalog._BATCH_DISPLAY_ROLE)[1] == "Trial"
    assert "Runs" in root.toolTip(0)
    renamed, deleted, restored, prompts = [], [], [], []
    panel.rename_batch_requested.connect(lambda *values: renamed.append(values))
    panel.rename_figure_requested.connect(lambda *values: renamed.append(values))
    panel.delete_figures_requested.connect(deleted.append)
    panel.restore_figures_requested.connect(restored.append)
    calls, names = [], iter(("New batch", "  ", "Overview", "  "))

    def rename(dialog):
        entry = dialog.findChild(QLineEdit)
        assert entry is not None
        calls.append((dialog.textValue(), entry.placeholderText()))
        dialog.setTextValue(next(names))
        return 1

    monkeypatch.setattr(catalog.QInputDialog, "exec", rename)
    tree.setCurrentItem(root, 0, QItemSelectionModel.SelectionFlag.ClearAndSelect)
    QTest.keyClick(tree, Qt.Key.Key_F2)
    menu = panel._result_menu([(7, 4)])
    next(action for action in menu.actions() if action.text() == ui_text("result.rename")).trigger()
    menu = panel._result_menu([(2, None)])
    next(action for action in menu.actions() if action.text() == ui_text("result.rename")).trigger()
    assert renamed == [(7, "New batch"), (7, 4, None), (2, None, "Overview")]

    results[1]["figures"][0].update(title="Overview", custom_name="Overview")
    panel.set_results(results)
    root, plotly = panel._rows[(7,)], panel._rows[(2, None)]
    figure = panel._rows[(7, 4)]
    tree.setCurrentItem(plotly, 0, QItemSelectionModel.SelectionFlag.ClearAndSelect)
    QTest.keyClick(tree, Qt.Key.Key_F2)
    assert [value for value, _ in calls] == ["Trial", "Alias", "", "Overview"]
    assert [placeholder for _, placeholder in calls[-2:]] == ["All pages", "All pages"]
    assert renamed[-1] == (2, None, None) and len(renamed) == 4

    monkeypatch.setattr(catalog, "_confirmed_removal", lambda dialog: prompts.append((dialog.text(), dialog.informativeText())) or True)
    figure.setSelected(True)
    QTest.keyClick(tree, Qt.Key.Key_Delete)
    assert deleted == [[(7, 4), (2, None)]]
    assert ui_text("result.delete_target_batch", title="B2 Plotly") in prompts[-1][0]
    assert ui_text("result.delete_target_figure", batch="B7 Runs", title="Alias") in prompts[-1][0]
    root.setSelected(True)
    QTest.keyClick(tree, Qt.Key.Key_Delete)
    assert deleted[-1] == [(7, 4), (7, 5), (2, None)]
    menu = panel._result_menu([(7,)])
    next(action for action in menu.actions() if action.text() == ui_text("result.restore_removed", count=2)).trigger()
    assert restored == [7]


def test_figure_window_context_menu_and_zoom_share_active_window(app, monkeypatch):
    """迟建的画布子控件沿用原生菜单与缩放，编辑入口保留真实窗口编号。"""
    workbench = MainWindow()
    workbench.show()
    figure = FigureWindow("9th")
    figure.set_window_id(7)
    figure.set_batch_tag("B1")
    assert figure.windowTitle() == "[B1] 9th"
    figure.setWindowTitle("1st")
    assert figure.windowTitle() == "[B1] 1st"
    figure.set_editing_enabled(True)
    figure.set_edit_sections(["page", "axes", "curves"])
    plain_canvas = QWidget()
    figure.set_content(plain_canvas)
    workbench.mdi_area.addSubWindow(figure)
    figure.setGeometry(100, 110, 400, 280)
    figure.show()
    figure.remember_default_size()
    workbench.mdi_area.setActiveSubWindow(figure)
    late_child = QWidget(plain_canvas)
    late_child.show()
    app.processEvents()
    assert figure._toolbar_host.isHidden()

    menus: list[QMenu] = []
    monkeypatch.setattr(QMenu, "popup", lambda menu, pos: menus.append(menu))
    positions = []
    edits = []
    figure.edit_section_requested.connect(lambda window_id, section: positions.append((window_id, section)))
    figure.edit_requested.connect(edits.append)
    point = QPoint(4, 4)
    context = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, point, late_child.mapToGlobal(point))
    app.sendEvent(late_child, context)
    assert len(menus) == 1
    actions = menus[0].actions()
    actions[0].trigger()
    sections = actions[1].menu()
    assert isinstance(sections, QMenu)
    assert sections.actions()[0].text() == ui_text("appearance.general")
    sections.actions()[1].trigger()
    assert edits == [7]
    assert positions == [(7, "axes")]
    assert not next(action for action in actions if action.text() == ui_text("result.export_figure")).isEnabled()
    figure.set_editing_enabled(True, choose_page=True)
    assert figure._context_menu().actions()[0].text() == ui_text("edit.choose_page")
    assert not any(action.menu() for action in figure._context_menu().actions())

    toolbar = QWidget()
    toolbar.mode = "pan/zoom"  # type: ignore[attr-defined]
    figure.set_toolbar(toolbar)
    app.sendEvent(late_child, context)
    assert len(menus) == 1
    figure.set_toolbar(None)

    original = figure.geometry()
    wheel = QWheelEvent(
        QPointF(point), QPointF(late_child.mapToGlobal(point)), QPoint(), QPoint(0, 120),
        Qt.MouseButton.NoButton, Qt.KeyboardModifier.ControlModifier, Qt.ScrollPhase.NoScrollPhase, False,
    )
    app.sendEvent(late_child, wheel)
    assert figure.size() == QSize(460, 322)
    assert (figure.x(), figure.y()) == (original.x() - 30, original.y() - 21)
    assert workbench._actions["figure_zoom_reset"].isEnabled()
    late_child.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    late_child.setFocus()
    QTest.keyClick(late_child, Qt.Key.Key_0, Qt.KeyboardModifier.ControlModifier)
    assert figure.geometry() == original
    figure.zoom_by(100)
    assert figure.size() == QSize(1200, 840)
    app.processEvents()
    assert workbench.mdi_area.horizontalScrollBar().maximum() > 0
    figure.showMinimized()
    assert not workbench._actions["figure_zoom_reset"].isEnabled()


def test_figure_title_drag_reaches_both_edges_of_wide_window(app):
    """视口较窄时仍能拖动较宽的图窗查看两侧。"""
    workbench = MainWindow()
    workbench.show()
    area = workbench.mdi_area
    figure = FigureWindow("宽图窗")
    area.addSubWindow(figure)
    figure.show()
    app.processEvents()
    header = figure._header
    local = QPointF(18, 10)
    left = Qt.MouseButton.LeftButton
    none = Qt.MouseButton.NoButton
    keys = Qt.KeyboardModifier.NoModifier

    def drag(dx: int) -> None:
        press = QPointF(header.mapToGlobal(local.toPoint()))
        target = press + QPointF(dx, 0)
        header.mousePressEvent(QMouseEvent(QEvent.Type.MouseButtonPress, local, press, left, left, keys))
        header.mouseMoveEvent(QMouseEvent(QEvent.Type.MouseMove, local + QPointF(dx, 0), target, none, left, keys))
        header.mouseReleaseEvent(QMouseEvent(QEvent.Type.MouseButtonRelease, local, target, left, none, keys))

    viewport_width = area.viewport().width()
    for width in (viewport_width + 180, viewport_width - 180):
        figure.resize(width, 250)
        figure.move(0, 0)
        limit = viewport_width - width
        drag(-280)
        assert figure.x() == min(0, limit)
        drag(560)
        assert figure.x() == max(0, limit)


def test_minimized_windows_fit_and_hidden_windows_can_close(app):
    """最小化窗口留在绘图区内，关闭全部也能清理隐藏窗口。"""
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


def test_wide_workspace_gives_tiled_figures_most_of_the_extra_width(app):
    """宽屏增加的空间主要分给平铺图窗，目录保持可用宽度。"""
    window = MainWindow()
    window.resize(1240, 820)
    window.show()
    area = window.mdi_area
    figures = [FigureWindow(str(number)) for number in range(4)]
    for figure in figures:
        area.addSubWindow(figure)
        figure.show()

    def tile():
        window._refresh_window_actions()
        assert window._actions["tile_windows"].isEnabled()
        window._actions["tile_windows"].trigger()
        app.processEvents()
        return [figure.geometry() for figure in figures]

    app.processEvents()
    normal_tiles = tile()
    normal_width = area.viewport().width()
    window.resize(1800, 820)
    app.processEvents()
    wide_tiles = tile()
    viewport = area.viewport().rect()

    assert viewport.width() - normal_width > 0.8 * (1800 - 1240)
    assert min(tile.width() for tile in wide_tiles) > min(tile.width() for tile in normal_tiles)
    assert all(viewport.contains(tile) for tile in wide_tiles)
    assert all(not first.intersects(second) for first, second in combinations(wide_tiles, 2))


def test_cascade_fits_high_dpi_figures_keeps_state_and_exposes_titles(app):
    """常规和紧凑窗口里可点击后排图窗，层叠保留隐藏与最小化状态。"""
    class LargeCanvas(QWidget):
        def sizeHint(self):
            return QSize(2400, 1800)

    for main_size, count in ((QSize(1240, 800), 3), (QSize(860, 620), 10)):
        window = MainWindow()
        window.resize(main_size)
        window.show()
        area = window.mdi_area
        windows = [FigureWindow(str(index)) for index in range(count + 2)]
        for figure in windows:
            figure.set_content(LargeCanvas())
            area.addSubWindow(figure)
            figure.resize(380, 230)
            figure.show()
        *visible, minimized, hidden = windows
        hidden.hide()
        minimized.showMinimized()
        active = visible[-1]
        area.setActiveSubWindow(active)
        active.showMaximized()
        app.processEvents()
        hidden_geometry = hidden.geometry()
        window._refresh_window_actions()
        window._actions["cascade_windows"].trigger()
        app.processEvents()

        viewport = area.viewport()
        assert area.activeSubWindow() is active
        assert hidden.isHidden() and hidden.geometry() == hidden_geometry
        assert minimized.isMinimized() and minimized.isVisible()
        assert viewport.rect().contains(minimized.geometry())
        assert len({(figure.x(), figure.y()) for figure in visible}) == count
        for figure in visible:
            assert not figure.isMaximized() and viewport.rect().contains(figure.geometry())
            assert not figure.geometry().intersects(minimized.geometry())
            title = figure._header
            for x in (12, title.width() - 12):
                pos = title.mapTo(viewport, QPoint(x, title.height() // 2))
                hit = viewport.childAt(pos)
                assert hit is not None and (hit is title or title.isAncestorOf(hit))
        target = visible[0]._header.mapTo(window, QPoint(12, 16))
        handle = window.windowHandle()
        assert handle is not None
        QTest.mouseClick(handle, Qt.MouseButton.LeftButton, pos=target)
        assert area.activeSubWindow() is visible[0]
        for figure in windows:
            figure.close()
        window.close()


def test_error_dialog_shows_summary_and_copies_the_unchanged_trace(app):
    """摘要单列，详情保留空白、长行和完整的复制内容。"""
    dialog = ErrorDialog()
    apply_theme(dialog)
    summary = "导入失败：A & B.csv"
    full = f"{summary}\n\nTraceback (most recent call last):\n    {'code' * 70}\n" + "    ~~~~~~^^\n" * 20 + "ValueError: 读取失败\n"
    dialog.set_text(full)
    dialog.open()
    app.processEvents()
    app.processEvents()
    summary_widget = dialog.findChild(QLabel, "errorSummaryText")
    details = dialog.findChild(QPlainTextEdit, "errorDetailsText")
    assert summary_widget is not None and summary_widget.text() == summary
    assert details is not None and details.toPlainText() == full
    assert details.lineWrapMode() == QPlainTextEdit.LineWrapMode.NoWrap
    assert details.horizontalScrollBar().maximum() > 0
    assert details.document().documentMargin() == 12
    horizontal = details.horizontalScrollBar()
    vertical = details.verticalScrollBar()
    assert horizontal.isVisible() and horizontal.mapTo(details, horizontal.rect().bottomRight()).y() == details.height() - 2
    assert vertical.isVisible() and vertical.mapTo(details, vertical.rect().bottomRight()).x() == details.width() - 2
    close = dialog.focusWidget()
    assert isinstance(close, QPushButton) and close.isDefault() and close.text() == ui_text("common.close")
    previous = QApplication.clipboard().text()
    try:
        dialog._copy.click()
        assert QApplication.clipboard().text() == full
    finally:
        QApplication.clipboard().setText(previous)
    dialog.reject()


def test_group_catalog_previews_and_targets_actions_for_the_selected_dataset(app, monkeypatch):
    """摘要按组序显示成员，编辑、查看数值和删除都使用目标方案及组。"""
    panel = GroupList()
    apply_theme(panel)
    panel.set_schemes(17, [{"name": "Reference", "groups": [
        {"name": "A & B", "num": [2, 5]}, {"name": "Many", "num": list(range(12))},
        *({"name": str(index), "num": [index]} for index in range(20)),
    ]}])
    panel.set_samples([{"id": 5, "name": "Run 5"}, {"id": 2, "name": "Run 2"}])
    tree = panel._scheme_tree
    root = tree.topLevelItem(0)
    assert root is not None
    item, many = root.child(0), root.child(1)
    tree.setCurrentItem(item, 0, QItemSelectionModel.SelectionFlag.ClearAndSelect)
    panel.resize(260, 250)
    panel.show()
    app.processEvents()
    assert tree.verticalScrollBar().isVisible()
    emitted, edits, values, creates = [], [], [], []
    panel.delete_scheme_groups_requested.connect(lambda *args: emitted.append(args))
    panel.edit_group_in_scheme_requested.connect(lambda *args: edits.append(args))
    panel.scheme_group_values_requested.connect(lambda *args: values.append(args))
    panel.new_group_in_scheme_requested.connect(lambda *args: creates.append(args))
    assert [panel._summary_members.item(row).text() for row in range(2)] == ["2 · Run 2", "5 · Run 5"]
    assert 52 <= panel._summary_members.sizeHint().height() <= panel._summary_members.height() <= 96
    QTest.keyClick(tree, Qt.Key.Key_Return)
    assert edits == [(17, "Reference", "A & B")]
    tree.setCurrentItem(root.child(3), 0, QItemSelectionModel.SelectionFlag.ClearAndSelect)
    menu = panel._scheme_menu()
    assert menu is not None
    next(action for action in menu.actions() if action.text() == ui_text("group_workbench.values")).trigger()
    assert values == [(17, "Reference", ["1"])]
    panel._new.click()
    assert creates == [(17, "Reference")]
    confirmed = False

    class ConfirmationProbe(QMessageBox):
        def exec(self):
            assert self.text() == ui_text("groups.delete_prompt", name="A & B")
            cancel = self.defaultButton()
            assert cancel is not None and cancel is self.escapeButton()
            assert self.buttonRole(cancel) == QMessageBox.ButtonRole.RejectRole
            chosen = QMessageBox.ButtonRole.DestructiveRole if confirmed else QMessageBox.ButtonRole.RejectRole
            next(button for button in self.buttons() if self.buttonRole(button) == chosen).click()
            return self.result()

    monkeypatch.setattr(catalog, "QMessageBox", ConfirmationProbe)
    tree.setCurrentItem(item, 0, QItemSelectionModel.SelectionFlag.ClearAndSelect)
    QTest.keyClick(tree, Qt.Key.Key_Delete)
    assert emitted == []
    confirmed = True
    QTest.keyClick(tree, Qt.Key.Key_Delete)
    assert emitted == [(17, "Reference", ["A & B"])]
    tree.setCurrentItem(many, 0, QItemSelectionModel.SelectionFlag.ClearAndSelect)
    app.processEvents()
    summary_bar = panel._summary_members.verticalScrollBar()
    assert panel._summary_members.sizeHint().height() == 96
    assert 52 <= panel._summary_members.height() <= 96 and summary_bar.isVisible() and summary_bar.width() == 8


def test_scheme_removal_uses_named_single_and_counted_multi_actions(app, monkeypatch):
    """单删直呼方案或组名，多删菜单和确认框带数量。"""
    panel = GroupList()
    panel.set_schemes(17, [
        {"name": "Reference", "groups": [{"name": "A", "num": [2]}, {"name": "B", "num": [5]}]},
        {"name": "Other", "groups": []},
    ])
    tree = panel._scheme_tree
    root, other = tree.topLevelItem(0), tree.topLevelItem(1)
    assert root is not None and other is not None
    panel.delete_schemes_requested.connect(lambda *_args: None)
    panel.delete_scheme_groups_requested.connect(lambda *_args: None)
    prompts = []
    monkeypatch.setattr(catalog, "_confirmed_removal", lambda dialog: prompts.append(dialog.text()) or False)
    for language in i18n.LANGUAGES:
        monkeypatch.setattr(i18n, "_language", language)
        for kind, first, second in (("groups", root.child(0), root.child(1)), ("group_scheme", root, other)):
            assert first is not None and second is not None
            tree.setCurrentItem(first, 0, QItemSelectionModel.SelectionFlag.ClearAndSelect)
            menu = panel._scheme_menu()
            assert menu is not None
            menu.actions()[-1].trigger()
            assert prompts[-1] == ui_text(f"{kind}.delete_prompt", name=first.text(0))
            second.setSelected(True)
            menu = panel._scheme_menu()
            assert menu is not None
            title = i18n.ui_count(f"{kind}.delete_many", 2)
            assert menu.actions()[-1].text() == title
            menu.actions()[-1].trigger()
            assert prompts[-1] == f"{title}\n\n{first.text(0)}\n{second.text(0)}"


def test_menu_fields_align_with_combo_labels_and_keep_the_arrow(app):
    """有菜单的颜色和筛选按钮沿用下拉框的标签与箭头位置。"""
    panel = QWidget()
    combo = QComboBox(panel)
    combo.addItem("H")
    color = ColorField()
    filters = _CheckFilterButton("H", "data_preview.empty_filter_samples", "H")
    fields = (combo, color, filters)
    for index, field in enumerate(fields):
        field.setParent(panel)
        field.setGeometry(0, index * 32, 148, 32)
    for button in (color, filters):
        button.setText("H")
    panel.resize(148, 96)
    apply_theme(panel)
    panel.show()
    app.processEvents()

    def ink_box(field: QWidget, left: int, right: int) -> tuple[int, int, int, int]:
        image = field.grab().toImage()
        ratio = image.devicePixelRatio()
        pixels = [(x, y) for y in range(round(5 * ratio), round(25 * ratio))
                  for x in range(round(left * ratio), round(right * ratio))
                  if image.pixelColor(x, y).lightness() < 145]
        return (min(x for x, _ in pixels), min(y for _, y in pixels),
                max(x for x, _ in pixels), max(y for _, y in pixels))

    expected = (ink_box(combo, 0, 45), ink_box(combo, 125, 145))
    for button in (color, filters):
        assert (ink_box(button, 0, 45), ink_box(button, 125, 145)) == expected


def test_filter_checklist_keeps_selection_separate_from_checks(app, monkeypatch):
    """行多选、区间勾选、空格及右键都按各自的操作目标更新。"""
    from plotlib_gui.theme.item_badge import BadgeLabel

    field = _CheckFilterButton("All", "data_preview.filter_none_channels", "Channels")
    apply_theme(field)
    choices = {channel: BadgeLabel(f"c{channel}", "Voltage (V)" if channel != 12 else "")
               for channel in (0, 1, 3, 10, 12)}
    field.set_options(choices)
    field.set_selected([])
    field.show()
    menu = field.menu()
    assert menu is not None
    menu.popup(field.mapToGlobal(QPoint(0, field.height())))
    app.processEvents()
    view = field._list
    viewport = view.viewport()
    assert view.item(3).text() == "c10 · Voltage (V)" and view.item(4).text() == "c12"
    assert view.item(3).data(Qt.ItemDataRole.AccessibleTextRole) == "c10 · Voltage (V)"
    assert view.item(4).toolTip() == plain_tooltip("c12")
    changes = []
    field.selection_changed.connect(lambda: changes.append(field.selected()))

    def rows() -> list[int]:
        return sorted(view.row(item) for item in view.selectedItems())

    def click(row, modifiers=Qt.KeyboardModifier.NoModifier, *, check=False):
        pos = (view.check_rect(view.model().index(row, 0)).center() if check
               else view.visualItemRect(view.item(row)).center())
        QTest.mouseClick(viewport, Qt.MouseButton.LeftButton, modifiers, pos)

    click(0)
    click(2, Qt.KeyboardModifier.ControlModifier)
    assert rows() == [0, 2] and changes == []
    click(2, check=True)
    assert rows() == [0, 2] and changes == [{0, 3}]
    click(4, Qt.KeyboardModifier.ShiftModifier, check=True)
    assert rows() == [2, 3, 4] and changes[-1] == {0, 3, 10, 12}
    QTest.keyClick(view, Qt.Key.Key_Space)
    assert changes[-1] == {0} and rows() == [2, 3, 4]
    QTest.keyClick(view, Qt.Key.Key_Space)
    assert changes[-1] == {0, 3, 10, 12} and len(changes) == 4

    click(0)
    click(2, Qt.KeyboardModifier.ShiftModifier)
    assert rows() == [0, 1, 2]
    QTest.keyClick(view, Qt.Key.Key_Down, Qt.KeyboardModifier.ShiftModifier)
    assert rows() == [0, 1, 2, 3]
    QTest.keyClick(view, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    assert rows() == [0, 1, 2, 3, 4] and len(changes) == 4

    click(1)
    click(3, Qt.KeyboardModifier.ControlModifier)
    menus: list[QMenu] = []

    class MenuProbe(QMenu):
        def exec(self, *args, **kwargs) -> QAction:
            menus.append(self)
            return self.actions()[0]

    monkeypatch.setattr(data_views, "QMenu", MenuProbe)
    position = view.visualItemRect(view.item(1)).center()
    QTest.mouseClick(viewport, Qt.MouseButton.RightButton, pos=position)
    if not menus:
        QApplication.sendEvent(viewport, QContextMenuEvent(
            QContextMenuEvent.Reason.Mouse, position, viewport.mapToGlobal(position),
        ))
    assert rows() == [1, 3] and len(menus) == 1
    actions = menus[0].actions()
    assert [action.text() for action in actions] == [
        ui_text(key, count=2) for key in (
            "reorder.check_selected.other", "reorder.uncheck_selected.other", "reorder.check_only_selected.other",
        )
    ]
    actions[0].trigger()
    assert changes[-1] == {0, 1, 3, 10, 12}
    actions[1].trigger()
    assert changes[-1] == {0, 3, 12}
    actions[2].trigger()
    assert changes[-1] == {1, 10}
    assert len(changes) == 7 and menu.isVisible()
    click(0)
    click(1, Qt.KeyboardModifier.ControlModifier)
    QTest.keyClick(view, Qt.Key.Key_Space)
    assert changes[-1] == {0, 1, 10} and len(changes) == 8
    menu.close()


def test_filter_checkbox_range_follows_navigation(app):
    """正文和方向键移动后，Shift 点击复选框从新的当前行扩选。"""
    from plotlib_gui.theme.item_badge import BadgeLabel

    field = _CheckFilterButton("All", "data_preview.filter_none_channels", "Channels")
    apply_theme(field)
    field.set_options({row: BadgeLabel(f"c{row}", "Voltage (V)") for row in range(7)})
    field.set_selected([])
    field.show()
    menu = field.menu()
    assert menu is not None
    menu.popup(field.mapToGlobal(QPoint(0, field.height())))
    app.processEvents()
    view = field._list

    def click(row: int, *, check: bool = False, shift: bool = False):
        index = view.model().index(row, 0)
        rect = view.check_rect(index) if check else view.visualRect(index)
        modifiers = Qt.KeyboardModifier.ShiftModifier if shift else Qt.KeyboardModifier.NoModifier
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, modifiers, rect.center())

    click(0)
    click(3, check=True, shift=True)
    assert field.selected() == {0, 1, 2, 3}
    field.set_selected([])
    click(6, check=True)
    click(0)
    click(2, check=True, shift=True)
    assert field.selected() == {0, 1, 2, 6}
    field.set_selected([])
    click(0)
    QTest.keyClick(view, Qt.Key.Key_Down)
    click(3, check=True, shift=True)
    assert field.selected() == {1, 2, 3}
    menu.close()


def test_data_preview_multiselect_keeps_source_ids_and_resets_per_dataset(app):
    """筛选只改变可见列，点击与键盘可连续勾选，回填不误选新项。"""
    dialog = DataPreview()
    apply_theme(dialog)
    assert not dialog._sample.isEnabled() and not dialog._channel.isEnabled()
    columns: list[PreviewColumnItem] = [
        {"sample": sample, "channel": channel, "title": f"{sample} / {channel}",
         "sample_name": "Long specimen name with <&>" if sample != 29 else "", "unit": "Hz" if channel == 4 else ""}
        for sample in (2, 9, 29) for channel in (4, 8, 17)
    ]
    dialog.set_dataset(1)
    dialog.set_columns(columns)
    dialog.set_source(30, lambda row, sample, channel: row + 100 * sample + channel)
    dialog.show()
    app.processEvents()
    table = dialog.findChild(QTableView, "dataPreviewTable")
    assert table is not None and table.horizontalHeader().height() == 52
    model = table.model()
    assert model is not None and model.columnCount() == 9
    tooltip = QTextDocument()
    tooltip.setHtml(model.headerData(0, Qt.Orientation.Horizontal, Qt.ItemDataRole.ToolTipRole))
    assert "Long specimen name with <&>" in tooltip.toPlainText() and "Hz" in tooltip.toPlainText()
    tooltip.setHtml(model.headerData(8, Qt.Orientation.Horizontal, Qt.ItemDataRole.ToolTipRole))
    assert tooltip.toPlainText() == (ui_text("common.sample_no", sample=29) + "\n" + ui_text("common.channel_no", channel=17))
    table.horizontalHeader().resizeSection(0, 98)
    assert table.horizontalHeader().sectionSize(0) == 98

    dialog._sample.set_selected([2, 29])
    dialog._channel.set_selected([4, 17])
    assert [model.data(model.index(3, col)) for col in range(model.columnCount())] == ["207", "220", "2907", "2920"]
    dialog.set_columns(columns[3:] + [{"sample": 80, "channel": 4, "title": "new"}])
    assert dialog._sample.selected() == {29}
    assert dialog._channel.selected() == {4, 17}

    menu = dialog._sample.menu()
    assert menu is not None
    menu.popup(dialog._sample.mapToGlobal(QPoint(0, dialog._sample.height())))
    app.processEvents()
    items = menu.findChild(QListWidget)
    assert items is not None and menu.isVisible()
    buttons = {b.text(): b for b in menu.findChildren(QPushButton)}
    buttons[ui_text("reorder.clear")].click()
    assert dialog._content.currentWidget() is dialog._empty and menu.isVisible()
    first = items.item(0)
    assert first is not None
    QTest.mouseClick(items.viewport(), Qt.MouseButton.LeftButton, pos=items.visualItemRect(first).center())
    assert dialog._sample.selected() == set()
    QTest.mouseDClick(items.viewport(), Qt.MouseButton.LeftButton, pos=items.visualItemRect(first).center())
    assert dialog._sample.selected() == {9} and menu.isVisible()
    QTest.mouseDClick(items.viewport(), Qt.MouseButton.LeftButton, pos=items.visualItemRect(first).center())
    assert dialog._sample.selected() == set() and menu.isVisible()
    QTest.mouseDClick(items.viewport(), Qt.MouseButton.LeftButton, pos=items.visualItemRect(first).center())
    items.setCurrentRow(1)
    QTest.keyClick(items, Qt.Key.Key_Space)
    assert dialog._sample.selected() == {9, 29} and menu.isVisible()
    buttons[ui_text("reorder.invert")].click()
    assert dialog._sample.selected() == {80}
    buttons[ui_text("reorder.select_all")].click()
    assert dialog._sample.selected() == {9, 29, 80}
    QTest.keyClick(items, Qt.Key.Key_Escape)
    assert not menu.isVisible()

    dialog.set_columns([*columns[3:], {"sample": 80, "channel": 4, "title": "new"},
                        {"sample": 91, "channel": 4, "title": "newer"}])
    assert dialog._sample.selected() == {9, 29, 80, 91}

    dialog.set_dataset(3)
    dialog.set_columns(columns)
    dialog.set_source(30, lambda row, sample, channel: row + 100 * sample + channel)
    assert dialog._sample.selected() == {2, 9, 29} and dialog._channel.selected() == {4, 8, 17}
    assert model.columnCount() == 9
    dialog._channel.set_selected([8])
    dialog.set_selected_samples([29, 2, 999])
    assert [model.data(model.index(3, col)) for col in range(model.columnCount())] == [
        "207", "211", "220", "2907", "2911", "2920",
    ]


def test_numeric_preview_header_draws_badges_and_two_lines_for_result_columns(app):
    """蓝线叠在共用灰色表头网格上，样品切换保留竖分隔线。"""
    table = data_views.NumericPreviewTable()
    try:
        columns: list[ComputePreviewColumnItem] = [
            {"sample": 9, "sample_name": "Run 9", "title": "Voltage", "channel": 1234, "is_result": False},
            {"sample": 9, "sample_name": "Run 9", "title": "Voltage squared", "channel": 2,
             "unit": "Voltage squared (V²)", "is_result": True},
            {"sample": 11, "sample_name": "Run 11", "title": "Voltage squared", "channel": 2,
             "unit": "Voltage squared (V²)", "is_result": True},
            {"sample": 12, "sample_name": "Run 12", "title": "Voltage", "channel": 1, "is_result": False},
        ]
        table.replace(1, columns, lambda row, sample, channel: 1)
        header = table.horizontalHeader()
        assert isinstance(header, data_views._PreviewHeader)
        header.resizeSection(0, 1)
        assert header.sectionSize(0) >= 54
        height = header.sizeHint().height()
        top, _ = header._row_heights()
        blue, background, badge = QColor("#1e40af"), QColor("#f1f5f9"), QColor("#e9eff6")
        divider = QColor("#94a3b8")
        grid, bottom_border = QColor("#e5e7eb"), QColor("#cbd5e1")
        inset_at_2x = 2 * 4

        for section in range(len(columns)):
            width = header.sectionSize(section)
            image = QImage(width * 2, height * 2, QImage.Format.Format_ARGB32_Premultiplied)
            image.setDevicePixelRatio(2)
            image.fill(Qt.GlobalColor.transparent)
            with QPainter(image) as painter:
                header.paintSection(painter, QRect(0, 0, width, height), section)
            assert image.pixelColor(2 * 9, 2 * (top + 6)) == badge
            new_sample = section > 0 and columns[section]["sample"] != columns[section - 1]["sample"]
            assert image.pixelColor(0, 2 * (top + 10)) == (divider if new_sample else background)
            assert image.pixelColor(width, 2 * top) == grid
            assert image.pixelColor(2 * (width - 1), 2 * (top + 10)) == grid
            if not columns[section]["is_result"]:
                assert image.pixelColor(width, 0) == background
                assert image.pixelColor(width, 2 * (height - 1)) == bottom_border
                continue
            for y in (0, 3, 2 * height - 4, 2 * height - 1):
                assert image.pixelColor(inset_at_2x - 1, y) == background
                assert image.pixelColor(inset_at_2x, y) == blue
                assert image.pixelColor(image.width() - inset_at_2x - 1, y) == blue
                assert image.pixelColor(image.width() - inset_at_2x, y) == background
            assert image.pixelColor(inset_at_2x - 1, 2 * (height - 1)) == bottom_border
            assert image.pixelColor(image.width() - inset_at_2x, 2 * (height - 1)) == bottom_border

        model = table.model()
        assert model is not None
        horizontal = Qt.Orientation.Horizontal
        assert model.headerData(0, horizontal, data_views._CHANNEL_LABEL_ROLE) == ""
        assert model.headerData(1, horizontal, data_views._CHANNEL_LABEL_ROLE) == "Voltage squared (V²)"
        tooltip = QTextDocument()
        tooltip.setHtml(model.headerData(1, horizontal, Qt.ItemDataRole.ToolTipRole))
        sample = f"{ui_text('common.sample_no', sample=9)} · Run 9"
        channel = f"{ui_text('common.channel_no', channel=2)} · Voltage squared (V²)"
        assert tooltip.toPlainText() == f"{sample}\n{ui_text('compute.result_column', title=channel)}"
        assert model.headerData(1, horizontal, Qt.ItemDataRole.AccessibleTextRole) == tooltip.toPlainText()
    finally:
        table.close()
        table.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_marked_cell_frame_draws_exposed_edges_and_square_corners_at_two_x():
    """完整或局部轮廓均只沿外露边和外凸角绘制，保留原格底色。"""
    image = QImage(56, 40, QImage.Format.Format_ARGB32_Premultiplied)
    image.setDevicePixelRatio(2)
    base, line, corner = QColor("#f8fafc"), QColor("#93c5fd"), QColor("#1e40af")
    image.fill(base)
    with QPainter(image) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        draw_marked_cell_frame(painter, QRect(2, 2, 24, 16))

    for x, y in ((4, 4), (51, 4), (4, 35), (51, 35), (15, 7), (7, 15)):
        assert image.pixelColor(x, y) == corner
    for x, y in ((16, 4), (16, 5), (4, 16), (51, 16), (16, 35)):
        assert image.pixelColor(x, y) == line
    for x, y in ((3, 4), (8, 8), (16, 6), (6, 16), (27, 19)):
        assert image.pixelColor(x, y) == base

    image.fill(base)
    with QPainter(image) as painter:
        draw_marked_cell_frame(painter, QRect(2, 2, 24, 16), right=False, bottom=False)
    for x, y in ((4, 4), (15, 7), (7, 15)):
        assert image.pixelColor(x, y) == corner
    for x, y in ((16, 4), (51, 4), (4, 16), (4, 35)):
        assert image.pixelColor(x, y) == line
    for x, y in ((51, 6), (51, 16), (6, 35), (16, 35), (51, 35)):
        assert image.pixelColor(x, y) == base

    image.fill(base)
    with QPainter(image) as painter:
        draw_marked_cell_frame(painter, QRect(2, 2, 24, 16), top=False, bottom=False, left=False, right=False)
    assert image.pixelColor(4, 4) == image.pixelColor(51, 35) == base


def test_workspace_catalog_splitter_and_headers(app):
    """目录和绘图区顶栏等高、分隔器可调宽，保留同一个 MDI 容器。"""
    window = MainWindow()
    window.show()
    app.processEvents()
    splitter = window._body_splitter
    assert isinstance(splitter, QSplitter) and splitter.count() == 2
    assert splitter.handleWidth() == 24 and not splitter.childrenCollapsible()
    assert window._catalog_header.height() == window._plot_header.height() == 36
    assert window._catalog_header.mapTo(window, QPoint()).y() == window._plot_header.mapTo(window, QPoint()).y()
    assert window._collapse_catalog.size() == QSize(36, 36)
    assert window._collapse_catalog.geometry().right() == window._catalog_header.rect().right()
    initial = splitter.sizes()[0]
    assert 300 <= initial <= 340
    mdi = window.mdi_area
    handle = splitter.handle(1)
    center = handle.rect().center()
    QTest.mousePress(handle, Qt.MouseButton.LeftButton, pos=center)
    QTest.mouseMove(handle, center + QPoint(120, 0))
    QTest.mouseRelease(handle, Qt.MouseButton.LeftButton, pos=handle.rect().center())
    app.processEvents()
    assert splitter.sizes()[0] > 360 and window.mdi_area is mdi
    window.resize(window.minimumSize())
    app.processEvents()
    assert window._catalog_header.height() == window._plot_header.height()
    assert splitter.sizes()[0] >= window._settings_panel.minimumWidth()
    assert splitter.sizes()[1] >= window._plot_panel.minimumWidth()


def test_catalog_keeps_only_dataset_selection(app):
    """数据集保留唯一选区，组和图形仍可点空白清空。"""
    panel = DataSetList()
    panel.set_datasets([{"id": i, "name": str(i), "parent": None} for i in (1, 2)])
    tree = panel._tree
    panel.resize(260, 400)
    panel.show()
    app.processEvents()
    first, second = panel._items[1], panel._items[2]
    tree.setCurrentItem(first)
    left, ctrl = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier
    viewport = tree.viewport()
    blank = viewport.rect().center()
    row = tree.visualItemRect(first).center()
    QTest.mouseClick(viewport, left, pos=blank)
    assert tree.selectedItems() == [first]
    QTest.mousePress(viewport, left, pos=blank)
    QTest.mouseMove(viewport, row)
    QTest.mouseRelease(viewport, left, pos=row)
    assert tree.selectedItems() == [first]
    QTest.mouseClick(viewport, left, ctrl, row)
    assert tree.selectedItems() == [first]
    QTest.keyClick(tree, Qt.Key.Key_Space, ctrl)
    assert tree.selectedItems() == [first]
    other = tree.visualItemRect(second).center()
    QTest.mouseClick(viewport, left, ctrl, other)
    assert tree.selected_in_order() == [first, second]
    QTest.mouseClick(viewport, left, ctrl, other)
    assert tree.selectedItems() == [first]
    panel.reset()
    assert panel.current_id() is None
    window = MainWindow()
    for normal in (window.group_list._scheme_tree, window.result_tree._tree):
        item = catalog.QTreeWidgetItem(normal, ["A"])
        normal.setCurrentItem(item)
        assert normal.selectedItems()
        QTest.mouseClick(normal.viewport(), left, pos=normal.viewport().rect().bottomRight())
        assert not normal.selectedItems()


def test_group_dataset_heading_and_empty_state(app):
    """名称随目录切换和改名刷新，长文件名不撑宽目录。"""
    panel = GroupList()
    panel.resize(240, 420)
    panel.show()
    name = "long-" * 30 + ".csv"
    panel.set_schemes(1, [], name)
    app.processEvents()
    heading = panel._dataset_name
    assert heading.isVisible() and heading.text().endswith("…")
    assert name in heading.toolTip() and name in panel._empty.text()
    assert panel.width() == 240
    panel.set_schemes(1, [{"name": "A", "groups": []}], "changed.csv")
    assert heading.text() == "changed.csv"
    panel.set_schemes(2, [], "new.csv")
    assert heading.text() == "new.csv" and "new.csv" in panel._empty.text()
    panel.reset()
    assert heading.isHidden() and not heading.text() and not heading.toolTip()
    panel.set_schemes(1, [])
    assert heading.isHidden() and panel._empty.text() == ui_text("group_scheme.empty")


def test_project_actions_and_recent_paths(app, monkeypatch, tmp_path):
    """快捷键和最近工程共用既有信号。取消文件选择不产生打开或保存请求。"""
    window = MainWindow()
    window.show()
    window.activateWindow()
    app.processEvents()
    opened, saved, created = [], [], []
    window.open_project_requested.connect(opened.append)
    window.save_project_requested.connect(saved.append)
    window.new_project_requested.connect(lambda: created.append(True))
    paths = [tmp_path / "A" / "test.plb", tmp_path / "B" / "test.plb", tmp_path / "R&D.plb"]
    window.set_recent_projects(paths)
    recent = window._recent_projects
    assert not recent.isEnabled()
    for key in ("new_project", "open_project", "save_project", "save_project_as"):
        window.set_action_enabled(key, True)
    assert recent.isEnabled()
    first, second, third = recent.actions()
    assert first.text() != second.text() and second.toolTip() == str(paths[1])
    assert third.text() == "R&&D.plb"
    second.trigger()
    window.set_action_enabled("open_project", False)
    assert not recent.isEnabled()
    window.set_action_enabled("open_project", True)
    window.set_recent_projects([])
    assert not recent.isEnabled() and not recent.actions()
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(paths[0]), ""))
    window.set_project("test.plb", False, default_path=paths[1])
    defaults = []
    def choose_save(*args):
        defaults.append(args[2])
        return str(paths[2]), ""
    monkeypatch.setattr(QFileDialog, "getSaveFileName", choose_save)
    ctrl = Qt.KeyboardModifier.ControlModifier
    for key in (Qt.Key.Key_N, Qt.Key.Key_O, Qt.Key.Key_S):
        QTest.keyClick(window, key, ctrl)
    QTest.keyClick(window, Qt.Key.Key_S, ctrl | Qt.KeyboardModifier.ShiftModifier)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: ("", ""))
    assert defaults == [str(paths[1])]
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: ("", ""))
    window._actions["open_project"].trigger()
    window._actions["save_project_as"].trigger()
    assert created == [True] and opened == [str(paths[1]), str(paths[0])]
    assert saved == [None, str(paths[2])]


@pytest.mark.parametrize("language", ["zh-CN", "en"])
def test_project_title_and_close_choices(app, monkeypatch, language):
    """未保存和部分恢复可同时显示，取消或关闭询问均不隐式保存。"""
    monkeypatch.setattr(i18n, "_language", language)
    window = MainWindow()
    assert window.windowTitle() == ui_text("workspace.untitled_project") + " — PlotLib"
    window.set_project("demo.plb", True, partial=True)
    assert window.windowTitle() == "demo.plb * · " + ui_text("workspace.project_partial") + " — PlotLib"
    window.set_project("copy.plb", False)
    assert window.windowTitle() == "copy.plb — PlotLib"
    for choice in ("save", "discard", "cancel", "escape", "close"):
        def respond(box):
            box.show()
            app.processEvents()
            for button in box.buttons():
                assert button.width() >= button.fontMetrics().horizontalAdvance(button.text()) + 28
            assert box.defaultButton().text() == ui_text("workspace.project_save")
            assert box.escapeButton().text() == ui_text("common.cancel")
            if choice == "close":
                box.close()
            elif choice == "escape":
                QTest.keyClick(box, Qt.Key.Key_Escape)
            else:
                role = {"save": "primary", "discard": "danger", "cancel": "neutral"}[choice]
                next(button for button in box.buttons() if button.property("variant") == role).click()
            return 0

        monkeypatch.setattr(QMessageBox, "exec", respond)
        expected = "cancel" if choice in ("escape", "close") else choice
        assert window.confirm_project_close(None) == expected


def test_project_reset_drops_reused_catalog_identities(app):
    """重新打开编号相同的对象时，不能恢复上一个工程的选区、折叠状态或成员摘要。"""
    window = MainWindow()
    datasets, groups, results = window.dataset_list, window.group_list, window.result_tree

    def populate():
        datasets.set_datasets([{"id": 1, "name": "Data", "parent": None}])
        groups.set_schemes(1, [{"name": "A", "groups": [{"name": "Pair", "num": [0]}]}])
        results.set_results([{"id": 1, "title": "Plot", "dataset": 1, "figures": [
            {"key": "all", "title": "All pages", "window_state": "visible", "active": True},
        ]}])

    populate()
    trees = (datasets._tree, groups._scheme_tree, results._tree)
    for tree in trees:
        root = tree.topLevelItem(0)
        assert root is not None
        tree.setCurrentItem(root.child(0) if tree is groups._scheme_tree else root)
        root.setExpanded(False)
    assert groups._summary_members.count() == 1
    window.set_catalog_visible(False)
    for panel in (datasets, groups, results):
        panel.reset()
    assert not results._window_statuses and datasets.current_id() is None and groups.current_scheme() is None
    assert not groups._summary_members.count() and groups._summary.isHidden()
    populate()
    assert not window._actions["show_catalog"].isChecked()
    for tree in trees:
        assert not tree.selectedItems() and tree.currentItem() is None
        root = tree.topLevelItem(0)
        assert root is not None and root.isExpanded()
        assert tree.verticalScrollBar().value() == 0


def test_workspace_catalog_tabs_and_counts(app, monkeypatch):
    """通栏三等分页签按真实目录条目计数，英文多位数在最窄分区也完整显示。"""
    monkeypatch.setattr(i18n, "_language", "en")
    window = MainWindow()
    window.show()
    app.processEvents()
    tabs = window.catalog_tabs
    bar = tabs.tabBar()
    assert [tabs.tabText(i) for i in range(3)] == ["Dataset", "Groups", "Figures"]

    datasets: list[DatasetItem] = [{"id": number, "name": f"Dataset {number}", "parent": None if number == 1 else 1}
                                   for number in range(1, 106)]
    window.dataset_list.set_datasets(datasets)
    window.group_list.set_schemes(1, [{"name": "A", "groups": [{"name": str(i), "num": [0]} for i in range(12)]},
                                      {"name": "B", "groups": [{"name": "Other", "num": [0]}]}])
    results: list[ResultItem] = [{"id": 1, "title": "Plot", "dataset": 1, "figures": [
        {"key": "all", "title": "All pages", "window_state": "visible", "active": True},
        *[{"key": i, "title": str(i), "window_state": "closed", "active": False} for i in range(12)],
    ]}]
    window.result_tree.set_results(results)
    assert [tabs.tabText(i) for i in range(3)] == ["Dataset 105", "Groups 13", "Figures 13"]
    for width in (window._settings_panel.minimumWidth(), 470):
        window._body_splitter.setSizes([width, sum(window._body_splitter.sizes()) - width])
        app.processEvents()
        widths = [bar.tabRect(i).width() for i in range(3)]
        assert max(widths) - min(widths) <= 1
        assert sum(widths) == bar.width() == tabs.contentsRect().width()
        assert bar.tabRect(0).width() >= bar.fontMetrics().horizontalAdvance(tabs.tabText(0)) + 8
    window.group_list.set_schemes(2, [])
    window.result_tree.set_results([])
    window.dataset_list.set_datasets([])
    assert [tabs.tabText(i) for i in range(3)] == ["Dataset", "Groups", "Figures"]


def test_workspace_catalog_fold_and_group_entry(app):
    """三个折叠入口共享状态、宽度和图窗，分组入口按需要展开目录。"""
    window = MainWindow()
    window.resize(1460, 800)
    window.show()
    app.processEvents()
    splitter = window._body_splitter
    action = window._actions["show_catalog"]
    assert action.isCheckable() and action.isChecked()
    assert not window._expand_catalog.isVisible()
    window._collapse_catalog.click()
    app.processEvents()
    assert window._settings_panel.isHidden() and splitter.handle(1).isHidden()
    assert splitter.sizes()[0] == 0 and window._plot_panel.width() == splitter.contentsRect().width()
    assert not action.isChecked() and window._expand_catalog.isVisible()
    dock = window._catalog_dock
    assert dock.isVisible() and dock.width() == dock.minimumWidth() == dock.maximumWidth()
    assert window._expand_catalog.size() == QSize(24, 36)
    assert window._expand_catalog.mapTo(window, QPoint()).y() == window._plot_header.mapTo(window, QPoint()).y()
    assert dock.mapTo(window, QPoint()).x() + dock.width() + 12 == window._plot_panel.mapTo(window, QPoint()).x()
    assert dock.height() == window._plot_panel.height()
    window._actions["manage_groups"].trigger()
    assert not window._settings_panel.isHidden() and window.catalog_tabs.currentWidget() is window._dataset_page

    window.dataset_list.set_datasets([{"id": 7, "name": "A", "parent": None}, {"id": 9, "name": "B", "parent": 7}])
    window.dataset_list.set_current(7)
    window.group_list.set_schemes(7, [{"name": "Reference", "groups": [{"name": "First", "num": [0]}]}])
    window.catalog_tabs.setCurrentWidget(window.group_list)
    window.group_list.select_scheme("Reference")
    root = window.group_list._scheme_tree.topLevelItem(0)
    assert root is not None
    root.setExpanded(False)
    subwindow = window.mdi_area.addSubWindow(QWidget())
    subwindow.show()
    splitter.setSizes([480, 900])
    app.processEvents()
    remembered = splitter.sizes()[0]
    QTest.keyClick(window, Qt.Key.Key_B, Qt.KeyboardModifier.ControlModifier)
    app.processEvents()
    assert window._settings_panel.isHidden() and not action.isChecked()
    window._expand_catalog.click()
    app.processEvents()
    assert abs(splitter.sizes()[0] - remembered) <= 2
    assert window.catalog_tabs.currentWidget() is window.group_list and not root.isExpanded()
    assert window.group_list._scheme_tree.currentItem() is root and window.dataset_list.current_id() == 7
    assert window.mdi_area.subWindowList() == [subwindow] and subwindow.isVisible()
    assert action.isChecked() and not window._expand_catalog.isVisible()
    assert dock.isHidden()

    window.catalog_tabs.setCurrentWidget(window.result_tree)
    opened = []
    window.group_list.new_group_in_scheme_requested.connect(lambda *args: opened.append(args))
    action.trigger()
    assert window._settings_panel.isHidden()
    window._actions["new_group"].trigger()
    assert not window._settings_panel.isHidden() and window.catalog_tabs.currentWidget() is window.group_list
    assert opened == [(7, "Reference")]
    window.dataset_list.set_current(None)
    splitter.setSizes([820, 550])
    action.trigger()
    window.resize(window.minimumSize())
    app.processEvents()
    window._actions["new_group"].trigger()
    app.processEvents()
    assert window.catalog_tabs.currentWidget() is window._dataset_page and len(opened) == 1
    assert splitter.sizes()[1] >= window._plot_panel.minimumWidth() and splitter.sizes()[0] < 820


def test_workspace_catalog_pin_feedback(app, monkeypatch):
    """中英文停靠列自适应标题，悬停及键盘按下均反白图钉。"""
    widths = []
    for language in ("zh-CN", "en"):
        monkeypatch.setattr(i18n, "_language", language)
        window = MainWindow()
        window.resize(window.minimumSize())
        window.show()
        app.processEvents()
        for folded in (False, True):
            window.set_catalog_visible(not folded)
            app.processEvents()
            button = window._expand_catalog if folded else window._collapse_catalog
            assert button.iconSize() == QSize(15, 15)
            QTest.mouseMove(window._plot_header, window._plot_header.rect().center())
            app.processEvents()

            def colors():
                image = window.grab(QRect(button.mapTo(window, QPoint()), button.size())).toImage()
                return {image.pixelColor(x, y).name() for x in range(image.width()) for y in range(image.height())}

            assert {"#475569", "#f1f5f9"} <= colors()
            assert "#3b82f6" not in colors()
            QTest.mouseMove(button, button.rect().center())
            app.processEvents()
            assert {"#1e40af", "#ffffff"} <= colors()
            QTest.mouseMove(window._plot_header, window._plot_header.rect().center())
            window.mdi_area.setFocus()
            for _ in range(30):
                QTest.keyClick(window, Qt.Key.Key_Tab)
                if button.hasFocus():
                    break
            assert button.hasFocus()
            button.setDown(True)
            app.processEvents()
            assert {"#1e40af", "#ffffff", "#3b82f6"} <= colors()
            button.setDown(False)
            QTest.mouseClick(button, Qt.MouseButton.LeftButton)
            app.processEvents()
            assert window._settings_panel.isHidden() == (not folded)
            button = window._collapse_catalog if folded else window._expand_catalog
            QTest.mouseMove(window._plot_header, window._plot_header.rect().center())
            app.processEvents()
            assert "#3b82f6" not in colors()
        widths.append(window._catalog_dock.width())
        assert window._plot_panel.width() >= window._plot_panel.minimumWidth()
        window.close()
        window.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert widths[0] < widths[1]


def test_workspace_shortcuts_fit_and_share_menu_state(app):
    """核对快捷栏、共享菜单状态及分组管理入口的跳转。"""
    window = MainWindow()
    window.resize(window.minimumSize())
    window.show()
    app.processEvents()

    toolbar = window.quick_toolbar
    assert toolbar.height() == window.catalog_tabs.tabBar().height()
    ordered = toolbar.actions()
    assert [index for index, action in enumerate(ordered) if action.isSeparator()] == [3, 7]
    actions = [action for action in ordered if not action.isSeparator()]
    assert actions == [window._actions[name] for name in (
        "import_data", "data_preview", "new_group", "compute_normalize", "compute_smooth", "compute_formula",
        "plot_line", "plot_scatter", "plot_bar",
    )]
    for action in actions:
        button = toolbar.widgetForAction(action)
        assert isinstance(button, QToolButton)
        assert button.isVisible()
        assert toolbar.rect().contains(button.geometry())
        assert button.height() >= button.minimumSizeHint().height()
    formula_button = toolbar.widgetForAction(window._actions["compute_formula"])
    assert isinstance(formula_button, QToolButton) and formula_button.text() == ui_text("workspace.compute_formula_shortcut")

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

    manage = window._actions["manage_groups"]
    new_group = window._actions["new_group"]
    window.catalog_tabs.setCurrentWidget(window.result_tree)
    new_group.trigger()
    assert window.catalog_tabs.currentWidget() is window._dataset_page
    window.dataset_list.set_datasets([{"id": 7, "name": "Runs", "parent": None}])
    window.dataset_list.set_current(7)
    manage.trigger()
    assert window.catalog_tabs.currentWidget() is window.group_list
    assert window.dataset_list.current_id() == 7
    group_button = toolbar.widgetForAction(new_group)
    assert isinstance(group_button, QToolButton)
    assert group_button.defaultAction() is new_group


def test_analysis_actions_fit_and_emit_their_calculation(app, monkeypatch):
    """分析菜单与三个一级快捷按钮按所选入口发出页签或算子，英文紧凑窗也完整显示。"""
    monkeypatch.setattr(i18n, "_language", "en")
    window = MainWindow()
    window.resize(window.minimumSize())
    window.show()
    app.processEvents()
    menus = window.menuBar().actions()
    assert [item.text() for item in menus] == ["File", "Data", "Groups", "Analysis", "Plot", "View"]
    analysis = menus[3].menu()
    data, formula = window._actions["compute_data"], window._actions["compute_formula"]
    onset = window._actions["onset"]
    among, group = window._actions["compute_among"], window._actions["compute_group"]
    peaks = window._actions["peaks"]
    advanced = window._actions["compute_advanced"]
    assert isinstance(analysis, QMenu) and analysis.actions() == [data, formula, among, group, advanced, onset, peaks]
    assert i18n.current_language() == "en" and peaks.text() == "Peak analysis…"
    assert not peaks.isEnabled() and peaks not in window.quick_toolbar.actions()
    launches = []
    window.peaks_requested.connect(lambda: launches.append(True))
    window.set_action_enabled("peaks", True)
    peaks.trigger()
    assert launches == [True]
    combined: list[str] = []
    window.combine_requested.connect(combined.append)
    for mode, action in (("among", among), ("group", group), ("advanced", advanced)):
        assert not action.isEnabled() and action not in window.quick_toolbar.actions()
        window.set_action_enabled(f"compute_{mode}", True)
        action.trigger()
    assert combined == ["among", "group", "advanced"]
    assert formula.text() == "Formula…"
    for action in window.quick_toolbar.actions():
        button = window.quick_toolbar.widgetForAction(action)
        assert button is not None and button.isVisible() and window.quick_toolbar.rect().contains(button.geometry())

    requested: list[str] = []
    formulas: list[str] = []
    onsets: list[bool] = []
    window.compute_operation_requested.connect(requested.append)
    window.compute_requested.connect(formulas.append)
    window.onset_requested.connect(lambda: onsets.append(True))
    assert not data.isEnabled()
    assert not onset.isEnabled() and onset not in window.quick_toolbar.actions()
    for name, text in (("compute_normalize", "Normalize…"), ("compute_smooth", "Smooth…"),
                       ("compute_formula", "Formula…")):
        action = window._actions[name]
        button = window.quick_toolbar.widgetForAction(action)
        assert isinstance(button, QToolButton) and button.defaultAction() is action
        assert button.isVisible() and window.quick_toolbar.rect().contains(button.geometry())
        assert button.text() == text and not button.isEnabled()
        window.set_action_enabled(name, True)
        button.click()
    window.set_action_enabled("compute_data", True)
    data.trigger()
    formula.trigger()
    window.set_action_enabled("onset", True)
    onset.trigger()
    assert requested == ["normalize", "smooth"]
    assert formulas == ["formula", "operation", "formula"]
    assert onsets == [True]


def test_filter_form_sends_cutoff_shape_for_each_kind(app):
    """带通传有序的一对截止频率，其他类型只传标量。"""
    from plotlib_gui.panels.compute import ComputeDialog

    dialog = ComputeDialog()
    dialog.set_source({"id": 3, "name": "run"}, [{"id": 5, "name": "sample"}],
                      [{"id": 0, "unit": "s"}, {"id": 2, "unit": "V"}])
    dialog.set_operations([{"name": "filter", "needs_x": True, "mode": "append", "parameters": [
        {"name": "kind", "default": "lowpass"}, {"name": "cutoff"}, {"name": "order", "default": 4},
    ]}])
    dialog._x.set_value(0)
    dialog._channels.set_selected([2])
    assert dialog._values() is None
    dialog._filter_cutoff.setText("2.5")
    for kind, cutoff in (("lowpass", 2.5), ("bandpass", [2.5, 8.0]), ("highpass", 2.5)):
        dialog._filter_kind.set_value(kind)
        if kind == "bandpass":
            assert dialog._values() is None
            dialog._filter_cutoff_high.setText("8")
        values = dialog._values()
        assert values is not None and values["step"]["kind"] == "operation"
        assert values["step"]["params"] == {"kind": kind, "cutoff": cutoff, "order": 4}
        assert values["step"]["channels"] == [2]


def test_compute_slice_submits_ranges_point_sources_and_saved_offsets(app):
    """裁行保留端点、源通道及已保存的按样品偏移，未检出的样品有提示。"""
    from plotlib_gui.panels.compute import ComputeDialog
    from plotlib_gui.views import compute_operation_items
    from plotlib_gui.view_types import OffsetBySample, PointSourceItem

    dialog = ComputeDialog()
    dialog.set_source({"id": 3, "name": "run"}, [{"id": 5, "name": "A"}, {"id": 9, "name": "B"}],
                      [{"id": 0, "unit": "s"}, {"id": 2, "unit": "V"}, {"id": 7, "unit": "A"}])
    dialog.set_operations(compute_operation_items())
    dialog.set_operation("slice_x")
    dialog._channels.set_selected([0, 2, 7])
    fields = dialog._slice
    assert dialog._title_mode.isHidden()

    def step():
        values = dialog._values()
        assert values is not None and values["step"]["kind"] == "operation"
        return values["step"]

    assert step()["params"] == {"span": None, "offset": 0.0, "align": True}
    assert step()["x"] == "index"
    dialog._x.set_value(0)
    fields.stop.setText("4")
    fields.start.setText("5")
    assert not dialog._preview_button.isEnabled()
    fields.start.clear()
    fields.mode.set_value("number")
    fields.number.setText("2.5")
    fields.align.setChecked(False)
    assert step()["params"] == {"span": [None, 4.0], "offset": 2.5, "align": False}
    assert step()["channels"] == [2, 7]

    fields.mode.set_value("points")
    assert not fields.dataset.isEnabled() and not fields.channel.isEnabled()
    assert not fields._no_points.isHidden() and fields._no_points.text() == ui_text("compute.slice_no_points")
    assert not dialog._preview_button.isEnabled()
    sources: list[PointSourceItem] = [{"id": 12, "name": "A points", "channels": [2, 7]},
                                     {"id": 18, "name": "B points", "channels": [7]}]
    dialog.set_point_sources(sources)
    assert fields.dataset.isEnabled() and fields.channel.isEnabled()
    assert fields._no_points.isHidden()
    fields.dataset.set_value(18)
    assert step()["params"]["offset"] == {"kind": "points", "dataset": 18, "channel": 7}
    point_values = dialog._values()
    assert point_values is not None
    dialog.set_preview(point_values, {"rows": [], "row_count": 0, "columns": [], "nonfinite": [],
                                      "offsets": [{"id": 5, "name": "A", "value": 2.0}]})
    dialog.set_point_sources(sources)
    assert not dialog._offsets.isHidden() and dialog._create_button.isEnabled()
    dialog.set_point_sources([{**sources[0], "name": "Renamed A points"}, sources[1]])
    assert fields.dataset.itemText(0) == "Renamed A points"
    assert not dialog._offsets.isHidden() and dialog._create_button.isEnabled()
    dialog.set_point_sources([sources[0], {**sources[1], "channels": [2]}])
    assert fields.channel.currentData() == 7 and fields.channel.currentIndex() >= 0
    assert dialog._offsets.isHidden() and not dialog._create_button.isEnabled()
    assert not dialog._preview_button.isEnabled()
    dialog.set_point_sources([{"id": 12, "name": "A points", "channels": [2, 7]}])
    assert not dialog._preview_button.isEnabled()  # 移除候选后保留失效状态，避免悄悄换源。
    assert fields.dataset.isEnabled() and not fields.channel.isEnabled()
    fields.dataset.set_value(12)
    assert fields.channel.isEnabled() and dialog._preview_button.isEnabled()

    snapshot: OffsetBySample = {"kind": "by_sample", "values": [[5, 2.0], [9, None]]}
    with_source: OffsetBySample = {**snapshot, "source": {"kind": "points", "dataset": 18, "channel": 7}}
    for offset in (snapshot, with_source):
        dialog.set_slice_values({"kind": "operation", "name": "slice_x", "channels": [7, 2], "x": 0,
                                 "params": {"span": [0., None], "offset": offset, "align": True}})
        assert step()["channels"] == [2, 7]  # 回填旧草稿后也按通道列表顺序提交。
        assert step()["params"] == {"span": [0., None], "offset": offset, "align": True}
    values = dialog._values()
    assert values is not None
    dialog.set_preview(values, {"rows": [], "row_count": 0, "columns": [], "nonfinite": [],
                                "offsets": [{"id": 5, "name": "A", "value": 2.0}, {"id": 9, "name": "B", "value": None}]})
    assert not dialog._offsets.isHidden()
    assert ui_text("compute.slice_offset_missing") in dialog._offsets.toolTip()
    assert dialog._create_button.isEnabled()
    fields.stop.setText("5")
    assert dialog._offsets.isHidden() and not dialog._create_button.isEnabled()


def test_compute_resample_submits_one_grid_parameter_and_saves_draft(app):
    """重采样使用共用的 X，保留范围和网格草稿，只提交当前网格方式的参数。"""
    from plotlib_gui.panels.compute import ComputeDialog
    from plotlib_gui.views import compute_operation_items

    dialog = ComputeDialog()
    dialog.set_source({"id": 3, "name": "run"}, [{"id": 5, "name": "A"}],
                      [{"id": 2, "unit": "s"}, {"id": 7, "unit": "V"}])
    dialog.set_operations(compute_operation_items())
    dialog.set_operation("resample")
    dialog._channels.set_selected([2, 7])
    values = dialog._values()
    assert values is not None and values["step"]["kind"] == "operation"
    assert values["step"] == {"kind": "operation", "name": "resample", "channels": [2, 7], "x": "index",
                              "params": {"span": None, "method": "linear", "step": None, "n": None}}
    assert values["title"] is None and dialog._title_mode.isHidden()

    fields = dialog._resample_fields
    dialog._x.set_value(2)
    fields.method.set_value("bin")
    fields.span.stop.setText("3")
    fields.mode.set_value("step")
    fields.step.setText("0")
    assert not dialog._preview_button.isEnabled()
    fields.step.setText("0.25")
    values = dialog._values()
    assert values is not None and values["step"]["kind"] == "operation"
    assert values["step"]["channels"] == [7] and values["step"]["x"] == 2
    assert values["step"]["params"] == {"span": [None, 3.0], "method": "bin", "step": 0.25, "n": None}

    fields.mode.set_value("n")
    fields.n.setText("1")
    assert not dialog._preview_button.isEnabled()
    fields.n.setText("8")
    fields.span.start.setText("4")
    assert not dialog._preview_button.isEnabled()
    fields.span.start.clear()
    values = dialog._values()
    assert values is not None and values["step"]["kind"] == "operation"
    assert values["step"]["params"] == {"span": [None, 3.0], "method": "bin", "step": None, "n": 8}

    dialog.set_preview(values, {"columns": [], "rows": [], "row_count": 0, "nonfinite": []})
    assert dialog._create_button.isEnabled()
    fields.mode.set_value("step")
    assert fields.step.number() == 0.25 and not dialog._create_button.isEnabled()


def test_compute_preview_reports_resampled_source_channels(app):
    """重采样提示按样品汇总，保留源通道号，改草稿后失效。"""
    from plotlib_gui.panels.compute import ComputeDialog
    from plotlib_gui.view_types import ComputePreviewValues

    dialog = ComputeDialog()
    dialog.set_source({"id": 3, "name": "run"}, [{"id": 5, "name": "A & B"}, {"id": 9, "name": "C"}],
                      [{"id": 2, "unit": "V"}, {"id": 7, "unit": "A"}])
    dialog.set_operations([{"name": "filter", "needs_x": True, "mode": "append", "parameters": [
        {"name": "kind", "default": "lowpass"}, {"name": "cutoff"}, {"name": "order", "default": 4},
    ]}])
    dialog._channels.set_selected([2, 7])
    dialog._filter_cutoff.setText("0.1")
    values = dialog._values()
    assert values is not None
    preview: ComputePreviewValues = {
        "columns": [{"sample": 5, "channel": 2, "title": "V", "is_result": False}],
        "rows": [[0.0]], "row_count": 1, "nonfinite": [{"id": 9, "name": "C", "rows": 1}],
        "resampled": [{"id": 5, "name": "A & B", "channels": [2, 7]}, {"id": 9, "name": "C", "channels": [7]}],
    }
    dialog.set_preview(values, preview)
    assert not dialog._resampled.isHidden() and not dialog._nonfinite.isHidden()
    assert dialog._resampled.text() == ui_text("compute.resampled", samples=2, channels=3)
    assert dialog._resampled.toolTip() == plain_tooltip("5 · A & B · c2, c7\n9 · C · c7")
    dialog._result_preview.sample.set_selected([5])
    assert not dialog._resampled.isHidden()

    dialog.set_preview(values, {**preview, "resampled": []})
    assert dialog._resampled.isHidden()
    dialog.set_preview(values, preview)
    dialog._filter_cutoff.setText("0.2")
    dialog.set_preview(values, preview)
    assert dialog._resampled.isHidden()


def test_compute_preview_distinguishes_input_gaps_from_nonfinite_results(app):
    """按样品和源通道提示输入缺测，结果筛选保留整次试算的统计。"""
    from plotlib_gui.panels.compute import ComputeDialog
    from plotlib_gui.view_types import ComputePreviewValues

    dialog = ComputeDialog()
    dialog.set_source({"id": 3, "name": "run"}, [{"id": 5, "name": "A & B"}, {"id": 9, "name": "C"}],
                      [{"id": 2, "unit": "V"}, {"id": 7, "unit": "A"}])
    dialog.set_operations([{"name": "normalize", "needs_x": False, "mode": "append", "parameters": []}])
    dialog._channels.set_selected([2, 7])
    values = dialog._values()
    assert values is not None
    preview: ComputePreviewValues = {
        "columns": [{"sample": 5, "channel": 2, "title": "V", "is_result": False}],
        "rows": [[0.0]], "row_count": 1, "nonfinite": [{"id": 9, "name": "C", "rows": 1}],
        "gaps": [{"id": 5, "name": "A & B", "channels": [{"channel": 2, "count": 2}, {"channel": 7, "count": 1}]},
                 {"id": 9, "name": "C", "channels": [{"channel": 2, "count": 3}]}],
    }
    dialog.set_preview(values, preview)
    assert not dialog._gaps.isHidden() and not dialog._nonfinite.isHidden()
    assert dialog._gaps.text() == ui_text("compute.input_gaps", samples=2, channels=3)
    c2_first = ui_count("compute.gap_channel", 2, channel="c2")
    c7 = ui_count("compute.gap_channel", 1, channel="c7")
    c2_last = ui_count("compute.gap_channel", 3, channel="c2")
    assert dialog._gaps.toolTip() == plain_tooltip(f"5 · A & B · {c2_first}, {c7}\n9 · C · {c2_last}")
    dialog._result_preview.sample.set_selected([5])
    assert not dialog._gaps.isHidden()
    dialog.set_preview(values, {**preview, "gaps": []})
    assert dialog._gaps.isHidden() and not dialog._nonfinite.isHidden()
    dialog.set_preview(values, preview)
    dialog._channels.set_selected([7])
    dialog.set_preview(values, preview)
    assert dialog._gaps.isHidden()


def test_compute_and_onset_default_to_unchecked_channels_and_row_index(app):
    """单列也要显式勾选，序号进计算和诊断请求但不充当输入列。"""
    from plotlib_gui.panels.compute import ComputeDialog
    from plotlib_gui.panels.onset import OnsetDialog
    from plotlib_gui.view_types import DatasetOption, SampleItem

    source: DatasetOption = {"id": 8, "name": "signal.csv"}
    samples: list[SampleItem] = [{"id": 5, "name": "A"}]
    channels: list[ChannelItem] = [{"id": 0, "unit": "V"}]
    compute = ComputeDialog()
    compute.set_source(source, samples, channels)
    compute.set_operations([{"name": "filter", "needs_x": True, "mode": "append", "parameters": [
        {"name": "kind", "default": "lowpass"}, {"name": "cutoff"}, {"name": "order", "default": 4},
    ]}])
    compute._filter_cutoff.setText("0.1")
    assert compute._x.itemData(0) == "index" and compute._x.currentData() == "index"
    assert compute._filter_hint.text() == ui_text("compute.filter_units_index")
    assert not compute._channels.selected() and not compute._preview_button.isEnabled()
    compute._channels.set_selected([0])
    values = compute._values()
    assert values is not None and values["step"]["kind"] == "operation"
    assert values["step"]["x"] == "index" and values["step"]["channels"] == [0]
    compute.set_preview(values, {"columns": [{"sample": 5, "channel": 0, "title": "V", "is_result": False},
                                              {"sample": 5, "channel": 1, "title": "V", "is_result": True}],
                                 "rows": [[0.0, 0.2]], "row_count": 1, "nonfinite": []})
    assert [column["channel"] for column in compute._result_preview.visible_columns] == [0, 1]
    compute._x.set_value(0)
    assert compute._values() is None and compute._filter_hint.text() == ui_text("compute.filter_units")
    compute._x.set_value("index")
    assert compute._values() == values

    onset = OnsetDialog()
    onset.set_source(source, samples, channels)
    assert onset._x.itemData(0) == "index" and onset._x.currentData() == "index"
    assert onset._length_hint.text() == ui_text("onset.length_index")
    assert not onset._channels.selected() and not onset._preview_button.isEnabled()
    assert onset._diagnosis_values() is None
    onset._channels.set_selected([0])
    onset.set_channels([*channels, {"id": 2, "unit": "A"}])
    assert onset._channels.selected() == {0}
    values = onset._diagnosis_values()
    assert values is not None and values["step"]["kind"] == "operation"
    assert values["step"]["x"] == "index" and values["step"]["channels"] == [0]
    onset.set_diagnosis(values, {
        "algorithm": "integral", "feature_kind": "derivative", "x": [0., 1., 2.], "y": [0., 0., 1.],
        "feature": [0., 0., 1.], "resampled": False, "quiet": None, "level": None, "band": None,
        "detected": 2., "onset": 2.,
    })
    assert ui_text("compute.x_index") in onset._axes_summary.text()
    onset._x.set_value(0)
    assert onset._diagnosis_values() is None
    onset._x.set_value("index")
    assert not onset._channels.selected()
    onset._channels.set_selected([0])
    assert onset._diagnosis_values() == values


def test_onset_dialog_separates_diagnosis_and_batch_scope(app):
    """切换诊断对象保留批量结果，改计算参数时两种预览一同失效。"""
    from plotlib_gui.panels.onset import OnsetDialog
    from plotlib_gui.view_types import ComputeFormValues

    dialog = OnsetDialog()
    dialog.set_source({"id": 8, "name": "run"}, [{"id": 5, "name": "A"}, {"id": 9, "name": "B"}],
                      [{"id": 0, "unit": "s"}, {"id": 2, "unit": "V"}, {"id": 7, "unit": "A"}])
    diagnoses: list[ComputeFormValues] = []
    batches: list[ComputeFormValues] = []
    dialog.diagnosis_requested.connect(diagnoses.append)
    dialog.preview_requested.connect(batches.append)
    dialog._x.set_value(0)
    dialog._channels.set_selected([2, 7])
    dialog._request_diagnosis()
    dialog._preview_button.click()
    assert diagnoses[0]["samples"] == [5] and batches[0]["samples"] is None
    single, batch = diagnoses[0]["step"], batches[0]["step"]
    assert single["kind"] == "operation" and batch["kind"] == "operation"
    assert single["channels"] == [2] and batch["channels"] == [2, 7]
    assert single["params"] == batch["params"] == {
        "algorithm": "integral", "baseline": None, "smooth": None, "window": None, "quiet": 1.0,
        "threshold": 5.0, "locate": "departure",
    }
    dialog.set_preview(batches[0], {"columns": [], "rows": [], "row_count": 0, "nonfinite": []})
    dialog._diagnostic_y.set_value(7)
    dialog._request_diagnosis()
    assert dialog._create_button.isEnabled()
    dialog.set_diagnosis_error(diagnoses[0], {"key": "test", "message": "Outdated", "field": "x"})
    assert dialog._diagnostic_status.text() != "Outdated"
    dialog.set_diagnosis(diagnoses[-1], {
        "algorithm": "integral", "feature_kind": "derivative", "x": [3.0, 2.0, 1.0], "y": [0.0, 0.2, 0.8],
        "feature": [0.0, 0.2, 0.6], "resampled": True, "quiet": [2.5, 3.0], "level": 0.0, "band": [None, 0.25],
        "detected": 1.0, "onset": 2.0,
    })
    assert dialog._chart.feature_axes.get_xlim() == (3.0, 1.0)
    assert len(dialog._chart.signal_axes.patches) == 1
    assert list(dialog._chart.signal_axes.lines[-1].get_xdata()) == [2.0, 2.0]
    assert ui_text("onset.spacing", value="1") in dialog._diagnostic_status.text()
    assert ui_text("onset.resampled") in dialog._diagnostic_status.text()
    dialog._algorithm.set_value("wavelet")
    dialog._request_diagnosis()
    wavelet = diagnoses[-1]["step"]
    assert wavelet["kind"] == "operation" and wavelet["params"] == {
        "algorithm": "wavelet", "baseline": None, "direction": "both", "h": None, "wavelet": "sym4", "levels": 6,
    }
    assert not dialog._create_button.isEnabled()


def test_onset_result_headers_distinguish_row_and_coordinates(app):
    """按序号计算时区分行号和 X，多个输入的结果筛选显示源通道。"""
    from plotlib_gui.panels.onset import OnsetDialog
    from plotlib_gui.theme.item_badge import BADGE_LABEL_ROLE
    from plotlib_gui.view_types import ComputePreviewColumnItem, ComputePreviewValues

    dialog = OnsetDialog()
    dialog.set_source({"id": 8, "name": "run"}, [{"id": 5, "name": "A"}],
                      [{"id": 2, "unit": "V"}, {"id": 7, "unit": "A"}])
    dialog._channels.set_selected([2, 7])
    columns: list[ComputePreviewColumnItem] = [
        {"sample": 5, "channel": channel, "sample_name": "A_index", "title": unit, "unit": unit, "is_result": True}
        for channel, unit in enumerate(("index", "index", "V", "index", "index", "A"))
    ]
    values = dialog._values()
    assert values is not None
    preview: ComputePreviewValues = {"columns": columns, "rows": [[17., 17., 0.5, 23., 23., 0.1]],
                                     "row_count": 1, "nonfinite": []}
    dialog.set_preview(values, preview)
    result = dialog._result
    assert result.sample._items[5].data(BADGE_LABEL_ROLE).text == "5 · A"
    model = result.table.model()
    assert model is not None
    index, x, y = (ui_text(f"onset.result_{part}") for part in ("index", "x", "y"))
    labels = (index, x, f"{y} · V", index, x, f"{y} · A")
    horizontal = Qt.Orientation.Horizontal
    for section, label in enumerate(labels):
        source = ui_text("onset.result_source", channel="c2" if section < 3 else "c7")
        filter_label = result.channel._items[("result", section)].data(BADGE_LABEL_ROLE).name
        assert filter_label == ui_text("compute.result_column", title=f"{source} · {label}")
        header = model.headerData(section, horizontal, Qt.ItemDataRole.AccessibleTextRole)
        assert header.splitlines()[0] == f'{ui_text("common.sample_no", sample=5)} · A'
        assert source in header and label in header
        assert model.headerData(section, horizontal, Qt.ItemDataRole.ToolTipRole) == plain_tooltip(header)
    result.channel.set_selected([("result", 4)])
    assert model.columnCount() == 1
    assert model.data(model.index(0, 0), Qt.ItemDataRole.DisplayRole) == "23"

    # 模拟批量结果改了组序，源通道标签仍应跟随后端给出的对应关系。
    reversed_columns: list[ComputePreviewColumnItem] = [
        {**columns[section], "channel": new_section, "source_channel": 7 if new_section < 3 else 2}
        for new_section, section in enumerate((3, 4, 5, 0, 1, 2))
    ]
    dialog.set_preview(values, {**preview, "columns": reversed_columns, "rows": [[23., 23., 0.1, 17., 17., 0.5]]})
    for section, channel in ((0, "c7"), (3, "c2")):
        source = ui_text("onset.result_source", channel=channel)
        assert source in result.channel._items[("result", section)].data(BADGE_LABEL_ROLE).name
        assert source in model.headerData(section, horizontal, Qt.ItemDataRole.AccessibleTextRole)

    dialog._channels.set_selected([2])
    values = dialog._values()
    assert values is not None
    dialog.set_preview(values, {"columns": columns[:3], "rows": [[float("nan")] * 3], "row_count": 1,
                                "nonfinite": [{"id": 5, "name": "A_index", "rows": 1}]})
    assert result.channel._items[("result", 0)].data(BADGE_LABEL_ROLE).name == ui_text(
        "compute.result_column", title=index,
    )
    assert dialog._result_status.toolTip() == plain_tooltip("5 · A")


def test_onset_focus_balances_space_at_both_ends_in_row_order():
    """局部视窗尽量把起点放在行序的三分之一处，首末点用最小窗口。"""
    from plotlib_gui.panels.onset import _onset_view
    from plotlib_gui.view_types import OnsetDiagnosisValues

    grid = [i / 50 for i in range(3251)]
    diagnosis: OnsetDiagnosisValues = {
        "algorithm": "integral", "feature_kind": "derivative", "x": grid, "y": grid, "feature": grid,
        "resampled": False, "quiet": [0., 0.1], "level": None, "band": None, "detected": None, "onset": None,
    }
    descending: OnsetDiagnosisValues = {**diagnosis, "x": grid[::-1], "quiet": [64.9, 65.]}
    for onset, start, stop in ((0.28, 0., 0.84), (50., 42.5, 65.), (0., 0., 1.3),
                               (65., 64.35, 65.), (0.02, 0., 0.18), (64.98, 64.9, 65.)):
        assert _onset_view({**diagnosis, "onset": onset}) == pytest.approx((start, stop))
        assert _onset_view({**descending, "onset": 65 - onset}) == pytest.approx((65 - stop, 65 - start))

    for count, first_stop, last_start in ((20, 8., 15.), (2, 1., 0.)):
        short_grid = [float(i) for i in range(count)]
        last = short_grid[-1]
        short: OnsetDiagnosisValues = {**diagnosis, "x": short_grid, "quiet": None}
        assert _onset_view({**short, "onset": 0.}) == pytest.approx((0., first_stop))
        assert _onset_view({**short, "onset": last}) == pytest.approx((last_start, last))
        short["x"] = short_grid[::-1]
        assert _onset_view({**short, "onset": last}) == pytest.approx((last - first_stop, last))
        assert _onset_view({**short, "onset": 0.}) == pytest.approx((0., last - last_start))


def test_onset_view_range_keeps_local_scale_and_stays_out_of_calculation(app):
    """每条递减曲线首次检出时聚焦一次，手动范围和全段在调参后保留。"""
    from plotlib_gui.panels.onset import OnsetDialog
    from plotlib_gui.view_types import OnsetDiagnosisValues

    dialog = OnsetDialog()
    dialog.set_source({"id": 8, "name": "relaxation.csv"}, [{"id": 5, "name": "A"}, {"id": 9, "name": "B"}],
                      [{"id": 0, "unit": "s"}, {"id": 2, "unit": "V"}, {"id": 7, "unit": "A"}])
    dialog._x.set_value(0)
    dialog._channels.set_selected([2, 7])
    dialog._timer.stop()
    values = dialog._diagnosis_values()
    assert values is not None
    tail = [65. - i * 0.7 for i in range(77)]
    diagnosis: OnsetDiagnosisValues = {
        "algorithm": "integral", "feature_kind": "derivative", "x": [*tail, 10., 2., 1., 0.],
        "y": [10000., *([500.] * len(tail)), 3., 2., 1.],
        "feature": [300., *([100.] * len(tail)), float("nan"), 0., 0.],
        "resampled": False, "quiet": [1.5, 2.], "level": None, "band": None, "detected": 0., "onset": 1.,
    }
    dialog.set_diagnosis(values, diagnosis)
    signals = []
    dialog.diagnosis_requested.connect(signals.append)
    left, right = dialog._range_fields
    axes = dialog._chart.feature_axes
    assert (left.text(), right.text()) == ("0", "4.25")
    assert axes.get_xlim() == (4.25, 0.)
    assert dialog._chart.signal_axes.get_ylim() == pytest.approx((0.9, 3.1))
    shifted: OnsetDiagnosisValues = {**diagnosis, "onset": 2.}
    dialog.set_diagnosis(values, shifted)
    assert axes.get_xlim() == (4.25, 0.)

    left.setText("0")
    right.setText("2")
    right.editingFinished.emit()
    assert axes.get_xlim() == (2., 0.)
    assert dialog._chart.signal_axes.get_ylim() == pytest.approx((0.9, 3.1))
    assert axes.get_ylim()[0] < 0 < axes.get_ylim()[1] < 1
    assert values == dialog._diagnosis_values() and not signals

    right.setText("-1")
    right.editingFinished.emit()
    assert axes.get_xlim() == (2., 0.)
    assert dialog._range_status.text() == ui_text("onset.range_invalid")
    right.setText("2")
    right.editingFinished.emit()
    dialog._algorithm.set_value("aic")
    updated = dialog._diagnosis_values()
    assert updated is not None
    dialog.set_diagnosis(updated, {**shifted, "algorithm": "aic"})
    assert axes.get_xlim() == (2., 0.)
    dialog._focus_onset.click()
    high, low = axes.get_xlim()
    assert (high, low) == (5.25, 0.)
    dialog._full_range.click()
    assert not left.text() and not right.text() and axes.get_xlim() == (65., 0.)
    assert dialog._chart.signal_axes.get_ylim()[1] > 10000
    dialog.set_diagnosis(updated, {**diagnosis, "algorithm": "aic"})
    assert not left.text() and not right.text() and axes.get_xlim() == (65., 0.)

    left.setText("0")
    right.setText("2")
    right.editingFinished.emit()
    dialog._diagnostic_sample.set_value(9)
    switched = dialog._diagnosis_values()
    assert switched is not None
    dialog.set_diagnosis(switched, {**diagnosis, "algorithm": "aic", "detected": None, "onset": None})
    assert axes.get_xlim() == (65., 0.) and not left.text() and not right.text()
    assert not dialog._focus_onset.isEnabled() and not signals
    dialog.set_diagnosis(switched, {**shifted, "algorithm": "aic"})
    assert (left.text(), right.text()) == ("0", "5.25") and axes.get_xlim() == (5.25, 0.)

    dialog._diagnostic_y.set_value(7)
    switched = dialog._diagnosis_values()
    assert switched is not None
    dialog.set_diagnosis(switched, {**diagnosis, "algorithm": "aic"})
    assert (left.text(), right.text()) == ("0", "4.25") and axes.get_xlim() == (4.25, 0.)


def test_onset_view_range_wheel_uses_current_span_and_sample_spacing(app):
    """滚轮可从自动边界起步，缩窄视窗后步长随之减小，Shift 按单点调节。"""
    from plotlib_gui.panels.onset import OnsetDialog
    from plotlib_gui.view_types import OnsetDiagnosisValues

    dialog = OnsetDialog()
    dialog.set_source({"id": 8, "name": "relaxation.csv"}, [{"id": 5, "name": "A"}],
                      [{"id": 0, "unit": "s"}, {"id": 2, "unit": "V"}])
    dialog._channels.set_selected([2])
    dialog._timer.stop()
    left, right = dialog._range_fields

    def scroll(field, ticks, modifier=Qt.KeyboardModifier.NoModifier):
        wheel = QWheelEvent(QPointF(), QPointF(), QPoint(), QPoint(0, ticks * 120),
                            Qt.MouseButton.NoButton, modifier, Qt.ScrollPhase.NoScrollPhase, False)
        QApplication.sendEvent(field, wheel)

    scroll(left, 1)
    assert not left.text()
    values = dialog._diagnosis_values()
    assert values is not None
    x = [float(i) for i in range(101)]
    y = [*x[:-1], 10000.]
    diagnosis: OnsetDiagnosisValues = {
        "algorithm": "integral", "feature_kind": "derivative", "x": x, "y": y, "feature": y,
        "resampled": False, "quiet": None, "level": None, "band": None, "detected": None, "onset": None,
    }
    dialog.set_diagnosis(values, diagnosis)
    scroll(left, 1)
    assert left.text() == "5" and not right.text()
    scroll(right, -10)
    assert right.text() == "50"
    assert dialog._chart.signal_axes.get_ylim()[1] < 100
    scroll(left, 1)
    assert left.text() == "7"
    scroll(left, 1, Qt.KeyboardModifier.ShiftModifier)
    assert left.text() == "8"
    scroll(right, -50)
    assert right.text() == "9" and dialog._range_status.isHidden()
    dialog.set_diagnosis(values, {**diagnosis, "detected": 20., "onset": 20.})
    assert dialog._chart.feature_axes.get_xlim() == (8., 9.)


def test_onset_source_title_and_error_field_remain_visible_at_compact_size(app):
    """缩放保留来源名称，展开高级参数的诊断错误会滚到对应输入。"""
    from plotlib_gui.panels.onset import OnsetDialog

    dialog = OnsetDialog()
    apply_theme(dialog)
    name = "relaxation.csv"
    dialog.set_source({"id": 8, "name": name}, [{"id": 5, "name": "A"}],
                      [{"id": 0, "unit": "s"}, {"id": 2, "unit": "V"}])
    dialog.show()
    dialog.resize(dialog.minimumSize())
    app.processEvents()
    assert dialog._source.text() == name
    dialog._x.set_value(0)
    dialog._channels.set_selected([2])
    values = dialog._diagnosis_values()
    assert values is not None
    dialog.set_diagnosis_error(values, {"key": "compute.onset_percent", "message": "Invalid quiet share", "field": "quiet"})
    app.processEvents()
    field = dialog._fields["integral"]["quiet"]
    viewport = dialog._settings_scroll.viewport()
    position = field.mapTo(viewport, field.rect().center())
    assert field.isVisible() and viewport.rect().contains(position)


def test_new_group_entries_open_workbench_directly(app):
    """快捷栏直接用当前或首套方案，右键在目标数据集缺方案时只请求草稿。"""
    window = MainWindow()
    window.dataset_list.set_datasets([{"id": 7, "name": "Runs A", "parent": None},
                                      {"id": 9, "name": "Runs B", "parent": None}])
    panel = window.group_list
    schemes: dict[int, list[GroupSchemeItem]] = {
        7: [{"name": "Reference", "groups": []}, {"name": "Experiment", "groups": []}],
        9: [],
    }
    window.dataset_list.current_changed.connect(lambda dataset: panel.set_schemes(dataset, schemes[dataset]))
    window.dataset_list.set_current(7)
    panel.set_schemes(7, schemes[7])
    opened, created = [], []
    panel.new_group_in_scheme_requested.connect(lambda *args: opened.append(args))

    panel.add_scheme_requested.connect(created.append)
    tool = window.quick_toolbar.widgetForAction(window._actions["new_group"])
    assert isinstance(tool, QToolButton)
    window.catalog_tabs.setCurrentWidget(window.result_tree)
    tool.click()
    assert window.catalog_tabs.currentWidget() is window.result_tree
    assert opened == [(7, "Reference")]
    panel.select_scheme("Experiment")
    tool.click()
    assert opened[-1] == (7, "Experiment")

    menu = window.dataset_list._dataset_menu(9)
    next(action for action in menu.actions() if action.text() == ui_text("workspace.new_group_action")).trigger()
    assert window.dataset_list.current_id() == 9 and window.catalog_tabs.currentWidget() is window.result_tree
    assert created == [] and opened[-1] == (9, None)
    assert panel._scheme_tree.topLevelItemCount() == 0
    window._actions["manage_groups"].trigger()
    assert window.catalog_tabs.currentWidget() is panel and len(opened) == 3


def test_status_strip_retains_error_details_until_next_message(app):
    """状态栏详情保留调用栈，并兼容只含摘要的旧调用。"""
    status = StatusStrip()
    divider = status.findChild(QFrame, "statusDivider")
    assert divider is not None and divider.isHidden()
    emitted: list[str] = []
    status.error_details_requested.connect(emitted.append)
    for summary, details in (("旧调用", ""), ("绘图失败", "绘图失败\n\nTraceback\nValueError: 失败 <&>")):
        if details:
            status.show_message(summary, "error", details=details)
        else:
            status.show_message(summary, "error")
        assert not status._details.isHidden()
        assert status.property("level") == "error" and not divider.isHidden()
        status._details.click()
        assert emitted[-1] == (details or summary)
        assert "Traceback" not in status._message.text()
    for level in ("success", "info"):
        status.show_message("错误", "error", details="上次调用栈")
        status.show_message("就绪", level)
        assert status._details.isHidden()
        assert status.property("level") == level and divider.isHidden()
        status._details.click()
        assert len(emitted) == 2
    status.set_busy(True)
    assert not divider.isHidden()
    status.set_summary("")
    assert divider.isHidden()


def test_multiline_tooltips_keep_literal_text():
    """带换行和尖括号的提示在 Qt 中按原字符显示。"""
    text = "<b>Sample</b> &  Control\nSecond line"
    document = QTextDocument()
    document.setHtml(plain_tooltip(text))
    assert document.toPlainText() == text
