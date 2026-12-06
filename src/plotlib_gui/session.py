"""管理桌面程序的数据集、分组和绘图批次。

动作先完成校验及计算，再提交状态并发出变化通知。表单草稿和当前窗口等显示状态由界面维护。

模块分工：

- ``requests.py``：绘图设置（界面上一次绘图要填的全部内容）；
- ``records.py``：Session 里存的记录（数据集条目、绘图批次）；
- ``translate.py``：设置 → 库的调用（``draw_request``）；
- 本模块：``Session``，持有上面这些记录，通过动作修改、通过订阅通知。
"""

import copy
import os
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from numbers import Integral
from pathlib import Path
from typing import Literal, TypeIs, cast

import numpy as np

from plotlib.backends.matplotlib_backend import MatplotlibFigures
from plotlib.backends.plotly_backend import PlotlyFigures, PlotlyPages
from plotlib.dataloader import Dataloader
from plotlib.dataset import DataSet
from plotlib.errors import PlotlibRuntimeError, PlotlibValueError
from plotlib.figure_editor import FigureEditor, FigurePatch
from plotlib.group import Group
from plotlib.plot_spec import FigureRef

from .errors import DesktopKeyError, DesktopTypeError, DesktopValueError
from .records import (Batch, BatchProposal, BatchRecipe, DatasetEntry, DerivedSource, EditIssue, FigureEditOutcome,
                      FileSource, PageMismatch)
