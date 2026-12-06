"""验证分组的成员规范、查询和修改接口。

用同一个数据集检查不同输入表示、保留顺序、配置副本和批量失败时的回滚。

  - 创建时校验每个分组的配置，并把 'num' 统一格式化为 list[int]；
  - 读接口返回副本；修改只能通过 add / set / delete，且先校验、再修改。
  （校验与格式化的内部函数 _check_group / _resolve_num 不直接测，都通过 Group 测）

─────────────────────────────────────────────────────────────────
本文件用到的写法（对应 learning/testing/LEARNING_PLAN.md 的 Step 1~3）：
  - assert                        断言结果（Step 1）
  - pytest.raises(...) as caught  断言必须报错，并检查报错的键和参数（Step 2；报错文字随语言变，不比对原文）
  - @pytest.mark.parametrize      一个测试函数跑多组输入（Step 3）

运行方式（在项目根目录 PlotLib/ 下）：
    python -m pytest -v
─────────────────────────────────────────────────────────────────
"""
import numpy as np
import pytest

from plotlib.dataset import DataSet
from plotlib.errors import PlotlibError, PlotlibTypeError, PlotlibValueError
from plotlib.group import Group, GroupBuilder


@pytest.fixture
def six_samples():
    """样品 0 ~ 5 各一列：下面的 num 写法会用到 0 ~ 5 的样品号。"""
    ds = DataSet()
    for sample in range(6):
        ds.expandata(DataSet().form_array(np.ones(2), [f'S{sample}'], ['x'], sample))
    return ds


# ──────────────────────────────────────────────
# 合法输入：各种写法的 num 都格式化为 list[int]
# 每一行是一个测试点：(输入, 期望结果)，加新情况只需加一行
# ──────────────────────────────────────────────
@pytest.mark.parametrize("num, expected", [
    ([0, 1, 2],              [0, 1, 2]),   # 标准写法
    ((1, 2),                 [1, 2]),
    (5,                      [5]),         # 单个样品写成 int
    (range(3, 6),            [3, 4, 5]),   # 连续样品写成 range
    (0,                      [0]),         # 样品号 0 合法——旧写法 `if not num` 会把它当成「空」跳过
    (np.int64(3),            [3]),         # 样品号可能来自 numpy 计算
    (np.array([1, 2]),       [1, 2]),
], ids=['list', 'tuple', 'int', 'range', 'zero', 'np_int', 'ndarray'])
def test_num_is_normalized_to_list(six_samples, num, expected):
    """各种合法写法的 num 都被转成 list[int]。"""
    assert Group(six_samples, {'A': {'num': num}}).sample_ids('A') == expected


@pytest.mark.parametrize("num", [np.int64(3), np.array([1, 2]), (1, 2)],
                         ids=['np_int', 'ndarray', 'tuple'])
def test_elements_are_python_int(six_samples, num):
    """元素是 Python 原生 int，而不是 np.int64 之类（下游可放心当普通整数用）。"""
    result = Group(six_samples, {'A': {'num': num}}).sample_ids('A')
    assert all(type(i) is int for i in result)


def test_only_num_is_formatted(six_samples):
    """原地格式化只改 num（range → list），样式字段只校验、原样保留（RGB 元组不会被改成色号）。"""
    config = {'num': range(0, 3), 'linestyle': 'dash', 'color': (255, 0, 0)}
    Group(six_samples, {'A': config})
    assert config == {'num': [0, 1, 2], 'linestyle': 'dash', 'color': (255, 0, 0)}


# ──────────────────────────────────────────────
# 非法输入：必须报错
# 原则：一个 pytest.raises 只包一次调用——包住循环的话，
#       第一次报错就跳出 with 块，后面的输入根本不会执行
# ──────────────────────────────────────────────
def test_num_missing_raises_value_error(six_samples):
    """配置里没有 'num' 时，抛出 ValueError。"""
    with pytest.raises(ValueError):
        Group(six_samples, {'A': {'linestyle': 'dash'}})


