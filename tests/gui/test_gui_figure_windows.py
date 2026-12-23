"""验证绘图子窗口的状态、名额和画布生命周期。

通过离屏 Qt 验证 Matplotlib 与 Plotly 窗口，检查显示、隐藏、关闭和再次打开后的状态。
"""

import io
import os
import re
import struct
import tempfile
import time
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
# 离屏 WebEngine 测试需要使用软件渲染，以免 Chromium 尝试使用 GPU 时挂起。
os.environ.setdefault('QTWEBENGINE_CHROMIUM_FLAGS', '--disable-gpu')

import pytest

pytest.importorskip('PySide6')
from plotlib.backends.plotly_backend import PlotlyPages  # noqa: E402
from plotlib_gui.app import create_application  # noqa: E402
from plotlib_gui.figure_windows import FigureWindows  # noqa: E402
from plotlib_gui.web_pages import page_server  # noqa: E402

import matplotlib.pyplot as plt  # noqa: E402
import plotly.graph_objects as go  # noqa: E402
from matplotlib.backends.backend_qt import NavigationToolbar2QT  # noqa: E402
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg  # noqa: E402
from PySide6.QtWebEngineWidgets import QWebEngineView  # noqa: E402
from PySide6.QtCore import QEvent, QEventLoop, QSize, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QResizeEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QMdiArea, QPushButton, QWidget  # noqa: E402


@pytest.fixture
def area():
    app = create_application(['test'])
    mdi = QMdiArea()
    mdi.resize(900, 700)
    mdi.show()
    yield mdi
    mdi.closeAllSubWindows()
    mdi.deleteLater()
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete)     # 同 test_gui_wiring 的 app 夹具
    app.processEvents()
    plt.close('all')


def plain_title(window):
    """窗口标题去掉批号徽标（``[B1] ``），只留图名。"""
    return re.sub(r'^\[B\d+\] ', '', window.windowTitle())


def live_windows(area):
    QApplication.processEvents()
    return {plain_title(window): window for window in area.subWindowList() if not window.isHidden()}


def menu_texts(window):
    """图窗右键菜单的各项文字（不含分隔线）。"""
    return [action.text() for action in window._context_menu().actions() if not action.isSeparator()]


def menu_action(window, text):
    return next(action for action in window._context_menu().actions() if action.text() == text)


def page_result(view, script, timeout=15):
    """在网页里反复执行脚本，直到结果为真或超时，返回最后一次结果。网页加载是异步的，只能等。"""
    results = []
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        loop = QEventLoop()
        view.page().runJavaScript(script, 0, lambda value: (results.append(value), loop.quit()))
        QTimer.singleShot(200, loop.quit)
        loop.exec()
        if results and results[-1]:
            break
    return results[-1] if results else None


