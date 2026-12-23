"""将绘图计划渲染为 Plotly 交互图，并提供滑块。

绘图结果保存 trace 引用，便于后续按系列应用格式或控制显示。滑块按计划的图页或曲线顺序构造。

`PlotlyBackend.draw_pages` 在同一个 Figure 中渲染多张图，每页对应一份绘图计划。
``DrawnFigure.axes`` 保存布局中的轴名，例如 ``{'left': 'yaxis', 'right': 'yaxis2'}``，
可通过 ``fig.layout[轴名]`` 访问。
"""
import os
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal, Self, cast

import numpy as np
import plotly.colors as plyc
import plotly.graph_objects as go

from ..errors import PlotlibRuntimeError, PlotlibValueError
from ..files import replacing
from ..layouts import LAYOUTS, LayoutPreset, resolve_frame, resolve_legend
from ..plot_spec import (DEFAULT_BARS, DEFAULT_FRAME, DEFAULT_LEGEND, DEFAULT_LINES, DEFAULT_SCATTER, DEFAULT_TICKS,
                         Appearance, AxesFormatter, BarSpec, ColorbarStyle,
                         CurveBase, DrawnFigure, Figures, FigureSpec, LineSpec, LineStyle, ScatterSpec, figure_label)
from ..style import (colorbar_values, css_font_family, font_names, mark_mapped, remember_fill, translate_bar_style,
                     translate_color, translate_colorbar, translate_figsize, translate_frame, translate_legend_style,
                     translate_line_style, translate_points, translate_scatter_style, translate_ticks)
from . import ReadOnlyAfterInit
from .bar_layout import stack_bottoms
from .plotly_styles import _ERRORS_TRACE_ATTR, apply_axis, apply_frame, apply_log_format

# 滑块模式：single 每档只显示一条曲线；cumulative 每档累加显示到当前曲线
type SliderMode = Literal['single', 'cumulative']

# 线挂的轴（CurveBase.axis）→ Plotly 配置里的纵轴名、trace 上的 yaxis 引用
_Y_AXIS = {'left': 'yaxis', 'right': 'yaxis2'}
# 颜色映射共用的颜色轴（layout.coloraxis）；DrawnFigure.axes['colorbar'] 就是这个名字
_COLORAXIS = 'coloraxis'


def _text_width(text: str, font_px: float) -> float:
    """估算一行文字的宽度（像素）：中日韩等全角字符约一个字号宽，其余约 0.6 个字号。"""
    return sum(font_px if unicodedata.east_asian_width(char) in 'WF' else 0.6 * font_px for char in text)
_TRACE_Y = {'left': 'y', 'right': 'y2'}
# 排版预设 / 计划里的轴名（'x'、'y'、'y2'）→ Plotly 配置里的轴名
_LAYOUT_AXIS = {'x': 'xaxis', 'y': 'yaxis', 'y2': 'yaxis2'}


def _artists_of(spec_type: type, axis: str, curves: Sequence[CurveBase], artists: list) -> list:
    """这根轴上某种画法（*spec_type*，如 `LineSpec`）的 trace，按绘制顺序（与 matplotlib 后端的同名函数一致）。"""
    return [artist for curve, artist in zip(curves, artists) if curve.axis == axis and isinstance(curve, spec_type)]


@dataclass(frozen=True)
class PlotlyPages:
    """
    `PlotlyFigures.add_page_slider` 的结果：按翻页顺序排好的各页。

    两种模式的显示方式不同：

    - ``'single'``：浏览器一次显示一张独立图，每页保留自身的坐标轴、单位、字体和尺寸。
      用 `save` 存成翻页网页。
    - ``'cumulative'``：各页重画进一张合成图 *fig*，第 i 档把第 0～i 页叠在同一套坐标轴上。

    Parameters
    ----------
    keys : tuple
        各页的图键，按翻页顺序排列。
    labels : tuple of str
        各页的名字（组名或样品名，没有名字时用图键），显示在翻页控件上。
    mode : {'single', 'cumulative'}
        翻页模式。
    figures : tuple of `plotly.graph_objects.Figure`
        各页的独立图，就是结果容器里的图本身，不是副本。
    fig : `plotly.graph_objects.Figure` or None
        累积模式的合成图（带翻页滑块，新画的，和各页的独立图互不影响）；单页模式为 None。

    Examples
    --------
    >>> pages = DataPlotter(data, backend='plotly').plot(by='sample').add_page_slider()
    >>> pages.save('pages.html')
    """
    keys: tuple[str | int, ...]
    labels: tuple[str, ...]
    mode: SliderMode
    figures: tuple[go.Figure, ...]
    fig: go.Figure | None = None

    def save(self, path: str | os.PathLike, *, initial_page: str | int | None = None) -> Path:
        """
        保存成一个网页：单页模式是翻页网页，累积模式是那张合成图。同名文件会被覆盖。

        Parameters
        ----------
        path : str or PathLike
            文件路径，扩展名是 ``.html``。
        initial_page : str or int, optional
            打开时显示的页，按图键指定；省略时是第一页。

        Returns
        -------
        Path
            写出的文件路径。

        Raises
        ------
        ValueError
            扩展名不是 ``.html`` （``save.plotly_suffix``）。
        KeyError
            没有 *initial_page* 这一页。

        See Also
        --------
        ~plotlib.html_export.write_fit_html : 还可以加侧栏、改标题。

        Examples
        --------
        >>> pages = DataPlotter(data, backend='plotly').plot(by='sample').add_page_slider()
        >>> pages.save('pages.html', initial_page=2)
        """
        path = Path(path)
        _save_html(self, path, initial_page=initial_page)
        return path


def _legend_entry(curve: CurveBase) -> dict:
    """图例文字为 None 的曲线或柱状图系列不进图例；其余照 Plotly 默认（不写 showlegend，保持原有输出）。"""
    return {} if curve.label is not None else {'showlegend': False}


def _check_html(path: Path) -> None:
    """Plotly 图只存 HTML，静态图片用 Matplotlib 后端画。"""
    if path.suffix.lower() not in ('.html', '.htm'):
        raise PlotlibValueError('save.plotly_suffix', path=path)


