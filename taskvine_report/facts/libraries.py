"""The libraries that ran at workers.  A library is a task that takes function calls."""

import polars as pl

from .states import INITIAL, RUNNING
from .stays import with_description

GIVEN_BACK = 40  # the result of a library that its worker gave back before its process started
STARTED = 2  # the state in the message about a library that is ready for calls
NO_LIBRARIES = pl.DataFrame(
    schema={
        "library": pl.Int64,
        "session": pl.Int32,
        "provides_library": pl.Int32,
        "cores": pl.Float64,
        "slots": pl.Int64,
        "dispatched_line": pl.Int64,
        "started": pl.Int64,
        "ended": pl.Int64,
        "ended_line": pl.Int64,
    }
)
MODES = {1: "direct", 2: "fork"}


def library_ids(state_changes, descriptions):
    """The tasks that are libraries.  They are sent without ever being READY, and their description says so."""
    changes = state_changes.changes
    unready = changes.filter((pl.col("old") == INITIAL) & (pl.col("new") == RUNNING))["task"]
    described = descriptions.filter(pl.col("provides_library").is_not_null())["task"]
    return pl.concat([unready, described]).unique()


def library_runs(log, stays, descriptions, library_ids, connections):
    """Each library at a worker, with its start, its end and the reason of that."""
    mine = stays.filter(pl.col("task").is_in(library_ids.implode()))
    runs = with_description(mine, descriptions, "provides_library", "cores", "slots", "mode")
    runs = runs.rename({"task": "library"})
    updates, results = log.rows("library_update"), log.rows("complete")
    started = updates.filter(pl.col("state") == STARTED).select(library="task", started="t", started_line="line")
    marked = lambda rows, name: rows.select(library="task", **{name: pl.lit(True)})
    for other in (
        started,
        marked(log.rows("library_failed", "task"), "failed"),
        marked(results.filter(pl.col("result") == GIVEN_BACK), "given_back"),
        marked(results.filter(pl.col("result") != GIVEN_BACK), "over"),
    ):
        runs = runs.join(other.unique("library", keep="first"), "library", "left")
    runs = runs.join(connections.select("session", "left", "left_line"), "session", "left")
    # The manager may write down the end of a library a few lines after its worker left
    ended = pl.col("end").is_not_null()
    with_worker = pl.col("left").is_not_null() & (~ended | (pl.col("end") >= pl.col("left")))
    return runs.sort("dispatched_line").with_columns(
        ended=pl.min_horizontal("end", "left"),
        ended_line=pl.when(with_worker).then("left_line").otherwise("end_line"),
        end_reason=pl.when(pl.col("failed"))
        .then(pl.lit("failed"))
        .when(pl.col("given_back") & pl.col("started").is_null())
        .then(pl.lit("given back"))
        .when(pl.col("over") & ended)
        .then(pl.lit("ended"))
        .when(with_worker)
        .then(pl.lit("worker left"))
        .when(ended)
        .then(pl.lit("stopped")),
        slots=pl.col("slots").fill_null(1).clip(1),
        cores=pl.col("cores").fill_null(0.0),
    )


def libraries(library_runs, raw_attempts):
    """The table of the libraries, with the calls that each one took."""
    sent = raw_attempts.filter(pl.col("needs_library").is_not_null()).select(
        "session", "dispatched_line", provides_library="needs_library"
    )
    during = (pl.col("dispatched_line") > pl.col("sent_line")) & (
        pl.col("dispatched_line") < pl.col("ended_line").fill_null(2**62)
    )
    runs = library_runs.rename({"dispatched": "sent", "dispatched_line": "sent_line"})
    calls = (
        runs.select("library", "session", "provides_library", "sent_line", "ended_line")
        .join(sent, ["session", "provides_library"])
        .filter(during)
        .group_by("library")
        .agg(calls=pl.len().cast(pl.Int64))
    )
    return (
        runs.join(calls, "library", "left")
        .sort("sent_line", "library")
        .with_columns(
            pl.col("calls").fill_null(0),
            name="provides_library",
            mode=pl.col("mode").replace_strict(MODES, default=None, return_dtype=pl.String),
        )
    )
