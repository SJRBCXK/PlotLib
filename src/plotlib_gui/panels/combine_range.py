"""样品间计算、分组计算和高级公式共用的范围与 X 概况。

X 范围限定参与计算的数据，核对 X 控制逐点比较的容差。仅查看概况不会更改草稿。"""

from math import isfinite
from statistics import median

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QDialog, QHeaderView, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from plotlib_gui.i18n import ui_text
from plotlib_gui.panels.form_fields import ChoiceField, NumberField, XRangeField, blocked_signals
from plotlib_gui.theme.qt_theme import FormGrid, make_action_button, make_dialog_footer, make_input_row, make_label
from plotlib_gui.view_types import ValueRangeValues, XOverviewValues


class CombineRange(QWidget):
    """每种范围独立保留端点。公式页只提供序号和 X 裁切。"""

    changed = Signal()

    def __init__(self):
        super().__init__()
        self.kind = ChoiceField()
        self._bounds = {key: XRangeField(ui_text("combine.unlimited")) for key in ("index", "x", "y")}
        self.check = QCheckBox(ui_text("combine.x_check"))
        self.check.setToolTip(ui_text("combine.x_hint"))
        self.tolerance = NumberField("0")
        self.tolerance.setAccessibleName(ui_text("combine.x_tolerance"))
        self.tolerance.set_number(0)
        self.tolerance.setToolTip(ui_text("combine.x_hint"))
        self.overview = make_action_button(ui_text("combine.overview"), compact=True)
        self._error = make_label("", "status")
        self._error.setProperty("level", "error")
        self._error.setWordWrap(True)
        form = FormGrid(vertical_spacing=6)
        form.add_row(ui_text("combine.range"), self.kind)
        for field in self._bounds.values():
            field.start.setAccessibleName(ui_text("combine.range_low"))
            field.stop.setAccessibleName(ui_text("combine.range_high"))
            form.add_row(None, field)
            field.changed.connect(self._change)
        form.add_row(None, make_input_row((self.tolerance, 1), (self.overview, 0)))
        form.addWidget(self.check, form.rowCount() - 1, 0)
        self.difference = make_label("", "status")
        self.difference.hide()
        form.add_span(self.difference)
        form.add_span(self._error)
        self.setLayout(form)
        self.kind.currentIndexChanged.connect(self._change)
        self.check.toggled.connect(self._change)
        self.tolerance.textChanged.connect(self._change)
        self._method_kind = "all"
        self._formula = False
        self.set_formula_mode(False)

    def set_formula_mode(self, formula: bool):
        if formula and not self._formula:
            self._method_kind = self.kind.currentData()
        self._formula = formula
        choices = ["all", "index", "x"] if formula else ["all", "index", "x", "y"]
        kind = self.kind.currentData()
        if not formula and self._method_kind == "y":
            kind = self._method_kind
        self.kind.set_choices([(ui_text(f"combine.range_{key}"), key) for key in choices],
                              kind if kind in choices else "all")
        self._sync()

    def set_common(self, low: float, high: float):
        """用概况返回的实际边界更新 X 范围，只发一次变更。"""
        field = self._bounds["x"]
        with blocked_signals(self.kind, field):
            self.kind.set_value("x")
            field.start.set_number(low)
            field.stop.set_number(high)
        self._change()

    def _change(self):
        self._sync()
        self.changed.emit()

    def _sync(self):
        kind = self.kind.currentData()
        for key, field in self._bounds.items():
            field.setVisible(key == kind)
        self.kind.setToolTip(ui_text("combine.y_range_hint" if kind == "y" else "combine.range_hint"))
        self.tolerance.setEnabled(self.check.isChecked())
        error = ""
        if kind in self._bounds:
            bounds = self._bounds[kind].bounds()
            if bounds is None:
                error = ui_text("combine.invalid_range")
            elif kind == "index" and any(v is not None and (v < 0 or not v.is_integer()) for v in bounds):
                error = ui_text("combine.invalid_index")
        if self.check.isChecked() and self.x_tolerance() is None:
            error = ui_text("combine.x_invalid")
        self._error.setText(error)
        self._error.setVisible(bool(error))

    def valid(self) -> bool:
        return not self._error.text()

    def value_range(self) -> ValueRangeValues | None:
        kind = self.kind.currentData()
        if kind == "all":
            return None
        bounds = self._bounds[kind].bounds()
        if bounds is None or bounds == [None, None]:
            return None
        return {"by": kind, "low": bounds[0], "high": bounds[1]}

    def x_tolerance(self) -> float | None:
        if not self.check.isChecked():
            return None
        value = self.tolerance.number()
        return value if value is not None and isfinite(value) and value >= 0 else None


