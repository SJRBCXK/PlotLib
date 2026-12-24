"""统一数据集工作台的视图、表格模型和处理表单回归。

覆盖只读及可写模型切换、按物理列筛选、完整表格交换、局部撤销历史与草稿交互，
以及登记参数生成的字段在中英文布局中的默认值和有效性。
列头选择、全选和 Ctrl 导航使用含缺测格、隐藏列及元数据的表格，核对实际选区及原始值位置。
"""

import os

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, QItemSelection, QItemSelectionModel, QPoint, QTimer, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QAbstractButton, QLineEdit, QMessageBox, QSplitter

from plotlib import TableData
from plotlib_gui.app import create_application
from plotlib_gui.i18n import ui_text
from plotlib_gui.main_window import MainWindow
from plotlib_gui.panels.data_views import _CheckFilterButton
from plotlib_gui.panels.editdataset import EditDatasetDialog, _BoundField, _Ranges, _RegisteredOperationFields
from plotlib_gui.panels.edit_table import EditTableModel, EditTablePanel
from plotlib_gui.session import Session
from plotlib_gui.view_types import EditDraftState, EditOperationItem, EditResultValues, EditTableErrorValues, EditTitleIssueValues, WorkbenchTableValues
from plotlib_gui.views import dataset_items, edit_operation_items
from plotlib_gui.wiring import Wiring

from conftest import write_samples_file


@pytest.fixture
def app():
    application = create_application(["test"])
    yield application
    for widget in QApplication.topLevelWidgets():
        # 工作表的下拉和右键菜单由父窗口销毁，避免重复排入子窗口的删除事件。
        if widget.parentWidget() is None:
            widget.hide()
            widget.deleteLater()
    application.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    application.processEvents()


def _state(*, locked=False, dirty=False) -> EditDraftState:
    return {
        "base": {"id": 3, "name": "A.csv"}, "locked": locked, "dirty": dirty,
        "can_undo": dirty, "can_redo": False, "samples": [{"id": 4, "name": "A"}],
        "channels": [{"id": 0, "unit": "V"}], "point_sources": [], "datasets": [], "points_reason": None,
        "history": [], "history_index": 0,
        "table_type": "dataset", "title_issue": None, "channel_titles": [],
    }


def _result() -> EditResultValues:
    return {"columns": [{"sample": 4, "channel": 0, "title": "V", "sample_name": "A"}], "column_names": ["A"],
            "row_count": 2, "reader": lambda row, sample, channel: float(row), "sample_rows": {4: 2},
            "starts": {}, "ends": {}, "undetected": [], "x": None, "father": [0], "initial": [0], "range_labels": {}}


def _table() -> TableData:
    return TableData((4,), ("A",), ("V",), (0,), (0,), np.array([[1.], [2.]]))


def test_output_table_workbench_conversion_and_title_variants(app, monkeypatch):
    """工作台保留列筛选，标题冲突限制保存与转换，改格后允许校验，撤回后恢复限制。"""
    state, result = _state(dirty=True), _result()
    state["samples"].append({"id": 7, "name": "B"})
    result["columns"].append({"sample": 7, "channel": 0, "title": "I", "sample_name": "B"})
    result["column_names"].append("B")
    result["father"].append(1)
    result["initial"].append(1)
    dialog = EditDatasetDialog()
    dialog.set_preview(3, "Runs", result, selected_samples=[4])
    converts, exports = [], []
    dialog.convert_requested.connect(converts.append)
    dialog.export_requested.connect(lambda: exports.append(True))
    dialog._convert.click()
    assert converts == ["output"] and dialog.visible_columns() == [0]
    issue: EditTitleIssueValues = {"message": "V and I differ", "column": 1, "sample": 7, "channel": 0,
                                   "expected": "V", "unit": "I"}
    state.update(table_type="output", title_issue=issue,
                 channel_titles=[{"id": 0, "titles": [("V", [4]), ("I", [7])], "missing": []}])
    dialog.set_draft(state, result)
    assert dialog._table_type_label.text() == ui_text("editdataset.table_type_output")
    assert not dialog._save.isEnabled() and dialog._export.isEnabled() and not dialog._convert.isEnabled()
    dialog._export.click()
    assert exports == [True]
    dialog._locate_issue.click()
    assert dialog.visible_columns() is None and dialog._editor.table.currentIndex().column() == 1
    assert dialog._editor.table.currentIndex().row() == 2

    state["locked"] = True
    dialog.set_draft(state, result)
    dialog.set_table(TableData((4, 7), ("A", "B"), ("V", "I"), (0, 1), (0, 1), np.array([[1., 2.], [3., 4.]])))
    model = dialog._editor.model
    assert model is not None
    assert not dialog._save.isEnabled() and not dialog._convert.isEnabled()
    assert model.setData(model.index(2, 1), "V", Qt.ItemDataRole.EditRole)
    assert dialog._save.isEnabled() and dialog._convert.isEnabled()
    assert model.setData(model.index(2, 1), "I", Qt.ItemDataRole.EditRole)
    assert not dialog._save.isEnabled() and not dialog._convert.isEnabled()
    state["locked"] = False
    dialog.set_draft(state, result)

    op = next(item for item in edit_operation_items() if item["name"] == "set_units")
    fields = _RegisteredOperationFields(op, state, result)
    _, title, unify = next(iter(next(iter(fields._mappings.values())).values()))
    assert unify is not None and not unify.isChecked() and not title.isEnabled() and fields.value() is None
    unify.setChecked(True)
    payload = fields.value()
    assert payload is not None and next(iter(payload["params"].values())) == {0: ""}
    title.setText("Voltage")
    payload = fields.value()
    assert payload is not None and next(iter(payload["params"].values())) == {0: "Voltage"}
    state["title_issue"] = None
    dialog.set_draft(state, result)
    assert dialog._save.isEnabled() and dialog._convert.isEnabled()
    dialog._convert.click()
    assert converts[-1] == "dataset"

    expected = QMessageBox.ButtonRole.RejectRole

    def choose(box):
        button = next(button for button in box.buttons() if box.buttonRole(button) == expected)
        button.click()
        return 0

    monkeypatch.setattr(QMessageBox, "exec", choose)
    assert not dialog.confirm_output(issue)
    expected = QMessageBox.ButtonRole.AcceptRole
    assert dialog.confirm_output(issue)
    expected = QMessageBox.ButtonRole.YesRole
    assert dialog.confirm_close(False, True) == "export"


