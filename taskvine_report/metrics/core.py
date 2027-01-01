"""What all metrics share, which is their output, the time window, the buckets, and the filter.

A metric is a pure function of the fact tables, a window of time, and a filter.  The pages, the paper figures, the
comparison and the terminal summary all call the same functions, so one number has one value.
"""

import json
import math
from collections import ChainMap
from dataclasses import dataclass, field

import numpy as np
import polars as pl

from ..arrays import ranks
from ..cache import make_once
from ..grammar.messages import RULES

MOST_BUCKETS = 200
MINUTE, HOUR, DAY = 60, 3600, 86400
WIDTHS = (  # of a bucket in seconds
    *(0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30),
    *(n * MINUTE for n in (1, 2, 5, 10, 15, 30)),
    *(n * HOUR for n in (1, 2, 4, 6, 12)),
    *(n * DAY for n in (1, 2, 7)),
)
FILTERS = {
    "kind": "workflow or recovery",
    "category": "category of the task",
    "host": "machine",
    "worker": "number of the worker",
    "result": "result of the attempt",
    "reason": "reason of the attempt",
}
METRICS = {}
AS_IT_IS = (({}, {}),)  # one question, without parameters and without a filter


@dataclass
class Metric:
    name: str
    about: str  # the question it answers
    counts: str  # what is counted and how the window applies
    uses: tuple  # fact tables
    params: dict  # name -> (default, meaning)
    filters: tuple  # names of FILTERS that change it
    tables: dict  # name -> {column: (unit, meaning)}
    function: object = field(repr=False)
    first: tuple = ()  # what the pages ask for a whole run when they open, as pairs (params, where)


@dataclass
class Result:
    metric: str
    window: tuple
    params: dict
    where: dict
    tables: dict  # name -> frame
    bucket_s: float = None
    counted: int = 0  # things that the tables show, for example attempts or files
    total: int = 0  # these and the ones that could not be shown, both after the filter
    left_out: list = field(default_factory=list)  # [count, why] for things that are not in the tables
    failed_checks: list = field(default_factory=list)  # checks that make this metric doubtful
    no_effect: list = field(default_factory=list)  # filters that these params do not follow, unlike others
    once: object = field(default=None, repr=False)  # once(key, make) keeps what make gives for the next window

    def to_dict(self):
        """Plain values for JSON.  Every table lists its columns with unit and meaning, and its data by column."""
        about = METRICS[self.metric].tables
        return {
            "metric": self.metric,
            "window": list(self.window),
            "params": self.params,
            "where": self.where,
            "bucket_s": self.bucket_s,
            "counted": self.counted,
            "total": self.total,
            "left_out": self.left_out,
            "failed_checks": self.failed_checks,
            "no_effect": self.no_effect,
            "tables": {
                name: {
                    "columns": [
                        {"name": c, "unit": about[name][c][0], "about": about[name][c][1]} for c in frame.columns
                    ],
                    "rows": len(frame),
                    "data": {c: frame[c].to_list() for c in frame.columns},
                }
                for name, frame in self.tables.items()
            },
        }


class TablesInUse(dict):
    """The tables that a metric gets, which are those that it names in uses."""

    def __init__(self, metric, tables, every=None):
        super().__init__({name: tables[name] for name in ("run", *metric.uses)})
        self.metric, self.every = metric, tables if every is None else every

    def every_session(self):
        """The connections that a filter leaves out too, since the other end of a transfer can be one of them."""
        return self.every["sessions"]

    def every_attempt(self):
        """The same for attempts, since the ones at a machine are compared with those at all others."""
        return self.every["attempts"]

    def __missing__(self, table):
        raise LookupError(f"the metric {self.metric.name} reads the table {table}, which has to stand in its uses")


def without_nan(value):
    """The value without numbers that JSON does not have.  They would be a mistake in a metric, and unknown is null."""
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {k: without_nan(v) for k, v in value.items()}
    return [without_nan(v) for v in value] if isinstance(value, (list, tuple)) else value


