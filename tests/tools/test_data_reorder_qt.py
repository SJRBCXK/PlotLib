"""离屏验证 Qt 重排工具的拖动和改序。

使用合成条目检查插入位置、勾选状态和编辑后的顺序。
"""
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest

pytest.importorskip('PySide6')
from PySide6.QtCore import QEvent, Qt, QPoint
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QSpinBox

from plotlib import Dataloader, Group
from tools.data_reorder_qt import CheckableListWidget, CodeDialog, GroupSelectionDialog, ReorderMainWindow


@pytest.fixture
def widget():
    app = QApplication.instance() or QApplication([])
    view = CheckableListWidget()
    view.resize(400, 300)
    for i in range(5):
        view.add_item(f'Group {i}', i, checked=i != 1)
    view.show()
    app.processEvents()
    yield view
    view.close()
    view.deleteLater()
    app.processEvents()


def test_insert_and_preserve_checks(widget):
    """插入移动条目时，其余条目的勾选状态与身份保持一致。"""
    widget.move_item(0, 3)
    assert widget.get_all_indices() == [1, 2, 3, 0, 4]
    assert widget.get_checked_indices() == [2, 3, 0, 4]
    assert widget.get_checked_positions() == [1, 2, 3, 4]
    widget.move_item(3, 0)
    assert widget.get_all_indices() == list(range(5))
    widget.move_item(0, -1)
    widget.move_item(0, 5)
    assert widget.get_all_indices() == list(range(5))


def test_snap_at_midpoint(widget):
    """拖过目标行中点时，插入位置在该行前后切换。"""
    widget._pressed_item = widget.item(0)
    center = widget.visualItemRect(widget.item(1)).center()
    widget._snap_to_position(center - QPoint(0, 1))
    assert widget.get_all_indices() == list(range(5))
    widget._snap_to_position(center + QPoint(0, 1))
    assert widget.get_all_indices() == [1, 0, 2, 3, 4]
    widget._snap_to_position(widget.visualItemRect(widget.item(4)).center() + QPoint(0, 1))
    assert widget.get_all_indices() == [1, 2, 3, 4, 0]
    widget._snap_to_position(widget.visualItemRect(widget.item(0)).center() - QPoint(0, 1))
    assert widget.get_all_indices() == list(range(5))


def test_edit_number(widget):
    """编辑顺序号会按新位置重新排列条目。"""
    pos = widget.visualItemRect(widget.item(0)).topLeft() + QPoint(20, 18)
    QTest.mouseDClick(widget.viewport(), Qt.MouseButton.LeftButton, pos=pos)
    QApplication.processEvents()
    editor = widget.findChild(QSpinBox)
    assert editor is not None
    assert (editor.minimum(), editor.maximum()) == (1, 5)
    editor.selectAll()
    QTest.keyClicks(editor, '4')
    QTest.keyClick(editor, Qt.Key.Key_Return)
    QApplication.processEvents()
    assert widget.get_all_indices() == [1, 2, 3, 0, 4]
    assert widget.get_checked_indices() == [2, 3, 0, 4]


