"""几个样品放在一起算的成套方法：样品间、组内、组间共用同一套。

先给每个样品取值（整条曲线，或最大值、平均值这样的一个数），再把一批成员放在一起算。这一批可以是所选的样品
（*among*）、各组的成员（*within*，每组算一次）或各组的结果（*between*，一组当一个成员）。

方法不另写算法，只按参数写出分层公式（`combine_formula`），再由 `~plotlib.run_formula` 计算（`combine`），
所以看到的公式就是实际算的。加方法在文件末尾登记一行。
"""
import inspect
import math
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Literal

import numpy as np

from .compute import _checked_selection
from .dataset import DataSet, _is_index
from .errors import PlotlibTypeError, PlotlibValueError
from .formula import FormulaError, _checked_each, _checked_x, run_formula
from .formula_layers import FormulaLayer, finest
from .group import Group
from .operators.core import _checked_span
from .selection import Selection

type CombineValue = Literal['curve', 'max', 'min', 'mean', 'x_at_max', 'x_at_min']
type CombineStep = tuple[str, Mapping[str, Any]]            # (方法名, 参数)
type _Kept = Literal['value', 'within']                     # 可以一起输出的中间结果

COMBINE_VALUES: tuple[CombineValue, ...] = ('curve', 'max', 'min', 'mean', 'x_at_max', 'x_at_min')
_VALUES_AT_X = ('x_at_max', 'x_at_min')                      # 取的是 X 上的位置，要用到 X
_STATS = ('mean', 'median', 'std', 'sem', 'min', 'max', 'sum', 'ptp')
_COMPARISONS = {                                            # 比较方式 → (表达式, 标题)，a 是比较对象，b 是参考对象
    'diff': ('{a} - {b}', 'diff({title})'),
    'ratio': ('{a} / {b}', 'ratio({title})'),
    'change': ('({a} - {b}) / {b} * 100', 'change({title}) (%)'),
}


@dataclass(frozen=True)
class CombineParameter:
    """
    成套方法的一个参数，界面按类型生成控件。

    Attributes
    ----------
    name : str
        参数名。
    type : {'choice', 'choices', 'member'}
        ``'choice'`` 是 *choices* 里的一个，``'choices'`` 是其中一个或几个，``'member'`` 是一个成员：
        样品间写样品号，组内写组内第几个，组间写第几组，后两种从 0 数。
    choices : tuple of str
        可选的值，按显示顺序；``'member'`` 的为空。
    """

    name: str
    type: Literal['choice', 'choices', 'member']
    choices: tuple[str, ...] = ()


@dataclass(frozen=True)
class CombineMethod:
    """
    一种成套方法，由 `combine_methods` 列出。

    Attributes
    ----------
    name : str
        方法名。
    parameters : tuple of CombineParameter
        全部参数，都要给。
    per_member : bool
        结果是每个成员一个（如都与参考比、与前一个比），还是这一批合成一个。
    """

    name: str
    parameters: tuple[CombineParameter, ...]
    per_member: bool


@dataclass(frozen=True)
class CombineFormula:
    """
    成套方法写出的分层公式，由 `combine_formula` 生成。

    Attributes
    ----------
    rows : tuple of (str, str, str)
        ``(变量, 表达式, 层)``，可以直接交给 `~plotlib.run_formula`，也可以改过再算。公式里的 ``y`` 是所选通道。
    outputs : tuple of str
        输出的变量。
    titles : tuple of str
        各输出的标题模板，``{y}`` 是通道标题，``{x}`` 是 X 的标题。
    layer : {'sample', 'group', 'all'}
        结果是哪一层：每个样品追加几列、每组一个样品，还是全部一个样品。
    """

    rows: tuple[tuple[str, str, FormulaLayer], ...]
    outputs: tuple[str, ...]
    titles: tuple[str, ...]
    layer: FormulaLayer


@dataclass(frozen=True)
class _Batch:
    """一批成员在公式里怎么写。"""

    own: str                                # 一个成员自己的值；在 layer 层里就是全部成员
    title: str
    layer: FormulaLayer                     # 合成一个时的层
    member_layer: FormulaLayer              # 每个成员一个时的层
    at: Callable[[int], str]                # 指定的一个成员


@dataclass(frozen=True)
class _Column:
    """方法写出的一行公式，*key* 是它在这一步里的名字，如统计名 ``'mean'``。"""

    key: str
    variable: str
    expression: str
    layer: FormulaLayer
    title: str


