"""What is said about a whole run, its critical path and the numbers that two runs are compared by."""

import math

import polars as pl

from ..cache import make_once
from ..formatting import ENDS, called, count, listed
from .core import AS_IT_IS, Result, metric
from .data import TRANSFER_FAILED
from .load import USE
from .tasks import phases

WHOLE = "This is about the whole run, and the time range has no effect."


@metric(
    "Which steps lead to the last task of the run?",
    ("The critical path, from the last task back to the start.  Each step began when the one before it was over."),
    ("critical_path", "outlook", "tasks", "attempts", "sessions", "waits", "task_files", "files", "replicas"),
    {
        "main": {
            "step": ("", "number of the step"),
            "what": ("", "critical_path.what"),
            "state": ("", "for a wait, waits.state"),
            "start": ("s", "start of the step"),
            "end": ("s", "end of the step"),
            "seconds": ("s", "length"),
            "task": ("id", "tasks.task"),
            "attempt": ("id", "attempts.attempt"),
            "try": ("", "number of the try"),
            "category": ("", "category"),
            "worker": ("id", "workers.worker"),
            "host": ("", "machine"),
            "line": ("line", "line of the log, of the end for an attempt that failed, else of the dispatch"),
        },
        "parts": {
            "what": ("", "as in main"),
            "steps": ("", "how many"),
            "seconds": ("s", "all of them together, the part inside the time range"),
            "share": ("fraction", "part of the time range"),
        },
        "tasks": {
            "task": ("id", "tasks.task"),
            "category": ("", "category"),
            "seconds": ("s", "time in its steps, waits too"),
            "failed": ("", "attempts of it in the chain that failed"),
            "lost_s": ("s", "time in these"),
            "how": ("", "how these failed with their numbers, as a part of a sentence, null when none did"),
            "others": ("", "failed attempts of it that are not in the chain"),
            "ran_s": ("s", "time in which it ran and succeeded"),
            "waited_s": ("s", "time in the queue"),
            "attempts": ("", "times it was sent in the whole run"),
        },
        "whole": {
            "length": ("s", "how long the run took"),
            "unfinished": ("", "tasks of the workflow without an end in the log"),
        },
    },
    first=AS_IT_IS,
)
def last_steps(result, facts, a, b):
    path = facts["critical_path"]
    result.tables["main"], result.tables["tasks"], result.tables["whole"] = result.once(
        "last steps", lambda: chain(facts)
    )
    inside = path.with_columns(
        seconds=(pl.min_horizontal("end", pl.lit(b)) - pl.max_horizontal("start", pl.lit(a))).clip(0)
    )
    parts = (
        inside.filter(pl.col("seconds") > 0)
        .group_by("what")
        .agg(steps=pl.len().cast(pl.Int64), seconds=pl.col("seconds").sum())
    )
    result.tables["parts"] = parts.with_columns(
        share=pl.col("seconds") / (b - a) if b > a else pl.lit(None, pl.Float64)
    ).sort("seconds", "what", descending=[True, False])
    result.counted = result.total = len(path)


# How attempts failed, as in 7 on lost connections.  What is not here has the words of all pages
LOST_WORDS = {
    "lost": "on a lost connection",
    "send failed": "on a lost connection",
    "kicked": "on a connection that the manager closed after failed transfers",
    "released": "still running when the manager told the worker to disconnect",
    "no heartbeat": "on a worker without a sign of life",
}
REASON_WORDS = {
    "worker lost its state": "on a worker that lost its state",
    "forsaken": "forsaken by the worker",
    "send failed": "that could not be sent",
    "unknown": "without a reason in the log",
}


