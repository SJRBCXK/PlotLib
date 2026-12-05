"""连接 Qt 面板、会话动作和绘图窗口。

面板操作经接线转成会话动作，状态变化再转换为面板可读的显示数据。

动作失败需报告业务操作的结果。面板在刷新时出错，仍可从错误详情查看原因。
窗体忙碌、当前选择和临时对话框由界面管理。
"""

import copy
import sys
import traceback
from collections.abc import Callable
from functools import partial
from types import TracebackType
from typing import cast

import shiboken6
from PySide6.QtCore import QEventLoop, QObject, Qt, Signal
from PySide6.QtWidgets import QApplication, QDialog

from plotlib_gui.errors import DesktopError
from plotlib_gui.figure_windows import WINDOW_LIMIT, FigureWindows
from plotlib.dataset import DataSet
from plotlib.errors import PlotlibError
from plotlib.group import GroupBuilder
from plotlib.plot_spec import CurveKind
from plotlib_prep import CollectConfig, collect, list_files, write_table
from plotlib_gui.forms import (bar_request, bar_values, curve_request, curve_values, initial_bar_values,
                               initial_curve_values)
from plotlib_gui.i18n import ui_count, ui_text
from plotlib_gui.main_window import MainWindow
from plotlib_gui.panels.bar_plot_form import BarPlotForm
from plotlib_gui.panels.collect import CollectWizard
from plotlib_gui.panels.curve_plot_form import CurvePlotForm
from plotlib_gui.panels.data_views import CellReader, DataPreview
from plotlib_gui.panels.feedback import ErrorDialog
from plotlib_gui.panels.reorder import GroupWorkbenchDialog, ReorderDialog
from plotlib_gui.requests import PlotRequest
from plotlib_gui.session import Session, Topic
from plotlib_gui.view_types import (BarFormValues, CollectValues, CurveFormValues, FigureKey, GroupConfigValues,
                                    PreviewColumnItem)
from plotlib_gui.views import (
    channel_items, dataset_items, dataset_options, figure_titles, group_items, group_planner,
    preview_column_items, result_items, sample_items,
)

type PlotForm = CurvePlotForm | BarPlotForm

