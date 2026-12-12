"""Headless Blender OBJ/FBX adapter; invoked by model_exchange.py."""

import json
import base64
import builtins
import io
from pathlib import Path
import sys

import bpy
from mathutils import Vector


def _child(element, name):
    return next((child for child in element.elems if child.id == name), None)


def _exact_fbx_normals(meshes):
    from io_scene_fbx import export_fbx_bin as exporter
    original = exporter.fbx_data_mesh_elements
    by_name = {mesh["name"]: mesh for mesh in meshes}

    def write(root, obj, scene, done):
        before = len(root.elems)
        original(root, obj, scene, done)
        mesh = scene.data_meshes[obj][1]
        source = by_name.get(mesh.name)
        if source is None:
            return
        for geom in root.elems[before:]:
            layer = _child(geom, b"LayerElementNormal") if geom.id == b"Geometry" else None
            if layer is None:
                continue
            indices = [loop.vertex_index for loop in mesh.loops]
            layer.elems[:] = [e for e in layer.elems if e.id not in (b"Normals", b"NormalsIndex")]
            exporter.elem_data_single_float64_array(layer, b"Normals", [n for normal in source["normals"] for n in normal])
            exporter.elem_data_single_int32_array(layer, b"NormalsIndex", indices)
    exporter.fbx_data_mesh_elements = write


def _raw_fbx_normals(path):
    from io_scene_fbx import parse_fbx
    root, _ = parse_fbx.parse(path)
    result = {}
    objects = _child(root, b"Objects")
    for geom in objects.elems:
        if geom.id != b"Geometry" or geom.props[-1] != b"Mesh":
            continue
        layer = _child(geom, b"LayerElementNormal")
        if layer is None:
            continue
        name = geom.props[1].split(b"\x00\x01")[0].decode("utf-8")
        mapping = _child(layer, b"MappingInformationType").props[0]
        reference = _child(layer, b"ReferenceInformationType").props[0]
        values = _child(layer, b"Normals").props[0]
        indices = _child(layer, b"NormalsIndex")
        polygons = _child(geom, b"PolygonVertexIndex").props[0]
        corners = []
        for li, vertex in enumerate(polygons):
            vertex = vertex if vertex >= 0 else -vertex - 1
            if mapping == b"ByPolygonVertex":
                index = li
            elif mapping in (b"ByVertice", b"ByVertex"):
                index = vertex
            elif mapping == b"AllSame":
                index = 0
            else:
                raise ValueError("Unsupported FBX normal mapping.")
            if reference in (b"IndexToDirect", b"Index"):
                index = indices.props[0][index]
            elif reference != b"Direct":
                raise ValueError("Unsupported FBX normal reference.")
            normal = values[index * 3:index * 3 + 3]
            if len(normal) != 3:
                raise ValueError("Truncated FBX normal data.")
            corners.append(list(normal))
        result[name] = corners
    return result


def export_mesh(request):
    for item in request["meshes"]:
        mesh = bpy.data.meshes.new(item["name"])
        mesh.from_pydata(item["positions"], [], item["faces"])
        for polygon in mesh.polygons:
            polygon.use_smooth = True
        for edge in mesh.edges:
            edge.use_edge_sharp = True
        mesh.update()
        mesh.normals_split_custom_set_from_vertices(item["normals"])
        uv = mesh.uv_layers.new(name="UVMap")
        for loop in mesh.loops:
            uv.data[loop.index].uv = item["uvs"][loop.vertex_index]
        obj = bpy.data.objects.new(item["name"], mesh)
        bpy.context.collection.objects.link(obj)
        obj.select_set(True)
    if request["format"] == "fbx":
        _exact_fbx_normals(request["meshes"])
        metadata = bpy.data.objects.new("KOC_Metadata", None)
        metadata["KOC_metadata"] = json.dumps(request["metadata"], separators=(",", ":"))
        bpy.context.collection.objects.link(metadata)
        metadata.select_set(True)
        bpy.ops.export_scene.fbx(filepath=request["path"], use_selection=True, object_types={"MESH", "EMPTY"},
                                 use_mesh_modifiers=False, bake_anim=False, use_custom_props=True,
                                 axis_forward="-Z", axis_up="Y", mesh_smooth_type="OFF")
    else:
        bpy.ops.wm.obj_export(filepath=request["path"], export_selected_objects=True,
                              apply_modifiers=False, export_materials=False, export_normals=True,
                              export_uv=True, forward_axis="NEGATIVE_Z", up_axis="Y")


