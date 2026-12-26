"""编辑图形外观与坐标轴样式。

曲线图与柱状图共用表单。按钮保存样式草稿，提交时按后端提供相应字段。
"""

from collections.abc import Iterable
from copy import deepcopy
from typing import Literal, cast

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from plotlib import available_fonts
from plotlib.fonts import LATIN_DEFAULT
from plotlib.style import COLORMAPS, LEGEND_POSITIONS, LINESTYLES, MARKERS, NO_MARKER
from plotlib_gui.i18n import ui_choices, ui_text
from plotlib_gui.panels.form_fields import (
    STYLE_LABELS, ChoiceField, ColorField, IntegerField, LineMarkerFields, NumberField, blocked_signals,
)
from plotlib_gui.theme.qt_theme import FormGrid, make_dialog_footer, make_input_row, make_label, plain_tooltip
from plotlib_gui.view_types import AppearanceValues, AxisValues, CurvePlotStyleValues, PlotStyleValues


# Plot appearance

_SWITCHES = (("common.yes", True), ("common.no", False))
_LEGEND_LABELS = {
    "upper right": "appearance.upper_right", "upper left": "appearance.upper_left",
    "lower right": "appearance.lower_right", "lower left": "appearance.lower_left",
    "upper center": "appearance.upper_center", "lower center": "appearance.lower_center",
    "center left": "appearance.center_left", "center right": "appearance.center_right",
    "center": "appearance.center", "best": "appearance.best",
    "outside right": "appearance.outside_right", "outside top right": "appearance.outside_top_right",
}
MATPLOTLIB_TICK_FIELDS = ("minor_label_font", "minor_label_size", "minor_label_pad")

type _Field = QLineEdit | ChoiceField | ColorField
type _Column = tuple[str, list[tuple[str, str, _Field]]]


def _text(placeholder: str | None = None) -> QLineEdit:
    field = QLineEdit()
    field.setPlaceholderText(ui_text("common.default") if placeholder is None else placeholder)
    return field


class _FontChoice(ChoiceField):
    """选字体族，并在回填时保留当前系统未列出的原字体族名。"""

    def __init__(self, families: list[str], hint: str):
        self._options = [(ui_text("common.default"), None), *((name, name) for name in families)]
        self._hint = hint
        super().__init__(self._options)
        self.currentTextChanged.connect(self._update_tooltip)
        self._update_tooltip()

    def set_font(self, family: str | None):
        self.set_choices(self._options, family, family)
        self._update_tooltip()

    def _update_tooltip(self):
        self.setToolTip(plain_tooltip(self.currentData() or self._hint))


def _font_pair(value: str | list[str] | None) -> tuple[str | None, str | None]:
    if value is None or isinstance(value, str):
        return value, None
    first = value[0] if value else None
    second = value[1] if len(value) > 1 else None
    return first, second


def scroll_plot_options(widget: QWidget) -> QScrollArea:
    """让当前表单独立滚动，并保留绘图选项的统一底色。"""
    widget.setProperty("role", "plotOptionsBody")
    widget.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
    scroll = QScrollArea()
    scroll.setObjectName("plotStyleScroll")
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setWidgetResizable(True)
    scroll.setWidget(widget)
    return scroll


