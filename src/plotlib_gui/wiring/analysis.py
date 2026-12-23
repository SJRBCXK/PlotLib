"""计算窗口和起始点专页的接线。

按数据集和样品范围提供操作候选，转换公式与算子请求，并将试算、诊断及正式计算的结果回填面板。
预览由 Session 的只读接口提供，只有正式计算成功才登记子数据集。
"""

from functools import partial
from typing import Literal

from PySide6.QtCore import QObject, Qt

from plotlib.errors import PlotlibError
from plotlib_gui.errors import DesktopError
from plotlib_gui.forms import compute_request
from plotlib_gui.i18n import ui_text
from plotlib_gui.main_window import MainWindow
from plotlib_gui.panels.compute import ComputeDialog
from plotlib_gui.panels.onset import OnsetDialog
from plotlib_gui.requests import FormulaRowsStep, FormulaStep
from plotlib_gui.session import Session
from plotlib_gui.view_types import ComputeFormValues
from plotlib_gui.views import (
    compute_channel_items, compute_operation_items, compute_preview_values, formula_check_values,
    formula_rows_check_values, onset_diagnosis_error_values, onset_diagnosis_values, point_source_items,
    sample_items,
)
from .common import bring_up, WiringPart


class AnalysisWiring(WiringPart):
    """
    计算窗口和起始点专页。

    计算请求来自窗口草稿，成功登记子数据集后才关闭窗口，试算只回填预览。
    起始点专页的单条诊断只读、就地回填；批量预览和创建沿用计算窗口的链路。
    """

    def __init__(self, session: Session, window: MainWindow, parent: QObject):
        super().__init__(session, window, parent)
        # 开着的计算窗口和起始点专页 → 父数据集（同一数据集可开多个）
        self._compute_dialogs: dict[ComputeDialog | OnsetDialog, int] = {}
        window.dataset_list.compute_requested.connect(self.open_compute)
        window.dataset_list.samples_compute_requested.connect(self.open_compute)
        window.compute_requested.connect(self._open_current_compute)            # 「分析」菜单：载荷是页签
        window.compute_operation_requested.connect(                             # 快捷栏：载荷是计算登记名
            lambda name: self._open_current_compute('operation', name))
        window.onset_requested.connect(self._open_current_onset)               # 「分析」菜单：起始点专页

    def refresh_dialogs(self) -> None:
        """数据集目录变了：父数据集没了就关掉窗口；还在就只换来源名（数据集的内容不会变，草稿和预览照旧有效），
        裁行偏移的点结果候选跟着目录更新（新算出、改名、删掉的点结果）。"""
        for compute_dialog, dataset_id in list(self._compute_dialogs.items()):
            if dataset_id in self._session.datasets:
                compute_dialog.set_dataset_name(self._dataset_label(dataset_id))
                if isinstance(compute_dialog, ComputeDialog):
                    compute_dialog.set_point_sources(point_source_items(self._session, dataset_id))
            else:
                compute_dialog.reject()

    def _open_current_compute(self, mode: Literal['operation', 'formula'], operation: str | None = None) -> None:
        """「分析」菜单和快捷栏的入口：按目录当前选中的数据集、全部样品打开计算窗口；没有选中时不打开。"""
        dataset_id = self._window.dataset_list.current_id()
        if dataset_id is not None and dataset_id in self._session.datasets:
            self.open_compute(dataset_id, mode=mode, operation=operation)

    def open_compute(self, dataset_id: int, samples: list[int] | None = None, *,
                      mode: Literal['operation', 'formula'] = 'operation', operation: str | None = None,
                      ) -> ComputeDialog:
        """打开绑定父数据集及样品范围的计算窗口。

        Parameters
        ----------
        dataset_id : int
            已登记的父数据集编号。
        samples : list of int or None, optional
            目录顺序中的实际样品号。省略时使用全部样品。
        mode : {'operation', 'formula'}, default: 'operation'
            打开时显示的计算页签。
        operation : str or None, optional
            内置计算页预选的登记方法名。未登记的名称由面板忽略。

        Returns
        -------
        ComputeDialog
            已初始化并显示的计算窗口。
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
        bring_up(dialog)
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
        bring_up(dialog)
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