_METHODS: dict[str, tuple[CombineMethod, Callable[..., list[tuple[str, str, str]]]]] = {}


def combine_methods() -> Mapping[str, CombineMethod]:
    """
    列出成套方法。

    Returns
    -------
    mapping of str to CombineMethod
        ``{方法名: 参数说明}``，按显示顺序，只读：

        - ``'summary'``：把这一批汇总成一个，*stats* 是一个或几个统计量；
        - ``'pair'``：两个相比，*compare* 是比较对象，*reference* 是参考对象，*how* 是比较方式；
        - ``'reference'``：每个成员都与 *reference* 比，参考自己也在结果里；
        - ``'previous'``：每个成员都与前一个比，按所选样品或分组方案的次序；首个成员的结果为 NaN。组内比较从每组首个成员重新开始，不跨组取值。

        比较方式有 ``'diff'`` （差）、``'ratio'`` （比值）和 ``'change'``
        （变化率，``(比较对象 - 参考对象) / 参考对象 * 100``，单位是 %）。

    Examples
    --------
    >>> from plotlib import combine_methods
    >>> [(method.name, method.per_member) for method in combine_methods().values()]
    [('summary', False), ('pair', False), ('reference', True), ('previous', True)]
    >>> [parameter.name for parameter in combine_methods()['pair'].parameters]
    ['compare', 'reference', 'how']
    """
    return MappingProxyType({name: method for name, (method, _) in _METHODS.items()})


def combine_formula(value: CombineValue = 'curve', *, x: int | Literal['index'] | None = None,
                    among: CombineStep | None = None, within: CombineStep | None = None,
                    between: CombineStep | None = None, feed: str | None = None,
                    keep: _Kept | Iterable[_Kept] = (),
                    y_range: tuple[float | None, float | None] | None = None) -> CombineFormula:
    """
    按成套方法的参数写出分层公式，不计算。

    Parameters
    ----------
    value : {'curve', 'max', 'min', 'mean', 'x_at_max', 'x_at_min'}, default: 'curve'
        每个样品取什么：整条曲线、最大值、最小值、平均值，或最大值、最小值所在行的 X。
    x : int or 'index', optional
        X 的通道号或行序号。取整条曲线、最大最小值的 X 时必须给。
    among : tuple of (str, mapping), optional
        样品间的方法和参数，见 `combine_methods`，如 ``('reference', {'reference': 3, 'how': 'diff'})``。
        成员写样品号。不能和 *within*、*between* 一起用。
    within : tuple of (str, mapping), optional
        组内的方法和参数，每组算一次。成员写组内第几个，从 0 数。
    between : tuple of (str, mapping), optional
        组间的方法和参数，用 *within* 的结果，一组当一个成员，不按样品数加权。成员写第几组，从 0 数。
        *within* 的结果要是每组一个。
    feed : str, optional
        *within* 有几个统计量时，用哪一个接着算 *between*。
    keep : {'value', 'within'} or iterable of them, optional
        除最后一步外还要输出的中间结果：每个样品取的数、组内的结果。
    y_range : tuple of (float or None), optional
        只用 ``(下限, 上限)`` 里的值，两端都包含，一端为 None 时该侧不限。范围外的值换成 NaN，行和 X 不动，
        所以断成几段时各样品仍能逐行对齐，汇总时跳过。写成公式的第一行 ``part``。

    Returns
    -------
    CombineFormula
        公式的各行、输出、标题模板和结果的层。

    Raises
    ------
    ValueError
        方法、取值、参数的值或中间结果不认识；*among*、*within* 没有给或同时给；缺 *x*；两个相比选了同一个；
        组内结果是每个样品一个却要接着算组间；有几个统计量却没说用哪个；*y_range* 的下限大于上限或有 NaN。
    TypeError
        步骤不是 ``(方法名, 参数)``；缺参数或多给了参数；成员不是非负整数；*y_range* 不是两个数（或 None）。

    Examples
    --------
    各样品取最大值，组内第 1 个减第 0 个，再取各组里最大和最小的：

    >>> from plotlib import combine_formula
    >>> steps = combine_formula('max', within=('pair', {'compare': 1, 'reference': 0, 'how': 'diff'}),
    ...                         between=('summary', {'stats': ['max', 'min']}))
    >>> for row in steps.rows:
    ...     print(*row, sep=' | ')
    value | max(y) | sample
    within_diff | g.s1.value - g.s0.value | group
    between_max | max(within_diff) | all
    between_min | min(within_diff) | all
    >>> steps.outputs, steps.layer
    (('between_max', 'between_min'), 'all')
    """
    if value not in COMBINE_VALUES:
        raise PlotlibValueError('combine.value_unknown', value=value, choices=', '.join(COMBINE_VALUES))
    x = _checked_x(x)
    if value in ('curve', *_VALUES_AT_X) and x is None:
        raise PlotlibValueError('combine.x_needed', value=value)
    if among is not None and (within is not None or between is not None):
        raise PlotlibValueError('combine.steps_conflict')
    if among is None and within is None:
        raise PlotlibValueError('combine.steps_missing')

    rows, tail, title = [], 'y', '{y}'
    part = _part(y_range)
    if part:
        tail, title = 'part', part[0].title
    if value != 'curve':
        x_text = 'index(y)' if x == 'index' else f'c{x}'
        expression = f'{value}({tail}, {x_text})' if value in _VALUES_AT_X else f'{value}({tail})'
        title = f'{{x}} at {value[5:]}({title})' if value in _VALUES_AT_X else f'{value}({title})'
        rows.append(_Column('value', 'value', expression, 'sample', title))
        tail = 'value'
    stages: dict[str, list[_Column]] = {'value': list(rows)}
    if among is not None:
        stages['among'] = _stage('among', among, _Batch(tail, title, 'all', 'sample', lambda i: f's{i}.{tail}'))
    if within is not None:
        stages['within'] = _stage('within', within, _Batch(tail, title, 'group', 'sample', lambda i: f'g.s{i}.{tail}'))
    if between is not None:
        source = _fed(within, stages['within'], feed)
        stages['between'] = _stage('between', between, _Batch(source.variable, source.title, 'all', 'group',
                                                              lambda i: f'g{i}.{source.variable}'))
    elif feed is not None:
        raise PlotlibValueError('combine.feed_unused')

    *earlier, last = stages
    kept = [keep] if isinstance(keep, str) else list(keep)
    available = [name for name in earlier if stages[name]]
    if unknown := [name for name in kept if name not in available]:
        raise PlotlibValueError('combine.keep_unknown', unknown=unknown, available=available)
    outputs = [column for name in stages if name in kept or name == last for column in stages[name]]
    return CombineFormula(tuple((column.variable, column.expression, column.layer)
                                for columns in (part, *stages.values()) for column in columns),
                          tuple(column.variable for column in outputs), tuple(column.title for column in outputs),
                          finest(column.layer for column in outputs))


