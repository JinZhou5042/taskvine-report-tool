"""No line can end the reading of a log or take more with it than itself, and nothing gets lost without a word.

tests/fuzz.py damages logs by chance.  A few of its seeds run here, and the smallest input of everything that it has
found.
"""

import dataclasses
import functools
import itertools
import json
import re
import threading

import polars as pl
import pytest

from taskvine_report import first_answers, grammar, insights, pool, store
from taskvine_report.facts import build, checks, find_runs, read_facts
from taskvine_report.facts.schema import BESIDE, TABLES
from taskvine_report.facts.states import STATES
from taskvine_report.facts.tables import FINAL, PLAN
from taskvine_report.insights import derive
from taskvine_report.store import LogError, open_log
from taskvine_report.summary import summary
from tests import fuzz
from tests.logs import INVENTED
from tests.simulate import Log
from tests.test_grammar import HEAD, difference

KNOWN, IMPORTANT, ENDS = "every line is known", "the tables have every important line", "every message has its end"
CHAIN, CODES, AGREE = (
    "the states of a task follow each other",
    "every state and code is known",
    "messages about one task agree",
)
NUMBERS, CLOCK, RUNS, PARTS = (
    "every number is possible",
    "the clock of the log runs on",
    "every message belongs to a run",
    "every part of the tables was made",
)


def bad(facts):
    return dict(facts["checks"].filter(~pl.col("ok")).select("name", "found").iter_rows())


def three_tasks():
    """Three tasks, one after the other at one worker."""
    log = Log()
    w = log.join(1)
    for n in range(3):
        log.run(2 + 3 * n, 2, n + 1, w)
    log.leave(18, w, "released")
    log.say(20, "manager end")
    return log.text().splitlines()


def facts_of(lines, folder):
    folder.mkdir(exist_ok=True)
    path = folder / "debug"
    path.write_bytes(b"\n".join(line if isinstance(line, bytes) else line.encode() for line in lines) + b"\n")
    assert difference([str(path)]) == []
    (facts,) = map(derive, read_facts(path))
    assert summary(facts, "run")
    return facts


def results(facts):
    return dict(facts["tasks"].select("task", "result").iter_rows())


def place(lines, text):
    return next(n for n, line in enumerate(lines) if text in line)


GOOD = {1: "success", 2: "success", 3: "success"}


# ------------------------------------------------------------------------------------------------ damage by chance


@pytest.mark.parametrize("first", range(0, 400, 50))
def test_both_scanners_read_a_damaged_log_the_same(first, tmp_path):
    assert {
        seed: found for seed in range(first, first + 50) if (found := fuzz.problems(seed, tmp_path, scan_only=True))
    } == {}


@pytest.mark.parametrize("first", range(1000, 1040, 5))
def test_a_damaged_log_is_read_to_its_end(first, tmp_path):
    assert {
        seed: (found, fuzz.smallest(seed))
        for seed in range(first, first + 5)
        if (found := fuzz.problems(seed, tmp_path))
    } == {}


# ------------------------------------------------------------------------------------------------ lines and messages


@pytest.mark.parametrize(
    "garbage",
    [
        b"",
        b"some text",
        b"end",
        b"\0" * 4096,
        b"\xff\xfe",
        b"x" * 300_000,
        b"2026/09/99 14:13:22.00 vine_manager[77]vine: manager end",
    ],
    ids=lambda g: repr(g[:12]),
)
def test_a_line_without_a_time_stamp_costs_only_itself(garbage, tmp_path):
    """It stands behind every line of the log in turn, and the message before it is read all the same."""
    lines = three_tasks()
    for text in (
        "Task 2 state change: READY",
        "worker 10.0.0.1:10001 connected",
        ": complete 0",
        "tag 0",
        "Task 1 state change: RETRIEVED",
    ):
        n = place(lines, text)
        facts = facts_of([*lines[: n + 1], garbage, *lines[n + 1 :]], tmp_path)
        assert facts["run"]["unknown_lines"][0] == 1 and set(bad(facts)) == {KNOWN}
        assert results(facts) == GOOD and len(facts["attempts"]) == 3 and facts["sessions"]["cores"].to_list() == [4.0]


