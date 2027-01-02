"""What the scanner has found in one log.  Its rows stay on the disk until they are asked for."""

import bisect
import os
import re
import threading

import numpy as np
import polars as pl

from . import messages
from .rules import BASE, DTYPES, NO_INT, RULES
from .strings import text_column

INDEX_STEP = 1024  # the scanner writes down where every so many lines begin
TIME = re.compile(r"\d{4}/\d\d/\d\d \d\d:\d\d:\d\d\.\d\d ")


class Events:
    """All events of one log.

    The rows stay in a temporary file, and a table is read from there each time it is asked for.
    """

    def __init__(self, paths, store, found):
        self.paths = paths
        self._store = store
        self._chunks = found["chunks"]  # for each kind [(offset in the store, rows)]
        self.rules = messages.RULES
        self.rule_lines = found["rule_lines"]  # lines that each rule explained
        self.lines = found["lines"]
        self.file_lines = found["file_lines"]  # number of the first line of each file
        self.jumps = found["jumps"]  # [(line, time before, time after)] where the clock leaps
        # process, its first line and time, its last line and time
        self.processes = np.frombuffer(found["processes"], np.int64).reshape(-1, 5)
        self.unknown = found["unknown"]  # [(line, offset in the text of its file, length)] of the first ones
        self.unknown_lines = found["unknown_lines"]
        self.cut_lines = found["cut_lines"]
        self.suspects = found["suspects"]  # unknown lines with a known first word, at the first rule with this word
        self.broken = found["broken"]  # [(line, what)] of the first messages that lost their end or have a wrong length
        self.broken_count = found["broken_count"]
        self.witnesses = found["witnesses"]  # lines that each witness has seen
        self.index = np.frombuffer(found["index"], np.int64)  # offset of line 1, 1025, 2049 and so on of each file
        # address, process, line of the first mention
        self.sessions = np.frombuffer(found["sessions"], np.int64).reshape(-1, 3)
        offsets = np.frombuffer(found["string_ends"], np.int64)
        self._string_ends, self._string_data = offsets, found["string_data"]
        self._strings, self._lock = None, threading.Lock()

    @property
    def strings(self):
        """Every distinct word and text of the log.  Word columns hold positions in this series."""
        with self._lock:  # two stages of a parse can ask at the same time
            if self._strings is None:
                self._strings = text_column(self._string_data, self._string_ends).alias("text")
            return self._strings

    def arrays(self, kind, *names):
        """Columns of one kind of message as numpy arrays, in the order of the log.  With names only these are read."""
        number = RULES.kinds[kind]
        columns = RULES.columns[number]
        total, out, done = sum(rows for _, rows in self._chunks[number]), {}, 0
        for name, t in columns:  # one column after the other, right into its place
            if not names or name in names:
                out[name], at = np.empty(total, DTYPES[t]), 0
                for offset, rows in self._chunks[number]:
                    read_into(self._store.fileno(), out[name][at : at + rows], offset + done * rows)
                    at += rows
            done += np.dtype(DTYPES[t]).itemsize
        return out

    def table(self, kind, *names):
        """The same as a polars table, with nulls where a message has no such field."""
        columns, types = {}, dict(RULES.columns[RULES.kinds[kind]])
        for name, values in self.arrays(kind, *(("line", "time", "pid", "session", *names) if names else ())).items():
            t = types[name]
            series = pl.Series(name, values)
            if t == "f":
                series = series.fill_nan(None)
            elif t == "i":
                series = series.set(series == NO_INT, None)
            elif t in "sxw":
                series = series.set(series < 0, None)
            columns[name] = series
        return pl.DataFrame(columns)

    @property
    def size(self):
        """Bytes of all rows and words."""
        return len(self._string_data) + sum(
            self.count(kind) * sum(np.dtype(DTYPES[t]).itemsize for _, t in RULES.columns[number])
            for kind, number in RULES.kinds.items()
        )

    def kinds(self):
        """The kinds of messages that the log has."""
        return [kind for kind in RULES.kinds if self.count(kind)]

    def number_fields(self, kind):
        """The names of the fields of a kind that are numbers of the log."""
        fields = RULES.columns[RULES.kinds[kind]]
        return [name for name, t in fields if t in "if" and (name, t) not in BASE]

    def count(self, kind):
        return sum(rows for _, rows in self._chunks[RULES.kinds[kind]])

    def text(self, first, last=None):
        """Lines first to last of the log as they are written there."""
        last = min(last or first, self.lines)
        return read_lines(self.paths, self.file_lines, self.index, first, last)


def read_into(store, values, offset):
    """Fills an array from a place in a file."""
    left = memoryview(values).cast("B") if len(values) else b""
    while left:
        done = os.preadv(store, [left], offset)
        if not done:
            raise OSError("the rows of the log are not there any more")
        left, offset = left[done:], offset + done


def line_at(paths, file_lines, index, when):
    """The first line with this time or a later one, and the number after the last line when there is none.

    when is written like the time in the log, and the clock must not go back anywhere.  Of a large log only a few places
    are read.
    """
    steps = [line for first, end in zip(file_lines, file_lines[1:]) for line in range(first, end, INDEX_STEP)]

    def later(line):
        """Whether the first time from a line on is the wanted one or a later one."""
        most = 1
        while found := time_from(paths, file_lines, index, line, most):
            if found[-1]:
                return next(filter(None, found)) >= when
            line, most = line + most, INDEX_STEP
        return True

    low = bisect.bisect_left(steps, True, key=later)
    if not low:
        return 1
    line = steps[low - 1]
    while block := time_from(paths, file_lines, index, line, INDEX_STEP):
        before = sum(time < when for time in block)
        line += before
        if before < len(block):
            break
    return line


def time_from(paths, file_lines, index, line, most):
    """The times of some lines.  A line without one belongs to the line before it and has its time."""
    found, time = [], ""
    for text in read_lines(paths, file_lines, index, line, line + most - 1):
        time = text[:22] if TIME.match(text) else time
        found.append(time)
    return found


def read_lines(paths, file_lines, index, first, last):
    """Lines first to last, counted from 1 through all files of the log."""
    out, entry = [], 0
    for number, path in enumerate(paths):
        start, end = file_lines[number], file_lines[number + 1]
        entries = (end - start + INDEX_STEP - 1) // INDEX_STEP
        if first < end and last >= start:
            low, high = max(first, start) - start, min(last, end - 1) - start
            with open(path, "rb") as log:
                log.seek(int(index[entry + low // INDEX_STEP]))
                for position in range(low // INDEX_STEP * INDEX_STEP, high + 1):
                    line = log.readline()
                    if position >= low:
                        out.append(line.removesuffix(b"\n").removesuffix(b"\r").decode("utf-8", "replace"))
        entry += entries
    return out
