"""Shared game text and executable labels, without loading model archives."""
from dataclasses import dataclass
from pathlib import Path

from koctool.iso.inventory_reader import IsoImage
from koctool.model.edit_text import EditText
from koctool.projects.file_replacement import FileReplacement


@dataclass
class TextEditorAssets:
    profile: str
    text: EditText
    executable: bytes
    executable_key: str
    original_executable: bytes = b''
    text_files: tuple = ()

    @classmethod
    def open(cls,path,edits=None,files=None,*,progress=None):
        if progress:progress('Reading game text…',0)
        edits=edits or {};files=files or {}
        with IsoImage(path) as iso:
            text=EditText.open(iso,edits,files)
            entry=next(e for e in iso.entries if e.name==iso.serial)
            replacement=files.get(entry.path)
            executable=(replacement.data if isinstance(replacement,FileReplacement) else
                        Path(replacement).read_bytes() if replacement else iso.read_entry(entry))
            from koctool.archive.catalog_cache import index_cached
            text_files=tuple(r for r in index_cached(text.original_document,text.archive,
                progress=(lambda message,value:progress(message,5+value*.9)) if progress else None) if r.info.text)
            return cls(iso.serial,text,executable,entry.path,
                       iso.read_entry(entry) if replacement else executable,text_files)

    @property
    def iso_key(self):return self.text.iso_key

    def install(self,changes):self.text.install(changes)

    def category(self,cat):return self.text.categories.get(str(cat),[])
