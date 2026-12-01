"""把桌面绘图请求翻译为 PlotLib 调用。

根据请求绑定数据集及分组，把保留的轴样式转成对应后端的回调。
"""

from collections.abc import Mapping
from dataclasses import fields
from typing import cast

from plotlib.dataset import DataSet
from plotlib.formatters import make_axes_formatter
from plotlib.group import Group
from plotlib.plot_spec import AxesFormatter, AxisStyle, BarStyle
from plotlib.plotter import DataPlotter
from plotlib.style import Backend

from .requests import BarRequest, CurveRequest, PlotRequest


def build_plotter(dataset: DataSet, groups: Group, request: PlotRequest) -> DataPlotter:
    """按设置调用库绘图，返回画好图的 `DataPlotter`（结果在 ``figures``，后端在 ``backend``）。

    纯函数，不读写 Session：调用方传入数据集、分组和设置。
    外观设置的字段名与 ``DataPlotter`` 的构造参数同名，展开一层传入，里面的样式对象整个交给库；
    坐标轴设置在这里才用 ``make_axes_formatter`` 变成回调。

    Raises
    ------
    ValueError, TypeError
        设置不合法时由库抛出（如按分组画却没有分组），原样向上传，不在这里另做检查。
    """
    a = request.plot_appearance
    plotter = DataPlotter(dataset,
                          groups,
                          **{f.name: getattr(a, f.name) for f in fields(a)},
                          backend=request.backend)

    match request:
        case CurveRequest():
            formatters = {'left': _axes(request.backend, x=request.x_axis, y=request.y_axis)}
            # 库规定：没有右侧图层时不能给右轴回调
            if any(layer.side == 'right' for layer in request.layers):
                formatters['right'] = _axes(request.backend, y=request.y2_axis)
            # 库规定：没有颜色映射时不能给颜色条；设置里的颜色条照样保留，下次开映射还在
            has_color = any(layer.mapping is not None and layer.mapping.color is not None for layer in request.layers)
            plotter.plot(list(request.layers),
                         by=request.by,
                         merge_groups=request.merge_groups,
                         formatters=formatters,
                         legend_title=request.legend_title,
                         colorbar=request.colorbar if has_color else None)
        case BarRequest():
            plotter.plot_bars(list(request.channels),
                              x=request.x,
                              series=request.series,
                              reduce=request.reduce,
                              errors=request.errors,
                              mode=request.mode,
                              width=request.width,
                              styles=_bar_styles(request.styles),
                              formatters={'left': _axes(request.backend, y=request.y_axis)},   # 柱状图只有左轴
                              legend_title=request.legend_title)
    if request.backend == 'plotly':
        _add_sliders(plotter, isinstance(request, CurveRequest) and request.accumulate)
    return plotter


def _add_sliders(plotter: DataPlotter, accumulate: bool) -> None:
    """Plotly 图画完后按累积开关加滑块。

    多张图画在同一个 Figure 里，GUI 用一个窗口显示整批（决定 5），所以多页总加翻页滑块，开关决定逐页还是累积；
    单页只在开启累积、曲线多于一条时加累积的曲线滑块。
    滑块按 trace 的身份定位、只能改原图，放在这里加，批次里存的就是完整的图，图窗只读不改。
    """
    if len(plotter.figures) > 1:
        plotter.add_page_slider(mode='cumulative' if accumulate else 'single')
    elif accumulate and len(next(iter(plotter.figures.values())).artists) > 1:
        plotter.add_slider(mode='cumulative')


def _axes(backend: Backend, x: AxisStyle | None = None, y: AxisStyle | None = None) -> AxesFormatter:
    """坐标轴样式 → 一根轴的回调。"""
    return AxesFormatter(axes=make_axes_formatter(x=x, y=y, backend=backend))


def _bar_styles(styles: tuple[tuple[int, BarStyle], ...] | tuple[tuple[str, BarStyle], ...]
                ) -> Mapping[int, BarStyle] | Mapping[str, BarStyle] | None:
    """成对的 tuple → 库要的字典；空的表示不指定。

    键只会全是整数或全是字符串，但 ``dict(...)`` 会把两种情况的键类型合成 ``int | str``，
    类型检查器跟踪不到，所以用 ``cast`` 说明。
    """
    return cast(Mapping[int, BarStyle] | Mapping[str, BarStyle], dict(styles)) if styles else None
