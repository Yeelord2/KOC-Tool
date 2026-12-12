"""Shared building blocks for the game-mode editor pages.

Referees, Survival, Title Matches, Match Rules and Unlocks & Hidden all show
lists of records with an availability state, a detail panel and short notes on
how the game behaves. These widgets keep those pages consistent:

* ``RecordTable``  – search, filter, sortable flat tree view with a check column
  that cycles availability, row tones (draft / differs from disc / hidden) and a legend.
* ``ChoiceGroup``  – radio choices with explanations; replaces the legacy
  availability dialogs with an inline panel.
* ``HighlightRow`` – a form row whose background shows an unapplied edit.
* ``PaletteChip``  – the native colour swatch with a popup colour/shade grid.
* ``NoWheelCombo`` – combo boxes in scrolling forms ignore the wheel until focused.
"""
from PyQt6.QtCore import QAbstractTableModel, QItemSelectionModel, QModelIndex, QSortFilterProxyModel, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import (QAbstractItemView, QButtonGroup, QComboBox, QFrame, QGridLayout, QHBoxLayout,
                             QHeaderView, QLabel, QRadioButton, QSizePolicy, QToolButton, QTreeView, QVBoxLayout,
                             QWidget)

from koctool.qt import theme
from koctool.qt.widgets import Card, IconBadge, SearchField, button, fit_columns, label

AVAILABLE, UNLOCK, HIDDEN = 1, -1, 0
STATE_LABELS = {AVAILABLE: 'Available', UNLOCK: 'Unlockable', HIDDEN: 'Hidden'}     # (the badges' words, everywhere)
STATE_TONES = {AVAILABLE: 'success', UNLOCK: 'warning', HIDDEN: 'text_faint'}
CHECK_STATES = {AVAILABLE: Qt.CheckState.Checked, UNLOCK: Qt.CheckState.PartiallyChecked, HIDDEN: Qt.CheckState.Unchecked}
SORT_ROLE = Qt.ItemDataRole.UserRole + 1
ID_ROLE = Qt.ItemDataRole.UserRole + 2


def tokens():
    return theme.tokens()


def mono():
    return theme.mono_font(9)


def section(text):
    return label(text.upper(), 'section')


def note(text, role='muted'):
    return label(text, role, wrap=True)


def on_theme(widget, callback):
    """Call ``callback`` after a theme switch while ``widget`` is alive."""
    def changed(*_):
        try:
            callback()
        except RuntimeError:      # widget already deleted
            pass
    theme.signals.changed.connect(changed)
    widget.destroyed.connect(lambda *_: _disconnect(changed))


def _disconnect(slot):
    try:
        theme.signals.changed.disconnect(slot)
    except (TypeError, RuntimeError):
        pass


def availability_text(state, flag=None):
    text = STATE_LABELS.get(state, 'Not mapped')
    return f'{text} · {flag:04X}' if flag is not None and flag >= 0 else text


class BusyBodyMixin:
    """For EditorPage subclasses: grey the editor out while it loads or applies.

    ``populate`` runs while ``busy`` is still set, so pages enable their own
    widgets from the model alone and this keeps edits out during a reload/apply
    (a reload would otherwise discard them).
    """

    def reload(self, force=False):
        super().reload(force)
        self._sync_body()

    def refresh_buttons(self):          # also runs when apply_async starts and finishes
        super().refresh_buttons()
        self._sync_body()

    def _sync_body(self):
        body = getattr(self, 'body', None)
        if body is not None:
            body.setEnabled(not self.busy)


# ------------------------------------------------------------------- tables
class Column:
    def __init__(self, key, title, width=None, *, align='left', stretch=False, check=False, mono=False,
                 status=False, tip=''):
        self.key, self.title, self.width, self.align = key, title, width, align
        self.stretch, self.check, self.mono, self.status, self.tip = stretch, check, mono, status, tip


