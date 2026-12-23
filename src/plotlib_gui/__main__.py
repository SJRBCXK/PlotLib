"""解析桌面程序的启动选项，交给应用层启动。

用 ``plotlib-gui`` 或 ``python -m plotlib_gui`` 启动。启动流程见 `plotlib_gui.app.run`。
"""

import argparse
import sys

from plotlib_gui.app import run
from plotlib_gui.i18n import DEFAULT_LANGUAGE, LANGUAGES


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
    return run([sys.argv[0], *qt_args], language=args.language)


if __name__ == "__main__":
    sys.exit(main())
