"""从仓库根目录运行 ``python -m gui_preview.gallery`` 预览组件。

主窗口示例包含数据集、分组及图形目录，并提供目录宽度和收起状态的真实布局。
数据集工作台示例通过会话及真实接线建立预览、编辑和登记式处理表单，便于复查实际交互。
绘图占位组件用于检查界面布局和图窗外框，避免预览依赖真实实验文件和网页渲染。
"""

import argparse
import sys
from collections.abc import Callable
from math import sin
from typing import Literal, cast

import numpy as np
import pandas as pd
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QDialog

from plotlib import DataSet, GroupBuilder
from plotlib.style import NO_MARKER
from plotlib_gui.app import create_application
from plotlib_gui.i18n import DEFAULT_LANGUAGE, LANGUAGES, ui_count, ui_text
from plotlib_gui.forms import compute_request
from plotlib_gui.main_window import MainWindow
from plotlib_gui.panels.bar_plot_form import BarPlotForm
from plotlib_gui.panels.collect import CollectWizard
from plotlib_gui.panels.combine import CombineDialog
from plotlib_gui.panels.compute import ComputeDialog
from plotlib_gui.panels.editdataset import EditDatasetDialog
from plotlib_gui.panels.curve_plot_form import CurvePlotForm, default_layer
from plotlib_gui.panels.edit_dialogs import BatchEditConflictDialog, FigurePageDialog
from plotlib_gui.panels.feedback import ErrorDialog
from plotlib_gui.panels.figure_edit import FigureEditDialog
from plotlib_gui.panels.figure_window import FigureWindow, cascade_subwindows
from plotlib_gui.panels.file_dialogs import DataExportDialog, ExportDialog
from plotlib_gui.panels.onset import OnsetDialog
from plotlib_gui.panels.reorder import GroupWorkbenchDialog, ReorderDialog
from plotlib_gui.records import DatasetEntry, FileSource
from plotlib_gui.session import Session
from plotlib_gui.theme.qt_theme import make_label
from plotlib_gui.wiring import Wiring
from tools.data_reorder_qt import ReorderMainWindow
from plotlib_gui.view_types import (
    BarFormValues,
    BarSeriesStyleEntry,
    ChannelItem,
    ComputeFormValues,
    CurveFormValues,
    DataExportScopeValues,
    DatasetItem,
    EditDraftState,
    EditResultValues,
    ExportScope,
    ExportValues,
    ResultExportSelection,
    FigureEditViewValues,
    FigureKey,
    GroupConfigValues,
    GroupItem,
    GroupSchemeItem,
    PreviewColumnItem,
    ResultItem,
    ResultWindowKey,
    SampleItem,
    WindowState,
)
from plotlib_gui.views import (
    compute_channel_items, compute_operation_items, compute_preview_values, dataset_items, edit_operation_items, formula_check_values,
    group_planner, onset_diagnosis_values, sample_items,
)

_DEMO_DATASETS: list[DatasetItem] = [
    {"id": 1, "name": "piezo.csv", "parent": None, "source": "G:/data/piezo.csv"},
    {"id": 5, "name": "归一化结果", "parent": 1, "source": "piezo.csv"},
    {"id": 7, "name": "relaxation.xlsx", "parent": None},
]
_DEMO_CHANNELS: dict[int, list[ChannelItem]] = {
    1: [
        {"id": 0, "unit": "Time (s)"}, {"id": 1, "unit": "Voltage (V)"},
        {"id": 3, "unit": "Frequency (Hz)"}, {"id": 4, "unit": "Force (N)"},
    ],
    5: [{"id": 0, "unit": "Time (s)"}, {"id": 4, "unit": "Amplitude"}],
    7: [{"id": 0, "unit": "Time (s)"}, {"id": 2, "unit": "Stress (kPa)"}],
}
_DEMO_PLOT_TRACE = (
    'Traceback (most recent call last):\n'
    '  File "G:/PlotLib/src/plotlib_gui/wiring/plotting.py", line 155, in _plot\n'
    '    batch_id = self._session.plot(request)\n'
    '               ~~~~~~~~~~~~~~~~~~^^^^^^^^^\n'
    '  File "G:/PlotLib/src/plotlib/plan.py", line 182, in resolve_channel\n'
    '    raise ValueError("No numeric values in channel 2")\n'
    'ValueError: No numeric values in channel 2'
)
_DEMO_GROUP_CONFIGS: dict[int, GroupConfigValues] = {
    1: {
        "对照组": {"num": [3, 0], "color": "#1e40af", "linestyle": "dash", "marker": "circle", "hatch": "slash"},
        "实验组": {"num": [8, 4], "color": "darkcyan", "linestyle": [6, 2], "marker": "diamond"},
        "基准样品": {"num": [0]},
    },
    7: {"重复试验": {"num": [2, 6], "marker": "circle"}},
}
_DEMO_GROUPS: dict[int, list[GroupItem]] = {
    dataset_id: [{"name": name, **options} for name, options in config.items()]
    for dataset_id, config in _DEMO_GROUP_CONFIGS.items()
}
_DEMO_SCHEMES: dict[int, list[GroupSchemeItem]] = {
    1: [{"name": "Reference", "groups": _DEMO_GROUPS[1]},
        {"name": "Experiment", "groups": _DEMO_GROUPS[1][1:]}],
    7: [{"name": "Reference", "groups": _DEMO_GROUPS[7]}],
}
_DEMO_SAMPLE_IDS = {1: [0, 3, 4, 8, 11], 5: [0, 4, 8], 7: [2, 6]}


def _demo_sample_items(dataset_id: int) -> list[SampleItem]:
    """提供带实际编号及长名称的样品数据，供目录验证徽标和截断提示。"""
    return [{"id": sample, "name": "AI_100uA_1h-rev-negative-scan-repeat-001" if sample == 0 else f"S{sample}"}
            for sample in _DEMO_SAMPLE_IDS[dataset_id]]


def populate_dataset_preview(window: MainWindow):
    """填充示例数据集目录，并用状态栏展示导入动作。"""
    entries: dict[int, DatasetItem] = {
        entry["id"]: {**entry, "samples": _demo_sample_items(entry["id"])} for entry in _DEMO_DATASETS
    }
    window.dataset_list.set_datasets(list(entries.values()))
    window.dataset_list.set_current(1)
    window.status_strip.set_summary(ui_text("demo.datasets"))
    window.open_data_requested.connect(
        lambda path, columns: window.status_strip.show_message(ui_text("demo.loaded", path=path, columns=columns))
    )

    def remove_datasets(ids: list[int]):
        current = window.dataset_list.current_id()
        for dataset_id in ids:
            entries.pop(dataset_id, None)
        window.dataset_list.set_datasets(list(entries.values()))
        if current != window.dataset_list.current_id():
            window.dataset_list.current_changed.emit(window.dataset_list.current_id())

    window.dataset_list.delete_many_requested.connect(remove_datasets)


