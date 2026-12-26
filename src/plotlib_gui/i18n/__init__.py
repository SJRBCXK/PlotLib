"""在创建界面控件前加载所选语言的文案。

各语言使用 UTF-8 JSON，键和命名占位符按语义保持一致。缺键时回退到简体中文，用户输入和选项载荷按原值传递。
"""

import json
from collections.abc import Iterable
from functools import cache
from importlib.resources import files

DEFAULT_LANGUAGE = "zh-CN"
LANGUAGES = (DEFAULT_LANGUAGE, "en")
_language = DEFAULT_LANGUAGE


@cache
def _catalog(language: str) -> dict[str, str]:
    resource = files(__package__).joinpath("messages", f"{language}.json")
    return json.loads(resource.read_text(encoding="utf-8"))


def set_language(language: str) -> None:
    """选择之后创建控件时使用的界面语言。"""
    if language not in LANGUAGES:
        raise ValueError(f"Unsupported GUI language: {language!r}")
    _catalog(language)
    global _language
    _language = language


def current_language() -> str:
    """返回当前界面语言代码，供独立窗口加载各自的文案。"""
    return _language


def ui_text(key: str, /, **values: object) -> str:
    """按语义键查找文案，并用命名参数格式化。所选语言缺键时读取简体中文。"""
    message = _catalog(_language).get(key)
    if message is None:
        message = _catalog(DEFAULT_LANGUAGE)[key]
    return message.format_map(values) if values else message


def ui_count(key: str, count: int, /, **values: object) -> str:
    """按当前语言和数量选择整句模板，并填入数量和其他命名参数。"""
    form = "one" if _language == "en" and count == 1 else "other"
    return ui_text(f"{key}.{form}", count=count, **values)


def ui_choices[T](choices: Iterable[tuple[str, T]]) -> list[tuple[str, T]]:
    """翻译选项的显示文字，保留提交和回填所用的原始值。"""
    return [(ui_text(key), value) for key, value in choices]
