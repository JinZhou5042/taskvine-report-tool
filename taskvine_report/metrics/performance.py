"""Where the time of the manager went, from the performance log beside the debug log."""

import numpy as np
import polars as pl

from ..facts.performance import COUNTERS, LEVELS
from .core import bucketed, edges, level_columns, metric, show_levels, whole_microseconds

PARTS = ("application", "choosing", "sending", "receiving", "status", "internal", "polling")
REST = "not recorded"
LATE = 1e-4  # seconds.  The counters of a row are read one after the other, and so they can be this far apart
SPREAD = (
    "A row of the performance log says how long each part was since the row before, so that time is spread evenly "
    "between the two rows.  A part is counted when it ends, and a row that was written in the middle of one is joined "
    "with the next row."
)


def parts_between(rows):
    """The time of each row that can be used, and the part of each second between two of them that went into each part.

    A part that goes on while a row is written is missing in this row, and the next one has more than fits between the
    two.  From the start on the parts are never longer than the time that has passed.  So a row that has more time left
    over than a later one was written too early, and is left out.
    """
    at = rows["time"].to_numpy()
    spent = {name: rows[name].fill_null(0).to_numpy() for name in PARTS}
    alone = spent["sending"] - spent["choosing"]
    left = at - at[0] - sum(spent[name] for name in PARTS if name != "choosing")
    sound = ~(written_early(left) | written_early(alone)) & np.append(True, np.diff(at) > 0)
    at, length = at[sound], np.diff(at[sound])
    spent["sending"] = alone
    share = {name: np.diff(value[sound]) / length for name, value in spent.items()}
    return at, {**share, REST: np.maximum(1 - sum(share.values()), 0)}


def written_early(growing):
    """Where a number that only grows is larger than at a later row.  The first row always stays."""
    early = growing > np.minimum.accumulate(growing[::-1])[::-1] + LATE
    early[0] = False
    return early


@metric(
    "What did the manager spend its time on?",
    "Each part as a share of the real time of a step.  " + SPREAD,
    ("performance",),
    {
        **level_columns(
            "share",
            "application, choosing for the choice of a worker, sending without this choice, receiving, status for the "
            "messages of workers, internal, polling with the wait for news, and not recorded for time in no counter",
        ),
        "time": {
            "series": ("", "as in main"),
            "spent_s": ("s", "in the time range"),
            "share": ("share", "of the time range"),
        },
    },
)
def manager_time(result, facts, a, b):
    bounds, result.bucket_s = edges(a, b)
    rows = facts["performance"]
    result.counted = result.total = len(rows.filter(pl.col("time").is_between(a, b)))
    groups = {}
    if len(rows) > 1:
        at, shares = result.once("manager time", lambda: parts_between(rows))
        if rows["choosing"].null_count() == len(rows):
            del shares["choosing"]
        for name, share in shares.items():
            # Nothing is recorded before the first row and after the last one
            outside = float(name == REST)
            value = np.concatenate([[outside], share, [outside]])
            groups[name] = bucketed(np.append(min(a, at[0]) - 1, at), value, whole_microseconds(bounds))
    if not groups:
        nothing = np.zeros(len(bounds) - 1)
        groups = {name: (nothing, nothing, nothing) for name in (*PARTS, REST)}
    show_levels(result, groups, bounds)
    whole = result.tables["whole"]
    result.tables["time"] = whole.select("series", spent_s=pl.col("mean") * (b - a), share="mean")


@metric(
    "How many tasks can the manager keep running?",
    (
        "What TaskVine works out for each row of the performance log, held until the next row.  It divides the time "
        "that a task ran by the time that the manager spent on it.  Until the first task has ended it says 10."
    ),
    ("performance",),
    level_columns(
        "tasks",
        "last for the last task that ended, weighted for the same with the last task as 5 percent and the value before "
        "it as the rest, recent for the recent tasks together, which is never below 10",
    ),
)
def manager_capacity(result, facts, a, b):
    bounds, result.bucket_s = edges(a, b)
    rows = facts["performance"]
    result.counted = result.total = len(rows.filter(pl.col("time").is_between(a, b)))
    groups = {}
    for name in ("last", "weighted", "recent"):
        known = rows.select("time", value=f"capacity_{name}").drop_nulls()
        at, value = (known["time"].to_numpy(), known["value"].to_numpy()) if len(known) else (np.zeros(1), np.zeros(1))
        groups[name] = bucketed(at, value, whole_microseconds(bounds))
    show_levels(result, groups, bounds)


def columns_used(name):
    """The columns of the performance log that a metric is made from."""
    used = {"manager_time": COUNTERS, "manager_capacity": LEVELS}.get(name)
    return ["timestamp", *used] if used else []
