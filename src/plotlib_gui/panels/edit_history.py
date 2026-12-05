"""批次与单图编辑窗共用的历史操作。"""

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QDialog, QHBoxLayout, QPushButton, QWidget

from plotlib_gui.i18n import ui_text
from plotlib_gui.view_types import BatchEditTargetValues, FigureEditTargetValues


class EditHistory(QWidget):
    """按当前编辑对象显示撤销和恢复按钮。"""

    def __init__(self, restore_key: str):
        super().__init__()
        self.undo = QPushButton(ui_text("edit.undo"))
        self.restore = QPushButton(ui_text(restore_key))
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        for button in (self.undo, self.restore):
            button.setProperty("variant", "neutral")
            button.setAutoDefault(False)
            layout.addWidget(button)
        self.setEnabled(False)


class EditDialog[T: BatchEditTargetValues | FigureEditTargetValues](QDialog):
    """将应用、撤销和恢复请求交给接线层。

    历史动作携带最近一次回填的目标和批次版本，实际队列由会话管理。
    """

    # 使用 object 保留表单中的整数图键、元组及嵌套值。
    apply_requested = Signal(object)
    undo_requested = Signal(object)
    restore_requested = Signal(object)

    def __init__(self, parent: QWidget | None, *, restore_key: str):
        super().__init__(parent)
        self._edit_target: T | None = None
        self._history = EditHistory(restore_key)
        self._history.hide()
        self._history.undo.clicked.connect(self._undo)
        self._history.restore.clicked.connect(self._restore)

    def _set_edit_target(self, target: T, can_undo: bool):
        self._edit_target = target
        self._history.setEnabled(can_undo)
        self._history.show()

    def _undo(self):
        if self._edit_target is not None:
            self.undo_requested.emit(self._edit_target.copy())

    def _restore(self):
        if self._edit_target is not None:
            self.restore_requested.emit(self._edit_target.copy())
