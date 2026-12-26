"""图形和数据导出的接线。

图窗右键、文件菜单和结果目录的导出请求都在这里打开图形导出对话框，按批次配方逐批重画并写出，
窗口里正在显示的图不参与导出。数据集目录和数据集工作台的数据导出也在这里：打开对话框时的数据就是写出的数据。

两种导出共用写文件的流程：先算出全部目标路径、统一确认覆盖，成功才关对话框。
路径只由 `figure_files`、`data_file` 和 `check_files` 算，预览和写出用同一份结果。
"""

import itertools
import os
import re
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple, cast

from PySide6.QtCore import QEventLoop, QObject, QStandardPaths, Qt, Signal
from PySide6.QtWidgets import QApplication, QDialog, QWidget

from plotlib.dataset import DataSet
from plotlib.files import file_names
from plotlib.output_table import OutputTable
from plotlib_gui.errors import DesktopError, DesktopKeyError, DesktopValueError
from plotlib_gui.figure_windows import FigureWindows
from plotlib_gui.i18n import ui_count, ui_text
from plotlib_gui.main_window import MainWindow
from plotlib_gui.panels.file_dialogs import DataExportDialog, ExportDialog
from plotlib_gui.records import Batch, DerivedSource
from plotlib_gui.session import Session
from plotlib_gui.view_types import (
    DataExportScope, DataExportValues, EditTableType, ExportPlanValues, ExportScope, ExportValues, FigureKey,
    ResultExportSelection,
)
from plotlib_gui.views import batch_title, custom_figure_name, data_export_scope, figure_title, WindowKey
from .common import describe, WiringPart


class ExportFile(NamedTuple):
    """要写的一个文件。数据导出没有批次，图键不用。"""

    path: Path
    batch_id: int | None = None
    key: FigureKey = None


@dataclass(frozen=True)
class ExportPlan:
    """
    一次导出会写什么：全部文件，以及写之前磁盘上的情况。

    Attributes
    ----------
    folder : Path
        保存位置的完整路径。
    files : tuple of ExportFile
        要写的文件，路径都在 *folder* 下面，按写出的顺序；同一批次的排在一起。
    existing : tuple of Path
        已经存在、会被覆盖的文件，顺序同 *files*。
    new_folders : tuple of Path
        要新建的文件夹，从外到内；保存位置本身不存在时也在里面。
    """

    folder: Path
    files: tuple[ExportFile, ...]
    existing: tuple[Path, ...]
    new_folders: tuple[Path, ...]


_FIGURE_SUFFIX = re.compile(r'\.(png|svg|pdf|html)$', re.IGNORECASE)      # 文件名里误填的导出扩展名
_DATA_SUFFIX = re.compile(r'\.(csv|xlsx)$', re.IGNORECASE)
# 数据集名常带来源文件的扩展名（如「a.csv（数据集处理）」），取默认文件名时去掉
_TABLE_SUFFIX = re.compile(r'\.(csv|xlsx?|txt|dat)(?![A-Za-z0-9])', re.IGNORECASE)


