"""通过离屏 Qt 事件验证寻峰窗口的编辑、拟合、输出和关闭流程。

拖动检查以分析文档为准，分别验证全局 X 范围、单峰积分范围和不修改数据的视野缩放。"""

import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import numpy as np
import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QTWEBENGINE_CHROMIUM_FLAGS', '--disable-gpu')
pytest.importorskip('PySide6')

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QSize, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QLineEdit, QMenu, QWidget

import plotlib_peaks
from plotlib import Dataloader, DataSet
from plotlib_gui.app import create_application
from plotlib_peaks.panels import OutputDialog, error_text
from plotlib_peaks.results import Result
from plotlib_peaks.texts import text
from plotlib_peaks.window import _place_frame, PeakWindow

LEFT, RIGHT, NONE = Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier
T = np.linspace(0, 100, 501)


def bump(center: float, height: float, sigma: float) -> np.ndarray:
    return height * np.exp(-(T - center) ** 2 / (2 * sigma ** 2))


def dataset() -> DataSet:
    """4 号有峰和肩峰，6 号有两个峰，8 号没有数据。"""
    curves = [bump(40, 4, 3) + bump(47, 1.6, 3) + 0.5, bump(42, 3, 3) + bump(70, 2, 4) + 0.5, np.full(T.size, np.nan)]
    data = DataSet()
    data.data = np.column_stack([column for y in curves for column in (T, y)])
    data.names, data.units = [name for name in 'ABC' for _ in range(2)], ['t (s)', 'V'] * 3
    data.sample_idx, data.father_idx, data.initial_idx = [4, 4, 6, 6, 8, 8], [None] * 6, [None] * 6     # type: ignore[assignment]
    return data.update_attributes()


@pytest.fixture
def window() -> Iterator[PeakWindow]:
    create_application(['test'])
    window = PeakWindow(dataset(), 'demo', hosted=True)
    window.show()
    QApplication.processEvents()
    yield window
    if _alive(window):
        if window.document is not None:
            window.document.mark_exported()
        window.close()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _alive(widget: object) -> bool:
    import shiboken6
    return shiboken6.isValid(widget)


def wait(ready: Callable[[], bool], seconds: float = 20) -> None:
    stop = time.perf_counter() + seconds
    while not ready() and time.perf_counter() < stop:
        QApplication.processEvents()
        time.sleep(0.002)               # QTest.qWait 等待时不放开解释器锁，后台的拟合会慢上百倍
    assert ready()


def fit(window: PeakWindow, call: Callable[[], object]) -> None:
    call()
    wait(lambda: window._thread is None)


def spot(window: PeakWindow, x: float, y: float, up: int = 0) -> QPoint:
    """数据坐标在画布上的位置，再往上 *up* 个像素。"""
    canvas = window.canvas
    across, high = canvas._pixels(x, y)
    ratio = canvas.devicePixelRatioF()
    return QPoint(round(across / ratio), round(canvas.height() - high / ratio) - up)


def drag(window: PeakWindow, start: QPoint, stop: QPoint) -> None:
    canvas = window.canvas
    QTest.mousePress(canvas, LEFT, NONE, start)
    for step in (1, 2, 3):
        QTest.mouseMove(canvas, start + (stop - start) * (step / 3))
        QApplication.processEvents()
    QTest.mouseRelease(canvas, LEFT, NONE, stop)
    QApplication.processEvents()


def peaks(window: PeakWindow) -> dict[int, float]:
    assert window.document is not None and window.sample is not None
    return {peak.number: round(peak.x, 1) for peak in window.document.state(window.sample).peaks}


