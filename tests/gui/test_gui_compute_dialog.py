"""核对计算窗口的草稿、预览和提交契约。"""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, QItemSelectionModel, QPoint, Qt
from PySide6.QtGui import QColor, QHelpEvent, QImage, QTextCursor, QTextFormat
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit, QMenu, QStyleFactory, QToolTip

from plotlib_gui.app import create_application
from plotlib_gui.i18n import ui_text
from plotlib_gui.theme.item_badge import BADGE_LABEL_ROLE, BadgeLabel
from plotlib_gui.theme.qt_theme import apply_theme
from plotlib_gui.view_types import ComputeFormValues, ComputePreviewValues


def test_combine_dialog_methods_and_preview():
    """跨组比较按组内位置，样品间按实际编号。试算与步骤转换使用同一份草稿。"""
    from plotlib import combine_formula
    from plotlib_gui.panels.combine import CombineDialog
    from plotlib_gui.panels.form_fields import ChoiceField
    from plotlib_gui.view_types import ChannelItem, GroupSchemeItem, SampleItem
    from plotlib_gui.views import combine_method_items

    app = create_application(["test"])
    group = CombineDialog()
    among = CombineDialog(grouped=False)
    samples: list[SampleItem] = [{"id": i, "name": str(i)} for i in (8, 2, 5, 3, 1)]
    schemes: list[GroupSchemeItem] = [{"name": "Pair", "groups": [{"name": "A", "num": [8, 2]}, {"name": "B", "num": [5, 3]}]}]
    for dialog in (group, among):
        dialog.set_methods(combine_method_items())
        dialog.set_source({"id": 3, "name": "Data"}, samples, [{"id": 0, "unit": "s"}, {"id": 1, "unit": "V"}],
                          schemes=schemes)
        dialog.show()
        app.processEvents()
        assert dialog._x.currentData() == 0 and dialog._x.itemData(0) == "index"
        assert not dialog._preview_button.isEnabled()
        dialog._channels.set_selected([1])
    try:
        group._value.set_value("max")
        group._within.method.set_value("pair")
        assert group._between.isHidden() and not group._between_enabled.isChecked()
        assert group._between.method.findData(None) < 0
        group._between_enabled.setChecked(True)
        group._between.stats.set_selected(["max", "min"])
        group._between_enabled.setChecked(False)
        collapsed = group._values()
        assert collapsed is not None and collapsed["step"]["kind"] == "combine"
        assert collapsed["step"]["between"] is None and group._between.isHidden()
        group._between_enabled.setChecked(True)
        assert not group._between.isHidden()
        values = group._values()
        assert values is not None and values["step"]["kind"] == "combine"
        assert values.get("group_scheme") == "Pair" and values.get("x") is None and values["samples"] is None
        step = values["step"]
        assert step["within"] == {"name": "pair", "params": {"compare": 1, "reference": 0, "how": "diff"}}
        assert step["between"] == {"name": "summary", "params": {"stats": ["min", "max"]}}
        formula = combine_formula("max", within=("pair", {"compare": 1, "reference": 0, "how": "diff"}),
                                  between=("summary", {"stats": ["min", "max"]}))
        group.set_formula(values, list(formula.rows), list(formula.outputs), formula.layer)
        assert group._preview_button.isEnabled() and group._steps_button.isEnabled()
        group.set_preview(values, {"columns": [{"sample": 0, "channel": 0, "sample_name": "All",
                                               "title": "Result", "unit": "V", "is_result": True}],
                                   "rows": [[2.0]], "row_count": 1, "nonfinite": [], "layer": "all",
                                   "omitted": [samples[-1]]})
        assert group._create_button.isEnabled() and "1" in group._omitted.toolTip()
        group._steps_button.click()
        assert group._mode.currentIndex() == 1
        assert group._formula_editor.values() == list(formula.rows)
        assert group._selected_formula_outputs() == list(formula.outputs)
        assert not group._create_button.isEnabled()
        group._mode.setCurrentIndex(0)
        group._within.method.set_value("summary")
        group._within.stats.set_selected(["mean", "std"])
        assert not group._create_button.isEnabled() and not group._preview_button.isEnabled()
        group._feed.set_value("std")
        fed = group._values()
        assert fed is not None and fed["step"]["kind"] == "combine" and fed["step"]["feed"] == "std"
        group._within.method.set_value("reference")
        reference = group._values()
        assert reference is not None and reference["step"]["kind"] == "combine"
        assert not group._between_enabled.isEnabled() and group._between.isHidden()
        assert not group._between.isEnabled() and reference["step"]["between"] is None
        group.set_formula_error(values, "stale")
        assert "stale" not in group._expression.toPlainText()
        scopes = []
        among.scope_changed.connect(lambda dataset, ids: scopes.append((dataset, ids)))
        among._samples_field.set_selected([5, 3, 1])
        assert scopes == [(3, [5, 3, 1])]
        among._among.method.set_value("reference")
        field = among._among.members["reference"]
        assert [field.itemData(i) for i in range(field.count())] == [5, 3, 1]
        field.set_value(3)
        among._samples_field.set_selected([5, 1])
        selected = among._values()
        assert selected is not None and selected["samples"] == [5, 1]
        assert selected["step"]["kind"] == "combine" and selected["step"]["among"] == {
            "name": "reference", "params": {"reference": 5, "how": "diff"}}
        among._samples_field.set_selected([])
        assert not field.isEnabled() and among._values() is None
        assert among._samples_field.selected_in_order() == [] and not among._preview_button.isEnabled()
        among._samples_field.set_selected([5, 3, 1])
        among._among.method.set_value("pair")
        assert among._samples_field.isHidden() and field.count() == len(samples)
        assert field.currentData() == 8
        # 真正切换下拉索引。其他控件触发的刷新会掩盖参数信号丢失。
        requests = []
        checks = []
        among.formula_requested.connect(requests.append)
        among.x_check_requested.connect(checks.append)
        channels: list[ChannelItem] = [{"id": 0, "unit": "s"}, {"id": 1, "unit": "V"}, {"id": 2, "unit": "A"}]
        among.scope_changed.connect(lambda _, ids: among.set_channels(channels if 5 in ids else channels[:2]))
        compare = among._among.members["compare"]
        compare.set_value(5)
        assert scopes[-1] == (3, [8, 5]) and checks[-1]["samples"] == [8, 5]
        among._channels.set_selected([2])
        among._channels.set_selected([2, 1])
        assert requests[-1]["step"]["channels"] == [1, 2]
        field.set_value(3)
        assert scopes[-1] == (3, [5, 3]) and checks[-1]["samples"] == [5, 3]
        compare.set_value(2)
        assert among._channels.selected_in_order() == [1]
        field.set_value(8)
        pair = among._values()
        assert pair is not None and pair["samples"] == [8, 2]
        assert scopes[-1] == (3, [8, 2])
        assert requests[-1] == pair
        formula = combine_formula("curve", x=0, among=("pair", {"compare": 2, "reference": 8, "how": "diff"}))
        among.set_formula(pair, list(formula.rows), list(formula.outputs), formula.layer)
        among.set_preview(pair, {"columns": [{"sample": 0, "channel": 0, "sample_name": "All",
                                              "title": "Result", "unit": "V", "is_result": True}],
                                 "rows": [[2.0]], "row_count": 1, "nonfinite": [], "layer": "all", "omitted": []})
        assert among._create_button.isEnabled()
        how = among._among._fields["how"][1]
        assert isinstance(how, ChoiceField)
        how.set_value("ratio")
        assert among._confirmed is None and not among._create_button.isEnabled()
        assert requests[-1]["step"]["among"]["params"]["how"] == "ratio"
        compare.set_value(8)
        assert among._values() is None and not among._preview_button.isEnabled()
        compare.set_value(2)
        among.set_channels([{"id": 0, "unit": "s"}, {"id": 1, "unit": "V"}, {"id": 2, "unit": "A"}])
        assert among._channels.selected_in_order() == [1]
        among._channels.set_selected([1, 2])
        among.set_channels([{"id": 0, "unit": "s"}, {"id": 1, "unit": "V"}])
        assert among._channels.selected_in_order() == [1]
        assert scopes[-1] == (3, [8, 2])
        assert among._scope.text() == ui_text("compute.sample_count.other", count=2)
        assert among._samples_field.selected_in_order() == [5, 3, 1]
        among._among.method.set_value("summary")
        assert not among._samples_field.isHidden()
        summary = among._values()
        assert summary is not None and summary["samples"] == [5, 3, 1]
        among._among.method.set_value("reference")
        assert field.currentData() == 5
        among._among.method.set_value("pair")
        assert field.currentData() == 8
    finally:
        for dialog in (group, among):
            dialog.close()
            dialog.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_compute_scope_menus_and_closed_choice_wheel():
    """跨成员函数按入口出现，收起的下拉框不拦截滚轮。"""
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QWheelEvent
    from plotlib_gui.panels.combine import CombineDialog
    from plotlib_gui.panels.compute import ComputeDialog
    from plotlib_gui.panels.form_fields import ChoiceField

    app = create_application(["test"])
    field = ChoiceField([("A", 0), ("B", 1)])
    wheel = QWheelEvent(QPointF(), QPointF(), QPoint(), QPoint(0, -120), Qt.MouseButton.NoButton,
                        Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.ScrollUpdate, False)
    app.sendEvent(field, wheel)
    assert not wheel.isAccepted() and field.currentData() == 0
    for dialog, key, example in (
        (ComputeDialog(), "", "c1 ** 2"),
        (CombineDialog(grouped=False), "compute.sample_functions", "c1 - s0.c1"),
        (CombineDialog(), "compute.group_functions", "g.s1.c1 - g.s0.c1"),
        (CombineDialog(mode="advanced"), "compute.group_functions", "c1 - s0.c1"),
    ):
        menu = dialog._function_menu(dialog)
        from plotlib import formula_catalog

        sections = {section.title(): section for section in menu.findChildren(QMenu)}
        expected = set(formula_catalog())
        if dialog._formula_scope not in ("group", None):
            expected.remove("per_group")
        if not key:
            expected.difference_update({"per_sample", "position", "previous", "running_sum"})
        for title in ("compute.categories", "compute.catalog_examples"):
            root = sections[ui_text(title)]
            assert {a.data() for sub in root.findChildren(QMenu) for a in sub.actions()} == expected
        assert {a.data() for section in ("A–F", "G–L", "M–R", "S–Z")
                for a in sections[section].actions()} == expected
        examples = sections[ui_text("compute.examples")]
        assert examples is not None and example in [a.text() for a in examples.actions()]
        if key:
            members = sections[ui_text(key)]
            assert members is not None
            assert "count" in {a.data() for a in members.actions()}
            next(a for a in members.actions() if a.text().startswith("mean ")).trigger()
            assert dialog._formula.toPlainText() == "mean()"
        else:
            assert ui_text("compute.group_functions") not in sections
            assert ui_text("compute.sample_functions") not in sections
        assert not dialog._splitter.childrenCollapsible()
        dialog.deleteLater()
    app.processEvents()


