"""``plotlib.combine``：样品间、组内、组间共用一套方法，按参数写出分层公式再计算。

期望值用 `group_views` 循环和 NumPy 直接算，不经过公式。
"""
import numpy as np
import pytest

from conftest import raises_key

from plotlib.combine import COMBINE_VALUES, combine, combine_formula, combine_methods
from plotlib.compute import group_views, sample_views
from plotlib.dataset import DataSet
from plotlib.errors import PlotlibTypeError, PlotlibValueError
from plotlib.formula import FormulaError, run_formula
from plotlib.group import Group
from plotlib.selection import select

TIME = np.arange(1.0, 6.0)                                               # 不从 0 起，算比值时不会除以 0
PEAKS = {3: 2.0, 4: 5.0, 5: 3.0, 6: 10.0, 7: 4.0, 8: 7.0}               # 样品号不从 0 起，和组内位置区分开
CONFIG = {'A': {'num': [3, 4]}, 'B': {'num': [6, 5]}}                   # B 组倒着写；7、8 没编组
VALUES = {'max': np.max, 'min': np.min, 'mean': np.mean,
          'x_at_max': lambda curve: TIME[np.argmax(curve)], 'x_at_min': lambda curve: TIME[np.argmin(curve)]}
COMPARE = {'diff': lambda a, b: a - b, 'ratio': lambda a, b: a / b, 'change': lambda a, b: (a - b) / b * 100}


@pytest.fixture
def data() -> DataSet:
    """六个样品，通道 0 是 t，通道 1、2 各一个峰；峰高已知，偶数号的峰晚一行。"""
    found = DataSet()
    for sample, height in PEAKS.items():
        curve = np.full(5, 1.0)
        curve[1 + sample % 2] = height
        found.expandata(DataSet().form_array(np.column_stack([TIME, curve, curve * 3]), [f'S{sample}'] * 3,
                                             ['t (s)', 'V', '$I_{x}^{y}$'], sample, 3))
    return found


def _columns(output: DataSet, channel: int) -> dict[int, np.ndarray]:
    """结果里每个样品的一个通道。"""
    return {view.id: view[channel] for view in sample_views(output)}


def test_three_uses_share_methods(data):
    """同一种方法用在样品间、组内、组间，结果等于对那一批成员直接算；每种取值方式都核对。"""
    groups = Group(data, CONFIG)
    curves = {view.id: view[1] for view in sample_views(data)}
    batches = {name: [view.id for view in views] for name, views in group_views(data, groups)}
    for value in COMBINE_VALUES:
        taken = curves if value == 'curve' else {sample: VALUES[value](curve) for sample, curve in curves.items()}
        shift = 1 if value == 'curve' else 0                            # 曲线的结果多一列 X
        for how, compare in COMPARE.items():
            pair = combine(data, 1, value, x=0, groups=groups, within=('pair', {'compare': 1, 'reference': 0, 'how': how}))
            for index, members in enumerate(batches.values()):
                np.testing.assert_allclose(_columns(pair, shift)[index], compare(taken[members[1]], taken[members[0]]),
                                           err_msg=f'{value} {how}')
            among = combine(data, 1, value, x=0, among=('pair', {'compare': 8, 'reference': 5, 'how': how}))
            np.testing.assert_allclose(_columns(among, shift)[0], compare(taken[8], taken[5]))
            against = combine(data, 1, value, x=0, among=('reference', {'reference': 5, 'how': how}))
            inside = combine(data, 1, value, x=0, groups=groups, within=('reference', {'reference': 0, 'how': how}))
            for sample in PEAKS:
                np.testing.assert_allclose(_columns(against, 3)[sample], np.broadcast_to(compare(taken[sample], taken[5]), 5))
            assert list(_columns(inside, 3)) == [3, 4, 5, 6]            # 没编组的不参与，样品号不变
            for members in batches.values():
                for sample in members:
                    np.testing.assert_allclose(_columns(inside, 3)[sample],
                                               np.broadcast_to(compare(taken[sample], taken[members[0]]), 5))
            between = combine(data, 1, value, x=0, groups=groups, within=('summary', {'stats': 'mean'}),
                              between=('reference', {'reference': 1, 'how': how}))
            mean = [np.mean([taken[sample] for sample in members], axis=0) for members in batches.values()]
            for index in range(2):                                      # 参考组自己也在结果里
                np.testing.assert_allclose(_columns(between, shift)[index], compare(mean[index], mean[1]))
    everything = combine(data, 1, 'max', among=('summary', {'stats': ['mean', 'max', 'sem']}), all_name='全部')
    heights = np.array(list(PEAKS.values()))
    np.testing.assert_allclose(everything.data, [[heights.mean(), 10, heights.std(ddof=1) / np.sqrt(6)]])
    assert everything.names == ['全部'] * 3 and everything.units == ['mean(max(V))', 'max(max(V))', 'sem(max(V))']


