"""从按样品分列的表格读取数值和元数据。

每个样品占用相同数量的源文件列，第一列提供样品名，其余列首行提供通道单位。显式传入文件路径适合批处理，省略路径时使用文件选择对话框。

Examples
--------
>>> data = Dataloader(columns_per_sample=6).load_data('piezo.csv')    # 直接读这个文件
>>> data = Dataloader(columns_per_sample=6).load_data()               # 不传路径：弹出选择文件对话框
"""
import os
from pathlib import Path

import numpy as np
import pandas as pd

from .dataset import DataSet
from .errors import PlotlibError, PlotlibValueError
from .i18n import join, tr

# 支持的扩展名（不区分大小写）；选择文件对话框的过滤条件也用它
SUPPORTED_SUFFIXES = ('.csv', '.xlsx', '.xls', '.txt', '.dat')


class NoFileSelected(PlotlibError):
    """
    关闭或取消文件选择对话框时抛出的库异常。

    继承 `~plotlib.PlotlibError`，消息键为 ``'dataloader.no_file_selected'``。
    调用方可以单独捕获此异常，结束本次导入。

    Examples
    --------
    >>> try:
    ...     data = Dataloader(columns_per_sample=6).load_data()
    ... except NoFileSelected:
    ...     print('已取消')
    """


class Dataloader:
    """
    从按样品排列的表格加载 `~plotlib.dataset.DataSet`。

    加载器可复用于采用相同列结构的多个文件。

    Notes
    -----
    每个样品占固定的 *columns_per_sample* 列，依次为标识列和数据列。
    首行的标识列记录样品名，数据列记录单位。从第二行起读取数据，标识列可留空。
    在以空白分隔的文本文件中，使用 ``-`` 等占位符保留标识列。
    下例每个样品 6 列（1 列标识 + 5 列数据）::

        | 标识列 | 数据列1 | 数据列2 | 数据列3 | 数据列4 | 数据列5 | 标识列 | ... |
        |--------|---------|---------|---------|---------|---------|--------|-----|
        | File1  | m/s     | Pa      | K       | J       | W       | File2  | ... |   ← 第 0 行：样品名、单位
        | -      | 1.2     | 101     | 300     | 50      | 100     | -      | ... |   ← 第 1 行起：数据

    扩展名不区分大小写。TXT 和 DAT 文件以连续空白分隔。
    样品名和单位按文本原样保留，例如 ``'101'``、``'NA'`` 和 ``'N/A'``。
    数据区中无法解析为数值的单元格转换为 NaN。数值按文本精确读取，`~plotlib.DataSet.save` 写出的 CSV 能原样读回。

    Examples
    --------
    >>> data = Dataloader(columns_per_sample=6).load_data('piezo.csv')
    >>> data.names[0:5]          # 第一个样品各列的名字
    >>> data.data[:, 0:5]        # 第一个样品的数据
    """

    def __init__(self, columns_per_sample: int):
        """
        创建加载器。

        Parameters
        ----------
        columns_per_sample : int
            每个样品在文件里占的列数（含 1 列标识），至少 2。不同实验的文件不一样，所以没有默认值。

        Raises
        ------
        ValueError
            *columns_per_sample* 不是不小于 2 的整数。
        """
        if isinstance(columns_per_sample, bool) or not isinstance(columns_per_sample, int) or columns_per_sample < 2:
            raise PlotlibValueError('dataloader.columns_per_sample', value=columns_per_sample)
        self.columns_per_sample = columns_per_sample

    @staticmethod
    def select_data_file() -> str:
        """
        弹出选择文件对话框，返回选中文件的路径。

        Returns
        -------
        str
            选中文件的绝对路径。

        Raises
        ------
        NoFileSelected
            对话框关闭且未选择文件。

        Notes
        -----
        仅打开对话框时才导入 tkinter，因此可在无图形界面的环境中按路径加载文件。
        """
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        try:
            file_path = filedialog.askopenfilename(
                title=tr('dataloader.dialog_title'),
                filetypes=[(tr('dataloader.dialog_data_files'), " ".join(f"*{suffix}" for suffix in SUPPORTED_SUFFIXES)),
                           (tr('dataloader.dialog_all_files'), "*.*")],
            )
        finally:
            root.destroy()          # 释放为文件对话框创建的 Tk 根窗口。

        if not file_path:
            raise NoFileSelected('dataloader.no_file_selected')
        return file_path

    def load_data(self, path: str | os.PathLike | None = None) -> DataSet:
        """
        读取并解析数据文件。

        Parameters
        ----------
        path : str or PathLike, optional
            数据文件路径；不传时弹出选择文件对话框。

        Returns
        -------
        DataSet
            每个样品的数据列（标识列不进数据）。``names`` 是各列的样品名，``units`` 是各列的单位，
            ``local_idx`` / ``father_idx`` / ``initial_idx`` 都是 0, 1, 2, ...，``status`` 为 ``'loaded'``。

        Raises
        ------
        NoFileSelected
            没传路径，在对话框里又取消了选择。
        FileNotFoundError
            文件不存在。
        ValueError
            扩展名不支持；文件是空的（没有任何列），或没有表头行；总列数不是 *columns_per_sample* 的整数倍；
            有样品名为空（信息里指出是第几列）。只有表头的文件不报错，得到 0 行数据。
        RuntimeError
            同一通道在不同样品里单位不同。

        Examples
        --------
        >>> loader = Dataloader(columns_per_sample=4)
        >>> eis = loader.load_data('eis.CSV')
        >>> eis.num_samples
        """
        if path is None:
            path = self.select_data_file()
        return _to_dataset(_read_table(Path(path)), self.columns_per_sample)


