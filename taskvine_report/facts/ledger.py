"""Who holds every core at every moment, and how the whole cluster is used.

Cores are counted in millionths and time in microseconds, all as whole numbers, so sums are exact.
"""

import numpy as np
import polars as pl

from ..arrays import together, together_by, words_of
from ..grouped_rows import value_near
from .libraries import NO_LIBRARIES
from .schema import KINDS, RESULTS, STATES

ONE_CORE = 1_000_000  # one core
NEVER = 2**62  # a time after all others
SENT, RUNNING, RETRIEVING, IDLE = range(4)  # places in STATES
LOADS = ("sessions", "size", "busy", "running", "retrieving", "waiting", "need")


def core_units(column):
    return (pl.col(column) * ONE_CORE).round().cast(pl.Int64)


def changes_of(frame, time, change):
    """How the cores of the sessions change, in the form that together_by takes."""
    known = frame.filter(pl.col("session").is_not_null()) if frame["session"].null_count() else frame
    known = known.select("session", t=time, change=change)
    return tuple(known[name].to_numpy() for name in known.columns)


# --------------------------------------------------------------------------- the time in which an attempt has cores


def core_holds(log, timed_attempts, connections):
    """Every attempt with its cores as units and the times when it has them.

    It gets them at sent, runs from began to done, keeps them until its result is there, which is at stop, and lets go
    of them at free_at, which is mostly the same as stop.  All of this ends when its worker leaves.
    """
    names = ("session", "attempt", "task", "kind", "result", "dispatched_line", "needs_library")
    left = connections.select("session", session_end="end")
    holds = timed_attempts.select(
        *names, "dispatched", "exec_start", "finished", "end", units=core_units("cores")
    ).join(left, "session", "left", maintain_order="left")
    stop = pl.min_horizontal(pl.coalesce("end", pl.lit(log.length)), pl.col("session_end").fill_null(NEVER))
    holds = holds.with_columns(sent=pl.min_horizontal("dispatched", stop)).with_columns(
        stop=pl.max_horizontal(stop, "sent")
    )
    holds = holds.with_columns(done=pl.min_horizontal(pl.col("finished").fill_null(NEVER), "stop"))
    # The log has no begin of an attempt that was lost or given back, so all of its time counts as running
    holds = holds.with_columns(began=pl.coalesce("exec_start", "sent").clip(pl.col("sent"), pl.col("done")))
    return holds.select(
        *names, "units", "sent", "began", "done", "stop", free_at=release_times(holds, core_sizes(connections))
    )


def core_sizes(connections):
    return connections.select("session", limit=core_units("cores"))


def release_times(holds, sizes):
    """When each attempt lets go of its cores.

    It keeps them until the manager has its result.  But a function call only borrows the cores of its library.  When
    the library is gone, TaskVine may give these cores to the next call before the manager has heard of the end of the
    first one, or has fetched its result.  Then an older call loses them at that moment, a finished one first, then one
    that failed in the end, since a call that succeeds still has its library.
    """
    crowded = crowded_sessions(holds, sizes)
    if not len(crowded):
        return holds["stop"]
    free_at, limits = holds["stop"].to_list(), dict(sizes.iter_rows())
    mine = (
        holds.with_row_index("row")
        .filter(pl.col("session").is_in(crowded.implode()) & (pl.col("units") > 0))
        .sort("session", "sent", "dispatched_line")
        .select("session", "row", "sent", "done", "units", good=pl.col("result") == "success")
    )
    for (session,), calls in mine.group_by("session", maintain_order=True):
        active = []  # (row, units, done, good, sent) of those that have cores
        for _, row, now, done, units, good in calls.iter_rows():
            active = [call for call in active if free_at[call[0]] > now]
            over = sum(call[1] for call in active) + units - limits[session]
            for call in sorted(active, key=lambda call: first_to_lose(*call, now)):
                if over <= 0:
                    break
                free_at[call[0]] = now
                over -= call[1]
            active.append((row, units, done, good, now))
    return pl.Series(free_at, dtype=pl.Int64)


def first_to_lose(_row, _units, done, good, sent, now):
    """The order in which calls lose their cores, first the one that finished first."""
    finished = done <= now
    return not finished, good, done if finished else sent