class RowsModel(QAbstractTableModel):
    """Flat rows: dicts with ``id``, ``cells`` and optional ``sort``, ``tone``,
    ``check`` (AVAILABLE/UNLOCK/HIDDEN or None), ``status`` (token name) and ``tip``."""

    def __init__(self, columns, parent=None):
        super().__init__(parent)
        self.columns = list(columns)
        self.rows = []
        self.on_check = None

    def set_rows(self, rows):
        self.beginResetModel()
        self.rows = list(rows)
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.columns)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation != Qt.Orientation.Horizontal or not 0 <= section < len(self.columns):
            return None
        column = self.columns[section]
        if role == Qt.ItemDataRole.DisplayRole:
            return column.title
        if role == Qt.ItemDataRole.ToolTipRole and column.tip:
            return column.tip
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return Qt.AlignmentFlag.AlignVCenter | (Qt.AlignmentFlag.AlignHCenter if column.align == 'center'
                                                    else Qt.AlignmentFlag.AlignLeft)
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = self.rows[index.row()]
        column = self.columns[index.column()]
        value = row['cells'].get(column.key, '')
        if role == Qt.ItemDataRole.DisplayRole:
            return '' if value is None else str(value)
        if role == SORT_ROLE:
            return row.get('sort', {}).get(column.key, value if value is not None else '')
        if role == ID_ROLE:
            return row['id']
        if role == Qt.ItemDataRole.CheckStateRole and column.check and row.get('check') in CHECK_STATES:
            return CHECK_STATES[row['check']]
        if role == Qt.ItemDataRole.BackgroundRole:
            tone = row.get('tone')
            return tokens().color(tone) if tone else None
        if role == Qt.ItemDataRole.ForegroundRole:
            if column.status and row.get('status'):
                return tokens().color(row['status'])
            if row.get('muted'):
                return tokens().color('text_faint')
            return None
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return Qt.AlignmentFlag.AlignVCenter | (Qt.AlignmentFlag.AlignHCenter if column.align == 'center'
                                                    else Qt.AlignmentFlag.AlignLeft)
        if role == Qt.ItemDataRole.FontRole and column.mono:
            return mono()
        if role == Qt.ItemDataRole.ToolTipRole:
            return row.get('tips', {}).get(column.key) or row.get('tip') or None
        return None

    def flags(self, index):
        base = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if index.isValid() and self.columns[index.column()].check and self.rows[index.row()].get('check') in CHECK_STATES \
                and not self.rows[index.row()].get('locked'):
            base |= Qt.ItemFlag.ItemIsUserCheckable
        return base

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        if role == Qt.ItemDataRole.CheckStateRole and index.isValid() and self.on_check:
            self.on_check(self.rows[index.row()]['id'])
        return False


class RowsProxy(QSortFilterProxyModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.text = ''
        self.predicate = None
        self.setSortRole(SORT_ROLE)
        self.setSortCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)

    def set_text(self, text):
        self.text = text.casefold().strip()
        self.invalidateFilter()

    def set_predicate(self, predicate):
        self.predicate = predicate
        self.invalidateFilter()

    def filterAcceptsRow(self, source_row, source_parent):
        model = self.sourceModel()
        row = model.rows[source_row]
        if self.predicate is not None and not self.predicate(row):
            return False
        if self.text:
            haystack = ' '.join(str(v) for v in row['cells'].values()) + ' ' + row.get('search', '')
            return self.text in haystack.casefold()
        return True

    def lessThan(self, left, right):
        a, b = left.data(SORT_ROLE), right.data(SORT_ROLE)
        try:
            return a < b
        except TypeError:
            return str(a) < str(b)


