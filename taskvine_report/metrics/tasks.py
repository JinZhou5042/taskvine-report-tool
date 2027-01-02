"""Tasks and attempts, by category, by phase, and by how often they were tried."""

import numpy as np
import polars as pl

from ..arrays import distinct, find, numbers, place_of
from .core import (
    AS_IT_IS,
    BUCKET,
    SUMMARY,
    clip,
    counts_over_time,
    edges,
    inside,
    metric,
    summaries,
    summary,
    total_of,
    totals,
)
from .load import core_rows, ledger, workflow_rows

QUANTITIES = {
    "execution": ("s", "time an attempt that succeeded ran at the worker, by its end"),
    "time until lost": ("s", "time from the dispatch of an attempt without success to its failure, by its end"),
    "waiting": ("s", "length of a wait in the queue, by its end"),
    "retrieval": ("s", "time a finished attempt waited until the manager had its result, by its end"),
    "response": ("s", "time from the submission of a task to its result, by its end"),
    "input size": ("bytes", "size of files that came from the program or a url, by their first copy"),
    "output size": ("bytes", "size of files that tasks made, by their first copy"),
    "retention": ("s", "time a temporary file had at least one copy, by its first copy"),
    "other retention": ("s", "time a file that is not temporary had at least one copy, by its first copy"),
    "most copies": ("copies", "largest number of copies of a file at the same time, by its first copy"),
    "transfer speed": ("bytes/s", "speed of transfers between workers that took at least 1 ms, by their end"),
}
COUNTED = ("most copies",)  # whole numbers, whose bars have whole numbers as their edges
# Filters that a quantity does not follow.  A file belongs to no attempt alone, and a transfer to machines only
OF_ATTEMPTS = ("kind", "category", "result", "reason")
TIMES = ("execution", "time until lost", "waiting", "retrieval", "response")
OF_FILES = ("input size", "output size", "retention", "other retention", "most copies")
NO_EFFECT = {"transfer speed": OF_ATTEMPTS, **dict.fromkeys(OF_FILES, (*OF_ATTEMPTS, "host", "worker"))}


def ends(facts, *more):
    """Attempts with an end.  Only the columns that are used, since a filter copies all that are there."""
    return facts["attempts"].select("end", "result", "category", "exec_start", "ran_s", *more).drop_nulls("end")


def waiting_times(facts, a, b, length, where):
    waits = facts["waits"]
    if {"host", "worker", "result", "reason"} & set(where):  # only the waits before the attempts that the filter leaves
        waits = waits.join(facts["attempts"].select("task", "try"), ["task", "try"], "semi")
    return workflow_rows(
        inside(waits.select("task", "try", "start", "end", "seconds"), a, b, length, "end").join(
            facts["tasks"].select("task", "category", "kind"), "task", "left", maintain_order="left"
        ),
        where,
    )


