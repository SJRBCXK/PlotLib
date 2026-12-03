"""显示工作台的状态消息、忙碌提示与错误详情。

状态栏显示摘要并保留同一次错误的完整详情。详情窗口支持查看和复制原始文本。
"""

import re

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont, QSyntaxHighlighter, QTextCharFormat, QTextDocument
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QPlainTextEdit,
    QPushButton,
    QStatusBar,
    QVBoxLayout,
    QWidget,
)

from plotlib_gui.i18n import ui_text
from plotlib_gui.theme.qt_theme import ElidedLabel, make_dialog_footer, make_label, plain_tooltip


# Status bar

class StatusStrip(QStatusBar):
    """显示当前操作的结果、忙碌状态和数据集摘要。"""

    error_details_requested = Signal(str)

    def __init__(self):
        super().__init__()
        self.setObjectName("statusStrip")
        self.setSizeGripEnabled(False)
        self.setMinimumHeight(40)
        self.setContentsMargins(24, 0, 24, 0)

        self._message = ElidedLabel()
        self._message.setProperty("role", "status")
        self.addWidget(self._message, 1)

        self._error_text = ""
        self._details = QPushButton(ui_text("status.details"))
        self._details.setObjectName("errorDetailsButton")
        self._details.setProperty("variant", "neutral")
        self._details.clicked.connect(self._show_details)
        self.addWidget(self._details)

        self._busy = make_label(ui_text("status.plotting"), "status")
        self._busy.setObjectName("busyIndicator")
        self.addPermanentWidget(self._busy)

        self._divider = QFrame()
        self._divider.setObjectName("statusDivider")
        self._divider.setFixedSize(1, 16)
        self.addPermanentWidget(self._divider)

        self._summary = make_label("", "status")
        self._summary.setObjectName("statusSummary")
        self._summary.setTextFormat(Qt.TextFormat.PlainText)
        self._summary.setMaximumWidth(300)
        self.addPermanentWidget(self._summary)

        self.set_busy(False)
        self.show_message(ui_text("status.ready"))
        self.set_summary(ui_text("status.no_dataset"))

    def show_message(self, text: str, level: str = "info", details: str = ""):
        """显示摘要，并保存当前错误可供重复打开的详情。

        Parameters
        ----------
        text : str
            显示在状态栏中的操作摘要。
        level : {'info', 'success', 'error'}, default: 'info'
            决定摘要的文案和视觉状态。错误级别可打开详情。
        details : str, optional
            错误详情正文。省略时使用摘要作为详情。
        """
        key = {"info": None, "success": "status.success", "error": "status.error"}[level]
        if self.property("level") != level:
            for widget in (self, self._message):
                widget.setProperty("level", level)
                style = widget.style()
                style.unpolish(widget)
                style.polish(widget)
                widget.update()
        self._message.set_full_text(ui_text(key, message=text) if text and key else text)
        self._error_text = (details or text) if level == "error" else ""
        self._details.setVisible(bool(self._error_text))
        self._refresh_divider()

    def _show_details(self):
        if self._error_text:
            self.error_details_requested.emit(self._error_text)

    def set_busy(self, busy: bool):
        """切换执行操作期间的忙碌提示。"""
        self._busy.setVisible(busy)
        self._refresh_divider()

    def set_summary(self, text: str):
        """更新右侧摘要，并将完整文字保留在悬停提示中。"""
        self._summary.setText(text)
        self._summary.setToolTip(plain_tooltip(text))
        self._refresh_divider()

    def _refresh_divider(self):
        separated = bool(self._error_text) or not self._busy.isHidden()
        self._divider.setVisible(bool(self._summary.text()) and separated)


# Error details

_TRACE_FRAME = re.compile(r'^\s*File ".+", line \d+\b')
_TRACE_MARKERS = re.compile(r'^\s*[~^][\s~^]*$')
_EXCEPTION_LINE = re.compile(r'^[\w.]*?(?:Error|Exception|Warning|Exit)(?::|$)')


