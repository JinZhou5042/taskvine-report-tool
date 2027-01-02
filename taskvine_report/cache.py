"""What was made of the tables of a run, kept with them for whoever asks next.

The checks, the metrics, the rules and the pages all make things of the same tables that take long, and share them here.
"""

import threading
from collections import OrderedDict
from concurrent.futures import Future

MOST_RESULTS = 40  # of a run that stay in memory for the next window
LOCK = threading.Lock()


class CachedTables(dict):
    """The tables of a run by name, with a cache for what is made of them.

    A copy of the tables, or a part of them, shares the cache.  A plain dictionary of tables has none.
    """

    def __init__(self, tables=(), cache=None):
        super().__init__(tables)
        self.cache = getattr(tables, "cache", None) if cache is None else cache
        if self.cache is None:
            self.cache = OrderedDict()


def make_once(tables, key, make):
    """What make() gives, made once for the tables of a run and kept with them.

    Another thread that asks at the same time waits for it.
    """
    cache = getattr(tables, "cache", None)
    if cache is None:
        return make()
    with LOCK:
        entry, mine = cache.pop(key, None), False
        if entry is None:
            entry, mine = Future(), True
        cache[key] = entry  # the newest stands last
        while len(cache) > MOST_RESULTS:
            cache.popitem(last=False)
    if mine:
        try:
            entry.set_result(make())
        except BaseException as error:
            entry.set_exception(error)
            cache.pop(key, None)
    return entry.result()
