"""Source-addressed edit-mode text; labels never serve as record identities."""
from dataclasses import dataclass
from types import SimpleNamespace
import re
import struct

from koctool.model.edit_text import renamed, renamed_many, game_name as fullwidth_name
from koctool.model.wrestler_details import WrestlerDetails
from koctool.model.editor_labels import LEGACY_PARAMETERS


@dataclass(frozen=True)
class TextRef:
    kind: str
    file: int
    index: int
    size: int = 0
    extra: int = 0


@dataclass(frozen=True)
class TextGroup:
    title: str
    rows: tuple
    ref: TextRef | None = None
    buttons: tuple = ()


FORMAT_TOKEN = re.compile(r'%%|%(?:\d+\$)?[-+ #0]*(?:\d+|\*(?:\d+\$)?)?(?:\.(?:\d+|\*(?:\d+\$)?))?[hlLjzt]*[diuoxXfFeEgGaAcspn]')


def fullwidth_text(value):
    """Use the native double-byte font without rewriting printf instructions."""
    result=[];start=0
    for token in FORMAT_TOKEN.finditer(value):
        result.extend((fullwidth_name(value[start:token.start()]),token.group()))
        start=token.end()
    result.append(fullwidth_name(value[start:]))
    return ''.join(result)


def fixed_text(data, offset, size):
    if offset < 0 or offset+size > len(data):raise ValueError('Text field is outside its source file.')
    return data[offset:offset+size].split(b'\0',1)[0].decode('cp932')


def encoded_text(value, previous, capacity=None):
    if '\0' in value:raise ValueError('Text cannot contain a NUL character.')
    # These entries can be printf format strings. Preserve argument order/types.
    tokens=lambda s:re.findall(r'%(?!%)(?:\d+\$)?[-+ #0]*(?:\d+|\*(?:\d+\$)?)?(?:\.(?:\d+|\*(?:\d+\$)?))?[hlLjzt]*[diuoxXfFeEgGaAcspn]',s.replace('%%',''))
    if tokens(value)!=tokens(previous):
        raise ValueError('Keep the existing formatting placeholders, in their original order.')
    try:raw=value.encode('cp932')
    except UnicodeEncodeError as exc:raise ValueError('This text contains a character unavailable in the game’s Shift-JIS encoding.') from exc
    if capacity is not None and len(raw)>capacity:
        raise ValueError(f'This label allows {capacity} Shift-JIS bytes; the new text needs {len(raw)}.')
    return raw


def replace_fixed(data, offset, size, value):
    previous=fixed_text(data,offset,size)
    if value==previous:return data
    raw=encoded_text(value,previous,size-1)
    output=bytearray(data);output[offset:offset+size]=(raw+b'\0').ljust(size,b'\0')
    return bytes(output)


def replace_indexed(data, indices, index, value, header=0):
    """Append one string and redirect only its index, preserving external offsets."""
    pointer=header+index*4
    if pointer< header or pointer+4>len(indices):raise ValueError('Unknown menu string.')
    offset=header+struct.unpack_from('<I',indices,pointer)[0]
    end=data.index(b'\0',offset)
    previous=data[offset:end].decode('cp932')
    if value==previous:return data,indices
    raw=encoded_text(value,previous,4095)
    # Do not shift existing pool bytes: other files may reference their offsets,
    # and separate entries may deliberately point to the same source string.
    output=data+raw+b'\0';table=bytearray(indices)
    struct.pack_into('<I',table,pointer,len(data)-header)
    if header:
        output=bytearray(output);struct.pack_into('<I',output,0,len(output)-header);output=bytes(output)
    return output,bytes(table)


def replace_pool_record(data, record, value):
    count,total,pool_size=struct.unpack_from('<3I',data)
    start=16+count*8;pool=len(data)-pool_size
    if not 0<=record<total or pool!=start+total*12:raise ValueError('Invalid move-name catalogue.')
    pointer=start+record*12;offset=pool+struct.unpack_from('<I',data,pointer)[0]
    previous=data[offset:data.index(b'\0',offset)].decode('cp932')
    if value==previous:return data
    raw=encoded_text(value,previous,255)
    output=bytearray(data)
    struct.pack_into('<I',output,pointer,pool_size)
    output.extend(raw+b'\0');struct.pack_into('<I',output,8,pool_size+len(raw)+1)
    return bytes(output)