def test_states_limit_and_active_window(area):
    """名额只算可见窗口、先进先出；隐藏让出名额、恢复重新排队；当前图窗跟着显示、隐藏和关闭走。"""
    figures = FigureWindows(area, limit=3)
    changes = []
    figures.changed.connect(lambda: changes.append(figures.states()))

    def show(name):
        figures.show((1, name), name, plt.figure())

    for name in 'abc':
        show(name)
    assert figures.states() == {(1, 'a'): 'visible', (1, 'b'): 'visible', (1, 'c'): 'visible'}
    assert figures.active() == (1, 'c')

    steps = [
        # (操作, 之后的状态, 之后的当前图窗；None 表示由 Qt 另选一个可见窗口或没有)
        (lambda: show('d'), {'b': 'visible', 'c': 'visible', 'd': 'visible'}, 'd'),             # 满了，最早的 a 被关
        (lambda: show('b'), {'b': 'visible', 'c': 'visible', 'd': 'visible'}, 'b'),             # 已可见：只激活，不重排
        (lambda: figures.hide((1, 'b')), {'b': 'hidden', 'c': 'visible', 'd': 'visible'}, None),
        (lambda: show('e'), {'b': 'hidden', 'c': 'visible', 'd': 'visible', 'e': 'visible'}, 'e'),  # 隐藏的不占名额
        (lambda: show('f'), {'b': 'hidden', 'd': 'visible', 'e': 'visible', 'f': 'visible'}, 'f'),
        (lambda: show('b'), {'b': 'visible', 'e': 'visible', 'f': 'visible'}, 'b'),             # 恢复后排到队尾，挤掉 d
        (lambda: live_windows(area)['b'].close(), {'e': 'visible', 'f': 'visible'}, None),      # 标题栏 ×：真正关闭
    ]
    for act, expected, active in steps:
        before = len(changes)
        act()
        assert figures.states() == {(1, name): state for name, state in expected.items()}
        if active is not None:
            assert figures.active() == (1, active)
        else:       # 隐藏、关掉的不再是当前图窗；Qt 可能自动激活另一个可见窗口
            assert figures.active() in [None, *((1, name) for name, state in expected.items() if state == 'visible')]
            assert figures.active() != (1, 'b')
        assert len(changes) > before                                  # 每一步都通知了目录刷新
        assert set(live_windows(area)) == {name for name, state in expected.items() if state == 'visible'}

    # 从目录重新打开最小化的窗口时，应还原并激活同一个图窗。
    window = live_windows(area)['e']
    window.showMinimized()
    show('e')
    assert not window.isMinimized() and figures.active() == (1, 'e')


def test_close_batch_closes_visible_and_hidden(area):
    """删批次前关掉这批的全部窗口，可见的、隐藏的都关，别的批次不动。"""
    figures = FigureWindows(area)
    for key in [(1, 'a'), (1, 'b'), (2, 'a')]:
        figures.show(key, str(key), plt.figure())
    figures.hide((1, 'b'))
    figures.close_batch(1)
    assert figures.states() == {(2, 'a'): 'visible'}
    QApplication.processEvents()
    assert [plain_title(window) for window in area.subWindowList()] == [str((2, 'a'))]


def test_window_content_follows_backend(area):
    """matplotlib：图挂到 Qt 画布上并配工具条。Plotly：页面从内存经 plotlib:// 加载（含共用的 plotly.js），不写磁盘；关窗释放这一页。"""
    leftovers = set(Path(tempfile.gettempdir()).glob('plotlib-gui-*'))
    figures = FigureWindows(area)
    mpl = plt.figure()
    figures.show((1, 'main'), 'mpl', mpl)
    window = live_windows(area)['mpl']
    canvas = window.findChild(FigureCanvasQTAgg)
    assert canvas is not None and canvas.figure is mpl and mpl.canvas is canvas
    assert window.findChild(NavigationToolbar2QT) is not None

    pages = []
    for batch_id, traces in ((2, 1), (3, 2)):          # 两批曲线数不同，区分各自加载的是不是自己那一页
        plotly = go.Figure([go.Scatter(x=[0, 1], y=[i, i + 1]) for i in range(traces)], layout={'width': 640, 'height': 480})
        figures.show((batch_id, None), f'plotly {batch_id}', plotly)
        view = live_windows(area)[f'plotly {batch_id}'].findChild(QWebEngineView)
        page = view.page().requestedUrl()                   # load 是异步的，url() 此时可能还是空的
        assert page.scheme() == 'plotlib' and page in page_server()
        # plotly.js 也从内存交出：Plotly 加载了，图里画出了这一批的曲线
        script = "typeof Plotly === 'undefined' ? 0 : document.querySelectorAll('.scatterlayer .trace').length"
        assert page_result(view, script) == traces, batch_id
        pages.append(page)

    # 「全部页」：单页翻页的结果加载成翻页网页，只先画第一页，翻页条写着页名和页码；窗口按第一页的尺寸开
    paged = PlotlyPages(keys=(0, 1), labels=('S0', 'S1'), mode='single', figures=(
        go.Figure(go.Scatter(x=[0, 1], y=[0, 1]), layout={'width': 400, 'height': 300}),
        go.Figure(go.Scatter(x=[0, 1], y=[1, 0]), layout={'width': 800, 'height': 500})))
    figures.show((4, None), 'pages', paged)
    window = live_windows(area)['pages']
    script = ("typeof Plotly === 'undefined' ? '' : document.querySelectorAll('#fit-plot .plot-container').length"
              " + '|' + document.getElementById('pager-label').textContent")
    assert page_result(window.findChild(QWebEngineView), script) == '1|S0'
    assert window.width() <= 400 + 50                    # 按第一页（400 宽）开窗，不是第二页的 800
    assert set(Path(tempfile.gettempdir()).glob('plotlib-gui-*')) == leftovers     # 没有在磁盘上留临时文件夹

    figures.close_batch(2)
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert pages[0] not in page_server() and pages[1] in page_server()


