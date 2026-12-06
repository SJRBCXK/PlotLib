"""校验标准样式，并转换成 Matplotlib 或 Plotly 参数。

通用样式以点、英寸等约定单位表示。需要像素值的后端在翻译时用当前 DPI 换算。

分组、全局样式和格式化器使用同一套取值。渲染后端负责转换为绘图库的原生参数。

样式取值
--------
线型
    ``'solid'``、``'dash'``、``'dot'``、``'dashdot'``；或自定义虚线 ``(实线长, 空白长, ...)``：
    正数、偶数个，单位是线宽的倍数。
标记
    ``'circle'``、``'square'``、``'triangle-up'``、``'triangle-down'``、``'diamond'``、``'cross'``、``'x'``。
    折线和分组可用 ``'none'`` 隐藏折线标记。组样式用于散点时，``'none'`` 回退到默认散点标记。
颜色
    CSS 颜色名（W3C 标准的 148 个，不区分大小写）；六位色号 ``'#rrggbb'``；三个 0~255 的整数 ``(r, g, b)``。
纹理（柱状图）
    ``'slash'``、``'backslash'``、``'vertical'``、``'horizontal'``、``'cross'``、``'x'``、``'dot'``；
    ``'none'`` 清除纹理。纹理颜色跟随描边色，疏密用各后端的原生默认。

Notes
-----
``check_*`` 校验类型和取值，成功时返回 ``None``，失败时引发 `TypeError` 或 `ValueError`。
``translate_*`` 返回目标后端参数。Matplotlib 使用磅，Plotly 使用 ``磅 × dpi / 72`` 换算为像素。
"""
import math
import re
from collections.abc import Callable, Sequence
from numbers import Integral, Real
from typing import Any, Literal, overload

import numpy as np
# 使用 Matplotlib 的颜色表校验两个后端共用的 CSS 颜色名。
from matplotlib.colors import CSS4_COLORS, LogNorm, Normalize
from matplotlib.markers import MarkerStyle

from .errors import PlotlibTypeError, PlotlibValueError
from .i18n import join
from .plot_spec import (AxisStyle, BarStyle, ColorbarStyle, FrameStyle, LegendStyle, LineStyle, ScatterStyle,
                        TickStyle)

type Backend = Literal["matplotlib", "plotly"]

# 通用样式名称及其对应的后端原生值。
LINESTYLES: dict[str, dict[str, str]] = {
    'solid':   {'matplotlib': '-',  'plotly': 'solid'},
    'dash':    {'matplotlib': '--', 'plotly': 'dash'},
    'dot':     {'matplotlib': ':',  'plotly': 'dot'},
    'dashdot': {'matplotlib': '-.', 'plotly': 'dashdot'},
}

# 注意：'cross'、'x' 在 matplotlib 是细线，在 Plotly 是实心图形，外观略有不同。
MARKERS: dict[str, dict[str, str]] = {
    'circle':        {'matplotlib': 'o', 'plotly': 'circle'},
    'square':        {'matplotlib': 's', 'plotly': 'square'},
    'triangle-up':   {'matplotlib': '^', 'plotly': 'triangle-up'},
    'triangle-down': {'matplotlib': 'v', 'plotly': 'triangle-down'},
    'diamond':       {'matplotlib': 'D', 'plotly': 'diamond'},
    'cross':         {'matplotlib': '+', 'plotly': 'cross'},
    'x':             {'matplotlib': 'x', 'plotly': 'x'},
}

#: 显式关闭折线标记的取值。分组使用此值时，散点使用默认标记。
NO_MARKER = 'none'

# 柱状图的纹理：两个后端都能渲染的 7 种（matplotlib 3.10、Plotly 7 实测），'none' 表示清除纹理。
# 纹理颜色跟随描边色（edge_color）；疏密用各后端的原生默认，两边不完全一样。
HATCHES: dict[str, dict[str, str]] = {
    'slash':      {'matplotlib': '/',  'plotly': '/'},
    'backslash':  {'matplotlib': '\\', 'plotly': '\\'},
    'vertical':   {'matplotlib': '|',  'plotly': '|'},
    'horizontal': {'matplotlib': '-',  'plotly': '-'},
    'cross':      {'matplotlib': '+',  'plotly': '+'},
    'x':          {'matplotlib': 'x',  'plotly': 'x'},
    'dot':        {'matplotlib': '.',  'plotly': '.'},
    'none':       {'matplotlib': '',   'plotly': ''},
}

# 两个后端共用的感知均匀色带。选用颜色方向一致的色带。
COLORMAPS: dict[str, dict[str, str]] = {
    'viridis': {'matplotlib': 'viridis', 'plotly': 'Viridis'},
    'plasma':  {'matplotlib': 'plasma',  'plotly': 'Plasma'},
    'inferno': {'matplotlib': 'inferno', 'plotly': 'Inferno'},
    'magma':   {'matplotlib': 'magma',   'plotly': 'Magma'},
    'cividis': {'matplotlib': 'cividis', 'plotly': 'Cividis'},
}
COLOR_SCALES = ('linear', 'log')

_HEX_COLOR = re.compile(r'#[0-9a-fA-F]{6}')
_SEQUENCES = (tuple, list)

# 将自定义虚线换算为像素时，未指定线宽则使用 Plotly 的默认线宽。
PLOTLY_DEFAULT_LINEWIDTH = 2


def check_backend(backend) -> None:
    """
    校验后端名。

    Raises
    ------
    ValueError
        *backend* 不是 ``'matplotlib'`` 或 ``'plotly'``。
    """
    if backend not in ("matplotlib", "plotly"):
        raise PlotlibValueError('style.backend_unsupported', value=backend)


def _words(table) -> str:
    """把可用的词列成报错信息里的一串，按当前语言分隔：``'solid'、'dash'`` 或 ``'solid', 'dash'``。"""
    return join(f"'{word}'" for word in table)


def _is_number(x) -> bool:
    """
    判断是否为实数，排除布尔值。
    """
    return isinstance(x, Real) and not isinstance(x, bool)


# ══════════════════════════════════════════════
# 校验
# ══════════════════════════════════════════════
def check_linestyle(value) -> None:
    """
    校验线型：标准词之一，或自定义虚线 ``(实线长, 空白长, ...)``。

    Raises
    ------
    TypeError
        类型不对，或自定义虚线里有非数字。
    ValueError
        不认识的线型词；自定义虚线不是正偶数个，有段长不是有限的数字（``inf``、``nan``），或有段长不大于 0。
    """
    if isinstance(value, str):
        if value not in LINESTYLES:
            raise PlotlibValueError('style.linestyle_unknown', value=value, choices=_words(LINESTYLES))
        return
    if isinstance(value, _SEQUENCES):
        if not all(_is_number(x) for x in value):
            raise PlotlibTypeError('style.dash_not_numbers', value=value)
        if len(value) == 0 or len(value) % 2 != 0:
            raise PlotlibValueError('style.dash_not_pairs', value=value)
        if not all(math.isfinite(x) for x in value):   # inf 大于 0、nan 比较都是 False，下面的检查拦不住
            raise PlotlibValueError('style.dash_not_finite', value=value)
        if not all(x > 0 for x in value):
            raise PlotlibValueError('style.dash_not_positive', value=value)
        return
    raise PlotlibTypeError('style.linestyle_type', value=value, choices=_words(LINESTYLES))


