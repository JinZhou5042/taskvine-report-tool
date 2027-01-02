"""The tasks, each with all of its attempts taken together."""

import polars as pl

from ..arrays import asof
from ..grouped_rows import is_first_row, is_last_row
from .files import NO_FILES
from .states import READY, RETRIEVED

NO_WAITS = pl.DataFrame(schema={"task": pl.Int64, "seconds": pl.Int64})


def task_results(log, state_changes, library_ids, timed_attempts, recoveries, reason_notes):
    """Every task that is no library, with its begin, its end, its attempts and its result."""
    changes = state_changes.changes.filter(~pl.col("task").is_in(library_ids.implode()))
    found = begin_and_end(changes)
    limits = log.rows("lost_worker_try", "task", "limit").select("task", max_tries="limit")
    nodes = log.rows("node").select("task", "node")
    for other in (
        sum_of_attempts(timed_attempts),
        recoveries,
        limits.unique("task", keep="last"),
        nodes.unique("task", keep="last"),
        last_note(found, reason_notes),
    ):
        found = found.join(other, "task", "left", maintain_order="left")
    return with_result(found).with_columns(
        pl.col("attempts", "failed_attempts", "lost_s").fill_null(0),
        kind=pl.when(pl.col("recovers").is_not_null()).then(pl.lit("recovery")).otherwise(pl.lit("workflow")),
        end_time=pl.when(pl.col("end_time") > 0).then(pl.col("end_time") * 1e6 - log.start),
        wall_time_limit_s=pl.when(pl.col("wall_time") > 0).then("wall_time"),
    )


def tasks(task_results, waits=NO_WAITS, file_messages=NO_FILES):
    """The table of the tasks, with the time that each one waited."""
    waited = waits.group_by("task").agg(waited_s=pl.col("seconds").sum())
    return (
        task_results.join(waited, "task", "left")
        .with_columns(
            pl.col("waited_s").fill_null(0),
            library="needs_library",
            recovers=file_messages.numbered(task_results["recovers"]),
        )
        .sort("task")
    )


def begin_and_end(changes):
    """The first change of each task, whether it is over, and when its result was taken.

    The rows of a task stand together.
    """
    first = changes.filter(is_first_row("task")).select("task", created="t", created_line="line")
    last = changes.filter(is_last_row("task")).select(is_done=pl.col("new") >= RETRIEVED)
    taken = changes.filter(pl.col("new") == RETRIEVED).filter(is_last_row("task"))
    taken = taken.select("task", done="t", done_line="line", done_from="old")
    found = first.hstack(last).join(taken, "task", "left", maintain_order="left")
    return found.with_columns(
        pl.when(pl.col("is_done")).then(name).alias(name) for name in ("done", "done_line", "done_from")
    )


def sum_of_attempts(attempts):
    """What the attempts of each task say together.  They are in the order in which they were sent."""
    failed = pl.col("result") == "failed"
    exit_codes = attempts.filter(pl.col("exit_code").is_not_null()).group_by("task").agg(pl.col("exit_code").last())
    return (
        attempts.group_by("task")
        .agg(
            pl.col("category", "command", "needs_library", "end_time", "wall_time").last(),
            attempts=pl.len().cast(pl.Int64),
            failed_attempts=failed.sum().cast(pl.Int64),
            lost_s=pl.when(failed).then((pl.col("end") - pl.col("dispatched")).fill_null(0)).otherwise(0).sum(),
            first_dispatched=pl.col("dispatched").first(),
            last_result=pl.col("result").last(),
            last_reason=pl.col("reason").last(),
            last_reason_line=pl.col("reason_line").last(),
        )
        .join(exit_codes, "task", "left")
    )


def last_note(tasks, reason_notes):
    """The last reason that the manager wrote about each task before its end."""
    is_last_row = tasks.select("task", "created_line", line=pl.col("done_line").fill_null(0))
    found = asof(is_last_row, reason_notes.select("task", "line", "note", "note_line"), "task")
    return found.filter(pl.col("note_line") > pl.col("created_line")).select("task", "note", "note_line")


def endings():
    """How a task ended, as cases (when, result, reason, line of the reason) of which the first one that fits holds."""
    unsent, note = pl.col("done_from") == READY, pl.col("note")
    last, reason, line = (
        pl.col("last_result").fill_null("unfinished"),
        pl.col("last_reason"),
        pl.col("last_reason_line"),
    )
    return [
        (~pl.col("is_done"), pl.lit("unfinished"), None, None),
        # It ended while it waited, and the manager wrote why
        (unsent & note.is_not_null(), pl.lit("failed"), note, pl.col("note_line")),
        # It ended while it waited, since the program took it back
        (unsent, pl.lit("cancelled"), None, None),
        # Its last try was lost with a worker, and it got no other one
        (reason.is_in(["worker lost", "worker lost its state"]), last, pl.lit("retries used up"), line),
        # It ended as its last attempt did
        (pl.lit(True), last, reason, line),
    ]


def with_result(tasks):
    """The result, the reason and the line of the reason of each task, as endings says."""
    result = reason = line = pl.when(pl.lit(False)).then(None)
    for case, how, why, where in endings():
        result, reason, line = result.when(case).then(how), reason.when(case).then(why), line.when(case).then(where)
    return tasks.with_columns(result=result, reason=reason, reason_line=line)