_DATASET_ACTIONS = ('data_preview', 'new_group')            # 要先选中一个数据集
_PLOT_ACTIONS = ('plot_line', 'plot_scatter', 'plot_bar')   # 有数据集就能打开（表单里再选）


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
        self._workbench_base: dict[str, dict] = {}             # 工作台载入时的分组配置，保存时交给 Session 核对
        self._reorder_dialogs: dict[ReorderDialog, int] = {}        # 开着的重排窗口 → 父数据集（同一数据集可开多个）
        self._preview: DataPreview | None = None
        self._preview_id: int | None = None
        self._plotting = False      # 正在绘图（防重入，见 _plot）
        self._figures = FigureWindows(window.mdi_area, parent=self)

        # 读方向：Session 的通知 → 面板。每个面板一个槽，一个面板刷新出错不耽误其他面板
        bridge = SessionBridge(session, self)
        bridge.datasets_changed.connect(self._refresh_dataset_list)
        bridge.datasets_changed.connect(self._refresh_form_datasets)
        bridge.datasets_changed.connect(self._refresh_preview)
        bridge.groups_changed.connect(self._refresh_group_list)
        bridge.groups_changed.connect(self._refresh_form_groups)
        bridge.datasets_changed.connect(self._refresh_results)     # 批次标题里有数据集名称，改名后要跟着变
        bridge.batches_changed.connect(self._refresh_results)
        self._figures.changed.connect(self._refresh_window_states)  # 窗口开、关、隐藏、激活只改目录里的状态

        # 改方向：面板的信号 → Session 的动作
        window.open_data_requested.connect(self._load)
        window.dataset_list.current_changed.connect(self._show_dataset)
        # 目录的双击和右键菜单带着那一行的编号，只按这个编号做；菜单栏和顶栏的入口按目录的当前选择
        window.dataset_list.preview_requested.connect(self._open_preview)
        window.dataset_list.new_group_requested.connect(self._open_workbench)
        window.dataset_list.delete_requested.connect(self._delete_dataset)
        window.dataset_list.reorder_requested.connect(self._open_reorder)
        window.collect_requested.connect(self._open_collect)
        window.data_preview_requested.connect(lambda: self._open_preview(window.dataset_list.current_id()))
        window.new_group_requested.connect(self._new_group_for_current)
        window.group_list.edit_requested.connect(self._open_workbench)
        window.group_list.values_requested.connect(self._open_group_values)
        window.group_list.delete_requested.connect(self._delete_group)
        window.plot_form_requested.connect(self._open_plot_form)
        window.result_tree.open_requested.connect(self._open_figure)
        window.result_tree.hide_requested.connect(lambda batch_id, key: self._figures.hide((batch_id, key)))
        window.result_tree.delete_batch_requested.connect(self._delete_batch)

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
        # 编组工作台同理：改名只换标题、草稿不动；绑定的数据集没了就先清空失效的草稿再关窗（不再询问）
        if self._workbench is not None and self._workbench_id is not None:
            if self._workbench_id in self._session.datasets:
                self._workbench.set_dataset(self._workbench_id, self._dataset_label(self._workbench_id))
            else:
                self._workbench.set_dataset(None, "")
                self._workbench.reject()
        self._show_dataset(window.dataset_list.current_id())
        for name in _PLOT_ACTIONS:
            window.set_action_enabled(name, bool(self._session.datasets))

    def _refresh_form_datasets(self, _dataset_id: int | None) -> None:
        options = dataset_options(self._session)
        for form in self._plot_forms.values():
            form.set_datasets(options)

    def _refresh_preview(self, dataset_id: int | None) -> None:
        if self._preview is not None and dataset_id == self._preview_id:
            self._fill_preview(self._preview, dataset_id)

    def _refresh_group_list(self, dataset_id: int | None) -> None:
        # 工作台没有改动时跟着别处的修改重读；有改动时不动草稿，保存时由底稿拦下
        if (self._workbench is not None and dataset_id is not None and dataset_id == self._workbench_id
                and not self._workbench.has_changes()):
            self._load_workbench_groups()
        if dataset_id == self._window.dataset_list.current_id():
            self._show_dataset(dataset_id)

    def _refresh_form_groups(self, dataset_id: int | None) -> None:
        entry = self._session.datasets.get(dataset_id) if dataset_id is not None else None
        if entry is None:
            return
        for form in self._plot_forms.values():
            if form.values()['dataset'] == dataset_id:
                form.set_groups(group_items(entry.groups))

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
            window.group_list.set_groups(None, [])
            window.status_strip.set_summary(ui_text('status.no_dataset'))
        else:
            window.group_list.set_groups(entry.id, group_items(entry.groups))
            dataset = entry.dataset
            window.group_list.set_samples(sample_items(dataset))      # 固定摘要显示「编号 · 样品名」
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

    def _open_preview(self, dataset_id: int | None) -> None:
        """打开数值预览，显示 *dataset_id*。预览只有一个窗口：已经开着就换内容并提到前面。"""
        if self._preview is None:
            preview = DataPreview(self._window)
            preview.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            preview.finished.connect(self._forget_preview)
            self._preview = preview
        self._fill_preview(self._preview, dataset_id)
        _bring_up(self._preview)

    def _fill_preview(self, preview: DataPreview, dataset_id: int | None) -> None:
        """数据预览只拿列信息和一个按格读值的函数；表格滚到哪一格才读哪一格。"""
        entry = self._session.datasets.get(dataset_id) if dataset_id is not None else None
        self._preview_id = entry.id if entry is not None else None
        if entry is None:
            preview.set_dataset(None)
            return
        columns, row_count, read = _preview_source(entry.dataset)
        preview.set_dataset(entry.id, entry.name)
        preview.set_columns(columns)
        preview.set_source(row_count, read)

    def _forget_preview(self) -> None:
        self._preview = None
        self._preview_id = None

    # ------------------------------------------------------------------
    # 改方向：分组
    # ------------------------------------------------------------------

    def _new_group_for_current(self) -> None:
        dataset_id = self._window.dataset_list.current_id()
        if dataset_id is not None:
            self._open_workbench(dataset_id)

    def _open_workbench(self, dataset_id: int, name: str | None = None) -> None:
        """打开唯一的编组工作台，定位到 *name*（None 为新建）。

        同一数据集只提起窗口、换选中的组，整份草稿保留；换数据集前有未保存的修改先问一次，选「继续编辑」就不换。
        """
        entry = self._session.datasets.get(dataset_id)
        if entry is None:
            return
        workbench = self._workbench
        if workbench is None:
            workbench = GroupWorkbenchDialog(self._window)
            workbench.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            workbench.save_requested.connect(self._save_groups)
            workbench.finished.connect(self._forget_workbench)
            self._workbench = workbench
        if dataset_id != self._workbench_id:
            if not workbench.confirm_discard():
                _bring_up(workbench)
                return
            dataset = entry.dataset
            workbench.set_dataset(dataset_id, self._dataset_label(dataset_id))
            workbench.set_samples(sample_items(dataset))
            workbench.set_natural_order(GroupBuilder(dataset).natural_order())
            workbench.set_group_planner(group_planner(dataset))     # 工作台调用时传草稿里的组名
            workbench.set_preview_source(*_preview_source(dataset))
            self._workbench_id = dataset_id
            self._load_workbench_groups()
        workbench.select_group(name)
        _bring_up(workbench)

    def _load_workbench_groups(self) -> None:
        """按 Session 里已保存的分组重新载入工作台，并记下底稿。"""
        if self._workbench is None or self._workbench_id is None:
            return
        self._workbench_base = self._session.entry(self._workbench_id).groups.to_config()
        self._workbench.set_groups(cast(GroupConfigValues, copy.deepcopy(self._workbench_base)))

    def _forget_workbench(self, _result: int = 0) -> None:
        self._workbench = None
        self._workbench_id = None
        self._workbench_base = {}

    def _save_groups(self, dataset_id: int, config: GroupConfigValues) -> None:
        """整份保存工作台的分组。成功后按保存结果回读，工作台留着、选中的组不变；失败时草稿和底稿都不动。"""
        try:
            self._session.replace_groups(dataset_id, dict(config), base=self._workbench_base)
        except Exception as exc:
            self._report_failure('error.group_failed', exc)
            return
        # Session 先发了分组通知，那时草稿还算有改动、没有重读；这里按保存结果回读并更新底稿
        if dataset_id == self._workbench_id:
            self._load_workbench_groups()
        self._report_success(ui_text('status.groups_saved', dataset=self._dataset_label(dataset_id)))

    def _open_group_values(self, dataset_id: int, name: str) -> None:
        """按这一组的样品打开数据预览，通道全选。"""
        samples = self._session.entry(dataset_id).groups.sample_ids(name)
        self._open_preview(dataset_id)
        if self._preview is not None:
            self._preview.set_selected_samples(samples)

    def _dataset_label(self, dataset_id: int) -> str:
        """窗口标题里用的数据集名，同名时带上来源区分（同绘图表单的下拉）。"""
        return next(option["name"] for option in dataset_options(self._session) if option["id"] == dataset_id)

    def _delete_group(self, dataset_id: int, name: str) -> None:
        try:
            self._session.delete_group(dataset_id, name)
        except Exception as exc:
            self._report_failure('error.group_failed', exc)
            return
        self._report_success(ui_text('status.group_deleted', name=name))

    # ------------------------------------------------------------------
    # 改方向：预处理（重排、收集）
    # 两个对话框发出请求后保持打开；动作成功才由这里 accept()，失败时窗口和草稿留着，用户原位改了再提交
    # ------------------------------------------------------------------

    def _open_reorder(self, dataset_id: int) -> None:
        """打开重排对话框，绑定父数据集。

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

    def _reorder(self, dialog: ReorderDialog, parent_id: int, samples: list[int], groups: GroupConfigValues) -> None:
        """登记派生数据集（连同分组，一个动作），成功后关掉对话框、新数据集设为当前。"""
        try:
            parent = self._session.entry(parent_id)
            dataset_id = self._session.derive_dataset(
                parent_id, samples, groups,
                name=ui_text('derive.dataset_name', name=parent.name),
                description=ui_text('derive.source_description'),
            )
        except Exception as exc:
            self._report_failure('error.reorder_failed', exc)
            return
        dialog.accept()
        self._make_current(dataset_id)
        self._report_success(ui_text('status.reordered', name=self._session.entry(dataset_id).name))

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
        """把表单所选数据集的通道、分组（柱状图还有样品）交给表单。"""
        entry = self._session.datasets.get(dataset_id) if dataset_id is not None else None
        if entry is None:
            form.set_channels([])
            form.set_groups([])
            if isinstance(form, BarPlotForm):
                form.set_samples([])
            return
        form.set_channels(channel_items(entry.dataset))
        form.set_groups(group_items(entry.groups))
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
        for key in list(figure_titles(self._session.batches[batch_id]))[:WINDOW_LIMIT]:
            self._open_figure(batch_id, key)

    def _open_figure(self, batch_id: int, key: FigureKey) -> None:
        """显示一批里的一个条目（Plotly 的「全部页」键为 None：多张图显示翻页结果，只有一张图时显示它）。"""
        batch = self._session.batches.get(batch_id)
        if batch is None:
            return
        title = ui_text('figure.window_title', id=batch_id, title=figure_titles(batch)[key])
        if key is None and batch.pages is not None:
            self._figures.show((batch_id, key), title, batch.pages)
            return
        drawn = batch.figures[key] if key is not None else next(iter(batch.figures.values()))
        self._figures.show((batch_id, key), title, drawn.fig)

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
