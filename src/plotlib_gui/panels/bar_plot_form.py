"""编辑柱状图设置、通道顺序和系列样式。

表单按当前数据集和系列维度保存样式草稿，提交时带上通道顺序及可用的系列配置。
"""

from collections.abc import Iterable, Sequence
from copy import deepcopy
from inspect import signature
from typing import cast

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from plotlib.plotter import DataPlotter
from plotlib.style import HATCHES
from plotlib_gui.i18n import ui_choices, ui_text
from plotlib_gui.panels.edit_history import EditDialog
from plotlib_gui.panels.form_fields import (
    STYLE_LABELS, ChoiceField, ColorField, GroupSchemeChoices, NumberField, blocked_signals, style_icon,
)
from plotlib_gui.panels.plot_style_dialog import PlotStyleButton
from plotlib_gui.theme.qt_theme import FormGrid, make_dialog_footer, make_input_row, make_label, plain_tooltip
from plotlib_gui.view_types import (
    BarBatchEditSubmitValues,
    BarBatchEditViewValues,
    BarFormValues,
    BarSeriesStyleEntry,
    BarStyleValues,
    BatchEditTargetValues,
    ChannelItem,
    ColorValue,
    DatasetOption,
    GroupSchemeItem,
    SampleItem,
)


# Channel order

_ID_ROLE = Qt.ItemDataRole.UserRole


