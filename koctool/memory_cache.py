"""Bounded, disposable session data. Never creates files or directories."""
from collections import OrderedDict
from threading import RLock


class MemoryCache:
    def __init__(self,limit):
        self.limit=limit;self._size=0;self._items=OrderedDict();self._lock=RLock()

    def get(self,key):
        with self._lock:
            value=self._items.get(key)
            if value is not None:self._items.move_to_end(key)
            return value

    def put(self,key,value):
        value=bytes(value)
        with self._lock:
            old=self._items.pop(key,None)
            if old is not None:self._size-=len(old)
            if len(value)>self.limit:return
            self._items[key]=value;self._size+=len(value)
            while self._size>self.limit:
                _,old=self._items.popitem(last=False);self._size-=len(old)

    def clear(self):
        with self._lock:self._items.clear();self._size=0
