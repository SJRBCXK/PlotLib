"""管理桌面程序的数据集、分组和绘图批次。

动作先完成校验及计算，再提交状态并发出变化通知。表单草稿和当前窗口等显示状态由界面维护。

模块分工：

- ``requests.py``：绘图设置（界面上一次绘图要填的全部内容）；
- ``records.py``：Session 里存的记录（数据集条目、绘图批次）；
- ``translate.py``：设置 → 库的调用（``draw_request``）；
- 本模块：``Session``，持有上面这些记录，通过动作修改、通过订阅通知；
- ``project.py``：工程文件的读写，会话只给出和换入内容，不认识文件。
"""

import copy
import os
import warnings
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime
from numbers import Integral
from pathlib import Path
from typing import Any, Literal, TypeIs, cast

import numpy as np

from plotlib.backends.matplotlib_backend import MatplotlibFigures
from plotlib.backends.plotly_backend import PlotlyFigures, PlotlyPages
from plotlib.combine import combine
from plotlib.dataloader import Dataloader
from plotlib.compute import (onset_details, operations, point_offsets, points, resampled_channels, run_operation,
                             sample_views)
from plotlib.dataset import DataSet, _require_dataset
from plotlib.editdataset import crop_rows, pick_samples
from plotlib.errors import PlotlibRuntimeError, PlotlibValueError, PlotlibWarning
from plotlib.figure_editor import FigureEditor, FigurePatch
from plotlib.formula import Formula, formula_catalog, parse_formula, run_formula
from plotlib.formula_layers import FormulaLayer, same_x, x_difference
from plotlib.group import Group
from plotlib.operators import UniformGrid, uniform_grid
from plotlib.plot_spec import FigureRef
from plotlib.selection import Selection

from .editdataset import EditStep, anchored, display_step
from .errors import DesktopKeyError, DesktopTypeError, DesktopValueError, FormulaScopeError
from .records import (Batch, BatchDrawing, BatchFailure, BatchProposal, BatchRecipe, ComputePreview, DatasetEntry,
                      DerivedSource, EditIssue, FigureEditOutcome, FigureEntry, FileSource, OnsetPreview, PageMismatch,
                      PreparedProject, ProjectContent, SavedBatch, XOverview, XSample)
from .requests import (BarRequest, CombineStep, ComputeRequest, ComputeScope, CurveRequest,
                       FormulaRowsStep, FormulaStep,
                       OperationStep, PerSampleValues, PlotRequest, PointOffsets, ValueRange, combine_step_formula,
                       method_setting, uses_groups)
from .translate import compose_pages, draw_request

# ============================================================================
# Session：程序状态 + 动作 + 通知
# ============================================================================

type Topic = Literal['datasets', 'groups', 'batches', 'entries', 'request']

_CHECK_VALUES = 1_000_000           # 数据集超过这么多个数时，即时检查先只算开头几行
_CHECK_ROWS = 16
type Listener = Callable[[Topic, int | None], None]


