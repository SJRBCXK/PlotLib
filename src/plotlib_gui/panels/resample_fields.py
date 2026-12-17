"""编辑重采样的网格范围、间隔或点数。"""

from math import isfinite

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QWidget

from plotlib_gui.i18n import ui_text
from plotlib_gui.panels.form_fields import ChoiceField, IntegerField, NumberField, XRangeField
from plotlib_gui.theme.qt_theme import FormGrid, make_label
from plotlib_gui.view_types import ComputeParameterValue


class ResampleFields(QObject):
    """收集重采样参数。切换网格方式时保留各输入框的草稿，只提交当前方式使用的值。"""

    changed = Signal()

    def __init__(self, parent: QWidget, form: FormGrid):
        super().__init__(parent)
        self._visible = False
        self.method = ChoiceField([(ui_text(f"compute.resample_method_{key}"), key) for key in ("linear", "bin")])
        self.span = XRangeField(ui_text("common.auto"))
        self.mode = ChoiceField([(ui_text(f"compute.resample_grid_{key}"), key) for key in ("auto", "step", "n")])
        self.step = NumberField(ui_text("compute.resample_step_placeholder"))
        self.n = IntegerField(ui_text("compute.resample_count_placeholder"))
        self._method_label = make_label(ui_text("compute.param_method"), "label")
        self._span_label = make_label(ui_text("compute.slice_span"), "label")
        self._mode_label = make_label(ui_text("compute.resample_grid"), "label")
        self._step_label = make_label("", "label")
        self._n_label = make_label(ui_text("compute.resample_count"), "label")
        for label, field in ((self._method_label, self.method), (self._span_label, self.span),
                             (self._mode_label, self.mode), (self._step_label, self.step), (self._n_label, self.n)):
            form.add_row(label, field)
        self.hint = make_label("", "status")
        self.hint.setWordWrap(True)
        form.add_span(self.hint)
        self.method.currentIndexChanged.connect(self._change)
        self.mode.currentIndexChanged.connect(self._change)
        self.span.changed.connect(self._change)
        self.step.textChanged.connect(self._change)
        self.n.textChanged.connect(self._change)
        self.set_visible(False)

    def set_visible(self, visible: bool):
        self._visible = visible
        mode = self.mode.currentData()
        for widget in (self._method_label, self.method, self._span_label, self.span, self._mode_label, self.mode, self.hint):
            widget.setVisible(visible)
        for widget in (self._step_label, self.step):
            widget.setVisible(visible and mode == "step")
        for widget in (self._n_label, self.n):
            widget.setVisible(visible and mode == "n")
        by_bin = self.method.currentData() == "bin"
        self._step_label.setText(ui_text("compute.resample_bin_width" if by_bin else "compute.resample_step"))
        low, high = self.span.start.number(), self.span.stop.number()
        if low is not None and high is not None and low > high:
            self.hint.setText(ui_text("compute.slice_invalid_span"))
        else:
            self.hint.setText(ui_text("compute.resample_hint_bin" if by_bin else "compute.resample_hint_linear"))

    def _change(self):
        self.set_visible(self._visible)
        self.changed.emit()

    def values(self) -> dict[str, ComputeParameterValue] | None:
        """返回可提交的参数，输入无效时返回 None。自动网格将间隔和点数都留空。"""
        bounds = self.span.bounds()
        if bounds is None:
            return None
        mode = self.mode.currentData()
        step, count = None, None
        if mode == "step":
            step = self.step.number()
            if step is None or not isfinite(step) or step <= 0:
                return None
        elif mode == "n":
            count = self.n.number()
            if count is None or count < 2:
                return None
        return {"span": None if bounds == [None, None] else bounds, "method": self.method.currentData(),
                "step": step, "n": count}
