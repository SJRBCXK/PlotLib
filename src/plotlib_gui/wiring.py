"""接线：把面板接到 Session 上。整个程序里只有这个模块同时认识 Qt 和 Session。

两个方向：

- **改**：面板发信号 → 这里调用 Session 的动作（绘图表单先经 ``forms.py`` 转成设置）；
- **读**：Session 发通知 → 桥转成 Qt 信号 → 这里按话题和编号，用 ``views.py`` 现算普通数据交给面板；
- **图窗**：画完和从目录打开时，从批次里取图交给 ``figure_windows.py``；窗口状态变了只更新结果目录里的窗口状态。

两种失败分开处理（GUI 计划决定 3）：

- **动作失败**：Session 在提交前报错，状态不变、不通知。这里接住异常，状态栏记一条、弹出错误详情；
- **刷新失败**：通知已经发出、状态已经改好，是某个面板的刷新出了错。它发生在桥发出的 Qt 信号的槽里，
  Qt 把它和其他槽隔开、交给 ``sys.excepthook``，不会冒到动作那里被误报成「绘图失败」。
  ``install_error_hook`` 让这类错误也弹窗。

窗口开没开、哪个激活、当前选中哪个数据集、打开着哪些对话框，都是界面状态，存在这里或面板里，不进 Session。
"""

import sys
import traceback
from collections.abc import Callable
from types import TracebackType
from typing import cast

import shiboken6
from PySide6.QtCore import QEventLoop, QObject, Qt, Signal
from PySide6.QtWidgets import QApplication, QDialog

from plotlib_gui.figure_windows import WINDOW_LIMIT, FigureWindows
from plotlib.plot_spec import CurveKind
from plotlib_gui.forms import (bar_request, bar_values, curve_request, curve_values, initial_bar_values,
                               initial_curve_values)