class RecordTable(QWidget):
    """Search + optional filter + flat sortable list with a legend and a count."""
    selection_changed = pyqtSignal()
    activated = pyqtSignal(object)
    check_clicked = pyqtSignal(object)

    def __init__(self, columns, *, search=True, placeholder='Search', filters=(), multi=True, legend=('changed',),
                 extras=(), count_text='{shown} of {total}', empty_text='No entries.',
                 parent=None):
        super().__init__(parent)
        self.empty_text = empty_text
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.count_text = count_text
        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.search = SearchField(placeholder) if search else None
        if self.search is not None:
            self.search.textChanged.connect(self._search_changed)
            bar.addWidget(self.search, 1)
        self.filter = None
        self.filters = {}
        if filters:
            self.filter = NoWheelCombo()
            for name, predicate in filters:
                self.filter.addItem(name)
                self.filters[name] = predicate
            self.filter.currentTextChanged.connect(self._filter_changed)
            bar.addWidget(self.filter)
        for widget in extras:
            bar.addWidget(widget)
        if self.search is None and not filters and not extras:
            bar = None
        else:
            layout.addLayout(bar)
        self.model = RowsModel(columns, self)
        self.model.on_check = lambda key: self.check_clicked.emit(key)
        self.proxy = RowsProxy(self)
        self.proxy.setSourceModel(self.model)
        self.view = QTreeView()
        self.view.setModel(self.proxy)
        self.view.setRootIsDecorated(False)
        self.view.setUniformRowHeights(True)
        self.view.setAllColumnsShowFocus(True)
        self.view.setSortingEnabled(True)
        self.view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection if multi
                                   else QAbstractItemView.SelectionMode.SingleSelection)
        self.view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.view.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        header = self.view.header()
        header.setStretchLastSection(False)
        header.setSectionsMovable(False)
        for i, column in enumerate(columns):
            if column.stretch:
                header.setSectionResizeMode(i, QHeaderView.ResizeMode.Stretch)
            else:
                header.setSectionResizeMode(i, QHeaderView.ResizeMode.Interactive)
                if column.width:
                    header.resizeSection(i, column.width)
        fit_columns(self.view)
        self.view.selectionModel().selectionChanged.connect(lambda *_: self.selection_changed.emit())
        self.view.doubleClicked.connect(self._double_clicked)
        self.empty = QLabel(self.view.viewport())
        self.empty.setProperty('role', 'faint')
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setWordWrap(True)
        self.empty.hide()
        self.view.viewport().installEventFilter(self)
        self.view.installEventFilter(self)
        self.has_check = any(column.check for column in columns)
        layout.addWidget(self.view, 1)
        foot = QHBoxLayout()
        foot.setSpacing(10)
        self.legend = Legend(legend) if legend else None
        if self.legend:
            foot.addWidget(self.legend)
        foot.addStretch(1)
        self.count = label('', 'faint')
        foot.addWidget(self.count)
        layout.addLayout(foot)
        self._apply_predicate()

    # --------------------------------------------------------------- content
    def set_rows(self, rows, keep_selection=True):
        selected = self.selected_ids() if keep_selection else []
        current = self.current_id() if keep_selection else None
        scroll = self.view.verticalScrollBar().value()
        self.model.set_rows(rows)
        if selected:
            self.select_ids(selected, current=current, scroll=False)
        self.view.verticalScrollBar().setValue(scroll)
        self._update_count()

    def _update_count(self):
        self.count.setText(self.count_text.format(shown=self.proxy.rowCount(), total=self.model.rowCount()))
        self.count.setVisible(bool(self.count_text))
        empty = self.proxy.rowCount() == 0
        if empty:
            self.empty.setText(self.empty_text if self.model.rowCount() == 0
                               else 'Nothing matches the search or filter.')
            self._place_empty()
        self.empty.setVisible(empty)

    def _place_empty(self):
        rect = self.view.viewport().rect().adjusted(24, 0, -24, 0)
        self.empty.setGeometry(rect.x(), max(0, rect.height() // 2 - 40), rect.width(), 60)

    def eventFilter(self, obj, event):
        from PyQt6.QtCore import QEvent
        if obj is self.view.viewport() and event.type() == QEvent.Type.Resize:
            self._place_empty()
        elif (obj is self.view and event.type() == QEvent.Type.KeyPress and self.has_check
              and event.key() == Qt.Key.Key_Space):
            key = self.current_id()
            row = next((r for r in self.model.rows if r['id'] == key), None)
            if row is not None and row.get('check') in CHECK_STATES and not row.get('locked'):
                self.check_clicked.emit(key)
            return True
        return False

    def _search_changed(self, text):
        self.proxy.set_text(text)
        self._update_count()
        self.selection_changed.emit()

    def _filter_changed(self, *_):
        self._apply_predicate()
        self._update_count()
        self.selection_changed.emit()

    def _apply_predicate(self):
        predicate = self.filters.get(self.filter.currentText()) if self.filter else None
        self.proxy.set_predicate(predicate)

    def set_filter(self, name):
        if self.filter is not None:
            self.filter.setCurrentText(name)

    def _double_clicked(self, index):
        if index.isValid():
            self.activated.emit(index.data(ID_ROLE))

    # ------------------------------------------------------------- selection
    def selected_ids(self):
        model = self.view.selectionModel()
        rows = sorted({i.row() for i in model.selectedRows()}) if model else []
        return [self.proxy.index(r, 0).data(ID_ROLE) for r in rows]

    def current_id(self):
        index = self.view.currentIndex()
        return index.data(ID_ROLE) if index.isValid() else None

    def visible_ids(self):
        return [self.proxy.index(r, 0).data(ID_ROLE) for r in range(self.proxy.rowCount())]

    def select_ids(self, ids, *, current=None, scroll=True):
        ids = list(ids)
        wanted = set(ids)
        model = self.view.selectionModel()
        model.clearSelection()
        first = None
        for r in range(self.proxy.rowCount()):
            index = self.proxy.index(r, 0)
            key = index.data(ID_ROLE)
            if key in wanted:
                model.select(index, QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
                if first is None or key == current:
                    first = index
        if first is not None:
            model.setCurrentIndex(first, QItemSelectionModel.SelectionFlag.NoUpdate)
            if scroll:
                self.view.scrollTo(first)
        return first is not None

    def select_first(self):
        if self.proxy.rowCount():
            self.select_ids([self.proxy.index(0, 0).data(ID_ROLE)])

    def ensure_selection(self):
        if not self.selected_ids():
            self.select_first()


class Legend(QLabel):
    TEXT = {'changed': 'Unapplied edit', 'applied': 'Differs from the disc', 'hidden': 'Hidden'}

    def __init__(self, tones, parent=None):
        super().__init__(parent)
        self.tones = tones
        self.setProperty('role', 'faint')
        self.refresh()
        on_theme(self, self.refresh)

    def refresh(self):
        t = tokens()
        parts = []
        for tone in self.tones:
            colour = getattr(t, tone)
            parts.append(f'<span style="background:{colour}; color:{colour};">&nbsp;&nbsp;&nbsp;</span>'
                         f'&nbsp;<span style="color:{t.text_faint};">{self.TEXT.get(tone, tone)}</span>')
        self.setText('&nbsp;&nbsp;&nbsp;'.join(parts))


# ------------------------------------------------------------------ choices
class ChoiceGroup(QWidget):
    """Radio choices with a short explanation each; ``chosen`` fires on user changes only."""
    chosen = pyqtSignal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.layout_ = QVBoxLayout(self)
        self.layout_.setContentsMargins(0, 0, 0, 0)
        self.layout_.setSpacing(6)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons = {}
        self.values = []
        self._loading = False
        self.group.idClicked.connect(self._clicked)

    def set_options(self, options):
        """options: [(value, title, description)]"""
        signature = tuple((v, t, d) for v, t, d in options)
        if signature == getattr(self, '_signature', None):
            return
        self._signature = signature
        while self.layout_.count():
            item = self.layout_.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        for button_ in list(self.group.buttons()):
            self.group.removeButton(button_)
        self.buttons, self.values = {}, []
        self.badges = {}
        for number, (value, title, description) in enumerate(options):
            box = QWidget()
            column = QVBoxLayout(box)
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(1)
            top = QHBoxLayout()
            top.setSpacing(8)
            radio = QRadioButton(title)
            radio.setCursor(Qt.CursorShape.PointingHandCursor)
            self.group.addButton(radio, number)
            top.addWidget(radio)
            badge = label('Game default', 'badge')
            badge.hide()
            top.addWidget(badge)
            top.addStretch(1)
            column.addLayout(top)
            if description:
                text = label(description, 'faint', wrap=True)
                text.setContentsMargins(24, 0, 0, 0)
                column.addWidget(text)
            self.layout_.addWidget(box)
            self.buttons[value] = radio
            self.badges[value] = badge
            self.values.append(value)

    def set_value(self, value, default=None):
        self._loading = True
        try:
            for key, radio in self.buttons.items():
                radio.setChecked(key == value)
                self.badges[key].setVisible(default is not None and key == default)
            if value not in self.buttons:
                self.group.setExclusive(False)
                for radio in self.buttons.values():
                    radio.setChecked(False)
                self.group.setExclusive(True)
        finally:
            self._loading = False

    def value(self):
        number = self.group.checkedId()
        return self.values[number] if 0 <= number < len(self.values) else None

    def set_enabled(self, enabled):
        for radio in self.buttons.values():
            radio.setEnabled(enabled)

    def _clicked(self, number):
        if not self._loading and 0 <= number < len(self.values):
            self.chosen.emit(self.values[number])


class NoWheelCombo(QComboBox):
    """Scrolling a form must not change values under the pointer: the app's rule (widgets ``_ComboBehaviour``)
    leaves a box under a page that is being scrolled to the page; a wheel on the box itself steps its value
    (the user, 2026-10-18: "The mouse scroll doesn't work for dropdown boxes")."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(8)

    def set_items(self, items, current=None):
        """Replace items without emitting signals; ``items`` are display strings."""
        self.blockSignals(True)
        try:
            if [self.itemText(i) for i in range(self.count())] != list(items):
                self.clear()
                self.addItems(list(items))
            if current is not None:
                index = self.findText(current)
                if index < 0 and current:
                    self.addItem(current)
                    index = self.count() - 1
                self.setCurrentIndex(index)
        finally:
            self.blockSignals(False)

    def set_index(self, index):
        self.blockSignals(True)
        self.setCurrentIndex(index)
        self.blockSignals(False)


class HighlightRow(QFrame):
    """Form row with a rounded background while it holds an unapplied edit.

    The background is painted, not set with a per-row style sheet: Qt re-processes every widget style
    sheet on a theme switch, and these rows are numerous."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('KocFieldRow')
        self.changed = False
        self.row = QHBoxLayout(self)
        self.row.setContentsMargins(8, 3, 6, 3)
        self.row.setSpacing(8)

    def set_changed(self, changed):
        changed = bool(changed)
        if changed != self.changed:
            self.changed = changed
            self.update()

    def paintEvent(self, event):
        if not self.changed:
            return
        from PyQt6.QtCore import QRectF
        from PyQt6.QtGui import QColor, QPainter
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(tokens().changed))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)
        painter.end()


def mark_changed(widget, changed):
    """Tint an input that holds an unapplied edit (refreshed by callers on theme changes)."""
    changed = bool(changed)
    widget.setProperty('koc_changed', changed)
    name = next(c.__name__ for c in type(widget).__mro__ if c.__name__.startswith('Q'))
    widget.setStyleSheet(f'{name} {{ background: {tokens().changed}; }}' if changed else '')


def info_card(text, icon='info', tone='info', *, title=None):
    card = Card(padding=12, spacing=6)
    row = QHBoxLayout()
    row.setSpacing(10)
    row.addWidget(IconBadge(icon, getattr(tokens(), tone), 28), 0, Qt.AlignmentFlag.AlignTop)
    column = QVBoxLayout()
    column.setSpacing(2)
    if title:
        column.addWidget(label(title))
    body = label(text, 'muted', wrap=True)
    column.addWidget(body)
    row.addLayout(column, 1)
    card.body.addLayout(row)
    card.text = body
    return card


def detail_header(title='', subtitle=''):
    """(widget, title label, subtitle label, badge row layout)"""
    box = QWidget()
    layout = QVBoxLayout(box)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(2)
    top = QHBoxLayout()
    top.setSpacing(8)
    heading = label(title, 'h2')
    top.addWidget(heading)
    badges = QHBoxLayout()
    badges.setSpacing(6)
    top.addLayout(badges)
    top.addStretch(1)
    layout.addLayout(top)
    sub = label(subtitle, 'faint', wrap=True)
    layout.addWidget(sub)
    return box, heading, sub, badges, top


def state_badge(text, kind):
    """Small pill coloured with a status token."""
    badge = label(text, 'badge')
    t = tokens()
    colour = getattr(t, kind, t.text_muted)
    badge.setStyleSheet(f'QLabel {{ color: {colour}; border-color: {colour}; }}')
    return badge


def set_badge(badge, text, kind):
    t = tokens()
    colour = getattr(t, kind, t.text_muted)
    badge.setText(text)
    badge.setStyleSheet(f'QLabel {{ color: {colour}; border-color: {colour}; }}')
    badge.setVisible(bool(text))


# ------------------------------------------------------------------ palettes
def _chip_rgb(assets, kind, value, base=False):
    from koctool.viewers.palette_picker import chip_rgb
    try:
        return tuple(int(max(0, min(255, c))) for c in chip_rgb(assets, kind, value, base=base))
    except Exception:
        return (128, 128, 128)


def _dimensions(assets, kind):
    from koctool.viewers.palette_picker import palette_dimensions
    return palette_dimensions(assets, kind)


class Swatch(QToolButton):
    def __init__(self, rgb=(0, 0, 0), size=22, parent=None):
        super().__init__(parent)
        self.rgb = rgb
        self.selected = False
        self.setFixedSize(size, size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAutoRaise(True)
        self.setStyleSheet('QToolButton { border: none; background: transparent; padding: 0; }')

    def set_rgb(self, rgb):
        self.rgb = rgb
        self.update()

    def set_selected(self, selected):
        self.selected = selected
        self.update()

    def paintEvent(self, event):
        t = tokens()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect().adjusted(2, 2, -2, -2)
        colour = QColor(*self.rgb)
        if not self.isEnabled():
            colour.setAlphaF(0.35)
        painter.setBrush(colour)
        pen = QPen(QColor(t.accent if self.selected else t.border_strong))
        pen.setWidthF(2.2 if self.selected else 1.0)
        painter.setPen(pen)
        painter.drawRoundedRect(rect, 5, 5)
        if self.underMouse() and self.isEnabled() and not self.selected:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(t.text_muted), 1.0))
            painter.drawRoundedRect(rect, 5, 5)
        painter.end()


