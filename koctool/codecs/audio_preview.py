"""Bounded, cancellable audio previews through the bundled FFmpeg decoder."""
from concurrent.futures import CancelledError
import io

import numpy as np


def decode_stream(data,cancelled=None,*,max_bytes=128*1024*1024):
    import av
    chunks=[];samples=0
    if cancelled is not None and cancelled.is_set():return None
    with av.open(io.BytesIO(data)) as container:
        stream=next(iter(container.streams.audio),None)
        if stream is None:raise ValueError('The selected file contains no audio.')
        rate=stream.codec_context.sample_rate
        channels=len(stream.codec_context.layout.channels)
        if channels not in (1,2) or not 1000<=rate<=192000:
            raise ValueError('Expected mono or stereo audio with a valid sample rate.')
        resampler=av.AudioResampler(format='s16',layout='mono' if channels==1 else 'stereo',rate=rate)
        def append(frame):
            nonlocal samples
            chunk=frame.to_ndarray().reshape(-1,channels)
            samples+=chunk.size
            if samples*2>max_bytes:raise ValueError('Decoded audio exceeds the preview memory limit.')
            chunks.append(chunk)
        for frame in container.decode(stream):
            if cancelled is not None and cancelled.is_set():return None
            for converted in resampler.resample(frame):append(converted)
        for frame in resampler.resample(None):append(frame)
    if cancelled is not None and cancelled.is_set():return None
    if not chunks:raise ValueError('The selected file contains no audio samples.')
    return np.concatenate(chunks),rate


def decode_adx(data,cancelled=None,*,max_bytes=256*1024*1024):
    from koctool.codecs.adx import AdxDecoder
    if cancelled is not None and cancelled.is_set():raise CancelledError()
    header=AdxDecoder.read_header(io.BytesIO(data))
    if (header.EncodingType,header.FrameSize,header.BitDepth)!=(3,18,4):
        raise ValueError('Unsupported ADX encoding.')
    if header.ChannelCount not in (1,2) or not 1000<=header.SampleRate<=192000 or header.SampleCount<=0:
        raise ValueError('Invalid ADX sample metadata.')
    if header.SampleCount*header.ChannelCount*2>max_bytes:
        raise ValueError('Decoded audio exceeds the preview memory limit.')
    frames=(header.SampleCount+31)//32
    if header.DataOffset<24 or header.DataOffset+frames*18*header.ChannelCount>len(data):
        raise ValueError('The ADX sample data is truncated.')
    # Allow only the final block's padding beyond the declared sample count.
    result=decode_stream(data,cancelled,max_bytes=max_bytes+31*header.ChannelCount*2)
    if result is None:raise CancelledError()
    pcm,rate=result
    if rate!=header.SampleRate or pcm.shape[1]!=header.ChannelCount or len(pcm)<header.SampleCount:
        raise ValueError('Decoded ADX samples do not match the header.')
    return pcm[:header.SampleCount],rate


# Headerless ACTU voice ADPCM plays at 48 kHz in both games (the media player,
# wrestler_audio and part_sound_import all use this rate).
HEADERLESS_ADPCM_RATE=48000


def decode_audio_bytes(data,format,cancelled=None,*,raw_rate=HEADERLESS_ADPCM_RATE,max_bytes=256*1024*1024):
    """Preview native audio directly from archive bytes, with no scratch files."""
    if cancelled is not None and cancelled.is_set():raise CancelledError()
    if format=='adx':return decode_adx(data,cancelled,max_bytes=max_bytes)
    if format=='vag':
        from koctool.codecs.vag import parse_vag_header,decode_vag_from_bytes
        header=parse_vag_header(data[:48])
        if header.Channels!=1 or header.DataSize<32 or header.DataSize+48>len(data):
            raise ValueError('Expected a complete mono KOC VAG file.')
        if (header.DataSize-16)//16*28*2>max_bytes:
            raise ValueError('Decoded audio exceeds the preview memory limit.')
        pcm,rate,_,_=decode_vag_from_bytes(data)
        pcm=np.asarray(pcm,dtype=np.int16).reshape(-1,1)
    elif format in ('adpcm','bin'):
        from koctool.codecs.psx_adpcm import decode_headerless_psx_adpcm_mono
        if len(data)<32 or len(data)%16 or not 1000<=raw_rate<=192000:
            raise ValueError('Headerless ADPCM needs complete 16-byte blocks and a valid sample rate.')
        if (len(data)-16)//16*28*2>max_bytes:
            raise ValueError('Decoded audio exceeds the preview memory limit.')
        pcm=decode_headerless_psx_adpcm_mono(data,skip_bytes=16).reshape(-1,1);rate=raw_rate
    else:
        result=decode_stream(data,cancelled,max_bytes=max_bytes)
        if result is None:raise CancelledError()
        pcm,rate=result
    if cancelled is not None and cancelled.is_set():raise CancelledError()
    if not len(pcm):raise ValueError('The input contains no audio samples.')
    return pcm,rate


def waveform_peaks(pcm,bins=2048):
    """Reduce the waveform without making a full int32 copy of the track."""
    step=max(1,(len(pcm)+bins-1)//bins);whole=len(pcm)//step*step
    blocks=pcm[:whole].reshape(-1,step,pcm.shape[1])
    low=blocks.min(axis=(1,2)).astype(np.int32)
    high=blocks.max(axis=(1,2)).astype(np.int32)
    peaks=np.maximum(-low,high)
    if whole<len(pcm):
        tail=pcm[whole:]
        peaks=np.append(peaks,max(-int(tail.min()),int(tail.max())))
    return peaks/32768
