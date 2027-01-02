"""Where the cores went, and what ran and waited at each moment."""

import numpy as np
import polars as pl

from ..arrays import find, numbers, place_of
from .core import (
    AS_IT_IS,
    BUCKET,
    bucketed,
    clip,
    counts_over_time,
    edges,
    in_buckets,
    inside,
    level_columns,
    lines_by,
    lines_of,
    metric,
    overlapping,
    show_levels,
    total_of,
    totals,
    whole_microseconds,
)

USES = ("useful", "lost", "cancelled", "unfinished", "waiting", "idle", "other")
USE = (
    pl.when(pl.col("state").is_in(["idle", "other"]))
    .then("state")
    .when(pl.col("state") == "retrieving")
    .then(pl.lit("waiting"))
    .when(pl.col("result") == "success")
    .then(pl.lit("useful"))
    .when(pl.col("result").is_in(["cancelled", "unfinished"]))
    .then(pl.col("result").cast(pl.String))
    .otherwise(pl.lit("lost"))
    .alias("use")
)
LENGTH = pl.col("end") - pl.col("start")


def ledger(result, facts):
    """The core time ledger of the whole run with the use of each row, kept for the next window."""
    return result.once(
        "ledger",
        lambda: facts["core_ledger"].select(
            "session",
            "start",
            "end",
            "cores",
            "attempt",
            "library_cores",
            USE.cast(pl.Enum(USES)),
            recovery=(pl.col("kind") == "recovery").fill_null(False),
            queued=pl.col("queued_core_s").fill_null(0.0),
        ),
    )


def core_rows(rows, facts, a, b):
    """The rows of the ledger cut to a window, with their core time and the idle part for which tasks were waiting."""
    if a > 0 or b < facts["run"]["duration_s"][0]:
        every = overlapping(rows, a, b)
        whole = (pl.col("start") >= a) & (pl.col("end") <= b)
        cut = clip(every.filter(~whole), a, b)
        at, fill = facts["cluster"]["time"].to_numpy(), facts["cluster"]["fill_s"].to_numpy()
        gain = (
            np.interp(cut["end"].to_numpy(), at, fill) - np.interp(cut["start"].to_numpy(), at, fill)
            if len(cut)
            else []
        )
        rows = pl.concat(
            [
                every.filter(whole),
                cut.with_columns(
                    queued=pl.when(pl.col("use") == "idle")
                    .then(pl.Series(gain, dtype=pl.Float64) * pl.col("cores"))
                    .otherwise(0.0)
                ),
            ]
        )
    return rows.with_columns(core_s=LENGTH * pl.col("cores"))


def workflow_rows(rows, where):
    """The rows of the workflow.

    Those of recovery tasks would mix two kinds of work, so they are there only when the filter asks for a kind.
    """
    return rows if "kind" in where else rows.filter(pl.col("kind") == "workflow")


@metric(
    "Where did the core time go?",
    "Core seconds of every connected core inside the time range.",
    ("core_ledger", "cluster", "sessions"),
    {
        "main": {
            "use": (
                "",
                "useful for attempts that succeed, lost for attempts that fail, cancelled for attempts "
                "whose result nobody took, "
                "unfinished when the log ended first, "
                "waiting for finished attempts whose result is not fetched, idle, and with a filter also "
                "other for the attempts that it leaves out",
            ),
            "core_s": ("core s", "core time"),
            "share": ("fraction", "part of all connected core time"),
            "recovery_core_s": ("core s", "of this, recovery tasks"),
            "queued_core_s": (
                "core s",
                (
                    "idle only, the part for which a task was in the queue.  A task counts with the cores "
                    "that it got when it was sent, and one that was never sent with one core, as the log does "
                    "not state its request"
                ),
            ),
            "library_core_s": ("core s", "idle only, cores of a started library that ran no call"),
        }
    },
    filters=("kind", "category", "host", "result", "reason"),
    first=AS_IT_IS,
)
def core_time(result, facts, a, b):
    rows = core_rows(ledger(result, facts), facts, a, b)
    total = rows["core_s"].sum()
    found = (
        rows.group_by("use")
        .agg(
            pl.col("core_s").sum(),
            recovery_core_s=pl.col("core_s").filter("recovery").sum(),
            queued_core_s=pl.col("queued").sum(),
            library_core_s=(pl.col("library_cores").fill_null(0) * LENGTH).sum(),
        )
        .with_columns(pl.col("use").cast(pl.String))
    )
    uses = [use for use in USES if use != "other" or use in found["use"]]
    result.tables["main"] = (
        pl.DataFrame({"use": uses})
        .join(found, "use", "left", maintain_order="left")
        .fill_null(0.0)
        .with_columns(share=pl.col("core_s") / total if total else pl.lit(None, pl.Float64))
    )
    result.counted = result.total = facts["sessions"].filter((pl.col("end") > a) & (pl.col("connected") < b)).height


