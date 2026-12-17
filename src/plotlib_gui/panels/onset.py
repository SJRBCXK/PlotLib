"""编辑起始点检测设置，查看单条判定过程，并预览所选范围的结果。"""

from collections.abc import Sequence
from math import ceil, floor, isfinite

import numpy as np
from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QStackedWidget, QTabWidget, QVBoxLayout, QWidget

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure

from plotlib_gui.i18n import ui_count, ui_text
from plotlib_gui.panels.data_views import FilteredNumericPreview, _CheckFilterButton
from plotlib_gui.panels.form_fields import ChoiceField, ComputeXField, IntegerField, NumberField, blocked_signals
from plotlib_gui.panels.plot_style_dialog import scroll_plot_options
from plotlib_gui.theme.item_badge import BADGE_LABEL_ROLE, BadgeLabel, BadgeRowDelegate
from plotlib_gui.theme.qt_theme import (
    ElidedLabel, FormGrid, make_action_button, make_dialog_footer, make_input_row, make_label, make_panel, plain_tooltip,
)
from plotlib_gui.view_types import (
    ChannelItem, ComputeFormValues, ComputeParameterValue, ComputePreviewColumnItem, ComputePreviewValues, ComputeX,
    DatasetOption,
    OnsetDiagnosisErrorValues, OnsetDiagnosisValues, OperationComputeValues, SampleItem,
)

_FIELDS = {
    "integral": (("smooth", "window", "threshold", "locate"), ("baseline", "quiet")),
    "threshold": (("feature", "direction", "h", "baseline"), ("smooth", "hold")),
    "aic": (("smooth", "window", "threshold"), ("baseline", "quiet", "locate")),
    "wavelet": (("direction", "h", "levels"), ("baseline", "wavelet")),
}
_OPTIONS = {
    "direction": ("both", "up", "down"), "feature": ("value", "derivative", "energy"),
    "locate": ("departure", "knee"), "wavelet": ("sym4", "db4", "db6", "coif2", "haar"),
}
_LENGTH_FIELDS = {"baseline", "smooth", "hold", "window"}
_OPTIONAL_NUMBERS = _LENGTH_FIELDS | {"h"}
_FEATURE_AXIS = {"value": "Y", "derivative": "dY/dX", "energy": "Y²", "aic": "AIC", "levels": "N"}
type _ViewRange = tuple[float | None, float | None]


def _labelled_choices(field: ChoiceField, options: dict[int, BadgeLabel], current: int | None):
    field.set_choices([(label.text, id_) for id_, label in options.items()], current)
    field.setToolTip(plain_tooltip(field.currentText()))
    delegate = field.itemDelegate()
    assert isinstance(delegate, BadgeRowDelegate)
    delegate.fit_badges(options.values())
    for row, label in enumerate(options.values()):
        field.setItemData(row, label, BADGE_LABEL_ROLE)
        field.setItemData(row, plain_tooltip(label.text), Qt.ItemDataRole.ToolTipRole)


def _badge_choice() -> ChoiceField:
    field = ChoiceField()
    field.setObjectName("computeXChannel")
    field.setItemDelegate(BadgeRowDelegate(field))
    field.currentTextChanged.connect(lambda label: field.setToolTip(plain_tooltip(label)))
    return field


def _axis_limits(values: np.ndarray, visible: np.ndarray) -> tuple[float, float]:
    """按视窗内的有限值缩放，并留出边距。区间全为缺测时使用全段的有限值。"""
    finite = np.isfinite(values)
    selected = values[visible & finite]
    if not selected.size:
        selected = values[finite]
    if not selected.size:
        return -0.5, 0.5
    low, high = float(selected.min()), float(selected.max())
    pad = 0.05 * high - 0.05 * low if low < high else 0.05 * abs(low) or 0.05
    bottom, top = low - pad, high + pad
    return (bottom if isfinite(bottom) else low), (top if isfinite(top) else high)