def test_mouse_and_keyboard_edit_peaks(window: PeakWindow):
    """双击加峰、点空心三角采用、拖峰和范围、Delete 删除、方向键换样品和峰；一次拖动只算一步。"""
    canvas, document = window.canvas, window.document
    assert document is not None and peaks(window) == {1: 40.2}
    (x, y, _), = canvas._scene.maybe                                                # type: ignore[union-attr]
    QTest.mouseClick(canvas, LEFT, NONE, spot(window, x, y, 12))
    assert list(peaks(window)) == [1, 2] and abs(peaks(window)[2] - 47) < 1.5 and window._picked == [2]
    QTest.mouseDClick(canvas, LEFT, NONE, spot(window, 80, 2))
    assert abs(peaks(window)[3] - 80) < 0.6
    QTest.keyClick(canvas, Qt.Key.Key_Delete)
    assert list(peaks(window)) == [1, 2]
    QTest.mouseDClick(canvas, LEFT, Qt.KeyboardModifier.ShiftModifier, spot(window, 38, 2))     # 不吸附到 40 的峰顶
    assert abs(peaks(window)[1] - 38) < 0.4
    window._actions['undo'].trigger()

    QTest.mouseClick(canvas, LEFT, NONE, spot(window, 40, 4.5, 10))
    assert window._picked == [1] and window.table.selected() == [1]
    steps = len(document._undo)
    left = document.measured(4)[1].left
    drag(window, spot(window, left, 2), spot(window, 33, 2))
    span = document.state(4).peaks[0].span
    assert span is not None and span[0] == pytest.approx(33, abs=0.3) and len(document._undo) == steps + 1
    drag(window, spot(window, 40, 4.5, 10), spot(window, 38, 4.5, 10))
    assert peaks(window)[1] == pytest.approx(38, abs=0.3) and len(document._undo) == steps + 2
    window._actions['undo'].trigger()
    assert peaks(window)[1] == 40.2

    QTest.keyClick(canvas, Qt.Key.Key_Down)
    assert window.sample == 6 and peaks(window) == {1: 42.0, 2: 70.0} and window._samples.currentData() == 6
    QTest.keyClick(canvas, Qt.Key.Key_Right)
    assert window._picked == [2]
    QTest.keyClick(canvas, Qt.Key.Key_Down)
    assert window.sample == 8 and not window._note.isHidden() and not window._actions['fit'].isEnabled()
    QTest.keyClick(canvas, Qt.Key.Key_Down)
    assert window.sample == 8 and not window._actions['next'].isEnabled()


def test_zoom_and_use_the_view_as_range(window: PeakWindow):
    """横向拖动放大，滚轮继续缩放，「用当前视野」变成分析范围，Home 回全图；换样品保留放大的范围。"""
    canvas, document = window.canvas, window.document
    assert document is not None and not window.panel._use_view.isEnabled()
    drag(window, spot(window, 55, 2), spot(window, 90, 2))
    assert canvas.view == pytest.approx((55, 90), abs=0.5)
    window.show_sample(6)
    assert canvas.view == pytest.approx((55, 90), abs=0.5)
    place = QPointF(spot(window, 72, 1))
    QApplication.sendEvent(canvas, QWheelEvent(place, canvas.mapToGlobal(place), QPoint(), QPoint(0, 120),
                                               Qt.MouseButton.NoButton, NONE, Qt.ScrollPhase.NoScrollPhase, False))
    view = canvas.view
    assert view is not None and 55 < view[0] < 60 and 85 < view[1] < 90
    wait(window.panel._use_view.isEnabled)
    window.panel._use_view.click()
    assert document.settings.span == view and canvas.view is None and peaks(window) == {1: 70.0}
    window.panel._clear_span.click()
    assert document.settings.span == (None, None) and len(peaks(window)) == 2
    drag(window, spot(window, 55, 2), spot(window, 90, 2))
    QTest.keyClick(canvas, Qt.Key.Key_Home)
    assert canvas.view is None