class PalettePopup(QFrame):
    """Colour grid and shade row for one native palette channel (popup, not a window)."""

    def __init__(self, chip):
        super().__init__(chip, Qt.WindowType.Popup)
        self.chip = chip
        self.setObjectName('KocPalettePopup')
        t = tokens()
        self.setStyleSheet(f'#KocPalettePopup {{ background: {t.surface}; border: 1px solid {t.border_strong}; '
                           f'border-radius: 10px; }}')
        self.pending = chip.value
        self.pending_default = False
        self.decided = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)
        layout.addWidget(label(chip.title, 'h2'))
        colours, shades = _dimensions(chip.assets, chip.kind)
        grid = QGridLayout()
        grid.setSpacing(3)
        self.colour_boxes = []
        for n in range(colours):
            box = Swatch(_chip_rgb(chip.assets, chip.kind, n, base=True), 26)
            box.setToolTip(f'Colour {n + 1}')
            box.clicked.connect(lambda _=False, n=n: self.choose_colour(n))
            grid.addWidget(box, n // 10, n % 10)
            self.colour_boxes.append(box)
        layout.addLayout(grid)
        self.shade_boxes = []
        if shades > 1:
            layout.addWidget(section('Shade'))
            row = QHBoxLayout()
            row.setSpacing(3)
            for n in range(shades):
                box = Swatch((0, 0, 0), 26)
                box.setToolTip(f'Shade {n + 1}')
                box.clicked.connect(lambda _=False, n=n: self.choose_shade(n))
                row.addWidget(box)
                self.shade_boxes.append(box)
            row.addStretch(1)
            layout.addLayout(row)
        actions = QHBoxLayout()
        actions.setSpacing(6)
        if chip.default is not None:
            actions.addWidget(button(chip.default_label, 'undo', variant='ghost', clicked=self.use_default,
                                     tooltip='Use the colour the disc assigns to this channel'))
        actions.addStretch(1)
        ok = button('OK', 'check', variant='primary', clicked=self.accept)
        ok.setDefault(True)
        actions.addWidget(ok)
        actions.addWidget(button('Cancel', clicked=self.cancel))
        layout.addLayout(actions)
        self.refresh()

    def refresh(self):
        for n, box in enumerate(self.colour_boxes):
            box.set_selected(n == self.pending & 255)
        for n, box in enumerate(self.shade_boxes):
            box.set_rgb(_chip_rgb(self.chip.assets, self.chip.kind, (self.pending & 255) | (n << 8)))
            box.set_selected(n == self.pending >> 8)

    def choose_colour(self, n):
        self.pending_default = False
        self.pending = n | (self.pending & 0xFF00)
        self.refresh()
        self.chip.command(self.pending, 'preview')

    def choose_shade(self, n):
        self.pending_default = False
        self.pending = (self.pending & 255) | (n << 8)
        self.refresh()
        self.chip.command(self.pending, 'preview')

    def use_default(self):
        self.pending = self.chip.default()
        self.pending_default = True
        self.refresh()
        self.chip.command(self.pending, 'preview')

    def accept(self):
        self.decided = True
        value = self.pending
        self.close()
        self.chip.command(value, self.chip.default_action if self.pending_default else 'accept')

    def cancel(self):
        self.close()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.accept()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event):
        if not self.decided:
            self.decided = True
            self.chip.command(self.pending, 'cancel')
        super().closeEvent(event)