class ExportWiring(WiringPart):
    """
    接管图形与数据的正式导出，包括目标选择、覆盖确认、写出和进度反馈。

    图形按配方重画，数据使用打开对话框时的快照，二者共用最近导出位置。
    对话框在导出成功后关闭；取消覆盖或写出失败时保留设置。

    Parameters
    ----------
    figures : FigureWindows
        主窗口的图窗管理，提供当前图窗和右键导出请求。
    project_folder : callable
        当前工程文件所在的文件夹，没有时返回 None；来源文件的文件夹不在时用它作默认位置。
    """

    location_changed = Signal()         # 导出成功，默认位置换成了这次的

    def __init__(self, session: Session, window: MainWindow, parent: QObject, *, figures: FigureWindows,
                 project_folder: Callable[[], Path | None]):
        super().__init__(session, window, parent)
        self._figures = figures
        self._project_folder = project_folder
        self._folder: Path | None = None        # 上次导出的位置，下次的默认位置（图形和数据共用）
        self._busy = False
        figures.export_requested.connect(lambda key: self._open_one(key[0], 'figure', key[1]))
        figures.changed.connect(self._refresh_action)
        window.export_requested.connect(self._open_active)
        window.result_tree.export_requested.connect(self._open_one)
        window.result_tree.export_many_requested.connect(self._open_many)
        window.dataset_list.export_requested.connect(self._open_dataset)

    @property
    def busy(self) -> bool:
        """正在写文件；这时不能退出程序，也不能换工程。"""
        return self._busy

    def forget_location(self) -> None:
        """换了工程：上次导出的位置属于原来的工程，不再作默认位置。"""
        self._folder = None

    # ------------------------------------------------------------------
    # 图形
    # ------------------------------------------------------------------

    def _refresh_action(self) -> None:
        """文件菜单的「导出图形」导出当前图窗，没有当前图窗时不可用。"""
        self._window.set_action_enabled('export', self._figures.active() is not None)

    def _open_active(self) -> None:
        if (key := self._figures.active()) is not None:
            self._open_one(key[0], 'figure', key[1])

    def _open_one(self, batch_id: int, scope: ExportScope, key: FigureKey) -> None:
        """导出一张图（可在对话框里改成整批）或一批图。"""
        batch = self._session.batches.get(batch_id)
        if batch is None:
            self._report_failure('error.export_failed', DesktopKeyError('error.session.batch_missing', batch_id=batch_id))
            return
        title = batch_title(self._session, batch)
        name = ''
        if scope == 'figure':
            shown = figure_title(batch, key)
            title = f'{title} · {shown}'
            renamed = custom_figure_name(batch, key) is not None
            name = shown if renamed else f'{_batch_name(batch)} {shown}'      # 起过名的图直接用它的名字
        dialog = ExportDialog(self._window)
        dialog.set_target(title, batch.recipe.request.backend, has_figure=scope == 'figure', scope=scope)
        self._show(dialog, [(batch_id, key)], scope, name)

    def _open_many(self, selection: ResultExportSelection) -> None:
        """导出目录里多选的图或批次；没有选中项时不打开，有批次已经不在时报失败。"""
        targets = selection['targets']
        if not targets:
            return
        missing = next((batch_id for batch_id, _ in targets if batch_id not in self._session.batches), None)
        if missing is not None:
            self._report_failure('error.export_failed', DesktopKeyError('error.session.batch_missing', batch_id=missing))
            return
        batches = {batch_id: self._session.batches[batch_id] for batch_id, _ in targets}
        backends = {batch.recipe.request.backend for batch in batches.values()}
        dialog = ExportDialog(self._window)
        dialog.set_target(' · '.join(batch_title(self._session, batch) for batch in batches.values()),
                          backends.pop() if len(backends) == 1 else 'mixed', has_figure=False, scope='selected',
                          count=len(targets))
        self._show(dialog, targets, selection['scope'])

    def _show(self, dialog: ExportDialog, targets: list[WindowKey], scope: ExportScope, name: str = '') -> None:
        """填默认位置、单张图的文件名 *name* 和各批的子文件夹并打开。*scope* 是目录里选的范围，多选时用它区分图和批次。"""
        batches = [self._session.batches[batch_id] for batch_id in dict.fromkeys(batch_id for batch_id, _ in targets)]
        folder = self._folder or self._source_folder(batches[0].recipe.dataset_id)
        dialog.set_batches([{'id': batch.id, 'title': batch_title(self._session, batch),
                             'folder_name': _batch_name(batch)} for batch in batches])
        dialog.set_location(str(folder), name)

        def plan(values: ExportValues) -> ExportPlan:
            location = _location(folder, values['folder'])
            whole = (scope if values['scope'] == 'selected' else values['scope']) == 'batch'
            return check_files(location, figure_files(
                self._session, targets, folder=location, file_format=values['format'], whole=whole,
                name=values['name'] if values['scope'] == 'figure' else None, root=values['root'],
                subfolders=values['subfolders'], prefix=values['prefix'], suffix=values['suffix']))

        self._open(dialog, plan, lambda values, files: self._figure_files(files, values['dpi']))

    def _figure_files(self, files: Iterable[ExportFile], dpi: int | None) -> Iterator[None]:
        """逐批重画，每写完一个文件交回一次。"""
        for batch_id, group in itertools.groupby(files, key=lambda file: file.batch_id):
            assert batch_id is not None         # 图形的文件都带批次编号
            with self._session.redrawn_batch(batch_id) as (figures, pages):
                for path, _, key in group:
                    if key is not None:
                        # 分辨率只用于图片；网页给了会报错
                        figures[key].save(path, dpi=dpi if path.suffix != '.html' else None)
                    else:
                        assert pages is not None        # figure_files 已经查过
                        pages.save(path)
                    yield

    # ------------------------------------------------------------------
    # 数据
    # ------------------------------------------------------------------

    def _open_dataset(self, dataset_id: int) -> None:
        """目录右键：导出那一行的数据集。目录过期、数据集已经不在时不打开。"""
        entry = self._session.datasets.get(dataset_id)
        if entry is not None:
            self.open_data(self._window, entry.dataset, 'dataset', self._dataset_label(dataset_id), dataset_id)

    def open_data(self, parent: QWidget, dataset: DataSet, table_type: EditTableType, name: str, dataset_id: int, *,
                  visible: list[int] | None = None, exported: Callable[[], None] | None = None) -> None:
        """
        打开数据导出对话框。写出的就是打开时的这份数据，之后草稿怎么变都不影响。

        Parameters
        ----------
        parent : QWidget
            对话框的父窗口，导出期间被挡住。
        dataset : DataSet
            要导出的数据集或输出表，不会被修改。
        table_type : {'dataset', 'output'}
            对话框显示的类型，也决定默认布局。
        name : str
            显示的名字，也用来取默认文件名。
        dataset_id : int
            数据来自哪个已登记的数据集，用来找默认位置；已经删掉时用「文档」。
        visible : list of int or None, optional
            筛选后可见的列位置；没有筛选时为 None，这时只能导出整表。
        exported : callable or None, optional
            整表写成功后调用；只导出可见列时不调用。
        """
        tables: dict[DataExportScope, DataSet] = {'all': dataset}
        if visible is not None:
            tables['visible'] = OutputTable.from_dataset(dataset, visible) if visible else OutputTable().update_attributes()
        folder = self._folder or self._source_folder(dataset_id)
        dialog = DataExportDialog(parent)
        dialog.set_target(name, table_type, {scope: data_export_scope(table) for scope, table in tables.items()})
        # 默认名和来源文件不同，免得一不留神覆盖原始数据
        [default] = file_names([ui_text('data_export.default_name', name=_TABLE_SUFFIX.sub('', name))])
        dialog.set_location(str(folder), default)

        def plan(values: DataExportValues) -> ExportPlan:
            location = _location(folder, values['folder'])
            return check_files(location, [data_file(location, values['name'], values['format'])])

        def write(values: DataExportValues, files: tuple[ExportFile, ...]) -> Iterator[None]:
            [(path, _, _)] = files
            tables[values['scope']].save(path, layout=values['layout'])
            yield

        def finished(values: DataExportValues) -> None:
            if values['scope'] == 'all' and exported is not None:
                exported()

        self._open(dialog, plan, write, finished)

    # ------------------------------------------------------------------
    # 共用
    # ------------------------------------------------------------------

    def _open[V: (ExportValues, DataExportValues)](
            self, dialog: ExportDialog | DataExportDialog, plan: Callable[[V], ExportPlan],
            write: Callable[[V, tuple[ExportFile, ...]], Iterator[None]],
            finished: Callable[[V], None] = lambda values: None) -> None:
        """
        接上预览和写出，算好首次预览后打开。

        *plan* 按对话框的设置算出要写的文件，预览和写出都用它，写之前重新算一次。算不出时把原因交给对话框，不写文件。
        *write* 每写完一个文件交回一次，全部写成功后调用 *finished*。
        """
        def preview(values: V) -> ExportPlan | None:
            try:
                planned = plan(values)
            except (DesktopError, OSError) as exc:      # 名字写错、撞名，或磁盘读不到
                dialog.set_plan({'folder': values['folder'], 'files': [], 'new_folders': [], 'issue': describe(exc)})
                return None
            dialog.set_plan(_plan_values(planned))
            return planned

        def submit(values: V) -> None:
            planned = preview(values)
            if planned is None:
                return
            if self._write(dialog, planned, write(values, planned.files)):
                self._folder = planned.folder
                self.location_changed.emit()
                finished(values)
            else:
                preview(values)         # 可能已经写出几个，更新「将覆盖」的标记

        dialog.plan_requested.connect(preview)
        dialog.export_requested.connect(submit)
        preview(cast(V, dialog.values()))
        dialog.open()

    @property
    def default_folder(self) -> Path:
        """选保存位置时从哪里开始：上次导出的位置，没有时是第一个数据集的来源文件夹。"""
        return self._folder or self._source_folder(next(iter(self._session.datasets), None))

    def _source_folder(self, dataset_id: int | None) -> Path:
        """数据集的来源文件所在的文件夹；派生数据集往上找。找不到或文件夹不在时用工程所在的文件夹，再没有用「文档」。"""
        entry = None if dataset_id is None else self._session.datasets.get(dataset_id)
        while entry is not None and isinstance(entry.source, DerivedSource):
            entry = self._session.datasets.get(entry.source.parent_id)
        if entry is not None and not isinstance(entry.source, DerivedSource):
            try:
                folder = Path(entry.source.path).resolve().parent
                if folder.is_dir():
                    return folder
            except OSError:                 # 网络盘断开等
                pass
        if (folder := self._project_folder()) is not None:
            return folder
        return Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation) or Path.home())

    def _write(self, dialog: ExportDialog | DataExportDialog, plan: ExportPlan, writing: Iterator[None]) -> bool:
        """
        统一确认覆盖，依次写出目标文件，返回是否全部完成。

        *writing* 在每个文件成功写出后交回控制权，主线程据此更新进度，并在期间排除用户输入。
        若中途失败，已经完成的文件保留，并报告完成数量。
        """
        if self._busy:
            return False
        done = 0
        try:
            if plan.existing and not dialog.confirm_overwrite(len(plan.existing), plan.existing[0].name):
                return False
            self._busy = True
            dialog.set_busy(True)
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                self._show_progress(done, len(plan.files))
                for folder in plan.new_folders:
                    folder.mkdir(parents=True, exist_ok=True)
                for _ in writing:
                    done += 1
                    self._show_progress(done, len(plan.files))
            finally:
                QApplication.restoreOverrideCursor()
                dialog.set_busy(False)
                self._busy = False
        except Exception as exc:
            if done:
                self._report_failure('error.export_partial', exc, done=done, total=len(plan.files))
            else:
                self._report_failure('error.export_failed', exc)
            return False
        self._report_success(ui_count('status.exported', done, path=_shown_target(plan)))
        dialog.done(QDialog.DialogCode.Accepted)
        return True

    def _show_progress(self, done: int, total: int) -> None:
        self._window.status_strip.show_message(ui_text('status.exporting', done=done, total=total))
        QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)


