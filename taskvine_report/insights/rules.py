"""Rules that point at what is unusual in a run.  A rule that does not have enough evidence says nothing.

A rule states what the log shows and never why it is so.  It returns None when it counted nothing, a sentence with
the number and the limit when it counted something and stayed below its limit, or a dict with
    title       a fact, which can have numbers
    text        one sentence with at most three numbers
    details     more facts, each a sentence, that are shown on demand
    cost_core_s the core time that it touches.  For attempts without success it is the same as in the charts, so the
    time in which one waits for the manager is not part of it
    start, end  the time it covers
    lines       lines of the log that show it
    page, card  where to look, and view for what has to be chosen there
    table, where    the rows of a list that it is about, or no table when no filter picks them
    share, share_of  a part of something else than the core time, when that says more
The first line of each rule is what it looks for, in words that fit every run.  The thresholds stand at the top of each
rule.
"""

import numpy as np
import polars as pl

from ..arrays import numbers
from ..cache import make_once
from ..facts.schema import REASONS
from ..formatting import ENDS, count, duration, listed, often, part_of, percent, size, some, times, within
from ..metrics import compute, compute_without_checks
from ..metrics.data import FAILED_TRANSFER, cause
from ..metrics.whole_run import FEWEST_FOR_A_TAIL, how_failed, how_many
from ..metrics.workers import SAME_MOMENT, gone_at_once, lost_together

RULES = {}
SHORT_RUN = 300  # seconds.  In a shorter run, idle cores at the start and the end are normal


def rule(function):
    RULES[function.__name__] = function
    return function


class RunNumbers:
    """The fact tables with the numbers that several rules need."""

    def __init__(self, facts, path):
        self.facts, self.path = facts, path

        self.run = facts["run"].row(0, named=True)
        self.length = self.run["duration_s"]
        core_time = compute_without_checks(facts, "core_time").tables["main"]
        self.use = {row["use"]: row for row in core_time.iter_rows(named=True)}
        self.core_s = sum(row["core_s"] for row in self.use.values())
        self.ledger = facts["core_ledger"].select(
            "session", "attempt", "state", core_s=(pl.col("end") - pl.col("start")) * pl.col("cores")
        )
        lost = (
            facts["core_ledger"]
            .select((pl.col("state") != "retrieving") & (pl.col("result") == "failed"))
            .to_series()
            .fill_null(False)
            .to_numpy()
        )
        attempt, core_s = numbers(self.ledger["attempt"]), self.ledger["core_s"].to_numpy()
        self.held, self.lost = (
            self.by_attempt(attempt[rows], core_s[rows]) for rows in (attempt >= 0, lost & (attempt >= 0))
        )
        self.workflow = facts["tasks"].filter(pl.col("kind") == "workflow")

    @staticmethod
    def by_attempt(attempt, core_s):
        """The sum for each attempt that has a row.  Attempts are numbered from 0, so a sum has its place."""
        known = np.flatnonzero(np.bincount(attempt))
        return pl.DataFrame(
            {"attempt": known, "core_s": np.bincount(attempt, weights=core_s)[known] if len(known) else np.zeros(0)}
        )

    def cost(self, attempts):
        """The core time that these attempts lost, counted as in the charts."""
        return attempts.select("attempt").join(self.lost, "attempt")["core_s"].sum() or 0.0


def below(fact, limit):
    """What a rule counted when that is no finding, with the number from which on it is one."""
    return f"{fact}. It stands out from {limit} on."


# What the share of a finding is of, when it has no core time.  Machines go by name on all pages, and one machine can
# have several names.  Workers reach each other by address, so these rules compare addresses and say so
PEER_TRANSFERS = "transfers between addresses"


def lines(frame, column, most=3):
    return frame[column].drop_nulls().sort().head(most).to_list()


@rule
def peer_transfers_fail(s):
    """Transfers between different addresses that failed."""
    least, share = 20, 0.1
    peers = (
        s.facts["transfers"]
        .select("route", "same_machine", "requested", "ended", "result", "error", "line", "end_line")
        .filter((pl.col("route") == "worker to worker") & ~pl.col("same_machine") & pl.col("ended").is_not_null())
    )
    bad = peers.filter(pl.col("result").is_in(FAILED_TRANSFER)).sort("line")
    if not len(bad):
        return None
    if len(bad) < least or len(bad) < share * len(peers):
        return below(
            f"{part_of(len(bad), len(peers), 'transfer')} failed",
            f"{least} failed transfers and {percent(share, 1)} of all",
        )
    why = pl.when(pl.col("result") == "worker left").then(pl.lit("the end of a connection")).otherwise(cause())
    kinds = bad.group_by(why.alias("cause")).len().sort("len", "cause", descending=[True, False]).rows()
    good = len(peers.filter(pl.col("result") == "ok"))
    main, most = kinds[0]
    text = (
        f"{part_of(len(bad), len(peers), 'transfer')} failed, "
        f"{'all' if most == len(bad) else count(most)} of them with {main}."
    )
    details = []
    if len(kinds) > 1:
        details.append(f"The others failed with {listed([f'{name}, {often(n)}' for name, n in kinds[1:]])}.")
    near = (
        s.facts["transfers"]
        .select("route", "same_machine", "result", "source_session", "dest_session")
        .filter((pl.col("route") == "worker to worker") & pl.col("same_machine"))
    )
    if len(near):
        worked = len(near.filter(pl.col("result") == "ok"))
        details.append(f"Between workers with the same address {count(worked)} of {count(len(near))} worked.")
        hosts = s.facts["sessions"].select("session", "host")
        names = (
            near.select("source_session", "dest_session")
            .unique()
            .join(hosts.rename({"session": "source_session", "host": "a"}), "source_session")
            .join(hosts.rename({"session": "dest_session", "host": "b"}), "dest_session")
        )
        if len(names) and (names["a"] != names["b"]).all():
            details.append("These workers had different names of machines all the same.")
    return dict(
        title=f"{percent(len(bad), len(peers))} of the transfers between different addresses failed"
        if good
        else "No transfer between different addresses worked",
        text=text,
        details=details,
        cost_core_s=0.0,
        share=len(bad) / len(peers) if good else 1.0,
        share_of=PEER_TRANSFERS,
        start=bad["requested"].min(),
        end=bad["ended"].max(),
        lines=lines(bad, "end_line"),
        page="data",
        card="failures",
        table="transfers",
        where={"route": ["worker to worker"], "same_machine": [False], "result": FAILED_TRANSFER},
    )


