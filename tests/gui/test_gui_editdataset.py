"""验证数据集处理的草稿（``plotlib_gui.editdataset``）：登记式步骤、冻结引用、撤销重做、表格编辑和结果缓存。

base_dataset() 两个样品，每个样品 3 个通道（t、V1、V2）：
    样品 0 有 41 行：t = 0, 0.025, …, 1，V1 在 t ≥ 0.3 处跳到 1，V2 在 t ≥ 0.5 处跳到 2；
    样品 1 有 32 行（末尾补 9 行 NaN）：V1 在 t ≥ 0.5 处跳到 1，V2 是常数 0（起始点检测不出来）。
点结果是会话里按阈值算出的起始点（V1、V2 两个源通道），起始行分别是 12、20、20、没检出；草稿按它的行号裁切。
拼接用数据集与点结果在应用时冻结，测试验证删除原条目后的重放、列来源及草稿状态一致性。
"""
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from typing import Any

import numpy as np
import pytest

from conftest import raises_key

from plotlib import (DataSet, EditParameter, OutputTable, TableData, delete_channels, delete_rows, drop_empty_rows, edit_operations,
                     from_table, from_table_data, insert_index, mask_rows, pick_channels, pick_samples, point_rows,
                     points, register_edit, rename_samples, set_units, sort_rows, split_channels, to_table,
                     to_table_data, trim_rows)
from plotlib.errors import PlotlibError, PlotlibTypeError, PlotlibValueError
from plotlib_gui import editdataset
from plotlib_gui.editdataset import (ConvertTable, DatasetDraft, DatasetSnapshot, EditOperation, EditTable,
                                     FromDataset, RowsFromPoints, RowsSnapshot, edit_operation)
from plotlib_gui.errors import DesktopError, DesktopValueError
from plotlib_gui.forms import edit_param_value, edit_step, operation_step
from plotlib_gui.i18n import ui_text
from plotlib_gui.records import DatasetEntry, DerivedSource, FileSource
from plotlib_gui.requests import ComputeRequest, OperationStep
from plotlib_gui.session import Session
from plotlib_gui.views import (channel_items, data_export_scope, dataset_items, dataset_options, edit_draft_state, edit_operation_items,
                              edit_result_values, edit_step_summary, edit_table_error_values, preview_column_items,
                              sample_items, workbench_table_values)


def base_dataset() -> DataSet:
    """见模块说明。"""
    t = np.linspace(0, 1, 41)
    whole = DataSet()
    for sample, rows in ((0, 41), (1, 32)):
        x = t[:rows]
        v1 = (x >= 0.3 + 0.2 * sample) * 1.0
        v2 = (x >= 0.5) * 2.0 if sample == 0 else np.zeros(rows)
        whole = whole.expandata(DataSet().form_array(np.column_stack([x, v1, v2]), [f'S{sample}'] * 3,
                                                     ['t(s)', 'V1', 'V2'], sample, repeat_times=3))
    return whole


@pytest.fixture
def session() -> Session:
    """会话里只有底数据集（编号 1）。"""
    out = Session()
    out.datasets[1] = DatasetEntry(1, 'base.csv', base_dataset(), {}, FileSource('base.csv', 3))
    out._next_dataset_id = 2
    return out


def onset_points(session: Session) -> int:
    """在底数据集上算起始点（V1、V2），返回点结果的编号。"""
    return session.compute_dataset(ComputeRequest(1, None, OperationStep('onset', channels=(1, 2), x=0,
                                                                           params=(('algorithm', 'threshold'),))))


@contextmanager
def desktop_key(key: str) -> Iterator[None]:
    """包住要报错的调用，核对是桌面的 ValueError 且键对。"""
    with pytest.raises(DesktopValueError) as caught:
        yield
    assert isinstance(caught.value, DesktopError) and caught.value.key == key, caught.value


def operation_form(values: dict) -> Any:
    """``{'kind': 登记名, 参数…}`` 换成工作台发的通用表单。"""
    return {'kind': 'operation', 'name': values['kind'], 'params': {k: v for k, v in values.items() if k != 'kind'}}


def form_values(step) -> dict:
    """一步换回 ``{'kind': 登记名, 参数…}``：全部参数（没写的取默认值），按表单的写法。"""
    return {'kind': step.name, **{p.name: edit_param_value(p.type, step.value(p.name)) for p in step.spec.parameters}}


def same(a: DataSet, b: DataSet) -> bool:
    """数值（NaN 算相等，类型也要相同）和全部元数据都一样。"""
    return (a.data.dtype == b.data.dtype and a.data.shape == b.data.shape
            and bool(np.array_equal(a.data, b.data, equal_nan=True))
            and all(getattr(a, f) == getattr(b, f) for f in ('names', 'units', 'sample_idx', 'father_idx', 'initial_idx')))


def test_steps_apply_the_library_functions():
    """处理操作的一步按登记名调库函数，参数原样转过去（快照换成字典、元组换成字典）；keeps_rows、keeps_ids 取登记表的值。
    不认识的登记名或参数名报表单错误；点结果、数据集引用没换成快照就套用时报错。表格编辑的一步只改格子或换整表。"""
    data = base_dataset()
    snapshot = RowsSnapshot(values=(((0, 1), 3), ((0, 2), 5), ((1, 1), 5), ((1, 2), None)))
    rows = {(0, 1): 3, (0, 2): 5, (1, 1): 5, (1, 2): None}
    cases = [
        (edit_operation('trim_rows', start=snapshot, channels=(1, 2), x=0),
         trim_rows(data, rows, channels=[1, 2], x=0), (False, False)),
        (edit_operation('trim_rows', start=1, length=4, x=None), trim_rows(data, 1, length=4, x=None), (False, False)),
        (edit_operation('trim_rows', end=snapshot, channels=(1, 2), x='index'),
         trim_rows(data, end=rows, channels=[1, 2]), (False, False)),
        (edit_operation('delete_rows', ranges=((1, 3),), samples=(1,)), delete_rows(data, [(1, 3)], samples=[1]),
         (False, True)),
        (edit_operation('delete_channels', units=('V2',)), delete_channels(data, units=['V2']), (True, False)),
        (edit_operation('pick_channels', channels=(2, 0)), pick_channels(data, [2, 0]), (True, False)),
        (edit_operation('pick_samples', samples=(1,)), pick_samples(data, [1]), (True, False)),
        (edit_operation('insert_index', at=1, unit='n'), insert_index(data, at=1, unit='n'), (True, False)),
        (edit_operation('set_units', units={1: 'U1'}), set_units(data, {1: 'U1'}), (True, True)),
        (edit_operation('rename_samples', names=((0, 'Run A'),)), rename_samples(data, {0: 'Run A'}), (True, True)),
        (edit_operation('mask_rows', channel=0, low=0.5, samples=[1]), mask_rows(data, 0, low=0.5, samples=[1]),
         (False, True)),
        (edit_operation('sort_rows', channel=1, descending=True), sort_rows(data, 1, descending=True), (False, True)),
        (edit_operation('drop_empty_rows', how='any'), drop_empty_rows(data, how='any'), (False, True)),
        (edit_operation('split_channels', x=0, channels=[2]), split_channels(data, 0, [2]), (True, False)),
    ]
    for step, expected, keeps in cases:
        assert same(step.apply(data), expected), step
        assert (step.keeps_rows, step.keeps_ids) == keeps, step
    assert edit_operation('set_units', units={1: 'U1'}) == edit_operation('set_units', units=((1, 'U1'),))
    table = to_table_data(data)
    edited = table.values.copy()
    edited[2, 1] = 9.0
    cells = EditTable(cells=((2, 1, 9.0),), rows=table.values.shape[0])
    assert same(cells.apply(data), from_table_data(replace(table, values=edited)))
    assert (cells.keeps_rows, cells.keeps_ids) == (False, True)
    whole = EditTable(table=replace(table, units=('t(s)', 'W1', 'V2') * 2))
    assert whole.apply(data).units == ['t(s)', 'W1', 'V2'] * 2
    assert (whole.keeps_rows, whole.keeps_ids) == (False, False)
    for call in (lambda: edit_operation('nope'), lambda: edit_operation('mask_rows', bogus=1)):
        with desktop_key('error.form.option_invalid'):
            call()
    with desktop_key('error.editdataset.unresolved'):
        edit_operation('trim_rows', start=RowsFromPoints(5)).apply(data)                # 点结果引用要先换成快照
    with desktop_key('error.editdataset.dataset_unresolved'):
        edit_operation('join_columns', other=2).apply(data)                             # 数据集引用也是