def _batch_name(batch: Batch) -> str:
    """文件和文件夹名里怎么称呼这批：用户起的名字，没起过时用 ``B<编号>``。"""
    return batch.name or f'B{batch.id}'


# ============================================================================
# 路径：预览和写出共用
# ============================================================================

def figure_files(session: Session, targets: Iterable[WindowKey], *, folder: Path, file_format: str, whole: bool = False,
                 name: str | None = None, root: str | None = None, subfolders: Mapping[int, str | None] | None = None,
                 prefix: str = '', suffix: str = '') -> list[ExportFile]:
    """
    图形导出要写哪些文件，只算不写。

    给了 *name* 时以该名称写出一张图。批量导出从图名生成文件名，再加上前后缀。
    多选中的 Plotly「全部页」使用该条目的显示名称，即使批次只有一张图。整组逐页导出使用各页的图名。
    涉及多批时每批使用一个子文件夹。用户写的名字和图名里的非法字符都换成 ``_``，同一文件夹里重名时加 ``_2``、``_3``。
    Plotly 的图总是 ``.html``。

    Parameters
    ----------
    session : Session
        会话。
    targets : iterable of (int, FigureKey)
        目录里选的 ``(批次编号, 图键)``；Plotly 的「全部页」键为 None，只有一张图时就是那张图。
    folder : Path
        保存位置。
    file_format : str
        Matplotlib 图的格式，同扩展名。
    whole : bool, default False
        导出 *targets* 所在的整批，不含从目录删掉的图；Plotly 逐页写。
    name : str or None, optional
        单张图的文件名；末尾误填的导出扩展名会去掉。
    root : str or None, optional
        总文件夹，None 表示不建。
    subfolders : mapping of int to str or None, optional
        ``{批次编号: 子文件夹}``。没写到的批次用它的名字或 ``B<编号>``。只有一批时可以是 None，直接写入父目录，
        即保存目录或由 *root* 指定的总文件夹。
    prefix, suffix : str, optional
        加在每个图名前后，单张图不用。

    Returns
    -------
    list of ExportFile
        按批次排列。

    Raises
    ------
    DesktopKeyError
        有批次不存在。
    DesktopValueError
        名字为空白、没有可导出的图，或「全部页」因为单图修改合成不了（不写过时的结果）。
    """
    chosen: dict[int, list[FigureKey]] = {}
    for batch_id, key in dict.fromkeys(targets):        # 重复的目标只写一份
        chosen.setdefault(batch_id, []).append(key)
    batches: dict[int, Batch] = {}
    for batch_id in chosen:
        if batch_id not in session.batches:
            raise DesktopKeyError('error.session.batch_missing', batch_id=batch_id)
        batches[batch_id] = session.batches[batch_id]
    base = folder if root is None else folder / _clean(root, 'error.export.folder_empty')
    folders = _batch_folders(batches, base, subfolders or {}) if name is None else dict.fromkeys(batches, folder)
    files: list[ExportFile] = []
    for batch_id, keys in chosen.items():
        batch = batches[batch_id]
        if whole:
            keys = [*batch.listed]
        titles = [figure_title(batch, key) for key in keys]     # 选的是「全部页」时用它的名字，同目录里显示的
        if None in keys and batch.pages is None:        # 只有一张图时，「全部页」就是它
            keys = [next(iter(batch.figures)) if key is None else key for key in keys]
        elif None in keys and batch.page_mismatch is not None:
            raise DesktopValueError('error.export.pages_mismatch', batch_id=batch_id)
        extension = 'html' if batch.recipe.request.backend == 'plotly' else file_format
        if name is not None:
            names = [_clean(_FIGURE_SUFFIX.sub('', name.strip()), 'error.export.name_empty')]
        else:
            names = file_names(f'{prefix}{title}{suffix}' for title in titles)
        files += [ExportFile(folders[batch_id] / f'{stem}.{extension}', batch_id, key)
                  for key, stem in zip(keys, names)]
    if not files:
        raise DesktopValueError('error.export.no_files')
    return files


