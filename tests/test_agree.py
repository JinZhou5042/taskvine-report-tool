"""All places that show the same thing show the same number, in every time range and with every filter.

Each function below is one thing, and gives its number as every metric and every list has it.  A metric that has no such
filter is left out, as on the pages.  The ranges are random, and half of their borders lie exactly on an event.
"""

import functools
import random

import numpy as np
import polars as pl
import pytest

from taskvine_report import lists as tables
from taskvine_report.cache import CachedTables
from taskvine_report.facts import read_facts
from taskvine_report.formatting import ENDS
from taskvine_report.metrics import METRICS, compute
from taskvine_report.metrics.data import FAILED_TRANSFER
from taskvine_report.metrics.workers import WAYS
from tests.logs import INVENTED, PUBLIC, REAL, there

LOGS = [
    *(INVENTED / name for name in ("killed-worker", "killed-library", "missing-input", "failures", "killed-manager")),
    *(PUBLIC / name for name in ("fork-lose-worker", "fork-vault-reads")),
    *(REAL / name for name in ("trijet", "lpc")),
]
RANGES = 12


class Asked:
    """The answers about one time range with one filter.  What cannot be filtered so is None."""

    def __init__(self, facts, window, where):
        self.facts, self.window, self.where = facts, window, where

    @functools.cache
    def table(self, metric, table="main", kind=None, **params):
        where = {**self.where, **({"kind": [kind]} if kind and "kind" in METRICS[metric].filters else {})}
        if set(where) - set(METRICS[metric].filters):
            return None
        return compute(self.facts, metric, self.window, where, **params).tables[table]

    def sum(self, metric, column, rows=None, **more):
        """The sum of a column over some rows of a table."""
        frame = self.table(metric, **more)
        return None if frame is None else (frame if rows is None else frame.filter(rows))[column].sum()

    def listed(self, table, where=None, ended=True):
        """How many rows the Explorer has, with the filter of the page where the list has such a column."""
        where = {**self.where, **(where or {})}
        if set(where) - set(tables.schema_of(self.facts, table)):
            return None
        return tables.page(self.facts, table, self.window, where, size=1, ended=ended)["matched"]


of = lambda column, *values: pl.col(column).is_in(values)


def attempts_without_success(ask):
    reasons = ~of("series", "success", "cancelled", "recovery")
    own = {"kind": "workflow"}
    return {
        "by result": ask.sum("attempts_ended", "count", of("series", "failed"), table="totals", by="result", **own),
        "by reason": ask.sum("attempts_ended", "count", reasons, table="totals", by="reason", **own),
        "categories": ask.sum("categories", "failed_attempts"),
        "list": ask.listed("attempts", {"kind": ["workflow"], "result": ["failed"]}),
    }


def attempts_of_machines(ask):
    """A machine counts recovery attempts too."""
    return {
        "machines": ask.sum("hosts", "failed"),
        "machines over time": ask.sum("machine_map", "failed"),
        "by result": ask.sum("attempts_ended", "count", of("series", "failed"), table="totals", by="result"),
        "list": ask.listed("attempts", {"result": ["failed"]}),
    }


def tasks_ended(ask):
    return {
        "categories": ask.sum("categories", "tasks"),
        "list": None if "host" in ask.where else ask.listed("tasks", {"kind": ["workflow"]}),
    }


def waits_ended(ask):
    main = ask.sum("wait_states", "waits", kind="workflow")
    return {
        "by state": main,
        "in all": ask.sum("wait_states", "waits", table="whole", kind="workflow"),
        "list": ask.listed("waits", {"kind": ["workflow"]}),
        "list by state": None
        if main is None
        else ask.listed("waits", {"kind": ["workflow"], "state": ask.table("wait_states")["state"].to_list()}),
    }


def connections(ask):
    """Those that were open in the range."""
    came = ask.sum("joins_leaves", "count", of("series", "joined"), table="totals")
    return {
        "came and there before": None if came is None else came + ask.sum("joins_leaves", "before", table="whole"),
        "machines": ask.sum("hosts", "sessions"),
        "again and again": ask.sum("reconnects", "sessions", table="whole"),
        "how long they stayed": ask.sum("lifetimes", "sessions", table="groups"),
        "what they offered": ask.sum("resources", "of", table="never"),
    }


def connections_ended(way, ask):
    return {
        "came and left": ask.sum("joins_leaves", "count", of("series", *ENDS[way]), table="totals"),
        "machines": ask.sum("hosts", way),
        "again and again": ask.sum("reconnects", way, table="whole"),
        "list": ask.listed("sessions", {"left_reason": list(ENDS[way])}),
        "how long they stayed": ask.sum("lifetimes", "sessions", of("group", *ENDS[way]), table="groups"),
    }


def transfers_between_workers(ask):
    peers = of("route", "worker to worker")
    send = receive = None
    if not ask.where:
        send, receive = ask.sum("host_transfers", "sent"), ask.sum("host_transfers", "received")
    return {
        "ways": ask.sum("routes", "transfers", peers),
        "over time": ask.sum("peer_transfers", "count", table="totals"),
        "by place": ask.sum("peer_transfers", "transfers", table="places"),
        "pairs": ask.sum("host_matrix", "transfers"),
        "sent": send,
        "received": receive,
        "list": ask.listed("transfers", {"route": ["worker to worker"]}),
    }


