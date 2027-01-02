"""What each figure shows, as plain values.

The first ones are the charts of the pages, with the same rows, lines and numbers.

The id of a figure is the id of its card on the page.  docs/pages.md says how a new card gets its figure.  Nothing here
loads matplotlib, so the server and the list of the command can read it.
"""

from collections.abc import Callable
from dataclasses import dataclass, field, replace

import numpy as np
import polars as pl

from ..formatting import ENDS, count, duration, level, percent, size, took
from ..metrics.core import narrow, overlapping
from ..metrics.load import STAGES
from .look import IDLE, STYLE, words_and_colour


@dataclass
class Ask:
    metric: str
    params: dict | Callable = field(default_factory=dict)  # or a function of the choices
    where: dict = field(default_factory=dict)
    lines: Callable = (
        None  # makes {series: (edges, values)} of an answer that has another form than main with a column series
    )
    what: str = "These numbers"


@dataclass
class Line:
    ask: str
    series: str
    mark: str = "stack"  # stack, bars, line, or range and words for the lowest and the highest value
    number: Callable = None  # the number in the legend, made of the answers
    side: int = 1  # -1 grows down from the line at 0
    dash: bool = False
    band: bool = False  # also the range from the lowest to the highest value
    optional: bool = False  # is left out when it is 0 everywhere
    word: str = None  # the entry in style.json when it is not the series
    label: str = None
    colour: str = None
    fallback: str = "neutral"


@dataclass
class Row:
    id: str
    label: str
    lines: list | Callable
    height: int  # points
    nothing: str = "nothing in this time range"
    per_bucket: bool = False
    unit: str = "count"  # count, bytes, bytes/s, share or seconds
    marks: Callable = None  # moments with a text
    quiet: str = ""  # a few words behind the name


@dataclass
class Choice:
    name: str  # what the page calls it in its address
    values: dict  # value -> its words, the first one is taken when nothing is chosen
    every: bool = True  # the command makes all of them when it makes all figures


@dataclass
class Figure:
    id: str
    title: str
    question: str
    ask: dict
    rows: list | Callable = None  # rows of plots over time, or a function of the answers that gives them
    draw: str = None  # else the function in draw.py
    part: str = None  # a function in draw.py for what stands below the rows
    data: Callable = None  # the rows of the csv file, for a figure without rows
    choices: tuple = ()
    replaces: str = ""  # charts of the old export
    lines: tuple = ()  # the ids of the rows whose lines can be left out, when rows is a function or there are none
    nothing: str = "Nothing is in this time range"  # when rows is a function and gives none

    @property
    def row_ids(self):
        return self.lines or tuple(row.id for row in self.rows or ())

    @property
    def every(self):
        """The first choice when it makes different figures and not only another order."""
        return self.choices[0].values if self.choices and self.choices[0].every else {}

    def chosen(self, text):
        """The values of all choices from a text such as lost:name.  What is left out is the first value."""
        parts = (text or "").split(":")
        if len(parts) > max(1, len(self.choices)) or text and not self.choices:
            raise ValueError(f"The figure {self.id} has no choice {text}")
        parts = [
            part or next(iter(choice.values)) for part, choice in zip(parts + [""] * len(self.choices), self.choices)
        ]
        for part, choice in zip(parts, self.choices):
            if part not in choice.values:
                raise ValueError(f"The figure {self.id} has no choice {part}, only {', '.join(choice.values)}")
        return tuple(parts)


# ----------------------------------------------------------------------------------------------------------- numbers


def pick(result, table, key, column, by="series"):
    found = result.tables[table].filter(pl.col(by) == key)[column]
    return found[0] if len(found) else None


def total(ask, series):
    return lambda results: count(pick(results[ask], "totals", series, "count") or 0)


def mean(ask, series, write=level, before=""):
    return lambda results: before + write(pick(results[ask], "whole", series, "mean"))


def share(ask, table, by, name, column="share"):
    return lambda results: percent(pick(results[ask], table, name, column, by) or 0, 1)


