"""数据集工作台的窗口绑定、草稿操作、保存与关闭确认。

冻结步骤、表格快照和撤销重做由 `~plotlib_gui.editdataset.DatasetDraft` 管理，面板通过普通载荷显示工作表。
只有保存成功时才向 Session 登记派生数据集。草稿可以转成输出表，只用于导出；写文件由总装传入的回调完成。
"""

from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from typing import cast, Protocol

import numpy as np
from PySide6.QtCore import QObject, Qt
from PySide6.QtWidgets import QWidget

from plotlib.dataset import DataSet
from plotlib.editdataset import TableData, to_table
from plotlib.errors import PlotlibError
from plotlib.output_table import OutputTable
from plotlib_gui.editdataset import DatasetDraft, TableType
from plotlib_gui.errors import DesktopError
from plotlib_gui.forms import edit_step
from plotlib_gui.i18n import ui_text
from plotlib_gui.main_window import MainWindow
from plotlib_gui.panels.editdataset import EditDatasetDialog
from plotlib_gui.records import EditPreview
from plotlib_gui.session import Session
from plotlib_gui.view_types import EditFormValues, EditTableType
from plotlib_gui.views import (
    edit_draft_state, edit_operation_items, edit_result_values, edit_table_error_values, title_issue_values,
    workbench_table_values,
)
from .common import bring_up, WiringPart


class ExportData(Protocol):
    """打开数据导出对话框的回调，见 `~plotlib_gui.wiring.export.ExportWiring.open_data`。"""

    def __call__(self, parent: QWidget, dataset: DataSet, table_type: EditTableType, name: str, dataset_id: int, *,
                 visible: list[int] | None = None, exported: Callable[[], None] | None = None) -> None: ...


class _KeepEditing(Exception):
    """问是否转成输出表时选了「继续编辑」：这一步不做，也不算失败。"""


@dataclass
class _Bench:
    """一个数据集工作台窗口在接线层的状态。

    Attributes
    ----------
    dataset_id : int or None
        显示的已登记数据集，有草稿时就是草稿的底数据集；窗口清空了（数据集删了）为 None。
    draft : DatasetDraft or None
        窗口的草稿；没有时窗口是干净的只读预览，可以被查看数值的入口复用。
    processing : bool
        处理区是否展开。
    exported : DataSet or None
        最近一次整表导出的数据；关窗时输出表和它一样就不用再问。
    """

    dataset_id: int | None = None
    draft: DatasetDraft | None = None
    processing: bool = False
    exported: DataSet | None = None


