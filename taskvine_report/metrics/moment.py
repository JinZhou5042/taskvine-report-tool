"""The cluster at one moment, and what happened in the seconds around it."""

import polars as pl

from ..formatting import ENDS
from .core import metric
from .data import cause

# What can happen, and whether it hurts the run.  The order is the one of the list
EVENTS = {
    "attempt failed": True,
    "task failed in the queue": True,
    "worker left": None,
    "transfer failed": True,
    "library failed": True,
    "recovery task submitted": True,
    "message": False,
    "worker joined": False,
    "attempt sent": False,
    "attempt succeeded": False,
    "attempt cancelled": False,
    "task ended in the queue": False,
    "task submitted": False,
}

USE = (
    pl.when(pl.col("state").is_in(["idle", "other"]))
    .then("state")
    .when(pl.col("state") == "retrieving")
    .then(pl.lit("waiting"))
    .when(pl.col("result").is_in(["cancelled", "unfinished"]))
    .then(pl.col("result").cast(pl.String))
    .when(pl.col("result") != "success")
    .then(pl.lit("failed"))
    .when(pl.col("state") == "sent")
    .then(pl.lit("waiting"))
    .when(pl.col("kind") == "recovery")
    .then(pl.lit("recovery"))
    .otherwise(pl.lit("success"))
)
USES = ("success", "recovery", "failed", "cancelled", "unfinished", "waiting", "other", "idle")


