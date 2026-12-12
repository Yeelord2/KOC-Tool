"""Browsing groups for the legacy discs' flat edit catalogues.

Legacy factions come from stored appearances and their roster affiliation.
Attire uses II's shared design groups; unclassified entries stay visible.
These groups never change a game's selectors, links or shape masks.
"""
import struct
import unicodedata
from collections import defaultdict
from koctool.model.edit_catalog import catalogs
from koctool.model.edit_presets import SPECS, read_records

# The groups are KOC II's (matched by name), so they carry KOC II's own captions (its Edit Mode menus, read from its
# disc: file1449's menus 6, 9 and 11), with English for hovering (the user, 2026-10-19: labels "pulled from the
# text files/textures. English hover"). Red / Green's own lists are flat: parts in no group show a dash.
LABELS = {
    6: ('裸', 'ペイント', 'タンクトップ', 'ボディスーツ',
        'Tシャツ'),
    9: ('ノーマル', '指テーピング', '甲', 'グローブ',
        '腕毛付き', '指テーピング（腕毛付き）',
        '甲（腕毛付き）'),
    11: ('ショートタイツ', 'ショートスパッツ',
         'ハ―フタイツ', 'ロングタイツ'),
}
ENGLISH_LABELS = {
    6: ('Body / Basic clothing', 'Body paint / Tattoos', 'Tank tops / Singlets', 'Body suits', 'T-shirts'),
    9: ('Wrist bands', 'Finger tape', 'Hand tape', 'Gloves', 'Wrist bands / Arm hair',
        'Finger tape / Arm hair', 'Hand tape / Arm hair'),
    11: ('Short tights / Other attire', 'Short spats', 'Half tights', 'Long tights'),
}
SAMPLES = 'オリジナル'      # KOC II's オリジナル (its original heads' group)
UNGROUPED = '—'
_ENGLISH = {caption: english for cat in LABELS for caption, english in zip(LABELS[cat], ENGLISH_LABELS[cat])}
_ENGLISH.update({SAMPLES: 'Sample / original heads (KOC II’s caption for its original heads)',
                 UNGROUPED: 'In no group: the game lists these parts together'})


def english(caption):
    """The English of a group caption shown for Red / Green's parts (None for the game's own faction names)."""
    return _ENGLISH.get(caption)


def _name(value):
    return unicodedata.normalize('NFKC', value).replace(' ', '').replace('・', '')


def attire_groups(profile, cat):
    native = catalogs()[profile]['categories'].get(str(cat), [])
    modern = catalogs()['SLPM_656.02']['categories'].get(str(cat), [])
    lookup = defaultdict(set)
    for row in modern:lookup[_name(row['name'])].add(row['subgroup'])
    groups = {}
    for i, row in enumerate(native):
        name = row['name']
        if cat in (9,10):
            # These are literal prefixes in Red/Green's own catalogue.
            prefix = next((g for p,g in [('毛指：',5),('毛甲：',6),('毛：',4),('指：',1),('甲：',2)] if name.startswith(p)), None)
            if prefix is not None:groups[i]=prefix;continue
        matches = lookup[_name(name)]
        if len(matches)==1:groups[i]=next(iter(matches))
        elif cat==6:
            # Literal design types in the legacy text, including designs which
            # were renamed or removed in II. These are not invented game IDs.
            word=_name(name)
            terms=(('Tシャツ',4),('タトゥー',1),('タンクトップ',2),('アマレス',2))
            group=next((g for term,g in terms if term in word),None)
            if group is not None:groups[i]=group
        elif cat in (9,10) and 'グローブ' in name:groups[i]=3
        elif cat==11:
            group=next((g for term,g in [('ロングタイツ',3),('ハーフ',2),('スパッツ',1)] if term in name),None)
            if group is not None:groups[i]=group
    # Shared designs establish runs in the legacy catalogue. Only fill a gap
    # when both bordering anchors have the same group; never bridge a boundary.
    anchors = sorted(groups)
    for first,last in zip(anchors,anchors[1:]):
        if groups[first]==groups[last]:
            for i in range(first+1,last):groups[i]=groups[first]
    labels = LABELS[9 if cat==10 else cat]
    return {i:(f'attire-{groups[i]}',labels[groups[i]]) if i in groups else ('other',UNGROUPED)
            for i in range(len(native))}


def legacy_groups(profile, read, categories=None):
    result = {cat:attire_groups(profile,cat) for cat in (6,9,10,11)}
    org = read(7 if profile=='SLPM_651.76' else 8)
    if len(org)<16 or (len(org)-16)%48:raise ValueError('Invalid legacy affiliation table.')
    factions = [org[p:p+40].split(b'\0')[0].decode('cp932') for p in range(16,len(org),48)]
    heads = {}
    for database_index, number in enumerate(SPECS[profile]):
        data,header=read(number),read(number+1)
        counts=struct.unpack_from('<16H',header)
        for appearance in read_records(profile,number,data,header):
            if database_index==0 and appearance.roster<counts[1]:
                # 116-byte names precede 158-byte profiles. +0x34 is the
                # one-byte affiliation index; +0x35 is a different field.
                faction=data[counts[0]*116+appearance.roster*158+0x34]
                if faction>=len(factions):continue
                group=(f'faction-{faction}',factions[faction])
            else:group=('samples',SAMPLES)
            for offset in (0,0x18):
                source=struct.unpack_from('<H',appearance.data,offset)[0]
                heads.setdefault(source,group)
    for cat in (0,15):
        result[cat]={i:heads.get(row['source'],('other',UNGROUPED))
                     for i,row in enumerate((categories or catalogs()[profile]['categories'])[str(cat)])}
    return result
