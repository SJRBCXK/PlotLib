"""管理桌面程序的数据集、分组和绘图批次。

动作先完成校验及计算，再提交状态并发出变化通知。表单草稿和当前窗口等显示状态由界面维护。

模块分工：

- ``requests.py``：绘图设置（界面上一次绘图要填的全部内容）；
- ``records.py``：Session 里存的记录（数据集条目、绘图批次）；
- ``translate.py``：设置 → 库的调用（``build_plotter``）；
- 本模块：``Session``，持有上面这些记录，通过动作修改、通过订阅通知。
"""

import copy
import os
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from datetime import datetime
from numbers import Integral
from pathlib import Path
from typing import Literal, TypeIs

import numpy as np

from plotlib.dataloader import Dataloader
from plotlib.dataset import DataSet
from plotlib.group import Group

from .errors import DesktopKeyError, DesktopTypeError, DesktopValueError
from .records import Batch, BatchRecipe, DatasetEntry, DerivedSource, FileSource
from .requests import BarRequest, CurveRequest, PlotRequest
from .translate import build_plotter

# ============================================================================
# Session：程序状态 + 动作 + 通知
# ============================================================================

type Topic = Literal['datasets', 'groups', 'batches', 'request']
type Listener = Callable[[Topic, int | None], None]


