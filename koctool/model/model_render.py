"""Vectorised mesh preparation and context-owned OpenGL vertex buffers."""

import ctypes
import numpy as np


def unit_vectors(values):
    lengths = np.linalg.norm(values, axis=-1, keepdims=True)
    return np.divide(values, lengths, out=np.zeros_like(values), where=lengths > 1e-12)


def build_geometry(data, blocks, vertex_format, position_scale, *, drawing_flags=False):
    geometry, bounds = {}, []
    fields, dtype = (16, '<f4') if vertex_format == 'kocred' else (12, '<i2')
    for block in blocks:
        count = block['vertex_count']
        records = np.frombuffer(data, dtype=dtype, count=count * fields,
                                offset=block['vertex_offset']).reshape(count, fields).astype('float64')
        vertices = records[:, :3] * (1, -1, -1)
        weights = records[:, 3] if vertex_format == 'kocred' else records[:, 11] / 4096.0
        if vertex_format != 'kocred':
            vertices /= position_scale
        source = unit_vectors(records[:, 4:7] * (1, -1, -1))
        uvs = records[:, 12:14] if vertex_format == 'kocred' else records[:, 8:10] / 4096.0
        q = records[:, 14] if vertex_format == 'kocred' else records[:, 10] / 4096.0
        if not np.isfinite(vertices).all() or not np.isfinite(source).all() or not np.isfinite(uvs).all() or not np.isfinite(q).all():
            raise ValueError('Model contains non-finite coordinates or normals.')
        uvs = np.divide(uvs, q[:, None], out=uvs.copy(), where=np.abs(q[:, None]) > 1e-8)
        indices = np.arange(max(0, count - 2), dtype='int32')
        faces = np.column_stack((indices, indices + 1, indices + 2))
        faces[1::2, :2] = faces[1::2, 1::-1]
        cross = np.cross(vertices[faces[:, 1]] - vertices[faces[:, 0]], vertices[faces[:, 2]] - vertices[faces[:, 0]])
        keep = np.abs(cross).sum(axis=1) >= 1e-8
        if drawing_flags:
            # Only standalone DMA/VIF geometry uses the low bit as a drawing
            # flag. Wrapped wrestler MDLs contain fractional W values instead.
            words = np.frombuffer(data, dtype='<u4' if fields == 16 else '<u2', count=count * fields,
                                  offset=block['vertex_offset']).reshape(count, fields)
            keep &= (words[indices + 2, 3] & 1) == 0
        faces, cross = faces[keep], cross[keep]
        # Orient front faces consistently with the authored normals. Otherwise
        # two-sided lighting reverses those normals on inward-wound strips.
        reverse = np.einsum('ij,ij->i', cross, source[faces].sum(axis=1)) < 0
        faces[reverse, :2] = faces[reverse, 1::-1]
        cross[reverse] *= -1
        face_normals = unit_vectors(cross)
        fallback = np.zeros_like(vertices)
        for corner in range(3):
            np.add.at(fallback, faces[:, corner], cross)
        normals = np.where((np.linalg.norm(source, axis=1) > 1e-8)[:, None], source, unit_vectors(fallback))
        edges = np.sort(np.concatenate((faces[:, :2], faces[:, 1:], faces[:, (2, 0)])), axis=1)
        edges = np.unique(edges, axis=0)
        center = (0.0, 0.0, 0.0)
        if count:
            low, high = vertices.min(axis=0), vertices.max(axis=0)
            center = tuple((low + high) / 2)
            bounds.extend((low, high))
        geometry[block['index']] = dict(vertices=vertices.astype('float32'), normals=normals.astype('float32'),
                                        face_normals=face_normals.astype('float32'), faces=faces.tolist(),
                                        edges=edges, center=center, uvs=uvs.astype('float32'),
                                        skin_weights=weights.astype('float32'))
    if bounds:
        bounds = np.asarray(bounds)
        low, high = bounds.min(axis=0), bounds.max(axis=0)
        return geometry, tuple((low + high) / 2), max(0.001, float(np.linalg.norm(high - low)) / 2)
    return geometry, (0.0, 0.0, 0.0), 1.0


def surface_array(geometry, smooth=True, strength=1.0):
    arrays = []
    for geo in geometry:
        faces = np.asarray(geo['faces'], dtype='int32').reshape(-1, 3)
        if not len(faces):
            continue
        flat = np.repeat(geo['face_normals'], 3, axis=0)
        normals = geo['normals'][faces].reshape(-1, 3) if smooth else flat
        if smooth and strength < 1:
            normals = unit_vectors(flat * (1 - strength) + normals * strength)
        arrays.append(np.column_stack((geo['vertices'][faces].reshape(-1, 3), normals,
                                       geo['uvs'][faces].reshape(-1, 2))))
    return np.ascontiguousarray(np.concatenate(arrays) if arrays else np.empty((0, 8)), dtype='float32')


