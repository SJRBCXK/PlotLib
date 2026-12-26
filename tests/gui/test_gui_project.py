"""验证工程往返一致性、恢复后的会话操作和损坏文件的错误定位，无需启动 Qt。

`busy_session` 构造包含多种记录的会话。``data/project_v1.plb`` 是固定的版本 1 兼容样本。
升级格式时保留原文件，避免用新写入器生成的样本掩盖旧版读取问题。
"""
import json
import zipfile
from collections.abc import Callable
from dataclasses import is_dataclass, replace
from datetime import datetime
from pathlib import Path
from types import NoneType
from typing import Any, Literal, get_args, get_origin

import matplotlib.pyplot as plt
import numpy as np
import pytest

from plotlib import DataSet
from plotlib.figure_editor import CurveChanges, FigureChanges, FigurePatch
from plotlib.plot_spec import AxisStyle, BarStyle, FigureRef, Layer, LineStyle, ScatterMap
from plotlib_gui import project
from plotlib_gui.editdataset import DatasetDraft, edit_operation
from plotlib_gui.project import ProjectError, read_project, write_project
from plotlib_gui.records import DatasetEntry, DerivedSource, FileSource, ProjectContent, StepNote
from plotlib_gui.requests import (BarRequest, CombineStep, ComputeRequest, CurveRequest, FormulaRowsStep, OperationStep,
                                  PerSampleValues, PlotAppearanceSettings, PointOffsets)
from plotlib_gui.session import Session
from plotlib_gui.views import batch_edit_view, dataset_items, figure_edit_view, result_items

SAMPLE = Path(__file__).parent / 'data' / 'project_v1.plb'


def busy_session() -> Session:
    """三个样品的数据集、两套方案、各种派生数据集，曲线、柱状、Plotly 三批图，改过、改名、删过。"""
    session = Session()
    x = np.arange(1.0, 7)
    data = DataSet()
    for sample in range(3):
        data.expandata(DataSet().form_array(np.column_stack([x, x ** 2 + sample]), [f'样品{sample}'] * 2,
                                            ['t (s)', 'V'], sample, repeat_times=2))
    data.data[5, 3] = np.nan
    session.datasets[1] = DatasetEntry(1, '电压.csv', data, {}, FileSource('D:/数据/电压.csv', 3))
    session._next_dataset_id = 2
    scheme = session.add_scheme(1, config={'乙': {'num': [2, 0], 'linestyle': (3, 5)}, '甲': {'num': [1], 'color': (1, 2, 3)}})
    session.add_scheme(1)
    offsets = PerSampleValues(((0, 1.0), (1, None), (2, 2.5)), PointOffsets(9, 1))
    session.compute_dataset(ComputeRequest(1, (2, 0), OperationStep(
        'slice_x', (1,), 0, (('span', (0.0, float('inf'))), ('offset', offsets)))))
    session.compute_dataset(ComputeRequest(1, None, FormulaRowsStep(
        (('h', 'max(c1)'), ('d', 'max(h) - min(h)', 'group')), ('d',)), x=0, group_scheme=scheme))
    session.compute_dataset(ComputeRequest(1, None, CombineStep(
        (1,), 'max', within=('summary', (('stats', ('mean', 'std')),)), between=('summary', (('stats', ('max',)),)),
        feed='mean'), group_scheme=scheme, scope='group'))
    draft = DatasetDraft(session, 1)
    draft.apply(edit_operation('delete_rows', ranges=[(0, 1)]))
    table = draft.begin_table_edit()
    values = table.values.astype(complex)
    values[0, 1] = 1 + 2j
    draft.finish_table_edit(replace(table, values=values))
    session.add_edited_dataset(1, draft.base, draft.steps_to_save(), name='复数')

    curve = session.plot(CurveRequest(dataset_id=1, by='group', group_scheme=scheme, layers=(Layer(0, 1),)))
    session.propose_batch(curve, 0, CurveRequest(
        dataset_id=1, by='group', group_scheme=scheme, legend_title=None,
        layers=(Layer(0, 1, id='L1'),),
        y_axis=AxisStyle(limits=(0, None)), plot_appearance=PlotAppearanceSettings(font_family=('Arial', 'SimHei'))))
    ref = session.batches[curve].ref('甲')
    session.edit_figure(curve, 1, ref, FigurePatch(
        FigureChanges(legend_title='', x_title=None), curves=(CurveChanges(sample=1, layer='L1', style=LineStyle(width=3)),)))
    session.rename_figure(curve, ref, '图 3a')
    session.remove_figures([(curve, session.batches[curve].ref('乙'))])
    bars = session.plot(BarRequest(dataset_id=1, reduce='max', styles=((1, BarStyle(color='red')),)))
    session.rename_batch(bars, '柱')
    session.delete_batch(session.plot(CurveRequest(dataset_id=1)))              # 用掉编号 3
    pages = session.plot(CurveRequest(dataset_id=1, by='sample', backend='plotly', accumulate=True, layers=(
        Layer(0, 1, kind='scatter', mapping=ScatterMap(color=0)),)))
    session.rename_figure(pages, None, '总览')
    return session


