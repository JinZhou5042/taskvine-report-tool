"""One moment, one task, one worker and one file against a second count of the raw log, and the pages that show them."""

import datetime
import random

import polars as pl
import pytest

from taskvine_report.facts import read_facts
from taskvine_report.grammar import events
from taskvine_report.insights import derive
from taskvine_report.metrics import compute
from taskvine_report.server import details
from taskvine_report.store import open_log
from tests import recount_one
from tests.logs import INVENTED, REAL, SMALL, copied, there
from tests.simulate import START, Log


@pytest.fixture(scope="module", params=["trijet", "lpc"])
def real(request):
    log = there(REAL / request.param)
    return request.param, open_log(log).runs[0], next(log.rglob("debug"))


def close(a, b, by=0.011):
    return a is b is None or a is not None and b is not None and abs(a - b) <= by


# The last moment of lpc has workers that are still connected.  In the middle of trijet no data moves between two bursts
@pytest.mark.parametrize("part", [0.03, 0.31, 0.47, 0.999])
def test_a_moment(real, part):
    name, facts, path = real
    at, around = round(part * facts["run"]["duration_s"][0], 1) + 0.005, 30.0
    raw = recount_one.moment(path, at, around)
    tables = compute(facts, "moment", at=at, around=around).tables
    now, expected = dict(tables["now"].iter_rows()), raw["now"]
    assert (now["workers"], now["machines"], now["connected cores"]) == (
        expected["workers"],
        expected["machines"],
        expected["cores"],
    )
    running = tables["running"]
    assert sorted(running.filter(running["state"] != "retrieval")["task"]) == expected["running"]
    assert sorted(running.filter(running["state"] == "retrieval")["task"]) == expected["retrieving"]
    # The stages are those of the chart, also for attempts of which the log does not say when they began
    stages = compute(facts, "attempt_stages", (at, min(at + 1e-4, facts["run"]["duration_s"][0]))).tables["main"]
    for series, number in stages.group_by("series").agg(pl.col("mean").first()).iter_rows():
        assert now[f"attempts {series}"] == pytest.approx(number, abs=0.01), series
    assert now["tasks waiting"] == len(expected["waiting"]) and sorted(tables["queued"]["task"]) == expected["waiting"]
    idle = tables["cores"].filter(tables["cores"]["use"] == "idle")["cores"][0]
    # On lpc the calls of a library sometimes hold more than the worker has, and the ledger leaves out what is too much
    assert expected["cores"] - idle <= expected["busy cores"] + 1e-6 and (
        name != "trijet" or abs(expected["cores"] - idle - expected["busy cores"]) < 1e-6
    )
    peers = tables["transfers"].filter(tables["transfers"]["route"] == "worker to worker")
    assert len(peers) == expected["peer transfers"]

    counts = {}
    for what, count in tables["around"].select("what", "count").iter_rows():
        counts[what] = counts.get(what, 0) + count
    seen = raw["around"]
    assert {
        ours: counts.get(ours, 0)
        for ours in (
            "attempt sent",
            "attempt succeeded",
            "attempt failed",
            "worker joined",
            "worker left",
            "recovery task submitted",
        )
    } == {
        "attempt sent": seen.get("sent", 0),
        "attempt succeeded": seen.get("succeeded", 0),
        "attempt failed": seen.get("failed", 0),
        "worker joined": seen.get("joined", 0),
        "worker left": seen.get("left", 0),
        "recovery task submitted": seen.get("recovery submitted", 0),
    }
    assert counts.get("task submitted", 0) + counts.get("recovery task submitted", 0) == seen.get("submitted", 0)


def test_the_lines_of_a_moment(real):
    """Each event stands in the log at the line that it names."""
    _, facts, path = real
    found = compute(facts, "moment", at=0.4 * facts["run"]["duration_s"][0], around=60.0, most=60).tables["events"]
    wanted, words = (
        {},
        {
            "attempt sent": "to RUNNING",
            "attempt succeeded": "to RETRIEVED",
            "worker joined": " connected",
            "worker left": "",
            "task submitted": "INITIAL (0) to READY",
            "recovery task submitted": "INITIAL (0) to READY",
        },
    )
    for e in found.iter_rows(named=True):
        wanted.setdefault(e["line"], []).append(e)
    assert wanted and None not in wanted
    for t, number, text in recount_one.lines(path):
        for e in wanted.pop(number, []):
            assert words.get(e["what"], "") in text and abs(t - e["time"]) < (
                1.0 if e["what"] == "attempt failed" else 0.011
            ), (e, text)  # the reason can come before the end
            assert e["task"] is None or e["what"] == "attempt failed" or str(e["task"]) in text, (e, text)
    assert not wanted


