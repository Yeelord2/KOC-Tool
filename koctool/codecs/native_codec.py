"""Optional bundled codec acceleration. All working buffers remain in memory."""
import ctypes as ct
import os
from pathlib import Path


def _load():
    if os.name != 'nt' or ct.sizeof(ct.c_void_p) != 8:
        return None
    try:
        library = ct.CDLL(str(Path(__file__).with_name('_native_codec.dll')))
        library.koc_codec_version.argtypes = []
        library.koc_codec_version.restype = ct.c_int
        if library.koc_codec_version() != 1:
            return None
        pointer, size, result = ct.c_void_p, ct.c_size_t, ct.POINTER(ct.c_size_t)
        signatures = {
            'koc_lzss_encode': [ct.c_char_p, size, pointer, size, result],
            'koc_lzss_decode': [ct.c_char_p, size, pointer, size, size, result, result],
            'koc_adx_encode': [pointer, size, ct.c_int, ct.c_int, ct.c_int, pointer, size],
            'koc_psx_encode': [pointer, size, pointer, size],
            'koc_psx_decode': [ct.c_char_p, size, pointer, size],
        }
        for name, args in signatures.items():
            fn = getattr(library, name)
            fn.argtypes, fn.restype = args, ct.c_int
        return library
    except (OSError, AttributeError):
        return None


LIBRARY = _load()
_UNLIMITED = ct.c_size_t(-1).value
_ERRORS = {
    1: 'Invalid codec buffer size.',
    2: 'Not enough memory for compression.',
    3: 'Compressed stream ended before decompression completed.',
    4: 'Compressed stream ended inside a literal.',
    5: 'Compressed stream ended inside a match token.',
    6: 'Compressed stream expands beyond its declared allocation.',
}


def _check(code):
    if code:
        raise ValueError(_ERRORS.get(code, 'Native codec failed.'))


def compress(data):
    data = bytes(data)
    capacity = len(data) + len(data)//8 + 4
    output = ct.create_string_buffer(capacity)
    size = ct.c_size_t()
    _check(LIBRARY.koc_lzss_encode(data, len(data), output, capacity, ct.byref(size)))
    return output.raw[:size.value]


def _scan(data, prefix=None, maximum=None, output=None):
    size, consumed = ct.c_size_t(), ct.c_size_t()
    limit = _UNLIMITED if prefix is None else min(prefix, _UNLIMITED)
    capacity = _UNLIMITED if maximum is None else min(maximum, _UNLIMITED)
    _check(LIBRARY.koc_lzss_decode(data, len(data), output, capacity, limit,
                                 ct.byref(size), ct.byref(consumed)))
    return size.value, consumed.value


def inspect(data):
    return _scan(bytes(data))


# A known bound (archive allocation or requested prefix) up to this size is
# decoded in one pass straight into a buffer of that size. The decoder applies
# the same capacity check, so errors and output match the counting pass.
_SINGLE_PASS_LIMIT = 32 * 1024 * 1024


def decompress(data, prefix=None, maximum=None):
    data = bytes(data)
    bounds = [value for value in (prefix, maximum) if value is not None]
    bound = min(bounds) if bounds else None
    if bound is not None and bound <= _SINGLE_PASS_LIMIT:
        output = ct.create_string_buffer(max(1, bound))
        actual, _ = _scan(data, prefix, maximum, output)
        return ct.string_at(output, actual)
    # Unbounded or very large bounds: count first, then allocate exactly.
    size, _ = _scan(data, prefix, maximum)
    output = ct.create_string_buffer(max(1, size))
    actual, _ = _scan(data, prefix, size, output)
    return ct.string_at(output, actual)


def adx_frames(pcm, coeff):
    import numpy as np
    pcm = np.ascontiguousarray(pcm, dtype=np.int16)
    samples, channels = pcm.shape
    size = ((samples+31)//32)*18*channels
    output = ct.create_string_buffer(size)
    _check(LIBRARY.koc_adx_encode(pcm.ctypes.data, samples, channels, *coeff, output, size))
    return output.raw


def psx_encode(pcm):
    import numpy as np
    pcm = np.ascontiguousarray(pcm, dtype=np.int16)
    size = ((len(pcm)+27)//28)*16
    output = ct.create_string_buffer(size)
    _check(LIBRARY.koc_psx_encode(pcm.ctypes.data, len(pcm), output, size))
    return output.raw


def psx_decode(data):
    import numpy as np
    data = bytes(data)
    output = np.empty((len(data)//16)*28, dtype=np.int16)
    _check(LIBRARY.koc_psx_decode(data, len(data), output.ctypes.data, len(output)))
    return output
