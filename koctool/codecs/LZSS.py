"""Reference-free Spike LZSS codec and structural MDL padding normalization."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import struct
from koctool.codecs import native_codec as _native


RING_SIZE = 0x1000
RING_MASK = RING_SIZE - 1
INITIAL_WRITE_POS = 1
MIN_MATCH = 2
MAX_MATCH = 17
DEFAULT_PADDING = 0x800
ARCHIVE_ALLOCATION_ALIGNMENT = 0x80
MDL_CHUNK_ALIGNMENT = 0x10
MDL_CHUNK_HEADER_SIZE = 0x70
MDL_PACKET_TAG_OFFSET = 0x50
NIL = -1


class CompressionError(ValueError):
    """Raised when the compressor cannot produce a valid stream."""


@dataclass(frozen=True)
class CompressionResult:
    input_size: int
    payload_size: int
    output_size: int


def mdl_payload_size(data: bytes) -> int:
    """Recognize an MDL's chunks and verified archive-allocation padding.

    Each chunk declares its byte size at offset 0 and its packet's quadword
    count at offset 0x50. Both must agree for every chunk. Only a tail ending
    at the next archive allocation boundary can be padding, and its contents
    must be zero-filled or reproduce a legacy decoder reading zero tokens.
    Any unrecognized input or trailer is preserved in full.
    """
    pos = 0
    while pos + MDL_CHUNK_HEADER_SIZE <= len(data):
        size = struct.unpack_from("<I", data, pos)[0]
        tag = struct.unpack_from("<I", data, pos + MDL_PACKET_TAG_OFFSET)[0]
        if (
            size < MDL_CHUNK_HEADER_SIZE
            or size % MDL_CHUNK_ALIGNMENT
            or pos + size > len(data)
            or tag >> 24 != 0x60
            or (tag & 0xFFFFFF) * MDL_CHUNK_ALIGNMENT + MDL_CHUNK_HEADER_SIZE != size
        ):
            break
        pos += size

    if pos == 0 or pos == len(data):
        return len(data)
    allocation_size = (
        (pos + ARCHIVE_ALLOCATION_ALIGNMENT - 1)
        // ARCHIVE_ALLOCATION_ALIGNMENT
        * ARCHIVE_ALLOCATION_ALIGNMENT
    )
    if len(data) != allocation_size:
        return len(data)
    trailer = data[pos:]
    if not any(trailer):
        return pos

    ring = bytearray(RING_SIZE)
    for offset in range(max(0, pos - RING_SIZE), pos):
        ring[(INITIAL_WRITE_POS + offset) & RING_MASK] = data[offset]
    write_pos = (INITIAL_WRITE_POS + pos) & RING_MASK
    for offset, value in enumerate(trailer):
        # Zero flags and zero match words decode as repeated two-byte copies
        # from ring slot 0 in extractors that ignore the end marker.
        expected = ring[offset % MIN_MATCH]
        if value != expected:
            return len(data)
        ring[write_pos] = expected
        write_pos = (write_pos + 1) & RING_MASK
    return pos


class _SpikeTreeMatchFinder:
    """Single-tree LZSS match finder, in the Nelson family of encoders.

    All byte values share one tree rooted at RING_SIZE. Splitting it into
    first-byte buckets changes predecessor deletion and therefore match ties.
    No balancing is performed: the exact insertion/deletion order matters.
    """

    def __init__(self, data: bytes) -> None:
        self.data = data
        self.ring = bytearray(RING_SIZE)
        self.left = [NIL] * (RING_SIZE + 1)
        self.right = [NIL] * (RING_SIZE + 1)
        self.parent = [NIL] * (RING_SIZE + 1)
        self.node_output_pos = [NIL] * RING_SIZE

    @staticmethod
    def ring_pos(output_pos: int) -> int:
        return (INITIAL_WRITE_POS + output_pos) & RING_MASK

    def _byte_at(self, output_pos: int) -> int:
        if 0 <= output_pos < len(self.data):
            return self.data[output_pos]
        return self.ring[self.ring_pos(output_pos)]

    def _delete_node(self, ring_pos: int) -> None:
        if self.parent[ring_pos] == NIL:
            self.node_output_pos[ring_pos] = NIL
            return

        if self.right[ring_pos] == NIL:
            replacement = self.left[ring_pos]
        elif self.left[ring_pos] == NIL:
            replacement = self.right[ring_pos]
        else:
            replacement = self.left[ring_pos]
            if self.right[replacement] != NIL:
                while self.right[replacement] != NIL:
                    replacement = self.right[replacement]
                self.right[self.parent[replacement]] = self.left[replacement]
                if self.left[replacement] != NIL:
                    self.parent[self.left[replacement]] = self.parent[replacement]
                self.left[replacement] = self.left[ring_pos]
                self.parent[self.left[ring_pos]] = replacement
            self.right[replacement] = self.right[ring_pos]
            self.parent[self.right[ring_pos]] = replacement

        old_parent = self.parent[ring_pos]
        if replacement != NIL:
            self.parent[replacement] = old_parent
        if self.right[old_parent] == ring_pos:
            self.right[old_parent] = replacement
        else:
            self.left[old_parent] = replacement

        self.parent[ring_pos] = NIL
        self.left[ring_pos] = NIL
        self.right[ring_pos] = NIL
        self.node_output_pos[ring_pos] = NIL

    def _delete_stale(self, data_pos: int) -> None:
        # Loading the next lookahead byte evicts this slot before insertion.
        stale_output_pos = data_pos - (RING_SIZE - MAX_MATCH + 1)
        if stale_output_pos < 0:
            return

        stale_ring_pos = self.ring_pos(stale_output_pos)
        if self.node_output_pos[stale_ring_pos] == stale_output_pos:
            self._delete_node(stale_ring_pos)

    def _match_length(self, source_pos: int, data_pos: int) -> int:
        length = 0

        while length < MAX_MATCH:
            source_value = self._byte_at(source_pos + length)
            target_value = self._byte_at(data_pos + length)
            if source_value != target_value:
                break
            length += 1

        return length

    def _compare_suffix(self, data_pos: int, source_output_pos: int) -> tuple[int, int]:
        length = self._match_length(source_output_pos, data_pos)
        if length >= MAX_MATCH:
            return length, 0
        return length, self._byte_at(data_pos + length) - self._byte_at(source_output_pos + length)

    def insert(self, data_pos: int) -> tuple[int, int]:
        self._delete_stale(data_pos)

        ring_pos = self.ring_pos(data_pos)
        self.ring[ring_pos] = self.data[data_pos]
        if ring_pos == 0:
            # This byte still enters the ring, but cannot be a match start.
            self.node_output_pos[ring_pos] = NIL
            return NIL, 0

        if self.parent[ring_pos] != NIL:
            self._delete_node(ring_pos)

        self.node_output_pos[ring_pos] = data_pos
        self.left[ring_pos] = NIL
        self.right[ring_pos] = NIL

        node = RING_SIZE
        cmp = 1
        best_pos = NIL
        best_len = 0

        while True:
            if cmp >= 0:
                if self.right[node] != NIL:
                    node = self.right[node]
                else:
                    self.right[node] = ring_pos
                    self.parent[ring_pos] = node
                    return best_pos, best_len
            else:
                if self.left[node] != NIL:
                    node = self.left[node]
                else:
                    self.left[node] = ring_pos
                    self.parent[ring_pos] = node
                    return best_pos, best_len

            source_output_pos = self.node_output_pos[node]
            length, cmp = self._compare_suffix(data_pos, source_output_pos)
            if length >= best_len:
                best_len = length
                best_pos = node
                if length >= MAX_MATCH:
                    break

        self.parent[ring_pos] = self.parent[node]
        self.left[ring_pos] = self.left[node]
        self.right[ring_pos] = self.right[node]
        if self.left[ring_pos] != NIL:
            self.parent[self.left[ring_pos]] = ring_pos
        if self.right[ring_pos] != NIL:
            self.parent[self.right[ring_pos]] = ring_pos

        old_parent = self.parent[node]
        if self.right[old_parent] == node:
            self.right[old_parent] = ring_pos
        else:
            self.left[old_parent] = ring_pos

        self.parent[node] = NIL
        self.left[node] = NIL
        self.right[node] = NIL
        self.node_output_pos[node] = NIL
        return best_pos, best_len


def pad_bytes(data: bytes, boundary: int = DEFAULT_PADDING) -> bytes:
    if boundary <= 0:
        return data
    padding = (-len(data)) % boundary
    if padding:
        return data + (b"\x00" * padding)
    return data


def compress_mdl(
    data: bytes, pad_boundary: int = DEFAULT_PADDING, *, preserve_padding: bool = False
) -> bytes:
    """Compress an MDL using its structural payload length when recognizable."""
    if not preserve_padding:
        data = data[:mdl_payload_size(data)]
    return compress_bytes(data, pad_boundary)


def compress_bytes(data: bytes, pad_boundary: int = DEFAULT_PADDING) -> bytes:
    """Losslessly encode every supplied byte, without MDL interpretation."""

    if _native.LIBRARY is not None:
        return pad_bytes(_native.compress(data), pad_boundary)

    finder = _SpikeTreeMatchFinder(data)
    encoded = bytearray()
    pos = 0

    finished = False
    while not finished:
        flag_index = len(encoded)
        encoded.append(0)
        flags = 0

        for bit in range(8):
            if pos >= len(data):
                # Source index zero terminates the stream, including when a
                # new control group is needed after exactly eight tokens.
                encoded.extend(b"\x00\x00")
                finished = True
                break

            source_pos, length = finder.insert(pos)
            remaining = len(data) - pos
            if length > remaining:
                length = remaining
            if (
                finder.ring_pos(pos) == 0
                or source_pos == NIL
                or length < MIN_MATCH
            ):
                length = 1
                value = data[pos]
                flags |= 1 << bit
                encoded.append(value)
            else:
                encoded.append(source_pos & 0xFF)
                encoded.append(((length - MIN_MATCH) << 4) | ((source_pos >> 8) & 0x0F))

            for follow_pos in range(pos + 1, pos + length):
                finder.insert(follow_pos)

            pos += length

        encoded[flag_index] = flags

    return pad_bytes(bytes(encoded), pad_boundary)


def decompress_comp(data: bytes, output_size: int | None = None, *,
                    max_output_size: int | None = None) -> bytes:
    """Decode through the end marker, optionally stopping at output_size.

    Archive size fields can be allocation sizes rounded up to 128 bytes.
    The zero-source marker ends the actual payload before that allocation.
    output_size requests a prefix; max_output_size bounds a complete decode
    and still requires its end marker.
    """

    if output_size is not None and output_size < 0:
        raise CompressionError("Output size must be non-negative.")
    if max_output_size is not None and max_output_size < 0:
        raise CompressionError("Maximum output size must be non-negative.")

    if _native.LIBRARY is not None:
        try:
            return _native.decompress(data, output_size, max_output_size)
        except ValueError as exc:
            raise CompressionError(str(exc)) from exc

    # The last 4096 output bytes are the ring dictionary. Keeping that history
    # in the output allows C-level slice copies instead of two Python writes
    # for every decoded byte. The initial dictionary is entirely zero-filled.
    output = bytearray(RING_SIZE)
    end = RING_SIZE
    limit = None if output_size is None else output_size + RING_SIZE
    maximum = None if max_output_size is None else max_output_size + RING_SIZE
    pos = 0
    input_size = len(data)

    while limit is None or end < limit:
        if pos >= input_size:
            raise CompressionError("Compressed stream ended before decompression completed.")

        flags = data[pos]
        pos += 1
        if flags == 255:
            length = 8 if limit is None else min(8, limit - end)
            if pos + length > input_size:
                raise CompressionError("Compressed stream ended inside a literal.")
            if maximum is not None and end + length > maximum:
                raise CompressionError("Compressed stream expands beyond its declared allocation.")
            output.extend(data[pos:pos + length])
            pos += length
            end += length
            continue

        for bit in range(8):
            if limit is not None and end >= limit:
                break

            if flags & (1 << bit):
                if pos >= input_size:
                    raise CompressionError("Compressed stream ended inside a literal.")
                if maximum is not None and end >= maximum:
                    raise CompressionError("Compressed stream expands beyond its declared allocation.")
                output.append(data[pos])
                pos += 1
                end += 1
                continue

            if pos + 1 >= input_size:
                raise CompressionError("Compressed stream ended inside a match token.")

            low = data[pos]
            high = data[pos + 1]
            pos += 2
            source_pos = low | ((high & 0x0F) << 8)
            if source_pos == 0:
                return bytes(memoryview(output)[RING_SIZE:])
            length = (high >> 4) + MIN_MATCH
            if limit is not None:
                length = min(length, limit - end)
            if maximum is not None and end + length > maximum:
                raise CompressionError("Compressed stream expands beyond its declared allocation.")
            distance = (end + INITIAL_WRITE_POS - source_pos) & RING_MASK or RING_SIZE
            source = end - distance
            if distance < length:
                # Overlapping matches repeat the already-written pattern.
                output.extend((output[source:end] * ((length + distance - 1) // distance))[:length])
            else:
                output.extend(output[source:source + length])
            end += length

    return bytes(memoryview(output)[RING_SIZE:])


def compress_file(
    input_path: Path,
    output_path: Path,
    pad_boundary: int = DEFAULT_PADDING,
    *,
    preserve_padding: bool = False,
) -> CompressionResult:
    if input_path.resolve() == output_path.resolve() or (
        output_path.exists() and os.path.samefile(input_path, output_path)
    ):
        raise CompressionError("Input and output must be different files.")
    source = input_path.read_bytes()
    payload_size = len(source) if preserve_padding else mdl_payload_size(source)
    payload = source[:payload_size]
    compressed = compress_bytes(payload, pad_boundary)

    verify = decompress_comp(compressed)
    if verify != payload:
        raise CompressionError("Internal verification failed: compressed stream does not decode back to input.")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(compressed)
    return CompressionResult(len(source), payload_size, len(compressed))


def default_output_path(input_path: str) -> str:
    path = Path(input_path)
    if path.suffix.lower() == ".mdl":
        return str(path.with_suffix(".comp"))
    return str(path.with_name(path.name + ".comp"))


def lzss_compress(src, pad_boundary=0x800, *, normalize_mdl=True):
    encoder = compress_mdl if normalize_mdl else compress_bytes
    return encoder(bytes(src), pad_boundary)


def lzss_decompress(data):
    return decompress_comp(bytes(data))


def inspect_comp(data):
    """Return decoded length and encoded end, without decoding or stripping zeros.

    Used for archive allocation accounting. Zero bytes inside a token or literal
    are data; only an actual zero-source token terminates the stream.
    """
    if _native.LIBRARY is not None:
        try:
            return _native.inspect(data)
        except ValueError as exc:
            raise CompressionError(str(exc)) from exc
    pos = size = 0
    while pos < len(data):
        flags = data[pos]
        pos += 1
        for bit in range(8):
            if flags & (1 << bit):
                if pos >= len(data):
                    raise CompressionError("Truncated compressed literal.")
                size += 1
                pos += 1
            else:
                if pos + 2 > len(data):
                    raise CompressionError("Truncated compressed match.")
                low, high = data[pos], data[pos + 1]
                pos += 2
                if (low | ((high & 15) << 8)) == 0:
                    return size, pos
                size += (high >> 4) + 2
    raise CompressionError("Compressed stream has no end marker.")
