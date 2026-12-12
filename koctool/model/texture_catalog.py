"""Cache texture upload metadata; finding materials never decodes image pixels."""
from koctool.archive.file_ids import format_file_id
import hashlib
import json
import threading
from collections import OrderedDict
from koctool.memory_cache import MemoryCache
from koctool.codecs.LZSS import decompress_comp
from koctool.model.materials import texture_signatures

SIGNATURES=MemoryCache(8*1024*1024)


class TextureSourceIndex:
    """One reusable index and bounded decoded-image cache per archive snapshot."""
    def __init__(self, entries):
        self.entries = tuple(entries)
        self._records = None
        self._by_signature = None
        self._lock = threading.RLock()
        self._pictures = OrderedDict()
        self._payloads = OrderedDict()
        self._payload_bytes = 0
        self._bytes = 0
        self.selected_sets = {}
        self._related = None
        self._related_lock = threading.Lock()

    def related_context(self, loader):
        with self._related_lock:
            if self._related is None:
                self._related = TextureSourceIndex(loader())
            return self._related

    def records(self):
        with self._lock:
            if self._records is None:
                self._records = index_sources(self.entries)
            return self._records

    def matching_records(self, materials):
        records = self.records()
        with self._lock:
            if self._by_signature is None:
                self._by_signature = {}
                for i, (_, signatures) in enumerate(records):
                    for signature in signatures:
                        self._by_signature.setdefault(tuple(signature), set()).add(i)
            indices = set()
            for material in materials.values():
                indices.update(self._by_signature.get(material.signature, ()))
            return [records[i] for i in sorted(indices)]

    def pictures(self, entry):
        from koctool.model.textures import load_texture_data
        key = id(entry)
        with self._lock:
            if key in self._pictures:
                self._pictures.move_to_end(key)
                return self._pictures[key][0]
            name = entry.filename or f'file{format_file_id(entry.index)}{entry.ext}'
            pictures = load_texture_data(self.payload(entry), name)
            size = sum(p[1].width*p[1].height*4 for p in pictures)
            if size <= 32*1024*1024:
                self._pictures[key] = pictures, size, entry
                self._bytes += size
                while self._bytes > 64*1024*1024:
                    _, (_, removed, _) = self._pictures.popitem(last=False)
                    self._bytes -= removed
            return pictures

    def payload(self, entry):
        """Decompress each texture source once, reusing it across colours."""
        from koctool.viewers.ArchivePreview import preview_payload
        key=id(entry)
        with self._lock:
            if key in self._payloads:
                self._payloads.move_to_end(key)
                return self._payloads[key][0]
            raw=preview_payload(entry.data,entry.block_size,entry.uncomp_size,bool(entry.comp_flag))
            self._payloads[key]=(raw,entry);self._payload_bytes+=len(raw)
            while self._payload_bytes>32*1024*1024 and len(self._payloads)>1:
                _,(removed,_)=self._payloads.popitem(last=False);self._payload_bytes-=len(removed)
            return raw


def source_signatures(entry):
    raw = entry.data
    head = decompress_comp(raw[:512], 256) if entry.comp_flag else raw[:256]
    try:
        return texture_signatures(head, entry.uncomp_size)
    except ValueError:
        data = decompress_comp(raw, max_output_size=entry.uncomp_size) if entry.comp_flag else raw[:entry.uncomp_size]
        return texture_signatures(data)


def index_sources(entries, progress=None, cancelled=None):
    result = []
    for i,entry in enumerate(entries):
        if cancelled and cancelled.is_set():return []
        key=(entry.uncomp_size,bool(entry.comp_flag),hashlib.sha256(entry.data).digest())
        saved=SIGNATURES.get(key)
        if saved is None:
            try:signatures=source_signatures(entry)
            except ValueError:signatures=()
            SIGNATURES.put(key,json.dumps(signatures).encode())
        else:signatures=tuple(tuple(s) for s in json.loads(saved))
        result.append((entry,signatures))
        if progress and (i%100==0 or i+1==len(entries)):progress(i+1,len(entries))
    return result
