"""把 Plotly 图形包装成随宿主窗口等比缩放的 HTML。

页面可包含图形和侧栏。输出基于图形布局或主题里的固定尺寸，适用于独立查看或嵌入展示。

Notes
-----
页面模板 ``templates/ppt_fit_shell.html`` 将图表和可选侧栏放入固定尺寸的容器，
再根据窗口大小缩放并居中。导出过程仅读取 Figure 的尺寸和 HTML 表示。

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
from pathlib import Path
from string import Template
from typing import TYPE_CHECKING, Any

from .errors import PlotlibValueError
from .i18n import tr

if TYPE_CHECKING:
    import plotly.graph_objects as go

SHELL_TEMPLATE = Path(__file__).parent / "templates" / "ppt_fit_shell.html"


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
    fig: go.Figure,
    *,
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
    fig : `plotly.graph_objects.Figure`
        在布局或模板中指定固定像素宽高的图形。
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
        ``True`` 将 Plotly.js 内嵌到页面，``'cdn'`` 从 CDN 加载。
    config : dict or None, default: None
        传给 Plotly 的配置，可覆盖默认的 ``responsive=False``。

    Returns
    -------
    str
        包含图表、缩放脚本及可选侧栏的完整 HTML 页面。

    Raises
    ------
    ValueError
        图形缺少固定的像素宽度或高度。

    Examples
    --------
    >>> import plotly.graph_objects as go
    >>> from plotlib.html_export import build_fit_html
    >>> fig = go.Figure(layout={"width": 640, "height": 480})
    >>> page = build_fit_html(fig, title="样品曲线")
    >>> "<title>样品曲线</title>" in page
    True
    """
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


def write_fit_html(
    fig: go.Figure,
    path: str | Path,
    *,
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
    fig : `plotly.graph_objects.Figure`
        具有固定像素宽度和高度的图形。尺寸可以在布局或 Plotly 模板中设置。
    path : str or Path
        输出文件路径。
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
        图没有固定的 width / height。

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
        side_html=side_html,
        side_width=side_width,
        gap=gap,
        title=title,
        include_plotlyjs=include_plotlyjs,
        config=config,
    )
    path.write_text(page, encoding="utf-8")
    return path
