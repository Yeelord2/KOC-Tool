"""Adapt a validated memory-card icon to the original model viewport."""
import numpy as np
from koctool.codecs.save_icon import parse_icon
from koctool.model.model_render import unit_vectors


def icon_preview_scene(data):
    icon = parse_icon(data)
    vertices = icon.positions(0)
    faces = np.arange(len(vertices), dtype='int32').reshape(-1, 3)
    cross = np.cross(vertices[faces[:, 1]] - vertices[faces[:, 0]],
                     vertices[faces[:, 2]] - vertices[faces[:, 0]])
    edges = np.unique(np.sort(np.concatenate((faces[:, :2], faces[:, 1:], faces[:, (2, 0)])), axis=1), axis=0)
    lower, upper = vertices.min(axis=0), vertices.max(axis=0)
    center = tuple((lower + upper) / 2)
    block = dict(index=0, sig_offset=icon.wrapper, header_offset=icon.wrapper,
                 vertex_offset=icon.wrapper+20, vertex_count=len(vertices), render_key=b'icon',
                 render_key_index=1, render_key_hex='Embedded icon texture')
    geometry = dict(vertices=vertices, normals=unit_vectors(icon.normals), uvs=icon.uv,
                    faces=faces.tolist(), face_normals=unit_vectors(cross), edges=edges, center=center)
    return dict(model_data=data, vertex_format='PS2 save icon (pose 0)', blocks=[block],
                chunks=[dict(index=0, offset=0, size=len(data), end=len(data))],
                geometry_cache={0: geometry}, scene_center=center,
                scene_radius=max(.001, float(np.linalg.norm(upper-lower))/2),
                koc2_position_scale=4096., embedded_textures=[('Save icon texture', icon.image, False, {'embedded':True})])
