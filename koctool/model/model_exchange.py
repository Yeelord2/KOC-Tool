"""Topology-preserving KOC mesh exchange through Blender's OBJ/FBX codecs."""

import base64
import json
import math
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile

from koctool.codecs.koc_assets import parse_model, convert_model_bytes, ModelConversionError

MODEL_TARGETS = {"koc1": "KOC Red/Green", "koc2": "KOC2", "obj": "OBJ", "fbx": "FBX"}
OBJ_METADATA = b"# KOC_metadata "


def find_blender(selected=None):
    if selected:
        path = Path(selected)
        if not path.is_file():
            raise ModelConversionError("Blender executable not found.")
        return str(path)
    found = shutil.which("blender")
    if found:
        return found
    root = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Blender Foundation"
    candidates = sorted(root.glob("Blender */blender.exe"), reverse=True)
    if candidates:
        return str(candidates[0])
    raise ModelConversionError("FBX conversion requires a local Blender 4.x installation.")


def _bridge(request, blender=None):
    run = subprocess.run([find_blender(blender), "--background", "--factory-startup", "--disable-autoexec",
                          "--python", str(Path(__file__).with_name("blender_mesh_bridge.py"))],
                         input=json.dumps(request, allow_nan=False), capture_output=True, text=True,
                         encoding="utf-8", errors="replace", timeout=180,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    marker = 'KOCTOOL_RESULT '
    if marker not in run.stdout:
        raise ModelConversionError("Blender conversion failed:\n" + (run.stderr or run.stdout)[-2000:])
    response = json.loads(run.stdout.rsplit(marker, 1)[1].splitlines()[0])
    if "error" in response or run.returncode:
        raise ModelConversionError(response.get("error", "Blender exited unsuccessfully."))
    return response["result"]


def _strip_faces(count):
    return [[i, i + 1, i + 2] if i % 2 == 0 else [i + 1, i, i + 2] for i in range(count - 2)]


def model_meshes(data):
    model = parse_model(data)
    meshes, chunks = [], []
    for ci, chunk in enumerate(model.chunks):
        packets = []
        for pi, packet in enumerate(chunk.packets):
            name = f"KOC_{ci:04d}_{pi:04d}"
            values = list(struct.iter_unpack("<16f" if model.format == "koc1" else "<12h", packet.vertices))
            if model.format == "koc2":
                values = [tuple(n / 4096 for n in v) for v in values]
            positions = [v[:3] for v in values]
            normals = [v[4:7] for v in values]
            uvs = [v[12:14] if model.format == "koc1" else v[8:10] for v in values]
            # Components absent from OBJ/FBX: skin lanes, color, normal W and UV Q.
            extras = [list(v[3:4] + v[7:12] + v[14:16]) if model.format == "koc1"
                      else list(v[3:4] + v[7:8] + v[10:12]) for v in values]
            faces = []
            for face in _strip_faces(packet.vertex_count):
                a, b, c = (positions[i] for i in face)
                u, v = [y - x for x, y in zip(a, b)], [y - x for x, y in zip(a, c)]
                cross = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]]
                if any(cross):
                    faces.append(face)
            used = {i for face in faces for i in face}
            auxiliary = {str(i): {"normal": normals[i], "uv": uvs[i]} for i in range(packet.vertex_count) if i not in used}
            meshes.append({"name": name, "positions": positions, "normals": normals, "uvs": uvs,
                           "faces": faces})
            packets.append({"name": name, "header": packet.header.hex(), "leading": packet.leading.hex(),
                            "extras": extras, "faces": [list(face) for face in faces], "auxiliary": auxiliary,
                            "normal_lengths": [math.sqrt(sum(x * x for x in n)) for n in normals]})
        chunks.append({"header": chunk.header.hex(), "packets": packets})
    return meshes, {"version": 1, "format": model.format, "chunks": chunks}


def _cyclic(face):
    return min(tuple(face[i:] + face[:i]) for i in range(len(face)))


