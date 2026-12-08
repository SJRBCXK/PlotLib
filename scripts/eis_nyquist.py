"""
EIS 电化学阻抗谱绘图脚本
用途：绘制 EIS 数据的 Nyquist 图、Bode 图及双轴图
"""

import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter, LogLocator

from plotlib.dataloader import Dataloader
from plotlib.selection import select
from plotlib.compute import group_views, merge, merge_groups, norm, sample_views
from plotlib.plotter import DataPlotter
from plotlib.formatters import make_axes_formatter
from plotlib.plot_spec import AxesFormatter, AxisStyle, Layer
from plotlib.group import Group

# ============================================================
# 数据配置常量
# ============================================================
COLUMNS_PER_SAMPLE = 8  # 每个样品的列数（含 1 列标识）

# 通道编号从 0 开始。
dataRowNum_unit1 = 0  # Frequency
dataRowNum_unit2 = 1  # Real Z (实部阻抗)
dataRowNum_unit3 = 2  # Imaginary Z (虚部阻抗)
dataRowNum_unit4 = 3  # |Z| (阻抗模)
dataRowNum_unit5 = 4  # Phase angle (相角)
dataRowNum_unit6 = 5  # Real Z' (for Nyquist)
dataRowNum_unit7 = 6  # Imaginary Z'' (for Nyquist)

# 分组配置，供 plot(by='group') 使用。
# 样式用标准写法（style.py）：线型 'solid' / 'dash' / 'dot' / 'dashdot'，或自定义虚线 (实线长, 空白长)
data_groups = {
    '1st': {'num': [0, 1], 'linestyle': 'solid'},
    '2nd': {'num': [2, 3], 'linestyle': 'dash'},
    '3rd': {'num': [4, 5], 'linestyle': 'dashdot'},
    '4th': {'num': [6, 7], 'linestyle': 'dot'},
    '5th': {'num': [8, 9], 'linestyle': (3, 5)},
    '6th': {'num': [10, 11], 'linestyle': (5, 7)},
    '7th': {'num': [12, 13], 'linestyle': (7, 9)},
    '8th': {'num': [14, 15], 'linestyle': (3, 11)},
    '9th': {'num': [16, 17], 'linestyle': (5, 5)}
}

# ============================================================
# 格式化器配置
# ============================================================
Nyquist_formatter = make_axes_formatter(
    x=AxisStyle(scale='log', format='{x:.1e}'),
    y=AxisStyle(scale='log', format='{y:.1e}'),
)

NegLog_formatter = make_axes_formatter(
    x=AxisStyle(scale='log', format='{x:.1e}'),
    y=AxisStyle(scale='log', format='{y:.1e}'),
)

def Group_lines_formatter(lines):
    """为每条线设置不同的线型"""
    for i, line in enumerate(lines):
        linestyle = ( i, ( 3*(i+1), 5*(i+1) ) )
        line.set_linestyle(linestyle)




# ============================================================
# 自定义格式化函数
# ============================================================
def eis_log_formatter(ax, _fig):
    """EIS 阻抗谱对数坐标格式化器"""
    ax.grid(True, which='major', linestyle='-', alpha=0.5)
    ax.grid(True, which='minor', linestyle=':', alpha=0.3)
    max_value = max(ax.get_ylim()[1], ax.get_xlim()[1])
    min_value = min(ax.get_ylim()[0], ax.get_xlim()[0])
    max_ax_value = max(abs(max_value), abs(min_value))
    ax.set_ylim(bottom=0, top=-max_ax_value)
    ax.set_xlim(left=0, right=max_ax_value)
    ax_formatter = FuncFormatter(lambda y, _: f"{y:.0e}")
    ax.yaxis.set_major_formatter(ax_formatter)
    ax.xaxis.set_major_formatter(ax_formatter)

def eis_dual_axis_formatter(ax1, ax2, _fig):
    """EIS 双轴格式化器 - 统一设置左右轴格式"""
    # X轴设置（对数刻度）
    ax1.set_xscale('log')
    ax1.grid(True, which='both', alpha=0.3)
    ax1.xaxis.set_major_locator(LogLocator(base=10, numticks=15))

    # Y轴格式设置
    y_formatter = FuncFormatter(lambda y, _: f"{y:.0e}")
    ax1.yaxis.set_major_formatter(y_formatter)
    ax2.yaxis.set_major_formatter(y_formatter)

    # Y轴范围设置
    max_value = max(ax1.get_ylim()[1], ax2.get_ylim()[1])
    min_value = min(ax1.get_ylim()[0], ax2.get_ylim()[0])
    ax1.set_ylim(bottom=0, top=max_value)
    ax2.set_ylim(bottom=0, top=min_value)


# ============================================================
# 按组计算：group_views 逐组给出样品，merge_groups 组成新数据集
# ============================================================