def _onset_view(diagnosis: OnsetDiagnosisValues) -> tuple[float, float] | None:
    """按行序尽量将起点放在视窗三分之一处，返回按数值递增的边界。"""
    x, onset = diagnosis["x"], diagnosis["onset"]
    if onset is None or len(x) < 2 or x[0] == x[-1]:
        return None
    direction = 1 if x[0] < x[-1] else -1
    low, high = sorted((x[0], x[-1]))
    quiet = diagnosis["quiet"]
    quiet_start = quiet[0 if direction > 0 else -1] if quiet else onset
    span = high - low
    dx = span / (len(x) - 1)
    minimum = max(0.01 * span, 4 * dx)
    width = max(direction * (onset - quiet_start), minimum)
    available_before = max(0.0, direction * (onset - x[0]))
    available_after = max(0.0, direction * (x[-1] - onset))

    before = min(width, available_before)
    after = min(available_after, max(2 * before, 8 * dx) if before else 2 * minimum)
    # 末端空间受限时也缩短起点前的视窗，靠近边界时保留辨认曲线所需的点距。
    if available_after:
        before = min(before, max(after / 2, 4 * dx))
    else:
        before = min(available_before, minimum)
    start, stop = sorted((onset - direction * before, onset + direction * after))
    start, stop = max(low, start), min(high, stop)
    return (start, stop) if start < stop else None


class _DiagnosisPlot(FigureCanvasQTAgg):
    """只绘制已投影的曲线和标记，保留 X 行序和特征曲线中的断点。"""

    def __init__(self):
        figure = Figure(facecolor="#f8fafc")
        super().__init__(figure)
        self.signal_axes, self.feature_axes = figure.subplots(2, 1, sharex=True)
        figure.subplots_adjust(left=0.15, right=0.97, bottom=0.18, top=0.95, hspace=0.24)
        self._x = np.empty(0)
        self._series = (np.empty(0), np.empty(0))
        self.setMinimumHeight(185)
        self.setAccessibleName(ui_text("onset.diagnosis"))

    def set_values(self, values: OnsetDiagnosisValues, view_range: _ViewRange):
        """缓存完整判定曲线，画出标记并恢复这个诊断对象的显示范围。"""
        self._x = np.asarray(values["x"])
        self._series = (np.asarray(values["y"]), np.asarray(values["feature"]))
        for axes in (self.signal_axes, self.feature_axes):
            axes.clear()
            axes.set_facecolor("#f8fafc")
            axes.set_axisbelow(True)
            axes.grid(color="#e5e7eb", linewidth=0.7)
            axes.tick_params(colors="#475569", labelsize=8, length=3, pad=2)
            for side, spine in axes.spines.items():
                spine.set_color("#64748b")
                spine.set_visible(side in ("left", "bottom"))
        self.signal_axes.set_ylabel("Y", color="#475569", fontsize=9)
        self.feature_axes.set_ylabel(_FEATURE_AXIS[values["feature_kind"]], color="#475569", fontsize=9)
        if quiet := values["quiet"]:
            self.signal_axes.axvspan(*quiet, color="#e2e8f0", linewidth=0)
        if band := values["band"]:
            low, high = band
            if low is not None and high is not None:
                self.feature_axes.axhspan(low, high, color="#dbeafe", linewidth=0, alpha=0.6)
            for boundary in band:
                if boundary is not None:
                    self.feature_axes.axhline(boundary, color="#93a8c4", linewidth=0.9)
        if values["level"] is not None:
            self.feature_axes.axhline(values["level"], color="#64748b", linewidth=0.9, linestyle=":")
        self.signal_axes.plot(self._x, self._series[0], color="#1e40af", linewidth=1.1)
        drawstyle = "steps-post" if values["feature_kind"] == "levels" else "default"
        self.feature_axes.plot(self._x, self._series[1], color="#1e40af", linewidth=1.1, drawstyle=drawstyle)
        detected, onset = values["detected"], values["onset"]
        for axes in (self.signal_axes, self.feature_axes):
            if detected is not None and detected != onset:
                axes.axvline(detected, color="#64748b", linewidth=1.1, linestyle="--")
            if onset is not None:
                axes.axvline(onset, color="#0f172a", linewidth=1.3)
        if not self.set_display_range(*view_range):
            self.set_display_range(None, None)

    def set_display_range(self, start: float | None, stop: float | None) -> bool:
        """按数值边界切出视窗，调整两张图的纵轴，递减 X 保留行序。"""
        x = self._x
        visible = np.ones(x.shape, dtype=bool)
        if x.size > 1 and x[0] != x[-1]:
            low, high = sorted((float(x[0]), float(x[-1])))
            lower = low if start is None else start
            upper = high if stop is None else stop
            if lower >= upper or upper < low or lower > high:
                return False
            visible = (x >= lower) & (x <= upper)
            limits = (lower, upper) if x[0] < x[-1] else (upper, lower)
            self.feature_axes.set_xlim(*limits)
        for axes, series in zip((self.signal_axes, self.feature_axes), self._series):
            axes.set_ylim(*_axis_limits(series, visible))
        self.draw_idle()
        return True


