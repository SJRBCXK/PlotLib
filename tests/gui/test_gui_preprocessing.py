"""验证重排与收集对话框提交的载荷、草稿和菜单目标。"""

import os
from typing import cast

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, QItemSelectionModel, QPoint, Qt
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit, QMenu, QMessageBox

from plotlib_gui.app import create_application
from plotlib_gui.i18n import ui_text
from plotlib_gui.main_window import MainWindow
from plotlib_gui.panels.collect import CollectWizard
from plotlib_gui.panels.data_views import DataPreview
from plotlib_gui.panels.reorder import GroupWorkbenchDialog, ReorderDialog
from plotlib_gui.view_types import CollectValues, GroupConfigValues, SampleItem
from plotlib_gui.views import group_planner


@pytest.fixture
def app():
    application = create_application(["test"])
    yield application
    for widget in QApplication.topLevelWidgets():
        if isinstance(widget, GroupWorkbenchDialog):
            widget.set_dataset(None, "")
        # 对话框和菜单由父窗口销毁，单独删除工具条内部的菜单会留下悬空指针。
        if widget.parent() is None:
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


def test_catalog_preselection_keeps_ids_and_respects_dialog_order(app):
    """派生按调用方顺序排样，编组只改变勾选并保留已有成员顺序。"""
    samples: list[SampleItem] = [{"id": 8, "name": "B"}, {"id": 3, "name": "A"}, {"id": 11, "name": "C"}]
    selection = [11, 8, 11, 404]
    reorder = ReorderDialog()
    reorder.set_dataset(14, "Runs")
    reorder.set_samples(samples)
    reorder.preselect_samples(selection)
    assert reorder._ordered_samples() == [11, 8, 3]
    assert reorder._checked_samples() == [11, 8]
    assert reorder._manual_samples() == [11, 8]
    assert reorder._sample_list.currentItem().data(Qt.ItemDataRole.UserRole) == 11

    workbench = GroupWorkbenchDialog()
    workbench.set_dataset(14, "Runs")
    workbench.set_samples(samples)
    workbench.set_groups({"Existing": {"num": [8, 3]}})
    workbench.select_group(None)
    workbench.preselect_samples(selection)
    assert workbench._ordered_samples() == [8, 3, 11]
    assert workbench._checked_samples() == [8, 11]
    assert workbench._manual_samples() == [8, 11]
    assert not workbench.has_changes()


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
    model = preview._table.model()
    assert model is not None
    shown = model.data(model.index(0, 0))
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
    dialog.save_scheme_requested.connect(lambda dataset_id, _scheme, groups: received.append((dataset_id, groups)))
    dialog._submit.click()
    assert received == [(14, {
        "2nd": {"num": [0], "linestyle": "dash"},
        "3rd": {"num": [1], "linestyle": "dashdot"},
    })]
    assert list(received[0][1]) == ["2nd", "3rd"]


def test_workbench_custom_dash_keeps_each_group_draft_and_saves_pairs(app):
    """自定义虚线随原分组回填，交替编辑时保留草稿并阻止保存无效数值。"""
    dialog = GroupWorkbenchDialog()
    dialog.set_dataset(2, "Runs")
    dialog.set_samples([{"id": 0, "name": "Run A"}, {"id": 1, "name": "Run B"}])
    dialog.set_groups({
        "A": {"num": [0], "linestyle": [3, 6, 1, 2]},
        "B": {"num": [1], "linestyle": "dashdot"},
    })
    dialog.select_group("A")
    dash = dialog._dash
    assert dash.value() == (3, 6, 1, 2)
    assert not dialog.has_changes()
    dash.mode.set_value("solid")
    dash.mode.set_value("custom")
    assert dash.value() == (3, 6, 1, 2)
    dash._pairs[0][1].clear()
    dialog.select_group("B")
    assert dash.value() == "dashdot" and not dialog._submit.isEnabled()
    dash.mode.set_value("custom")
    dash._pairs[0][0].setText("2.5")
    dialog.select_group("A")
    assert not dash._pairs[0][1].text()
    dash._pairs[0][1].setText("4")
    saves = []
    dialog.save_scheme_requested.connect(lambda dataset, _scheme, config: saves.append((dataset, config)))
    dialog._submit.click()
    assert saves == [(2, {
        "A": {"num": [0], "linestyle": (3, 4, 1, 2)},
        "B": {"num": [1], "linestyle": (2.5, 5)},
    })]
    dialog.set_groups(saves[0][1])
    dialog.select_group("B")
    assert dash.value() == (2.5, 5) and not dialog.has_changes()
    dash.mode.set_value(None)
    dialog._submit.click()
    assert saves[-1][1]["B"] == {"num": [1]}