def test_registered_processing_form(app):
    """登记名和参数类型决定表单，实际提交保持默认值、编号与选择顺序。"""
    state, result = _state(), _result()
    state["datasets"] = [{"id": 8, "name": "B.csv"}]
    state["channels"].append({"id": 2, "unit": "A"})
    operations: list[EditOperationItem] = [
        {"name": "custom", "parameters": [
            {"name": "other", "type": "dataset", "optional": False},
            {"name": "x", "type": "channel", "optional": False, "default": 2},
            {"name": "channels", "type": "channels", "optional": True, "default": None,
             "none_means": "all", "exclude": "x"},
            {"name": "low", "type": "number", "optional": True, "default": None},
            {"name": "descending", "type": "bool", "optional": False, "default": True},
            {"name": "how", "type": "choice", "optional": False, "choices": ["all", "any"], "default": "any"},
        ]},
        {"name": "delete_rows", "parameters": [
            {"name": "ranges", "type": "row_ranges", "optional": False},
            {"name": "samples", "type": "samples", "optional": True, "none_means": "all", "default": None},
        ]},
    ]
    dialog = EditDatasetDialog()
    dialog.set_preview(3, "A.csv", result)
    dialog.set_operations(operations)
    dialog.set_draft(state, result)
    fields = dialog._fields
    assert isinstance(fields, _RegisteredOperationFields)
    expected = {"kind": "operation", "name": "custom", "params": {
        "other": 8, "x": 2, "channels": None, "low": None, "descending": True, "how": "any",
    }}
    assert fields.value() == expected
    requests = []
    dialog.apply_requested.connect(requests.append)
    dialog._apply.click()
    assert requests == [expected]
    selection = fields._fields["channels"]
    assert isinstance(selection, _CheckFilterButton)
    selection.set_selected([2])
    assert not dialog._apply.isEnabled()
    selection.set_selected([0])
    partial = fields.value()
    assert partial is not None and partial["params"]["channels"] == [0]
    dialog._operation.set_value("delete_rows")
    assert dialog._fields is not None
    assert dialog._fields.value() == {"kind": "operation", "name": "delete_rows",
                                     "params": {"ranges": [(1, 1)], "samples": None}}
    dialog.set_operations([])
    assert not dialog._apply.isEnabled()


def test_registered_builtin_forms(app):
    """同一组控件覆盖全部内置处理登记，保留既有的特殊参数口径。"""
    state, result = _state(), _result()
    state["datasets"] = [{"id": 8, "name": "B.csv"}]
    state["channels"].append({"id": 2, "unit": "A"})
    state["samples"].append({"id": 7, "name": "B"})
    names = ("trim_rows", "delete_rows", "delete_channels", "pick_channels", "pick_samples", "insert_index",
             "set_units", "rename_samples", "mask_rows", "sort_rows", "drop_empty_rows", "split_channels",
             "join_samples", "join_columns")
    operations = {item["name"]: item for item in edit_operation_items()}
    for name in names:
        fields = _RegisteredOperationFields(operations[name], state, result)
        if name == "trim_rows":
            start, end = fields._fields["start"], fields._fields["end"]
            assert isinstance(start, _BoundField) and isinstance(end, _BoundField)
            start.mode.set_value("row")
            start.number.set_number(2)
            end.mode.set_value("length")
            end.number.set_number(3)
            payload = fields.value()
            assert payload is not None and payload["params"] == {
                "start": {"kind": "row", "row": 2}, "end": {"kind": "unbounded"}, "length": 3,
                "channels": None, "x": "index",
            }
        elif name == "delete_channels":
            payload = fields.value()
            assert payload is not None and all(value is None for value in payload["params"].values())
            units = fields._fields["units"]
            assert isinstance(units, _CheckFilterButton)
            units.set_selected([""])
            channels, names_field = fields._fields["channels"], fields._fields["names"]
            assert isinstance(channels, _CheckFilterButton) and isinstance(names_field, _CheckFilterButton)
            channels.set_selected([0])
            names_field.set_selected(["A"])
            payload = fields.value()
            assert payload is not None and payload["params"] == {
                "samples": None, "channels": [0], "units": [""], "names": ["A"],
            }
        elif name in ("set_units", "rename_samples"):
            assert fields.value() is None
            mapping = next(iter(fields._mappings.values()))
            next(iter(mapping.values()))[1].setText("")
            payload = fields.value()
            assert payload is not None and next(iter(payload["params"].values())) == {next(iter(mapping)): ""}
        else:
            payload = fields.value()
            assert payload is not None and payload["name"] == name
            if name in ("join_samples", "join_columns"):
                assert payload["params"] == {"other": 8}
        fields.deleteLater()


def test_join_operations_require_another_dataset(app):
    """没有拼接候选时禁用登记的必填数据集操作，候选恢复后重新启用。"""
    dialog = EditDatasetDialog()
    state, result = _state(), _result()
    dialog.set_preview(3, "A.csv", result)
    dialog.set_operations(edit_operation_items())

    def enabled(name):
        row = dialog._operation.findData(name)
        assert row >= 0
        model = dialog._operation.model()
        return bool(model.flags(model.index(row, 0)) & Qt.ItemFlag.ItemIsEnabled)

    dialog.set_draft(state, result)
    assert not enabled("join_samples") and not enabled("join_columns") and enabled("trim_rows")
    state["datasets"] = [{"id": 8, "name": "B.csv"}]
    dialog.set_draft(state, result)
    assert enabled("join_samples") and enabled("join_columns")
    dialog._operation.set_value("join_columns")
    assert dialog._operation.currentData() == "join_columns"
    state["datasets"] = []
    dialog.set_draft(state, result)
    assert dialog._operation.currentData() == "trim_rows" and not enabled("join_columns")


def test_registered_processing_wires_to_session(app, tmp_path):
    """真实入口生成登记式表单，按钮执行处理、拼接并保存来源说明。"""
    session = Session()
    source = session.load(write_samples_file(tmp_path / "a.csv", ["X", "Y"], {
        "A": [[3, 30], [1, 10], [2, 20], [4, 40]],
    }), 3)
    other = session.load(write_samples_file(tmp_path / "b.csv", ["X", "Y"], {
        "A": [[0, 100], [1, 200], [2, 300]],
    }), 3)
    window = MainWindow()
    Wiring(session, window)
    window.dataset_list.set_current(source)
    window.edit_dataset_requested.emit()
    dialog = window.findChild(EditDatasetDialog)
    assert dialog is not None and dialog._state is not None
    assert dialog._state["datasets"] == [{"id": other, "name": "b.csv"}]

    dialog._operation.set_value("sort_rows")
    assert isinstance(dialog._fields, _RegisteredOperationFields)
    dialog._apply.click()
    dialog._operation.set_value("mask_rows")
    fields = dialog._fields
    assert isinstance(fields, _RegisteredOperationFields)
    for name, text in (("low", "2"), ("high", "3")):
        field = fields._fields[name]
        assert isinstance(field, QLineEdit)
        field.setText(text)
    dialog._apply.click()
    dialog._operation.set_value("join_columns")
    assert dialog._fields is not None and dialog._fields.value() == {
        "kind": "operation", "name": "join_columns", "params": {"other": other},
    }
    dialog._apply.click()
    state = dialog._state
    assert state is not None and [item["kind"] for item in state["history"]] == ["sort_rows", "mask_rows", "join_columns"]
    summaries = [item["summary"] for item in state["history"]]
    dialog._save.click()
    saved = session.entry(max(session.datasets))
    np.testing.assert_array_equal(saved.dataset.data, [[2, 20, 0, 100], [3, 30, 1, 200], [np.nan, np.nan, 2, 300]])
    assert list(saved.dataset.father_idx)[-2:] == [-1, -1]
    detail = next(item.get("source", "") for item in dataset_items(session) if item["id"] == saved.id)
    assert all(summary in detail for summary in summaries)