@pytest.mark.parametrize("num", [[], range(0), np.array([])],
                         ids=['empty_list', 'empty_range', 'empty_ndarray'])
def test_num_empty_raises_value_error(six_samples, num):
    """num 为空时，抛出 ValueError（不再像旧版那样悄悄跳过这一组）。"""
    with pytest.raises(ValueError):
        Group(six_samples, {'A': {'num': num}})


@pytest.mark.parametrize("num", ['0,1', None, 3.14, object()],
                         ids=['str', 'None', 'float', 'object'])
def test_num_invalid_type_raises_type_error(six_samples, num):
    """num 不是 int / list / tuple / range / ndarray 时，抛出 TypeError。"""
    with pytest.raises(TypeError):
        Group(six_samples, {'A': {'num': num}})


@pytest.mark.parametrize("num", [[1.9], ['2'], [0, 1.5], np.array([1.0, 2.0])],
                         ids=['float', 'str', 'mixed', 'float_ndarray'])
def test_num_elements_must_be_integers(six_samples, num):
    """
    容器本身合法、但元素不是整数时，也要报 TypeError 并指出组名。
    回归：曾经直接 int() 转换，[1.9] 被截成 [1]，写错的样品号静默变成另一个样品。
    """
    with pytest.raises(PlotlibTypeError) as caught:
        Group(six_samples, {'A': {'num': num}})
    assert (caught.value.key, caught.value.values['group']) == ('group.num_not_integer', 'A')


@pytest.mark.parametrize("config, key", [
    ({'linestyle': 'dash'},             'group.num_missing'),
    ({'num': []},                       'group.num_empty'),
    ({'num': 'abc'},                    'group.num_type'),
    ([0, 1],                            'group.config_not_dict'),     # 简写：配置不是字典
    ({'num': [0, 0]},                   'group.num_duplicate'),
    ({'num': [9]},                      'group.num_unknown'),
    ({'num': [0], 'linestyle': '--'},   'group.style_invalid'),       # 线型不是标准写法
    ({'num': [0], 'marker': 1},         'group.style_invalid'),       # 标记类型不对
    ({'num': [0], 'color': 'tab:red'},  'group.style_invalid'),       # 颜色不是标准写法
], ids=['missing', 'empty', 'bad_type', 'not_dict', 'duplicate', 'unknown_sample',
        'bad_linestyle', 'bad_marker', 'bad_color'])
def test_error_message_names_the_group(six_samples, config, key):
    """报错要指出是哪个组写错了——配置里有十几组时，这是定位问题的唯一线索。组名作为参数带在报错里。"""
    with pytest.raises(PlotlibError) as caught:
        Group(six_samples, {'第3组': config})
    assert (caught.value.key, caught.value.values['group']) == (key, '第3组')
    assert "'第3组'" in str(caught.value)


# ══════════════════════════════════════════════
# Group：读接口（eis_dataset 有样品 0、1、2）
# ══════════════════════════════════════════════
def make_config():
    """每个测试拿一份新的配置，避免测试之间互相影响。"""
    return {'B': {'num': [2, 0], 'linestyle': 'dash', 'label': '对照'},
            'A': {'num': [1]}}


def test_group_read_interface(eis_dataset):
    """分组名和样品号都保持书写顺序（顺序就是角色）；options 是 num 以外的字段。"""
    group = Group(eis_dataset, make_config())
    assert group.names == ['B', 'A']
    assert list(group) == ['B', 'A']
    assert group.sample_ids('B') == [2, 0]
    assert group.options('B') == {'linestyle': 'dash', 'label': '对照'}
    assert group.options('A') == {}


def test_group_style_interface(eis_dataset):
    """
    三个样式读接口按原样返回用户写的标准写法（翻译是后端的事）；没写时返回 None，不打印。
    options 仍然返回 num 以外的全部字段，包括这三项。
    """
    group = Group(eis_dataset, {
        'A': {'num': [0, 1], 'linestyle': 'dash', 'marker': 'circle', 'color': (255, 0, 0)},
        'B': {'num': [2]},
    })
    assert group.linestyle('A') == 'dash'
    assert group.marker('A') == 'circle'
    assert group.color('A') == (255, 0, 0)
    assert (group.linestyle('B'), group.marker('B'), group.color('B')) == (None, None, None)
    assert group.options('A') == {'linestyle': 'dash', 'marker': 'circle', 'color': (255, 0, 0)}


