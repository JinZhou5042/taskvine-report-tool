"""Two runs side by side, the numbers of a whole run, and logs that say too little."""

import json
import re

import polars as pl
import pytest

from taskvine_report import formatting
from taskvine_report import summary as terminal
from taskvine_report.compare import compare
from taskvine_report.facts import read_facts
from taskvine_report.insights import RULES, derive
from taskvine_report.metrics import METRICS, compute
from taskvine_report.store import open_log
from tests.logs import REAL, SMALL, copied, there
from tests.simulate import Log


def of(name):
    return open_log(there(REAL / name)).runs[0]


def simulated(folder, make, end, complete=True):
    log = Log()
    make(log)
    return log.write(folder, end, complete)


def parsed(folder):
    return derive(read_facts(folder)[0])


def flat(found):
    return {r["name"]: r for r in [*found["size"], *found["rows"]]}


# ------------------------------------------------------------------------------------------------------ whole numbers


@pytest.mark.parametrize("name", ["trijet", "lpc"])
def test_the_main_numbers_are_those_of_the_terminal(name):
    facts = of(name)
    text = "\n".join(terminal.summary(facts, name))
    n = {r["name"]: r for r in compute(facts, "numbers").tables["main"].iter_rows(named=True)}
    line = lambda what: re.search(rf"^  {re.escape(what)}  +(.*)$", text, re.M)[1]
    assert line("attempts").startswith(
        f"{formatting.count(n['attempts']['value'])}  {formatting.count(n['failed attempts']['part'])} without "
        f"success, {formatting.percent(n['failed attempts']['value'], 1)}"
    )
    for state, said in (("success", "succeeded"), ("failed", "without success"), ("idle", "idle")):
        part = compute(facts, "core_states").tables["time"].row(by_predicate=pl.col("state") == state, named=True)
        assert line(said).startswith(formatting.percent(part["share"], 1)), state
    assert line("without success").startswith(formatting.percent(n["lost"]["value"], 1))
    reasons = line("reasons")
    assert (
        f"worker gone {formatting.count(n['worker lost']['part'])}" in reasons
        and f"given back by the worker {formatting.count(n['forsaken']['part'])}" in reasons
    )
    assert sum(n[x]["part"] for x in ("worker lost", "forsaken", "other failures")) == n["failed attempts"]["part"]
    assert abs(sum(n[x]["value"] for x in ("useful", "lost", "waiting", "idle", "unfinished")) - 1) < 1e-9
    known = {
        "trijet": {"tasks": 5534, "workers": 920, "connections": 920, "machines": 209},
        "lpc": {"tasks": 377, "workers": 10, "connections": 1219, "machines": 10},
    }[name]
    assert {k: n[k]["value"] for k in known} == known


@pytest.mark.parametrize("name", ["trijet", "lpc"])
def test_the_conclusions_are_those_of_the_terminal(name):
    facts = of(name)
    text = " ".join("\n".join(terminal.summary(facts, name)).split())
    found = compute(facts, "conclusions")
    at = [text.index(title) for title in found.tables["main"]["title"]]
    assert at == sorted(at) and found.counted == len(at) and found.total == len(RULES)
    for r in found.tables["main"].iter_rows(named=True):
        assert " ".join(r["text"].split()) in text and (
            r["share"] is None or formatting.percent(r["share"], 1) in text or r["share"] == 1
        )
    states = found.tables["checked"]
    assert states["rule"].to_list() == list(RULES) and set(states.filter(states["state"] == "found")["rule"]) == set(
        found.tables["main"]["rule"]
    )
    last = compute(facts, "last_steps").tables
    first = last["tasks"].row(0, named=True)
    assert (first["task"], first["failed"]) == {"trijet": (3504, 7), "lpc": (4072, 47)}[name]
    assert (
        abs(last["parts"]["seconds"].sum() - facts["run"]["duration_s"][0]) < 1e-3
        and last["whole"]["length"][0] == facts["run"]["duration_s"][0]
    )


# --------------------------------------------------------------------------------------------------------- comparing


