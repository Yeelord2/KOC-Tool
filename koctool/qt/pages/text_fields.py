"""Game Text's Fields frame: a text file's row that holds several values (a Secret Shop item, a rule, a Match Maker
group …) broken into its fields, each with its own control — a text box, a number box, ○ / × segments, a chooser of
the game's values, or a fixed value with why on its hover (model.text_formats; the user, 2026-10-23: "Secret Shop for
example is just more than text. This should be reflected when editing that text file"). It takes the Row frame's
place, with its title, Full ／ Half, View hex and Reset (2026-10-23: "If Caption and Rows aren't needed on the right,
remove them, because Field will have the information"). A field changed drafts the row's text, checked as every edit
of it is; each field paints its state (edited yellow, the project's green) and has its reset arrow, as the editors'
field rows do."""
from PyQt6.QtCore import QRegularExpression, Qt
from PyQt6.QtGui import QRegularExpressionValidator
from PyQt6.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from koctool.qt.widgets import button, label, overlay_scrollbar

NONE = '—'                      # a choice's "none" as shown (an empty field)
LABEL_WIDTH = 118               # (the frame's labels: as wide as its longest, "Courses cleared")


class FieldsFrame(QFrame):
    """The selected row's fields in the Row frame's place; hidden for a row of one value. ``page``: the Game Text
    page (catalogue, book, widths, row_title, view_hex, the views' ``commit``)."""

    def __init__(self, page):
        from koctool.qt.pages.catalogue_text import ClampedLabel, WidthToggle
        super().__init__()
        self.page = page
        self.view = self.row = None
        self.setProperty('card', 'true')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)          # (the Row frame's)
        layout.setSpacing(6)
        top = QHBoxLayout()
        top.setSpacing(8)
        self.title = label('', 'h2')
        self.title.setStyleSheet('font-size: 11pt;')
        self.title.setMinimumWidth(1)
        top.addWidget(self.title, 1)
        self.toggle = WidthToggle(page.widths)
        top.addWidget(self.toggle)
        layout.addLayout(top)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.inner = QWidget()
        self.inner.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.rows = QVBoxLayout(self.inner)
        self.rows.setContentsMargins(0, 0, 0, 0)
        self.rows.setSpacing(2)
        self.rows.addStretch(1)
        self.scroll.setWidget(self.inner)
        overlay_scrollbar(self.scroll)
        layout.addWidget(self.scroll, 1)
        bottom = QHBoxLayout()
        bottom.setSpacing(6)
        self.message = ClampedLabel('error')        # (one line: what is wrong with a change, the whole on hover)
        bottom.addWidget(self.message, 1)
        self.hex_button = button('View hex', 'binary', clicked=lambda _=False: self._hex(),
                                 tooltip='Open the file at this row in the Hex Editor (includes your unapplied edits)')
        self.reset_button = button('Reset', 'undo', variant='ghost', clicked=lambda _=False: self._reset(),
                                   tooltip='Restore the row as the disc has it (every field)')
        bottom.addWidget(self.hex_button)
        bottom.addWidget(self.reset_button)
        layout.addLayout(bottom)
        self._widgets = []
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        self.hide()

    # ------------------------------------------------------------- content
    def _format(self, row):
        ref = row.ref if row is not None else None
        catalogue = getattr(self.page, 'catalogue', None)
        if ref is None or ref.kind != 'archive_text' or catalogue is None or not hasattr(catalogue, 'text_format'):
            return None, None
        try:
            return catalogue.text_format(ref.file), catalogue.row_texts(ref.file)
        except (ValueError, KeyError, IndexError):
            return None, None

    SINGLE = 'value'            # (the one field of a row of one value chosen among a few)

    @classmethod
    def _fields(cls, fmt, rows, index):
        """The row's fields: its format's, or for a row of one value that is one of a few (a Green faction among its
        route's) that value as a chooser."""
        fields = fmt.fields(rows, index)
        if fields:
            return fields
        choices = tuple(fmt.choices(rows, index) or ())
        if not choices:
            return ()
        from koctool.model.text_formats import Field
        what = fmt.describe(rows, index).split(' · ')[0] or 'Value'
        return (Field(cls.SINGLE, what, rows[index], 'choice', fmt.tip(rows, index), choices),)

    def has_fields(self, row):
        """Whether ``row`` is shown here (a format's row of several values) rather than in its Row frame."""
        fmt, rows = self._format(row)
        if fmt is None or not fmt.handles(rows, row.ref.index):
            return False
        now = list(rows)
        now[row.ref.index] = self.page.book.value(row.ref)
        return bool(self._fields(fmt, now, row.ref.index))

    def show_row(self, view, row):
        """Fill the frame for ``row`` of ``view`` (hidden when the row is not a format's or holds one value)."""
        self.view, self.row = view, row
        fields = ()
        if row is not None and self.has_fields(row):
            fmt, rows = self._format(row)
            index = row.ref.index
            book = self.page.book
            now = list(rows)
            now[index] = book.value(row.ref)        # (the row as drafted)
            fields = self._fields(fmt, now, index)
            applied = {f.key: f.value for f in self._fields(fmt, rows, index)}
            disc = list(rows)
            disc[index] = book.original(row.ref)
            original = {f.key: f.value for f in self._fields(fmt, disc, index)} if not book.added(row.ref) else {}
            number = view.position_of(row) if view is not None else None
            self.title.setText(self.page.row_title(row, number, view.group if view is not None else None))
            self.title.setToolTip('\n'.join(bit for bit in (fmt.summary(rows), 'Original: ' + book.original(row.ref)
                                                            .replace('\t', ' │ ')) if bit))
            self.reset_button.setEnabled(book.can_reset(row.ref))
        self._clear()
        if not fields:
            self.hide()
            return
        from koctool.qt.pages.wrestler_widgets import FieldRow
        for field in fields:
            editor = self._editor(field)
            line = FieldRow(field.label, editor, tooltip=field.tip, label_width=LABEL_WIDTH, extras_width=0)
            state = ('changed' if field.value != applied.get(field.key, field.value) else
                     'applied' if original and field.value != original.get(field.key, field.value) else '')
            back = original.get(field.key, applied.get(field.key))
            line.set_state(state, resettable=field.editable and back is not None and field.value != back)
            line.reset_requested.connect(lambda key=field.key, value=back: self._set(key, value))
            self.rows.insertWidget(self.rows.count() - 1, line)
            self._widgets.append(line)
        self.message.setText('')
        self.message.setToolTip('')
        self.show()

    def refresh(self):
        """The same row again (a draft changed: its fields' values and states)."""
        if self.view is not None and self.row is not None and self.isVisible():
            self.show_row(self.view, self.row)

    def _clear(self):
        for widget in self._widgets:
            self.rows.removeWidget(widget)
            widget.hide()
            widget.setParent(None)              # (gone from the frame at once, deleted later)
            widget.deleteLater()
        self._widgets = []

    def _editor(self, field):
        """The control for ``field`` (its kind's), wired to draft the row when it is changed."""
        from koctool.model.caption_english import describe
        from koctool.qt.pages.wrestler_widgets import Segmented
        english = describe(field.value) if field.value else None
        tip = '\n'.join(bit for bit in (field.tip, english) if bit)
        if field.kind == 'flag':
            segments = Segmented(['○', '×'])
            segments.set_current(0 if field.value == '○' else 1)
            segments.style_buttons(minimum=48)
            segments.changed.connect(lambda n, key=field.key: self._set(key, '○×'[n]))
            widget = QWidget()                  # (the two side by side at the field's start)
            line = QHBoxLayout(widget)
            line.setContentsMargins(0, 0, 0, 0)
            line.addWidget(segments)
            line.addStretch(1)
            segments.setToolTip(tip)
        elif field.kind == 'choice':
            widget = QComboBox()
            choices = list(field.choices)
            if field.value not in choices:
                choices.insert(0, field.value)
            for value in choices:
                widget.addItem(value or NONE, value)
            widget.setCurrentIndex(choices.index(field.value))
            widget.activated.connect(lambda n, key=field.key, w=widget: self._set(key, w.itemData(n)))
        else:
            from koctool.qt.pages.catalogue_text import WidthLineEdit
            widget = WidthLineEdit(self.page.widths, script=field.kind != 'text')
            widget.setText(field.value)
            if field.kind == 'number':
                widget.setValidator(QRegularExpressionValidator(QRegularExpression(r'-?\d*')))
            if field.kind == 'fixed':
                widget.setReadOnly(True)
                widget.setEnabled(False)
            else:
                widget.editingFinished.connect(lambda key=field.key, w=widget: self._set(key, w.text()))
        widget.setToolTip(tip)
        return widget

    # --------------------------------------------------------------- edits
    def _set(self, key, value):
        """Field ``key`` made ``value``: the row's text with it, drafted as any edit of the row (or why not)."""
        row, view = self.row, self.view
        fmt, rows = self._format(row)
        if fmt is None or value is None:
            return
        index = row.ref.index
        now = list(rows)
        now[index] = self.page.book.value(row.ref)
        current = {f.key: f.value for f in self._fields(fmt, now, index)}
        if current.get(key) == value:
            return
        # (a row of one value: the value is the row)
        text = value if key == self.SINGLE and not fmt.fields(now, index) else fmt.compose(now, index, {key: value})
        message = self.page.check(row.ref, text)
        if message:
            self.show_row(view, row)                # (the controls back to the row's values)
            self.message.setText(message)
            self.message.setToolTip(message)
            return
        view.commit(row, text, quiet=True)
        self.show_row(view, row)

    def _reset(self):
        if self.view is not None and self.row is not None:
            self.page.book.reset(self.row.ref)
            self.page.changed()
            self.show_row(self.view, self.row)

    def _hex(self):
        if self.row is not None and self.row.ref is not None:
            self.page.view_hex(ref=self.row.ref)
