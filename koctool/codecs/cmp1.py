"""Bounded CMP1 byte-pair expansion; each member declares its decoded size."""
from dataclasses import dataclass
import struct

import numpy as np

_TRUNCATED = 'Truncated CMP1 byte-pair block.'


@dataclass(frozen=True)
class Member:
    offset: int
    end: int
    data: bytes


def _expand_block_reference(left, right, tokens, output, expected):
    """Original token-by-token expansion. Used for blocks that fail, so the
    error raised (cycle, oversized symbol or block) is exactly the original one."""
    values, active = {}, set()
    def expand(code):
        if code in values:
            return values[code]
        if code in active:
            raise ValueError('Cyclic CMP1 byte-pair dictionary.')
        if left[code] == code:
            value = bytes([code])
        else:
            active.add(code)
            value = expand(left[code]) + expand(right[code])
            active.remove(code)
        if len(value) > expected:
            raise ValueError('CMP1 symbol expands beyond its declared output.')
        values[code] = value
        return value
    for token in tokens:
        value = expand(token)
        if len(output) + len(value) > expected:
            raise ValueError('CMP1 block expands beyond its declared output.')
        output.extend(value)


class _Invalid(Exception):
    pass


_SINGLE = [bytes((code,)) for code in range(256)]


def _expand_block(left, right, tokens, output, expected):
    """Resolve each distinct token once, then join the whole block.

    Any problem (a cycle, or more output than the remaining budget, which the
    original always rejects) is replayed by the reference expansion so the
    exact original error is raised.
    """
    budget = expected - len(output)
    table = [None] * 256
    active = [False] * 256

    def resolve(code):
        value = table[code]
        if value is not None:
            return value
        if left[code] == code:
            value = _SINGLE[code]
        else:
            if active[code]:
                raise _Invalid
            active[code] = True
            value = resolve(left[code]) + resolve(right[code])
            active[code] = False
            if len(value) > budget:
                raise _Invalid
        table[code] = value
        return value

    tokens = bytes(tokens)
    try:
        for code in set(tokens):
            resolve(code)
    except (_Invalid, RecursionError):
        _expand_block_reference(left, right, tokens, output, expected)
        return
    data = b''.join(map(table.__getitem__, tokens))
    if len(data) > budget:
        _expand_block_reference(left, right, tokens, output, expected)
        return
    output.extend(data)


def decode_member(source, offset=0, max_output=64 * 1024 * 1024):
    start = offset
    if source[offset:offset + 4] != b'CMP1' or offset + 8 > len(source):
        raise ValueError('Truncated or missing CMP1 header.')
    expected = struct.unpack_from('<I', source, offset + 4)[0]
    if expected > max_output:
        raise ValueError('CMP1 decoded size exceeds the limit.')
    offset += 8
    length = len(source)
    output = bytearray()
    while len(output) < expected:
        left = list(range(256))
        right = [0] * 256
        symbol = 0
        while symbol < 256:
            if offset >= length:
                raise ValueError(_TRUNCATED)
            count = source[offset]
            offset += 1
            if count > 127:
                symbol += count - 127
                count = 0
            if symbol > 256:
                raise ValueError('CMP1 dictionary run exceeds 256 symbols.')
            for _ in range(count + 1):
                if symbol == 256:
                    break
                if offset >= length:
                    raise ValueError(_TRUNCATED)
                value = source[offset]
                offset += 1
                left[symbol] = value
                if value != symbol:
                    if offset >= length:
                        raise ValueError(_TRUNCATED)
                    right[symbol] = source[offset]
                    offset += 1
                symbol += 1
        if offset + 2 > length:
            raise ValueError(_TRUNCATED)
        size = source[offset] * 256 + source[offset + 1]
        offset += 2
        if not size or offset + size > length:
            raise ValueError('Invalid CMP1 token block size.')
        _expand_block(left, right, source[offset:offset + size], output, expected)
        offset += size
    return Member(start, offset, bytes(output))


BLOCK = 5000            # bytes of input per block, as the discs' own CMP1 files have them (53 for a 263,296-byte PIW)
MAX_CHARS = 200         # ... fewer when a block would hold more different bytes than this (codes left for pairs)
THRESHOLD = 3           # a pair is replaced while it occurs at least this often