def check_marker(value, *, allow_none: bool = False) -> None:
    """
    校验标记名称是否属于支持的取值。

    Parameters
    ----------
    value : str
        标记名称，取值见模块说明。
    allow_none : bool, default: False
        为真时接受 `NO_MARKER`。折线与分组允许此值，散点样式使用默认的校验范围。

    Raises
    ------
    TypeError
        *value* 不是字符串。
    ValueError
        *value* 不在当前校验范围内。

    Examples
    --------
    >>> from plotlib.style import NO_MARKER, check_marker
    >>> check_marker("circle")
    >>> check_marker(NO_MARKER, allow_none=True)
    """
    words = (*MARKERS, NO_MARKER) if allow_none else tuple(MARKERS)
    if not isinstance(value, str):
        raise PlotlibTypeError('style.marker_type', value=value, choices=_words(words))
    if value not in words:
        raise PlotlibValueError('style.marker_unknown', value=value, choices=_words(words))


def check_color(value) -> None:
    """
    校验颜色：CSS 颜色名（不区分大小写）、``'#rrggbb'``，或三个 0~255 的整数。

    Raises
    ------
    TypeError
        类型不对，或 RGB 里有非整数。
    ValueError
        不认识的颜色名或色号；RGB 不是正好三个数，或超出 0~255。
    """
    if isinstance(value, str):
        if _HEX_COLOR.fullmatch(value) or value.lower() in CSS4_COLORS:
            return
        raise PlotlibValueError('style.color_unknown', value=value)
    if isinstance(value, _SEQUENCES):
        if len(value) != 3:
            raise PlotlibValueError('style.rgb_length', value=value)
        if not all(_is_number(x) and isinstance(x, Integral) for x in value):
            raise PlotlibTypeError('style.rgb_not_integers', value=value)
        if not all(0 <= x <= 255 for x in value):
            raise PlotlibValueError('style.rgb_range', value=value)
        return
    raise PlotlibTypeError('style.color_type', value=value)


def check_hatch(value) -> None:
    """
    校验柱状图纹理：必须是标准词之一（见 ``HATCHES``），``'none'`` 表示清除。

    Raises
    ------
    TypeError
        不是字符串。
    ValueError
        不认识的纹理词。
    """
    if not isinstance(value, str):
        raise PlotlibTypeError('style.hatch_type', value=value, choices=_words(HATCHES))
    if value not in HATCHES:
        raise PlotlibValueError('style.hatch_unknown', value=value, choices=_words(HATCHES))


def check_colormap(value) -> None:
    """
    校验颜色映射的色带：必须是标准词之一（见 ``COLORMAPS``）。

    Raises
    ------
    TypeError
        不是字符串。
    ValueError
        不认识的色带（含后端原生名，如 Plotly 的 ``'Viridis'``）。
    """
    if not isinstance(value, str):
        raise PlotlibTypeError('style.colormap_type', value=value, choices=_words(COLORMAPS))
    if value not in COLORMAPS:
        raise PlotlibValueError('style.colormap_unknown', value=value, choices=_words(COLORMAPS))


# ══════════════════════════════════════════════
# 翻译：标准写法 → 后端原生值
# ══════════════════════════════════════════════
def translate_linestyle(value, backend: Backend, linewidth=None):
    """
    把标准线型翻译成后端的原生写法。

    Parameters
    ----------
    value : str or tuple of float
        标准线型词，或自定义虚线 ``(实线长, 空白长, ...)`` （单位是线宽的倍数）。
    backend : {'matplotlib', 'plotly'}
        目标后端。
    linewidth : float, optional
        Plotly 换算自定义虚线时用的线宽（像素）；不给时用 Plotly 的默认线宽 2。

    Returns
    -------
    str or tuple
        标准词：matplotlib 为 ``'-'``、``'--'`` 等，Plotly 为 ``'solid'``、``'dash'`` 等。
        自定义虚线：matplotlib 为 ``(0, (段长, ...))``，由 matplotlib 自己按线宽缩放；
        Plotly 为 ``'9px,15px'`` 这样的像素字符串（段长 × *linewidth*）。
    """
    check_backend(backend)
    check_linestyle(value)
    if isinstance(value, str):
        return LINESTYLES[value][backend]
    if backend == 'matplotlib':
        return (0, tuple(value))
    width = PLOTLY_DEFAULT_LINEWIDTH if linewidth is None else linewidth
    return ','.join(f"{x * width:g}px" for x in value)


def translate_marker(value, backend: Backend) -> str:
    """把标准标记词翻译成后端的原生写法（如 ``'circle'`` → matplotlib 的 ``'o'``）。"""
    check_backend(backend)
    check_marker(value)
    return MARKERS[value][backend]


def translate_color(value, backend: Backend):
    """
    把标准颜色翻译成后端的原生写法。

    颜色名和色号两个后端都认，原样返回；RGB 整数在 matplotlib 换成 0~1 的浮点元组，
    在 Plotly 写成 ``'rgb(r,g,b)'``。
    """
    check_backend(backend)
    check_color(value)
    if isinstance(value, str):
        return value
    if backend == 'matplotlib':
        return tuple(x / 255 for x in value)
    return f"rgb({value[0]},{value[1]},{value[2]})"


def translate_colormap(value, backend: Backend) -> str:
    """把标准色带词翻译成后端的原生名（如 ``'viridis'`` → Plotly 的 ``'Viridis'``）。"""
    check_backend(backend)
    check_colormap(value)
    return COLORMAPS[value][backend]


def _check_positive(name: str, value, allow_zero: bool = False) -> None:
    """
    校验长度、宽度、字号这类量：要写数字（磅）且大于 0；*allow_zero* 为 True 时可以为 0（间距类）。
    None 表示「不改」，不检查。
    """
    if value is None:
        return
    if not _is_number(value):
        raise PlotlibTypeError('style.points_type', name=name, value=value)
    if not math.isfinite(value):        # NaN 和任何数比较都是 False，不单独查会漏过去
        raise PlotlibValueError('style.points_not_finite', name=name, value=value)
    if value < 0 and allow_zero:
        raise PlotlibValueError('style.points_negative', name=name, value=value)
    if value <= 0 and not allow_zero:
        raise PlotlibValueError('style.points_not_positive', name=name, value=value)