def rev_camp(first, second):
    """
    组内第二个样品减第一个样品（Zs'、Zs''）。
    按行配对：要求组内各样品的频率点相同、按行对齐，否则相减的不是同一频率；
    merge_groups(x=频率通道) 会检查这一点，并把频率放在结果的通道 0。
    """
    return second.values - first.values


def main(path=None, show=True):
    """读取数据并绘制全部图表。*path* 为 None 时弹窗选文件；*show* 为 False 时不调用 ``plt.show()``。"""
    # ============================================================
    # 数据加载
    # ============================================================
    data = Dataloader(columns_per_sample=COLUMNS_PER_SAMPLE).load_data(path)
    groups = Group(data, data_groups)   # 分组只建一次：创建时校验，下面的绘图和计算都用它

    # ============================================================
    # 绘图部分
    # ============================================================
    # --- Nyquist 图（标准线图）---
    Test_pltliner1 = DataPlotter(
        dataset=data,
        channel_x = dataRowNum_unit6,
        channel_y = dataRowNum_unit7
    ).plot(Layer(neglog_y=True), formatters=AxesFormatter(axes=Nyquist_formatter))

    # --- Nyquist 图（分组绘制）---
    Test_pltGliner2 = DataPlotter(
        dataset=data,
        groups=groups,
        channel_x = dataRowNum_unit6,
        channel_y = dataRowNum_unit7
    ).plot(
        Layer(neglog_y=True),
        by='group',
        formatters=AxesFormatter(axes=Nyquist_formatter, lines=Group_lines_formatter),
    )


    # --- Y-Y 子图（Real Z vs -Imaginary Z）---
    Test_pltsubsyy = DataPlotter(
        dataset=data,
    ).plot(
        Layer(dataRowNum_unit6, dataRowNum_unit7, neglog_y=True),
        by='sample',
        formatters=AxesFormatter(axes=NegLog_formatter),
    )
    # 备用方案：使用自定义 eis_log_formatter
    # ).plot(
    #     Layer(dataRowNum_unit6, dataRowNum_unit7),
    #     by='sample',
    #     formatters=AxesFormatter(axes=eis_log_formatter),
    # )

    # --- X-YY 双轴子图（Frequency vs Z components）---
    Test_pltsubsxyy = DataPlotter(
        dataset=data,
    ).plot(
        [Layer(dataRowNum_unit1, dataRowNum_unit6),
         Layer(dataRowNum_unit1, dataRowNum_unit7, side='right', neglog_y=True)],
        by='sample',
        formatters={'left': AxesFormatter(axes=NegLog_formatter), 'right': AxesFormatter(axes=NegLog_formatter)},
        # 整图回调通过 axes['right'] 调整右侧 Y 轴和共用的 X 轴。
        figure_formatter=lambda _fig, axes: (
            axes['right'].spines['right'].set_visible(True),
            axes['right'].spines['top'].set_visible(True),
            axes['right'].set_xscale('log'),
            axes['right'].yaxis.set_major_formatter(FuncFormatter(lambda y, _: f"{y:.1e}"))
        ),
    )
    # 备用方案：使用自定义 eis_dual_axis_formatter
    # ).plot(
    #     [Layer(dataRowNum_unit1, dataRowNum_unit6), Layer(dataRowNum_unit1, dataRowNum_unit7, side='right')],
    #     by='sample',
    #     figure_formatter=lambda fig, axes: eis_dual_axis_formatter(axes['left'], axes['right'], fig),
    # )
    # 每个样品的 |Z|：merge 返回新数据集，保留全部原通道，|Z| 追加为通道 7
    impedance = select(data, "Zs'(ohm)", "Zs''(ohm)")
    norms = {s.id: norm(s.values) for s in sample_views(impedance)}
    data = merge(impedance, norms, units='|Z|(ohm)', label='norm')
    Impendence_pltliner1 = DataPlotter(
        dataset=data,
        channel_x = 0,
        channel_y = 7
    ).plot(formatters=AxesFormatter(axes=Nyquist_formatter))





    # 每组：第二个样品 - 第一个样品；频率放在通道 0，Zs'、Zs'' 的差在通道 1、2（差值单位不变）。
    # groups 绑定的是合并 |Z| 之前的数据；这里只用它的组名和成员样品号，样品号在新数据集里不变
    differences = {name: rev_camp(*members) for name, members in group_views(impedance, groups)}
    RevCampdata_v2 = merge_groups(impedance, groups, differences, x=dataRowNum_unit1,
                                  units=("Zs'(ohm)", "Zs''(ohm)"), label=rev_camp)
    print(RevCampdata_v2.units)

    RevCampdata_v2_pltsubsyy = DataPlotter(
        dataset=RevCampdata_v2,
    ).plot(Layer(0, 2, neglog_y=True), by='sample', formatters=AxesFormatter(axes=NegLog_formatter))

    if show:
        plt.show()


if __name__ == "__main__":
    plt.close('all')        # 只在直接运行时清掉旧图窗；被其他代码调用时保留调用方的图窗
    main()
