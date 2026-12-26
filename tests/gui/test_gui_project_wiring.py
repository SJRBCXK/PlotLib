"""工程的接线：新建、打开、保存、另存为、最近工程、退出询问和命令行打开。

工程文件本身的读写见 ``test_gui_project.py``。离屏测试用替身模拟确认与路径选择，覆盖保存、放弃和中途取消。
"""
import gc
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QTWEBENGINE_CHROMIUM_FLAGS', '--disable-gpu')

import matplotlib.pyplot as plt
import numpy as np
import pytest

pytest.importorskip('PySide6')
from PySide6.QtCore import QEvent, QSettings
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog

from conftest import write_samples_file
from plotlib import Layer
from plotlib_gui import project
from plotlib_gui.app import create_application
from plotlib_gui.editdataset import edit_operation
from plotlib_gui.i18n import ui_count, ui_text
from plotlib_gui.main_window import MainWindow
from plotlib_gui.panels.editdataset import EditDatasetDialog
from plotlib_gui.panels.feedback import ErrorDialog
from plotlib_gui.panels.file_dialogs import ExportDialog
from plotlib_gui.panels.reorder import GroupWorkbenchDialog
from plotlib_gui.project import read_project, write_project
from plotlib_gui.requests import CurveRequest
from plotlib_gui.session import Session
from plotlib_gui.wiring import Wiring
from plotlib_peaks.window import PeakWindow


@pytest.fixture
def app():
    application = create_application(['test'])
    yield application
    for widget in QApplication.topLevelWidgets():
        if widget.parent() is None:
            widget.close()
            widget.deleteLater()
    application.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    application.processEvents()


class Desk:
    """一个接好的主窗口。*answers* 是工程询问依次的回答，*places* 是选保存位置依次的结果，用到时才取。"""

    def __init__(self, settings: QSettings):
        self.session, self.window = Session(), MainWindow()
        self.wiring = Wiring(self.session, self.window, settings=settings)
        self.answers: list[str] = []
        self.places: list[str] = []
        self.offered: list[str] = []
        self.window.show()

    def title(self) -> str:
        return self.window.windowTitle().removesuffix(' — PlotLib')

    def errors(self) -> list[str]:
        """弹出的错误，读完关掉。"""
        dialogs = [dialog for dialog in self.window.findChildren(ErrorDialog) if dialog.isVisible()]
        texts = [dialog._text.toPlainText() for dialog in dialogs]
        for dialog in dialogs:
            dialog.reject()
        return texts

    def recent(self) -> list[str]:
        return [action.toolTip() for action in self.window._recent_projects.actions()]


@pytest.fixture
def desks(monkeypatch, app, tmp_path):
    """按需建主窗口，共用一份设置文件；问题没有准备好回答时直接失败，不会弹窗等着。"""
    made: dict[MainWindow, Desk] = {}
    monkeypatch.setattr(MainWindow, 'confirm_project_close', lambda self, name: made[self].answers.pop(0))

    def destination(window, caption, default, name_filter):
        made[window].offered.append(default)
        return made[window].places.pop(0), name_filter
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', destination)

    def make() -> Desk:
        desk = Desk(QSettings(str(tmp_path / 'settings.ini'), QSettings.Format.IniFormat))
        made[desk.window] = desk
        gc.collect()
        return desk
    yield make
    for desk in made.values():
        desk.session.mark_saved()                               # 收尾关窗时不再问


def data_file(folder: Path, name: str, samples: int = 3) -> str:
    t = np.arange(1.0, 6)
    folder.mkdir(exist_ok=True)
    return str(write_samples_file(folder / name, ['t(s)', 'V(V)'],
                                  {f'S{i}': np.column_stack([t, t * (i + 1)]).tolist() for i in range(samples)}))


def fill(desk: Desk, path: str) -> int:
    """导入一个文件，建一套方案，画一批按样品的图。"""
    desk.window.open_data_requested.emit(path, 3)
    dataset_id = max(desk.session.datasets)
    desk.session.add_scheme(dataset_id, config={'A': {'num': [0]}})
    return desk.session.plot(CurveRequest(dataset_id=dataset_id, by='sample', layers=(Layer(0, 1),)))