@pytest.mark.parametrize(
    "length", ["0", "-5", "3", "5000", "70000", "999999999999999999", "99999999999999999999999", "x"]
)
@pytest.mark.parametrize("form", ["one message", "a message for each line"])
def test_a_wrong_length_ends_with_its_message(length, form, tmp_path):
    lines = three_tasks()
    if form == "one message":  # as newer managers write it
        text = "\n".join(lines).replace(": cmd 11\n", ": cmd 11\nX").split("\n")
        lines = [re.sub(r"^X.*?vine: ", "", line) for line in text]
        start = place(lines, ": task 2")
        lines[start : start + 1] = [lines[start]]
        for n in range(start + 1, start + 9):
            lines[n] = re.sub(r"^.*?\(10\.0\.0\.1:10001\): ", "", lines[n])
    n = place(lines[place(lines, ": task 2") :], "cmd 11") + place(lines, ": task 2")
    lines[n] = lines[n].replace("cmd 11", f"cmd {length}")
    facts = facts_of(lines, tmp_path)
    assert results(facts) == GOOD and facts["run"]["duration_s"][0] == 20
    assert facts["attempts"].filter(pl.col("task") != 2)["cores"].to_list() == [1.0, 1.0]


def test_a_line_behind_the_text_of_a_command_is_no_part_of_it(tmp_path):
    """The text is as long as the message before it says.

    A line that lost its process stands behind it and is counted.
    """
    lines = three_tasks()
    n = place(lines, "vine: python x.py")
    lines[n + 1] = re.sub(r"vine_manager.*?: ", ": ", lines[n + 1])
    facts = facts_of(lines, tmp_path)
    assert facts["run"]["unknown_lines"][0] == 1 and KNOWN in bad(facts) and results(facts) == GOOD


@pytest.mark.parametrize("seed", [2309, 3304])
def test_what_the_fuzzer_found(seed, tmp_path):
    """A line behind the text of a command, and a description that belongs to two attempts."""
    assert fuzz.problems(seed, tmp_path) == []


def test_a_command_that_looks_like_a_log_is_one_command(tmp_path):
    """Its length is right, so it goes over lines with a time stamp."""
    command = "\n".join(three_tasks()[:9])
    log = Log()
    w = log.join(1)
    log.submit(2, 1)
    log.say(
        3,
        f"tx to {w}: task 1\ncmd {len(command)}\n{command}category default\ncores 1.000\nend",
        "Task 1 state change: READY (1) to RUNNING (2)",
    )
    log.done(3, 5, 1, w)
    log.say(9, "manager end")
    facts = facts_of(log.text().splitlines(), tmp_path)
    assert results(facts) == {1: "success"} and len(facts["sessions"]) == 1 and facts["run"]["duration_s"][0] == 9
    assert KNOWN not in bad(facts) and ENDS not in bad(facts)


def test_a_description_without_its_end(tmp_path):
    """The next message closes it, and the parts of another worker do not get into it."""
    lines = three_tasks()
    n = place(lines, "(10.0.0.1:10001): end")
    other = (
        HEAD.format(22.5, 77, "vine", "tx to b (10.9.9.9:1): category wrong")
        .strip()
        .replace("2026/03/01 10:00", "2026/09/21 14:13")
    )
    facts = facts_of([*lines[:n], other, *lines[n + 1 :]], tmp_path)
    assert set(bad(facts)) == {KNOWN, ENDS} and results(facts) == GOOD and "line" in bad(facts)[ENDS]
    assert facts["attempts"]["category"].to_list() == ["default"] * 3


def test_a_connection_comes_while_a_worker_says_its_size(tmp_path):
    """Lines of the layers below the manager can stand between the parts of a message, which stays open."""
    lines = three_tasks()
    for text in ("vine: memory 8000", "10001): cores 1.000", "10001): category"):
        n = place(lines, text)
        lines.insert(n, lines[n].partition("vine: ")[0] + "tcp: accepted connection from 10.0.0.9 port 33374")
    facts = facts_of(lines, tmp_path)
    assert (
        not bad(facts)
        and results(facts) == GOOD
        and facts["sessions"].select("cores", "disk_mb").rows() == [(4.0, 80000)]
    )


@pytest.mark.parametrize(
    "number",
    [
        "999999999999999999",
        "-999999999999999999",
        "1.000000000000000001",
        "123456789012345678.123456789012345678",
        "9" * 40,
    ],
)
def test_numbers_with_many_digits(number, tmp_path):
    """The scanner in C crashed on a number with more than 15 digits, since it asked Python without its lock."""
    lines = three_tasks()
    for text, old in (
        ("): cores 1.000", "1.000"),
        ("vine: cores 4", "4"),
        ("vine: gpus 0", "0"),
        (": complete 0 0 0 0", "0 0 0 0"),
        ("Task 2 state change: READY", "2"),
    ):
        n = place(lines, text)
        facts = facts_of(
            [*lines[:n], lines[n].replace(text, text[::-1].replace(old[::-1], number[::-1], 1)[::-1]), *lines[n + 1 :]],
            tmp_path,
        )
        assert results(facts).items() >= {(3, "success")} and facts["run"]["duration_s"][0] == 20


# ------------------------------------------------------------------------------------------------ states and codes