class EditDatasetWiring(WiringPart):
    """
    数据集工作台。按窗口记显示的数据集和草稿。

    没有草稿的窗口是干净的，跟着目录刷新，可以被查看数值的入口复用；有草稿的窗口固定绑定，草稿只读 Session，
    保存时才登记子数据集。界面的「解锁」就是草稿的表格编辑期（``draft.locked``），「锁定」是提交这轮改格。
    点结果候选随每次操作的回填更新，目录变化时不主动刷新（回填会重建表单，清掉填了一半的条件）。

    Parameters
    ----------
    export_data : callable
        打开数据导出对话框。
    """

    def __init__(self, session: Session, window: MainWindow, parent: QObject, *, export_data: ExportData):
        super().__init__(session, window, parent)
        self._export_data = export_data
        self._benches: dict[EditDatasetDialog, _Bench] = {}     # 开着的工作台 → 显示的数据集、草稿和处理区
        # 目录的双击和右键菜单带着那一行的编号，只按这个编号做；菜单栏和顶栏的入口按目录的当前选择
        window.dataset_list.preview_requested.connect(self.open_view)
        window.data_preview_requested.connect(lambda: self.open_view(window.dataset_list.current_id()))
        window.edit_dataset_requested.connect(self._open_current_edit)          # 「数据」菜单：数据集处理
        window.dataset_list.edit_dataset_requested.connect(self._open_edit)

    def open_view(self, dataset_id: int | None, samples: list[int] | None = None) -> EditDatasetDialog | None:
        """打开只读数据集工作台，供目录、样品及分组的查看数值入口共用。

        优先复用正在显示目标数据集的干净窗口，其次复用其他干净窗口，没有可复用窗口时新建。

        Parameters
        ----------
        dataset_id : int or None
            已登记数据集的编号。无选中项或编号失效时不打开。
        samples : list of int or None, optional
            预选的实际样品号，省略时预览全部样品。

        Returns
        -------
        EditDatasetDialog or None
            已显示的只读工作台，无有效数据集时返回 ``None``。
        """
        if dataset_id is None or dataset_id not in self._session.datasets:
            return None
        dialog = self._clean_bench(dataset_id) or self._new_bench()
        self._show_registered(dialog, dataset_id, samples)
        bring_up(dialog)
        return dialog

    def _open_current_edit(self) -> None:
        """「数据」菜单的入口：按目录当前选中的数据集进处理；没有选中时不打开。"""
        dataset_id = self._window.dataset_list.current_id()
        if dataset_id is not None:
            self._open_edit(dataset_id)

    def _open_edit(self, dataset_id: int) -> EditDatasetDialog | None:
        """处理入口（「数据集处理…」菜单、目录右键）：同一数据集的干净窗口就地进处理，否则新开；
        建草稿、展开处理区、默认解锁。数据集不在（目录过期）时不打开。"""
        if dataset_id not in self._session.datasets:
            return None
        dialog = self._clean_bench(dataset_id, same_only=True)
        if dialog is None:
            dialog = self._new_bench()
            self._show_registered(dialog, dataset_id)
        if self._open_processing(dialog):
            self._unlock(dialog)
        bring_up(dialog)
        return dialog

    def _clean_bench(self, dataset_id: int, *, same_only: bool = False) -> EditDatasetDialog | None:
        """可以复用的干净窗口（没有草稿）：优先正显示 *dataset_id* 的；*same_only* 时只要这种。"""
        clean = [dialog for dialog, bench in self._benches.items() if bench.draft is None]
        same = [dialog for dialog in clean if self._benches[dialog].dataset_id == dataset_id]
        candidates = same if same or same_only else clean
        return candidates[0] if candidates else None

    def _new_bench(self) -> EditDatasetDialog:
        """新开一个工作台窗口，接上信号；关掉时注销。"""
        dialog = EditDatasetDialog(self._window)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.set_operations(edit_operation_items())   # 处理表单按库的登记表生成
        self._benches[dialog] = _Bench()
        dialog.apply_requested.connect(partial(self._apply_edit, dialog))
        dialog.undo_requested.connect(partial(self._step_edit, dialog, DatasetDraft.undo))
        dialog.redo_requested.connect(partial(self._redo_edit, dialog))
        dialog.table_edit_requested.connect(partial(self._unlock, dialog))
        dialog.table_finish_requested.connect(partial(self._lock, dialog))
        dialog.table_cancel_requested.connect(partial(self._discard_table_edit, dialog))
        dialog.processing_requested.connect(partial(self._open_processing, dialog))
        dialog.processing_closed.connect(partial(self._close_processing, dialog))
        dialog.copy_table_requested.connect(partial(self._copy_table, dialog))
        dialog.save_requested.connect(partial(self._save_edit, dialog))
        dialog.convert_requested.connect(partial(self._convert, dialog))
        dialog.export_requested.connect(partial(self._open_export, dialog))
        dialog.close_requested.connect(partial(self._close_edit, dialog))
        dialog.finished.connect(lambda _result: self._benches.pop(dialog, None))
        return dialog

    def _show_registered(self, dialog: EditDatasetDialog, dataset_id: int | None,
                         samples: list[int] | None = None) -> None:
        """窗口显示已登记的数据集（只读、按格取数），预选 *samples*；数据集已经没了时清空。"""
        bench = self._benches[dialog]
        entry = self._session.datasets.get(dataset_id) if dataset_id is not None else None
        bench.dataset_id = entry.id if entry is not None else None
        if entry is None:
            dialog.set_preview(None, '', None)
        else:
            dialog.set_preview(entry.id, self._dataset_label(entry.id), workbench_table_values(entry.dataset),
                               selected_samples=samples)

    def refresh_datasets(self, dataset_id: int | None) -> None:
        """目录变化时：有草稿的窗口只换底数据集的名字；没有草稿的更新标题，或清空已删除数据集的投影。"""
        for dialog, bench in list(self._benches.items()):
            if bench.draft is not None:
                dialog.set_base_name(bench.draft.base_name)
            elif bench.dataset_id is not None and dataset_id in (None, bench.dataset_id):
                self._show_registered(dialog, bench.dataset_id)

    def _ensure_draft(self, dialog: EditDatasetDialog) -> DatasetDraft | None:
        """窗口的草稿；还没有时为显示的数据集新建并回填。窗口已经清空（数据集删了）时为 None。"""
        bench = self._benches[dialog]
        if bench.draft is None:
            if bench.dataset_id is None or bench.dataset_id not in self._session.datasets:
                return None
            bench.draft = DatasetDraft(self._session, bench.dataset_id)
            self._show_draft(dialog, bench.draft.preview())
        return bench.draft

    def _show_draft(self, dialog: EditDatasetDialog, preview: EditPreview) -> None:
        """同一份草稿的状态和结果一起回填（工作台口径：行号从 1 数）。"""
        draft = cast(DatasetDraft, self._benches[dialog].draft)
        dialog.set_draft(edit_draft_state(self._session, draft), edit_result_values(preview))

    def _open_processing(self, dialog: EditDatasetDialog) -> bool:
        """展开处理区（没有草稿时先建）；返回是否展开了。"""
        if self._ensure_draft(dialog) is None:
            return False
        self._benches[dialog].processing = True
        dialog.set_processing_visible(True)
        return True

    def _close_processing(self, dialog: EditDatasetDialog) -> None:
        """收起处理区；草稿能丢就丢（见 `_release_draft`）。"""
        self._benches[dialog].processing = False
        dialog.set_processing_visible(False)
        self._release_draft(dialog)

    def _release_draft(self, dialog: EditDatasetDialog) -> None:
        """处理区收起、无历史步骤且表格已锁定时释放草稿，恢复可复用的只读窗口。"""
        bench = self._benches[dialog]
        draft = bench.draft
        if draft is not None and not bench.processing and not draft.history and not draft.locked:
            bench.draft = None
            self._show_registered(dialog, bench.dataset_id)

    def _unlock(self, dialog: EditDatasetDialog) -> bool:
        """解锁：草稿进表格编辑期（没有草稿时先建），把当前结果的整表交给窗口。返回是否解锁了。"""
        draft = self._ensure_draft(dialog)
        if draft is None:
            return False
        try:
            table = draft.begin_table_edit()
        except Exception as exc:
            self._report_failure('error.editdataset_failed', exc)
            return False
        dialog.set_table(table)
        return True

    def _lock(self, dialog: EditDatasetDialog, table: object) -> None:
        """校验并提交本轮表格编辑，失败时保留解锁状态及输入，成功后按需释放空草稿。"""
        if self._finish_table_edit(dialog, table):
            self._release_draft(dialog)

    def _discard_table_edit(self, dialog: EditDatasetDialog) -> None:
        """放弃这轮改格并锁定；之后草稿能丢就丢。"""
        if self._run_edit(dialog, DatasetDraft.cancel_table_edit):
            self._release_draft(dialog)

    def _commit_table(self, dialog: EditDatasetDialog, *, refresh: bool = True, relax: bool = True,
                      as_output: bool = False) -> bool:
        """
        解锁时做别的动作之前先收尾这轮表格编辑：有改格就提交（校验不过返回假），没改就放弃空编辑。

        *refresh* 为假时放弃空编辑不回填窗口（处理、撤销、重做用）：草稿历史没变，接下来的动作做完会一起回填，
        动作失败后窗口重新解锁；这样失败时表单还是用户刚填的值，改了可以直接再提交。保存、关窗照常回填。
        *relax*、*as_output* 见 `_finish_table_edit`。
        """
        draft = self._benches[dialog].draft
        if draft is None or not draft.locked:
            return True
        if dialog.table_changed():
            table = dialog.table_value()
            return table is not None and self._finish_table_edit(dialog, table, relax=relax, as_output=as_output)
        if refresh:
            return self._run_edit(dialog, DatasetDraft.cancel_table_edit)
        draft.cancel_table_edit()
        return True

    def _step_edit(self, dialog: EditDatasetDialog, act: Callable[[DatasetDraft], EditPreview], *,
                   as_output: bool = False) -> None:
        """应用、撤销、重做、转换：解锁时先收尾表格编辑（提交校验不过就不做），做完再重新解锁；动作失败弹窗，
        已提交的改格保留，照样重新解锁。没改格时失败不回填草稿，表单保留用户刚填的值。
        *as_output* 为真时这轮改格直接按输出表提交。"""
        draft = self._ensure_draft(dialog)
        if draft is None:
            return
        unlocked = draft.locked
        if not self._commit_table(dialog, refresh=False, as_output=as_output):
            return
        self._run_edit(dialog, act)
        if unlocked:
            self._unlock(dialog)

    def _apply_edit(self, dialog: EditDatasetDialog, values: EditFormValues) -> None:
        """表单值（工作台口径：行号从 1 数、两头都含）换成步骤再应用；表单写错和应用失败一样报「数据集处理失败」。

        只因为同一通道的标题不一致而失败时，先问要不要转成输出表继续；不转就什么都不做，也不弹失败。
        """
        def act(draft: DatasetDraft) -> EditPreview:
            step = edit_step(values)
            try:
                return draft.apply(step)
            except PlotlibError:
                issue = draft.output_issue(step)
                if issue is None:
                    raise
                if not dialog.confirm_output(title_issue_values(issue)):
                    raise _KeepEditing from None
                return draft.apply(step, as_output=True)

        self._step_edit(dialog, act)

    def _convert(self, dialog: EditDatasetDialog, to: str) -> None:
        """顶部的转换入口。转成输出表时，待提交的改格标题不一致也能一起提交；转回数据集时标题对不上就报失败。"""
        self._step_edit(dialog, lambda draft: draft.convert(cast(TableType, to)), as_output=to == 'output')

    def _redo_edit(self, dialog: EditDatasetDialog) -> None:
        """重做；解锁且有待提交的改格时不做：提交会记成新步骤，把要重做的分支丢掉（窗口也禁用了这个按钮）。"""
        draft = self._benches[dialog].draft
        if draft is not None and draft.locked and dialog.table_changed():
            return
        self._step_edit(dialog, DatasetDraft.redo)

    def _run_edit(self, dialog: EditDatasetDialog, act: Callable[[DatasetDraft], EditPreview]) -> bool:
        """对窗口的草稿做一个动作（应用、撤销、重做、放弃表格编辑），成功回填；失败弹窗，草稿不变。返回是否成功。"""
        draft = self._benches[dialog].draft
        if draft is None:
            return False
        dialog.set_busy(True)
        try:
            preview = act(draft)
        except _KeepEditing:
            return False
        except Exception as exc:
            self._report_failure('error.editdataset_failed', exc)
            return False
        finally:
            dialog.set_busy(False)
        self._show_draft(dialog, preview)
        return True

    def _finish_table_edit(self, dialog: EditDatasetDialog, table: object, *, relax: bool = True,
                           as_output: bool = False) -> bool:
        """交回编辑后的表（``TableData`` 或制表符文本）。校验不过时不弹窗：报错（工作台文字）换成坐标交给表格，
        草稿仍在表格编辑期，用户接着改；其他异常照常报失败。返回是否已提交。

        只因为标题不一致而不过时，*relax* 为真就先问要不要转成输出表继续（保存时不问，输出表不能登记）；
        *as_output* 为真时不问，直接按输出表提交。"""
        draft = self._benches[dialog].draft
        if draft is None:
            return False
        content = cast(TableData | str, table)
        dialog.set_busy(True)
        try:
            try:
                preview = draft.finish_table_edit(content, as_output=as_output)
            except PlotlibError:
                issue = draft.output_issue(content) if relax else None
                if issue is None or not dialog.confirm_output(title_issue_values(issue)):
                    raise
                preview = draft.finish_table_edit(content, as_output=True)
        except (PlotlibError, DesktopError) as exc:
            dialog.set_table_error(edit_table_error_values(exc))
            return False
        except Exception as exc:
            self._report_failure('error.editdataset_failed', exc)
            return False
        finally:
            dialog.set_busy(False)
        self._show_draft(dialog, preview)
        return True

    def _copy_table(self, dialog: EditDatasetDialog) -> None:
        """整表复制：窗口显示的数据源（草稿结果或已登记的数据集）写成完整 TSV 交给窗口，来源照内部编码。"""
        bench = self._benches[dialog]
        if bench.draft is not None:
            dataset = bench.draft.current
        else:
            entry = self._session.datasets.get(bench.dataset_id) if bench.dataset_id is not None else None
            if entry is None:
                return
            dataset = entry.dataset
        dialog.set_clipboard_text(to_table(dataset))

    def _save_edit(self, dialog: EditDatasetDialog) -> bool:
        """保存成子数据集（名字、来源说明跟界面语言；底数据集删了也能存），成功后关窗、设为当前。返回是否保存了。

        解锁时先收尾表格编辑（提交校验不过就不存）；保存失败时弹窗，原来解锁的重新解锁。
        输出表保存时自动转回数据集，标题对不上算保存失败。
        """
        draft = self._benches[dialog].draft
        if draft is None:
            return False
        unlocked = draft.locked
        if not self._commit_table(dialog, relax=False):
            return False
        dialog.set_busy(True)
        try:
            dataset_id = self._session.add_edited_dataset(
                draft.base_id, draft.base, draft.steps_to_save(),
                name=ui_text('editdataset.dataset_name', name=draft.base_name),
                description=ui_text('editdataset.source_description'))
        except Exception as exc:
            self._report_failure('error.editdataset_failed', exc)
            if unlocked:
                self._unlock(dialog)
            return False
        finally:
            dialog.set_busy(False)
        dialog.close_confirmed()
        self._make_current(dataset_id)
        self._report_success(ui_text('status.dataset_edited', name=self._session.entry(dataset_id).name))
        return True

    def _shown_table(self, dialog: EditDatasetDialog) -> tuple[DataSet, EditTableType] | None:
        """
        获取工作台当前整表的临时快照及声明的表类型，供只读导出和关闭保护比较。

        快照包含通过表格解析的未提交格编辑，保持草稿、编辑状态和历史。
        解析失败时交由工作表定位错误并返回 None；工作台已经清空时同样返回 None。
        """
        bench = self._benches[dialog]
        draft = bench.draft
        if draft is None:
            entry = self._session.datasets.get(bench.dataset_id) if bench.dataset_id is not None else None
            return None if entry is None else (entry.dataset, 'dataset')
        if not (draft.locked and dialog.table_changed()):
            return draft.current, draft.table_type
        content = dialog.table_value()
        if content is None:
            return None
        try:
            table = OutputTable.from_table(content) if isinstance(content, str) else OutputTable.from_table_data(content)
        except PlotlibError as exc:
            dialog.set_table_error(edit_table_error_values(exc))
            return None
        return table, draft.table_type

    def _open_export(self, dialog: EditDatasetDialog) -> None:
        """底栏「导出数据…」：导出窗口里现在的表，工作台留着。整表导出成功后记下，关窗时没再改就不问。"""
        shown = self._shown_table(dialog)
        if shown is None:
            return
        table, table_type = shown
        bench = self._benches[dialog]
        dataset_id = cast(int, bench.dataset_id)
        name = bench.draft.base_name if bench.draft is not None else self._dataset_label(dataset_id)

        def exported() -> None:
            bench.exported = table

        self._export_data(dialog, table, table_type, name, dataset_id, visible=dialog.visible_columns(),
                          exported=exported)

    def _close_edit(self, dialog: EditDatasetDialog) -> bool:
        """窗口要关，返回是否关了。没有草稿、或草稿和表格都没改动时直接关（解锁中先放弃空编辑）；有改动时由窗口问三选一：

        - 「继续编辑」：什么都不做；
        - 「不保存」：解锁中先放弃编辑，再关；
        - 「保存」：表格有改动时先提交表格编辑（校验不过留在窗口、报错交给表格），表格没改动时先放弃空编辑，
          然后保存，保存成功才关。提交后草稿其实没变（改了又改回去）时直接关。

        输出表不能登记，「保存」换成「导出…」：打开导出对话框，窗口留着；整表导出过、之后没再改时直接关，不问。
        """
        draft = self._benches[dialog].draft
        if draft is None:
            dialog.close_confirmed()
            return True
        output = draft.table_type == 'output'
        if self._is_unsaved(dialog):
            bring_up(dialog)                       # 退出程序时逐个问，先把这个窗口提到最前
            choice = dialog.confirm_close(not output, output)
            if choice == 'keep':
                return False
            if choice == 'export':
                self._open_export(dialog)
                return False
            if choice == 'save':
                if not self._commit_table(dialog, relax=False):
                    return False
                if draft.dirty:
                    return self._save_edit(dialog)
        if draft.locked:
            draft.cancel_table_edit()
        dialog.close_confirmed()
        return True

    def _is_unsaved(self, dialog: EditDatasetDialog) -> bool:
        """有没保存的改动：草稿或表格改过；输出表整表导出过、之后没再改的不算。"""
        draft = self._benches[dialog].draft
        if draft is None or not (draft.dirty or (draft.locked and dialog.table_changed())):
            return False
        return draft.table_type != 'output' or not self._is_exported(dialog)

    @property
    def unsaved(self) -> int:
        """有没保存的改动的工作台有几个。"""
        return sum(self._is_unsaved(dialog) for dialog in self._benches)

    def _is_exported(self, dialog: EditDatasetDialog) -> bool:
        """窗口里现在的表和最近一次整表导出的一样。按内容比，改了又改回去也算没改。"""
        exported = self._benches[dialog].exported
        if exported is None:
            return False
        shown = self._shown_table(dialog)
        return shown is not None and _same_table(shown[0], exported)

    def close_all(self) -> bool:
        """退出程序前按打开顺序关工作台窗口，有改动的逐个问；任一个选「继续编辑」「导出…」或保存失败就停下，返回能否退出。"""
        return all(self._close_edit(dialog) for dialog in list(self._benches) if dialog in self._benches)


def _same_table(first: DataSet, second: DataSet) -> bool:
    """写成文件是否一样：样品号、名字、标题和数值都相同，缺测算相同。"""
    return ((first.sample_idx, first.names, first.units) == (second.sample_idx, second.names, second.units)
            and np.array_equal(first.data, second.data, equal_nan=True))