@rule
def checkpoints_fail(s):
    """Requests for a checkpoint that failed."""
    least, share = 20, 0.1
    asked = (
        s.facts["transfers"]
        .select("purpose", "file", "requested", "ended", "result", "end_line")
        .filter((pl.col("purpose") == "checkpoint") & pl.col("ended").is_not_null())
    )
    bad = asked.filter(pl.col("result").is_in(FAILED_TRANSFER))
    if not len(bad):
        return None
    title = f"{part_of(len(bad), len(asked), 'request')} for a checkpoint failed"
    if len(bad) < least or len(bad) < share * len(asked):
        return below(title, f"{least} requests and {percent(share, 1)} of all")
    # Files are numbered from 0, and there can be millions of requests, which numpy counts in no time
    files = len(s.facts["files"])
    times_asked = np.bincount(bad["file"].drop_nulls(), minlength=files)
    stored = np.bincount(asked.filter(pl.col("result") == "ok")["file"].drop_nulls(), minlength=files)
    wanted, late = int((times_asked > 0).sum()), int(((times_asked > 0) & (stored > 0)).sum())
    return dict(
        title=title,
        text=(
            f"They were for {some(wanted, 'file')}, and the manager asked for one of these "
            f"{often(int(times_asked.max()))} without getting it."
        ),
        details=[
            "The manager asks again for a file that it did not get, and each time counts here.",
            f"{part_of(late, wanted, 'file')} {'was' if late == 1 else 'were'} stored by another request.",
        ],
        cost_core_s=0.0,
        share=len(bad) / len(asked),
        share_of="requests for a checkpoint",
        start=bad["requested"].min(),
        end=bad["ended"].max(),
        lines=lines(bad, "end_line"),
        page="data",
        card="routes",
        table="transfers",
        where={"purpose": ["checkpoint"], "result": FAILED_TRANSFER},
    )


@rule
def workers_gone_at_once(s):
    """Moments when at least half of the workers were gone at once while tasks were left."""
    least, share = 5, 0.5
    moments = gone_at_once(s.facts)
    if not len(moments):
        return None
    gone, of, time, last = moments.sort(pl.col("gone") / pl.col("of"), "gone", descending=True).row(0)
    limit = f"{least} workers and {percent(share, 1)}"
    if gone < least or gone < share * of:
        return below(f"At most {count(gone)} of {some(of, 'worker')} were gone within {duration(SAME_MOMENT)}", limit)
    sessions = s.facts["sessions"]
    these = sessions.filter(pl.col("left").is_between(time, last) & (pl.col("connected") < time))
    after = sessions.filter(pl.col("connected") > time)["connected"].min()
    came = (
        "no worker connected after that" if after is None else f"the next one connected {duration(after - time)} later"
    )
    span = within(duration(last - time)) if last > time else "at the same moment"
    times_in_all = len(moments.filter((pl.col("gone") >= least) & (pl.col("gone") >= share * pl.col("of"))))
    ended = these.filter(pl.col("left_reason").is_not_null())
    machines = ended["host"].n_unique()
    where = f" on {some(machines, 'machine')}" if machines < gone == of else ""
    hit = s.facts["attempts"].filter(
        (pl.col("reason") == "worker lost") & pl.col("session").is_in(these["session"].implode())
    )
    reasons = these.group_by("left_reason").len().sort("len", "left_reason", descending=[True, False]).rows()
    says = [f"{count(n)} {'was' if n == 1 else 'were'} {ENDED_WORDS[name]}" for name, n in reasons]
    details = [f"Of these connections, {listed(says, len(says))}."]
    if times_in_all > 1:
        details.append(
            f"At each of the {count(times_in_all)} moments at least half of the connected workers were gone within "
            f"{duration(SAME_MOMENT)}."
        )
    if len(hit):
        details.append(f"{some(len(hit), 'attempt')} {'was' if len(hit) == 1 else 'were'} at these workers.")
    return dict(
        title=f"{part_of(gone, of, 'worker')}{where} connected at one moment were gone {span}"
        + (f", one of {count(times_in_all)} such moments" if times_in_all > 1 else ""),
        text=f"This was at {duration(time)}, and {came}.",
        moments=[time],
        details=details,
        cost_core_s=s.cost(hit),
        share=gone / of,
        share_of="connected workers",
        start=time,
        end=last,
        lines=lines(these, "left_line"),
        page="workers",
        card="joins",
        table=None,
        where={},
    )


