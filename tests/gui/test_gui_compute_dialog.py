"""核对计算窗口的草稿、预览和提交契约。"""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, QItemSelectionModel, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QStyleFactory

from plotlib_gui.i18n import ui_text
from plotlib_gui.theme.item_badge import BADGE_LABEL_ROLE, BadgeLabel
from plotlib_gui.theme.qt_theme import apply_theme
from plotlib_gui.view_types import ComputeFormValues, ComputePreviewValues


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


def test_x_channel_popup_selection_has_dark_background_in_native_style():
    """带徽标行及空白首项在 Windows 原生样式下仍使用主色选中底。"""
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