def _check_switch(name: str, value) -> None:
    """校验布尔选项。True 和 False 分别启用和关闭，None 保留当前设置。"""
    if value is not None and not isinstance(value, bool):
        raise PlotlibTypeError('style.switch_type', name=name, value=value)


# ══════════════════════════════════════════════
# 曲线样式
# ══════════════════════════════════════════════
def check_line_style(style: LineStyle) -> None:
    """
    校验 `LineStyle` 的正数尺寸和通用样式取值。

    Parameters
    ----------
    style : LineStyle
        要校验的折线样式。对线色与标记颜色使用相同的颜色校验规则。

    Raises
    ------
    TypeError, ValueError
        已指定的样式字段类型或取值无效。

    Examples
    --------
    >>> from plotlib import LineStyle
    >>> from plotlib.style import check_line_style
    >>> check_line_style(LineStyle(marker="x", marker_color="red", marker_size=5))
    """
    _check_positive('width', style.width)
    _check_positive('marker_size', style.marker_size)
    if style.color is not None:
        check_color(style.color)
    if style.linestyle is not None:
        check_linestyle(style.linestyle)
    if style.marker is not None:
        check_marker(style.marker, allow_none=True)
    if style.marker_color is not None:
        check_color(style.marker_color)


def translate_line_style(style: LineStyle, backend: Backend, dpi: float | None = None,
                         dash_width: float | None = None) -> dict:
    """
    把 `LineStyle` 翻译成后端的画线参数，只含写了的字段。

    Parameters
    ----------
    style : LineStyle
        要翻译的线样式。
    backend : {'matplotlib', 'plotly'}
        目标后端。
    dpi : float, optional
        Plotly 把磅换成像素用的分辨率；Plotly 必填，matplotlib 不用。
    dash_width : float, optional
        Plotly 换算自定义虚线段长用的线宽（像素）。*style* 自己写了 ``width`` 时用它，
        没写时用 *dash_width* （一般是全局线宽）。

    Returns
    -------
    dict
        Matplotlib 返回 ``Line2D`` 的属性。指定 ``marker_color`` 会设置等色的 ``markerfacecolor``
        和 ``markeredgecolor``，分别覆盖实心形状的填色与线形标记的描边。``marker='none'`` 会覆盖
        ``rcParams`` 中的默认标记。
        Plotly 返回可传给 ``go.Scatter(...)`` 或 ``trace.update(...)`` 的扁平参数。标记颜色优先使用
        指定的 ``marker_color``，省略时取已指定的线色。``marker='none'`` 时省略 ``marker_symbol``，
        折线的 ``mode`` 由调用方设置。

    Raises
    ------
    ValueError
        Plotly 后端缺少 *dpi*，或样式字段取值无效。
    TypeError
        样式字段类型无效。

    Examples
    --------
    >>> from plotlib import LineStyle
    >>> from plotlib.style import translate_line_style
    >>> translate_line_style(LineStyle(marker="none"), "matplotlib")
    {'marker': 'none'}
    """
    check_backend(backend)
    check_line_style(style)
    marker_color = None if style.marker_color is None else translate_color(style.marker_color, backend)
    if backend == 'matplotlib':
        native = {
            'linewidth': style.width,
            'color': None if style.color is None else translate_color(style.color, backend),
            'linestyle': None if style.linestyle is None else translate_linestyle(style.linestyle, backend),
            'marker': None if style.marker is None else
                      'none' if style.marker == NO_MARKER else translate_marker(style.marker, backend),
            'markersize': style.marker_size,
            'markerfacecolor': marker_color,
            'markeredgecolor': marker_color,
        }
        return {key: value for key, value in native.items() if value is not None}

    if dpi is None:
        raise PlotlibValueError('style.dpi_required')
    width = None if style.width is None else translate_points(style.width, dpi, backend)
    color = None if style.color is None else translate_color(style.color, backend)
    native = {
        'line_width': width,
        'line_color': color,
        'line_dash': None if style.linestyle is None else
                     translate_linestyle(style.linestyle, backend, linewidth=width if width is not None else dash_width),
        'marker_symbol': None if style.marker in (None, NO_MARKER) else translate_marker(style.marker, backend),
        'marker_size': None if style.marker_size is None else translate_points(style.marker_size, dpi, backend),
        'marker_color': color if marker_color is None else marker_color,
    }
    return {key: value for key, value in native.items() if value is not None}


def check_scatter_style(style: ScatterStyle) -> None:
    """
    校验 `ScatterStyle` 的标记大小和通用样式取值。

    Raises
    ------
    TypeError, ValueError
        样式字段取值无效。异常消息包含字段名和原始值。
    """
    _check_positive('size', style.size)
    _check_positive('edge_width', style.edge_width, allow_zero=True)
    _check_switch('filled', style.filled)
    for name in ('color', 'edge_color'):
        if (value := getattr(style, name)) is not None:
            check_color(value)
    if style.marker is not None:
        check_marker(style.marker)
    if style.alpha is not None:
        if not _is_number(style.alpha):
            raise PlotlibTypeError('style.alpha_type', value=style.alpha)
        if not 0 <= style.alpha <= 1:       # NaN 也不满足
            raise PlotlibValueError('style.alpha_range', value=style.alpha)


def check_bar_style(style: BarStyle) -> None:
    """
    校验 `BarStyle` 的宽度、颜色和纹理。

    Raises
    ------
    TypeError, ValueError
        样式字段取值无效。异常消息包含字段名和原始值。
    """
    _check_positive('edge_width', style.edge_width, allow_zero=True)
    _check_positive('error_width', style.error_width)
    _check_positive('capsize', style.capsize, allow_zero=True)
    for name in ('color', 'edge_color', 'error_color'):
        if (value := getattr(style, name)) is not None:
            check_color(value)
    if style.hatch is not None:
        check_hatch(style.hatch)


def check_colorbar_style(style: ColorbarStyle) -> None:
    """
    校验 `ColorbarStyle`：色带词、刻度类型、范围（有限数字，两端都写时下限小于上限，对数色标要为正）、标题。

    Raises
    ------
    TypeError, ValueError
        样式字段取值无效。异常消息包含字段名和原始值。
    """
    if style.cmap is not None:
        check_colormap(style.cmap)
    if style.scale is not None and style.scale not in COLOR_SCALES:
        raise PlotlibValueError('style.colorbar_scale', choices=_words(COLOR_SCALES), value=style.scale)
    if style.title is not None and not isinstance(style.title, str):
        raise PlotlibTypeError('style.colorbar_title_type', value=style.title)
    if style.limits is None:
        return
    if not isinstance(style.limits, _SEQUENCES) or len(style.limits) != 2:
        raise PlotlibValueError('style.colorbar_limits_shape', value=style.limits)
    for end in style.limits:
        if end is None:
            continue
        if not _is_number(end):
            raise PlotlibTypeError('style.colorbar_limits_type', value=style.limits)
        if not math.isfinite(end):
            raise PlotlibValueError('style.colorbar_limits_not_finite', value=style.limits)
        if style.scale == 'log' and end <= 0:
            raise PlotlibValueError('style.colorbar_limits_log', value=style.limits)
    low, high = style.limits
    if low is not None and high is not None and not low < high:
        raise PlotlibValueError('style.colorbar_limits_order', value=style.limits)