def core_lines(result, facts):
    """How many cores are in each part of the ledger from each time on, for the whole run.

    The uses and the states are sums of these parts.
    """

    def make():
        held, good = pl.col("state").is_in(["sent", "running"]), pl.col("result") == "success"
        parts = {
            "idle": pl.col("state") == "idle",
            "other": pl.col("state") == "other",
            "retrieving": pl.col("state") == "retrieving",
            "sent": (pl.col("state") == "sent") & good,
            "success": (pl.col("state") == "running") & good & (pl.col("kind") == "workflow"),
            "recovery": (pl.col("state") == "running") & good & (pl.col("kind") == "recovery"),
            "unfinished": held & (pl.col("result") == "unfinished"),
            "failed": held & (pl.col("result") == "failed"),
            "cancelled": held & (pl.col("result") == "cancelled"),
        }
        part = pl.when(False).then(pl.lit(0, pl.Int8))
        for number, rule in enumerate(parts.values()):
            part = part.when(rule).then(pl.lit(number, pl.Int8))
        rows = facts["core_ledger"].select("start", "end", "cores", part=part)
        if rows["part"].null_count():
            rows = rows.drop_nulls("part")
        return lines_by(list(parts), rows["part"].to_numpy(), *(rows[c].to_numpy() for c in ("start", "end", "cores")))

    return result.once("core_lines", make)


PARTS = ("idle", "other", "retrieving", "sent", "success", "recovery", "unfinished", "failed", "cancelled")
IN_USE = tuple(part for part in PARTS if part not in ("idle", "other"))
OTHER = "other for attempts that the filter leaves out"


def has_others(result):
    return {"other": ["other"]} if set(result.where) - {"host", "worker"} else {}


@metric(
    "How were the cores used over time?",
    "Cores in each use, as the mean over each step with the lowest and highest value.",
    ("core_ledger",),
    level_columns(
        "cores",
        (
            f"useful, lost, cancelled, unfinished, waiting, idle as in core_time, in use for the first five together, "
            f"connected for all of them, and with a filter {OTHER}"
        ),
    ),
    filters=("kind", "category", "host", "result", "reason"),
)
def core_use(result, facts, a, b):
    bounds, result.bucket_s = edges(a, b)
    show_levels(
        result,
        in_buckets(
            core_lines(result, facts),
            bounds,
            {
                "useful": ["sent", "success", "recovery"],
                "lost": ["failed"],
                "cancelled": ["cancelled"],
                "unfinished": ["unfinished"],
                "waiting": ["retrieving"],
                "idle": ["idle"],
                "in use": IN_USE,
                "connected": PARTS,
                **has_others(result),
            },
        ),
        bounds,
    )
    result.counted = result.total = overlapping(facts["core_ledger"].select("session", "start", "end"), a, b)[
        "session"
    ].n_unique()