def test_group_workbench_save_carries_the_bound_or_new_scheme(app, make_dataset):
    """首次保存传空方案名，绑定已有方案后保存同一数据集的目标方案。"""
    dialog = GroupWorkbenchDialog()
    dataset = make_dataset(["V"], {"S0": [[1.0]]})
    dialog.set_dataset(14, "Runs")
    dialog.set_samples([{"id": 0, "name": "S0"}])
    dialog.set_group_planner(group_planner(dataset))
    dialog.set_scheme(None)
    assert dialog._source.text() == f"Runs · {ui_text('group_scheme.new')}"
    dialog.set_groups({})
    assert dialog._checked_samples() == []
    dialog._set_checked(True)
    dialog._apply_grouping.click()
    saves = []
    dialog.save_scheme_requested.connect(lambda *args: saves.append(args))
    dialog._submit.click()
    assert len(saves) == 1 and saves[0][:2] == (14, None)
    config = saves[0][2]
    assert list(config.values())[0]["num"] == [0]

    dialog.set_scheme("原方案")
    dialog.set_groups(config)
    item = dialog._groups.item(0, 0)
    assert item is not None
    item.setText("Control")
    dialog.set_scheme("改名后的方案")
    assert dialog._source.text() == "Runs · 改名后的方案"
    dialog.set_dataset(14, "Renamed Runs")
    assert dialog._source.text() == "Renamed Runs · 改名后的方案"
    dialog._submit.click()
    assert saves[-1][:2] == (14, "改名后的方案")
    assert list(saves[-1][2]) == ["Control"]


def test_workbench_add_group_releases_checks_and_highlights_members(app, make_dataset):
    """连续按勾选添加组：保留刚添加的成员选区，不带入下一次勾选。"""
    dialog = GroupWorkbenchDialog()
    dataset = make_dataset(["V"], {f"S{i}": [[float(i)]] for i in range(4)})
    dialog.set_dataset(14, "Runs")
    dialog.set_samples([{"id": i, "name": f"S{i}"} for i in range(4)])
    dialog.set_group_planner(group_planner(dataset))
    dialog.set_groups({})
    assert dialog._checked_samples() == []
    assert not dialog._add_group.isEnabled()

    for members in ([0, 2], [1, 3]):
        dialog._check_samples(members)
        dialog._add_group.click()
        assert dialog._checked_samples() == []
        assert {dialog._sample_id(item) for item in dialog._sample_list.selectedItems()} == set(members)
        assert not dialog._add_group.isEnabled()

    saves = []
    dialog.save_scheme_requested.connect(lambda *args: saves.append(args))
    dialog._submit.click()
    assert [options["num"] for options in saves[0][2].values()] == [[0, 2], [1, 3]]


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
    assert dialog._dash.mode.currentText() == ui_text("line.dash_custom")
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
    marker.setCurrentIndex(marker.findData("none"))
    assert marker.currentText() == ui_text("marker.none")
    assert ui_text("group_workbench.marker_none_hint") in marker.toolTip()
    marker.activated.emit(marker.currentIndex())
    assert marker.currentData() == "none"
    marker.setCurrentIndex(marker.findData("square"))
    marker.activated.emit(marker.currentIndex())
    dialog._move_up.click()

    saves = []
    dialog.save_scheme_requested.connect(lambda dataset_id, _scheme, config: saves.append((dataset_id, config)))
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
    model = preview._table.model()
    assert model is not None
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


