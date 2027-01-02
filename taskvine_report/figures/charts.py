"""What each figure shows, as plain values.

charts.json has the words, the questions and the lines of the charts that the pages draw too, and web/core/charts.js
reads it for them.  Here stands what only paper has, such as the heights, and what an answer decides.

The id of a figure is the id of its card on the page.  docs/pages.md says how a new card gets its figure.  Nothing here
loads matplotlib, so the server and the list of the command can read it.
"""

import json
import pathlib
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np
import polars as pl

from ..formatting import ENDS, count, duration, level, percent, size, took
from ..metrics.core import narrow, overlapping
from ..metrics.load import STATE
from .look import STYLE, words_and_colour

CHARTS = json.loads(pathlib.Path(__file__).parents[1].joinpath("charts.json").read_text(encoding="utf-8"))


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
    row_ids: tuple = ()  # of the rows whose lines can be left out.  Rows that are always the same give theirs
    nothing: str = "Nothing is in this time range"  # when rows is a function and gives none

    def __post_init__(self):
        if isinstance(self.rows, list):
            self.row_ids = tuple(row.id for row in self.rows)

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


NUMBERS = {  # the numbers behind the names of lines, from the answer, the series and the words for a value
    "total": lambda result, series, write: count(pick(result, "totals", series, "count") or 0),
    "mean": lambda result, series, write: write(pick(result, "whole", series, "mean")),
    "high": lambda result, series, write: write(pick(result, "whole", series, "high")),
    "share": lambda result, series, write: percent(pick(result, "time", series, "share", "state") or 0, 1),
}
WRITE = {"bytes": size, "share": lambda v: percent(v, 1), "seconds": took}


def lines_from(described, unit, results):
    """The lines that charts.json describes, with others for all series of the answer but these."""
    write, out = WRITE.get(unit, level), []
    for d in described:
        ask, result = d["ask"], results[d["ask"]]
        for series in d.get("series") or others(result, d["others"]):
            has = lambda name: d.get(name) is True or series in (d.get(name) or ())
            if "number" in d:
                number = lambda _, d=d, r=result, s=series: d.get("before", "") + NUMBERS[d["number"]](r, s, write)
            elif d["mark"] in ("range", "words"):  # the lowest and the highest value of a stack, which shows means
                number = lambda _, r=result, s=series: " to ".join(
                    write(pick(r, "whole", s, side)) for side in ("low", "high")
                )
            else:
                number = None
            out.append(
                Line(
                    ask,
                    series,
                    d["mark"],
                    number,
                    side=-1 if has("below") else 1,
                    dash=has("dash"),
                    band=has("band"),
                    optional=has("optional"),
                    word=d.get("word"),
                    label=d.get("label"),
                    colour=d.get("colour") or ("limit" if d["mark"] == "words" else None),
                    fallback=d.get("fallback", "neutral"),
                )
            )
    return out


def others(result, known):
    """The series that a chart does not know before, with the ends of connections that were planned behind the rest."""
    names = (result.tables.get("totals", result.tables.get("whole")))["series"]
    return sorted((n for n in names if n not in known), key=lambda n: n in ENDS["planned"])


def row(figure, name, height, number=None, **more):
    """A row of charts.json with its height on paper.

    number gives the number of a line from the answers and its series, where no word of charts.json does.
    """
    d = CHARTS[figure]["rows"][name]
    unit = d.get("unit", "count")

    def lines(results):
        out = lines_from(d["lines"], unit, results)
        for line in out:
            if number and not line.number:
                line.number = lambda results, s=line.series: number(results, s)
        return out

    about = {"nothing": d["nothing"], "per_bucket": d.get("per_bucket", False), "unit": unit, "lines": lines}
    return Row(**{"id": name, "label": d["label"], "height": height, **about, **more})


def figure(id, lines=None, params=None, **more):
    """A figure of charts.json.  For a question lines says how its answer becomes lines, and params how the choices of
    the figure change it.
    """
    d, lines, params = CHARTS[id], lines or {}, params or {}
    ask = {
        name: Ask(**{**a, **({"params": params[name]} if name in params else {})}, lines=lines.get(name))
        for name, a in d["ask"].items()
    }
    return Figure(id, d["title"], d["question"], ask, **more)


def choice(id, name, every=True):
    return Choice(name, CHARTS[id]["choices"][name], every)


def what_happened_rows(results):
    """Most runs have no task that ended in the queue, and then its row is not there."""
    heights = {"cores": 78, "attempts": 56, "queue": 30, "workers": 60}
    return [row("run-overview", n, h) for n, h in heights.items() if n != "queue" or results["queue"].total]


def columns(*names):
    """Lines from the columns of the table main."""

    def lines(result):
        main = result.tables["main"]
        edges = np.append(main["start"].to_numpy(), main["end"][-1])
        return {name: (edges, main[name].cast(pl.Float64).to_numpy()) for name in names}

    return lines


