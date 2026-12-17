"""编辑数据裁剪的 X 范围与偏移，将计算交给接线层。"""

from collections.abc import Sequence
from math import isfinite

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QCheckBox, QWidget

from plotlib_gui.i18n import ui_text
from plotlib_gui.panels.form_fields import ChoiceField, NumberField, XRangeField, blocked_signals
from plotlib_gui.theme.qt_theme import FormGrid, make_label, plain_tooltip
from plotlib_gui.view_types import ComputeParameterValue, OffsetBySample, PointSourceItem


class SliceFields(QObject):
    """收集闭区间和偏移，保留候选选择与已保存的偏移快照。"""

    changed = Signal()

    def __init__(self, parent: QWidget, form: FormGrid):
        super().__init__(parent)
        self._visible = False
        self._sources: dict[int, PointSourceItem] = {}
        self._snapshot: OffsetBySample | None = None
        self.span = XRangeField(ui_text("compute.slice_unbounded"))
        self.start, self.stop = self.span.start, self.span.stop
        span_label = make_label(ui_text("compute.slice_span"), "label")
        form.add_row(span_label, self.span)

        self.mode = ChoiceField()
        self._set_mode("none")
        mode_label = make_label(ui_text("compute.slice_offset_mode"), "label")
        form.add_row(mode_label, self.mode)
        self.number = NumberField("0")
        number_label = make_label(ui_text("compute.param_offset"), "label")
        form.add_row(number_label, self.number)
        self._no_points = make_label(ui_text("compute.slice_no_points"), "status")
        self._no_points.setWordWrap(True)
        form.add_span(self._no_points)
        self.dataset = ChoiceField()
        self.dataset.setPlaceholderText("—")
        dataset_label = make_label(ui_text("compute.slice_point_source"), "label")
        form.add_row(dataset_label, self.dataset)
        self.channel = ChoiceField()
        self.channel.setPlaceholderText("—")
        channel_label = make_label(ui_text("compute.slice_point_channel"), "label")
        form.add_row(channel_label, self.channel)
        self.align = QCheckBox(ui_text("compute.slice_align"))
        self.align.setChecked(True)
        form.add_span(self.align)
        self.hint = make_label("", "status")
        self.hint.setWordWrap(True)
        form.add_span(self.hint)
        self._always = (span_label, self.span, mode_label, self.mode, self.align)
        self._number_row = (number_label, self.number)
        self._point_rows = (dataset_label, self.dataset, channel_label, self.channel)
        self.span.changed.connect(self._change)
        self.number.textChanged.connect(self._change)
        self.mode.currentIndexChanged.connect(self._change)
        self.dataset.currentIndexChanged.connect(self._change_dataset)
        self.channel.currentIndexChanged.connect(self._change)
        self.align.toggled.connect(self._change)
        self.set_visible(False)

    def _set_mode(self, mode: str):
        modes = ["none", "number", "points"]
        if self._snapshot is not None:
            modes.append("by_sample")
        self.mode.set_choices([(ui_text(f"compute.slice_offset_{key}"), key) for key in modes], mode)

    def _set_dataset(self, dataset: int | None):
        self.dataset.set_choices([(item["name"], item["id"]) for item in self._sources.values()], dataset,
                                 ui_text("compute.slice_source_unavailable") if dataset is not None else None)
        self.dataset.setToolTip(plain_tooltip(self.dataset.currentText()))

    def _set_channels(self, channel: int | None, *, keep_missing: bool = False):
        source = self._sources.get(self.dataset.currentData())
        channels = source["channels"] if source is not None else []
        selected = channel if channel in channels or (keep_missing and channel is not None) else next(iter(channels), None)
        missing = ui_text("compute.slice_channel_unavailable") if selected is not None and selected not in channels else None
        self.channel.set_choices([(f"c{value}", value) for value in channels], selected, missing)

    def set_sources(self, items: Sequence[PointSourceItem], *, reset: bool = False):
        """刷新候选。仅改名时保留预览，已选来源失效时撤销预览并保留原选择供用户确认。"""
        sources: dict[int, PointSourceItem] = {
            item["id"]: {**item, "channels": item["channels"].copy()} for item in items if item["channels"]
        }
        if not reset and list(sources.values()) == list(self._sources.values()):
            return
        previous = self.values()
        dataset, channel = (None, None) if reset else (self.dataset.currentData(), self.channel.currentData())
        self._sources = sources
        self._set_dataset(dataset if dataset is not None else next(iter(self._sources), None))
        self._set_channels(channel, keep_missing=dataset is not None)
        self.set_visible(self._visible)
        if self.values() != previous:
            self.changed.emit()

    def set_visible(self, visible: bool):
        self._visible = visible
        mode = self.mode.currentData()
        for widget in self._always:
            widget.setVisible(visible)
        for widget in self._number_row:
            widget.setVisible(visible and mode == "number")
        for widget in self._point_rows:
            widget.setVisible(visible and mode == "points")
        no_points = mode == "points" and not self._sources
        self._no_points.setVisible(visible and no_points)
        self.dataset.setEnabled(bool(self._sources))
        self.channel.setEnabled(self.dataset.has_enabled_selection())
        low, high = self.start.number(), self.stop.number()
        invalid_span = low is not None and high is not None and low > high
        self.hint.setVisible(visible and (not no_points or invalid_span))
        self.hint.setToolTip("")
        if invalid_span:
            self.hint.setText(ui_text("compute.slice_invalid_span"))
        elif mode == "by_sample" and self._snapshot is not None:
            values = self._snapshot["values"]
            self.hint.setText(ui_text("compute.slice_snapshot", count=len(values)))
            details = [f"{sample} · {value if value is not None else ui_text('compute.slice_offset_missing')}"
                       for sample, value in values]
            self.hint.setToolTip(plain_tooltip("\n".join(details)))
        else:
            self.hint.setText(ui_text("compute.slice_hint"))

    def _change(self):
        self.set_visible(self._visible)
        self.changed.emit()

    def _change_dataset(self):
        self.dataset.setToolTip(plain_tooltip(self.dataset.currentText()))
        self._set_channels(self.channel.currentData())
        self._change()

    def set_values(self, params: dict[str, ComputeParameterValue]):
        """回填范围、对齐和偏移，保留快照的按样品数值及可选来源。"""
        span = params.get("span")
        low, high = span if isinstance(span, list) else (None, None)
        align = params.get("align", True)
        offset = params.get("offset", 0.0)
        self._snapshot = None
        with blocked_signals(self.start, self.stop, self.number, self.align):
            self.start.set_number(low)
            self.stop.set_number(high)
            self.align.setChecked(bool(align))
            if isinstance(offset, dict) and offset["kind"] == "points":
                self._set_dataset(offset["dataset"])
                self._set_channels(offset["channel"], keep_missing=True)
                self._set_mode("points")
            elif isinstance(offset, dict) and offset["kind"] == "by_sample":
                self._snapshot = {"kind": "by_sample", "values": [item.copy() for item in offset["values"]]}
                if "source" in offset:
                    self._snapshot["source"] = offset["source"].copy()
                self._set_mode("by_sample")
            else:
                number = float(offset) if isinstance(offset, (int, float)) else 0.0
                self.number.set_number(number)
                self._set_mode("number" if number else "none")
        self._change()

    def values(self) -> dict[str, ComputeParameterValue] | None:
        """返回可提交的裁行参数，输入尚未完整时返回 None。"""
        bounds = self.span.bounds()
        if bounds is None:
            return None
        mode = self.mode.currentData()
        offset: ComputeParameterValue = 0.0
        if mode == "number":
            number = self.number.number()
            if number is None or not isfinite(number):
                return None
            offset = number
        elif mode == "points":
            if not self.dataset.has_enabled_selection() or not self.channel.has_enabled_selection():
                return None
            offset = {"kind": "points", "dataset": self.dataset.currentData(), "channel": self.channel.currentData()}
        elif mode == "by_sample":
            offset = self._snapshot
        span = None if bounds == [None, None] else bounds
        return {"span": span, "offset": offset, "align": self.align.isChecked()}