def reopened(path: Path) -> Session:
    """读出工程、画好、换进一个新会话。"""
    session = Session()
    prepared = session.prepare(read_project(path))
    assert prepared.failures == ()
    session.replace(prepared)
    return session


def same_values(a: np.ndarray, b: np.ndarray) -> bool:
    return a.dtype == b.dtype and np.array_equal(a, b, equal_nan=True)


def test_round_trip_keeps_everything_in_use(tmp_path):
    """存了再开：数值（空值、复数）、列信息、方案和组的顺序、来源、编号、当前设置、单图修改、名字和删除标记都一样，
    画出的图和窗口回填也一样。之前的设置不存，打开后不能撤销；处理步骤只剩文字，显示不变。再存一次内容不变。"""
    path = tmp_path / '实验.plb'
    before = busy_session()
    content = before.content()
    assert [len(batch.recipe.requests) for batch in content.batches] == [1, 1, 1]
    write_project(content, path)
    after = reopened(path)

    assert (after._next_dataset_id, after._next_batch_id) == (before._next_dataset_id, before._next_batch_id) == (6, 5)
    assert list(after.datasets) == list(before.datasets) and list(after.batches) == list(before.batches) == [1, 2, 4]
    for old, new in zip(before.datasets.values(), after.datasets.values()):
        assert same_values(old.dataset.data, new.dataset.data)
        for name in ('names', 'units', 'sample_idx', 'father_idx', 'initial_idx', 'channel_idx'):
            assert getattr(old.dataset, name) == getattr(new.dataset, name), name
        assert [(name, list(group.to_config().items())) for name, group in old.schemes.items()] \
            == [(name, list(group.to_config().items())) for name, group in new.schemes.items()]
        assert isinstance(new.source, FileSource) or new.source.edits is not None or new.source == old.source
    edited = after.entry(5).source
    assert isinstance(edited, DerivedSource) and edited.edits is not None
    assert [step.kind for step in edited.edits] == ['delete_rows', 'edit_table']
    assert dataset_items(after) == dataset_items(before) and result_items(after, {}, None) == result_items(before, {}, None)

    for batch_id, old in before.batches.items():
        new = after.batches[batch_id]
        assert (new.created, new.name, new.pages_name, new.entries) == (old.created, old.name, old.pages_name, old.entries)
        assert new.recipe == replace(old.recipe, requests=(old.recipe.request,))
        assert list(new.figures) == list(old.figures) and new.listed == old.listed
        views = [batch_edit_view(session, batch_id) for session in (before, after)]
        assert views[1].pop('can_undo') is False and views[0].pop('can_undo') is (batch_id == 1)
        assert views[0].pop('revision') == (2 if batch_id == 1 else 0) and views[1].pop('revision') == 0
        assert views[0] == views[1]
    figures = [session.batches[1].figures['甲'] for session in (before, after)]
    assert [figure.artists[0].get_linewidth() for figure in figures] == [3, 3]
    assert [figure.axes['left'].get_ylim()[0] for figure in figures] == [0, 0]
    assert figure_edit_view(after, 1, FigureRef('group', '甲'))['can_undo'] is True         # 单图修改照旧能撤销

    write_project(after.content(), tmp_path / 'again.plb')
    texts = [zipfile.ZipFile(file).read('project.json').decode() for file in (path, tmp_path / 'again.plb')]
    first, second = (json.loads(text) for text in texts)
    assert first.pop('saved') and second.pop('saved') and first == second


