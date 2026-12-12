"""Category navigation and inline editing for shared game text."""
from types import SimpleNamespace
import tkinter as tk
from koctool.ui.layout import batched_layout
from tkinter import ttk
from koctool.viewers.EditModeViewer import PartViewport
from koctool.viewers.part_text_rows import CatalogueRow as Row, CatalogueGroup as Group, CataloguePanel
from koctool.model.edit_text_catalogue import EditTextCatalogue
from koctool.model.wrestler_audio import catalogue_sound_id
from koctool.model.wrestler_appearance import (MATCH_LABELS, ENTRANCE_LABELS,
    ENTRANCE_EXTRA_LABELS, LEGACY_ENTRANCE_EXTRA_LABELS)
from koctool.model.editor_labels import (OFFENCE, DEFENCE, SKILLS, LEGACY_SKILLS,
    PARAMETER_HEADINGS, II_SKILL_OPTIONS, english_skill_text)
from koctool.projects.project_replacements import ArchiveEdit
from koctool.projects.file_replacement import FileReplacement
from koctool.viewers.wrestler_layout import section_button_text, editor_header, BODY_PADDING, NAV_BUTTON_PADDING, NAV_BUTTON_GAP
from koctool.ui.status_bar import StatusBar
from koctool.ui.theme import EDITOR_GAP

SECTIONS=('PROFILE','APPEARANCE','SKILL','PARAMETER','MOVES','COM LOGIC')
PROFILE_LABELS={'weight_class':'Weight Class','nationality':'Nationality','build':'Build',
    'fight_style':'Fighting Style','reversal_probability':'Reversal Style','reversal_moves':'Reversal Moves',
    'favourite_colour':'Favorite Color','popularity':'Popularity','voice1':'Voice 1','voice2':'Voice 2',
    'flip_name':'Change Common Name','separator':'Center Point'}
PROFILE_ORDER=tuple(PROFILE_LABELS)
IMAGE_NOTE='These settings are image labels in this game. They have no editable text record.'
NUMBER_NOTE='These are numeric settings, not stored names.'


