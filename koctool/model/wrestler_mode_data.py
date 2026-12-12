"""KOC2's effective mode records, following EE 0x1B3F30.

The game copies an eligible regular record, then restores the mode's profile
prefix, except the finisher name and two voices. Descriptors (including stable
and order) are not copied. Red/Green have separate scenario record pointers.
"""
import struct


RECORD_SIZE = 0x8ED
MODE_FILES = (2019, 2020)
# Packed byte masks corresponding to the unpacked prefix restoration at
# 0x1B411C. Voices are the two halfwords at unpacked +0x90/+0x92.
SHARED_SPANS = ((73,122,255), (0x81,0x82,0xC0), (0x82,0x85,255),
                (0x85,0x86,0x3F), (0x8A,RECORD_SIZE,255))
SHARED_MASK = bytes(next((mask for start,end,mask in SHARED_SPANS if start<=i<end),0)
                    for i in range(RECORD_SIZE))


class ModeData:
    def __init__(self, records):
        self.records = records
        self.sources = {}
        self.cache = {}
        if not records.modern:return
        from koctool.model.wrestler_additions import SYNC_OFFSET,SYNC_EXPANDED
        limit=155 if struct.unpack_from('<I',records.assets.executable,SYNC_OFFSET)[0]==SYNC_EXPANDED else 32768
        regular = records.text.read(2000)
        source_rows = {(r.appearance.roster, r.appearance.costume): r
                       for r in records.rows if r.appearance.file == 2000 and r.appearance.roster<limit
                       and regular[r.descriptor + 16] not in (1, 3, 5)}
        for row in records.rows:
            if row.appearance.file not in MODE_FILES:continue
            source = source_rows.get((row.appearance.roster, row.appearance.costume))
            if source is None:continue
            # Match through the native descriptor, never just names or equal
            # bytes. Embedded IDs in other stored/sample records can differ.
            data = records.text.read(row.appearance.file)
            count, total = struct.unpack_from('<2I', data)
            index = struct.unpack_from('<H', data, row.descriptor + row.appearance.costume*2)[0]
            if index >= total or 16 + count*64 + index*RECORD_SIZE != row.name_offset:
                raise ValueError('Mode record does not match its appearance descriptor.')
            self.sources[row.key] = source.key

    def read(self, row):
        records = self.records
        raw = records.text.read(row.appearance.file)
        if row.key not in self.sources:return raw
        regular = records.text.read(2000)
        cached = self.cache.get(row.appearance.file)
        if cached and cached[0] is raw and cached[1] is regular:return cached[2]
        out = bytearray(raw)
        for key, source_key in self.sources.items():
            if key[0] != row.appearance.file:continue
            p = records.by_key[key].name_offset
            q = records.by_key[source_key].name_offset
            for start,end,mask in SHARED_SPANS:
                if mask==255:out[p+start:p+end]=regular[q+start:q+end]
                else:out[p+start]=(raw[p+start]&~mask)|(regular[q+start]&mask)
        result = bytes(out)
        self.cache[row.appearance.file] = raw, regular, result
        return result

    def route(self, row, files):
        """Save only the edited bits to their actual native source file.

        The effective buffer contains borrowed values. Never write that whole
        buffer back to the mode archive or overwrite an untouched stored copy.
        """
        source_key = self.sources.get(row.key)
        number = row.appearance.file
        if source_key is None or number not in files:return files
        records = self.records
        source = records.by_key[source_key]
        before, after = self.read(row), files[number]
        raw = records.text.read(number)
        regular = records.text.read(2000)
        local, shared = bytearray(raw), bytearray(regular)
        p, q = row.name_offset, source.name_offset
        for i, mask in enumerate(SHARED_MASK):
            change = before[p+i] ^ after[p+i]
            shared_change, local_change = change & mask, change & ~mask
            shared[q+i] ^= shared_change
            local[p+i] ^= local_change
        # The only editable descriptor fields: affiliation and weight class.
        for i in (11, 15):
            at = row.descriptor+i
            local[at] ^= before[at] ^ after[at]
        result = {n:data for n,data in files.items() if n != number}
        if local != raw:result[number] = bytes(local)
        if shared != regular:result[2000] = bytes(shared)
        return result