@pytest.mark.parametrize("old, new", list(itertools.product([*STATES, "PAUSED", "UNKNOWN"], repeat=2)))
def test_every_change_of_a_state(old, new, tmp_path):
    """READY to RETRIEVED ended the parse of an older version.

    Whatever the manager writes, the other tasks stay as they are.
    """
    number = {**STATES, "PAUSED": 6, "UNKNOWN": -1}
    lines = three_tasks()
    n = place(lines, "Task 2 state change: RUNNING")
    lines[n] = re.sub(r"change: .*", f"change: {old} ({number[old]}) to {new} ({number[new]})", lines[n])
    facts = facts_of(lines, tmp_path)
    assert results(facts).items() >= {(1, "success"), (3, "success")} and facts["run"]["unknown_lines"][0] == 0
    said = bad(facts)
    if {old, new} & {"PAUSED", "UNKNOWN"}:
        assert ("PAUSED (6)" if "PAUSED" in (old, new) else "UNKNOWN (-1)") in said[CODES]
    elif (old, new) != ("RUNNING", "WAITING_RETRIEVAL"):
        assert said
    else:
        assert not said


def test_a_state_that_nobody_knows_changes_nothing_else(tmp_path):
    """The task rests for a while in a new state.

    It is still seen as one attempt that ran, and the state stands there with its name.
    """
    lines = three_tasks()
    n = place(lines, "Task 2 state change: RUNNING")
    head = lines[n].partition("Task")[0]
    between = [
        f"{head}Task 2 state change: RUNNING (2) to PAUSED (6)",
        f"{head}Task 2 state change: PAUSED (6) to RUNNING (2)",
    ]
    facts = facts_of([*lines[:n], *between, *lines[n:]], tmp_path)
    assert (
        results(facts) == GOOD
        and len(facts["attempts"]) == 3
        and facts["attempts"]["detail"].to_list() == [None, "state PAUSED (6)", None]
    )
    assert set(bad(facts)) == {CODES} and "PAUSED (6)" in bad(facts)[CODES] and str(n + 1) in bad(facts)[CODES]


def test_states_with_other_numbers(tmp_path):
    """A new state in the middle of the list moves the numbers of the others.  Their names count."""
    text = "\n".join(three_tasks())
    for name, number in reversed(STATES.items()):
        if number >= 3:
            text = text.replace(f"{name} ({number})", f"{name} ({number + 1})")
    facts = facts_of(text.split("\n"), tmp_path)
    assert results(facts) == GOOD and set(bad(facts)) == {CODES} and "DONE (6)" in bad(facts)[CODES]


def test_a_result_that_nobody_knows(tmp_path):
    lines = three_tasks()
    n = place(lines, ": complete 0")
    lines[n] = lines[n].replace("complete 0", "complete 120")
    facts = facts_of(lines, tmp_path)
    assert facts["attempts"].select("result", "reason", "detail", "result_code").row(0) == (
        "failed",
        "unknown",
        "result code 120",
        120,
    )
    assert set(bad(facts)) == {CODES} and "120" in bad(facts)[CODES] and results(facts) == {**GOOD, 1: "failed"}


@pytest.mark.parametrize(
    "text",
    [
        "INITIAL (0) to READY",
        "READY (1) to RUNNING",
        "RUNNING (2) to WAITING",
        "WAITING_RETRIEVAL (3) to RETRIEVED",
        "RETRIEVED (4) to DONE",
    ],
)
def test_a_change_of_a_state_that_is_missing_or_doubled(text, tmp_path):
    lines = three_tasks()
    n = place(lines, f"Task 2 state change: {text}")
    facts = facts_of(lines[:n] + lines[n + 1 :], tmp_path)
    assert results(facts) == GOOD and len(facts["attempts"]) == 3
    assert set(bad(facts)) == ({CHAIN} if "DONE" not in text else set())  # nobody can miss the last one
    facts = facts_of([*lines[:n], lines[n], *lines[n:]], tmp_path)
    assert (
        results(facts) == GOOD
        and len(facts["attempts"]) == 3
        and set(bad(facts)) == {CHAIN}
        and str(n + 2) in bad(facts)[CHAIN]
    )


# ------------------------------------------------------------------------------------------------ what is lost is said

FORMS = [
    (" state change: ", " moved: "),
    ("Task ", "Job "),
    ("): complete ", "): finished "),
    ("): complete 0 0", "): complete ok"),
    ("): task ", "): run-task "),
    (" connected", " came in"),
    ("): taskvine ", "): vine-worker "),
    ("): cache-update ", "): cached "),
    (" removed", " is gone"),
    ("): resources", "): size"),
    ("(1) to ", "(1) -> "),
]


