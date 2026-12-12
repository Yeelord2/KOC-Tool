"""Resting native ropes: executable mesh + TM2 in I, procedural EE mesh in II."""
import struct
import numpy as np
from PIL import Image
from koctool.model.edit_text_catalogue import executable_offset
from koctool.model.model_render import unit_vectors


def append_mesh(result, geometry, picture, key, label):
    scene=result['scene'];scene['blocks']=list(scene['blocks']);scene['geometry_cache']=dict(scene['geometry_cache'])
    roles=dict(scene['prepared_part_names'][0]);scene['prepared_part_names']=(roles,{},'Ring components')
    for g in geometry:
        n=len(scene['blocks'])
        scene['blocks'].append(dict(scene['blocks'][0],index=n,render_key=key,component=label,vertex_count=len(g['vertices'])))
        scene['geometry_cache'][n]=g;roles[n]=label
    pictures=list(scene['automatic_result'][0]);pictures.append((*picture[:3],dict(picture[3],assembly_keys=(key,),component=label)))
    scene['automatic_result']=(pictures,'Native ring textures and ropes',len(scene['blocks']),1)


def legacy_ropes(result,assets,texture):
    # Green 11DD20 / Red 11D798 decompress the same built-in model 12 times.
    # Green 11DD8C binds the last TM2 of the selected ring bank to each rope.
    from koctool.codecs.LZSS import decompress_comp
    from koctool.viewers.ModelViewer import prepare_preview_scene
    from koctool.model.textures import load_texture_data
    from koctool.model.arena_preview import transformed_scene
    green=assets.profile=='SLPM_652.06';exe=assets.executable
    address=0x284D30 if green else 0x271348
    start=executable_offset(exe,address,1)
    raw=decompress_comp(exe[start:],max_output_size=0x1E90)
    scene=prepare_preview_scene(raw)
    # EE 10C500: 52-unit ropes, 0.4-unit section, three levels 4.5 apart.
    # The one-unit corner offset is intentional in the native renderer.
    height=-struct.unpack_from('<f',exe,executable_offset(exe,0x339D24 if green else 0x315624,4))[0]
    count=assets.text.document.entries[texture-1].flag1
    number=texture+count-1;picture=load_texture_data(assets.text.read(number),'Rope texture')[0]
    geometry=[]
    for side,(x,z) in enumerate(((-26,27),(-27,-26),(26,-27),(27,26))):
        rotated=transformed_scene(scene,-side*90)
        for level in range(3):
            shift=np.array((x,height-level*4.5,z),dtype='float32')
            for g in rotated['geometry_cache'].values():
                geometry.append(dict(g,vertices=g['vertices']+shift,center=tuple(np.asarray(g['center'])+shift)))
    append_mesh(result,geometry,picture,b'native-legacy-ring-ropes','Ropes (native mesh)')
    result['cards'].append(dict(file_id=number,picture=picture[3]['picture']-1,image=picture[1],slot=None,palette=picture[3].get('palette',[]),palette_controls=(),component='Ropes'))
    if number not in result['texture_ids']:result['texture_ids'].append(number)
    result['rope_source']='Native rope mesh and texture'


def modern_parameters(exe,index):
    def unpack(fmt,a):return struct.unpack_from(fmt,exe,executable_offset(exe,a,struct.calcsize(fmt)))
    # EE 270F28 constructor, 275550 colour update, 275308 drawing routine.
    heights=tuple(-n for n in unpack('<5f',0x3D61C0))
    count=4 if index in (6,19) else 5 if index==15 else 3
    if index==15:
        heights=(-unpack('<f',0x3E46BC)[0],20.,-unpack('<f',0x3E46C0)[0],-unpack('<f',0x3E46C4)[0],11.5)
    if index in (13,17):
        from koctool.model import boxing_ropes
        if boxing_ropes.enabled(exe):count,heights=4,boxing_ropes.heights(exe)
    target=unpack('<I',0x3D61E0+(index-14)*4)[0] if 14<=index<=22 else 0x271438
    colours={0x2713F0:(128,128,0),0x271410:(128,128,128),0x271438:(0,0,0)}
    if target not in colours:raise ValueError('Unrecognised native rope colour setup.')
    return unpack('<f',0x3E46C8)[0],heights[:count],colours[target]


def modern_ropes(result,assets,index):
    half,heights,colour=modern_parameters(assets.executable,index)
    up=np.array((0.,1.,0.));corners=((-half,-half),(half,-half),(half,half),(-half,half))
    for level,height in enumerate(heights):
        geometry=[]
        # Native GS colours are vertex colours, not a rope TM2. A small colour
        # ramp carries their interpolation through the existing textured viewer.
        base=np.array(colour,dtype=float);middle=np.array((128,0,0)) if index==25 and level==2 else base
        shades=np.array(((base+255)*.5,middle,base*.5,middle,(base+255)*.5))
        ramp=np.array([np.interp(np.linspace(0,4,257),np.arange(5),shades[:,c]) for c in range(3)]).T
        rgba=np.column_stack((np.rint(ramp).astype('uint8'),np.full(257,255,dtype='uint8')))[None,:,:]
        picture=('Native rope colours',Image.fromarray(rgba),False,{})
        for side,(x,z) in enumerate(corners):
            xx,zz=corners[(side+1)%4];a=np.array((x,height,z));b=np.array((xx,height,zz));axis=(b-a)/np.linalg.norm(b-a)
            across=np.cross(axis,up)
            # 10 vertices per native strip: top, side, bottom, side, top at
            # alternating ends. Three strips per side permit rope deflection.
            section=np.array((up,across,-up,-across,up))*.25
            for segment in range(3):
                ends=(a+(b-a)*segment/3,a+(b-a)*(segment+1)/3)
                vertices=np.array([end+offset for offset in section for end in ends],dtype='float32')
                faces=np.array([(i,i+1,i+2) if i%2==0 else (i+1,i,i+2) for i in range(8)])
                cross=np.cross(vertices[faces[:,1]]-vertices[faces[:,0]],vertices[faces[:,2]]-vertices[faces[:,0]])
                normals=np.repeat(section/.25,2,axis=0).astype('float32')
                reverse=np.einsum('ij,ij->i',cross,normals[faces].sum(axis=1))<0
                faces[reverse,:2]=faces[reverse,1::-1];cross[reverse]*=-1
                edges=np.unique(np.sort(np.concatenate((faces[:,:2],faces[:,1:],faces[:,(2,0)])),axis=1),axis=0)
                # Half texel inset preserves the end colours under GL_REPEAT.
                uv=np.column_stack(((np.repeat(np.arange(5),2)*64+.5)/257,np.full(10,.5))).astype('float32')
                geometry.append(dict(vertices=vertices,normals=normals,faces=faces.tolist(),face_normals=unit_vectors(cross),edges=edges,center=tuple(vertices.mean(0)),uvs=uv))
        append_mesh(result,geometry,picture,f'native-ii-rope-{level}'.encode(),'Ropes (native geometry)')
    result['rope_source']='Native rope geometry and colours'