STATES = {
    "success": "a workflow attempt that succeeds runs",
    "recovery": "a recovery attempt that succeeds runs",
    "failed": "an attempt that fails, from its dispatch on",
    "cancelled": "an attempt whose result nobody takes, from its dispatch on",
    "unfinished": "an attempt without an end",
    "waiting": (
        "an attempt that succeeds was sent and has not begun, or any attempt is finished and its result is not fetched"
    ),
    "idle": "no attempt",
}


@metric(
    "What did each core do at each moment?",
    (
        "Cores in each state of the timeline, as the mean over each step with the lowest and highest value, "
        "and the core time inside the time range."
    ),
    ("core_ledger", "attempts"),
    {
        **level_columns(
            "cores",
            ", ".join(f"{name} when {why}" for name, why in STATES.items())
            + f", in use for all but idle, connected for all of them, and with a filter {OTHER}",
        ),
        "time": {
            "state": ("", "as series in main"),
            "core_s": ("core s", "core time"),
            "share": ("fraction", "part of all connected core time"),
        },
    },
    filters=("kind", "category", "host", "result", "reason"),
    first=AS_IT_IS,
)
def core_states(result, facts, a, b):
    bounds, result.bucket_s = edges(a, b)
    lines = in_buckets(
        core_lines(result, facts),
        bounds,
        {
            **{name: [name] for name in ("success", "recovery", "failed", "cancelled", "unfinished")},
            "waiting": ["sent", "retrieving"],
            "idle": ["idle"],
            "in use": IN_USE,
            "connected": PARTS,
            **has_others(result),
        },
    )
    show_levels(result, lines, bounds)
    core_s = (
        result.tables["whole"]
        .filter(~pl.col("series").is_in(["in use", "connected"]))
        .select(state="series", core_s=pl.col("mean") * (b - a))
    )
    total = core_s["core_s"].sum()
    result.tables["time"] = core_s.with_columns(share=pl.col("core_s") / total if total else pl.lit(None, pl.Float64))
    there = lambda frame: (
        frame.filter((pl.col("dispatched") <= b) & (pl.col("end").is_null() | (pl.col("end") >= a))).height
    )
    result.counted = result.total = there(facts["attempts"])
    if short := there(
        result.once(
            "no core",
            lambda: (
                facts["attempts"]
                .select("dispatched", "end")
                .filter(
                    pl.Series(
                        find(
                            place_of(numbers(facts["core_ledger"]["attempt"])), facts["attempts"]["attempt"].to_numpy()
                        )
                        < 0
                    )
                )
            ),
        )
    ):
        result.left_out.append([short, "attempts that held no core for any time"])


