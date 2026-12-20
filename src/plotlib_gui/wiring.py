"""连接 Qt 面板、会话动作和绘图窗口。

面板操作经接线转成会话动作，状态变化再转换为面板可读的显示数据。

动作失败需报告业务操作的结果。面板在刷新时出错，仍可从错误详情查看原因。
窗体忙碌、当前选择和临时对话框由界面管理。
"""

import copy
import sys
import traceback
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from functools import partial
from types import TracebackType
from typing import Any, Literal, cast

import shiboken6
from PySide6.QtCore import QEvent, QEventLoop, QObject, Qt, Signal
from PySide6.QtWidgets import QApplication, QDialog

from plotlib_gui.errors import DesktopError, DesktopKeyError
from plotlib_gui.figure_windows import WINDOW_LIMIT, FigureWindows
from plotlib.backends.plotly_backend import PlotlyPages
from plotlib.dataset import DataSet
from plotlib.editdataset import TableData, to_table
from plotlib.errors import PlotlibError
from plotlib.figure_editor import BarOrigin, CurveOrigin
from plotlib.group import GroupBuilder
from plotlib.plot_spec import CurveKind, FigureRef
from plotlib_prep import CollectConfig, collect, list_files, write_table
from plotlib_gui.editdataset import DatasetDraft
from plotlib_gui.errors import DesktopError
from plotlib_gui.forms import (bar_request, bar_values, compute_request, curve_request, curve_values, edit_step,
                               figure_patch, figure_ref, figure_ref_values, initial_bar_values, initial_curve_values)
from plotlib_gui.i18n import ui_count, ui_text
from plotlib_gui.main_window import MainWindow
from plotlib_gui.panels.bar_plot_form import BarPlotForm
from plotlib_gui.panels.collect import CollectWizard
from plotlib_gui.panels.compute import ComputeDialog
from plotlib_gui.panels.curve_plot_form import CurvePlotForm
from plotlib_gui.panels.data_views import CellReader
from plotlib_gui.panels.edit_dialogs import BatchEditConflictDialog, FigurePageDialog
from plotlib_gui.panels.editdataset import EditDatasetDialog
from plotlib_gui.panels.figure_edit import FigureEditDialog
from plotlib_gui.panels.feedback import ErrorDialog
from plotlib_gui.panels.onset import OnsetDialog
from plotlib_gui.panels.reorder import GroupWorkbenchDialog, ReorderDialog
from plotlib_gui.records import Batch, BatchProposal, EditPreview, FigureEditOutcome
from plotlib_gui.requests import FormulaRowsStep, FormulaStep, PlotRequest
from plotlib_gui.session import Session, Topic
from plotlib_gui.view_types import (BarFormValues, BatchEditConflictValues, BatchEditSubmitValues,
                                    BatchEditTargetValues, CollectValues, ComputeFormValues, CurveFormValues,
                                    EditFormValues, EditIssueTarget, EditIssueValues, FigureEditSubmitValues,
                                    FigureEditTargetValues,
                                    FigureKey, GroupConfigValues, PageMismatchValues, PreviewColumnItem)
from plotlib_gui.views import (
    batch_edit_view, channel_items, compute_channel_items, compute_operation_items, compute_preview_values,
    dataset_items, dataset_options, edit_draft_state, edit_issue_values, edit_operation_items, edit_result_values,
    edit_table_error_values, figure_edit_view, figure_titles, formula_check_values,
    formula_rows_check_values, group_planner, group_scheme_items, onset_diagnosis_error_values, onset_diagnosis_values,
    point_source_items, preview_column_items, result_items, sample_items, workbench_table_values,
    WindowKey,
)

