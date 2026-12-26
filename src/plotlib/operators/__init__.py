"""数组算子直接处理数值序列或矩阵，可独立于数据集和桌面程序使用。

- `~plotlib.operators.core`：逐列的基本算子（归一、平滑、积分、基线、滤波、重采样、起始点等）；
- `~plotlib.operators.peak_finding`：寻峰和峰的测量；
- `~plotlib.operators.peak_fitting`：峰形拟合。

从 ``plotlib.operators`` 导入公开函数和结果类型。若需按样品选列、保留来源并归并计算结果，
可用 `~plotlib.run_operation` 调用已登记的算子。

>>> from plotlib.operators import normalize
>>> normalize([[-4.0], [2.0], [1.0]])
array([[-1.  ],
       [ 0.5 ],
       [ 0.25]])
"""
from .core import (OnsetDetails, UniformGrid, baseline, butterworth, derivative, integrate, norm, normalize, onset,
                   onset_details, resample, scale, slice_x, smooth, uniform_grid, zero)
from .peak_finding import PEAK_PARTS, PeakDetails, peak_details, peak_table, peaks, shoulders
from .peak_fitting import (Background, PeakFit, PeakModel, PeakShape, background_curve, fit_peaks, peak_curve, peak_features,
                           peak_shapes, start_peaks)

__all__ = [
    'Background', 'OnsetDetails', 'PEAK_PARTS', 'PeakDetails', 'PeakFit', 'PeakModel', 'PeakShape', 'UniformGrid',
    'background_curve', 'baseline', 'butterworth', 'derivative', 'fit_peaks', 'integrate', 'norm', 'normalize', 'onset',
    'onset_details', 'peak_curve', 'peak_details', 'peak_features', 'peak_shapes', 'peak_table', 'peaks', 'resample', 'scale',
    'shoulders', 'slice_x', 'smooth', 'start_peaks', 'uniform_grid', 'zero',
]
