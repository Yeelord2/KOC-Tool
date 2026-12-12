"""Red/Green's name, appearance and skill menus, independent of II's forms."""
from dataclasses import replace
import tkinter as tk
from tkinter import ttk
from koctool.viewers.EditModeViewer import ScrollFrame
from koctool.viewers.wrestler_layout import FIELD_LABEL_WIDTH, section_button_text

BIOGRAPHY = (
    ('stable', 'Promotion'), ('profile.weight_class', 'Weight Class'),
    ('profile.nationality', 'Nationality'), ('profile.build', 'Build'),
    ('height', 'Height'), ('weight', 'Weight'), ('year', 'Birth Year'),
    ('month', 'Birth Month'), ('day', 'Birth Day'),
    ('profile.fight_style', 'Fighting Style'),
    ('profile.reversal_probability', 'Reversal Style'),
    ('profile.reversal_moves', 'Reversal Moves'),
)
PART_TABS = (
    ('Face / Other', ((0, 'Face'), (1, 'Stance'), (2, 'Body'), (3, 'Height'), (4, 'Costume'))),
    ('Upper Body', ((6, 'Chest'), (7, 'Right Elbow'), (8, 'Left Elbow'), (9, 'Right Hand'), (10, 'Left Hand'))),
    ('Lower Body', ((11, 'Waist'), (12, 'Right Knee'), (13, 'Left Knee'), (14, 'Feet'))),
    ('Entrance', ((15, 'Face'), (16, 'Entrance Type'), (17, 'Costume'))),
)


