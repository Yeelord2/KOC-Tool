# -*- coding: utf-8 -*-
"""
modules/tm2.py

TIM2/TM2 decoding + encoding utilities extracted from KOCTextureViewer_NEW.py.

ALL TIM2 functions (swizzle/unswizzle, CLUT handling, format decode/encode, TM2 builder)
live in here. NO UI code.
"""

import functools
import io
import struct
import numpy as np
from PIL import Image


# ---------------------------------------------------------------------------
# Cached GS address layouts. Each depends only on (width, height); arrays are
# read-only so callers cannot corrupt the shared cache.
# ---------------------------------------------------------------------------

def _frozen(array):
    if array.size and array.max() < 2 ** 31:
        array = array.astype(np.int32)
    array.flags.writeable = False
    return array


@functools.lru_cache(maxsize=32)
def _psmt8_offsets(width, height):
    """Swizzled PSMT8 byte offset of every linear pixel y*width+x."""
    y, x = np.divmod(np.arange(width * height, dtype=np.int64), width)
    block = (y & ~15) * width + (x & ~15) * 2
    swap = (((y + 2) >> 2) & 1) * 4
    row = (((y & ~3) >> 1) + (y & 1)) & 7
    return _frozen(block + row * width * 2 + ((x + swap) & 7) * 4 + ((y >> 1) & 1) + ((x >> 2) & 2))


