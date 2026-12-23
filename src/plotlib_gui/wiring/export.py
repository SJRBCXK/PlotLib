"""图形和数据导出的接线。

图窗右键、文件菜单和结果目录的导出请求都在这里打开图形导出对话框，按批次配方逐批重画并写出，
窗口里正在显示的图不参与导出。数据集目录和数据集工作台的数据导出也在这里：打开对话框时的数据就是写出的数据。

两种导出共用写文件的流程：先算出全部目标路径、统一确认覆盖，成功才关对话框。
"""

import re
from collections.abc import Callable, Iterator
from pathlib import Path

from PySide6.QtCore import QEventLoop, QObject, QStandardPaths, Qt
from PySide6.QtWidgets import QApplication, QDialog, QWidget

from plotlib.dataset import DataSet
from plotlib.files import file_names
from plotlib.output_table import OutputTable
from plotlib_gui.errors import DesktopKeyError, DesktopValueError
from plotlib_gui.figure_windows import FigureWindows
from plotlib_gui.i18n import ui_count, ui_text
from plotlib_gui.main_window import MainWindow
from plotlib_gui.panels.file_dialogs import DataExportDialog, ExportDialog
from plotlib_gui.records import DerivedSource
from plotlib_gui.session import Session
from plotlib_gui.view_types import (
    DataExportScope, DataExportValues, EditTableType, ExportScope, ExportValues, FigureKey, ResultExportSelection,
)
from plotlib_gui.views import batch_title, data_export_scope, WindowKey
from .common import window_title, WiringPart


