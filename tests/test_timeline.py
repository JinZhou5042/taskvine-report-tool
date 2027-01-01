"""The timeline against the numbers of the metrics, the table of the attempts, and the lines of the log."""

import os
import pathlib
import re
import shutil
from datetime import datetime

import polars as pl
import pytest

from taskvine_report.facts.schema import TABLES
from taskvine_report.metrics import compute
from taskvine_report.metrics.timeline import timeline
from taskvine_report.store import open_log

from .logs import INVENTED, LARGE, PUBLIC, REAL, there
from .test_web import LOGS, NODE, ask

pytestmark = pytest.mark.skipif(not NODE, reason="node is not there")
RUNS = [*LOGS, *LARGE]
name_of = lambda p: p.parent.name if p.name == "vine-logs" else p.name


@pytest.fixture(params=RUNS, ids=name_of)
def run(request, tmp_path):
    log = there(request.param)
    if log.name == "vine-logs":
        log = shutil.copytree(log, tmp_path / "vine-logs")
    return open_log(log).runs[0]


def pictures(run, folder, windows):
    file = folder / "timeline"
    file.write_bytes(timeline(run))
    return ask("timeline", {"file": str(file), "windows": windows})


def test_area_is_core_time(run, tmp_path):
    """The pixels of a state are its share of the core time, at every zoom, in every order, and in a narrow and a wide
    window.
    """
    length = run["run"]["duration_s"][0]
    if not len(run["core_ledger"]):
        pytest.skip("no worker with cores")
    windows = [
        {"from": a * length, "to": b * length, "rows": rows, "width": width, "height": 540, "where": where}
        for a, b in ((0, 1), (0.42, 0.52), (0.5, 0.51))
        for rows, width, where in (
            ("compact", 1300, {}),
            ("join", 1300, {}),
            ("machine", 340, {}),
            ("compact", 1300, {"result": ["failed"]}),
            ("join", 1300, {"host": run["sessions"]["host"].head(1).to_list()}),
        )
    ]
    for asked, found in zip(windows, pictures(run, tmp_path, windows)):
        share = dict(
            compute(run, "core_states", (asked["from"], asked["to"]), asked["where"])
            .tables["time"]
            .select("state", "share")
            .rows()
        )
        every = sum(found["pixels"].values())
        if not found["rows"] or share["idle"] is None:
            assert not every
            continue
        if every < 2000:  # a few columns are no measure
            continue
        # A row of a few pixels cannot be more exact than one pixel for each row and state, and thin lines stand between
        # the bars
        near = 0.012 + 2 * found["rows"] / every + (0.02 if found["level"] == "core" else 0)
        for state, pixels in found["pixels"].items():
            assert abs(pixels / every - (share.get(state) or 0)) <= near, (
                asked,
                found["level"],
                state,
                pixels / every,
                share,
            )


def test_rows(run, tmp_path):
    """A row is a core when each of them has 3 pixels, else a worker, else a machine, and the picture never gets out of
    hand.
    """
    length = run["run"]["duration_s"][0]
    windows = [
        {"from": 0, "to": length, "rows": rows, "width": 600, "height": height, "where": {}}
        for rows in ("compact", "join", "machine")
        for height in (240, 540, 900)
    ]
    for asked, found in zip(windows, pictures(run, tmp_path, windows)):
        if found["rows"]:
            assert found["height"] <= 1.2 * asked["height"] + 1
            assert min(found["heights"]) >= (3 if found["level"] == "core" else 1)
            assert found["level"] != "machine" or asked["rows"] != "compact"


