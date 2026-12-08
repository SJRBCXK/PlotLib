"""
EIS 介电谱 Bode 图脚本
用途：绘制损耗角正切 tan δ 随频率变化的 Bode 图（全部组 / 分组），
      计算各组内的电导率比与电导率模 |C| 并绘图，以及提取各组 tan δ 损耗峰及其对应频率
"""



import matplotlib.pyplot as plt
import numpy as np
import scipy as sp


from plotlib.dataloader import Dataloader
from plotlib.plotter import DataPlotter
from plotlib.dataset import DataSet
from plotlib.selection import select
from plotlib.compute import ResultColumns, group_views, merge, merge_groups, norm, sample_views
from plotlib.formatters import make_axes_formatter, make_legend_formatter, make_scatter_formatter
from plotlib.plot_spec import AxesFormatter, AxisStyle, Layer, LegendStyle, ScatterStyle
from plotlib.group import Group

# ============================================================
# 数据配置常量
# ============================================================
COLUMNS_PER_SAMPLE = 10  # 每个样品的列数（含 1 列标识）

# 通道编号从 0 开始。
dataRowNum_unit1 = 0  # Frequency
dataRowNum_unit2 = 1  # Permittivity'
dataRowNum_unit3 = 2  # Permittivity''
dataRowNum_unit4 = 3  # Conductivity'
dataRowNum_unit5 = 4  # Conductivity''
dataRowNum_unit6 = 5  # Zp'
dataRowNum_unit7 = 6  # Zp''
dataRowNum_unit8 = 7  # Tan Delta
dataRowNum_unit9 = 8  # Tan Phi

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
    '9th': {'num': [16, 17], 'linestyle': (5, 5)},
    # '10th': {'num': [18, 19], 'linestyle': (7, 7)},
    # '11th': {'num': [20, 21], 'linestyle': (3, 9)},
    # '12th': {'num': [22, 23], 'linestyle': (5, 11)}
}

# ============================================================
# 格式化器配置
# ============================================================
Bode_Delta_formatter = make_axes_formatter(
    x=AxisStyle(scale='log', format='{x:.1e}'),
    y=AxisStyle(scale='linear', format='{y:.1f}'),
)

NegLog_formatter = make_axes_formatter(
    x=AxisStyle(scale='log', format='{x:.1e}'),
    y=AxisStyle(scale='log', format='{y:.2e}'),
)

def Group_lines_formatter(lines):
    """为每条线设置不同的线型"""
    for i, line in enumerate(lines):
        linestyle = ( i, ( 3*(i+1), 5*(i+1) ) )
        line.set_linestyle(linestyle)


# ============================================================
# 自定义格式化函数
# ============================================================






# ============================================================
# 按组计算：group_views 逐组给出样品，merge_groups 组成新数据集
# ============================================================


def rev_camp(first, second):
    """
    组内第二个样品除以第一个样品（电导率实部、虚部）。
    按行配对：要求组内各样品的频率点相同、按行对齐，否则相除的不是同一频率；
    merge_groups(x=频率通道) 会检查这一点，并把频率放在结果的通道 0。
    """
    return second.values / first.values




def f_peak(data):
    """查找首列的局部峰值，返回峰值及其在第二列的频率。"""
    result_data_indice,_= sp.signal.find_peaks(data[:,0].ravel())
    result_tan_values = data[result_data_indice,0].ravel()
    result_freq_values = data[result_data_indice,1].ravel()
    result_data = np.vstack((result_tan_values, result_freq_values)).T

    return  result_data


