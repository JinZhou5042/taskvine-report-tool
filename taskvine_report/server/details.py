"""One task, one worker, one machine, or one file with everything that the log says about it.

Each function gives plain values for the page.  A list that can be long has only its first rows and the number of all of
them, and the page leads to the Explorer for the rest.
"""

import polars as pl

from ..metrics.data import FAILED_TRANSFER
from .tables import with_names

MOST_ROWS = 60  # rows of a list


def row(frame, column, number):
    found = frame.filter(pl.col(column) == number)
    return found.row(0, named=True) if len(found) else None


def first_rows(frame, most=MOST_ROWS):
    return {"total": len(frame), "rows": frame.head(most).to_dicts()}


def task(facts, number):
    """Its waits, its attempts, its inputs with who made them, and its outputs with who used them."""
    about = row(facts["tasks"], "task", number)
    if about is None:
        return None
    mine = pl.col("task") == number
    attempts = with_names(facts, "attempts", facts["attempts"].filter(mine)).sort("try")
    waits = facts["waits"].filter(mine).sort("try")
    files = facts["task_files"].filter(mine)
    names = facts["files"].select("file", "name", "path", "kind", "bytes", "producer", "readers", "times_lost")
    kinds = facts["tasks"].select(producer="task", producer_category="category", producer_kind="kind")
    # One row for each file, with how it came to the workers over all attempts
    inputs = (
        files.filter(pl.col("direction") == "input")
        .group_by("file")
        .agg(
            attempts=pl.col("attempt").n_unique(),
            cached=(pl.col("source") == "cached").sum(),
            moved=(pl.col("source") != "cached").sum(),
            route=pl.col("source").filter(pl.col("source") != "cached").drop_nulls().first(),
            sandbox=pl.col("name").first(),
        )
    )
    inputs = (
        inputs.join(names, "file", "left").join(kinds, "producer", "left").sort("producer", "file", nulls_last=True)
    )
    outputs = (
        files.filter(pl.col("direction") == "output")
        .group_by("file")
        .agg(sandbox=pl.col("name").first())
        .join(names, "file", "left")
        .sort("file")
    )
    users = (
        facts["task_files"]
        .filter((pl.col("direction") == "input") & pl.col("file").is_in(outputs["file"].implode()))
        .select("file", "task")
        .unique()
    )
    users = users.join(facts["tasks"].select("task", "category", "kind", "result"), "task", "left").sort("task", "file")
    again = (
        facts["tasks"]
        .filter((pl.col("kind") == "recovery") & pl.col("recovers").is_in(outputs["file"].implode()))
        .select("task", "recovers", "created", "result", "created_line")
        .sort("created")
    )
    path = facts["critical_path"].filter(mine)
    recovers = row(facts["files"], "file", about["recovers"]) if about["recovers"] is not None else None
    return {
        "task": about,
        "recovers": recovers,
        "attempts": first_rows(failed_while_there(facts, attempts, files), 400),
        "waits": first_rows(waits, 400),
        "inputs": first_rows(inputs),
        "outputs": first_rows(outputs),
        "users": first_rows(users),
        "again": first_rows(again),
        "path_s": (path["end"] - path["start"]).sum() if len(path) else 0.0,
    }


def failed_while_there(facts, attempts, files):
    """For each attempt that the worker gave back, the transfers to this worker that failed between the lines of its
    dispatch and its return, and how many of them were of its own inputs.  The log does not say that these belong
    together."""
    back = attempts.filter((pl.col("reason") == "forsaken") & pl.col("end_line").is_not_null())
    failed = (
        facts["transfers"]
        .select("file", "result", session="dest_session", failed_line="end_line")
        .filter(pl.col("result").is_in(FAILED_TRANSFER) & pl.col("session").is_in(back["session"].implode()))
        .join(back.select("attempt", "session", "dispatched_line", "end_line"), "session")
        .filter(pl.col("failed_line").is_between("dispatched_line", "end_line"))
        .join(
            files.filter(pl.col("direction") == "input").select("attempt", "file", own=pl.lit(True)).unique(),
            ["attempt", "file"],
            "left",
        )
        .group_by("attempt")
        .agg(failed_there=pl.len(), failed_inputs=pl.col("own").sum(), failed_line=pl.col("failed_line").min())
    )
    return attempts.join(failed, "attempt", "left", maintain_order="left")


def worker(facts, number):
    """Its connections with why each one ended, what it did, and the files it had."""
    about = row(facts["workers"], "worker", number)
    if about is None:
        return None
    sessions = facts["sessions"].filter(pl.col("worker") == number).sort("connected")
    keep = pl.col("session").is_in(sessions["session"].implode())
    replicas = facts["replicas"].filter(keep)
    ends = replicas.with_columns(
        stop=pl.coalesce("end", pl.lit(facts["run"]["duration_s"][0])), size=pl.col("bytes").fill_null(0)
    )
    most = most_bytes(ends, "size")
    files = replicas.join(facts["files"].select("file", "name", "kind"), "file", "left").sort(
        "bytes", "start", descending=[True, False], nulls_last=True
    )
    libraries = facts["libraries"].filter(keep).sort("sent")
    return {
        "worker": about,
        **activity(facts, sessions),
        "files": first_rows(files),
        "file_count": replicas["file"].n_unique(),
        "most_bytes": most,
        "libraries": first_rows(libraries),
        "heartbeats": {"asked": int(sessions["checks"].sum() or 0), "slowest_s": sessions["slowest_answer_s"].max()},
    }


