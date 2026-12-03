"""按样品或通道选列，并对选中的数据执行数值计算。

选列保留可追溯的列索引。变换回调接收二维数值数组，输出结果按当前操作的元数据规则组装为数据集。

- `DataProcessLayer`：按样品号、列名、单位、位置从数据集中选列，可链式二次筛选；
- `DataTransformer`：对选出的列做计算（自定义函数 `DataTransformer.apply`、范数 `DataTransformer.Norm`、
  每列汇总成一个值 `DataTransformer.Reduce`），结果带上名字、单位和样品号，成为新的 `~plotlib.dataset.DataSet`。

按分组计算（一组样品得到一个新样品）见 `plotlib.group.Group.apply`、`plotlib.group.Group.reduce`。
"""
import copy
from collections.abc import Callable
from typing import Any, Literal, TypedDict

import numpy as np
from .dataset import Column, ColumnList, DataSet, _is_index
from .errors import PlotlibIndexError, PlotlibRuntimeError, PlotlibTypeError, PlotlibValueError
from .i18n import join, tr


def _index_list(indicies) -> list[int]:
    """
    `DataTransformer` 的 *indicies*（一个列位置，或列位置的 list / tuple / range / NumPy 数组）→ ``list[int]``。

    bool 不算编号（规则见 `plotlib.dataset._is_index`）：``True`` 会被当成第 1 列，``[True, False]`` 会被 NumPy 当成布尔掩码。

    Raises
    ------
    TypeError
        不是整数或整数序列，或序列里有 bool。
    """
    if _is_index(indicies):
        return [int(indicies)]
    if isinstance(indicies, (list, tuple, range, np.ndarray)) and all(_is_index(i) for i in indicies):
        return [int(i) for i in indicies]
    raise PlotlibTypeError('processor.indices_type', value=indicies)


class TransformMetadata(TypedDict, total=False):
    """
    `DataTransformer` 的命名回调 ``naming_func()`` 的返回值：要覆盖的结果元数据。

    每个键都可以省略或写 None，表示保留自动生成的值。

    Attributes
    ----------
    names : list of str or None
        结果每列的名字，长度等于结果列数。
    units : list of str or None
        结果每列的单位，长度等于结果列数。
    sample_idx : int or None
        结果的样品号。一次计算生成一个样品。
    """

    names: list[str] | None
    units: list[str] | None
    sample_idx: int | None


