"""Read complete stored appearances from the project's live wrestler databases."""
from koctool.model.edit_catalog import selector_index
import struct
from dataclasses import dataclass, replace
from koctool.model.edit_mode import EditSelection, HEAD_COUNTS, legacy_entrance_glasses
from koctool.model.edit_catalog import CATEGORY_SLOTS, appearance_source

SPECS={'SLPM_656.02':(2000,2003),'SLPM_651.76':(4,23,25,27,29),'SLPM_652.06':(5,25,27,29,31,33,35)}
II_FIELDS={6:0x16,7:0x1C,8:0x22,9:0x28,10:0x2E,11:0x34,12:0x3A,13:0x40,14:0x46,17:0x54}
OLD_FIELDS={6:6,7:8,8:10,9:12,10:14,11:16,12:18,13:20,14:22,17:28}

def string(data):return data.split(b'\0',1)[0].decode('cp932').strip()
def short(data,offset):return struct.unpack_from('<H',data,offset)[0]

def wrestler_name(first,last,flip,separator):
    parts=[first,last]
    if flip:parts.reverse()
    return ('　','','・','＝')[separator if 0<=separator<4 else 0].join(p for p in parts if p)

@dataclass(frozen=True)
class Appearance:
    name: str
    costume: int
    file: int
    offset: int
    data: bytes
    roster: int
    group: str
    sample_name: str = ''
    menu_index: int | None = None

    @property
    def label(self):return f'{self.sample_name or self.name} · {self.costume}'

    def selection(self,assets):
        d=self.data;modern=assets.profile=='SLPM_656.02'
        s=EditSelection(active=4,preset_name=self.label)
        if modern:
            s.body_type,s.body_size,s.body_shape=d[1:4]
            s.head,s.entrance_head=short(d,6),short(d,0x4C);s.outfit_shape=short(d,0x52)
            s.head_flags=(short(d,0x6A),short(d,0x6C))
            s.mask_enabled=(bool(d[0x10]),bool(d[0x5A]));s.mask_alpha=(d[0x11],d[0x5B])
            s.belt,s.accessory=d[0x68:0x6A]
            s.palettes.update(skin=short(d,4),hair=short(d,8),eyes=d[0xA])
            for cat,pos in II_FIELDS.items():
                s.sources[cat]=short(d,pos)
                for i in range(2):s.palettes[f'{cat}.{i}']=short(d,pos+2+2*i)
            for cat,pos in ((0,0xC),(15,0x4E),('mask0',0x12),('mask1',0x5C)):
                for i in range(2):s.palettes[f'{cat}.{i}']=short(d,pos+2*i)
        else:
            s.head,s.entrance_head=short(d,0),short(d,0x18)
            s.body_type,s.body_size,s.body_shape=d[3:6];s.outfit_shape=short(d,0x1A)
            # Red refresh EE 0x153DDC / 0x153C84 stores normal/entrance
            # head flags at +0x44 / +0x46. +0x48 is a different field.
            s.head_flags=(short(d,0x44),short(d,0x46))
            s.choices[18]=short(d,0x1E)
            entrance_glasses=legacy_entrance_glasses(assets.profile,s.choices[18])
            s.mask_enabled=(d[0x42]!=78,entrance_glasses)
            s.glasses=s.mask_enabled[0]
            convert=assets.palette_engine.legacy_value
            s.palettes.update(skin=convert('skin',d[0x40]),hair=convert('hair',d[0x20]),eyes=d[0x21])
            for cat,pos in OLD_FIELDS.items():s.sources[cat]=short(d,pos)
            for cat,pos in ((0,0x22),(6,0x24),(7,0x26),(8,0x28),(9,0x2A),(10,0x2C),
                            (11,0x2E),(12,0x30),(13,0x32),(14,0x34),(15,0x36),(17,0x38)):
                for i in range(2):s.palettes[f'{cat}.{i}']=convert('fabric',d[pos+i])
        # Do not run selection-link propagation over an existing saved costume.
        # Its independent selectors and colours are already the final state.
        for cat,source in dict(s.sources,**{}).items():
            rows=assets.allowed(cat,s)
            if cat==17:
                from koctool.model.edit_catalog import stored_outfit_source
                source=stored_outfit_source(assets.profile,s.outfit_shape,source)
            pair=next(((i,r) for i,r in rows if appearance_source(assets.profile,cat,r)==source),None)
            if pair is None and cat in range(6,15):
                # Saved garment components are identities, not independent
                # choices. Preserve their label even when the native menu gate
                # excludes them; never propagate links while loading a record.
                pair=next(((i,r) for i,r in enumerate(assets.category(cat))
                           if r['mask']&(1<<s.body_shape) and r['source']==source),None)
            if pair is None and not modern and cat in range(6,15):
                # Red EE 179740 / Green 17DE50 resolve saved sources across
                # the whole catalogue, independently of the browse mask.
                # Roussimoff uses hidden ring row 191 (source 85). Keep that
                # identity and its raw source; do not apply selection links.
                pair=next(((i,r) for i,r in enumerate(assets.category(cat))
                           if not r['mask'] and r['source']==source),None)
            if pair:s.choices[cat]=pair[0]
        for cat,source in ((0,s.head),(15,s.entrance_head),(2,s.body_type),(3,s.body_size),(4,s.body_shape)):
            match=next((i for i,r in enumerate(assets.category(cat)) if r['source']==source),None)
            if match is not None:s.choices[cat]=match
        match=selector_index(assets.profile,assets.category(16),s.outfit_shape)
        if match is not None:s.choices[16]=match
        if modern:
            s.glasses=s.mask_enabled[0]
            for cat,enabled in ((5,s.mask_enabled[0]),(18,s.mask_enabled[1])):
                match=next((i for i,r in enumerate(assets.category(cat)) if bool(r['source'])==enabled),None)
                if match is not None:s.choices[cat]=match
        return s