def test_workbench_shared_readonly_table(app):
    """大表按需读取，锁定与解锁共用视图、编号和物理列筛选。"""
    panel = EditTablePanel()
    reads: list[tuple[int, int, int]] = []

    def read(row: int, sample: int, channel: int) -> float:
        reads.append((row, sample, channel))
        return sample * 100 + channel * 10 + row + 0.1234567890123

    values: WorkbenchTableValues = {
        "columns": [{"sample": 4, "channel": 0, "title": "V"},
                    {"sample": 7, "channel": 0, "title": "A"},
                    {"sample": 7, "channel": 1, "title": "B"}],
        "column_names": ["A", "B", "B"], "father": [2, 5, -1], "initial": [0, 1, -1],
        "row_count": 10000, "reader": read,
    }
    panel.set_preview(values, reset=True, selected_samples=[7])
    view = panel.table
    model = view.model()
    assert model is not None and model.rowCount() == 10005
    assert len(reads) < 100
    assert view.isColumnHidden(0) and not view.isColumnHidden(2)
    assert panel._filter_tab is not None
    assert panel._filter_tab.text() == ui_text("editdataset.workbench_filter_active", visible=2, total=3)
    assert model.headerData(5, Qt.Orientation.Vertical) == "1"
    assert model.headerData(2, Qt.Orientation.Horizontal) == "3    c1"
    assert view.horizontalHeader().defaultSectionSize() == 156 and view.rowHeight(5) == 30
    assert model.data(model.index(8, 2)) == f"{read(3, 7, 1):.12g}"
    assert not panel._header.sample_boundary(1) and not panel._header.sample_boundary(2)
    panel._sample_filter.set_selected([4, 7])
    assert panel._header.sample_boundary(1) and not panel._header.sample_boundary(2)
    assert panel._filter_tab.text() == ui_text("editdataset.workbench_filter")
    panel._sample_filter.set_selected([7])
    assert model.data(model.index(3, 1)) == "6"
    assert model.data(model.index(3, 1), Qt.ItemDataRole.EditRole) == "5"
    index = model.index(8, 2)
    view.setCurrentIndex(index)
    assert panel._cell_entry.isReadOnly()
    assert panel._cell_entry.text() == str(read(3, 7, 1))
    assert not panel._actions["paste"].isEnabled()
    copied = []
    panel.copy_table_requested.connect(lambda: copied.append(True))
    panel._command("copy_table")
    assert copied == [True]
    numbers = np.zeros((10, 3))
    numbers[3, 2] = read(3, 7, 1)
    table = TableData((4, 7, 7), ("A", "B", "B"), ("V", "A", "B"), (2, 5, -1), (0, 1, -1), numbers)
    panel.set_table(table)
    assert panel.table is view and panel.model is not None
    assert panel.model.data(panel.model.index(3, 1)) == "6"
    assert panel.model.data(panel.model.index(8, 2)) == f"{numbers[3, 2]:.12g}"
    panel.model.setData(panel.model.index(5, 2), "invalid")
    raw = panel.model.table_value()
    assert isinstance(raw, str) and "father\t2\t5\t-1" in raw
    panel.model.undo_stack.undo()
    assert view.currentIndex().column() == 2 and view.currentIndex().row() == 8
    assert not panel._cell_entry.isReadOnly()
    panel.set_preview(values)
    assert panel.table is view and view.isColumnHidden(0) and not view.isColumnHidden(2)
    assert panel._cell_entry.isReadOnly()
    dialog = EditDatasetDialog()
    dialog.set_operations(edit_operation_items())
    dialog.set_preview(3, "A.csv", values, selected_samples=[7])
    workbench = dialog._editor.table
    assert dialog._edit.isEnabled() and workbench.isColumnHidden(0)
    dialog.set_table(table)
    assert dialog._editor.table is workbench and dialog._finish.isEnabled()
    assert isinstance(dialog.table_value(), TableData)
    result: EditResultValues = {**_result(), **values}
    dialog.set_draft(_state(dirty=True), result)
    assert dialog._editor.table is workbench and workbench.isColumnHidden(0)
    assert dialog._save.isEnabled()