def data_file(folder: Path, name: str, file_format: str) -> ExportFile:
    """
    数据导出要写的文件：*name* 末尾误填的导出扩展名去掉，非法字符换成 ``_``。

    Raises
    ------
    DesktopValueError
        名字为空白。
    """
    return ExportFile(folder / f"{_clean(_DATA_SUFFIX.sub('', name.strip()), 'error.export.name_empty')}.{file_format}")


def check_files(folder: Path, files: Iterable[ExportFile]) -> ExportPlan:
    """
    看磁盘上的情况：哪些文件会被覆盖、要新建哪些文件夹。只读，不建文件夹。

    Raises
    ------
    DesktopValueError
        要写文件的位置已有同名文件夹，或要放文件夹的位置（含保存位置的上级）已有同名文件。
    """
    files = tuple(files)
    new_folders: dict[Path, None] = {}
    for parent in dict.fromkeys(file.path.parent for file in files):
        missing: list[Path] = []
        for path in (parent, *parent.parents):
            if path.is_dir():
                break
            if path.exists():
                raise DesktopValueError('error.export.folder_is_file', path=path)
            if path == folder or folder in path.parents:
                missing.append(path)        # 保存位置的上级随它一起建，不单独列
        new_folders.update(dict.fromkeys(reversed(missing)))
    existing = tuple(file.path for file in files if file.path.exists())
    for path in existing:
        if path.is_dir():
            raise DesktopValueError('error.export.file_is_folder', path=path)
    return ExportPlan(folder=folder, files=files, existing=existing, new_folders=tuple(new_folders))


