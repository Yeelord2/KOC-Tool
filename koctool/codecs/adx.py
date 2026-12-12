# modules/adx.py

import math
import struct
import wave

import numpy as np
from koctool.codecs import native_codec as _native

BLOCK_SIZE = 18
BLOCK_SAMPLES = 32
COEFF_BITS = 12


class AdxHeader:
    def __init__(self):
        self.Magic = 0
        self.HeaderSize = 0
        self.EncodingType = 0
        self.FrameSize = 0
        self.BitDepth = 0
        self.ChannelCount = 0
        self.SampleRate = 0
        self.SampleCount = 0
        self.HighpassFreq = 0
        self.Version = 0
        self.Revision = 0
        self.DataOffset = 0


class AdxDecoder:
    @staticmethod
    def read_header(f) -> AdxHeader:
        base_hdr_fmt = ">HHBBBBiiHBB"
        base_hdr_size = struct.calcsize(base_hdr_fmt)
        base_data = f.read(base_hdr_size)
        if len(base_data) < base_hdr_size:
            raise ValueError("File too small for base ADX header")

        (
            magic,
            header_size,
            encoding_type,
            frame_size,
            bit_depth,
            channel_count,
            sample_rate,
            sample_count,
            highpass_freq,
            version,
            revision,
        ) = struct.unpack(base_hdr_fmt, base_data)

        if magic != 0x8000:
            raise ValueError(f"Not an ADX file (magic=0x{magic:04X})")

        hdr = AdxHeader()
        hdr.Magic = magic
        hdr.HeaderSize = header_size
        hdr.EncodingType = encoding_type
        hdr.FrameSize = frame_size
        hdr.BitDepth = bit_depth
        hdr.ChannelCount = channel_count
        hdr.SampleRate = sample_rate
        hdr.SampleCount = sample_count
        hdr.HighpassFreq = highpass_freq
        hdr.Version = version
        hdr.Revision = revision
        hdr.DataOffset = header_size + 4

        if hdr.EncodingType != 3 or hdr.FrameSize != BLOCK_SIZE or hdr.BitDepth != 4:
            print(
                "Warning: ADX format not (enc=3, frame=18, bits=4). Got:",
                hdr.EncodingType,
                hdr.FrameSize,
                hdr.BitDepth,
            )

        return hdr

    @staticmethod
    def ff_adx_calculate_coeffs(cutoff: int, sample_rate: int, bits: int = COEFF_BITS):
        if cutoff <= 0 or sample_rate <= 0:
            c0 = int(0.9375 * (1 << bits))
            c1 = int(-0.421875 * (1 << bits))
            return [c0, c1]

        a = math.sqrt(2.0) - math.cos(2.0 * math.pi * cutoff / sample_rate)
        b = math.sqrt(2.0) - 1.0
        inner = (a + b) * (a - b)
        if inner < 0.0:
            inner = 0.0
        c = (a - math.sqrt(inner)) / b

        coeff0 = int(round(c * 2.0 * (1 << bits)))
        coeff1 = int(round(-(c * c) * (1 << bits)))
        return [coeff0, coeff1]

    @staticmethod
    def decode_block(scale: int, data: bytes, prev_s1: int, prev_s2: int, coeff: list):
        s1 = int(prev_s1)
        s2 = int(prev_s2)
        c0, c1 = coeff
        scale = int(scale)

        adpcm = np.frombuffer(data, dtype=np.uint8)
        hi = (adpcm >> 4) & 0x0F
        lo = adpcm & 0x0F
        hi = hi.astype(np.int16)
        lo = lo.astype(np.int16)
        hi[hi >= 8] -= 16
        lo[lo >= 8] -= 16

        d = np.empty(BLOCK_SAMPLES, dtype=np.int16)
        d[0::2] = hi
        d[1::2] = lo

        pcm = np.zeros(BLOCK_SAMPLES, dtype=np.int16)
        for i in range(BLOCK_SAMPLES):
            di = int(d[i])
            pred = (c0 * s1 + c1 * s2) >> COEFF_BITS
            s0 = di * scale + pred
            if s0 > 32767:
                s0 = 32767
            elif s0 < -32768:
                s0 = -32768
            pcm[i] = s0
            s2 = s1
            s1 = s0

        return pcm, s1, s2

    @staticmethod
    def decode_to_pcm(path: str, hdr: AdxHeader):
        channels = hdr.ChannelCount
        if hdr.FrameSize != BLOCK_SIZE:
            raise ValueError(
                f"Unexpected FrameSize {hdr.FrameSize}, expected {BLOCK_SIZE}"
            )

        coeff = AdxDecoder.ff_adx_calculate_coeffs(
            hdr.HighpassFreq, hdr.SampleRate, COEFF_BITS
        )

        pcm_chunks = []
        s1 = [0] * channels
        s2 = [0] * channels

        with open(path, "rb") as f:
            f.seek(hdr.DataOffset, 0)

            while True:
                block = f.read(BLOCK_SIZE * channels)
                if len(block) < BLOCK_SIZE * channels:
                    break

                out = np.zeros((BLOCK_SAMPLES, channels), dtype=np.int16)

                for ch in range(channels):
                    off = ch * BLOCK_SIZE
                    ch_block = block[off: off + BLOCK_SIZE]

                    scale = struct.unpack(">h", ch_block[:2])[0]
                    if scale & 0x8000:
                        return AdxDecoder._finalize_pcm(pcm_chunks, hdr)

                    if scale == 0:
                        scale = 1

                    data = ch_block[2: 2 + 16]
                    if len(data) != 16:
                        return AdxDecoder._finalize_pcm(pcm_chunks, hdr)

                    pcm_ch, s1[ch], s2[ch] = AdxDecoder.decode_block(
                        scale, data, s1[ch], s2[ch], coeff
                    )
                    out[:, ch] = pcm_ch

                interleaved = out.flatten(order="C")
                pcm_chunks.append(interleaved)

        return AdxDecoder._finalize_pcm(pcm_chunks, hdr)

    @staticmethod
    def decode_to_pcm_from_bytes(data: bytes, hdr: AdxHeader):
        """Same as decode_to_pcm, but operates on an in-memory bytes object."""
        channels = hdr.ChannelCount
        if hdr.FrameSize != BLOCK_SIZE:
            raise ValueError(
                f"Unexpected FrameSize {hdr.FrameSize}, expected {BLOCK_SIZE}"
            )

        coeff = AdxDecoder.ff_adx_calculate_coeffs(
            hdr.HighpassFreq, hdr.SampleRate, COEFF_BITS
        )

        pcm_chunks = []
        s1 = [0] * channels
        s2 = [0] * channels

        offset = hdr.DataOffset
        data_len = len(data)

        while True:
            if offset + BLOCK_SIZE * channels > data_len:
                break

            block = data[offset: offset + BLOCK_SIZE * channels]
            offset += BLOCK_SIZE * channels

            out = np.zeros((BLOCK_SAMPLES, channels), dtype=np.int16)

            for ch in range(channels):
                off = ch * BLOCK_SIZE
                ch_block = block[off: off + BLOCK_SIZE]

                scale = struct.unpack(">h", ch_block[:2])[0]
                if scale & 0x8000:
                    return AdxDecoder._finalize_pcm(pcm_chunks, hdr)

                if scale == 0:
                    scale = 1

                adpcm_data = ch_block[2: 2 + 16]
                if len(adpcm_data) != 16:
                    return AdxDecoder._finalize_pcm(pcm_chunks, hdr)

                pcm_ch, s1[ch], s2[ch] = AdxDecoder.decode_block(
                    scale, adpcm_data, s1[ch], s2[ch], coeff
                )
                out[:, ch] = pcm_ch

            interleaved = out.flatten(order="C")
            pcm_chunks.append(interleaved)

        return AdxDecoder._finalize_pcm(pcm_chunks, hdr)

    @staticmethod
    def _finalize_pcm(pcm_chunks, hdr: AdxHeader):
        if not pcm_chunks:
            return np.zeros(0, dtype=np.int16)
        pcm_all = np.concatenate(pcm_chunks)
        if hdr.SampleCount > 0:
            max_samples = hdr.SampleCount * hdr.ChannelCount
            if len(pcm_all) > max_samples:
                pcm_all = pcm_all[:max_samples]
        return pcm_all


