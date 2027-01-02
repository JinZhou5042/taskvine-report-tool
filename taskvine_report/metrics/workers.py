"""Workers and machines."""

import numpy as np
import polars as pl

from ..formatting import ENDS, natural
from .core import (
    AS_IT_IS,
    BUCKET,
    clip,
    counts_over_time,
    edges,
    in_buckets,
    inside,
    level_columns,
    lines_of,
    metric,
    open_connections,
    overlapping,
    series,
    show_levels,
    total_of,
    totals,
    whole_microseconds,
)
from .data import FAILED_TRANSFER, codes_and_words
from .load import core_rows, ledger, stages

SAME_MOMENT = 10.0  # seconds.  Connections of one machine that end this close to each other ended together
MB = 2**20  # bytes.  TaskVine divides by this for the memory and the disk of a worker
NEVER_USED = (pl.col("attempts") == 0) & (pl.col("libraries") == 0)  # a connection that never got anything to run


# How connections ended, in the groups that all pages count them by
WAYS = {
    "lost": ("sessions", "that were lost"),
    "closed": ("sessions", "that the manager closed by a rule"),
    "stopped": ("sessions", "whose worker stopped at a limit or a signal"),
    "unknown": ("sessions", "that ended while the log does not say how"),
}


def ended_by(b, length):
    """Whether a connection had ended when the window did.  One that ends at its last moment belongs to the next."""
    return pl.col("left").is_not_null() & (pl.col("left") <= b if b >= length else pl.col("left") < b)


def ends_by_way(b, length):
    """How many connections had ended in each of these ways when the window did."""
    there = ended_by(b, length)
    return {way: (pl.col("left_reason").is_in(ENDS[way]) & there).sum().cast(pl.Int64) for way in WAYS}


class RunningSums:
    """The sum of weights of many rows for each place, as running sums that are in order once and serve every window.

    A place and a time make one whole number, so one sort is enough for all places.  Each place is at 0 before its first
    row and after its last one.
    """

    def __init__(self, place, start, end, weights, length):
        # The rest of the number is for the place, which is room for a million places in a run of 100 days
        self.bits = int(np.rint(length * 1e6)).bit_length()
        key = np.concatenate([self.key(place, start), self.key(place, end)])
        order = np.argsort(key, kind="stable")
        key = key[order]
        last = np.append(np.flatnonzero(key[1:] != key[:-1]), len(key) - 1) if len(key) else np.zeros(0, np.int64)
        self.keys = np.append(-1, key[last])
        same = (self.keys[1:] >> self.bits) == (self.keys[:-1] >> self.bits)
        step = np.where(same, np.diff(self.keys), 0) / 1e6
        self.value = [np.append(0.0, np.round(np.cumsum(np.concatenate([w, -w])[order])[last], 6)) for w in weights]
        self.area = [np.append(0.0, np.cumsum(value[:-1] * step)) for value in self.value]

    def key(self, place, time):
        place, time = np.asarray(place).astype(np.int64), np.rint(np.asarray(time) * 1e6).astype(np.int64)
        if int(time.max(initial=0)) >> self.bits or int(time.min(initial=0)) < 0:
            time = np.clip(
                time, 0, (1 << self.bits) - 1
            )  # in a damaged log something can lie outside of the run, where no window looks
        if int(place.max(initial=0)).bit_length() + self.bits > 63:
            raise OverflowError("a place and a time do not fit into one number")
        return (place << self.bits) + time

    def cells(self, places, bounds):
        """The integral of each weight in each bucket, one row for each place."""
        key = self.key(np.arange(places)[:, None], bounds[None, :])
        n = np.searchsorted(self.keys, key.ravel(), side="right") - 1
        since = np.where((self.keys[n] >> self.bits) == (key.ravel() >> self.bits), key.ravel() - self.keys[n], 0) / 1e6
        return [
            np.maximum(np.diff((area[n] + value[n] * since).reshape(key.shape), axis=1), 0)
            for value, area in zip(self.value, self.area)
        ]

    def highest(self, place, start, end):
        """The highest value of the first weight at a place between two times, for many of them."""
        if not len(place):
            return np.zeros(0)
        first = np.searchsorted(self.keys, self.key(place, start), side="right") - 1
        past = np.maximum(np.searchsorted(self.keys, self.key(place, end), side="left"), first + 1)
        return np.maximum.reduceat(np.append(self.value[0], 0), np.stack([first, past], axis=1).ravel())[::2]


def cores_by_host(result, facts):
    """The machines in the order of their first worker, and the cores of each of them, all, held by attempts, held by
    attempts without success, and held by attempts that the filter leaves out.
    """

    def make():
        sessions = facts["sessions"].select("session", "host", "connected")
        hosts = (
            sessions.group_by("host")
            .agg(connected=pl.col("connected").min(), sessions=pl.len().cast(pl.Int64))
            .sort("connected", "host")
            .with_row_index("place")
        )
        rows = (
            ledger(result, facts)
            .select("session", "start", "end", "cores", "use")
            .join(
                sessions.join(hosts.select("host", "place"), "host").select("session", "place"),
                "session",
                maintain_order="left",
            )
        )
        held, use = rows["cores"].to_numpy(), rows["use"]
        return hosts, RunningSums(
            rows["place"].to_numpy(),
            rows["start"].to_numpy(),
            rows["end"].to_numpy(),
            [held, *(held * mine.to_numpy() for mine in (use != "idle", use == "lost", use == "other"))],
            facts["run"]["duration_s"][0],
        )

    return result.once("cores by host", make)


@metric(
    "How many workers were connected?",
    "Connections, as the mean over each step with the lowest and highest value.",
    ("sessions",),
    level_columns("sessions", "connected"),
    filters=("host",),
    first=AS_IT_IS,
)
def workers_connected(result, facts, a, b):
    bounds, result.bucket_s = edges(a, b)
    rows = clip(facts["sessions"], a, b, "connected", "end")
    show_levels(result, {"connected": series(rows, bounds, "connected", "end")}, bounds)
    result.counted = result.total = len(rows)


