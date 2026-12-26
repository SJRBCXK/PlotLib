"""分层公式的取值与跨成员运算：每个样品、每组、全部三层。

公式的语法检查和编译在 `plotlib.formula`，这里只管数值。编译出的计算函数从环境里按名字取值，
`LayerScope` 就是某一层某一个单位（一个样品、一个组或全部）的环境，按下面的规则取值：

- 引用本层的变量，得到这个单位自己的值；
- 引用下层的变量，得到各成员的值（`Members`），由汇总函数收成一个；
- 引用上层的变量，得到这个单位所属的那一个。

式子中间也可以换到另一层去算（`LayerData.each`），还可以按成员次序取第几个、前一个和累加（`LayerData.ordered`）。

整列数值用 `Curve` 表示，带着自己的 X。几条曲线放在一起算时核对 X 是否一致，只用数时不核对。
"""
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, Literal

import numpy as np

from .compute import _SAFE_SQUARE, SampleView, _sample_x
from .dataset import DataSet, _as_real
from .errors import PlotlibTypeError, PlotlibValueError
from .i18n import tr

type FormulaLayer = Literal['sample', 'group', 'all']

LAYERS: tuple[FormulaLayer, ...] = ('sample', 'group', 'all')      # 从细到粗
ALL = 'all'                                                        # 「全部」层唯一的单位
type _Unit = int | str                                             # 样品号、组名或 ALL


def finest(layers: Iterable[FormulaLayer]) -> FormulaLayer:
    """几层里最细的一层：结果按它组成，较粗的铺到每个成员。"""
    found = set(layers)
    return next(layer for layer in LAYERS if layer in found)


@dataclass(frozen=True, eq=False)
class Curve:
    """
    一列数值，连同它的 X 和来源。

    *x* 为 None 表示没有指定 X，*owner* 是 ``(层, 样品号或组名)``，*tolerance* 决定怎么核对 X，见 `same_x`。
    """

    values: np.ndarray
    x: np.ndarray | None
    owner: tuple[str, _Unit]
    tolerance: float | None = 0.0


class Members(dict[_Unit, Any]):
    """下一层各成员的值：``{样品号或组名: 一个数或 Curve}``，按成员顺序。"""


@dataclass(frozen=True)
class Path:
    """
    逐层取值的写法，如 ``s3.c1``、``g1.s0.p``、``g.avg``。

    *group* 是组序号，``'own'`` 是本组，None 是没写组；*sample* 在写了组时是组内第几个，没写组时是样品号；
    *name* 是通道号、``'y'`` 或变量名。
    """

    group: int | Literal['own'] | None
    sample: int | None
    name: int | str


# ══════════════════════════════════════════════
# 一、运算：核对 X，逐成员套用，跨成员汇总
# ══════════════════════════════════════════════
def _owner_text(curve: Curve) -> str:
    """报错里怎么称呼一条曲线。"""
    kind, unit = curve.owner
    return tr('formula.owner_group', group=unit) if kind == 'group' else tr('formula.owner_sample', sample=unit)


def common_curve(curves: Iterable[Curve]) -> Curve | None:
    """核对几条曲线能逐行放在一起算（都和第一条比，见 `same_x`），返回第一条；没有曲线时返回 None。"""
    first: Curve | None = None
    for curve in curves:
        if first is None:
            first = curve
        elif curve.owner == first.owner and curve.x is first.x:
            continue
        elif first.tolerance is None:                   # 不核对 X：只要每一行都有对应的行
            if len(first.values) != len(curve.values):
                raise _mismatch(first, curve)
        elif first.x is None or curve.x is None:
            raise PlotlibValueError('formula.x_needed', first=_owner_text(first), second=_owner_text(curve))
        elif curve.x is not first.x and not same_x(first.x, curve.x, first.tolerance):
            raise _mismatch(first, curve)
    return first


def same_x(first: np.ndarray, second: np.ndarray, tolerance: float | None) -> bool:
    """
    两列 X 能不能当成同一列，行数必须相同。

    *tolerance* 是每一行最多可以差多少（X 的单位），数值本身的舍入误差（4 倍机器精度）不算在内，所以 0 是只容许舍入误差；
    同是 NaN 算相同。None 是不看数值，只要行数相同。
    """
    return len(first) == len(second) and (tolerance is None or bool(_same_rows(first, second, tolerance).all()))