def test_a_task_that_ends_in_the_queue_is_an_event(tmp_path):
    """The panel said that nothing was in the log while thousands of tasks ended that had never been sent."""
    log = Log()
    w = log.join(0.3, 1, 1)
    log.run(0.5, 1, 1, w)
    for n in range(2, 6):
        log.submit(0, n)
    log.say(20, "task 5 has exceeded its end time")
    for n in range(2, 6):
        log.move(20, n, "READY", "RETRIEVED", "DONE")
    (facts,) = read_facts(log.write(tmp_path, 30))
    tables = compute(facts, "moment", at=20.0, around=1.0).tables
    found = {what: (hurts, count) for what, _, hurts, count in tables["around"].iter_rows()}
    assert found == {"task ended in the queue": (False, 3), "task failed in the queue": (True, 1)}
    assert tables["events"]["task"].to_list() == [2, 3, 4, 5] and None not in tables["events"]["line"]


def test_an_attempt_that_was_given_back_has_the_failed_transfers_beside_it(tmp_path):
    """Only those to its worker between its two lines count, and its own inputs are told apart."""
    log = Log()
    a, b = log.join(0.1, 1), log.join(0.2, 2)
    log.submit(0.5, 1)
    log.peer(0.6, 0.1, a, b, "temp-rnd-before", works=False)
    log.send(1, 1, b, inputs=["temp-rnd-own"])
    log.peer(1.1, 0.5, a, b, "temp-rnd-own", works=False)
    log.peer(1.2, 0.5, a, b, "temp-rnd-other", works=False)
    log.peer(1.3, 0.5, b, a, "temp-rnd-elsewhere", works=False)
    log.done(2, 2, 1, b, code=40, exit_code=1)
    facts = derive(read_facts(log.write(tmp_path, 30))[0])
    first = details.task(facts, 1)["attempts"]["rows"][0]
    assert (first["reason"], first["failed_there"], first["failed_inputs"]) == ("forsaken", 2, 1)


def test_an_event_of_every_kind_is_counted():
    """Whatever begins or ends in the log is among what happened around a moment."""
    for log in SMALL:
        for facts in read_facts(there(log)):
            whole = compute(facts, "moment", at=0.0, around=facts["run"]["duration_s"][0] + 1).tables["around"]
            counts = dict(whole.group_by("what").agg(pl.col("count").sum()).iter_rows())
            number = lambda *names: sum(counts.get(name, 0) for name in names)
            ended = facts["tasks"].filter(pl.col("done").is_not_null())
            last = facts["attempts"].filter(pl.col("end").is_not_null()).join(ended, "task", "semi")
            assert number("task failed in the queue", "task ended in the queue") == len(
                facts["waits"].filter(pl.col("ended") == "given up")
            ), log
            assert number("attempt succeeded", "attempt cancelled", "attempt failed") >= last["task"].n_unique(), log
            began = facts["transfers"]["requested"].count()
            assert number("transfer asked for") == began, log
            assert (
                number("transfer worked", "transfer failed", "transfer without an answer")
                == facts["transfers"]["ended"].count()
            ), log
            assert number("library ended", "library failed") == facts["libraries"]["ended"].count(), log
            assert number("library sent") == len(facts["libraries"]), log
            assert number("file deleted") == facts["files"]["deleted"].count(), log


def long_log(folder):
    """Two files with many lines, and at one place many that have no time."""
    rng, log = random.Random(3), Log()
    for t in sorted(rng.uniform(1, 50) for _ in range(6000)):
        log.say(t, "some words")
    log.write(folder, 51)
    path = folder / "vine-logs" / "debug"
    lines = path.read_text().splitlines(keepends=True)
    cut = lambda n: n > 2 and (rng.random() < 0.3 or 2000 < n < 2000 + 1.5 * events.INDEX_STEP)
    lines = [line[23:] if cut(n) else line for n, line in enumerate(lines)]
    (folder / "vine-logs" / "debug.old").write_text("".join(lines[:2500]))
    path.write_text("".join(lines[2500:]))


@pytest.mark.parametrize("name", ["two-managers", "rotated", "failures", "long"])
def test_the_lines_between_two_moments(name, tmp_path):
    """They are the lines with these times, of which a line without a time has the one before it."""
    long_log(tmp_path) if name == "long" else copied(INVENTED / name, tmp_path)
    parsed, rng = open_log(tmp_path), random.Random(7)
    for facts in parsed.runs:
        run = facts["run"].row(0, named=True)
        assert not run["clock_jumps"]
        times, last = [], ""
        for text in parsed.lines(1, run["lines"]):
            last = text[:22] if events.TIME.match(text) else last
            times.append(last)
        zero, text = START + round(run["start_epoch"] - START, 2), lambda t: f"{at(t):%Y/%m/%d %H:%M:%S.%f}"[:22]
        at = lambda t: datetime.datetime.fromtimestamp(round(zero + t, 2), datetime.timezone.utc)
        for _ in range(60):
            a, b = sorted(round(rng.uniform(-0.5, run["duration_s"] + 0.5), 2) for _ in range(2))
            lines = [n for n, t in enumerate(times, 1) if text(a) <= t <= text(b)]
            lines = [n for n in lines if run["first_line"] <= n <= run["last_line"]]
            first, last = parsed.lines_between(run, a, b)
            assert list(range(first, last + 1)) == lines, (a, b)