@metric(
    "When did workers join and leave, and with which reason?",
    "Connections by their start and by their end.",
    ("sessions", "attempts"),
    {
        "main": {
            **BUCKET,
            "series": ("", "joined, or the reason of the leave"),
            "count": ("sessions", "in this step"),
        },
        "totals": total_of("sessions"),
        "whole": {
            "workers": ("workers", "that connected, each counted once"),
            "before": ("sessions", "that were open when the time range began"),
        },
        "together": {
            "host": ("", "machine"),
            "time": ("s", "first of the leaves"),
            "sessions": ("sessions", "that ended together"),
            "attempts": ("attempts", "lost with them"),
            "first_line": ("line", "line of the first leave"),
        },
    },
    filters=("host",),
    first=AS_IT_IS,
)
def joins_leaves(result, facts, a, b):
    bounds, result.bucket_s = edges(a, b)
    length = facts["run"]["duration_s"][0]
    s = facts["sessions"]
    came = inside(s, a, b, length, "connected")
    joined = came.select(time="connected", series=pl.lit("joined"))
    left = inside(s.filter(pl.col("left").is_not_null()), a, b, length, "left").select(
        time="left", series="left_reason"
    )
    names = left.group_by("series").len().sort("len", "series", descending=[True, False])["series"].to_list()
    result.tables["main"] = counts_over_time(pl.concat([joined, left]), "time", bounds, ["joined"] + names)
    totals(result)
    result.tables["whole"] = pl.DataFrame(
        {
            "workers": [came["worker"].n_unique()],
            "before": [len(s.filter((pl.col("connected") < a) & (pl.col("end") >= a)))],
        }
    )
    result.tables["together"] = inside(lost_together(facts), a, b, length, "time")
    result.counted, result.total = len(joined) + len(left), len(joined) + len(left)


def lost_together(facts):
    """Machines on which three or more connections were lost within TOGETHER, which were all that this machine had."""
    s = facts["sessions"]
    lost = s.filter(pl.col("left_reason").is_in(ENDS["lost"])).sort("host", "left")
    new = (pl.col("left") - pl.col("left").shift(1).over("host")).fill_null(1e9) > SAME_MOMENT
    gone = (
        facts["attempts"]
        .filter(pl.col("reason") == "worker lost")
        .group_by("session")
        .agg(gone=pl.len().cast(pl.Int64))
    )
    groups = (
        lost.with_columns(group=new.cum_sum())
        .join(gone, "session", "left")
        .group_by("group")
        .agg(
            pl.col("host").first(),
            time=pl.col("left").min(),
            last=pl.col("left").max(),
            sessions=pl.len().cast(pl.Int64),
            attempts=pl.col("gone").sum().cast(pl.Int64),
            first_line=pl.col("left_line").min(),
        )
        .filter(pl.col("sessions") >= 3)
    )
    others = (
        groups.join(s.select("host", "connected", "end"), "host")
        .filter((pl.col("connected") < pl.col("time")) & (pl.col("end") > pl.col("last")))
        .select("group")
        .unique()
    )
    return (
        groups.join(others, "group", "anti")
        .select("host", "time", "sessions", "attempts", "first_line")
        .sort("time", "host")
    )


def gone_at_once(facts):
    """The moments when connections ended within SAME_MOMENT of each other while tasks were left, the most first.

    Connections that the manager ended by plan do not count.  Each row has the workers that were gone, those that were
    connected before, and the first and the last of these ends.
    """
    tasks, s = facts["tasks"].filter(pl.col("kind") == "workflow")["done"], facts["sessions"].sort("left")
    until = np.inf if tasks.null_count() else tasks.max() or 0.0  # the manager waits for a task without an end
    connected, end = (np.sort(s[column].to_numpy()) for column in ("connected", "end"))
    ended = s.filter(pl.col("left").is_not_null() & ~pl.col("left_reason").is_in(["released", "turned away"]))
    left, since = ended["left"].to_numpy(), ended["connected"].to_numpy()
    after = np.searchsorted(left, left + SAME_MOMENT, side="right")
    taken, rows = np.zeros(len(left), bool), []
    for first in np.argsort(np.arange(len(left)) - after, kind="stable").tolist():
        these = slice(first, int(after[first]))
        if taken[these].any():
            continue
        taken[these] = True
        time, last = float(left[first]), float(left[these][-1])
        there = np.searchsorted(connected, time) - np.searchsorted(end, time)
        if last < until and there:
            rows.append((int((since[these] < time).sum()), int(there), time, last))
    return pl.DataFrame(rows, schema=["gone", "of", "time", "last"], orient="row")


@metric(
    "How long did workers stay, and were they of use?",
    "One row for each connection that was open in the time range, with its whole life.",
    ("sessions",),
    {
        "main": {
            "session": ("id", "sessions.session"),
            "worker": ("id", "workers.worker"),
            "host": ("", "machine"),
            "connected": ("s", "start"),
            "lifetime": ("s", "length of the connection"),
            "group": (
                "",
                "stayed to the end when it was still open at the end of the time range, or the reason of the leave",
            ),
            "used": ("", "it got a task or a library"),
            "attempts": ("attempts", "sent to it"),
        },
        "groups": {
            "group": ("", "as in main"),
            "sessions": ("sessions", "open in the time range"),
            "joined": ("sessions", "of these, connected in the time range"),
            "unused": ("sessions", "of all, that never got a task or a library"),
            "joined_unused": ("sessions", "of these, connected in the time range"),
            "p50_s": ("s", "median length of the connections"),
        },
    },
    filters=("host",),
)
def lifetimes(result, facts, a, b):
    rows = open_connections(facts, a, b)
    result.tables["main"] = rows.select(
        "session",
        "worker",
        "host",
        "connected",
        "attempts",
        lifetime=pl.col("end") - pl.col("connected"),
        group=pl.when(~ended_by(b, facts["run"]["duration_s"][0]))
        .then(pl.lit("stayed to the end"))
        .otherwise("left_reason"),
        used=~NEVER_USED,
    )
    result.tables["groups"] = (
        result.tables["main"]
        .group_by("group")
        .agg(
            sessions=pl.len().cast(pl.Int64),
            joined=(pl.col("connected") >= a).sum().cast(pl.Int64),
            unused=(~pl.col("used")).sum().cast(pl.Int64),
            joined_unused=(~pl.col("used") & (pl.col("connected") >= a)).sum().cast(pl.Int64),
            p50_s=pl.col("lifetime").median(),
        )
        .sort("sessions", "group", descending=[True, False])
    )
    result.counted = result.total = len(rows)