def activity(facts, sessions):
    """What some connections did, which is the same for a worker and for a machine."""
    numbers = sessions["session"].implode()
    keep, ok = pl.col("session").is_in(numbers), pl.col("result") == "ok"
    attempts = with_names(facts, "attempts", facts["attempts"].filter(keep)).sort("dispatched", "attempt")
    results = (
        attempts.group_by("kind", "result", "reason")
        .agg(attempts=pl.len(), seconds=(pl.col("end") - pl.col("dispatched")).sum())
        .sort("attempts", "kind", "result", "reason", descending=[True, False, False, False])
    )
    ledger = facts["core_ledger"].filter(keep).with_columns(core_s=(pl.col("end") - pl.col("start")) * pl.col("cores"))
    ends = pl.col("source_session").is_in(numbers), pl.col("dest_session").is_in(numbers)
    moves = facts["transfers"].filter(ends[0] | ends[1])
    moved = [
        {
            "way": way,
            **moves.filter(rule)
            .group_by("route")
            .agg(
                transfers=pl.len(),
                failed=pl.col("result").is_in(["failed", "worker left"]).sum(),
                bytes=pl.col("bytes").filter(ok).sum(),
            )
            .sort("route")
            .to_dict(as_series=False),
        }
        for way, rule in (("received", ends[1]), ("sent", ends[0]))
    ]
    return {
        "sessions": first_rows(sessions, 200),
        "results": results.to_dicts(),
        "core_s": ledger["core_s"].sum(),
        "busy_core_s": ledger.filter(pl.col("state") != "idle")["core_s"].sum(),
        "attempts": first_rows(attempts.reverse()),
        "moved": moved,
    }


def machine(facts, name):
    """All connections of the workers that it had, and what they did."""
    sessions = facts["sessions"].filter(pl.col("host") == name).sort("connected")
    if not len(sessions):
        return None
    ended = sessions.filter(pl.col("left").is_not_null())
    return {
        "machine": {
            "host": name,
            "workers": sessions["worker"].n_unique(),
            "first_connected": sessions["connected"].min(),
            "last_seen": sessions["end"].max(),
            "addresses": sessions["address"].drop_nulls().str.replace(r":\d+$", "").unique().sort().to_list(),
        },
        "left": ended.group_by("left_reason")
        .len("sessions")
        .sort("sessions", "left_reason", descending=[True, False])
        .to_dicts(),
        "still": len(sessions) - len(ended),
        **activity(facts, sessions),
    }


def file(facts, number):
    """Who made it and who read it, its copies over time, and every transfer of it."""
    about = row(facts["files"], "file", number)
    if about is None:
        return None
    mine = pl.col("file") == number
    copies = with_names(facts, "replicas", facts["replicas"].filter(mine)).sort("start", "start_line")
    transfers = with_names(facts, "transfers", facts["transfers"].filter(mine)).sort("requested", "transfer")
    uses = facts["task_files"].filter(mine)
    kinds = facts["tasks"].select("task", "category", "kind", "result")
    makers = (
        uses.filter(pl.col("direction") == "output")
        .select("task", "attempt")
        .join(
            facts["attempts"].select("attempt", "try", "end", success=pl.col("result") == "success"), "attempt", "left"
        )
    )
    makers = makers.join(kinds, "task", "left").sort("attempt")
    readers = (
        uses.filter(pl.col("direction") == "input")
        .group_by("task")
        .agg(attempts=pl.len(), cached=(pl.col("source") == "cached").sum())
        .join(kinds, "task", "left")
        .sort("task")
    )
    again = (
        facts["tasks"]
        .filter(pl.col("recovers") == number)
        .select("task", "created", "done", "result", "created_line")
        .sort("created")
    )
    length = facts["run"]["duration_s"][0]
    line = copies_over_time(copies.with_columns(stop=pl.coalesce("end", pl.lit(length))))
    return {
        "file": about,
        "makers": first_rows(makers),
        "readers": first_rows(readers),
        "again": first_rows(again),
        "copies": first_rows(copies, 400),
        "copies_over_time": line,
        "transfers": first_rows(transfers, 400),
        "failed_transfers": transfers.filter(pl.col("result").is_in(["failed", "worker left"])).height,
    }


def changes(rows, weight):
    """Each time at which copies come or go, with what is there from then on."""
    both = pl.concat([rows.select(time="start", n=weight), rows.select(time="stop", n=-weight)])
    return both.group_by("time").agg(pl.col("n").sum()).sort("time").with_columns(n=pl.col("n").cum_sum())


def most_bytes(rows, size):
    """The most bytes at the same time."""
    return int(changes(rows, pl.col(size).cast(pl.Int64))["n"].max() or 0) if len(rows) else 0


def copies_over_time(rows):
    """The number of copies from each time on."""
    if not len(rows):
        return {"time": [], "copies": []}
    line = changes(rows, pl.lit(1, pl.Int64))
    return {"time": line["time"].to_list(), "copies": line["n"].to_list()}


KINDS = {"task": task, "worker": worker, "machine": machine, "file": file}