def _pairs(block):
    """``block`` (uint8 array) byte-pair encoded: (left, right, tokens); left[c] == c for a code that stands for
    itself."""
    left, right = list(range(256)), [0] * 256
    data = np.asarray(block, dtype=np.uint8)
    used = np.zeros(256, bool)
    used[np.unique(data)] = True
    while len(data) > 1:
        free = np.flatnonzero(~used)
        if not len(free):
            break
        counts = np.bincount(data[:-1].astype(np.int32) * 256 + data[1:], minlength=65536)
        best = int(counts.argmax())
        if counts[best] < THRESHOLD:
            break
        a, b = divmod(best, 256)
        hits = np.flatnonzero((data[:-1] == a) & (data[1:] == b))
        if a == b:                              # (a run 'aaaa': every other pair, from its first)
            runs = np.concatenate(([True], np.diff(hits) != 1))
            starts = np.maximum.accumulate(np.where(runs, np.arange(len(hits)), 0))
            hits = hits[(np.arange(len(hits)) - starts) % 2 == 0]
        if len(hits) < THRESHOLD:
            break
        code = int(free[0])
        used[code] = True
        left[code], right[code] = a, b
        data = data.copy()
        data[hits] = code
        data = np.delete(data, hits + 1)
    return left, right, data.tobytes()


def _dictionary(left, right):
    """The block's pair table as the decoder reads it: runs of codes that stand for themselves skipped, the rest
    written out (a code's left byte, then its right one when it is a pair)."""
    out = bytearray()

    def entry(code):
        out.append(left[code])
        if left[code] != code:
            out.append(right[code])
    code = 0
    while code < 256:
        if left[code] == code:
            run = 0
            while code < 256 and left[code] == code and run < 128:
                run, code = run + 1, code + 1
            out.append(127 + run)
            if code < 256:                      # (the decoder reads one entry after a skip)
                entry(code)
                code += 1
        else:
            start = code
            while code < 256 and left[code] != code and code - start < 128:
                code += 1
            out.append(code - start - 1)
            for c in range(start, code):
                entry(c)
    return bytes(out)


def encode(data, block=BLOCK):
    """``data`` as one CMP1 member (the discs' byte-pair compression: ``decode_member`` gives it back)."""
    data = bytes(data)
    out = bytearray(b'CMP1' + struct.pack('<I', len(data)))
    position = 0
    while position < len(data):
        end = min(len(data), position + block)
        chunk = np.frombuffer(data, np.uint8, end - position, position)
        seen = np.zeros(256, bool)
        for n, value in enumerate(chunk):       # (fewer bytes when the block would hold too many different ones)
            if not seen[value]:
                if seen.sum() >= MAX_CHARS:
                    chunk = chunk[:n]
                    break
                seen[value] = True
        left, right, tokens = _pairs(chunk)
        out += _dictionary(left, right)
        out += struct.pack('>H', len(tokens)) + tokens
        position += len(chunk)
    return bytes(out)


def decode_members(source, max_output=256 * 1024 * 1024):
    members, offset, remaining = [], 0, max_output
    while offset < len(source):
        member = decode_member(source, offset, remaining)
        members.append(member)
        remaining -= len(member.data)
        offset = member.end
    if not members:
        raise ValueError('Empty CMP1 data.')
    return members


def pictures(source):
    """Decode PIW members or pages of the game's 32×32, low-nibble-first glyphs."""
    from PIL import Image
    from koctool.codecs.piw import read_piw_bytes
    members = decode_members(source)
    if len(members) == 1 and members[0].data[:4] == b'PiW\0':
        return read_piw_bytes(members[0].data)
    if not all(len(m.data) == 512 for m in members):
        raise ValueError('Decoded CMP1 members have no supported image layout.')
    result = []
    for start in range(0, len(members), 256):
        page = members[start:start+256]
        rows = (len(page) + 15) // 16
        packed = np.frombuffer(b''.join(m.data for m in page), dtype=np.uint8).reshape(len(page), 512)
        glyphs = np.zeros((rows * 16, 32, 32), dtype=np.uint8)
        # Each byte holds two pixels, low nibble first.
        glyphs[:len(page)] = np.stack((packed & 15, packed >> 4), axis=-1).reshape(len(page), 32, 32) * 17
        canvas = Image.fromarray(np.ascontiguousarray(
            glyphs.reshape(rows, 16, 32, 32).transpose(0, 2, 1, 3).reshape(rows * 32, 512)))
        result.append(dict(pil_image=canvas.convert('RGBA'), width=canvas.width, height=canvas.height,
            palette=[(v,v,v,255) for v in range(0,256,17)], effective_color_count=16,
            storage_mode=f'4-bit font · glyphs {start}–{start+len(page)-1}'))
    return result