def value_words(ask, series, label, write=level):
    """The lowest and the highest value of the sum of a stack, which shows only means.  They are words in the legend
    where the stack has the parts of a total, since a veil would change the colours of these.
    """
    number = lambda results: " to ".join(write(pick(results[ask], "whole", series, side)) for side in ("low", "high"))
    return Line(ask, series, "words", number, label=label, colour="limit")


def value_range(ask, series, label, colour):
    """The same as a veil, for a stack with nothing behind it."""
    return replace(value_words(ask, series, label), mark="range", colour=colour)


IN_USE = "in use, lowest to highest"
WORKFLOW, RECOVERY = {"kind": ["workflow"]}, {"kind": ["recovery"]}


def workflow_and_recovery(by):
    """Attempts that ended.  Those of the workflow are the main number, and those of recovery tasks have their own."""
    return {
        "ended": Ask("attempts_ended", {"by": by}, WORKFLOW),
        "again": Ask("attempts_ended", {"by": "result"}, RECOVERY),
    }


RECOVERY_GOOD = Line("again", "recovery", "bars", total("again", "recovery"), optional=True)
RECOVERY_FAILED = Line(
    "again", "failed", "bars", total("again", "failed"), side=-1, word="recovery failed", optional=True
)


def queue_rows(results):
    """The tasks that ended in the queue.  Most runs have none, and then the row is not there."""
    lines = [
        Line("queue", name, "bars", total("queue", name), side=-1 if name == "failed" else 1, optional=True)
        for name in ("cancelled", "failed")
    ]
    label = "Tasks that ended in the queue"
    return (
        [Row("queue", label, lines, 30, "no task ended in the queue", per_bucket=True)]
        if results["queue"].total
        else []
    )


def leave_lines(results):
    """How workers left, first what hurts."""
    names = [n for n in results["leaves"].tables["totals"]["series"] if n != "joined"]
    return [
        Line("leaves", n, "bars", total("leaves", n), side=-1, fallback="failed-3")
        for n in sorted(names, key=lambda n: n in ENDS["planned"])
    ]


def reason_lines(results):
    good = ("success", "cancelled")
    names = [n for n in results["ended"].tables["totals"]["series"] if n not in good]
    return [
        Line("ended", "success", "bars", total("ended", "success")),
        Line("ended", "cancelled", "bars", total("ended", "cancelled"), optional=True),
        RECOVERY_GOOD,
        *(Line("ended", n, "bars", total("ended", n), side=-1, fallback="failed-3") for n in names),
        RECOVERY_FAILED,
    ]


def columns(*names):
    """Lines from the columns of the table main."""

    def lines(result):
        main = result.tables["main"]
        edges = np.append(main["start"].to_numpy(), main["end"][-1])
        return {name: (edges, main[name].cast(pl.Float64).to_numpy()) for name in names}

    return lines


PROGRESS = {
    "success": ("succeeded", "success"),
    "failed": ("failed", "failed"),
    "cancelled": ("no result taken", "cancelled"),
}


def progress_lines(result):
    main = result.tables["main"]
    values = {**{name: main[name] for name in PROGRESS}, "all": pl.Series([result.total] * len(main))}
    return {name: (main["time"].to_numpy(), v.to_numpy()[:-1].astype(float)) for name, v in values.items()}


def progress_rows(results):
    """A line for each way in which tasks ended, also when they all did so at the very end."""
    progress = results["progress"]
    last = {name: progress.tables["main"][name][-1] for name in PROGRESS}
    return [
        *(
            Line("progress", name, "line", lambda r, n=last[name]: count(n), label=label, colour=colour)
            for name, (label, colour) in PROGRESS.items()
            if last[name] or name == "success"
        ),
        Line("progress", "all", "line", lambda r: count(progress.total), label="all tasks", colour="limit", dash=True),
    ]