@metric(
    "What is the state of the cluster at one moment, and what happened around it?",
    (
        "Everything that is connected, runs, waits, or moves at the moment, and everything that happened at "
        "most this many seconds before or after it.  The time range has no effect."
    ),
    ("sessions", "tasks", "attempts", "waits", "core_ledger", "transfers", "files", "libraries", "notices"),
    {
        "now": {
            "what": (
                "",
                "workers, machines, connected cores, workers with all cores in use, some cores in use, no core in use, "
                "attempts sent, running, retrieving, tasks waiting, transfers",
            ),
            "value": ("", "how many at the moment, null when the log does not say it"),
        },
        "cores": {
            "use": (
                "",
                (
                    "success, recovery, failed, cancelled, unfinished, waiting, idle as in core_states, and other for "
                    "the attempts that a filter leaves out"
                ),
            ),
            "cores": ("cores", "at the moment"),
            "share": ("fraction", "part of the connected cores"),
        },
        "states": {
            "state": ("", "waits.state, the longest state of the whole wait and not of this moment alone"),
            "tasks": ("tasks", "that wait at the moment"),
            "recovery": ("tasks", "of these, recovery tasks"),
            "since": ("s", "start of the longest of these waits"),
        },
        "moving": {
            "route": ("", "manager to worker, worker to worker, url to worker, worker to manager"),
            "purpose": ("", "needed, extra copy, result, stdout, checkpoint"),
            "transfers": ("transfers", "under way"),
            "bytes": ("bytes", "all together, null when no size is known"),
        },
        "around": {
            "what": (
                "",
                (
                    "attempt failed, task failed in the queue, worker left, transfer failed, library failed, "
                    "recovery task submitted, message, worker joined, attempt sent, attempt succeeded, attempt "
                    "cancelled, task ended in the queue for one with no result taken, task submitted, and only as "
                    "numbers attempt finished, transfer asked for, transfer worked, transfer without an answer, "
                    "library sent, library started, library ended, file deleted"
                ),
            ),
            "text": ("", "the reason, for a transfer its route, null when there is none to tell"),
            "hurts": ("", "an end without success, a failed transfer or a connection that ended"),
            "count": ("", "in the seconds around the moment"),
        },
        "events": {
            "time": ("s", "when it happened"),
            "what": ("", "as in around, without the kinds that are only numbers there"),
            "text": ("", "as in around, for a message the message"),
            "hurts": ("", "as in around"),
            "task": ("id", "tasks.task"),
            "attempt": ("id", "attempts.attempt"),
            "worker": ("id", "workers.worker"),
            "host": ("", "machine"),
            "file": ("id", "files.file"),
            "line": ("line", "line of the log"),
        },
        "workers": {
            "session": ("id", "sessions.session"),
            "worker": ("id", "workers.worker"),
            "host": ("", "machine"),
            "cores": ("cores", "connected"),
            "busy": ("cores", "held by attempts"),
            "waiting": ("cores", "of these, held by finished attempts that are not fetched"),
            "library": ("cores", "idle inside a started library"),
            "connected": ("s", "start of the connection"),
        },
        "running": {
            "session": ("id", "sessions.session"),
            "worker": ("id", "workers.worker"),
            "host": ("", "machine"),
            "attempt": ("id", "attempts.attempt"),
            "task": ("id", "tasks.task"),
            "try": ("", "number of the try"),
            "category": ("", "category"),
            "kind": ("", "workflow or recovery"),
            "state": ("", "sent, running, retrieving"),
            "since": ("s", "when it was sent"),
            "cores": ("cores", "held"),
            "result": ("", "how it will end"),
        },
        "queued": {
            "task": ("id", "tasks.task"),
            "kind": ("", "workflow or recovery"),
            "category": ("", "category"),
            "since": ("s", "start of the wait"),
            "state": ("", "waits.state of this wait"),
            "try": ("", "number of the coming try"),
        },
        "transfers": {
            "transfer": ("id", "transfers.transfer"),
            "file": ("id", "files.file"),
            "name": ("", "name of the file"),
            "route": ("", "as in moving"),
            "source": ("id", "workers.worker that sends"),
            "dest": ("id", "workers.worker that receives"),
            "since": ("s", "when it was asked for"),
            "bytes": ("bytes", "size"),
            "line": ("line", "line of the request"),
        },
    },
    params={
        "at": (0.0, "the moment in seconds"),
        "around": (10.0, "seconds before and after it whose events are listed"),
        "most": (
            0,
            "rows of each list, the ones that last longest or are nearest to the moment, and 0 for all of them",
        ),
    },
    filters=("kind", "category", "host"),
)
def moment(result, facts, a, b, at, around, most):
    at = min(max(at, 0.0), facts["run"]["duration_s"][0])
    short = lambda frame: frame.head(most) if most else frame
    names = facts.every_session().select("session", "worker", "host")

    ledger = rows_at_moment(facts, "core_ledger", "start", "end", at).with_columns(use=USE)
    workers = workers_now(facts, ledger, at)
    running = attempts_now(facts, names, at)
    queued = rows_at_moment(facts, "waits", "start", "end", at)
    transfers = transfers_now(facts, at)
    near = rows_near(facts, at - around, at + around)
    events = happened(near, facts, names, at - around, at + around)

    result.tables["queued"] = with_category(short(queued.sort("start", "task")), facts)
    result.tables["moving"] = kinds_of_transfers(transfers)
    result.tables["transfers"] = with_names(short(transfers), facts, names)
    result.tables["cores"] = uses_of_cores(ledger)
    result.tables["now"] = counts_now(workers, ledger, running, queued, transfers)
    result.tables["around"] = pl.concat([kinds_of_events(events), only_counted(near, at - around, at + around)])
    result.tables["events"] = nearest_events(events, at, short)
    result.tables["states"] = states_of_waits(queued)
    result.tables["workers"] = short(workers.sort("busy", "session", descending=[True, False])) if most else workers
    result.tables["running"] = short(running.sort(*(("since", "attempt") if most else ("session", "attempt"))))
    result.counted = result.total = len(running)
    if most and (rest := len(events) - min(len(events), most)):
        result.left_out.append([rest, "events around the moment, which are only counted"])


# -------------------------------------------------------------------------------------- what is there at the moment