def x_difference(first: np.ndarray, second: np.ndarray) -> float | None:
    """两列 X 逐行最大差多少；行数不同，或有一行只有一边是有限值时没法比，返回 None。"""
    if len(first) != len(second):
        return None
    different = ~((first == second) | (np.isnan(first) & np.isnan(second)))
    with np.errstate(invalid='ignore', over='ignore'):
        largest = np.max(np.abs(first[different] - second[different]), initial=0.0)
    return float(largest) if np.isfinite(largest) else None


def _same_rows(first: np.ndarray, second: np.ndarray, tolerance: float) -> np.ndarray:
    """行数相同的两列 X 逐行比较，规则见 `same_x`。"""
    with np.errstate(invalid='ignore', over='ignore'):
        rounding = 4 * np.finfo(np.float64).eps * np.maximum(np.abs(first), np.abs(second))
        close = np.isfinite(rounding) & (np.abs(first - second) <= tolerance + rounding)
    return close | (first == second) | (np.isnan(first) & np.isnan(second))


def _mismatch(first: Curve, second: Curve) -> PlotlibValueError:
    """
    两条曲线对不上的报错，写明差在哪。

    行数不同时给各自的行数和 X 范围，行数相同时给第一处不同的行（从 1 数）、两个值和最大相差多少。
    """
    if len(first.values) != len(second.values):
        detail = tr('formula.x_rows_differ', first=_span_text(first), second=_span_text(second))
    else:
        assert first.x is not None and second.x is not None and first.tolerance is not None
        row = int(np.flatnonzero(~_same_rows(first.x, second.x, first.tolerance))[0])
        largest = x_difference(first.x, second.x)
        detail = tr('formula.x_row_differs', row=row + 1, first=first.x[row].item(), second=second.x[row].item(),
                    largest='nan' if largest is None else f'{largest:.3g}')
    return PlotlibValueError('formula.x_mismatch', first=_owner_text(first), second=_owner_text(second), detail=detail)


def _span_text(curve: Curve) -> str:
    """报错里一条曲线的行数和 X 范围；没有指定 X 或没有有限值时只写行数。"""
    finite = np.empty(0) if curve.x is None else curve.x[np.isfinite(curve.x)]
    if not finite.size:
        return tr('formula.x_count', owner=_owner_text(curve), rows=len(curve.values))
    return tr('formula.x_span', owner=_owner_text(curve), rows=len(curve.values),
              low=f'{finite.min():.6g}', high=f'{finite.max():.6g}')


def _single(value: Any) -> Any:
    """不带 X 的结果只能是一个数：有的整列函数把一个数当一行算，这里取回来。"""
    return value[0] if isinstance(value, np.ndarray) and value.shape == (1,) else value


def _apply_one(func: Callable[..., Any], args: Sequence[Any]) -> Any:
    """对一个单位套用函数，整列的结果沿用参数里曲线的 X。"""
    base = common_curve(arg for arg in args if isinstance(arg, Curve))
    result = func(*(arg.values if isinstance(arg, Curve) else arg for arg in args))
    if base is not None and np.ndim(result) == 1 and len(result) == len(base.values):
        return replace(base, values=result)
    return _single(result)


def apply(func: Callable[..., Any], *args: Any) -> Any:
    """套用函数：参数里有各成员的值时逐成员算；没有曲线也没有成员时原样调用。"""
    members = next((arg for arg in args if isinstance(arg, Members)), None)
    if members is not None:
        return Members({unit: _apply_one(func, [arg[unit] if isinstance(arg, Members) else arg for arg in args])
                        for unit in members})
    if any(isinstance(arg, Curve) for arg in args):
        return _apply_one(func, args)
    return func(*args)


def real_argument(values: Any, name: str, index: int = 1) -> np.ndarray:
    """公式函数 *name* 第 *index* 个参数的数值，要是实数；虚部全是 0 的复数换成实数。"""
    real = _as_real(values)
    if real is None:
        raise PlotlibTypeError('formula.argument_complex', name=name, index=index)
    return real


