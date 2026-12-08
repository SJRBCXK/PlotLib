"""收集源目录、通道列和输出路径，文件读写由接线层负责。"""

from collections.abc import Sequence
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QFileDialog, QFrame, QHBoxLayout,
    QHeaderView, QLineEdit, QMessageBox, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from plotlib_gui.i18n import ui_text
from plotlib_gui.theme.qt_theme import (
    FormGrid, make_action_button, make_dialog_footer, make_input_row, make_label, plain_tooltip,
)
from plotlib_gui.view_types import CollectValues

_FILE_TYPES = ("*.csv", "*.txt", "*.xlsx", "*.xls")
_MAX_SPIN = 2_147_483_647


class CollectWizard(QDialog):
    """收集原始文件的设置草稿。由接线层生成 CSV 并导入。"""

    submit_requested = Signal(dict)
    save_config_requested = Signal(str, dict)
    load_config_requested = Signal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        title = ui_text("collect.title")
        self.setWindowTitle(title)
        self.setObjectName("collectWizard")
        self.setProperty("role", "formDialog")
        self.resize(960, 600)
        self.setMinimumSize(810, 518)
        self._default_output = ""

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(8)
        layout.addWidget(make_label(title, "heading"))
        paths = QVBoxLayout()
        paths.setSpacing(16)
        paths.addWidget(self._source_panel())
        paths.addWidget(self._output_panel())
        paths.addStretch()
        body = QHBoxLayout()
        body.setSpacing(24)
        body.addLayout(paths, 1)
        body.addWidget(self._channels_panel(), 1)
        layout.addLayout(body, 1)

        self._message = make_label("", "status")
        self._message.setWordWrap(True)
        layout.addWidget(self._message)
        footer, controls = make_dialog_footer()
        load = make_action_button(ui_text("collect.load_config"))
        load.clicked.connect(self._load_config)
        self._save = make_action_button(ui_text("collect.save_config"))
        self._save.clicked.connect(self._save_config)
        cancel = make_action_button(ui_text("common.cancel"))
        cancel.clicked.connect(self.reject)
        self._submit = make_action_button(ui_text("collect.submit"), primary=True)
        self._submit.setDefault(True)
        self._submit.clicked.connect(self._submit_values)
        controls.addWidget(load)
        controls.addWidget(self._save)
        controls.addStretch()
        controls.addWidget(cancel)
        controls.addWidget(self._submit)
        layout.addWidget(footer)

        self._folder.textChanged.connect(self._update_default_output)
        self._output.textChanged.connect(self._refresh)
        for path in (self._folder, self._output):
            path.textChanged.connect(lambda text, field=path: field.setToolTip(plain_tooltip(text)))
        self._file_type.currentIndexChanged.connect(self._refresh)
        self._channels.itemChanged.connect(self._refresh)
        self._channels.itemSelectionChanged.connect(self._refresh)
        self.set_config_values("*.csv", 0, [("", 1)])

    def _source_panel(self) -> QFrame:
        panel, layout = self._panel("collect.source")
        self._folder = QLineEdit()
        self._folder.setAccessibleName(ui_text("collect.folder"))
        folder_label = make_label(ui_text("collect.folder"), "label")
        folder_label.setBuddy(self._folder)
        browse = make_action_button(ui_text("common.browse"))
        browse.setProperty("role", "browseButton")
        browse.clicked.connect(self._browse_folder)

        self._file_type = QComboBox()
        for pattern in _FILE_TYPES:
            self._file_type.addItem(pattern.upper().removeprefix("*."), pattern)
        self._skip = QSpinBox()
        self._skip.setRange(0, _MAX_SPIN)
        options = FormGrid(vertical_spacing=12)
        options.add_row(folder_label, make_input_row((self._folder, 1), (browse, 0)))
        for key, field in (("collect.file_type", self._file_type), ("collect.skip_lines", self._skip)):
            field.setFixedWidth(160)
            options.add_row(ui_text(key), field, stretch_field=False)
        layout.addLayout(options)
        return panel

    def _channels_panel(self) -> QFrame:
        panel, layout = self._panel("collect.channels")
        hint = make_label(ui_text("collect.channels_hint"), "status")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self._channels = QTableWidget(0, 2)
        self._channels.setProperty("role", "collectChannels")
        self._channels.setAccessibleName(ui_text("collect.channels"))
        self._channels.setHorizontalHeaderLabels([ui_text("collect.channel_label"), ui_text("collect.column")])
        self._channels.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._channels.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._channels.setMinimumHeight(126)
        self._channels.verticalHeader().hide()
        rows = self._channels.verticalHeader()
        rows.setMinimumSectionSize(32)
        rows.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header = self._channels.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self._channels.setColumnWidth(1, 128)
        layout.addWidget(self._channels, 1)

        add = make_action_button(ui_text("collect.add_channel"), compact=True)
        add.clicked.connect(self._add_channel)
        self._remove = make_action_button(ui_text("collect.remove_channel"), compact=True)
        self._remove.clicked.connect(self._remove_channel)
        actions = QHBoxLayout()
        actions.setSpacing(8)
        actions.addWidget(add)
        actions.addWidget(self._remove)
        actions.addStretch()
        layout.addLayout(actions)
        return panel

    def _output_panel(self) -> QFrame:
        panel, layout = self._panel("collect.output_title")
        self._output = QLineEdit()
        self._output.setAccessibleName(ui_text("collect.output"))
        browse = make_action_button(ui_text("common.browse"))
        browse.setProperty("role", "browseButton")
        browse.clicked.connect(self._browse_output)
        layout.addLayout(make_input_row((self._output, 1), (browse, 0)))
        return panel

    @staticmethod
    def _panel(title: str) -> tuple[QFrame, QVBoxLayout]:
        panel = QFrame()
        panel.setProperty("role", "section")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(8)
        layout.addWidget(make_label(ui_text(title), "formHeading"))
        return panel, layout

    def set_config_values(self, file_type: str, skip_lines: int, channels: Sequence[tuple[str, int]]):
        """回填配置 JSON 的三个字段，保留当前的目录和输出路径。"""
        with QSignalBlocker(self._file_type), QSignalBlocker(self._channels):
            self._file_type.setCurrentIndex(self._file_type.findData(file_type.casefold()))
            self._skip.setValue(skip_lines)
            self._channels.setRowCount(0)
            for label, source in channels:
                self._append_channel(label, source)
        self._refresh()

    def _append_channel(self, label: str, source: int) -> QTableWidgetItem:
        row = self._channels.rowCount()
        self._channels.insertRow(row)
        item = QTableWidgetItem(label)
        self._channels.setItem(row, 0, item)
        column = QSpinBox()
        column.setAccessibleName(ui_text("collect.column"))
        column.setRange(0, _MAX_SPIN)
        column.setSpecialValueText("—")
        column.setValue(source)
        column.valueChanged.connect(self._refresh)
        self._channels.setCellWidget(row, 1, column)
        return item

    def _add_channel(self):
        used = {column for _, column in self._channel_values()}
        first_unused = next(number for number in range(1, len(used) + 2) if number not in used)
        with QSignalBlocker(self._channels):
            item = self._append_channel("", first_unused)
        self._channels.setCurrentItem(item)
        self._channels.editItem(item)
        self._refresh()

    def _remove_channel(self):
        row = self._channels.currentRow()
        if row >= 0:
            self._channels.removeRow(row)
            self._refresh()

    def _channel_values(self) -> list[tuple[str, int]]:
        values: list[tuple[str, int]] = []
        for row in range(self._channels.rowCount()):
            label = self._channels.item(row, 0)
            column = self._channels.cellWidget(row, 1)
            if label is not None and isinstance(column, QSpinBox):
                values.append((label.text().strip(), column.value()))
        return values

    def values(self) -> CollectValues:
        """按向导中显示的顺序返回当前配置和路径。"""
        return {
            "folder": self._folder.text().strip(), "file_type": self._file_type.currentData() or "",
            "skip_lines": self._skip.value(), "channels": self._channel_values(), "output": self._output.text().strip(),
        }

    def _config_error(self, values: CollectValues) -> str:
        channels = values["channels"]
        if values["file_type"] not in _FILE_TYPES:
            return ui_text("collect.invalid_type")
        if not channels:
            return ui_text("collect.no_channels")
        if len({source for _, source in channels}) != len(channels) or any(
            not label or source < 1 for label, source in channels
        ):
            return ui_text("collect.invalid_channels")
        return ""

    def _refresh(self):
        values = self.values()
        config_error = self._config_error(values)
        needs_paths = not values["folder"] or not values["output"]
        bad_suffix = not needs_paths and Path(values["output"]).suffix.casefold() != ".csv"
        self._remove.setEnabled(self._channels.currentRow() >= 0)
        self._save.setEnabled(not config_error)
        self._submit.setEnabled(not config_error and not needs_paths and not bad_suffix)
        error = config_error or (ui_text("collect.invalid_output") if bad_suffix else "")
        level = "error" if error and not needs_paths else "info"
        if self._message.property("level") != level:
            self._message.setProperty("level", level)
            self._message.style().unpolish(self._message)
            self._message.style().polish(self._message)
        self._message.setText(ui_text("collect.choose_paths") if needs_paths else error)

    def _update_default_output(self, text: str):
        folder = text.strip()
        output = str(Path(folder) / "data_Set.csv") if folder else ""
        previous, self._default_output = self._default_output, output
        if not self._output.text() or self._output.text() == previous:
            self._output.setText(output)
        self._refresh()

    def _browse_folder(self):
        folder = QFileDialog.getExistingDirectory(self, ui_text("collect.choose_folder"), self._folder.text())
        if folder:
            self._folder.setText(folder)

    def _browse_output(self):
        path, _ = QFileDialog.getSaveFileName(
            self, ui_text("collect.choose_output"), self._output.text(), ui_text("collect.csv_filter"),
            options=QFileDialog.Option.DontConfirmOverwrite,
        )
        if path:
            self._output.setText(path if Path(path).suffix else path + ".csv")

    def _save_config(self):
        path, _ = QFileDialog.getSaveFileName(self, ui_text("collect.save_config"), "", ui_text("collect.config_filter"))
        if path:
            self.save_config_requested.emit(path if Path(path).suffix else path + ".json", self.values())

    def _load_config(self):
        path, _ = QFileDialog.getOpenFileName(self, ui_text("collect.load_config"), "", ui_text("collect.config_filter"))
        if path:
            self.load_config_requested.emit(path)

    def _submit_values(self):
        if not self._submit.isEnabled():
            return
        values = self.values()
        if Path(values["output"]).exists():
            answer = QMessageBox.question(
                self, ui_text("collect.overwrite_title"), ui_text("collect.overwrite_prompt", path=values["output"]),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.submit_requested.emit(values)