def translate_bar_style(style: BarStyle, backend: Backend, dpi: float | None = None) -> dict:
    """
    将 `BarStyle` 中显式指定的字段转换为后端参数。

    纹理沿用描边色。在 Plotly 中，``edge_color`` 同时设置 ``marker_pattern_fgcolor``。
    ``hatch='none'`` 转换为空字符串，用于清除纹理。

    Parameters
    ----------
    style : BarStyle
        要翻译的样式。
    backend : {'matplotlib', 'plotly'}
        目标后端。
    dpi : float, optional
        Plotly 把磅换成像素用的分辨率；Plotly 必填，matplotlib 不用。

    Returns
    -------
    dict
        matplotlib：``ax.bar`` 的 ``color``、``edgecolor``、``linewidth``、``hatch``，误差棒的 ``ecolor``、
        ``elinewidth``、``capsize`` （都是磅）。Plotly：trace 的扁平写法 ``marker_color``、``marker_line_color``、
        ``marker_line_width``、``marker_pattern_shape``、``marker_pattern_fgcolor``、``error_y_color``、
        ``error_y_thickness``、``error_y_width`` （像素；``error_y_width`` 与 matplotlib 的 ``capsize`` 一样是端帽的半长）。

    Raises
    ------
    ValueError
        Plotly 后端缺少 *dpi*，或样式字段取值无效。
    """
    check_backend(backend)
    check_bar_style(style)

    def color(value):
        return None if value is None else translate_color(value, backend)

    hatch = None if style.hatch is None else HATCHES[style.hatch][backend]
    if backend == 'matplotlib':
        native = {'color': color(style.color), 'edgecolor': color(style.edge_color), 'linewidth': style.edge_width,
                  'hatch': hatch, 'ecolor': color(style.error_color), 'elinewidth': style.error_width,
                  'capsize': style.capsize}
        return {key: value for key, value in native.items() if value is not None}

    if dpi is None:
        raise PlotlibValueError('style.dpi_required')

    def px(points):
        return None if points is None else translate_points(points, dpi, backend)

    native = {'marker_color': color(style.color), 'marker_line_color': color(style.edge_color),
              'marker_line_width': px(style.edge_width), 'marker_pattern_shape': hatch,
              'marker_pattern_fgcolor': color(style.edge_color),
              'error_y_color': color(style.error_color), 'error_y_thickness': px(style.error_width),
              'error_y_width': px(style.capsize)}
    return {key: value for key, value in native.items() if value is not None}


# 空心散点的填充（透明）在各后端的写法
HOLLOW_FILL: dict[str, str] = {'matplotlib': 'none', 'plotly': 'rgba(0,0,0,0)'}


def translate_scatter_style(style: ScatterStyle, backend: Backend, dpi: float | None = None,
                            fallback_color=None) -> dict:
    """
    将 `ScatterStyle` 转换成后端使用的散点参数。

    Parameters
    ----------
    style : ScatterStyle
        要翻译的散点样式。
    backend : {'matplotlib', 'plotly'}
        目标后端。
    dpi : float, optional
        Plotly 把磅换成像素用的分辨率；Plotly 必填，matplotlib 不用。
    fallback_color : optional
        未指定 ``color`` 时使用的颜色，格式应符合目标后端的要求。

    Returns
    -------
    dict
        matplotlib：``ax.scatter`` 的参数 ``facecolors``、``edgecolors``、``linewidths``、``s`` （面积，大小²）、
        ``marker``、``alpha``。Plotly：trace 的扁平写法 ``marker_color``、``marker_line_color``、
        ``marker_line_width``、``marker_size`` （像素）、``marker_symbol``、``marker_opacity``，
        可直接交给 ``go.Scatter(...)`` 或 ``trace.update(...)``。

    Raises
    ------
    ValueError
        Plotly 后端缺少 *dpi*，或样式字段取值无效。

    Notes
    -----
    空心标记使用透明填充。描边优先采用 ``edge_color``，默认沿用标记颜色。
    """
    check_backend(backend)
    check_scatter_style(style)
    color = fallback_color if style.color is None else translate_color(style.color, backend)
    edge = color if style.edge_color is None else translate_color(style.edge_color, backend)
    fill = HOLLOW_FILL[backend] if style.filled is False else color
    marker = None if style.marker is None else translate_marker(style.marker, backend)
    if backend == 'matplotlib':
        native = {'facecolors': fill, 'edgecolors': edge, 'marker': marker,
                  's': None if style.size is None else style.size ** 2,
                  'linewidths': style.edge_width, 'alpha': style.alpha}
    else:
        if dpi is None:
            raise PlotlibValueError('style.dpi_required')
        px = lambda points: None if points is None else translate_points(points, dpi, backend)   # noqa: E731
        native = {'marker_color': fill, 'marker_line_color': edge, 'marker_symbol': marker,
                  'marker_size': px(style.size), 'marker_line_width': px(style.edge_width),
                  'marker_opacity': style.alpha}
    return {key: value for key, value in native.items() if value is not None}


# 缓存标记的填充色，供空心标记恢复填充时使用。
_FILL_ATTR = '_plotlib_fill'


def remember_fill(artist, color) -> None:
    """
    把一组散点的填充色（后端写法）记在画出的对象上；*color* 为 None 时不记。

    后端画散点时调用一次，散点回调改了 ``color`` 时再更新。
    """
    if color is not None:
        setattr(artist, _FILL_ATTR, color)


def remembered_fill(artist, default=None):
    """
    取出 `remember_fill` 记下的填充色；没记过时返回 *default*。
    """
    return getattr(artist, _FILL_ATTR, default)


def is_line_marker(marker: str | None) -> bool:
    """
    *marker* （通用写法）在 matplotlib 里是不是线形标记（``'x'``、``'cross'``）。

    线形标记没有填充，matplotlib 用填充色画笔画、不接受 ``edgecolors``。
    """
    return marker is not None and not MarkerStyle(translate_marker(marker, 'matplotlib')).is_filled()