def test_the_pointer_finds_the_attempt(run, tmp_path):
    """What is said about a place of the picture is what the table of the attempts says about this moment."""
    length = run["run"]["duration_s"][0]
    windows = [
        {"from": a * length, "to": b * length, "rows": rows, "width": 1300, "height": 540, "where": {}, "look": 400}
        for a, b in ((0, 1), (0.45, 0.55), (0.5, 0.51))
        for rows in ("compact", "join")
    ]
    attempts = {
        r["attempt"]: r
        for r in run["attempts"]
        .join(run["sessions"].select("session", "worker", "host"), "session")
        .iter_rows(named=True)
    }
    seen = 0
    for found in pictures(run, tmp_path, windows):
        for place in found["found"]:
            if (a := place["attempt"]) is None:
                continue
            row = attempts[a["attempt"]]
            seen += 1
            assert (
                a["task"],
                a["try"],
                a["kind"],
                a["result"],
                a["reason"],
                a["category"],
                a["host"],
                a["worker"],
            ) == tuple(row[c] for c in ("task", "try", "kind", "result", "reason", "category", "host", "worker"))
            assert abs(a["sent"] - row["dispatched"]) < 1e-3
            assert a["sent"] <= place["time"] <= a["ended"] and place["sessions"]
            # The cores can be free before the manager gives an attempt up.  The words say what the log says
            assert row["end"] is None or abs(a["end"] - row["end"]) < 1e-3 and a["ended"] <= a["end"] + 1e-3
            assert all(
                row[known] is None or abs(a[said] - row[known]) < 1e-3
                for said, known in (("began", "exec_start"), ("stopped", "exec_end"))
            )
            if (
                place["state"] == place["at"]
            ):  # the colour under the pointer is the state of this attempt at this moment
                assert place["state"] != "failed" or row["result"] in ("failed", "cancelled")
                assert place["state"] != "success" or (row["result"], row["kind"]) == ("success", "workflow")
                assert place["state"] != "recovery" or (row["result"], row["kind"]) == ("success", "recovery")
    assert (
        seen or not (run["attempts"].select((pl.col("end") - pl.col("dispatched")).max()).item() or 0) > 0.02 * length
    )


def test_every_attempt_is_in_the_bytes(run):
    """No attempt is left out, and the ledger of the cores is there to the microsecond."""
    head = timeline(run)
    assert head[:4] == b"TVT1"
    held = run["core_ledger"].filter(pl.col("attempt").is_not_null())
    assert held["attempt"].n_unique() <= len(run["attempts"])
    assert (
        f'"attempts":{len(run["attempts"])}'.encode() in head[:200]
        and f'"sessions":{len(run["sessions"])}'.encode() in head[:260]
    )


STAMP = re.compile(rb"^(\d{4}/\d\d/\d\d \d\d:\d\d:\d\d\.\d+)")
CHANGE = re.compile(rb"Task (\d+) state change: (\w+) \(\d+\) to (\w+) \(\d+\)")


def counted_in_the_log(debug, a, b):
    """Counts the ends of attempts and the lost workers from the lines alone, without the parser."""
    lines = debug.read_bytes().split(b"\n")
    when = lambda line: datetime.strptime(STAMP.match(line)[1].decode(), "%Y/%m/%d %H:%M:%S.%f").timestamp()
    start = next(when(line) for line in lines if b"manager start" in line)
    libraries = {m[1] for line in lines if (m := CHANGE.search(line)) and m[2] == b"INITIAL" and m[3] == b"RUNNING"}
    recovery = {m[1] for line in lines if (m := re.search(rb"[Rr]ecovery task (\d+)", line))}
    out = dict.fromkeys(("succeeded", "failed", "recovery succeeded", "recovery failed", "workers gone"), 0)
    for line in lines:
        if (
            b"state change" in line
            and (m := CHANGE.search(line))
            and m[1] not in libraries
            and a <= when(line) - start < b
        ):
            again = "recovery " if m[1] in recovery else ""
            if m[3] == b"RETRIEVED":
                out[f"{again}succeeded"] += 1
            elif m[3] == b"READY" and m[2] != b"INITIAL":
                out[f"{again}failed"] += 1
        elif line.endswith(b" removed") and b"vine: worker " in line and a <= when(line) - start < b:
            out["workers gone"] += 1
    return out


