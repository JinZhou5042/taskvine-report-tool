"""The cached files and what each one went through."""

from typing import NamedTuple

import numpy as np
import polars as pl

from ..arrays import NONE, asof, find, largest_of_each, numbers, or_null, place_of, row_for_each, words_of
from .copies import copies_over_time
from .log import with_answer
from .schema import ROUTES
from .transfers import FROM_WORKERS

DIRECTIONS, SOURCES = ("input", "output"), ("cached", *ROUTES)
KINDS = {"temp-": "temp", "file-": "file", "buffer-": "buffer", "url-": "url", "task-": "mini task"}


class FileMessages(NamedTuple):
    """The messages about cached files, with the number of each file in place of its name."""

    names: pl.Series  # the word with the name of each file, by its number
    number_of_word: np.ndarray  # the other way round, and -1 for a word that is no file
    puts: pl.DataFrame  # the manager sends a file
    asks: pl.DataFrame  # the manager tells a worker to fetch one
    reports: pl.DataFrame  # a worker says that it has one
    broken: pl.DataFrame  # a worker says that it could not get or keep one
    unlinks: pl.DataFrame  # the manager deletes one at a worker
    inputs: pl.DataFrame  # the files of a task that is sent
    outputs: pl.DataFrame
    gets: pl.DataFrame  # the manager asks a worker for a file
    sends: pl.DataFrame  # the manager tells a worker to send one to the vault
    mini_tasks: pl.DataFrame  # the manager tells a worker to make one
    checkpoints: pl.DataFrame  # a file goes from a worker to the vault

    def numbered(self, words):
        """The numbers of files for a column of words."""
        found = pl.Series(words.name, find(self.number_of_word, numbers(words)))
        return found.set(found < 0, None)


NO_FILES = FileMessages(pl.Series(dtype=pl.Int32), np.zeros(0, np.int64), *[pl.DataFrame()] * 11)


def broken_files(log):
    """The two messages of a worker about a file that it could not get or keep, "cache-invalid" of new and of old."""
    return pl.concat([log.rows("cache_invalid"), log.rows("cache_broken")], how="diagonal").sort("line")


def file_messages(log, recoveries):
    """Reads all messages about files and gives each file a number, in the order in which the log names them."""
    asks = [
        log.rows(kind).with_columns(purpose=pl.lit(purpose))
        for kind, purpose in (("puturl", "needed"), ("puturl_now", "extra copy"))
    ]
    messages = {
        "puts": log.rows("put"),
        "asks": pl.concat(asks).sort("line"),
        "reports": log.rows("cache_update"),
        "broken": broken_files(log),
        "unlinks": log.rows("unlink", "file"),
        "inputs": log.rows("task_input"),
        "outputs": log.rows("task_output"),
        "gets": log.rows("get"),
        "sends": log.rows("send_url"),
        "mini_tasks": log.rows("mini_task"),
        "checkpoints": log.rows("checkpoint_start"),
    }
    recovered = recoveries.select(file="recovers", line=pl.lit(0, pl.Int64))
    words = files_by_first_line([*messages.values(), recovered], len(log.events.strings))
    number_of_word = place_of(words, len(log.events.strings))
    numbered = lambda frame: frame.with_columns(
        file=or_null(np.where((found := find(number_of_word, numbers(frame["file"]))) < 0, NONE, found))
    )
    return FileMessages(
        pl.Series("file", words.astype(np.int32)),
        number_of_word,
        **{name: numbered(frame) for name, frame in messages.items()},
    )


def files_by_first_line(messages, words):
    """The words that name a file in one of these tables, in the order of the first line of each."""
    never = np.iinfo(np.int64).max
    first = np.full(words, never)
    for frame in messages:  # each is in the order of the log, so the last row of the reversed one is the first
        row = place_of(numbers(frame["file"])[::-1], words)
        seen = np.flatnonzero(row >= 0)
        first[seen] = np.minimum(first[seen], frame["line"].to_numpy()[::-1][row[seen]])
    seen = np.flatnonzero(first != never)
    return seen[np.argsort(first[seen], kind="stable")]


# ------------------------------------------------------------------------------------------- files of the attempts


def task_files(file_messages, raw_attempts, transfers):
    """The table of the files that each attempt reads and writes."""
    blocks = raw_attempts.select("attempt", "task", "session", "described_before", block="description_line")
    blocks = blocks.drop_nulls(["block", "session"])
    # A description can belong to no attempt or, in a damaged log, to two
    of_attempts = lambda files: files.select("block", "line", "file", "name").join(
        blocks, "block", maintain_order="left_right"
    )
    inputs = with_source(of_attempts(file_messages.inputs), transfers)
    outputs = of_attempts(file_messages.outputs).with_columns(source=pl.lit(None, pl.Int8))
    parts = [
        files.select("file", "name", "attempt", "task", "source", direction=pl.lit(number, pl.Int8))
        for number, files in enumerate((inputs, outputs))
    ]
    both = pl.concat(parts).sort("attempt", "direction", "file", maintain_order=True)
    return both.with_columns(
        direction=words_of(both["direction"], DIRECTIONS),
        source=words_of(numbers(both["source"]), SOURCES),
    )


