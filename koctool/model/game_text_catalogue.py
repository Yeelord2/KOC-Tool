"""Identified game text, including mode scripts outside the edit-mode pools.

File IDs remain the identity. Descriptions do not imply that a file's runtime
use has been traced; unlabelled sources stay visible in the file browser.
"""
from collections import OrderedDict
from dataclasses import dataclass
import re
import struct

from koctool.archive.file_types import decoded_entry, text_strings, rebuild_text, parse_text
from koctool.model.edit_text_catalogue import EditTextCatalogue, TextRef, encoded_text


@dataclass(frozen=True)
class TextFile:
    number: int
    name: str
    description: str
    info: dict
    uses: str = ''          # (the other pages using it, and Game Text's sections showing it: model.text_file_uses)


II_DESCRIPTIONS={1442:'Shared menus and edit text',1444:'Action and control help',
    1446:'Game menus and mode options',1449:'Edit menu labels',1456:'Training dialogue',
    2381:'Audience and match options',2397:'Secret Shop items',2398:'Secret Shop categories',
    2399:'Difficulty / clear message',2400:'Mode progress save message',
    2805:'Promotion names',2902:'Match Maker hints',3134:'Credits',3135:'Sound credits'}
for _n in range(2806,2814):II_DESCRIPTIONS[_n]='Match Maker shows'
for _n in range(2878,2886):II_DESCRIPTIONS[_n]='Promoter dialogue'


# KOC II's dialogue edited structurally (the user, 2026-10-22: "Dialogue, maybe include in the text page"): a Match
# Maker page's words (model.mm_dialogue: its tags, quotes, ↓ and headers kept; every identical copy written) and a
# Dojo line record in place (model.dojo). TextRef('mm_page', file, page index) / TextRef('dojo_line', 1456, record).
DIALOGUE_KINDS=('mm_page','dojo_line')
RECORD_KINDS=('record_bits','record_text')     # (a record's own fields: record_bits.py)
# The mode-text groups these replace (file numbers): the advice and tips files, the Dojo's inferred fields
SUPERSEDED=frozenset((1456,2902,*range(2878,2886)))


def live_embedded_info(data,info):
    """Keep field identities while allowing a longer label edited elsewhere.

    Inferred binary fields record the original occupied length, not a native
    slot capacity. A valid replacement can extend beyond that old length.
    Never cross another known field or widen a validated fixed-size record.
    """
    if info['structure']!='embedded' or info.get('record_size'):return info
    fields=info['fields'];updated=[]
    for i,(start,capacity) in enumerate(fields):
        if b'\0' not in data[start:start+capacity+1]:
            limit=min(len(data),start+2049,fields[i+1][0] if i+1<len(fields) else len(data))
            end=data.find(b'\0',start+capacity+1,limit)
            if end>=0:
                from koctool.archive.mixed_text import _readable
                if _readable(data[start:end]) is not None:capacity=end-start
        updated.append((start,capacity))
    return dict(info,fields=updated)


def _pool_info(data,info):
    """A NUL-separated pool as it is (2026-10-23, every .koctext file checked as the editors show it): Red file14 /
    Green file15 hold one title (タイトル) behind a 16-byte header counting its bytes — the header is no text (it showed
    as a line break and fifteen empty rows) — and the NULs after a pool's last entry are padding, not entries."""
    start=info.get('text_data_start',0)
    if (start==0 and len(data)>16 and struct.unpack_from('<I',data)[0]==len(data)-16 and not any(data[4:16])
            and data[16:].rstrip(b'\0')):
        start=16
    body=data[start:].rstrip(b'\0')
    end=start+len(body)+1 if body and len(data)>start+len(body) else info.get('text_data_end')
    return dict(info,text_data_start=start,text_data_end=end)


