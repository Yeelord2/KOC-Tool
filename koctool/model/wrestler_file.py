"""Portable, same-edition .kocedit files. Never deserialize code or extract paths."""
from dataclasses import dataclass, field
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import struct
from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED, BadZipFile

from koctool.archive.archive_injection import build_archive
from koctool.model import wrestler_additions as ii, legacy_wrestler_additions as old
from koctool.model.edit_presets import SPECS, short, string, wrestler_name
from koctool.model.wrestler_import import Source, snapshot, destination_promotions, stage_text
from koctool.model.wrestler_records import STRIDES, WrestlerRecords, MODERN
from koctool.projects.file_replacement import FileReplacement
from koctool.projects.project_replacements import ArchiveEdit

FILTER = 'KOC full wrestler edits (*.kocedit)'
LIMIT = 192 * 1024 * 1024
MANIFEST = 'wrestler.json'


@dataclass
class Edit:
    game: str
    name: str
    promotion: str
    weight: int
    records: list
    parts: dict
    sounds: dict
    blobs: dict

    @property
    def count(self):
        return len(self.records) if self.game == MODERN else 4

    def store(self, raw):
        raw = bytes(raw)
        key = sha256(raw).hexdigest()
        self.blobs[key] = raw
        if sum(map(len, self.blobs.values())) > LIMIT:
            raise ValueError('This wrestler exceeds the 192 MiB edit limit.')
        return key

    def pack(self):
        doc = dict(format='KOC full edit', version=1, game=self.game, name=self.name,
                   promotion=self.promotion, weight=self.weight, records=[r.hex() for r in self.records],
                   parts=self.parts, sounds=self.sounds)
        raw = json.dumps(doc, ensure_ascii=False, separators=(',', ':')).encode()
        result = BytesIO()
        with ZipFile(result, 'w', ZIP_DEFLATED, compresslevel=2) as z:
            z.writestr(MANIFEST, raw)
            for key, value in self.blobs.items():
                z.writestr(key, value)
        data = result.getvalue()
        if len(raw) > 262144 or len(data) > LIMIT or len(self.blobs) > 512 or len(raw)+sum(map(len,self.blobs.values())) > LIMIT:
            raise ValueError('This wrestler exceeds the edit file limits.')
        return data


def read_file(path, profile):
    with Path(path).open('rb') as f:
        return unpack(f.read(LIMIT+1), profile)


def unpack(data, profile):
    if len(data) > LIMIT:
        raise ValueError('The edit exceeds 192 MiB.')
    try:
        with ZipFile(BytesIO(data)) as z:
            entries = z.infolist()
            if (not 1 <= len(entries) <= 513 or len(set(z.namelist())) != len(entries)
                    or sum(i.file_size for i in entries) > LIMIT or z.getinfo(MANIFEST).file_size > 262144
                    or any(i.compress_type not in (ZIP_STORED, ZIP_DEFLATED) or i.flag_bits & 1 for i in entries)):
                raise ValueError('Invalid or oversized wrestler package.')
            doc = json.loads(z.read(MANIFEST))
            if (not isinstance(doc, dict) or doc.get('format') != 'KOC full edit'
                    or type(doc.get('version')) is not int or doc['version'] != 1):
                raise ValueError('Choose a supported .kocedit file.')
            if doc.get('game') != profile or profile not in SPECS:
                raise ValueError('This edit needs the same game edition it was exported from. Use KOC Porter for cross-game transfers.')
            if (type(doc['weight']) is not int or doc['weight'] not in range(4)
                    or not all(isinstance(doc[k], dict) for k in ('parts','sounds'))
                    or not all(isinstance(doc[k], str) and len(doc[k]) <= 256 for k in ('name','promotion'))
                    or not isinstance(doc['records'], list)):
                raise ValueError('Invalid wrestler information.')
            rows = [bytes.fromhex(r) for r in doc['records']]
            modern = profile == MODERN
            if (modern and not 1 <= len(rows) <= 8 or
                    tuple(map(len, rows)) != ((ii.SIZE,)*len(rows) if modern else STRIDES)):
                raise ValueError('Missing or incomplete native wrestler records.')
            if not modern and any(r[0x50] not in (0,1) for r in rows[3:7]):
                raise ValueError('One of the attires selects an invalid gameplay bank.')
            for i,r in enumerate(rows if modern else rows[:1]):
                if modern:
                    name = wrestler_name(string(r[4:19]), string(r[19:40]), r[122]&4, r[122]&3)
                    string(r[40:73])
                    string(r[73:122])
                else:
                    name = wrestler_name(string(r[72:88]), string(r[88:112]), short(r,112), short(r,114))
                if i==0 and name!=doc['name']:
                    raise ValueError('The edit name does not match the stored wrestler.')
                if not name or any(c in name for c in '\r\n'):
                    raise ValueError('An attire is missing its wrestler name.')
            blobs = {}
            for i in entries:
                if i.filename == MANIFEST:
                    continue
                raw = z.read(i)
                if sha256(raw).hexdigest() != i.filename:
                    raise ValueError('A packaged asset is damaged.')
                blobs[i.filename] = raw
            return Edit(profile, doc['name'], doc['promotion'], doc['weight'], rows, doc['parts'], doc['sounds'], blobs)
    except (BadZipFile, KeyError, TypeError, UnicodeError, RecursionError, json.JSONDecodeError) as exc:
        raise ValueError('This is not a complete .kocedit file.') from exc


