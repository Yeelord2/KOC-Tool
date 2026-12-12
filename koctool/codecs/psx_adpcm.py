import numpy as np
from koctool.codecs import native_codec as _native

# Must match PSX_ADPCM_COEFFS and FILTER_COEFFS in your encoder
PSX_ADPCM_COEFFS = np.array([
    [   0,    0],
    [  60,    0],
    [ 115,  -52],
    [  98,  -55],
    [ 122,  -60],
], dtype=np.int16)

def encode_psx_adpcm_mono(pcm: np.ndarray) -> bytes:
    """
    Encode 16-bit PCM (mono) to PSX ADPCM frames (16-byte blocks),
    mirroring the behavior of HeaderlessADPCMDecoder.
    """
    if pcm.dtype != np.int16:
        pcm = pcm.astype(np.int16)

    if _native.LIBRARY is not None and pcm.ndim == 1:
        return _native.psx_encode(pcm)

    samples = [int(x) for x in pcm.tolist()]
    n_samples = len(samples)
    pos = 0
    out = bytearray()

    old_sample = 0
    older_sample = 0

    FILTER_COEFFS = [
        (0, 0),
        (60, 0),
        (115, -52),
        (98, -55),
        (122, -60),
    ]

    while pos < n_samples:
        # Block of 28 samples
        block = samples[pos:pos + 28]
        if len(block) < 28:
            block = block + [0] * (28 - len(block))

        best_filter = 0
        best_shift = 0
        best_error = None
        best_nibbles = None

        for f in range(5):
            coeff1, coeff2 = FILTER_COEFFS[f]

            for shift in range(0, 13):
                ps1 = old_sample
                ps2 = older_sample

                error_sum = 0
                clipped_any = False
                nibbles = [0] * 28

                for i in range(28):
                    target = block[i]

                    # Predict like decoder
                    if f == 0:
                        pred = 0
                    elif f == 1:
                        pred = (coeff1 * ps1 + 32) // 64
                    else:
                        pred = (coeff1 * ps1 + coeff2 * ps2 + 32) // 64

                    shift_amt = 12 - shift
                    if shift_amt < 0:
                        shift_amt = 0
                    elif shift_amt > 24:
                        shift_amt = 24

                    residual = target - pred
                    raw = residual >> shift_amt

                    # Clamp to 4-bit signed
                    if raw < -8:
                        raw = -8
                        clipped_any = True
                    elif raw > 7:
                        raw = 7
                        clipped_any = True

                    shifted = raw << shift_amt
                    decoded = shifted + pred

                    # Clamp to 16-bit
                    if decoded < -0x8000:
                        decoded = -0x8000
                    elif decoded > 0x7FFF:
                        decoded = 0x7FFF

                    err = target - decoded
                    error_sum += err * err

                    nibbles[i] = raw
                    ps2 = ps1
                    ps1 = decoded

                if clipped_any:
                    error_sum *= 2

                if best_error is None or error_sum < best_error:
                    best_error = error_sum
                    best_filter = f
                    best_shift = shift
                    best_nibbles = nibbles

        # Emit frame with chosen filter/shift
        coeff1, coeff2 = FILTER_COEFFS[best_filter]

        header = (best_filter << 4) | (best_shift & 0x0F)
        flag = 0x00  # last frame flagged later

        frame = bytearray(16)
        frame[0] = header
        frame[1] = flag

        ps1 = old_sample
        ps2 = older_sample

        for i in range(28):
            raw = best_nibbles[i]
            nib = raw & 0x0F

            byte_idx = 2 + (i >> 1)
            if (i & 1) == 0:
                frame[byte_idx] = nib
            else:
                frame[byte_idx] |= (nib << 4)

            shift_amt = 12 - best_shift
            if shift_amt < 0:
                shift_amt = 0
            elif shift_amt > 24:
                shift_amt = 24

            shifted = raw << shift_amt

            if best_filter == 0:
                pred = 0
            elif best_filter == 1:
                pred = (coeff1 * ps1 + 32) // 64
            else:
                pred = (coeff1 * ps1 + coeff2 * ps2 + 32) // 64

            decoded = shifted + pred

            if decoded < -0x8000:
                decoded = -0x8000
            elif decoded > 0x7FFF:
                decoded = 0x7FFF

            ps2 = ps1
            ps1 = decoded

        old_sample = ps1
        older_sample = ps2

        out += frame
        pos += 28

    # Mark last frame as end (flag 0x03)
    if len(out) >= 16:
        out = bytearray(out)
        out[-15] = 0x03
        out = bytes(out)

    return out

