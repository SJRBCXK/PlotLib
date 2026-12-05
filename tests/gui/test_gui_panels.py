"""验证桌面程序前端组件的离屏交互和回填。

用合成条目检查控件尺寸、按钮可用性、数据身份和信号。真实接线的状态传播由接线测试覆盖。
"""

import os
import sys
from itertools import combinations

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QAction, QIcon, QImage, QMouseEvent, QPainter, QPalette, QTextDocument
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFrame, QLabel, QListWidget, QMenu, QMessageBox, QPlainTextEdit, QPushButton,
    QScrollArea, QTableView, QToolButton, QTreeWidget, QTreeWidgetItem, QWidget,
)

from plotlib_gui import i18n
from plotlib_gui.i18n import ui_text
from plotlib_gui.main_window import MainWindow
from plotlib_gui.panels import catalog
from plotlib_gui.panels import plot_style_dialog
from plotlib_gui.panels.bar_plot_form import BarPlotForm
from plotlib_gui.panels.catalog import DataSetList, GroupList, ResultTree
from plotlib_gui.panels.curve_plot_form import CurvePlotForm
from plotlib_gui.panels.data_views import DataPreview, _CheckFilterButton
from plotlib_gui.panels.feedback import ErrorDialog, StatusStrip
from plotlib_gui.panels.figure_window import FigureWindow, _window_icon
from plotlib_gui.panels.form_fields import ColorField, style_icon
from plotlib_gui.panels.plot_style_dialog import AppearanceForm, AxisForm
from plotlib_gui.theme.qt_theme import apply_theme, configure_fonts, plain_tooltip, qt_application_args
from plotlib_gui.view_types import (
    BatchEditDataValues, ChannelItem, DatasetItem, EditIssueTarget, ExportScope, FigureEditViewValues, FigureKey, LayerValues,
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


def test_single_figure_edits_only_submit_intentional_overrides(app):
    """单图使用稳定目标，宽高锁、自动范围和空图例各有明确语义。"""
    from plotlib_gui.panels.figure_edit import FigureEditDialog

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
    assert dialog.patch() == {}
    dialog._size.lock.setChecked(True)
    dialog._size.width_field.set_number(12)
    dialog._axes["y_axis"].mode.set_value("auto")
    dialog._titles["legend_title"].mode.set_value("hide")
    member = dialog._member_editors.get(7)
    member.mode.set_value("interval")
    member.first.set_number(3)
    member.last.set_number(8)
    applied = []
    dialog.apply_requested.connect(applied.append)
    dialog._apply.click()
    assert applied == [{"batch_id": 5, "revision": 2, "ref": {"kind": "sample", "key": 7}, "patch": {
        "figure": {"figsize": (12, 6), "y_axis": {"limits": (None, None)}, "legend_title": ""},
        "members": [{"sample": 7, "rows": (2, 8)}],
    }}]
    cases: list[tuple[EditIssueTarget, str]] = [(("member", 7), "rows"), (("figure",), "members")]
    for target, field in cases:
        dialog._tabs.setCurrentIndex(0)
        dialog.show_issue({"ref": view["ref"], "target": target, "fields": [field], "code": "figure_editor.invalid"})
        assert dialog._tabs.currentIndex() == 1
        assert dialog.patch() == applied[0]["patch"]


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
    """同名数据集的来源只显示在悬停提示里。"""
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
    panel.new_group_requested.connect(lambda dataset_id: operations.append(("create", dataset_id)))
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
            if action_label == ui_text("workspace.new_group_action"):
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
    for key in ("common.data_preview", "catalog.manage_groups", "workspace.new_group_action", "catalog.delete_dataset"):
        window.catalog_tabs.setCurrentWidget(window.dataset_list)
        panel.set_current(4)
        action_label = ui_text(key)
        tree.customContextMenuRequested.emit(second_pos)
        if key == "catalog.manage_groups":
            assert window.catalog_tabs.currentWidget() is window.group_list
            assert [button.text() for button in window.group_list.findChildren(QPushButton)] == [
                ui_text("group_workbench.new"),
            ]

    assert menu_targets == [9, 9, 9, 9]
    assert panel.current_id() == 9
    assert operations == [("preview", 4), ("preview", 9), ("preview", 9), ("groups", 9), ("create", 9)]
    assert len(confirmations) == 1 and all(part in confirmations[0] for part in ("data.csv", "A & B", "#9"))

    confirm = True
    tree.customContextMenuRequested.emit(second_pos)
    tree.customContextMenuRequested.emit(QPoint(second_pos.x(), tree.viewport().height() - 2))
    assert menu_targets == [9, 9, 9, 9, 9]
    assert operations[-1] == ("delete", 9) and operations.count(("delete", 9)) == 1
    assert selection[:2] == [4, 9]
    last_selection = selection[:]
    panel.set_datasets([second])
    assert panel.current_id() == 9
    panel.set_datasets([first])
    assert panel.current_id() is None and selection == last_selection


def test_result_tree_distinguishes_export_scope_and_window_state(app, monkeypatch):
    """图形操作能区分单图与整批，以及窗口的三种显示状态。"""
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
    """摘要按组序显示成员，编辑、查看数值和删除都使用目标组。"""
    panel = GroupList()
    apply_theme(panel)
    panel.set_groups(17, [{"name": "A & B", "num": [2, 5]}, {"name": "Many", "num": list(range(12))},
                          *({"name": str(index), "num": [index]} for index in range(20))])
    panel.set_samples([{"id": 5, "name": "Run 5"}, {"id": 2, "name": "Run 2"}])
    panel._list.setCurrentRow(0)
    panel.resize(260, 250)
    panel.show()
    app.processEvents()
    scrollbar = panel._list.verticalScrollBar()
    assert scrollbar.isVisible() and scrollbar.width() == 8
    emitted = []
    edits: list[tuple[int, str]] = []
    values: list[tuple[int, str]] = []
    creates: list[int] = []
    panel.delete_requested.connect(lambda *args: emitted.append(args))
    panel.edit_requested.connect(lambda dataset, name: edits.append((dataset, name)))
    panel.values_requested.connect(lambda dataset, name: values.append((dataset, name)))
    panel.new_group_requested.connect(creates.append)
    assert [panel._summary_members.item(row).text() for row in range(2)] == ["2 · Run 2", "5 · Run 5"]
    assert panel._summary_members.height() == 52
    QTest.keyClick(panel._list, Qt.Key.Key_Return)
    assert edits == [(17, "A & B")]
    menu = panel._group_menu(17, "1")
    next(action for action in menu.actions() if action.text() == ui_text("group_workbench.values")).trigger()
    assert values == [(17, "1")]
    panel._new.click()
    assert creates == [17]
    confirmed = False

    class ConfirmationProbe(QMessageBox):
        def exec(self):
            assert "A & B" in self.text()
            cancel = self.defaultButton()
            assert cancel is not None and cancel is self.escapeButton()
            assert self.buttonRole(cancel) == QMessageBox.ButtonRole.RejectRole
            chosen = QMessageBox.ButtonRole.DestructiveRole if confirmed else QMessageBox.ButtonRole.RejectRole
            next(button for button in self.buttons() if self.buttonRole(button) == chosen).click()
            return self.result()

    monkeypatch.setattr(catalog, "QMessageBox", ConfirmationProbe)
    item = panel._list.item(0)
    row = panel._list.visualItemRect(item)
    delete_rect = catalog._GroupRow.delete_rect(row)
    assert delete_rect.size() == QSize(24, 24)
    assert QRectF(delete_rect).center() == QPointF(row.right() + 1 - 18, QRectF(row).center().y())

    delegate = panel._list.itemDelegate()
    assert isinstance(delegate, catalog._GroupRow)
    row = QRect(0, 0, 100, 54)
    box = delegate.delete_rect(row)
    image = QImage(row.size(), QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.white)
    with QPainter(image) as painter:
        delegate._paint_delete(painter, row, selected=False, hovered=False)
    ink = [(x, y) for x in range(box.left() + 2, box.right() - 1) for y in range(box.top() + 2, box.bottom() - 1)
           if image.pixelColor(x, y).lightness() < 190]
    assert min(x for x, _ in ink) + max(x for x, _ in ink) == box.left() + box.right()
    assert min(y for _, y in ink) + max(y for _, y in ink) == box.top() + box.bottom()
    point = delete_rect.center()
    QTest.mouseMove(panel._list.viewport(), point)
    assert panel._list.viewport().cursor().shape() == Qt.CursorShape.PointingHandCursor
    QApplication.sendEvent(panel._list, QEvent(QEvent.Type.Leave))
    assert panel._list.viewport().cursor().shape() != Qt.CursorShape.PointingHandCursor
    QTest.mouseClick(panel._list.viewport(), Qt.MouseButton.LeftButton, pos=point)
    assert emitted == []
    confirmed = True
    QTest.mouseClick(panel._list.viewport(), Qt.MouseButton.LeftButton, pos=point)
    assert emitted == [(17, "A & B")]
    panel._list.setCurrentRow(1)
    app.processEvents()
    summary_bar = panel._summary_members.verticalScrollBar()
    assert panel._summary_members.height() == 96 and summary_bar.isVisible() and summary_bar.width() == 8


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
    assert dialog._sample.selected() == {9} and menu.isVisible()
    QTest.mouseClick(items.viewport(), Qt.MouseButton.LeftButton, pos=items.visualItemRect(first).center())
    assert dialog._sample.selected() == set() and menu.isVisible()
    QTest.mouseClick(items.viewport(), Qt.MouseButton.LeftButton, pos=items.visualItemRect(first).center())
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


def test_workspace_shortcuts_fit_and_share_menu_state(app):
    """快捷栏在最小窗口高度合适，并与菜单共用动作及状态。"""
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
