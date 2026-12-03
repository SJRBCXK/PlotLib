"""验证按样品、列名、单位和位置选列。

重点比较输入数据与选列结果的身份、顺序及来源索引。

eis_dataset 的 9 列（便于对照下面的索引）：
    列号    0     1      2       3     4      5       6     7      8
    样品    S0    S0     S0      S1    S1     S1      S2    S2     S2
    单位    Freq  Zs'    Zs''    Freq  Zs'    Zs''    Freq  Zs'    Zs''
"""
import numpy as np
import pytest

from plotlib.errors import PlotlibRuntimeError, PlotlibTypeError, PlotlibValueError
from plotlib.processor import DataProcessLayer

ZS_RE, ZS_IM = "Zs'(ohm)", "Zs''(ohm)"


def select(dataset, *args, **kwargs):
    return DataProcessLayer(dataset).select(*args, **kwargs).Selected_data


# ══════════════════════════════════════════════
# select 的各种条件
# ══════════════════════════════════════════════
def test_select_by_samples(eis_dataset):
    """按样品号选择该样品的通道，并保持其原始顺序。"""
    sel = select(eis_dataset, 'samples', [1, 2])
    assert sel.names == ['S1'] * 3 + ['S2'] * 3
    assert sel.initial_idx == [3, 4, 5, 6, 7, 8]       # 记住在原数据中的位置
    assert sel.sample_idx == [1, 1, 1, 2, 2, 2]        # 样品号保持原值


def test_index_inputs_reject_bool_and_accept_numpy_ints(eis_dataset):
    """
    编号支持 Python 和 NumPy 整数，遇到布尔值报错。

    覆盖分组成员、样品筛选与变换索引。布尔标量可能被当作 0 或 1，
    布尔序列可能被 NumPy 当作掩码，因此两种输入都要覆盖。
    """
    from plotlib.group import Group
    from plotlib.processor import DataTransformer

    entries = [   # 入口（收一个编号或编号列表，返回可比较的结果）、传 bool 时报的错
        (lambda v: Group(eis_dataset, {'A': {'num': v}}).sample_ids('A'), TypeError),
        (lambda v: select(eis_dataset, v).initial_idx, TypeError),
        (lambda v: select(eis_dataset, 'samples', v if isinstance(v, list) else [v]).initial_idx, ValueError),
        (lambda v: DataTransformer(eis_dataset).apply(indicies=v, extended=False).data.tolist(), TypeError),
        (lambda v: DataTransformer(eis_dataset).Reduce('mean', indicies=v, extended=False).data.tolist(), TypeError),
    ]
    for i, (entry, error) in enumerate(entries):
        for bad in (True, [False, True], np.bool_(True)):
            with pytest.raises(error):
                entry(bad)
        for plain, numpy_ints in ((1, np.int64(1)), ([0, 2], [np.int64(0), np.int32(2)])):
            assert entry(numpy_ints) == entry(plain), (i, plain)


def test_select_missing_samples_raises(eis_dataset):
    """样品号写错（数据集里没有）→ ValueError，列出找不到的样品号。回归（1.0 发布前复审）：曾静默只选出存在的。"""
    with pytest.raises(PlotlibValueError) as caught:
        select(eis_dataset, 'samples', [0, 77])
    assert (caught.value.key, caught.value.values) == ('processor.samples_unknown', {'missing': [77], 'available': [0, 1, 2]})


@pytest.mark.parametrize("keyword", ['Samples', 'sample', 'Group1', 'group'])
def test_select_samples_keyword_must_match_exactly(eis_dataset, keyword):
    """
    只有 'samples' 是关键字；其他写法按样品名 / 列标题查找，找不到就报错。
    回归：曾用前缀正则 group\\w* 判断关键字，以 group 开头的样品名会被误当成关键字。
    """
    with pytest.raises(PlotlibValueError) as caught:
        select(eis_dataset, keyword, [0])
    assert (caught.value.key, caught.value.values) == ('processor.selector_not_found', {'value': keyword})