class _TracebackHighlighter(QSyntaxHighlighter):
    """给调用栈着色，保留正文、空白和行首位置。"""

    def __init__(self, document: QTextDocument):
        super().__init__(document)
        self._muted = QTextCharFormat()
        self._muted.setForeground(QColor("#64748b"))
        self._header = QTextCharFormat(self._muted)
        self._header.setFontWeight(QFont.Weight.DemiBold)
        self._error = QTextCharFormat()
        self._error.setForeground(QColor("#9f2d20"))
        self._exception = QTextCharFormat(self._error)
        self._exception.setFontWeight(QFont.Weight.DemiBold)

    def highlightBlock(self, text: str):
        if text == "Traceback (most recent call last):":
            self.setFormat(0, len(text), self._header)
        elif _TRACE_FRAME.match(text):
            self.setFormat(0, len(text), self._muted)
        elif _TRACE_MARKERS.fullmatch(text):
            for run in re.finditer(r"~+|\^+", text):
                color = self._muted if run[0].startswith("~") else self._error
                self.setFormat(run.start(), len(run[0]), color)
        elif _EXCEPTION_LINE.match(text):
            self.setFormat(0, len(text), self._exception)


class ErrorDialog(QDialog):
    """按纯文本显示可供复制的错误详情。"""
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(ui_text("error.title"))
        self.setProperty("role", "formDialog")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(720, 440)
        self.setMinimumSize(480, 416)
        self._full_text = ""

        self._summary_card = QFrame()
        self._summary_card.setObjectName("errorSummaryCard")
        summary_layout = QVBoxLayout(self._summary_card)
        summary_layout.setContentsMargins(14, 10, 14, 10)
        summary_layout.setSpacing(4)
        summary_layout.addWidget(make_label(ui_text("error.summary_label"), "label"))
        self._summary = make_label("", "body")
        self._summary.setObjectName("errorSummaryText")
        self._summary.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self._summary.setWordWrap(True)
        self._summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        summary_layout.addWidget(self._summary)

        self._text = QPlainTextEdit()
        self._text.setObjectName("errorDetailsText")
        self._text.setAccessibleName(ui_text("error.message"))
        self._text.setReadOnly(True)
        self._text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self._text.document().setDocumentMargin(12)
        self._highlighter = _TracebackHighlighter(self._text.document())

        self._copy = QPushButton(ui_text("error.copy"))
        self._copy.setProperty("variant", "neutral")
        self._copy.clicked.connect(self._copy_text)
        self._copy.setEnabled(False)
        close = QPushButton(ui_text("common.close"))
        close.setProperty("variant", "primary")
        close.setDefault(True)
        close.clicked.connect(self.reject)
        footer, buttons = make_dialog_footer()
        buttons.addStretch()
        buttons.addWidget(self._copy)
        buttons.addWidget(close)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(16)
        layout.addWidget(make_label(ui_text("error.title"), "heading"))
        layout.addWidget(self._summary_card)
        details = QVBoxLayout()
        details.setSpacing(8)
        details.addWidget(make_label(ui_text("error.details_heading"), "label"))
        details.addWidget(self._text, 1)
        layout.addLayout(details, 1)
        layout.addWidget(footer)
        close.setFocus()

    def set_text(self, text: str):
        """替换详情文字，并根据内容更新复制按钮状态。"""
        self._full_text = text
        summary = text.lstrip().partition("\n\n")[0].rstrip()
        preview = summary if len(summary) <= 160 else summary[:160].rstrip() + "…"
        self._summary.setText(preview)
        self._summary.setToolTip(plain_tooltip(summary))
        self._summary_card.setVisible(bool(summary))
        self._text.setPlainText(text)
        self._copy.setText(ui_text("error.copy"))
        self._copy.setEnabled(bool(text))

    def _copy_text(self):
        QApplication.clipboard().setText(self._full_text)
        self._copy.setText(ui_text("error.copied"))