def as_json(value):
    """The text that goes to a page."""
    try:
        return json.dumps(value, allow_nan=False, ensure_ascii=False, separators=(",", ":"))
    except ValueError:
        return json.dumps(without_nan(value), allow_nan=False, ensure_ascii=False, separators=(",", ":"))


def question_key(name, params, where):
    """The same question always has the same key, also when it names a parameter that has its default value."""
    params = {name: params.get(name, default) for name, (default, _) in METRICS[name].params.items()}
    where = {name: sorted(map(str, values)) for name, values in where.items() if values}
    return json.dumps([name, params, where], sort_keys=True)


def metric(about, counts, uses, tables, params=None, filters=(), first=()):
    """Registers a function as the metric with its name.

    A metric that can be limited to a machine can also be limited to a worker.  first has the questions about it that
    the pages ask when they open, whose answers are made while a large log is parsed.
    """
    filters = [f for name in filters for f in ((name, "worker") if name == "host" else (name,))]

    def register(function):
        METRICS[function.__name__] = Metric(
            function.__name__, about, counts, tuple(uses), params or {}, tuple(filters), tables, function, tuple(first)
        )
        return function

    return register


def compute(facts, name, window=None, where=None, **params):
    """Runs a metric.  A window is a pair of seconds, a filter is {name: [values]}."""
    result = compute_without_checks(facts, name, window, where, **params)
    result.failed_checks = failed_checks(facts, name)
    return result


def failed_checks(facts, name):
    """The checks that make a metric doubtful."""
    bad = facts["checks"].filter(~pl.col("ok"))
    return [
        check
        for check, tables in bad.select("name", "tables").iter_rows()
        if set(tables.split(", ")) & set(METRICS[name].uses)
    ]


def compute_without_checks(facts, name, window=None, where=None, **params):
    """The same without a look at the checks, which are made last in a parse."""
    m = METRICS[name]
    length = facts["run"]["duration_s"][0]
    a, b = window or (0.0, length)
    a, b = max(0.0, float(a)), min(float(b), length)
    if b < a:
        raise ValueError(f"the time range ends at {b} before it starts at {a}")
    where = {k: list(v) for k, v in (where or {}).items() if v}
    if unknown := set(where) - set(m.filters):
        raise ValueError(f"{name} has no filter {sorted(unknown)}")
    if unknown := set(params) - set(m.params):
        raise ValueError(f"{name} has no parameter {sorted(unknown)}")
    given = {k: params.get(k, default) for k, (default, _) in m.params.items()}
    result = Result(
        name,
        (a, b),
        given,
        where,
        {},
        once=lambda key, make: make_once(facts, (key, json.dumps(where, sort_keys=True)), make),
    )
    tables = narrow(facts, where) if where else facts
    try:
        m.function(result, TablesInUse(m, tables, facts), a, b, **given)
    except pl.exceptions.PanicException as error:  # it is no Exception, and would get past those who say what is wrong
        raise RuntimeError(str(error)) from error
    for table, frame in result.tables.items():
        if set(frame.columns) != set(m.tables[table]):
            raise ValueError(
                f"{name}.{table} has columns {sorted(set(frame.columns) ^ set(m.tables[table]))} that "
                f"differ from its description"
            )
        result.tables[table] = frame.select(list(m.tables[table]))
    return result


def sources(name):
    """The messages of the log that a metric is made from, in the wording of the grammar table."""
    made_of = {"core_ledger": ("sessions", "attempts", "libraries"), "cluster": ("sessions", "attempts", "waits")}
    tables = {source for table in METRICS[name].uses for source in made_of.get(table, (table,))}
    return sorted(
        {
            rule.pattern
            for rule in RULES
            for use in rule.use.values()
            if use[0] not in "=-"
            for place in use.split(", ")
            if place.split(".")[0] in tables
        }
    )


NARROWED = (  # the tables that narrow() may change
    "sessions",
    "tasks",
    "attempts",
    "core_ledger",
    "libraries",
    "transfers",
    "replicas",
    "task_files",
    "waits",
    "heartbeats",
)


