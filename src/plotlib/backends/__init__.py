"""按名称取得实现绘图协议的渲染后端。

后端根据所选名称延迟导入，调用方依赖计划和结果协议即可选择静态或交互渲染。

`~plotlib.backends.matplotlib_backend.MatplotlibBackend` 渲染静态图，
`~plotlib.backends.plotly_backend.PlotlyBackend` 渲染交互图并提供分页和滑块。
两个后端共用绘图计划和版式预设。
"""
from ..errors import PlotlibImportError, PlotlibValueError
from ..plot_spec import Appearance

BACKENDS = ('matplotlib', 'plotly')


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