def test_join_steps_snapshot_the_other_dataset(session):
    """拼接引用另一个数据集：应用时换成快照（只比编号），拼进来的列父列、原始列记 -1，底数据集的列照旧指向底数据集；
    那个数据集删掉后照样撤销、重做和保存，保存出的派生数据集里拼进来的列来源仍是 -1。接样品会重编样品号，
    之后点结果不再可用。"""
    other = set_units(pick_channels(base_dataset(), [2]), {0: 'W'})
    session.datasets[2] = DatasetEntry(2, 'other.csv', other, {}, FileSource('other.csv', 1))
    session._next_dataset_id = 3
    draft = DatasetDraft(session, 1)
    draft.apply(edit_operation('join_columns', other=2))
    step = draft.steps[-1]
    assert isinstance(step, EditOperation) and isinstance(snapshot := step.value('other'), DatasetSnapshot)
    assert snapshot == DatasetSnapshot(2, other) and snapshot.dataset.data is other.data      # 共用数值
    current = draft.current
    assert current.units == ['t(s)', 'V1', 'V2', 'W'] * 2 and draft.points_usable
    assert current.father_idx == [0, 1, 2, -1, 3, 4, 5, -1] and current.initial_idx[3] == -1
    assert edit_step_summary(step) == ui_text('editdataset.summary_join_columns', other='#2')

    session.delete_dataset(2)
    draft.undo()
    draft.redo()
    saved = session.add_edited_dataset(1, draft.base, draft.steps_to_save())
    assert session.entry(saved).dataset.father_idx == current.father_idx

    appended = DatasetDraft(session, 1)
    appended.apply(edit_operation('join_samples', other=1))
    assert appended.current.sample_idx == [0] * 3 + [1] * 3 + [2] * 3 + [3] * 3
    assert appended.current.father_idx == [0, 1, 2, 3, 4, 5] + [-1] * 6 and not appended.points_usable


def test_rows_from_points_become_snapshots(session):
    """引用点结果的裁切在应用时换成行号快照（各通道用自己的点，或都用某个通道的点），并记下引用；
    之后点结果删掉也照样撤销、重做。行号或编号变过以后起始点不再可用，再引用就报错，草稿不变；
    只改标题、样品名的步骤不影响。"""
    found_id = onset_points(session)
    draft = DatasetDraft(session, 1)
    rows = point_rows(points(session.entry(found_id).dataset, draft.base))
    draft.apply(edit_operation('set_units', units=((2, 'V2 (V)'),)))
    assert draft.points_usable
    draft.apply(edit_operation('trim_rows', start=RowsFromPoints(found_id), channels=(1, 2), x=0))
    step = draft.steps[-1]
    assert isinstance(step, EditOperation) and isinstance(start := step.value('start'), RowsSnapshot)
    assert dict(start.values) == rows and start.source == RowsFromPoints(found_id)
    assert rows == {(0, 1): 12, (0, 2): 20, (1, 1): 20, (1, 2): None}         # 样品 1 的 V2 没检出
    expected = trim_rows(set_units(draft.base, {2: 'V2 (V)'}), rows, channels=[1, 2], x=0)
    assert same(draft.current, expected)
    assert not draft.points_usable

    session.delete_dataset(found_id)
    draft.undo()
    draft.redo()                                                               # 重放只用快照
    assert same(draft.current, expected)
    before = (draft.position, draft.history, draft.current)
    with desktop_key('error.editdataset.points_unusable'):
        draft.apply(edit_operation('trim_rows', start=RowsFromPoints(found_id), channels=(1,)))
    assert (draft.position, draft.history, draft.current) == before

    shared = DatasetDraft(session, 1)
    found_id = onset_points(session)
    with raises_key(PlotlibValueError, 'compute.point_rows_channel', channel=99):
        shared.apply(edit_operation('trim_rows', start=RowsFromPoints(found_id, channel=99), channels=(1,)))
    shared.apply(edit_operation('trim_rows', start=RowsFromPoints(found_id, channel=1), channels=(1, 2), x=None))
    trim = shared.steps[-1]
    assert isinstance(trim, EditOperation) and isinstance(start := trim.value('start'), RowsSnapshot)
    assert dict(start.values) == {(s, c): rows[(s, 1)] for s in (0, 1) for c in (1, 2)}   # 都用 V1 的点

    inclusive = DatasetDraft(session, 1)            # 终点含点所在的行：offset 加在检出的行上，没检出仍是 None
    inclusive.apply(edit_operation('trim_rows', end=RowsFromPoints(found_id, offset=1), channels=(1, 2), x=None))
    trim = inclusive.steps[-1]
    assert isinstance(trim, EditOperation) and isinstance(end := trim.value('end'), RowsSnapshot)
    assert end.source == RowsFromPoints(found_id, offset=1)
    assert dict(end.values) == {key: None if row is None else row + 1 for key, row in rows.items()}


def test_draft_undo_redo_and_failures_keep_state(session):
    """撤销、重做只移动位置；撤销后做新的一步，丢掉可重做的部分。出错的一步不改草稿；
    没得撤销、重做时报错。dirty、can_undo、can_redo 跟着位置变。"""
    draft = DatasetDraft(session, 1)
    assert (draft.dirty, draft.can_undo, draft.can_redo, draft.position) == (False, False, False, 0)
    assert same(draft.current, draft.base)
    steps = [edit_operation('set_units', units=((1, 'A'),)), edit_operation('pick_channels', channels=(1, 2)),
             edit_operation('delete_rows', ranges=((0, 2),))]
    results = [draft.base]
    for step in steps:
        draft.apply(step)
        results.append(step.apply(results[-1]))
    assert same(draft.current, results[3]) and draft.history == tuple(steps)
    draft.undo()
    draft.undo()
    assert draft.position == 1 and same(draft.current, results[1]) and draft.can_redo
    assert draft.steps == (steps[0],) and draft.history == tuple(steps)
    draft.redo()
    assert same(draft.current, results[2])
    draft.apply(edit_operation('insert_index'))
    assert draft.history == (steps[0], steps[1], edit_operation('insert_index')) and not draft.can_redo

    before = (draft.position, draft.history, draft.current)
    with pytest.raises(PlotlibError):
        draft.apply(edit_operation('pick_channels', channels=(9,)))
    assert (draft.position, draft.history, draft.current) == before
    with desktop_key('error.editdataset.no_redo'):
        draft.redo()
    for _ in range(3):
        draft.undo()
    assert (draft.dirty, draft.can_undo) == (False, False)
    with desktop_key('error.editdataset.no_undo'):
        draft.undo()


