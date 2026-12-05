"""编辑批次前的冲突确认，以及从 Plotly「全部页」选择独立页。"""

from collections.abc import Mapping, Sequence

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget

from plotlib_gui.i18n import ui_text
from plotlib_gui.panels.form_fields import ChoiceField
from plotlib_gui.theme.qt_theme import FormGrid, make_label
from plotlib_gui.view_types import BatchEditConflictValues, EditFigureKey

_FIELD_LABELS = {
    "appearance": "plot_style.appearance",
    "bar_mode": "bar.mode",
    "bar_width": "bar.width",
    "cmap": "appearance.sample_color",
    "color": "common.color",
    "colorbar": "curve.colorbar",
    "figsize": "edit.size",
    "figure_formatter": "edit.field.figure_formatter",
    "formatters": "edit.field.formatters",
    "label": "edit.legend_text",
    "layout": "edit.field.layout",
    "legend_title": "common.legend_title",
    "members": "edit.members",
    "name": "edit.name",
    "neglog": "edit.field.neglog",
    "renderer": "edit.field.renderer",
    "rows": "edit.rows",
    "style": "edit.field.style",
    "x_axis": "axis.x",
    "x_title": "edit.x_title",
    "x_unit": "edit.x_title",
    "y_axis": "axis.y_left",
    "y_title": "edit.y_title",
    "y_unit": "edit.y_title",
    "y2_axis": "axis.y_right",
    "y2_title": "edit.y2_title",
    "y2_unit": "edit.y2_title",
}


def format_edit_fields(fields: Sequence[str]) -> str:
    """显示界面字段名称，并保留尚无文案的字段标识。"""
    return ", ".join(ui_text(_FIELD_LABELS[field]) if field in _FIELD_LABELS else field for field in fields)


def _decisions(dialog: QDialog, accept_key: str) -> tuple[QDialogButtonBox, QPushButton]:
    buttons = QDialogButtonBox()
    cancel = buttons.addButton(ui_text("common.cancel"), QDialogButtonBox.ButtonRole.RejectRole)
    accept = buttons.addButton(ui_text(accept_key), QDialogButtonBox.ButtonRole.AcceptRole)
    accept.setProperty("variant", "primary")
    accept.setAutoDefault(False)
    cancel.setProperty("variant", "neutral")
    cancel.setDefault(True)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    return buttons, accept


class BatchEditConflictDialog(QDialog):
    """显示候选批次会暂时跳过的单图修改。

    调用方可提供图键到标题的映射。关闭和 Esc 取消操作，候选由会话释放。
    """

    def __init__(self, conflict: BatchEditConflictValues, parent: QWidget | None = None,
                 *, titles: Mapping[EditFigureKey, str] | None = None):
        super().__init__(parent)
        self.setWindowTitle(ui_text("edit.batch"))
        self.setProperty("role", "formDialog")
        self.resize(600, 328)
        prompt = make_label(ui_text("edit.conflicts"), "heading")
        prompt.setWordWrap(True)
        lines = []
        for issue in conflict["issues"]:
            key = issue["ref"]["key"]
            try:
                reason = ui_text(f"edit.skip.{issue['code']}")
            except KeyError:
                reason = issue["code"]
            figure = titles.get(key, str(key)) if titles else str(key)
            parts = [ui_text("edit.conflict_figure", figure=figure)]
            target = issue["target"]
            if target[0] == "curve":
                parts.append(ui_text("edit.curve", sample=target[1], layer=target[2]))
            elif target[0] == "member":
                parts.append(ui_text("common.sample_no", sample=target[1]))
            elif target[0] == "bar":
                parts.append(f"{ui_text('bar.series')} {target[2]}")
            if issue["fields"]:
                parts.append(format_edit_fields(issue["fields"]))
            lines.append(" · ".join([*parts, reason]))
        details = QPlainTextEdit("\n".join(lines))
        details.setReadOnly(True)
        details.setAccessibleName(prompt.text())
        buttons, _ = _decisions(self, "edit.continue")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(16)
        layout.addWidget(prompt)
        layout.addWidget(details, 1)
        layout.addWidget(buttons)


class FigurePageDialog(QDialog):
    """从实际页顺序中选取一张独立图，重复页名也按图键区分。"""

    def __init__(self, pages: Sequence[tuple[EditFigureKey, str]], parent: QWidget | None = None,
                 *, initial_key: EditFigureKey | None = None, for_edit: bool = True):
        super().__init__(parent)
        title = ui_text("edit.choose_page" if for_edit else "edit.open_page")
        self.setWindowTitle(title)
        self.setProperty("role", "formDialog")
        self.resize(470, 156)
        self._page = ChoiceField((f"{index} · {name}", key) for index, (key, name) in enumerate(pages, start=1))
        if pages:
            # Qt 查找选项时会把数字字符串和整数判为相等，按 Python 图键定位初始页。
            initial_row = next((index for index, (key, _) in enumerate(pages) if key == initial_key), 0)
            self._page.setCurrentIndex(initial_row)
        self._page.setAccessibleName(title)
        self._page.currentTextChanged.connect(self._page.setToolTip)
        self._page.setToolTip(self._page.currentText())
        form = FormGrid()
        form.add_row(ui_text("edit.page"), self._page)
        buttons, accept = _decisions(self, "edit.figure" if for_edit else "common.confirm")
        accept.setEnabled(bool(pages))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(16)
        layout.addLayout(form)
        layout.addWidget(buttons, alignment=Qt.AlignmentFlag.AlignRight)

    def selected_key(self) -> EditFigureKey | None:
        """读取独立图键。调用方应先判断对话框是否已接受。"""
        return self._page.currentData()