class AppearanceForm(QWidget):
    """编辑字体、图例、边框与刻度。批次模式还提供尺寸、分辨率和取行上限。"""
    changed = Signal(dict)

    def __init__(self, *, include_lines: bool = True, batch_fields: bool = True):
        super().__init__()
        self._fields: dict[str, dict[str, _Field]] = {}
        self._choices: dict[ChoiceField, list[tuple[str, object]]] = {}
        self._sections = QListWidget()
        self._sections.setObjectName("appearanceSections")
        self._sections.setAccessibleName(ui_text("appearance.sections"))
        self._sections.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._sections.setTextElideMode(Qt.TextElideMode.ElideRight)
        self._pages = QStackedWidget()
        self._sections.currentRowChanged.connect(self._pages.setCurrentIndex)
        self._fig_width = NumberField(ui_text("common.auto"))
        self._fig_height = NumberField(ui_text("common.auto"))
        self._saved_fonts: str | list[str] | None = None
        latin_font = _FontChoice(available_fonts(), ui_text("appearance.font_latin_hint", font=LATIN_DEFAULT))
        latin_font.setObjectName("appearanceLatinFont")
        chinese_font = _FontChoice(available_fonts(chinese=True), ui_text("appearance.font_chinese_hint"))
        chinese_font.setObjectName("appearanceChineseFont")
        switches = ui_choices(_SWITCHES)
        directions = ui_choices((("appearance.outward", "out"), ("appearance.inward", "in")))
        minor_labels = ui_choices((("appearance.hide", "none"), ("appearance.short", "short"), ("appearance.full", "full")))

        fonts: list[tuple[str, str, _Field]] = [
            ("font_latin", ui_text("appearance.font_latin"), latin_font),
            ("font_chinese", ui_text("appearance.font_chinese"), chinese_font),
            ("font_size", ui_text("appearance.font_size"), IntegerField(ui_text("common.default"))),
            ("font_weight", ui_text("appearance.font_weight"), _text(ui_text("appearance.font_weight_hint"))),
        ]
        columns: list[_Column] = [(ui_text("appearance.text_and_color") if batch_fields else ui_text("appearance.general"), fonts)]
        if batch_fields:
            fonts.append(("cmap", ui_text("appearance.sample_color"), self._choice((name, name) for name in COLORMAPS)))
            row_limit = IntegerField(ui_text("appearance.all_points"))
            row_limit.setToolTip(plain_tooltip(ui_text("appearance.point_limit_hint")))
            row_limit.setAccessibleDescription(ui_text("appearance.point_limit_hint"))
            columns.append((ui_text("appearance.size_and_data"), [
                ("fig_width", ui_text("appearance.figure_width"), self._fig_width),
                ("fig_height", ui_text("appearance.figure_height"), self._fig_height),
                ("dpi", "DPI", NumberField(ui_text("common.default"))),
                ("plotrange", ui_text("appearance.point_limit"), row_limit),
            ]))
        self._add_page(ui_text("appearance.general"), "overall", *columns)
        self._line_markers: LineMarkerFields | None = None
        if include_lines:
            marker = self._style_choice((NO_MARKER, *MARKERS), STYLE_LABELS["marker"])
            self._line_markers = line_markers = LineMarkerFields(marker, size_placeholder=ui_text("common.default"))
            self._add_page(ui_text("appearance.line_section"), "lines", ("", [
                ("width", ui_text("common.line_width"), NumberField(ui_text("common.default"))),
                ("linestyle", ui_text("common.line_style"), self._style_choice(LINESTYLES, STYLE_LABELS["linestyle"])),
                ("marker", ui_text("common.marker"), line_markers.marker),
                ("marker_size", ui_text("appearance.marker_size"), line_markers.size),
                ("marker_color", ui_text("appearance.marker_color"), line_markers.color),
            ]))
        self._add_page(ui_text("appearance.frame"), "frame", ("", [
            ("width", ui_text("common.line_width"), NumberField(ui_text("common.default"))),
            ("top", ui_text("appearance.frame_top"), self._choice(switches)),
            ("right", ui_text("appearance.frame_right"), self._choice(switches)),
        ]))
        self._add_page(ui_text("appearance.legend"), "legend", ("", [
            ("position", ui_text("appearance.legend_position"), self._style_choice(LEGEND_POSITIONS, _LEGEND_LABELS)),
            ("font_size", ui_text("appearance.font_size"), NumberField(ui_text("common.default"))),
            ("frame", ui_text("appearance.frame"), self._choice(switches)),
            ("draggable", ui_text("appearance.legend_draggable"), self._choice(ui_choices((
                ("common.on", True), ("common.off", False),
            )))),
        ]))
        major: _Column = (ui_text("appearance.tick_settings"), [
            ("direction", ui_text("appearance.direction"), self._choice(directions)),
            ("length", ui_text("appearance.tick_length"), NumberField(ui_text("common.default"))),
            ("width", ui_text("appearance.width"), NumberField(ui_text("common.default"))),
            ("label_font", ui_text("appearance.tick_label_font"), _text()),
            ("label_size", ui_text("appearance.tick_label_size"), NumberField(ui_text("common.default"))),
            ("label_pad", ui_text("appearance.tick_label_pad"), NumberField(ui_text("common.default"))),
        ])
        minor: _Column = (ui_text("appearance.minor_tick_settings"), [
            ("minor", ui_text("appearance.show_minor"), self._choice(switches)),
            ("minor_length", ui_text("appearance.tick_length"), NumberField(ui_text("common.default"))),
            ("minor_width", ui_text("appearance.width"), NumberField(ui_text("common.default"))),
            ("minor_labels", ui_text("appearance.tick_label"), self._choice(minor_labels)),
            ("minor_label_font", ui_text("appearance.tick_label_font"), _text()),
            ("minor_label_size", ui_text("appearance.tick_label_size"), NumberField(ui_text("common.default"))),
            ("minor_label_pad", ui_text("appearance.tick_label_pad"), NumberField(ui_text("common.default"))),
        ])
        if batch_fields:
            self._add_page(ui_text("appearance.tick_title"), "ticks", major, minor)
        else:
            for title, rows in (major, minor):
                self._add_page(title, "ticks", ("", rows))

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._sections)
        layout.addWidget(self._pages, 1)
        self._sections.setCurrentRow(0)

    def showEvent(self, event: QShowEvent):
        """按主题生效后的标签宽度为固定导航留出空间。"""
        super().showEvent(event)
        self._sections.ensurePolished()
        nav_width = self._sections.sizeHintForColumn(0) + 2 * self._sections.frameWidth()
        self._sections.setFixedWidth(max(108, nav_width))

    def set_backend(self, backend: str):
        """更新当前后端决定的控件可用状态。"""
        restricted = [self._fields["legend"]["draggable"], *(self._fields["ticks"][key] for key in MATPLOTLIB_TICK_FIELDS)]
        for field in restricted:
            field.setEnabled(backend != "plotly")
            field.setToolTip(ui_text("appearance.mpl_only") if backend == "plotly" else "")

    def values(self) -> AppearanceValues:
        """返回外观设置，未设字段交给适配层取默认。"""
        values = {
            section: {key: self._field_value(field) for key, field in fields.items()}
            for section, fields in self._fields.items()
        }
        overall = values.pop("overall")
        latin, chinese = overall.pop("font_latin"), overall.pop("font_chinese")
        if (latin, chinese) == _font_pair(self._saved_fonts):
            family = deepcopy(self._saved_fonts)
        else:
            family = [latin or LATIN_DEFAULT, chinese] if chinese else latin
        width, height = overall.pop("fig_width", None), overall.pop("fig_height", None)
        size = [width, height] if width is not None or height is not None else None
        # The field names and widget types are declared together in the form.
        return cast(AppearanceValues, {**overall, "font_family": family, "figsize": size, **values})

    def set_values(self, values: AppearanceValues):
        """静默回填外观配置并刷新依赖控件。"""
        width, height = values.get("figsize") or (None, None)
        self._saved_fonts = deepcopy(values.get("font_family")) or None
        latin, chinese = _font_pair(self._saved_fonts)
        sections = {
            "overall": {**values, "fig_width": width, "fig_height": height, "font_latin": latin, "font_chinese": chinese},
            "lines": values.get("lines") or {},
            "frame": values.get("frame") or {},
            "legend": values.get("legend") or {},
            "ticks": values.get("ticks") or {},
        }
        for section, fields in self._fields.items():
            for key, field in fields.items():
                with QSignalBlocker(field):
                    self._set_field_value(field, sections[section].get(key))
        if self._line_markers is not None:
            self._line_markers.refresh()

    def input_complete(self) -> bool:
        """检查已填写的外观数值是否都已编辑完整。"""
        if bool(self._fig_width.text()) != bool(self._fig_height.text()):
            return False
        return all(
            field.input_complete()
            for fields in self._fields.values() for field in fields.values()
            if isinstance(field, (IntegerField, NumberField)) and field.isEnabled()
        )

    def _choice(self, choices: Iterable[tuple[str, object]]) -> ChoiceField:
        options = [(ui_text("common.default"), None), *choices]
        combo = ChoiceField(options)
        self._choices[combo] = options
        return combo

    def _style_choice(self, values: Iterable[str], label_keys: dict[str, str]) -> ChoiceField:
        return self._choice((ui_text(label_keys[value]) if value in label_keys else value, value) for value in values)

    def _add_page(self, title: str, section: str, *columns: _Column):
        item = QListWidgetItem(title)
        item.setToolTip(title)
        self._sections.addItem(item)
        controls = self._fields.setdefault(section, {})
        page = QWidget()
        layout = QHBoxLayout(page)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(16)
        for heading, rows in columns:
            form = FormGrid()
            if heading:
                form.add_span(make_label(heading, "formHeading"))
            for key, label, field in rows:
                controls[key] = field
                form.add_row(label, field)
                if isinstance(field, ChoiceField):
                    field.currentIndexChanged.connect(self._emit_changed)
                elif isinstance(field, ColorField):
                    field.changed.connect(self._emit_changed)
                else:
                    field.textChanged.connect(self._emit_changed)
            column_widget = QWidget()
            column = QVBoxLayout(column_widget)
            column.setContentsMargins(0, 0, 0, 0)
            column.addLayout(form)
            column.addStretch()
            layout.addWidget(column_widget, 1)
        if section == "overall" and len(columns) == 2:
            layout.setStretch(0, 4)
            layout.setStretch(1, 3)
        self._pages.addWidget(scroll_plot_options(page))

    def _set_field_value(self, field: _Field, value):
        if isinstance(field, _FontChoice):
            field.set_font(value)
        elif isinstance(field, ChoiceField):
            field.set_choices(self._choices[field], deepcopy(value), ui_text("common.custom_keep") if value is not None else None)
        elif isinstance(field, ColorField):
            field.set_value(deepcopy(value))
        elif isinstance(field, (NumberField, IntegerField)):
            field.set_number(value)
        else:
            field.setText("" if value is None else str(value))

    def _field_value(self, field: _Field):
        if isinstance(field, ChoiceField):
            return deepcopy(field.currentData())
        if isinstance(field, ColorField):
            return deepcopy(field.value())
        if isinstance(field, (NumberField, IntegerField)):
            return field.number()
        return field.text() or None

    def _emit_changed(self):
        self.changed.emit(self.values())