class RecordingView(QWidget):
    """网页视图的替身：不启动 Chromium 的普通控件，只记下收到的尺寸变化。"""

    def __init__(self, title):
        super().__init__()
        self.title = title
        self.resizes = 0

    def resizeEvent(self, event):
        self.resizes += 1
        super().resizeEvent(event)


def test_plotly_views_refresh_after_top_level_state_change(area, monkeypatch):
    """主窗口切换状态后，可见的 Plotly 窗口都把尺寸改一下再改回；隐藏的、最小化的网页视图不受影响，尺寸最后不变。
    主窗口变成最小化时不改（那时改尺寸会让恢复时先白一下）。

    Windows 上主窗口切换状态后，网页画面有时没被重新送上屏幕，绘图区整块发黑（GUI 计划第 7 节第 14 条）。
    视图尺寸一变画面就会重新生成；黑屏本身离屏复现不了，这里只保证尺寸确实变过、又回到原样。
    网页视图换成替身：要测的是图窗管理的逻辑；离屏平台上改过顶层窗口状态、再销毁真实网页视图，Chromium 会间歇让进程中止
    （真实 Windows 平台反复验证不会）。真实网页的加载见 test_window_content_follows_backend。
    """
    monkeypatch.setattr(FigureWindows, '_web_view', lambda self, window_id, title, figure, initial_page=None: RecordingView(title))
    figures = FigureWindows(area)
    titles = ['first', 'second', 'hidden', 'minimized']
    for batch_id, title in enumerate(titles, start=1):
        figures.show((batch_id, None), title, go.Figure(layout={'width': 320, 'height': 240}))
    figures.hide((3, None))
    figures.show((5, 'main'), 'mpl', plt.figure())
    QApplication.processEvents()
    next(window for window in area.subWindowList() if plain_title(window) == 'minimized').showMinimized()
    QApplication.processEvents()
    views = {view.title: view for view in area.findChildren(RecordingView)}
    sizes = {title: view.size() for title, view in views.items()}
    still = {title: views[title].resizes for title in ('hidden', 'minimized')}

    top = area.window()
    states = [Qt.WindowState.WindowMaximized, Qt.WindowState.WindowNoState,
              Qt.WindowState.WindowMinimized, Qt.WindowState.WindowNoState]
    for state in states:
        before = {title: view.resizes for title, view in views.items()}
        top.setWindowState(state)
        loop = QEventLoop()
        QTimer.singleShot(800, loop.quit)       # 等延迟的那一次也走完
        loop.exec()
        if state == Qt.WindowState.WindowMinimized:
            assert {title: view.resizes for title, view in views.items()} == before
        else:
            assert views['first'].resizes > before['first'] and views['second'].resizes > before['second'], state
        assert {title: view.size() for title, view in views.items()} == sizes, state
    assert {title: views[title].resizes for title in still} == still