def test_fit_edit_and_overview(window: PeakWindow):
    """拟合后能拖宽度、在表里改数值、固定参数和换峰形，改过就提示重新拟合；全部样品表列出结果和失败的原因。"""
    document = window.document
    assert document is not None
    window._modes['fit'].click()
    window.panel._shoulders.setChecked(True)
    assert document.settings.mode == 'fit' and len(peaks(window)) == 2
    window._tables.setCurrentWidget(window.overview)
    fit(window, window.fit_all)
    assert window.status.property('level') == 'error' and '8' not in window.status._message.text()      # 8 号没有数据
    wait(lambda: not window._overview_queue)
    table = window.overview.table
    rows = [[str(table.model().index(row, column).data()) for column in range(table.columnCount())] for row in range(3)]
    assert [row[:3] for row in rows] == [['4', 'A', '2'], ['6', 'B', '2'], ['8', 'C', '—']]
    assert rows[0][3].startswith('1.0000') and [float(word) for word in rows[1][4:6]] == [42, 70]
    table.selectRow(1)
    assert window.sample == 6
    window.show_sample(4)

    model = document.state(4).peaks[0].model
    assert model is not None and model.values['width'] == pytest.approx(3 * 2.3548, rel=1e-3)
    window.pick([1])
    left, right, level = window.canvas._scene.marks[0].handles                      # type: ignore[union-attr, misc]
    drag(window, spot(window, right, level), spot(window, right + 2, level))
    model = document.state(4).peaks[0].model
    assert model is not None and model.values['width'] == pytest.approx(3 * 2.3548 + 4, abs=0.6)
    assert document.state(4).quality is None and window.canvas._scene.settled is False                  # type: ignore[union-attr]

    document.set_shape(4, [1], 'asymmetric')        # 不对称的峰：从哪一侧拖，宽度都按比例变
    document.set_value(4, 1, 'skew', 0.5)
    window._refresh()
    left, right, level = window.canvas._scene.marks[0].handles                      # type: ignore[union-attr, misc]
    before = document.values(4)[1]['width']
    window._drag_width(1, right)
    window._drag_width(1, left)
    window._end_drag()
    assert document.values(4)[1]['width'] == pytest.approx(before, rel=0.02)

    top = window.canvas._scene.marks[0]                                              # type: ignore[union-attr]
    drag(window, spot(window, top.x, top.top, 10), spot(window, top.x, 2.5, 10))
    model = document.state(4).peaks[0].model        # 拖到 2.5，减去背景的 0.5 才是峰高
    assert model is not None and model.values['height'] == pytest.approx(2, abs=0.1)

    window._tables.setCurrentIndex(0)
    item = window.table.item(0, 3)                  # 峰高
    assert item is not None
    window.table.editItem(item)
    editor = window.table.findChild(QLineEdit)
    assert editor is not None
    editor.selectAll()
    QTest.keyClicks(editor, '3.5')
    QTest.keyClick(editor, Qt.Key.Key_Return)
    QApplication.processEvents()
    model = document.state(4).peaks[0].model
    assert model is not None and model.values['height'] == 3.5

    menu = QMenu()
    window._fill_peak_menu(menu, 1, 'width')
    shapes, holds = menu.findChildren(QMenu)
    next(action for action in shapes.actions() if 'Voigt' in action.text()).trigger()
    holds.actions()[0].trigger()
    model = document.state(4).peaks[0].model
    assert model is not None and model.shape == 'pseudo_voigt' and model.fixed == {'position'}
    fit(window, lambda: window.fit([4]))
    assert document.state(4).quality is not None and window.canvas._scene.settled                       # type: ignore[union-attr]
    window.table.value_edited.emit(1, 'height', 'x')
    assert window.status.property('level') == 'error' and document.state(4).quality is not None


def test_typed_values_and_few_points(window: PeakWindow):
    """表格里填 nan、inf、超大峰号只提示，不改动；键入的最小高度一次算一步；点太少时说明容易多找。"""
    document = window.document
    assert document is not None
    before = document.state(4)
    for name, words in (('position', 'nan'), ('position', 'inf'), ('position', '500'), ('number', 'nan'), ('number', '1e400'),
                        ('number', '300000')):
        window.status.show_message('')
        window._edit_value(1, name, words)
        assert document.state(4) is before and window.status._message.toolTip(), (name, words)
    for value in (5.0, 9.0):
        window.panel._height.set_number(value)
        window.panel._height_edited()
    window.undo()
    assert document.settings.height == 5

    few = DataSet()
    few.data = np.column_stack([T[::25], bump(40, 4, 8)[::25]])
    few.names, few.units, few.sample_idx = ['A', 'A'], ['t (s)', 'V'], [0, 0]
    few.father_idx, few.initial_idx = [-1, -1], [-1, -1]
    window.set_dataset(few.update_attributes(), 'few')
    assert '21' in window._note.text() and window._note.isVisible()


def test_anchor_points_on_the_plot(window: PeakWindow):
    """手动基线：单击加点，拖动移点，右键删点；这时双击不会加峰。"""
    document = window.document
    assert document is not None
    window.panel._baselines['measure'].set_value('anchors')
    window.panel.anchor_button.setChecked(True)
    assert len(document.anchors(4)) == 2
    QTest.mouseClick(window.canvas, LEFT, NONE, spot(window, 60, 1))
    assert [round(x) for x, _ in document.anchors(4)] == [0, 60, 100]
    drag(window, spot(window, *document.anchors(4)[1]), spot(window, 65, 1.5))
    assert document.anchors(4)[1] == pytest.approx((65, 1.5), abs=0.2)
    QTest.mousePress(window.canvas, RIGHT, NONE, spot(window, *document.anchors(4)[1]))
    assert len(document.anchors(4)) == 2 and peaks(window) == {1: 40.2}
    window.panel._baselines['measure'].set_value('feet')
    assert not window.panel.anchor_button.isChecked()