def lost_as(column):
    """Whether a connection was lost, while the manager read from the worker or sent a task to it."""
    return pl.col(column).is_in(ENDS["lost"])


@rule
def workers_lost(s):
    """Worker connections that were lost."""
    least, share = 10, 0.02
    lost = s.facts["attempts"].filter((pl.col("reason") == "worker lost") & lost_as("detail"))
    cost = s.cost(lost)
    gone = s.facts["sessions"].filter(lost_as("left_reason"))
    if not len(gone):
        return None
    if len(lost) < least or cost < share * s.core_s:
        return below(
            f"{some(len(gone), 'connection')} {'was' if len(gone) == 1 else 'were'} lost "
            f"with {some(len(lost), 'attempt')} and {percent(cost, s.core_s)} of the core time",
            f"{least} attempts and {percent(share, 1)} of the core time",
        )
    groups = lost_together(s.facts)
    mine, others = (
        lost.filter(pl.col("kind") == "workflow"),
        s.facts["attempts"].filter((pl.col("reason") == "worker lost") & ~lost_as("detail").fill_null(False)),
    )
    again, used = len(lost) - len(mine), len(gone.filter(pl.col("attempts") > 0))
    text = (
        f"{some(len(mine), 'attempt')}"
        + (f" and {some(again, 'recovery attempt')}" if again else "")
        + f" {'was' if len(lost) == 1 else 'were'} at these workers when the connection ended."
    )
    details = [f"{part_of(used, len(gone), 'lost connection')} had run a task."]
    if len(others):
        more = len(others.filter(pl.col("kind") == "workflow"))
        parts = [some(more, "more attempt")] if more else []
        parts += [some(len(others) - more, "more recovery attempt")] if more < len(others) else []
        details.append(
            f"{listed(parts)} {'was' if len(others) == 1 else 'were'} on workers whose connection ended in another way."
        )
    if len(groups):
        details.append(
            f"All connections of a machine were lost within 10 s of each other {often(len(groups))}, "
            f"{some(groups['sessions'].sum(), 'connection')} in total."
        )
        host, n = groups.group_by("host").len().sort("len", "host", descending=[True, False]).row(0)
        if n > 1:
            details.append(f"The machine with the most of these is {host}, {often(n)}.")
    evidence = lines(groups, "first_line") if len(groups) else lines(gone, "left_line")
    return dict(
        title=f"{some(len(gone), 'worker connection')} {'was' if len(gone) == 1 else 'were'} lost",
        text=text,
        details=details,
        cost_core_s=cost,
        start=gone["left"].min(),
        end=gone["left"].max(),
        lines=evidence,
        page="workers",
        card="together" if len(groups) else "joins",
        table="sessions",
        where={"left_reason": ENDS["lost"]},
    )


# How a connection ended, as the end of a sentence about some of them
ENDED_WORDS = {
    "lost": "lost",
    "no heartbeat": "ended without a sign of life from the worker",
    "send failed": "lost while the manager sent a task",
    "bad message": "ended after a message that the manager could not read",
    "kicked": "closed by the manager after repeated failed transfers",
    "keeps failing": "closed by the manager after the worker had given tasks back",
    "too slow": "closed by the manager for the run time of a task",
    "evicted": "closed by the manager on purpose",
    "rejected": "turned away by the manager at the beginning",
    "turned away": "turned away by the manager when max-workers was reached",
    "released": "ended when the manager told the worker to disconnect",
    "idle exit": "ended when the worker asked to leave after a time without tasks",
    "vacated": "ended by the worker after a signal",
    "disk full": "ended by the worker, which used more disk than it offered",
    "memory full": "ended by the worker, which used more memory than it offered",
    "disk error": "ended by the worker, whose disk was smaller than it offered",
    "wall time": "ended by the worker at the end of its time",
    "unknown": "ended without a reason in the log",
}


@rule
def workers_reconnect(s):
    """Workers that connected again and again."""
    least, ratio = 20, 5
    known = s.facts["sessions"].join(s.facts["workers"].filter(pl.col("name").is_not_null()).select("worker"), "worker")
    workers = known["worker"].n_unique()
    if len(known) == workers:
        return None
    if len(known) < least or len(known) < ratio * workers:
        return below(
            f"{some(workers, 'worker')} connected {often(len(known))}",
            f"{least} connections and {ratio} for each worker",
        )
    left = known.filter(pl.col("left").is_not_null())
    reasons = left.group_by("left_reason").len().sort("len", "left_reason", descending=[True, False]).rows()
    says = [f"{count(n)} {'was' if n == 1 else 'were'} {ENDED_WORDS[name]}" for name, n in reasons]
    text, details = "All of these connections were open when the log ended.", []
    if says:
        text = f"{says[0].replace(' ', ' of these connections ', 1)}."
    if says[1:]:
        details.append(f"Of the others, {listed(says[1:], len(says))}.")
    kicked = dict(left.filter(pl.col("left_reason") == "kicked").group_by("kicked_as").len().rows())
    if kicked:
        sides = [
            f"{count(n)} were transfers {way} the worker"
            for side, way in (("source", "from"), ("destination", "to"))
            if (n := kicked.get(side))
        ]
        details.append(
            f"Of those that the manager closed, "
            f"{listed([x.replace(' were transfers', ' followed failed transfers', 1) for x in sides])}."
        )
    hit = s.facts["attempts"].filter(
        (pl.col("reason") == "worker lost") & pl.col("session").is_in(left["session"].implode())
    )
    if len(hit):
        details.append(f"The share counts the {some(len(hit), 'attempt')} that they had when they ended.")
    return dict(
        title=f"{some(workers, 'worker')} connected {count(len(known))} times",
        text=text,
        details=details,
        cost_core_s=s.cost(hit),
        start=known["connected"].min(),
        end=known["end"].max(),
        lines=lines(left, "reason_line"),
        page="workers",
        card="reconnects",
        table="sessions",
        where={"left_reason": [reasons[0][0]] if reasons else [None]},
    )