def crowded_sessions(holds, sizes):
    """The sessions whose attempts would have more cores at a time than there are."""
    session, _, load = together_by(
        {"load": [changes_of(holds, "sent", "units"), changes_of(holds, "stop", -pl.col("units"))]}
    )
    # Every session ends at 0, so one sum serves all of them
    load = pl.DataFrame({"session": session.astype(np.int32), "load": np.cumsum(load["load"])})
    most = load.group_by("session").agg(pl.col("load").max())
    return most.join(sizes, "session").filter(pl.col("load") > pl.col("limit"))["session"]


# ------------------------------------------------------------------------------------ the cores of each session


def session_loads(log, core_holds, connections, resources, library_runs=NO_LIBRARIES):
    """The cores of each session from each change on, as units.

    size is what the worker has, load what attempts hold, calls the part of that for function calls, and library what
    its libraries have.  stop is the next change, and null after the last one.
    """
    ends = connections.select("session", stop="end")
    minus = lambda name: -pl.col(name)
    calls = core_holds.filter(pl.col("needs_library").is_not_null())
    size = size_changes(resources, ends)
    up = library_times(log, library_runs, ends)
    session, t, sums = together_by(
        {
            "size": [changes_of(size, "t", "change"), changes_of(size, "stop", minus("change"))],
            "load": [changes_of(core_holds, "sent", "units"), changes_of(core_holds, "free_at", minus("units"))],
            "library": [changes_of(up, "from", "units"), changes_of(up, "to", minus("units"))],
            "calls": [changes_of(calls, "sent", "units"), changes_of(calls, "free_at", minus("units"))],
        }
    )
    # Every change is taken back in the same session, so the sums over all sessions are those of each one
    loads = {name: np.cumsum(change) for name, change in sums.items()}
    return pl.DataFrame({"session": session.astype(np.int32), "t": t, **loads}).with_columns(
        stop=value_near("session", "t", -1)
    )


def size_changes(resources, ends):
    """How the number of cores of each worker changed.  Mostly it is said once and stays."""
    units = (
        resources.filter(pl.col("cores").is_not_null()).sort("line").select("session", "t", units=core_units("cores"))
    )
    change = pl.col("units") - pl.col("units").shift(1).over("session").fill_null(0)
    return (
        units.with_columns(change=change)
        .filter(pl.col("change") != 0)
        .join(ends, "session")
        .with_columns(t=pl.min_horizontal("t", "stop"))
    )


def library_times(log, library_runs, ends):
    """The cores of each library that started, and the time in which it had them."""
    up = library_runs.filter(pl.col("started").is_not_null()).join(ends, "session")
    to = pl.min_horizontal(pl.col("ended").fill_null(log.length), "stop")
    return up.select("session", "started", to=to, units=core_units("cores")).with_columns(
        pl.min_horizontal("started", "to").alias("from")
    )


def free_cores(session_loads):
    """The cores of each session that no attempt holds, and how many of them wait in a library for calls."""
    free = (
        session_loads.filter(pl.col("stop").is_not_null() & (pl.col("size") > pl.col("load")))
        .with_columns(units=pl.col("size") - pl.col("load"))
        .with_columns(library=pl.min_horizontal((pl.col("library") - pl.col("calls")).clip(0), "units"))
        .select("session", "t", "stop", "units", "library")
    )
    # Join neighbours that say the same
    equal = pl.all_horizontal(pl.col(name).eq_missing(value_near("session", name)) for name in ("units", "library"))
    goes_on = equal & (pl.col("t") == value_near("session", "stop"))
    return (
        free.with_columns(group=(~goes_on.fill_null(False)).cum_sum())
        .group_by("group", maintain_order=True)
        .agg(pl.col("session", "t", "units", "library").first(), pl.col("stop").last())
        .drop("group")
    )


# ----------------------------------------------------------------------------------------------- the whole cluster