from .requests import BarRequest, CurveRequest, PlotRequest
from .translate import compose_pages, draw_request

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
        self._candidates: dict[str, _Candidate] = {}    # 等待确认的批次修改：确认标识 → 候选（每个批次至多一个）
        self._next_candidate = 1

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
        """
        按设置画一批图，追加为新批次，返回批次编号；成功后记为「上次提交的设置」。

        曲线图里没有标识的图层先分配 ``L1``、``L2``……（单图修改按标识找曲线），
        存进批次和「上次提交的设置」的是补好标识的设置。
        """
        # ① 先算好：取条目、快照分组、补图层标识、画图、拼出配方。库不接受这份设置时在这里报错，Session 都还没动
        entry = self.entry(request.dataset_id)
        groups_config = entry.groups.to_config()
        request, next_layer = _with_layer_ids(request, 1)
        figures, pages = draw_request(entry.dataset, entry.groups, request)
        batch_id = self._next_batch_id
        recipe = BatchRecipe(groups_config=groups_config, requests=(request,), next_layer=next_layer)
        # ② 再提交：批次放进 Session，编号用掉，记下「上次成功提交的设置」
        self.batches[batch_id] = Batch(id=batch_id, created=datetime.now(), recipe=recipe,
                                       figures=figures, pages=pages)
        self._next_batch_id += 1
        if isinstance(request, CurveRequest):
            self.last_curve = request
        else:
            self.last_bar = request
        # ③ 再通知
        self._notify('batches', batch_id)
        self._notify('request')
        return batch_id

    # 单图编辑：每张图维护独立的修改队列。

    def figure_editor(self, batch_id: int, ref: FigureRef) -> FigureEditor:
        """
        从批次 *batch_id* 的绘图记录与图 *ref* 的当前队列创建编辑器。

        编辑器供查询回填值和预检使用。提交改动经 `edit_figure` 更新会话记录。

        Raises
        ------
        KeyError
            没有这个批次，或批次里没有这张图（图键不在，或分图方式对不上）。
        """
        batch = self._batch(batch_id)
        editor = FigureEditor.from_figures(batch.figures, ref.key, batch.recipe.figure_patches.get(ref, ()))
        if editor.ref != ref:
            raise DesktopKeyError('error.session.figure_missing', batch_id=batch_id, kind=ref.kind, figure=ref.key)
        return editor

    def edit_figure(self, batch_id: int, revision: int, ref: FigureRef, patch: FigurePatch) -> FigureEditOutcome:
        """
        单图修改：校验 *patch* 能否追加到图 *ref* 的队列末尾，通过后重画这张图、换进结果容器。

        *revision* 是编辑窗口读取时的批次版本，和当前版本不同时不接受。成功后版本加一，旧图释放，
        Plotly 多页按批次的累积开关重新合成；累积合成失败时修改照常提交，失败的页和设置放进返回值和 ``Batch.page_mismatch``，
        ``Batch.pages`` 保留修改前的合成。接线层收到通知后把窗口换成新图。

        Raises
        ------
        ValueError
            版本过期；修改不合法（库报错，值里有 ``figure``、``target``、``field``）。失败时什么都不变、不通知。
        KeyError
            没有这个批次或这张图。
        """
        batch = self._current(batch_id, revision)
        editor = self.figure_editor(batch_id, ref)
        editor.apply(patch)
        return self._redraw_figure(batch, ref, editor)

    def undo_figure(self, batch_id: int, revision: int, ref: FigureRef) -> FigureEditOutcome:
        """撤销图 *ref* 的最后一项修改后重画，其余同 `edit_figure`；队列是空的时报错（库的 ``figure_editor.queue_empty``）。"""
        batch = self._current(batch_id, revision)
        editor = self.figure_editor(batch_id, ref)
        editor.undo()
        return self._redraw_figure(batch, ref, editor)

    def restore_figure(self, batch_id: int, revision: int, ref: FigureRef) -> FigureEditOutcome:
        """清空图 *ref* 的修改队列，回到批次画出的样子，其余同 `edit_figure`；队列本来就空时报错，和撤销一样。"""
        batch = self._current(batch_id, revision)
        editor = self.figure_editor(batch_id, ref)
        if not editor.patches:
            raise PlotlibRuntimeError('figure_editor.queue_empty', figure=ref.key)
        editor.restore()
        return self._redraw_figure(batch, ref, editor)

    def _current(self, batch_id: int, revision: int) -> Batch:
        """取批次，并确认编辑窗口读取时的版本 *revision* 还是当前版本。"""
        batch = self._batch(batch_id)
        if revision != batch.revision:
            raise DesktopValueError('error.session.revision_stale', batch_id=batch_id)
        return batch

    def _redraw_figure(self, batch: Batch, ref: FigureRef, editor: FigureEditor) -> FigureEditOutcome:
        """按 *editor* 的队列重画图 *ref*，换进容器、重新合成，再提交队列、版本加一、释放旧图、通知。"""
        # 先重画并组装候选结果。合成异常时释放新图，保留原批次。
        result = editor.draw()
        try:
            figures = batch.figures.replaced(ref.key, result.drawn)
            pages, mismatch = _compose(figures, batch.recipe.request, batch.pages)
        except BaseException:
            result.drawn.renderer.close(result.drawn)
            raise
        # 更新配方和结果后释放被替换的图，容器里的其他图继续使用。
        old = batch.figures[ref.key]
        patches = {target: queue for target, queue in batch.recipe.figure_patches.items() if target != ref}
        if editor.patches:
            patches[ref] = editor.patches
        batch.recipe = replace(batch.recipe, figure_patches=patches)
        batch.figures, batch.pages, batch.page_mismatch = figures, pages, mismatch
        batch.revision += 1
        old.renderer.close(old)
        # ③ 再通知
        self._notify('batches', batch.id)
        return FigureEditOutcome(skipped=result.skipped, mismatch=mismatch)

    # 批次编辑：预检候选及其单图修改，确认后提交设置栈。

    def propose_batch(self, batch_id: int, revision: int, request: PlotRequest) -> BatchProposal:
        """
        用新设置 *request* 重画整批：压进设置栈，新图层接着分配标识。

        先画出候选，在候选上重放各图的单图修改（批次的分组快照不变）。没有修改被跳过时直接提交，
        返回的 ``confirmation`` 为 None；否则候选留在 Session 里，返回确认标识和跳过清单，
        用 `commit_batch` 换上同一个候选或 `cancel_batch` 放弃。被跳过的修改仍留在各图的队列里。

        Raises
        ------
        ValueError
            版本过期；换了图的种类、数据集或后端（这些要新建批次）；设置不合法、或某张图仍在但单图修改在新批次上
            不合法（库报错）。失败时什么都不变、不通知，候选的图都已释放。
        KeyError
            没有这个批次，或它的数据集已删除。
        """
        batch = self._current(batch_id, revision)
        _check_batch_fixed(batch.recipe.request, request)
        request, next_layer = _with_layer_ids(request, batch.recipe.next_layer)
        return self._propose(batch, replace(batch.recipe, requests=(*batch.recipe.requests, request),
                                            next_layer=next_layer))

    def propose_batch_undo(self, batch_id: int, revision: int) -> BatchProposal:
        """撤销最后一次批次修改（去掉设置栈的最后一份），预检和提交同 `propose_batch`；只有一份设置时报错。"""
        batch = self._current(batch_id, revision)
        if len(batch.recipe.requests) < 2:
            raise DesktopValueError('error.session.batch_no_history', batch_id=batch_id)
        return self._propose(batch, replace(batch.recipe, requests=batch.recipe.requests[:-1]))

    def propose_batch_restore(self, batch_id: int, revision: int) -> BatchProposal:
        """回到首次绘图的设置，预检和提交同 `propose_batch`；单图队列不动。只有一份设置时报错。"""
        batch = self._current(batch_id, revision)
        if len(batch.recipe.requests) < 2:
            raise DesktopValueError('error.session.batch_no_history', batch_id=batch_id)
        return self._propose(batch, replace(batch.recipe, requests=batch.recipe.requests[:1]))

    def commit_batch(self, confirmation: str) -> None:
        """
        确认一次待确认的批次修改：换上预检时的同一个候选，不再重画；版本加一、旧图释放、通知一次。

        Raises
        ------
        KeyError
            没有这个确认标识（已确认、已取消，或批次已删除）。
        ValueError
            预检之后批次又改过（版本过期）；候选已释放，要重新预检。
        """
        candidate = self._candidates.get(confirmation)
        if candidate is None:
            raise DesktopKeyError('error.session.confirmation_missing')
        batch = self._batch(candidate.batch_id)
        if batch.revision != candidate.revision:
            del self._candidates[confirmation]
            _release(candidate.figures)
            raise DesktopValueError('error.session.revision_stale', batch_id=batch.id)
        del self._candidates[confirmation]
        self._install(batch, candidate)

    def cancel_batch(self, confirmation: str) -> None:
        """放弃一次待确认的批次修改，释放候选的图；标识已不在时什么也不做。批次不变、不通知。"""
        candidate = self._candidates.pop(confirmation, None)
        if candidate is not None:
            _release(candidate.figures)

    def candidate_figures(self, confirmation: str) -> MatplotlibFigures | PlotlyFigures:
        """读：待确认的批次修改画出的候选结果（确认后就是批次的结果）。没有这个标识时报 KeyError。"""
        candidate = self._candidates.get(confirmation)
        if candidate is None:
            raise DesktopKeyError('error.session.confirmation_missing')
        return candidate.figures

    def _propose(self, batch: Batch, recipe: BatchRecipe) -> BatchProposal:
        """画出 *recipe* 的候选、重放各图队列；没有跳过就提交，否则存下候选等确认（替换这批之前的候选）。"""
        # ① 先算好：按批次的分组快照画候选，再逐张重放单图队列。出错时释放候选的全部图，Session 还没动
        entry = self.entry(recipe.dataset_id)
        groups = Group(entry.dataset, copy.deepcopy(recipe.groups_config))     # Group 会原地整理传入的配置
        figures, pages = draw_request(entry.dataset, groups, recipe.request)
        issues: list[EditIssue] = []
        try:
            for ref, patches in recipe.figure_patches.items():
                editor = _editor_or_none(figures, ref, patches)
                if editor is None:
                    issues.append(EditIssue(ref=ref, target=('figure',), fields=(), reason='figure_missing'))
                    continue
                result = editor.draw()
                replaced = figures[ref.key]
                figures = figures.replaced(ref.key, result.drawn)
                replaced.renderer.close(replaced)
                issues.extend(EditIssue(ref=ref, target=skip.target, fields=skip.fields, reason=skip.reason,
                                        index=skip.index) for skip in result.skipped)
            pages, mismatch = _compose(figures, recipe.request, pages) if recipe.figure_patches else (pages, None)
        except BaseException:
            _release(figures)
            raise
        candidate = _Candidate(batch_id=batch.id, revision=batch.revision, recipe=recipe, figures=figures,
                               pages=pages, mismatch=mismatch)
        if not issues:
            self._install(batch, candidate)
            return BatchProposal(confirmation=None, issues=(), mismatch=mismatch)
        # ② 再提交：只存候选，批次不动、不通知；这批之前的候选作废
        self._drop_candidates(batch.id)
        confirmation = f'{batch.id}-{self._next_candidate}'
        self._next_candidate += 1
        self._candidates[confirmation] = candidate
        return BatchProposal(confirmation=confirmation, issues=tuple(issues), mismatch=mismatch)

    def _install(self, batch: Batch, candidate: _Candidate) -> None:
        """换上候选：配方、结果、合成，版本加一；释放旧图和这批其他的候选，再通知。"""
        # ② 再提交
        old = batch.figures
        batch.recipe, batch.figures = candidate.recipe, candidate.figures
        batch.pages, batch.page_mismatch = candidate.pages, candidate.mismatch
        batch.revision += 1
        _release(old)
        self._drop_candidates(batch.id)
        # ③ 再通知
        self._notify('batches', batch.id)

    def _drop_candidates(self, batch_id: int) -> None:
        """作废并释放批次 *batch_id* 的待确认候选。"""
        for confirmation in [key for key, candidate in self._candidates.items() if candidate.batch_id == batch_id]:
            _release(self._candidates.pop(confirmation).figures)

    def delete_batch(self, batch_id: int) -> None:
        """删除一批结果并释放它的图。接线层应先关掉这批图的窗口。"""
        self.delete_batches([batch_id])

    def delete_batches(self, batch_ids: Iterable[int]) -> None:
        """
        一次删除几批结果并释放它们的图，只通知一次。接线层应先关掉这些批次的窗口。

        Parameters
        ----------
        batch_ids : iterable of int
            要删的批次编号；重复的只算一次，为空时什么也不做。

        Raises
        ------
        KeyError
            有编号不存在。这时一批也不删、不通知。
        """
        # ① 先算好：去重，确认每批都在
        ids = list(dict.fromkeys(batch_ids))
        batches = [self._batch(batch_id) for batch_id in ids]
        if not batches:
            return
        # ② 再提交：移出 Session，再释放图（借了要还；每张图交给画它的后端，Plotly 的图不占资源，关闭什么也不做）
        for batch in batches:
            del self.batches[batch.id]
            _release(batch.figures)
            self._drop_candidates(batch.id)
        # ③ 再通知：只删一批时带它的编号，几批时为 None
        self._notify('batches', _single(ids))

    def rename_dataset(self, dataset_id: int, name: str) -> None:
        """给数据集改名：用 ``replace`` 换一个新条目。"""
        renamed = replace(self.entry(dataset_id), name=name)
        self.datasets[dataset_id] = renamed
        self._notify('datasets', dataset_id)

    def delete_dataset(self, dataset_id: int) -> None:
        """删除数据集。还被批次引用时拒绝：配方只记了编号，删了这批图就再也画不出来。"""
        self.delete_datasets([dataset_id])

    def delete_datasets(self, dataset_ids: Iterable[int]) -> None:
        """
        一次删除几个数据集，只通知一次。任何一个还被批次引用就整次拒绝，一个也不删。

        Parameters
        ----------
        dataset_ids : iterable of int
            要删的数据集编号；重复的只算一次，为空时什么也不做。

        Raises
        ------
        KeyError
            有编号不存在。
        ValueError
            有数据集还被批次引用。只有一个冲突时报 ``error.session.dataset_in_use`` （同单个删除），
            几个冲突时报 ``error.session.datasets_in_use``，列出冲突的数据集和引用它们的批次。
        """
        # ① 先算好：去重，确认都存在、都没有批次引用
        ids = list(dict.fromkeys(dataset_ids))
        for dataset_id in ids:
            self.entry(dataset_id)
        users = {dataset_id: [batch.id for batch in self.batches.values() if batch.recipe.dataset_id == dataset_id]
                 for dataset_id in ids}
        conflicts = {dataset_id: batches for dataset_id, batches in users.items() if batches}
        if len(conflicts) == 1:
            [(dataset_id, batches)] = conflicts.items()
            raise DesktopValueError('error.session.dataset_in_use', dataset_id=dataset_id, batches=batches)
        if conflicts:
            raise DesktopValueError('error.session.datasets_in_use', datasets=sorted(conflicts),
                                    batches=sorted(batch for batches in conflicts.values() for batch in batches))
        if not ids:
            return
        # ② 再提交（编号不会再分配出去）
        for dataset_id in ids:
            del self.datasets[dataset_id]
        # ③ 再通知：只删一个时带它的编号，几个时为 None
        self._notify('datasets', _single(ids))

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
        self.delete_groups(dataset_id, [name])

    def delete_groups(self, dataset_id: int, names: Iterable[str]) -> None:
        """
        一次删除一个数据集里的几个分组，只通知一次。剩下的分组保持原来的组序、样式和自定义字段。

        Parameters
        ----------
        dataset_id : int
        names : iterable of str
            要删的组名；重复的只算一次，为空时什么也不做。

        Raises
        ------
        KeyError
            数据集不存在。
        ValueError
            有组名不存在（库报错原样抛出）。这时一个分组也不删、不通知。
        """
        # ① 先算好：去重，确认每个组都在（读接口在组不存在时报库的 group.not_found）
        groups = self.entry(dataset_id).groups
        names = list(dict.fromkeys(names))
        for name in names:
            groups.options(name)
        if not names:
            return
        # ② 再提交：组都在，逐个删不会失败
        for name in names:
            groups.delete(name)
        # ③ 再通知
        self._notify('groups', dataset_id)

    def _batch(self, batch_id: int) -> Batch:
        try:
            return self.batches[batch_id]
        except KeyError:
            raise DesktopKeyError('error.session.batch_missing', batch_id=batch_id) from None