def test_group_custom_dash_is_kept(eis_dataset):
    """自定义虚线 (实线长, 空白长) 也是标准写法，按原样保存（EIS 脚本在用）。"""
    group = Group(eis_dataset, {'A': {'num': [0], 'linestyle': (3, 5)}})
    assert group.linestyle('A') == (3, 5)


def test_group_marker_none_is_kept(eis_dataset):
    """组的标记可以写 'none'（这组的折线不画标记，散点回到默认标记，见 test_backend_parity），按原样保存。"""
    group = Group(eis_dataset, {'A': {'num': [0], 'marker': 'none'}})
    assert group.marker('A') == 'none'


@pytest.mark.parametrize("field, value, error", [
    ('linestyle', '--',         ValueError),    # matplotlib 写法
    ('linestyle', 'dashed',     ValueError),
    ('linestyle', (0, (3, 5)),  TypeError),     # matplotlib 原生元组
    ('linestyle', 5,            TypeError),
    ('marker',    'o',          ValueError),
    ('color',     'tab:red',    ValueError),    # matplotlib 特有写法
    ('color',     (1.0, 0, 0),  TypeError),
], ids=['ls_symbol', 'ls_word', 'ls_mpl_tuple', 'ls_int', 'marker_symbol', 'color_name', 'color_float'])
def test_group_style_must_be_standard(eis_dataset, field, value, error):
    """样式字段只收标准写法：创建时就报错（不等到画图），信息里有分组名和写错的值。"""
    with pytest.raises(error) as excinfo:
        Group(eis_dataset, {'A': {'num': [0], field: value}})
    assert isinstance(excinfo.value, PlotlibError) and excinfo.value.key == 'group.style_invalid'
    assert (excinfo.value.values['group'], excinfo.value.values['field']) == ('A', field)
    assert repr(value) in str(excinfo.value)        # 写错的值来自样式检查的原话


def test_group_num_is_normalized(eis_dataset):
    """num 的各种写法：range / int 都转成 list[int]。"""
    group = Group(eis_dataset, {'A': {'num': range(0, 2)}, 'B': {'num': 2}})
    assert group.sample_ids('A') == [0, 1]
    assert group.sample_ids('B') == [2]


def test_group_read_returns_copies(eis_dataset):
    """读接口不能变成写的后门：改返回值不影响 Group。要修改请用 add / set / delete。"""
    group = Group(eis_dataset, make_config())
    group.sample_ids('B').append(9)
    group.options('B')['linestyle'] = 'dot'
    assert group.sample_ids('B') == [2, 0]
    assert group.options('B') == {'linestyle': 'dash', 'label': '对照'}


def test_group_source_config_is_normalized_but_not_regrouped(eis_dataset):
    """
    创建时将配置中每组的 num 原地规范化为 list[int]。
    增删改只改 Group 自己的外层字典，不往原字典里加、删分组。
    """
    config = {'A': {'num': range(0, 2)}, 'B': {'num': [2]}}
    group = Group(eis_dataset, config)
    assert config['A']['num'] == [0, 1]              # 原地格式化
    group.add({'C': {'num': [1]}}).delete('B')
    assert list(config) == ['A', 'B']                # 增删改不影响原字典


