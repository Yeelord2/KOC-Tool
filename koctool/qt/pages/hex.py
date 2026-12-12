"""Hex Editor page: tabbed documents with find/replace, inspector and bookmarks."""
from pathlib import Path
import struct

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QHeaderView, QLineEdit, QListWidget,
                             QListWidgetItem, QSplitter, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout,
                             QWidget)

from koctool.qt.hexdoc import ENCODINGS, HexDocument
from koctool.qt.hexview import HexView
from koctool.qt.pages import Page
from koctool.qt.widgets import EmptyState, button, enable_row_hover, fit_columns, label, tool_button

MAX_FILE = 256 * 1024 * 1024


class Inspector(QWidget):
    FIELDS = (('Binary', None), ('Int8', 'b'), ('UInt8', 'B'), ('Int16', 'h'), ('UInt16', 'H'), ('UInt24', 'U24'),
              ('Int32', 'i'), ('UInt32', 'I'), ('Int64', 'q'), ('UInt64', 'Q'), ('Float32', 'f'), ('Float64', 'd'),
              ('Shift-JIS', 'SJIS'))

    def __init__(self, view, parent=None):
        super().__init__(parent)
        self.view = view
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        head = QHBoxLayout()
        head.addWidget(label('DATA INSPECTOR', 'section'))
        head.addStretch(1)
        self.big = QCheckBox('Big-endian')
        self.big.toggled.connect(self.refresh)
        head.addWidget(self.big)
        layout.addLayout(head)
        self.table = fit_columns(enable_row_hover(QTableWidget(len(self.FIELDS), 2)))
        self.table.setHorizontalHeaderLabels(['Type', 'Value'])
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        for row, (name, _) in enumerate(self.FIELDS):
            item = QTableWidgetItem(name)
            item.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.table.setItem(row, 0, item)
            self.table.setItem(row, 1, QTableWidgetItem(''))
        self.table.itemChanged.connect(self._edited)
        layout.addWidget(self.table, 3)
        layout.addWidget(label('BOOKMARKS', 'section'))
        self.marks = QListWidget()
        self.marks.itemActivated.connect(lambda item: view.move_to(item.data(Qt.ItemDataRole.UserRole)))
        layout.addWidget(self.marks, 2)
        self._updating = False

    def refresh(self):
        view, doc = self.view, self.view.doc
        data, offset = doc.data, view.cursor
        endian = '>' if self.big.isChecked() else '<'
        self._updating = True
        try:
            for row, (name, code) in enumerate(self.FIELDS):
                value = ''
                try:
                    if code is None:
                        value = f'{data[offset]:08b}' if offset < len(data) else ''
                    elif code == 'U24':
                        raw = bytes(data[offset:offset + 3])
                        value = str(int.from_bytes(raw, 'big' if endian == '>' else 'little')) if len(raw) == 3 else ''
                    elif code == 'SJIS':
                        raw = bytes(data[offset:offset + 2])
                        lead = raw[:1]
                        if lead and (0x81 <= lead[0] <= 0x9f or 0xe0 <= lead[0] <= 0xfc) and len(raw) == 2:
                            value = raw.decode('cp932', errors='replace') + f'  ({raw.hex(" ").upper()})'
                        elif lead:
                            value = lead.decode('cp932', errors='replace')
                    else:
                        size = struct.calcsize(code)
                        if offset + size <= len(data):
                            number = struct.unpack_from(endian + code, data, offset)[0]
                            value = f'{number:.7g}' if code in 'fd' else str(number)
                except Exception:
                    value = ''
                item = self.table.item(row, 1)
                item.setText(value)
                editable = not doc.readonly and code not in (None, 'SJIS') and value != ''
                item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable |
                              (Qt.ItemFlag.ItemIsEditable if editable else Qt.ItemFlag.NoItemFlags))
        finally:
            self._updating = False
        self.marks.clear()
        for start, (length, note) in sorted(doc.bookmarks.items()):
            item = QListWidgetItem(f'{start:08X}  ({length})  {note}')
            item.setData(Qt.ItemDataRole.UserRole, start)
            self.marks.addItem(item)

    def _edited(self, item):
        if self._updating or item.column() != 1:
            return
        name, code = self.FIELDS[item.row()]
        endian = '>' if self.big.isChecked() else '<'
        text = item.text().strip()
        try:
            if code == 'U24':
                number = int(text, 0)
                raw = number.to_bytes(3, 'big' if endian == '>' else 'little')
            elif code in 'fd':
                raw = struct.pack(endian + code, float(text))
            else:
                raw = struct.pack(endian + code, int(text, 0))
        except (ValueError, struct.error, OverflowError):
            self.view.message.emit(f'“{text}” is not a valid {name}.')
            self.refresh()
            return
        offset = self.view.cursor
        if self.view._edit(lambda: self.view.doc.overwrite(offset, raw)):
            self.view.viewport().update()
        self.refresh()


