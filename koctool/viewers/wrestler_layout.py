"""Section navigation for the Wrestler Editor; no game-format logic here."""
import tkinter as tk
from tkinter import ttk,font
from koctool.viewers.EditModeViewer import PartViewport, ScrollFrame
from koctool.ui.theme import (TITLE_FONT, SECTION_FONT, SUBHEADING_FONT, EDITOR_GAP,
    NAV_BUTTON_PADDING, NAV_BUTTON_GAP, SELECTION_FONT, BODY_PADDING, FIELD_LABEL_WIDTH, NAV_RAIL_WIDTH)
from koctool.ui.status_bar import StatusBar

SECTIONS=('PROFILE','APPEARANCE','SKILL','PARAMETER','MOVES','COM LOGIC')


def section_button_text(name):
    return 'COM Logic' if name=='COM LOGIC' else name.title()


from koctool.ui.editor_header import editor_header

def category_rail_width(widget):
    # Fit the longest native Red/Green label (19 full-width characters),
    # including button padding and the scrollbar. Use the same font-based
    # width for both rails in every game, independent of the current record.
    measure=font.nametofont('TkDefaultFont',root=widget).measure
    return max(measure('Ｍ'*20),measure('0'*40))+60

def build(editor):
    e=editor;w=e.window
    w.title('King of Colosseum Tool: Wrestler Editor')
    e.current_key=None;e.records=None;e.profile_dirty=False
    e._loading_fields=False;e._building_tree=False;e.active_section='PROFILE'
    e._preview_split=.60
    e.profile_vars={};e.part_choices={};e.part_rows={};e.detail_vars={}
    e.palette_controls={};e.card_palette_controls={};e._frame_needed=True
    e.game_name=tk.StringVar(w,'Reading project…')
    e.header,e.save_button,e.refresh_button=editor_header(w,'WRESTLER EDIT',e.game_name,e.save_to_memory,e.reset)
    choose=ttk.LabelFrame(w,text='Select Wrestler',padding=(10,6));choose.pack(fill='x',padx=10,pady=(0,10))
    choose.columnconfigure(1,weight=1)
    ttk.Label(choose,text='Promotion').grid(row=0,column=0,sticky='w',padx=(0,6),pady=(0,6))
    e.promotion_box=ttk.Combobox(choose,state='readonly',width=60)
    e.promotion_box.grid(row=0,column=1,columnspan=3,sticky='ew',pady=(0,6))
    e.promotion_box.bind('<<ComboboxSelected>>',e._promotion_selected)
    ttk.Label(choose,text='Wrestler').grid(row=1,column=0,sticky='w',padx=(0,6))
    e.wrestler_box=ttk.Combobox(choose,state='readonly',width=35);e.wrestler_box.grid(row=1,column=1,sticky='ew')
    e.wrestler_box.bind('<<ComboboxSelected>>',e._wrestler_selected)
    ttk.Label(choose,text='Appearance').grid(row=1,column=2,sticky='w',padx=(18,6))
    e.appearance_box=ttk.Combobox(choose,state='readonly',width=13);e.appearance_box.grid(row=1,column=3,sticky='e')
    e.appearance_box.bind('<<ComboboxSelected>>',e._appearance_selected)
    e.roster_actions=ttk.Frame(choose);e.roster_actions.grid(row=2,column=0,columnspan=4,sticky='e',pady=(6,0))
    e.create_wrestler_button=ttk.Button(e.roster_actions,text='Create New Wrestler...',command=lambda:e.add_wrestler_record('create'));e.create_wrestler_button.pack(side='left',padx=6)
    e.copy_roster_button=ttk.Button(e.roster_actions,text='Copy to Normal Roster...',command=lambda:e.add_wrestler_record('copy'),state='disabled');e.copy_roster_button.pack(side='left',padx=6)
    e.add_attire_button=ttk.Button(e.roster_actions,text='Add Attire...',command=lambda:e.add_wrestler_record('attire'),state='disabled');e.add_attire_button.pack(side='left')
    from koctool.viewers.wrestler_import_dialog import open_wrestler_import
    e.import_wrestler_button=ttk.Button(e.roster_actions,text='Import Wrestler...',command=lambda:open_wrestler_import(e));e.import_wrestler_button.pack(side='left',padx=6,before=e.add_attire_button)
    def delete_selected():
        row=e.records.by_key.get(e.current_key) if e.records else None
        if row is not None:
            from koctool.viewers.wrestler_delete import delete_wrestler
            delete_wrestler(e,row.appearance.file,row.appearance.roster)
    e.delete_wrestler_button=ttk.Button(e.roster_actions,text='Delete Wrestler',command=delete_selected,state='disabled');e.delete_wrestler_button.pack(side='left',padx=6)
    e.whole=tk.BooleanVar(w,True);e.status=tk.StringVar(w,'')
    e.status_bar=StatusBar(w,textvariable=e.status);e.status_bar.pack(side='bottom',fill='x')
    body=ttk.Frame(w,padding=BODY_PADDING);body.pack(fill='both',expand=True)
    side=ttk.Frame(body,width=NAV_RAIL_WIDTH,padding=(0,EDITOR_GAP,0,0));side.pack(side='left',fill='y',padx=(0,EDITOR_GAP));side.pack_propagate(False)
    e.section_buttons={}
    for name in SECTIONS:
        button=ttk.Button(side,text=section_button_text(name),command=lambda n=name:e.show_section(n),padding=NAV_BUTTON_PADDING)
        button.pack(fill='x',pady=NAV_BUTTON_GAP);e.section_buttons[name]=button
    content=ttk.Frame(body);content.pack(side='left',fill='both',expand=True)
    e.title=tk.StringVar(w,'Select a wrestler or template')
    ttk.Label(content,textvariable=e.title,font=SELECTION_FONT).pack(fill='x',pady=(0,8))
    e.pages={};e.section_scrolls={};e.preview_panes={};e.section_headings={}
    e.edit_points_total=tk.StringVar(w,'');e.points_footers={};e._skill_modes={}
    stage=ttk.Frame(content);stage.pack(fill='both',expand=True)
    for name in SECTIONS:
        page=ttk.Frame(stage);e.pages[name]=page
        if name!='APPEARANCE':
            heading=ttk.Label(page,text=name,font=SECTION_FONT);heading.pack(anchor='w',pady=(0,12));e.section_headings[name]=heading
            if name in ('PROFILE','MOVES'):
                profile_panes=ttk.Panedwindow(page,orient='horizontal');profile_panes.pack(fill='both',expand=True)
                e.preview_panes[name]=profile_panes
                form=ttk.Frame(profile_panes,width=700);profile_panes.add(form,weight=3)
                host=ttk.Frame(profile_panes,width=440);profile_panes.add(host,weight=2)
                if name=='PROFILE':e.profile_preview_host=host
                else:e.moves_preview_host=host
            else:form=page
            if name in ('SKILL','PARAMETER'):
                footer=ttk.Frame(page,padding=(6,10));e.points_footers[name]=footer
                ttk.Label(footer,text='Total Edit Points',font=SUBHEADING_FONT).pack(side='left')
                ttk.Entry(footer,textvariable=e.edit_points_total,state='readonly',justify='center',width=16).pack(side='right')
            scroll=ScrollFrame(form,stretch=name in ('MOVES','COM LOGIC'));scroll.pack(fill='both',expand=True);e.section_scrolls[name]=scroll
    e.profile_page=e.pages['PROFILE'];e.profile_scroll=e.section_scrolls['PROFILE']
    appearance=e.pages['APPEARANCE']
    e.configuration=tk.StringVar(w,'')
    heading=ttk.Label(appearance,text='APPEARANCE',font=SECTION_FONT);heading.pack(anchor='w',pady=(0,12));e.section_headings['APPEARANCE']=heading
    panes=ttk.Panedwindow(appearance,orient='horizontal');panes.pack(fill='both',expand=True)
    e.preview_panes['APPEARANCE']=panes
    controls=ttk.Frame(panes,width=700);panes.add(controls,weight=3)
    e.appearance_preview_host=ttk.Frame(panes,width=440);panes.add(e.appearance_preview_host,weight=2)
    # One GPU viewport, shared by Profile, Appearance and Moves without rebuilding it.
    preview=ttk.Frame(stage);e.preview_panel=preview
    preview.pack(in_=e.profile_preview_host,fill='both',expand=True)
    e.tabs=ttk.Notebook(controls);e.tabs.pack(fill='both',expand=True)
    e.match_page=ttk.Frame(e.tabs);e.entrance_page=ttk.Frame(e.tabs)
    for page,name in ((e.match_page,'Match'),(e.entrance_page,'Entrance')):e.tabs.add(page,text=name)
    e.part_scroll=ScrollFrame(e.match_page);e.part_scroll.pack(fill='both',expand=True)
    e.entrance_scroll=ScrollFrame(e.entrance_page);e.entrance_scroll.pack(fill='both',expand=True)
    e.tabs.bind('<<NotebookTabChanged>>',e._appearance_tab_changed)
    e.ignore_alpha=tk.BooleanVar(w,False)
    # Retain the renderer's internal visibility model without exposing its
    # archive-inspection controls in the wrestler editor.
    layers=ttk.Frame(preview)
    e.model_host=ttk.Frame(preview);e.model_host.pack(fill='both',expand=True)
    e.viewer=PartViewport(e.model_host,layers,controls=True);e.viewer.character_preview=True
    # The shared preview lifecycle uses this unmounted state control.
    e.import_button=ttk.Button(w,command=e.open_import)
    e.record_source=tk.StringVar(w,'')
    for name,pane in e.preview_panes.items():
        def resized(event,n=name,p=pane):
            if e.active_section!=n or not hasattr(e,'_preview_split') or event.width<=1:return
            position=round(e._preview_split*event.width)
            if p.sashpos(0)!=position:p.sashpos(0,position)
        def remember(event,n=name,p=pane):
            if e.active_section==n and p.winfo_width()>1:e._preview_split=p.sashpos(0)/p.winfo_width()
        pane.bind('<Configure>',resized,add='+');pane.bind('<ButtonRelease-1>',remember,add='+')
    e.pages['PROFILE'].pack(fill='both',expand=True)
    e.section_buttons['PROFILE'].state(['pressed'])
