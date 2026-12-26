"""寻峰与拟合窗口：把分析文档、曲线图、设置和表格接在一起。

主程序用 `PeakWindow` 打开一个数据集，结果从 `PeakWindow.dataset_ready` 信号出来，除此之外互不知道。
"""

import math
import time
import traceback
from collections.abc import Callable, Iterable
from functools import partial
from pathlib import Path

import numpy as np
from PySide6.QtCore import QMargins, QPoint, QRect, QSize, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QAction, QCloseEvent, QKeySequence
from PySide6.QtWidgets import (QApplication, QFileDialog, QHBoxLayout, QMainWindow, QMenu, QMessageBox, QSplitter, QTabWidget, QToolBar,
                               QToolButton, QVBoxLayout, QWidget)

from plotlib import DataSet, Dataloader, PlotlibError
from plotlib.operators.peak_fitting import peak_curve, peak_features, peak_shapes
from plotlib_gui.panels.feedback import ErrorDialog, StatusStrip
from plotlib_gui.panels.file_dialogs import ImportDialog
from plotlib_gui.panels.form_fields import ChoiceField
from plotlib_gui.theme.qt_theme import ElidedLabel, apply_theme, make_action_button, make_label, make_panel, plain_tooltip

from . import analysis, results
from .analysis import FitJob, SampleState
from .canvas import PeakCanvas, PeakMark, Scene
from .document import _LAST_NUMBER, Document
from .panels import Cell, OutputDialog, Overview, OverviewRow, PeakTable, SettingsPanel, number_text
from .texts import PeaksError, text

_MARGIN = 16
_SIZE = QSize(1320, 860)     # 屏幕放得下时的初始大小，不含标题栏
_CASCADE = 28               # 几个窗口错开多少
_SMOOTH = 700               # 画模型用多少个点
_FEW_POINTS = 30            # 点再少，寻峰就分不清噪声和峰
_POOR = 0.99                # R² 低于它时在表里标出来
_FIT_COLUMNS = ('position', 'height', 'width', 'area')
_SHAPE_COLUMNS = ('mix', 'skew', 'alpha', 'beta')
_EXTRA_COLUMNS = ('strength', 'tau')


def _place_frame(area: QRect, size: QSize, center: QPoint, taken: Iterable[QPoint] = ()) -> QRect:
    """
    算出窗口连边框放在哪：中心尽量在 *center*，整个留在屏幕可用区 *area* 里，放不下就缩小。

    *taken* 是已有窗口的左上角，太近时错开，往右下，靠边时往空位多的一侧；错到边上还让不开就叠着。
    """
    frame = QRect(QPoint(), size.boundedTo(area.size()))
    frame.moveCenter(center)
    first, last = area.topLeft(), area.bottomRight() - frame.bottomRight() + frame.topLeft()      # 左上角能到的范围

    def inside(corner: QPoint) -> QPoint:
        return QPoint(max(first.x(), min(corner.x(), last.x())), max(first.y(), min(corner.y(), last.y())))
    corner, taken = inside(frame.topLeft()), list(taken)
    step = QPoint(_CASCADE if corner.x() - first.x() <= last.x() - corner.x() + _CASCADE else -_CASCADE,
                  _CASCADE if corner.y() - first.y() <= last.y() - corner.y() + _CASCADE else -_CASCADE)
    for _ in taken:
        if all((corner - other).manhattanLength() >= _CASCADE for other in taken):
            break
        corner = inside(corner + step)
    frame.moveTopLeft(corner)
    return frame


class _FitThread(QThread):
    """在后台依次拟合几个样品，每完成一个报告一次；可以中途停下，已经完成的仍然有效。"""

    progressed = Signal(int)

    def __init__(self, jobs: list[FitJob], parent: QWidget):
        super().__init__(parent)
        self.jobs = jobs
        self.done: dict[int, SampleState] = {}
        self.failed: dict[int, Exception] = {}
        self.stopped = False

    def run(self) -> None:
        for index, job in enumerate(self.jobs, start=1):
            if self.stopped:
                return
            try:
                state = job.run(lambda: self.stopped)
                if self.stopped:                    # 中途停下的结果不收
                    return
                self.done[job.sample] = state
            except Exception as exc:                # 线程里的异常没有别处接，都记到对应的样品上
                self.failed[job.sample] = exc
            self.progressed.emit(index)


