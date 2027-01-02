"""Each stay of a task at a worker, from the change to RUNNING on.  It is an attempt of the task or a library."""

import polars as pl

from ..arrays import asof
from ..grouped_rows import value_near
from .states import READY, RUNNING, WAITING


def stays(state_changes):
    """Every change to RUNNING, with what came before it and the one or two changes that ended it.

    A stay is finished when the worker said so, which is the change to WAITING_RETRIEVAL.  Its end is the change
    after that, or the first one when it did not finish.  The rows of a task stand together.
    """
    changes = state_changes.changes.with_columns(
        *(value_near("task", name).alias(f"before_{name}") for name in ("t", "new", "line")),
        *(value_near("task", name, -n).alias(f"next{n}_{name}") for n in (1, 2) for name in ("line", "t", "new")),
    ).filter(pl.col("new") == RUNNING)
    finished = pl.col("next1_new") == WAITING
    end = lambda name: pl.when(finished).then(f"next2_{name}").otherwise(f"next1_{name}")
    return changes.select(
        "task",
        dispatched="t",
        dispatched_line="line",
        since=pl.col("before_line").fill_null(0),
        ready=pl.when(pl.col("before_new") == READY).then("before_t"),
        finished=pl.when(finished).then("next1_t"),
        finished_line=pl.when(finished).then("next1_line"),
        end=end("t"),
        end_line=end("line"),
        end_state=end("new"),
    )


def descriptions(log):
    """What the manager wrote about a task when it sent it, from "tx to worker task 7" and the lines after it.

    described_before is the line of the description before it at the same worker.
    """
    before = pl.col("line").shift(1, fill_value=0).over("session")
    return log.rows("task").with_columns(pl.col("task").fill_null(-1), described_before=before)


def with_description(stays, descriptions, *names):
    """Adds these fields of the description of the task, its line and its session."""
    names = ("session", *names, "description_line")
    text = descriptions.with_columns(description_line="line").select("task", "line", *names)
    found = asof(stays.rename({"dispatched_line": "line"}), text, "task").rename({"line": "dispatched_line"})
    # A text from before the last change belongs to an earlier stay, and the one of this stay is missing
    stale = found["description_line"] < found["since"]
    if stale.any():
        found = found.with_columns(pl.when(~stale.fill_null(False)).then(name).alias(name) for name in names)
    return found.drop("since")