def test_group_member_preview_sizes_rows_and_keeps_ordered_text(app):
    """成员行随数量展开，封顶后仍保留全部样品号、名称和可读文本。"""
    dialog = GroupWorkbenchDialog()
    dialog.set_dataset(14, "Runs")
    names = {9: "A < B & C", 21: "Reference", 13: "Film", 4: "Control", 18: "Last"}
    dialog.set_samples([{"id": sample, "name": name} for sample, name in names.items()])
    groups = [[9], [21, 9], [13, 21, 9], [21, 9, 13, 4, 18]]
    dialog.set_groups({f"Group {row}": {"num": members, "linestyle": "dash"} for row, members in enumerate(groups)})
    table = dialog._groups
    assert [table.rowHeight(row) for row in range(table.rowCount())] == [32, 52, 74, 74]
    for row, members in enumerate(groups):
        name, count, cell, style = (table.item(row, column) for column in range(4))
        assert name is not None and count is not None and cell is not None and style is not None
        assert cell.data(Qt.ItemDataRole.UserRole) == [(sample, names[sample]) for sample in members]
        assert cell.text() == ", ".join(f"{sample} · {names[sample]}" for sample in members)
        assert "[9]  A &lt; B &amp; C" in cell.toolTip()
        assert bool(name.textAlignment() & Qt.AlignmentFlag.AlignVCenter)
        assert bool(count.textAlignment() & Qt.AlignmentFlag.AlignVCenter)
        assert style.text() == ui_text("line.dash")
    last = table.item(3, 2)
    assert last is not None and "[18]  Last" in last.toolTip()


def test_reorder_sample_context_and_space_apply_to_all_selected_in_list_order(app, monkeypatch):
    """两种弹窗右键保选且只处理选中样品，空格对混合状态统一勾选。"""
    menus: list[QMenu] = []

    def capture_menu(dialog: ReorderDialog, position: QPoint):
        if (menu := dialog._sample_menu(position)) is not None:
            menus.append(menu)

    monkeypatch.setattr(ReorderDialog, "_open_sample_menu", capture_menu)
    for dialog in (ReorderDialog(), GroupWorkbenchDialog()):
        dialog.set_dataset(14, "Runs")
        dialog.set_samples([{"id": sample, "name": f"S{sample}"} for sample in (9, 2, 7, 11)])
        dialog._set_checked(True)
        dialog.set_natural_order([7, 11, 9, 2])
        dialog._sort.click()
        dialog.set_preview_source(
            [{"sample": sample, "channel": channel, "title": f"{sample} / {channel}"}
             for sample in (9, 2, 7, 11) for channel in (0, 3)],
            1, lambda row, sample, channel: sample * 10 + channel + row,
        )
        view = dialog._sample_list
        dialog.show()
        view.setCurrentRow(3, QItemSelectionModel.SelectionFlag.ClearAndSelect)
        view.item(0).setSelected(True)
        view.item(3).setCheckState(Qt.CheckState.Unchecked)

        def context_at(position: QPoint):
            before = len(menus)
            viewport = view.viewport()
            QTest.mouseClick(viewport, Qt.MouseButton.RightButton, pos=position)
            QApplication.sendEvent(viewport, QContextMenuEvent(
                QContextMenuEvent.Reason.Mouse, position, viewport.mapToGlobal(position),
            ))
            return menus[before:]

        [menu] = context_at(view.visualItemRect(view.item(0)).center())
        assert {dialog._sample_id(item) for item in view.selectedItems()} == {7, 2}
        check, clear, only, _, preview_action = menu.actions()
        assert check.isEnabled() and clear.isEnabled() and only.isEnabled()
        preview_action.trigger()
        preview = dialog.findChild(DataPreview)
        assert preview is not None and preview._sample.selected() == {7, 2}
        model = preview._table.model()
        assert model is not None
        assert [model.data(model.index(0, col)) for col in range(model.columnCount())] == ["70", "73", "20", "23"]
        preview.reject()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)

        QTest.keyClick(view, Qt.Key.Key_Space)
        assert dialog._checked_samples() == [7, 11, 9, 2]
        QTest.keyClick(view, Qt.Key.Key_Space)
        assert dialog._checked_samples() == [11, 9]
        [menu] = context_at(view.visualItemRect(view.item(3)).center())
        assert not menu.actions()[1].isEnabled()
        menu.actions()[0].trigger()
        assert dialog._checked_samples() == [7, 11, 9, 2]
        [menu] = context_at(view.visualItemRect(view.item(3)).center())
        assert not menu.actions()[0].isEnabled()
        menu.actions()[1].trigger()
        assert dialog._checked_samples() == [11, 9]
        [menu] = context_at(view.visualItemRect(view.item(3)).center())
        menu.actions()[2].trigger()
        assert dialog._checked_samples() == [7, 2]
        [menu] = context_at(view.visualItemRect(view.item(1)).center())
        assert view.selectedItems() == [view.item(1)]
        assert "(1)" not in menu.actions()[0].text()
        assert context_at(QPoint(8, view.viewport().height() - 4)) == []
        assert view.selectedItems() == [view.item(1)]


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