def rate_lines(result):
    main = result.tables["main"]
    return {
        name: (np.append(rows["start"].to_numpy(), rows["end"][-1]), rows["rate"].to_numpy())
        for (name,), rows in main.partition_by("series", as_dict=True, maintain_order=True).items()
    }


ROUTES = ("manager to worker", "worker to worker", "url to worker", "worker to manager")


def route_lines(results):
    """A row for each way that data went, the one with the most first, and one for the transfers that wait for each
    other.
    """
    moved = [r for r in results["rate"].tables["whole"].iter_rows(named=True) if r["bytes"]]
    by = {way: [r for r in moved if r["series"].startswith(f"{way}, ")] for way in ROUTES}
    order = sorted((way for way in ROUTES if by[way]), key=lambda way: -sum(r["bytes"] for r in by[way]))
    out = [
        Row(
            way.replace(" ", "-"),
            f"{words_and_colour('routes', way)[0]}, for each second",
            [Line("rate", r["series"], "stack", lambda _, n=r["bytes"]: size(n)) for r in by[way]],
            40 if n else 62,
            "nothing moved on this way",
            unit="bytes",
        )
        for n, way in enumerate(order)
    ]
    if results["open"].total:
        out.append(
            Row(
                "open",
                "Transfers under way, without those of the manager",
                [
                    *(
                        Line("open", s, "stack", mean("open", s, before="mean "))
                        for s in ("moving", "waiting", "fails")
                    ),
                    value_range("open", "all", "all of them, lowest to highest", "transfer"),
                ],
                40,
                "no transfer was under way",
            )
        )
    return out


def cached_rows(results):
    """The kinds of files at the workers, and what one copy of each of them would be."""
    if not pick(results["cached"], "whole", "all", "mean"):
        return []
    names = [n for n in results["cached"].tables["whole"]["series"] if n != "all"]
    return [
        Row(
            "cached",
            "Files at the workers",
            [
                *(Line("cached", n, "stack", mean("cached", n, size, "mean "), optional=True) for n in names),
                value_words("cached", "all", "all files, lowest to highest", size),
                Line("one", "one copy", "line", mean("one", "one copy", size, "mean "), dash=True),
            ],
            84,
            "nothing was in the caches",
            unit="bytes",
        ),
        Row(
            "copied",
            "Put into the caches since the beginning of the run",
            [
                Line("copied", "copies", "line", at_the_end("copied", "copies")),
                Line("copied", "files", "line", at_the_end("copied", "files"), dash=True),
                Line("copied", "made", "line", at_the_end("copied", "made")),
            ],
            56,
            "no file had been copied",
            unit="bytes",
        ),
    ]


def at_the_end(ask, series):
    return lambda results: size(pick(results[ask], "whole", series, "high"))


def copy_rows(results):
    if not results["copies"].total:
        return []
    return [
        Row(
            "copies",
            "Temporary files by their number of copies",
            [
                Line("copies", n, "stack", mean("copies", n, before="mean "))
                for n in ("0 copies", "1 copy", "2 copies", "3 or more copies")
            ],
            76,
            "there was no temporary file",
        ),
        Row(
            "lost",
            "Last copies lost, and files that came back",
            [
                Line("lost", n, "bars", total("lost", n), side=1 if n == "back" else -1, optional=n == "at the end")
                for n in ("back", "lost", "at the end")
            ],
            40,
            "no file that a task made lost its last copy",
            per_bucket=True,
        ),
    ]


def peer_rows(results):
    if not results["peers"].tables["totals"]["count"].sum():
        return []
    return [
        Row(
            "peers",
            "Transfers, and failures below the line",
            [
                Line(
                    "peers",
                    n,
                    "bars",
                    total("peers", n),
                    side=-1 if n.endswith("failed") else 1,
                    optional=n.startswith("extra"),
                )
                for n in ("needed ok", "extra copy ok", "needed failed", "extra copy failed")
            ],
            80,
            "no transfer ended",
            per_bucket=True,
        )
    ]