def combine(sel: Selection | DataSet, each: int | np.integer | Iterable[int | np.integer],
            value: CombineValue = 'curve', *, x: int | Literal['index'] | None = None,
            among: CombineStep | None = None, within: CombineStep | None = None, between: CombineStep | None = None,
            groups: Group | None = None, feed: str | None = None,
            keep: _Kept | Iterable[_Kept] = (), y_range: tuple[float | None, float | None] | None = None,
            x_tolerance: float | None = 0.0, all_name: str = 'all') -> DataSet:
    """
    用成套方法把几个样品放在一起算，组成新的数据集；原数据集不变。

    等于用 `combine_formula` 写出公式，再对 *each* 里的每个通道交给 `~plotlib.run_formula`。

    Parameters
    ----------
    sel : Selection or DataSet
        选区；直接给数据集等于选全部列。样品间用选区里的全部样品，组内、组间只用分组方案里的样品，
        没编组的不参与。
    each : int or iterable of int
        参与计算的通道号，逐个算；不能包含 *x*。
    value, x, among, within, between, feed, keep, y_range
        见 `combine_formula`。
    groups : Group, optional
        分组方案，组内、组间计算必须给，样品间不能给。
    x_tolerance : float or None, default: 0.0
        几条曲线放在一起算时 X 允许的误差，None 是不核对 X，见 `~plotlib.run_formula`。
    all_name : str, default: 'all'
        结果是全部一个样品时的名字。

    Returns
    -------
    DataSet
        结果的层见 `CombineFormula.layer`，结构见 `~plotlib.run_formula`。各列标题说明怎么算的，
        如 ``max(diff(max(V)))``。

    Raises
    ------
    ValueError, TypeError, KeyError
        同 `combine_formula` 和 `~plotlib.run_formula`；*each* 包含 *x*；*groups* 该给没给或不该给却给了。

    Warns
    -----
    PlotlibWarning
        用到的通道中间有缺测时发一条，同 `~plotlib.run_formula`。

    Examples
    --------
    >>> import numpy as np
    >>> from plotlib import DataSet, Group, combine
    >>> data = DataSet()
    >>> for sample, top in enumerate((2., 5., 3., 10.)):
    ...     column = np.array([[0., 0.], [1., top], [2., 0.]])
    ...     data = data.expandata(DataSet().form_array(column, [f'S{sample}'] * 2, ['t (s)', 'V'], sample, 2))
    >>> groups = Group(data, {'A': {'num': [0, 1]}, 'B': {'num': [2, 3]}})
    >>> pair = ('pair', {'compare': 1, 'reference': 0, 'how': 'diff'})
    >>> output = combine(data, 1, 'max', within=pair, between=('summary', {'stats': ['max', 'min']}), groups=groups)
    >>> output.units, output.data.tolist()
    (['max(diff(max(V)))', 'min(diff(max(V)))'], [[7.0, 3.0]])
    >>> minus = combine(data, 1, x=0, among=('reference', {'reference': 0, 'how': 'diff'}))
    >>> minus.units[2], minus.data[1].tolist()
    ('diff(V)', [1.0, 2.0, 0.0, 1.0, 5.0, 3.0, 1.0, 3.0, 1.0, 1.0, 10.0, 8.0])
    """
    formula = combine_formula(value, x=x, among=among, within=within, between=between, feed=feed, keep=keep,
                              y_range=y_range)
    channels = [channel for channel in _checked_each(each, True) if channel is not None]
    if x in channels:
        raise PlotlibValueError('combine.x_in_channels', channel=x)
    sel = _checked_selection(sel)
    source = sel.dataset
    if among is None:
        if groups is None or not groups.names:
            raise PlotlibValueError('formula.groups_missing')
        grouped = {sample for name in groups.names for sample in groups.sample_ids(name)}
        columns = tuple(column for column in sel.columns if source.sample_idx[column] in grouped)
        sel = Selection(source, columns) if columns else sel        # 一个都不在选区时，由公式报缺哪些样品
    if x is not None and not isinstance(x, str):                    # X 不用另外选：没选时补进选区
        samples = dict.fromkeys(source.sample_idx[column] for column in sel.columns)
        found = [source.column_positions[(sample, x)] for sample in samples if (sample, x) in source.column_positions]
        sel = Selection(source, sel.columns + tuple(column for column in found if column not in sel.columns))
    titles = {channel: source.units[position] for (_, channel), position in source.column_positions.items()}
    x_title = 'index' if x is None or isinstance(x, str) else titles.get(int(x), '')
    units = [_filled(template, x_title, titles.get(channel, '')) for channel in channels for template in formula.titles]
    try:
        return run_formula(sel, formula.rows, outputs=formula.outputs, each=channels, units=units, groups=groups, x=x,
                           x_tolerance=x_tolerance, all_name=all_name)
    except FormulaError as error:
        error.row = None                                            # 公式不是用户写的，报错不提第几行
        raise


