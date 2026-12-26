"""分组方案与编组工作台的接线。

每个主窗口复用一个编组工作台，按数据集和方案绑定有序配置草稿。
分组的登记和修改由 Session 执行，数值预览通过总装注入的 ``open_view`` 回调进入数据集工作台。
"""

import copy
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import cast

from PySide6.QtCore import QObject, Qt

from plotlib.group import GroupBuilder
from plotlib_gui.i18n import ui_count, ui_text
from plotlib_gui.main_window import MainWindow
from plotlib_gui.panels.reorder import GroupWorkbenchDialog
from plotlib_gui.session import Session
from plotlib_gui.view_types import GroupConfigValues
from plotlib_gui.views import group_planner, sample_items
from .common import bring_up, preview_source, scheme_name, WiringPart


@dataclass
class _Binding:
    """编组工作台绑定的数据集和方案。"""

    dataset_id: int
    scheme: str | None                                      # None 表示首次保存才建方案
    base: dict[str, dict] = field(default_factory=dict)     # 载入时这套方案的分组配置，保存时交给 Session 核对

    @property
    def target(self) -> tuple[int, str | None]:
        """``(数据集编号, 方案名)``。"""
        return self.dataset_id, self.scheme


class GroupWiring(WiringPart):
    """
    组目录的动作和编组工作台。

    Parameters
    ----------
    open_view : callable
        ``(数据集编号, 样品号列表)``，打开只读的数据集工作台，「查看数值」用。
    """

    def __init__(self, session: Session, window: MainWindow, parent: QObject, *,
                 open_view: Callable[[int, list[int]], object]):
        super().__init__(session, window, parent)
        self._open_view = open_view
        self._workbench: GroupWorkbenchDialog | None = None    # 唯一的编组工作台
        self._bound: _Binding | None = None                    # 它绑定的数据集和方案，没开时为 None
        # 「样品」文件夹的动作：参数是所属数据集和按目录顺序去重的样品号
        window.dataset_list.samples_preview_requested.connect(self._preview_samples)
        window.dataset_list.samples_group_requested.connect(self._group_samples)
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

    def refresh_dataset(self) -> None:
        """数据集目录变了：改名只换标题、草稿不动；绑定的数据集没了就先清空失效的草稿再关窗（不再询问）。"""
        if self._workbench is not None and self._bound is not None:
            dataset_id = self._bound.dataset_id
            if dataset_id in self._session.datasets:
                self._workbench.set_dataset(dataset_id, self._dataset_label(dataset_id))
            else:
                self.close_workbench()

    def refresh_scheme(self, dataset_id: int | None) -> None:
        """分组变了：绑定的方案被删了就关窗（还没建方案的草稿不算）；没有改动时跟着别处的修改重读，
        有改动时不动草稿，保存时由底稿拦下。"""
        entry = self._session.datasets.get(dataset_id) if dataset_id is not None else None
        bound = self._bound
        if self._workbench is not None and entry is not None and bound is not None and dataset_id == bound.dataset_id:
            if bound.scheme is not None and bound.scheme not in entry.schemes:
                self.close_workbench()
            elif not self._workbench.has_changes():
                self._load_workbench_groups()

    @property
    def unsaved(self) -> int:
        """没保存的草稿有几份：至多一份。"""
        return int(self._workbench is not None and self._workbench.has_changes())

    def confirm_exit(self) -> bool:
        """退出程序前：有没保存的草稿时提到最前问一次，返回能否退出。这里只问不关。"""
        if self._workbench is None or not self._workbench.has_changes():
            return True
        bring_up(self._workbench)
        return self._workbench.confirm_discard()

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
        if self._bound is None or self._bound.target != (dataset_id, scheme):
            if not workbench.confirm_discard():
                bring_up(workbench)
                return
            if self._bound is None or dataset_id != self._bound.dataset_id:
                dataset = entry.dataset
                workbench.set_dataset(dataset_id, self._dataset_label(dataset_id))
                workbench.set_samples(sample_items(dataset))
                workbench.set_natural_order(GroupBuilder(dataset).natural_order())
                workbench.set_group_planner(group_planner(dataset))     # 工作台调用时传草稿里的组名
                workbench.set_preview_source(*preview_source(dataset))
            workbench.set_scheme(scheme)        # 先绑数据集再绑方案：换数据集时工作台会清掉旧绑定
            self._bound = _Binding(dataset_id, scheme)
            self._load_workbench_groups()
        workbench.select_group(name)
        bring_up(workbench)

    def _load_workbench_groups(self) -> None:
        """载入所绑定方案的有序配置，并保存底稿供下一次保存校验。"""
        bound = self._bound
        if self._workbench is None or bound is None:
            return
        schemes = self._session.entry(bound.dataset_id).schemes
        bound.base = schemes[bound.scheme].to_config() if bound.scheme is not None else {}
        self._workbench.set_groups(cast(GroupConfigValues, copy.deepcopy(bound.base)))

    def close_workbench(self) -> None:
        """丢掉草稿直接关窗，不再询问：绑定的数据集或方案没了，或退出程序时已经问过。"""
        if self._workbench is not None:
            self._workbench.set_dataset(None, "")
            self._workbench.reject()

    def _forget_workbench(self, _result: int = 0) -> None:
        """编组工作台关闭后清除其窗口与绑定记录。"""
        self._workbench = None
        self._bound = None

    def _save_scheme(self, dataset_id: int, scheme: str | None, config: object) -> None:
        """一次保存工作台提交的完整配置。

        方案名为 ``None`` 时，在同一次会话操作中创建方案并写入分组。成功后工作台回读已保存的配置，
        保留仍存在的选中组，新方案也会在目录中定位。校验失败时保留草稿和底稿供用户修正。
        """
        groups = dict(cast(GroupConfigValues, config))
        try:
            if scheme is None:
                saved = self._session.add_scheme(dataset_id, config=groups, scheme_name=scheme_name)
            else:
                base = {} if self._bound is None else self._bound.base
                self._session.replace_groups(dataset_id, groups, base=base, scheme=scheme)
                saved = scheme
        except Exception as exc:
            self._report_failure('error.group_failed', exc)
            return
        # Session 先发了分组通知，那时草稿还算有改动、没有重读；这里按保存结果回读并更新底稿
        if self._workbench is not None and self._bound is not None and self._bound.target == (dataset_id, scheme):
            self._bound.scheme = saved
            self._workbench.set_scheme(saved)
            self._load_workbench_groups()
        if scheme is None:
            self._select_scheme(dataset_id, saved)
        self._report_success(ui_text('status.groups_saved', dataset=self._dataset_label(dataset_id)))

    def _add_scheme(self, dataset_id: int) -> None:
        """新建一套空方案，目录定位到它。"""
        try:
            name = self._session.add_scheme(dataset_id, scheme_name=scheme_name)
        except Exception as exc:
            self._report_failure('error.group_failed', exc)
            return
        self._select_scheme(dataset_id, name)
        self._report_success(ui_text('status.scheme_added', name=name))

    def _copy_scheme(self, dataset_id: int, source: str) -> None:
        """复制一套方案，目录定位到复制出的新方案。"""
        try:
            name = self._session.add_scheme(dataset_id, copy_from=source, scheme_name=scheme_name)
        except Exception as exc:
            self._report_failure('error.group_failed', exc)
            return
        self._select_scheme(dataset_id, name)
        self._report_success(ui_text('status.scheme_copied', source=source, name=name))

    def _rename_scheme(self, dataset_id: int, old: str, new: str) -> None:
        """给方案改名，目录定位到新名字；工作台绑着这套方案时跟着用新名，草稿保留。"""
        name = new.strip()      # 和 Session 的规则一致：去掉首尾空白
        follow = self._bound if self._bound is not None and self._bound.target == (dataset_id, old) else None
        if follow is not None:      # Session 提交后先发通知，绑定要先换成新名，免得被当成方案删掉而关窗
            follow.scheme = name
        try:
            self._session.rename_scheme(dataset_id, old, new)
        except Exception as exc:
            if follow is not None:
                follow.scheme = old
            self._report_failure('error.group_failed', exc)
            return
        if follow is not None and self._workbench is not None:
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
        if self._workbench is not None and self._bound is not None and self._bound.target == (dataset_id, scheme):
            self._workbench.preselect_samples(samples)

    def _delete_groups(self, dataset_id: int, scheme: str, names: list[str]) -> None:
        """一次删除一套方案里的一组或几组（前端已确认过），只通知一次。"""
        try:
            self._session.delete_groups(dataset_id, names, scheme=scheme)
        except Exception as exc:
            self._report_failure('error.group_failed', exc)
            return
        self._report_success(ui_count('status.groups_deleted', len(set(names))))
