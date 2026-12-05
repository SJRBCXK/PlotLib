"""将多个原始文件的指定列整理成标准 CSV 表格。

用 `list_files` 确定输入顺序，用 `collect` 选列并排表，再用 `write_table` 输出 CSV。
`read_raw` 可单独读取单个文件，`CollectConfig` 可保存并复用选列设置。
生成的表格可用 `plotlib.Dataloader` 读取。预处理可在无 Qt 的环境中运行。

Examples
--------
>>> from pathlib import Path
>>> from plotlib_prep import collect, list_files, write_table
>>> folder = Path("raw")
>>> output = folder / "data_Set.csv"
>>> files = list_files(folder, "*.csv", exclude=[output])
>>> write_table(collect(files, [("电压 (V)", 3), ("时间 (s)", 1)], skip_lines=2), output)
"""
from .collector import CollectConfig, collect, list_files, read_raw, write_table
from .i18n import set_language

__all__ = ['CollectConfig', 'collect', 'list_files', 'read_raw', 'set_language', 'write_table']
