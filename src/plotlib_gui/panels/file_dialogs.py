"""收集数据导入和图形导出的路径及选项。

对话框在提交前检查输入，向接线层发出路径或导出设置。
"""

from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from plotlib_gui.i18n import ui_text
from plotlib_gui.panels.form_fields import ChoiceField
from plotlib_gui.theme.qt_theme import ElidedLabel, make_dialog_footer, make_label
from plotlib_gui.view_types import ExportFormat, ExportScope, ExportValues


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
        path_row = QHBoxLayout()
        path_row.setSpacing(8)
        path_row.addWidget(self._path, 1)
        path_row.addWidget(browse)

        self._columns = QSpinBox()
        self._columns.setRange(2, 2_147_483_647)
        self._columns.setFixedWidth(112)
        hint = make_label(ui_text("import.layout_hint"), "empty")
        hint.setWordWrap(True)

        form = QFormLayout()
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(12)
        path_label = QLabel(ui_text("import.file"))
        path_label.setBuddy(self._path)
        columns_label = QLabel(ui_text("import.columns_per_sample"))
        columns_label.setBuddy(self._columns)
        form.addRow(path_label, path_row)
        form.addRow(columns_label, self._columns)
        form.addRow(hint)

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
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(16)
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


class ExportDialog(QDialog):
    """根据图形后端和所选范围收集导出参数。"""
    export_requested = Signal(dict)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(ui_text("export.title"))
        self.setProperty("role", "formDialog")
        self.setMinimumWidth(540)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self._paths = {"figure": "", "batch": ""}

        self._title = ElidedLabel()
        self._title.setProperty("role", "empty")
        self._scope = ChoiceField(((ui_text("export.current"), "figure"), (ui_text("export.batch"), "batch")))
        self._format = ChoiceField(_FORMATS)
        self._dpi = QSpinBox()
        self._dpi.setRange(1, 2_147_483_647)
        self._dpi.setValue(300)
        self._dpi.setFixedWidth(112)
        self._dpi.setToolTip(ui_text("export.png_dpi"))

        self._path = QLineEdit()
        self._path_label = QLabel(ui_text("export.file"))
        self._path_label.setBuddy(self._path)
        browse = QPushButton(ui_text("common.browse"))
        browse.setProperty("density", "compact")
        browse.setProperty("role", "browseButton")
        browse.setProperty("variant", "neutral")
        browse.clicked.connect(self._browse)
        path_row = QHBoxLayout()
        path_row.setSpacing(8)
        path_row.addWidget(self._path, 1)
        path_row.addWidget(browse)

        form = QFormLayout()
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(12)
        form.addRow(ui_text("export.scope"), self._scope)
        form.addRow(ui_text("export.format"), self._format)
        form.addRow(ui_text("export.dpi"), self._dpi)
        form.addRow(self._path_label, path_row)

        cancel = QPushButton(ui_text("common.cancel"))
        cancel.setProperty("variant", "neutral")
        cancel.clicked.connect(self.reject)
        self._submit = QPushButton(ui_text("common.export"))
        self._submit.setProperty("variant", "primary")
        self._submit.setDefault(True)
        self._submit.clicked.connect(self.accept)
        footer, buttons = make_dialog_footer()
        buttons.addStretch()
        buttons.addWidget(cancel)
        buttons.addWidget(self._submit)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(16)
        layout.addWidget(make_label(ui_text("export.title"), "heading"))
        layout.addWidget(self._title)
        layout.addLayout(form)
        layout.addWidget(footer)
        self._scope.currentIndexChanged.connect(self._refresh_scope)
        self._format.currentIndexChanged.connect(self._refresh_format)
        self._path.textChanged.connect(self._record_path)
        self.set_target("")

    def set_target(self, title: str, backend: str = "matplotlib", *, has_figure: bool = True, scope: ExportScope = "figure"):
        """设置目标标题及后端，并初始化可用范围和格式。"""
        self._title.set_full_text(title)
        self._title.setVisible(bool(title))
        scopes = [(ui_text("export.current"), "figure"), (ui_text("export.batch"), "batch")] if has_figure else [(ui_text("export.batch"), "batch")]
        self._scope.set_choices(scopes, scope if has_figure else "batch")
        self._scope.setEnabled(has_figure)
        formats = (*_FORMATS, (ui_text("export.html"), "html")) if backend == "plotly" else _FORMATS
        self._format.set_choices(formats, "png")
        self._paths = {"figure": "", "batch": ""}
        self._refresh_scope()
        self._refresh_format()

    def set_path(self, path: str):
        """填入当前导出范围对应的文件或目录路径。"""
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
        """路径有效时发出导出设置，由接线层执行保存。"""
        if self._submit.isEnabled():
            options = self.values()
            super().accept()
            self.export_requested.emit(options)

    def _refresh_scope(self):
        scope = self._scope.currentData()
        self._path_label.setText(ui_text("export.directory") if scope == "batch" else ui_text("export.file"))
        self._path.setPlaceholderText(ui_text("export.directory_placeholder") if scope == "batch" else ui_text("export.file_placeholder"))
        with QSignalBlocker(self._path):
            self._path.setText(self._paths[scope])
        self._submit.setEnabled(bool(self._path.text().strip()))

    def _refresh_format(self):
        self._dpi.setEnabled(self._format.currentData() == "png")

    def _record_path(self, text: str):
        self._paths[self._scope.currentData()] = text
        self._submit.setEnabled(bool(text.strip()))

    def _browse(self):
        path = self._path.text().strip()
        if self._scope.currentData() == "batch":
            selected = QFileDialog.getExistingDirectory(self, ui_text("export.choose_directory"), path)
        else:
            extension = self._format.currentData()
            selected, _ = QFileDialog.getSaveFileName(
                self, ui_text("export.save_figure"), path, f"{self._format.currentText()} (*.{extension})",
            )
        if selected:
            self.set_path(selected)
