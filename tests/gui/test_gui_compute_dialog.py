"""核对计算窗口的草稿、预览和提交契约。"""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, QItemSelectionModel, QPoint, Qt
from PySide6.QtGui import QColor, QHelpEvent, QImage, QTextCursor, QTextFormat
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit, QMenu, QStyleFactory, QToolTip

from plotlib_gui.i18n import ui_text
from plotlib_gui.theme.item_badge import BADGE_LABEL_ROLE, BadgeLabel
from plotlib_gui.theme.qt_theme import apply_theme
from plotlib_gui.view_types import ComputeFormValues, ComputePreviewValues


def test_formula_rows_keyboard_diagnostic_and_submission():
    """核对分行编辑、诊断和输出选择，以及套用通道在试算中的默认可见范围。"""
    from plotlib import FormulaError, parse_formula
    from plotlib_gui.panels.compute import ComputeDialog
    from plotlib_gui.view_types import FormulaCheckValues, FormulaRows

    app = QApplication.instance() or QApplication([])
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
            "dataset": 7, "samples": None, "title": None,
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

    app = QApplication.instance() or QApplication([])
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

    app = QApplication.instance() or QApplication([])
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

    app = QApplication.instance() or QApplication([])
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

    app = QApplication.instance() or QApplication([])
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

    app = QApplication.instance() or QApplication([])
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

    app = QApplication.instance() or QApplication([])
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

    app = QApplication.instance() or QApplication([])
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

    app = QApplication.instance() or QApplication([])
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