def narrow(facts, where):
    """The fact tables with only the sessions, tasks and attempts that pass the filter.

    Cores of these sessions that other attempts hold stay in the ledger with the state other, since they are neither
    idle nor gone.
    """
    out = ChainMap({}, facts)
    if "host" in where or "worker" in where:
        if "host" in where:
            out["sessions"] = out["sessions"].filter(pl.col("host").is_in(where["host"]))
        if "worker" in where:
            out["sessions"] = out["sessions"].filter(pl.col("worker").is_in([int(w) for w in where["worker"]]))
        keep = out["sessions"]["session"].implode()
        for name in ("attempts", "core_ledger", "libraries", "replicas", "heartbeats"):
            out[name] = out[name].filter(pl.col("session").is_in(keep))
        out["transfers"] = out["transfers"].filter(
            pl.col("source_session").is_in(keep) | pl.col("dest_session").is_in(keep)
        )
    own = {k: v for k, v in where.items() if k not in ("host", "worker")}
    for name, values in own.items():
        out["attempts"] = out["attempts"].filter(pl.col(name).is_in(values))
    if own:
        mine = pl.col("attempt").is_null() | pl.col("attempt").is_in(out["attempts"]["attempt"].implode())
        nothing = pl.lit(None, pl.String)
        out["core_ledger"] = (
            out["core_ledger"]
            .with_columns(mine=mine)
            .with_columns(
                state=pl.when("mine").then("state").otherwise(pl.lit("other")),
                kind=pl.when("mine").then("kind").otherwise(nothing),
                result=pl.when("mine").then("result").otherwise(nothing),
            )
            .drop("mine")
        )
    if where:
        tasks = out["tasks"]
        for name in ("kind", "category"):
            if name in where:
                tasks = tasks.filter(pl.col(name).is_in(where[name]))
        if set(where) & {"host", "worker", "result", "reason"}:
            tasks = tasks.filter(pl.col("task").is_in(out["attempts"]["task"].unique().implode()))
        out["tasks"] = tasks
        keep = tasks["task"].implode()
        out["waits"] = out["waits"].filter(pl.col("task").is_in(keep))
        out["task_files"] = out["task_files"].filter(pl.col("attempt").is_in(out["attempts"]["attempt"].implode()))
    return out


# ------------------------------------------------------------------------------------------------------------- time


def edges(a, b):
    """Edges of the buckets of a window.  The width depends on the length of the window alone."""
    width = next((w for w in WIDTHS if (b - a) / w <= MOST_BUCKETS), WIDTHS[-1])
    first, last = int(np.floor(a / width + 1e-9)) + 1, int(np.ceil(b / width - 1e-9))
    inner = np.arange(first, max(first, last)) * width
    return np.concatenate([[a], inner[(inner > a) & (inner < b)], [b]]), width


def inside(frame, a, b, length, column):
    """Rows whose event falls into the window, so that windows side by side share no event."""
    last = pl.col(column) <= b if b >= length else pl.col(column) < b
    return frame.filter((pl.col(column) >= a) & last)


def open_connections(facts, a, b):
    """The connections that were open in a window, with those that ended at its first moment, which belong to it."""
    begun = pl.col("connected") < b if b < facts["run"]["duration_s"][0] else pl.lit(True)
    return facts["sessions"].filter(begun & (pl.col("end") >= a))


def overlapping(frame, a, b, start="start", end="end"):
    """Rows of which a part is in the window, with their own start and end."""
    return frame.filter((pl.col(end) > a) & (pl.col(start) < b))


def clip(frame, a, b, start="start", end="end"):
    """Rows cut to the window."""
    return overlapping(frame, a, b, start, end).with_columns(pl.col(start).clip(a, b), pl.col(end).clip(a, b))


