"""计算窗口的分行公式输入区。"""

from math import ceil
from unicodedata import normalize

from PySide6.QtCore import QEvent, QMimeData, QPoint, QPointF, QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor, QEnterEvent, QFocusEvent, QHelpEvent, QKeyEvent, QMouseEvent, QResizeEvent, QSyntaxHighlighter,
    QTextCharFormat, QTextCursor, QTextDocument, QTextFormat,
)
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QLayout, QScrollArea, QSizePolicy, QTextEdit, QToolButton, QToolTip, QVBoxLayout, QWidget,
)

from plotlib_gui.i18n import ui_text
from plotlib_gui.panels.formula_constants import constant_at, constant_references
from plotlib_gui.theme.qt_theme import make_label, plain_tooltip
from plotlib_gui.view_types import FormulaDiagnosticValues, FormulaRows

_MAX_ROWS = 32
_GAP = 7
_INSET = 8


def _polish_state(widget: QWidget, name: str, active: bool):
    if widget.property(name) != active:
        widget.setProperty(name, active)
        widget.style().unpolish(widget)
        widget.style().polish(widget)
        widget.update()


class _ConstantPrefixHighlighter(QSyntaxHighlighter):
    """弱化有效常数引用的命名空间前缀，只改变文档布局格式。"""

    def __init__(self, document: QTextDocument):
        super().__init__(document)
        self.enabled = True

    def highlightBlock(self, text: str):
        document = self.document()
        if not self.enabled or document is None:
            return
        font = document.defaultFont()
        formatting = QTextCharFormat()
        formatting.setForeground(QColor("#94a3b8"))
        if font.pixelSize() > 0:
            formatting.setProperty(QTextFormat.Property.FontPixelSize, max(1, round(font.pixelSize() * 0.76)))
        elif font.pointSizeF() > 0:
            formatting.setFontPointSize(font.pointSizeF() * 0.76)
        for match in constant_references(text):
            # QSyntaxHighlighter 的范围是块内 UTF-16 单元，正则匹配使用 Python 字符位置。
            start = len(text[:match.start()].encode("utf-16-le")) // 2
            length = len(text[match.start():match.start(1)].encode("utf-16-le")) // 2
            self.setFormat(start, length, formatting)


