"""Render all implemented PlotLib views with demo data.

Run `python -m gui_preview._preview_all_windows` from the project directory.
Add `--language en` for English or `--compact` for a minimum-size workbench.
Find the PNGs under `output/plotlib-gui-all-windows/` or a sibling directory
with a language or compact-size suffix.
"""

import argparse
import os
import re
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtGui import QImage
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QListWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from gui_preview.gallery import build_preview
from plotlib_gui.i18n import DEFAULT_LANGUAGE, LANGUAGES, set_language, ui_count, ui_text
from plotlib_gui.main_window import MainWindow
from plotlib_gui.panels.bar_plot_form import BarPlotForm
from plotlib_gui.panels.curve_plot_form import CurvePlotForm
from plotlib_gui.panels.data_views import DataPreview, SampleTable
from plotlib_gui.panels.feedback import ErrorDialog
from plotlib_gui.panels.file_dialogs import ExportDialog, ImportDialog
from plotlib_gui.panels.group_editor import GroupEditorDialog
from plotlib_gui.panels.plot_style_dialog import PlotStyleDialog
from plotlib_gui.theme.qt_theme import configure_fonts, make_label, qt_application_args

_PREVIEW_SCALE = 2
_PREVIEW_FILENAME = re.compile(r"[0-9]{2,}-[a-z0-9]+(?:-[a-z0-9]+)*\.png")
_PREVIEWS = (
    ("empty", "workspace", None),
    ("busy", "workspace-busy", None),
    ("error", "workspace-error", None),
    ("dataset", "dataset-catalog", None),
    ("import", "import", ImportDialog),
    ("groups", "groups", None),
    ("group-new", "group-new", GroupEditorDialog),
    ("group-edit", "group-edit", GroupEditorDialog),
    ("curve-line", "curve-line", CurvePlotForm),
    ("curve-scatter", "curve-scatter", CurvePlotForm),
    ("curve-plotly", "curve-plotly-accumulate", CurvePlotForm),
    ("results", "results-and-figures", None),
    ("bar", "bar", BarPlotForm),
    ("appearance", "appearance", PlotStyleDialog),
    ("data-preview", "data-preview", DataPreview),
    ("export", "export-png", ExportDialog),
    ("export-plotly", "export-html-batch", ExportDialog),
    ("error-details", "error-details", ErrorDialog),
    ("results-hidden", "figure-hidden", None),
)


def _child[W: QWidget](parent: QWidget, kind: type[W], name: str = "") -> W:
    widget = parent.findChild(kind, name) if name else parent.findChild(kind)
    if widget is None:
        raise RuntimeError(ui_text("preview.component_missing", widget=name or kind.__name__))
    return widget


def _sample_table(window: MainWindow) -> QDialog:
    dialog = QDialog(window)
    dialog.setWindowTitle(ui_text("sample_table.title"))
    dialog.setProperty("role", "formDialog")
    dialog.resize(660, 320)
    table = SampleTable()
    table.set_dataset(1)
    table.set_samples([{"id": number, "name": f"S{number}"} for number in (0, 3, 8)])
    table.set_channels([
        {"id": 0, "unit": "Time (s)"}, {"id": 1, "unit": "Voltage (V)"}, {"id": 4, "unit": "Force (N)"},
    ])
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(24, 24, 24, 24)
    layout.addWidget(make_label(ui_text("sample_table.title"), "heading"))
    layout.addWidget(table, 1)
    dialog.show()
    return dialog