def test_results_go_to_host_or_files(window: PeakWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """勾选的结果逐个发给主程序；存成的文件能读回；没有输出过的修改在关窗时要问。"""
    got: list[Result] = []
    asked: list[str] = []
    window.dataset_ready.connect(got.append)
    monkeypatch.setattr(window, '_ask', lambda key, details='': asked.append(key) or False)
    assert window.document is not None
    window.show_sample(6)
    window.table.value_edited.emit(1, 'number', '5')
    assert peaks(window) == {5: 42.0, 2: 70.0}
    assert not window.close() and asked == ['window.discard']
    window.open_output()
    dialog = window.findChild(OutputDialog)
    assert dialog is not None and dialog.kinds() == ['peaks']
    for check in dialog._kinds.values():
        check.setChecked(True)
    dialog._send.click()
    assert [(item.kind, item.dataset.num_samples, item.same_samples) for item in got] == [
        ('peaks', 2, True), ('summary', 3, False), ('curves', 2, True)] and all('demo' in item.name for item in got)
    assert not window.document.unsaved

    monkeypatch.setattr(QFileDialog, 'getExistingDirectory', lambda *args: str(tmp_path))
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    window.open_output()
    dialog = window.findChild(OutputDialog)
    assert dialog is not None
    dialog._save.click()
    path, = tmp_path.iterdir()
    again = Dataloader(columns_per_sample=8).load_data(path)
    np.testing.assert_allclose(again.data, got[0].dataset.data)
    asked.clear()
    window.open_output()
    window.findChildren(OutputDialog)[-1]._save.click()
    assert asked == ['output.overwrite']


def test_window_opens_inside_the_screen():
    """窗口连标题栏都留在参考窗口那块屏幕里：副屏、负坐标、参考窗口靠边都一样，放不下就缩小，几个窗口互相错开。"""
    size = QSize(1320, 890)
    left, right, small = QRect(-1707, -200, 1707, 920), QRect(2560, 0, 1707, 920), QRect(0, 0, 1280, 680)
    assert _place_frame(right, size, right.center()).getRect() == (2754, 15, 1320, 890)
    for area in (left, right, small):
        for center in (area.center(), area.topLeft(), area.bottomRight(), QPoint(-32000, -32000)):
            frame = _place_frame(area, size, center)
            assert area.contains(frame) and frame.size() == size.boundedTo(area.size())
    for center, expected in ((right.center(), [2754, 2782, 2810, 2838]), (right.bottomRight(), [2947, 2919, 2891, 2863])):
        corners: list[QPoint] = []                          # 靠右边时往左错
        for _ in expected:
            corners.append(_place_frame(right, size, center, corners).topLeft())
            assert right.contains(QRect(corners[-1], size))
        assert [corner.x() for corner in corners] == expected

    create_application(['test'])                            # 离屏的屏幕比窗口的最小尺寸还小
    reference = QWidget()
    reference.setGeometry(600, 500, 400, 400)
    reference.show()
    windows: list[PeakWindow] = []
    for near in (reference, None):
        window = PeakWindow(dataset(), 'demo')
        assert window.minimumWidth() > window.screen().availableGeometry().width()
        window.show_near(near, windows)
        QApplication.processEvents()
        assert window.isVisible() and window.screen().availableGeometry().contains(window.frameGeometry())
        windows.append(window)
    for widget in (*windows, reference):
        widget.close()
    reference.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_fit_can_stop_and_close_while_running():
    """拟合到一半停下，做完的照收；正在拟合时关窗不出错。"""
    create_application(['test'])
    window = PeakWindow(dataset(), 'demo')
    window.show()
    assert window.document is not None and 'open' in window._actions
    window.fit_all()
    assert not window.panel.isEnabled() and window._actions['stop'].isEnabled()
    assert not any(button.isEnabled() for button in window._modes.values())
    window.stop()
    wait(lambda: window._thread is None)
    assert window.panel.isEnabled() and all(button.isEnabled() for button in window._modes.values())
    window.fit([4])
    window.document.set_value(4, 1, 'width', 20.0)          # 拟合期间改过：结果不收，免得盖掉
    wait(lambda: window._thread is None)
    model = window.document.state(4).peaks[0].model
    assert model is not None and model.values['width'] == 20 and window.document.state(4).quality is None
    assert window.status._message.toolTip() == text('status.fit_skipped', done=0, left=1)               # 不能说成「完成」
    window.fit_all()
    old = window._thread
    assert old is not None
    old.failed[99] = ValueError()                           # 换数据：旧的拟合停下，结果和失败都不落到新数据上
    window.set_dataset(dataset(), 'next')
    fresh = window.document
    assert old.isFinished() and window._thread is None and fresh is not None
    window.fit([4])
    current = window._thread
    window._fit_finished(old)                               # 旧线程迟到的信号
    assert window._thread is current
    wait(lambda: window._thread is None)
    assert fresh.state(4).quality is not None and fresh.state(6).quality is None and not window._failures
    window.fit_all()
    fresh.mark_exported()
    assert window.close()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_program_starts_as_module_or_file():
    """用 ``-m`` 启动和直接运行 ``__main__.py`` 都行。"""
    file = Path(plotlib_peaks.__path__[0]) / '__main__.py'
    for start in (['-m', 'plotlib_peaks'], [str(file)]):
        run = subprocess.run([sys.executable, *start, '--help'], capture_output=True, encoding='utf-8', errors='replace', timeout=60)
        assert run.returncode == 0 and '--columns' in run.stdout, run.stderr


def test_both_languages_cover_every_text():
    """两种语言的键和占位符一致，按键排序；代码里写死的键都在。误差按有效数字书写。"""
    folder = Path(plotlib_peaks.__path__[0])
    zh, en = (json.loads((folder / 'messages' / f'{language}.json').read_text(encoding='utf-8')) for language in ('zh-CN', 'en'))
    assert list(zh) == sorted(zh) == list(en)
    for key in zh:
        assert set(re.findall(r'\{(\w+)\}', zh[key])) == set(re.findall(r'\{(\w+)\}', en[key])), key
    source = ''.join(path.read_text(encoding='utf-8') for path in folder.glob('*.py'))
    used = set(re.findall(r"(?:text|PeaksError|_report|_ask|_section)\(\s*'([a-z_]+\.[a-z_]+)'", source))
    assert used and not used - set(zh)
    for value, error, words in ((19915.2, 402.3, '19915 ± 402'), (1.5607, 0.0284, '1.561 ± 0.028'), (355030, 7705, '355030 ± 7705'),
                                (3.21e-9, 4.5e-11, '(3.210 ± 0.045)e-9'), (2.0, float('nan'), '2')):
        assert error_text(value, error) == words


def test_range_handles_use_full_curve_and_undo_once(window: PeakWindow):
    """全局边界可以收窄再拉回，不改另一端的不限状态；一次拖动只占一次撤销。"""
    doc = window.document
    assert doc is not None
    drag(window, spot(window, 0, 2), spot(window, 22, 2))
    left = doc.settings.span[0]
    assert left == pytest.approx(22, abs=0.4) and doc.settings.span[1] is None
    assert window.canvas.axes.get_xlim()[0] < 0
    drag(window, spot(window, 22, 2), spot(window, 8, 2))
    assert doc.settings.span[0] == pytest.approx(8, abs=0.5)
    window.undo()
    assert doc.settings.span == (left, None)
    drag(window, spot(window, 100, 2), spot(window, 80, 2))
    assert doc.settings.span == pytest.approx((left, 80), abs=0.5)


def test_settings_reset_and_mode_labels(window: PeakWindow):
    """测量与拟合切换恢复横轴刻度；恢复默认保留通道，撤销恢复原设置。"""
    doc = window.document
    assert doc is not None
    window._change('x', 'index')
    window._change('span', (10, 450))
    window._set_mode('fit')
    assert window.panel._find_section.isHidden()
    assert window.canvas.residual_axes.get_visible()
    assert not window.canvas.axes.get_xticklabels()
    previous = doc.settings
    window._defaults.click()
    assert doc.settings.x == 'index' and doc.settings.y == previous.y
    assert doc.settings.span == (None, None) and doc.settings.mode == 'measure'
    assert window.canvas.axes.get_xticklabels()
    window.undo()
    assert doc.settings == previous
    window._change('log_x', True)
    window._set_mode('measure')
    assert window.canvas.axes.get_xticklabels()
    window._change('measure_baseline', 'anchors')
    QApplication.processEvents()
    assert window.panel.anchor_button.height() == window.panel._reset_anchors.height()
    assert window.panel._anchor_row.x() == window.panel._span.x()