class DataProcessLayer:
    """
    按样品号、列名、单位或位置筛选数据列。

    最近一次筛选的结果保存在 ``Selected_data``，并可通过 `by` 继续筛选。

    Attributes
    ----------
    dataset : DataSet
        从中选列的数据集。
    Selected_data : DataSet
        最近一次选择的结果（列是副本，修改不影响原数据集）。

    Notes
    -----
    选择条件的写法（`select` 和 `by` 相同）：

    ======================  ==============================================
    ``'all'``               全部列
    ``'samples', [0, 1]``   这些样品的全部列，按列表顺序
    ``'Zs(ohm)'``           列名等于它的列；没有这样的列名时按单位匹配
    ``0, 1, 2``             这些位置的列
    ``[0, 1, 2]``           同上，写成一个列表
    ``('Freq', 'Zs')``      嵌套的一组条件，整体选出
    ======================  ==============================================

    Examples
    --------
    >>> layer = DataProcessLayer(dataset)
    >>> layer.select('samples', [0, 1]).Selected_data       # 样品 0、1
    >>> layer.select("Zs'(ohm)", "Zs''(ohm)").Selected_data  # 两个单位的列，按条件顺序
    >>> layer.select('samples', [0, 1]).by(1, 2).Selected_data   # 先选样品，再在结果里选第 1、2 列
    """

    def __init__(self, dataset: DataSet):
        """
        创建选择层。

        Parameters
        ----------
        dataset : DataSet
            从中选列的数据集，不会被修改。
        """
        self.dataset = dataset
        self.Selected_data = DataSet()
        self.called_select = False



    def select(
        self,
        *args,
        dataset_for_select: DataSet | None = None,
        extended: bool = True,
        inherit: bool = False
    ) -> DataProcessLayer:
        """
        按条件选列，并将结果保存到 ``Selected_data``。

        所有条件均成功后才更新筛选结果。筛选失败后可继续使用上一次成功的结果。

        Parameters
        ----------
        *args : str, int, list or tuple
            选择条件，写法见类说明。多个条件按顺序依次选出，结果也按这个顺序排列。
            列位置和样品号写整数（NumPy 整数也行）；``True``、``False`` 不算编号。
        dataset_for_select : DataSet, optional
            待筛选的数据集。默认使用 ``self.dataset``；`by` 使用上一次的筛选结果。
        extended : bool, default: True
            为真时依次合并各条件的结果，为假时仅保留最后一个条件的结果。
        inherit : bool, default: False
            为真时以上一次的 ``Selected_data`` 为初始结果，为假时从空数据集开始。

        Returns
        -------
        DataProcessLayer
            ``self``，可以接着调用 `by` 或读 ``Selected_data``。

        Raises
        ------
        ValueError
            ``'samples'`` 后面不是整数列表（含 bool 也算不是），或其中有数据集里没有的样品号；找不到名字或单位。
        TypeError
            不支持的条件类型（包括把 ``True``、``False`` 当编号）。
        RuntimeError
            没有给任何条件，什么都没选出来；或选出的列违反数据集约定（如同一通道单位不同）。

        Examples
        --------
        >>> DataProcessLayer(data).select("Conductivity'(S/cm)", "Conductivity''(S/cm)").Selected_data
        """

        # 在临时数据集中累积结果，全部条件成功后再替换当前结果。
        result = copy.deepcopy(self.Selected_data) if inherit else DataSet()
        Selected_data = DataSet()

        if dataset_for_select is None:
            dataset_for_select = self.dataset
        dataset_for_select.ensure_updated()

        select_rc = args
        skip_next = False

        for i, var in enumerate(select_rc):

            if skip_next :
                skip_next = False
                continue

            if isinstance(var, str):
                if var == 'all':
                    # 复用列选择流程，保留 initial_idx 对原始列的引用。
                    Selected_data = self.getdata(
                        varlist_idx=list(range(len(dataset_for_select.names))),
                        father_dataset=dataset_for_select
                    )

                elif var == 'samples':
                    if len(select_rc) > i+1 and \
                    isinstance(select_rc[i+1], list) and\
                    all(_is_index(x) for x in select_rc[i+1]):
                        sample_idx_list = [int(x) for x in select_rc[i+1]]
                        # 在筛选前校验所有请求的样品号。
                        missing = set(sample_idx_list).difference(dataset_for_select.sample_idx)
                        if missing:
                            raise PlotlibValueError('processor.samples_unknown', missing=sorted(missing),
                                                    available=sorted(set(dataset_for_select.sample_idx)))
                        varlist_idx = [idx
                            for g in sample_idx_list
                            for idx, grp in enumerate(dataset_for_select.sample_idx) if grp == g] #type: ignore
                        Selected_data = self.getdata(
                            varlist_idx=varlist_idx,
                            father_dataset = dataset_for_select
                        )
                        skip_next = True
                    else:
                        raise PlotlibValueError('processor.samples_argument')

                elif var in dataset_for_select.names:#type: ignore
                    Selected_data = self.getdata(
                    varname=var, 
                    varset=dataset_for_select.names,#type: ignore
                    father_dataset = dataset_for_select
                    ) #type: ignore

                
                elif var in dataset_for_select.units:#type: ignore
                    Selected_data = self.getdata(
                    varname=var,
                    varset=dataset_for_select.units,#type: ignore
                    father_dataset = dataset_for_select
                    ) #type: ignore

                else:
                    # 无效条件必须中止当前选择，以免重复追加前一条件的结果。
                    raise PlotlibValueError('processor.selector_not_found', value=var)

            elif _is_index(var):        # bool 不算编号（True 会被当成第 1 列），落到最后报类型错误
                Selected_data = self.getdata(varlist_idx=[int(var)],
                father_dataset = dataset_for_select,
                ) #type: ignore


            elif isinstance(var, (tuple, list)) and all(_is_index(x) for x in var):
                Selected_data = self.getdata(varlist_idx=[int(x) for x in var],
                father_dataset = dataset_for_select,
                ) #type: ignore

            elif isinstance(var, (tuple, list)):
                Local_Docker = DataProcessLayer(dataset_for_select)
                Selected_data = Local_Docker.select(*var, dataset_for_select=dataset_for_select).Selected_data

            else:
                raise PlotlibTypeError('processor.selector_type', type=type(var).__name__, value=var)




            if extended:
                result.expandata(Selected_data)
            else:
                result = copy.deepcopy(Selected_data)

        if result.status != 'written':
            raise PlotlibRuntimeError('processor.select_not_run')

        self.Selected_data = result
        self.called_select = True
        return self
        
    

        
    
    def getdata(
        self,
        varname: str | None = None,
        varlist_idx: list[int] | None = None,
        varset: object | None = None,
        father_dataset: DataSet | None = None,
    ) -> DataSet:
        """
        从源数据集中取出指定的列，组成新数据集。`select` 的每个条件最终都走这里。

        Parameters
        ----------
        varname : str, optional
            要找的列名或单位，与 *varset* 一起用。
        varlist_idx : list of int, optional
            要提取的列位置，优先于 *varname*。
        varset : list of str, optional
            在哪个列表里找 *varname*：源数据集的 ``names`` 或 ``units``。
        father_dataset : DataSet
            源数据集（必填）。

        Returns
        -------
        DataSet
            新数据集，数据是副本。``father_idx`` 是各列在源数据集里的位置，
            ``initial_idx`` 沿用源数据集的，仍能追溯到最初的列。

        Raises
        ------
        ValueError
            未提供有效的选列条件、按名称选列时无匹配项，或未提供 *father_dataset*。
        IndexError
            *varlist_idx* 里有超出范围的位置（支持负数，-1 是最后一列）。
        """
        Selected_data = DataSet()

        if varset is not None and varlist_idx is None:
            varlist_idx = [i for i, x in enumerate(varset) if x == varname] # type: ignore

        if varlist_idx is None or len(varlist_idx) == 0:
            raise PlotlibValueError('processor.getdata_no_columns')

        if father_dataset is None:
            raise PlotlibValueError('processor.getdata_no_father')
        father_dataset.ensure_updated()
        # 将负索引转换为非负列位置，再记录来源位置。
        n_cols = father_dataset.data.shape[1]
        if bad := [i for i in varlist_idx if not -n_cols <= i < n_cols]:
            raise PlotlibIndexError('processor.columns_out_of_range', positions=bad, count=n_cols)
        varlist_idx = [i % n_cols for i in varlist_idx]

        # 根数据集或未经筛选的数据集可直接使用当前列位置。
        f_initial = father_dataset.initial_idx #type: ignore
        if not f_initial or f_initial == father_dataset.local_idx:
            Selected_data.initial_idx = list(varlist_idx) #type: ignore
        else:
            Selected_data.initial_idx = [f_initial[i] for i in varlist_idx] #type: ignore


        Selected_data.father_idx = list(varlist_idx) #type: ignore
        Selected_data.data = father_dataset.data[:, varlist_idx].copy()
        Selected_data.names = [father_dataset.names[i] for i in varlist_idx]
        Selected_data.units = [father_dataset.units[i] for i in varlist_idx]
        Selected_data.sample_idx = [father_dataset.sample_idx[i] for i in varlist_idx]
        Selected_data.update_attributes()

        return Selected_data
    
    
    
    def by(self, *args, **kwargs) -> DataProcessLayer:
        """
        在上一次选择的结果里再筛选一次，结果替换 ``Selected_data``。

        列位置、列名和单位均在上一次的筛选结果中解析。

        Parameters
        ----------
        *args
            选择条件，写法同 `select`。
        **kwargs
            转交给 `select` 的其他参数（如 *extended*）。

        Returns
        -------
        DataProcessLayer
            ``self``，可以接着再调用 `by`。

        Raises
        ------
        RuntimeError
            前面没有调用过 `select`。

        Examples
        --------
        >>> layer.select('samples', [0, 1]).by("Zs'(ohm)", "Zs''(ohm)").Selected_data
        """
        if not self.called_select:
            raise PlotlibRuntimeError('processor.by_without_select')
        self.called_select = False
        try:
            return self.select(*args, dataset_for_select=self.Selected_data, **kwargs)
        except Exception:
            self.called_select = True       # 保留对上一次成功结果继续筛选的能力。
            raise