def test_draft_anchors_lineage_to_its_base(session):
    """草稿给底数据集套壳：father_idx 是各列在底数据集里的位置，initial_idx 不变，数值不复制；
    底数据集本身是派生的（father_idx 指向更上一级）也一样。会话里的数据集不被改动。"""
    found_id = onset_points(session)                                          # 提取结果：12 列，father 指向数据集 1
    entry = session.entry(found_id)
    original = (list(entry.dataset.father_idx), list(entry.dataset.initial_idx))
    draft = DatasetDraft(session, found_id)
    assert draft.base.father_idx == list(range(12)) and draft.base.initial_idx == original[1]
    assert np.shares_memory(draft.base.data, entry.dataset.data)
    draft.apply(edit_operation('pick_channels', channels=(2, 0)))
    assert draft.current.father_idx == [2, 0, 8, 6]
    assert (entry.dataset.father_idx, entry.dataset.initial_idx) == original
    assert (draft.base_id, draft.base_name) == (found_id, entry.name)


def test_table_edit_locks_the_draft(session):
    """表格编辑：进入时锁定、交出 TableData；锁定期间应用、撤销、重做、再进入、保存都拒绝。
    完成时和编辑前比：没变只解锁；只改了格子（含末尾增删行）记格子和行数；改了表头存整表；
    删掉或清空末尾的行只记新的行数；直接改交出去的表也算改动（交出的是副本）；
    校验不过保持锁定、不加步骤；取消丢掉改动。不在编辑时完成或取消报错。制表符文本也能完成。
    列删光也行：草稿和保存都允许空表（用户定，可以先清空再整块粘贴）。"""
    draft = DatasetDraft(session, 1)
    draft.apply(edit_operation('set_units', units=((1, 'A'),)))
    table = draft.begin_table_edit()
    assert same(from_table_data(table), draft.current) and draft.locked
    for call in (lambda: draft.apply(edit_operation('insert_index')), draft.undo, draft.redo, draft.begin_table_edit,
                 draft.steps_to_save):
        with desktop_key('error.editdataset.locked'):
            call()
    draft.finish_table_edit(table)                                             # 没改：只解锁
    assert not draft.locked and draft.position == 1

    table = draft.begin_table_edit()
    values = table.values.copy()
    values[1, 2] = 99.0
    draft.finish_table_edit(replace(table, values=values))
    step = draft.steps[-1]
    assert step == EditTable(cells=((1, 2, 99.0),), rows=41) and draft.position == 2
    assert same(draft.current, from_table_data(replace(table, values=values)))

    table = draft.begin_table_edit()
    grown = np.vstack([table.values, np.full((1, 6), np.nan)])
    grown[41, 1] = 5.0                                                         # 在最后一行下面接着填
    draft.finish_table_edit(replace(table, values=grown))
    assert draft.steps[-1] == EditTable(cells=((41, 1, 5.0),), rows=42)
    assert draft.current.data.shape == (42, 6)

    for change, rows in ((lambda v: v[:-1], 41), (lambda v: np.vstack([v[:-2], np.full((1, 6), np.nan)]), 40),
                         (lambda v: v[:0], 0)):
        table = draft.begin_table_edit()
        draft.finish_table_edit(replace(table, values=change(table.values.copy())))   # 删掉、清空末尾的行
        assert draft.steps[-1] == EditTable(cells=(), rows=rows) and draft.current.data.shape == (rows, 6)
        draft.undo()
    table = draft.begin_table_edit()
    table.values[0, 1] = 999.0                                                 # 直接改交出去的表
    draft.finish_table_edit(table)
    assert draft.steps[-1] == EditTable(cells=((0, 1, 999.0),), rows=42)
    draft.undo()

    text = to_table(draft.current).replace('\tA\t', '\tB\t')
    draft.begin_table_edit()
    draft.finish_table_edit(text)                                              # 改了表头：整表
    whole = draft.steps[-1]
    assert isinstance(whole, EditTable) and whole.table is not None and whole.cells is None
    assert draft.current.units[1] == 'B'
    draft.undo()
    draft.redo()
    assert draft.current.units[1] == 'B'

    position = draft.position
    draft.begin_table_edit()
    with raises_key(PlotlibValueError, 'editdataset.table_cell', row=0, column=1):
        draft.finish_table_edit(to_table(draft.current).replace('\t0.0\t0.0\t', '\t0.0\tx\t', 1))
    assert draft.locked and draft.position == position
    draft.cancel_table_edit()
    assert not draft.locked and draft.position == position
    for call in (lambda: draft.finish_table_edit(text), draft.cancel_table_edit):
        with desktop_key('error.editdataset.not_editing'):
            call()
    draft.begin_table_edit()
    draft.finish_table_edit('sample\nname\nunit\n')
    assert draft.current.data.shape == (0, 0)
    empty = session.add_edited_dataset(1, draft.base, draft.steps_to_save())
    assert session.entry(empty).dataset.data.shape == (0, 0)
    assert edit_result_values(draft.preview())['columns'] == [] and edit_draft_state(session, draft)['channels'] == []


def test_draft_preview_reports_the_latest_trim(session):
    """预览带结果、锁定状态、历史和位置、各样品有效行数；最近一步是裁行时另给各（样品, 通道）实际裁到的起止行
    （裁前编号；终点不设限时是该列的有效行数，超出时截到有效行数）、没检出的通道和 X 方式，别的步骤不给。"""
    draft = DatasetDraft(session, 1)
    snapshot = RowsSnapshot(values=(((0, 1), 3), ((0, 2), 5), ((1, 1), 5), ((1, 2), None)))
    preview = draft.apply(edit_operation('trim_rows', start=snapshot, channels=(1, 2), x=0))
    assert preview.dataset is draft.current and not preview.locked
    assert dict(preview.starts) == {(0, 1): 3, (0, 2): 5, (1, 1): 5, (1, 2): None}
    assert dict(preview.ends) == {(0, 1): 41, (0, 2): 41, (1, 1): 32, (1, 2): None}
    assert preview.undetected == ((1, 2),) and preview.x == 0
    assert dict(preview.sample_rows) == {0: 38, 1: 27}
    assert (preview.position, preview.history) == (1, draft.history)
    limited = draft.apply(edit_operation('trim_rows', start=1, length=50, channels=(1,), x=None))
    assert dict(limited.starts) == {(0, 1): 1, (1, 1): 1} and dict(limited.ends) == {(0, 1): 38, (1, 1): 27}
    plain = draft.apply(edit_operation('set_units', units=((1, 'A'),)))
    assert (plain.starts, plain.ends, plain.undetected, plain.x) == ((), (), (), None)
    assert draft.preview().dataset is draft.current