@pytest.mark.parametrize(
    ("name", "a", "b"), [("trijet", 4000, 9000), ("trijet", 5000, 5321), ("lpc", 425, 445), ("lpc", 1000, 1020.4)]
)
def test_a_window_counted_again_from_the_log(name, a, b):
    """The numbers of the events in a part of a real run, counted again from the lines of the debug log."""
    run = open_log(there(REAL / name)).runs[0]
    debug = pathlib.Path(
        os.path.realpath(next(p for p in (REAL / name / "vine-logs" / "debug", REAL / name / "debug") if p.exists()))
    )
    raw = counted_in_the_log(debug, a, b)
    ended = lambda **where: (
        compute(run, "attempts_ended", (a, b), {k: [v] for k, v in where.items()}, by="result")
        .tables["totals"]["count"]
        .sum()
    )
    ours = {
        f"{word}{state}": ended(kind=kind, result=result)
        for word, kind in (("", "workflow"), ("recovery ", "recovery"))
        for state, result in (("succeeded", "success"), ("failed", "failed"))
    }
    gone = dict(compute(run, "joins_leaves", (a, b)).tables["totals"].select("series", "count").rows())
    ours["workers gone"] = sum(n for series, n in gone.items() if series != "joined")
    assert ours == raw
    lost = (
        run["attempts"].filter((pl.col("reason") == "worker lost") & (pl.col("end") >= a) & (pl.col("end") < b)).height
    )
    assert ended(reason="worker lost") == lost and raw["failed"] + raw["recovery failed"] >= lost


def of_sessions(facts):
    """Every column that names a session, by its table."""
    return {
        (table, name): facts[table][name]
        for table, (_, columns) in TABLES.items()
        for name, (_, about) in columns.items()
        if name == "session" or about.startswith("sessions.session")
    }


def test_a_connection_that_never_said_what_it_is(tmp_path):
    """A query or a scan of the ports connects and goes.

    It is no worker, and it must not leave a hole in the numbers.
    """
    log = (PUBLIC / "fork-lose-worker" / "vine-logs" / "debug").read_bytes().splitlines(keepends=True)
    at = next(n for n, line in enumerate(log) if b" connected\n" in line and b"vine: worker " in line)
    stray = re.sub(rb"worker \S+ connected", b"worker 192.0.2.1:40404 connected", log[at])
    for name, lines in (("before", log), ("after", [*log[:at], stray, *log[at:]])):
        (tmp_path / name / "vine-logs").mkdir(parents=True)
        (tmp_path / name / "vine-logs" / "debug").write_bytes(b"".join(lines))
    before, after = (open_log(tmp_path / name).runs[0] for name in ("before", "after"))
    assert timeline(after) == timeline(before)
    here, there = of_sessions(before), of_sessions(after)
    assert len(here) > 10 and all(here[key].equals(there[key]) for key in here)


def test_a_second_manager_has_its_own_numbers(tmp_path):
    """The second run of a log is the same as a log that has only this run."""
    log = (INVENTED / "two-managers" / "vine-logs" / "debug").read_bytes().splitlines(keepends=True)
    _, second = (n for n, line in enumerate(log) if b"manager start" in line)
    (tmp_path / "both" / "vine-logs").mkdir(parents=True)
    (tmp_path / "both" / "vine-logs" / "debug").write_bytes(b"".join(log))
    (tmp_path / "alone" / "vine-logs").mkdir(parents=True)
    (tmp_path / "alone" / "vine-logs" / "debug").write_bytes(b"".join(log[second:]))
    both, alone = open_log(tmp_path / "both").runs, open_log(tmp_path / "alone").runs
    assert (len(both), len(alone)) == (2, 1) and len(both[0]["sessions"]) and len(both[1]["sessions"])
    assert timeline(both[1]) == timeline(alone[0])
    here, there = of_sessions(both[1]), of_sessions(alone[0])
    assert all(here[key].equals(there[key]) for key in here)
