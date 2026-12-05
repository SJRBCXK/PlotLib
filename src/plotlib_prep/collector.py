"""把一批原始数据文件的指定通道整理成宽表。

每个文件对应一个样品块，包含一列标识和若干数据列。首行记录文件名和通道标签，
第二行起为数据。输出的 CSV 可交给 `plotlib.Dataloader` 读取。
"""
import csv
import io
import json
import os
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from numbers import Integral
from pathlib import Path

import pandas as pd

from .i18n import message

TEXT_SUFFIXES = ('.csv', '.txt')
EXCEL_SUFFIXES = ('.xlsx', '.xls')
ENCODINGS = ('utf-8-sig', 'gbk', 'latin-1')
DELIMITERS = ('\t', ';', ',')

type Channel = tuple[str, int]               # (通道标签, 原始文件里的列号，从 1 数)
type Table = list[list[object]]


def list_files(folder: str | os.PathLike, file_type: str = '*.csv', *,
               exclude: Iterable[str | os.PathLike] = ()) -> list[Path]:
    """
    列出目录中文件名符合通配符的文件，按文件名排序。

    Parameters
    ----------
    folder : str or os.PathLike
        原始文件所在的目录。只扫描当前层。
    file_type : str, default '*.csv'
        文件名通配符，按 `fnmatch` 的规则匹配，不区分大小写。通常写成 ``'*.csv'``、``'*.txt'``、
        ``'*.xlsx'`` 等，也可以带前缀，如 ``'S*.csv'``。
    exclude : iterable of str or os.PathLike, optional
        要排除的文件路径，例如上次生成的 CSV。路径转换为绝对路径后比较，
        Windows 下比较时忽略大小写。

    Returns
    -------
    list of pathlib.Path
        按文件名进行区分大小写的字符串排序，例如 ``S10.csv`` 在 ``S2.csv`` 之前。

    Raises
    ------
    OSError
        目录不存在、无法访问或无法列出内容。

    Examples
    --------
    >>> from pathlib import Path
    >>> from plotlib_prep import list_files
    >>> output = Path("raw/data_Set.csv")
    >>> files = list_files("raw", "*.csv", exclude=[output])
    """
    pattern = file_type.lower()
    skipped = {_same_path_key(path) for path in exclude}
    names = sorted(name for name in os.listdir(folder) if fnmatchcase(name.lower(), pattern))
    paths = [Path(folder) / name for name in names]
    return [path for path in paths if path.is_file() and _same_path_key(path) not in skipped]


def read_raw(path: str | os.PathLike, skip_lines: int = 0) -> Table:
    """
    读取原始数据文件，返回按行排列的单元格。

    CSV 和 TXT 依次尝试 UTF-8（兼容 BOM）、GBK 和 Latin-1 编码。跳过开头行后，
    根据首个非空行选择分隔符，依次检查制表符、分号和逗号。都没有时，连续空白作为一个
    分隔符。无分隔符的数字行按单列读取。XLSX 和 XLS 读取首个工作表。

    Parameters
    ----------
    path : str or os.PathLike
        原始数据文件。
    skip_lines : int, default 0
        跳过文件开头的行数，不小于 0。可用于略过仪器信息或表头。后续各行均作为数据读取。

    Returns
    -------
    list of list
        每个子列表对应一行。单元格类型由 pandas 推断，缺失值通常为 ``NaN``。
        跳过开头的行后没有数据时返回空列表。

    Raises
    ------
    TypeError
        *skip_lines* 不是整数（``bool`` 不算）。
    ValueError
        *skip_lines* 小于 0，扩展名不受支持，或文本无法解码。pandas 的文件解析异常也会向调用方传播。
    OSError
        文件不存在或无法读取。

    Examples
    --------
    >>> from plotlib_prep import read_raw
    >>> rows = read_raw("raw/S01.csv", skip_lines=1)
    """
    skip_lines = _checked_count('skip_lines', skip_lines, minimum=0)
    suffix = Path(path).suffix.lower()
    if suffix in TEXT_SUFFIXES:
        lines = _read_lines(path)[skip_lines:]
        first = next((line for line in lines if line.strip()), None)
        if first is None:
            return []
        # 只在候选分隔符中查找，保留单列数值及多空格对齐的数据。
        delimiter = next((d for d in DELIMITERS if d in first), None)
        if delimiter is None:
            lines = [line.strip() for line in lines]      # 按空白分时，行首的空白不算一列
        frame = pd.read_csv(io.StringIO('\n'.join(lines)), sep=delimiter or r'\s+', engine='python', header=None)
        return frame.values.tolist()
    if suffix in EXCEL_SUFFIXES:
        return pd.read_excel(path, header=None, skiprows=skip_lines).values.tolist()
    raise ValueError(message('unsupported_format', suffix=suffix))