def _save_html(fig: go.Figure | PlotlyPages, path: Path, *, title: str | None = None,
               initial_page: str | int | None = None) -> None:
    """写成随窗口缩放的网页。"""
    from ..html_export import build_fit_html

    _check_html(path)
    page = build_fit_html(fig, title=title, initial_page=initial_page)
    with replacing(path) as temporary:
        temporary.write_text(page, encoding='utf-8')


def _figure_settings(drawn: DrawnFigure) -> dict[str, Any]:
    """
    合成翻页图时只能取一份的整张图层面的设置 ``{名字: 值}``：后端、图尺寸、回调，以及计划的版式、单位、负号轴和颜色条。
    名字是 `~plotlib.plot_spec.DrawnFigure` 或 `~plotlib.plot_spec.FigureSpec` 的属性名，报错时列出不同的那几项。
    """
    spec = drawn.spec
    return {'renderer': drawn.renderer, 'figsize': drawn.figsize, 'formatters': drawn.formatters,
            'figure_formatter': drawn.figure_formatter, 'layout': spec.layout, 'x_unit': spec.x_unit,
            'y_unit': spec.y_unit, 'y2_unit': spec.y2_unit, 'neglog': spec.neglog, 'colorbar': spec.colorbar}


class PlotlyFigures(Figures):
    """
    Plotly 后端的绘图结果。

    `~plotlib.plotter.DataPlotter` 的绘图方法在 ``backend='plotly'`` 时返回它。
    按图键取 `~plotlib.plot_spec.DrawnFigure`，用法见 `~plotlib.plot_spec.Figures`。
    每个图键是一张独立的图；只有一张图时可以加曲线滑块，多张图可以用 `add_page_slider` 翻页显示。
    加过曲线滑块的图，用 `replaced` 换成编辑重画的图时，会按原来的模式和格式回调自动补装滑块。

    Examples
    --------
    >>> figures = DataPlotter(data, backend='plotly').plot()
    >>> fig = figures.add_slider(mode='single')
    """

    backend_name = 'plotly'

    def __init__(self, drawn: Mapping[str | int, DrawnFigure], *, origin: object = None):
        super().__init__(drawn, origin=origin)
        self._sliders: dict[str | int, tuple[SliderMode, Callable[[go.layout.Slider], object] | None]] = {}

    def replaced(self, key: str | int, drawn: DrawnFigure) -> Self:
        """
        返回把图 *key* 换成 *drawn* 的新容器，原容器不变，规则见 `~plotlib.plot_spec.Figures.replaced`。

        原来那张图加过曲线滑块时，在 *drawn* 上按原来的模式和格式回调补装（原地修改 *drawn* 的图），
        新容器也记着这个滑块，之后再换图照样补装。
        """
        new = super().replaced(key, drawn)
        new._sliders = dict(self._sliders)
        if key in self._sliders:
            mode, slider_formatter = self._sliders[key]
            renderer = cast(PlotlyBackend, drawn.renderer)
            renderer.add_slider(cast(go.Figure, drawn.fig), mode, slider_formatter, curves=drawn.artists)
        return new

    def add_slider(self, mode: SliderMode = 'cumulative',
                   slider_formatter: Callable[[go.layout.Slider], object] | None = None) -> go.Figure:
        """
        为唯一的那张图添加曲线滑块，每个档位对应一条曲线。

        滑块只控制绘图计划中的曲线。通过 ``figure_formatter`` 添加的参考线保留自身的可见性。
        多张图请用 `add_page_slider`。

        Parameters
        ----------
        mode : {'cumulative', 'single'}, default: 'cumulative'
            ``'cumulative'``：每档显示第一条到当前这条线；``'single'``：每档只显示当前这条线。
        slider_formatter : callable, optional
            ``slider_formatter(slider)``，接收安装好的 ``plotly.graph_objects.layout.Slider`` 并原地修改，
            在默认外观之后执行（如改当前值的前缀）。

        Returns
        -------
        `plotly.graph_objects.Figure`
            容器里那张图，原地加上滑块，可直接交给 `plotlib.html_export.write_fit_html`。
            重复调用只保留一个滑块。

        Raises
        ------
        RuntimeError
            容器里不止一张图，或是柱状图。
        ValueError
            *mode* 不是受支持的模式。

        Examples
        --------
        >>> fig = DataPlotter(data, backend='plotly').plot().add_slider(mode='single')
        """
        self._check_curves()
        if len(self) != 1:
            raise PlotlibRuntimeError('plotter.slider_pages', count=len(self))
        [(key, drawn)] = self.items()
        renderer = cast(PlotlyBackend, drawn.renderer)
        fig = renderer.add_slider(cast(go.Figure, drawn.fig), mode, slider_formatter, curves=drawn.artists)
        self._sliders[key] = (mode, slider_formatter)       # 换图（replaced）时按同样的设置补装
        return fig

    def add_page_slider(self, mode: SliderMode = 'single',
                        slider_formatter: Callable[[go.layout.Slider], object] | None = None) -> PlotlyPages:
        """
        按页排好各张图，用于翻页显示，每页一档。

        - ``'single'``：不合成，每页显示容器里那张独立的图。交给 `~plotlib.html_export.write_fit_html`
          输出翻页网页，翻页条在网页底部，一次显示一页。各页的设置可以不同。
        - ``'cumulative'``：把各张图重画进一个新图，加 Plotly 翻页滑块，第 i 档显示第 0～i 页。
          档位标签为组名或样品名，切换时更新图标题和图例标题。
          各页之外的轨迹（例如整图回调添加的参考线）保留自身的可见性。

        两种模式都不改动容器里的图。

        Parameters
        ----------
        mode : {'single', 'cumulative'}, default: 'single'
            翻页模式。
        slider_formatter : callable, optional
            ``slider_formatter(slider)``，接收安装好的 Plotly 滑块并原地修改，在默认外观之后执行，
            当前值默认无前缀。只用于 ``'cumulative'``；单页模式的翻页条是网页控件，外观由模板统一。

        Returns
        -------
        PlotlyPages
            各页的键、名字和图；累积模式另有合成图 ``fig``。

        Raises
        ------
        RuntimeError
            容器是空的；只有一张图（请用 `add_slider`）；或是柱状图。
        ValueError
            *mode* 不是受支持的模式；单页模式传了 *slider_formatter*；
            累积模式下有页的整图设置与第一页不兼容，错误键为 ``figures.page_mismatch``。
            错误参数 ``pages`` 给出这些页的图键，``fields`` 给出不同的设置名，如 ``'figsize'``、``'x_unit'``。

        Notes
        -----
        累积模式的合成图只有一套坐标轴和外观，所以各页的后端、图尺寸、轴回调、整图回调，
        以及计划的版式、单位、负号轴和颜色条必须相同，合成时取第一页的。
        各回调对合成图再执行一次，线回调拿到这根轴上所有页的 trace。

        单图编辑（`~plotlib.figure_editor.FigureEditor`）后用 `replaced` 把改过的页换进容器，
        再调一次本方法重新合成。成员、行数、曲线样式、图例文字、图名和图例标题是逐页的，照常合成；
        尺寸、色带、外观、轴、轴标题或颜色条出现页间差异时，可用独立翻页保留各页设置。

        Examples
        --------
        >>> pages = DataPlotter(data, backend='plotly').plot(by='sample').add_page_slider()
        >>> write_fit_html(pages, 'pages.html')
        >>> stacked = DataPlotter(data, backend='plotly').plot(by='sample').add_page_slider('cumulative')
        >>> stacked.fig.show()
        """
        self._check_curves()
        if not self:
            raise PlotlibRuntimeError('figures.page_slider_empty')
        if len(self) == 1:
            raise PlotlibRuntimeError('plotter.page_slider_single')
        if mode not in ('single', 'cumulative'):
            raise PlotlibValueError('backends.slider_mode', value=mode)
        keys = tuple(self)
        pages = list(self.values())
        labels = tuple(figure_label(page.spec) for page in pages)
        figures = tuple(cast(go.Figure, page.fig) for page in pages)
        if mode == 'single':
            if slider_formatter is not None:
                raise PlotlibValueError('figures.page_slider_formatter')
            return PlotlyPages(keys=keys, labels=labels, mode=mode, figures=figures)

        first = pages[0]
        shared = _figure_settings(first)
        differing: list[str | int] = []
        fields: set[str] = set()
        for key, page in zip(keys[1:], pages[1:]):
            names = {name for name, value in _figure_settings(page).items() if value != shared[name]}
            if names:
                differing.append(key)
                fields |= names
        if differing:
            raise PlotlibValueError('figures.page_mismatch', pages=differing, first=keys[0],
                                    fields=[name for name in shared if name in fields])
        renderer = cast(PlotlyBackend, first.renderer)
        merged = renderer.draw_pages([page.spec for page in pages], first.figsize, first.formatters,
                                     first.figure_formatter)
        return PlotlyPages(keys=keys, labels=labels, mode=mode, figures=figures,
                           fig=renderer.add_page_slider(merged, mode, slider_formatter))

    def _check_curves(self) -> None:
        """两种滑块都按样品切换曲线，柱状图的系列不一定是样品，不支持。"""
        if any(drawn.spec.layout == 'bars' for drawn in self.values()):
            raise PlotlibRuntimeError('plotter.slider_bars')