def test_save_and_title(desks, tmp_path):
    """第一次保存先选位置，从数据所在的文件夹开始；补上扩展名；取消和失败都不算保存。标题栏跟着改动和保存变，
    保存后还能撤销，撤销又算改过。另存为换成新文件；补完扩展名撞上已有文件时不覆盖。有没保存的草稿时提示。"""
    desk = desks()
    window, session = desk.window, desk.session
    untitled = ui_text('workspace.untitled_project')
    assert desk.title() == untitled
    batch = fill(desk, data_file(tmp_path / 'data', 'a.csv'))
    assert desk.title() == f'{untitled} *'

    desk.places[:] = ['', str(tmp_path / 'none' / 'x.plb'), str(tmp_path / '实验')]
    window.save_project_requested.emit(None)                    # 取消
    window.save_project_requested.emit(None)                    # 文件夹不存在
    [error] = desk.errors()
    assert error.startswith(ui_text('error.project_save_failed', error='')) and desk.title() == f'{untitled} *'
    window.save_project_requested.emit(None)
    target = tmp_path / '实验.plb'
    assert target.is_file() and desk.title() == '实验.plb' and not session.changed
    assert [Path(path) for path in desk.offered] == [tmp_path / 'data' / f'{untitled}.plb'] * 3

    session.propose_batch(batch, 0, CurveRequest(dataset_id=1, by='sample', legend_title=None, layers=(Layer(0, 1, id='L1'),)))
    assert desk.title() == '实验.plb *'
    window.save_project_requested.emit(None)                    # 已有文件：直接存
    assert desk.title() == '实验.plb' and read_project(target).batches[0].recipe.request.legend_title is None
    session.propose_batch_undo(batch, 1)
    assert desk.title() == '实验.plb *'

    window.save_project_requested.emit(str(tmp_path / '实验'))
    [error] = desk.errors()
    assert ui_text('error.project.exists', name='实验.plb') in error and desk.title() == '实验.plb *'
    window.dataset_list.edit_dataset_requested.emit(1)
    [bench] = [dialog for dialog in window.findChildren(EditDatasetDialog) if dialog.isVisible()]
    draft = desk.wiring._benches._benches[bench].draft
    assert draft is not None
    draft.cancel_table_edit()
    draft.apply(edit_operation('insert_index'))
    window.save_project_requested.emit(str(tmp_path / '副本.PLB'))
    assert desk.title() == '副本.PLB' and len(read_project(tmp_path / '副本.PLB').datasets) == 1
    assert window.status_strip._message.text().endswith(ui_count('status.project_saved_drafts', 1, name='副本.PLB'))
    draft.undo()
    assert desk.recent() == [str(tmp_path / '副本.PLB'), str(target)] and desk.offered == desk.offered[:3]


def test_save_as_menu_starts_from_the_right_place(desks, tmp_path):
    """菜单「另存为」的起点和第一次保存一致：没保存过时跟着数据文件夹和上次导出的位置，保存过用当前文件的完整路径，
    换到同名不同目录的工程也跟着换；部分恢复时换个名字；新建后不再沿用旧工程的位置。"""
    desk = desks()
    window, session, exports = desk.window, desk.session, desk.wiring._exports
    untitled = f"{ui_text('workspace.untitled_project')}.plb"

    def offered() -> Path:
        desk.places[:] = ['']
        window._actions['save_project_as'].trigger()
        return Path(desk.offered[-1])

    empty = offered()
    assert empty == exports.default_folder / untitled and empty.is_absolute()
    batch = fill(desk, data_file(tmp_path / 'data', 'a.csv'))
    assert offered() == tmp_path / 'data' / untitled
    (tmp_path / 'out').mkdir()
    window.result_tree.export_requested.emit(batch, 'batch', None)
    [dialog] = [dialog for dialog in window.findChildren(ExportDialog) if dialog.isVisible()]
    dialog.export_requested.emit({**dialog.values(), 'folder': str(tmp_path / 'out')})
    assert desk.errors() == [] and list((tmp_path / 'out').iterdir())
    assert offered() == tmp_path / 'out' / untitled

    for folder in ('one', 'two'):
        (tmp_path / folder).mkdir()
        window.save_project_requested.emit(str(tmp_path / folder / 'same.plb'))
        assert offered() == tmp_path / folder / 'same.plb'
    window.open_project_requested.emit(str(tmp_path / 'one' / 'same.plb'))
    session.rename_batch(batch, '改过')
    assert offered() == tmp_path / 'one' / 'same.plb'
    desk.wiring._project._partial = True
    desk.wiring._project.refresh_title()
    assert offered() == tmp_path / 'one' / 'same_2.plb'
    desk.answers[:] = ['discard']
    window.new_project_requested.emit()
    assert offered() == empty