class FindBar(QWidget):
    def __init__(self, editor, parent=None):
        super().__init__(parent)
        self.editor = editor
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self.mode = QComboBox()
        self.mode.addItems(['Hex', 'Text'])
        self.query = QLineEdit()
        self.query.setPlaceholderText('Find: 82 60 ?? 00  or text')
        self.query.returnPressed.connect(lambda: self.find())
        self.replacement = QLineEdit()
        self.replacement.setPlaceholderText('Replace with')
        self.case = QCheckBox('Match case')
        self.case.setChecked(True)
        self.width = QCheckBox('Either width')
        self.width.setToolTip('Also match the full-width / half-width form of the text (Ａ ↔ A)')
        for widget in (self.mode, self.query):
            layout.addWidget(widget)
        layout.addWidget(tool_button('chevron-left', 'Previous (Shift+F3)', lambda: self.find(backwards=True)))
        layout.addWidget(tool_button('chevron-right', 'Next (F3)', lambda: self.find()))
        layout.addWidget(button('All', clicked=self.find_all, tooltip='Highlight every match'))
        layout.addWidget(self.case)
        layout.addWidget(self.width)
        layout.addWidget(self.replacement)
        layout.addWidget(button('Replace', clicked=self.replace_one))
        layout.addWidget(button('Replace all', clicked=self.replace_all))
        close = tool_button('x', 'Close (Esc)', self.close_bar)
        close.setProperty('dismiss', 'true')    # (flat, as the pop-up messages' close: theme)
        layout.addWidget(close)
        self.query.installEventFilter(self)

    def eventFilter(self, obj, event):
        from PyQt6.QtCore import QEvent
        if event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
            self.close_bar()
            return True
        return super().eventFilter(obj, event)

    def close_bar(self):
        self.hide()
        self.editor.view.highlights = []
        self.editor.view.viewport().update()
        self.editor.view.setFocus()

    def pattern(self, text=None):
        text = self.query.text() if text is None else text
        view = self.editor.view
        if self.mode.currentText() == 'Hex':
            return HexDocument.parse_hex(text)[1]
        return HexDocument.text_pattern(view.convert_typed(text) if not self.width.isChecked() else text, view.encoding,
                                        ignore_case=not self.case.isChecked(), either_width=self.width.isChecked())

    def _replacement_bytes(self):
        text = self.replacement.text()
        if self.mode.currentText() == 'Hex':
            literal, _ = HexDocument.parse_hex(text) if text.strip() else (b'', None)
            if literal is None:
                raise ValueError('The replacement cannot contain wildcards.')
            return literal
        return self.editor.view.convert_typed(text).encode(self.editor.view.encoding)

    def find(self, backwards=False):
        view = self.editor.view
        try:
            pattern = self.pattern()
        except ValueError as exc:
            self.editor.say(str(exc))
            return None
        selection = view.selection()
        start = (selection[0] if selection else view.cursor) if backwards else (
            selection[0] + 1 if selection else view.cursor)
        found = view.doc.find(pattern, start, backwards=backwards)
        if not found:
            self.editor.say('No match.')
            return None
        offset, length = found
        view.move_to(offset, length=length)
        self.editor.say(f'Match at {offset:08X}.')
        return found

    def find_all(self):
        view = self.editor.view
        try:
            matches = view.doc.find_all(self.pattern())
        except ValueError as exc:
            self.editor.say(str(exc))
            return
        view.highlights = matches
        view.viewport().update()
        self.editor.say(f'{len(matches):,} match(es).' + (' Showing the first 100,000.' if len(matches) >= 100000 else ''))
        if matches:
            view.move_to(matches[0][0], length=matches[0][1])

    def replace_one(self):
        view = self.editor.view
        selection = view.selection()
        try:
            data = self._replacement_bytes()
            pattern = self.pattern()
        except (ValueError, UnicodeEncodeError) as exc:
            self.editor.say(str(exc))
            return
        if selection and pattern.fullmatch(bytes(view.doc.data[selection[0]:selection[1]])):
            if view._edit(lambda: view.doc.replace(selection[0], selection[1] - selection[0], data)):
                view.move_to(selection[0] + len(data))
        self.find()

    def replace_all(self):
        view = self.editor.view
        try:
            count = view.doc.replace_all(self.pattern(), self._replacement_bytes())
        except (ValueError, UnicodeEncodeError) as exc:
            self.editor.say(str(exc))
            return
        view._metrics()
        view.modified.emit()
        self.editor.say(f'Replaced {count:,} match(es) (one undo step).')


