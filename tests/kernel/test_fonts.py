"""``plotlib.fonts``：Matplotlib 能用的字体清单、中文字体筛选、默认字体列表，以及默认字体下中文不缺字。

字体清单随机器变化：只断言 Matplotlib 自带的 DejaVu Sans 一定在，本机装没装的常见字体分别检查。
"""
import io
import warnings

import pytest

from plotlib import DataPlotter, Group, available_fonts, fonts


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
        plotter.plot(by='group')
        for drawn in plotter.figures.values():
            for fmt in ('png', 'pdf', 'svg'):
                drawn.fig.savefig(io.BytesIO(), format=fmt)
    missing = [str(w.message) for w in caught if 'missing from font' in str(w.message)]
    assert plotter.figures and missing == [], missing[:3]