PROGRESS = ("success", "failed", "cancelled")


def progress_lines(result):
    main = result.tables["main"]
    values = {**{name: main[name] for name in PROGRESS}, "all": pl.Series([result.total] * len(main))}
    return {name: (main["time"].to_numpy(), v.to_numpy()[:-1].astype(float)) for name, v in values.items()}


def progress_rows(results):
    """A line for each way in which tasks ended, also when they all did so at the very end."""
    progress = results["progress"]
    last = {name: progress.tables["main"][name][-1] for name in PROGRESS}
    lines = [
        *(
            Line("progress", name, "line", lambda _, n=n: count(n))
            for name, n in last.items()
            if n or name == "success"
        ),
        Line("progress", "all", "line", lambda _: count(progress.total), dash=True),
    ]
    marks = lambda _: [(t, percent(s, 1)) for s, t in progress.tables["marks"].iter_rows() if t is not None and s < 1]
    return [row("progress", "progress", 92, lines=lines, marks=marks)]


def rate_lines(result):
    main = result.tables["main"]
    return {
        name: (np.append(rows["start"].to_numpy(), rows["end"][-1]), rows["rate"].to_numpy())
        for (name,), rows in main.partition_by("series", as_dict=True, maintain_order=True).items()
    }


ROUTES = ("manager to worker", "worker to worker", "url to worker", "worker to manager")


def route_rows(results):
    """A row for each way that data went, the one with the most first, and one for the transfers that wait for each
    other.
    """
    moved = [r for r in results["rate"].tables["whole"].iter_rows(named=True) if r["bytes"]]
    by = {way: [r for r in moved if r["series"].startswith(f"{way}, ")] for way in ROUTES}
    order = sorted((way for way in ROUTES if by[way]), key=lambda way: -sum(r["bytes"] for r in by[way]))
    label = CHARTS["throughput"]["rows"]["way"]["label"]
    out = [
        row(
            "throughput",
            "way",
            40 if n else 62,
            id=way.replace(" ", "-"),
            label=label.format(words_and_colour("routes", way)[0]),
            unit="bytes",  # its name says already that it is for each second
            lines=[Line("rate", r["series"], "stack", lambda _, n=r["bytes"]: size(n)) for r in by[way]],
        )
        for n, way in enumerate(order)
    ]
    return out + ([row("throughput", "open", 40)] if results["open"].total else [])


def cached_rows(results):
    """The kinds of files at the workers, and what one copy of each of them would be."""
    there = pick(results["cached"], "whole", "all", "mean")
    return [row("cached-bytes", "cached", 84), row("cached-bytes", "copied", 56)] if there else []


def copy_rows(results):
    return [row("copies", "copies", 76), row("copies", "lost", 40)] if results["copies"].total else []


def peer_rows(results):
    return [row("peer-transfers", "peers", 80)] if results["peers"].tables["totals"]["count"].sum() else []


LEAST_OF_A_DISK = 0.01  # below this part in use a picture of the disks says nothing, as on the page


def disk_rows(results):
    if not (results["disk"].tables["fullest"]["share"].max() or 0) >= LEAST_OF_A_DISK:
        return []

    def most(r, name):
        text = percent(r["disk"].tables["main"][name].max(), 1)
        if name == "p90":  # its name says already that it is a limit
            return text.replace("less than ", "")
        return text if text.startswith("less") else f"at most {text}"

    return [row("disk-use", "disk", 80, most)]


def core_rows(results):
    return [row("idle-cores", "idle", 50)] if (results["time"].tables["main"]["core_s"].sum() or 0) > 0 else []


def join_rows(results):
    there = pick(results["workers"], "whole", "connected", "high")
    return [row("worker-arrivals", "connected", 50), row("worker-arrivals", "changes", 56)] if there else []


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
        out.append(row("manager", "files", 50, lambda _, name: percent(whole[name], 1)))
    if results["manager"].counted:
        longest = {"longest": "answer_max_s", "median": "answer_p50_s"}
        out.append(row("manager", "answers", 50, lambda _, name: took(whole[longest[name]])))
    return out


def manager_time_rows(results):
    if not results["time"].tables["time"]["spent_s"].sum():
        return []

    def number(r, name):
        part = r["time"].tables["time"].row(by_predicate=pl.col("series") == name, named=True)
        return f"{percent(part['share'], 1)}, {duration(part['spent_s'])}"

    return [row("manager-time", "parts", 90, number), row("manager-time", "capacity", 70)]


# -------------------------------------------------------------------------------------------------------------- data


def ledger(facts, window, where):
    """What every core did, as rows whose core time in the range adds up to the picture and to the shares in its legend.

    The times are those of the log, also where a row reaches out of the range, and the words are those of the page.
    """
    tables = narrow(facts, where) if where else facts
    rows = tables["core_ledger"].select("session", "attempt", "start", "end", "cores", state=STATE)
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
TIMES, SIZES = (
    {name: words_and_colour("distribution", name)[0] for name in names}
    for names in (
        ("execution", "waiting", "response", "time until lost", "retrieval"),
        ("input size", "output size", "transfer speed", "retention", "other retention", "most copies"),
    )
)
SHOWS = CHARTS["host-use"]["choices"]["host-use.show"]