def quantity(facts, what, a, b, where, named=False):
    """All values of one quantity in a window, with the category where there is one.

    With named they also have since, the moment that gives their order, and the number of what they belong to.
    """
    length = facts["run"]["duration_s"][0]
    none = pl.lit(None, pl.String).alias("group")
    about = lambda since, number, attempt=None: (
        {"since": since, "number": number, "try": pl.lit(None, pl.Int64) if attempt is None else attempt}
        if named
        else {}
    )
    if what in ("execution", "time until lost", "retrieval"):
        more = ("ready", "task", "try") if named else ()
        rows = workflow_rows(inside(ends(facts, "dispatched", "finished", "kind", *more), a, b, length, "end"), where)
        if what == "execution":
            rows = rows.filter(pl.col("result") == "success").with_columns(value="ran_s")
        elif what == "retrieval":
            rows = rows.filter(pl.col("finished").is_not_null()).with_columns(value=pl.col("end") - pl.col("finished"))
        else:
            rows = rows.filter(pl.col("result") == "failed").with_columns(
                value=pl.coalesce("finished", "end") - pl.col("dispatched")
            )
        return rows.select("value", group="category", **about("ready", "task", "try"))
    if what == "waiting":
        rows = waiting_times(facts, a, b, length, where)
        return rows.select(value="seconds", group="category", **about("start", "task", "try"))
    if what == "response":
        rows = inside(
            facts["tasks"]
            .filter(pl.col("kind") == "workflow")
            .select("task", "created", "done", "category")
            .drop_nulls("done"),
            a,
            b,
            length,
            "done",
        )
        return rows.select(value=pl.col("done") - pl.col("created"), group="category", **about("created", "task"))
    if what == "transfer speed":
        rows = facts["transfers"].filter(
            (pl.col("route") == "worker to worker") & (pl.col("result") == "ok") & (pl.col("seconds") >= 0.001)
        )
        return inside(rows, a, b, length, "ended").select(
            value=pl.col("bytes") / pl.col("seconds"), group=none, **about("requested", "file")
        )
    files = inside(facts["files"].filter(pl.col("first_copy").is_not_null()), a, b, length, "first_copy")
    made, temporary = pl.col("producer").is_not_null(), pl.col("kind") == "temp"
    keep, value = {
        "retention": (temporary, "kept_s"),
        "other retention": (~temporary.fill_null(False), "kept_s"),
        "most copies": (pl.lit(True), "most_copies"),
        "input size": (~made, "bytes"),
        "output size": (made, "bytes"),
    }[what]
    return files.filter(keep).select(value=pl.col(value).cast(pl.Float64), group="kind", **about("first_copy", "file"))


BARS = {
    "low": ("same", "lower edge of the bar, null for values of 0 or less"),
    "high": ("same", "upper edge of the bar"),
    "count": ("count", "values from low up to high"),
}


def bars_of(value, scale="log", counted=False):
    """Bars over sorted values, of equal ratio or of equal width.  Those of counted things have whole edges."""
    bars = {"low": [], "high": [], "count": []}
    if len(value):
        positive = value[value > 0]
        if scale == "log" and len(positive):
            if len(value) > len(positive):
                bars = {"low": [None], "high": [0.0], "count": [len(value) - len(positive)]}
            low, high = np.log10(positive[0]), np.log10(positive[-1])
            step = next((s for s in (0.05, 0.1, 0.2, 0.25, 0.5, 1) if (high - low) / s <= 40), 2)
            bounds = 10 ** (np.arange(np.floor(low / step), np.floor(high / step) + 2) * step)
            if counted:
                bounds = np.unique(np.ceil(np.append(bounds, positive[-1] + 1)))
        else:
            positive = value
            width = 10 ** np.ceil(np.log10(max(value[-1] - value[0], 1e-9) / 40))
            width = next(width * f for f in (0.1, 0.2, 0.5, 1) if (value[-1] - value[0]) / (width * f) <= 40)
            bounds = np.arange(np.floor(value[0] / width), np.floor(value[-1] / width) + 2) * width
        count = np.histogram(positive, bounds)[0]
        bars = {
            "low": bars["low"] + bounds[:-1].tolist(),
            "high": bars["high"] + bounds[1:].tolist(),
            "count": bars["count"] + count.tolist(),
        }
    return pl.DataFrame(bars, schema={"low": pl.Float64, "high": pl.Float64, "count": pl.Int64})


