"""把 Plotly 图形包装成随宿主窗口等比缩放的 HTML。

页面可包含图形和侧栏。输出基于图形布局或主题里的固定尺寸，适用于独立查看或嵌入展示。
也可以传入翻页结果 `~plotlib.backends.plotly_backend.PlotlyPages`：单页模式输出翻页网页，
每页保持自己的尺寸和设置；累积模式输出那张合成图。

Notes
-----
页面模板 ``templates/ppt_fit_shell.html`` 将图表和可选侧栏放入固定尺寸的容器，
再根据窗口大小缩放并居中。导出过程仅读取 Figure 的尺寸和 HTML 表示。
翻页网页用 ``templates/pages_shell.html``：Plotly.js 只引入一份，打开时只画初始页，
其余页翻到时再画；翻页条在缩放容器外，固定在网页底部。

Examples
--------
>>> import plotly.graph_objects as go
>>> from plotlib.html_export import build_fit_html
>>> fig = go.Figure(go.Scatter(x=[0, 1, 2], y=[1, 3, 2]),
...                 layout={"width": 800, "height": 600})
>>> page = build_fit_html(fig, title="测量曲线", side_html="<p>样品 A</p>")
>>> "<title>测量曲线</title>" in page
True
"""
from __future__ import annotations

import html
import json
from pathlib import Path
from string import Template
from typing import TYPE_CHECKING, Any

from . import i18n
from .errors import PlotlibKeyError, PlotlibValueError
from .i18n import tr

if TYPE_CHECKING:
    import plotly.graph_objects as go

    from .backends.plotly_backend import PlotlyPages

SHELL_TEMPLATE = Path(__file__).parent / "templates" / "ppt_fit_shell.html"
PAGES_TEMPLATE = Path(__file__).parent / "templates" / "pages_shell.html"


def figure_size(fig: go.Figure) -> tuple[int, int]:
    """读取 Plotly 图形的固定像素尺寸。

    宽度和高度分别优先取布局值，缺省时取布局模板中的对应值。

    Parameters
    ----------
    fig : plotly.graph_objects.Figure
        提供布局及其模板的图形。

    Returns
    -------
    tuple of int
        依次为宽度和高度，单位为像素。

    Raises
    ------
    ValueError
        布局和模板未提供计算所需的宽度或高度。

    Examples
    --------
    >>> import plotly.graph_objects as go
    >>> figure_size(go.Figure(layout={"width": 800, "height": 600}))
    (800, 600)
    """
    layout: dict[str, Any] = fig.layout.to_plotly_json()
    template = layout.get("template") or {}
    template_layout = template.get("layout", {}) if isinstance(template, dict) else {}
    width = layout.get("width") or template_layout.get("width")
    height = layout.get("height") or template_layout.get("height")
    if not (width and height):
        raise PlotlibValueError('html_export.size_required')
    return int(width), int(height)