@rule
def cores_idle(s):
    """Connected cores that were idle."""
    share, long = 0.3, 60
    idle = s.use["idle"]
    if s.length < SHORT_RUN or not idle["core_s"]:
        return None
    if idle["core_s"] < share * s.core_s:
        return below(f"{percent(idle['core_s'], s.core_s)} of the core time was idle", percent(share, 1))
    most = (
        s.ledger.filter(pl.col("state") == "idle")
        .group_by("session")
        .agg(pl.col("core_s").sum())
        .sort("core_s", "session", descending=[True, False])
        .head(3)
    )
    text = (
        f"The tasks that waited at the same time asked for {percent(idle['queued_core_s'], idle['core_s'])} "
        f"of these cores."
    )
    details = []
    sent, first = s.facts["attempts"]["dispatched"].min(), s.facts["sessions"]["connected"].min()
    if sent is not None and sent - first >= long:
        details.append(f"The first task was sent {duration(sent - first)} after the first worker had connected.")
    return dict(
        title=f"{percent(idle['core_s'], s.core_s)} of the core time was idle",
        text=text,
        details=details,
        cost_core_s=idle["core_s"],
        start=0.0,
        end=s.length,
        lines=lines(s.facts["sessions"].join(most, "session"), "connected_line"),
        page="workers",
        card="cores",
        table=None,
        where={},
    )


@rule
def long_tail(s):
    """The time that the last 10% of the tasks took."""
    part, share, busy = 0.9, 0.25, 0.6
    if s.length < SHORT_RUN or len(s.workflow) < FEWEST_FOR_A_TAIL:
        return None
    done = s.workflow["done"].drop_nulls().sort()
    place = int(part * len(s.workflow))
    if len(done) <= place:
        return None
    start, end = done[place], done[-1]
    tail = compute(s.facts, "core_time", (start, end)).tables["main"]
    total = tail["core_s"].sum()
    idle = tail.filter(pl.col("use") == "idle")["core_s"].sum()
    if end - start < share * s.length or not total or idle < (1 - busy) * total:
        return below(
            f"The last 10% of the tasks took {percent(end - start, s.length)} of the run, "
            f"with {percent(idle, total)} of the cores idle",
            f"{percent(share, 1)} of the run and {percent(1 - busy, 1)} of the cores",
        )
    steps = s.path.filter(pl.col("task").is_not_null()).with_columns(seconds=pl.col("end") - pl.col("start"))
    text = (
        f"The last {some(len(done) - place, 'task')} ended within {duration(end - start)}, and "
        f"{percent(idle, total)} of the cores were idle in that time."
    )
    evidence, details = [], ["The share counts the cores that were idle in this time."]
    if len(steps):
        task, spent = (
            steps.group_by("task").agg(pl.col("seconds").sum()).sort("seconds", "task", descending=[True, False]).row(0)
        )
        mine = s.path.filter(pl.col("task") == task).with_columns(seconds=pl.col("end") - pl.col("start"))
        lost, ran = mine.filter(pl.col("what") == "lost"), mine.filter(pl.col("what") == "running")["seconds"].sum()
        details.append(
            f"In the chain of steps before the end, the steps of task {task} lasted longest, "
            f"{duration(mine['seconds'].sum())}."
        )
        if len(lost):
            failed = s.facts["attempts"].filter(pl.col("attempt").is_in(lost["attempt"].implode()))
            details.append(
                f"{some(len(failed), 'attempt')} of it ended without success after "
                f"{duration(lost['seconds'].sum())}{' in total' if len(failed) > 1 else ''}, "
                f"{how_failed(failed)}."
            )
        if ran:
            details.append(f"The attempt that succeeded ran for {duration(ran)}.")
        evidence = lines(s.facts["attempts"].filter(pl.col("task") == task), "dispatched_line", 10)
    return dict(
        title=f"The last 10% of the tasks took {percent(end - start, s.length)} of the run",
        text=text,
        details=details,
        cost_core_s=idle,
        start=start,
        end=end,
        lines=evidence,
        page="overview",
        card="last-steps",
        table="attempts" if evidence else None,
        where={"task": [task]} if evidence else {},
    )


def last_copies(facts, tasks):
    """How the last copies ended that were there before these recovery tasks were submitted."""
    copies = (
        facts["replicas"]
        .filter(pl.col("end_line").is_not_null())
        .select(recovers="file", line="end_line", why="end_reason")
        .sort("line")
    )
    found = (
        tasks.select("recovers", line="created_line")
        .drop_nulls()
        .sort("line")
        .join_asof(copies, on="line", by="recovers", check_sortedness=False)
    )
    ends = dict(found.group_by("why").len().rows())
    says = [
        f"{some(n, 'last copy was', 'last copies were')} {word}"
        for why, word in (("deleted", "deleted by the manager"), ("worker left", "on a worker whose connection ended"))
        if (n := ends.get(why))
    ]
    return [f"Before that, {listed(says)}."] if says else []