@pytest.mark.parametrize("old, new", FORMS, ids=lambda x: x.strip())
def test_a_message_that_changes_its_form_is_seen(old, new, tmp_path):
    """Whatever important message a new version writes in another way, a check says no and shows a line."""
    folder = fuzz.PUBLIC / "fork-vault-reads" if "cache" in old else fuzz.INVENTED / "failures"
    lines = [line.replace(old, new) for line in (folder / "vine-logs" / "debug").read_text().splitlines()]
    facts = facts_of(lines, tmp_path)
    assert KNOWN in bad(facts) and any(
        new.strip() in text for text in facts["notices"].filter(pl.col("kind") == "unknown")["text"]
    )


def test_the_changed_form_is_named(tmp_path):
    lines = [line.replace("(1) to ", "(1) -> ") for line in three_tasks()]
    said = bad(facts_of(lines, tmp_path))
    assert '3 of them begin like "Task ... state change: ... (...) to ... (...)", first in line' in said[KNOWN]
    assert "in the text and" in said[IMPORTANT] and "changes of a state" in said[IMPORTANT]


def test_the_second_count_sees_what_the_scanner_loses(tmp_path, monkeypatch):
    """An older version read 7 of 51,644 tasks and did not say it.  Here the scanner loses tables behind its back."""
    log = Log()
    w = log.join(0.1)
    for n in range(200):
        log.run(1 + n / 10, 0.05, n + 1, w)
    log.write(tmp_path, 60)
    engine = grammar._scan.scan if hasattr(grammar, "_scan") else None
    for kind, name in (
        ("state", "changes of a state"),
        ("complete", "results of tasks"),
        ("task", "tasks sent to a worker"),
        ("connected", "connections"),
    ):

        def loses(*args, kind=kind):
            from taskvine_report.grammar import reference

            found = (engine or reference.scan)(*args)
            found["chunks"][grammar.RULES.kinds[kind]] = []
            return found

        whole = grammar.scan
        monkeypatch.setattr("taskvine_report.facts.scan", lambda paths: whole(paths, loses))
        runs = read_facts(tmp_path)
        monkeypatch.undo()
        assert name in bad(runs[0])[IMPORTANT], kind


@pytest.mark.parametrize(
    "text",
    [": complete 0", "tx to node000.example.test (10.0.0.1:10001): task 2", "): cmd 11", "): category", "): cores 1"],
)
def test_a_message_that_is_missing(text, tmp_path):
    lines = three_tasks()
    n = place(lines, text)
    facts = facts_of(lines[:n] + lines[n + 1 :], tmp_path)
    assert AGREE in bad(facts) and len(facts["tasks"]) == 3 and results(facts)[3] == "success"


# ------------------------------------------------------------------------------------------------ the clock and the
# runs


@pytest.mark.parametrize(
    "time",
    [
        "2001/01/01 00:00:00.00",
        "2096/12/31 23:59:59.99",
        "2026/09/21 14:13:35.00",
        "2026/09/21 14:13:01.00",
        "2026/09/21 23:59:59.99",
        "0001/01/01 00:00:00.00",
    ],
)
def test_one_line_with_a_wrong_time(time, tmp_path):
    lines = three_tasks()
    whole = facts_of(lines, tmp_path)
    for n in (5, 20, 30, 45, len(lines) - 5):
        facts = facts_of([*lines[:n], time + lines[n][22:], *lines[n + 1 :]], tmp_path)
        assert (
            facts["run"].select("start_epoch", "duration_s").equals(whole["run"].select("start_epoch", "duration_s"))
        ), n
        assert (
            results(facts) == GOOD
            and (facts["tasks"]["done"] - whole["tasks"]["done"]).abs().max() < 3.1
            and CLOCK in bad(facts)
        ), n


def test_a_line_of_another_process_is_no_run(tmp_path):
    lines = three_tasks()
    for text in ("Task 2 state change: READY", "worker 10.0.0.1:10001 connected", ": task 3", ": complete 0"):
        n = place(lines, text)
        facts = facts_of([*lines[:n], lines[n].replace("[77]", "[78]"), *lines[n + 1 :]], tmp_path)
        assert RUNS in bad(facts) and str(n + 1) in bad(facts)[RUNS] and len(facts["tasks"]) == 3


def test_the_start_of_the_manager_stands_there_twice(tmp_path):
    lines = three_tasks()
    n = place(lines, "manager start")
    facts = facts_of([*lines[:n], lines[n], *lines[n:]], tmp_path)
    assert results(facts) == GOOD and facts["run"]["duration_s"][0] == 20