class Session:
    """程序状态的唯一主人。界面通过动作（方法）修改它，通过订阅得知它变了。

    每个动作按同一个顺序：**先算好**（在局部变量里准备新状态，库在这一步校验、报错，Session 不动）
    → **再提交**（全部成功后才写进字段）→ **再通知**（告诉订阅者哪部分、哪个编号变了）。
    失败时异常原样抛出，状态不变，也不通知。

    编号只增不减、删除后不重用，旧编号永远不会指到别的对象上。
    """

    def __init__(self):
        self.datasets: dict[int, DatasetEntry] = {}
        self.batches: dict[int, Batch] = {}
        self.last_curve: CurveRequest | None = None     # 上次成功提交的曲线图设置
        self.last_bar: BarRequest | None = None         # 上次成功提交的柱状图设置
        self._next_dataset_id = 1
        self._next_batch_id = 1
        self._listeners: list[Listener] = []

    # ------------------------------------------------------------------
    # 通知：名册 + 逐个调用（同 learning/gui/step5_observer.py）
    # ------------------------------------------------------------------

    def subscribe(self, listener: Listener) -> None:
        """登记一个听众，以 ``listener(话题, 编号)`` 调用；编号可能是 None（如 ``'request'``）。"""
        self._listeners.append(listener)

    def _notify(self, topic: Topic, item_id: int | None = None) -> None:
        for listener in self._listeners:
            listener(topic, item_id)

    def entry(self, dataset_id: int) -> DatasetEntry:
        """按编号取数据集条目；编号不存在（如已删除）时报错。"""
        try:
            return self.datasets[dataset_id]
        except KeyError:
            raise DesktopKeyError('error.session.dataset_missing', dataset_id=dataset_id) from None

    # ------------------------------------------------------------------
    # 动作
    # ------------------------------------------------------------------

    def load(self, path: str | os.PathLike, columns_per_sample: int) -> int:
        """读一个数据文件，新增一个数据集条目（分组为空），返回它的编号。"""
        # ① 先算好：读文件、建空分组、拼出条目。任何一步报错（文件读不了、列数不对），Session 都还没动
        dataset = Dataloader(columns_per_sample=columns_per_sample).load_data(path)
        dataset_id = self._next_dataset_id
        entry = DatasetEntry(id=dataset_id,
                             name=Path(path).name,
                             dataset=dataset,
                             groups=Group(dataset, {}),
                             source=FileSource(path=str(path), columns_per_sample=columns_per_sample))
        # ② 再提交：全部成功，才写进 Session（编号也在这时才用掉）
        self.datasets[dataset_id] = entry
        self._next_dataset_id += 1
        # ③ 再通知
        self._notify('datasets', dataset_id)
        return dataset_id

    def derive_dataset(self, parent_id: int, samples: Sequence[int],
                       groups: Mapping[str, Mapping] | None = None, *,
                       name: str | None = None, description: str = '重排') -> int:
        """
        按给定的样品顺序登记派生数据集，并可一并建立分组。

        每个样品保留全部通道。派生样品号从 0 按新顺序分配，列的 ``father_idx`` 指向父数据集中的列。

        Parameters
        ----------
        parent_id : int
            父数据集编号。
        samples : sequence of int
            要保留的父样品号，按派生数据集中的顺序排列。至少选一个样品，每个编号只能使用一次。
        groups : mapping or None, optional
            新分组配置。每组的 ``num`` 填本次选中的父样品号，可用单个整数、整数列表、元组、
            ``range`` 或 NumPy 整数数组。会话在配置副本中换算成员编号，保留组序、成员次序和样式。
            省略此参数或传入空映射时，新数据集的分组为空。
        name : str or None, optional
            派生数据集的显示名称。省略时沿用父数据集名称加「（重排）」。
        description : str, default '重排'
            来源说明。桌面接线层传入当前语言的文案。

        Returns
        -------
        int
            登记后的派生数据集编号。

        Raises
        ------
        KeyError
            父数据集不存在。
        ValueError
            样品清单为空、包含重复或不存在的样品号，分组引用了本次未选中的样品，或分组配置的取值无效。
        TypeError
            样品号不是整数（含布尔值），或分组配置中的字段类型无效。

        Notes
        -----
        样品和分组均校验成功后才登记，失败时会话保持原状。

        Examples
        --------
        选取父样品 2、0 后，父样品 0 在派生数据集中的新编号为 1。

        >>> derived_id = session.derive_dataset(parent_id, [2, 0], groups={"对照组": {"num": 0}})
        >>> session.entry(derived_id).groups.sample_ids("对照组")
        [1]
        """
        parent = self.entry(parent_id)
        # ① 先算好：校验样品号，取列组成新数据集，改写样品号；任何一步报错，Session 都还没动
        dataset = parent.dataset.ensure_updated()
        samples = list(samples)
        if not samples:
            raise DesktopValueError('error.session.reorder_empty')
        wrong_type = [sample for sample in samples if not _is_sample_id(sample)]
        if wrong_type:
            raise DesktopTypeError('error.session.sample_id_type', samples=wrong_type)
        samples = [int(sample) for sample in samples]
        available = set(dataset.sample_idx)
        missing = [sample for sample in samples if sample not in available]
        if missing:
            raise DesktopValueError('error.session.samples_missing', dataset_id=parent_id, samples=missing)
        repeated = sorted({sample for sample in samples if samples.count(sample) > 1})
        if repeated:
            raise DesktopValueError('error.session.samples_repeated', samples=repeated)
        positions = dataset.column_positions
        channels = sorted(set(dataset.channel_idx))
        picked = [(new, positions[(sample, channel)])
                  for new, sample in enumerate(samples) for channel in channels if (sample, channel) in positions]
        derived = DataSet().columns_to_dataset([dataset.column[col] for _, col in picked], extended=False)
        derived.sample_idx = [new for new, _ in picked]      # 平行列表直接改写，再统一检查
        derived.update_attributes()
        derived_groups = Group(derived, _renumbered_groups(groups or {}, samples))     # 库在这里校验分组
        dataset_id = self._next_dataset_id
        entry = DatasetEntry(id=dataset_id,
                             name=f'{parent.name}（重排）' if name is None else name,
                             dataset=derived,
                             groups=derived_groups,
                             source=DerivedSource(parent_id=parent_id, description=description))
        # ② 再提交
        self.datasets[dataset_id] = entry
        self._next_dataset_id += 1
        # ③ 再通知
        self._notify('datasets', dataset_id)
        if derived_groups.names:
            self._notify('groups', dataset_id)
        return dataset_id

    def plot(self, request: PlotRequest) -> int:
        """按设置画一批图，追加为新批次，返回批次编号；成功后记为「上次提交的设置」。"""
        # ① 先算好：取条目、快照分组、画图、拼出配方。库不接受这份设置时在这里报错，Session 都还没动
        entry = self.entry(request.dataset_id)
        groups_config = entry.groups.to_config()
        plotter = build_plotter(entry.dataset, entry.groups, request)
        batch_id = self._next_batch_id
        recipe = BatchRecipe(groups_config=groups_config, request=request)
        # ② 再提交：批次放进 Session，编号用掉，记下「上次成功提交的设置」
        self.batches[batch_id] = Batch(id=batch_id, created=datetime.now(), recipe=recipe,
                                       figures=plotter.figures, backend=plotter.backend)
        self._next_batch_id += 1
        if isinstance(request, CurveRequest):
            self.last_curve = request
        else:
            self.last_bar = request
        # ③ 再通知
        self._notify('batches', batch_id)
        self._notify('request')
        return batch_id

    def delete_batch(self, batch_id: int) -> None:
        """删除一批结果并释放它的图。接线层应先关掉这批图的窗口。"""
        # ① 先算好：确认有这批
        batch = self._batch(batch_id)
        # ② 再提交：移出 Session，再释放图（借了要还；Plotly 后端没有 close，图会自动回收）
        del self.batches[batch_id]
        close = getattr(batch.backend, 'close', None)
        if close is not None:
            for drawn in batch.figures.values():
                close(drawn)
        # ③ 再通知
        self._notify('batches', batch_id)

    def rename_dataset(self, dataset_id: int, name: str) -> None:
        """给数据集改名：用 ``replace`` 换一个新条目。"""
        renamed = replace(self.entry(dataset_id), name=name)
        self.datasets[dataset_id] = renamed
        self._notify('datasets', dataset_id)

    def delete_dataset(self, dataset_id: int) -> None:
        """删除数据集。还被批次引用时拒绝：配方只记了编号，删了这批图就再也画不出来。"""
        # ① 先算好：确认存在、没有批次引用
        self.entry(dataset_id)
        users = [batch.id for batch in self.batches.values() if batch.recipe.dataset_id == dataset_id]
        if users:
            raise DesktopValueError('error.session.dataset_in_use', dataset_id=dataset_id, batches=users)
        # ② 再提交（编号不会再分配出去）
        del self.datasets[dataset_id]
        # ③ 再通知
        self._notify('datasets', dataset_id)

    def replace_groups(self, dataset_id: int, config: Mapping[str, Mapping], *, base: Mapping[str, Mapping]) -> None:
        """
        用一份完整配置整体替换数据集的分组，供编组工作台一次保存增、删、改名、改成员、改样式和调组序。

        Parameters
        ----------
        dataset_id : int
        config : mapping
            ``{组名: {'num': [...], 样式与自定义字段...}}``，组序即字典顺序。工作台要传回每组的完整配置，
            它不认识的字段也原样带回，这里不做合并。
        base : mapping
            工作台载入时的分组配置（``Group.to_config()`` 的结果）。

        Raises
        ------
        ValueError
            当前分组与 *base* 不一致（含组序），即工作台打开期间分组在别处改过；或配置无效（库报错原样抛出）。
            失败时分组不变、不通知。
        """
        entry = self.entry(dataset_id)
        # ① 先算好：底稿按有序列表比较（字典相等不看键序），再用副本整份建一个新 Group，库在这里校验
        if list(entry.groups.to_config().items()) != list(base.items()):
            raise DesktopValueError('error.session.groups_changed')
        groups = Group(entry.dataset, copy.deepcopy({name: dict(options) for name, options in config.items()}))
        # ② 再提交：换成新条目（和改名一样），旧批次存的是配置快照，不受影响
        self.datasets[dataset_id] = replace(entry, groups=groups)
        # ③ 再通知
        self._notify('groups', dataset_id)

    def delete_group(self, dataset_id: int, name: str) -> None:
        """删除一个分组。"""
        self.entry(dataset_id).groups.delete(name)
        self._notify('groups', dataset_id)

    def _batch(self, batch_id: int) -> Batch:
        try:
            return self.batches[batch_id]
        except KeyError:
            raise DesktopKeyError('error.session.batch_missing', batch_id=batch_id) from None