def test_result_cache_is_bounded_and_does_not_change_results(session, monkeypatch):
    """结果缓存最多 5 份，也受字节上限约束；缓存丢了就从最近的一份重放，结果和逐步套用的一样。"""
    draft = DatasetDraft(session, 1)
    steps = [edit_operation('set_units', units=((1, f'U{k}'),)) if k % 2
             else edit_operation('insert_index', at=0, unit=f'i{k}') for k in range(12)]
    results = [draft.base]
    for step in steps:
        draft.apply(step)
        results.append(step.apply(results[-1]))
        assert len(draft._cache) <= 5
    for position in (3, 0, 9, 12, 1):
        while draft.position > position:
            draft.undo()
        while draft.position < position:
            draft.redo()
        assert same(draft.current, results[position]), position
    monkeypatch.setattr(editdataset, '_CACHE_BYTES', results[-1].data.nbytes * 2)
    tight = DatasetDraft(session, 1)
    for step in steps:
        tight.apply(step)
    assert sum(result.data.nbytes for result in tight._cache.values()) <= results[-1].data.nbytes * 2
    assert same(tight.current, results[-1])


def test_saving_registers_a_derived_dataset(session):
    """保存：按步骤从底数据集重算，登记成派生数据集（父编号是底数据集，father_idx 指向它的列），结果和草稿一样；
    来源记下步骤，整表的表格编辑只留形状；默认名字接说明；通知一次。底数据集删了也能保存。
    没有步骤、引用还没换成快照、整表只剩形状的步骤、库报错时会话不变、不通知。"""
    heard = []
    session.subscribe(lambda topic, item: heard.append((topic, item)))
    draft = DatasetDraft(session, 1)
    draft.apply(edit_operation('pick_channels', channels=(2, 0)))
    draft.begin_table_edit()
    draft.finish_table_edit(to_table(draft.current).replace('\tV2\t', '\tW\t'))
    steps = draft.steps_to_save()
    saved_id = session.add_edited_dataset(draft.base_id, draft.base, steps, description='数据集处理')
    entry = session.entry(saved_id)
    assert same(entry.dataset, draft.current) and entry.dataset.father_idx == [2, 0, 5, 3]
    assert entry.name == 'base.csv（数据集处理）' and entry.schemes == {}
    assert isinstance(entry.source, DerivedSource) and entry.source.parent_id == 1
    assert entry.source.description == '数据集处理' and entry.source.compute is None
    recorded = entry.source.edits
    assert recorded is not None and recorded[0] == steps[0]
    assert isinstance(recorded[1], EditTable) and recorded[1].table is None and recorded[1].shape == (41, 4)
    assert heard == [('datasets', saved_id)]

    session.delete_dataset(1)
    other = session.add_edited_dataset(1, draft.base, (edit_operation('set_units', units=((1, 'X'),)),), name='kept')
    assert session.entry(other).name == 'kept' and session.entry(other).source.parent_id == 1

    heard.clear()
    count, next_id = len(session.datasets), session._next_dataset_id
    for steps, key in (((), 'error.editdataset.unchanged'),
                       ((edit_operation('trim_rows', start=RowsFromPoints(5)),), 'error.editdataset.unresolved'),
                       ((recorded[1],), 'error.editdataset.not_replayable')):
        with desktop_key(key):
            session.add_edited_dataset(1, draft.base, steps)
    with pytest.raises(PlotlibError):
        session.add_edited_dataset(1, draft.base, (edit_operation('pick_channels', channels=(9,)),))
    with raises_key(PlotlibTypeError, 'dataset.output_table'):      # 输出表不进目录
        session.add_edited_dataset(1, OutputTable.from_dataset(draft.base), (edit_operation('sort_rows', channel=0),))
    assert (len(session.datasets), session._next_dataset_id, heard) == (count, next_id, [])


def test_source_steps_hold_no_data(session):
    """来源里的步骤去掉数据、说明不变：表格编辑只留格数和行数，拼接只留编号；先转换类型再编辑的一步也一样。"""
    session.datasets[2] = DatasetEntry(2, 'other', base_dataset(), {}, FileSource('other', 3))
    session._next_dataset_id = 3
    draft = DatasetDraft(session, 1)
    draft.apply(edit_operation('join_samples', other=2))
    table = draft.begin_table_edit()
    values = table.values.copy()
    values[:4, 1] = 9.0
    draft.finish_table_edit(replace(table, values=values))
    steps = (*draft.steps_to_save(), ConvertTable('dataset', EditTable(cells=((0, 0, 1.0),), rows=41)))
    saved = session.entry(session.add_edited_dataset(1, draft.base, steps))
    assert isinstance(saved.source, DerivedSource)
    recorded = saved.source.edits or ()
    assert recorded == (edit_operation('join_samples', other=2), EditTable(rows=41, cell_count=4),
                        ConvertTable('dataset', EditTable(rows=41, cell_count=1)))
    assert [edit_step_summary(step) for step in recorded] == [edit_step_summary(step) for step in steps]


def test_saving_keeps_groups_by_column_source(session):
    """保存时带上父数据集此刻的分组方案（顺序、样式照旧，之后各自独立），先通知数据集再通知分组。样品换了编号
    （挑选、重排、表格里改样品号）时组成员跟着换；删掉的样品从组里去掉，空了的组和方案不留；拼进来的样品不归组，
    占用旧编号也一样。一个样品拆成几个、两个样品的列并成一个、表格没有来源列、父数据集删了时没有分组方案。"""
    third = DataSet().form_array(np.ones((5, 3)), ['S2'] * 3, ['t(s)', 'V1', 'V2'], 2, repeat_times=3)
    session.datasets[1] = replace(session.entry(1), dataset=session.entry(1).dataset.expandata(third))
    session.datasets[2] = DatasetEntry(2, 'one', pick_samples(session.entry(1).dataset, [2]), {}, FileSource('one', 3))
    session._next_dataset_id = 3
    draft = DatasetDraft(session, 1)                    # 方案在打开草稿之后才建，保存时照样带上
    session.add_scheme(1, config={'甲': {'num': [2, 0], 'color': 'red'}, '乙': {'num': [1]}})
    session.add_scheme(1, config={'单': {'num': [2]}})
    whole = {'分组方案 1': {'甲': [2, 0], '乙': [1]}, '分组方案 2': {'单': [2]}}
    first_two = {'分组方案 1': {'甲': [0], '乙': [1]}}

    def members(dataset_id: int) -> dict:
        return {name: {group: list(groups.sample_ids(group)) for group in groups.names}
                for name, groups in session.entry(dataset_id).schemes.items()}

    def edited(change) -> EditTable:
        return EditTable(table=change(to_table_data(draft.base)))

    joined = edit_operation('join_samples', other=2).resolved(session, draft.base)
    cases = [
        ([edit_operation('delete_rows', ranges=((0, 2),))], whole),
        ([edit_operation('delete_channels', channels=(1,)), edit_operation('insert_index', at=0, unit='n')], whole),
        ([edit_operation('split_channels', x=0, channels=(2,))], whole),
        ([joined], whole),
        ([edit_operation('delete_channels', samples=(0,))], {'分组方案 1': {'甲': [2], '乙': [1]}, '分组方案 2': {'单': [2]}}),
        ([edit_operation('pick_samples', samples=(0, 1))], first_two),
        ([edit_operation('pick_samples', samples=(0, 1)), joined], first_two),
        ([edit_operation('pick_samples', samples=(1, 2))], {'分组方案 1': {'甲': [1], '乙': [0]}, '分组方案 2': {'单': [1]}}),
        ([edit_operation('pick_samples', samples=(1, 2, 0))],
         {'分组方案 1': {'甲': [1, 2], '乙': [0]}, '分组方案 2': {'单': [1]}}),
        ([edit_operation('split_channels', x=0, y_unit='V')], {}),
        ([edited(lambda table: replace(table, samples=(1, 1, 1, 7, 7, 7, 2, 2, 2)))],
         {'分组方案 1': {'甲': [2, 1], '乙': [7]}, '分组方案 2': {'单': [2]}}),
        ([edited(lambda table: replace(table, samples=(0, 0, 0, 0, 0, 0, 2, 2, 2)))], {}),
        ([edited(lambda table: replace(table, father=None))], {}),
    ]
    heard = []
    session.subscribe(lambda topic, item: heard.append((topic, item)))
    for steps, expected in cases:
        heard.clear()
        saved = session.add_edited_dataset(1, draft.base, steps)
        assert members(saved) == expected, steps
        assert heard == [('datasets', saved)] + [('groups', saved)] * bool(expected), steps

    saved = session.add_edited_dataset(1, draft.base, cases[0][0])
    assert session.entry(saved).schemes['分组方案 1'].to_config()['甲']['color'] == 'red'
    session.delete_schemes(1, ['分组方案 1'])
    assert members(saved) == whole
    session.delete_dataset(1)
    assert members(session.add_edited_dataset(1, draft.base, cases[0][0])) == {}