class MeshRenderer:
    def __init__(self):
        from OpenGL import GL
        self.gl = GL
        self.key = None
        self.buffers = {}
        self.source = None
        self.textures = {}
        self.texture_sources = {}
        self.materials = []
        self.dynamic_surfaces = {}

    def upload(self, name, array, *, dynamic=False):
        gl = self.gl
        array = np.ascontiguousarray(array, dtype='float32')
        existing=self.buffers.get(name)
        buffer=existing[0] if existing else int(gl.glGenBuffers(1))
        self.buffers[name]=(buffer,len(array))
        gl.glBindBuffer(gl.GL_ARRAY_BUFFER,buffer)
        if existing and existing[1]==len(array):
            gl.glBufferSubData(gl.GL_ARRAY_BUFFER,0,array.nbytes,array)
        else:gl.glBufferData(gl.GL_ARRAY_BUFFER,array.nbytes,array,gl.GL_DYNAMIC_DRAW if dynamic else gl.GL_STATIC_DRAW)
        gl.glBindBuffer(gl.GL_ARRAY_BUFFER, 0)

    def animated_surface(self,name,geometry,smooth,strength,flip):
        cached=self.dynamic_surfaces.get(name)
        if cached is None:
            offsets=np.cumsum([0,*[len(g['vertices']) for g in geometry]])
            faces=np.concatenate([np.asarray(g['faces'],dtype='int32').reshape(-1,3)+offset
                                  for g,offset in zip(geometry,offsets)]).reshape(-1)
            array=np.empty((len(faces),8),dtype='float32')
            array[:,6:]=np.concatenate([g['uvs'] for g in geometry])[faces]
            if flip:array[:,7]=1-array[:,7]
            cached=(faces,array);self.dynamic_surfaces[name]=cached
        faces,array=cached
        array[:,:3]=np.concatenate([g['vertices'] for g in geometry])[faces]
        if smooth:array[:,3:6]=np.concatenate([g['normals'] for g in geometry])[faces]
        if not smooth or strength<1:
            flat=np.repeat(np.concatenate([g['face_normals'] for g in geometry]),3,axis=0)
            array[:,3:6]=unit_vectors(flat*(1-strength)+array[:,3:6]*strength) if smooth else flat
        return array

    def prepare(self, viewer, visible):
        key = (id(viewer.geometry_cache), tuple(block['index'] for block, _ in visible),
               viewer.use_smooth_shading, float(viewer.smooth_strength), viewer.texture_flip_v.get(),
               tuple(viewer.texture_for_block(block) for block,_ in visible),
               viewer.show_wireframe or viewer.show_surface_edges,viewer.show_vertices,viewer.show_normals)
        if key == self.key:
            self.sync_textures(viewer)
            return
        dynamic=getattr(viewer,'animation_preview',False)
        # Retain buffers across posed frames with identical topology/materials.
        topology=(getattr(viewer,'animation_scene',None),key[1:])
        if not dynamic or getattr(self,'topology',None)!=topology:
            self.release(keep_textures=dynamic)
        else:self.materials.clear()
        self.topology=topology
        geometry = [geo for _, geo in visible]
        groups = {}
        for block, geo in visible:
            # Do not merge an untextured body surface into an earlier head
            # batch. Complete Edit Mode models preserve their component order.
            component = block.get('component') if getattr(viewer,'composite',False) else None
            groups.setdefault((component,viewer.texture_for_block(block)), []).append(geo)
        for index, ((component,label), items) in enumerate(groups.items()):
            name = f'surface{index}'
            if dynamic:
                array=self.animated_surface(name,items,viewer.use_smooth_shading,viewer.smooth_strength,viewer.texture_flip_v.get())
            else:
                array=surface_array(items,viewer.use_smooth_shading,viewer.smooth_strength)
                if viewer.texture_flip_v.get():array[:,7]=1-array[:,7]
            self.upload(name, array,dynamic=dynamic)
            self.materials.append((name, label))
            if label and label in viewer.texture_images and label not in self.textures:
                self.upload_texture(label, viewer)
        if geometry:
            if viewer.show_wireframe or viewer.show_surface_edges:
                self.upload('edges',np.concatenate([g['vertices'][g['edges']].reshape(-1,3) for g in geometry]),dynamic=dynamic)
            if viewer.show_vertices:self.upload('points',np.concatenate([g['vertices'] for g in geometry]),dynamic=dynamic)
            if viewer.show_normals:
                lines=[np.stack((g['vertices'],g['vertices']+g['normals']*viewer.scene_radius*.03),axis=1).reshape(-1,3) for g in geometry]
                self.upload('normals',np.concatenate(lines),dynamic=dynamic)
        self.sync_textures(viewer)
        self.key = key
        self.source = viewer.geometry_cache

    def sync_textures(self,viewer):
        for _,label in self.materials:
            if not label or label not in viewer.texture_images:continue
            source,ps2=viewer.texture_images[label]
            signature=(source,ps2,viewer.texture_ps2_alpha.get(),getattr(viewer,'texture_ignore_all',False))
            if self.texture_sources.get(label)==signature:continue
            if label in self.textures:self.gl.glDeleteTextures([self.textures.pop(label)])
            self.upload_texture(label,viewer)

    def upload_texture(self, label, viewer):
        from koctool.ui.texture_display import display_rgba
        gl = self.gl
        source, ps2 = viewer.texture_images[label]
        self.texture_sources[label]=(source,ps2,viewer.texture_ps2_alpha.get(),getattr(viewer,'texture_ignore_all',False))
        image = display_rgba(source, ignore_ps2=ps2 and not viewer.texture_ps2_alpha.get(),
            ignore_all=getattr(viewer,'texture_ignore_all',False))
        maximum = int(gl.glGetIntegerv(gl.GL_MAX_TEXTURE_SIZE))
        if image.width > maximum or image.height > maximum:
            image.thumbnail((maximum, maximum))
        # Game ST coordinates address the first stored image row at T=0.
        # Upload in storage order, as v2 does; Flip V is an explicit override.
        texture = int(gl.glGenTextures(1))
        self.textures[label] = texture
        gl.glBindTexture(gl.GL_TEXTURE_2D, texture)
        gl.glPixelStorei(gl.GL_UNPACK_ALIGNMENT, 1)
        gl.glTexParameteri(gl.GL_TEXTURE_2D, gl.GL_TEXTURE_MIN_FILTER, gl.GL_LINEAR)
        gl.glTexParameteri(gl.GL_TEXTURE_2D, gl.GL_TEXTURE_MAG_FILTER, gl.GL_NEAREST)
        gl.glTexParameteri(gl.GL_TEXTURE_2D, gl.GL_TEXTURE_WRAP_S, gl.GL_REPEAT)
        gl.glTexParameteri(gl.GL_TEXTURE_2D, gl.GL_TEXTURE_WRAP_T, gl.GL_REPEAT)
        gl.glTexImage2D(gl.GL_TEXTURE_2D, 0, gl.GL_RGBA, image.width, image.height, 0,
                        gl.GL_RGBA, gl.GL_UNSIGNED_BYTE, image.tobytes())
        gl.glBindTexture(gl.GL_TEXTURE_2D, 0)

    def draw_surface(self):
        gl = self.gl
        for name, label in self.materials:
            textured = label in self.textures
            if textured:
                gl.glEnable(gl.GL_TEXTURE_2D)
                gl.glEnable(gl.GL_ALPHA_TEST)
                gl.glAlphaFunc(gl.GL_GREATER, 0.01)
                gl.glBindTexture(gl.GL_TEXTURE_2D, self.textures[label])
                gl.glTexEnvi(gl.GL_TEXTURE_ENV, gl.GL_TEXTURE_ENV_MODE, gl.GL_MODULATE)
            color = (1., 1., 1., 1.) if textured else (.76, .76, .78, 1.)
            gl.glColor4f(*color)
            gl.glMaterialfv(gl.GL_FRONT_AND_BACK, gl.GL_AMBIENT_AND_DIFFUSE, color)
            self.draw(name, gl.GL_TRIANGLES, lit=True, textured=textured)
            gl.glDisable(gl.GL_TEXTURE_2D)
            gl.glDisable(gl.GL_ALPHA_TEST)
        gl.glBindTexture(gl.GL_TEXTURE_2D, 0)

    def draw(self, name, mode, lit=False, textured=False):
        if name not in self.buffers:
            return
        gl = self.gl
        buffer, count = self.buffers[name]
        gl.glBindBuffer(gl.GL_ARRAY_BUFFER, buffer)
        gl.glEnableClientState(gl.GL_VERTEX_ARRAY)
        try:
            gl.glVertexPointer(3, gl.GL_FLOAT, 32 if lit else 12, ctypes.c_void_p(0))
            if lit:
                gl.glEnableClientState(gl.GL_NORMAL_ARRAY)
                gl.glNormalPointer(gl.GL_FLOAT, 32, ctypes.c_void_p(12))
            if textured:
                gl.glEnableClientState(gl.GL_TEXTURE_COORD_ARRAY)
                gl.glTexCoordPointer(2, gl.GL_FLOAT, 32, ctypes.c_void_p(24))
            gl.glDrawArrays(mode, 0, count)
        finally:
            gl.glDisableClientState(gl.GL_TEXTURE_COORD_ARRAY)
            gl.glDisableClientState(gl.GL_NORMAL_ARRAY)
            gl.glDisableClientState(gl.GL_VERTEX_ARRAY)
            gl.glBindBuffer(gl.GL_ARRAY_BUFFER, 0)

    def release(self, *, keep_textures=False):
        for buffer, _ in self.buffers.values():
            self.gl.glDeleteBuffers(1, [buffer])
        self.buffers.clear()
        self.dynamic_surfaces.clear()
        if not keep_textures:
            if self.textures:self.gl.glDeleteTextures(list(self.textures.values()))
            self.textures.clear()
            self.texture_sources.clear()
        self.materials.clear()
        self.key = None
        self.source = None
