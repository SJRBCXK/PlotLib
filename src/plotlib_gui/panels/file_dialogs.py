"""收集数据导入和图形导出的路径及选项。

对话框在提交前检查输入，向接线层发出路径或导出设置。
"""

from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from plotlib_gui.i18n import ui_count, ui_text
from plotlib_gui.panels.form_fields import ChoiceField
from plotlib_gui.theme.qt_theme import ElidedLabel, FormGrid, make_dialog_footer, make_input_row, make_label
from plotlib_gui.view_types import (
    DataExportFormat, DataExportLayout, DataExportScope, DataExportScopeValues, DataExportValues, EditTableType,
    ExportFormat, ExportScope, ExportValues,
)


# Data import

class ImportDialog(QDialog):
    """收集导入路径和每个样品占用的源文件列数。"""
    open_requested = Signal(str, int)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(ui_text("import.title"))
        self.setProperty("role", "formDialog")
        self.setMinimumWidth(480)

        self._path = QLineEdit()
        self._path.setPlaceholderText(ui_text("import.path_placeholder"))
        browse = QPushButton(ui_text("common.browse"))
        browse.setProperty("density", "compact")
        browse.setProperty("role", "browseButton")
        browse.setProperty("variant", "neutral")
        browse.clicked.connect(self._browse)
        path_row = make_input_row((self._path, 1), (browse, 0))

        self._columns = QSpinBox()
        self._columns.setRange(2, 2_147_483_647)
        self._columns.setFixedWidth(112)
        hint = make_label(ui_text("import.layout_hint"), "empty")
        hint.setWordWrap(True)
        hint.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)

        form = FormGrid(horizontal_spacing=16, vertical_spacing=12)
        path_label = make_label(ui_text("import.file"), "label")
        path_label.setBuddy(self._path)
        form.add_row(path_label, path_row)
        form.add_row(ui_text("import.columns_per_sample"), self._columns, stretch_field=False)
        form.add_span(hint)

        cancel = QPushButton(ui_text("common.cancel"))
        cancel.setProperty("variant", "neutral")
        cancel.clicked.connect(self.reject)
        self._submit = QPushButton(ui_text("import.submit"))
        self._submit.setProperty("variant", "primary")
        self._submit.setDefault(True)
        self._submit.clicked.connect(self.accept)
        self._submit.setEnabled(False)
        self._path.textChanged.connect(lambda text: self._submit.setEnabled(bool(text.strip())))
        footer, buttons = make_dialog_footer()
        buttons.addStretch()
        buttons.addWidget(cancel)
        buttons.addWidget(self._submit)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(8)
        layout.addWidget(make_label(ui_text("import.title"), "heading"))
        layout.addLayout(form)
        layout.addWidget(footer)
        self.setTabOrder(self._path, browse)
        self.setTabOrder(browse, self._columns)
        self.setTabOrder(self._columns, cancel)
        self.setTabOrder(cancel, self._submit)

    def set_path(self, path: str):
        """把已知路径填入路径字段。"""
        self._path.setText(path)

    def set_columns_per_sample(self, columns: int):
        """设置源文件每个样品所占的列数。"""
        self._columns.setValue(columns)

    def accept(self):
        """输入完整时发出导入请求，由接线层执行读取。"""
        path = self._path.text().strip()
        if path:
            columns = self._columns.value()
            super().accept()
            self.open_requested.emit(path, columns)

    def _browse(self):
        path, _ = QFileDialog.getOpenFileName(
            self, ui_text("import.choose_file"), self._path.text(), ui_text("filters.data"),
        )
        if path:
            self.set_path(path)


# Figure export

_FORMATS = (("PNG", "png"), ("SVG", "svg"), ("PDF", "pdf"))
_EXTENSIONS = {".html", *(f".{value}" for _, value in _FORMATS)}