def test_matplotlib_window_scales_figure_without_resizing_it(area):
    """窗口大小变化时图按比例缩放显示：英寸不变、dpi 跟着画布宽度走、画布保持图的长宽比；关窗后 dpi 还原。"""
    figures = FigureWindows(area)
    fig, ax = plt.subplots(figsize=(8, 6), dpi=100)
    ax.plot([0, 1], [0, 1])
    ax.set_xlabel("E(kV/cm)", fontsize=22)
    figures.show((1, 'main'), 'scaled', fig)
    window = live_windows(area)['scaled']
    canvas = window.findChild(FigureCanvasQTAgg)

    label_fractions = []
    for size in [(900, 760), (500, 400), (300, 600), (1200, 500)]:
        window.resize(*size)
        QApplication.processEvents()
        assert tuple(fig.get_size_inches()) == (8.0, 6.0), size
        assert abs(canvas.width() / canvas.height() - 4 / 3) < 0.01, size
        assert fig.dpi == pytest.approx(canvas.width() / 8 * canvas.device_pixel_ratio), size
        original_dpi = getattr(fig, '_original_dpi')      # matplotlib 处理高分屏倍率时用的内部属性
        assert original_dpi * canvas.device_pixel_ratio == pytest.approx(fig.dpi), size   # 换屏时不被重置
        canvas.draw()
        label = ax.xaxis.label.get_window_extent(canvas.get_renderer())
        label_fractions.append(label.width / fig.bbox.width)
    # 文字随图等比缩放：轴标题占图宽的比例在各尺寸下相同（取宽度，受像素取整影响小；小 dpi 下字形取整，留 10%）
    assert label_fractions == pytest.approx([label_fractions[0]] * len(label_fractions), rel=0.1)

    # 零宽时跳过尺寸换算，恢复后 DPI 继续随画布宽度变化。
    canvas.resizeEvent(QResizeEvent(QSize(0, canvas.height()), canvas.size()))
    window.resize(700, 560)
    QApplication.processEvents()
    assert fig.dpi == pytest.approx(canvas.width() / 8 * canvas.device_pixel_ratio)

    window.close()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)      # 让 Qt 真正销毁窗口和画布
    assert fig.dpi == 100 and tuple(fig.get_size_inches()) == (8.0, 6.0)
    # Qt 销毁子窗口后，批次仍可将同一个 Figure 保存为原来的 800 × 600 像素。
    buffer = io.BytesIO()
    fig.savefig(buffer, format='png')
    assert struct.unpack('>II', buffer.getvalue()[16:24]) == (800, 600)


def test_windows_relay_edits_and_swap_content(area, monkeypatch, eis_dataset):
    """
    图窗转发编辑请求，并原位替换渲染内容：
    - 图窗右键的「编辑单图」、Matplotlib 画布上双击，都发出 ``edit_requested(键)`` （双击的范围见下一条测试）；
    - ``update`` 原位换上新图和标题，旧画布把图还给独立画布（图仍能保存）；不在的键什么也不做；
    - 「全部页」窗口用选页的说法，能显示累积合成已过时的提示，并转发「打开独立页」的请求。
    网页视图换成替身（见上一条测试的说明）。
    """
    from matplotlib.backend_bases import MouseButton, MouseEvent

    from plotlib import DataPlotter
    from plotlib_gui.i18n import ui_text
    from plotlib_gui.panels.figure_window import FigureWindow

    monkeypatch.setattr(FigureWindows, '_web_view', lambda self, window_id, title, figure, initial_page=None: RecordingView(title))
    figures = FigureWindows(area)
    edits, pages = [], []
    figures.edit_requested.connect(edits.append)
    figures.open_page_requested.connect(pages.append)

    first, second = plt.figure(), plt.figure()
    first.add_subplot()
    second.add_subplot()
    figures.show((1, 0), 'A', first)
    window = live_windows(area)['A']
    menu_action(window, ui_text('edit.figure')).trigger()                   # 图窗右键「编辑单图」
    canvas = window.findChild(FigureCanvasQTAgg)
    assert canvas is not None
    x, y = first.axes[0].transAxes.transform((0.5, 0.5))
    event = MouseEvent('button_press_event', canvas, x, y, button=MouseButton.LEFT, dblclick=True)
    canvas.callbacks.process('button_press_event', event)
    assert edits == [(1, 0), (1, 0)]

    figures.update((1, 0), 'B', second)
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert window.windowTitle() == '[B1] B'                                # 换图后批号还在
    assert [found.figure for found in window.findChildren(FigureCanvasQTAgg)] == [second]
    assert not isinstance(first.canvas, FigureCanvasQTAgg)                  # 旧图换回独立画布
    first.savefig(io.BytesIO(), format='png')
    figures.update((9, 0), 'C', first)
    assert set(figures.states()) == {(1, 0)}

    stacked = DataPlotter(eis_dataset, backend='plotly').plot(by='sample').add_page_slider('cumulative')
    figures.show((2, None), 'pages', stacked)
    pages_window = live_windows(area)['pages']
    assert isinstance(pages_window, FigureWindow)
    assert menu_texts(pages_window)[0] == ui_text('edit.choose_page')
    figures.set_page_mismatch((2, None), {'pages': [1], 'fields': ['figsize']})
    open_page = next(button for button in pages_window.findChildren(QPushButton)
                     if button.text() == ui_text('edit.open_page'))
    assert open_page.isVisible()
    open_page.click()
    assert pages == [(2, None)]
    figures.set_page_mismatch((2, None), None)
    assert not open_page.isVisible()


