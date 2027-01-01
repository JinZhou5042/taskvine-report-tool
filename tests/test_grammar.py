"""The scanner and its table of messages."""

import pathlib
import random
import re

import numpy as np
import pytest

from taskvine_report import grammar
from taskvine_report.facts.schema import TABLES
from taskvine_report.grammar import messages, reference
from tests.logs import PUBLIC, SMALL, there

native = pytest.importorskip("taskvine_report.grammar._scan").scan
HEAD = "2026/03/01 10:00:{:05.2f} vine_manager[{}]{}: {}\n"


def write(tmp_path, messages, pid=77, name="debug"):
    """A log with one message each hundredth of a second.  A message may say which process and subsystem wrote it."""
    text = ""
    for number, message in enumerate(messages):
        who, system = pid, "vine"
        if isinstance(message, tuple):
            who, system, message = message
        text += HEAD.format(number / 100, who, system, message)
    path = tmp_path / name
    path.write_text(text)
    return str(path)


def difference(paths, engine=native):
    a, b = grammar.scan(paths, engine), grammar.scan(paths, reference.scan)
    out = [
        name
        for name in (
            "rule_lines",
            "lines",
            "file_lines",
            "jumps",
            "unknown",
            "unknown_lines",
            "cut_lines",
            "suspects",
            "broken",
            "broken_count",
            "witnesses",
            "_string_data",
        )
        if getattr(a, name) != getattr(b, name)
    ]
    out += [
        name
        for name in ("index", "sessions", "processes", "_string_ends")
        if not np.array_equal(getattr(a, name), getattr(b, name))
    ]
    for kind in grammar.RULES.kinds:
        x, y = a.arrays(kind), b.arrays(kind)
        out += [(kind, "table")] if not a.table(kind).equals(b.table(kind)) else []
        out += [
            (kind, column)
            for column in x
            if x[column].dtype != y[column].dtype or x[column].tobytes() != y[column].tobytes()
        ]
    assert sum(a.rule_lines) + a.unknown_lines + a.cut_lines == a.lines
    return out


@pytest.mark.parametrize("log", SMALL, ids=lambda p: p.name)
def test_every_line_is_known(log):
    events = grammar.scan(grammar.log_files(there(log)))
    assert events.unknown_lines == 0, [events.text(line) for line, _, _ in events.unknown[:5]]
    assert events.cut_lines == 0
    assert events.lines == sum(pathlib.Path(p).read_bytes().count(b"\n") for p in events.paths)


@pytest.mark.parametrize("log", SMALL, ids=lambda p: p.name)
def test_both_engines_agree(log):
    assert difference(grammar.log_files(there(log))) == []