class ChannelOrder(QWidget):
    """按用户指定的顺序保存柱状图的通道号。"""
    changed = Signal(list)

    def __init__(self):
        super().__init__()
        self._names: dict[int, str] = {}
        self._picker = ChoiceField()
        self._picker.setAccessibleName(ui_text("channel_order.available"))
        self._add = QPushButton(ui_text("common.add"))
        self._add.setProperty("density", "compact")
        self._add.setProperty("variant", "neutral")
        self._add.clicked.connect(self._add_channel)
        pick = make_input_row((self._picker, 1), (self._add, 0))

        self._list = QListWidget()
        self._list.setObjectName("barChannelOrder")
        self._list.setAccessibleName(ui_text("channel_order.accessible"))
        self._list.setMinimumHeight(144)
        self._list.setUniformItemSizes(True)
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.currentRowChanged.connect(self._update_buttons)

        self._up = QPushButton(ui_text("common.move_up"))
        self._down = QPushButton(ui_text("common.move_down"))
        self._remove = QPushButton(ui_text("common.remove"))
        self._up.clicked.connect(lambda: self._move(-1))
        self._down.clicked.connect(lambda: self._move(1))
        self._remove.clicked.connect(self._remove_channel)
        actions = QHBoxLayout()
        actions.setSpacing(8)
        for button in (self._up, self._down, self._remove):
            actions.addWidget(button)
        actions.addStretch()

        for button in (self._add, self._up, self._down, self._remove):
            button.setProperty("density", "compact")
            button.setProperty("variant", "neutral")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addWidget(make_label(ui_text("channel_order.title"), "formHeading"))
        layout.addLayout(pick)
        layout.addWidget(self._list, 1)
        layout.addLayout(actions)
        self._update_picker()
        self._update_buttons()

    def set_channels(self, channels: Sequence[ChannelItem]):
        """更新可用通道，并用缺失标记保留原选择。"""
        self._names = {
            channel["id"]: f"{channel['id']}  {channel['unit']}".rstrip() for channel in channels
        }
        self.set_values(self.values())

    def values(self) -> list[int]:
        """按列表顺序返回绘图使用的通道号。"""
        return [self._list.item(row).data(_ID_ROLE) for row in range(self._list.count())]

    def has_missing_channels(self) -> bool:
        """返回是否有已选通道在当前数据集中缺失。"""
        return any(channel not in self._names for channel in self.values())

    def set_values(self, channels: list[int]):
        """静默回填一组有序通道号。"""
        current = self._list.currentItem()
        selected = current.data(_ID_ROLE) if current is not None else None
        with QSignalBlocker(self._list):
            self._list.clear()
            for channel in channels:
                self._list.addItem(self._make_item(channel))
            self._list.setCurrentRow(channels.index(selected) if selected in channels else -1)
        self._update_picker()
        self._update_buttons()

    def series_options(self) -> list[tuple[str, int]]:
        """返回当前通道作为柱状图系列时显示的选项。"""
        return [(self._channel_label(channel), channel) for channel in self.values()]

    def _make_item(self, channel: int) -> QListWidgetItem:
        item = QListWidgetItem(self._channel_label(channel))
        item.setData(_ID_ROLE, channel)
        label = self._names.get(channel, ui_text("common.channel_missing_hint", channel=channel))
        item.setToolTip(plain_tooltip(label))
        return item

    def _channel_label(self, channel: int) -> str:
        return self._names.get(channel, ui_text("common.channel_missing", channel=channel))

    def _update_picker(self):
        selected = set(self.values())
        choices = [(name, channel) for channel, name in self._names.items() if channel not in selected]
        if choices:
            previous = self._picker.currentData()
            value = previous if any(channel == previous for _, channel in choices) else choices[0][1]
            self._picker.set_choices(choices, value)
        else:
            self._picker.set_choices([(ui_text("channel_order.none_to_add"), None)], None)
        self._picker.setEnabled(bool(choices))
        self._add.setEnabled(bool(choices))

    def _update_buttons(self):
        row = self._list.currentRow()
        self._up.setEnabled(row > 0)
        self._down.setEnabled(0 <= row < self._list.count() - 1)
        self._remove.setEnabled(row >= 0)

    def _add_channel(self):
        channel = self._picker.currentData()
        if channel is not None:
            self._list.addItem(self._make_item(channel))
            self._list.setCurrentRow(self._list.count() - 1)
            self._update_picker()
            self.changed.emit(self.values())

    def _remove_channel(self):
        row = self._list.currentRow()
        if row < 0:
            return
        with QSignalBlocker(self._list):
            self._list.takeItem(row)
            self._list.setCurrentRow(min(row, self._list.count() - 1))
        self._update_picker()
        self._update_buttons()
        self.changed.emit(self.values())

    def _move(self, offset: int):
        row = self._list.currentRow()
        destination = row + offset
        if row < 0 or not 0 <= destination < self._list.count():
            return
        with QSignalBlocker(self._list):
            item = self._list.takeItem(row)
            self._list.insertItem(destination, item)
            self._list.setCurrentRow(destination)
        self._update_buttons()
        self.changed.emit(self.values())


# Series styles

type _SeriesKey = int | str
type _Context = tuple[int | None, str]
type _DraftValue = ColorValue | float