def test_previous_follows_member_order(data):
    """「与前一个比」：样品间按选区次序，组内按方案次序、不跨组，组间按组的次序；第一个得 NaN。"""
    groups = Group(data, CONFIG)                                         # B 组是 6、5
    for how, compare in COMPARE.items():
        step = ('previous', {'how': how})
        among = combine(select(data, 'samples', [7, 3, 5]), 1, 'max', among=step)
        inside = combine(data, 1, 'max', within=step, groups=groups)
        between = combine(data, 1, 'max', within=('summary', {'stats': ['mean']}), between=step, groups=groups)
        cases = [(among, 3, {7: None, 3: (3, 7), 5: (5, 3)}), (inside, 3, {3: None, 4: (4, 3), 6: None, 5: (5, 6)})]
        for output, channel, wanted in cases:
            found = _columns(output, channel)
            assert set(found) == set(wanted)
            for sample, pair in wanted.items():
                want = np.nan if pair is None else compare(PEAKS[pair[0]], PEAKS[pair[1]])
                np.testing.assert_allclose(found[sample], want, err_msg=f'{how} {sample}')
        np.testing.assert_allclose(between.data, [[np.nan, compare(6.5, 3.5)]])
    curves = combine(data, 1, x=0, within=('previous', {'how': 'diff'}), groups=groups, y_range=(None, 9))
    source = {view.id: np.where(view[1] <= 9, view[1], np.nan) for view in sample_views(data)}
    np.testing.assert_allclose(_columns(curves, 3)[5], source[5] - source[6])
    assert np.isnan(_columns(curves, 3)[6]).all() and curves.num_samples == 4


def test_typical_case_and_outputs(data):
    """最大值 → 组内做差 → 各组最大最小：默认只输出最后一步，可以留下中间结果；写出的公式就是实际算的。"""
    groups = Group(data, CONFIG)
    step = {'within': ('pair', {'compare': 1, 'reference': 0, 'how': 'diff'}),
            'between': ('summary', {'stats': ['max', 'min']})}
    last = combine(data, [2, 1], 'max', groups=groups, **step)         # 几个通道逐个算，按给的顺序
    np.testing.assert_allclose(last.data, [[9, -21, 3, -7]])
    assert last.units[:3] == ['max(diff(max($I_{x}^{y}$)))', 'min(diff(max($I_{x}^{y}$)))', 'max(diff(max(V)))']
    kept = combine(data, 1, 'max', groups=groups, keep='within', **step)
    np.testing.assert_allclose(kept.data, [[3, 3, -7, -7, 3, -7]])
    assert kept.units[:3] == ['diff(max(V))', 'max(diff(max(V)))', 'min(diff(max(V)))'] and kept.names[3] == 'B'
    formula = combine_formula('max', keep=['value', 'within'], **step)
    assert (formula.layer, formula.outputs) == ('sample', ('value', 'within_diff', 'between_max', 'between_min'))
    again = run_formula(select(data, 'samples', [3, 4, 5, 6]), formula.rows, outputs=formula.outputs, each=1, groups=groups)
    direct = combine(data, 1, 'max', groups=groups, keep=('value', 'within'), **step)
    np.testing.assert_array_equal(again.data, direct.data)
    # 组内几个统计量时指定用哪个；组间按组等权，不按样品数
    uneven = Group(data, {'A': {'num': [3]}, 'B': {'num': [4, 5, 6]}})
    out = combine(data, 1, 'max', groups=uneven, within=('summary', {'stats': ['std', 'mean']}), feed='mean',
                  between=('summary', {'stats': ['mean']}))
    np.testing.assert_allclose(out.data, [[(2 + 6) / 2]])
    # 最大值位置的标题写 X 的标题；X 没选进选区也能用；也可以按行序号
    located = combine(select(data, 'V'), 1, 'x_at_max', x=0, among=('summary', {'stats': ['min']}))
    assert located.units == ['min(t (s) at max(V))'] and located.data.tolist() == [[2]]
    by_row = combine(data, 1, 'x_at_max', x='index', among=('summary', {'stats': ['min', 'max']}))
    assert by_row.data.tolist() == [[1, 2]] and by_row.units[0] == 'min(index at max(V))'


