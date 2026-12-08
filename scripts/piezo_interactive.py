"""在同一张图中绘制样品的位移与电压曲线，导出附示意图面板的交互 HTML。"""

from pathlib import Path
from typing import Final

from plotlib.dataloader import Dataloader
from plotlib.plotter import DataPlotter
from plotlib.formatters import make_axes_formatter
from plotlib.plot_spec import AxesFormatter, AxisStyle, TickStyle
from plotlib.html_export import write_fit_html

# 右侧压缩示意图面板（含 rev 翻转规则），导出时拼进页面
PANEL_HTML = Path(__file__).parent / "assets" / "piezo_panel.html"
# 导出的页面写到当前目录下的 output/（已加入 .gitignore）
OUTPUT_HTML = Path("output") / "output.html"


COLUMNS_PER_SAMPLE = 6  # 每个样品的列数（含 1 列标识）


dataRowNum_unit1 = 0  # 位移采集时间
dataRowNum_unit2 = 1  # 力
dataRowNum_unit3 = 2  # 位移
dataRowNum_unit4 = 3  # 电压采集时间
dataRowNum_unit5 = 4  # 电压


# Final：类型检查把它当成字面量 'plotly'，plot() 的返回值才是 Plotly 的结果（有 add_slider）。
# 滑块和 write_fit_html 只支持 Plotly，这个脚本不能换成 matplotlib。
backend: Final = "plotly"

# 位移轴使用对数尺度，主刻度采用科学计数法，隐藏次刻度文字。
axes_fmt = make_axes_formatter(
    x=AxisStyle(scale='log', limits=(0.001, None), format='{x:.0e}'),
    y=AxisStyle(limits=(None, 0.002)),
    ticks=TickStyle(minor_labels='none'),
    backend=backend,

)


def main(path=None, output=OUTPUT_HTML):
    """读取数据，生成带滑块的交互图并导出页面到 *output*。*path* 为 None 时弹窗选文件。"""
    output = Path(output)

    data = Dataloader(columns_per_sample=COLUMNS_PER_SAMPLE).load_data(path)




    interactive_plot = DataPlotter(dataset=data,
                                   plotrange=300,
                                   channel_x=dataRowNum_unit3,
                                   channel_y=dataRowNum_unit5,
                                   backend=backend,
                                   )
    fig = interactive_plot.plot(formatters=AxesFormatter(axes=axes_fmt)).add_slider(mode="cumulative")

    # 导出可随窗口等比缩放的页面（PPT 中嵌入不会出现滚动条），右侧附压缩示意图
    output.parent.mkdir(parents=True, exist_ok=True)
    write_fit_html(
        fig, output,
        side_html=PANEL_HTML.read_text(encoding="utf-8"),
        title="压电极化测试",
    )


if __name__ == "__main__":
    main()
