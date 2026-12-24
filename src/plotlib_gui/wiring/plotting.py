"""绘图请求、结果目录动作和图窗开关的接线。

表单值经请求转换后提交 Session。图窗由主窗口共享的 ``FigureWindows`` 管理，
本模块按目录顺序准备单图、整组或 Plotly 翻页结果，并提供其他协调器可调用的 ``show_figures`` 回调。
"""

from collections.abc import Callable
from typing import Any, cast

from PySide6.QtCore import QEventLoop, QObject, Qt
from PySide6.QtWidgets import QApplication

from plotlib.backends.plotly_backend import PlotlyPages
from plotlib.plot_spec import CurveKind, FigureRef
from plotlib_gui.errors import DesktopKeyError
from plotlib_gui.figure_windows import WINDOW_LIMIT, FigureWindows
from plotlib_gui.forms import (
    bar_request, bar_values, curve_request, curve_values, initial_bar_values, initial_curve_values,
)
from plotlib_gui.i18n import ui_count, ui_text
from plotlib_gui.main_window import MainWindow
from plotlib_gui.panels.bar_plot_form import BarPlotForm
from plotlib_gui.panels.curve_plot_form import CurvePlotForm
from plotlib_gui.records import Batch
from plotlib_gui.requests import PlotRequest
from plotlib_gui.session import Session
from plotlib_gui.view_types import BarFormValues, CurveFormValues, FigureKey
from plotlib_gui.views import (
    channel_items, dataset_options, figure_title, figure_titles, group_scheme_items, sample_items, WindowKey,
)
from .common import bring_up, edit_sections, page_mismatch, PlotForm, WiringPart