# Axis settings

_COMMON_SCALES = (("common.default", None), ("common.scale_linear", "linear"), ("common.scale_log", "log"))
_MATPLOTLIB_SCALES = (("axis.scale_symlog", "symlog"), ("common.scale_logit", "logit"))


class AxisForm(QWidget):
    """编辑一根坐标轴的范围、尺度、颜色和刻度格式。"""
    changed = Signal(dict)

    def __init__(self, direction: str = "y", *, show_limits: bool = True):
        super().__init__()
        self._backend = "matplotlib"
        self._show_limits = show_limits
        self._scale = ChoiceField()
        self._lower = NumberField(ui_text("common.auto"))
        self._upper = NumberField(ui_text("common.auto"))
        self._lower.setAccessibleName(ui_text("axis.lower"))
        self._upper.setAccessibleName(ui_text("axis.upper"))

        self._format = QLineEdit()
        self._format.setPlaceholderText(ui_text("axis.format_example", direction=direction))
        self._scaler = NumberField(ui_text("common.default"))
        self._scaler.setToolTip(ui_text("axis.scale_factor_hint"))
        self._color = ColorField()
        self._color.setAccessibleName(ui_text("axis.color_accessible"))
        format_hint = make_label(ui_text("axis.plotly_hint"), "empty")
        format_hint.setWordWrap(True)
        self._plotly_hint = format_hint

        self._form = form = FormGrid(horizontal_spacing=16)
        form.add_row(ui_text("axis.scale"), self._scale)
        if show_limits:
            limits = make_input_row((self._lower, 1), (make_label(ui_text("common.to"), "label"), 0), (self._upper, 1))
            form.add_row(ui_text("common.range"), limits)
        else:
            for endpoint in (self._lower, self._upper):
                endpoint.setParent(self)
                endpoint.hide()
        form.add_row(ui_text("axis.label_format"), self._format)
        form.add_row(ui_text("axis.scale_factor"), self._scaler)
        form.add_row(ui_text("axis.color"), self._color)
        layout = QVBoxLayout(self)
        inset = 16 if show_limits else 0
        layout.setContentsMargins(inset, inset, inset, inset)
        layout.setSpacing(12)
        layout.addLayout(form)
        layout.addWidget(format_hint)
        layout.addStretch()

        self._scale.currentIndexChanged.connect(self._on_change)
        for edit in (self._lower, self._upper, self._format, self._scaler):
            edit.textChanged.connect(self._on_change)
        self._color.changed.connect(self._on_change)
        self.set_backend("matplotlib")

    def align_labels(self, other: FormGrid):
        """从已套用主题的标签计算两个表单共用的首列宽度。"""
        grids = (self._form, other)
        width = 0
        for grid in grids:
            for index in range(grid.count()):
                _, column, _, span = cast(tuple[int, int, int, int], grid.getItemPosition(index))
                item = grid.itemAt(index)
                if column == 0 and span == 1 and item is not None and (label := item.widget()) is not None:
                    label.ensurePolished()
                    width = max(width, label.sizeHint().width())
        for grid in grids:
            grid.setColumnMinimumWidth(0, width)

    def set_backend(self, backend: str):
        """根据绘图后端更新可用的轴设置。"""
        self._backend = backend
        self._set_scale(self._scale.currentData())
        self._scaler.setEnabled(backend != "plotly")
        self._plotly_hint.setVisible(backend == "plotly")

    def values(self) -> AxisValues:
        """返回单轴设置，范围的空端点仍交给后端处理。"""
        lower, upper = self._lower.number(), self._upper.number()
        return {
            "scale": self._scale.currentData(),
            "limits": [lower, upper] if lower is not None or upper is not None else None,
            "format": self._format.text() or None,
            "scaler": self._scaler.number(),
            "color": deepcopy(self._color.value()),
        }

    def set_values(self, values: AxisValues):
        """从轴样式字典静默回填控件。"""
        with blocked_signals(self._lower, self._upper, self._format, self._scaler, self._color):
            self._set_scale(values.get("scale"))
            lower, upper = values.get("limits") or (None, None)
            self._lower.set_number(lower)
            self._upper.set_number(upper)
            self._format.setText(values.get("format") or "")
            self._scaler.set_number(values.get("scaler"))
            self._color.set_value(deepcopy(values.get("color")))

    def input_complete(self) -> bool:
        """检查当前可用的轴数值项是否完整。"""
        return (
            (not self._show_limits or self._lower.input_complete() and self._upper.input_complete())
            and (self._backend == "plotly" or self._scaler.input_complete())
        )

    def _set_scale(self, value: str | None):
        choices = _COMMON_SCALES if self._backend == "plotly" else (*_COMMON_SCALES, *_MATPLOTLIB_SCALES)
        if self._backend == "plotly" and value in ("symlog", "logit"):
            name = ui_text("axis.scale_symlog") if value == "symlog" else ui_text("common.scale_logit")
            missing = ui_text("axis.mpl_only", name=name)
        else:
            missing = value
        self._scale.set_choices(ui_choices(choices), value, missing)

    def _on_change(self):
        self.changed.emit(self.values())


