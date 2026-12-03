"""验证重排与收集对话框提交的载荷、草稿和菜单目标。"""

import os
from typing import cast

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit, QMenu, QMessageBox

from plotlib_gui.i18n import ui_text
from plotlib_gui.main_window import MainWindow
from plotlib_gui.panels.collect import CollectWizard
from plotlib_gui.panels.data_views import DataPreview
from plotlib_gui.panels.reorder import GroupWorkbenchDialog, ReorderDialog
from plotlib_gui.view_types import CollectValues, GroupConfigValues
from plotlib_gui.views import group_planner


@pytest.fixture
def app():
    application = QApplication.instance() or QApplication([])
    yield application
    for widget in QApplication.topLevelWidgets():
        if isinstance(widget, GroupWorkbenchDialog):
            widget.set_dataset(None, "")
        widget.close()
        widget.deleteLater()
    application.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    application.processEvents()


def test_preprocessing_actions_target_the_right_dataset(app):
    """重排菜单绑定右键数据集，收集菜单独立发出请求。"""
    window = MainWindow()
    catalog = window.dataset_list
    catalog.set_datasets([{"id": 2, "name": "Run", "parent": None}, {"id": 7, "name": "Run", "parent": None}])
    catalog.set_current(2)
    targets: list[int] = []
    catalog.reorder_requested.connect(targets.append)
    menu = catalog._dataset_menu(7)
    next(action for action in menu.actions() if action.text() == ui_text("derive.action")).trigger()
    assert targets == [7]
    assert catalog.current_id() == 2

    calls: list[str] = []
    window.collect_requested.connect(lambda: calls.append("collect"))
    actions = [action for child in window.menuBar().findChildren(QMenu) for action in child.actions()]
    next(action for action in actions if action.text() == ui_text("collect.action")).trigger()
    assert calls == ["collect"]


def test_reorder_preserves_parent_ids_and_draft_until_success(app):
    """按父样品号和预览组序提交，未确认成功时保留草稿。"""
    dialog = ReorderDialog()
    dialog.set_dataset(14, "Runs")
    dialog.set_samples([{"id": 2, "name": "Run10"}, {"id": 5, "name": "Run1"}, {"id": 7, "name": "Run2"}])
    dialog.set_natural_order([5, 7, 2])
    planned: list[tuple[list[int], int | None, int | None, bool]] = []

    def planner(samples, *, groups=None, size=None, linestyles=True, names=None) -> GroupConfigValues:
        planned.append((samples, groups, size, linestyles))
        config: GroupConfigValues = {}
        for index, sample in enumerate(samples):
            config[f"Group {index + 1}"] = {"num": [sample]}
            if linestyles:
                config[f"Group {index + 1}"]["linestyle"] = ("solid", "dash")[index % 2]
        return config

    dialog.set_group_planner(planner)
    dialog.show()
    dialog._sample_list.item(1).setCheckState(Qt.CheckState.Unchecked)
    dialog._sort.click()
    dialog._sample_list.setCurrentRow(2)
    QTest.keyClick(dialog._sample_list, Qt.Key.Key_Up, Qt.KeyboardModifier.AltModifier)
    assert dialog._checked_samples() == [2, 7]
    QTest.keyClick(dialog._sample_list, Qt.Key.Key_Down, Qt.KeyboardModifier.AltModifier)
    assert dialog._checked_samples() == [7, 2]
    dialog.set_preview_source([{"sample": 2, "channel": 1, "title": "Voltage (V)"}], 1,
                              lambda row, sample, channel: 10 * sample + channel + row)
    dialog._preview.click()
    preview = dialog.findChild(DataPreview)
    assert preview is not None
    shown = preview._model.data(preview._model.index(0, 0))
    assert isinstance(shown, str) and float(shown) == 21
    preview.reject()
    dialog._apply_grouping.click()
    assert planned[-1] == ([7, 2], None, 1, True)
    first = dialog._groups.item(0, 0)
    second = dialog._groups.item(1, 0)
    assert first is not None and second is not None
    first.setText(second.text())
    assert not dialog._submit.isEnabled()
    first.setText("Treatment")
    dialog._linestyles.setChecked(False)
    dialog._sample_list.item(1).setCheckState(Qt.CheckState.Unchecked)
    assert not dialog._submit.isEnabled()
    dialog._sample_list.item(1).setCheckState(Qt.CheckState.Checked)

    received: list[tuple[int, list[int], GroupConfigValues]] = []
    dialog.submit_requested.connect(lambda dataset, samples, groups: received.append((dataset, samples, groups)))
    dialog._submit.click()
    assert received == [(14, [7, 2], {"Treatment": {"num": [7]}, "Group 2": {"num": [2]}})]
    assert list(received[0][2]) == ["Treatment", "Group 2"]
    assert dialog.isVisible()
    dialog.accept()
    assert not dialog.isVisible()