def executable_offset(data,address,size):
    start=struct.unpack_from('<I',data,32)[0];stride,count=struct.unpack_from('<HH',data,46)
    for i in range(count):
        _,kind,flags,va,pos,n=struct.unpack_from('<6I',data,start+i*stride)
        if kind==1 and flags&2 and va<=address and address+size<=va+n:return pos+address-va
    # Tool-added native data can live in a PT_LOAD without a section header.
    # Only initialized file bytes are readable; zero-filled BSS is not a file.
    ph=struct.unpack_from('<I',data,28)[0];stride,count=struct.unpack_from('<HH',data,42)
    if stride==32 and ph+stride*count<=len(data):
        for i in range(count):
            kind,pos,va,_,n,_,_,_=struct.unpack_from('<8I',data,ph+i*stride)
            if kind==1 and size>=0 and va<=address and address+size<=va+n and pos+n<=len(data):
                return pos+address-va
    raise ValueError('The native text lies outside the executable.')


class EditTextCatalogue:
    def __init__(self,assets):
        self.assets=assets;self.source=assets.text
        self.modern=assets.profile=='SLPM_656.02';self.green=assets.profile=='SLPM_652.06'
        self.details=WrestlerDetails(SimpleNamespace(assets=assets,modern=self.modern))
        self.pool_file=1442 if self.modern else 13 if self.green else 12
        self.pool_header=0 if self.modern else 16
        self.menu_text=tuple(self.string(i) for i in range(len(self.details.strings)))
        self.promotions={};self.promotion_files=set()
        for name,number,stride,size in [('Roster',2001,40,37),('Stored Match Maker Copy (No Roster Use Found)',2004,40,37),
                ('Match Maker',2021,40,37),('Survival Road',2018,40,37)] if self.modern else [
                ('Roster',8 if self.green else 7,48,40),('Scenario',37 if self.green else 31,48,40)]:
            data=self.source.read(number)
            if len(data)<16 or (len(data)-16)%stride:raise ValueError('Invalid promotion catalogue.')
            self.promotions[name]=tuple(TextRef('fixed',number,p,size) for p in range(16,len(data),stride))
            self.promotion_files.add(number)
        self.profile_options={};self.skill_options={};self.skill_descriptions={}
        self.parameter_refs=[[],[]]
        self._options()
        self.moves=self._moves()
        self.logic=self._logic()
        self.menu_labels=tuple(TextRef('fixed',1449,p,28) for p in range(0,len(self.source.read(1449)),32)) if self.modern else ()

    def category_label(self,cat):
        """Return an actual menu heading, never a submenu or the TBD sentinel.

        Remaining appearance captions are drawn from texture artwork, not
        standalone strings. Patched native headings are resolved live too.
        """
        labels=self.source.menus.get(cat,())
        if len(labels)!=1 or labels[0]['submenu']:return None
        name=labels[0]['name'].strip()
        if not name or name=='\u672a\u5b9a':return None
        return TextRef('fixed',1449,labels[0]['offset'],28)

    def string(self,index):return TextRef('indexed',self.pool_file,index,self.pool_header)

    def normalize(self,ref,value):return fullwidth_text(value)

    def default(self,ref):
        """Read the ISO baseline, never the project's already edited value."""
        if not self.modern and ref.kind=='indexed':
            from koctool.archive.file_types import decoded_entry
            original=decoded_entry(getattr(self.source,'original_document',self.source.document),ref.file)
            if ref.index>=(len(original)-16)//4:
                from koctool.archive.archive_injection import creation_replacement
                values=[self.source.replacements.get(n-1) for n in (ref.file,ref.file+1)]
                if not all(v and v.creation for v in values):raise ValueError('Missing creation default for this added voice name.')
                data,indices=[creation_replacement(v).asset_data for v in values]
                start=16+struct.unpack_from('<I',indices,16+ref.index*4)[0]
                return data[start:data.index(b'\0',start)].decode('cp932')
        if self.modern and ref.kind=='fixed' and ref.file==1454:
            from koctool.archive.file_types import decoded_entry
            original=decoded_entry(getattr(self.source,'original_document',self.source.document),1453)
            if ref.index>=len(original):
                value=self.source.replacements.get(1453)
                if not value or not value.creation:raise ValueError('Missing creation default for this added voice.')
                from koctool.archive.archive_injection import creation_replacement
                return fixed_text(creation_replacement(value).asset_data,ref.index,ref.size)
        if ref.kind=='wrestler_availability' and (not self.modern or ref.file!=1453):
            from koctool.model.wrestler_additions import defaults
            from koctool.model.wrestler_availability import offset
            data=defaults(self.source,ref.file);p,size=offset(self,ref,data)
            return int.from_bytes(data[p:p+size],'little')
        additions=getattr(self.source.replacements.get(self.source.number-1),'added_parts',())
        cached=getattr(self.assets,'_default_text_catalogue',None)
        if getattr(self.assets,'_default_additions',None)!=additions:cached=None
        if cached is None:
            import copy
            source=copy.copy(self.source)
            source.document=getattr(source,'original_document',source.document)
            source._decoded_cache={};source.replacements={};source.install({})
            if additions:
                from koctool.model.part_additions import extended_defaults
                from koctool.model.edit_text import parse_catalog
                original_read=source.read
                if self.modern:default_data=extended_defaults(source.data,additions);default_header=None
                else:
                    from koctool.model.part_additions import append_legacy
                    default_data,default_header=source.data,source.header
                    for cat,index,record,name in additions:
                        if len(parse_catalog(default_data,default_header)[str(cat)])!=index:raise ValueError('Added-part baseline count differs.')
                        default_data,default_header,_=append_legacy(default_data,default_header,cat,bytes.fromhex(record),name)
                source.data=default_data;source.header=default_header;source.categories=parse_catalog(default_data,default_header)
                source.read=lambda n:default_data if n==source.number else default_header if n==source.header_number else original_read(n)
            assets=SimpleNamespace(profile=self.assets.profile,text=source,
                executable=getattr(self.assets,'original_executable',self.assets.executable),
                category=lambda cat:source.categories.get(str(cat),[]))
            cached=self.assets._default_text_catalogue=EditTextCatalogue(assets)
            self.assets._default_additions=additions
        from koctool.model.head_order import HEAD_CATEGORIES, PART_ORDER_CATEGORIES, PART_ORDER_REFS, corresponding_index
        if ref.kind in PART_ORDER_REFS and ref.extra in PART_ORDER_CATEGORIES:
            from dataclasses import replace
            rows=self.assets.category(ref.extra)
            if '_original_index' in rows[ref.index]:index=rows[ref.index]['_original_index']
            elif ref.extra in HEAD_CATEGORIES:index=corresponding_index(rows,cached.assets.category(ref.extra),ref.index)
            else:index=ref.index
            ref=replace(ref,index=index)
        if self.modern and ref.extra==19 and ref.kind.startswith('part') and ref.index>=len(cached.assets.category(19)):
            from koctool.model.belt_catalogue import added_belt_default
            return added_belt_default(cached.source.data,ref)
        if self.modern and ref.kind=='fixed' and ref.file==1449:
            from koctool.model.head_order import category_identities
            menus=self.source.menus.get(0,())
            index=next((i for i,r in enumerate(menus) if r['offset']==ref.index),None)
            if index is not None:
                from dataclasses import replace
                original=category_identities(self.assets)[index]
                ref=replace(ref,index=cached.source.menus[0][original]['offset'])
        if ref.kind in ('saved_head_glasses', 'saved_head_palette'):
            from koctool.model.head_glasses import saved_head_default
            return saved_head_default(self, cached, ref)
        value=cached.read(ref)
        if self.modern and ref.kind=='part_link_index' and ref.extra in (*range(6,15),17):
            from koctool.model.part_details import link_target
            row=cached.assets.category(ref.extra)[ref.index]
            target=link_target(row['link_category'])
            if target is not None:
                value=next((i for i, part in enumerate(self.assets.category(target))
                            if part.get('_original_index',i)==value),value)
        if self.modern and ref.kind=='part_subgroup' and ref.extra in (0,15):
            from koctool.model.head_order import category_identities
            value=category_identities(self.assets).index(value)
        return value

    def part(self,cat,index):return TextRef('part',self.source.number,index,extra=cat)

    def part_palette(self,cat,index,channel):return TextRef('part_palette',self.source.number,index,size=channel,extra=cat)

    def part_head_flags(self,cat,index):return TextRef('part_head_flags',self.source.number,index,extra=cat)

    def read(self,ref):
        if ref.kind=='referee_availability':
            from koctool.model.referee_availability import read_field
            return read_field(self,ref)
        if ref.kind=='arena_unmapped':return -1
        if ref.kind=='arena_availability':
            from koctool.model.arena_availability import read_field
            return read_field(self,ref)
        if ref.kind=='promotion_availability':
            from koctool.model.promotion_availability import read_field
            return read_field(self,ref)
        if ref.kind=='wrestler_availability':
            from koctool.model.wrestler_availability import read_field
            return read_field(self,ref)
        if ref.kind=='move_availability':
            from koctool.model.move_availability import read_field
            return read_field(self,ref)
        if ref.kind in ('record_bits','record_text'):
            from koctool.model.record_bits import read
            return read(self,ref)
        if ref.kind=='exe_number':
            from koctool.model.record_bits import read_exe_number
            return read_exe_number(self.assets.executable,ref)
        if ref.kind=='exe_chars':
            from koctool.model.record_bits import read_exe_chars
            return read_exe_chars(self.assets.executable,ref)
        if ref.kind in ('part_source','part_subgroup','part_link_index','part_link_category','part_colour_group','part_palette_mode','part_model'):
            from koctool.model.part_details import read_field
            return read_field(self,ref)
        if ref.kind=='part':return self.assets.category(ref.extra)[ref.index]['name']
        if ref.kind in ('part_mask','part_availability'):
            from koctool.model.part_availability import read_field
            return read_field(self,ref)
        if ref.kind in ('part_head_glasses','saved_head_glasses','saved_head_palette'):
            from koctool.model.head_glasses import read_glasses
            return read_glasses(self,ref)
        if ref.kind=='part_head_flags':
            row=self.assets.category(ref.extra)[ref.index]
            return struct.unpack_from('<H',self.source.read(ref.file),row['offset']+(30 if self.modern else 48))[0]
        if ref.kind=='part_palette':
            row=self.assets.category(ref.extra)[ref.index];p=row['offset'];data=self.source.read(ref.file)
            return data[p+15+ref.size]|data[p+20+ref.size]<<8 if self.modern else data[p+44+ref.size]
        if ref.kind=='indexed':
            table=self.source.read(ref.file+1);data=self.source.read(ref.file)
            offset=ref.size+struct.unpack_from('<I',table,ref.size+ref.index*4)[0]
            return data[offset:data.index(b'\0',offset)].decode('cp932')
        if ref.kind=='move':
            data=self.source.read(ref.file);count,_,length=struct.unpack_from('<3I',data)
            pointer=16+count*8+ref.index*12
            offset=len(data)-length+struct.unpack_from('<I',data,pointer)[0]
            return data[offset:data.index(b'\0',offset)].decode('cp932')
        data=self.assets.executable if ref.kind=='exe' else self.source.read(ref.file)
        return fixed_text(data,ref.index,ref.size)

    def capacity(self,ref):
        if ref.kind=='part':return 255 if self.modern else 31
        if ref.kind=='indexed':return 4095
        if ref.kind=='move':return 255
        if ref.kind=='exe_chars':return ref.size    # (as many bytes, no end of their own)
        return ref.size-1

    def edited(self,ref,value):
        """Return decoded archive replacements and an optional executable."""
        return self.edited_many({ref:value})

    def edited_many(self,values,*,restore=()):
        """Build one transaction, retaining earlier edits to the same text pool.

        Nothing is installed until every name has passed native validation.
        """
        files={};executable=None;source=self.source;part_names={}
        def read(number):return files[number] if number in files else source.read(number)
        for ref,value in values.items():
            if self.read(ref)==value:continue
            if ref.kind=='referee_availability':
                from koctool.model.referee_availability import write_field
                executable=write_field(self,ref,value,executable if executable is not None else self.assets.executable);continue
            if ref.kind=='arena_availability':
                from koctool.model.arena_availability import write_field
                executable=write_field(self,ref,value,executable if executable is not None else self.assets.executable);continue
            if ref.kind=='promotion_availability':
                from koctool.model.promotion_availability import write_field
                files[ref.file]=write_field(self,ref,value,read(ref.file));continue
            if ref.kind=='wrestler_availability':
                from koctool.model.wrestler_availability import write_field
                files[ref.file]=write_field(self,ref,value,read(ref.file));continue
            if ref.kind=='move_availability':
                # (a Move Edit row's gate byte: with a rename of the same file, both, through read())
                from koctool.model.move_availability import write_field
                files[ref.file]=write_field(self,ref,value,read(ref.file));continue
            if ref.kind in ('record_bits','record_text'):
                from koctool.model.record_bits import write
                files[ref.file]=write(read(ref.file),ref,value,fullwidth=ref not in restore);continue
            if ref.kind=='exe_number':
                from koctool.model.record_bits import write_exe_number
                executable=write_exe_number(executable if executable is not None else self.assets.executable,ref,value)
                continue
            if ref.kind=='exe_chars':
                from koctool.model.record_bits import write_exe_chars
                executable=write_exe_chars(executable if executable is not None else self.assets.executable,ref,value,
                                           fullwidth=ref not in restore)
                continue
            if ref.kind in ('part_source','part_subgroup','part_link_index','part_link_category','part_colour_group','part_palette_mode','part_model'):
                from koctool.model.part_details import write_field
                files[ref.file]=write_field(self,ref,value,read(ref.file));continue
            if ref.kind in ('part_mask','part_availability'):
                from koctool.model.part_availability import write_field
                files[ref.file]=write_field(self,ref,value,read(ref.file));continue
            if ref.kind in ('part_head_glasses','saved_head_glasses','saved_head_palette'):
                from koctool.model.head_glasses import write_glasses
                files[ref.file]=write_glasses(self,ref,value,read(ref.file));continue
            if ref.kind=='part_head_flags':
                if ref.extra not in (0,15) or not isinstance(value,int) or not 0<=value<=0xffff:
                    raise ValueError('Invalid native head palette flags.')
                mask=6 if self.modern else 0x300
                if ref not in restore and (self.read(ref)^value)&~mask:
                    raise ValueError('Only mapped head palette flags can be imported.')
                p=self.assets.category(ref.extra)[ref.index]['offset'];data=bytearray(read(ref.file))
                struct.pack_into('<H',data,p+(30 if self.modern else 48),value)
                files[ref.file]=bytes(data);continue
            if ref.kind=='part_palette':
                from koctool.model.part_colour_transfer import palette_kind
                kind=palette_kind(self.modern,ref.extra,ref.size)
                colours,shades=self.assets.palette_engine.dimensions(kind)
                if not isinstance(value,int):raise ValueError('Invalid native colour value.')
                unset=0xFFFF if self.modern else 0xFF
                if ref not in restore and value!=unset and not (0<=value&255<colours and 0<=value>>8<shades if self.modern else 0<=value<colours*3 and value%3<shades):
                    raise ValueError('The colour is outside this game’s palette.')
                p=self.assets.category(ref.extra)[ref.index]['offset'];data=bytearray(read(ref.file))
                if self.modern:data[p+15+ref.size]=value&255;data[p+20+ref.size]=value>>8
                else:data[p+44+ref.size]=value
                files[ref.file]=bytes(data);continue
            if ref not in restore:value=fullwidth_text(value)
            if ref.kind=='part':part_names[ref.extra,ref.index]=value
            elif ref.kind=='indexed':
                files[ref.file],files[ref.file+1]=replace_indexed(read(ref.file),read(ref.file+1),ref.index,value,ref.size)
            elif ref.kind=='move':files[ref.file]=replace_pool_record(read(ref.file),ref.index,value)
            elif ref.kind=='exe':executable=replace_fixed(executable if executable is not None else self.assets.executable,ref.index,ref.size,value)
            else:files[ref.file]=replace_fixed(read(ref.file),ref.index,ref.size,value)
        if part_names:
            files[source.number]=renamed_many(read(source.number),source.header,part_names,fullwidth=False)
        if self.source.number in files:
            from koctool.model.part_details import validate
            validate(self,values,files[self.source.number])
        if self.green:
            from koctool.model.green_roster_availability import configure
            previous=executable if executable is not None else self.assets.executable
            updated=configure(previous,read(8))
            if updated!=previous:executable=updated
        return files,executable

    def stage(self,ref,value):
        return self.stage_many({ref:value})

    def stage_many(self,values,*,restore=(),head_orders=None,part_orders=None,face_categories=None,all_categories=None,add_belt=False,add_records=()):
        from koctool.archive.archive_injection import prepare_replacement,build_archive
        files,executable=self.edited_many(values,restore=restore);changes=dict(self.source.replacements)
        if all_categories is not None:
            if not self.modern:raise ValueError('This game has no hidden Face category.')
            from koctool.model.head_categories import set_enabled
            executable,files[self.source.number]=set_enabled(
                executable if executable is not None else self.assets.executable,
                files.get(self.source.number,self.source.data),all_categories)
        if self.modern:
            # Opening a category must never enable its other records as a side effect.
            from koctool.model.part_availability import needs_head_category
            if needs_head_category(self,values,files.get(self.source.number,self.source.data)):
                from koctool.model.head_categories import open_category
                executable=open_category(executable if executable is not None else self.assets.executable)
        orders = dict(head_orders or {})
        if part_orders:
            from koctool.model.head_order import validate_part_orders
            if not self.modern or orders.keys() & part_orders.keys():
                raise ValueError('This project cannot apply those part orders together.')
            validate_part_orders(self.source.data, part_orders)
            validate_part_orders(files.get(self.source.number, self.source.data), part_orders)
            orders.update((cat, (order, {})) for cat, order in part_orders.items())
        part_maps = {}
        if orders:
            from koctool.model.head_order import reorder_catalogue
            files[self.source.number],maps=reorder_catalogue(
                files.get(self.source.number,self.source.data),self.source.header,orders,
                identity_rows={cat:self.assets.category(cat) for cat in orders})
            part_maps = {cat: maps[cat] for cat in part_orders or ()}
        if face_categories is not None:
            if not self.modern:raise ValueError('This game has no native Face categories.')
            from koctool.model.head_order import reorder_face_categories,category_identities
            files[self.source.number],files[1449]=reorder_face_categories(
                files.get(self.source.number,self.source.data),
                files.get(1449,self.source.read(1449)),face_categories,all_categories=True)
            category_ids=category_identities(self.assets)
            from koctool.model.head_categories import category_open
            active=all_categories if all_categories is not None else category_open(executable if executable is not None else self.assets.executable)
            if not active and tuple(category_ids[i] for i in face_categories)[5]!=5:
                raise ValueError('Enable an individual head in the Mystery category before moving that category.')
        added_parts=getattr(self.source.replacements.get(self.source.number-1),'added_parts',())
        added_counts={}
        if add_records:
            from koctool.model.part_additions import append_record
            data=files.get(self.source.number,self.source.data)
            for cat,record,name in add_records:
                if self.modern:data,creation=append_record(data,cat,record,name)
                else:
                    from koctool.model.part_additions import append_legacy
                    header=files.get(self.source.header_number,self.source.header)
                    data,header,creation=append_legacy(data,header,cat,record,name);files[self.source.header_number]=header
                if self.modern and cat in (0,15):
                    # Creation defaults use original submenu identities, just
                    # like ISO defaults, even when categories were reordered.
                    from koctool.model.head_order import category_identities
                    ids=category_identities(self.assets)
                    if face_categories is not None:ids=tuple(ids[i] for i in face_categories)
                    raw=bytearray.fromhex(creation[2]);raw[7]=ids[raw[7]]
                    creation=(cat,creation[1],bytes(raw).hex(),creation[3])
                if self.modern:
                    # Creation defaults are reconstructed against the original
                    # catalogue, so their links use original row identities.
                    from koctool.model.part_details import link_target
                    raw=bytearray.fromhex(creation[2])
                    target=link_target(struct.unpack_from('<b',raw,12)[0])
                    index=struct.unpack_from('<H',raw,10)[0]
                    if target is not None and target in range(25):
                        linked=self.assets.category(target)
                        if index<len(linked):struct.pack_into('<H',raw,10,linked[index].get('_original_index',index))
                    creation=(creation[0],creation[1],raw.hex(),creation[3])
                added_parts=(*added_parts,creation);added_counts[cat]=added_counts.get(cat,0)+1
            files[self.source.number]=data
        if add_belt:
            if not self.modern:raise ValueError('The missing belt belongs to KOC II.')
            from koctool.model.belt_catalogue import append_missing_belt
            from koctool.model.edit_text import parse_catalog
            data=files.get(self.source.number,self.source.data);before=len(parse_catalog(data)['19'])
            data,index=append_missing_belt(data)
            if index==before:
                row=parse_catalog(data)['19'][index];offset=row['offset']
                added_parts=(*added_parts,(19,index,data[offset:offset+32].hex(),row['name']))
                added_counts[19]=added_counts.get(19,0)+1
            files[self.source.number]=data
        for number,data in files.items():
            previous=changes.get(number-1)
            value=prepare_replacement(self.source.document,number-1,data,
                mode='Store uncompressed',path='Edit mode text',game_format=self.source.game)
            if previous is not None:
                from dataclasses import replace
                value=replace(value,row_keys=previous.row_keys,row_colours=previous.row_colours,face_category_order=previous.face_category_order,head_row_order=previous.head_row_order,added_parts=previous.added_parts,creation=previous.creation,append_group=previous.append_group)
            if number==1449 and face_categories is not None:
                from dataclasses import replace
                value=replace(value,face_category_order=tuple(category_ids[i] for i in face_categories))
            if number==self.source.number:
                from dataclasses import replace
                from koctool.model.head_order import corresponding_index,original_categories
                original=original_categories(self.assets)
                lineage=[]
                existing = dict(getattr(previous, 'head_row_order', ()))
                for cat in dict.fromkeys((0, 15, *existing, *orders)):
                    rows=self.assets.category(cat)
                    order=orders.get(cat,(range(len(rows)),{}))[0]
                    base=original[str(cat)]
                    if len(rows)!=len(base):
                        raise ValueError('Part order does not match the original catalogue size.')
                    row_ids=[row['_original_index'] if '_original_index' in row else
                             corresponding_index(rows,base,i) if cat in (0,15) else i
                             for i,row in enumerate(rows)]
                    lineage.append((cat,tuple(row_ids[i] for i in order)+tuple(range(len(rows),len(rows)+added_counts.get(cat,0)))))
                value=replace(value,head_row_order=tuple(lineage),added_parts=added_parts)
            changes[number-1]=value
        if part_maps:
            from koctool.model.head_order import remap_replacement
            changes = {i: remap_replacement(value, part_maps) for i, value in changes.items()}
        return changes,build_archive(self.source.document,changes,self.source.game) if files else None,executable

    def _string_options(self,key,start,count,target=None):
        options=self.details._options[key]
        (target if target is not None else self.profile_options)[key]=tuple(
            (code,self.string(start+i)) for i,(code,_) in enumerate(options[:count]))

    def _options(self):
        if self.modern:
            for key,start,count in [('weight_class',60,4),('nationality',135,40),('build',64,5),
                    ('fight_style',69,26),('reversal_probability',69,26),('reversal_moves',69,40),
                    ('favourite_colour',109,23),('popularity',132,3)]:
                self._string_options(key,start,count)
            voices=self.source.read(1454)
            self.profile_options['voice1']=self.profile_options['voice2']=tuple(
                (struct.unpack_from('<H',voices,p+44)[0],TextRef('fixed',1454,p,44)) for p in range(0,len(voices),48))
            for key,start,count in [('mode_skill',175,10),('match_skill',225,35)]:
                self.skill_options[key]=tuple((i+1,self.string(start+i*5)) for i in range(count))
                for i in range(count):self.skill_descriptions[key,i+1]=tuple(self.string(start+i*5+j) for j in range(1,5))
            self.skill_options['preset']=tuple((i,self.string(400+i*4)) for i in range(25))
            for i in range(25):self.skill_descriptions['preset',i]=tuple(self.string(400+i*4+j) for j in range(1,4))
        else:
            from koctool.model.legacy_sound_additions import voice_layout
            _,voice_start,voice_count=voice_layout(self.assets.executable,self.assets.profile)
            for key,start,count in [('nationality',779 if self.green else 622,40 if self.green else 38),
                    ('fight_style',819 if self.green else 660,26),('reversal_probability',819 if self.green else 660,26),
                    ('reversal_moves',819 if self.green else 660,46),('favourite_colour',1644 if self.green else 1416,23),
                    ('voice1',voice_start,voice_count),('popularity',1667 if self.green else 1439,3)]:
                self._string_options(key,start,count)
            self.profile_options['voice2']=self.profile_options['voice1']
            self.profile_options['flip_name']=tuple((i,self.string(n)) for i,n in enumerate((15,14)))
            self.profile_options['separator']=tuple((i,self.string(17+i)) for i in range(4))
            base=0x33BC18 if self.green else 0x317418;extra=0x3252D0 if self.green else 0x302A28
            def word(i):return TextRef('exe',0,executable_offset(self.assets.executable,base+i*8,8),8)
            def special(i):return TextRef('exe',0,executable_offset(self.assets.executable,extra+i*16,16),16)
            self.profile_options['weight_class']=tuple(enumerate((special(0),word(0),word(1),special(1))))
            self.profile_options['build']=tuple((i,word(10+i)) for i in range(5))
            for key,options in [('strength',((2,5),(1,3),(0,6))),('breathing',((2,2),(1,3),(0,4))),
                                ('speed',((2,8),(1,3),(0,9)))]:
                self.skill_options[key]=tuple((code,word(i)) for code,i in options)
            self.skill_options['climbing']=tuple(enumerate((special(2),word(7),special(3))))
            for key,start,count in [('critical',1281 if self.green else 1122,7),
                    ('special',865 if self.green else 706,31),('composite',896 if self.green else 737,73)]:
                self._string_options(key,start,count,self.skill_options)
            for key,start in [('special',969 if self.green else 810),('composite',1062 if self.green else 903)]:
                for i,(code,_) in enumerate(self.skill_options[key]):
                    self.skill_descriptions[key,code]=tuple(self.string(start+i*3+j) for j in range(3))
            start=757 if self.green else 600
            self.parameter_refs=[[(label,self.string(start+side*11+i)) for i,label in enumerate(labels)]
                                 for side,labels in enumerate(LEGACY_PARAMETERS)]

    def _moves(self):
        from koctool.model.wrestler_moves import button_parts,legacy_category_string_index
        groups=[]
        if self.modern:
            from koctool.model.wrestler_moves import II_CATEGORIES
            data=self.source.read(2009);count,total,_=struct.unpack_from('<3I',data);directory={}
            for g in range(count):
                _,n,first=struct.unpack_from('<HHI',data,16+g*8)
                directory[g]=tuple(TextRef('move',2009,first+i) for i in range(n))
            for cat,title in enumerate(II_CATEGORIES):
                slots=[(i,r) for i,r in enumerate(self.details.move_rows) if r[3]==cat]
                indices={r[4] for _,r in slots}
                if 5<=cat<=16:
                    from koctool.model.wrestler_details import clutch_group
                    parents=[r for r in self.details.move_rows if r[3]==4]
                    choices=self.details.move_options[parents[cat-5][4]]
                    indices={clutch_group(cat,ordinal,code) for ordinal in range(len(slots))
                             for code,_ in choices}
                    indices={g for g in indices if 0<=g<count}
                situations=tuple(TextRef('fixed',1451,i*36,28) for i,_ in slots)
                refs=tuple(dict.fromkeys(ref for g in sorted(indices) for ref in directory[g]))
                buttons=tuple(button_parts(self.details,r[2]) for _,r in slots)
                groups.append((TextGroup(title,situations,buttons=buttons),TextGroup('Move Names',refs)))
        else:
            kindfile=11 if self.green else 10;menufile=12 if self.green else 11;movefile=10 if self.green else 9
            for cat,(title,kinds) in enumerate(zip(self.details.move_kind_names,self.details.move_kinds)):
                slots=[i for i,(_,m) in enumerate(self.details.move_rows) if m[0]==cat]
                situations=tuple(TextRef('fixed',menufile,16+i*44,28) for i in slots)
                from koctool.model.wrestler_legacy_moves import catalogue_indices
                indices=set(i for slot in slots for i in catalogue_indices(self.details,slot))
                refs=tuple(TextRef('fixed',movefile,16+i*64,52) for i in sorted(indices))
                buttons=tuple(button_parts(self.details,self.details.move_buttons[i]) for i in slots)
                caption=legacy_category_string_index(self.details,cat)
                category_ref=self.string(caption) if caption is not None else TextRef('fixed',kindfile,16+cat*36,28)
                groups.append((TextGroup(self.read(category_ref),situations,category_ref,buttons),TextGroup('Move Names',refs)))
        return groups

    def _logic(self):
        if self.modern:
            from koctool.model.wrestler_logic import SITUATIONS
            # Labels sharing a root/variant are indexed by the native menu atlas.
            return [TextGroup(title,tuple(TextRef('fixed',1452,i*48,32)
                    for i,(_,meta) in enumerate(self.details.logic_rows) if meta[4]==root))
                    for root,title in enumerate(SITUATIONS)]+[
                    TextGroup('Nested Actions',tuple(TextRef('fixed',1452,i*48,32)
                    for i,(_,meta) in enumerate(self.details.logic_rows) if meta[4]==9999))]
        gf,rf=(19,20) if self.green else (17,18)
        return [TextGroup(title,tuple(TextRef('fixed',rf,16+i*80,68)
                    for i in range(meta[2],meta[2]+meta[3])),TextRef('fixed',gf,16+n*76,68))
                for n,(title,meta) in enumerate(self.details.logic_groups)]
