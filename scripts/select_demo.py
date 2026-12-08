"""示范按样品和通道筛选阻抗谱，再逐样品计算阻抗模。"""

from plotlib.dataloader import Dataloader
from plotlib.selection import select
from plotlib.compute import merge, norm, sample_views

COLUMNS_PER_SAMPLE = 8  # 每个样品的列数（含 1 列标识）

# 两个样品条件按给定顺序拼接，再在该选区内筛选实部和虚部通道。
Group = [0,2,1,8,7]
Group2 = [3,4,5,6,9]


def main(path=None, show=True):
    """读取数据，演示选列和逐样品计算并打印结果。*path* 为 None 时弹窗选文件；本脚本不画图，*show* 不起作用。"""
    data = Dataloader(columns_per_sample=COLUMNS_PER_SAMPLE).load_data(path)

    selection = select(data, 'samples', Group, 'samples', Group2).by("Zs'(ohm)", "Zs''(ohm)")
    selected_data = selection.to_dataset()

    # 样品视图沿用原通道号；这里对实部与虚部逐行求范数。提取结果只保留阻抗模列及原样品号。
    norms = {sample.id: norm(sample.values) for sample in sample_views(selection)}
    impendence = merge(selection, norms, mode='extract', units='|Z|(ohm)')

    print(selected_data.names)
    print(selected_data.units)
    print(selected_data.sample_idx)
    print(selected_data.channel_idx)
    print(selected_data.father_idx)
    print(selected_data.initial_idx)
    print(selected_data.column[-1])
    print(impendence.sample_idx)
    # print(impendence.column[-1])


if __name__ == "__main__":
    main()
