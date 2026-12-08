"""编辑曲线绘图设置、图层及散点颜色条。

折线与散点共用表单，通过入口指定新增图层的默认画法。图层顺序、轴归属与映射设置随表单提交。
"""

from collections.abc import Sequence
from inspect import signature
from typing import cast

from PySide6.QtCore import QSignalBlocker, QSize, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from plotlib.plot_spec import CurveKind, Layer, ScatterMap
from plotlib.plotter import DataPlotter
from plotlib.style import COLORMAPS, COLOR_SCALES
from plotlib_gui.i18n import ui_choices, ui_count, ui_text
from plotlib_gui.panels.edit_history import EditDialog
from plotlib_gui.panels.form_fields import ChoiceField, GroupSchemeChoices, NumberField, blocked_signals
from plotlib_gui.panels.plot_style_dialog import PlotStyleButton
from plotlib_gui.theme.qt_theme import FormGrid, make_dialog_footer, make_input_row, make_label, make_panel, plain_tooltip
from plotlib_gui.view_types import (
    BatchEditTargetValues,
    ChannelItem,
    ColorbarValues,
    CurveBatchEditSubmitValues,
    CurveBatchEditViewValues,
    CurveFormValues,
    CurvePlotStyleValues,
    DatasetOption,
    GroupSchemeItem,
    LayerValues,
    ScatterMapValues,
)


# Plot layers

_KINDS = (("layer.line", "line"), ("layer.scatter", "scatter"))
_SIDES = (("layer.left", "left"), ("layer.right", "right"))
_SIZE_DEFAULTS = ScatterMap().size_range
_PLOTTER_PARAMETERS = signature(DataPlotter).parameters
_DEFAULT_X = int(_PLOTTER_PARAMETERS["channel_x"].default)
_DEFAULT_Y = int(_PLOTTER_PARAMETERS["channel_y"].default)


def default_layer(kind: str) -> LayerValues:
    """创建一个使用全局通道且尚未设置映射的默认图层。"""
    layer = Layer(kind=cast(CurveKind, kind))
    return {
        "x": layer.x, "y": layer.y, "kind": layer.kind, "side": layer.side,
        "neglog_x": layer.neglog_x, "neglog_y": layer.neglog_y, "mapping": None,
    }