def rows_at_moment(facts, table, start, end, at):
    """The rows of a table that have begun at the moment and have not ended.

    The last moment of a run still shows what was there.
    """
    goes_on = pl.col(end) >= at if at >= facts["run"]["duration_s"][0] else pl.col(end) > at
    return facts[table].filter((pl.col(start) <= at) & (pl.col(end).is_null() | goes_on))


def workers_now(facts, ledger, at):
    """The connected workers with their cores."""
    cores = ledger.group_by("session").agg(
        busy=pl.col("cores").filter(pl.col("state") != "idle").sum(),
        waiting=pl.col("cores").filter(pl.col("state") == "retrieving").sum(),
        library=pl.col("library_cores").sum(),
        cores=pl.col("cores").sum(),
    )
    return (
        rows_at_moment(facts, "sessions", "connected", "end", at)
        .select("session", "worker", "host", "connected")
        .join(cores, "session", "left")
        .with_columns(pl.col("busy", "waiting", "library", "cores").fill_null(0.0))
        .sort("host", "session")
    )


def attempts_now(facts, names, at):
    """The attempts that are at a worker, each with its state at the moment."""
    state = (
        pl.when(pl.col("finished") <= at)
        .then(pl.lit("retrieving"))
        .when(pl.col("exec_start") > at)
        .then(pl.lit("sent"))
        .otherwise(pl.lit("running"))
    )
    attempts = rows_at_moment(facts, "attempts", "dispatched", "end", at).join(names, "session", "left")
    about = ("session", "worker", "host", "attempt", "task", "try", "category", "kind")
    return attempts.select(*about, state.alias("state"), "cores", "result", since="dispatched")


def transfers_now(facts, at):
    """The transfers that are under way.  Those without an end in the log could have ended at any time."""
    known = pl.col("result") != "end not in the log"
    return rows_at_moment(facts, "transfers", "requested", "ended", at).filter(known).sort("requested", "transfer")


def with_category(queued, facts):
    categories = facts["tasks"].select("task", "category")
    queued = queued.join(categories, "task", "left", maintain_order="left")
    return queued.select("task", "kind", "category", "state", "try", since="start")


def with_names(transfers, facts, names):
    """The transfers with the name of the file and the workers on both sides."""
    sources = names.select(source_session="session", source="worker")
    dests = names.select(dest_session="session", dest="worker")
    return (
        transfers.join(facts["files"].select("file", "name"), "file", "left", maintain_order="left")
        .join(sources, "source_session", "left", maintain_order="left")
        .join(dests, "dest_session", "left", maintain_order="left")
        .select("transfer", "file", "name", "route", "source", "dest", "bytes", "line", since="requested")
    )


# ---------------------------------------------------------------------------------------------- the moment in numbers


def counts_now(workers, ledger, running, queued, transfers):
    busy, cores = workers["busy"], workers["cores"]
    all_busy = busy >= cores - 1e-6
    counted = {
        "workers": len(workers),
        "machines": workers["host"].n_unique(),
        "connected cores": ledger["cores"].sum(),
        "workers with all cores in use": ((busy > 0) & all_busy).sum(),
        "workers with some cores in use": ((busy > 0) & ~all_busy).sum(),
        "workers with no core in use": (busy <= 0).sum(),
        **{f"attempts {name}": (running["state"] == name).sum() for name in ("sent", "running", "retrieving")},
        "tasks waiting": len(queued),
        "transfers": len(transfers),
    }
    values = [float(value) for value in counted.values()]
    return pl.DataFrame({"what": list(counted), "value": values}, schema={"what": pl.String, "value": pl.Float64})


def uses_of_cores(ledger):
    """The cores by what they do.  All uses have a row, but other has one only when a filter left something out."""
    cores = ledger.group_by("use").agg(pl.col("cores").sum())
    total = cores["cores"].sum()
    share = pl.col("cores") / total if total else pl.lit(None, pl.Float64)
    return (
        pl.DataFrame({"use": [use for use in USES if use != "other" or use in cores["use"]]})
        .join(cores, "use", "left", maintain_order="left")
        .with_columns(pl.col("cores").fill_null(0.0))
        .with_columns(share=share)
    )