@pytest.mark.parametrize("language", ["zh-CN", "en"])
@pytest.mark.parametrize("grouped", [False, True])
def test_formula_toolbar_fits_first_screen(monkeypatch, language, grouped):
    """紧凑首屏保留工具栏和输出控件，长公式只在行区内滚动。"""
    from PySide6.QtWidgets import QScrollArea
    from plotlib_gui import i18n
    from plotlib_gui.panels.combine import CombineDialog
    from plotlib_gui.views import combine_method_items

    app = create_application(["test"])
    monkeypatch.setattr(i18n, "_language", language)
    dialog = CombineDialog(grouped=grouped)
    try:
        apply_theme(dialog)
        dialog.set_methods(combine_method_items())
        dialog.set_source({"id": 1, "name": "Data"}, [{"id": 0, "name": "A"}, {"id": 1, "name": "B"}],
                          [{"id": 0, "unit": "s"}, {"id": 1, "unit": "V"}],
                          schemes=[{"name": "Pair", "groups": [{"name": "G", "num": [0, 1]}]}])
        dialog.show()
        dialog._mode.setCurrentIndex(1)
        page = dialog._mode.currentWidget()
        assert isinstance(page, QScrollArea)
        for height in (dialog.height(), 500):
            dialog.resize(820, height)
            app.processEvents()
            assert page.verticalScrollBar().maximum() == 0
            assert page.horizontalScrollBar().maximum() == 0
            assert dialog._formula_editor._scroll.verticalScrollBar().maximum() == 0
            for button in (dialog._insert_channel, dialog._insert_constant, dialog._add_formula_row):
                assert button.isVisible() and button.visibleRegion().boundingRect() == button.rect()
        dialog.set_formula_rows([(f"v{i}", "max(y)", "sample") for i in range(8)], each=[1])
        request = dialog._layered_request()
        assert request is not None
        dialog.set_layered_check(request, {"ok": True, "diagnostic": None, "channels": [], "missing": [],
                                           "default_title": None, "layered": True, "uses_groups": False, "uses_y": True})
        app.processEvents()
        assert dialog._formula_outputs.isVisible() and dialog._formula_each.isVisible()
        assert page.verticalScrollBar().maximum() == 0
        assert dialog._formula_editor._scroll.verticalScrollBar().maximum() > 0
        compact = dialog._formula_editor.height()
        dialog.resize(820, 720)
        app.processEvents()
        assert dialog._formula_editor.height() > compact
    finally:
        dialog.close()
        dialog.deleteLater()
        app.processEvents()


def test_formula_layer_visibility_and_last_row_reset():
    """初始行即可选层，删除最后一行应连同转步骤时的显式层标记一起清空。"""
    from plotlib_gui.panels.formula_editor import FormulaEditor
    from plotlib_gui.view_types import ComputeScope

    app = create_application(["test"])
    scopes: tuple[ComputeScope, ...] = ("sample", "among", "group")
    for scope in scopes:
        editor = FormulaEditor(scope=scope)
        row = editor.rows[0]
        assert bool(editor._blocks) == (scope != "sample")
        assert not row.remove.isEnabled() and editor.single
        row.expression.setPlainText("c1")
        assert row.remove.isEnabled()
        row.remove.click()
        assert editor.values() == [("", "")]
        if scope != "sample":
            editor._blocks[0].layer.set_value("all")
            assert not editor.single and editor.rows[0].remove.isEnabled()
            editor.set_rows([("diff", "mean(c1)", "all")])
            editor.rows[0].remove.click()
            assert editor.single and not editor.rows[0].explicit_layer
            assert not editor.rows[0].remove.isEnabled() and editor._blocks[0].layer.currentData() == "sample"
        editor.deleteLater()
    app.processEvents()