def test_forms_convert_edit_values_and_steps():
    """通用表单和步骤来回转换不丢信息：第一期 8 种操作，裁行的四种边界（不限、行号、点结果引用、带来源的快照）；
    只收通用表单，表格提交、旧的专门表单和不认识的边界种类都报表单错误。行号的换算见下一条测试。
    任一登记的操作都能按名字和表单参数生成一步（数据集编号换成引用）；不认识的登记名、参数名报错。"""
    forms_values = [
        {'kind': 'trim_rows', 'start': {'kind': 'points', 'dataset': 3, 'channel': None},
         'end': {'kind': 'unbounded'}, 'length': 5, 'channels': [1, 2], 'x': 0},
        {'kind': 'trim_rows', 'start': {'kind': 'row', 'row': 2},
         'end': {'kind': 'snapshot', 'values': {(0, 1): 7, (1, 1): None},
                 'source': {'kind': 'points', 'dataset': 3, 'channel': 1}},
         'length': None, 'channels': None, 'x': 'index'},
        {'kind': 'trim_rows', 'start': {'kind': 'snapshot', 'values': {(0, 1): 4}}, 'end': {'kind': 'unbounded'},
         'length': None, 'channels': [1], 'x': None},
        {'kind': 'delete_rows', 'ranges': [(1, 3), (5, 6)], 'samples': [1]},
        {'kind': 'delete_channels', 'samples': None, 'channels': [2], 'units': ['V2'], 'names': None},
        {'kind': 'pick_channels', 'channels': [2, 0]},
        {'kind': 'pick_samples', 'samples': [1, 0]},
        {'kind': 'insert_index', 'at': 1, 'unit': 'n'},
        {'kind': 'set_units', 'units': {1: 'U1', 2: 'U2'}},
        {'kind': 'rename_samples', 'names': {0: 'Run A'}},
    ]
    steps = [edit_step(operation_form(values)) for values in forms_values]
    assert steps[0] == edit_operation('trim_rows', start=RowsFromPoints(3), end=None, length=5, channels=(1, 2), x=0)
    assert isinstance(steps[1], EditOperation)
    assert steps[1].value('end') == RowsSnapshot(values=(((0, 1), 7), ((1, 1), None)),
                                                 source=RowsFromPoints(3, 1, offset=1))
    assert steps[3] == edit_operation('delete_rows', ranges=((0, 3), (4, 6)), samples=(1,))
    assert steps[8] == edit_operation('set_units', units=((1, 'U1'), (2, 'U2')))
    assert [form_values(step) for step in steps] == forms_values
    for wrong in ({'kind': 'edit_table', 'table': 'x'}, forms_values[3],        # 旧的专门表单不再收
                  operation_form({**forms_values[0], 'start': {'kind': 'nope'}})):
        with desktop_key('error.form.option_invalid'):
            edit_step(wrong)                                                    # type: ignore[arg-type]

    mask = operation_step('mask_rows', {'channel': 1, 'low': 0.5, 'high': None, 'keep': False, 'samples': [0]})
    assert mask == edit_operation('mask_rows', channel=1, low=0.5, high=None, keep=False, samples=(0,))
    assert edit_step({'kind': 'operation', 'name': 'mask_rows',
                      'params': {'channel': 1, 'low': 0.5, 'high': None, 'keep': False, 'samples': [0]}}) == mask
    assert operation_step('trim_rows', {'start': {'kind': 'row', 'row': 3}}) == edit_operation('trim_rows', start=2)
    assert operation_step('join_columns', {'other': 4}).value('other') == FromDataset(4)
    for call in (lambda: operation_step('nope', {}), lambda: operation_step('mask_rows', {'bogus': 1})):
        with desktop_key('error.form.option_invalid'):
            call()


def test_operation_items_project_the_registry():
    """登记表的投影：按登记顺序列出全部操作（含脚本登记的），参数按显示顺序，带类型、能否写 None、写了的约束；
    有默认值才带 default（None 原样，元组换成列表），没写的约束不出现。"""
    items = edit_operation_items()
    assert [item['name'] for item in items] == list(edit_operations())
    by_name = {item['name']: item['parameters'] for item in items}
    assert by_name['trim_rows'] == [
        {'name': 'channels', 'type': 'channels', 'optional': True, 'default': None, 'none_means': 'all', 'exclude': 'x'},
        {'name': 'start', 'type': 'row_start', 'optional': True, 'default': None},
        {'name': 'end', 'type': 'row_end', 'optional': True, 'default': None},
        {'name': 'length', 'type': 'length', 'optional': True, 'default': None},
        {'name': 'x', 'type': 'x', 'optional': True, 'default': 'index'}]
    assert by_name['insert_index'][0] == {'name': 'at', 'type': 'integer', 'optional': False, 'default': 0, 'minimum': 0}
    assert by_name['pick_samples'] == [{'name': 'samples', 'type': 'samples', 'optional': False, 'ordered': True}]
    assert by_name['drop_empty_rows'][0] == {'name': 'how', 'type': 'choice', 'optional': False, 'default': 'all',
                                              'choices': ['all', 'any']}
    assert by_name['delete_channels'][2] == {'name': 'units', 'type': 'texts', 'optional': True, 'default': None,
                                              'none_means': 'omit', 'source': 'units'}
    assert by_name['join_columns'] == [{'name': 'other', 'type': 'dataset', 'optional': False}]