def states_of_waits(queued):
    counts = queued.group_by("state").agg(
        tasks=pl.len().cast(pl.Int64),
        recovery=(pl.col("kind") == "recovery").sum().cast(pl.Int64),
        since=pl.col("start").min(),
    )
    return counts.sort("tasks", "state", descending=[True, False])


def kinds_of_transfers(transfers):
    size = pl.when(pl.col("bytes").count() > 0).then(pl.col("bytes").sum())
    counts = transfers.group_by("route", "purpose").agg(transfers=pl.len().cast(pl.Int64), bytes=size)
    return counts.sort("transfers", "route", "purpose", descending=[True, False, False])


def kinds_of_events(events):
    text = pl.when(pl.col("what") != "message").then("text")
    counts = events.group_by("what", text=text, maintain_order=True).agg(
        pl.col("hurts").first(), count=pl.len().cast(pl.Int64)
    )
    return counts.sort("hurts", "count", "what", "text", descending=[True, True, False, False], nulls_last=True)


# ------------------------------------------------------------------------------------- what happened around the moment


TIMES = {
    "sessions": ("connected", "left"),
    "tasks": ("created",),
    "attempts": ("dispatched", "finished", "end"),
    "waits": ("end",),
    "libraries": ("sent", "started", "ended"),
    "transfers": ("requested", "ended"),
    "files": ("deleted",),
    "notices": ("time",),
}


def rows_near(facts, a, b):
    """The rows of each table in which something happened between two moments.  The rest looks only at these."""
    return {
        table: facts[table].filter(pl.any_horizontal(pl.col(*times).is_between(a, b))) for table, times in TIMES.items()
    }


def only_counted(tables, a, b):
    """The events that go well and are many.  They would hide the others in a list, so they are only counted."""
    ended, route = pl.col("end_reason"), pl.col("route")
    result = pl.col("result")
    kinds = [
        ("attempt finished", "attempts", "finished", pl.lit(True), None),
        ("transfer asked for", "transfers", "requested", pl.lit(True), route),
        ("transfer worked", "transfers", "ended", result == "ok", route),
        ("transfer without an answer", "transfers", "ended", ~result.is_in(["ok", "failed"]), route + ", " + result),
        ("library sent", "libraries", "sent", pl.lit(True), None),
        ("library started", "libraries", "started", pl.lit(True), None),
        ("library ended", "libraries", "ended", ended != "failed", ended),
        ("file deleted", "files", "deleted", pl.lit(True), None),
    ]
    counts = [
        tables[table]
        .lazy()
        .filter(pl.col(time).is_between(a, b) & which)
        .group_by(
            what=pl.lit(what),
            text=pl.lit(None, pl.String) if text is None else text,
            hurts=pl.lit(False),
        )
        .agg(count=pl.len().cast(pl.Int64))
        for what, table, time, which, text in kinds
    ]
    found = pl.concat(pl.collect_all(counts)).filter(pl.col("count") > 0)
    return found.sort("count", "what", "text", descending=[True, False, False])


def ended_in_the_queue(waits, tasks):
    """The tasks that ended while they waited, which no attempt shows."""
    given_up = waits.filter(pl.col("ended") == "given up").select("task", time="end")
    return given_up.join(tasks.select("task", "result", "reason", "done_line"), "task", "left")


def nearest_events(events, at, short):
    """The events in the order of time.  Losses are what a reader looks for, so they are the last to be left out."""
    events = events.with_columns(far=(pl.col("time") - at).abs())
    kept = short(events.sort("hurts", "far", "line", descending=[True, False, False]))
    return kept.sort("time", "line").drop("far")