def _quoted_records(lines):
    """A script's lines with each quoted record as one row (2026-10-23, "ensure that it's displayed correctly in the
    editors"): KOC II's event objectives and Match Maker speeches are records of 2-19 lines that open with " at a
    line's start and close with " at a line's end (842 of them, no other quotes in its scripts); one per row, its text
    the lines between the quotes ("\\n" between them), 'lines' the script lines it is written back to (edited_many,
    the same number of lines). Any other line stays a row of its own."""
    out=[];i=0
    closes=lambda text:text.endswith('"') and text.count('"')%2==1
    while i<len(lines):
        text=lines[i]['text']
        if text.startswith('"') and text.count('"')%2==1:
            j=next((k for k in range(i+1,len(lines)) if '"' in lines[k]['text']),None)
            if j is not None and closes(lines[j]['text']):
                group=lines[i:j+1]
                out.append(dict(group[0],index=len(out),text='\n'.join(l['text'] for l in group)[1:-1],
                                lines=tuple(l['index'] for l in group),quoted=True))
                i=j+1
                continue
        out.append(dict(lines[i],index=len(out),lines=(lines[i]['index'],)))
        i+=1
    return out


def _line_changes(records,changes):
    """{script line: its new text} for {row: new text} of _quoted_records rows (a record's quotes put back)."""
    result={}
    for index,value in changes.items():
        record=records[index]
        lines=(f'"{value}"' if record.get('quoted') else value).split('\n')
        if len(lines)!=len(record['lines']):
            raise ValueError('Keep the original line breaks in script text.')
        result.update(zip(record['lines'],lines))
    return result