def collect(files: Sequence[str | os.PathLike], channels: Sequence[Channel], skip_lines: int = 0) -> Table:
    """
    从每个文件取出选定的列，按文件顺序并排成一张表。

    每个输入文件对应一个样品，调用方可用 `list_files` 先确定本次的输入清单。

    Parameters
    ----------
    files : sequence of str or os.PathLike
        原始数据文件，按此顺序排成样品。
    channels : sequence of (str, int)
        按输出顺序排列的 ``(通道标签, 源列号)``。源列号从 1 开始，
        通道标签写入首行，可供 `plotlib.Dataloader` 作为单位读取。
    skip_lines : int, default 0
        从每个文件开头跳过的行数，至少为 0。

    Returns
    -------
    list of list
        首行按样品写入文件名和通道标签，随后为数据。文件名所在列的数据区为 ``None``。
        数据行数取最长的输入文件，较短的文件和超出源表范围的通道用 ``None`` 补齐。

    Raises
    ------
    TypeError
        列号或 *skip_lines* 不是整数（``bool`` 不算）。
    ValueError
        文件清单或通道为空，列号小于 1，*skip_lines* 小于 0，或输入格式无效。
        有文件在跳行后缺少数据时，消息会列出这些文件。
    OSError
        输入文件不存在或无法读取。

    Examples
    --------
    >>> from plotlib_prep import collect, list_files, write_table
    >>> files = list_files("raw", "*.txt")
    >>> table = collect(files, [("电压 (V)", 2), ("时间 (s)", 1)], skip_lines=3)
    >>> write_table(table, "collected.csv")
    """
    if not files:
        raise ValueError(message('files_required'))
    if not channels:
        raise ValueError(message('channel_required'))
    column_label = message('column_label')
    channels = [(label, _checked_count(column_label, column, minimum=1)) for label, column in channels]
    collected = [(Path(path).name, read_raw(path, skip_lines)) for path in files]
    empty = [name for name, rows in collected if not rows]
    if empty:
        raise ValueError(message('no_data', skip_lines=skip_lines, files=', '.join(empty)))

    width = len(channels) + 1  # 每个样品块由标识列和各通道列组成。
    height = max(len(rows) for _, rows in collected)
    table: Table = [[None] * (width * len(collected)) for _ in range(height + 1)]
    for index, (name, rows) in enumerate(collected):
        start = index * width
        table[0][start] = name
        available = len(rows[0])  # read_raw 返回等宽的行；没有数据的文件上面已经报错。
        for offset, (label, column) in enumerate(channels, start=1):
            table[0][start + offset] = label
            if column <= available:
                for row, values in enumerate(rows, start=1):
                    table[row][start + offset] = values[column - 1]
    return table


def write_table(table: Table, path: str | os.PathLike) -> None:
    """
    将表格写成带 BOM 的 UTF-8 CSV。

    Parameters
    ----------
    table : list of list
        要写入的行，例如 `collect` 的返回值。``None`` 写为空单元格。
    path : str or os.PathLike
        输出文件路径。若文件已存在，则覆盖其内容。

    Raises
    ------
    OSError
        输出路径无法打开或写入。

    Notes
    -----
    读取 `collect` 生成的表格时，`plotlib.Dataloader` 的 ``columns_per_sample``
    等于收集的通道数加 1。

    Examples
    --------
    >>> from plotlib_prep import write_table
    >>> write_table([["S01.csv", "电压 (V)"], [None, 0.2]], "collected.csv")
    """
    with open(path, 'w', newline='', encoding='utf-8-sig') as handle:
        csv.writer(handle).writerows(table)


