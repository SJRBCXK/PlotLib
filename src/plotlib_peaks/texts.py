"""这个程序自己的界面文案，跟随桌面程序当前的语言。

写法同 `plotlib_gui.i18n`：文案放在 ``messages/`` 的 JSON 里，两种语言的键一致，缺键时用简体中文。
"""

import json
from functools import cache
from importlib.resources import files

from plotlib_gui import i18n


@cache
def _catalog(language: str) -> dict[str, str]:
    return json.loads(files(__package__).joinpath('messages', f'{language}.json').read_text(encoding='utf-8'))


def text(key: str, /, **values: object) -> str:
    """按键取当前语言的文案，用命名参数填写占位符。"""
    message = _catalog(i18n.current_language()).get(key)
    if message is None:
        message = _catalog(i18n.DEFAULT_LANGUAGE)[key]
    return message.format_map(values) if values else message


class PeaksError(ValueError):
    """这个程序的业务异常：保存文案键和参数，显示时用当前界面语言。"""

    def __init__(self, key: str, /, **values: object):
        super().__init__(key)
        self.key = key
        self.values = values

    def __str__(self) -> str:
        return text(self.key, **self.values)