def test_workbench_manual_append_keeps_name_and_linestyle_aligned_after_draft_deletion(app, make_dataset):
    """在草稿删组后，手动追加按当前最大组号续编并使用对应线型。"""
    dataset = make_dataset(["V"], {"S0": [[1.0]], "S1": [[2.0]]})
    dialog = GroupWorkbenchDialog()
    dialog.set_dataset(14, "Runs")
    dialog.set_samples([{"id": 0, "name": "S0"}, {"id": 1, "name": "S1"}])
    dialog.set_group_planner(group_planner(dataset))
    dialog.set_groups({"1st": {"num": [0], "linestyle": "solid"}})
    dialog.show()

    dialog.select_group("1st")
    dialog._add_group.click()
    dialog.select_group("1st")
    dialog._remove_group.click()
    dialog.select_group(None)
    dialog._add_group.click()

    original_name = dialog._groups.item(0, 0)
    appended_name = dialog._groups.item(1, 0)
    assert original_name is not None and original_name.text() == "2nd"
    assert appended_name is not None and appended_name.text() == "3rd"

    received: list[tuple[int, GroupConfigValues]] = []
    dialog.save_requested.connect(lambda dataset_id, groups: received.append((dataset_id, groups)))
    dialog._submit.click()
    assert received == [(14, {
        "2nd": {"num": [0], "linestyle": "dash"},
        "3rd": {"num": [1], "linestyle": "dashdot"},
    })]
    assert list(received[0][1]) == ["2nd", "3rd"]


def test_group_workbench_edits_the_complete_ordered_draft(app, make_dataset, monkeypatch):
    """工作台保留已有组和未知字段，按草稿续编，保存失败时可继续编辑。"""
    dataset = make_dataset(["V"], {"S0": [[1.0]], "S1": [[2.0]], "S2": [[3.0]], "S3": [[4.0]]})
    original = cast(GroupConfigValues, {
        "1st": {"num": [2, 0], "linestyle": (3, 6), "custom": {"scale": [1, 2]}},
        "3rd": {"num": [0, 1], "marker": "circle"},
    })
    dialog = GroupWorkbenchDialog()
    dialog.set_dataset(14, "Runs")
    dialog.set_samples([{"id": sample, "name": f"S{sample}"} for sample in range(4)])
    dialog.set_group_planner(group_planner(dataset))
    dialog.set_natural_order([1, 2, 3, 0])
    dialog.set_groups(original)
    dialog.show()
    dialog.select_group("1st")
    assert not dialog.has_changes()
    assert dialog._checked_samples() == [0, 2]
    assert "1st" in dialog._sample_list.item(0).text() and "3rd" in dialog._sample_list.item(0).text()
    assert dialog._style_fields["linestyle"].currentText() == ui_text("group_workbench.custom")
    dialog._sort.click()
    assert not dialog.has_changes()
    name = dialog._groups.item(0, 0)
    assert name is not None
    name.setText("Reference")
    dialog.select_group("3rd")
    assert dialog._checked_samples() == [1, 0]
    dialog._select_ungrouped.click()
    assert dialog._checked_samples() == [3]
    dialog._apply_grouping.click()
    dialog.select_group("4th")
    dialog._update_members.click()
    dialog._linestyles.setChecked(False)
    marker = dialog._style_fields["marker"]
    marker.setCurrentIndex(marker.findData("square"))
    marker.activated.emit(marker.currentIndex())
    dialog._move_up.click()

    saves = []
    dialog.save_requested.connect(lambda dataset_id, config: saves.append((dataset_id, config)))
    dialog._submit.click()
    assert len(saves) == 1 and saves[0][0] == 14
    config = saves[0][1]
    assert list(config) == ["Reference", "4th", "3rd"]
    assert config["Reference"] == original["1st"]
    assert config["3rd"] == original["3rd"]
    assert config["4th"] == {"num": [3], "linestyle": "dot", "marker": "square"}
    assert dialog.isVisible() and dialog.has_changes()
    monkeypatch.setattr(dialog, "confirm_discard", lambda: False)
    QTest.keyClick(dialog, Qt.Key.Key_Escape)
    assert dialog.isVisible() and dialog.has_changes()
    dialog.set_groups(config)
    assert not dialog.has_changes() and dialog._groups.currentRow() == 1
    current_name = dialog._groups.item(1, 0)
    assert current_name is not None
    dialog._groups.editItem(current_name)
    editor = dialog._groups.findChild(QLineEdit)
    assert editor is not None
    editor.selectAll()
    QTest.keyClicks(editor, "Unsaved rename")
    assert dialog._submit.isEnabled()
    dialog.close()
    assert dialog.isVisible() and dialog.has_changes() and current_name.text() == "Unsaved rename"
    dialog.set_dataset(None, "")