def test_y_range_masks_values_but_keeps_rows(data):
    """限定 Y 范围：范围外的值当缺测，行和 X 都留着，两端都包含；断开的曲线仍逐行对齐，每种取值方式都跳过范围外的值；
    一个点都没有的样品得到缺测。写成公式的第一行，标题写明范围；两端都不限时和不写一样。"""
    curves = {view.id: view[1] for view in sample_views(data)}
    mean = ('summary', {'stats': ['mean']})
    for span, inside in (((2, 5), lambda y: (y >= 2) & (y <= 5)), ((None, 4), lambda y: y <= 4), ((3, None), lambda y: y >= 3)):
        masked = {sample: np.where(inside(curve), curve, np.nan) for sample, curve in curves.items()}
        table = np.column_stack([masked[3], masked[4]])
        expected = [np.nan if np.isnan(row).all() else np.nanmean(row) for row in table]
        found = combine(select(data, 'samples', [3, 4]), 1, x=0, y_range=span, among=mean)
        np.testing.assert_allclose(found.data, np.column_stack([TIME, expected]))
        for value in COMBINE_VALUES[1:]:
            out = combine(data, 1, value, x=0, y_range=span, among=mean)
            taken = [VALUES[value](np.where(np.isnan(curve), {'max': -99, 'x_at_max': -99}.get(value, 99), curve))
                     if value != 'mean' else np.nanmean(curve) for curve in masked.values() if not np.isnan(curve).all()]
            np.testing.assert_allclose(out.data, [[np.mean(taken)]], err_msg=f'{value} {span}')
    formula = combine_formula('max', y_range=(-0.5, 5), among=mean)
    assert formula.rows[:2] == (('part', 'where(-0.5 <= y <= 5, y, nan)', 'sample'), ('value', 'max(part)', 'sample'))
    assert formula.titles == ('mean(max({y} in [-0.5, 5]))',)
    assert combine_formula('mean', y_range=(1e-9, None), among=mean).rows[0][1] == 'where(y >= 1e-09, y, nan)'
    assert combine_formula('max', y_range=(None, None), among=mean) == combine_formula('max', among=mean)
    wrong: list = [((5, 2), PlotlibValueError, 'compute.span_order'), ((np.nan, 2), PlotlibValueError, 'compute.span_nan'),
                   (('1', 2), PlotlibTypeError, 'compute.span_type')]
    for span, error, key in wrong:
        with raises_key(error, key):
            combine_formula('max', y_range=span, among=mean)


def test_combine_methods_describe_parameters():
    """方法清单给出每个参数的类型和可选的值，每个可选的值都能写出公式。"""
    methods = combine_methods()
    assert {name: [(p.name, p.type) for p in method.parameters] for name, method in methods.items()} == {
        'summary': [('stats', 'choices')],
        'pair': [('compare', 'member'), ('reference', 'member'), ('how', 'choice')],
        'reference': [('reference', 'member'), ('how', 'choice')],
        'previous': [('how', 'choice')],
    }
    assert [method.per_member for method in methods.values()] == [False, False, True, True]
    (stats,) = methods['summary'].parameters
    formula = combine_formula('max', within=('summary', {'stats': stats.choices}))
    assert [column.split('_')[1] for column in formula.outputs] == list(stats.choices)
    with pytest.raises(TypeError):
        methods['other'] = methods['pair']  # type: ignore[index]