@dataclass
class _Candidate:
    """等待确认的批次修改：预检时的批次版本，以及画好的配方、结果、合成。确认时原样换上。"""

    batch_id: int
    revision: int
    recipe: BatchRecipe
    figures: MatplotlibFigures | PlotlyFigures
    pages: PlotlyPages | None
    mismatch: PageMismatch | None


def _editor_or_none(figures: MatplotlibFigures | PlotlyFigures, ref: FigureRef,
                    patches: tuple[FigurePatch, ...]) -> FigureEditor | None:
    """新批次里图 *ref* 的编辑器；图键不在或分图方式对不上（这张图消失了）时返回 None。"""
    if ref.key not in figures:
        return None
    editor = FigureEditor.from_figures(figures, ref.key, patches)
    return editor if editor.ref == ref else None


def _compose(figures: MatplotlibFigures | PlotlyFigures, request: PlotRequest,
             fallback: PlotlyPages | None) -> tuple[PlotlyPages | None, PageMismatch | None]:
    """
    换图后重新合成「全部页」，返回 ``(翻页结果, 累积合成失败的页和设置)``。

    累积合成因整张图层面的设置不同而失败时不报错：翻页结果用 *fallback* （修改前的，已过时），失败的页和设置放进第二项。
    """
    try:
        return compose_pages(figures, request), None
    except PlotlibValueError as error:
        if error.key != 'figures.page_mismatch':
            raise
        return fallback, PageMismatch(pages=tuple(cast(list, error.values['pages'])),
                                      fields=tuple(cast(list, error.values['fields'])))