class XOverviewDialog(QDialog):
    """只读核对表。全体和组内的比较分别以各自首个样品为基准。"""

    common_requested = Signal(float, float)

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setProperty("role", "formDialog")
        self.setWindowTitle(ui_text("combine.overview"))
        self.setMinimumSize(640, 340)
        self.resize(950, 440)
        self._differences = (0.0, 0.0)
        self._summary = make_label("", "status")
        self._summary.setWordWrap(True)
        self._table = QTableWidget()
        self._table.setObjectName("dataPreviewTable")
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.verticalHeader().hide()
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self._common = make_action_button(ui_text("combine.apply_common"))
        self._common.setEnabled(False)
        self._common.clicked.connect(self._use_common)
        self._interval: list[float] | None = None
        close = make_action_button(ui_text("common.close"))
        close.clicked.connect(self.reject)
        footer, actions = make_dialog_footer()
        actions.addStretch(1)
        actions.addWidget(self._common)
        actions.addWidget(close)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)
        layout.addWidget(make_label(ui_text("combine.overview"), "heading"))
        layout.addWidget(self._summary)
        layout.addWidget(self._table, 1)
        layout.addWidget(footer)

    def set_message(self, message: str):
        self._differences = (0.0, 0.0)
        self._summary.setText(message)
        self._table.setRowCount(0)
        self._interval = None
        self._common.setEnabled(False)

    def max_difference(self, within_only: bool) -> float:
        """只按组内计算时，忽略各组之间允许存在的 X 偏移。"""
        return self._differences[1 if within_only else 0]

    def set_overview(self, overview: XOverviewValues, *, check_x: bool):
        # 仅过滤提示中的舍入噪声。概况表保留原始差值，计算仍按用户设定核对。
        samples = overview["samples"]
        steps = [abs(step) for row in samples if (step := row["step"]) and isfinite(step)]
        threshold = median(steps) * 1e-6 if steps else 0.0
        overall = max((row["difference"] or 0.0 for row in samples), default=0.0)
        within = max((row["group_difference"] or 0.0 for row in samples), default=0.0)
        self._differences = (overall if overall >= threshold else 0.0, within if within >= threshold else 0.0)
        grouped = overview["group_matches"] is not None
        self._interval = overview["common"]
        self._common.setEnabled(self._interval is not None)
        def status(ok: bool | None) -> str:
            if ok is None:
                return "—"
            if check_x:
                return ui_text("combine.match" if ok else "combine.mismatch")
            return ui_text("combine.rows_match" if ok else "combine.rows_mismatch")

        summary = [ui_text("combine.all_match", status=status(overview["matches"]))]
        if grouped:
            summary.append(ui_text("combine.group_match", status=status(overview["group_matches"])))
        if self._interval:
            summary.append(f'{ui_text("combine.common")}  {self._interval[0]:.12g} – {self._interval[1]:.12g}')
        else:
            summary.append(ui_text("combine.no_common"))
        self._summary.setText(" · ".join(summary))
        titles = [ui_text("common.sample"), *[ui_text(f"combine.{key}") for key in
                  ("rows", "x_min", "x_max", "step", "difference", "all_status" if check_x else "all_rows")]]
        if grouped:
            titles = [ui_text("common.group"), *titles, ui_text("combine.group_diff"),
                      ui_text("combine.group_status" if check_x else "combine.group_rows")]
        self._table.setColumnCount(len(titles))
        self._table.setHorizontalHeaderLabels(titles)
        self._table.setRowCount(len(overview["samples"]))
        for row, sample in enumerate(overview["samples"]):
            values = [f'{sample["id"]} · {sample["name"]}', str(sample["rows"]),
                      *["—" if value is None else f"{value:.12g}" for value in
                        (sample["low"], sample["high"], sample["step"], sample["difference"])],
                      status(sample["matches"])]
            if grouped:
                diff = sample["group_difference"]
                values = [sample["group"] or "", *values, "—" if diff is None else f"{diff:.12g}",
                          status(sample["group_matches"])]
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                if column > int(grouped):
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self._table.setItem(row, column, item)

    def _use_common(self):
        if self._interval is not None:
            self.common_requested.emit(*self._interval)
            self.accept()