@rule
def files_lost(s):
    """Recovery tasks, which make files that no worker has any more."""
    least, share = 10, 0.01
    again = s.facts["attempts"].filter(pl.col("kind") == "recovery")
    tasks = s.facts["tasks"].filter(pl.col("kind") == "recovery")
    cost = (
        again.select("attempt").join(s.held, "attempt")["core_s"].sum() or 0.0
    )  # all that they took, also those that worked
    if not len(tasks):
        return None
    if len(tasks) < least or cost < share * s.core_s:
        return below(
            f"{some(len(tasks), 'recovery task')} took {percent(cost, s.core_s)} of the core time",
            f"{least} tasks and {percent(share, 1)} of the core time",
        )
    waves = compute(s.facts, "recovery").tables["main"]
    top = waves.sort("tasks", "wave", descending=[True, False]).row(0, named=True)
    text = f"{'It was' if len(tasks) == 1 else 'They were'} submitted in {some(len(waves), 'wave')}" + (
        f", and the largest had {some(top['tasks'], 'task')} at {duration(top['start'])}."
        if len(waves) > 1
        else f" at {duration(top['start'])}."
    )
    bad = len(again.filter(pl.col("result") == "failed"))
    details = [
        (
            f"{some(len(again), 'attempt')} of them {'was' if len(again) == 1 else 'were'} sent, "
            f"and {count(bad) if bad else 'none'} ended without success."
        )
    ]
    details += last_copies(s.facts, tasks)
    return dict(
        title=f"{some(len(tasks), 'recovery task')} for files that no worker had",
        text=text,
        moments=[top["start"]],
        details=details,
        cost_core_s=cost,
        start=waves["start"].min(),
        end=waves["end"].max(),
        lines=lines(waves.sort("tasks", "wave", descending=[True, False]).head(3), "first_line"),
        page="tasks",
        card="recovery",
        table="tasks",
        where={"kind": ["recovery"]},
    )


@rule
def libraries_do_not_start(s):
    """Libraries that ended without a start in the log."""
    least, share = 10, 0.8
    sent = s.facts["libraries"].filter(pl.col("ended").is_not_null() | pl.col("started").is_not_null())
    started = sent["started"].count()
    if started == len(sent):
        return None
    if len(sent) < least or started >= share * len(sent):
        return below(
            f"{count(len(sent) - started)} of {some(len(sent), 'library', 'libraries')} ended without a start",
            f"{least} libraries and more than {percent(1 - share, 1)} of them",
        )
    never = sent.filter(pl.col("started").is_null())
    reasons = never.group_by("end_reason").len().sort("len", "end_reason", descending=[True, False]).rows()
    told = {
        "given back": "were given back by the worker",
        "worker left": "were on a worker whose connection ended",
        "failed": "failed",
        "stopped": "ended after the manager had sent kill",
        "ended": "ended at the worker",
    }
    says = [f"{count(n)} {told.get(name, 'ended in another way')}" for name, n in reasons]
    cost = ((never["ended"] - never["sent"]) * never["cores"]).sum()
    return dict(
        title=f"{count(len(never))} of {some(len(sent), 'library', 'libraries')} ended without a start",
        text=f"{listed(says, len(says))}.",
        details=["The share counts the cores that they had until they ended."] if cost else [],
        cost_core_s=cost,
        start=never["sent"].min(),
        end=never["ended"].max(),
        lines=lines(never, "sent_line"),
        page="tasks",
        card="recovery",
        table="libraries",
        where={"started": [None], "end_reason": never["end_reason"].unique().sort().to_list()},
    )


def hosts_of_whole_run(facts):
    return make_once(facts, "machines in the whole run", lambda: compute_without_checks(facts, "hosts").tables["main"])


@rule
def slow_machines(s):
    """Machines where tasks took at least twice the mean of their category."""
    ratio, least, share = 2.0, 10, 0.01
    hosts = hosts_of_whole_run(s.facts)
    if len(hosts) < 3 or not hosts["slowness"].count():
        return None
    highest = (
        f"The tasks of a machine took at most {times(hosts['slowness'].max())} the mean of their category. "
        f"It stands out when at most a third of the machines have {times(ratio)} or more, "
        f"with {least} attempts and {percent(share, 1)} of the core time."
    )
    if not (hosts["slowness"] >= ratio).any():
        return highest
    names = hosts.filter(pl.col("slowness") >= ratio)["host"]
    done = (
        s.facts["attempts"]
        .select("attempt", "session", "result", "finished_line")
        .filter(pl.col("result") == "success")
        .join(s.facts["sessions"].select("session", "host").filter(pl.col("host").is_in(names.implode())), "session")
    )
    useful = done.join(s.held, "attempt").group_by("host").agg(pl.len().alias("done"), pl.col("core_s").sum())
    slow = (
        hosts.filter(pl.col("slowness").is_finite() & (pl.col("slowness") >= ratio))
        .select("host", "slowness")
        .join(useful, "host")
        .filter(pl.col("done") >= least)
        .sort("slowness", "host", descending=[True, False])
    )
    cost = slow.select(pl.col("core_s") * (1 - 1 / pl.col("slowness"))).sum().item() or 0.0
    if cost < share * s.core_s or not 0 < len(slow) <= len(hosts) / 3:
        return highest
    text = f"{some(slow['done'].sum(), 'attempt')} succeeded " + (
        f"on {slow['host'][0]}."
        if len(slow) == 1
        else f"there, and on one of these machines they took {times(slow['slowness'].max())} the mean."
    )
    details = [f"{'The machine is' if len(slow) == 1 else 'The machines are'} {listed(slow['host'], 10)}."]
    longer = f"{'' if len(slow) == 1 else 'at least '}{times(slow['slowness'].min())} the mean of their category"
    return dict(
        title=f"Tasks on {some(len(slow), 'machine')} took {longer}",
        text=text,
        details=[*details, "The share counts the core time of these attempts."],
        cost_core_s=slow["core_s"].sum(),
        start=0.0,
        end=s.length,
        lines=lines(done.filter(pl.col("host") == slow["host"][0]), "finished_line"),
        page="workers",
        card="machines",
        table="attempts",
        where={"host": slow["host"].sort().to_list(), "result": ["success"]},
    )


