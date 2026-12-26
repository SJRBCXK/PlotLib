"""样品间计算、分组计算与高级公式共用的范围、编辑和试算窗口。"""

from collections.abc import Sequence
from typing import Literal, cast

from PySide6.QtCore import QSignalBlocker, Signal
from PySide6.QtWidgets import QCheckBox, QLabel, QMessageBox, QPlainTextEdit, QVBoxLayout, QWidget

from plotlib.combine import COMBINE_VALUES
from plotlib_gui.i18n import ui_count, ui_text
from plotlib_gui.panels.combine_range import CombineRange, XOverviewDialog
from plotlib_gui.panels.compute import FormulaWindow
from plotlib_gui.panels.data_views import _CheckFilterButton
from plotlib_gui.panels.form_fields import ChoiceField, ComputeXField, blocked_signals
from plotlib_gui.panels.plot_style_dialog import scroll_plot_options
from plotlib_gui.theme.item_badge import BadgeLabel
from plotlib_gui.theme.qt_theme import (
    FormGrid, make_action_button, make_label, make_panel, plain_tooltip,
)
from plotlib_gui.view_types import (
    ChannelItem, CombineComputeValues, CombineMethodItem, CombineMethodValues, ComputeFormValues, DatasetOption,
    FormulaCheckValues, FormulaLayer, FormulaRows, GroupItem, GroupSchemeItem, LayeredCheckValues, SampleItem,
    XCheckValues, XOverviewValues,
)


def _label(name: str) -> str:
    if name in ("std", "sem"):
        return ui_text(f"bar.{name}")
    return ui_text(f"combine.{name}")


class _MethodFields(QWidget):
    """按登记的参数类型建控件。切换方法保留草稿，提交只取当前方法的字段。"""

    changed = Signal()

    def __init__(self, title: str, *, samples: _CheckFilterButton[int] | None = None):
        super().__init__()
        self._methods: dict[str, CombineMethodItem] = {}
        self._fields: dict[str, tuple[QLabel, ChoiceField | _CheckFilterButton[str]]] = {}
        self.members: dict[str, ChoiceField] = {}
        self._member_choices: dict[str, list[tuple[str, int]]] = {}
        self._limited_reference = False
        self._reference_drafts: dict[bool, int] = {}
        self.method = ChoiceField()
        self.method.currentIndexChanged.connect(self._change_method)
        self._form = FormGrid(vertical_spacing=6)
        self._form.add_row(title, self.method)
        self._samples = samples
        self._sample_label = make_label(ui_text("onset.scope"), "label") if samples is not None else None
        if samples is not None:
            self._form.add_row(self._sample_label, samples)
        self._warning = make_label("", "status")
        self._warning.setWordWrap(True)
        self._form.add_span(self._warning)
        self._warning.hide()
        self.setLayout(self._form)

    def set_methods(self, methods: Sequence[CombineMethodItem]):
        self._methods = {method["name"]: method for method in methods}
        choices: list[tuple[str, str | None]] = []
        for method in methods:
            name = method["name"]
            choices.append((_label("reference_method" if name == "reference" else name), name))
            for param in method["parameters"]:
                key = param["name"]
                if key in self._fields:
                    continue
                label = make_label(_label(key), "label")
                field: ChoiceField | _CheckFilterButton[str]
                if param["type"] == "choices":
                    field = _CheckFilterButton[str](_label("stats_all"), "combine.stats_empty", label.text(),
                                                    select_all_by_default=False)
                    field.set_options({value: BadgeLabel("", _label(value)) for value in param["choices"]})
                    field.set_selected(["mean"])
                    field.selection_changed.connect(self.changed.emit)
                else:
                    field = ChoiceField([(_label(value), value) for value in param["choices"]])
                    if param["type"] == "member":
                        self.members[key] = field
                    field.currentIndexChanged.connect(lambda _index: self.changed.emit())
                self._fields[key] = label, field
                self._form.add_row(label, field)
        self.method.set_choices(choices, "summary")
        self._change_method()

    @property
    def stats(self) -> _CheckFilterButton[str]:
        field = self._fields["stats"][1]
        assert isinstance(field, _CheckFilterButton)
        return field

    @property
    def per_member(self) -> bool:
        method = self._methods.get(self.method.currentData())
        return method is not None and method["per_member"]

    def set_members(self, choices: list[tuple[str, int]], *, references: list[tuple[str, int]] | None = None):
        """样品间参考对象随勾选范围刷新，组内位置和组间编号沿用完整候选。"""
        for key, field in self.members.items():
            options = references if key == "reference" and references is not None else choices
            current = field.currentData()
            switched = key == "reference" and self._limited_reference != (references is not None)
            if switched:
                # 两种方法的参考对象各自保留，切换时不把受限范围里的回退值带入两两比较。
                if current is not None:
                    self._reference_drafts[self._limited_reference] = current
                self._limited_reference = references is not None
                current = self._reference_drafts.get(self._limited_reference)
            if not switched and self._member_choices.get(key) == options:
                continue
            self._member_choices[key] = options
            if current not in {value for _, value in options}:
                index = 1 if key == "compare" and len(options) > 1 else 0
                current = options[index][1] if options else None
            field.set_choices(options, current)
            field.setEnabled(bool(options))

    def _change_method(self):
        method = self._methods.get(self.method.currentData())
        active = {param["name"] for param in method["parameters"]} if method else set()
        if self._samples is not None and self._sample_label is not None:
            show_samples = self.method.currentData() != "pair"
            self._sample_label.setVisible(show_samples)
            self._samples.setVisible(show_samples)
        for name, (label, field) in self._fields.items():
            label.setVisible(name in active)
            field.setVisible(name in active)
        self.changed.emit()

    def values(self) -> CombineMethodValues | None:
        method = self._methods.get(self.method.currentData())
        self._warning.hide()
        if method is None or not self.isEnabled():
            return None
        params: dict[str, int | str | list[str]] = {}
        for item in method["parameters"]:
            key = item["name"]
            field = self._fields[key][1]
            value = field.selected_in_order() if isinstance(field, _CheckFilterButton) else field.currentData()
            if value is None or value == []:
                return None
            params[key] = value
        if "compare" in params and params["compare"] == params["reference"]:
            self._warning.setText(_label("invalid_pair"))
            self._warning.show()
            return None
        return {"name": method["name"], "params": params}