def meshes_to_model(meshes, metadata, target):
    if not isinstance(metadata, dict) or metadata.get("version") != 1:
        raise ModelConversionError("No KOC metadata. Use a mesh exported by KOCTool, preserving its metadata, packet names and topology.")
    fmt = metadata["format"]
    if fmt not in ("koc1", "koc2"):
        raise ModelConversionError("Invalid KOC metadata format.")
    by_name = {m["name"]: m for m in meshes}
    expected = {p["name"] for c in metadata["chunks"] for p in c["packets"]}
    if set(by_name) != expected or len(by_name) != len(meshes):
        raise ModelConversionError("Mesh names/count changed. Preserve the KOC chunk and packet objects.")
    output = bytearray()
    for chunk in metadata["chunks"]:
        encoded = bytearray.fromhex(chunk["header"])
        if len(encoded) != 0x58:
            raise ModelConversionError("Invalid KOC chunk metadata.")
        size = struct.unpack_from("<I", encoded)[0]
        for packet in chunk["packets"]:
            mesh = by_name[packet["name"]]
            count = len(packet["extras"])
            if len(mesh["positions"]) != count or len(mesh["normals"]) != count or len(mesh["uvs"]) != count:
                raise ModelConversionError(f"{mesh['name']}: vertex count changed; only topology-preserving edits are supported.")
            if sorted(map(_cyclic, mesh["faces"])) != sorted(map(_cyclic, packet["faces"])):
                raise ModelConversionError(f"{mesh['name']}: triangle-strip topology changed.")
            header, leading = bytes.fromhex(packet["header"]), bytes.fromhex(packet["leading"])
            if len(header) != 0x38 or any(leading):
                raise ModelConversionError("Invalid KOC packet metadata.")
            encoded.extend(leading + header)
            for vi, (pos, normal, uv, extra) in enumerate(zip(mesh["positions"], mesh["normals"], mesh["uvs"], packet["extras"])):
                auxiliary = packet["auxiliary"].get(str(vi))
                if auxiliary and (normal is None or uv is None):
                    normal, uv = auxiliary["normal"], auxiliary["uv"]
                elif mesh.get("unit_normals") and normal is not None:
                    normal = [n * packet["normal_lengths"][vi] for n in normal]
                if normal is None or uv is None:
                    raise ModelConversionError(f"{mesh['name']}: an unconnected vertex lost its normal/UV data.")
                if len(pos) != 3 or len(normal) != 3 or len(uv) != 2 or len(extra) != (8 if fmt == "koc1" else 4):
                    raise ModelConversionError("Invalid vertex components.")
                pos, normal, uv, extra = map(list, (pos, normal, uv, extra))
                values = pos + extra[:1] + normal + (extra[1:6] + uv + extra[6:] if fmt == "koc1" else extra[1:2] + uv + extra[2:])
                if not all(math.isfinite(v) for v in values):
                    raise ModelConversionError("Non-finite vertex component.")
                if fmt == "koc1":
                    encoded.extend(struct.pack("<16f", *values))
                else:
                    # DCC transform round-off must not lower an unchanged fixed-point value.
                    fixed = [round(v * 4096) for v in values]
                    if any(v < -32768 or v > 32767 for v in fixed):
                        raise ModelConversionError("A vertex exceeds KOC2's signed fixed-point range (-8 to 7.999755859375).")
                    encoded.extend(struct.pack("<12h", *fixed))
            encoded.extend(struct.pack("<I", 0x17000000))
        if size < len(encoded) + 16 or size > len(encoded) + 64:
            raise ModelConversionError("Invalid KOC chunk allocation.")
        encoded.extend(bytes(size - len(encoded)))
        if fmt == "koc1":
            struct.pack_into("<I", encoded, size - 16, 0x70000000)
        output.extend(encoded)
    data = bytes(output)
    parse_model(data)
    return convert_model_bytes(data, target)[0] if fmt != target else data


def convert_mesh_bytes(data, source_format, target, *, template=None, blender=None):
    """Convert models without writing source copies, metadata or intermediates."""
    if target not in MODEL_TARGETS:
        raise ModelConversionError("Unsupported model target.")
    source_format = source_format.lower().lstrip('.')
    if source_format == "mdl":
        if target in ("koc1", "koc2"):
            converted, _ = convert_model_bytes(data, target)
        else:
            meshes, metadata = model_meshes(data)
    elif source_format in ("obj", "fbx") and target in ("koc1", "koc2"):
        if source_format == "obj":
            from koctool.model.obj_exchange import read_obj_bytes
            imported = {"meshes": read_obj_bytes(data), "metadata": None}
        else:
            imported = _bridge({"operation": "import", "format": "fbx",
                "data": base64.b64encode(data).decode('ascii')}, blender)
        metadata = imported["metadata"]
        if source_format == "obj":
            first = data[:16 * 1024 * 1024].split(b'\n', 1)[0]
            if first.startswith(OBJ_METADATA):
                metadata = json.loads(base64.b64decode(first[len(OBJ_METADATA):], validate=False))
        if template:
            _, metadata = model_meshes(template)
        converted = meshes_to_model(imported["meshes"], metadata, target)
    else:
        raise ModelConversionError("Choose MDL to OBJ/FBX, or OBJ/FBX to a KOC model format.")
    if target == "obj":
        from koctool.model.obj_exchange import write_obj_bytes
        return write_obj_bytes(meshes, metadata)
    if target == "fbx":
        result = _bridge({"operation": "export", "format": target,
                          "meshes": meshes, "metadata": metadata}, blender)
        converted = base64.b64decode(result['data'], validate=True)
        if not converted.startswith(b'Kaydara FBX Binary  \x00\x1a\x00'):
            raise ModelConversionError('Blender returned an invalid FBX.')
    else:
        parse_model(converted)
    return converted


def convert_mesh_file(source, output, target, *, template=None, blender=None):
    source, output = Path(source), Path(output)
    protected = [source] + ([Path(template)] if template else [])
    if any(p.resolve() == output.resolve() or output.exists() and os.path.samefile(p, output) for p in protected):
        raise ModelConversionError("Output cannot overwrite the input or target MDL.")
    converted = convert_mesh_bytes(source.read_bytes(), source.suffix, target,
        template=Path(template).read_bytes() if template else None, blender=blender)
    output.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix='.koc-model-', suffix=output.suffix, dir=output.parent)
    try:
        with os.fdopen(descriptor, 'wb') as handle:
            handle.write(converted)
        os.replace(temporary, output)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return f"Saved {MODEL_TARGETS[target]}: {output.name} ({output.stat().st_size:,} bytes)"
