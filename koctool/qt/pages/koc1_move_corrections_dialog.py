"""View and remove saved manual move pairs and attire-specific movesets."""
import copy
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QDialog,QHBoxLayout,QHeaderView,QTreeWidget,QTreeWidgetItem,QVBoxLayout
from koctool.model import koc1_move_memory as memory
from koctool.qt.widgets import button,label
from koctool.qt.pages.porter_common import hover


def show_corrections(parent):
    dialog=QDialog(parent);dialog.setWindowTitle('Saved KOC1 move corrections');dialog.resize(850,480)
    outer=QVBoxLayout(dialog)
    outer.addWidget(label('Saved move corrections','h2'))
    outer.addWidget(label('Manual move matches are reused for the same KOC1 move and compatible grapple setup. '
                          'Pasted complete movesets stay specific to the source wrestler and attire.',wrap=True))
    tree=QTreeWidget();tree.setHeaderLabels(['KOC1 move / wrestler','Saved decision','Situation / attire'])
    tree.setRootIsDecorated(False)
    for i in range(3):tree.header().setSectionResizeMode(i,QHeaderView.ResizeMode.Stretch)
    outer.addWidget(tree,1);store=memory.load()
    def refresh():
        tree.clear()
        for kind in ('rules','sets'):
            for key,rule in store[kind].items():
                source=rule['source'];game='Green' if source['game']=='SLPM_652.06' else 'Red'
                texts=([rule['source_move'],rule['target'],f'{game} · {rule["situation"]}'] if kind=='rules' else
                       [source['name'],'Complete reviewed moveset',f'{game} · attire {source["attire"]}'])
                item=QTreeWidgetItem(texts);item.setData(0,Qt.ItemDataRole.UserRole,(kind,key))
                for c,text in enumerate(texts):item.setToolTip(c,hover(text))
                tree.addTopLevelItem(item)
        remove.setEnabled(tree.topLevelItemCount()>0)
        if tree.topLevelItemCount():tree.setCurrentItem(tree.topLevelItem(0))
    def forget():
        item=tree.currentItem()
        if item is None:return
        kind,key=item.data(0,Qt.ItemDataRole.UserRole);updated=copy.deepcopy(store)
        updated[kind].pop(key,None)
        if kind=='sets':updated['origins']={k:v for k,v in updated['origins'].items() if v['key']!=key}
        try:memory.save(updated)
        except (OSError,ValueError) as exc:parent.page.window.error('Saved move corrections',str(exc));return
        store.clear();store.update(updated);refresh()
        # Rebuilding explicitly discards the cached copy of the old preference.
        if hasattr(parent,'invalidate_full'):parent.invalidate_full()
        else:parent.build_review()
    actions=QHBoxLayout();remove=button('Forget selected',clicked=forget)
    actions.addWidget(remove);actions.addStretch(1);actions.addWidget(button('Close',clicked=dialog.accept))
    outer.addLayout(actions);refresh();dialog.exec();dialog.deleteLater()