def test_group_workbench_previews_checked_samples_and_keeps_other_columns_available(app):
    """组工作台预选勾中样品，预览可勾选其他样品；清空后回退到焦点。"""
    dialog = GroupWorkbenchDialog()
    dialog.set_dataset(14, "Runs")
    dialog.set_samples([{"id": sample, "name": f"S{sample}"} for sample in (2, 5, 7)])
    dialog.set_preview_source(
        [{"sample": sample, "channel": channel, "title": f"{sample} / {channel}"}
         for sample in (2, 5, 7) for channel in (0, 3)],
        1, lambda row, sample, channel: sample * 10 + channel,
    )
    dialog.set_groups({"A": {"num": [7, 5]}})
    dialog.show()
    dialog.select_group("A")
    current = dialog._sample_list.currentItem()
    assert current is not None and dialog._sample_id(current) == 5
    assert dialog._sample_list.selectedItems() == [current]
    dialog._preview.click()
    preview = dialog.findChild(DataPreview)
    assert preview is not None
    assert preview._sample.selected() == {5, 7} and preview._channel.selected() == {0, 3}
    model = preview._model
    assert [model.data(model.index(0, col)) for col in range(model.columnCount())] == ["50", "53", "70", "73"]
    preview.set_selected_samples([2])
    assert [model.data(model.index(0, col)) for col in range(model.columnCount())] == ["20", "23"]
    preview.reject()
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    dialog._set_checked(False)
    dialog._preview.click()
    preview = dialog.findChild(DataPreview)
    assert preview is not None and preview._sample.selected() == {5}
    preview.reject()
    dialog.select_group(None)
    current = dialog._sample_list.currentItem()
    assert dialog._checked_samples() == [2] and current is not None and dialog._sample_id(current) == 2


def test_collect_refills_config_and_confirms_overwrite(app, tmp_path, monkeypatch):
    """回填设置只改三个字段，核对列号、通道顺序和覆盖确认。"""
    dialog = CollectWizard()
    dialog.show()
    dialog._folder.setText(str(tmp_path))
    assert dialog._output.text() == str(tmp_path / "data_Set.csv")
    target = tmp_path / "export.csv"
    target.write_text("existing", encoding="utf-8")
    dialog._output.setText(str(target))
    dialog.set_config_values("*.txt", 4, [("Time (s)", 3), ("Voltage (V)", 3)])
    assert not dialog._submit.isEnabled()
    dialog.set_config_values("*.txt", 4, [("Time (s)", 3), ("Voltage (V)", 1)])
    assert dialog._submit.isEnabled()

    received: list[CollectValues] = []
    dialog.submit_requested.connect(received.append)
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.No)
    dialog._submit.click()
    assert not received
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    dialog._submit.click()
    assert received == [{"folder": str(tmp_path), "file_type": "*.txt", "skip_lines": 4,
                         "channels": [("Time (s)", 3), ("Voltage (V)", 1)], "output": str(target)}]
    assert dialog.isVisible()
