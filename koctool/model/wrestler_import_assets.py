"""Content-based appearance dependencies for whole-wrestler transfers.

New heads receive all twelve fits. New clothing uses the target game's fitted
body models. Existing archive IDs and catalogue rows are never repurposed.
"""
from koctool.model.edit_catalog import outfit_shape_source
import copy
import hashlib
import struct
from dataclasses import replace
from koctool.model.edit_catalog import CATEGORY_SLOTS,appearance_source,CATEGORY_NAMES
from koctool.model.body_textures import body_tables
from koctool.model.compact_heads import files as head_files
from koctool.codecs.koc_assets import parse_texture,parse_model,convert_texture_bytes,convert_model_bytes
from koctool.model.expanded_assets import allocate_set,bank_sources,head_sources
from koctool.archive.archive_injection import prepare_replacement


def texture_identity(data):
    pictures=parse_texture(data).pictures
    return tuple((p.width,p.height,p.bits_per_pixel,p.picture_format,p.palette,p.image) for p in pictures)


def digest(items):
    h=hashlib.sha256()
    for item in items:
        raw=repr(item).encode('utf-8') if not isinstance(item,bytes) else item
        h.update(struct.pack('<I',len(raw)));h.update(raw)
    return h.digest()


class AppearanceTransfer:
    def __init__(self,source,target,record):
        self.source=source;self.target=target;self.record=record
        self.mapped={};self.hashes={};self.model_hashes={};self.new_rows={};self.added=[];self.part_indices={}

    def model(self,a,number):
        key=(id(a.document),id(a.replacements),number,self.target.game)
        if key not in self.model_hashes:
            raw=a.read_file(number)
            if parse_model(raw).format!=self.target.game:
                raw,_=convert_model_bytes(raw,self.target.game,position_scale=4096)
            self.model_hashes[key]=hashlib.sha256(raw).digest()
        return self.model_hashes[key]

    def head_hash(self,a,code):
        first,tex=head_files(a,code)
        return digest([*(self.model(a,first+i) for i in range(12)),repr(texture_identity(a.read_file(tex))).encode('utf-8')])

    def bank(self,a,cat,shape=0):
        slot=0 if cat==17 and shape==1 else CATEGORY_SLOTS[cat][0]
        return next(g for g in body_tables()[a.profile]['groups'] if slot in g['slots'])

    def design_hash(self,a,cat,code,shape=0):
        bank=self.bank(a,cat,shape)
        slots=tuple(range(4)) if cat==17 and shape==1 else CATEGORY_SLOTS[cat]
        return digest([repr(texture_identity(a.read_file(bank['base']+code*bank['stride']+s-bank['slots'][0]))).encode('utf-8') for s in slots])

    def choices(self,a,cat):
        return [(i,r) for i,r in enumerate(a.category(cat))]

    def install_text(self,changes):
        self.target.text.install(changes)
        self.target._allowed_cache={}

    def append_catalogue(self,cat,index,code,name):
        from koctool.model.edit_text_catalogue import EditTextCatalogue
        from koctool.model.part_additions import clone_record
        c=EditTextCatalogue(self.target);raw=clone_record(c,cat,index,code);template=raw
        # Preserve the source's palette controls and defaults where the record
        # layouts match. Links are remapped after the dependency graph exists.
        incoming=getattr(self,'incoming_row',None)
        if incoming is not None and self.source.game==self.target.game:
            size=32 if c.modern else 64;p=incoming['offset']
            raw=bytearray(self.source.text.data[p:p+size])
            if c.modern:
                struct.pack_into('<H',raw,4,code);struct.pack_into('<H',raw,26,0)
                if cat in range(6,15):struct.pack_into('<Hb',raw,10,0,-1);raw[13]=0
                if cat in (0,15):raw[7]=template[7]
                if cat==17:raw[10:12]=template[10:12]
            else:
                struct.pack_into('<I',raw,40,code)
                if cat in (0,15):struct.pack_into('<I',raw,36,code)
                struct.pack_into('<H',raw,50,0);struct.pack_into('<H',raw,54,0)
                if cat in range(6,15):struct.pack_into('<Hb',raw,56,0,-1);raw[59]&=~2
            mask_position=8 if c.modern else 52
            if not struct.unpack_from('<H',raw,mask_position)[0]:
                from koctool.model.part_availability import enabled_mask
                sc=EditTextCatalogue(self.source)
                si=next((i for i,r in enumerate(self.source.category(cat)) if r['offset']==incoming['offset']),0)
                struct.pack_into('<H',raw,mask_position,enabled_mask(sc,cat,si,0))
            raw=bytes(raw)
        if not c.modern and cat==15:
            raw=bytearray(raw)
            match=next((i for i,r in enumerate(self.target.category(0)) if r['source']==code),None)
            if match is None:raise ValueError('Append the matching head before its entrance record.')
            struct.pack_into('<I',raw,32,match);raw=bytes(raw)
        n=len(self.target.category(cat));changes,_,_=c.stage_many({},add_records=[(cat,raw,name)])
        self.install_text(changes);self.added.append((cat,n))
        if incoming is not None and self.source.game!=self.target.game:
            self.convert_catalogue_defaults(cat,n,incoming)
        return n

    def convert_catalogue_defaults(self,cat,index,incoming):
        """Only the new row receives source presets; reused rows stay unchanged."""
        from koctool.model.part_colour_transfer import part_defaults,head_palette_import,convert_colour,menu_colour,raw_colour
        from koctool.model.part_availability import suggested_mask
        from koctool.model.edit_mode import EditSelection
        from koctool.model.part_preview import preview_selection
        from koctool.model.edit_text_catalogue import EditTextCatalogue
        a=self.target;s=self.source;c=EditTextCatalogue(a)
        si=next(i for i,r in enumerate(s.category(cat)) if r['offset']==incoming['offset'])
        values={};mask=incoming['mask']&0xff
        if not mask:
            sc=EditTextCatalogue(s);mask=suggested_mask(sc,cat,si)&0xff
        if mask:
            from koctool.model.part_availability import refs
            mr,_=refs(c,cat,index);values[mr]=mask
        if cat in (0,15):
            ss=preview_selection(s,EditSelection(),cat,si);ts=preview_selection(a,EditSelection(),cat,index)
            # Head defaults need no rendered asset cards, only native row data.
            presets=part_defaults(a,{'state':ts},s,{'state':ss})
            presets.update(head_palette_import(a,ts,s,ss))
            values.update((r,v) for r,v in presets.items() if r.extra==cat and r.index==index and r.kind.startswith('part'))
        elif cat in (*range(6,15),17):
            for ch in (0,1):
                p=incoming['offset'];data=s.text.data
                raw=data[p+15+ch]|data[p+20+ch]<<8 if s.game=='koc2' else data[p+44+ch]
                valid=(raw&255)<26 and raw>>8<10 if s.game=='koc2' else raw<78
                value=raw_colour(a,convert_colour(s.palette_engine,a.palette_engine,menu_colour(s,raw,'fabric'))) if valid else 0xffff if c.modern else 0xff
                values[c.part_palette(cat,index,ch)]=value
        if values:
            changes,_,_=c.stage_many(values);self.install_text(changes)

    def stage_assets(self,payloads):
        a=self.target;changes=dict(a.replacements)
        for number,raw in payloads.items():
            old=changes.get(number-1)
            value=prepare_replacement(a.document,number-1,raw,'Compress','Whole wrestler import',a.game)
            changes[number-1]=replace(value,asset_data=raw,append_group=getattr(old,'append_group',1),
                creation=(raw,len(raw),0) if old and old.creation else (),filename=getattr(old,'filename',''))
        a.install(changes)

    def head(self,code,cat=0):
        key=('head',code)
        if key in self.mapped:return self.mapped[key]
        s,a=self.source,self.target;incoming=self.head_hash(s,code)
        if 'heads' not in self.hashes:
            table={}
            for c in head_sources(a):table.setdefault(self.head_hash(a,c),c)
            self.hashes['heads']=table
        value=self.hashes['heads'].get(incoming)
        source_row=next((r for r in s.category(cat) if r['source']==code),None)
        name=source_row['name'] if source_row else f'Head {code:04X}'
        if value is not None:
            self.record('Heads',code,name,'Reuse',value,'All twelve models and every texture picture match.')
        else:
            if source_row is None:raise ValueError(f'Head {code:04X} has no source catalogue record.')
            a,value,_,_,_=allocate_set(a,0,0);self.target=a
            first,tex=head_files(s,code);dest,dt=head_files(a,value);payloads={}
            for i in range(12):
                raw=s.read_file(first+i)
                payloads[dest+i]=convert_model_bytes(raw,a.game,position_scale=4096)[0] if parse_model(raw).format!=a.game else raw
            raw=s.read_file(tex);payloads[dt]=convert_texture_bytes(raw,a.game)[0] if parse_texture(raw).format!=a.game else raw
            self.stage_assets(payloads)
            for c in (0,15):
                self.incoming_row=next((r for r in s.category(c) if r['source']==code),source_row)
                self.append_catalogue(c,0,value,name)
            self.incoming_row=None
            self.hashes['heads'][incoming]=value
            self.record('Heads',code,name,'Add',value,'Append twelve fitted models and a private texture set.')
        # Asset banks can contain a usable but uncatalogued head. Reuse its
        # files and append only missing Match/Entrance menu records.
        for c in (0,15):
            if not any(r['source']==value for r in self.target.category(c)):
                self.incoming_row=next((r for r in s.category(c) if r['source']==code),source_row)
                if self.incoming_row is None:raise ValueError('The head has no source catalogue metadata.')
                self.append_catalogue(c,0,value,name);self.incoming_row=None
                self.record('Head catalogue',code,name,'Add',value,'Reuse the matching asset set; add the missing menu record.')
        self.mapped[key]=value
        return value

    def design(self,cat,code,shape=0):
        key=(cat,code,shape)
        if key in self.mapped:return self.mapped[key]
        if cat==17 and shape==0:return code
        if cat==17 and shape==2:
            # These four legacy gi designs select several independent body banks.
            if self.source.game==self.target.game and self.source.game=='koc1' and code in range(4):
                from koctool.model.edit_mode import KOC1_JUDOGI
                upper,elbow,lower,knee=KOC1_JUDOGI[code]
                for c,v in ((6,upper),(7,elbow),(8,elbow),(11,lower),(12,knee),(13,knee)):
                    if self.design(c,v)!=v:raise ValueError('This fixed judogi design requires a new native mapping.')
                self.mapped[key]=code;return code
            raise ValueError('The entrance judogi selector needs a verified cross-game mapping.')
        s,a=self.source,self.target;incoming=self.design_hash(s,cat,code,shape)
        hkey=(cat,shape)
        if hkey not in self.hashes:
            table={};bank=self.bank(a,cat,shape)
            for c in bank_sources(a,bank):
                try:table.setdefault(self.design_hash(a,cat,c,shape),c)
                except (ValueError,IndexError):continue
            self.hashes[hkey]=table
        value=self.hashes[hkey].get(incoming)
        rows=[(i,r) for i,r in self.choices(s,cat) if appearance_source(s.profile,cat,r)==code and
              (cat!=17 or outfit_shape_source(s.profile,r)==shape)]
        row=rows[0][1] if rows else None;name=row['name'] if row else f'{CATEGORY_NAMES[cat]} {code:04X}'
        if value is not None:
            self.record(CATEGORY_NAMES[cat],code,name,'Reuse',value,'Texture pixels, palette and format match.')
        else:
            if row is None:raise ValueError(f'{CATEGORY_NAMES[cat]} {code:04X} has no source catalogue record.')
            templates=[(i,r) for i,r in self.choices(a,cat) if cat!=17 or outfit_shape_source(a.profile,r)==shape]
            if not templates:raise ValueError(f'{CATEGORY_NAMES[cat]} has no compatible destination model shape.')
            index=templates[0][0];a,value,_,_,_=allocate_set(a,cat,index);self.target=a
            self.incoming_row=row
            n=self.append_catalogue(cat,index,value,name);self.incoming_row=None
            value=appearance_source(a.profile,cat,a.category(cat)[n]);self.new_rows[(cat,code,shape)]=n
            sb=self.bank(s,cat,shape);db=self.bank(a,cat,shape)
            slots=tuple(range(4)) if cat==17 and shape==1 else CATEGORY_SLOTS[cat]
            payloads={}
            for slot in slots:
                raw=s.read_file(sb['base']+code*sb['stride']+slot-sb['slots'][0])
                dest=db['base']+value*db['stride']+slot-db['slots'][0]
                payloads[dest]=convert_texture_bytes(raw,a.game)[0] if parse_texture(raw).format!=a.game else raw
            self.stage_assets(payloads);self.hashes[hkey][incoming]=value
            self.record(CATEGORY_NAMES[cat],code,name,'Add',value,'Append a private texture set; reuse fitted body models.')
        if not any(appearance_source(self.target.profile,cat,r)==value for r in self.target.category(cat)):
            if row is None:raise ValueError('The texture set has no source catalogue metadata.')
            templates=[(i,r) for i,r in self.choices(self.target,cat) if cat!=17 or outfit_shape_source(self.target.profile,r)==shape]
            self.incoming_row=row
            stored=value
            if self.target.game=='koc2' and cat==17:
                stored=value-156 if shape==1 else value
                if shape!=1 or stored>=1000:stored+=1000
            n=self.append_catalogue(cat,templates[0][0],stored,name);self.incoming_row=None
            self.new_rows[(cat,code,shape)]=n
            self.record('Part catalogue',code,name,'Add',value,'Reuse the matching textures; add the missing menu record.')
        self.mapped[key]=value
        return value

    def finish_links(self):
        """Restore links on appended garments after all destination IDs exist."""
        from koctool.model.edit_text_catalogue import EditTextCatalogue
        from koctool.model.part_details import ref,link_target
        processed=set();values={}
        while True:
            pending=[(key,index) for key,index in self.new_rows.items() if key not in processed]
            if not pending:break
            for (cat,code,shape),index in pending:
                processed.add((cat,code,shape))
                if cat not in range(6,15):continue
                source=next(r for r in self.source.category(cat) if appearance_source(self.source.profile,cat,r)==code)
                linked=link_target(source['link_category'])
                if linked is None:continue
                row=self.source.category(linked)[source['link_index']]
                value=self.design(linked,appearance_source(self.source.profile,linked,row))
                choices=[(i,r) for i,r in enumerate(self.target.category(linked)) if appearance_source(self.target.profile,linked,r)==value]
                if not choices:raise ValueError('An imported garment has no destination linked part.')
                target_index=min(choices,key=lambda pair:(pair[1]['name']!=row['name'],pair[0]))[0]
                c=EditTextCatalogue(self.target)
                values[ref(c,cat,index,'link_category')]=source['link_category']
                values[ref(c,cat,index,'link_index')]=target_index
        if values:
            c=EditTextCatalogue(self.target);changes,_,_=c.stage_many(values);self.install_text(changes)
        # Reset on a new part restores its imported links, not the unlinked
        # temporary record used while the dependency graph was assembled.
        if self.added:
            text=self.target.text;changes=dict(text.replacements);index=text.number-1
            r=changes[index];ours=set(self.added);size=32 if self.target.game=='koc2' else 64
            def baseline(item):
                cat,i,raw,name=item
                if (cat,i) in ours:
                    p=self.target.category(cat)[i]['offset'];raw=text.data[p:p+size].hex()
                return cat,i,raw,name
            changes[index]=replace(r,added_parts=tuple(baseline(item) for item in r.added_parts))
            self.install_text(changes)

    def body(self,state):
        # Same-family matching verifies the actual selected match and entrance
        # models and slot maps. It does not infer a match from body IDs alone.
        from koctool.model.edit_mode import model_id
        s,a=self.source,self.target
        for active,label in ((4,'Match body'),(17,'Entrance body')):
            selection=copy.deepcopy(state);selection.active=active
            sn=model_id(s.profile,selection);dn=model_id(a.profile,selection)
            if s.read_file(sn)!=a.read_file(dn) or s.read_file(sn+1)!=a.read_file(dn+1):
                raise ValueError(f'{label} requires model conversion or a different fitted-model mapping.')
            self.record('Models',sn,label,'Reuse',dn,'Native geometry and body-part slot map match.')

    def belt(self,code):
        if not code:return 0
        key=('belt',code)
        if key in self.mapped:return self.mapped[key]
        from koctool.model.expanded_belts import source_ids,texture_number,MODEL_TABLE
        s,a=self.source,self.target
        shape=s.executable[MODEL_TABLE+code-1]
        # Keep the destination fitted models. Check every fit before reusing
        # the model shape for a private belt texture.
        if any(s.read_file(0x3B14+65*shape+fit)!=a.read_file(0x3B14+65*shape+fit) for fit in range(65)):
            raise ValueError('The belt uses different fitted models.')
        tex=s.read_file(texture_number(s,code));signature=texture_identity(tex)
        value=next((i for i in source_ids(a) if i and a.executable[MODEL_TABLE+i-1]==shape and texture_identity(a.read_file(texture_number(a,i)))==signature),None)
        row=next((r for r in s.category(19) if r['source']==code),None)
        name=row['name'] if row else f'Belt {code:04X}'
        template=next((i for i,r in enumerate(a.category(19)) if r['source'] and a.executable[MODEL_TABLE+r['source']-1]==shape),None)
        if template is None:raise ValueError('The destination has no compatible belt model family.')
        if value is None:
            a,value,_,_,_=allocate_set(a,19,template);self.target=a
            self.stage_assets({texture_number(a,value):tex})
            self.record('Belts',code,name,'Add',value,'Append a private texture; all 65 fitted destination models match.')
        else:self.record('Belts',code,name,'Reuse',value,'Texture pictures and all fitted models match.')
        if not any(r['source']==value for r in a.category(19)):
            self.incoming_row=row;self.append_catalogue(19,template,value,name);self.incoming_row=None
        self.mapped[key]=value
        return value

    def state(self,state):
        result=copy.deepcopy(state);self.body(state)
        result.head=self.head(state.head);result.entrance_head=self.head(state.entrance_head,15)
        for cat,code in state.sources.items():
            if cat in CATEGORY_SLOTS:result.sources[cat]=self.design(cat,code,state.outfit_shape if cat==17 else 0)
        # These fields are saved colour values, not catalogue colour IDs.
        from koctool.model.part_colour_transfer import convert_colour
        result.palettes={k:convert_colour(self.source.palette_engine,self.target.palette_engine,v,k if k in ('skin','hair','eyes') else 'fabric') for k,v in state.palettes.items()}
        if self.source.game==self.target.game=='koc2':result.belt=self.belt(state.belt)
        result.choices={}
        for cat,code in ((0,result.head),(15,result.entrance_head),*result.sources.items()):
            rows=self.target.category(cat)
            result.choices[cat]=next((i for i,r in enumerate(rows) if appearance_source(self.target.profile,cat,r)==code),0)
        for cat in (1,2,3,4,16):
            old=state.choices.get(cat)
            if old is not None:
                incoming=self.source.category(cat)[old]
                match=next((i for i,r in enumerate(self.target.category(cat)) if r['source']==incoming['source']),None)
                if match is None:raise ValueError(f'{CATEGORY_NAMES.get(cat,cat)} needs a cross-game selector mapping.')
                result.choices[cat]=match
        return result