from plotlib_gui.i18n import ui_count, ui_text
from plotlib_gui.main_window import MainWindow
from plotlib_gui.panels.bar_plot_form import BarPlotForm
from plotlib_gui.panels.curve_plot_form import CurvePlotForm
from plotlib_gui.panels.data_views import DataPreview
from plotlib_gui.panels.feedback import ErrorDialog
from plotlib_gui.panels.group_editor import GroupEditorDialog
from plotlib_gui.requests import PlotRequest
from plotlib_gui.session import Session, Topic
from plotlib_gui.view_types import BarFormValues, CurveFormValues, FigureKey, GroupChanges, GroupConfigValues
from plotlib_gui.views import (
    channel_items, dataset_items, dataset_options, figure_titles, group_items, group_options, preview_column_items,
    result_items, sample_items,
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
        window.dataset_list.new_group_requested.connect(self._open_group_editor)
        window.dataset_list.delete_requested.connect(self._delete_dataset)
        window.data_preview_requested.connect(lambda: self._open_preview(window.dataset_list.current_id()))
        window.new_group_requested.connect(self._new_group_for_current)
        window.group_list.add_requested.connect(self._open_group_editor)
        window.group_list.edit_requested.connect(self._open_group_editor)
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
        """数据集增删改名：重建目录，再按（可能已被删掉的）当前选择刷新分组页和菜单。"""
        window = self._window
        window.dataset_list.set_datasets(dataset_items(self._session))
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
        """只有窗口变了：不重建目录，保留选中和折叠（审阅 II 的 M6）。批次和标题的变化仍由 ``_refresh_results`` 整树刷新。"""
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
        # 新导入的数据集设为当前；set_current 不发信号，所以手动刷新跟着当前数据集走的部分
        self._window.dataset_list.set_current(dataset_id)
        self._show_dataset(dataset_id)
        self._report_success(ui_text('status.imported', name=self._session.entry(dataset_id).name))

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
        dataset = entry.dataset
        data = dataset.data
        positions = dataset.column_positions

        def read(row: int, sample: int, channel: int) -> float:
            return data[row, positions[(sample, channel)]].item()

        preview.set_dataset(entry.id, entry.name)
        preview.set_columns(preview_column_items(dataset))
        preview.set_source(data.shape[0], read)

    def _forget_preview(self) -> None:
        self._preview = None
        self._preview_id = None

    # ------------------------------------------------------------------
    # 改方向：分组
    # ------------------------------------------------------------------

    def _new_group_for_current(self) -> None:
        dataset_id = self._window.dataset_list.current_id()
        if dataset_id is not None:
            self._open_group_editor(dataset_id)

    def _open_group_editor(self, dataset_id: int, name: str | None = None) -> None:
        """新建（``name`` 为 None）或编辑一个分组。

        编辑器创建时就记住了数据集编号，确认时随信号带回来；这里不去读目录的当前选择，
        所以编辑器开着时在目录里切到别的数据集，修改仍然落在原来的数据集上。
        编辑器不挡主窗口（非模态），开着时也能在目录里浏览别的数据集（第三方复核 2026-11-30 第 2 条）。
        """
        entry = self._session.entry(dataset_id)
        editor = GroupEditorDialog(self._window)
        editor.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        editor.set_dataset(dataset_id)
        editor.set_samples(sample_items(entry.dataset))
        if name is not None:
            editor.set_values(name, group_options(entry.groups, name))
        editor.accepted_config.connect(self._add_group)
        editor.accepted_edit.connect(self._edit_group)
        _bring_up(editor)

    def _add_group(self, dataset_id: int, config: GroupConfigValues) -> None:
        try:
            self._session.add_group(dataset_id, dict(config))
        except Exception as exc:
            self._report_failure('error.group_failed', exc)
            return
        self._report_success(ui_text('status.group_added', name=', '.join(config)))

    def _edit_group(self, dataset_id: int, name: str, changes: GroupChanges) -> None:
        try:
            self._session.edit_group(dataset_id, name, dict(changes))
        except Exception as exc:
            self._report_failure('error.group_failed', exc)
            return
        self._report_success(ui_text('status.group_updated', name=name))

    def _delete_group(self, dataset_id: int, name: str) -> None:
        try:
            self._session.delete_group(dataset_id, name)
        except Exception as exc:
            self._report_failure('error.group_failed', exc)
            return
        self._report_success(ui_text('status.group_deleted', name=name))

    # ------------------------------------------------------------------
    # 改方向：绘图与结果
    # ------------------------------------------------------------------

    def _open_plot_form(self, kind: str) -> None:
        """打开绘图设置窗口。同种表单已经开着就把它提到前面（草稿留在窗口里，GUI 计划决定 1 甲）。

        新开的表单回填「上次成功提交的设置」；曲线图只在上次的图层里有菜单选的这种图（折线 / 散点）时才回填，
        否则给一张新表单，只预先选好目录里的当前数据集。
        复用开着的曲线表单时，把这次菜单选的画法交给它，之后「添加图层」按这种画法，已有图层和草稿不动
        （第三方复核 2026-11-30 第 3 条）。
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

        绘图是同步的，会占住主线程（GUI 计划决定 3）。所以先显示忙碌提示和等待光标，让事件循环处理一次布局和重绘，
        提示真正画出来以后再画图（审阅 II 的 M6）。这一次不处理鼠标、键盘，用户这时的点击留到画完再交付；
        但定时器、投递的事件仍可能在这里执行，所以用 ``_plotting`` 防重入：正在绘图时又进来的请求直接忽略。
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
        """显示一批里的一个条目（Plotly 的「全部页」键为 None，显示各页共用的那个图）。"""
        batch = self._session.batches.get(batch_id)
        if batch is None:
            return
        title = ui_text('figure.window_title', id=batch_id, title=figure_titles(batch)[key])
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

    原来的钩子照常调用（打印到终端）；之后状态栏记一条「界面出错」，弹出错误详情。
    这类错误发生时 Session 的动作通常已经成功提交，所以提示用户核对，而不是说操作失败。

    钩子自己出问题时只留终端里的记录（审阅 II 的 G8）：主窗口已经销毁、或者弹窗过程中又进来一个异常（防重入，
    否则会无限递归），就不再提示；写状态栏、弹窗本身出错时，把这个错误也打印出来，不再抛出。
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
    """状态栏记一条错误，再弹出错误详情。两处是同一段全文（摘要 + 调用栈），之后点「查看详情」看到的和自动弹窗一样（审阅 II 的 G5）。"""
    full_text = f"{message}\n\n{trace}"
    window.status_strip.show_message(message, 'error', full_text)
    dialog = ErrorDialog(window)
    dialog.set_text(full_text)
    dialog.open()


def _describe(exc: Exception) -> str:
    """异常的一句话说明。``KeyError`` 的 ``str`` 会带引号，取原文。"""
    if isinstance(exc, KeyError) and exc.args:
        return str(exc.args[0])
    return str(exc) or type(exc).__name__


def _bring_up(dialog: QDialog) -> None:
    """显示一个不挡主窗口的对话框；已经显示时提到最前。"""
    dialog.show()
    dialog.raise_()
    dialog.activateWindow()
