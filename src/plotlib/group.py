"""管理命名的样品分组，用于绘图、逐组计算和汇总。

分组与原数据集绑定。成员的书写顺序用于绘图与回调取数，样品号按数据集当前内容校验。
"""
import copy
import re
import unicodedata
from collections.abc import Callable, Iterable, Sequence
from collections import Counter
from typing import overload



import numpy as np
from .dataset import DataSet, _is_index
from .processor import DataProcessLayer, Reduction, check_reduction, reduce_values
from .style import check_color, check_hatch, check_linestyle, check_marker


# 除单个整数外，num 支持以下序列类型。
_NUM_CONTAINERS = (list, tuple, range, np.ndarray)

# 校验跨后端通用的样式字段。其他选项作为自定义元数据保留。
_STYLE_CHECKS = {'linestyle': check_linestyle, 'marker': check_marker, 'color': check_color, 'hatch': check_hatch}

# 自动线型的前四个序号对应标准名称，后续由 _linestyle 生成自定义虚线。
_BASIC_LINESTYLES = ('solid', 'dash', 'dashdot', 'dot')

# 自然排序时略过的样品名扩展名（只略过末尾一层，不区分大小写）
_NAME_EXTENSIONS = ('.csv', '.txt', '.dat', '.xls', '.xlsx')

# 全角的拉丁字母、数字和句点换成半角后再比较；其他全角字符（如中文标点）保持原样
_HALFWIDTH = {code: code - 0xFEE0 for code in [0xFF0E, *range(0xFF10, 0xFF1A), *range(0xFF21, 0xFF3B), *range(0xFF41, 0xFF5B)]}

# 数字段：一串数字，可带若干「.数字」；只有一个点时是小数，多个点时逐段比较（如版本号 1.2.10）
_NUMBER = re.compile(r'[0-9]+(?:\.[0-9]+)*')


def _ordinal(n: int) -> str:
    """
    英文序数词，任意正整数都适用：看个位，1 → st、2 → nd、3 → rd，其余 → th；
    只有末两位是 11、12、13 时例外，一律 th。如 1st、12th、21st、32nd、103rd、111th、1001st。
    """
    suffix = 'th' if n % 100 in (11, 12, 13) else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')
    return f'{n}{suffix}'


def _linestyle(index: int):
    """第 *index* 组（从 0 起）的线型：前 4 组是标准词，之后是循环变化的自定义虚线 (实线段, 空白段)。"""
    if index < len(_BASIC_LINESTYLES):
        return _BASIC_LINESTYLES[index]
    step = index - len(_BASIC_LINESTYLES)
    return (3 + step % 3 * 2, 5 + step % 4 * 2)


def _natural_key(name: str) -> tuple:
    """
    样品名的自然排序键：数字段按数值比较，文字段忽略大小写比较，同一位置上数字段排在文字段前。

    比较前先整理名字：去掉首尾空白、连续空白当一个空格，全角拉丁字母、数字和句点换成半角，
    文字统一成 Unicode NFC，末尾的 ``.csv`` 等扩展名略过一层。
    文字和数字交界处的空格不参与比较（``Mg 1`` 和 ``Mg1`` 相同），文字之间、数字之间的空格保留。
    """
    text = unicodedata.normalize('NFC', ' '.join(name.translate(_HALFWIDTH).split()))
    if text.lower().endswith(_NAME_EXTENSIONS):
        text = text[:text.rindex('.')]
    pieces: list[str | float | int] = []
    position = 0
    for match in _NUMBER.finditer(text):
        pieces.append(text[position:match.start()])
        digits = match.group()
        if digits.count('.') == 1:
            pieces.append(float(digits))
        else:       # 整数，或多个点：数字逐段比较，中间的点作为文字段
            for i, part in enumerate(digits.split('.')):
                if i:
                    pieces.append('.')
                pieces.append(int(part))
        position = match.end()
    pieces.append(text[position:])

    key = []
    for i, piece in enumerate(pieces):
        if not isinstance(piece, str):
            key.append((0, piece))
            continue
        if piece.strip():       # 去掉紧挨数字一侧的空格；纯空格（数字之间）原样保留
            if i > 0:
                piece = piece.lstrip()
            if i < len(pieces) - 1:
                piece = piece.rstrip()
        if piece:
            key.append((1, piece.casefold()))
    return tuple(key)