# Style dialog and launcher

type _AxisKey = Literal["x_axis", "y_axis", "y2_axis"]
_AXIS_LABELS: dict[_AxisKey, str] = {"x_axis": "axis.x", "y_axis": "axis.y_left", "y2_axis": "axis.y_right"}


def _style_values(appearance: AppearanceValues, axes: dict[_AxisKey, AxisValues]) -> PlotStyleValues | CurvePlotStyleValues:
    if "x_axis" in axes:
        return CurvePlotStyleValues(
            plot_appearance=appearance, x_axis=axes["x_axis"], y_axis=axes["y_axis"], y2_axis=axes["y2_axis"],
        )
    return PlotStyleValues(plot_appearance=appearance, y_axis=axes["y_axis"])


class PlotStyleDialog(QDialog):
    """按图形类型提供共享外观与坐标轴设置对话框。"""
    def __init__(
        self, parent: QWidget, *, axis_keys: tuple[_AxisKey, ...], backend: str, has_right_axis: bool,
    ):
        super().__init__(parent)
        self.setWindowTitle(ui_text("plot_style.title"))
        self.setObjectName("plotStyleDialog")
        self.setProperty("role", "formDialog")
        self.setMinimumSize(760, 496)
        self.resize(860, 584)
        self._tabs = QTabWidget()
        self._tabs.setObjectName("plotStyleTabs")
        bar_plot = axis_keys == ("y_axis",)
        self.appearance = AppearanceForm(include_lines=not bar_plot)
        self.appearance.set_backend(backend)
        self.appearance.changed.connect(self._refresh_controls)
        self._tabs.addTab(self.appearance, ui_text("plot_style.appearance"))
        self.axes: dict[_AxisKey, AxisForm] = {}
        self._right_enabled = has_right_axis
        for key in axis_keys:
            axis = AxisForm("x" if key == "x_axis" else "y")
            axis.set_backend(backend)
            axis.changed.connect(self._refresh_controls)
            self.axes[key] = axis
            label = ui_text("layer.y_axis" if bar_plot else _AXIS_LABELS[key])
            index = self._tabs.addTab(scroll_plot_options(axis), label)
            if key == "y2_axis" and not has_right_axis:
                self._tabs.setTabEnabled(index, False)
                self._tabs.setTabToolTip(index, ui_text("plot_style.right_axis_hint"))

        self._status = make_label(ui_text("plot_style.numeric_hint"), "empty")
        self._apply = QPushButton(ui_text("common.apply"))
        self._apply.setProperty("variant", "primary")
        self._apply.setDefault(True)
        self._apply.clicked.connect(self.accept)
        cancel = QPushButton(ui_text("common.cancel"))
        cancel.setProperty("variant", "neutral")
        cancel.clicked.connect(self.reject)
        footer, buttons = make_dialog_footer()
        buttons.addWidget(self._status)
        buttons.addStretch()
        buttons.addWidget(cancel)
        buttons.addWidget(self._apply)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(8)
        layout.addWidget(self._tabs, 1)
        layout.addWidget(footer)
        self._refresh_controls()

    def values(self) -> PlotStyleValues | CurvePlotStyleValues:
        """返回外观和当前图形使用的轴配置。"""
        return _style_values(self.appearance.values(), {key: axis.values() for key, axis in self.axes.items()})

    def set_values(self, values: PlotStyleValues):
        # A curve adds X and right Y to the common style payload.
        """按照当前表单包含的轴键回填外观和轴设置。"""
        axis_values = cast(CurvePlotStyleValues, values)
        self.appearance.set_values(values.get("plot_appearance") or {})
        for key, axis in self.axes.items():
            axis.set_values(axis_values.get(key) or {})
        self._refresh_controls()

    def accept(self):
        """仅当外观与可用轴设置编辑完整时接受。"""
        if self._apply.isEnabled():
            super().accept()

    def _refresh_controls(self):
        ready = self.appearance.input_complete() and all(
            axis.input_complete() for key, axis in self.axes.items() if key != "y2_axis" or self._right_enabled
        )
        self._status.setVisible(not ready)
        self._apply.setEnabled(ready)


