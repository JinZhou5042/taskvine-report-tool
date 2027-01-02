"""The performance log that TaskVine writes beside the debug log, for where the time of the manager went.

Each row has the time and counters that only grow, so the difference of two rows is what happened between them, and a
row that is left out loses nothing.  Everything here is strict and raises Unreadable with the reason.
"""

import os

import numpy as np
import polars as pl

from .schema import finish

NAME = "performance"
NEAR = 1.0  # seconds.  The first row is written when the manager begins, a few milliseconds after its first line
QUARTER = 900  # seconds.  The offsets of all time zones are multiples of it
COUNTERS = {  # name in the log -> column, in microseconds since the start of the manager
    "time_application": "application",
    "time_scheduling": "choosing",
    "time_send": "sending",
    "time_receive": "receiving",
    "time_status_msgs": "status",
    "time_internal": "internal",
    "time_polling": "polling",
}
LEVELS = {
    "capacity_instantaneous": "capacity_last",
    "capacity_weighted": "capacity_weighted",
    "capacity_tasks": "capacity_recent",
}
NEEDED = {"timestamp", *COUNTERS} - {"time_scheduling"}  # which TaskVine has counted since May 2023


class Unreadable(ValueError):
    """Why a performance log cannot be used."""


def beside(files):
    """The performance log in the folder of a debug log, given by its files, or None."""
    path = os.path.join(os.path.dirname(files[-1]), NAME) if files else ""
    return path if os.path.isfile(path) else None


def read_rows(path):
    """The sound rows of a log with the names of the log, in microseconds."""
    with open(path, "rb") as log:
        whole, _, _ = log.read().rpartition(b"\n")  # what stands behind the last end of a line is cut
    lines = whole.decode("utf-8", "replace").splitlines()
    head = next((n for n, line in enumerate(lines) if line.startswith("#")), None)
    if head is None:
        raise Unreadable(f"{path} has no line with the names of the columns" if lines else f"{path} has no whole line")
    names = lines[head].strip("# \t\r").split()
    if missing := NEEDED - set(names):
        raise Unreadable(f"{path} has no column {', '.join(sorted(missing))}")
    cells = (
        pl.Series("line", lines[head + 1 :], pl.String).str.strip_chars().str.replace_all(r"\s+", " ").str.split(" ")
    )
    width = cells.list.len()
    # The header of some days in February 2026 names tasks_recovery, and the rows do not have it
    if "tasks_recovery" in names and not (width == len(names)).any() and (width == len(names) - 1).any():
        names.remove("tasks_recovery")
    cells = cells.filter(width == len(names))
    wanted = [name for name in ("timestamp", *COUNTERS, *LEVELS) if name in names]
    rows = pl.select(
        pl.lit(cells).list.get(names.index(name)).cast(pl.Float64, strict=False).alias(name) for name in wanted
    )
    growing = [name for name in wanted if name not in LEVELS]
    rows = rows.filter(pl.all_horizontal(pl.col(growing).is_finite().fill_null(False)))
    rows = without_wrong_numbers(rows, growing)
    if rows.is_empty():
        raise Unreadable(f"{path} has no row with numbers")
    for name in growing:
        if (rows[name].diff() < 0).any():
            raise Unreadable(f"{name} gets smaller in {path}")
    return rows


def without_wrong_numbers(rows, growing):
    """The rows without those in which a number does not lie between the rows around it, while these fit together.

    When two rows next to each other do not fit, either can be the wrong one, and both go.
    """
    wrong = pl.lit(False)
    for name in growing:
        before, here, after = pl.col(name).shift(1), pl.col(name), pl.col(name).shift(-1)
        wrong = wrong | ((before <= after) & ~here.is_between(before, after)).fill_null(False)
    return rows.filter(~wrong)


def read(path, runs, number):
    """The table performance of a run.  runs has a few words about each run of the debug log, as meta.json has them.

    The log does not name its process.  Its first row is written when the manager begins, so the times have to agree.
    A process with several managers writes them all into one file, which holds only the last one that opened it.
    """
    rows = read_rows(path)
    at = rows["timestamp"].to_numpy() / 1e6
    starts = np.array([zone_apart(at[0], run) for run in runs])
    nearest = int(np.abs(starts).argmin())
    if abs(starts[nearest]) > NEAR or nearest != number:
        raise Unreadable(f"{path} begins {starts[number]:.2f} s after this manager, so it belongs to another one")
    shift = at[0] - starts[number]  # the start of the manager by the clock of these rows
    return finish(
        NAME,
        rows.select(
            time=pl.col("timestamp") / 1e6 - shift,
            **{
                column: pl.col(name) / 1e6 if name in rows.columns else pl.lit(None, pl.Float64)
                for name, column in COUNTERS.items()
            },
            **{
                column: pl.col(name) if name in rows.columns else pl.lit(None, pl.Float64)
                for name, column in LEVELS.items()
            },
        ),
        second=1,
    )


def zone_apart(first, run):
    """Seconds from the start of a run to the first row, without the time zone when the debug log does not say it."""
    apart = first - run["start_epoch"]
    return apart if run["utc_offset_s"] is not None else apart - round(apart / QUARTER) * QUARTER