# fmt: off
FIGURES = {f.id: f for f in (
    figure("timeline", rows=[row("run-overview", "cores", 44)],  # the words and the numbers
           part="bars_of_attempts", data=ledger,
           choices=(choice("timeline", "rows", every=False), choice("timeline", "timeline.colours", every=False)),
           replaces="Task Execution Timeline"),
    figure("run-overview", rows=what_happened_rows, row_ids=("cores", "attempts", "queue", "workers"),
           replaces="Core Occupancy, Worker Capacity, Worker Concurrency, Worker Joins and Leaves"),
    figure("attempts-over-time",
           rows=[*(row("attempts-over-time", name, height, quiet=MEAN)
                   for name, height in {"running": 92, "queue": 44, "stages": 72}.items()),
                 row("attempts-over-time", "sent", 56)],
           replaces="Workflow Pressure, Task Concurrency, Waiting Retrieval by Worker"),
    figure("attempts-ended", rows=[row("attempts-ended", "ended", 88)],
           replaces="Task Throughput, Retry Pressure, Failure Timeline"),
    figure("progress", lines={"progress": progress_lines}, rows=progress_rows, row_ids=("progress",),
           replaces="Task Completion Percentiles"),
    figure("categories", draw="categories", data=main_of("categories")),
    figure("tries", draw="tries", data=main_of("tries"), replaces="Retry Pressure"),
    figure("waits", draw="waits", data=with_part(("queue", "waits", "main"), ("idle cores", "idle", "time"))),
    figure("times", params={"spread": lambda what: {"what": what}}, draw="times", data=main_of("spread"),
           choices=(Choice("times.what", TIMES),),
           replaces="Task Latency Distribution, Task Response Time, Task Execution Time, Task Retrieval Time"),
    figure("dependencies", draw="dependencies", data=main_of("feeds", "edges"),
           replaces="Task Dependencies, Task Dependents, Task Subgraphs"),
    figure("idle-cores", rows=core_rows, row_ids=("idle",), nothing="No worker was connected"),
    figure("worker-arrivals", rows=join_rows, row_ids=("connected", "changes"), nothing="No worker was connected",
           replaces="Worker Concurrency, Worker Joins and Leaves"),
    figure("host-use", params={"map": lambda show, order: {"order": order}}, draw="machines", data=machine_cells,
           choices=(choice("host-use", "host-use.show"), choice("host-use", "host-use.order", every=False)),
           replaces="Executing Tasks by Worker, Waiting Retrieval by Worker"),
    figure("lifetimes", draw="lifetimes", data=main_of("stays"), row_ids=("length",), replaces="Worker Lifetime"),
    figure("disk-use", lines={"disk": columns("max", "p90", "p50")}, rows=disk_rows, row_ids=("disk",),
           nothing="Less than 1% of each disk was in use", replaces="Worker Cache Occupancy"),
    figure("throughput", lines={"rate": rate_lines}, rows=route_rows,
           row_ids=(*(way.replace(" ", "-") for way in ROUTES), "open"), nothing="No data moved",
           replaces="Incoming Transfers, Outgoing Transfers, Transfer Throughput"),
    figure("routes", draw="routes", data=main_of("routes"), replaces="Cumulative Data"),
    figure("peer-transfers", rows=peer_rows, row_ids=("peers",), nothing="No worker sent a file to another",
           replaces="Outgoing Transfers"),
    figure("failed-transfers", draw="failures", data=main_of("peers", "errors")),
    figure("host-matrix", params={"pairs": lambda show: {}}, draw="matrix", data=main_of("pairs"),
           choices=(choice("host-matrix", "host-matrix.show"),), replaces="Transfer Throughput"),
    figure("cached-bytes", rows=cached_rows, row_ids=("cached", "copied"), nothing="Nothing was in the caches",
           replaces="Cumulative Data Created"),
    figure("input-cache-hits", draw="hits", data=main_of("hits")),
    figure("copies", rows=copy_rows, row_ids=("copies", "lost"), nothing="The run made no temporary file",
           replaces="Peak Replicas"),
    figure("file-sizes", params={"sizes": lambda what: {"what": what}}, draw="sizes", data=main_of("sizes"),
           choices=(Choice("file-sizes.what", SIZES),), replaces="File Sizes, File Retention Time"),
    figure("manager", lines={"manager": manager_lines}, rows=manager_rows, row_ids=("files", "answers"),
           nothing="The manager moved no file and asked no worker"),
    figure("manager-time", rows=manager_time_rows, row_ids=("parts", "capacity"),
           nothing="There is no performance log of this manager beside the debug log"),
)}
# fmt: on