@pytest.mark.parametrize("number", [3504, 4072, 657])
def test_a_task(real, number):
    name, facts, path = real
    if (name, number) not in (("trijet", 3504), ("lpc", 4072), ("lpc", 657)):
        pytest.skip("this task is of the other run")
    raw, ours = recount_one.task(path, number), details.task(facts, number)
    assert close(ours["task"]["created"], raw["created"]) and close(ours["task"]["done"], raw["done"])
    rows = ours["attempts"]["rows"]
    assert len(rows) == ours["attempts"]["total"] == len(raw["attempts"]) == ours["task"]["attempts"]
    for a, b in zip(rows, raw["attempts"]):
        assert (
            (a["host"], a["dispatched_line"], a["result"] == "success") == (b["host"], b["sent line"], b["good"])
            and close(a["dispatched"], b["sent"])
            and close(a["end"], b["end"])
        )
    assert len(ours["waits"]["rows"]) == len(raw["waits"]) and all(
        close(w["start"], a) and close(w["end"], b) for w, (a, b) in zip(ours["waits"]["rows"], raw["waits"])
    )
    assert {f["name"] for f in ours["inputs"]["rows"]} == raw["inputs"] and {
        f["name"] for f in ours["outputs"]["rows"]
    } == raw["outputs"]
    # Who made an input and who read an output says the same as the task on the other side
    for f in ours["inputs"]["rows"]:
        if f["producer"] is not None:
            assert (
                number in [u["task"] for u in details.task(facts, f["producer"])["users"]["rows"]]
                and f["name"] in recount_one.task(path, f["producer"])["outputs"]
            )
            break


def test_a_worker(real):
    name, facts, path = real
    number = {"trijet": 641, "lpc": 3}[name]
    ours = details.worker(facts, number)
    raw = recount_one.worker(path, ours["worker"]["name"])
    rows = ours["sessions"]["rows"]
    assert ours["sessions"]["total"] == len(rows) == len(raw["sessions"]) and ours["worker"]["cores"] == raw["cores"]
    for a, b in zip(rows, raw["sessions"]):
        assert (
            (a["attempts"], a["connected_line"]) == (b["attempts"], b["line"])
            and close(a["connected"], b["connected"])
            and close(a["left"], b["left"])
        )
        assert b["why"] is None or a["left_reason"] == b["why"]
    results = {}
    for r in ours["results"]:
        results[r["result"]] = results.get(r["result"], 0) + r["attempts"]
    assert {k: v for k, v in results.items() if k != "unfinished"} == raw["results"]
    sessions = [s["session"] for s in rows]
    held = facts["replicas"].filter(facts["replicas"]["session"].is_in(sessions)).join(facts["files"], "file", "left")
    assert (
        set(held.filter(held["source"] != "manager")["name"]) == raw["files"]
        and ours["file_count"] == held["file"].n_unique()
    )


def test_a_file(real):
    name, facts, path = real
    number = {"trijet": 7, "lpc": 1}[name]
    ours = details.file(facts, number)
    raw = recount_one.file(path, ours["file"]["name"])
    copies = [c for c in ours["copies"]["rows"] if c["source"] != "manager"]
    if ours["copies"]["total"] == len(ours["copies"]["rows"]):
        assert len(copies) == len(raw["copies"])
    for a, b in zip(copies, raw["copies"]):
        assert (
            (a["host"], a["start_line"]) == (b["host"], b["line"])
            and close(a["start"], b["start"])
            and close(a["end"], b["end"])
        )
    peers = [t for t in ours["transfers"]["rows"] if t["route"] == "worker to worker"]
    assert peers and (
        ours["transfers"]["total"] > len(ours["transfers"]["rows"]) or len(peers) == len(raw["transfers"])
    )
    for a, b in zip(peers, raw["transfers"]):
        assert (a["dest_host"], a["line"]) == (b["to"], b["line"]) and close(a["requested"], b["asked"])
        assert b["good"] is None or (a["result"] == "ok") == b["good"] and close(a["ended"], b["ended"])
    line = ours["copies_over_time"]
    assert max(line["copies"], default=0) == ours["file"]["most_copies"] and line["time"] == sorted(line["time"])


@pytest.mark.parametrize("log", SMALL, ids=lambda p: p.name)
def test_every_thing_has_its_details(log, tmp_path):
    for facts in open_log(copied(log, tmp_path)).runs:
        for kind in details.KINDS:
            for number in (
                facts["sessions"]["host"].drop_nulls().unique().sort()
                if kind == "machine"
                else facts[f"{kind}s"][kind][:60]
            ):
                found = details.KINDS[kind](facts, number)
                assert found[kind]["host" if kind == "machine" else kind] == number
                for part in found.values():
                    assert (
                        not isinstance(part, dict)
                        or "rows" not in part
                        or len(part["rows"]) == min(part["total"], len(part["rows"]))
                    )
            assert details.KINDS[kind](facts, "nowhere" if kind == "machine" else 10**9) is None
        for t in (-5.0, 0.0, facts["run"]["duration_s"][0], 1e9):
            assert compute(facts, "moment", at=t, around=1.0).tables["now"]["value"][0] >= 0