def test_matplotlib_double_click_anywhere_requests_edit(area):
    """
    Matplotlib 图窗里左键双击都请求编辑：画布上坐标轴里、坐标轴外，以及画布两侧的留白；
    右键双击不算；工具条开着平移或缩放时不算（那时的点击是在操作坐标轴）。
    """
    from matplotlib.backend_bases import MouseButton, MouseEvent
    from PySide6.QtCore import QPoint
    from PySide6.QtTest import QTest

    from plotlib_gui.figure_windows import AspectHost

    figures = FigureWindows(area)
    edits = []
    figures.edit_requested.connect(edits.append)
    figure = plt.figure(figsize=(4, 3))
    figure.add_subplot()
    figures.show((1, 0), 'A', figure)
    window = live_windows(area)['A']
    window.resize(800, 300)                         # 比图宽得多：画布左右留白
    QApplication.processEvents()
    canvas, host = window.findChild(FigureCanvasQTAgg), window.findChild(AspectHost)
    toolbar = window.findChild(NavigationToolbar2QT)
    assert canvas is not None and host is not None and toolbar is not None
    margin = QPoint(2, host.height() // 2)
    assert not canvas.geometry().contains(margin)
    inside = figure.axes[0].transAxes.transform((0.5, 0.5))

    def double_click(where, button):
        if where == 'margin':
            QTest.mouseDClick(host, Qt.MouseButton.LeftButton if button == MouseButton.LEFT else Qt.MouseButton.RightButton,
                              Qt.KeyboardModifier.NoModifier, margin)
        else:
            point = inside if where == 'axes' else (1, 1)
            canvas.callbacks.process('button_press_event',
                                     MouseEvent('button_press_event', canvas, *point, button=button, dblclick=True))

    expected = []
    for pan in (False, True):
        if pan:
            toolbar.pan()                           # 打开平移工具
        for where in ('axes', 'outside', 'margin'):
            for button in (MouseButton.LEFT, MouseButton.RIGHT):
                double_click(where, button)
                if not pan and button == MouseButton.LEFT:
                    expected.append((1, 0))
                assert edits == expected, (pan, where, button)
    toolbar.pan()


def test_bulk_window_actions_notify_once(area):
    """
    整批打开、隐藏、关闭窗口：做完全部窗口动作只通知一次；不在的键跳过，空列表不通知。
    整批打开时，已经可见的目标先排到队尾，名额不够时先挤掉本次以外最早的窗口，本次的目标都留下；
    做完后激活本次的第一个目标。删批次前的 close_batch 也只通知一次。
    """
    figures = FigureWindows(area, limit=3)
    changes = []
    figures.changed.connect(lambda: changes.append(figures.states()))

    def item(name, batch=1):
        return (batch, name), name, plt.figure()

    for name in 'abc':
        figures.show(*item(name))
    steps = [
        (lambda: figures.show_many([item('a'), item('d'), item('e')]), {'a': 'visible', 'd': 'visible', 'e': 'visible'}),
        (lambda: figures.hide_many([(1, 'a'), (1, 'd'), (1, 'zz')]), {'a': 'hidden', 'd': 'hidden', 'e': 'visible'}),
        (lambda: figures.close_many([(1, 'a'), (1, 'e')]), {'d': 'hidden'}),
    ]
    for act, expected in steps:
        before = len(changes)
        act()
        assert figures.states() == {(1, name): state for name, state in expected.items()}
        assert len(changes) == before + 1
        if act is steps[0][0]:
            assert figures.active() == (1, 'a')

    figures.show_many([item('f', 2), item('g', 2)])
    before = len(changes)
    figures.close_batch(1)
    assert figures.states() == {(2, 'f'): 'visible', (2, 'g'): 'visible'} and len(changes) == before + 1
    for nothing in (lambda: figures.show_many([]), lambda: figures.hide_many([]), lambda: figures.close_many([])):
        nothing()
    assert len(changes) == before + 1


def test_window_badge_default_size_and_menu_actions(area):
    """
    图窗的 C3 接线：
    - 批号徽标按窗口所属批次给（``[B3] 图名``），原位换图后还在；
    - 建窗后记下默认尺寸：放大后「还原大小」回到打开时的尺寸；
    - 接线给的「定位编辑」大类交到窗口上，选一项时转发 ``edit_section_requested(键, 大类)``；
    - 右键「隐藏窗口」由图窗管理自己隐藏；「导出图形」转发 ``export_requested(键)``。
    """
    from plotlib_gui.i18n import ui_text

    figures = FigureWindows(area)
    sections = []
    figures.edit_section_requested.connect(lambda key, section: sections.append((key, section)))
    figures.show((3, 0), 'A', plt.figure(figsize=(4, 3)))
    window = live_windows(area)['A']
    assert window.windowTitle() == f"[{ui_text('figure.batch_tag', id=3)}] A"

    opened = window.size()
    window.zoom_by(1.5)
    assert window.size() != opened
    window.reset_size()
    assert window.size() == opened

    figures.set_edit_sections((3, 0), ('page', 'axes'))
    assert window._edit_sections == ('page', 'axes')
    window.edit_section_requested.emit(window._window_id, 'axes')     # 右键「定位编辑 ▸ 坐标轴」（菜单本身归面板测试）
    assert sections == [((3, 0), 'axes')]
    exported = []
    figures.export_requested.connect(exported.append)
    menu_action(window, ui_text('result.export_figure')).trigger()
    assert exported == [(3, 0)]
    menu_action(window, ui_text('result.hide_window')).trigger()
    assert figures.states() == {(3, 0): 'hidden'}

    figures.update((3, 0), 'B', plt.figure())
    assert window.windowTitle() == f"[{ui_text('figure.batch_tag', id=3)}] B"


def test_update_follows_page_kind_and_initial_page(area, monkeypatch, eis_dataset):
    """
    原位换图后，按钮文字随单图和翻页视图切换。
    网页视图替身记录初始页键，核对有效页键透传以及单图和失效页键的缺省行为。
    """
    from plotlib import DataPlotter
    from plotlib_gui.i18n import ui_text

    received = []

    def record(self, window_id, title, figure, initial_page=None):
        received.append(initial_page)
        return RecordingView(title)

    monkeypatch.setattr(FigureWindows, '_web_view', record)
    figures = FigureWindows(area)
    plotter = DataPlotter(eis_dataset, backend='plotly')
    single = plotter.plot()['main'].fig
    pages = plotter.plot(by='sample').add_page_slider()
    figures.show((1, None), 'all', single)
    window = live_windows(area)['all']

    def edit_label():
        return menu_texts(window)[0]

    assert edit_label() == ui_text('edit.figure')
    figures.update((1, None), 'all', pages, initial_page=2)
    assert edit_label() == ui_text('edit.choose_page')
    figures.update((1, None), 'all', single, initial_page=2)
    assert edit_label() == ui_text('edit.figure')
    figures.update((1, None), 'all', pages, initial_page=9)
    assert received == [None, 2, None, None]