def transfers_that_failed(ask):
    send = receive = None
    if not ask.where:
        send, receive = ask.sum("host_transfers", "send_failed"), ask.sum("host_transfers", "receive_failed")
    return {
        "ways": ask.sum("routes", "failed", of("route", "worker to worker")),
        "over time": ask.sum(
            "peer_transfers", "count", of("series", "needed failed", "extra copy failed"), table="totals"
        ),
        "by place": ask.sum("peer_transfers", "failed", table="places"),
        "errors": ask.sum("peer_transfers", "transfers", table="errors"),
        "sources": ask.sum("peer_transfers", "failed", table="sources"),
        "pairs": ask.sum("host_matrix", "failed"),
        "sent": send,
        "received": receive,
        "machines": None if "host" in ask.where else ask.sum("hosts", "sends_failed"),  # both ends are in the others
        "list": ask.listed("transfers", {"route": ["worker to worker"], "result": FAILED_TRANSFER}),
    }


def lost_files(ask):
    return {
        "over time": ask.sum("files_lost", "count", of("series", "lost"), table="totals"),
        "whole": ask.sum("files_lost", "files", table="whole"),
        "by machine": ask.sum("files_lost", "files", ~pl.col("at_end"), table="events"),
    }


def core_time(use, state, column, ask):
    """Seconds of cores, which can differ by what a sum of many rows rounds away."""
    span = ask.window[1] - ask.window[0]
    line = {"lost": "failed"}.get(use, use)  # what is useful has two lines there
    mean = None if use == "useful" else ask.sum("core_states", "mean", of("series", line), table="whole")
    return {
        "where it went": ask.sum("core_time", "core_s", None if use == "connected" else of("use", use)),
        "over time": None if mean is None else mean * span,
        "timeline": ask.sum("core_states", "core_s", of("state", *state), table="time") if state else None,
        "machines": ask.sum("hosts", column) if column else None,
        "idle": ask.sum("idle_states", "core_s", table="time") if use == "idle" else None,
    }


def idle_cores_asked_for(ask):
    return {
        "core time": ask.sum("core_time", "queued_core_s"),
        "idle": ask.sum("idle_states", "core_s", of("state", "tasks waited"), table="time"),
    }


def attempts_at_workers(ask):
    """The mean of them.  The stages of an attempt leave nothing out."""
    return {
        "load": ask.sum("load", "mean", of("series", "at the workers"), table="whole"),
        "stages": ask.sum("attempt_stages", "mean", table="whole"),
    }


THINGS = {
    "failed attempts": attempts_without_success,
    "attempts of machines failed": attempts_of_machines,
    "tasks that ended": tasks_ended,
    "waits that ended": waits_ended,
    "connections": connections,
    **{f"connections, {way}": functools.partial(connections_ended, way) for way in WAYS},
    "transfers between workers": transfers_between_workers,
    "transfers between workers that failed": transfers_that_failed,
    "lost files": lost_files,
    "connected cores": functools.partial(core_time, "connected", None, "core_s"),
    "idle cores": functools.partial(core_time, "idle", ["idle"], "idle_core_s"),
    "cores failed": functools.partial(core_time, "lost", ["failed"], "lost_core_s"),
    "idle cores asked for": idle_cores_asked_for,
    "attempts at the workers": attempts_at_workers,
}


def questions(facts, rng):
    """Random time ranges with and without a filter."""
    length = facts["run"]["duration_s"][0]
    events = np.concatenate(
        [
            facts[table][column].drop_nulls().to_numpy()
            for table, column in (("attempts", "end"), ("sessions", "left"), ("transfers", "ended"), ("waits", "end"))
        ]
    )
    at = lambda: rng.choice(events) if len(events) and rng.random() < 0.5 else round(rng.uniform(0, length), 6)
    filters = {"host": facts["sessions"]["host"], "category": facts["tasks"]["category"]}
    yield (0.0, length), {}
    for n in range(RANGES):
        name = (None, "host", "category")[n % 3]
        known = filters[name].drop_nulls().unique().sort().to_list() if name else []
        window = tuple(sorted(float(at()) for _ in range(2))) if n % 6 else (0.0, length)
        yield window, {name: rng.sample(known, min(len(known), rng.randint(1, 2)))} if known else {}


@pytest.mark.parametrize("log", LOGS, ids=lambda log: log.name)
def test_every_place_has_the_same_number(log):
    facts, wrong = CachedTables(read_facts(there(log))[0]), []
    for window, where in questions(facts, random.Random(log.name)):
        ask = Asked(facts, window, where)
        for name, numbers in THINGS.items():
            found = {place: number for place, number in numbers(ask).items() if number is not None}
            # Numbers of things have to be the same, and only sums of core seconds can differ by what was rounded
            apart = max(found.values(), default=0) - min(found.values(), default=0)
            if apart > (1e-5 * max(1, *found.values()) if any(type(n) is float for n in found.values()) else 0):
                wrong.append((name, window, where, found))
    assert not wrong, "\n".join(map(str, wrong[:40]))
    assert None not in compute(facts, "peer_transfers").tables["sources"]["host"]
