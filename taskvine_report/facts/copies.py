"""The copies of files at workers, told from what came, what a worker reported, and what was deleted.

The loop over all of these events is in _rows.c.  Without a compiler NumPy and Polars do the same.
"""

from typing import NamedTuple

import numpy as np
import polars as pl

from ..arrays import NONE, asof, is_rising
from ..compiled import native
from ..grouped_rows import running_sum, value_near

DELETED, REPLACED = 0, 1  # how a copy ends, and -1 for one that is still there
GONE, REPORTED, BROUGHT = range(3)  # the kinds of events


class Copies(NamedTuple):
    """One entry for each copy, in the order in which they came."""

    row: np.ndarray  # where it stands in the list of what was brought, or of what was reported
    reported: np.ndarray  # whether it is the list of what was reported
    end: np.ndarray  # the time, or NONE
    end_line: np.ndarray
    why: np.ndarray  # DELETED, REPLACED or -1
    asked: np.ndarray  # whether the manager had asked for the file at this worker before


def find_copies(brought, reported, gone, asked):
    """Every copy of a file at a worker, from the event that made it to the one that ended it.

    brought, reported and gone are lists of events, each as three arrays with the number of the file at its worker, the
    line and the time.  asked has only numbers and lines.  A report in the line of a transfer, or about a copy that is
    there, makes no copy.
    """
    return copies_in_c(brought, reported, gone, asked) or copies_in_polars(brought, reported, gone, asked)


def copies_in_c(brought, reported, gone, asked):
    """The loop in C, or None without it and for lists that it cannot take."""
    lists = [brought, reported, gone, *((key, line, ()) for key, line in asked)]
    if (
        native is None
        or not all(is_rising(line) for _, line, _ in lists)
        or any(len(key) and key.min() < 0 for key, _, _ in lists)
        or (brought[1][1:] == brought[1][:-1]).any()
    ):
        return None
    size, *found = native.copies([tuple(np.ascontiguousarray(x, np.int64) for x in events) for events in lists])
    types = (np.int64, np.int64, np.int64, np.int8, np.int8)
    row, end, end_line, why, had = (np.frombuffer(x, dtype, size) for x, dtype in zip(found, types))
    return Copies(row >> 1, (row & 1).astype(bool), end, end_line, why, had.astype(bool))


def copies_in_polars(brought, reported, gone, asked):
    """The same with sorts, for lists in any order."""
    lists = (brought, reported, gone)
    row = np.concatenate([np.arange(len(key)) for key, _, _ in lists])
    what = np.repeat(np.array([BROUGHT, REPORTED, GONE], np.int8), [len(key) for key, _, _ in lists])
    key, line, t = (np.concatenate([events[n] for events in lists]) for n in range(3))
    # A report in the line of a transfer is about this transfer
    keep = np.flatnonzero((what != REPORTED) | ~np.isin(line, brought[1]))
    order = keep[np.lexsort((line[keep], key[keep]))]
    row, what, key, line, t = (x[order] for x in (row, what, key, line, t))
    # A report about a copy that is there says nothing new
    again = np.append(False, key[1:] == key[:-1])[: len(key)]
    there = np.append(np.int8(GONE), what[:-1])[: len(what)] != GONE
    keep = np.flatnonzero((what != REPORTED) | ~(again & there))
    row, what, key, line, t = (x[keep] for x in (row, what, key, line, t))
    # The next event of the same file at the same worker ends the copy
    more = np.append(key[1:] == key[:-1], False)[: len(key)]
    copy = np.flatnonzero(what != GONE)
    copy = copy[np.argsort(line[copy], kind="stable")]
    after = np.where(more[copy], copy + 1, 0)
    ends = np.where(what == GONE, DELETED, REPLACED).astype(np.int8)
    end, end_line, why = (
        np.where(more[copy], values[after], none) if len(copy) else copy
        for values, none in ((t, NONE), (line, NONE), (ends, -1))
    )
    return Copies(row[copy], what[copy] == REPORTED, end, end_line, why, asked_before(key[copy], line[copy], asked))


def asked_before(key, line, asked):
    """Whether one of the lists of requests has the same number in an earlier line."""
    if not asked:
        return np.zeros(len(key), bool)
    wanted = pl.DataFrame(
        {"key": np.concatenate([key for key, _ in asked]), "line": np.concatenate([line for _, line in asked])}
    )
    found = asof(pl.DataFrame({"key": key, "line": line}), wanted.with_columns(asked=True), "key")
    return found["asked"].is_not_null().to_numpy()


def copies_over_time(copies, length, last=None):
    """How many copies each file has over the time of a run with this length.

    copies has a row for each copy with its file, the time and the line of its start and of its end, and whether it was
    lost.  Gives for each file the number of its copies, the most at a time, how often the last one was lost before the
    time last, the time with at least one, the start of the first one, and the end of the last one when none is left.
    """
    starts = copies.select("file", line="start_line", t="start", step=1, lost=pl.lit(False))
    ends = copies.select("file", "lost", line="end_line", t="end", step=-1).drop_nulls("line")
    # When one copy goes and another comes in the same line, the end is first
    changes = pl.concat([starts, ends.select(starts.columns)]).sort("file", "line", "step")
    changes = changes.select(
        "file",
        "t",
        "lost",
        "step",
        now=running_sum("file", "step"),
        until=value_near("file", "t", -1).fill_null(length),
    )
    there, came = pl.col("now") > 0, pl.col("step") > 0
    return changes.group_by("file", maintain_order=True).agg(
        copies=came.sum().cast(pl.Int64),
        most_copies=pl.col("now").max().cast(pl.Int64),
        times_lost=((pl.col("now") == 0) & pl.col("lost") & (pl.col("t") < (length if last is None else last)))
        .sum()
        .cast(pl.Int64),
        kept_s=(pl.col("until") - pl.col("t")).clip(0).filter(there).sum(),
        first_copy=pl.col("t").filter(came).min(),
        last_gone=pl.when(pl.col("now").last() == 0).then(pl.col("t").filter(~came).max()),
    )
