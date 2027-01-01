"""The numbers of the pages against the summary in the terminal, and the tests of the JavaScript modules."""

import json
import os
import pathlib
import random
import re
import shutil
import subprocess

import polars as pl
import pytest

from taskvine_report import first_answers, formatting
from taskvine_report import summary as terminal
from taskvine_report.colours import contrast
from taskvine_report.metrics import METRICS, compute, question_key
from taskvine_report.store import open_log
from tests.logs import REAL, SMALL, there

ROOT = pathlib.Path(__file__).resolve().parents[1]
WEB = ROOT / "tests" / "web"
LOGS = [log / "vine-logs" for log in SMALL]
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(not NODE, reason="node is not there")


def ask(what, value=None):
    done = subprocess.run(
        [NODE, WEB / "numbers.mjs", what],
        input=json.dumps(value),
        capture_output=True,
        text=True,
        env={**os.environ, "UV_THREADPOOL_SIZE": "2"},
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_modules():
    done = subprocess.run(
        [NODE, "--test", "--test-concurrency=1", *sorted(WEB.glob("*.test.mjs"))], capture_output=True, text=True
    )
    assert done.returncode == 0, done.stdout[-4000:]


def test_words():
    """Numbers are written in the same way by both, also when they stand exactly between two steps."""
    r = random.Random(4)
    numbers = [
        0,
        0.004,
        0.01,
        0.05,
        0.25,
        0.5,
        0.75,
        0.95,
        0.996,
        1,
        1.25,
        1.75,
        2.5,
        9.95,
        9.96,
        10,
        59.94,
        59.95,
        59.96,
        60,
        61,
        90,
        99.94,
        99.95,
        100,
        119.5,
        0.9994,
        0.9995,
        0.9996,
        59.949,
        1023.4,
        1023.5,
        1023.96,
        1024,
        1536,
        1024**2 - 1,
        1024**4 - 1,
        102348.8,
        3569.9,
        3570,
        3599.4,
        3599.5,
        3600,
        3630,
        5430,
        86399,
        86400,
        90000,
        1e6,
        *(r.uniform(0, 100) for _ in range(300)),
        *(10 ** r.uniform(-4, 13) for _ in range(600)),
        *(r.randrange(4000) / 8 for _ in range(400)),
    ]
    run = {"start_epoch": 1771861741.09, "utc_offset_s": -18000.0}
    cases = (
        [(name, n) for name in ("count", "duration", "size", "times", "level", "coreTime") for n in numbers]
        + [("percent", n, 100) for n in numbers if n <= 100]
        + [("percent", n / 100, 1) for n in numbers if n <= 100]
    )
    cases += [
        ("percent", 0, 0),
        ("duration", None),
        ("size", None),
        ("some", 1, "task"),
        ("some", 2, "task"),
        ("some", 0, "run"),
        ("some", 1200, "entry", "entries"),
    ]
    cases += (
        [("often", n) for n in (1, 2, 3, 1210)]
        + [("partOf", n, 3, "task") for n in range(4)]
        + [
            ("partOf", 1, 1, "task"),
            ("partOf", 0, 1, "task"),
            ("partOf", 1200, 1200, "entry", "entries"),
            ("within", "less than 10 ms"),
            ("within", "8.4 s"),
        ]
    )
    expected = [
        getattr(formatting, {"coreTime": "core_time", "partOf": "part_of"}.get(name, name))(*values)
        for name, *values in cases
    ]
    for name, *values in cases:  # no unit is written that the next one says better
        text = getattr(formatting, {"coreTime": "core_time", "partOf": "part_of"}.get(name, name))(*values)
        assert (
            not re.match(r"(1000 ms|60 s|60 min|24 h|1,?024 ([KMG]i)?B|3,600 core s)\b", text) and " 60 " not in text
        ), (name, values, text)
    assert formatting.duration(3871.2 * 86400) == "3,871 d 5 h" or formatting.duration(3871.2 * 86400) == "3,871 d", (
        formatting.duration(3871.2 * 86400)
    )
    cases += [
        ("clock", {**run, "utc_offset_s": offset}, n) for n in numbers if n < 1e8 for offset in (-18000.0, None)
    ] + [("zone", {"utc_offset_s": s}) for s in (None, 0.0, -18000.0, 19800.0, -12600.0)]
    expected += [getattr(terminal, name)(*values) for name, *values in cases[len(expected) :]]
    wrong = [(case, theirs, ours) for case, theirs, ours in zip(cases, ask("words", cases), expected) if theirs != ours]
    assert not wrong, wrong[:10]


@pytest.mark.parametrize(
    "log", [*LOGS, REAL / "trijet", REAL / "lpc"], ids=lambda p: p.parent.name if p.name == "vine-logs" else p.name
)
def test_pages_say_what_the_summary_says(log, tmp_path):
    """Every number that the two pages write stands in the summary of the same run in the same way."""
    there(log)
    if log.name == "vine-logs":
        log = shutil.copytree(log, tmp_path / "vine-logs")
    asks = ask("asks")
    for facts in open_log(log).runs:
        text = "\n".join(terminal.summary(facts, "run"))
        answers = {
            chart: {
                name: compute(facts, a["metric"], None, a.get("where"), **a.get("params", {})).to_dict()
                for name, a in wanted.items()
            }
            for chart, wanted in asks.items()
        }
        page = ask("texts", answers)
        rows = {
            name: dict(lines)
            for chart in ("what-happened", "attempts-over-time")
            for name, lines in page[chart]["rows"].items()
        }
        row = lambda name: re.search(rf"^  {re.escape(name)}  +(.*)$", text, re.M)[1]

        for name, number in rows["cores"].items():
            if name == "connected":
                continue
            if name == "in use, lowest to highest":
                low, high = (
                    compute(facts, "core_use").tables["whole"].row(by_predicate=pl.col("series") == "in use")[2:]
                )
                assert number == f"{formatting.level(low)} to {formatting.level(high)}"
                continue
            line = re.search(rf"^  {re.escape(name)}  +((?:less than |more than )?[\d.]+%)", text, re.M)
            assert number == (line[1] if line else "0%"), name
        failed = re.search(r"^  attempts +([\d,]+)  ([\d,]+) without success, (.+)$", text, re.M)
        assert rows["attempts"].get("without success", "0") == failed[2]
        told = page["attempts-over-time"]["tell"]
        ended = facts["attempts"].filter(
            (facts["attempts"]["kind"] == "workflow") & facts["attempts"]["end"].is_not_null()
        )
        if len(ended):
            assert told.startswith(how_ended(ended))
        assert (
            rows["workers"].pop("connected").removeprefix("at most ")
            == re.search(r"at most ([\d,]+) at a time", text)[1]
        )
        left = row("left").split("  ", 1)
        assert sorted(f"{name} {number}" for name, number in rows["workers"].items()) == sorted(
            left[1].strip().split(", ") if len(left) > 1 else []
        )

        # Means over time have no line in the summary, so they are counted again from the tables
        length = facts["run"]["duration_s"][0]
        ran = facts["attempts"].filter(facts["attempts"]["result"].is_in(["failed"]))
        busy = sum(
            min(f if f is not None else e, e) - d
            for d, f, e in ran.filter(ran["kind"] == "workflow").select("dispatched", "finished", "end").iter_rows()
        )
        assert (
            rows["running"].get("without success", "0") == formatting.level(round(busy / length, 9)) if length else True
        )
        connected = (
            sum((e - s) * c for s, e, c in facts["core_ledger"].select("start", "end", "cores").iter_rows()) / length
            if length
            else 0
        )
        assert (
            rows["running"]["connected cores"] == formatting.level(round(connected, 9))
            and rows["cores"]["connected"] == f"mean {formatting.level(round(connected, 9))}"
        )

        the_tasks_page(facts, text, page)
        the_rest_of_the_overview(facts, text, page)


def the_rest_of_the_overview(facts, text, page):
    """The conclusions, the last steps and the main numbers."""
    flat = lambda s: " ".join(s.split())
    said, shown = flat(text), flat(page["what-stands-out"]["text"])
    at = -1
    for found in facts["insights"].iter_rows(named=True):
        after = shown.index(found["title"], at + 1)
        assert after > at and flat(found["text"]) in shown and flat(found["text"]) in said
        share = re.search(re.escape(found["title"]) + r", ([\d.]+%) of the core time", said)
        assert not share or f"{share[1]} of the core time" in shown[after:]
        at = after

    steps, block = page["last-steps"], text.partition("THE CHAIN OF STEPS BEFORE THE END\n")[2]
    assert sorted(
        [name.strip(), flat(f"{long}, {share}")]
        for name, long, share in re.findall(r"^  (\S.*?)  +(\S.*?)  +((?:less than |more than )?[\d.]+%)$", block, re.M)
    ) == sorted(steps["parts"])  # two parts can be equally long
    assert re.findall(r"^  at .*  task (\d+)  ", block, re.M) == [str(n) for n in steps["long"]]

    tiles = flat(page["main-numbers"]["text"])
    numbers = {row[0]: row[1] for row in page["main-numbers"]["rows"]}
    line = lambda name: re.search(rf"^  {re.escape(name)}  +(.*)$", text, re.M)
    tasks = facts["tasks"].filter(facts["tasks"]["kind"] == "workflow")
    assert (
        f"{formatting.count((tasks['result'] == 'success').sum())} of {formatting.count(len(tasks))}" in tiles
        if len(tasks)
        else "no task" in tiles
    )
    attempts, failed = re.match(r"([\d,]+)(?:  ([\d,]+) without success)?", line("attempts")[1]).groups()
    assert (f"{failed or 0} of {attempts}" if attempts != "0" else "no attempt") in tiles
    assert numbers["Workers"] == line("workers")[1].split()[0] and numbers["Length"] == formatting.duration(
        facts["run"]["duration_s"][0]
    )


def how_ended(ended):
    """The sentence of howEnded in words.js about attempts that ended."""
    by = lambda result: int((ended["result"] == result).sum())
    of = lambda n: formatting.part_of(n, len(ended), "attempt")
    failed, untaken = by("failed"), by("cancelled")
    if not failed:
        return f"{of(untaken)} ended with no result taken" if untaken else f"{of(len(ended))} succeeded"
    share = f", {formatting.percent(failed, len(ended))}" if failed < len(ended) else ""
    rest = f", and {formatting.count(untaken)} with no result taken" if untaken else ""
    return f"{of(failed)} ended without success{share}{rest}."


def the_tasks_page(facts, text, page):
    """The cards of the page about tasks that stand below the first one."""
    line = lambda name: re.search(rf"^  {re.escape(name)}  +(.*)$", text, re.M)
    attempts, tasks = facts["attempts"], facts["tasks"].filter(facts["tasks"]["kind"] == "workflow")
    done = attempts.filter(attempts["end"].is_not_null())
    number = lambda rows, name: int(rows.get(name, "0").replace(",", ""))

    # How attempts ended, with the numbers of the summary, and those of recovery tasks apart
    rows = dict(page["attempts-ended"]["rows"]["ended"])
    failed = done.filter(done["result"] == "failed")
    reasons = (
        {
            named.strip(): int(n.replace(",", ""))
            for named, n in (part.rsplit(" ", 1) for part in line("reasons")[1].split(", "))
        }
        if line("reasons")
        else {}
    )
    lost, again = (len(failed.filter(failed["kind"] == kind)) for kind in ("workflow", "recovery"))
    assert {
        name: number(rows, name)
        for name in rows
        if name not in ("succeeded", "no result taken") and not name.startswith("recovery")
    } == reasons
    assert number(rows, "recovery attempts without success") == again and sum(reasons.values()) == lost
    told, sent = (
        page["attempts-ended"]["tell"],
        line("recovery tasks")
        and re.search(r"([\d,]+) attempts?(?:, ([\d,]+) without success)?", line("recovery tasks")[1]),
    )
    if len(own := done.filter(done["kind"] == "workflow")):
        assert told.startswith(how_ended(own))
    if sent and len(done.filter(done["kind"] == "recovery")) == int(sent[1].replace(",", "")):
        assert f"{sent[2] or 0} of {sent[1]} recovery attempt" in told
    assert number(rows, "succeeded") == len(done.filter((done["result"] == "success") & (done["kind"] == "workflow")))
    assert sum(number(rows, name) for name in rows) == len(
        done.filter(done["result"].is_in(["success", "failed", "cancelled"]))
    )

    # The narrow rows on top of the timeline
    top = {name: dict(lines) for name, lines in page["timeline"]["rows"].items()}
    assert (
        number(top["failed"], "without success") == lost
        and number(top["failed"], "recovery attempts without success") == again
    )
    left = line("left")[1].split("  ", 1)
    assert sum(number(top["workers"], name) for name in top["workers"] if name != "connected") == int(
        left[0].replace(",", "")
    )
    assert number(top["workers"], "connected") == len(facts["sessions"])

    # Progress
    told, marks = page["progress"]["tell"], line("succeeded after")
    assert told.startswith(
        (f"{formatting.part_of(int((tasks['result'] == 'success').sum()), len(tasks), 'task')} had succeeded")
        if len(tasks)
        else "There is no task"
    )
    reached = (
        [(s, when) for s, when in re.findall(r"([\d.]+)% ([^,]+?)(?:,|$)", marks[1]) if when != "never"]
        if marks
        else []
    )
    # Parts that were reached after the same time are said once, with the largest of them
    last = [r for r, after in zip(reached, [*reached[1:], (None, None)]) if r[1] != after[1]]
    parts = [f"{'all' if share == '100' else share + '%'} after {when}" for share, when in last]
    if parts and len(tasks) > 1:
        parts[0] = re.sub(r" after", " of all tasks had succeeded after", parts[0], count=1)
        says = ", ".join(parts[:-1]) + (" and " if len(parts) > 1 else "") + parts[-1]
        assert told.endswith(f"  {re.sub('^all of all', 'All', says)}.")

    # The states while tasks waited, with the same words and the same shares
    causes = {row[0]: row[2] for row in page["waits"]["rows"] if len(row) == 4 and "core" not in row[3]}
    listed = dict(
        re.findall(
            r"^  (\S.*?)  +((?:less than |more than )?[\d.]+%)$",
            text.partition("While tasks were waiting\n")[2].partition("\n\n")[0],
            re.M,
        )
    )
    assert {name: causes.get(name) for name in listed} == listed

    # The phases
    spent = {row[0]: row[2:6] for row in page["times"]["rows"] if len(row) == 7}
    for name, long in (
        ("waiting", "waiting in the queue"),
        ("sent", "sent, not begun"),
        ("execution", "running"),
        ("retrieval", "finished, waiting for the manager"),
    ):
        found = re.search(rf"^  {name}  +(.*)$", text.partition("time spent")[2].partition("\n\n")[0], re.M)
        assert (re.split(r"  +", found[1]) if found and spent[long][0] else [""] * 4) == spent[long], name

    # Every task and every attempt is in one category
    kind = [row for row in page["categories"]["rows"] if len(row) == 10 and row[0] != "Category"]
    whole = lambda column: sum(int(row[column].split(", ")[0].replace(",", "")) for row in kind)
    assert whole(1) == tasks["done"].count() and whole(2) == len(done.filter(done["kind"] == "workflow"))
    assert (
        whole(3) == len(failed.filter(failed["kind"] == "workflow"))
        and whole(8) == facts["tasks"]["done"].count() - tasks["done"].count()
    )

    if len(tasks):
        number_of = dict(tasks.group_by("attempts").len().iter_rows())
        most, once, never = max(number_of), number_of.get(1, 0), number_of.get(0, 0)
        told = page["tries"]["tell"]
        if not most:
            assert told == "No task was sent to a worker."
        elif once == len(tasks):
            assert told == f"{formatting.part_of(once, once, 'task')} {'was' if once == 1 else 'were'} sent once."
        else:
            assert told.startswith(formatting.percent(once, len(tasks)) if once else "None of ")
            assert most < 2 or (
                f"{formatting.some(number_of[most], 'task')} {'was' if number_of[most] == 1 else 'were'} sent "
                f"{formatting.often(most)}" in told
            )
            assert (f"{formatting.count(never)} {'was' if never == 1 else 'were'} never sent" in told) == (never > 0)
    if again := line("recovery tasks"):
        n, kept, sent, bad = re.match(
            r"([\d,]+)  ([\d,]+) succeeded, ([\d,]+) attempts?(?:, ([\d,]+) without success)?",
            re.sub(r"^ *", "", again[1]),
        ).groups()
        assert page["recovery"]["tell"].startswith(f"{formatting.some(int(n.replace(',', '')), 'recovery task')} in ")
        assert page["recovery"]["tell"].endswith(
            f"{bad if bad not in (None, '0') else 'none'} of their "
            f"{formatting.some(int(sent.replace(',', '')), 'attempt')} ended without success."
        )
    else:
        assert page["recovery"]["tell"].startswith("No recovery task")
    if libraries := line("libraries"):
        sent, ready, calls = (int(n.replace(",", "")) for n in re.findall(r"[\d,]*\d", libraries[1]))
        rows = page["recovery"]["rows"]
        table = rows[next(n for n, row in enumerate(rows) if row[0] == "Library") + 1 :]
        assert [sum(int(row[c].replace(",", "")) for row in table) for c in (1, 2, 6)] == [sent, ready, calls]


@pytest.mark.parametrize(
    "log", [*LOGS, REAL / "trijet", REAL / "lpc"], ids=lambda p: p.parent.name if p.name == "vine-logs" else p.name
)
def test_workers_and_data_say_what_the_summary_says(log, tmp_path):
    """The numbers of these two pages that the summary has too are written in the same way."""
    there(log)
    if log.name == "vine-logs":
        log = shutil.copytree(log, tmp_path / "vine-logs")
    ours = {
        "cores",
        "joins",
        "machines",
        "lifetimes",
        "resources",
        "throughput",
        "routes",
        "peer-transfers",
        "failures",
        "host-matrix",
        "senders",
        "hits",
        "reconnects",
        "host-use",
    }
    asks = {chart: wanted for chart, wanted in ask("asks").items() if chart in ours}
    for facts in open_log(log).runs:
        text = "\n".join(terminal.summary(facts, "run"))
        page = ask(
            "texts",
            {
                chart: {
                    name: compute(facts, a["metric"], None, a.get("where"), **a.get("params", {})).to_dict()
                    for name, a in wanted.items()
                }
                for chart, wanted in asks.items()
            },
        )
        line = lambda name: (found := re.search(rf"^  {re.escape(name)}  +(.*)$", text, re.M)) and found[1]
        lines = lambda chart: {name: dict(rows) for name, rows in page[chart]["rows"].items()}
        first = lambda chart: {row[0]: row[1:] for row in page[chart].get("rows", []) if row}

        # Cores
        for name, number in lines("cores").get("use", {}).items():
            if name not in ("connected", "in use, lowest to highest"):
                assert number == ((line(name) or "0%").split("  ")[0]), name
        # Workers
        sessions, hosts = len(facts["sessions"]), facts["sessions"]["host"].n_unique()
        joined = lines("joins").get("changes", {})
        if sessions:
            assert re.match(r"[\d,]+", line("connections"))[0] == joined.pop("connected") == formatting.count(sessions)
            workers = len(facts["workers"])
            times = ("once" if workers == 1 else "once each") if workers == sessions else formatting.often(sessions)
            assert page["joins"]["tell"].startswith(
                f"{formatting.some(workers, 'worker')} connected {times}, and at most"
            )
            assert (
                re.search(r"at most ([\d,]+) at a time", line("workers"))[1]
                == re.search(r"at most ([\d,]+) (?:was|were)", page["joins"]["tell"])[1]
            )
            left = line("left").split("  ", 1)
            assert sorted(f"{name} {n}" for name, n in joined.items()) == sorted(
                left[1].strip().split(", ") if len(left) > 1 else []
            )
            assert re.search(r"on ([\d,]+) machine", line("workers"))[1] == formatting.count(hosts)
            never = re.search(r"([\d,]+) never got a task", line("connections"))
            assert (
                (f"{never[1]} of {formatting.some(sessions, 'connection')}" in first("resources"))
                if never and never[1] != "0"
                else "Every worker got a task." in page["resources"]["text"]
            )
        else:
            assert page["joins"]["tell"] == "No worker was connected in this run."
        # Transfers, each way with its reason
        way = {
            "From the manager to workers": "manager to worker",
            "Between workers": "worker to worker",
            "From urls to workers": "url to worker",
            "From workers to the manager": "worker to manager",
        }
        why = {
            "a task needed it": "needed",
            "standard output": "stdout",
            "a copy that no task asked for": "extra copy",
            "a result": "result",
            "a checkpoint": "checkpoint",
        }
        table = [(way[r[0]], why.get(r[1], r[1]), r[2], r[3], r[4]) for r in page["routes"]["rows"][1:]]
        listed = re.findall(
            r"^  ((?:manager|worker|url) to (?:manager|worker))  +(\S.*?)  +([\d,]+)  +([\d,]+)  +(\S.*)$", text, re.M
        )
        assert sorted(table) == sorted(listed)
        between = [r for r in table if r[0] == "worker to worker"]
        number = lambda n: int(n.replace(",", ""))
        assert sum(
            number(n) for name, n in lines("peer-transfers").get("peers", {}).items() if name.endswith("failed")
        ) == sum(number(r[3]) for r in between)
        assert sum(number(n) for n in lines("peer-transfers").get("peers", {}).values()) == sum(
            number(r[2]) for r in between
        )
        causes = re.search(r"Failed between workers, (.+?)\.$", text, re.M | re.S)
        named = {"the worker that received it left": "worker left"}
        assert sorted(f"{named.get(r[0], r[0])} {r[1]}" for r in page["failures"]["rows"][1:] if len(r) == 5) == sorted(
            " ".join(causes[1].split()).split(", ") if causes else []
        )


def test_every_line_has_a_name():
    """Names in style.json belong to metrics or to columns of the lists, and their colours are there."""
    from taskvine_report.server.tables import OTHER_WORDS, WORDS

    style = json.loads((ROOT / "taskvine_report" / "style.json").read_text())
    for metric, names in style["names"].items():
        assert metric in {*METRICS, *WORDS.values(), *OTHER_WORDS.values()}
        assert all(
            colour in style["colour"] and look in ([], ["hatched"], ["edged"]) for _, colour, *look in names.values()
        ), metric
    left, stayed = style["names"]["joins_leaves"], style["names"]["lifetimes"]
    assert all(left[word] == stayed[word] for word in set(left) & set(stayed)), (
        "a reason to leave looks the same in both charts"
    )
    assert all(
        set(value) == {"light", "dark"} and all(re.fullmatch("#[0-9a-f]{6}", v) for v in value.values())
        for value in style["colour"].values()
    )
    files = "".join(
        p.read_text()
        for p in (ROOT / "taskvine_report" / "web").rglob("*")
        if p.suffix in (".js", ".css") and "vendor" not in p.parts
    )
    assert not re.search(r"#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b", files), "colours belong into style.json"
    assert set(re.findall(r"var\(--([a-z0-9-]+)\)", files)) <= {
        *style["colour"],
        *(f"text-{n}" for n in style["text"]),
        "font",
        "ink",
        "left",  # the width of the menu
        "on",  # the colour of words on a mark, which is one of --on-success and so on
    }


def test_the_answers_of_a_parse_are_those_that_the_cards_ask_for():
    """What is made while a large log is parsed is what the pages ask for the whole run, no more and no less.

    Some cards need no help, since their answers take less than a second in a run with 3.6 million attempts.
    """
    quick = {"file-sizes", "host-matrix", "lifetimes", "reconnects"}
    asked = {
        question_key(a["metric"], a.get("params") or {}, a.get("where") or {})
        for card, ask_ in ask("asks").items()
        if card not in quick
        for a in ask_.values()
    }
    assert asked == {question.key for question in first_answers.QUESTIONS}


def test_marks_can_be_seen():
    """Every colour of a mark has a contrast of 3 to 1 on its card, and every text has 4.5 to 1."""
    style = formatting.STYLE
    # A paler step has a line in the full colour around it, so that one has to be seen, and the steps have to differ
    # from each other
    marks = {
        colour.split("-")[0] if look == ["edged"] else colour
        for names in style["names"].values()
        for _, colour, *look in names.values()
    } | {"transfer"}
    apart = lambda a, b, mode: contrast(style["colour"][a][mode], style["colour"][b][mode])
    for mode in ("light", "dark"):
        steps = ("card", "transfer-low", "transfer-mid", "transfer")
        assert all(apart(a, b, mode) >= 1.35 for a, b in zip(steps, steps[1:])), mode
        assert [apart("card", name, mode) for name in steps] == sorted(apart("card", name, mode) for name in steps), (
            mode
        )
    # Idle cores only ever fill the rest of an area, up to the dashed line of the connected cores.  That line and the
    # legend show where they end, so their grey does not have to.  With 3 to 1 half of a picture was one grey block that
    # hid the failures. The same holds for cores with attempts that a filter or the legend leaves out.
    marks -= {"idle", "other"}
    for mode in ("light", "dark"):
        for name, least in [*((m, 3) for m in marks), ("control", 3), ("text", 4.5), ("quiet", 4.5)]:
            assert apart(name, "card", mode) >= least, (name, mode)
