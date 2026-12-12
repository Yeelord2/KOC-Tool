"""Stored availability for editor tables, independent of project unlock overrides."""
from koctool.ui.theme import ROW_FOREGROUND,HIDDEN_DEFAULT,HIDDEN_CHANGED,HIDDEN_SAVED
from pathlib import Path
from koctool.model import game_unlocks

LABELS={1:'Always available',0:'Hidden',-1:'Game unlock'}
MARKS={1:'\u2611',0:'\u2610',-1:'\u25a3'}

def forced_unlocks(layout):
    e=layout.e;assets=e.assets;app=e.app
    replacement=app.replaced_files.get(assets.executable_key)
    window=getattr(app,'unlock_window',None)
    live=(window is not None and not window.closed and window.records is not None
          and window.project_iso==e.project_iso and not window.busy)
    values=frozenset(window.values) if live else None
    token=(id(assets.executable),id(replacement),values)
    cached=getattr(layout,'_unlock_status_cache',None)
    if cached is not None and cached[0]==token:return cached[1]
    exe=(replacement.data if hasattr(replacement,'data') else Path(replacement).read_bytes()
         if replacement else assets.executable)
    if values is None:values=game_unlocks.selected(exe,assets.profile)
    values=game_unlocks.effective_gates(exe,assets.profile,values)
    layout._unlock_status_cache=(token,values)
    return values

def effective_state(layout,model,flag,*,mask=None,ref=None):
    modern=layout.catalogue.modern
    state=model.state(flag,modern) if mask is None else model.state(mask,flag,modern)
    return state


def refresh_editor(source):
    e=getattr(source.app,'edit_mode_window',None)
    if e is None or e.closed or not e.assets or e.project_iso!=source.project_iso:return
    layout=getattr(e,'part_layout',None)
    if layout is None:return
    if layout.active in getattr(layout,'availability_pages',{}):layout.availability_pages[layout.active].refresh()
    elif layout.active in layout.part_lists:layout.part_lists[layout.active].refresh()
    elif layout.active=='HEADS':layout.head_order.refresh()


HIDDEN_COLORS={'hidden':HIDDEN_DEFAULT,'hidden_changed':HIDDEN_CHANGED,'hidden_saved':HIDDEN_SAVED}

def configure_hidden(tree):
    for tag,color in HIDDEN_COLORS.items():tree.tag_configure(tag,background=color,foreground=ROW_FOREGROUND)

def status_tags(hidden,changed=False,saved=False,*,prefix=''):
    if hidden:return ('hidden_changed' if changed else 'hidden_saved' if saved else 'hidden',)
    return (prefix+'changed',) if changed else (prefix+'saved',) if saved else ()