def test_mouse_drag(widget):
    """用鼠标事件拖动条目，验证最终提交的顺序。"""
    start = widget.visualItemRect(widget.item(0)).center()
    end = widget.visualItemRect(widget.item(3)).center() + QPoint(0, 2)
    QTest.mousePress(widget.viewport(), Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(widget.viewport(), end)
    QTest.mouseRelease(widget.viewport(), Qt.MouseButton.LeftButton, pos=end)
    assert widget.get_all_indices() == [1, 2, 3, 0, 4]
    assert not widget._scroll_timer.isActive()


def test_reorder_groups_follow_saved_sample_order(widget, tmp_path, monkeypatch):
    """带 BOM 的 CSV 往返保留样品名，编组编号对应筛选后保存的顺序。"""
    source = tmp_path / 'source.csv'
    source.write_text('Run10,V,Run1,V,Run2,V,Run3,V\n,10,,1,,2,,3\n', encoding='utf-8-sig')
    window = ReorderMainWindow()
    codes = []

    def generate(dialog):
        dialog.group_mode.setCurrentIndex(1)
        dialog.group_count.setValue(2)
        dialog.split_btn.click()
        dialog.finish_btn.click()
        return dialog.result()

    def read_code(dialog):
        codes.append(dialog.text_edit.toPlainText())
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(GroupSelectionDialog, 'exec', generate)
    monkeypatch.setattr(CodeDialog, 'exec', read_code)
    try:
        _, names = window.logic.load_file(str(source), 2)
        assert names == ['Run10', 'Run1', 'Run2', 'Run3']
        window._populate_list(names)
        samples = window.list_widget
        samples.item(1).setCheckState(Qt.CheckState.Unchecked)
        window.sort_btn.click()
        assert samples.get_all_indices() == [1, 2, 3, 0]
        assert samples.get_checked_indices() == [2, 3, 0]
        window.sort_btn.click()
        assert samples.get_all_indices() == [0, 1, 2, 3]
        assert samples.get_checked_indices() == [0, 2, 3]
        window.sort_btn.click()

        window.export_groups_btn.click()
        assert len(codes) == 1
        assert samples.get_checked_indices() == [2, 3, 0]
        target = tmp_path / 'reordered.csv'
        window.logic.save_reordered(str(target), samples.get_checked_indices())
        assert target.read_text(encoding='utf-8-sig').splitlines()[0] == 'Run2,V,Run3,V,Run10,V'
        dataset = Dataloader(2).load_data(target)
        assert dataset.names == ['Run2', 'Run3', 'Run10']

        namespace = {}
        exec(codes[0], namespace)
        groups = Group(dataset, namespace['groups'])
        assert groups.names == ['1st', '2nd']
        assert groups.sample_ids('1st') == [0, 1]
        assert groups.sample_ids('2nd') == [2]
    finally:
        window.close()
        window.deleteLater()
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_group_preview_styles_manual_selection_and_duplicate_names(widget):
    """按每组数量和勾选追加时，预览保留草稿，重复名称无法提交。"""
    dialog = GroupSelectionDialog(['样品 A', '样品 B', '样品 C'])

    def cell(row, column):
        item = dialog.preview.item(row, column)
        assert item is not None
        return item

    try:
        dialog.group_count.setValue(2)
        dialog.split_btn.click()
        assert dialog.preview.rowCount() == 2
        assert '样品 A' in cell(0, 2).text()
        assert '样品 C' in cell(1, 2).text()
        assert cell(0, 3).text() == 'solid'
        assert cell(1, 3).text() == 'dash'

        cell(0, 0).setText('对照')
        cell(1, 0).setText('对照')
        assert not dialog.finish_btn.isEnabled()
        cell(1, 0).setText('处理')
        assert dialog.finish_btn.isEnabled()

        dialog.list_widget.item(2).setCheckState(Qt.CheckState.Checked)
        dialog.list_widget.item(0).setCheckState(Qt.CheckState.Checked)
        dialog.add_btn.click()
        assert dialog.preview.rowCount() == 3
        assert cell(0, 0).text() == '对照'
        dialog.linestyles_check.setChecked(False)
        assert not (cell(0, 3).flags() & Qt.ItemFlag.ItemIsEnabled)
        dialog.linestyles_check.setChecked(True)
        assert cell(2, 3).text() == 'dashdot'
        dialog.linestyles_check.setChecked(False)
        dialog.finish_btn.click()
        assert dialog.result() == QDialog.DialogCode.Accepted

        namespace = {}
        exec(dialog.get_code(), namespace)
        assert namespace['groups'] == {'对照': {'num': [0, 1]}, '处理': {'num': [2]}, '3rd': {'num': [0, 2]}}
    finally:
        dialog.close()
        dialog.deleteLater()
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
