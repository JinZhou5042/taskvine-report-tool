"""The workers and their connections, each of which is a session."""

import numpy as np
import polars as pl

from ..arrays import asof
from .libraries import NO_LIBRARIES
from .worker_clocks import NO_ERRORS

LEAVE_MESSAGES = {  # the kinds of messages that name the cause why a worker left, and what they say
    "leave_reason": "idle exit",
    "leave_xfer": "kicked",
    "leave_silent": "no heartbeat",
    "leave_no_hello": "rejected",
    "leave_slow": "too slow",
    "leave_forsaking": "keeps failing",
    "leave_unreachable": "lost",
    "leave_draining": "turned away",
    "leave_vacating": "vacated",
    "leave_disk_error": "disk error",
    "leave_disk_full": "disk full",
    "leave_memory_full": "memory full",
    "leave_wall_time": "wall time",
    "leave_bad_message": "bad message",
    "rejected": "rejected",
    "rejected_password": "rejected",
    "rejected_ssl": "rejected",
}
CAUSE, LOSS, RELEASE = range(3)  # how well a message tells why a worker left, the best first
SOON = 3  # lines between a task that could not be sent and the removal of its worker
NO_ATTEMPTS = pl.DataFrame(schema={"session": pl.Int32})
NO_HEARTBEATS = pl.DataFrame(schema={"session": pl.Int32, "asked": pl.Int64, "answered": pl.Int64})


def resources(log):
    """What a worker said that it has, and the task that it got last, from its message "resources"."""
    return log.rows("resources")


def connections(log, resources):
    """Every connection of a worker, with the numbers of the log for sessions and words."""
    found = of_workers(log, resources).join(removals(log), "session", "left")
    for other in (
        single_values(log),
        sizes_of_workers(resources),
        features(log),
        leave_causes(log, found),
        roles_in_transfers(log),
    ):
        found = found.join(other, "session", "left")
    left = pl.col("left").is_not_null()
    return found.with_columns(
        left_reason=pl.when(left).then(pl.col("left_reason").fill_null("unknown")),
        reason_line=pl.when(left).then(pl.coalesce("reason_line", "left_line")),
        kicked_as=pl.when(pl.col("reason_line") == pl.col("role_line")).then("kicked_as"),
        end=pl.coalesce("left", pl.lit(log.length)),
    ).sort("session")


def of_workers(log, resources):
    """The connections of workers, with their begin and what they said in their hello.

    Status queries and rejected clients are no workers.  When the hello is missing, for example because the start of
    the log is lost, a client that has resources or got a task is one, and its machine is named by its ip.
    """
    address, pid, first = log.events.sessions.T
    found = pl.DataFrame(
        {"session": np.arange(len(address), dtype=np.int32), "address": address, "pid": pid, "first": first}
    )
    if not log.alone:
        mine = (pl.col("pid") == log.pid) & pl.col("first").is_between(log.first_line, log.last_line)
        found = found.filter(mine)
    if log.empty:
        found = found.clear()
    connected = log.rows("connected", "worker").select(session="worker", connected="t", connected_line="line")
    hello = log.rows("hello").select("session", "protocol", "host", "os", "arch", "version", hello_line="line")
    hello = hello.unique("session", keep="first")
    signs = [resources, *(log.rows(kind) for kind in ("task", "alive"))]
    used = pl.concat([frame["session"] for frame in signs[:2]]).unique()
    seen = pl.concat([frame.select("session", "t", "line") for frame in signs]).group_by("session")
    return (
        found.join(connected, "session", "left")
        .join(hello, "session", "left")
        .filter(pl.col("hello_line").is_not_null() | pl.col("session").is_in(used.implode()))
        .join(seen.agg(seen=pl.col("t").min(), seen_line=pl.col("line").min()), "session", "left")
        .with_columns(
            connected=pl.coalesce("connected", "seen", pl.lit(0)),
            connected_line=pl.coalesce("connected_line", "seen_line", "first"),
        )
    )


def removals(log):
    """When the manager removed each worker.

    A newer manager first marks a worker, uses it no more, and removes it some lines later.
    """
    lines = pl.concat([log.rows(kind, "worker") for kind in ("marked", "removed")])
    return lines.select(session="worker", left="t", left_line="line").sort("left_line").unique("session", keep="first")


def single_values(log):
    """What a worker says of itself in messages with one value.  The last one counts."""
    fields = {
        "worker_id": {"name": "name"},
        "lease_end": {"lease_end": "end"},
        "transfer_port": {"port_1": "port"},
        "transfer_hostport": {"transfer_host": "host", "port_2": "port"},
        "factory": {"factory": "name"},
        "idle_request": {"idle_timeout_s": "seconds"},
    }
    found = None
    for kind, columns in fields.items():
        said = log.rows(kind).select("session", **columns).unique("session", keep="last")
        found = said if found is None else found.join(said, "session", "full", coalesce=True)
    return found.with_columns(transfer_port=pl.coalesce("port_2", "port_1")).drop("port_1", "port_2")


