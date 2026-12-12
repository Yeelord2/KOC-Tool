"""In-ring crowd chant banks, independent of the entrance and announcer streams."""
from koctool.model.edit_text_catalogue import executable_offset

# The Red/Green match loaders select a chant by roster file and physical ID.
# Red EE 180AB0..180BF0, Green EE 1854C0..185660.
TABLES = {
    'SLPM_651.76': {4:(0x304340,96),23:(0x3043A0,65),25:(0x3043E8,59),
                    27:(0x304428,32),29:(0x304448,145)},
    'SLPM_652.06': {5:(0x326E80,154),25:(0x326F20,65),27:(0x326F68,59),
                    29:(0x326FA8,32),31:(0x326FC8,145),33:(0x327060,54),35:(0x327098,63)},
}
# These legacy groups have no confirmed equivalent from the stock roster or
# a comparison of their four crowd takes. Banks 99 and 100 are the native
# Red/Green generic alternatives. Bank 221 is used by the II sample roster.
UNCONFIRMED = frozenset((46, *range(150, 159)))
GENERIC = 99
OFFSET = 0x88  # packed +0x7A, bit 112 -> runtime +0x8E (EE 114D10).
COUNT = 224    # KC2FIRE.000 pairs 975/976 through 1421/1422 inclusive.


def resolve(assets, row):
    file, roster = row.appearance.file, row.appearance.roster
    address, count = TABLES[assets.profile][file]
    source = None
    if 0 <= roster < count:
        offset = executable_offset(assets.executable, address, count)
        source = assets.executable[offset + roster]
    if source is None or source == 255 or source in UNCONFIRMED or source >= 159:
        return source, GENERIC, 'Fallback', 'Use a generic crowd chant for this wrestler.'
    if source in (133, 134):
        return source, 221, 'Map', 'Use the crowd bank assigned to the corresponding KOC2 sample wrestler.'
    return source, source, 'Map', 'Use the corresponding KOC2 crowd chant for the in-ring introductions.'


def assign(source, old, row, output, report):
    src, dst, action, detail = resolve(source, old)
    output[row.name_offset + OFFSET] = dst
    report('Sounds', src, 'Crowd chant', action, dst, detail)



def preview(text, bank):
    """Decode one of the selected bank's crowd takes from the current project."""
    import random
    import struct
    from koctool.codecs.soundbank import sections
    from koctool.codecs.psx_adpcm import decode_headerless_psx_adpcm_mono

    if not 0 <= bank < COUNT:
        raise ValueError('Unknown crowd chant bank.')
    number = 976 + 2 * bank  # EditText reads one-based archive entry numbers.
    header, body = text.read(number), text.read(number + 1)
    table = next((s for s in sections(header) if s['name'] == 'Vagi'), None)
    if table is None:
        raise ValueError('This crowd chant has no sample table.')
    base, size = table['offset'], table['size']
    count = struct.unpack_from('<I', header, base + 12)[0] + 1
    if 16 + 4 * count > size:
        raise ValueError('The crowd chant sample table is incomplete.')
    samples = []
    for i in range(count):
        record = struct.unpack_from('<I', header, base + 16 + 4 * i)[0]
        if not 16 + 4 * count <= record <= size - 8:
            raise ValueError('Invalid crowd chant sample record.')
        start, rate = struct.unpack_from('<IH', header, base + record)
        if start % 16 or start >= len(body) or not 1000 <= rate <= 192000:
            raise ValueError('Invalid crowd chant sample offset or rate.')
        samples.append((start, rate))
    starts = sorted({start for start, _ in samples} | {len(body)})
    ends = dict(zip(starts, starts[1:]))
    start, rate = random.choice(samples)
    stop = ends[start]
    if stop - start <= 16 or (stop - start) % 16:
        raise ValueError('The selected crowd chant recording is incomplete.')
    pcm = decode_headerless_psx_adpcm_mono(body[start:stop], skip_bytes=16)
    return pcm.reshape(-1, 1), rate


def choices(records):
    known = {81:'Masakatsu Funaki', 83:'Yoshiki Takahashi',
             99:'Generic crowd 1', 100:'Generic crowd 2'}
    for row in records.rows:
        if row.section != 'Default appearances' or row.appearance.costume != 1:
            continue
        code = records.data(row)[row.name_offset + OFFSET]
        known.setdefault(code, row.appearance.name)
    return tuple((i, f'{i:04X}  {known.get(i, "Crowd chant")}') for i in range(COUNT))