def test_workbench_filtered_editing(app):
    """筛选态粘贴、增删列、元数据编辑及撤销重做保护隐藏列和来源。"""
    panel = EditTablePanel()
    samples = (4, 7, 4, 7)
    data = np.arange(12, dtype=float).reshape(3, 4)
    values: WorkbenchTableValues = {
        "columns": [{"sample": sample, "channel": channel, "title": "V"}
                    for sample, channel in zip(samples, (0, 0, 1, 1))],
        "column_names": ["A", "B", "A", "B"], "father": [0, 1, 2, 3], "initial": [0, 1, 2, 3],
        "row_count": 3, "reader": lambda r, s, c: float(data[r, (0 if s == 4 else 1) + 2 * c]),
    }
    panel.set_preview(values, reset=True, selected_samples=[4])
    panel.set_table(TableData(samples, ("A", "B", "A", "B"), ("V",) * 4,
                              (0, 1, 2, 3), (0, 1, 2, 3), data))
    model = panel.model
    assert model is not None
    view = panel.table
    assert panel._filters.isEnabled() and panel._visible_columns(0, 3) == [0, 2]
    view.setCurrentIndex(model.index(5, 0))
    panel._paste("80\t82\t84", 5, 0)
    result = model.table_value()
    assert isinstance(result, TableData)
    np.testing.assert_array_equal(result.values[0], [80., 1., 82., 3., 84.])
    assert result.samples == (4, 7, 4, 7, 4) and result.father == (0, 1, 2, 3, -1)
    assert panel._visible_columns(0, 4) == [0, 2, 4]
    model.undo_stack.undo()
    assert panel._visible_columns(0, 3) == [0, 2]
    model.undo_stack.redo()
    assert panel._visible_columns(0, 4) == [0, 2, 4]
    view.selectionModel().select(QItemSelection(model.index(5, 0), model.index(5, 4)),
                                 QItemSelectionModel.SelectionFlag.ClearAndSelect)
    panel._command("copy")
    assert app.clipboard().text().strip().split("\t") == ["80", "82", "84"]
    panel._command("delete_columns")
    remaining = model.table_value()
    assert isinstance(remaining, TableData) and remaining.father == (1, 3)
    np.testing.assert_array_equal(remaining.values, data[:, [1, 3]])
    assert panel._visible_columns(0, 1) == [0, 1]
    model.undo_stack.undo()
    result = model.table_value()
    assert isinstance(result, TableData) and result.father == (0, 1, 2, 3, -1)
    panel._sample_filter.set_selected([4])
    view.setCurrentIndex(model.index(5, 0))
    panel._command("clear_rows")
    cleared = model.table_value()
    assert isinstance(cleared, TableData)
    assert np.isnan(cleared.values[0, [0, 2, 4]]).all()
    np.testing.assert_array_equal(cleared.values[0, [1, 3]], [1., 3.])
    model.undo_stack.undo()
    panel._command("delete_rows")
    truncated = model.table_value()
    assert isinstance(truncated, TableData)
    np.testing.assert_array_equal(truncated.values[:, [1, 3]], data[1:, [1, 3]])
    assert panel._actions["delete_rows"].text() == ui_text("editdataset.workbench_hidden_rows", action=ui_text("editdataset.table_delete_rows"))
    model.undo_stack.undo()
    model.setData(model.index(0, 0), "invalid")
    assert not view.isColumnHidden(0)
    panel.set_error({"key": "bad", "field": "data", "message": "bad", "row": 0, "column": 1})
    assert not view.isColumnHidden(1) and view.currentIndex().column() == 1
    panel._sample_filter.set_selected([])
    assert panel._visible_columns(0, 4) == [] and not panel._actions["clear"].isEnabled()
    panel._sample_filter.set_selected([4])
    visible = panel._visible_columns(0, model.columnCount() - 1)
    model.resize_axis(0, 0, 3, insert=False)
    app.clipboard().setText("99")
    assert panel._actions["paste"].isEnabled()
    panel._command("paste")
    assert model.rowCount() == 6 and model.text(5, visible[0]) == "99"
    assert model.text(5, 1) == ""


def test_workbench_processing_controls(app):
    """处理区及解锁联动、分隔宽度、上下文页签和闭区间表单共同工作。"""
    dialog = EditDatasetDialog()
    dialog.set_operations(edit_operation_items())
    result = _result()
    dialog.set_preview(3, "A.csv", result)
    assert isinstance(dialog._body, QSplitter)
    assert dialog._body.count() == 2 and not dialog._body.childrenCollapsible()
    context = dialog._editor._context_toolbar
    assert context.stack.currentIndex() == 0
    assert context.isAncestorOf(dialog._processing) and context.isAncestorOf(dialog._edit)
    assert context.isAncestorOf(dialog._finish)
    mode_requests = []

    def unlock():
        mode_requests.append("unlock")
        dialog.set_table(_table())

    def open_processing():
        mode_requests.append("open")
        dialog.set_processing_visible(True)

    dialog.table_edit_requested.connect(unlock)
    dialog._processing.click()
    assert not mode_requests and not dialog._processing.isChecked()
    dialog.processing_requested.connect(open_processing)
    dialog.processing_closed.connect(lambda: dialog.set_processing_visible(False))
    dialog._processing.click()
    assert mode_requests == ["open", "unlock"] and dialog._editing
    assert context.stack.currentIndex() == 1
    dialog._processing.click()
    assert not dialog._processing.isChecked() and dialog._editing
    dialog._processing.click()
    assert mode_requests == ["open", "unlock", "open"]
    state = _state(locked=True)
    state["history"] = [{"kind": "delete_rows", "summary": "delete row 1"}]
    dialog.set_draft(state, result)
    dialog.set_table(_table())
    dialog.set_processing_visible(True)
    assert context.stack.currentIndex() == 1 and dialog._processing.isChecked()
    context.select(0)
    assert context.stack.currentIndex() == 0
    context._group.button(1).click()
    assert context.stack.currentIndex() == 1
    assert dialog._processing.text() == ui_text("editdataset.workbench_processing")
    dialog.set_processing_visible(False)
    assert not dialog._processing.isChecked() and dialog._processing.text() == ui_text("editdataset.workbench_processing")
    dialog.set_processing_visible(True)
    assert dialog._left.isEnabled() and dialog._apply.isEnabled()
    assert dialog._redo.isEnabled() and not dialog._save.isEnabled()
    dialog._editor._cell_entry.setText("4.5")
    assert not dialog._redo.isEnabled() and dialog._undo.isEnabled() and dialog._save.isEnabled()
    dialog._editor.commit_editor()
    dialog._editor._command("undo")
    assert dialog._redo.isEnabled() and not dialog._save.isEnabled()
    dialog._operation.set_value("delete_rows")
    fields = dialog._fields
    assert isinstance(fields, _RegisteredOperationFields)
    assert fields.value() == {"kind": "operation", "name": "delete_rows",
                              "params": {"ranges": [(1, 1)], "samples": None}}
    ranges = fields._fields["ranges"]
    assert isinstance(ranges, _Ranges)
    dialog.show()
    app.processEvents()
    sizes = dialog._body.sizes()
    dialog._body.setSizes([sizes[0] + 60, sizes[1] - 60])
    app.processEvents()
    resized = dialog._body.sizes()
    assert resized[0] > sizes[0] and resized[1] < sizes[1]
    dialog.set_processing_visible(False)
    app.processEvents()
    assert dialog._body.sizes()[0] == 0
    dialog.set_processing_visible(True)
    app.processEvents()
    assert abs(dialog._body.sizes()[0] - resized[0]) <= 2
    dialog._body.setSizes(sizes)
    app.processEvents()
    label_item = fields.form.itemAtPosition(1, 0)
    assert label_item is not None
    label = label_item.widget()
    assert label is not None
    label_y = label.y()
    ranges._add()
    app.processEvents()
    assert label.y() == label_y
    ranges._remove(ranges._fields[-1][0])
    _, start, end = ranges._fields[0]
    start.setText("0")
    assert fields.value() is None and not dialog._apply.isEnabled()
    start.setText("2")
    end.setText("4")
    assert fields.value() == {"kind": "operation", "name": "delete_rows", "params": {"ranges": [(2, 4)], "samples": None}}
    requests = []
    dialog.apply_requested.connect(requests.append)
    dialog._apply.click()
    assert requests == [fields.value()]
    dialog._operation.set_value("trim_rows")
    assert fields.isHidden()
    fields = dialog._fields
    assert isinstance(fields, _RegisteredOperationFields)
    end_bound = fields._fields["end"]
    assert isinstance(end_bound, _BoundField)
    app.processEvents()
    label_item = fields.form.itemAtPosition(2, 0)
    assert label_item is not None
    label = label_item.widget()
    assert label is not None
    label_y = label.y()
    end_bound.mode.set_value("row")
    app.processEvents()
    assert label.y() == label_y
    end_bound.number.setText("0")
    assert fields.value() is None
    end_bound.mode.set_value("length")
    assert fields.value() is not None
    dialog._editor.select_context(editing=False)
    dialog.set_draft(state, result)
    dialog.set_table(_table())
    assert context.stack.currentIndex() == 0
    dialog.hide()