def decode_psx_adpcm_mono(adpcm: bytes) -> np.ndarray:
    """
    Core decoder for the custom PSX ADPCM produced by your encode_psx_adpcm_mono.

    Frame layout (16 bytes):
        byte 0: header = (filter << 4) | shift
            - high nibble: filter index (0..4)
            - low  nibble: shift (0..12 in encoder)
        byte 1: flag (ignored here; encoder sets 0x03 on last frame)
        bytes 2..15: packed 28 4-bit nibbles (low nibble first)

    Per-sample reconstruction:
        shift_amt = clamp(12 - shift, 0, 24)
        pred = {
            0: 0
            1: (c0 * ps1 + 32) // 64
            2..4: (c0 * ps1 + c1 * ps2 + 32) // 64
        }
        sample = (signed_nib << shift_amt) + pred
        clamp sample to int16
    """
    if not adpcm:
        return np.array([], dtype=np.int16)

    if _native.LIBRARY is not None:
        return _native.psx_decode(adpcm)

    total_bytes = len(adpcm)
    num_blocks = total_bytes // 16
    if num_blocks == 0:
        return np.array([], dtype=np.int16)

    num_samples = num_blocks * 28
    samples = np.empty(num_samples, dtype=np.int16)

    # Predictor state as in encoder
    ps1 = 0
    ps2 = 0
    write_idx = 0

    for blk in range(num_blocks):
        block_start = blk * 16
        block = adpcm[block_start:block_start + 16]
        if len(block) < 16:
            break

        header = block[0]
        shift = header & 0x0F
        filt  = (header >> 4) & 0x0F

        if filt > 4:
            filt = 4

        # Same shift range as encoder: 0..12 used; it clamps shift_amt to 0..24.
        # We keep shift as-is and reproduce shift_amt = 12 - shift with clamping.
        c0, c1 = PSX_ADPCM_COEFFS[filt]
        c0 = int(c0)
        c1 = int(c1)

        s1 = int(ps1)
        s2 = int(ps2)

        for i in range(28):
            byte_index = 2 + (i >> 1)
            b = block[byte_index]

            if (i & 1) == 0:
                nibble = b & 0x0F
            else:
                nibble = (b >> 4) & 0x0F

            # sign-extend 4-bit
            if nibble & 0x08:
                signed_nib = nibble - 0x10
            else:
                signed_nib = nibble

            # Recompute shift_amt exactly as in encoder
            shift_amt = 12 - shift
            if shift_amt < 0:
                shift_amt = 0
            elif shift_amt > 24:
                shift_amt = 24

            # Predict like encoder
            if filt == 0:
                pred = 0
            elif filt == 1:
                pred = (c0 * s1 + 32) // 64
            else:
                pred = (c0 * s1 + c1 * s2 + 32) // 64

            sample = (signed_nib << shift_amt) + pred

            # Clamp to 16-bit
            if sample < -0x8000:
                sample = -0x8000
            elif sample > 0x7FFF:
                sample = 0x7FFF

            samples[write_idx] = np.int16(sample)
            write_idx += 1

            s2 = s1
            s1 = int(sample)

        ps1, ps2 = s1, s2

    if write_idx != num_samples:
        samples = samples[:write_idx]

    return samples

def audible_length(adpcm, *, honour_end=True):
    """Bytes of ``adpcm`` the SPU actually plays.

    Sony tools close a sample with an end-marker frame (flag 0x07, data 0x77…)
    which must not be decoded: it is an audible click. With ``honour_end`` the
    sample also stops after the first frame carrying the loop-end bit (flag & 1),
    i.e. it is played once, as a preview or conversion expects.
    """
    blocks = len(adpcm) // 16
    if not blocks:
        return 0
    flags = np.frombuffer(bytes(adpcm[:blocks * 16]), dtype=np.uint8)[1::16]
    marker = np.flatnonzero(flags == 0x07)
    if honour_end:
        ends = np.flatnonzero((flags & 1) & (flags != 0x07))
        candidates = [int(marker[0]) * 16] if marker.size else []
        if ends.size:
            candidates.append((int(ends[0]) + 1) * 16)
        return min(candidates) if candidates else blocks * 16
    # Streams may use loop bits at buffer boundaries; only drop trailing end markers.
    end = blocks
    while end and flags[end - 1] == 0x07:
        end -= 1
    return end * 16


def decode_headerless_psx_adpcm_mono(data: bytes, skip_bytes: int = 0x10) -> np.ndarray:
    """
    Decode a 'headerless ADPCM' .bin file written as:

        out_data = b"\\x00" * 0x10 + encode_psx_adpcm_mono(pcm)

    i.e., 0x10 zero bytes followed by the raw frames from the encoder,
    with no extra control bytes in the data region.
    """
    if not data or len(data) <= skip_bytes:
        return np.array([], dtype=np.int16)

    adpcm = data[skip_bytes:]
    return decode_psx_adpcm_mono(adpcm[:audible_length(adpcm, honour_end=False)])