type _Files = dict[int, list[tuple[FigureKey, Path]]]      # 批次编号 → 要写的 (图键, 路径)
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
    """

    def __init__(self, session: Session, window: MainWindow, parent: QObject, *, figures: FigureWindows):
        super().__init__(session, window, parent)
        self._figures = figures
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
        """正在写文件；这时不能退出程序。"""
        return self._busy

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
        name = f'B{batch_id}'
        if scope == 'figure':
            title = f'{title} · {window_title(batch, key)}'
            [name] = file_names([f'{name} {window_title(batch, key)}'])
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
        self._show(dialog, targets, selection['scope'], f'B{next(iter(batches))}' if len(batches) == 1 else '')

    def _show(self, dialog: ExportDialog, targets: list[WindowKey], scope: ExportScope, name: str) -> None:
        """填默认路径并打开。*scope* 是目录里选的范围，多选时用它区分选的是图还是批次。"""
        batch_id = targets[0][0]
        folder = self._folder or self._source_folder(self._session.batches[batch_id].recipe.dataset_id)
        dialog.set_path(str(folder / name))
        dialog.set_path(str(folder / f'B{batch_id}'), scope='batch')        # 改成整批时用；没有这个范围时不起作用

        def submit(values: ExportValues) -> None:
            whole = (scope if values['scope'] == 'selected' else values['scope']) == 'batch'
            self._export(dialog, targets, values, folder=folder, whole=whole)

        dialog.export_requested.connect(submit)
        dialog.open()

    def _export(self, dialog: ExportDialog, targets: list[WindowKey], values: ExportValues, *,
                folder: Path, whole: bool) -> None:
        """按对话框的设置导出图形。*whole* 为 True 时导出 *targets* 所在的整批。"""
        path = folder / values['path']      # 写了相对路径时，从默认位置算起
        try:
            files = self._files(targets, values, path, whole=whole)
        except Exception as exc:
            self._report_failure('error.export_failed', exc)
            return
        paths = [file for group in files.values() for _, file in group]
        if self._write(dialog, path, paths, self._figure_files(files, values['dpi'])):
            self._folder = path if len(files) > 1 else path.parent

    def _figure_files(self, files: _Files, dpi: int | None) -> Iterator[None]:
        """逐批重画，每写完一个文件交回一次。"""
        for batch_id, group in files.items():
            with self._session.redrawn_batch(batch_id) as (figures, pages):
                for key, file in group:
                    if key is not None:
                        # 分辨率只用于图片；网页给了会报错
                        figures[key].save(file, dpi=dpi if file.suffix != '.html' else None)
                    else:
                        assert pages is not None        # _files 已经查过
                        pages.save(file)
                    yield

    def _files(self, targets: list[WindowKey], values: ExportValues, path: Path, *, whole: bool) -> _Files:
        """
        每批要写哪些文件。单张图写到 *path*；其余写进 *path* 文件夹，涉及几批时每批一个子文件夹 ``B<编号>``。

        文件名用目录和窗口里的图名。Plotly 的图总是 ``.html``；它的「全部页」合成不了时报错，不写过时的结果。
        """
        chosen: dict[int, list[FigureKey]] = {}
        for batch_id, key in targets:
            chosen.setdefault(batch_id, []).append(key)
        files: _Files = {}
        for batch_id, keys in chosen.items():
            batch = self._session.batches.get(batch_id)
            if batch is None:
                raise DesktopKeyError('error.session.batch_missing', batch_id=batch_id)
            if whole:
                keys = list(batch.figures)
            elif None in keys and batch.pages is None:      # 只有一张图时，「全部页」就是它
                keys = [next(iter(batch.figures)) if key is None else key for key in keys]
            elif None in keys and batch.page_mismatch is not None:
                raise DesktopValueError('error.export.pages_mismatch', batch_id=batch_id)
            if values['scope'] == 'figure':
                files[batch_id] = [(keys[0], path)]
                continue
            suffix = 'html' if batch.recipe.request.backend == 'plotly' else values['format']
            folder = path / f'B{batch_id}' if len(chosen) > 1 else path
            names = file_names(window_title(batch, key) for key in keys)
            files[batch_id] = [(key, folder / f'{name}.{suffix}') for key, name in zip(keys, names)]
        return files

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
        dialog.set_path(str(folder / f'{default}.csv'))

        def submit(values: DataExportValues) -> None:
            path = folder / values['path']

            def write() -> Iterator[None]:
                tables[values['scope']].save(path, layout=values['layout'])
                yield

            if self._write(dialog, path, [path], write()):
                self._folder = path.parent
                if values['scope'] == 'all' and exported is not None:
                    exported()

        dialog.export_requested.connect(submit)
        dialog.open()

    # ------------------------------------------------------------------
    # 共用
    # ------------------------------------------------------------------

    def _source_folder(self, dataset_id: int) -> Path:
        """数据集的来源文件所在的文件夹；派生数据集往上找，找不到时用「文档」。"""
        entry = self._session.datasets.get(dataset_id)
        while entry is not None:
            if not isinstance(entry.source, DerivedSource):
                return Path(entry.source.path).resolve().parent
            entry = self._session.datasets.get(entry.source.parent_id)
        return Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation) or Path.home())

    def _write(self, dialog: ExportDialog | DataExportDialog, target: Path, paths: list[Path],
               writing: Iterator[None]) -> bool:
        """
        统一确认覆盖，依次写出目标文件，返回是否全部完成。

        *writing* 在每个文件成功写出后交回控制权，主线程据此更新进度，并在期间排除用户输入。
        *target* 用于成功后的状态栏提示。若中途失败，已经完成的文件保留，并报告完成数量。
        """
        if self._busy:
            return False
        done = 0
        try:
            existing = [path for path in paths if path.exists()]
            if existing and not dialog.confirm_overwrite(len(existing), existing[0].name):
                return False
            self._busy = True
            dialog.set_busy(True)
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                self._show_progress(done, len(paths))
                for folder in dict.fromkeys(path.parent for path in paths):
                    folder.mkdir(parents=True, exist_ok=True)
                for _ in writing:
                    done += 1
                    self._show_progress(done, len(paths))
            finally:
                QApplication.restoreOverrideCursor()
                dialog.set_busy(False)
                self._busy = False
        except Exception as exc:
            if done:
                self._report_failure('error.export_partial', exc, done=done, total=len(paths))
            else:
                self._report_failure('error.export_failed', exc)
            return False
        self._report_success(ui_count('status.exported', done, path=target))
        dialog.done(QDialog.DialogCode.Accepted)
        return True

    def _show_progress(self, done: int, total: int) -> None:
        self._window.status_strip.show_message(ui_text('status.exporting', done=done, total=total))
        QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