def read_records(profile,number,data,header=None):
    if profile=='SLPM_656.02':
        count,total=struct.unpack_from('<2I',data);start=16+count*64
        if start+total*0x8ED!=len(data):raise ValueError('Invalid wrestler database layout.')
        from koctool.model.attire_slots import extensions
        extra=extensions(data) if number==2000 else {}
        for i in range(total):
            p=start+i*0x8ED;r=data[p:p+0x8ED]
            name=wrestler_name(string(r[4:19]),string(r[19:40]),bool(r[0x7A]&4),r[0x7A]&3)
            if name:yield Appearance(name,extra[i][1] if i in extra else (r[2]&3)+1,number,p+0xA8,r[0xA8:0x118],short(r,0),'Default wrestler appearances' if number==2000 else 'Stored wrestler appearances')
    else:
        counts=struct.unpack_from('<15H',header);strides=(116,158,158,84,84,84,84,838,838,24,24,1692,1692,4,4)
        if sum(c*n for c,n in zip(counts,strides))!=len(data):raise ValueError('Invalid wrestler database layout.')
        pos=sum(c*n for c,n in zip(counts[:3],strides[:3]))
        for costume in range(4):
            for i in range(counts[3+costume]):
                r=data[i*116:(i+1)*116];p=pos+84*i
                name=wrestler_name(string(r[72:88]),string(r[88:112]),short(r,112),short(r,114))
                if name:yield Appearance(name,costume+1,number,p,data[p:p+84],i,'Default wrestler appearances' if number==SPECS[profile][0] else 'Stored wrestler appearances')
            pos+=counts[3+costume]*84

def read_samples(data, menu):
    """II's file1453 menu indexes file2006's 64-byte roster descriptors.

    EE 0x1705D0 loads archive index 2005; 0x170650 passes the menu's
    group start + selection to 0x1149C0, with costume index zero. The latter
    reads descriptor +2 to choose a 0x8ED-byte appearance record.
    """
    records = {r.offset:r for r in read_records('SLPM_656.02',2006,data)}
    count,total = struct.unpack_from('<2I',data)
    start = 16 + count*64
    groups = ('Sample templates','Sample wrestlers','Sample fighters')
    for i in range(len(menu)//128):
        p=i*128
        if short(menu,p+124)==9999:
            break
        group=short(menu,p+126)
        if i>=count or group>=len(groups):
            raise ValueError('Invalid sample menu index.')
        record=short(data,16+i*64+2)
        offset=start+record*0x8ED+0xA8
        if record>=total or offset not in records:
            raise ValueError('Sample menu points outside its appearance records.')
        yield replace(records[offset],group=groups[group],
                      sample_name=string(menu[p:p+40]),menu_index=i)


def load_presets(assets):
    from koctool.model.body_textures import body_tables
    from koctool.model.expanded_assets import head_sources,bank_sources
    valid_heads=set(head_sources(assets))
    profile=assets.profile;rows=[];seen=set()
    for n in SPECS[profile]:
        data=assets.text.read(n);header=assets.text.read(n+1) if profile!='SLPM_656.02' else None
        for r in read_records(profile,n,data,header):
            key=(r.name,r.costume,r.data)
            if key in seen:continue
            try:
                s=r.selection(assets)
                if not (s.head in valid_heads and s.entrance_head in valid_heads
                    and s.body_type<13 and s.body_size<5 and s.body_shape<len(assets.category(4))
                    and s.outfit_shape<len(assets.category(16))):continue
                for cat,source in s.sources.items():
                    bank=next(g for g in body_tables()[profile]['groups'] if CATEGORY_SLOTS[cat][0] in g['slots'])
                    if source not in bank_sources(assets,bank):raise ValueError('Unavailable bank')
            except (ValueError,IndexError,StopIteration):continue
            seen.add(key);rows.append(r)
    if profile=='SLPM_656.02':
        rows.extend(read_samples(assets.text.read(2006),assets.text.read(1453)))
    return rows
