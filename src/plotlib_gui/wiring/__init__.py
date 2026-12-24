"""连接 Qt 面板、会话动作和绘图窗口。

面板操作经接线转成会话动作，状态变化再转换为面板可读的显示数据。`Wiring` 为每个主窗口建立一组协调器、
统一连接 Session 的通知，并管理目录刷新和退出流程。各协调器继承 `~plotlib_gui.wiring.common.WiringPart`，
由总装持有，负责各自的面板信号和窗口状态：

- ``datasets``：导入、删除、收集、重排；
- ``editdataset``：数据集工作台；
- ``groups``：分组方案和编组工作台；
- ``analysis``：计算、起始点；
- ``plotting``：绘图表单、图窗开关、删除批次；
- ``figure_edit``：批次和单图编辑；
- ``export``：图形和数据导出。

跨协调器的操作由总装注入回调，公用辅助函数位于 ``common``。业务动作失败由协调器报告，
Session 已发出通知后的界面刷新异常则交给应用层错误钩子。当前选择、忙碌状态及临时对话框属于界面状态。
"""

from PySide6.QtCore import QEvent, QObject, Signal
from PySide6.QtWidgets import QDialog

from plotlib_gui.figure_windows import FigureWindows
from plotlib_gui.main_window import MainWindow
from plotlib_gui.session import Session, Topic
from plotlib_gui.views import dataset_items, result_items
from .analysis import AnalysisWiring
from .common import WiringPart
from .datasets import DatasetWiring
from .editdataset import EditDatasetWiring
from .export import ExportWiring
from .figure_edit import FigureEditWiring
from .groups import GroupWiring
from .plotting import PlotWiring


_PLOT_ACTIONS = ('plot_line', 'plot_scatter', 'plot_bar')   # 有数据集就能打开（表单里再选）


class SessionBridge(QObject):
    """将 Session 的话题通知转换为 Qt 信号。

    每套接线只建立一个桥。信号载荷是数据集或批次编号，``None`` 表示整类变化，接收方从 Session 读取最新记录。
    刷新槽的执行顺序由 `Wiring` 的连接顺序确定。Session 的订阅没有退订接口，因此桥与所属会话配套使用。

    Parameters
    ----------
    session : Session
        提供业务通知的会话。
    parent : QObject or None, optional
        Qt 父对象。正式程序由所属的 `Wiring` 提供。
    """

    datasets_changed = Signal(object)   # 数据集编号
    groups_changed = Signal(object)     # 数据集编号
    batches_changed = Signal(object)    # 批次编号
    entries_changed = Signal(object)    # 批次编号，改名、删图和恢复
    request_changed = Signal(object)    # 总是 None

    def __init__(self, session: Session, parent: QObject | None = None):
        super().__init__(parent)
        self._signals = {
            'datasets': self.datasets_changed,
            'groups': self.groups_changed,
            'batches': self.batches_changed,
            'entries': self.entries_changed,
            'request': self.request_changed,
        }
        session.subscribe(self._relay)

    def _relay(self, topic: Topic, item_id: int | None) -> None:
        self._signals[topic].emit(item_id)


