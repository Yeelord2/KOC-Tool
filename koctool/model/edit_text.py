"""Live edit-menu records and lossless name changes in the disc text files."""
import struct
from collections import OrderedDict

DECODED_CACHE_LIMIT = 128 * 1024 * 1024

SPECS = {
    "SLPM_656.02": ("KC2FIRE.000", 2011, None, 1449),
    "SLPM_651.76": ("KOC1DATA.BIN", 22, 21, None),
    "SLPM_652.06": ("KOC2DATA.BIN", 24, 23, None),
}

# The game's name font uses double-byte Latin glyphs. Use the quotation
# marks found in its catalogue, not CP932's vendor-extension FF02/FF07.
_FULLWIDTH_NAME = {code: code + 0xFEE0 for code in range(0x21, 0x7F)}
_FULLWIDTH_NAME.update({ord(' '): ord('\u3000'), ord("'"): ord('’'), ord('"'): ord('”')})


def fullwidth_name(name):
    """Convert typed ASCII in game names, preserving Japanese and letter case."""
    return name.translate(_FULLWIDTH_NAME)


def game_name(name):
    from koctool.model.text_style import normalize
    return normalize(name)


def parse_catalog(d,header=None):
    groups={}
    if header is None:
        count,total,string_size=struct.unpack_from('<3I',d)
        start=16+count*8;text=start+total*32
        assert count <= 64 and text+string_size==len(d)
        for c in range(count):
            cid,n,first=struct.unpack_from('<HHI',d,16+c*8);assert cid==c
            rows=[]
            for i in range(n):
                p=start+(first+i)*32;r=d[p:p+32];s=text+struct.unpack_from('<I',r)[0]
                rows.append(dict(name=d[s:d.index(b'\0',s)].decode('cp932'),source=struct.unpack_from('<H',r,4)[0],
                    subgroup=r[7],mask=struct.unpack_from('<H',r,8)[0],
                    link_index=struct.unpack_from('<H',r,10)[0],link_category=struct.unpack_from('<b',r,12)[0],
                    colour_group=r[13],palette_mode=r[14],colour_channels=list(struct.unpack_from('5b',r,15)),
                    offset=p,head_flags=struct.unpack_from('<H',r,30)[0]))
            groups[str(c)]=rows
        # Entrance designs link to a menu row; model arithmetic uses that
        # shape row's physical source, which survives menu reordering.
        shapes = groups.get('16', ())
        for row in groups.get('17', ()):
            index = row['link_index']
            row['_shape_source'] = shapes[index]['source'] if 0 <= index < len(shapes) else index
    else:
        counts=struct.unpack_from('<32H',header);assert sum(counts)*64==len(d)
        start=0
        for c,n in enumerate(counts[:24]):
            rows=[]
            for i in range(n):
                p=(start+i)*64;r=d[p:p+64];link=struct.unpack_from('<b',r,58)[0]
                if link>=7:link-=1
                if 7<=c<=15 and r[59]&2:link=-2 if link==-1 else -link-3
                source=struct.unpack_from('<I',r,40)[0]
                if c in (1,2,3,4,17):source=struct.unpack_from('<I',r,32 if c in (1,17) else 36)[0]
                rows.append(dict(name=r[:32].split(b'\0')[0].decode('cp932'),source=source,
                    model=struct.unpack_from('<I',r,36)[0],subgroup=0,mask=struct.unpack_from('<H',r,52)[0],
                    link_index=struct.unpack_from('<H',r,56)[0],link_category=link,offset=p,
                    link_flags=r[59],colour_channels=list(struct.unpack_from('4b',r,44)),
                    head_flags=struct.unpack_from('<H',r,48)[0]))
            if c!=6:groups[str(c-1 if c>=7 else c)]=rows
            start+=n
    return groups