class PaletteChip(Swatch):
    """A native colour channel. ``command(value, action)`` receives
    'begin' (return False to refuse), 'preview', 'accept', 'cancel' or ``default_action``."""

    def __init__(self, assets, kind, title, value, command, *, default=None, default_label='ISO default',
                 default_action='accept', parent=None):
        super().__init__((0, 0, 0), 24, parent)
        self.assets, self.kind, self.title, self.command = assets, kind, title, command
        self.default, self.default_label, self.default_action = default, default_label, default_action
        self.value = None
        self.valid = True
        self.popup = None
        self.setToolTip(title)
        self.clicked.connect(self.open)
        self.set(value)

    def set(self, value):
        self.value = value
        self.set_rgb(_chip_rgb(self.assets, self.kind, value))

    def open(self):
        if not self.isEnabled():
            return
        if self.command(self.value, 'begin') is False:
            return
        self.popup = PalettePopup(self)
        self.popup.adjustSize()
        point = self.mapToGlobal(self.rect().bottomLeft())
        screen = self.screen().availableGeometry() if self.screen() else None
        x, y = point.x(), point.y() + 4
        if screen is not None:
            x = min(x, screen.right() - self.popup.width() - 8)
            if y + self.popup.height() > screen.bottom():
                y = self.mapToGlobal(self.rect().topLeft()).y() - self.popup.height() - 4
        self.popup.move(x, y)
        self.popup.show()