type PlotForm = CurvePlotForm | BarPlotForm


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
    """

    dataset_id: int | None = None
    draft: DatasetDraft | None = None
    processing: bool = False

_DATASET_ACTIONS = ('data_preview', 'compute_data', 'compute_formula',     # 要先选中一个数据集
                    'compute_normalize', 'compute_smooth', 'onset', 'edit_dataset')
_PLOT_ACTIONS = ('plot_line', 'plot_scatter', 'plot_bar')   # 有数据集就能打开（表单里再选）
# 图窗右键「定位编辑」可直达的大类（单图编辑窗口的页签），按图的种类给；翻页结果要先选页，不给
_CURVE_SECTIONS = ('page', 'axes', 'appearance', 'members', 'curves')
_BAR_SECTIONS = ('page', 'axes', 'appearance', 'bars')


class SessionBridge(QObject):
    """Session 名册上的唯一听众：把 ``listener(话题, 编号)`` 转发成对应话题的 Qt 信号。

    面板的刷新函数 ``connect`` 这些信号，于是「某个槽出错不影响其他槽」「接收者销毁后自动断开」都交给 Qt。
    Session 没有退订：桥要和 Session 活得一样久（程序里两者都活到退出）。
    """

    datasets_changed = Signal(object)   # 数据集编号
    groups_changed = Signal(object)     # 数据集编号
    batches_changed = Signal(object)    # 批次编号
    request_changed = Signal(object)    # 总是 None

    def __init__(self, session: Session, parent: QObject | None = None):
        super().__init__(parent)
        self._signals = {
            'datasets': self.datasets_changed,
            'groups': self.groups_changed,
            'batches': self.batches_changed,
            'request': self.request_changed,
        }
        session.subscribe(self._relay)

    def _relay(self, topic: Topic, item_id: int | None) -> None:
        self._signals[topic].emit(item_id)


class Wiring(QObject):
    """把一个主窗口接到一个 Session 上。挂在主窗口下，随窗口一起销毁，连到它的信号也随之断开。

    Examples
    --------
    >>> session = Session()
    >>> window = MainWindow()
    >>> Wiring(session, window)
    """

    def __init__(self, session: Session, window: MainWindow):
        super().__init__(window)
        self._session = session
        self._window = window
        self._plot_forms: dict[type[PlotForm], PlotForm] = {}   # 每种表单最多开一个
        self._workbench: GroupWorkbenchDialog | None = None    # 唯一的编组工作台
        self._workbench_id: int | None = None                  # 它绑定的数据集
        self._workbench_scheme: str | None = None              # 它绑定的分组方案；开着时为 None 表示首次保存才建方案
        self._workbench_base: dict[str, dict] = {}             # 工作台载入时这套方案的分组配置，保存时交给 Session 核对
        self._reorder_dialogs: dict[ReorderDialog, int] = {}        # 开着的重排窗口 → 父数据集（同一数据集可开多个）
        # 开着的计算窗口和起始点专页 → 父数据集（同一数据集可开多个）
        self._compute_dialogs: dict[ComputeDialog | OnsetDialog, int] = {}
        # 开着的数据集工作台 → 显示的数据集、草稿和处理区（见「数据集工作台」一节）；草稿只在保存时写进 Session
        self._benches: dict[EditDatasetDialog, _Bench] = {}
        self._plotting = False      # 正在绘图（防重入，见 _plot）
        self._figures = FigureWindows(window.mdi_area, parent=self)
        self._batch_editors: dict[int, PlotForm] = {}                           # 批次编号 → 批次编辑表单（每批一个）
        self._figure_editors: dict[tuple[int, FigureRef], FigureEditDialog] = {}   # (批次, 图) → 单图编辑窗口
        self._edited_page: int | str | None = None      # 正在做单图动作的图键：「全部页」刷新后停在这一页

        # 读方向：Session 的通知 → 面板。每个面板一个槽，一个面板刷新出错不耽误其他面板
        bridge = SessionBridge(session, self)
        bridge.datasets_changed.connect(self._refresh_dataset_list)
        bridge.datasets_changed.connect(self._refresh_form_datasets)
        bridge.datasets_changed.connect(self._refresh_benches)     # 干净的工作台跟着目录刷新
        bridge.groups_changed.connect(self._refresh_group_list)
        bridge.groups_changed.connect(self._refresh_form_groups)
        bridge.datasets_changed.connect(self._refresh_results)     # 批次标题里有数据集名称，改名后要跟着变
        bridge.batches_changed.connect(self._refresh_results)
        bridge.batches_changed.connect(self._refresh_batch_edits)   # 编辑后：图窗原位换图，开着的编辑窗口按新版本回填
        self._figures.changed.connect(self._refresh_window_states)  # 窗口开、关、隐藏、激活只改目录里的状态

        # 改方向：面板的信号 → Session 的动作
        window.open_data_requested.connect(self._load)
        window.dataset_list.current_changed.connect(self._show_dataset)
        # 目录的双击和右键菜单带着那一行的编号，只按这个编号做；菜单栏和顶栏的入口按目录的当前选择
        window.dataset_list.preview_requested.connect(self._open_view)
        window.dataset_list.delete_requested.connect(self._delete_dataset)
        window.dataset_list.delete_many_requested.connect(self._delete_datasets)
        window.dataset_list.reorder_requested.connect(self._open_reorder)
        window.dataset_list.compute_requested.connect(self._open_compute)
        # 「样品」文件夹的动作：参数是所属数据集和按目录顺序去重的样品号
        window.dataset_list.samples_preview_requested.connect(self._preview_samples)
        window.dataset_list.samples_group_requested.connect(self._group_samples)
        window.dataset_list.samples_derive_requested.connect(self._derive_samples)
        window.dataset_list.samples_compute_requested.connect(self._open_compute)
        window.collect_requested.connect(self._open_collect)
        window.data_preview_requested.connect(lambda: self._open_view(window.dataset_list.current_id()))
        window.compute_requested.connect(self._open_current_compute)            # 「分析」菜单：载荷是页签
        window.compute_operation_requested.connect(                             # 快捷栏：载荷是计算登记名
            lambda name: self._open_current_compute('operation', name))
        window.onset_requested.connect(self._open_current_onset)               # 「分析」菜单：起始点专页
        window.edit_dataset_requested.connect(self._open_current_edit)          # 「数据」菜单：数据集处理
        window.dataset_list.edit_dataset_requested.connect(self._open_edit)
        window.installEventFilter(self)         # 退出程序前先问有改动的处理窗口，见 eventFilter
        groups = window.group_list      # 两级目录「方案 → 组」：组动作都带方案名
        groups.add_scheme_requested.connect(self._add_scheme)
        groups.copy_scheme_requested.connect(self._copy_scheme)
        groups.rename_scheme_requested.connect(self._rename_scheme)
        groups.delete_schemes_requested.connect(self._delete_schemes)
        groups.edit_scheme_requested.connect(self._edit_scheme)
        groups.new_group_in_scheme_requested.connect(self._open_workbench)
        groups.edit_group_in_scheme_requested.connect(self._open_workbench)
        groups.scheme_group_values_requested.connect(self._open_group_values)
        groups.delete_scheme_groups_requested.connect(self._delete_groups)
        window.plot_form_requested.connect(self._open_plot_form)
        window.result_tree.open_requested.connect(self._open_figure)
        window.result_tree.open_many_requested.connect(self._open_figures)
        window.result_tree.hide_requested.connect(lambda batch_id, key: self._figures.hide((batch_id, key)))
        window.result_tree.hide_many_requested.connect(self._figures.hide_many)
        window.result_tree.close_many_requested.connect(self._figures.close_many)
        window.result_tree.delete_batch_requested.connect(self._delete_batch)
        window.result_tree.delete_batches_requested.connect(self._delete_batches)
        # 编辑入口共用同一目标解析。「全部页」先定位独立图键。
        window.result_tree.edit_batch_requested.connect(self._open_batch_editor)
        window.result_tree.edit_figure_requested.connect(self._open_figure_editor)
        window.result_tree.set_editing_enabled(True)
        self._figures.edit_requested.connect(lambda key: self._open_figure_editor(*key))
        self._figures.edit_section_requested.connect(self._edit_section)
        self._figures.open_page_requested.connect(lambda key: self._open_page(key[0]))

        # Session 可能已经有内容（以后打开工程），先整体刷新一次
        self._refresh_dataset_list(None)
        self._refresh_results(None)

    # ------------------------------------------------------------------
    # 读方向：按话题刷新面板
    # ------------------------------------------------------------------

    def _refresh_dataset_list(self, _dataset_id: int | None) -> None:
        """更新数据集目录、关联窗口及当前选中的分组页和菜单。"""
        window = self._window
        window.dataset_list.set_datasets(dataset_items(self._session))
        # 父数据集存在时，保留同一编号的草稿并更新来源名称。
        for dialog, dataset_id in list(self._reorder_dialogs.items()):
            entry = self._session.datasets.get(dataset_id)
            if entry is None:
                dialog.reject()
            else:
                dialog.set_dataset(dataset_id, entry.name)
        # 计算窗口：父数据集没了就关掉；还在就只换来源名（数据集的内容不会变，草稿和预览照旧有效），
        # 裁行偏移的点结果候选跟着目录更新（新算出、改名、删掉的点结果）
        for compute_dialog, dataset_id in list(self._compute_dialogs.items()):
            if dataset_id in self._session.datasets:
                compute_dialog.set_dataset_name(self._dataset_label(dataset_id))
                if isinstance(compute_dialog, ComputeDialog):
                    compute_dialog.set_point_sources(point_source_items(self._session, dataset_id))
            else:
                compute_dialog.reject()
        # 编组工作台同理：改名只换标题、草稿不动；绑定的数据集没了就先清空失效的草稿再关窗（不再询问）
        if self._workbench is not None and self._workbench_id is not None:
            if self._workbench_id in self._session.datasets:
                self._workbench.set_dataset(self._workbench_id, self._dataset_label(self._workbench_id))
            else:
                self._close_workbench()
        self._show_dataset(window.dataset_list.current_id())
        for name in _PLOT_ACTIONS:
            window.set_action_enabled(name, bool(self._session.datasets))

    def _refresh_form_datasets(self, _dataset_id: int | None) -> None:
        options = dataset_options(self._session)
        for form in self._plot_forms.values():
            form.set_datasets(options)

    def _refresh_group_list(self, dataset_id: int | None) -> None:
        # 工作台绑定的方案被删了就关窗（还没建方案的草稿不算）；没有改动时跟着别处的修改重读，有改动时不动草稿，保存时由底稿拦下
        entry = self._session.datasets.get(dataset_id) if dataset_id is not None else None
        if self._workbench is not None and entry is not None and dataset_id == self._workbench_id:
            if self._workbench_scheme is not None and self._workbench_scheme not in entry.schemes:
                self._close_workbench()
            elif not self._workbench.has_changes():
                self._load_workbench_groups()
        if dataset_id == self._window.dataset_list.current_id():
            self._show_dataset(dataset_id)

    def _refresh_form_groups(self, dataset_id: int | None) -> None:
        if dataset_id not in self._session.datasets:
            return
        schemes = group_scheme_items(self._session, dataset_id)
        for form in self._plot_forms.values():
            if form.values()['dataset'] == dataset_id:
                form.set_group_schemes(schemes)

    def _refresh_results(self, _batch_id: int | None = None) -> None:
        figures = self._figures
        self._window.result_tree.set_results(result_items(self._session, figures.states(), figures.active()))

    def _refresh_window_states(self) -> None:
        """仅更新图窗状态，保留目录的选中项和折叠状态。

        批次和标题发生变化时，由 ``_refresh_results`` 刷新整棵结果树。
        """
        self._window.result_tree.set_window_states(self._figures.states(), self._figures.active())

    def _show_dataset(self, dataset_id: int | None) -> None:
        """目录里的当前数据集变了（或它的内容变了）：分组页、菜单、状态栏跟着它。"""
        window = self._window
        entry = self._session.datasets.get(dataset_id) if dataset_id is not None else None
        if entry is None:
            window.group_list.set_schemes(None, [])
            window.status_strip.set_summary(ui_text('status.no_dataset'))
        else:
            window.group_list.set_schemes(entry.id, group_scheme_items(self._session, entry.id))
            dataset = entry.dataset
            window.group_list.set_samples(sample_items(dataset))      # 组摘要用实际编号查找样品名。
            window.status_strip.set_summary(ui_count('status.dataset_summary', dataset.num_samples,
                                                     name=entry.name, channels=len(set(dataset.channel_idx))))
        for name in _DATASET_ACTIONS:
            window.set_action_enabled(name, entry is not None)

    # ------------------------------------------------------------------
    # 改方向：数据集
    # ------------------------------------------------------------------

    def _load(self, path: str, columns_per_sample: int) -> None:
        try:
            dataset_id = self._session.load(path, columns_per_sample)
        except Exception as exc:    # 读文件可能报各种错（找不到、格式、列数），都算导入失败
            self._report_failure('error.import_failed', exc)
            return
        self._make_current(dataset_id)
        self._report_success(ui_text('status.imported', name=self._session.entry(dataset_id).name))

    def _make_current(self, dataset_id: int) -> None:
        """新登记的数据集设为当前；set_current 不发信号，所以手动刷新跟着当前数据集走的部分。"""
        self._window.dataset_list.set_current(dataset_id)
        self._show_dataset(dataset_id)

    def _delete_dataset(self, dataset_id: int) -> None:
        """删除数据集（目录右键菜单，前端已确认过）。还被批次引用时 Session 拒绝，报错里带批次编号。

        目录、分组页、表单下拉、数值预览、结果目录都靠「数据集变了」的通知刷新，这里不另外处理。
        """
        entry = self._session.datasets.get(dataset_id)
        name = entry.name if entry is not None else str(dataset_id)     # 删之前记下名称，删后就读不到了
        try:
            self._session.delete_dataset(dataset_id)
        except Exception as exc:
            self._report_failure('error.delete_failed', exc)
            return
        self._report_success(ui_text('status.dataset_deleted', name=name))

    def _delete_datasets(self, dataset_ids: list[int]) -> None:
        """一次删除目录里多选的数据集（前端已确认过）。有一个还被批次引用，Session 就整次拒绝，报错列出冲突。"""
        try:
            self._session.delete_datasets(dataset_ids)
        except Exception as exc:
            self._report_failure('error.delete_failed', exc)
            return
        self._report_success(ui_count('status.datasets_deleted', len(set(dataset_ids))))

    # ------------------------------------------------------------------
    # 改方向：分组
    # ------------------------------------------------------------------

    def _edit_scheme(self, dataset_id: int, scheme: str) -> None:
        """「编辑方案」：打开这套方案，选中第一组；空方案停在新建组。"""
        entry = self._session.datasets.get(dataset_id)
        if entry is not None and scheme in entry.schemes:
            self._open_workbench(dataset_id, scheme, next(iter(entry.schemes[scheme].names), None))

    def _open_workbench(self, dataset_id: int, scheme: str | None, name: str | None = None) -> None:
        """打开或复用编组工作台，按数据集及方案绑定草稿。

        *name* 指定要定位的组，``None`` 进入新建分组。*scheme* 为 ``None`` 时以空配置作为底稿，首次成功保存才建方案。

        同一数据集和方案只定位目标组并保留整份草稿。切换绑定时，若用户选择继续编辑，工作台保留原绑定和草稿。
        """
        entry = self._session.datasets.get(dataset_id)
        if entry is None or (scheme is not None and scheme not in entry.schemes):     # 目录过期：数据集或方案没了
            return
        workbench = self._workbench
        if workbench is None:
            workbench = GroupWorkbenchDialog(self._window)
            workbench.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            workbench.save_scheme_requested.connect(self._save_scheme)
            workbench.finished.connect(self._forget_workbench)
            self._workbench = workbench
        if (dataset_id, scheme) != (self._workbench_id, self._workbench_scheme):
            if not workbench.confirm_discard():
                _bring_up(workbench)
                return
            if dataset_id != self._workbench_id:
                dataset = entry.dataset
                workbench.set_dataset(dataset_id, self._dataset_label(dataset_id))
                workbench.set_samples(sample_items(dataset))
                workbench.set_natural_order(GroupBuilder(dataset).natural_order())
                workbench.set_group_planner(group_planner(dataset))     # 工作台调用时传草稿里的组名
                workbench.set_preview_source(*_preview_source(dataset))
            workbench.set_scheme(scheme)        # 先绑数据集再绑方案：换数据集时工作台会清掉旧绑定
            self._workbench_id, self._workbench_scheme = dataset_id, scheme
            self._load_workbench_groups()
        workbench.select_group(name)
        _bring_up(workbench)

    def _load_workbench_groups(self) -> None:
        """载入所绑定方案的有序配置，并保存底稿供下一次保存校验。"""
        if self._workbench is None or self._workbench_id is None:
            return
        scheme = self._workbench_scheme
        schemes = self._session.entry(self._workbench_id).schemes
        self._workbench_base = schemes[scheme].to_config() if scheme is not None else {}
        self._workbench.set_groups(cast(GroupConfigValues, copy.deepcopy(self._workbench_base)))

    def _close_workbench(self) -> None:
        """绑定的数据集或方案没了：先清空失效的草稿再关窗，不再询问。"""
        if self._workbench is not None:
            self._workbench.set_dataset(None, "")
            self._workbench.reject()

    def _forget_workbench(self, _result: int = 0) -> None:
        self._workbench = None
        self._workbench_id = None
        self._workbench_scheme = None
        self._workbench_base = {}

    def _save_scheme(self, dataset_id: int, scheme: str | None, config: object) -> None:
        """一次保存工作台提交的完整配置。

        方案名为 ``None`` 时，在同一次会话操作中创建方案并写入分组。成功后工作台回读已保存的配置，
        保留仍存在的选中组，新方案也会在目录中定位。校验失败时保留草稿和底稿供用户修正。
        """
        groups = dict(cast(GroupConfigValues, config))
        try:
            if scheme is None:
                saved = self._session.add_scheme(dataset_id, config=groups, scheme_name=_scheme_name)
            else:
                self._session.replace_groups(dataset_id, groups, base=self._workbench_base, scheme=scheme)
                saved = scheme
        except Exception as exc:
            self._report_failure('error.group_failed', exc)
            return
        # Session 先发了分组通知，那时草稿还算有改动、没有重读；这里按保存结果回读并更新底稿
        if self._workbench is not None and (dataset_id, scheme) == (self._workbench_id, self._workbench_scheme):
            self._workbench_scheme = saved
            self._workbench.set_scheme(saved)
            self._load_workbench_groups()
        if scheme is None:
            self._select_scheme(dataset_id, saved)
        self._report_success(ui_text('status.groups_saved', dataset=self._dataset_label(dataset_id)))

    def _add_scheme(self, dataset_id: int) -> None:
        """新建一套空方案，目录定位到它。"""
        try:
            name = self._session.add_scheme(dataset_id, scheme_name=_scheme_name)
        except Exception as exc:
            self._report_failure('error.group_failed', exc)
            return
        self._select_scheme(dataset_id, name)
        self._report_success(ui_text('status.scheme_added', name=name))

    def _copy_scheme(self, dataset_id: int, source: str) -> None:
        """复制一套方案，目录定位到复制出的新方案。"""
        try:
            name = self._session.add_scheme(dataset_id, copy_from=source, scheme_name=_scheme_name)
        except Exception as exc:
            self._report_failure('error.group_failed', exc)
            return
        self._select_scheme(dataset_id, name)
        self._report_success(ui_text('status.scheme_copied', source=source, name=name))

    def _rename_scheme(self, dataset_id: int, old: str, new: str) -> None:
        """给方案改名，目录定位到新名字；工作台绑着这套方案时跟着用新名，草稿保留。"""
        name = new.strip()      # 和 Session 的规则一致：去掉首尾空白
        follow = self._workbench is not None and (self._workbench_id, self._workbench_scheme) == (dataset_id, old)
        if follow:      # Session 提交后先发通知，绑定要先换成新名，免得被当成方案删掉而关窗
            self._workbench_scheme = name
        try:
            self._session.rename_scheme(dataset_id, old, new)
        except Exception as exc:
            if follow:
                self._workbench_scheme = old
            self._report_failure('error.group_failed', exc)
            return
        if follow and self._workbench is not None:
            self._workbench.set_scheme(name)
        self._select_scheme(dataset_id, name)
        self._report_success(ui_text('status.scheme_renamed', old=old, name=name))

    def _delete_schemes(self, dataset_id: int, names: list[str]) -> None:
        """一次删除几套方案（前端已确认过）。工作台绑着被删的方案时由分组通知关窗。"""
        try:
            self._session.delete_schemes(dataset_id, names)
        except Exception as exc:
            self._report_failure('error.group_failed', exc)
            return
        self._report_success(ui_count('status.schemes_deleted', len(set(names))))

    def _select_scheme(self, dataset_id: int, name: str) -> None:
        """组目录正显示这个数据集时，定位到方案 *name*。"""
        if dataset_id == self._window.dataset_list.current_id():
            self._window.group_list.select_scheme(name)

    def _open_group_values(self, dataset_id: int, scheme: str, names: list[str]) -> None:
        """按一套方案里一组或几组的样品打开数据预览，通道全选；几组时按组序、组内顺序合并，重复的样品只算一次。"""
        entry = self._session.datasets.get(dataset_id)
        groups = entry.schemes.get(scheme) if entry is not None else None
        if groups is None:
            return
        samples = dict.fromkeys(sample for name in names for sample in groups.sample_ids(name))
        self._preview_samples(dataset_id, list(samples))

    def _preview_samples(self, dataset_id: int, samples: list[int]) -> None:
        """打开数据集 *dataset_id* 的只读工作台，预选这些样品，通道全选。"""
        self._open_view(dataset_id, samples)

    def _group_samples(self, dataset_id: int, samples: list[int]) -> None:
        """打开编组工作台并按目录传来的实际样品号预勾选。

        优先使用该数据集在组页中选中的方案，其次使用第一套方案。尚无方案时打开待保存草稿。
        """
        entry = self._session.datasets.get(dataset_id)
        if entry is None:
            return
        window = self._window
        scheme = window.group_list.current_scheme() if dataset_id == window.dataset_list.current_id() else None
        if scheme is None:
            scheme = next(iter(entry.schemes), None)
        self._open_workbench(dataset_id, scheme)
        # 换方案时用户可能选了「继续编辑」，工作台没换过来就不动它的勾选
        if self._workbench is not None and (self._workbench_id, self._workbench_scheme) == (dataset_id, scheme):
            self._workbench.preselect_samples(samples)

    def _dataset_label(self, dataset_id: int) -> str:
        """窗口标题里用的数据集名，同名时带上来源区分（同绘图表单的下拉）。"""
        return next(option["name"] for option in dataset_options(self._session) if option["id"] == dataset_id)

    def _delete_groups(self, dataset_id: int, scheme: str, names: list[str]) -> None:
        """一次删除一套方案里的一组或几组（前端已确认过），只通知一次。"""
        try:
            self._session.delete_groups(dataset_id, names, scheme=scheme)
        except Exception as exc:
            self._report_failure('error.group_failed', exc)
            return
        self._report_success(ui_count('status.groups_deleted', len(set(names))))

    # ------------------------------------------------------------------
    # 改方向：预处理（重排、收集）
    # 两个对话框发出请求后保持打开；动作成功才由这里 accept()，失败时窗口和草稿留着，用户原位改了再提交
    # ------------------------------------------------------------------

    def _open_reorder(self, dataset_id: int) -> ReorderDialog:
        """打开重排对话框，绑定父数据集，返回这个对话框。

        自然顺序、编组函数和数值预览都按打开时的父数据集准备好交给对话框，面板不直接调库。
        """
        entry = self._session.entry(dataset_id)
        dataset = entry.dataset
        dialog = ReorderDialog(self._window)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.set_dataset(dataset_id, entry.name)
        dialog.set_samples(sample_items(dataset))
        dialog.set_natural_order(GroupBuilder(dataset).natural_order())
        dialog.set_group_planner(group_planner(dataset))
        dialog.set_preview_source(*_preview_source(dataset))
        dialog.submit_requested.connect(partial(self._reorder, dialog))
        dialog.finished.connect(lambda _result: self._reorder_dialogs.pop(dialog, None))
        self._reorder_dialogs[dialog] = dataset_id
        _bring_up(dialog)
        return dialog

    def _derive_samples(self, dataset_id: int, samples: list[int]) -> None:
        """用目录里选中的样品新建子数据集：打开重排对话框，所选样品按顺序排前并勾上。"""
        if dataset_id in self._session.datasets:
            self._open_reorder(dataset_id).preselect_samples(samples)

    def _reorder(self, dialog: ReorderDialog, parent_id: int, samples: list[int], groups: GroupConfigValues) -> None:
        """登记派生数据集（连同分组，一个动作），成功后关掉对话框、新数据集设为当前。"""
        try:
            parent = self._session.entry(parent_id)
            dataset_id = self._session.derive_dataset(
                parent_id, samples, groups,
                name=ui_text('derive.dataset_name', name=parent.name),
                description=ui_text('derive.source_description'),
                scheme_name=_scheme_name,
            )
        except Exception as exc:
            self._report_failure('error.reorder_failed', exc)
            return
        dialog.accept()
        self._make_current(dataset_id)
        self._report_success(ui_text('status.reordered', name=self._session.entry(dataset_id).name))

    # ------------------------------------------------------------------
    # 计算请求来自窗口草稿。成功登记子数据集后才关闭窗口，试算只回填预览。
    # ------------------------------------------------------------------

    def _open_current_compute(self, mode: Literal['operation', 'formula'], operation: str | None = None) -> None:
        """「分析」菜单和快捷栏的入口：按目录当前选中的数据集、全部样品打开计算窗口；没有选中时不打开。"""
        dataset_id = self._window.dataset_list.current_id()
        if dataset_id is not None and dataset_id in self._session.datasets:
            self._open_compute(dataset_id, mode=mode, operation=operation)

    def _open_compute(self, dataset_id: int, samples: list[int] | None = None, *,
                      mode: Literal['operation', 'formula'] = 'operation', operation: str | None = None,
                      ) -> ComputeDialog:
        """打开计算窗口，绑定父数据集和样品范围（None 为全部样品，否则按目录顺序），返回这个窗口。

        计算清单和可选通道由这里按范围准备好交给窗口，面板不直接调库。回填后切到 *mode* 页签；
        给了 *operation*（计算登记名）时在内置计算页预选它，没登记的名字由窗口忽略。
        """
        entry = self._session.entry(dataset_id)
        dataset = entry.dataset
        dialog = ComputeDialog(self._window)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.set_operations(compute_operation_items())
        dialog.set_source({'id': dataset_id, 'name': self._dataset_label(dataset_id)}, sample_items(dataset),
                          compute_channel_items(dataset, samples), selected_samples=samples)
        dialog.set_point_sources(point_source_items(self._session, dataset_id))
        dialog.set_mode('operation' if operation is not None else mode)
        if operation is not None:
            dialog.set_operation(operation)
        dialog.formula_check_requested.connect(partial(self._check_formula, dialog))
        dialog.formula_rows_check_requested.connect(partial(self._check_formula_rows, dialog))
        dialog.preview_requested.connect(partial(self._preview_compute, dialog))
        dialog.create_requested.connect(partial(self._compute, dialog))
        dialog.finished.connect(lambda _result: self._compute_dialogs.pop(dialog, None))
        self._compute_dialogs[dialog] = dataset_id
        _bring_up(dialog)
        return dialog

    def _check_formula(self, dialog: ComputeDialog, dataset_id: int, samples: list[int] | None, text: str) -> None:
        """公式即时检查：只读，写错的公式作为检查结果回填，不弹窗。"""
        entry = self._session.datasets.get(dataset_id)
        if entry is not None:       # 数据集刚删掉时窗口也在关，不用回填
            dialog.set_formula_check(text, formula_check_values(entry.dataset, samples, text))

    def _check_formula_rows(self, dialog: ComputeDialog, dataset_id: int, samples: list[int] | None,
                            rows: list[tuple[str, str]], outputs: list[str]) -> None:
        """分行公式即时检查：同 `_check_formula`，回填原样的行和输出，窗口据此丢弃过期结果。"""
        entry = self._session.datasets.get(dataset_id)
        if entry is not None:
            dialog.set_formula_rows_check(rows, outputs, formula_rows_check_values(entry.dataset, samples, rows, outputs))

    def _preview_compute(self, dialog: ComputeDialog | OnsetDialog, values: ComputeFormValues) -> None:
        """用完整输入试算，回填前若干行和对应的请求草稿，以便窗口丢弃过期结果。起始点专页的批量预览也走这里。"""
        dialog.set_busy(True)
        try:
            preview = self._session.preview_compute(compute_request(values))
        except Exception as exc:
            self._report_failure('error.compute_preview_failed', exc)
            return
        finally:
            dialog.set_busy(False)
        dialog.set_preview(values, compute_preview_values(preview))

    def _compute(self, dialog: ComputeDialog | OnsetDialog, values: ComputeFormValues) -> None:
        """登记子数据集（名字、来源说明跟界面语言，公式折成单行，分行公式只列输出的变量；
        登记的计算默认名是「计算 · 通道（父数据集）」），
        成功后关掉窗口、子数据集设为当前。起始点专页的创建也走这里。"""
        dialog.set_busy(True)
        try:
            request = compute_request(values)
            parent = self._session.entry(request.dataset_id)
            step = request.step
            if isinstance(step, FormulaStep):
                description = ui_text('compute.source_formula', formula=' '.join(step.text.split()))
                name = ui_text('compute.dataset_name', name=parent.name, description=description)
            elif isinstance(step, FormulaRowsStep):
                description = ui_text('compute.source_formula', formula=', '.join(step.outputs))
                name = ui_text('compute.dataset_name', name=parent.name, description=description)
            else:                                   # 计算和通道放前面：目录行会截掉长名字的末尾
                operation = ui_text(f'compute.op_{step.name}')
                description = ui_text('compute.source_operation', operation=operation)
                name = ui_text('compute.dataset_name_operation', operation=operation, name=parent.name,
                               channels=ui_text('provenance.separator').join(f'c{c}' for c in step.channels))
            dataset_id = self._session.compute_dataset(request, name=name, description=description)
        except Exception as exc:
            self._report_failure('error.compute_failed', exc)
            return
        finally:
            dialog.set_busy(False)
        dialog.accept()
        self._make_current(dataset_id)
        self._report_success(ui_text('status.computed', name=self._session.entry(dataset_id).name))

    # ------------------------------------------------------------------
    # 起始点专页：单条诊断只读、就地回填；批量预览和创建沿用计算窗口的链路。
    # ------------------------------------------------------------------

    def _open_current_onset(self) -> None:
        """「分析」菜单的入口：按目录当前选中的数据集、全部样品打开起始点专页；没有选中时不打开。"""
        dataset_id = self._window.dataset_list.current_id()
        if dataset_id is not None and dataset_id in self._session.datasets:
            self._open_onset(dataset_id)

    def _open_onset(self, dataset_id: int, samples: list[int] | None = None) -> OnsetDialog:
        """打开起始点专页，绑定父数据集和样品范围（None 为全部样品），可选通道按范围准备好，返回这个窗口。"""
        dataset = self._session.entry(dataset_id).dataset
        dialog = OnsetDialog(self._window)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.set_source({'id': dataset_id, 'name': self._dataset_label(dataset_id)}, sample_items(dataset),
                          compute_channel_items(dataset, samples), selected_samples=samples)
        dialog.scope_changed.connect(partial(self._onset_scope, dialog))
        dialog.diagnosis_requested.connect(partial(self._diagnose_onset, dialog))
        dialog.preview_requested.connect(partial(self._preview_compute, dialog))
        dialog.create_requested.connect(partial(self._compute, dialog))
        dialog.finished.connect(lambda _result: self._compute_dialogs.pop(dialog, None))
        self._compute_dialogs[dialog] = dataset_id
        _bring_up(dialog)
        return dialog

    def _onset_scope(self, dialog: OnsetDialog, dataset_id: int, samples: list[int] | None) -> None:
        """页内改了样品范围：回填这些样品共有的通道。"""
        entry = self._session.datasets.get(dataset_id)
        if entry is not None:       # 数据集刚删掉时窗口也在关，不用回填
            dialog.set_channels(compute_channel_items(entry.dataset, samples))

    def _diagnose_onset(self, dialog: OnsetDialog, values: ComputeFormValues) -> None:
        """单条诊断：只读，同步算完回填同一份表单值；参数、样品、通道写错时把报错就地交给页面，不弹窗。"""
        try:
            preview = self._session.preview_onset(compute_request(values))
        except (PlotlibError, DesktopError) as exc:
            dialog.set_diagnosis_error(values, onset_diagnosis_error_values(exc))
            return
        step = values['step']
        feature = step['params'].get('feature', 'value') if step['kind'] == 'operation' else 'value'
        dialog.set_diagnosis(values, onset_diagnosis_values(preview, feature if isinstance(feature, str) else 'value'))

    # ------------------------------------------------------------------
    # 数据集工作台（D40）：查看数值、表格编辑和数据集处理共用一个窗口。接线层按窗口记显示的数据集和草稿：
    # 没有草稿的窗口是干净的，跟着目录刷新，可以被查看数值的入口复用；有草稿的窗口固定绑定，草稿只读 Session，
    # 保存时才登记子数据集。界面的「解锁」就是草稿的表格编辑期（draft.locked），「锁定」是提交这轮改格。
    # 点结果候选随每次操作的回填更新，目录变化时不主动刷新（回填会重建表单，清掉填了一半的条件）。
    # ------------------------------------------------------------------

    def _open_view(self, dataset_id: int | None, samples: list[int] | None = None) -> EditDatasetDialog | None:
        """查看数值的入口（目录双击、「数据预览」、样品和组的查看数值）：锁定的只读工作台，预选 *samples*。

        复用一个干净窗口（优先正显示这个数据集的），没有就新开；数据集不在（目录过期）时不打开。
        """
        if dataset_id is None or dataset_id not in self._session.datasets:
            return None
        dialog = self._clean_bench(dataset_id) or self._new_bench()
        self._show_registered(dialog, dataset_id, samples)
        _bring_up(dialog)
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
        _bring_up(dialog)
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

    def _refresh_benches(self, dataset_id: int | None) -> None:
        """目录变化时刷新未建立草稿的窗口，更新标题或清空已删除数据集的投影。"""
        for dialog, bench in list(self._benches.items()):
            if bench.draft is None and bench.dataset_id is not None and dataset_id in (None, bench.dataset_id):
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

    def _commit_table(self, dialog: EditDatasetDialog, *, refresh: bool = True) -> bool:
        """
        解锁时做别的动作之前先收尾这轮表格编辑：有改格就提交（校验不过返回假），没改就放弃空编辑。

        *refresh* 为假时放弃空编辑不回填窗口（处理、撤销、重做用）：草稿历史没变，接下来的动作做完会一起回填，
        动作失败后窗口重新解锁；这样失败时表单还是用户刚填的值，改了可以直接再提交。保存、关窗照常回填。
        """
        draft = self._benches[dialog].draft
        if draft is None or not draft.locked:
            return True
        if dialog.table_changed():
            table = dialog.table_value()
            return table is not None and self._finish_table_edit(dialog, table)
        if refresh:
            return self._run_edit(dialog, DatasetDraft.cancel_table_edit)
        draft.cancel_table_edit()
        return True

    def _step_edit(self, dialog: EditDatasetDialog, act: Callable[[DatasetDraft], EditPreview]) -> None:
        """应用、撤销、重做：解锁时先收尾表格编辑（提交校验不过就不做），做完再重新解锁；动作失败弹窗，
        已提交的改格保留，照样重新解锁。没改格时失败不回填草稿，表单保留用户刚填的值。"""
        draft = self._ensure_draft(dialog)
        if draft is None:
            return
        unlocked = draft.locked
        if not self._commit_table(dialog, refresh=False):
            return
        self._run_edit(dialog, act)
        if unlocked:
            self._unlock(dialog)

    def _apply_edit(self, dialog: EditDatasetDialog, values: EditFormValues) -> None:
        """表单值（工作台口径：行号从 1 数、两头都含）换成步骤再应用；表单写错和应用失败一样报「数据集处理失败」。"""
        self._step_edit(dialog, lambda draft: draft.apply(edit_step(values)))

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
        except Exception as exc:
            self._report_failure('error.editdataset_failed', exc)
            return False
        finally:
            dialog.set_busy(False)
        self._show_draft(dialog, preview)
        return True

    def _finish_table_edit(self, dialog: EditDatasetDialog, table: object) -> bool:
        """交回编辑后的表（``TableData`` 或制表符文本）。校验不过时不弹窗：报错（工作台文字）换成坐标交给表格，
        草稿仍在表格编辑期，用户接着改；其他异常照常报失败。返回是否已提交。"""
        draft = self._benches[dialog].draft
        if draft is None:
            return False
        dialog.set_busy(True)
        try:
            preview = draft.finish_table_edit(cast(TableData | str, table))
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
        """
        draft = self._benches[dialog].draft
        if draft is None:
            return False
        unlocked = draft.locked
        if not self._commit_table(dialog):
            return False
        dialog.set_busy(True)
        try:
            entry = self._session.datasets.get(draft.base_id)
            name = entry.name if entry is not None else draft.base_name        # 底数据集改过名就用新名
            dataset_id = self._session.add_edited_dataset(
                draft.base_id, draft.base, draft.steps_to_save(),
                name=ui_text('editdataset.dataset_name', name=name),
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

    def _close_edit(self, dialog: EditDatasetDialog) -> bool:
        """窗口要关，返回是否关了。没有草稿、或草稿和表格都没改动时直接关（解锁中先放弃空编辑）；有改动时由窗口问三选一：

        - 「继续编辑」：什么都不做；
        - 「不保存」：解锁中先放弃编辑，再关；
        - 「保存」：表格有改动时先提交表格编辑（校验不过留在窗口、报错交给表格），表格没改动时先放弃空编辑，
          然后保存，保存成功才关。提交后草稿其实没变（改了又改回去）时直接关。
        """
        draft = self._benches[dialog].draft
        if draft is None:
            dialog.close_confirmed()
            return True
        table_changed = draft.locked and dialog.table_changed()
        if draft.dirty or table_changed:
            _bring_up(dialog)                       # 退出程序时逐个问，先把这个窗口提到最前
            choice = dialog.confirm_close(True)
            if choice == 'keep':
                return False
            if choice == 'save':
                if not self._commit_table(dialog):
                    return False
                if draft.dirty:
                    return self._save_edit(dialog)
        if draft.locked:
            draft.cancel_table_edit()
        dialog.close_confirmed()
        return True

    def _close_edits(self) -> bool:
        """退出程序前按打开顺序关工作台窗口，有改动的逐个问；任一个选「继续编辑」或保存失败就停下，返回能否退出。"""
        return all(self._close_edit(dialog) for dialog in list(self._benches) if dialog in self._benches)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """主窗口要关（退出程序）时先问开着的工作台窗口；不能退出就把关闭事件拦下。"""
        if watched is self._window and event.type() == QEvent.Type.Close and not self._close_edits():
            event.ignore()
            return True
        return super().eventFilter(watched, event)

    def _open_collect(self) -> None:
        """打开收集向导。配置 JSON 的读写也走这里，向导不导入 plotlib_prep。"""
        wizard = CollectWizard(self._window)
        wizard.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        wizard.submit_requested.connect(partial(self._collect, wizard))
        wizard.save_config_requested.connect(self._save_collect_config)
        wizard.load_config_requested.connect(partial(self._load_collect_config, wizard))
        _bring_up(wizard)

    def _collect(self, wizard: CollectWizard, values: CollectValues) -> None:
        """把原始文件收集成标准 CSV，再按普通导入读成新数据集。

        生成前固定本次的文件清单并排除输出路径，产物写回输入文件夹时不会把上次的产物收进去。
        写出文件之后导入失败时，文件留在磁盘上（Session 没变）。
        """
        output = values['output']
        try:
            files = list_files(values['folder'], values['file_type'], exclude=[output])
            write_table(collect(files, values['channels'], values['skip_lines']), output)
            dataset_id = self._session.load(output, columns_per_sample=len(values['channels']) + 1)
        except Exception as exc:    # 目录不存在、没有文件、读不了、列号不对、写不进去……都算收集失败
            self._report_failure('error.collect_failed', exc)
            return
        wizard.accept()
        self._make_current(dataset_id)
        self._report_success(ui_text('status.collected', name=self._session.entry(dataset_id).name))

    def _save_collect_config(self, path: str, values: CollectValues) -> None:
        config = CollectConfig(file_type=values['file_type'], channels=list(values['channels']),
                               skip_lines=values['skip_lines'])
        try:
            config.save(path)
        except Exception as exc:
            self._report_failure('error.collect_config_failed', exc)
            return
        self._report_success(ui_text('status.collect_config_saved', path=path))

    def _load_collect_config(self, wizard: CollectWizard, path: str) -> None:
        """回填已校验的文件类型、跳过行数和通道，保留向导里的输入目录和输出路径。"""
        try:
            config = CollectConfig.load(path)
            wizard.set_config_values(config.file_type, config.skip_lines, config.channels)
        except Exception as exc:
            self._report_failure('error.collect_config_failed', exc)
            return
        self._report_success(ui_text('status.collect_config_loaded', path=path))

    # ------------------------------------------------------------------
    # 改方向：绘图与结果
    # ------------------------------------------------------------------

    def _open_plot_form(self, kind: str) -> None:
        """打开绘图设置窗口，或激活同类表单以保留当前草稿。

        新表单回填上次成功提交的设置。对于曲线表单，历史设置中的图层须包含
        菜单选定的画法（折线或散点），否则使用默认设置并预选目录中的当前数据集。
        复用曲线表单时，菜单只决定之后添加的图层采用哪种画法。
        """
        form_type = BarPlotForm if kind == 'bar' else CurvePlotForm
        form = self._plot_forms.get(form_type)
        if form is None:
            form = self._new_plot_form(kind)
            self._plot_forms[form_type] = form
            form.finished.connect(lambda _result: self._plot_forms.pop(form_type, None))
        elif isinstance(form, CurvePlotForm):
            form.set_default_kind(kind)
        _bring_up(form)

    def _new_plot_form(self, kind: str) -> PlotForm:
        session = self._session
        current = self._window.dataset_list.current_id()
        # 首次打开（没有上次的设置可以回填）时，初值的通道按目录里当前数据集的通道选
        entry = session.datasets.get(current) if current is not None else None
        channels = [channel['id'] for channel in channel_items(entry.dataset)] if entry is not None else []
        if kind == 'bar':
            bar_form = BarPlotForm(self._window)
            bar_form.set_datasets(dataset_options(session))
            if session.last_bar is not None:
                bar_form.set_values(bar_values(session.last_bar))
            else:
                bar_form.set_values(initial_bar_values(current, channels))
            bar_form.plot_requested.connect(self._plot_bar)
            form: PlotForm = bar_form
        else:
            curve_form = CurvePlotForm(self._window, default_kind=kind)
            curve_form.set_datasets(dataset_options(session))
            last = curve_values(session.last_curve) if session.last_curve is not None else None
            if last is not None and any(layer['kind'] == kind for layer in last['layers']):
                curve_form.set_values(last)
            else:
                curve_form.set_values(initial_curve_values(current, channels, cast(CurveKind, kind)))
            curve_form.plot_requested.connect(self._plot_curve)
            form = curve_form
        form.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        # set_values 时表单屏蔽了自己的信号，不会发 dataset_changed，所以先按回填的数据集手动供一次选项
        self._feed_plot_form(form, form.values()['dataset'])
        form.dataset_changed.connect(lambda dataset_id: self._feed_plot_form(form, dataset_id))
        return form

    def _feed_plot_form(self, form: PlotForm, dataset_id: int | None) -> None:
        """把表单所选数据集的通道、分组方案（柱状图还有样品）交给表单。"""
        entry = self._session.datasets.get(dataset_id) if dataset_id is not None else None
        if entry is None:
            form.set_channels([])
            form.set_group_schemes([])
            if isinstance(form, BarPlotForm):
                form.set_samples([])
            return
        form.set_channels(channel_items(entry.dataset))
        form.set_group_schemes(group_scheme_items(self._session, entry.id))
        if isinstance(form, BarPlotForm):
            form.set_samples(sample_items(entry.dataset))

    def _plot_curve(self, values: CurveFormValues) -> None:
        self._plot(lambda: curve_request(values))

    def _plot_bar(self, values: BarFormValues) -> None:
        self._plot(lambda: bar_request(values))

    def _plot(self, build_request: Callable[[], PlotRequest]) -> None:
        """转成设置并绘图。转换（``forms.py``）和绘图（库）报的错都算绘图失败。

        绘图会占用主线程，因此先处理一次布局和重绘，让忙碌提示和等待光标可见。
        此时延后处理鼠标和键盘输入，定时器和已投递事件仍可执行。``_plotting``
        用于忽略忙碌期间再次进入的绘图请求。
        """
        if self._plotting:
            return
        self._plotting = True
        status = self._window.status_strip
        status.set_busy(True)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            request = build_request()       # 在让步之前转好：之后表单可能被关掉
            QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
            batch_id = self._session.plot(request)
        except Exception as exc:
            self._report_failure('error.plot_failed', exc)
            return
        finally:
            QApplication.restoreOverrideCursor()
            status.set_busy(False)
            self._plotting = False
        self._report_success(ui_text('status.plotted', id=batch_id))
        # 画完打开这批的窗口；一批超过上限时只开前面的，其余从目录打开
        self._show_figures([(batch_id, key) for key in figure_titles(self._session.batches[batch_id])])

    def _open_figure(self, batch_id: int, key: FigureKey) -> None:
        """显示一批里的一个条目（Plotly 的「全部页」键为 None：多张图显示翻页结果，只有一张图时显示它）。"""
        self._show_figures([(batch_id, key)])

    def _open_figures(self, keys: list[WindowKey]) -> None:
        """目录多选打开：超过同时可见的上限时只开目录顺序的前若干张，状态栏说明开了几张、共选几张。"""
        shown, total = self._show_figures(keys)
        if shown < total:
            self._window.status_strip.show_message(ui_text('status.windows_limited', shown=shown, total=total))

    def _show_figures(self, keys: list[WindowKey]) -> tuple[int, int]:
        """
        按顺序显示几个条目，做完只刷新一次目录、激活第一个；返回 ``(开了几个, 共有几个)``。

        批次已不在的条目跳过；超过 `WINDOW_LIMIT` 时只开前面的。Plotly「全部页」显示翻页结果，并带上累积合成的过时提示
        （关掉再开也要有）；只有一张图时显示那张图。
        """
        items: list[tuple[WindowKey, str, Any]] = []
        for batch_id, key in keys:
            batch = self._session.batches.get(batch_id)
            if batch is None:
                continue
            if key is None and batch.pages is not None:
                shown = batch.pages
            else:
                shown = (batch.figures[key] if key is not None else next(iter(batch.figures.values()))).fig
            items.append(((batch_id, key), _window_title(batch, key), shown))
        opened = items[:WINDOW_LIMIT]
        self._figures.show_many(opened)
        for (batch_id, key), _title, shown in opened:
            batch = self._session.batches[batch_id]
            self._figures.set_edit_sections((batch_id, key), _edit_sections(batch, shown))
            if isinstance(shown, PlotlyPages):
                self._figures.set_page_mismatch((batch_id, key), _page_mismatch(batch))
        return len(opened), len(items)

    def _delete_batches(self, batch_ids: list[int]) -> None:
        """
        一次删除多选的批次（前端已确认过）：先关掉这些批的全部窗口（只刷新一次目录），再让 Session 一次释放图。

        关窗前先查编号都在：有不存在的批次就整次不删，也不关任何窗口（报错同 Session）。
        """
        missing = [batch_id for batch_id in batch_ids if batch_id not in self._session.batches]
        if missing:
            self._report_failure('error.delete_failed',
                                 DesktopKeyError('error.session.batch_missing', batch_id=missing[0]))
            return
        self._figures.close_many([key for batch_id in dict.fromkeys(batch_ids)
                                  for key in self._figures.batch_keys(batch_id)])
        try:
            self._session.delete_batches(batch_ids)
        except Exception as exc:
            self._report_failure('error.delete_failed', exc)
            return
        self._report_success(ui_count('status.batches_deleted', len(set(batch_ids))))

    def _delete_batch(self, batch_id: int) -> None:
        # 先关掉这批的窗口（画布不再引用图），再让 Session 释放图
        self._figures.close_batch(batch_id)
        try:
            self._session.delete_batch(batch_id)
        except Exception as exc:
            self._report_failure('error.delete_failed', exc)
            return
        self._report_success(ui_text('status.batch_deleted', id=batch_id))

    # ------------------------------------------------------------------
    # 批次与单图编辑
    # ------------------------------------------------------------------

    def _refresh_batch_edits(self, batch_id: int | None) -> None:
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
                    self._figures.update(key, _window_title(batch, None), shown, initial_page=self._edited_page)
                    self._figures.set_page_mismatch(key, _page_mismatch(batch))
                    self._figures.set_edit_sections(key, _edit_sections(batch, shown))  # 翻页和单张可能互换
                elif key[1] in batch.figures:
                    self._figures.update(key, _window_title(batch, key[1]), batch.figures[key[1]].fig)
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
        _bring_up(form)

    def _apply_batch(self, form: PlotForm, values: BatchEditSubmitValues) -> None:
        def propose() -> BatchProposal:
            match values:
                case {'kind': 'bar'}:
                    request: PlotRequest = bar_request(cast(BarFormValues, values['form']))
                case _:
                    request = curve_request(cast(CurveFormValues, values['form']))
            return self._session.propose_batch(values['batch_id'], values['revision'], request)
        self._run_batch_action(form, values['batch_id'], propose)

    def _batch_history(self, form: PlotForm, which: str, target: BatchEditTargetValues) -> None:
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
            dialog = BatchEditConflictDialog(conflict, form, titles=_page_titles(batch))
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
        ref = cast(CurveOrigin | BarOrigin, batch.figures.origin).ref(key)
        dialog = self._figure_editors.get((batch_id, ref))
        if dialog is None:
            dialog = FigureEditDialog(figure_edit_view(self._session, batch_id, ref), self._window)
            dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            dialog.apply_requested.connect(partial(self._apply_figure, dialog))
            dialog.undo_requested.connect(partial(self._figure_history, dialog, 'undo'))
            dialog.restore_requested.connect(partial(self._figure_history, dialog, 'restore'))
            dialog.finished.connect(lambda _result: self._figure_editors.pop((batch_id, ref), None))
            self._figure_editors[(batch_id, ref)] = dialog
        _bring_up(dialog)
        return dialog

    def _edit_section(self, key: WindowKey, section: str) -> None:
        """图窗右键「定位编辑」：打开或提起这张图的单图编辑窗口，再切到那一类（已开着的窗口草稿保留）。"""
        dialog = self._open_figure_editor(*key)
        if dialog is not None:
            dialog.select_section(section)

    def _apply_figure(self, dialog: FigureEditDialog, values: FigureEditSubmitValues) -> None:
        batch = self._session.batches.get(values['batch_id'])
        request = batch.recipe.request if batch is not None else None
        kinds = {layer.id: layer.kind for layer in getattr(request, 'layers', ()) if layer.id is not None}
        ref = figure_ref(values['ref'])
        self._run_figure_action(dialog, ref, lambda: self._session.edit_figure(
            values['batch_id'], values['revision'], ref, figure_patch(values['patch'], kinds)))

    def _figure_history(self, dialog: FigureEditDialog, which: str, target: FigureEditTargetValues) -> None:
        ref = figure_ref(target['ref'])
        action = self._session.undo_figure if which == 'undo' else self._session.restore_figure
        self._run_figure_action(dialog, ref, lambda: action(target['batch_id'], target['revision'], ref))

    def _run_figure_action(self, dialog: FigureEditDialog, ref: FigureRef,
                           act: Callable[[], FigureEditOutcome]) -> None:
        """
        执行一次单图动作。库指出了目标和字段的报错交给编辑窗口定位（草稿保留），其余失败报「编辑失败」。
        成功后图窗和编辑窗口由 ``_refresh_batch_edits`` 跟着 Session 的通知刷新，「全部页」停在这张图的那一页。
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
        self._report_success(ui_text('status.figure_edited', figure=ref.key))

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
        dialog = FigurePageDialog(list(_page_titles(batch).items()), self._window, for_edit=for_edit)
        try:
            return dialog.selected_key() if dialog.exec() else None
        finally:
            dialog.deleteLater()

    @contextmanager
    def _busy(self) -> Iterator[None]:
        """耗时动作期间显示忙碌提示和等待光标，先让它们画出来（同 ``_plot``）。"""
        status = self._window.status_strip
        status.set_busy(True)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
            yield
        finally:
            QApplication.restoreOverrideCursor()
            status.set_busy(False)

    # ------------------------------------------------------------------
    # 结果提示
    # ------------------------------------------------------------------

    def _report_success(self, message: str) -> None:
        self._window.status_strip.show_message(message, 'success')

    def _report_failure(self, message_key: str, exc: Exception) -> None:
        """动作失败：状态栏记一条，再弹出错误详情（附调用栈，便于复制给开发者）。"""
        message = ui_text(message_key, error=_describe(exc))
        _report_error(self._window, message, ''.join(traceback.format_exception(exc)))


def install_error_hook(window: MainWindow) -> None:
    """让没人接住的异常（主要是面板刷新出错）也弹窗。只在程序入口调用一次。

    先调用原钩子保留终端记录，再更新状态栏并弹出错误详情。会话操作可能已经
    提交，因此提示用户核对结果。

    主窗口已经销毁或钩子重入时，仅保留终端记录。状态栏或弹窗本身的异常也
    写到终端，以免错误提示再次触发钩子。
    """
    previous = sys.excepthook
    reporting = False

    def hook(exc_type: type[BaseException], exc: BaseException, tb: TracebackType | None) -> None:
        nonlocal reporting
        previous(exc_type, exc, tb)
        if reporting or not shiboken6.isValid(window):
            return
        reporting = True
        try:
            _report_error(window, ui_text('error.unexpected'), ''.join(traceback.format_exception(exc_type, exc, tb)))
        except Exception:
            traceback.print_exc()
        finally:
            reporting = False

    sys.excepthook = hook


def _report_error(window: MainWindow, message: str, trace: str) -> None:
    """在状态栏和错误弹窗中共用错误摘要和调用栈，供稍后查看同一份详情。"""
    full_text = f"{message}\n\n{trace}"
    window.status_strip.show_message(message, 'error', full_text)
    dialog = ErrorDialog(window)
    dialog.set_text(full_text)
    dialog.open()


def _describe(exc: Exception) -> str:
    """普通 KeyError 取原文，带文案键的异常按当前语言格式化。"""
    if isinstance(exc, KeyError) and not isinstance(exc, (DesktopError, PlotlibError)) and exc.args:
        return str(exc.args[0])
    return str(exc) or type(exc).__name__


def _scheme_name(n: int) -> str:
    """当前界面语言的第 *n* 套默认分组方案名，交给 Session 新建方案时用。"""
    return ui_text('group_scheme.default_name', n=n)


def _preview_source(dataset: DataSet) -> tuple[list[PreviewColumnItem], int, CellReader]:
    """数值预览要的列、总行数和按格读值的函数；表格滚到哪一格才读哪一格。数值预览和重排对话框共用。"""
    data = dataset.data
    positions = dataset.column_positions

    def read(row: int, sample: int, channel: int) -> float:
        return data[row, positions[(sample, channel)]].item()

    return preview_column_items(dataset), data.shape[0], read


def _bring_up(dialog: QDialog) -> None:
    """显示一个不挡主窗口的对话框；已经显示时提到最前。"""
    dialog.show()
    dialog.raise_()
    dialog.activateWindow()


def _page_titles(batch: Batch) -> dict[int | str, str]:
    """一批里每张图的名字 ``{图键: 名}``（样品名、组名；没有名字时用图键），给选页框和冲突确认框用。"""
    return {key: drawn.spec.name or str(key) for key, drawn in batch.figures.items()}


def _page_mismatch(batch: Batch) -> PageMismatchValues | None:
    """「全部页」的过时提示：单图修改让累积合成失败的页和设置，没有时为 None。"""
    mismatch = batch.page_mismatch
    return None if mismatch is None else {'pages': list(mismatch.pages), 'fields': list(mismatch.fields)}


def _window_title(batch: Batch, key: FigureKey) -> str:
    """
    图窗标题（只放图名，批号徽标由图窗管理按批次另给）：目录里列出的条目用目录的名字，Plotly 打开的独立页用页名。
    """
    titles = figure_titles(batch)
    return titles[key] if key in titles else _page_titles(batch)[cast(int | str, key)]


def _edit_sections(batch: Batch, shown: object) -> tuple[str, ...]:
    """图窗右键「定位编辑」可直达的大类：曲线图和柱状图各一套；翻页结果要先选页，没有。"""
    if isinstance(shown, PlotlyPages):
        return ()
    return _BAR_SECTIONS if isinstance(batch.figures.origin, BarOrigin) else _CURVE_SECTIONS


def _edit_issue(ref: FigureRef, error: PlotlibError) -> EditIssueValues | None:
    """库指出了目标和字段的报错（``figure_editor.*`` 的校验）→ 编辑窗口定位用的值；没有目标的报错返回 None。"""
    target = error.values.get('target')
    if not isinstance(target, tuple):
        return None
    field = error.values.get('field')
    return {'ref': figure_ref_values(ref), 'target': cast(EditIssueTarget, target),
            'fields': [field] if isinstance(field, str) and field else [], 'code': error.key,
            'values': dict(error.values)}