def bucketed(at, value, bounds):
    """Mean over time, lowest and highest value of a step function in each bucket.  It is 0 before its first time."""
    if at[0] > bounds[0]:
        at, value = np.append(bounds[0], at), np.append(0.0, value)
    left, right = bounds[:-1], bounds[1:]
    area = np.append(0.0, np.cumsum(value[:-1] * np.diff(at))) if len(at) > 1 else np.zeros(1)

    def total(x):
        n = np.clip(np.searchsorted(at, x, side="right") - 1, 0, None)
        return area[n] + value[n] * np.maximum(x - at[n], 0)

    span = np.maximum(right - left, 1e-12)
    first = np.clip(np.searchsorted(at, left, side="right") - 1, 0, None)
    last = np.maximum(np.searchsorted(at, right, side="left"), first + 1)
    pairs = np.stack([first, last], axis=1).ravel()
    padded = np.append(value, value[-1])
    low = np.minimum.reduceat(padded, pairs)[::2]
    high = np.maximum.reduceat(padded, pairs)[::2]
    return (total(right) - total(left)) / span, low, high


def whole_microseconds(bounds):
    """Edges in whole microseconds like all times, so that the end of a window is not a moment too late."""
    return np.rint(bounds * 1e6) / 1e6


def series(rows, bounds, start="start", end="end", weight=None):
    return series_of({"all": rows}, bounds, start, end, weight)["all"]


def series_of(groups, bounds, start="start", end="end", weight=None, total=None):
    """Mean, lowest and highest value in each bucket for {name: rows}, where a row counts from its start to its end.
    With a name for the total there is also a line for all rows together."""
    return in_buckets(
        lines_of(groups, start, end, weight),
        bounds,
        {**{name: [name] for name in groups}, **({total: list(groups)} if total else {})},
    )


def lines_of(groups, start="start", end="end", weight=None):
    """The number of open rows, or the sum of their weights, from each time on, as (times, {name: values}).

    A run can have millions of starts and ends, so they are put in order only once for all names.
    """
    frames = list(groups.values())
    column = lambda name: np.concatenate([f[name].to_numpy() for f in frames]) if frames else np.zeros(0)
    return lines_by(
        list(groups),
        np.repeat(np.arange(len(frames)), [len(f) for f in frames]),
        column(start),
        column(end),
        column(weight).astype(float) if weight else None,
    )


def lines_by(names, group, starts, ends, weights=None, exact_zero=False):
    """The same for rows that have the place of their name in a list.

    With exact_zero nothing is left over where no row is open, for a single name.
    """
    if not len(group):
        return np.zeros(1), dict.fromkeys(names, np.zeros(1))
    weights = np.ones(len(group)) if weights is None else weights
    time = np.rint(np.concatenate([starts, ends]) * 1e6).astype(np.int64)
    time, place = ranks(time)
    begins, stops = place[: len(starts)], place[len(starts) :]  # the places of their times among the distinct times

    def level(rows, weights):
        """The sum of the weights of the open ones of these rows from each time on."""
        come, go = (np.bincount(at[rows], weights[rows], len(time)) for at in (begins, stops))
        # Weights are cores in millionths, so what adding many of them leaves behind that is taken away
        return np.round(np.cumsum(come - go), 6) + 0.0

    lines = {}
    for n, name in enumerate(names):
        mine = group == n
        lines[name] = level(mine, weights) if mine.any() else None
    if exact_zero:
        lines[names[0]][level(slice(None), np.ones(len(group))) <= 0] = 0.0
    return time / 1e6, lines


def in_buckets(lines, bounds, names):
    """Mean, lowest and highest value in each bucket for {name: [lines that are added]}, from what lines_of gives."""
    at, values = lines
    bounds = whole_microseconds(bounds)
    first, last = (
        max(int(np.searchsorted(at, bounds[0], side="right")) - 1, 0),
        int(np.searchsorted(at, bounds[-1], side="left")) + 1,
    )
    at, out = at[first:last], {}
    for name, parts in names.items():
        parts = [values[p][first:last] for p in parts if values[p] is not None]
        out[name] = (
            bucketed(at, np.sum(parts, axis=0), bounds)
            if parts and len(at)
            else bucketed(np.zeros(1), np.zeros(1), bounds)
        )
    return out