class LegacyWrestlerLayout:
    def __init__(self, editor):
        self.e = e = editor
        style = ttk.Style(e.window)
        style.configure('SkillNext.TButton', padding=(8,0), anchor='center')
        style.configure('SkillSetting.TEntry', padding=(3,2))
        self.skill_page = 'main'
        self.focused_special = 'skill.extra.0'
        for key, caption in (('PROFILE', 'NAME ENTRY'), ('APPEARANCE', 'WRESTLER MAKE'),
                             ('SKILL', 'SKILL'), ('PARAMETER', 'PARAMETER'),
                             ('MOVES', 'MOVES'), ('COM LOGIC', 'COM LOGIC')):
            e.section_buttons[key].configure(text=section_button_text(caption))
            e.section_headings[key].configure(text=caption.upper())
        self.part_scrolls = {'Face / Other': e.part_scroll, 'Entrance': e.entrance_scroll}
        e.tabs.tab(e.match_page, text='Face / Other')
        e.tabs.tab(e.entrance_page, text='Entrance')
        for index, name in enumerate(('Upper Body', 'Lower Body'), 1):
            page = ttk.Frame(e.tabs)
            e.tabs.insert(index, page, text=name)
            scroll = ScrollFrame(page);scroll.pack(fill='both', expand=True)
            self.part_scrolls[name] = scroll
        for footer in e.points_footers.values():
            footer.winfo_children()[0].configure(text='Total Edit Points')
        self.special_remaining = tk.StringVar(e.window, '')

    def name_swap_text(self, value):
        # Red file12 / Green file13: action 21, swapped order 22, normal 23.
        strings = self.e.records.details.strings
        return f'{strings[21].strip()}  {strings[22 if int(value) else 23].strip()}'

    def swap_name(self):
        # The native menu offers an action; its on/off strings are not choices.
        e = self.e
        var = e.detail_vars['profile.flip_name']
        var.set('0' if int(var.get()) else '1')
        e.detail_controls['profile.flip_name'].configure(text=self.name_swap_text(var.get()))
        e._queue_name_update()

    def fill_profile(self, row):
        e = self.e
        values = e.records.profile(row)
        e._loading_fields = True
        try:
            if set(values) == set(e.profile_vars) and getattr(e, 'profile_hosts', None):
                for key, value in values.items():e.profile_vars[key].set(str(value))
                if 'stable' in e.profile_controls:
                    box=e.profile_controls['stable'];stables=e.records.stable_names(row)
                    box.configure(values=stables)
                    if 0<=row.stable<len(stables):box.current(row.stable)
                    else:box.set(f'Stored Value {row.stable}')
                return
            e._detail_rebuild_required = True
            for child in e.profile_scroll.content.winfo_children():child.destroy()
            e.profile_vars = {key: tk.StringVar(e.window, str(value)) for key, value in values.items()}
            e.profile_hosts = {};e.profile_controls = {}
            for key, label in (('nickname', 'Nick Name'),
                               ('first', 'Left Name'), ('last', 'Right Name')):
                if key in values:self.profile_input(e.profile_scroll.content, key, label, e.profile_scroll)
            e.name_options_host = ttk.Frame(e.profile_scroll.content)
            e.name_options_host.pack(fill='x');e.profile_hosts['name_options'] = e.name_options_host
            for key, var in e.profile_vars.items():
                var.trace_add('write', lambda *args, k=key: e._profile_changed(k))
        finally:
            e._loading_fields = False;e.profile_dirty = False

    def profile_input(self, parent, key, label, scroll):
        from koctool.viewers.wrestler_row import actions,row_control
        e = self.e;var = e.profile_vars[key]
        line = ttk.Frame(parent);line.pack(fill='x', padx=6, pady=3)
        ttk.Label(line, text=label, width=FIELD_LABEL_WIDTH).pack(side='left', padx=(0, 8))
        actions(line)
        if key == 'stable':
            stables=e.records.stable_names(e.records.by_key[e.current_key])
            box = ttk.Combobox(line, state='readonly', values=stables)
            value = int(var.get())
            if 0 <= value < len(stables):box.current(value)
            else:box.set(f'Stored Value {value}')
            box.bind('<<ComboboxSelected>>', lambda event: var.set(str(box.current())))
        elif key in ('height', 'weight'):
            ttk.Style(line).configure('Metric.TSpinbox', arrowsize=9, padding=(3,2,3,3))
            box = ttk.Spinbox(line, textvariable=var, from_=150 if key == 'height' else 50,
                              to=250 if key == 'height' else 400, style='Metric.TSpinbox')
            ttk.Label(actions(line),text='cm' if key=='height' else 'kg').pack(side='left')
        elif key in ('year', 'month', 'day'):
            choices = [''] + list(range(1900, 2022) if key == 'year' else range(1, 13 if key == 'month' else 32))
            if var.get() not in [str(v) for v in choices]:choices.append(var.get())
            box = ttk.Combobox(line, textvariable=var, state='readonly', values=choices)
        else:
            box = ttk.Entry(line, textvariable=var)
            box.bind('<FocusOut>', e._queue_name_update)
        box.pack(side='left', fill='x', expand=True)
        e.profile_controls[key] = box
        row_control(box,line)
        for widget in (line, *line.winfo_children()):scroll.bind_wheel(widget)
        return line

    def heading(self, parent):
        self.e._points_heading(parent, skill=True)

    def fill_details(self):
        from koctool.viewers.wrestler_row import actions
        e = self.e
        if getattr(e, 'detail_hosts', None) and not getattr(e, '_detail_rebuild_required', False):
            e._sync_detail_values();return
        e._detail_rebuild_required = False
        row = e.records.by_key[e.current_key]
        e.detail_fields = e.records.details.fields(row)
        fields = {f.key: f for f in e.detail_fields};values = e.records.details.read(row)
        for host in getattr(e, 'detail_hosts', {}).values():
            if host.winfo_exists():host.destroy()
        for child in e.name_options_host.winfo_children():child.destroy()
        e.detail_vars = {};e.detail_controls = {};e.detail_options = {};e.point_vars = {}
        e.extra_palette_hosts = {};e.detail_hosts = {}
        self.components = []
        for name in ('SKILL', 'PARAMETER', 'MOVES', 'COM LOGIC', 'ENTRANCE', 'MATCH'):
            parent = e.entrance_scroll.content if name == 'ENTRANCE' else e.glasses_host if name == 'MATCH' else e.section_scrolls[name].content
            host = ttk.Frame(parent);host.pack(fill='both' if name in ('MOVES', 'COM LOGIC') else 'x',
                                             expand=name in ('MOVES', 'COM LOGIC'))
            e.detail_hosts[name] = host
        for key, label in (('profile.flip_name', 'Change Common Name'), ('profile.separator', 'Center Point')):
            e._detail_row(e.name_options_host, replace(fields[key], label=label), values[key])
        skill = e.detail_hosts['SKILL']
        self.skill_frames = {name: ttk.Frame(skill) for name in ('main', 'combined', 'individual')}
        main = self.skill_frames['main'];self.heading(main)
        for key, label in BIOGRAPHY:
            if key in e.profile_vars:self.profile_input(main, key, label, e.section_scrolls['SKILL'])
            else:e._detail_row(main, replace(fields[key], label=label, section='SKILL'), values[key])
        for name, label in (('combined', 'Special Skills'), ('individual', 'Individual Special Skills')):
            line = ttk.Frame(main);line.pack(fill='x', padx=6, pady=3)
            ttk.Label(line, text=label, width=26).pack(side='left', padx=(0, 8))
            actions(line)  # Reserve the same right-hand space as editable rows.
            ttk.Button(line, text='Next →', style='SkillNext.TButton',
                       command=lambda n=name: self.show_skill(n)).pack(side='left', fill='x', expand=True)
        for key in [*(f'skill.{i}' for i in range(14)), 'skill.tag', 'skill.cut',
                    'profile.voice1', 'profile.voice2', 'profile.favourite_colour', 'profile.popularity']:
            e._detail_row(main, replace(fields[key], section='SKILL'), values[key])
        for name in ('combined', 'individual'):
            page = self.skill_frames[name]
            ttk.Button(page, text='← Back', command=lambda: self.show_skill('main')).pack(anchor='w', padx=6, pady=(0, 10))
            self.heading(page)
            if name == 'combined':
                key = 'skill.extra.3'
                e._detail_row(page, replace(fields[key], label='Special Skills'), values[key])
                for i in range(3):
                    line = ttk.Frame(page);line.pack(fill='x', padx=6, pady=3)
                    ttk.Label(line, text=f'Setting {i+1}', width=26).pack(side='left', padx=(0, 8))
                    var = tk.StringVar(e.window);self.components.append(var)
                    actions(line)
                    ttk.Entry(line, textvariable=var, state='readonly',
                              style='SkillSetting.TEntry').pack(side='left', fill='x', expand=True)
            else:
                for i in range(3):
                    key = f'skill.extra.{i}'
                    e._detail_row(page, replace(fields[key], label=f'Setting {i+1}'), values[key])
                    e.detail_controls[key].bind('<FocusIn>', lambda event, k=key: self.sync_special(k), add='+')
                self.description = tk.StringVar(e.window)
                label = ttk.Label(page, textvariable=self.description, padding=(12, 24), justify='left', wraplength=700)
                label.pack(fill='x')
                label.bind('<Configure>', lambda event: label.configure(wraplength=max(100, event.width-24)))
        from koctool.viewers.wrestler_parameter_panel import build_parameters
        build_parameters(e, e.detail_hosts['PARAMETER'], fields.values(), values)
        e._profile_input(e.detail_hosts['MOVES'], 'finisher', 'Finisher Name', section='MOVES')
        from koctool.viewers.wrestler_moves_panel import MovePanel
        from koctool.viewers.wrestler_logic_panel import LogicPanel
        e.move_panel = MovePanel(e.detail_hosts['MOVES'], e)
        e.logic_panel = LogicPanel(e.detail_hosts['COM LOGIC'], e)
        for field in fields.values():
            if field.section in ('MATCH', 'ENTRANCE'):
                e._detail_row(e.detail_hosts[field.section], field, values[field.key])
        for name, footer in e.points_footers.items():
            footer.pack(side='bottom', fill='x', before=e.section_scrolls[name])
        self.show_skill(self.skill_page)
        self.sync_special();self.refresh_points();e._inline_palettes()

    def show_skill(self, name):
        self.skill_page = name
        for page in self.skill_frames.values():page.pack_forget()
        self.skill_frames[name].pack(fill='x')
        e = self.e
        entry = e.points_footers['SKILL'].winfo_children()[1]
        entry.configure(textvariable=e.edit_points_total if name == 'main' else self.special_remaining)
        e.section_scrolls['SKILL'].canvas.yview_moveto(0)

    def sync_special(self, key=None):
        e = self.e
        if 'skill.extra.3' not in e.detail_vars:return
        if key in ('skill.extra.0', 'skill.extra.1', 'skill.extra.2'):self.focused_special = key
        menu = e.records.details.legacy_menu
        try:
            for var, label in zip(self.components, menu.components(e.detail_vars['skill.extra.3'].get())):var.set(label)
            self.description.set('\n'.join(menu.description(e.detail_vars[self.focused_special].get())))
        except ValueError:return

    def refresh_points(self):
        e = self.e
        menu = e.records.details.legacy_menu
        values = {key: var.get() for key, var in e.detail_vars.items()}
        for key, var in e.point_vars.items():
            try:
                value = str(menu.skill_cost(key, values[key]))
            except (ValueError, KeyError):
                value = '—'
            if var.get() != value:var.set(value)
        try:
            basic, special = menu.calculate(values)
            e._point_values={key:var.get() for key,var in e.detail_vars.items() if key.startswith(('skill.','parameter.'))}
            e.edit_points_total.set(f'{basic} / {menu.limit}')
            self.special_remaining.set(f'{special} / {menu.special_limit}')
        except (ValueError, KeyError):
            e.edit_points_total.set('— / 374');self.special_remaining.set('— / 50')

    def fill_parts(self):
        e = self.e
        if getattr(e, '_parts_initialized', False):e._sync_parts();return
        e._parts_initialized = True
        e.part_choices = {};e.part_rows = {};e.part_palette_hosts = {};e.part_group_boxes = {}
        attire_rows = None
        for tab, entries in PART_TABS:
            scroll = self.part_scrolls[tab]
            for cat, label in entries:
                if cat in (16, 17):
                    if attire_rows is None:
                        from koctool.viewers.wrestler_row import paired_appearance_rows
                        attire_rows = paired_appearance_rows(scroll.content)
                    line = attire_rows[cat-16]
                else:
                    line = ttk.Frame(scroll.content);line.pack(fill='x', padx=6, pady=3)
                title = ttk.Label(line, text=label, width=26);title.pack(side='left', padx=(0, 8))
                box = ttk.Combobox(line, state='readonly', width=16)
                box.pack(side='left', fill='x', expand=True)
                holder = ttk.Frame(line, width=164, height=24);holder.pack(side='right')
                e._layout_appearance_row(line, title, box, holder)
                box._reset_row = getattr(line, '_reset_group', line)
                if cat not in (0, 2):e.part_palette_hosts[cat] = holder
                e.part_choices[cat] = box
                box.bind('<<ComboboxSelected>>', lambda event, c=cat, b=box: e.select_part(c, e.part_rows[c][b.current()][0]))
                for widget in (line, title, box):scroll.bind_wheel(widget)
            if tab == 'Face / Other':
                e.glasses_host = ttk.Frame(scroll.content);e.glasses_host.pack(fill='x')
                line = ttk.Frame(scroll.content);line.pack(fill='x', padx=6, pady=8)
                ttk.Label(line, text='Base Colors', width=26).pack(side='left', padx=(0, 8))
                from koctool.viewers.wrestler_row import actions,row_control
                actions(line)
                for cat in (0,):
                    holder = ttk.Frame(line, width=164, height=24);holder.pack(side='left')
                    holder.pack_propagate(False);e.part_palette_hosts[cat] = holder
                    row_control(holder,line)
        e._sync_parts()