def test_select_by_sample_name(eis_dataset):
    # 只查单位不够：每个样品单位都一样，选错样品也能通过——所以同时查名字和原始位置
    """按样品名匹配所选列。"""
    sel = select(eis_dataset, 'S1')
    assert sel.names == ['S1'] * 3
    assert sel.initial_idx == [3, 4, 5]
    assert sel.units == ["Frequency(Hz)", ZS_RE, ZS_IM]


def test_select_by_unit(eis_dataset):
    """按单位筛选整个数据集里相同单位的列。"""
    sel = select(eis_dataset, ZS_RE)
    assert sel.names == ['S0', 'S1', 'S2']
    assert sel.initial_idx == [1, 4, 7]


def test_select_two_units_orders_by_condition(eis_dataset):
    """多个条件依次累加：先所有样品的 Zs'，再所有样品的 Zs''；通道号随之重排。"""
    sel = select(eis_dataset, ZS_RE, ZS_IM)
    assert sel.units == [ZS_RE] * 3 + [ZS_IM] * 3
    assert sel.sample_idx == [0, 1, 2, 0, 1, 2]
    assert sel.channel_idx == [0, 0, 0, 1, 1, 1]


@pytest.mark.parametrize("args, expected_idx", [
    ((4,),       [4]),
    (([1, 4],),  [1, 4]),
    ((1, 4),     [1, 4]),
], ids=['int', 'list', 'several_ints'])
def test_select_by_index(eis_dataset, args, expected_idx):
    """按列的位置筛选，并核对返回顺序。"""
    sel = select(eis_dataset, *args)
    assert sel.initial_idx == expected_idx
    assert sel.units == [ZS_RE] * len(expected_idx)


def test_select_nested_condition(eis_dataset):
    """元组里放一整套条件，相当于子查询。"""
    assert select(eis_dataset, ('samples', [2])).names == ['S2'] * 3


def test_select_extended_false_keeps_last_condition(eis_dataset):
    """覆盖模式只保留最后一项选择条件的结果。"""
    sel = select(eis_dataset, 'samples', [0], 'samples', [2], extended=False)
    assert sel.names == ['S2'] * 3


def test_selection_is_a_copy(eis_dataset):
    """选出的数据集与原始数值矩阵相互独立。"""
    sel = select(eis_dataset, 'samples', [0])
    sel.data[:] = 0
    assert eis_dataset.data[0, 0] == 1


@pytest.mark.parametrize("args", [
    ('samples',),             # 后面没有列表
    ('samples', (0, 1)),      # 必须是 list，tuple 不行
    ('samples', [0, 'a']),    # 列表里必须全是整数
], ids=['missing', 'tuple', 'non_int'])
def test_select_samples_without_int_list_raises(eis_dataset, args):
    """按样品编号筛选需要规范的整数输入。"""
    with pytest.raises(PlotlibValueError) as caught:
        select(eis_dataset, *args)
    assert caught.value.key == 'processor.samples_argument'


def test_select_inconsistent_units_raises(eis_dataset):
    """跨样品选列时，同一通道的单位必须一致：列 0 是 Freq、列 4 是 Zs' → 报错。"""
    with pytest.raises(PlotlibRuntimeError) as caught:
        select(eis_dataset, 0, 4)
    assert caught.value.key == 'dataset.unit_mismatch'


def test_select_all(eis_dataset):
    """回归：'all' 分支曾以 continue 结尾，跳过了加入已选数据，select('all') 必定报错。"""
    sel = select(eis_dataset, 'all')
    assert sel.names == eis_dataset.names
    assert sel.initial_idx == list(range(9))
    np.testing.assert_array_equal(sel.data, eis_dataset.data)


def test_by_all_keeps_original_positions(eis_dataset):
    """在已选数据上 by('all')：initial_idx 仍指向原始数据，而不是 0..n-1。"""
    sel = DataProcessLayer(eis_dataset).select('samples', [1]).by('all').Selected_data
    assert sel.initial_idx == [3, 4, 5]