def _row_norm(data: np.ndarray, order: int) -> np.ndarray:
    """
    通过缩放逐行计算 ``(Σ|x|^order)^(1/order)``，减少中间运算的上溢和下溢。

    取模前将实数和整数提升到至少 ``float64``，将复数提升到至少 ``complex128``。
    对有限的非零缩放因子 *m*，按 ``m · (Σ(|x|/m)^order)^(1/order)`` 计算。
    正阶取行内最大模，负阶取最小模，使求和中的各项不超过 1。
    含 NaN 的行返回 NaN。正阶时，含无穷大的行返回无穷大，全零行返回 0。
    负阶时，全为无穷大的行返回无穷大，含 0 的行返回 0。
    """
    values = np.asarray(data)
    wide = np.complex128 if np.iscomplexobj(values) else np.float64
    x = np.abs(values.astype(np.promote_types(values.dtype, wide)))
    if x.shape[1] == 0:
        return np.zeros(x.shape[0])
    scale = np.max(x, axis=1) if order > 0 else np.min(x, axis=1)
    # 负阶时，溢出为无穷大的比值对求和的贡献为 0。
    with np.errstate(invalid='ignore', divide='ignore', over='ignore'):
        ratio = np.where(scale[:, None] > 0, x / scale[:, None], 0.0)
        norm = scale * np.sum(ratio ** order, axis=1) ** (1 / order)
    return np.where(np.isinf(scale), np.inf, norm)


# ══════════════════════════════════════════════
# 汇总：一列数值 → 一个数（DataTransformer.Reduce、Group.reduce、柱状图共用）
# ══════════════════════════════════════════════
type Reduction = Literal['mean', 'median', 'first', 'last', 'max', 'min', 'std', 'sem'] | Callable[[np.ndarray], Any]


def _scale(values: np.ndarray):
    """缩放因子：最大的模。为 0 或无穷大时返回 None（不缩放）。"""
    largest = np.max(np.abs(values))
    return largest if 0 < largest < np.inf else None


# 平方不会上溢、也不会下溢成 0 的量级范围（双精度的上下限约为 1e±308，平方后要留在里面）
_SAFE_SQUARE = (1e-150, 1e150)


def _std(values: np.ndarray, divisor: float = 1.0):
    """
    样本标准差（``ddof=1``）除以 *divisor*；有效值少于 2 个时为 NaN。

    常规量级直接计算，以减少大偏置、小波动数据的舍入误差。
    对超出 ``_SAFE_SQUARE`` 的量级，先按最大绝对值缩放数据，避免平方时上溢或下溢。
    先除以 *divisor* 再恢复原量级，可保留标准差上溢时仍可表示的标准误差。
    """
    if values.size < 2:
        return np.nan
    scale = _scale(values)
    if scale is None or _SAFE_SQUARE[0] < scale < _SAFE_SQUARE[1]:
        return np.std(values, ddof=1) / divisor
    return scale * (np.std(values / scale, ddof=1) / divisor)


