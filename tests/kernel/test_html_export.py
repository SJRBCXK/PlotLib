"""验证 HTML 导出页面的尺寸、侧栏和配置组合。

以页面字符串和 Plotly 图形为输入输出进行断言，缩放效果由实际页面的显示流程负责。
"""
import json
import re

import pytest

go = pytest.importorskip("plotly.graph_objects")

from conftest import raises_key

from plotlib.errors import PlotlibKeyError, PlotlibValueError
from plotlib.html_export import build_fit_html, figure_size, write_fit_html


def make_fig(**layout):
    return go.Figure(go.Scatter(x=[1, 2, 3], y=[4, 5, 6], name="S0"), layout=layout)


def canvas_size(page: str) -> tuple[int, int]:
    match = re.search(r'id="fit-canvas" data-fit-width="(\d+)" data-fit-height="(\d+)"', page)
    assert match, "页面里没有画框 #fit-canvas"
    return int(match.group(1)), int(match.group(2))


def test_figure_size_from_layout_or_template():
    """显式图尺寸优先，缺省的维度可由 Plotly 主题补齐。"""
    assert figure_size(make_fig(width=956, height=720)) == (956, 720)
    template = go.layout.Template(layout=dict(width=1200, height=800))
    assert figure_size(make_fig(template=template)) == (1200, 800)
    # layout 显式设置时优先于模板
    assert figure_size(make_fig(template=template, width=500)) == (500, 800)


def test_figure_without_fixed_size_raises():
    """图形和主题都缺少固定尺寸时，导出给出明确提示。"""
    with raises_key(PlotlibValueError, 'html_export.size_required'):
        build_fit_html(make_fig(template=go.layout.Template()), include_plotlyjs="cdn")


def test_page_without_side_panel():
    """没有侧栏时容器尺寸与图形一致，外壳负责缩放。"""
    page = build_fit_html(make_fig(width=956, height=720), include_plotlyjs="cdn")
    assert canvas_size(page) == (956, 720)
    assert 'class="plotly-graph-div"' in page
    assert 'id="fit-side"' not in page
    assert "overflow: hidden" in page                  # 不出现滚动条
    assert '"responsive": false' in page               # 图保持固定尺寸，只由外壳缩放


def test_page_with_side_panel():
    """有侧栏时画布宽度包含间隔，侧栏位于图形之后。"""
    side = '<aside id="my-panel">面板</aside>'
    page = build_fit_html(make_fig(width=956, height=720), side_html=side,
                          side_width=300, gap=24, title="压电 <测试>", include_plotlyjs="cdn")
    assert canvas_size(page) == (956 + 24 + 300, 720)
    # 面板在图之后、位于画框内部
    assert page.index('class="plotly-graph-div"') < page.index(side) < page.index("</main>")
    assert "<title>压电 &lt;测试&gt;</title>" in page   # 标题经过转义


def test_default_title_follows_language(monkeypatch):
    """
    不写标题时按当前语言取默认标题（导出时现查，不在定义函数时定死）；写了的标题原样使用。
    页面根元素的 lang 也跟着当前语言，单张图和单页翻页网页都一样。
    """
    from plotlib import i18n
    from plotlib.backends.plotly_backend import PlotlyPages

    monkeypatch.setattr(i18n, '_language', 'en')
    fig = make_fig(width=956, height=720)
    pages = PlotlyPages(keys=(0, 1), labels=('S0', 'S1'), mode='single', figures=(fig, fig))
    for language, title in (('en', 'Plotly figure'), ('zh-CN', 'Plotly 图表')):
        i18n.set_language(language)
        assert f"<title>{title}</title>" in build_fit_html(fig, include_plotlyjs="cdn"), language
        for page in (build_fit_html(fig, include_plotlyjs="cdn"), build_fit_html(pages, include_plotlyjs="cdn")):
            assert f'<html lang="{language}">' in page, language
    assert "<title>我的图</title>" in build_fit_html(fig, title="我的图", include_plotlyjs="cdn")


def test_no_leftover_placeholders():
    """模板里的占位符必须全部填上；Plotly 自身的 JS 不含 ${...}，可直接检查。"""
    page = build_fit_html(make_fig(width=956, height=720), side_html="<p>x</p>", include_plotlyjs="cdn")
    assert not re.search(r"\$\{?[a-z_]+\}?", page.split("<body>")[0])
    for placeholder in ("${canvas_width}", "${canvas_height}", "$plot_html", "$side_block", "$title"):
        assert placeholder not in page


