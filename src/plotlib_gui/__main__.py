"""PlotLib 桌面程序入口：``plotlib-gui`` 或 ``python -m plotlib_gui``。

这里只负责启动：建 Session 和主窗口，用 ``wiring.py`` 把两者接起来。
"""

import argparse
import sys

from PySide6.QtWidgets import QApplication

from plotlib_gui.i18n import DEFAULT_LANGUAGE, LANGUAGES, set_language
from plotlib_gui.main_window import MainWindow
from plotlib_gui.session import Session
from plotlib_gui.theme.qt_theme import configure_fonts, qt_application_args
from plotlib_gui.wiring import Wiring, install_error_hook


def main():
    parser = argparse.ArgumentParser(prog="plotlib-gui", allow_abbrev=False)
    parser.add_argument("--language", choices=LANGUAGES, default=DEFAULT_LANGUAGE)
    args, qt_args = parser.parse_known_args()
    set_language(args.language)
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