class PartCatalogueLayout:
    sections=('HEADS',)+SECTIONS
    initial_section='HEADS'
    window_title='Edit Mode Editor'
    header_title='EDIT MODE EDITOR'

    def __init__(self,editor):
        self.e=editor;editor.part_layout=self
        self.catalogue=None;self.active=self.initial_section;self.panels=[];self.drafts={};self.part_lists={}
        self.individual_parts=(type(self) is PartCatalogueLayout and
            getattr(editor.app,'iso_reader',None) is not None)
        if self.individual_parts:
            from koctool.viewers.part_list_panel import part_sections
            self.part_sections=part_sections(editor.app.iso_reader.get_game_name()=='SLPM_656.02')
            self.sections=('WRESTLERS','PROMOTIONS','ARENAS','REFEREES')+('HEADS',)+tuple(name for name,_ in self.part_sections)+SECTIONS
            self.active='WRESTLERS'
        from koctool.model.part_row_changes import RowChanges
        self.row_changes=RowChanges();self.restore_refs=set()
        self.built=False;self.disposed=False
        self.preview_layout_job=None
        self._build()

    def _build(self):
        e=self.e;w=e.window
        w.title('King of Colosseum Tool: '+self.window_title)
        e.game_name=tk.StringVar(w,'Reading project…')
        e.header,e.save_button,e.refresh_button=editor_header(w,self.header_title,e.game_name,self.save,e.reset)
        e.whole=tk.BooleanVar(w,False);e.status=tk.StringVar(w,'')
        e.status_bar=StatusBar(w,textvariable=e.status);e.status_bar.pack(side='bottom',fill='x')
        body=ttk.Frame(w,padding=BODY_PADDING);body.pack(fill='both',expand=True)
        body.rowconfigure(1,weight=1);body.columnconfigure(1,weight=1)
        titlebar=ttk.Frame(body);titlebar.grid(row=0,column=1,sticky='ew')
        self.heading=ttk.Label(titlebar,text=self.active,style='Section.TLabel')
        self.heading.pack(anchor='w',pady=(0,12))
        side=ttk.Frame(body,width=185,padding=(0,EDITOR_GAP,0,0));side.grid(row=1,column=0,sticky='ns',padx=(0,EDITOR_GAP));side.pack_propagate(False)
        e.section_buttons={}
        from koctool.viewers.EditModeViewer import ScrollFrame
        rail=ScrollFrame(side,stretch=True,content_padding=0);rail.pack(fill='both',expand=True)
        navigation=rail.content
        for section in self.sections:
            if self.individual_parts and section=='HEADS':
                ttk.Label(navigation,text='Edit Mode Parts',font=('Segoe UI',10,'bold')).pack(anchor='w',padx=4,pady=(14,6))
            if section=='PROFILE':ttk.Separator(navigation,orient='horizontal').pack(fill='x',pady=(10,7))
            b=ttk.Button(navigation,text=section_button_text(section),command=lambda s=section:self.show(s),padding=NAV_BUTTON_PADDING)
            b.pack(fill='x',pady=NAV_BUTTON_GAP);e.section_buttons[section]=b;rail.bind_wheel(b)
            if self.individual_parts and section=='APPEARANCE':b.pack_forget()
        self.stage=ttk.Frame(body);self.stage.grid(row=1,column=1,sticky='nsew');e.pages={}
        self.titles={section:section for section in self.sections}
        e.detail_vars={}
        if 'APPEARANCE' not in self.sections:
            for section in self.sections:e.pages[section]=ttk.Frame(self.stage)
            e.pages[self.active].pack(fill='both',expand=True);e.section_buttons[self.active].state(['pressed'])
            return
        # The same two panes serve every category, including text-only pages.
        panes=ttk.Panedwindow(self.stage,orient='horizontal');panes.pack(fill='both',expand=True)
        controls=ttk.Frame(panes,width=850);panes.add(controls,weight=7)
        preview=ttk.Frame(panes,width=380);panes.add(preview,weight=3)
        # Child tables cannot change the split as categories are switched.
        controls.pack_propagate(False);preview.pack_propagate(False)
        for section in self.sections:e.pages[section]=ttk.Frame(controls)
        self.preview_host=preview
        e.preview_panes={'APPEARANCE':panes};self.preview_split=.70
        panes.bind('<Configure>',lambda event:self.schedule_preview_layout())
        panes.bind('<Map>',lambda event:self.schedule_preview_layout())
        def remember(event):
            if panes.winfo_width()>1 and len(panes.panes())>1:self.preview_split=panes.sashpos(0)/panes.winfo_width()
        panes.bind('<ButtonRelease-1>',remember)
        e.tabs=ttk.Notebook(e.pages['APPEARANCE']);e.tabs.pack(fill='both',expand=True);e.tabs.bind('<<NotebookTabChanged>>',self.tab_changed)
        self.appearance_panels={}
        from koctool.viewers.part_default_colours import PartDefaultColours
        self.default_colours=PartDefaultColours(self,preview)
        e.model_host=ttk.Frame(preview);e.model_host.pack(fill='both',expand=True)
        e.model_host.pack_propagate(False)
        e.viewer=PartViewport(e.model_host,ttk.Frame(preview),controls=False,isolated=True)
        self.model_visible=True
        self.model_unavailable=tk.Label(e.model_host,text='N/A',background='#606060',
            foreground='white',font=('Segoe UI',14),anchor='center')
        self.show_model(False)
        # Base preview API state; file and wrestler controls remain hidden.
        hidden=ttk.Frame(w);e.tree=ttk.Treeview(hidden);e.search=tk.StringVar(w,'')
        e.preset_group=ttk.Combobox(hidden);e.preset_choice=ttk.Combobox(hidden);e.import_button=ttk.Button(hidden)
        e.preset_source=tk.StringVar(w,'');e.title=tk.StringVar(w,'');e.configuration=tk.StringVar(w,'')
        e.ignore_alpha=tk.BooleanVar(w,False);e.detail_vars={};e.detail_controls={}
        e.pages[self.active].pack(fill='both',expand=True);e.section_buttons[self.active].state(['pressed'])

    def panel(self,parent,groups):
        p=CataloguePanel(self,parent,groups);self.panels.append(p);return p

    @batched_layout(lambda self:self.stage)
    def show(self,section):
        if section==self.active:return
        self.collect();self.stop_audio();e=self.e
        from koctool.viewers.stance_preview import stop_stance
        stop_stance(e,restore=True)
        motion=getattr(e,'move_preview',None)
        if motion:motion.close()
        e.pages[self.active].pack_forget();e.section_buttons[self.active].state(['!pressed'])
        self.active=section;e.pages[section].pack(fill='both',expand=True);e.section_buttons[section].state(['pressed'])
        self.heading.configure(text=self.titles[section])
        if hasattr(self,'preview_host'):self.show_model(False)
        if section=='HEADS' and hasattr(self,'head_order'):
            self.head_order.refresh();self.head_order.selected()
        if section in self.part_lists:self.part_lists[section].activate()
        if section in getattr(self,'availability_pages',{}):self.availability_pages[section].activate()
        # Mapping a page refreshes its existing cells without rebuilding rows.
        self.queue_buttons()

    def title(self,g):
        title=self.drafts.get(g.ref,self.catalogue.read(g.ref)) if g.ref else g.title
        return '' if g.buttons and not title.strip('　 □×○△ＲR１２12＋+') else title

    def configure_caption(self,widget,group):
        widget.configure(text=self.title(group),image='',compound='none')
        if group.buttons:
            from koctool.viewers.controller_input import controller_photo
            if getattr(widget,'controller_buttons',None)!=group.buttons:
                widget.controller_buttons=group.buttons
                widget.controller_image=controller_photo(group.buttons,widget)
                widget.bind('<Destroy>',lambda event,w=widget:setattr(w,'controller_image',None) if event.widget is w else None,add='+')
            widget.configure(image=widget.controller_image,compound='right')

    def refresh(self):
        e=self.e
        if not e.assets:return
        self.catalogue=self.make_catalogue(e.assets)
        if self.individual_parts and not getattr(self,'defaults_prepared',False):
            self.defaults_prepared=True
            from koctool.model.part_project_defaults import VERSION,first_open_values
            if getattr(e.app,'edit_mode_defaults_version',0)<VERSION:
                values,chains=first_open_values(self.catalogue)
                for ref,value in values.items():
                    self.remember_default(ref);self.drafts[ref]=value
                self.defaults_pending=VERSION
                self.default_chains=chains
                if values:e.status.set(f'Default compatibility prepared; {len(chains)} hidden attire chains linked. Save Changes to keep these defaults.')
        e.records=SimpleNamespace(details=self.catalogue.details,modern=self.catalogue.modern)
        if not self.built:self.build_forms();self.built=True
        else:
            for p in self.panels:p.refresh()
            if hasattr(self,'head_order'):
                if self.head_order.rows[0] is not e.assets.category(0):self.head_order.load()
                else:self.head_order.refresh()
        if self.active in self.part_lists:self.part_lists[self.active].refresh()
        if self.active in getattr(self,'availability_pages',{}):self.availability_pages[self.active].refresh()
        if not getattr(self.row_changes,'restored',False):
            self.restore_asset_rows();self.row_changes.restored=True
            self.update_row_styles()

    def make_catalogue(self,assets):return EditTextCatalogue(assets)

    def options(self,key,label,options,*,sound=None,description=None,extra=()):
        rows=list(extra)
        for code,ref in options:
            translation=''
            if key.startswith('skill.') or key in ('tag','cut'):
                native=self.catalogue.read(ref);translated=english_skill_text(native)
                if translated!=native:translation=translated
            rows.append(Row(ref,code=code,context=translation))
            if description:rows.extend(Row(r,detail=True) for r in self.catalogue.skill_descriptions.get((description,code),()))
        if sound in ('profile.voice1','profile.voice2'):
            return Group(key,label,lambda:tuple(Row(ref,code=code) for code,ref in self.catalogue.profile_options[sound.split('.')[1]]),sound=sound)
        return Group(key,label,tuple(rows),sound=sound)

    def skill_groups(self):
        c=self.catalogue;groups=[]
        def literal(index,labels,note=IMAGE_NOTE):
            groups.append(Group(f'skill.{index}',SKILLS[index],tuple(Row(label=str(s)) for s in labels),note=note))
        if c.modern:
            literal(0,range(6),NUMBER_NOTE)
            for i in range(1,14):literal(i,tuple(label for _,label in II_SKILL_OPTIONS[i]))
            for i,key in ((14,'mode_skill'),(15,'preset'),(16,'match_skill'),(17,'match_skill'),(18,'match_skill')):
                groups.append(self.options(f'skill.{i}',SKILLS[i],c.skill_options[key],description=key,
                    extra=(Row(label='Free Selection' if i==15 else 'None'),)))
        else:
            for key in PROFILE_ORDER:
                options=c.profile_options[key]
                if key not in ('flip_name','separator'):
                    groups.append(self.options(key,PROFILE_LABELS[key],options,sound='profile.'+key if key.startswith('voice') else None))
            groups.append(Group('skill.0',LEGACY_SKILLS[0],tuple(Row(label=str(i)) for i in range(5)),note=NUMBER_NOTE))
            for i,key in [(1,'critical'),(2,'strength'),(3,'strength'),(4,'breathing'),(5,'breathing'),
                          (6,'strength'),(7,'strength'),(8,'strength'),(9,'strength'),(10,'strength'),(11,'strength'),(12,'climbing')]:
                groups.append(self.options(f'skill.{i}',LEGACY_SKILLS[i],c.skill_options[key]))
            groups.append(Group('skill.13',LEGACY_SKILLS[13],tuple(Row(label=str(i)) for i in range(21)),note=NUMBER_NOTE))
            for key,label in [('tag','Tagging'),('cut','Breakup')]:groups.append(self.options(key,label,c.skill_options['speed']))
            groups.append(self.options('composite','Special Skills',c.skill_options['composite'],description='composite'))
            for i in range(3):groups.append(self.options(f'special.{i}',f'Setting {i+1}',c.skill_options['special'],description='special'))
        return groups

    def build_forms(self):
        c=self.catalogue;e=self.e
        if not c.modern:
            for name,title in [('PROFILE','NAME ENTRY'),('APPEARANCE','WRESTLER MAKE')]:
                if name in e.section_buttons:
                    e.section_buttons[name].configure(text=section_button_text(title));self.titles[name]=title
        self.heading.configure(text=self.titles[self.active])
        if 'PROFILE' in e.pages:self.build_text_forms()
        if 'GAME TEXT' in e.pages:
            groups=[Group('menu','Menu Text',tuple(Row(r) for r in c.menu_text))]
            if c.menu_labels:groups.append(Group('labels','Menu Labels',tuple(Row(r) for r in c.menu_labels)))
            self.menu_panel=self.panel(e.pages['GAME TEXT'],groups)
        if 'APPEARANCE' not in e.pages:return
        self.build_appearance_forms()
        if 'HEADS' in e.pages:
            from koctool.viewers.head_order_panel import HeadOrderPanel
            self.head_order=HeadOrderPanel(self,e.pages['HEADS'])
        if self.individual_parts:
            from koctool.viewers.part_list_panel import PartListPanel
            self.part_lists={name:PartListPanel(self,e.pages[name],entries) for name,entries in self.part_sections}
            from koctool.viewers.wrestler_availability_panel import WrestlerAvailabilityPanel
            self.wrestlers_panel=WrestlerAvailabilityPanel(self,e.pages['WRESTLERS'])
            from koctool.viewers.promotion_availability_panel import PromotionAvailabilityPanel
            self.promotions_panel=PromotionAvailabilityPanel(self,e.pages['PROMOTIONS'])
            from koctool.viewers.arena_availability_panel import ArenaAvailabilityPanel
            self.arenas_panel=ArenaAvailabilityPanel(self,e.pages['ARENAS'])
            self.availability_pages={'WRESTLERS':self.wrestlers_panel,'PROMOTIONS':self.promotions_panel,'ARENAS':self.arenas_panel}
            if c.modern:
                from koctool.viewers.referee_availability_panel import RefereeAvailabilityPanel
                self.referees_panel=RefereeAvailabilityPanel(self,e.pages['REFEREES'])
                self.availability_pages['REFEREES']=self.referees_panel

    def build_text_forms(self):
        c=self.catalogue;e=self.e
        profile=[]
        for key in PROFILE_ORDER:
            if key not in c.profile_options:continue
            options=c.profile_options[key]
            if c.modern or key in ('flip_name','separator'):
                profile.append(self.options(key,PROFILE_LABELS[key],options,sound='profile.'+key if key.startswith('voice') else None))
        self.profile_panel=self.panel(e.pages['PROFILE'],profile)
        self.skill_panel=self.panel(e.pages['SKILL'],self.skill_groups())
        self.parameter_panel=self.panel(e.pages['PARAMETER'],[
            Group(str(side),title,tuple(Row(ref,context=label) for label,ref in c.parameter_refs[side]) if c.parameter_refs[side] else tuple(Row(label=s) for s in labels),
                  note=IMAGE_NOTE if c.modern else '') for side,title,labels in [(0,PARAMETER_HEADINGS[0],OFFENCE),(1,PARAMETER_HEADINGS[1],DEFENCE)]])
        from koctool.model.wrestler_moves import category_buttons,category_label
        self.moves_panel=self.panel(e.pages['MOVES'],[
            Group(str(i),category_label(c.details,i,g.title),tuple(Row(r,buttons=b) for r,b in zip(g.rows,g.buttons)),ref=g.ref,buttons=category_buttons(c.details,i),
                  move_names=tuple(Row(r) for r in names.rows))
            for i,(g,names) in enumerate(c.moves)])
        self.logic_panel=self.panel(e.pages['COM LOGIC'],[
            Group(str(i),g.title,tuple(Row(r) for r in g.rows),ref=g.ref) for i,g in enumerate(c.logic)])

    def build_appearance_forms(self):
        c=self.catalogue;e=self.e
        if c.modern:
            tabs=[('MATCH',tuple((i,MATCH_LABELS.get(i,'Sunglasses')) for i in range(15))),('ENTRANCE',tuple(ENTRANCE_LABELS.items())+((18,'Sunglasses'),))]
        else:
            from koctool.viewers.wrestler_legacy_layout import PART_TABS
            tabs=[(name.upper(),entries+((5,'Sunglasses'),) if name=='Face / Other' else entries)
                  for name,entries in PART_TABS]
        for name,entries in tabs:
            frame=ttk.Frame(e.tabs);e.tabs.add(frame,text=name if c.modern else name.title());groups=[];component_text=[]
            for cat,label in entries:
                from koctool.model.part_preview import catalogue_parts
                parts=catalogue_parts(e.assets,cat)
                from koctool.model.edit_text_catalogue import TextRef
                labels=e.assets.text.menus.get(cat,())
                descriptors=tuple(Row(TextRef('fixed',1449,r['offset'],28),detail=True) for r in labels
                                  if r['name']!='未定')
                def part_row(index,row):
                    context='';context_ref=None
                    if cat==17:
                        shape=row['link_index'] if c.modern else row['model']
                        context_ref=c.part(16,shape)
                    elif cat in (6,11):
                        subgroup=e.assets.text.browse_group(cat,index,row)
                        if subgroup:
                            number,context=subgroup
                            if c.modern and 0<=number<len(labels):
                                context_ref=TextRef('fixed',1449,labels[number]['offset'],28)
                    return Row(c.part(cat,index),code=index,context=context,context_ref=context_ref)
                rows=(lambda category=cat:self.head_text_rows(category)) if cat in (0,15) else descriptors+tuple(part_row(i,row) for i,row in parts)
                if rows:groups.append(Group(f'part.{cat}',label,rows,part=cat if cat not in (1,18) else None))
                if cat in range(6,15):
                    visible={i for i,_ in parts}
                    component_text.extend(Row(c.part(cat,i),context=label) for i,row in enumerate(e.assets.category(cat))
                                          if i not in visible and row['name'])
                if cat==17:
                    visible={i for i,_ in parts}
                    aliases=tuple(Row(c.part(cat,i)) for i in range(len(e.assets.category(cat))) if i not in visible)
                    if aliases:groups.append(Group('outfit.aliases','Attire Text Aliases',aliases,
                        note='These native names share an existing attire model and texture. Their text can be edited independently.'))
            if component_text:groups.append(Group('components.'+name,'Linked / Stored Part Text',tuple(component_text),
                note='Names for linked garment sections and stored-only records. Complete garments are shown under Chest or Waist.'))
            if name=='ENTRANCE':
                self.entrance_tab=frame
                labels=ENTRANCE_EXTRA_LABELS if c.modern else LEGACY_ENTRANCE_EXTRA_LABELS
                for cat,label in labels.items():
                    if cat<(21 if c.modern else 19):
                        groups.append(Group(f'entrance.{cat}',label,tuple(Row(c.part(cat,i),code=i)
                            for i,_ in enumerate(e.assets.category(cat))),part=cat));continue
                    options=tuple((catalogue_sound_id(e.assets.profile,r['source']),c.part(cat,i)) for i,r in enumerate(e.assets.category(cat)))
                    groups.append(self.options(f'entrance.{cat}',label,options,sound=f'entrance.{cat}' if cat>=(21 if c.modern else 19) else None))
            self.appearance_panels[name]=self.panel(frame,groups)
        e.tabs.select(0)

    def head_text_rows(self,cat):
        # Face order/category changes must also refresh existing text tables.
        from koctool.model.part_preview import catalogue_parts
        from koctool.model.edit_text_catalogue import TextRef
        descriptors=tuple(Row(TextRef('fixed',1449,r['offset'],28),detail=True)
            for r in self.e.assets.text.menus.get(cat,()) if r['name']!='未定')
        return descriptors+tuple(Row(self.catalogue.part(cat,i),code=i)
            for i,row in catalogue_parts(self.e.assets,cat))

    def preview_part(self,cat,index):
        e=self.e
        if e.busy:return False
        from koctool.model.part_preview import preview_selection
        try:
            assets=self.preview_assets()
            if cat==1:
                from koctool.model.move_preview_actors import actor_selection
                from koctool.model.wrestler_records import WrestlerRecords
                e.selection=actor_selection(WrestlerRecords(assets),0)
                e.selection.choices[1]=index;e.selection.active=1
            else:e.selection=preview_selection(assets,e.selection,cat,index)
        except (ValueError,IndexError) as exc:
            self.show_model(False);e.status.set(str(exc));return False
        if not self.catalogue.modern:self.apply_colour_drafts(e.selection)
        self.show_model(True)
        e.whole.set(cat==1)
        e._request_frame()
        return True

    def preview_assets(self):
        from koctool.model.part_details import preview_assets
        return preview_assets(self.catalogue,self.drafts,restore=self.restore_refs) if self.drafts else self.e.assets

    def show_image(self,image):
        self.show_model(False);self.preview_image=image
        self.model_unavailable.bind('<Configure>',lambda event:self._draw_image())
        self._draw_image();self.e.status.set('')

    def _draw_image(self):
        image=getattr(self,'preview_image',None)
        if image is None or self.model_visible:return
        from PIL import Image,ImageTk
        width=max(32,self.model_unavailable.winfo_width()-48);height=max(32,self.model_unavailable.winfo_height()-48)
        ratio=min(width/image.width,height/image.height,2)
        image=image.resize((max(1,round(image.width*ratio)),max(1,round(image.height*ratio))),Image.Resampling.LANCZOS)
        self.preview_photo=ImageTk.PhotoImage(image,master=self.e.window)
        self.model_unavailable.configure(text='',image=self.preview_photo)

    def show_model(self,visible):
        e=self.e
        self.preview_image=None
        self.model_unavailable.configure(text='N/A',image='')
        if not visible:
            from koctool.viewers.stance_preview import stop_stance
            stop_stance(e)
            if getattr(e,'frame_pending',False):
                e.cancelled.set();e.serial+=1;e.frame_pending=False
                e._finish_loading_progress()
            self.pending_import=None
            self.default_colours.unavailable()
        if visible==self.model_visible:return
        self.model_visible=visible
        if visible:
            self.model_unavailable.pack_forget()
            e.viewer.viewport_container.pack(fill='both',expand=True)
            e.viewer.queue_redraw()
        else:
            e.viewer.viewport_container.pack_forget()
            self.model_unavailable.pack(fill='both',expand=True)
            e.status.set('N/A · This text option has no model preview.')

    def schedule_preview_layout(self):
        panes=self.e.preview_panes['APPEARANCE']
        if not self.disposed and len(panes.panes())>1 and self.preview_layout_job is None:
            self.preview_layout_job=panes.after_idle(self.restore_preview_layout)

    def restore_preview_layout(self):
        self.preview_layout_job=None
        panes=self.e.preview_panes['APPEARANCE']
        if self.disposed or len(panes.panes())<2 or panes.winfo_width()<=1:return
        width=panes.winfo_width()
        # Retain the user's divider position, while keeping a usable preview.
        preview_min=min(240,width//3)
        position=min(width-preview_min,max(width//3,round(width*self.preview_split)))
        if panes.sashpos(0)!=position:panes.sashpos(0,position)

    def table_model_visibility(self,rows,row=None):
        if 'APPEARANCE' not in self.e.pages:return
        if rows.frame.winfo_viewable():
            if getattr(rows,'move_panel',None):self.show_model(True);return
            self.show_model(rows.group is not None and rows.group.part is not None and
                row is not None and row.code is not None and not row.detail)

    def import_option(self,group,row,button=None):
        from koctool.viewers.part_option_import import show_import
        show_import(self,group,row,button)

    def import_part(self,cat,index,from_iso):
        if self.e.busy:return
        from koctool.model.head_order import identities
        identity=identities(self.e.assets.category(cat))[index] if cat in (0,15) else None
        if not self.flush():return
        if identity is not None:index=identities(self.e.assets.category(cat)).index(identity)
        for panel in self.panels:
            for rows in panel.tables:rows.cancel_preview()
        self.pending_import=(cat,index,from_iso)
        if not self.preview_part(cat,index):self.pending_import=None

    def frame_ready(self,result):
        if not self.model_visible:return
        if not list(self.e.viewer._iter_visible_blocks()):
            self.show_model(False);return
        self.default_colours.show(result)
        request=getattr(self,'pending_import',None)
        if request is None:return
        self.pending_import=None;cat,index,from_iso=request;state=result['state']
        if state.active!=cat or state.choices.get(cat)!=index:return
        if not list(self.e.viewer._iter_visible_blocks()):
            self.e.status.set('This option has no model or texture to import into.');return
        if from_iso:self.e.open_import()
        else:
            from koctool.viewers.part_option_import import import_part_file
            import_part_file(self.e)

    def tab_changed(self,event=None):
        if not self.built or self.e.busy:return
        self.collect();self.stop_audio();e=self.e
        from koctool.viewers.stance_preview import stop_stance
        stop_stance(e,restore=True)
        motion=getattr(e,'move_preview',None)
        if motion:motion.close()
        self.appearance_panels[e.tabs.tab(e.tabs.select(),'text').upper()].rows.activate()

    def preview_group(self,group):
        if not self.built or not group or group.part is None:return
        rows=group.rows() if callable(group.rows) else group.rows
        row=next((r for r in rows if r.code is not None and not r.detail),None)
        if row:self.preview_part(group.part,row.code)

    def stop_audio(self):
        if hasattr(self.e,'audio_preview'):self.e.audio_preview.stop()

    def play(self,key,code,button):
        from koctool.viewers.wrestler_audio_preview import WrestlerAudioPreview
        e=self.e
        if not hasattr(e,'audio_preview'):e.audio_preview=WrestlerAudioPreview(e)
        audio=e.audio_preview
        previous=audio.buttons.get(key)
        if audio.active==key and (previous is button or
                getattr(previous,'iid',None)==getattr(button,'iid',None) and
                getattr(previous,'rows',None) is getattr(button,'rows',None)):
            audio.stop();return
        audio.stop();audio.buttons[key]=button
        if key not in e.detail_vars:e.detail_vars[key]=tk.StringVar(e.window,str(code))
        else:e.detail_vars[key].set(str(code))
        audio.play(key)

    def draft(self,ref,value):
        self.remember_default(ref)
        self.restore_refs.discard(ref)
        if value!=self.catalogue.read(ref):value=self.catalogue.normalize(ref,value)
        if self.catalogue.read(ref)==value:self.drafts.pop(ref,None)
        else:self.drafts[ref]=value
        for panel in self.panels:
            for button,group in zip(panel.buttons,panel.groups):
                if group.ref==ref:button.configure(text=self.title(group))
            for rows in panel.tables:
                if rows.group and rows.group.ref==ref:rows.heading.configure(text=self.title(rows.group))
        return value

    def collect(self):
        for panel in self.part_lists.values():panel.finish_edit()
        if hasattr(self,'head_order'):self.head_order.finish_edit()
        for p in self.panels:
            for rows in p.tables:rows.collect()

    @property
    def dirty(self):
        self.collect();return bool(self.drafts) or bool(getattr(self,'head_order',None) and self.head_order.dirty)

    def rename(self,ref,value):
        self.collect();self.draft(ref,value)
        for p in self.panels:p.refresh()

    def flush(self, *, add_belt=False):
        e=self.e;self.collect()
        orders=self.head_order.plans() if hasattr(self,'head_order') else {}
        categories=self.head_order.category_plan() if hasattr(self,'head_order') else None
        all_categories=self.head_order.visibility_plan() if hasattr(self,'head_order') else None
        if not self.drafts and not orders and categories is None and all_categories is None and not add_belt:return True
        if e.busy or e._pending_change:return False
        if e.app.current_iso_path!=e.project_iso or e._project_token()!=e.snapshot:
            e._failed(ValueError('Project files changed in another window. Reopen this viewer before editing text.'));return False
        source=e.assets.text
        maps={cat:{old:new for new,old in enumerate(order)} for cat,(order,groups) in orders.items()}
        metadata={};replacement_ids={}
        try:
            if categories is not None:
                from koctool.model.head_order import category_ref_map
                maps['face_categories']=category_ref_map(e.assets,categories)
            changes,plan,executable=self.catalogue.stage_many(self.drafts,restore=self.restore_refs,head_orders=orders,face_categories=categories,all_categories=all_categories,add_belt=add_belt)
            if maps:
                from koctool.model.head_order import remap_replacement
                for path,edit in e.app.archive_edits.items():
                    values=changes if path==source.iso_key else dict(edit.replacements)
                    changed=False
                    for index,old in tuple(values.items()):
                        new=remap_replacement(old,maps)
                        if new is not old:
                            values[index]=new;replacement_ids[id(old)]=new;changed=True
                    if changed and path!=source.iso_key:metadata[path]=(edit,values)
        except (ValueError,UnicodeError) as exc:e._failed(exc);return False
        if getattr(self,'defaults_pending',0):
            e.memory_session.begin_attribute('edit_mode_defaults_version')
            e.app.edit_mode_defaults_version=self.defaults_pending
            e.memory_session.changed_attribute('edit_mode_defaults_version')
            self.defaults_pending=0
        if plan is not None:
            e.memory_session.begin(source.iso_key)
            e.app.archive_edits[source.iso_key]=ArchiveEdit(source.document,changes,source.game,None,source.baseline)
            e.app.replaced_files[source.iso_key]=plan;source.install(changes);e.memory_session.changed(source.iso_key)
        for path,(edit,values) in metadata.items():
            e.memory_session.begin(path)
            e.app.archive_edits[path]=ArchiveEdit(edit.base,values,edit.game,None,edit.baseline_replacement)
            if e.assets.iso_key==path:e.assets.install(values)
            e.memory_session.changed(path)
        if maps:
            from koctool.model.head_order import remap_feedback
            remap_feedback(self.row_changes,maps,replacement_ids)
            e.selection.choices={cat:maps.get(cat,{}).get(index,index) for cat,index in e.selection.choices.items()}
        if executable is not None:
            key=e.assets.executable_key;e.memory_session.begin(key)
            e.app.replaced_files[key]=FileReplacement(executable);e.assets.executable=executable;e.memory_session.changed(key)
        if plan is not None or maps or all_categories is not None:self.head_order.load(maps)
        e.snapshot=e._project_token();self.drafts.clear();self.restore_refs.clear();self.stop_audio();self.refresh()
        explorer=getattr(e.app,'iso_tool_window',None)
        if explorer and explorer.window.winfo_exists():explorer.refresh_highlighting();explorer._update_replacement_status()
        return True

    def save(self):
        if self.e.busy or self.catalogue is None:return
        if self.flush():
            self.e.memory_session.accept();self.e.status.set(self.window_title+' changes are kept in memory.')
            self.accept_rows()
            from koctool.ui.editor_sync import notify_editors
            notify_editors(self.e)
            from koctool.ui.editor_feedback import confirm_session_save
            confirm_session_save(self.e.window)

    def accept_rows(self):
        self.row_changes.accept(self.catalogue.read)
        self.update_row_styles()

    def update_row_styles(self):
        for p in self.panels:
            for rows in p.tables:rows.update_styles()
        if self.catalogue is not None:
            for panel in (*self.part_lists.values(),*((self.head_order,) if hasattr(self,'head_order') else ())):
                if panel.parent.winfo_ismapped():
                    for iid in panel.tree.get_children():panel.tree.item(iid,tags=panel.availability.tags(int(iid)))
        self.queue_buttons()

    def queue_buttons(self):
        if not self.disposed and getattr(self,'buttons_job',None) is None:
            self.buttons_job=self.e.window.after_idle(self.update_buttons)

    def update_buttons(self):
        self.buttons_job=None
        if self.disposed:return
        e=self.e;pending=bool(self.drafts) or e.memory_session.dirty;resettable=False
        if hasattr(self,'head_order'):
            pending|=self.head_order.dirty
            if self.active=='HEADS':resettable=self.head_order.can_reset
        if self.active in self.part_lists:resettable=self.part_lists[self.active].can_reset
        if self.active in getattr(self,'availability_pages',{}):resettable=self.availability_pages[self.active].can_reset
        for panel in self.panels:
            for table in panel.tables:
                if table.editor is not None:
                    row=table.items[table.editing]
                    editing=table.editor.get('1.0','end-1c')
                    pending|=editing!=self.drafts.get(row.ref,self.catalogue.read(row.ref))
                    if table.frame.winfo_ismapped():resettable|=editing!=self.original_value(row)
                if resettable or not table.frame.winfo_ismapped() or table.group is None:continue
                group=table.group;rows=group.rows() if callable(group.rows) else group.rows
                if group.ref:rows=(Row(group.ref,detail=True),*rows)
                for row in rows:
                    self.original_value(row)
                    for ref in self.colour_refs(group,row):self.remember_default(ref)
                    if self.row_can_reset(group,row):resettable=True;break
        ready=not e.busy and not e._pending_change and self.catalogue is not None
        if getattr(getattr(self,'head_order',None),'categories_toggle',None):
            self.head_order.categories_toggle.state(['!disabled' if ready else 'disabled'])
        e.save_button.state(['!disabled' if ready and pending else 'disabled'])
        e.refresh_button.state(['!disabled' if ready and resettable else 'disabled'])
        from koctool.ui.editor_feedback import unsaved_title
        unsaved_title(e.window,pending)

    def original_value(self,row):
        return self.remember_default(row.ref) if row.ref is not None else row.label

    def remember_default(self,ref):
        if ref not in self.row_changes.original_text:
            self.row_changes.original_text[ref]=self.catalogue.default(ref)
            self.row_changes.saved_text[ref]=self.catalogue.read(ref)
        return self.row_changes.original_text[ref]

    def row_status(self,group,row):
        for ref in self.colour_refs(group,row):self.remember_default(ref)
        value=self.drafts.get(row.ref,self.catalogue.read(row.ref)) if row.ref is not None else row.label
        states=[self.row_changes.status(self.row_changes.key(group,row),row.ref,value)]
        states.extend(self.row_changes.status(None,ref,self.drafts.get(ref,self.catalogue.read(ref))) for ref in self.colour_refs(group,row))
        return 'changed' if 'changed' in states else 'saved' if 'saved' in states else ''

    def row_can_reset(self,group,row):
        value=self.drafts.get(row.ref,self.catalogue.read(row.ref)) if row.ref is not None else row.label
        return (self.row_changes.can_reset(self.row_changes.key(group,row),row.ref,value) or
                any(self.row_changes.can_reset(None,ref,self.drafts.get(ref,self.catalogue.read(ref))) for ref in self.colour_refs(group,row)))

    def replacement_references(self,group,row):
        """Actual project files backing the selected row, including old imports."""
        change=self.row_changes.assets.get(self.row_changes.key(group,row))
        result={address:value for address,value in change.after.items() if value is not None} if change else {}
        refs=(*((row.ref,) if row.ref is not None else ()),*self.colour_refs(group,row))
        for ref in refs:
            if ref.kind=='exe' or self.catalogue.read(ref)==self.remember_default(ref):continue
            path=self.catalogue.source.iso_key;edit=self.e.app.archive_edits.get(path)
            numbers=(ref.file,ref.file+1) if ref.kind=='indexed' else (ref.file,)
            if edit:
                result.update({(path,n-1):edit.replacements[n-1] for n in numbers if n-1 in edit.replacements})
        return result

    def show_replacement_reference(self,group,row):
        references=self.replacement_references(group,row) if row else {}
        label=''
        if len(references)==1:
            (path,index),value=next(iter(references.items()))
            label='Replacement: '+path.rsplit('/',1)[-1]+' / '+(value.filename or f'file{index+1}')
        elif references:label=f'{len(references)} replacement files'
        self.e.status_bar.right.configure(text=label)

    def colour_refs(self,group,row):
        if row.detail or row.code is None:return ()
        from koctool.model.part_colour_transfer import part_default_refs
        own=part_default_refs(self.catalogue,group.part,row.code)
        imported=self.row_changes.colours.get(self.row_changes.key(group,row),{})
        return tuple(dict.fromkeys((*own,*imported)))

    def draft_colour(self,ref,value):
        self.remember_default(ref);self.restore_refs.discard(ref)
        if self.catalogue.read(ref)==value:self.drafts.pop(ref,None)
        else:self.drafts[ref]=value
        self.update_row_styles()

    def apply_colour_drafts(self,state):
        from koctool.model.part_preview import apply_garment_colours
        from koctool.model.wrestler_appearance import fabric_default_value
        for cat,index in state.choices.items():
            if cat not in (*range(6,15),17):continue
            for channel in (0,1):
                ref=self.catalogue.part_palette(cat,index,channel)
                if ref in self.drafts:
                    raw=self.drafts[ref]
                    state.palettes[f'{cat}.{channel}']=fabric_default_value(self.e.assets,raw)
        apply_garment_colours(self.e.assets,state)
        if state.active in (0,15):
            from koctool.model.head_defaults import head_default_field,valid_head_default
            from koctool.model.part_colour_transfer import menu_colour
            cat=state.active;index=state.choices.get(cat)
            if index is None:return
            flag_ref=self.catalogue.part_head_flags(cat,index)
            if flag_ref in self.drafts:
                flags=list(state.head_flags);flags[int(cat==15)]=self.drafts[flag_ref];state.head_flags=tuple(flags)
            from koctool.model.edit_text_catalogue import TextRef
            glasses_ref=TextRef('part_head_glasses',self.catalogue.source.number,index,extra=cat)
            if glasses_ref in self.drafts:
                flags=list(state.head_flags);slot=int(cat==15)
                flags[slot]=(flags[slot]&~0x11)|self.drafts[glasses_ref];state.head_flags=tuple(flags)
            for key,kind,ch in (('skin','skin',0),('hair','hair',0),(f'{cat}.0','fabric',0),(f'{cat}.1','fabric',1)):
                field=head_default_field(self.e.assets,state,cat,kind,ch)
                if field is None:continue
                ref=self.catalogue.part_palette(*field)
                if ref not in self.drafts:continue
                raw=self.drafts[ref]
                if kind=='skin' or valid_head_default(self.e.assets,raw,kind):state.palettes[key]=menu_colour(self.e.assets,raw,kind)
                else:state.palettes.pop(key,None)

    def record_assets(self,key,path,before,after):
        from dataclasses import replace
        for index,value in tuple(after.items()):
            if value is not before.get(index) and key is not None:
                keys=tuple(dict.fromkeys((*getattr(before.get(index),'row_keys',()),*value.row_keys,key)))
                colours={(k,r):v for k,r,v in (*getattr(before.get(index),'row_colours',()),*value.row_colours)}
                colours.update({(key,(ref.file,ref.index,ref.size,ref.extra)):v for ref,v in self.row_changes.colours.get(key,{}).items()})
                after[index]=replace(value,row_keys=keys,row_colours=tuple((k,r,v) for (k,r),v in colours.items()))
        # Reset means the original archive entry, including after a project
        # has been saved/reopened or the same option imported more than once.
        self.row_changes.record(key,path,{}, {i:after.get(i) for i in before.keys()|after.keys() if before.get(i) is not after.get(i)})
        # A shared model or texture can serve several options. Track those
        # native users now as well as when an older project is reopened.
        self.reference_asset_rows({path:SimpleNamespace(replacements=after)},saved=False)
        self.update_row_styles()

    def reference_asset_rows(self,edits,*,saved):
        from koctool.model.part_asset_references import referenced_replacements
        from koctool.model.part_row_changes import AssetChange
        groups=(g for panel in self.panels for g in panel.groups)
        references=referenced_replacements(self.e.assets,self.catalogue.details,groups,edits)
        for (path,index),keys in references.items():
            value=edits[path].replacements[index]
            for key in keys:
                change=self.row_changes.assets.setdefault(key,AssetChange())
                address=path,index;change.before.setdefault(address,None)
                change.after[address]=value
                if saved:change.saved[address]=value

    def restore_asset_rows(self):
        from koctool.model.part_row_changes import AssetChange
        from koctool.model.edit_text_catalogue import TextRef
        for path,edit in self.e.app.archive_edits.items():
            for index,value in edit.replacements.items():
                for key in value.row_keys:
                    change=self.row_changes.assets.setdefault(key,AssetChange())
                    address=path,index;change.before[address]=None
                    change.after[address]=value;change.saved[address]=value
                for key,fields,last in value.row_colours:
                    ref=TextRef('part_palette',*fields)
                    self.row_changes.colours.setdefault(key,{})[ref]=last
                    self.remember_default(ref)
        self.reference_asset_rows(self.e.app.archive_edits,saved=True)

    def reset_row(self,group,row,*,refresh=True):
        """Restore only this option, retaining unrelated archive edits."""
        e=self.e
        if e.busy or e._pending_change:return
        self.collect();self.stop_audio();key=self.row_changes.key(group,row)
        if e._project_token()!=e.snapshot:
            e._failed(ValueError('Project files changed in another window. Reopen before resetting.'));return
        asset=self.row_changes.assets.get(key);proposals={}
        try:
            for ref,last in self.row_changes.colours.get(key,{}).items():
                if ref.extra==group.part:continue
                current=self.drafts.get(ref,self.catalogue.read(ref))
                if current not in (last,self.row_changes.original_text[ref]):
                    raise ValueError('A linked Default color was changed by another option. Reset the more recent edit first.')
            if asset:
                from koctool.archive.archive_injection import build_archive
                for (path,index),last in asset.after.items():
                    # A previous Reset relinquishes this file. Later text-only
                    # edits on the row must not try to reset it a second time.
                    if last is asset.before[path,index]:continue
                    edit=e.app.archive_edits.get(path)
                    if edit is None or edit.replacements.get(index) is not last:
                        raise ValueError('This asset was changed by another option. Reset the more recent edit first.')
                    proposals.setdefault(path,(edit,dict(edit.replacements)))
                    changes=proposals[path][1];original=asset.before[path,index]
                    if original is None and index>=len(edit.base.entries):
                        from koctool.archive.archive_injection import creation_replacement
                        original=creation_replacement(last);asset.before[path,index]=original
                    if original is None:changes.pop(index,None)
                    else:changes[index]=original
                plans={path:build_archive(edit.base,changes,edit.game) for path,(edit,changes) in proposals.items()}
            # Check all conflicts before changing any text or archive state.
            if row.ref is not None:
                value=self.original_value(row);self.restore_refs.add(row.ref)
                if self.catalogue.read(row.ref)==value:self.drafts.pop(row.ref,None)
                else:self.drafts[row.ref]=value
            for ref in self.colour_refs(group,row):
                value=self.remember_default(ref);self.restore_refs.add(ref)
                if self.catalogue.read(ref)==value:self.drafts.pop(ref,None)
                else:self.drafts[ref]=value
            for path,(edit,changes) in proposals.items():
                e.memory_session.begin(path)
                if changes:
                    e.app.archive_edits[path]=ArchiveEdit(edit.base,changes,edit.game,None,edit.baseline_replacement)
                    e.app.replaced_files[path]=plans[path]
                else:
                    e.app.archive_edits.pop(path,None)
                    if edit.baseline_replacement is not None:e.app.replaced_files[path]=edit.baseline_replacement
                    else:e.app.replaced_files.pop(path,None)
                e.memory_session.changed(path)
                for source in (e.assets,e.assets.text):
                    if source.iso_key==path:source.install(changes)
            if asset:asset.after=dict(asset.before)
            for other in self.row_changes.assets.values():
                for path,(_,changes) in proposals.items():
                    for address in tuple(other.after):
                        if address[0]==path:other.after[address]=changes.get(address[1])
            e.snapshot=e._project_token()
            if refresh:self.refresh()
            if refresh and group.part is not None and not row.detail:self.preview_part(group.part,row.code)
            e.status.set('Row reset. Save Changes keeps the reset in the project session.')
            return True
        except (ValueError,KeyError) as exc:e._failed(exc);return False

    def reset(self):
        e=self.e
        if e.busy:return
        if e.assets and e._project_token()!=e.snapshot:
            e._failed(ValueError('Project files changed in another window. Reopen this viewer before resetting.'));return
        self.collect();self.stop_audio()
        if self.active=='HEADS':
            self.head_order.reset_defaults();return
        if self.active in self.part_lists:
            self.part_lists[self.active].reset_defaults();return
        if self.active in getattr(self,'availability_pages',{}):self.availability_pages[self.active].reset_defaults();return
        for panel in self.panels:
            for table in panel.tables:
                if not table.frame.winfo_ismapped() or table.group is None:continue
                group=table.group
                entries=group.rows() if callable(group.rows) else group.rows
                if group.ref:entries=(Row(group.ref,detail=True),*entries)
                for row in entries:
                    self.original_value(row)
                    if self.row_can_reset(group,row) and not self.reset_row(group,row,refresh=False):break
        self.refresh()
        e.status.set('Current frame reset to defaults. Other sections are unchanged.')

    def dispose(self):
        if self.disposed:return
        self.disposed=True
        if hasattr(self,'head_order'):
            self.head_order.query=None
        for panel in self.part_lists.values():panel.query=None
        self.part_lists.clear()
        for panel in getattr(self,'availability_pages',{}).values():panel.query=None
        if getattr(self,'buttons_job',None):self.e.window.after_cancel(self.buttons_job);self.buttons_job=None
        if self.preview_layout_job:
            self.e.window.after_cancel(self.preview_layout_job);self.preview_layout_job=None
        for p in self.panels:
            for rows in p.tables:rows.dispose()
        self.panels.clear();self.e.detail_vars.clear()