def renamed(data, header, cat, index, name, *, fullwidth=True):
    """Change one name; preserve selectors, links, masks and other strings."""
    if fullwidth:name = game_name(name)
    if (fullwidth and not name.strip()) or '\0' in name or any(c in name for c in '\r\n\t'):
        raise ValueError('Enter a non-empty, single-line name.')
    try:
        encoded = name.encode('cp932') + b'\0'
    except UnicodeEncodeError as exc:
        raise ValueError('This game stores names in Shift-JIS. The name contains an unsupported character.') from exc
    capacity = 255 if header is None else 31
    if len(encoded) - 1 > capacity:
        raise ValueError(f'The name needs {len(encoded)-1} Shift-JIS bytes; '
                         f'this field allows {capacity}. Shorten the name.')
    groups = parse_catalog(data, header)
    row = groups[str(cat)][index]
    output = bytearray(data)
    if header is not None:
        output[row['offset']:row['offset']+32] = encoded.ljust(32,b'\0')
    else:
        # Rebuild only the string pool. Shared source strings can be renamed
        # independently; no offsets outside the pool or part data are shifted.
        count,total,_ = struct.unpack_from('<3I',data)
        start = 16 + count*8 + total*32
        pool, offsets = bytearray(), {}
        for rows in groups.values():
            for item in rows:
                text = name if item is row else item['name']
                raw = text.encode('cp932') + b'\0'
                if raw not in offsets:
                    offsets[raw] = len(pool);pool.extend(raw)
                struct.pack_into('<I',output,item['offset'],offsets[raw])
        output[start:] = pool
        struct.pack_into('<I',output,8,len(pool))
    result = bytes(output)
    if parse_catalog(result,header)[str(cat)][index]['name'] != name:
        raise ValueError('Name did not round-trip through the game encoding.')
    return result


def name_bytes(name, header, *, fullwidth=True):
    """Validate one catalogue name without rebuilding its shared string pool."""
    if fullwidth: name = game_name(name)
    if (fullwidth and not name.strip()) or '\0' in name or any(c in name for c in '\r\n\t'):
        raise ValueError('Enter a non-empty, single-line name.')
    try: encoded = name.encode('cp932') + b'\0'
    except UnicodeEncodeError as exc:
        raise ValueError('This game stores names in Shift-JIS. The name contains an unsupported character.') from exc
    capacity = 255 if header is None else 31
    if len(encoded) - 1 > capacity:
        raise ValueError(f'The name needs {len(encoded)-1} Shift-JIS bytes; this field allows {capacity}. Shorten the name.')
    return name, encoded


def renamed_many(data, header, names, *, fullwidth=True):
    """Use the single-name editor's layout, rebuilding a shared pool only once."""
    groups = parse_catalog(data, header)
    changes = {}
    for (cat, index), name in names.items():
        row = groups[str(cat)][index]
        changes[row['offset']] = name_bytes(name, header, fullwidth=fullwidth)
    if not changes: return data
    output = bytearray(data)
    if header is not None:
        for offset, (_, encoded) in changes.items():
            output[offset:offset+32] = encoded.ljust(32, b'\0')
    else:
        count, total, _ = struct.unpack_from('<3I', data)
        start = 16 + count*8 + total*32
        pool, offsets = bytearray(), {}
        for rows in groups.values():
            for row in rows:
                raw = changes[row['offset']][1] if row['offset'] in changes else row['name'].encode('cp932') + b'\0'
                if raw not in offsets:
                    offsets[raw] = len(pool); pool.extend(raw)
                struct.pack_into('<I', output, row['offset'], offsets[raw])
        output[start:] = pool
        struct.pack_into('<I', output, 8, len(pool))
    result = bytes(output)
    decoded = parse_catalog(result, header)
    for (cat, index), name in names.items():
        if decoded[str(cat)][index]['name'] != changes[groups[str(cat)][index]['offset']][0]:
            raise ValueError('Name did not round-trip through the game encoding.')
    return result


def menu_groups(data):
    """II menu descriptors: 28 text bytes, u16 category, submenu flag, style."""
    result = {}
    for p in range(0,len(data)-31,32):
        cat = struct.unpack_from('<H',data,p+28)[0]
        if cat >= 25:
            continue
        name = data[p:p+28].split(b'\0',1)[0].decode('cp932')
        result.setdefault(cat,[]).append(dict(name=name,submenu=bool(data[p+30]),offset=p))
    return result


