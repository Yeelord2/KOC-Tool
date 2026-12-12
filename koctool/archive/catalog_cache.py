"""Catalogues keyed by complete source bytes and context, reused across sessions.

Identifying every entry of a large archive takes seconds to tens of seconds and
depends only on the archive bytes and the classifier code. Results are kept in
memory, and on disk under %LOCALAPPDATA%\\KOCTool\\catalog-cache keyed by the
archive digest *and* a hash of the archive/codec sources, so any code change
invalidates them. The disk format is tagged JSON (never pickle), and every
loaded row is checked against the archive's own table before use.
"""
from dataclasses import fields as dataclass_fields
import hashlib
import json
import os
from pathlib import Path
import pickle
import tempfile
import weakref
import zlib

from koctool.archive.catalog import CatalogRow, index_archive
from koctool.archive.file_types import AssetType
from koctool.memory_cache import MemoryCache

VERSION=9
CACHE=MemoryCache(32*1024*1024)
DISK_LIMIT=256*1024*1024
_CHUNK=8*1024*1024
# Content digests of immutable (bytes-backed) documents already seen this
# session, so re-indexing the same document never re-hashes its archive.
_DIGESTS={}
_CODE=None


def _forget(key):
    _DIGESTS.pop(key,None)


def _digest(document,progress=None):
    from koctool.archive.source_mapping import immutable
    data=document.data
    stable=immutable(data)
    memo=_DIGESTS.get(id(document)) if stable else None
    if memo is not None and memo[0]() is document:
        return memo[1]
    digest=hashlib.sha1()
    view=memoryview(data)
    try:
        for offset in range(0,len(view),_CHUNK):
            digest.update(view[offset:offset+_CHUNK])
            if progress:progress('Checking file identification…',min(3.,(offset+_CHUNK)*3/len(view)))
    finally:view.release()
    value=digest.digest()
    if stable:
        try:
            _DIGESTS[id(document)]=(weakref.ref(document,lambda _ref,key=id(document):_forget(key)),value)
        except TypeError:
            pass
    return value


def _code_hash():
    """Fingerprint of the classifier sources: a code change invalidates disk catalogues."""
    global _CODE
    if _CODE is None:
        root=Path(__file__).resolve().parents[1]
        digest=hashlib.sha1()
        for folder in ('archive','codecs'):
            for path in sorted((root/folder).glob('*.py')):
                digest.update(path.name.encode());digest.update(path.read_bytes())
        _CODE=digest.hexdigest()[:16]
    return _CODE


# ---------------------------------------------------------------- disk format
def _encode(value):
    if isinstance(value,tuple):return {'$t':[_encode(v) for v in value]}
    if isinstance(value,(bytes,bytearray)):return {'$b':bytes(value).hex()}
    if isinstance(value,list):return [_encode(v) for v in value]
    if isinstance(value,dict):
        if not all(isinstance(k,str) for k in value):raise TypeError('Unsupported catalogue key.')
        return {'$d':{k:_encode(v) for k,v in value.items()}}
    if value is None or isinstance(value,(bool,int,float,str)):return value
    raise TypeError(f'Unsupported catalogue value: {type(value).__name__}')


def _decode(value):
    if isinstance(value,list):return [_decode(v) for v in value]
    if isinstance(value,dict):
        if '$t' in value:return tuple(_decode(v) for v in value['$t'])
        if '$b' in value:return bytes.fromhex(value['$b'])
        if '$d' in value:return {k:_decode(v) for k,v in value['$d'].items()}
        raise ValueError('Unknown catalogue tag.')
    return value


def _dump(rows):
    info_fields=[f.name for f in dataclass_fields(AssetType)]
    row_fields=[f.name for f in dataclass_fields(CatalogRow)]
    payload=[{f:(_encode({k:getattr(r.info,k) for k in info_fields}) if f=='info' else _encode(getattr(r,f)))
              for f in row_fields} for r in rows]
    return zlib.compress(json.dumps(payload,ensure_ascii=False,separators=(',',':')).encode('utf-8'),6)


def _load(blob,document):
    rows=[]
    for record in json.loads(zlib.decompress(blob)):
        values={k:_decode(v) for k,v in record.items()}
        values['info']=AssetType(**values['info'])
        rows.append(CatalogRow(**values))
    if len(rows)!=len(document.entries):raise ValueError('Catalogue size differs.')
    for row,entry in zip(rows,document.entries):
        if (row.offset,row.stored,row.size,row.compressed)!=(entry.offset,entry.block_size,entry.uncomp_size,bool(entry.comp_flag)):
            raise ValueError('Catalogue does not match the archive table.')
    return rows


def _disk_path(key):
    base=os.environ.get('LOCALAPPDATA') or tempfile.gettempdir()
    name=hashlib.sha1(repr(key).encode()).hexdigest()
    return Path(base)/'KOCTool'/'catalog-cache'/f'{name}.json.z'


def _disk_read(key,document):
    try:
        return _load(_disk_path(key).read_bytes(),document)
    except (OSError,ValueError,TypeError,KeyError,zlib.error):
        return None


def _disk_write(key,rows):
    try:
        blob=_dump(rows)
        path=_disk_path(key);path.parent.mkdir(parents=True,exist_ok=True)
        descriptor,temporary=tempfile.mkstemp(dir=path.parent,suffix='.tmp')
        with os.fdopen(descriptor,'wb') as handle:handle.write(blob)
        os.replace(temporary,path)
        files=sorted(path.parent.glob('*.json.z'),key=lambda p:p.stat().st_mtime)
        total=sum(p.stat().st_size for p in files)
        while files and total>DISK_LIMIT:
            oldest=files.pop(0);total-=oldest.stat().st_size;oldest.unlink(missing_ok=True)
    except (OSError,TypeError,ValueError):
        pass


def index_cached(document,archive_name='',progress=None):
    """Reuse identification in this session (memory) and across sessions (verified disk cache)."""
    key=(VERSION,_digest(document,progress),len(document.data),document.game_format,document.kind,archive_name.upper())
    saved=CACHE.get(key)
    if saved is not None:
        try:
            rows=pickle.loads(zlib.decompress(saved))  # this process's own bytes, never read from disk
            if len(rows)!=len(document.entries):raise ValueError('Catalogue size differs.')
            if progress:progress(f'Reused identification for {len(rows):,} files',100)
            return rows
        except (ValueError,TypeError,KeyError,zlib.error,pickle.UnpicklingError,EOFError,AttributeError):pass
    disk_key=key+(_code_hash(),)
    rows=_disk_read(disk_key,document)
    if rows is None:
        rows=index_archive(document,archive_name=archive_name,
            progress=(lambda message,percent:progress(message,3+percent*.97)) if progress else None)
        _disk_write(disk_key,rows)
    elif progress:
        progress(f'Reused identification for {len(rows):,} files',100)
    CACHE.put(key,zlib.compress(pickle.dumps(rows,protocol=pickle.HIGHEST_PROTOCOL),1))
    return rows