def test_project_json_is_readable(tmp_path):
    """``project.json`` 的写法：没改的不写、清除写 null、空样式不写、能放几种对象的位置带 ``kind``、无穷大另写；
    首次设置不在里面，中文原样。"""
    path = tmp_path / 'a.plb'
    write_project(busy_session().content(), path)
    with zipfile.ZipFile(path) as archive:
        assert archive.namelist()[:3] == ['project.json', 'data/d1.columns.json', 'data/d1.npy']
        text = archive.read('project.json').decode()
        columns = json.loads(archive.read('data/d1.columns.json'))['columns']
    document = json.loads(text)
    assert columns[3] == {'sample': 1, 'name': '样品1', 'title': 'V', 'father': 1, 'initial': 1}
    assert '电压.csv' in text and max(map(len, text.splitlines())) < 200
    assert document['datasets'][0]['summary'] == {'rows': 6, 'samples': 3, 'channels': ['t (s)', 'V']}
    assert document['datasets'][0]['source'] == {'kind': 'file', 'path': 'D:/数据/电压.csv', 'columns_per_sample': 3}
    params = dict(document['datasets'][1]['source']['compute']['step']['params'])
    assert params['span'] == [0.0, {'float': 'inf'}]
    assert params['offset'] == {'kind': 'by_sample', 'values': [[0, 1.0], [1, None], [2, 2.5]],
                                'source': {'dataset_id': 9, 'channel': 1}}
    batch = document['batches'][0]
    request = batch['request']
    assert request['kind'] == 'curve' and request['y_axis'] == {'limits': [0, None]} and request['legend_title'] is None
    assert 'x_axis' not in request and 'lines' not in request['plot_appearance']
    assert batch['groups'][0] == {'name': '乙', 'num': [2, 0], 'linestyle': [3, 5]}
    figure = next(item for item in batch['figures'] if item['ref']['key'] == '甲')
    assert (figure['name'], figure['removed']) == ('图 3a', False)
    [patch] = figure['patches']
    assert patch['figure'] == {'legend_title': '', 'x_title': None}
    assert patch['curves'] == [{'sample': 1, 'layer': 'L1', 'style': {'kind': 'line', 'width': 3}}]


def test_every_stored_field_has_a_known_type():
    """存进文件的每个 dataclass（包括样式和修改）的每个字段，类型都是编解码认识的；几种对象能放同一处的都有 ``kind``。
    以后加字段用了新的类型，在这里发现。"""
    seen: set[Any] = set()

    def visit(annotation: Any) -> None:
        for option in project._alternatives(annotation):
            if option in seen:
                continue
            seen.add(option)
            origin = get_origin(option)
            if is_dataclass(option):
                for hint in project._hints(option).values():        # type: ignore[arg-type]
                    visit(hint)
            elif origin in (tuple, dict) or (origin is not None and origin.__name__ == 'Sequence'):
                for part in get_args(option):
                    visit(part)
            else:
                assert (origin in (Literal, Callable) or option in (Any, NoneType, int, float, str, bool, tuple, datetime,
                                                                    Ellipsis, project._Unset)), option
        project._objects(annotation)                                # 有几种对象时都要登记了种类

    visit(project._Document)
    visit(project._ColumnsDocument)
    assert {LineStyle, AxisStyle, CurveChanges, ComputeRequest, StepNote} <= seen