class GameTextCatalogue(EditTextCatalogue):
    def __init__(self,assets):
        super().__init__(assets)
        from koctool.model import text_file_uses
        serial=assets.profile
        # (KOC II's Match Maker speeches named as Mode text names them, each copy saying whose it is)
        titles={}
        if self.modern:
            from koctool.model import mm_dialogue as mm
            for _,_,title,entry in mm.groups():
                for copy in mm.copies(entry):
                    titles[copy+1]=title if copy==entry else f'{title} (copy of file{entry+1}, written with it)'
        self.files=tuple(TextFile(r.index+1,f'file{r.index+1}{r.info.extension}',
            titles.get(r.index+1) or (II_DESCRIPTIONS.get(r.index+1) if self.modern else None)
            or text_file_uses.uses(serial,r.index+1)[0] or r.info.description,r.info.text,
            text_file_uses.describe(serial,r.index+1)) for r in assets.text_files)
        self.by_file={f.number:f for f in self.files}
        # (a scenario script named as Mode text names it, where the disc scan only knew its layout)
        generic=lambda d:d in ('Plain text','NUL-separated text') or d.startswith(('Binary data','KOC text table'))
        named={n:title.split(' · file')[0] for n,title in self.mode_sources()}
        if any(generic(f.description) and f.number in named for f in self.files):
            from dataclasses import replace
            self.files=tuple(replace(f,description=named[f.number]) if generic(f.description) and f.number in named
                             else f for f in self.files)
            self.by_file={f.number:f for f in self.files}
        # Reuse lazy parsing across table refreshes, invalidated by byte identity.
        if not hasattr(assets,'_game_text_cache'):assets._game_text_cache=OrderedDict()
        self.cache=assets._game_text_cache

    def mode_sources(self):
        if self.modern:
            return [(2397,'Secret Shop Items'),(2398,'Secret Shop Categories'),
                    (2399,'Difficulty / Clear Message'),(2400,'Mode Progress Save Message'),
                    (2902,'Match Maker Hints'),(1456,'Training Dialogue')]+[
                    (n,f'Match Maker Shows · file{n}') for n in range(2806,2814)]+[
                    (n,f'Promoter Dialogue · file{n}') for n in range(2878,2886)]
        ranges=((1108,1115,'Scenario Opening'),(1115,1122,'Scenario Ending'),(1122,1129,'Scenario Clear')) if self.green else (
                (795,800,'Scenario Opening'),(800,805,'Scenario Clear'),(805,810,'Scenario Ending'))
        return [(n,f'{title} · file{n}') for start,end,title in ranges for n in range(start,end) if n in self.by_file]

    def _move_name_rows(self):
        """Map each live Move Edit row to its disc row, including families moved by an import."""
        from koctool.model.modern_move_transfer import name_tables
        data = self.source.read(2009)
        cached = getattr(self, '_move_rows_cache', None)
        if cached is not None and cached[0] is data:
            return cached[1]
        original = decoded_entry(self.source.original_document, 2008)
        groups, total, _, _ = name_tables(data, 12)
        old_groups, old_total, _, _ = name_tables(original, 12)
        rows = {}
        for group in range(groups):
            size, first = struct.unpack_from('<HI', data, 18 + 8 * group)
            old_size, old_first = (struct.unpack_from('<HI', original, 18 + 8 * group)
                                   if group < old_groups else (0, 0))
            if first + size > total or old_first + old_size > old_total:
                raise ValueError('A move-name family extends past the record table.')
            for offset in range(size):
                rows[first + offset] = old_first + offset if offset < old_size else None
        self._move_rows_cache = data, rows
        return rows

    def file_refs(self,number):
        if self.modern and number == 2009:
            return tuple(TextRef('move', number, i) for i in sorted(self._move_name_rows()))
        if number in ((1442,1444,1446) if self.modern else (self.pool_file,)):
            header=0 if self.modern else 16
            data=self.source.read(number);table=self.source.read(number+1)
            if (len(table)-header)%4:raise ValueError('Invalid text index size.')
            refs=tuple(TextRef('indexed',number,i,header) for i in range((len(table)-header)//4))
            for ref in refs:
                offset=header+struct.unpack_from('<I',table,header+ref.index*4)[0]
                if not header<=offset<len(data) or b'\0' not in data[offset:]:raise ValueError('Invalid text index.')
            return refs
        _,records=self.records(number)
        return tuple(TextRef('archive_text',number,i) for i in range(len(records)))

    def records(self,number,original=False):
        source=self.source
        key=number,original;cached=self.cache.get(key)
        if original and cached:
            self.cache.move_to_end(key);return cached[1:]
        data=decoded_entry(source.original_document,number-1) if original else source.read(number)
        if cached and (original or cached[0] is data):
            self.cache.move_to_end(key);return cached[1:]
        info=self.by_file[number].info
        if number in self.promotion_files and info['structure']=='embedded':
            # (Red / Green's promotion tables read as the name records they are — 48-byte rows, every one listed and
            # the rows a project adds: the disc's text scan found only the names written in them)
            info={'structure':'records','encoding':'cp932','entry_size':48,'text_data_start':16,
                  'text_data_end':len(data)}
        if info['encoding']=='utf-8' and not info.get('bom'):
            original_data=data if original else decoded_entry(source.original_document,number-1)
            if original_data.isascii():info=dict(info,encoding='cp932')
        # Internal pointer tables change size after an edit. Fixed binary fields
        # retain the original offsets/capacities even when the text gets shorter.
        if info['structure'] in ('A','B','C'):
            info=parse_text(data,source.document.sector_size)
        elif info['structure']=='records' and len(data)>16 and not (len(data)-16)%info['entry_size']:
            # (a table the project grew — a promotion added on the Promotions page — read to its end)
            info=dict(info,text_data_end=len(data))
        elif info['structure']=='nul':
            info=_pool_info(data,info)
        info=live_embedded_info(data,info)
        records=text_strings(data,info,errors='backslashreplace')
        if info['structure']=='plain':
            records=_quoted_records(records)
        self.cache[key]=(data,info,records)
        self.cache.move_to_end(key)
        while len(self.cache)>12:self.cache.popitem(last=False)
        return info,records

    # -------------------------------------------------------------- dialogue
    def dialogue_groups(self):
        """[(key, title, refs, note)] of KOC II's Match Maker and Dojo dialogue (``refs()`` its rows), else []."""
        if not self.modern:return []
        from koctool.model import dojo, mm_dialogue as mm
        groups=[]
        for kind,slot,title,entry in mm.groups():
            others=[e+1 for e in mm.copies(entry) if e!=entry]
            note=(f'{self.source.archive} · file{entry+1}'+(f' (written to its copies too: file{others[0]}, file{others[1]})'
                  if len(others)==2 else '')+'. A row is a page: its expression / speaker tags (（笑） （藤波） …) stay at '
                  'its end; quotes, ↓ and the advice headers stay as they are.')
            groups.append((f'mm.{entry}',title,lambda n=entry+1:tuple(TextRef('mm_page',n,i)
                           for i in range(len(self._mm_pages(n)))),note))
        groups.append(('dojo','Training Dialogue',lambda:tuple(TextRef('dojo_line',dojo.ENTRY+1,line[0])
                       for line in dojo.lines(self.source.read(dojo.ENTRY+1))),
                       f'{self.source.archive} · file{dojo.ENTRY+1}. A row is one line record of the Dojo screen, edited '
                       'in place: full-width, up to 41 characters; 「…」 is drawn yellow.'))
        return groups

    def _dialogue_data(self,number,original=False):
        if not original:return bytes(self.source.read(number))
        originals=self.__dict__.setdefault('_dialogue_originals',{})     # (the disc's: read once)
        if number not in originals:originals[number]=bytes(decoded_entry(self.source.original_document,number-1))
        return originals[number]

    def _mm_pages(self,number,original=False):
        from koctool.model import mm_dialogue as mm
        data=self._dialogue_data(number,original)
        key=('mm',number,original);cached=self.cache.get(key)
        if cached and cached[0] is data or cached and cached[0]==data:return cached[1]
        pages=mm.entry_pages(data)
        self.cache[key]=(data,pages);self.cache.move_to_end(key)
        while len(self.cache)>12:self.cache.popitem(last=False)
        return pages

    def _dialogue_read(self,ref,original=False):
        from koctool.model import dojo, mm_dialogue as mm
        if ref.kind=='mm_page':return mm.split(self._mm_pages(ref.file,original)[ref.index][2])[0].replace('\r\n','\n')
        return dojo.line_text(self._dialogue_data(ref.file,original),ref.index)

    def dialogue_tags(self,ref):
        """A Match Maker page's trailing tags as stored (its expression / speaker), else ''."""
        from koctool.model import mm_dialogue as mm
        return mm.split(self._mm_pages(ref.file)[ref.index][2])[1] if ref.kind=='mm_page' else ''

    def dialogue_title(self,ref):
        """(the Row frame's title, its English note) for a dialogue row."""
        from koctool.model import dojo, mm_dialogue as mm
        if ref.kind=='mm_page':
            item,page,_=self._mm_pages(ref.file)[ref.index]
            tags=self.dialogue_tags(ref).strip(' 　')
            return f'Speech {item+1} · page {page+1}'+(f' · {tags}' if tags else ''),mm.describe_tags(tags)
        line=next((l for l in dojo.lines(self._dialogue_data(ref.file)) if l[0]==ref.index),None)
        if line is None:return 'Line',''
        speaker=dojo.SPEAKERS.get(line[2],'')
        return f'Section {line[3]} · page {line[4]} · line {line[5]}'+(f' · {speaker}' if speaker else ''),''

    def dialogue_problem(self,ref,value):
        """Why ``value`` cannot be stored in a dialogue row ('' when it can)."""
        from koctool.model import dojo, mm_dialogue as mm
        if ref.kind=='dojo_line':return dojo.problem(value)
        found=mm.problems(ref.file-1,value,self._dialogue_read(ref,True),self.dialogue_tags(ref))
        return ('This page cannot hold it: '+'; '.join(found)+'.') if found else ''

    def text_format(self,number):
        """What file ``number``'s rows are beyond their text (model.text_formats: a Secret Shop item's fields, a rule,
        a show's line …), or None."""
        cache=self.__dict__.setdefault('_formats',{})
        if number not in cache:
            from koctool.model.text_formats import format_for
            cache[number]=format_for(self,number) if number in self.by_file else None
        return cache[number]

    def row_texts(self,number,copy=True):
        """The file's rows' texts as the table lists them (the project's, without drafts); ``copy=False``: the cached
        list itself, not to be changed (a check on every painted row)."""
        records=self.records(number)[1]
        cache=self.__dict__.setdefault('_row_texts',{})
        hit=cache.get(number)
        if hit is None or hit[0] is not records:
            hit=cache[number]=(records,[r['text'] for r in records])
        return list(hit[1]) if copy else hit[1]

    def fixed_reason(self,ref):
        """Why a text file's row of one value stays as it is, as its format says ('' when it may be edited)."""
        if ref.kind!='archive_text':return ''
        fmt=self.text_format(ref.file)
        if fmt is None:return ''
        rows=self.row_texts(ref.file,copy=False)
        try:
            return fmt.fixed(rows,ref.index) if fmt.handles(rows,ref.index) else ''
        except (ValueError,IndexError,KeyError):
            return ''

    def offset_in(self,ref,data):
        """Where row ``ref`` (archive_text) starts in ``data`` — its file with any edits — as the table lists the rows
        (View Hex)."""
        info,_=self.records(ref.file)
        if info['structure'] in ('A','B','C'):info=parse_text(data,self.source.document.sector_size)
        elif info['structure']=='nul':info=_pool_info(data,info)
        rows=text_strings(data,info,errors='backslashreplace')
        if info['structure']=='plain':rows=_quoted_records(rows)
        return rows[ref.index]['offset']

    # ------------------------------------------------------- grown tables
    def record_origin(self,ref):
        """The disc's row a name-records row stands for, or None for a row the project added (the user, 2026-10-23:
        "when I add a promotion, the game text page replaced the text for the last stable instead of adding a new text
        entry"). Promotions are added as stable_records.add_stable adds them: KOC II's just before 引退, which stays the
        last row (availability 4), Red / Green's after the last."""
        if ref.kind!='archive_text':return ref.index
        info,records=self.records(ref.file)
        if info['structure']!='records':return ref.index
        originals=self.records(ref.file,True)[1]
        added=len(records)-len(originals)
        if added<=0:return ref.index
        start=len(originals)
        stride=info['entry_size']
        if self.modern and stride==40:
            from koctool.model.stable_records import StableRecords
            last=lambda data:data[len(data)-stride+39]
            if last(self._dialogue_data(ref.file,True))==last(self.source.read(ref.file))==StableRecords.RETIRED:
                start-=1
        if ref.index<start:return ref.index
        return None if ref.index<start+added else ref.index-added

    def added(self,ref):
        """Whether ``ref`` is a row the project added (no disc text to show or go back to)."""
        try:return ref.kind=='archive_text' and self.record_origin(ref) is None
        except (KeyError,IndexError,ValueError):return False

    def name_room(self,ref):
        """Shift-JIS bytes a promotion-name row holds (as the Promotions page allows), else None."""
        if ref.kind!='archive_text' or ref.file not in self.promotion_files:return None
        return (31 if ref.file==2021 else 36) if self.modern else 39

    def read(self,ref):
        if ref.kind=='archive_text':return self.records(ref.file)[1][ref.index]['text']
        if ref.kind in DIALOGUE_KINDS:return self._dialogue_read(ref)
        return super().read(ref)

    def default(self,ref):
        if self.modern and ref.kind == 'move' and ref.file == 2009:
            origin = self._move_name_rows().get(ref.index)
            if origin is None:
                return ''
            ref = TextRef('move', 2009, origin)
        if ref.kind=='archive_text':
            index=self.record_origin(ref)
            return '' if index is None else self.records(ref.file,True)[1][index]['text']
        if ref.kind in DIALOGUE_KINDS:return self._dialogue_read(ref,True)
        return super().default(ref)

    def capacity(self,ref):
        if ref.kind=='dojo_line':
            from koctool.model.dojo import MAX_BYTES
            return MAX_BYTES
        if ref.kind=='mm_page':
            from koctool.model import mm_dialogue as mm
            spaces=mm.TAG.sub('',self.dialogue_tags(ref))
            return mm.limits(ref.file-1)[0]-len(spaces.encode('cp932'))
        return super().capacity(ref)

    def editable(self,ref):
        if ref.kind in DIALOGUE_KINDS:return True
        return ref.kind!='archive_text' or not self.records(ref.file)[1][ref.index].get('decode_error')

    def normalize(self,ref,value):
        # Script text also contains commands, quotes and TSV fields. Unlike the
        # native name pools, converting those ASCII characters breaks parsing.
        if ref.kind=='archive_text' and self.by_file[ref.file].info['structure'] in ('plain','nul','headered'):
            return value
        if ref.kind in DIALOGUE_KINDS:return value      # (stored as typed: checked by dialogue_problem)
        return super().normalize(ref,value)

    def edited_many(self,values,*,restore=()):
        files,executable=super().edited_many({r:v for r,v in values.items() if r.kind!='archive_text'
                                              and r.kind not in DIALOGUE_KINDS and r.kind not in RECORD_KINDS},
                                             restore=restore)
        grouped,names={},{}
        for ref,value in values.items():
            if ref.kind!='archive_text' or value==self.read(ref):continue
            if self.name_room(ref) is not None:
                names[ref]=value;continue
            previous=self.read(ref)
            if ref not in restore and not self.editable(ref):
                raise ValueError('This entry contains invalid encoded bytes. Use View Hex to inspect the file.')
            if ref not in restore:value=self.normalize(ref,value)
            encoded_text(value,previous)
            info=self.by_file[ref.file].info
            if info['structure'] in ('A','B','C') and not value:
                raise ValueError('A pointer-table text entry cannot be empty.')
            # (a row a format knows — a Secret Shop item, a rule …: its fields' rules, not "numbers unchanged")
            fmt=self.text_format(ref.file)
            rows=self.row_texts(ref.file) if fmt is not None else None
            formatted=fmt is not None and fmt.handles(rows,ref.index)
            if formatted:
                message=fmt.problem(rows,ref.index,value)
                if message:raise ValueError(message)
            if info['structure']=='plain':
                # (a quoted record's row holds its lines: as many as it had)
                if '\r' in value or value.count('\n')!=previous.count('\n') or value.count('\t')!=previous.count('\t'):
                    raise ValueError('Keep the original line and tab separators in script text.')
                # Quotes delimit multiline records; preserve their boundaries.
                if value.count('"')!=previous.count('"'):
                    raise ValueError('Keep the original script quotation marks.')
                for old,new in zip(previous.split('\t'),value.split('\t')):
                    if not formatted and re.fullmatch(r'[\s\d.,+\-]+',old) and old!=new:
                        raise ValueError('Numeric script fields must remain unchanged in the Text Editor.')
            grouped.setdefault(ref.file,{})[ref.index]=value
        for number,changes in grouped.items():
            info,records=self.records(number)
            if info['structure']=='plain':
                changes=_line_changes(records,changes)          # (rows → the script lines they are)
            files[number]=rebuild_text(self.source.read(number),info,changes)
        # Dialogue: a Match Maker page's words into every copy of its entry; a Dojo line into its record, in place.
        from koctool.model import dojo, mm_dialogue as mm
        pages,lines={},{}
        for ref,value in values.items():
            if ref.kind not in DIALOGUE_KINDS or value==self.read(ref):continue
            message=self.dialogue_problem(ref,value)
            if message:raise ValueError(message)
            (pages if ref.kind=='mm_page' else lines).setdefault(ref.file,{})[ref.index]=value
        for number,changes in pages.items():
            count=len(self._mm_pages(number))
            for entry in mm.copies(number-1):
                base=files.get(entry+1,self.source.read(entry+1))
                if len(mm.entry_pages(base))!=count:
                    raise ValueError(f'file{entry+1} no longer has the pages of file{number}: edit it in Text files.')
                files[entry+1]=mm.with_words(base,changes)
        for number,changes in lines.items():
            files[number]=dojo.with_lines(files.get(number,self.source.read(number)),changes)
        # Promotion names as the Promotions page writes them (stable_records.rename_stable_files): the name field's
        # room, and Match Maker's name lookups (files 2798-2805) following a renamed file2021 promotion.
        from koctool.model.stable_records import rename_stable_files
        for ref,value in names.items():
            read=lambda n:files[n] if n in files else self.source.read(n)
            files.update(rename_stable_files(read,ref.file,ref.index,value,self.modern,fullwidth=False))
        # A record's own fields (record_bits / record_text: a wrestler's names in their rooms, height, weight,
        # birthday) last, over the file as the rows above left it (its text rows are rebuilt from the project's file,
        # which would drop them).
        from koctool.model.record_bits import write
        for ref,value in values.items():
            if ref.kind in RECORD_KINDS and value!=self.read(ref):
                files[ref.file]=write(files.get(ref.file,self.source.read(ref.file)),ref,value,
                                      fullwidth=ref not in restore)
        return files,executable
