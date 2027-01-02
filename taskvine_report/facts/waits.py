"""The time that tasks wait to be sent, and what the cluster does meanwhile."""

import numpy as np
import polars as pl

from ..arrays import words_of
from ..grouped_rows import running_sum, value_near
from .ledger import ONE_CORE, sum_over_time
from .states import READY, RUNNING

FULL = 0.01  # cores that may be free in a cluster that counts as full


def queue(log, state_changes, library_ids):
    """Every stay of a task in the state READY, with the number of the try that it waits for."""
    changes = state_changes.changes.filter(~pl.col("task").is_in(library_ids.implode())).with_columns(
        next_t=value_near("task", "t", -1),
        next_state=value_near("task", "new", -1),
        tried=running_sum("task", (pl.col("new") == RUNNING).cast(pl.Int64)),
    )
    return changes.filter(pl.col("new") == READY).select(
        "task",
        "line",
        start="t",
        end=pl.col("next_t").fill_null(log.length),
        next_try=pl.col("tried") + 1,
        ended=pl.when(pl.col("next_state") == RUNNING)
        .then(pl.lit("sent"))
        .when(pl.col("next_state").is_not_null())
        .then(pl.lit("given up"))
        .otherwise(pl.lit("run ended")),
    )


def waits(queue, cluster_loads, task_results):
    """The table of the waits, with the state of the whole cluster during each one, whatever the task was."""
    found = queue.join(task_results.select("task", "kind"), "task", "left", maintain_order="left")
    start, end = found["start"].to_numpy(), found["end"].to_numpy()
    empty = pl.col("size") == 0
    full = ~empty & (pl.col("size") - pl.col("busy") < ONE_CORE * FULL)
    time_with = lambda state: np.round((total := sum_over_time(cluster_loads, state))(end) - total(start))
    times = {"empty_s": time_with(empty), "full_s": time_with(full)}
    times["free_s"] = np.maximum(end - start - times["empty_s"] - times["full_s"], 0.0)
    longest = np.stack(list(times.values())).argmax(axis=0)
    order = found.select(pl.arg_sort_by("start", "task", "line")).to_series()
    return found.with_columns(
        **{name: pl.Series(values, dtype=pl.Float64) for name, values in times.items()},
        seconds=pl.col("end") - pl.col("start"),
        state=words_of(np.where(end > start, longest, 3), ["no worker", "all in use", "some free", "no wait"]),
        **{"try": "next_try"},
    )[order]