def _resolve_num(num) -> list[int]:
    """
    将 `_check_group` 校验后的 ``num`` 统一转换为 ``list[int]``。
    """
    if _is_index(num):
        return [int(num)]
    return [int(i) for i in num]


def _check_group(group_name, group_config, available: set[int]) -> list[int]:
    """
    校验一个分组的配置，返回整理成 ``list[int]`` 的 ``num``；不修改 *group_config*。

    校验配置结构、样品号和样式字段。*available* 为数据集中的有效样品号。
    整理好的 ``num`` 等全部分组都通过后，由 `Group` 一次写回（见 `Group._write_back`）。

    Raises
    ------
    TypeError
        配置不是字典；``num`` 的类型不对或含非整数；样式字段的类型不对。
    ValueError
        缺少 ``num``；``num`` 为空、有重复或有数据集里没有的样品号；样式字段的取值不对。
        信息里都带分组名。
    """
    if not isinstance(group_config, dict):
        raise TypeError(
            f"数据分组配置错误：'{group_name}' 的配置必须是字典，正确写法示例：{{'num': [...]}}"
        )

    if 'num' not in group_config:
        raise ValueError(f"数据分组配置错误：'{group_name}' 缺少 'num' 键。")

    raw = group_config['num']
    if not (_is_index(raw) or isinstance(raw, _NUM_CONTAINERS)):
        raise TypeError(
            f"数据分组配置错误：'{group_name}' 的 'num' 类型不支持：{type(raw).__name__}"
        )
    if not _is_index(raw):
        # 转换为 int 前校验元素类型，避免截断或隐式转换；bool 不算整数（True 会被当成样品 1）。
        bad = [i for i in raw if not _is_index(i)]
        if bad:
            raise TypeError(
                f"数据分组配置错误：'{group_name}' 的 'num' 含非整数元素：{bad[0]!r}"
            )

    num = _resolve_num(raw)
    if not num:
        raise ValueError(f"数据分组配置错误：'{group_name}' 的 'num' 为空。")

    duplicates = [item for item, count in Counter(num).items() if count > 1]
    if duplicates:
        raise ValueError(
            f"数据分组配置错误：'{group_name}' 的 'num' 含重复样品号：{duplicates[0]!r}"
        )

    if not set(num).issubset(available):
        missing = sorted(set(num) - available)
        raise ValueError(
            f"数据分组配置错误：'{group_name}' 的 'num' 包含不存在的样品号：{missing}，已有样品号：{sorted(available)}"
        )

    # 样式值由绘图后端转换，此处仅校验。
    for field, check in _STYLE_CHECKS.items():
        if field in group_config:
            try:
                check(group_config[field])
            except (TypeError, ValueError) as error:
                # 保留异常类型，并补充分组名和字段名。
                raise type(error)(f"数据分组配置错误：'{group_name}' 的 '{field}'：{error}") from error

    return num
    





