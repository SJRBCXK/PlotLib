"""按调用方选定的语言格式化库的报错和提示。

每种语言在 ``messages/`` 下有一份 UTF-8 JSON 翻译表。键形如 ``模块.情形``，
值为可含命名占位符的完整消息模板。英文表包含全部键，简体中文缺键时回退到英文。
库默认使用英文。桌面程序在启动时调用 `set_language` 同步界面语言。
"""
import json
from collections.abc import Iterable
from functools import cache
from importlib.resources import files

# 两个模块相互引用。异常类在运行时从模块取出。
from . import errors

DEFAULT_LANGUAGE = 'en'
LANGUAGES = (DEFAULT_LANGUAGE, 'zh-CN')
_language = DEFAULT_LANGUAGE


@cache
def _catalog(language: str) -> dict[str, str]:
    """读取并缓存指定语言的全部消息模板。"""
    return json.loads(files(__package__).joinpath('messages', f'{language}.json').read_text(encoding='utf-8'))


def set_language(language: str) -> None:
    """
    设置当前进程中库的报错和提示语言。

    Parameters
    ----------
    language : {'en', 'zh-CN'}
        英文（默认）或简体中文。

    Raises
    ------
    ValueError
        *language* 不是支持的语言代码。当前语言保持原值。

    Notes
    -----
    异常在转换成字符串时读取当前语言。切换语言也会影响已有异常之后显示的消息。

    Examples
    --------
    >>> import plotlib
    >>> plotlib.set_language('zh-CN')
    """
    if language not in LANGUAGES:
        raise errors.PlotlibValueError('i18n.unsupported_language', language=language, supported=list(LANGUAGES))
    global _language
    _language = language


def tr(key: str, /, **values: object) -> str:
    """用当前语言的消息模板格式化参数，缺键时回退到英文模板。"""
    template = _catalog(_language).get(key)
    if template is None:
        template = _catalog(DEFAULT_LANGUAGE)[key]
    return template.format(**values)


def join(items: Iterable[object]) -> str:
    """用当前语言的分隔符连接各项，英文用逗号和空格，简体中文用顿号。"""
    return tr('i18n.list_separator').join(map(str, items))
