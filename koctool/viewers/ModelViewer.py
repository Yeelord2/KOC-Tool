#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""King of Colosseum model viewer for ArchiveTool.

Embedded OpenGL viewport using pyopengltk. No pygame path is used.
"""
from koctool.ui.window_layout import window_header, dialog_actions
from koctool.archive.file_ids import format_file_id

from koctool.model.textures import ModelTextureMixin
import math
import os
import struct
import tkinter as tk
from koctool.ui.windows import show_centered
from tkinter import ttk, messagebox, filedialog

try:
    from OpenGL.GL import (
        glBegin, glEnd, glVertex3f, glNormal3f, glColor3f, glColor4f,
        glClearColor, glClear, glViewport, glMatrixMode, glLoadIdentity,
        glEnable, glDisable, glShadeModel, glLightfv, glMaterialfv,
        glMaterialf, glDepthFunc, glBlendFunc, glPointSize, glLineWidth,
        glTranslatef, glRotatef, glScalef, glPushMatrix, glPopMatrix,
        glPolygonMode, glCullFace, glHint,
        glPolygonOffset, glLightModeli, GL_LIGHT_MODEL_TWO_SIDE, GL_TRUE,
        GL_POLYGON_OFFSET_FILL, GL_NORMALIZE,
        GL_COLOR_BUFFER_BIT, GL_DEPTH_BUFFER_BIT, GL_PROJECTION, GL_MODELVIEW,
        GL_DEPTH_TEST, GL_LEQUAL, GL_SMOOTH, GL_FLAT, GL_LIGHTING, GL_LIGHT0,
        GL_POSITION, GL_DIFFUSE, GL_AMBIENT, GL_SPECULAR,
        GL_FRONT_AND_BACK, GL_AMBIENT_AND_DIFFUSE, GL_SHININESS,
        GL_TRIANGLES, GL_LINES, GL_POINTS, GL_FRONT, GL_BACK,
        GL_LINE, GL_FILL, GL_CULL_FACE, GL_BLEND,
        GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA, GL_LINE_SMOOTH, GL_POINT_SMOOTH,
        GL_PERSPECTIVE_CORRECTION_HINT, GL_NICEST
    )
    from OpenGL.GLU import gluPerspective, gluLookAt
    OPENGL_AVAILABLE = True
    OPENGL_IMPORT_ERROR = ""
except Exception as e:
    OPENGL_AVAILABLE = False
    OPENGL_IMPORT_ERROR = str(e)

try:
    from pyopengltk import OpenGLFrame
    PYOPENGLTK_AVAILABLE = True
    PYOPENGLTK_IMPORT_ERROR = ""
except Exception as e:
    PYOPENGLTK_AVAILABLE = False
    PYOPENGLTK_IMPORT_ERROR = str(e)

try:
    import koctool.codecs.LZSS as LZSS
    from koctool.model.draw_models import is_draw_header, parse_draw_stream, viewer_blocks
except Exception:
    import koctool.codecs.LZSS as LZSS
    from koctool.model.draw_models import is_draw_header, parse_draw_stream, viewer_blocks

SIGNATURE = bytes.fromhex("400E301204")
KOC2_POSITION_SCALE_DEFAULT = 4096.0
KOC2_POSITION_SCALE_SMALL = 16.0
KOC2_POSITION_SCALE_THRESHOLD = 512
KOC2_NORMAL_SCALE = 4096.0
KOC2_VERTEX_STRIDE = 24
KOCRED_VERTEX_STRIDE = 64
DEFAULT_CAMERA_MULTIPLIER = 5.6
DEFAULT_MIN_DISTANCE = 8.8

def pad_to_alignment(data: bytes, alignment: int = 0x10) -> bytes:
    padding_needed = (-len(data)) % alignment
    if padding_needed:
        return data + (b"\x00" * padding_needed)
    return data


def _clamp_int16(value: float) -> int:
    iv = int(round(value))
    if iv < -32768:
        return -32768
    if iv > 32767:
        return 32767
    return iv


def _pack_koc2_vertex_from_view(pos, nrm, uv=None, extra=None, position_scale: float = KOC2_POSITION_SCALE_DEFAULT) -> bytes:
    uv = uv or (0.0, 0.0)
    extra = extra or {}
    px = _clamp_int16(pos[0] * position_scale)
    py = _clamp_int16((-pos[1]) * position_scale)
    pz = _clamp_int16((-pos[2]) * position_scale)
    pw = _clamp_int16(extra.get('pos_w', 4096))
    nx = _clamp_int16(nrm[0] * KOC2_NORMAL_SCALE)
    ny = _clamp_int16((-nrm[1]) * KOC2_NORMAL_SCALE)
    nz = _clamp_int16((-nrm[2]) * KOC2_NORMAL_SCALE)
    nw = _clamp_int16(extra.get('nrm_w', 4096))
    uu = _clamp_int16(uv[0] * 4096.0)
    vv = _clamp_int16(uv[1] * 4096.0)
    u2 = _clamp_int16(extra.get('uv_w0', 4096))
    u3 = _clamp_int16(extra.get('uv_w1', 4096))
    return struct.pack('<12h', px, py, pz, pw, nx, ny, nz, nw, uu, vv, u2, u3)


def _pack_koc1_vertex_from_view(pos, nrm, uv=None, extra=None) -> bytes:
    uv = uv or (0.0, 0.0)
    extra = extra or {}
    color = extra.get('color_rgba', (255.0, 255.0, 255.0, 127.0))
    uv_extra = extra.get('uv_extra', (1.0, 1.0))
    vals = (
        float(pos[0]), float(-pos[1]), float(-pos[2]), float(extra.get('pos_w', 1.0)),
        float(nrm[0]), float(-nrm[1]), float(-nrm[2]), float(extra.get('nrm_w', 1.0)),
        float(color[0]), float(color[1]), float(color[2]), float(color[3]),
        float(uv[0]), float(uv[1]), float(uv_extra[0]), float(uv_extra[1]),
    )
    return struct.pack('<16f', *vals)


def convert_model_bytes(data: bytes, target_format: str, koc2_position_scale: float = KOC2_POSITION_SCALE_DEFAULT) -> tuple[bytes, dict]:
    if is_draw_header(data):
        raise ValueError('DMA/VIF geometry cannot be converted as a wrapped wrestler MDL.')
    initial_blocks = find_vertex_blocks(data, 'koc2')
    source_format = detect_vertex_format(data, initial_blocks)
    blocks = find_vertex_blocks(data, source_format)
    chunks, tail_len = parse_chunks(data)
    source_scale = detect_koc2_position_scale(data, blocks) if source_format == 'koc2' else KOC2_POSITION_SCALE_DEFAULT

    if not chunks or not blocks:
        raise ValueError('No model chunks / vertex blocks were detected in the selected file.')

    blocks_by_chunk = {}
    for block in blocks:
        ch = chunk_for_offset(chunks, block['header_offset'])
        blocks_by_chunk.setdefault(ch['index'] if ch else None, []).append(block)

    out = bytearray()
    stride_src = KOCRED_VERTEX_STRIDE if source_format == 'kocred' else KOC2_VERTEX_STRIDE
    target_marker = 0x6C if target_format == 'kocred' else 0x6D
    target_units_per_vertex = 4 if target_format == 'kocred' else 3

    for ch in chunks:
        chunk_out = bytearray()
        cursor = ch['offset']
        for block in blocks_by_chunk.get(ch['index'], []):
            header_off = block['header_offset']
            vertex_off = block['vertex_offset']
            if cursor < header_off:
                chunk_out += data[cursor:header_off]

            header = bytearray(data[header_off:vertex_off])
            if len(header) >= 0x3C:
                count = int(block.get('vertex_count', 0)) & 0xFF
                header[0x28] = count
                header[0x29] = 0x80
                header[0x2A] = 0x00
                header[0x2B] = 0x00
                header[0x3A] = (count * target_units_per_vertex) & 0xFF
                header[0x3B] = target_marker
            chunk_out += header

            for i in range(int(block.get('vertex_count', 0))):
                rec_off = vertex_off + i * stride_src
                rec = parse_vertex_record(data, rec_off, source_format, source_scale)
                uv = (0.0, 0.0)
                extra = {}
                if source_format == 'kocred':
                    vals = struct.unpack_from('<16f', data, rec_off)
                    uv = (float(vals[12]), float(vals[13]))
                    extra = {
                        'pos_w': float(vals[3]),
                        'nrm_w': float(vals[7]),
                        'color_rgba': tuple(float(v) for v in vals[8:12]),
                        'uv_extra': (float(vals[14]), float(vals[15])),
                        'uv_w0': 4096,
                        'uv_w1': 4096,
                    }
                else:
                    vals = struct.unpack_from('<12h', data, rec_off)
                    uv = (vals[8] / 4096.0, vals[9] / 4096.0)
                    extra = {
                        'pos_w': int(vals[3]),
                        'nrm_w': int(vals[7]),
                        'uv_w0': int(vals[10]),
                        'uv_w1': int(vals[11]),
                        'color_rgba': (255.0, 255.0, 255.0, 127.0),
                        'uv_extra': (1.0, 1.0),
                    }
                if target_format == 'kocred':
                    extra_k1 = {
                        'pos_w': 1.0,
                        'nrm_w': 1.0,
                        'color_rgba': extra.get('color_rgba', (255.0, 255.0, 255.0, 127.0)),
                        'uv_extra': extra.get('uv_extra', (1.0, 1.0)),
                    }
                    chunk_out += _pack_koc1_vertex_from_view(rec['pos'], rec['nrm'], uv=uv, extra=extra_k1)
                else:
                    extra_k2 = {
                        'pos_w': 4096,
                        'nrm_w': 4096,
                        'uv_w0': 4096,
                        'uv_w1': 4096,
                    }
                    chunk_out += _pack_koc2_vertex_from_view(rec['pos'], rec['nrm'], uv=uv, extra=extra_k2, position_scale=koc2_position_scale)
            cursor = block['end_offset']
        if cursor < ch['end']:
            chunk_out += data[cursor:ch['end']]
        chunk_out = bytearray(pad_to_alignment(bytes(chunk_out), 0x10))
        if len(chunk_out) < 0x70:
            chunk_out.extend(b'\x00' * (0x70 - len(chunk_out)))
        chunk_size = len(chunk_out)
        struct.pack_into('<I', chunk_out, 0x00, chunk_size)
        if chunk_size < 0x70:
            raise ValueError('Converted chunk is smaller than the expected 0x70-byte header.')
        low24 = (chunk_size - 0x70) // 0x10
        if len(chunk_out) >= 0x54:
            struct.pack_into('<I', chunk_out, 0x50, 0x60000000 | (low24 & 0x00FFFFFF))
        out += chunk_out

    tail = data[len(data) - tail_len:] if tail_len > 0 else b''
    out += tail

    meta = {
        'source_format': source_format,
        'target_format': target_format,
        'source_scale': source_scale,
        'target_scale': koc2_position_scale if target_format == 'koc2' else None,
        'chunks': len(chunks),
        'blocks': len(blocks),
        'vertices': sum(int(b.get('vertex_count', 0)) for b in blocks),
    }
    return bytes(out), meta



def normalize_vec3(x: float, y: float, z: float):
    length = math.sqrt(x * x + y * y + z * z)
    if length > 1e-8:
        return (x / length, y / length, z / length)
    return (0.0, 0.0, 1.0)


def lerp_vec3(a, b, t: float):
    return (
        a[0] + (b[0] - a[0]) * t,
        a[1] + (b[1] - a[1]) * t,
        a[2] + (b[2] - a[2]) * t,
    )


def vsub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def vcross(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def vdot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def find_signature_positions(data: bytes, signature: bytes = SIGNATURE):
    positions = []
    start = 0
    while True:
        idx = data.find(signature, start)
        if idx < 0:
            break
        positions.append(idx)
        start = idx + 1
    return positions


def parse_chunks(data: bytes):
    if is_draw_header(data):
        parse_draw_stream(data)
        return [dict(index=0, offset=0, size=len(data), end=len(data))], 0
    chunks = []
    off = 0
    idx = 0
    while off + 4 <= len(data):
        size = int.from_bytes(data[off:off + 4], "little")
        if size <= 0 or off + size > len(data):
            break
        chunks.append({
            "index": idx,
            "offset": off,
            "size": size,
            "end": off + size,
        })
        off += size
        idx += 1
    return chunks, len(data) - off


def chunk_for_offset(chunks, offset: int):
    for ch in chunks:
        if ch["offset"] <= offset < ch["end"]:
            return ch
    return None


def is_probable_vertex_record(vals):
    return vals[3] == 4096 and vals[7] == 4096 and vals[10] == 4096 and vals[11] == 4096 and any(vals[:3])


def detect_vertex_format(data: bytes, blocks):
    if is_draw_header(data):
        packets = parse_draw_stream(data)
        return 'kocred' if packets and packets[0].encoding == 'float32' else 'koc2'
    if not blocks:
        return "koc2"
    sample_limit = min(8, len(blocks))
    red_score = 0
    koc2_score = 0
    for block in blocks[:sample_limit]:
        off = block["vertex_offset"]
        if off + KOC2_VERTEX_STRIDE <= len(data):
            vals16 = struct.unpack_from("<12h", data, off)
            if vals16[3] == 4096 and vals16[7] == 4096 and vals16[10] == 4096 and vals16[11] == 4096:
                koc2_score += 1
        if off + KOCRED_VERTEX_STRIDE <= len(data):
            valsf = struct.unpack_from("<16f", data, off)
            xyz_ok = all(abs(v) < 10000 and v == v for v in valsf[:3])
            w_ok = abs(valsf[3] - 1.0) < 0.01 or abs(valsf[3]) < 0.01
            nw_ok = abs(valsf[7] - 1.0) < 0.01 or abs(valsf[7]) < 0.01
            uv_ok = all(v == v and abs(v) < 10000 for v in valsf[12:14])
            if xyz_ok and w_ok and nw_ok and uv_ok:
                red_score += 1
    return "kocred" if red_score > koc2_score else "koc2"


def detect_koc2_position_scale(data: bytes, blocks):
    if not blocks:
        return KOC2_POSITION_SCALE_DEFAULT

    max_abs_xyz = 0
    sample_blocks = blocks[: min(12, len(blocks))]
    for block in sample_blocks:
        count = min(int(block.get("vertex_count", 0)), 64)
        base = int(block.get("vertex_offset", 0))
        for i in range(count):
            off = base + i * KOC2_VERTEX_STRIDE
            if off + KOC2_VERTEX_STRIDE > len(data):
                break
            try:
                vals = struct.unpack_from("<12h", data, off)
            except Exception:
                break
            max_abs_xyz = max(max_abs_xyz, abs(vals[0]), abs(vals[1]), abs(vals[2]))

    if 0 < max_abs_xyz <= KOC2_POSITION_SCALE_THRESHOLD:
        return KOC2_POSITION_SCALE_SMALL
    return KOC2_POSITION_SCALE_DEFAULT


def parse_vertex_record(data: bytes, offset: int, vertex_format: str = "koc2", koc2_position_scale: float = KOC2_POSITION_SCALE_DEFAULT):
    if vertex_format == "kocred":
        vals = struct.unpack_from("<16f", data, offset)
        # invert Y and Z per user request
        pos = (vals[0], -vals[1], -vals[2])
        nrm = normalize_vec3(vals[4], -vals[5], -vals[6])
        return {"raw": vals, "pos": pos, "nrm": nrm}

    vals = struct.unpack_from("<12h", data, offset)
    pos = (
        vals[0] / koc2_position_scale,
        -(vals[1] / koc2_position_scale),
        -(vals[2] / koc2_position_scale),
    )
    nrm = normalize_vec3(
        vals[4] / KOC2_NORMAL_SCALE,
        -(vals[5] / KOC2_NORMAL_SCALE),
        -(vals[6] / KOC2_NORMAL_SCALE),
    )
    return {"raw": vals, "pos": pos, "nrm": nrm}


def parse_vertex_block_header(data: bytes, sig_offset: int):
    """Parse the 0x3C-byte vertex block header that precedes the VIF signature.

    Current working layout for KOC1/KOC2 blocks:
    - header start = sig_offset - 0x2D
    - vertex records start at header + 0x3C
    - 0x18-0x1F = render/material key candidate
    - 0x28       = vertex count
    - 0x3A       = payload units (KOC2: count*3, KOC1: count*4)
    - 0x3B       = format marker (0x6D KOC2 / 0x6C KOC1)

    The 0x18-0x1F field is preserved verbatim during conversion and surfaced in the
    viewer so texture binding can be added later without re-reversing the block layout.
    """
    header_offset = sig_offset - 0x2D
    if header_offset < 0 or header_offset + 0x3C > len(data):
        return None
    header = data[header_offset:header_offset + 0x3C]
    render_key = header[0x18:0x20]
    return {
        'header_offset': header_offset,
        'header_size': 0x3C,
        'header_bytes': header,
        'flags_00_03': header[0x00:0x04],
        'render_key': render_key,
        'render_key_hex': render_key.hex(' ').upper(),
        'vertex_count_field': header[0x28],
        'payload_units': header[0x3A],
        'format_marker': header[0x3B],
    }


def annotate_block_render_keys(blocks):
    key_order = []
    key_to_index = {}
    for block in blocks:
        hdr = block.get('header') or {}
        key = hdr.get('render_key', b'')
        if not key:
            block['render_key_index'] = None
            block['render_key_guess'] = None
            continue
        if key not in key_to_index:
            key_to_index[key] = len(key_order) + 1
            key_order.append(key)
        block['render_key_index'] = key_to_index[key]
        block['render_key_guess'] = key_to_index[key]
    return {
        'ordered_keys': key_order,
        'key_to_index': key_to_index,
    }


def find_vertex_blocks(data: bytes, vertex_format: str = "koc2"):
    if is_draw_header(data):
        blocks = viewer_blocks(data, parse_draw_stream(data))
        annotate_block_render_keys(blocks)
        return blocks
    positions = find_signature_positions(data)
    blocks = []
    stride = KOCRED_VERTEX_STRIDE if vertex_format == "kocred" else KOC2_VERTEX_STRIDE

    for i, sig_off in enumerate(positions):
        header = parse_vertex_block_header(data, sig_off)
        vstart = header['header_offset'] + header['header_size'] if header else sig_off + 15
        next_header_off = positions[i + 1] - 0x2D if i + 1 < len(positions) else len(data)
        next_chunk_start = next_header_off if next_header_off > vstart else len(data)
        count = int(header['vertex_count_field']) if header else (data[sig_off - 5] if sig_off >= 5 else 0)

        if count <= 0 or (vstart + count * stride) > len(data):
            count = 0
            off = vstart
            while off + stride <= next_chunk_start:
                try:
                    if vertex_format == "kocred":
                        valsf = struct.unpack_from("<16f", data, off)
                        xyz_ok = all(abs(v) < 10000 and v == v for v in valsf[:3])
                        w_ok = abs(valsf[3] - 1.0) < 0.01 or abs(valsf[3]) < 0.01
                        nw_ok = abs(valsf[7] - 1.0) < 0.01 or abs(valsf[7]) < 0.01
                        if not (xyz_ok and w_ok and nw_ok):
                            break
                    else:
                        vals = struct.unpack_from("<12h", data, off)
                        if not is_probable_vertex_record(vals):
                            break
                except Exception:
                    break
                count += 1
                off += stride
        else:
            off = vstart + count * stride

        block = {
            "index": i,
            "sig_offset": sig_off,
            "header_offset": header['header_offset'] if header else max(0, sig_off - 0x2D),
            "header_size": header['header_size'] if header else 0x3C,
            "vertex_offset": vstart,
            "vertex_count": count,
            "end_offset": off,
            "chunk_limit": next_chunk_start,
            "header": header,
            "render_key": header.get('render_key', b'') if header else b'',
            "render_key_hex": header.get('render_key_hex', '') if header else '',
            "payload_units": header.get('payload_units') if header else None,
            "format_marker": header.get('format_marker') if header else None,
        }
        blocks.append(block)

    annotate_block_render_keys(blocks)
    return blocks


def triangle_strip_faces(vertices):
    faces = []
    if len(vertices) < 3:
        return faces
    for i in range(len(vertices) - 2):
        a, b, c = i, i + 1, i + 2
        pa, pb, pc = vertices[a], vertices[b], vertices[c]
        if pa == pb or pb == pc or pa == pc:
            continue
        tri = (a, b, c) if (i % 2 == 0) else (b, a, c)
        ab = vsub(vertices[tri[1]], vertices[tri[0]])
        ac = vsub(vertices[tri[2]], vertices[tri[0]])
        n = vcross(ab, ac)
        if abs(n[0]) + abs(n[1]) + abs(n[2]) < 1e-8:
            continue
        faces.append(tri)
    return faces


def compute_smoothed_normals(vertices, faces):
    norms = [(0.0, 0.0, 0.0) for _ in vertices]
    for a, b, c in faces:
        pa, pb, pc = vertices[a], vertices[b], vertices[c]
        ab = vsub(pb, pa)
        ac = vsub(pc, pa)
        fn = vcross(ab, ac)
        norms[a] = (norms[a][0] + fn[0], norms[a][1] + fn[1], norms[a][2] + fn[2])
        norms[b] = (norms[b][0] + fn[0], norms[b][1] + fn[1], norms[b][2] + fn[2])
        norms[c] = (norms[c][0] + fn[0], norms[c][1] + fn[1], norms[c][2] + fn[2])
    return [normalize_vec3(-n[0], -n[1], -n[2]) for n in norms]

def compute_face_normals(vertices, faces):
    face_normals = []
    for a, b, c in faces:
        pa, pb, pc = vertices[a], vertices[b], vertices[c]
        ab = vsub(pb, pa)
        ac = vsub(pc, pa)
        fn = vcross(ab, ac)
        face_normals.append(normalize_vec3(-fn[0], -fn[1], -fn[2]))
    return face_normals


def smooth_normals_by_shared_position(vertices, normals, precision: int = 5):
    if not vertices or not normals:
        return normals
    pos_map = {}
    for i, v in enumerate(vertices):
        key = (round(v[0], precision), round(v[1], precision), round(v[2], precision))
        pos_map.setdefault(key, []).append(i)
    smoothed = list(normals)
    for idxs in pos_map.values():
        if len(idxs) < 2:
            continue
        nx = ny = nz = 0.0
        for i in idxs:
            n = smoothed[i]
            nx += n[0]
            ny += n[1]
            nz += n[2]
        nx, ny, nz = normalize_vec3(nx, ny, nz)
        for i in idxs:
            smoothed[i] = (nx, ny, nz)
    return smoothed



class FallbackViewport(tk.Frame):
    def __init__(self, master, reason: str):
        super().__init__(master, bg="#606060", highlightthickness=0)
        msg = (
            "Embedded OpenGL viewport unavailable.\n\n"
            "Install pyopengltk and PyOpenGL:\n"
            "pip install pyopengltk PyOpenGL\n\n"
            f"Reason:\n{reason}"
        )
        self.label = tk.Label(self, text=msg, justify="left", anchor="nw", bg="#606060", fg="#e0e0e0")
        self.label.pack(fill="both", expand=True, padx=16, pady=16)
    def queue_redraw(self):
        return None


if PYOPENGLTK_AVAILABLE and OPENGL_AVAILABLE:
    class EmbeddedViewport(OpenGLFrame):
        def __init__(self, master, viewer, **kwargs):
            self.viewer = viewer
            self.redraw_job = None
            self.closing = False
            super().__init__(master, **kwargs)
            try:
                self.animate = 0
            except Exception:
                pass

        def initgl(self):
            glClearColor(0.38, 0.38, 0.38, 1.0)
            glEnable(GL_DEPTH_TEST)
            glEnable(GL_NORMALIZE)
            glLightModeli(GL_LIGHT_MODEL_TWO_SIDE, GL_TRUE)
            glDepthFunc(GL_LEQUAL)
            glShadeModel(GL_SMOOTH)
            glEnable(GL_BLEND)
            glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
            glEnable(GL_LINE_SMOOTH)
            glEnable(GL_POINT_SMOOTH)
            glHint(GL_PERSPECTIVE_CORRECTION_HINT, GL_NICEST)
            self.viewer._opengl_ready = True
            self.viewer._setup_lights()

        def redraw(self):
            self.viewer._render_gl(self.winfo_width(), self.winfo_height())

        def tkExpose(self, event):
            self.queue_redraw()

        def tkResize(self, event):
            if (getattr(self,'width',None),getattr(self,'height',None))==(event.width,event.height):return
            self.width, self.height = event.width, event.height
            # Projection/viewport are set by _render_gl. Reinitialising all GL
            # state for each geometry-manager resize causes redundant work.
            self.queue_redraw()

        def queue_redraw(self):
            if not self.closing and self.redraw_job is None:
                # Let Tk paint labels and the scale before the next GL frame.
                self.redraw_job = self.after_idle(self._scheduled_redraw) if getattr(self.viewer,'animation_preview',False) else self.after(16,self._scheduled_redraw)

        def _scheduled_redraw(self):
            self.redraw_job = None
            if not self.closing and self.context_created and self.winfo_ismapped():
                self.tkMakeCurrent()
                self.redraw()
                self.tkSwapBuffers()

        def destroy(self):
            self.closing = True
            if self.redraw_job:
                self.after_cancel(self.redraw_job)
                self.redraw_job = None
            if self.cb:
                self.after_cancel(self.cb)
                self.cb = None
            # pyopengltk's Windows backend does not release its WGL context.
            context = getattr(self, '_OpenGLFrame__context', None)
            dc = getattr(self, '_OpenGLFrame__window', None)
            if os.name == 'nt' and context and dc:
                import ctypes
                from OpenGL.WGL import wglMakeCurrent, wglDeleteContext
                wglMakeCurrent(dc, context)
                if self.viewer and self.viewer._mesh_renderer:
                    self.viewer._mesh_renderer.release()
                wglMakeCurrent(0, 0)
                wglDeleteContext(context)
                release = ctypes.windll.user32.ReleaseDC
                release.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
                release(self.winfo_id(), dc)
            super().destroy()
else:
    EmbeddedViewport = None


class ModelViewerGUI(ModelTextureMixin):
    # Ordinary model views always display the game's allocated textures.
    # The dedicated Edit Mode viewport opts into its own editing workflow.
    texture_selection_enabled = False

    def __init__(self, root, archive_mode: bool = False, initial_title: str | None = None, compact_archive_ui: bool | None = None, embedded=False):
        self.root = root
        from koctool.ui.theme import install_theme
        install_theme(root)
        self.embedded = embedded
        self._init_textures()
        self._mesh_renderer = None
        if not embedded:
            self.root.withdraw()
            from koctool.ui.texture_display import enable_maximize
            enable_maximize(self.root)
            self.root.title("King of Colosseum Tool: Model Viewer")
            window_header(self.root,'Model Viewer')
            self.root.geometry("1180x760")
            self.root.configure(bg="#e8e8e8")
            self.root.protocol('WM_DELETE_WINDOW', self._close_viewer)

        self.archive_mode = bool(archive_mode)
        self.compact_archive_ui = bool(archive_mode) if compact_archive_ui is None else bool(compact_archive_ui)
        self.lock_title_to_archive = False

        self.file_paths = []
        self.archive_files = []
        self.current_archive = ""
        self.current_archive_file = None
        self.current_model_name = ""

        self.model_data = b""
        self.chunks = []
        self.blocks = []
        self.vertex_format = "koc2"
        self.geometry_cache = {}
        self.koc2_position_scale = KOC2_POSITION_SCALE_DEFAULT
        self.item_meta = {}
        self.visibility = {}
        self.block_iids = {}
        self.block_chunk_index = {}
        self.block_local_index = {}
        self.render_key_order = []
        self.render_key_to_index = {}

        self.zoom_level = 1.0
        self.min_zoom = 0.1
        self.max_zoom = 20.0
        self.zoom_step = 0.1
        self.rot_x = 18.0
        self.rot_y = -24.0
        self.pan_x = 0.0
        self.pan_y = 0.0
        self.distance = DEFAULT_MIN_DISTANCE
        self.scene_radius, self.scene_center = 1.0, (0.0, 0.0, 0.0)
        self._camera_initialized = False
        self.last_drag = None
        self.last_pan = None
        self._opengl_ready = False
        self.show_wireframe = False
        self.show_vertices = False
        self.show_normals = False
        self.use_lighting = True
        self.use_culling = False
        self.show_surface_edges = False
        self.use_smooth_shading = True
        self.smooth_strength = 1.0
        self.ambient_light = 0.42
        self._destroy_binding = self.root.bind('<Destroy>', self._release_tk_variables, add='+')

        if embedded:
            self._setup_preview_ui()
            return
        self.setup_ui()
        self._bind_keys()
        self._update_title(initial_title)
        if archive_mode:
            self._set_archive_ui_mode(bool(self.compact_archive_ui))

    def dispose(self):
        if getattr(self, '_disposed', False):
            return
        self._disposed = True
        self._costume_cancel.set()
        if getattr(self, '_archive_load_cancel', None):
            self._archive_load_cancel.set()
        self._cancel_auto_texture()
        self.texture_jobs.close()
        # A parent can destroy this host before its own disposal callback.
        if self.root.winfo_exists():
            self.root.unbind('<Destroy>', self._destroy_binding)
        for name, value in list(vars(self).items()):
            if isinstance(value, tk.Variable):
                setattr(self, name, None)
        self.component_sources.clear()

    def copy_view_from(self, viewer):
        self.visibility = dict(viewer.visibility)
        self._sync_visibility_to_tree()
        for name in ('rot_x', 'rot_y', 'pan_x', 'pan_y', 'zoom_level', 'show_wireframe',
                     'show_vertices', 'show_normals', 'use_lighting', 'use_smooth_shading', 'smooth_strength', 'ambient_light'):
            setattr(self, name, getattr(viewer, name))
        if not self.texture_selection_enabled and viewer.texture_selection_enabled:
            self._sync_view_menu_checks()
            self.queue_redraw()
            return
        self._cancel_auto_texture()
        self.texture_images = dict(viewer.texture_images)
        self.texture_metadata = dict(viewer.texture_metadata)
        self.texture_assignments = dict(viewer.texture_assignments)
        self.texture_serial = viewer.texture_serial
        self._auto_texture_labels = set(viewer._auto_texture_labels)
        self._selected_set_name = viewer._selected_set_name
        self._sync_costume_controls()
        if hasattr(self, 'texture_choices'):
            self.texture_choices.configure(values=['No texture'] + list(self.texture_images))
        self.texture_choice.set(viewer.texture_choice.get())
        if viewer.texture_target.get() in self._texture_keys:
            self.texture_target.set(viewer.texture_target.get())
        self.texture_status.set(viewer.texture_status.get())
        for name in ('texture_enabled', 'texture_flip_v', 'texture_ps2_alpha', 'texture_auto'):
            getattr(self, name).set(getattr(viewer, name).get())
        self._sync_view_menu_checks()
        self._texture_changed()
        if not self.texture_assignments:
            self._auto_texture_started = None
            self.auto_assign_texture()

    def _close_viewer(self):
        self.root.withdraw()
        self.root.destroy()

    def _release_tk_variables(self, event):
        if event.widget is self.root:
            self._costume_cancel.set()
            if getattr(self, '_archive_load_cancel', None):
                self._archive_load_cancel.set()
            self._cancel_auto_texture()
            for name, value in list(vars(self).items()):
                if isinstance(value, tk.Variable):
                    setattr(self, name, None)
            self.component_sources.clear()
            if hasattr(self, 'view_widget'):
                self.view_widget.viewer = None

    def _setup_preview_ui(self):
        from koctool.viewers.ArchivePreview import icon_button, Tooltip
        self.status_var = tk.StringVar(self.root)
        toolbar = ttk.Frame(self.root)
        toolbar.pack(fill='x', pady=(0, 5))
        icon_button(toolbar, '\u21ba', 'Reset camera', self.zoom_reset).pack(side='left')
        icon_button(toolbar, '\u2212', 'Zoom out', self.zoom_out).pack(side='left')
        icon_button(toolbar, '+', 'Zoom in', self.zoom_in).pack(side='left')
        self.wireframe_var = tk.BooleanVar(self.root)
        ttk.Checkbutton(toolbar, text='Edges', variable=self.wireframe_var,
                        command=self.toggle_wireframe).pack(side='left', padx=4)
        from koctool.ui.status_bar import StatusBar
        self.status_frame = StatusBar(self.root, textvariable=self.status_var)
        self.status_frame.pack(side='bottom', fill='x')
        from koctool.model.parts import build_parts_panel
        split = ttk.Panedwindow(self.root, orient='horizontal')
        split.pack(fill='both', expand=True)
        self.viewport_container = ttk.Frame(split, width=400, height=300)
        split.add(self.viewport_container, weight=1)
        panel = build_parts_panel(self, split)
        split.add(panel, weight=0)
        self.viewport_container.pack_propagate(False)
        self.scene_radius, self.scene_center = 1.0, (0.0, 0.0, 0.0)
        self._build_viewport()
        Tooltip(self.view_widget, 'Drag to rotate; right-drag to pan; scroll to zoom')

    def load_preview_scene(self, scene):
        self.embedded_textures = scene.get('embedded_textures', ())
        for key, value in scene.items():
            setattr(self, key, value)
        self._texture_model_changed()
        if scene.get('embedded_textures'):
            self._textures_loaded(scene['embedded_textures'])
            self._auto_texture_labels.update(self.texture_images)
        if 'automatic_result' in scene and self.texture_auto.get():
            self._load_automatic_result(scene['automatic_result'])
        self._populate_model_tree()
        self.auto_assign_texture()
        self._list_costumes()
        self.zoom_reset()

    def setup_ui(self):
        self.menubar = tk.Menu(self.root)
        self.root.config(menu=self.menubar)

        self.file_menu = tk.Menu(self.menubar, tearoff=0)
        self.menubar.add_cascade(label="File", menu=self.file_menu)
        self.file_menu.add_command(label="Exit", command=self._close_viewer)

        self.tools_menu = tk.Menu(self.menubar, tearoff=0)
        self.menubar.add_cascade(label="Tools", menu=self.tools_menu)
        self.tools_menu.add_command(label="Convert Model File...", command=self.convert_model_file)

        self.view_menu = tk.Menu(self.menubar, tearoff=0)
        self.menubar.add_cascade(label="View", menu=self.view_menu)
        self.wireframe_var = tk.BooleanVar(value=self.show_wireframe)
        self.vertices_var = tk.BooleanVar(value=self.show_vertices)
        self.normals_var = tk.BooleanVar(value=self.show_normals)
        self.view_menu.add_checkbutton(label="Wireframe", variable=self.wireframe_var, command=self.toggle_wireframe)
        self.view_menu.add_checkbutton(label="Vertices", variable=self.vertices_var, command=self.toggle_vertices)
        self.view_menu.add_checkbutton(label="Normals", variable=self.normals_var, command=self.toggle_normals)
        self.view_menu.add_separator()
        self.view_menu.add_command(label="Reset Camera", command=self.zoom_reset)
        self.view_menu.add_command(label="Reset Model Visibility", command=self.reset_model_visibility)

        main_container = tk.Frame(self.root, bg="#f0f0f0")
        main_container.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        main_container.grid_rowconfigure(0, weight=1)
        main_container.grid_columnconfigure(0, weight=0, minsize=5)
        main_container.grid_columnconfigure(1, weight=1)
        main_container.grid_columnconfigure(2, weight=0, minsize=5)

        self.file_list_frame = tk.Frame(main_container, relief=tk.FLAT)
        self.file_list_frame.grid(row=0, column=0, sticky='ns')
        file_list_inner = tk.Frame(self.file_list_frame, bg='#f0f0f0')
        file_list_inner.pack(fill=tk.BOTH, expand=True, padx=1, pady=1)
        tk.Label(file_list_inner, text="Files", bg='#f0f0f0', fg='#333', font=('Segoe UI', 9), anchor=tk.W).pack(side=tk.TOP, fill=tk.X, padx=3, pady=1)
        list_scroll_frame = tk.Frame(file_list_inner, bg='#f0f0f0', bd=0, highlightthickness=1, highlightbackground='#000000', highlightcolor='#000000')
        list_scroll_frame.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=5, pady=0)
        scrollbar = tk.Scrollbar(list_scroll_frame)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.file_listbox = tk.Listbox(list_scroll_frame, yscrollcommand=scrollbar.set, bg='#ffffff', fg='#333', font=('Segoe UI', 9), selectmode=tk.SINGLE, relief=tk.FLAT, highlightthickness=0, activestyle='none', borderwidth=0)
        self.file_listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.config(command=self.file_listbox.yview)
        self.file_listbox.bind('<<ListboxSelect>>', self.on_file_select)
        self.file_listbox.bind('<Button-1>', lambda _e: self.file_listbox.focus_set())
        for seq in ('<Up>', '<Down>', '<Prior>', '<Next>', '<Home>', '<End>'):
            self.file_listbox.bind(seq, self._on_file_list_nav)

        self.main_content = tk.Frame(main_container, bg='#808080')
        self.main_content.grid(row=0, column=1, sticky='nsew')
        self.shortcuts_bar = ttk.Frame(self.main_content, padding=(8, 4))
        self.shortcuts_bar.pack(side=tk.TOP, fill=tk.X)
        self.shortcuts_var = tk.StringVar()
        self.shortcuts_label = ttk.Label(self.shortcuts_bar, textvariable=self.shortcuts_var, anchor='w')
        self.shortcuts_label.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.viewport_container = tk.Frame(self.main_content, bg='#606060', highlightthickness=0)
        self.viewport_container.pack(fill=tk.BOTH, expand=True)
        self._build_viewport()

        self.controls_bar = ttk.Frame(self.main_content, padding=(8, 4))
        self.controls_bar.pack(side=tk.BOTTOM, fill=tk.X)
        self.controls_bar.columnconfigure(1,weight=1)
        self.controls_bar.columnconfigure(3,weight=1)
        ttk.Label(self.controls_bar, text='Smooth Strength').grid(row=0,column=0,padx=(0,8))
        self.smooth_strength_var = tk.DoubleVar(value=self.smooth_strength)
        self.smooth_strength_slider = tk.Scale(
            self.controls_bar, from_=0.0, to=1.0, resolution=0.01, orient=tk.HORIZONTAL,
            variable=self.smooth_strength_var, showvalue=1, length=170,
            command=self.on_smooth_strength_changed, bg=ttk.Style(self.root).lookup('TFrame','background'), highlightthickness=0
        )
        self.smooth_strength_slider.grid(row=0,column=1,sticky='ew',padx=(0,12))

        ttk.Label(self.controls_bar, text='Ambient Light').grid(row=0,column=2,padx=(0,8))
        self.ambient_light_var = tk.DoubleVar(value=self.ambient_light)
        self.ambient_light_slider = tk.Scale(
            self.controls_bar, from_=0.0, to=1.0, resolution=0.01, orient=tk.HORIZONTAL,
            variable=self.ambient_light_var, showvalue=1, length=170,
            command=self.on_ambient_light_changed, bg=ttk.Style(self.root).lookup('TFrame','background'), highlightthickness=0
        )
        self.ambient_light_slider.grid(row=0,column=3,sticky='ew')

        self.sidebar = tk.Frame(main_container, bg='#f0f0f0', relief=tk.FLAT, bd=1, width=540)
        self.sidebar.grid(row=0, column=2, sticky='ns')
        self.sidebar.grid_propagate(False)

        info_frame = tk.Frame(self.sidebar, bg='#f0f0f0')
        info_frame.pack(side=tk.TOP, fill=tk.X, padx=10, pady=10)
        self.model_name_var = tk.StringVar(value="Model: -")
        self.format_var = tk.StringVar(value="Format: -")
        self.chunk_var = tk.StringVar(value="Chunks: 0")
        self.block_var = tk.StringVar(value="Vertex Blocks: 0")
        self.vertex_var = tk.StringVar(value="Vertices: 0")
        self.material_key_var = tk.StringVar(value="Render Keys: 0")
        for var in (self.model_name_var, self.format_var, self.chunk_var, self.block_var, self.vertex_var, self.material_key_var):
            tk.Label(info_frame, textvariable=var, bg='#f0f0f0', fg='#333', font=('Segoe UI', 9), anchor=tk.W).pack(side=tk.TOP, fill=tk.X)

        separator = tk.Frame(self.sidebar, bg='#ccc', height=1)
        separator.pack(side=tk.TOP, fill=tk.X, pady=10)

        from koctool.model.parts import build_parts_panel
        build_parts_panel(self, self.sidebar).pack(fill='both', expand=True, padx=5, pady=5)

        from koctool.ui.status_bar import StatusBar
        from koctool.ui.theme import zoom_controls
        self.status_var = tk.StringVar(value="Ready")
        self.status_right_var = tk.StringVar(value="")
        self.status_frame = StatusBar(self.root, textvariable=self.status_var, rightvariable=self.status_right_var)
        self.status_frame.pack(fill=tk.X, side=tk.BOTTOM)
        self.status_left, self.status_right = self.status_frame.left, self.status_frame.right
        self.zoom_toolbar = ttk.Frame(self.main_content, padding=(8, 4))
        self.zoom_toolbar.pack(side='top', fill='x', before=self.main_content.pack_slaves()[0])
        ttk.Label(self.zoom_toolbar, text='Zoom').pack(side='left')
        zoom, buttons = zoom_controls(self.zoom_toolbar, self.zoom_out, self.zoom_reset, self.zoom_in)
        zoom.pack(side='left')
        self.zoom_out_btn, self.zoom_reset_btn, self.zoom_in_btn = buttons
        self._sync_view_menu_checks()
        self._update_shortcuts_label()

    def _build_viewport(self):
        for child in self.viewport_container.winfo_children():
            child.destroy()
        if EmbeddedViewport is None:
            reason = PYOPENGLTK_IMPORT_ERROR or OPENGL_IMPORT_ERROR or 'pyopengltk / PyOpenGL not available'
            self.view_widget = FallbackViewport(self.viewport_container, reason)
        else:
            self.view_widget = EmbeddedViewport(self.viewport_container, self, width=640, height=480)
        self.view_widget.pack(fill='both', expand=True)
        for widget in (self.view_widget,):
            widget.bind('<ButtonPress-1>', self._start_rotate)
            widget.bind('<B1-Motion>', self._drag_rotate)
            widget.bind('<ButtonRelease-1>', self._end_rotate)
            widget.bind('<ButtonPress-3>', self._start_pan)
            widget.bind('<B3-Motion>', self._drag_pan)
            widget.bind('<ButtonRelease-3>', self._end_pan)
            widget.bind('<MouseWheel>', self.on_mouse_wheel)
            widget.bind('<Button-4>', self.on_mouse_wheel)
            widget.bind('<Button-5>', self.on_mouse_wheel)
            widget.bind('<Button-1>', lambda e: (self._start_rotate(e), self.root.focus_set()))

    def _bind_keys(self):
        self.root.bind('w', lambda _e: self.toggle_wireframe())
        self.root.bind('W', lambda _e: self.toggle_wireframe())
        self.root.bind('v', lambda _e: self.toggle_vertices())
        self.root.bind('V', lambda _e: self.toggle_vertices())
        self.root.bind('n', lambda _e: self.toggle_normals())
        self.root.bind('N', lambda _e: self.toggle_normals())
        self.root.bind('r', lambda _e: self.zoom_reset())
        self.root.bind('R', lambda _e: self.zoom_reset())

    def _sync_view_menu_checks(self):
        try:
            self.wireframe_var.set(self.show_wireframe)
            self.vertices_var.set(self.show_vertices)
            self.normals_var.set(self.show_normals)
        except Exception:
            pass

    def _update_shortcuts_label(self):
        self.shortcuts_var.set(
            'Shortcuts: W Wireframe | V Vertices | N Normals | R Reset Camera'
        )

    def _setup_lights(self):
        if not self._opengl_ready:
            return
        glLightfv(GL_LIGHT0, GL_POSITION, (0.55, 0.85, 1.35, 0.0))
        glLightfv(GL_LIGHT0, GL_DIFFUSE, (0.72, 0.72, 0.72, 1.0))
        amb = max(0.0, min(1.0, float(getattr(self, 'ambient_light', 0.42))))
        glLightfv(GL_LIGHT0, GL_AMBIENT, (amb, amb, amb, 1.0))
        glLightfv(GL_LIGHT0, GL_SPECULAR, (0.03, 0.03, 0.03, 1.0))
        glMaterialfv(GL_FRONT_AND_BACK, GL_AMBIENT_AND_DIFFUSE, (0.76, 0.76, 0.78, 1.0))
        glMaterialfv(GL_FRONT_AND_BACK, GL_SPECULAR, (0.02, 0.02, 0.02, 1.0))
        glMaterialf(GL_FRONT_AND_BACK, GL_SHININESS, 4.0)

    def _run_file_dialog_modal(self, dialog_func, **kwargs):
        if 'parent' not in kwargs or kwargs.get('parent') is None:
            kwargs['parent'] = self.root

        to_disable = []
        seen = set()
        for w in [getattr(self, 'root', None), getattr(self, 'window', None), getattr(self, 'parent_window', None), getattr(self, 'parent', None), getattr(self, 'master', None)]:
            try:
                if w is None:
                    continue
                tl = w.winfo_toplevel()
                if str(tl) not in seen and tl.winfo_exists():
                    seen.add(str(tl))
                    to_disable.append(tl)
            except Exception:
                pass

        disabled = []
        try:
            for tl in to_disable:
                try:
                    tl.attributes('-disabled', True)
                    disabled.append(tl)
                except Exception:
                    pass
            result = dialog_func(**kwargs)
        finally:
            for tl in disabled:
                try:
                    tl.attributes('-disabled', False)
                except Exception:
                    pass
            try:
                self.root.focus_force()
            except Exception:
                pass
        return result

    def _center_dialog(self, dialog, min_width: int = 0, min_height: int = 0):
        try:
            dialog.update_idletasks()
            width = max(dialog.winfo_reqwidth(), min_width)
            height = max(dialog.winfo_reqheight(), min_height)
            root_x = self.root.winfo_rootx()
            root_y = self.root.winfo_rooty()
            root_w = self.root.winfo_width()
            root_h = self.root.winfo_height()
            x = root_x + max((root_w - width) // 2, 0)
            y = root_y + max((root_h - height) // 2, 0)
            dialog.geometry(f'{width}x{height}+{x}+{y}')
        except Exception:
            pass

    def _detect_model_format_for_file(self, data: bytes) -> tuple[str, float, list, list]:
        initial_blocks = find_vertex_blocks(data, 'koc2')
        fmt = detect_vertex_format(data, initial_blocks)
        blocks = find_vertex_blocks(data, fmt)
        chunks, _tail = parse_chunks(data)
        scale = detect_koc2_position_scale(data, blocks) if fmt == 'koc2' else KOC2_POSITION_SCALE_DEFAULT
        return fmt, scale, chunks, blocks

    def show_model_conversion_settings_dialog(self, file_path: str, data: bytes):
        source_format, source_scale, chunks, blocks = self._detect_model_format_for_file(data)
        dialog = tk.Toplevel(self.root)
        dialog.withdraw()
        dialog.title('Model Conversion Settings')
        window_header(dialog,'Model Conversion Settings')
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.resizable(False, False)

        result = {}
        source_label = 'KOC1' if source_format == 'kocred' else 'KOC2'
        default_target = 'koc2' if source_format == 'kocred' else 'kocred'
        target_var = tk.StringVar(value=default_target)
        scale_var = tk.StringVar(value=str(int(source_scale if source_format == 'koc2' else KOC2_POSITION_SCALE_DEFAULT)))

        info_frame = ttk.LabelFrame(dialog, text='Model Information', padding=12)
        info_frame.pack(fill=tk.X, padx=10, pady=(10, 6))
        ttk.Label(info_frame, text=f'File: {os.path.basename(file_path)}', anchor='w').pack(fill=tk.X)
        ttk.Label(info_frame, text=f'Source Format: {source_label}', anchor='w').pack(fill=tk.X)
        ttk.Label(info_frame, text=f'Chunks: {len(chunks)}', anchor='w').pack(fill=tk.X)
        ttk.Label(info_frame, text=f'Vertex Blocks: {len(blocks)}', anchor='w').pack(fill=tk.X)
        ttk.Label(info_frame, text=f'Vertices: {sum(int(b.get("vertex_count", 0)) for b in blocks)}', anchor='w').pack(fill=tk.X)

        format_frame = ttk.LabelFrame(dialog, text='Target Format', padding=12)
        format_frame.pack(fill=tk.X, padx=10, pady=6)
        ttk.Radiobutton(format_frame, text='KOC1 (float / 0x40 stride)', variable=target_var, value='kocred').pack(anchor=tk.W)
        ttk.Radiobutton(format_frame, text='KOC2 (fixed-point / 0x18 stride)', variable=target_var, value='koc2').pack(anchor=tk.W)

        koc2_frame = ttk.LabelFrame(dialog, text='KOC2 Settings', padding=12)
        koc2_frame.pack(fill=tk.X, padx=10, pady=6)
        ttk.Label(koc2_frame, text='XYZ Scale').grid(row=0, column=0, sticky='w')
        scale_combo = ttk.Combobox(koc2_frame, textvariable=scale_var, state='readonly', width=12, values=('4096', '16'))
        scale_combo.grid(row=0, column=1, sticky='w', padx=(10, 0))
        ttk.Label(koc2_frame, text='4096 = standard KOC2, 16 = small-scale KOC2').grid(row=1, column=0, columnspan=2, sticky='w', pady=(6, 0))

        def _update_state(*_args):
            state = 'readonly' if target_var.get() == 'koc2' else 'disabled'
            try:
                scale_combo.configure(state=state)
            except Exception:
                pass

        target_var.trace_add('write', _update_state)
        _update_state()


        def _confirm():
            try:
                scale_value = float(scale_var.get())
            except Exception:
                scale_value = KOC2_POSITION_SCALE_DEFAULT
            result.update({
                'target_format': target_var.get(),
                'koc2_position_scale': KOC2_POSITION_SCALE_SMALL if abs(scale_value - 16.0) < 0.1 else KOC2_POSITION_SCALE_DEFAULT,
                'source_format': source_format,
            })
            dialog.destroy()

        dialog_actions(dialog,primary=('Convert',_confirm),cancel=('Cancel',dialog.destroy))
        dialog.bind('<Escape>',lambda event:dialog.destroy())

        self._center_dialog(dialog, min_width=420, min_height=320)
        show_centered(dialog)
        dialog.wait_window()
        return result or None

    def convert_model_file(self):
        mdl_path = self._run_file_dialog_modal(
            filedialog.askopenfilename,
            title='Select Model File',
            filetypes=[('Model files', '*.mdl'), ('All files', '*.*')]
        )
        if not mdl_path:
            return

        try:
            with open(mdl_path, 'rb') as f:
                src_data = f.read()
        except Exception as e:
            messagebox.showerror('Error', f'Failed to read model file: {e}')
            return

        try:
            settings = self.show_model_conversion_settings_dialog(mdl_path, src_data)
            if not settings:
                return
            out_data, meta = convert_model_bytes(
                src_data,
                settings.get('target_format', 'koc2'),
                settings.get('koc2_position_scale', KOC2_POSITION_SCALE_DEFAULT),
            )
        except Exception as e:
            messagebox.showerror('Error', f'Failed to convert model file: {e}')
            return

        base_name = os.path.splitext(os.path.basename(mdl_path))[0]
        suffix = '_KOC1' if meta.get('target_format') == 'kocred' else '_KOC2'
        save_path = self._run_file_dialog_modal(
            filedialog.asksaveasfilename,
            title='Export Model File',
            defaultextension='.mdl',
            initialfile=f'{base_name}{suffix}.mdl',
            filetypes=[('Model files', '*.mdl'), ('All files', '*.*')]
        )
        if not save_path:
            return

        try:
            with open(save_path, 'wb') as f:
                f.write(out_data)
            target_label = 'KOC1' if meta.get('target_format') == 'kocred' else 'KOC2'
            self.status_var.set(f'Converted to {target_label}: {os.path.basename(save_path)}')
            messagebox.showinfo('Success', f'Model converted successfully to {target_label}.\n\nSaved to:\n{save_path}')
        except Exception as e:
            messagebox.showerror('Error', f'Failed to save converted model: {e}')

    def _update_title(self, name=None):
        base = 'King of Colosseum Tool: Model Viewer'
        if self.lock_title_to_archive:
            arch = self.current_archive or 'Archive'
            self.root.title(f'{base} - {arch}')
            return
        self.root.title(f'{base} - {name}' if name else base)

    def _set_archive_ui_mode(self, enabled: bool):
        try:
            if enabled:
                self.file_list_frame.grid_remove()
            else:
                self.file_list_frame.grid()
        except Exception:
            pass
        self._set_file_menu_visible(not enabled)

    def _set_file_menu_visible(self, visible: bool):
        try:
            end = self.menubar.index('end')
        except Exception:
            end = None
        if not visible:
            try:
                if end is not None:
                    for i in range(end, -1, -1):
                        if self.menubar.type(i) == 'cascade' and self.menubar.entrycget(i, 'label') == 'File':
                            self.menubar.delete(i)
                            break
            except Exception:
                pass
            return
        try:
            has_file = False
            if end is not None:
                for i in range(end, -1, -1):
                    if self.menubar.type(i) == 'cascade' and self.menubar.entrycget(i, 'label') == 'File':
                        has_file = True
                        break
            if not has_file:
                self.menubar.insert_cascade(0, label='File', menu=self.file_menu)
        except Exception:
            pass

    def on_file_select(self, _event):
        sel = self.file_listbox.curselection()
        if sel and self.archive_mode:
            self.load_archive_file(self.file_paths[sel[0]])

    def _on_file_list_nav(self, event):
        if not self.file_paths:
            return 'break'
        size = self.file_listbox.size()
        if size <= 0:
            return 'break'
        cur = self.file_listbox.curselection()
        idx = cur[0] if cur else 0
        keysym = getattr(event, 'keysym', '')
        if keysym == 'Up':
            idx = max(0, idx - 1)
        elif keysym == 'Down':
            idx = min(size - 1, idx + 1)
        elif keysym == 'Prior':
            idx = max(0, idx - 10)
        elif keysym == 'Next':
            idx = min(size - 1, idx + 10)
        elif keysym == 'Home':
            idx = 0
        elif keysym == 'End':
            idx = size - 1
        else:
            return None
        self.file_listbox.selection_clear(0, tk.END)
        self.file_listbox.selection_set(idx)
        self.file_listbox.activate(idx)
        self.file_listbox.see(idx)
        self.load_archive_file(self.file_paths[idx])
        return 'break'

    def load_archive_files_from_external(self, archive_files, archive_name: str = 'Archive'):
        self.archive_files = list(archive_files or [])
        self.archive_mode = True
        self.current_archive = archive_name or 'Archive'
        self.lock_title_to_archive = True
        try:
            self.file_list_frame.grid()
        except Exception:
            pass
        self._set_file_menu_visible(False)
        self._update_title(None)

        self.file_listbox.delete(0, tk.END)
        self.file_paths = []
        count = 0
        for f in self.archive_files:
            ext = (getattr(f, 'ext', '') or '').lower()
            oext = (getattr(f, 'original_ext', '') or '').lower()
            use_ext = ext if ext in ('.mdl', '.icn') else (oext if oext in ('.mdl', '.icn') else '')
            if not use_ext:
                continue
            count += 1
            display_name = getattr(f, 'filename', None) or f"file{format_file_id(getattr(f, 'index', count))}{use_ext}"
            if os.path.splitext(display_name)[1] == '':
                display_name += use_ext
            self.file_listbox.insert(tk.END, display_name)
            self.file_paths.append(f)
        if not self.file_paths:
            messagebox.showinfo('No Model Files', 'No .mdl files found in the provided archive.')
            return
        self.file_listbox.selection_set(0)
        self.load_archive_file(self.file_paths[0])
        self._update_title(self.current_archive)

    def load_archive_file(self, archive_file, prepared=None):
        try:
            self._set_archive_ui_mode(bool(getattr(self, 'compact_archive_ui', True)))
            if self.lock_title_to_archive:
                try:
                    self.file_list_frame.grid()
                except Exception:
                    pass
                self._set_file_menu_visible(False)

            from threading import Event
            pending = getattr(self, '_archive_load_cancel', None)
            if pending:
                pending.set()
            cancelled = self._archive_load_cancel = Event()
            self._cancel_auto_texture()
            display_name = getattr(archive_file, 'filename', None) or f"file{format_file_id(archive_file.index)}.mdl"
            def loaded(result):
                if cancelled.is_set():
                    return
                scene = result['scene']
                self.current_archive_file = archive_file
                self.current_model_name = display_name
                self.model_data = scene['model_data']
                self._parse_current_model(scene)
                self.status_var.set(display_name)
                if not self.lock_title_to_archive:
                    self._update_title(display_name)
            if prepared and 'scene' in prepared:
                loaded(prepared)
                return
            self.status_var.set(f'Loading {display_name}…')
            info = getattr(archive_file, 'asset_type', None)
            context = self.texture_source_index if self.texture_auto.get() else None
            related = self.related_texture_factory() if self.related_texture_factory else None
            args = (archive_file.data, archive_file.block_size, archive_file.uncomp_size, bool(archive_file.comp_flag),
                64 if info and info.format in ('koc1','draw-float32') else 128, False, info, context,
                (getattr(archive_file,'texture_source_index',None),)+getattr(archive_file,'texture_source_indices',()), related, cancelled, archive_file)
            def work():
                from koctool.viewers.ArchivePreview import prepare_preview
                return prepare_preview(*args)
            def failed(exc):
                if not cancelled.is_set():
                    self.status_var.set(f'Could not load {display_name}')
                    messagebox.showerror('Model Viewer',str(exc),parent=self.root.winfo_toplevel())
            from koctool.ui.viewer_loading import load_viewer
            load_viewer(self,display_name,work,loaded,failed,jobs=self.texture_jobs)
        except Exception as e:
            messagebox.showerror('Error', f'Failed to load model from archive: {e}')

    def _parse_current_model(self, scene=None):
        scene = scene or prepare_preview_scene(self.model_data)
        self.embedded_textures = scene.get('embedded_textures', ())
        for key, value in scene.items():
            setattr(self, key, value)
        self.render_key_order = []
        self.render_key_to_index = {}
        for block in self.blocks:
            key = block.get('render_key', b'')
            idx = block.get('render_key_index')
            if key and idx and idx > len(self.render_key_order):
                self.render_key_order.append(key)
                self.render_key_to_index[key] = idx
        self._texture_model_changed()
        if scene.get('embedded_textures'):
            self._textures_loaded(scene['embedded_textures'])
            self._auto_texture_labels.update(self.texture_images)
        if 'automatic_result' in scene and self.texture_auto.get():
            self._load_automatic_result(scene['automatic_result'])
        self._populate_model_tree()
        self._sync_visibility_to_tree()
        self._update_info_labels()
        self.auto_assign_texture()
        self._list_costumes()
        self._update_status_zoom()
        if not self._camera_initialized:
            self.zoom_reset(redraw=False)
            self._camera_initialized = True
        else:
            self.distance = max(self.distance, max(self.scene_radius * DEFAULT_CAMERA_MULTIPLIER, DEFAULT_MIN_DISTANCE))
        self.queue_redraw()

    def _build_geometry_cache(self):
        from koctool.model.model_render import build_geometry
        self.geometry_cache, self.scene_center, self.scene_radius = build_geometry(
            self.model_data, self.blocks, self.vertex_format, self.koc2_position_scale,
            drawing_flags=is_draw_header(self.model_data))

    def _sync_visibility_to_tree(self):
        for item in reversed(list(self.item_meta.keys())):
            self._refresh_item_text(item)

    def reset_model_visibility(self):
        from koctool.model.parts import set_all
        if not self.blocks:
            return
        set_all(self, True)
        self.status_var.set('Model visibility reset')

    def _populate_model_tree(self):
        from koctool.model.parts import populate_parts
        populate_parts(self)

    def _update_info_labels(self):
        self.model_name_var.set(f"Model: {self.current_model_name}")
        fmt = self.vertex_format
        if fmt == "kocred":
            fmt = "KOC1"
        elif fmt == "koc2":
            fmt = "KOC2"
        if self.vertex_format == "koc2":
            self.format_var.set(f"Format: {fmt} (XYZ / {int(self.koc2_position_scale)})")
        else:
            self.format_var.set(f"Format: {fmt}")
        self.chunk_var.set(f"Chunks: {len(self.chunks)}")
        self.block_var.set(f"Vertex Blocks: {len(self.blocks)}")
        self.vertex_var.set(f"Vertices: {sum(b['vertex_count'] for b in self.blocks)}")
        self.material_key_var.set(f"Render Keys: {len(self.render_key_order)}")
        self._update_status_zoom()

    def _update_status_zoom(self):
        if self.embedded:
            count = sum(b['vertex_count'] for b in self.blocks)
            self.status_var.set(f'{count:,} vertices | {len(self.blocks):,} strips | {self.zoom_level:.1f}x')
            return
        try:
            zoom_pct = int(round(self.zoom_level * 100))
        except Exception:
            zoom_pct = 100
        self.zoom_reset_btn.config(text=f"{zoom_pct}%")
        self.status_right_var.set(f"{len(self.blocks)} block(s)")

    def _on_tree_click(self, event):
        item = self.model_tree.identify_row(event.y)
        col = self.model_tree.identify_column(event.x)
        region = self.model_tree.identify_region(event.x, event.y)
        if not item:
            return None
        if col == '#1':
            self._toggle_item(item)
            return 'break'
        if region == 'tree':
            return None
        return None

    def _on_tree_space(self, _event):
        sel = self.model_tree.selection()
        if sel:
            self._toggle_item(sel[0])
            return 'break'
        return None

    def _toggle_item(self, item):
        from koctool.model.parts import toggle_part
        toggle_part(self, item)

    def _refresh_item_text(self, item):
        children = self.model_tree.get_children(item)
        partial = children and any(self.visibility[c] for c in children) and not all(self.tree_checks.states.get(c)==1 for c in children)
        self.tree_checks.set(item,-1 if partial else 1 if self.visibility.get(item,True) else 0)

    def _on_tree_select(self, _event):
        sel = self.model_tree.selection()
        if not sel:
            return
        item = sel[0]
        self.model_tree.see(item)
        meta = self.item_meta.get(item, {})
        if meta.get('type') == 'block':
            block = self.blocks[meta['index']]
            local_index = meta.get('local_index', block['index'])
            chunk_index = meta.get('chunk_index')
            render_key_hex = block.get('render_key_hex') or '--'
            render_key_index = block.get('render_key_index')
            render_text = f" | render key #{render_key_index} [{render_key_hex}]" if render_key_index else ""
            if chunk_index is not None:
                self.status_var.set(
                    f"Chunk {chunk_index + 1} | Vertex Block {local_index + 1} | sig 0x{block['sig_offset']:X} | start 0x{block['vertex_offset']:X} | vertices {block['vertex_count']}{render_text}"
                )
            else:
                self.status_var.set(
                    f"Vertex Block {local_index + 1} | sig 0x{block['sig_offset']:X} | start 0x{block['vertex_offset']:X} | vertices {block['vertex_count']}{render_text}"
                )
        elif meta.get('type') == 'part':
            material = self.materials.get(meta['key'])
            self.status_var.set(f"{meta['count']} surfaces" + (f" | {meta['role']} (remembered across models)" if meta.get('role') else ''))
            for label, key in self._texture_keys.items():
                if meta['key'] is not None and key == meta['key']:
                    self.texture_target.set(label)
                    self._texture_target_changed()
                    break
        elif meta.get('type') == 'section':
            self.status_var.set(meta['name'])

    def _start_rotate(self, event):
        self.last_drag = (event.x, event.y)

    def _drag_rotate(self, event):
        if not self.last_drag:
            return
        dx = event.x - self.last_drag[0]
        dy = event.y - self.last_drag[1]
        self.last_drag = (event.x, event.y)
        self.rot_y += dx * 0.6
        if not getattr(self,'horizontal_camera',False):self.rot_x += dy * 0.6
        self.queue_redraw()

    def _end_rotate(self, _event):
        self.last_drag = None

    def _start_pan(self, event):
        if getattr(self,'horizontal_camera',False):return
        self.last_pan = (event.x, event.y)

    def _drag_pan(self, event):
        if getattr(self,'horizontal_camera',False):return
        if not self.last_pan:
            return
        dx = event.x - self.last_pan[0]
        dy = event.y - self.last_pan[1]
        self.last_pan = (event.x, event.y)
        factor = max(self.scene_radius, 1.0) / 350.0
        self.pan_x += dx * factor
        self.pan_y -= dy * factor
        self.queue_redraw()

    def _end_pan(self, _event):
        self.last_pan = None

    def on_mouse_wheel(self, event):
        if getattr(event, 'num', None) == 4 or getattr(event, 'delta', 0) > 0:
            self.zoom_in()
        elif getattr(event, 'num', None) == 5 or getattr(event, 'delta', 0) < 0:
            self.zoom_out()

    def zoom_in(self):
        self.zoom_level = min(self.max_zoom, self.zoom_level + self.zoom_step)
        self._update_status_zoom()
        self.queue_redraw()

    def zoom_out(self):
        self.zoom_level = max(self.min_zoom, self.zoom_level - self.zoom_step)
        self._update_status_zoom()
        self.queue_redraw()

    def zoom_reset(self, redraw=True):
        self.zoom_level = 1.0
        self.pan_x = 0.0
        self.pan_y = 0.0
        self.rot_x = 18.0
        self.rot_y = -24.0
        self.distance = max(self.scene_radius * DEFAULT_CAMERA_MULTIPLIER, DEFAULT_MIN_DISTANCE) if hasattr(self, 'scene_radius') else DEFAULT_MIN_DISTANCE
        if self.embedded:
            aspect = max(0.1, self.view_widget.winfo_width() / max(1, self.view_widget.winfo_height()))
            self.distance = max(0.1, self.scene_radius * 3.6 / min(1.0, aspect))
        self._update_status_zoom()
        if redraw:
            self.queue_redraw()

    def toggle_wireframe(self):
        self.show_wireframe = not self.show_wireframe
        self._sync_view_menu_checks()
        self.queue_redraw()

    def toggle_vertices(self):
        self.show_vertices = not self.show_vertices
        self._sync_view_menu_checks()
        self.queue_redraw()

    def toggle_normals(self):
        self.show_normals = not self.show_normals
        self._sync_view_menu_checks()
        self.queue_redraw()

    def toggle_lighting(self):
        self.use_lighting = not self.use_lighting
        self._sync_view_menu_checks()
        self.queue_redraw()

    def toggle_surface_edges(self):
        self.show_surface_edges = not self.show_surface_edges
        self._sync_view_menu_checks()
        self.queue_redraw()

    def toggle_smooth_shading(self):
        self.use_smooth_shading = not self.use_smooth_shading
        self._sync_view_menu_checks()
        self.queue_redraw()

    def on_smooth_strength_changed(self, value):
        try:
            self.smooth_strength = max(0.0, min(1.0, float(value)))
        except Exception:
            self.smooth_strength = 1.0
        self.queue_redraw()

    def on_ambient_light_changed(self, value):
        try:
            self.ambient_light = max(0.0, min(1.0, float(value)))
        except Exception:
            self.ambient_light = 0.42
        if self._opengl_ready:
            try:
                self._setup_lights()
            except Exception:
                pass
        self.queue_redraw()

    def queue_redraw(self):
        try:
            self.view_widget.queue_redraw()
        except Exception:
            pass

    def _iter_visible_blocks(self):
        for block in self.blocks:
            bid = self.block_iids.get(block['index'], f"block_none_{block['index']}")
            meta = self.item_meta.get(bid, {})
            cid = f"chunk_{meta.get('chunk_index')}" if meta.get('chunk_index') is not None else None
            if not self.visibility.get(bid, True):
                continue
            if cid and not self.visibility.get(cid, True):
                continue
            yield block, self.geometry_cache.get(block['index'], {})

    def _fit_distance(self,width,height):
        return max(0.1,self.scene_radius*3.6/min(1.0,width/height))

    def _render_gl(self, width, height):
        if not self._opengl_ready:
            return
        width = max(int(width), 1)
        height = max(int(height), 1)
        self.distance = self._fit_distance(width,height)
        glViewport(0, 0, width, height)
        glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT)

        glMatrixMode(GL_PROJECTION)
        glLoadIdentity()
        eye = self.distance / self.zoom_level
        near = max(self.scene_radius * .001, eye - self.scene_radius * 1.5, .00001)
        far = max(near * 2, eye + self.scene_radius * 3)
        gluPerspective(45.0, float(width) / float(height), near, far)

        glMatrixMode(GL_MODELVIEW)
        glLoadIdentity()
        gluLookAt(0.0, 0.0, self.distance / self.zoom_level, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0)
        self._setup_lights()
        glTranslatef(self.pan_x, self.pan_y, 0.0)
        glRotatef(self.rot_x, 1.0, 0.0, 0.0)
        glRotatef(self.rot_y, 0.0, 1.0, 0.0)
        glTranslatef(-self.scene_center[0], -self.scene_center[1], -self.scene_center[2])

        if self.use_culling:
            glEnable(GL_CULL_FACE)
            glCullFace(GL_BACK)
        else:
            glDisable(GL_CULL_FACE)

        if self.use_lighting:
            glEnable(GL_LIGHTING)
            glEnable(GL_LIGHT0)
        else:
            glDisable(GL_LIGHTING)

        glShadeModel(GL_SMOOTH if self.use_smooth_shading else GL_FLAT)

        visible_blocks = list(self._iter_visible_blocks())
        if not visible_blocks:
            return

        if self._mesh_renderer is None:
            from koctool.model.model_render import MeshRenderer
            self._mesh_renderer = MeshRenderer()
        renderer = self._mesh_renderer
        renderer.prepare(self, visible_blocks)
        glPolygonMode(GL_FRONT_AND_BACK, GL_FILL)
        glColor3f(.76, .76, .78)
        edges = self.show_surface_edges or self.show_wireframe
        if edges:
            glEnable(GL_POLYGON_OFFSET_FILL)
            glPolygonOffset(1.0, 1.0)
        renderer.draw_surface()
        glDisable(GL_POLYGON_OFFSET_FILL)
        glDisable(GL_LIGHTING)
        if edges:
            glColor3f(.12, .12, .12)
            glLineWidth(1.0)
            renderer.draw('edges', GL_LINES)
        if self.show_vertices:
            glColor3f(1.0, .75, .2)
            glPointSize(3.0)
            renderer.draw('points', GL_POINTS)
        if self.show_normals:
            glColor3f(.35, .95, 1.0)
            glLineWidth(1.0)
            renderer.draw('normals', GL_LINES)


def prepare_preview_scene(data):
    """Build CPU geometry without creating Tk widgets or OpenGL resources."""
    if data[:4] == b'\x00\x00\x01\x00' or data[16:20] == b'\x00\x00\x01\x00':
        from koctool.model.icon_geometry import icon_preview_scene
        return icon_preview_scene(data)
    viewer = ModelViewerGUI.__new__(ModelViewerGUI)
    viewer.model_data = data
    if is_draw_header(data):
        packets = parse_draw_stream(data)
        viewer.blocks = viewer_blocks(data, packets)
        annotate_block_render_keys(viewer.blocks)
        viewer.vertex_format = 'kocred' if packets and packets[0].encoding == 'float32' else 'koc2'
        viewer.chunks = [dict(index=0, offset=0, size=len(data), end=len(data))]
    else:
        from koctool.model.wrapped_geometry import wrapped_viewer_data
        try:
            viewer.vertex_format, viewer.blocks, viewer.chunks = wrapped_viewer_data(data)
            annotate_block_render_keys(viewer.blocks)
        except ValueError:
            # Preserve the original viewer's support for additional legacy layouts.
            initial = find_vertex_blocks(data)
            viewer.vertex_format = detect_vertex_format(data, initial)
            viewer.blocks = initial if viewer.vertex_format == 'koc2' else find_vertex_blocks(data, viewer.vertex_format)
            viewer.chunks, _ = parse_chunks(data)
    if not viewer.blocks:
        raise ValueError('No supported geometry found in this model.')
    viewer.koc2_position_scale = detect_koc2_position_scale(data, viewer.blocks) if viewer.vertex_format == 'koc2' else KOC2_POSITION_SCALE_DEFAULT
    viewer._build_geometry_cache()
    return {key: getattr(viewer, key) for key in ('model_data', 'vertex_format', 'blocks', 'chunks',
            'koc2_position_scale', 'geometry_cache', 'scene_center', 'scene_radius')}


if __name__ == '__main__':
    root = tk.Tk()
    app = ModelViewerGUI(root)
    show_centered(root)
    root.mainloop()