def test_trijet_against_lpc():
    a, b = of("trijet"), of("lpc")
    found = compare(("trijet", a), ("lpc", b))
    difference = [r["difference"] for r in found["rows"] if r["difference"] is not None]
    order = [(r["tiny"], -r["difference"]) for r in found["rows"] if r["difference"] is not None]
    assert order == sorted(order) and any(tiny for tiny, _ in order) and all(0 <= d <= 1 for d in difference)
    assert found["sentence"] == (
        "trijet took 8 h 56 min. All 5,534 tasks succeeded. lpc took 34 min 1 s. All 377 tasks succeeded. In trijet "
        "0.5% of the connections to workers were closed by the manager, in lpc 100%. In trijet 0.7% of the transfers "
        "between workers failed, in lpc 95%. In trijet 22% of the attempts ended without success, in lpc 95%."
    )
    # Every number is the one of the run alone
    for side, facts in (("a", a), ("b", b)):
        for r in compute(facts, "numbers").tables["main"].iter_rows(named=True):
            assert flat(found)[r["name"]][side]["value"] == r["value"], r["name"]
    findings = {p["rule"]: p for p in found["findings"]}
    assert findings["peer_transfers_fail"]["a"] is None and findings["peer_transfers_fail"]["b"]["share"] == 1
    assert [i for i in found["b"]["doubts"] if "stops without an end" in i] and not found["a"]["doubts"]
    back = compare(("lpc", b), ("trijet", a))
    assert [r["name"] for r in back["rows"]] == [r["name"] for r in found["rows"]] and all(
        flat(back)[k]["a"] == r["b"] and flat(back)[k]["difference"] == r.get("difference")
        for k, r in flat(found).items()
        if "difference" in r
    )


@pytest.mark.parametrize("name", ["trijet", "lpc"])
def test_a_run_against_itself(name):
    facts = of(name)
    found = compare((name, facts), (name, facts))
    assert found["sentence"] == "The two runs have the same numbers."
    assert all(r["a"] == r["b"] and not r.get("difference") for r in flat(found).values()) and all(
        p["a"] == p["b"] for p in found["findings"]
    )