class _LayerEditor(QWidget):
    changed = Signal()

    def __init__(self, channels: Sequence[ChannelItem], values: LayerValues):
        super().__init__()
        self._channels = channels
        self._layer_id = values.get("id")
        self._x = ChoiceField()
        self._y = ChoiceField()
        self._kind = ChoiceField(ui_choices(_KINDS))
        self._side = ChoiceField(ui_choices(_SIDES))
        self._neg_x = QCheckBox(ui_text("layer.x_log"))
        self._neg_y = QCheckBox(ui_text("layer.y_log"))
        for check in (self._neg_x, self._neg_y):
            check.setToolTip(ui_text("layer.log_hint"))

        axes = FormGrid(horizontal_spacing=8)
        axes.add_row(ui_text("layer.x_channel"), self._x)
        axes.add_row(ui_text("layer.kind"), self._kind)
        axes.add_span(self._neg_x)
        y_axes = FormGrid(horizontal_spacing=8)
        y_axes.add_row(ui_text("layer.y_channel"), self._y)
        y_axes.add_row(ui_text("layer.y_axis"), self._side)
        y_axes.add_span(self._neg_y)
        coordinates = QHBoxLayout()
        coordinates.setSpacing(16)
        coordinates.addLayout(axes, 1)
        coordinates.addLayout(y_axes, 1)

        self._color = ChoiceField()
        self._size = ChoiceField()
        self._channel_fields = (
            (self._x, ui_text("common.default"), _DEFAULT_X),
            (self._y, ui_text("common.default"), _DEFAULT_Y),
            (self._color, ui_text("layer.no_mapping"), None),
            (self._size, ui_text("layer.no_mapping"), None),
        )
        self._small = NumberField(format(_SIZE_DEFAULTS[0], "g"))
        self._large = NumberField(format(_SIZE_DEFAULTS[1], "g"))
        self._small.setAccessibleName(ui_text("layer.size_min"))
        self._large.setAccessibleName(ui_text("layer.size_max"))
        size_range = make_input_row((self._small, 1), (make_label(ui_text("common.to"), "label"), 0), (self._large, 1))

        self._mapping = QWidget()
        mapping_form = FormGrid(self._mapping, horizontal_spacing=8)
        mapping_form.add_row(ui_text("layer.color_channel"), self._color)
        mapping_form.add_row(ui_text("layer.size_channel"), self._size)
        mapping_form.add_row(ui_text("layer.size_range"), size_range)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addLayout(coordinates)
        self._mapping_heading = make_label(ui_text("layer.scatter_map"), "formHeading")
        layout.addWidget(self._mapping_heading)
        layout.addWidget(self._mapping)
        layout.addStretch()

        mapping = values["mapping"]
        self._kind.set_value(values["kind"])
        self._side.set_value(values["side"])
        self._neg_x.setChecked(values["neglog_x"])
        self._neg_y.setChecked(values["neglog_y"])
        smallest, largest = mapping["size_range"] if mapping else _SIZE_DEFAULTS
        self._small.set_number(smallest)
        self._large.set_number(largest)
        selected = (values["x"], values["y"], mapping["color"] if mapping else None,
                    mapping["size"] if mapping else None)
        for (combo, default, implicit), value in zip(self._channel_fields, selected):
            self._set_channel_options(combo, value, default, implicit)
            combo.currentIndexChanged.connect(self._on_change)
        self._kind.currentIndexChanged.connect(self._on_change)
        self._side.currentIndexChanged.connect(self._on_change)
        self._neg_x.toggled.connect(self._on_change)
        self._neg_y.toggled.connect(self._on_change)
        self._small.textChanged.connect(self._on_change)
        self._large.textChanged.connect(self._on_change)
        self._sync_enabled()

    def set_channels(self, channels: Sequence[ChannelItem]):
        self._channels = channels
        for combo, default, implicit in self._channel_fields:
            self._set_channel_options(combo, combo.currentData(), default, implicit)

    def values(self) -> LayerValues:
        kind = self._kind.currentData()
        color = self._color.currentData()
        size = self._size.currentData()
        mapping: ScatterMapValues | None = None
        if kind == "scatter" and (color is not None or size is not None):
            smallest = self._small.number()
            largest = self._large.number()
            mapping = {
                "color": color,
                "size": size,
                "size_range": [
                    _SIZE_DEFAULTS[0] if smallest is None else smallest,
                    _SIZE_DEFAULTS[1] if largest is None else largest,
                ],
            }
        values: LayerValues = {
            "x": self._x.currentData(), "y": self._y.currentData(),
            "kind": kind, "side": self._side.currentData(),
            "neglog_x": self._neg_x.isChecked(), "neglog_y": self._neg_y.isChecked(),
            "mapping": mapping,
        }
        if self._layer_id is not None:
            values["id"] = self._layer_id
        return values

    def summary(self) -> str:
        x = ui_text("common.default") if self._x.currentData() is None else str(self._x.currentData())
        y = ui_text("common.default") if self._y.currentData() is None else str(self._y.currentData())
        return f"{self._kind.currentText()}  ·  X {x} / Y {y}  ·  {self._side.currentText()}"

    def input_complete(self) -> bool:
        if self._kind.currentData() != "scatter" or self._size.currentData() is None:
            return True
        return self._small.input_complete() and self._large.input_complete()

    def channels_available(self) -> bool:
        controls = (self._x, self._y, self._color, self._size) if self._kind.currentData() == "scatter" else (self._x, self._y)
        return all(combo.has_enabled_selection() for combo in controls)

    def _set_channel_options(self, combo: ChoiceField, value: int | None, default: str, implicit: int | None):
        default_available = implicit is None or any(channel["id"] == implicit for channel in self._channels)
        choices: list[tuple[str, object]] = [(default, None)] if default_available else []
        choices.extend(
            (f"{channel['id']}  {channel['unit']}" if channel["unit"] else str(channel["id"]), channel["id"])
            for channel in self._channels
        )
        missing = ui_text("common.channel_missing", channel=value) if value is not None else None
        if value is None and not default_available:
            missing = ui_text("common.default_channel_missing", channel=implicit)
        combo.set_choices(choices, value, missing)
        if combo.currentText() == missing:
            channel = implicit if value is None else value
            combo.setItemData(combo.currentIndex(), ui_text("common.channel_missing_hint", channel=channel), Qt.ItemDataRole.ToolTipRole)
        combo.setToolTip(plain_tooltip(combo.currentData(Qt.ItemDataRole.ToolTipRole) or combo.currentText()))

    def _sync_enabled(self):
        scatter = self._kind.currentData() == "scatter"
        self._mapping_heading.setEnabled(scatter)
        self._mapping.setEnabled(scatter)
        use_size = scatter and self._size.currentData() is not None
        self._small.setEnabled(use_size)
        self._large.setEnabled(use_size)

    def _on_change(self):
        self._sync_enabled()
        for combo in (self._x, self._y, self._color, self._size):
            combo.setToolTip(plain_tooltip(combo.currentData(Qt.ItemDataRole.ToolTipRole) or combo.currentText()))
        self.changed.emit()