def populate_data_preview(window: MainWindow, *, show_on_start: bool = True):
    """为目录模拟状态提供按需取值的工作台预览。"""
    dialog: EditDatasetDialog | None = None

    def read_demo(row: int, sample: int, channel: int) -> float | int | None:
        if (row + sample + channel) % 17 == 6:
            return float("nan") if channel % 2 else None
        if channel == 0:
            return row * 0.02
        if channel == 3:
            return 20 + row % 800
        return (sample + 1) * 0.15 + sin(row / 8 + channel) * 0.07

    def open_preview(dataset_id: int, selected: list[int] | None = None):
        nonlocal dialog
        if dialog is None:
            dialog = EditDatasetDialog(window)
            dialog.close_requested.connect(dialog.close_confirmed)
        dataset = next(entry for entry in _DEMO_DATASETS if entry["id"] == dataset_id)
        samples = {sample["id"]: sample["name"] for sample in _demo_sample_items(dataset_id)}
        columns: list[PreviewColumnItem] = [
            {
                "sample": sample, "channel": channel["id"], "sample_name": name,
                "unit": channel["unit"], "title": f"{name} · {channel['unit']}",
            }
            for sample, name in samples.items() for channel in _DEMO_CHANNELS[dataset_id]
        ]
        origins = list(range(len(columns)))
        dialog.set_preview(dataset_id, dataset["name"], {
            "columns": columns, "column_names": [samples[column["sample"]] for column in columns],
            "father": origins, "initial": origins, "row_count": 50_000 if dataset_id == 1 else 8_000,
            "reader": read_demo,
        }, selected_samples=list(samples) if selected is None else selected)
        # 目录模拟数据仅提供只读投影，完整编辑交互由真实接线的工作台状态展示。
        dialog._edit.setEnabled(False)
        dialog._processing.setEnabled(False)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def open_current_preview():
        dataset_id = window.dataset_list.current_id()
        if dataset_id is not None:
            open_preview(dataset_id)

    window.set_action_enabled("data_preview", True)
    window.data_preview_requested.connect(open_current_preview)
    window.dataset_list.preview_requested.connect(open_preview)
    window.dataset_list.samples_preview_requested.connect(open_preview)
    if show_on_start:
        QTimer.singleShot(0, open_current_preview)


def populate_group_preview(window: MainWindow, state: str):
    """用具名方案演示组目录与工作台，待创建草稿只在保存时登记。"""
    populate_dataset_preview(window)
    populate_data_preview(window, show_on_start=False)
    configs: dict[int, dict[str, GroupConfigValues]] = {
        dataset_id: {"Reference": config} for dataset_id, config in _DEMO_GROUP_CONFIGS.items()
    }
    if state == "group-workbench":
        configs[1]["Reference"] = {
            "扫描序列": {"num": [8, 3, 4, 0], "linestyle": "solid", "marker": NO_MARKER},
            "Dash example": {"num": [11, 3], "linestyle": (5, 2, 1, 2)},
            **configs[1]["Reference"],
        }
    panel = window.group_list
    workbench: GroupWorkbenchDialog | None = None
    binding: tuple[int, str | None] | None = None

    def refresh(dataset_id: int | None):
        schemes: list[GroupSchemeItem] = []
        if dataset_id is not None:
            schemes = [
                {"name": name, "groups": [{"name": group, **options} for group, options in config.items()]}
                for name, config in configs.get(dataset_id, {}).items()
            ]
        label = next((item["name"] for item in _DEMO_DATASETS if item["id"] == dataset_id), "")
        panel.set_schemes(dataset_id, schemes, label)
        samples = _DEMO_SAMPLE_IDS[dataset_id] if dataset_id is not None else []
        panel.set_samples([{"id": sample, "name": f"Run {sample} · Film"} for sample in samples])

    def open_group_values(dataset_id: int, scheme: str, names: list[str]):
        config = configs[dataset_id][scheme]
        samples = dict.fromkeys(sample for name in names for sample in config[name]["num"])
        window.dataset_list.samples_preview_requested.emit(dataset_id, list(samples))

    def add_scheme(dataset_id: int, config: GroupConfigValues) -> str:
        schemes = configs.setdefault(dataset_id, {})
        name = next(candidate for n in range(1, len(schemes) + 2)
                    if (candidate := ui_text("group_scheme.default_name", n=n)) not in schemes)
        schemes[name] = config
        refresh(window.dataset_list.current_id())
        panel.select_scheme(name)
        return name

    def save_groups(dataset_id: int, scheme: str | None, config: GroupConfigValues):
        nonlocal binding
        if scheme is None:
            name = add_scheme(dataset_id, config)
        else:
            name = scheme
            configs[dataset_id][name] = config
            refresh(window.dataset_list.current_id())
        if workbench is not None and binding == (dataset_id, scheme):
            binding = (dataset_id, name)
            workbench.set_scheme(name)
            workbench.set_groups(config)

    def open_workbench(dataset_id: int, scheme: str | None, name: str | None = None):
        nonlocal workbench, binding
        if workbench is None:
            workbench = GroupWorkbenchDialog(window)
            workbench.save_scheme_requested.connect(save_groups)
        if (dataset_id, scheme) != binding and workbench.confirm_discard():
            if binding is None or dataset_id != binding[0]:
                labels = {0: "Run10 · Reference", 3: "Run2 · Film A", 4: "Run6 · Film B",
                          8: "Run1 · Control", 11: "Run4 · Treated"}
                samples = {sample: labels.get(sample, f"S{sample}") for sample in _DEMO_SAMPLE_IDS[dataset_id]}
                dataset = _sample_dataset(samples)
                label = next(item["name"] for item in _DEMO_DATASETS if item["id"] == dataset_id)
                workbench.set_dataset(dataset_id, label)
                workbench.set_samples([{"id": sample, "name": label} for sample, label in samples.items()])
                workbench.set_natural_order(GroupBuilder(dataset).natural_order())
                workbench.set_group_planner(group_planner(dataset))
                workbench.set_preview_source(
                    [{"sample": sample, "channel": channel, "title": f"{label} · {unit}", "sample_name": label, "unit": unit}
                     for sample, label in samples.items() for channel, unit in ((0, "Voltage (V)"), (3, "Frequency (Hz)"))],
                    80, lambda row, sample, channel: sin(row / 12) + sample / 50 + channel,
                )
            binding = (dataset_id, scheme)
            workbench.set_scheme(scheme)
            workbench.set_groups(configs[dataset_id][scheme] if scheme is not None else {})
        if binding == (dataset_id, scheme):
            workbench.select_group(name)
        workbench.show()
        workbench.raise_()

    def remove_groups(dataset_id: int, scheme: str, names: list[str]):
        save_groups(dataset_id, scheme, {
            name: group for name, group in configs[dataset_id][scheme].items() if name not in names
        })

    window.dataset_list.current_changed.connect(refresh)
    panel.new_group_in_scheme_requested.connect(open_workbench)
    panel.edit_scheme_requested.connect(
        lambda dataset_id, scheme: open_workbench(dataset_id, scheme, next(iter(configs[dataset_id][scheme]), None))
    )
    panel.edit_group_in_scheme_requested.connect(open_workbench)
    panel.scheme_group_values_requested.connect(open_group_values)
    panel.delete_scheme_groups_requested.connect(remove_groups)
    panel.add_scheme_requested.connect(lambda dataset_id: add_scheme(dataset_id, {}))
    window.catalog_tabs.setCurrentWidget(panel)
    refresh(window.dataset_list.current_id())
    if state == "group-workbench":
        QTimer.singleShot(0, lambda: open_workbench(1, "Reference", "扫描序列"))