class HexEditor(QWidget):
    """A complete editor for one document: toolbar, find bar, view, inspector, status."""

    def __init__(self, document, *, on_apply=None, path=None, compact=False, parent=None):
        super().__init__(parent)
        self.on_apply = on_apply
        self.path = path
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.view = HexView(document, compact=compact)
        bar = QHBoxLayout()
        bar.setSpacing(6)
        self.mode_button = button('Overwrite', checkable=True, tooltip='Insert / overwrite (Insert key)')
        self.mode_button.toggled.connect(self.set_insert)
        self.lock = QCheckBox('Lock size')
        self.lock.setToolTip('Prevent inserting or deleting bytes (keeps every following offset in place)')
        self.lock.setChecked(document.size_locked)
        self.lock.toggled.connect(self.set_lock)
        self.encoding = QComboBox()
        self.encoding.addItems(list(ENCODINGS))
        self.encoding.currentTextChanged.connect(lambda name: self.view.set_encoding(ENCODINGS[name]))
        self.typed = QComboBox()
        self.typed.addItems(['Typed as entered', 'Typed full width', 'Typed half width'])
        self.typed.setToolTip('Convert characters typed or pasted into the text column: ASCII ↔ full-width Shift-JIS')
        self.typed.currentIndexChanged.connect(lambda i: setattr(self.view, 'typed_width', ('keep', 'full', 'half')[i]))
        self.columns = QComboBox()
        self.columns.addItems(['8', '16', '32'])
        self.columns.setCurrentText('16')
        self.columns.currentTextChanged.connect(lambda v: self.view.set_bytes_per_row(int(v)))
        self.undo_button = tool_button('undo', 'Undo (Ctrl+Z)', self.view.undo)
        self.redo_button = tool_button('redo', 'Redo (Ctrl+Y)', self.view.redo)
        for widget in (self.undo_button, self.redo_button, self.mode_button, self.lock, label('Text', 'faint'),
                       self.encoding, self.typed, label('Row', 'faint'), self.columns):
            bar.addWidget(widget)
        bar.addStretch(1)
        bar.addWidget(tool_button('search', 'Find / replace (Ctrl+F)', self.show_find))
        bar.addWidget(tool_button('arrow-right', 'Go to offset (Ctrl+G)', self.view.goto_dialog))
        bar.addWidget(tool_button('bookmark', 'Toggle bookmark (Ctrl+D)', self.view.toggle_bookmark))
        self.save_button = button('Save as…', 'save', clicked=self.save_as)
        bar.addWidget(self.save_button)
        self.apply_button = button('Apply to project', 'check', variant='primary', clicked=self.apply)
        bar.addWidget(self.apply_button)
        layout.addLayout(bar)
        self.apply_button.setVisible(on_apply is not None)  # once parented, or it would flash as a window
        self.find_bar = FindBar(self)
        self.find_bar.hide()
        layout.addWidget(self.find_bar)
        split = QSplitter()
        split.addWidget(self.view)
        self.inspector = Inspector(self.view)
        split.addWidget(self.inspector)
        split.setStretchFactor(0, 4)
        split.setStretchFactor(1, 1)
        split.setSizes([900, 280])
        layout.addWidget(split, 1)
        self.status = label('', 'faint')
        layout.addWidget(self.status)
        self.view.cursor_changed.connect(self.refresh)
        self.view.modified.connect(self.refresh)
        self.view.message.connect(self.say)
        self.view.find_requested.connect(self.show_find)
        if document.readonly:
            for widget in (self.mode_button, self.lock, self.undo_button, self.redo_button, self.typed):
                widget.setEnabled(False)
        self.refresh()

    @property
    def doc(self):
        return self.view.doc

    def set_insert(self, on):
        self.view.insert_mode = on
        self.mode_button.setText('Insert' if on else 'Overwrite')
        self.view.viewport().update()
        self.refresh()

    def set_lock(self, on):
        self.doc.size_locked = on
        if on and self.view.insert_mode:
            self.mode_button.setChecked(False)
        self.mode_button.setEnabled(not on and not self.doc.readonly)
        self.refresh()

    def show_find(self):
        self.find_bar.show()
        self.find_bar.query.setFocus()
        self.find_bar.query.selectAll()

    def say(self, text):
        self.status.setText(text)

    def refresh(self):
        view, doc = self.view, self.doc
        if self.view.insert_mode != self.mode_button.isChecked():
            self.mode_button.blockSignals(True)
            self.mode_button.setChecked(view.insert_mode)
            self.mode_button.setText('Insert' if view.insert_mode else 'Overwrite')
            self.mode_button.blockSignals(False)
        self.mode_button.setEnabled(not doc.size_locked and not doc.readonly)
        selection = view.selection()
        parts = [f'Offset {view.cursor:08X} ({view.cursor:,})']
        if selection:
            parts.append(f'Selected {selection[1] - selection[0]:,} bytes ({selection[0]:X}–{selection[1] - 1:X})')
        parts.append(f'Size {len(doc):,}' + (f' (was {len(doc.original):,})' if doc.size_changed else ''))
        parts.append('Read-only' if doc.readonly else ('Insert' if view.insert_mode else 'Overwrite'))
        if doc.dirty:
            parts.append('Modified')
        self.status.setText('   ·   '.join(parts))
        self.undo_button.setEnabled(bool(doc.undo_stack) and not doc.readonly)
        self.redo_button.setEnabled(bool(doc.redo_stack) and not doc.readonly)
        self.apply_button.setEnabled(doc.dirty)
        self.inspector.refresh()

    def apply(self):
        if not self.on_apply or not self.doc.dirty:
            return True
        doc = self.doc
        if doc.size_changed and doc.size_locked is False:
            pass
        try:
            ok = self.on_apply(doc.to_bytes())
        except Exception as exc:
            self.say(f'Could not apply: {exc}')
            return False
        if ok is not False:
            doc.mark_saved()
            self.refresh()
            self.say('Applied to the project.')
            return True
        return False

    def save_as(self):
        suggested = self.path or self.doc.name or 'data.bin'
        path, _ = QFileDialog.getSaveFileName(self, 'Save Bytes As', suggested, 'All files (*.*)')
        if not path:
            return
        Path(path).write_bytes(self.doc.to_bytes())
        if self.on_apply is None:
            self.doc.mark_saved()
            self.path = path
        self.say(f'Saved {len(self.doc):,} bytes to {path}')
        self.refresh()