def test_open_replaces_everything(desks, tmp_path, monkeypatch):
    """打开工程：关掉全部窗口，目录不沿用旧工程同编号条目的展开和选中，图、标题、最近工程都换成新的；
    同编号的条目可以接着用。之后的导出位置不再用上一个工程的。新建清空，编号重新数起。"""
    first = desks()
    fill(first, data_file(tmp_path / 'one', 'one.csv', 2))
    first.window.save_project_requested.emit(str(tmp_path / 'one.plb'))

    desk = desks()
    window, session, wiring = desk.window, desk.session, desk.wiring
    batch = fill(desk, data_file(tmp_path / 'two', 'two.csv', 4))
    monkeypatch.setattr(GroupWorkbenchDialog, 'confirm_discard', lambda self: True)
    window.dataset_list._rows[('samples', 1)].setExpanded(True)
    window.group_list.new_group_in_scheme_requested.emit(1, None)
    window.dataset_list.preview_requested.emit(1)
    window.compute_requested.emit('operation')
    window.plot_form_requested.emit('line')
    window.peaks_requested.emit()
    wiring._plots.show_figures([(batch, 0), (batch, 3)])
    wiring._exports._folder = tmp_path / 'two'
    assert len([dialog for dialog in window.findChildren(QDialog) if dialog.isVisible()]) == 4
    assert len(wiring._figures.states()) == 2 and len(wiring._peaks._windows) == 1

    desk.answers[:] = ['discard']
    window._recent_projects.actions()[0].trigger()              # 另一个窗口刚存的，在共用的最近工程里
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert desk.title() == 'one.plb' and desk.errors() == [] and not session.changed
    assert not [dialog for dialog in window.findChildren(QDialog) if dialog.isVisible()]
    assert wiring._figures.states() == {} and wiring._peaks._windows == []
    assert not [widget for widget in QApplication.topLevelWidgets() if isinstance(widget, PeakWindow) and widget.isVisible()]
    assert [entry.name for entry in session.datasets.values()] == ['one.csv'] and list(session.batches[1].figures) == [0, 1]
    assert window.dataset_list.current_id() == 1 and not window.dataset_list._rows[('samples', 1)].isExpanded()
    assert window.group_list.current_scheme() is None or list(session.entry(1).schemes) == [window.group_list.current_scheme()]
    assert window.result_tree._tree.topLevelItemCount() == 1
    assert wiring._exports.default_folder == tmp_path / 'one'
    wiring._plots.show_figures([(1, 1)])
    assert list(wiring._figures.states()) == [(1, 1)]

    window.new_project_requested.emit()                         # 没改过：不问
    assert desk.title() == ui_text('workspace.untitled_project') and session.datasets == {} and session.batches == {}
    assert window.dataset_list.current_id() is None and window.result_tree._tree.topLevelItemCount() == 0
    assert wiring._figures.states() == {} and len(plt.get_fignums()) == len(first.session.batches[1].figures)
    window.open_data_requested.emit(data_file(tmp_path / 'three', 'three.csv'), 3)
    assert list(session.datasets) == [1] and window.group_list.current_scheme() is None