@metric(
    "How much ran and waited, against the cores that were there?",
    (
        "Attempts from their dispatch to their end, and tasks in the queue, as the mean over each step with "
        "the lowest and highest value."
    ),
    ("attempts", "waits", "sessions", "core_ledger", "cluster"),
    level_columns(
        "attempts, tasks or cores",
        (
            "runs and succeeds, runs and fails, runs and is not taken, runs and never ends, recovery runs, "
            "waits for retrieval, at the workers for all of these together, queued tasks, queued recovery, "
            "connected cores"
        ),
    ),
    filters=("kind", "category", "host", "result", "reason"),
    first=AS_IT_IS,
)
def load(result, facts, a, b):
    bounds, result.bucket_s = edges(a, b)
    length = facts["run"]["duration_s"][0]

    def make():
        left = facts["sessions"].select("session", session_end="end")
        at = (
            facts["attempts"]
            .select("session", "kind", "result", "dispatched", "finished", "end")
            .join(left, "session", "left")
            .with_columns(stop=pl.min_horizontal(pl.coalesce("end", pl.lit(length)), "session_end"))
        )
        at = at.with_columns(done=pl.min_horizontal(pl.coalesce("finished", pl.lit(length)), "stop"))
        own, again = pl.col("kind") == "workflow", pl.col("kind") == "recovery"
        parts = {
            "runs and succeeds": own & (pl.col("result") == "success"),
            "runs and fails": own & (pl.col("result") == "failed"),
            "runs and is not taken": own & (pl.col("result") == "cancelled"),
            "runs and never ends": own & (pl.col("result") == "unfinished"),
            "recovery runs": again,
        }
        groups = {
            name: at.filter(rule & (pl.col("done") > pl.col("dispatched"))).select(start="dispatched", end="done")
            for name, rule in parts.items()
        }
        groups["waits for retrieval"] = at.filter(pl.col("done") < pl.col("stop")).select(start="done", end="stop")
        waits = facts["waits"].filter(pl.col("end") > pl.col("start"))
        groups["queued tasks"], groups["queued recovery"] = (
            waits.filter(rule).select("start", "end") for rule in (own, again)
        )
        return at.select("dispatched", "done", "stop"), lines_of(groups)

    at, lines = result.once("load", make)
    names = {name: [name] for name in lines[1]}
    names["at the workers"] = [name for name in names if not name.startswith("queued")]
    lines = in_buckets(lines, bounds, names)
    if result.where:
        lines["connected cores"] = in_buckets(core_lines(result, facts), bounds, {"all": PARTS})["all"]
    else:  # the same line, already added up
        lines["connected cores"] = bucketed(
            facts["cluster"]["time"].to_numpy(), facts["cluster"]["cores"].to_numpy(), whole_microseconds(bounds)
        )
    show_levels(result, lines, bounds)
    result.counted = result.total = len(overlapping(at, a, b, "dispatched", "done"))
    if short := len(at.filter((pl.col("dispatched") >= pl.col("stop")) & pl.col("dispatched").is_between(a, b))):
        result.left_out.append([short, "attempts that ended at the moment they were sent"])


STAGES = {
    "sent": "sent by the manager and not begun at the worker",
    "running": "running at the worker",
    "ended there": "ended at the worker before the manager heard of it",
    "retrieval": "finished, and the manager had not taken the result",
    "times not known": "at the worker, for an attempt of which the log does not say when it began there",
}


def stages(facts):
    """Each stage of each attempt as a row with its start, its end and its session.

    The stages of an attempt follow on each other from its dispatch to its end, and never go past its connection.
    """
    length = facts["run"]["duration_s"][0]
    at = (
        facts["attempts"]
        .select("session", "dispatched", "exec_start", "exec_end", "finished", "end")
        .join(facts["sessions"].select("session", session_end="end"), "session", "left")
        .with_columns(stop=pl.min_horizontal(pl.coalesce("end", pl.lit(length)), "session_end"))
    )
    until = lambda column: pl.min_horizontal(pl.coalesce(column, "stop"), "stop")
    at = at.with_columns(begun=until("exec_start"), over=until("exec_end"), heard=until("finished"))
    known = pl.col("exec_start").is_not_null()
    parts = {
        "sent": ("dispatched", "begun", known),
        "running": ("begun", "over", known),
        "ended there": ("over", "heard", known),
        "times not known": ("dispatched", "heard", ~known),
        "retrieval": ("heard", "stop", pl.lit(True)),
    }
    return pl.concat(
        at.filter(rule & (pl.col(end) > pl.col(start))).select("session", start=start, end=end, stage=pl.lit(name))
        for name, (start, end, rule) in parts.items()
    )


@metric(
    "How far were the attempts at the workers?",
    (
        "Attempts of workflow and recovery tasks in each stage between the dispatch and the result, as the mean over "
        "each step with the lowest and highest value.  All stages together are the attempts at the workers of load."
    ),
    ("attempts", "sessions"),
    level_columns("attempts", ", ".join(f"{name} when {why}" for name, why in STAGES.items())),
    filters=("kind", "category", "host", "result", "reason"),
    first=AS_IT_IS,
)
def attempt_stages(result, facts, a, b):
    bounds, result.bucket_s = edges(a, b)

    def make():
        rows = stages(facts)
        return lines_of({name: rows.filter(pl.col("stage") == name).select("start", "end") for name in STAGES})

    show_levels(result, in_buckets(result.once("stages", make), bounds, {name: [name] for name in STAGES}), bounds)
    there = facts["attempts"].select("dispatched", end=pl.col("end").fill_null(facts["run"]["duration_s"][0]))
    result.counted = result.total = len(overlapping(there, a, b, "dispatched"))


