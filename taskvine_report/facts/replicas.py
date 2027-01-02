"""The copies of files at workers, each from the line where it came to the one where it went."""

import polars as pl

from ..arrays import asof, numbers, one_key, or_null, rows_at, words_of
from .copies import REPLACED, find_copies

# How a copy came to a worker, and how it ended
FROM_MANAGER, FROM_URL, FROM_WORKER, FROM_TASK, FROM_MINI_TASK, FROM_BEFORE = range(6)
SOURCES = ("manager", "url", "worker", "task", "mini task", "already there")
LOST_STATE, LEFT = REPLACED + 1, REPLACED + 2
END_REASONS = ("deleted", "replaced", "worker lost its state", "worker left")
MINI_TASK = 5  # the type of such a file in the message "cache-update"


def replicas(log, transfers, file_messages, connections):
    """The table of the copies."""
    late = reports_after_the_end(file_messages)
    brought = brought_by_transfers(transfers).filter(~pl.col("line").is_in(late.implode()))
    reported = reported_by_workers(file_messages.reports.filter(~pl.col("line").is_in(late.implode())))
    copies = find_copies(*events(log, brought, reported, file_messages))
    both = pl.concat([brought, reported])
    found = rows_at(both, copies.row + copies.reported * len(brought))
    # A worker that connects names the files that its cache has from before.  Nobody asked it to make or fetch them
    unasked = pl.Series(copies.reported & ~copies.asked & log.start_seen)
    found = found.with_columns(
        source=pl.when(unasked).then(pl.lit(FROM_BEFORE, pl.Int8)).otherwise("source"),
        end=or_null(copies.end),
        end_line=or_null(copies.end_line),
        why=pl.Series(copies.why, dtype=pl.Int8),
    )
    found = ended_with_worker(log, found, connections)
    return found.select(
        "file",
        "session",
        "bytes",
        "transfer",
        "end",
        "end_line",
        start="t",
        start_line="line",
        source=words_of(found["source"].to_numpy(), SOURCES),
        end_reason=words_of(found["why"].to_numpy(), END_REASONS),
    )


def reports_after_the_end(m):
    """The lines of the reports about files that the manager deleted while they were on their way.

    The worker had sent such a report before it read the message "unlink", so there is no copy after it.  TaskVine takes
    the first answer after a request in the same way, and a word that the file is not there is an answer too.
    """
    place = ["session", "file", "line"]
    requests = pl.concat([frame.select(place) for frame in (m.puts, m.asks, m.mini_tasks)])
    answers = pl.concat([m.reports.select(place, good=True), m.broken.select(place, good=False)])
    answers = answers.with_columns(before=pl.col("line").shift(1).over("session", "file", order_by="line"))
    found = answers.filter("good").drop("good").sort("line")
    found = asof(found, m.unlinks.select(*place, deleted="line"), ["session", "file"]).drop_nulls("deleted")
    found = asof(found, requests.with_columns(asked="line"), ["session", "file"])
    waited = pl.col("before").is_null() | (pl.col("before") < pl.col("asked"))
    return found.filter((pl.col("asked") < pl.col("deleted")) & waited)["line"]


def brought_by_transfers(transfers):
    """The copies that a transfer made, at its end."""
    route = pl.col("route")
    source = (
        pl.when(route == "manager to worker")
        .then(FROM_MANAGER)
        .when(route == "url to worker")
        .then(FROM_URL)
        .otherwise(FROM_WORKER)
    )
    return (
        transfers.filter(pl.col("dest_session").is_not_null() & (pl.col("result") == "ok"))
        .select(
            "file",
            "bytes",
            "transfer",
            session="dest_session",
            line="end_line",
            t="ended",
            source=source.cast(pl.Int8),
        )
        .sort("line", maintain_order=True)
    )


def reported_by_workers(reports):
    """What workers say that they have.

    Without a transfer it is an output of a task, or what a mini task made, or repeats what the manager just sent.
    """
    made_by = pl.when(pl.col("type") == MINI_TASK).then(FROM_MINI_TASK).otherwise(FROM_TASK)
    return reports.select(
        "file",
        "session",
        "line",
        "t",
        bytes="size",
        transfer=pl.lit(None, pl.Int64),
        source=made_by.cast(pl.Int8),
    ).select("file", "bytes", "transfer", "session", "line", "t", "source")


def events(log, brought, reported, file_messages):
    """The lists for find_copies, where one number stands for a file at a worker."""
    m = file_messages
    # When the start of the log is lost, so are requests, and then nobody can say that there was none
    asked = [m.outputs, m.mini_tasks, m.puts, m.asks] if log.start_seen else []
    lists = [brought, reported, m.unlinks]
    keys = one_key(*((numbers(f["session"]) + 1, numbers(f["file"]) + 1) for f in (*lists, *asked)))
    happened = [(key, f["line"].to_numpy(), f["t"].to_numpy()) for key, f in zip(keys, lists)]
    requests = []
    for key, frame in zip(keys[len(lists) :], asked):
        lines = frame["line"].to_numpy()
        if frame["session"].null_count() or frame["file"].null_count():  # nobody asked a worker that is not known
            known = (frame["session"].is_not_null() & frame["file"].is_not_null()).to_numpy()
            key, lines = key[known], lines[known]
        requests.append((key, lines))
    return *happened, requests


def ended_with_worker(log, copies, connections):
    """A copy that nobody deleted before ends when its worker loses its state or leaves."""
    wiped = log.rows("state_lost_done", "worker").drop_nulls("worker").sort("line")
    wiped = wiped.select("line", session="worker", gone_line="line", gone="t")
    left = connections.select("session", gone_line="left_line", gone="left")
    place = copies.select("session", "line")
    for why, gone in (
        (LOST_STATE, asof(place, wiped, "session", strategy="forward")),
        (LEFT, place.join(left, "session", "left", maintain_order="left")),
    ):
        copies = copies.hstack(gone.select("gone", "gone_line"))
        sooner = pl.col("gone_line").is_not_null() & (pl.col("gone_line") < pl.col("end_line")).fill_null(True)
        copies = copies.with_columns(
            pl.when(sooner).then("gone").otherwise("end").alias("end"),
            pl.when(sooner).then("gone_line").otherwise("end_line").alias("end_line"),
            pl.when(sooner).then(pl.lit(why, pl.Int8)).otherwise("why").alias("why"),
        ).drop("gone", "gone_line")
    return copies