def test_leaving_can_be_stopped_at_every_step(desks, tmp_path, monkeypatch):
    """坏文件在询问之前就报错；草稿或工程选了取消、保存时取消选位置或写失败，都留在当前工程，窗口和图不动。
    空的新工程不问。退出走同样的询问，正在换工程时不能退出。"""
    other = desks()
    other.window.save_project_requested.emit(str(tmp_path / 'other.plb'))
    bad = tmp_path / 'bad.plb'
    bad.write_bytes(b'x')

    desk = desks()
    window, session, wiring = desk.window, desk.session, desk.wiring
    batch = fill(desk, data_file(tmp_path / 'data', 'a.csv'))
    wiring._plots.show_figures([(batch, 0)])
    figures = session.batches[batch].figures
    asked: list[bool] = []
    drafts = [True]
    monkeypatch.setattr(wiring._project, '_confirm_drafts', lambda: (asked.append(True), drafts[0])[1])

    def unchanged() -> bool:
        return (session.batches[batch].figures is figures and list(wiring._figures.states()) == [(batch, 0)]
                and session.changed and desk.title().endswith(' *'))

    window.open_project_requested.emit(str(bad))
    [error] = desk.errors()
    assert ui_text('error.project.not_project', name='bad.plb') in error and asked == [] and unchanged()

    def full(*args):
        raise OSError('disk full')
    leave = [lambda: window.open_project_requested.emit(str(tmp_path / 'other.plb')), window.new_project_requested.emit,
             lambda: window.close()]
    for action in leave:
        asked.clear()
        drafts[0] = False
        action()
        assert len(asked) == 1 and unchanged() and window.isVisible()       # 草稿没答应：不再问工程
        drafts[0] = True
        desk.answers[:], desk.places[:] = ['cancel', 'save'], ['']
        action()
        action()                                                            # 选保存，又取消了选位置
        assert (desk.answers, desk.places) == ([], []) and unchanged() and window.isVisible()
        with monkeypatch.context() as patch:
            patch.setattr('plotlib_gui.wiring.project.write_project', full)
            desk.answers[:], desk.places[:] = ['save'], [str(tmp_path / 'mine.plb')]
            action()
        assert len(desk.errors()) == 1 and unchanged() and window.isVisible()

    # 存成了才换；打开的就是当前文件时，读的是刚存下的内容
    desk.answers[:], desk.places[:] = ['save'], [str(tmp_path / 'mine.plb')]
    leave[0]()
    assert desk.title() == 'other.plb' and session.batches == {} and len(read_project(tmp_path / 'mine.plb').batches) == 1
    window.open_project_requested.emit(str(tmp_path / 'mine.plb'))
    session.rename_dataset(1, '新名字')
    desk.answers[:] = ['save']
    window.open_project_requested.emit(str(tmp_path / 'mine.plb'))
    assert session.entry(1).name == '新名字' and desk.title() == 'mine.plb'

    wiring._project._busy = True
    assert not window.close()
    window.new_project_requested.emit()
    assert desk.title() == 'mine.plb'
    wiring._project._busy = False
    window.new_project_requested.emit()
    window.open_data_requested.emit(data_file(tmp_path / 'data', 'b.csv'), 3)
    session.delete_dataset(1)
    assert session.changed and window.close()                               # 空的新工程：不问


def test_partly_restored_project_never_overwrites_the_original(desks, tmp_path):
    """有批次画不出来：其余照常打开，列出画不出的批次和原因，标题栏标出来。保存改为另存、默认换个名字，
    选回原文件（大小写不同也算）时拒绝；另存成功后标记清掉，原文件一直没变。"""
    maker = desks()
    fill(maker, data_file(tmp_path / 'data', 'a.csv'))
    maker.session.rename_batch(maker.session.plot(CurveRequest(dataset_id=1, layers=(Layer(0, 1),))), '坏的')
    source, broken = tmp_path / 'source.plb', tmp_path / 'broken.plb'
    maker.window.save_project_requested.emit(str(source))
    with zipfile.ZipFile(source) as old, zipfile.ZipFile(broken, 'w') as new:
        for name in old.namelist():
            raw = old.read(name)
            if name == 'project.json':
                document = json.loads(raw)
                document['batches'][1]['request']['layers'][0]['y'] = 8
                raw = json.dumps(document).encode()
            new.writestr(name, raw)
    original = broken.read_bytes()

    desk = desks()
    window, session = desk.window, desk.session
    window.open_project_requested.emit(str(broken))
    [error] = desk.errors()
    assert error.startswith(ui_count('error.project_partial', 1)) and '#2 坏的: ' in error
    mark = ui_text('workspace.project_partial')
    assert list(session.batches) == [1] and desk.title() == f'broken.plb · {mark}'
    desk.places[:] = [str(broken)]
    window.save_project_requested.emit(None)
    window.save_project_requested.emit(str(tmp_path / 'BROKEN.plb') if os.name == 'nt' else str(broken))
    assert [Path(path).name for path in desk.offered] == ['broken_2.plb'] and len(desk.errors()) == 2
    session.rename_batch(1, '好的')
    assert desk.title() == f'broken.plb * · {mark}'
    desk.places[:] = [str(tmp_path / 'fixed.plb')]
    window.save_project_requested.emit(None)
    assert desk.title() == 'fixed.plb' and broken.read_bytes() == original
    assert session.plot(CurveRequest(dataset_id=1)) == 3                     # 没恢复的编号不重用
    window.save_project_requested.emit(None)
    assert [batch.id for batch in read_project(tmp_path / 'fixed.plb').batches] == [1, 3]


