"""单独启动寻峰与拟合窗口：``python -m plotlib_peaks [文件 --columns 每个样品的列数]``，直接运行这个文件也行。"""

import argparse
import sys

from plotlib_gui.app import create_application
from plotlib_gui.i18n import DEFAULT_LANGUAGE, LANGUAGES

from plotlib_peaks.window import PeakWindow


def main() -> int:
    """解析命令行并启动窗口，返回 Qt 的退出状态码。"""
    parser = argparse.ArgumentParser(prog='plotlib-peaks', allow_abbrev=False)
    parser.add_argument('file', nargs='?', help='标准宽表文件：每个样品一列标识加若干数据列')
    parser.add_argument('--columns', type=int, default=3, help='每个样品在文件里占几列，默认 3')
    parser.add_argument('--language', choices=LANGUAGES, default=DEFAULT_LANGUAGE)
    args, rest = parser.parse_known_args()
    app = create_application([sys.argv[0], *rest], language=args.language)
    window = PeakWindow()
    window.show_near()
    if args.file:
        window.open_file(args.file, args.columns)
    return app.exec()


if __name__ == '__main__':
    sys.exit(main())