def test_edit_window_state_and_submission(app):
    """草稿历史控制处理和保存可用性，解锁不阻断草稿级操作。"""
    dialog = EditDatasetDialog()
    dialog.set_operations(edit_operation_items())
    result = _result()
    dialog.set_preview(3, "A.csv", result)
    dialog.set_draft(_state(), result)
    assert not dialog._save.isEnabled()
    dirty = _state(dirty=True)
    dirty["history"] = [{"kind": "delete_rows", "summary": "delete row 1"}]
    dirty["history_index"] = 1
    dialog.set_draft(dirty, result)
    assert dialog._save.isEnabled() and dialog._undo.isEnabled()
    dialog.set_table(_table())
    assert dialog._save.isEnabled() and dialog._undo.isEnabled()
    assert not dialog.table_changed()
    submitted = []
    dialog.table_finish_requested.connect(submitted.append)
    dialog._finish.click()
    assert isinstance(submitted[0], TableData)
    dialog.set_draft(dirty, result)
    assert dialog._save.isEnabled()


def test_edit_window_close_choices_and_pending_editor(app):
    """当前格文本先提交，关闭确认支持保存、放弃和继续编辑。"""
    dialog = EditDatasetDialog()
    dialog.set_operations(edit_operation_items())
    dialog.set_preview(3, "A.csv", _result())
    dialog.set_draft(_state(), _result())
    assert dialog.table_value() is None
    dialog.set_table(_table())
    dialog.show()
    app.processEvents()
    model = dialog._editor.model
    assert model is not None
    table = dialog._editor.table
    index = model.index(5, 0)
    table.setCurrentIndex(index)
    table.edit(index)
    app.processEvents()
    editor = table.indexWidget(index)
    assert isinstance(editor, QLineEdit)
    editor.setText("invalid")
    assert dialog.table_changed()
    value = dialog.table_value()
    assert isinstance(value, str) and "invalid" in value
    submitted = []
    dialog.table_finish_requested.connect(submitted.append)
    dialog._finish_table()
    assert submitted == [value]

    for can_save, role, expected in (
        (True, QMessageBox.ButtonRole.AcceptRole, "save"),
        (True, QMessageBox.ButtonRole.DestructiveRole, "discard"),
        (True, QMessageBox.ButtonRole.RejectRole, "keep"),
        (False, QMessageBox.ButtonRole.RejectRole, "keep"),
    ):
        errors = []

        def choose():
            box = dialog.findChild(QMessageBox)
            try:
                assert box is not None
                assert box.defaultButton() is box.escapeButton()
                assert any(box.buttonRole(button) == QMessageBox.ButtonRole.AcceptRole for button in box.buttons()) == can_save
                button = next(button for button in box.buttons() if box.buttonRole(button) == role)
                handle = box.windowHandle()
                assert handle is not None
                QTest.mouseClick(handle, Qt.MouseButton.LeftButton,
                                 Qt.KeyboardModifier.NoModifier, button.mapTo(box, button.rect().center()))
            except Exception as error:
                errors.append(error)
                if box is not None:
                    box.reject()

        QTimer.singleShot(0, choose)
        assert dialog.confirm_close(can_save) == expected
        assert not errors
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_edit_model_preserves_raw_values_and_undo(app):
    """原值精度与非法文本保留，结构和单元格修改均可撤销。"""
    model = EditTableModel(_table())
    cell = model.index(5, 0)
    assert not model.flags(model.index(3, 0)) & Qt.ItemFlag.ItemIsEditable
    assert model.setData(cell, "1.2345678901234567")
    result = model.table_value()
    assert isinstance(result, TableData)
    assert result.values[0, 0] == 1.2345678901234567
    model.undo_stack.undo()
    assert not model.changed()
    model.setData(cell, "invalid")
    assert isinstance(model.table_value(), str)
    model.undo_stack.undo()
    model.resize_axis(0, 2, 1, insert=True)
    result = model.table_value()
    assert isinstance(result, TableData)
    assert result.values.shape == (3, 1)
    model.undo_stack.undo()
    assert not model.changed()


def test_edit_model_protects_dataset_structure_and_rejects_partial_paste(app):
    """严格数据集保护元数据和列结构，局部粘贴失败时不产生部分改动或撤销项。"""
    panel = EditTablePanel()
    panel.set_table(_table(), table_type="dataset")
    model = panel.model
    assert model is not None
    for row in range(5):
        index = model.index(row, 0)
        assert not model.flags(index) & Qt.ItemFlag.ItemIsEditable
        assert not model.setData(index, "7")
    model.edit_cells({(2, 0): "Other", (5, 0): "9"})
    model.resize_axis(1, 1, 1, insert=True)
    model.resize_axis(1, 0, 1, insert=False)
    model.delete_columns([0])
    panel._paste("3\t4\n5\t6", 6, 0)
    panel._paste("Other\n9", 2, 0)
    assert not model.changed() and model.undo_stack.count() == 0
    assert model.columnCount() == 1 and model.rowCount() == 7

    panel._paste("3\n5", 6, 0)
    value = model.table_value()
    assert isinstance(value, TableData)
    assert value.units == ("V",) and value.father == (0,)
    np.testing.assert_array_equal(value.values[:, 0], [1., 3., 5.])
    model.undo_stack.undo()
    assert not model.changed()

    panel.set_table(_table(), table_type="output")
    output = panel.model
    assert output is not None
    assert output.setData(output.index(2, 0), "Other")
    assert not output.setData(output.index(3, 0), "7")
    output.resize_axis(1, 1, 1, insert=True)
    assert output.columnCount() == 2
    output.delete_columns([0])
    assert output.columnCount() == 1
    output.undo_stack.undo()
    output.undo_stack.undo()
    output.undo_stack.undo()
    assert not output.changed()


