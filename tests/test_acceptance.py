"""The two real runs that the numbers of this project are checked against.

They are too large and too private for the repository.  Set VINE_REAL_LOGS to a folder with trijet/vine-logs/debug and
lpc/vine-logs/debug to run these tests.  Every number is checked twice, once in the fact tables and once in
recount.py, which reads the raw log on its own.
"""

import polars as pl
import pytest

from taskvine_report.facts import read_facts
from tests.logs import REAL, there
from tests.recount import recount

GIB = 2**30

# The table of the plan, with three corrections that the raw logs prove.
#
# First worker.  The plan has 95.16 and 95.74 s.  In trijet the manager starts at 10:49:01.09 and the first worker is
# connected at 10:50:36.23, in lpc at 20:11:59.65 and 20:13:33.29.  The transactions of both runs say 95.137 and 93.637.
#
# Core time of lpc, its end.  The plan has 13,231 core seconds, because it stops at the last change of a task at
# 20:45:57.13.  Nine workers with two cores each stay connected until the last line of the manager at 20:46:00.59.
#
# Core time of lpc, its split.  When a library ends on a worker while a call still waits to be fetched, TaskVine gives
# the cores to the next call.  Both then hold the same core.  The plan counts 129.5 core seconds twice and takes them
# out of the idle time.  In the ledger a core has one owner, so useful, lost, waiting and idle are 12.4, 42.4, 0.4 and
# 44.8 and not 12.5, 43.4, 0.4 and 43.8.
WANTED = {
    "trijet": {
        "tasks": 5534,
        "tasks done": 5534,
        "attempts": 7114,
        "attempts failed": 1580,
        "failure reasons": {"worker lost": 1540, "forsaken": 40},
        "recovery tasks": 759,
        "recovery done": 748,
        "recovery attempts": 776,
        "recovery failed": 28,
        "leaves": {"lost": 376, "idle exit": 419, "released": 120, "kicked": 5},
        "still connected": 0,
        "sessions": 920,
        "sessions without a task": 495,
        "core seconds": 30338538,
        "core share": {"useful": 38.7, "lost": 11.5, "waiting for retrieval": 0.0, "idle": 49.8},
        "idle that tasks could fill": 2.2,
        "peer transfers": 17361,
        "peer transfers ok": 17243,
        "peer GiB": 3312.7,
        "needed": [4995, 913.5],
        "extra copies": [12366, 2399.3],
        "cross machine": [16983, 16865],
        "refused": 0,
        "first worker": 95.14,
        "libraries": [2481, 2469],
        "most attempts of a task": 12,
    },
    "lpc": {
        "tasks": 377,
        "tasks done": 377,
        "attempts": 7991,
        "attempts failed": 7614,
        "failure reasons": {"forsaken": 5158, "worker lost": 2453, "output not fetched": 3},
        "recovery tasks": 0,
        "recovery done": 0,
        "recovery attempts": 0,
        "recovery failed": 0,
        "leaves": {"kicked": 1210},
        "still connected": 9,
        "sessions": 1219,
        "sessions without a task": 4,
        "core seconds": 13293,
        "core share": {"useful": 12.5, "lost": 43.4, "waiting for retrieval": 0.4, "idle": 43.8},
        "idle that tasks could fill": 93.6,
        "peer transfers": 6127,
        "peer transfers ok": 315,
        "peer GiB": 0.0,
        "needed": [6127, 0.0],
        "extra copies": [0, 0.0],
        "cross machine": [5812, 0],
        "refused": 5666,
        "first worker": 93.64,
        "libraries": [7626, 1725],
        "most attempts of a task": 179,
    },
}
LEDGER = {
    "trijet": WANTED["trijet"]["core share"],
    "lpc": {"useful": 12.4, "lost": 42.4, "waiting for retrieval": 0.4, "idle": 44.8},
}
FILLABLE = {"trijet": 2.2, "lpc": 93.8}


@pytest.fixture(scope="module", params=["trijet", "lpc"])
def real(request):
    log = there(REAL / request.param) / "vine-logs"
    runs = read_facts(log)
    assert len(runs) == 1
    return request.param, runs[0], recount(log / "debug")