def populate_curve_preview(
    window: MainWindow, kind: str | None = None, *,
    on_plot: Callable[[CurveFormValues], None] | None = None, preview_appearance: bool = False,
    preview_accumulate: bool = False, preview_grouping: bool = False,
):
    """以示例图层和数据集回填曲线表单，供预览布局及设置切换。"""
    def open_curve(default_kind: str):
        if default_kind not in ("line", "scatter"):
            return
        dialog = CurvePlotForm(window, default_kind=default_kind)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.set_datasets(_DEMO_DATASETS)

        def refresh(dataset_id: int | None):
            dialog.set_channels(_DEMO_CHANNELS.get(dataset_id, []) if dataset_id is not None else [])
            dialog.set_group_schemes(_DEMO_SCHEMES.get(dataset_id, []) if dataset_id is not None else [])

        dataset_id = window.dataset_list.current_id()
        refresh(dataset_id)
        first = default_layer(default_kind)
        first.update(x=0, y=1)
        second = default_layer("line")
        second.update(x=0, y=4, side="right")
        options = dialog.values()
        options.update(dataset=dataset_id, by="sample", legend_title="{name}", layers=[first, second])
        if preview_grouping:
            options.update(by="group", group_scheme="Experiment", layers=[first])
        if preview_accumulate:
            options.update(backend="plotly", accumulate=True)
        if default_kind == "scatter":
            first["mapping"] = {"color": 3, "size": 4, "size_range": [4, 16]}
            options["colorbar"] = {
                "cmap": "viridis", "limits": [None, None], "scale": "log", "title": "Frequency (Hz)",
            }
        if preview_appearance:
            options.update({
                "plot_appearance": {
                    "font_family": ["Arial", "Microsoft YaHei"], "font_size": 22, "cmap": "plasma",
                    "figsize": [10, 7], "dpi": 120,
                    "lines": {"width": 2, "linestyle": "dash"},
                    "frame": {"top": True},
                    "legend": {"position": "outside right"},
                    "ticks": {"direction": "out", "minor": True, "minor_labels": "short"},
                },
                "x_axis": {"scale": "linear", "limits": [0, None], "format": "{x:.1f}"},
                "y_axis": {"scale": "log", "limits": [0.01, None], "format": "{y:.1e}", "color": "#1e40af"},
            })
        dialog.set_values(options)
        dialog.dataset_changed.connect(refresh)
        if on_plot is None:
            dialog.plot_requested.connect(
                lambda values: window.status_strip.show_message(
                    ui_count("demo.plot_request", len(values['layers']), dataset=values['dataset'])
                )
            )
        else:
            dialog.plot_requested.connect(on_plot)
        dialog.show()
        if preview_appearance:
            dialog.plot_style.open_editor()

    window.set_action_enabled("plot_line", True)
    window.set_action_enabled("plot_scatter", True)
    window.plot_form_requested.connect(open_curve)
    if kind is not None:
        QTimer.singleShot(0, lambda: open_curve(kind))


def populate_bar_preview(
    window: MainWindow, *, show_on_start: bool = False, on_plot: Callable[[BarFormValues], None] | None = None,
    preview_grouping: bool = False,
):
    """用有序通道和一项系列覆盖预览柱状图设置。"""
    def open_bars(kind: str):
        if kind != "bar":
            return
        dialog = BarPlotForm(window)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.set_datasets(_DEMO_DATASETS)

        def refresh(dataset_id: int | None):
            dialog.set_channels(_DEMO_CHANNELS.get(dataset_id, []) if dataset_id is not None else [])
            dialog.set_group_schemes(_DEMO_SCHEMES.get(dataset_id, []) if dataset_id is not None else [])
            samples = _DEMO_SAMPLE_IDS.get(dataset_id, []) if dataset_id is not None else []
            dialog.set_samples([{"id": sample, "name": f"S{sample}"} for sample in samples])

        dataset_id = window.dataset_list.current_id()
        channels = {1: [1, 4], 5: [4], 7: [2]}.get(dataset_id, []) if dataset_id is not None else []
        styles: list[BarSeriesStyleEntry] = [(channels[0], {
            "color": "#1e40af", "edge_color": "#0f172a", "edge_width": 1, "hatch": "slash", "capsize": 2,
        })] if channels else []
        options = dialog.values()
        options.update(dataset=dataset_id, channels=channels, reduce="mean", errors="sem", styles=styles)
        if preview_grouping:
            options.update(x="group", group_scheme="Experiment")
        dialog.set_values(options)
        refresh(dataset_id)
        dialog.dataset_changed.connect(refresh)
        if on_plot is None:
            dialog.plot_requested.connect(
                lambda values: window.status_strip.show_message(
                    ui_count("demo.bar_request", len(values['channels']), dataset=values['dataset'])
                )
            )
        else:
            dialog.plot_requested.connect(on_plot)
        dialog.show()

    window.set_action_enabled("plot_bar", True)
    window.plot_form_requested.connect(open_bars)
    if show_on_start:
        QTimer.singleShot(0, lambda: open_bars("bar"))


