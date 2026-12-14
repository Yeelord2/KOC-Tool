"""Memory-card consequences of roster changes, shown before a change is applied.

KOC2 EditData.sav is the created-wrestler order table (2n+2 bytes), files
2000/2001/2002 and a signed-byte checksum. EE 1164D0 registers the live
lengths of those files and 118620 checks the checksum at the registered total,
so any change in file 2000's size makes older saves fail to load until they
are converted (created_wrestler_capacity.migrate_save).

Red/Green EditWrestler.sav is a 0x48-byte header, (normal + created) records of
0x16F8 bytes, ten 76-byte records and two small tables. The loader (Red EE
193180) uses header offsets, loads min(saved, current) normal records by
position and clamps the created count. Created wrestlers use global ID
normal_count + slot (Red EE 179A08), so roster additions shift those IDs.
"""
import struct

MODERN='SLPM_656.02'
LEGACY=('SLPM_651.76','SLPM_652.06')
KINDS=('add','attire','delete','import','expand')
# Native sizes, verified against the retail discs.
II_RECORD,II_DESCRIPTOR=0x8ED,64
II_STOCK={'2000':1252521,'2001':1656,'2002':2128,'created':100}
LEGACY_RECORD=0x16F8
LEGACY_STOCK={'SLPM_651.76':{'normal':96,'promotions':21,'groups':8},
              'SLPM_652.06':{'normal':154,'promotions':30,'groups':8}}
# Policy, not a native limit: larger pools need emulator testing of a full
# save/load and a four-wrestler match for heap headroom.
RECOMMENDED_MAX=200


def roster_change_warning(profile,kind):
    """Text to confirm before applying a roster change, or None when saves are unaffected."""
    if kind not in KINDS:raise ValueError('Unknown roster change.')
    if profile==MODERN:
        if kind=='expand':
            return ('Existing EditData.sav files will not load in the expanded game. Convert each save '
                    'with "Convert EditData.sav" after expanding; the original file is kept.')
        return ('Existing EditData.sav files store the whole wrestler database and will not load after this change '
                '(the game reports the data as unusable, and saving over it discards the created wrestlers). '
                'Convert the save with "Convert EditData.sav" afterwards; created wrestlers and their menu order are '
                'carried onto the new roster. Back up the memory card first.')
    if profile in LEGACY:
        if kind=='attire':return None
        if kind=='expand':
            return ('Existing EditWrestler.sav files still load; the game reads the existing slots and saves the larger '
                    'layout next time. Converting a save first is optional.')
        if kind=='delete':
            return ('Only the most recently added wrestler can be deleted. Saves made while it existed still load, '
                    'but its saved record is dropped, and created wrestlers\' internal IDs move back by one.')
        return ('Saves keep loading, but created wrestlers\' internal IDs (normal-roster count + slot) move up by one '
                'for each added wrestler. Title holders or other saved references to created wrestlers may then '
                'point to a different wrestler. Back up the memory card first.')
    raise ValueError('Choose a supported KOC project.')


def _kb(size):
    # EE 19A9B0 (KOC2) rounds each save up to whole KiB.
    return (size+1023)//1024


def capacity_estimate(profile,slots,assets=None,*,animation_buffer=None):
    """Sizes for a created-slot capacity, from the project when assets is given.

    Returns save_bytes/save_kb (memory-card data file), ram_bytes (resident
    growth over retail), transient_bytes (extra heap while saving) and
    elf_bytes (executable growth), plus recommended_max.
    """
    if type(slots) is not int or not 100<=slots<=500:raise ValueError('Choose 100 to 500 created-wrestler slots.')
    extra=slots-100
    if profile==MODERN:
        from koctool.model.created_wrestler_capacity import ADDRESS,TABLE,align
        if assets is not None:
            from koctool.model.created_wrestler_capacity import created_ids
            from koctool.model.wrestler_additions import split
            from koctool.model.attire_slots import native_roster
            data,bank=native_roster(assets.text.read(2000));ds,_=split(data)
            base=len(data)+(slots-len(created_ids(ds)))*(II_RECORD+II_DESCRIPTOR)
            tail=len(assets.text.read(2001))+len(assets.text.read(2002))
        else:
            base=II_STOCK['2000']+extra*(II_RECORD+II_DESCRIPTOR);tail=II_STOCK['2001']+II_STOCK['2002']
        save=2*slots+2+base+tail+4
        segment=align(TABLE-ADDRESS+2*slots+2) if extra else 0
        # Files 2000 and 2020 both grow; the heap start moves past the segment.
        ram=2*extra*(II_RECORD+II_DESCRIPTOR)+((ADDRESS+segment-0x426A70) if extra else 0)
        return dict(save_bytes=save,save_kb=_kb(save),ram_bytes=ram,
                    transient_bytes=extra*(II_RECORD+II_DESCRIPTOR+2),elf_bytes=(segment+0x1000 if extra else 0),
                    recommended_max=RECOMMENDED_MAX)
    if profile in LEGACY:
        from koctool.model import legacy_created_capacity as legacy
        stock=dict(LEGACY_STOCK[profile])
        if assets is not None:
            from koctool.model.edit_presets import SPECS
            stock['normal']=struct.unpack_from('<15H',assets.text.read(SPECS[profile][0]+1))[14]
            first=8 if profile=='SLPM_652.06' else 7
            stock['promotions']=struct.unpack_from('<I',assets.text.read(first))[0]//48+10
            stock['groups']=struct.unpack_from('<I',assets.text.read(first+1))[0]>>5
            if animation_buffer is None:animation_buffer=legacy.runtime_info(assets.executable,profile)[1]
        animation_buffer=bool(animation_buffer)
        save=0x48+(stock['normal']+slots)*LEGACY_RECORD+0x2F8+stock['promotions']*48+stock['groups']*32
        s=legacy.specs()[profile]
        memsz=(legacy.runtime_end(s,slots,animation_buffer)-s['address']) if extra or animation_buffer else 0
        # The runtime is file-backed, so the ELF grows by its whole size.
        return dict(save_bytes=save,save_kb=_kb(save),ram_bytes=memsz,transient_bytes=extra*LEGACY_RECORD,
                    elf_bytes=(memsz+0x1000 if memsz else 0),recommended_max=RECOMMENDED_MAX)
    raise ValueError('Choose a supported KOC project.')
