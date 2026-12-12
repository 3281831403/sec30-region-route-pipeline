"""Bounded store for assembled assignment lists.

Keys are the full question triple ``(region, ceiling, take)``.  When a fresh key
arrives at a full store the least recently used resident leaves; a capacity of
zero keeps nothing.

A list is never handed out by reference: the shelf keeps its own copies of the
row dicts and every fetch returns fresh lists and fresh dicts, so a caller that
clears, edits or appends to an answer cannot poison the next answer for the same
question.
"""

from __future__ import annotations

from collections import OrderedDict


def _copy_rows(rows):
    """Deep-enough copy: every row value is an int or a str."""
    return [dict(row) for row in rows]


class Cache:
    """A small key/value store with a resident cap."""

    def __init__(self, capacity=8):
        self.capacity = max(0, int(capacity))
        self._data = OrderedDict()
        self.hits = 0
        self.misses = 0

    def fetch(self, key):
        if key in self._data:
            self.hits += 1
            self._data.move_to_end(key)
            # Hand the caller an isolated copy, never the shelf resident.
            return _copy_rows(self._data[key])
        self.misses += 1
        return None

    def store(self, key, rows):
        if self.capacity <= 0:
            return
        resident = _copy_rows(rows)
        if key in self._data:
            self._data[key] = resident
            self._data.move_to_end(key)
            return
        self._data[key] = resident
        while len(self._data) > self.capacity:
            self._data.popitem(last=False)

    def stats(self):
        return {"hits": self.hits, "misses": self.misses, "size": len(self._data)}

    def keys(self):
        return list(self._data)
