"""用离屏 Qt 验证面板信号到会话动作的接线。

由包入口 ``plotlib_gui.wiring.Wiring`` 组装真实主窗口与业务协调器，检查导入、分组、计算、工作台、绘图及回填。
验证跨协调器动作、会话通知和退出顺序，并区分业务操作失败与界面刷新异常。
"""

import gc
import os
import sys
from dataclasses import replace
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
# 离屏 WebEngine 测试需要使用软件渲染，以免 Chromium 尝试使用 GPU 时挂起。
os.environ.setdefault('QTWEBENGINE_CHROMIUM_FLAGS', '--disable-gpu')

import numpy as np
import pytest

pytest.importorskip('PySide6')
from PySide6.QtCore import QEvent, QObject, QPoint, Qt, QTimer
from PySide6.QtGui import QTextDocument
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication, QComboBox, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QTreeWidget,
)

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg

from plotlib import PlotlibError, to_table
from plotlib.i18n import tr
from plotlib_gui import i18n, wiring as wiring_module
from plotlib_gui.app import create_application, install_error_hook
from plotlib_gui.editdataset import DatasetDraft, display_step
from plotlib_gui.figure_windows import WINDOW_LIMIT
from plotlib_gui.forms import bar_request, compute_request, curve_request, edit_step
from plotlib_gui.i18n import ui_count, ui_text
from plotlib_gui.main_window import MainWindow
from plotlib_gui.panels.bar_plot_form import BarPlotForm
from plotlib_gui.panels.collect import CollectWizard
from plotlib_gui.panels.combine import CombineDialog
from plotlib_gui.panels.compute import ComputeDialog
from plotlib_gui.panels.curve_plot_form import CurvePlotForm
from plotlib_gui.panels.editdataset import EditDatasetDialog
from plotlib_gui.panels.feedback import ErrorDialog
from plotlib_gui.panels.onset import OnsetDialog
from plotlib_gui.panels.reorder import GroupWorkbenchDialog, ReorderDialog
from plotlib_gui.records import DerivedSource
from plotlib_gui.requests import ComputeRequest, CurveRequest, OperationStep, PerSampleValues
from plotlib_gui.view_types import ComputeFormValues, EditFormValues, FormulaRows
from plotlib_gui.session import Session
from plotlib_gui.theme.qt_theme import ElidedLabel
from plotlib_gui.views import (compute_channel_items, compute_operation_items, compute_preview_values,
                               edit_draft_state, edit_operation_items, edit_result_values, edit_step_summary,
                               edit_table_error_values, formula_check_values, formula_rows_check_values,
                               onset_diagnosis_values,
                               point_source_items, preview_column_items, sample_items, workbench_table_values,
                               x_overview_values)
from plotlib_gui.wiring import Wiring
from plotlib_gui.wiring.common import describe
from plotlib_prep import CollectConfig
from conftest import add_groups, write_samples_file


@pytest.fixture
def app():
    application = create_application(['test'])
    yield application
    for widget in QApplication.topLevelWidgets():
        # 对话框和菜单也算顶层窗口，由父窗口销毁：单独删掉工具条内部的菜单，工具条之后会访问已释放的内存。
        if widget.parent() is None:
            widget.close()
            widget.deleteLater()
    # 显式处理延迟删除，让仍含 Python 重写方法的 Qt 对象在解释器退出前销毁。
    application.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    application.processEvents()


@pytest.fixture
def workbench(monkeypatch, app):
    """
    主窗口接上新 Session。编组工作台的「放弃修改？」和工程的「保存修改吗？」默认答「放弃」：离屏没人点，真实弹窗会一直等着。
    *monkeypatch* 排在 *app* 前面，收尾关窗时替身仍然有效；要核对询问的测试自己再换替身。
    """
    monkeypatch.setattr(GroupWorkbenchDialog, 'confirm_discard', lambda self: True)
    monkeypatch.setattr(MainWindow, 'confirm_project_close', lambda self, name: 'discard')
    session = Session()
    window = MainWindow()
    Wiring(session, window)     # 不留引用：Wiring 挂在主窗口下，靠窗口活着
    gc.collect()
    window.show()
    return session, window


def data_file(tmp_path, name, rows=6):
    t = np.arange(float(rows))
    samples = {f"S{i}": np.column_stack([t, (i + 1) * t, np.cos(t + i)]).tolist() for i in range(3)}
    return str(write_samples_file(tmp_path / name, ["t(s)", "V(V)", "I(A)"], samples))


def open_dialogs(window, cls):
    """主窗口下还开着（没被删）的某种对话框。"""
    QApplication.processEvents()
    return [dialog for dialog in window.findChildren(cls) if dialog.isVisible()]


def bench_previews(monkeypatch):
    """记下数据集工作台每次只读回填的参数：``(窗口, 数据集编号, 标题, 投影, 预选样品)``。"""
    shown = []
    original = EditDatasetDialog.set_preview

    def record(self, dataset_id, title, values, *, selected_samples=None, selected_channels=None):
        shown.append((self, dataset_id, title, values, selected_samples))
        original(self, dataset_id, title, values, selected_samples=selected_samples,
                 selected_channels=selected_channels)

    monkeypatch.setattr(EditDatasetDialog, 'set_preview', record)
    return shown


def click(dialog, text):
    button = next(b for b in dialog.findChildren(QPushButton) if b.text() == text)
    button.click()


def error_text(dialog):
    return dialog.findChild(QPlainTextEdit).toPlainText()


def status_error(window):
    """状态栏当前的错误文字：点「查看详情」，从它发出的信号里取。"""
    texts = []

    def collect(text):
        texts.append(text)

    window.status_strip.error_details_requested.connect(collect)
    window.status_strip.findChild(QPushButton, "errorDetailsButton").click()
    window.status_strip.error_details_requested.disconnect(collect)
    return texts[0] if texts else ""


def result_rows(window):
    tree = window.result_tree.findChild(QTreeWidget)
    return [tree.topLevelItem(i).childCount() for i in range(tree.topLevelItemCount())]


