"""Inspect and forget remembered appearance recipes."""
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QDialog,QHBoxLayout,QHeaderView,QTreeWidget,QTreeWidgetItem,QVBoxLayout
from koctool.model import koc1_appearance_memory as memory
from koctool.qt.widgets import button,label


def show_corrections(parent):
    dialog=QDialog(parent);dialog.setWindowTitle('Saved KOC1 appearance corrections');dialog.resize(760,470)
    outer=QVBoxLayout(dialog)
    outer.addWidget(label('Saved appearance corrections','h2'))
    outer.addWidget(label('Replacement parts are reused when compatible. Colours and other adjustments follow '
                          'the matching source appearance. Removing a recipe stops its automatic reuse.',wrap=True))
    tree=QTreeWidget();tree.setHeaderLabels(['Source wrestler / appearance','Game','Parts','Colours / other'])
    tree.setRootIsDecorated(False);tree.header().setSectionResizeMode(0,QHeaderView.ResizeMode.Stretch)
    outer.addWidget(tree,1)
    store=memory.load()
    def refresh():
        tree.clear()
        for key,rule in store['rules'].items():
            source=rule['source']
            item=QTreeWidgetItem([f'{source["name"]} · attire {source["attire"]}',
                                 'Green' if source['game']=='SLPM_652.06' else 'Red',
                                 str(len(rule['parts'])),str(len(rule['palettes'])+len(rule['attrs']))])
            item.setData(0,Qt.ItemDataRole.UserRole,key);tree.addTopLevelItem(item)
        remove.setEnabled(tree.topLevelItemCount()>0)
        if tree.topLevelItemCount():tree.setCurrentItem(tree.topLevelItem(0))
    def forget():
        item=tree.currentItem()
        if item is None:return
        import copy
        updated=copy.deepcopy(store)
        memory.remove(updated,item.data(0,Qt.ItemDataRole.UserRole))
        try:memory.save(updated)
        except (OSError,ValueError) as exc:
            parent.page.window.error('Saved corrections',str(exc));return
        store.clear();store.update(updated);refresh()
        parent.invalidate_full()
    actions=QHBoxLayout();remove=button('Forget selected',clicked=forget)
    actions.addWidget(remove);actions.addStretch(1);actions.addWidget(button('Close',clicked=dialog.accept))
    outer.addLayout(actions);refresh()
    dialog.exec();dialog.deleteLater()