class PlotlyBackend(ReadOnlyAfterInit):
    """
    渲染交互图，并在同一个 Figure 中支持多页显示。

    ``DataPlotter(backend='plotly')`` 通过 `plotlib.backends.get_backend` 创建该后端。

    Parameters
    ----------
    appearance : Appearance
        全局外观，翻译成 Plotly 模板。
    cmap : str, optional
        Plotly 色带名（不区分大小写）；None 用 ``'plasma'``。

    Attributes
    ----------
    name : str
        ``'plotly'``。
    dpi : float
        把磅、英寸换成像素用的分辨率，也记在每张图的 ``fig.layout.meta['dpi']`` 里。
    template : `plotly.graph_objects.layout.Template`
        所有图共用的外观模板（字体、轴线、刻度、图例、默认线宽）。
    line_width : float
        全局线宽（像素），换算自定义虚线的段长用。
    cmap_name : str
        色带名，即构造时的 *cmap*，没指定时为 ``'plasma'``。
    """

    name = 'plotly'

    def __init__(self, appearance: Appearance, cmap: str | None = None):
        """
        根据全局外观创建 Plotly 模板，并解析色带名称。

        渲染时，边框和图例样式还会合并版式预设。
        """
        self.appearance = appearance
        self.dpi = appearance.dpi
        px = lambda points: translate_points(points, self.dpi, 'plotly')      # noqa: E731  磅 → 像素
        # 自定义虚线的段长按线宽换算成像素：模板线宽和换算用同一个值
        self.line_width = px(DEFAULT_LINES.updated(appearance.lines).width)
        self.template = self._create_template(appearance, px)
        self.cmap_name = 'plasma' if cmap is None else cmap
        self.cmap = plyc.get_colorscale(self.cmap_name)
        self._seal()

    # ========================================================================
    # 渲染入口
    # ========================================================================

    def draw(self, spec: FigureSpec, figsize: tuple,
             formatters: dict[str, AxesFormatter] | None = None,
             figure_formatter: Callable[[Any, dict[str, Any]], Any] | None = None) -> DrawnFigure:
        """
        按一张计划画一个 Figure，即只有一页的 `draw_pages`。

        Parameters
        ----------
        spec : FigureSpec
            这张图的计划。
        figsize : tuple of (float, float)
            图尺寸（英寸），按 dpi 换成像素。
        formatters : dict, optional
            按轴分组的用户回调，调用形状与 matplotlib 对应：坐标轴 ``(轴名, fig)``、
            线条（这根轴的 trace 列表）、图例 ``[fig.layout.legend]`` （只有左轴有）。
        figure_formatter : callable, optional
            ``figure_formatter(fig, axes)``，``axes`` 是全部轴名 ``{'left': 'yaxis', 'right': 'yaxis2'}``。

        Returns
        -------
        DrawnFigure
            这张图的结果。
        """
        return self.draw_pages([spec], figsize, formatters, figure_formatter)[0]

    def draw_pages(self, specs: list[FigureSpec], figsize: tuple,
                   formatters: dict[str, AxesFormatter] | None = None,
                   figure_formatter: Callable[[Any, dict[str, Any]], Any] | None = None) -> list[DrawnFigure]:
        """
        在同一个 Figure 中渲染多张图，每张图对应一页。

        初始显示第一页，可用 `add_page_slider` 切换页面。

        Parameters
        ----------
        specs : list of FigureSpec
            同一次计划生成的多张图。
        figsize, formatters, figure_formatter
            同 `draw`。

        Returns
        -------
        list of DrawnFigure
            每页一个，``fig`` 和 ``axes`` 各页共用，``artists`` 只有这一页的 trace。

        Raises
        ------
        ValueError
            计划里的版式或画法不认识；或给右轴配了图例回调。

        Notes
        -----
        各页共用坐标轴、单位、版式和负对数设置。初始化时采用第一页的版式和图例标题。
        回调针对共用 Figure 执行，线条回调接收相应坐标轴上各页的轨迹。
        """
        formatters = formatters or {}
        for spec in specs:
            if spec.layout not in LAYOUTS:
                raise PlotlibValueError('backends.layout_unknown', value=spec.layout, choices=', '.join(LAYOUTS))

        first = specs[0]
        preset = LAYOUTS[first.layout]
        width, height = translate_figsize(figsize, self.dpi, 'plotly')
        # 将 DPI 保存到布局元数据，供格式化回调换算尺寸。
        fig = go.Figure(layout=dict(template=self.template, width=width, height=height, meta={'dpi': self.dpi}))
        axes = {'left': _Y_AXIS['left']}
        if any(curve.axis == 'right' for spec in specs for curve in spec.curves):
            axes['right'] = _Y_AXIS['right']

        # 颜色映射：一次绘图的各页共用同一个颜色条（范围在计划里已统一）
        colorbar = next((spec.colorbar for spec in specs if spec.colorbar is not None), None)
        pages = []      # 每页的 trace，与这页的 spec.curves 一一对应
        for page, spec in enumerate(specs):
            artists = [self._draw_curve(fig, curve, preset, colorbar) for curve in spec.curves]
            bar_pairs = [(curve, artist) for curve, artist in zip(spec.curves, artists) if isinstance(curve, BarSpec)]
            if bar_pairs:
                self._stack_errors(fig, [bar for bar, _ in bar_pairs], [artist for _, artist in bar_pairs])
            for artist in artists:
                artist.visible = (page == 0)        # 刚画完只显示第一页
            pages.append(artists)

        curves = [curve for spec in specs for curve in spec.curves]
        artists = [artist for page_artists in pages for artist in page_artists]
        self._apply_layout(fig, axes, first, preset)
        bars = [curve for curve in first.curves if isinstance(curve, BarSpec)]
        if bars:
            self._apply_bar_layout(fig, bars)
        self._apply_optional_formatters(fig, axes, curves, artists, formatters)
        # 根据各轴回调后的布局放置共享颜色条，再执行整图回调。
        shown = dict(axes)
        if colorbar is not None:
            # 预留空间时考虑当前图例及翻页后的标题。
            legend_texts = [str(trace.name or '') for trace in artists]
            legend_texts.append(str(fig.layout['legend'].to_plotly_json().get('title', {}).get('text') or ''))
            legend_texts += [spec.legend_title for spec in specs if spec.legend_title]
            self._apply_colorbar(fig, colorbar, right_axis='right' in axes, legend_texts=legend_texts)
            shown['colorbar'] = _COLORAXIS
        self._apply_figure_formatter(fig, shown, figure_formatter)
        self._apply_neglog_formatter(fig, axes, first)
        # 根据回调完成后的设置处理对数轴的显式格式与次刻度标签。
        for axis_name in ('xaxis', *axes.values()):
            apply_log_format(fig, axis_name)

        return [DrawnFigure(spec=spec, fig=fig, axes=shown, artists=page_artists, renderer=self, figsize=figsize,
                            formatters=dict(formatters), figure_formatter=figure_formatter)
                for spec, page_artists in zip(specs, pages)]

    @staticmethod
    def close(drawn: DrawnFigure) -> None:
        """Plotly 的图不占用图窗等资源，无需释放；和 Matplotlib 后端保持同一接口。"""
        _ = drawn

    def check_save(self, drawn: DrawnFigure, path: Path, *, dpi: float | None, transparent: bool) -> None:
        """
        检查文件类型和参数是否适合网页。

        Raises
        ------
        ValueError
            扩展名不是 ``.html`` （``save.plotly_suffix``）；写了只用于图片的参数（``save.plotly_options``）。
        """
        if dpi is not None or transparent:
            raise PlotlibValueError('save.plotly_options')
        _check_html(path)

    def save(self, drawn: DrawnFigure, path: Path, *, dpi: float | None, transparent: bool) -> None:
        """把图写成网页，标题用图名；参数已经过 `check_save` 检查。"""
        _save_html(drawn.fig, path, title=drawn.spec.name)

    @staticmethod
    def collect(drawn: Sequence[DrawnFigure], *, origin: object = None) -> PlotlyFigures:
        """
        把一次绘图画出的各张图按计划的键打包成结果容器。

        Parameters
        ----------
        drawn : sequence of DrawnFigure
            按计划顺序排列的各张图，每张是独立的 Figure。
        origin : object, optional
            产生这批结果的那次调用的冻结记录，容器只保存、不读取。

        Returns
        -------
        PlotlyFigures
        """
        return PlotlyFigures({page.spec.key: page for page in drawn}, origin=origin)

    # 渲染前按字号估算右轴和图外图例所占的宽度。
    # 右轴 =「刻度文字 N 个字符 + 一行轴标题（1.5 倍字号）」+ 刻度线和间隙；图外图例 = 最长一行文字 + 图例符号和边距
    _COLORBAR_XPAD = 10             # Plotly 颜色条的默认 xpad（像素）
    _RIGHT_AXIS_CHARS = 6
    _RIGHT_AXIS_EXTRA_PX = 12
    _LEGEND_SYMBOL_PX = 50

    def _apply_colorbar(self, fig: go.Figure, colorbar: ColorbarStyle, right_axis: bool, legend_texts: list[str]):
        """
        设置共享的颜色轴：色带、范围、颜色条标题（对数色标另有 10 的幂刻度）。

        在各轴回调后根据右轴和图例的宽度估算 ``xpad``，为绘图区右侧的颜色条预留空间。
        若右轴或图例文字较长，可在 *figure_formatter* 中调整 ``fig.layout.coloraxis.colorbar.xpad``。
        """
        coloraxis = translate_colorbar(colorbar, 'plotly')
        xpad = self._COLORBAR_XPAD
        if right_axis:
            font = translate_points(self.appearance.font_size, self.dpi, 'plotly')
            xpad += round(font * (0.6 * self._RIGHT_AXIS_CHARS + 1.5) + self._RIGHT_AXIS_EXTRA_PX)
        legend: dict = fig.layout['legend'].to_plotly_json()
        x = legend.get('x')
        if x is not None and x >= 1 and legend.get('xanchor') == 'left' and legend_texts:     # 图外右侧
            font = legend.get('font', {}).get('size') or translate_points(self.appearance.font_size, self.dpi, 'plotly')
            xpad += round(max(_text_width(text, font) for text in legend_texts) + self._LEGEND_SYMBOL_PX)
        coloraxis['colorbar']['xpad'] = xpad
        fig.update_layout(coloraxis=coloraxis)

    def _draw_curve(self, fig: go.Figure, curve: CurveBase, preset: LayoutPreset,
                    colorbar: ColorbarStyle | None = None):
        """
        按曲线的类型往 Figure 里加一条 trace，返回 Figure 里实际保存的那一个（``fig.data[-1]``，不是传入前的对象）。

        颜色、样式、所在的轴在画的时候一次给出（颜色由 ``_curve_color`` 给出，样式里写的颜色已算在里面）：

        - `LineSpec`：``mode='lines'`` 的 ``go.Scatter``。标记按「DataPlotter 全局 < 分组」叠加
          （全局标记只给折线，写进模板会连散点一起改）；有标记时改成 ``'lines+markers'``，标记才显示
          （matplotlib 不需要这一步）。线和点都写上颜色，否则点会用 Plotly 默认配色。
        - `ScatterSpec`：``mode='markers'`` 的 ``go.Scatter``。大小映射：``marker.size`` 是每个点的直径换成像素；
          颜色映射：填充和描边都按逐点数值指向共享的 ``coloraxis`` （对数色标用 log10 值），
          ``customdata`` 存原值，悬停显示它；悬停的标签（颜色通道的单位或颜色条标题）放在 ``meta`` 里，
          模板只引用 ``%{meta[0]}``，单位里的 ``%{...}`` 原样显示。颜色映射后一个点也不剩时放一个位置为 NaN 的占位点，
          图例条目和颜色条才不会消失。

        Raises
        ------
        ValueError
            不认识的曲线类型。
        """
        placement = {'yaxis': _TRACE_Y['right']} if curve.axis == 'right' else {}     # 右线挂右轴（也进图例）
        match curve:
            case LineSpec():
                color = self._curve_color(curve, preset)
                # 全局的标记和标记颜色在建 trace 时合并（模板对散点也生效，不放这两项）
                lines = self.appearance.lines
                style = LineStyle(marker=lines.marker, marker_color=lines.marker_color).updated(
                    replace(curve.style, color=None))
                native = translate_line_style(style, 'plotly', self.dpi, dash_width=self.line_width)
                mode = 'lines+markers' if 'marker_symbol' in native else 'lines'
                marker = dict(color=native.pop('marker_color', color))      # 写了标记颜色就用它，否则跟线色
                trace = go.Scatter(x=curve.x, y=curve.y, name=curve.label, mode=mode, **_legend_entry(curve),
                                   line=dict(color=color), marker=marker, **placement, **native)
            case ScatterSpec():
                # 显式应用散点默认样式，避免继承模板中的折线样式。
                style = DEFAULT_SCATTER.updated(replace(curve.style, color=None))
                mapped = curve.colors is not None and colorbar is not None
                color = None if mapped else self._curve_color(curve, preset)
                native = translate_scatter_style(style, 'plotly', self.dpi, fallback_color=color)
                if curve.sizes is not None:
                    native['marker_size'] = curve.sizes * self.dpi / 72     # 磅 → 像素
                x, y = curve.x, curve.y
                if curve.colors is not None and colorbar is not None:
                    colors = curve.colors
                    if not len(colors):
                        # NaN 位置保留图例和颜色条，同时避免显示占位点。
                        x, y = np.array([np.nan]), np.array([np.nan])
                        colors = np.array([(colorbar.limits or (0, 0))[0]], dtype=float)
                        if curve.sizes is not None:
                            native['marker_size'] = np.array([0.0])
                    values = colorbar_values(colors, colorbar, 'plotly')
                    label = curve.color_unit or colorbar.title
                    native.update(marker_color=values, marker_coloraxis=_COLORAXIS,
                                  marker_line_color=values, marker_line_coloraxis=_COLORAXIS,
                                  customdata=colors,
                                  hovertemplate=f'(%{{x}}, %{{y}})<br>{"%{meta[0]}: " if label else ""}%{{customdata}}'
                                                '<extra>%{fullData.name}</extra>')
                    if label:
                        # 标签经 meta 传入，不直接拼进模板：单位里的 %{...} 不会被当成模板替换掉；
                        # 标签、实体仍按 Plotly 的格式规则解释，和颜色条、坐标轴标题一致
                        native['meta'] = [label]
                trace = go.Scatter(x=x, y=y, name=curve.label, mode='markers', **_legend_entry(curve),
                                   **placement, **native)
                fig.add_trace(trace)
                remember_fill(fig.data[-1], color)      # add_trace 会复制，要记在 Figure 里那一个上
                mark_mapped(fig.data[-1], sizes=curve.sizes is not None, colors=mapped)
                return fig.data[-1]
            case BarSpec():
                trace = self._bar_trace(curve, preset)
            case _:
                raise PlotlibValueError('backends.curve_unknown', type=type(curve).__name__)
        fig.add_trace(trace)
        return fig.data[-1]

    def _bar_trace(self, bar: BarSpec, preset: LayoutPreset) -> go.Bar:
        """
        为单个系列创建柱状 trace。

        类别使用整数位置，以保留同名类别各自的柱位。Plotly 根据 ``barmode`` 排列各系列。
        描边色用于填充上方的纹理。``caps=False`` 时省略端帽，以免缺失误差显示为零误差。
        """
        style = DEFAULT_BARS.updated(replace(bar.style, color=None))
        if not bar.caps:
            style = replace(style, capsize=0)
        native = translate_bar_style(style, 'plotly', self.dpi)
        error_y = {key.removeprefix('error_y_'): native.pop(key) for key in list(native) if key.startswith('error_y_')}
        trace = go.Bar(x=list(range(len(bar.heights))), y=bar.heights, name=bar.label, **_legend_entry(bar),
                       hovertext=bar.categories, marker_color=self._curve_color(bar, preset),
                       marker_pattern_fillmode='overlay', **native)
        if bar.errors is not None and bar.mode == 'group':
            trace.error_y = dict(type='data', array=bar.errors, visible=True, **error_y)
        return trace

    def _stack_errors(self, fig: go.Figure, bars: list[BarSpec], traces: list):
        """
        在各堆叠段末端绘制误差棒。

        为每个有误差的系列创建一条透明散点 trace，以便在所有柱体上方显示完整的误差棒。
        该 trace 不进入图例或悬停提示。柱状 trace 保留其引用，供 `~plotlib.formatters.make_bar_formatter` 更新误差棒样式。
        """
        bottoms = stack_bottoms(bars)
        for bar, trace in zip(bars, traces):
            if bar.errors is None or bar.mode != 'stack':
                continue
            style = DEFAULT_BARS.updated(replace(bar.style, color=None))
            if not bar.caps:
                style = replace(style, capsize=0)
            native = translate_bar_style(style, 'plotly', self.dpi)
            error_y = {key.removeprefix('error_y_'): value for key, value in native.items() if key.startswith('error_y_')}
            fig.add_trace(go.Scatter(
                x=list(range(len(bar.heights))), y=bottoms[id(bar)] + np.asarray(bar.heights, dtype=float),
                mode='markers', marker=dict(opacity=0), name=bar.label, showlegend=False, hoverinfo='skip',
                error_y=dict(type='data', array=bar.errors, visible=True, **error_y)))
            setattr(trace, _ERRORS_TRACE_ATTR, fig.data[-1])     # add_trace 会复制对象，保留图中副本的引用。

    # ========================================================================
    # 曲线颜色和样式
    # ========================================================================

    def _curve_color(self, curve: LineSpec | ScatterSpec | BarSpec, preset: LayoutPreset) -> str | None:
        """
        算出一条线的最终颜色。

        优先级：分组写的颜色 > 色带位置 > 版式预设里这根轴的颜色 > Plotly 默认配色（返回 None）。
        与 matplotlib 后端的同名方法一致。
        """
        # translate_color / sample_colorscale 的返回类型标注较宽（含 matplotlib 用的元组），到 Plotly 实际总是字符串
        if curve.style.color is not None:
            return cast(str, translate_color(curve.style.color, 'plotly'))
        if curve.color_position is not None:
            return cast(str, plyc.sample_colorscale(self.cmap, [curve.color_position])[0])
        axis_style = preset.axes.get('y' if curve.axis == 'left' else 'y2')
        if axis_style is not None and axis_style.color is not None:
            return cast(str, translate_color(axis_style.color, 'plotly'))
        return None

    # ========================================================================
    # 版式应用
    # ========================================================================

    def _apply_layout(self, fig: go.Figure, axes: dict, spec: FigureSpec, preset: LayoutPreset):
        """
        按版式预设排版：图例、轴标题、右轴、各轴的刻度格式和着色、边框。

        图例和边框按「库默认 < 预设 < DataPlotter 全局」叠加。预设里的 ``margins`` 不用，
        Plotly 会自动给图外的图例留边；图例的 ``draggable`` 也不用，Plotly 的拖动是显示时的设置。
        """
        legend = translate_legend_style(resolve_legend(preset, self.appearance), 'plotly', self.dpi)
        # 单个系列也显示图例及其标题。
        fig.update_layout(legend=legend, showlegend=True, xaxis_title_text=spec.x_unit, yaxis_title_text=spec.y_unit)
        if spec.legend_title is not None:
            fig.update_layout(legend_title_text=spec.legend_title)
        if 'right' in axes:
            # 右轴与左轴共用 X 轴，并独立计算 Y 轴刻度。
            fig.update_layout(yaxis2=dict(overlaying='y', side='right', title_text=spec.y2_unit, tickmode='auto'))

        for axis_name, axis_style in preset.axes.items():
            apply_axis(fig, _LAYOUT_AXIS[axis_name], axis_style, 'x' if axis_name == 'x' else 'y')

        # 先创建右轴，再应用边框，避免左轴同时绘制右边框。
        frame = resolve_frame(preset, self.appearance)
        for axis_name in axes.values():
            apply_frame(fig, axis_name, frame)

    @staticmethod
    def _apply_bar_layout(fig: go.Figure, bars: list[BarSpec]):
        """
        柱状图的排列和类别刻度：并排 ``barmode='group'``、堆叠 ``'relative'`` （正负分开叠）；
        ``bargap = 1 - width``、``bargroupgap = 0``，一个类别里全部柱子占间距的 *width*，与 matplotlib 一致。
        X 轴用数字位置配类别文字，不画次刻度。

        带误差棒的堆叠图禁用图例显隐。隐藏一个系列会重新堆叠柱体，而单独绘制的误差棒仍使用已计算的位置。
        """
        bar = bars[0]
        fig.update_layout(barmode='group' if bar.mode == 'group' else 'relative', bargap=1 - bar.width, bargroupgap=0,
                          xaxis=dict(tickmode='array', tickvals=list(range(len(bar.categories))),
                                     ticktext=bar.categories, minor_ticks=''))
        if bar.mode == 'stack' and any(each.errors is not None for each in bars):
            fig.update_layout(legend_itemclick=False, legend_itemdoubleclick=False)

    # ========================================================================
    # 格式化回调和负对数刻度
    # ========================================================================

    @staticmethod
    def _apply_optional_formatters(fig: go.Figure, axes: dict, curves: Sequence[CurveBase], artists: list,
                                   formatters: dict[str, AxesFormatter]):
        """
        执行坐标轴、线条和散点回调，再执行整图图例回调。

        折线和散点回调分别接收当前轴上对应类型的 trace。
        Plotly 会随轨迹样式更新图例。图例回调通过左轴处理。

        Raises
        ------
        ValueError
            给左轴以外的轴配了图例回调。
        """
        fms = {axis: formatters.get(axis, AxesFormatter()) for axis in axes}
        for axis, axis_name in axes.items():
            fm = fms[axis]
            if fm.axes is not None:
                fm.axes(axis_name, fig)
            if fm.lines is not None:
                fm.lines(_artists_of(LineSpec, axis, curves, artists))
            if fm.scatter is not None:
                fm.scatter(_artists_of(ScatterSpec, axis, curves, artists))
            if fm.bars is not None:
                fm.bars(_artists_of(BarSpec, axis, curves, artists))

        for axis, fm in fms.items():
            if fm.legend is not None:
                if axis != 'left':
                    raise PlotlibValueError('layouts.no_legend')
                fm.legend([cast(go.Layout, fig.layout).legend])

    @staticmethod
    def _apply_figure_formatter(fig: go.Figure, axes: dict, figure_formatter):
        """调用整图回调：在各轴回调之后调用一次，传入图和全部轴名。"""
        if figure_formatter is not None:
            figure_formatter(fig, axes)

    @staticmethod
    def _apply_neglog_formatter(fig: go.Figure, axes: dict, spec: FigureSpec):
        """
        负对数：给对应的轴加负号前缀 ``tickprefix='-'`` （数据在计划里已取绝对值）。
        上轴 ``'x2'`` 目前还没有，跳过。
        """
        existing = {'x', 'y'} | ({'y2'} if 'right' in axes else set())
        for axis_name in spec.neglog & existing:
            fig.update_layout({_LAYOUT_AXIS[axis_name]: dict(tickprefix='-')})

    # ========================================================================
    # Figure 模板
    # ========================================================================

    @staticmethod
    def _create_template(appearance: Appearance, px) -> go.layout.Template:
        """
        生成所有图共用的外观模板：``layout`` 管字体、坐标轴和图例，``data`` 管各类 trace 的默认外观。

        字号、线宽、刻度来自 *appearance* （磅按 *px* 换成像素）；白底、黑色轴线、不画网格是固定风格。
        模板里的 ``xaxis`` / ``yaxis`` 对所有 X / Y 轴生效，包括右轴 ``yaxis2``。
        """
        font_size = px(appearance.font_size)
        # 将全局样式合并到库默认值中。
        lines = DEFAULT_LINES.updated(appearance.lines)
        legend = DEFAULT_LEGEND.updated(appearance.legend)
        ticks = translate_ticks(DEFAULT_TICKS.updated(appearance.ticks), 'plotly', appearance.dpi)
        ticks['minor'] = {**ticks.get('minor', {}), 'showgrid': False}
        axis_style = dict(
            title_font_size=font_size,
            title_font_weight=appearance.font_weight,
            # 轴线宽（FrameStyle）；上 / 右边框跟版式有关，画每张图时设 mirror（_apply_layout 里的 plotly_styles.apply_frame）
            showline=True, linecolor='black', mirror=False,
            linewidth=translate_frame(DEFAULT_FRAME.updated(appearance.frame), 'plotly', appearance.dpi)['linewidth'],
            tickcolor='black',
            showgrid=False, zeroline=False, automargin=True,
            **ticks,
        )
        # 折线标记和标记颜色在创建轨迹时设置，模板保留散点的默认标记。
        line = translate_line_style(replace(lines, marker=None, marker_color=None), 'plotly', appearance.dpi)
        return go.layout.Template(
            layout=go.Layout(
                font_family=css_font_family(font_names('font_family', appearance.font_family)),
                font_size=font_size,
                font_color='black',
                font_weight=appearance.font_weight,
                paper_bgcolor='white',
                plot_bgcolor='white',
                # 顶部留出标题位置；滑块会把标题改成当前曲线名。
                margin=dict(l=40, r=40, t=80, b=40),
                title_x=0.5,
                title_xanchor='center',
                title_font_size=font_size,
                xaxis=axis_style,
                yaxis=axis_style,
                legend=translate_legend_style(legend, 'plotly', appearance.dpi),
            ),
            data=dict(
                # 列表中的一项是一套默认样式，不是图中的第一条曲线；不指定颜色，让不同样品保留各自的配色。
                scatter=[go.Scatter(
                    **line,             # 线宽、线型、标记大小（LineStyle，磅 → 像素）
                    marker_symbol='circle',
                    connectgaps=False,
                )],
                bar=[go.Bar(marker_line_width=0)],
            ),
        )

    # ========================================================================
    # 交互滑块
    # ========================================================================

    _SLIDER_FONT_SIZE = 16  # 档位标签的字号，单位为像素。

    def add_slider(self, fig: go.Figure, mode: SliderMode = 'cumulative',
                   slider_formatter: Callable[[go.layout.Slider], object] | None = None,
                   curves: list | None = None) -> go.Figure:
        """
        为单页图添加曲线滑块并返回该图。滑块每档对应一条曲线，并更新图标题。

        Parameters
        ----------
        fig : `plotly.graph_objects.Figure`
            要加滑块的图。
        mode : {'cumulative', 'single'}, default: 'cumulative'
            ``'cumulative'``：每档显示第一条到当前这条线；``'single'``：每档只显示当前这条线。
        slider_formatter : callable, optional
            接收安装好的滑块并原地修改，在默认外观之后执行。
        curves : list of trace, optional
            滑块控制的轨迹。其余轨迹保留自身的可见性。省略时每条轨迹对应一个档位。

        Returns
        -------
        `plotly.graph_objects.Figure`
            传入的 *fig*。重复调用只保留一个滑块。

        Raises
        ------
        RuntimeError
            图里没有可以滑动的曲线。
        ValueError
            *mode* 不是受支持的模式。
        """
        # Plotly 的 data 类型标注较宽，在此明确它是 trace 元组；cast 不复制对象
        traces = cast(tuple[go.Scatter | go.Bar, ...], fig.data)
        indices = list(range(len(traces))) if curves is None else self._positions(fig, curves)
        if not indices:
            raise PlotlibRuntimeError('backends.slider_no_curves')
        names = [cast(str, traces[i].name) or str(i) for i in indices]
        steps = [(name, [i], {'title.text': name}) for i, name in zip(indices, names)]
        return self._install_slider(fig, steps, mode, 'Trace: ', slider_formatter)

    def add_page_slider(self, pages: list[DrawnFigure], mode: SliderMode = 'single',
                        slider_formatter: Callable[[go.layout.Slider], object] | None = None) -> go.Figure:
        """
        给 `draw_pages` 画出的多页图加翻页滑块：一页一档。原地修改并返回各页共用的 Figure。

        Parameters
        ----------
        pages : list of DrawnFigure
            `draw_pages` 的结果。
        mode : {'single', 'cumulative'}, default: 'single'
            ``'single'``：每档只显示当前页；``'cumulative'``：每档显示第一页到当前页。
        slider_formatter : callable, optional
            接收安装好的滑块并原地修改，在默认外观之后执行。

        Returns
        -------
        `plotly.graph_objects.Figure`
            各页共用的 Figure。

        Notes
        -----
        档位标签是每页的名字（``FigureSpec.name``，组名或样品名），没有名字时用 key。
        翻页时使用当前页的图标题和图例标题。档位标签可为组名或样品名，默认无前缀。
        """
        fig = cast(go.Figure, pages[0].fig)
        steps = []
        for page in pages:
            label = figure_label(page.spec)
            steps.append((label, self._positions(fig, page.artists),
                          {'title.text': label, 'legend.title.text': page.spec.legend_title or ''}))
        return self._install_slider(fig, steps, mode, '', slider_formatter)

    @staticmethod
    def _positions(fig: go.Figure, artists: list) -> list[int]:
        """这些 trace 在 ``fig.data`` 里的位置；滑块的 ``visible`` 列表按位置对应每条 trace。"""
        position = {id(trace): i for i, trace in enumerate(cast(tuple, fig.data))}
        return [position[id(artist)] for artist in artists]

    def _install_slider(self, fig: go.Figure, steps: list[tuple[str, list[int], dict]], mode: SliderMode,
                        prefix: str, slider_formatter) -> go.Figure:
        """
        两种滑块共用的安装过程。

        Parameters
        ----------
        fig : `plotly.graph_objects.Figure`
            要加滑块的图。
        steps : list of (str, list of int, dict)
            每一档的 ``(标签, 这一档的 trace 在 fig.data 里的位置, 翻到这一档时改的 layout)``。
            曲线滑块一档一条 trace，翻页滑块一档一页的 trace；其余过程完全一样。
        mode : {'single', 'cumulative'}
            每档只显示这一档的 trace，还是显示第 0 档到这一档的。
        prefix : str
            当前值前面的文字。
        slider_formatter : callable or None
            用户对滑块的最后修改。

        Notes
        -----
        未分配到档位的轨迹保留初始可见性，包括 ``'legendonly'``。
        通过 ``'legend.title.text'`` 等属性路径局部更新布局。
        """
        if mode not in ('single', 'cumulative'):
            raise PlotlibValueError('backends.slider_mode', value=mode)
        traces = cast(tuple[go.Scatter | go.Bar, ...], fig.data)
        managed = {i for _, idx, _ in steps for i in idx}
        # 保留轨迹的初始可见性，包括 'legendonly' 状态。
        kept = [True if trace.visible is None else trace.visible for trace in traces]

        def visible(step: int) -> list:
            """计算指定档位下各轨迹的可见性。"""
            shown = steps[step][1] if mode == 'single' else [i for _, idx, _ in steps[:step + 1] for i in idx]
            return [i in shown if i in managed else kept[i] for i in range(len(traces))]

        for trace, shown in zip(traces, visible(0)):
            trace.visible = shown
        slider_steps = [dict(method='update', label=label, args=[{'visible': visible(k)}, layout_update])
                        for k, (label, _, layout_update) in enumerate(steps)]

        # 将初始布局设为第一档。
        fig.update_layout(sliders=[go.layout.Slider(active=0, steps=slider_steps)])
        for path, value in steps[0][2].items():
            fig.layout[path] = value
        # 操作安装后的 Slider；Plotly 可能复制传入的原始对象
        installed = cast(tuple[go.layout.Slider, ...], cast(go.Layout, fig.layout).sliders)[0]
        labels = [label for label, _, _ in steps]
        self._apply_slider_format(installed, prefix, show_labels=self._slider_labels_fit(fig, labels))
        if slider_formatter is not None:
            slider_formatter(installed)
        return fig

    def _slider_labels_fit(self, fig: go.Figure, labels: list[str]) -> bool:
        """
        估算滑块档位标签是否有足够空间。

        用 `_text_width` 估算最长标签的宽度（中日韩等全角字符按一个字号宽），并与相邻档位间距比较。
        """
        if len(labels) <= 1:
            return True
        width = cast(float, cast(go.Layout, fig.layout).width or 700)
        spacing = width * 0.9 / (len(labels) - 1)
        return max(_text_width(label, self._SLIDER_FONT_SIZE) for label in labels) <= spacing

    def _apply_slider_format(self, slider: go.layout.Slider, prefix: str, show_labels: bool = True):
        """
        原地设置滑块的默认外观。

        *prefix* 是当前值前的文字（曲线滑块为 ``'Trace: '``，翻页滑块不加）。*show_labels* 为 False 时
        档位标签透明（仍占位置），名字由当前值和标题显示。
        """
        slider.update(
            # 当前值：轨道左上方显示当前曲线名 / 页名
            currentvalue_prefix=prefix, currentvalue_font_size=20, currentvalue_font_color='black',
            currentvalue_xanchor='left', currentvalue_offset=14,
            # 档位标签与刻度：细刻度，避免一排粗黑线
            font_size=self._SLIDER_FONT_SIZE, font_color='black' if show_labels else 'rgba(0,0,0,0)',
            ticklen=5, tickwidth=1, tickcolor='#555555', minorticklen=3,
            # 位置：与绘图区等宽；pad_t 让出 X 轴刻度文字和轴标题的高度
            x=0, xanchor='left', len=1, lenmode='fraction', pad_t=110, pad_b=10, pad_l=0, pad_r=0,
            # 轨道与拖动块：浅灰细边框
            bgcolor='#f2f2f2', activebgcolor='#bdbdbd', bordercolor='#9e9e9e', borderwidth=1,
        )