def main(path=None, show=True):
    """读取数据并绘制全部图表。*path* 为 None 时弹窗选文件；*show* 为 False 时不调用 ``plt.show()``。"""
    # ============================================================
    # 数据加载
    # ============================================================
    data = Dataloader(columns_per_sample=COLUMNS_PER_SAMPLE).load_data(path)
    groups = Group(data, data_groups)   # 分组只建一次：创建时校验，下面的绘图和计算都用它

    # ============================================================
    # 数据处理
    # ============================================================





    # ============================================================
    # 绘图配置
    # ============================================================

    Bode_Plotter_TanDelta = DataPlotter(
        dataset=data,
        channel_x=dataRowNum_unit1,
        channel_y=dataRowNum_unit8
    ).plot(formatters=AxesFormatter(axes=Bode_Delta_formatter))

    Bode_Plotter_TanDelta_group = DataPlotter(
        dataset=data,
        channel_x=dataRowNum_unit1,
        channel_y=dataRowNum_unit8,
        groups=groups
    ).plot(by='group', formatters=AxesFormatter(axes=Bode_Delta_formatter, lines=Group_lines_formatter))




    # 每组：第二个样品 / 第一个样品；频率放在通道 0，两个比值在通道 1、2（比值无量纲，单位写明是哪个比值）
    conductivity = select(data, "Conductivity'(S/cm)", "Conductivity''(S/cm)")
    ratios = {name: rev_camp(*members) for name, members in group_views(conductivity, groups)}
    RevCampdata_v2 = merge_groups(conductivity, groups, ratios, x=dataRowNum_unit1,
                                  units=("Conductivity' ratio", "Conductivity'' ratio"), label=rev_camp)

    RevCampdata_v2_pltsubsyy = DataPlotter(
        dataset=RevCampdata_v2,
        channel_x=0,
        channel_y=2,
    ).plot(formatters=AxesFormatter(axes=NegLog_formatter))



    # 每个样品的 |C|：merge 保留全部原通道，|C| 追加为通道 9
    norms = {s.id: norm(s.values) for s in sample_views(conductivity)}
    data = merge(conductivity, norms, units='|C|(S/cm)', label='norm')
    Conductivity_pltliner1 = DataPlotter(
        dataset=data,
        channel_x = 0,
        channel_y = 9
    ).plot(formatters=AxesFormatter(axes=NegLog_formatter))




    # 结果的名字默认是原样品名，单位写明两个计算结果（柱状图的图例就是这两个单位）；
    # 每个样品的峰数不同，用 extract 只留结果列，没检出峰的样品也保留（全是 NaN）
    tan_delta = select(data, "Tan(Delta)", "Frequency(Hz)")
    peaks = {s.id: ResultColumns(f_peak(s.values), units=('Peak tan δ', 'Peak frequency (Hz)'))
             for s in sample_views(tan_delta)}
    f_delta_peak = merge(tan_delta, peaks, mode='extract')

    # 全部样品都没有检出峰时，下面的汇总图和柱状图没有数据可画。
    if not np.isfinite(f_delta_peak.data).any():
        print("没有检出损耗峰：跳过损耗峰汇总图和柱状图")
        if show:
            plt.show()
        return

    # 汇总图每行对应一个原始样品，保留按输入行顺序检出的第一个峰。
    peak_sample_names = f_delta_peak.names[::2]
    peak_sample_positions = np.arange(len(peak_sample_names))
    first_peaks = f_delta_peak.data[0].reshape(-1, 2)
    peak_summary = DataSet().form_array(
        data=np.column_stack((peak_sample_positions, first_peaks)),
        name=['Loss peaks'] * 3,
        unit=['', 'Peak tan δ', 'Peak frequency (Hz)'],
        sample_idx=0,
        repeat_times=3,
    )


    def format_peak_summary(fig, axes):
        """在共享 X 轴上显示样品标签。"""
        axes['left'].set_xticks(peak_sample_positions, peak_sample_names, fontsize=11, rotation=45, ha='right')
        fig.tight_layout()


    peak_plotter = DataPlotter(peak_summary).plot(
        [Layer(0, 1, kind='scatter'), Layer(0, 2, kind='scatter', side='right')],
        by='sample',
        formatters={
            'left': AxesFormatter(scatter=make_scatter_formatter(ScatterStyle(marker='circle', size=10))),
            'right': AxesFormatter(axes=make_axes_formatter(y=AxisStyle(scale='log')),
                                   scatter=make_scatter_formatter(ScatterStyle(marker='x', size=10))),
        },
        figure_formatter=format_peak_summary,
        legend_title=None,
    )


    # 同一份损耗峰汇总的柱状图模式：每个样品一组柱，两个计算结果（峰值 tan δ、峰频率）各一根，图例是两者的单位。
    # 一个样品可能检出多个峰：plotrange=1 只取第一行，即按行顺序的第一个峰，与上面的汇总图用同一行。
    # 不用 reduce='first'：它逐列取第一个有效值，第一个峰缺频率时会拿第二个峰的频率，和第一个峰的 tan δ 拼在一起。
    # 两者量级相差很大（tan δ 约 0.1，频率 1e3～1e6），Y 轴用对数，矮的那组柱才看得见；单位不同，Y 轴标题自动留空。
    def rotate_sample_labels(fig, axes):
        """样品名较长：X 轴刻度文字斜放，再收紧边距。"""
        ax = axes['left']
        ax.tick_params(axis='x', labelrotation=45, labelsize=11)
        for label in ax.get_xticklabels():
            label.set_horizontalalignment('right')
        fig.tight_layout()


    peak_bars = DataPlotter(f_delta_peak, plotrange=1).plot_bars(
        [0, 1],
        formatters=AxesFormatter(
            axes=make_axes_formatter(y=AxisStyle(scale='log')),
            legend=make_legend_formatter(LegendStyle(position='best')),     # 默认右上角会压住最高的柱
        ),
        figure_formatter=rotate_sample_labels,
    )

    if show:
        plt.show()


if __name__ == "__main__":
    plt.close('all')        # 只在直接运行时清掉旧图窗；被其他代码调用时保留调用方的图窗
    main()
