"""工程文件的接线：新建、打开、保存、另存为、最近工程和退出时的询问。

协调器维护当前路径、部分恢复标记和最近工程。Session 负责提取与替换内容，`plotlib_gui.project` 负责文件读写。
"""

import json
import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from PySide6.QtCore import QEventLoop, QObject, QSettings, Qt
from PySide6.QtWidgets import QApplication, QFileDialog

from plotlib_gui.errors import DesktopValueError
from plotlib_gui.i18n import ui_count, ui_text
from plotlib_gui.main_window import MainWindow
from plotlib_gui.project import read_project, write_project
from plotlib_gui.records import BatchFailure, PreparedProject, ProjectContent
from plotlib_gui.session import Session
from .common import describe, report_error, WiringPart

_SUFFIX = '.plb'
_RECENT_KEY = 'recent_projects'
_RECENT_LIMIT = 10


class ProjectWiring(WiringPart):
    """
    当前工程文件，以及换工程的流程。

    打开时先读文件并校验，再问草稿和没保存的改动，然后画好新工程的图，最后才关窗、换内容。前面任何一步失败或取消，
    当前工程都不变；已经回答过的草稿不退回，和退出程序时一样。

    个别批次画不出来的工程标记为部分恢复：不能覆盖原文件，保存时改为另存。

    Parameters
    ----------
    confirm_drafts : callable
        逐个问没保存的草稿，返回能否继续。
    close_windows : callable
        关掉全部对话框和图窗，不再询问。
    drafts : callable
        现在有几份没保存的草稿。
    default_folder : callable
        还没有工程文件时，选保存位置从哪个文件夹开始。
    switched : callable
        换了工程之后调用。
    settings : QSettings or None
        存最近工程的地方；None 时只在这次运行里记着。
    """

    def __init__(self, session: Session, window: MainWindow, parent: QObject, *, confirm_drafts: Callable[[], bool],
                 close_windows: Callable[[], None], drafts: Callable[[], int],
                 default_folder: Callable[[], Path], switched: Callable[[], None], settings: QSettings | None):
        super().__init__(session, window, parent)
        self._confirm_drafts = confirm_drafts
        self._close_windows = close_windows
        self._drafts = drafts
        self._default_folder = default_folder
        self._switched = switched
        self._settings = settings
        self._path: Path | None = None          # 当前工程文件，没保存过时为 None
        self._partial = False                   # 有批次没恢复：不能覆盖 self._path
        self._recent: list[str] = []
        self._busy = False
        session.mark_saved()                    # 接线之前就有的内容是起点，之后的改动才要问
        window.new_project_requested.connect(self.new)
        window.open_project_requested.connect(self.open)
        window.save_project_requested.connect(self.save)
        for name in ('new_project', 'open_project', 'save_project', 'save_project_as'):
            window.set_action_enabled(name, True)
        window.set_recent_projects(self._read_recent())

    @property
    def busy(self) -> bool:
        """正在换工程或保存；这时不能再换、再存，也不能退出程序。"""
        return self._busy

    @property
    def folder(self) -> Path | None:
        """当前工程文件所在的文件夹，没保存过时为 None。"""
        return None if self._path is None else self._path.parent

    def refresh_title(self, _item_id: int | None = None) -> None:
        """标题栏显示工程名、有没有没保存的改动、是不是部分恢复；菜单「另存为」的默认位置一起更新。"""
        self._window.set_project(self._name(), self._session.changed, partial=self._partial,
                                 default_path=self._default_path())

    # ------------------------------------------------------------------
    # 新建、打开
    # ------------------------------------------------------------------

    def new(self) -> None:
        """换成空的工程。"""
        with self._exclusive() as free:
            if free and self.confirm_close():
                self._switch(self._session.prepare(ProjectContent()), None)
                self._report_success(ui_text('status.project_new'))

    def open(self, path: str) -> None:
        """打开工程文件 *path*。"""
        target = Path(path).absolute()
        with self._exclusive() as free:
            if not free:
                return
            try:
                content = read_project(target)
                before = _stamp(target)
                if not self.confirm_close():
                    return
                if _stamp(target) != before:            # 打开的就是当前文件，刚才选了保存
                    content = read_project(target)
                self._window.status_strip.show_message(ui_text('status.project_opening'))
                with _waiting():
                    prepared = self._session.prepare(content)
            except Exception as exc:
                if isinstance(exc, FileNotFoundError):
                    self._remember(target, keep=False)
                self._report_failure('error.project_open_failed', exc)
                return
            self._switch(prepared, target)
            self._remember(target)
            if prepared.failures:
                self._report_partial(prepared.failures, content)
            else:
                self._report_success(ui_text('status.project_opened', name=target.name,
                                             datasets=len(content.datasets), batches=len(prepared.batches)))

    def _switch(self, prepared: PreparedProject, path: Path | None) -> None:
        """关窗、清目录、换内容。编号会重新数起，不清目录会沿用上一个工程同编号条目的选中和展开。"""
        self._close_windows()
        window = self._window
        for catalog in (window.dataset_list, window.group_list, window.result_tree):
            catalog.reset()
        self._path, self._partial = path, bool(prepared.failures)
        self._session.replace(prepared)
        self._switched()
        if (first := next(iter(self._session.datasets), None)) is not None:
            self._make_current(first)
        self.refresh_title()

    def _report_partial(self, failures: tuple[BatchFailure, ...], content: ProjectContent) -> None:
        """列出画不出来的批次和原因。"""
        names = {entry.id: entry.name for entry in content.datasets}
        lines = []
        for failure in failures:
            batch = failure.batch
            name = batch.name or names.get(batch.recipe.dataset_id, '')
            lines.append(f'#{batch.id} {name}: {describe(failure.error)}')
        report_error(self._window, ui_count('error.project_partial', len(failures)), '\n'.join(lines))

    # ------------------------------------------------------------------
    # 保存
    # ------------------------------------------------------------------

    def save(self, path: str | None = None) -> bool:
        """
        保存工程，返回存成没有。

        *path* 为 None 时存到当前文件；没保存过，或是部分恢复的工程，先选位置。
        """
        with self._exclusive() as free:
            return free and self._save(path)

    def _save(self, path: str | None) -> bool:
        if path is None:
            path = str(self._path) if self._path is not None and not self._partial else self._ask_destination()
            if not path:
                return False
        try:
            target = self._checked_target(Path(path).absolute())
            with _waiting():
                write_project(self._session.content(), target)
        except Exception as exc:
            self._report_failure('error.project_save_failed', exc)
            return False
        self._path, self._partial = target, False
        self._session.mark_saved()
        self.refresh_title()
        self._remember(target)
        drafts = self._drafts()
        self._report_success(ui_count('status.project_saved_drafts', drafts, name=target.name) if drafts
                             else ui_text('status.project_saved', name=target.name))
        return True

    def _checked_target(self, path: Path) -> Path:
        """补上扩展名。补完撞上已有的文件时用户没确认过覆盖，部分恢复时不能写回原文件，都报错。"""
        if path.suffix.lower() != _SUFFIX:
            path = path.with_name(path.name + _SUFFIX)
            if path.exists():
                raise DesktopValueError('error.project.exists', name=path.name)
        if self._partial and self._path is not None and _same_file(path, self._path):
            raise DesktopValueError('error.project.partial_overwrite', name=path.name)
        return path

    def _default_path(self) -> Path:
        """选保存位置时的默认文件：当前文件，没保存过时用默认文件夹；部分恢复时换个名字，免得选到原文件。"""
        if self._path is None:
            return self._default_folder() / f"{ui_text('workspace.untitled_project')}{_SUFFIX}"
        return self._path.with_stem(f'{self._path.stem}_2') if self._partial else self._path

    def _ask_destination(self) -> str:
        """选保存位置，取消时为空字符串。"""
        path, _ = QFileDialog.getSaveFileName(self._window, ui_text('workspace.save_project_as'),
                                              str(self._default_path()), ui_text('filters.project'))
        return path

    # ------------------------------------------------------------------
    # 离开当前工程
    # ------------------------------------------------------------------

    def confirm_close(self) -> bool:
        """
        离开当前工程之前先问草稿，再问工程，返回能否离开。

        工程放在后面，因为草稿存下来会再改动工程。选了保存但没存成（取消了另存、写失败）时不离开。
        """
        if not self._confirm_drafts():
            return False
        session = self._session
        if not session.changed or (self._path is None and not session.datasets):    # 空的新工程没什么可存
            return True
        answer = self._window.confirm_project_close(self._name())
        return self._save(None) if answer == 'save' else answer == 'discard'

    # ------------------------------------------------------------------
    # 共用
    # ------------------------------------------------------------------

    def _name(self) -> str | None:
        return None if self._path is None else self._path.name

    @contextmanager
    def _exclusive(self) -> Iterator[bool]:
        """一次只做一件事；已经在忙时给出 False。"""
        if self._busy:
            yield False
            return
        self._busy = True
        try:
            yield True
        finally:
            self._busy = False

    def _read_recent(self) -> list[str]:
        """最近工程，新的在前。每次现读，另一个窗口可能刚改过；设置被改坏时当作没有。"""
        if self._settings is not None:
            self._settings.sync()
            try:
                found = json.loads(str(self._settings.value(_RECENT_KEY, '[]')))
            except ValueError:
                found = []
            self._recent = [item for item in found if isinstance(item, str)] if isinstance(found, list) else []
        return self._recent

    def _remember(self, path: Path, *, keep: bool = True) -> None:
        """*path* 放到最近工程的最前面；*keep* 为假时从里面去掉（文件已经不在）。"""
        others = [item for item in self._read_recent() if os.path.normcase(item) != os.path.normcase(path)]
        self._recent = ([str(path)] if keep else []) + others
        del self._recent[_RECENT_LIMIT:]
        if self._settings is not None:
            self._settings.setValue(_RECENT_KEY, json.dumps(self._recent))
            self._settings.sync()
        self._window.set_recent_projects(self._recent)


@contextmanager
def _waiting() -> Iterator[None]:
    """画图或写文件期间显示等待光标；先把状态栏的提示画出来，不处理用户输入。"""
    QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
        yield
    finally:
        QApplication.restoreOverrideCursor()


def _stamp(path: Path) -> tuple[int, int, int]:
    """文件有没有换过：替换写出的新文件编号和时间都不同。"""
    stat = path.stat()
    return stat.st_ino, stat.st_mtime_ns, stat.st_size


def _same_file(first: Path, second: Path) -> bool:
    """两个路径是不是同一个文件，大小写不同、经过链接也认得出；有一个不存在时比较路径。"""
    try:
        return first.samefile(second)
    except OSError:
        return os.path.normcase(first) == os.path.normcase(second)