def test_step_summaries_follow_parameter_types():
    """步骤说明按登记名取模板、参数按类型写成文字：通道写 cN，没写的取默认值（不限、全部样品、沿用原标题），
    真假值和选项各有文字（脚本登记的选项也用 ``editdataset.choice_<参数>_<值>``）；没有模板的脚本登记操作写成
    「登记名：参数 = 值」，只列写了的参数。"""
    sep = ui_text('provenance.separator')
    unbounded, every_sample = ui_text('editdataset.bound_unbounded'), ui_text('editdataset.all_samples')
    cases = [
        (edit_operation('pick_channels', channels=(2, 0)),
         ui_text('editdataset.summary_pick_channels', channels=f'c2{sep}c0')),
        (edit_operation('mask_rows', channel=1, low=0.5),
         ui_text('editdataset.summary_mask_rows_keep', channel='c1', low='0.5', high=unbounded, samples=every_sample)),
        (edit_operation('mask_rows', channel=1, high=2, keep=False, samples=(1, 0)),
         ui_text('editdataset.summary_mask_rows_drop', channel='c1', low=unbounded, high='2', samples=f'1{sep}0')),
        (edit_operation('sort_rows', channel=2, descending=True),
         ui_text('editdataset.summary_sort_rows', channel='c2', order=ui_text('editdataset.order_descending'),
                 samples=every_sample)),
        (edit_operation('drop_empty_rows', how='any'),
         ui_text('editdataset.summary_drop_empty_rows', how=ui_text('editdataset.choice_how_any'),
                 channels=ui_text('editdataset.every_channel'), samples=every_sample)),
        (edit_operation('split_channels', x=0),
         ui_text('editdataset.summary_split_channels', x='c0', channels=ui_text('editdataset.all_channels'),
                 y_unit=ui_text('editdataset.value_unchanged'))),
        (edit_operation('join_samples', other=3), ui_text('editdataset.summary_join_samples', other='#3')),
    ]
    for step, text in cases:
        assert edit_step_summary(step) == text, step

    def tagged(dataset, tag='*', twice=False, how='all'):
        return dataset

    register_edit('test_gui_tagged', tagged, parameters=[EditParameter('tag', 'text'), EditParameter('twice', 'bool'),
                                                         EditParameter('how', 'choice', choices=('all', 'any'))],
                  keeps_rows=True, keeps_ids=True)
    yes, any_empty = ui_text('editdataset.value_yes'), ui_text('editdataset.choice_how_any')
    assert edit_step_summary(edit_operation('test_gui_tagged', twice=True, how='any')) == ui_text(
        'editdataset.summary_operation', name='test_gui_tagged', params=f'twice = {yes}{sep}how = {any_empty}')


def test_views_project_the_draft_for_the_window(session):
    """给窗口的数据：草稿状态（底数据集、锁定与能否撤销重做、样品和通道、能用的点结果及各样品参与检测的通道、
    不可用的原因、历史说明和位置）；结果视图（列、总行数、按样品有效行数取数、补位格为 None、最近一步裁行的明细）；
    表格报错换算成（field, row, column）；目录悬停列出处理步骤。"""
    found_id = onset_points(session)
    draft = DatasetDraft(session, 1)
    state = edit_draft_state(session, draft)
    assert state['base'] == {'id': 1, 'name': 'base.csv'}
    assert (state['locked'], state['dirty'], state['can_undo'], state['can_redo']) == (False, False, False, False)
    assert state['samples'] == sample_items(draft.current) and state['channels'] == channel_items(draft.current)
    [source] = state['point_sources']
    assert (source['id'], source['channels']) == (found_id, [1, 2])
    assert source['coverage'] == [{'sample': 0, 'channels': [1, 2]}, {'sample': 1, 'channels': [1, 2]}]
    assert state['points_reason'] is None and (state['history'], state['history_index']) == ([], 0)
    assert state.get('datasets') == [option for option in dataset_options(session) if option['id'] != 1]
    assert [option['id'] for option in state.get('datasets', [])] == [found_id]                # 拼接候选不含底数据集

    preview = draft.apply(edit_operation('trim_rows', start=RowsFromPoints(found_id), channels=(1, 2), x=0))
    draft.apply(edit_operation('set_units', units=((1, 'A'),)))
    draft.undo()
    state = edit_draft_state(session, draft)
    assert state['point_sources'] == [] and state['points_reason'] == ui_text('editdataset.points_changed')
    assert [item['kind'] for item in state['history']] == ['trim_rows', 'set_units'] and state['history_index'] == 1
    assert state['history'][1]['summary'] == edit_step_summary(edit_operation('set_units', units=((1, 'A'),)))
    assert state['can_undo'] and state['can_redo']

    values = edit_result_values(preview)
    dataset = preview.dataset
    assert values['columns'] == preview_column_items(dataset) and values['row_count'] == dataset.data.shape[0]
    assert values.get('column_names') == list(dataset.names)
    assert values['sample_rows'] == dict(preview.sample_rows) and values['x'] == 0
    assert values['starts'] == dict(preview.starts) and values['ends'] == dict(preview.ends)
    assert values['undetected'] == [(1, 2)]
    reader = values['reader']
    rows = dict(preview.sample_rows)
    assert reader(0, 0, 1) == dataset.data[0, dataset.column_positions[(0, 1)]]
    assert reader(rows[1] - 1, 1, 0) is not None and reader(rows[1], 1, 0) is None      # 补位格
    assert reader(0, 1, 2) is None                                             # 没检出：整列为空
    assert reader(0, 7, 0) is None

    try:                                            # 各种报错的文字和定位见下面的行号测试；这里走一遍真的提交
        from_table(to_table(draft.current).replace('\tt(s)\t', '\tT\t', 1))
    except PlotlibError as error:
        item = edit_table_error_values(error)
        assert (item['key'], item['field'], item['row'], item['column']) == ('dataset.unit_mismatch', 'unit', None, 3)

    saved = session.add_edited_dataset(1, draft.base, draft.steps_to_save(), description='数据集处理')
    [item] = [item for item in dataset_items(session) if item['id'] == saved]
    assert item.get('source', '').splitlines()[1:] == ['数据集处理', edit_step_summary(draft.steps[0])]


def test_forms_use_interface_row_numbers():
    """工作台的表单行号从 1 数、两头都含：起点第 r 行 → r - 1，终点第 r 行 → r，删第 a～b 行 → [a - 1, b)，
    按通道给定的行号同样换算（None 不变）；终点取点结果（含快照的来源）时含点所在的行（offset=1），起点不加；
    回填表单时换回来。行号不是从 1 起的整数、删行范围倒过来或写错形状时报表单错误。"""
    cases = [
        ({'kind': 'trim_rows', 'start': {'kind': 'row', 'row': 3}, 'end': {'kind': 'row', 'row': 5},
          'length': None, 'channels': None, 'x': 'index'},
         edit_operation('trim_rows', start=2, end=5, length=None, channels=None, x='index')),
        ({'kind': 'trim_rows', 'start': {'kind': 'points', 'dataset': 3, 'channel': None},
          'end': {'kind': 'points', 'dataset': 3, 'channel': 1}, 'length': None, 'channels': [1], 'x': None},
         edit_operation('trim_rows', start=RowsFromPoints(3), end=RowsFromPoints(3, 1, offset=1), length=None,
                        channels=(1,), x=None)),
        ({'kind': 'trim_rows', 'start': {'kind': 'snapshot', 'values': {(0, 1): 1, (1, 1): None}},
          'end': {'kind': 'snapshot', 'values': {(0, 1): 8, (1, 1): None},
                  'source': {'kind': 'points', 'dataset': 3, 'channel': 1}},
          'length': None, 'channels': [1], 'x': 0},
         edit_operation('trim_rows', start=RowsSnapshot(values=(((0, 1), 0), ((1, 1), None))),
                        end=RowsSnapshot(values=(((0, 1), 8), ((1, 1), None)), source=RowsFromPoints(3, 1, offset=1)),
                        length=None, channels=(1,), x=0)),
        ({'kind': 'trim_rows', 'start': {'kind': 'row', 'row': 1}, 'end': {'kind': 'unbounded'},
          'length': 4, 'channels': None, 'x': 'index'},
         edit_operation('trim_rows', start=0, end=None, length=4, channels=None, x='index')),     # 长度不换算
        ({'kind': 'delete_rows', 'ranges': [(1, 1), (3, 5)], 'samples': [0]},
         edit_operation('delete_rows', ranges=((0, 1), (2, 5)), samples=(0,))),
    ]
    for values, step in cases:
        assert edit_step(operation_form(values)) == step
        assert form_values(step) == values

    trim = cases[0][0]
    for row in (0, -1, True, 2.5, '3'):
        for field in ('start', 'end'):
            with desktop_key('error.form.row_number'):
                edit_step(operation_form({**trim, field: {'kind': 'row', 'row': row}}))
        with desktop_key('error.form.row_number'):
            edit_step(operation_form({**trim, 'end': {'kind': 'snapshot', 'values': {(0, 1): row}}}))
    for ranges in ([(0, 2)], [(3, 2)], [(1, 2.5)], [(1,)], [(True, 2)]):
        with desktop_key('error.form.row_range'):
            edit_step(operation_form({'kind': 'delete_rows', 'ranges': ranges, 'samples': None}))


