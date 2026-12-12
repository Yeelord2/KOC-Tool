"""Drag parts within one native Edit Mode subgroup."""
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QComboBox, QHeaderView, QTreeWidgetItem

from koctool.model.head_order import part_order_groups, part_order_group
from koctool.qt.pages.catalogue_text import display, fold
from koctool.qt.pages.promotion_widgets import ID_ROLE, ReorderTree
from koctool.qt.pages.wrestler_dialogs import DialogBase
from koctool.qt.widgets import SearchField, label


class PartOrderDialog(DialogBase):
    def __init__(self, panel, initial_order):
        title = dict(panel.entries).get(panel.cat,panel.title)
        if len(panel.entries)>1:title = panel.title.title() + ': ' + title
        super().__init__(panel.page, 'Reorder ' + title,
                         'Drag entries into the order you want in game. Pinned entries keep their place.')
        self.resize(640, 650)
        self.panel = panel
        self.rows = panel.assets.category(panel.cat)
        self.groups, self.movable = part_order_groups(panel.assets.text.data, self.rows, panel.cat)
        self.initial_order = tuple(initial_order)
        self.order = list(initial_order)
        self.category = QComboBox()
        self.category.setAccessibleName('Part category')
        for group, indices in self.groups.items():
            index = indices[0]
            self.category.addItem(panel.category_name(index, self.rows[index]), group)
        self.layout_.addWidget(self.category)
        self.search = SearchField('Find a name or ID in this list')
        self.search.textChanged.connect(self.find_part)
        self.layout_.addWidget(self.search)
        self.tree = ReorderTree(['ID', 'Name', ''], self)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.moved.connect(self.move_part)
        self.layout_.addWidget(self.tree, 1)
        self.layout_.addWidget(label('Choose Done, then Apply Changes to keep the new order.', 'muted', wrap=True))
        self.actions('Done', self.accept)
        selected = panel.current()
        if selected is not None:
            group_index = self.category.findData(part_order_group(panel.cat,self.rows[selected]))
            if group_index >= 0:
                self.category.setCurrentIndex(group_index)
        self.category.currentIndexChanged.connect(self.change_category)
        self.fill(selected)

    def change_category(self):
        self.search.clear()
        self.fill()

    def fill(self, selected=None):
        self.tree.clear()
        slots = self.groups.get(self.category.currentData(), ())
        for position in slots:
            index = self.order[position]
            name = display(self.panel.name(index)) or self.rows[index]['name']
            pinned = index not in self.movable
            item = QTreeWidgetItem([f'{self.rows[index]["source"]:04X}', name, 'Pinned' if pinned else ''])
            item.setData(0, ID_ROLE, index)
            flags = ReorderTree.item_flags()
            item.setFlags(flags & ~Qt.ItemFlag.ItemIsDragEnabled if pinned else flags)
            self.tree.addTopLevelItem(item)
            if index == selected:
                self.tree.setCurrentItem(item)
        if self.tree.currentItem() is not None:
            self.tree.scrollToItem(self.tree.currentItem())
        self.primary.setEnabled(tuple(self.order) != self.initial_order)

    def find_part(self, query):
        query = fold(query.strip())
        if query:
            for position in range(self.tree.topLevelItemCount()):
                item = self.tree.topLevelItem(position)
                if query in fold(item.text(1)) or query in item.text(0).casefold():
                    self.tree.setCurrentItem(item)
                    self.tree.scrollToItem(item)
                    break

    def move_part(self, source, target, after):
        slots = self.groups.get(self.category.currentData(), ())
        items = [self.order[slot] for slot in slots]
        if source == target or source not in items or target not in items or source not in self.movable:
            return
        boundary = items.index(target) + int(after)
        destination = sum(i in self.movable and i != source for i in items[:boundary])
        remaining = [i for i in items if i in self.movable and i != source]
        remaining.insert(destination, source)
        for slot, part in zip((slot for slot in slots if slot in self.movable), remaining):
            self.order[slot] = part
        self.fill(source)
