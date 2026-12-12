"""Native skeletal animation exchange with FBX, glTF/GLB and BVH."""
import json,struct,subprocess,tempfile
from pathlib import Path
import numpy as np
from koctool.codecs.motion import parse_motion,rotation_tracks
from koctool.codecs.LZSS import compress_bytes

FORMATS=(('FBX animation','*.fbx'),('glTF binary animation','*.glb'),('BVH animation','*.bvh'),('Native animation','*.mvs'))


def bridge(request):
    from koctool.model.model_exchange import find_blender
    proc=subprocess.run([find_blender(),'--background','--factory-startup','--disable-autoexec','--python',str(Path(__file__).with_name('blender_animation_bridge.py'))],input=json.dumps(request,allow_nan=False),capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=240,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    marker='KOCTOOL_RESULT '
    if marker not in proc.stdout:raise ValueError('Animation conversion failed: '+(proc.stderr or proc.stdout)[-1600:])
    result=json.loads(proc.stdout.rsplit(marker,1)[1].splitlines()[0])
    if 'error' in result:raise ValueError(result['error'])
    if proc.returncode:raise ValueError('Animation converter exited unsuccessfully.')
    return result['result']


def rig(scene):
    components=scene['animation_components'];body=components['Body'];head=components['Head']
    bones=[]
    for label,binding in (('Body',body),('Head',head)):
        for i,parent in enumerate(binding['parents']):
            offset=binding['local'][i].copy()
            if label=='Body' and i==1:offset[0]=offset[2]=0
            if label=='Head' and parent<0:
                from koctool.model.move_pose import AXES
                offset+=head['shift']@AXES-body['world'][12]
            bones.append(dict(name=f'{label}_{i:02d}',parent=f'{label}_{parent:02d}' if parent>=0 else 'Body_12' if label=='Head' else None,offset=offset.tolist(),angles=binding['angles'][i].tolist(),track=i-1+(38 if label=='Head' else 0) if 1<=i<=(15 if label=='Head' else 38) else None))
    return bones


def export_animation(path,clip,scene):
    path=Path(path)
    if path.suffix.lower()=='.mvs':path.write_bytes(clip.raw);return
    if path.suffix.lower() not in ('.fbx','.glb','.bvh'):raise ValueError('Choose FBX, GLB, BVH or MVS for export.')
    m=clip.motion();tracks=rotation_tracks(m,legacy=clip.legacy)
    if len(tracks)!=53:raise ValueError('External export currently requires a wrestler skeleton (53 tracks).')
    samples=[dict(root=m.at(f).tolist(),angles=[t.at(f).tolist() for t in tracks]) for f in range(m.last_frame+1)]
    # The bridge writes to an owned temporary directory. Only a successful file is published.
    with tempfile.TemporaryDirectory(prefix='koc-animation-') as folder:
        output=Path(folder)/('animation'+path.suffix.lower())
        bridge(dict(operation='export',path=str(output),rig=rig(scene),frames=samples))
        if not output.is_file():raise ValueError('Animation converter did not create a file.')
        payload=output.read_bytes()
    path.write_bytes(payload)


def _keys(values,tolerance,angular=False):
    values=np.asarray(values,dtype=float)
    if angular:values=np.unwrap(values,axis=0)
    keep={0,len(values)-1};pending=[(0,len(values)-1)]
    while pending:
        a,b=pending.pop()
        if b<=a+1:continue
        t=np.arange(1,b-a)/(b-a);expected=values[a]+t[:,None]*(values[b]-values[a])
        errors=np.max(np.abs(values[a+1:b]-expected),axis=1);i=int(errors.argmax())
        if errors[i]>tolerance:
            mid=a+1+i;keep.add(mid);pending.extend(((a,mid),(mid,b)))
    return sorted(keep)


def encode_samples(samples,template,*,target_capacity=None):
    roots=np.asarray(samples['roots'],dtype=float);angles=np.asarray(samples['angles'],dtype=float)
    last=len(roots)-1;legacy=template.legacy
    if roots.shape!=(last+1,3) or angles.shape!=(last+1,53,3) or not 1<=last<=4095:raise ValueError('Animation needs 2–4096 frames and 53 KOC skeletal tracks at 60 fps.')
    if not np.isfinite(roots).all() or not np.isfinite(angles).all():raise ValueError('Animation contains invalid transforms.')
    root_keys=_keys(roots,.0005);limit=65535 if legacy else 255
    if len(root_keys)>limit:raise ValueError('Root motion exceeds the native key limit.')
    output=bytearray(struct.pack('<5I',last,0,0,0,len(root_keys)))
    for f in root_keys:output.extend(struct.pack('<I3f',f,*roots[f]))
    quantum=3.141592502593994/180/5.6888885498046875
    for track in range(53):
        keys=_keys(angles[:,track],quantum*.65,True)
        if len(keys)>limit:raise ValueError(f'Track {track} exceeds the native key limit. Simplify the animation.')
        output.extend(struct.pack('<I',len(keys)|(0x10000 if track==52 else 0)))
        for start in range(0,len(keys),2):
            lows=bytearray(8);high=0
            for half,f in enumerate(keys[start:start+2]):
                a=(angles[f,track]+np.pi)%(2*np.pi)-np.pi
                q=[round(abs(float(v))/quantum)|(0x800 if v<0 else 0) for v in a]
                packed=(f,*q)
                for n,value in enumerate(packed):lows[half*4+n]=value&255;high|=(value>>8)<<(half*16+4*n)
            output.extend(lows);output.extend(struct.pack('<I',high))
    old=template.motion();footer=old.decoded[old.secondary_offset:] if old.secondary_offset else b''
    if footer:
        struct.pack_into('<2I',output,4,old.footer_count,len(output))
        for frame,event in struct.iter_unpack('<HH',footer):
            kind=0 if legacy else frame&0xf000;time=frame if legacy else frame&0xfff
            output.extend(struct.pack('<HH',kind|round(time*last/old.last_frame),event))
    capacity=(0x4000 if legacy else 0x10000) if target_capacity is None else target_capacity
    if capacity not in (0x4000,0x10000) or len(output)>capacity:raise ValueError('Animation exceeds the game playback buffer. Shorten or simplify it.')
    raw=compress_bytes(bytes(output),0);checked=parse_motion(raw,legacy=legacy);rotation_tracks(checked,legacy=legacy)
    return raw


def mvs_family(raw,target_legacy):
    """Which game family a raw .mvs clip belongs to.

    Exported .mvs files are the clip bytes only. Returns True (Red/Green),
    False (KOC2), or None when the clip is family-neutral: it parses in both
    families with identical keys and has no event with a nonzero kind, so its
    bytes mean the same in both. Raises when neither family parses or the
    encoding is ambiguous.
    """
    parsed={};errors={}
    for legacy in (False,True):
        try:
            motion=parse_motion(raw,legacy=legacy);parsed[legacy]=(motion,rotation_tracks(motion,legacy=legacy))
        except (ValueError,struct.error) as exc:errors[legacy]=exc
    if not parsed:raise errors[bool(target_legacy)]
    if len(parsed)==1:return next(iter(parsed))
    (modern,modern_tracks),(legacy,legacy_tracks)=parsed[False],parsed[True]
    events=[]
    if modern.secondary_offset and modern.footer_count:
        events=list(struct.iter_unpack('<HH',modern.decoded[modern.secondary_offset:modern.secondary_offset+4*modern.footer_count]))
    # KOC2 puts each event's kind in the frame's high nibble (its payload may
    # use all 16 bits, e.g. contact masks); Red/Green frames are plain 12-bit
    # times (sometimes just past the clip end) and the kind sits in the
    # payload's high nibble. Events whose kind is 0 in both places read the
    # same in either family. Unmapped kinds are rejected later by
    # convert_motion if the family must change.
    if any(frame>>12 for frame,_ in events):return False
    if any(payload>>12 for _,payload in events):return True
    same=len(modern_tracks)==len(legacy_tracks) and all(np.array_equal(a.frames,b.frames) and np.array_equal(a.angles,b.angles)
                                                       for a,b in zip(modern_tracks,legacy_tracks))
    if same:return None
    raise ValueError('Cannot tell whether this .mvs file comes from KOC2 or Red/Green. Export it again from the source game.')


def import_animation(path,template,scene,*,target_capacity=None):
    path=Path(path)
    if path.suffix.lower()=='.mvs':
        raw=path.read_bytes();target=bool(template.legacy)
        source=mvs_family(raw,target)
        if source is not None and source!=target:
            # Cross-game clips need their event and track-header encodings converted.
            from koctool.codecs.motion import convert_motion
            raw=convert_motion(raw,source_legacy=source,target_legacy=target,target_capacity=target_capacity)[0]
        m=parse_motion(raw,legacy=target);rotation_tracks(m,legacy=target);return raw
    if path.suffix.lower() not in ('.fbx','.glb','.gltf','.bvh'):raise ValueError('Choose FBX, glTF/GLB, BVH or MVS.')
    result=bridge(dict(operation='import',path=str(path.resolve()),rig=rig(scene)))
    return encode_samples(result,template,target_capacity=target_capacity)