def populate_results_preview(window: MainWindow, export_preview: str | None = None):
    """展示示例批次、图窗状态和对应的导出入口。"""
    populate_group_preview(window, "groups")
    batches: dict[int, ResultItem] = {
        1: {
            "id": 1, "title": f"#1 piezo.csv · {ui_count('demo.figure_count', 2)}", "dataset": 1,
            "dataset_name": "piezo.csv", "detail_label": ui_count("demo.figure_count", 2),
            "figures": [
                {
                    "key": key, "title": ui_text("common.sample_no", sample=f"S{key}"),
                    "window_state": "closed", "active": False,
                }
                for key in (0, 3)
            ],
        },
        2: {
            "id": 2, "title": "#2 piezo.csv · Plotly", "dataset": 1,
            "dataset_name": "piezo.csv", "detail_label": "Plotly",
            "figures": [{"key": None, "title": ui_text("demo.all_pages"), "window_state": "closed", "active": False}],
        },
    }
    open_windows: dict[tuple[int, FigureKey], FigureWindow] = {}
    next_batch_id = 3
    next_window_id = 1

    def refresh_windows():
        active_window = window.mdi_area.activeSubWindow()
        states: dict[tuple[int, FigureKey], WindowState] = {
            token: "visible" if figure.isVisible() else "hidden"
            for token, figure in open_windows.items()
        }
        active = next((token for token, figure in open_windows.items() if figure is active_window), None)
        window.set_action_enabled("export", active is not None)
        window.result_tree.set_window_states(states, active)

    def refresh_batches():
        window.result_tree.set_results(list(batches.values()))
        refresh_windows()

    def open_figure(batch_id: int, key: FigureKey):
        nonlocal next_window_id
        token = (batch_id, key)
        if token in open_windows:
            figure_window = open_windows[token]
            if figure_window.isMinimized():
                figure_window.showNormal()
            elif figure_window.isHidden():
                figure_window.show()
            window.mdi_area.setActiveSubWindow(figure_window)
            refresh_windows()
            return

        entry = next(figure for figure in batches[batch_id]["figures"] if figure["key"] == key)
        figure_window = FigureWindow(entry["title"])
        figure_window.set_batch_tag(ui_text("figure.batch_tag", id=batch_id))
        figure_window.set_window_id(next_window_id)
        next_window_id += 1
        figure_window.set_editing_enabled(True, choose_page=key is None)
        if key is not None:
            extras = ("bars",) if entry["title"] == ui_text("demo.bar_chart") else ("members", "curves")
            figure_window.set_edit_sections(("page", "axes", "appearance", *extras))
        edit_state = "edit-pages" if key is None else "edit-bar-figure" if entry["title"] == ui_text("demo.bar_chart") else "edit-figure"
        figure_window.edit_requested.connect(lambda _: _preview_edit(window, edit_state))
        figure_window.edit_section_requested.connect(lambda _, section: _preview_edit(window, edit_state, section))
        figure_window.open_page_requested.connect(lambda _: _preview_edit(window, "edit-pages"))
        figure_window.hide_requested.connect(lambda _: hide_figure(batch_id, key))
        if export_preview in ("export", "export-plotly", "export-mixed"):
            figure_window.export_requested.connect(lambda _: open_export(batch_id, "figure", key))
        canvas = make_label(ui_text("demo.plotly_placeholder") if key is None else ui_text("demo.mpl_placeholder"), "canvasPlaceholder")
        canvas.setAlignment(Qt.AlignmentFlag.AlignCenter)
        figure_window.set_content(canvas)
        if key is not None:
            toolbar = make_label(ui_text("demo.toolbar_placeholder"), "status")
            toolbar.setContentsMargins(8, 4, 8, 4)
            figure_window.set_toolbar(toolbar)

        def forget(_window_id):
            open_windows.pop(token, None)
            refresh_windows()

        figure_window.closed.connect(forget)
        open_windows[token] = figure_window
        window.mdi_area.addSubWindow(figure_window)
        figure_window.resize(420, 270)
        figure_window.show()
        figure_window.remember_default_size()
        window.mdi_area.setActiveSubWindow(figure_window)
        refresh_windows()

    def hide_figure(batch_id: int, key: FigureKey):
        open_windows[(batch_id, key)].hide()
        refresh_windows()

    def window_actions(keys: list[ResultWindowKey], operation: str):
        for key in keys:
            if operation == "open":
                open_figure(*key)
            elif (figure := open_windows.get(key)) is not None:
                if operation == "hide":
                    figure.hide()
                else:
                    figure.close()
        refresh_windows()

    def delete_batches(batch_ids: list[int]):
        window_actions([key for key in open_windows if key[0] in batch_ids], "close")
        for batch_id in batch_ids:
            batches.pop(batch_id, None)
        refresh_batches()

    def append_result(values: CurveFormValues | BarFormValues):
        nonlocal next_batch_id
        dataset = next(dataset for dataset in _DEMO_DATASETS if dataset["id"] == values["dataset"])
        batch_id = next_batch_id
        next_batch_id += 1
        plotly = values["backend"] == "plotly"
        key = None if plotly else "main"
        title = ui_text("demo.bar_chart") if "channels" in values else ui_text("demo.figure")
        count_label = "Plotly" if plotly else ui_count("demo.figure_count", 1)
        batches[batch_id] = {
            "id": batch_id,
            "title": f"#{batch_id} {dataset['name']} · {count_label}",
            "dataset": dataset["id"],
            "dataset_name": dataset["name"],
            "detail_label": count_label,
            "figures": [{
                "key": key, "title": ui_text("demo.all_pages") if plotly else title,
                "window_state": "closed", "active": False,
            }],
        }
        refresh_batches()
        window.catalog_tabs.setCurrentWidget(window.result_tree)
        open_figure(batch_id, key)
        window.status_strip.show_message(ui_text("demo.add_batch", batch=batch_id), "success")

    def open_examples():
        open_figure(1, 0)
        open_figure(2, None)
        if export_preview == "results-cascade":
            open_figure(1, 3)
            cascade_subwindows(window.mdi_area)
            return
        window.mdi_area.tileSubWindows()
        if export_preview == "export":
            dialog = open_export(1, "figure", 0)
            dialog.set_location("G:/exports", "piezo-S0")
            dialog.set_plan({"folder": "G:/exports", "files": [{"path": "piezo-S0.png", "exists": True}],
                             "new_folders": [], "issue": None})
        elif export_preview == "export-plotly":
            dialog = open_export(2, "batch", None)
            dialog.set_plan({"folder": "G:/exports", "files": [{"path": "B2/All pages.html", "exists": False}],
                             "new_folders": ["B2"], "issue": None})
        elif export_preview == "export-mixed":
            dialog = open_many_export({"scope": "figure", "targets": [(1, 0), (2, None)]})
            dialog.set_plan({"folder": "G:/exports",
                             "files": [{"path": "B1/piezo-S0.png", "exists": True},
                                       {"path": "B2/All pages.html", "exists": False}],
                             "new_folders": ["B2"], "issue": None})
        elif export_preview == "results-hidden":
            hide_figure(1, 0)

    def show_export(title: str, backend: str, scope: ExportScope, count: int | None = None) -> ExportDialog:
        dialog = ExportDialog(window)
        dialog.set_target(title, backend, has_figure=scope == "figure", scope=scope, count=count)

        def complete(values: ExportValues):
            window.status_strip.show_message(ui_text("demo.export_request", format=values["format"].upper(), path=values["folder"]))
            dialog.done(QDialog.DialogCode.Accepted)

        dialog.export_requested.connect(complete)
        dialog.open()
        return dialog

    def open_export(batch_id: int, scope: ExportScope, key: FigureKey) -> ExportDialog:
        batch = batches[batch_id]
        plotly = any(figure["key"] is None for figure in batch["figures"])
        has_figure = scope == "figure"
        title = batch["title"]
        name = ""
        if has_figure:
            figure_title = next(figure["title"] for figure in batch["figures"] if figure["key"] == key)
            title = f"{title} · {figure_title}"
            name = f"B{batch_id} {figure_title}"
        dialog = show_export(title, "plotly" if plotly else "matplotlib", scope)
        dialog.set_batches([{"id": batch_id, "title": batch["title"], "folder_name": f"B{batch_id}"}])
        dialog.set_location("G:/exports", name)
        return dialog

    def open_many_export(selection: ResultExportSelection) -> ExportDialog:
        targets = selection["targets"]
        ids = dict.fromkeys(batch_id for batch_id, _ in targets)
        backends = {"plotly" if any(figure["key"] is None for figure in batches[batch_id]["figures"])
                    else "matplotlib" for batch_id in ids}
        backend = next(iter(backends)) if len(backends) == 1 else "mixed"
        title = " · ".join(batches[batch_id]["title"] for batch_id in ids)
        dialog = show_export(title, backend, "selected", len(targets))
        dialog.set_batches([{"id": batch_id, "title": batches[batch_id]["title"], "folder_name": f"B{batch_id}"}
                            for batch_id in ids])
        dialog.set_location("G:/exports")
        return dialog

    def export_active():
        active = window.mdi_area.activeSubWindow()
        for (batch_id, key), figure in open_windows.items():
            if figure is active:
                open_export(batch_id, "figure", key)
                break

    window.result_tree.open_requested.connect(open_figure)
    window.result_tree.hide_requested.connect(hide_figure)
    window.result_tree.open_many_requested.connect(lambda keys: window_actions(keys, "open"))
    window.result_tree.hide_many_requested.connect(lambda keys: window_actions(keys, "hide"))
    window.result_tree.close_many_requested.connect(lambda keys: window_actions(keys, "close"))
    window.result_tree.delete_batch_requested.connect(lambda batch_id: delete_batches([batch_id]))
    window.result_tree.delete_batches_requested.connect(delete_batches)
    if export_preview in ("export", "export-plotly", "export-mixed"):
        window.result_tree.export_requested.connect(open_export)
        window.result_tree.export_many_requested.connect(open_many_export)
    window.export_requested.connect(export_active)
    window.mdi_area.subWindowActivated.connect(refresh_windows)
    populate_curve_preview(window, on_plot=append_result)
    populate_bar_preview(window, on_plot=append_result)
    window.catalog_tabs.setCurrentWidget(window.result_tree)
    refresh_batches()
    QTimer.singleShot(0, open_examples)