def how_failed(attempts):
    """The ways in which some attempts failed, with their numbers, as a part of a sentence."""
    how = attempts.with_columns(
        how=pl.struct("reason", "detail").map_elements(
            lambda a: (
                LOST_WORDS.get(a["detail"], "with the worker disconnected")
                if a["reason"] == "worker lost"
                else REASON_WORDS.get(a["reason"], f"with {called('attempts_ended', a['reason'])}")
            ),
            pl.String,
        )
    )
    counted = how.group_by("how").len().sort("len", "how", descending=[True, False]).rows()
    if len(counted) == 1:
        ((words, n),) = counted
        return f"all {words}" if n > 1 else words
    return listed([f"{count(n)} {words}" for words, n in counted], len(counted))


def chain(facts):
    """The steps with their lines, the tasks of them, and the length of the run, which are the same for every window."""
    path = facts["critical_path"].with_columns(seconds=pl.col("end") - pl.col("start"))
    more = (
        facts["attempts"]
        .filter(pl.col("attempt").is_in(path["attempt"].drop_nulls().implode()))
        .select("attempt", "try", "category", "dispatched_line", "end_line", "reason_line")
    )
    rows = (
        path.join(more, "attempt", "left", maintain_order="left")
        .join(facts["sessions"].select("session", "worker", "host"), "session", "left", maintain_order="left")
        .with_columns(
            line=pl.when(pl.col("what") == "lost")
            .then(pl.coalesce("reason_line", "end_line"))
            .otherwise("dispatched_line")
        )
    )
    of = lambda what: pl.col("seconds").filter(pl.col("what") == what).sum()
    by = (
        rows.filter(pl.col("task").is_not_null())
        .group_by("task")
        .agg(
            pl.col("category").drop_nulls().first(),
            pl.col("seconds").sum(),
            failed=(pl.col("what") == "lost").sum().cast(pl.Int64),
            lost_s=of("lost"),
            ran_s=of("running"),
            waited_s=of("waiting"),
        )
    )
    of_task = {
        task: how_failed(mine)
        for (task,), mine in facts["attempts"]
        .filter(pl.col("attempt").is_in(path.filter(pl.col("what") == "lost")["attempt"].implode()))
        .group_by("task")
    }
    by = by.with_columns(how=pl.col("task").replace_strict(of_task, default=None, return_dtype=pl.String))
    by = (
        by.join(facts["tasks"].select("task", "attempts", "failed_attempts"), "task", "left")
        .with_columns(others=pl.col("failed_attempts") - pl.col("failed"))
        .drop("failed_attempts")
        .sort("seconds", "task", descending=[True, False])
    )
    rest = facts["tasks"].filter((pl.col("kind") == "workflow") & pl.col("done").is_null()).height
    whole = pl.DataFrame(
        {"length": [facts["run"]["duration_s"][0]], "unfinished": [rest]},
        schema={"length": pl.Float64, "unfinished": pl.Int64},
    )
    return (
        rows.drop("session", "dispatched_line", "end_line", "reason_line").with_columns(pl.col("step").cast(pl.Int64)),
        by,
        whole,
    )