@dataclass
class CollectConfig:
    """
    可保存为 JSON 的文件收集配置。

    JSON 中的 ``columns`` 按输出顺序记录通道。每个通道的 ``col`` 为从 1 开始的源列号，
    ``name`` 为标签，省略时为空字符串。读取旧文件时，缺省的 ``skip_lines`` 按 0 处理。

    .. code-block:: json

        {"file_type": "*.csv", "skip_lines": 2, "columns": [{"name": "电压 (V)", "col": 3}]}

    Attributes
    ----------
    file_type : str, default '*.csv'
        传给 `list_files` 的文件名通配符。
    channels : list of (str, int)
        按输出顺序排列的通道标签和源列号，供 `collect` 使用。默认列表为空。
    skip_lines : int, default 0
        每个文件跳过的开头行数。

    Examples
    --------
    >>> from plotlib_prep import CollectConfig
    >>> config = CollectConfig(file_type="*.txt", channels=[("电压 (V)", 2)], skip_lines=1)
    >>> config.save("column_config.json")
    >>> CollectConfig.load("column_config.json") == config
    True
    """
    file_type: str = '*.csv'
    channels: list[Channel] = field(default_factory=list)
    skip_lines: int = 0

    @classmethod
    def load(cls, path: str | os.PathLike) -> 'CollectConfig':
        """
        从 UTF-8 JSON 文件读取配置。

        Parameters
        ----------
        path : str or os.PathLike
            配置文件路径。

        Returns
        -------
        CollectConfig
            按文件中的顺序保存通道。文件类型、通道列表和跳行数缺省时，
            分别取 ``"*.csv"``、空列表和 0。

        Raises
        ------
        OSError
            无法打开或读取配置文件。
        json.JSONDecodeError
            文件内容不是有效的 JSON。
        TypeError
            顶层不是对象，``file_type`` 或 ``name`` 不是字符串，``columns`` 不是对象列表，
            或 ``skip_lines``、``col`` 不是整数（布尔值不算整数）。
        ValueError
            ``skip_lines`` 小于 0，``col`` 缺失或小于 1。
        """
        with open(path, encoding='utf-8') as handle:
            data = json.load(handle)
        if not isinstance(data, dict):
            raise TypeError(message('config_root_type', type_name=type(data).__name__, path=path))
        file_type = data.get('file_type', '*.csv')
        if not isinstance(file_type, str):
            raise TypeError(message('config_file_type', value=file_type))
        skip_lines = _checked_count('skip_lines', data.get('skip_lines', 0), minimum=0)
        columns = data.get('columns', [])
        if not isinstance(columns, list):
            raise TypeError(message('config_columns_type', type_name=type(columns).__name__))
        channels: list[Channel] = []
        for column in columns:
            if not isinstance(column, dict):
                raise TypeError(message('config_column_type', value=column))
            name = column.get('name', '')
            if not isinstance(name, str):
                raise TypeError(message('config_channel_name_type', value=name))
            if 'col' not in column:
                raise ValueError(message('config_column_missing', name=name))
            channels.append((name, _checked_count('col', column['col'], minimum=1)))
        return cls(file_type=file_type, channels=channels, skip_lines=skip_lines)

    def save(self, path: str | os.PathLike) -> None:
        """
        将配置写为 UTF-8 JSON，保留标签中的原始字符。

        Parameters
        ----------
        path : str or os.PathLike
            配置文件路径。若文件已存在，则覆盖其内容。

        Raises
        ------
        OSError
            无法打开或写入配置文件。
        """
        data = {'file_type': self.file_type,
                'skip_lines': self.skip_lines,
                'columns': [{'name': name, 'col': column} for name, column in self.channels]}
        with open(path, 'w', encoding='utf-8') as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)


def _checked_count(name: str, value: object, minimum: int) -> int:
    """检查列号、跳过行数这类计数：整数（含 NumPy 整数，``bool`` 不算）且不小于 *minimum*。"""
    if not isinstance(value, Integral) or isinstance(value, bool):
        raise TypeError(message('count_type', name=name, value=value))
    if value < minimum:
        raise ValueError(message('count_minimum', name=name, minimum=minimum, value=value))
    return int(value)


def _read_lines(path: str | os.PathLike) -> list[str]:
    """按 `ENCODINGS` 依次尝试解码文本文件，返回各行（不含换行符）。"""
    content = Path(path).read_bytes()
    for encoding in ENCODINGS:
        try:
            return content.decode(encoding).splitlines()
        except UnicodeError:
            continue
    raise ValueError(message('unreadable_text', path=path))


def _same_path_key(path: str | os.PathLike) -> str:
    """返回用于路径比较的绝对路径，按系统规则归一化大小写。"""
    return os.path.normcase(os.path.abspath(path))