def build_fit_html(
    fig: go.Figure | PlotlyPages,
    *,
    initial_page: str | int | None = None,
    side_html: str | None = None,
    side_width: int = 300,
    gap: int = 24,
    title: str | None = None,
    include_plotlyjs: bool | str = True,
    config: dict | None = None,
) -> str:
    """
    返回随窗口等比缩放的完整 HTML 页面。

    默认关闭 Plotly 的 ``responsive``，由页面容器统一缩放图表和侧栏。

    Parameters
    ----------
    fig : `plotly.graph_objects.Figure` or PlotlyPages
        在布局或模板中指定固定像素宽高的图形；或 `~plotlib.backends.plotly_backend.PlotlyFigures.add_page_slider`
        的翻页结果。单页模式输出翻页网页，每页按自己的尺寸缩放，底部翻页条显示页名和页码；
        累积模式输出那张合成图。
    initial_page : str or int, optional
        打开时显示的页，按原图键指定。只用于翻页结果，省略时从第一页开始。
    side_html : str or None, default: None
        右侧面板的 HTML 片段。省略时只显示图表。
    side_width : int, default: 300
        侧栏宽度，单位为逻辑像素。
    gap : int, default: 24
        图与侧栏的间距，单位为逻辑像素。
    title : str or None, default: None
        网页标题。省略或传入 None 时，按照 `~plotlib.set_language` 设定的语言
        使用「Plotly figure」或「Plotly 图表」。显式传入的标题按文本写入。
    include_plotlyjs : bool or str, default: True
        ``True`` 将 Plotly.js 内嵌到页面，``'cdn'`` 从 CDN 加载，``'directory'`` 引用同目录的
        ``plotly.min.js``，以 ``.js`` 结尾的字符串作为脚本地址。翻页网页也只引入一份。
    config : dict or None, default: None
        传给 Plotly 的配置，可覆盖默认的 ``responsive=False``。

    Returns
    -------
    str
        包含图表、缩放脚本及可选侧栏的完整 HTML 页面。

    Raises
    ------
    ValueError
        图形缺少固定的像素宽度或高度；*fig* 是单张图却给了 *initial_page*。
    KeyError
        *initial_page* 不是翻页结果里的图键。

    Examples
    --------
    >>> import plotly.graph_objects as go
    >>> from plotlib.html_export import build_fit_html
    >>> fig = go.Figure(layout={"width": 640, "height": 480})
    >>> page = build_fit_html(fig, title="样品曲线")
    >>> "<title>样品曲线</title>" in page
    True

    翻页结果打开时停在样品 2：

    >>> pages = DataPlotter(data, backend='plotly').plot(Layer(1, 2), by='sample').add_page_slider()
    >>> page = build_fit_html(pages, initial_page=2)
    """
    from .backends.plotly_backend import PlotlyPages

    if isinstance(fig, PlotlyPages):
        index = _page_index(fig, initial_page)
        if fig.fig is None:
            return _pages_html(fig, index, side_html=side_html, side_width=side_width, gap=gap, title=title,
                               include_plotlyjs=include_plotlyjs, config=config)
        fig = _turned_to(fig.fig, index)
    elif initial_page is not None:
        raise PlotlibValueError('html_export.initial_page_figure')

    plot_width, plot_height = figure_size(fig)

    plot_config = {"responsive": False, **(config or {})}
    plot_html = fig.to_html(
        full_html=False, include_plotlyjs=include_plotlyjs, config=plot_config,
    )

    # 侧栏和间距仅在提供侧栏内容时计入容器宽度。
    if side_html:
        canvas_width = plot_width + gap + side_width
        side_block = f'    <div id="fit-side">\n{side_html}\n    </div>'
    else:
        canvas_width, gap, side_block = plot_width, 0, ""

    shell = Template(SHELL_TEMPLATE.read_text(encoding="utf-8"))
    return shell.substitute(
        lang=i18n._language,     # 网页的语言和导出时的库语言一致
        title=html.escape(tr('html_export.default_title') if title is None else title),
        canvas_width=canvas_width,
        canvas_height=plot_height,
        plot_width=plot_width,
        plot_height=plot_height,
        side_width=side_width,
        gap=gap,
        plot_html=plot_html,
        side_block=side_block,
    )


def _page_index(pages: PlotlyPages, initial_page: str | int | None) -> int:
    """初始页在翻页结果里的序号；没给时是第一页。"""
    if initial_page is None:
        return 0
    if isinstance(initial_page, bool) or initial_page not in pages.keys:     # True == 1，但布尔值不是图键
        raise PlotlibKeyError('figures.unknown_key', figure=initial_page, keys=list(pages.keys))
    return pages.keys.index(initial_page)


def _turned_to(fig: go.Figure, index: int) -> go.Figure:
    """累积翻页的合成图停在第 *index* 档的副本：按这一档设好曲线显隐、标题和图例标题，原图不变。"""
    if index == 0:
        return fig     # 合成图画完就停在第 0 档
    import plotly.graph_objects as go

    turned = go.Figure(fig)
    slider: Any = turned.layout['sliders'][0]      # Plotly 的 layout 类型标注过宽
    step = slider.steps[index]
    for trace, visible in zip(turned.data, step.args[0]['visible']):
        trace.visible = visible
    turned.plotly_relayout(dict(step.args[1]))
    slider.active = index
    return turned


def _script_json(value: str) -> str:
    """放进 ``<script>`` 的 JSON 文本：``</`` 写成 ``<\\/``（JSON 里等价），避免提前结束脚本块。"""
    return value.replace('</', '<\\/')


def _plotlyjs_tag(include_plotlyjs: bool | str) -> str:
    """引入 Plotly.js 的脚本标签，取值含义和 ``Figure.to_html`` 的 *include_plotlyjs* 相同。"""
    from plotly.offline import get_plotlyjs, get_plotlyjs_version

    config = "<script>window.PlotlyConfig = {MathJaxConfig: 'local'};</script>\n"
    if isinstance(include_plotlyjs, str):
        option = include_plotlyjs.lower()
        source = {'cdn': f'https://cdn.plot.ly/plotly-{get_plotlyjs_version()}.min.js',
                  'directory': 'plotly.min.js'}.get(option)
        if source is None and option.endswith('.js'):
            source = include_plotlyjs
        if source is not None:
            return config + f'<script charset="utf-8" src="{html.escape(source)}"></script>'
    if include_plotlyjs:
        return config + f'<script>{get_plotlyjs()}</script>'
    return ''