def test_version_1_sample_still_opens():
    """格式版本 1 的样例能打开，内容照旧。"""
    session = reopened(SAMPLE)
    assert [entry.name for entry in session.datasets.values()][0] == '电压.csv' and session.entry(5).name == '复数'
    assert session.entry(5).dataset.data[0, 1] == 1 + 2j and np.isnan(session.entry(1).dataset.data[5, 3])
    assert session.entry(1).schemes['分组方案 1'].to_config() == {
        '乙': {'num': [2, 0], 'linestyle': (3, 5)}, '甲': {'num': [1], 'color': (1, 2, 3)}}
    assert [(batch.id, batch.name, list(batch.figures)) for batch in session.batches.values()] == [
        (1, None, ['乙', '甲']), (2, '柱', ['main']), (4, None, [0, 1, 2])]
    assert session.batches[1].entry('甲').name == '图 3a' and session.batches[1].listed == ['甲']
    assert session.batches[1].figures['甲'].artists[0].get_linewidth() == 3
    assert session._next_batch_id == 5


def rewritten(path: Path, change: Callable[[dict[str, Any]], object], member: str = 'project.json') -> None:
    """把样例里的一个 JSON 改掉一处，写到 *path*。"""
    with zipfile.ZipFile(SAMPLE) as source, zipfile.ZipFile(path, 'w') as target:
        for name in source.namelist():
            raw = source.read(name)
            if name == member:
                content = json.loads(raw)
                change(content)
                raw = json.dumps(content).encode()
            target.writestr(name, raw)


def test_missing_optional_fields_use_defaults(tmp_path):
    """缺少有默认值的字段照常打开，用默认值；概况、保存时间这些只供参考的也可以没有。"""
    path = tmp_path / 'a.plb'

    def shorten(document):
        for name in ('saved', 'plotlib_version'):
            del document[name]
        del document['datasets'][0]['summary']
        document['batches'] = [{'id': 1, 'created': '2026-12-25', 'request': {
            'kind': 'curve', 'dataset_id': 1, 'layers': [{'x': 0, 'y': 1, 'id': 'L1'}]}, 'next_layer': 2}]
    rewritten(path, shorten)
    batch = reopened(path).batches[1]
    assert batch.recipe.request == CurveRequest(dataset_id=1, layers=(Layer(0, 1, id='L1'),))
    assert batch.created == datetime(2026, 12, 25) and list(batch.figures) == ['main']


