"""验证各编号入口共用同一条编号规则：收 NumPy 整数，不把 bool 当编号。

eis_dataset 的 9 列（便于对照下面的索引）：
    列号    0     1      2       3     4      5       6     7      8
    样品    S0    S0     S0      S1    S1     S1      S2    S2     S2
    单位    Freq  Zs'    Zs''    Freq  Zs'    Zs''    Freq  Zs'    Zs''
"""
import numpy as np
import pytest

from plotlib.group import Group
from plotlib.selection import select


def test_index_inputs_reject_bool_and_accept_numpy_ints(eis_dataset):
    """
    编号支持 Python 和 NumPy 整数，遇到布尔值报错。

    覆盖分组成员和选列。布尔标量可能被当作 0 或 1，布尔序列可能被 NumPy 当作掩码，因此两种输入都要覆盖。
    样品视图按通道号取列、`norm` 的阶数、`merge_groups` 的 x 见 ``test_compute.py``。
    """
    entries = [   # 入口（收一个编号或编号列表，返回可比较的结果）、传 bool 时报的错
        (lambda v: Group(eis_dataset, {'A': {'num': v}}).sample_ids('A'), TypeError),
        (lambda v: select(eis_dataset, v).columns, TypeError),
        (lambda v: select(eis_dataset, 'samples', v if isinstance(v, list) else [v]).columns, ValueError),
    ]
    for i, (entry, error) in enumerate(entries):
        for bad in (True, [False, True], np.bool_(True)):
            with pytest.raises(error):
                entry(bad)
        for plain, numpy_ints in ((1, np.int64(1)), ([0, 2], [np.int64(0), np.int32(2)])):
            assert entry(numpy_ints) == entry(plain), (i, plain)