def over_time(groups, bounds):
    """One long table from {series: (mean, low, high)}."""
    return pl.concat(
        [
            pl.DataFrame(
                {
                    "start": bounds[:-1],
                    "end": bounds[1:],
                    "series": [name] * (len(bounds) - 1),
                    "mean": mean,
                    "low": low,
                    "high": high,
                },
                schema_overrides={"series": pl.String},
            )
            for name, (mean, low, high) in groups.items()
        ]
    )


def show_levels(result, groups, bounds):
    """The two tables of a metric with lines, its buckets and the whole window."""
    span = np.maximum(np.diff(bounds), 1e-12)
    result.tables["main"] = over_time(groups, bounds)
    result.tables["whole"] = pl.DataFrame(
        {
            "series": list(groups),
            "mean": [float((mean * span).sum() / span.sum()) for mean, _, _ in groups.values()],
            "low": [float(low.min()) for _, low, _ in groups.values()],
            "high": [float(high.max()) for _, _, high in groups.values()],
        }
    )


def totals(result, name="totals", by="series", value="count"):
    """All buckets together, in the order of the table."""
    result.tables[name] = result.tables["main"].group_by(by, maintain_order=True).agg(pl.col(value).sum())


def counts_over_time(rows, column, bounds, names, value=None):
    """Events in each bucket for each name in names, as a long table that also has the zeros."""
    out = []
    for name in names:
        mine = rows.filter(pl.col("series") == name)
        n = np.clip(np.searchsorted(bounds, mine[column].to_numpy(), side="right") - 1, 0, len(bounds) - 2)
        count = np.bincount(n, minlength=len(bounds) - 1)
        extra = (
            {value: np.bincount(n, weights=mine[value].fill_null(0).to_numpy(), minlength=len(bounds) - 1)}
            if value
            else {}
        )
        out.append(
            pl.DataFrame(
                {
                    "start": bounds[:-1],
                    "end": bounds[1:],
                    "series": [name] * (len(bounds) - 1),
                    "count": count,
                    **extra,
                },
                schema_overrides={"series": pl.String},
            )
        )
    if not out:
        return pl.DataFrame(
            schema={
                "start": pl.Float64,
                "end": pl.Float64,
                "series": pl.String,
                "count": pl.Int64,
                **({value: pl.Float64} if value else {}),
            }
        )
    return pl.concat(out)


SUMMARY = {
    "n": ("count", "values"),
    "sum": ("same", "all values together"),
    "p50": ("same", "median"),
    "p90": ("same", "90th percentile"),
    "p99": ("same", "99th percentile"),
    "max": ("same", "largest"),
    "min": ("same", "smallest"),
}


def summary(column):
    """Expressions for the columns of SUMMARY."""
    c = pl.col(column)
    return [
        c.count().cast(pl.Int64).alias("n"),
        c.sum().cast(pl.Float64).alias("sum"),
        *(c.quantile(q, "linear").cast(pl.Float64).alias(n) for q, n in ((0.5, "p50"), (0.9, "p90"), (0.99, "p99"))),
        c.max().cast(pl.Float64).alias("max"),
        c.min().cast(pl.Float64).alias("min"),
    ]


BUCKET = {"start": ("s", "start of the step"), "end": ("s", "end of the step")}
LEVELS = {
    **BUCKET,
    "series": ("", "name of the line"),
    "mean": ("", "mean over time"),
    "low": ("", "lowest value"),
    "high": ("", "highest value"),
}


def level_columns(unit, names="name of the line"):
    """The descriptions of the tables that show_levels makes."""
    main = {
        c: (unit if c in ("mean", "low", "high") else u, names if c == "series" else m) for c, (u, m) in LEVELS.items()
    }
    return {
        "main": main,
        "whole": {c: (u, m + " in the time range" if u else m) for c, (u, m) in main.items() if c not in BUCKET},
    }


def total_of(unit):
    """The description of the table that totals makes."""
    return {"series": ("", "as in main"), "count": (unit, "in the time range")}


def summaries(unit):
    return {c: (unit if u == "same" else u, m) for c, (u, m) in SUMMARY.items()}
