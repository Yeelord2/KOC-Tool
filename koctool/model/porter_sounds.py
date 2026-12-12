"""Native sound catalogues and atomic Audio/Name transfers for KOC Porter."""
from concurrent.futures import CancelledError
from dataclasses import replace
from koctool.model.edit_text_catalogue import EditTextCatalogue
from koctool.model.wrestler_audio import announcement_index, announcement_options, catalogue_sound_id, prepare_audio
from koctool.model.part_sound_import import sound_target, stage_sound
from koctool.archive.archive_injection import prepare_replacement, build_archive
from koctool.projects.project_replacements import ArchiveEdit

SOUND_CATEGORIES=(('theme','Entrance Theme'),('voices','Voices'),
    ('speech','Introductory Speech'),('call','Entrance Call Name'),('announcement','Ring Announcement'),
    ('precall', 'Pre-entrance Name Call · Tanaka'))
OKITA_ANNOUNCER = 3


def sound_rows(catalogue,category):
    if category=='voices':
        key='profile.voice1'
        values=catalogue.profile_options['voice1']
    else:
        cat=(21 if catalogue.modern else 19)+{'speech':0,'theme':1,'call':2,'announcement':3, 'precall':3}[category]
        key=f'entrance.{cat}'
        values=[(catalogue_sound_id(catalogue.assets.profile,r['source']),catalogue.part(cat,i))
                for i,r in enumerate(catalogue.assets.category(cat))]
    if category == 'precall':
        key = 'entrance.pre'
    return [dict(name=catalogue.read(ref),code=code,ref=ref,key=key) for code,ref in values]


def matching_announcement_takes(source_profile, source_code, target_profile, target_code):
    """Match speakers for a bulk port while preserving Okita's audio."""
    if 65535 in (source_code, target_code):
        return ()
    source_announcers = dict(announcement_options(source_profile))
    matches = []
    for announcer, _ in announcement_options(target_profile):
        if announcer == OKITA_ANNOUNCER or announcer not in source_announcers:
            continue
        try:
            announcement_index(source_profile, source_code, announcer)
            announcement_index(target_profile, target_code, announcer)
        except ValueError:
            continue
        matches.append(announcer)
    return tuple(matches)