def test_recent_projects(desks, tmp_path):
    """最近工程新的在前、不重复、最多 10 个，各窗口共用、下次启动还在；文件不在时打不开并从里面去掉；设置坏了当作没有。"""
    desk = desks()
    paths = [str(tmp_path / f'{index}.plb') for index in range(11)]
    for path in [*paths, paths[5]]:
        desk.window.save_project_requested.emit(path)
    expected = [paths[5], *(path for path in reversed(paths) if path not in (paths[5], paths[0]))]
    assert desk.recent() == expected and desks().recent() == expected
    os.remove(paths[9])
    desk.window.open_project_requested.emit(paths[9])
    assert len(desk.errors()) == 1 and desk.recent() == [path for path in expected if path != paths[9]]
    assert desk.title() == '5.plb'
    for broken in ('不是 JSON', '{"a": 1}', '[1, null]'):
        settings = QSettings(str(tmp_path / 'settings.ini'), QSettings.Format.IniFormat)
        settings.setValue('recent_projects', broken)
        settings.sync()
        assert desks().recent() == []


def test_export_falls_back_to_the_project_folder(desks, tmp_path):
    """来源文件的文件夹不在了（工程拷到了别处）：导出默认从工程所在的文件夹开始。"""
    maker = desks()
    fill(maker, data_file(tmp_path / 'data', 'a.csv'))
    moved = tmp_path / 'moved'
    moved.mkdir()
    maker.window.save_project_requested.emit(str(moved / 'a.plb'))
    assert maker.wiring._exports._source_folder(1) == tmp_path / 'data'
    (tmp_path / 'data' / 'a.csv').unlink()
    (tmp_path / 'data').rmdir()
    desk = desks()
    desk.window.open_project_requested.emit(str(moved / 'a.plb'))
    assert desk.wiring._exports._source_folder(1) == moved


def test_command_line_opens_a_project(tmp_path):
    """``plotlib-gui 工程.plb``：窗口显示后打开；Qt 选项的值不会被当成工程；一次只能给一个。最近工程写进用户的设置。"""
    session = Session()
    session.load(data_file(tmp_path / 'data', 'a.csv'), columns_per_sample=3)
    write_project(session.content(), tmp_path / '实验.plb')
    script = """
import sys
from PySide6.QtCore import QSettings, QTimer
from PySide6.QtWidgets import QApplication
from plotlib_gui import __main__, app as app_module
QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, sys.argv.pop(1))

def close():
    [window] = [w for w in QApplication.topLevelWidgets() if type(w).__name__ == 'MainWindow']
    print(ascii(window.windowTitle()), window.dataset_list.current_id(), QApplication.platformName())
    window.close()
show = app_module.MainWindow.show
app_module.MainWindow.show = lambda self: (show(self), QTimer.singleShot(500, close))
sys.argv[0] = 'plotlib-gui'
sys.exit(__main__.main())
"""
    def start(*args: str) -> 'subprocess.CompletedProcess[str]':
        return subprocess.run([sys.executable, '-c', script, str(tmp_path / 'config'), *args], capture_output=True, text=True,
                              encoding='utf-8', timeout=60, cwd=tmp_path)
    done = start('-platform', 'offscreen', '实验.plb')
    assert (done.returncode, done.stderr) == (0, '')
    assert done.stdout.strip() == f"{ascii('实验.plb — PlotLib')} 1 offscreen"
    settings = QSettings(str(tmp_path / 'config' / 'PlotLib' / 'PlotLib.ini'), QSettings.Format.IniFormat)
    assert json.loads(str(settings.value('recent_projects'))) == [str(tmp_path / '实验.plb')]
    done = start('a.plb', 'b.plb')
    assert done.returncode == 2 and 'only one project' in done.stderr
    assert project.SCHEMA_VERSION == 1