@metric(
    "What did each machine do, and how long did its tasks take?",
    (
        "Connections open in the time range, attempts that ended in it, core time inside it, and transfers "
        "between workers that ended in it."
    ),
    ("sessions", "attempts", "core_ledger", "cluster", "transfers"),
    {
        "main": {
            "host": ("", "machine"),
            "workers": ("workers", "worker processes"),
            "sessions": ("sessions", "connections"),
            **WAYS,
            "attempts": ("attempts", "ended"),
            "failed": ("attempts", "failed"),
            "failed_recovery": ("attempts", "of these, of recovery tasks"),
            "core_s": ("core s", "connected"),
            "lost_core_s": ("core s", "in attempts without success"),
            "used_core_s": ("core s", "in all other attempts that pass the filter"),
            "other_core_s": ("core s", "in attempts that the filter leaves out"),
            "idle_core_s": ("core s", "idle"),
            "slowness": (
                "×",
                "running time of its attempts that succeeded, over their number times the mean of the category on all "
                "machines, at least 5 attempts",
            ),
            "sent_bytes": ("bytes", "sent to other workers"),
            "send_speed": ("bytes/s", "bytes over time for these"),
            "sends_failed": ("transfers", "from this machine that failed or whose worker left"),
            "received_bytes": ("bytes", "from other workers"),
        }
    },
    filters=("category", "host"),
    first=AS_IT_IS,
)
def hosts(result, facts, a, b):
    # The machines by number, which takes less time than their names
    sessions = facts.every_session()  # a machine is compared with all others, also with those that a filter leaves out
    number, names = codes_and_words(sessions["host"])
    place = sessions.select("session", at=pl.Series(number, dtype=pl.Int64))
    length = facts["run"]["duration_s"][0]
    ended = attempts_ended(facts["attempts"], place, a, b, length)
    usual = attempts_ended(facts.every_attempt(), place, a, b, length) if set(result.where) - {"category"} else ended
    found = connections_of_hosts(facts, a, b)
    for frame in (
        ends_of_hosts(ended, names),
        slowness_of_hosts(ended, usual, names),
        cores_of_hosts(result, facts, a, b),
        *peer_transfers_of_hosts(facts, place, names, a, b),
    ):
        found = found.join(frame, "host", "left")
    result.tables["main"] = found.with_columns(
        pl.col("attempts", "failed", "failed_recovery", "sent_bytes", "sends_failed", "received_bytes").fill_null(0),
        pl.col("core_s", "lost_core_s", "used_core_s", "other_core_s", "idle_core_s").fill_null(0.0),
    ).sort("lost_core_s", "host", descending=[True, False])
    result.counted = result.total = len(found)


def connections_of_hosts(facts, a, b):
    return (
        open_connections(facts, a, b)
        .group_by("host")
        .agg(
            workers=pl.col("worker").n_unique().cast(pl.Int64),
            sessions=pl.len().cast(pl.Int64),
            **ends_by_way(b, facts["run"]["duration_s"][0]),
        )
    )


def attempts_ended(attempts, place, a, b, length):
    """The attempts that ended in the window, with the number of the machine as at."""
    names = ("end", "session", "result", "kind", "category", "ran_s")
    ended = inside(attempts.select(names).drop_nulls("end"), a, b, length, "end")
    return ended.join(place, "session", maintain_order="left")


def ends_of_hosts(ended, names):
    """How many attempts ended at each machine, and how many of them failed."""
    at, failed = ended["at"].to_numpy(), (ended["result"] == "failed").to_numpy()
    again = (ended["kind"] == "recovery").to_numpy()
    counts = {
        "host": names,
        "attempts": np.bincount(at, minlength=len(names)),
        "failed": np.bincount(at[failed], minlength=len(names)),
        "failed_recovery": np.bincount(at[failed & again], minlength=len(names)),
    }
    return pl.DataFrame(counts, schema_overrides={"host": pl.String})


def slowness_of_hosts(ended, every, names):
    """The running time of the attempts of a machine, over what they take when each has the mean of its category on all
    machines.

    A category can have tasks of very different lengths.  Sums and means stay fair then, when each machine has some of
    both, and medians do not.  Less than five attempts say nothing about a machine.
    """
    good = lambda rows: rows.filter(pl.col("result") == "success").select("at", "category", run="ran_s")
    ran = good(ended).drop_nulls("run")
    rows = good(every).drop_nulls("run")
    kind, kinds = codes_and_words(rows["category"])
    means = np.bincount(kind, rows["run"].to_numpy(), len(kinds)) / np.maximum(
        np.bincount(kind, minlength=len(kinds)), 1
    )
    means = pl.DataFrame({"category": kinds, "usual": means}, schema_overrides={"category": pl.String})
    ran = ran.join(means, "category", "left", nulls_equal=True, maintain_order="left")
    at = ran["at"].to_numpy()
    spent, wanted = (np.bincount(at, ran[column].to_numpy(), len(names)) for column in ("run", "usual"))
    known = (np.bincount(at, minlength=len(names)) >= 5) & (wanted > 0)
    slowness = pl.Series(spent / np.where(known, wanted, 1.0)).set(pl.Series(~known), None)
    return pl.DataFrame({"host": names, "slowness": slowness}, schema_overrides={"host": pl.String})


