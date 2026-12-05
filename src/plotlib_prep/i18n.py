"""格式化预处理包的消息，独立于界面和绘图库。"""

import json
from functools import cache
from importlib.resources import files

_DEFAULT_LANGUAGE = 'zh-CN'
_LANGUAGES = (_DEFAULT_LANGUAGE, 'en')
_language = _DEFAULT_LANGUAGE


@cache
def _catalog(language: str) -> dict[str, str]:
    return json.loads(files(__package__).joinpath('messages', f'{language}.json').read_text(encoding='utf-8'))


def set_language(language: str) -> None:
    """
    设置此进程中预处理包后续生成的错误消息语言。

    Parameters
    ----------
    language : {'zh-CN', 'en'}
        简体中文或英文。独立使用预处理包时默认为简体中文。

    Raises
    ------
    ValueError
        不支持指定的语言代码。当前语言保持原值。

    Examples
    --------
    >>> from plotlib_prep import set_language
    >>> set_language('en')
    >>> set_language('zh-CN')
    """
    if language not in _LANGUAGES:
        raise ValueError(message('unsupported_language', language=language))
    _catalog(language)
    global _language
    _language = language


def message(key: str, /, **values: object) -> str:
    """将当前语言的完整消息模板与命名参数组合。"""
    template = _catalog(_language).get(key)
    if template is None:
        template = _catalog(_DEFAULT_LANGUAGE)[key]
    return template.format_map(values)