FEWEST_FOR_A_TAIL = 20  # tasks, for a last tenth that is more than one or two of them
# name -> (group, unit, meaning).  A number with the unit share is part / whole, so runs of any size can be compared by
# it
NUMBERS = {
    "length": ("size", "s", "from the start of the manager to its last line"),
    "tasks": ("size", "count", "tasks of the workflow, without recovery"),
    "attempts": ("size", "count", "times a task of the workflow was sent"),
    "workers": ("size", "count", "worker processes, each counted once"),
    "connections": ("size", "count", "connections of workers"),
    "machines": ("size", "count", "machines with a worker"),
    "addresses": (
        "size",
        "count",
        "different addresses of these machines, fewer than the machines when several names belong to one of them",
    ),
    "mean cores": ("size", "cores", "connected cores, as the mean over the run"),
    "core time": ("size", "core s", "core seconds of all connected cores"),
    "data to workers": ("size", "bytes", "bytes that were moved to workers by transfers that worked"),
    "tasks for each second": ("size", "per s", "tasks that succeeded, divided by the length of the run"),
    "data for each task": ("data", "bytes", "bytes moved to workers by transfers that worked, divided by all tasks"),
    "time without workers": ("workers", "share", "time with no worker connected, of the whole run"),
    "useful": (
        "cores",
        "share",
        "core time in attempts that succeeded, from their dispatch on, recovery included, of all core time",
    ),
    "lost": ("cores", "share", "core time in failed attempts, recovery included, of all core time"),
    "cancelled": ("cores", "share", "core time in attempts whose result was not retrieved, of all core time"),
    "waiting": ("cores", "share", "core time of finished attempts that waited for the manager, of all core time"),
    "idle": ("cores", "share", "core time without an attempt, of all core time"),
    "unfinished": ("cores", "share", "core time in attempts without an end, of all core time"),
    "idle cores asked for": (
        "cores",
        "share",
        "idle core time that the tasks waiting at the same moment asked for, of all idle core time",
    ),
    "recovery": ("cores", "share", "core time of recovery tasks, of all core time"),
    "succeeded": ("tasks", "share", "tasks that succeeded, of all tasks"),
    "failed tasks": ("tasks", "share", "tasks that failed, of all tasks"),
    "tasks whose result was not retrieved": (
        "tasks",
        "share",
        "tasks whose result the manager never took, of all tasks",
    ),
    "tasks without an end": ("tasks", "share", "tasks that have no end in the log, of all tasks"),
    "failed attempts": ("tasks", "share", "failed attempts, of all attempts"),
    "attempts for each task": ("tasks", "number", "attempts divided by the tasks that were sent"),
    "worker lost": ("tasks", "share", "attempts whose worker had disconnected before they ended, of all attempts"),
    "forsaken": ("tasks", "share", "attempts that the worker gave back without a result, of all attempts"),
    "other failures": ("tasks", "share", "failed attempts for any other reason, of all attempts"),
    "lost connections": ("workers", "share", "connections that were lost, of all that ended"),
    "closed connections": ("workers", "share", "connections that the manager closed by a rule, of all that ended"),
    "stopped workers": (
        "workers",
        "share",
        "connections whose worker stopped at a limit or a signal, of all that ended",
    ),
    "unused connections": ("workers", "share", "connections that never got a task or a library, of all connections"),
    "connections for each worker": ("workers", "number", "connections divided by workers"),
    "running time": ("times", "s", "median time that an attempt of the workflow ran"),
    "longest running times": ("times", "s", "time within which 99% of the attempts of the workflow ran"),
    "time in the queue": ("times", "s", "median wait of workflow tasks in the queue"),
    "time to begin": (
        "times",
        "s",
        "median time from the dispatch of an attempt of the workflow to its begin at the worker",
    ),
    "time to fetch": (
        "times",
        "s",
        "median time from the end of an attempt of the workflow to its result at the manager",
    ),
    "failed peer transfers": (
        "data",
        "share",
        "transfers between workers that failed or whose worker left, of all that ended",
    ),
    "data from other workers": ("data", "share", "bytes that came from other workers, of all bytes moved to workers"),
    "inputs already there": ("data", "share", "inputs of attempts that needed no new transfer, of all inputs"),
    "last tenth": (
        "end",
        "share",
        "time from when 90% of the tasks had ended until all had, of the time until all had, for 20 tasks or more",
    ),
    "end in lost attempts": (
        "end",
        "share",
        "time of the failed attempts in the critical path, of the whole run",
    ),
}


@metric(
    "What are the main numbers of the run?",
    (
        f"Numbers of the size of the run, and shares and typical times that do not depend on its size.  "
        f"{WHOLE}  Attempts are those of the workflow, and recovery has its own numbers."
    ),
    (
        "sessions",
        "workers",
        "tasks",
        "attempts",
        "waits",
        "transfers",
        "task_files",
        "core_ledger",
        "cluster",
        "critical_path",
        "outlook",
    ),
    {
        "main": {
            "name": ("", ", ".join(f"{name} for {about}" for name, (_, _, about) in NUMBERS.items())),
            "group": ("", "size, cores, tasks, workers, times, data, end"),
            "unit": ("", "count, s, cores, core s, bytes, number, share"),
            "value": ("", "the number, null when the log does not say it or when there is nothing to divide by"),
            "part": ("", "for a share, what is counted"),
            "whole": ("", "for a share, what it is a part of"),
            "about": ("", "what it means"),
        }
    },
    first=AS_IT_IS,
)
def numbers(result, facts, a, b):
    result.tables["main"] = result.once(
        "main numbers",
        lambda: number_rows(facts, result.once("numbers without the end", lambda: counted(facts, result.once))),
    )
    result.counted = result.total = len(result.tables["main"])