def _filled(template: str, x: str, y: str) -> str:
    """标题模板代入通道标题。一次换完：标题里可以有数学式，如 ``$t_{x}$``，换进来的不再被替换。"""
    return re.sub(r'\{[xy]\}', lambda found: x if found.group() == '{x}' else y, template)


def _part(y_range: tuple[float | None, float | None] | None) -> list[_Column]:
    """限定 Y 范围的一行公式：范围外的值换成 NaN；两端都不限时没有这一行。"""
    low, high = (None if math.isinf(end) else end for end in _checked_span(y_range))
    if low is None and high is None:
        return []
    if low is None or high is None:
        sign, end = ('>=', low) if high is None else ('<=', high)
        condition, title = f'y {sign} {_number(end)}', f'{{y}} {sign} {_number(end)}'
    else:
        condition, title = f'{_number(low)} <= y <= {_number(high)}', f'{{y}} in [{_number(low)}, {_number(high)}]'
    return [_Column('part', 'part', f'where({condition}, y, nan)', 'sample', title)]


def _number(value: float | None) -> str:
    """公式和标题里的数：整数不带小数点，其余照能原样读回的写法。"""
    assert value is not None
    return str(int(value)) if value.is_integer() and abs(value) < 1e15 else repr(value)


def _stage(prefix: str, step: object, batch: _Batch) -> list[_Column]:
    """核对一步的方法和参数，写出这一步的各行。"""
    if not (isinstance(step, (tuple, list)) and len(step) == 2 and isinstance(step[1], Mapping)):
        raise PlotlibTypeError('combine.step_type', value=step)
    name, given = step
    if not isinstance(name, str) or name not in _METHODS:
        raise PlotlibValueError('combine.method_unknown', value=name, choices=', '.join(_METHODS))
    method, build = _METHODS[name]
    accepted = [parameter.name for parameter in method.parameters]
    if set(given) != set(accepted):
        raise PlotlibTypeError('combine.params', name=name, given=sorted(map(str, given)), accepted=accepted)
    params = {parameter.name: _checked_parameter(parameter, given[parameter.name]) for parameter in method.parameters}
    layer = batch.member_layer if method.per_member else batch.layer
    return [_Column(key, f'{prefix}_{key}', expression, layer, title) for key, expression, title in build(batch, **params)]


