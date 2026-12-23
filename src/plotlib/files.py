"""写文件的共用工具：先写临时文件再替换，以及由图名得到合法、不重复的文件名。

数据集写出（`plotlib.output_table`）和图形保存（两个绘图后端、`~plotlib.plot_spec.Figures`）共用。
"""
import os
import re
import uuid
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path

# Windows 文件名不收的字符和设备名；在别的系统上也照此处理，文件拷到 Windows 仍能打开
_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_DEVICE = re.compile(r'(con|prn|aux|nul|com[0-9]|lpt[0-9])(\.|$)', re.IGNORECASE)


@contextmanager
def replacing(path: Path) -> Iterator[Path]:
    """
    给出同目录的临时文件路径，写完再替换 *path*；中途出错时原有的文件不变，也不留临时文件。

    Examples
    --------
    >>> with replacing(Path('result.csv')) as temporary:
    ...     temporary.write_text('...', encoding='utf-8')
    """
    temporary = path.with_name(f'.{uuid.uuid4().hex}.tmp')
    try:
        yield temporary
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def file_names(labels: Iterable[str]) -> list[str]:
    """
    每个名字对应一个不带扩展名的文件名：非法字符换成 ``_``，重名（不分大小写）依次加 ``_2``、``_3``。

    Examples
    --------
    >>> file_names(['Mg 2.5', 'A/B', 'a_b', ' ', 'NUL'])
    ['Mg 2.5', 'A_B', 'a_b_2', '_', 'NUL_']
    """
    names: list[str] = []
    used: set[str] = set()
    for label in labels:
        base = _ILLEGAL.sub('_', label).strip().rstrip('.') or '_'
        if _DEVICE.match(base):
            stem, dot, rest = base.partition('.')
            base = f'{stem}_{dot}{rest}'
        name, number = base, 1
        while name.casefold() in used:
            number += 1
            name = f'{base}_{number}'
        used.add(name.casefold())
        names.append(name)
    return names
