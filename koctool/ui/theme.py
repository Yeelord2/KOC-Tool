"""Shared native-control styling for application windows and dialogs."""
from tkinter import ttk, font

BODY_FONT='TkDefaultFont'
TITLE_FONT=('Segoe UI',16,'bold')
SECTION_FONT=('Segoe UI',14,'bold')
SUBHEADING_FONT=('Segoe UI',10,'bold')
WINDOW_PADDING=12
CONTROL_GAP=8
BUTTON_PADDING=(8,3)
EDITOR_GAP=WINDOW_PADDING
NAV_BUTTON_PADDING=(12,12)
NAV_BUTTON_GAP=(0,EDITOR_GAP)
NAV_RAIL_PADDING=(EDITOR_GAP,EDITOR_GAP,EDITOR_GAP,0)
# Primary rails already receive their left inset from the window body.
PRIMARY_RAIL_PADDING=(0,EDITOR_GAP,EDITOR_GAP,0)
BODY_PADDING=(WINDOW_PADDING,0,WINDOW_PADDING,WINDOW_PADDING)
NAV_RAIL_WIDTH=185
FIELD_LABEL_WIDTH=26
SELECTION_FONT=SUBHEADING_FONT
ROW_FOREGROUND='#202020'
EDIT_CHANGED='#fff2a8'
EDIT_SAVED='#c9edca'
HIDDEN_DEFAULT='#ffe2b8'
HIDDEN_CHANGED='#ffa040'
HIDDEN_SAVED='#91c592'
ERROR_FOREGROUND='#b02020'
ADAPT_FOREGROUND='#a05000'


def install_theme(widget):
    root=widget._root()
    if getattr(root,'_koc_theme_installed',False):return
    root._koc_theme_installed=True
    from .text_context_menu import install
    install(root)
    # Set the named native fonts; a global *Font option would override the
    # larger ttk heading styles and shrink titles to body text.
    for name in ('TkDefaultFont','TkTextFont','TkMenuFont','TkHeadingFont','TkCaptionFont','TkTooltipFont'):
        font.nametofont(name,root=root).configure(family='Segoe UI',size=9)
    style=ttk.Style(root)
    style.configure('.',font=BODY_FONT)
    style.configure('TButton',padding=BUTTON_PADDING)
    style.configure('Action.TButton',width=12,padding=BUTTON_PADDING)
    style.configure('TLabel',anchor='w')
    for control in ('TEntry','TCombobox','TSpinbox'):
        style.configure(control,padding=(3,3))
    # Vista's native spin arrows stay at their tiny system height even when
    # the text field grows. Size both halves with the font and reserve their
    # own column so they meet in the middle without covering the value.
    for direction in ('up','down'):
        style.element_create(f'Koc.Spinbox.{direction}arrow','from','default',f'Spinbox.{direction}arrow')
    style.layout('TSpinbox',[
        ('Spinbox.field',{'sticky':'nswe','children':[
            ('null',{'side':'right','sticky':'ns','children':[
                ('Koc.Spinbox.uparrow',{'side':'top','sticky':'ew'}),
                ('Koc.Spinbox.downarrow',{'side':'bottom','sticky':'ew'})]}),
            ('Spinbox.padding',{'sticky':'nswe','children':[
                ('Spinbox.textarea',{'sticky':'nswe'})]})]})])
    style.configure('TSpinbox',arrowsize=font.nametofont(BODY_FONT,root=root).metrics('linespace')+1,
                    arrowcolor='#333333',background='#e1e1e1',borderwidth=1,relief='raised')
    style.map('TSpinbox',arrowcolor=[('disabled','#999999')],
              background=[('pressed','#cce4f7'),('active','#e5f1fb')])
    style.configure('TNotebook.Tab',padding=(10,4))
    style.configure('Treeview',rowheight=font.nametofont(BODY_FONT,root=root).metrics('linespace')+6)
    style.configure('Treeview.Heading',font=BODY_FONT)
    style.configure('Title.TLabel',font=TITLE_FONT)
    style.configure('Section.TLabel',font=SECTION_FONT)
    style.configure('Subheading.TLabel',font=SUBHEADING_FONT)
    style.configure('Status.TLabel',font=BODY_FONT,padding=0)
    style.configure('Status.TFrame',padding=0)
    root.configure(background=style.lookup('TFrame','background'))


def action_bar(parent):
    """Separate dialog actions from the compact information-only status bar."""
    bar=ttk.Frame(parent,padding=(WINDOW_PADDING,CONTROL_GAP))
    existing=[w for w in parent.pack_slaves() if not getattr(w,'_koc_status_bar',False)]
    bar.pack(side='bottom',fill='x',**({'before':existing[0]} if existing else {}))
    return bar


def zoom_controls(parent,zoom_out,reset,zoom_in):
    frame=ttk.Frame(parent)
    buttons=[]
    for label,command,width in (('−',zoom_out,3),('100%',reset,7),('+',zoom_in,3)):
        button=ttk.Button(frame,text=label,command=command,width=width)
        button.pack(side='left',padx=(CONTROL_GAP,0));buttons.append(button)
    return frame,buttons
