"""Editable grid shared by the Promotions-family pages (Trial Road, Match Maker).

``GridModel`` shows a matrix of values computed by the page; edits go through
``page_setter(row, column, value)`` which raises ``ValueError`` for invalid
input (shown inline by the page). Cells are tinted with ``tokens().changed``
for drafts and ``tokens().applied`` for values that differ from the disc.
"""
from dataclasses import dataclass

from PyQt6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PyQt6.QtGui import QBrush, QColor, QFont
from PyQt6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QHBoxLayout, QHeaderView, QLineEdit, QSpinBox,
                             QTableView, QWidget)

from koctool.qt import theme
from koctool.qt.widgets import HoverRowDelegate, enable_row_hover, fit_columns as fit_to_width, refit_columns


@dataclass(frozen=True)
class GridColumn:
    key: str
    label: str
    kind: str = 'text'          # 'label' | 'int' | 'text' | 'bool' | 'mask'
    editable: bool = False
    choices: tuple = ()         # ((value, text), ...)
    minimum: int | None = None
    maximum: int | None = None
    note: str = ''
    free_text: bool = False     # 'text' with suggestions (editable combo)
    width: int = 0
    bits: int = 8               # 'mask' editors


class GridModel(QAbstractTableModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.columns = ()
        self.values = []
        self.states = []
        self.row_labels = []
        self.tooltips = {}
        self.display = None          # (row, column, value) -> str
        self.setter = None           # (row, column, value) -> None (raises ValueError)
        self.on_error = None
        self.cell_editable = None    # optional (row, column) -> bool
        self.band = None             # optional row -> bool (alternate shading)

    # ------------------------------------------------------------------ data
    def reset(self, columns, values, states, row_labels=None, tooltips=None):
        self.beginResetModel()
        self.columns = tuple(columns)
        self.values = values
        self.states = states
        self.row_labels = row_labels or []
        self.tooltips = tooltips or {}
        self.endResetModel()

    def update(self, values, states, tooltips=None):
        """Same shape, new contents: keep selection and scroll position."""
        if len(values) != len(self.values):
            self.reset(self.columns, values, states, self.row_labels, tooltips)
            return
        self.values, self.states = values, states
        if tooltips is not None:
            self.tooltips = tooltips
        if self.values:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.values) - 1, len(self.columns) - 1))

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.values)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.columns)

    def text(self, row, column, value):
        if self.display is not None:
            result = self.display(row, column, value)
            if result is not None:
                return result
        col = self.columns[column]
        if value is None:
            return '—'
        if col.kind == 'label':
            return dict(col.choices).get(value, f'{value}')
        if col.kind == 'bool':
            return ''
        if col.kind == 'mask':
            shown = [str(bit + 1) for bit in range(col.bits) if value >> bit & 1]
            return ', '.join(shown) if shown else 'none'
        if isinstance(value, (tuple, list)):
            return ' / '.join(str(v) for v in value)
        return str(value)

    def editable(self, row, column):
        if not self.columns[column].editable:
            return False
        return self.cell_editable(row, column) if self.cell_editable else True

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row, column = index.row(), index.column()
        col = self.columns[column]
        value = self.values[row][column]
        t = theme.tokens()
        if role == Qt.ItemDataRole.DisplayRole:
            return self.text(row, column, value)
        if role == Qt.ItemDataRole.EditRole:
            return value
        if role == Qt.ItemDataRole.CheckStateRole and col.kind == 'bool' and value is not None:
            return Qt.CheckState.Checked if value else Qt.CheckState.Unchecked
        if role == Qt.ItemDataRole.BackgroundRole:
            state = self.states[row][column] if self.states else ''
            if state == 'changed':
                return QBrush(QColor(t.changed))
            if state == 'applied':
                return QBrush(QColor(t.applied))
            if state == 'error':
                return QBrush(t.color('danger', 0.22))
            if self.band is not None and self.band(row):
                return QBrush(QColor(t.surface_alt))
            return None
        if role == Qt.ItemDataRole.ForegroundRole:
            if not col.editable:
                return QBrush(QColor(t.text_muted))
            return None
        if role == Qt.ItemDataRole.ToolTipRole:
            tip = self.tooltips.get((row, column))
            if tip:
                return tip
            text = self.text(row, column, value)
            if col.kind == 'mask' and value is not None:
                return f'{text} (value {value}, 0x{value:02X})'
            return text if len(text) > 24 else (col.note or None)
        if role == Qt.ItemDataRole.TextAlignmentRole:
            if col.kind in ('int', 'bool'):
                return int(Qt.AlignmentFlag.AlignCenter)
            return int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        return None

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal:
            if section >= len(self.columns):
                return None
            col = self.columns[section]
            if role == Qt.ItemDataRole.DisplayRole:
                return col.label
            if role == Qt.ItemDataRole.ToolTipRole:
                lines = [col.label + ('' if col.editable else ' (read-only)')]
                if col.note:
                    lines.append(col.note)
                if col.kind == 'int' and col.editable and col.minimum is not None:
                    lines.append(f'Range {col.minimum}–{col.maximum}')
                return '\n'.join(lines)
            if role == Qt.ItemDataRole.FontRole and not col.editable:
                font = QFont()
                font.setItalic(True)
                return font
            return None
        if role == Qt.ItemDataRole.DisplayRole:
            return self.row_labels[section] if section < len(self.row_labels) else str(section + 1)
        if role == Qt.ItemDataRole.ForegroundRole:
            return QBrush(QColor(theme.tokens().text_faint))
        return None

    def flags(self, index):
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        flags = Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled
        if self.editable(index.row(), index.column()):
            if self.columns[index.column()].kind == 'bool':
                flags |= Qt.ItemFlag.ItemIsUserCheckable
            else:
                flags |= Qt.ItemFlag.ItemIsEditable
        return flags

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        if not index.isValid() or self.setter is None:
            return False
        col = self.columns[index.column()]
        if role == Qt.ItemDataRole.CheckStateRole and col.kind == 'bool':
            value = Qt.CheckState(value) == Qt.CheckState.Checked if not isinstance(value, bool) else value
        elif role != Qt.ItemDataRole.EditRole:
            return False
        if value == self.values[index.row()][index.column()]:
            return False
        try:
            self.setter(index.row(), index.column(), value)
        except ValueError as exc:
            if self.on_error:
                self.on_error(str(exc))
            return False
        return True