# ══════════════════════════════════════════════
# 散点的第三通道映射：颜色条翻译、映射标记
# ══════════════════════════════════════════════
def translate_colorbar(style: ColorbarStyle, backend: Backend) -> dict:
    """
    将已解析的颜色条样式转换为后端参数。

    Returns
    -------
    dict
        matplotlib：``ax.scatter`` 的 ``cmap`` （原生名）和 ``norm`` （``Normalize`` 或 ``LogNorm``，同一张图的
        各组散点共用这一个对象）。Plotly：``layout.coloraxis`` 的内容：``colorscale``、``cmin`` / ``cmax``、
        颜色条标题；对数色标的 ``cmin`` / ``cmax`` 是 log10 值，另有 ``tickvals`` / ``ticktext`` （见 `log_colorbar_ticks`）。

    Raises
    ------
    ValueError
        颜色条的范围、色带、刻度类型或标题尚未确定，或其取值无效。
    """
    check_backend(backend)
    check_colorbar_style(style)
    low, high = style.limits if style.limits is not None else (None, None)
    if low is None or high is None or style.cmap is None or style.scale is None or style.title is None:
        raise PlotlibValueError('style.colorbar_not_resolved', value=style)
    cmap = translate_colormap(style.cmap, backend)
    if backend == 'matplotlib':
        # 归一化前截断范围外的数据，避免极值溢出并保留端点颜色。
        norm = LogNorm(low, high, clip=True) if style.scale == 'log' else Normalize(low, high, clip=True)
        return {'cmap': cmap, 'norm': norm}
    colorbar: dict[str, Any] = {'title': {'text': style.title}}
    if style.scale == 'log':
        colorbar['tickvals'], colorbar['ticktext'] = log_colorbar_ticks(low, high)
        low, high = math.log10(low), math.log10(high)
    return {'colorscale': cmap, 'cmin': low, 'cmax': high, 'colorbar': colorbar}


def colorbar_values(values, style: ColorbarStyle, backend: Backend):
    """
    为 Plotly 对数色标返回 log10 变换值，其余情况沿用原值。
    """
    check_backend(backend)
    if backend == 'plotly' and style.scale == 'log':
        return np.log10(values)
    return values


def log_colorbar_ticks(low: float, high: float) -> tuple[list[float], list[str]]:
    """
    Plotly 对数色标的刻度（Plotly 的颜色条没有原生对数刻度，颜色按 log10 值着色）。

    范围里有两个以上整数次幂时，刻度放在整数次幂上、文字写成 ``10<sup>n</sup>``；
    不到两个时退回 1、2、5 × 10ⁿ 的刻度，文字写原值；仍不到两个时只在两端各标一个原值。

    Returns
    -------
    tuple
        ``(tickvals, ticktext)``：刻度位置（log10 值）和刻度文字。

    Examples
    --------
    >>> log_colorbar_ticks(1, 1000)
    ([0.0, 1.0, 2.0, 3.0], ['10<sup>0</sup>', '10<sup>1</sup>', '10<sup>2</sup>', '10<sup>3</sup>'])
    >>> log_colorbar_ticks(1, 3)
    ([0.0, 0.3010299956639812], ['1', '2'])
    """
    first, last = math.log10(low), math.log10(high)
    decades = range(math.ceil(first - 1e-9), math.floor(last + 1e-9) + 1)
    if len(decades) >= 2:
        return [float(n) for n in decades], [f'10<sup>{n}</sup>' for n in decades]
    nice = [m * 10.0 ** n for n in range(math.floor(first) - 1, math.ceil(last) + 1) for m in (1, 2, 5)
            if low * (1 - 1e-9) <= m * 10.0 ** n <= high * (1 + 1e-9)]
    if len(nice) < 2:
        nice = [low, high]
    return [math.log10(v) for v in nice], [f'{v:g}' for v in nice]


# 映射标记：画映射散点时记在后端对象上，散点回调据此检查不能改的字段
_MAPPED_ATTR = '_plotlib_mapped'


def mark_mapped(artist, sizes: bool, colors: bool) -> None:
    """在散点对象上记下它的大小、颜色是不是由映射决定的（Plotly 要记在 Figure 里的那个 trace 上）。"""
    setattr(artist, _MAPPED_ATTR, frozenset(name for name, on in (('size', sizes), ('color', colors)) if on))


def check_mapped_style(style: ScatterStyle, artist) -> None:
    """
    散点回调在映射层上不能改由映射决定的字段：颜色映射层不能写 ``color``、``filled=False``，
    大小映射层不能写 ``size`` （会把整层改成一个颜色 / 大小，颜色条或大小就失去了意义）。

    Raises
    ------
    ValueError
        写了映射层不能改的字段。
    """
    mapped = getattr(artist, _MAPPED_ATTR, frozenset())
    blocked = []
    if 'color' in mapped:
        blocked += [f"{name}={value!r}" for name, value in (('color', style.color), ('filled', style.filled))
                    if value is not None and not (name == 'filled' and value)]
    if 'size' in mapped and style.size is not None:
        blocked.append(f"size={style.size!r}")
    if blocked:
        raise PlotlibValueError('style.scatter_mapped', fields=', '.join(blocked))


# ══════════════════════════════════════════════
# 版式和尺寸转换
# ══════════════════════════════════════════════

def _inside(loc: str, x: float, y: float, xanchor: str, yanchor: str) -> dict[str, dict]:
    """
    生成图内图例的后端参数。Matplotlib 使用 *loc*，Plotly 使用相对绘图区的坐标和锚点。
    """
    return {'matplotlib': {'loc': loc}, 'plotly': {'x': x, 'y': y, 'xanchor': xanchor, 'yanchor': yanchor}}


# 将 LegendStyle.position 的通用取值映射到后端参数。
LEGEND_POSITIONS: dict[str, dict[str, dict]] = {
    'upper right':   _inside('upper right', 0.98, 0.98, 'right', 'top'),
    'upper left':    _inside('upper left', 0.02, 0.98, 'left', 'top'),
    'lower right':   _inside('lower right', 0.98, 0.02, 'right', 'bottom'),
    'lower left':    _inside('lower left', 0.02, 0.02, 'left', 'bottom'),
    'upper center':  _inside('upper center', 0.5, 0.98, 'center', 'top'),
    'lower center':  _inside('lower center', 0.5, 0.02, 'center', 'bottom'),
    'center left':   _inside('center left', 0.02, 0.5, 'left', 'middle'),
    'center right':  _inside('center right', 0.98, 0.5, 'right', 'middle'),
    'center':        _inside('center', 0.5, 0.5, 'center', 'middle'),
    # 'best' 在 Plotly 中映射为右上角。
    'best':          {'matplotlib': {'loc': 'best'}, 'plotly': _inside('', 0.98, 0.98, 'right', 'top')['plotly']},
    'outside right': {'matplotlib': {'loc': 'center left', 'bbox_to_anchor': (1, 0.5)},       # 图外右侧，竖直居中
                      'plotly':     {'x': 1.02, 'y': 0.5, 'xanchor': 'left', 'yanchor': 'middle'}},
    # 图例右边缘与绘图区右边缘对齐。Matplotlib 需取消默认的锚点间距。
    'outside top right': {'matplotlib': {'loc': 'lower right', 'bbox_to_anchor': (1, 1.02), 'borderaxespad': 0},
                          'plotly':     {'x': 1, 'y': 1.02, 'xanchor': 'right', 'yanchor': 'bottom'}},
}

