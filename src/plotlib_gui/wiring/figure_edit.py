"""批次编辑、单图编辑和独立 Plotly 页的接线。

按批次编号及真实图引用复用编辑窗口，向 Session 提交修改、撤销和恢复请求。
提交成功后的批次通知触发编辑窗口回填与已有图窗换图，跨域打开图窗的操作通过注入的回调执行。
"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import partial
from typing import Any, cast

from PySide6.QtCore import QEventLoop, QObject, Qt
from PySide6.QtWidgets import QApplication

from plotlib.errors import PlotlibError
from plotlib.plot_spec import FigureRef
from plotlib_gui.figure_windows import FigureWindows
from plotlib_gui.forms import bar_request, curve_request, figure_patch, figure_ref, figure_ref_values
from plotlib_gui.i18n import ui_text
from plotlib_gui.main_window import MainWindow
from plotlib_gui.panels.bar_plot_form import BarPlotForm
from plotlib_gui.panels.curve_plot_form import CurvePlotForm
from plotlib_gui.panels.edit_dialogs import BatchEditConflictDialog, FigurePageDialog
from plotlib_gui.panels.figure_edit import FigureEditDialog
from plotlib_gui.records import Batch, BatchProposal, FigureEditOutcome
from plotlib_gui.requests import PlotRequest
from plotlib_gui.session import Session
from plotlib_gui.view_types import (
    BarFormValues, BatchEditConflictValues, BatchEditSubmitValues, BatchEditTargetValues, CurveFormValues,
    EditIssueTarget, EditIssueValues, FigureEditSubmitValues, FigureEditTargetValues, FigureKey,
)
from plotlib_gui.views import (
    batch_edit_view, dataset_options, edit_issue_values, figure_edit_view, figure_title, WindowKey,
)
from .common import bring_up, edit_sections, page_mismatch, PlotForm, WiringPart


class FigureEditWiring(WiringPart):
    """
    批次编辑表单和单图编辑窗口。

    Parameters
    ----------
    figures : FigureWindows
        主窗口的图窗管理。
    show_figures : callable
        ``([(批次编号, 图键), …])``，按顺序打开图窗，「打开独立页」用。
    """

    def __init__(self, session: Session, window: MainWindow, parent: QObject, *, figures: FigureWindows,
                 show_figures: Callable[[list[WindowKey]], object]):
        super().__init__(session, window, parent)
        self._figures = figures
        self._show_figures = show_figures
        self._batch_editors: dict[int, PlotForm] = {}                           # 批次编号 → 批次编辑表单（每批一个）
        self._figure_editors: dict[tuple[int, FigureRef], FigureEditDialog] = {}   # (批次, 图) → 单图编辑窗口
        self._edited_page: int | str | None = None      # 正在做单图动作的图键：「全部页」刷新后停在这一页
        # 编辑入口共用同一目标解析。「全部页」先定位独立图键。
        window.result_tree.edit_batch_requested.connect(self._open_batch_editor)
        window.result_tree.edit_figure_requested.connect(self._open_figure_editor)
        window.result_tree.set_editing_enabled(True)
        figures.edit_requested.connect(lambda key: self._open_figure_editor(*key))
        figures.edit_section_requested.connect(self._edit_section)
        figures.open_page_requested.connect(lambda key: self._open_page(key[0]))

    def refresh(self, batch_id: int | None) -> None:
        """
        批次的图变了：开着的窗口原位换图和标题，图已不在的窗口关掉，「全部页」窗口标明累积合成是否过时；
        开着的编辑窗口按新版本回填，图或批次已不在的编辑窗口关掉。

        批次共用版本号。任一修改成功后，同批编辑窗口按新版本回填，未应用的草稿随回填重置。
        单图动作附带实际图键，用于恢复「全部页」的初始页。
        """
        batch = self._session.batches.get(batch_id) if batch_id is not None else None
        if batch_id is None:
            # 一次删了几批（通知不带编号）：关掉已不在的批次的编辑窗口，图窗由删除前的整批关窗处理
            for (owner, _ref), dialog in list(self._figure_editors.items()):
                if owner not in self._session.batches:
                    dialog.reject()
            for owner, form in list(self._batch_editors.items()):
                if owner not in self._session.batches:
                    form.reject()
            return
        if batch is not None:
            for key in self._figures.batch_keys(batch_id):
                if key[1] is None:
                    shown = batch.pages if batch.pages is not None else next(iter(batch.figures.values())).fig
                    self._figures.update(key, figure_title(batch, None), shown, initial_page=self._edited_page)
                    self._figures.set_page_mismatch(key, page_mismatch(batch))
                    self._figures.set_edit_sections(key, edit_sections(batch, shown))  # 翻页和单张可能互换
                elif key[1] in batch.figures:
                    self._figures.update(key, figure_title(batch, key[1]), batch.figures[key[1]].fig)
                else:
                    self._figures.close(key)
        for (owner, ref), dialog in list(self._figure_editors.items()):
            if owner != batch_id:
                continue
            try:
                view = figure_edit_view(self._session, batch_id, ref)
            except KeyError:
                dialog.reject()
                continue
            dialog.set_view(view)
        form = self._batch_editors.get(batch_id)
        if form is not None:
            if batch is None:
                form.reject()
            else:
                cast(Any, form).set_batch_view(batch_edit_view(self._session, batch_id))

    def refresh_entries(self, batch_id: int | None) -> None:
        """
        目录状态变了（*batch_id* 为 None 时可能是几批）：开着的图窗换标题，不重画；
        从目录删掉的图关掉图窗和单图编辑窗口。其他编辑窗口不动，草稿保留。
        """
        batches = self._session.batches
        for batch in (batches.values() if batch_id is None else [batches[batch_id]]):
            for key in self._figures.batch_keys(batch.id):
                if key[1] is not None and batch.entry(key[1]).removed:
                    self._figures.close(key)
                else:
                    self._figures.set_title(key, figure_title(batch, key[1]))
            for (owner, ref), dialog in list(self._figure_editors.items()):
                if owner == batch.id and ref in batch.entries and batch.entries[ref].removed:
                    dialog.reject()

    def refresh_datasets(self, _dataset_id: int | None) -> None:
        """数据集目录变了：批次编辑表单里的数据集换成现在的名字，草稿不动。"""
        options = {option['id']: option for option in dataset_options(self._session)}
        for batch_id, form in self._batch_editors.items():
            option = options.get(self._session.batches[batch_id].recipe.dataset_id)
            if option is not None:
                form.set_datasets([option])

    def _open_batch_editor(self, batch_id: int) -> None:
        """打开这批的批次编辑表单（曲线或柱状图表单的批次模式），已经开着就提到前面。"""
        if batch_id not in self._session.batches:
            return
        form = self._batch_editors.get(batch_id)
        if form is None:
            view = batch_edit_view(self._session, batch_id)
            if view['kind'] == 'bar':
                bar_form = BarPlotForm(self._window)
                bar_form.set_batch_view(view)
                form = bar_form
            else:
                curve_form = CurvePlotForm(self._window)
                curve_form.set_batch_view(view)
                form = curve_form
            form.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            form.apply_requested.connect(partial(self._apply_batch, form))
            form.undo_requested.connect(partial(self._batch_history, form, 'undo'))
            form.restore_requested.connect(partial(self._batch_history, form, 'restore'))
            form.finished.connect(lambda _result: self._batch_editors.pop(batch_id, None))
            self._batch_editors[batch_id] = form
        bring_up(form)

    def _apply_batch(self, form: PlotForm, values: BatchEditSubmitValues) -> None:
        """转换批次编辑表单并提交候选方案，由公共动作流程处理冲突确认。"""
        def propose() -> BatchProposal:
            match values:
                case {'kind': 'bar'}:
                    request: PlotRequest = bar_request(cast(BarFormValues, values['form']))
                case _:
                    request = curve_request(cast(CurveFormValues, values['form']))
            return self._session.propose_batch(values['batch_id'], values['revision'], request)
        self._run_batch_action(form, values['batch_id'], propose)

    def _batch_history(self, form: PlotForm, which: str, target: BatchEditTargetValues) -> None:
        """按目标批次版本发起设置撤销或恢复。"""
        session = self._session
        action = session.propose_batch_undo if which == 'undo' else session.propose_batch_restore
        self._run_batch_action(form, target['batch_id'], lambda: action(target['batch_id'], target['revision']))

    def _run_batch_action(self, form: PlotForm, batch_id: int, propose: Callable[[], BatchProposal]) -> None:
        """
        预检一次批次修改；会跳过单图修改时弹确认框，继续则提交同一个候选，取消则放弃候选。
        失败（转换、库、版本过期）报「编辑失败」，表单草稿保留。
        """
        try:
            with self._busy():
                proposal = propose()
        except Exception as exc:
            self._report_failure('error.edit_failed', exc)
            return
        confirmation = proposal.confirmation
        if confirmation is not None:
            batch = self._session.batches[batch_id]
            conflict: BatchEditConflictValues = {'confirmation': confirmation,
                                                 'issues': [edit_issue_values(issue) for issue in proposal.issues]}
            dialog = BatchEditConflictDialog(conflict, form,
                                             titles={key: figure_title(batch, key) for key in batch.figures})
            try:
                accepted = bool(dialog.exec())
            finally:
                dialog.deleteLater()
            if not accepted:
                self._session.cancel_batch(confirmation)
                return
            try:
                with self._busy():
                    self._session.commit_batch(confirmation)
            except Exception as exc:
                self._report_failure('error.edit_failed', exc)
                return
        self._report_success(ui_text('status.batch_edited', id=batch_id))

    def _open_figure_editor(self, batch_id: int, key: FigureKey) -> FigureEditDialog | None:
        """
        打开一张图的单图编辑窗口，同一张图已经开着就提到前面，返回这个窗口。
        ``key`` 为 None（Plotly 的「全部页」）时先选页；只有一张图时就是它。批次不在或取消选页时返回 None。
        """
        batch = self._session.batches.get(batch_id)
        if batch is None:
            return None
        if key is None:
            key = self._choose_page(batch, for_edit=True)
            if key is None:
                return None
        ref = batch.ref(key)
        dialog = self._figure_editors.get((batch_id, ref))
        if dialog is None:
            dialog = FigureEditDialog(figure_edit_view(self._session, batch_id, ref), self._window)
            dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            dialog.apply_requested.connect(partial(self._apply_figure, dialog))
            dialog.undo_requested.connect(partial(self._figure_history, dialog, 'undo'))
            dialog.restore_requested.connect(partial(self._figure_history, dialog, 'restore'))
            dialog.finished.connect(lambda _result: self._figure_editors.pop((batch_id, ref), None))
            self._figure_editors[(batch_id, ref)] = dialog
        bring_up(dialog)
        return dialog

    def _edit_section(self, key: WindowKey, section: str) -> None:
        """图窗右键「定位编辑」：打开或提起这张图的单图编辑窗口，再切到那一类（已开着的窗口草稿保留）。"""
        dialog = self._open_figure_editor(*key)
        if dialog is not None:
            dialog.select_section(section)

    def _apply_figure(self, dialog: FigureEditDialog, values: FigureEditSubmitValues) -> None:
        """将表单修改转为单图补丁，按真实图引用和批次版本提交。"""
        batch = self._session.batches.get(values['batch_id'])
        request = batch.recipe.request if batch is not None else None
        kinds = {layer.id: layer.kind for layer in getattr(request, 'layers', ()) if layer.id is not None}
        ref = figure_ref(values['ref'])
        self._run_figure_action(dialog, values['batch_id'], ref, lambda: self._session.edit_figure(
            values['batch_id'], values['revision'], ref, figure_patch(values['patch'], kinds)))

    def _figure_history(self, dialog: FigureEditDialog, which: str, target: FigureEditTargetValues) -> None:
        """撤销或恢复目标单图的修改，沿用版本校验和图窗刷新流程。"""
        ref = figure_ref(target['ref'])
        action = self._session.undo_figure if which == 'undo' else self._session.restore_figure
        self._run_figure_action(dialog, target['batch_id'], ref,
                                lambda: action(target['batch_id'], target['revision'], ref))

    def _run_figure_action(self, dialog: FigureEditDialog, batch_id: int, ref: FigureRef,
                           act: Callable[[], FigureEditOutcome]) -> None:
        """
        执行一次单图动作。库指出了目标和字段的报错交给编辑窗口定位（草稿保留），其余失败报「编辑失败」。
        成功后图窗和编辑窗口由 ``refresh`` 跟着 Session 的通知刷新，「全部页」停在这张图的那一页。
        """
        self._edited_page = ref.key
        try:
            with self._busy():
                act()
        except PlotlibError as exc:
            issue = _edit_issue(ref, exc)
            if issue is None:
                self._report_failure('error.edit_failed', exc)
            else:
                dialog.show_issue(issue)
            return
        except Exception as exc:
            self._report_failure('error.edit_failed', exc)
            return
        finally:
            self._edited_page = None
        title = figure_title(self._session.batches[batch_id], ref.key)
        self._report_success(ui_text('status.figure_edited', figure=title))

    def _open_page(self, batch_id: int) -> None:
        """「全部页」的累积画面过时时，选一页打开它的独立窗口。"""
        batch = self._session.batches.get(batch_id)
        if batch is None:
            return
        key = self._choose_page(batch, for_edit=False)
        if key is not None:
            self._show_figures([(batch_id, key)])

    def _choose_page(self, batch: Batch, *, for_edit: bool) -> int | str | None:
        """按实际页序选一页，返回真实图键；只有一张图时直接是它，取消时返回 None。"""
        keys = list(batch.figures)
        if len(keys) == 1:
            return keys[0]
        dialog = FigurePageDialog([(key, figure_title(batch, key)) for key in keys], self._window, for_edit=for_edit)
        try:
            return dialog.selected_key() if dialog.exec() else None
        finally:
            dialog.deleteLater()

    @contextmanager
    def _busy(self) -> Iterator[None]:
        """耗时动作期间显示忙碌提示和等待光标，先让它们画出来（同绘图）。"""
        status = self._window.status_strip
        status.set_busy(True)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
            yield
        finally:
            QApplication.restoreOverrideCursor()
            status.set_busy(False)


def _edit_issue(ref: FigureRef, error: PlotlibError) -> EditIssueValues | None:
    """库指出了目标和字段的报错（``figure_editor.*`` 的校验）→ 编辑窗口定位用的值；没有目标的报错返回 None。"""
    target = error.values.get('target')
    if not isinstance(target, tuple):
        return None
    field = error.values.get('field')
    return {'ref': figure_ref_values(ref), 'target': cast(EditIssueTarget, target),
            'fields': [field] if isinstance(field, str) and field else [], 'code': error.key,
            'values': dict(error.values)}