class _FormulaInput(QTextEdit):
    """提供行内字符诊断。变量保持单行，表达式按可用宽度软折行。"""

    engaged = Signal()
    released = Signal()
    to_expression = Signal()
    new_row = Signal()
    empty_backspace = Signal()
    adjacent = Signal(int)
    move_row = Signal(int)
    height_changed = Signal()

    def __init__(self, *, expression: bool):
        super().__init__()
        self._expression = expression
        self._constant_highlighter: _ConstantPrefixHighlighter | None = None
        self._hint = ""
        self.setObjectName("formulaInput")
        self.setAcceptRichText(False)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setTabChangesFocus(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setLineWrapMode(QTextEdit.LineWrapMode.WidgetWidth if expression else QTextEdit.LineWrapMode.NoWrap)
        self.setSizePolicy(QSizePolicy.Policy.Ignored if expression else QSizePolicy.Policy.Fixed,
                           QSizePolicy.Policy.Fixed)
        self.document().setDocumentMargin(0)
        document_layout = self.document().documentLayout()
        document_layout.documentSizeChanged.connect(self._fit_height)
        self.setFixedHeight(22)
        if self._expression:
            self._constant_highlighter = _ConstantPrefixHighlighter(self.document())

    def _refresh_constant_markers(self):
        highlighter = getattr(self, "_constant_highlighter", None)
        if highlighter is not None:
            # 重新排版是视觉变化，不能使接线层把既有预览当作草稿被编辑而作废。
            with QSignalBlocker(self):
                highlighter.rehighlight()

    def changeEvent(self, event: QEvent):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._refresh_constant_markers()

    def _fit_height(self):
        height = self.document().size().height() if self._expression else self.fontMetrics().lineSpacing()
        height = max(22, ceil(height) + 5)
        if height != self.minimumHeight():
            self.setFixedHeight(height)
            self.height_changed.emit()

    def focusInEvent(self, event: QFocusEvent):
        super().focusInEvent(event)
        self.engaged.emit()

    def focusOutEvent(self, event: QFocusEvent):
        super().focusOutEvent(event)
        self.released.emit()

    def focusNextPrevChild(self, next: bool) -> bool:
        if next and not self._expression:
            self.to_expression.emit()
            return True
        return super().focusNextPrevChild(next)

    def insertFromMimeData(self, source: QMimeData):
        if source.hasText():
            text = source.text()
            self.insertPlainText(text if self._expression else " ".join(text.splitlines()))

    def _constant_tooltip_at(self, point: QPoint) -> str:
        """用文档的实际字符命中位置查询当前常数，软折行及 UTF-16 偏移均由 Qt 布局处理。"""
        position = self.document().documentLayout().hitTest(
            QPointF(point.x() + self.horizontalScrollBar().value(), point.y() + self.verticalScrollBar().value()),
            Qt.HitTestAccuracy.ExactHit,
        )
        if position < 0:
            return ""
        text = self.toPlainText()
        index = len(text.encode("utf-16-le")[:position * 2].decode("utf-16-le", errors="ignore"))
        info = constant_at(text, index)
        return plain_tooltip(info.tooltip()) if info is not None else ""

    def viewportEvent(self, event: QEvent) -> bool:
        if self._expression and isinstance(event, QHelpEvent) and event.type() == QEvent.Type.ToolTip:
            tooltip = self._constant_tooltip_at(event.pos())
            if tooltip:
                QToolTip.showText(event.globalPos(), tooltip, self.viewport())
            else:
                QToolTip.hideText()
                event.ignore()
            return True
        return super().viewportEvent(event)

    def keyPressEvent(self, event: QKeyEvent):
        key, modifiers = event.key(), event.modifiers()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if modifiers == Qt.KeyboardModifier.ShiftModifier and self._expression:
                self.insertPlainText("\n")
            elif modifiers in (Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.KeypadModifier):
                self.new_row.emit()
            return
        if not self._expression and event.text() == "=":
            self.to_expression.emit()
            return
        if modifiers == Qt.KeyboardModifier.NoModifier and key == Qt.Key.Key_Backspace and not self.toPlainText():
            self.empty_backspace.emit()
            return
        if key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            delta = -1 if key == Qt.Key.Key_Up else 1
            if modifiers == Qt.KeyboardModifier.AltModifier:
                self.move_row.emit(delta)
                return
            if modifiers == Qt.KeyboardModifier.NoModifier:
                cursor = self.textCursor()
                direction = QTextCursor.MoveOperation.Up if delta < 0 else QTextCursor.MoveOperation.Down
                if not cursor.movePosition(direction):
                    self.adjacent.emit(delta)
                    return
        super().keyPressEvent(event)

    def set_diagnostic(self, diagnostic: FormulaDiagnosticValues | None):
        """内核给出 Python 字符偏移，Qt 光标位置使用 UTF-16 单元。"""
        selection: list[QTextEdit.ExtraSelection] = []
        if diagnostic is not None:
            text = self.toPlainText()
            first, last = diagnostic["start"], diagnostic["end"]
            if first is not None and last is not None and 0 <= first < last <= len(text):
                cursor = self.textCursor()
                cursor.setPosition(len(text[:first].encode("utf-16-le")) // 2)
                cursor.setPosition(len(text[:last].encode("utf-16-le")) // 2, QTextCursor.MoveMode.KeepAnchor)
                formatting = QTextCharFormat()
                formatting.setUnderlineStyle(QTextCharFormat.UnderlineStyle.WaveUnderline)
                formatting.setUnderlineColor(QColor("#9f2d20"))
                mark = QTextEdit.ExtraSelection()
                mark.cursor = cursor
                mark.format = formatting
                selection.append(mark)
        self.setExtraSelections(selection)
        hint = self._hint
        if diagnostic is not None and not self.toPlainText():
            hint = ui_text("compute.formula" if self._expression else "compute.formula_variable")
        self.setPlaceholderText(hint)
        self.setAccessibleDescription(diagnostic["message"] if diagnostic is not None else "")
        highlighter = self._constant_highlighter
        if highlighter is not None and highlighter.enabled != (diagnostic is None):
            highlighter.enabled = diagnostic is None
            self._refresh_constant_markers()
        _polish_state(self, "invalid", diagnostic is not None)

    def set_hint(self, text: str):
        self._hint = text
        self.setPlaceholderText(text)


class _FormulaRow(QFrame):
    """变量、等号和表达式共享一条焦点横线。"""

    def __init__(self):
        super().__init__()
        self.setObjectName("formulaRow")
        self.variable = _FormulaInput(expression=False)
        self.expression = _FormulaInput(expression=True)
        self.equal = make_label("=", "formulaEqual")
        self.equal.setFixedWidth(10)
        self.equal.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.equal.setFixedHeight(22)
        self.equal.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

        self.up = self._tool("↑", "common.move_up")
        self.down = self._tool("↓", "common.move_down")
        self.remove = self._tool("×", "compute.remove_formula_row")
        self.controls = QWidget()
        policy = self.controls.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self.controls.setSizePolicy(policy)
        actions = QHBoxLayout(self.controls)
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(0)
        for button in (self.up, self.down, self.remove):
            actions.addWidget(button)
        self.controls.hide()

        layout = QHBoxLayout(self)
        layout.setContentsMargins(_INSET, 1, _INSET, 1)
        layout.setSpacing(_GAP)
        layout.addWidget(self.variable, alignment=Qt.AlignmentFlag.AlignTop)
        layout.addWidget(self.equal, alignment=Qt.AlignmentFlag.AlignTop)
        layout.addWidget(self.expression, 1, Qt.AlignmentFlag.AlignTop)
        layout.addWidget(self.controls, alignment=Qt.AlignmentFlag.AlignTop)
        self.variable.height_changed.connect(self._fit_height)
        self.expression.height_changed.connect(self._fit_height)
        self._fit_height()

    def _fit_height(self):
        # 行布局上下各留一像素，末尾再留一像素绘制横线。
        self.setFixedHeight(max(self.variable.minimumHeight(), self.expression.minimumHeight()) + 3)

    @staticmethod
    def _tool(glyph: str, key: str) -> QToolButton:
        button = QToolButton()
        button.setObjectName("formulaRowAction")
        button.setText(glyph)
        button.setFixedSize(17, 22)
        button.setAccessibleName(ui_text(key))
        button.setToolTip(plain_tooltip(ui_text(key)))
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        return button

    def enterEvent(self, event: QEnterEvent):
        super().enterEvent(event)
        self.controls.show()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.controls.hide()

    def mousePressEvent(self, event: QMouseEvent):
        if event.button() == Qt.MouseButton.LeftButton:
            self.expression.setFocus()
        super().mousePressEvent(event)


class FormulaEditor(QFrame):
    """在固定表头下编辑有序的「变量名、表达式」对。

    行容器处理滚动和焦点反馈，`changed` 通知计算窗口重新检查原始输入。
    """

    changed = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("computeFormula")
        self.setMinimumHeight(105)
        self.rows: list[_FormulaRow] = []
        self._current: _FormulaRow | None = None
        self._tab_end: QWidget | None = None

        self._variable_heading = make_label(ui_text("compute.formula_variable"), "formulaHeading")
        formula_heading = make_label(ui_text("compute.formula"), "formulaHeading")
        self._header = QWidget()
        header = QHBoxLayout(self._header)
        header.setContentsMargins(_INSET, 3, _INSET, 3)
        header.setSpacing(_GAP)
        header.addWidget(self._variable_heading)
        equal_space = QLabel()
        equal_space.setFixedWidth(10)
        header.addWidget(equal_space)
        header.addWidget(formula_heading, 1)

        self._page = QWidget()
        self._page.setObjectName("formulaRowsPage")
        self._lines = QVBoxLayout(self._page)
        self._lines.setContentsMargins(0, 0, 0, 0)
        self._lines.setSpacing(0)
        self._lines.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        self._lines.addStretch(1)
        self._scroll = QScrollArea()
        self._scroll.setObjectName("formulaRowsScroll")
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.viewport().setObjectName("formulaRowsViewport")
        self._scroll.setWidgetResizable(True)
        self._scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setWidget(self._page)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._header)
        layout.addWidget(self._scroll, 1)
        self._add_row(0)
        self._refresh_rows()

    @property
    def active_index(self) -> int:
        return self.rows.index(self._current) if self._current in self.rows else 0

    @property
    def single(self) -> bool:
        """单行留空变量名时，按字符串公式提交。"""
        return len(self.rows) == 1 and not self.rows[0].variable.toPlainText().strip()

    @property
    def can_add(self) -> bool:
        return len(self.rows) < _MAX_ROWS

    def values(self) -> FormulaRows:
        """按编辑顺序取输入原文，视觉折行不会进入表达式。"""
        return [(row.variable.toPlainText(), row.expression.toPlainText()) for row in self.rows]

    def variables(self) -> list[str]:
        """供选择控件在草稿还未完全通过后端检查时列出候选变量。"""
        return [normalize("NFKC", row.variable.toPlainText().strip()) for row in self.rows]

    def set_rows(self, rows: FormulaRows):
        """回填有序的原文。空列表对应一个可编辑的空行。"""
        with QSignalBlocker(self):
            for row in self.rows:
                self._lines.removeWidget(row)
                row.hide()
                row.deleteLater()
            self.rows.clear()
            self._current = None
            for i, (variable, expression) in enumerate(rows or [("", "")]):
                row = self._add_row(i)
                row.variable.setPlainText(variable)
                row.expression.setPlainText(expression)
            self._refresh_rows()
        self.changed.emit()

    def set_tab_end(self, widget: QWidget):
        self._tab_end = widget
        self._refresh_rows()

    def focus_expression(self):
        self.rows[self.active_index].expression.setFocus()

    def insert(self, text: str, *, inside: bool = False):
        editor = self.rows[self.active_index].expression
        cursor = editor.textCursor()
        cursor.insertText(text)
        if inside:
            cursor.movePosition(QTextCursor.MoveOperation.PreviousCharacter)
        editor.setTextCursor(cursor)
        editor.setFocus()

    def set_diagnostic(self, diagnostic: FormulaDiagnosticValues | None):
        """将诊断交给对应行的输入框，输出栏的错误由窗口处理。"""
        for i, row in enumerate(self.rows, 1):
            current = diagnostic if diagnostic is not None and (diagnostic.get("row") or 1) == i else None
            field = current.get("field", "expression") if current is not None else None
            row.variable.set_diagnostic(current if field == "variable" else None)
            row.expression.set_diagnostic(current if field == "expression" else None)

    def add_after_current(self):
        self._insert_row(self.active_index + 1)

    def resizeEvent(self, event: QResizeEvent):
        super().resizeEvent(event)
        self._fit_variable_column()

    def showEvent(self, event):
        super().showEvent(event)
        self._fit_variable_column()

    def _add_row(self, index: int) -> _FormulaRow:
        row = _FormulaRow()
        row.variable.textChanged.connect(self._contents_changed)
        row.expression.textChanged.connect(self.changed)
        row.up.clicked.connect(lambda: self._move(row, -1))
        row.down.clicked.connect(lambda: self._move(row, 1))
        row.remove.clicked.connect(lambda: self._remove(row))
        row.variable.to_expression.connect(row.expression.setFocus)
        for editor, other in ((row.variable, "variable"), (row.expression, "expression")):
            editor.engaged.connect(lambda item=row: self._focus_row(item))
            editor.released.connect(self._defer_focus_update)
            editor.cursorPositionChanged.connect(lambda field=editor: self._reveal_caret(field))
            editor.new_row.connect(lambda: self._insert_row(self.rows.index(row) + 1))
            editor.empty_backspace.connect(lambda: self._remove(row, only_empty=True))
            editor.adjacent.connect(lambda delta, field=other: self._adjacent(row, delta, field))
            editor.move_row.connect(lambda delta, field=editor: self._move(row, delta, field))
        self.rows.insert(index, row)
        self._lines.insertWidget(index, row)
        return row

    def _insert_row(self, index: int):
        if not self.can_add:
            return
        row = self._add_row(index)
        self._refresh_rows()
        row.variable.setFocus()
        self.changed.emit()

    def _remove(self, row: _FormulaRow, *, only_empty: bool = False):
        if len(self.rows) <= 1 or (only_empty and (row.variable.toPlainText() or row.expression.toPlainText())):
            return
        index = self.rows.index(row)
        self.rows.pop(index)
        self._lines.removeWidget(row)
        row.hide()
        row.deleteLater()
        self._refresh_rows()
        self.rows[max(0, index - 1)].expression.setFocus()
        self.changed.emit()

    def _move(self, row: _FormulaRow, delta: int, field: _FormulaInput | None = None):
        index = self.rows.index(row)
        if not 0 <= index + delta < len(self.rows):
            return
        self.rows.insert(index + delta, self.rows.pop(index))
        self._lines.removeWidget(row)
        self._lines.insertWidget(index + delta, row)
        self._refresh_rows()
        (field or row.expression).setFocus()
        self._scroll.ensureWidgetVisible(row, 0, 2)
        self.changed.emit()

    def _adjacent(self, row: _FormulaRow, delta: int, field: str):
        index = self.rows.index(row) + delta
        if 0 <= index < len(self.rows):
            (self.rows[index].variable if field == "variable" else self.rows[index].expression).setFocus()

    def _refresh_rows(self):
        previous = None
        for i, row in enumerate(self.rows, 1):
            row.variable.setAccessibleName(ui_text("compute.formula_variable_row", row=i))
            row.expression.setAccessibleName(ui_text("compute.formula_expression_row", row=i))
            row.expression.set_hint("c1 / max(c1)" if len(self.rows) == 1 else "")
            row.up.setEnabled(i > 1)
            row.down.setEnabled(i < len(self.rows))
            row.remove.setEnabled(len(self.rows) > 1)
            if previous is not None:
                QWidget.setTabOrder(previous.expression, row.variable)
            QWidget.setTabOrder(row.variable, row.expression)
            previous = row
        if previous is not None and self._tab_end is not None:
            QWidget.setTabOrder(previous.expression, self._tab_end)
        self._fit_variable_column()
        self._update_focus()

    def _contents_changed(self):
        self._fit_variable_column()
        self.changed.emit()

    def _fit_variable_column(self):
        # 表头和每行使用同一个变量列宽，长变量达到上限后由字段自己横向滚动。
        metrics = self._variable_heading.fontMetrics()
        minimum = max(metrics.horizontalAdvance("000000"), self._variable_heading.sizeHint().width()) + 3
        widths = [row.variable.fontMetrics().horizontalAdvance(row.variable.toPlainText()) + 4 for row in self.rows]
        width = min(max([minimum, *widths]), max(minimum, int(self.width() * 0.32)))
        self._variable_heading.setFixedWidth(width)
        for row in self.rows:
            row.variable.setFixedWidth(width)

    def _focus_row(self, row: _FormulaRow):
        self._current = row
        self._update_focus()
        self._scroll.ensureWidgetVisible(row, 0, 2)

    def _defer_focus_update(self):
        QTimer.singleShot(0, self, self._update_focus)

    def _update_focus(self):
        editing = False
        for row in self.rows:
            current = row.variable.hasFocus() or row.expression.hasFocus()
            _polish_state(row, "editing", current)
            editing = editing or current
        _polish_state(self, "editing", editing)

    def _reveal_caret(self, field: _FormulaInput):
        if field.hasFocus():
            position = field.viewport().mapTo(self._page, field.cursorRect().center())
            self._scroll.ensureVisible(position.x(), position.y(), 0, 10)
