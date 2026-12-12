"""Verified compressed replacements, reused across sessions.

Compressing a large replacement is slow (the native encoder runs at a few MB/s)
and project loading used to recompress every staged entry each time. Results
are kept in memory and in a bounded per-user disk cache. A cached stream is only
used after it has been decoded and compared byte for byte with the asset, so a
stale or damaged cache file can never change what is built.
"""
import hashlib
import json
import os
from pathlib import Path
import struct
import tempfile

from koctool.archive.archive_injection import Replacement
from koctool.codecs.LZSS import decompress_comp,inspect_comp,CompressionError
from koctool.memory_cache import MemoryCache

MAX_ENTRY=16*1024*1024
MAX_TOTAL=256*1024*1024
DISK_LIMIT=1024*1024*1024
CACHE=MemoryCache(MAX_TOTAL)
HEADER=struct.Struct('<8s32sIIB32s')
MAGIC=b'KOCPREP1'


def _disk_folder():
    base=os.environ.get('LOCALAPPDATA') or tempfile.gettempdir()
    return Path(base)/'KOCTool'/'replacement-cache'


def _identity(document,index,asset,mode,game):
    entry=document.entries[index] if index<len(document.entries) else None
    original=memoryview(document.data)[entry.offset:entry.offset+entry.block_size] if entry else b''
    identity=(1,document.kind,document.game_format,game,mode,entry.comp_flag if entry else 0,entry.uncomp_size if entry else 0,
        hashlib.sha256(original).hexdigest(),hashlib.sha256(asset).hexdigest())
    return hashlib.sha256(json.dumps(identity).encode()).digest()


def _disk_read(key):
    try:
        return (_disk_folder()/(key.hex()+'.bin')).read_bytes()
    except OSError:
        return None


def _disk_write(key,blob):
    try:
        folder=_disk_folder();folder.mkdir(parents=True,exist_ok=True)
        target=folder/(key.hex()+'.bin')
        if target.exists():return
        descriptor,temporary=tempfile.mkstemp(dir=folder,suffix='.tmp')
        with os.fdopen(descriptor,'wb') as handle:handle.write(blob)
        os.replace(temporary,target)
        _prune(folder)
    except OSError:
        pass


def _prune(folder):
    files=sorted(folder.glob('*.bin'),key=lambda p:p.stat().st_mtime)
    total=sum(p.stat().st_size for p in files)
    while files and total>DISK_LIMIT:
        oldest=files.pop(0)
        try:
            total-=oldest.stat().st_size;oldest.unlink()
        except OSError:
            pass


def _validated(data,key,asset,size_limit=MAX_ENTRY):
    magic,saved_key,size,length,flag,digest=HEADER.unpack_from(data)
    wire=data[HEADER.size:]
    if (magic!=MAGIC or saved_key!=key or flag not in (0,1) or length!=len(wire)
            or length>size_limit or hashlib.sha256(wire).digest()!=digest):return None
    if flag:
        # A cache never replaces validation of the saved public asset.
        unpacked,end=inspect_comp(wire)
        if unpacked!=len(asset) or end!=len(wire):return None
        decoded=decompress_comp(wire,max_output_size=len(asset))
    else:decoded=wire
    if decoded!=asset:return None
    return size,flag,wire


def read(document,index,asset,mode,path,game):
    if mode!='Compress' or document.kind!='koc' or len(asset)>MAX_ENTRY:return None
    key=_identity(document,index,asset,mode,game)
    for source in ('memory','disk'):
        try:
            data=CACHE.get(key) if source=='memory' else _disk_read(key)
            if data is None:continue
            checked=_validated(data,key,asset)
            if checked is None:continue
            size,flag,wire=checked
            if source=='disk':CACHE.put(key,data)
            return Replacement(wire,size,flag,str(path))
        except (OSError,ValueError,struct.error,CompressionError):
            continue
    return None


def write(document,index,asset,mode,game,prepared):
    if mode!='Compress' or not prepared.comp_flag or document.kind!='koc':return
    if len(asset)>MAX_ENTRY or len(prepared.data)>MAX_ENTRY:return
    key=_identity(document,index,asset,mode,game)
    blob=HEADER.pack(MAGIC,key,prepared.uncomp_size,len(prepared.data),prepared.comp_flag,
        hashlib.sha256(prepared.data).digest())+prepared.data
    CACHE.put(key,blob)
    _disk_write(key,blob)
