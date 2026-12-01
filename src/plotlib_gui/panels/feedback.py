"""显示工作台的状态消息、忙碌提示与错误详情。

状态栏显示摘要并保留同一次错误的完整详情。详情窗口支持查看和复制原始文本。
"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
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
        self.set_busy(False)

        self._summary = make_label("", "status")
        self._summary.setTextFormat(Qt.TextFormat.PlainText)
        self._summary.setMaximumWidth(300)
        self.addPermanentWidget(self._summary)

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
        if self._message.property("level") != level:
            self._message.setProperty("level", level)
            style = self._message.style()
            style.unpolish(self._message)
            style.polish(self._message)
            self._message.update()
        self._message.set_full_text(ui_text(key, message=text) if text and key else text)
        self._error_text = (details or text) if level == "error" else ""
        self._details.setVisible(bool(self._error_text))

    def _show_details(self):
        if self._error_text:
            self.error_details_requested.emit(self._error_text)

    def set_busy(self, busy: bool):
        """切换执行操作期间的忙碌提示。"""
        self._busy.setVisible(busy)

    def set_summary(self, text: str):
        """更新右侧摘要，并将完整文字保留在悬停提示中。"""
        self._summary.setText(text)
        self._summary.setToolTip(plain_tooltip(text))


# Error details

class ErrorDialog(QDialog):
    """按纯文本显示可供复制的错误详情。"""
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(ui_text("error.title"))
        self.setProperty("role", "formDialog")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(640, 360)
        self.setMinimumSize(440, 260)
        self._full_text = ""

        self._text = QPlainTextEdit()
        self._text.setObjectName("errorDetailsText")
        self._text.setAccessibleName(ui_text("error.message"))
        self._text.setReadOnly(True)
        self._text.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)

        self._copy = QPushButton(ui_text("error.copy"))
        self._copy.setProperty("variant", "neutral")
        self._copy.clicked.connect(self._copy_text)
        self._copy.setEnabled(False)
        close = QPushButton(ui_text("common.close"))
        close.setProperty("variant", "primary")
        close.clicked.connect(self.reject)
        footer, buttons = make_dialog_footer()
        buttons.addStretch()
        buttons.addWidget(self._copy)
        buttons.addWidget(close)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(16)
        layout.addWidget(make_label(ui_text("error.title"), "heading"))
        layout.addWidget(self._text, 1)
        layout.addWidget(footer)

    def set_text(self, text: str):
        """替换详情文字，并根据内容更新复制按钮状态。"""
        self._full_text = text
        self._text.setPlainText(text)
        self._copy.setText(ui_text("error.copy"))
        self._copy.setEnabled(bool(text))

    def _copy_text(self):
        QApplication.clipboard().setText(self._full_text)
        self._copy.setText(ui_text("error.copied"))
