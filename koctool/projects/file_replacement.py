"""Immutable whole-file edits staged until the user saves or rebuilds."""
from dataclasses import dataclass


@dataclass(frozen=True)
class FileReplacement:
    data: bytes

    @property
    def size(self):return len(self.data)

    @property
    def chunks(self):return (self.data,)

    def to_bytes(self):return self.data