def test_views_use_interface_row_numbers(session):
    """工作台的投影：已登记数据集和草稿结果都带和列等序的实际列名、父列、原始列（内部编码），补位格为 None；
    草稿结果另给各列裁切区间的显示文字（从 1 数、两头都含，单行写「第 r 行」，没检出写「未检出」）；
    步骤说明和表格报错文字从 1 数，定位坐标照旧从 0 数，不能定位的报错用库的原文、坐标为 None；
    草稿状态的历史说明和目录悬停也从 1 数。"""
    dataset = session.entry(1).dataset
    table = workbench_table_values(dataset)
    assert table['columns'] == preview_column_items(dataset) and table['column_names'] == list(dataset.names)
    assert (table['father'], table['initial']) == (list(dataset.father_idx), list(dataset.initial_idx))
    assert table['row_count'] == 41
    reader = table['reader']
    assert reader(31, 1, 0) == dataset.data[31, dataset.column_positions[(1, 0)]] and reader(32, 1, 0) is None
    assert reader(0, 7, 0) is None

    found_id = onset_points(session)
    draft = DatasetDraft(session, 1)
    picked = edit_result_values(draft.apply(edit_operation('pick_channels', channels=(2, 0))))
    assert picked['father'] == [2, 0, 5, 3]                                    # 指向底数据集的列
    assert picked['initial'] == [dataset.initial_idx[i] for i in (2, 0, 5, 3)]
    assert picked['column_names'] == list(draft.current.names) and picked['range_labels'] == {}
    draft = DatasetDraft(session, 1)
    trim = edit_operation('trim_rows', start=RowsFromPoints(found_id), channels=(1, 2), x=0)
    trimmed = edit_result_values(draft.apply(trim))
    assert trimmed['range_labels'] == {
        (0, 1): ui_text('editdataset.range_rows', start=13, end=41),
        (0, 2): ui_text('editdataset.range_rows', start=21, end=41),
        (1, 1): ui_text('editdataset.range_rows', start=21, end=32),
        (1, 2): ui_text('editdataset.undetected'),
    }
    one_row = edit_operation('trim_rows', start=4, end=5, channels=(1,), x=None)
    single = edit_result_values(DatasetDraft(session, 1).apply(one_row))
    assert set(single['range_labels'].values()) == {ui_text('editdataset.bound_row', row=5)}

    row = ui_text('editdataset.bound_row', row=3)
    assert edit_step_summary(edit_operation('trim_rows', start=2, end=5, channels=(1,))) == ui_text(
        'editdataset.summary_trim_rows', channels='c1', start=row, end=ui_text('editdataset.bound_row', row=5),
        x=ui_text('compute.x_index'))
    for ranges, shown in ((((2, 5),), '3～5'), (((0, 1),), '1')):
        assert edit_step_summary(edit_operation('delete_rows', ranges=ranges)) == ui_text(
            'editdataset.summary_delete_rows', ranges=shown)

    father = ui_text('editdataset.header_father')
    errors = [
        (PlotlibValueError('editdataset.table_cell', row=2, column=3, value='x'),
         ui_text('editdataset.error_cell', row=3, column=4, value='x'), ('data', 2, 3)),
        (PlotlibValueError('editdataset.table_width', row=1, column=5, columns=4),
         ui_text('editdataset.error_width', row=2, column=6, columns=4), ('data', 1, 5)),
        (PlotlibValueError('editdataset.table_row_label', row=0, value='r'),
         ui_text('editdataset.error_row_label', row=1, value='r'), ('label', 0, None)),
        (PlotlibValueError('editdataset.table_sample', column=1, value='a'),
         ui_text('editdataset.error_sample', column=2, value='a'), ('sample', None, 1)),
        (PlotlibValueError('editdataset.table_lineage', field='father', column=2, value='a'),
         ui_text('editdataset.error_lineage', field=father, column=3, value='a'), ('father', None, 2)),
        (PlotlibTypeError('editdataset.table_text', field='unit', column=0, value=3),
         ui_text('editdataset.error_text', field=ui_text('editdataset.header_unit'), column=1, value=3),
         ('unit', None, 0)),
        (PlotlibValueError('dataset.unit_mismatch', channel=0, expected='t(s)', column=3, sample=1, unit='T'),
         ui_text('editdataset.error_unit_mismatch', channel=0, expected='t(s)', column=4, sample=1, unit='T'),
         ('unit', None, 3)),
    ]
    for error, message, place in errors:
        item = edit_table_error_values(error)
        assert (item['key'], item['message']) == (error.key, message), error.key
        assert (item['field'], item['row'], item['column']) == place, error.key
    labels = PlotlibValueError('editdataset.table_labels', labels=['x'])
    item = edit_table_error_values(labels)
    assert (item['message'], item['field'], item['row'], item['column']) == (str(labels), None, None, None)

    draft = DatasetDraft(session, 1)                # 草稿历史和目录悬停的说明
    draft.apply(edit_operation('delete_rows', ranges=((2, 5),)))
    shown = ui_text('editdataset.summary_delete_rows', ranges='3～5')
    assert edit_draft_state(session, draft)['history'][0]['summary'] == shown
    saved = session.add_edited_dataset(1, draft.base, draft.steps_to_save())
    [item] = [item for item in dataset_items(session) if item['id'] == saved]
    assert item.get('source', '').splitlines()[-1] == shown


