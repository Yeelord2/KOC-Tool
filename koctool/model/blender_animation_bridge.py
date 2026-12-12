"""Isolated Blender animation interchange on the named KOC skeleton."""
import sys,json,math
from pathlib import Path
import bpy
from mathutils import Matrix,Vector

B=Matrix(((1,0,0),(0,0,1),(0,-1,0)))


def native_rotation(a):
    x,y,z=a
    return Matrix.Rotation(y,3,'Y')@Matrix.Rotation(-x,3,'X')@Matrix.Rotation(-z,3,'Z')


def native_angles(r):
    x=math.asin(max(-1,min(1,r[1][2])))
    if abs(math.cos(x))>1e-6:return (x,math.atan2(r[0][2],r[2][2]),math.atan2(-r[1][0],r[1][1]))
    return (x,math.atan2(-r[2][0],r[0][0]),0)


def export_animation(request):
    scene=bpy.context.scene;scene.render.fps=60;scene.frame_start=0;scene.frame_end=len(request['frames'])-1
    data=bpy.data.armatures.new('KOC Skeleton');obj=bpy.data.objects.new('KOC Skeleton',data);scene.collection.objects.link(obj)
    bpy.context.view_layer.objects.active=obj;obj.select_set(True)
    bpy.ops.object.mode_set(mode='EDIT');positions={}
    for info in request['rig']:
        pos=B@Vector(info['offset'])
        if info['parent']:pos+=positions[info['parent']]
        positions[info['name']]=pos
        bone=data.edit_bones.new(info['name']);bone.head=pos;bone.tail=pos+Vector((0,.25,0))
        if info['parent']:bone.parent=data.edit_bones[info['parent']]
        bone.use_connect=False
    bpy.ops.object.mode_set(mode='POSE')
    for f,sample in enumerate(request['frames']):
        for info in request['rig']:
            bone=obj.pose.bones[info['name']];bone.rotation_mode='QUATERNION'
            angles=sample['angles'][info['track']] if info['track'] is not None else info['angles']
            bone.rotation_quaternion=(B@native_rotation(angles)@B.transposed()).to_quaternion()
            bone.keyframe_insert('rotation_quaternion',frame=f)
            if info['name']=='Body_01':
                bone.location=B@Vector(sample['root']);bone.keyframe_insert('location',frame=f)
    bpy.ops.object.mode_set(mode='OBJECT');obj['KOC_animation_rig']=1
    suffix=Path(request['path']).suffix.lower()
    if suffix=='.fbx':
        bpy.ops.export_scene.fbx(filepath=request['path'],use_selection=True,object_types={'ARMATURE'},add_leaf_bones=False,bake_anim=True,bake_anim_use_nla_strips=False,bake_anim_use_all_actions=False,bake_anim_simplify_factor=0,axis_forward='-Z',axis_up='Y',use_custom_props=True)
    elif suffix in ('.glb','.gltf'):
        bpy.ops.export_scene.gltf(filepath=request['path'],export_format='GLB',use_selection=True,export_animations=True,export_force_sampling=True,export_frame_range=True,export_extras=True,export_animation_mode='ACTIVE_ACTIONS',export_skins=True)
    else:
        bpy.ops.export_anim.bvh(filepath=request['path'],frame_start=0,frame_end=scene.frame_end,root_transform_only=False)
    return {'frames':len(request['frames'])}


def import_animation(request):
    scene=bpy.context.scene;scene.render.fps=60
    ext=Path(request['path']).suffix.lower()
    if ext=='.fbx':bpy.ops.import_scene.fbx(filepath=request['path'],use_anim=True,anim_offset=0,use_image_search=False,automatic_bone_orientation=False)
    elif ext in ('.gltf','.glb'):bpy.ops.import_scene.gltf(filepath=request['path'])
    else:bpy.ops.import_anim.bvh(filepath=request['path'],frame_start=0,use_fps_scale=True,update_scene_fps=False,update_scene_duration=True,axis_forward='Y',axis_up='Z')
    rigs=[o for o in scene.objects if o.type=='ARMATURE']
    names={r['name'] for r in request['rig'] if r['track'] is not None}
    matching=[o for o in rigs if names<=set(o.pose.bones.keys())]
    if len(matching)!=1:raise ValueError('Animation must use the exported KOC skeleton: Body_01–Body_38 and Head_01–Head_15. Retarget other rigs to this skeleton before importing.')
    obj=matching[0]
    if not obj.animation_data or not obj.animation_data.action:raise ValueError('The KOC skeleton has no active animation.')
    start,end=obj.animation_data.action.frame_range;fps=scene.render.fps/scene.render.fps_base
    last=round((end-start)*60/fps)
    if not 1<=last<=4095:raise ValueError('Animation must last between 2 and 4096 frames at 60 fps.')
    by_name={b['name']:b for b in request['rig']};root_base=Vector(by_name['Body_01']['offset'])
    result={'roots':[],'angles':[]}
    for f in range(last+1):
        frame=start+f*fps/60;scene.frame_set(math.floor(frame),subframe=frame%1)
        angles=[None]*53
        for info in request['rig']:
            if info['track'] is None:continue
            bone=obj.pose.bones[info['name']]
            # BVH reconstructs bone rest axes from child positions. Remove those
            # axes before recovering the canonical KOC parent-local rotation.
            def canonical(b):
                if ext!='.bvh':return b.matrix
                return b.matrix@b.bone.matrix_local.to_3x3().inverted().to_4x4()
            matrix=canonical(bone.parent).inverted()@canonical(bone) if bone.parent else canonical(bone)
            pos=B.transposed()@matrix.to_translation()
            if info['name']=='Body_01':result['roots'].append(list(pos-root_base))
            elif (pos-Vector(info['offset'])).length>.015:raise ValueError(f"{info['name']}: joint translation is animated or the bone length changed at frame {f}. KOC supports root translation and joint rotations.")
            if max(abs(v-1) for v in matrix.to_scale())>.002:raise ValueError('Animated joint scaling is not supported by KOC.')
            r=B.transposed()@matrix.to_3x3().normalized()@B
            angles[info['track']]=native_angles(r)
        result['angles'].append(angles)
    return result


try:
    request=json.loads(sys.stdin.read())
    bpy.ops.object.select_all(action='SELECT');bpy.ops.object.delete(use_global=False)
    result=export_animation(request) if request['operation']=='export' else import_animation(request)
    response={'result':result}
except Exception as error:response={'error':str(error)}
print('KOCTOOL_RESULT '+json.dumps(response,allow_nan=False),flush=True)