def test_bad_files_say_where(tmp_path):
    """不是工程文件、版本太新、文件损坏、字段不对时都报 `ProjectError`，内容不对的给出位置。"""
    path = tmp_path / 'bad.plb'

    def put(*keys: Any, value: Any):
        def change(document):
            for key in keys[:-1]:
                document = document[key]
            document[keys[-1]] = value
        return change

    def drop(*keys: Any):
        def change(document):
            for key in keys[:-1]:
                document = document[key]
            del document[keys[-1]]
        return change

    request = ('batches', 0, 'request')
    cases = [
        (put('format', value='别的'), 'not_project', None),
        (put('schema_version', value=2), 'newer', None),
        (put('schema_version', value=True), 'field_value', 'schema_version'),
        (put(*request, 'layers', 0, 'colour', value=1), 'field_unknown', 'batches[0].request.layers[0].colour'),
        (put(*request, 'x_axis', value={'kind': 'line'}), 'field_unknown', 'batches[0].request.x_axis.kind'),
        (drop(*request, 'dataset_id'), 'field_missing', 'batches[0].request.dataset_id'),
        (drop(*request, 'kind'), 'field_choice', 'batches[0].request.kind'),
        (put(*request, 'by', value='样品'), 'field_choice', 'batches[0].request.by'),
        (put(*request, 'merge_groups', value=1), 'field_value', 'batches[0].request.merge_groups'),
        (put(*request, 'y_axis', 'limits', value=[0]), 'field_value', 'batches[0].request.y_axis.limits'),
        (put(*request, 'y_axis', 'limits', 0, value={'float': 'big'}), 'field_value', 'batches[0].request.y_axis.limits[0]'),
        (put(*request, 'backend', value={'float': 'inf'}), 'field_choice', 'batches[0].request.backend'),
        (put('batches', 0, 'figures', 0, 'ref', 'kind', value='x'), 'field_choice', 'batches[0].figures[0].ref.kind'),
        (put('batches', 1, 'id', value=1), 'duplicate', 'batches[1].id'),
        (put('batches', 0, 'groups', 1, 'name', value='乙'), 'duplicate', 'batches[0].groups[1].name'),
        (put('batches', 0, 'next_layer', value=1), 'next_id', 'batches[0].next_layer'),
        (put('next_ids', 'batch', value=4), 'next_id', 'next_ids.batch'),
        (put('next_ids', 'dataset', value=5), 'next_id', 'next_ids.dataset'),
        (put('datasets', 0, 'schemes', 0, 'groups', 0, 'num', value=[7]), 'invalid', 'datasets[0].schemes[0].groups'),
        (put('datasets', 1, 'source', 'parents', value=[1, 2]), 'field_value', 'datasets[1].source.parents'),
        (put('datasets', 1, 'source', 'compute', 'step', 'kind', value='新算法'), 'field_choice',
         'datasets[1].source.compute.step.kind'),
    ]
    for change, key, where in cases:
        rewritten(path, change)
        with pytest.raises(ProjectError) as caught:
            read_project(path)
        assert (caught.value.key, caught.value.values.get('path')) == (f'error.project.{key}', where), str(caught.value)
        assert where is None or where in str(caught.value)

    member = 'data/d1.columns.json'
    for change, key in ((drop('columns', 0), 'columns_mismatch'), (put('columns', 3, 'title', value='别的'), 'invalid'),
                        (put('columns', 0, 'sample', value=None), 'field_value')):
        rewritten(path, change, member)
        with pytest.raises(ProjectError) as caught:
            read_project(path)
        assert caught.value.key == f'error.project.{key}' and str(caught.value.values['path']).startswith(member)

    # 文件本身坏了：不是 ZIP、缺一份数据、JSON 或数值写坏、混进对象数组、里面某处字节变了
    path.write_bytes(b'not a zip')
    with pytest.raises(ProjectError) as caught:
        read_project(path)
    assert caught.value.key == 'error.project.not_project'
    with zipfile.ZipFile(SAMPLE) as source:
        files = {name: source.read(name) for name in source.namelist()}
    objects = tmp_path / 'objects.npy'
    np.save(objects, np.array([[{}] * 6], dtype=object), allow_pickle=True)
    vector = tmp_path / 'vector.npy'
    np.save(vector, np.arange(6.0))
    for name, raw, key in (('data/d2.npy', None, 'member_missing'), ('project.json', b'{"format": NaN}', 'damaged'),
                           ('project.json', b'[' * 100_000, 'damaged'), ('data/d1.npy', files['data/d1.npy'][:-9], 'damaged'),
                           ('data/d1.npy', b'\x93NUMPY\x01\x00\x10\x00{\'descr\': "<f8     ', 'damaged'),
                           ('data/d1.npy', objects.read_bytes(), 'damaged'), ('data/d1.npy', vector.read_bytes(), 'values')):
        with zipfile.ZipFile(path, 'w') as target:
            for other, content in {**files, name: raw}.items():
                if content is not None:
                    target.writestr(other, content)
        with pytest.raises(ProjectError) as caught:
            read_project(path)
        assert caught.value.key == f'error.project.{key}', (name, key)
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_STORED) as target:
        for name, content in files.items():
            target.writestr(name, content)
    raw = bytearray(path.read_bytes())
    raw[raw.index(files['data/d1.npy']) + len(files['data/d1.npy']) - 1] ^= 1       # 最后一个数差一位：靠校验和发现
    path.write_bytes(raw)
    with pytest.raises(ProjectError) as caught:
        read_project(path)
    assert caught.value.key == 'error.project.damaged'
    with pytest.raises(FileNotFoundError):
        read_project(tmp_path / 'none.plb')


