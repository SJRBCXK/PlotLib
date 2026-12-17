"""``plotlib.i18n`` 与 ``plotlib.errors``：报错按键查表、切换语言、缺键回退英文，翻译表与代码对得上。

检查测试读源码（不执行）：凡是 ``tr``、``error_like`` 和库异常类的调用，键都要写成字面量，
这样才能静态地核对「代码用到的键两份表都有、表里没有没人用的键、占位符和传入的参数一致」。
"""
import ast
import json
import string
from pathlib import Path

import pytest

import plotlib
from plotlib import errors, i18n
from plotlib.errors import (PlotlibError, PlotlibIndexError, PlotlibKeyError, PlotlibRuntimeError, PlotlibTypeError,
                            PlotlibValueError, PlotlibWarning, error_like)

SOURCE = Path(plotlib.__file__).parent
MESSAGES = SOURCE / 'messages'


def _subclasses(cls: type) -> set[type]:
    """*cls* 的全部子类（含子类的子类）；导入 plotlib 时各模块已加载，像 ``NoFileSelected`` 这样的也在内。"""
    return {sub for direct in cls.__subclasses__() for sub in (direct, *_subclasses(direct))}


# 函数名 → 键在第几个位置参数（error_like 的第一个参数是下层的异常）；库警告和异常一样带键
KEY_POSITION = {'tr': 0, 'error_like': 1, 'PlotlibError': 0, 'PlotlibWarning': 0,
                **{cls.__name__: 0 for cls in _subclasses(PlotlibError) | _subclasses(PlotlibWarning)}}


def _placeholders(template: str) -> set[str]:
    """模板里的占位符名字，如 ``'{group}' 有 {count!r} 个`` → ``{'group', 'count'}``；``{{`` 不算。"""
    return {field.split('.')[0].split('[')[0]
            for _, field, _, _ in string.Formatter().parse(template) if field is not None}


def _key_calls():
    """源码里每处带键的调用：(位置, 键, 传入的参数名)。键不是字面量或用了 ``**`` 的直接记为问题。

    ``errors.py`` 不查：它的 ``tr(self.key, **self.values)`` 只是把调用方给的键原样转发。
    """
    calls, problems = [], []
    for path in sorted(SOURCE.rglob('*.py')):
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
            if not isinstance(node, ast.Call):
                continue
            name = getattr(node.func, 'id', None) or getattr(node.func, 'attr', None)
            if name not in KEY_POSITION or path.name == 'errors.py':     # errors.py 只转发调用方给的键
                continue
            where = f'{path.relative_to(SOURCE)}:{node.lineno}'
            key = node.args[KEY_POSITION[name]] if len(node.args) > KEY_POSITION[name] else None
            if not (isinstance(key, ast.Constant) and isinstance(key.value, str)):
                problems.append(f'{where} 的键不是字面量')
            elif any(keyword.arg is None for keyword in node.keywords):
                problems.append(f'{where} 用了 **，查不了占位符')
            else:
                calls.append((where, key.value, {keyword.arg for keyword in node.keywords}))
    return calls, problems


def test_catalogs_match_code():
    """代码用到的键两份表都有，表里没有没人用的键；占位符两份表一致，也和代码传入的参数一致；表按键排序。"""
    catalogs = {language: json.loads((MESSAGES / f'{language}.json').read_text(encoding='utf-8'))
                for language in i18n.LANGUAGES}
    calls, problems = _key_calls()
    assert calls and problems == []
    used = {key for _, key, _ in calls}
    for language, catalog in catalogs.items():
        assert list(catalog) == sorted(catalog), language
        assert sorted(used - set(catalog)) == [], f'{language} 缺键'
        assert sorted(set(catalog) - used) == [], f'{language} 有没人用的键'
    english = catalogs['en']
    for language, catalog in catalogs.items():
        mismatched = [key for key in catalog if _placeholders(catalog[key]) != _placeholders(english[key])]
        assert mismatched == [], language
    wrong_values = [(where, key) for where, key, values in calls if values != _placeholders(english[key])]
    assert wrong_values == []


def test_language_switch(monkeypatch):
    """
    默认英文；切到中文后同一个异常对象的文字跟着变（现查，不在抛出时定死）；中文表缺键时回退英文；
    列举时英文用逗号、中文用顿号分隔。
    库异常仍是对应的内置异常，原有的 ``except ValueError`` 照样接得住；不支持的语言报错并带键。
    """
    monkeypatch.setattr(i18n, '_language', i18n.DEFAULT_LANGUAGE)
    assert i18n.DEFAULT_LANGUAGE == 'en'
    error = PlotlibValueError('group.num_empty', group='A')
    english = str(error)
    assert "'A'" in english and english.isascii()
    plotlib.set_language('zh-CN')
    chinese = str(error)
    assert "'A'" in chinese and not chinese.isascii()
    assert i18n.join(['a', 'b', 'c']) == 'a、b、c'
    plotlib.set_language('en')
    assert i18n.join(['a', 'b', 'c']) == 'a, b, c'
    plotlib.set_language('zh-CN')

    original = i18n._catalog
    zh_catalog = dict(original('zh-CN'))
    del zh_catalog['group.num_empty']
    monkeypatch.setattr(i18n, '_catalog', lambda language: zh_catalog if language == 'zh-CN' else original(language))
    assert str(error) == english

    for cls, builtin in [(PlotlibValueError, ValueError), (PlotlibTypeError, TypeError),
                         (PlotlibRuntimeError, RuntimeError), (PlotlibIndexError, IndexError),
                         (PlotlibKeyError, KeyError)]:
        assert issubclass(cls, PlotlibError) and issubclass(cls, builtin)
        wrapped = error_like(builtin('下层的原话'), 'group.style_invalid', group='A', field='color', detail='x')
        assert type(wrapped) is cls and wrapped.values == {'group': 'A', 'field': 'color', 'detail': 'x'}
    assert type(error_like(OSError('k'), 'group.num_empty', group='A')) is PlotlibError

    for language in ('fr', 'zh', 'EN', None):
        with pytest.raises(PlotlibValueError) as caught:
            plotlib.set_language(language)  # type: ignore[arg-type]
        assert caught.value.key == 'i18n.unsupported_language'
    assert errors.PlotlibError is plotlib.PlotlibError