class MaskEditor(QWidget):
    """Checkbox row for a small bit mask (bit 0 = 1)."""

    def __init__(self, bits, parent=None):
        super().__init__(parent)
        self.setAutoFillBackground(True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 0, 4, 0)
        layout.setSpacing(4)
        self.boxes = []
        for bit in range(bits):
            box = QCheckBox(str(bit + 1))
            box.setToolTip(f'Show {bit + 1}')
            layout.addWidget(box)
            self.boxes.append(box)

    def value(self):
        return sum(1 << bit for bit, box in enumerate(self.boxes) if box.isChecked())

    def set_value(self, value):
        for bit, box in enumerate(self.boxes):
            box.setChecked(bool(value >> bit & 1))


class GridDelegate(HoverRowDelegate):
    def createEditor(self, parent, option, index):
        model = index.model()
        col = model.columns[index.column()]
        if col.kind == 'label':
            editor = QComboBox(parent)
            for value, text in col.choices:
                editor.addItem(f'{text}', value)
            return editor
        if col.kind == 'int':
            editor = QSpinBox(parent)
            editor.setRange(col.minimum if col.minimum is not None else 0,
                            col.maximum if col.maximum is not None else 65535)
            current = model.values[index.row()][index.column()]
            if isinstance(current, int) and not editor.minimum() <= current <= editor.maximum():
                editor.setRange(min(current, editor.minimum()), max(current, editor.maximum()))
            return editor
        if col.kind == 'mask':
            return MaskEditor(col.bits, parent)
        if col.choices or col.free_text:
            editor = QComboBox(parent)
            editor.setEditable(True)
            editor.addItems([text for _, text in col.choices])
            editor.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
            return editor
        return QLineEdit(parent)

    def setEditorData(self, editor, index):
        value = index.model().values[index.row()][index.column()]
        if isinstance(editor, MaskEditor):
            editor.set_value(value or 0)
        elif isinstance(editor, QSpinBox):
            editor.setValue(value or 0)
        elif isinstance(editor, QComboBox) and not editor.isEditable():
            editor.setCurrentIndex(editor.findData(value))
        elif isinstance(editor, QComboBox):
            editor.setCurrentText('' if value is None else str(value))
        elif isinstance(editor, QLineEdit):
            editor.setText('' if value is None else ' / '.join(value) if isinstance(value, (tuple, list)) else str(value))

    def setModelData(self, editor, model, index):
        if isinstance(editor, MaskEditor):
            model.setData(index, editor.value())
        elif isinstance(editor, QSpinBox):
            editor.interpretText()
            model.setData(index, editor.value())
        elif isinstance(editor, QComboBox) and not editor.isEditable():
            if editor.currentIndex() >= 0:
                model.setData(index, editor.currentData())
        elif isinstance(editor, QComboBox):
            model.setData(index, editor.currentText())
        elif isinstance(editor, QLineEdit):
            model.setData(index, editor.text())

    def updateEditorGeometry(self, editor, option, index):
        rect = option.rect
        if isinstance(editor, MaskEditor):
            rect = rect.adjusted(0, 0, max(0, editor.sizeHint().width() - rect.width()), 0)
        editor.setGeometry(rect)


def grid_view(model, parent=None):
    """A QTableView configured for GridModel (compact rows, per-column header tips)."""
    view = QTableView(parent)
    view.setModel(model)
    view.setItemDelegate(GridDelegate(view))
    view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
    view.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    view.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed
                         | QAbstractItemView.EditTrigger.AnyKeyPressed | QAbstractItemView.EditTrigger.SelectedClicked)
    view.setWordWrap(False)
    view.setTextElideMode(Qt.TextElideMode.ElideRight)
    view.verticalHeader().setDefaultSectionSize(28)
    view.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
    view.horizontalHeader().setHighlightSections(False)
    view.horizontalHeader().setMinimumSectionSize(48)
    view.setShowGrid(True)
    view.setCornerButtonEnabled(False)
    enable_row_hover(view)
    fit_to_width(view)
    return view


def fit_columns(view, maximum=320, minimum=56):
    """Re-measure the grid after new data; columns always fit the view's width (no sideways scrolling)."""
    refit_columns(view)