@pytest.mark.parametrize("damaged", [[], ["manager stort"], ["manager complete"]])
def test_the_line_with_the_start_of_the_manager_is_damaged(tmp_path, damaged):
    """The port on which the manager listens is in the line before, so the log still has the start."""
    lines = three_tasks()
    n = place(lines, "manager start")
    lines[n : n + 1] = [lines[n].replace("manager start", text) for text in damaged]
    facts = facts_of(lines, tmp_path)
    assert results(facts) == GOOD and facts["run"]["start_seen"][0] and facts["run"]["duration_s"][0] == 20


@pytest.mark.parametrize("first", [True, False])
def test_the_start_of_one_of_two_managers_is_damaged(tmp_path, first):
    log = (INVENTED / "two-managers" / "vine-logs" / "debug").read_text()
    at = log.index("manager start") if first else log.rindex("manager start")
    (tmp_path / "debug").write_text(log[:at] + "manager stort" + log[at + len("manager start") :])
    runs = read_facts(tmp_path)
    assert [(len(facts["tasks"]), facts["run"]["start_seen"][0]) for facts in runs] == [(5, True), (3, True)]


def test_a_port_in_the_middle_of_a_run_is_no_new_manager(tmp_path):
    lines = three_tasks()
    n = place(lines, "Task 2 state change: READY")
    head = lines[n].partition("vine: ")[0]
    facts = facts_of([*lines[:n], head + "tcp: listening on port 9200", *lines[n:]], tmp_path)
    assert results(facts) == GOOD and not bad(facts)


# ------------------------------------------------------------------------------------------------ parts that fail


def broken(*_, **__):
    raise RuntimeError("something is wrong here")


MADE_LATER = {"checks", "critical_path", "insights", "outlook"}  # all others are made by the stages


def replace(monkeypatch, name, work):
    """Another function in the place of a stage."""
    monkeypatch.setitem(PLAN.stages, name, PLAN.stages[name]._replace(work=work))


def must_have(table):
    """All stages without which a table cannot be made."""
    found, left = set(), [table]
    while left:
        stage = PLAN.stages.get(left.pop())
        if stage and stage.name not in found:
            found.add(stage.name)
            left += [need for need in stage.needs if need not in stage.defaults]
    return found


def everything(folder):
    """All facts, the terminal and the pages of a log in which one part of the program fails."""
    (facts,) = map(derive, read_facts(fuzz.PUBLIC / "fork-lose-worker"))
    assert set(facts) == {*TABLES, *BESIDE} and len(facts["run"]) == 1 and len(facts["outlook"]) == 1
    assert summary(facts, "run")
    return facts


@functools.cache
def whole():
    return everything(None)


@pytest.mark.parametrize("name", PLAN.stages)
def test_a_stage_that_fails_touches_only_what_needs_it(name, monkeypatch):
    """Also when the fault is in the program and not in the log, so that nothing at all can stand in its place."""
    good = whole()
    replace(monkeypatch, name, broken)
    facts = everything(None)
    assert f"{name} failed with RuntimeError something is wrong here" in bad(facts)[PARTS]
    touched = {stage.removeprefix(FINAL) for stage in PLAN.after([name]) | {name}}
    for table in set(TABLES) - MADE_LATER - touched:
        assert facts[table].equals(good[table]), table
    if name not in must_have("tasks") | {FINAL + "tasks"}:
        columns = ("task", "result", "attempts")
        assert facts["tasks"].select(columns).equals(good["tasks"].select(columns))
    ((tables,),) = facts["checks"].filter(pl.col("name") == PARTS).select("tables").iter_rows()
    assert {*filter(None, tables.split(", "))} <= touched


@pytest.mark.parametrize("name", PLAN.stages)
def test_a_stage_that_fails_with_the_rows_of_this_log(name, monkeypatch):
    """It is done again without rows, and everything that needs it can work with that."""
    real, calls = PLAN.stages[name].work, []

    def once(**given):
        calls.append(name)
        return broken() if len(calls) == 1 else real(**given)

    replace(monkeypatch, name, once)
    assert bad(everything(None))[PARTS] == f"{name} failed with RuntimeError something is wrong here"


def test_a_panic_of_polars_is_a_failure_like_any_other(monkeypatch):
    def panic(**_):
        raise pl.exceptions.PanicException("index out of bounds")

    replace(monkeypatch, "state_changes", panic)
    assert "index out of bounds" in bad(everything(None))[PARTS]


@pytest.mark.parametrize("name", sorted(insights.RULES))
def test_a_finding_can_fail(name, monkeypatch):
    monkeypatch.setitem(insights.RULES, name, broken)
    facts = everything(None)
    assert f"finding {name}" in bad(facts)[PARTS] and name not in set(facts["insights"]["rule"])