def _check_batch_fixed(current: PlotRequest, request: PlotRequest) -> None:
    """批次编辑不能换图的种类（曲线、柱状）、数据集和后端：这些要新建批次。"""
    if (type(request) is not type(current) or request.dataset_id != current.dataset_id
            or request.backend != current.backend):
        raise DesktopValueError('error.session.batch_fixed')


def _release(figures: MatplotlibFigures | PlotlyFigures) -> None:
    """释放一个结果容器里的全部图（Plotly 的图不占资源，关闭什么也不做）。"""
    for drawn in figures.values():
        drawn.renderer.close(drawn)


def _single(ids: list[int]) -> int | None:
    """批量动作的通知编号：只涉及一个时是它的编号，涉及几个时为 None（收到的一方整体刷新）。"""
    return ids[0] if len(ids) == 1 else None


def _with_layer_ids(request: PlotRequest, next_layer: int) -> tuple[PlotRequest, int]:
    """
    给曲线设置里没有标识的图层分配 ``'L<编号>'``，返回 ``(补好的设置, 下一个编号)``。

    编号从 *next_layer* 起，并跳过设置里已有的 ``L`` 编号，不会和已有标识重复；柱状图没有图层，原样返回。
    已有的标识不在这里检查，写错的（空、``'#'`` 开头、重复）由库在画图时报错。
    """
    if not isinstance(request, CurveRequest):
        return request, next_layer
    taken = [int(layer.id[1:]) for layer in request.layers
             if layer.id is not None and layer.id[:1] == 'L' and layer.id[1:].isdigit()]
    number = max([next_layer - 1, *taken]) + 1
    layers = []
    for layer in request.layers:
        if layer.id is None:
            layer = replace(layer, id=f'L{number}')
            number += 1
        layers.append(layer)
    return replace(request, layers=tuple(layers)), number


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