def default_scheme_name(n: int) -> str:
    """第 *n* 套分组方案的默认名。桌面接线层改传当前语言的文案，Session 自己不认界面语言。"""
    return f'分组方案 {n}'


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
        self._changed = False

    # ------------------------------------------------------------------
    # 通知：名册 + 逐个调用（同 learning/gui/step5_observer.py）
    # ------------------------------------------------------------------

    def subscribe(self, listener: Listener) -> None:
        """登记一个听众，以 ``listener(话题, 编号)`` 调用；编号可能是 None（如 ``'request'``）。"""
        self._listeners.append(listener)

    def _notify(self, topic: Topic, item_id: int | None = None) -> None:
        if topic != 'request':          # 记住上次的绘图设置不存进工程，不算改动
            self._changed = True
        self._tell(topic, item_id)

    def _tell(self, topic: Topic, item_id: int | None = None) -> None:
        for listener in self._listeners:
            listener(topic, item_id)

    # ------------------------------------------------------------------
    # 工程：取出要存的内容，换入打开的内容
    # ------------------------------------------------------------------

    @property
    def changed(self) -> bool:
        """上次 `mark_saved` 或 `replace` 之后改过没有。撤销回原样也算改过，不做比较。"""
        return self._changed

    def mark_saved(self) -> None:
        """保存成功后清除修改标记，保留撤销历史，不发送会话通知。"""
        self._changed = False

    def content(self) -> ProjectContent:
        """提取当前生效的数据和批次设置，供工程写入使用。

        返回值引用会话中的数据集和配方，应在会话再次修改前写入。
        图形对象与撤销历史只在本次会话中保留。
        """
        return ProjectContent(
            datasets=tuple(self.datasets.values()),
            batches=tuple(SavedBatch(id=batch.id, created=batch.created,
                                     recipe=replace(batch.recipe, requests=(batch.recipe.request,)),
                                     name=batch.name, entries=batch.entries, pages_name=batch.pages_name)
                          for batch in self.batches.values()),
            next_dataset_id=self._next_dataset_id, next_batch_id=self._next_batch_id)

    @classmethod
    def prepare(cls, content: ProjectContent) -> PreparedProject:
        """
        在当前会话之外逐批重绘。单批失败时将原因记入 ``failures``，继续处理其余批次。

        Parameters
        ----------
        content : ProjectContent
            `~plotlib_gui.project.read_project` 读出的内容；新建工程时传空的 ``ProjectContent()``。

        Returns
        -------
        PreparedProject
            交给 `replace` 换入；不用时调用它的 ``release``。
        """
        datasets = {entry.id: entry.dataset for entry in content.datasets}
        batches: list[Batch] = []
        failures: list[BatchFailure] = []
        try:
            for saved in content.batches:
                dataset_id = saved.recipe.dataset_id
                try:
                    if dataset_id not in datasets:
                        raise DesktopKeyError('error.session.dataset_missing', dataset_id=dataset_id)
                    drawing, _ = cls._draw_recipe(saved.recipe, datasets[dataset_id])
                except Exception as error:
                    failures.append(BatchFailure(saved, error))
                    continue
                batches.append(Batch(id=saved.id, created=saved.created, recipe=saved.recipe, drawing=drawing,
                                     name=saved.name, entries=saved.entries, pages_name=saved.pages_name))
        except BaseException:
            PreparedProject(content, tuple(batches)).release()
            raise
        return PreparedProject(content, tuple(batches), tuple(failures))

    def replace(self, prepared: PreparedProject) -> None:
        """
        换成打开的工程：原有的数据集、批次和待确认的修改全部丢掉，图释放。换完算没改过。

        会话还是同一个，订阅照旧。接线层应先关掉原有的图窗和对话框。上次提交的绘图设置取最后一批同类图的。
        通知 ``'datasets'``、``'groups'``、``'batches'``、``'request'`` 各一次，编号都是 None。

        Parameters
        ----------
        prepared : PreparedProject
            `prepare` 画好的内容，换入后由会话释放。
        """
        old = [batch.drawing for batch in self.batches.values()]
        old += [candidate.drawing for candidate in self._candidates.values()]
        self.datasets = {entry.id: entry for entry in prepared.content.datasets}
        self.batches = {batch.id: batch for batch in prepared.batches}
        self._next_dataset_id = prepared.content.next_dataset_id
        self._next_batch_id = prepared.content.next_batch_id
        self._candidates = {}
        requests = [batch.recipe.request for batch in prepared.batches]
        self.last_curve = next((request for request in reversed(requests) if isinstance(request, CurveRequest)), None)
        self.last_bar = next((request for request in reversed(requests) if isinstance(request, BarRequest)), None)
        self._changed = False
        try:
            for topic in ('datasets', 'groups', 'batches', 'request'):
                self._tell(topic)
        finally:
            for drawing in old:
                drawing.release()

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
        """读一个数据文件，新增一个数据集条目（没有分组方案），返回它的编号。"""
        # ① 先算好：读文件、拼出条目。任何一步报错（文件读不了、列数不对），Session 都还没动
        dataset = Dataloader(columns_per_sample=columns_per_sample).load_data(path)
        dataset_id = self._next_dataset_id
        entry = DatasetEntry(id=dataset_id,
                             name=Path(path).name,
                             dataset=dataset,
                             schemes={},
                             source=FileSource(path=str(path), columns_per_sample=columns_per_sample))
        # ② 再提交：全部成功，才写进 Session（编号也在这时才用掉）
        self.datasets[dataset_id] = entry
        self._next_dataset_id += 1
        # ③ 再通知
        self._notify('datasets', dataset_id)
        return dataset_id

    def derive_dataset(self, parent_id: int, samples: Sequence[int],
                       groups: Mapping[str, Mapping] | None = None, *,
                       name: str | None = None, description: str = '重排',
                       scheme_name: Callable[[int], str] = default_scheme_name) -> int:
        """
        按给定的样品顺序登记派生数据集，并可一并建立一套分组方案。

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
            非空时存成新数据集的第一套分组方案；省略此参数或传入空映射时，新数据集没有分组方案。
        name : str or None, optional
            派生数据集的显示名称。省略时沿用父数据集名称加「（重排）」。
        description : str, default '重排'
            来源说明。桌面接线层传入当前语言的文案。
        scheme_name : callable, default default_scheme_name
            由编号 ``n`` 生成分组方案名，这里用 ``n=1``。桌面接线层传入当前语言的文案。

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
        样品和分组均校验成功后才登记，失败时会话保持原状。派生结果另存为独立数据集，父数据集删除后仍可使用。

        Examples
        --------
        在仓库根目录运行。按父样品 1、0 的顺序派生后，父样品 0 在派生数据集中的新编号为 1。

        >>> from plotlib_gui.session import Session
        >>> session = Session()
        >>> parent_id = session.load("docs/api/examples/two-samples.csv", columns_per_sample=4)
        >>> derived_id = session.derive_dataset(parent_id, [1, 0], groups={"对照组": {"num": [0]}})
        >>> session.entry(derived_id).schemes["分组方案 1"].sample_ids("对照组")
        [1]
        """
        parent = self.entry(parent_id)
        # ① 先算好：校验样品号，取列组成新数据集，改写样品号；任何一步报错，Session 都还没动
        dataset = parent.dataset.ensure_updated()
        samples = list(samples)
        if not samples:
            raise DesktopValueError('error.session.reorder_empty')
        samples = _checked_samples(parent_id, dataset, samples)
        derived = pick_samples(anchored(dataset), samples)      # 套壳后父列就是父数据集里的列位置
        derived_groups = Group(derived, _renumbered_groups(groups or {}, samples))     # 库在这里校验分组
        dataset_id = self._next_dataset_id
        entry = DatasetEntry(id=dataset_id,
                             name=f'{parent.name}（重排）' if name is None else name,
                             dataset=derived,
                             schemes={scheme_name(1): derived_groups} if derived_groups.names else {},
                             source=DerivedSource(parent_id=parent_id, description=description))
        # ② 再提交
        self.datasets[dataset_id] = entry
        self._next_dataset_id += 1
        # ③ 再通知
        self._notify('datasets', dataset_id)
        if derived_groups.names:
            self._notify('groups', dataset_id)
        return dataset_id

    def preview_compute(self, request: ComputeRequest, *, all_name: str = '全部') -> ComputePreview:
        """
        按计算设置用完整输入试算，不登记、不通知、不占编号。

        试算使用完整输入。提交时 `compute_dataset` 会重新计算，不读取已经显示或筛选过的试算数据。

        Parameters
        ----------
        request : ComputeRequest
            计算设置。
        all_name : str, default '全部'
            结果是全部一个样品时的名字，同 `compute_dataset`。

        Returns
        -------
        ComputePreview
            完整结果、计算生成列在结果中的位置、每个样品的实际结果行数，以及这些结果列的非有限值统计。
            同一样品同一行有多个非有限值时只计一行，拼接填充行不计入。
            还列出提交时会先插值到等距网格的（样品, 源通道），见 `plotlib.resampled_channels`；公式步骤为空。
            有单一来源的结果列另给出源通道号（来自 ``father_idx``）。
            输入中间有缺测时列出（样品, 源通道, 行数），取自库在计算后发出的 `plotlib.PlotlibWarning`，
            提醒在这里接住、不外漏；公式只统计用到的通道。
            按 X 裁行的偏移按样品给时（包括从点结果换来的），列出各样品实际用的偏移。
            还给出结果是哪一层，以及分组计算里没编组、没参与的样品。

        Raises
        ------
        KeyError, ValueError, TypeError
            同 `compute_dataset`。
        """
        request = self._resolved(request)
        done = self._computed(request, all_name, measure=True)
        parent, samples = self._compute_input(request)
        grouped = _groups_only(request)
        members = {sample for _, own in request.groups for sample in own}
        return ComputePreview(dataset=done.dataset, new_columns=done.new_columns, sample_rows=done.sample_rows,
                              nonfinite=_nonfinite_rows(done.dataset, done.new_columns, done.sample_rows),
                              source=parent, resampled=self._resampled(request),
                              source_channels=_source_channels(done.dataset, done.new_columns, parent),
                              gaps=done.gaps, offsets=_sample_offsets(request.step), layer=done.layer,
                              omitted=tuple(sample for sample in samples if sample not in members) if grouped else (),
                              outside=_outside_y(request, parent, [s for s in samples if not grouped or s in members]))

    def check_compute(self, request: ComputeRequest) -> None:
        """
        即时检查公式或成套方法的设置能不能算，不能算时报错；只读，不登记、不通知。

        规则和报错都取自真正的计算，这里不另写。数据多时先只算开头几行：通过就返回，
        报错再用完整数据确认一次，所以报出来的错误都是真的；只在后面的行才出现的问题（如后半段 X 不一致）留给试算。

        Parameters
        ----------
        request : ComputeRequest
            计算设置，步骤是公式或成套方法。

        Raises
        ------
        KeyError, ValueError, TypeError
            同 `compute_dataset`；步骤是登记的计算时为 TypeError。
        """
        request = self._resolved(request)
        step = request.step
        if isinstance(step, OperationStep):
            raise TypeError('check_compute 只检查公式和成套方法')
        dataset, samples = self._taking_part(request)
        if dataset.data.size > _CHECK_VALUES:
            try:
                _computed_together(request, step, _first_rows(dataset, _CHECK_ROWS), samples, '')
                return
            except Exception:                           # 行数太少也可能算不了，用完整数据再算一次才算数
                pass
        _computed_together(request, step, dataset, samples, '')

    def x_overview(self, dataset_id: int, samples: Sequence[int] | None = None, *,
                   x: int | Literal['index'] | None = 0, span: ValueRange | None = None,
                   x_tolerance: float | None = None, group_scheme: str | None = None) -> XOverview:
        """
        计算前看一眼各样品的 X：行数、范围、点间隔，以及和第一个样品差多少、按当前设置能不能逐行算；只读，不通知。

        不看用什么方法、算哪些通道，所以这些还没选时也能用。范围里没有点的样品照样列出，行数为 0；
        缺 X 通道的样品没有范围，也不裁。

        Parameters
        ----------
        dataset_id : int
            数据集编号。
        samples : sequence of int or None, optional
            参与计算的样品号，None 是全部，按样品号排序。
        x : int, 'index' or None, default 0
            X 通道号，``'index'`` 是行序号，None 是没选。
        span : ValueRange or None, optional
            限定的范围；按 Y 限定时行不变，这里不起作用。
        x_tolerance : float or None, optional
            X 允许的误差，None 是只看行数，同 `ComputeRequest`。
        group_scheme : str or None, optional
            按哪套分组方案看，给了就按组列出编了组的样品。

        Returns
        -------
        XOverview
            各样品的概况和共有的一段 X。

        Raises
        ------
        KeyError, ValueError, TypeError
            数据集、样品或方案不存在；范围写错（库报错）。
        """
        entry = self.entry(dataset_id)
        dataset, chosen = self._chosen(dataset_id, samples)
        batches: list[tuple[str | None, list[int]]] = [(None, chosen)]
        if group_scheme is not None:
            groups = entry.schemes[self._scheme(entry, group_scheme)]
            batches = [(name, [s for s in groups.sample_ids(name) if s in chosen]) for name in groups.names]
        channels = dataset.column_positions
        listed = list(dict.fromkeys(sample for _, own in batches for sample in own))
        have = [sample for sample in listed if x is None or isinstance(x, str) or (sample, x) in channels]
        cropped = _cropped(dataset, have, span, x)
        found = {sample: _x_values(cropped, sample, x if sample in have else None) for sample in listed}
        overview, first = [], None
        for name, own in batches:
            head = None
            for sample in own:
                rows, values = found[sample]
                first = first or found[sample]
                head = head or found[sample]
                low, high, step = _x_shape(values)
                overview.append(XSample(sample, name, rows, low, high, step,
                                        *_x_match(first, (rows, values), x_tolerance),
                                        *_x_match(head, (rows, values), x_tolerance)))
        lows, highs = [item.low for item in overview], [item.high for item in overview]
        common = None
        if overview and None not in lows and None not in highs:
            start, stop = max(cast(list[float], lows)), min(cast(list[float], highs))
            common = (start, stop) if start <= stop else None
        return XOverview(tuple(overview), common)

    def _taking_part(self, request: ComputeRequest) -> tuple[DataSet, list[int]]:
        """公式和成套方法实际用的输入：按组计算时只留编了组的样品，再裁到限定的范围；有样品一行都不剩时报错。"""
        dataset, samples = self._compute_input(request)
        if _groups_only(request):
            members = {sample for _, own in request.groups for sample in own}
            samples = [sample for sample in samples if sample in members] or samples
        if request.range is None or request.range.by == 'y':
            return dataset, samples
        cropped = _cropped(dataset, samples, request.range, request.x)
        empty = [sample for sample in samples if not _valid_rows(cropped, sample)]
        if empty:
            raise DesktopValueError('error.session.range_empty', samples=', '.join(map(str, empty)))
        return cropped, samples

    def _resampled(self, request: ComputeRequest) -> tuple[tuple[int, int], ...]:
        """提交时会插值到等距网格的（样品, 源通道）；公式不在这里统计。"""
        step = request.step
        if not isinstance(step, OperationStep):
            return ()
        dataset, samples = self._compute_input(request)
        columns = _channel_columns(request.dataset_id, dataset, samples, step.channels)
        return resampled_channels(Selection(dataset, columns), step.name, x=step.x, **_library_params(step.params))

    def _resolved(self, request: ComputeRequest) -> ComputeRequest:
        """
        计算前把对别的记录的引用换成快照：分组方案换成组和成员（见 `_with_groups`），
        参数里的 `PointOffsets` 换成按样品的偏移 `PerSampleValues`；没有引用时原样返回。

        点结果用库的 `plotlib.points` 核对确实是这个数据集的点（对不上时库报错），`plotlib.point_offsets`
        取各样品第一个点的 x。快照只留这次计算的样品，按样品顺序；点结果里没有的样品不写，交给库报错；
        没检出记为 None。派生记录存的就是换好的设置，不依赖点结果数据集；快照旁边记下原来的引用，只用于显示来源。
        """
        step = request.step
        if not isinstance(step, OperationStep):
            return self._with_groups(request, step)
        if not any(isinstance(value, PointOffsets) for _, value in step.params):
            return request
        dataset, samples = self._compute_input(request)
        params = []
        for name, value in step.params:
            if isinstance(value, PointOffsets):
                offsets = point_offsets(points(self.entry(value.dataset_id).dataset, dataset), value.channel)
                value = PerSampleValues(tuple((sample, None if np.isnan(offsets[sample]) else offsets[sample])
                                              for sample in samples if sample in offsets), source=value)
            params.append((name, value))
        return replace(request, step=replace(step, params=tuple(params)))

    def _with_groups(self, request: ComputeRequest,
                     step: FormulaStep | FormulaRowsStep | CombineStep) -> ComputeRequest:
        """
        公式和成套方法用到分组时，按方案名填好组和成员的快照；已经有快照的照旧。没用到分组时去掉方案名。
        从分组窗口来的公式总要方案，因为只算编了组的样品。公式的写法超出所在窗口时在这里报错，见 `check_scope`。

        派生记录存的就是填好的设置，方案以后改名、改成员或删除都不影响它。
        """
        grouped = _groups_only(request)
        if not isinstance(step, CombineStep):
            parsed = _parsed(step)
            check_scope(parsed, request.scope)
            if request.y_range is not None:
                raise DesktopValueError('error.session.range_y_formula')
            grouped = (grouped or parsed.uses_groups
                       or (parsed.uses_order and request.scope is None and request.group_scheme is not None))
        if not grouped:
            return replace(request, group_scheme=None, groups=())
        if request.groups:
            return request
        if request.group_scheme is None:
            raise DesktopValueError('error.session.compute_scheme_required')
        entry = self.entry(request.dataset_id)
        groups = entry.schemes[self._scheme(entry, request.group_scheme)]
        return replace(request, groups=tuple((name, tuple(groups.sample_ids(name))) for name in groups.names))

    def compute_dataset(self, request: ComputeRequest, *, name: str | None = None, description: str = '计算',
                        all_name: str = '全部') -> int:
        """
        按计算设置从父数据集算出一个子数据集并登记，返回它的编号。

        登记的计算（`OperationStep`）只用所选样品的所选通道。公式步骤可引用所选样品的全部原通道，
        分行公式仅将指定输出追加为结果列。使用 ``y`` 时，每个套用通道单独执行一次公式。
        追加方式的结果保留所选样品的全部原通道，新列接在后面；提取方式只留结果。
        样品号不变时，父数据集的分组方案复制一份给子数据集，之后两边各自独立；没参与计算的样品从组里去掉，空了的组和方案不留。
        每组或全部一个样品的结果样品号从 0 重编，没有分组方案。
        来源记下这份设置（``DerivedSource.compute``），数据算完就固定，不随父数据集变。

        Parameters
        ----------
        request : ComputeRequest
            计算设置。
        name : str or None, optional
            子数据集的显示名称；省略时为父数据集名称加「（说明）」。
        description : str, default '计算'
            来源说明，如「计算：归一化」。桌面接线层传入当前语言的文案。
        all_name : str, default '全部'
            结果是全部一个样品时的名字，由桌面接线层传入当前语言的文案。

        Returns
        -------
        int
            登记后的子数据集编号。

        Raises
        ------
        KeyError
            父数据集或分组方案不存在；公式用到所选样品没有的通道。
        ValueError
            样品清单为空、重复或不存在；登记的计算、成套方法没选通道或所选样品缺这些通道；用到分组却没选方案；
            计算名、参数、x 或公式写错，几条曲线的 X 不一致，某一组不合格（库报错）。
        TypeError
            样品号或通道号不是整数（含布尔值）；参数类型不对（库报错）。

        Notes
        -----
        先算好再登记，失败时会话保持原状、不通知、不占编号。
        库在计算后发的输入中间缺测提醒在这里接住，不打到控制台；要看明细用 `preview_compute`。
        """
        parent = self.entry(request.dataset_id)
        # ① 先算好：样品、通道由这里检查，计算本身由库检查；任何一步报错，Session 都还没动
        request = self._resolved(request)               # 点结果、分组方案的引用换成快照，派生记录存换好的设置
        done = self._computed(request, all_name)
        numbers = {sample: sample for sample in done.dataset.sample_idx} if done.layer == 'sample' else {}
        schemes = _kept_schemes(parent.schemes, done.dataset, numbers)
        dataset_id = self._next_dataset_id
        entry = DatasetEntry(id=dataset_id,
                             name=f'{parent.name}（{description}）' if name is None else name,
                             dataset=done.dataset,
                             schemes=schemes,
                             source=DerivedSource(parent_id=request.dataset_id, description=description,
                                                  compute=request))
        # ② 再提交
        self.datasets[dataset_id] = entry
        self._next_dataset_id += 1
        # ③ 再通知
        self._notify('datasets', dataset_id)
        if entry.schemes:
            self._notify('groups', dataset_id)
        return dataset_id

    def add_result_dataset(self, parent_id: int, dataset: DataSet, *, name: str, same_samples: bool,
                           description: str = '分析结果') -> int:
        """
        登记别的程序算好的结果（如寻峰与拟合），返回编号。来源只记父编号和说明，不能凭它重算。

        Parameters
        ----------
        parent_id : int
            分析的是哪个数据集；它此刻可以已经删掉。
        dataset : DataSet
            结果。
        name : str
            显示名称。
        same_samples : bool
            样品号是否沿用父数据集。沿用时复制父数据集的分组方案，规则同 `compute_dataset`；不沿用时没有分组方案。
        description : str, default '分析结果'
            来源说明，桌面接线层传入当前语言的文案。

        Returns
        -------
        int
            登记后的编号。

        Raises
        ------
        TypeError
            *dataset* 不是数据集，或是输出表。
        RuntimeError
            数据集不一致（库报错）。

        Notes
        -----
        先检查再登记，失败时会话保持原状、不通知、不占编号。
        """
        _require_dataset(dataset)
        dataset.ensure_updated()
        parent = self.datasets.get(parent_id)
        schemes = {} if parent is None or not same_samples else _kept_schemes(
            parent.schemes, dataset, {sample: sample for sample in dataset.sample_idx})
        dataset_id = self._next_dataset_id
        entry = DatasetEntry(id=dataset_id, name=name, dataset=dataset, schemes=schemes,
                             source=DerivedSource(parent_id=parent_id, description=description))
        self.datasets[dataset_id] = entry
        self._next_dataset_id += 1
        self._notify('datasets', dataset_id)
        if entry.schemes:
            self._notify('groups', dataset_id)
        return dataset_id

    def add_edited_dataset(self, base_id: int, base: DataSet, steps: Sequence[EditStep], *, name: str | None = None,
                           description: str = '数据集处理') -> int:
        """
        把数据集处理草稿保存成派生数据集：按步骤从底数据集重算一遍再登记，返回编号。

        草稿（`~plotlib_gui.editdataset.DatasetDraft`）只是中间态，不进会话；保存这一刻步骤作为来源传进来。
        底数据集之后被删掉也能保存，来源里仍记它的编号。
        父数据集此刻的分组方案复制一份给子数据集，之后两边各自独立：样品换了编号时组成员跟着换成新编号，删掉的样品从组里去掉，
        空了的组和方案不留，新拼进来的样品不归组。一个样品拆成几个、几个样品的列并进一个，或父数据集已经删掉时，
        子数据集没有分组方案。

        Parameters
        ----------
        base_id : int
            底数据集的编号，记为父编号。
        base : DataSet
            草稿的底数据集（``DatasetDraft.base``，``father_idx`` 已指向底数据集的列）。
        steps : sequence of EditStep
            已应用的步骤（``DatasetDraft.steps_to_save()``），引用都已换成快照。
        name : str or None, optional
            显示名称；省略时为底数据集名称（已删时为「#编号」）加「（说明）」。
        description : str, default '数据集处理'
            来源说明，桌面接线层传入当前语言的文案。

        Returns
        -------
        int
            登记后的编号。

        Raises
        ------
        ValueError
            没有步骤（``error.editdataset.unchanged``）；步骤里还有没换成快照的点结果引用（``error.editdataset.unresolved``）
            或派生记录里去掉了数值的表格编辑（``error.editdataset.not_replayable``）；库报错。

        Notes
        -----
        先算好再登记，失败时会话保持原状、不通知、不占编号。来源的 ``edits`` 只供显示，见 `~plotlib_gui.editdataset.display_step`。
        """
        # ① 先算好：重算一遍，库和步骤在这一步报错，Session 都还没动
        if not steps:
            raise DesktopValueError('error.editdataset.unchanged')
        dataset = base
        for step in steps:
            dataset = step.apply(dataset)
        parent = self.datasets.get(base_id)
        schemes = {} if parent is None else _kept_schemes(parent.schemes, dataset, _new_numbers(base, dataset))
        if name is None:
            name = f'{parent.name if parent is not None else f"#{base_id}"}（{description}）'
        dataset_id = self._next_dataset_id
        edits = tuple(display_step(step) for step in steps)
        entry = DatasetEntry(id=dataset_id, name=name, dataset=dataset, schemes=schemes,
                             source=DerivedSource(parent_id=base_id, description=description, edits=edits))
        # ② 再提交
        self.datasets[dataset_id] = entry
        self._next_dataset_id += 1
        # ③ 再通知
        self._notify('datasets', dataset_id)
        if entry.schemes:
            self._notify('groups', dataset_id)
        return dataset_id

    def preview_onset(self, request: ComputeRequest) -> OnsetPreview:
        """
        对一条曲线生成起始点诊断。

        使用和 `preview_compute` 相同的样品行范围、X 来源和算子参数，调用 `plotlib.operators.onset_details`。
        在输入与设置相同的情况下，诊断起点和同一样品、同一通道的批量值一致。此次试算为只读操作。

        Parameters
        ----------
        request : ComputeRequest
            显式指定一个样品，步骤为登记的 ``onset``，计算通道只有一个。X 选择另一个原通道或 ``'index'``。
            算子参数沿用批量设置。

        Returns
        -------
        OnsetPreview
            判定过程，以及判定前是否插值到了等距网格。X 等距、Y 中间缺测时，有效坐标也可能触发插值。

        Raises
        ------
        KeyError
            数据集不存在。
        ValueError
            请求未指定一条有效曲线、样品或通道不存在，或坐标和算子参数未通过库的验证。
        TypeError
            样品号、通道号不是整数（含布尔值）；参数类型不对（库报错）。
        """
        y, x = self._single_curve(request, 'error.session.onset_single', name='onset')
        details = onset_details(y, x=x, **dict(cast(OperationStep, request.step).params))
        valid = np.isfinite(x) & np.isfinite(y)                 # 库只用 x、y 都有限的行，等距时直接用它们的 x
        return OnsetPreview(details=details, resampled=not np.array_equal(details.x, x[valid]))

    def preview_uniform_grid(self, request: ComputeRequest) -> UniformGrid:
        """
        给出一条曲线整理到等距网格的结果，供查看插值；只读，不登记、不通知。

        取行和 x 同 `preview_compute`：样品的行范围相同，x 取另一个原通道或行序号。网格是临时数据，不进 Session。

        Parameters
        ----------
        request : ComputeRequest
            显式指定一个样品；步骤是登记的计算，计算通道只有一个，x 是另一个原通道或 ``'index'``。
            算子参数不用。

        Returns
        -------
        UniformGrid
            `plotlib.operators.uniform_grid` 的结果：网格的 x、网格上的值、有效行号和是否插值过。

        Raises
        ------
        KeyError
            数据集不存在。
        ValueError
            请求未指定一条有效曲线（报 ``error.session.grid_single``）、样品或通道不存在，或 x 不严格单调（库报错）。
        TypeError
            样品号、通道号不是整数（含布尔值）。
        """
        y, x = self._single_curve(request, 'error.session.grid_single')
        return uniform_grid(y, x)

    def _single_curve(self, request: ComputeRequest, key: str, *, name: str | None = None
                      ) -> tuple[np.ndarray, np.ndarray]:
        """单条曲线的 ``(y, x)``，取行同批量计算；不是一个样品、一个计算通道、给了 x 的登记计算时报 *key*，
        写了 *name* 时还要是这个计算。"""
        dataset, samples = self._compute_input(request)
        step = request.step
        if not (isinstance(step, OperationStep) and (name is None or step.name == name) and request.samples is not None
                and len(samples) == 1 and len(step.channels) == 1 and step.x is not None):
            raise DesktopValueError(key)
        (column,) = _channel_columns(request.dataset_id, dataset, samples, step.channels)
        if step.x == 'index':                                   # 按行序号：没有 x 通道，任何通道都能算
            # 和 run_operation 取同样的行：按样品全部原通道裁掉末尾补齐的空行
            y = next(sample_views(Selection(dataset, (column,)))).values[:, 0]
            return y, np.arange(y.shape[0], dtype=np.float64)
        (x_column,) = _channel_columns(request.dataset_id, dataset, samples, (step.x,))
        if column == x_column:
            raise DesktopValueError(key)
        values = next(sample_views(Selection(dataset, (column, x_column)))).values
        return values[:, 0], values[:, 1]

    def _compute_input(self, request: ComputeRequest) -> tuple[DataSet, list[int]]:
        """计算的输入：父数据集（检查过）和样品号清单；样品不写是全部，按样品号排序。"""
        return self._chosen(request.dataset_id, request.samples)

    def _chosen(self, dataset_id: int, samples: Sequence[int] | None) -> tuple[DataSet, list[int]]:
        """数据集和核对过的样品号清单，见 `_compute_input`。"""
        dataset = self.entry(dataset_id).dataset.ensure_updated()
        if samples is None:
            return dataset, sorted(set(dataset.sample_idx))
        if not samples:
            raise DesktopValueError('error.session.compute_samples_empty')
        return dataset, _checked_samples(dataset_id, dataset, list(samples))

    def _computed(self, request: ComputeRequest, all_name: str, *, measure: bool = False) -> _Computed:
        """
        按设置算出结果数据集，不改 Session。引用要先换成快照（见 `_resolved`）。

        *measure* 为假时不量各样品的结果行数（提交用不着），给空元组。
        输入中间缺测取自库发出的提醒（见 `_taking_gaps`），提醒不再外漏。
        """
        dataset, samples = self._compute_input(request)
        step = request.step
        layer: FormulaLayer = 'sample'
        extract = new_x = leading_x = False
        if isinstance(step, OperationStep):
            columns = _channel_columns(request.dataset_id, dataset, samples, step.channels)
            operation = step
            result, gaps = _taking_gaps(lambda: run_operation(Selection(dataset, columns), operation.name,
                                                              x=operation.x, **_library_params(operation.params)))
            spec = operations()[step.name]
            extract, new_x = spec.mode == 'extract', spec.outputs_x
        else:
            dataset, samples = self._taking_part(request)
            result, gaps, layer, width = _computed_together(request, step, dataset, samples, all_name)
            leading_x = layer != 'sample' and len(set(result.channel_idx)) > width      # 每组、全部的曲线：通道 0 是 X
        # 新增的列：追加方式按各样品自己的原通道认（各样品通道数可能不同，不能和别的样品一起做差集）
        own = {sample: {channel for owner, channel in zip(dataset.sample_idx, dataset.channel_idx) if owner == sample}
               for sample in samples}
        new_columns = tuple(i for i, (sample, channel) in enumerate(zip(result.sample_idx, result.channel_idx))
                            if extract or layer != 'sample' or channel not in own[sample])
        if request.title is not None:
            # 结果列的标题：每个新增列都用这一个（多列结果也一样）；平行列表直接改写，再统一检查
            titled = set(new_columns)
            if leading_x:                               # X 的标题照旧
                titled -= {i for i in new_columns if result.channel_idx[i] == 0}
            result.units = [request.title if i in titled else unit for i, unit in enumerate(result.units)]
            result.update_attributes()
        sample_rows: tuple[tuple[int, int], ...] = ()
        if measure:
            if layer != 'sample':
                # 每组或全部一个样品：短的曲线后面是拼接补的行；只有一行数时，全是空值也算一行结果
                sample_rows = tuple((sample, max(_valid_rows(result, sample), min(1, result.data.shape[0])))
                                    for sample in dict.fromkeys(result.sample_idx))
            elif new_x:
                # 第 0 列是新 x，真实的行 x 都有限（重采样的网格、裁行丢掉 x 非有限的行），拼接补的行 x 是 NaN；
                # 不能逐个样品重算：跨样品准备（如重采样的共用网格）只看得到一个样品就不一样了
                sample_rows = tuple((sample, _rows_by_new_x(result, sample)) for sample in samples)
            elif extract:
                # 提取结果拼接时短的样品补 NaN，结果本身也可能整行是 NaN，单看数据分不出来：逐个样品再算一次量行数
                assert isinstance(step, OperationStep)
                operation, positions = step, dataset.column_positions

                def rows_of(sample: int) -> int:
                    single = Selection(dataset, tuple(positions[(sample, channel)] for channel in operation.channels))
                    return _taking_gaps(lambda: run_operation(single, operation.name, x=operation.x,
                                                              **_library_params(operation.params)))[0].data.shape[0]
                sample_rows = tuple((sample, rows_of(sample)) for sample in samples)
            else:                                       # 和原样品相同；分组计算只有编了组的样品
                sample_rows = tuple((sample, _valid_rows(dataset, sample))
                                    for sample in dict.fromkeys(result.sample_idx))
        return _Computed(result, new_columns, sample_rows, gaps, layer)

    def plot(self, request: PlotRequest) -> int:
        """
        按设置画一批图，追加为新批次，返回批次编号；成功后记为「上次提交的设置」。

        曲线图里没有标识的图层先分配 ``L1``、``L2``……（单图修改按标识找曲线），
        存进批次和「上次提交的设置」的是补好标识的设置。

        按分组绘图时，批次保存 ``request.group_scheme`` 对应的配置快照和方案名。未用分组时快照为空，方案名为 ``None``。

        Parameters
        ----------
        request : CurveRequest or BarRequest
            本次绘图的完整设置，包括数据集编号。按分组绘图时，须指定该数据集内的方案名。

        Returns
        -------
        int
            新绘图批次的编号。

        Raises
        ------
        KeyError
            数据集或分组方案不存在。
        ValueError
            按分组画却没指明方案；设置不合法（库报错原样抛出）。失败时什么都不变、不通知、不留图。
        """
        # ① 先算好：取条目、快照分组、补图层标识、画图、拼出配方。库不接受这份设置时在这里报错，Session 都还没动
        entry = self.entry(request.dataset_id)
        scheme, groups = self._plot_groups(entry, request)
        groups_config = groups.to_config()
        request, next_layer = _with_layer_ids(request, 1)
        figures, pages = draw_request(entry.dataset, groups, request)
        batch_id = self._next_batch_id
        recipe = BatchRecipe(groups_config=groups_config, requests=(request,), next_layer=next_layer,
                             group_scheme=scheme)
        # ② 再提交：批次放进 Session，编号用掉，记下「上次成功提交的设置」
        self.batches[batch_id] = Batch(id=batch_id, created=datetime.now(), recipe=recipe,
                                       drawing=BatchDrawing(figures, pages))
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
            raise _figure_missing(batch_id, ref)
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
            drawing = _compose(figures, batch.recipe.request, batch.pages)
        except BaseException:
            result.drawn.renderer.close(result.drawn)
            raise
        # 更新配方和结果后释放被替换的图，容器里的其他图继续使用。
        old = batch.figures[ref.key]
        patches = {target: queue for target, queue in batch.recipe.figure_patches.items() if target != ref}
        if editor.patches:
            patches[ref] = editor.patches
        batch.recipe = replace(batch.recipe, figure_patches=patches)
        batch.drawing = drawing
        batch.revision += 1
        old.renderer.close(old)
        # ③ 再通知
        self._notify('batches', batch.id)
        return FigureEditOutcome(skipped=result.skipped, mismatch=drawing.mismatch)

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
            版本过期；换了图的种类、数据集或后端，换了分组方案，或把没用分组的批次改成按分组（这些要新建批次）；
            设置不合法、或某张图仍在但单图修改在新批次上不合法（库报错）。失败时什么都不变、不通知，候选的图都已释放。
        KeyError
            没有这个批次，或它的数据集已删除。

        Notes
        -----
        *request* 的 ``group_scheme`` 为 None 或批次画图时的方案名都行；按分组画时用批次的快照，和方案现在的样子无关。
        """
        batch = self._current(batch_id, revision)
        _check_batch_fixed(batch.recipe.request, request)
        _check_batch_scheme(batch.recipe, request)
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
            candidate.drawing.release()
            raise DesktopValueError('error.session.revision_stale', batch_id=batch.id)
        del self._candidates[confirmation]
        self._install(batch, candidate)

    def cancel_batch(self, confirmation: str) -> None:
        """放弃一次待确认的批次修改，释放候选的图；标识已不在时什么也不做。批次不变、不通知。"""
        candidate = self._candidates.pop(confirmation, None)
        if candidate is not None:
            candidate.drawing.release()

    def candidate_figures(self, confirmation: str) -> MatplotlibFigures | PlotlyFigures:
        """读：待确认的批次修改画出的候选结果（确认后就是批次的结果）。没有这个标识时报 KeyError。"""
        candidate = self._candidates.get(confirmation)
        if candidate is None:
            raise DesktopKeyError('error.session.confirmation_missing')
        return candidate.drawing.figures

    @staticmethod
    def _draw_recipe(recipe: BatchRecipe, dataset: DataSet) -> tuple[BatchDrawing, list[EditIssue]]:
        """
        按配方和它的数据集画一份新的结果：用分组快照画整批，再逐张重放单图队列。

        返回画好的结果和跳过的单图修改；累积翻页合成失败时翻页结果是重放前的，已过时。出错时释放画好的图。
        """
        groups = Group(dataset, copy.deepcopy(recipe.groups_config))     # Group 会原地整理传入的配置
        figures, pages = draw_request(dataset, groups, recipe.request)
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
            drawing = (_compose(figures, recipe.request, pages) if recipe.figure_patches
                       else BatchDrawing(figures, pages))
        except BaseException:
            BatchDrawing(figures).release()
            raise
        return drawing, issues

    def _propose(self, batch: Batch, recipe: BatchRecipe) -> BatchProposal:
        """画出 *recipe* 的候选、重放各图队列；没有跳过就提交，否则存下候选等确认（替换这批之前的候选）。"""
        # ① 先算好：出错时候选的图都已释放，Session 还没动
        drawing, issues = self._draw_recipe(recipe, self.entry(recipe.dataset_id).dataset)
        candidate = _Candidate(batch_id=batch.id, revision=batch.revision, recipe=recipe, drawing=drawing)
        if not issues:
            self._install(batch, candidate)
            return BatchProposal(confirmation=None, issues=(), mismatch=drawing.mismatch)
        # ② 再提交：只存候选，批次不动、不通知；这批之前的候选作废
        self._drop_candidates(batch.id)
        confirmation = f'{batch.id}-{self._next_candidate}'
        self._next_candidate += 1
        self._candidates[confirmation] = candidate
        return BatchProposal(confirmation=confirmation, issues=tuple(issues), mismatch=drawing.mismatch)

    def _install(self, batch: Batch, candidate: _Candidate) -> None:
        """换上候选：配方、结果、合成，版本加一；释放旧图和这批其他的候选，再通知。"""
        # ② 再提交
        old = batch.drawing
        batch.recipe, batch.drawing = candidate.recipe, candidate.drawing
        batch.revision += 1
        old.release()
        self._drop_candidates(batch.id)
        # ③ 再通知
        self._notify('batches', batch.id)

    def _drop_candidates(self, batch_id: int) -> None:
        """作废并释放批次 *batch_id* 的待确认候选。"""
        for confirmation in [key for key, candidate in self._candidates.items() if candidate.batch_id == batch_id]:
            self._candidates.pop(confirmation).drawing.release()

    @contextmanager
    def redrawn_batch(self, batch_id: int) -> Iterator[tuple[MatplotlibFigures | PlotlyFigures, PlotlyPages | None]]:
        """
        按当前批次配方重新绘图，供正式导出使用。

        重画包含批次的分组快照与当前单图修改，使用配方所设图幅。临时图形在退出上下文时释放，
        原批次、窗口显示状态与会话通知均不受影响。

        Parameters
        ----------
        batch_id : int
            批次编号。

        Yields
        ------
        figures : MatplotlibFigures or PlotlyFigures
            图键、顺序和 ``Batch.figures`` 相同。
        pages : PlotlyPages or None
            「全部页」的翻页结果；没有翻页，或单图修改让各页合成不了时为 None。

        Raises
        ------
        DesktopKeyError
            没有这个批次。

        Examples
        --------
        >>> from pathlib import Path
        >>> from tempfile import TemporaryDirectory
        >>> from plotlib_gui.requests import CurveRequest
        >>> from plotlib_gui.session import Session
        >>> with TemporaryDirectory() as folder:
        ...     source = Path(folder) / 'sample.csv'
        ...     _ = source.write_text('A,Time,Voltage\\n,0,1\\n,1,2\\n', encoding='utf-8')
        ...     session = Session()
        ...     dataset_id = session.load(source, columns_per_sample=3)
        ...     batch_id = session.plot(CurveRequest(dataset_id=dataset_id))
        ...     with session.redrawn_batch(batch_id) as (figures, pages):
        ...         _ = figures.save(Path(folder) / 'figures', format='png', dpi=300)
        ...     session.delete_batch(batch_id)
        """
        recipe = self._batch(batch_id).recipe
        drawing, _ = self._draw_recipe(recipe, self.entry(recipe.dataset_id).dataset)
        try:
            yield drawing.figures, None if drawing.mismatch is not None else drawing.pages
        finally:
            drawing.release()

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
        for batch_id in ids:
            self._batch(batch_id)
        if not ids:
            return
        # ② 再提交
        self._drop_batches(ids)
        # ③ 再通知：只删一批时带它的编号，几批时为 None
        self._notify('batches', _single(ids))

    def _drop_batches(self, ids: Iterable[int]) -> None:
        """把批次移出 Session，再释放图（借了要还；每张图交给画它的后端，Plotly 的图不占资源，关闭什么也不做）。"""
        for batch_id in ids:
            self.batches.pop(batch_id).drawing.release()
            self._drop_candidates(batch_id)

    # 目录状态：名字和删除标记。只改显示，不重画、不增加批次版本，所以开着的编辑窗口不受影响。

    def rename_batch(self, batch_id: int, name: str | None) -> None:
        """
        给一批起名，去掉首尾空白后使用；None 或空白恢复默认名。名字没变时什么也不做。

        Raises
        ------
        KeyError
            没有这个批次。
        """
        batch = self._batch(batch_id)
        name = _display_name(name)
        if name != batch.name:
            batch.name = name
            self._notify('entries', batch_id)

    def rename_figure(self, batch_id: int, ref: FigureRef | None, name: str | None) -> None:
        """
        设置图 *ref* 的显示别名，名称为空或仅含空白时恢复默认。图内的标题和图例不变。
        *ref* 为 None 时，改的是 Plotly「全部页」的别名，各页名称各自保留。别名用于目录、图窗标题和单独导出的默认文件名。

        Raises
        ------
        KeyError
            没有这个批次，或批次里现在没有这张图。
        ValueError
            *ref* 为 None，而批次不是 Plotly 图。
        """
        batch = self._batch(batch_id)
        name = _display_name(name)
        if ref is None:
            if batch.recipe.request.backend != 'plotly':
                raise DesktopValueError('error.session.no_pages', batch_id=batch_id)
            if name != batch.pages_name:
                batch.pages_name = name
                self._notify('entries', batch_id)
            return
        _check_figure(batch, ref)
        entry = batch.entries.get(ref, FigureEntry())
        if name != entry.name:
            batch.entries = _with_entries(batch, {ref: replace(entry, name=name)})
            self._notify('entries', batch_id)

    def emptied_batches(self, targets: Iterable[tuple[int, FigureRef]]) -> list[int]:
        """
        读：从目录删掉 *targets* 这些图时，哪些批次列出的图会一张不剩。`remove_figures` 会把它们整批删掉。

        Parameters
        ----------
        targets : iterable of (int, FigureRef)
            ``(批次编号, 图的身份)``，可以跨批次，重复的只算一次。

        Raises
        ------
        KeyError
            有批次不存在，或有图不在目录里（批次现在没有它，或已经删掉了）。
        ValueError
            只删 Plotly 批次里的部分页。
        """
        chosen: dict[int, set[FigureRef]] = {}
        for batch_id, ref in targets:
            batch = self._batch(batch_id)
            _check_figure(batch, ref)
            if batch.entries.get(ref, FigureEntry()).removed:
                raise _figure_missing(batch_id, ref)
            chosen.setdefault(batch_id, set()).add(ref)
        emptied = [batch_id for batch_id, refs in chosen.items() if len(refs) == len(self.batches[batch_id].listed)]
        for batch_id in chosen:
            if batch_id not in emptied and self.batches[batch_id].recipe.request.backend == 'plotly':
                raise DesktopValueError('error.session.plotly_pages_removed', batch_id=batch_id)
        return emptied

    def remove_figures(self, targets: Iterable[tuple[int, FigureRef]]) -> None:
        """
        从目录删掉几张图，可以跨批次。

        按批次判断：列出的图全在 *targets* 里的批次整批删掉并释放，不能恢复；其余的只标记，图留在结果里，
        重画后也不列出来，用 `restore_figures` 恢复。只是不列这张图，数据和别的图里的曲线都不变。

        先校验全部目标，有一项不对就什么都不改。整批删掉的发 ``'batches'`` 通知，标记的发 ``'entries'`` 通知。
        接线层应先关掉 `emptied_batches` 给出的批次的窗口。

        Parameters
        ----------
        targets : iterable of (int, FigureRef)
            同 `emptied_batches`，为空时什么也不做。

        Raises
        ------
        KeyError, ValueError
            同 `emptied_batches`。
        """
        # ① 先算好
        targets = list(dict.fromkeys(targets))
        emptied = self.emptied_batches(targets)
        marked: dict[int, dict[FigureRef, FigureEntry]] = {}
        for batch_id, ref in targets:
            if batch_id not in emptied:
                entry = self.batches[batch_id].entries.get(ref, FigureEntry())
                marked.setdefault(batch_id, {})[ref] = replace(entry, removed=True)
        # ② 再提交
        self._drop_batches(emptied)
        for batch_id, entries in marked.items():
            self.batches[batch_id].entries = _with_entries(self.batches[batch_id], entries)
        # ③ 再通知
        if emptied:
            self._notify('batches', _single(emptied))
        if marked:
            self._notify('entries', _single(list(marked)))

    def restore_figures(self, batch_id: int) -> None:
        """
        恢复一批里从目录删掉的图（``Batch.removed``），名字照旧；没有时什么也不做。

        只恢复现在的分图方式下有的图。别的分图方式下删掉的保留标记，换回去以后再恢复。

        Raises
        ------
        KeyError
            没有这个批次。
        """
        batch = self._batch(batch_id)
        removed = {batch.ref(key): replace(batch.entry(key), removed=False) for key in batch.removed}
        if removed:
            batch.entries = _with_entries(batch, removed)
            self._notify('entries', batch_id)

    def rename_dataset(self, dataset_id: int, name: str) -> None:
        """
        给数据集改名，去掉首尾空白后使用；名字没变时什么也不做。

        Raises
        ------
        KeyError
            没有这个数据集。
        ValueError
            名字为空。
        """
        entry = self.entry(dataset_id)
        name = name.strip()
        if not name:
            raise DesktopValueError('error.session.dataset_name_empty')
        if name != entry.name:
            self.datasets[dataset_id] = replace(entry, name=name)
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

        Notes
        -----
        未列入删除请求的派生数据集继续保留，其来源仍记录原父编号。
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

    def add_scheme(self, dataset_id: int, *, config: Mapping[str, Mapping] | None = None,
                   copy_from: str | None = None, scheme_name: Callable[[int], str] = default_scheme_name) -> str:
        """
        新建一套分组方案，排在已有方案之后，返回它的名字。

        从 ``scheme_name(1)`` 开始，选当前数据集内第一个尚未使用的方案名。

        Parameters
        ----------
        dataset_id : int
            所属数据集编号。
        config : mapping or None, optional
            完整的有序分组配置，格式同 `replace_groups`。省略且未指定 *copy_from* 时新建空方案。
        copy_from : str or None, optional
            复制这套已有方案的分组配置，之后两套互不影响。不能和 *config* 同时给。
        scheme_name : callable, default default_scheme_name
            由编号生成方案名。桌面接线层传入当前语言的文案。

        Returns
        -------
        str
            新方案的名字。

        Raises
        ------
        KeyError
            数据集不存在，或 *copy_from* 指的方案不存在。
        ValueError
            配置的取值无效。失败时不登记方案，也不发通知。
        TypeError
            同时指定 *config* 和 *copy_from*，或分组配置的字段类型无效。

        Examples
        --------
        在仓库根目录运行。为导入的数据集添加并复制一套分组方案。

        >>> from plotlib_gui.session import Session
        >>> session = Session()
        >>> dataset_id = session.load("docs/api/examples/two-samples.csv", columns_per_sample=4)
        >>> session.add_scheme(dataset_id, config={"对照组": {"num": [0, 1]}})
        '分组方案 1'
        >>> session.add_scheme(dataset_id, copy_from="分组方案 1")
        '分组方案 2'
        """
        entry = self.entry(dataset_id)
        if config is not None and copy_from is not None:
            raise TypeError('add_scheme 的 config 和 copy_from 只能给一个')
        # ① 先算好：用配置的副本建 Group（库在这里校验），再取第一个没被占用的名字
        if copy_from is not None:
            config = entry.schemes[self._scheme(entry, copy_from)].to_config()
        groups = Group(entry.dataset, copy.deepcopy({name: dict(options) for name, options in (config or {}).items()}))
        n = 1
        while scheme_name(n) in entry.schemes:
            n += 1
        name = scheme_name(n)
        # ② 再提交：换成新字典，旧条目里的字典不变
        self.datasets[dataset_id] = replace(entry, schemes={**entry.schemes, name: groups})
        # ③ 再通知
        self._notify('groups', dataset_id)
        return name

    def rename_scheme(self, dataset_id: int, old: str, new: str) -> None:
        """
        给一套分组方案改名，方案的位置不变。

        Parameters
        ----------
        dataset_id : int
            所属数据集编号。
        old : str
            现在的方案名。
        new : str
            新名字，去掉首尾空白后使用；和原名相同时什么也不做。

        Raises
        ------
        KeyError
            数据集或方案不存在。
        ValueError
            新名字为空，或和另一套方案重名。失败时不改名、不通知。
        """
        entry = self.entry(dataset_id)
        # ① 先算好
        old = self._scheme(entry, old)
        new = new.strip()
        if not new:
            raise DesktopValueError('error.session.scheme_name_empty')
        if new == old:
            return
        if new in entry.schemes:
            raise DesktopValueError('error.session.scheme_exists', dataset_id=dataset_id, scheme=new)
        schemes = {new if name == old else name: groups for name, groups in entry.schemes.items()}
        # ② 再提交
        self.datasets[dataset_id] = replace(entry, schemes=schemes)
        # ③ 再通知
        self._notify('groups', dataset_id)

    def delete_schemes(self, dataset_id: int, names: Iterable[str]) -> None:
        """
        一次删除几套分组方案，只通知一次，可以删光。已画好的批次存的是配置快照，不受影响。

        Parameters
        ----------
        dataset_id : int
            所属数据集编号。
        names : iterable of str
            要删的方案名；重复的只算一次，为空时什么也不做。

        Raises
        ------
        KeyError
            数据集不存在，或有方案不存在。这时一套也不删、不通知。
        """
        entry = self.entry(dataset_id)
        # ① 先算好：去重，确认每套都在
        names = list(dict.fromkeys(names))
        for name in names:
            self._scheme(entry, name)
        if not names:
            return
        # ② 再提交
        self.datasets[dataset_id] = replace(entry, schemes={name: groups for name, groups in entry.schemes.items()
                                                            if name not in names})
        # ③ 再通知
        self._notify('groups', dataset_id)

    def replace_groups(self, dataset_id: int, config: Mapping[str, Mapping], *, base: Mapping[str, Mapping],
                       scheme: str) -> None:
        """
        用一份完整配置整体替换一套分组方案，供编组工作台一次保存增、删、改名、改成员、改样式和调组序。

        Parameters
        ----------
        dataset_id : int
            所属数据集编号。
        config : mapping
            从组名到完整组配置的映射，键顺序就是组顺序。各组须包含 ``num``，样式和自定义字段也由调用方一并传入。
        base : mapping
            工作台载入时这套方案的分组配置（``Group.to_config()`` 的结果）。
        scheme : str
            现有方案的名字。首次保存新方案时，用 `add_scheme` 直接传入完整配置。

        Raises
        ------
        KeyError
            数据集或方案不存在。
        ValueError
            当前分组与 *base* 不一致（含组序），即工作台打开期间分组在别处改过；或配置无效（库报错原样抛出）。
            失败时分组不变、不通知。
        TypeError
            分组配置的字段类型无效。
        """
        entry = self.entry(dataset_id)
        # ① 先算好：底稿按有序列表比较（字典相等不看键序），再用副本整份建一个新 Group，库在这里校验
        self._scheme(entry, scheme)
        if list(entry.schemes[scheme].to_config().items()) != list(base.items()):
            raise DesktopValueError('error.session.groups_changed')
        groups = Group(entry.dataset, copy.deepcopy({name: dict(options) for name, options in config.items()}))
        # ② 再提交：换成新条目（和改名一样），方案顺序不变；旧批次存的是配置快照，不受影响
        self.datasets[dataset_id] = replace(entry, schemes={**entry.schemes, scheme: groups})
        # ③ 再通知
        self._notify('groups', dataset_id)

    def delete_groups(self, dataset_id: int, names: Iterable[str], *, scheme: str) -> None:
        """
        一次删除一套方案里的几个分组，只通知一次。剩下的分组保持原来的组序、样式和自定义字段。

        Parameters
        ----------
        dataset_id : int
            所属数据集编号。
        names : iterable of str
            要删的组名；重复的只算一次，为空时什么也不做。
        scheme : str
            分组所在的方案名。

        Raises
        ------
        KeyError
            数据集或方案不存在。
        ValueError
            有组名不存在（库报错原样抛出）。这时一个分组也不删、不通知。
        """
        # ① 先算好：去重，确认每个组都在（读接口在组不存在时报库的 group.not_found）
        entry = self.entry(dataset_id)
        groups = entry.schemes[self._scheme(entry, scheme)]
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

    def _plot_groups(self, entry: DatasetEntry, request: PlotRequest) -> tuple[str | None, Group]:
        """画图用的分组方案名和分组。不用分组时是 None 和空分组；按分组画却没指明方案时报错。"""
        if not uses_groups(request):
            return None, Group(entry.dataset, {})
        if request.group_scheme is None:
            raise DesktopValueError('error.session.scheme_required')
        scheme = self._scheme(entry, request.group_scheme)
        return scheme, entry.schemes[scheme]

    @staticmethod
    def _scheme(entry: DatasetEntry, scheme: str) -> str:
        """确认方案在，返回方案名。"""
        if scheme not in entry.schemes:
            raise DesktopKeyError('error.session.scheme_missing', dataset_id=entry.id, scheme=scheme)
        return scheme

    def _batch(self, batch_id: int) -> Batch:
        try:
            return self.batches[batch_id]
        except KeyError:
            raise DesktopKeyError('error.session.batch_missing', batch_id=batch_id) from None


@dataclass(frozen=True)
class _Computed:
    """一次计算的结果：结果数据集、新增列的位置、各样品的结果行数、输入中间缺测、结果是哪一层。"""

    dataset: DataSet
    new_columns: tuple[int, ...]
    sample_rows: tuple[tuple[int, int], ...]
    gaps: tuple[tuple[int, int, int], ...]
    layer: FormulaLayer


@dataclass
class _Candidate:
    """等待确认的批次修改：预检时的批次版本，以及画好的配方、结果、合成。确认时原样换上。"""

    batch_id: int
    revision: int
    recipe: BatchRecipe
    drawing: BatchDrawing


def _editor_or_none(figures: MatplotlibFigures | PlotlyFigures, ref: FigureRef,
                    patches: tuple[FigurePatch, ...]) -> FigureEditor | None:
    """新批次里图 *ref* 的编辑器；图键不在或分图方式对不上（这张图消失了）时返回 None。"""
    if ref.key not in figures:
        return None
    editor = FigureEditor.from_figures(figures, ref.key, patches)
    return editor if editor.ref == ref else None


def _compose(figures: MatplotlibFigures | PlotlyFigures, request: PlotRequest,
             fallback: PlotlyPages | None) -> BatchDrawing:
    """
    换图后重新合成「全部页」，和 *figures* 一起放进结果。

    累积合成因整张图层面的设置不同而失败时不报错：翻页结果用 *fallback* （修改前的，已过时），失败的页和设置记进 ``mismatch``。
    """
    try:
        return BatchDrawing(figures, compose_pages(figures, request))
    except PlotlibValueError as error:
        if error.key != 'figures.page_mismatch':
            raise
        return BatchDrawing(figures, fallback, PageMismatch(pages=tuple(cast(list, error.values['pages'])),
                                                            fields=tuple(cast(list, error.values['fields']))))


def _check_batch_fixed(current: PlotRequest, request: PlotRequest) -> None:
    """批次编辑不能换图的种类（曲线、柱状）、数据集和后端：这些要新建批次。"""
    if (type(request) is not type(current) or request.dataset_id != current.dataset_id
            or request.backend != current.backend):
        raise DesktopValueError('error.session.batch_fixed')


def _check_batch_scheme(recipe: BatchRecipe, request: PlotRequest) -> None:
    """批次锁定画图时的分组方案：按分组画时不能换方案；没用分组的批次不能改成按分组。这些要新建批次。"""
    if uses_groups(request) and (recipe.group_scheme is None
                                 or request.group_scheme not in (None, recipe.group_scheme)):
        raise DesktopValueError('error.session.batch_scheme_fixed')


def _display_name(name: str | None) -> str | None:
    """用户给批次、图起的名字：去掉首尾空白，空的换成 None（用默认名）。"""
    return (name or '').strip() or None


def _figure_missing(batch_id: int, ref: FigureRef) -> DesktopKeyError:
    return DesktopKeyError('error.session.figure_missing', batch_id=batch_id, kind=ref.kind, figure=ref.key)


def _check_figure(batch: Batch, ref: FigureRef) -> None:
    """图 *ref* 要在这批现在的结果里：图键和分图方式都对得上。"""
    if ref.key not in batch.figures or batch.ref(ref.key) != ref:
        raise _figure_missing(batch.id, ref)


def _with_entries(batch: Batch, changed: Mapping[FigureRef, FigureEntry]) -> dict[FigureRef, FigureEntry]:
    """换上 *changed* 后的目录状态，全是默认值的不存。"""
    return {ref: entry for ref, entry in {**batch.entries, **changed}.items() if entry != FigureEntry()}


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


def _nonfinite_rows(dataset: DataSet, columns: Sequence[int],
                   sample_rows: Sequence[tuple[int, int]]) -> tuple[tuple[int, int], ...]:
    """每个样品的结果行里，*columns* 中属于它的列出现 NaN 或无穷大的行数；只列有这种行的样品。"""
    counts = []
    for sample, rows in sample_rows:
        picked = [i for i in columns if dataset.sample_idx[i] == sample]
        count = int((~np.isfinite(dataset.data[:rows, picked])).any(axis=1).sum()) if picked else 0
        if count:
            counts.append((sample, count))
    return tuple(counts)


def _valid_rows(dataset: DataSet, sample: int) -> int:
    """样品的有效行数：去掉在该样品全部通道里都是 NaN 的末尾行（拼接时补的）。"""
    own = [i for i, owner in enumerate(dataset.sample_idx) if owner == sample]
    filled = np.flatnonzero(~np.isnan(dataset.data[:, own]).all(axis=1))
    return int(filled[-1]) + 1 if filled.size else 0


def _rows_by_new_x(result: DataSet, sample: int) -> int:
    """输出带新 x 的提取结果里样品的行数：样品第一列（新 x）最后一个有限值所在的行；中间的 NaN 信号照算。"""
    first = list(result.sample_idx).index(sample)
    finite = np.flatnonzero(np.isfinite(result.data[:, first]))
    return int(finite[-1]) + 1 if finite.size else 0


def _checked_samples(dataset_id: int, dataset: DataSet, samples: list) -> list[int]:
    """检查非空的样品号清单：都是整数（不收 bool）、数据集里都有、没有重复；返回整理成 ``int`` 的清单。"""
    wrong_type = [sample for sample in samples if not _is_sample_id(sample)]
    if wrong_type:
        raise DesktopTypeError('error.session.sample_id_type', samples=wrong_type)
    samples = [int(sample) for sample in samples]
    available = set(dataset.sample_idx)
    missing = [sample for sample in samples if sample not in available]
    if missing:
        raise DesktopValueError('error.session.samples_missing', dataset_id=dataset_id, samples=missing)
    repeated = sorted({sample for sample in samples if samples.count(sample) > 1})
    if repeated:
        raise DesktopValueError('error.session.samples_repeated', samples=repeated)
    return samples


def _source_channels(dataset: DataSet, new_columns: Sequence[int], parent: DataSet) -> tuple[tuple[int, int], ...]:
    """结果列的源通道号：``father_idx`` 指向父数据集里同一样品的列时才算，-1（没有单一来源）不列出。"""
    found = []
    for column in new_columns:
        father = dataset.father_idx[column]
        if 0 <= father < len(parent.sample_idx) and parent.sample_idx[father] == dataset.sample_idx[column]:
            found.append((column, parent.channel_idx[father]))
    return tuple(found)


def _library_params(params: Sequence[tuple[str, Any]]) -> dict[str, Any]:
    """计算设置里的参数 → 交给库的关键字参数：按样品的快照换成 ``{样品号: 值}``，None（没有值）换成 NaN。"""
    return {name: ({sample: np.nan if item is None else item for sample, item in value.values}
                   if isinstance(value, PerSampleValues) else value)
            for name, value in params}


def _sample_offsets(step: object) -> tuple[tuple[int, float | None], ...]:
    """按 X 裁行时各样品实际用的偏移：参数 ``offset`` 是按样品的快照时给出，否则为空。"""
    if not isinstance(step, OperationStep):
        return ()
    return next((value.values for name, value in step.params
                 if name == 'offset' and isinstance(value, PerSampleValues)), ())


def _parsed(step: FormulaStep | FormulaRowsStep) -> Formula:
    """公式步骤解析后的公式。"""
    if isinstance(step, FormulaStep):
        return parse_formula(step.text)
    return parse_formula(step.rows, outputs=step.outputs)


def _computed_together(request: ComputeRequest, step: FormulaStep | FormulaRowsStep | CombineStep, dataset: DataSet,
                       samples: list[int], all_name: str
                       ) -> tuple[DataSet, tuple[tuple[int, int, int], ...], FormulaLayer, int]:
    """
    公式和成套方法：交给库算，返回 ``(结果, 输入中间缺测, 结果是哪一层, 输出的列数)``。

    *dataset*、*samples* 是裁好的数据和实际参与的样品（见 `Session._taking_part`），能用到这些样品的全部通道。
    """
    positions = dataset.column_positions
    every = sorted(set(dataset.channel_idx))
    sel = Selection(dataset, tuple(positions[(sample, channel)] for sample in samples for channel in every
                                   if (sample, channel) in positions))
    config = {name: {'num': list(members)} for name, members in request.groups}
    groups = Group(dataset, config) if config else None
    if isinstance(step, CombineStep):
        _channel_columns(request.dataset_id, dataset, samples, step.channels)       # 先查参与的样品都有这些通道
        formula = combine_step_formula(step, request.x, request.y_range)
        among, within, between = map(method_setting, (step.among, step.within, step.between))
        result, gaps = _taking_gaps(lambda: combine(sel, step.channels, step.value, x=request.x, among=among,
                                                    within=within, between=between, groups=groups, feed=step.feed,
                                                    keep=step.keep, y_range=request.y_range,
                                                    x_tolerance=request.x_tolerance, all_name=all_name))
        return result, gaps, formula.layer, len(formula.outputs) * len(step.channels)
    each = None if step.each is None else list(step.each)
    parsed = _parsed(step)
    if not (parsed.uses_groups or parsed.uses_order):           # 分组窗口的公式不一定写到组，库不收用不到的分组
        groups = None
    if isinstance(step, FormulaStep):
        result, gaps = _taking_gaps(lambda: run_formula(sel, step.text, each=each, groups=groups, x=request.x,
                                                        x_tolerance=request.x_tolerance))
    else:
        result, gaps = _taking_gaps(lambda: run_formula(sel, step.rows, outputs=list(step.outputs), each=each,
                                                        groups=groups, x=request.x, x_tolerance=request.x_tolerance,
                                                        all_name=all_name))
    return result, gaps, parsed.layer, max(len(parsed.outputs), 1) * (1 if each is None else len(each))


def check_scope(parsed: Formula, scope: ComputeScope | None) -> None:
    """公式的写法超出所在窗口时报 `FormulaScopeError`，指出哪一行、哪一处，见 `ComputeRequest.scope`。"""
    if scope is None:
        return
    layers = {'sample': ('sample',), 'among': ('sample', 'all'), 'group': ('sample', 'group', 'all')}[scope]
    for row, layer in enumerate(parsed.layers, 1):
        if layer not in layers:
            raise FormulaScopeError(f'error.formula.scope_{scope}_layer', row=row)
    prefixes = {'sample': (), 'among': ('sample',), 'group': ('group',)}[scope]
    for row, start, end, prefix in parsed.paths:
        if prefix not in prefixes:
            text = parsed.text if row is None else parsed.rows[row - 1][1]
            raise FormulaScopeError(f'error.formula.scope_{scope}', row=row, start=start, end=end, text=text[start:end])
    allowed = {'sample': (), 'among': ('sample',), 'group': ('sample', 'group')}[scope]
    for row, start, end, name in parsed.member_calls:
        if formula_catalog()[name].across not in allowed:
            raise FormulaScopeError(f'error.formula.scope_{scope}', row=row, start=start, end=end, text=name)


def _groups_only(request: ComputeRequest) -> bool:
    """是不是只算编了组的样品：成套方法的组内计算，或分组窗口的公式。"""
    if isinstance(request.step, CombineStep):
        return request.step.within is not None
    return request.scope == 'group' and not isinstance(request.step, OperationStep)


def _cropped(dataset: DataSet, samples: list[int], span: ValueRange | None,
             x: int | Literal['index'] | None) -> DataSet:
    """按行序号或 X 的范围裁掉 *samples* 里范围外的行；没限定或按 Y 限定时原样返回。"""
    if span is None or span.by == 'y' or not samples:
        return dataset
    x = 'index' if span.by == 'index' else x
    if x is None:
        raise DesktopValueError('error.session.range_x_required')
    return crop_rows(dataset, (span.low, span.high), x=x, samples=samples)


def _outside_y(request: ComputeRequest, dataset: DataSet, samples: list[int]) -> tuple[tuple[int, int], ...]:
    """限定了 Y 范围时，一个点都不在范围里的（样品, 通道）；算不算在内按写出的公式：两端都包含。"""
    span, step = request.y_range, request.step
    if span is None or not isinstance(step, CombineStep):
        return ()
    low, high = (-np.inf if span[0] is None else span[0]), (np.inf if span[1] is None else span[1])
    outside = []
    for sample in samples:
        for channel in step.channels:
            values = dataset.data[:, dataset.column_positions[(sample, channel)]]
            with np.errstate(invalid='ignore'):
                if not ((values >= low) & (values <= high)).any():
                    outside.append((sample, channel))
    return tuple(outside)


type _XValues = tuple[int, np.ndarray | None]           # (行数, X)；样品缺 X 通道时 X 为 None


def _x_values(dataset: DataSet, sample: int, x: int | Literal['index'] | None) -> _XValues:
    """一个样品的行数和 X，行数按全部通道的有效行算，同计算时一样。"""
    rows = _valid_rows(dataset, sample)
    if x is None:
        return rows, None
    if isinstance(x, str):
        return rows, np.arange(rows, dtype=np.float64)
    return rows, np.real(dataset.data[:rows, dataset.column_positions[(sample, x)]]).astype(np.float64)


def _x_shape(values: np.ndarray | None) -> tuple[float | None, float | None, float | None]:
    """X 的最小、最大有限值和典型点间隔，没有时为 None。"""
    finite = np.empty(0) if values is None else values[np.isfinite(values)]
    if not finite.size:
        return None, None, None
    steps = np.abs(np.diff(finite))
    steps = steps[steps > 0]
    return float(finite.min()), float(finite.max()), float(np.median(steps)) if steps.size else None


def _x_match(first: _XValues, own: _XValues, tolerance: float | None) -> tuple[float | None, bool]:
    """两个样品的 X 最大差多少、能不能逐行算；规则和计算时相同。没有行的样品算对不上。"""
    if not own[0] or first[0] != own[0]:
        return None, False
    if first[1] is None or own[1] is None:
        return None, tolerance is None
    return x_difference(first[1], own[1]), same_x(first[1], own[1], tolerance)


def _first_rows(dataset: DataSet, rows: int) -> DataSet:
    """只留开头几行的数据集，元数据和列的位置不变；数值不复制。"""
    out = DataSet()
    out.data = dataset.data[:rows]
    for field in ('names', 'units', 'sample_idx', 'father_idx', 'initial_idx'):
        setattr(out, field, list(getattr(dataset, field)))
    return out.update_attributes()


def _new_numbers(base: DataSet, dataset: DataSet) -> dict[int, int]:
    """
    底数据集的样品在处理结果里的编号：``{原样品号: 新样品号}``；不能一一对应时返回空字典。

    按 ``father_idx`` 查每一列来自底数据集的哪个样品，不看步骤种类。新加、拼进来的列没有来源，不参与判断；
    整个样品都没有来源时是新样品，即使编号和原来的某个样品相同也不算。
    """
    pairs = {(base.sample_idx[father], sample) for sample, father in zip(dataset.sample_idx, dataset.father_idx)
             if 0 <= father < len(base.sample_idx)}
    numbers = dict(pairs)
    return numbers if len(numbers) == len(pairs) == len(set(numbers.values())) else {}


def _kept_schemes(schemes: Mapping[str, Group], dataset: DataSet, numbers: Mapping[int, int]) -> dict[str, Group]:
    """给子数据集复制父数据集的分组方案：成员按 *numbers* （原样品号 → 新样品号）换算，查不到的去掉，
    空了的组和方案不留，成员顺序和样式照旧。"""
    kept = {}
    for name, groups in schemes.items():
        config = {}
        for group, options in groups.to_config().items():
            if members := [numbers[sample] for sample in options['num'] if sample in numbers]:
                config[group] = {**options, 'num': members}
        if config:
            kept[name] = Group(dataset, config)
    return kept


def _taking_gaps(call: Callable[[], DataSet]) -> tuple[DataSet, tuple[tuple[int, int, int], ...]]:
    """
    跑一次库的计算，接住它算完后发的中间缺测提醒，返回 ``(结果, (样品号, 源通道号, 行数), ...)``。

    统计规则只在库里（`plotlib.interior_gaps`），这里不另写；提醒变成预览数据，不再打到控制台。
    别的警告按原样重新发出。
    """
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter('always', PlotlibWarning)
        result = call()
    gaps: tuple[tuple[int, int, int], ...] = ()
    for item in caught:
        message = item.message
        if isinstance(message, PlotlibWarning) and message.key == 'compute.interior_gaps':
            gaps = cast(tuple[tuple[int, int, int], ...], message.values['gaps'])
        else:
            warnings.warn_explicit(message, item.category, item.filename, item.lineno)
    return result, gaps


def _channel_columns(dataset_id: int, dataset: DataSet, samples: Sequence[int],
                     channels: Sequence[int]) -> tuple[int, ...]:
    """所选样品的这些通道在数据集里的位置，按样品、再按通道排；通道不能为空、要是整数、每个样品都要有。"""
    if not channels:
        raise DesktopValueError('error.session.compute_channels_empty')
    wrong_type = [channel for channel in channels if not _is_sample_id(channel)]    # 和样品号同一条规则
    if wrong_type:
        raise DesktopTypeError('error.session.channel_id_type', channels=wrong_type)
    positions = dataset.column_positions
    missing = sorted({int(channel) for sample in samples for channel in channels
                      if (sample, channel) not in positions})
    if missing:
        raise DesktopValueError('error.session.channels_missing', dataset_id=dataset_id, channels=missing)
    return tuple(positions[(sample, channel)] for sample in samples for channel in channels)


def _is_sample_id(value: object) -> TypeIs[Integral]:
    """整数（含 NumPy 整数）才是样品号；``bool`` 不算（``True`` 会被当成样品 1）。"""
    return isinstance(value, Integral) and not isinstance(value, bool)