def test_clipboard_can_extend_table(app):
    """输出表的普通及空表粘贴可追加结构。"""
    state, result = _state(), _result()
    state["table_type"] = "output"
    dialog = EditDatasetDialog()
    dialog.set_operations(edit_operation_items())
    dialog.set_preview(3, "A.csv", result)
    dialog.set_draft(state, result)
    dialog.set_table(_table())
    model = dialog._editor.model
    assert model is not None
    dialog._editor.table.setCurrentIndex(model.index(6, 0))
    app.clipboard().setText("3\t4\n5\t6\n")
    dialog._editor._command("paste")
    table = model.table_value()
    assert isinstance(table, TableData)
    assert table.values.shape == (3, 2)
    np.testing.assert_array_equal(table.values[1:, :], [[3., 4.], [5., 6.]])
    assert table.father == (0, -1)
    model.undo_stack.undo()
    assert not model.changed()
    model.resize_axis(1, 0, 1, insert=False)
    assert model.columnCount() == 0
    app.clipboard().setText("9\t10\n11\t12\n")
    dialog._editor._command("paste")
    table = model.table_value()
    assert isinstance(table, TableData)
    np.testing.assert_array_equal(table.values, [[9., 10.], [11., 12.]])
    assert table.father == (-1, -1)


def test_workbench_table_type_controls_editing_actions(app):
    """真实工作台按当前表类型联动表头、公式栏、列命令及整表交换。"""
    state, result = _state(locked=True), _result()
    dialog = EditDatasetDialog()
    dialog.set_preview(3, "A.csv", result)
    dialog.set_draft(state, result)
    dialog.set_table(_table())
    panel = dialog._editor
    model = panel.model
    assert model is not None
    panel.table.setCurrentIndex(model.index(2, 0))
    app.clipboard().setText("Other")
    assert panel._cell_entry.isReadOnly()
    assert panel._menu_buttons["columns"].isEnabled()
    assert panel._actions["fit_all"].isEnabled()
    assert all(not panel._actions[name].isEnabled() for name in ("cut", "clear", "paste", "insert_columns", "delete_columns"))
    assert panel._actions["copy_table"].isEnabled() and panel._actions["paste_table"].isEnabled()
    QTest.keyClick(panel.table, Qt.Key.Key_Delete)
    assert not model.changed()
    assert model.setData(model.index(5, 0), "42")
    dialog.set_base_name("Renamed dataset.csv")
    assert "Renamed dataset.csv" in dialog._source.toolTip()
    assert panel.model is model and model.text(5, 0) == "42" and dialog.table_changed()

    state["table_type"] = "output"
    dialog.set_draft(state, result)
    dialog.set_table(_table())
    output = panel.model
    assert output is not None
    panel.table.setCurrentIndex(output.index(2, 0))
    assert not panel._cell_entry.isReadOnly()
    assert panel._menu_buttons["columns"].isEnabled()
    assert all(panel._actions[name].isEnabled() for name in ("cut", "clear", "paste", "insert_columns", "delete_columns"))
    panel._show_sources.setChecked(True)
    panel.table.setCurrentIndex(output.index(3, 0))
    assert panel._cell_entry.isReadOnly() and not panel._actions["clear"].isEnabled()
    state["locked"] = False
    dialog.set_draft(state, result)
    assert panel.model is None and panel._cell_entry.isReadOnly()


def test_workbook_hidden_metadata_clipboard_and_reset(app):
    """来源行折叠时从可见格复制粘贴，展开后禁止直接修改来源。"""
    panel = EditTablePanel()
    panel.set_table(_table())
    model = panel.model
    assert model is not None
    assert model.headerData(0, Qt.Orientation.Horizontal) == "1    c0"
    assert panel.table.isRowHidden(3) and panel.table.isRowHidden(4)
    selection = panel.table.selectionModel()
    selection.select(QItemSelection(model.index(2, 0), model.index(6, 0)), QItemSelectionModel.SelectionFlag.ClearAndSelect)
    panel._command("copy")
    assert app.clipboard().text().splitlines() == ["V", "1.0", "2.0"]
    app.clipboard().setText("new\n3\n4\n5\n")
    panel._command("paste")
    value = model.table_value()
    assert isinstance(value, TableData)
    assert value.units == ("new",) and value.father == (0,)
    np.testing.assert_array_equal(value.values[:, 0], [3., 4., 5.])
    assert panel.table.isRowHidden(3) and panel.table.isRowHidden(4)
    model.undo_stack.undo()
    assert panel.table.isRowHidden(3) and panel.table.isRowHidden(4)
    assert not model.changed()
    panel._show_sources.setChecked(True)
    selection.select(QItemSelection(model.index(2, 0), model.index(5, 0)), QItemSelectionModel.SelectionFlag.ClearAndSelect)
    panel._command("clear")
    assert not model.changed()