@pytest.mark.parametrize("name", ["critical_path", "headline", "RunNumbers"])
def test_the_conclusions_can_fail(name, monkeypatch):
    monkeypatch.setattr(insights, name, broken)
    assert "something is wrong here" in bad(everything(None))[PARTS]


def test_a_check_can_fail(monkeypatch):
    monkeypatch.setattr(checks, "messages_like", broken)
    facts = everything(None)
    assert "something is wrong here" in bad(facts)[KNOWN] and len(facts["checks"]) == len(whole()["checks"])


def test_the_answers_made_ahead_can_fail(tmp_path, monkeypatch):
    """The bars of the timeline and the answers are written for a large run, and without one of them the rest is kept
    all the same.
    """
    (tmp_path / "debug").write_text("\n".join(three_tasks()) + "\n")
    monkeypatch.setattr(first_answers, "MANY", 1)
    monkeypatch.setattr(first_answers, "timeline", broken)
    monkeypatch.setitem(
        first_answers.METRICS, "load", dataclasses.replace(first_answers.METRICS["load"], function=broken)
    )
    (run,) = open_log(tmp_path).runs
    asked = {json.loads(key)[0] for key in run.answers}
    assert (
        len(run["tasks"]) == 3
        and not (run.folder / store.BARS).exists()
        and asked == {question.metric for question in first_answers.QUESTIONS} - {"load"}
    )


@pytest.mark.parametrize("threads", [0, 1, 4])
@pytest.mark.parametrize("error", [RuntimeError, pl.exceptions.PanicException, MemoryError])
def test_a_failure_beside_other_work_stops_nothing(threads, error, monkeypatch):
    """Whatever number of threads there is, one stage after the other fails here while the others run, and the parse
    comes to its end.

    Without memory nothing is made, since that is no fault of the log.
    """

    def fails(*_, **__):
        raise error("something is wrong here")

    original = pool.Pool.__init__
    monkeypatch.setattr(pool.Pool, "__init__", lambda self, most=None: original(self, threads))
    (good,) = read_facts(fuzz.PUBLIC / "fork-lose-worker")
    (run,) = find_runs(grammar.scan(grammar.log_files(fuzz.PUBLIC / "fork-lose-worker")))
    for name in ("connections", "file_messages", "transfers"):
        with monkeypatch.context() as patch:
            replace(patch, name, fails)
            out = []
            worker = threading.Thread(target=lambda: out.append(attempted(run)), daemon=True)
            worker.start()
            worker.join(60)
            assert not worker.is_alive(), f"{name} fails and the others wait"
            if error is MemoryError:
                assert isinstance(out[0], MemoryError)
            else:
                assert set(out[0]) == set(good) and "something is wrong here" in bad(out[0])[PARTS]


def attempted(run):
    try:
        return build(run)
    except MemoryError as error:
        return error


@pytest.mark.parametrize(
    "error",
    [
        MemoryError("no room"),
        OSError(28, "No space left on device"),
        pl.exceptions.ComputeError("No space left on device (os error 28)"),
        pl.exceptions.PanicException("could not spawn threads"),
    ],
    ids=lambda e: type(e).__name__,
)
@pytest.mark.parametrize("place", ["file_messages", "conclude"])
def test_too_little_memory_or_disk_is_no_fault_of_the_log(place, error, tmp_path, monkeypatch):
    """The parse ends with a message and keeps nothing, not even that the log is broken, since it may work the next
    time.
    """

    def fails(*_, **__):
        raise error

    (tmp_path / "debug").write_text("\n".join(three_tasks()) + "\n")
    with monkeypatch.context() as patch:
        if place in PLAN.stages:
            replace(patch, place, fails)
        else:
            patch.setattr(insights, place, fails)
        with pytest.raises(store.LogError, match="The log could not be parsed, "):
            open_log(tmp_path)
    assert not list((tmp_path / ".vine-report").iterdir()) and len(open_log(tmp_path).runs[0]["tasks"]) == 3


def test_the_same_failures_give_the_same_text(monkeypatch):
    for name in ("file_messages", "clock_errors", "notices"):
        replace(monkeypatch, name, broken)
    assert len({bad(everything(None))[PARTS] for _ in range(5)}) == 1


def test_the_terminal_names_what_does_not_hold(tmp_path):
    lines = three_tasks()
    text = "\n".join(summary(facts_of([*lines[:9], "garbage", *lines[9:]], tmp_path), "run"))
    assert "CHECKS THAT DO NOT HOLD" in text and "Every line is known. The log gives 1 of" in text


# ------------------------------------------------------------------------------------------------ the header, as
# debug.c of dttools writes it


def with_header(lines, change):
    """The lines with another header, where change gets the time, the name of the program, the process, the subsystem
    and the text.
    """
    return [change(*re.match(r"(.{22}) (.*?)\[(\d+)\](\w+): ?(.*)", line, re.S).groups()) for line in lines]