def test_formula_blocks_preserve_order_and_merge_after_edits():
    """块只是连续同层行的视图，跨块调整不改变变量文本或其他行的层。"""
    from plotlib_gui.panels.formula_editor import FormulaEditor
    from plotlib_gui.view_types import FormulaRows

    app = create_application(["test"])
    sheet = FormulaEditor(scope="group")
    rows: FormulaRows = [("a", "c1"), ("b", "max(a)", "group"), ("c", "b + 1", "group"),
                         ("d", "max(c)", "all"), ("e", "a", "sample")]
    sheet.set_rows(rows)
    sheet.show()
    app.processEvents()
    assert sheet.values() == rows
    assert [(b.start, b.stop) for b in sheet._blocks] == [(0, 1), (1, 3), (3, 4), (4, 5)]
    changes = []
    sheet.changed.connect(lambda: changes.append(sheet.values()))
    sheet._blocks[1].layer.set_value("sample")
    assert len(changes) == 1 and sheet._blocks[0].stop == 3
    assert sheet.values()[0] == ("a", "c1")
    sheet._set_layer(1, 2, "group")
    assert len(sheet._blocks) == 5
    sheet._move(sheet.rows[1], 1)
    assert [r[0] for r in sheet.values()] == ["a", "c", "b", "d", "e"]
    assert sheet.values()[2] == rows[1]
    assert [sheet._lines.indexOf(row) for row in sheet.rows] == [1, 2, 4, 6, 8]
    sheet.rows[2].expression.setFocus()
    QTest.keyClick(sheet.rows[2].expression, Qt.Key.Key_Return)
    assert sheet.values()[3] == ("", "", "group")
    assert sheet._blocks[1].stop == 4
    menu = sheet._blocks[1].add.menu()
    assert menu is not None and len(menu.actions()) == 2
    menu.actions()[1].trigger()
    assert sheet.values()[4] == ("", "", "all")
    assert sheet._blocks[2].stop == 6
    sheet.close()
    sheet.deleteLater()


def test_formula_block_delete_and_limit(monkeypatch):
    """两层窗口直接插入另一层，取消删除保留草稿，标题不占行数。"""
    from PySide6.QtWidgets import QMessageBox
    from plotlib_gui.panels.formula_editor import FormulaEditor

    app = create_application(["test"])
    sheet = FormulaEditor(scope="among")
    sheet.set_rows([("a", "c1"), ("b", "mean(a)", "all")])
    sheet.resize(250, 260)
    sheet.show()
    app.processEvents()
    assert not sheet._blocks[0].add.isVisible()
    sheet._blocks[0].add_action.trigger()
    assert sheet.values()[1] == ("", "", "all") and len(sheet._blocks) == 2
    changes = []
    sheet.changed.connect(lambda: changes.append(sheet.values()))
    monkeypatch.setattr(QMessageBox, "exec", lambda box: box.reject())
    sheet._delete_block(1, 3)
    assert not changes
    def accept_delete(box: QMessageBox):
        next(b for b in box.buttons() if box.buttonRole(b) == QMessageBox.ButtonRole.DestructiveRole).click()

    monkeypatch.setattr(QMessageBox, "exec", accept_delete)
    sheet._delete_block(1, 3)
    assert changes == [[("a", "c1")]]
    sheet._delete_block(0, 1)
    assert sheet.single and sheet.values() == [("", "")] and not sheet.rows[0].remove.isEnabled()
    sheet.set_rows([(f"v{i}", "c1", "all" if i % 2 else "sample") for i in range(32)])
    assert len(sheet._blocks) == 32 and not sheet.can_add
    assert all(not b.add.isEnabled() and not b.add_action.isEnabled() for b in sheet._blocks)
    sheet.add_after_current()
    assert len(sheet.rows) == 32
    sheet.close()
    sheet.deleteLater()


def test_layered_formula_keep_scope_and_ignore_stale_check():
    """步骤回填时保留层、方案和通道，改 X 后忽略旧检查。"""
    from plotlib_gui.panels.combine import CombineDialog
    from plotlib_gui.view_types import FormulaCheckValues, FormulaRows, LayeredCheckValues

    app = create_application(["test"])
    dialog = CombineDialog()
    requests: list[LayeredCheckValues] = []
    dialog.layered_check_requested.connect(requests.append)
    try:
        dialog.set_source({"id": 7, "name": "Data"}, [{"id": 4, "name": "A"}, {"id": 9, "name": "B"}],
                          [{"id": 0, "unit": "s"}, {"id": 1, "unit": "V"}],
                          schemes=[{"name": "Pair", "groups": [{"name": "First", "num": [4, 9]}]}])
        dialog._mode.setCurrentIndex(1)
        rows: FormulaRows = [("v", "max(y)", "sample"), ("d", "g.s1.v - g.s0.v", "group")]
        dialog.set_formula_rows(rows, outputs=["d"], each=[1])
        assert requests[-1] == {"dataset": 7, "samples": None, "rows": rows, "outputs": ["d"], "x": 0,
                                "group_scheme": "Pair", "range": None, "x_tolerance": None, "scope": "group"}
        check: FormulaCheckValues = {"ok": True, "diagnostic": None, "channels": [], "missing": [],
                                     "default_title": None, "layered": True, "uses_groups": True, "uses_y": True}
        dialog._x.set_value("index")
        dialog.set_layered_check(requests[-2], check)
        assert not dialog._preview_button.isEnabled()
        dialog.set_layered_check(requests[-1], check)
        values = dialog._values()
        assert values is not None and values.get("group_scheme") == "Pair" and values.get("x") == "index"
        assert values["step"] == {"kind": "formula_rows", "rows": rows, "outputs": ["d"], "each": [1]}
        assert dialog._formula_editor._blocks[0].layer.count() == 3
        assert not dialog._scheme.isHidden() and not dialog._x.isHidden()
    finally:
        dialog.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_x_hint_follows_method_and_check_mode():
    """切换方法复用同一概况，行数一致并不代表 X 对齐。"""
    from plotlib_gui.panels.combine import CombineDialog
    from plotlib_gui.view_types import XCheckValues, XOverviewValues
    from plotlib_gui.views import combine_method_items

    app = create_application(["test"])
    dialog = CombineDialog()
    checks: list[XCheckValues] = []
    dialog.x_check_requested.connect(checks.append)
    try:
        dialog.set_methods(combine_method_items())
        dialog.set_source({"id": 1, "name": "Data"}, [{"id": i, "name": str(i)} for i in range(4)],
                          [{"id": 0, "unit": "s"}, {"id": 1, "unit": "V"}],
                          schemes=[{"name": "Pairs", "groups": [{"name": "A", "num": [0, 1]},
                                                                  {"name": "B", "num": [2, 3]}]}])
        overview: XOverviewValues = {
            "samples": [{"id": 3, "name": "3", "group": "B", "rows": 7, "low": 1., "high": 7.,
                         "step": 1., "difference": 5., "matches": False, "group_difference": 0.2,
                         "group_matches": True}],
            "matches": False, "group_matches": True, "common": [1., 7.],
        }
        dialog.set_x_overview(checks[-1], overview)
        hint = dialog._range.difference
        table = dialog._overview._table
        assert hint.text() == ui_text("combine.x_difference", value="0.2")

        def cell(column: int, *, header: bool = False) -> str:
            item = table.horizontalHeaderItem(column) if header else table.item(0, column)
            assert item is not None
            return item.text()

        assert cell(7, header=True) == ui_text("combine.all_rows")
        assert cell(7) == ui_text("combine.rows_mismatch")
        assert cell(9) == ui_text("combine.rows_match")
        assert ui_text("combine.rows_match") in dialog._overview._summary.text()
        dialog._between_enabled.setChecked(True)
        assert hint.text() == ui_text("combine.x_difference", value="5")
        dialog._value.set_value("max")
        assert hint.isHidden()
        dialog._between_enabled.setChecked(False)
        dialog._mode.setCurrentIndex(1)
        assert hint.text() == ui_text("combine.x_difference", value="5")
        dialog.set_x_overview_error(checks[-1], "Unavailable")
        assert hint.isHidden()
        overview["samples"][0]["difference"] = 2e-15
        dialog.set_x_overview(checks[-1], overview)
        assert hint.isHidden()
        dialog._range.check.setChecked(True)
        dialog.set_x_overview(checks[-1], overview)
        assert hint.isHidden() and cell(9) == ui_text("combine.match")
        assert cell(7, header=True) == ui_text("combine.all_status")
    finally:
        dialog.close()
        app.processEvents()


