"""验证图形保存：``DrawnFigure.save``、``Figures.save``、``PlotlyPages.save`` 和文件名工具 ``plotlib.files``。"""
import matplotlib
import matplotlib.pyplot as plt
import numpy as np
import pytest
from conftest import raises_key

from plotlib import DataPlotter, DataSet, Layer
from plotlib.errors import PlotlibKeyError, PlotlibValueError
from plotlib.files import file_names


def named_dataset(names) -> DataSet:
    """每个名字一个样品（号 10、11、…），通道是 t、V。"""
    rows = np.arange(4.)
    out = DataSet()
    out.data = np.column_stack([column for i in range(len(names)) for column in (rows, rows * (i + 1))])
    out.names = [name for name in names for _ in range(2)]
    out.units = ['t (s)', '电压 (V)'] * len(names)
    out.sample_idx = [10 + i for i in range(len(names)) for _ in range(2)]
    out.father_idx = out.initial_idx = list(range(2 * len(names)))
    return out.update_attributes()


def test_matplotlib_save_ignores_window_and_global_settings(tmp_path):
    """像素尺寸是图尺寸 × dpi：不看图窗当前的 dpi 和全局 ``savefig.*``；存完不改图和全局设置。"""
    data = named_dataset(['A'])
    drawn = DataPlotter(data, dpi=80, figsize=(4, 3)).plot(Layer(0, 1))['main']
    path = drawn.save(tmp_path / 'plain.png')
    plain = plt.imread(path)
    assert plain.shape[:2] == (240, 320) and plain[0, 0, 3] == 1
    drawn.fig.dpi = 160                                       # 窗口缩放时图窗的 dpi 会变
    with plt.rc_context({'savefig.bbox': 'tight', 'savefig.dpi': 200, 'savefig.transparent': True,
                         'savefig.facecolor': 'red'}):
        again = plt.imread(drawn.save(tmp_path / 'again.PNG'))
        assert matplotlib.rcParams['savefig.dpi'] == 200
    np.testing.assert_array_equal(again, plain)
    assert drawn.fig.dpi == 160
    large = plt.imread(drawn.save(tmp_path / 'plain.png', dpi=200, transparent=True))
    assert large.shape[:2] == (600, 800) and large[0, 0, 3] == 0

    for suffix, head in (('svg', b'<?xml'), ('pdf', b'%PDF')):
        assert drawn.save(tmp_path / f'v.{suffix}').read_bytes().startswith(head)
    before = path.read_bytes()
    for name in ('a.html', 'a', 'a.csv'):
        with raises_key(PlotlibValueError, 'save.figure_suffix'):
            drawn.save(tmp_path / name)
    for dpi in (0, -1, float('nan'), float('inf'), True, '300'):
        with raises_key(PlotlibValueError, 'save.dpi'):
            drawn.save(path, dpi=dpi)  # type: ignore[arg-type]
    with pytest.raises(FileNotFoundError):
        drawn.save(tmp_path / 'missing' / 'a.png')
    assert path.read_bytes() == before
    assert sorted(item.name for item in tmp_path.iterdir()) == ['again.PNG', 'plain.png', 'v.pdf', 'v.svg']


def test_figures_save_names_files_by_sample(tmp_path):
    """整批保存：用样品名，非法字符换掉、重名加序号，没有名字的用图键；返回路径和图键同序；文件夹自动新建。"""
    data = named_dataset(['A/B', 'a_b', 'Mg 2.5'])
    plotter = DataPlotter(data, figsize=(2, 2))
    figures = plotter.plot(Layer(0, 1), by='sample')
    folder = tmp_path / 'new' / 'figures'
    paths = figures.save(folder, format='.svg')
    assert list(figures) == [10, 11, 12]
    assert [path.name for path in paths] == ['A_B.svg', 'a_b_2.svg', 'Mg 2.5.svg']
    assert all(path.parent == folder and path.is_file() for path in paths)
    single = plotter.plot(Layer(0, 1)).save(folder, dpi=50)
    assert [path.name for path in single] == ['main.png'] and plt.imread(single[0]).shape[:2] == (100, 100)

    assert file_names(['A', 'a', 'A_2', 'A', 'x.', '', ' \t', 'nul', 'COM1.txt', '甲:乙']) == [
        'A', 'a_2', 'A_2_2', 'A_3', 'x', '_', '__2', 'nul_', 'COM1_.txt', '甲_乙']


def test_figures_save_checks_before_creating_the_folder(tmp_path):
    """参数不对时先报错，不留下空文件夹。"""
    data = named_dataset(['A', 'B'])
    image, page = (DataPlotter(data, backend=backend).plot(Layer(0, 1), by='sample')
                   for backend in ('matplotlib', 'plotly'))
    folder = tmp_path / 'new' / 'figures'
    for figures, options, key in ((image, {'format': 'html'}, 'save.figure_suffix'),
                                  (image, {'dpi': -10}, 'save.dpi'),
                                  (page, {'format': 'png'}, 'save.plotly_suffix'),
                                  (page, {'dpi': 300}, 'save.plotly_options'),
                                  *((image, {'format': value}, 'save.figure_format')
                                    for value in (123, '', '.', 'a/png', 'a.png'))):
        with raises_key(PlotlibValueError, key):
            figures.save(folder, **options)  # type: ignore[arg-type]
        assert not list(tmp_path.iterdir()), options


def test_plotly_saves_web_pages_only(tmp_path):
    """Plotly 图和翻页结果存成网页，标题是图名；别的扩展名和图片参数报错，不留文件。"""
    data = named_dataset(['A<1>', 'B'])
    figures = DataPlotter(data, backend='plotly').plot(Layer(0, 1), by='sample')
    paths = figures.save(tmp_path)
    assert [path.name for path in paths] == ['A_1_.html', 'B.html']
    text = paths[0].read_text(encoding='utf-8')
    assert '<title>A&lt;1&gt;</title>' in text and 'Plotly.newPlot' in text

    pages = figures.add_page_slider()
    first, second = (pages.save(tmp_path / 'pages.html', initial_page=page).read_text(encoding='utf-8')
                     for page in (None, 11))
    assert first != second and 'A<1>' in first
    with raises_key(PlotlibKeyError, 'figures.unknown_key'):
        pages.save(tmp_path / 'pages.html', initial_page=0)
    assert (tmp_path / 'pages.html').read_text(encoding='utf-8') == second
    for save in (figures[10].save, pages.save):
        with raises_key(PlotlibValueError, 'save.plotly_suffix'):
            save(tmp_path / 'a.png')
    for dpi, transparent in ((300, False), (None, True)):
        with raises_key(PlotlibValueError, 'save.plotly_options'):
            figures[10].save(tmp_path / 'a.html', dpi=dpi, transparent=transparent)
    assert sorted(path.name for path in tmp_path.iterdir()) == ['A_1_.html', 'B.html', 'pages.html']