@metric(
    "When were attempts sent, and how many of them were not the first one of their task?",
    "Attempts by the moment the manager had sent them.",
    ("attempts",),
    {
        "main": {
            **BUCKET,
            "series": (
                "",
                (
                    "first for the first attempt of a workflow task, again for each later one, and recovery for "
                    "every attempt of a recovery task"
                ),
            ),
            "count": ("attempts", "in this step"),
        },
        "totals": total_of("attempts"),
    },
    filters=("kind", "category", "host", "result", "reason"),
    first=AS_IT_IS,
)
def attempts_sent(result, facts, a, b):
    bounds, result.bucket_s = edges(a, b)
    sent = facts["attempts"].select("dispatched", "try", "kind")
    mine = inside(sent, a, b, facts["run"]["duration_s"][0], "dispatched").with_columns(
        series=pl.when(pl.col("kind") == "recovery")
        .then(pl.lit("recovery"))
        .when(pl.col("try") == 1)
        .then(pl.lit("first"))
        .otherwise(pl.lit("again"))
    )
    result.tables["main"] = counts_over_time(mine, "dispatched", bounds, ["first", "again", "recovery"])
    totals(result)
    result.counted = result.total = len(mine)


@metric(
    "When did attempts end, and with which reason did they fail?",
    "Attempts by the moment the manager had their result or gave them up.",
    ("attempts",),
    {
        "main": {
            **BUCKET,
            "series": (
                "",
                (
                    "success, recovery for a recovery attempt that succeeded, cancelled, and the reason of a "
                    "failure, or failed when they are by result"
                ),
            ),
            "count": ("attempts", "in this step"),
        },
        "totals": total_of("attempts"),
    },
    params={"by": ("reason", "reason for one line for each reason of a failure, result for one line for all failures")},
    filters=("kind", "category", "host", "result", "reason"),
    first=tuple(({"by": by}, {"kind": [kind]}) for by in ("result", "reason") for kind in ("workflow", "recovery")),
)
def attempts_ended(result, facts, a, b, by):
    if by not in ("reason", "result"):
        raise ValueError(f"attempts_ended goes by reason or by result, not by {by}")
    bounds, result.bucket_s = edges(a, b)
    length = facts["run"]["duration_s"][0]
    ended = facts["attempts"].select("end", "result", "reason", "kind").drop_nulls("end")
    mine = inside(ended, a, b, length, "end").with_columns(
        series=pl.when(pl.col("result") == "failed")
        .then("reason" if by == "reason" else "result")
        .when(pl.col("kind") == "recovery")
        .then(pl.lit("recovery"))
        .otherwise("result")
    )
    names = mine.group_by("series").len().sort("len", "series", descending=[True, False])["series"].to_list()
    result.tables["main"] = counts_over_time(mine, "end", bounds, ["success"] + [n for n in names if n != "success"])
    totals(result)
    result.counted = result.total = len(mine)
    open_ = facts["attempts"].filter(pl.col("end").is_null())["kind"]
    if len(open_):
        result.left_out.append(
            [
                len(open_),
                f"{'recovery ' if (open_ == 'recovery').all() else ''}attempts that had not finished when the log "
                "ended",
            ]
        )