@pytest.mark.parametrize(
    "name",
    [
        "resource_monitor",
        "python3.14",
        "my program (2)",
        "0:proc",
        "a[b] c: d",
        "x[1]",
        "",
        "n" * 4000,
        "vine_manager: ",
    ],
    ids=lambda n: n[:14],
)
def test_the_name_of_the_program_can_be_anything_and_change(name, tmp_path):
    """debug_config() takes the last part of a path, and a library can call it again in the middle of a run."""
    lines = three_tasks()
    n = place(lines, ": task 2")
    lines[n + 2 :] = with_header(lines[n + 2 :], lambda t, _, pid, sub, text: f"{t} {name}[{pid}]{sub}: {text}")
    facts = facts_of(lines, tmp_path)
    assert results(facts) == GOOD and not bad(facts) and len(facts["run"]) == 1


def test_the_first_name_of_a_message_with_several_subsystems(tmp_path):
    """Only one name is written, the first one of the table in debug.c, so a warning of the manager stands there as
    error or notice.
    """
    lines = three_tasks()
    for sub, text in (
        ("error", "Task 2 state change: RUNNING"),
        ("notice", "worker 10.0.0.1:10001 connected"),
        ("debug", ": complete 0"),
        ("my-application", "Task 3 state change: READY"),
    ):
        n = place(lines, text)
        lines[n] = lines[n].replace("]vine: ", f"]{sub}: ")
    facts = facts_of(lines, tmp_path)
    assert results(facts) == GOOD and not bad(facts)


def test_the_header_of_a_child_of_parrot(tmp_path):
    lines = with_header(three_tasks(), lambda t, name, pid, sub, text: f"{t} {name}[{pid}]<child:12> {sub}: {text}")
    facts = facts_of(lines, tmp_path)
    assert results(facts) == GOOD and not bad(facts)


def test_a_message_without_text(tmp_path):
    """Blanks at the end are taken away, also the one after the subsystem.

    Of a message above 64 KiB only the header is written.
    """
    lines = three_tasks()
    n = place(lines, ": complete 0")
    facts = facts_of([*lines[:n], lines[n].partition("vine: ")[0] + "vine:", *lines[n:]], tmp_path)
    assert results(facts) == GOOD and set(bad(facts)) == {KNOWN} and facts["run"]["unknown_lines"][0] == 1
    # The description of task 2 was too long
    a, b = place(lines, ": task 2"), place(lines, "Task 2 state change: READY")
    facts = facts_of([*lines[:a], lines[a].partition("vine: ")[0] + "vine:", *lines[b:]], tmp_path)
    assert (
        results(facts) == GOOD and {KNOWN, AGREE} <= set(bad(facts)) and "without its description" in bad(facts)[AGREE]
    )


@pytest.mark.parametrize(
    "text",
    [
        "2026/09/21 14:13:25.00 /usr/lib/x[7]vine: manager end",
        "2026/09/21 14:13:25.00 the program has no process",
        "2026/09/21 14:13:25 vine_manager[77]vine: manager end",
        "2026-09-21 14:13:25.00 vine_manager[77]vine: manager end",
        "2026/09/21 25:13:25.00 vine_manager[77]vine: manager end",
        "2026/09/21 14:13:25.00 vine_manager[77]vine:manager end",
        " 2026/09/21 14:13:25.00 vine_manager[77]vine: manager end",
        "2026/09/21 14:13:25.00 vine_manager[]vine: manager end",
    ],
)
def test_a_text_that_is_nearly_a_header(text, tmp_path):
    lines = three_tasks()
    n = place(lines, "Task 2 state change: READY")
    facts = facts_of([*lines[: n + 1], text, *lines[n + 1 :]], tmp_path)
    assert results(facts) == GOOD and facts["run"]["unknown_lines"][0] == 1 and facts["run"]["duration_s"][0] == 20


def test_a_log_that_was_rotated(tmp_path):
    """At its size limit the file gets the name debug.old, always between two messages.

    A second time the older one is lost.
    """
    lines = [line + "\n" for line in three_tasks()]
    for n in (
        1,
        12,
        20,
        place(lines, "): cmd"),
        place(lines, "python x") if any("python x" in line for line in lines) else 25,
        len(lines) - 1,
    ):
        folder = tmp_path / str(n)
        folder.mkdir()
        (folder / "debug.old").write_text("".join(lines[:n]))
        (folder / "debug").write_text("".join(lines[n:]))
        assert difference([str(folder / "debug.old"), str(folder / "debug")]) == []
        (facts,) = map(derive, read_facts(folder))
        assert results(facts) == GOOD and not bad(facts)
    n = place(lines, "Task 2 state change: INITIAL")
    n = place(lines, ": task 2")
    facts = facts_of([line[:-1] for line in lines[n:]], tmp_path)
    assert (
        results(facts) == {2: "success", 3: "success"} and not facts["run"]["start_seen"][0] and KNOWN not in bad(facts)
    )