def build_reorder_preview() -> ReorderMainWindow:
    """用演示数据填充独立重排工具。"""
    window = ReorderMainWindow()
    samples = ["Run10 · Reference", "Run2 · Film A", "Run3 · Film B", "Run20 · 200 mV", "Run4 · 100 mV"]
    window.logic.columns_per_group = 3
    window.logic.original_columns_per_group = 3
    window.cols_spin.setValue(3)
    window.logic.names = [name for sample in samples for name in (sample, "Voltage", "Current")]
    window.logic.units = [unit for _ in samples for unit in ("—", "V", "mA")]
    window.logic.data = pd.DataFrame([[value for _ in samples for value in (None, i / 10, i / 20)]
                                      for i in range(5)])
    window._populate_list(samples)
    window.sort_btn.click()
    window.list_widget.setCurrentRow(1)
    return window


def _sample_dataset(samples: dict[int, str]) -> DataSet:
    """用演示样品名构造供编组和排序使用的数据集。"""
    dataset = DataSet()
    dataset.data = np.zeros((0, len(samples)))
    dataset.names = list(samples.values())
    dataset.units = [""] * len(samples)
    dataset.sample_idx = list(samples)
    dataset.father_idx = list(range(len(samples)))
    dataset.initial_idx = dataset.father_idx.copy()
    dataset.update_attributes()
    return dataset


def _preview_derivation(window: MainWindow):
    samples = {0: "Run10 · Reference", 3: "Run2 · Film A", 4: "Run6 · Film B",
               8: "Run1 · Control", 11: "Run4 · Treated"}
    dataset = _sample_dataset(samples)
    builder = GroupBuilder(dataset)

    def plan(ids, *, groups=None, size=None, linestyles=True, names=None) -> GroupConfigValues:
        return cast(GroupConfigValues, builder.split(ids, groups=groups, size=size, linestyles=linestyles))

    dialog = ReorderDialog(window)
    dialog.set_dataset(1, "piezo.csv")
    dialog.set_samples([{"id": sample, "name": name} for sample, name in samples.items()])
    dialog.set_natural_order(builder.natural_order())
    dialog.set_group_planner(plan)
    columns: list[PreviewColumnItem] = [
        {"sample": sample, "channel": 0, "title": "Voltage (V)", "sample_name": name, "unit": "V"}
        for sample, name in samples.items()
    ]
    dialog.set_preview_source(columns, 80, lambda row, sample, channel: sin(row / 12) + sample / 50)
    dialog._sort.click()
    dialog._mode.setCurrentIndex(1)
    dialog._amount.setValue(2)
    dialog._apply_grouping.click()
    dialog._sample_list.setCurrentRow(1)
    dialog.open()


def _preview_collection(window: MainWindow):
    dialog = CollectWizard(window)
    dialog._folder.setText("G:/Data/raw")
    dialog.set_config_values("*.txt", 3, [("Time (s)", 1), ("Voltage (V)", 3), ("Current (mA)", 4)])
    dialog.open()


def _preview_edit_dataset(window: MainWindow, *, editing: bool = False,
                          filtered: bool = False, processing: bool = False):
    """由主程序真实接线打开工作台，预览使用隔离的示例数据集。"""
    dataset = DataSet()
    time = np.arange(60, dtype=float) / 10
    for sample, name in ((0, "Reference"), (1, "Treated")):
        values = np.column_stack((time, np.sin(time) + sample, np.cos(time) * (sample + 1)))
        dataset.expandata(DataSet().form_array(values, [name] * 3, ["Time (s)", "Voltage (V)", "Current (mA)"], sample, 3))
    session = Session()
    session.datasets[0] = DatasetEntry(0, "piezo.csv", dataset, {}, FileSource("piezo.csv", 4))
    if processing:
        companion = DataSet()
        for sample, name in ((0, "Reference"), (1, "Treated")):
            values = np.column_stack((time, np.sin(time * 2) + sample, np.cos(time * 2) * (sample + 1)))
            companion.expandata(DataSet().form_array(values, [name] * 3, ["Time (s)", "Voltage (V)", "Current (mA)"], sample, 3))
        session.datasets[1] = DatasetEntry(1, "reference.csv", companion, {}, FileSource("reference.csv", 3))
    Wiring(session, window)
    window.dataset_list.set_current(0)
    if processing:
        window.edit_dataset_requested.emit()
    elif filtered:
        window.dataset_list.samples_preview_requested.emit(0, [1])
    else:
        window.data_preview_requested.emit()
    dialog = window.findChild(EditDatasetDialog)
    assert dialog is not None
    if editing and not processing:
        dialog._edit.click()


def _preview_data_export(window: MainWindow, *, output: bool = False, invalid: bool = False):
    """演示同一快照的范围与写出资格，不执行文件操作。"""
    issue = ui_text("data_export.demo_title_issue") if output else None
    all_values: DataExportScopeValues = {"rows": 11_468, "columns": 165, "samples": 33,
        "issues": {"standard": {"csv": issue, "xlsx": issue}, "plain": {"csv": None, "xlsx": None}}}
    visible: DataExportScopeValues = {"rows": 60, "columns": 3, "samples": 1,
        "issues": {"standard": {"csv": None, "xlsx": None}, "plain": {"csv": None, "xlsx": None}}}
    dialog = DataExportDialog(window)
    dialog.set_target("piezo.csv", "output" if output else "dataset",
                      {"all": all_values} if output and not invalid else {"all": all_values, "visible": visible})
    dialog.set_location("G:/exports", "piezo")
    if invalid:
        dialog._layout.set_value("standard")
    dialog.set_plan({"folder": "G:/exports", "files": [{"path": "piezo.csv", "exists": False}],
                     "new_folders": ["G:/exports"], "issue": None})
    dialog.export_requested.connect(lambda _values: dialog.done(QDialog.DialogCode.Accepted))
    dialog.open()


def _preview_output_workbench(window: MainWindow):
    """展示含异构标题的输出表及显式统一标题字段。"""
    dialog = EditDatasetDialog(window)
    result: EditResultValues = {
        "columns": [{"sample": 0, "channel": 0, "title": "Voltage (V)", "unit": "Voltage (V)"},
                    {"sample": 0, "channel": 1, "title": "Time (s)", "unit": "Time (s)"},
                    {"sample": 1, "channel": 0, "title": "Current (mA)", "unit": "Current (mA)"},
                    {"sample": 1, "channel": 1, "title": "Time (s)", "unit": "Time (s)"}],
        "column_names": ["Reference", "Reference", "Treated", "Treated"],
        "row_count": 60, "reader": lambda row, sample, channel: row / 10 if channel else sin(row / 10) + sample,
        "father": [0, 1, 2, 3], "initial": [0, 1, 2, 3], "sample_rows": {0: 60, 1: 60},
        "starts": {}, "ends": {}, "undetected": [], "x": None, "range_labels": {},
    }
    state: EditDraftState = {
        "base": {"id": 0, "name": "piezo.csv"}, "locked": False, "dirty": True,
        "can_undo": True, "can_redo": False, "samples": [{"id": 0, "name": "Reference"}, {"id": 1, "name": "Treated"}],
        "channels": [{"id": 0, "unit": "Voltage (V)"}, {"id": 1, "unit": "Time (s)"}],
        "point_sources": [], "datasets": [], "points_reason": None,
        "history": [{"kind": "set_units", "summary": ui_text("editdataset.table_type_output")}], "history_index": 1,
        "table_type": "output", "title_issue": {"message": "c0 · Voltage (V) / Current (mA)", "column": 2,
                                                 "sample": 1, "channel": 0, "expected": "Voltage (V)", "unit": "Current (mA)"},
        "channel_titles": [{"id": 0, "titles": [("Voltage (V)", [0]), ("Current (mA)", [1])], "missing": []},
                           {"id": 1, "titles": [("Time (s)", [0, 1])], "missing": []}],
    }
    dialog.set_preview(0, "piezo.csv", result)
    dialog.set_operations(edit_operation_items())
    dialog.set_draft(state, result)
    dialog.set_processing_visible(True)
    dialog._operation.set_value("set_units")
    dialog.export_requested.connect(lambda: _preview_data_export(window, output=True))
    dialog.close_requested.connect(dialog.close_confirmed)
    dialog.open()