def preview_toolbar(view, extra=()):
    """Compact ModelView controls: camera buttons, Textures, ``extra`` widgets and a View menu
    holding the less common options (wireframe, edges, PS2 alpha, floor, light)."""
    from PyQt6.QtGui import QAction
    from PyQt6.QtWidgets import QCheckBox, QMenu, QSlider, QWidgetAction
    from koctool.qt.widgets import tool_button
    bar = QWidget()
    layout = QHBoxLayout(bar)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(4)
    layout.addWidget(tool_button('focus', 'Reset camera (R, double-click)', view.reset_camera))
    layout.addWidget(tool_button('zoom-in', 'Zoom in', lambda: view.zoom(1.25)))
    layout.addWidget(tool_button('zoom-out', 'Zoom out', lambda: view.zoom(0.8)))
    layout.addSpacing(6)
    textures = QCheckBox('Textures')
    textures.setToolTip('Show textures (T)')
    textures.setChecked(bool(view.options['textures']))
    textures.toggled.connect(lambda on: view.set_option('textures', on))
    layout.addWidget(textures)
    for widget in extra:
        layout.addWidget(widget)
    layout.addStretch(1)
    more = tool_button('eye', 'View options')                # (as every 3D view's: wrestler_widgets.view_toolbar)
    more.setText('View')
    more.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
    more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    menu = QMenu(more)
    for key, text in (('wireframe', 'Wireframe'), ('edges', 'Triangle edges'), ('ps2_alpha', 'Raw PS2 alpha'),
                      ('grid', 'Floor grid')):
        action = QAction(text, menu)
        action.setCheckable(True)
        action.setChecked(bool(view.options[key]))
        action.toggled.connect(lambda on, k=key: view.set_option(k, on))
        menu.addAction(action)
    menu.addSeparator()
    holder = QWidget()
    row = QHBoxLayout(holder)
    row.setContentsMargins(12, 4, 12, 4)
    row.addWidget(label('Light', 'faint'))
    light = QSlider(Qt.Orientation.Horizontal)
    light.setRange(5, 90)
    light.setValue(int(view.options['ambient'] * 100))
    light.setFixedWidth(120)
    light.valueChanged.connect(lambda v: view.set_option('ambient', v / 100))
    row.addWidget(light)
    action = QWidgetAction(menu)
    action.setDefaultWidget(holder)
    menu.addAction(action)
    more.setMenu(menu)
    layout.addWidget(more)
    bar.textures = textures
    return bar


def busy_label(text='Working…'):
    widget = label(text, 'faint')
    widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
    return widget


def splitter_sizes(splitter, ratios):
    total = max(1, splitter.width() or sum(ratios) * 10)
    splitter.setSizes([int(total * r / sum(ratios)) for r in ratios])


def fixed_width(widget, width):
    widget.setFixedWidth(width)
    return widget


def expanding(widget):
    widget.setSizePolicy(QSizePolicy.Policy.Expanding, widget.sizePolicy().verticalPolicy())
    return widget