# 刻度格式（AxisStyle.format）的写法：'{x:.2f}'、'{y:.1e}'
_TICK_FORMAT = re.compile(r"\{([xy]):([^}]*)\}")
_PLOTLY_TICK_FORMAT = re.compile(r"\{[xy]:(\.\d+[feg%])\}")    # Plotly（d3）能直接对应的只有这几种


def translate_legend(position: str, backend: Backend) -> dict:
    """
    把图例位置翻译成后端参数。

    Parameters
    ----------
    position : str
        ``LEGEND_POSITIONS`` 里的位置词，如 ``'upper right'``、``'outside right'``。
    backend : {'matplotlib', 'plotly'}
        目标后端。

    Returns
    -------
    dict
        matplotlib：交给 ``ax.legend(**参数)`` 的 ``loc`` （图外位置还有 ``bbox_to_anchor`` 等）；
        Plotly：``layout.legend`` 的 ``x``、``y``、``xanchor``、``yanchor``。返回的是副本，可以放心修改。

    Raises
    ------
    ValueError
        不认识的位置词。
    """
    check_backend(backend)
    if position not in LEGEND_POSITIONS:
        raise PlotlibValueError('style.legend_position', value=position, choices=_words(LEGEND_POSITIONS))
    return dict(LEGEND_POSITIONS[position][backend])


@overload
def translate_tick_format(fmt: str, backend: Literal['matplotlib']) -> Callable[[Any, Any], str]: ...
@overload
def translate_tick_format(fmt: str, backend: Literal['plotly']) -> str: ...
def translate_tick_format(fmt: str, backend: Backend) -> Callable[[Any, Any], str] | str:
    """
    把刻度格式（如 ``'{x:.2f}'``）翻译成后端的格式器。

    Parameters
    ----------
    fmt : str
        Python 格式字符串，用 ``x`` 或 ``y`` 作变量名，如 ``'{x:.2f}'``、``'{y:.1e}'``。
    backend : {'matplotlib', 'plotly'}
        目标后端。

    Returns
    -------
    callable or str
        matplotlib：格式函数 ``f(值, 位置) -> 文字``，交给 ``set_major_formatter``；
        Plotly：d3 格式字符串，如 ``'.2f'``，交给 ``tickformat``。

    Raises
    ------
    ValueError
        *fmt* 缺少 ``{x:...}`` 或 ``{y:...}``，或格式超出目标后端的支持范围。
    """
    check_backend(backend)
    if (match := _TICK_FORMAT.search(fmt)) is None:
        raise PlotlibValueError('style.tick_format_placeholder', value=fmt)
    if backend == 'matplotlib':
        key = match.group(1)
        try:
            # 在创建格式器时试格式化，避免无效格式在绘制或保存时才报错。
            fmt.format(**{key: 1.0})
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
            raise PlotlibValueError('style.tick_format_invalid', value=fmt, detail=exc) from exc
        return lambda value, _pos: fmt.format(**{key: value})
    if (plotly_match := _PLOTLY_TICK_FORMAT.fullmatch(fmt)) is None:
        raise PlotlibValueError('style.tick_format_plotly', value=fmt)
    return plotly_match.group(1)


# ══════════════════════════════════════════════
# 坐标轴、边框和图例
# ══════════════════════════════════════════════
_SCALES = ('linear', 'log', 'symlog', 'logit')
_PLOTLY_SCALES = ('linear', 'log')


def check_axis_style(style: AxisStyle, backend: Backend) -> None:
    """
    校验 `AxisStyle` 的字段值及后端兼容性。

    Raises
    ------
    TypeError
        ``limits`` 不是两个数字（或 None），``scaler`` 不是数字，颜色类型不对。
    ValueError
        轴类型或格式无效，``limits`` 的端点或 ``scaler`` 不是有限的数字（``inf``、``nan``），对数轴边界非正，
        或目标后端不支持相应设置。
    """
    check_backend(backend)
    if style.scale is not None and style.scale not in _SCALES:
        raise PlotlibValueError('style.scale_unknown', value=style.scale, choices=_words(_SCALES))
    if style.limits is not None:
        if not (isinstance(style.limits, _SEQUENCES) and len(style.limits) == 2):
            raise PlotlibTypeError('style.limits_shape', value=style.limits)
        for value in style.limits:
            if value is not None and not _is_number(value):
                raise PlotlibTypeError('style.limits_item_type', value=value)
            if value is not None and not math.isfinite(value):
                raise PlotlibValueError('style.limits_not_finite', value=style.limits)
        if style.scale == 'log' and any(v is not None and v <= 0 for v in style.limits):
            raise PlotlibValueError('style.log_limits')
    if style.format is not None:
        translate_tick_format(style.format, 'matplotlib')
    if style.scaler is not None and not _is_number(style.scaler):
        raise PlotlibTypeError('style.scaler_type', value=style.scaler)
    if style.scaler is not None and not math.isfinite(style.scaler):
        raise PlotlibValueError('style.scaler_not_finite', value=style.scaler)
    if style.color is not None:
        check_color(style.color)
    if backend == 'plotly':
        if style.scale is not None and style.scale not in _PLOTLY_SCALES:
            raise PlotlibValueError('style.plotly_scale', choices=_words(_PLOTLY_SCALES), value=style.scale)
        if style.scaler is not None and style.scaler != 1:
            raise PlotlibValueError('style.plotly_scaler')
        if style.format is not None:
            translate_tick_format(style.format, 'plotly')