def _location(base: Path, text: str) -> Path:
    """对话框里写的保存位置；相对路径从 *base* 算起，空白时报错。"""
    if not text.strip():
        raise DesktopValueError('error.export.folder_empty')
    return base / text


def _plan_values(plan: ExportPlan) -> ExportPlanValues:
    """交给对话框的预览：路径相对保存位置；保存位置本身也要新建时写它的完整路径。"""
    existing = set(plan.existing)
    return {'folder': str(plan.folder),
            'files': [{'path': str(file.path.relative_to(plan.folder)), 'exists': file.path in existing}
                      for file in plan.files],
            'new_folders': [str(folder if folder == plan.folder else folder.relative_to(plan.folder))
                            for folder in plan.new_folders],
            'issue': None}


def _shown_target(plan: ExportPlan) -> Path:
    """成功提示里写的位置：只有一个文件时是它，几个文件时是都在其中的最里层文件夹。"""
    if len(plan.files) == 1:
        return plan.files[0].path
    return Path(os.path.commonpath([file.path.parent for file in plan.files]))


def _batch_folders(batches: Mapping[int, Batch], base: Path, subfolders: Mapping[int, str | None]) -> dict[int, Path]:
    """每批写进哪个文件夹。几批都要有自己的子文件夹，重名的加序号。"""
    names = {batch_id: subfolders.get(batch_id, _batch_name(batch)) for batch_id, batch in batches.items()}
    if len(names) == 1 and None in names.values():
        return dict.fromkeys(batches, base)
    cleaned = file_names(_clean(name or '', 'error.export.folder_empty') for name in names.values())
    return {batch_id: base / name for batch_id, name in zip(names, cleaned)}


def _clean(name: str, blank: str) -> str:
    """用户写的一个文件或文件夹名换成能用的；空白时报错，*blank* 是文案键。"""
    if not name.strip():
        raise DesktopValueError(blank)
    return file_names([name])[0]
