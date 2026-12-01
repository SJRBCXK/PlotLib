"""图窗管理（figure_windows.py）：窗口三态、先进先出的名额、当前图窗，以及两种后端的窗口内容。offscreen 运行。"""

import io
import os
import struct

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest

pytest.importorskip('PySide6')
from plotlib_gui.figure_windows import FigureWindows  # noqa: E402  先于 QApplication 导入 QtWebEngine

import matplotlib.pyplot as plt  # noqa: E402
import plotly.graph_objects as go  # noqa: E402
from matplotlib.backends.backend_qt import NavigationToolbar2QT  # noqa: E402
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg  # noqa: E402
from PySide6.QtWebEngineWidgets import QWebEngineView  # noqa: E402
from PySide6.QtCore import QEvent, QSize  # noqa: E402
from PySide6.QtGui import QResizeEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QMdiArea  # noqa: E402


@pytest.fixture
def area():
    app = QApplication.instance() or QApplication([])
    mdi = QMdiArea()
    mdi.resize(900, 700)
    mdi.show()
    yield mdi
    mdi.closeAllSubWindows()
    mdi.deleteLater()
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete)     # 同 test_gui_wiring 的 app 夹具
    app.processEvents()
    plt.close('all')


def live_windows(area):
    QApplication.processEvents()
    return {window.windowTitle(): window for window in area.subWindowList() if not window.isHidden()}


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

    # 最小化的窗口从目录再打开：还原并成为当前图窗（审阅 II 的 G3）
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
    assert [window.windowTitle() for window in area.subWindowList()] == [str((2, 'a'))]


def test_window_content_follows_backend(area):
    """matplotlib：图挂到 Qt 画布上并配工具条。Plotly：页面写成临时文件加载，plotly.js 只写一份，关窗删页面。"""
    figures = FigureWindows(area)
    mpl = plt.figure()
    figures.show((1, 'main'), 'mpl', mpl)
    window = live_windows(area)['mpl']
    canvas = window.findChild(FigureCanvasQTAgg)
    assert canvas is not None and canvas.figure is mpl and mpl.canvas is canvas
    assert window.findChild(NavigationToolbar2QT) is not None

    pages = []
    for batch_id in (2, 3):
        plotly = go.Figure(go.Scatter(x=[0, 1], y=[1, 2]), layout={'width': 640, 'height': 480})
        figures.show((batch_id, None), f'plotly {batch_id}', plotly)
        view = live_windows(area)[f'plotly {batch_id}'].findChild(QWebEngineView)
        page = view.page().requestedUrl().toLocalFile()     # load 是异步的，url() 此时可能还是空的
        assert page.endswith('.html') and os.path.exists(page)
        pages.append(page)
    directory = os.path.dirname(pages[0])
    assert sorted(os.listdir(directory)) == sorted(['plotly.min.js', *map(os.path.basename, pages)])

    figures.close_batch(2)
    assert not os.path.exists(pages[0]) and os.path.exists(pages[1])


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

    # 画布被压成零宽：跳过这次换算，不除零；恢复正常尺寸后 dpi 照常跟着宽度（审阅 II 的 G2）
    canvas.resizeEvent(QResizeEvent(QSize(0, canvas.height()), canvas.size()))
    window.resize(700, 560)
    QApplication.processEvents()
    assert fig.dpi == pytest.approx(canvas.width() / 8 * canvas.device_pixel_ratio)

    window.close()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)      # 让 Qt 真正销毁窗口和画布
    assert fig.dpi == 100 and tuple(fig.get_size_inches()) == (8.0, 6.0)
    # 窗口没了，批次里的图仍能单独保存，尺寸是画好时的 800 × 600（第三方复核第 4 条）
    buffer = io.BytesIO()
    fig.savefig(buffer, format='png')
    assert struct.unpack('>II', buffer.getvalue()[16:24]) == (800, 600)
