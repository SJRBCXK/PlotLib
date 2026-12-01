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
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Literal

from plotlib.dataloader import Dataloader
from plotlib.group import Group

from .records import Batch, BatchRecipe, DatasetEntry, FileSource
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
            raise KeyError(f"数据集 {dataset_id} 不存在（可能已被删除）") from None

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
            raise ValueError(f"还有 {len(users)} 批图用着数据集 {dataset_id}（批次 {users}），请先删除这些批次")
        # ② 再提交（编号不会再分配出去）
        del self.datasets[dataset_id]
        # ③ 再通知
        self._notify('datasets', dataset_id)

    def add_group(self, dataset_id: int, config: dict) -> None:
        """在数据集上新增分组，``config`` 写法同 ``Group.add``：``{组名: {'num': [...], ...}}``。"""
        # 库的 Group.add 自己就是「先校验全部、再修改」，失败时一个分组都不动；
        # 传副本，免得库原地整理配置时改到调用方的字典
        self.entry(dataset_id).groups.add(copy.deepcopy(config))
        self._notify('groups', dataset_id)

    def edit_group(self, dataset_id: int, name: str, changes: dict) -> None:
        """编辑一个分组：``changes`` 只放用户动过的字段，值为 None 表示重置（删掉这个键）。

        补丁打在原配置的副本上，没动过的字段（包括编辑器不认识的）原样保留，再整份交给 ``Group.set``。
        组名不变；改名另作动作。
        """
        groups = self.entry(dataset_id).groups
        # ① 先算好：在副本上打补丁（Group.set 收到 color=None 会报错，省略这个键才是恢复默认）
        config = {'num': groups.sample_ids(name), **groups.options(name)}
        for key, value in changes.items():
            if value is None:
                config.pop(key, None)
            else:
                config[key] = copy.deepcopy(value)
        # ② 再提交：Group.set 先校验再修改，失败时分组不变
        groups.set({name: config})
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
            raise KeyError(f"批次 {batch_id} 不存在（可能已被删除）") from None