def export_bytes(model, identity, context):
    from koctool.model import wrestler_file_parts, wrestler_file_audio
    row = model.row(identity)
    if row is None:
        raise ValueError('Choose a wrestler first.')
    rec = model.records
    number, index = row.wrestler_key
    text = rec.text
    if model.modern:
        ds, _ = ii.split(text.read(number))
        d = ds[index]
        by_offset = {r.name_offset:r for r in rec.rows if r.wrestler_key == row.wrestler_key}
        payloads = []
        for slot, record_index in enumerate(ii.slots.refs(d),1):
            p = 16 + 64*len(ds) + ii.SIZE*record_index
            if p not in by_offset:
                raise ValueError(f'Attire {slot} has no matching named record.')
            payloads.append(bytes(rec.data(by_offset[p])[p:p+ii.SIZE]))
        weight = d[15]
    else:
        arrays = old.split(text.read(number), text.read(number+1))
        payloads = [array[index] for array in arrays]
        weight = 0
    names = rec.stable_names(row)
    first = payloads[0]
    name = (wrestler_name(string(first[4:19]),string(first[19:40]),first[122]&4,first[122]&3)
            if model.modern else wrestler_name(string(first[72:88]),string(first[88:112]),short(first,112),short(first,114)))
    edit = Edit(model.profile, name,
                names[row.stable] if 0 <= row.stable < len(names) else '', weight, payloads, {}, {}, {})
    context.check()
    context.progress('Collecting heads, outfits and textures…')
    wrestler_file_parts.collect(edit, model.assets, context)
    context.progress('Collecting voices and entrance audio…')
    wrestler_file_audio.collect(edit, Source(model.assets, model.iso, model.edits, model.files), rec.details, context)
    context.check()
    context.progress('Packing all attires…')
    return edit.pack()


def modern_roster(a, edit, rows, target, promotion, context):
    text = a.text
    if target is None:
        # Only weight class is a portable descriptor property. Never take slot IDs,
        # availability, sort order or reserved bytes from a file.
        descriptor = bytearray(64)
        descriptor[15] = edit.weight
        raw, idx = ii.copy_to_roster(text.read(2000), descriptor, rows, promotion)
        baseline, other = ii.copy_to_roster(ii.defaults(text,2000), descriptor, rows, promotion)
        if idx != other or struct.unpack_from('<II', a.executable, ii.SYNC_OFFSET) not in (
                (ii.SYNC_ORIGINAL,0), (ii.SYNC_EXPANDED,0)):
            raise ValueError('The roster or mode synchronization layout is unsupported.')
        exe = bytearray(a.executable)
        struct.pack_into('<I', exe, ii.SYNC_OFFSET, ii.SYNC_EXPANDED)
        a.executable = a.palette_engine.exe = bytes(exe)
        stage_text(a, {2000:raw}, {2000:baseline})
    else:
        idx = target[1]
        ds, rs = ii.split(text.read(2000))
        if ii.is_created_slot(ds[idx],rs):
            raise ValueError('Memory-card slots are protected.')
        for slot in range(ii.slots.count(ds[idx])+1, len(rows)+1):
            context.check()
            # Use the editor's mode expansion and creation baseline rules.
            changes, _, _, _ = ii.prepare(a,2000,idx,1,operation='attire')
            text.install(changes)
        raw = text.read(2000)
        ds,rs = ii.split(raw)
        d = bytearray(ds[idx])
        d[15] = edit.weight
        ds[idx] = bytes(d)
        refs = [i for desc in ds for i in ii.slots.refs(desc)]
        for slot, r in enumerate(rows,1):
            pos = ii.slots.refs(d)[slot-1]
            original = rs[pos]
            if refs.count(pos)!=1 or short(original,0)!=idx or original[2]&3 != (slot-1)&3:
                raise ValueError('An attire is shared or points to a different wrestler.')
            rs[pos] = original[:2] + bytes([(r[2]&252)|((slot-1)&3),original[3]]) + bytes(r[4:])
        stage_text(a,{2000:ii.join(raw,ds,rs)})
    return 2000,idx,1


