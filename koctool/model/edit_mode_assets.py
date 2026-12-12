"""Read-only asset snapshots and validated replacement plans for Edit Mode."""
from koctool.model.edit_catalog import outfit_shape_source
import copy
from collections import OrderedDict
from dataclasses import replace
from pathlib import Path
from threading import Event

from koctool.archive.archive_injection import parse_archive, build_archive
from koctool.archive.auto_replace import prepare_auto_replacement
from koctool.archive.file_types import decoded_entry
from koctool.model.edit_mode import PROFILES, KOC1_JUDOGI, model_id, allowed_rows
from koctool.model.edit_catalog import CATEGORY_SLOTS, using_catalogue
from koctool.model.edit_text import EditText
from koctool.model.materials import model_materials, material_mapping
from koctool.model.texture_catalog import TextureSourceIndex, source_signatures
from koctool.model.texture_sets import compatible_sets, PictureRef, TextureSet
from koctool.viewers.ArchivePreview import preview_payload
from koctool.viewers.ModelViewer import prepare_preview_scene


def filename(entry):
    return entry.filename or f'file{entry.index}{entry.ext}'


class EditModeAssets:
    def __init__(self, profile, document, files, replacements=None, baseline=None, executable=b''):
        self.profile, self.document, self.original_files = profile, document, files
        self.archive = PROFILES[profile][0]
        self.iso_key = '/DATA/' + self.archive
        self.game = document.game_format
        self.baseline = baseline
        self.executable = executable
        self.text = None
        from koctool.model.edit_palettes import PaletteEngine
        self.palette_engine = PaletteEngine(profile,executable)
        self._scenes = OrderedDict()
        self.install(replacements or {})

    @classmethod
    def open(cls, path, project_edits=None, project_files=None, *, include_presets=True, progress=None):
        from koctool.iso.inventory_reader import IsoImage
        from koctool.archive.ArchiveTool import _document_files
        if progress:progress("Reading source archive…",0)
        with IsoImage(path) as iso:
            archive = PROFILES[iso.serial][0]
            target = next(e for e in iso.entries if e.name == archive)
            edit = (project_edits or {}).get(target.path)
            baseline = edit.baseline_replacement if edit else (project_files or {}).get(target.path)
            if edit:
                document = edit.base
            else:
                from koctool.archive.source_mapping import region
                from koctool.iso.inventory_reader import SECTOR
                data = (Path(baseline).read_bytes() if baseline else
                        region(iso.path, target.location * SECTOR, target.size))
                document = parse_archive(data,iso.game)
            files = _document_files(document,archive,progress=progress,cached=True)
            if progress:progress("Reading part names and Default Color Presets…",96)
            executable_entry = next(e for e in iso.entries if e.name == iso.serial)
            replacement = (project_files or {}).get(executable_entry.path)
            from koctool.projects.file_replacement import FileReplacement
            executable = replacement.data if isinstance(replacement,FileReplacement) else Path(replacement).read_bytes() if replacement else iso.read_entry(executable_entry)
            result = cls(iso.serial,document,files,edit.replacements if edit else {},baseline,executable)
            result.executable_key = executable_entry.path
            result.original_executable = iso.read_entry(executable_entry) if replacement else executable
            result.text = EditText.open(iso,project_edits or {},project_files or {})
            from koctool.model.expanded_assets import annotate_heads
            annotate_heads(result)
            from koctool.model.edit_presets import load_presets
            result.presets = load_presets(result) if include_presets else []
            return result

    def category(self, cat):
        from koctool.model.edit_catalog import category
        return self.text.categories.get(str(cat),[]) if self.text else category(self.profile,cat)

    def catalogue(self):
        from koctool.model.edit_catalog import catalogs
        return using_catalogue(self.profile,self.text.categories if self.text else catalogs()[self.profile]['categories'])

    def select(self, state, cat, index):
        if cat in ((19,20) if self.profile=='SLPM_656.02' else (18,)):
            from koctool.model.part_preview import preview_selection
            state.__dict__.update(preview_selection(self,state,cat,index).__dict__);return
        with self.catalogue():state.select(self.profile,cat,index)

    def allowed(self, cat, state):
        catalogue=self.text.categories if self.text else None
        if getattr(self,'_allowed_catalogue',None) is not catalogue:
            self._allowed_catalogue=catalogue;self._allowed_cache={}
        cache=getattr(self,'_allowed_cache',None)
        if cache is None:cache=self._allowed_cache={}
        from koctool.model.edit_eligibility import selection_gate
        with self.catalogue():gate=selection_gate(self.profile,state,cat)
        key=(cat,state.body_shape,state.outfit_shape if cat==17 else 0,state.head if cat==15 else 0,
             state.entrance_head if cat==15 else 0,state.sources.get(17) if cat==17 else None,gate)
        if key not in cache:
            with self.catalogue():cache[key]=allowed_rows(self.profile,cat,state)
        return cache[key]

    def install(self, replacements):
        self.replacements = dict(replacements)
        self.files = [copy.copy(e) for e in self.original_files]
        from koctool.archive.ArchiveTool import ArchiveFile
        from koctool.archive.file_types import detect_asset
        for i in sorted(replacements):
            replacement=replacements[i]
            if i>=len(self.files):
                if i!=len(self.files):raise ValueError('New asset IDs must be consecutive.')
                entry=ArchiveFile(i+1,0,len(replacement.data),replacement.uncomp_size,replacement.comp_flag,'.bin',replacement.data,replacement.append_group)
                entry.asset_type=detect_asset(replacement.data,compressed=bool(replacement.comp_flag),allocated_size=replacement.uncomp_size)
                entry.ext=entry.original_ext=entry.asset_type.extension;entry.group=i;entry.classification_error=''
                self.files.append(entry)
            entry = self.files[i]
            # Reserved slots in a previously built expanded ISO start empty.
            # Classify their first real payload when a later head uses them.
            if not entry.block_size and replacement.data:
                entry.asset_type=detect_asset(replacement.data,compressed=bool(replacement.comp_flag),allocated_size=replacement.uncomp_size)
                entry.ext=entry.original_ext=entry.asset_type.extension;entry.classification_error=''
            entry.data = replacement.data
            entry.block_size = len(replacement.data)
            entry.uncomp_size = replacement.uncomp_size
            entry.comp_flag = replacement.comp_flag
            entry.modified = True
        # Companions and source associations must point at this snapshot.
        from koctool.model.source_associations import associate_sources
        associate_sources(self.files)
        from koctool.model.expanded_assets import annotate_heads
        annotate_heads(self)
        self.context = TextureSourceIndex(e for e in self.files if e.asset_type.family == 'texture')
        self._scenes.clear()
        self._assembly_geometry={}
        self._prop_scenes=OrderedDict()
        self._hand_scenes=OrderedDict()
        self.palette_engine.cache.clear()

    def _model(self, number, cancelled):
        if number in self._scenes:
            self._scenes.move_to_end(number)
            return self._scenes[number]
        if not 1 <= number <= len(self.files):
            raise ValueError('The selected model is outside this archive.')
        entry = self.files[number-1]
        data = preview_payload(entry.data,entry.block_size,entry.uncomp_size,bool(entry.comp_flag))
        scene = prepare_preview_scene(data)
        from koctool.model.materials import required_texture_materials
        materials = required_texture_materials(data,scene['blocks'],scene['geometry_cache'])
        choices = compatible_sets(materials,self.context,entry,cancelled)
        choices = [s for s in choices if s.count == len(materials)]
        if not choices:
            raise ValueError(f'{filename(entry)} has no complete allocation for its material slots.')
        result = entry,scene,materials,choices
        if not cancelled.is_set():
            self._scenes[number] = result
            while len(self._scenes) > 8:
                self._scenes.popitem(last=False)
        return result

    def _special_outfit(self, state, selected, materials):
        """Entrance T-shirts/judogi reuse body models and select linked body banks."""
        index = state.choices.get(17)
        rows=self.category(17)
        row=rows[index] if index is not None and 0<=index<len(rows) else None
        shape=outfit_shape_source(self.profile,row) if row else None
        if shape!=state.outfit_shape:
            allowed=allowed_rows(self.profile,17,state)
            if not allowed:return selected
            index,row=allowed[0]
        if state.outfit_shape == 1:
            from koctool.model.edit_catalog import appearance_source
            selectors = {slot:appearance_source(self.profile,17,row) for slot in range(4)}
        else:
            if self.profile == 'SLPM_656.02':
                # EE 0x3A82D0 / ELF 0x2A92D0: upper, elbows, ring, knees.
                pos = 0x2A92D0 + row['source'] * 4
                upper,elbow,ring,knee = self.executable[pos:pos+4]
            else:
                upper,elbow,ring,knee = KOC1_JUDOGI[row['source']]
            selectors = dict.fromkeys(range(4),upper)
            selectors.update(dict.fromkeys((12,13),elbow))
            selectors.update(dict.fromkeys((4,5,6),ring))
            selectors.update(dict.fromkeys((10,11),knee))
        from koctool.model.body_textures import body_tables
        from koctool.codecs.part_map import parse_part_map
        entry = self.files[model_id(self.profile,state)-1]
        offsets = parse_part_map(preview_payload(*entry.texture_part_map))
        refs = {r.slot:r for r in selected.pictures}
        for slot,source in selectors.items():
            if slot not in refs:
                continue
            bank = next(g for g in body_tables()[self.profile]['groups'] if slot in g['slots'])
            number = bank['base'] + bank['stride']*source + slot-bank['slots'][0]
            entry = self.files[number-1]
            signatures = source_signatures(entry)
            if len(signatures) != 1:
                raise ValueError('Entrance picture bank requires a single picture per file.')
            t,c,w,h,p = signatures[0]
            refs[slot] = PictureRef(entry,0,(t+offsets[slot],c+offsets[slot],w,h,p),slot)
        pictures = tuple(refs.values())
        count = len(material_mapping(materials,[r.signature for r in pictures]))
        if count != len(materials):
            raise ValueError('The entrance design does not cover this model\'s materials.')
        return TextureSet(row['name'],pictures,count,component_slots=tuple(selectors),
                          edit_category=17,edit_index=index,display_name=row['name'])

    def prepare(self, state, cancelled=None, *, complete=False):
        with self.catalogue():
            if state.active in ((19,20) if self.profile=='SLPM_656.02' else (18,)):
                from koctool.model.edit_assembly import prepare_complete
                return prepare_complete(self,state,cancelled or Event(),only_props=True)
            if complete:
                from koctool.model.edit_assembly import prepare_complete
                return prepare_complete(self,state,cancelled or Event())
            if state.active in (9,10):
                from koctool.model.edit_assembly import prepare_hand_preview
                return prepare_hand_preview(self,state,cancelled or Event())
            return self._prepare_part(state,cancelled)

    def _prepare_part(self, state, cancelled=None):
        cancelled = cancelled or Event()
        if cancelled.is_set():
            return None
        entry,scene,materials,choices = self._model(model_id(self.profile,state),cancelled)
        if cancelled.is_set():
            return None
        selected = choices[0]
        actual = {}
        for cat,index in state.choices.items():
            if cat not in CATEGORY_SLOTS:
                continue
            choice = next((s for s in choices if (s.edit_category,s.edit_index)==(cat,index)),None)
            if choice:
                # EditSelection already resolves links and their removal.
                # Replaying each record's whole chain here resurrects cleared
                # sleeves/tights and overwrites independent part selections.
                selected = replace(choice,component_slots=CATEGORY_SLOTS[cat]).with_current_components(selected)
                actual[cat] = index
        active_choice = next((s for s in choices if (s.edit_category,s.edit_index) ==
                              (state.active,state.choices.get(state.active))),None)
        if active_choice:
            selected = replace(active_choice,pictures=selected.pictures)
        if state.sources and state.active not in (0,5,15):
            selected = self._stored_sources(state,selected,materials)
        if state.active in (16,17) and state.outfit_shape in (1,2):
            selected = self._special_outfit(state,selected,materials)
            actual[17] = selected.edit_index
        if cancelled.is_set():
            return None
        pictures = selected.load(self.context)
        pictures = self.palette_engine.pictures(self,selected.pictures,pictures,state)
        if len(material_mapping(materials,[p[3]['signature'] for p in pictures])) != len(materials):
            raise ValueError('Incomplete texture allocation.')
        prepared = dict(scene,automatic_result=(pictures,selected.name,selected.count,1))
        refs = { (r.entry.index,r.index):r for r in selected.pictures }
        cards = [dict(file_id=r.entry.index,picture=r.index,image=p[1],slot=r.slot,name=getattr(r.entry,'filename',None),
                      palette_active=state.active,palette=p[3]['palette'],palette_controls=p[3]['palette_controls'],
                      recoloured=p[3].get('recoloured') or {})
                 for r,p in zip(selected.pictures,pictures)]
        from koctool.model.part_preview import part_slots
        return dict(entry=entry,scene=prepared,choice=selected,choices=choices,cards=cards,part_slots=part_slots(self,state,selected),
                    texture_ids=list(dict.fromkeys(n for n,_ in refs)),actual=actual,state=copy.deepcopy(state))

    def _stored_sources(self,state,selected,materials):
        """Stored appearances carry source selectors, not edit catalogue row IDs."""
        from koctool.model.body_textures import body_tables
        from koctool.codecs.part_map import parse_part_map
        model=self.files[model_id(self.profile,state)-1]
        offsets=parse_part_map(preview_payload(*model.texture_part_map))
        refs={r.slot:r for r in selected.pictures}
        for cat,source in state.sources.items():
            for slot in CATEGORY_SLOTS.get(cat,()):
                if slot not in refs:continue
                bank=next(g for g in body_tables()[self.profile]['groups'] if slot in g['slots'])
                from koctool.model.expanded_assets import bank_sources
                if source not in bank_sources(self,bank):raise ValueError('This appearance requires an unavailable texture bank.')
                number=bank['base']+bank['stride']*source+slot-bank['slots'][0]
                entry=self.files[number-1];signatures=source_signatures(entry)
                if len(signatures)!=1:raise ValueError('Stored appearance expects one picture per body texture.')
                t,c,w,h,p=signatures[0]
                refs[slot]=PictureRef(entry,0,(t+offsets[slot],c+offsets[slot],w,h,p),slot)
        pictures=tuple(refs.values());count=len(material_mapping(materials,[r.signature for r in pictures]))
        if count!=len(materials):raise ValueError('Stored appearance does not cover the model materials.')
        return replace(selected,pictures=pictures,count=count)

    def stage(self, number, path=None, *, picture=None, keep=None):
        """Return an immutable proposal. No project state changes on failure. ``keep``: the picture's palette
        entries the game recolours, as shown (a preview card's ``recoloured``), kept by an imported image."""
        if path is not None:
            path = Path(path)
            if path.stat().st_size > 128*1024*1024:
                raise ValueError('Replacement exceeds the 128 MiB limit.')
        return self.stage_bytes(number, Path(path).read_bytes() if path is not None else None,
                                path=str(path or ''), picture=picture, keep=keep)

    def read_file(self, number):
        entry = self.files[number-1]
        return preview_payload(entry.data,entry.block_size,entry.uncomp_size,bool(entry.comp_flag))

    def stage_bytes(self, number, data=None, *, path='', picture=None, changes=None, keep=None):
        """Shared in-memory import path; validate against the allocated target."""
        changes = dict(self.replacements if changes is None else changes)
        if data is None:
            changes.pop(number-1,None)
        else:
            if len(data) > 128*1024*1024:
                raise ValueError('Replacement exceeds the 128 MiB limit.')
            # Converting one picture must preserve earlier changes to other
            # pictures of this same file. Use the current file as template.
            document = self.document
            if number>len(document.entries):
                from koctool.archive.archive_injection import appended_document
                document=appended_document(document,changes)
            if number-1 in changes:
                current = changes[number-1]
                original = document.entries[number-1]
                current_entry = replace(original,offset=0,block_size=len(current.data),
                                        uncomp_size=current.uncomp_size,comp_flag=current.comp_flag)
                entries = list(document.entries);entries[number-1] = current_entry
                document = replace(document,data=current.data,entries=tuple(entries))
            prepared = prepare_auto_replacement(document,number-1,data,path=str(path),
                game_format=self.game,picture_index=picture,target_type=self.files[number-1].asset_type,keep=keep)
            payload = prepared.asset_data
            original = self.original_files[number-1] if number<=len(self.original_files) else self.files[number-1]
            if original.asset_type.family == 'model':
                before = prepare_preview_scene(decoded_entry(self.document,number-1) if number<=len(self.original_files) else self.read_file(number))
                after = prepare_preview_scene(payload)
                expected = {m.signature for m in model_materials(before['model_data'],before['blocks']).values()}
                actual = {m.signature for m in model_materials(payload,after['blocks']).values()}
                if actual != expected:
                    raise ValueError('Replacement model uses different material slots. Use the original model as the conversion template.')
            else:
                test = copy.copy(original);test.data=payload;test.block_size=test.uncomp_size=len(payload);test.comp_flag=0
                if source_signatures(test) != source_signatures(original):
                    raise ValueError('Replacement texture must preserve the allocated picture sizes and material slots.')
            if number-1 in changes:
                previous = changes[number-1]
                remaining = tuple(r for r in previous.painted_hair if picture is not None and r[0] != picture)
                prepared = replace(prepared, append_group=previous.append_group, creation=previous.creation,
                                   painted_hair=remaining)
            changes[number-1] = prepared
        plan = build_archive(self.document,changes,self.game)
        return changes,plan