LEAST_OF_A_DISK = 0.01  # below this part in use a picture of the disks says nothing, as on the page


def disk_rows(results):
    if not (results["disk"].tables["fullest"]["share"].max() or 0) >= LEAST_OF_A_DISK:
        return []

    def most(name):
        def write(r):
            text = percent(r["disk"].tables["main"][name].max(), 1)
            if name == "p90":  # its name says already that it is a limit
                return text.replace("less than ", "")
            return text if text.startswith("less") else f"at most {text}"

        return write

    return [
        Row(
            "disk",
            "Files in the cache, as part of the disk",
            [Line("disk", n, "line", most(n), dash=n == "max") for n in ("max", "p90", "p50")],
            80,
            "nothing was on the disks",
            unit="share",
        )
    ]


def core_rows(results):
    if not (results["time"].tables["main"]["core_s"].sum() or 0) > 0:
        return []
    return [
        Row(
            "idle",
            IDLE,
            [
                *(
                    Line("idle", n, "stack", share("idle", "time", "state", n))
                    for n in ("tasks waited", "never used", "no task waited")
                ),
                value_words("idle", "idle", "idle, lowest to highest"),
            ],
            50,
            "no core was idle",
        ),
    ]


def join_rows(results):
    if not pick(results["workers"], "whole", "connected", "high"):
        return []
    return [
        Row(
            "connected",
            "Connected workers",
            [Line("workers", "connected", "line", mean("workers", "connected", before="mean "), band=True)],
            50,
            "no worker was connected",
        ),
        Row(
            "changes",
            "New connections, and ends below the line",
            [Line("leaves", "joined", "bars", total("leaves", "joined")), *leave_lines(results)],
            56,
            "no worker connected or left",
            per_bucket=True,
        ),
    ]


def manager_lines(result):
    main = result.tables["main"]
    edges = np.append(main["start"].to_numpy(), main["end"][-1])
    return {
        name: (edges, main[column].cast(pl.Float64).to_numpy())
        for name, column in {
            "sending": "sending",
            "fetching": "fetching",
            "longest": "answer_max_s",
            "median": "answer_p50_s",
        }.items()
    }


def manager_rows(results):
    whole, out = results["manager"].tables["whole"].row(0, named=True), []
    if (whole["sending"] or 0) > 0 or (whole["fetching"] or 0) > 0:
        out.append(
            Row(
                "files",
                "Part of the time that the manager moved files",
                [Line("manager", n, "stack", lambda _, n=n: percent(whole[n], 1)) for n in ("sending", "fetching")],
                50,
                "it moved no file",
                unit="share",
            )
        )
    if results["manager"].counted:
        out.append(
            Row(
                "answers",
                "Time until a worker answered a check",
                [
                    Line("manager", n, "line", lambda _, c=c: took(whole[c]))
                    for n, c in (("longest", "answer_max_s"), ("median", "answer_p50_s"))
                ],
                50,
                "every answer came at once",
                unit="seconds",
            )
        )
    return out


OF_MANAGER = ("application", "choosing", "sending", "receiving", "status", "internal", "polling", "not recorded")


def manager_time_rows(results):
    if not results["time"].tables["time"]["spent_s"].sum():
        return []

    def number(series):
        return lambda r: (
            f"{percent(pick(r['time'], 'time', series, 'share'), 1)}, "
            f"{duration(pick(r['time'], 'time', series, 'spent_s'))}"
        )

    return [
        Row(
            "parts",
            "Parts of its time, from the performance log",
            [
                Line("time", name, "stack", number(name), optional=name in ("choosing", "not recorded"))
                for name in OF_MANAGER
            ],
            90,
            "nothing is recorded",
            unit="share",
        ),
        Row(
            "capacity",
            "Tasks that it can keep running, as TaskVine works it out in this log",
            [
                *(
                    Line("capacity", name, "line", mean("capacity", name, before="mean "))
                    for name in ("last", "weighted", "recent")
                ),
                Line(
                    "load",
                    "at the workers",
                    "line",
                    mean("load", "at the workers", before="mean "),
                    dash=True,
                    label="attempts at the workers, from the debug log",
                    colour="limit",
                ),
            ],
            70,
            "nothing is recorded",
        ),
    ]