def with_source(inputs, transfers):
    """How each input got to the worker, as a number in SOURCES.

    It was sent for this attempt when that was after the task that the manager described before to this worker, and
    else it was in the cache.
    """
    moved = transfers.filter(pl.col("purpose") == "needed").select(
        "file",
        "line",
        session="dest_session",
        moved_line="line",
        source=pl.col("route").cast(pl.Enum(SOURCES)).to_physical(),
    )
    found = asof(inputs, moved, ["session", "file"])
    for_it = pl.col("moved_line") > pl.col("described_before")
    return found.with_columns(source=pl.when(for_it).then("source").otherwise(0).cast(pl.Int8))


# --------------------------------------------------------------------------------------- one row for each file


def copies_of_files(log, replicas, raw_attempts):
    """How many copies each file has over time, see copies.py.  After the last attempt no loss counts."""
    lost = pl.col("end_reason").is_in(["worker left", "worker lost its state"])
    copies = replicas.select("file", "start", "start_line", "end", "end_line", lost=lost)
    return copies_over_time(copies, log.length, raw_attempts["end"].max())


def readers(task_files):
    """The number of tasks that read each file.  Several attempts of a task count once."""
    reads = task_files.filter(pl.col("direction") == "input").drop_nulls("file")
    return reads.group_by("file").agg(readers=pl.col("task").n_unique().cast(pl.Int64))


def files(log, file_messages, fetches, transfers, replicas, task_files, raw_attempts, copies_of_files, readers):
    """The table of the files."""
    size = len(file_messages.names)
    kind = pl.when(pl.lit(False)).then(None)
    for start, word in KINDS.items():
        kind = kind.when(pl.col("name").str.starts_with(start)).then(pl.lit(word))
    found = pl.DataFrame(
        {
            "file": np.arange(size),
            "name": log.words(file_messages.names),
            "cache_level": cache_levels(file_messages, size),
            "bytes": largest_sizes(transfers, replicas, size),
        }
    )
    for other in (
        producers(task_files, raw_attempts),
        readers,
        copies_of_files,
        outside_paths(log, file_messages, fetches),
    ):
        found = found.hstack(row_for_each(other, "file", size))
    deleted = log.rows("file_delete").select(path=log.word("path"), deleted="t").unique("path", keep="last")
    return found.join(deleted, "path", "left", maintain_order="left").with_columns(
        pl.col("readers", "copies", "most_copies", "times_lost").fill_null(0), kind=kind
    )


def cache_levels(file_messages, size):
    """The cache level of each file that was written last."""
    line, level = np.full(size, -1), np.full(size, NONE)
    m = file_messages
    for frame in (m.puts, m.asks, m.reports, m.mini_tasks):
        last = place_of(numbers(frame["file"]), size)
        there = np.flatnonzero(last >= 0)
        lines = frame["line"].to_numpy()[last[there]]
        newer = lines > line[there]
        there, lines = there[newer], lines[newer]
        line[there], level[there] = lines, frame["level"].fill_null(NONE).to_numpy()[last[there]]
    return or_null(level)


def largest_sizes(transfers, replicas, size):
    """The most bytes that a transfer or a copy of each file had."""
    sizes = pl.concat([frame.select("file", "bytes") for frame in (transfers, replicas)]).drop_nulls("file")
    return largest_of_each(sizes["file"].to_numpy(), sizes["bytes"], size)


def outside_paths(log, file_messages, fetches):
    """Where each file is outside of the cluster, a path at the manager or a url."""
    # "needs file PATH" stands right before the line that sends the file
    needed = log.rows("needs_file").select("session", "line", "t", "path")
    needed = with_answer(needed, file_messages.puts.select("session", "line", "t", "file"))
    back = log.rows("sending_back")
    back = back.with_columns(file=file_messages.numbered(back["file"]))
    outside = fetches.filter(~pl.col("scheme").is_in([*FROM_WORKERS, "manager"]).fill_null(False))
    found = [
        needed.select("file", path=log.word("path")),
        back.select("file", path=log.word("path")),
        outside.select("file", path=log.word("url")),
    ]
    return pl.concat(found).drop_nulls().unique("file", keep="first", maintain_order=True)


def producers(task_files, attempts):
    """The task whose attempt was the first with success that wrote each file.  The attempts are in their order."""
    good = attempts.filter(pl.col("result") == "success").select("attempt")
    wrote = task_files.filter(pl.col("direction") == "output").select("file", "attempt", producer="task")
    wrote = wrote.join(good, "attempt", "semi", maintain_order="left").drop_nulls("file")
    return wrote.unique("file", keep="first", maintain_order=True).drop("attempt")
