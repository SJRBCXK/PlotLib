"""按名称取得实现绘图协议的渲染后端。

后端根据所选名称延迟导入，调用方依赖计划和结果协议即可选择静态或交互渲染。

`~plotlib.backends.matplotlib_backend.MatplotlibBackend` 渲染静态图，
`~plotlib.backends.plotly_backend.PlotlyBackend` 渲染交互图并提供分页和滑块。
两个后端共用绘图计划和版式预设。
"""
from ..errors import PlotlibAttributeError, PlotlibImportError, PlotlibValueError
from ..plot_spec import Appearance

BACKENDS = ('matplotlib', 'plotly')


class ReadOnlyAfterInit:
    """
    构造完成后不再接受属性赋值和删除的混入类，两个后端共用。

    结果 `~plotlib.plot_spec.DrawnFigure` 引用画它的后端，重画或合成翻页图时沿用它的外观；
    后端只读，才能保证同一个后端画出的图外观始终相同。子类在 ``__init__`` 末尾调用 ``_seal()``。
    """

    _sealed = False

    def _seal(self) -> None:
        """构造结束，此后属性只读。"""
        object.__setattr__(self, '_sealed', True)

    def __setattr__(self, name: str, value: object) -> None:
        if self._sealed:
            raise PlotlibAttributeError('backends.read_only', name=name)
        object.__setattr__(self, name, value)

    def __delattr__(self, name: str) -> None:
        if self._sealed:
            raise PlotlibAttributeError('backends.read_only', name=name)
        object.__delattr__(self, name)


def get_backend(name: str, appearance: Appearance, cmap: str | None):
    """
    按名称创建绘图后端。

    后端按需导入。Plotly 是可选依赖。

    Parameters
    ----------
    name : {'matplotlib', 'plotly'}
        后端名。
    appearance : Appearance
        全局外观。Matplotlib 使用 rc 参数，Plotly 使用图形模板。
    cmap : str or None
        色带名称。``None`` 使用 ``'plasma'``。

    Returns
    -------
    MatplotlibBackend or PlotlyBackend

    Raises
    ------
    ValueError
        后端名称无效，或外观设置超出所选后端的支持范围。
    ImportError
        无法导入 Plotly 后端。
    """
    if name == 'matplotlib':
        from .matplotlib_backend import MatplotlibBackend
        return MatplotlibBackend(appearance, cmap)
    if name == 'plotly':
        try:
            from .plotly_backend import PlotlyBackend
        except ImportError as error:
            raise PlotlibImportError('backends.plotly_missing') from error
        return PlotlyBackend(appearance, cmap)
    raise PlotlibValueError('backends.unknown', value=name, choices=', '.join(repr(b) for b in BACKENDS))