def counted(facts, once):
    """Run Statistics but the one that needs the critical path, which is made last.

    Each is one number, or a part and the whole that it is a part of.
    """
    tasks = facts["tasks"].filter(pl.col("kind") == "workflow").select("result", "attempts", "done")
    attempts = facts["attempts"].filter(pl.col("kind") == "workflow").select("result", "reason")
    length = facts["run"]["duration_s"][0]
    return {
        "length": length,
        "tasks": len(tasks),
        "attempts": len(attempts),
        "tasks for each second": how_many(tasks, pl.col("result") == "success") / length if length else None,
        **numbers_of_cores(facts),
        **numbers_of_ends(tasks, attempts),
        **numbers_of_connections(facts),
        **numbers_of_phases(facts, once),
        **(moved := numbers_of_transfers(facts)),
        "data for each task": moved["data to workers"] / len(tasks) if len(tasks) else None,
        **numbers_of_the_end(tasks),
    }


def how_many(frame, rule):
    return frame.select(rule.sum()).item() or 0


def numbers_of_cores(facts):
    core_s = (pl.col("end") - pl.col("start")) * pl.col("cores")
    ledger = facts["core_ledger"].select(USE, "kind", "queued_core_s", core_s=core_s)
    total, length = ledger["core_s"].sum(), facts["run"]["duration_s"][0]
    of_use = {
        use: ledger.filter(pl.col("use") == use)["core_s"].sum()
        for use in ("useful", "lost", "cancelled", "waiting", "idle", "unfinished")
    }
    return {
        "mean cores": total / length if length else None,
        "core time": total,
        **{use: (part, total) for use, part in of_use.items()},
        "idle cores asked for": (ledger["queued_core_s"].sum(), of_use["idle"]),
        "recovery": (ledger.filter(pl.col("kind") == "recovery")["core_s"].sum(), total),
    }


def numbers_of_ends(tasks, attempts):
    sent, failed = how_many(tasks, pl.col("attempts") > 0), attempts.filter(pl.col("result") == "failed")
    main = {name: how_many(failed, pl.col("reason") == name) for name in ("worker lost", "forsaken")}
    return {
        "succeeded": (how_many(tasks, pl.col("result") == "success"), len(tasks)),
        "failed tasks": (how_many(tasks, pl.col("result") == "failed"), len(tasks)),
        "tasks whose result was not retrieved": (how_many(tasks, pl.col("result") == "cancelled"), len(tasks)),
        "tasks without an end": (how_many(tasks, pl.col("done").is_null()), len(tasks)),
        "failed attempts": (len(failed), len(attempts)),
        "attempts for each task": len(attempts) / sent if sent else None,
        **{name: (number, len(attempts)) for name, number in main.items()},
        "other failures": (len(failed) - sum(main.values()), len(attempts)),
    }


def numbers_of_connections(facts):
    sessions, workers = facts["sessions"], len(facts["workers"])
    left = sessions.filter(pl.col("left").is_not_null())
    ended = lambda way: (how_many(left, pl.col("left_reason").is_in(ENDS[way])), len(left))
    unused = (pl.col("attempts") == 0) & (pl.col("libraries") == 0)
    return {
        "workers": workers,
        "time without workers": (
            without_workers(sessions, facts["run"]["duration_s"][0]),
            facts["run"]["duration_s"][0],
        ),
        "connections": len(sessions),
        "machines": sessions["host"].n_unique(),
        "addresses": sessions["address"].str.replace(r":\d+$", "").n_unique(),
        "lost connections": ended("lost"),
        "closed connections": ended("closed"),
        "stopped workers": ended("stopped"),
        "unused connections": (how_many(sessions, unused), len(sessions)),
        "connections for each worker": len(sessions) / workers if workers else None,
    }