def test_draft_converts_to_an_output_table(session):
    """草稿转成输出表：转换记成一步，之后的处理和表格编辑沿用类型，撤销、重做跟着历史位置变；
    转回时标题要一致，否则草稿不变。输出表不能引用点结果，转回后又可以。保存时自动转回，草稿历史不变。"""
    found = onset_points(session)
    from_points = edit_operation('trim_rows', start=RowsFromPoints(found), channels=(1, 2), x=0)
    draft = DatasetDraft(session, 1)
    assert draft.table_type == 'dataset'
    draft.convert('dataset')                                                    # 已经是数据集：不加步骤
    assert draft.position == 0
    draft.convert('output')
    assert (draft.steps, draft.table_type) == ((editdataset.ConvertTable('output'),), 'output')
    assert draft.current.father_idx == [0, 1, 2, 3, 4, 5] and not draft.points_usable
    state = edit_draft_state(session, draft)
    assert (state['point_sources'], state['points_reason']) == ([], ui_text('editdataset.points_output'))
    with desktop_key('error.editdataset.points_output'):
        draft.apply(from_points)

    draft.apply(edit_operation('pick_channels', channels=(0, 1)))
    table = draft.begin_table_edit()                                            # 改格、改标题都沿用输出表
    values = table.values.copy()
    values[0, 1] = 9.0
    draft.finish_table_edit(replace(table, values=values))
    assert isinstance(draft.current, OutputTable) and draft.current.data[0, 1] == 9.0
    table = draft.begin_table_edit()
    draft.finish_table_edit(replace(table, units=('t(s)', 'V1', 'max', 'V1')))
    assert draft.table_type == 'output' and draft.current.units == ['t(s)', 'V1', 'max', 'V1']
    position = draft.position
    with raises_key(PlotlibError, 'dataset.unit_mismatch', column=2, sample=1, channel=0):
        draft.convert('dataset')
    with raises_key(PlotlibError, 'dataset.unit_mismatch'):
        session.add_edited_dataset(1, draft.base, draft.steps_to_save())
    assert (draft.position, draft.table_type, len(session.datasets)) == (position, 'output', 2)

    draft.undo()                                                                # 标题又一致了
    history = draft.history
    saved = session.entry(session.add_edited_dataset(1, draft.base, draft.steps_to_save()))
    assert type(saved.dataset) is DataSet and same(saved.dataset, draft.current)
    assert isinstance(saved.source, DerivedSource) and saved.source.edits is not None
    assert edit_step_summary(saved.source.edits[-1]) == ui_text('editdataset.summary_to_dataset')
    assert draft.history == history and draft.table_type == 'output'
    draft.convert('dataset')
    assert draft.table_type == 'dataset' and type(draft.current) is DataSet
    for _ in range(draft.position):
        draft.undo()
    assert draft.table_type == 'dataset' and draft.position == 0
    draft.redo()
    assert draft.table_type == 'output'
    draft.convert('dataset')
    assert draft.points_usable and draft.apply(from_points).undetected == ((1, 2),)


def test_draft_relaxes_only_title_conflicts(session):
    """只因为标题不一致失败的改动可以改成输出表继续，和转换记成一步，撤销一次就回到转换前；
    别的错误、已经是输出表时不能放宽。查询不改草稿；整表改动存进来源时只留形状。"""
    other = base_dataset()
    other.units = ['T', 'V1', 'V2'] * 2
    session.datasets[2] = DatasetEntry(2, 'other.csv', other.update_attributes(), {}, FileSource('other.csv', 3))
    session._next_dataset_id = 3
    draft = DatasetDraft(session, 1)
    join = edit_operation('join_samples', other=2)
    with raises_key(PlotlibError, 'dataset.unit_mismatch'):
        draft.apply(join)
    issue = draft.output_issue(join)
    assert issue is not None and issue.key == 'dataset.unit_mismatch'
    assert (issue.values['column'], issue.values['expected'], issue.values['unit']) == (6, 't(s)', 'T')
    assert draft.output_issue(edit_operation('pick_channels', channels=(9,))) is None
    assert draft.output_issue(edit_operation('split_channels', x=0)) is not None    # V1、V2 标题不同，拆不进一个通道
    assert draft.position == 0

    draft.apply(join, as_output=True)
    session.delete_dataset(2)                                                   # 引用的数据集已经存成快照
    assert draft.position == 1 and draft.current.units[6] == 'T' and draft.output_issue(join) is None
    assert edit_step_summary(draft.steps[0]) == ui_text(
        'editdataset.summary_convert_then', step=edit_step_summary(edit_operation('join_samples', other=2)))
    draft.undo()
    assert draft.table_type == 'dataset' and draft.position == 0
    draft.redo()
    assert draft.table_type == 'output' and draft.current.units[6] == 'T'
    draft.undo()

    draft.begin_table_edit()
    bad = to_table(draft.current).replace('\tt(s)\t', '\tT\t', 1)
    with raises_key(PlotlibError, 'dataset.unit_mismatch', column=3):
        draft.finish_table_edit(bad)
    assert draft.locked and draft.output_issue(bad) is not None and draft.locked
    assert draft.output_issue(bad.replace('\t0.0\t', '\tx\t', 1)) is None       # 还有不是数字的格子
    draft.finish_table_edit(bad, as_output=True)
    assert (draft.position, draft.locked, draft.current.units[0]) == (1, False, 'T')
    kept = editdataset.display_step(draft.steps[0])
    assert isinstance(kept, editdataset.ConvertTable) and isinstance(kept.step, EditTable)
    assert kept.step.table is None and kept.step.shape == (41, 6)


def test_output_state_and_export_reasons(session):
    """输出表的状态：标题冲突的位置和说明、每个通道的标题变体与缺失样品；数据集时都为空。
    写不出的原因按布局、格式分别给，用界面的说法（行号、列号从 1 数，不提脚本参数）。"""
    draft = DatasetDraft(session, 1)
    state = edit_draft_state(session, draft)
    assert (state.get('table_type'), state.get('title_issue'), state.get('channel_titles')) == ('dataset', None, [])
    draft.convert('output')
    table = draft.begin_table_edit()
    draft.finish_table_edit(TableData(samples=(0, 0, 0, 1, 1), names=('S0',) * 3 + ('S1',) * 2,
                                      units=('t(s)', 'V1', 'V2', 't(s)', 'max'), father=None, initial=None,
                                      values=table.values[:, :5]))
    state = edit_draft_state(session, draft)
    assert state.get('title_issue') == {
        'message': ui_text('editdataset.error_unit_mismatch', channel=1, expected='V1', column=5, sample=1, unit='max'),
        'column': 4, 'sample': 1, 'channel': 1, 'expected': 'V1', 'unit': 'max'}
    assert state.get('channel_titles') == [{'id': 0, 'titles': [('t(s)', [0, 1])], 'missing': []},
                                           {'id': 1, 'titles': [('V1', [0]), ('max', [1])], 'missing': []},
                                           {'id': 2, 'titles': [('V2', [0])], 'missing': [1]}]
    scope = data_export_scope(draft.current)
    counts = ui_text('data_export.issue_channel_counts', sample=1, count=2, first=0, expected=3)
    assert scope == {'rows': 41, 'columns': 5, 'samples': 2,
                     'issues': {'standard': {'csv': counts, 'xlsx': counts}, 'plain': {'csv': None, 'xlsx': None}}}

    data = DataSet().form_array(np.array([[0, 1j]]), ['A', 'A'], ['t', 'V\x01'], 0, 2)
    issues = data_export_scope(data)['issues']
    assert issues['standard']['csv'] == ui_text('data_export.issue_complex', sample=0, channel=1, row=1)
    assert issues['plain'] == {'csv': None, 'xlsx': ui_text('data_export.issue_excel_text', column=2,
                                                            field=ui_text('editdataset.header_unit'))}
    unnamed = DataSet().form_array(np.array([[0., 1.]]), [' ', 'A'], ['t', 'V'], 0, 2)
    assert data_export_scope(unnamed)['issues']['standard']['csv'] == ui_text('data_export.issue_sample_name', sample=0)