# ══════════════════════════════════════════════
# Group：创建时校验
# ══════════════════════════════════════════════
def test_group_config_errors(eis_dataset):
    """
    创建时的配置错误：报错类型、键和参数都对。简写 {'A': [0, 1]} 要提示正确写法，而不是报「缺少 num」；
    num 为空不能静默变成空分组（回归：_check_group 曾漏掉「为空」）；同一分组里样品号重复没有实验意义；
    样品号不存在时带上不存在的和已有的样品号。
    """
    cases = [
        ({'A': [0, 1]},                    PlotlibTypeError,  'group.config_not_dict', {'group': 'A'}),
        ({'A': {'linestyle': 'dash'}},     PlotlibValueError, 'group.num_missing',     {'group': 'A'}),
        ({'A': {'num': []}},               PlotlibValueError, 'group.num_empty',       {'group': 'A'}),
        ({'A': {'num': [0, 1, 0]}},        PlotlibValueError, 'group.num_duplicate',   {'group': 'A', 'sample': 0}),
        ({'bad': {'num': [0, 5]}},         PlotlibValueError, 'group.num_unknown',
         {'group': 'bad', 'missing': [5], 'available': [0, 1, 2]}),
        ({'A': {'num': 'abc'}},            PlotlibTypeError,  'group.num_type',        {'group': 'A', 'type': 'str'}),
        ([('A', {'num': [0]})],            PlotlibTypeError,  'group.configs_not_dict', {'type': 'list'}),
    ]
    for config, error, key, values in cases:
        with pytest.raises(error) as caught:
            Group(eis_dataset, config)  # type: ignore[arg-type]
        assert (type(caught.value), caught.value.key, caught.value.values) == (error, key, values), key


def test_group_unknown_name_raises(eis_dataset):
    """查询未知组名时清楚提示该分组不存在。"""
    group = Group(eis_dataset, make_config())
    for read in (group.sample_ids, group.options, group.linestyle, group.marker, group.color, group.hatch):
        with pytest.raises(PlotlibValueError) as caught:
            read('C')
        assert (caught.value.key, caught.value.values) == ('group.not_found', {'group': 'C'}), read.__name__


# ══════════════════════════════════════════════
# Group：修改（add / set / delete）与导出（to_config）
# ══════════════════════════════════════════════
def test_group_set_replaces_whole_group_in_place(eis_dataset):
    """set 整体替换已有分组：旧字段（label）不保留，位置不变。"""
    group = Group(eis_dataset, make_config())
    assert group.set({'B': {'num': [2, 0, 1], 'linestyle': 'dot'}}) is group
    assert group.sample_ids('B') == [2, 0, 1]
    assert group.options('B') == {'linestyle': 'dot'}
    assert group.names == ['B', 'A']


def test_group_add_appends_new_group(eis_dataset):
    """新增组按调用顺序追加到末尾。"""
    group = Group(eis_dataset, make_config())
    assert group.add({'C': {'num': [1]}}) is group
    assert group.names == ['B', 'A', 'C']


def test_group_delete(eis_dataset):
    """删除既有组后，其余分组和顺序保留。"""
    group = Group(eis_dataset, make_config())
    assert group.delete('A') is group
    assert group.names == ['B']


@pytest.mark.parametrize("operation, key, values", [
    (lambda g: g.add({'A': {'num': [0]}, 'D': {'num': [1]}}), 'group.add_existing', {'groups': ['A']}),
    (lambda g: g.set({'C': {'num': [0]}, 'B': {'num': [1]}}), 'group.set_missing', {'groups': ['C']}),
    (lambda g: g.delete('C'), 'group.not_found', {'group': 'C'}),
], ids=['add_existing', 'set_missing', 'delete_missing'])
def test_group_modify_wrong_name_raises(eis_dataset, operation, key, values):
    """新增已有的组、替换或删除没有的组都报错，指出是哪几个组；分组一个都不改。"""
    group = Group(eis_dataset, make_config())
    with pytest.raises(PlotlibValueError) as caught:
        operation(group)
    assert (caught.value.key, caught.value.values) == (key, values)
    assert group.to_config() == Group(eis_dataset, make_config()).to_config()


@pytest.mark.parametrize("operation", [
    lambda g: g.set({'B': {'num': [5]}}),                         # 样品号不存在
    lambda g: g.add({'C': {'num': [1]}, 'D': {'num': [0, 0]}}),   # 第二个分组有重复
    lambda g: g.set({'B': {'num': [2], 'linestyle': '--'}}),      # 线型不是标准写法
], ids=['set_unknown_sample', 'add_partly_invalid', 'set_bad_linestyle'])
def test_group_modify_validates_before_changing(eis_dataset, operation):
    """先校验全部、再修改：有任何一个分组不合法，就一个都不改。"""
    group = Group(eis_dataset, make_config())
    with pytest.raises(ValueError):
        operation(group)
    assert group.names == ['B', 'A']
    assert group.sample_ids('B') == [2, 0]


