"""应用层：整个进程只有一份的准备、应用对象、错误钩子和启动流程。

- `prepare_process`：建 ``QApplication`` 之前的准备。
- `create_application`：建好并配置应用，不建主窗口；预览入口和测试也用它。
- `run`：正式启动桌面程序。

一个进程只用一个 ``QApplication``：主窗口可以反复开关，应用不支持销毁后重建（QtWebEngine 用过之后重建会让进程崩溃）。
每个主窗口各有一份的 `~plotlib_gui.wiring.Wiring` 和图窗管理不归这里管。
"""

import sys
import traceback
import weakref
from collections.abc import Callable, Sequence
from types import TracebackType

import matplotlib
import shiboken6
from PySide6.QtCore import QSettings, QTimer
from PySide6.QtWidgets import QApplication

import plotlib
import plotlib_prep

from . import i18n, web_pages
from .i18n import DEFAULT_LANGUAGE, ui_text
from .main_window import MainWindow
from .session import Session
from .theme.qt_theme import configure_fonts, qt_application_args
from .wiring import Wiring
from .wiring.common import report_error

_CONFIGURED = 'plotlibConfigured'       # 应用对象上的标记：样式和字体已经设过


def prepare_process() -> None:
    """
    做好必须在建 ``QApplication`` 之前完成的准备，可以重复调用。

    Matplotlib 切到不开窗口的 Agg 后端；加载 QtWebEngine；注册 ``plotlib://`` 网址协议。
    """
    matplotlib.use('Agg')
    import PySide6.QtWebEngineWidgets  # noqa: F401  Qt 要求在建应用之前加载
    web_pages.register_scheme()


def create_application(argv: Sequence[str] | None = None, *, language: str = DEFAULT_LANGUAGE) -> QApplication:
    """
    返回配置好的 Qt 应用：没有就新建，已有就复用。

    样式和字体每个应用只设一次。复用别处建的、还没配置过的应用时会补上；平台参数在建应用时才起作用，补不了。

    Parameters
    ----------
    argv : sequence of str, optional
        程序名和交给 Qt 的参数。省略时只用本进程的程序名。其中显式指定的平台优先于本程序的默认值。
    language : str, default: 'zh-CN'
        界面、绘图库和预处理提示的语言，每次调用都会更新，只影响之后创建的控件。

    Returns
    -------
    QApplication

    Raises
    ------
    ValueError
        不支持的 *language*。

    Examples
    --------
    >>> app = create_application(language='en')
    >>> window = MainWindow()
    >>> window.show()
    >>> app.exec()
    """
    prepare_process()
    for set_language in (i18n.set_language, plotlib.set_language, plotlib_prep.set_language):
        set_language(language)
    app = QApplication.instance()
    if not isinstance(app, QApplication):
        app = QApplication(qt_application_args(list(sys.argv[:1] if argv is None else argv)))
    if not app.property(_CONFIGURED):
        app.setStyle('Fusion')
        configure_fonts(app)
        app.setProperty(_CONFIGURED, True)
    return app


def run(argv: Sequence[str] | None = None, *, language: str = DEFAULT_LANGUAGE, project: str | None = None) -> int:
    """
    启动桌面程序，直到用户退出。

    Parameters
    ----------
    argv, language
        同 `create_application`。
    project : str or None, optional
        启动后打开的工程文件。打不开时照常进入空的程序，弹窗说明原因。

    Returns
    -------
    int
        事件循环的退出状态码。

    Notes
    -----
    最近工程存在当前用户的配置文件 ``PlotLib/PlotLib.ini`` 里，位置由 Qt 按系统决定。
    """
    app = create_application(argv, language=language)
    window = MainWindow()
    wiring = Wiring(Session(), window, settings=QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope,
                                                          'PlotLib', 'PlotLib'))
    install_error_hook(window)
    window.show()
    if project is not None:
        QTimer.singleShot(0, wiring, lambda: wiring.open_project(project))      # 等窗口显示出来再读文件
    return app.exec()


class _ErrorHook:
    """
    装在 ``sys.excepthook`` 上的错误提示：先交给原来的钩子留下终端记录，再在主窗口里弹出详情。

    只弱引用主窗口，不妨碍它销毁。主窗口没了，或弹窗过程中又出错时，只留终端记录，避免反复触发自己。
    """

    def __init__(self, previous: Callable[..., object]):
        self._previous = previous
        self._window: Callable[[], MainWindow | None] = lambda: None
        self._reporting = False

    def watch(self, window: MainWindow) -> None:
        """之后的错误都报到这个主窗口。"""
        self._window = weakref.ref(window)

    def __call__(self, exc_type: type[BaseException], exc: BaseException, tb: TracebackType | None) -> None:
        self._previous(exc_type, exc, tb)
        window = self._window()
        if self._reporting or window is None or not shiboken6.isValid(window):
            return
        self._reporting = True
        try:
            report_error(window, ui_text('error.unexpected'), ''.join(traceback.format_exception(exc_type, exc, tb)))
        except Exception:
            traceback.print_exc()
        finally:
            self._reporting = False


def install_error_hook(window: MainWindow) -> None:
    """
    让没人接住的异常（主要是面板刷新出错）也弹窗，报到 *window*。

    整个进程只装一个钩子，再次调用只更换主窗口。会话操作可能已经提交，因此提示用户核对结果。
    """
    hook = sys.excepthook
    if not isinstance(hook, _ErrorHook):
        hook = sys.excepthook = _ErrorHook(hook)
    hook.watch(window)