@rule
def slow_sources(s):
    """Machines that sent files with less than a tenth of the median speed."""
    least, link, long = 20, 0.1, 60
    sends = (
        s.facts["transfers"]
        .select(
            "route",
            "result",
            "seconds",
            "same_machine",
            "source_session",
            "dest_session",
            "bytes",
            "requested",
            "ended",
            "line",
            "end_line",
        )
        .filter(
            (pl.col("route") == "worker to worker")
            & (pl.col("result") == "ok")
            & (pl.col("seconds") >= 0.01)
            & ~pl.col("same_machine")
        )
    )
    sends = sends.join(
        s.facts["sessions"].select("session", "host"), left_on="source_session", right_on="session"
    ).with_columns(speed=pl.col("bytes") / pl.col("seconds"))
    speeds = (
        sends.group_by("host")
        .agg(pl.col("speed").median(), pl.len().alias("n"), pl.col("end_line").min(), pl.col("seconds").sum())
        .filter(pl.col("n") >= least)
    )
    if len(speeds) < 3:
        return None
    usual = speeds["speed"].median()
    slow = speeds.filter((pl.col("speed") < link * usual) & (pl.col("seconds") >= long)).sort("speed", "host")
    if not 0 < len(slow) <= len(speeds) / 3:
        return (
            f"The lowest speed of a machine was {percent(speeds['speed'].min(), usual)} of the median machine. "
            f"It stands out when at most a third of the machines have less than {percent(link, 1)}, "
            f"with {duration(long)} of transfers."
        )
    text = (
        f"{'This machine' if len(slow) == 1 else 'Each of these machines'} sent at "
        f"{size(slow['speed'].max())}/s{'' if len(slow) == 1 else ' or less'}, and the median machine at "
        f"{size(usual)}/s."
    )
    every = (
        s.facts["transfers"]
        .select(
            "route", "same_machine", "ended", "bytes", "source_session", "result", "seconds", "requested", "end_line"
        )
        .filter((pl.col("route") == "worker to worker") & ~pl.col("same_machine") & pl.col("ended").is_not_null())
    )
    mine = sends.filter(pl.col("host").is_in(slow["host"].implode()))
    theirs = s.facts["sessions"].filter(pl.col("host").is_in(slow["host"].implode()))["session"]
    sent = every.filter((pl.col("result") == "ok") & pl.col("source_session").is_in(theirs.implode()))
    return dict(
        title=f"Files from {some(len(slow), 'machine')} came with less than a tenth of the median speed",
        text=text,
        cost_core_s=0.0,
        start=mine["requested"].min(),
        end=mine["ended"].max(),
        lines=lines(slow, "end_line"),
        details=[
            f"{'The machine is' if len(slow) == 1 else 'The machines are'} {listed(slow['host'], 10)}.",
            (
                f"{'It' if len(slow) == 1 else 'They'} sent {some(len(sent), 'file')} to other addresses.  "
                f"{count(len(mine))} of these took 10 ms or longer, {duration(mine['seconds'].sum())} in total."
            ),
            "The speed of a machine is the median of those that took 10 ms or longer.",
        ],
        share=len(sent) / len(every),
        share_of=PEER_TRANSFERS,
        page="data",
        card="senders",
        table="transfers",
        where={
            "route": ["worker to worker"],
            "same_machine": [False],
            "result": ["ok"],
            "source_host": slow["host"].sort().to_list(),
        },
    )


@rule
def workers_unused(s):
    """Connections that never got a task."""
    least, share, part = 10, 0.2, 0.02
    sessions = s.facts["sessions"]
    never = sessions.filter((pl.col("attempts") == 0) & (pl.col("libraries") == 0))
    cost = (s.ledger.join(never.select("session"), "session")["core_s"].sum()) or 0.0
    if not len(never):
        return None
    if len(never) < least or len(never) < share * len(sessions) or cost < part * s.core_s:
        return below(
            f"{part_of(len(never), len(sessions), 'connection')} never got a task, "
            f"with {percent(cost, s.core_s)} of the core time",
            f"{least} connections, {percent(share, 1)} of all and {percent(part, 1)} of the core time",
        )
    stayed = never["end"] - never["connected"]
    return dict(
        title=f"{count(len(never))} of {some(len(sessions), 'connection')} never got a task",
        text=(
            f"Half of them were connected for {duration(stayed.median())} or longer, and the longest for "
            f"{duration(stayed.max())}."
        ),
        details=[f"They were on {some(never['host'].n_unique(), 'machine')}."],
        cost_core_s=cost,
        start=never["connected"].min(),
        end=never["end"].max(),
        lines=lines(never, "connected_line"),
        page="workers",
        card="lifetimes",
        table="sessions",
        where={"attempts": [0], "libraries": [0]},
    )