def _capture_variants(window: MainWindow, state: str, capture: Callable[[str, QWidget], None]):
    if state == "dataset":
        dataset_id = window.dataset_list.current_id()
        if dataset_id is not None:
            menu = window.dataset_list._dataset_menu(dataset_id)
            menu.show()
            capture("dataset-context-menu", menu)
            menu.close()
            menu.deleteLater()
            confirmation = window.dataset_list._delete_confirmation(dataset_id)
            confirmation.show()
            capture("dataset-delete-confirmation", confirmation)
            confirmation.reject()
        capture("sample-table", _sample_table(window))
    elif state == "results":
        window.mdi_area.subWindowList()[0].showMinimized()
        capture("figure-minimized", window)
    elif state == "bar":
        dialog = _child(window, BarPlotForm)
        _child(dialog, QTabWidget, "barSettingsTabs").setCurrentIndex(1)
        capture("bar-series-styles", dialog)
    elif state == "appearance":
        dialog = _child(window, PlotStyleDialog)
        sections = _child(dialog, QListWidget, "appearanceSections")
        for row, name in enumerate(("lines", "frame", "legend", "ticks"), start=1):
            sections.setCurrentRow(row)
            capture(f"appearance-{name}", dialog)
        tabs = _child(dialog, QTabWidget, "plotStyleTabs")
        for index, name in enumerate(("x", "y-left", "y-right"), start=1):
            tabs.setCurrentIndex(index)
            capture(f"axis-{name}", dialog)
    elif state == "data-preview":
        dialog = _child(window, DataPreview)
        dialog._sample.set_value(3)
        capture("data-preview-filtered", dialog)


def _render_previews(app: QApplication, output: Path, *, compact: bool) -> list[Path]:
    saved: list[Path] = []

    def capture(name: str, widget: QWidget):
        app.processEvents()
        app.processEvents()
        path = output / f"{len(saved) + 1:02d}-{name}.png"
        if not widget.isVisible():
            raise RuntimeError(ui_text("preview.component_hidden", path=path))
        # Render at a higher device pixel ratio while keeping the widget's logical size.
        image = QImage(widget.size() * _PREVIEW_SCALE, QImage.Format.Format_ARGB32_Premultiplied)
        image.setDevicePixelRatio(_PREVIEW_SCALE)
        image.fill(0)
        widget.render(image)
        if not image.save(str(path)):
            raise RuntimeError(ui_text("preview.capture_failed", path=path))
        saved.append(path)

    for state, name, dialog_type in _PREVIEWS:
        window = build_preview(state)
        if compact:
            window.resize(window.minimumSize())
        window.show()
        try:
            if state == "import":
                window.import_dialog.set_path("G:/data/piezo.csv")
                window.import_dialog.set_columns_per_sample(4)
                window.import_requested.emit()
            app.processEvents()
            if state == "groups":
                _child(window, QListWidget, "groupList").setCurrentRow(0)
            widget = _child(window, dialog_type) if dialog_type is not None else window
            capture(name, widget)
            _capture_variants(window, state, capture)
        finally:
            for dialog in reversed(window.findChildren(QDialog)):
                if dialog.isVisible():
                    dialog.reject()
            window.close()
            window.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            app.processEvents()

    return saved


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--language", choices=LANGUAGES, default=DEFAULT_LANGUAGE)
    parser.add_argument("--compact", action="store_true")
    args = parser.parse_args()
    set_language(args.language)
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication(qt_application_args([__file__]))
    app.setStyle("Fusion")
    app.setQuitOnLastWindowClosed(False)
    configure_fonts(app)
    suffix = "" if args.language == DEFAULT_LANGUAGE else f"-{args.language}"
    if args.compact:
        suffix += "-compact"
    output = Path(f"output/plotlib-gui-all-windows{suffix}").resolve()
    output.mkdir(parents=True, exist_ok=True)

    # 先完成整批渲染，避免中途出错时留下新旧截图混用。
    with TemporaryDirectory(prefix=".previews-", dir=output) as temporary:
        saved = _render_previews(app, Path(temporary), compact=args.compact)
        names = {path.name for path in saved}
        for path in saved:
            path.replace(output / path.name)
        for old in output.iterdir():
            if old.is_file() and _PREVIEW_FILENAME.fullmatch(old.name) and old.name not in names:
                old.unlink()

    print(ui_count("preview.generated", len(saved), path=output))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