def work(workers, tasks, seconds=10.0):
    def make(log):
        here = [log.join(1, n) for n in range(workers)]
        for n in range(tasks):
            slot = n % (4 * workers)
            start = 2 + (n // (4 * workers)) * seconds
            log.run(start, seconds - 0.05, n + 1, here[slot // 4], submitted=start)

    return make


def test_a_short_and_a_long_run(tmp_path):
    """The same work ten times as long on five times as many workers differs in nothing but its size."""
    small, large = (
        parsed(simulated(tmp_path / "a", work(2, 80), 104)),
        parsed(simulated(tmp_path / "b", work(10, 4000), 1010)),
    )
    found = compare(("small", small), ("large", large))
    assert (
        found["sentence"].endswith("The two runs are much the same in everything that does not depend on their size.")
        and "4,000 tasks" in found["sentence"]
    )
    assert flat(found)["tasks"]["times"] == 50 and flat(found)["running time"]["difference"] < 0.01


def in_one_record(path):
    """The same log as the other kind of TaskVine writes it, with one record for each description of a task."""
    out, open_ = [], False
    for line in path.read_text().splitlines():
        head, _, text = line.partition("]")
        field = re.match(r"vine: tx to \S+ \(\S+\): (.*)$", text)
        if field and re.fullmatch(r"task \d+", field[1]):
            out.append(line)
            open_ = True
        elif open_ and field:
            if field[1].startswith("cmd "):
                out.append(field[1])
            elif out[-1].endswith("\\"):
                out[-1] = out[-1][:-1] + field[1]
            else:
                out.append(field[1])
            open_ = field[1] != "end"
        elif open_:
            out.append(text.removeprefix("vine: ") + "\\")  # the command has no end of its line
        else:
            out.append(line)
    path.write_text("\n".join(out) + "\n")


def with_failures(log):
    work(3, 120)(log)
    w = log.join(20, 5)
    for n in range(121, 151):
        log.submit(20, n)
        log.send(20 + n - 121, n, w)
    log.leave(49.5, w, "lost")
    for n in range(121, 151):
        log.back(49.5, n)


def test_two_kinds_of_logs_have_one_measure(tmp_path):
    """Bug 11.

    The old report counted other things in an old log than in a new one, so the same run differed several times.
    """
    a, b = (simulated(tmp_path / name, with_failures, 130) for name in ("a", "b"))
    in_one_record(b / "vine-logs" / "debug")
    assert (a / "vine-logs" / "debug").read_text() != (b / "vine-logs" / "debug").read_text()
    one, two = parsed(a), parsed(b)
    assert (
        one["run"]["checks_ok"][0]
        if "checks_ok" in one["run"].columns
        else one["checks"]["ok"].all() and two["checks"]["ok"].all()
    )
    assert flat(compare(("a", one), ("b", two)))["failed attempts"]["a"]["part"] == 30
    assert compare(("a", one), ("b", two))["sentence"] == "The two runs have the same numbers."


def test_a_number_that_one_log_does_not_have(tmp_path):
    """It is not known and not zero, and it is not compared."""
    empty, full = (
        parsed(simulated(tmp_path / "a", lambda log: log.join(1), 100)),
        parsed(simulated(tmp_path / "b", work(2, 80), 104)),
    )
    found = compare(("empty", empty), ("full", full))
    n = flat(found)
    assert (
        n["failed attempts"]["a"]["value"] is None
        and n["failed attempts"]["b"]["value"] == 0
        and n["failed attempts"]["difference"] is None
    )
    assert (
        found["rows"][-1]["difference"] is None
        and found["a"]["doubts"] == ["The manager got no tasks, and most numbers are not known."]
        and found["a"]["silent"] > found["b"]["silent"]
    )
    json.dumps(found, allow_nan=False)


# --------------------------------------------------------------------------------------------- logs that say too little


def waiting(log):
    for n in range(1, 40):
        log.submit(1, n)


NOTHING = {
    "nothing at all": lambda log: None,
    "a worker and no task": lambda log: log.join(1),
    "tasks and no worker": waiting,
    "tasks that are still running": lambda log: (
        waiting(log),
        [log.send(3 + n, n, w) for w in [log.join(2, cores=40)] for n in range(1, 40)],
    ),
}


@pytest.mark.parametrize("complete", [True, False], ids=["with an end", "cut"])
@pytest.mark.parametrize("case", NOTHING)
def test_an_empty_log_is_not_a_healthy_run(case, complete, tmp_path):
    """Bug 9.  The old report wrote No issues in green for a run without anything in it."""
    facts = parsed(simulated(tmp_path, NOTHING[case], 60, complete))
    headline = facts["outlook"]["headline"][0]
    assert "No rule found" not in headline and "All " not in headline, headline
    if not complete:
        assert "The log has no end of the manager" in headline, headline
    found = compute(facts, "conclusions")
    silent = found.tables["checked"].filter(found.tables["checked"]["state"] == "nothing to look at")
    assert len(silent) >= 3 and silent["why"].null_count() == 0
    assert complete or "log_incomplete" in found.tables["main"]["rule"].to_list()
    assert compute(facts, "last_steps").tables["whole"]["unfinished"][0] == (
        39 if "task" in case and "no task" not in case else 0
    )
    n = {r["name"]: r["value"] for r in compute(facts, "numbers").tables["main"].iter_rows(named=True)}
    assert n["succeeded"] is None if "task" not in case or "no task" in case else n["succeeded"] == 0


@pytest.mark.parametrize("part", [0.1, 0.5, 0.9])
def test_a_cut_log_says_that_it_is_cut(part, tmp_path):
    path = simulated(tmp_path, work(4, 1000), 640) / "vine-logs" / "debug"
    lines = path.read_text().splitlines(keepends=True)
    path.write_text("".join(lines[: int(part * len(lines))])[:-20])
    facts = parsed(tmp_path)
    assert (
        "All" not in facts["outlook"]["headline"][0]
        and "The log has no end of the manager" in facts["outlook"]["headline"][0]
    )
    assert (
        "log_incomplete" in facts["insights"]["rule"].to_list()
        and compare(("cut", facts), ("cut", facts))["a"]["doubts"]
    )
    # The tasks without an end are counted
    rest = facts["tasks"].filter(facts["tasks"]["result"] == "unfinished").height
    row = compute(facts, "numbers").tables["main"].filter(name="tasks without an end").row(0, named=True)
    assert rest and row["part"] == rest and compute(facts, "last_steps").tables["whole"]["unfinished"][0] == rest


@pytest.mark.parametrize("log", SMALL, ids=lambda p: p.name)
def test_every_log_can_be_compared(log, tmp_path):
    runs = open_log(copied(log, tmp_path)).runs
    for facts in runs:
        json.dumps(compare(("one", facts), ("other", runs[0])), allow_nan=False)
        for name in ("conclusions", "last_steps", "numbers"):
            assert name in METRICS and compute(facts, name).tables["main"] is not None
