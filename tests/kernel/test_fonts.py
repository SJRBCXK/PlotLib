"""``plotlib.fonts``：Matplotlib 能用的字体清单、中文字体筛选、默认字体列表，以及默认字体下中文不缺字。

字体清单随机器变化：只断言 Matplotlib 自带的 DejaVu Sans 一定在，本机装没装的常见字体分别检查。
"""
import io
import logging
import warnings

import pytest

from plotlib import DataPlotter, Group, Layer, ScatterMap, available_fonts, fonts


def test_available_fonts():
    """全部字体按名字排序（不分大小写）、不重复；中文筛选只留含中文字形的，Windows 自带的中文字体装了就要列出。"""
    names = available_fonts()
    assert names == sorted(set(names), key=str.casefold)
    assert 'DejaVu Sans' in names                                  # Matplotlib 自带，没有中文字形
    chinese = available_fonts(chinese=True)
    assert chinese == sorted(chinese, key=str.casefold) and set(chinese) <= set(names)
    assert not {'DejaVu Sans', 'Arial', 'Times New Roman'} & set(chinese)
    for name in ('Microsoft YaHei', 'SimHei', 'SimSun'):
        assert (name in chinese) == (name in names), name


def test_default_family_prefers_installed_chinese_font(monkeypatch):
    """默认是 Arial 加候选顺序里本机装了的第一个中文字体（按候选顺序，不按字母序）；一个都没有时只有 Arial。"""
    cases = [
        ({'Arial', 'SimHei', 'Microsoft YaHei'}, ('Arial', 'Microsoft YaHei')),
        ({'Arial', 'SimHei', 'Noto Sans CJK SC'}, ('Arial', 'Noto Sans CJK SC')),
        ({'Arial', 'SimHei'}, ('Arial', 'SimHei')),
        ({'Arial', 'DejaVu Sans'}, ('Arial',)),
    ]
    for installed, expected in cases:
        monkeypatch.setattr(fonts, '_family_names', lambda installed=installed: installed)
        assert fonts._default_family() == expected, installed


def test_default_family_draws_chinese(make_dataset):
    """默认字体下，中文的样品名、单位、组名、标题在 PNG、PDF、SVG 里都不缺字（本机没有中文字体时跳过）。"""
    if len(fonts._default_family()) < 2:
        pytest.skip("本机没有候选的中文字体")
    data = make_dataset(['频率 (Hz)', '阻抗 (欧)'], {'样品甲': [[1, 2.0], [2, 3.0]], '样品乙': [[1, 4.0], [2, 5.0]]})
    plotter = DataPlotter(data, groups=Group(data, {'对照组': {'num': [0]}, '实验组': {'num': [1]}}))
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter('always')
        figures = plotter.plot(by='group')
        for drawn in figures.values():
            for fmt in ('png', 'pdf', 'svg'):
                drawn.fig.savefig(io.BytesIO(), format=fmt)
    missing = [str(w.message) for w in caught if 'missing from font' in str(w.message)]
    assert figures and missing == [], missing[:3]


def test_chinese_mixed_with_math(make_dataset, caplog):
    """中文和 ``$…$`` 混写时，轴标题、图例、类别、颜色条、回调里加的文字都不缺字；不需要中文字体的文字保持原来的字体。"""
    default = fonts._default_family()
    if len(default) < 2:
        pytest.skip("本机没有候选的中文字体")
    data = make_dataset(['应变 $\\epsilon$ (%)', '应力 $\\sigma_{xx}$ (MPa)', '温度 $T$ (℃)'],
                        {'样品 $\\alpha$': [[1, 2.0, 3.0], [2, 3.0, 4.0]], 'S $\\beta$': [[1, 4.0, 5.0], [2, 5.0, 6.0]]})
    plotter = DataPlotter(data)

    def add_texts(fig, axes):
        axes['left'].set_title('拉伸 $n=2$\n第二行')
        axes['left'].text(1, 3, 'Stress $x$ 5')             # 没有中文
        axes['left'].text(1, 3, '费用 \\$5 与 \\$6')         # 转义的 $ 不是数学式，逐字回退
        axes['left'].text(1, 3, '$x$ m', family=['DejaVu Sans'])

    curves = plotter.plot(Layer(0, 1), figure_formatter=add_texts)
    mapped = plotter.plot(Layer(0, 1, kind='scatter', mapping=ScatterMap(color=2)))
    bars = plotter.plot_bars(1, reduce='max')
    with caplog.at_level(logging.WARNING), warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter('always')
        for figures in (curves, mapped, bars):
            for drawn in figures.values():
                for fmt in ('png', 'svg'):
                    drawn.fig.savefig(io.BytesIO(), format=fmt)
    missing = [str(w.message) for w in caught if 'missing from font' in str(w.message)]
    missing += [r.getMessage() for r in caplog.records if 'glyph' in r.getMessage()]
    assert missing == [], missing[:3]

    axes = next(iter(curves.values())).axes['left']
    chinese_first = [default[1], default[0]]
    assert axes.xaxis.label.get_fontfamily() == axes.title.get_fontfamily() == chinese_first
    assert [text.get_fontfamily() for text in axes.get_legend().get_texts()] == [chinese_first, list(default)]
    assert [text.get_fontfamily() for text in axes.texts] == [list(default), list(default), ['DejaVu Sans']]


def test_broken_math_shown_literally(make_dataset):
    """写错的数学式按原文显示，不影响重绘、紧凑布局和保存；同一张图里写对的照常解析。"""
    data = make_dataset(['$a_$ (s)', '$x_{$', '温度 $T$'],
                        {'$\\foo$': [[1, 2.0, 3.0], [2, 3.0, 4.0]], '$\\alpha$': [[1, 4.0, 5.0], [2, 5.0, 6.0]]})
    plotter = DataPlotter(data)

    def finish(fig, axes):
        fig.tight_layout()
        axes['left'].set_title('对的 $n$\n错的 $b_$')

    figures = [plotter.plot(Layer(0, 1), figure_formatter=finish),
               plotter.plot(Layer(0, 2, kind='scatter', mapping=ScatterMap(color=1))),
               plotter.plot_bars(1, reduce='max')]
    for result in figures:
        for drawn in result.values():
            for fmt in ('png', 'svg'):
                drawn.fig.savefig(io.BytesIO(), format=fmt)

    axes = next(iter(figures[0].values())).axes['left']
    texts = [axes.xaxis.label, axes.yaxis.label, axes.title, *axes.get_legend().get_texts()]
    assert [text.get_text() for text in texts] == ['$a_$ (s)', '$x_{$', '对的 $n$\n错的 $b_$', '$\\foo$', '$\\alpha$']
    assert [text.get_parse_math() for text in texts] == [False, False, False, False, True]