def _without_overflow(func: Callable[[np.ndarray], Any]) -> Callable[[np.ndarray], Any]:
    """
    求和类统计（均值、中位数）的中间和溢出时，缩放后重算。

    仅当输入均为有限值且结果非有限时，才用缩放后的数据重算。
    """
    def reduce(values: np.ndarray):
        with np.errstate(over='ignore', invalid='ignore'):
            result = func(values)
        if not np.isfinite(result) and np.all(np.isfinite(values)):
            scale = _scale(values)
            result = scale * func(values / scale)
        return result
    return reduce


_REDUCTIONS: dict[str, Callable[[np.ndarray], Any]] = {
    'mean': _without_overflow(np.mean),
    'median': _without_overflow(np.median),
    'first': lambda values: values[0],
    'last': lambda values: values[-1],
    'max': np.max,
    'min': np.min,
    'std': _std,
    'sem': lambda values: _std(values, divisor=np.sqrt(values.size)),
}


def check_reduction(how) -> None:
    """
    校验汇总方式的写法（在计算前调用，尽早报错）。

    Raises
    ------
    ValueError
        不认识的名字。
    TypeError
        既不是名字、函数，也不是 None。
    """
    if how is None or callable(how):
        return
    if not isinstance(how, str):
        raise PlotlibTypeError('processor.reduction_type', choices=', '.join(map(repr, _REDUCTIONS)), value=how)
    if how not in _REDUCTIONS:
        raise PlotlibValueError('processor.reduction_unknown', value=how, choices=', '.join(map(repr, _REDUCTIONS)))


def reduce_values(values, how: Reduction | None, where: str | None = None):
    """
    把一列数值汇总成一个数。

    先提升到至少双精度（精度更高的不降），再去掉 NaN；全是 NaN 时结果为 NaN。

    Parameters
    ----------
    values : array_like
        一列数值（一维；拼接时补的 NaN 会被忽略）。
    how : str, callable or None
        汇总方式，见 `DataTransformer.Reduce`。None 表示至多一个有效值，原样取出。
    where : str or None, default: None
        用于错误消息的列或数据来源描述。传入字符串时按原文使用。
        省略或传入 None 时，使用当前语言下的通用数据描述。

    Returns
    -------
    numpy.floating
        汇总结果。

    Raises
    ------
    TypeError
        数据是复数（先取模，如 `DataTransformer.Norm`）；函数返回的不是一个实数（数组、字符串、None、复数）。
    ValueError
        *how* 为 None 而有效值多于一个。
    """
    check_reduction(how)
    if where is None:
        where = tr('processor.where_values')
    raw = np.asarray(values)
    if np.iscomplexobj(raw):
        raise PlotlibTypeError('processor.reduce_complex', where=where)
    wide = np.promote_types(raw.dtype, np.float64)
    data = raw.astype(wide).ravel()
    data = data[~np.isnan(data)]

    if how is None:
        if data.size > 1:
            raise PlotlibValueError('processor.reduce_ambiguous', where=where, count=data.size)
        return data[0] if data.size else wide.type(np.nan)
    if data.size == 0:
        return wide.type(np.nan)

    func = how if callable(how) else _REDUCTIONS[how]
    returned = func(data)
    result = np.asarray(returned)
    if result.ndim != 0:
        raise PlotlibTypeError('processor.reduce_not_scalar', where=where, shape=result.shape)
    # 汇总结果须为实数标量，NaN 可表示缺失值。
    if not (np.issubdtype(result.dtype, np.integer) or np.issubdtype(result.dtype, np.floating)):
        raise PlotlibTypeError('processor.reduce_not_real', where=where, value=returned)
    return result.astype(np.promote_types(result.dtype, wide))[()]


# 选出某一行的汇总方式：误差直接取那一行的
_ROW_PICKERS: dict[str | None, Callable[[np.ndarray], int]] = {
    None: lambda valid_rows: valid_rows[0],
    'first': lambda valid_rows: valid_rows[0],
    'last': lambda valid_rows: valid_rows[-1],
}


def reduce_with_error(values, errors, how: Reduction | None, where: str | None = None):
    """
    汇总一列数值，并按原行对齐取出显示用的误差（误差来自另一个通道）。

    先由数值列确定有效行（非 NaN）。``'first'``、``'last'``、``'max'``、``'min'`` 和 None 选中某一行，
    误差取同一行的；``'mean'``、``'median'``、``'std'``、``'sem'`` 和函数对有效行的误差用同一个 *how* 汇总。
    对应行没有误差时误差为 NaN。这是显示规则，误差传递由调用方负责。

    Parameters
    ----------
    values, errors : array_like
        数值列和误差列，行数相同。
    how : str, callable or None
        汇总方式，见 `reduce_values`。
    where : str or None, default: None
        用于错误消息的数据来源描述，见 `reduce_values`。
        省略或传入 None 时，使用当前语言下的通用数据描述。

    Returns
    -------
    tuple
        ``(数值, 误差)``。

    Raises
    ------
    ValueError
        误差列的有效行里有负数；其余同 `reduce_values`。

    Examples
    --------
    第一个有效值在第 2 行，误差也取第 2 行，即 10 ± 1：

    >>> value, error = reduce_with_error([np.nan, 10], [9, 1], 'first')
    """
    if where is None:
        where = tr('processor.where_values')
    value = reduce_values(values, how, where)
    data = np.asarray(values, dtype=np.promote_types(np.asarray(values).dtype, np.float64)).ravel()
    error_data = np.asarray(errors, dtype=np.promote_types(np.asarray(errors).dtype, np.float64)).ravel()
    valid_rows = np.flatnonzero(~np.isnan(data))
    used = error_data[valid_rows]
    if np.any(used[~np.isnan(used)] < 0):
        raise PlotlibValueError('processor.errors_negative', where=where)
    if valid_rows.size == 0:
        return value, error_data.dtype.type(np.nan)

    # 仅对字符串查找汇总方法。可调用对象可能不可哈希。
    name = 'function' if callable(how) else how
    if name in ('max', 'min'):
        pick = np.argmax if name == 'max' else np.argmin
        row = valid_rows[pick(data[valid_rows])]
    elif name in (None, 'first', 'last'):
        row = _ROW_PICKERS[name](valid_rows)
    else:
        return value, reduce_values(used, how, where=tr('processor.where_errors', where=where))
    return value, error_data[row]