class PorterSounds:
    def __init__(self,assets,app):
        self.assets=assets;self.app=app;self.catalogue=EditTextCatalogue(assets)
        self.accept()

    def rows(self,category):
        revision=self.assets.text.replacements
        if getattr(self,'_row_revision',None) is not revision:
            self._row_revision=revision;self._rows={}
        if category not in self._rows:self._rows[category]=sound_rows(self.catalogue,category)
        return self._rows[category]

    def accept(self):
        self.saved_names={r['ref']:r['name'] for cat,_ in SOUND_CATEGORIES for r in self.rows(cat)}
        self.saved_files={(path,i):value for path,edit in self.app.archive_edits.items()
                          for i,value in edit.replacements.items()}
        self.refresh()

    def refresh(self):self._status={}

    def addresses(self,row,*,announcer=0):
        if row['code']==65535:return ()
        if row['key'] == 'entrance.pre':
            from koctool.model.pre_entrance_calls import address
            slot = address(self.assets.profile, row['code'], self.app.current_iso_path,
                           self.app.archive_edits, self.app.replaced_files)
            return (('/DATA/' + slot[0], slot[1]),) if slot else ()
        from koctool.model.part_sound_import import project_sound_target
        archive,indices,_=project_sound_target(self.catalogue.details,row['key'],row['code'],
                                                 self.app.current_iso_path,self.app.archive_edits,
                                                 self.app.replaced_files,announcer=announcer)
        return tuple(('/DATA/'+archive,i) for i in indices)

    def status(self,category,index,*,announcer=0):
        key=category,index,announcer
        if key not in self._status:
            row=self.rows(category)[index];ref=row['ref'];original=self.catalogue.default(ref)
            changed=row['name']!=original
            pending=row['name']!=self.saved_names.get(ref,original)
            try:
                addresses=self.addresses(row,announcer=announcer)
            except ValueError:
                if not announcer or category!='announcement':raise
                addresses=()
            for path,i in addresses:
                edit=self.app.archive_edits.get(path);value=edit.replacements.get(i) if edit else None
                changed|=value is not None;pending|=value is not self.saved_files.get((path,i))
            self._status[key]=('changed' if pending else 'saved' if changed else '',changed)
        return self._status[key]

    def _name_proposal(self,row,name,edits,proposals,*,restore=False):
        c=self.catalogue;ref=row['ref']
        files,exe=c.edited_many({ref:name},restore=(ref,) if restore else ())
        if not files:return
        source=self.assets.text;path=source.iso_key
        previous=proposals.get(path) or edits.get(path)
        changes=dict(previous.replacements if previous else source.replacements)
        for number,data in files.items():
            value=prepare_replacement(source.document,number-1,data,
                mode='Match original',path='KOC Porter sound name',game_format=source.game)
            existing=changes.get(number-1)
            if existing is not None:
                # Sound labels share the edit-part catalogue with added and
                # reordered heads. Only replace the encoded text payload;
                # retain the identities and reset baselines of those edits.
                value=replace(existing,data=value.data,uncomp_size=value.uncomp_size,
                              comp_flag=value.comp_flag,path=value.path,asset_data=value.asset_data)
            changes[number-1]=value
        proposals[path]=ArchiveEdit(source.document,changes,source.game,None,source.baseline)

    def prepare_import(self,category,index,source,audio,name,pcm,rate,iso,edits,files,*,announcer=0,paired=None):
        row=self.rows(category)[index];proposals={}
        if audio:
            if pcm is None:raise ValueError('Choose a source sound with audio.')
            addresses=self.addresses(row,announcer=announcer)
            from koctool.model.pre_entrance_calls import stage, with_companion
            if category == 'precall':
                update = stage(self.assets.profile, row['code'], pcm, rate, iso, edits, files, source['name'])
            else:
                update = stage_sound(self.catalogue.details,row['key'],row['code'],iso,edits,files,pcm,rate,
                                     source['name'],announcer=announcer)
            if paired and category == 'announcement' and not announcer:
                owner, cancelled = paired
                update = with_companion(update, owner.assets.profile, source['code'], owner.path,
                                        owner.edits, owner.files, self.assets.profile, row['code'],
                                        iso, edits, files, cancelled, source['name'])
            path, edit, _ = update
            self._track_audio(edit, row, (i for _, i in addresses))
            proposals[path]=edit
        if name and category != 'precall':self._name_proposal(row,source['name'],edits,proposals)
        return [(path,edit,build_archive(edit.base,edit.replacements,edit.game)) for path,edit in proposals.items()]

    @staticmethod
    def _track_audio(edit, row, indices):
        key = ('sound', row['key'], row['code'])
        for index in indices:
            value = edit.replacements[index]
            edit.replacements[index] = replace(value, row_keys=tuple(dict.fromkeys((*value.row_keys, key))))

    def prepare_announcement_batch(self, index, source_row, source, copy_name, iso, edits, files, cancelled, *, link_intro=True):
        """Convert available takes against one archive snapshot and stage them together."""
        from koctool.model.part_sound_import import _archive, _current, _staged, encode_sound

        row = self.rows('announcement')[index]
        source_catalogue = EditTextCatalogue(source.assets)
        matches = matching_announcement_takes(source.assets.profile, source_row['code'],
                                              self.assets.profile, row['code'])
        if len(matches) < 2:
            raise ValueError('Choose source and destination slots with multiple matching announcer takes.')
        archive, _, _ = sound_target(self.catalogue.details, row['key'], row['code'])
        path, document, game, changes, baseline = _archive(archive, iso, edits, files)
        payloads, imported, silent = {}, [], []
        for announcer in matches:
            if cancelled.is_set():
                raise CancelledError()
            result = prepare_audio(source_catalogue.details, source_row['key'], source_row['code'],
                                   source.path, source.edits, source.files, cancelled, announcer=announcer)
            if cancelled.is_set():
                raise CancelledError()
            if result is None or not result[0].any():
                silent.append(announcer)
                continue
            pcm, rate = result
            _, (entry,), kind = sound_target(self.catalogue.details, row['key'], row['code'],
                                              announcer=announcer)
            original = _current(document, changes, entry)
            payloads[entry], = encode_sound(kind, (original,), pcm, rate)
            imported.append(announcer)
        if cancelled.is_set():
            raise CancelledError()
        if not payloads:
            raise ValueError('The matching source takes contain no audio.')
        _, audio_edit, audio_plan = _staged(path, document, game, changes, baseline, payloads, source_row['name'])
        self._track_audio(audio_edit, row, payloads)
        if link_intro and 0 in imported and self.assets.profile == 'SLPM_656.02':
            from koctool.model.pre_entrance_calls import with_companion
            path, audio_edit, audio_plan = with_companion(
                (path, audio_edit, audio_plan), source.assets.profile, source_row['code'], source.path,
                source.edits, source.files, self.assets.profile, row['code'], iso, edits, files,
                cancelled, source_row['name'])
        proposals = [(path, audio_edit, audio_plan)]
        if copy_name:
            name_edits = {}
            self._name_proposal(row, source_row['name'], edits, name_edits)
            proposals.extend((key, edit, build_archive(edit.base, edit.replacements, edit.game))
                             for key, edit in name_edits.items())
        return proposals, imported, silent

    def prepare_reset(self,category,index,edits,*,announcer=0):
        row=self.rows(category)[index];proposals={}
        for path,i in self.addresses(row,announcer=announcer):
            original=edits.get(path)
            if original is None or i not in original.replacements:continue
            edit=proposals.get(path)
            if edit is None:edit=replace(original,replacements=dict(original.replacements));proposals[path]=edit
            edit.replacements.pop(i,None)
        self._name_proposal(row,self.catalogue.default(row['ref']),edits,proposals,restore=True)
        return [(path,edit,build_archive(edit.base,edit.replacements,edit.game)) for path,edit in proposals.items()]