def save_pcm_as_wav(filename, pcm: np.ndarray, sample_rate: int, channels: int):
    if pcm is None or len(pcm) == 0:
        raise ValueError("No PCM data to save")

    if not filename.lower().endswith(".wav"):
        filename += ".wav"

    with wave.open(filename, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm.tobytes())


class AdxEncoderContext:
    def __init__(self, channels: int, sample_rate: int, cutoff: int = 500):
        if channels < 1 or channels > 2:
            raise ValueError("Only 1 or 2 channels supported")

        self.channels = channels
        self.sample_rate = sample_rate
        self.cutoff = cutoff
        self.coeff = AdxDecoder.ff_adx_calculate_coeffs(
            cutoff, sample_rate, COEFF_BITS
        )
        self.prev_s1 = [0] * channels
        self.prev_s2 = [0] * channels


def adx_encode_block(
    ctx: AdxEncoderContext, adx_buf: bytearray, wav_block: np.ndarray, ch: int
):
    coeff0, coeff1 = ctx.coeff
    channels = ctx.channels
    s1 = ctx.prev_s1[ch]
    s2 = ctx.prev_s2[ch]

    max_d = 0
    min_d = 0
    for j in range(BLOCK_SAMPLES):
        s0 = int(wav_block[j * channels + ch])
        d = s0 + ((-coeff0 * s1 - coeff1 * s2) >> COEFF_BITS)
        if d > max_d:
            max_d = d
        if d < min_d:
            min_d = d
        s2 = s1
        s1 = s0

    if max_d == 0 and min_d == 0:
        ctx.prev_s1[ch] = s1
        ctx.prev_s2[ch] = s2
        for i in range(BLOCK_SIZE):
            adx_buf[i] = 0
        return

    if max_d // 7 > -min_d // 8:
        scale = max_d // 7
    else:
        scale = -min_d // 8

    if scale == 0:
        scale = 1

    adx_buf[0] = (scale >> 8) & 0xFF
    adx_buf[1] = scale & 0xFF

    s1 = ctx.prev_s1[ch]
    s2 = ctx.prev_s2[ch]
    out_index = 2
    nibble_acc = 0
    nibble_count = 0

    for j in range(BLOCK_SAMPLES):
        s0 = int(wav_block[j * channels + ch])
        d = s0 + ((-coeff0 * s1 - coeff1 * s2) >> COEFF_BITS)

        q = (d + (scale // 2)) // scale
        if q > 7:
            q = 7
        elif q < -8:
            q = -8

        nib = q & 0x0F
        if nibble_count == 0:
            nibble_acc = nib << 4
            nibble_count = 1
        else:
            nibble_acc |= nib
            adx_buf[out_index] = nibble_acc & 0xFF
            out_index += 1
            nibble_count = 0

        s0r = q * scale + ((coeff0 * s1 + coeff1 * s2) >> COEFF_BITS)
        if s0r > 32767:
            s0r = 32767
        elif s0r < -32768:
            s0r = -32768
        s2 = s1
        s1 = s0r

    ctx.prev_s1[ch] = s1
    ctx.prev_s2[ch] = s2

    while out_index < BLOCK_SIZE:
        adx_buf[out_index] = 0
        out_index += 1


def adx_write_header_v4(
    sample_rate: int, channels: int, sample_count: int, cutoff: int = 500
) -> bytes:
    buf = bytearray()
    buf += struct.pack(">H", 0x8000)
    buf += struct.pack(">H", 0x0024)
    buf += struct.pack("BBBB", 3, BLOCK_SIZE, 4, channels)
    buf += struct.pack(">I", sample_rate)
    buf += struct.pack(">I", sample_count)
    buf += struct.pack(">H", cutoff)
    buf += struct.pack("BB", 4, 0)
    buf += struct.pack(">I", 0)
    buf += struct.pack(">I", 0)
    buf += struct.pack(">I", 0)
    buf += struct.pack(">H", 0)
    buf += b"(c)CRI"
    return bytes(buf)


def wav_to_adx(wav_path: str, adx_path: str):
    with wave.open(wav_path, "rb") as wf:
        nch = wf.getnchannels()
        sr = wf.getframerate()
        sw = wf.getsampwidth()
        nframes = wf.getnframes()

        if sw != 2:
            raise ValueError("Only 16-bit WAV supported")
        if nch < 1 or nch > 2:
            raise ValueError("Only mono or stereo WAV supported")

        wav_data = wf.readframes(nframes)
        pcm = np.frombuffer(wav_data, dtype="<i2")

    data = pcm_to_adx(pcm.reshape(-1, nch), sr)
    with open(adx_path, "wb") as output:
        output.write(data)


def pcm_to_adx(pcm, sample_rate):
    """Encode native ADX directly from interleaved PCM, including its end block."""
    pcm = np.asarray(pcm, dtype=np.int16)
    if pcm.ndim != 2 or pcm.shape[1] not in (1, 2) or not len(pcm):
        raise ValueError("Expected nonempty mono or stereo PCM.")
    nframes, nch = pcm.shape
    if _native.LIBRARY is not None:
        ctx = AdxEncoderContext(channels=nch, sample_rate=sample_rate, cutoff=500)
        return (adx_write_header_v4(sample_rate, nch, nframes, cutoff=ctx.cutoff)
                + _native.adx_frames(pcm, ctx.coeff) + b"\x80\x01\x00\x0e" + bytes(14))
    pcm = pcm.reshape(-1)
    ctx = AdxEncoderContext(channels=nch, sample_rate=sample_rate, cutoff=500)
    blocks = (nframes + BLOCK_SAMPLES - 1) // BLOCK_SAMPLES
    output = bytearray(adx_write_header_v4(sample_rate, nch, nframes, cutoff=ctx.cutoff))
    for b in range(blocks):
        start = b * BLOCK_SAMPLES
        end = min((b + 1) * BLOCK_SAMPLES, nframes)
        block = np.zeros(BLOCK_SAMPLES * nch, dtype=np.int16)
        block[:(end-start)*nch] = pcm[start*nch:end*nch]
        for ch in range(nch):
            encoded = bytearray(BLOCK_SIZE)
            adx_encode_block(ctx, encoded, block, ch)
            output.extend(encoded)
    # CRI streaming playback needs this even when sample-count decoders don't.
    output.extend(b'\x80\x01\x00\x0e' + bytes(14))
    return bytes(output)


def validate_adx_termination(data):
    """Check the end block of standard 18-byte ADX streams before injection."""
    if len(data) < 20 or data[:2] != b'\x80\x00':
        raise ValueError('Invalid ADX header.')
    encoding, block_size, sample_bits, channels = struct.unpack_from('4B', data, 4)
    if (encoding, block_size, sample_bits) != (3, 18, 4) or channels not in (1, 2):
        raise ValueError('Unsupported ADX stream layout.')
    start = struct.unpack_from('>H', data, 2)[0] + 4
    if start < 20 or data[start-6:start] != b'(c)CRI':
        raise ValueError('Invalid ADX data offset.')
    samples = struct.unpack_from('>I', data, 12)[0]
    end = start + ((samples + 31) // 32) * block_size * channels
    if len(data) < end + 4 or data[end:end+2] != b'\x80\x01':
        raise ValueError('ADX stream is missing its end block.')
    padding = struct.unpack_from('>H', data, end + 2)[0]
    if padding < block_size - 4 or len(data) < end + 4 + padding:
        raise ValueError('ADX end block is truncated.')