@metric(
    "How is a quantity spread?",
    (
        "All values in the time range, never a sample.  A time counts when it ends, and a file when its first "
        "copy is there.  Times are those of workflow tasks, unless the filter names a kind."
    ),
    ("attempts", "tasks", "waits", "files", "transfers"),
    {
        "main": BARS,
        "cdf": {"value": ("same", "value"), "share": ("fraction", "part of all values that are at most this large")},
        "summary": {"group": ("", "category, or kind of the file, all for everything together"), **SUMMARY},
    },
    params={
        "what": ("execution", ", ".join(f"{k} in {u} is the {m}" for k, (u, m) in QUANTITIES.items())),
        "scale": ("log", "log for bars of equal ratio, linear for bars of equal width"),
        "group": (None, "only this group"),
    },
    filters=("kind", "category", "host", "result", "reason"),
    first=tuple(({"what": what}, {}) for what in TIMES),
)
def distribution(result, facts, a, b, what, scale, group):
    if what not in QUANTITIES or scale not in ("log", "linear"):
        raise ValueError(f"distribution does not know {what} on a {scale} scale")
    rows = quantity(facts, what, a, b, result.where)
    result.no_effect = [name for name in result.where if name in NO_EFFECT.get(what, ())]
    result.total = len(rows)
    if group is not None:
        rows = rows.filter(pl.col("group") == group)
    if missing := rows["value"].null_count():
        result.left_out.append([missing, "values that the log does not say"])
    rows = rows.drop_nulls("value")
    value = np.sort(rows["value"].to_numpy())
    result.counted = len(value)
    result.tables["main"] = bars_of(value, scale, what in COUNTED)
    place = (
        np.unique(np.linspace(0, len(value) - 1, min(len(value), 400)).astype(int)) if len(value) else np.zeros(0, int)
    )
    result.tables["cdf"] = pl.DataFrame(
        {"value": value[place], "share": (place + 1) / max(len(value), 1)},
        schema={"value": pl.Float64, "share": pl.Float64},
    )
    each = rows.group_by("group").agg(summary("value")).sort("n", "group", descending=[True, False])
    whole = rows.select(summary("value")).with_columns(group=pl.lit("all"))
    result.tables["summary"] = pl.concat(
        [whole, each.with_columns(pl.col("group").fill_null("unknown")).select(whole.columns)]
    )


IN_ORDER = {
    "place": ("", "place in the order, from 0, of the first value of the row"),
    "count": ("values", "in the row"),
    "low": ("same", "the smallest of them"),
    "p50": ("same", "their median"),
    "high": ("same", "the largest of them"),
    "number": ("id", "task or file with the largest one"),
    "try": ("", "its attempt, null where the value belongs to no attempt"),
}


