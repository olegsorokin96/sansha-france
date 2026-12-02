# Extracted from Odoo 19 odoo/tools/misc.py (LGPL-3).
# https://github.com/odoo/odoo/blob/19.0/odoo/tools/misc.py
# Exact OrderedSet class; its imports are isolated to keep the regression test
# runnable without the complete Odoo server.
from collections.abc import MutableSet, Iterable
from functools import reduce
import itertools
import typing
T = typing.TypeVar('T')

class OrderedSet(MutableSet[T], typing.Generic[T]):
    """ A set collection that remembers the elements first insertion order. """
    __slots__ = ['_map']

    def __init__(self, elems: Iterable[T] = ()):
        self._map: dict[T, None] = dict.fromkeys(elems)

    def __contains__(self, elem):
        return elem in self._map

    def __iter__(self):
        return iter(self._map)

    def __len__(self):
        return len(self._map)

    def add(self, elem):
        self._map[elem] = None

    def discard(self, elem):
        self._map.pop(elem, None)

    def update(self, elems):
        self._map.update(zip(elems, itertools.repeat(None)))

    def difference_update(self, elems):
        for elem in elems:
            self.discard(elem)

    def __repr__(self):
        return f'{type(self).__name__}({list(self)!r})'

    def intersection(self, *others):
        return reduce(OrderedSet.__and__, others, self)

    def copy(self):
        new_set = OrderedSet()
        new_set._map = self._map.copy()  # Atomic dict copy
        return new_set