class CombineDialog(FormulaWindow):
    """样品间与分组计算可切换方法和分层公式，高级公式直接编辑所有层。

    两页共享范围、X 和分组方案。方法页的 Y 范围在转成步骤时展开为掩码表达式，
    公式页不再重复筛选。只有当前草稿试算成功后才允许创建子数据集。"""

    formula_requested = Signal(object)  # 完整的 ComputeFormValues。
    layered_check_requested = Signal(object)  # LayeredCheckValues。
    x_check_requested = Signal(object)  # XCheckValues。
    scope_changed = Signal(int, object)  # 数据集编号及实际参与计算的样品号，空列表表示没有样品。

    def __init__(self, parent: QWidget | None = None, *, grouped: bool = True,
                 mode: Literal["among", "group", "advanced"] | None = None):
        """接线层可直接传菜单模式；保留原有 grouped 调用，显式 mode 优先。"""
        mode = mode or ("group" if grouped else "among")
        self._advanced = mode == "advanced"
        self._grouped = mode == "group"
        super().__init__(parent, title=_label(mode), scope=None if mode == "advanced" else mode)
        self.setMinimumSize(820, 500)
        self._schemes: dict[str, list[GroupItem]] = {}
        self._samples_by_id: dict[int, str] = {}
        self._draft: ComputeFormValues | None = None
        self._steps: tuple[FormulaRows, list[str]] | None = None
        self._x_request: XCheckValues | None = None
        self._range = CombineRange()
        self._overview = XOverviewDialog(self)
        self._overview.common_requested.connect(self._range.set_common)
        self._range.overview.clicked.connect(self._overview.open)
        self._range.changed.connect(self._refresh)
        self._scheme = ChoiceField()
        self._samples_field = _CheckFilterButton[int](
            ui_text("data_preview.all_samples"), "data_preview.filter_none_samples", ui_text("onset.scope"),
        )
        self._channels = _CheckFilterButton[int](
            ui_text("data_preview.all_channels"), "data_preview.filter_none_channels", ui_text("compute.channels"),
            select_all_by_default=False,
        )
        self._formula_samples = _CheckFilterButton[int](
            ui_text("data_preview.all_samples"), "data_preview.filter_none_samples", ui_text("onset.scope"),
        )
        self._formula_samples.selection_changed.connect(self._refresh)
        self._value = ChoiceField([(_label(value), value) for value in COMBINE_VALUES])
        self._x = ComputeXField(prefer_channel_zero=True)
        self._x_label = make_label(ui_text("compute.x"), "label")
        self._hint = make_label("", "status")
        self._hint.setWordWrap(True)
        self._scheme.currentIndexChanged.connect(self._change_scheme)
        self._x.currentIndexChanged.connect(self._refresh)
        if self._advanced:
            self.resize(960, 608)  # 默认高度容纳三层示例及输出栏。
            self._build_advanced()
            self._refresh()
            return
        self._among = _MethodFields(_label("method"), samples=None if self._grouped else self._samples_field)
        self._within = _MethodFields(_label("within"))
        self._between_enabled = QCheckBox(_label("between_enabled"))
        self._between = _MethodFields(_label("between"))
        self._feed = ChoiceField()
        self._feed_label = make_label(_label("feed"), "label")
        self._keep_value = QCheckBox(_label("keep_value"))
        self._keep_within = QCheckBox(_label("keep_within"))
        self._keep_label = make_label(_label("keep"), "label")
        self._build_settings()
        self._expression = QPlainTextEdit()
        self._expression.setReadOnly(True)
        self._expression.setObjectName("combineSteps")
        self._expression.setAccessibleName(_label("formula"))
        self._expression.setPlaceholderText(_label("formula_hint"))
        self._content.addWidget(self._expression)
        self._steps_button = make_action_button(_label("steps"))
        self._actions.insertWidget(0, self._steps_button)
        self._steps_button.clicked.connect(self._request_steps)
        self._mode.currentChanged.connect(self._change_mode)
        self._samples_field.selection_changed.connect(self._refresh)
        self._channels.selection_changed.connect(self._refresh)
        for field in (self._value, self._feed):
            field.currentIndexChanged.connect(self._refresh)
        for field in (self._among, self._within, self._between):
            field.changed.connect(self._refresh)
        self._between_enabled.toggled.connect(self._refresh)
        self._keep_value.toggled.connect(self._refresh)
        self._keep_within.toggled.connect(self._refresh)
        self._refresh()

    def _build_advanced(self):
        """高级公式只保留分层编辑器和范围，不创建方法页、展开预览或转步骤按钮。"""
        form = FormGrid(vertical_spacing=6)
        form.add_row(ui_text("onset.scope"), self._formula_samples)
        form.add_row(_label("scheme"), self._scheme)
        form.add_row(self._x_label, self._x)
        self._range.set_formula_mode(True)
        form.add_span(self._range)
        form.add_span(self._hint)
        self._inputs = QWidget()
        self._inputs.setLayout(form)
        self._build_formula_page()
        self._formula_layout.insertWidget(0, self._inputs)
        self._mode.tabBar().hide()
        self._align_labels()

    def _build_settings(self):
        form = FormGrid(vertical_spacing=6)
        self._channels_label = make_label(ui_text("compute.channels"), "label")
        self._value_label = make_label(_label("value"), "label")
        self._formula_samples_label = make_label(ui_text("onset.scope"), "label")
        if self._grouped:
            form.add_row(_label("scheme"), self._scheme)
            for field in (self._samples_field, self._formula_samples, self._formula_samples_label, self._among):
                field.setParent(self)
                field.hide()
        else:
            form.add_row(self._formula_samples_label, self._formula_samples)
            for field in (self._within, self._between_enabled, self._between, self._keep_within, self._feed, self._feed_label, self._scheme):
                field.setParent(self)
                field.hide()
        form.add_row(self._channels_label, self._channels)
        form.add_row(self._value_label, self._value)
        form.add_row(self._x_label, self._x)
        form.add_span(self._range)
        form.add_span(self._hint)
        self._inputs = QWidget()
        self._inputs.setLayout(form)
        body = QWidget()
        self._method_layout = layout = QVBoxLayout(body)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(6)
        layout.addWidget(self._inputs)
        keep = FormGrid(vertical_spacing=6)
        keep.add_row(self._keep_label, self._keep_value, stretch_field=False)
        layout.addLayout(keep)
        if self._grouped:
            layout.addWidget(make_label(_label("within_heading"), "formHeading"))
        layout.addWidget(self._within if self._grouped else self._among)
        if self._grouped:
            layout.addSpacing(4)
            layout.addWidget(self._between_enabled)
            feed = FormGrid(vertical_spacing=6)
            feed.add_row(self._feed_label, self._feed)
            layout.addLayout(feed)
            layout.addWidget(self._between)
            layout.addWidget(self._keep_within)
        layout.addStretch(1)
        self._mode.addTab(scroll_plot_options(body), _label("method_tab"))
        self._build_formula_page()

    def _build_formula_page(self):
        formula = QWidget()
        self._formula_layout = QVBoxLayout(formula)
        self._formula_layout.setContentsMargins(12, 6, 12, 6)
        self._formula_layout.setSpacing(4)
        editor = self._build_formula_tab()
        editor_layout = editor.layout()
        assert editor_layout is not None
        editor_layout.setContentsMargins(0, 0, 0, 0)
        self._formula_layout.addWidget(editor, 1)
        # 常规尺寸下仅公式行滚动。长诊断或额外范围字段超出窗口时保留整页滚动。
        self._mode.addTab(scroll_plot_options(formula), ui_text("compute.formula"))
        self._settings.addWidget(self._mode, 1)

    def _change_mode(self):
        formula = self._formula_active()
        layout = self._formula_layout if formula else self._method_layout
        layout.insertWidget(0, self._inputs)
        self._range.set_formula_mode(formula)
        self._range.overview.setEnabled(self._x_request is not None)
        self._draft = None
        self._draft_changed()
        self._refresh()
        if formula:
            self._formula_editor.focus_expression()

    def set_methods(self, methods: Sequence[CombineMethodItem]):
        """各区共用方法登记，组间计算由独立开关控制。"""
        if self._advanced:
            return
        fields = (self._within, self._between) if self._grouped else (self._among,)
        with blocked_signals(*fields):
            for field in fields:
                field.set_methods(methods)
        self._align_labels()
        self._change_scheme()

    def _align_labels(self):
        """两个页签共享输入区，预留隐藏参数的标签宽度，切换方法时不跳列。"""
        grids = self._mode.findChildren(FormGrid)
        width = 0
        for grid in grids:
            for i in range(grid.count()):
                _, col, _, span = cast(tuple[int, int, int, int], grid.getItemPosition(i))
                if col != 0 or span != 1:
                    continue
                item = grid.itemAt(i)
                label = item.widget() if item is not None else None
                if label is not None:
                    label.ensurePolished()
                    width = max(width, label.sizeHint().width())
        for grid in grids:
            grid.setColumnMinimumWidth(0, width)

    def set_source(self, dataset: DatasetOption, samples: Sequence[SampleItem], channels: Sequence[ChannelItem], *,
                   schemes: Sequence[GroupSchemeItem] = (), selected_samples: Sequence[int] | None = None):
        """绑定当前数据集。组内按位置取成员，样品间保留原编号。"""
        same_dataset = self._dataset_id == dataset["id"]
        self._dataset_id = dataset["id"]
        if not same_dataset:
            self._samples = None
            if self._advanced:
                self._scheme.set_choices([], None)
        self.set_dataset_name(dataset["name"])
        self._samples_by_id = {sample["id"]: sample["name"] for sample in samples}
        with blocked_signals(self._samples_field, self._formula_samples):
            self._samples_field.set_options({id_: BadgeLabel(str(id_), name) for id_, name in self._samples_by_id.items()},
                                            reset=not same_dataset)
            self._formula_samples.set_options(
                {id_: BadgeLabel(str(id_), name) for id_, name in self._samples_by_id.items()}, reset=not same_dataset)
            if selected_samples is not None:
                self._samples_field.set_selected(selected_samples)
                self._formula_samples.set_selected(selected_samples)
        self._set_channels(channels, reset=not same_dataset)
        self.set_group_schemes(schemes)

    def set_channels(self, channels: Sequence[ChannelItem]):
        """按实际参与样品回填公共通道，保留仍可用的勾选，按列表顺序提交。"""
        self._set_channels(channels, reset=False)
        self._refresh()

    def _set_channels(self, channels: Sequence[ChannelItem], *, reset: bool):
        choices = {item["id"]: BadgeLabel(f'c{item["id"]}', item["unit"]) for item in channels}
        self._channels.set_options(choices, reset=reset)
        self._x.set_channels(choices)
        self._formula_channels = choices
        self._formula_each.set_options(choices, reset=reset)

    def set_group_schemes(self, schemes: Sequence[GroupSchemeItem]):
        """刷新方案，保留仍然可用的选择。成员变动时需要重新试算。"""
        current = self._scheme.currentData()
        previous = self._schemes.get(current)
        self._schemes = {scheme["name"]: scheme["groups"] for scheme in schemes}
        choices: list[tuple[str, object]] = [(name, name) for name in self._schemes]
        if self._advanced:
            # 未明确选方案时，previous 等次序函数应按样品顺序处理，包括未编组样品。
            choices.insert(0, (_label("no_grouping"), None))
            self._scheme.setEnabled(bool(self._schemes))
        fallback = None if self._advanced else next(iter(self._schemes), None)
        selected = current if current in self._schemes else fallback
        self._scheme.set_choices(choices, selected)
        if (self._grouped or self._advanced) and previous != self._schemes.get(selected or ""):
            self._draft = None
            self._x_request = None
        self._change_scheme()

    def _change_scheme(self):
        if self._grouped or self._advanced:
            groups = self._schemes.get(self._scheme.currentData(), [])
            self._formula_groups = groups
            if self._grouped:
                length = min((len(group["num"]) for group in groups), default=0)
                self._within.set_members([(ui_text("combine.group_member", position=i), i) for i in range(length)])
                self._between.set_members([(f'g{i} · {group["name"]}', i) for i, group in enumerate(groups)])
            self._scheme.setToolTip(plain_tooltip("\n".join(
                f'g{i} · {group["name"]} · ' + ", ".join(str(id_) for id_ in group["num"])
                for i, group in enumerate(groups)
            )))
        self._refresh()

    def _refresh(self):
        """同步可用阶段及中间输出，只有实际提交内容变化才废弃预览。"""
        if self._advanced:
            self._refresh_samples()
            self._refresh_overview()
            self._update_x_hint()
            self._formula_changed()
            return
        value = self._value.currentData()
        formula = self._formula_active()
        for field in (self._channels_label, self._channels, self._value_label, self._value):
            field.setVisible(not formula)
        for field in (self._formula_samples_label, self._formula_samples):
            field.setVisible(formula and not self._grouped)
        show_x = (formula or value in ("curve", "x_at_max", "x_at_min") or self._range.kind.currentData() == "x"
                  or self._range.check.isChecked())
        self._x.setVisible(show_x)
        self._x_label.setVisible(show_x)
        self._keep_value.setVisible(value != "curve")
        if self._grouped:
            self._refresh_groups()
        else:
            self._refresh_samples()
        self._keep_label.setVisible(not self._keep_value.isHidden())
        self._refresh_overview()
        # 方法和页签不改变概况请求，但会改变需要比较的样品范围。
        self._update_x_hint()
        if formula:
            self._formula_changed()
            return
        draft = self._values()
        if draft == self._draft and (draft is not None or self._confirmed is None):
            self._sync_controls()
            return
        self._draft = draft
        self._steps = None
        self._expression.clear()
        self._draft_changed()
        if draft is not None:
            self.formula_requested.emit(draft)

    def _refresh_samples(self):
        """比较对象只决定本次请求的范围，保留用户勾选的样品草稿。"""
        choices = [(f"{id_} · {name}", id_) for id_, name in self._samples_by_id.items()]
        formula = self._formula_active()
        selected = self._formula_samples.selected() if formula else self._samples_field.selected()
        method = None if formula else self._among.method.currentData()
        references = [item for item in choices if item[1] in selected] if method == "reference" else None
        if not self._advanced:
            self._among.set_members(choices, references=references)
        if method == "pair":
            selected = {field.currentData() for field in self._among.members.values() if field.currentData() is not None}
        samples = [id_ for id_ in self._samples_by_id if id_ in selected]
        self._sample_names = {id_: self._samples_by_id[id_] for id_ in samples}
        if samples != self._samples:
            self._samples = samples
            if self._dataset_id is not None:
                self.scope_changed.emit(self._dataset_id, samples.copy())
        count = len(selected)
        self._scope.setText(ui_text("compute.all_samples", count=count) if method != "pair" and count == len(choices)
                            else ui_count("compute.sample_count", count))
        self._hint.setText("" if count else _label("missing_samples"))
        self._hint.setVisible(not count)
        if not self._advanced:
            self._keep_within.hide()

    def _refresh_groups(self):
        groups = self._schemes.get(self._scheme.currentData(), [])
        included = {id_ for group in groups for id_ in group["num"]}
        omitted = [f"{id_} · {name}" for id_, name in self._samples_by_id.items() if id_ not in included]
        scope_key = "combine.group_scope_omitted" if omitted else "combine.group_scope"
        self._scope.setText(ui_text(scope_key, groups=len(groups), samples=len(included), omitted=len(omitted)))
        self._scope.setToolTip(plain_tooltip("\n".join([ui_text("combine.omitted", count=len(omitted)), *omitted]))
                               if omitted else "")
        self._sample_names = {id_: name for id_, name in self._samples_by_id.items() if id_ in included}
        self._within.setEnabled(bool(included))
        self._between_enabled.setEnabled(bool(included) and not self._within.per_member)
        between = self._between_enabled.isEnabled() and self._between_enabled.isChecked()
        self._between.setVisible(between)
        self._between.setEnabled(between)
        self._keep_within.setVisible(between)
        stats = self._within.stats.selected_in_order() if self._within.method.currentData() == "summary" else []
        needs_feed = between and len(stats) > 1
        self._feed_label.setVisible(needs_feed)
        self._feed.setVisible(needs_feed)
        if needs_feed:
            self._feed.set_choices([(_label(stat), stat) for stat in stats], self._feed.currentData())
            self._feed.setPlaceholderText(_label("select_feed"))
        hint = ""
        self._within.method.setToolTip(_label("group_hint"))
        if not self._schemes:
            hint = _label("missing_scheme")
        elif not included:
            hint = _label("scheme_empty")
        elif self._formula_active():
            hint = ""
        elif self._within.per_member:
            hint = _label("no_between")
        elif self._within.method.currentData() == "pair" and groups:
            shortest = min(groups, key=lambda group: len(group["num"]))
            if len(shortest["num"]) < 2:
                hint = ui_text("combine.short_group", name=shortest["name"], count=len(shortest["num"]))
        self._hint.setText(hint)
        self._hint.setVisible(bool(hint))

    def _x_values(self) -> XCheckValues | None:
        if self._dataset_id is None or not self._range.valid() or not self._sample_names:
            return None
        return {"dataset": self._dataset_id, "samples": None if self._samples is None else self._samples.copy(),
                "x": self._x.currentData(), "range": self._range.value_range(),
                "x_tolerance": self._range.x_tolerance(), "group_scheme": self._scheme.currentData() if self._grouped or self._advanced else None}

    def _refresh_overview(self):
        values = self._x_values()
        if values == self._x_request:
            return
        self._x_request = values
        self._overview.set_message(_label("x_pending"))
        self._range.overview.setEnabled(values is not None)
        if values is not None:
            self.x_check_requested.emit(values)

    def _update_x_hint(self):
        within_only = self._grouped and not self._formula_active() and not self._between.isEnabled()
        difference = self._overview.max_difference(within_only)
        show = not self._x.isHidden() and not self._range.check.isChecked() and difference > 0
        self._range.difference.setText(ui_text("combine.x_difference", value=f"{difference:.6g}") if show else "")
        self._range.difference.setVisible(show)

    def set_x_overview(self, values: XCheckValues, overview: XOverviewValues):
        if values == self._x_request:
            self._overview.set_overview(overview, check_x=values["x_tolerance"] is not None)
            self._update_x_hint()

    def set_x_overview_error(self, values: XCheckValues, message: str):
        if values == self._x_request:
            self._overview.set_message(message)
            self._update_x_hint()

    def _layered_request(self) -> LayeredCheckValues | None:
        values = self._x_values()
        if values is None:
            return None
        return {**values, "rows": self._formula_editor.values(), "outputs": self._selected_formula_outputs(),
                "scope": self._formula_scope}

    def _request_formula_check(self):
        values = self._layered_request()
        if values is not None and any(row[1].strip() for row in values["rows"]):
            self.layered_check_requested.emit(values)

    def set_layered_check(self, values: LayeredCheckValues, check: FormulaCheckValues):
        if self._formula_active() and values == self._layered_request():
            self._apply_formula_check(check)

    def _values(self) -> ComputeFormValues | None:
        values = self._x_values()
        if values is None:
            return None
        if self._formula_active():
            formula = self._formula_values()
            if formula is None:
                return None
            result: ComputeFormValues = {**values, "step": formula, "title": None}
            if self._formula_scope is not None:
                result["scope"] = self._formula_scope
            return result
        channels = self._channels.selected_in_order()
        if self._dataset_id is None or not channels:
            return None
        primary = self._within if self._grouped else self._among
        method = primary.values()
        if method is None:
            return None
        between = self._between.values() if self._grouped else None
        if self._grouped and self._between.isEnabled() and between is None:
            return None
        feed = self._feed.currentData() if not self._feed.isHidden() else None
        if not self._feed.isHidden() and feed is None:
            return None
        keep: list[Literal["value", "within"]] = []
        if self._keep_value.isChecked() and not self._keep_value.isHidden():
            keep.append("value")
        if self._keep_within.isChecked() and between is not None:
            keep.append("within")
        step: CombineComputeValues = {
            "kind": "combine", "channels": channels, "value": self._value.currentData(),
            "among": None if self._grouped else method, "within": method if self._grouped else None,
            "between": between, "feed": feed, "keep": keep,
        }
        if self._x.isHidden():
            values["x"] = None
        assert self._formula_scope is not None
        return {**values, "step": step, "title": None, "scope": self._formula_scope}

    def _preview_inputs(self, values: ComputeFormValues) -> set[int]:
        inputs = super()._preview_inputs(values)
        if self._formula_active() and self._check is not None:
            inputs.update(self._check["channels"])
        return inputs

    def set_formula(self, values: ComputeFormValues, rows: FormulaRows, outputs: list[str], layer: FormulaLayer):
        """只接受当前草稿的展开结果，展示与转成步骤共用同一份行和输出。"""
        if values != self._draft or self._formula_active():
            return
        self._steps = list(rows), list(outputs)
        lines = [f'{_label("layer_" + (row[2] if len(row) == 3 else "sample"))}\n{row[0]} = {row[1]}' for row in rows]
        lines.append(ui_text("combine.output", layer=_label(f"layer_{layer}")) + "\n" + ", ".join(outputs))
        self._expression.setPlainText("\n\n".join(lines))
        self._sync_controls()

    def set_formula_error(self, values: ComputeFormValues, message: str):
        if values == self._draft and not self._formula_active():
            self._steps = None
            self._expression.setPlainText(message)
            self._draft_changed()

    def _sync_controls(self):
        super()._sync_controls()
        if self._advanced:
            return
        formula = self._formula_active()
        if not formula and self._steps is None:
            self._preview_button.setEnabled(False)
            self._create_button.setEnabled(False)
        self._steps_button.setVisible(not formula)
        self._steps_button.setEnabled(self._steps is not None and not self._busy)
        self._result_filters.setVisible(formula or self._confirmed is not None)
        self._result_heading.setText(_label("formula") if not formula and self._confirmed is None else ui_text("compute.result"))
        if self._confirmed is None:
            self._content.setCurrentWidget(self._empty if formula else self._expression)

    def _request_steps(self):
        if self._steps is None or self._draft is None or self._busy:
            return
        step = self._draft["step"]
        assert step["kind"] == "combine"
        rows, outputs = self._steps
        if any(row[1].strip() for row in self._formula_editor.values()) and self._formula_editor.values() != rows:
            choice = QMessageBox.question(self, self.windowTitle(), _label("overwrite_steps"),
                                          QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                          QMessageBox.StandardButton.No)
            if choice != QMessageBox.StandardButton.Yes:
                return
        if self._samples is not None:
            with QSignalBlocker(self._formula_samples):
                self._formula_samples.set_selected(self._samples)
        self.set_formula_rows(rows, outputs=outputs, each=step["channels"])
        self._mode.setCurrentIndex(1)
