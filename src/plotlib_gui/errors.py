"""桌面业务异常按界面语言显示，保留原有的内置异常类型。"""

from .i18n import ui_text


class DesktopError(Exception):
    """保存文案键及格式化参数，显示时使用当前界面语言。"""

    def __init__(self, key: str, /, **values: object):
        super().__init__(key)
        self.key = key
        self.values = values

    def __str__(self) -> str:
        return ui_text(self.key, **self.values)


class DesktopKeyError(DesktopError, KeyError):
    """会话记录不存在。"""


class DesktopTypeError(DesktopError, TypeError):
    """业务参数类型不符。"""


class DesktopValueError(DesktopError, ValueError):
    """业务参数取值无效，或操作与当前会话状态冲突。"""


class FormulaScopeError(DesktopValueError):
    """
    公式用了当前窗口不支持的写法。*row* 从 1 数，单个字符串的公式为 None；*start*、*end* 是在表达式里的字符位置，
    整行的问题（如选错了层）为 None。
    """

    def __init__(self, key: str, /, *, row: int | None, start: int | None = None, end: int | None = None,
                 **values: object):
        super().__init__(key, row=row, **values)
        self.row, self.start, self.end = row, start, end