def cores_of_hosts(result, facts, a, b):
    """The core seconds of each machine in the window."""
    machines, held = cores_by_host(result, facts)
    cells = held.cells(len(machines), whole_microseconds(np.array([a, b])))
    every, busy, lost, other = (one[:, 0] for one in cells)
    return machines.select("host").with_columns(
        core_s=pl.Series(every),
        lost_core_s=pl.Series(lost),
        used_core_s=pl.Series(np.maximum(busy - lost - other, 0)),
        other_core_s=pl.Series(other),
        idle_core_s=pl.Series(np.maximum(every - busy, 0)),
    )


def peer_transfers_of_hosts(facts, place, names, a, b):
    """What each machine sent to other workers, and what it got from them."""
    moved = facts["transfers"].select("route", "ended", "result", "bytes", "seconds", "source_session", "dest_session")
    moved = moved.filter((pl.col("route") == "worker to worker") & pl.col("ended").is_not_null())
    moved = inside(moved, a, b, facts["run"]["duration_s"][0], "ended")
    good = pl.col("result") == "ok"
    timed = good & (pl.col("seconds") > 0)
    speed = pl.col("bytes").filter(timed).sum() / pl.col("seconds").filter(timed).sum()
    sent = moved.join(place, left_on="source_session", right_on="session").group_by("at")
    sent = sent.agg(
        sent_bytes=pl.col("bytes").filter(good).sum(),
        sends_failed=pl.col("result").is_in(FAILED_TRANSFER).sum().cast(pl.Int64),
        send_speed=pl.when(timed.any()).then(speed),
    )
    received = moved.filter(good).join(place, left_on="dest_session", right_on="session").group_by("at")
    received = received.agg(received_bytes=pl.col("bytes").sum())
    hosts = pl.Series(names, dtype=pl.String)
    return [frame.with_columns(host=hosts[frame["at"]]).drop("at") for frame in (sent, received)]


@metric(
    "How full are the disks of the workers?",
    "Bytes of the copies at each worker over the disk it reported.  A step shows its highest moment for each worker.",
    ("replicas", "sessions"),
    {
        "main": {
            **BUCKET,
            "p50": ("fraction", "median of the workers with a disk size"),
            "p90": ("fraction", "90th percentile"),
            "max": ("fraction", "worker with the largest part in use"),
        },
        "fullest": {
            "session": ("id", "sessions.session"),
            "host": ("", "machine"),
            "time": ("s", "first step with its highest moment"),
            "share": ("fraction", "of its disk"),
            "disk_bytes": ("bytes", "disk it reported"),
        },
    },
    filters=("host",),
    first=AS_IT_IS,
)
def disk_use(result, facts, a, b):
    bounds, result.bucket_s = edges(a, b)
    length = facts["run"]["duration_s"][0]
    disks = (
        facts["sessions"]
        .filter(pl.col("disk_mb") > 0)
        .select("session", "host", "disk_mb", "connected", session_end="end")
    )
    n = len(bounds) - 1

    def make():
        r = (
            facts["replicas"]
            .select("session", "start", "end", "bytes")
            .filter(pl.col("session").is_in(disks["session"].implode()))
        )
        return RunningSums(
            r["session"].to_numpy(),
            r["start"].to_numpy(),
            r["end"].fill_null(length).to_numpy(),
            [r["bytes"].fill_null(0).to_numpy().astype(float)],
            length,
        )

    lines = result.once("disk", make)
    # Every worker is at 0 bytes before its first change and after its last one, so the running sum serves all of them
    grid = (
        disks.join(pl.DataFrame({"bucket": np.arange(n), "start": bounds[:-1], "stop": bounds[1:]}), how="cross")
        .filter((pl.col("connected") < pl.col("stop")) & (pl.col("session_end") > pl.col("start")))
        .sort("session", "bucket")
    )
    most = lines.highest(*(grid[c].to_numpy() for c in ("session", "start", "stop")))
    grid = grid.with_columns(share=pl.Series(most, dtype=pl.Float64) / (pl.col("disk_mb") * MB))
    table = grid.group_by("bucket").agg(
        p50=pl.col("share").median(), p90=pl.col("share").quantile(0.9, "linear"), max=pl.col("share").max()
    )
    every = pl.DataFrame({"bucket": np.arange(n), "start": bounds[:-1], "end": bounds[1:]})
    result.tables["main"] = every.join(table, "bucket", "left").sort("bucket").drop("bucket")
    top = (
        grid.sort("share", "session", "bucket", descending=[True, False, False])
        .unique("session", keep="first", maintain_order=True)
        .head(5)
    )
    result.tables["fullest"] = top.select(
        "session", "host", "share", time="start", disk_bytes=(pl.col("disk_mb") * MB).cast(pl.Int64)
    )
    result.counted, result.total = (
        grid["session"].n_unique(),
        clip(facts["sessions"].with_columns(x="connected", y="end"), a, b, "x", "y").height,
    )
    if result.total > result.counted:
        result.left_out.append([result.total - result.counted, "workers that did not report their disk"])