class _LayerOrder(QListWidget):
    """让图层清单按字体和行高显示约三行。"""

    def sizeHint(self) -> QSize:
        row_height = max(28, self.fontMetrics().height() + 4, self.sizeHintForRow(0))
        return QSize(super().sizeHint().width(), row_height * 3 + 2 * self.frameWidth())


class LayerList(QWidget):
    """编辑一组有序图层及各图层的通道与映射。"""
    changed = Signal(list)

    def __init__(self, default_kind: str = "line"):
        super().__init__()
        self._default_kind = default_kind
        self._channels: list[ChannelItem] = []
        self._editors: list[_LayerEditor] = []

        self._rows = _LayerOrder()
        self._rows.setObjectName("layerOrder")
        self._rows.setAccessibleName(ui_text("layer.order"))
        self._rows.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._rows.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._rows.currentRowChanged.connect(self._select_layer)

        self._pages = QStackedWidget()
        self._empty = make_label(ui_text("layer.empty"), "empty")
        self._empty.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self._pages.addWidget(self._empty)

        add = QPushButton(ui_text("layer.add"))
        self._remove = QPushButton(ui_text("common.delete"))
        self._up = QPushButton(ui_text("common.move_up"))
        self._down = QPushButton(ui_text("common.move_down"))
        add.clicked.connect(self._add_layer)
        self._remove.clicked.connect(self._remove_layer)
        self._up.clicked.connect(lambda: self._move_layer(-1))
        self._down.clicked.connect(lambda: self._move_layer(1))
        actions = QHBoxLayout()
        actions.setSpacing(8)
        for button in (add, self._remove, self._up, self._down):
            button.setProperty("density", "compact")
            button.setProperty("variant", "neutral")
            actions.addWidget(button)
        actions.addStretch()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addWidget(make_label(ui_text("layer.title"), "formHeading"))
        layout.addLayout(actions)
        layout.addWidget(self._rows)
        layout.addWidget(self._pages, 1)
        self.set_values([default_layer(default_kind)])

    def set_default_kind(self, kind: str) -> None:
        """设定「添加图层」生成新图层时使用的画法。"""
        self._default_kind = kind

    def values(self) -> list[LayerValues]:
        """按界面顺序返回所有图层的设置。"""
        return [editor.values() for editor in self._editors]

    def set_values(self, values: Sequence[LayerValues]):
        """静默替换图层列表并刷新选中图层。"""
        with QSignalBlocker(self._rows):
            self._rows.clear()
            for editor in self._editors:
                self._pages.removeWidget(editor)
                editor.deleteLater()
            self._editors.clear()
            for value in values:
                self._append_editor(value)
            self._rows.setCurrentRow(0 if values else -1)
        self._select_layer(self._rows.currentRow())

    def set_channels(self, channels: Sequence[ChannelItem]):
        """更新已有图层的可选通道。"""
        self._channels = list(channels)
        for editor in self._editors:
            editor.set_channels(self._channels)

    def input_complete(self) -> bool:
        """检查每个图层的编辑值是否完整。"""
        return all(editor.input_complete() for editor in self._editors)

    def channels_available(self) -> bool:
        """检查所有图层所选通道是否仍可用。"""
        return all(editor.channels_available() for editor in self._editors)

    def _append_editor(self, value: LayerValues):
        editor = _LayerEditor(self._channels, value)
        editor.changed.connect(self._on_change)
        self._editors.append(editor)
        self._pages.addWidget(editor)
        self._rows.addItem(editor.summary())

    def _select_layer(self, row: int):
        self._pages.setCurrentWidget(self._editors[row] if row >= 0 else self._empty)
        self._remove.setEnabled(row >= 0)
        self._up.setEnabled(row > 0)
        self._down.setEnabled(0 <= row < len(self._editors) - 1)

    def _add_layer(self):
        self._append_editor(default_layer(self._default_kind))
        self._rows.setCurrentRow(len(self._editors) - 1)
        self._on_change()

    def _remove_layer(self):
        row = self._rows.currentRow()
        if row < 0:
            return
        editor = self._editors.pop(row)
        self._pages.removeWidget(editor)
        editor.deleteLater()
        with QSignalBlocker(self._rows):
            self._rows.takeItem(row)
            self._rows.setCurrentRow(min(row, len(self._editors) - 1))
        self._select_layer(self._rows.currentRow())
        self._on_change()

    def _move_layer(self, offset: int):
        row = self._rows.currentRow()
        destination = row + offset
        if row < 0 or not 0 <= destination < len(self._editors):
            return
        self._editors.insert(destination, self._editors.pop(row))
        with QSignalBlocker(self._rows):
            item = self._rows.takeItem(row)
            self._rows.insertItem(destination, item)
            self._rows.setCurrentRow(destination)
        self._select_layer(destination)
        self._on_change()

    def _on_change(self):
        for row, editor in enumerate(self._editors):
            self._rows.item(row).setText(editor.summary())
        self.changed.emit(self.values())