def test_another_process_writes_into_the_same_file(tmp_path):
    """Each message is one write at the end of the file, so whole messages of a worker or a factory stand between those
    of the manager.
    """
    lines, out = three_tasks(), []
    for n, line in enumerate(lines):
        out += [
            line,
            f"{line[:22]} vine_worker[99]vine: rx from manager: task {n}",
            f"{line[:22]} vine_factory[98]batch: job {n} submitted\nwith a second line",
        ]
    facts = facts_of("\n".join(out).split("\n"), tmp_path)
    assert results(facts) == GOOD and len(facts["sessions"]) == 1 and set(bad(facts)) <= {KNOWN}
    assert facts["attempts"]["cores"].to_list() == [1.0] * 3


@pytest.mark.parametrize(
    "change",
    [
        lambda t, name, pid, sub, text: f"{t.replace('/', '-')} {name}[{pid}]{sub}: {text}",
        lambda t, name, pid, sub, text: f"{t[:-3]} {name}[{pid}]{sub}: {text}",
        lambda t, name, pid, sub, text: f"{t} {name}[{pid}][{sub}] {text}",
        lambda t, name, pid, sub, text: f"[{t}] {name} {pid} {sub} {text}",
    ],
    ids=["date", "seconds", "subsystem", "all"],
)
def test_a_header_of_a_new_form(change, tmp_path):
    """The parse of such a log ends at once and says so, and when only its second half is new, a check does."""
    lines = with_header(three_tasks(), change)
    (tmp_path / "debug").write_text("\n".join(lines) + "\n")
    with pytest.raises(LogError, match="No line at its beginning has a header of the known form") as said:
        open_log(tmp_path)
    assert lines[0][:60] in str(said.value)
    old = three_tasks()
    n = place(old, ": task 3")
    facts = facts_of([*old[:n], *lines[n:]], tmp_path)
    assert facts["run"]["unknown_lines"][0] == len(old) - n and KNOWN in bad(facts)
    assert results(facts) == {**GOOD, 3: "unfinished"}


# ----------------------------------------------------------------------- one line is lost, and others still show it


def lose(lines, n):
    return lines[:n] + lines[n + 1 :]


def swap(lines, n):
    return [*lines[:n], lines[n + 1], lines[n], *lines[n + 2 :]]


def becomes(old, new):
    return lambda lines, n: [*lines[:n], lines[n].replace(old, new), *lines[n + 1 :]]


@pytest.mark.parametrize(
    ("log", "text", "damage", "found"),
    [
        ("killed-manager", "Task 5 state change: INITIAL", lose, "1 gap in the numbers of the tasks"),
        (
            "upstream-library",
            "Task 4 state change: RETRIEVED",
            becomes("DONE (5)", "READY (1)"),
            "1 task that waits again",
        ),
        (
            "fork-vault-reads",
            "needs_library vine-graph-",
            becomes("vine-graph-", "x"),
            "1 function call at a worker that never",
        ),
        ("upstream-cancelled", ": kill 4", lose, "1 attempt that ended without a result"),
        ("fork-lose-worker", "total tasks 3 ", lose, "1 end of a task before which one is missing"),
        ("fork-lose-worker", "Task 4 state change: WAITING_RETRIEVAL", swap, "1 end of a task at a worker where none"),
        ("fork-library", "function_slots", lose, "1 description of a task without its"),
    ],
)
def test_a_line_that_others_show_to_be_lost(tmp_path, log, text, damage, found):
    source = (fuzz.PUBLIC if (fuzz.PUBLIC / log).exists() else INVENTED) / log / "vine-logs" / "debug"
    lines = source.read_text().splitlines()
    assert "messages about one task agree" not in bad(facts_of(lines, tmp_path / "whole"))
    facts = facts_of(damage(lines, place(lines, text)), tmp_path / "damaged")
    assert found in bad(facts)["messages about one task agree"]


def test_a_time_of_a_worker_that_cannot_be(tmp_path):
    """A worker says when it began a task in microseconds since 1970, and 0 when it did not."""
    lines = (fuzz.PUBLIC / "fork-cancelled" / "vine-logs" / "debug").read_text().splitlines()
    n = place(lines, "complete 0 0 0 0 1795476922364163")
    facts = facts_of(becomes("1795476922364163", "99")(lines, n), tmp_path)
    assert "1 number left out, exec_start of complete" in bad(facts)["every number is possible"]