@metric(
    "How long did workers take to answer, and how long did the manager move files?",
    (
        "Heartbeat checks by the moment of the question.  Transfers of the manager that arrived count in the "
        "steps in which they ran."
    ),
    ("heartbeats", "transfers", "rounds"),
    {
        "main": {
            **BUCKET,
            "checks": ("checks", "sent"),
            "answer_p50_s": ("s", "median time to the next sign of life"),
            "answer_max_s": ("s", "longest"),
            "sending": ("fraction", "part of the step in which the manager sent files to workers"),
            "fetching": ("fraction", "part of the step in which it fetched results"),
        },
        "whole": {
            "answer_p50_s": ("s", "median of all answers"),
            "answer_max_s": ("s", "longest"),
            "sending": ("fraction", "part of the time range"),
            "fetching": ("fraction", "part of the time range"),
        },
        "rounds": {
            "time": ("s", "end of the reported period"),
            "longest_s": ("s", "longest round of the main loop"),
            "step": ("", "its longest step"),
            "step_s": ("s", "time of that step"),
        },
    },
    first=AS_IT_IS,
)
def manager(result, facts, a, b):
    bounds, result.bucket_s = edges(a, b)
    length = facts["run"]["duration_s"][0]
    checks = inside(facts["heartbeats"], a, b, length, "asked")
    checks = checks.with_columns(
        bucket=np.clip(np.searchsorted(bounds, checks["asked"].to_numpy(), side="right") - 1, 0, len(bounds) - 2),
        wait=pl.col("answered") - pl.col("asked"),
    )
    table = checks.group_by("bucket").agg(
        checks=pl.len().cast(pl.Int64), answer_p50_s=pl.col("wait").median(), answer_max_s=pl.col("wait").max()
    )
    main = (
        pl.DataFrame({"bucket": np.arange(len(bounds) - 1), "start": bounds[:-1], "end": bounds[1:]})
        .join(table, "bucket", "left")
        .sort("bucket")
        .drop("bucket")
    )

    def make():
        done = facts["transfers"].filter(
            pl.col("purpose").is_in(["needed", "result"])
            & pl.col("route").str.contains("manager")
            & pl.col("started").is_not_null()
            & pl.col("ended").is_not_null()
            & (pl.col("result") == "ok")
        )
        # The seconds that the manager measured are finer than the time stamps, and its transfers never overlap
        rows = done.with_columns(end=pl.max_horizontal("ended", pl.col("started") + pl.col("seconds").fill_null(0)))
        at, value = lines_of(
            {
                name: rows.filter(pl.col("route") == route)
                for name, route in (("sending", "manager to worker"), ("fetching", "worker to manager"))
            },
            "started",
        )
        # It does one thing at a time, so where the clock of the log puts more into one moment both together are all of
        # it
        every = (
            np.maximum(sum(line for line in value.values() if line is not None), 1.0)
            if any(line is not None for line in value.values())
            else 1.0
        )
        return at, {name: None if line is None else line / every for name, line in value.items()}

    whole = {}
    for name, (mean, _, _) in in_buckets(
        result.once("manager", make), bounds, {name: [name] for name in ("sending", "fetching")}
    ).items():
        main = main.with_columns(pl.Series(name, mean))
        whole[name] = float((mean * np.diff(bounds)).sum() / max(b - a, 1e-12))
    result.tables["main"] = main.with_columns(pl.col("checks").fill_null(0))
    result.tables["whole"] = pl.DataFrame(
        {
            "answer_p50_s": [checks["wait"].median()],
            "answer_max_s": [checks["wait"].max()],
            **{name: [value] for name, value in whole.items()},
        },
        schema_overrides={"answer_p50_s": pl.Float64, "answer_max_s": pl.Float64},
    )
    result.tables["rounds"] = inside(facts["rounds"].filter(pl.col("session").is_null()), a, b, length, "time").select(
        "time", "longest_s", "step", "step_s"
    )
    result.counted = result.total = len(checks)
    if silent := checks["answered"].null_count():
        result.left_out.append([silent, "checks that never got an answer"])


# ----------------------------------------------------------------------------------------------- idle cores

IDLE = {
    "no task waited": "no waiting task asked for them, and the worker had a task or a library",
    "never used": "no waiting task asked for them, and the worker never got a task or a library",
    "tasks waited": "the tasks that waited at the same time asked for them",
}


@metric(
    "What was the state of the run while cores were idle?",
    (
        "Idle cores by the state at that time, as the mean over each step with the lowest and highest "
        "value, and their core time.  Each idle core has one state, and tasks that waited count first.  So "
        "the cores of workers that never got a task are in two of the states."
    ),
    ("core_ledger", "cluster", "sessions"),
    {
        **level_columns(
            "cores", ", ".join(f"{name} when {what}" for name, what in IDLE.items()) + ", idle for all of them"
        ),
        "time": {
            "state": ("", "as series in main"),
            "core_s": ("core s", "idle core time"),
            "share": ("fraction", "part of the idle core time"),
            "of_all": ("fraction", "part of all connected core time"),
        },
    },
    filters=("host",),
    first=AS_IT_IS,
)
def idle_states(result, facts, a, b):
    def make():
        never = facts["sessions"].filter(NEVER_USED)["session"].implode()
        idle = (
            facts["core_ledger"]
            .filter(pl.col("state") == "idle")
            .select("start", "end", "cores", never=pl.col("session").is_in(never))
        )
        at, lines = lines_of(
            {"never used": idle.filter("never"), "rest": idle.filter(~pl.col("never"))}, weight="cores"
        )
        # For a part of the idle cores tasks were waiting, and it changes with every row of the table cluster
        time, fill = facts["cluster"]["time"].to_numpy(), facts["cluster"]["fill_s"].to_numpy()
        part = np.append(np.diff(fill) / np.maximum(np.diff(time), 1e-9), 0.0).clip(0, 1) if len(time) else np.zeros(1)
        every = np.union1d(at, time)
        place = np.searchsorted(at, every, side="right") - 1
        value = {
            name: np.where(place >= 0, line[np.maximum(place, 0)], 0.0) if line is not None else np.zeros(len(every))
            for name, line in lines.items()
        }
        part = part[np.maximum(np.searchsorted(time, every, side="right") - 1, 0)]
        never, rest = value["never used"], value["rest"]
        return every, {
            "never used": never * (1 - part),
            "tasks waited": (never + rest) * part,
            "no task waited": rest * (1 - part),
        }

    at, lines = result.once("idle states", make)
    bounds, result.bucket_s = edges(a, b)
    show_levels(result, in_buckets((at, lines), bounds, {**{name: [name] for name in IDLE}, "idle": IDLE}), bounds)
    core_s = (
        result.tables["whole"]
        .filter(pl.col("series") != "idle")
        .select(state="series", core_s=pl.col("mean") * (b - a))
    )
    idle, every = core_s["core_s"].sum(), core_rows(ledger(result, facts), facts, a, b)["core_s"].sum()
    result.tables["time"] = core_s.with_columns(
        share=pl.col("core_s") / idle if idle else pl.lit(None, pl.Float64),
        of_all=pl.col("core_s") / every if every else pl.lit(None, pl.Float64),
    )
    result.counted = result.total = clip(facts["sessions"].with_columns(x="connected", y="end"), a, b, "x", "y").height


