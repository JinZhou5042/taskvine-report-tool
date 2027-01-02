"""Reads a log and writes the tables of its runs into a folder, which store.py keeps.

lines.json          where the lines of the log are, so that any of them can be read at once
0/tasks.parquet     one file for each table of the first run, then 1 for the next run in the same log
0/answers.json.gz   what the pages begin with, for a run with many attempts
0/timeline.bin.gz   the bars of the timeline for such a run, packed as they are sent
"""

import gzip
import json

import polars as pl

from .facts import find_runs, without_checks
from .first_answers import FirstAnswers
from .formatting import count
from .grammar import first_line_if_not_a_log, scan
from .insights import derive
from .memory import need_memory_for
from .metrics.core import compute_without_checks
from .pool import Pool

ANSWERS, BARS = "answers.json.gz", "timeline.bin.gz"


class LogError(Exception):
    """A log that cannot be opened, with a message for the user."""


def write_runs(files, sizes, folder, also):
    """Writes the tables of every run of a log and gives (a few words about each run, the result of also()).

    Of each file only so many bytes are read as sizes says.  also is work that needs nothing of the tables, and is done
    at the same time.
    """
    if line := first_line_if_not_a_log(files):
        raise LogError(
            f"The log has no line of a TaskVine manager.  No line at its beginning has a header of "
            f'the known form, which is "2026/02/23 10:49:01.09 vine_manager[1234]vine: ".  The first '
            f"line is {line}"
        )
    need_memory_for(0)  # Polars ends the program when its threads get no memory to begin with
    events = scan(files, sizes=sizes)
    need_memory_for(events.size)
    with Pool(2) as writers, Pool() as workers:
        writers.start(lambda: events.strings)  # the first stages wait for it, and it is one thread's work
        other = writers.start(also)
        about = [write_run(run, folder / str(n), writers, workers) for n, run in enumerate(find_runs(events))]
        other = other.result()
    if not about:
        raise LogError(
            f"The log has no line of a TaskVine manager.  Of its {count(events.lines)} lines "
            f"{count(events.cut_lines)} have no time stamp of the known form, and "
            f"{count(events.unknown_lines)} match no known message"
        )
    lines = {"first_lines": list(events.file_lines), "offsets": events.index.tolist()}
    (folder / "lines.json").write_text(json.dumps(lines, indent=1))
    return about, other


def write_run(run, folder, writers, workers):
    """Makes all tables of one run and writes them.  Gives a few words about it.

    A table goes to its file as soon as it is there, and the first answers that need no other one begin.  First come the
    fact tables, then the checks, the critical path and the insights, which need these.
    """
    folder.mkdir()
    writing, answers = [], FirstAnswers(workers)

    def arrived(name, table):
        writing.append(writers.start(write_table, folder / f"{name}.parquet", table))
        answers.arrive(name, table)

    _, make_checks = without_checks(run, arrived)
    tables = derive(answers.tables, make_checks)
    for name in [name for name in tables if name not in answers.tables]:
        arrived(name, tables[name])
    texts, bars = answers.finish()
    if texts:
        (folder / ANSWERS).write_bytes(gzip.compress(json.dumps(texts).encode(), 1))
    if bars:
        (folder / BARS).write_bytes(bars)
    for written in writing:
        written.result()
    return about(tables)


def write_table(path, table):
    table.write_parquet(path, compression="lz4")


def about(facts):
    """What a list of runs shows without opening the tables."""
    run = facts["run"].row(0, named=True)
    tasks, attempts = (facts[t].filter(pl.col("kind") == "workflow") for t in ("tasks", "attempts"))
    return {
        "start_epoch": run["start_epoch"],
        "utc_offset_s": run["utc_offset_s"],
        "duration_s": run["duration_s"],
        "complete": run["complete"],
        "version": run["version"],
        "tasks": len(tasks),
        "succeeded": len(tasks.filter(pl.col("result") == "success")),
        "attempts": len(attempts),
        "failed_attempts": len(attempts.filter(pl.col("result") == "failed")),
        "workers": len(facts["workers"]),
        "transfers": len(facts["transfers"]),
        "copies": len(facts["replicas"]),
        "checks_ok": bool(facts["checks"]["ok"].all()),
        "headline": facts["outlook"]["headline"][0],
        "picture": picture(facts),
    }


def picture(facts):
    """The cores in each state over time, for the small picture of a run in the list.

    The steps are equally long, and each number is a percentage of the largest number of connected cores.
    """
    main = compute_without_checks(facts, "core_states").tables["main"].filter(pl.col("series") != "in use")
    most = main.filter(pl.col("series") == "connected")["mean"].max()
    if not most:
        return {}
    levels = main.group_by("series", maintain_order=True).agg((pl.col("mean") / most * 100).round(1)).rows()
    return {series: mean for series, mean in levels if series != "connected" and any(mean)}