def translate_axis_style(style: AxisStyle, backend: Backend, letter: Literal['x', 'y'],
                         log: bool | None = None) -> dict:
    """
    把 `AxisStyle` 翻译成后端的轴设置，只含写了的字段。

    Parameters
    ----------
    style : AxisStyle
        要翻译的轴样式。
    backend : {'matplotlib', 'plotly'}
        目标后端。
    letter : {'x', 'y'}
        这根轴的方向。只写了 ``scaler``、没写 ``format`` 时，按 ``'{x:g}'`` 或 ``'{y:g}'`` 显示。
    log : bool, optional
        应用样式后是否为对数轴，仅用于 Plotly。省略时根据 ``style.scale`` 判断。

    Returns
    -------
    dict
        matplotlib：``scale``、``limits``、``formatter`` （格式函数）、``color``，
        由 `plotlib.backends.matplotlib_styles.apply_axis` 应用；
        Plotly：轴配置 ``type``、``range`` / ``autorange`` / ``autorangeoptions``、``tickformat`` 和着色属性，
        可直接交给 ``fig.update_layout``。

    Notes
    -----
    ``limits`` 使用数据坐标。Plotly 对数轴使用以 10 为底的对数坐标。
    应用样式的函数传入当前轴类型，以正确换算单独设置的坐标边界。
    """
    check_axis_style(style, backend)
    color = None if style.color is None else translate_color(style.color, backend)
    if backend == 'matplotlib':
        native: dict = {'scale': style.scale, 'limits': style.limits, 'color': color}
        scaler = 1 if style.scaler is None else style.scaler
        if style.format is not None or scaler != 1:
            text_format = translate_tick_format(style.format or '{' + letter + ':g}', backend)
            native['formatter'] = lambda value, pos: text_format(value * scaler, pos)
        return {key: value for key, value in native.items() if value is not None}

    native = {}
    if style.scale is not None:
        native['type'] = style.scale
    if style.format is not None:
        native['tickformat'] = translate_tick_format(style.format, backend)
    if style.limits is not None:
        # 公共输入用数据值；Plotly 对数轴的边界用 log10
        log = style.scale == 'log' if log is None else log
        if log and any(v is not None and v <= 0 for v in style.limits):
            raise PlotlibValueError('style.log_limits')
        low, high = (math.log10(v) if log and v is not None else v for v in style.limits)
        if low is not None and high is not None:
            native.update(range=[low, high], autorange=False)
        elif low is not None or high is not None:
            # 用 minallowed 或 maxallowed 保留显式边界，避免自动调整边距时重置。
            native['autorange'] = True
            native['autorangeoptions'] = {'minallowed': low} if low is not None else {'maxallowed': high}
    if color is not None:
        native.update(title_font_color=color, tickfont_color=color, tickcolor=color, linecolor=color)
    return native


def check_frame(frame: FrameStyle) -> None:
    """校验 `FrameStyle`：线宽为正数，``top`` / ``right`` 为开关。"""
    _check_positive('width', frame.width)
    _check_switch('top', frame.top)
    _check_switch('right', frame.right)


def translate_frame(frame: FrameStyle, backend: Backend, dpi: float | None = None) -> dict:
    """
    把 `FrameStyle` 翻译成 ``{'linewidth', 'top', 'right'}``，只含写了的字段。

    线宽在 matplotlib 用磅，在 Plotly 按 *dpi* 换成像素。上、右边框具体怎么画由后端决定
    （matplotlib 用 spines，Plotly 用轴的 mirror）。

    Raises
    ------
    ValueError
        Plotly 后端换算线宽时缺少 *dpi*。
    """
    check_backend(backend)
    check_frame(frame)
    native: dict = {'top': frame.top, 'right': frame.right}
    if frame.width is not None and backend == 'matplotlib':
        native['linewidth'] = frame.width
    elif frame.width is not None:
        if dpi is None:
            raise PlotlibValueError('style.dpi_required')
        native['linewidth'] = translate_points(frame.width, dpi, backend)
    return {key: value for key, value in native.items() if value is not None}


def check_legend_style(legend: LegendStyle, backend: Backend) -> None:
    """
    校验 `LegendStyle`：位置是 ``LEGEND_POSITIONS`` 里的词，字号为正数，``frame`` / ``draggable`` 为开关。

    Plotly 忽略版式预设中的 ``draggable``。显式图例回调的后端限制由
    `~plotlib.formatters.make_legend_formatter` 校验。
    """
    check_backend(backend)
    if legend.position is not None and legend.position not in LEGEND_POSITIONS:
        raise PlotlibValueError('style.legend_position', value=legend.position, choices=_words(LEGEND_POSITIONS))
    _check_positive('font_size', legend.font_size)
    _check_switch('frame', legend.frame)
    _check_switch('draggable', legend.draggable)


def translate_legend_style(legend: LegendStyle, backend: Backend, dpi: float | None = None) -> dict:
    """
    把 `LegendStyle` 翻译成后端的图例参数，只含写了的字段。

    Parameters
    ----------
    legend : LegendStyle
        要翻译的图例样式。
    backend : {'matplotlib', 'plotly'}
        目标后端。
    dpi : float, optional
        Plotly 把字号从磅换成像素用的分辨率；写了字号时 Plotly 必填。

    Returns
    -------
    dict
        matplotlib：``loc``、``bbox_to_anchor``、``borderaxespad``、``fontsize``、``frameon``、``draggable``
        （建图例时传前几项，拖动在建好后另设）；
        Plotly：``layout.legend`` 的 ``x``、``y``、``xanchor``、``yanchor``、``font.size``、
        ``borderwidth``、``bordercolor``、``bgcolor``。``draggable`` 不翻译，Plotly 的拖动是显示时的设置。
    """
    check_legend_style(legend, backend)
    native = {} if legend.position is None else translate_legend(legend.position, backend)
    if backend == 'matplotlib':
        native.update({key: value for key, value in
                       (('fontsize', legend.font_size), ('frameon', legend.frame), ('draggable', legend.draggable))
                       if value is not None})
        return native
    if legend.font_size is not None:
        if dpi is None:
            raise PlotlibValueError('style.dpi_required')
        native['font'] = {'size': translate_points(legend.font_size, dpi, backend)}
    if legend.frame is not None:
        native.update(borderwidth=1 if legend.frame else 0, bordercolor='black',
                      bgcolor='white' if legend.frame else 'rgba(0,0,0,0)')
    return native


def translate_points(value: float, dpi: float, backend: Backend) -> float:
    """
    把以磅（1/72 英寸）为单位的量（字号、线宽、刻度长短）换成后端单位。

    matplotlib 本来就用磅，原样返回；Plotly 用像素：``磅 × dpi / 72``。

    Examples
    --------
    >>> translate_points(22, dpi=100, backend='plotly')
    30.555555555555557
    """
    check_backend(backend)
    return value if backend == 'matplotlib' else value * dpi / 72


def translate_figsize(size: tuple[float, float], dpi: float, backend: Backend) -> tuple:
    """
    把以英寸为单位的图尺寸 ``(宽, 高)`` 换成后端单位。

    matplotlib 本来就用英寸，原样返回；Plotly 用像素：``英寸 × dpi``，取整。

    Examples
    --------
    >>> translate_figsize((10, 8), dpi=100, backend='plotly')
    (1000, 800)
    """
    check_backend(backend)
    width, height = size
    return (width, height) if backend == 'matplotlib' else (round(width * dpi), round(height * dpi))


# ══════════════════════════════════════════════
# 刻度参数转换
# ══════════════════════════════════════════════
TICK_DIRECTIONS: dict[str, dict[str, str]] = {
    'out': {'matplotlib': 'out', 'plotly': 'outside'},
    'in':  {'matplotlib': 'in',  'plotly': 'inside'},
}
# 将次刻度标签模式映射到 Plotly 的 minorloglabels。
MINOR_LABELS: dict[str, str] = {'none': 'none', 'short': 'small digits', 'full': 'complete'}