def _compute_preview_window(
    window: MainWindow, session: Session, dataset_id: int, samples: list[int] | None = None,
) -> ComputeDialog:
    entry = session.entry(dataset_id)
    dataset = entry.dataset
    dialog = ComputeDialog(window)
    dialog.set_operations(compute_operation_items())
    dialog.set_source({"id": dataset_id, "name": entry.name}, sample_items(dataset),
                      compute_channel_items(dataset, samples), selected_samples=samples)
    dialog.formula_check_requested.connect(
        lambda _id, samples, text: dialog.set_formula_check(text, formula_check_values(dataset, samples, text)),
    )

    def preview(values: ComputeFormValues):
        try:
            result = session.preview_compute(compute_request(values))
        except (ValueError, TypeError, KeyError, RuntimeError) as error:
            details = ErrorDialog(dialog)
            details.set_text(str(error))
            details.open()
            return
        dialog.set_preview(values, compute_preview_values(result))

    def create(values: ComputeFormValues):
        child = session.compute_dataset(compute_request(values), description=ui_text("compute.window"))
        window.dataset_list.set_datasets(dataset_items(session))
        window.dataset_list.set_current(child)
        dialog.accept()

    dialog.preview_requested.connect(preview)
    dialog.create_requested.connect(create)
    return dialog


def _onset_preview_window(window: MainWindow, session: Session, dataset_id: int) -> OnsetDialog:
    entry = session.entry(dataset_id)
    dataset = entry.dataset
    dialog = OnsetDialog(window)
    dialog.set_source({"id": dataset_id, "name": entry.name}, sample_items(dataset), compute_channel_items(dataset, None))
    dialog.scope_changed.connect(lambda _id, samples: dialog.set_channels(compute_channel_items(dataset, samples)))

    def diagnose(values: ComputeFormValues):
        request = compute_request(values)
        step = values["step"]
        assert step["kind"] == "operation"
        feature = step["params"].get("feature", "value")
        dialog.set_diagnosis(values, onset_diagnosis_values(session.preview_onset(request), str(feature)))

    def preview(values: ComputeFormValues):
        result = session.preview_compute(compute_request(values))
        dialog.set_preview(values, compute_preview_values(result))

    def create(values: ComputeFormValues):
        child = session.compute_dataset(compute_request(values), description=ui_text("onset.window"))
        window.dataset_list.set_datasets(dataset_items(session))
        window.dataset_list.set_current(child)
        dialog.accept()

    dialog.diagnosis_requested.connect(diagnose)
    dialog.preview_requested.connect(preview)
    dialog.create_requested.connect(create)
    return dialog


def _preview_combine(window: MainWindow, *, grouped: bool):
    """使用同一份成对数据展示组间极值和样品间对照曲线。"""
    dataset = DataSet()
    time = np.linspace(0, 1, 60)
    for id_, name, scale in ((0, "A1", 2), (1, "A2", 5), (2, "B1", 3), (3, "B2", 10), (4, "C", 4)):
        values = np.column_stack([time, time * scale])
        dataset.expandata(DataSet().form_array(values, [name] * 2, ["Time (s)", "Signal (V)"], id_, repeat_times=2))
    session = Session()
    session.datasets[0] = DatasetEntry(0, "relaxation.csv", dataset, {}, FileSource("relaxation.csv", 3))
    session.add_scheme(0, config={"A": {"num": [0, 1]}, "B": {"num": [2, 3]}},
                       scheme_name=lambda n: ui_text("group_scheme.default_name", n=n))
    Wiring(session, window)
    window.dataset_list.set_current(0)
    window.combine_requested.emit("group" if grouped else "among")
    dialog = window.findChild(CombineDialog)
    assert dialog is not None
    if grouped:
        dialog._value.set_value("max")
        dialog._within.method.set_value("pair")
        dialog._between_enabled.setChecked(True)
        dialog._between.stats.set_selected(["min", "max"])
    else:
        dialog._among.method.set_value("reference")
    dialog._channels.set_selected([1])


def _preview_onset(window: MainWindow):
    """用长记录中的短暂起点展示诊断视窗与批量结果。"""
    dataset = DataSet()
    time = np.linspace(0, 65, 3251)
    titles = ["Time (s)", "Signal (V)"]
    for id_, name, start in ((3, "Reference", 0.32), (9, "Treated", 0.4)):
        signal = (1 - np.exp(-9 * np.maximum(time - start, 0))) ** 1.8 + 0.1 * time + 0.005 * np.sin(17 * time)
        values = np.column_stack([time, signal])
        dataset.expandata(DataSet().form_array(values, [name] * 2, titles, id_, repeat_times=2))
    session = Session()
    session.datasets[0] = DatasetEntry(0, "relaxation.csv", dataset, {}, FileSource("relaxation.csv", 3))
    window.dataset_list.set_datasets(dataset_items(session))
    window.dataset_list.set_current(0)
    dialog = _onset_preview_window(window, session, 0)
    dialog._x.set_value(0)
    dialog._channels.set_selected([1])
    dialog._timer.stop()
    dialog._request_diagnosis()
    dialog.open()


