"""Game palette operations. All tables are read from the loaded executable.

II: 0x10E148 dispatch, 0x108DC8 HSV builder, 0x109930 part range selection.
Red: 0x1225C8 dispatch, 0x1188C8 range selection, 0x118878 fabric lookup.
Palette offsets below address the stored CLUT, before the GS index permutation.
"""
import struct
from collections import OrderedDict
from koctool.model.edit_catalog import CATEGORY_SLOTS

II_TABLES = {'skin':(0x2A7648,12), 'fabric':(0x2A7DC8,26), 'hair':(0x2A8E08,9)}
LEGACY = {
    'SLPM_651.76':dict(skin=0x16ABA0,base=0x16BA50,hair=0x16D7D8,eyes=0x16D848,
        blood=0x16D868,fabric=0x16D888,order=0x2037F8),
    'SLPM_652.06':dict(skin=0x17E3A0,base=0x17F438,hair=0x1811C0,eyes=0x181230,
        blood=0x181250,fabric=0x181270,order=0x225DF8),
}
SLOT_CATEGORY={slot:cat for cat,slots in CATEGORY_SLOTS.items() for slot in slots}


def rgb_hsv(r,g,b):
    hi,lo=max(r,g,b),min(r,g,b);d=hi-lo
    s=d*255//hi if hi else 0
    if not s:return 0,0,hi
    ar,ag,ab=(hi-c*60//d for c in (r,g,b))
    h=ab-ag if hi==r else ar-ab+120 if hi==g else ag-ar+240
    return h%360,s,hi


def hsv_rgb(h,s,v):
    h%=360;s=max(0,min(255,s));v=max(0,min(255,v))
    if not s:return v,v,v
    sector=h//60;f=h*6%360
    p=v*(255-s)//255;q=v*(255-s*f//360)//255;t=v*(255-s*(360-f)//360)//255
    return ((v,t,p),(q,v,p),(p,v,t),(p,q,v),(t,p,v),(v,p,q))[sector]


def hsv_ramp(raw,delta):
    out=bytearray()
    for r,g,b,a in struct.iter_unpack('4B',raw):
        h,s,v=rgb_hsv(r,g,b)
        out.extend((*hsv_rgb(h+delta[0],s+delta[1],v+delta[2]),a))
    return bytes(out)


def recoloured_entries(data,picture,written):
    """{pixel index: (r, g, b, a)} of the CLUT positions ``written`` (recolour's: the entries the game overwrites
    with a part's colour ramps) as the recoloured ``data`` shows them, alpha 0-255 as an exported PNG has it. An
    imported picture keeps these entries for those colours (image_conversion), so the game's recolouring stays."""
    if not written:return {}
    from koctool.codecs.koc_assets import parse_texture
    palette=parse_texture(data).pictures[picture].palette
    shown={}
    for position in written:
        r,g,b,a=palette[position*4:position*4+4]
        # (the GS permutation swaps CLUT bits 3 and 4: stored position ↔ pixel index)
        shown[(position&~24)|((position&8)<<1)|((position&16)>>1)]=(r,g,b,min(255,a*2))
    return shown


class PaletteEngine:
    def __init__(self,profile,executable):
        self.profile,self.exe=profile,executable
        self.modern=profile=='SLPM_656.02'
        self.cache=OrderedDict()

    def dimensions(self,kind):
        if self.modern:return {'skin':(12,10),'hair':(9,10),'eyes':(7,1),'fabric':(26,10)}[kind]
        # Green extends Red's fifteen skin transforms to thirty-six. Nogueira's
        # stored appearances use transform 15, the first added colour.
        return {'skin':(12 if self.profile=='SLPM_652.06' else 5,3),'hair':(9,3),'eyes':(7,1),'fabric':(26,3)}[kind]

    def picture_controls(self, picture, state, slot):
        """Controls for the CLUT ranges used by this picture's native apply path."""
        if picture.bits_per_pixel != 8:
            return ()
        head = state.active in (0, 5, 15)
        entrance = state.active in (15, 16, 17)
        flags = state.head_flags[int(entrance)]
        kind = picture.picture_format
        controls = []
        if not (head and entrance) and (slot is not None and slot < 16 or head and kind not in (2, 5)):
            controls.append(('skin', 'skin', 'Skin'))
        if head:
            if kind == 2:
                return (('eyes', 'eyes', 'Eyes'),)
            special = flags & (4 if self.modern else 0x200)
            fabric = flags & 2 if self.modern else not flags & 0x300
            if not special:
                controls.append(('hair', 'hair', 'Hair'))
            if fabric and (self.modern or kind != 5 or not flags & 0x400):
                prefix = 15 if entrance else 0
                controls.extend((f'{prefix}.{i}', 'fabric', f'Colour {i+1}') for i in range(2))
            if self.modern and kind == 5 and flags & 1:
                controls.extend((f'mask{int(entrance)}.{i}', 'fabric', label)
                    for i,label in enumerate(('Glasses lenses','Glasses frame')))
        elif slot is not None:
            cat = self.picture_category(state, slot)
            from koctool.model.edit_palette_links import part_colour_channels
            channels = part_colour_channels(self.profile,state,cat)
            controls.extend((f'{cat}.{i}', 'fabric', f'Colour {i+1}') for i in range(2) if channels[i]>=0)
        return tuple(controls)

    @staticmethod
    def picture_category(state, slot):
        cat = SLOT_CATEGORY.get(slot)
        if state.active in (15,16,17) and state.outfit_shape in (1,2) and cat in ((6,) if state.outfit_shape==1 else (6,7,8,11,12,13)):
            return 17
        return cat

    def legacy_value(self,kind,index):
        if kind=='eyes':return index
        if kind=='fabric':
            order=list(self.exe[LEGACY[self.profile]['order']:LEGACY[self.profile]['order']+78])
            index=order.index(index)
        return index//3 | (index%3)<<8

    def delta(self,kind,value):
        colour,shade=value&255,value>>8
        n,m=self.dimensions(kind)
        if not (0<=colour<n and 0<=shade<m):raise ValueError(f'Invalid {kind} palette selection.')
        pos=II_TABLES[kind][0]+16*(colour*10+shade)
        return struct.unpack_from('<4i',self.exe,pos)

    def ramp(self,kind,value,*,alternate=None):
        """Return the palette the game applies, including II's hair base selection."""
        colour,shade=value&255,value>>8;n,m=self.dimensions(kind)
        if not (colour<n and shade<m):raise ValueError(f'Invalid {kind} palette selection.')
        if self.modern:
            if kind in ('eyes','blood'):
                table=0x22BB18 if kind=='eyes' else 0x22BB38
                pos=struct.unpack_from('<I',self.exe,table+4*colour)[0]-0xFF000
                return self.exe[pos:pos+256]
            delta=self.delta(kind,value)
            if alternate is None:
                # II uses its light hair base except for black and dark brown.
                # Match imports against this same applied ramp, not an HSV
                # adjustment of the dark base for every hair colour.
                alternate=kind=='hair' and delta[:2] not in ((0,0),(30,130))
            base,size={'skin':(0x22A998,512),'hair':(0x22AC18 if alternate else 0x22AB98,128),'fabric':(0x22AC98,128)}[kind]
            return hsv_ramp(self.exe[base:base+size],delta)
        tables=LEGACY[self.profile]
        index=colour*3+shade
        if kind=='skin':
            bias,contrast,rr,gg,bb=struct.unpack_from('<ifiii',self.exe,tables['skin']+20*index)
            out=bytearray()
            for r,g,b,a in struct.iter_unpack('4B',self.exe[tables['base']:tables['base']+512]):
                cr,cg,cb=int(r*rr/100),int(g*gg/100),int(b*bb/100)
                values=(r+bias+cr-cg-cb,g+bias+cg-cr-cb,b+bias+cb-cr-cg)
                out.extend((*[max(0,min(255,round(v+contrast*(v-64)))) for v in values],a))
            return bytes(out)
        if kind=='fabric':
            index=self.exe[tables['order']+index]
            index+=1 if index%3==1 else -1 if index%3==2 else 0
            pos=tables['fabric']+index*128;size=128
        else:
            pos=struct.unpack_from('<I',self.exe,tables[kind]+4*(colour if kind=='eyes' else index))[0]-0xFF000
            size=256 if kind=='eyes' else 128
        return self.exe[pos:pos+size]

    def recolour(self,data,picture,state,slot,*,preview_glasses=False,attachment_ranges=None,written=None,owners=None,
                 painted_hair=()):
        """Return a temporary file copy with only the allocated CLUT bytes changed; ``written`` (a set): the CLUT
        positions changed added to it."""
        from koctool.codecs.koc_assets import parse_texture
        parsed=parse_texture(data);p=parsed.pictures[picture]
        if p.bits_per_pixel!=8:return data
        pos=128 if parsed.format=='koc2' else 0
        for q in parsed.pictures[:picture]:
            pos += (128 + len(q.image) + (128 if q.bits_per_pixel == 4 else len(q.palette))
                    if parsed.format == 'koc2' else 16 + len(q.palette) + len(q.image))
        pos+=128+len(p.image) if parsed.format=='koc2' else 16
        palette=bytearray(p.palette)
        head=state.active in (0,5,15);entrance=state.active in (15,16,17)
        flags=state.head_flags[int(entrance)]
        from koctool.model.edit_palette_links import fixed_palette_values
        values=state.palettes | fixed_palette_values(self.profile,state)
        def write(start,raw,alpha=False,owner=None):
            if owners is not None:
                owners.update((i, owner) for i in range(start,start+len(raw)//4))
            if written is not None:written.update(range(start,start+len(raw)//4))
            for i in range(len(raw)//4):
                j=(start+i)*4
                palette[j:j+(4 if alpha else 3)]=raw[i*4:i*4+(4 if alpha else 3)]
        def ramp(key,kind):return self.ramp(kind,values[key])
        if attachment_ranges is not None:
            # Supplemental hand meshes use fabric at CLUT 0/32 or 96,
            # without the skin ramp used by the wrist texture.
            cat=self.picture_category(state,slot)
            for channel,start in attachment_ranges:
                key=f'{cat}.{channel}'
                if key in values:write(start,ramp(key,'fabric'),alpha=not self.modern,owner=key)
            output=bytearray(data);output[pos:pos+1024]=palette
            return bytes(output)
        if 'skin' in values and (slot is not None and slot<16 or head and p.picture_format not in (2,5)):
            write(0,ramp('skin','skin'),alpha=not self.modern,owner='skin')
            special=(flags&4) if self.modern else (flags&0x200)
            if head and special:
                if self.modern:
                    delta=list(self.delta('skin',values['skin']))
                    if delta[2]>=-24:delta[2]=int(delta[2]/4)
                    write(128,hsv_ramp(p.palette[512:768],delta))
                # Legacy special head skin is handled using the same game
                # transform as the base skin, applied to its source palette.
                else:
                    t=LEGACY[self.profile];v=values['skin'];i=(v&255)*3+(v>>8)
                    bias,c,rr,gg,bb=struct.unpack_from('<ifiii',self.exe,t['skin']+20*i)
                    raw=bytearray()
                    for r,g,b,a in struct.iter_unpack('4B',p.palette[512:768]):
                        cr,cg,cb=int(r*rr/100),int(g*gg/100),int(b*bb/100)
                        raw.extend((*[max(0,min(255,round(z+c*(z-64)))) for z in (r+bias+cr-cg-cb,g+bias+cg-cr-cb,b+bias+cb-cr-cg)],a))
                    write(128,raw,True)
        if head:
            if p.picture_format==2:
                if 'eyes' in values:write(0,ramp('eyes','eyes'),alpha=not self.modern,owner='eyes')
            else:
                special=(flags&4) if self.modern else (flags&0x200)
                fabric=(flags&2) if self.modern else not(flags&0x100 or flags&0x200)
                if 'hair' in values and not special:
                    start=192 if fabric and p.picture_format!=5 else 128
                    write(start,self.ramp('hair',values['hair']),owner='hair')
                if fabric and (self.modern or p.picture_format!=5 or not flags&0x400):
                    prefix='15' if entrance else '0'
                    for i in range(2):
                        key=f'{prefix}.{i}'
                        if key in values:write((0 if p.picture_format==5 else 128)+32*i,ramp(key,'fabric'),alpha=not self.modern,owner=key)
                if self.modern and p.picture_format==5:
                    # II category 5 writes appearance +0x10 (EE 0x15A998).
                    # Its palette path hides the accessory when this is off.
                    # Editor layers control visibility independently, so keep
                    # the lenses, frame and accessory details in the preview atlas.
                    enabled=state.mask_enabled[int(entrance)] or preview_glasses
                    if flags&16:
                        raw=self.ramp('fabric',0x501)
                        raw=bytes(v if j%4!=3 else (128 if enabled else 0) for j,v in enumerate(raw))
                        write(160,raw,True)
                    if flags&1:
                        for i in range(2):
                            key=f'mask{int(entrance)}.{i}'
                            if key in values:
                                raw=ramp(key,'fabric')
                                alpha=(self.exe[0x2A93A8+state.mask_alpha[int(entrance)]] if i==0 else 128) if enabled else 0
                                raw=bytes(v if j%4!=3 else alpha for j,v in enumerate(raw))
                                write(224 if i==0 else 192,raw if i==0 else raw[:124],True,owner=key)
            hair = values.get('hair')
            if painted_hair and hair is not None and 0 <= hair >> 8 < 10 and (hair & 255) < 9:
                from koctool.model.painted_hair import hair_ramp
                shades = hair_ramp(self, hair)
                for position, level in painted_hair:
                    start = 4 * position
                    palette[start:start+3] = shades[level].tobytes()
                    if written is not None:
                        written.add(position)
        elif slot is not None:
            cat=self.picture_category(state,slot)
            for i in range(2):
                key=f'{cat}.{i}'
                if key in values:write(128+32*i,ramp(key,'fabric'),alpha=not self.modern,owner=key)
        output=bytearray(data);output[pos:pos+1024]=palette
        return bytes(output)

    def pictures(self,assets,refs,pictures,state,*,attachment_ranges=None):
        from koctool.archive.catalog import classify
        from koctool.codecs.koc_assets import parse_texture
        from koctool.viewers.ArchivePreview import preview_payload, decode_pictures
        import copy
        from koctool.model.edit_palette_links import fixed_palette_values
        fixed=fixed_palette_values(self.profile,state)
        if fixed:
            state=copy.copy(state);state.palettes=state.palettes | fixed
        output=[]
        payload=assets.context.payload if assets is not None else lambda e:preview_payload(e.data,e.block_size,e.uncomp_size,bool(e.comp_flag))
        for ref,p in zip(refs,pictures):
            e=ref.entry
            # TextureSourceIndex already decoded the native pixels. Reuse them
            # when no palette is selected, including across unrelated choices.
            if not state.palettes and 'palette_picture' in p[3]:
                controls=self.picture_controls(p[3]['palette_picture'],state,ref.slot)
                output.append((*p[:3],dict(p[3],palette_controls=controls)))
                continue
            head=state.active in (0,5,15)
            entrance=int(state.active in (15,16,17))
            cat=self.picture_category(state,ref.slot) if not head and ref.slot is not None else None
            channels=(('skin','hair','eyes',f'{15 if entrance else 0}.0',f'{15 if entrance else 0}.1',
                       f'mask{entrance}.0',f'mask{entrance}.1') if head else ('skin',f'{cat}.0',f'{cat}.1'))
            palette_values=tuple((k,state.palettes[k]) for k in channels if k in state.palettes)
            key=(id(e),ref.index,ref.slot,head,cat,
                 (state.head_flags[entrance],state.mask_enabled[entrance],state.mask_alpha[entrance]) if head else None,
                 bool(state.palettes),palette_values,attachment_ranges)
            native=p[3].get('palette_picture')
            if native is None:
                raw=payload(e)
                native=parse_texture(raw).pictures[ref.index]
            if key not in self.cache:
                raw=payload(e);written=set()
                if state.palettes:
                    painted = ()
                    if head and self.modern and assets is not None and 'hair' in state.palettes:
                        from koctool.model.painted_hair import recover
                        mapping = recover(assets, e.index, state.head_flags[entrance])
                        painted = next((pairs for n, _, pairs in mapping if n == ref.index), ())
                    raw=self.recolour(raw,ref.index,state,ref.slot,preview_glasses=True,attachment_ranges=attachment_ranges,
                                      written=written,painted_hair=painted)
                decoded=decode_pictures(raw,classify(raw))[ref.index]
                self.cache[key]=(decoded['pil_image'],dict(palette=decoded.get('palette') or [],
                                 recoloured=recoloured_entries(raw,ref.index,written)))
                while len(self.cache)>96:self.cache.popitem(last=False)
            self.cache.move_to_end(key)
            image, metadata = self.cache[key]
            output.append((p[0],image,p[2],dict(p[3],**metadata,
                palette_controls=self.picture_controls(native,state,ref.slot))))
        return output
