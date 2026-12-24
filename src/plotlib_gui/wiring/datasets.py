"""数据集导入、删除、原始文件收集及样品重排与派生的接线。

目录和向导发出目标编号或文件参数，由本模块调用预处理包及 Session。
数据集登记成功后更新目录选择，后续目录和关联窗口的刷新由总装的会话通知协调。
"""

from functools import partial

from PySide6.QtCore import QObject, Qt

from plotlib.group import GroupBuilder
from plotlib_prep import collect, CollectConfig, list_files, write_table
from plotlib_gui.i18n import ui_count, ui_text
from plotlib_gui.main_window import MainWindow
from plotlib_gui.panels.collect import CollectWizard
from plotlib_gui.panels.reorder import ReorderDialog
from plotlib_gui.session import Session
from plotlib_gui.view_types import CollectValues, GroupConfigValues
from plotlib_gui.views import group_planner, sample_items
from .common import bring_up, preview_source, scheme_name, WiringPart


class DatasetWiring(WiringPart):
    """
    数据集目录的动作，收集向导和重排对话框。

    两个对话框发出请求后保持打开；动作成功才由这里 accept()，失败时窗口和草稿留着，用户原位改了再提交。
    """

    def __init__(self, session: Session, window: MainWindow, parent: QObject):
        super().__init__(session, window, parent)
        self._reorder_dialogs: dict[ReorderDialog, int] = {}        # 开着的重排窗口 → 父数据集（同一数据集可开多个）
        window.open_data_requested.connect(self._load)
        window.dataset_list.rename_requested.connect(self._rename_dataset)
        window.dataset_list.delete_requested.connect(self._delete_dataset)
        window.dataset_list.delete_many_requested.connect(self._delete_datasets)
        window.dataset_list.reorder_requested.connect(self._open_reorder)
        window.dataset_list.samples_derive_requested.connect(self._derive_samples)
        window.collect_requested.connect(self._open_collect)

    def refresh_dialogs(self) -> None:
        """数据集目录变了：父数据集还在时保留草稿、更新来源名称，没了就关掉重排窗口。"""
        for dialog, dataset_id in list(self._reorder_dialogs.items()):
            entry = self._session.datasets.get(dataset_id)
            if entry is None:
                dialog.reject()
            else:
                dialog.set_dataset(dataset_id, entry.name)

    def _load(self, path: str, columns_per_sample: int) -> None:
        """导入指定文件，成功后选中新数据集并显示操作摘要。"""
        try:
            dataset_id = self._session.load(path, columns_per_sample)
        except Exception as exc:    # 读文件可能报各种错（找不到、格式、列数），都算导入失败
            self._report_failure('error.import_failed', exc)
            return
        self._make_current(dataset_id)
        self._report_success(ui_text('status.imported', name=self._session.entry(dataset_id).name))

    def _rename_dataset(self, dataset_id: int, name: str) -> None:
        """给数据集改名；目录和开着的窗口靠「数据集变了」的通知换名字。"""
        try:
            self._session.rename_dataset(dataset_id, name)
        except Exception as exc:
            self._report_failure('error.rename_failed', exc)
            return
        self._report_success(ui_text('status.renamed', name=self._session.entry(dataset_id).name))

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
        dialog.set_preview_source(*preview_source(dataset))
        dialog.submit_requested.connect(partial(self._reorder, dialog))
        dialog.finished.connect(lambda _result: self._reorder_dialogs.pop(dialog, None))
        self._reorder_dialogs[dialog] = dataset_id
        bring_up(dialog)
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
                scheme_name=scheme_name,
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
        bring_up(wizard)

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
        """将收集向导当前填写的参数保存为可重复载入的配置。"""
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