class Group():
    """
    管理同一数据集中的命名样品分组。

    创建时校验所有分组。可通过 `names`、`sample_ids` 和 `options` 查询配置，
    通过 `add`、`set` 和 `delete` 更新分组。批量更新先完成校验，再应用变更。
    `apply` 对每个分组执行一次计算，生成一个结果样品；`reduce` 把每个分组汇总成一个值（如组内均值、标准误差）。

    Notes
    -----
    配置采用 ``{分组名: {'num': [样品号, ...], 其他字段...}}`` 的形式。

    - ``num`` 接受单个整数、列表、元组、``range`` 或 NumPy 数组。每组至少包含一个样品，
      且样品号必须存在于数据集中并且互不重复。样品号顺序决定 `apply` 的参数顺序。``True``、``False`` 不算样品号。
    - ``linestyle``、``marker``、``color`` 和 ``hatch`` （柱状图纹理）采用 `plotlib.style` 中定义的通用取值。
      ``hatch`` 是保留字段。请使用标准纹理名称，例如用 ``'slash'`` 表示斜线。后端专用符号（如 ``'///'``）会在校验时被拒绝。
    - 其余字段作为自定义选项保留，可通过 `options` 读取。

    `Group` 持有独立的外层字典，与传入的配置共享各分组的内层字典。
    创建（以及 `add`、`set`）全部检查通过后，原地将内层字典的 ``num`` 转为 ``list[int]``；任何一步失败，传入的配置原样不动。
    后续应通过 `set` 更新已有分组，以便校验配置。

    Examples
    --------
    >>> groups = Group(data, {
    ...     'Ref': {'num': [0, 1]},
    ...     'Doped': {'num': range(2, 5), 'linestyle': 'dash', 'color': 'red'},
    ... })
    >>> groups.names
    ['Ref', 'Doped']
    >>> groups.sample_ids('Doped')
    [2, 3, 4]
    >>> DataPlotter(data, groups=groups).plot(by='group', merge_groups=True)
    """

    def __init__(self, dataset: DataSet, group_config: dict):
        """
        创建分组，并校验全部分组的配置。

        Parameters
        ----------
        dataset : DataSet
            分组所属的数据集。样品号按它校验；绘图时必须用同一个数据集。
        group_config : dict
            ``{分组名: {'num': [...], ...}}``，写法见类说明。其中的 ``num`` 会被原地整理成 ``list[int]``。

        Raises
        ------
        TypeError, ValueError
            配置写法不对，信息里带分组名（详见 `_check_group`）。此时 *group_config* 原样不动。
        """
        self.dataset = dataset
        # 校验并格式化后的配置：{分组名: {'num': list[int], 其余字段...}}
        self._config: dict[str, dict] = self._write_back(group_config, self._validated(group_config))

    # ── 内部工具 ───────────────────────────────────────────────

    def _validated(self, group_config: dict) -> dict[str, list[int]]:
        """
        逐个校验 *group_config* 中的分组，全部通过才返回 ``{分组名: 整理成 list[int] 的 num}``；不修改 *group_config*。
        ``__init__``、`add`、`set` 共用，保证三处规则完全一致。样品号每次现查数据集，不存快照。
        """
        if not isinstance(group_config, dict):
            raise TypeError(
                "数据分组配置错误：分组配置必须是字典 {分组名: {'num': [...]}}，"
                f"实际是 {type(group_config).__name__}"
            )
        # 使用数据集当前的样品号，支持创建分组后继续扩展数据集。
        available = set(self.dataset.ensure_updated().sample_idx)
        return {name: _check_group(name, config, available) for name, config in group_config.items()}

    @staticmethod
    def _write_back(group_config: dict, nums: dict[str, list[int]]) -> dict[str, dict]:
        """
        全部检查（配置和分组名）都通过以后调用：把整理好的 ``num`` 一次写回调用方的配置（原地整理，3.1 的约定），
        返回要放进 `Group` 的 ``{分组名: 配置}``。之前任何一步失败，调用方的配置都原样不动。
        """
        for name, num in nums.items():
            group_config[name]['num'] = num
        return {name: group_config[name] for name in nums}

    def _require(self, group_name: str) -> dict:
        """取出已有分组的内部配置（不是副本），供读接口和 `delete` 共用；分组不存在时报 `ValueError`。"""
        if group_name not in self._config:
            raise ValueError(f"数据分组配置错误：缺少 '{group_name}' 组。")
        return self._config[group_name]

    @staticmethod
    def _quoted(names) -> str:
        """报错信息里的分组名列表：``'A', 'B'``。"""
        return ', '.join(f"'{name}'" for name in names)

    # ── 读：都返回副本，改返回值不影响 Group ─────────────────────

    @property
    def names(self) -> list[str]:
        """全部分组名，保持书写顺序（返回新列表）。"""
        return list(self._config)

    def __iter__(self):
        """按配置顺序遍历分组名的快照。"""
        # 遍历快照，以支持遍历期间更新分组。
        return iter(self.names)

    def sample_ids(self, group_name: str) -> list[int]:
        """
        返回指定分组的样品号列表，顺序与分组配置一致。

        Raises
        ------
        ValueError
            没有这个分组。
        """
        return list(self._require(group_name)['num'])

    def options(self, group_name: str) -> dict:
        """
        该分组 ``num`` 以外的全部字段（包括三个样式字段和自定义字段），如 ``{'linestyle': 'dash'}``；
        没有时为 ``{}``。返回的是深拷贝。
        """
        config = self._require(group_name)
        return {key: copy.deepcopy(value) for key, value in config.items() if key != 'num'}


    def linestyle(self, group_name: str):
        """返回分组线型，如 ``'dash'`` 或 ``(3, 5)``。未设置时返回 ``None``。"""
        return copy.deepcopy(self._require(group_name).get('linestyle'))

    def marker(self, group_name: str):
        """返回分组标记，如 ``'circle'``。未设置时返回 ``None``。"""
        return copy.deepcopy(self._require(group_name).get('marker'))

    def color(self, group_name: str):
        """返回应用于组内所有样品的颜色。未设置时返回 ``None``。"""
        return copy.deepcopy(self._require(group_name).get('color'))

    def hatch(self, group_name: str):
        """返回分组的柱状图纹理，如 ``'slash'``。未设置时返回 ``None``。"""
        return self._require(group_name).get('hatch')

    def to_config(self) -> dict[str, dict]:
        """当前配置的深拷贝（``num`` 已整理成列表），可以保存、打印或用来创建新的 `Group`。"""
        return copy.deepcopy(self._config)

    # ── 改：先校验全部、再修改；都返回 self，可链式调用 ────────────

    def add(self, group_config: dict) -> Group:
        """
        新增分组，加在最后。

        Parameters
        ----------
        group_config : dict
            ``{分组名: 配置}``，可以一次加多个。

        Returns
        -------
        Group
            ``self``，可以链式调用。

        Raises
        ------
        ValueError
            分组名已存在或配置无效。校验失败时整批添加取消，*group_config* 原样不动。替换已有分组使用 `set`。
        """
        nums = self._validated(group_config)
        existing = [name for name in nums if name in self._config]
        if existing:
            raise ValueError(
                f"数据分组配置错误：分组 {self._quoted(existing)} 已存在；替换已有分组请用 set。"
            )
        self._config.update(self._write_back(group_config, nums))
        return self

    def set(self, group_config: dict) -> Group:
        """
        替换已有分组的配置并保留其顺序。

        Parameters
        ----------
        group_config : dict
            ``{分组名: 新配置}``，可以一次替换多个。

        Returns
        -------
        Group
            ``self``，可以链式调用。

        Raises
        ------
        ValueError
            有分组名不存在（新增请用 `add`）；或配置写法不对。此时一个分组都不改，*group_config* 也原样不动。
        """
        nums = self._validated(group_config)
        missing = [name for name in nums if name not in self._config]
        if missing:
            raise ValueError(
                f"数据分组配置错误：分组 {self._quoted(missing)} 不存在；新增分组请用 add。"
            )
        self._config.update(self._write_back(group_config, nums))
        return self

    def delete(self, group_name: str) -> Group:
        """
        删除分组，返回 ``self``。

        Raises
        ------
        ValueError
            没有这个分组。
        """
        self._require(group_name)
        del self._config[group_name]
        return self

    # ── 计算 ──────────────────────────────────────────────────


    def apply(
        self,
        callback: Callable[..., np.ndarray | float],
        select: tuple | None = None,
        naming: Callable | None = None,
    ) -> DataSet:
        """
        对每个分组执行计算，并将各组的结果合并为一个数据集。

        筛选并对齐输入列后，将每个样品的子数据集传给 *callback*。
        每个分组的计算结果构成一个新样品。

        Parameters
        ----------
        callback : callable
            以 ``callback(*slices)`` 调用。每个参数是一个样品的子数据集，按配置中的 ``num`` 排列。
            子数据集的列顺序由 *select* 决定。返回值可以是形状为 ``(行数, 结果列数)`` 的数组、
            一维数组或数值标量。一维数组转换为单列，标量转换为 1 × 1 数组。
        select : tuple, optional
            每组再筛选列的条件，按顺序交给 `~plotlib.processor.DataProcessLayer.by`，
            如 ``("Frequency(Hz)", "Zs'(ohm)", "Zs''(ohm)")``；None 表示用全部列。
        naming : callable, optional
            ``naming(slices, result_data) -> (names, units)``，两个列表的长度都必须等于结果列数。
            *callback* 改变了列的顺序或个数（如把频率列放在最前面）时必须提供，否则名字、单位会错位。
            不给时每列都叫 ``组名_函数名`` （如分组 ``'diff'`` 用 ``subtract`` 计算得到 ``'diff_subtract'``），
            单位取第一个样品同位置列的单位。

        Returns
        -------
        DataSet
            每个分组一个新样品（样品号从 0 起依次编号），按分组的书写顺序拼接。

        Raises
        ------
        ValueError
            某个样品在 *select* 筛选后没有列；同一组的几个样品列数不同；结果列比输入列多却没有提供 *naming*。
        RuntimeError
            命名的个数与结果列数不一致；或结果违反数据集约定（如同一通道单位不同）。

        See Also
        --------
        plotlib.processor.DataTransformer : 逐样品计算，结果仍按原样品号对应。

        Examples
        --------
        两个样品做差（结果列顺序与输入一致，可以不写 *naming*）：

        >>> groups = Group(data, {'diff': {'num': [0, 1]}})
        >>> def subtract(*slices):
        ...     return slices[1].data - slices[0].data
        >>> groups.apply(subtract, select=("Zs'(ohm)", "Zs''(ohm)"))

        保留频率列在最前面，必须同时写 *naming* （按单位取列）：

        >>> def subtract_with_freq(s0, s1):
        ...     freq = s0.units.index("Frequency(Hz)")
        ...     zs = [i for i, u in enumerate(s0.units) if u in ("Zs'(ohm)", "Zs''(ohm)")]
        ...     return np.hstack((s0.data[:, [freq]], s1.data[:, zs] - s0.data[:, zs]))
        >>> def naming(slices, result):
        ...     s0 = slices[0]
        ...     freq = s0.units.index("Frequency(Hz)")
        ...     zs = [i for i, u in enumerate(s0.units) if u in ("Zs'(ohm)", "Zs''(ohm)")]
        ...     return ([s0.names[freq]] + [f"Delta_{s0.names[i]}" for i in zs],
        ...             [s0.units[freq]] + [s0.units[i] for i in zs])
        >>> groups.apply(subtract_with_freq, naming=naming)
        """
        accumulated = DataSet()
        result_sample_idx = 0

        for group_name in self:
            sample_ids = self.sample_ids(group_name)    # 创建时已校验：样品号存在、无重复

            # 选出该分组内各样品的列
            dpl = DataProcessLayer(dataset=self.dataset)
            dpl.select("samples", sample_ids)
            if select is not None:
                dpl.by(*select)
            selected = dpl.Selected_data

            # 按样品拆分为对齐的切片，顺序与 num 的书写顺序一致
            slices = []
            for sample in sample_ids:
                col_positions = [
                    i for i in selected.local_idx
                    if selected.sample_idx[i] == sample
                ]
                if not col_positions:
                    raise ValueError(
                        f"组 '{group_name}' 中 sample_idx={sample} 无匹配列。"
                    )
                slice_ds = DataProcessLayer(dataset=selected).getdata(
                    varlist_idx=col_positions,
                    father_dataset=selected
                )
                slices.append(slice_ds)

            # 验证各切片列数一致
            col_counts = [s.data.shape[1] for s in slices]
            if len(set(col_counts)) != 1:
                raise ValueError(
                    f"组 '{group_name}' 各切片列数不一致：{col_counts}"
                )

            result_data = np.asarray(callback(*slices))
            if result_data.ndim == 0:
                result_data = result_data.reshape(1, 1)
            if result_data.ndim == 1:
                result_data = result_data.reshape(-1, 1)
            n_cols = result_data.shape[1]

            # 命名回调可为新增列提供单位。默认规则依赖输入列的位置。
            if naming is not None:
                result_names, result_units = naming(slices, result_data)
            else:
                result_names, result_units = self._auto_naming(slices, n_cols, group_name, callback)



            # 组装结果切片
            result_slice = DataSet().form_array(
                data=result_data,
                name=result_names,
                unit=result_units,
                sample_idx=result_sample_idx,
                repeat_times=n_cols
            )#type: ignore

            accumulated.expandata(result_slice)
            result_sample_idx += 1

        return accumulated

    @overload
    def reduce(self, how: Reduction | None = 'mean', within: Reduction | None = None,
               channels: list[int] | None = None, rows: int | None = None) -> DataSet: ...
    @overload
    def reduce(self, how: list[Reduction | None] | tuple[Reduction | None, ...], within: Reduction | None = None,
               channels: list[int] | None = None, rows: int | None = None) -> list[DataSet]: ...

    def reduce(self, how: Reduction | None | list[Reduction | None] | tuple[Reduction | None, ...] = 'mean',
               within: Reduction | None = None, channels: list[int] | None = None,
               rows: int | None = None) -> DataSet | list[DataSet]:
        """
        对每个分组生成一个结果样品。

        每个样品先按通道汇总为一个值，再按通道对组内的样品汇总值做统计。因此，原始行数不同的样品各贡献一个值。
        样品属于多个分组时，分别计入各组。汇总方式见 `~plotlib.processor.DataTransformer.Reduce`。

        Parameters
        ----------
        how : str, callable, None or list of them, default: 'mean'
            组内跨样品的汇总方式，如 ``'mean'``、``'std'``、``'sem'`` （*n* 是有效的样品个数）。
            可传入多种汇总方式。组内的各项统计共享同一批按 *within* 计算的样品汇总值。
        within : str, callable or None, default: None
            每个样品内多行的汇总方式；None 表示每个样品的每个通道至多一个有效值。
        channels : list of int, optional
            参与计算的通道号，按书写顺序排列；None 表示数据集里的全部通道（从小到大）。
        rows : int, optional
            每列只用前 *rows* 行（如绘图的 ``plotrange``）；None 用全部行。

        Returns
        -------
        DataSet or list of DataSet
            每个分组一个新样品，样品号按分组顺序从 0 起，名字是组名；每列一个值（一行）。
            结果的第 *i* 个通道对应 ``channels[i]``，单位是该通道的单位。*how* 是列表时按它的顺序返回列表。

        Raises
        ------
        ValueError
            汇总方式未知、组内样品缺少指定通道、样品汇总值为无穷大，或以 ``None`` 汇总多个有效值。
        TypeError
            汇总方式的类型不对；数据是复数；函数返回的不是一个数。

        Examples
        --------
        每组的平均强度和组内样品之间的标准误差（每个样品先取最大值，两种统计用同一批值）：

        >>> mean, sem = groups.reduce(['mean', 'sem'], within='max', channels=[1])
        """
        several = isinstance(how, (list, tuple))
        hows: list[Reduction | None] = list(how) if isinstance(how, (list, tuple)) else [how]
        for one in (*hows, within):
            check_reduction(one)
        dataset = self.dataset
        positions = dataset.column_positions        # 先校验数据集的当前状态
        if channels is None:
            channels = sorted(set(dataset.channel_idx))

        results = [DataSet() for _ in hows]
        for result_sample_idx, group_name in enumerate(self):
            result_rows: list[list] = [[] for _ in hows]     # 每种汇总方式的一行结果
            units = []
            for channel in channels:
                sample_values = []                  # 每个样品只汇总一次，下面各种统计共用
                for sample in self.sample_ids(group_name):
                    position = positions.get((sample, channel))
                    if position is None:
                        raise ValueError(f"分组 '{group_name}' 的样品号 {sample} 没有通道 {channel}")
                    sample_values.append(reduce_values(
                        dataset.data[:rows, position], within,
                        where=f"分组 '{group_name}' 里样品 {dataset.names[position]}（样品号 {sample}）的 {dataset.units[position]} "))
                unit = dataset.units[positions[(self.sample_ids(group_name)[0], channel)]]
                # 在组内汇总前拦截无穷大，避免相反符号的无穷大求均值时产生 NaN。
                for sample, value in zip(self.sample_ids(group_name), sample_values):
                    if np.isinf(value):
                        name = dataset.names[positions[(sample, channel)]]
                        raise ValueError(f"分组 '{group_name}' 里样品 {name}（样品号 {sample}）的 {unit} 汇总出 {value}："
                                         "样品汇总值是无穷大时，组内跨样品统计没有意义")
                for row, one in zip(result_rows, hows):
                    row.append(reduce_values(sample_values, one, where=f"分组 '{group_name}' 的 {unit} 跨样品"))
                units.append(unit)

            for result, row in zip(results, result_rows):
                result.expandata(DataSet().form_array(
                    data=np.array([row]).reshape(1, len(channels)),
                    name=[group_name] * len(channels),
                    unit=units,
                    sample_idx=result_sample_idx,
                    repeat_times=len(channels),
                ))
        return results if several else results[0]


    def _auto_naming(self, slices, n_cols, group_name, callback):
        """
        生成默认的结果列名和单位。各列均使用 ``组名_函数名``，单位取自第一个样品的对应通道。

        结果列比输入列多时，多出的列没有单位可取，报 `ValueError` 提示提供 *naming*。
        """
        cb_name = getattr(callback, '__name__', 'calc')
        available = len(slices[0].units)
        if n_cols > available:
            raise ValueError(f"分组 '{group_name}' 的计算结果有 {n_cols} 列，比输入的 {available} 列多，"
                             "默认命名取不到多出那几列的单位；请提供 naming(slices, result_data) -> (names, units)")

        names = [f"{group_name}_{cb_name}"] * n_cols

        # DataSet 保证各样品的同一通道使用相同单位。
        units = [slices[0].units[col_idx] for col_idx in range(n_cols)]

        return names, units