# 能跨成员汇总的函数 → 一次算完整张表（行 × 成员）的写法。只收和成员顺序无关的；
# first、last 沿一条曲线取值，对每个成员分别算
_ROW_REDUCTIONS: dict[str, Callable[..., np.ndarray]] = {
    'min': lambda table: np.min(table, axis=1),
    'max': lambda table: np.max(table, axis=1),
    'mean': lambda table: np.mean(table, axis=1),
    'median': lambda table: np.median(table, axis=1),
    'std': lambda table: np.std(table, axis=1, ddof=1),
    'var': lambda table: np.var(table, axis=1, ddof=1),
    'sem': lambda table: np.std(table, axis=1, ddof=1) / np.sqrt(table.shape[1]),
    'sum': lambda table: np.sum(table, axis=1),
    'prod': lambda table: np.prod(table, axis=1),
    'rms': lambda table: np.sqrt(np.mean(np.abs(table) ** 2, axis=1)),
    'ptp': lambda table: np.ptp(table, axis=1),
    'percentile': lambda table, q: np.percentile(real_argument(table, 'percentile'), q, axis=1),
    'count': lambda table: np.sum(table if table.dtype == bool else ~np.isnan(table), axis=1),
}
MEMBER_REDUCTIONS = frozenset(_ROW_REDUCTIONS)


def reduce_members(name: str, func: Callable[..., Any], *args: Any) -> Any:
    """
    汇总函数：第一个参数是各成员的值时，先把成员收成一个，曲线逐行汇总；否则照常沿行汇总。

    *func* 是公式里同名的函数，汇总一维数组、跳过 NaN。
    """
    values = args[0]
    if not isinstance(values, Members):
        return apply(func, *args)
    rest = [arg.values if isinstance(arg, Curve) else arg for arg in args[1:]]
    base = common_curve(value for value in values.values() if isinstance(value, Curve))
    if base is None:
        return func(np.array(list(values.values())), *rest)
    table = np.column_stack([value.values for value in values.values()])
    return replace(base, values=_reduce_rows(func, _ROW_REDUCTIONS[name], table, rest))


def _previous(values: list[Any]) -> list[Any]:
    """每个成员的前一个；第一个没有前一个，得 NaN，曲线保持自己的行数和 X。"""
    first = values[0]
    blank = np.full(len(first.values), np.nan) if isinstance(first, Curve) else np.float64(np.nan)
    return [replace(first, values=blank) if isinstance(first, Curve) else blank, *values[:-1]]


def _running_sum(values: list[Any]) -> list[Any]:
    """从第一个累加到自己，曲线逐行累加；跳过 NaN，自己是 NaN 的仍得 NaN。"""
    common_curve(value for value in values if isinstance(value, Curve))
    total, found = np.float64(0), []
    for value in values:
        own = np.asarray(value.values if isinstance(value, Curve) else value)
        total = total + np.where(np.isnan(own), 0, own)
        result = np.where(np.isnan(own), np.nan, total)
        found.append(replace(value, values=result) if isinstance(value, Curve) else result[()])
    return found


# 按成员次序计算的函数：一批成员的值（按次序）→ 同样多的结果
_ORDERED: dict[str, Callable[[list[Any]], list[Any]]] = {
    'position': lambda values: [np.float64(index) for index in range(len(values))],
    'previous': _previous,
    'running_sum': _running_sum,
}
ORDERED_FUNCTIONS = frozenset(_ORDERED)


def _reduce_rows(func: Callable[..., Any], fast: Callable[..., np.ndarray], table: np.ndarray,
                 rest: Sequence[Any]) -> np.ndarray:
    """逐行汇总：没有缺测、量级常规的行一次算完，其余的行逐行交给 *func*，跳过 NaN、防溢出的规则相同。"""
    if table.shape[0] == 0:
        return np.empty(0)
    first = np.asarray(func(table[0], *rest))           # 参数写错（如百分位数）在这里报
    largest = np.max(np.abs(table), axis=1)
    low, high = _SAFE_SQUARE
    regular = (largest == 0) | ((largest > low) & (largest < high))     # 有 NaN、无穷大的行比较结果是假
    result = np.empty(table.shape[0], dtype=np.promote_types(first.dtype, np.float64))
    if regular.any():
        result[regular] = fast(table[regular], *rest)
    for row in np.flatnonzero(~regular):
        result[row] = func(table[row], *rest)
    return result