def _checked_parameter(parameter: CombineParameter, value: Any) -> Any:
    """按类型核对一个参数：成员是非负整数，选项在可选的值里，多选整理成元组。"""
    if parameter.type == 'member':
        if not _is_index(value) or value < 0:
            raise PlotlibTypeError('combine.member', name=parameter.name, value=value)
        return int(value)
    if parameter.type == 'choice':
        chosen = (value,)
    else:
        chosen = (value,) if isinstance(value, str) else tuple(value) if isinstance(value, Iterable) else ()
    if not chosen or len(set(chosen)) != len(chosen) or any(item not in parameter.choices for item in chosen):
        raise PlotlibValueError('combine.choice', name=parameter.name, value=value, choices=', '.join(parameter.choices))
    return value if parameter.type == 'choice' else chosen


def _fed(within: CombineStep | None, columns: list[_Column], feed: str | None) -> _Column:
    """组间计算用组内的哪一列。"""
    assert within is not None
    if _METHODS[within[0]][0].per_member:
        raise PlotlibValueError('combine.between_per_member', name=within[0])
    keys = [column.key for column in columns]
    if feed is None and len(columns) == 1:
        return columns[0]
    if feed not in keys:
        raise PlotlibValueError('combine.feed', value=feed, choices=', '.join(keys))
    return columns[keys.index(feed)]


# ══════════════════════════════════════════════
# 登记方法：每个函数返回这一步的各列 (名字, 表达式, 标题)
# ══════════════════════════════════════════════
def _register(name: str, build: Callable[..., list[tuple[str, str, str]]], *parameters: CombineParameter,
              per_member: bool = False) -> None:
    """登记一种方法；参数说明要和函数的参数一一对应。"""
    accepted = list(inspect.signature(build).parameters)[1:]
    assert accepted == [parameter.name for parameter in parameters], (name, accepted)
    _METHODS[name] = (CombineMethod(name, parameters, per_member), build)


def _summary(batch: _Batch, stats: tuple[str, ...]) -> list[tuple[str, str, str]]:
    """每个统计量一列。"""
    return [(stat, f'{stat}({batch.own})', f'{stat}({batch.title})') for stat in stats]


def _compared(batch: _Batch, own: str, reference: int, how: str) -> list[tuple[str, str, str]]:
    """一个值和参考成员比。"""
    expression, title = _COMPARISONS[how]
    return [(how, expression.format(a=own, b=batch.at(reference)), title.replace('{title}', batch.title))]


def _pair(batch: _Batch, compare: int, reference: int, how: str) -> list[tuple[str, str, str]]:
    """指定的两个成员相比。"""
    if compare == reference:
        raise PlotlibValueError('combine.same_member', member=compare)
    return _compared(batch, batch.at(compare), reference, how)


def _reference(batch: _Batch, reference: int, how: str) -> list[tuple[str, str, str]]:
    """每个成员都和参考比。"""
    return _compared(batch, batch.own, reference, how)


def _previous(batch: _Batch, how: str) -> list[tuple[str, str, str]]:
    """每个成员都和前一个比。"""
    expression, title = _COMPARISONS[how]
    return [(how, expression.format(a=batch.own, b=f'previous({batch.own})'), title.replace('{title}', batch.title))]


_HOW = CombineParameter('how', 'choice', tuple(_COMPARISONS))
_register('summary', _summary, CombineParameter('stats', 'choices', _STATS))
_register('pair', _pair, CombineParameter('compare', 'member'), CombineParameter('reference', 'member'), _HOW)
_register('reference', _reference, CombineParameter('reference', 'member'), _HOW, per_member=True)
_register('previous', _previous, _HOW, per_member=True)