def sizes_of_workers(resources):
    """The most that each worker had."""
    return resources.group_by("session").agg(
        pl.col("cores", "gpus").max(), memory_mb=pl.col("memory").max(), disk_mb=pl.col("disk").max()
    )


def features(log):
    rows = log.rows("feature").with_columns(log.word("name"))
    return rows.group_by("session", maintain_order=True).agg(features=pl.col("name").str.join(","))


def leave_causes(log, connections):
    """Why each worker left, with the line that says it.

    A line that names the cause beats the plain loss of the connection, which beats a release.
    """

    def said(rows, reason, rank):
        return rows.select("session", reason_line="line", left_reason=pl.lit(reason), rank=pl.lit(rank))

    def by_worker(kind):
        rows = log.rows(kind)
        return rows.with_columns(session="worker") if "worker" in rows.columns else rows

    found = [said(by_worker(kind), reason, CAUSE) for kind, reason in LEAVE_MESSAGES.items()]
    found.append(said(evictions(log, connections), "evicted", CAUSE))
    found.append(said(by_worker("lost"), "lost", LOSS))
    # A worker that could not be sent a task is removed in the next lines, and no other line says how it left
    unsent = by_worker("task_send_failed").select("session", "line")
    unsent = unsent.join(connections.select("session", "left_line"), "session").filter(
        pl.col("left_line").is_between(pl.col("line"), pl.col("line") + SOON)
    )
    found.append(said(unsent, "send failed", LOSS))
    found += [said(log.rows(kind), "released", RELEASE) for kind in ("release", "exit")]
    return pl.concat(found).sort("rank", "reason_line").unique("session", keep="first").drop("rank")


def evictions(log, connections):
    """The message "Intentionally evicting worker" names only the machine, so it is the worker that was there then."""
    there = connections.select("host", "session", "connected_line", "left_line")
    return (
        log.rows("leave_evicted", "host")
        .drop("session")
        .join(there, "host")
        .filter(pl.col("line").is_between(pl.col("connected_line"), pl.col("left_line")))
    )


def roles_in_transfers(log):
    """Whether a worker that was removed after failed transfers was their source or their destination."""
    rows = log.rows("leave_xfer", "worker", "role")
    return rows.select(session="worker", role_line="line", kicked_as=log.word("role").fill_null("source")).unique(
        "session", keep="first"
    )


def heartbeats(log):
    """Each "check" that the manager sent, with the next "alive" of the worker."""
    asked = log.rows("check").sort("line").select("session", "line", asked="t")
    answers = log.rows("alive").select("session", "line", answered="t")
    return asof(asked, answers, "session", strategy="forward").sort("line").select("session", "asked", "answered")


def sessions(
    log,
    connections,
    clock_errors=NO_ERRORS,
    raw_attempts=NO_ATTEMPTS,
    library_runs=NO_LIBRARIES,
    heartbeats=NO_HEARTBEATS,
):
    """The table of the connections, with what each one got.  Connections of one worker have the same name."""
    count = lambda table, name: table.group_by("session").agg(pl.len().cast(pl.Int64).alias(name))
    slowest = heartbeats.group_by("session").agg(slowest_answer_s=(pl.col("answered") - pl.col("asked")).max())
    found = connections
    for other in (
        clock_errors.rename({"clock_error": "clock_error_s"}),
        count(raw_attempts, "attempts"),
        count(library_runs, "libraries"),
        count(heartbeats, "checks"),
        slowest,
    ):
        found = found.join(other, "session", "left")
    names = ("host", "os", "arch", "version", "name", "address", "transfer_host", "factory")
    found = found.with_columns(
        pl.col("clock_error_s", "attempts", "libraries", "checks").fill_null(0), *(log.word(name) for name in names)
    )
    lease_end = pl.col("lease_end") * 1_000_000 - log.start - pl.col("clock_error_s")
    found = found.with_columns(
        host=pl.coalesce("host", pl.col("address").str.replace(r":\d+$", "")),
        idle_timeout_s=pl.col("idle_timeout_s").cast(pl.Float64),
        lease_end=pl.when(pl.col("lease_end") > 0).then(lease_end),
        worker=pl.coalesce("name", pl.format("session {}", "session")),
    ).sort("connected_line", "session")
    # The workers get numbers in the order in which they came
    numbers = found.select(pl.col("worker").unique(maintain_order=True)).with_row_index("number")
    return found.join(numbers, "worker", "left").with_columns(worker="number").sort("session")


def workers(sessions):
    """The table of the workers, each with all of its connections."""
    return (
        sessions.sort("connected_line", "session")
        .group_by("worker", maintain_order=True)
        .agg(
            pl.col("name", "host", "os", "arch", "version").first(),
            sessions=pl.len().cast(pl.Int64),
            attempts=pl.col("attempts").sum(),
            cores=pl.col("cores").max(),
            first_connected=pl.col("connected").min(),
            last_seen=pl.col("end").max(),
        )
    )