def _preview_compute(window: MainWindow, state: str):
    dataset = DataSet()
    x = np.arange(26, dtype=float)
    titles = ["Time (s)", "Voltage (V)"]
    if state == "compute-checklist":
        titles.extend(["Current (mA)", "Frequency (Hz)", "Power (W)", "", "Impedance (Ω)", "Phase (°)",
                       "Amplitude (V)", "Reference (V)", "Temperature (°C)", "Long measurement name (kPa)"])
    for id_, name, gain in ((3, "Run 3 · Reference", 0.8), (9, "Run 9 · Treated", 1.2)):
        sample_x = x + 0.2 * (x % 2) if state == "compute-filter" and id_ == 9 else x
        if state == "compute-resample" and id_ == 9:
            sample_x = x + 4 + 0.2 * (x % 2)
        y = gain * (np.cos(sample_x / 6) + 0.4)
        if state == "compute-gaps" and id_ == 9:
            y[8:10] = np.nan
        values = np.column_stack([sample_x, *(factor * y for factor in range(1, len(titles)))])
        dataset.expandata(DataSet().form_array(values, [name] * len(titles), titles, id_, repeat_times=len(titles)))
    session = Session()
    session.datasets[0] = DatasetEntry(0, "piezo.csv", dataset, {}, FileSource("piezo.csv", len(titles) + 1))
    window.dataset_list.set_datasets(dataset_items(session))
    window.dataset_list.set_current(0)
    if state == "compute-formula-rows":
        # 通过桌面接线试算，同时展示按通道套用、分行引用和多列输出。
        dialog = Wiring(session, window)._open_compute(0, [9], mode="formula")
        dialog.set_formula_rows(
            [("base", "min(y)"), ("span", "max(y) - base"),
             ("normalized", "where(span != 0, (y - base) / span, nan)")],
            outputs=["span", "normalized"], each=[1],
        )
        dialog._preview_button.click()
        QTimer.singleShot(0, dialog, dialog._formula_editor.rows[-1].expression.setFocus)
        return
    if state == "analysis-shortcuts":
        def open_current(mode: Literal["operation", "formula"], operation: str | None = None):
            dataset_id = window.dataset_list.current_id()
            if dataset_id is None:
                return
            dialog = _compute_preview_window(window, session, dataset_id)
            dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            dialog.set_mode(mode)
            if operation is not None:
                dialog.set_operation(operation)
            dialog.open()

        def update_actions(dataset_id: int | None):
            for action in ("compute_data", "compute_formula", "compute_normalize", "compute_smooth", "onset"):
                window.set_action_enabled(action, dataset_id is not None)
            if dataset_id is None:
                summary = ui_text("status.no_dataset")
            else:
                entry = session.entry(dataset_id)
                summary = ui_count("status.dataset_summary", entry.dataset.num_samples, name=entry.name,
                                   channels=len(set(entry.dataset.channel_idx)))
            window.status_strip.set_summary(summary)

        def open_onset():
            dataset_id = window.dataset_list.current_id()
            if dataset_id is not None:
                _onset_preview_window(window, session, dataset_id).open()

        window.compute_requested.connect(open_current)
        window.compute_operation_requested.connect(lambda name: open_current("operation", name))
        window.onset_requested.connect(open_onset)
        window.dataset_list.current_changed.connect(update_actions)
        update_actions(window.dataset_list.current_id())
        return

    samples = None if state in ("compute-operation", "compute-filter", "compute-gaps", "compute-slice", "compute-resample") else [9]
    dialog = _compute_preview_window(window, session, 0, samples)
    dialog.open()
    if state == "compute-checklist":
        dialog.set_operation("derivative")
        dialog._x.set_value(0)
        dialog._channels.set_selected([0, 2, 7, 9, 10])
        return
    elif state in ("compute-operation", "compute-gaps"):
        dialog.set_operation("normalize")
        dialog._channels.set_selected([1])
    elif state == "compute-slice":
        dialog.set_operation("slice_x")
        dialog._x.set_value(0)
        dialog._channels.set_selected([1])
        dialog._slice.start.setText("0")
        dialog._slice.stop.setText("8")
        dialog._slice.mode.set_value("number")
        dialog._slice.number.setText("5")
    elif state == "compute-resample":
        dialog.set_operation("resample")
        dialog._x.set_value(0)
        dialog._channels.set_selected([1])
        dialog._resample_fields.mode.set_value("step")
        dialog._resample_fields.step.setText("0.5")
    elif state == "compute-filter":
        dialog.set_operation("filter")
        dialog._x.set_value(0)
        dialog._channels.set_selected([1])
        dialog._filter_kind.set_value("bandpass")
        dialog._filter_cutoff.setText("0.03")
        dialog._filter_cutoff_high.setText("0.2")
    else:
        dialog.set_mode("formula")
        dialog._formula.setPlainText("c1^2" if state == "compute-error" else "where(c1 > 0, log10(c1), nan)")
    if state != "compute-error":
        dialog._preview_button.click()


def _preview_edit(window: MainWindow, state: str, section: str | None = None):
    """构造可重复的编辑回填数据，供画廊和截图使用。"""
    if state == "edit-pages":
        FigurePageDialog([(7, "Voltage sweep"), (8, "Voltage sweep")], window, initial_key=8).show()
        return
    if state == "edit-conflict":
        BatchEditConflictDialog({"confirmation": "preview", "issues": [
            {"ref": {"kind": "sample", "key": 7}, "target": ("curve", 7, "layer-7"), "fields": ["style"],
             "code": "layer_missing", "queue_index": 0},
            {"ref": {"kind": "sample", "key": 8}, "target": ("figure",), "fields": [], "code": "figure_missing"},
        ]}, window, titles={7: "S07 · Voltage sweep", 8: "S08 · Control"}).show()
        return
    samples: list[SampleItem] = [{"id": 7, "name": "S07 · Voltage sweep"}, {"id": 8, "name": "S08 · Control"}]
    if state == "edit-batch":
        dialog = CurvePlotForm(window)
        layer = default_layer("line")
        layer.update(id="layer-7", x=0, y=1)
        form = dialog.values()
        form.update(dataset=1, by="group", layers=[layer])
        dialog.set_batch_view({"batch_id": 2, "revision": 3, "kind": "curve", "form": form, "can_undo": True,
                               "data": {"dataset": _DEMO_DATASETS[0], "samples": samples,
                                        "channels": _DEMO_CHANNELS[1], "groups": _DEMO_GROUPS[1],
                                        "group_scheme": "Reference"}})
        dialog.show()
        return
    if state == "edit-bar-batch":
        dialog = BarPlotForm(window)
        form = dialog.values()
        form.update(dataset=1, channels=[1], x="group", series="channel")
        dialog.set_batch_view({"batch_id": 2, "revision": 3, "kind": "bar", "form": form, "can_undo": True,
                               "data": {"dataset": _DEMO_DATASETS[0], "samples": samples,
                                        "channels": _DEMO_CHANNELS[1], "groups": _DEMO_GROUPS[1][1:],
                                        "group_scheme": "Experiment"}})
        dialog.show()
        return
    view: FigureEditViewValues = {
        "batch_id": 2, "revision": 3, "ref": {"kind": "sample", "key": 7}, "can_undo": True,
        "figure": {
            "name": {"value": "S07 · Voltage sweep", "edited": False},
            "figsize": {"value": (10, 6), "edited": False},
            "cmap": {"value": "viridis", "edited": False},
            "appearance": {"value": {"font_size": 14}, "edited": False},
            "x_title": {"value": "Time (s)", "edited": False},
            "y_title": {"value": "Voltage (V)", "edited": False},
            "legend_title": {"value": "Measurements", "edited": False},
            "x_axis": {"value": {"limits": (0, 10)}, "edited": False, "range_mode": "inherit"},
            "y_axis": {"value": {"limits": (None, None)}, "edited": True, "range_mode": "auto"},
            "members": {"value": (7,), "edited": False},
        },
        "members": {7: {"rows": {"value": (2, 8), "edited": True}, "color": {"value": None, "edited": False}}},
        "curves": [{"sample": 7, "layer": "layer-7", "kind": "scatter", "label": {"value": "S07", "edited": False},
                    "style": {"value": {"filled": True, "size": 8, "marker": "circle"}, "edited": False}}],
        "bars": [],
        "options": {"backend": "plotly", "samples": samples, "axes": ["x_axis", "y_axis"], "layer_count": 1,
                    "colorbar": True, "scatter_mapping": {"layer-7": {"color_mapped": True, "size_mapped": False}}},
    }
    view["figure"]["colorbar"] = {"value": {"cmap": "viridis", "limits": (0, 300), "title": "Frequency (Hz)"}, "edited": False}
    if state == "edit-figure":
        view["figure"]["y2_axis"] = {"value": {"limits": (0, 20)}, "edited": False, "range_mode": "manual"}
        view["figure"]["y2_title"] = {"value": "Current (mA)", "edited": False}
        view["options"]["axes"].append("y2_axis")
        view["curves"].append({
            "sample": 7, "layer": "layer-8", "kind": "line", "label": {"value": "S07", "edited": False},
            "style": {"value": {"width": 2, "linestyle": (5, 2, 1, 2), "marker": "x", "marker_size": 5,
                                "marker_color": "#1e40af"}, "edited": True},
        })
        view["options"]["layer_count"] = 2
    elif state == "edit-bar-figure":
        view["ref"] = {"kind": "bars", "key": "main"}
        view["options"].update(axes=["y_axis"], colorbar=False, layer_count=0)
        view["figure"]["bar_mode"] = {"value": "group", "edited": False}
        view["figure"]["bar_width"] = {"value": 0.8, "edited": False}
        view["bars"] = [{"series": "sample", "key": 7, "label": {"value": "S07", "edited": False},
                         "style": {"value": {"color": "#1e40af", "hatch": "slash", "edge_width": 1.2}, "edited": True}}]
    dialog = FigureEditDialog(view, window)
    if section is not None:
        dialog.select_section(section)
    dialog.show()