def happened(rows, facts, names, a, b):
    """Everything between two moments, with the lines of the log.  rows has the rows of each table that are near."""
    near = lambda frame, column: frame.filter(pl.col(column).is_between(a, b)).with_columns(time=pl.col(column))
    columns = {
        "time": pl.Float64,
        "what": pl.String,
        "text": pl.String,
        "hurts": pl.Boolean,
        "task": pl.Int64,
        "attempt": pl.Int64,
        "worker": pl.Int64,
        "host": pl.String,
        "file": pl.Int64,
        "line": pl.Int64,
    }
    out = []

    def add(frame, what, line, text=None, hurts=None, **more):
        if not len(frame):
            return
        given = {
            "what": what if isinstance(what, pl.Expr) else pl.lit(what),
            "text": pl.lit(None, pl.String) if text is None else text,
            "hurts": pl.lit(bool(EVENTS.get(what))) if hurts is None else hurts,
            "line": line,
            **more,
        }
        frame = frame.with_columns(**given)
        out.append(
            frame.select(
                *(
                    (pl.col(c) if c in frame.columns else pl.lit(None)).cast(kind).alias(c)
                    for c, kind in columns.items()
                )
            )
        )

    ended = near(rows["attempts"], "end").join(names, "session", "left")
    ends = pl.coalesce("reason_line", "end_line") if len(ended) else None
    failed = ended.filter(pl.col("result") == "failed")
    recovery = pl.when(pl.col("kind") == "recovery").then(pl.lit(" of a recovery task")).otherwise(pl.lit(""))
    add(failed, "attempt failed", ends, pl.col("reason") + recovery)
    for result in ("success", "cancelled"):
        add(
            ended.filter(pl.col("result") == result),
            {"success": "attempt succeeded"}.get(result, "attempt cancelled"),
            pl.col("end_line"),
        )
    queued = ended_in_the_queue(rows["waits"], facts["tasks"])
    add(queued.filter(pl.col("result") == "failed"), "task failed in the queue", pl.col("done_line"), pl.col("reason"))
    add(queued.filter(pl.col("result") != "failed"), "task ended in the queue", pl.col("done_line"))
    add(near(rows["attempts"], "dispatched").join(names, "session", "left"), "attempt sent", pl.col("dispatched_line"))
    add(near(rows["sessions"], "connected"), "worker joined", pl.col("connected_line"))
    add(
        near(rows["sessions"], "left"),
        "worker left",
        pl.coalesce("reason_line", "left_line"),
        pl.when(pl.col("left_reason") == "unknown").then(pl.lit("reason not known")).otherwise("left_reason"),
        ~pl.col("left_reason").is_in(ENDS["planned"]),
    )
    moved = near(rows["transfers"].filter(pl.col("result") == "failed"), "ended")
    dest = pl.coalesce("dest_session", "source_session")
    add(
        moved.with_columns(session=dest).join(names, "session", "left").with_columns(short=cause()),
        "transfer failed",
        pl.coalesce("end_line", "line"),
        pl.col("route") + pl.lit(", ") + pl.col("short"),
    )
    add(
        near(rows["libraries"].filter(pl.col("end_reason") == "failed"), "ended").join(names, "session", "left"),
        "library failed",
        pl.col("ended_line"),
        pl.col("name"),
    )
    made = near(rows["tasks"], "created")
    add(
        made.filter(pl.col("kind") == "recovery"),
        "recovery task submitted",
        pl.col("created_line"),
        file=pl.col("recovers"),
    )
    add(made.filter(pl.col("kind") != "recovery"), "task submitted", pl.col("created_line"))
    add(
        near(rows["notices"].join(names, "session", "left"), "time"),
        "message",
        pl.col("line"),
        pl.col("text").str.strip_chars(),
    )
    return pl.concat(out).sort("time", "line") if out else pl.DataFrame(schema=columns)