@metric(
    "How far was the workflow?",
    (
        "Workflow tasks by the moment of their end, added up.  The times are those of the ends, and steps of equal "
        "length "
        "when there are more of them."
    ),
    ("tasks",),
    {
        "main": {
            "time": ("s", "moment"),
            "success": ("tasks", "had succeeded then"),
            "failed": ("tasks", "had failed then"),
            "cancelled": ("tasks", "had ended with no result taken then"),
        },
        "marks": {
            "share": ("fraction", "part of all tasks"),
            "time": ("s", "when this part had ended with success, null when it never did"),
        },
    },
    filters=("category",),
    first=AS_IT_IS,
)
def progress(result, facts, a, b):
    bounds, result.bucket_s = edges(a, b)
    tasks = facts["tasks"].filter(pl.col("kind") == "workflow")
    done = tasks.select("done", "result").drop_nulls("done").sort("done")
    ends = done.filter(pl.col("done").is_between(a, b))["done"].unique().to_numpy()
    if len(ends) < len(bounds):
        bounds, result.bucket_s = np.union1d([a, b], ends), None
    by = {name: done.filter(pl.col("result") == name)["done"].to_numpy() for name in ("success", "failed", "cancelled")}
    result.tables["main"] = pl.DataFrame(
        {"time": bounds, **{name: np.searchsorted(times, bounds, side="right") for name, times in by.items()}}
    )
    good = by["success"]
    shares = [0.5, 0.9, 0.99, 1.0]
    places = [int(np.ceil(s * len(tasks) - 1e-9)) - 1 for s in shares]
    result.tables["marks"] = pl.DataFrame(
        {"share": shares, "time": [float(good[p]) if 0 <= p < len(good) else None for p in places]},
        schema_overrides={"time": pl.Float64},
    )
    result.counted, result.total = len(done), len(tasks)
    if open_ := len(tasks) - len(done):
        result.left_out.append([open_, "tasks that had not finished when the log ended"])


@metric(
    "What was the state of the run while tasks waited, and how long did they wait?",
    (
        "Waits of workflow tasks by the moment they ended, each with all of its length.  Recovery tasks are in the "
        "table of all waits alone, unless the filter names a kind."
    ),
    ("waits",),
    {
        "main": {
            "state": (
                "",
                (
                    "no worker when none was connected, all in use when no connected worker had a free core, "
                    "some free when one had, no wait for the waits of 0 s"
                ),
            ),
            "seconds": ("task s", "queue time with this state"),
            "share": ("fraction", "part of the whole queue time"),
            "waits": ("waits", "where it is the longest state"),
        },
        "whole": {
            "kind": ("", "workflow or recovery"),
            "waits": ("waits", "that ended"),
            "p50_s": ("s", "median length"),
            "mean_s": ("s", "mean length"),
        },
    },
    filters=("kind", "category"),
    first=AS_IT_IS,
)
def wait_states(result, facts, a, b):
    every = inside(facts["waits"], a, b, facts["run"]["duration_s"][0], "end")
    waits, of = workflow_rows(every, result.where), pl.col("seconds")
    parts = {"all in use": "full_s", "some free": "free_s", "no worker": "empty_s", "no wait": None}
    total = waits["seconds"].sum()
    main = dict(waits["state"].value_counts().iter_rows())
    spent = {state: waits[part].sum() if part else 0.0 for state, part in parts.items()}
    result.tables["main"] = pl.DataFrame(
        [
            {
                "state": state,
                "seconds": seconds,
                "share": seconds / total if total else None,
                "waits": main.get(state, 0),
            }
            for state, seconds in spent.items()
        ],
        schema={
            "state": pl.String,
            "seconds": pl.Float64,
            "share": pl.Float64,
            "waits": pl.Int64,
        },
    ).sort("seconds", descending=True, maintain_order=True)
    result.tables["whole"] = (
        every.group_by("kind")
        .agg(waits=pl.len().cast(pl.Int64), p50_s=of.median(), mean_s=of.mean())
        .sort("kind", descending=True)
    )
    result.counted = result.total = len(waits)