@rule
def gpus_unused(s):
    """GPUs that no task asked for."""
    gpus = s.facts["sessions"].filter(pl.col("gpus") > 0)
    if not len(gpus) or s.length < SHORT_RUN or not len(s.facts["attempts"]):
        return None
    if got := how_many(s.facts["attempts"], pl.col("gpus") > 0):
        return f"{some(got, 'attempt')} got a GPU. It stands out when none did."
    return dict(
        title="No task asked for a GPU",
        text=f"{part_of(len(gpus), len(s.facts['sessions']), 'worker connection')} had GPUs.",
        details=[],
        cost_core_s=0.0,
        share=len(gpus) / len(s.facts["sessions"]),
        share_of="worker connections",
        start=gpus["connected"].min(),
        end=gpus["end"].max(),
        lines=lines(gpus, "connected_line"),
        page="workers",
        card="resources",
        table="sessions",
        where={"gpus": gpus["gpus"].unique().sort().to_list()},
    )


@rule
def results_wait(s):
    """Finished attempts whose result the manager had not taken yet."""
    share, least = 0.05, 100
    held = s.use["waiting"]["core_s"]
    if not held:
        return None
    if held < least or held < share * s.core_s:
        return below(
            f"Finished attempts held {percent(held, s.core_s)} of the core time",
            f"{least} core seconds and {percent(share, 1)}",
        )
    waits = (
        s.facts["attempts"]
        .filter(pl.col("finished").is_not_null() & pl.col("end").is_not_null())
        .with_columns(seconds=pl.col("end") - pl.col("finished"))
    )
    busy = compute(s.facts, "manager").tables["main"]
    fetching = (busy["fetching"] * (busy["end"] - busy["start"])).sum() / (s.length or 1.0)
    top = waits.sort("seconds", "attempt", descending=[True, False]).head(3)
    return dict(
        title=f"Finished attempts held {percent(held, s.core_s)} of the core time",
        text=(
            f"The manager had their result {duration(waits['seconds'].mean())} later on average, and "
            f"{duration(waits['seconds'].max())} later at most."
        ),
        details=[f"The manager fetched files in {percent(fetching, 1)} of the run."],
        cost_core_s=held,
        start=waits["finished"].min(),
        end=waits["end"].max(),
        lines=lines(top, "finished_line"),
        page="tasks",
        card="times",
        view={"what": "retrieval"},
        table=None,
        where={},
    )


@rule
def tasks_too_big(s):
    """What the manager wrote about tasks that fit no connected worker."""
    told = s.facts["notices"].filter(pl.col("kind") == "unfit").sort("line")
    if not len(told):
        return None
    detail = s.facts["notices"].filter(pl.col("kind") == "unfit_detail").sort("line")
    # The line names no task, so nothing is said about any
    return dict(
        title="The manager wrote that tasks did not fit any connected worker",
        text=f"It wrote this {often(told['count'][0])}, first at {duration(told['time'][0])}.",
        moments=[told["time"][0]],
        details=[f"It also wrote that {detail['text'][0].strip()}."] if len(detail) else [],
        cost_core_s=0.0,
        start=told["time"].min(),
        end=told["time"].max(),
        lines=lines(told, "line"),
        page="tasks",
        card="waits",
        table="notices",
        where={"kind": ["unfit"]},
    )


@rule
def tasks_fail(s):
    """Tasks that failed."""
    bad = s.workflow.filter(pl.col("result") == "failed")
    if not len(bad):
        return None
    reasons = (
        bad.group_by("reason")
        .agg(pl.len(), pl.col("exit_code").drop_nulls().mode().sort().first())
        .sort("len", "reason", descending=[True, False])
        .rows()
    )
    reason, n, code = reasons[0]
    text = (
        f"{'The log says of ' + count(n) + ' of them' if len(reasons) > 1 else 'The log says'} that {REASONS[reason]}"
        if reason != "unknown"
        else f"The log gives no reason for {count(n)} of them"
    )
    text += f", most often {code}." if reason == "exit code" and code is not None else "."
    details = (
        [f"The other reasons are {listed([f'{name}, {often(k)}' for name, k, _ in reasons[1:]], len(reasons))}."]
        if len(reasons) > 1
        else []
    )
    kinds = bad.group_by("category").len().sort("len", "category", descending=[True, False])
    if s.workflow["category"].n_unique() > 1 and kinds["category"][0]:
        details.append(f"The category with the most of them is {kinds['category'][0]}, with {count(kinds['len'][0])}.")
    tries = s.facts["attempts"].join(bad.select("task"), "task")
    if never := len(bad) - tries["task"].n_unique():
        details.append(f"{part_of(never, len(bad), 'failed task')} {'was' if never == 1 else 'were'} never sent.")
    return dict(
        title=f"{part_of(len(bad), len(s.workflow), 'task')} failed",
        text=text,
        details=details,
        cost_core_s=s.cost(tries),
        share=len(bad) / len(s.workflow),
        share_of="tasks",
        start=bad["done"].min(),
        end=bad["done"].max(),
        lines=lines(bad, "reason_line") or lines(bad, "done_line"),
        page="tasks",
        card="progress",
        table="tasks",
        where={"kind": ["workflow"], "result": ["failed"]},
    )