def test_combine_rejects_bad_settings(data):
    """方法、参数、取值、步骤和分组写得不对都报错；有一组不合格就整体报错并指出组名。"""
    groups = Group(data, CONFIG)
    pair = ('pair', {'compare': 1, 'reference': 0, 'how': 'diff'})
    mean = ('summary', {'stats': ['mean']})
    cases: list = [   # (参数, 键)
        ({'value': 'median', 'within': mean}, 'combine.value_unknown'),
        ({'value': 'curve', 'within': mean}, 'combine.x_needed'),
        ({'value': 'x_at_max', 'within': mean}, 'combine.x_needed'),
        ({}, 'combine.steps_missing'),
        ({'between': mean}, 'combine.steps_missing'),
        ({'among': mean, 'within': mean}, 'combine.steps_conflict'),
        ({'within': ('other', {})}, 'combine.method_unknown'),
        ({'within': ('pair', {**pair[1], 'reference': 1})}, 'combine.same_member'),
        ({'within': ('pair', {**pair[1], 'how': 'percent'})}, 'combine.choice'),
        ({'within': ('summary', {'stats': []})}, 'combine.choice'),
        ({'within': ('summary', {'stats': ['mean', 'mean']})}, 'combine.choice'),
        ({'within': ('summary', {'stats': 3})}, 'combine.choice'),
        ({'within': ('reference', {'reference': 0, 'how': 'diff'}), 'between': mean}, 'combine.between_per_member'),
        ({'within': ('previous', {'how': 'diff'}), 'between': mean}, 'combine.between_per_member'),
        ({'within': ('summary', {'stats': ['mean', 'std']}), 'between': mean}, 'combine.feed'),
        ({'within': mean, 'between': mean, 'feed': 'std'}, 'combine.feed'),
        ({'within': mean, 'feed': 'mean'}, 'combine.feed_unused'),
        ({'within': mean, 'keep': ['within']}, 'combine.keep_unknown'),
        ({'value': 'curve', 'x': 0, 'within': mean, 'keep': ['value']}, 'combine.keep_unknown'),
    ]
    for settings, key in cases:
        with raises_key(PlotlibValueError, key) as caught:
            combine_formula(**{'value': 'max', **settings})
        assert str(caught.value)
    for step, key in [('mean', 'combine.step_type'), (('pair', {'compare': 1}), 'combine.params'),
                      (('pair', {**pair[1], 'x': 0}), 'combine.params'),
                      (('pair', {**pair[1], 'compare': True}), 'combine.member'),
                      (('pair', {**pair[1], 'compare': -1}), 'combine.member')]:
        with raises_key(PlotlibTypeError, key):
            combine_formula('max', within=step)  # type: ignore[arg-type]
    with raises_key(PlotlibValueError, 'combine.x_in_channels', channel=0):
        combine(data, [1, 0], x=0, among=mean)
    with raises_key(PlotlibValueError, 'formula.groups_missing'):
        combine(data, 1, 'max', within=mean)
    with raises_key(PlotlibValueError, 'formula.groups_unused'):
        combine(data, 1, 'max', among=mean, groups=groups)
    with raises_key(PlotlibValueError, 'compute.group_samples_missing', group='B', missing=[6, 5]):
        combine(select(data, 'samples', [3, 4, 7]), 1, 'max', within=mean, groups=groups)
    short = Group(data, {'A': {'num': [3, 4]}, 'B': {'num': [5]}})
    with raises_key(FormulaError, 'formula.path_member', group='B', index=1, count=1) as caught:
        combine(data, 1, 'max', within=pair, groups=short)
    assert isinstance(caught.value, FormulaError) and caught.value.row is None      # 公式不是用户写的，不提第几行
    shared = Group(data, {'A': {'num': [3, 4]}, 'B': {'num': [4, 5]}})
    combine(data, 1, 'max', within=pair, groups=shared)                             # 每组一个时可以重复
    with raises_key(PlotlibValueError, 'formula.sample_in_groups', sample=4):
        combine(data, 1, 'max', within=('reference', {'reference': 0, 'how': 'diff'}), groups=shared)