class _ExportDialogBase(QDialog):
    """文件导出共用的忙碌状态与覆盖确认。"""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._busy = False
        self.setProperty("role", "formDialog")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setMinimumWidth(540)

    def set_busy(self, busy: bool):
        """导出期间锁定设置与关闭入口，解除后恢复输入状态。"""
        self._busy = busy
        self._refresh_controls()

    def _refresh_controls(self):
        raise NotImplementedError

    def reject(self):
        if not self._busy:
            super().reject()

    def closeEvent(self, event: QCloseEvent):
        if self._busy:
            event.ignore()
            return
        super().closeEvent(event)

    def confirm_overwrite(self, count: int, name: str) -> bool:
        """一次确认全部同名文件，显示冲突数量和首个文件名，默认拒绝。"""
        dialog = QMessageBox(self)
        dialog.setWindowTitle(ui_text("export.overwrite_title"))
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText(ui_count("export.overwrite_prompt", count, name=name))
        yes = dialog.addButton(ui_text("common.yes"), QMessageBox.ButtonRole.AcceptRole)
        no = dialog.addButton(ui_text("common.no"), QMessageBox.ButtonRole.RejectRole)
        yes.setProperty("variant", "primary")
        no.setProperty("variant", "neutral")
        dialog.setDefaultButton(no)
        dialog.setEscapeButton(no)
        dialog.exec()
        confirmed = dialog.clickedButton() is yes
        dialog.deleteLater()
        return confirmed


class ExportDialog(_ExportDialogBase):
    """根据图形后端和所选范围收集导出参数。"""
    export_requested = Signal(dict)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(ui_text("export.title"))
        self._paths = {"figure": "", "batch": "", "selected": ""}

        self._title = ElidedLabel()
        self._title.setProperty("role", "empty")
        self._scope = ChoiceField(((ui_text("export.current"), "figure"), (ui_text("export.batch"), "batch")))
        self._format = ChoiceField(_FORMATS)
        self._format_note = make_label(ui_text("export.mixed_hint"), "status")
        self._format_note.setWordWrap(True)
        self._format_note.hide()
        self._dpi = QSpinBox()
        self._dpi.setRange(1, 2_147_483_647)
        self._dpi.setValue(300)
        self._dpi.setFixedWidth(112)
        self._dpi.setToolTip(ui_text("export.png_dpi"))

        self._path = QLineEdit()
        self._path_label = make_label(ui_text("export.file"), "label")
        self._path_label.setBuddy(self._path)
        self._browse_button = QPushButton(ui_text("common.browse"))
        self._browse_button.setProperty("density", "compact")
        self._browse_button.setProperty("role", "browseButton")
        self._browse_button.setProperty("variant", "neutral")
        self._browse_button.clicked.connect(self._browse)
        path_row = make_input_row((self._path, 1), (self._browse_button, 0))

        form = FormGrid(horizontal_spacing=16, vertical_spacing=12)
        form.add_row(ui_text("export.scope"), self._scope)
        form.add_row(ui_text("export.format"), self._format)
        form.add_span(self._format_note)
        form.add_row(ui_text("export.dpi"), self._dpi, stretch_field=False)
        form.add_row(self._path_label, path_row)

        self._cancel = QPushButton(ui_text("common.cancel"))
        self._cancel.setProperty("variant", "neutral")
        self._cancel.clicked.connect(self.reject)
        self._submit = QPushButton(ui_text("common.export"))
        self._submit.setProperty("variant", "primary")
        self._submit.setDefault(True)
        self._submit.clicked.connect(self.accept)
        footer, buttons = make_dialog_footer()
        buttons.addStretch()
        buttons.addWidget(self._cancel)
        buttons.addWidget(self._submit)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(8)
        layout.addWidget(make_label(ui_text("export.title"), "heading"))
        layout.addWidget(self._title)
        layout.addLayout(form)
        layout.addWidget(footer)
        self._scope.currentIndexChanged.connect(self._refresh_scope)
        self._format.currentIndexChanged.connect(self._refresh_format)
        self._path.textChanged.connect(self._record_path)
        self.set_target("")

    def set_target(self, title: str, backend: str = "matplotlib", *, has_figure: bool = True,
                   scope: ExportScope = "figure", count: int | None = None):
        """设置目标标题、可选范围及后端。

        ``plotly`` 只提供 HTML，``mixed`` 的图片格式用于 Matplotlib 部分。
        多选时传 ``scope="selected"`` 和可选的项目数量 ``count``，范围固定为目录导出。
        """
        self._title.set_full_text(title)
        self._title.setVisible(bool(title))
        if scope == "selected":
            label = ui_text("export.selected") if count is None else ui_text("export.selected_count", count=count)
            scopes = [(label, "selected")]
        elif has_figure:
            scopes = [(ui_text("export.current"), "figure"), (ui_text("export.batch"), "batch")]
        else:
            scopes = [(ui_text("export.batch"), "batch")]
            scope = "batch"
        self._scope.set_choices(scopes, scope)
        if backend == "plotly":
            self._format.set_choices(((ui_text("export.html"), "html"),), "html")
        else:
            self._format.set_choices(_FORMATS, "png")
        self._format_note.setVisible(backend == "mixed")
        self._paths = {"figure": "", "batch": "", "selected": ""}
        self._refresh_scope()

    def set_path(self, path: str, *, scope: ExportScope | None = None):
        """填入当前或指定范围的默认路径，切换范围时分别保留。"""
        target = self._scope.currentData() if scope is None else scope
        self._paths[target] = path
        if target == self._scope.currentData():
            self._path.setText(path)

    def set_format(self, format_name: ExportFormat):
        """所选格式可用时切换到该格式。"""
        if self._format.findData(format_name) >= 0:
            self._format.set_value(format_name)

    def values(self) -> ExportValues:
        """整理导出请求，单图路径的扩展名按所选格式生成。"""
        scope = self._scope.currentData()
        format_name = self._format.currentData()
        path = self._path.text().strip()
        if path and scope == "figure":
            suffix = Path(path).suffix
            if suffix.lower() in _EXTENSIONS:
                path = path.removesuffix(suffix)
            path = f"{path}.{format_name}"
        return {"scope": scope, "format": format_name, "dpi": self._dpi.value() if format_name == "png" else None, "path": path}

    def accept(self):
        """发出导出设置。接线层写出成功后调用 ``done(Accepted)`` 关闭。"""
        if self._submit.isEnabled():
            self.export_requested.emit(self.values())

    def _refresh_scope(self):
        scope = self._scope.currentData()
        self._path_label.setText(ui_text("export.directory") if scope != "figure" else ui_text("export.file"))
        self._path.setPlaceholderText(ui_text("export.directory_placeholder") if scope != "figure" else ui_text("export.file_placeholder"))
        with QSignalBlocker(self._path):
            self._path.setText(self._paths[scope])
        self._refresh_format()

    def _refresh_format(self):
        """同步单图文件名的扩展名，目录路径随范围独立保留。"""
        if self._scope.currentData() == "figure" and self._path.text().strip():
            self._path.setText(self.values()["path"])
        self._refresh_controls()

    def _refresh_controls(self):
        available = not self._busy
        self._scope.setEnabled(available and self._scope.count() > 1)
        self._format.setEnabled(available and self._format.count() > 1)
        self._dpi.setEnabled(available and self._format.currentData() == "png")
        self._path.setEnabled(available)
        self._browse_button.setEnabled(available)
        self._cancel.setEnabled(available)
        self._submit.setEnabled(available and bool(self._path.text().strip()))

    def _record_path(self, text: str):
        self._paths[self._scope.currentData()] = text
        self._refresh_controls()

    def _browse(self):
        path = self._path.text().strip()
        if self._scope.currentData() != "figure":
            selected = QFileDialog.getExistingDirectory(self, ui_text("export.choose_directory"), path)
        else:
            extension = self._format.currentData()
            selected, _ = QFileDialog.getSaveFileName(
                self, ui_text("export.save_figure"), path, f"{self._format.currentText()} (*.{extension})",
                options=QFileDialog.Option.DontConfirmOverwrite,
            )
        if selected:
            self.set_path(selected)


