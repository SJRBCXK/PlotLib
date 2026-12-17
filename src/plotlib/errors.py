"""定义可以按当前语言显示消息的库异常和库警告。

调用方通过 ``key`` 判断出错情形，通过 ``values`` 读取消息所用参数。
同时继承内置异常的子类也能由原有的 ``except ValueError`` 等分支捕获。
"""
from . import i18n


class PlotlibError(Exception):
    """
    带消息键和格式化参数的库异常基类。

    Parameters
    ----------
    key : str
        翻译表中标识出错情形的键，例如 ``'dataloader.columns_per_sample'``。
    **values
        格式化消息所用的命名参数。参数名与翻译表中的占位符一致。

    Attributes
    ----------
    key : str
        出错情形对应的消息键。
    values : dict[str, object]
        消息的格式化参数，可用于读取错误涉及的输入值。

    Notes
    -----
    调用 ``str(error)`` 时按库的当前语言格式化消息。
    切换语言后，已有异常的文本也会随之变化。

    Examples
    --------
    >>> from plotlib import Dataloader, PlotlibError
    >>> try:
    ...     Dataloader(columns_per_sample=0)
    ... except PlotlibError as error:
    ...     print(error.key, error.values["value"])
    dataloader.columns_per_sample 0
    """

    def __init__(self, key: str, /, **values: object):
        super().__init__(key)
        self.key = key
        self.values = values

    def __str__(self) -> str:
        return i18n.tr(self.key, **self.values)


class PlotlibValueError(PlotlibError, ValueError):
    """参数值无效或数据缺少所需的样品、通道等内容。"""


class PlotlibTypeError(PlotlibError, TypeError):
    """参数或计算结果的类型不符合接口要求。"""


class PlotlibRuntimeError(PlotlibError, RuntimeError):
    """操作无法在当前状态下完成。"""


class PlotlibIndexError(PlotlibError, IndexError):
    """索引超出可用范围。"""


class PlotlibKeyError(PlotlibError, KeyError):
    """按键或名称查找时缺少所需条目。"""


class PlotlibAttributeError(PlotlibError, AttributeError):
    """对象的属性在创建后不能修改。"""


class PlotlibNotImplementedError(PlotlibError, NotImplementedError):
    """所选后端尚未实现该操作。"""


class PlotlibImportError(PlotlibError, ImportError):
    """所选功能依赖的可选包无法导入。"""


class PlotlibWarning(UserWarning):
    """
    带消息键和格式化参数的库警告：提醒调用方注意数据情况，计算照常完成。

    用 `warnings.warn` 发出，可以用 `warnings` 模块过滤或捕获。

    Parameters
    ----------
    key : str
        翻译表中标识提醒情形的键，例如 ``'compute.interior_gaps'``。
    **values
        格式化消息所用的命名参数，也是调用方读取明细的地方。

    Attributes
    ----------
    key : str
        提醒情形对应的消息键。
    values : dict[str, object]
        消息的格式化参数。

    Notes
    -----
    调用 ``str(warning)`` 时按库的当前语言格式化消息。

    Examples
    --------
    >>> import warnings
    >>> import numpy as np
    >>> from plotlib import DataSet, PlotlibWarning, run_operation
    >>> data = DataSet().form_array(np.array([[1.], [np.nan], [3.]]), ['A'], ['V'], 0, 1)
    >>> with warnings.catch_warnings(record=True) as caught:
    ...     warnings.simplefilter('always')
    ...     result = run_operation(data, 'normalize')
    >>> [(w.message.key, w.message.values['gaps']) for w in caught if issubclass(w.category, PlotlibWarning)]
    [('compute.interior_gaps', ((0, 0, 1),))]
    """

    def __init__(self, key: str, /, **values: object):
        super().__init__(key)
        self.key = key
        self.values = values

    def __str__(self) -> str:
        return i18n.tr(self.key, **self.values)


def error_like(error: Exception, key: str, /, **values: object) -> PlotlibError:
    """为下层异常生成带补充上下文的库异常。

    按 ``isinstance`` 匹配 TypeError、ValueError、RuntimeError、IndexError 或
    KeyError，返回对应的库异常子类。其他异常返回 `PlotlibError`。
    """
    for builtin, cls in ((TypeError, PlotlibTypeError), (ValueError, PlotlibValueError),
                         (RuntimeError, PlotlibRuntimeError), (IndexError, PlotlibIndexError),
                         (KeyError, PlotlibKeyError)):
        if isinstance(error, builtin):
            return cls(key, **values)
    return PlotlibError(key, **values)