class BarSeriesStyles(QWidget):
    """按数据集和系列维度保存柱体样式草稿。"""
    changed = Signal()

    def __init__(self):
        super().__init__()
        self._context: _Context = (None, "channel")
        self._keys: list[_SeriesKey] = []
        self._drafts: dict[_Context, dict[_SeriesKey, dict[str, _DraftValue]]] = {}
        self._series = ChoiceField()
        self._series.setAccessibleName(ui_text("bar_styles.series_accessible"))
        self._series.currentIndexChanged.connect(self._load_fields)
        heading = FormGrid()
        heading.add_row(ui_text("bar_styles.current_series"), self._series)

        self._hatch = ChoiceField([(ui_text("common.default"), None)])
        for option in HATCHES:
            key = STYLE_LABELS["hatch"].get(option)
            self._hatch.addItem(style_icon("hatch", option), ui_text(key) if key else option, option)
        self._hatch.currentIndexChanged.connect(lambda: self._edit_field("hatch", self._hatch.currentData()))

        self._colors = {field: ColorField() for field in ("color", "edge_color", "error_color")}
        for field, color in self._colors.items():
            color.changed.connect(lambda value, key=field: self._edit_field(key, value))
        self._numbers = {field: NumberField(ui_text("common.default")) for field in ("edge_width", "error_width", "capsize")}
        for field, number in self._numbers.items():
            number.textChanged.connect(lambda text, key=field: self._edit_number(key, text))

        self._fields = QWidget()
        content = QHBoxLayout(self._fields)
        content.setContentsMargins(0, 0, 0, 0)
        content.setSpacing(24)
        bars = FormGrid()
        bars.add_span(make_label(ui_text("bar_styles.bars"), "formHeading"))
        bars.add_row(ui_text("bar_styles.fill"), self._colors["color"])
        bars.add_row(ui_text("bar_styles.edge"), self._colors["edge_color"])
        bars.add_row(ui_text("bar_styles.outline_width"), self._numbers["edge_width"])
        bars.add_row(ui_text("common.hatch"), self._hatch)
        errors = FormGrid()
        errors.add_span(make_label(ui_text("bar.error_bar"), "formHeading"))
        errors.add_row(ui_text("common.color"), self._colors["error_color"])
        errors.add_row(ui_text("common.line_width"), self._numbers["error_width"])
        errors.add_row(ui_text("bar_styles.cap_size"), self._numbers["capsize"])
        content.addLayout(bars, 1)
        content.addLayout(errors, 1)
        content.setAlignment(errors, Qt.AlignmentFlag.AlignTop)

        for label, field in (
            (ui_text("bar_styles.fill"), "color"), (ui_text("bar_styles.edge"), "edge_color"), (ui_text("bar_styles.error_color"), "error_color"),
        ):
            self._colors[field].setAccessibleName(label)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)
        layout.addLayout(heading)
        layout.addWidget(self._fields)
        layout.addStretch()
        self.set_context(self._context, [])

    def set_context(self, context: _Context, options: Iterable[tuple[str, _SeriesKey]] | None):
        """切换数据集和系列维度，并加载相应系列的草稿。"""
        if options is None:
            options = [(str(key), key) for key in self._drafts.get(context, {})]
        options = list(options)
        previous = self._series.currentData() if context == self._context else None
        self._context = context
        self._keys = [key for _, key in options]
        if options:
            value = previous if previous in self._keys else self._keys[0]
            self._series.set_choices(options, value)
        else:
            self._series.set_choices([(ui_text("bar_styles.empty"), None)], None)
        self._series.setEnabled(bool(options))
        self._load_fields()

    def set_values(self, context: _Context, styles: Sequence[BarSeriesStyleEntry]):
        """以给定系列设置替换当前保存的样式草稿。"""
        drafts: dict[_SeriesKey, dict[str, _DraftValue]] = {
            key: cast(dict[str, _DraftValue], {
                field: deepcopy(value) for field, value in fields.items() if value is not None
            })
            for key, fields in styles
        }
        self._drafts = {context: drafts}
        self._load_fields()

    def values(self) -> list[BarSeriesStyleEntry]:
        """按当前系列的顺序返回已设置且有效的样式覆盖。"""
        drafts = self._drafts.get(self._context, {})
        styles: list[BarSeriesStyleEntry] = []
        for key in self._keys:
            fields = {
                field: deepcopy(value) for field, value in drafts.get(key, {}).items()
                if not (field in self._numbers and isinstance(value, str))
            }
            if fields:
                styles.append((key, cast(BarStyleValues, fields)))
        return styles

    def input_complete(self) -> bool:
        """检查当前系列的数值字段是否编辑完整。"""
        drafts = self._drafts.get(self._context, {})
        return not any(
            isinstance(drafts.get(key, {}).get(field), str) for key in self._keys for field in self._numbers
        )

    def _load_fields(self):
        key = self._series.currentData()
        fields = self._drafts.get(self._context, {}).get(key, {})
        self._fields.setEnabled(key is not None)
        with QSignalBlocker(self._hatch):
            self._hatch.set_value(fields.get("hatch"))
        for field, color in self._colors.items():
            color.set_value(cast(ColorValue | None, fields.get(field)))
        for field, number in self._numbers.items():
            value = fields.get(field)
            with QSignalBlocker(number):
                if isinstance(value, str):
                    number.setText(value)
                else:
                    number.set_number(cast(float | None, value))

    def _edit_number(self, field: str, text: str):
        number = self._numbers[field]
        value = number.number() if number.input_complete() else text
        self._edit_field(field, value)

    def _edit_field(self, field: str, value: _DraftValue | None):
        key = self._series.currentData()
        if key is None:
            return
        styles = self._drafts.setdefault(self._context, {}).setdefault(key, {})
        if value is None:
            styles.pop(field, None)
        else:
            styles[field] = value
        self.changed.emit()