class DataExportDialog(_ExportDialogBase):
    """收集只读数据快照的导出范围、布局、格式和目标文件。"""

    export_requested = Signal(dict)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(ui_text("data_export.title"))
        self._scopes: dict[DataExportScope, DataExportScopeValues] = {}
        self._title = ElidedLabel()
        self._title.setProperty("role", "empty")
        self._scope = ChoiceField()
        self._summary = make_label("", "status")
        self._layout = ChoiceField(((ui_text("data_export.standard"), "standard"), (ui_text("data_export.plain"), "plain")))
        self._format = ChoiceField((("CSV", "csv"), ("XLSX", "xlsx")))
        self._layout_note = make_label("", "status")
        self._layout_note.setWordWrap(True)
        self._issue = make_label("", "status")
        self._issue.setTextFormat(Qt.TextFormat.PlainText)
        self._issue.setWordWrap(True)
        self._issue.setProperty("level", "error")

        self._path = QLineEdit()
        self._path.setPlaceholderText(ui_text("export.file_placeholder"))
        self._browse_button = QPushButton(ui_text("common.browse"))
        self._browse_button.setProperty("density", "compact")
        self._browse_button.setProperty("role", "browseButton")
        self._browse_button.setProperty("variant", "neutral")
        self._browse_button.clicked.connect(self._browse)
        path_row = make_input_row((self._path, 1), (self._browse_button, 0))
        path_label = make_label(ui_text("export.file"), "label")
        path_label.setBuddy(self._path)

        form = FormGrid(horizontal_spacing=16, vertical_spacing=12)
        form.add_row(ui_text("export.scope"), self._scope)
        form.add_span(self._summary)
        form.add_row(ui_text("data_export.layout"), self._layout)
        form.add_span(self._layout_note)
        form.add_row(ui_text("export.format"), self._format)
        form.add_row(path_label, path_row)
        form.add_span(self._issue)

        self._cancel = QPushButton(ui_text("common.cancel"))
        self._cancel.setProperty("variant", "neutral")
        self._cancel.clicked.connect(self.reject)
        self._submit = QPushButton(ui_text("common.export"))
        self._submit.setProperty("variant", "primary")
        self._submit.setDefault(True)
        self._submit.clicked.connect(self.accept)
        footer, buttons = make_dialog_footer()
        buttons.addStretch()
        buttons.addWidget(self._cancel)
        buttons.addWidget(self._submit)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(8)
        layout.addWidget(make_label(ui_text("data_export.title"), "heading"))
        layout.addWidget(self._title)
        layout.addLayout(form)
        layout.addWidget(footer)
        self._scope.currentIndexChanged.connect(self._refresh_controls)
        self._layout.currentIndexChanged.connect(self._refresh_controls)
        self._format.currentIndexChanged.connect(self._change_format)
        self._path.textChanged.connect(self._refresh_controls)
        self._refresh_controls()

    def set_target(self, title: str, table_type: EditTableType, scopes: dict[DataExportScope, DataExportScopeValues]):
        """回填快照的范围、尺寸及各组合的写出资格，默认整表、CSV。"""
        self._scopes = scopes
        name = ui_text("editdataset.table_type_output" if table_type == "output" else "editdataset.table_type_dataset")
        self._title.set_full_text(f"{title} · {name}")
        self._scope.set_choices(((ui_text(f"data_export.scope_{scope}"), scope) for scope in ("all", "visible") if scope in scopes), "all")
        with QSignalBlocker(self._layout), QSignalBlocker(self._format):
            self._layout.set_value("plain" if table_type == "output" else "standard")
            self._format.set_value("csv")
        self._refresh_controls()

    def set_path(self, path: str):
        """回填文件路径，导出时按所选格式生成扩展名。"""
        self._path.setText(path)

    def values(self) -> DataExportValues:
        """返回当前组合及匹配文件格式的目标文件路径。"""
        format_name = self._format.currentData()
        path = self._path.text().strip()
        if path:
            suffix = Path(path).suffix
            if suffix.lower() in (".csv", ".xlsx"):
                path = path.removesuffix(suffix)
            path = f"{path}.{format_name}"
        return {"scope": self._scope.currentData(), "layout": self._layout.currentData(), "format": format_name, "path": path}

    def _change_format(self):
        if self._path.text().strip():
            self._path.setText(self.values()["path"])
        self._refresh_controls()

    def _refresh_controls(self):
        available = not self._busy
        scope = self._scopes.get(self._scope.currentData())
        layout = self._layout.currentData()
        self._summary.setText(ui_text("data_export.summary", rows=scope["rows"], columns=scope["columns"],
                                      samples=scope["samples"]) if scope is not None else "")
        self._layout_note.setText(ui_text(f"data_export.{layout}_hint"))
        issue = scope["issues"][layout][self._format.currentData()] if scope is not None else None
        self._issue.setText(issue or "")
        self._issue.setVisible(issue is not None)
        self._scope.setEnabled(available and self._scope.count() > 1)
        for field in (self._layout, self._format, self._path, self._browse_button, self._cancel):
            field.setEnabled(available)
        self._submit.setEnabled(available and scope is not None and issue is None and bool(self._path.text().strip()))

    def accept(self):
        """发送有效写出请求，成功后由接线层结束窗口。"""
        if self._submit.isEnabled():
            self.export_requested.emit(self.values())

    def _browse(self):
        extension = self._format.currentData()
        path, _ = QFileDialog.getSaveFileName(
            self, ui_text("data_export.title"), self.values()["path"], f"{extension.upper()} (*.{extension})",
            options=QFileDialog.Option.DontConfirmOverwrite,
        )
        if path:
            self.set_path(path)