# Colorbar controls

_BY = (("curve.by_all", "all"), ("curve.by_group", "group"), ("curve.by_sample", "sample"))
_BACKENDS = (("Matplotlib", "matplotlib"), ("Plotly", "plotly"))
_CUSTOM = "custom"


class ColorbarFields(QWidget):
    """供曲线绘图和单图编辑共用的颜色条控件。"""
    changed = Signal()

    def __init__(self):
        super().__init__()
        self._cmap = ChoiceField([(ui_text("common.default"), None), *((name, name) for name in COLORMAPS)])
        scale_labels = {"linear": ui_text("common.scale_linear"), "log": ui_text("common.scale_log")}
        self._scale = ChoiceField([(ui_text("common.default"), None), *((scale_labels[value], value) for value in COLOR_SCALES)])
        self._lower = NumberField(ui_text("common.auto"))
        self._upper = NumberField(ui_text("common.auto"))
        self._lower.setAccessibleName(ui_text("curve.colorbar_min"))
        self._upper.setAccessibleName(ui_text("curve.colorbar_max"))
        limits = make_input_row((self._lower, 1), (make_label(ui_text("common.to"), "label"), 0), (self._upper, 1))

        self._title_mode = ChoiceField(ui_choices((
            ("common.auto", None), ("curve.colorbar_no_title", ""), ("common.custom", _CUSTOM),
        )))
        self._title = QLineEdit()
        self._title.setPlaceholderText(ui_text("curve.colorbar_enter_title"))
        self._title.setAccessibleName(ui_text("curve.colorbar_custom_title"))

        form = FormGrid(self)
        form.add_row(ui_text("curve.colorbar_map"), self._cmap)
        form.add_row(ui_text("common.range"), limits)
        form.add_row(ui_text("curve.colorbar_scale"), self._scale)
        form.add_row(ui_text("common.title"), self._title_mode)
        form.add_row(None, self._title)
        for choice in (self._cmap, self._scale, self._title_mode):
            choice.currentIndexChanged.connect(self._on_change)
        for edit in (self._lower, self._upper, self._title):
            edit.textChanged.connect(self._on_change)
        self._title.hide()

    def values(self) -> ColorbarValues:
        mode = self._title_mode.currentData()
        return {
            "cmap": self._cmap.currentData(),
            "limits": [self._lower.number(), self._upper.number()],
            "scale": self._scale.currentData(),
            "title": self._title.text() if mode == _CUSTOM else mode,
        }

    def set_values(self, values: ColorbarValues):
        with blocked_signals(self._cmap, self._scale, self._lower, self._upper, self._title_mode, self._title):
            self._cmap.set_value(values.get("cmap"))
            self._scale.set_value(values.get("scale"))
            lower, upper = values.get("limits") or (None, None)
            self._lower.set_number(lower)
            self._upper.set_number(upper)
            title = values.get("title")
            self._title_mode.set_value(title if title in (None, "") else _CUSTOM)
            self._title.setText(title or "")
        self._title.setVisible(self._title_mode.currentData() == _CUSTOM)

    def input_complete(self) -> bool:
        return self._lower.input_complete() and self._upper.input_complete()

    def _on_change(self):
        self._title.setVisible(self._title_mode.currentData() == _CUSTOM)
        self.changed.emit()