def test_user_config_overrides_default():
    """调用方可以覆盖 Plotly 配置，同时保留外壳的固定尺寸布局。"""
    page = build_fit_html(make_fig(width=956, height=720), include_plotlyjs="cdn",
                          config={"displayModeBar": False})
    assert '"displayModeBar": false' in page
    assert '"responsive": false' in page


def test_write_does_not_modify_figure(tmp_path):
    """写出 HTML 后，Plotly 图形的原始 JSON 表示保持一致。"""
    fig = make_fig(width=956, height=720)
    before = fig.to_json()
    path = write_fit_html(fig, tmp_path / "out.html", side_html="<p>x</p>", include_plotlyjs="cdn")
    assert path.read_text(encoding="utf-8").startswith("<!doctype html>")
    assert fig.to_json() == before


def test_works_with_plotly_backend(eis_dataset):
    """集成：Plotly 后端按 figsize × dpi 定图的尺寸（多线图默认 (10, 8) 英寸、dpi 100 → 1000 × 800），直接决定画框尺寸。"""
    from plotlib.plotter import DataPlotter

    fig = DataPlotter(eis_dataset, backend='plotly').plot().add_slider()
    page = build_fit_html(fig, side_html="<p>x</p>", include_plotlyjs="cdn")
    assert canvas_size(page) == (1000 + 24 + 300, 800)


def pager_items(page: str) -> list[dict]:
    """翻页网页里写入的各页数据：页名、尺寸和图。"""
    match = re.search(r'id="pager-data">(.*?)</script>', page, re.S)
    assert match, "页面里没有翻页数据"
    return json.loads(match.group(1))


def test_pages_html(eis_dataset):
    """
    单页翻页导出翻页网页：每页的名字、自己的尺寸和图数据都写进页面，Plotly.js 只引入一份，
    打开时停在 initial_page，模板占位符全部填上，各页的图节点带 plotly-graph-div 类名。
    initial_page 不是页键时报错（布尔值不当作整数键），单张图不收 initial_page。
    累积翻页导出那张合成图，initial_page 让它停在对应一档，原合成图不变。
    """
    from plotly.offline import get_plotlyjs

    from plotlib.plot_spec import Layer
    from plotlib.plotter import DataPlotter

    figures = DataPlotter(eis_dataset, backend='plotly', figsize=(6, 4)).plot(Layer(1, 2), by='sample')
    larger = DataPlotter(eis_dataset, backend='plotly', figsize=(8, 5)).plot(Layer(1, 2), by='sample')
    pages = figures.replaced(1, larger[1]).add_page_slider()

    page = build_fit_html(pages, initial_page=1, include_plotlyjs='directory')
    items = pager_items(page)
    assert [(item['label'], item['width'], item['height']) for item in items] == [
        ('S0', 600, 400), ('S1', 800, 500), ('S2', 600, 400)]
    assert [[trace['name'] for trace in item['figure']['data']] for item in items] == [['S0'], ['S1'], ['S2']]
    assert 'data-initial="1"' in page and page.count('src="plotly.min.js"') == 1
    assert not re.search(r"\$\{?[a-z_]+\}?", page)
    embedded = build_fit_html(pages)
    assert embedded.count(get_plotlyjs()[:200]) == 1 and 'data-initial="0"' in embedded

    assert 'div.className = "plotly-graph-div"' in page      # 侧栏脚本按这个类名找图，和单张图的页面一致
    for wrong in (9, True):     # True == 1，但不是页键
        with raises_key(PlotlibKeyError, 'figures.unknown_key', figure=wrong):
            build_fit_html(pages, initial_page=wrong)
    with raises_key(PlotlibValueError, 'html_export.initial_page_figure'):
        build_fit_html(make_fig(width=956, height=720), initial_page=0)

    stacked = figures.add_page_slider('cumulative')
    turned = build_fit_html(stacked, initial_page=2, include_plotlyjs='directory')
    assert '"sliders":[{"active":2' in turned and '"title":{"text":"S2"}' in turned
    assert stacked.fig is not None and stacked.fig.to_dict()['layout']['sliders'][0]['active'] == 0