# Bar chart settings

_DIMENSIONS = (("common.sample", "sample"), ("common.group", "group"), ("common.channel", "channel"))
_BACKENDS = (("Matplotlib", "matplotlib"), ("Plotly", "plotly"))
_REDUCTIONS = (
    ("bar.reduce_none", None), ("bar.reduce_mean", "mean"), ("bar.reduce_median", "median"),
    ("bar.reduce_first", "first"), ("bar.reduce_last", "last"),
    ("bar.reduce_max", "max"), ("bar.reduce_min", "min"), ("bar.std", "std"), ("bar.sem", "sem"),
)
_ERRORS = (("common.none", None), ("bar.std", "std"), ("bar.sem", "sem"))
_MODES = (("bar.mode_group", "group"), ("bar.mode_stack", "stack"))
_DEFAULT_WIDTH = float(signature(DataPlotter.plot_bars).parameters["width"].default)


class BarPlotForm(EditDialog[BatchEditTargetValues]):
    """收集柱状图绘制所需的选项和系列覆盖。"""
    changed = Signal(dict)
    dataset_changed = Signal(object)
    plot_requested = Signal(dict)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent, restore_key="edit.restore_batch")
        self.setWindowTitle(ui_text("bar.title"))
        self.setObjectName("barPlotForm")
        self.setProperty("role", "formDialog")
        self.setMinimumWidth(800)
        self.resize(800, 648)
        self._datasets: list[DatasetOption] = []
        self._samples: list[SampleItem] | None = None
        self._group_choices = GroupSchemeChoices(_DIMENSIONS)

        self._dataset = ChoiceField([(ui_text("common.select_dataset"), None)])
        self._backend = ChoiceField(_BACKENDS)
        dataset_form = FormGrid()
        dataset_form.add_row(ui_text("common.dataset"), self._dataset)
        backend_form = FormGrid()
        backend_form.add_row(ui_text("common.plot_backend"), self._backend)
        top = QHBoxLayout()
        top.setSpacing(24)
        top.addLayout(dataset_form, 3)
        top.addLayout(backend_form, 2)

        self.channels = ChannelOrder()
        self._x = ChoiceField()
        self._series = ChoiceField()
        self._group_choices.refill(self._x, "sample")
        self._group_choices.refill(self._series, "channel")
        self._reduce = ChoiceField(ui_choices(_REDUCTIONS))
        self._errors = ChoiceField(ui_choices(_ERRORS))
        self._mode = ChoiceField(ui_choices(_MODES))
        self._width = NumberField(str(_DEFAULT_WIDTH))
        self._width.setToolTip(ui_text("bar.width_hint"))
        self._legend_mode = ChoiceField(ui_choices((
            ("common.auto", "auto"), ("common.no_legend_title", None), ("common.custom", "custom"),
        )))
        self._legend_title = QLineEdit()
        self._legend_title.setAccessibleName(ui_text("common.legend_custom_title"))
        self._legend_title.setPlaceholderText(ui_text("common.legend_enter_title"))
        self._hint = make_label("", "empty")
        self._hint.setWordWrap(True)
        self._batch_scheme_status = make_label("", "empty")
        self._batch_scheme_status.setTextFormat(Qt.TextFormat.PlainText)
        self._batch_scheme_status.setWordWrap(True)
        self._batch_scheme_status.hide()

        settings = FormGrid()
        settings.add_span(make_label(ui_text("bar.mapping"), "formHeading"))
        settings.add_row(ui_text("bar.x_category"), self._x)
        settings.add_row(ui_text("bar.series"), self._series)
        settings.add_span(self._batch_scheme_status)
        settings.add_row(ui_text("bar.mode"), self._mode)
        settings.add_row(ui_text("bar.width"), self._width)
        settings.add_row(ui_text("bar.reduce"), self._reduce)
        settings.add_row(ui_text("bar.error_bar"), self._errors)
        settings.add_row(ui_text("common.legend_title"), self._legend_mode)
        settings.add_row(None, self._legend_title)
        settings.add_span(self._hint)

        main_page = QWidget()
        body = QHBoxLayout(main_page)
        body.setContentsMargins(16, 16, 16, 16)
        body.setSpacing(24)
        body.addWidget(self.channels, 1)
        body.addLayout(settings, 1)
        body.setAlignment(settings, Qt.AlignmentFlag.AlignTop)

        self.styles = BarSeriesStyles()
        style_page = QWidget()
        style_body = QVBoxLayout(style_page)
        style_body.setContentsMargins(16, 16, 16, 16)
        style_body.addWidget(self.styles)

        self._tabs = QTabWidget()
        self._tabs.setObjectName("barSettingsTabs")
        for page, label in ((main_page, ui_text("bar.plot_tab")), (style_page, ui_text("bar.styles_tab"))):
            page.setProperty("role", "plotOptionsBody")
            scroll = QScrollArea()
            scroll.setObjectName("barOptions")
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setWidgetResizable(True)
            scroll.setWidget(page)
            self._tabs.addTab(scroll, label)

        self._input_status = make_label(ui_text("common.number_incomplete"), "empty")
        self.plot_style = PlotStyleButton(("y_axis",))
        self._plot = QPushButton(ui_text("common.plot"))
        self._plot.setProperty("variant", "primary")
        self._plot.setDefault(True)
        self._plot.clicked.connect(self._submit)
        close = QPushButton(ui_text("common.close"))
        close.setProperty("variant", "neutral")
        close.clicked.connect(self.reject)
        self._footer, buttons = make_dialog_footer()
        buttons.addWidget(self.plot_style)
        buttons.addWidget(self._input_status)
        buttons.addStretch()
        buttons.addWidget(self._history)
        buttons.addWidget(close)
        buttons.addWidget(self._plot)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(16)
        self._heading = make_label(ui_text("bar.title"), "heading")
        layout.addWidget(self._heading)
        layout.addLayout(top)
        layout.addWidget(self._tabs, 1)
        layout.addWidget(self._footer)

        self._dataset.currentIndexChanged.connect(self._on_dataset_changed)
        self._x.currentTextChanged.connect(lambda label: self._x.setToolTip(plain_tooltip(label)))
        self._series.currentTextChanged.connect(lambda label: self._series.setToolTip(plain_tooltip(label)))
        self._series.currentIndexChanged.connect(self._on_series_changed)
        self.channels.changed.connect(self._on_series_changed)
        for choice in (self._backend, self._x, self._reduce, self._errors, self._mode, self._legend_mode):
            choice.currentIndexChanged.connect(self._on_change)
        self._width.textChanged.connect(self._on_change)
        self._legend_title.textChanged.connect(self._on_change)
        self.styles.changed.connect(self._on_change)
        self.plot_style.changed.connect(self._on_change)
        self._refresh_controls()

    def set_datasets(self, datasets: Sequence[DatasetOption]):
        """更新可供选择的数据集并重新检查提交状态。"""
        self._datasets = list(datasets)
        self._select_dataset(self._dataset.currentData())
        self._refresh_controls()

    def set_batch_view(self, view: BarBatchEditViewValues):
        """按绘图时的样品、分组和通道回填柱图，提交走批次编辑信号。"""
        self._set_edit_target({"batch_id": view["batch_id"], "revision": view["revision"]}, view["can_undo"])
        title = ui_text("edit.batch")
        self.setWindowTitle(title)
        self.setMinimumHeight(480)
        self._heading.setText(title)
        self._plot.setText(ui_text("common.apply"))
        data = view["data"]
        scheme = data.get("group_scheme", view["form"].get("group_scheme"))
        status = self._group_choices.set_batch(data, scheme)
        self._batch_scheme_status.setText(status)
        self._batch_scheme_status.setVisible(bool(status))
        self.set_datasets([data["dataset"]])
        self.set_channels(data["channels"])
        self.set_samples(data["samples"])
        self.set_values({**view["form"], "group_scheme": scheme})
        self._dataset.setEnabled(False)
        self._backend.setEnabled(False)
        self.ensurePolished()
        layout = self.layout()
        if layout is not None:
            margins = layout.contentsMargins()
            footer_width = self._footer.sizeHint().width() + margins.left() + margins.right()
            self.setMinimumWidth(max(self.minimumWidth(), footer_width))

    def set_channels(self, channels: Sequence[ChannelItem]):
        """给当前数据集提供可绘制的通道选项。"""
        self.channels.set_channels(channels)
        self._refresh_series()
        self._refresh_controls()

    def set_samples(self, samples: Sequence[SampleItem]):
        """提供按样品作系列时使用的样品编号与名称。"""
        self._samples = list(samples)
        self._refresh_series()
        self._refresh_controls()

    def set_group_schemes(self, schemes: Sequence[GroupSchemeItem]):
        """更新两处维度选项，批次编辑继续使用自己的快照。"""
        if self._edit_target is not None:
            return
        self._group_choices.set_schemes(schemes)
        self._group_choices.refill(self._x)
        self._group_choices.refill(self._series)
        self._refresh_series()
        self._refresh_controls()

    def values(self) -> BarFormValues:
        """返回当前绘图选项及当前上下文的系列样式。"""
        title_mode = self._legend_mode.currentData()
        width = self._width.number()
        style = self.plot_style.values()
        x, x_scheme = self._group_choices.selection(self._x)
        series, series_scheme = self._group_choices.selection(self._series)
        values: BarFormValues = {
            "dataset": self._dataset.currentData(), "channels": self.channels.values(),
            "x": x, "series": series,
            "reduce": self._reduce.currentData(), "errors": self._errors.currentData(),
            "mode": self._mode.currentData(), "width": _DEFAULT_WIDTH if width is None else width,
            "styles": self.styles.values(), "legend_title": self._legend_title.text() if title_mode == "custom" else title_mode,
            "backend": self._backend.currentData(),
            "plot_appearance": style["plot_appearance"], "y_axis": style["y_axis"],
        }
        scheme = series_scheme if series == "group" else x_scheme
        if scheme is not None:
            values["group_scheme"] = scheme
        return values

    def set_values(self, values: BarFormValues):
        """静默回填柱状图设置，并补齐表单所需的初值。"""
        with blocked_signals(self._x, self._series, self._reduce, self._errors, self._mode,
                             self._width, self._backend, self._legend_mode, self._legend_title):
            self._select_dataset(values["dataset"])
            self.channels.set_values(values["channels"])
            scheme = values.get("group_scheme")
            self._group_choices.refill(self._x, self._group_choices.option(values["x"], scheme))
            self._group_choices.refill(self._series, self._group_choices.option(values["series"], scheme))
            self._reduce.set_value(values["reduce"])
            self._errors.set_value(values["errors"])
            self._mode.set_value(values["mode"])
            self._width.set_number(values["width"])
            self._backend.set_value(values["backend"])
            title = values["legend_title"]
            self._legend_mode.set_value(title if title in ("auto", None) else "custom")
            self._legend_title.setText(title if title not in ("auto", None) else "")
            self.styles.set_values((self._dataset.currentData(), self._series.currentData()), values["styles"])
            self.plot_style.set_values(values)
        self._refresh_series()
        self._refresh_controls()

    def _select_dataset(self, dataset_id: int | None):
        choices: list[tuple[str, object]] = [(ui_text("common.select_dataset"), None)]
        choices.extend((dataset["name"], dataset["id"]) for dataset in self._datasets)
        missing = ui_text("common.dataset_unavailable", dataset=dataset_id) if dataset_id is not None else None
        self._dataset.set_choices(choices, dataset_id, missing)
        self._dataset.setToolTip(plain_tooltip(self._dataset.currentText()))

    def _refresh_series(self):
        dimension, scheme = self._group_choices.selection(self._series)
        options = None
        if dimension == "channel":
            options = self.channels.series_options()
        elif dimension == "sample" and self._samples is not None:
            options = [
                (f"{sample['id']}  {sample['name']}".rstrip(), sample["id"])
                for sample in sorted(self._samples, key=lambda sample: sample["id"])
            ]
        elif dimension == "group":
            options = [(group["name"], group["name"]) for group in self._group_choices.groups(scheme)]
        # 选项载荷包含方案名，同名组在不同方案下各有一份样式草稿。
        self.styles.set_context((self._dataset.currentData(), self._series.currentData()), options)

    def _on_dataset_changed(self):
        self._dataset.setToolTip(plain_tooltip(self._dataset.currentText()))
        self._samples = None
        self._group_choices.clear()
        for field in (self._x, self._series):
            dimension, _ = self._group_choices.selection(field)
            self._group_choices.refill(field, dimension)
        self.channels.set_channels([])
        self.dataset_changed.emit(self._dataset.currentData())
        self._on_series_changed()

    def _on_series_changed(self):
        self._refresh_series()
        self._on_change()

    def _on_change(self):
        self._refresh_controls()
        self.changed.emit(self.values())

    def _refresh_controls(self):
        self.plot_style.set_context(self._backend.currentData())
        self._legend_title.setVisible(self._legend_mode.currentData() == "custom")
        x, x_scheme = self._group_choices.selection(self._x)
        series, series_scheme = self._group_choices.selection(self._series)
        dimensions = (x, series)
        scheme = series_scheme if series == "group" else x_scheme
        dimensions_available = self._x.has_enabled_selection() and self._series.has_enabled_selection()
        has_channels = bool(self.channels.values())
        dataset_available = self._dataset.currentData() is not None and self._dataset.has_enabled_selection()
        if dataset_available and not has_channels:
            hint = ui_text("bar.add_channel_hint")
        elif dataset_available and self.channels.has_missing_channels():
            hint = ui_text("common.channels_missing")
        elif dimensions.count("channel") != 1:
            hint = ui_text("bar.same_dimension")
        elif "group" in dimensions and dimensions_available and self._group_choices.groups(scheme) == []:
            hint = ui_text("bar.no_groups")
        elif "group" not in dimensions and self._errors.currentData() is not None and self._reduce.currentData() != "mean":
            hint = ui_text("bar.sample_mean")
        else:
            hint = ""
        self._hint.setText(hint)
        self._hint.setVisible(bool(hint))
        ready = self._width.input_complete() and self.styles.input_complete() and self.plot_style.input_complete()
        self._input_status.setVisible(not ready)
        self._plot.setEnabled(ready and not hint and dimensions_available and dataset_available)

    def _submit(self):
        if not self._plot.isEnabled():
            return
        if self._edit_target is None:
            self.plot_requested.emit(self.values())
        else:
            values: BarBatchEditSubmitValues = {**self._edit_target, "kind": "bar", "form": self.values()}
            self.apply_requested.emit(values)