def import_mesh(request):
    raw_normals = _raw_fbx_normals(request["path"]) if request["format"] == "fbx" else {}
    if request["format"] == "fbx":
        bpy.ops.import_scene.fbx(filepath=request["path"], use_image_search=False,
                                 use_custom_normals=True, use_custom_props=True)
    else:
        bpy.ops.wm.obj_import(filepath=request["path"], use_split_objects=True,
                              use_split_groups=False, validate_meshes=False,
                              forward_axis="NEGATIVE_Z", up_axis="Y")
    result = {"meshes": [], "metadata": None}
    for obj in bpy.context.scene.objects:
        if "KOC_metadata" in obj:
            result["metadata"] = json.loads(obj["KOC_metadata"])
        if obj.type != "MESH":
            continue
        mesh = obj.data
        transform = obj.matrix_world
        normal_transform = transform.to_3x3().inverted().transposed()
        vertices = [list(transform @ vertex.co) for vertex in mesh.vertices]
        normals, uvs = [None] * len(vertices), [None] * len(vertices)
        uv = mesh.uv_layers.active
        if uv is None:
            raise ValueError(f"{obj.name}: a UV map is required.")
        corner_normals = mesh.corner_normals
        precise = raw_normals.get(mesh.name)
        if precise is not None and len(precise) != len(mesh.loops):
            raise ValueError("FBX polygon loops changed during import.")
        for loop in mesh.loops:
            index = loop.vertex_index
            normal = list(normal_transform @ Vector(precise[loop.index])) if precise is not None else list((normal_transform @ corner_normals[loop.index].vector).normalized())
            coords = list(uv.data[loop.index].uv)
            if uvs[index] is not None and any(abs(a - b) > 0.000002 for a, b in zip(coords, uvs[index])):
                raise ValueError(f"{obj.name}: split UVs require separate KOC vertices.")
            if normals[index] is not None and any(abs(a - b) > 0.000002 for a, b in zip(normal, normals[index])):
                raise ValueError(f"{obj.name}: split normals require separate KOC vertices.")
            normals[index], uvs[index] = normal, coords
        result["meshes"].append({"name": obj.name, "positions": vertices, "normals": normals,
                                  "uvs": uvs, "unit_normals": precise is None, "faces": [list(p.vertices) for p in mesh.polygons]})
    return result


def main():
    try:
        request = json.loads(sys.stdin.read())
        from io_scene_fbx import parse_fbx, import_fbx, encode_bin
        # Blender's Python FBX codecs use file-like read/seek/write methods.
        # Route only this synthetic path into buffers, within this isolated
        # Blender process; no installation files or global builtins are edited.
        request['path'] = str(Path('koctool-memory.fbx').resolve())
        incoming = base64.b64decode(request.get('data', ''), validate=True)
        exported = {}
        class OutputBuffer(io.BytesIO):
            def close(self):
                if not self.closed:exported['data'] = base64.b64encode(self.getvalue()).decode('ascii')
                super().close()
        def memory_open(path, mode='r', *args, **kwargs):
            if str(path) != request['path']:
                return builtins.open(path, mode, *args, **kwargs)
            if mode == 'wb':return OutputBuffer()
            data = io.BytesIO(incoming)
            return data if 'b' in mode else io.TextIOWrapper(data, encoding=kwargs.get('encoding', 'utf-8'))
        parse_fbx.open = import_fbx.open = encode_bin.open = memory_open
        bpy.ops.object.select_all(action="SELECT")
        bpy.ops.object.delete(use_global=False)
        result = export_mesh(request) if request["operation"] == "export" else import_mesh(request)
        if request['operation'] == 'export':
            if not exported.get('data'):raise ValueError('Blender did not produce an FBX.')
            result = exported
        response = {"result": result}
    except Exception as exc:
        response = {"error": str(exc)}
    print('KOCTOOL_RESULT ' + json.dumps(response, allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