def click_dataset(window, dataset_id):
    """在数据集目录里用鼠标点一个数据集。

    点击发给顶层窗口（QWindow），像真实鼠标一样经过 Qt 的窗口系统层，模态窗口会在这一层拦住它；
    直接发给控件会绕过模态拦截，测不出编辑器挡不挡目录。
    """
    tree = window.dataset_list.findChild(QTreeWidget)
    items = (tree.topLevelItem(i) for i in range(tree.topLevelItemCount()))
    item = next(item for item in items if item.data(0, Qt.ItemDataRole.UserRole) == dataset_id)
    position = tree.viewport().mapTo(window, tree.visualItemRect(item).center())
    QTest.mouseClick(window.windowHandle(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, position)
    QApplication.processEvents()


S1 = '分组方案 1'      # add_groups 和接线（简体中文）建的第一套分组方案


def scheme_tree(window):
    """组目录两级树显示的内容：``[(方案名, [组名, ...]), ...]``。"""
    tree = window.group_list.findChild(QTreeWidget, "groupSchemeTree")
    roots = [tree.topLevelItem(i) for i in range(tree.topLevelItemCount())]
    return [(root.text(0), [root.child(j).text(0) for j in range(root.childCount())]) for root in roots]


def the_workbench(window):
    """唯一的编组工作台。"""
    [dialog] = open_dialogs(window, GroupWorkbenchDialog)
    return dialog


def add_group_in_workbench(window, name, ids):
    """在工作台里勾选并选中样品、添加为新组、改名，再保存。"""
    dialog = the_workbench(window)
    dialog._check_samples(ids)
    for row in range(dialog._sample_list.count()):
        item = dialog._sample_list.item(row)
        item.setSelected(item.data(Qt.ItemDataRole.UserRole) in ids)
    dialog._add_group.click()
    cell = dialog._groups.item(dialog._groups.currentRow(), 0)
    assert cell is not None
    cell.setText(name)
    dialog._submit.click()
    QApplication.processEvents()


def set_members_in_workbench(window, ids, *, save=True):
    """把工作台当前选中的组的成员改成 ids，按需保存。"""
    dialog = the_workbench(window)
    dialog._check_samples(ids)
    dialog._update_members.click()
    if save:
        dialog._submit.click()
    QApplication.processEvents()


def test_import_and_group_flow_refreshes_panels(workbench, tmp_path, monkeypatch):
    """导入 → 目录出现并选中、菜单可用；新建 / 编辑 / 删除分组 → 分组页跟着变；「数据预览」打开工作台按格读值。"""
    session, window = workbench
    previews = bench_previews(monkeypatch)
    assert not window._actions['plot_line'].isEnabled()
    assert window._actions['new_group'].isEnabled()     # 和「管理分组」一样：没有数据集时跳到数据集页

    window.open_data_requested.emit(data_file(tmp_path, "a.csv"), 4)
    [dataset_id] = session.datasets
    assert window.dataset_list.current_id() == dataset_id
    for action in ('data_preview', 'new_group', 'plot_line', 'plot_bar'):
        assert window._actions[action].isEnabled(), action

    window._actions['new_group'].trigger()             # 直接打开工作台；还没有方案，首次保存时才建
    add_group_in_workbench(window, "对照组", (0, 1))
    assert session.entry(dataset_id).schemes[S1].sample_ids("对照组") == [0, 1]
    assert scheme_tree(window) == [(S1, ["对照组"])]
    window.group_list.edit_group_in_scheme_requested.emit(dataset_id, S1, "对照组")
    set_members_in_workbench(window, (0,))
    assert session.entry(dataset_id).schemes[S1].sample_ids("对照组") == [0]
    assert list(session.entry(dataset_id).schemes) == [S1]

    window.group_list.delete_scheme_groups_requested.emit(dataset_id, S1, ["对照组"])
    assert session.entry(dataset_id).schemes[S1].names == []
    assert scheme_tree(window) == [(S1, [])]

    window.data_preview_requested.emit()
    bench, shown_id, _, values, _ = previews[-1]
    assert open_dialogs(window, EditDatasetDialog) == [bench] and shown_id == dataset_id
    assert (values['row_count'], len(values['columns'])) == (6, 9)
    assert values['reader'](2, 0, 2) == np.cos(2.0)                    # 第 2 行、样品 0 通道 2：cos(t + 0)


def test_same_name_datasets_are_told_apart(workbench, tmp_path):
    """导入 A/data.csv 和 B/data.csv：目录行都只显示名称，悬停各自显示完整路径，绘图下拉带上文件夹名。"""
    session, window = workbench
    paths = []
    for folder in ("A", "B"):
        (tmp_path / folder).mkdir()
        paths.append(data_file(tmp_path / folder, "data.csv"))
        window.open_data_requested.emit(paths[-1], 4)

    tree = window.dataset_list.findChild(QTreeWidget)
    rows = [tree.topLevelItem(i) for i in range(tree.topLevelItemCount())]
    assert [row.text(0) for row in rows] == ["data.csv", "data.csv"]
    for row, path in zip(rows, paths):
        document = QTextDocument()
        document.setHtml(row.toolTip(0))
        assert document.toPlainText() == f"data.csv\n{path}"

    window.plot_form_requested.emit('line')
    [form] = open_dialogs(window, CurvePlotForm)
    dataset_ids = set(session.datasets)
    combo = next(c for c in form.findChildren(QComboBox)
                 if dataset_ids <= {c.itemData(i) for i in range(c.count())})
    labels = {combo.itemData(i): combo.itemText(i) for i in range(combo.count())}
    assert [labels[dataset_id] for dataset_id in session.datasets] == ["data.csv · A", "data.csv · B"]


def test_group_page_names_the_current_dataset(workbench, tmp_path):
    """分组页写明是哪个数据集的分组：切换、改名后跟着变，没有方案的派生数据集也写；点目录空白处不变；目录空了就不写。"""
    session, window = workbench
    window.open_data_requested.emit(data_file(tmp_path, 'a.csv'), 4)
    add_groups(session, 1, {'A': {'num': [0]}})
    child = session.derive_dataset(1, [1, 0], name='子集')
    tree, page = window.dataset_list._tree, window.group_list

    def shown() -> tuple[str, int]:
        return page._dataset_name._full_text, len(page._scheme_groups)

    def click(position):
        QTest.mouseClick(tree.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, position)
    assert shown() == ('a.csv', 1)
    session.rename_dataset(1, '改名.csv')
    assert shown() == ('改名.csv', 1)
    click(QPoint(60, tree.viewport().height() - 6))
    assert shown() == ('改名.csv', 1) and window.dataset_list.current_id() == 1
    click(tree.visualItemRect(window.dataset_list._items[child]).center())
    assert shown() == ('子集', 0) and '子集' in page._empty.text()
    session.delete_dataset(child)
    session.delete_dataset(1)
    assert shown() == ('', 0)


def test_group_workbench_keeps_its_dataset(workbench, tmp_path):
    """开着 A 的编组工作台时用鼠标在目录里点 B（工作台不挡目录），保存后修改仍落在 A 上，B 不变。新建和编辑两种都看。"""
    session, window = workbench
    a = session.load(data_file(tmp_path, "a.csv"), 4)
    b = session.load(data_file(tmp_path, "b.csv"), 4)
    for dataset_id in (a, b):
        add_groups(session, dataset_id, {"对照组": {"num": [0]}})

    scenarios = [
        (lambda: window.group_list.new_group_in_scheme_requested.emit(a, S1),
         lambda: add_group_in_workbench(window, "实验组", (2,)),
         lambda groups: groups.sample_ids("实验组") == [2]),
        (lambda: window.group_list.edit_group_in_scheme_requested.emit(a, S1, "对照组"),
         lambda: set_members_in_workbench(window, (0, 1)),
         lambda groups: groups.sample_ids("对照组") == [0, 1]),
    ]
    for open_editor, submit, changed in scenarios:
        click_dataset(window, a)
        open_editor()
        click_dataset(window, b)
        assert window.dataset_list.current_id() == b        # 点击没被编辑器拦住
        submit()
        assert changed(session.entry(a).schemes[S1])
        assert session.entry(b).schemes[S1].to_config() == {"对照组": {"num": [0]}}


def test_group_workbench_is_single_and_guards_drafts(workbench, tmp_path, monkeypatch):
    """
    全局只有一个编组工作台：同一数据集换组不丢草稿；换数据集时有改动才问，选「继续编辑」就不换；
    有改动时别处删组，保存被底稿拦下、草稿还在；干净时跟着别处的修改重读；保存成功留在原组、底稿更新；
    数据集改名只改标题，删除绑定的数据集时关窗。右键「查看该组数值」按该组样品打开数据预览。
    """
    session, window = workbench
    messages = []
    show_message = window.status_strip.show_message
    monkeypatch.setattr(window.status_strip, 'show_message',
                        lambda text, level='info', details='': (messages.append((level, text)),
                                                                show_message(text, level, details)))
    replies = []        # confirm_discard 的回答；有改动却没准备回答时 pop 报错，测出多余的询问
    monkeypatch.setattr(GroupWorkbenchDialog, 'confirm_discard',
                        lambda self: replies.pop(0) if self.has_changes() else True)
    a = session.load(data_file(tmp_path, "a.csv"), 4)
    b = session.load(data_file(tmp_path, "b.csv"), 4)
    add_groups(session, a, {"1st": {"num": [0]}, "2nd": {"num": [1], "note": "自定义"}})
    session.add_scheme(b)

    previews = bench_previews(monkeypatch)
    window.group_list.scheme_group_values_requested.emit(a, S1, ["2nd"])
    assert [(shown[1], shown[4]) for shown in previews] == [(a, [1])]

    # 同一数据集换组：同一个窗口，草稿还在
    window.group_list.edit_group_in_scheme_requested.emit(a, S1, "1st")
    dialog = the_workbench(window)
    set_members_in_workbench(window, (0, 2), save=False)
    window.group_list.edit_group_in_scheme_requested.emit(a, S1, "2nd")
    assert the_workbench(window) is dialog and dialog._current_group().name == "2nd" and dialog.has_changes()

    # 换数据集：选「继续编辑」不换
    replies.append(False)
    window.group_list.new_group_in_scheme_requested.emit(b, S1)
    assert dialog._dataset == a and dialog.has_changes() and replies == []

    # 有改动时别处删组：草稿不重读；保存被底稿拦下，报错，分组和草稿都不变
    window.group_list.delete_scheme_groups_requested.emit(a, S1, ["2nd"])
    assert [group.name for group in dialog._draft] == ["1st", "2nd"]
    dialog._submit.click()
    [error] = open_dialogs(window, ErrorDialog)
    assert error_text(error).startswith(ui_text('error.group_failed', error=""))
    error.close()
    assert session.entry(a).schemes[S1].names == ["1st"] and dialog.has_changes()

    # 放弃修改换到 B，再回到 A；干净的工作台跟着别处的修改重读
    replies.append(True)
    window.group_list.new_group_in_scheme_requested.emit(b, S1)
    assert the_workbench(window) is dialog and dialog._dataset == b and replies == []
    window.group_list.edit_group_in_scheme_requested.emit(a, S1, "1st")
    add_groups(session, a, {"3rd": {"num": [2]}})
    assert [group.name for group in dialog._draft] == ["1st", "3rd"] and not dialog.has_changes()

    # 保存成功：留在原组、没有改动；底稿跟着更新，接着再存一次也成功
    dialog.select_group("3rd")
    dialog._set_group_style("linestyle", "dash")
    dialog._submit.click()
    assert list(session.entry(a).schemes[S1].to_config().items()) == [
        ("1st", {"num": [0]}), ("3rd", {"num": [2], "linestyle": "dash"})]
    assert the_workbench(window) is dialog and not dialog.has_changes() and dialog._current_group().name == "3rd"
    assert messages[-1] == ('success', ui_text('status.groups_saved', dataset="a.csv"))
    dialog._move_group(-1)
    dialog._submit.click()
    assert session.entry(a).schemes[S1].names == ["3rd", "1st"]

    # 改名只改标题、草稿不动；删除绑定的数据集时关窗
    set_members_in_workbench(window, (1,), save=False)
    session.rename_dataset(a, "改名.csv")
    assert dialog.has_changes() and any('改名.csv' in label.toolTip() for label in dialog.findChildren(ElidedLabel))
    session.delete_dataset(a)
    assert open_dialogs(window, GroupWorkbenchDialog) == []


def test_group_scheme_actions_and_workbench_binding(workbench, tmp_path, monkeypatch):
    """
    组目录的方案动作：新建、复制后定位到新方案，改名后定位到新名字，删除后目录跟着变；失败时报错、目录不变。
    编组工作台按「数据集 + 方案」绑定：同一数据集换方案时有改动才问，选「继续编辑」就不换；「编辑方案」选中第一组；
    绑定的方案改名时跟着用新名、草稿保留，保存进改名后的方案；绑定的方案删掉时关窗，不再询问。
    """
    session, window = workbench
    messages = []
    show_message = window.status_strip.show_message
    monkeypatch.setattr(window.status_strip, 'show_message',
                        lambda text, level='info', details='': (messages.append((level, text)),
                                                                show_message(text, level, details)))
    replies = []        # confirm_discard 的回答；有改动却没准备回答时 pop 报错，测出多余的询问
    monkeypatch.setattr(GroupWorkbenchDialog, 'confirm_discard',
                        lambda self: replies.pop(0) if self.has_changes() else True)
    window.open_data_requested.emit(data_file(tmp_path, "a.csv"), 4)
    [a] = session.datasets
    group_list = window.group_list
    s2 = '分组方案 2'

    # 新建、复制：定位到新方案
    group_list.add_scheme_requested.emit(a)
    assert scheme_tree(window) == [(S1, [])] and group_list.current_scheme() == S1
    assert messages[-1] == ('success', ui_text('status.scheme_added', name=S1))
    group_list.new_group_in_scheme_requested.emit(a, S1)
    dialog = the_workbench(window)
    add_group_in_workbench(window, "A", (0, 1))
    group_list.copy_scheme_requested.emit(a, S1)
    assert scheme_tree(window) == [(S1, ["A"]), (s2, ["A"])] and group_list.current_scheme() == s2
    assert messages[-1] == ('success', ui_text('status.scheme_copied', source=S1, name=s2))

    # 同一数据集换方案：有改动才问，选「继续编辑」就不换
    group_list.edit_group_in_scheme_requested.emit(a, s2, "A")
    assert the_workbench(window) is dialog and dialog._scheme == s2
    set_members_in_workbench(window, (2,), save=False)
    replies.append(False)
    group_list.edit_scheme_requested.emit(a, S1)
    assert dialog._scheme == s2 and dialog.has_changes() and replies == []

    # 改名：目录定位到新名字；工作台跟着用新名、草稿保留，保存进改名后的方案
    group_list.rename_scheme_requested.emit(a, s2, " 对照方案 ")
    assert scheme_tree(window) == [(S1, ["A"]), ("对照方案", ["A"])] and group_list.current_scheme() == "对照方案"
    assert messages[-1] == ('success', ui_text('status.scheme_renamed', old=s2, name="对照方案"))
    assert the_workbench(window) is dialog and dialog._scheme == "对照方案" and dialog.has_changes()
    dialog._submit.click()
    assert session.entry(a).schemes["对照方案"].sample_ids("A") == [2]
    assert session.entry(a).schemes[S1].sample_ids("A") == [0, 1]

    # 编辑方案：没有改动时直接换，选中第一组
    group_list.edit_scheme_requested.emit(a, S1)
    assert dialog._scheme == S1 and dialog._current_group().name == "A"

    # 失败：重名、方案不存在，报错，目录不变
    for act in (lambda: group_list.rename_scheme_requested.emit(a, S1, "对照方案"),
                lambda: group_list.copy_scheme_requested.emit(a, "无"),
                lambda: group_list.delete_schemes_requested.emit(a, [S1, "无"])):
        before = scheme_tree(window)
        act()
        [error] = open_dialogs(window, ErrorDialog)
        assert error_text(error).startswith(ui_text('error.group_failed', error=""))
        error.close()
        assert scheme_tree(window) == before

    # 删掉绑定的方案：有改动也直接关窗，不再询问
    set_members_in_workbench(window, (3,), save=False)
    group_list.delete_schemes_requested.emit(a, [S1])
    assert scheme_tree(window) == [("对照方案", ["A"])]
    assert open_dialogs(window, GroupWorkbenchDialog) == []
    assert messages[-1] == ('success', ui_count('status.schemes_deleted', 1))


def test_exit_asks_about_group_draft_before_closing(workbench, tmp_path, monkeypatch):
    """
    退出程序时先问编组工作台的草稿，再问数据集工作台，都同意才关主窗口。
    前者选「继续编辑」时不再往下问；后者选「继续编辑」时编组草稿仍在。
    """
    session, window = workbench
    window.open_data_requested.emit(data_file(tmp_path, "a.csv"), 4)
    [a] = session.datasets
    window.group_list.new_group_in_scheme_requested.emit(a, None)
    add_group_in_workbench(window, "A", (0, 1))
    set_members_in_workbench(window, (2,), save=False)
    groups = the_workbench(window)
    window.dataset_list.edit_dataset_requested.emit(a)
    [bench] = open_dialogs(window, EditDatasetDialog)
    monkeypatch.setattr(bench, 'table_changed', lambda: True)
    asked, discard = [], []
    monkeypatch.setattr(GroupWorkbenchDialog, 'confirm_discard',
                        lambda self: (asked.append(('组', window.isVisible())), discard.pop(0))[1]
                        if self.has_changes() else True)
    monkeypatch.setattr(EditDatasetDialog, 'confirm_close',
                        lambda self, can_save, can_export=False: (asked.append(('数据集', window.isVisible())), choices.pop(0))[1])

    for discard[:], choices, expected in (([False], [], ['组']), ([True], ['keep'], ['组', '数据集'])):
        asked.clear()
        assert not window.close() and window.isVisible()
        assert asked == [(name, True) for name in expected]
        assert the_workbench(window) is groups and groups.has_changes()
        assert open_dialogs(window, EditDatasetDialog) == [bench]
    asked.clear()
    discard[:], choices = [True], ['discard']
    assert window.close() and not window.isVisible()
    assert asked == [('组', True), ('数据集', True)] and open_dialogs(window, GroupWorkbenchDialog) == []


def test_new_group_without_schemes_creates_scheme_on_first_save(workbench, tmp_path):
    """
    还没有分组方案的数据集点「新建分组」：直接打开工作台、不先建方案，取消什么都不留；首次保存不合法时报错，
    也不留空方案。再点一次、编组并保存时一次建好首套方案，工作台改绑它、目录定位到它，之后再存改同一套。
    """
    session, window = workbench
    window.open_data_requested.emit(data_file(tmp_path, "a.csv"), 4)
    [a] = session.datasets

    window._actions['new_group'].trigger()
    dialog = the_workbench(window)
    assert (dialog._dataset, dialog._scheme) == (a, None) and session.entry(a).schemes == {}
    dialog.reject()                                     # 取消：草稿没改动，直接关
    assert open_dialogs(window, GroupWorkbenchDialog) == [] and session.entry(a).schemes == {}
    assert scheme_tree(window) == []

    window._actions['new_group'].trigger()
    the_workbench(window).save_scheme_requested.emit(a, None, {"bad": {"num": [99]}})
    [error] = open_dialogs(window, ErrorDialog)
    assert error_text(error).startswith(ui_text('error.group_failed', error=""))
    error.close()
    assert session.entry(a).schemes == {}

    add_group_in_workbench(window, "对照组", (0, 1))
    dialog = the_workbench(window)
    assert scheme_tree(window) == [(S1, ["对照组"])] and window.group_list.current_scheme() == S1
    assert dialog._scheme == S1 and not dialog.has_changes()
    set_members_in_workbench(window, (0,))
    assert list(session.entry(a).schemes) == [S1] and session.entry(a).schemes[S1].sample_ids("对照组") == [0]


def test_sample_actions_open_preview_reorder_and_workbench(workbench, tmp_path, monkeypatch):
    """验证目录的三条样品动作都使用传入的数据集和实际样品号。

    预览预选样品，派生按目录顺序预勾选并排在前面，编组按当前方案、首套方案、待创建草稿的顺序定位。
    """
    session, window = workbench
    for name in "ab":
        window.open_data_requested.emit(data_file(tmp_path, f"{name}.csv"), 4)
    a, b = session.datasets
    catalog = window.dataset_list

    previews = bench_previews(monkeypatch)
    catalog.samples_preview_requested.emit(a, [2, 0])
    assert [(shown[1], shown[4]) for shown in previews] == [(a, [2, 0])]

    catalog.samples_derive_requested.emit(a, [2, 0])
    [reorder] = [d for d in open_dialogs(window, ReorderDialog) if not isinstance(d, GroupWorkbenchDialog)]
    assert reorder._ordered_samples() == [2, 0, 1] and reorder._checked_samples() == [2, 0]
    reorder.submit_requested.emit(a, reorder._checked_samples(), {})
    assert session.entry(max(session.datasets)).source == DerivedSource(parent_id=a, description='重排')

    catalog.samples_group_requested.emit(a, [1, 2])          # 还没有方案：首次保存才建
    dialog = the_workbench(window)
    assert (dialog._dataset, dialog._scheme, dialog._checked_samples()) == (a, None, [1, 2])
    assert session.entry(a).schemes == {}

    first, second = session.add_scheme(a), session.add_scheme(a)
    click_dataset(window, a)
    catalog.samples_group_requested.emit(a, [0])              # 组页没选方案：第一套
    assert (dialog._dataset, dialog._scheme, dialog._checked_samples()) == (a, first, [0])
    window.group_list.select_scheme(second)
    catalog.samples_group_requested.emit(a, [0, 2])           # 组页选中的那套
    assert (dialog._dataset, dialog._scheme, dialog._checked_samples()) == (a, second, [0, 2])
    assert session.entry(b).schemes == {}


def test_dataset_menu_acts_on_its_row(workbench, tmp_path, monkeypatch):
    """
    目录右键菜单和双击带的是那一行的编号：两个同名数据集，当前选中 B，对 A 发预览、新建分组、删除，都落在 A 上。
    预览复用同一个窗口；被批次引用时拒绝删除并报出批次编号，删掉这批后能删；删别的行保留当前选择，删当前行清空选择；
    预览显示的数据集被删后清空。
    """
    session, window = workbench
    messages = []
    show_message = window.status_strip.show_message
    monkeypatch.setattr(window.status_strip, 'show_message',
                        lambda text, level='info', details='': (messages.append((level, text)),
                                                                show_message(text, level, details)))
    for folder, rows in (("A", 6), ("B", 4)):       # 同名同样品，只有行数不同，预览靠它分辨
        (tmp_path / folder).mkdir()
        window.open_data_requested.emit(data_file(tmp_path / folder, "data.csv", rows), 4)
    a, b = session.datasets
    assert window.dataset_list.current_id() == b
    tree = window.dataset_list.findChild(QTreeWidget)

    previews = bench_previews(monkeypatch)

    def preview_rows():
        [bench] = open_dialogs(window, EditDatasetDialog)     # 始终只有一个（干净的）工作台
        values = [shown[3] for shown in previews if shown[0] is bench][-1]
        return 0 if values is None else values['row_count']

    for dataset_id, rows in ((a, 6), (b, 4), (a, 6)):
        window.dataset_list.preview_requested.emit(dataset_id)
        assert preview_rows() == rows, dataset_id
    window.data_preview_requested.emit()                # 菜单栏的入口仍按当前选择
    assert preview_rows() == 4

    add_groups(session, a, {"1st": {"num": [0]}, "3rd": {"num": [1]}})
    menu = window.dataset_list._dataset_menu(a)
    action = next(action for action in menu.actions() if action.text() == ui_text("workspace.new_group_action"))
    action.trigger()                                    # 右键「新建分组」：选中这一行，直接打开首套方案的工作台
    assert window.dataset_list.current_id() == a and scheme_tree(window) == [(S1, ["1st", "3rd"])]
    dialog = the_workbench(window)
    assert (dialog._dataset, dialog._scheme) == (a, S1)
    action.trigger()
    assert open_dialogs(window, GroupWorkbenchDialog) == [dialog]
    dialog._check_samples((0, 1, 2))
    dialog._linestyles.setChecked(False)
    dialog._amount.setValue(2)
    dialog._apply_grouping.click()                      # 续编接在草稿里的 3rd 后面
    first, second = dialog._groups.item(2, 0), dialog._groups.item(3, 0)
    assert first is not None and second is not None and (first.text(), second.text()) == ("4th", "5th")
    first.setText("3rd")
    assert not dialog._submit.isEnabled()
    first.setText("4th")
    dialog.save_scheme_requested.emit(a, S1, {"bad": {"num": [99]}})
    assert open_dialogs(window, GroupWorkbenchDialog) == [dialog]
    [group_error] = open_dialogs(window, ErrorDialog)
    group_error.close()
    saved_draft = dialog._groups.item(2, 0)
    assert saved_draft is not None and saved_draft.text() == "4th"
    dialog._submit.click()
    assert open_dialogs(window, GroupWorkbenchDialog) == [dialog] and not dialog.has_changes()   # 保存后留在工作台
    assert session.entry(a).schemes[S1].to_config() == {
        "1st": {"num": [0]}, "3rd": {"num": [1]}, "4th": {"num": [0, 1]}, "5th": {"num": [2]},
    }
    assert session.entry(b).schemes == {} and len(session.datasets) == 2
    window.catalog_tabs.setCurrentIndex(0)              # 右键「新建分组」把当前行换成了 A：在数据集页点回 B
    click_dataset(window, b)
    assert window.dataset_list.current_id() == b

    window.dataset_list.preview_requested.emit(a)
    batch_id = session.plot(CurveRequest(dataset_id=a))
    window.dataset_list.delete_requested.emit(a)
    [error] = open_dialogs(window, ErrorDialog)
    assert error_text(error).startswith(ui_text('error.delete_failed', error="")) and f"[{batch_id}]" in error_text(error)
    assert set(session.datasets) == {a, b} and tree.topLevelItemCount() == 2
    error.close()

    window.result_tree.delete_batch_requested.emit(batch_id)
    steps = [   # 删的编号、预览显示的编号、删后的当前选择、删后预览的行数
        (a, b, b, 4),       # 删别的行：当前选择和预览都不动
        (b, b, None, 0),    # 删当前行、也是预览显示的：选择清空，预览清空、窗口留着
    ]
    for deleted, previewed, current, rows in steps:
        window.dataset_list.preview_requested.emit(previewed)
        window.dataset_list.delete_requested.emit(deleted)
        assert deleted not in session.datasets, deleted
        assert messages[-1] == ('success', ui_text('status.dataset_deleted', name="data.csv")), deleted
        assert window.dataset_list.current_id() == current, deleted
        assert tree.topLevelItemCount() == len(session.datasets), deleted
        assert preview_rows() == rows, deleted


def test_plot_forms_submit_and_refill(workbench, tmp_path):
    """两种表单：点「绘制」→ 目录出现一批；关掉重开 → 回填上次提交的设置，再转回设置与之相等。"""
    session, window = workbench
    window.open_data_requested.emit(data_file(tmp_path, "a.csv"), 4)
    [dataset_id] = session.datasets
    add_groups(session, dataset_id, {"对照组": {"num": [0, 1]}})

    def adjust_bar(form):
        values = form.values()
        values.update(reduce='mean', errors='std')
        form.set_values(values)

    def adjust_curve(form):
        values = form.values()
        values.update(by='group', group_scheme=S1, backend='plotly')     # 按分组要选明方案
        form.set_values(values)

    scenarios = [
        ('line', CurvePlotForm, adjust_curve, lambda: session.last_curve, curve_request),
        ('bar', BarPlotForm, adjust_bar, lambda: session.last_bar, bar_request),
    ]
    for kind, form_type, adjust, last, to_request in scenarios:
        window.plot_form_requested.emit(kind)
        [form] = open_dialogs(window, form_type)
        assert form.values()['dataset'] == dataset_id      # 新表单预选目录里的当前数据集
        window.plot_form_requested.emit(kind)               # 再点菜单不另开一个
        assert open_dialogs(window, form_type) == [form]

        adjust(form)
        if form_type is CurvePlotForm:      # 开着表单时分组变了，表单跟着更新（按分组时显示组数）
            add_groups(session, dataset_id, {"实验组": {"num": [2]}})
            labels = [label.text() for label in form.findChildren(QLabel)]
            assert ui_count("curve.groups_count", 2) in labels
        batches_before = len(session.batches)
        click(form, ui_text("common.plot"))
        assert len(session.batches) == batches_before + 1
        submitted = last()
        assert submitted is not None and submitted.dataset_id == dataset_id

        form.close()
        assert open_dialogs(window, form_type) == []
        window.plot_form_requested.emit(kind)
        [reopened] = open_dialogs(window, form_type)
        assert to_request(reopened.values()) == submitted
        reopened.close()

    # 上次提交的曲线图里没有散点图层：从「散点图…」打开给新表单，只预选数据集
    window.plot_form_requested.emit('scatter')
    [scatter] = open_dialogs(window, CurvePlotForm)
    assert [layer['kind'] for layer in scatter.values()['layers']] == ['scatter']
    assert scatter.values()['dataset'] == dataset_id

    # 散点表单开着时再点「折线图…」「散点图…」：复用同一个表单、草稿不动，之后添加的图层跟着菜单选的画法
    add = next(b for b in scatter.layers.findChildren(QPushButton) if b.text() == ui_text("layer.add"))
    for kind in ('line', 'scatter'):
        draft = scatter.values()
        window.plot_form_requested.emit(kind)
        assert open_dialogs(window, CurvePlotForm) == [scatter] and scatter.values() == draft
        add.click()
        assert scatter.values()['layers'][-1]['kind'] == kind
    assert [layer['kind'] for layer in scatter.values()['layers']] == ['scatter', 'line', 'scatter']

    assert len(result_rows(window)) == 2
    window.result_tree.delete_batch_requested.emit(min(session.batches))
    assert len(session.batches) == 1 and len(result_rows(window)) == 1


class PaintCounter(QObject):
    """记下被观察的控件收到了几次绘制事件。"""

    def __init__(self):
        super().__init__()
        self.count = 0

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Paint:
            self.count += 1
        return False


def test_busy_indicator_is_painted_before_plotting(workbench, tmp_path, monkeypatch):
    """
    绘图开始前完成忙碌提示重绘，并将光标设为等待状态。
    画之前让出的那一下里，定时器触发的第二次「绘制」被忽略、关掉表单不出错，只画出一批；
    结束后（成功或失败）提示消失、光标恢复，之后还能照常绘图。
    """
    session, window = workbench
    window.open_data_requested.emit(data_file(tmp_path, "a.csv"), 4)
    busy = window.status_strip.findChild(QLabel, "busyIndicator")
    counter = PaintCounter()
    busy.installEventFilter(counter)
    seen = []       # 每次 Session.plot 开始时：(提示可见, 提示画过, 等待光标)
    plot = session.plot

    def recording_plot(request):
        seen.append((busy.isVisible(), counter.count > 0, QApplication.overrideCursor() is not None))
        return plot(request)

    monkeypatch.setattr(session, 'plot', recording_plot)

    def open_form():
        window.plot_form_requested.emit('line')
        [form] = open_dialogs(window, CurvePlotForm)
        counter.count = 0
        return form

    try:
        form = open_form()
        QTimer.singleShot(0, lambda: click(form, ui_text("common.plot")))     # 让步期间第二次「绘制」
        QTimer.singleShot(0, form.close)                                        # 让步期间关掉表单
        click(form, ui_text("common.plot"))
        QApplication.processEvents()        # 没被处理掉的定时器在这里也会触发
        assert len(session.batches) == 1 and open_dialogs(window, CurvePlotForm) == []

        form = open_form()                  # 失败：转换设置时报错，标记照样清掉
        form.plot_requested.emit({**form.values(), 'dataset': None})
        for dialog in open_dialogs(window, ErrorDialog):
            dialog.close()
        click(form, ui_text("common.plot"))
        assert len(session.batches) == 2

        assert seen == [(True, True, True)] * 2
        assert not busy.isVisible() and QApplication.overrideCursor() is None
    finally:
        busy.removeEventFilter(counter)


def test_new_forms_fit_the_dataset(workbench, tmp_path):
    """
    数据集只有通道 0（每个样品 2 列）时，首次打开的表单就选在通道 0 上：柱状图通道是 [0]，不改设置也能画出来；
    从「散点图…」进来的首个图层是散点，X、Y 都是通道 0。
    """
    session, window = workbench
    samples = {f"S{i}": [[float(i + 1)]] for i in range(3)}     # 每个样品一行，柱状图不汇总也能画
    window.open_data_requested.emit(str(write_samples_file(tmp_path / "one.csv", ["V(V)"], samples)), 2)
    [dataset_id] = session.datasets

    window.plot_form_requested.emit('bar')
    [bar] = open_dialogs(window, BarPlotForm)
    assert bar.values()['dataset'] == dataset_id and bar.values()['channels'] == [0]
    click(bar, ui_text("common.plot"))
    assert len(session.batches) == 1

    window.plot_form_requested.emit('scatter')
    [curve] = open_dialogs(window, CurvePlotForm)
    [layer] = curve.values()['layers']
    assert (layer['kind'], layer['x'], layer['y']) == ('scatter', 0, 0)


def test_action_failures_are_reported_and_change_nothing(workbench, tmp_path):
    """动作失败：弹出错误详情、状态栏显示失败，Session 不变。"""
    session, window = workbench
    good = data_file(tmp_path, "a.csv")
    window.open_data_requested.emit(good, 4)
    [dataset_id] = session.datasets
    add_groups(session, dataset_id, {"对照组": {"num": [0]}})

    window.plot_form_requested.emit('line')
    [form] = open_dialogs(window, CurvePlotForm)

    def plot_without_dataset():
        form.plot_requested.emit({**form.values(), 'dataset': None})

    def edit_with_bad_color():
        window.group_list.edit_group_in_scheme_requested.emit(dataset_id, S1, "对照组")
        the_workbench(window).save_scheme_requested.emit(dataset_id, S1, {"对照组": {"num": [0], "color": "不是颜色"}})

    failures = [
        ('error.import_failed', lambda: window.open_data_requested.emit(str(tmp_path / "missing.csv"), 4)),
        ('error.import_failed', lambda: window.open_data_requested.emit(good, 3)),
        ('error.plot_failed', plot_without_dataset),
        ('error.group_failed', lambda: window.group_list.delete_scheme_groups_requested.emit(dataset_id, S1, ["没有这组"])),
        ('error.group_failed', edit_with_bad_color),
        ('error.delete_failed', lambda: window.result_tree.delete_batch_requested.emit(99)),
    ]
    for message_key, act in failures:
        before = (dict(session.datasets), dict(session.batches), session.entry(dataset_id).schemes[S1].to_config())
        errors_before = len(open_dialogs(window, ErrorDialog))
        act()
        expected = ui_text(message_key, error="")
        errors = open_dialogs(window, ErrorDialog)
        assert len(errors) == errors_before + 1, message_key
        assert error_text(errors[-1]).startswith(expected), message_key
        assert status_error(window) == error_text(errors[-1]), message_key     # 「查看详情」和自动弹窗一样，带调用栈
        after = (dict(session.datasets), dict(session.batches), session.entry(dataset_id).schemes[S1].to_config())
        assert after == before, message_key


def test_describe_uses_readable_text():
    """失败说明：普通 KeyError 取原文（不带引号）；库的 PlotlibKeyError 用按语言格式化的消息，不露出消息键；空消息用类型名。"""
    from plotlib import errors, i18n

    library_error = errors.PlotlibKeyError('dataset.no_field', key='abc')
    for exc, expected in [
        (KeyError("批次 3 不存在"), "批次 3 不存在"),
        (library_error, i18n.tr('dataset.no_field', key='abc')),
        (ValueError(), "ValueError"),
    ]:
        assert describe(exc) == expected, exc
    assert 'dataset.no_field' not in describe(library_error)


def test_refresh_errors_go_to_error_hook_not_action(workbench, tmp_path, monkeypatch):
    """面板刷新出错：动作照样成功（批次已加），不报「绘图失败」，而是交给 excepthook 报「界面出错」。"""
    session, window = workbench
    window.open_data_requested.emit(data_file(tmp_path, "a.csv"), 4)
    seen = []
    monkeypatch.setattr(sys, 'excepthook', lambda *exc_info: seen.append(exc_info[1]))
    install_error_hook(window)

    def broken(*_args, **_kwargs):
        raise RuntimeError("结果目录坏了")

    monkeypatch.setattr(wiring_module, 'result_items', broken)
    window.plot_form_requested.emit('line')
    [form] = open_dialogs(window, CurvePlotForm)
    click(form, ui_text("common.plot"))

    assert len(session.batches) == 1
    # 批次通知会整树刷新目录，出错交给钩子；弹出的都是「界面出错」，没有「绘图失败」
    assert seen and all(str(exc) == "结果目录坏了" for exc in seen)
    texts = [error_text(error) for error in open_dialogs(window, ErrorDialog)]
    assert len(texts) == len(seen)
    assert all(text.startswith(ui_text('error.unexpected')) and "结果目录坏了" in text for text in texts)

    # 绘图成功的提示会盖掉状态栏里的错误；改名之后没有成功提示，「查看详情」和自动弹窗一样，带调用栈
    session.rename_dataset(next(iter(session.datasets)), "b.csv")
    [*_, last] = open_dialogs(window, ErrorDialog)
    assert status_error(window) == error_text(last) and "Traceback" in error_text(last)


def test_error_hook_survives_its_own_failures(workbench, monkeypatch):
    """
    错误钩子自己出问题时：弹窗过程中又进来异常不递归、只弹一个窗；状态栏出错、主窗口已销毁时钩子不再抛出。
    各种异常都交给原钩子保留终端记录。
    """
    _session, window = workbench
    seen = []
    monkeypatch.setattr(sys, 'excepthook', lambda *exc_info: seen.append(str(exc_info[1])))
    install_error_hook(window)
    hook = sys.excepthook

    def report_again(*_args):       # 写状态栏时又有一个异常交给钩子（比如弹窗引起的刷新出错）
        hook(RuntimeError, RuntimeError("嵌套"), None)

    def broken(*_args):
        raise RuntimeError("状态栏坏了")

    scenarios = [(report_again, ["重入", "嵌套"], 1), (broken, ["出错"], 0)]
    for show_message, expected_seen, new_dialogs in scenarios:
        monkeypatch.setattr(window.status_strip, 'show_message', show_message)
        seen.clear()
        dialogs_before = len(open_dialogs(window, ErrorDialog))
        hook(ValueError, ValueError(expected_seen[0]), None)     # 不抛出
        assert seen == expected_seen
        assert len(open_dialogs(window, ErrorDialog)) == dialogs_before + new_dialogs

    window.close()
    window.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    seen.clear()
    hook(ValueError, ValueError("窗口没了"), None)       # 不抛出
    assert seen == ["窗口没了"]


def test_plot_opens_windows_and_catalog_follows(workbench, tmp_path, monkeypatch):
    """
    画完开这批的窗口（整批打开，激活第一张）、目录标出可见与当前；关掉窗口目录变「已关闭」，双击重开；隐藏后目录变「已隐藏」，双击恢复；删批次先关窗口再释放图。
    窗口开关和隐藏仅更新对应目录行的状态，数据集改名触发整树刷新。
    """
    import matplotlib.pyplot as plt

    session, window = workbench
    window.open_data_requested.emit(data_file(tmp_path, "a.csv"), 4)
    window.plot_form_requested.emit('line')
    [form] = open_dialogs(window, CurvePlotForm)
    values = form.values()
    values['by'] = 'sample'
    form.set_values(values)
    click(form, ui_text("common.plot"))
    [batch_id] = session.batches
    figures = session.batches[batch_id].figures
    tree = window.result_tree.findChild(QTreeWidget)

    def windows():
        QApplication.processEvents()
        return {w.windowTitle(): w for w in window.mdi_area.subWindowList() if w.isVisible()}

    def row_states():
        root = tree.topLevelItem(0)
        return [root.child(i).data(0, Qt.ItemDataRole.AccessibleTextRole).rsplit(" · ", 1)[1]
                for i in range(root.childCount())]

    titles = [f"[{ui_text('figure.batch_tag', id=batch_id)}] S{i}" for i in range(3)]      # 批号徽标 + 纯图名
    assert set(windows()) == set(titles)
    assert row_states() == [ui_text('result.active'), ui_text('result.open'), ui_text('result.open')]  # 激活第一张
    assert windows()[titles[2]].findChild(FigureCanvasQTAgg).figure is figures[2].fig

    rebuilds = []
    full_items = wiring_module.result_items

    def counted(*args, **kwargs):
        rebuilds.append(1)
        return full_items(*args, **kwargs)

    monkeypatch.setattr(wiring_module, 'result_items', counted)
    windows()[titles[0]].close()
    assert row_states()[0] == ui_text('result.closed')
    window.result_tree.open_requested.emit(batch_id, 0)
    assert titles[0] in windows()
    assert row_states()[0] == ui_text('result.active')

    hidden = windows()[titles[1]]
    window.result_tree.hide_requested.emit(batch_id, 1)          # 目录右键「隐藏窗口」
    assert titles[1] not in windows()
    assert row_states()[1] == ui_text('result.hidden')
    window.result_tree.open_requested.emit(batch_id, 1)          # 双击恢复：还是原来那个窗口
    assert windows().get(titles[1]) is hidden and row_states()[1] == ui_text('result.active')
    assert rebuilds == []

    session.rename_dataset(session.batches[batch_id].recipe.dataset_id, "改名后.csv")    # 批次标题跟着改名
    assert "改名后.csv" in tree.topLevelItem(0).text(0) and rebuilds

    open_figures = {id(drawn.fig) for drawn in figures.values()}
    window.result_tree.delete_batch_requested.emit(batch_id)
    assert windows() == {} and session.batches == {}
    assert not open_figures & {id(plt.figure(num)) for num in plt.get_fignums()}     # 图已交还 pyplot 关闭


def test_catalog_bulk_deletes_and_group_values(workbench, tmp_path, monkeypatch):
    """
    三个目录的多选动作（面板已确认过）：
    - 多组查看数值：按组合并样品（去重），打开一次预览并预选；
    - 删除多个分组、多批、多个数据集：各走 Session 的批量入口，成功后状态栏报数量；
      数据集还被批次引用时整次拒绝、报错，什么都不删；
    - 删多批前先关掉这些批的窗口，开着的批次编辑、单图编辑窗口跟着关；
    - 删多个数据集后，显示其中一个的数据预览清空。
    """
    from plotlib_gui.panels.figure_edit import FigureEditDialog

    session, window = workbench
    messages = []
    show_message = window.status_strip.show_message
    monkeypatch.setattr(window.status_strip, 'show_message',
                        lambda text, level='info', details='': (messages.append((level, text)),
                                                                show_message(text, level, details)))
    for name in 'abc':
        window.open_data_requested.emit(data_file(tmp_path, f"{name}.csv"), 4)
    a, b, c = session.datasets
    add_groups(session, a, {'A': {'num': [0]}, 'B': {'num': [2, 0]}, 'C': {'num': [1]}})

    previews = bench_previews(monkeypatch)
    window.group_list.scheme_group_values_requested.emit(a, S1, ['B', 'A'])
    assert [(shown[1], shown[4]) for shown in previews] == [(a, [2, 0])]
    window.group_list.delete_scheme_groups_requested.emit(a, S1, ['A', 'C'])
    assert session.entry(a).schemes[S1].names == ['B']
    assert messages[-1] == ('success', ui_count('status.groups_deleted', 2))

    b1 = session.plot(CurveRequest(dataset_id=b, by='sample'))
    b2 = session.plot(CurveRequest(dataset_id=c))
    window.result_tree.open_many_requested.emit([(b1, 0), (b1, 1), (b2, 'main')])
    window.result_tree.edit_batch_requested.emit(b1)
    window.result_tree.edit_figure_requested.emit(b2, 'main')
    assert open_dialogs(window, CurvePlotForm) and open_dialogs(window, FigureEditDialog)
    window.dataset_list.preview_requested.emit(c)

    def visible_windows():
        QApplication.processEvents()
        return [w for w in window.mdi_area.subWindowList() if w.isVisible()]

    window.dataset_list.delete_many_requested.emit([b, c])          # 两个都被批次引用：整次拒绝
    assert list(session.datasets) == [a, b, c] and messages[-1][0] == 'error'
    opened = visible_windows()
    window.result_tree.delete_batches_requested.emit([b1, 99])      # 混进不存在的批次：先查再关窗，正常批次的窗口不动
    assert list(session.batches) == [b1, b2] and visible_windows() == opened and messages[-1][0] == 'error'
    for dialog in open_dialogs(window, ErrorDialog):
        dialog.close()

    window.result_tree.delete_batches_requested.emit([b1, b2])
    QApplication.processEvents()
    assert session.batches == {} and [w for w in window.mdi_area.subWindowList() if w.isVisible()] == []
    assert open_dialogs(window, CurvePlotForm) == [] and open_dialogs(window, FigureEditDialog) == []
    assert messages[-1] == ('success', ui_count('status.batches_deleted', 2))

    window.dataset_list.delete_many_requested.emit([b, c])
    assert list(session.datasets) == [a] and previews[-1][1] is None
    assert messages[-1] == ('success', ui_count('status.datasets_deleted', 2))


@pytest.mark.filterwarnings("ignore:More than 20 figures:RuntimeWarning")    # 故意画超过上限的张数
def test_catalog_window_actions_keep_the_limit(workbench, tmp_path, monkeypatch):
    """
    目录整批打开、隐藏、关闭窗口：超过同时可见的上限时只开目录顺序的前若干张，状态栏说明开了几张、共选几张；
    做完激活第一张；每次整批动作目录的窗口状态只刷新一次。
    """
    session, window = workbench
    messages = []
    show_message = window.status_strip.show_message
    monkeypatch.setattr(window.status_strip, 'show_message',
                        lambda text, level='info', details='': (messages.append((level, text)),
                                                                show_message(text, level, details)))
    refreshes = []
    set_window_states = window.result_tree.set_window_states
    monkeypatch.setattr(window.result_tree, 'set_window_states',
                        lambda *args: (refreshes.append(1), set_window_states(*args)))
    t = np.arange(4.0)
    total = WINDOW_LIMIT + 2
    samples = {f"S{i}": np.column_stack([t, (i + 1) * t, np.cos(t + i)]).tolist() for i in range(total)}
    session.load(str(write_samples_file(tmp_path / "many.csv", ["t(s)", "V(V)", "I(A)"], samples)), 4)
    batch_id = session.plot(CurveRequest(dataset_id=1, by='sample'))
    targets = [(batch_id, key) for key in session.batches[batch_id].figures]

    def visible():
        QApplication.processEvents()
        return [w.windowTitle() for w in window.mdi_area.subWindowList() if w.isVisible()]

    def title(key):
        return f"[{ui_text('figure.batch_tag', id=batch_id)}] S{key}"

    steps = [
        (window.result_tree.open_many_requested, targets, WINDOW_LIMIT),
        (window.result_tree.hide_many_requested, targets[:5], WINDOW_LIMIT - 5),
        (window.result_tree.close_many_requested, targets, 0),
    ]
    for signal, keys, shown in steps:
        refreshes.clear()
        signal.emit(keys)
        assert len(visible()) == shown and len(refreshes) == 1, signal
        if signal is window.result_tree.open_many_requested:
            assert set(visible()) == {title(key) for _, key in targets[:WINDOW_LIMIT]}
            assert window.mdi_area.currentSubWindow().windowTitle() == title(targets[0][1])
            assert messages[-1] == ('info', ui_text('status.windows_limited', shown=WINDOW_LIMIT,
                                                    total=total))


def test_reorder_dialog_derives_dataset(workbench, tmp_path, monkeypatch):
    """重排对话框：接线层给它自然顺序、绑定父数据集的编组函数和数值预览；提交失败时报错、窗口和 Session 不动，
    成功后登记派生数据集和分组、关掉窗口、新数据集成为当前。"""
    session, window = workbench
    monkeypatch.setattr(i18n, '_language', 'en')
    given = {}
    for method in ('set_natural_order', 'set_group_planner', 'set_preview_source'):
        original = getattr(ReorderDialog, method)
        monkeypatch.setattr(ReorderDialog, method,
                            lambda self, *args, _name=method, _original=original: (given.__setitem__(_name, args),
                                                                                   _original(self, *args)))
    t = np.arange(6.0)
    rows = {name: np.column_stack([t, (i + 1) * t]).tolist() for i, name in enumerate(['S10', 'S2', 'S1'])}
    window.open_data_requested.emit(str(write_samples_file(tmp_path / 'a.csv', ['t(s)', 'V(V)'], rows)), 3)
    shown = []
    monkeypatch.setattr(window.status_strip, 'show_message', lambda text, level='info', details='': shown.append(text))

    window.dataset_list.reorder_requested.emit(1)
    [dialog] = open_dialogs(window, ReorderDialog)
    assert given['set_natural_order'] == ([2, 1, 0],)                       # S1、S2、S10
    planner = given['set_group_planner'][0]
    plan = planner([2, 1, 0], groups=2)
    assert plan == {'1st': {'num': [2, 1], 'linestyle': 'solid'}, '2nd': {'num': [0], 'linestyle': 'dash'}}
    columns, row_count, read = given['set_preview_source']
    assert columns == preview_column_items(session.entry(1).dataset) and row_count == 6
    assert read(5, 2, 1) == 15.0                                            # S1（样品 2）的 V 列：3 × 5

    errors_before = len(open_dialogs(window, ErrorDialog))
    dialog.submit_requested.emit(1, [2, 0], {'A': {'num': [1]}})            # 样品 1 不在这次重排里
    errors = open_dialogs(window, ErrorDialog)
    assert len(errors) == errors_before + 1
    assert error_text(errors[-1]).startswith(ui_text('error.reorder_failed', error=''))
    assert "Group 'A' contains samples [1] outside the reorder selection." in error_text(errors[-1])
    assert list(session.datasets) == [1] and open_dialogs(window, ReorderDialog) == [dialog]   # 草稿留着改

    dialog.submit_requested.emit(1, [2, 1, 0], plan)
    assert list(session.datasets) == [1, 2]
    derived = session.entry(2)
    assert derived.name == 'a.csv (reordered)'
    assert derived.source == DerivedSource(parent_id=1, description='Reordered')
    assert [sample['name'] for sample in sample_items(derived.dataset)] == ['S1', 'S2', 'S10']
    assert list(derived.schemes) == ['Grouping scheme 1']                               # 方案名跟界面语言
    assert derived.schemes['Grouping scheme 1'].to_config() == {'1st': {'num': [0, 1], 'linestyle': 'solid'},
                                                                '2nd': {'num': [2], 'linestyle': 'dash'}}
    assert open_dialogs(window, ReorderDialog) == []
    assert window.dataset_list.current_id() == 2
    assert shown[-1] == ui_text('status.reordered', name=derived.name)

    # 使用不同于键名排序的组序，验证两个窗口提交后仍按预览行序登记。
    unsorted = {'2nd': {'num': [0]}, '10th': {'num': [1]}, '1st': {'num': [2]}}
    window.dataset_list.reorder_requested.emit(1)
    [reorder] = open_dialogs(window, ReorderDialog)
    reorder.submit_requested.emit(1, [0, 1, 2], unsorted)
    scheme = session.add_scheme(1, scheme_name=lambda n: f'Grouping scheme {n}')
    window.group_list.new_group_in_scheme_requested.emit(1, scheme)
    the_workbench(window).save_scheme_requested.emit(1, scheme, unsorted)
    assert session.entry(max(session.datasets)).schemes[scheme].names == ['2nd', '10th', '1st']    # 重排窗口
    assert session.entry(1).schemes[scheme].names == ['2nd', '10th', '1st']                       # 编组工作台

    # 父数据集改名时更新打开窗口的来源名称，删除时关闭这些窗口。
    window.dataset_list.reorder_requested.emit(1)
    window.dataset_list.reorder_requested.emit(1)
    window.group_list.new_group_in_scheme_requested.emit(1, scheme)
    dialogs = open_dialogs(window, ReorderDialog)          # GroupWorkbenchDialog 是 ReorderDialog 的子类，也在里面
    assert len(dialogs) == 3
    session.rename_dataset(1, '改名.csv')
    for dialog in dialogs:
        assert any('改名.csv' in label.toolTip() for label in dialog.findChildren(ElidedLabel)), dialog
    session.delete_dataset(1)
    assert open_dialogs(window, ReorderDialog) == []


def test_compute_dialog_checks_previews_and_creates(workbench, tmp_path, monkeypatch):
    """计算窗口：接线层给它来源、计算清单和可选通道；公式即时检查、预览、创建都按同一份表单值走 Session。
    预览或创建失败时报错，窗口、草稿和 Session 不动；创建成功后登记子数据集（名字和说明跟界面语言），关掉窗口、
    子数据集成为当前；父数据集改名时窗口跟着换来源名（草稿不动），删掉时关掉开着的计算窗口。"""
    session, window = workbench
    monkeypatch.setattr(i18n, '_language', 'en')
    given: dict[str, list] = {}
    for method in ('set_source', 'set_operations', 'set_formula_check', 'set_formula_rows_check', 'set_preview'):
        original = getattr(ComputeDialog, method)
        monkeypatch.setattr(ComputeDialog, method,
                            lambda self, *args, _name=method, _original=original, **kwargs: (
                                given.setdefault(_name, []).append((args, kwargs)), _original(self, *args, **kwargs)))
    window.open_data_requested.emit(data_file(tmp_path, 'a.csv'), 4)
    shown = []
    monkeypatch.setattr(window.status_strip, 'show_message', lambda text, level='info', details='': shown.append(text))
    catalog = window.dataset_list
    dataset = session.entry(1).dataset

    # 目录右键（整个数据集）和样品选区两种入口：来源和可选通道按范围给
    catalog.compute_requested.emit(1)
    catalog.samples_compute_requested.emit(1, [2, 0])
    whole, picked = given['set_source']
    assert whole == (({'id': 1, 'name': 'a.csv'}, sample_items(dataset), compute_channel_items(dataset, None)),
                     {'selected_samples': None})
    assert picked[1] == {'selected_samples': [2, 0]}
    assert given['set_operations'][0] == ((compute_operation_items(),), {})
    first, second = open_dialogs(window, ComputeDialog)
    second.reject()
    dialog = first

    # 即时检查：回填原文和检查结果
    dialog.formula_check_requested.emit(1, [2, 0], 'c1 ^ 2')
    assert given['set_formula_check'][-1][0] == ('c1 ^ 2', formula_check_values(dataset, [2, 0], 'c1 ^ 2'))
    dialog.formula_check_requested.emit(1, None, 'c1 - s0.c1')          # 这个窗口只能算单个样品
    assert given['set_formula_check'][-1][0][1]['diagnostic']['key'] == 'error.formula.scope_sample'
    rows: FormulaRows = [('base', 'first(c1)'), ('d', 'c1 - base')]
    outputs = ['d', 'base']
    dialog.formula_rows_check_requested.emit(1, [2, 0], rows, outputs)
    assert given['set_formula_rows_check'][-1][0] == (rows, outputs,
                                                      formula_rows_check_values(dataset, [2, 0], rows, outputs))

    # 预览：成功时回填同一份表单值和预览表格；失败时报错、Session 不动
    values: ComputeFormValues = {'dataset': 1, 'samples': None, 'step': {'kind': 'formula', 'text': '1 / c0'},
                                 'title': None}
    dialog.preview_requested.emit(values)
    expected = compute_preview_values(session.preview_compute(compute_request(values)))
    assert given['set_preview'][-1][0] == (values, expected)
    errors_before = len(open_dialogs(window, ErrorDialog))
    dialog.preview_requested.emit({**values, 'step': {'kind': 'formula', 'text': 'c9'}})
    errors = open_dialogs(window, ErrorDialog)
    assert len(errors) == errors_before + 1
    assert error_text(errors[-1]).startswith(ui_text('error.compute_preview_failed', error=''))
    assert len(given['set_preview']) == 1 and list(session.datasets) == [1]

    # 创建：失败时窗口和 Session 不动；成功时登记、关窗、成为当前
    dialog.create_requested.emit({**values, 'step': {'kind': 'operation', 'name': 'derivative', 'channels': [1],
                                                      'x': None, 'params': {}}})                    # 求导缺 x
    assert error_text(open_dialogs(window, ErrorDialog)[-1]).startswith(ui_text('error.compute_failed', error=''))
    assert list(session.datasets) == [1] and open_dialogs(window, ComputeDialog) == [dialog]
    multiline: ComputeFormValues = {**values, 'step': {'kind': 'formula', 'text': '(1 /\n\t c0)\n'}}
    dialog.create_requested.emit(multiline)        # 名字和来源说明是单行：公式里的换行、连续空白折成一个空格
    child = session.entry(2)
    assert (child.name, child.source) == (
        'a.csv (Formula: (1 / c0))',
        DerivedSource(parent_id=1, description='Formula: (1 / c0)',
                      compute=replace(compute_request(multiline), scope='sample')))
    assert open_dialogs(window, ComputeDialog) == [] and window.dataset_list.current_id() == 2
    assert shown[-1] == ui_text('status.computed', name=child.name)
    normalize = {**values, 'step': {'kind': 'operation', 'name': 'normalize', 'channels': [1, 2], 'x': None,
                                    'params': {'method': 'max'}}}
    catalog.compute_requested.emit(1)
    open_dialogs(window, ComputeDialog)[-1].create_requested.emit(normalize)
    assert session.entry(3).name == f"{ui_text('compute.op_normalize')} · c1, c2 (a.csv)"   # 计算和通道在前，父数据集在后
    catalog.compute_requested.emit(1)                   # 分行公式：名字和说明只列输出的变量，不放整段
    open_dialogs(window, ComputeDialog)[-1].create_requested.emit(
        {**values, 'step': {'kind': 'formula_rows', 'rows': rows, 'outputs': outputs, 'each': None}})
    assert session.entry(4).name == 'a.csv (Formula: d, base)'

    # 父数据集改名时换来源名、草稿不动；删掉时开着的计算窗口关掉
    catalog.compute_requested.emit(1)
    catalog.compute_requested.emit(2)
    renamed = next(d for d in open_dialogs(window, ComputeDialog) if d._dataset_id == 1)
    session.rename_dataset(1, '改名.csv')
    assert any('改名.csv' in label.toolTip() for label in renamed.findChildren(ElidedLabel))
    assert renamed in open_dialogs(window, ComputeDialog)                               # 同一个窗口，没有重建
    session.delete_dataset(1)
    assert [given_dialog._dataset_id for given_dialog in open_dialogs(window, ComputeDialog)] == [2]



def test_combine_dialogs_show_formula_and_convert_to_steps(workbench, tmp_path, monkeypatch):
    """「分组计算」「样品间计算」两个菜单入口随当前数据集启停。窗口随草稿显示实际要算的公式，不能算时就地说明、不弹窗；
    试算标出没编组的样品，创建后登记子数据集并关窗。「转成步骤」在本窗口切到公式页，算出的结果相同，只算编了组的样品；
    别的窗口才支持的写法就地说明。X 概况打开窗口就有，跟着范围和核对开关更新；范围和核对跟着草稿一起算。
    组成员变了，开着的窗口换上新成员、要重新试算，已选的通道和方法留着；只改样式时草稿和试算不动。"""
    session, window = workbench
    monkeypatch.setattr(i18n, '_language', 'en')
    actions = [window._actions[name] for name in ('compute_among', 'compute_group')]
    assert not any(action.isEnabled() for action in actions)
    window.combine_requested.emit('group')                      # 没有数据集：不打开
    assert open_dialogs(window, CombineDialog) == []
    t = np.arange(6.)
    samples = {f'S{i}': np.column_stack([t + 10 * (i == 3), (i + 1) * t, t]).tolist() for i in range(5)}
    # 通道 1 的最大值是 5、10…25；样品 3 的 X 整体晚 10
    path = write_samples_file(tmp_path / 'a.csv', ['t(s)', 'V(V)', 'I(A)'], samples)
    window.open_data_requested.emit(str(path), 4)
    config = {'A': {'num': [1, 0]}, 'B': {'num': [2, 3]}}       # 样品 4 没编组
    session.add_scheme(1, config=config, scheme_name=lambda n: 'P')
    assert all(action.isEnabled() for action in actions)

    overviews: list = []
    set_overview = CombineDialog.set_x_overview
    monkeypatch.setattr(CombineDialog, 'set_x_overview', lambda self, values, overview: (
        overviews.append((values, overview)), set_overview(self, values, overview)))
    actions[1].trigger()
    [group] = open_dialogs(window, CombineDialog)
    values, overview = overviews[-1]                            # 还没选通道就能看；不核对 X 时只看行数
    assert overview == x_overview_values(session, values) and values['group_scheme'] == 'P'
    assert [(s['group'], s['id'], s['group_matches']) for s in overview['samples']] == [
        ('A', 1, True), ('A', 0, True), ('B', 2, True), ('B', 3, True)]
    group._range.check.setChecked(True)
    assert overviews[-1][1]['samples'][3]['group_difference'] == 10 and not overviews[-1][1]['group_matches']
    group._channels.set_selected([1])
    group._within.method.set_value('pair')                      # 曲线相减：X 差 10，核对时不能算
    assert group._steps is None and tr('formula.owner_sample', sample=3) in group._expression.toPlainText()
    group._range.tolerance.set_number(10)
    assert group._steps is not None
    group._range.kind.set_value('x')                            # 限定 X ≤ 5：样品 3 没有数据
    group._range._bounds['x'].stop.set_number(5)
    assert overviews[-1][1]['samples'][3]['rows'] == 0 and group._steps is None
    assert ui_text('error.session.range_empty', samples='3') in group._expression.toPlainText()
    group._range.kind.set_value('index')                        # 只用前 4 行：最大值是 3、6、9、12
    group._range._bounds['index'].stop.set_number(3)
    group._value.set_value('max')
                                                                # 组内第 1 个减第 0 个：3 - 6，12 - 9
    group._between_enabled.setChecked(True)
    group._between.method.set_value('summary')
    group._between.stats.set_selected(['min', 'max'])
    assert group._steps is not None and group._steps[1] == ['between_min', 'between_max']
    assert 'g.s1.value - g.s0.value' in group._expression.toPlainText()
    group._preview_button.click()
    assert group._omitted.toolTip().startswith('4 ·')

    group._create_button.click()
    assert session.entry(2).name.startswith(ui_text('compute.source_grouped'))
    window.dataset_list.set_current(1)
    actions[1].trigger()
    [group] = open_dialogs(window, CombineDialog)
    group._channels.set_selected([1])
    group._value.set_value('max')
    group._range.kind.set_value('index')
    group._range._bounds['index'].stop.set_number(3)
    group._within.method.set_value('pair')
    group._between_enabled.setChecked(True)
    group._between.method.set_value('summary')
    group._between.stats.set_selected(['min', 'max'])
    group._steps_button.click()
    assert group._mode.currentIndex() == 1 and group._check is not None and group._check['ok']
    group._preview_button.click()
    group._create_button.click()
    assert open_dialogs(window, CombineDialog) == open_dialogs(window, ErrorDialog) == []
    assert list(session.datasets) == [1, 2, 3]
    for dataset_id in (2, 3):
        assert session.entry(dataset_id).dataset.data.tolist() == [[-3., 3.]], dataset_id
    source = session.entry(3).source
    assert isinstance(source, DerivedSource) and source.compute is not None and source.compute.scope == 'group'

    # 样品间：每个样品减参考样品，结果留在各样品里，分组方案也带上；通道同时是 X 时就地说明
    window.dataset_list.set_current(1)
    actions[0].trigger()
    [among] = open_dialogs(window, CombineDialog)
    given = []
    with monkeypatch.context() as patch:
        patch.setattr(among, 'set_channels', given.append)              # 样品范围变了：回填这些样品共有的通道
        among.scope_changed.emit(1, [2, 0])
        among.scope_changed.emit(1, [])
    assert given == [compute_channel_items(session.entry(1).dataset, [2, 0]), []]
    monkeypatch.setattr(i18n, '_language', 'en')
    among._channels.set_selected([1])
    among._among.method.set_value('reference')
    among._among.members['reference'].set_value(2)
    among._x.set_value(1)
    assert among._steps is None and tr('combine.x_in_channels', channel=1) in among._expression.toPlainText()
    among._x.set_value(0)
    among._preview_button.click()
    among._create_button.click()
    child = session.entry(4)
    assert child.dataset.num_samples == 5 and list(child.schemes) == ['P']
    assert child.dataset.data[5, child.dataset.column_positions[(4, 3)]] == 25. - 15.
    assert open_dialogs(window, ErrorDialog) == []

    # 方案变化：只改样式时草稿不动；成员变了就换上新成员
    window.dataset_list.set_current(1)
    actions[1].trigger()
    actions[1].trigger()
    group, formula = open_dialogs(window, CombineDialog)
    formula._mode.setCurrentIndex(1)
    group._channels.set_selected([1])
    group._value.set_value('mean')
    group._preview_button.click()
    formula.set_formula_rows([('d', 'max(g.s1.c1)', 'group')])
    assert formula._check is not None and formula._check['ok']
    formula.set_formula_rows([('d', 'max(s0.c1)')])             # 分组窗口不能直接写样品号
    assert formula._check is not None and formula._check['diagnostic'] is not None
    assert formula._check['diagnostic']['key'] == 'error.formula.scope_group'
    formula.set_formula_rows([('d', 'max(g.s1.c1)', 'group')])
    styled = {name: {**options, 'color': 'red'} for name, options in config.items()}
    session.replace_groups(1, styled, base=session.entry(1).schemes['P'].to_config(), scheme='P')
    assert group._channels.selected() == {1} and group._create_button.isEnabled()
    short = {'A': {'num': [1]}}
    session.replace_groups(1, short, base=session.entry(1).schemes['P'].to_config(), scheme='P')
    assert [item['num'] for item in group._schemes['P']] == [[1]] and not group._create_button.isEnabled()
    assert group._channels.selected() == {1} and group._value.currentData() == 'mean'
    assert formula._check is not None and formula._check['diagnostic'] is not None
    assert formula._check['diagnostic']['key'] == 'formula.path_member'
    session.delete_dataset(1)
    assert open_dialogs(window, CombineDialog) == []


def test_advanced_formula_mixes_every_scope(workbench, tmp_path):
    """「高级公式」入口随当前数据集启停，没有分组方案也能算；未选方案时次序函数按样品排序，不受已有方案覆盖范围的影响。
    选了方案后样品号、组内次序和三种层混着用，创建后登记子数据集；方案变了要重新检查，样品范围变了就换通道。"""
    session, window = workbench
    action = window._actions['compute_advanced']
    action.trigger()
    assert not action.isEnabled() and open_dialogs(window, CombineDialog) == []
    t = np.arange(6.)
    samples = {f'S{i}': np.column_stack([t, (i + 1) * t]).tolist() for i in range(4)}       # 最大值 5、10、15、20
    window.open_data_requested.emit(str(write_samples_file(tmp_path / 'a.csv', ['t(s)', 'V(V)'], samples)), 3)
    assert action.isEnabled()

    def opened() -> CombineDialog:
        window.dataset_list.set_current(1)
        action.trigger()
        [dialog] = open_dialogs(window, CombineDialog)
        return dialog

    def results(dataset_id: int, channel: int) -> list[float]:
        data = session.entry(dataset_id).dataset
        return [data.data[0, data.column_positions[s, channel]] for s in range(4)]
    dialog = opened()                                           # 没有方案：样品号和「全部」照样能用
    dialog.set_formula_rows([('p', 'max(c1) - max(s0.c1)', 'sample'), ('m', 'max(p)', 'all')], outputs=['m'])
    assert dialog._check is not None and dialog._check['ok']
    dialog._preview_button.click()
    dialog._create_button.click()
    assert session.entry(2).dataset.data.tolist() == [[15]]     # 「全部」的结果只有一个数

    session.add_scheme(1, config={'A': {'num': [2, 0]}, 'B': {'num': [1]}}, scheme_name=lambda n: 'P')     # 样品 3 没编组
    dialog = opened()
    assert dialog._scheme.currentData() is None
    dialog.set_formula_rows([('p', 'max(c1)'), ('d', 'p - previous(p)')], outputs=['d'])
    assert dialog._check is not None and dialog._check['ok']
    dialog._preview_button.click()
    dialog._create_button.click()
    np.testing.assert_array_equal(results(3, 2), [np.nan, 5, 5, 5])

    dialog = opened()
    rows: FormulaRows = [('p', 'max(c1) - max(s1.c1)', 'sample'), ('d', 'g.s0.p - g0.s1.p', 'group'), ('top', 'max(d)', 'all')]
    dialog.set_formula_rows(rows, outputs=['top'])
    assert dialog._check is not None and not dialog._check['ok']            # 用到组，还没选方案
    dialog._scheme.set_value('P')
    assert dialog._check is not None and dialog._check['ok']
    dialog._preview_button.click()
    assert dialog._create_button.isEnabled()
    short = {'A': {'num': [2]}, 'B': {'num': [1]}}
    session.replace_groups(1, short, base=session.entry(1).schemes['P'].to_config(), scheme='P')
    assert not dialog._create_button.isEnabled() and not dialog._check['ok']
    dialog.set_formula_rows([rows[0], ('d', 'g.s0.p', 'group'), rows[2]], outputs=['top'])
    dialog._formula_samples.set_selected([1, 2])
    dialog._preview_button.click()
    dialog._create_button.click()
    source = session.entry(4).source
    assert isinstance(source, DerivedSource) and source.compute is not None and source.compute.scope is None
    assert session.entry(4).dataset.data.tolist() == [[5]]
    dialog = opened()
    session.delete_dataset(1)
    assert open_dialogs(window, CombineDialog) == open_dialogs(window, ErrorDialog) == []


def onset_file(tmp_path, name):
    """三个样品，0～2 s、401 行：通道 1 在 0.6 s 起阶跃，通道 2 是它的两倍，带固定种子的噪声。"""
    t = np.linspace(0, 2, 401)
    rng = np.random.default_rng(0)
    samples = {}
    for i in range(3):
        y = (t >= 0.6) + 0.02 * rng.standard_normal(t.size)
        samples[f"S{i}"] = np.column_stack([t, y, 2 * y]).tolist()
    return str(write_samples_file(tmp_path / name, ["t(s)", "V(V)", "W(V)"], samples))


def test_onset_dialog_diagnoses_previews_and_creates(workbench, tmp_path, monkeypatch):
    """起始点专页：「分析」菜单的入口随当前数据集启停，按当前数据集、全部样品打开；页内改范围时回填共同通道。
    单条诊断走 Session 的 preview_onset，成功回填同一份表单值和诊断数据，写错的参数就地回填报错（不弹窗、不动 Session）；
    批量预览和创建沿用计算窗口的链路；父数据集改名时换来源名，删掉时关窗。"""
    session, window = workbench
    given: dict[str, list] = {}
    for method in ('set_source', 'set_channels', 'set_diagnosis', 'set_diagnosis_error', 'set_preview'):
        original = getattr(OnsetDialog, method)
        monkeypatch.setattr(OnsetDialog, method,
                            lambda self, *args, _name=method, _original=original, **kwargs: (
                                given.setdefault(_name, []).append((args, kwargs)), _original(self, *args, **kwargs)))
    assert not window._actions['onset'].isEnabled()
    window.onset_requested.emit()                                       # 没有数据集：不打开
    assert open_dialogs(window, OnsetDialog) == []

    window.open_data_requested.emit(onset_file(tmp_path, 'a.csv'), 4)
    dataset = session.entry(1).dataset
    assert window._actions['onset'].isEnabled()
    window._actions['onset'].trigger()
    (dialog,) = open_dialogs(window, OnsetDialog)
    assert given['set_source'][-1] == (({'id': 1, 'name': 'a.csv'}, sample_items(dataset),
                                        compute_channel_items(dataset, None)), {'selected_samples': None})
    dialog.scope_changed.emit(1, [2, 0])
    assert given['set_channels'][-1] == ((compute_channel_items(dataset, [2, 0]),), {})

    # 单条诊断：成功回填诊断数据；写错的参数就地报错，对应到字段
    params = {'algorithm': 'threshold', 'direction': 'both', 'feature': 'energy', 'baseline': None, 'smooth': None,
              'h': None, 'hold': None}
    single: ComputeFormValues = {'dataset': 1, 'samples': [2], 'title': None,
                                 'step': {'kind': 'operation', 'name': 'onset', 'channels': [1], 'x': 0,
                                          'params': params}}
    dialog.diagnosis_requested.emit(single)
    expected = onset_diagnosis_values(session.preview_onset(compute_request(single)), 'energy')
    assert given['set_diagnosis'][-1] == ((single, expected), {})
    assert expected['feature_kind'] == 'energy'
    errors_before = len(open_dialogs(window, ErrorDialog))
    wrong: ComputeFormValues = {**single, 'step': {**single['step'], 'params': {**params, 'smooth': -1.0}}}  # type: ignore[typeddict-item]
    dialog.diagnosis_requested.emit(wrong)
    (args, _), = given['set_diagnosis_error']
    assert args[0] == wrong and (args[1]['key'], args[1]['field']) == ('compute.onset_length', 'smooth')
    assert len(open_dialogs(window, ErrorDialog)) == errors_before and list(session.datasets) == [1]
    dialog.diagnosis_requested.emit({**single, 'samples': [0, 2]})      # 不是一条曲线：桌面的报错，没有字段
    assert given['set_diagnosis_error'][-1][0][1]['key'] == 'error.session.onset_single'
    assert given['set_diagnosis_error'][-1][0][1]['field'] is None

    # 批量预览、创建：同计算窗口
    batch: ComputeFormValues = {**single, 'samples': None, 'step': {**single['step'], 'channels': [1, 2]}}  # type: ignore[typeddict-item]
    dialog.preview_requested.emit(batch)
    assert given['set_preview'][-1][0] == (batch, compute_preview_values(session.preview_compute(compute_request(batch))))
    dialog.create_requested.emit(batch)
    child = session.entry(2)
    assert child.name == ui_text('compute.dataset_name_operation', operation=ui_text('compute.op_onset'),
                                 channels=ui_text('provenance.separator').join(['c1', 'c2']), name='a.csv')
    assert open_dialogs(window, OnsetDialog) == [] and window.dataset_list.current_id() == 2

    # 父数据集改名换来源名，删掉时关窗
    click_dataset(window, 1)
    window._actions['onset'].trigger()
    (dialog,) = open_dialogs(window, OnsetDialog)
    session.rename_dataset(1, '改名.csv')
    assert any('改名.csv' in label.toolTip() for label in dialog.findChildren(ElidedLabel))
    assert open_dialogs(window, OnsetDialog) == [dialog]
    session.delete_dataset(1)
    assert open_dialogs(window, OnsetDialog) == []

def test_analysis_menu_and_shortcuts_open_compute_for_current_dataset(workbench, tmp_path):
    """「分析」菜单和快捷栏：四个动作随当前数据集启停；按当前数据集、全部样品打开计算窗口，
    菜单两项切到对应页签，「归一化…」「平滑…」在内置计算页预选对应算子；打开窗口不登记子数据集。"""
    session, window = workbench
    actions = ('compute_data', 'compute_formula', 'compute_normalize', 'compute_smooth')
    for name in actions:
        assert not window._actions[name].isEnabled(), name
    window.compute_requested.emit('operation')                  # 没有数据集：不打开
    window.compute_operation_requested.emit('smooth')
    assert open_dialogs(window, ComputeDialog) == []

    window.open_data_requested.emit(data_file(tmp_path, 'a.csv'), 4)
    window.open_data_requested.emit(data_file(tmp_path, 'b.csv'), 4)
    assert window.dataset_list.current_id() == 2
    for name in actions:
        assert window._actions[name].isEnabled(), name
    cases = [   # (动作, 页签, 预选算子；None 为不查)
        ('compute_data', 0, None),
        ('compute_formula', 1, None),
        ('compute_normalize', 0, 'normalize'),
        ('compute_smooth', 0, 'smooth'),
    ]
    for name, tab, operation in cases:
        window._actions[name].trigger()
        dialog = open_dialogs(window, ComputeDialog)[-1]
        assert (dialog._dataset_id, dialog._samples, dialog._mode.currentIndex()) == (2, None, tab), name
        if operation is not None:
            assert dialog._operation.currentData() == operation, name
        dialog.reject()
    assert list(session.datasets) == [1, 2]

    window.compute_operation_requested.emit('no_such')              # 没登记的算子：照常打开，不预选
    assert open_dialogs(window, ComputeDialog)[-1]._mode.currentIndex() == 0
    session.delete_datasets([1, 2])
    for name in actions:
        assert not window._actions[name].isEnabled(), name


def test_collect_wizard_imports_collected_file(workbench, tmp_path, monkeypatch):
    """收集向导：配置 JSON 由接线层读写并回填；收集失败时报错、向导留着；成功后写出产物（不收进上次的产物）、
    导入成新数据集并设为当前，关掉向导。"""
    session, window = workbench
    shown = []
    monkeypatch.setattr(window.status_strip, 'show_message', lambda text, level='info', details='': shown.append(text))
    folder = tmp_path / 'raw'
    folder.mkdir()
    (folder / 'b.csv').write_text('header\n1,10\n2,20\n', encoding='utf-8')
    (folder / 'a.csv').write_text('header\n3,30\n4,40\n', encoding='utf-8')
    output = folder / 'data_Set.csv'
    output.write_text('stale,product\n', encoding='utf-8')                  # 上次的产物，不能被收进去
    values = {'folder': str(folder), 'file_type': '*.csv', 'skip_lines': 1,
              'channels': [('电压 (V)', 2), ('时间 (s)', 1)], 'output': str(output)}

    window.collect_requested.emit()
    [wizard] = open_dialogs(window, CollectWizard)
    config_path = tmp_path / 'collect.json'
    wizard.save_config_requested.emit(str(config_path), values)
    assert CollectConfig.load(config_path) == CollectConfig('*.csv', [('电压 (V)', 2), ('时间 (s)', 1)], 1)
    wizard.set_config_values('*.txt', 0, [])
    wizard.load_config_requested.emit(str(config_path))
    filled = wizard.values()
    assert (filled['file_type'], filled['skip_lines'], filled['channels']) == ('*.csv', 1, values['channels'])
    assert shown == [ui_text('status.collect_config_saved', path=str(config_path)),
                     ui_text('status.collect_config_loaded', path=str(config_path))]

    malformed = tmp_path / 'malformed.json'           # 类型不对的配置：报「读取配置失败」，不落到异常钩子
    malformed.write_text('{"file_type": 123, "skip_lines": "two", "columns": [{"name": 99, "col": "1"}]}', encoding='utf-8')
    failures = [('error.collect_config_failed', lambda: wizard.load_config_requested.emit(str(tmp_path / 'none.json'))),
                ('error.collect_config_failed', lambda: wizard.load_config_requested.emit(str(malformed))),
                ('error.collect_failed', lambda: wizard.submit_requested.emit({**values, 'folder': str(tmp_path / 'none')})),
                ('error.collect_failed', lambda: wizard.submit_requested.emit({**values, 'file_type': '*.txt'}))]
    for message_key, act in failures:
        errors_before = len(open_dialogs(window, ErrorDialog))
        act()
        errors = open_dialogs(window, ErrorDialog)
        assert len(errors) == errors_before + 1, message_key
        assert error_text(errors[-1]).startswith(ui_text(message_key, error='')), message_key
        assert session.datasets == {} and open_dialogs(window, CollectWizard) == [wizard], message_key

    wizard.submit_requested.emit(values)
    [dataset_id] = session.datasets
    dataset = session.entry(dataset_id).dataset
    assert dataset.names == ['a.csv', 'a.csv', 'b.csv', 'b.csv'] and dataset.units == ['电压 (V)', '时间 (s)'] * 2
    np.testing.assert_array_equal(dataset.data, [[30, 3, 10, 1], [40, 4, 20, 2]])
    assert session.entry(dataset_id).source.columns_per_sample == 3
    assert open_dialogs(window, CollectWizard) == []
    assert window.dataset_list.current_id() == dataset_id
    assert shown[-1] == ui_text('status.collected', name='data_Set.csv')


# ──────────────────────────────────────────────
# 批次和单图编辑窗口的接线回归
# ──────────────────────────────────────────────
def figure_canvases(window):
    """MDI 区里各图窗画布上的图（按子窗口顺序）。"""
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    return [canvas.figure for sub in window.mdi_area.subWindowList() for canvas in sub.findChildren(FigureCanvasQTAgg)]


def test_window_menu_locates_edit_sections(workbench, tmp_path, monkeypatch):
    """
    图窗右键的「定位编辑」：接线按图种给可直达的大类（曲线图、柱状图各一套，Plotly「全部页」先选页，不给）；
    选一项打开或提起这张图的单图编辑窗口并切到那一类，同一张图只开一个窗口。网页视图换成替身。
    """
    from PySide6.QtWidgets import QWidget

    from plotlib_gui.figure_windows import FigureWindows
    from plotlib_gui.panels.figure_edit import FigureEditDialog
    from plotlib_gui.panels.figure_window import FigureWindow
    from plotlib_gui.requests import BarRequest

    monkeypatch.setattr(FigureWindows, '_web_view', lambda self, opened, title, figure, initial_page=None: QWidget())
    session, window = workbench
    session.load(data_file(tmp_path, 'a.csv'), columns_per_sample=4)
    curves = session.plot(CurveRequest(dataset_id=1, by='sample'))
    bars = session.plot(BarRequest(dataset_id=1, reduce='mean'))
    pages = session.plot(CurveRequest(dataset_id=1, by='sample', backend='plotly'))
    [bar_key] = session.batches[bars].figures
    window.result_tree.open_many_requested.emit([(curves, 0), (bars, bar_key), (pages, None)])
    QApplication.processEvents()

    def figure_window(batch_id) -> FigureWindow:
        tag = f"[{ui_text('figure.batch_tag', id=batch_id)}] "
        return next(w for w in window.mdi_area.subWindowList()
                    if isinstance(w, FigureWindow) and w.windowTitle().startswith(tag))

    assert [figure_window(b)._edit_sections for b in (curves, bars, pages)] == [
        ('page', 'axes', 'appearance', 'members', 'curves'), ('page', 'axes', 'appearance', 'bars'), ()]

    curve_window = figure_window(curves)
    for section, tab in (('curves', 2), ('axes', 0), ('members', 1)):
        curve_window.edit_section_requested.emit(curve_window._window_id, section)
        [dialog] = open_dialogs(window, FigureEditDialog)
        assert dialog._tabs.currentIndex() == tab, section


def test_figure_editor_applies_and_refreshes_window(workbench, tmp_path, monkeypatch):
    """
    结果目录或图窗右键的「编辑单图」打开单图编辑窗口，同一张图只开一个。应用成功后 Session 改好、图窗原位换成新图、
    编辑窗口按新版本回填；修改不合法时交给编辑窗口定位（保留草稿），不弹错误框，什么都不变；撤销回到上一步。
    """
    from plotlib_gui.panels.figure_edit import FigureEditDialog

    session, window = workbench
    session.load(data_file(tmp_path, 'a.csv'), columns_per_sample=4)
    batch_id = session.plot(CurveRequest(dataset_id=1, by='sample'))
    window.result_tree.open_requested.emit(batch_id, 1)
    window.result_tree.edit_figure_requested.emit(batch_id, 1)
    [dialog] = open_dialogs(window, FigureEditDialog)
    [sub] = window.mdi_area.subWindowList()
    next(action for action in sub._context_menu().actions() if action.text() == ui_text('edit.figure')).trigger()  # 图窗右键
    assert open_dialogs(window, FigureEditDialog) == [dialog]

    target = {'batch_id': batch_id, 'revision': 0, 'ref': {'kind': 'sample', 'key': 1}}
    dialog.apply_requested.emit({**target, 'patch': {'figure': {'name': '甲'}}})
    batch = session.batches[batch_id]
    assert (batch.figures[1].spec.name, batch.revision) == ('甲', 1)
    assert figure_canvases(window) == [batch.figures[1].fig]
    assert dialog._edit_target == {**target, 'revision': 1}                     # pyright: ignore[reportPrivateUsage]

    issues = []
    monkeypatch.setattr(FigureEditDialog, 'show_issue', lambda self, issue: issues.append(issue))
    dialog.apply_requested.emit({**target, 'revision': 1, 'patch': {'figure': {'name': ''}}})
    assert [(issue['target'], issue['fields'], issue['code']) for issue in issues] == [
        (('figure',), ['name'], 'figure_editor.name_empty')]
    assert batch.revision == 1 and not open_dialogs(window, ErrorDialog)

    dialog.undo_requested.emit({**target, 'revision': 1})
    assert (batch.figures[1].spec.name, batch.revision) == ('S1', 2)
    assert figure_canvases(window) == [batch.figures[1].fig]


def test_batch_editor_confirms_skips_and_refreshes_windows(workbench, tmp_path, monkeypatch):
    """
    结果目录「编辑批次」打开批次模式的表单，同一批只开一个。应用会跳过单图修改时弹确认框：取消则什么都不变；
    继续则换上候选、关掉已不存在的图的窗口、表单按新版本回填。撤销批次回到原设置，被跳过的单图修改又生效。
    """
    from plotlib.figure_editor import FigureChanges, FigurePatch
    from plotlib.plot_spec import FigureRef
    from plotlib_gui.forms import curve_values
    from plotlib_gui.panels.edit_dialogs import BatchEditConflictDialog

    session, window = workbench
    session.load(data_file(tmp_path, 'a.csv'), columns_per_sample=4)
    batch_id = session.plot(CurveRequest(dataset_id=1, by='sample'))
    session.edit_figure(batch_id, 0, FigureRef('sample', 1), FigurePatch(figure=FigureChanges(name='甲')))
    window.result_tree.open_requested.emit(batch_id, 1)
    window.result_tree.edit_batch_requested.emit(batch_id)
    window.result_tree.edit_batch_requested.emit(batch_id)
    [form] = [form for form in open_dialogs(window, CurvePlotForm) if form.windowTitle() == ui_text('edit.batch')]

    answers, shown = [0, 1], []
    monkeypatch.setattr(BatchEditConflictDialog, 'exec', lambda self: (shown.append(self), answers.pop(0))[1])
    request = session.batches[batch_id].recipe.request
    assert isinstance(request, CurveRequest)
    values = curve_values(request)
    values['by'] = 'all'
    submit = {'batch_id': batch_id, 'revision': 1, 'kind': 'curve', 'form': values}
    batch = session.batches[batch_id]
    form.apply_requested.emit(submit)
    assert (len(shown), len(batch.recipe.requests), batch.revision) == (1, 1, 1)
    form.apply_requested.emit(submit)
    assert (len(shown), len(batch.recipe.requests), list(batch.figures), batch.revision) == (2, 2, ['main'], 2)
    assert window.mdi_area.subWindowList() == []                                 # 图 1 已不在，窗口关掉
    assert form._edit_target == {'batch_id': batch_id, 'revision': 2}            # pyright: ignore[reportPrivateUsage]

    form.undo_requested.emit({'batch_id': batch_id, 'revision': 2})
    assert (len(batch.recipe.requests), batch.figures[1].spec.name, batch.revision) == (1, '甲', 3)
    assert len(shown) == 2 and not open_dialogs(window, ErrorDialog)


def test_renamed_and_removed_figures_keep_editors(workbench, tmp_path, monkeypatch):
    """
    目录的改名、删图、恢复：图窗只换标题、画面不重装，开着的编辑窗口不重新回填（草稿还在）；
    被删的图关掉图窗和单图编辑窗口；整批选中的先关窗再删掉；目录过期时报失败、什么都不改。
    数据集改名后，批次编辑表单和有草稿的工作台换成新名字，没提交的改格还在。
    """
    from PySide6.QtWidgets import QWidget

    from plotlib_gui.figure_windows import FigureWindows
    from plotlib_gui.panels import catalog as catalog_module
    from plotlib_gui.panels.figure_edit import FigureEditDialog

    session, window = workbench
    session.load(data_file(tmp_path, 'a.csv'), columns_per_sample=4)
    batch_id = session.plot(CurveRequest(dataset_id=1, by='sample'))
    batch, tree = session.batches[batch_id], window.result_tree
    tree.open_many_requested.emit([(batch_id, 0), (batch_id, 1)])
    tree.edit_batch_requested.emit(batch_id)
    for key in (0, 1):
        tree.edit_figure_requested.emit(batch_id, key)
    [form] = [form for form in open_dialogs(window, CurvePlotForm) if form.windowTitle() == ui_text('edit.batch')]
    canvases, refills = figure_canvases(window), []
    monkeypatch.setattr(FigureWindows, '_web_view', lambda self, opened, title, figure, initial_page=None: QWidget())
    monkeypatch.setattr(FigureEditDialog, 'set_view', lambda self, view: refills.append(view))
    monkeypatch.setattr(CurvePlotForm, 'set_batch_view', lambda self, view: refills.append(view))

    def titles():
        return [sub.windowTitle() for sub in window.mdi_area.subWindowList()]

    def catalog():
        row = window.result_tree._tree.topLevelItem(0)
        return row.text(0), [row.child(i).text(0) for i in range(row.childCount())]

    tag = f"[{ui_text('figure.batch_tag', id=batch_id)}] "
    tree.rename_batch_requested.emit(batch_id, ' 对比 ')
    tree.rename_figure_requested.emit(batch_id, 1, '样品 A')
    assert titles() == [f'{tag}S0', f'{tag}样品 A'] and figure_canvases(window) == canvases
    assert catalog() == (f"#{batch_id} 对比 · {ui_count('result.figure_count', 3)}", ['S0', '样品 A', 'S2'])

    items = window.result_tree._rows
    assert [items[(batch_id, key)].data(0, catalog_module._CUSTOM_NAME_ROLE) for key in (0, 1)] == [None, '样品 A']
    assert items[(batch_id, 1)].data(0, catalog_module._DEFAULT_NAME_ROLE) == 'S1'

    tree.delete_figures_requested.emit([(batch_id, 1)])
    assert titles() == [f'{tag}S0'] and refills == [] and catalog()[1] == ['S0', 'S2']
    assert [dialog._edit_target['ref']['key'] for dialog in open_dialogs(window, FigureEditDialog)] == [0]
    assert window.result_tree._rows[(batch_id,)].data(0, catalog_module._REMOVED_COUNT_ROLE) == 1
    tree.restore_figures_requested.emit(batch_id)
    tree.open_requested.emit(batch_id, 1)
    assert sorted(titles()) == [f'{tag}S0', f'{tag}样品 A']
    tree.rename_figure_requested.emit(batch_id, 1, None)
    assert sorted(titles()) == [f'{tag}S0', f'{tag}S1']

    # 有草稿、正在改格的工作台：只换名字
    window.dataset_list.edit_dataset_requested.emit(1)
    [bench] = open_dialogs(window, EditDatasetDialog)
    model = bench._editor.model
    model.edit_cells({(5, 0): '77'})
    window.dataset_list.rename_requested.emit(1, '新名.csv')
    assert form._dataset.currentText() == '新名.csv' and refills == []
    assert bench._source.toolTip() == '新名.csv' and bench._editor.model is model and model.text(5, 0) == '77'
    bench.table_cancel_requested.emit()

    # 跨批：列出的图全选中的批次整批删掉（Plotly 的「全部页」算整批），其余只标记；有一项不在就都不改
    web = session.plot(CurveRequest(dataset_id=1, by='sample', backend='plotly'))
    for stale in ([(batch_id, 0), (99, 0)], [(batch_id, 0), (web, 'x')]):
        tree.delete_figures_requested.emit(stale)
        [error] = open_dialogs(window, ErrorDialog)
        error.close()
    tree.rename_figure_requested.emit(batch_id, 9, '没有这张')
    [error] = open_dialogs(window, ErrorDialog)
    error.close()
    assert batch.listed == [0, 1, 2] and web in session.batches
    tree.open_requested.emit(web, None)
    tree.rename_figure_requested.emit(web, None, '总览')                         # 「全部页」：窗口标题跟着换
    assert f"[{ui_text('figure.batch_tag', id=web)}] 总览" in titles()
    tree.delete_figures_requested.emit([(batch_id, 2), (web, None)])
    assert batch.listed == [0, 1] and list(session.batches) == [batch_id]
    tree.delete_figures_requested.emit([(batch_id, 1), (batch_id, 0)])
    assert session.batches == {} and titles() == [] and not open_dialogs(window, FigureEditDialog)


def test_plotly_page_editing_flags_stale_composite(workbench, tmp_path, monkeypatch):
    """
    Plotly「全部页」的编辑先选页，用真实图键打开编辑窗口。整张图层面的修改让累积合成失败时修改照常生效，
    「全部页」窗口标明过时；「打开独立页」选页后打开那一页的独立窗口；恢复后提示消失。网页视图换成替身。
    """
    from PySide6.QtWidgets import QWidget

    from plotlib_gui.figure_windows import FigureWindows
    from plotlib_gui.panels.edit_dialogs import FigurePageDialog
    from plotlib_gui.panels.figure_edit import FigureEditDialog

    monkeypatch.setattr(FigureWindows, '_web_view', lambda self, opened, title, figure, initial_page=None: QWidget())
    monkeypatch.setattr(FigurePageDialog, 'exec', lambda self: 1)
    monkeypatch.setattr(FigurePageDialog, 'selected_key', lambda self: 1)
    session, window = workbench
    session.load(data_file(tmp_path, 'a.csv'), columns_per_sample=4)
    batch_id = session.plot(CurveRequest(dataset_id=1, backend='plotly', by='sample', accumulate=True))
    window.result_tree.open_requested.emit(batch_id, None)
    window.result_tree.edit_figure_requested.emit(batch_id, None)
    [dialog] = open_dialogs(window, FigureEditDialog)
    target = {'batch_id': batch_id, 'revision': 0, 'ref': {'kind': 'sample', 'key': 1}}
    assert dialog._edit_target == target                                         # pyright: ignore[reportPrivateUsage]

    dialog.apply_requested.emit({**target, 'patch': {'figure': {'figsize': (5.0, 3.0)}}})
    assert session.batches[batch_id].figures[1].figsize == (5.0, 3.0)
    [pages] = window.mdi_area.subWindowList()
    open_page = next(button for button in pages.findChildren(QPushButton) if button.text() == ui_text('edit.open_page'))
    assert open_page.isVisible() and not open_dialogs(window, ErrorDialog)
    open_page.click()
    assert len(window.mdi_area.subWindowList()) == 2                            # 第 1 页的独立窗口

    dialog.restore_requested.emit({**target, 'revision': 1})
    assert not open_page.isVisible()


def test_pages_window_keeps_stale_notice_and_edited_page(workbench, tmp_path, monkeypatch):
    """
    累积合成过时后重开「全部页」，过时提示和「打开独立页」仍可用。
    独立翻页刷新时用网页视图替身核对初始页键，确保停在刚编辑的页。
    """
    from PySide6.QtWidgets import QWidget

    from plotlib.figure_editor import FigureChanges, FigurePatch
    from plotlib.plot_spec import FigureRef
    from plotlib_gui.figure_windows import FigureWindows
    from plotlib_gui.panels.figure_edit import FigureEditDialog

    received = []

    def record(self, opened, title, figure, initial_page=None):
        received.append(initial_page)
        return QWidget()

    monkeypatch.setattr(FigureWindows, '_web_view', record)
    session, window = workbench
    session.load(data_file(tmp_path, 'a.csv'), columns_per_sample=4)
    tree = window.result_tree

    stacked = session.plot(CurveRequest(dataset_id=1, backend='plotly', by='sample', accumulate=True))
    tree.open_requested.emit(stacked, None)
    window.mdi_area.subWindowList()[0].close()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    session.edit_figure(stacked, 0, FigureRef('sample', 1), FigurePatch(figure=FigureChanges(figsize=(5.0, 3.0))))
    tree.open_requested.emit(stacked, None)
    [pages] = window.mdi_area.subWindowList()
    assert next(button for button in pages.findChildren(QPushButton)
                if button.text() == ui_text('edit.open_page')).isVisible()

    single = session.plot(CurveRequest(dataset_id=1, backend='plotly', by='sample'))
    tree.open_requested.emit(single, None)
    tree.edit_figure_requested.emit(single, 2)
    [dialog] = open_dialogs(window, FigureEditDialog)
    received.clear()
    dialog.apply_requested.emit({'batch_id': single, 'revision': 0, 'ref': {'kind': 'sample', 'key': 2},
                                 'patch': {'figure': {'name': '丙'}}})
    assert received == [2]


def test_compute_dialog_slices_from_point_results(workbench, tmp_path, monkeypatch):
    """数据裁剪的起始点候选随目录的新建和改名更新。

    从点结果取偏移后，可按所选通道生成派生名称，计算设置保存按样品的偏移数值快照。
    """
    session, window = workbench
    monkeypatch.setattr(i18n, '_language', 'en')
    sources: list[list] = []
    original = ComputeDialog.set_point_sources
    monkeypatch.setattr(ComputeDialog, 'set_point_sources',
                        lambda self, items: (sources.append(list(items)), original(self, items)))
    window.open_data_requested.emit(onset_file(tmp_path, 'a.csv'), 4)
    window.dataset_list.compute_requested.emit(1)
    assert sources[-1] == point_source_items(session, 1) == []                   # 还没有点结果
    onset = session.compute_dataset(ComputeRequest(1, None, OperationStep('onset', (1, 2), x=0,
                                                                          params=(('algorithm', 'threshold'),))))
    assert sources[-1] == point_source_items(session, 1) and [item['id'] for item in sources[-1]] == [onset]
    session.rename_dataset(onset, '起点')
    assert sources[-1][0]['name'] == '起点'
    [dialog] = open_dialogs(window, ComputeDialog)
    values: ComputeFormValues = {'dataset': 1, 'samples': None, 'title': None, 'step': {
        'kind': 'operation', 'name': 'slice_x', 'channels': [1, 2], 'x': 0,
        'params': {'span': [0.0, 0.1], 'offset': {'kind': 'points', 'dataset': onset, 'channel': 1}, 'align': True}}}
    dialog.create_requested.emit(values)
    child = session.entry(max(session.datasets))
    assert child.name == 'Crop Data · c1, c2 (a.csv)'
    assert isinstance(child.source, DerivedSource) and child.source.compute is not None
    stored = child.source.compute.step
    assert isinstance(stored, OperationStep)
    assert isinstance(dict(stored.params)['offset'], PerSampleValues)


def spied(monkeypatch, names):
    """记下数据集工作台这些回填方法的调用：``{方法名: [(窗口, 位置参数), ...]}``，原方法照常执行。"""
    calls: dict[str, list] = {name: [] for name in names}
    for name in names:
        original = getattr(EditDatasetDialog, name)
        monkeypatch.setattr(EditDatasetDialog, name, lambda self, *args, _name=name, _original=original, **kwargs: (
            calls[_name].append((self, args)), _original(self, *args, **kwargs))[1])
    return calls


def test_dataset_bench_reuses_clean_windows(workbench, tmp_path, monkeypatch):
    """数据集工作台的窗口：查看数值的入口（目录双击、菜单、样品、组）打开锁定的只读工作台并预选，复用同一个
    干净窗口（没有草稿），不建草稿；处理入口在同一数据集的干净窗口就地建草稿、展开处理区、默认解锁，别的数据集新开；
    有草稿的窗口不被复用。目录改名、删除只刷新干净窗口，草稿窗口照常；锁定、历史为空时收起处理区就丢掉草稿，
    窗口又能复用。整表复制按窗口显示的数据源（草稿结果或已登记的数据集）生成 TSV。"""
    session, window = workbench
    previews = bench_previews(monkeypatch)
    calls = spied(monkeypatch, ('set_draft', 'set_table', 'set_processing_visible', 'set_clipboard_text'))
    for name in 'ab':
        window.open_data_requested.emit(data_file(tmp_path, f'{name}.csv'), 4)
    a, b = session.datasets
    catalog = window.dataset_list
    add_groups(session, a, {'G': {'num': [1]}})

    catalog.preview_requested.emit(a)
    [view] = open_dialogs(window, EditDatasetDialog)
    _, shown_id, title, values, samples = previews[-1]
    expected = workbench_table_values(session.entry(a).dataset)
    assert (shown_id, title, samples) == (a, 'a.csv', None)
    assert values['row_count'] == expected['row_count'] and values['father'] == expected['father']
    assert values['reader'](3, 1, 1) == expected['reader'](3, 1, 1)
    window.data_preview_requested.emit()                    # 菜单：按目录当前选中（b）
    catalog.samples_preview_requested.emit(a, [2, 0])
    window.group_list.scheme_group_values_requested.emit(a, S1, ['G'])
    assert open_dialogs(window, EditDatasetDialog) == [view]
    assert [(shown[0], shown[1], shown[4]) for shown in previews[-3:]] == [(view, b, None), (view, a, [2, 0]),
                                                                          (view, a, [1])]
    assert all(not items for items in calls.values())       # 只读：不建草稿、不解锁

    catalog.edit_dataset_requested.emit(a)                  # 同一数据集的干净窗口：就地进处理
    assert open_dialogs(window, EditDatasetDialog) == [view]
    assert [calls[name][-1][0] for name in ('set_draft', 'set_table')] == [view, view]
    assert calls['set_processing_visible'][-1] == (view, (True,))
    catalog.preview_requested.emit(a)                       # 有草稿的窗口不被换走：新开
    other = open_dialogs(window, EditDatasetDialog)[-1]
    assert other is not view and previews[-1][0] is other
    window.edit_dataset_requested.emit()                    # 处理 b：干净窗口显示的是 a，新开
    third = open_dialogs(window, EditDatasetDialog)[-1]
    assert len(open_dialogs(window, EditDatasetDialog)) == 3 and calls['set_table'][-1][0] is third

    text = to_table(DatasetDraft(session, a).current)
    count = len(previews)
    session.rename_dataset(a, 'A.csv')                      # 只有干净窗口跟着目录刷新
    assert [(shown[0], shown[2]) for shown in previews[count:]] == [(other, 'A.csv')]
    session.delete_dataset(a)
    assert [(shown[0], shown[1], shown[3]) for shown in previews[count + 1:]] == [(other, None, None)]
    view.copy_table_requested.emit()                        # 草稿窗口照常可用：复制草稿结果
    assert calls['set_clipboard_text'][-1] == (view, (text,))

    third.table_finish_requested.emit(third.table_value())  # 锁定：表格没改，不记步骤
    third.processing_closed.emit()                          # 历史为空、已锁定、处理区收起 → 丢掉草稿
    assert calls['set_processing_visible'][-1] == (third, (False,)) and previews[-1][:2] == (third, b)
    catalog.preview_requested.emit(b)                       # 又能复用（优先正显示 b 的干净窗口）
    assert len(open_dialogs(window, EditDatasetDialog)) == 3 and previews[-1][0] is third
    third.copy_table_requested.emit()
    assert calls['set_clipboard_text'][-1] == (third, (to_table(session.entry(b).dataset),))


def test_dataset_bench_drafts_edits_and_saves(workbench, tmp_path, monkeypatch):
    """处理入口默认解锁。解锁时做处理操作、撤销、重做、保存：先把本轮改格提交（没改就放弃空编辑），再做，然后自动
    重新解锁；提交校验不过时不做、报错交给表格（工作台文字），操作失败时弹「数据集处理失败」、已提交的改格保留、
    照样重新解锁；有待提交改格时不重做。表单、历史说明、表格报错按工作台口径（行号从 1 数）。
    没改格时操作失败不回填草稿（表单保留刚填的值）。新窗口拿到库登记表的投影，应用走通用表单。
    保存按界面语言命名，登记子数据集后关窗、设为当前。"""
    session, window = workbench
    monkeypatch.setattr(i18n, '_language', 'en')
    calls = spied(monkeypatch, ('set_draft', 'set_table', 'set_table_error', 'set_operations'))
    window.open_data_requested.emit(data_file(tmp_path, 'a.csv'), 4)
    shown = []
    monkeypatch.setattr(window.status_strip, 'show_message', lambda text, level='info', details='': shown.append(text))
    expected = DatasetDraft(session, 1)         # 同样的操作做在另一份草稿上，对照回填

    def check_last(draft):
        state, result = calls['set_draft'][-1][1]
        assert state == edit_draft_state(session, draft)
        want = edit_result_values(draft.preview())
        assert ({k: v for k, v in result.items() if k != 'reader'}
                == {k: v for k, v in want.items() if k != 'reader'})
        assert result['reader'](1, 0, 1) == want['reader'](1, 0, 1)

    def check_unlocked(draft):                  # 重新解锁：交出当前结果的整表
        table = calls['set_table'][-1][1][0]
        want = draft.begin_table_edit()
        assert ((table.samples, table.names, table.units, table.father, table.initial)
                == (want.samples, want.names, want.units, want.father, want.initial))
        np.testing.assert_array_equal(table.values, want.values)

    def check_failed():
        errors = open_dialogs(window, ErrorDialog)
        assert len(errors) == errors_before + 1
        assert error_text(errors[-1]).startswith(ui_text('error.editdataset_failed', error=''))

    window.edit_dataset_requested.emit()
    [dialog] = open_dialogs(window, EditDatasetDialog)
    assert calls['set_operations'] == [(dialog, (edit_operation_items(),))]
    check_last(expected)
    check_unlocked(expected)

    # 解锁时应用：没改格 → 放弃空编辑、应用（通用表单，行号从 1 数）、重新解锁
    rows: EditFormValues = {'kind': 'operation', 'name': 'delete_rows', 'params': {'ranges': [(1, 2)], 'samples': None}}
    dialog.apply_requested.emit(rows)
    expected.cancel_table_edit()
    expected.apply(edit_step(rows))
    check_last(expected)
    assert calls['set_draft'][-1][1][0]['history'][0]['summary'] == edit_step_summary(expected.steps[0])
    check_unlocked(expected)

    # 没改格时应用失败：不回填草稿（表单保留刚填的值），弹窗，照样重新解锁
    filled, tables = len(calls['set_draft']), len(calls['set_table'])
    errors_before = len(open_dialogs(window, ErrorDialog))
    dialog.apply_requested.emit({'kind': 'operation', 'name': 'mask_rows',
                                 'params': {'channel': 1, 'low': 5, 'high': 1, 'keep': True, 'samples': None}})
    check_failed()
    assert len(calls['set_draft']) == filled and len(calls['set_table']) == tables + 1
    expected.cancel_table_edit()
    check_unlocked(expected)

    # 有改格时应用失败：改格先提交并保留，弹窗，照样重新解锁
    lines = to_table(expected.current).splitlines()
    cells = lines[-1].split('\t')
    cells[1] = '99'
    good = '\n'.join([*lines[:-1], '\t'.join(cells)]) + '\n'
    cells[1] = 'abc'
    bad = '\n'.join([*lines[:-1], '\t'.join(cells)]) + '\n'
    monkeypatch.setattr(dialog, 'table_changed', lambda: True)
    monkeypatch.setattr(dialog, 'table_value', lambda: good)
    errors_before = len(open_dialogs(window, ErrorDialog))
    dialog.apply_requested.emit({'kind': 'operation', 'name': 'delete_rows',
                                 'params': {'ranges': [(0, 1)], 'samples': None}})     # 行号从 1 起
    check_failed()
    expected.finish_table_edit(good)
    check_last(expected)
    check_unlocked(expected)

    # 有改格时提交校验不过：不做，报错交给表格；有待提交改格时不重做
    monkeypatch.setattr(dialog, 'table_value', lambda: bad)
    filled, errors_before = len(calls['set_draft']), len(open_dialogs(window, ErrorDialog))
    dialog.undo_requested.emit()
    with pytest.raises(PlotlibError) as caught:
        expected.finish_table_edit(bad)
    assert calls['set_table_error'][-1][1] == (edit_table_error_values(caught.value),)
    assert len(calls['set_draft']) == filled and len(open_dialogs(window, ErrorDialog)) == errors_before
    dialog.redo_requested.emit()
    assert len(calls['set_draft']) == filled

    # 没改格时撤销、重做：放弃空编辑，做完重新解锁
    monkeypatch.setattr(dialog, 'table_changed', lambda: False)
    dialog.undo_requested.emit()
    expected.cancel_table_edit()
    expected.undo()
    check_last(expected)
    check_unlocked(expected)
    dialog.redo_requested.emit()
    expected.cancel_table_edit()
    expected.redo()
    check_last(expected)
    check_unlocked(expected)

    # 保存：放弃空编辑后按步骤重算登记；名字和来源说明跟界面语言；关窗、成为当前
    dialog.save_requested.emit()
    expected.cancel_table_edit()
    child = session.entry(2)
    assert child.name == ui_text('editdataset.dataset_name', name='a.csv')
    assert isinstance(child.source, DerivedSource)
    assert ((child.source.parent_id, child.source.description, child.source.edits)
            == (1, ui_text('editdataset.source_description'),
                tuple(display_step(step) for step in expected.steps)))
    np.testing.assert_array_equal(child.dataset.data, expected.current.data)
    assert open_dialogs(window, EditDatasetDialog) == [] and window.dataset_list.current_id() == 2
    assert shown[-1] == ui_text('status.dataset_edited', name=child.name)


def test_dataset_bench_close_and_exit_ask_about_changes(workbench, tmp_path, monkeypatch):
    """工作台关窗：没有草稿、或草稿和表格都没改动时不问、直接关（解锁中先放弃空编辑）；有改动时问窗口三选一：
    「继续编辑」留着，「不保存」关掉、Session 不动，「保存」登记后关窗——表格有改动时先提交表格编辑，
    校验不过就留在窗口、报错交给表格；表格没改动时先放弃空编辑再保存。
    退出程序时把有改动的窗口逐个问一遍，任一个选「继续编辑」就不退出。"""
    session, window = workbench
    answers: list[str] = []
    asked: list[EditDatasetDialog] = []
    monkeypatch.setattr(EditDatasetDialog, 'confirm_close',
                        lambda self, can_save, can_export=False: (asked.append(self), answers.pop(0))[1])
    calls = spied(monkeypatch, ('set_table_error',))
    window.open_data_requested.emit(data_file(tmp_path, 'a.csv'), 4)
    pick: EditFormValues = {'kind': 'operation', 'name': 'pick_samples', 'params': {'samples': [2, 0]}}
    lines = to_table(DatasetDraft(session, 1).current).splitlines()

    def table_text(value):
        cells = lines[-1].split('\t')
        cells[1] = value
        return '\n'.join([*lines[:-1], '\t'.join(cells)]) + '\n'

    def opened(*, apply=True):
        window.dataset_list.edit_dataset_requested.emit(1)
        dialog = open_dialogs(window, EditDatasetDialog)[-1]
        if apply:
            dialog.apply_requested.emit(pick)
        return dialog

    # 没有草稿、或解锁但没改动：不问，直接关
    window.dataset_list.preview_requested.emit(1)
    view = open_dialogs(window, EditDatasetDialog)[-1]
    view.close_requested.emit()
    clean = opened(apply=False)
    clean.close_requested.emit()
    assert asked == [] and open_dialogs(window, EditDatasetDialog) == []

    # 有改动：继续编辑留着，不保存关掉
    dialog = opened()
    answers[:] = ['keep', 'discard']
    dialog.close_requested.emit()
    assert asked == [dialog] and dialog in open_dialogs(window, EditDatasetDialog)
    dialog.close_requested.emit()
    assert dialog not in open_dialogs(window, EditDatasetDialog) and list(session.datasets) == [1]

    # 表格有改动选保存：先提交表格编辑，校验不过留在窗口；通过后保存、关窗
    dialog = opened(apply=False)
    monkeypatch.setattr(dialog, 'table_changed', lambda: True)
    monkeypatch.setattr(dialog, 'table_value', lambda: table_text('abc'))
    answers[:] = ['save']
    dialog.close_requested.emit()
    assert len(calls['set_table_error']) == 1 and calls['set_table_error'][0][1][0]['field'] == 'data'
    assert dialog in open_dialogs(window, EditDatasetDialog) and list(session.datasets) == [1]
    monkeypatch.setattr(dialog, 'table_value', lambda: table_text('99'))
    answers[:] = ['save']
    dialog.close_requested.emit()
    assert dialog not in open_dialogs(window, EditDatasetDialog) and list(session.datasets) == [1, 2]
    saved = session.entry(2)
    assert isinstance(saved.source, DerivedSource) and [step.kind for step in saved.source.edits or ()] == ['edit_table']
    assert saved.dataset.data[len(lines) - 6, 0] == 99

    # 表格没改动、草稿有改动选保存：先放弃空编辑再保存
    dialog = opened()
    answers[:] = ['save']
    dialog.close_requested.emit()
    assert dialog not in open_dialogs(window, EditDatasetDialog)
    assert [step.kind for step in session.entry(3).source.edits] == ['pick_samples']    # type: ignore[union-attr]

    # 退出程序：有改动的窗口逐个问，任一个继续编辑就不退出；都处理完才退出
    first, second = opened(), opened()
    window.dataset_list.preview_requested.emit(1)           # 两个窗口都有草稿：新开一个干净窗口，退出时不问
    asked.clear()
    answers[:] = ['discard', 'keep']
    window.close()
    assert asked == [first, second] and window.isVisible()
    assert second in open_dialogs(window, EditDatasetDialog) and first not in open_dialogs(window, EditDatasetDialog)
    answers[:] = ['save']
    window.close()
    assert not window.isVisible() and list(session.datasets) == [1, 2, 3, 4]


def test_figure_export_entries_and_files(workbench, tmp_path, monkeypatch):
    """
    图形导出：图窗右键、文件菜单和目录都打开导出对话框，按配方重画后存盘，窗口里的缩放不影响结果；
    多批各进一个子文件夹，Plotly 图总是网页。同名文件只问一次，选否一个也不写；失败时对话框留着；导出中不能退出。
    网页视图换成替身。
    """
    import matplotlib.pyplot as plt
    from PySide6.QtWidgets import QWidget

    from plotlib.plot_spec import DrawnFigure
    from plotlib_gui.figure_windows import FigureWindows
    from plotlib_gui.panels.figure_window import FigureWindow
    from plotlib_gui.panels.file_dialogs import ExportDialog

    monkeypatch.setattr(FigureWindows, '_web_view', lambda self, opened, title, figure, initial_page=None: QWidget())
    session, window = workbench
    session.load(data_file(tmp_path, 'a.csv'), columns_per_sample=4)
    curves = session.plot(CurveRequest(dataset_id=1, by='sample'))
    pages = session.plot(CurveRequest(dataset_id=1, by='sample', backend='plotly', accumulate=True))
    tree, export_action = window.result_tree, window._actions['export']
    asked = []
    monkeypatch.setattr(ExportDialog, 'confirm_overwrite', lambda self, count, name: asked.append((count, name)) or False)

    def submit(path=None, scope=None):
        """改范围和位置后点「导出」，返回 (对话框, 提交前的默认路径)。单批不另放子文件夹，直接写进 *path*。"""
        [dialog] = open_dialogs(window, ExportDialog)
        if scope is not None:
            dialog._scope.set_value(scope)
        default = dialog._path.text()
        if path is not None and dialog.values()['scope'] == 'figure':
            dialog.set_location(str(path.parent), path.name)
        elif path is not None:
            dialog.set_location(str(path))
            dialog._use_subfolder.setChecked(False)
        dialog.accept()
        return dialog, default

    def issue(dialog):
        assert dialog.isVisible() and not open_dialogs(window, ErrorDialog)
        return dialog._plan['issue']

    def written(folder):
        return sorted(file.relative_to(folder).as_posix() for file in folder.rglob('*') if file.is_file())

    # 图窗右键：默认放在数据文件旁边；放大过的窗口存出来仍是完整的图
    assert not export_action.isEnabled()
    tree.open_requested.emit(curves, 1)
    assert export_action.isEnabled()
    [shown] = [w for w in window.mdi_area.subWindowList() if isinstance(w, FigureWindow)]
    out = tmp_path / 'out'
    shown.export_requested.emit(shown._window_id)
    _, default = submit(out / 'full.png')
    assert default == str(tmp_path / f'B{curves} S1.png')
    session.batches[curves].figures[1].axes['left'].set_xlim(1, 2)
    export_action.trigger()
    _, default = submit(out / 'zoomed')                                       # 扩展名按格式补
    assert default == str(out / f'B{curves} S1.png')                                # 记住上次的位置
    assert written(out) == ['full.png', 'zoomed.png'] and not open_dialogs(window, ExportDialog)
    full, zoomed = (plt.imread(out / name) for name in ('full.png', 'zoomed.png'))
    figsize = session.batches[curves].figures[1].figsize
    assert np.array_equal(full, zoomed) and full.shape[:2] == (round(figsize[1] * 300), round(figsize[0] * 300))

    # 单张图的对话框改成整批；目录的整批、多选批次、多选图
    tree.export_requested.emit(curves, 'figure', 1)
    submit(out / 'batch', scope='batch')
    assert written(out / 'batch') == ['S0.png', 'S1.png', 'S2.png']
    tree.export_requested.emit(pages, 'batch', None)
    submit(out / 'web')
    assert written(out / 'web') == ['S0.html', 'S1.html', 'S2.html']
    tree.export_many_requested.emit({'scope': 'batch', 'targets': [(curves, None), (pages, None)]})
    submit(out / 'both')
    assert written(out / 'both') == ['B1/S0.png', 'B1/S1.png', 'B1/S2.png', 'B2/S0.html', 'B2/S1.html', 'B2/S2.html']
    tree.export_many_requested.emit({'scope': 'figure', 'targets': [(curves, 0), (curves, 2), (pages, None)]})
    submit(out / 'some')
    all_pages = ui_text('result.all_pages')
    assert written(out / 'some') == ['B1/S0.png', 'B1/S2.png', f'B2/{all_pages}.html']

    # 新对话框的设置：单批默认进子文件夹，几批可改子文件夹名、套总文件夹、加前后缀；预览和写出的一样
    tree.export_requested.emit(curves, 'batch', None)
    [dialog] = open_dialogs(window, ExportDialog)
    assert dialog._folder.text() == str(out / 'some')                         # 记住的是保存位置，不是子文件夹
    assert [Path(file['path']).as_posix() for file in dialog._plan['files']] == ['B1/S0.png', 'B1/S1.png', 'B1/S2.png']
    assert [file['exists'] for file in dialog._plan['files']] == [True, False, True]
    dialog.reject()
    tree.export_many_requested.emit({'scope': 'figure', 'targets': [(curves, 0), (pages, None)]})
    [dialog] = open_dialogs(window, ExportDialog)
    dialog.set_location(str(out / 'root'))
    dialog._use_root.setChecked(True)
    dialog._root_name.setText('总')
    dialog._batch_names[curves].setText('甲')
    dialog._batch_names[pages].setText('甲')
    dialog._prefix.setText('p-')
    dialog._request_plan()
    planned = [Path(file['path']).as_posix() for file in dialog._plan['files']]
    assert planned == ['总/甲/p-S0.png', f'总/甲_2/p-{all_pages}.html']
    assert dialog._plan['new_folders'] == [str(out / 'root'), '总', str(Path('总/甲')), str(Path('总/甲_2'))]
    dialog.accept()
    assert written(out / 'root') == planned

    # 目录过期：批次已经不在时报失败，没有选中项时不打开
    tree.export_many_requested.emit({'scope': 'batch', 'targets': [(curves, None), (99, None)]})
    [error] = open_dialogs(window, ErrorDialog)
    assert ui_text('error.session.batch_missing', batch_id=99) in error_text(error)
    error.close()
    tree.export_many_requested.emit({'scope': 'figure', 'targets': []})
    assert not open_dialogs(window, ExportDialog) and not open_dialogs(window, ErrorDialog)

    # 同名文件：问一次，选否什么都不写、对话框留着；选是才覆盖
    assert asked == []
    (out / 'batch' / 'S0.png').unlink()
    before = {name: (out / 'batch' / name).stat().st_mtime_ns for name in ('S1.png', 'S2.png')}
    tree.export_requested.emit(curves, 'batch', None)
    dialog, _ = submit(out / 'batch')
    assert asked == [(2, 'S1.png')] and dialog.isVisible() and written(out / 'batch') == ['S1.png', 'S2.png']
    assert before == {name: (out / 'batch' / name).stat().st_mtime_ns for name in before}
    monkeypatch.setattr(ExportDialog, 'confirm_overwrite', lambda self, count, name: True)
    dialog.accept()
    assert written(out / 'batch') == ['S0.png', 'S1.png', 'S2.png'] and not open_dialogs(window, ExportDialog)

    # 各页设置不同、合成不了时，「全部页」不能导出；目标文件夹其实是个文件，或要写的位置有同名文件夹时也不能。
    # 原因写在对话框里，不弹窗，一个文件都不写
    from plotlib.figure_editor import FigureChanges, FigurePatch
    from plotlib.plot_spec import FigureRef

    session.edit_figure(pages, 0, FigureRef('sample', 1), FigurePatch(figure=FigureChanges(figsize=(5.0, 3.0))))
    tree.export_requested.emit(pages, 'figure', None)
    dialog, _ = submit(out / 'stale')
    assert issue(dialog) == ui_text('error.export.pages_mismatch', batch_id=pages)
    assert not (out / 'stale.html').exists() and not dialog._submit.isEnabled()
    submit(out / 'full.png', scope='batch')
    assert issue(dialog) == ui_text('error.export.folder_is_file', path=out / 'full.png')
    (out / 'taken' / 'S1.html').mkdir(parents=True)
    submit(out / 'taken')
    assert issue(dialog) == ui_text('error.export.file_is_folder', path=out / 'taken' / 'S1.html')
    assert written(out / 'taken') == []
    dialog._folder.clear()
    dialog._request_plan()
    assert issue(dialog) == ui_text('error.export.folder_empty')

    # 写到一半失败：说明写出了几个，已写出的留着
    save = DrawnFigure.save

    def failing(self, path, **options):
        if Path(path).name == 'S1.html':
            raise OSError('磁盘已满')
        save(self, path, **options)

    with monkeypatch.context() as patch:
        patch.setattr(DrawnFigure, 'save', failing)
        submit(out / 'partial')
    [error] = open_dialogs(window, ErrorDialog)
    assert error_text(error).startswith(ui_text('error.export_partial', done=1, total=3, error=''))
    assert (out / 'partial' / 'S0.html').is_file() and not (out / 'partial' / 'S2.html').exists()
    assert [file['exists'] for file in dialog._plan['files']] == [True, False, False]          # 预览跟着更新
    error.close()

    # 写文件期间关主窗口：拦下，写完照常
    closed = []
    original = ExportDialog.set_busy

    def close_while_busy(self, busy):
        original(self, busy)
        if busy:
            closed.append(window.close())

    monkeypatch.setattr(ExportDialog, 'set_busy', close_while_busy)
    submit(out / 'last', scope='batch')
    assert closed == [False] and window.isVisible() and len(written(out / 'last')) == 3

    # 起过名的用新名字：图直接用它，没起过的图前面加批次名；多批时子文件夹用批次名；删掉的图不导出
    batch = session.batches[curves]
    session.rename_batch(curves, '对比/一')
    session.rename_figure(curves, batch.ref(1), '样品 A')
    session.remove_figures([(curves, batch.ref(2))])
    reported, show = [], window.status_strip.show_message
    monkeypatch.setattr(window.status_strip, 'show_message',
                        lambda message, *options: (reported.append(message), show(message, *options)))
    tree.rename_figure_requested.emit(pages, None, '总览')
    tree.export_requested.emit(pages, 'figure', None)
    [dialog] = open_dialogs(window, ExportDialog)
    assert dialog.values()['name'] == '总览'
    dialog.reject()
    for key, expected in ((1, '样品 A.png'), (0, '对比_一 S0.png')):
        tree.export_requested.emit(curves, 'figure', key)
        assert Path(submit(out / f'fig?{key}')[1]).name == expected
        assert reported[-1] == ui_count('status.exported', 1, path=out / f'fig_{key}.png')     # 写的是实际写出的文件
    tree.export_many_requested.emit({'scope': 'batch', 'targets': [(curves, None), (pages, None)]})
    submit(out / 'named')
    assert written(out / 'named') == ['B2/S0.html', 'B2/S1.html', 'B2/S2.html', '对比_一/S0.png', '对比_一/样品 A.png']


def test_export_paths_follow_names_and_disk(tmp_path):
    """
    导出路径的规则（预览和写出共用）：单张图用给的文件名；其余用目录里的图名加前后缀，不含从目录删掉的图；
    非法字符换掉，文件夹之间、同一文件夹的文件各自去重；几批时每批一个子文件夹，可再套总文件夹。
    磁盘检查列出会覆盖的文件和要新建的文件夹，文件和文件夹撞名时报错，不建任何东西。
    """
    from plotlib_gui.errors import DesktopKeyError, DesktopValueError
    from plotlib_gui.session import Session
    from plotlib_gui.wiring.export import check_files, data_file as data_path, figure_files

    session = Session()
    session.load(data_file(tmp_path, 'a.csv'), columns_per_sample=4)
    first, second = (session.plot(CurveRequest(dataset_id=1, by='sample')) for _ in range(2))
    web = session.plot(CurveRequest(dataset_id=1, by='sample', backend='plotly'))
    single = session.plot(CurveRequest(dataset_id=1, backend='plotly'))
    session.rename_figure(single, None, '总览')
    session.rename_figure(first, session.batches[first].ref(0), 'A/B')
    session.rename_figure(first, session.batches[first].ref(1), 'a_b')
    session.remove_figures([(second, session.batches[second].ref(0))])
    session.rename_batch(second, '对比')
    out = tmp_path / 'out'

    def paths(targets, **options):
        files = figure_files(session, targets, folder=out, file_format='svg', **options)
        return [file.path.relative_to(out).as_posix() for file in files]

    one, both = [(first, None)], [(first, None), (second, None)]
    cases = [
        (dict(targets=[(first, 0)], name=' Mg 2.5.PNG '), ['Mg 2.5.svg']),          # 误填的扩展名去掉，小数点留着
        (dict(targets=[(web, None)], name='a:b'), ['a_b.html']),
        (dict(targets=[(web, None)]), ['B3/全部页.html']),                           # 选的是「全部页」，不是逐页
        (dict(targets=[(single, None)]), ['B4/总览.html']),                          # 只有一张图也用「全部页」的名字
        (dict(targets=[(single, None)], whole=True), ['B4/曲线图.html']),            # 整批按各页的图名
        (dict(targets=one, whole=True), ['B1/A_B.svg', 'B1/a_b_2.svg', 'B1/S2.svg']),
        (dict(targets=[(first, 2), (first, 0), (first, 2)], subfolders={first: None}, prefix='x-', suffix='?'),
         ['x-S2_.svg', 'x-A_B_.svg']),
        (dict(targets=both, whole=True, root='总', subfolders={first: '对比'}, prefix='p'),
         ['总/对比/pA_B.svg', '总/对比/pa_b_2.svg', '总/对比/pS2.svg', '总/对比_2/pS1.svg', '总/对比_2/pS2.svg']),
    ]
    for options, expected in cases:
        assert paths(**options) == expected, options
    for options, error in ((dict(targets=[(99, 0)]), DesktopKeyError),
                           (dict(targets=[(first, 0)], name=' .png'), DesktopValueError),
                           (dict(targets=one, subfolders={first: ' '}), DesktopValueError),
                           (dict(targets=both, subfolders={first: None}), DesktopValueError),       # 几批不能都直接放
                           (dict(targets=both, root=''), DesktopValueError)):
        with pytest.raises(error):
            paths(**options)
    assert not out.exists()
    assert data_path(out, 'a:b.xlsx', 'csv').path == out / 'a_b.csv'

    # 磁盘：都没有时连保存位置一起新建；已有的只列会覆盖的
    files = figure_files(session, both, folder=out, file_format='svg', whole=True, root='总')
    plan = check_files(out, files)
    assert plan.new_folders == (out, out / '总', out / '总' / 'B1', out / '总' / '对比') and plan.existing == ()
    (out / '总' / 'B1').mkdir(parents=True)
    (out / '总' / 'B1' / 'S2.svg').touch()
    plan = check_files(out, files)
    assert plan.new_folders == (out / '总' / '对比',) and plan.existing == (out / '总' / 'B1' / 'S2.svg',)

    (out / '总' / '对比').touch()                            # 要放文件夹的地方是文件
    with pytest.raises(DesktopValueError, match='对比'):
        check_files(out, files)
    (out / '总' / '对比').unlink()
    (out / '总' / 'B1' / 'A_B.svg').mkdir()                  # 要写文件的地方是文件夹
    with pytest.raises(DesktopValueError, match='A_B'):
        check_files(out, files)
    with pytest.raises(DesktopValueError, match='S2'):       # 保存位置本身在一个文件下面
        check_files(out / '总' / 'B1' / 'S2.svg' / '子', [data_path(out / '总' / 'B1' / 'S2.svg' / '子', 'x', 'csv')])


def test_data_export_from_catalog_and_workbench(workbench, tmp_path, monkeypatch):
    """
    数据导出：目录右键和工作台底栏打开同一种对话框，写出的是打开时的数据，默认不覆盖来源文件；
    可以只导出筛选可见的列。没提交的改格也导出，但不提交、不解锁；格子写错时交给表格定位，不打开对话框。
    """
    from plotlib import Dataloader
    from plotlib_gui.panels.file_dialogs import DataExportDialog

    session, window = workbench
    calls = spied(monkeypatch, ('set_table_error',))
    window.open_data_requested.emit(data_file(tmp_path, 'a.csv'), 4)
    monkeypatch.setattr(EditDatasetDialog, 'confirm_close', lambda self, can_save, can_export=False: 'discard')
    source = session.entry(1).dataset
    out = tmp_path / 'out'

    def exporter() -> DataExportDialog:
        [dialog] = open_dialogs(window, DataExportDialog)
        return dialog

    window.dataset_list.export_requested.emit(1)
    dialog = exporter()
    values, default = dialog.values(), ui_text('data_export.default_name', name='a')
    assert (values['scope'], values['layout'], values['format']) == ('all', 'standard', 'csv')
    assert (values['folder'], values['name']) == (str(tmp_path), default)
    assert dialog._plan == {'folder': str(tmp_path), 'files': [{'path': f'{default}.csv', 'exists': False}],
                            'new_folders': [], 'issue': None}
    assert list(dialog._scopes) == ['all'] and dialog._scopes['all']['columns'] == 9
    dialog.set_location(str(out), 'whole')
    dialog.accept()
    assert not open_dialogs(window, DataExportDialog)
    back = Dataloader(4).load_data(str(out / 'whole.csv'))
    assert back.names[::3] == source.names[::3] and np.array_equal(back.data, source.data)

    # 工作台：可见列；位置记住了上次的文件夹
    window.dataset_list.preview_requested.emit(1)
    [bench] = open_dialogs(window, EditDatasetDialog)
    monkeypatch.setattr(bench, 'visible_columns', lambda: [4, 0])
    bench.export_requested.emit()
    dialog = exporter()
    assert dialog.values()['folder'] == str(out)
    dialog._scope.set_value('visible')
    dialog._layout.set_value('plain')
    dialog.set_location('sub', 'part')                                          # 相对路径从默认位置算起
    dialog.accept()
    lines = (out / 'sub' / 'part.csv').read_text(encoding='utf-8-sig').splitlines()
    assert lines[:3] == ['S1,S0', 'V(V),t(s)', '0.0,0.0'] and lines[4] == '4.0,2.0'
    assert bench.isVisible() and not bench._state

    # 解锁后没提交的改格
    bench.table_edit_requested.emit()
    table = DatasetDraft(session, 1).begin_table_edit()
    table.values[0, 0] = 77
    monkeypatch.setattr(bench, 'visible_columns', lambda: [])
    monkeypatch.setattr(bench, 'table_changed', lambda: True)
    monkeypatch.setattr(bench, 'table_value', lambda: to_table(source).replace('\t0.0\t', '\tx\t', 1))
    bench.export_requested.emit()
    assert calls['set_table_error'][-1][1][0]['field'] == 'data' and not open_dialogs(window, DataExportDialog)
    monkeypatch.setattr(bench, 'table_value', lambda: table)
    session.rename_dataset(1, 'new.csv')                                        # 默认名跟着底数据集现在的名字
    bench.export_requested.emit()
    dialog = exporter()
    assert dialog.values()['name'] == ui_text('data_export.default_name', name='new')
    reasons = dialog._scopes['visible']['issues']['plain']
    assert reasons == dict.fromkeys(('csv', 'xlsx'), ui_text('data_export.issue_no_columns'))       # 全筛掉了
    dialog._format.set_value('xlsx')
    dialog.set_location(str(out), 'pending')
    dialog.accept()
    assert Dataloader(4).load_data(str(out / 'pending.xlsx')).data[0, 0] == 77
    assert bench._state is not None and bench._editing and not bench._state['history']
    monkeypatch.setattr(bench, 'table_changed', lambda: False)

    # 写不进去：原因写在对话框里，对话框留着
    (out / 'folder.csv').mkdir()
    monkeypatch.setattr(DataExportDialog, 'confirm_overwrite', lambda self, count, name: True)
    bench.export_requested.emit()
    dialog = exporter()
    dialog.set_location(str(out), 'folder')
    dialog.accept()
    assert dialog._plan is not None and dialog._plan['issue'] == ui_text('error.export.file_is_folder', path=out / 'folder.csv')
    assert dialog.isVisible() and session.entry(1).dataset is source and not open_dialogs(window, ErrorDialog)


def test_workbench_output_table_flow(workbench, tmp_path, monkeypatch):
    """
    工作台里的输出表：只因标题不一致做不了的步骤和改格，先问再转成输出表继续，选「继续编辑」什么都不变、也不弹失败；
    别的错误照常报。整表导出过、之后没再改就直接关；只导出可见列、或又改过时仍要问，选「导出…」窗口留着。
    转回数据集后可以保存；保存时标题对不上不问转换。
    """
    from plotlib_gui.panels.file_dialogs import DataExportDialog

    session, window = workbench
    calls = spied(monkeypatch, ('set_table_error',))
    window.open_data_requested.emit(data_file(tmp_path, 'a.csv'), 4)
    units = ['T', 'V(V)', 'I(A)']
    other = write_samples_file(tmp_path / 'b.csv', units, {'B': [[0.0, 1.0, 2.0], [1.0, 2.0, 3.0]]})
    window.open_data_requested.emit(str(other), 4)
    issues, relax = [], [False]
    monkeypatch.setattr(EditDatasetDialog, 'confirm_output', lambda self, issue: issues.append(issue) or relax[0])
    asked, answers = [], []
    monkeypatch.setattr(EditDatasetDialog, 'confirm_close',
                        lambda self, can_save, can_export=False: (asked.append((can_save, can_export)), answers.pop(0))[1])
    join: EditFormValues = {'kind': 'operation', 'name': 'join_samples', 'params': {'other': 2}}

    window.dataset_list.edit_dataset_requested.emit(1)
    [bench] = open_dialogs(window, EditDatasetDialog)

    def state():
        assert bench._state is not None
        return bench._state

    def export(name, scope='all'):
        [dialog] = open_dialogs(window, DataExportDialog)
        assert dialog.values()['layout'] == 'plain'
        dialog._scope.set_value(scope)
        dialog.set_location(str(tmp_path / 'out'), name)
        dialog.accept()
        assert not open_dialogs(window, DataExportDialog)

    # 继续编辑：草稿不变；别的错误直接报
    bench.apply_requested.emit(join)
    assert len(issues) == 1 and (issues[0]['column'], issues[0]['channel'], issues[0]['unit']) == (9, 0, 'T')
    assert state()['history'] == [] and bench._editing and not open_dialogs(window, ErrorDialog)
    bench.apply_requested.emit({'kind': 'operation', 'name': 'pick_channels', 'params': {'channels': [9]}})
    [error] = open_dialogs(window, ErrorDialog)
    assert len(issues) == 1
    error.close()

    # 作为输出表继续：一步历史；状态给出标题冲突和多标题通道
    relax[0] = True
    bench.apply_requested.emit(join)
    current = state()
    assert (current.get('table_type'), len(current['history']), bench._editing) == ('output', 1, True)
    assert current.get('title_issue') == issues[1]
    assert current.get('channel_titles', [])[0] == {'id': 0, 'titles': [('t(s)', [0, 1, 2]), ('T', [3])], 'missing': []}

    # 关窗：没导出过要问；导出可见列不算；整表导出后直接关得掉，改过又要问
    answers[:] = ['export']
    monkeypatch.setattr(bench, 'visible_columns', lambda: [0, 1])
    bench.close_requested.emit()
    assert asked == [(False, True)] and bench.isVisible()
    export('part', scope='visible')
    answers[:] = ['keep']
    bench.close_requested.emit()
    assert len(asked) == 2 and bench.isVisible()
    bench.export_requested.emit()
    export('whole')
    header = (tmp_path / 'out' / 'whole.csv').read_text(encoding='utf-8-sig').splitlines()[:2]
    assert header == ['S0,S0,S0,S1,S1,S1,S2,S2,S2,B,B,B', ','.join(['t(s)', 'V(V)', 'I(A)'] * 3 + units)]
    bench.apply_requested.emit({'kind': 'operation', 'name': 'pick_channels', 'params': {'channels': [0]}})
    answers[:] = ['keep']
    assert not window.close() and len(asked) == 3                               # 退出程序也问
    bench.undo_requested.emit()

    # 转回数据集：标题对不上时报失败；统一标题后可以保存
    bench.convert_requested.emit('dataset')
    [error] = open_dialogs(window, ErrorDialog)
    error.close()
    assert state().get('table_type') == 'output'
    bench.close_requested.emit()                                                # 撤销后和导出的一样，不再问
    assert len(asked) == 3 and not open_dialogs(window, EditDatasetDialog)

    # 表格编辑：转换入口连同没提交的改格一起转；保存时标题对不上只定位、不问转换
    window.dataset_list.edit_dataset_requested.emit(1)
    [bench] = open_dialogs(window, EditDatasetDialog)
    text = to_table(DatasetDraft(session, 1).current).replace('\tt(s)\t', '\tT\t', 1)
    monkeypatch.setattr(bench, 'table_changed', lambda: True)
    monkeypatch.setattr(bench, 'table_value', lambda: text)
    count = len(issues)
    bench.save_requested.emit()
    assert len(issues) == count and calls['set_table_error'][-1][1][0]['field'] == 'unit'
    relax[0] = False
    bench.table_finish_requested.emit(text)
    assert len(issues) == count + 1 and bench._editing and state()['history'] == []
    bench.convert_requested.emit('output')
    monkeypatch.setattr(bench, 'table_changed', lambda: False)
    assert len(issues) == count + 1 and (state().get('table_type'), len(state()['history'])) == ('output', 1)
    bench.apply_requested.emit({'kind': 'operation', 'name': 'set_units', 'params': {'units': {0: 'time'}}})
    assert state().get('title_issue') is None and state().get('table_type') == 'output'
    bench.save_requested.emit()
    assert not open_dialogs(window, EditDatasetDialog) and list(session.datasets) == [1, 2, 3]
    assert session.entry(3).dataset.units[::3] == ['time'] * 3


def test_peak_window_results_become_child_datasets(workbench, tmp_path):
    """验证整表与按组寻峰的结果登记、分组继承、父数据集删除后的回传和退出确认。"""
    from plotlib_peaks import results as peak_results
    from plotlib_peaks.panels import OutputDialog

    session, window = workbench
    t = np.linspace(0, 100, 201)
    peaks = {f'S{i}': np.column_stack([t, (i + 1) * np.exp(-(t - 40 - i) ** 2 / 18)]).tolist() for i in range(2)}
    session.load(write_samples_file(tmp_path / 'peaks.csv', ['t(s)', 'V(V)'], peaks), 3)
    add_groups(session, 1, {'A': {'num': [0]}, 'B': {'num': [1]}})
    wiring = window.findChild(wiring_module.peaks.PeaksWiring)
    wiring.open_current()                           # 还没有选中数据集
    assert not wiring._windows
    assert not window._actions['peaks'].isEnabled()
    wiring._make_current(1)
    assert window._actions['peaks'].isEnabled()
    window._actions['peaks'].trigger()
    [peak_window] = wiring._windows
    assert window.screen().availableGeometry().contains(peak_window.frameGeometry())
    peak_window.open_output()
    dialog = peak_window.findChild(OutputDialog)
    for check in dialog._kinds.values():
        check.setChecked(True)
    dialog._send.click()
    assert list(session.datasets) == [1, 2, 3, 4] and window.dataset_list.current_id() == 4
    table, trend, curves = (session.entry(number) for number in (2, 3, 4))
    assert table.source == DerivedSource(parent_id=1, description=f"{ui_text('compute.source_peaks')} · 测量 · V(V) · 各峰两脚连线")
    assert [len(entry.schemes) for entry in (table, trend, curves)] == [1, 0, 1]
    assert table.dataset.data[0, table.dataset.column_positions[1, 2]] == pytest.approx(2, rel=0.02)
    assert curves.dataset.data.shape[0] == 201 and trend.dataset.names[0] == 'P1'

    [scheme] = session.entry(1).schemes
    wiring._make_current(1)
    rows = window.group_list._scheme_tree
    rows.setCurrentItem(rows.topLevelItem(0).child(1))          # B 组
    menu = window.group_list._scheme_menu()
    next(action for action in menu.actions() if action.text() == ui_text('peaks.action')).trigger()
    only = wiring._windows[-1]
    assert only.document.samples == (1,)
    wiring._register(1, only.document.dataset.father_idx, peak_results.result(only.document, 'curves'))
    curves = session.entry(5)
    assert curves.dataset.father_idx[:3] == [2, 3, -1] and list(curves.schemes[scheme].to_config()) == ['B']
    only.close()
    session.delete_dataset(5)

    session.delete_dataset(1)
    peak_window.add_peak(80.0)
    asked = []
    peak_window._ask = lambda key, details='': asked.append(key) or False
    window.close()
    assert asked == ['window.discard'] and window.isVisible()
    second = wiring.open_peaks(4)                   # 前一个答应了、后一个不关：两个都留着，下次照样问
    second.add_peak(80.0)
    second._ask = lambda key, details='': False
    peak_window._ask = lambda key, details='': asked.append(key) or True
    window.close()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert window.isVisible() and wiring._windows == [peak_window, second] and peak_window.isVisible()
    peak_window._ask = lambda key, details='': asked.append(key) or False
    window.close()
    assert len(asked) == 3
    second.document.mark_exported()
    second.close()
    peak_window.open_output()
    peak_window.findChildren(OutputDialog)[-1]._send.click()
    assert list(session.datasets) == [2, 3, 4, 6] and session.entry(6).source.parent_id == 1
    window.close()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert not window.isVisible() and not wiring._windows

    single = write_samples_file(tmp_path / 'single.csv', ['V(V)'], {'S0': [[1.0], [2.0]]})
    wiring.open_peaks(session.load(single, 2))
    [error] = open_dialogs(window, ErrorDialog) or window.findChildren(ErrorDialog)
    error.close()
    assert not wiring._windows
