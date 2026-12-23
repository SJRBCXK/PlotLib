"""目录与数值选择列表共用的编号徽标和行绘制。"""

from collections.abc import Iterable
from dataclasses import dataclass

from PySide6.QtCore import QModelIndex, QPersistentModelIndex, QRect, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontMetrics, QPainter
from PySide6.QtWidgets import QApplication, QStyle, QStyledItemDelegate, QStyleOptionViewItem

BADGE_LABEL_ROLE = Qt.ItemDataRole.UserRole.value + 20
_BADGE_HEIGHT = 18
_MIN_BADGE_WIDTH = 28
_INSET = 8


@dataclass(frozen=True)
class BadgeLabel:
    """编号和正文分开绘制，合并文本用于提示和无障碍访问。可为空编号预留徽标宽度，以对齐同行列表正文。"""

    number: str
    name: str
    reserve_badge_space: bool = False
    tooltip: str | None = None  # 有补充语义时保留完整提示，正文仍用于绘制。

    @property
    def text(self) -> str:
        if not self.number:
            return self.name
        return f"{self.number} · {self.name}" if self.name else self.number


def _badge_font() -> QFont:
    font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
    font.setPixelSize(11)
    font.setWeight(QFont.Weight.DemiBold)
    return font


def number_badge_width(numbers: Iterable[str]) -> int:
    """按最长编号计算徽标宽度，适合单个编号或一组对齐的列表。"""
    metrics = QFontMetrics(_badge_font())
    widest = max((metrics.horizontalAdvance(number) for number in numbers), default=0)
    return max(_MIN_BADGE_WIDTH, widest + _INSET)


def draw_number_badge(painter: QPainter, row: QRect, number: str, selected: bool, *, width: int = _MIN_BADGE_WIDTH) -> QRect:
    """绘制直角编号徽标，返回正文起点所需的徽标区域。"""
    badge = QRect(row.x(), row.y() + (row.height() - _BADGE_HEIGHT) // 2, width, _BADGE_HEIGHT)
    painter.save()
    painter.fillRect(badge, QColor(255, 255, 255, 42) if selected else QColor("#e9eff6"))
    painter.setFont(_badge_font())
    painter.setPen(QColor("#ffffff" if selected else "#1e40af"))
    label = badge.adjusted(2, 0, -2, 0)
    text = painter.fontMetrics().elidedText(number, Qt.TextElideMode.ElideLeft, label.width())
    painter.drawText(label, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, text)
    painter.restore()
    return badge


class BadgeRowDelegate(QStyledItemDelegate):
    """沿用列表原有选中态与检查框，单独布局编号与名称。"""

    def __init__(self, parent):
        super().__init__(parent)
        self.badge_width = _MIN_BADGE_WIDTH

    def fit_badges(self, items: Iterable[BadgeLabel]) -> None:
        self.badge_width = number_badge_width(item.number for item in items)

    def check_rect(self, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex) -> QRect:
        item = QStyleOptionViewItem(option)
        self.initStyleOption(item, index)
        style = item.widget.style() if item.widget is not None else QApplication.style()
        return style.subElementRect(QStyle.SubElement.SE_ItemViewItemCheckIndicator, item, item.widget)

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex) -> QSize:
        size = super().sizeHint(option, index)
        size.setHeight(max(28, size.height()))
        return size

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex) -> None:
        label = index.data(BADGE_LABEL_ROLE)
        if not isinstance(label, BadgeLabel):
            super().paint(painter, option, index)
            return
        item = QStyleOptionViewItem(option)
        self.initStyleOption(item, index)
        style = item.widget.style() if item.widget is not None else QApplication.style()
        selected = bool(item.state & QStyle.StateFlag.State_Selected)
        indicator = style.subElementRect(QStyle.SubElement.SE_ItemViewItemCheckIndicator, item, item.widget)
        item.text = ""
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, item, painter, item.widget)

        painter.save()
        painter.setClipRect(item.rect, Qt.ClipOperation.IntersectClip)
        content = item.rect.adjusted(_INSET, 0, -_INSET, 0)
        if indicator.isValid():
            content.setLeft(indicator.right() + 1 + _INSET)
            if selected and item.checkState == Qt.CheckState.Checked:
                painter.setPen(QColor("#dbeafe"))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRect(indicator.adjusted(0, 0, -1, -1))
        if label.number:
            draw_number_badge(painter, content, label.number, selected, width=self.badge_width)
        if label.number or label.reserve_badge_space:
            content.setLeft(content.left() + self.badge_width + _INSET)
        body_font = QApplication.font()
        body_font.setPixelSize(13)
        painter.setFont(body_font)
        painter.setPen(QColor("#ffffff" if selected else "#0f172a"))
        text = painter.fontMetrics().elidedText(label.name, Qt.TextElideMode.ElideRight, max(0, content.width()))
        painter.drawText(content, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)
        painter.restore()