@rule
def no_success_at_the_end(s):
    """The time after the last task that succeeded, while tasks were left."""
    share = 0.1
    last = s.workflow.filter(pl.col("result") == "success")["done"].max()
    if s.length < SHORT_RUN or last is None:
        return None
    later = s.workflow.filter((pl.col("done") > last) | pl.col("done").is_null())
    if not len(later):
        return None
    title = f"No task succeeded in the last {duration(s.length - last)}"
    if s.length - last < share * s.length:
        return below(title, f"{percent(share, 1)} of the run")
    ended = later["done"].count()
    says = [
        f"the last one succeeded at {duration(last)}",
        f"{some(ended, 'task')} ended after that without success" if ended else None,
        f"{count(len(later) - ended)} had not finished when the log ended" if ended < len(later) else None,
    ]
    text = listed([text for text in says if text])
    used = compute(s.facts, "core_time", (last, s.length)).tables["main"]
    total, idle = used["core_s"].sum(), used.filter(pl.col("use") == "idle")["core_s"].sum()
    return dict(
        title=title,
        text=f"{text[0].upper()}{text[1:]}.",
        moments=[last],
        details=[f"{percent(idle, total)} of the connected cores were idle in that time."] if total else [],
        cost_core_s=0.0,
        share=(s.length - last) / s.length,
        share_of="run",
        start=last,
        end=s.length,
        lines=lines(s.workflow.filter(pl.col("done") == last), "done_line"),
        page="overview",
        card="what-happened",
        table=None,
        where={},
    )


@rule
def tasks_end_in_the_queue(s):
    """Tasks that ended in the queue, while no worker had them."""
    least, share = 20, 0.01
    waits = s.facts["waits"].filter((pl.col("ended") == "given up") & (pl.col("kind") == "workflow"))
    here = s.workflow.join(waits.select("task"), "task", "semi")
    if not len(here):
        return None
    title = f"{part_of(len(here), len(s.workflow), 'task')} ended in the queue"
    if len(here) < least or len(here) < share * len(s.workflow):
        return below(title, f"{least} tasks and {percent(share, 1)} of all")
    number = dict(here.group_by("result").len().iter_rows())
    never, hours = len(here.filter(pl.col("attempts") == 0)), np.bincount((waits["end"] // 3600).cast(pl.Int64))
    details = [f"{count(never) if never else 'None'} of them {'was' if never == 1 else 'were'} never sent."]
    if len(hours) > 1:
        most = int(hours.argmax())
        last = f"{most + 1} h" if 3600 * (most + 1) <= s.length else "the end of the run"
        details.append(f"The hour with the most of them, {count(hours[most])}, is from {most} h to {last}.")
    words = {"failed": "failed", "cancelled": "had no result taken"}
    became = [f"{count(n)} {words[name]}" for name, n in sorted(number.items(), key=lambda item: -item[1])]
    return dict(
        title=title,
        text=f"No worker had them at that time, and {listed(became)}.",
        details=details,
        cost_core_s=0.0,
        share=len(here) / len(s.workflow),
        share_of="tasks",
        start=waits["end"].min(),
        end=waits["end"].max(),
        lines=lines(here, "done_line"),
        page="overview",
        card="what-happened",
        table="waits",
        where={"ended": ["given up"], "kind": ["workflow"]},
    )


@rule
def log_incomplete(s):
    """Parts of the log that are missing, not known, or do not fit together."""
    found, evidence = [], []
    if not s.run["complete"]:
        found.append(
            ("The log has no end of the manager", f"Its last line is {duration(s.length)} after the start of the run.")
        )
        evidence.append(s.run["last_line"])
    if not s.run["start_seen"]:
        found.append(("The log has no start of the manager", "All times count from its first line."))
        evidence.append(s.run["first_line"])
    if n := s.run["unknown_lines"]:
        found.append(
            (
                f"{some(n, 'line')} of the log {'is' if n == 1 else 'are'} not known",
                f"The log has {some(s.run['lines'], 'line')}.",
            )
        )
        evidence += lines(s.facts["notices"].filter(pl.col("kind") == "unknown"), "line")
    bad = s.facts["checks"].filter(~pl.col("ok") & (pl.col("name") != "every line is known"))
    if len(bad):
        found.append(
            (
                f"{some(len(bad), 'check')} of the log {'does' if len(bad) == 1 else 'do'} not hold",
                f"The first one is that {bad['name'][0]}.",
            )
        )
    if not found:
        return None
    details = [f"{sentence}." for sentence, _ in found[1:]] + (
        [f"For the check that {bad['name'][0]}, the log gives {bad['found'][0]}."] if len(bad) else []
    )
    return dict(
        title=found[0][0],
        text=found[0][1],
        details=details,
        cost_core_s=0.0,
        start=s.length if not s.run["complete"] else 0.0,
        end=s.length,
        lines=evidence,
        page="overview",
        card="checks",
        table="notices" if s.run["unknown_lines"] else None,
        where={"kind": ["unknown"]} if s.run["unknown_lines"] else {},
    )