# ----------------------------------------------------------------------------------------------- machines over time

ORDERS = {
    "first": "by the first worker of the run",
    "name": "by name",
    "lost": "by the core time in attempts without success, the most first",
}


@metric(
    "Which machines were busy, idle, or gone, and where did attempts end without success?",
    (
        "Core time of each machine in each step.  A row has no cell for a step in which it had no "
        "worker.  The order of the rows is that of the whole run, so it does not change with the time range."
    ),
    ("core_ledger", "sessions", "attempts"),
    {
        "main": {
            "row": ("", "rows.row"),
            "bucket": ("", "times.bucket"),
            "cores": ("cores", "connected, mean over the step"),
            "busy": ("fraction", "part of the connected core time held by attempts"),
            "lost": ("fraction", "part held by attempts without success"),
            "sessions": ("sessions", "open in the step"),
            "failed": ("attempts", "failed in the step"),
        },
        "times": {"bucket": ("", "number"), **BUCKET},
        "rows": {
            "row": ("", "number from the top"),
            "machines": ("machines", "in this row"),
            "first": ("", "its machine, or the first of them"),
            "last": ("", "the last of them"),
            "sessions": ("sessions", "connections in the whole run"),
            "lost_core_s": ("core s", "in attempts without success, whole run"),
        },
    },
    params={
        "order": ("first", ", ".join(f"{name} {how}" for name, how in ORDERS.items())),
        "most": (300, "rows.  With more machines than that, neighbours share a row"),
    },
    filters=("host",),
    first=(({"order": "first"}, {}),),
)
def machine_map(result, facts, a, b, order, most):
    if order not in ORDERS or most < 1:
        raise ValueError(f"machine_map has no order {order} with {most} rows")
    length = facts["run"]["duration_s"][0]

    hosts, cores = cores_by_host(result, facts)

    def make():
        n = len(hosts)
        lost = cores.cells(n, np.array([0.0, length]))[2][:, 0] if n else np.zeros(0)
        about = hosts.with_columns(lost_core_s=pl.Series(lost, dtype=pl.Float64))
        if order == "name":
            about = about[sorted(range(n), key=lambda i: natural(hosts["host"][i]))]
        elif order == "lost":
            about = about.sort("lost_core_s", "place", descending=[True, False])
        each = -(-n // most) or 1
        about = about.with_row_index("row").with_columns((pl.col("row") // each).cast(pl.Int64))
        place = about.select("host", "row")
        at = lambda frame: frame.join(place, "host", "left")["row"].to_numpy()
        sessions = facts["sessions"].select("session", "host", "connected", "end")
        bad = (
            facts["attempts"]
            .filter((pl.col("result") == "failed") & pl.col("end").is_not_null())
            .select("session", "end")
            .join(sessions.select("session", "host"), "session")
        )
        ends = [
            np.sort(cores.key(at(frame), frame[column].to_numpy()))
            for frame, column in ((sessions, "connected"), (sessions, "end"), (bad, "end"))
        ]
        rows = (
            about.group_by("row")
            .agg(
                machines=pl.len().cast(pl.Int64),
                first=pl.col("host").first(),
                last=pl.col("host").last(),
                sessions=pl.col("sessions").sum(),
                lost_core_s=pl.col("lost_core_s").sum(),
            )
            .sort("row")
        )
        return rows, ends, about["place"].to_numpy(), np.arange(0, n, each)

    about, (came, went, failed), places, firsts = result.once(f"machine map {order} {most}", make)
    bounds, result.bucket_s = edges(a, b)
    bounds = whole_microseconds(bounds)
    whole, used, lost = (
        np.add.reduceat(cells[places], firsts) if len(firsts) else cells
        for cells in cores.cells(len(hosts), bounds)[:3]
    )
    key = cores.key(np.arange(len(about))[:, None], bounds[None, :]).ravel()
    before = lambda keys, side: np.searchsorted(keys, key, side=side).reshape(len(about), len(bounds))
    # As many connections have begun as have ended in all rows above, so the difference is that of the row alone
    there = before(came, "left")[:, 1:] - before(went, "right")[:, :-1]
    bad = before(failed, "left")
    if b >= length and len(bounds):
        bad[:, -1] = before(failed, "right")[:, -1]
    bad = np.diff(bad, axis=1)
    row, bucket = np.nonzero((there > 0) | (bad > 0))
    core_s, span = whole[row, bucket], np.maximum(np.diff(bounds), 1e-12)
    part = lambda cells: (
        pl.Series(np.where(core_s > 0, np.round(cells[row, bucket] / np.maximum(core_s, 1e-12), 4), np.nan))
        .fill_nan(None)
        .clip(0, 1)
    )
    result.tables["main"] = pl.DataFrame(
        {
            "row": row,
            "bucket": bucket,
            "cores": np.round(core_s / span[bucket], 3),
            "busy": part(used),
            "lost": part(lost),
            "sessions": there[row, bucket],
            "failed": bad[row, bucket],
        }
    )
    result.tables["times"] = pl.DataFrame(
        {"bucket": np.arange(len(bounds) - 1), "start": bounds[:-1], "end": bounds[1:]}
    )
    result.tables["rows"] = about
    result.counted = result.total = len(hosts)


AT_A_WORKER = {
    "running": ("attempts", "attempts that ran there"),
    "retrieval": ("attempts", "finished attempts whose result the manager had not taken"),
    "incoming": ("transfers", "transfers to the worker"),
    "outgoing": ("transfers", "transfers from the worker"),
    "cached": ("bytes", "size of the copies in its cache"),
}


def at_workers(facts, what):
    """What was at a connection from a start to an end, with its weight."""
    length = facts["run"]["duration_s"][0]
    if what in ("running", "retrieval"):
        return stages(facts).filter(pl.col("stage") == what).select("session", "start", "end", weight=1.0)
    if what == "cached":
        size = pl.col("bytes").fill_null(0).cast(pl.Float64)
        return facts["replicas"].select("session", "start", pl.col("end").fill_null(length), weight=size)
    session = "dest_session" if what == "incoming" else "source_session"
    return (
        facts["transfers"]
        .select(
            session=session,
            start=pl.coalesce("started", "requested"),
            end=pl.col("ended").fill_null(length),
            weight=1.0,
        )
        .filter(pl.col("session").is_not_null() & (pl.col("end") > pl.col("start")))
    )


@metric(
    "What was at each worker?",
    (
        "One quantity for each worker in each step, for attempts of workflow and recovery tasks.  The rows are in the "
        "order of the first connection, which does not change with the time range.  A row has no cell "
        "for a step in which it was not connected.  A transfer counts from the start of the fetch, or from its "
        "request when the log has no start, to its end."
    ),
    ("attempts", "transfers", "replicas", "sessions"),
    {
        "main": {
            "row": ("", "rows.row"),
            "bucket": ("", "times.bucket"),
            "mean": ("same", "mean over the step, for all workers of the row together"),
            "high": ("same", "highest value in the step"),
        },
        "times": {"bucket": ("", "number"), **BUCKET},
        "rows": {
            "row": ("", "number from the top"),
            "workers": ("workers", "in this row"),
            "first": ("id", "workers.worker, or the first of them"),
            "last": ("id", "the last of them"),
            "host": ("", "machine of the first one"),
            "sessions": ("sessions", "connections in the whole run"),
        },
        "whole": {
            "mean": ("same", "largest mean of a cell"),
            "high": ("same", "highest value of a cell"),
        },
    },
    params={
        "what": ("running", ", ".join(f"{k} in {unit} is the {how}" for k, (unit, how) in AT_A_WORKER.items())),
        "most": (300, "rows.  With more workers than that, neighbours share a row"),
    },
    filters=("host",),
    first=tuple(({"what": what}, {}) for what in AT_A_WORKER),
)
def worker_map(result, facts, a, b, what, most):
    if what not in AT_A_WORKER or most < 1:
        raise ValueError(f"worker_map has no {what} with {most} rows")
    length = facts["run"]["duration_s"][0]

    def make():
        sessions = facts["sessions"].select("session", "worker", "host", "connected", "end")
        each_worker = (
            sessions.sort("connected", "session")
            .group_by("worker", maintain_order=True)
            .agg(pl.col("host").first(), sessions=pl.len().cast(pl.Int64))
        )
        each = -(-len(each_worker) // most) or 1
        each_worker = each_worker.with_row_index("row").with_columns(pl.col("row").cast(pl.Int64) // each)
        place = sessions.join(each_worker.select("worker", "row"), "worker")
        sums = lambda rows, weight: RunningSums(
            *(rows[c].to_numpy() for c in ("row", "start", "end")), [rows[weight].to_numpy()], length
        )
        there = place.select("row", start="connected", end="end", weight=1.0)
        rows = at_workers(facts, what).join(place.select("session", "row"), "session")
        about = (
            each_worker.group_by("row")
            .agg(
                workers=pl.len().cast(pl.Int64),
                first=pl.col("worker").first(),
                last=pl.col("worker").last(),
                host=pl.col("host").first(),
                sessions=pl.col("sessions").sum(),
            )
            .sort("row")
        )
        return about, sums(there, "weight"), sums(rows, "weight"), rows.select("start", "end")

    about, there, lines, rows = result.once(f"worker map {what} {most}", make)
    bounds, result.bucket_s = edges(a, b)
    bounds = whole_microseconds(bounds)
    row, bucket = np.nonzero(there.cells(len(about), bounds)[0] > 0)
    span = np.maximum(np.diff(bounds), 1e-12)
    mean = lines.cells(len(about), bounds)[0][row, bucket] / span[bucket]
    main = pl.DataFrame(
        {
            "row": row,
            "bucket": bucket,
            "mean": np.round(mean, 4),
            "high": lines.highest(row, bounds[:-1][bucket], bounds[1:][bucket]),
        }
    )
    result.tables["main"], result.tables["rows"] = main, about
    result.tables["whole"] = main.select(pl.col("mean").max(), pl.col("high").max())
    result.tables["times"] = pl.DataFrame(
        {"bucket": np.arange(len(bounds) - 1), "start": bounds[:-1], "end": bounds[1:]}
    )
    result.counted = result.total = len(overlapping(rows, a, b))


# ------------------------------------------------------------------------------------- connections and what they
# offered


@metric(
    "Which workers connect again and again?",
    (
        "Workers with a connection that was open in the time range, with those connections.  A worker is one "
        "process, which keeps its id when it connects again."
    ),
    ("sessions", "workers"),
    {
        "main": {
            "worker": ("id", "workers.worker"),
            "host": ("", "machine"),
            "sessions": ("sessions", "connections"),
            **WAYS,
            "attempts": ("attempts", "sent to it"),
            "stayed_p50_s": ("s", "median length of its connections"),
            "away_p50_s": ("s", "median time until it was back"),
            "connected": ("fraction", "part of the time from its first to its last moment with a connection"),
            "first_line": ("line", "line of its first connection"),
        },
        "whole": {
            "workers": ("workers", "worker processes"),
            "again": ("workers", "of these, with more than one connection"),
            "sessions": ("sessions", "connections"),
            **WAYS,
            "most": ("sessions", "most connections of one worker"),
            "stayed_p50_s": ("s", "median length of a connection"),
            "away_p50_s": ("s", "median time until a worker was back"),
        },
    },
    params={"rows": (50, "rows of the table main, the workers with the most connections first")},
    filters=("host",),
)
def reconnects(result, facts, a, b, rows):
    s = (
        open_connections(facts, a, b)
        .sort("worker", "connected")
        .with_columns(
            stay=pl.col("end") - pl.col("connected"),
            away=(pl.col("connected") - pl.col("end").shift(1).over("worker")).clip(0),
        )
    )
    span = pl.col("end").max() - pl.col("connected").min()
    each = (
        s.group_by("worker")
        .agg(
            pl.col("host").first(),
            pl.col("attempts").sum(),
            sessions=pl.len().cast(pl.Int64),
            **ends_by_way(b, facts["run"]["duration_s"][0]),
            stayed_p50_s=pl.col("stay").median(),
            away_p50_s=pl.col("away").median(),
            connected=pl.when(span > 0).then((pl.col("stay").sum() / span).clip(0, 1)),
            first_line=pl.col("connected_line").min(),
        )
        .sort("sessions", "worker", descending=[True, False])
    )
    result.tables["main"] = each.head(rows)
    result.tables["whole"] = pl.DataFrame(
        {
            "workers": [len(each)],
            "again": [int((each["sessions"] > 1).sum())],
            "sessions": [len(s)],
            **{way: [int(each[way].sum())] for way in WAYS},
            "most": [each["sessions"].max() or 0],
            "stayed_p50_s": [s["stay"].median()],
            "away_p50_s": [s["away"].median()],
        },
        schema_overrides={"stayed_p50_s": pl.Float64, "away_p50_s": pl.Float64},
    )
    result.counted = result.total = len(each)


@metric(
    "What did the workers offer, and what did the attempts get of it?",
    (
        "Resources over time, for connections and for attempts inside the time range.  An attempt has its share "
        "from its dispatch until its end."
    ),
    ("sessions", "attempts", "tasks", "core_ledger", "cluster"),
    {
        "main": {
            "resource": ("", "cores, memory, disk, GPUs"),
            "unit": ("", "cores, bytes or GPUs"),
            "offered": ("unit", "mean over the time"),
            "given": ("unit", "mean over the time, null when the log does not say it"),
            "share": ("fraction", "given over offered"),
            "most": ("unit", "most offered at once"),
            "sessions": ("sessions", "connections that had some"),
            "attempts": ("attempts", "that were given some"),
        },
        "never": {
            "sessions": ("sessions", "connections that never got a task or a library"),
            "of": ("sessions", "all connections"),
            "core_s": ("core s", "their core time"),
            "share": ("fraction", "part of all connected core time"),
            "stayed_p50_s": ("s", "median length of these connections"),
            "first_line": ("line", "line of the first of them"),
        },
    },
    filters=("host",),
    first=AS_IT_IS,
)
def resources(result, facts, a, b):
    length = facts["run"]["duration_s"][0]
    s = facts["sessions"]
    names = {"cores": ("cores", 1), "memory": ("memory_mb", MB), "disk": ("disk_mb", MB), "GPUs": ("gpus", 1)}

    def make():
        there = s.select("session", stop="end")
        given = (
            facts["attempts"]
            .select("session", "end", "cores", "memory_mb", "disk_mb", "gpus", start="dispatched")
            .join(there, "session")
            .with_columns(end=pl.min_horizontal(pl.col("end").fill_null(length), "stop"))
        )
        out = {}
        for name, (column, _) in names.items():
            offer = s.filter(pl.col(column) > 0).select("end", column, start="connected")
            use = given.filter(pl.col(column) > 0).select("start", "end", column)
            out[name] = (
                offer.select("start", "end"),
                use.select("start", "end"),
                lines_of({"offered": offer}, weight=column),
                lines_of({"given": use}, weight=column),
            )
        return out

    here = open_connections(facts, a, b)
    lines, span = result.once("resources", make), np.array([a, b])
    calls = facts["tasks"]["library"].is_not_null().any()
    rows = core_rows(ledger(result, facts), facts, a, b)
    every, idle = rows["core_s"].sum(), rows.filter(pl.col("use") == "idle")["core_s"].sum()
    out = []
    for name, (_, unit) in names.items():
        offer, use, offered, given = lines[name]
        (mean, _, high), (got, _, _) = (
            in_buckets(offered, span, {"offered": ["offered"]})["offered"],
            in_buckets(given, span, {"given": ["given"]})["given"],
        )
        mean, high, got, asked = (
            float(mean[0]) * unit,
            float(high[0]) * unit,
            float(got[0]) * unit,
            len(overlapping(use, a, b)),
        )
        if name == "cores":  # the ledger knows when a worker said how many it has, and the cores of a function call
            mean, got = every / max(b - a, 1e-12), (every - idle) / max(b - a, 1e-12)
        # A function call has no memory and no disk of its own, since its library has them and the log does not say how
        # much
        unknown = calls and not asked and name in ("memory", "disk")
        out.append(
            {
                "resource": name,
                "unit": {"cores": "cores", "GPUs": "GPUs"}.get(name, "bytes"),
                "offered": mean,
                "given": None if unknown else got,
                "share": None if unknown or not mean else min(got / mean, 1.0),
                "most": high,
                "sessions": len(here.filter(pl.col(names[name][0]) > 0)),
                "attempts": asked,
            }
        )
    result.tables["main"] = pl.DataFrame(out, schema_overrides={"given": pl.Float64, "share": pl.Float64})
    never = here.filter(NEVER_USED)
    core_s = rows.filter(pl.col("session").is_in(never["session"].implode()))["core_s"].sum()
    result.tables["never"] = pl.DataFrame(
        {
            "sessions": [len(never)],
            "of": [len(here)],
            "core_s": [float(core_s)],
            "share": [core_s / every if every else None],
            "stayed_p50_s": [(never["end"] - never["connected"]).median()],
            "first_line": [never["connected_line"].min()],
        },
        schema_overrides={"share": pl.Float64, "stayed_p50_s": pl.Float64, "first_line": pl.Int64},
    )
    result.counted = result.total = len(here)
