"""查询 Matplotlib 可用的字体族，并为图形选择默认的回退顺序。

字体按序用于绘图。当前字体缺少某个字形时，渲染器继续检查后面的字体。
字体清单来自 Matplotlib 的字体管理器。新装的字体需等 Matplotlib 刷新字体缓存后才会出现在清单中。
"""
from functools import cache

from matplotlib import font_manager
from matplotlib.ft2font import FT2Font

__all__ = ['available_fonts']

LATIN_DEFAULT = 'Arial'
# 找默认中文字体时的候选顺序：Windows、macOS、Linux 常见的无衬线中文字体，最后是 Windows 的黑体。
# 要支持新的系统或字体，只改这里。
CHINESE_CANDIDATES = (
    'Microsoft YaHei',
    'PingFang SC',
    'Noto Sans CJK SC',
    'Noto Sans SC',
    'Source Han Sans SC',
    'Source Han Sans CN',
    'WenQuanYi Micro Hei',
    'SimHei',
)
_CHINESE_PROBE = ord('中')     # 字体里有这个字就算含中文字形


def available_fonts(chinese: bool = False) -> list[str]:
    """
    列出 Matplotlib 能用的字体族名。

    Parameters
    ----------
    chinese : bool, default: False
        为 ``True`` 时只列出含中文字形的字体。

    Returns
    -------
    list of str
        不重复的字体族名，按名称以不区分大小写的顺序排列。
        可作为 `~plotlib.DataPlotter` 的 ``font_family`` 或 `~plotlib.TickStyle` 的 ``label_font``。

    Notes
    -----
    清单来自 Matplotlib 的字体管理器。首次查询中文字体时会检查字体是否含「中」字的字形，
    检查结果在进程内缓存。筛选结果表示字体包含这一字形，实际文字的覆盖范围取决于所选字体。

    Examples
    --------
    >>> from plotlib import available_fonts
    >>> chinese_fonts = available_fonts(chinese=True)
    >>> font_family = ('Arial', *chinese_fonts[:1])
    """
    names = _family_names()
    if chinese:
        names = {name for name in names if _has_chinese(name)}
    return sorted(names, key=str.casefold)


@cache
def _family_names() -> frozenset[str]:
    """Matplotlib 字体管理器里登记的全部字体族名。"""
    return frozenset(entry.name for entry in font_manager.fontManager.ttflist)


@cache
def _has_chinese(family: str) -> bool:
    """这个字体族的任一字体文件含「中」字的字形。打不开的文件跳过。"""
    for entry in font_manager.fontManager.ttflist:
        if entry.name != family:
            continue
        try:
            if _CHINESE_PROBE in FT2Font(entry.fname).get_charmap():
                return True
        except (OSError, RuntimeError):
            continue
    return False


def _default_family() -> tuple[str, ...]:
    """
    默认字体列表：Arial，后面接 `CHINESE_CANDIDATES` 里本机装了的第一个中文字体。

    一个候选都没装时只有 Arial，中文会缺字。只看候选、不扫全部字体，所以不用打开字体文件。
    """
    installed = _family_names()
    chinese = next((name for name in CHINESE_CANDIDATES if name in installed), None)
    return (LATIN_DEFAULT, chinese) if chinese else (LATIN_DEFAULT,)