def test_workbook_select_data_columns_and_all(app):
    """列头及全选只覆盖可见数据格，普通复制和剪切不触及元数据。"""
    panel = EditTablePanel()
    table_data = TableData((4, 7, 4), ("A", "B", "A"), ("V", "V", "I"), (0, 1, 2), (0, 1, 2),
                           np.array([[1., 2., 3.], [4., 5., 6.], [7., 8., 9.]]))
    panel.set_table(table_data)
    panel._show_sources.setChecked(True)
    panel._sample_filter.set_selected([4])
    panel.resize(900, 650)
    panel.show()
    app.processEvents()
    view = panel.table
    header = view.horizontalHeader()
    selection = view.selectionModel()

    def center(column):
        return QPoint(header.sectionViewportPosition(column) + header.sectionSize(column) // 2, header.height() // 2)

    def cells():
        return {(index.row(), index.column()) for index in selection.selectedIndexes()}

    data = {(row, column) for row in range(5, 8) for column in (0, 2)}
    QTest.mouseClick(header.viewport(), Qt.MouseButton.LeftButton, pos=center(0))
    assert cells() == {(row, 0) for row in range(5, 8)}
    assert panel._header.data_column_selected(0) and not panel._header.data_column_selected(2)
    QTest.keyClick(view, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
    assert app.clipboard().text().splitlines() == ["1.0", "4.0", "7.0"]
    menu = panel._header_menu(1, center(2))
    assert cells() == {(row, 2) for row in range(5, 8)}
    menu.deleteLater()
    QTest.keyClick(view, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
    assert app.clipboard().text().splitlines() == ["3.0", "6.0", "9.0"]
    QTest.mouseClick(header.viewport(), Qt.MouseButton.LeftButton, pos=center(0))
    QTest.mouseClick(header.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ShiftModifier, center(2))
    assert cells() == data
    QTest.mousePress(header.viewport(), Qt.MouseButton.LeftButton, pos=center(0))
    QTest.mouseMove(header.viewport(), center(2))
    QTest.mouseRelease(header.viewport(), Qt.MouseButton.LeftButton, pos=center(2))
    assert cells() == data
    menu = panel._header_menu(1, center(2))
    assert cells() == data
    menu.deleteLater()
    old_width = header.sectionSize(0)
    grip = QPoint(header.sectionViewportPosition(0) + old_width - 1, header.height() // 2)
    QTest.mousePress(header.viewport(), Qt.MouseButton.LeftButton, pos=grip)
    QTest.mouseMove(header.viewport(), grip + QPoint(25, 0))
    QTest.mouseRelease(header.viewport(), Qt.MouseButton.LeftButton, pos=grip + QPoint(25, 0))
    assert header.sectionSize(0) == old_width + 25 and cells() == data
    QTest.keyClick(view, Qt.Key.Key_X, Qt.KeyboardModifier.ControlModifier)
    model = panel.model
    assert model is not None
    edited = model.table_value()
    assert isinstance(edited, TableData) and edited.units == table_data.units and edited.names == table_data.names
    np.testing.assert_array_equal(edited.values, [[np.nan, 2, np.nan], [np.nan, 5, np.nan], [np.nan, 8, np.nan]])
    model.undo_stack.undo()
    QTest.keyClick(view, Qt.Key.Key_Delete)
    cleared = model.table_value()
    assert isinstance(cleared, TableData) and cleared.units == table_data.units and cleared.names == table_data.names
    np.testing.assert_array_equal(cleared.values, edited.values)
    model.undo_stack.undo()
    view.setCurrentIndex(model.index(5, 0))
    QTest.keyClick(view, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    assert cells() == data
    corner = next(button for button in view.findChildren(QAbstractButton) if button.metaObject().className() == "QTableCornerButton")
    view.setCurrentIndex(model.index(5, 0))
    QTest.mouseClick(corner, Qt.MouseButton.LeftButton)
    assert cells() == data
    panel._cell_entry.setFocus()
    QTest.keyClick(panel._cell_entry, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    assert panel._cell_entry.selectedText() == panel._cell_entry.text()
    assert cells() == data
    model.resize_axis(0, 0, 3, insert=False)
    QTest.mouseClick(header.viewport(), Qt.MouseButton.LeftButton, pos=center(0))
    assert not selection.hasSelection()
    menu = panel._header_menu(1, center(0))
    assert any(action.objectName() == "delete_columns" and action.isEnabled() for action in menu.actions())
    menu.deleteLater()
    preview: WorkbenchTableValues = {
        "columns": [{"sample": 4, "channel": 0, "title": "V"}, {"sample": 7, "channel": 0, "title": "V"},
                    {"sample": 4, "channel": 1, "title": "I"}],
        "column_names": ["A", "B", "A"], "father": [0, 1, 2], "initial": [0, 1, 2], "row_count": 3,
        "reader": lambda row, sample, channel: float(table_data.values[row, {(4, 0): 0, (7, 0): 1, (4, 1): 2}[sample, channel]]),
    }
    panel.set_preview(preview, reset=True, selected_samples=[4])
    selection = view.selectionModel()
    QTest.mouseClick(header.viewport(), Qt.MouseButton.LeftButton, pos=center(2))
    assert cells() == {(row, 2) for row in range(5, 8)}
    menu = panel._header_menu(1, center(0))
    assert cells() == {(row, 0) for row in range(5, 8)}
    menu.deleteLater()
    QTest.keyClick(view, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    assert cells() == data
    QTest.keyClick(view, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
    assert app.clipboard().text().splitlines() == ["1.0\t3.0", "4.0\t6.0", "7.0\t9.0"]


def test_workbook_excel_navigation_and_expansion(app):
    """Ctrl 导航跨空洞、Shift 锚定矩形，筛选只在可见数据格间移动。"""
    panel = EditTablePanel()
    values = np.array([[0, 1, 0, 9], [1, 1, 2, np.nan], [np.nan, 1, 3, np.nan],
                       [3, 1, np.nan, np.nan], [4, 1, 5, 8], [np.nan, 1, np.nan, np.nan],
                       [np.inf, 1, 6, 7], [np.nan, 1, np.nan, np.nan]])
    table_data = TableData((4, 7, 4, 4), ("A", "B", "A", "A"), ("V", "V", "I", "X"),
                           (0, 1, 2, 3), (0, 1, 2, 3), values)
    positions = {(4, 0): 0, (7, 0): 1, (4, 1): 2, (4, 2): 3}
    preview: WorkbenchTableValues = {
        "columns": [{"sample": sample, "channel": channel, "title": table_data.units[column]}
                    for (sample, channel), column in positions.items()],
        "column_names": list(table_data.names), "father": [0, 1, 2, 3], "initial": [0, 1, 2, 3], "row_count": 8,
        "reader": lambda row, sample, channel: None if (row, sample, channel) == (2, 4, 0) else
        float(values[row, positions[sample, channel]]),
    }
    panel.set_preview(preview, selected_samples=[4])
    panel.resize(900, 600)
    panel.show()
    app.processEvents()
    table = panel.table
    control, shift = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier

    def move(key, position, extend=False):
        QTest.keyClick(table, key, control | shift if extend else control)
        current = table.currentIndex()
        assert (current.row(), current.column()) == position

    def selected():
        return {(index.row(), index.column()) for index in table.selectionModel().selectedIndexes()}

    for editable in (False, True):
        if editable:
            panel.set_table(table_data)
            assert selected() == {(row, col) for row in (5, 6) for col in (0, 2)}
        model = table.model()
        assert model is not None
        table.setCurrentIndex(model.index(5, 0))
        for row in (6, 8, 9, 11, 12):
            move(Qt.Key.Key_Down, (row, 0))
        for row in (11, 9, 8, 6, 5, 5):
            move(Qt.Key.Key_Up, (row, 0))
        move(Qt.Key.Key_Right, (5, 3))
        move(Qt.Key.Key_Left, (5, 0))
        move(Qt.Key.Key_Down, (6, 0), True)
        move(Qt.Key.Key_Right, (6, 2), True)
        assert selected() == {(row, col) for row in (5, 6) for col in (0, 2)}
        QTest.keyClick(table, Qt.Key.Key_Down, shift)
        assert selected() == {(row, col) for row in range(5, 8) for col in (0, 2)}
        QTest.keyClick(table, Qt.Key.Key_Up, shift)
        assert selected() == {(row, col) for row in (5, 6) for col in (0, 2)}
        QTest.keyClick(table, Qt.Key.Key_Right, shift)
        assert selected() == {(row, col) for row in (5, 6) for col in (0, 2, 3)}
        QTest.keyClick(table, Qt.Key.Key_Left, shift)
        assert selected() == {(row, col) for row in (5, 6) for col in (0, 2)}
        QTest.keyClick(table, Qt.Key.Key_Left, shift)
        assert selected() == {(row, 0) for row in (5, 6)}
        QTest.keyClick(table, Qt.Key.Key_Right, shift)
        assert selected() == {(row, col) for row in (5, 6) for col in (0, 2)}
        move(Qt.Key.Key_Down, (7, 2), True)
        move(Qt.Key.Key_Right, (7, 3), True)
        assert selected() == {(row, col) for row in range(5, 8) for col in (0, 2, 3)}
        move(Qt.Key.Key_Up, (5, 3), True)
        move(Qt.Key.Key_Left, (5, 0), True)
        assert selected() == {(5, 0)}
        move(Qt.Key.Key_End, (12, 3))
        move(Qt.Key.Key_Home, (5, 0), True)
        assert selected() == {(row, col) for row in range(5, 13) for col in (0, 2, 3)}
        move(Qt.Key.Key_Home, (5, 0))
        assert selected() == {(5, 0)}
        QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=table.visualRect(model.index(5, 0)).center())
        QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, shift, table.visualRect(model.index(6, 2)).center())
        move(Qt.Key.Key_Down, (7, 2), True)
        assert selected() == {(row, col) for row in range(5, 8) for col in (0, 2)}
        table.setCurrentIndex(model.index(2, 0))
        move(Qt.Key.Key_End, (12, 3), True)
        assert selected() == {(row, col) for row in range(5, 13) for col in (0, 2, 3)}
        move(Qt.Key.Key_Home, (5, 0))
        if not editable:
            move(Qt.Key.Key_Down, (6, 0), True)
            move(Qt.Key.Key_Right, (6, 2), True)
    model = panel.model
    assert model is not None
    model.edit_cells({(6, 0): "  ", (7, 0): "nan+1j", (8, 0): "unfinished", (9, 0): "NaN", (10, 0): "0"})
    move(Qt.Key.Key_Down, (8, 0))
    move(Qt.Key.Key_Down, (10, 0))
    move(Qt.Key.Key_Down, (11, 0))
    panel._sample_filter.set_selected([])
    QTest.keyClick(table, Qt.Key.Key_End, control)
    assert not table.currentIndex().isValid()


def test_workbook_context_actions_and_empty_recovery(app):
    """局部菜单保留插行、适应列宽和删除列后的空表恢复入口。"""
    panel = EditTablePanel()
    panel.set_table(_table())
    panel.resize(860, 620)
    panel.show()
    app.processEvents()
    model = panel.model
    assert model is not None
    table = panel.table
    table.setCurrentIndex(model.index(5, 0))
    menu = panel._cell_menu(table.visualRect(model.index(5, 0)).center())
    assert any(action.objectName() == "insert_rows_below" and action.isEnabled() for action in menu.actions())
    panel._command("insert_rows_below")
    value = model.table_value()
    assert isinstance(value, TableData) and np.isnan(value.values[1, 0])
    panel._command("undo")
    header = table.horizontalHeader()
    menu = panel._header_menu(1, QPoint(header.sectionViewportPosition(0) + 2, 2))
    assert any(action.objectName() == "fit_column" for action in menu.actions())
    panel._command("fit_column")
    assert 80 <= table.columnWidth(0) <= 320
    panel._command("delete_columns")
    assert model.columnCount() == 0
    app.clipboard().setText("7\t8\n")
    menu = panel._cell_menu(QPoint(8, 8))
    assert any(action.objectName() == "paste" and action.isEnabled() for action in menu.actions())
    panel._command("paste")
    value = model.table_value()
    assert isinstance(value, TableData) and value.values[0, 1] == 8
    panel.table.setCurrentIndex(model.index(5, 0))
    model.resize_axis(0, 0, value.values.shape[0], insert=False)
    assert not panel.table.currentIndex().isValid()
    app.clipboard().setText("9\t10\n")
    panel._command("paste")
    value = model.table_value()
    assert isinstance(value, TableData) and value.values.tolist() == [[9., 10.]]


def test_workbook_current_cell_entry_and_error_location(app):
    """原值栏支持准确输入及撤销，本地和外部错误使用对应定位。"""
    dialog = EditDatasetDialog()
    dialog.set_operations(edit_operation_items())
    dialog.set_preview(3, "A.csv", _result())
    dialog.set_draft(_state(), _result())
    dialog.set_table(_table())
    dialog.show()
    app.processEvents()
    panel = dialog._editor
    model = panel.model
    assert model is not None
    panel.table.setCurrentIndex(model.index(5, 0))
    panel._cell_entry.setText("1.2345678901234567")
    assert dialog.table_changed()
    value = dialog.table_value()
    assert isinstance(value, TableData) and value.values[0, 0] == 1.2345678901234567
    panel._cell_entry.setText("uncommitted")
    QTest.keyClick(panel._cell_entry, Qt.Key.Key_Escape)
    assert panel._cell_entry.text() == "1.2345678901234567"
    panel._cell_entry.setText("3")
    panel._cell_entry.returnPressed.emit()
    assert panel.table.currentIndex().row() == 6
    panel._cell_entry.setText("5")
    panel.table.setCurrentIndex(model.index(5, 0))
    assert model.text(5, 0) == "3" and model.text(6, 0) == "5"
    panel._cell_entry.setText("9")
    QTest.keyClick(panel._cell_entry, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert model.text(5, 0) == "3"
    panel.set_error({"key": "editdataset.table_cell", "message": "Invalid data", "field": "data", "row": 0, "column": 0})
    panel.table.setCurrentIndex(model.index(6, 0))
    model.setData(model.index(6, 0), "6")
    assert panel._error_cell == (5, 0)
    model.setData(model.index(5, 0), "4")
    assert panel._error_cell is None and panel._status.property("level") == "normal"
    error: EditTableErrorValues = {"key": "editdataset.table_lineage", "message": "Invalid origin", "field": "father",
                                   "row": None, "column": 0}
    panel.set_error(error)
    assert not panel.table.isRowHidden(3) and panel.table.currentIndex().row() == 3
    assert panel._error_cell == (3, 0)
    panel._show_sources.setChecked(False)
    panel.external_finish_requested.connect(lambda _text: panel.set_error(error))
    app.clipboard().setText("invalid external table")
    panel._command("paste_table")
    assert panel._error_cell is None and panel._status.property("level") == "error"
    assert panel.table.isRowHidden(3)