def test_failed_save_keeps_the_old_file(tmp_path, monkeypatch):
    """存不了的设置、写到一半出错：原来的文件不变，不留临时文件。"""
    path = tmp_path / 'a.plb'
    write_project(ProjectContent(), path)
    original = path.read_bytes()
    session = busy_session()
    content = session.content()
    odd = replace(content.datasets[1], source=DerivedSource(1, '', ComputeRequest(1, None, OperationStep(
        'normalize', (1,), params=(('how', object()),)))))
    unreadable: Any = replace(content.datasets[1], name=None)       # 写得出、读不回来的也在写之前拦下
    for entry, key, where in ((odd, 'unsupported', 'datasets[0].source.compute.step.params[0][1]'),
                              (unreadable, 'field_value', 'datasets[0].name')):
        with pytest.raises(ProjectError) as caught:
            write_project(replace(content, datasets=(entry,)), path)
        assert (caught.value.key, caught.value.values['path']) == (f'error.project.{key}', where)

    def full(*args, **kwargs):
        raise OSError('disk full')
    monkeypatch.setattr(project.np.lib.format, 'write_array', full)
    with pytest.raises(OSError):
        write_project(content, path)
    assert path.read_bytes() == original and [file.name for file in tmp_path.iterdir()] == ['a.plb']


def test_open_replaces_session_content(tmp_path):
    """换工程：订阅照旧、每个话题通知一次、编号接着文件里的数，原有的图和待确认的候选都释放，上次的设置取最后一批同类图的；
    画不出来的批次列出来、其余照常；准备好又不换时释放，会话不动。新建就是换成空的。"""
    path = tmp_path / 'a.plb'

    def break_one(document):
        document['batches'][1]['request']['channels'] = [8]
        document['batches'].insert(2, {**document['batches'][0], 'id': 3})
        document['batches'][2]['request'] = {**document['batches'][0]['request'], 'dataset_id': 99}
    rewritten(path, break_one)
    plt.close('all')
    session = busy_session()
    session.propose_batch(1, 2, CurveRequest(dataset_id=1, layers=(Layer(0, 1, id='L1'),)))         # 单图修改会跳过：等确认
    assert session._candidates
    heard: list[tuple[str, int | None]] = []
    session.subscribe(lambda topic, item: heard.append((topic, item)))
    held, batches = len(plt.get_fignums()), dict(session.batches)

    prepared = session.prepare(read_project(path))
    assert [failure.batch.id for failure in prepared.failures] == [2, 3]
    assert [batch.id for batch in prepared.batches] == [1, 4]
    prepared.release()
    assert len(plt.get_fignums()) == held and session.batches == batches and heard == []

    session.replace(session.prepare(read_project(path)))
    assert heard == [('datasets', None), ('groups', None), ('batches', None), ('request', None)]
    assert list(session.batches) == [1, 4] and len(plt.get_fignums()) == 2 and session._candidates == {}
    assert session.last_curve == session.batches[4].recipe.request and session.last_bar is None
    assert session.plot(CurveRequest(dataset_id=1)) == 5

    session.replace(session.prepare(ProjectContent()))
    assert (session.datasets, session.batches, session.last_curve, plt.get_fignums()) == ({}, {}, None, [])
    assert session._next_dataset_id == session._next_batch_id == 1


def test_changed_flag(tmp_path):
    """改过标记：数据集、分组、批次、改名和删图都算改过，撤销回去也算；取出内容、失败的动作不算，
    保存后和换工程后清掉。"""
    session = busy_session()
    assert session.changed and not Session().changed
    session.mark_saved()
    session.content()
    with pytest.raises(KeyError):
        session.rename_batch(99, 'x')
    assert not session.changed
    revision = session.batches[2].revision
    actions: list[Callable[[], object]] = [
        lambda: session.rename_dataset(1, '新'), lambda: session.add_scheme(1), lambda: session.rename_batch(2, '名'),
        lambda: session.restore_figures(1), lambda: session.delete_batch(4),
        lambda: session.propose_batch(2, revision, BarRequest(dataset_id=1, reduce='min')),
        lambda: session.propose_batch_undo(2, revision + 1)]
    for index, action in enumerate(actions):
        action()
        assert session.changed, index
        session.mark_saved()
    assert not session.changed
    session.rename_dataset(1, '再改')
    session.replace(session.prepare(ProjectContent()))
    assert not session.changed
