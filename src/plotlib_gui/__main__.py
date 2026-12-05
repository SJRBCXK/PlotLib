"""解析桌面程序的启动选项并启动 Qt 事件循环。

用 ``plotlib-gui`` 或 ``python -m plotlib_gui`` 启动。语言、Qt 样式和字体在创建
主窗口前应用，之后建立会话与窗口并连接操作。接线完成后安装界面异常钩子，再进入事件循环。
"""

import argparse
import sys

from PySide6.QtWidgets import QApplication

import plotlib
import plotlib_prep
from plotlib_gui.i18n import DEFAULT_LANGUAGE, LANGUAGES, set_language
from plotlib_gui.main_window import MainWindow
from plotlib_gui.session import Session
from plotlib_gui.theme.qt_theme import configure_fonts, qt_application_args
from plotlib_gui.wiring import Wiring, install_error_hook


def main():
    """启动桌面程序并返回 Qt 的退出状态码。

    用 ``--language zh-CN`` 或 ``--language en`` 同时选择界面、绘图库和预处理的提示语言。
    其余启动选项交给 Qt 解析。终端显式指定的平台优先于本程序的平台默认值。

    Returns
    -------
    int
        应用事件循环结束时返回的状态码。
    """
    parser = argparse.ArgumentParser(prog="plotlib-gui", allow_abbrev=False)
    parser.add_argument("--language", choices=LANGUAGES, default=DEFAULT_LANGUAGE)
    args, qt_args = parser.parse_known_args()
    set_language(args.language)
    plotlib.set_language(args.language)
    plotlib_prep.set_language(args.language)
    app = QApplication(qt_application_args([sys.argv[0], *qt_args]))
    app.setStyle("Fusion")
    configure_fonts(app)
    window = MainWindow()
    Wiring(Session(), window)
    install_error_hook(window)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