def legacy_roster(a, rows, target, promotion):
    from koctool.model.legacy_created_capacity import patch_link
    n = SPECS[a.profile][0]
    text = a.text
    if target is None:
        source = [[r] for r in rows]
        data, header, idx = old.copy_to_roster(text.read(n),text.read(n+1),source,0,promotion)
        base, head, other = old.copy_to_roster(ii.defaults(text,n),ii.defaults(text,n+1),source,0,promotion)
        if idx != other:
            raise ValueError('Mismatched roster baseline.')
        stage_text(a,{n:data,n+1:header},{n:base,n+1:head})
        a.executable = a.palette_engine.exe = patch_link(a.executable,a.profile)
    else:
        idx = target[1]
        arrays = old.split(text.read(n),text.read(n+1))
        for bank, r in enumerate(rows[:13]):
            if bank in (1,2):
                r[0x34] = arrays[bank][idx][0x34]
            arrays[bank][idx] = bytes(r)
        stage_text(a,{n:b''.join(b''.join(array) for array in arrays)})
    return n,idx,1


@dataclass
class ImportAssets:
    """Per-operation state, shared by every attire. Only cache newly allocated IDs."""
    existing_only: bool = False
    parts: dict = field(default_factory=dict)
    sounds: dict = field(default_factory=dict)

    def require_new(self, kind, name):
        if self.existing_only:
            raise ValueError(f'No matching {kind} for “{name}”. Nothing was imported. '
                             'Uncheck “Only use existing parts and sounds” to allow new slots.')

    def summary(self):
        if not self.parts and not self.sounds:
            return 'No new parts or sounds.'
        added = []
        for count, label in ((len(self.parts), 'part set'), (len(self.sounds), 'sound selection')):
            if count:
                added.append(f'{count} {label}' + ('s' if count != 1 else ''))
        return 'Added ' + ' and '.join(added) + '.'


def import_edit(model, edit, context, *, promotion=None, target=None, assets=None):
    from koctool.model import wrestler_file_parts, wrestler_file_audio
    if assets is None:
        assets = ImportAssets()
    assets.parts.clear()
    assets.sounds.clear()
    if model.profile != edit.game:
        raise ValueError('The selected game changed.')
    if target is None:
        if promotion not in {p.id for p in destination_promotions(model.assets)}:
            raise ValueError('Choose an available promotion.')
    else:
        row = model.row(target)
        if (row is None or row.appearance.file != SPECS[model.profile][0]
                or row.section != 'Default appearances' or target[3] != 0):
            raise ValueError('Choose a normal-roster wrestler to replace.')
    context.check()
    a = snapshot(model.assets)
    rows = list(map(bytearray, edit.records))
    context.progress('Matching heads and attire parts…')
    a = wrestler_file_parts.install(edit, a, rows, context, assets)
    owner = Source(a, model.iso, dict(model.edits), dict(model.files))
    context.progress('Matching sounds and announcer takes…')
    wrestler_file_audio.install(edit, owner, rows, context, assets)
    context.progress('Preparing the roster…')
    dest = (modern_roster(a,edit,rows,target,promotion,context) if model.modern
            else legacy_roster(a,rows,target,promotion))
    fresh = WrestlerRecords(a)
    imported = [r for r in fresh.rows if r.wrestler_key == dest[:2] and r.appearance.costume <= edit.count]
    if len(imported) != edit.count:
        raise ValueError('The imported attire count is inconsistent.')
    from koctool.model.moveset_file import move_values
    for r in imported:
        context.check()
        context.progress(f'Checking attire {r.appearance.costume} of {edit.count}…')
        profile = fresh.profile(r)
        if model.modern:
            from koctool.model.short_name_fit import validate_short_name
            validate_short_name(profile['first'],a.executable,fullwidth=False)
        values = fresh.details.read(r)
        moves = {f.key:values[f.key] for f in fresh.details.fields(r) if f.section=='MOVES'}
        move_values(fresh,r,moves)
        for active in (0,15):
            state = fresh.selection(r)
            state.active = active
            a.prepare(state, getattr(context,'cancelled',None), complete=True)
    context.progress('Checking the updated archives…')
    for archive in (a.text, a):
        if archive is a and a.replacements == model.assets.replacements:
            continue
        key = archive.iso_key
        owner.edits[key] = ArchiveEdit(archive.document,archive.replacements,archive.game,None,archive.baseline)
        owner.files[key] = build_archive(archive.document,archive.replacements,archive.game)
    edits = {k:v for k,v in owner.edits.items() if v is not model.edits.get(k)}
    files = {k:owner.files[k] for k in edits}
    if a.executable != model.assets.executable:
        files[a.executable_key] = FileReplacement(a.executable)
    context.check()
    return edits,files,dest