def _pages_html(pages: PlotlyPages, index: int, *, side_html: str | None, side_width: int, gap: int,
                title: str | None, include_plotlyjs: bool | str, config: dict | None) -> str:
    """单页翻页的网页：各页的图数据写进页面，打开时只画初始页，其余页翻到时再画。"""
    from plotly.utils import PlotlyJSONEncoder

    items = []
    for label, figure in zip(pages.labels, pages.figures):
        width, height = figure_size(figure)
        items.append(f'{{"label": {json.dumps(label)}, "width": {width}, "height": {height}, '
                     f'"figure": {figure.to_json()}}}')
    texts = {'counter': tr('html_export.page_counter', current='{current}', total='{total}')}
    side_block = f'    <div id="fit-side">\n{side_html}\n    </div>' if side_html else ''

    shell = Template(PAGES_TEMPLATE.read_text(encoding="utf-8"))
    return shell.substitute(
        lang=i18n._language,
        title=html.escape(tr('html_export.default_title') if title is None else title),
        pager_name=html.escape(tr('html_export.pager_name')),
        plotlyjs=_plotlyjs_tag(include_plotlyjs),
        pages_json=_script_json('[' + ', '.join(items) + ']'),
        config_json=_script_json(json.dumps({"responsive": False, **(config or {})}, cls=PlotlyJSONEncoder)),
        text_json=_script_json(json.dumps(texts, ensure_ascii=False)),
        initial=index,
        side_width=side_width if side_html else 0,
        gap=gap if side_html else 0,
        side_block=side_block,
    )


def write_fit_html(
    fig: go.Figure | PlotlyPages,
    path: str | Path,
    *,
    initial_page: str | int | None = None,
    side_html: str | None = None,
    side_width: int = 300,
    gap: int = 24,
    title: str | None = None,
    include_plotlyjs: bool | str = True,
    config: dict | None = None,
) -> Path:
    """
    导出随窗口等比缩放的 HTML 文件。

    Parameters
    ----------
    fig : `plotly.graph_objects.Figure` or PlotlyPages
        具有固定像素宽度和高度的图形，尺寸可以在布局或 Plotly 模板中设置；或翻页结果，
        单页模式写出翻页网页，累积模式写出合成图（见 `build_fit_html`）。
    path : str or Path
        输出文件路径。
    initial_page : str or int, optional
        打开时显示的页（图键），只用于翻页结果；省略时显示第一页。
    side_html : str, optional
        右侧面板的 HTML 片段，可包含 ``<style>`` 和 ``<script>``。
        面板脚本可通过 ``.plotly-graph-div`` 选择图形。
    side_width : int, default: 300
        面板宽度（逻辑像素）。
    gap : int, default: 24
        图与面板之间的间距（逻辑像素）。
    title : str or None, default: None
        网页标题，按文本写入。省略或传入 None 时，按照 `~plotlib.set_language` 设定的语言
        使用「Plotly figure」或「Plotly 图表」。
    include_plotlyjs : bool or str, default: True
        ``True`` 将 Plotly.js 内嵌到文件中，支持离线打开。``'cdn'`` 从 CDN 加载。
    config : dict, optional
        传递给 Plotly 的配置，可覆盖默认的 ``{"responsive": False}``。

    Returns
    -------
    Path
        写出的文件路径。

    Raises
    ------
    ValueError
        图没有固定的 width / height；*fig* 是单张图却给了 *initial_page*。
    KeyError
        *initial_page* 不是翻页结果里的图键。

    Examples
    --------
    >>> from pathlib import Path
    >>> from tempfile import TemporaryDirectory
    >>> import plotly.graph_objects as go
    >>> from plotlib.html_export import write_fit_html
    >>> fig = go.Figure(go.Scatter(x=[0, 1], y=[1, 3]),
    ...                 layout={"width": 800, "height": 600})
    >>> with TemporaryDirectory() as folder:
    ...     path = write_fit_html(fig, Path(folder) / "curve.html", title="测量曲线")
    ...     path.is_file()
    True
    """
    path = Path(path)
    page = build_fit_html(
        fig,
        initial_page=initial_page,
        side_html=side_html,
        side_width=side_width,
        gap=gap,
        title=title,
        include_plotlyjs=include_plotlyjs,
        config=config,
    )
    path.write_text(page, encoding="utf-8")
    return path