def _renumbered_groups(groups: Mapping[str, Mapping], samples: list[int]) -> dict:
    """将配置副本的父样品号换算为样品在 *samples* 中的位置。

    所有合法的 ``num`` 写法统一换算为新编号列表，并检查成员均已入选。
    缺失或类型无效的字段仍由 ``Group`` 校验。
    """
    position = {sample: new for new, sample in enumerate(samples)}
    config = {}
    for name, options in groups.items():
        options = copy.deepcopy(dict(options))
        parents = _parent_samples(options.get('num'))
        if parents is not None:
            outside = [s for s in parents if s not in position]
            if outside:
                raise DesktopValueError('error.session.samples_outside_reorder', name=name, samples=outside)
            options['num'] = [position[s] for s in parents]
        config[name] = options
    return config


def _parent_samples(num: object) -> list[int] | None:
    """``Group`` 认得的 ``num`` 写法转成样品号列表；认不得时返回 ``None``。"""
    if _is_sample_id(num):
        return [int(num)]
    if isinstance(num, (list, tuple, range, np.ndarray)) and all(_is_sample_id(s) for s in num):
        return [int(s) for s in num]
    return None


def _is_sample_id(value: object) -> TypeIs[Integral]:
    """整数（含 NumPy 整数）才是样品号；``bool`` 不算（``True`` 会被当成样品 1）。"""
    return isinstance(value, Integral) and not isinstance(value, bool)