@pytest.mark.parametrize("seed", range(40))
def test_both_engines_agree_on_damaged_logs(tmp_path, seed):
    chance = random.Random(seed)
    data = bytearray(
        (chance.choice(sorted(PUBLIC.iterdir())) / "vine-logs" / "debug")
        .read_bytes()
        .replace(b"\n", b"\r\n" if seed % 4 == 3 else b"\n")
    )
    start = chance.randrange(len(data) // 2)
    data = data[start : start + 60000]
    for _ in range(chance.choice([0, 3, 30, 300])):
        at = chance.randrange(len(data))
        action = chance.randrange(5)
        if action == 0:
            data[at] = chance.randrange(256)
        elif action == 1:
            del data[at : at + chance.choice([1, 5, 200])]
        elif action == 2:
            data[at:at] = chance.choice(
                [
                    b"\n",
                    b"\0",
                    b"(",
                    b"): ",
                    b"{}",
                    b"\xff\xfe",
                    b" ",
                    b"-",
                    b"99999999999999999999",
                    b"\n\n",
                    b"\r",
                    b"\r\n",
                ]
            )
        elif action == 3:
            data[at:at] = b"\n2026/03/01 10:00:00.00 x[5]vine: something nobody has seen before\n"
        else:
            other = chance.randrange(len(data))
            data[at:at] = data[other : other + 300]
    path = tmp_path / "debug"
    path.write_bytes(bytes(data[: chance.randrange(1, len(data))]))
    assert difference([str(path)]) == []


def test_every_field_has_a_place():
    for rule in messages.RULES:
        fields = dict(re.findall(r"\{(\w+):(\w)\}", rule.pattern))
        assert set(fields) <= set(rule.use), rule
        assert set(rule.use) - set(fields) - {"what"} <= {"_"}, rule
        assert rule.use, rule
        for name, use in rule.use.items():
            assert use[:2] in ("= ", "- ") or re.fullmatch(r"\w+(\.\w+)?(, \w+(\.\w+)?)*", use), (rule, name)
            if name in fields and use[:2] not in ("= ", "- "):
                assert fields[name] != "_", f"{name} of {rule.pattern} is used but not stored"


def test_columns_of_a_kind_have_one_type():
    for columns in grammar.RULES.columns:
        assert len({name for name, _ in columns}) == len(columns), columns


def test_raw_text_may_look_like_messages(tmp_path):
    to = "tx to h (1.1.1.1:5): "
    command = "echo a\n2026/03/01 10:00:00.00 vine_manager[77]vine: manager end\nend"
    new = to + f"task 7\ncmd {len(command)}\n{command}category default\ncores 2.000\nenv 3\nend\ninfile f-1 a 0\nend"
    old = [
        to + "task 8",
        to + "cmd 9",
        "echo\nkill",
        to + "category x y",
        to + "outfile f-2 b 0",
        to + "end",
        "manager end",
    ]
    path = write(tmp_path, ["worker 1.1.1.1:5 connected", new, *old])
    events = grammar.scan([path])
    assert difference([path]) == []
    assert events.unknown_lines == 0 and events.count("manager_end") == 1
    tasks = events.table("task")
    assert tasks["task"].to_list() == [7, 8]
    assert events.strings.gather(tasks["command"]).to_list() == [command, "echo\nkill"]
    assert events.strings.gather(tasks["category"]).to_list() == ["default", "x y"]
    assert tasks["cores"].to_list() == [2.0, None]
    assert events.table("task_input")["block"].to_list() == [2]
    assert events.text(2)[0].endswith("task 7")


def test_an_address_that_comes_back_is_a_new_connection(tmp_path):
    path = write(
        tmp_path,
        [
            "worker 1.1.1.1:5 connected",
            "tx to h (1.1.1.1:5): check",
            "worker h (1.1.1.1:5) removed",
            "worker 1.1.1.1:5 connected",
            "rx from h (1.1.1.1:5): alive",
        ],
    )
    events = grammar.scan([path])
    assert events.table("check")["session"].to_list() == [0]
    assert events.table("alive")["session"].to_list() == [1]
    assert events.table("removed")["worker"].to_list() == [0]


def test_two_managers_in_one_file_do_not_mix(tmp_path):
    path = write(
        tmp_path,
        [
            (1, "vine", "tx to h (1.1.1.1:5): task 1"),
            (2, "vine", "tx to h (1.1.1.1:5): task 1"),
            (1, "vine", "tx to h (1.1.1.1:5): category a"),
            (2, "vine", "tx to h (1.1.1.1:5): category b"),
            (2, "vine", "tx to h (1.1.1.1:5): end"),
            (1, "vine", "tx to h (1.1.1.1:5): end"),
        ],
    )
    tasks = grammar.scan([path]).table("task")
    assert tasks["pid"].to_list() == [2, 1]
    assert tasks["session"].to_list() == [1, 0]
    assert tasks["category"].n_unique() == 2


def test_rotated_log_is_read_as_one(tmp_path):
    messages = [f"Task {n} state change: INITIAL (0) to READY (1)" for n in range(3000)]
    write(tmp_path, messages[:1700], name="debug.old")
    write(tmp_path, messages[1700:], name="debug")
    events = grammar.scan(grammar.log_files(tmp_path))
    assert events.lines == 3000 and events.file_lines == [1, 1701, 3001]
    assert events.table("state")["task"].to_list() == list(range(3000))
    for line in (1, 1024, 1025, 1700, 1701, 2724, 2725, 3000):
        assert f"Task {line - 1} " in events.text(line)[0]
    assert [t.split("Task ")[1].split()[0] for t in events.text(1699, 1702)] == ["1698", "1699", "1700", "1701"]


def test_a_message_goes_over_from_one_file_into_the_next(tmp_path):
    """The thread that reads such a message comes to the second file before another one has counted the lines in front
    of it.  This is a matter of luck, so it is tried often.
    """
    lines = [HEAD.format(0, 77, "vine", f"Task {n} state change: INITIAL (0) to READY (1)") for n in range(1400)]
    command = "".join(lines[100:260])
    lines[100:260] = [
        HEAD.format(0, 77, "vine", "tx to w.example.test (10.0.0.1:9000): task 3"),
        HEAD.format(0, 77, "vine", f"tx to w.example.test (10.0.0.1:9000): cmd {len(command)}"),
        command,
    ]
    text = "".join(lines)
    at = text.index(command) + len(command) * 3 // 4
    for name, part in (("debug.old", text[:at]), ("debug", text[at:])):
        (tmp_path / name).write_text(part)
    paths = [str(tmp_path / name) for name in ("debug.old", "debug")]
    assert difference(paths) == []
    known = grammar.scan(paths, reference.scan).index
    wrong = sum(
        not np.array_equal(grammar.scan(paths, lambda *given: native(*given, 4, 4000)).index, known)
        for _ in range(1500)
    )
    assert wrong == 0


def test_unknown_and_cut_lines_are_counted(tmp_path):
    path = write(tmp_path, ["manager start", "a message from the future 12", "manager end"])
    with open(path, "r+") as log:
        text = log.read()
        log.seek(0)
        log.write("end of a line\n" + text + "2026/03/01 10:00:01.00 vine_manager[77]vine: worker 1.1.1.1:5 conn")
    events = grammar.scan([path])
    assert (events.lines, events.unknown_lines, events.cut_lines) == (5, 1, 2)
    assert "from the future" in events.text(events.unknown[0][0])[0]
    assert difference([path]) == []


def test_empty_log(tmp_path):
    (tmp_path / "debug").write_bytes(b"")
    assert grammar.scan(grammar.log_files(tmp_path)).lines == 0
    assert difference([str(tmp_path / "debug")]) == []


SAMPLE = {"i": "7", "f": "1.5", "s": "word", "x": "some text", "_": "word", "w": "10.0.0.1:5"}
PLACE = {"plain": "", "rx": "rx from h (10.0.0.1:5): ", "tx": "tx to h (10.0.0.1:5): ", "about": "h (10.0.0.1:5) "}


def test_no_rule_hides_another(tmp_path):
    """A message made from each pattern has to come out as that kind of message."""
    wrong = []
    for rule in messages.RULES:
        if rule.where not in PLACE or rule.into:
            continue
        text = re.sub(r"\{(\w+):(\w)\}", lambda m: SAMPLE[m[2]], rule.pattern).replace("{{", "{").replace("}}", "}")
        events = grammar.scan([write(tmp_path, [PLACE[rule.where] + text])])
        kinds = [messages.RULES[n].kind for n, lines in enumerate(events.rule_lines) if lines]
        if kinds != [rule.kind]:
            wrong.append((rule.pattern, kinds))
    assert not wrong


def test_every_fact_has_a_column():
    """What the table of messages promises has to be in the schema of the fact tables."""
    named = {
        name.strip()
        for rule in messages.RULES
        for use in rule.use.values()
        if use[:2] not in ("= ", "- ")
        for name in use.split(",")
    }
    assert not [
        name
        for name in sorted(named)
        if name.split(".")[1:] not in [[c] for c in TABLES.get(name.split(".")[0], ("", {}))[1]]
    ]


def test_output_of_a_library_in_place_of_a_message(tmp_path):
    """The forms are those of poncho/library_network_code.py.  Other text that no rule knows stays unknown."""
    said = [
        "TASK 1 work starts in PID 9",
        "TASK 1 error: execution failed due to boom",
        "library task starts running in process 9",
        "task id              7",
        "3 functions running concurrently",
        "error: pipe fd closed",
    ]
    hello = ["worker 10.0.0.1:5 connected", "rx from unknown (10.0.0.1:5): taskvine 14 h Linux x86_64 8.0.0"]
    known = [f"rx from h (10.0.0.1:5): 12/29/26 19:06:17.980819 {text}" for text in said]
    other = [
        "rx from h (10.0.0.1:5): TASK 1 work starts in PID 9",
        "rx from h (10.0.0.1:5): some words of a program",
        "rx from h (10.0.0.1:5): 12/29/26 noon TASK 1",
    ]
    path = write(tmp_path, hello + known + other)
    events = grammar.scan([path])
    assert [lines for rule, lines in zip(messages.RULES, events.rule_lines) if rule.kind == "library_output"] == [
        len(known)
    ]
    assert [line for line, _, _ in events.unknown] == [9, 10, 11]
    assert difference([path]) == []
