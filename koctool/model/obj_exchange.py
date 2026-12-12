"""OBJ exchange preserving indexed KOC vertices, using PyWavefront's parser."""

import json
import base64
import io
from pathlib import Path


def write_obj(path, meshes, metadata):
    Path(path).write_bytes(write_obj_bytes(meshes, metadata))


def write_obj_bytes(meshes, metadata):
    with io.StringIO() as output:
        output.write("# KOC_metadata " + base64.b64encode(json.dumps(metadata, separators=(",", ":")).encode()).decode() + "\n")
        offset = 1
        for mesh in meshes:
            output.write("o " + mesh["name"] + "\n")
            for key, tag in (("positions", "v"), ("uvs", "vt"), ("normals", "vn")):
                for values in mesh[key]:
                    output.write(tag + " " + " ".join(format(v, ".9g") for v in values) + "\n")
            output.write("s 1\n")
            for face in mesh["faces"]:
                output.write("f " + " ".join(f"{i + offset}/{i + offset}/{i + offset}" for i in face) + "\n")
            offset += len(mesh["positions"])
        return output.getvalue().encode('utf-8')


def read_obj(path):
    return read_obj_bytes(Path(path).read_bytes())


def read_obj_bytes(data):
    from pywavefront import Wavefront
    from pywavefront.obj import ObjParser
    from pywavefront.parser import auto_consume

    class IndexedParser(ObjParser):
        def create_line_generator(self):
            yield from io.StringIO(data.decode('utf-8-sig'))

        def __init__(self, *args, **kwargs):
            self.attributes = {}
            self.ranges = {}
            self.last_name = None
            super().__init__(*args, **kwargs)

        @auto_consume
        def parse_mtllib(self):
            # Material libraries and external images cannot supply KOC rig metadata.
            pass

        @auto_consume
        def parse_s(self):
            pass

        def parse_o(self):
            start = len(self.wavefront.vertices)
            if self.last_name is not None:
                self.ranges[self.last_name][1] = start
            super().parse_o()
            self.last_name = self.mesh.name
            self.ranges[self.last_name] = [start, None]

        def consume_faces(self, collected_faces=None):
            values = list(super().consume_faces(collected_faces))
            if self.material.vertex_format != "T2F_N3F_V3F":
                raise ValueError("OBJ faces require positions, UVs and normals, without vertex colors.")
            attributes = self.attributes.setdefault(self.mesh.name, {})
            for index, start in zip((v for face in collected_faces for v in face), range(0, len(values), 8)):
                record = (values[start:start + 2], values[start + 2:start + 5])
                if index in attributes and attributes[index] != record:
                    raise ValueError("Split OBJ normals/UVs require separate KOC vertices.")
                attributes[index] = record
            yield from values

    wavefront = Wavefront('memory.obj', parse=False, create_materials=True, collect_faces=True)
    parser = IndexedParser(wavefront, 'memory.obj', create_materials=True, collect_faces=True)
    meshes = []
    for mesh in wavefront.mesh_list:
        used = {i for face in mesh.faces for i in face}
        start, end = parser.ranges.get(mesh.name, [0, None])
        end = len(wavefront.vertices) if end is None else end
        if used and (min(used) < start or max(used) >= end):
            start, end = min(used), max(used) + 1
        attributes = parser.attributes.get(mesh.name, {})
        meshes.append({"name": mesh.name, "positions": [list(v) for v in wavefront.vertices[start:end]],
                       "normals": [attributes[i][1] if i in attributes else None for i in range(start, end)],
                       "uvs": [attributes[i][0] if i in attributes else None for i in range(start, end)],
                       "faces": [[i - start for i in face] for face in mesh.faces]})
    return meshes