def test_combine_ranges_and_x_overview():
    """概况独立于方法，过期回填不能覆盖新范围。Y 掩码转成步骤后只执行一次。"""
    from plotlib_gui.panels.combine import CombineDialog
    from plotlib_gui.view_types import XCheckValues, XOverviewValues
    from plotlib_gui.views import combine_method_items

    app = create_application(["test"])
    dialog = CombineDialog(grouped=False)
    checks: list[XCheckValues] = []
    dialog.x_check_requested.connect(checks.append)
    try:
        dialog.set_methods(combine_method_items())
        dialog.set_source({"id": 1, "name": "Data"}, [{"id": 2, "name": "A"}, {"id": 5, "name": "B"}],
                          [{"id": 0, "unit": "s"}, {"id": 1, "unit": "V"}])
        assert checks[-1]["x"] == 0 and checks[-1]["x_tolerance"] is None
        assert dialog._values() is None
        initial = checks[-1]
        dialog._range.check.setChecked(True)
        dialog._range.tolerance.setText("0.01")
        assert checks[-1]["x_tolerance"] == 0.01
        overview: XOverviewValues = {
            "samples": [{"id": 2, "name": "A", "group": None, "rows": 7, "low": 1., "high": 8.,
                         "step": 1., "difference": 0., "matches": True, "group_difference": None, "group_matches": None}],
            "matches": True, "group_matches": None, "common": [1., 8.],
        }
        dialog.set_x_overview(initial, overview)
        assert not dialog._overview._common.isEnabled()
        dialog.set_x_overview(checks[-1], overview)
        assert dialog._overview._table.rowCount() == 1
        dialog._overview._common.click()
        assert checks[-1]["range"] == {"by": "x", "low": 1., "high": 8.}
        dialog._channels.set_selected([1])
        dialog._range.kind.set_value("index")
        dialog._range._bounds["index"].start.setText("1.5")
        assert dialog._values() is None
        dialog._range._bounds["index"].start.setText("1")
        assert checks[-1]["range"] == {"by": "index", "low": 1., "high": None}
        dialog._range.kind.set_value("y")
        dialog._range._bounds["y"].stop.setText("5")
        values = dialog._values()
        assert values is not None and values.get("range") == {"by": "y", "low": None, "high": 5.}
        dialog.set_formula(values, [("part", "where(y <= 5, y, nan)", "sample"),
                                    ("result", "mean(part)", "all")], ["result"], "all")
        dialog._steps_button.click()
        assert dialog._range.kind.currentData() == "all" and checks[-1]["range"] is None
        assert dialog._formula_editor._blocks[0].layer.count() == 2
        assert dialog._formula_editor._blocks[0].layer.findData("group") == -1
        dialog._mode.setCurrentIndex(0)
        assert dialog._range.kind.currentData() == "y" and dialog._values() == values
    finally:
        dialog.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_cross_sample_x_default_and_source_refresh():
    """跨样品计算首次选通道 0，缺列退回序号，刷新保留手动选择。"""
    from plotlib_gui.panels.combine import CombineDialog
    from plotlib_gui.view_types import ChannelItem, DatasetOption, SampleItem

    app = create_application(["test"])
    source: DatasetOption = {"id": 7, "name": "Data"}
    samples: list[SampleItem] = [{"id": 4, "name": "A"}]
    channels: list[ChannelItem] = [{"id": 2, "unit": "V"}, {"id": 0, "unit": "s"}]
    dialog = CombineDialog(grouped=False)
    formula = CombineDialog()
    try:
        dialog.set_source(source, samples, channels[:1])
        assert dialog._x.currentData() == "index"
        formula.set_source(source, samples, channels)
        assert formula._x.currentData() == 0
        formula._x.set_value("index")
        formula.set_source(source, samples, channels)
        assert formula._x.currentData() == "index"
        formula._x.set_value(2)
        formula.set_source(source, samples, channels)
        assert formula._x.currentData() == 2
        formula.set_source(source, samples, channels[1:])
        assert formula._x.currentData() == "index"
    finally:
        dialog.deleteLater()
        formula.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_formula_rows_keyboard_diagnostic_and_submission():
    """核对分行编辑、诊断和输出选择，以及套用通道在试算中的默认可见范围。"""
    from plotlib import FormulaError, parse_formula
    from plotlib_gui.panels.compute import ComputeDialog
    from plotlib_gui.view_types import FormulaCheckValues, FormulaRows

    app = create_application(["test"])
    dialog = ComputeDialog()
    checks: list[tuple[FormulaRows, list[str]]] = []

    def check_formula(_dataset: int, _samples: list[int] | None, rows: FormulaRows, outputs: list[str]):
        checks.append((rows, outputs))
        check: FormulaCheckValues = {
            "ok": False, "diagnostic": None, "channels": [], "missing": [], "default_title": None,
        }
        try:
            parsed = parse_formula(rows, outputs=outputs)
        except FormulaError as error:
            field = error.field
            check["diagnostic"] = {
                "key": error.key, "message": str(error), "start": error.start, "end": error.end,
                "row": error.row,
                "field": "variable" if field == "variable" else "output" if field == "output" else "expression",
            }
        else:
            check.update(ok=True, variables=list(parsed.variables), channels=list(parsed.channels), uses_y=parsed.uses_y)
        dialog.set_formula_rows_check(rows, outputs, check)

    try:
        apply_theme(dialog)
        dialog.set_source({"id": 7, "name": "two.csv"}, [{"id": 8, "name": "run"}],
                          [{"id": 0, "unit": "s"}, {"id": 1, "unit": "V"}])
        dialog.formula_rows_check_requested.connect(check_formula)
        dialog.set_mode("formula")
        dialog.show()
        app.processEvents()

        sheet = dialog._formula_editor
        base = sheet.rows[0]
        base.variable.setFocus()
        QTest.keyClicks(base.variable, "base")
        QTest.keyClick(base.variable, Qt.Key.Key_Equal)
        assert base.expression.hasFocus()
        QTest.keyClicks(base.expression, "first(y)")
        QTest.keyClick(base.expression, Qt.Key.Key_Return)
        final = sheet.rows[1]
        assert final.variable.hasFocus()
        QTest.keyClicks(final.variable, "shift")
        QTest.keyClick(final.variable, Qt.Key.Key_Tab)
        assert final.expression.hasFocus()
        QTest.keyClicks(final.expression, "y - base + c0")
        assert checks[-1] == ([("base", "first(y)"), ("shift", "y - base + c0")], ["shift"])
        assert not dialog._formula_each.isHidden() and not dialog._formula_each.selected()
        assert not dialog._preview_button.isEnabled()
        app.processEvents()
        assert final.equal.geometry().x() == base.equal.geometry().x()
        assert final.variable.geometry().right() < final.equal.geometry().left()
        assert final.equal.geometry().right() < final.expression.geometry().left()
        dialog._update_channel_menu()
        menu = dialog._insert_channel.menu()
        assert menu is not None and {action.text() for action in menu.actions()} >= {"base"}
        assert "shift" not in {action.text() for action in menu.actions()}

        QTest.keyClick(final.expression, Qt.Key.Key_Up, Qt.KeyboardModifier.AltModifier)
        assert sheet.rows[0] is final
        assert final.expression.extraSelections()[0].cursor.selectedText() == "base"
        assert not dialog._preview_button.isEnabled()
        QTest.keyClick(final.expression, Qt.Key.Key_Down, Qt.KeyboardModifier.AltModifier)
        assert sheet.rows[1] is final and not final.expression.extraSelections()

        dialog._formula_outputs.set_selected(["base", "shift"])
        dialog._formula_each.set_selected([1])
        assert dialog._values() == {
            "dataset": 7, "samples": None, "title": None, "scope": "sample",
            "step": {"kind": "formula_rows", "rows": [("base", "first(y)"), ("shift", "y - base + c0")],
                     "outputs": ["base", "shift"], "each": [1]},
        }
        assert dialog._title_mode.isHidden()
        submitted = dialog._values()
        assert submitted is not None
        preview: ComputePreviewValues = {
            "columns": [
                {"sample": 8, "channel": channel, "title": title, "is_result": channel >= 3}
                for channel, title in enumerate(("s", "V", "A", "base(V)", "shift(V)"))
            ],
            "rows": [[0, 5, 2, 5, 0]], "row_count": 1, "nonfinite": [],
        }
        dialog.set_preview(submitted, preview)
        assert [col["channel"] for col in dialog._result_preview.visible_columns] == [0, 1, 3, 4]
        assert dialog._create_button.isEnabled()
        dialog._formula_each.set_selected([])
        assert not dialog._preview_button.isEnabled() and not dialog._create_button.isEnabled()
        dialog._formula_each.set_selected([1])

        base.variable.setPlainText("origin")
        final.expression.setPlainText("y - origin + c0")
        assert dialog._formula_outputs.selected() == {"base", "shift"}
        assert dialog._formula_outputs.property("invalid") is True
        assert not dialog._preview_button.isEnabled()
        dialog._formula_outputs.set_selected(["shift"])
        assert dialog._preview_button.isEnabled() and not dialog._title_mode.isHidden()

        final.expression.setPlainText("(" + " + ".join(["y"] * 25) + ")")
        app.processEvents()
        assert final.expression.height() > base.expression.height()
        assert final.expression.geometry().bottom() < final.height() - 1
        assert "\n" not in final.expression.toPlainText()
        QTest.keyClick(final.expression, Qt.Key.Key_Return)
        assert len(sheet.rows) == 3
        QTest.keyClick(sheet.rows[-1].variable, Qt.Key.Key_Backspace)
        assert len(sheet.rows) == 2 and final.expression.hasFocus()

        dialog.set_formula_rows([(f"value{i}", "c0 + 1") for i in range(12)])
        app.processEvents()
        header_top = sheet._header.y()
        sheet.rows[-1].variable.setFocus()
        app.processEvents()
        assert sheet._scroll.verticalScrollBar().value() > 0
        assert sheet._header.y() == header_top and sheet._header.y() < sheet._scroll.y()

        dialog.set_formula_rows([("", "c0"), ("saved", "1")], outputs=["saved"])
        assert sheet.rows[0].variable.placeholderText() == ui_text("compute.formula_variable")
        assert sheet.rows[0].variable.property("invalid") is True
        assert not dialog._preview_button.isEnabled()
    finally:
        dialog.close()
        dialog.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_formula_constants_menu_and_text_tooltip(monkeypatch):
    """完整登记、双语单位、精确插入及软折行中的常数悬停共用真实库值。"""
    from plotlib import formula_constants
    from plotlib_gui import i18n
    from plotlib_gui.panels.compute import ComputeDialog
    from plotlib_gui.panels.formula_constants import constant_at, constant_info

    app = create_application(["test"])
    registry = formula_constants()
    hints = []
    monkeypatch.setattr(QToolTip, "showText", lambda _position, text, *_args: hints.append(text))

    def leaves(menu: QMenu):
        for action in menu.actions():
            child = action.menu()
            if isinstance(child, QMenu):
                yield from leaves(child)
            elif not action.isSeparator():
                yield action

    for language in ("zh-CN", "en"):
        monkeypatch.setattr(i18n, "_language", language)
        dialog = ComputeDialog()
        try:
            apply_theme(dialog)
            dialog.set_mode("formula")
            dialog.resize(dialog.minimumSize())
            dialog.show()
            app.processEvents()
            menu = dialog._insert_constant.menu()
            assert menu is not None
            top_actions = menu.actions()
            complete = next(action.menu() for action in top_actions if action.text() == ui_text("compute.constants_group.all"))
            assert isinstance(complete, QMenu)
            actions = {action.data(): action for action in leaves(complete)}
            assert set(actions) == {f"const.{name}" for name in registry}
            for token, action in actions.items():
                info = constant_info(token)
                assert info is not None and info.value == registry[token.removeprefix("const.")]
                assert info.unit != ui_text("compute.constant_unit_unknown")
                assert info.unit in action.text() and str(float(info.value)) in action.toolTip()
                assert action.text().startswith(token.removeprefix("const.") + " (")
                assert token in action.toolTip()
            assert {action.data() for action in leaves(menu)} >= {"pi", "e", "inf", "nan", "const.F", "const.k_e", "const.tau"}
            assert all(not action.text().startswith("const.") for action in leaves(menu))
            gravity, acceleration = constant_info("const.G"), constant_info("const.g")
            assert gravity is not None and gravity.unit == "m³/(kg·s²)"
            assert acceleration is not None and acceleration.unit == "m/s²"
            assert "K/°F" in actions["const.degree_Fahrenheit"].text()
            assert "J/eV" in actions["const.eV"].text()
            assert "Pa/mmHg" in actions["const.mmHg"].text()

            dialog.set_formula_rows([("const", "1"), ("k", "c0 + old")])
            editor = dialog._formula_editor.rows[-1].expression
            editor.setFocus()
            app.processEvents()
            cursor = editor.textCursor()
            cursor.setPosition(5)
            cursor.setPosition(8, QTextCursor.MoveMode.KeepAnchor)
            editor.setTextCursor(cursor)
            actions["const.F"].trigger()
            assert editor.toPlainText() == "c0 + const.F"
            dialog._update_channel_menu()
            channel_menu = dialog._insert_channel.menu()
            assert channel_menu is not None and "const" not in [action.text() for action in channel_menu.actions()]

            editor.setPlainText("𝛼 + const.k + const.degree_Fahrenheit + const.not_available")
            app.processEvents()
            text = editor.toPlainText()
            for token, unit in (("const.k", "J/K"), ("const.degree_Fahrenheit", "K/°F"), ("const.not_available", "")):
                for offset in (1, len(token) - 1):
                    index = text.index(token) + offset
                    cursor = editor.textCursor()
                    cursor.setPosition(len(text[:index].encode("utf-16-le")) // 2)
                    rect = editor.cursorRect(cursor)
                    position = QPoint(rect.x() + 1, rect.center().y())
                    hints.clear()
                    QApplication.sendEvent(editor.viewport(), QHelpEvent(QEvent.Type.ToolTip, position, editor.viewport().mapToGlobal(position)))
                    if unit:
                        assert hints and token in hints[-1] and unit in hints[-1]
                    else:
                        assert not hints
            assert constant_at("otherconst.k", 8) is None
            assert constant_at("const.k.real", 5) is None
            assert constant_at("const.K", 3) is None
        finally:
            dialog.close()
            dialog.deleteLater()
            app.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_formula_constant_prefix_format_preserves_source_and_diagnostics():
    """仅有效常数前缀缩小，复制原文、字号变化及诊断清除不影响草稿。"""
    from plotlib_gui.panels.formula_editor import _FormulaInput

    app = create_application(["test"])
    editor = _FormulaInput(expression=True)
    try:
        editor.setStyleSheet("QTextEdit#formulaInput { font-size: 13px; }")
        editor.resize(180, 100)
        editor.show()
        editor.setPlainText("𝛼 + const . F + const.K + const.k.real + const.milli")
        app.processEvents()
        text = editor.toPlainText()
        invalid_start = text.index("const.K")
        changes = []
        editor.textChanged.connect(lambda: changes.append(editor.toPlainText()))

        def formats():
            return editor.document().firstBlock().layout().formats()

        marks = formats()
        assert [(mark.start, mark.length) for mark in marks] == [
            (len(text[:text.index("const . F")].encode("utf-16-le")) // 2, len("const . ")),
            (len(text[:text.index("const.milli")].encode("utf-16-le")) // 2, len("const.")),
        ]
        assert all(mark.format.foreground().color().name() == "#94a3b8" for mark in marks)
        assert all(mark.format.property(QTextFormat.Property.FontPixelSize) == 10 for mark in marks)

        editor.selectAll()
        editor.copy()
        assert QApplication.clipboard().text() == text
        editor.set_diagnostic({"key": "formula.const_unknown", "message": "Unknown constant", "start": invalid_start,
                               "end": invalid_start + len("const.K"), "row": 1, "field": "expression"})
        assert not formats() and editor.extraSelections()[0].cursor.selectedText() == "const.K"
        editor.set_diagnostic(None)
        assert len(formats()) == 2 and not editor.extraSelections()
        editor.setStyleSheet("QTextEdit#formulaInput { font-size: 20px; }")
        app.processEvents()
        assert all(mark.format.property(QTextFormat.Property.FontPixelSize) == 15 for mark in formats())
        assert editor.toPlainText() == text and changes == []
        editor.clear()
        editor.paste()
        app.processEvents()
        assert editor.toPlainText() == text and len(formats()) == 2
        assert changes == ["", text]
    finally:
        editor.close()
        editor.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_formula_rows_use_last_variable_after_returning_to_single():
    """结束分行编辑后重新开始时，输出重新跟随末行变量。"""
    from plotlib_gui.panels.compute import ComputeDialog

    app = create_application(["test"])
    dialog = ComputeDialog()
    try:
        dialog.set_mode("formula")
        dialog.set_formula_rows([("base", "first(c1)"), ("delta", "c1 - base")])
        dialog._formula_outputs.set_selected(["base"])
        sheet = dialog._formula_editor
        first, last = sheet.rows
        last.variable.clear()
        last.expression.clear()
        QTest.keyClick(last.variable, Qt.Key.Key_Backspace)
        first.variable.clear()
        assert sheet.single and dialog._formula_outputs.isHidden()

        first.variable.setPlainText("origin")
        QTest.keyClick(first.expression, Qt.Key.Key_Return)
        second = sheet.rows[1]
        second.variable.setPlainText("shift")
        second.expression.setPlainText("c1 - origin")
        assert dialog._formula_outputs.selected() == {"shift"}
    finally:
        dialog.close()
        dialog.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_compute_preview_filters_inputs_and_results_without_changing_submission():
    """默认按本次计算筛选，重试还原筛选，查看范围独立于创建范围。"""
    from plotlib_gui.panels.compute import ComputeDialog

    app = create_application(["test"])
    dialog = ComputeDialog()
    try:
        dialog.set_operations([
            {"name": "normalize", "needs_x": False, "mode": "append", "parameters": []},
            {"name": "derivative", "needs_x": True, "mode": "append", "parameters": []},
            {"name": "reduce", "needs_x": False, "mode": "extract", "parameters": []},
        ])
        dialog.set_source({"id": 4, "name": "runs.csv"}, [{"id": 2, "name": "A"}, {"id": 5, "name": "B"}],
                          [{"id": 0, "unit": "s"}, {"id": 1, "unit": "V"}])
        dialog._channels.set_selected([1])
        # A 的结果 c2 与 B 的原 c2 同号，不能把后者当成结果列。
        preview: ComputePreviewValues = {
            "columns": [
                {"sample": 2, "channel": 0, "title": "A time", "is_result": False},
                {"sample": 2, "channel": 1, "title": "A voltage", "is_result": False},
                {"sample": 2, "channel": 2, "title": "A result", "is_result": True},
                {"sample": 5, "channel": 2, "title": "B unused", "is_result": False},
                {"sample": 5, "channel": 3, "title": "B result", "is_result": True},
            ],
            "rows": [[10, 11, 12, 52, 53]], "row_count": 40, "nonfinite": [],
        }
        model = dialog._table.model()
        assert model is not None

        def visible_values() -> list[str]:
            return [model.index(0, i).data() for i in range(model.columnCount())]

        for operation, expected in (("normalize", ["11", "12", "53"]), ("derivative", ["10", "11", "12", "53"]),
                                    ("reduce", ["12", "53"])):
            dialog.set_operation(operation)
            if operation == "derivative":
                dialog._x.set_value(0)
            values = dialog._values()
            assert values is not None
            payload: ComputePreviewValues = preview
            if operation == "reduce":
                payload = {**preview, "columns": [preview["columns"][i] for i in (2, 4)], "rows": [[12, 53]]}
            dialog.set_preview(values, payload)
            assert visible_values() == expected

        dialog.set_mode("formula")
        for formula, inputs, expected in (("c1 ** 2", [1], ["11", "12", "53"]), ("pi * 2", [], ["12", "53"])):
            dialog._formula.setPlainText(formula)
            dialog.set_formula_check(formula, {"ok": True, "diagnostic": None, "channels": inputs,
                                               "missing": [], "default_title": None})
            values = dialog._values()
            assert values is not None
            dialog.set_preview(values, preview)
            assert visible_values() == expected
            assert dialog._result_sample.selected() == {2, 5}
            assert dialog._result_status.text() == ui_text(
                "compute.preview_rows", shown=1, total=40, columns=len(expected), total_columns=5,
            )
            dialog._result_channel.set_selected([])
            assert dialog._content.currentWidget() is dialog._empty
            assert dialog._empty.text() == ui_text("data_preview.empty_selection")
            assert dialog._create_button.isEnabled()
            dialog._result_channel.set_selected(dialog._result_channel._items)
            dialog._result_sample.set_selected([5])
            assert visible_values() == ["52", "53"] and dialog._create_button.isEnabled()
            dialog.set_preview(values, preview)
            assert visible_values() == expected and dialog._result_sample.selected() == {2, 5}

        dialog._formula.setPlainText("7")
        assert not dialog._result_sample.isEnabled() and not dialog._result_channel.isEnabled()
        assert not dialog._create_button.isEnabled()
    finally:
        dialog.close()
        dialog.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_scale_fields_submit_signed_decimals_to_session(tmp_path):
    """用实际登记表回填默认值，带小数试算和创建，半成品输入不能提交。"""
    from plotlib_gui.forms import compute_request
    from plotlib_gui.panels.compute import ComputeDialog
    from plotlib_gui.session import Session
    from plotlib_gui.views import compute_operation_items, compute_preview_values

    app = create_application(["test"])
    dialog = ComputeDialog()
    try:
        path = tmp_path / "scale.csv"
        path.write_text("Run,V\n,2\n,4\n", encoding="utf-8")
        session = Session()
        source = session.load(path, columns_per_sample=2)
        dialog.set_operations(compute_operation_items())
        dialog.set_source({"id": source, "name": path.name}, [{"id": 0, "name": "Run"}], [{"id": 0, "unit": "V"}])
        dialog.set_operation("scale")
        dialog._channels.set_selected([0])
        index = dialog._operation.findData("scale")
        assert index >= 0 and dialog._operation.itemText(index) == ui_text("compute.op_scale")
        _, factor = dialog._parameters["factor"]
        _, offset = dialog._parameters["offset"]
        assert isinstance(factor, QLineEdit) and isinstance(offset, QLineEdit)
        step = dialog._operation_values()
        assert step is not None and step["params"] == {"factor": 1.0, "offset": 0.0}
        factor.setText("2.5")
        offset.setText("-")
        assert not dialog._preview_button.isEnabled()
        offset.setText("-1")

        def preview(values: ComputeFormValues):
            dialog.set_preview(values, compute_preview_values(session.preview_compute(compute_request(values))))

        created: list[int] = []
        dialog.preview_requested.connect(preview)
        dialog.create_requested.connect(lambda values: created.append(session.compute_dataset(compute_request(values))))
        dialog._preview_button.click()
        assert list(session.datasets) == [source] and dialog._create_button.isEnabled()
        model = dialog._table.model()
        assert model is not None and model.columnCount() == 2
        assert [model.index(row, 1).data() for row in range(2)] == ["4", "9"]
        dialog._create_button.click()
        assert len(created) == 1
        assert session.entry(created[0]).dataset.data.tolist() == [[2.0, 4.0], [4.0, 9.0]]
        assert session.entry(source).dataset.data.tolist() == [[2.0], [4.0]]
    finally:
        dialog.close()
        dialog.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_zero_and_baseline_send_only_active_fields_and_keep_result_titles(tmp_path):
    """按算法发送可见参数，保留分部分标题并在切回单部分时恢复标题草稿。"""
    from plotlib_gui.forms import compute_request
    from plotlib_gui.panels.compute import ComputeDialog
    from plotlib_gui.panels.form_fields import ChoiceField
    from plotlib_gui.session import Session
    from plotlib_gui.views import compute_operation_items, compute_preview_values

    app = create_application(["test"])
    dialog = ComputeDialog()
    try:
        path = tmp_path / "baseline.csv"
        path.write_text("Run,s,V\n,0,0\n,1,1\n,2,7\n,3,3\n,4,4\n,5,5\n", encoding="utf-8")
        session = Session()
        source = session.load(path, columns_per_sample=3)
        dialog.set_operations(compute_operation_items())
        dialog.set_source({"id": source, "name": path.name}, [{"id": 0, "name": "Run"}],
                          [{"id": 0, "unit": "s"}, {"id": 1, "unit": "V"}])
        dialog._channels.set_selected([1])

        def preview(values: ComputeFormValues):
            dialog.set_preview(values, compute_preview_values(session.preview_compute(compute_request(values))))

        dialog.preview_requested.connect(preview)
        dialog.set_operation("zero")
        _, reference = dialog._parameters["at"]
        assert isinstance(reference, ChoiceField) and reference.currentData() == "first"
        assert dialog._x.isHidden() and not reference.isHidden()
        reference.set_value("max")
        dialog._preview_button.click()
        model = dialog._table.model()
        assert model is not None and model.index(0, 1).data() == "-7"
        dialog._title_mode.set_value("custom")
        dialog._edit_title("Voltage shift")

        dialog.set_operation("baseline")
        _, algorithm = dialog._parameters["algorithm"]
        assert isinstance(algorithm, ChoiceField) and algorithm.currentData() == "modpoly"
        assert not dialog._x.isHidden() and dialog._preview_button.isEnabled()
        assert dialog._x.currentData() == "index"
        assert dialog._title_mode.isHidden()
        dialog._x.set_value(0)
        cases = (("modpoly", "degree", 2), ("snip", "half_window", 20), ("arpls", "lam", 1e5),
                 ("linear", "points", 5))
        for method, active, default in cases:
            algorithm.set_value(method)
            assert {name for name, (_, field) in dialog._parameters.items() if not field.isHidden()} == {
                "algorithm", active,
            }
            values = dialog._values()
            assert values is not None and values["title"] is None
            step = values["step"]
            assert step["kind"] == "operation" and step["params"] == {"algorithm": method, active: default}

        _, points = dialog._parameters["points"]
        _, lam = dialog._parameters["lam"]
        assert isinstance(points, QLineEdit) and isinstance(lam, QLineEdit)
        points.setText("")
        assert not dialog._preview_button.isEnabled()
        algorithm.set_value("arpls")
        lam.setText("1.25e3")
        values = dialog._operation_values()
        assert values is not None and values["params"] == {"algorithm": "arpls", "lam": 1250.0}
        assert dialog._preview_button.isEnabled()
        algorithm.set_value("linear")
        points.setText("2")
        dialog._preview_button.click()
        assert dialog._create_button.isEnabled()
        corrected = [float(model.index(row, 2).data()) for row in range(6)]
        assert corrected == pytest.approx([0, 0, 5, 0, 0, 0])
        created: list[int] = []
        dialog.create_requested.connect(lambda values: created.append(session.compute_dataset(compute_request(values))))
        dialog._create_button.click()
        assert session.entry(created[0]).dataset.units == ["s", "V", "V", "baseline(V)"]

        dialog.set_operation("zero")
        restored = dialog._values()
        assert not dialog._title_mode.isHidden() and restored is not None and restored["title"] == "Voltage shift"
    finally:
        dialog.close()
        dialog.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_x_channel_popup_selection_has_dark_background_in_native_style():
    """带徽标行及序号首项在 Windows 原生样式下仍使用主色选中底。"""
    from plotlib_gui.panels.compute import ComputeDialog

    app = create_application(["test"])
    if "windowsvista" not in QStyleFactory.keys():
        pytest.skip("Qt Windows Vista style unavailable")
    original_style = QApplication.style().objectName()
    QApplication.setStyle("windowsvista")
    dialog = ComputeDialog()
    try:
        apply_theme(dialog)
        dialog.set_operations([{"name": "derivative", "needs_x": True, "mode": "append", "parameters": []}])
        dialog.set_source({"id": 1, "name": "runs.csv"}, [{"id": 0, "name": "Run"}],
                          [{"id": 0, "unit": "Time (s)"}, {"id": 2, "unit": "Voltage (V)"}])
        dialog.show()
        dialog._x.showPopup()
        app.processEvents()
        view = dialog._x.view()
        viewport = view.viewport()
        for row in (0, 2):
            index = view.model().index(row, 0)
            view.selectionModel().setCurrentIndex(index, QItemSelectionModel.SelectionFlag.ClearAndSelect)
            app.processEvents()
            rect = view.visualRect(index)
            assert rect.isValid()
            image = QImage(viewport.size() * 2, QImage.Format.Format_ARGB32_Premultiplied)
            image.setDevicePixelRatio(2)
            viewport.render(image)
            assert image.pixelColor(2 * (rect.right() - 8), 2 * rect.center().y()) == QColor("#1e40af")
    finally:
        dialog._x.hidePopup()
        dialog.close()
        dialog.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        QApplication.setStyle(original_style)


def test_compute_dialog_confirms_only_current_preview():
    """用同一组样品试算和确认，输入有改动时旧预览立即失效。"""
    from plotlib_gui.panels.compute import ComputeDialog

    app = create_application(["test"])
    dialog = ComputeDialog()
    try:
        dialog.set_operations([
            {"name": "derivative", "needs_x": True, "mode": "append", "parameters": []},
            {"name": "normalize", "needs_x": False, "mode": "append",
             "parameters": [{"name": "method", "default": "max"}]},
        ])
        dialog.set_source({"id": 42, "name": "runs.csv"}, [{"id": 9, "name": "Run 9"}, {"id": 3, "name": "Run 3"}],
                          [{"id": 0, "unit": "t (s)"}, {"id": 2, "unit": "V"}], selected_samples=[9, 3])
        assert dialog._x.itemData(2, BADGE_LABEL_ROLE) == BadgeLabel("c2", "V")
        requests: list[ComputeFormValues] = []
        saves: list[ComputeFormValues] = []
        dialog.preview_requested.connect(requests.append)
        dialog.create_requested.connect(saves.append)
        assert not dialog._preview_button.isEnabled()
        dialog._channels.set_selected([0, 2])
        assert dialog._preview_button.isEnabled()
        assert dialog._operation_values() == {"kind": "operation", "name": "derivative", "channels": [0, 2],
                                              "x": "index", "params": {}}
        dialog._x.set_value(0)
        dialog._preview_button.click()
        assert requests[-1] == {"dataset": 42, "samples": [9, 3], "title": None,
                                "step": {"kind": "operation", "name": "derivative", "channels": [2],
                                         "x": 0, "params": {}}}

        preview: ComputePreviewValues = {
            "columns": [{"sample": 9, "channel": 3, "title": "dV/dt", "is_result": True}],
            "rows": [[float("nan")], [None]], "row_count": 3,
            "nonfinite": [{"id": 9, "name": "Run 9", "rows": 1}],
        }
        dialog.set_preview(requests[-1], preview)
        model = dialog._table.model()
        assert model is not None and model.rowCount() == 2
        assert [model.index(row, 0).data(Qt.ItemDataRole.DisplayRole) for row in (0, 1)] == ["NaN", "—"]
        dialog.set_dataset_name("renamed.csv")
        assert "renamed.csv" in dialog._source.toolTip()
        assert model.rowCount() == 2 and dialog._create_button.isEnabled()
        dialog._create_button.click()
        assert saves == requests
        dialog.set_mode("formula")
        dialog.set_preview(requests[-1], preview)
        assert not dialog._create_button.isEnabled()
        assert model.rowCount() == 0
        dialog.set_operation("normalize")
        dialog.set_operation("missing")
        assert dialog._mode.currentIndex() == 1
        dialog.set_mode("operation")
        dialog._preview_button.click()
        assert requests[-1]["step"] == {"kind": "operation", "name": "normalize", "channels": [0, 2],
                                         "x": None, "params": {"method": "max"}}
        dialog.set_mode("formula")

        checks: list[tuple[int, object, str]] = []
        dialog.formula_check_requested.connect(lambda dataset, samples, text: checks.append((dataset, samples, text)))
        channels = dialog._insert_channel.menu()
        assert channels is not None
        channels.actions()[1].trigger()
        assert checks[-1] == (42, [9, 3], "c2")
        dialog._formula.setPlainText("ｃ２^2")
        assert checks[-1] == (42, [9, 3], "ｃ２^2")
        dialog.set_formula_check("ｃ２^2", {"ok": False, "diagnostic": {
            "key": "formula.caret", "message": "Use **", "start": 2, "end": 3,
        }, "channels": [], "missing": [], "default_title": None})
        assert dialog._formula.extraSelections()[0].cursor.selectedText() == "^"
        assert not dialog._preview_button.isEnabled()
        dialog._formula.setPlainText("ｃ２**2")
        dialog.set_formula_check("ｃ２**2", {"ok": True, "diagnostic": None, "channels": [2],
                                             "missing": [], "default_title": "V**2"})
        dialog._title_mode.set_value("custom")
        QTest.keyClicks(dialog._title, "Voltage squared")
        dialog._preview_button.click()
        assert requests[-1]["title"] == "Voltage squared"
        dialog._title_mode.set_value("auto")
        assert dialog._title.text() == "" and dialog._title.placeholderText() == "V**2"
        dialog._title_mode.set_value("custom")
        assert dialog._title.text() == "Voltage squared"
        dialog._title_mode.set_value("none")
        dialog._preview_button.click()
        assert requests[-1]["title"] == ""
        assert requests[-1]["step"] == {"kind": "formula", "text": "ｃ２**2"}
        assert not dialog._create_button.isEnabled()
        dialog.set_busy(True)
        assert not dialog._preview_button.isEnabled()
        dialog.set_busy(False)
        assert dialog._preview_button.isEnabled()
    finally:
        dialog.close()
        dialog.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_advanced_formula_scheme_is_opt_in_and_scope_is_omitted():
    """高级公式保留未入组样品；选择方案才加入组路径，撤销选择后旧检查失效。"""
    from plotlib_gui.panels.combine import CombineDialog
    from plotlib_gui.view_types import FormulaCheckValues, GroupSchemeItem, LayeredCheckValues

    app = create_application(["test"])
    dialog = CombineDialog(mode="advanced")
    checks: list[LayeredCheckValues] = []
    dialog.layered_check_requested.connect(checks.append)
    scheme: GroupSchemeItem = {"name": "Partial", "groups": [{"name": "A", "num": [4]}]}
    try:
        apply_theme(dialog)
        dialog.set_source({"id": 7, "name": "Data"}, [{"id": 4, "name": "A"}, {"id": 9, "name": "B"}],
                          [{"id": 0, "unit": "s"}, {"id": 1, "unit": "V"}])
        dialog.show()
        app.processEvents()
        assert dialog._mode.count() == 1 and dialog._mode.tabBar().isHidden()
        assert not dialog._scheme.isEnabled() and not hasattr(dialog, "_steps_button")
        dialog.set_formula_rows([("v", "c1 - previous(c1)", "sample")], outputs=["v"])
        dialog.set_group_schemes([scheme])
        assert checks[-1]["samples"] == [4, 9] and checks[-1]["scope"] is None
        assert checks[-1]["group_scheme"] is None and dialog._scheme.currentText() == ui_text("combine.no_grouping")
        check: FormulaCheckValues = {"ok": True, "diagnostic": None, "channels": [1], "missing": [],
                                     "default_title": "v", "layered": True, "uses_groups": False, "uses_y": False}
        dialog.set_layered_check(checks[-1], check)
        draft = dialog._values()
        assert draft is not None and "scope" not in draft
        dialog.set_formula_rows([("", "")])
        dialog._advanced_example()
        dialog._scheme.setCurrentIndex(1)
        current = checks[-1]
        assert current["outputs"] == ["top"] and current["group_scheme"] == "Partial"
        assert current["rows"] == [("h", "peak_height(c1, c0)", "sample"),
                                   ("d", "max(h) - min(h)", "group"), ("top", "max(d)", "all")]
        dialog._update_channel_menu()
        menu = dialog._insert_channel.menu()
        assert menu is not None
        assert {ui_text("common.sample"), ui_text("common.group")} <= {a.text() for a in menu.actions()}
        dialog.set_group_schemes([])
        dialog.set_layered_check(current, check)
        assert not dialog._preview_button.isEnabled() and dialog._scheme.currentData() is None
    finally:
        dialog.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
