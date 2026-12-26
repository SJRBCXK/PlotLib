"""寻峰与拟合程序的接线：打开窗口，把它输出的数据集登记成子数据集。

打开窗口时传入已保存的数据集。按组打开时先选出成员，保留样品号和来源列映射。
独立窗口在本地维护分析历史，仅通过 ``dataset_ready`` 返回用户选择输出的结果。
接收端按结果的样品身份决定能否继承分组，按峰汇总的结果使用新的编号。
"""

from functools import partial
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject

from plotlib import select
from plotlib.dataset import DataSet
from plotlib_gui.i18n import ui_text
from plotlib_gui.main_window import MainWindow
from plotlib_gui.session import Session
from .common import WiringPart

if TYPE_CHECKING:
    from plotlib_peaks.results import Result
    from plotlib_peaks.window import PeakWindow


class PeaksWiring(WiringPart):
    """
    开着的寻峰窗口，同一数据集可以开几个。

    窗口不以主窗口为父窗口，否则会一直压在主窗口上面；所以退出程序时由 `close_all` 逐个关。
    数据集改名、删除都不影响开着的窗口：它用的是打开那一刻的数据，结果照样能收。
    """

    def __init__(self, session: Session, window: MainWindow, parent: QObject):
        super().__init__(session, window, parent)
        self._windows: list[PeakWindow] = []
        window.peaks_requested.connect(self.open_current)                       # 「分析」菜单
        window.group_list.peaks_groups_requested.connect(self.open_groups)      # 组目录的右键菜单

    def open_current(self) -> None:
        """按目录当前选中的数据集打开；没有选中时不打开。"""
        dataset_id = self._window.dataset_list.current_id()
        if dataset_id is not None and dataset_id in self._session.datasets:
            self.open_peaks(dataset_id)

    def open_groups(self, dataset_id: int, scheme: str, groups: list[str]) -> PeakWindow | None:
        """只分析一个方案里这几个组的样品，其余同 `open_peaks`。"""
        return self.open_peaks(dataset_id, (scheme, groups))

    def open_peaks(self, dataset_id: int, chosen: tuple[str, list[str]] | None = None) -> PeakWindow | None:
        """
        打开寻峰窗口并返回；这份数据不能寻峰（如每个样品只有一个通道）时弹窗说明，返回 None。

        *chosen* 是 ``(方案名, 组名)``，只传这些组的样品，次序同数据集。
        """
        from plotlib_peaks.window import PeakWindow     # 用到时才导入，不拖慢启动
        try:
            entry, name = self._session.entry(dataset_id), self._dataset_label(dataset_id)
            dataset, columns = entry.dataset, None
            if chosen is not None:
                scheme, groups = chosen
                config = entry.schemes[scheme].to_config()
                members = {sample for group in groups for sample in config[group]['num']}
                dataset = select(dataset, 'samples', [sample for sample in dict.fromkeys(dataset.sample_idx)
                                                      if sample in members]).to_dataset()
                name, columns = f'{name} · {", ".join(groups)}', dataset.father_idx
            window = PeakWindow(dataset, name, hosted=True)
        except Exception as exc:
            self._report_failure('error.peaks_failed', exc)
            return None
        window.dataset_ready.connect(partial(self._register, dataset_id, columns))
        window.destroyed.connect(partial(self._forget, window))
        window.show_near(self._window, self._windows)
        self._windows.append(window)
        return window

    def _forget(self, window: PeakWindow, _object: object = None) -> None:
        self._windows = [item for item in self._windows if item is not window]

    def _register(self, dataset_id: int, columns: list[int] | None, result: Result) -> None:
        """
        登记一份结果，设为当前数据集；来源说明写上用了哪些设置。

        *columns* 是只传了一部分样品时，传进去的各列在原数据集里的位置；结果的来源列号按它换回来。
        """
        try:
            if columns is not None:
                result.dataset.father_idx = [columns[place] if place >= 0 else -1 for place in result.dataset.father_idx]
            new_id = self._session.add_result_dataset(dataset_id, result.dataset, name=result.name,
                                                      same_samples=result.same_samples,
                                                      description=f'{ui_text("compute.source_peaks")} · {result.summary}')
        except Exception as exc:
            self._report_failure('error.peaks_failed', exc)
            return
        self._make_current(new_id)
        self._report_success(ui_text('status.computed', name=self._session.entry(new_id).name))

    @property
    def unsaved(self) -> int:
        """有没输出的修改的窗口有几个。"""
        return sum(window.unsaved for window in self._windows)

    def confirm_exit(self) -> bool:
        """退出程序前逐个问有没输出的修改怎么办，不关窗口；有一个选了不关就停下，返回 False。"""
        return all(window.may_close() for window in list(self._windows))

    def close_all(self) -> None:
        """关掉全部窗口；先用 `confirm_exit` 问过。"""
        for window in list(self._windows):
            window.close_now()