class DataTransformer:
    """
    变换所选数据列并为结果生成元数据。

    逐样品计算时，可以对每个子数据集创建一个变换器，再按原样品号合并结果。
    需要在一次回调中分别访问多个样品时，可使用 `~plotlib.group.Group.apply`。

    Attributes
    ----------
    dataset : DataSet
        参与计算的数据集。每次计算均读取其当前的列顺序和元数据。
    result_dataset : DataSet
        计算结果。``extended=True`` 时，同一个变换器上多次计算的结果在这里依次累加。

    Notes
    -----
    结果的元数据按以下规则自动生成，可用参数或 ``naming_func`` 覆盖：

    - **名字**：只有一列输入时沿用它的名字；输入的列同名（同一样品）时为 ``Results_0_of_样品名``、
      ``Results_1_of_样品名`` ……；否则为 ``Results_0_of_名字1_名字2`` ……（各列名字用 ``_`` 连起来）。
    - **单位**：输入的列单位相同时沿用；否则为 ``unitless_0``、``unitless_1`` ……
    - 同一样品的输入列默认沿用原样品号。跨样品计算或设置 ``new_sample=True`` 时，
      自动分配的新样品号避开当前源数据、输入列及已有结果。

    Examples
    --------
    逐样品求阻抗的模：

    >>> impedance = DataSet()
    >>> for sample in selected:
    ...     impedance.expandata(DataTransformer(sample).Norm(norm_unit='|Z|(ohm)'))
    """

    def __init__(self, dataset: DataSet | None = None):
        """
        创建变换器。

        Parameters
        ----------
        dataset : DataSet, optional
            参与计算的数据集；不给时是空数据集。
        """
        if dataset is None:
            dataset = DataSet()
        dataset.ensure_updated()

        self.dataset = dataset
        self.num_samples = dataset.num_samples
        self.status = 'ready'
        self.result_dataset = DataSet()
        # 样品号可能不连续，因此从最大样品号之后开始分配。
        existing = [g for g in dataset.sample_idx if g is not None]
        self._next_new_sample = max(existing) + 1 if existing else 0

    @property
    def data(self) -> np.ndarray:
        """校验并返回源数据集当前的数据数组。"""
        return self.dataset.ensure_updated().data

    @property
    def names(self) -> list:
        """校验并返回源数据集当前的列名。"""
        return self.dataset.ensure_updated().names

    @property
    def units(self) -> list:
        """校验并返回源数据集当前的列单位。"""
        return self.dataset.ensure_updated().units

    @property
    def sample_idx(self) -> list:
        """校验并返回源数据集当前的各列样品号。"""
        return self.dataset.ensure_updated().sample_idx

    @property
    def column(self) -> ColumnList:
        """返回源数据集的列视图。"""
        return self.dataset.column


    def apply(self,
        func: Callable[..., np.ndarray | float] = lambda x: x,
        naming_func: Callable[[], TransformMetadata] | None = None,
        input_name: str | list[str] | None = None,
        indicies: list[int] | int | None = None,
        column: list[Column] | None = None,
        input_unit: str | None = None,
        new_sample: bool = False,
        input_sample_idx: int | None = None,
        extended: bool = True
    ) -> DataSet:
        """
        用自定义函数计算，返回结果数据集。

        Parameters
        ----------
        func : callable, default: 原样返回
            ``func(data) -> ndarray``。*data* 是选中各列组成的二维数组（行 × 列，副本，原地修改不影响数据集）；
            返回标量、一维或二维数组，标量当作 1 × 1，一维当作一列。
        naming_func : callable, optional
            ``naming_func() -> TransformMetadata``，返回要覆盖的名字、单位、样品号；写 None 的项保留自动值。
        input_name : str or list of str, optional
            结果的名字：字符串表示每列同名，列表逐列指定。
        indicies : int or list of int, optional
            参与计算的列的位置（支持负数，NumPy 整数也行）；None 表示全部列。``True``、``False`` 不算位置，报 `TypeError`。
        column : list of Column, optional
            参与计算的列，优先于 *indicies*。
        input_unit : str, optional
            结果的单位，每列相同。
        new_sample : bool, default: False
            True：结果作为一个新样品，样品号避开数据集和已累计结果里的所有样品号。
        input_sample_idx : int, optional
            直接指定结果的样品号，优先于 *new_sample*。
        extended : bool, default: True
            True：结果累加到 ``result_dataset`` 并返回它；False：``result_dataset`` 换成只含这次结果的数据集并返回它，
            之前累加的结果不再保留。

        Returns
        -------
        DataSet
            计算结果（元数据的自动规则见类说明）。

        Raises
        ------
        TypeError
            *naming_func* 返回的 ``sample_idx`` 不是一个整数。
        RuntimeError
            结果的名字、单位个数与列数不一致；或累加后违反数据集约定（如同一通道单位不同）。

        Examples
        --------
        求每个样品的断裂伸长率（取应变列的最大值）：

        >>> def elongation(data):
        ...     return np.nanmax(data[:, 0])
        >>> DataTransformer(sample).apply(elongation, input_name='EB', input_unit='%')
        """
        col_data, _, _, _ = self._resolve_input_data(column, indicies)

        transformed_data = self._get_datadim(func(col_data))
        colnum_of_result = transformed_data.shape[1]

 

        local_dataset, new_sample_idx = self._cal_pipe(
            naming_func = naming_func,
            col_num = colnum_of_result,
            column = column,
            indicies = indicies,
            input_data = transformed_data,
            input_name = input_name,
            input_unit = input_unit,
            input_sample_idx = input_sample_idx,
            new_sample = new_sample
        )
        return self._commit(local_dataset, extended, new_sample_idx)


        
        

    def Norm(
        self,
        order: int | np.integer = 2,
        indicies: list[int] | int | None = None,
        column: list[Column] | None = None,
        norm_unit: str | None = None,
        new_sample: bool = False,
        norm_sample_idx: int | None = None,
        extended: bool = True
        ):
        """
        逐行计算选中各列的范数，结果是一列。

        第 i 行的结果为 ``(Σ|x_ij|^order)^(1/order)``，如阻抗的模 ``|Z| = sqrt(Zs'^2 + Zs''^2)``。

        Parameters
        ----------
        order : int, default: 2
            非零整数阶数（NumPy 整数也行），可以为负。2 对应欧几里得范数。
        indicies : int or list of int, optional
            参与计算的列的位置（NumPy 整数也行）；None 表示全部列。``True``、``False`` 不算位置，报 `TypeError`。
        column : list of Column, optional
            参与计算的列，优先于 *indicies*。
        norm_unit : str, optional
            结果的单位；不给时按自动规则（见类说明）。
        new_sample : bool, default: False
            True：结果作为一个新样品。
        norm_sample_idx : int, optional
            直接指定结果的样品号，优先于 *new_sample*。
        extended : bool, default: True
            True：结果累加到 ``result_dataset`` 并返回它；False：``result_dataset`` 换成只含这次结果的数据集并返回它，
            之前累加的结果不再保留。

        Returns
        -------
        DataSet
            每行的范数构成一列。启用累加时，结果包含同一变换器的历史计算列。

        Raises
        ------
        TypeError
            *order* 不是整数（小数、``bool``、字符串都不算）。
        ValueError
            *order* 为 0。

        Examples
        --------
        >>> zs = DataProcessLayer(data).select("Zs'(ohm)", "Zs''(ohm)").Selected_data
        >>> for sample in zs:
        ...     print(DataTransformer(sample).Norm(norm_unit='|Z|(ohm)').data[:3])
        """
        # 先查阶数再取数，失败时什么都不动；整数的判断和编号共用一条规则（bool 不算）
        if not _is_index(order):
            raise PlotlibTypeError('processor.norm_order_type', value=order, type=type(order).__name__)
        if order == 0:
            raise PlotlibValueError('processor.norm_order_zero')
        col_data, _, _, _ = self._resolve_input_data(column, indicies)
        norm_value = _row_norm(col_data, int(order))

        local_dataset, new_sample_idx = self._cal_pipe(
            column = column,
            indicies = indicies,
            input_data = norm_value,
            input_unit = norm_unit,
            input_sample_idx = norm_sample_idx,
            new_sample = new_sample
        )
        return self._commit(local_dataset, extended, new_sample_idx)

    def Reduce(
        self,
        how: Reduction | None,
        indicies: list[int] | int | None = None,
        column: list[Column] | None = None,
        extended: bool = True,
    ) -> DataSet:
        """
        将每个选定列汇总为一个值，保留输入列的名称、单位和样品号。

        跨样品的分组汇总见 `~plotlib.group.Group.reduce`。

        Parameters
        ----------
        how : str, callable or None
            汇总方式。计算前先提升到至少双精度，并忽略 NaN（拼接时补的 NaN），全是 NaN 的列结果为 NaN：

            - ``'mean'``、``'median'``、``'max'``、``'min'``：均值、中位数、最大值、最小值；
            - ``'first'``、``'last'``：第一个、最后一个有效值；
            - ``'std'``：样本标准差（``ddof=1``），有效值少于 2 个时为 NaN；
            - ``'sem'``：标准误差 ``std / √n``，*n* 是有效值个数；
            - 函数 ``f(values) -> 数``：*values* 是去掉 NaN 的一维数组；
            - None：每列至多一个有效值，原样取出；多于一个时报错。
        indicies : int or list of int, optional
            参与计算的列的位置（支持负数，NumPy 整数也行）；None 表示全部列。``True``、``False`` 不算位置，报 `TypeError`。
        column : list of Column, optional
            参与计算的列，优先于 *indicies*。
        extended : bool, default: True
            True：结果累加到 ``result_dataset`` 并返回它（之前累加过多行的结果时，返回的数据集仍有多行，
            本次新增的列只有第一行有值）；False：``result_dataset`` 换成只含这次结果的数据集并返回它，
            之前累加的结果不再保留。

        Returns
        -------
        DataSet
            本次汇总的每列一个值（一行）。``father_idx``、``initial_idx`` 记录输入列的来源位置。
            `~plotlib.dataset.DataSet` 按各样品的列顺序从 0 开始重编通道号。后续绘图须使用结果集的通道号。

        Raises
        ------
        ValueError
            *how* 是不认识的名字；*how* 为 None 而某列有多个有效值（信息里带样品和单位）。
        TypeError
            *how* 的类型不对；数据是复数；函数返回的不是一个数。

        Examples
        --------
        每个样品各通道的均值和标准差：

        >>> mean = DataTransformer(data).Reduce('mean')
        >>> std = DataTransformer(data).Reduce('std')

        只汇总原通道 1、2，再画柱状图（结果里它们是通道 0、1）：

        >>> chosen = [i for i, c in enumerate(data.ensure_updated().channel_idx) if c in (1, 2)]
        >>> means = DataTransformer(data).Reduce('mean', indicies=chosen)
        >>> DataPlotter(means).plot_bars([0, 1])
        """
        check_reduction(how)
        columns = self._input_columns(column, indicies)
        # 各列单独汇总，以支持来自不同数据集且行数不同的列。
        values = [reduce_values(col.data, how, where=tr('processor.where_sample', name=col.name, sample=col.sample_idx,
                                                         unit=col.unit))
                  for col in columns]
        local_dataset = DataSet()
        local_dataset.data = np.array([values]).reshape(1, len(columns))
        local_dataset.names = [col.name for col in columns]
        local_dataset.units = [col.unit for col in columns]
        local_dataset.sample_idx = [col.sample_idx for col in columns]
        local_dataset.father_idx = [col.local_idx for col in columns]     # 同 columns_to_dataset：记录来源位置
        local_dataset.initial_idx = [col.initial_idx for col in columns]
        local_dataset.update_attributes()

        if extended:
            self.result_dataset.expandata(local_dataset)
        else:
            self.result_dataset = local_dataset
        return self.result_dataset

    def _input_columns(self, column: list[Column] | None, indicies: list[int] | int | None) -> list[Column]:
        """参与计算的列（`Column` 视图），选法同 `_resolve_input_data`；读取前校验各自的数据集。"""
        if column is not None:
            for source in {id(col._dataset): col._dataset for col in column}.values():
                source.ensure_updated()
            return list(column)
        self.dataset.ensure_updated()
        if indicies is None:
            return list(self.column)
        idx = _index_list(indicies)
        return [self.column[i] for i in idx]


    def _cal_pipe(self,
        naming_func: Callable[[], TransformMetadata] | None = None,
        col_num: int = 1,
        column: list[Column] | None= None, 
        indicies: list[int] | int | None = None, 
        input_data: np.ndarray | None = None, 
        input_name: str | list[str] | None = None, 
        input_unit: str | None = None, 
        input_sample_idx: int | None = None, 
        new_sample: bool = False
        ):
        """
        合并计算结果的元数据并构建数据集，返回 ``(数据集, 自动分配的新样品号或 None)``。

        元数据优先采用 ``naming_func`` 的返回值，其次采用显式参数，最后使用自动生成的值。
        ``naming_func`` 改写了样品号时，自动分配的号照样交回，提交成功后同样推进计数（和改写前的行为一致）。
        """
        _, names, units, sample_idx = self._resolve_input_data(column, indicies)

        data_name = self._auto_naming(
            names_extracted=names,
            names_input=input_name,
            col_num=col_num
        )

        data_unit = self._auto_units(
            units_extracted=units,
            units_input=input_unit,
            col_num=col_num
        )

        data_sample_idx, allocated = self._auto_sample_idx(
            sample_idx_extracted=sample_idx,
            sample_idx_input=input_sample_idx,
            new_sample=new_sample
        )
        new_sample_idx = data_sample_idx if allocated else None

        if naming_func is not None:
            meta = naming_func()
            func_names = meta.get('names')
            func_units = meta.get('units')
            func_sample_idx = meta.get('sample_idx')
            
            if func_names is not None:
                data_name = func_names
            if func_units is not None:
                data_unit = func_units
            if func_sample_idx is not None:
                # 布尔值是 int 的子类，此处显式排除。
                if isinstance(func_sample_idx, bool) or not isinstance(func_sample_idx, int):
                    raise PlotlibTypeError('processor.naming_sample_idx', value=func_sample_idx)
                data_sample_idx = func_sample_idx
    
           
        
        local_dataset = DataSet().form_array(
            data = input_data,
            name = data_name,
            unit = data_unit,
            sample_idx = data_sample_idx,
            repeat_times = col_num
        )

        return local_dataset, new_sample_idx

    def _commit(self, local_dataset: DataSet, extended: bool, new_sample_idx: int | None) -> DataSet:
        """把这次的结果交给 ``result_dataset``（累加或替换），成功后才推进自动样品号的计数。

        累加违反数据集约定时 `DataSet.expandata` 报错并恢复原状，这里的计数也不动，失败的计算不占样品号。
        """
        if extended:
            self.result_dataset.expandata(local_dataset)
        else:
            self.result_dataset = copy.deepcopy(local_dataset)
        if new_sample_idx is not None:
            self._next_new_sample = new_sample_idx + 1
            self.num_samples += 1
        return self.result_dataset





    def _resolve_input_data(self, column, indicies):
        """
        取出参与计算的列：返回 ``(数据, 名字列表, 单位列表, 样品号列表)``。

        优先使用 *column*，其次按 *indicies* 选择列。两者均为 None 时选择全部列。
        读取前校验相关数据集，并返回数据副本供计算回调使用。
        """
        if column is not None:
            # 同一源数据集只需校验一次。
            for source in {id(col._dataset): col._dataset for col in column}.values():
                source.ensure_updated()
            # 逐行计算要求各列行数相同；来自不同数据集时可能不同，补 NaN 会悄悄改变计算结果，所以报错
            if len({len(col.data) for col in column}) > 1:
                rows = join(tr('processor.row_count_item', name=col.name, sample=col.sample_idx, unit=col.unit,
                               count=len(col.data)) for col in column)
                raise PlotlibValueError('processor.row_count_mismatch', rows=rows)
            col_data = np.array([col.data for col in column]).T
            names = [col.name for col in column]
            units = [col.unit for col in column]
            sample_idx = [col.sample_idx for col in column]
            return col_data, names, units, sample_idx

        if indicies is None:
            # 向计算回调提供副本，隔离原地修改。
            return self.data.copy(), list(self.names), list(self.units), list(self.sample_idx)

        # 允许 int / list[int] / tuple[int] / np.ndarray；int 也按列表处理：
        # 花式索引返回副本（不是视图），且负索引与 Python 一致（-1 = 最后一列）
        idx = _index_list(indicies)
        col_data = self.data[:, idx]
        names = [self.names[i] for i in idx]
        units = [self.units[i] for i in idx]
        sample_idx = [self.sample_idx[i] for i in idx]

        return col_data, names, units, sample_idx


    

    def _auto_naming(self,
        names_extracted,
        names_input = None,
        col_num: int = 1
          ):
        """
        使用 *names_input* 设置结果列名。单个字符串应用于全部结果列。
        省略时按类说明中的命名规则从 *names_extracted* 推导。
        """
        
        if isinstance(names_input, str):
            # 将单个名称应用于全部结果列。
            data_name = [names_input] * col_num
        elif names_input is not None:
            data_name = list(names_input)

        elif len(names_extracted) == 1:
            data_name = [f"{names_extracted[0]}"]*col_num
        elif len(set(names_extracted)) == 1:
            data_name = [f"Results_{i}_of_{names_extracted[0]}" for i in range(col_num)]
        else:
            data_name = [f"Results_{i}_of_" + "_".join(names_extracted)for i in range(col_num)]
        
        return data_name
    
    def _auto_units(self,
        units_extracted,
        units_input = None,
        col_num: int = 1
          ):
        """
        使用 *units_input* 设置所有结果列的单位。省略时沿用输入列的共同单位。
        输入单位不一致时，依次使用 ``unitless_0``、``unitless_1`` 等标签。
        """
        
        if units_input is not None:
            data_unit = [units_input]*col_num
                   
        elif len(set(units_extracted)) == 1:
            data_unit = [units_extracted[0]]*col_num
        else:
            data_unit = [f"unitless_{i}"for i in range(col_num)]
        
        return data_unit
    
    def _auto_sample_idx(self,
        sample_idx_extracted:list[int],
        sample_idx_input:int| None = None,
        new_sample: bool = False,
            ) -> tuple[int, bool]:
        """
        确定本次计算的结果样品号，返回 ``(样品号, 是否自动分配的新号)``。

        优先使用显式指定的 *sample_idx_input*。输入仅涉及一个样品且 *new_sample* 为假时，
        沿用输入的样品号。自动分配的新样品号避开当前源数据集、输入列、累计结果及本变换器已分配的样品号。
        这里只算出候选号、不推进计数；结果提交成功后由 `_commit` 推进，计算失败时不占号。
        """

        if sample_idx_input is not None:
            return sample_idx_input, False
        if not new_sample and len(set(sample_idx_extracted)) == 1:
            return sample_idx_extracted[0], False
        taken = [idx for idx in (*self.sample_idx, *sample_idx_extracted, *self.result_dataset.sample_idx)
                 if idx is not None]
        return max(self._next_new_sample, max(taken, default=-1) + 1), True
    
    
    
    @staticmethod
    def _get_datadim(data):
        """把计算结果整理成二维：标量（含 Python 的 int、float）变成 1 × 1，一维数组变成一列，二维原样返回。"""
        data = np.asarray(data)
        if data.ndim == 0:
            data = data.reshape(1, 1)
        elif data.ndim == 1:
            data = data.reshape(-1, 1)
        return data
    



    




    



        