def _read_table(path: Path) -> pd.DataFrame:
    """
    根据扩展名读取文本表格。

    ``dtype=str`` 和 ``keep_default_na=False`` 用于保留数字形式的名称以及 ``'NA'`` 等文本。
    `_to_dataset` 再对数据区执行数值转换，并将无效数据转换为 NaN。

    Raises
    ------
    ValueError
        扩展名不支持，信息里有文件名和支持的格式；文本文件是空的（没有任何列）。
    """
    suffix = path.suffix.lower()
    try:
        if suffix == '.csv':
            return pd.read_csv(path, low_memory=False, header=None, dtype=str, keep_default_na=False)
        if suffix in ('.xlsx', '.xls'):
            # 空的工作表读出 0 列的表，不报错，由 _to_dataset 报
            return pd.read_excel(path, header=None, dtype=str, keep_default_na=False)
        if suffix in ('.txt', '.dat'):
            return pd.read_csv(path, sep=r'\s+', header=None, dtype=str, keep_default_na=False)
    except pd.errors.EmptyDataError as error:      # 空的文本文件：pandas 报英文的 No columns to parse
        raise PlotlibValueError('dataloader.empty_file', path=path) from error
    raise PlotlibValueError('dataloader.unsupported_format', path=path, formats=join(SUPPORTED_SUFFIXES))


def _numbers(cells: pd.Series) -> pd.Series:
    """
    一列文本转成数值，不是数的格子为 NaN。

    哪些写法算数由 `pandas.to_numeric` 决定，但它的解析是近似的，全精度的数最后几位会变；
    认出来的格子再用 ``float`` 读一遍，得到和文本最接近的浮点数。
    """
    values = np.array(pd.to_numeric(cells, errors='coerce'), dtype=np.float64)
    found = ~np.isnan(values)
    values[found] = [float(text) for text in cells.to_numpy()[found]]
    return pd.Series(values, index=cells.index)


def _to_dataset(table: pd.DataFrame, columns_per_sample: int) -> DataSet:
    """
    按每个样品 *columns_per_sample* 列拆分表格并构建 `DataSet`。

    从标识列首行提取样品名，从各数据列首行提取单位，并转换后续行的数值。

    只有表头（第 0 行）的表合法，得到 0 行数据。

    Raises
    ------
    ValueError
        表是空的（0 列），或有列却没有表头行（0 行）；总列数不是 *columns_per_sample* 的整数倍；或有样品名为空。
    RuntimeError
        同一通道在不同样品里单位不同。
    """
    total_cols = table.shape[1]
    # 0 列时 0 % n == 0，会一路走到 np.hstack([]) 才崩；0 行时取表头会越界，都先在这里说清楚
    if total_cols == 0:
        raise PlotlibValueError('dataloader.empty_table')
    if table.shape[0] == 0:
        raise PlotlibValueError('dataloader.no_header')
    if total_cols % columns_per_sample != 0:
        raise PlotlibValueError('dataloader.columns_not_multiple', total=total_cols, per_sample=columns_per_sample)

    num_samples = total_cols // columns_per_sample
    channels = columns_per_sample - 1                       # 每个样品的数据列数
    starts = range(0, total_cols, columns_per_sample)       # 各样品标识列的位置

    # 每个样品的名称取自标识列首行，并用于该样品的各数据列。
    sample_names = [table.iloc[0, start] for start in starts]
    for start, name in zip(starts, sample_names):
        if not isinstance(name, str) or not name.strip():
            raise PlotlibValueError('dataloader.sample_name_empty', column=start + 1)

    dataset = DataSet()
    dataset.names = [name for name in sample_names for _ in range(channels)]
    dataset.units = [unit for start in starts for unit in table.iloc[0, start + 1:start + columns_per_sample].tolist()]
    # 数值区从第二行起读取，无法转换的单元格记为 NaN。
    dataset.data = np.hstack([  # type: ignore
        table.iloc[1:, start + 1:start + columns_per_sample]
        .apply(_numbers)
        .to_numpy(dtype=np.float64, na_value=np.nan)
        for start in starts
    ])
    dataset.sample_idx = [sample for sample in range(num_samples) for _ in range(channels)]  # type: ignore
    # 加载时三个列索引相同，后续选择可通过索引追溯来源。
    dataset.father_idx = list(range(num_samples * channels))  # type: ignore
    dataset.initial_idx = list(range(num_samples * channels))  # type: ignore
    # 统一生成派生元数据并校验通道单位。
    dataset.update_attributes()
    dataset.status = 'loaded'
    return dataset
