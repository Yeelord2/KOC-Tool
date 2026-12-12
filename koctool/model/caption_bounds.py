"""Fit caption pixels to the small background bars actually drawn behind them."""
import math
from types import SimpleNamespace


def intersect(a,b):
    result=(max(a[0],b[0]),max(a[1],b[1]),min(a[2],b[2]),min(a[3],b[3]))
    return result if result[2]>result[0] and result[3]>result[1] else None


def bar_area(part,crop,parts):
    """An inset bar in crop texels, or None when no unambiguous row backdrop is known.

    Limit candidates to same-row, similarly tall pictures starting near the
    caption. Portraits, full-screen artwork and decorative side panels cannot
    qualify. Text sprites are often 256 wide over a much shorter 208px bar.
    """
    if part.uv is None:return None
    x,y,right,bottom=part.screen
    w,h=right-x,bottom-y
    if w<=0 or h<=0:return None
    candidates=[]
    for p in parts:
        if p.kind!='picture' or p.texture is None or p.uv is None:continue
        a,b,c,d=p.screen;pw,ph=c-a,d-b
        if not (0.45*h<=ph<=1.5*h and 0.4*w<=pw<=1.6*w):continue
        if abs(a-x)>max(12,0.16*w):continue
        if min(bottom,d)-max(y,b)<0.8*min(h,ph):continue
        if abs((b+d-y-bottom)/2)>0.35*h:continue
        if min(right,c)-max(x,a)<0.4*w:continue
        candidates.append((abs(b-y)+abs(a-x),pw,(a,b,c,d)))
    if not candidates:return None
    _,_,bar=min(candidates)
    u,v,u1,v1=part.uv
    sx,sy=(u1-u)/w,(v1-v)/h
    # The lettering renderer grows a dark outline around the white ink.
    left=max(0,math.ceil(u+(bar[0]+2-x)*sx-crop.box[0]))
    top=max(0,math.ceil(v+(bar[1]+1-y)*sy-crop.box[1]))
    right=min(crop.size[0],math.floor(u+(bar[2]-2-x)*sx-crop.box[0]))
    bottom=min(crop.size[1],math.floor(v+(bar[3]-1-y)*sy-crop.box[1]))
    return (left,top,right,bottom) if right>left and bottom>top else None


def fit_picture(picture,area):
    """Fit only visible caption pixels; keep a caption already inside its bar unchanged."""
    import numpy as np
    from PIL import Image
    image=picture.convert('RGBA')
    alpha=np.asarray(image)[...,3]
    ys,xs=np.nonzero(alpha>8)
    if not len(xs) or len(xs)>0.8*alpha.size:return None
    box=(int(xs.min()),int(ys.min()),int(xs.max())+1,int(ys.max())+1)
    left,top,right,bottom=area
    if left<=box[0] and top<=box[1] and box[2]<=right and box[3]<=bottom:return None
    ink=image.crop(box)
    size=(min(ink.width,right-left),min(ink.height,bottom-top))
    if size[0]<=0 or size[1]<=0:return None
    if size!=ink.size:ink=ink.resize(size,Image.Resampling.LANCZOS)
    out=Image.new('RGBA',image.size,(0,0,0,0))
    out.paste(ink,(max(left,min(box[0],right-size[0])),max(top,min(box[1],bottom-size[1]))))
    return out


def project_pictures(text,serial,progress=None):
    """Proposals for modified image captions with a known backing bar.

    Shared caption textures use the intersection of their known screen areas.
    No OCR, name conversion, native font changes or layout rewriting is needed.
    """
    from koctool.model import game_screens,caption_mapping
    groups=game_screens.caption_groups(serial)
    areas={};labels={};blocked=set()
    for screen in game_screens.screens(serial):
        parts=screen.parts
        for p in parts:
            if p.kind!='text' or p.caption is None or p.texture is None:continue
            group,slot=p.caption
            if group not in groups or slot>=len(groups[group][1]):continue
            entry=p.texture[1]
            if entry not in text.replacements:continue
            box=groups[group][1][slot]
            crop=SimpleNamespace(group=group,slot=slot,box=box,size=(box[2]-box[0],box[3]-box[1]))
            known=caption_mapping.screen_of(group,slot)
            area=(caption_mapping.area(crop,caption_mapping.read(text.executable,known,slot))
                  if known else bar_area(p,crop,parts))
            if area is None:continue
            key=(entry,box)
            if key in blocked:continue
            if key in areas:
                area=intersect(areas[key],area)
                if area is None:
                    areas.pop(key);blocked.add(key)
                    continue
            areas[key]=area;labels[key]=(screen.title,p.text)
    sheets={};originals={};pictures={};report=[]
    for i,((entry,box),area) in enumerate(areas.items()):
        if progress:progress('Checking caption boxes…',int(i*100/max(1,len(areas))))
        if entry not in sheets:
            from koctool.archive.file_types import decoded_entry
            sheets[entry]=game_screens.picture_of(text.read(entry+1))
            try:originals[entry]=game_screens.picture_of(decoded_entry(text.original_document,entry))
            except (ValueError,IndexError):originals[entry]=None
        sheet=sheets[entry]
        if sheet is None:continue
        picture=sheet.crop(box)
        original=originals[entry]
        if original is not None and picture.tobytes()==original.crop(box).tobytes():continue
        fitted=fit_picture(picture,area)
        if fitted is not None:
            pictures[entry,box]=fitted
            report.append((entry,box,area,*labels[entry,box]))
    return pictures,report


def preserve_readings(before,after,serial,report):
    """Keep known caption words when only their pixels have been resized."""
    import hashlib,json
    from koctool.model import game_captions
    spec=game_captions._set(serial)
    changed={row[0] for row in report}
    for texture,copies in spec.copies.items():
        if not changed.intersection(copies):continue
        # The cache keys are the decoded texture payloads, as in _payloads.
        entry=next(i for i in copies if i in changed)
        old=hashlib.sha1(before.read(entry+1)).hexdigest()
        new=hashlib.sha1(after.read(entry+1)).hexdigest()
        if old==new:continue
        try:
            source=game_captions._cache_file(texture,old)
            target=game_captions._cache_file(texture,new)
            if source.exists():
                target.parent.mkdir(parents=True,exist_ok=True)
                target.write_bytes(source.read_bytes())
            source=game_captions._areas_file(texture,old)
            stored=json.loads(source.read_text(encoding='utf-8')) if source.exists() else {}
            for number,box,area,*_ in report:
                if number not in copies:continue
                for group,(key,boxes,_,_) in spec.groups.items():
                    if key==texture and box in boxes:
                        stored[f'{group}/{boxes.index(box)}']=list(area)
            if stored:
                target=game_captions._areas_file(texture,new)
                target.parent.mkdir(parents=True,exist_ok=True)
                target.write_text(json.dumps(stored),encoding='utf-8')
        except (OSError,ValueError):
            pass  # Reading caches are optional; the project assets remain authoritative.