# -------------------------------------------------------------------------------------------------------------- data


def ledger(facts, window, where):
    """What every core did, as rows whose core time in the range adds up to the picture and to the shares in its legend.

    The times are those of the log, also where a row reaches out of the range, and the words are those of the page.
    """
    tables = narrow(facts, where) if where else facts
    held = pl.col("state").is_in(["sent", "running"])
    good = pl.col("result") == "success"
    state = (
        pl.when(pl.col("state").is_in(["idle", "other"]))
        .then("state")
        .when(pl.col("state") == "retrieving")
        .then(pl.lit("waiting"))
        .when(held & pl.col("result").is_in(["failed", "cancelled", "unfinished"]))
        .then(pl.col("result").cast(pl.String))
        .when(pl.col("state") == "sent")
        .then(pl.lit("waiting"))
        .when(good & (pl.col("kind") == "recovery"))
        .then(pl.lit("recovery"))
        .otherwise(pl.lit("success"))
    )
    rows = tables["core_ledger"].select("session", "attempt", "start", "end", "cores", state=state)
    a, b = window
    before, after = pl.col("start") < a, pl.col("end") > b
    inside = pl.col("end").clip(a, b) - pl.col("start").clip(a, b)
    called = lambda column, metric: (
        pl.col(column)
        .cast(pl.String)
        .replace({name: words_and_colour(metric, name)[0] for name in STYLE["names"][metric]})
    )
    return (
        overlapping(rows, a, b)
        .join(
            facts["attempts"].select("attempt", "task", "try", "category", "reason"),
            "attempt",
            "left",
            maintain_order="left",
        )
        .join(facts["sessions"].select("session", "worker", "host"), "session", "left", maintain_order="left")
        .select(
            pl.col("start").alias("start_s"),
            pl.col("end").alias("end_s"),
            pl.when(before & after)
            .then(pl.lit("before and after"))
            .when(before)
            .then(pl.lit("before"))
            .when(after)
            .then(pl.lit("after"))
            .alias("reaches_out"),
            "cores",
            (inside * pl.col("cores")).alias("core_s_in_range"),
            called("state", "core_states").alias("state"),
            "host",
            "worker",
            "session",
            "attempt",
            "task",
            "try",
            "category",
            called("reason", "attempts_ended").alias("reason"),
        )
    )


def main_of(ask, table="main"):
    return lambda results: results[ask].tables[table]


def with_part(*parts):
    """Tables of the same kind below each other, with a column that says which one a row is from."""
    return lambda results: pl.concat(
        [results[ask].tables[table].select(pl.lit(name).alias("part"), pl.all()) for name, ask, table in parts],
        how="diagonal",
    )


def machine_cells(results):
    """The cells of the machines over time, with the names and the times instead of their numbers."""
    tables = results["map"].tables
    names = tables["rows"].select(
        "row",
        "machines",
        machine=pl.when(pl.col("machines") > 1).then(pl.format("{} to {}", "first", "last")).otherwise("first"),
    )
    return (
        tables["main"]
        .join(names, "row", "left", maintain_order="left")
        .join(tables["times"], "bucket", "left", maintain_order="left")
        .select("machine", "machines", "start", "end", "cores", "busy", "lost", "sessions", "failed")
    )


# ----------------------------------------------------------------------------------------------------------- figures