class OnsetDialog(QDialog):
    """共用检测参数的单条诊断和批量预览，显示范围只用于重画缓存曲线。"""

    scope_changed = Signal(int, object)  # 数据集编号、有序样品列表或 None。
    diagnosis_requested = Signal(object)  # 单样品、单 Y 通道的 ComputeFormValues。
    preview_requested = Signal(object)
    create_requested = Signal(object)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("onsetDialog")
        self.setProperty("role", "formDialog")
        self.setWindowTitle(ui_text("onset.window"))
        self.setMinimumSize(800, 490)
        self.resize(1000, 630)
        self._dataset_id: int | None = None
        self._sample_labels: dict[int, BadgeLabel] = {}
        self._channel_labels: dict[int, BadgeLabel] = {}
        self._confirmed: ComputeFormValues | None = None
        self._busy = False
        self._invalid_field: QWidget | None = None
        self._view_curve: tuple[int | None, int | None, int | None, ComputeX] | None = None
        self._view_range: _ViewRange = (None, None)
        self._auto_focus = True
        self._focus_range: tuple[float, float] | None = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(300)
        self._timer.timeout.connect(self._request_diagnosis)

        self._source = ElidedLabel()
        self._source.setObjectName("dataPreviewName")
        self._source.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        heading = QHBoxLayout()
        heading.setSpacing(16)
        heading.addWidget(make_label(ui_text("onset.window"), "heading"))
        heading.addWidget(self._source, 1)

        settings = make_panel("onsetSettings")
        settings.setProperty("role", "section")
        settings_layout = QVBoxLayout(settings)
        settings_layout.setContentsMargins(0, 0, 0, 0)
        self._settings_scroll = scroll_plot_options(self._settings())
        settings_layout.addWidget(self._settings_scroll)
        settings.setMinimumWidth(320)
        self._tabs = QTabWidget()
        self._tabs.setProperty("role", "figureEditTabs")
        self._tabs.addTab(self._diagnostic_page(), ui_text("onset.diagnosis"))
        self._tabs.addTab(self._results_page(), ui_text("onset.results"))
        body = QHBoxLayout()
        body.setSpacing(16)
        body.addWidget(settings, 4)
        body.addWidget(self._tabs, 7)

        close = make_action_button(ui_text("common.close"))
        close.clicked.connect(self.reject)
        self._preview_button = make_action_button(ui_text("onset.preview"))
        self._preview_button.clicked.connect(self._request_preview)
        self._create_button = make_action_button(ui_text("compute.create"), primary=True)
        self._create_button.clicked.connect(self._request_create)
        footer, actions = make_dialog_footer()
        actions.addStretch(1)
        for button in (close, self._preview_button, self._create_button):
            actions.addWidget(button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)
        layout.addLayout(heading)
        layout.addLayout(body, 1)
        layout.addWidget(footer)
        self._scope.selection_changed.connect(self._change_scope)
        self._channels.selection_changed.connect(self._change_channels)
        self._x.currentIndexChanged.connect(self._change_channels)
        self._algorithm.currentIndexChanged.connect(self._change_algorithm)
        self._diagnostic_sample.currentIndexChanged.connect(self._refresh_diagnosis)
        self._diagnostic_y.currentIndexChanged.connect(self._refresh_diagnosis)
        self._change_algorithm()

    def _settings(self) -> QWidget:
        settings = QWidget()
        self._scope = _CheckFilterButton[int](ui_text("data_preview.all_samples"),
                                              "data_preview.filter_none_samples", ui_text("onset.scope"))
        self._channels = _CheckFilterButton[int](
            ui_text("data_preview.all_channels"), "data_preview.filter_none_channels", ui_text("compute.channels"),
            select_all_by_default=False,
        )
        self._x = ComputeXField()
        self._algorithm = ChoiceField([(ui_text(f"onset.algorithm_{name}"), name) for name in _FIELDS])
        form = FormGrid()
        form.add_row(ui_text("onset.scope"), self._scope)
        form.add_row(ui_text("compute.x"), self._x)
        form.add_row(ui_text("compute.channels"), self._channels)
        form.add_row(ui_text("onset.algorithm"), self._algorithm)
        self._fields: dict[str, dict[str, ChoiceField | NumberField | IntegerField]] = {}
        self._parameter_labels: dict[str, dict[str, QLabel]] = {}
        self._more_buttons: dict[str, QPushButton] = {}
        for algorithm, (common, advanced) in _FIELDS.items():
            fields = {name: self._parameter_field(algorithm, name) for name in (*common, *advanced)}
            labels = {name: make_label(ui_text(f"onset.param_{name}"), "label") for name in fields}
            self._fields[algorithm] = fields
            self._parameter_labels[algorithm] = labels
            for name in common:
                form.add_row(labels[name], fields[name])
            more = make_action_button(ui_text("onset.more"), compact=True)
            more.setCheckable(True)
            more.clicked.connect(self._sync_parameter_rows)
            self._more_buttons[algorithm] = more
            form.add_row(None, more, stretch_field=False)
            for name in advanced:
                form.add_row(labels[name], fields[name])
        self._length_hint = make_label(ui_text("onset.length_units"), "status")
        self._length_hint.setWordWrap(True)
        layout = QVBoxLayout(settings)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)
        layout.addLayout(form)
        layout.addWidget(self._length_hint)
        layout.addStretch(1)
        return settings

    def _parameter_field(self, algorithm: str, name: str) -> ChoiceField | NumberField | IntegerField:
        if name in _OPTIONS:
            choice = ChoiceField([(ui_text(f"onset.option_{option}") if name != "wavelet" else option, option)
                                  for option in _OPTIONS[name]])
            choice.currentIndexChanged.connect(self._draft_changed)
            return choice
        if name == "levels":
            field = IntegerField("")
            field.set_number(6)
            field.textChanged.connect(self._draft_changed)
            return field
        placeholder = ""
        if name in _LENGTH_FIELDS or name == "h":
            placeholder = ui_text("common.auto")
        if algorithm in ("integral", "aic") and name in ("smooth", "window"):
            placeholder = ui_text("onset.default_points", count=11 if name == "smooth" else 10)
        number = NumberField(placeholder)
        number.setToolTip(plain_tooltip(placeholder))
        number.set_number({"quiet": 1.0, "threshold": 5.0}.get(name))
        number.textChanged.connect(self._draft_changed)
        return number

    def _diagnostic_page(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)
        self._diagnostic_sample = _badge_choice()
        self._diagnostic_y = _badge_choice()
        sample_label = make_label(ui_text("common.sample"), "label")
        sample_label.setBuddy(self._diagnostic_sample)
        channel_label = make_label(ui_text("common.channel"), "label")
        channel_label.setBuddy(self._diagnostic_y)
        controls = FormGrid(horizontal_spacing=8)
        controls.add_row(sample_label, make_input_row((self._diagnostic_sample, 1), (channel_label, 0),
                                                      (self._diagnostic_y, 1)))
        controls.add_row(ui_text("onset.display_range"), self._view_controls())
        self._chart = _DiagnosisPlot()
        self._chart_empty = make_label(ui_text("onset.choose_channels"), "empty")
        self._chart_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._chart_empty.setWordWrap(True)
        self._chart_content = QStackedWidget()
        self._chart_content.addWidget(self._chart_empty)
        self._chart_content.addWidget(self._chart)
        self._axes_summary = make_label("", "status")
        self._axes_summary.setWordWrap(True)
        self._diagnostic_status = make_label("", "status")
        self._diagnostic_status.setWordWrap(True)
        self._diagnostic_status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addLayout(controls)
        self._range_status = make_label(ui_text("onset.range_invalid"), "status")
        self._range_status.setProperty("level", "error")
        self._range_status.setWordWrap(True)
        self._range_status.hide()
        layout.addWidget(self._range_status)
        layout.addWidget(self._chart_content, 1)
        layout.addWidget(self._axes_summary)
        layout.addWidget(self._diagnostic_status)
        return panel

    def _view_controls(self) -> QWidget:
        self._range_controls = QWidget()
        start, stop = self._range_fields = (NumberField(ui_text("common.auto")), NumberField(ui_text("common.auto")))
        for field, key in zip(self._range_fields, ("onset.range_start", "onset.range_stop")):
            field.setAccessibleName(ui_text(key))
            field.editingFinished.connect(self._apply_view_range)
            field.installEventFilter(self)
        self._focus_onset = make_action_button(ui_text("onset.focus_onset"), compact=True)
        self._focus_onset.clicked.connect(self._focus_view)
        self._full_range = make_action_button(ui_text("onset.full_range"), compact=True)
        self._full_range.clicked.connect(self._show_full_range)
        layout = QVBoxLayout(self._range_controls)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(make_input_row(
            (start, 1), (make_label("–", "label"), 0), (stop, 1), (self._focus_onset, 0), (self._full_range, 0),
        ))
        return self._range_controls

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """在诊断图范围输入框上消耗垂直滚轮事件。"""
        if (isinstance(event, QWheelEvent) and isinstance(watched, NumberField)
                and watched in self._range_fields and self._range_controls.isEnabled()):
            delta = event.angleDelta().y()
            if delta:
                ticks = max(1, abs(delta) // 120)
                self._scroll_view_range(
                    self._range_fields.index(watched), ticks if delta > 0 else -ticks,
                    bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier),
                )
                event.accept()
                return True
        return super().eventFilter(watched, event)

    def _scroll_view_range(self, side: int, ticks: int, fine: bool):
        x = self._chart._x
        low, high = sorted((float(x[0]), float(x[-1])))
        by_index = self._x.currentData() == "index"
        dx = 1.0 if by_index else (high - low) / (len(x) - 1)
        if not isfinite(dx) or dx <= 0:
            return

        start, stop = self._view_range
        lower = low if start is None else start
        upper = high if stop is None else stop
        if side == 0:
            current, minimum, maximum = lower, low, min(high, upper - dx)
        else:
            current, minimum, maximum = upper, max(low, lower + dx), high
        if by_index:
            minimum, maximum = ceil(minimum), floor(maximum)
        if minimum > maximum:
            return

        steps = 1.0 if fine else (upper - lower) * 0.05 / dx
        step = max(1, round(steps)) * dx if isfinite(steps) else float("inf")
        value = min(max(current + ticks * step, minimum), maximum)
        if by_index:
            value = round(value)
        if value == current:
            return
        label = str(int(value)) if by_index else format(value, ".6g")
        # 窗口很窄时，六位有效数字可能把边界舍入到另一侧或吞掉当前步长。
        rounded = float(label)
        if not minimum <= rounded <= maximum or rounded == current or (rounded > current) != (value > current):
            label = str(value)
        other = self._range_fields[1 - side]
        other_value = self._view_range[1 - side]
        if not other.input_complete() or other.number() != other_value:
            other.set_number(other_value)
        field = self._range_fields[side]
        field.setText(label)
        field.setCursorPosition(0)
        self._apply_view_range()

    def _apply_view_range(self):
        start, stop = self._range_fields
        bounds = (start.number(), stop.number())
        valid = all(field.input_complete() for field in self._range_fields)
        valid = valid and all(bound is None or isfinite(bound) for bound in bounds)
        if valid and self._chart.set_display_range(*bounds):
            self._view_range = bounds
            self._auto_focus = False
            self._range_status.hide()
        else:
            self._range_status.show()

    def _focus_view(self):
        if self._focus_range is not None:
            self._fill_focus_range(self._focus_range)
            self._apply_view_range()

    def _fill_focus_range(self, bounds: tuple[float, float]) -> tuple[float, float]:
        start, stop = (format(bound, ".6g") for bound in bounds)
        if float(start) >= float(stop):
            start, stop = map(str, bounds)
        for field, label in zip(self._range_fields, (start, stop)):
            field.setText(label)
            field.setCursorPosition(0)
        return float(start), float(stop)

    def _show_full_range(self):
        self._auto_focus = False
        self._reset_view()
        self._chart.set_display_range(None, None)

    def _reset_view(self):
        for field in self._range_fields:
            field.clear()
        self._view_range = (None, None)
        self._range_status.hide()

    def _results_page(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)
        self._result = FilteredNumericPreview(self, show_nan=True, precision=6, compact_filters=True)
        self._result.table.horizontalHeader().setDefaultSectionSize(184)
        filters = QHBoxLayout()
        filters.setSpacing(8)
        for key, field in (("common.sample", self._result.sample), ("common.channel", self._result.channel)):
            form = FormGrid()
            form.add_row(ui_text(key), field)
            filters.addLayout(form, 1)
        self._result_empty = make_label(ui_text("onset.preview_hint"), "empty")
        self._result_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._result_empty.setWordWrap(True)
        self._results_content = QStackedWidget()
        self._results_content.addWidget(self._result_empty)
        self._results_content.addWidget(self._result.table)
        self._result_status = make_label("", "status")
        self._result_status.setWordWrap(True)
        self._result_status.hide()
        self._result.refreshed.connect(self._sync_results)
        layout.addLayout(filters)
        layout.addWidget(self._results_content, 1)
        layout.addWidget(self._result_status)
        return panel

    def set_source(self, dataset: DatasetOption, samples: Sequence[SampleItem], channels: Sequence[ChannelItem], *,
                   selected_samples: Sequence[int] | None = None):
        """绑定父数据集和预选样品范围，X 默认使用零基行序号，计算通道等待勾选。"""
        self._dataset_id = dataset["id"]
        self.set_dataset_name(dataset["name"])
        self._sample_labels = {sample["id"]: BadgeLabel(str(sample["id"]), sample["name"]) for sample in samples}
        with blocked_signals(self._scope, self._channels, self._x):
            self._scope.set_options(self._sample_labels, reset=True)
            if selected_samples is not None:
                self._scope.set_selected(selected_samples)
            self._channels.set_options({}, reset=True)
            self._x.set_value("index")
        self.set_channels(channels if self._scope.selected() else ())

    def set_dataset_name(self, name: str):
        """只更新来源名称，保留参数和当前诊断。"""
        self._source.set_full_text(name)

    def set_channels(self, channels: Sequence[ChannelItem]):
        """按范围更新通道，保留仍可用的选择。"""
        self._channel_labels = {channel["id"]: BadgeLabel(f'c{channel["id"]}', channel["unit"]) for channel in channels}
        self._x.set_channels(self._channel_labels)
        self._change_channels()

    def _samples(self) -> list[int]:
        selected = self._scope.selected()
        return [id_ for id_ in self._sample_labels if id_ in selected]

    def _change_scope(self):
        samples = self._samples()
        if not samples:
            self.set_channels(())
        elif self._dataset_id is not None:
            self.scope_changed.emit(self._dataset_id, None if len(samples) == len(self._sample_labels) else samples)
        self._change_channels()

    def _selected_channels(self) -> dict[int, BadgeLabel]:
        selected = self._channels.selected()
        x = self._x.currentData()
        return {id_: label for id_, label in self._channel_labels.items() if id_ in selected and id_ != x}

    def _change_channels(self):
        x = self._x.currentData()
        self._length_hint.setText(ui_text("onset.length_index" if x == "index" else "onset.length_units"))
        self._channels.set_options({id_: label for id_, label in self._channel_labels.items() if id_ != x})
        samples = {id_: self._sample_labels[id_] for id_ in self._samples()}
        channels = self._selected_channels()
        for field, options in ((self._diagnostic_sample, samples), (self._diagnostic_y, channels)):
            current = field.currentData()
            _labelled_choices(field, options, current if current in options else next(iter(options), None))
        self._draft_changed()

    def _change_algorithm(self):
        self._sync_parameter_rows()
        self._draft_changed()

    def _sync_parameter_rows(self):
        current = self._algorithm.currentData()
        for algorithm, (common, _) in _FIELDS.items():
            more = self._more_buttons[algorithm]
            more.setVisible(algorithm == current)
            more.setText(ui_text("onset.less" if more.isChecked() else "onset.more"))
            for name, field in self._fields[algorithm].items():
                visible = algorithm == current and (name in common or more.isChecked())
                self._parameter_labels[algorithm][name].setVisible(visible)
                field.setVisible(visible)

    def _values(self) -> ComputeFormValues | None:
        samples = self._samples()
        x = self._x.currentData()
        channels = list(self._selected_channels())
        if self._dataset_id is None or not samples or not channels or x is None:
            return None
        algorithm: str = self._algorithm.currentData()
        params: dict[str, ComputeParameterValue] = {"algorithm": algorithm}
        for name, field in self._fields[algorithm].items():
            if isinstance(field, ChoiceField):
                params[name] = field.currentData()
            else:
                value = field.number()
                if value is None and (field.text() or name not in _OPTIONAL_NUMBERS):
                    return None
                params[name] = value
        step: OperationComputeValues = {
            "kind": "operation", "name": "onset", "channels": channels, "x": x, "params": params,
        }
        return {"dataset": self._dataset_id, "samples": None if len(samples) == len(self._sample_labels) else samples,
                "step": step, "title": None}

    def _diagnosis_values(self) -> ComputeFormValues | None:
        values = self._values()
        sample, channel = self._diagnostic_sample.currentData(), self._diagnostic_y.currentData()
        if values is None or sample is None or channel is None:
            return None
        step = values["step"]
        assert step["kind"] == "operation"
        step["channels"] = [channel]
        values["samples"] = [sample]
        return values

    def _draft_changed(self):
        if self._confirmed is not None and self._confirmed != self._values():
            self._confirmed = None
            self._result.clear()
            self._result_status.hide()
        self._sync_controls()
        self._refresh_diagnosis()

    def _refresh_diagnosis(self):
        self._timer.stop()
        self._mark_error(None)
        self._chart_content.setCurrentWidget(self._chart_empty)
        self._range_controls.setEnabled(False)
        curve = (self._dataset_id, self._diagnostic_sample.currentData(),
                 self._diagnostic_y.currentData(), self._x.currentData())
        if self._view_curve != curve:
            self._view_curve = curve
            self._auto_focus = True
            self._reset_view()
        self._axes_summary.hide()
        self._set_diagnostic_status("")
        valid = self._diagnosis_values() is not None
        if valid:
            self._timer.start()
        if valid:
            key = "onset.updating"
        elif self._x.currentData() is not None and self._selected_channels() and self._samples():
            key = "onset.invalid_input"
        else:
            key = "onset.choose_channels"
        self._chart_empty.setText(ui_text(key))

    def _request_diagnosis(self):
        values = self._diagnosis_values()
        if values is not None:
            self.diagnosis_requested.emit(values)

    def set_diagnosis(self, values: ComputeFormValues, diagnosis: OnsetDiagnosisValues):
        """回填当前曲线，首次检出时聚焦，之后保留视窗与已确认的批量结果。"""
        if values != self._diagnosis_values():
            return
        self._mark_error(None)
        self._focus_range = _onset_view(diagnosis)
        if self._auto_focus and self._focus_range is not None:
            self._view_range = self._fill_focus_range(self._focus_range)
            self._auto_focus = False
        self._chart.set_values(diagnosis, self._view_range)
        self._chart_content.setCurrentWidget(self._chart)
        grid = diagnosis["x"]
        self._range_controls.setEnabled(len(grid) > 1 and grid[0] != grid[-1])
        self._focus_onset.setEnabled(self._focus_range is not None)
        x, y = self._x.currentData(), self._diagnostic_y.currentData()
        x_label = ui_text("compute.x_index") if x == "index" else self._channel_labels[x].text
        self._axes_summary.setText(ui_text("onset.axes", x=x_label, y=self._channel_labels[y].text,
                                          feature=ui_text(f'onset.feature_{diagnosis["feature_kind"]}')))
        self._axes_summary.show()
        status = []
        detected, onset = diagnosis["detected"], diagnosis["onset"]
        if onset is not None:
            key = "onset.coincident" if detected == onset else "onset.found"
            status.append(ui_text(key, value=format(onset, ".9g")))
        else:
            algorithm = diagnosis["algorithm"]
            hint = "relative" if algorithm in ("integral", "aic") else algorithm
            status.append(ui_text(f"onset.not_detected_{hint}"))
        if detected is not None and detected != onset:
            status.append(ui_text("onset.detected", value=format(detected, ".9g")))
        if len(grid) > 1:
            count = len(grid) - 1
            step = abs(grid[-1] / count - grid[0] / count)
            if isfinite(step):
                status.append(ui_text("onset.spacing", value=format(step, ".6g")))
        if diagnosis["resampled"]:
            status.append(ui_text("onset.resampled"))
        self._set_diagnostic_status(" · ".join(status))

    def set_diagnosis_error(self, values: ComputeFormValues, error: OnsetDiagnosisErrorValues):
        """在诊断页显示当前请求的错误，已过期的回填忽略。"""
        if values != self._diagnosis_values():
            return
        field = error["field"] or ""
        algorithm: str = self._algorithm.currentData()
        if field in _FIELDS[algorithm][1]:
            self._more_buttons[algorithm].setChecked(True)
            self._sync_parameter_rows()
        inputs: dict[str, QWidget] = {**self._fields[algorithm], "x": self._x,
                                     "channels": self._channels, "algorithm": self._algorithm}
        target = inputs.get(field)
        self._mark_error(target)
        if target is not None:
            QTimer.singleShot(0, self, lambda: self._reveal_error(target))
        self._chart_content.setCurrentWidget(self._chart_empty)
        self._range_controls.setEnabled(False)
        self._chart_empty.setText(ui_text("onset.unavailable"))
        self._axes_summary.hide()
        self._set_diagnostic_status(error["message"], error=True)

    def _reveal_error(self, field: QWidget):
        if self._invalid_field is field:
            self._settings_scroll.ensureWidgetVisible(field, 0, 12)

    def _mark_error(self, field: QWidget | None):
        if self._invalid_field is field:
            return
        for widget, marked in ((self._invalid_field, False), (field, True)):
            if widget is not None:
                widget.setProperty("invalid", marked)
                widget.style().unpolish(widget)
                widget.style().polish(widget)
        self._invalid_field = field

    def _set_diagnostic_status(self, message: str, *, error: bool = False):
        self._diagnostic_status.setText(message)
        self._diagnostic_status.setProperty("level", "error" if error else "normal")
        self._diagnostic_status.style().unpolish(self._diagnostic_status)
        self._diagnostic_status.style().polish(self._diagnostic_status)
        self._diagnostic_status.setVisible(bool(message))

    def set_busy(self, busy: bool):
        """提交期间禁用两个批量动作。"""
        self._busy = busy
        self._sync_controls()

    def _sync_controls(self):
        values = self._values()
        self._preview_button.setEnabled(values is not None and not self._busy)
        self._create_button.setEnabled(values is not None and values == self._confirmed and not self._busy)

    def _request_preview(self):
        values = self._values()
        if values is not None and self._preview_button.isEnabled():
            self.preview_requested.emit(values)

    def _request_create(self):
        if self._confirmed is not None and self._create_button.isEnabled():
            self.create_requested.emit(self._confirmed)

    def _sync_results(self):
        empty = not self._result.visible_columns or not self._result.rows
        self._result_empty.setText(ui_text("onset.preview_hint" if self._confirmed is None else "onset.no_results"))
        self._results_content.setCurrentIndex(0 if empty else 1)

    def set_preview(self, values: ComputeFormValues, preview: ComputePreviewValues):
        """回填完整范围的试算结果，诊断页的查看对象保持原样。"""
        if values != self._values():
            return
        self._confirmed = values
        columns, rows = preview["columns"], preview["rows"]
        step = values["step"]
        assert step["kind"] == "operation"
        channels = step["channels"]
        labels = tuple(ui_text(f"onset.result_{part}") for part in ("index", "x", "y"))
        by_index = step["x"] == "index"
        result_columns: list[ComputePreviewColumnItem] = []
        for column in columns:
            # 提取结果在每个样品内从 0 编号，各输入通道依次输出原始行号、X、Y。
            source_index, part = divmod(column["channel"], len(labels))
            label = labels[part]
            unit = column.get("unit")
            if unit and (part == 2 or (part == 1 and not by_index)):
                label = f"{label} · {unit}"
            badge = self._sample_labels.get(column["sample"])
            name = badge.name if badge is not None else column.get("sample_name", "")
            result: ComputePreviewColumnItem = {**column, "sample_name": name, "title": f"{name} · {label}",
                                                "channel_label": label}
            if len(channels) > 1:
                source = column.get("source_channel")
                if source is None and source_index < len(channels):
                    source = channels[source_index]
                if source is not None:
                    result["channel_source"] = ui_text("onset.result_source", channel=f"c{source}")
            result_columns.append(result)
        positions = {(column["sample"], column["channel"]): i for i, column in enumerate(columns)}
        self._result.replace(result_columns, len(rows), lambda row, sample, channel: rows[row][positions[sample, channel]],
                             input_channels=set())
        missing = preview["nonfinite"]
        self._result_status.setText(ui_count("onset.unmatched", len(missing)) if missing else "")
        missing_names = [badge.text if (badge := self._sample_labels.get(item["id"])) else item["name"]
                         for item in missing]
        self._result_status.setToolTip(plain_tooltip("\n".join(missing_names)))
        self._result_status.setVisible(bool(missing))
        self._tabs.setCurrentIndex(1)
        self._sync_controls()