# Curve plot settings

class CurvePlotForm(EditDialog[BatchEditTargetValues]):
    """收集折线或散点的绘图设置并提交表单字典。"""
    changed = Signal(dict)
    dataset_changed = Signal(object)  # dataset ID or None
    plot_requested = Signal(dict)

    def __init__(self, parent: QWidget | None = None, *, default_kind: str = "line"):
        super().__init__(parent, restore_key="edit.restore_batch")
        self.setWindowTitle(ui_text("curve.title"))
        self.setObjectName("curvePlotForm")
        self.setProperty("role", "formDialog")
        self.setMinimumWidth(848)
        self.resize(860, 690)
        self._datasets: list[DatasetOption] = []
        self._group_choices = GroupSchemeChoices(_BY)

        self._dataset = ChoiceField([(ui_text("common.select_dataset"), None)])
        self._backend = ChoiceField(_BACKENDS)
        self._accumulate = QCheckBox(ui_text("curve.accumulate"))
        self._accumulate.setToolTip(ui_text("curve.accumulate_hint"))
        dataset_form = FormGrid()
        dataset_form.add_row(ui_text("common.dataset"), self._dataset)
        backend_controls = make_input_row((self._backend, 1), (self._accumulate, 0), spacing=12)
        backend_form = FormGrid()
        backend_form.add_row(ui_text("common.plot_backend"), backend_controls)
        top = QHBoxLayout()
        top.setSpacing(24)
        top.addLayout(dataset_form, 1)
        top.addLayout(backend_form, 1)

        self.layers = LayerList(default_kind)
        self._by = ChoiceField()
        self._group_choices.refill(self._by, "all")
        self._merge_groups = QCheckBox(ui_text("curve.merge"))
        self._group_status = make_label("", "empty")
        self._group_status.setWordWrap(True)
        self._batch_scheme_status = make_label("", "empty")
        self._batch_scheme_status.setTextFormat(Qt.TextFormat.PlainText)
        self._batch_scheme_status.setWordWrap(True)
        self._batch_scheme_status.hide()
        self._legend_mode = ChoiceField(ui_choices((
            ("common.auto", "auto"), ("common.no_legend_title", None), ("common.custom", _CUSTOM),
        )))
        self._legend_title = QLineEdit()
        self._legend_title.setPlaceholderText(ui_text("curve.legend_placeholder"))
        self._legend_title.setAccessibleName(ui_text("common.legend_custom_title"))

        plot_options = FormGrid()
        plot_options.add_row(ui_text("curve.by"), self._by)
        plot_options.add_span(self._batch_scheme_status)
        plot_options.add_span(self._merge_groups)
        plot_options.add_row(None, self._group_status)
        plot_options.add_row(ui_text("common.legend_title"), self._legend_mode)
        plot_options.add_row(None, self._legend_title)

        self._colorbar = ColorbarFields()
        self._colorbar_status = make_label(ui_text("curve.scatter_color_hint"), "empty")
        self._colorbar_status.setWordWrap(True)
        settings = QVBoxLayout()
        settings.setSpacing(8)
        settings.addWidget(make_label(ui_text("curve.sections"), "formHeading"))
        settings.addLayout(plot_options)
        settings.addSpacing(8)
        settings.addWidget(make_label(ui_text("curve.colorbar"), "formHeading"))
        settings.addWidget(self._colorbar_status)
        settings.addWidget(self._colorbar)
        settings.addStretch()

        body_widget = QWidget()
        body_widget.setObjectName("curveOptionsBody")
        body = QHBoxLayout(body_widget)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(12)
        column_divider = make_panel("curveColumnDivider")
        column_divider.setFixedWidth(1)
        body.addWidget(self.layers, 3)
        body.addWidget(column_divider)
        body.addLayout(settings, 2)
        scroll = QScrollArea()
        scroll.setObjectName("curveOptions")
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setWidget(body_widget)

        self._input_status = make_label(ui_text("common.number_incomplete"), "empty")
        self.plot_style = PlotStyleButton(("x_axis", "y_axis", "y2_axis"))
        self._plot = QPushButton(ui_text("common.plot"))
        self._plot.setProperty("variant", "primary")
        self._plot.setDefault(True)
        self._plot.clicked.connect(self._submit)
        close = QPushButton(ui_text("common.close"))
        close.setProperty("variant", "neutral")
        close.clicked.connect(self.reject)
        footer, buttons = make_dialog_footer()
        buttons.addWidget(self.plot_style)
        buttons.addWidget(self._input_status)
        buttons.addStretch()
        buttons.addWidget(self._history)
        buttons.addWidget(close)
        buttons.addWidget(self._plot)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(8)
        self._heading = make_label(ui_text("curve.title"), "heading")
        layout.addWidget(self._heading)
        layout.addLayout(top)
        header_divider = make_panel("curveHeaderDivider")
        header_divider.setFixedHeight(1)
        layout.addWidget(header_divider)
        layout.addWidget(scroll, 1)
        layout.addWidget(footer)

        self._dataset.currentIndexChanged.connect(self._on_dataset_changed)
        self._backend.currentIndexChanged.connect(self._on_change)
        self._accumulate.toggled.connect(self._on_change)
        self._by.currentTextChanged.connect(lambda label: self._by.setToolTip(plain_tooltip(label)))
        self._by.currentIndexChanged.connect(self._on_change)
        self._merge_groups.toggled.connect(self._on_change)
        self._legend_mode.currentIndexChanged.connect(self._on_change)
        self._legend_title.textChanged.connect(self._on_change)
        self.layers.changed.connect(self._on_change)
        self._colorbar.changed.connect(self._on_change)
        self.plot_style.changed.connect(self._on_change)
        self._refresh_controls()

    def set_default_kind(self, kind: str) -> None:
        """切换后续新增图层的默认画法，保留当前草稿中的已有图层。"""
        self.layers.set_default_kind(kind)

    def set_batch_view(self, view: CurveBatchEditViewValues):
        """按批次快照回填曲线，固定数据集和后端，提交走批次编辑信号。"""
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
        self.set_values({**view["form"], "group_scheme": scheme})
        self._dataset.setEnabled(False)
        self._backend.setEnabled(False)

    def set_datasets(self, datasets: Sequence[DatasetOption]):
        """更新可供选择的数据集，并保留当前草稿的选择。"""
        self._datasets = list(datasets)
        self._select_dataset(self._dataset.currentData())
        self._refresh_controls()

    def set_channels(self, channels: Sequence[ChannelItem]):
        """为当前数据集的所有图层和颜色条提供通道选项。"""
        self.layers.set_channels(channels)
        self._refresh_controls()

    def set_group_schemes(self, schemes: Sequence[GroupSchemeItem]):
        """更新当前数据集的可选方案，批次编辑继续使用自己的快照。"""
        if self._edit_target is not None:
            return
        self._group_choices.set_schemes(schemes)
        self._group_choices.refill(self._by)
        self._refresh_controls()

    def values(self) -> CurveFormValues:
        """返回整份曲线设置，包括图层、分图、颜色条与外观。"""
        mode = self._legend_mode.currentData()
        by, scheme = self._group_choices.selection(self._by)
        # This form constructs the style button with all three axes.
        style = cast(CurvePlotStyleValues, self.plot_style.values())
        values: CurveFormValues = {
            "dataset": self._dataset.currentData(), "by": by,
            "merge_groups": by == "group" and self._merge_groups.isChecked(),
            "legend_title": self._legend_title.text() if mode == _CUSTOM else mode,
            "layers": self.layers.values(), "colorbar": self._colorbar.values(),
            "backend": self._backend.currentData(),
            "accumulate": self._accumulate.isChecked(),
            **style,
        }
        if scheme is not None:
            values["group_scheme"] = scheme
        return values

    def set_values(self, values: CurveFormValues):
        """批量回填曲线设置，待子控件就绪后刷新提交状态。"""
        with blocked_signals(self._by, self._merge_groups, self._legend_mode, self._legend_title,
                             self._backend, self._accumulate):
            self._select_dataset(values["dataset"])
            self._group_choices.refill(self._by, self._group_choices.option(values["by"], values.get("group_scheme")))
            self._merge_groups.setChecked(values["merge_groups"])
            legend_title = values["legend_title"]
            self._legend_mode.set_value(legend_title if legend_title in ("auto", None) else _CUSTOM)
            self._legend_title.setText(legend_title if legend_title not in ("auto", None) else "")
            self._backend.set_value(values["backend"])
            self._accumulate.setChecked(values.get("accumulate", False))
            self.layers.set_values(values["layers"])
            self._colorbar.set_values(values["colorbar"])
            self.plot_style.set_values(values)
        self._refresh_controls()

    def _select_dataset(self, dataset_id: int | None):
        choices: list[tuple[str, object]] = [(ui_text("common.select_dataset"), None)]
        choices.extend((dataset["name"], dataset["id"]) for dataset in self._datasets)
        unavailable = ui_text("common.dataset_unavailable", dataset=dataset_id) if dataset_id is not None else None
        self._dataset.set_choices(choices, dataset_id, unavailable)
        self._dataset.setToolTip(plain_tooltip(self._dataset.currentText()))

    def _on_dataset_changed(self):
        self._dataset.setToolTip(plain_tooltip(self._dataset.currentText()))
        by, _ = self._group_choices.selection(self._by)
        self._group_choices.clear()
        self._group_choices.refill(self._by, by)
        self.layers.set_channels(())
        self.dataset_changed.emit(self._dataset.currentData())
        self._on_change()

    def _on_change(self):
        self._refresh_controls()
        self.changed.emit(self.values())

    def _refresh_controls(self):
        by, scheme = self._group_choices.selection(self._by)
        backend = self._backend.currentData()
        self._accumulate.setEnabled(backend == "plotly")
        self._merge_groups.setEnabled(by == "group")
        self._legend_title.setVisible(self._legend_mode.currentData() == _CUSTOM)
        layers = self.layers.values()
        self.plot_style.set_context(backend, has_right_axis=any(layer["side"] == "right" for layer in layers))
        layers_compatible = len(layers) <= 1 or by == "sample"
        group_count = len(self._group_choices.groups(scheme))
        groups_available = by != "group" or group_count > 0
        by_available = self._by.has_enabled_selection()
        dataset_available = self._dataset.currentData() is not None and self._dataset.has_enabled_selection()
        channels_available = self.layers.channels_available()
        if dataset_available and not channels_available:
            self._group_status.setText(ui_text("common.channels_missing"))
        elif not layers_compatible:
            self._group_status.setText(ui_text("curve.layers_unavailable"))
        elif by == "group" and by_available:
            self._group_status.setText(ui_count("curve.groups_count", group_count) if group_count else ui_text("curve.no_groups"))
        else:
            self._group_status.clear()
        self._group_status.setVisible(bool(self._group_status.text()))

        color_mapped = any(layer["mapping"] is not None and layer["mapping"]["color"] is not None for layer in layers)
        self._colorbar.setEnabled(color_mapped)
        self._colorbar_status.setVisible(not color_mapped)
        ready = (
            self.layers.input_complete()
            and self.plot_style.input_complete()
            and (not color_mapped or self._colorbar.input_complete())
        )
        self._input_status.setVisible(not ready)
        self._plot.setEnabled(ready and bool(layers) and layers_compatible and groups_available and by_available and dataset_available
                              and channels_available)

    def _submit(self):
        if not self._plot.isEnabled():
            return
        if self._edit_target is None:
            self.plot_requested.emit(self.values())
        else:
            values: CurveBatchEditSubmitValues = {**self._edit_target, "kind": "curve", "form": self.values()}
            self.apply_requested.emit(values)