def numbers(facts):
    """The same numbers from the fact tables."""
    tasks, attempts, sessions, transfers = (facts[t] for t in ("tasks", "attempts", "sessions", "transfers"))
    mine, again = (tasks.filter(pl.col("kind") == kind) for kind in ("workflow", "recovery"))
    sent, resent = (attempts.filter(pl.col("kind") == kind) for kind in ("workflow", "recovery"))
    failed = sent.filter(pl.col("result") == "failed")
    peers = transfers.filter(pl.col("route") == "worker to worker")
    good = peers.filter(pl.col("result") == "ok")
    cross = peers.filter(~pl.col("same_machine"))
    size = lambda frame: round((frame["bytes"].sum() or 0) / GIB, 1)
    count = lambda frame: dict(frame.drop_nulls().value_counts().iter_rows())
    return {
        "tasks": len(mine),
        "tasks done": len(mine.filter(pl.col("result") == "success")),
        "attempts": len(sent),
        "attempts failed": len(failed),
        "failure reasons": count(failed["reason"]),
        "recovery tasks": len(again),
        "recovery done": len(again.filter(pl.col("result") == "success")),
        "recovery attempts": len(resent),
        "recovery failed": len(resent.filter(pl.col("result") == "failed")),
        "leaves": count(sessions["left_reason"]),
        "still connected": sessions["left"].null_count(),
        "sessions": len(sessions),
        "sessions without a task": len(sessions.filter((pl.col("attempts") == 0) & (pl.col("libraries") == 0))),
        "peer transfers": len(peers),
        "peer transfers ok": len(good),
        "peer GiB": size(good),
        "needed": [len(x := peers.filter(pl.col("purpose") == "needed")), size(x.filter(pl.col("result") == "ok"))],
        "extra copies": [
            len(x := peers.filter(pl.col("purpose") == "extra copy")),
            size(x.filter(pl.col("result") == "ok")),
        ],
        "cross machine": [len(cross), len(cross.filter(pl.col("result") == "ok"))],
        "refused": len(peers.filter(pl.col("error").str.contains("Connection refused"))),
        "first worker": round(sessions["connected"].min(), 2),
        "libraries": [len(facts["libraries"]), facts["libraries"]["started"].count()],
        "most attempts of a task": tasks["attempts"].max(),
    }


def test_recount_of_the_raw_log(real):
    name, _, counted = real
    wanted = WANTED[name]
    assert {key: counted[key] for key in wanted} == wanted


def test_fact_tables(real):
    name, facts, _ = real
    found = numbers(facts)
    assert found == {key: WANTED[name][key] for key in found}


def test_core_time(real):
    name, facts, counted = real
    ledger = facts["core_ledger"].with_columns(core_s=(pl.col("end") - pl.col("start")) * pl.col("cores"))
    total = ledger["core_s"].sum()
    assert round(total) == WANTED[name]["core seconds"]
    before = pl.col("state").is_in(["sent", "running"])
    good = pl.col("result") == "success"
    parts = {
        "useful": before & good,
        "lost": before & ~good,
        "waiting for retrieval": pl.col("state") == "retrieving",
        "idle": pl.col("state") == "idle",
    }
    share = {key: ledger.filter(rule)["core_s"].sum() for key, rule in parts.items()}
    assert {key: round(100 * value / total, 1) for key, value in share.items()} == LEDGER[name]
    assert round(100 * ledger["queued_core_s"].sum() / share["idle"], 1) == FILLABLE[name]
    # Without what the simple count has twice, both ways agree.  A core that was handed over stays with its new owner,
    # which leaves up to one thousandth of difference.
    used = sum(counted["core seconds by use"].values()) - counted["core seconds counted twice"]
    assert abs(total - share["idle"] - used) < total / 1000


def test_checks(real):
    _, facts, _ = real
    assert facts["checks"].filter(~pl.col("ok")).rows() == []


def test_queue_and_load_of_lpc(real):
    name, facts, _ = real
    if name != "lpc":
        pytest.skip("only written down for lpc")
    cluster, length = facts["cluster"], facts["run"]["duration_s"][0]
    early = cluster.filter(pl.col("time").is_between(17.5, 93))
    assert early["waiting"].unique().to_list() in ([], [10])
    assert cluster.filter(pl.col("time") <= 17.5)["waiting"][-1] == 10
    last_change = 2037.48  # the plan takes the mean up to the last change of a task
    span = pl.col("time").shift(-1).fill_null(length).clip(0, last_change) - pl.col("time").clip(0, last_change)
    mean = cluster.select(
        (pl.col("running") * span).sum() / last_change, retrieving=(pl.col("retrieving") * span).sum() / last_change
    )
    # The plan has 3.26 running, and the attempts that a worker gave back waited in it as if they had a result
    assert abs(mean["running"][0] - 3.64) < 0.0364 and abs(mean["running"][0] + mean["retrieving"][0] - 3.67) < 0.0367
