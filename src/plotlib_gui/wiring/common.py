"""接线协调器共用的基类、错误反馈和显示数据辅助函数。

`WiringPart` 提供共享的会话与主窗口引用，以及目录状态、操作反馈的更新方法。
数值预览读取、分组方案名称、图窗标题和编辑章节等公共规则集中在本模块，供各协调器及应用层使用。
"""

import traceback
from typing import cast

from PySide6.QtCore import QObject
from PySide6.QtWidgets import QDialog

from plotlib.backends.plotly_backend import PlotlyPages
from plotlib.dataset import DataSet
from plotlib.errors import PlotlibError
from plotlib.figure_editor import BarOrigin
from plotlib_gui.errors import DesktopError
from plotlib_gui.i18n import ui_count, ui_text
from plotlib_gui.main_window import MainWindow
from plotlib_gui.panels.bar_plot_form import BarPlotForm
from plotlib_gui.panels.curve_plot_form import CurvePlotForm
from plotlib_gui.panels.data_views import CellReader
from plotlib_gui.panels.feedback import ErrorDialog
from plotlib_gui.records import Batch
from plotlib_gui.session import Session
from plotlib_gui.view_types import FigureKey, PageMismatchValues, PreviewColumnItem
from plotlib_gui.views import dataset_options, figure_titles, group_scheme_items, preview_column_items, sample_items


type PlotForm = CurvePlotForm | BarPlotForm

_DATASET_ACTIONS = ('data_preview', 'compute_data', 'compute_formula',     # 要先选中一个数据集
                    'compute_normalize', 'compute_smooth', 'onset', 'edit_dataset')


class WiringPart(QObject):
    """
    接线的一块：接一类面板信号，管自己打开的窗口。

    挂在 *parent* 下，随主窗口一起销毁。各块不互相引用；要用别的块的动作时，由 `~plotlib_gui.wiring.Wiring` 在创建时传入。

    Parameters
    ----------
    session : Session
        会话。
    window : MainWindow
        主窗口，也是各对话框的父窗口。
    parent : QObject
        `~plotlib_gui.wiring.Wiring` 传主窗口，各块传 `~plotlib_gui.wiring.Wiring`。
    """

    def __init__(self, session: Session, window: MainWindow, parent: QObject):
        super().__init__(parent)
        self._session = session
        self._window = window

    def _dataset_label(self, dataset_id: int) -> str:
        """窗口标题里用的数据集名，同名时带上来源区分（同绘图表单的下拉）。"""
        return next(option["name"] for option in dataset_options(self._session) if option["id"] == dataset_id)

    def _make_current(self, dataset_id: int) -> None:
        """新登记的数据集设为当前；set_current 不发信号，所以手动刷新跟着当前数据集走的部分。"""
        self._window.dataset_list.set_current(dataset_id)
        self._show_dataset(dataset_id)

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

    def _report_success(self, message: str) -> None:
        """将已完成操作的摘要显示在状态栏。"""
        self._window.status_strip.show_message(message, 'success')

    def _report_failure(self, message_key: str, exc: Exception, **values: object) -> None:
        """动作失败：状态栏记一条，再弹出错误详情（附调用栈，便于复制给开发者）。*values* 是文案里的其他占位值。"""
        message = ui_text(message_key, error=describe(exc), **values)
        report_error(self._window, message, ''.join(traceback.format_exception(exc)))


def report_error(window: MainWindow, message: str, trace: str) -> None:
    """在状态栏和错误弹窗中显示同一份错误详情。

    Parameters
    ----------
    window : MainWindow
        用于显示反馈的主窗口。
    message : str
        当前语言的错误摘要。
    trace : str
        已格式化的异常调用栈，随摘要一并保留，供稍后查看或复制。
    """
    full_text = f"{message}\n\n{trace}"
    window.status_strip.show_message(message, 'error', full_text)
    dialog = ErrorDialog(window)
    dialog.set_text(full_text)
    dialog.open()


def describe(exc: Exception) -> str:
    """普通 KeyError 取原文，带文案键的异常按当前语言格式化。"""
    if isinstance(exc, KeyError) and not isinstance(exc, (DesktopError, PlotlibError)) and exc.args:
        return str(exc.args[0])
    return str(exc) or type(exc).__name__


def scheme_name(n: int) -> str:
    """当前界面语言的第 *n* 套默认分组方案名，交给 Session 新建方案时用。"""
    return ui_text('group_scheme.default_name', n=n)


def preview_source(dataset: DataSet) -> tuple[list[PreviewColumnItem], int, CellReader]:
    """准备按格读取的只读数值预览来源，供编组和重排窗口使用。

    Parameters
    ----------
    dataset : DataSet
        已登记的数据集。

    Returns
    -------
    columns : list of PreviewColumnItem
        按物理列顺序排列的预览列元数据。
    row_count : int
        数据矩阵的总行数。
    read : callable
        接收零基行号、实际样品号及实际通道号，按需返回对应单元格的数值。
    """
    data = dataset.data
    positions = dataset.column_positions

    def read(row: int, sample: int, channel: int) -> float:
        return data[row, positions[(sample, channel)]].item()

    return preview_column_items(dataset), data.shape[0], read


def bring_up(dialog: QDialog) -> None:
    """显示一个不挡主窗口的对话框；已经显示时提到最前。"""
    dialog.show()
    dialog.raise_()
    dialog.activateWindow()


def page_titles(batch: Batch) -> dict[int | str, str]:
    """一批里每张图的名字 ``{图键: 名}``（样品名、组名；没有名字时用图键），给选页框和冲突确认框用。"""
    return {key: drawn.spec.name or str(key) for key, drawn in batch.figures.items()}


def page_mismatch(batch: Batch) -> PageMismatchValues | None:
    """「全部页」的过时提示：单图修改让累积合成失败的页和设置，没有时为 None。"""
    mismatch = batch.page_mismatch
    return None if mismatch is None else {'pages': list(mismatch.pages), 'fields': list(mismatch.fields)}


def window_title(batch: Batch, key: FigureKey) -> str:
    """
    图窗标题（只放图名，批号徽标由图窗管理按批次另给）：目录里列出的条目用目录的名字，Plotly 打开的独立页用页名。
    """
    titles = figure_titles(batch)
    return titles[key] if key in titles else page_titles(batch)[cast(int | str, key)]


# 图窗右键「定位编辑」可直达的大类（单图编辑窗口的页签），按图的种类给；翻页结果要先选页，不给
_CURVE_SECTIONS = ('page', 'axes', 'appearance', 'members', 'curves')
_BAR_SECTIONS = ('page', 'axes', 'appearance', 'bars')


def edit_sections(batch: Batch, shown: object) -> tuple[str, ...]:
    """图窗右键「定位编辑」可直达的大类：曲线图和柱状图各一套；翻页结果要先选页，没有。"""
    if isinstance(shown, PlotlyPages):
        return ()
    return _BAR_SECTIONS if isinstance(batch.figures.origin, BarOrigin) else _CURVE_SECTIONS
