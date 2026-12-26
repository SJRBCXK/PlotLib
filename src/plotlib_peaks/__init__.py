"""寻峰与拟合窗口及其独立的分析文档。主程序传入数据集，通过信号接收分析结果。

- `PeakWindow`：窗口。给它一个 `plotlib.DataSet`，每份输出通过 ``dataset_ready`` 信号返回；
- `~plotlib_peaks.document.Document`：分析文档，不需要界面，可以在脚本里用；
- `~plotlib_peaks.results`：把分析结果做成数据集。

单独启动用 ``python -m plotlib_peaks``。算法在 `plotlib.operators.peak_finding` 和 `plotlib.operators.peak_fitting`。
"""


def __getattr__(name: str):
    """用到窗口时才导入 Qt，这样脚本里只用分析文档不需要装 PySide6。"""
    if name == 'PeakWindow':
        from .window import PeakWindow
        return PeakWindow
    raise AttributeError(f'module {__name__!r} has no attribute {name!r}')