@pytest.mark.parametrize("args", [('typo',), (ZS_RE, 'typo')],
                         ids=['alone', 'after_valid'])
def test_unknown_name_raises(eis_dataset, args):
    """
    名字/单位拼错要报错，并指出是哪个。
    回归：曾经静默忽略——单独写时返回空数据；跟在有效条件后时把上一个结果再追加一遍。
    """
    with pytest.raises(PlotlibValueError) as caught:
        select(eis_dataset, *args)
    assert (caught.value.key, caught.value.values) == ('processor.selector_not_found', {'value': 'typo'})


def test_unsupported_condition_type_raises(eis_dataset):
    """不支持的条件类型会得到类型错误。"""
    with pytest.raises(PlotlibTypeError) as caught:
        select(eis_dataset, 1.5)
    assert (caught.value.key, caught.value.values) == ('processor.selector_type', {'type': 'float', 'value': 1.5})


# ══════════════════════════════════════════════
# by：在已选结果上二次筛选
# ══════════════════════════════════════════════
def test_by_filters_previous_selection(eis_dataset):
    """二次筛选只使用上一轮数据，并保留到原输入的列索引。"""
    sel = DataProcessLayer(eis_dataset).select('samples', [1, 2]).by(ZS_RE).Selected_data
    assert sel.names == ['S1', 'S2']
    assert sel.father_idx == [1, 4]       # 在上一层（6 列的已选数据）中的位置
    assert sel.initial_idx == [4, 7]      # 在原始数据中的位置


def test_by_without_select_raises(eis_dataset):
    """没有前置选择时拒绝执行二次筛选。"""
    with pytest.raises(PlotlibRuntimeError) as caught:
        DataProcessLayer(eis_dataset).by(ZS_RE)
    assert caught.value.key == 'processor.by_without_select'


# ══════════════════════════════════════════════
# getdata：底层取列
# ══════════════════════════════════════════════
@pytest.mark.parametrize("kwargs, key", [
    ({},                                   'processor.getdata_no_columns'),
    ({'varlist_idx': []},                  'processor.getdata_no_columns'),
    ({'varname': 'typo', 'varset': ['a']}, 'processor.getdata_no_columns'),   # 名字找不到
    ({'varlist_idx': [0]},                 'processor.getdata_no_father'),
], ids=['nothing', 'empty_list', 'name_not_found', 'no_father'])
def test_getdata_bad_arguments_raise(eis_dataset, kwargs, key):
    """取数入口拒绝不支持的选择参数。"""
    with pytest.raises(PlotlibValueError) as caught:
        DataProcessLayer(eis_dataset).getdata(**kwargs)
    assert caught.value.key == key


# ══════════════════════════════════════════════
# 筛选失败后的状态与列来源
# ══════════════════════════════════════════════
def test_failed_select_changes_nothing(eis_dataset):
    """某个条件失败时整次选择不生效：上一次的结果和 by 的状态都保持原样。"""
    layer = DataProcessLayer(eis_dataset).select('samples', [2])
    for args in ((0, 'missing'), ('missing',)):
        with pytest.raises(ValueError):
            layer.select(*args)
        assert set(layer.Selected_data.sample_idx) == {2}
    with pytest.raises(ValueError):
        layer.by(0, 'missing')
    assert layer.by(0).Selected_data.initial_idx == [6]     # 仍在样品 2 的结果里筛选


def test_column_sources_recorded(eis_dataset):
    """负数位置记成真实位置；从筛选过的子数据集取列，father_idx 是在这个子数据集里的位置。"""
    from plotlib.dataset import DataSet

    picked = select(eis_dataset, -1)
    assert (picked.father_idx, picked.initial_idx) == ([8], [8])
    sub = select(eis_dataset, 'samples', [2])
    taken = DataSet().columns_to_dataset([sub.column[1]], extended=False)
    assert (taken.father_idx, taken.initial_idx) == ([1], [7])
