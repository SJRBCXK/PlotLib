"""验证应用层：启动准备、应用的复用与配置、进程唯一的错误钩子、关主窗口后的释放。"""

import gc
import os
import subprocess
import sys
import weakref

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
# 离屏 WebEngine 测试需要使用软件渲染，以免 Chromium 尝试使用 GPU 时挂起。
os.environ.setdefault('QTWEBENGINE_CHROMIUM_FLAGS', '--disable-gpu')

import numpy as np
import pytest

pytest.importorskip('PySide6')
import shiboken6
from matplotlib.backends.backend_agg import FigureCanvasAgg
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication, QDialog

import plotlib
import plotlib_prep
from conftest import write_samples_file
from plotlib import DataPlotter, Layer
from plotlib_gui import app as app_module, i18n, web_pages
from plotlib_gui.app import create_application, install_error_hook, prepare_process
from plotlib_gui.main_window import MainWindow
from plotlib_gui.panels.feedback import ErrorDialog
from plotlib_gui.session import Session
from plotlib_gui.wiring import Wiring


@pytest.fixture
def app():
    application = create_application(['test'])
    yield application
    create_application()                                    # 语言改回默认
    for widget in QApplication.topLevelWidgets():
        if widget.parent() is None:                         # 对话框和菜单由父窗口销毁
            widget.close()
            widget.deleteLater()
    application.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    application.processEvents()


def test_fresh_process_starts_and_exits():
    """新进程里按正式入口启动：准备早于建应用，语言、样式都生效；关主窗口后正常退出，不打印警告。"""
    script = """
import sys
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from PySide6.QtWebEngineCore import QWebEngineUrlScheme
import matplotlib
matplotlib.use('svg')
from plotlib_gui import __main__, app as app_module
from plotlib_gui.i18n import ui_text

prepare = app_module.prepare_process
def checked():
    # 导入各模块不带副作用，准备只由这里做
    assert QApplication.instance() is None and matplotlib.get_backend() == 'svg'
    assert QWebEngineUrlScheme.schemeByName(b'plotlib').name().isEmpty()
    prepare()
    prepare()
    assert not QWebEngineUrlScheme.schemeByName(b'plotlib').name().isEmpty() and matplotlib.get_backend().lower() == 'agg'
app_module.prepare_process = checked

def close():
    [window] = [w for w in QApplication.topLevelWidgets() if type(w).__name__ == 'MainWindow']
    print(QApplication.style().objectName(), window.isVisible(), ui_text('workspace.exit'))
    window.close()
show = app_module.MainWindow.show
app_module.MainWindow.show = lambda self: (show(self), QTimer.singleShot(0, close))
sys.argv = ['plotlib-gui', '--language', 'en']
sys.exit(__main__.main())
"""
    done = subprocess.run([sys.executable, '-c', script], capture_output=True, text=True, encoding='utf-8', timeout=60)
    assert (done.returncode, done.stdout.split(), done.stderr) == (0, ['fusion', 'True', 'Exit'], '')


def test_application_is_reused_and_configured_once(app, monkeypatch):
    """再次调用返回同一个应用，只更新三处语言；别处建的、没配置过的应用补一次样式和字体。"""
    calls = []
    monkeypatch.setattr(app_module, 'configure_fonts', calls.append)
    assert create_application(language='en') is app and calls == []
    assert [module._language for module in (i18n, plotlib.i18n, plotlib_prep.i18n)] == ['en'] * 3
    app.setProperty(app_module._CONFIGURED, None)
    assert create_application() is app and create_application() is app
    assert calls == [app]
    assert [module._language for module in (i18n, plotlib.i18n, plotlib_prep.i18n)] == ['zh-CN'] * 3
    with pytest.raises(ValueError):
        create_application(language='fr')


def test_error_hook_is_single_and_follows_the_window(app, monkeypatch):
    """整个进程只有一个钩子：换主窗口后只在新窗口弹一次，原钩子只记一次；旧窗口能被回收，没有窗口时不再弹。"""
    seen = []
    monkeypatch.setattr(sys, 'excepthook', lambda *exc_info: seen.append(str(exc_info[1])))
    first, second = MainWindow(), MainWindow()
    install_error_hook(first)
    hook = sys.excepthook
    install_error_hook(second)
    assert sys.excepthook is hook
    hook(ValueError, ValueError('出错'), None)
    assert seen == ['出错']
    assert [len(window.findChildren(ErrorDialog)) for window in (first, second)] == [0, 1]
    gone = weakref.ref(second)
    second.close()
    second.deleteLater()
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    del second
    gc.collect()
    assert gone() is None
    hook(ValueError, ValueError('没有窗口'), None)
    assert seen == ['出错', '没有窗口'] and first.findChildren(ErrorDialog) == []


def test_closing_main_window_releases_figures_and_dialogs(app, tmp_path, monkeypatch):
    """关主窗口时关掉图窗和对话框：网页从内存释放，Matplotlib 图还原成独立画布、还能保存；同一进程可以再开窗口。"""
    monkeypatch.setattr(MainWindow, 'confirm_project_close', lambda self, name: 'discard')
    t = np.arange(4.)
    path = write_samples_file(tmp_path / 'a.csv', ['t(s)', 'V(V)'], {'A': np.column_stack([t, t]).tolist()})
    server = web_pages.page_server()
    for _ in range(2):
        session, window = Session(), MainWindow()
        wiring = Wiring(session, window)
        window.show()
        dataset_id = session.load(str(path), columns_per_sample=3)
        data = session.entry(dataset_id).dataset
        page, figure = (DataPlotter(data, backend=backend).plot(Layer(0, 1))['main'].fig
                        for backend in ('plotly', 'matplotlib'))
        before = len(server._pages)
        wiring._figures.show((1, 'main'), 'a', page)
        wiring._figures.show((2, 'main'), 'b', figure)
        window.dataset_list.reorder_requested.emit(dataset_id)
        window.dataset_list.compute_requested.emit(dataset_id)
        assert len(server._pages) == before + 1
        assert len([dialog for dialog in window.findChildren(QDialog) if dialog.isVisible()]) == 2

        assert window.close()
        assert len(server._pages) == before and wiring._figures.states() == {}
        assert type(figure.canvas) is FigureCanvasAgg
        assert not any(dialog.isVisible() for dialog in window.findChildren(QDialog))
        figure.savefig(tmp_path / 'after.png')
        window.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_page_server_rejects_a_rebuilt_application(app, monkeypatch):
    """页面服务随应用销毁后明确报错，不返回失效的对象。"""
    server = web_pages.PageServer()
    monkeypatch.setattr(web_pages, '_server', server)
    assert web_pages.page_server() is server
    shiboken6.delete(server)
    with pytest.raises(RuntimeError, match='一个进程只能用一个 QApplication'):
        web_pages.page_server()