def test_failed_group_change_leaves_caller_config_alone(eis_dataset):
    """
    配置校验失败时，分组对象和调用方的字典都保持原样。

    覆盖后续分组无效、添加重名以及更新不存在的分组，确认先通过校验的成员编号
    也不会提前改写。全部校验通过时，成员编号按约定原地整理成列表。
    """
    scenarios = [   # 调用方的字典（每次新造）、拿它做的操作
        (lambda: {'A': {'num': range(0, 2)}, 'B': {'num': [5]}}, lambda g, c: Group(eis_dataset, c)),
        (lambda: {'C': {'num': (0, 1)}, 'D': {'num': [0, 0]}}, lambda g, c: g.add(c)),
        (lambda: {'C': {'num': (0, 1)}, 'A': {'num': (2,)}}, lambda g, c: g.add(c)),      # A 已存在
        (lambda: {'B': {'num': (0, 1)}, 'Z': {'num': (2,)}}, lambda g, c: g.set(c)),      # Z 不存在
    ]
    for i, (make_caller, operation) in enumerate(scenarios):
        group = Group(eis_dataset, make_config())
        before = group.to_config()
        caller = make_caller()
        with pytest.raises(ValueError):
            operation(group, caller)
        assert caller == make_caller(), i               # range、元组没被改成列表
        assert group.to_config() == before, i

    group = Group(eis_dataset, make_config())
    caller = {'C': {'num': (0, 1)}}
    group.add(caller)
    assert caller['C']['num'] == [0, 1] and group.sample_ids('C') == [0, 1]


def test_group_to_config_returns_new_dict(eis_dataset):
    """to_config 输出当前配置的新字典；num 是规范化后的列表；改它不影响 Group。"""
    group = Group(eis_dataset, {'A': {'num': range(0, 2), 'linestyle': 'dash'}})
    group.add({'C': {'num': [2]}})
    config = group.to_config()
    assert config == {'A': {'num': [0, 1], 'linestyle': 'dash'}, 'C': {'num': [2]}}
    config['A']['num'].append(2)
    assert group.sample_ids('A') == [0, 1]


# ──────────────────────────────────────────────
# GroupBuilder：按样品名排序、批量切分、生成配置和脚本代码
# ──────────────────────────────────────────────
def named_samples(names):
    """每个名字一个样品，样品号按列表顺序从 0 起。"""
    ds = DataSet()
    for sample, name in enumerate(names):
        ds.expandata(DataSet().form_array(np.ones(2), [name], ['x'], sample))
    return ds


# 前端 12-02 整理的样例：输入顺序 → 期望顺序
NATURAL_ORDER_CASES = [
    (['Run10', 'run2', 'RUN1'], ['RUN1', 'run2', 'Run10']),                       # 忽略大小写
    (['Mg15.txt', 'Mg 7.5', 'Mg 2.5.txt', 'Mg 10', 'Mg 1.txt'],                     # 小数按数值，略过扩展名
     ['Mg 1.txt', 'Mg 2.5.txt', 'Mg 7.5', 'Mg 10', 'Mg15.txt']),
    (['样品10', '样品 ２', '样品1'], ['样品1', '样品 ２', '样品10']),                  # 全角数字，文字与数字间的空格
    (['X1.2.10', 'X1.2.2'], ['X1.2.2', 'X1.2.10']),                               # 多个点：逐段比较，不当小数
    (['X1.10.2', 'X1.9.2'], ['X1.9.2', 'X1.10.2']),                               # 同上；当小数比会得出 1.10 < 1.9
    (['Ｍｇ２.csv', 'mg 02', 'MG2.txt'], ['Ｍｇ２.csv', 'mg 02', 'MG2.txt']),       # 比较键相同：保持原顺序
]