def build_preview(state: str) -> MainWindow:
    """按状态构造工作台，延迟打开需要先显示主窗口的对话框。"""
    window = MainWindow()
    if state == "empty":
        return window

    if state in ("data-export", "data-export-output", "data-export-invalid"):
        QTimer.singleShot(0, lambda: _preview_data_export(window, output=state != "data-export", invalid=state == "data-export-invalid"))
        return window
    if state == "data-output-workbench":
        QTimer.singleShot(0, lambda: _preview_output_workbench(window))
        return window

    if state in ("edit-batch", "edit-bar-batch", "edit-figure", "edit-bar-figure", "edit-conflict", "edit-pages"):
        QTimer.singleShot(0, lambda: _preview_edit(window, state))
        return window

    if state == "derive":
        populate_dataset_preview(window)
        QTimer.singleShot(0, lambda: _preview_derivation(window))
        return window

    if state == "collect":
        QTimer.singleShot(0, lambda: _preview_collection(window))
        return window

    if state in ("data-preview", "edit-dataset", "edit-dataset-table", "dataset-workbench", "dataset-workbench-edit",
                 "dataset-workbench-filtered", "dataset-workbench-processing"):
        QTimer.singleShot(0, lambda: _preview_edit_dataset(
            window, editing=state in ("edit-dataset-table", "dataset-workbench-edit", "dataset-workbench-filtered"),
            filtered=state == "dataset-workbench-filtered", processing=state in ("edit-dataset", "dataset-workbench-processing")))
        return window

    if state in ("compute-group", "compute-among"):
        QTimer.singleShot(0, lambda: _preview_combine(window, grouped=state == "compute-group"))
        return window
    if state == "onset":
        QTimer.singleShot(0, lambda: _preview_onset(window))
    if state in ("analysis-shortcuts", "compute-operation", "compute-filter", "compute-gaps", "compute-slice", "compute-resample",
                 "compute-formula", "compute-formula-rows", "compute-error", "compute-checklist"):
        QTimer.singleShot(0, lambda: _preview_compute(window, state))
        return window

    if state in ("dataset", "dataset-tree", "import"):
        populate_dataset_preview(window)
        if state in ("dataset", "dataset-tree"):
            populate_data_preview(window, show_on_start=False)
        if state == "dataset-tree":
            samples = window.dataset_list._items[1].child(0)
            if samples is not None:
                samples.setExpanded(True)
                window.dataset_list._tree.clearSelection()
                for index in (1, 3):
                    child = samples.child(index)
                    if child is not None:
                        child.setSelected(True)
        return window

    if state in ("groups", "group-workbench"):
        populate_group_preview(window, state)
        return window

    if state == "group-schemes":
        populate_dataset_preview(window)
        window.catalog_tabs.setCurrentWidget(window.group_list)
        window.group_list.set_schemes(1, [
            {"name": "Reference", "groups": [{"name": "Control", "num": [0, 4], "linestyle": "solid"}]},
            {"name": "Experiment", "groups": [{"name": "Control", "num": [3]}, {"name": "Stress", "num": [8, 11]}]},
        ], _DEMO_DATASETS[0]["name"])
        window.group_list.select_scheme("Experiment")
        return window

    if state in ("curve-line", "curve-scatter", "curve-plotly", "curve-schemes"):
        populate_dataset_preview(window)
        populate_curve_preview(
            window, "scatter" if state == "curve-scatter" else "line", preview_accumulate=state == "curve-plotly",
            preview_grouping=state == "curve-schemes",
        )
        return window

    if state == "appearance":
        populate_dataset_preview(window)
        populate_curve_preview(window, "line", preview_appearance=True)
        return window

    if state in ("bar", "bar-schemes"):
        populate_dataset_preview(window)
        populate_bar_preview(window, show_on_start=True, preview_grouping=state == "bar-schemes")
        return window

    if state in ("results", "results-cascade", "results-hidden", "windows", "export", "export-plotly", "export-mixed"):
        populate_results_preview(window, state)
        return window

    window.status_strip.set_summary(ui_text("demo.status_summary"))
    if state == "busy":
        window.status_strip.set_busy(True)
    elif state == "success":
        window.status_strip.show_message(ui_text("status.reordered", name="piezo.csv"), "success")
    elif state in ("error", "error-details"):
        message, _, _ = ui_text("demo.error").partition("\n\n")
        details = f"{message}\n\n{_DEMO_PLOT_TRACE}"
        window.status_strip.show_message(message, "error", details)
        if state == "error-details":
            QTimer.singleShot(0, lambda: window.status_strip.error_details_requested.emit(details))
    return window


def main():
    """解析语言和示例状态，启动组件画廊。"""
    parser = argparse.ArgumentParser(description=ui_text("demo.title_preview"))
    parser.add_argument("--language", choices=LANGUAGES, default=DEFAULT_LANGUAGE)
    parser.add_argument(
        "--state",
        choices=(
            "empty", "busy", "success", "error", "windows", "dataset", "dataset-tree", "import", "groups",
            "group-workbench", "group-schemes",
            "curve-line", "curve-scatter", "curve-plotly", "curve-schemes", "results", "results-cascade", "results-hidden",
            "bar", "bar-schemes", "appearance", "data-preview",
            "edit-batch", "edit-bar-batch", "edit-figure", "edit-bar-figure", "edit-conflict", "edit-pages",
            "export", "export-plotly", "export-mixed", "error-details", "reorder", "derive", "collect",
            "analysis-shortcuts", "compute-operation", "compute-formula", "compute-formula-rows", "compute-error",
            "compute-checklist", "compute-filter", "compute-gaps", "compute-slice", "compute-resample", "onset",
            "compute-group", "compute-among",
            "edit-dataset", "edit-dataset-table", "dataset-workbench", "dataset-workbench-edit",
            "dataset-workbench-filtered", "dataset-workbench-processing", "data-output-workbench",
            "data-export", "data-export-output", "data-export-invalid",
        ),
        default="empty",
    )
    args = parser.parse_args()

    app = create_application(sys.argv[:1], language=args.language)
    if args.state == "reorder":
        reorder = build_reorder_preview()
        reorder.show()
        return app.exec()
    window = build_preview(args.state)
    window.show()
    if args.state == "import":
        window.import_dialog.set_path("G:/data/piezo.csv")
        window.import_dialog.set_columns_per_sample(4)
        window.import_requested.emit()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