@functools.lru_cache(maxsize=32)
def _psmt4_layout(width, height):
    """Victor Suba type-1 PSMT4 byte position and nibble shift of every linear pixel."""
    y, x = np.divmod(np.arange(width * height, dtype=np.int64), width)
    pages_horz = (width + 127) // 128
    page_number = (y // 128) * pages_horz + (x // 128)
    page_location = (page_number // pages_horz) * 32 * width * 2 + (page_number % pages_horz) * 64 * 4
    loc_x, loc_y = x & 0x7f, y & 0x7f
    block_location = ((loc_x & ~0x1f) >> 1) * width + (loc_y & ~0xf) * 2
    swap_selector = (((y + 2) >> 2) & 1) * 4
    pos_y = (((y & ~3) >> 1) + (y & 1)) & 7
    column_location = pos_y * width * 2 + ((x + swap_selector) & 7) * 4
    position = page_location + block_location + column_location + ((x >> 3) & 3)
    shift = (((y >> 1) & 1) * 4).astype(np.uint8)
    shift.flags.writeable = False
    return _frozen(position), shift


def _last_writers(targets):
    """Indices into targets of the final write for each distinct target (sequential semantics)."""
    order = np.argsort(targets, kind='stable')
    ordered = targets[order]
    last = np.ones(len(ordered), dtype=bool)
    last[:-1] = ordered[1:] != ordered[:-1]
    return order[last]


@functools.lru_cache(maxsize=32)
def _psmt4_swizzle_plan(width, height):
    """Source pixels whose write survives in swizzle_psmt4_type1, with targets."""
    position, shift = _psmt4_layout(width, height)
    size = width * height // 2
    source = np.flatnonzero(position < size)
    keys = position[source].astype(np.int64) * 2 + (shift[source] >> 2)
    keep = source[_last_writers(keys)]
    keep.flags.writeable = False
    return keep, position[keep], shift[keep]


def _byte_array(values):
    if isinstance(values, (bytes, bytearray, memoryview)):
        return np.frombuffer(values, dtype=np.uint8)
    return np.asarray(values, dtype=np.int64) & 0xFF

if __package__:
    from koctool.codecs.koc_assets import parse_texture, convert_texture_bytes, index4_palette_to_gs, index4_palette_from_gs
else:
    from koctool.codecs.koc_assets import parse_texture, convert_texture_bytes, index4_palette_to_gs, index4_palette_from_gs

def detect_extension(data, default_ext=".bin"):
    """Detect file extension from data"""
    try:
        if data[:5] == b'\xFFTIM2' or data[:4] == b'TIM2':
            return ".tm2"
        sign = data[:4].decode("utf-8", errors="ignore")
        if sign == "IECS":
            return ".hd"
        from koctool.archive.file_types import detect_asset
        detected=detect_asset(data)
        if detected.family=='text':return detected.extension
    except:
        pass
    return default_ext

class TM2Codec:
    def _read_tim2_stream(self, f, source_name='<stream>'):
        """Read TIM2 from an already-open binary stream positioned at start."""
        images = []
        # Read TIM2 header
        magic = f.read(4)
        if magic != b'TIM2':
            raise ValueError("Not a valid TIM2 file")

        version = struct.unpack('B', f.read(1))[0]
        format_type = struct.unpack('B', f.read(1))[0]
        picture_count = struct.unpack('<H', f.read(2))[0]
        f.read(8)  # Skip reserved

        # Process each picture
        # First picture header always starts at 0x80
        f.seek(0x80)

        for pic_num in range(picture_count):
            pic_start = f.tell()

            # Read picture header
            total_size = struct.unpack('<I', f.read(4))[0]
            clut_size = struct.unpack('<I', f.read(4))[0]
            image_size = struct.unpack('<I', f.read(4))[0]
            tim2_header_size = struct.unpack('<H', f.read(2))[0]
            color_count = struct.unpack('<H', f.read(2))[0]
            picture_format = struct.unpack('B', f.read(1))[0]
            mipmap_count = struct.unpack('B', f.read(1))[0]
            clut_type = struct.unpack('B', f.read(1))[0]
            image_type = struct.unpack('B', f.read(1))[0]
            width = struct.unpack('<H', f.read(2))[0]
            height = struct.unpack('<H', f.read(2))[0]
            tex0 = struct.unpack('<I', f.read(4))[0] if tim2_header_size >= 0x1C else 0
            tex1 = struct.unpack('<I', f.read(4))[0] if tim2_header_size >= 0x20 else 0

            # Skip to end of picture header (header is tim2_header_size bytes)
            f.seek(pic_start)
            source_header = f.read(tim2_header_size)
            if len(source_header) != tim2_header_size or tim2_header_size < 48:
                raise ValueError('Truncated or invalid TIM2 picture header')

            # TIM2 data order: IMAGE data comes FIRST, then CLUT data
            # This is the standard PS2 TIM2 format
            image_data = f.read(image_size)
            if len(image_data) < image_size:
                raise ValueError('Truncated TIM2 image payload')

            clut_data = None
            if clut_size > 0:
                clut_data = f.read(clut_size)
                if len(clut_data) < clut_size:
                    raise ValueError('Truncated TIM2 palette')

            # Use one storage decision for both decoding and the UI. KOC UI
            # pictures also use type 5 with a full 8-bit payload/256-colour CLUT.
            mode_name = self.classify_storage_mode(clut_size, image_size, width, height, clut_type, image_type)
            if mode_name == 'INDEX4':
                # Both viewers apply transparency options to native PS2 alpha.
                result = self.convert_psmt4(image_data, clut_data, width, height,
                                            image_type, clut_type, alpha_scale=False)
            elif mode_name == 'INDEX8':
                result = self.convert_psmt8(image_data, clut_data, width, height,
                                            image_type, clut_type)
            else:
                result = self.convert_to_image(
                    image_data, clut_data, width, height,
                    picture_format, clut_type, image_type)

            # Handle both old return format (just image) and new format (image, palette)
            if isinstance(result, tuple):
                pil_image, palette = result
            else:
                pil_image = result
                palette = None

            # If the decoder reduced the logical palette (e.g. 32-entry CLUT with 16 real colours),
            # reflect that in the reported colour count so UI + exports match.
            try:
                if palette and isinstance(palette, (list, tuple)):
                    if isinstance(color_count, int) and color_count > 0 and len(palette) > 0 and color_count > len(palette):
                        color_count = len(palette)
            except Exception:
                pass

            images.append({
            'width': width,
            'height': height,
            'storage_mode': mode_name,
            # NOTE: keep 'format' for backward-compat in TextureViewer, but it is now a MODE STRING.
            'format': mode_name,
            'format_name': {
                "INDEX4": "PSMT4",
                "INDEX8": "PSMT8",
                "RGBA32": "PSMCT32"
            }.get(mode_name, "Unknown"),
            'raw_picture_format': picture_format,
            'image_size': image_size,
            'clut_size': clut_size,
            'color_count': color_count,
            'clut_type': clut_type,
            'image_type': image_type,
            'raw_image_data': image_data,
            'raw_clut_data': clut_data,
            'source_tex0': tex0,
            'source_tex1': tex1,
            'source_picture_header': source_header,
            'source_file_version': (version, format_type),
            'pil_image': pil_image,
            'palette': palette
        })

            # File pointer is already positioned correctly after reading image and CLUT data
            # Next picture header starts immediately after CLUT data (no seeking needed)
        return images

    def read_tim2_bytes(self, data: bytes, source_name: str = '<buffer>'):
        """Read TIM2 from bytes."""
        f = io.BytesIO(data)
        return self._read_tim2_stream(f, source_name=source_name)

    def read_tim2_file(self, filename):
        """Read TIM2 from file path."""
        with open(filename, 'rb') as f:
            return self._read_tim2_stream(f, source_name=filename)

    def get_format_name(self, format_value, image_size=None, clut_size=None, width=None, height=None):
        """Get human-readable format name, with fallback to auto-detection."""
        format_names = {
            0: "PSMCT32",
            1: "PSMT8",
            2: "PSMT4",
            3: "PSMCT24",
            4: "PSMCT16"
        }

        # If format value is in our known list, use it
        if format_value in format_names:
            return format_names[format_value]

        # Otherwise, auto-detect based on image size
        if clut_size and clut_size > 0:
            # Has CLUT, so it's indexed format
            if image_size == width * height:
                return "PSMT8"
            elif image_size == width * height // 2:
                return "PSMT4"
        else:
            # No CLUT, so it's direct color format
            if image_size == width * height * 4:
                return "PSMCT32"
            elif image_size == width * height * 3:
                return "PSMCT24"
            elif image_size == width * height * 2:
                return "PSMCT16"

        return f"Unknown ({format_value})"

    def classify_storage_mode(self, clut_size, image_size, width, height, clut_type, image_type):
        """Classify pixel depth from payload sizes, then the image type.

        Returns one of: 'INDEX4', 'INDEX8', 'RGBA32'
        This intentionally does NOT look at the 0x90 picture_format byte at all.
        """
        # No CLUT => direct color (your builder supports 32-bit direct color)
        if not clut_size or clut_size <= 0:
            return "RGBA32"

        # Exact payload size takes precedence over overloaded type bytes.
        # A 512x256 image occupying 131072 bytes cannot be packed 4-bit.
        if width and height and image_size is not None:
            if image_size == (width * height) // 2:
                return "INDEX4"
            if image_size == (width * height):
                return "INDEX8"

        if image_type in (0x04, 0x09):
            return "INDEX4"
        if image_type in (0x05, 0x0A, 0x0B):
            return "INDEX8"

        # Last resort: treat as indexed 8-bit
        return "INDEX8"

    def convert_to_image(self, image_data, clut_data, width, height, format, clut_type, image_type):
        """Convert raw TIM2 data to PIL Image with proper format handling."""
        # IMPORTANT: The picture_format byte is unreliable in some TIM2 files
        # Always auto-detect format based on image size and CLUT presence
        if clut_data and len(clut_data) > 0:
            # Has CLUT, so it's indexed format
            if len(image_data) == width * height:
                format = 1  # PSMT8 (8-bit indexed)
            elif len(image_data) == width * height // 2:
                format = 2  # PSMT4 (4-bit indexed)
        else:
            # No CLUT, so it's direct color format
            if len(image_data) == width * height * 4:
                format = 0  # PSMCT32
            elif len(image_data) == width * height * 3:
                format = 3  # PSMCT24
            elif len(image_data) == width * height * 2:
                format = 4  # PSMCT16

        if format == 0:  # PSMCT32
            return self.convert_psmct32(image_data, width, height)
        elif format == 1:  # PSMT8
            return self.convert_psmt8(image_data, clut_data, width, height, image_type, clut_type)
        elif format == 2:  # PSMT4
            return self.convert_psmt4(image_data, clut_data, width, height, image_type, clut_type)
        elif format == 3:  # PSMCT24
            return self.convert_psmct24(image_data, width, height)
        elif format == 4:  # PSMCT16
            return self.convert_psmct16(image_data, width, height)
        else:
            raise ValueError(f"Unsupported format: {format}")

    def deswizzle_psmt8(self, data, width, height):
        """Deswizzle PSMT8 image data using PS2 GS memory layout."""
        source = np.frombuffer(data, dtype=np.uint8)
        output = np.zeros(len(data), dtype=np.uint8)
        if width <= 0 or height <= 0:
            return bytearray(output)
        # GS address of every linear pixel, cached per size. Padding/missing
        # bytes remain zero.
        count = min(width * height, len(data))
        offsets = _psmt8_offsets(int(width), int(height))[:count]
        valid = offsets < len(data)
        if valid.all():
            output[:count] = source[offsets]
        else:
            output[np.flatnonzero(valid)] = source[offsets[valid]]
        return bytearray(output)

    def deswizzle_psmt4(self, data, width, height):
        """Deswizzle PSMT4 image data using 8x8 pixel tile pattern.
        PSMT4 uses 8x8 pixel tiles (4x8 bytes) arranged in column-major order,
        with bytes within tiles in row-major order."""
        output = bytearray(len(data))
        byte_width = width // 2  # 2 pixels per byte

        tile_width = 4   # 8 pixels = 4 bytes
        tile_height = 8  # 8 pixels

        tiles_per_row = byte_width // tile_width
        tiles_per_col = height // tile_height

        for y in range(height):
            for x in range(byte_width):
                # Which tile?
                tile_x = x // tile_width
                tile_y = y // tile_height

                # Position within tile
                in_tile_x = x % tile_width
                in_tile_y = y % tile_height

                # Tiles arranged in COLUMN-major order
                tile_index = tile_x * tiles_per_col + tile_y

                # Bytes within tile in ROW-major order
                swizzle_offset = tile_index * (tile_width * tile_height) + in_tile_y * tile_width + in_tile_x
                linear_offset = y * byte_width + x

                if swizzle_offset < len(data) and linear_offset < len(output):
                    output[linear_offset] = data[swizzle_offset]

        return output

    def deswizzle_psmt4_type1(self, texture_data, width, height):
        """Unswizzle PS2 PSMT4 texture data using Victor Suba's Type 1 page-based algorithm.
        This is the correct algorithm for most PSMT4 textures."""
        output = bytearray(width * height // 2)
        if width <= 0 or height <= 0:
            return output
        nibbles, valid = self._psmt4_type1_indices(texture_data, width, height)
        if len(nibbles) % 2 and valid[-1]:
            # The per-pixel original wrote past the packed buffer here.
            raise IndexError('bytearray index out of range')
        pairs = len(output)
        output[:] = (nibbles[0:2 * pairs:2] | (nibbles[1:2 * pairs:2] << 4)).tobytes()
        return output

    @staticmethod
    def _psmt4_type1_indices(texture_data, width, height):
        """Linear 4-bit index per pixel (0 where the source is short) and the read mask."""
        position, shift = _psmt4_layout(int(width), int(height))
        source = _byte_array(texture_data)
        valid = position < len(source)
        nibbles = np.zeros(len(position), dtype=np.uint8)
        if valid.all():
            nibbles[:] = (source[position] >> shift) & 0xF
        else:
            nibbles[valid] = (source[position[valid]] >> shift[valid]) & 0xF
        return nibbles, valid

    def swizzle_psmt4_type1(self, linear_packed, width, height):
        """Swizzle PS2 PSMT4 packed indices into Victor Suba Type 1 page-based layout.

        IMPORTANT: On-disc PSMT4 is packed 4bpp (width*height/2 bytes). KOC samples like file1482.tm2
        store image_size=0x2000 for 128x128, so this function MUST return width*height/2 bytes.
        """
        width = int(width); height = int(height)
        out = bytearray(width * height // 2)
        if width <= 0 or height <= 0 or not out:
            return out
        # Pixels whose write survives (last writer per byte nibble), cached per size.
        sources, positions, shifts = _psmt4_swizzle_plan(width, height)
        packed = _byte_array(linear_packed)
        byte_index = sources >> 1
        values = np.zeros(len(sources), dtype=np.int64)
        present = byte_index < len(packed)
        values[present] = packed[byte_index[present]]
        pixels = np.where(sources & 1, (values >> 4) & 0xF, values & 0xF).astype(np.uint8)
        result = np.zeros(len(out), dtype=np.uint8)
        low = shifts == 0
        result[positions[low]] = pixels[low]
        result[positions[~low]] |= pixels[~low] << 4
        out[:] = result.tobytes()
        return out

    def deswizzle_csm2_clut(self, clut_data, color_count):
        """Deswizzle CLUT with CSM2 pattern (0-7, 16-23, 8-15, 24-31 blocks)."""
        if len(clut_data) < color_count * 4:
            # Pad with black colors if data is insufficient
            clut_data = clut_data + b'\x00' * (color_count * 4 - len(clut_data))

        clut = []
        for i in range(0, len(clut_data), 4):
            r = clut_data[i]
            g = clut_data[i + 1]
            b = clut_data[i + 2]
            a = clut_data[i + 3]
            clut.append((r, g, b, a))

        # Apply CSM2 deswizzle pattern
        deswizzled_clut = [None] * len(clut)
        for i in range(0, len(clut), 32):
            block = clut[i:i+32]
            if len(block) == 32:
                deswizzled_clut[i:i+8] = block[0:8]
                deswizzled_clut[i+8:i+16] = block[16:24]
                deswizzled_clut[i+16:i+24] = block[8:16]
                deswizzled_clut[i+24:i+32] = block[24:32]
            else:
                deswizzled_clut[i:i+len(block)] = block

        # Fill any None values with black
        for i in range(len(deswizzled_clut)):
            if deswizzled_clut[i] is None:
                deswizzled_clut[i] = (0, 0, 0, 255)

        return deswizzled_clut

    def convert_psmt8(self, image_data, clut_data, width, height, image_type, clut_type):
        """Convert PSMT8 to RGBA (8-bit indexed with RGBA palette, little-endian)."""
        # Parse CLUT (palette) - each entry is RGBA in little-endian
        clut = []
        for i in range(0, len(clut_data), 4):
            r = clut_data[i]
            g = clut_data[i + 1]
            b = clut_data[i + 2]
            a = clut_data[i + 3]
            # PS2 TIM2 uses full 0-255 alpha range
            clut.append((r, g, b, a))

        # Handle CLUT with CSM2 pattern if needed
        # CSM2 is indicated by lower 2 bits being 3
        if (clut_type & 0x3) == 3:  # CSM2
            # Re-parse for CSM2 deswizzling
            clut_temp = []
            for i in range(0, len(clut_data), 4):
                r = clut_data[i]
                g = clut_data[i + 1]
                b = clut_data[i + 2]
                a = clut_data[i + 3]
                clut_temp.append((r, g, b, a))

            # Apply CSM2 deswizzle
            deswizzled_clut = [None] * len(clut_temp)
            for i in range(0, len(clut_temp), 32):
                block = clut_temp[i:i+32]
                if len(block) == 32:
                    deswizzled_clut[i:i+8] = block[0:8]
                    deswizzled_clut[i+8:i+16] = block[16:24]
                    deswizzled_clut[i+16:i+24] = block[8:16]
                    deswizzled_clut[i+24:i+32] = block[24:32]
                else:
                    deswizzled_clut[i:i+len(block)] = block

            for i in range(len(deswizzled_clut)):
                if deswizzled_clut[i] is None:
                    deswizzled_clut[i] = (0, 0, 0, 255)

            clut = deswizzled_clut

        # Deswizzle the image data if needed
        # Native type 5 menu pictures (e.g. II venue thumbnails and frames)
        # are linear. KOC's extended types 10/11 carry GS-tiled indices.
        if image_type in (10, 11):
            image_data = self.deswizzle_psmt8(image_data, width, height)

        # Preserve native alpha and transparent out-of-range palette indices.
        if len(image_data) < width * height:
            raise ValueError('Truncated PSMT8 image payload')
        lookup = np.zeros((256, 4), dtype=np.uint8)
        if clut:
            lookup[:min(256, len(clut))] = clut[:256]
        indices = np.frombuffer(image_data, dtype=np.uint8, count=width * height)
        img = Image.frombytes('RGBA', (width, height), lookup[indices].tobytes())
        return img, clut

    def convert_psmt4(self, image_data, clut_data, width, height, image_type, clut_type, alpha_scale: bool = True):
        """Convert PSMT4 to RGBA (4-bit indexed with RGBA palette, little-endian)."""
        # Parse CLUT (palette) - read up to 32 colors for proper unswizzling
        clut = []
        max_colors = min(len(clut_data) // 4, 32)
        for i in range(0, max_colors * 4, 4):
            r = clut_data[i]
            g = clut_data[i + 1]
            b = clut_data[i + 2]
            a = clut_data[i + 3]
            # PS2 alpha: 0=transparent, 128=opaque, scale to 0-255
            if alpha_scale:
                a = min(255, a * 2)
            clut.append((r, g, b, a))

        # Pad to 32 colors if needed
        while len(clut) < 32:
            clut.append((0, 0, 0, 255))

        # Apply PSMT4 palette unswizzle (8-color block pattern)
        # This reorders the palette from PS2 GS memory layout to logical order
        palette_swizzle = [
            0, 1, 2, 3, 4, 5, 6, 7,
            16, 17, 18, 19, 20, 21, 22, 23, 
            8, 9, 10, 11, 12, 13, 14, 15,
            24, 25, 26, 27, 28, 29, 30, 31
        ]
        unswizzled_clut = []
        for i in range(32):
            swizzled_index = palette_swizzle[i]
            if swizzled_index < len(clut):
                unswizzled_clut.append(clut[swizzled_index])
            else:
                unswizzled_clut.append((0, 0, 0, 255))

        clut = unswizzled_clut

        # Deswizzle the PSMT4 image data using Victor Suba's Type 1 algorithm
        deswizzled_data = self.deswizzle_psmt4_type1(image_data, width, height)

        # Create RGBA image with full transparency support (vectorised; same
        # pixels as the per-pixel loop: low nibble for even x, high for odd x,
        # opaque black where the packed data is short).
        img = Image.new('RGBA', (width, height))
        max_index = 0
        if width > 0 and height > 0:
            linear = np.arange(width * height, dtype=np.int64)
            packed = np.frombuffer(bytes(deswizzled_data), dtype=np.uint8)
            byte_index = linear >> 1
            present = byte_index < len(packed)
            values = packed[byte_index[present]]
            odd = (linear[present] % width) % 2 == 1
            indices = np.where(odd, values >> 4, values & 0xF)
            if indices.size:
                max_index = int(indices.max())
            lookup = np.zeros((32, 4), dtype=np.uint8)
            lookup[:] = (0, 0, 0, 255)
            lookup[:len(clut)] = clut
            rgba = np.empty((width * height, 4), dtype=np.uint8)
            rgba[:] = (0, 0, 0, 255)
            rgba[present] = lookup[indices]
            img = Image.frombytes('RGBA', (width, height), rgba.tobytes())

        # Some KOC-era PSMT4 textures are *logically* 16 colours but stored in a 32-entry CLUT
        # with 8-colour blocks interleaved with 8 blank entries (GS/CSM2 layout).
        # After the standard unswizzle, this presents as 16 real entries followed by 16 blanks.
        #
        # If the pixel indices never exceed 15 and the upper half of the CLUT is all blank,
        # treat this as a 16-colour palette for UI + exports (PNG/PSP palette).
        if len(clut) >= 32 and max_index < 16:
            upper = clut[16:32]
            # "Blank" is usually fully-zero RGBA in these files
            if all((c[0] == 0 and c[1] == 0 and c[2] == 0 and c[3] == 0) for c in upper):
                clut = clut[:16]

        return img, clut

    def convert_psmct32(self, image_data, width, height):
        """Convert PSMCT32 to RGBA (32-bit RGBA, little-endian)."""
        data = bytes(image_data)
        whole = len(data) // 4
        rgba = np.frombuffer(data, dtype=np.uint8, count=whole * 4).reshape(whole, 4)
        return self._direct_image(rgba, len(data) % 4 != 0, width, height), None

    @staticmethod
    def _direct_image(rgba, partial, width, height):
        """Same result as Image.new + putdata(pixels): a short trailing group is
        opaque black, unfilled pixels stay (0,0,0,0), too many pixels is an error."""
        img = Image.new('RGBA', (width, height))
        count = len(rgba) + bool(partial)
        if count > width * height:
            raise TypeError('too many data entries')  # Pillow's putdata error
        if count:
            buffer = np.zeros((width * height, 4), dtype=np.uint8)
            buffer[:len(rgba)] = rgba
            if partial:
                buffer[len(rgba)] = (0, 0, 0, 255)
            img = Image.frombytes('RGBA', (width, height), buffer.tobytes())
        return img

    def convert_psmct24(self, image_data, width, height):
        """Convert PSMCT24 to RGBA (24-bit RGB, little-endian)."""
        data = bytes(image_data)
        whole = len(data) // 3
        rgba = np.full((whole, 4), 255, dtype=np.uint8)
        rgba[:, :3] = np.frombuffer(data, dtype=np.uint8, count=whole * 3).reshape(whole, 3)
        return self._direct_image(rgba, len(data) % 3 != 0, width, height), None

    def convert_psmct16(self, image_data, width, height):
        """Convert PSMCT16 to RGBA (16-bit RGB, little-endian)."""
        # 16-bit format: RGBA5551 (5 bits R, 5 bits G, 5 bits B, 1 bit A)
        data = bytes(image_data)
        whole = len(data) // 2
        pixel = np.frombuffer(data, dtype='<u2', count=whole).astype(np.uint32)
        rgba = np.empty((whole, 4), dtype=np.uint8)
        rgba[:, 0] = (pixel & 0x1F) << 3
        rgba[:, 1] = ((pixel >> 5) & 0x1F) << 3
        rgba[:, 2] = ((pixel >> 10) & 0x1F) << 3
        rgba[:, 3] = np.where(pixel >> 15, 255, 0)
        return self._direct_image(rgba, len(data) % 2 != 0, width, height), None

    def encode_psmt8_from_indexed(self, indices, palette, width, height):
        """Encode PSMT8 from already-indexed PNG data"""
        # Swizzle the CLUT (palette) with CSM2 pattern
        clut_temp = []
        for color in palette:
            r, g, b, a = color
            # Preserve 0-255 alpha as-is
            a = max(0, min(255, int(a)))
            clut_temp.append((r, g, b, a))

        # Apply CSM2 swizzle (reverse of deswizzle)
        swizzled_clut = [None] * len(clut_temp)
        for i in range(0, len(clut_temp), 32):
            block = clut_temp[i:i+32]
            if len(block) == 32:
                # CSM2: blocks 0,1,2,3 -> 0,2,1,3
                swizzled_clut[i:i+8] = block[0:8]      # Block 0 stays
                swizzled_clut[i+8:i+16] = block[16:24]  # Block 2 -> position 1
                swizzled_clut[i+16:i+24] = block[8:16]  # Block 1 -> position 2
                swizzled_clut[i+24:i+32] = block[24:32] # Block 3 stays
            else:
                swizzled_clut[i:i+len(block)] = block

        # Build CLUT data
        clut_data = bytearray()
        for color in swizzled_clut:
            if color:
                r, g, b, a = color
                a_tim2 = int(a) * 2
                if a_tim2 < 0:
                    a_tim2 = 0
                elif a_tim2 > 128:
                    a_tim2 = 128
                clut_data.extend([r, g, b, a_tim2])
        # Swizzle image data with PSMT8 pattern
        image_data = self._swizzle_psmt8_indices(indices, width, height)
        if image_data is not None:
            return bytes(image_data), bytes(clut_data)
        image_data = bytearray(width * height)

        for y in range(height):
            for x in range(width):
                # Calculate swizzled offset
                block_location = (y & (~0xF)) * width + (x & (~0xF)) * 2
                swap_selector = (((y + 2) >> 2) & 0x1) * 4
                posY = (((y & (~3)) >> 1) + (y & 1)) & 0x7
                column_location = posY * width * 2 + ((x + swap_selector) & 0x7) * 4
                byte_num = ((y >> 1) & 1) + ((x >> 2) & 2)
                swizzle_offset = block_location + column_location + byte_num

                # Get linear offset
                linear_offset = y * width + x

                # Copy from linear to swizzled
                if swizzle_offset < len(image_data) and linear_offset < len(indices):
                    image_data[swizzle_offset] = indices[linear_offset]

        return bytes(image_data), bytes(clut_data)

    @staticmethod
    def _swizzle_psmt8_indices(indices, width, height):
        """Vectorised PSMT8 swizzle with the loop's last-write semantics.

        Returns None for inputs the byte loop must handle itself (non-integer
        or out-of-range values, unusual sizes), so error behaviour is unchanged.
        """
        try:
            width, height = int(width), int(height)
            if width <= 0 or height <= 0:
                return None
            values = np.asarray(indices)
            if values.ndim != 1 or values.dtype.kind not in 'iu':
                return None
        except (TypeError, ValueError):
            return None
        size = width * height
        offsets = _psmt8_offsets(width, height)[:min(size, len(values))]
        sources = np.flatnonzero(offsets < size)
        if not len(sources):
            return bytearray(size)
        used = values[sources]
        if used.min() < 0 or used.max() > 255:
            return None
        keep = sources[_last_writers(offsets[sources].astype(np.int64))]
        result = np.zeros(size, dtype=np.uint8)
        result[offsets[keep]] = values[keep]
        return bytearray(result.tobytes())

    def encode_psmt4_from_indexed(self, indices, palette, width, height):
        """Encode PSMT4 from already-indexed PNG data.

        Important for KOC:
        - Indices are 4-bit (0-15).
        - Many TIM2s store a 32-entry CLUT in GS/CSM2 layout even though only 16 entries are used.
        - We therefore write a 32-entry CLUT, with first 16 from the PNG palette, remainder padded.
        - We write CLUT in GS order (inverse of convert_psmt4() unswizzle table).
        - We swizzle pixel data using Victor Suba Type-1 swizzle (inverse of deswizzle).
        """
        # NOTE: Do NOT force transparency to palette index 0.
        # Preserve PNG/TM2 palette order exactly.
        # palette: expect list of (r,g,b,a). Take first 16 as "used" colors.
        pal32 = list(palette or [])[:32]
        while len(pal32) < 32:
            pal32.append((0, 0, 0, 0))

        # logical 32-entry CLUT (unswizzled): first 16 meaningful, rest padded.
        logical = pal32  # 32 entries

        # Same mapping used in convert_psmt4() to go from GS->logical.
        palette_swizzle = [
            0, 1, 2, 3, 4, 5, 6, 7,
            16, 17, 18, 19, 20, 21, 22, 23,
            8, 9, 10, 11, 12, 13, 14, 15,
            24, 25, 26, 27, 28, 29, 30, 31
        ]

        # Invert: gs[ palette_swizzle[i] ] = logical[i]
        gs_clut = [None] * 32
        for i in range(32):
            gs_idx = palette_swizzle[i]
            gs_clut[gs_idx] = logical[i]

        # Fill any None defensively
        for i in range(32):
            if gs_clut[i] is None:
                gs_clut[i] = (0, 0, 0, 0)

        # Build CLUT bytes (TIM2 alpha stored 0..128 typically)
        clut_data = bytearray()
        for (r, g, b, a) in gs_clut:
            r = int(r) & 0xFF
            g = int(g) & 0xFF
            b = int(b) & 0xFF
            a = 255 if a is None else int(a)
            a = max(0, min(255, a))
            a_tim2 = min(128, (int(a) + 1)//2)
            # TM2 export wants B/R swapped
            clut_data.extend([r, g, b, a_tim2])

        # Pack indices (2 pixels per byte)
        total_px = int(width) * int(height)
        packed = bytearray((total_px + 1) // 2)
        for p in range(total_px):
            raw = indices[p] if p < len(indices) else 0
            try:
                idx = int(raw)
            except Exception:
                idx = 0

            # IMPORTANT: Some paths use 0xFF as a sentinel; do NOT let it become 0x0F after masking.
            if idx < 0 or idx == 0xFF or idx > 0x0F:
                idx = 0

            bi = p >> 1
            if (p & 1) == 0:
                packed[bi] = (packed[bi] & 0xF0) | idx
            else:
                packed[bi] = (packed[bi] & 0x0F) | (idx << 4)

        # Swizzle using Victor Suba Type-1 (if helper exists)
        if hasattr(self, "swizzle_psmt4_type1"):
            try:
                image_data = bytes(self.swizzle_psmt4_type1(bytes(packed), width, height))
            except Exception:
                image_data = bytes(packed)
        else:
            image_data = bytes(packed)

        return image_data, bytes(clut_data)


    def encode_psmt4(self, pixels, width, height, max_colors):
        """Encode image as PSMT4 (4-bit indexed) with robust alpha handling.

        - Preserves fully transparent pixels (alpha==0)
        - Prevents accidental transparency for opaque images
        - Uses Pillow quantization for stable palette/indices
        """
        from PIL import Image

        max_colors = min(int(max_colors), 16)

        img = Image.new("RGBA", (width, height))
        img.putdata([(int(r), int(g), int(b), int(a)) for (r, g, b, a) in pixels])

        rgba = list(img.getdata())
        has_transparent = any(a == 0 for (_, _, _, a) in rgba)

        transparent_index = 0 if has_transparent else None
        q_colors = (max_colors - 1) if has_transparent else max_colors
        if q_colors < 1:
            q_colors = 1

        rgb = img.convert("RGB")
        q = rgb.convert("P", palette=Image.ADAPTIVE, colors=q_colors, dither=Image.NONE)
        q_indices = list(q.getdata())

        if has_transparent and transparent_index is not None:
            indices = list(q_indices)
            for i, (_, _, _, a) in enumerate(rgba):
                if a == 0:
                    indices[i] = transparent_index
        else:
            indices = q_indices

        pal = q.getpalette() or []
        palette = []
        for i in range(q_colors):
            r = pal[i * 3] if i * 3 < len(pal) else 0
            g = pal[i * 3 + 1] if i * 3 + 1 < len(pal) else 0
            b = pal[i * 3 + 2] if i * 3 + 2 < len(pal) else 0
            palette.append((r, g, b, 255))

        while len(palette) < max_colors:
            palette.append((0, 0, 0, 255))

        if has_transparent:
            palette = [(0, 0, 0, 0)] + palette
            palette = palette[:max_colors]
            while len(palette) < max_colors:
                palette.append((0, 0, 0, 255))

        return self.encode_psmt4_from_indexed(indices, palette, width, height)
    def encode_psmt8(self, pixels, width, height, max_colors):
        """Encode image as PSMT8 (8-bit indexed) with robust alpha handling.

        - Preserves fully transparent pixels (alpha==0)
        - Prevents accidental transparency for opaque images
        - Uses Pillow quantization for stable palette/indices
        """
        from PIL import Image

        max_colors = min(int(max_colors), 256)

        # Build RGBA image from pixels
        img = Image.new("RGBA", (width, height))
        img.putdata([(int(r), int(g), int(b), int(a)) for (r, g, b, a) in pixels])

        rgba = list(img.getdata())
        has_transparent = any(a == 0 for (_, _, _, a) in rgba)

        transparent_index = 0 if has_transparent else None
        q_colors = (max_colors - 1) if has_transparent else max_colors
        if q_colors < 1:
            q_colors = 1

        # Quantize RGB only (avoid alpha influencing palette choice)
        rgb = img.convert("RGB")
        q = rgb.convert("P", palette=Image.ADAPTIVE, colors=q_colors, dither=Image.NONE)
        q_indices = list(q.getdata())

        # Map transparent pixels to reserved last entry if needed
        if has_transparent and transparent_index is not None:
            indices = list(q_indices)
            for i, (_, _, _, a) in enumerate(rgba):
                if a == 0:
                    indices[i] = transparent_index
        else:
            indices = q_indices

        # Build RGBA palette
        pal = q.getpalette() or []
        palette = []
        for i in range(q_colors):
            r = pal[i * 3] if i * 3 < len(pal) else 0
            g = pal[i * 3 + 1] if i * 3 + 1 < len(pal) else 0
            b = pal[i * 3 + 2] if i * 3 + 2 < len(pal) else 0
            palette.append((r, g, b, 255))

        while len(palette) < max_colors:
            palette.append((0, 0, 0, 255))

        if has_transparent:
            palette = [(0, 0, 0, 0)] + palette
            palette = palette[:max_colors]
            while len(palette) < max_colors:
                palette.append((0, 0, 0, 255))

        return self.encode_psmt8_from_indexed(indices, palette, width, height)
    def encode_psmct32(self, pixels, width, height):
        """Encode image as PSMCT32 (32-bit RGBA)"""
        image_data = bytearray()
        for pixel in pixels:
            r, g, b, a = pixel
            image_data.extend([r, g, b, a])

        return bytes(image_data)



    def build_tm2_file(self, image_data, clut_data, width, height, mode, color_count,
                       clut_type=None, image_type=None, picture_format_byte=0x00,
                       gs_regs=None, tex0=None, tex1=None):
        """Build complete TM2 file structure.

        IMPORTANT (per project rules):
          - GS register selection MUST be determined from 0x92 (clut_type) + 0x93 (image_type)
            and NOT from 0x90 (picture_format).
          - No 0x05/0x13/0x00 "format codes" are used here.

        Args:
            mode: 'INDEX4' | 'INDEX8' | 'RGBA32'
            color_count: for indexed formats (typically 32 for INDEX4, 32/256 for INDEX8)
            clut_type/image_type: if provided, written to 0x92/0x93; otherwise derived from mode+color_count.
            picture_format_byte: literal byte written at 0x90. Default 0x00.
        """
        # TIM2 header (16 bytes)
        header = bytearray()
        header.extend(b'TIM2')  # Magic
        header.append(0x04)     # Version
        header.append(0x01)     # Format (0x01 for standard)
        header.extend(struct.pack('<H', 1))  # Picture count
        header.extend(b'\x00' * 8)  # Reserved

        # Padding to 0x80
        header.extend(b'\x00' * (0x80 - len(header)))

        # Picture header
        header_size = 0x80
        clut_size = len(clut_data) if clut_data is not None else 0
        image_size = len(image_data) if image_data is not None else 0
        total_size = header_size + image_size + clut_size

        # Derive 0x92/0x93 if not explicitly provided (still NOT using 0x90)
        if mode == "RGBA32":
            clut_type = 0x00
            image_type = 0x00
            color_count = 0
        else:
            if clut_type is None:
                # 0x43 for small CLUTs (<=32), 0x03 for 256
                clut_type = 0x43 if int(color_count) <= 32 else 0x03
            if image_type is None:
                # KOC-style: 0x09 for 4-bit, 0x0A for 8-bit
                image_type = 0x09 if mode == "INDEX4" else 0x0A

        pic_header = bytearray()
        pic_header.extend(struct.pack('<I', total_size))     # Total size
        pic_header.extend(struct.pack('<I', clut_size))      # CLUT size
        pic_header.extend(struct.pack('<I', image_size))     # Image size
        pic_header.extend(struct.pack('<H', header_size))    # Header size (0x80)
        pic_header.extend(struct.pack('<H', int(color_count)))  # Color count
        pic_header.append(int(picture_format_byte) & 0xFF)   # 0x90 Picture format byte (NOT used for decisions)
        pic_header.append(0x01)                              # Mipmap count
        pic_header.append(int(clut_type) & 0xFF)             # 0x92 CLUT type
        pic_header.append(int(image_type) & 0xFF)            # 0x93 Image type
        pic_header.extend(struct.pack('<H', width))          # Width
        pic_header.extend(struct.pack('<H', height))         # Height

        # GS registers: decided from 0x92/0x93 (+ sizes), NOT from 0x90.
        # When explicit values are supplied (e.g. KOC1<->KOC2 conversion), preserve them.
        decided_mode = self.classify_storage_mode(clut_size, image_size, width, height,
                                                  int(clut_type) & 0xFF, int(image_type) & 0xFF)

        if gs_regs is not None:
            gs_regs = bytes(gs_regs[:24]).ljust(24, b'\x00')
        elif tex0 is not None or tex1 is not None:
            tex0_val = int(0 if tex0 is None else tex0) & 0xFFFFFFFF
            tex1_val = int(0 if tex1 is None else tex1) & 0xFFFFFFFF
            gs_regs = (
                struct.pack('<I', tex0_val) +
                struct.pack('<I', tex1_val) +
                bytes([
                    0x60, 0x02, 0x00, 0x00,  # MIPTBP1 (constant)
                    0x00, 0x00, 0x00, 0x00,  # MIPTBP2
                    0x00, 0x00, 0x00, 0x00,
                    0x00, 0x00, 0x00, 0x00
                ])
            )
        elif decided_mode == "INDEX8":
            # UI vs Model texture affects GS regs for KOC2
            if (int(picture_format_byte) & 0xFF) == 0x00:
                # UI Texture
                gs_regs = bytes([
                    0x00, 0x00, 0x00, 0x44,  # TEX0
                    0x00, 0x00, 0x00, 0x00,  # TEX1
                    0x60, 0x02, 0x00, 0x00,  # MIPTBP1 (constant)
                    0x00, 0x00, 0x00, 0x00,  # MIPTBP2
                    0x00, 0x00, 0x00, 0x00,
                    0x00, 0x00, 0x00, 0x00
                ])
            else:
                # Model Texture
                gs_regs = bytes([
                    0x44, 0x1A, 0x00, 0x00,  # TEX0
                    0x00, 0x48, 0x03, 0x00,  # TEX1
                    0x60, 0x02, 0x00, 0x00,  # MIPTBP1 (constant)
                    0x00, 0x00, 0x00, 0x00,  # MIPTBP2
                    0x00, 0x00, 0x00, 0x00,
                    0x00, 0x00, 0x00, 0x00
                ])
        elif decided_mode == "RGBA32":
            gs_regs = bytes([
                0x00, 0x00, 0x00, 0x44,  # TEX0
                0x00, 0x00, 0x00, 0x00,  # TEX1
                0x60, 0x02, 0x00, 0x00,  # MIPTBP1 (constant)
                0x00, 0x00, 0x00, 0x00,  # MIPTBP2
                0x00, 0x00, 0x00, 0x00,
                0x00, 0x00, 0x00, 0x00
            ])
        else:  # INDEX4
            # UI vs Model texture affects GS regs for KOC2
            if (int(picture_format_byte) & 0xFF) == 0x00:
                # UI Texture
                gs_regs = bytes([
                    0x00, 0x00, 0x00, 0x44,  # TEX0
                    0x00, 0x00, 0x00, 0x00,  # TEX1
                    0x60, 0x02, 0x00, 0x00,  # MIPTBP1 (constant)
                    0x00, 0x00, 0x00, 0x00,  # MIPTBP2
                    0x00, 0x00, 0x00, 0x00,
                    0x00, 0x00, 0x00, 0x00
                ])
            else:
                # Model Texture
                gs_regs = bytes([
                    0x41, 0x1A, 0x00, 0x00,  # TEX0
                    0x00, 0x48, 0x03, 0x00,  # TEX1
                    0x60, 0x02, 0x00, 0x00,  # MIPTBP1 (constant)
                    0x00, 0x00, 0x00, 0x00,  # MIPTBP2
                    0x00, 0x00, 0x00, 0x00,
                    0x00, 0x00, 0x00, 0x00
                ])

        pic_header.extend(gs_regs)
        # Pad picture header to 0x80 bytes
        if len(pic_header) < header_size:
            pic_header.extend(b'\x00' * (header_size - len(pic_header)))

        # Assemble final TM2
        out = bytearray()
        out.extend(header)
        out.extend(pic_header)
        out.extend(image_data if image_data is not None else b'')
        if clut_data:
            out.extend(clut_data)

        return bytes(out)





# ---------------------------
# KOC-style texture BIN support (non-TIM2 header)
# ---------------------------

def is_koc_texture_bin(data: bytes) -> bool:
    """Recognise complete Red/Green picture chains by their structure."""
    try:
        return parse_texture(data).format == 'koc1'
    except ValueError:
        return False


class _KocBinCodec(TM2Codec):
    def read_koc_bin_bytes(self, data: bytes, source_name: str = '<buffer>'):
        """Decode validated CLUT-first pictures without inventing missing bytes."""
        parsed = parse_texture(data)
        if parsed.format != 'koc1':
            raise ValueError("Not a Red/Green texture")
        images = []
        pos = 0
        for pic in parsed.pictures:
            four_bit = pic.bits_per_pixel == 4
            clut_data = index4_palette_to_gs(pic.palette) if four_bit else pic.palette
            image_type, clut_type = (9, 0x43) if four_bit else (10, 3)
            if four_bit:
                pil_image, palette = self.convert_psmt4(
                    pic.image, clut_data, pic.width, pic.height,
                    image_type, clut_type, alpha_scale=False)
            else:
                pil_image, palette = self.convert_psmt8(
                    pic.image, clut_data, pic.width, pic.height, image_type, clut_type)
            mode = 'INDEX4' if four_bit else 'INDEX8'
            images.append({
                'width': pic.width, 'height': pic.height,
                'storage_mode': mode, 'format': mode,
                'format_name': 'PSMT4' if four_bit else 'PSMT8',
                'raw_picture_format': pic.picture_format,
                'image_size': len(pic.image), 'clut_size': len(pic.palette),
                'color_count': 16 if four_bit else 256,
                'clut_type': clut_type, 'image_type': image_type,
                'raw_image_data': pic.image, 'raw_clut_data': clut_data,
                'source_tex0': pic.image_base, 'source_tex1': None,
                'source_palette_base': pic.palette_base,
                'custom_header': data[pos:pos + 16],
                'pil_image': pil_image, 'palette': palette,
            })
            pos += 16 + len(pic.palette) + len(pic.image)
        return images


    def _calc_koc_index8_tex0(self, payload_before: int) -> int:
        return (0x1A44 + ((int(payload_before) >> 8) & 0xFFFF)) & 0xFFFFFFFF

    def _calc_koc_index8_tex1(self, payload_before: int) -> int:
        return (0x00034800 + ((int(payload_before) >> 3) & 0xFFFFFFFF)) & 0xFFFFFFFF

    def _make_koc1_header(self, width, height, mode, color_count, picture_format_byte=0x00,
                          tex0=None, last=False, palette_base=None):
        if mode not in ("INDEX4", "INDEX8"):
            raise ValueError("KOC1 headerless format only supports indexed textures")
        width = int(width); height = int(height)
        if width <= 0 or height <= 0 or (width & (width - 1)) != 0 or (height & (height - 1)) != 0:
            raise ValueError("KOC1 headerless textures require power-of-two dimensions")
        bpp_flag = 0 if mode == "INDEX4" else 1
        hdr = bytearray(0x10)
        hdr[0] = (((width.bit_length() - 1) & 0x0F) << 4) | bpp_flag
        hdr[1] = (((int(picture_format_byte) & 0x0F) << 4) | ((height.bit_length() - 1) & 0x0F)) & 0xFF
        hdr[2] = 0x00
        hdr[3] = 0x80 if last else 0x00
        tex0_val = int(tex0 if tex0 is not None else (0x1A41 if mode == "INDEX4" else 0x1A44)) & 0xFFFF
        cbp = palette_base if palette_base is not None else tex0_val - (1 if mode == 'INDEX4' else 4)
        struct.pack_into('<H', hdr, 0x04, cbp)
        hdr[0x06] = 0x08 if mode == 'INDEX4' else 0x10
        hdr[0x07] = 0x00
        hdr[0x08] = 0x02 if mode == "INDEX4" else 0x10
        hdr[0x09] = 0x00
        struct.pack_into('<H', hdr, 0x0A, tex0_val)
        struct.pack_into('<H', hdr, 0x0C, width // 2)
        struct.pack_into('<H', hdr, 0x0E, height // (4 if mode == 'INDEX4' else 2))
        return bytes(hdr)

    def build_koc1_headerless_file(self, pictures):
        """Build a KOC1-style headerless texture container from per-picture records."""
        pictures = list(pictures or [])
        if not pictures:
            raise ValueError('No pictures supplied')
        if all(pic.get('source_picture_header') for pic in pictures):
            if any(pic.get('source_file_version') != (4, 1) for pic in pictures):
                raise ValueError('Unsupported source TIM2 layout')
            source = bytearray(struct.pack('<4sBBH', b'TIM2', 4, 1, len(pictures)) + bytes(120))
            for pic in pictures:
                source.extend(pic['source_picture_header'])
                source.extend(pic['raw_image_data'])
                source.extend(pic.get('raw_clut_data') or b'')
            return convert_texture_bytes(bytes(source), 'koc1')[0]
        out = bytearray()
        payload_before = 0

        for idx, pic in enumerate(pictures):
            width = int(pic['width'])
            height = int(pic['height'])
            mode = pic.get('storage_mode') or pic.get('format') or 'INDEX8'
            if mode not in ('INDEX4', 'INDEX8'):
                raise ValueError('KOC1 headerless conversion currently supports INDEX4/INDEX8 only')

            image_data = bytes(pic.get('raw_image_data') or b'')
            clut_data = bytes(pic.get('raw_clut_data') or b'')
            color_count = int(pic.get('color_count', 0) or 0)
            picture_format_byte = int(pic.get('raw_picture_format', pic.get('picture_format_byte', 0)) or 0) & 0xFF

            tex0 = pic.get('source_tex0')
            if tex0 is None:
                tex0 = self._calc_koc_index8_tex0(payload_before) if mode == 'INDEX8' else 0x1A41

            if mode == 'INDEX4':
                clut_out = index4_palette_from_gs(clut_data)
            else:
                clut_out = clut_data

            last = (idx == (len(pictures) - 1))
            hdr = self._make_koc1_header(width, height, mode, color_count,
                                         picture_format_byte=picture_format_byte,
                                         tex0=tex0, last=last,
                                         palette_base=pic.get('source_palette_base'))
            out.extend(hdr)
            out.extend(clut_out)
            out.extend(image_data)
            payload_before += len(clut_out) + len(image_data)

        result = bytes(out)
        parse_texture(result)
        return result

    def build_tim2_pictures(self, pictures):
        """Build a standard TIM2 container with one or more pictures."""
        pictures = list(pictures or [])
        if not pictures:
            raise ValueError('No pictures supplied')
        if all(pic.get('custom_header') for pic in pictures):
            return convert_texture_bytes(self.build_koc1_headerless_file(pictures), 'koc2')[0]

        header = bytearray()
        header.extend(b'TIM2')
        header.append(0x04)
        header.append(0x01)
        header.extend(struct.pack('<H', len(pictures)))
        header.extend(b'\x00' * 8)
        header.extend(b'\x00' * (0x80 - len(header)))

        out = bytearray(header)
        payload_before = 0

        for pic in pictures:
            width = int(pic['width'])
            height = int(pic['height'])
            mode = pic.get('storage_mode') or pic.get('format') or 'INDEX8'
            color_count = int(pic.get('color_count', 0) or 0)
            image_data = bytes(pic.get('raw_image_data') or b'')
            clut_data = bytes(pic.get('raw_clut_data') or b'')
            picture_format_byte = int(pic.get('raw_picture_format', pic.get('picture_format_byte', 0)) or 0) & 0xFF
            clut_type = pic.get('clut_type')
            image_type = pic.get('image_type')
            gs_regs = pic.get('gs_regs')

            tex0 = pic.get('source_tex0')
            tex1 = pic.get('source_tex1')

            if gs_regs is None and mode == 'INDEX8':
                if tex0 is None:
                    tex0 = self._calc_koc_index8_tex0(payload_before)
                if tex1 is None:
                    tex1 = self._calc_koc_index8_tex1(payload_before)

            out.extend(self.build_tm2_file(
                image_data, clut_data, width, height, mode, color_count,
                clut_type=clut_type, image_type=image_type,
                picture_format_byte=picture_format_byte,
                gs_regs=gs_regs, tex0=tex0, tex1=tex1
            )[0x80:])

            payload_before += len(image_data) + len(clut_data)

        return bytes(out)


_kocbin_codec = _KocBinCodec()



def is_headerless_tm2_block(data: bytes) -> bool:
    return is_koc_texture_bin(data)


def read_koc_bin_bytes(data: bytes, source_name: str = '<buffer>'):
    return _kocbin_codec.read_koc_bin_bytes(data, source_name=source_name)

_default_codec = TM2Codec()

def read_tim2_bytes(data: bytes, source_name: str = '<buffer>'):
    return _default_codec.read_tim2_bytes(data, source_name=source_name)

def read_tim2_file(path: str):
    return _default_codec.read_tim2_file(path)

def build_tm2_file(*args, **kwargs):
    return _default_codec.build_tm2_file(*args, **kwargs)


def build_tim2_pictures(*args, **kwargs):
    return _kocbin_codec.build_tim2_pictures(*args, **kwargs)

def build_koc1_headerless_file(*args, **kwargs):
    return _kocbin_codec.build_koc1_headerless_file(*args, **kwargs)