class PlotWiring(WiringPart):
    """
    绘图表单和结果目录里开关图窗、删除批次的动作。

    Parameters
    ----------
    figures : FigureWindows
        主窗口的图窗管理。
    """

    def __init__(self, session: Session, window: MainWindow, parent: QObject, *, figures: FigureWindows):
        super().__init__(session, window, parent)
        self._figures = figures
        self._plot_forms: dict[type[PlotForm], PlotForm] = {}   # 每种表单最多开一个
        self._plotting = False      # 正在绘图（防重入，见 _plot）
        window.plot_form_requested.connect(self._open_plot_form)
        results = window.result_tree
        results.open_requested.connect(self._open_figure)
        results.open_many_requested.connect(self._open_figures)
        results.hide_requested.connect(lambda batch_id, key: figures.hide((batch_id, key)))
        results.hide_many_requested.connect(figures.hide_many)
        results.close_many_requested.connect(figures.close_many)
        results.delete_batch_requested.connect(self._delete_batch)
        results.delete_batches_requested.connect(self._delete_batches)
        results.rename_batch_requested.connect(self._rename_batch)
        results.rename_figure_requested.connect(self._rename_figure)
        results.delete_figures_requested.connect(self._delete_figures)
        results.restore_figures_requested.connect(self._restore_figures)

    def refresh_datasets(self, _dataset_id: int | None) -> None:
        """目录变化时更新已打开的绘图表单的数据集候选。"""
        options = dataset_options(self._session)
        for form in self._plot_forms.values():
            form.set_datasets(options)

    def refresh_groups(self, dataset_id: int | None) -> None:
        """更新正在使用目标数据集的绘图表单的分组方案候选。"""
        if dataset_id not in self._session.datasets:
            return
        schemes = group_scheme_items(self._session, dataset_id)
        for form in self._plot_forms.values():
            if form.values()['dataset'] == dataset_id:
                form.set_group_schemes(schemes)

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
        bring_up(form)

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
        self.show_figures([(batch_id, key) for key in figure_titles(self._session.batches[batch_id])])

    def _open_figure(self, batch_id: int, key: FigureKey) -> None:
        """显示一批里的一个条目（Plotly 的「全部页」键为 None：多张图显示翻页结果，只有一张图时显示它）。"""
        self.show_figures([(batch_id, key)])

    def _open_figures(self, keys: list[WindowKey]) -> None:
        """目录多选打开：超过同时可见的上限时只开目录顺序的前若干张，状态栏说明开了几张、共选几张。"""
        shown, total = self.show_figures(keys)
        if shown < total:
            self._window.status_strip.show_message(ui_text('status.windows_limited', shown=shown, total=total))

    def show_figures(self, keys: list[WindowKey]) -> tuple[int, int]:
        """
        按顺序显示目标图窗，批量更新目录状态并激活第一个。

        批次已不在的条目跳过；超过 `WINDOW_LIMIT` 时只开前面的。Plotly「全部页」显示翻页结果，并带上累积合成的过时提示
        （关掉再开也要有）；只有一张图时显示那张图。

        Parameters
        ----------
        keys : list of WindowKey
            按调用顺序排列的 ``(批次编号, 图键)``。Plotly 的 ``None`` 图键表示全部页条目。

        Returns
        -------
        shown : int
            本次交给图窗管理器显示的条目数。
        total : int
            跳过已删除批次后的有效请求总数，用于反馈窗口数量限制。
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
            items.append(((batch_id, key), figure_title(batch, key), shown))
        opened = items[:WINDOW_LIMIT]
        self._figures.show_many(opened)
        for (batch_id, key), _title, shown in opened:
            batch = self._session.batches[batch_id]
            self._figures.set_edit_sections((batch_id, key), edit_sections(batch, shown))
            if isinstance(shown, PlotlyPages):
                self._figures.set_page_mismatch((batch_id, key), page_mismatch(batch))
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

    def _rename_batch(self, batch_id: int, name: str | None) -> None:
        """给一批起名，None 恢复默认名。目录和图窗标题靠「目录状态变了」的通知刷新，不重画。"""
        try:
            self._session.rename_batch(batch_id, name)
        except Exception as exc:
            self._report_failure('error.rename_failed', exc)
            return
        batch = self._session.batches[batch_id]
        self._report_success(ui_text('status.renamed',
                                     name=batch.name or self._session.entry(batch.recipe.dataset_id).name))

    def _rename_figure(self, batch_id: int, key: FigureKey, name: str | None) -> None:
        """给一张图或 Plotly 的「全部页」（*key* 为 None）起名，*name* 为 None 恢复默认名。"""
        try:
            batch = self._existing(batch_id)
            self._session.rename_figure(batch_id, None if key is None else batch.ref(key), name)
        except Exception as exc:
            self._report_failure('error.rename_failed', exc)
            return
        self._report_success(ui_text('status.renamed', name=figure_title(batch, key)))

    def _delete_figures(self, keys: list[WindowKey]) -> None:
        """
        从目录删掉选中的图（前端已确认过）。列出的图全选中的批次整批删掉，先关掉它的全部窗口再让 Session 释放图；
        其余的只标记，窗口靠通知关掉。Plotly 的「全部页」算选中整批。有一项不对时什么都不改。
        """
        try:
            targets: list[tuple[int, FigureRef]] = []
            for batch_id, key in keys:
                batch = self._existing(batch_id)
                targets += [(batch_id, batch.ref(one)) for one in (batch.listed if key is None else [key])]
            emptied = self._session.emptied_batches(targets)
            self._figures.close_many([key for batch_id in emptied for key in self._figures.batch_keys(batch_id)])
            self._session.remove_figures(targets)
        except Exception as exc:
            self._report_failure('error.delete_failed', exc)
            return
        marked = {target for target in targets if target[0] not in emptied}
        done = [ui_count('status.batches_deleted', len(emptied))] if emptied else []
        if marked:
            done.append(ui_count('status.figures_deleted', len(marked)))
        self._report_success(' · '.join(done))

    def _restore_figures(self, batch_id: int) -> None:
        """恢复一批里从目录删掉的全部图；窗口不自动打开。"""
        try:
            count = sum(entry.removed for entry in self._existing(batch_id).entries.values())
            self._session.restore_figures(batch_id)
        except Exception as exc:
            self._report_failure('error.restore_failed', exc)
            return
        self._report_success(ui_count('status.figures_restored', count))

    def _existing(self, batch_id: int) -> Batch:
        """取批次；目录过期、批次已经不在时报错。"""
        batch = self._session.batches.get(batch_id)
        if batch is None:
            raise DesktopKeyError('error.session.batch_missing', batch_id=batch_id)
        return batch
