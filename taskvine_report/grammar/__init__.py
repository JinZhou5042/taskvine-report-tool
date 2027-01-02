"""Reads a TaskVine debug log into tables of events, one table for each kind of message.

messages.py lists the messages.  scan() runs the C scanner over the log, or the same in Python from reference.py when
the extension could not be built.  Both do exactly the same and a test compares them.
"""

import os
import sys
import tempfile

import polars as pl

from . import reference
from .events import INDEX_STEP, Events
from .rules import RULES
from .witness import WITNESSES

try:
    from . import _scan as compiled_scanner
except ImportError:
    compiled_scanner = None

PART = 64 << 20  # bytes that one thread reads at a time
TEXT_LIMIT = 1000  # bytes kept of a text field
RAW_LIMIT = 200  # bytes kept of a command
MESSAGE_LIMIT = 65000  # no message is longer than 64 KiB, and of one that is, TaskVine writes only the header
SLOW = "The part of this package in C is missing, so Python reads the log, which takes about ten times as long."


def log_files(path):
    """The debug log in a file or a run directory, with the part that was rotated away in front."""
    path = os.path.abspath(path)
    for candidate in (path, os.path.join(path, "vine-logs", "debug"), os.path.join(path, "debug")):
        if os.path.isfile(candidate):
            old = candidate + ".old"
            return ([old] if os.path.isfile(old) else []) + [candidate]
    raise FileNotFoundError(f"There is no debug log at {path}")


def readable(line):
    """The beginning of a line in quotes, or that it is no text, which a terminal cannot show."""
    if line.startswith(b"\x1f\x8b"):
        return "that of a gzip file, which has to be unpacked first"
    text = line[:200].decode("utf-8", "replace")
    return f'"{text}"' if all(c.isprintable() or c == "\t" for c in text) and "\ufffd" not in text[:-3] else "no text"


def first_line_if_not_a_log(paths):
    """The first line of a log when no line at its beginning has a header, which is at every message, or None."""
    for path in paths:
        with open(path, "rb") as log:
            lines = log.read(1 << 20).splitlines()
        if lines:
            return None if any(reference.HEADER.match(line) for line in lines) else readable(lines[0])
    return None


def scan(paths, engine=None, sizes=None):
    """Reads the files of one log in order, with the engine in C when it is there.

    With sizes only so many bytes of each file are read, since a manager can still write to its log.
    """
    more = ()
    if engine is None:
        if compiled_scanner:
            engine, more = compiled_scanner.scan, (pl.thread_pool_size(), PART)
        else:
            engine = reference.scan
            print(SLOW, file=sys.stderr, flush=True)
    store = tempfile.TemporaryFile()
    found = engine(
        [os.fspath(p) for p in paths],
        list(sizes) if sizes else [os.stat(p).st_size for p in paths],
        RULES.for_engine,
        RULES.types,
        store.fileno(),
        (TEXT_LIMIT, RAW_LIMIT, MESSAGE_LIMIT, INDEX_STEP),
        tuple(one[1:5] for one in WITNESSES),
        *more,
    )
    return Events(paths, store, found)