class PlotStyleButton(QPushButton):
    """保存绘图设置中的样式草稿，并按需打开编辑窗口。"""
    changed = Signal(dict)

    def __init__(self, axis_keys: tuple[_AxisKey, ...]):
        super().__init__(ui_text("plot_style.open"))
        self.setProperty("density", "compact")
        self.setProperty("variant", "neutral")
        self._axis_keys = axis_keys
        self._backend = "matplotlib"
        self._has_right_axis = False
        self._appearance: AppearanceValues = {}
        self._axes: dict[_AxisKey, AxisValues] = {key: {} for key in axis_keys}
        self.clicked.connect(self.open_editor)

    def set_context(self, backend: str, *, has_right_axis: bool = False):
        """记录图形后端和右轴可用性，供下次编辑与提交使用。"""
        self._backend = backend
        self._has_right_axis = has_right_axis

    def set_values(self, values: PlotStyleValues):
        """复制当前外观与轴设置作为按钮持有的草稿。"""
        axis_values = cast(CurvePlotStyleValues, values)
        self._appearance = deepcopy(values.get("plot_appearance") or {})
        self._axes = {key: deepcopy(axis_values.get(key) or {}) for key in self._axis_keys}

    def input_complete(self) -> bool:
        """检查填写的图形尺寸是否包含完整的宽和高。"""
        figsize = self._appearance.get("figsize")
        return figsize is None or (len(figsize) == 2 and all(value is not None for value in figsize))

    def values(self) -> PlotStyleValues | CurvePlotStyleValues:
        """返回可提交的样式副本，并按当前后端过滤不支持的设置。"""
        appearance = deepcopy(self._appearance)
        axes = deepcopy(self._axes)
        if self._axis_keys == ("y_axis",):
            appearance.pop("lines", None)
        if self._backend == "plotly":
            for key in MATPLOTLIB_TICK_FIELDS:
                appearance.get("ticks", {}).pop(key, None)
            appearance.get("legend", {}).pop("draggable", None)
            for axis in axes.values():
                axis.pop("scaler", None)
                if axis.get("scale") in ("symlog", "logit"):
                    axis.pop("scale")
        return _style_values(appearance, axes)

    def open_editor(self):
        """以当前草稿打开样式对话框，接受时保存编辑结果。"""
        dialog = PlotStyleDialog(
            self, axis_keys=self._axis_keys, backend=self._backend, has_right_axis=self._has_right_axis,
        )
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.set_values(_style_values(self._appearance, self._axes))
        dialog.accepted.connect(lambda: self._save(dialog.values()))
        dialog.open()

    def _save(self, values: PlotStyleValues):
        self.set_values(values)
        self.changed.emit(self.values())