_TICK_SIZES = ('length', 'width', 'minor_length', 'minor_width', 'label_size', 'minor_label_size')   # 必须 > 0
_TICK_PADS = ('label_pad', 'minor_label_pad')                                                          # 可以为 0
_TICK_FONTS = ('label_font', 'minor_label_font')
# Matplotlib 支持单独设置次刻度标签样式。
_MATPLOTLIB_ONLY_TICKS = ('minor_label_font', 'minor_label_size', 'minor_label_pad')


def font_names(field: str, value: object) -> tuple[str, ...]:
    """
    校验字体的写法，统一成字体名元组。

    字体可以写一个字体名，也可以写字体名的列表或元组（按顺序逐字回退）。

    Raises
    ------
    TypeError
        不是字符串，也不是字符串组成的列表或元组。
    ValueError
        列表为空，或含空白的字体名。
    """
    if isinstance(value, str):
        names: tuple = (value,)
    elif isinstance(value, (list, tuple)):
        names = tuple(value)
    else:
        raise PlotlibTypeError('style.font_type', field=field, value=value)
    if not names:
        raise PlotlibValueError('style.font_empty', field=field)
    for name in names:
        if not isinstance(name, str):
            raise PlotlibTypeError('style.font_name_type', field=field, value=name)
        if not name.strip():
            raise PlotlibValueError('style.font_name_blank', field=field, value=value)
    return names


def _matplotlib_fonts(value: str | Sequence[str] | None) -> str | list[str] | None:
    """Matplotlib 的字体参数：一个名字原样给，列表给 list（按顺序逐字回退）。"""
    return value if value is None or isinstance(value, str) else list(value)


def css_font_family(value: str | Sequence[str]) -> str:
    """Plotly 的字体参数：字体名用逗号连成 CSS 字体串，浏览器按顺序逐字回退。"""
    return value if isinstance(value, str) else ', '.join(value)


def check_ticks(ticks: TickStyle, backend: Backend) -> None:
    """
    校验 `TickStyle` 的字段类型、取值和后端支持情况。

    Raises
    ------
    TypeError
        长度、字号不是数字，字体不是字符串，开关不是 True / False。
    ValueError
        不认识的朝向或次刻度文字写法；长度、字号不大于 0（间距可以为 0）；
        在 Plotly 后端设置了次刻度文字的字体、字号或间距（Plotly 的次刻度没有这些属性）。
    """
    check_backend(backend)
    if ticks.direction is not None and ticks.direction not in TICK_DIRECTIONS:
        raise PlotlibValueError('style.tick_direction', value=ticks.direction, choices=_words(TICK_DIRECTIONS))
    if ticks.minor_labels is not None and ticks.minor_labels not in MINOR_LABELS:
        raise PlotlibValueError('style.minor_labels', value=ticks.minor_labels, choices=_words(MINOR_LABELS))
    _check_switch('minor', ticks.minor)
    for name in _TICK_SIZES:
        _check_positive(name, getattr(ticks, name))
    for name in _TICK_PADS:
        _check_positive(name, getattr(ticks, name), allow_zero=True)
    for name in _TICK_FONTS:
        if (value := getattr(ticks, name)) is not None:
            font_names(name, value)
    if backend == 'plotly':
        unsupported = [name for name in _MATPLOTLIB_ONLY_TICKS if getattr(ticks, name) is not None]
        if unsupported:
            raise PlotlibValueError('style.plotly_minor_ticks', fields=join(unsupported))


def translate_ticks(ticks: TickStyle, backend: Backend, dpi: float | None = None) -> dict:
    """
    将 `TickStyle` 中显式指定的字段转换为后端刻度参数。

    Parameters
    ----------
    ticks : TickStyle
        要翻译的刻度样式。
    backend : {'matplotlib', 'plotly'}
        目标后端。
    dpi : float, optional
        Plotly 把磅换成像素用的分辨率；Plotly 必填，matplotlib 不用。

    Returns
    -------
    dict
        matplotlib：``{'major': tick_params 参数, 'minor': tick_params 参数, 'minor_visible': 开关,
        'minor_labels': 写法}``，由 `plotlib.backends.matplotlib_styles` 应用；
        次刻度文字没单独写字体、字号、间距时与主刻度相同。

        Plotly：轴配置 ``ticks``、``ticklen``、``tickwidth``、``minor``、``tickfont``、
        ``ticklabelstandoff`` （整数像素）、``minorloglabels``。

    Notes
    -----
    Plotly 的 ``minor.ticks`` 同时决定次刻度显不显示和朝向：关掉次刻度时为 ``''``，
    只写了 ``minor=True`` 时按朝外。
    """
    check_ticks(ticks, backend)
    direction = None if ticks.direction is None else TICK_DIRECTIONS[ticks.direction][backend]

    if backend == 'matplotlib':
        def written(**kwargs) -> dict:
            return {key: value for key, value in kwargs.items() if value is not None}

        native: dict = {
            'major': written(direction=direction, length=ticks.length, width=ticks.width,
                             labelfontfamily=_matplotlib_fonts(ticks.label_font), labelsize=ticks.label_size,
                             pad=ticks.label_pad),
            'minor': written(direction=direction, length=ticks.minor_length, width=ticks.minor_width,
                             labelfontfamily=_matplotlib_fonts(ticks.minor_label_font or ticks.label_font),
                             labelsize=ticks.minor_label_size or ticks.label_size,
                             pad=ticks.minor_label_pad if ticks.minor_label_pad is not None else ticks.label_pad),
            'minor_visible': ticks.minor,
            'minor_labels': ticks.minor_labels,
        }
        return {key: value for key, value in native.items() if value not in (None, {})}

    if dpi is None:
        raise PlotlibValueError('style.dpi_required')
    px = lambda points: translate_points(points, dpi, 'plotly')     # noqa: E731  磅 → 像素
    native = {}
    if direction is not None:
        native['ticks'] = direction
    if ticks.length is not None:
        native['ticklen'] = px(ticks.length)
    if ticks.width is not None:
        native['tickwidth'] = px(ticks.width)

    minor = {}
    if ticks.minor is False:
        minor['ticks'] = ''
    elif direction is not None or ticks.minor:
        minor['ticks'] = direction or TICK_DIRECTIONS['out']['plotly']     # 只写了 minor=True 时按朝外
    if ticks.minor_length is not None:
        minor['ticklen'] = px(ticks.minor_length)
    if ticks.minor_width is not None:
        minor['tickwidth'] = px(ticks.minor_width)
    if minor:
        native['minor'] = minor

    font = {}
    if ticks.label_font is not None:
        font['family'] = css_font_family(ticks.label_font)
    if ticks.label_size is not None:
        font['size'] = px(ticks.label_size)
    if font:
        native['tickfont'] = font
    if ticks.label_pad is not None:
        # Plotly 的 ticklabelstandoff 使用整数像素。
        native['ticklabelstandoff'] = round(px(ticks.label_pad))
    if ticks.minor_labels is not None:
        native['minorloglabels'] = MINOR_LABELS[ticks.minor_labels]
    return native