def in_order(rows, most):
    """Rows in the order that they have, each by itself, or as many neighbours together as leave at most this many."""
    each = -(-len(rows) // most) or 1
    largest = lambda column: pl.col(column).get(pl.col("value").arg_max())
    return (
        rows.with_row_index("place")
        .with_columns(pl.col("place").cast(pl.Int64))
        .group_by("series", pl.col("place") // each * each, maintain_order=True)
        .agg(
            count=pl.len().cast(pl.Int64),
            low=pl.col("value").min(),
            p50=pl.col("value").median(),
            high=pl.col("value").max(),
            number=largest("number"),
            **{"try": largest("try")},
        )
    )


# An attempt without success has no time of running, so it stands beside the others with the time until it was lost
BESIDE = {"execution": ("execution", "time until lost")}


@metric(
    "How long or how large was each one, in the order in which they came?",
    (
        "The same values as in distribution, in the order of the submission, which for an attempt is the moment when "
        "it began to wait, and for a file that of its first copy.  With more values than rows, neighbours share a row "
        "that has the smallest, the median and the largest one of them."
    ),
    ("attempts", "tasks", "waits", "files", "transfers"),
    {"main": {"series": ("", "the quantity, and for execution also time until lost"), **IN_ORDER}},
    params={
        "what": ("execution", "a quantity as in distribution"),
        "most": (8000, "rows at most for each series"),
    },
    filters=("kind", "category", "host", "result", "reason"),
    first=tuple(
        ({"what": what}, {}) for what in QUANTITIES if what not in (*BESIDE["execution"][1:], "transfer speed")
    ),
)
def one_by_one(result, facts, a, b, what, most):
    if what not in QUANTITIES or most < 1:
        raise ValueError(f"one_by_one does not know {what} with {most} rows")
    rows = pl.concat(
        quantity(facts, name, a, b, result.where, named=True).with_columns(series=pl.lit(name))
        for name in BESIDE.get(what, (what,))
    ).sort("since", "number", "try", nulls_last=True, maintain_order=True)
    result.no_effect = [name for name in result.where if name in NO_EFFECT.get(what, ())]
    result.total = len(rows)
    if missing := rows["value"].null_count():
        result.left_out.append([missing, "values that the log does not say"])
    rows = rows.drop_nulls("value")
    result.counted = len(rows)
    result.tables["main"] = in_order(rows, most)


@metric(
    "How long did tasks wait, run, and hold on for their result?",
    (
        "Every attempt that ended in the time range counts once in each phase that it reached.  Waits count when "
        "they end.  Recovery tasks are left out, unless the filter names a kind."
    ),
    ("attempts", "waits", "tasks"),
    {"main": {"phase": ("", "waiting, sent, execution, retrieval"), **summaries("s")}},
    filters=("kind", "category", "host", "result", "reason"),
    first=AS_IT_IS,
)
def phases(result, facts, a, b):
    if a > 0 or b < facts["run"]["duration_s"][0]:
        result.tables["main"], result.counted, left_out = phase_times(facts, a, b, result.where)
    else:
        result.tables["main"], result.counted, left_out = result.once(
            "phases", lambda: phase_times(facts, a, b, result.where)
        )
    result.total = result.counted
    result.left_out.extend(left_out)


def phase_times(facts, a, b, where):
    length = facts["run"]["duration_s"][0]
    rows = workflow_rows(inside(ends(facts, "dispatched", "finished", "kind"), a, b, length, "end"), where)
    waits = waiting_times(facts, a, b, length, where)
    parts = {
        "waiting": waits.select(value="seconds"),
        "sent": rows.select(value=pl.col("exec_start") - pl.col("dispatched")),
        "execution": rows.select(value="ran_s"),
        "retrieval": rows.select(value=pl.col("end") - pl.col("finished")),
    }
    table, left_out = (
        pl.concat([frame.select(summary("value")).with_columns(phase=pl.lit(name)) for name, frame in parts.items()]),
        [],
    )
    if lost := rows["exec_start"].null_count():
        again = len(rows.filter(pl.col("exec_start").is_null() & (pl.col("kind") == "recovery")))
        left_out.append(
            [
                lost,
                (
                    f"attempts{f', {again:,} of them of recovery tasks,' if again else ''} without a known time "
                    f"at the worker"
                ),
            ]
        )
    return table, len(rows), left_out


@metric(
    "Which kind of task takes the time, or has attempts without success?",
    (
        "Workflow tasks that ended in the time range, and attempts that ended in it.  Core time is the part inside "
        "of it.  Recovery tasks have their own columns."
    ),
    ("tasks", "attempts", "core_ledger", "cluster"),
    {
        "main": {
            "category": ("", "category"),
            "tasks": ("tasks", "ended in the time range"),
            "succeeded": ("tasks", "with success"),
            "attempts": ("attempts", "ended"),
            "failed_attempts": ("attempts", "failed"),
            "main_reason": ("", "most frequent reason in the log of a failure"),
            "main_reason_attempts": ("attempts", "failed for this reason"),
            "p50_s": ("s", "median time at the worker, attempts that succeeded"),
            "p99_s": ("s", "99th percentile of the same"),
            "useful_core_s": ("core s", "attempts that succeeded"),
            "lost_core_s": ("core s", "attempts without success"),
            "cancelled_core_s": ("core s", "attempts with no result taken"),
            "recovery_core_s": ("core s", "all attempts of recovery tasks, which are in no other column"),
            "recovery": ("tasks", "recovery tasks of this category that ended in the time range"),
        }
    },
    filters=("host",),
    first=AS_IT_IS,
)
def categories(result, facts, a, b):
    length = facts["run"]["duration_s"][0]
    tasks = inside(facts["tasks"].select("done", "category", "kind", "result").drop_nulls("done"), a, b, length, "done")
    own = pl.col("kind") == "workflow"
    by_task = tasks.group_by("category").agg(
        tasks=own.sum(), succeeded=(own & (pl.col("result") == "success")).sum(), recovery=(~own).sum()
    )
    ended = inside(ends(facts, "kind", "reason").filter(own), a, b, length, "end")
    ran = pl.col("ran_s").filter(pl.col("result") == "success")
    by_attempt = ended.group_by("category").agg(
        attempts=pl.len(),
        failed_attempts=(pl.col("result") == "failed").sum(),
        main_reason=pl.col("reason").drop_nulls().mode().sort().first(),
        main_reason_attempts=pl.col("reason").drop_nulls().unique_counts().max().cast(pl.Int64),
        p50_s=ran.quantile(0.5, "linear"),
        p99_s=ran.quantile(0.99, "linear"),
    )
    names = facts["attempts"].select("attempt", "category")
    held = result.once(
        "ledger by category",
        lambda: (
            ledger(result, facts)
            .select("start", "end", "cores", "use", "queued", "recovery", "attempt")
            .join(names, "attempt", maintain_order="left")
            .drop("attempt")
        ),
    )
    spent, spent_on = pl.col("core_s"), ("useful", "lost", "cancelled")
    cores = (
        core_rows(held, facts, a, b)
        .group_by("category")
        .agg(
            **{f"{use}_core_s": spent.filter(~pl.col("recovery") & (pl.col("use") == use)).sum() for use in spent_on},
            recovery_core_s=spent.filter("recovery").sum(),
        )
    )
    every = pl.concat([f.select("category") for f in (by_task, by_attempt, cores)]).unique()
    for frame in (by_task, by_attempt, cores):
        every = every.join(frame, "category", "left", nulls_equal=True)
    counts = ["tasks", "succeeded", "recovery", "attempts", "failed_attempts"]
    result.tables["main"] = every.with_columns(
        pl.col(counts).fill_null(0).cast(pl.Int64), pl.col("^.*_core_s$").fill_null(0.0)
    ).sort("tasks", "category", descending=[True, False])
    result.counted = result.total = int(result.tables["main"]["tasks"].sum())


@metric(
    "When did tasks end in the queue, while no worker had them?",
    "Tasks that ended in the time range without being sent, or without being sent again.",
    ("waits", "tasks"),
    {
        "main": {
            **BUCKET,
            "series": ("", "how the task ended, as failed or cancelled"),
            "count": ("tasks", "in this step"),
        },
        "totals": total_of("tasks"),
    },
    filters=("kind", "category"),
    first=(({}, {"kind": ["workflow"]}),),
)
def queue_ends(result, facts, a, b):
    bounds, result.bucket_s = edges(a, b)
    given_up = facts["waits"].filter(pl.col("ended") == "given up").select("task", "end")
    rows = inside(given_up, a, b, facts["run"]["duration_s"][0], "end").join(
        facts["tasks"].select("task", series="result"), "task"
    )
    result.tables["main"] = counts_over_time(rows, "end", bounds, ["failed", "cancelled"])
    totals(result)
    result.counted = result.total = len(rows)


@metric(
    "How often were tasks tried?",
    "Workflow tasks that ended in the time range, or had no end when the log ended, with all of their attempts.",
    ("tasks", "attempts"),
    {
        "main": {"attempts": ("attempts", "times a task was sent"), "tasks": ("tasks", "with this many attempts")},
        "most": {
            "task": ("id", "tasks.task"),
            "category": ("", "category"),
            "attempts": ("attempts", "times it was sent"),
            "failed": ("attempts", "of these, failed"),
            "result": ("", "how it ended"),
            "lost_s": ("s", "time in failed attempts"),
            "attempt": ("id", "attempts.attempt, its last one"),
        },
    },
    params={"most": (10, "rows of the list of tasks that were tried most")},
    filters=("category", "host", "reason"),
    first=AS_IT_IS,
)
def tries(result, facts, a, b, most):
    length = facts["run"]["duration_s"][0]
    tasks = (
        facts["tasks"]
        .select("task", "kind", "category", "attempts", "failed_attempts", "result", "lost_s", "done")
        .filter(pl.col("kind") == "workflow")
        .with_columns(pl.col("done").fill_null(length))
    )
    tasks = inside(tasks, a, b, length, "done")
    result.tables["main"] = tasks.group_by("attempts").agg(tasks=pl.len().cast(pl.Int64)).sort("attempts")
    first = tasks.filter(pl.col("attempts") > 1).sort("attempts", "task", descending=[True, False]).head(most)
    last = (
        facts["attempts"]
        .filter(pl.col("task").is_in(first["task"].implode()))
        .group_by("task")
        .agg(pl.col("attempt").max())
    )
    result.tables["most"] = first.join(last, "task", "left", maintain_order="left").select(
        "task", "category", "attempts", "result", "lost_s", "attempt", failed="failed_attempts"
    )
    result.counted = result.total = len(tasks)


@metric(
    "How much core time went into recovery tasks, which make lost files again?",
    (
        "Recovery tasks by their submission.  A wave ends when no recovery task is submitted for 60 s.  The "
        "time range picks the waves that begin in it."
    ),
    ("tasks", "attempts", "sessions", "core_ledger"),
    {
        "main": {
            "wave": ("", "number of the wave"),
            "start": ("s", "first submission"),
            "end": ("s", "end of the last of its tasks, or of the run"),
            "tasks": ("tasks", "submitted"),
            "done": ("tasks", "ended with success"),
            "attempts": ("attempts", "sent"),
            "failed": ("attempts", "of these, failed"),
            "core_s": ("core s", "held by its attempts"),
            "workers_lost": ("sessions", "connections that ended in the 60 s before the first submission"),
            "hosts": ("", "their machines, at most three"),
            "first_line": ("line", "line of the first submission"),
        },
        "whole": {
            "waves": ("waves", "that begin in the time range"),
            "tasks": ("tasks", "submitted"),
            "done": ("tasks", "ended with success"),
            "attempts": ("attempts", "sent"),
            "failed": ("attempts", "of these, failed"),
            "core_s": ("core s", "held by its attempts"),
            "share": ("fraction", "part of the core time of the whole run"),
        },
    },
    first=AS_IT_IS,
)
def recovery(result, facts, a, b):
    length = facts["run"]["duration_s"][0]
    tasks = facts["tasks"].filter(pl.col("kind") == "recovery").sort("created", "task")
    gap = (pl.col("created") - pl.col("created").shift(1)).fill_null(1e9) > 60
    tasks = tasks.with_columns(wave=gap.cum_sum().cast(pl.Int64))
    held = (
        facts["core_ledger"]
        .filter(pl.col("kind") == "recovery")
        .join(facts["attempts"].select("attempt", "task"), "attempt")
        .group_by("task")
        .agg(core_s=((pl.col("end") - pl.col("start")) * pl.col("cores")).sum())
    )
    waves = (
        tasks.join(held, "task", "left")
        .group_by("wave")
        .agg(
            start=pl.col("created").min(),
            end=pl.col("done").fill_null(length).max(),
            tasks=pl.len().cast(pl.Int64),
            done=(pl.col("result") == "success").sum().cast(pl.Int64),
            attempts=pl.col("attempts").sum(),
            failed=pl.col("failed_attempts").sum(),
            core_s=pl.col("core_s").sum(),
            first_line=pl.col("created_line").min(),
        )
        .sort("wave")
    )
    waves = inside(waves, a, b, length, "start")
    gone = facts["sessions"].filter(pl.col("left").is_not_null()).select("left", "host").sort("left")
    lost, hosts = [], []
    for start in waves["start"]:
        near = gone.filter(pl.col("left").is_between(start - 60, start + 0.02))
        lost.append(len(near))
        hosts.append(
            ", ".join(
                near.group_by("host").len().sort("len", "host", descending=[True, False])["host"].head(3).to_list()
            )
            or None
        )
    result.tables["main"] = waves.with_columns(
        workers_lost=pl.Series(lost, dtype=pl.Int64), hosts=pl.Series(hosts, dtype=pl.String)
    )
    everything = ((facts["core_ledger"]["end"] - facts["core_ledger"]["start"]) * facts["core_ledger"]["cores"]).sum()
    result.tables["whole"] = waves.select(
        waves=pl.len().cast(pl.Int64), *(pl.col(c).sum() for c in ("tasks", "done", "attempts", "failed", "core_s"))
    ).with_columns(share=pl.col("core_s") / everything if everything else pl.lit(None, pl.Float64))
    result.counted, result.total = int(waves["tasks"].sum()), len(tasks)


@metric(
    "Did libraries start, and were they used?",
    (
        "Library instances by the moment they were sent, calls by their dispatch.  The use of the slots is "
        "the part inside the time range."
    ),
    ("libraries", "tasks", "attempts"),
    {
        "main": {
            "name": ("", "library"),
            "sent": ("instances", "sent"),
            "started": (
                "instances",
                "whose process started at the worker.  The log does not say when a library was ready for calls",
            ),
            "failed": ("instances", "ended without a start"),
            "start_p50_s": ("s", "median time from sent to started"),
            "start_max_s": ("s", "longest"),
            "calls": ("calls", "function calls sent"),
            "slot_use": ("fraction", "part of the slot time of started instances with a call in it"),
            "slots": ("slots", "calls that one instance runs at the same time"),
            "cores": ("cores", "cores of one instance"),
        }
    },
    filters=("host",),
    first=AS_IT_IS,
)
def libraries(result, facts, a, b):
    length = facts["run"]["duration_s"][0]
    every = facts["libraries"].filter(pl.col("sent").is_not_null())
    rows = inside(every, a, b, length, "sent")
    ready = pl.col("started") - pl.col("sent")
    sent = rows.group_by("name").agg(
        sent=pl.len(),
        started=pl.col("started").count(),
        failed=(pl.col("started").is_null() & pl.col("ended").is_not_null()).sum(),
        start_p50_s=ready.median(),
        start_max_s=ready.max(),
    )
    span = pl.col("end") - pl.col("start")
    up = (
        clip(
            every.filter(pl.col("started").is_not_null()).with_columns(
                start="started", end=pl.coalesce("ended", pl.lit(length))
            ),
            a,
            b,
        )
        .group_by("name")
        .agg(slot_s=(span * pl.col("slots")).sum())
    )
    calls = result.once(
        "calls",
        lambda: (
            facts["attempts"]
            .select("task", "dispatched", "exec_start", "finished", "end", "slots")
            .join(facts["tasks"].select("task", name="library").drop_nulls("name"), "task", maintain_order="left")
        ),
    )
    begun = inside(calls, a, b, length, "dispatched").group_by("name").agg(calls=pl.len())
    ran = calls.filter(pl.col("exec_start").is_not_null()).with_columns(
        start="dispatched", end=pl.coalesce("finished", "end", pl.lit(length))
    )
    busy = clip(ran, a, b).group_by("name").agg(busy=(span * pl.col("slots").fill_null(1).clip(1)).sum())
    table = every.group_by("name").agg(pl.col("slots", "cores").max())
    for frame in (sent, begun, up, busy):
        table = table.join(frame, "name", "left")
    table = table.with_columns(
        pl.col("sent", "started", "failed", "calls").fill_null(0).cast(pl.Int64),
        pl.col("slot_s", "busy").fill_null(0.0),
    )
    result.tables["main"] = (
        table.filter((pl.col("sent") > 0) | (pl.col("calls") > 0) | (pl.col("slot_s") > 0))
        .with_columns(
            slot_use=pl.when(pl.col("slot_s") > 0).then((pl.col("busy") / pl.col("slot_s")).clip(0, 1).round(12))
        )
        .drop("slot_s", "busy")
        .sort("sent", "name", descending=[True, False])
    )
    result.counted = result.total = len(rows)


@metric(
    "Which kinds of tasks feed which?",
    (
        "Files that a task of one category made and a task of another read, over the whole run.  The time range has "
        "no effect."
    ),
    ("tasks", "files", "task_files"),
    {
        "nodes": {
            "category": ("", "category"),
            "tasks": ("tasks", "workflow tasks"),
            "failed_attempts": ("attempts", "failed"),
        },
        "edges": {
            "source": ("", "category that made the files"),
            "target": ("", "category that read them"),
            "files": ("files", "different files"),
            "bytes": ("bytes", "their size"),
            "reads": ("reads", "pairs of a file and a task that reads it"),
        },
    },
    first=AS_IT_IS,
)
def dependencies(result, facts, a, b):
    def make():
        tasks = (
            facts["tasks"]
            .select("task", "kind", "category", "failed_attempts")
            .filter(pl.col("kind") == "workflow")
            .with_columns(pl.col("category").fill_null("never sent"))
        )
        nodes = (
            tasks.group_by("category")
            .agg(tasks=pl.len().cast(pl.Int64), failed_attempts=pl.col("failed_attempts").sum())
            .sort("category")
        )
        files, inputs = (
            facts["files"],
            facts["task_files"].select("file", "task", "direction").filter(pl.col("direction") == "input"),
        )
        names = nodes["category"].to_list()
        place, category = (
            place_of(tasks["task"].to_numpy()),
            tasks["category"].cast(pl.Enum(names)).to_physical().to_numpy().astype(np.int64),
        )
        # The category that made each file, or -1, and each pair of a file and a task that reads it once
        maker = find(place, numbers(files["producer"]))
        maker = np.append(np.where(maker >= 0, np.append(category, -1)[maker], -1), -1)
        row, reader = (
            find(place_of(files["file"].to_numpy()), inputs["file"].to_numpy()),
            find(place, inputs["task"].to_numpy()),
        )
        known = (maker[row] >= 0) & (reader >= 0)
        reads = distinct(row[known] * max(len(tasks), 1) + reader[known])
        row, reader = reads // max(len(tasks), 1), reads % max(len(tasks), 1)
        pair = maker[row] * max(len(names), 1) + category[reader]
        # The same for each file and category
        once = distinct(row * max(len(names), 1) + category[reader])
        file = once // max(len(names), 1)
        by_file = maker[file] * max(len(names), 1) + once % max(len(names), 1)
        size, every = files["bytes"].fill_null(0).to_numpy()[file], len(names) ** 2
        count = np.bincount(pair, minlength=every)
        some = np.flatnonzero(count)
        edges = pl.DataFrame(
            {
                "source": pl.Series([names[n // len(names)] for n in some], dtype=pl.String),
                "target": pl.Series([names[n % len(names)] for n in some], dtype=pl.String),
                "reads": count[some],
                "files": np.bincount(by_file, minlength=every)[some],
                "bytes": np.rint(np.bincount(by_file, size, every)).astype(np.int64)[some],
            }
        ).sort("reads", "source", "target", descending=[True, False, False])
        return nodes, edges, int(np.count_nonzero(np.bincount(reader))), len(tasks)

    result.tables["nodes"], result.tables["edges"], result.counted, result.total = result.once("dependencies", make)


@metric(
    "What can a page be limited to?",
    "Every value of each filter, with the attempts that were at a worker at some moment of the time range.",
    ("attempts", "sessions"),
    {
        "main": {
            "filter": ("", "name of the filter"),
            "value": ("", "value for the filter"),
            "attempts": ("attempts", "with this value"),
            "machine": ("", "for a worker, its machine"),
        }
    },
)
def choices(result, facts, a, b):
    length = facts["run"]["duration_s"][0]
    rows = (
        facts["attempts"]
        .filter((pl.col("dispatched") <= b) & (pl.col("end").fill_null(length) >= a))
        .join(facts["sessions"].select("session", "worker", "host"), "session", "left")
    )
    out = []
    for name in ("kind", "result", "reason", "category", "host", "worker"):
        by = ["worker", "host"] if name == "worker" else [name]
        found = (
            rows.filter(pl.col(name).is_not_null())
            .group_by(by)
            .agg(attempts=pl.len().cast(pl.Int64))
            .sort("attempts", name, descending=[True, False])
        )
        out.append(
            found.select(
                filter=pl.lit(name),
                value=pl.col(name).cast(pl.String),
                attempts="attempts",
                machine=pl.col("host") if name == "worker" else pl.lit(None, pl.String),
            )
        )
    result.tables["main"] = pl.concat(out)
    result.counted = result.total = len(rows)