MEAN = "means over time"
STATES = ("success", "recovery", "failed", "cancelled", "unfinished", "waiting", "other", "idle")
RUNNING = (
    "runs and succeeds",
    "runs and fails",
    "runs and is not taken",
    "runs and never ends",
    "recovery runs",
    "waits for retrieval",
)
CORES = [
    *(
        Line(
            "states",
            s,
            "stack",
            share("states", "time", "state", s),
            optional=s in ("recovery", "cancelled", "unfinished", "other"),
        )
        for s in STATES
    ),
    value_words("states", "in use", IN_USE),
    Line("states", "connected", "line", lambda r: f"mean {mean('states', 'connected')(r)}", dash=True),
]
TIMES, SIZES = (
    {name: words_and_colour("distribution", name)[0] for name in names}
    for names in (
        ("execution", "waiting", "response", "time until lost", "retrieval"),
        ("input size", "output size", "transfer speed", "retention", "other retention", "most copies"),
    )
)
SHOWS = {"busy": "Cores in use", "lost": "Cores in attempts without success"}

# fmt: off
FIGURES = {f.id: f for f in (
    Figure("timeline", "Task Execution Details",
           "What did every core do at each moment, and which attempts ended without success?",
           {"states": Ask("core_states"),
            "reasons": Ask("attempts_ended", {"by": "reason"}, WORKFLOW),
            "reasons_again": Ask("attempts_ended", {"by": "reason"}, RECOVERY)},
           rows=[Row("cores", "Cores", CORES, 44, "no worker was connected")],  # the words and the numbers
           part="bars_of_attempts", data=ledger,
           choices=(
               Choice("rows", {"compact": "Compact", "join": "First connection", "machine": "Machine"}, every=False),
               Choice("timeline.colours", {"state": "By result", "reason": "By reason"}, every=False)),
           replaces="Task Execution Timeline"),
    Figure("what-happened", "Cores, attempts and workers",
           "What were the cores used for, when did attempts end without success, and which workers left at that time?",
           {"states": Ask("core_states"),
            "ended": Ask("attempts_ended", {"by": "result"}, WORKFLOW),
            "workers": Ask("workers_connected", what="The numbers of workers"),
            "queue": Ask("queue_ends", where=WORKFLOW, what="Tasks that ended in the queue"),
            "leaves": Ask("joins_leaves", what="The numbers of workers")},
           rows=lambda results: [
               Row("cores", "Cores", CORES, 78, "no worker was connected"),
               Row("attempts", "Attempts that ended", [
                   Line("ended", "success", "bars", total("ended", "success")),
                   Line("ended", "cancelled", "bars", total("ended", "cancelled"), optional=True),
                   Line("ended", "failed", "bars", total("ended", "failed"), side=-1)], 56, "no attempt ended",
                   per_bucket=True),
               *queue_rows(results),
               Row("workers", "Workers", lambda r: [
                   Line("workers", "connected", "line",
                        lambda r: f"at most {count(pick(r['workers'], 'whole', 'connected', 'high'))}", band=True),
                   *leave_lines(r)], 60, "no worker was connected")],
           lines=("cores", "attempts", "queue", "workers"),
           replaces="Core Occupancy, Worker Capacity, Worker Concurrency, Worker Joins and Leaves"),
    Figure("attempts-over-time", "Attempts over time",
           "How many attempts were at the workers, how did they end, and how many tasks waited?",
           {"load": Ask("load"), "stages": Ask("attempt_stages"), "sent": Ask("attempts_sent")},
           rows=[
               Row("running", "Attempts at the workers", [
                   *(Line("load", s, "stack", mean("load", s), optional=s in RUNNING[2:5])
                     for s in RUNNING),
                   value_words("load", "at the workers", "at the workers, lowest to highest"),
                   Line("load", "connected cores", "line", mean("load", "connected cores"), dash=True)], 92,
                   "no attempt was running", quiet=MEAN),
               Row("queue", "Waiting in the queue",
                   [Line("load", s, "stack", mean("load", s), optional=s == "queued recovery")
                    for s in ("queued tasks", "queued recovery")], 44, "no task was waiting", quiet=MEAN),
               Row("stages", "The same attempts by how far they were",
                   [Line("stages", s, "stack", mean("stages", s), optional=s not in ("running", "retrieval"))
                    for s in STAGES], 72, "no attempt was running", quiet=MEAN),
               Row("sent", "Attempts sent, those after the first below the line",
                   [Line("sent", "first", "bars", total("sent", "first")),
                    Line("sent", "recovery", "bars", total("sent", "recovery"), optional=True),
                    Line("sent", "again", "bars", total("sent", "again"), side=-1)], 56,
                   "no attempt was sent", per_bucket=True)],
           replaces="Workflow Pressure, Task Concurrency, Waiting Retrieval by Worker"),
    Figure("attempts-ended", "How attempts ended",
           "When did attempts end without success, and with which reason in the log?", workflow_and_recovery("reason"),
           rows=[Row("ended", "Attempts", reason_lines, 88, "no attempt ended", per_bucket=True)],
           replaces="Task Throughput, Retry Pressure, Failure Timeline"),
    Figure("progress", "Workflow progress",
           "How many tasks had succeeded at each time, and how long did the last ones take?",
           {"progress": Ask("progress", lines=progress_lines)},
           rows=[
               Row("progress", "Tasks", progress_rows, 92, "there is no task",
                   marks=lambda r: [(t, percent(s, 1))
                                    for s, t in r["progress"].tables["marks"].iter_rows() if t is not None and s < 1])],
           replaces="Task Completion Percentiles"),
    Figure("categories", "Categories of tasks",
           "Which kind of task takes the core time, and which one has attempts without success?",
           {"categories": Ask("categories")}, draw="categories", data=main_of("categories")),
    Figure("tries", "Attempts for each task", "How often was a task sent, and which ones were sent most often?",
           {"tries": Ask("tries")}, draw="tries", data=main_of("tries"),
           replaces="Retry Pressure"),
    Figure("waits", "Waiting tasks and idle cores",
           "What was the state of the run while tasks waited, and while cores were idle?",
           {"waits": Ask("wait_states", what="The states of waiting tasks"),
            "idle": Ask("idle_states", what="The states of idle cores")}, draw="waits",
           data=with_part(("queue", "waits", "main"), ("idle cores", "idle", "time"))),
    Figure("times", "How long things took",
           "How long did tasks wait and run, and which of them took much longer than the others?",
           {"spread": Ask("distribution", lambda what: {"what": what})}, draw="times", data=main_of("spread"),
           choices=(Choice("times.what", TIMES),),
           replaces="Task Latency Distribution, Task Response Time, Task Execution Time, Task Retrieval Time"),
    Figure("dependencies", "Files between kinds of tasks", "Which kinds of tasks make the files that others need?",
           {"feeds": Ask("dependencies")}, draw="dependencies", data=main_of("feeds", "edges"),
           replaces="Task Dependencies, Task Dependents, Task Subgraphs"),
    Figure("cores", "Idle cores", "How many cores were idle, and what was the state of the run at that time?",
           {"time": Ask("core_time"), "idle": Ask("idle_states", what="The states of idle cores")},
           rows=core_rows, lines=("idle",), nothing="No worker was connected"),
    Figure("joins", "Workers connected and left", "How many workers were there, and how did they leave?",
           {"workers": Ask("workers_connected"), "leaves": Ask("joins_leaves")},
           rows=join_rows, lines=("connected", "changes"), nothing="No worker was connected",
           replaces="Worker Concurrency, Worker Joins and Leaves"),
    Figure("host-use", "Machines over time",
           "Which machine was connected, how many of its cores were in use, and how many were in attempts without "
           "success?", {"map": Ask("machine_map", lambda show, order: {"order": order})}, draw="machines",
           data=machine_cells,
           choices=(
               Choice("host-use.show", SHOWS),
               Choice("host-use.order", {"first": "First connection", "name": "Name", "lost": "Most without success"},
                      every=False)),
           replaces="Executing Tasks by Worker, Waiting Retrieval by Worker"),
    Figure("lifetimes", "How long workers stayed", "Did workers stay to the end, and how did their connections end?",
           {"stays": Ask("lifetimes")}, draw="lifetimes", data=main_of("stays"), lines=("length",),
           replaces="Worker Lifetime"),
    Figure("disk-use", "Disks of the workers", "Which part of the offered disk did the cached files take?",
           {"disk": Ask("disk_use", lines=columns("max", "p90", "p50"))},
           rows=disk_rows, lines=("disk",), nothing="Less than 1% of each disk was in use",
           replaces="Worker Cache Occupancy"),
    Figure("throughput", "Data over time", "When did data move, on which way, and did transfers wait for each other?",
           {"rate": Ask("throughput", {"by": "purpose"}, lines=rate_lines), "open": Ask("transfers_open")},
           rows=route_lines, lines=(*(way.replace(" ", "-") for way in ROUTES), "open"), nothing="No data moved",
           replaces="Incoming Transfers, Outgoing Transfers, Transfer Throughput"),
    Figure("routes", "Where the data went", "How much data went which way, how fast, and what failed?",
           {"routes": Ask("routes")}, draw="routes", data=main_of("routes"),
           replaces="Cumulative Data"),
    Figure("peer-transfers", "Transfers between workers",
           "How many transfers between workers ended well, and how many failed?", {"peers": Ask("peer_transfers")},
           rows=peer_rows, lines=("peers",), nothing="No worker sent a file to another",
           replaces="Outgoing Transfers"),
    Figure("failures", "Failed transfers between workers",
           "Which errors did they have, and from which machines did they come?", {"peers": Ask("peer_transfers")},
           draw="failures", data=main_of("peers", "errors")),
    Figure("host-matrix", "From machine to machine",
           "Between which machines did files move, how much and with which speed, and where did transfers fail?",
           {"pairs": Ask("host_matrix", lambda show: {})}, draw="matrix", data=main_of("pairs"),
           choices=(Choice("host-matrix.show", {"speed": "Speed", "bytes": "Bytes"}),),
           replaces="Transfer Throughput"),
    Figure("cached-bytes", "Data in the caches",
           "How much data was at the workers, and how much of it were further copies?",
           {"cached": Ask("cached_bytes"), "one": Ask("distinct_bytes"), "copied": Ask("copied_bytes")},
           rows=cached_rows, lines=("cached", "copied"), nothing="Nothing was in the caches",
           replaces="Cumulative Data Created"),
    Figure("hits", "Inputs at the start of an attempt",
           "Which inputs needed no new transfer, and from where did the others come?", {"hits": Ask("cache_hits")},
           draw="hits", data=main_of("hits")),
    Figure("copies", "Copies of temporary files",
           "How many copies did the files have that tasks made, and when were the last ones lost?",
           {"copies": Ask("copies"), "lost": Ask("files_lost")},
           rows=copy_rows, lines=("copies", "lost"), nothing="The run made no temporary file",
           replaces="Peak Replicas"),
    Figure("file-sizes", "Sizes and speeds", "How large are the files, and how fast do they move?",
           {"sizes": Ask("distribution", lambda what: {"what": what})}, draw="sizes", data=main_of("sizes"),
           choices=(Choice("file-sizes.what", SIZES),),
           replaces="File Sizes, File Retention Time"),
    Figure("manager", "The manager and the files",
           "How much of its time did the manager spend on files, and how long did the answers of the workers take?",
           {"manager": Ask("manager", lines=manager_lines)},
           rows=manager_rows, lines=("files", "answers"), nothing="The manager moved no file and asked no worker"),
    Figure("manager-time", "Time of the manager",
           "What did the manager spend its time on, and how many tasks can it keep running?",
           {"time": Ask("manager_time", what="The time of the manager"),
            "capacity": Ask("manager_capacity", what="The capacity of the manager"), "load": Ask("load")},
           rows=manager_time_rows, lines=("parts", "capacity"),
           nothing="There is no performance log of this manager beside the debug log"),
)}
# fmt: on