def without_workers(sessions, length):
    """The seconds of a run in which no worker was connected."""
    spans = sessions.select(start=pl.col("connected").clip(0, length), end=pl.col("end").clip(0, length)).sort("start")
    before = pl.col("end").cum_max().shift(1).fill_null(0.0)  # until when one of the connections before was open
    gaps = spans.select((pl.col("start") - before).clip(0).sum()).item()
    return gaps + length - (spans["end"].max() or 0.0)


def numbers_of_phases(facts, once):
    length = facts["run"]["duration_s"][0]
    spent = Result("phases", (0.0, length), {}, {}, {}, once=once)
    phases(spent, facts, 0.0, length)
    phase = {row["phase"]: row for row in spent.tables["main"].iter_rows(named=True)}
    return {
        "running time": phase["execution"]["p50"],
        "longest running times": phase["execution"]["p99"],
        "time in the queue": phase["waiting"]["p50"],
        "time to begin": phase["sent"]["p50"],
        "time to fetch": phase["retrieval"]["p50"],
    }


def numbers_of_transfers(facts):
    transfers = facts["transfers"].select("route", "result", "ended", "bytes")
    from_peers = pl.col("route") == "worker to worker"
    peers = transfers.filter(from_peers & pl.col("ended").is_not_null())
    moved = transfers.filter((pl.col("result") == "ok") & (pl.col("route") != "worker to manager"))
    to_workers = moved["bytes"].sum()
    inputs = facts["task_files"].select("direction", "source").filter(pl.col("direction") == "input")
    return {
        "data to workers": to_workers,
        "failed peer transfers": (how_many(peers, TRANSFER_FAILED), len(peers)),
        "data from other workers": (moved.filter(from_peers)["bytes"].sum(), to_workers),
        "inputs already there": (how_many(inputs, pl.col("source") == "cached"), len(inputs)),
    }


def numbers_of_the_end(tasks):
    """The time that the last tenth of the tasks took, when all had ended and there were enough of them for the rule."""
    done = tasks["done"].drop_nulls().sort()
    last_tenth = None
    if len(done) >= FEWEST_FOR_A_TAIL and len(done) == len(tasks):
        last_tenth = done[-1] - done[max(0, math.ceil(0.9 * len(done)) - 1)], done[-1]
    return {"last tenth": last_tenth, "end in lost attempts": len(done) > 0}


def prepare_numbers(facts):
    """Makes what the numbers need before the critical path is there."""
    once = lambda key, make: make_once(facts, (key, "{}"), make)
    once("numbers without the end", lambda: counted(facts, once))


def number_rows(facts, of):
    lost = (
        facts["critical_path"].filter(pl.col("what") == "lost").select((pl.col("end") - pl.col("start")).sum()).item()
    )
    of = of | {"end in lost attempts": (lost, facts["run"]["duration_s"][0]) if of["end in lost attempts"] else None}
    rows = []
    for name, (group, unit, about) in NUMBERS.items():
        value = of[name]
        part, whole = value if isinstance(value, tuple) else (None, None)
        rows.append(
            {
                "name": name,
                "group": group,
                "unit": unit,
                "value": (part / whole if whole else None)
                if unit == "share" and value
                else None
                if unit == "share"
                else value,
                "part": part,
                "whole": whole,
                "about": about,
            }
        )
    return pl.DataFrame(
        rows,
        schema={
            "name": pl.String,
            "group": pl.String,
            "unit": pl.String,
            "value": pl.Float64,
            "part": pl.Float64,
            "whole": pl.Float64,
            "about": pl.String,
        },
        strict=False,
    )