# 重排工具沿用至今的线型：前 4 组标准词，之后是循环生成的自定义虚线 (实线段, 空白段)
EXPECTED_LINESTYLES = ['solid', 'dash', 'dashdot', 'dot', (3, 5), (5, 7), (7, 9), (3, 11), (5, 5), (7, 7)]

FIRST_NAMES = ['1st', '2nd', '3rd', '4th', '5th', '6th', '7th', '8th', '9th', '10th']

# 组名是从 1 开始的英文序数词（下标从 0 起），任意组数同一套规则：看个位，末两位是 11 ~ 13 时一律 th
EXPECTED_ORDINALS = {0: '1st', 1: '2nd', 2: '3rd', 3: '4th', 9: '10th',
                     10: '11th', 11: '12th', 12: '13th',
                     20: '21st', 21: '22nd', 22: '23rd', 31: '32nd', 100: '101st', 102: '103rd',
                     110: '111th', 111: '112th', 112: '113th', 120: '121st', 211: '212th', 1000: '1001st'}


def test_builder_natural_order():
    """按样品名自然排序，返回样品号：数字按数值，忽略大小写、全半角和扩展名，同键保持原顺序；可只排一部分。"""
    for names, expected in NATURAL_ORDER_CASES:
        order = GroupBuilder(named_samples(names)).natural_order()
        assert [names[sample] for sample in order] == expected, names

    builder = GroupBuilder(named_samples(['b10', 'b2', 'b1', 'b3']))
    assert builder.natural_order([0, 3, 1]) == [1, 3, 0]            # 只排给定的样品
    with pytest.raises(PlotlibValueError) as caught:
        builder.natural_order([0, 9])                                # 数据集里没有的样品号
    assert (caught.value.key, caught.value.values) == ('group.samples_unknown', {'samples': [9]})