class Wiring(WiringPart):
    """为一个主窗口和会话组装桌面程序的接线层。

    协调器与图窗管理器均为本对象的子对象，随主窗口一起销毁。业务信号由所属协调器处理，
    统一的通知桥负责目录和相关窗口的刷新。主窗口关闭前协调草稿确认，确认通过后释放图窗与对话框。

    Parameters
    ----------
    session : Session
        当前主窗口使用的业务会话。
    window : MainWindow
        待连接的主窗口，也是本对象的 Qt 父对象。

    Examples
    --------
    >>> from plotlib_gui.app import create_application
    >>> from plotlib_gui.main_window import MainWindow
    >>> from plotlib_gui.session import Session
    >>> from plotlib_gui.wiring import Wiring
    >>> app = create_application()
    >>> session = Session()
    >>> window = MainWindow()
    >>> Wiring(session, window)
    """

    def __init__(self, session: Session, window: MainWindow):
        super().__init__(session, window, window)
        self._figures = FigureWindows(window.mdi_area, parent=self)
        self._datasets = DatasetWiring(session, window, self)
        # 跨域动作通过回调连接，协调器之间无须相互导入。
        self._exports = ExportWiring(session, window, self, figures=self._figures)
        self._benches = EditDatasetWiring(session, window, self, export_data=self._exports.open_data)
        self._groups = GroupWiring(session, window, self, open_view=self._benches.open_view)
        self._analysis = AnalysisWiring(session, window, self)
        self._plots = PlotWiring(session, window, self, figures=self._figures)
        self._edits = FigureEditWiring(session, window, self, figures=self._figures,
                                       show_figures=self._plots.show_figures)
        self._open_compute = self._analysis.open_compute        # 画廊直接打开计算窗口用

        # 连接顺序决定目录、表单和窗口的刷新先后，刷新异常由 Qt 交给应用层错误钩子。
        bridge = SessionBridge(session, self)
        bridge.datasets_changed.connect(self._refresh_dataset_list)
        bridge.datasets_changed.connect(self._plots.refresh_datasets)
        bridge.datasets_changed.connect(self._benches.refresh_datasets)     # 工作台的标题、干净窗口的内容跟着目录刷新
        bridge.groups_changed.connect(self._refresh_group_list)
        bridge.groups_changed.connect(self._plots.refresh_groups)
        bridge.datasets_changed.connect(self._refresh_results)     # 批次标题里有数据集名称，改名后要跟着变
        bridge.datasets_changed.connect(self._edits.refresh_datasets)
        bridge.entries_changed.connect(self._refresh_results)
        bridge.entries_changed.connect(self._edits.refresh_entries)  # 改名、删图、恢复：只换标题、关掉被删图的窗口
        bridge.batches_changed.connect(self._refresh_results)
        bridge.batches_changed.connect(self._edits.refresh)         # 编辑后：图窗原位换图，开着的编辑窗口按新版本回填
        self._figures.changed.connect(self._refresh_window_states)  # 窗口开、关、隐藏、激活只改目录里的状态

        window.dataset_list.current_changed.connect(self._show_dataset)
        window.installEventFilter(self)         # 退出程序前先问没保存的草稿，见 eventFilter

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
        self._datasets.refresh_dialogs()
        self._analysis.refresh_dialogs()
        self._groups.refresh_dataset()
        self._show_dataset(window.dataset_list.current_id())
        for name in _PLOT_ACTIONS:
            window.set_action_enabled(name, bool(self._session.datasets))

    def _refresh_group_list(self, dataset_id: int | None) -> None:
        """分组变了：编组工作台跟着更新；是当前数据集时刷新分组页。"""
        self._groups.refresh_scheme(dataset_id)
        if dataset_id == self._window.dataset_list.current_id():
            self._show_dataset(dataset_id)

    def _refresh_results(self, _batch_id: int | None = None) -> None:
        """根据最新批次和图窗状态重建结果目录。"""
        figures = self._figures
        self._window.result_tree.set_results(result_items(self._session, figures.states(), figures.active()))

    def _refresh_window_states(self) -> None:
        """仅更新图窗状态，保留目录的选中项和折叠状态。

        批次和标题发生变化时，由 ``_refresh_results`` 刷新整棵结果树。
        """
        self._window.result_tree.set_window_states(self._figures.states(), self._figures.active())

    # ------------------------------------------------------------------
    # 退出程序
    # ------------------------------------------------------------------

    def _confirm_exit(self) -> bool:
        """
        退出程序前先问编组工作台，再逐个问数据集工作台，返回能否退出。

        编组工作台等全部询问通过才关：在数据集工作台选「继续编辑」时，编组草稿还在。正在导出时不能退出。
        """
        if self._exports.busy:
            return False
        if not self._groups.confirm_exit() or not self._benches.close_all():
            return False
        self._groups.close_workbench()
        return True

    def _close_children(self) -> None:
        """主窗口确定要关时，关掉它的对话框和图窗：Qt 不会替子窗口走关闭流程，网页会留在内存，图也还不回独立画布。"""
        for dialog in self._window.findChildren(QDialog):
            if dialog.isVisible():
                dialog.reject()
        self._figures.close_many(list(self._figures.states()))

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """主窗口要关（退出程序）时先问没保存的草稿；不能退出就把关闭事件拦下。"""
        if watched is self._window and event.type() == QEvent.Type.Close:
            if not self._confirm_exit():
                event.ignore()
                return True
            self._close_children()
        return super().eventFilter(watched, event)