class HexPage(Page):
    title = 'Hex Editor'

    def __init__(self, window):
        super().__init__(window)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 14, 20, 16)
        layout.setSpacing(10)
        top = QHBoxLayout()
        top.addWidget(button('Open file…', 'folder-open', clicked=self.open_file))
        top.addStretch(1)
        self.hint = label('Tip: open archive entries from Files → right-click → Hex editor.', 'faint')
        top.addWidget(self.hint)
        layout.addLayout(top)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.tabBar().setProperty('document', 'true')
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.empty = EmptyState('binary', 'No File Open', 'Open any file, or open an ISO file or archive entry from '
                                'Files. Entries can be patched and applied straight back into the project.',
                                actions=[button('Open file…', 'folder-open', clicked=self.open_file)])
        layout.addWidget(self.tabs, 1)
        layout.addWidget(self.empty, 1)
        self._sync()

    def _sync(self):
        has = self.tabs.count() > 0
        self.tabs.setVisible(has)
        self.empty.setVisible(not has)

    def header_subtitle(self):
        editor = self.tabs.currentWidget() if self.tabs.count() else None
        return editor.doc.name if editor else 'Inspect and patch any file or archive entry'

    def on_show(self, data=None, name='', readonly=False, offset=0, on_apply=None, size_locked=None, path=None, **kwargs):
        if data is not None:
            self.open_data(data, name, readonly=readonly, offset=offset, on_apply=on_apply,
                           size_locked=on_apply is not None if size_locked is None else size_locked, path=path)
        self._sync()

    def open_data(self, data, name, *, readonly=False, offset=0, on_apply=None, size_locked=False, path=None):
        document = HexDocument(data, name=name, readonly=readonly, size_locked=size_locked)
        editor = HexEditor(document, on_apply=on_apply, path=path)
        editor.view.modified.connect(lambda e=editor: self._title(e))
        index = self.tabs.addTab(editor, name)
        self.tabs.setTabToolTip(index, path or name)
        self.tabs.setCurrentIndex(index)
        if offset:
            editor.view.move_to(offset)
        editor.view.setFocus()
        self._sync()
        self.window.refresh_header()
        return editor

    def _title(self, editor):
        index = self.tabs.indexOf(editor)
        if index >= 0:
            self.tabs.setTabText(index, editor.doc.name + (' •' if editor.doc.dirty else ''))

    def open_file(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Open File in Hex Editor', '', 'All files (*.*)')
        if not path:
            return
        size = Path(path).stat().st_size
        if size > MAX_FILE:
            self.window.error('Hex Editor', f'{Path(path).name} is {size / 2**20:,.0f} MB. Files up to 256 MB can be '
                              'opened; open archive entries from Files instead of whole archives.')
            return
        self.open_data(Path(path).read_bytes(), Path(path).name, path=path)

    def close_tab(self, index):
        editor = self.tabs.widget(index)
        if editor.doc.dirty and not editor.doc.readonly:
            choices = ('Apply', "Don't apply", 'Cancel') if editor.on_apply else ('Save as…', 'Discard', 'Cancel')
            choice = self.window.ask('Unsaved Bytes', f'{editor.doc.name} has unsaved edits.', choices)
            if choice == 2:
                return
            if choice == 0 and not (editor.apply() if editor.on_apply else editor.save_as() or not editor.doc.dirty):
                return
        self.tabs.removeTab(index)
        editor.deleteLater()
        self._sync()
        self.window.refresh_header()

    def has_pending(self):
        return any(self.tabs.widget(i).on_apply and self.tabs.widget(i).doc.dirty for i in range(self.tabs.count()))

    def apply_pending(self):
        for i in range(self.tabs.count()):
            editor = self.tabs.widget(i)
            if editor.on_apply and editor.doc.dirty and not editor.apply():
                self.tabs.setCurrentIndex(i)
                return False
        return True

    def discard_pending(self):
        for i in reversed(range(self.tabs.count())):
            if self.tabs.widget(i).on_apply:
                self.tabs.removeTab(i)
        self._sync()

    def on_project_closed(self):
        self.discard_pending()