def test_builder_split():
    """两种切分都按给定顺序切，组名用英文序数，线型可选；产出的配置 Group 直接能收。参数不对时报错。"""
    dataset = named_samples([f'S{i}' for i in range(10)])
    builder = GroupBuilder(dataset)
    order = [9, 8, 7, 6, 5, 4, 3, 2, 1, 0]          # 故意倒序：成员按给定顺序排，不按样品号
    cases = [
        ({'groups': 3}, [[9, 8, 7, 6], [5, 4, 3], [2, 1, 0]]),     # 均分，余数从前往后补：4 / 3 / 3
        ({'size': 4}, [[9, 8, 7, 6], [5, 4, 3, 2], [1, 0]]),       # 每组 4 个，末组留余数：4 / 4 / 2
        ({'groups': 10}, [[sample] for sample in order]),
        ({'size': 10}, [order]),
    ]
    for how, parts in cases:
        config = builder.split(order, groups=how.get('groups'), size=how.get('size'))
        assert list(config) == FIRST_NAMES[:len(parts)], how
        assert [options['num'] for options in config.values()] == parts, how
        assert [options['linestyle'] for options in config.values()] == EXPECTED_LINESTYLES[:len(parts)], how
        group = Group(dataset, config)
        assert [group.sample_ids(name) for name in group.names] == parts, how

    assert builder.split(order, groups=2, linestyles=False) == {    # 不要线型：配置里只有成员
        '1st': {'num': [9, 8, 7, 6, 5]}, '2nd': {'num': [4, 3, 2, 1, 0]}}
    assert builder.split([], groups=3) == {}

    # 接着已有分组续编：第 k 组的组名和线型只由 k 决定，不看这次切出的第几组
    config = builder.split(order, size=4, start=3)
    assert list(config) == FIRST_NAMES[2:5]
    assert [options['num'] for options in config.values()] == [[9, 8, 7, 6], [5, 4, 3, 2], [1, 0]]
    assert [options['linestyle'] for options in config.values()] == EXPECTED_LINESTYLES[2:5]
    assert list(builder.split([0, 1], groups=2, start=11)) == ['11th', '12th']

    many = list(range(1001))
    names = list(GroupBuilder(named_samples([f'S{i}' for i in many])).split(many, size=1))
    assert {i: names[i] for i in EXPECTED_ORDINALS} == EXPECTED_ORDINALS

    # 样品为空时仍校验分组参数的类型与下界，布尔值不算整数。报错带参数名和收到的值。
    below, not_int, one_of = 'group.split_below_one', 'group.split_not_integer', 'group.split_groups_or_size'
    errors = [({'groups': 0}, PlotlibValueError, below, {'name': 'groups', 'value': 0}),
              ({'size': 0}, PlotlibValueError, below, {'name': 'size', 'value': 0}),
              ({'size': -1}, PlotlibValueError, below, {'name': 'size', 'value': -1}),
              ({}, PlotlibValueError, one_of, {}), ({'groups': 2, 'size': 2}, PlotlibValueError, one_of, {}),
              ({'groups': True}, PlotlibTypeError, not_int, {'name': 'groups', 'value': True}),
              ({'size': True}, PlotlibTypeError, not_int, {'name': 'size', 'value': True}),
              ({'groups': 2.5}, PlotlibTypeError, not_int, {'name': 'groups', 'value': 2.5}),
              ({'size': 1.5}, PlotlibTypeError, not_int, {'name': 'size', 'value': 1.5})]
    later = [   # 样品非空时才查的：组数超过样品数、数据集里没有的样品号、重复的样品号；start 的类型与下界
        (dict(samples=order, groups=11), PlotlibValueError, 'group.split_too_many_groups', {'count': 10, 'value': 11}),
        (dict(samples=[0, 99], groups=1), PlotlibValueError, 'group.samples_unknown', {'samples': [99]}),
        (dict(samples=[0, 0], groups=1), PlotlibValueError, 'group.samples_repeated', {'samples': [0]}),
        (dict(samples=[0, 1.5], groups=1), PlotlibTypeError, 'group.samples_not_integer', {'samples': [1.5]}),
        *[(dict(samples=order, groups=2, start=start), error, key, {'name': 'start', 'value': start})
          for start, error, key in [(0, PlotlibValueError, below), (-1, PlotlibValueError, below),
                                    (True, PlotlibTypeError, not_int), (1.5, PlotlibTypeError, not_int)]],
    ]
    for samples in (order, []):
        later.extend((dict(samples=samples, **how), *expected) for how, *expected in errors)
    for kwargs, error, key, values in later:
        with pytest.raises(error) as caught:
            builder.split(**kwargs)
        assert (type(caught.value), caught.value.key, caught.value.values) == (error, key, values), kwargs


def test_builder_next_start():
    """续编的起点：只认库生成的序数词组名，接在最大的后面（有空缺也不回填）；一个都没有时从 1 开始。"""
    cases = [
        ([], 1),
        (['对照组', 'Ref'], 1),
        (['1st'], 2),
        (['1st', '3rd'], 4),                                     # 有空缺：接在最大的后面
        (['2nd', '01st', '1th', '5 th', '11st', 'abc'], 3),     # 不是标准写法的不算（11 应写 11th）
        (['111th', '2nd'], 112),
    ]
    for names, expected in cases:
        assert GroupBuilder.next_start(names) == expected, names


def test_builder_code():
    """脚本用的代码文本和重排工具的写法一模一样，执行后得到同一份配置。"""
    builder = GroupBuilder(named_samples([f'S{i}' for i in range(8)]))
    config = {'1st': {'num': [7, 2], 'linestyle': 'solid'}, '2nd': {'num': [5], 'linestyle': 'dash'}}
    assert builder.to_code(config) == (
        "groups = {\n"
        "    '1st': {'num': [7, 2], 'linestyle': 'solid'},\n"
        "    '2nd': {'num': [5], 'linestyle': 'dash'}\n"
        "}")
    for config in [builder.split(list(range(8)), size=1), builder.split(list(range(8)), groups=2, linestyles=False), {}]:
        namespace = {}
        exec(builder.to_code(config), namespace)
        assert namespace['groups'] == config