class PeakWindow(QMainWindow):
    """
    寻峰与拟合窗口。

    Parameters
    ----------
    dataset : DataSet, optional
        要分析的数据，不会被修改；省略时从菜单打开文件。
    name : str, default: ''
        数据集的名字。
    hosted : bool, default: False
        是否由主程序打开：输出时多出「创建数据集」，结果由 `dataset_ready` 发出；菜单里不能另开文件。
    parent : QWidget, optional
        父窗口。

    Signals
    -------
    dataset_ready(object)
        每次发送一份 `plotlib_peaks.results.Result`。选择多种输出时，按结果类型分别发送。

    Examples
    --------
    在已有 Qt 应用中打开数据集并接收各份输出。调用方需保留窗口引用。

    .. code-block:: python

        from plotlib_peaks import PeakWindow

        window = PeakWindow(dataset, 'tan δ', hosted=True)
        window.dataset_ready.connect(lambda result: print(result.name, result.dataset.data.shape))
        window.show_near()
    """

    dataset_ready = Signal(object)

    def __init__(self, dataset: DataSet | None = None, name: str = '', *, hosted: bool = False, parent: QWidget | None = None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(_SIZE)
        self._hosted = hosted
        self._document: Document | None = None
        self._sample: int | None = None
        self._picked: list[int] = []
        self._thread: _FitThread | None = None
        self._failures: dict[int, tuple[SampleState | None, str]] = {}
        self._folder = ''
        self._agreed = False
        self._actions: dict[str, QAction] = {}
        self._overview_queue: list[int] = []
        self._overview_rows: dict[int, OverviewRow] = {}
        self._overview_timer = QTimer(self)
        self._overview_timer.setInterval(0)
        self._overview_timer.timeout.connect(self._fill_overview)

        self.status = StatusStrip()
        self.status.error_details_requested.connect(self._show_error)
        self.setStatusBar(self.status)
        self.panel = SettingsPanel()
        self.canvas = PeakCanvas()
        self.table = PeakTable()
        self.overview = Overview()
        self._build_menu()
        self._build_body()
        self._connect()
        apply_theme(self)
        self._fit_minimum()
        if dataset is None:
            self._refresh()
        else:
            self.set_dataset(dataset, name)

    def show_near(self, reference: QWidget | None = None, others: Iterable[QWidget] = ()) -> None:
        """
        显示窗口，整个留在一块屏幕里，标题栏总能够到。直接 ``show()`` 时位置由系统决定，可能伸出屏幕。

        Parameters
        ----------
        reference : QWidget or None, optional
            开在它所在的屏幕上，以它为中心；省略时在主屏居中。
        others : iterable of QWidget, optional
            已经开着的窗口，位置和它们错开。
        """
        screen = reference.screen() if reference is not None else QApplication.primaryScreen()
        area = screen.availableGeometry()
        center = reference.frameGeometry().center() if reference is not None else area.center()
        taken = [other.frameGeometry().topLeft() for other in others if other.isVisible()]
        self.setScreen(screen)
        self.winId()                                # 先建好系统窗口，才知道标题栏和边框多厚
        margins = self._place(area, center, taken)
        self.show()
        if self.windowHandle().frameMargins() != margins or not area.contains(self.frameGeometry()):
            self._place(area, center, taken)        # 各屏缩放不同时，显示后边框才定下来

    def _place(self, area: QRect, center: QPoint, taken: Iterable[QPoint]) -> QMargins:
        """按现在的边框厚度摆好，返回用的厚度；屏幕太小时最小尺寸也跟着缩。"""
        margins = self.windowHandle().frameMargins()
        self.setMinimumSize(self.minimumSize().boundedTo(area.marginsRemoved(margins).size()))
        self.setGeometry(_place_frame(area, _SIZE.grownBy(margins), center, taken).marginsRemoved(margins))
        return margins

    # ── 搭界面 ──
    def _build_menu(self) -> None:
        bar = self.menuBar()
        bar.setNativeMenuBar(False)
        file = bar.addMenu(text('menu.file'))
        if not self._hosted:
            self._add(file, 'open', self.choose_file, 'Ctrl+O')
        self._add(file, 'output', self.open_output, 'Ctrl+E')
        file.addSeparator()
        self._add(file, 'close', self.close, 'Ctrl+W')
        edit = bar.addMenu(text('menu.edit'))
        self._add(edit, 'undo', self.undo, QKeySequence.StandardKey.Undo)
        self._add(edit, 'redo', self.redo, QKeySequence.StandardKey.Redo)
        edit.addSeparator()
        self._add(edit, 'delete', self.delete_peaks)
        self._add(edit, 'reset', self.reset_sample)
        run = bar.addMenu(text('menu.analysis'))
        self._add(run, 'fit', lambda: self.fit([self._sample]), 'F5')
        self._add(run, 'fit_all', self.fit_all, 'Shift+F5')
        self._add(run, 'fit_more', lambda: self.fit([self._sample], extra=True), 'F6')
        self._add(run, 'stop', self.stop)
        run.addSeparator()
        self._add(run, 'copy_to_all', self.copy_to_all)
        self._add(run, 'match', self.match_numbers)
        view = bar.addMenu(text('menu.view'))
        self._add(view, 'show_all', self.canvas.show_all, 'Ctrl+0')
        view.addSeparator()
        self._add(view, 'previous', lambda: self.step(-1), 'Alt+Up')
        self._add(view, 'next', lambda: self.step(1), 'Alt+Down')
        self._add(bar.addMenu(text('menu.help')), 'help', self.show_help, 'F1')

    def _add(self, menu: QMenu, name: str, call: Callable[[], object],
             keys: str | QKeySequence.StandardKey | None = None) -> None:
        action = menu.addAction(text(f'action.{name}'))
        action.triggered.connect(lambda: call())
        if keys is not None:
            action.setShortcut(QKeySequence(keys))
        self._actions[name] = action

    def _build_body(self) -> None:
        workspace = QWidget()
        workspace.setObjectName('workspace')
        self.setCentralWidget(workspace)
        layout = QVBoxLayout(workspace)
        layout.setContentsMargins(_MARGIN, 8, _MARGIN, 12)
        layout.setSpacing(8)
        self._toolbar = QToolBar()
        self._toolbar.setObjectName('workspaceToolbar')
        self._toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self._toolbar.setMovable(False)
        for group in ((() if self._hosted else ('open',)), ('undo', 'redo'), ('fit', 'fit_all', 'fit_more', 'stop'),
                      ('copy_to_all', 'match'), ('output',)):
            if group and self._toolbar.actions():
                self._toolbar.addSeparator()
            self._toolbar.addActions([self._actions[name] for name in group])
        layout.addWidget(self._toolbar)

        settings = make_panel('settingsPanel')
        settings.setMinimumWidth(self.panel.needed_width() + 4)         # 两侧描边各 2
        column = QVBoxLayout(settings)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        header, row = self._header('catalogHeader', make_label(text('settings.title'), 'workspaceHeading'))
        self._defaults = make_action_button(text('settings.defaults'), compact=True)
        self._defaults.setToolTip(plain_tooltip(text('settings.defaults_hint')))
        self._defaults.clicked.connect(self._reset_settings)
        row.addStretch()
        row.addWidget(self._defaults)
        column.addWidget(header)
        column.addWidget(self.panel, 1)

        self._tables = QTabWidget()
        self._tables.setProperty('role', 'figureEditTabs')
        page = QWidget()
        inner = QVBoxLayout(page)
        inner.setContentsMargins(8, 8, 8, 8)
        tools = QHBoxLayout()
        self._table_hint = make_label('', 'empty')
        self._table_hint.setWordWrap(True)
        tools.addWidget(self._table_hint, 1)
        self._reset_sample = make_action_button(text('action.reset'), compact=True)
        self._reset_sample.clicked.connect(self._actions['reset'].trigger)
        tools.addWidget(self._reset_sample)
        inner.addLayout(tools)
        inner.addWidget(self.table)
        self._tables.addTab(page, text('table.peaks'))
        self._tables.addTab(self.overview, text('table.overview'))
        self._right = QSplitter(Qt.Orientation.Vertical)
        self._right.setChildrenCollapsible(False)
        self._right.setHandleWidth(10)
        self._right.addWidget(self._plot_panel())
        self._right.addWidget(self._tables)
        self._right.setStretchFactor(0, 1)
        self._right.setSizes([520, 220])

        split = QSplitter(Qt.Orientation.Horizontal)
        split.setObjectName('workspaceSplitter')
        split.setChildrenCollapsible(False)
        split.setHandleWidth(16)
        split.addWidget(settings)
        split.addWidget(self._right)
        split.setStretchFactor(1, 1)
        split.setSizes([settings.minimumWidth(), 920])
        layout.addWidget(split, 1)

    def _fit_minimum(self) -> None:
        """最小宽度要放得下整条工具栏和左右两栏，中英文不一样宽。"""
        self._toolbar.ensurePolished()
        bar = self._toolbar.sizeHint().width() + 2 * _MARGIN
        self.setMinimumSize(max(bar, self.panel.needed_width() + 640), 640)

    @staticmethod
    def _header(name: str, *widgets: QWidget) -> tuple[QWidget, QHBoxLayout]:
        header = make_panel(name)
        header.setFixedHeight(36)
        row = QHBoxLayout(header)
        row.setContentsMargins(12, 0, 8, 0)
        row.setSpacing(8)
        for widget in widgets:
            row.addWidget(widget)
        return header, row

    def _plot_panel(self) -> QWidget:
        panel = make_panel('plotPanel')
        column = QVBoxLayout(panel)
        column.setContentsMargins(2, 2, 2, 2)
        column.setSpacing(0)
        self._modes: dict[str, QToolButton] = {}
        header, row = self._header('plotHeader')
        row.setContentsMargins(4, 0, 8, 0)
        for mode in ('measure', 'fit'):
            button = QToolButton()
            button.setProperty('role', 'contextTab')
            button.setText(text(f'mode.{mode}'))
            button.setToolTip(plain_tooltip(text(f'mode.{mode}_hint')))
            button.setCheckable(True)
            button.setAutoExclusive(True)
            button.clicked.connect(partial(self._set_mode, mode))
            row.addWidget(button)
            self._modes[mode] = button
        self._quality = ElidedLabel()
        self._quality.setProperty('role', 'status')
        row.addSpacing(8)
        row.addWidget(self._quality, 1)
        self._previous, self._next = (self._step_button(text_, name) for text_, name in (('‹', 'previous'), ('›', 'next')))
        self._samples = ChoiceField()
        self._samples.setFixedWidth(270)
        self._samples.setAccessibleName(text('table.sample'))
        self._all = make_action_button(text('action.show_all'), compact=True)
        self._all.clicked.connect(self.canvas.show_all)
        for widget in (self._previous, self._samples, self._next, self._all):
            row.addWidget(widget)
        column.addWidget(header)
        self._note = make_label('', 'status')
        self._note.setContentsMargins(12, 6, 12, 0)
        self._note.setWordWrap(True)
        column.addWidget(self._note)
        column.addWidget(self.canvas, 1)
        return panel

    def _step_button(self, words: str, name: str) -> QToolButton:
        button = QToolButton()
        button.setProperty('role', 'contextTab')
        button.setText(words)
        button.setToolTip(text(f'action.{name}'))
        button.setAccessibleName(text(f'action.{name}'))
        button.clicked.connect(self._actions[name].trigger)
        return button

    def _connect(self) -> None:
        self.panel.changed.connect(self._change)
        self.panel.settled.connect(self._end_drag)
        self.panel.view_range_requested.connect(self._use_view)
        self.panel.anchor_mode_changed.connect(lambda _: self._refresh_plot())
        self.panel.anchors_reset_requested.connect(self._reset_anchors)
        self.panel.background_edited.connect(lambda name, value: self._act(
            lambda document, sample: document.set_background_value(sample, name, value)))
        self.panel.background_fixed.connect(lambda name, fixed: self._act(
            lambda document, sample: document.set_background_fixed(sample, name, fixed)))
        canvas = self.canvas
        canvas.peak_selected.connect(lambda number: self.pick([] if number is None else [number]))
        canvas.add_requested.connect(self.add_peak)
        canvas.adopt_requested.connect(self.adopt)
        canvas.peak_dragged.connect(self._drag_peak)
        canvas.width_dragged.connect(self._drag_width)
        canvas.range_dragged.connect(lambda span: self._change('span', span))
        canvas.span_dragged.connect(lambda number, low, high: self._act(
            lambda document, sample: document.set_span(sample, number, (low, high), merge=('span', number))))
        canvas.anchors_changed.connect(lambda points: self._act(
            lambda document, sample: document.set_anchors(sample, points, merge='anchors')))
        canvas.drag_finished.connect(self._end_drag)
        canvas.menu_requested.connect(self._plot_menu)
        canvas.delete_requested.connect(self.delete_peaks)
        canvas.step_requested.connect(self.step)
        canvas.view_changed.connect(self._view_changed)
        self.table.value_edited.connect(self._edit_value)
        self.table.peaks_selected.connect(self.pick)
        self.table.menu_requested.connect(self._table_menu)
        self.table.delete_requested.connect(self.delete_peaks)
        self.overview.sample_chosen.connect(self.show_sample)
        self.overview.quantity_changed.connect(self._restart_overview)
        self._tables.currentChanged.connect(lambda _: self._restart_overview())
        self._samples.currentIndexChanged.connect(lambda _: self.show_sample(self._samples.currentData()))

    # ── 数据 ──
    @property
    def document(self) -> Document | None:
        """当前的分析文档。"""
        return self._document

    @property
    def sample(self) -> int | None:
        """当前显示的样品号。"""
        return self._sample

    def set_dataset(self, dataset: DataSet, name: str) -> None:
        """
        换一份数据，原来的分析丢掉。

        Raises
        ------
        PeaksError
            没有能分析的样品。
        """
        document = Document(dataset, name)
        self._drop_thread()
        self._document, self._sample, self._picked = document, document.samples[0], []
        self._failures.clear()
        self._samples.set_choices([(f'{sample} · {document.sample_name(sample)}', sample) for sample in document.samples],
                                  self._sample)
        self._samples.setToolTip(plain_tooltip(self._samples.currentText()))
        self.setWindowTitle(f'{name} — {text("window.title")}' if name else text('window.title'))
        self.status.show_message(text('status.hint'))
        self._refresh()

    def choose_file(self) -> None:
        """选文件和每个样品的列数，读成数据集。"""
        dialog = ImportDialog(self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.open_requested.connect(self.open_file)
        dialog.open()

    def open_file(self, path: str, columns: int) -> None:
        """读一个标准宽表文件。"""
        if not self._may_discard():
            return
        try:
            self.set_dataset(Dataloader(columns_per_sample=columns).load_data(path), Path(path).stem)
        except Exception as exc:
            self._report('error.open', exc)

    # ── 动作的共同部分 ──
    def _act(self, call: Callable[[Document, int], object]) -> bool:
        """对当前样品做一个动作再刷新；业务上不允许时在状态栏说明，返回是否做成。"""
        if self._document is None or self._sample is None:
            return False
        try:
            call(self._document, self._sample)
        except (PeaksError, PlotlibError) as exc:
            self.status.show_message(str(exc), 'error')
            self._refresh()
            return False
        self._refresh()
        return True

    def _report(self, key: str, exc: Exception) -> None:
        """动作失败：状态栏记一条，再弹出详情。"""
        message = text(key, error=str(exc) or type(exc).__name__)
        details = f'{message}\n\n{"".join(traceback.format_exception(exc))}'
        self.status.show_message(message, 'error', details)
        self._show_error(details)

    def _show_error(self, details: str) -> None:
        dialog = ErrorDialog(self)
        dialog.set_text(details)
        dialog.open()

    def _change(self, name: str, value: object) -> None:
        if name in ('x', 'y'):
            self._picked = []
        self._act(lambda document, _: document.change(merge=('height',) if name == 'height' else None, **{name: value}))

    def _reset_settings(self) -> None:
        """保留 X、Y 选择，按当前横轴的数据分布恢复初始刻度、峰形和基线。整次操作可撤销。"""
        self._act(lambda document, _: document.reset_settings())

    def _set_mode(self, mode: str) -> None:
        self.panel.anchor_button.setChecked(False)
        self._act(lambda document, _: document.change(mode=mode))

    def _use_view(self) -> None:
        view = self.canvas.view
        if view is not None and self._act(lambda document, _: document.change(span=view)):
            self.canvas.show_all()

    def _view_changed(self) -> None:
        """放大过才能把视野当作范围；拟合曲线按新的范围重画得更密。"""
        self.panel.set_view_available(self.canvas.view is not None)
        if self._document is not None and self._document.settings.mode == 'fit':
            self._refresh_plot()

    def _reset_anchors(self) -> None:
        self._act(lambda document, sample: document.set_anchors(
            sample, analysis.default_anchors(document.curve(sample))))

    def _end_drag(self) -> None:
        if self._document is not None:
            self._document.end_merge()

    # ── 选样品和峰 ──
    def show_sample(self, sample: int | None) -> None:
        """切换到一个样品。"""
        if self._document is None or sample is None or sample == self._sample or sample not in self._document.samples:
            return
        self._sample = sample
        self._picked = [number for number in self._picked if self._has_peak(number)]
        self.canvas.forget_height()
        self._refresh(others=False)

    def _has_peak(self, number: int) -> bool:
        assert self._document is not None and self._sample is not None
        return self._document.problem(self._sample) is None and self._document.state(self._sample).peak(number) is not None

    def step(self, by: int) -> None:
        """换到前后第几个样品，到头就停。"""
        if self._document is not None and self._sample is not None:
            samples = self._document.samples
            place = samples.index(self._sample) + by
            if 0 <= place < len(samples):
                self.show_sample(samples[place])

    def pick(self, numbers: list[int]) -> None:
        """选中几个峰；图上突出显示第一个。"""
        if numbers != self._picked:
            self._picked = list(numbers)
            self.table.set_selected(numbers)
            self._refresh_plot()
            self._refresh_actions()

    # ── 改峰 ──
    def add_peak(self, x: float, snap: bool = True) -> None:
        """在 *x* 加一个峰，*snap* 时吸附到附近的峰顶。"""
        def call(document: Document, sample: int) -> None:
            curve = document.curve(sample)
            limits = self.canvas.view or (float(curve.x[0]), float(curve.x[-1]))
            reach = 0.02 * abs(curve.to_u(limits[1]) - curve.to_u(limits[0]))
            step = float(np.median(np.diff(curve.u)))
            self._picked = [document.add_peak(sample, x, snap=max(reach, 2.5 * step) if snap else None)]
        self._act(call)

    def adopt(self, index: int) -> None:
        """采用一处「可能是峰」。"""
        def call(document: Document, sample: int) -> None:
            maybe = document.maybe(sample)
            if index < len(maybe):
                item = maybe[index]
                self._picked = [document.add_peak(sample, item.x, down=item.down, width=item.width)]
        self._act(call)

    def delete_peaks(self) -> None:
        """删掉选中的峰。"""
        if self._picked:
            numbers, self._picked = self._picked, []
            self._act(lambda document, sample: document.remove_peaks(sample, numbers))

    def reset_sample(self) -> None:
        """当前样品回到自动结果。"""
        self._picked = []
        self._act(lambda document, sample: document.reset(sample))

    def _drag_peak(self, number: int, x: float, y: float) -> None:
        def call(document: Document, sample: int) -> None:
            height = None
            if document.settings.mode == 'fit':
                curve, state = document.curve(sample), document.state(sample)
                floor = 0.0
                if not document.settings.log_y:
                    floor = float(analysis.model_curves(curve, state, document.base(sample, state), np.array([x]))[0][0])
                height = y - floor
                peak = state.peak(number)
                if peak is not None and height * (-1 if peak.down else 1) <= 0:
                    height = None               # 拖过基线时只挪位置，不翻转方向
            document.move_peak(sample, number, x, height=height, merge=('peak', number))
        self._act(call)

    def _drag_width(self, number: int, x: float) -> None:
        def call(document: Document, sample: int) -> None:
            curve = document.curve(sample)
            peak = document.state(sample).peak(number)
            if peak is None or peak.model is None:
                return
            now, center, there = peak_features(peak.model)['width'], curve.to_u(peak.x), curve.to_u(x)
            left, right = self._half_places(curve, peak.model, now / 2)
            half = abs(curve.to_u(right if there > center else left) - center)          # 不对称的峰两边不一样远，按比例改
            ratio = abs(there - center) / half if half > 0 else math.nan
            if not ratio > 0:
                return
            merge = 'width', number
            if 'width' in peak.model.values:
                document.set_value(sample, number, 'width', now * ratio, merge=merge)
            elif 'alpha' in peak.model.values:          # 介电峰的宽度由 alpha 定
                document.set_value(sample, number, 'alpha', peak.model.values['alpha'] / ratio, merge=merge)
        self._act(call)

    def _edit_value(self, number: int, name: str, words: str) -> None:
        def call(document: Document, sample: int) -> None:
            try:
                value = float(words)
            except ValueError:
                raise PeaksError('error.number') from None
            if not math.isfinite(value):
                raise PeaksError('error.number')
            if name == 'number':
                if value != int(value):
                    raise PeaksError('error.peak_number', last=_LAST_NUMBER)
                document.set_number(sample, number, int(value))
                self._picked = [int(value)]
            elif document.settings.mode == 'measure':
                curve = document.curve(sample)
                if not curve.x[0] <= value <= curve.x[-1]:
                    raise PeaksError('error.outside')
                document.move_peak(sample, number, value)
            else:
                document.set_value(sample, number, name, value)
        self._act(call)

    # ── 右键菜单 ──
    def _popup_menu(self) -> QMenu:
        menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        return menu

    def _plot_menu(self, number: int | None, x: float, spot: QPoint) -> None:
        if self._document is None or self._sample is None:
            return
        menu = self._popup_menu()
        if number is None:
            menu.addAction(text('menu.add_here'), lambda: self.add_peak(x, True))
            menu.addAction(text('menu.add_exact'), lambda: self.add_peak(x, False))
            menu.addSeparator()
            menu.addAction(text('settings.span_view'), self._use_view).setEnabled(self.canvas.view is not None and self._thread is None)
            menu.addAction(text('action.show_all'), self.canvas.show_all)
        else:
            self._fill_peak_menu(menu, number, None)
        menu.popup(spot)

    def _table_menu(self, number: int, name: str | None, spot: QPoint) -> None:
        menu = self._popup_menu()
        self._fill_peak_menu(menu, number, name)
        menu.popup(spot)

    def _fill_peak_menu(self, menu: QMenu, number: int, name: str | None) -> None:
        document, sample = self._document, self._sample
        assert document is not None and sample is not None
        peak = document.state(sample).peak(number)
        if peak is None:
            return
        chosen = self._picked if number in self._picked else [number]
        if document.settings.mode == 'fit' and peak.model is not None:
            shapes = menu.addMenu(text('menu.shape'))
            for shape, spec in peak_shapes().items():
                if spec.log_x and not document.settings.log_x:
                    continue
                action = shapes.addAction(text(f'shape.{shape}'), partial(self._act_on, 'set_shape', chosen, shape))
                action.setCheckable(True)
                action.setChecked(shape == peak.model.shape)
            fixed = menu.addMenu(text('menu.fixed'))
            for parameter in peak.model.values:
                own = parameter in peak.model.fixed
                action = fixed.addAction(text(f'value.{parameter}'), partial(self._act_on, 'set_fixed', number, parameter, not own))
                action.setCheckable(True)
                action.setChecked(own)
            if name in peak.model.values:
                own = name in peak.model.fixed
                menu.addAction(text('menu.release' if own else 'menu.fix', name=text(f'value.{name}')),
                               partial(self._act_on, 'set_fixed', number, name, not own))
            menu.addSeparator()
        elif document.settings.mode == 'measure':
            menu.addAction(text('menu.auto_span'), partial(self._act_on, 'set_span', number, None)).setEnabled(peak.span is not None)
        menu.addAction(text('menu.delete'), self._delete_later(chosen))

    def _delete_later(self, numbers: list[int]) -> Callable[[], None]:
        def call() -> None:
            self._picked = list(numbers)
            self.delete_peaks()
        return call

    def _act_on(self, method: str, *values: object) -> None:
        self._act(lambda document, sample: getattr(document, method)(sample, *values))

    # ── 成批和拟合 ──
    def copy_to_all(self) -> None:
        """把当前样品的峰套用到全部样品。"""
        skipped: list[int] = []

        def call(document: Document, sample: int) -> None:
            if not document.state(sample).peaks:
                raise PeaksError('error.no_peaks')
            skipped.extend(document.copy_to_all(sample))
        if self._act(call) and self._document is not None:
            count = len(self._document.samples) - 1 - len(skipped)
            self.status.show_message(text('status.copied', count=count), 'success')

    def match_numbers(self) -> None:
        """其他样品的峰号对齐到当前样品。"""
        if self._act(lambda document, sample: document.match_numbers(sample)):
            self.status.show_message(text('status.matched'), 'success')

    def fit_all(self) -> None:
        """拟合全部样品。"""
        if self._document is not None:
            self.fit(self._document.samples)

    def fit(self, samples: Iterable[int | None], *, extra: bool = False) -> None:
        """在后台拟合几个样品；没有在拟合模式时先切过去。*extra* 时先按残差补一个峰。"""
        document = self._document
        if document is None or self._thread is not None:
            return
        if document.settings.mode != 'fit':
            document.change(mode='fit')
        jobs, failed = [], {}
        chosen = [sample for sample in samples if sample is not None]
        for sample in chosen:
            try:
                jobs.append(document.fit_job(sample, extra=extra))
            except (PeaksError, PlotlibError) as exc:
                failed[sample] = exc
        self._thread = thread = _FitThread(jobs, self)
        thread.failed.update(failed)
        thread.progressed.connect(lambda count: self.status.show_message(
            text('status.fitting', done=count, total=len(jobs))))
        thread.finished.connect(partial(self._fit_finished, thread))
        self.status.show_message(text('status.fitting', done=0, total=len(jobs)))
        self._refresh_actions()
        thread.start()

    def stop(self) -> None:
        """停止拟合；已经拟合好的样品照样收下。"""
        if self._thread is not None:
            self._thread.stopped = True

    def _drop_thread(self) -> None:
        """停下后台的拟合并等它结束，结果不要；换数据和关窗时用。"""
        if self._thread is not None:
            thread, self._thread = self._thread, None
            thread.stopped = True
            thread.wait()

    def _fit_finished(self, thread: _FitThread) -> None:
        document = self._document
        if thread is not self._thread or document is None:      # 换过数据，这一批已经不要了
            thread.deleteLater()
            return
        self._thread = None
        before = {job.sample: job.state for job in thread.jobs}
        # 拟合期间又改过的样品不收，免得盖掉新的修改
        done = {sample: state for sample, state in thread.done.items()
                if sample in document.samples and document.problem(sample) is None and document.state(sample) is before[sample]}
        document.accept(done)
        for sample in done:
            self._failures.pop(sample, None)
        for sample, exc in thread.failed.items():
            state = document.state(sample) if document.problem(sample) is None else None
            self._failures[sample] = state, str(exc) or type(exc).__name__
        thread.deleteLater()
        self._refresh()
        if thread.failed and not done:
            first = next(iter(thread.failed.values()))
            self.status.show_message(text('status.fit_failed', error=str(first) or type(first).__name__), 'error')
        elif thread.failed:
            self.status.show_message(text('status.fit_partly', done=len(done), failed=len(thread.failed)), 'error',
                                     '\n'.join(f'{document.sample_name(sample)}: {exc}' for sample, exc in thread.failed.items()))
        elif len(done) < len(thread.jobs):                      # 停下了，或拟合期间改过
            self.status.show_message(text('status.fit_skipped', done=len(done), left=len(thread.jobs) - len(done)))
        else:
            self.status.show_message(text('status.fitted', count=len(done)), 'success')

    def undo(self) -> None:
        """撤销一步。"""
        if self._document is not None:
            self._document.undo()
            self._refresh()

    def redo(self) -> None:
        """重做一步。"""
        if self._document is not None:
            self._document.redo()
            self._refresh()

    # ── 输出 ──
    def open_output(self) -> None:
        """打开输出对话框。"""
        document = self._document
        if document is None:
            return
        notes = []
        fitting = document.settings.mode == 'fit'
        fine = [sample for sample in document.samples if document.problem(sample) is None]
        if len(fine) < len(document.samples):
            notes.append(text('output.skipped', count=len(document.samples) - len(fine)))
        if fitting and (raw := [sample for sample in fine if document.state(sample).quality is None]):
            notes.append(text('output.unfitted', count=len(raw)))
        dialog = OutputDialog(self, document.name, fitting=fitting, hosted=self._hosted, notes=notes)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.send_requested.connect(partial(self._send, dialog))
        dialog.save_requested.connect(partial(self._save, dialog))
        dialog.open()

    def _results(self, kinds: list[results.Kind], errors: bool) -> list[results.Result]:
        """勾选的结果。"""
        assert self._document is not None
        return [results.result(self._document, kind, errors=errors) for kind in kinds]

    def _send(self, dialog: OutputDialog, kinds: list[results.Kind], errors: bool) -> None:
        try:
            made = self._results(kinds, errors)
        except (PeaksError, PlotlibError) as exc:
            self._report('error.output', exc)
            return
        for result in made:
            self.dataset_ready.emit(result)
        self._output_done(dialog, text('status.sent', count=len(made)))

    def _save(self, dialog: OutputDialog, kinds: list[results.Kind], errors: bool, format_: str) -> None:
        try:
            made = self._results(kinds, errors)
        except (PeaksError, PlotlibError) as exc:
            self._report('error.output', exc)
            return
        folder = QFileDialog.getExistingDirectory(dialog, text('output.folder'), self._folder)
        if not folder:
            return
        paths = [Path(folder) / f'{_file_name(result.name)}.{format_}' for result in made]
        if (old := [path.name for path in paths if path.exists()]) and not self._ask('output.overwrite', '\n'.join(old)):
            return
        self._folder = folder
        try:
            for path, result in zip(paths, made):
                result.dataset.save(path)
        except (OSError, PlotlibError) as exc:
            self._report('error.output', exc)
            return
        self._output_done(dialog, text('status.saved', count=len(paths), folder=folder))

    def _output_done(self, dialog: OutputDialog, message: str) -> None:
        assert self._document is not None
        self._document.mark_exported()
        dialog.accept()
        self.status.show_message(message, 'success')

    def _ask(self, key: str, details: str = '') -> bool:
        """弹窗问是否继续，默认不继续。"""
        box = QMessageBox(self)
        box.setWindowTitle(text('window.title'))
        box.setText(text(key))
        box.setInformativeText(details)
        # QMessageBox 添加按钮时就会初始化样式，先指定危险操作和取消的颜色。
        go = make_action_button(text(f'{key}_yes'))
        go.setProperty('variant', 'danger')
        stay = make_action_button(text('output.cancel'))
        box.addButton(go, QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(stay, QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(stay)
        box.exec()
        return box.clickedButton() is go

    @property
    def unsaved(self) -> bool:
        """有没有没输出的修改。"""
        return self._document is not None and self._document.unsaved

    def may_close(self) -> bool:
        """有没输出的修改时问要不要丢掉，返回能不能关；不关窗口。"""
        return self._may_discard()

    def close_now(self) -> None:
        """不再问，直接关；先用 `may_close` 问过。"""
        self._agreed = True
        self.close()

    def _may_discard(self) -> bool:
        return not self.unsaved or self._ask('window.discard')

    def closeEvent(self, event: QCloseEvent) -> None:
        """有没输出的修改时先问；关掉前等后台的拟合停下。"""
        if not self._agreed and not self._may_discard():
            event.ignore()
            return
        self._drop_thread()
        self._overview_timer.stop()
        super().closeEvent(event)

    def show_help(self) -> None:
        """弹出操作说明。"""
        box = QMessageBox(self)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        box.setWindowTitle(text('help.title'))
        box.setText(text('help.title'))
        box.setInformativeText(text('help.body'))
        box.addButton(make_action_button(text('help.close')), QMessageBox.ButtonRole.AcceptRole)
        box.open()

    # ── 刷新 ──
    def _refresh(self, *, others: bool = True) -> None:
        """文档或当前样品变了：全部显示重来；*others* 为 False 时只是换样品，全部样品表不重算。"""
        document, sample = self._document, self._sample
        if document is None or sample is None:
            self.canvas.show_scene(None)
            self._note.setText(text('window.empty'))
            self._note.show()
            self._refresh_actions()
            self.status.set_summary('')
            return
        settings = document.settings
        with_samples = self._samples.blockSignals(True)
        self._samples.set_value(sample)
        self._samples.setToolTip(plain_tooltip(self._samples.currentText()))
        self._samples.blockSignals(with_samples)
        for mode, button in self._modes.items():
            button.setChecked(mode == settings.mode)
        self._table_hint.setText(text(f'table.{settings.mode}_hint'))
        self.panel.set_settings(settings, document.channels())
        self.panel.set_view_available(self.canvas.view is not None)
        self._picked = [number for number in self._picked if self._has_peak(number)]
        try:
            self._refresh_plot()
            self._refresh_table()
            self._refresh_background()
        except (PeaksError, PlotlibError) as exc:               # 这个样品算不出来：说明原因，别的样品和设置照样能用
            self.canvas.show_scene(None)
            self.table.set_rows([text('table.number')], [], [])
            self._quality.set_full_text('')
            self._note.setText(str(exc))
            self._note.show()
        self._refresh_actions()
        self.status.set_summary(text('status.summary', place=document.samples.index(sample) + 1, total=len(document.samples)))
        if others:
            self._restart_overview()
        else:
            self.overview.set_current(sample)

    def _refresh_background(self) -> None:
        document, sample = self._document, self._sample
        assert document is not None and sample is not None
        state = document.state(sample) if document.problem(sample) is None else SampleState()
        if document.settings.mode != 'fit' or state.background is None:
            self.panel.set_background({}, frozenset(), {})
        else:
            errors = state.quality.background_errors if state.quality is not None else {}
            self.panel.set_background(dict(state.background.values), state.background.fixed, errors)

    def _refresh_actions(self) -> None:
        document, sample = self._document, self._sample
        ready = document is not None and sample is not None and document.problem(sample) is None
        peaks = bool(ready and document is not None and sample is not None and document.state(sample).peaks)
        idle = self._thread is None
        several = document is not None and len(document.samples) > 1
        enabled = {'output': ready and idle, 'undo': document is not None and document.can_undo and idle,
                   'redo': document is not None and document.can_redo and idle, 'delete': bool(self._picked),
                   'reset': ready, 'fit': peaks and idle, 'fit_all': document is not None and idle,
                   'fit_more': peaks and idle, 'stop': not idle, 'copy_to_all': peaks and several and idle,
                   'match': peaks and several and idle, 'show_all': ready, 'previous': several, 'next': several}
        if document is not None and sample is not None:
            place = document.samples.index(sample)
            enabled['previous'], enabled['next'] = place > 0, place < len(document.samples) - 1
        for name, on in enabled.items():
            self._actions[name].setEnabled(bool(on))
        self._actions['stop'].setVisible(not idle)
        self._previous.setEnabled(bool(enabled['previous']))
        self._next.setEnabled(bool(enabled['next']))
        self._all.setEnabled(bool(ready))
        self._samples.setEnabled(document is not None)
        self.panel.setEnabled(document is not None and idle)
        self._defaults.setEnabled(document is not None and idle)
        self._reset_sample.setEnabled(bool(ready))
        self.canvas.range_enabled = idle
        for button in self._modes.values():         # 设置和模式管着全部样品，拟合时不能动；单个样品的峰照样能改
            button.setEnabled(document is not None and idle)

    def _refresh_plot(self) -> None:
        document, sample = self._document, self._sample
        if document is None or sample is None:
            return
        problem = document.problem(sample)
        if problem is not None:
            self.canvas.show_scene(None)
            self._note.setText(str(problem))
            self._note.show()
            self._quality.set_full_text('')
            return
        curve, state = document.curve(sample), document.state(sample)
        notes = []
        if curve.skipped:
            notes.append(text('window.skipped', count=curve.skipped))
        if curve.x.size < _FEW_POINTS and state.peaks:
            notes.append(text('window.few_points', count=curve.x.size))
        failure = self._failures.get(sample)
        if failure is not None and failure[0] is state:
            notes.append(text('status.fit_failed', error=failure[1]))
        self._note.setText('　'.join(notes))
        self._note.setVisible(bool(notes))
        self.canvas.show_scene(self._scene(document, sample), self._picked[0] if self._picked else None)
        self._quality.set_full_text(self._quality_text(document, state))

    @staticmethod
    def _quality_text(document: Document, state: SampleState) -> str:
        if document.settings.mode != 'fit' or not state.peaks:
            return ''
        if state.quality is None:
            return text('quality.outdated' if state.fitted else 'quality.start')
        words = text('quality.fitted', r=f'{state.quality.r_squared:.5f}', rmse=number_text(state.quality.rmse, 3))
        if state.quality.background_bounded:
            words = f'{words} · {text("quality.background_edge")}'
        return words if state.quality.converged else f'{words} · {text("quality.not_converged")}'

    def _scene(self, document: Document, sample: int) -> Scene:
        """当前样品要画的全部内容。"""
        settings, curve, state = document.settings, document.curve(sample), document.state(sample)
        if settings.mode == 'fit':
            marks, extra = self._fit_scene(document, sample)
        else:
            marks, extra = self._measure_scene(document, sample)
        maybe = tuple((item.x, float(curve.y[curve.nearest(item.x)]), item.down) for item in document.maybe(sample))
        editing = settings.baseline == 'anchors' and self.panel.anchor_button.isChecked()
        x_title = text('settings.index') if settings.x == 'index' else document.title(settings.x)
        # 分析结果始终基于裁后的曲线。全域只用于画底图和限制拖动，不参与拟合。
        full = curve
        if settings.span != (None, None):
            try:
                full = document.whole(sample)
            except PeaksError:
                # 只有所选段单调时，保留可分析的段，仍可通过输入框调整。
                pass
        return Scene(curve.x, curve.y, settings.log_x, settings.log_y, x_title, document.title(settings.y), marks, maybe,
                     full=(full.x, full.y), span=settings.span,
                     anchors=document.anchors(sample) if editing else None,
                     settled=state.quality is not None, **extra)

    def _measure_scene(self, document: Document, sample: int) -> tuple[tuple[PeakMark, ...], dict]:
        curve, state, found = document.curve(sample), document.state(sample), document.measured(sample)
        floor = results.measured_floor(document, sample)
        marks, areas = [], []
        for peak in state.peaks:
            index = curve.nearest(peak.x)
            own = found.get(peak.number)
            marks.append(PeakMark(peak.number, float(curve.x[index]), float(curve.y[index]), peak.down,
                                  peak.source == 'manual', None if own is None else (own.left, own.right)))
            if own is not None:
                part = (curve.x >= own.left) & (curve.x <= own.right)
                line = floor[part] if document.settings.measure_baseline != 'feet' else self._own_line(curve, own, part)
                areas.append((peak.number, curve.x[part], line, curve.y[part]))
        shown = np.isfinite(floor)
        if document.settings.log_y:
            shown &= floor > 0
            areas = [(number, x, np.maximum(lower, curve.y.min() / 1e3), upper) for number, x, lower, upper in areas]
        line = (curve.x, np.where(shown, floor, np.nan)) if document.settings.measure_baseline != 'zero' else None
        return tuple(marks), {'areas': tuple(areas), 'floor': line}

    @staticmethod
    def _own_line(curve: analysis.Curve, own: analysis.Measured, part: np.ndarray) -> np.ndarray:
        """一个峰自己的两脚连线，对数纵轴上也是直线。"""
        line = np.interp(curve.u[part], [curve.to_u(own.left), curve.to_u(own.right)], curve.display(np.array(own.base)))
        return 10 ** line if curve.log_y else line

    def _fit_scene(self, document: Document, sample: int) -> tuple[tuple[PeakMark, ...], dict]:
        settings, curve, state = document.settings, document.curve(sample), document.state(sample)
        base = document.base(sample, state)
        view = self.canvas.view or (float(curve.x[0]), float(curve.x[-1]))
        low, high = (curve.to_u(value) for value in view)
        smooth = np.unique([*(curve.to_x(float(u)) for u in np.linspace(curve.u[0], curve.u[-1], _SMOOTH)),
                            *(curve.to_x(float(u)) for u in np.linspace(low, high, _SMOOTH))])
        floor, parts, total = analysis.model_curves(curve, state, base, smooth)
        _, _, there = analysis.model_curves(curve, state, base)
        residual, title = curve.y - there, text('canvas.residual')
        if settings.weights == 'relative':
            residual, title = 100 * residual / np.where(curve.y == 0, np.nan, np.abs(curve.y)), text('canvas.residual_percent')
        marks = []
        for peak in state.peaks:
            if peak.model is None:
                continue
            under = 0.0 if settings.log_y else float(np.interp(curve.to_u(peak.x), [curve.to_u(x) for x in smooth], floor))
            height, half = peak.model.values['height'], peak_features(peak.model)['width'] / 2
            sides = self._half_places(curve, peak.model, half)
            marks.append(PeakMark(peak.number, peak.x, under + height, peak.down, peak.source == 'manual',
                                  handles=(*sides, under + height / 2)))
        shown = np.where(floor > 0, floor, np.nan) if settings.log_y else floor
        line = None if base is None and state.background is None else (smooth, shown)
        has = bool(state.peaks)
        return tuple(marks), {'floor': line, 'smooth': smooth if has else None, 'parts': tuple(parts.items()),
                              'part_floor': floor, 'total': total if has else None, 'residual': residual if has else None,
                              'residual_title': title}

    @staticmethod
    def _half_places(curve: analysis.Curve, model, half: float) -> tuple[float, float]:
        """半高处的左右两点；不对称的峰两边不一样远。"""
        center, width = curve.to_u(model.values['position']), 2 * half
        u = np.linspace(center - 1.5 * width, center + 1.5 * width, 601)
        above = np.flatnonzero(np.abs(peak_curve([curve.to_x(float(value)) for value in u], model, log_x=curve.log_x))
                               >= abs(model.values['height']) / 2)
        left, right = (u[above[0]], u[above[-1]]) if above.size else (center - half, center + half)
        return curve.to_x(float(left)), curve.to_x(float(right))

    def _refresh_table(self) -> None:
        document, sample = self._document, self._sample
        assert document is not None and sample is not None
        if document.problem(sample) is not None:
            self.table.set_rows([text('table.number')], [], [])
            return
        fitting = document.settings.mode == 'fit'
        state, values = document.state(sample), document.values(sample)
        found = {} if fitting else document.measured(sample)
        if fitting:
            used = {name for own in values.values() for name in own}
            columns = [name for name in (*_FIT_COLUMNS, *_SHAPE_COLUMNS, *_EXTRA_COLUMNS) if name in used or name in _FIT_COLUMNS]
            titles = [text('table.number'), text('table.shape'), *(self._value_title(document, name) for name in columns)]
        else:
            columns = list(analysis.MEASURES)
            titles = [text('table.number'), text('table.source'), *(self._value_title(document, name) for name in columns)]
        rows = []
        for peak in state.peaks:
            own = values.get(peak.number, {})
            number = Cell(peak.number, key='number')
            if not fitting:
                source = text(f'source.{peak.source}') + (text('source.span') if peak.span else '')
                rows.append([number, Cell(label=source),
                             *(Cell(own.get(name, math.nan), key='position' if name == 'position' else None,
                                    note=self._measure_note(found[peak.number] if peak.number in found else None, name))
                               for name in columns)])
                continue
            assert peak.model is not None
            errors = document.errors(sample).get(peak.number, {})
            bounded = {name for owner, name in state.quality.bounded if owner == peak.number} if state.quality is not None else set()
            rows.append([number, Cell(label=text(f'shape.{peak.model.shape}')), *(
                Cell(None) if name not in own else Cell(
                    own[name], error=errors.get(name, math.nan) if name not in peak.model.fixed else math.nan,
                    key=name if name in peak.model.values else None, fixed=name in peak.model.fixed, wrong=name in bounded,
                    note=text('table.bounded') if name in bounded else '')
                for name in columns)])
        self.table.set_rows(titles, rows, self._picked)

    @staticmethod
    def _measure_note(own: analysis.Measured | None, name: str) -> str:
        """测量结果的提示：宽度为什么量不出，骑在别的峰上时面积归谁。"""
        if own is None:
            return ''
        if name == 'width' and not math.isfinite(own.width):
            return text('table.no_width')
        return text('table.riding', number=own.riding) if own.riding is not None and name == 'area' else ''

    @staticmethod
    def _value_title(document: Document, name: str) -> str:
        """表头：量的名字，宽度和面积在对数横轴上注明按数量级计。"""
        words = text(f'value.{name}')
        if document.settings.log_x and name in ('width', 'area'):
            return f'{words} ({text("value.decades")})'
        return f'{words} (s)' if name == 'tau' and document.time_unit[1] == 's' else words

    # ── 全部样品 ──
    def _restart_overview(self) -> None:
        """重算全部样品表；没有显示时不算，数据多时分批算，界面不卡住。"""
        self._overview_timer.stop()
        document = self._document
        if document is None or self._tables.currentWidget() is not self.overview:
            return
        fitting = document.settings.mode == 'fit'
        names = ([*_FIT_COLUMNS, *_SHAPE_COLUMNS, *_EXTRA_COLUMNS] if fitting else list(analysis.MEASURES))
        self.overview.set_quantities([(self._value_title(document, name), name) for name in names
                                      if document.settings.log_x or name not in (*_EXTRA_COLUMNS, 'alpha', 'beta')])
        self._overview_queue, self._overview_rows = list(document.samples), {}
        self._fill_overview()

    def _fill_overview(self) -> None:
        document = self._document
        if document is None:
            return
        stop = time.perf_counter() + 0.05
        while self._overview_queue and time.perf_counter() < stop:
            sample = self._overview_queue.pop(0)
            self._overview_rows[sample] = self._overview_row(document, sample)
        if self._overview_queue:
            self._overview_timer.start()
            self.overview.set_summary(text('overview.counting', done=len(self._overview_rows), total=len(document.samples)))
            return
        self._overview_timer.stop()
        rows = [self._overview_rows[sample] for sample in document.samples]
        self.overview.set_rows(rows, self._sample, fitting=document.settings.mode == 'fit')
        self.overview.set_summary(text('overview.summary', samples=len(rows), peaks=sum(row.count or 0 for row in rows)))

    def _overview_row(self, document: Document, sample: int) -> OverviewRow:
        name = document.sample_name(sample)
        problem = document.problem(sample)
        if problem is not None:
            return OverviewRow(sample, name, issue=str(problem))
        state, quantity = document.state(sample), self.overview.quantity.currentData()
        failure = self._failures.get(sample)
        issue = failure[1] if failure is not None and failure[0] is state else ''
        try:
            values = document.values(sample)
        except (PeaksError, PlotlibError) as exc:
            return OverviewRow(sample, name, issue=str(exc))
        quality = f'{state.quality.r_squared:.5f}' if state.quality is not None else ''
        poor = state.quality is not None and (state.quality.r_squared < _POOR or not state.quality.converged)
        return OverviewRow(sample, name, len(state.peaks), quality, poor,
                           {number: own.get(quantity, math.nan) for number, own in values.items()}, issue)


def _file_name(name: str) -> str:
    """去掉文件名里不能用的字符。"""
    return ''.join('_' if letter in '<>:"/\\|?*' or ord(letter) < 32 else letter for letter in name).strip(' .') or 'peaks'