class GroupBuilder:
    """
    按样品名排序并批量生成分组配置。

    支持按组数或每组数量切分，生成组名与可选的线型。将生成的配置传给 `Group` 或 `Group.add`
    即可使用，也可用 `to_code` 输出供脚本使用的 ``groups = {...}`` 代码。
    编排阶段只读取数据集，可以复用同一个编排器生成多份草稿。

    Parameters
    ----------
    dataset : DataSet
        要分组的数据集。样品名、样品号都从这里取，配置里的样品号按它校验。

    Examples
    --------
    >>> builder = GroupBuilder(data)
    >>> order = builder.natural_order()            # 全部样品，按样品名自然排序
    >>> config = builder.split(order, groups=3)    # 均分成 3 组
    >>> groups = Group(data, config)
    >>> print(builder.to_code(config))             # 复制到脚本里
    """

    def __init__(self, dataset: DataSet):
        self._dataset = dataset

    def natural_order(self, samples: Sequence[int] | None = None) -> list[int]:
        """
        按样品名自然排序，返回样品号。

        数字段按数值比较，例如 ``Mg 2.5`` 先于 ``Mg 10``，``X1.2.2`` 先于 ``X1.2.10``。
        文字忽略大小写，全角拉丁字母、数字和句点按半角比较。
        末尾一层 ``.csv``、``.txt``、``.dat``、``.xls`` 或 ``.xlsx`` 不参与比较。
        样品名取通道 0 的列名，比较结果相同的样品保留输入顺序。

        Parameters
        ----------
        samples : sequence of int, optional
            只排这些样品，按给定顺序作为「原来的先后」。省略时排数据集里的全部样品（按样品号顺序）。

        Returns
        -------
        list of int
            排好序的样品号。

        Raises
        ------
        TypeError
            样品号不是整数。
        ValueError
            样品号在数据集里没有，或有重复。

        Examples
        --------
        >>> GroupBuilder(data).natural_order()          # 名字依次是 Mg 10、Mg 2、Mg 1 时
        [2, 1, 0]
        """
        samples = self._checked(samples)
        positions = self._dataset.column_positions
        names = self._dataset.names
        return sorted(samples, key=lambda sample: _natural_key(names[positions[(sample, 0)]]))

    def split(self, samples: Sequence[int], *, groups: int | None = None, size: int | None = None,
              linestyles: bool = True, start: int = 1) -> dict[str, dict]:
        """
        按给定顺序把样品切成几组，返回分组配置。

        *groups* 和 *size* 必须给一个且只给一个。组内成员保持 *samples* 中的次序。
        默认从 ``1st`` 开始。向已有分组追加时，可用 `GroupBuilder.next_start`
        算出续编起点。组名与自动线型从同一序号继续。

        Parameters
        ----------
        samples : sequence of int
            按所需顺序给出样品号，例如 `natural_order` 的结果。
            样品为空时，在校验分组参数后返回空配置。
        groups : int, optional
            组数，至少为 1。有样品时，组数最多等于样品数。
            样品尽量均分，余数从前往后分配。10 个样品分 3 组得到 4、3、3。
        size : int, optional
            每组的样品数，至少为 1。最后一组纳入剩余样品。10 个样品每组 4 个得到 4、4、2。
        linestyles : bool, default: True
            为 ``True`` 时为每组生成线型。序号 1 至 4 对应 ``'solid'``、``'dash'``、
            ``'dashdot'``、``'dot'``，后续序号使用循环的自定义虚线 ``(实线段长, 空白段长)``。
            为 ``False`` 时省略 ``linestyle``。
        start : int, default: 1
            本批首组的一基序号，至少为 1。例如 ``start=3`` 时首组名为 ``3rd``，
            若生成线型，首组线型为 ``'dashdot'``。

        Returns
        -------
        dict
            按组序排列的配置。每组包含有序的样品号列表 ``num`` 及可选的 ``linestyle``。
            可传给 `Group` 或 `Group.add`。

        Raises
        ------
        TypeError
            样品号、*groups*、*size* 或 *start* 不是整数（``bool`` 不算整数）。
        ValueError
            同时给出 *groups* 和 *size* 或两者均省略，分组参数超出范围，或样品号重复、未在数据集中登记。

        Examples
        --------
        >>> GroupBuilder(data).split([0, 1, 2, 3, 4], size=2, linestyles=False)
        {'1st': {'num': [0, 1]}, '2nd': {'num': [2, 3]}, '3rd': {'num': [4]}}

        已有两组时从第三个序号继续。

        >>> builder = GroupBuilder(data)
        >>> start = GroupBuilder.next_start(["1st", "2nd"])
        >>> builder.split([5, 6], groups=2, start=start)
        {'3rd': {'num': [5], 'linestyle': 'dashdot'}, '4th': {'num': [6], 'linestyle': 'dot'}}
        """
        if (groups is None) == (size is None):
            raise ValueError("groups 和 size 要给一个且只给一个：groups 是组数，size 是每组的样品数")
        # 即使样品为空，也要校验分组参数的类型与范围。
        name, meaning, count = ('groups', '组数', groups) if groups is not None else ('size', '每组的样品数', size)
        if count is None or not _is_index(count):
            raise TypeError(f"{name} 是{meaning}，应为整数，收到 {count!r}")
        if count < 1:
            raise ValueError(f"{name} 是{meaning}，至少为 1，收到 {count}")
        count = int(count)
        if not _is_index(start):
            raise TypeError(f"start 是第一组的序号，应为整数，收到 {start!r}")
        if start < 1:
            raise ValueError(f"start 是第一组的序号，至少为 1，收到 {start}")
        samples = self._checked(samples)
        if not samples:
            return {}
        if groups is not None:
            if count > len(samples):
                raise ValueError(f"groups 是组数，应在 1 到样品数 {len(samples)} 之间，收到 {groups}")
            base, extra = divmod(len(samples), count)
            sizes = [base + (i < extra) for i in range(count)]        # 余数从前往后每组多一个
        else:
            sizes = [min(count, len(samples) - first) for first in range(0, len(samples), count)]

        config: dict[str, dict] = {}
        first = 0                                       # 这一组的成员从 samples 的第几个开始
        for number, count in enumerate(sizes, start=start):
            options: dict = {'num': samples[first:first + count]}
            if linestyles:
                options['linestyle'] = _linestyle(number - 1)
            config[_ordinal(number)] = options
            first += count
        return config

    @staticmethod
    def next_start(names: Iterable[str]) -> int:
        """
        计算向已有分组追加时的起始序号。

        识别与 `GroupBuilder.split` 输出完全一致的英文序数词组名，如 ``1st``、``2nd``、
        ``11th``。从最大序号之后继续，组名出现断号时也按这个规则计算。

        Parameters
        ----------
        names : iterable of str
            已有的组名，如 ``Group.names``。

        Returns
        -------
        int
            供 `GroupBuilder.split` 的 *start* 使用。没有可识别的序数词组名时返回 1。

        Examples
        --------
        >>> GroupBuilder.next_start(['1st', '3rd', '对照组'])
        4
        """
        largest = 0
        for name in names:
            digits = name[:-2]
            if digits.isascii() and digits.isdecimal() and _ordinal(int(digits)) == name:
                largest = max(largest, int(digits))
        return largest + 1

    @staticmethod
    def to_code(config: dict[str, dict]) -> str:
        """
        把分组配置排成脚本里的 ``groups = {...}`` 代码，每组一行，执行后得到同一份配置。

        Parameters
        ----------
        config : dict
            分组配置，写法同 `Group`，如 `split` 的结果。

        Returns
        -------
        str
            可以直接粘贴进脚本的代码。

        Examples
        --------
        >>> print(GroupBuilder.to_code({'1st': {'num': [7, 2], 'linestyle': 'solid'}}))
        groups = {
            '1st': {'num': [7, 2], 'linestyle': 'solid'}
        }
        """
        body = ',\n'.join(f'    {name!r}: {options!r}' for name, options in config.items())
        return 'groups = {\n' + (body + '\n' if body else '') + '}'

    def _checked(self, samples: Sequence[int] | None) -> list[int]:
        """整理并校验样品号：省略时取全部样品；不是整数、数据集里没有的、重复的都报错。"""
        available = set(self._dataset.ensure_updated().sample_idx)
        if samples is None:
            return sorted(available)
        wrong_type = [sample for sample in samples if not _is_index(sample)]
        if wrong_type:
            raise TypeError(f"样品号要是整数，收到 {wrong_type}")
        samples = [int(sample) for sample in samples]
        unknown = [sample for sample in samples if sample not in available]
        if unknown:
            raise ValueError(f"数据集里没有样品 {unknown}")
        repeated = sorted(sample for sample, count in Counter(samples).items() if count > 1)
        if repeated:
            raise ValueError(f"样品 {repeated} 重复出现")
        return samples