def project_executable(iso, files):
    """The executable as the project has it (its file replacement, or the disc's), bytes; None if unreadable."""
    from pathlib import Path
    entry = next((e for e in iso.entries if e.name == iso.serial), None)
    if entry is None:
        return None
    replacement = (files or {}).get(entry.path)
    data = getattr(replacement, 'data', None)
    if data is not None:
        return bytes(data)
    try:
        return Path(replacement).read_bytes() if replacement else iso.read_entry(entry)
    except (OSError, TypeError):
        return None


class EditText:
    @classmethod
    def open(cls, iso, edits, files):
        from pathlib import Path
        from koctool.archive.archive_injection import parse_archive
        from koctool.archive.source_mapping import region
        from koctool.iso.inventory_reader import SECTOR
        self = cls()
        self.archive,self.number,self.header_number,self.menu_number = SPECS[iso.serial]
        self.profile = iso.serial
        target = next(e for e in iso.entries if e.name == self.archive)
        self.iso_key,self.game = target.path,iso.game
        edit = edits.get(target.path)
        self.baseline = edit.baseline_replacement if edit else files.get(target.path)
        self.document = edit.base if edit else parse_archive(
            Path(self.baseline).read_bytes() if self.baseline else region(iso.path,target.location*SECTOR,target.size),iso.game)
        self.original_document = parse_archive(region(iso.path,target.location*SECTOR,target.size),iso.game) if self.baseline else self.document
        # the project's executable (how many promotion logos it has: promotion_logos.logo_bank)
        self.executable = project_executable(iso, files)
        self.install(edit.replacements if edit else {})
        return self

    def install(self, changes):
        from koctool.archive.file_types import decoded_entry
        previous=getattr(self,'replacements',{})
        cache=OrderedDict((n,data) for n,data in getattr(self,'_decoded_cache',{}).items()
                          if previous.get(n-1) is changes.get(n-1))
        cache_size=sum(len(data) for data in cache.values())
        self.replacements = dict(changes)
        self._decoded_cache=cache
        def read(number):
            nonlocal cache_size
            if number in cache:
                cache.move_to_end(number)
                return cache[number]
            r = changes.get(number-1)
            if r:
                if r.asset_data is not None:data=r.asset_data
                else:
                    from koctool.viewers.ArchivePreview import preview_payload
                    data=preview_payload(r.data,len(r.data),r.uncomp_size,bool(r.comp_flag))
            else:data=decoded_entry(self.document,number-1)
            if len(data) <= DECODED_CACHE_LIMIT:
                cache[number]=data;cache_size+=len(data)
                while cache_size > DECODED_CACHE_LIMIT or len(cache)>256:
                    _,removed=cache.popitem(last=False);cache_size-=len(removed)
            return data
        self.read = read
        old_data,old_header=getattr(self,'data',None),getattr(self,'header',None)
        self.data = read(self.number)
        self.header = read(self.header_number) if self.header_number else None
        try:
            if self.data is not old_data or self.header is not old_header:
                self.categories = parse_catalog(self.data,self.header)
                from koctool.model.head_order import HEAD_CATEGORIES, PART_ORDER_CATEGORIES, identities
                baseline=getattr(self,'_original_categories',None)
                if baseline is None:
                    baseline=self._original_categories=parse_catalog(decoded_entry(self.original_document,self.number-1),decoded_entry(self.original_document,self.header_number-1) if self.header_number else None)
                added=getattr(changes.get(self.number-1),'added_parts',())
                if added:
                    from koctool.model.part_additions import extended_defaults
                    if self.header is None:baseline=parse_catalog(extended_defaults(decoded_entry(self.original_document,self.number-1),added))
                    else:
                        from koctool.model.part_additions import append_legacy
                        original=decoded_entry(self.original_document,self.number-1);header=decoded_entry(self.original_document,self.header_number-1)
                        for cat,index,record,name in added:original,header,_=append_legacy(original,header,cat,bytes.fromhex(record),name)
                        baseline=parse_catalog(original,header)
                stored=dict(getattr(changes.get(self.number-1),'head_row_order',()))
                for cat in (PART_ORDER_CATEGORIES if self.header is None else HEAD_CATEGORIES):
                    if cat not in HEAD_CATEGORIES and cat not in stored:
                        continue
                    original=identities(baseline[str(cat)]);rows=self.categories[str(cat)]
                    order=stored.get(cat)
                    if order is None:
                        lookup={key:i for i,key in enumerate(original)}
                        order=tuple(lookup.get(key,-1) for key in identities(rows))
                    if len(order)!=len(rows) or sorted(order)!=list(range(len(original))):
                        raise ValueError('Part row identities no longer match the original catalogue.')
                    for row,i in zip(rows,order):row['_original_index']=i;row['_identity']=original[i]
            menu=read(self.menu_number) if self.menu_number else None
            if not hasattr(self,'menus') or menu is not getattr(self,'_menu_data',None):
                self.menus = menu_groups(menu) if menu is not None else {}
                self._menu_data=menu
            promotion_data=read(7 if self.profile=='SLPM_651.76' else 8) if self.header_number else None
            if self.header_number and (not hasattr(self,'browse_groups') or promotion_data is not getattr(self,'_promotion_data',None) or self.data is not old_data):
                from koctool.model.edit_groups import legacy_groups
                self.browse_groups = legacy_groups(self.profile,read,self.categories)
                self._promotion_data=promotion_data
        except (AssertionError,IndexError,struct.error,UnicodeError) as exc:
            raise ValueError('The project edit-menu text file has an invalid record layout.') from exc

    def stage_name(self, cat, index, name):
        from koctool.archive.archive_injection import prepare_replacement,build_archive
        changes = dict(self.replacements)
        name = game_name(name)
        data = renamed(self.data,self.header,cat,index,name)
        changes[self.number-1] = prepare_replacement(self.document,self.number-1,data,
            mode='Store uncompressed',path=f'Edit name: {name}',game_format=self.game)
        previous=self.replacements.get(self.number-1)
        if previous is not None:
            from dataclasses import replace
            changes[self.number-1]=replace(changes[self.number-1],head_row_order=previous.head_row_order,added_parts=previous.added_parts)
        return changes,build_archive(self.document,changes,self.game)

    def subgroup(self, cat, group):
        rows = self.menus.get(0 if cat == 15 else cat,[])
        if rows and rows[0]['submenu'] and 0 <= group < len(rows):
            return rows[group]['name']
        return None

    def browse_group(self, cat, index, row):
        if self.header is not None:
            return getattr(self,'browse_groups',{}).get(cat,{}).get(index)
        title = self.subgroup(cat,row['subgroup'])
        return (row['subgroup'],title) if title else None

    def part_group_name(self, cat, row):
        """List prefixes from the loaded game's labels and native selectors."""
        if cat == 17:
            shape = row['link_index'] if self.header is None else row['model']
            labels = self.categories.get('16', [])
            return labels[shape]['name'] if 0 <= shape < len(labels) else ''
        if cat not in (6, 11):
            return ''
        mask = row['mask']
        if mask & 1:
            # II has explicit submenus for normal match attire. Red/Green's
            # flat lists have no such IDs; use their native Normal shape.
            if self.header is None:
                title = self.subgroup(cat, row['subgroup'])
                if title:
                    return title
            mask = 1
        # Dedicated garments use the Special Attire shape mask, not the
        # ordinary Bare/Short Tights submenu. Retain all named shapes when
        # a design is shared by several of them, without guessing a group.
        names = [label['name'] for label in self.categories.get('4', [])
                 if mask & (1 << label['source']) and label['name']]
        return ' / '.join(dict.fromkeys(names))

    def title(self, cat):
        from koctool.model.edit_mode import category_title
        return category_title(cat)