# ══════════════════════════════════════════════
# 二、取值：样品、组、全部三层
# ══════════════════════════════════════════════
class LayerData:
    """
    一次分层计算的输入和已经算出的变量。

    Parameters
    ----------
    source : DataSet
        原数据集，X 从这里取。
    views : iterable of SampleView
        参与计算的样品，「全部」层引用样品的值时就是它们。
    groups : mapping of str to list of int
        ``{组名: 样品号}``，按方案顺序；没有用到分组时为空。
    x : int, 'index' or None
        X 通道号或行序号。
    tolerance : float or None
        怎么核对 X，见 `same_x`。
    """

    def __init__(self, source: DataSet, views: Iterable[SampleView], groups: Mapping[str, list[int]],
                 x: int | Literal['index'] | None, tolerance: float | None = 0.0):
        self.source = source
        self.views = {view.id: view for view in views}
        self.groups = groups
        self.group_names = tuple(groups)
        self.x = x
        self.tolerance = tolerance
        self.x_title = ''
        self.used: set[tuple[int, int]] = set()         # 真正用到的（样品, 通道），统计中间缺测用
        self._x_values: dict[int, np.ndarray] = {}
        self.begin(None)

    def begin(self, y: int | None) -> None:
        """开始新的一遍：清掉上一遍的变量，*y* 是这一遍套用的通道。"""
        self.y = y
        self.layers: dict[str, FormulaLayer] = {}
        self.values: dict[str, dict[_Unit, Any]] = {}
        self._each: dict[tuple[Callable, _Unit], Any] = {}                  # 式子中间换层算出的结果
        self._in_order: dict[tuple[str, int | str, _Unit | None], dict[_Unit, Any]] = {}

    def units(self, layer: FormulaLayer) -> tuple[_Unit, ...]:
        """一层里的各个单位：样品号、组名，或唯一的 ``'all'``。"""
        if layer == 'sample':
            return tuple(self.views)
        return self.group_names if layer == 'group' else (ALL,)

    def run(self, variable: str, layer: FormulaLayer, calc: Callable[[Any], Any]) -> None:
        """在一层里对每个单位算一行公式，记下结果。"""
        found = {unit: self._result(layer, unit, calc) for unit in self.units(layer)}
        self.layers[variable] = layer
        self.values[variable] = found

    def _result(self, layer: FormulaLayer, unit: _Unit, calc: Callable[[Any], Any]) -> Any:
        """一个单位算出的结果；一组算出的曲线归到这一组名下。"""
        value = _single(calc(LayerScope(self, layer, unit)))
        if layer == 'group' and isinstance(value, Curve) and value.x is not None:
            value = replace(value, owner=('group', unit))
        return value

    def each(self, inner: FormulaLayer, calc: Callable[[Any], Any], layer: FormulaLayer, unit: _Unit) -> Any:
        """
        在 *layer* 的 *unit* 里，把一段式子换到 *inner* 层去算：``per_sample``、``per_group``。

        *inner* 比 *layer* 细时得到各成员的结果，否则得到这个单位自己或所在组的那一个。同一个单位只算一次。
        """
        def result(member: _Unit) -> Any:
            if (calc, member) not in self._each:
                self._each[calc, member] = self._result(inner, member, calc)
            return self._each[calc, member]

        if inner == layer:
            return result(unit)
        if LAYERS.index(inner) > LAYERS.index(layer):
            return result(self.owner(unit))                 # type: ignore[arg-type]
        members = self.groups[unit] if layer == 'group' else self.units(inner)  # type: ignore[index]
        return Members({member: result(member) for member in members})

    def ordered(self, function: str, name: int | str, layer: FormulaLayer, unit: _Unit) -> Any:
        """
        在 *layer* 的 *unit* 里，按成员次序算 *name*：第几个、前一个、累加。

        次序总是在成员自己那一批里排，和写在哪一层无关：样品在本组里，没有分组时在全部样品里；组在全部组里。
        """
        own = self.layer_of(name)
        if own == 'sample' and layer == 'group':            # 样品可以同时在几个组里，这里按这一组排
            found = self._batch(function, name, unit)
            return Members({sample: found[sample] for sample in self.groups[unit]})             # type: ignore[index]

        def value(member: _Unit) -> Any:
            group = self.owner(member) if own == 'sample' and self.groups else None             # type: ignore[arg-type]
            return self._batch(function, name, group)[member]

        if own == layer:
            return value(unit)
        if own == 'group' and layer == 'sample':
            return value(self.owner(unit))                  # type: ignore[arg-type]
        return Members({member: value(member) for member in self.units(own)})

    def _batch(self, function: str, name: int | str, group: _Unit | None) -> dict[_Unit, Any]:
        """一批成员按次序算出的结果；*group* 为 None 时是这一层的全部单位。"""
        key = (function, name, group)
        if key not in self._in_order:
            own = self.layer_of(name)
            members = self.units(own) if group is None else self.groups[group]                  # type: ignore[index]
            values = [self.named(name, own, member) for member in members]
            self._in_order[key] = dict(zip(members, _ORDERED[function](values)))
        return self._in_order[key]

    def sample_x(self, sample: int) -> np.ndarray | None:
        """一个样品的 X；没有指定 X 时为 None。同一个样品总是同一个数组。"""
        if self.x is None:
            return None
        if sample not in self._x_values:
            self._x_values[sample], self.x_title = _sample_x(self.source, self.views[sample], self.x)
        return self._x_values[sample]

    def sample_curve(self, values: np.ndarray, sample: int) -> Curve:
        """一个样品的一列数值，带上它的 X。"""
        return Curve(values, self.sample_x(sample), ('sample', sample), self.tolerance)

    def layer_of(self, name: int | str) -> FormulaLayer:
        """名字属于哪一层：通道和 ``y`` 属于每个样品。"""
        return 'sample' if isinstance(name, int) or name == 'y' else self.layers[name]

    def of_sample(self, name: int | str, sample: int) -> Any:
        """一个样品的通道、``y`` 或样品层的变量。"""
        channel = self.y if name == 'y' else name
        if isinstance(channel, str):
            return self.values[channel][sample]
        assert channel is not None                      # 用了 y 就一定给了通道，run_formula 已核对
        values = self.views[sample][channel]
        self.used.add((sample, channel))
        return self.sample_curve(values, sample)

    def owner(self, sample: int) -> str:
        """样品所在的组；不在任何组或同时在几个组里时报错。"""
        owners = [name for name, members in self.groups.items() if sample in members]
        if len(owners) != 1:
            if owners:
                raise PlotlibValueError('formula.sample_in_groups', sample=sample, groups=owners)
            raise PlotlibValueError('formula.sample_ungrouped', sample=sample)
        return owners[0]

    def named(self, name: int | str, layer: FormulaLayer, unit: _Unit) -> Any:
        """在 *layer* 的 *unit* 里直接写一个名字得到的值。"""
        own = self.layer_of(name)
        if own == layer:
            return self.of_sample(name, unit) if own == 'sample' else self.values[name][unit]  # type: ignore[index, arg-type]
        if own == 'all':
            return self.values[name][ALL]               # type: ignore[index]
        if own == 'group':
            if layer == 'all':
                return Members(self.values[name])       # type: ignore[index]
            return self.values[name][self.owner(unit)]  # type: ignore[index, arg-type]
        samples = self.groups[unit] if layer == 'group' else self.views         # type: ignore[index]
        return Members({sample: self.of_sample(name, sample) for sample in samples})

    def at(self, path: Path, layer: FormulaLayer, unit: _Unit) -> Any:
        """逐层写法得到的值。组序号、组内序号和样品号已经核对过都存在。"""
        if path.group is None:
            assert path.sample is not None
            return self.of_sample(path.name, path.sample)
        if path.group == 'own':
            group = unit if layer == 'group' else self.owner(unit)              # type: ignore[arg-type]
        else:
            group = self.group_names[path.group]
        members = self.groups[group]                    # type: ignore[index]
        if path.sample is not None:
            return self.of_sample(path.name, members[path.sample])
        if self.layer_of(path.name) == 'group':
            return self.values[path.name][group]        # type: ignore[index]
        return Members({sample: self.of_sample(path.name, sample) for sample in members})


class LayerScope(Mapping[Any, Any]):
    """一层里一个单位的求值环境：按通道号、``'y'``、变量名或 `Path` 取值。"""

    def __init__(self, data: LayerData, layer: FormulaLayer, unit: _Unit):
        self._data = data
        self._layer: FormulaLayer = layer
        self._unit = unit

    def __getitem__(self, key: int | str | Path) -> Any:
        """按名字或逐层写法取值。"""
        if isinstance(key, Path):
            return self._data.at(key, self._layer, self._unit)
        return self._data.named(key, self._layer, self._unit)

    def each(self, inner: FormulaLayer, calc: Callable[[Any], Any]) -> Any:
        """把一段式子换到 *inner* 层去算，见 `LayerData.each`。"""
        return self._data.each(inner, calc, self._layer, self._unit)

    def ordered(self, function: str, name: int | str) -> Any:
        """按成员次序算一个通道或变量，见 `LayerData.ordered`。"""
        return self._data.ordered(function, name, self._layer, self._unit)

    def __iter__(self):
        """已经算出的变量名。"""
        return iter(self._data.values)

    def __len__(self) -> int:
        """已经算出的变量个数。"""
        return len(self._data.values)
