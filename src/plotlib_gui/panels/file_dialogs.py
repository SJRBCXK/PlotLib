"""收集数据导入和图形导出的路径及选项。

对话框在提交前检查输入，向接线层发出路径或导出设置。
"""

from ntpath import splitext
from pathlib import Path

from PySide6.QtCore import QMetaMethod, QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtGui import QCloseEvent, QShowEvent
from PySide6.QtWidgets import (
    QDialog,
    QCheckBox,
    QFileDialog,
    QHeaderView,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from plotlib_gui.i18n import ui_count, ui_text
from plotlib_gui.panels.form_fields import ChoiceField
from plotlib_gui.theme.qt_theme import ElidedLabel, FormGrid, make_dialog_footer, make_input_row, make_label, plain_tooltip
from plotlib_gui.view_types import (
    DataExportFormat, DataExportLayout, DataExportScope, DataExportScopeValues, DataExportValues, EditTableType,
    ExportBatchItem, ExportFormat, ExportPlanValues, ExportScope, ExportValues,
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
_DATA_EXTENSIONS = {".csv", ".xlsx"}


def _without_extension(name: str, extensions: set[str]) -> str:
    stem, extension = splitext(name)
    return stem if extension.lower() in extensions else name


def _input_group(*fields: tuple[QWidget, int]) -> QWidget:
    row = QWidget()
    layout = make_input_row(*fields)
    layout.setContentsMargins(0, 0, 0, 0)
    row.setLayout(layout)
    return row


class _ExportDialogBase(QDialog):
    """文件导出共用的目标字段、预览、忙碌状态及覆盖确认。"""

    export_requested = Signal(dict)
    plan_requested = Signal(dict)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._busy = False
        self._plan: ExportPlanValues | None = None
        self._show_file_list = False
        self.setProperty("role", "formDialog")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setMinimumWidth(540)

        self._folder = QLineEdit()
        self._folder.setPlaceholderText(ui_text("export.directory_placeholder"))
        self._browse_button = QPushButton(ui_text("common.browse"))
        self._browse_button.setProperty("density", "compact")
        self._browse_button.setProperty("role", "browseButton")
        self._browse_button.setProperty("variant", "neutral")
        self._browse_button.clicked.connect(self._browse)
        self._name = QLineEdit()
        self._name.setPlaceholderText(ui_text("export.file_name_placeholder"))
        self._extension = make_label("", "status")
        self._name_label = make_label(ui_text("export.file_name"), "label")
        self._name_label.setBuddy(self._name)
        self._name_row = _input_group((self._name, 1), (self._extension, 0))
        self._path = QLineEdit()
        self._path.setReadOnly(True)
        self._plan_summary = ElidedLabel()
        self._plan_summary.setProperty("role", "status")
        self._plan_summary.hide()
        self._plan_error = make_label("", "status")
        self._plan_error.setProperty("level", "error")
        self._plan_error.setTextFormat(Qt.TextFormat.PlainText)
        self._plan_error.setWordWrap(True)
        self._plan_error.hide()
        self._preview = QTreeWidget()
        self._preview.setProperty("role", "exportTargets")
        self._preview.setAccessibleName(ui_text("export.preview"))
        self._preview.setColumnCount(2)
        self._preview.setHeaderHidden(True)
        self._preview.setRootIsDecorated(False)
        self._preview.setUniformRowHeights(True)
        self._preview.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self._preview.header().setStretchLastSection(False)
        self._preview.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self._preview.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self._preview.hide()

        self._cancel = QPushButton(ui_text("common.cancel"))
        self._cancel.setProperty("variant", "neutral")
        self._cancel.clicked.connect(self.reject)
        self._submit = QPushButton(ui_text("common.export"))
        self._submit.setProperty("variant", "primary")
        self._submit.setDefault(True)
        self._submit.clicked.connect(self.accept)

        self._plan_timer = QTimer(self)
        self._plan_timer.setSingleShot(True)
        self._plan_timer.setInterval(200)
        self._plan_timer.timeout.connect(self._request_plan)
        self._folder.textChanged.connect(self._settings_changed)
        self._name.textChanged.connect(self._settings_changed)

    def _add_destination(self, form: FormGrid):
        label = make_label(ui_text("export.directory"), "label")
        label.setBuddy(self._folder)
        form.add_row(label, make_input_row((self._folder, 1), (self._browse_button, 0)))
        form.add_row(self._name_label, self._name_row)

    def _add_plan(self, form: FormGrid):
        label = make_label(ui_text("export.preview"), "label")
        label.setBuddy(self._path)
        form.add_row(label, self._path)
        form.add_row(None, self._plan_summary)
        form.add_row(None, self._plan_error)
        form.add_row(None, self._preview)

    def _set_form(self, title: str, target: ElidedLabel, form: FormGrid):
        footer, buttons = make_dialog_footer()
        buttons.addStretch()
        buttons.addWidget(self._cancel)
        buttons.addWidget(self._submit)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(8)
        layout.addWidget(make_label(title, "heading"))
        layout.addWidget(target)
        layout.addLayout(form)
        layout.addWidget(footer)

    def _set_destination(self, folder: str, name: str):
        with QSignalBlocker(self._folder), QSignalBlocker(self._name):
            self._folder.setText(folder)
            self._name.setText(name)

    def _browse(self):
        selected = QFileDialog.getExistingDirectory(self, ui_text("export.choose_directory"), self._folder.text().strip())
        if selected:
            self._folder.setText(selected)

    def values(self) -> ExportValues | DataExportValues:
        raise NotImplementedError

    def _settings_changed(self):
        self._invalidate_plan(request=True)
        self._refresh_controls()

    def _invalidate_plan(self, *, request: bool = False):
        self._plan = None
        self._plan_timer.stop()
        self._plan_error.hide()
        pending = request and self.isSignalConnected(QMetaMethod.fromSignal(self.plan_requested))
        if pending:
            self._plan_summary.set_full_text(ui_text("export.preview_pending"))
            self._plan_timer.start()
        else:
            self._preview.clear()
        self._plan_summary.setVisible(pending)

    def _request_plan(self):
        if not self._busy:
            self.plan_requested.emit(self.values())

    def set_plan(self, plan: ExportPlanValues):
        """回填实际写出规则计算的相对路径、覆盖状态及阻断原因。"""
        self._plan_timer.stop()
        self._plan = plan
        self._plan_error.setText(plan["issue"] or "")
        self._plan_error.setVisible(bool(plan["issue"]))
        files = plan["files"]
        summary = [ui_count("export.preview_count", len(files))]
        if plan["new_folders"]:
            summary.append(ui_count("export.new_folder_count", len(plan["new_folders"])))
        if count := sum(file["exists"] for file in files):
            summary.append(ui_count("export.overwrite_count", count))
        summary_text = " · ".join(summary)
        self._plan_summary.set_full_text(summary_text)
        if plan["new_folders"]:
            self._plan_summary.setToolTip(plain_tooltip("\n".join((summary_text, *plan["new_folders"]))))
        self._plan_summary.setVisible(bool(files))
        self._preview.clear()
        if self._show_file_list:
            for file in files:
                mark = ui_text("export.overwrite_mark") if file["exists"] else ""
                item = QTreeWidgetItem([file["path"], mark])
                item.setToolTip(0, plain_tooltip(file["path"]))
                self._preview.addTopLevelItem(item)
            self._preview.setFixedHeight(min(5, len(files)) * 23 + 2)
        self._refresh_controls()

    def _refresh_destination(self, format_name: str):
        """显示写出计划的目标，单文件路径过长时优先保留文件名。"""
        self._extension.setText(f".{format_name}" if format_name else "")
        path = ""
        if self._plan is not None:
            folder = self._plan["folder"]
            files = self._plan["files"]
            if self._show_file_list:
                path = folder
            elif not self._plan["issue"] and len(files) == 1:
                path = str(Path(folder) / files[0]["path"])
        self._path.setText(path)
        self._path.end(False)
        self._path.setToolTip(plain_tooltip(path))
        self._preview.setVisible(self._show_file_list and self._preview.topLevelItemCount() > 0)
        for widget in (self._folder, self._name, self._path, self._browse_button, self._cancel):
            widget.setEnabled(not self._busy)
        self._fit_height()

    def showEvent(self, event: QShowEvent):
        super().showEvent(event)
        self._fit_height()

    def _fit_height(self):
        layout = self.layout()
        if layout is not None and self.isVisible():
            # 并列区域含固定高度的名单；按最窄布局计入换行说明的高度。
            height = layout.totalHeightForWidth(self.minimumWidth())
            self.setMinimumHeight(height if height > 0 else layout.minimumSize().height())

    def accept(self):
        """发出有效导出请求，接线层写出成功后关闭窗口。"""
        if self._submit.isEnabled():
            self.export_requested.emit(self.values())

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
    """收集单图或批量导出设置，显示接线层生成的目标预览。"""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(ui_text("export.title"))
        self._folders: dict[ExportScope, str] = {}
        self._batches: tuple[ExportBatchItem, ...] = ()
        self._batch_names: dict[int, QLineEdit] = {}
        self._title = ElidedLabel()
        self._title.setProperty("role", "empty")
        self._scope = ChoiceField()
        self._format = ChoiceField(_FORMATS)
        self._format_note = make_label(ui_text("export.mixed_hint"), "status")
        self._format_note.setWordWrap(True)
        self._dpi = QSpinBox()
        self._dpi.setRange(1, 2_147_483_647)
        self._dpi.setValue(300)
        self._dpi.setFixedWidth(112)
        self._dpi.setToolTip(ui_text("export.png_dpi"))

        self._use_subfolder = QCheckBox(ui_text("export.subfolder"))
        self._subfolder_name = QLineEdit()
        self._subfolder_row = _input_group((self._use_subfolder, 0), (self._subfolder_name, 1))
        self._use_root = QCheckBox(ui_text("export.root_folder"))
        self._root_name = QLineEdit()
        self._root_row = _input_group((self._use_root, 0), (self._root_name, 1))
        self._batch_table = QTableWidget(0, 2)
        self._batch_table.setProperty("role", "exportBatches")
        self._batch_table.setAccessibleName(ui_text("export.batch_folder"))
        self._batch_table.setHorizontalHeaderLabels([ui_text("export.batch_title"), ui_text("export.batch_folder")])
        self._batch_table.verticalHeader().hide()
        self._batch_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self._batch_table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._batch_table.setWordWrap(False)
        self._batch_table.verticalHeader().setDefaultSectionSize(34)
        self._prefix = QLineEdit()
        prefix = make_label(ui_text("export.prefix"), "label")
        prefix.setBuddy(self._prefix)
        self._suffix = QLineEdit()
        suffix = make_label(ui_text("export.suffix"), "label")
        suffix.setBuddy(self._suffix)
        self._affixes = _input_group((prefix, 0), (self._prefix, 1), (suffix, 0), (self._suffix, 1))
        self._batch_options = QWidget()
        batch_options = QVBoxLayout(self._batch_options)
        batch_options.setContentsMargins(0, 0, 0, 0)
        batch_options.setSpacing(8)
        for widget in (self._subfolder_row, self._root_row, self._batch_table, self._affixes):
            batch_options.addWidget(widget)

        form = FormGrid(horizontal_spacing=16, vertical_spacing=8)
        form.add_row(ui_text("export.scope"), self._scope)
        form.add_row(ui_text("export.format"), self._format)
        form.add_row(None, self._format_note)
        form.add_row(ui_text("export.dpi"), self._dpi, stretch_field=False)
        self._add_destination(form)
        form.add_row(None, self._batch_options)
        self._add_plan(form)
        self._set_form(ui_text("export.title"), self._title, form)
        self._scope.currentIndexChanged.connect(self._scope_changed)
        self._format.currentIndexChanged.connect(self._settings_changed)
        self._dpi.valueChanged.connect(self._settings_changed)
        for field in (self._subfolder_name, self._root_name, self._prefix, self._suffix):
            field.textChanged.connect(self._settings_changed)
        self._use_subfolder.toggled.connect(self._settings_changed)
        self._use_root.toggled.connect(self._settings_changed)
        self.set_target("")

    def set_target(self, title: str, backend: str = "matplotlib", *, has_figure: bool = True,
                   scope: ExportScope = "figure", count: int | None = None):
        """回填目标，Plotly 仅提供 HTML，混合后端的图片格式用于 Matplotlib。"""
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
        with QSignalBlocker(self._scope), QSignalBlocker(self._format):
            self._scope.set_choices(scopes, scope)
            if backend == "plotly":
                self._format.set_choices(((ui_text("export.html"), "html"),), "html")
            else:
                self._format.set_choices(_FORMATS, "png")
        self._format_note.setVisible(backend == "mixed")
        self._folders.clear()
        self._set_destination("", "")
        with QSignalBlocker(self._prefix), QSignalBlocker(self._suffix):
            self._prefix.clear()
            self._suffix.clear()
        self.set_batches([])

    def set_batches(self, batches: list[ExportBatchItem]):
        """按目录顺序回填批次与默认子文件夹，单批也需提供元数据。"""
        self._batches = tuple(batches)
        self._batch_names.clear()
        multiple = len(batches) > 1
        self._batch_table.setRowCount(len(batches) if multiple else 0)
        header_height = self._batch_table.horizontalHeader().sizeHint().height()
        row_height = self._batch_table.verticalHeader().defaultSectionSize()
        self._batch_table.setFixedHeight(header_height + min(4, len(batches)) * row_height + 2)
        for row, batch in enumerate(batches if multiple else []):
            label = QTableWidgetItem(batch["title"])
            label.setFlags(label.flags() & ~Qt.ItemFlag.ItemIsEditable)
            label.setToolTip(plain_tooltip(batch["title"]))
            self._batch_table.setItem(row, 0, label)
            field = QLineEdit(batch["folder_name"])
            field.setAccessibleName(f'{ui_text("export.batch_folder")} · {batch["title"]}')
            field.textChanged.connect(self._settings_changed)
            self._batch_table.setCellWidget(row, 1, field)
            self._batch_names[batch["id"]] = field
        with (QSignalBlocker(self._use_subfolder), QSignalBlocker(self._subfolder_name),
              QSignalBlocker(self._use_root), QSignalBlocker(self._root_name)):
            self._use_subfolder.setChecked(True)
            self._subfolder_name.setText(batches[0]["folder_name"] if batches else "")
            self._use_root.setChecked(False)
            self._root_name.clear()
        self._invalidate_plan()
        self._refresh_controls()

    def set_location(self, folder: str, name: str = "", *, scope: ExportScope | None = None):
        """回填保存位置和单图名。省略范围时为各范围设置同一初始位置，预览由接线层回填。"""
        current: ExportScope = self._scope.currentData()
        if scope is None:
            self._folders = {"figure": folder, "batch": folder, "selected": folder}
        else:
            self._folders[scope] = folder
        target_name = name if scope in (None, "figure") else self._name.text()
        self._set_destination(self._folders.get(current, ""), target_name)
        self._invalidate_plan()
        self._refresh_controls()

    def set_format(self, format_name: ExportFormat):
        """所选格式可用时切换到该格式。"""
        if self._format.findData(format_name) >= 0:
            self._format.set_value(format_name)

    def values(self) -> ExportValues:
        """整理结构化载荷，文件名、子文件夹和前后缀由接线层统一清洗。"""
        scope: ExportScope = self._scope.currentData()
        format_name: ExportFormat = self._format.currentData()
        folder = self._folder.text().strip()
        name = _without_extension(self._name.text().strip(), _EXTENSIONS) if scope == "figure" else ""
        subfolders: dict[int, str | None] = {}
        root = None
        if scope != "figure":
            if len(self._batches) == 1:
                subfolders[self._batches[0]["id"]] = self._subfolder_name.text().strip() if self._use_subfolder.isChecked() else None
            else:
                subfolders.update({batch_id: field.text().strip() for batch_id, field in self._batch_names.items()})
                if self._use_root.isChecked():
                    root = self._root_name.text().strip()
        return {"scope": scope, "format": format_name, "dpi": self._dpi.value() if format_name == "png" else None,
                "folder": folder, "name": name, "root": root, "subfolders": subfolders,
                "prefix": self._prefix.text() if subfolders else "", "suffix": self._suffix.text() if subfolders else ""}

    def _scope_changed(self):
        scope: ExportScope = self._scope.currentData()
        self._set_destination(self._folders.get(scope, ""), self._name.text())
        self._settings_changed()

    def _settings_changed(self):
        self._folders[self._scope.currentData()] = self._folder.text()
        super()._settings_changed()

    def _refresh_controls(self):
        available = not self._busy
        values = self.values()
        single = values["scope"] == "figure"
        multiple_batches = len(self._batches) > 1
        self._show_file_list = not single
        self._name_label.setVisible(single)
        self._name_row.setVisible(single)
        self._batch_options.setVisible(not single and bool(self._batches))
        self._subfolder_row.setVisible(not single and len(self._batches) == 1)
        self._root_row.setVisible(not single and multiple_batches)
        self._batch_table.setVisible(not single and multiple_batches)
        self._scope.setEnabled(available and self._scope.count() > 1)
        self._format.setEnabled(available and self._format.count() > 1)
        self._dpi.setEnabled(available and values["format"] == "png")
        for field in (self._use_subfolder, self._use_root, self._batch_table, self._affixes):
            field.setEnabled(available)
        self._subfolder_name.setEnabled(available and self._use_subfolder.isChecked())
        self._root_name.setEnabled(available and self._use_root.isChecked())
        self._refresh_destination(values["format"])
        valid = bool(values["folder"] and (values["name"] if single else True))
        self._submit.setEnabled(available and valid and (self._plan is None or not self._plan["issue"]))


class DataExportDialog(_ExportDialogBase):
    """收集只读数据快照的导出范围、布局、格式和目标文件。"""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(ui_text("data_export.title"))
        self._scopes: dict[DataExportScope, DataExportScopeValues] = {}
        self._title = ElidedLabel()
        self._title.setProperty("role", "empty")
        self._scope = ChoiceField(((ui_text("data_export.scope_all"), "all"),))
        self._whole_scope = make_label(ui_text("data_export.scope_all"), "status")
        scope_row = _input_group((self._scope, 1), (self._whole_scope, 1))
        self._summary = make_label("", "status")
        self._layout = ChoiceField(((ui_text("data_export.standard"), "standard"), (ui_text("data_export.plain"), "plain")))
        self._format = ChoiceField((("CSV", "csv"), ("XLSX", "xlsx")))
        self._layout_note = make_label("", "status")
        self._layout_note.setWordWrap(True)
        self._issue = make_label("", "status")
        self._issue.setTextFormat(Qt.TextFormat.PlainText)
        self._issue.setWordWrap(True)
        self._issue.setProperty("level", "error")

        form = FormGrid(horizontal_spacing=16, vertical_spacing=8)
        form.add_row(ui_text("export.scope"), scope_row)
        form.add_row(None, self._summary)
        form.add_row(ui_text("data_export.layout"), self._layout)
        form.add_row(None, self._layout_note)
        form.add_row(ui_text("export.format"), self._format)
        self._add_destination(form)
        form.add_row(None, self._issue)
        self._add_plan(form)
        self._set_form(ui_text("data_export.title"), self._title, form)
        self._scope.currentIndexChanged.connect(self._settings_changed)
        self._layout.currentIndexChanged.connect(self._settings_changed)
        self._format.currentIndexChanged.connect(self._settings_changed)
        self._refresh_controls()

    def set_target(self, title: str, table_type: EditTableType, scopes: dict[DataExportScope, DataExportScopeValues]):
        """回填快照的范围、尺寸及各组合的写出资格，默认整表、CSV。"""
        self._scopes = scopes
        name = ui_text("editdataset.table_type_output" if table_type == "output" else "editdataset.table_type_dataset")
        self._title.set_full_text(f"{title} · {name}")
        with QSignalBlocker(self._scope), QSignalBlocker(self._layout), QSignalBlocker(self._format):
            self._scope.set_choices(((ui_text(f"data_export.scope_{scope}"), scope) for scope in ("all", "visible") if scope in scopes), "all")
            self._layout.set_value("plain" if table_type == "output" else "standard")
            self._format.set_value("csv")
        self._invalidate_plan()
        self._refresh_controls()

    def set_location(self, folder: str, name: str):
        """回填保存位置与不带扩展名的文件名，预览由接线层回填。"""
        self._set_destination(folder, name)
        self._invalidate_plan()
        self._refresh_controls()

    def values(self) -> DataExportValues:
        """返回当前组合、保存位置与文件名。"""
        format_name: DataExportFormat = self._format.currentData()
        folder = self._folder.text().strip()
        name = _without_extension(self._name.text().strip(), _DATA_EXTENSIONS)
        return {"scope": self._scope.currentData(), "layout": self._layout.currentData(), "format": format_name,
                "folder": folder, "name": name}

    def _refresh_controls(self):
        available = not self._busy
        values = self.values()
        scope = self._scopes.get(values["scope"])
        layout = values["layout"]
        self._summary.setText(ui_text("data_export.summary", rows=scope["rows"], columns=scope["columns"],
                                      samples=scope["samples"]) if scope is not None else "")
        self._layout_note.setText(ui_text(f"data_export.{layout}_hint"))
        issue = scope["issues"][layout][values["format"]] if scope is not None else None
        self._issue.setText(issue or "")
        self._issue.setVisible(bool(issue))
        selectable_scope = self._scope.count() > 1
        self._scope.setVisible(selectable_scope)
        self._scope.setEnabled(available and selectable_scope)
        self._whole_scope.setVisible(not selectable_scope)
        self._layout.setEnabled(available)
        self._format.setEnabled(available)
        self._refresh_destination(values["format"])
        self._submit.setEnabled(available and scope is not None and issue is None and bool(values["folder"] and values["name"])
                                and (self._plan is None or not self._plan["issue"]))