def cluster_loads(log, session_loads, core_holds, queue, connections):
    """The state of the whole cluster from each change on, for span microseconds.

    size and busy are units of cores, need those that the waiting tasks ask for, and the others are numbers of
    sessions, attempts and tasks.
    """
    busy = pl.min_horizontal("size", "load")
    change = session_loads.select(
        "t",
        size=pl.col("size") - value_near("session", "size").fill_null(0),
        busy=busy - value_near("session", busy).fill_null(0),
    )
    asked = core_holds.group_by("task").agg(units=pl.col("units").max())
    need = queue.join(asked, "task", "left", maintain_order="left")["units"].fill_null(ONE_CORE).to_numpy()
    begin_and_end = lambda frame, begin, end, number=1: [
        (frame[begin].to_numpy(), number),
        (frame[end].to_numpy(), -number),
    ]
    t, sums = together(
        {
            "sessions": begin_and_end(connections, "connected", "end"),
            "size": [(change["t"].to_numpy(), change["size"].to_numpy())],
            "busy": [(change["t"].to_numpy(), change["busy"].to_numpy())],
            "running": begin_and_end(core_holds, "sent", "done"),
            "retrieving": begin_and_end(core_holds, "done", "stop"),
            "waiting": begin_and_end(queue, "start", "end"),
            "need": begin_and_end(queue, "start", "end", need),
        }
    )
    loads = pl.DataFrame({"t": t, **{name: np.cumsum(sums[name]) for name in LOADS}})
    if not len(t) or t[0] > 0:
        loads = pl.concat([pl.DataFrame({"t": [0], **{name: [0] for name in LOADS}}, schema=loads.schema), loads])
    return loads.with_columns(
        span=pl.col("t").shift(-1).fill_null(pl.max_horizontal("t", pl.lit(log.length))) - pl.col("t")
    )


def sum_over_time(cluster_loads, rate):
    """A function that gives the sum of a rate over time from 0 to any moment."""
    rate = cluster_loads.select(rate).to_series().to_numpy()
    t, span = (cluster_loads[name].to_numpy() for name in ("t", "span"))
    total = np.concatenate([[0.0], np.cumsum(rate * span)])
    ends = np.append(t, t[-1:] + span[-1:])
    return lambda moment: np.interp(moment, ends, total)


def needed_share():
    """The share of the free cores that the waiting tasks could use."""
    free = pl.col("size") - pl.col("busy")
    return pl.when(free > 0).then((pl.col("need") / free).clip(upper_bound=1.0)).otherwise(0.0)


def cluster(cluster_loads):
    """The table of the state of the cluster."""
    share = sum_over_time(cluster_loads, needed_share())
    return cluster_loads.select(
        "sessions",
        "running",
        "retrieving",
        "waiting",
        time="t",
        cores=pl.col("size") / ONE_CORE,
        busy_cores=pl.col("busy") / ONE_CORE,
        fill_s=pl.Series(share(cluster_loads["t"].to_numpy()), dtype=pl.Float64),
    )


def core_ledger(core_holds, free_cores, cluster_loads):
    """The table with who has which cores when, without a gap between the begin and the end of a session."""
    share = sum_over_time(cluster_loads, needed_share())
    start, stop, units = (free_cores[name].to_numpy() for name in ("t", "stop", "units"))
    idle = free_cores.select(
        "session",
        "units",
        "library",
        start="t",
        end="stop",
        state=pl.lit(IDLE, pl.Int8),
        queued_core_s=pl.Series((share(stop) - share(start)) * units / ONE_CORE / 1e6, dtype=pl.Float64),
    )
    # In a damaged log the worker of an attempt can be unknown
    holds = core_holds.filter((pl.col("units") > 0) & pl.col("session").is_not_null()).with_columns(
        pl.col("kind").cast(pl.Enum(KINDS)), pl.col("result").cast(pl.Enum(RESULTS))
    )
    part = lambda state, start, end: holds.select(
        "session",
        "attempt",
        "kind",
        "result",
        "units",
        start=start,
        end=pl.min_horizontal(end, "free_at"),
        state=pl.lit(state, pl.Int8),
    ).filter(pl.col("end") > pl.col("start"))
    parts = [
        part(SENT, "sent", "began"),
        part(RUNNING, "began", "done"),
        part(RETRIEVING, "done", "free_at"),
        idle,
    ]
    every = pl.concat(parts, how="diagonal").rechunk()  # a table in pieces takes twice as long to sort
    every = every[every.select(pl.arg_sort_by("session", "start", "state", "attempt")).to_series()]
    return every.with_columns(
        cores=pl.col("units") / ONE_CORE,
        library_cores=pl.col("library") / ONE_CORE,
        state=words_of(every["state"], STATES),
    )
