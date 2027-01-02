"""The server, asked like a browser does."""

import gzip
import json
import os
import pathlib
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

import polars as pl
import pytest

from taskvine_report import first_answers, store
from taskvine_report import lists as tables
from taskvine_report.facts import read_facts
from taskvine_report.metrics import METRICS, as_json, compute
from taskvine_report.metrics.timeline import timeline
from taskvine_report.server import create_app
from taskvine_report.server.app import WEB
from taskvine_report.server.runs import Reading, Runs, size_of
from taskvine_report.store import LogError, open_log
from tests.logs import INVENTED, PUBLIC, SMALL, copied, there

ROOT = pathlib.Path(__file__).resolve().parents[1]
LOGS, RUN = PUBLIC, "fork-lose-worker"
REPORT = [
    sys.executable,
    "-c",
    "import sys; from taskvine_report.cli import report; sys.exit(report())",
    "--debug-logs",
]
ODD = ["分析 第二次", "Übung ñ", "a b&c=d#e?f%20", "<img src=x onerror=alert(1)>", "run", "run.2", "x" * 200]


@pytest.fixture(scope="module")
def folder(tmp_path_factory):
    """Runs with all kinds of names, and one log that is no log."""
    top = tmp_path_factory.mktemp("runs")
    for name in ODD:
        shutil.copytree(LOGS / RUN / "vine-logs", top / name / "vine-logs")
    copied(INVENTED / "two-managers", top / "two")
    (top / "empty" / "vine-logs").mkdir(parents=True)
    (top / "empty" / "vine-logs" / "debug").write_text("this is no log\n")
    return top


@pytest.fixture(scope="module")
def client(folder):
    return create_app([folder]).test_client()


def runs(client):
    return {r["name"]: r for r in client.get("/api/v2/runs").json["runs"]}


def opened(client, run):
    for _ in range(600):
        answer = client.get(f"/api/v2/runs/{run}")
        if answer.status_code != 202:
            return answer
        assert answer.json["state"] == "reading"
        time.sleep(0.05)
    raise AssertionError("the log was not read")


@pytest.fixture(scope="module")
def run(client):
    """The address of a run that is open, and its tables."""
    entry = opened(client, runs(client)["run"]["id"]).json
    path, _ = client.application.config["RUNS"].find(entry["id"])
    return f"/api/v2/runs/{entry['id']}", entry["version"], open_log(path).runs[0]


# ------------------------------------------------------------------------------------------------------------- runs


def test_a_run_can_have_any_name(client):
    """Bug 6.  A name in Chinese went into a header, and the page was loading forever."""
    found = runs(client)
    assert set(ODD) | {"empty"} <= set(found)
    assert len({r["id"] for r in found.values()}) == len(found)
    for name in ODD:
        assert re.fullmatch(r"[A-Za-z0-9-]{1,60}", found[name]["id"])
        answer = opened(client, found[name]["id"])
        assert answer.status_code == 200 and answer.json["name"] == name
        for key, value in answer.headers:
            value.encode("ascii")


def test_a_name_that_is_no_text(tmp_path):
    folder = os.fsencode(tmp_path) + b"/bad\xff"
    try:
        os.makedirs(folder)
    except OSError:
        pytest.skip("this file system has only names that are text")
    shutil.copytree(LOGS / RUN / "vine-logs", os.fsdecode(folder) + "/vine-logs")
    client = create_app([tmp_path]).test_client()
    (entry,) = client.get("/api/v2/runs").json["runs"]
    answer = opened(client, entry["id"])  # Polars cannot write there, and the page can say it
    assert answer.status_code == 200 or answer.status_code == 422 and answer.json["error"]["message"]


def test_two_managers_in_one_log(client):
    first = opened(client, runs(client).get("two", runs(client).get("two, run 1"))["id"]).json
    found = runs(client)
    second = opened(client, found["two, run 2"]["id"]).json
    assert (
        found["two, run 2"]["id"] == first["id"] + ".2"
        and first["run"]["last_line"] < second["run"]["first_line"]
        and second["name"] == "two, run 2"
    )
    assert client.get(f"/api/v2/runs/{first['id']}.3").status_code == 404


def test_a_log_that_cannot_be_read(client):
    answer = opened(client, runs(client)["empty"]["id"])
    assert answer.status_code == 422 and "no line of a TaskVine manager" in answer.json["error"]["message"]
    assert runs(client)["empty"]["state"] == "failed"


def test_a_log_that_grows(tmp_path, monkeypatch):
    """Answers belong to one version of the log.

    A page goes on with the version that it was opened with, and its lines are still there.
    """
    log = tmp_path / "vine-logs"
    log.mkdir()
    lines = (LOGS / RUN / "vine-logs" / "debug").read_bytes().splitlines(keepends=True)
    (log / "debug").write_bytes(b"".join(lines[: len(lines) // 2]))
    monkeypatch.setattr("taskvine_report.server.runs.FRESH", 0)
    client = create_app([tmp_path]).test_client()
    (entry,) = client.get("/api/v2/runs").json["runs"]
    address = f"/api/v2/runs/{entry['id']}"
    old = opened(client, entry["id"]).json
    answer = client.get(f"{address}/metrics/core_time?v={old['version']}")
    old_time = answer.json
    assert "immutable" in answer.headers["Cache-Control"]
    (log / "debug").write_bytes(b"".join(lines))
    assert (
        client.get(f"{address}/metrics/core_time?v={old['version']}").status_code == 200
    )  # the page can go on with what it shows
    new = opened(client, entry["id"]).json
    assert new["version"] != old["version"] and new["run"]["lines"] > old["run"]["lines"]
    times = [client.get(f"{address}/metrics/core_time?v={one['version']}").json for one in (old, new)]
    assert times[0] == old_time != times[1]
    text = [line.decode().rstrip("\n") for line in lines[2:4]]
    for one in (old, new):
        assert client.get(f"{address}/lines?v={one['version']}&first=3&last=4").json["lines"] == text
    answer = client.get(f"{address}/metrics/core_time?v=another-one-1")
    assert answer.status_code == 409 and answer.headers["Cache-Control"] == "no-store"
    (log / "debug").write_bytes(b"".join(lines[5:]))  # this is another log
    assert client.get(f"{address}/lines?v={old['version']}&first=3").status_code == 410
    os.remove(log / "debug")
    assert client.get(address).json["log_there"] is False


def test_small_logs_are_read_before_somebody_opens_them(tmp_path):
    """They were read one after the other while the list was open, each after a pause, so the pictures took long."""
    for n in range(3):
        copied(LOGS / RUN, tmp_path / str(n))
    client = create_app([tmp_path]).test_client()
    assert {run["state"] for run in client.get("/api/v2/runs").json["runs"]} == {"new"}
    assert {run["state"] for run in client.get("/api/v2/runs?read=small").json["runs"]} == {"reading"}
    for _ in range(600):
        found = client.get("/api/v2/runs?read=small").json["runs"]
        if not {run["state"] for run in found} & {"reading", "new"}:
            break
        time.sleep(0.05)
    assert [run["state"] for run in found] == ["ready"] * 3 and all(run["picture"] for run in found)


def test_a_log_that_is_written_to_all_the_time(tmp_path):
    """Each reading found a log that had grown since, and read it again for ever."""
    log = tmp_path / "vine-logs" / "debug"
    log.parent.mkdir()
    data = (LOGS / RUN / "vine-logs" / "debug").read_bytes()
    log.write_bytes(data[: len(data) // 2])
    runs = Runs([tmp_path])
    (run,) = runs.look()
    for n in range(200):
        with open(log, "ab") as out:
            out.write(data[len(data) // 2 + 100 * n :][:100])
        try:
            parsed, _ = runs.current(run)
            break
        except Reading:
            time.sleep(0.05)
    else:
        raise AssertionError("it is never ready")
    assert parsed.meta["files"][0][1] < log.stat().st_size and parsed.lines(1, 1)
    assert runs.current(run)[0] is parsed  # whoever else waited for it gets the same
    log.write_bytes(b"no log")
    runs.read_now.clear()
    with pytest.raises(LogError):
        opened_run(runs, run)
    log.write_bytes(data)  # the good log is not told to be the bad one
    assert runs.list()[0]["error"] is None


def opened_run(runs, run):
    for _ in range(200):
        try:
            return runs.current(run)
        except Reading:
            time.sleep(0.05)
    raise AssertionError("it is never ready")


def test_a_known_run_does_not_wait_for_a_search(folder, monkeypatch):
    runs = Runs([folder])
    run = next(iter(runs.look()))
    runs.looked = 0
    monkeypatch.setattr("taskvine_report.server.runs.find_logs", lambda *_: pytest.fail("it searched"))
    runs.find(run)


def test_no_thread_left(folder, tmp_path, monkeypatch):
    """Bug 16.  When the user may start no more threads, a run was answered with an error of the server."""
    shutil.copytree(folder / "run" / "vine-logs", tmp_path / "vine-logs")

    def full(self):
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(threading.Thread, "start", full)
    client = create_app([tmp_path]).test_client()
    (entry,) = client.get("/api/v2/runs").json["runs"]
    answer = client.get(f"/api/v2/runs/{entry['id']}")
    assert answer.status_code == 200 and answer.json["run"]["lines"] > 0
    assert client.get(f"/api/v2/runs/{entry['id']}/metrics/load").status_code == 200
    assert not (store.results_folder(tmp_path) / "failed.json").exists()


# ---------------------------------------------------------------------------------------------------------- answers


def test_metrics_are_the_metrics(client, run):
    """What the server says is what the metric says, for the whole run, a window and a filter."""
    address, version, facts = run
    length = facts["run"]["duration_s"][0]
    category = facts["tasks"]["category"][0]
    for name, m in METRICS.items():
        cases = [(None, {}), ((length / 4, length / 2), {})] + (
            [(None, {"category": [category]})] if "category" in m.filters else []
        )
        for window, where in cases:
            query = {
                "v": version,
                **({"from": window[0], "to": window[1]} if window else {}),
                **({"where": json.dumps(where)} if where else {}),
            }
            answer = client.get(f"{address}/metrics/{name}", query_string=query)
            assert answer.status_code == 200, (name, answer.json)
            assert answer.json == json.loads(json.dumps(compute(facts, name, window, where).to_dict())), name
    assert client.get(f"{address}/metrics/attempts_ended?by=result").json["params"] == {"by": "result"}
    assert set(client.get("/api/v2/metrics").json) == set(METRICS)


def test_wrong_questions(client, run):
    address = run[0]
    for query, status in {
        "/metrics/nothing": 404,
        "/tables/nothing": 404,
        "/metrics/load?colour=red": 400,
        "/metrics/load?from=5&to=1": 400,
        "/metrics/load?from=nan": 400,
        "/metrics/load?from=x": 400,
        "/metrics/load?where=1": 400,
        "/metrics/load?where=%7B%22colour%22%3A%5B1%5D%7D": 400,
        "/tables/tasks?sort=colour": 400,
        "/metrics/attempts_ended?by=colour": 400,
    }.items():
        answer = client.get(address + query)
        assert (
            answer.status_code == status
            and answer.json["error"]["message"]
            and answer.headers["Cache-Control"] == "no-store"
        ), query
    assert client.get("/api/v2/runs/nothing").status_code == 404 and client.get("/api/v1/runs-list").status_code == 404


def test_the_list_has_a_picture_of_each_run(client, run):
    """The states of the cores in percent of the most connected cores, so no step is higher than the picture."""
    about = next(r for r in client.get("/api/v2/runs").json["runs"] if r["state"] == "ready")
    picture = about["picture"]
    assert "success" in picture and len({len(steps) for steps in picture.values()}) == 1
    assert 50 < max(map(sum, zip(*picture.values()))) < 101


def test_the_size_of_a_log_has_its_rotated_part(tmp_path):
    (tmp_path / "debug").write_bytes(b"x" * 10)
    assert size_of(str(tmp_path)) == size_of(str(tmp_path / "debug")) == 10
    (tmp_path / "debug.old").write_bytes(b"x" * 500)
    assert size_of(str(tmp_path)) == 510 and size_of(str(tmp_path / "nothing")) is None


def test_lines(client, run):
    address, version, facts = run
    answer = client.get(f"{address}/lines?first=3&last=6&v={version}").json
    log = (LOGS / RUN / "vine-logs" / "debug").read_text().splitlines()
    assert answer["lines"] == log[2:6] and answer["last_line"] == len(log)
    assert len(client.get(f"{address}/lines?first=1&last=100000").json["lines"]) <= 500


def test_insights(client, run):
    answer = client.get(f"{run[0]}/insights").json
    assert [i["title"] for i in answer["insights"]] == run[2]["insights"]["title"].to_list()
    assert answer["outlook"]["headline"] == run[2]["outlook"]["headline"][0]


# ------------------------------------------------------------------------------------------------------------- lists


def test_lists(client, run):
    address, version, facts = run
    for table in tables.LISTS:
        answer = client.get(f"{address}/tables/{table}?v={version}&size=1000").json
        assert answer["total"] == answer["matched"] == len(facts[table]) and answer["rows"] == min(
            1000, len(facts[table])
        ), table
        assert [c["name"] for c in answer["columns"]] == list(answer["data"]), table
    hosts = client.get(f"{address}/tables/attempts?size=1000").json["data"]
    places = dict(facts["sessions"].select("session", "host").iter_rows())
    assert hosts["host"] == [places.get(s) for s in hosts["session"]]


def test_how_long_an_attempt_took_is_a_column(client, run):
    address, _, facts = run
    known = facts["attempts"].select("attempt", took=pl.col("end") - pl.col("dispatched"))
    right = dict(known.iter_rows())
    ask = lambda sort: client.get(f"{address}/tables/attempts", query_string={"sort": sort, "size": 1000}).json["data"]
    for sort in ("took", "-took"):
        data = ask(sort)
        assert data["took"] == pytest.approx([right[a] for a in data["attempt"]])
        there = [v for v in data["took"] if v is not None]
        assert there == sorted(there, reverse=sort == "-took")


def test_a_run_says_how_much_of_everything_it_has(client, run):
    address, _, facts = run
    tables_of = {"workers": "workers", "transfers": "transfers", "copies": "replicas"}
    counts = client.get(address).json["counts"]
    assert {name: counts[name] for name in tables_of} == {name: len(facts[table]) for name, table in tables_of.items()}
    for table in ("tasks", "attempts"):
        assert counts[table] == (facts[table]["kind"] == "workflow").sum()


def test_search_sort_and_pages(client, run):
    address, _, facts = run
    ask = lambda **query: client.get(f"{address}/tables/attempts", query_string=query).json
    task = facts["attempts"]["task"][0]
    mine = facts["attempts"].filter(pl.col("task") == task)
    for text in (f"{task}", f"#{task}", f" {task:,} "):
        assert ask(search=text)["matched"] == len(mine), text
    for order in ("dispatched", "-dispatched"):
        whole = ask(sort=order, size=1000)["data"]["dispatched"]
        known = [t for t in whole if t is not None]
        assert known == sorted(known, reverse=order.startswith("-")) and whole[: len(known)] == known
        assert ask(sort=order, size=3, start=2)["data"]["dispatched"] == whole[2:5]
    failed = facts["attempts"].filter(pl.col("result") == "failed")
    assert ask(where=json.dumps({"result": ["failed"]}))["matched"] == len(failed)
    given_back = facts["attempts"].filter(pl.col("reason") == "forsaken")
    assert ask(search="forsaken by the worker")["matched"] >= len(given_back)  # the words that the list shows
    assert ask(search="no such text")["matched"] == 0 and ask(search=".*")["matched"] == 0


def test_a_number_in_the_search_says_what_it_means(client, run):
    """Digits of the name of a machine found the worker with this number, and nothing said so."""
    address, _, facts = run
    ask = lambda table, search: client.get(f"{address}/tables/{table}", query_string={"search": search}).json
    worker = facts["workers"]["worker"][0]
    found = ask("workers", f"{worker}")
    assert found["data"]["worker"] == [worker]
    assert {name: found["search"][name] for name in ("by", "kind", "number")} == {
        "by": "number",
        "kind": "worker",
        "number": worker,
    }
    assert ask("workers", "no such thing")["search"] is None


def test_the_words_of_the_pages_find_their_rows(client, run):
    address, _, facts = run
    ask = lambda table, search: (
        client.get(f"{address}/tables/{table}", query_string={"search": search, "size": 1000}).json
    )
    file = facts["transfers"]["file"].drop_nulls()[0]
    task = facts["task_files"].filter(pl.col("file") == file)["task"][0]
    mine = facts["attempts"].filter(pl.col("task") == task)["attempt"].to_list()
    for text in (f"task {task}", f"Task {task}", f"Task No. {task}", f"task #{task}"):
        assert ask("attempts", text)["data"]["attempt"] == mine, text
    files = facts["task_files"].filter(pl.col("task") == task)["file"].unique()
    moved = facts["transfers"].filter(pl.col("file").is_in(files.implode()) | (pl.col("task") == task))
    found = ask("transfers", f"task {task}")
    assert found["data"]["transfer"] == moved["transfer"].to_list() and found["search"]["kind"] == "task"
    assert ask("files", f"file {file}")["data"]["file"] == [file]
    assert task in ask("tasks", f"file {file}")["data"]["task"]
    worker = facts["sessions"]["worker"][0]
    sessions = facts["sessions"].filter(pl.col("worker") == worker)["session"].to_list()
    sent = facts["attempts"].filter(pl.col("session").is_in(sessions))
    assert ask("attempts", f"worker {worker}")["matched"] == len(sent)
    assert set(ask("tasks", f"worker {worker}")["data"]["task"]) == set(sent["task"])
    assert ask("sessions", f"{worker}")["data"]["session"] == sessions


def test_names_that_are_nearly_right_and_addresses(monkeypatch):
    monkeypatch.setattr(tables, "about_workers", lambda _: pl.DataFrame({"connected_s": [0.0] * 4}))
    names = ["gpu-a40-006.example.test", "gpu-a40-016.example.test", "node128.example.test", "node001.example.test"]
    facts = type("Facts", (dict,), {})(
        workers=pl.DataFrame({"worker": [3, 4, 128, 3504], "host": names}),
        sessions=pl.DataFrame(
            {"session": range(4), "worker": [3, 4, 128, 3504], "address": [f"10.0.0.{k}:5{k}" for k in (93, 7, 8, 9)]}
        ),
    )
    ask = lambda search: tables.page(facts, "workers", search=search)
    machines = lambda search: ask(search)["data"]["host"]
    for near in ("gpu-a40-06", "gpu a40 006", "*a40-006*", "A40 GPU 006"):
        found = ask(near)
        assert names[0] in found["data"]["host"] and len(found["data"]["host"]) <= 2, near
        assert found["search"]["by"] == "parts", near
    assert machines("gpu-a40-006") == [names[0]] and ask("gpu-a40-006")["search"]["by"] == "text"
    assert machines("10.0.0.93") == [names[0]] and machines("10.0.0.9") == [names[0], names[3]]
    assert machines("006") == [names[0]] and machines("3 504") == machines("3,504") == [names[3]]
    found = ask("128")
    assert found["data"]["worker"] == [128] and found["search"]["in_text"] == 1
    assert machines("nothing here") == []


def test_lengths_are_sorted_and_limited(client, run):
    """The times of attempts and tasks could not be sorted, so nobody found the longest one."""
    address, _, facts = run
    ask = lambda table, **query: client.get(f"{address}/tables/{table}", query_string={"size": 1000, **query}).json
    ran = {row["attempt"]: row["ran_s"] for row in facts["attempts"].iter_rows(named=True)}
    found = ask("attempts", sort="-ran_s")["data"]
    assert found["ran_s"] == [ran[a] for a in found["attempt"]]
    known = [v for v in found["ran_s"] if v is not None]
    assert known and known == sorted(known, reverse=True) and found["ran_s"][: len(known)] == known
    longest = {}
    for row in facts["attempts"].iter_rows(named=True):
        if ran[row["attempt"]] is not None:
            longest[row["task"]] = max(longest.get(row["task"], 0), ran[row["attempt"]])
    found = ask("tasks", sort="-longest_s")["data"]
    assert found["longest_s"] == [longest.get(task) for task in found["task"]] and found["longest_s"][0] == known[0]
    middle = known[len(known) // 2]
    for given, fits in (
        ({"from": middle, "to": known[0]}, lambda v: middle <= v < known[0]),
        ({"from": None, "to": middle}, lambda v: v < middle),
        ({"from": middle, "to": None}, lambda v: v >= middle),
    ):
        where = json.dumps({"ran_s": given, "result": ["success", "failed", "cancelled", "unfinished"]})
        assert ask("attempts", where=where)["matched"] == len([v for v in known if fits(v)]), given
    assert client.get(f"{address}/tables/attempts", query_string={"where": '{"ran_s": {"more": 1}}'}).status_code == 400
    assert client.get(f"{address}/metrics/load", query_string={"where": '{"category": {"from": 1}}'}).status_code == 400


def test_recovery_tasks_are_counted_beside_the_rows(client, run):
    address, _, facts = run
    for table in ("tasks", "attempts", "waits"):
        found = client.get(f"{address}/tables/{table}").json
        assert found["recovery"] == len(facts[table].filter(pl.col("kind") == "recovery")), table
    assert client.get(f"{address}/tables/files").json["recovery"] is None


def test_a_window_counts_what_ended_in_it():
    """A chart counts what ended in the window, and the link beside the number has to open the same rows."""
    for path in SMALL:
        facts = type("Facts", (dict,), {})(read_facts(there(path))[0])
        length, attempts = facts["run"]["duration_s"][0], facts["attempts"].filter(pl.col("end").is_not_null())
        half = length / 2
        first, second = (
            tables.page(facts, "attempts", window, ended=True)["matched"] for window in ((0, half), (half, length))
        )
        assert (
            first == len(attempts.filter(pl.col("end") < half))
            and first + second == len(attempts) == tables.page(facts, "attempts", ended=True)["matched"]
        )
        inside = attempts.filter(
            (pl.col("dispatched") <= length) & ((pl.col("end") > half) | (pl.col("dispatched") >= half))
        )
        assert tables.page(facts, "attempts", (half, length))["matched"] == len(inside) + len(facts["attempts"]) - len(
            attempts
        )


def test_a_page_of_300000_rows():
    """Bug 17.  A page, a sort and a search took 5 seconds each, because the whole table was read again."""
    n = 300_000
    order = pl.Series(range(n)).shuffle(1)
    facts = type("Facts", (dict,), {})(
        attempts=pl.DataFrame(
            {
                "attempt": range(n),
                "task": order,
                "session": [k % 500 for k in range(n)],
                "dispatched": order / 7,
                "end": order / 7 + 3,
                "exec_start": order / 7 + 1,
                "exec_end": order / 7 + 2,
                "ran_s": [1.0] * n,
                "finished": order / 7 + 2,
                "result": ["success"] * n,
                "kind": ["workflow"] * n,
                "category": [f"group {k % 40}" for k in range(n)],
            }
        ),
        sessions=pl.DataFrame({"session": range(500), "worker": range(500), "host": [f"host{k}" for k in range(500)]}),
        run=pl.DataFrame({"duration_s": [n / 7 + 3]}),
    )
    tables.page(facts, "attempts")
    for ask in (
        {"start": 250_000},
        {"sort": "-dispatched"},
        {"sort": "host", "start": 100_000},
        {"search": "group 7"},
        {"search": "299,999"},
        {"search": "group-7"},
        {"sort": "-ran_s"},
        {"window": (100, 200)},
    ):
        begin = time.perf_counter()
        found = tables.page(facts, "attempts", **ask)
        assert time.perf_counter() - begin < 0.3 and found["rows"], ask


# ------------------------------------------------------------------------------------------------ safety and serving


def test_words_of_the_log_are_no_code(client, run):
    """Bug 13.  Names from the log ran as code in the page."""
    page = client.get("/")
    policy = dict(part.strip().split(" ", 1) for part in page.headers["Content-Security-Policy"].split(";"))
    assert (
        policy["script-src"] == policy["style-src"] == policy["connect-src"] == "'self'"
        and policy["default-src"] == "'none'"
    )
    text = page.get_data(as_text=True)
    assert not re.search(r"<script(?![^>]* src=)", text) and not re.search(r"\son\w+=|\sstyle=", text)
    for address in ("/", "/api/v2/runs", run[0], "/nothing"):
        answer = client.get(address)
        assert answer.headers["X-Content-Type-Options"] == "nosniff" and (
            address == "/" or answer.mimetype == "application/json"
        )
    # In the page, words can only become text
    for path in WEB.rglob("*.js"):
        if path.parent.name != "vendor":
            assert not re.search(
                r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\.html\(|\beval\(|new Function|https?://(?!www\.w3\.org)",
                path.read_text(),
            ), path


def test_files_of_the_page(client):
    version, found = client.application.config["WEB"].look()
    assert {p.relative_to(WEB).as_posix() for p in WEB.rglob("*.js")} | {
        "css/page.css",
        "style.css",
        "style.json",
    } <= set(found)
    for name, (content, _) in found.items():
        answer = client.get(f"/web/{version}/{name}")
        packed = client.get(f"/web/{version}/{name}", headers={"Accept-Encoding": "gzip"})
        assert answer.data == content == gzip.decompress(packed.data) and packed.headers["Content-Encoding"] == "gzip"
        assert answer.status_code == 200 and "immutable" in answer.headers["Cache-Control"], name
        assert client.get(f"/web/old/{name}").headers["Cache-Control"] == "no-store"
    for name in ("../store.py", "..%2fstore.py", "nothing.js", "/etc/passwd"):
        assert client.get(f"/web/{version}/{name}").status_code in (308, 404), name


def test_the_name_of_a_run_as_the_address(client):
    """A browser goes to the run.  Programs that look for a file, and parts of the page, get an error."""
    browser, other = {"Accept": "text/html,*/*;q=0.8"}, {"Accept": "*/*"}
    for name, place in (("stopped", "/?run=stopped"), ("sub/inner", "/?run=sub%2Finner")):
        answer = client.get(f"/{name}", headers=browser)
        assert (answer.status_code, answer.headers["Location"]) == (302, place)
    for name, how in (("robots.txt", other), ("web", browser), ("web/old/x.js", browser), ("api/v2/nothing", browser)):
        assert client.get(f"/{name}", headers=how).status_code == 404, name


def test_nothing_old_and_no_program(tmp_path):
    """Bug 14.  The server started graphviz without a limit of time.  It has no reason to start any program or to load
    the old modules.
    Only figures.py starts one, itself, with a limit of time that tests/test_export.py looks at.
    """
    code = (
        "import sys, taskvine_report.server, taskvine_report.cli\n"
        "print([m for m in sys.modules if m.startswith('taskvine_report.vine_') or m in ('graphviz', "
        "'matplotlib', 'cloudpickle')])"
    )
    out = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": os.pathsep.join([str(ROOT), os.environ.get("PYTHONPATH", "")])},
    )
    assert out.stdout.strip() == "[]", out.stderr
    for path in (ROOT / "taskvine_report" / "server").glob("*.py"):
        text = path.read_text()
        if path.name == "figures.py":
            assert (
                re.findall(r"subprocess\.(?:run|call|check|Popen|getoutput).*?\]", re.sub(r"\(\s+", "(", text))
                == ['subprocess.Popen([sys.executable, "-m", "taskvine_report.figures", str(end)]']
                and "shell" not in text
            )
            text = text.replace("subprocess", "").replace('"taskvine_report.figures"', "")
        if path.name == "ahead.py":  # this program itself, with the paths as arguments of their own
            assert (
                re.findall(r"subprocess\.(?:run|call|check|Popen|getoutput).*?\]", re.sub(r"\(\s+", "(", text))
                == ['subprocess.Popen([sys.executable, "-c", READ, *mine]']
                and "shell" not in text
            )
            text = text.replace("subprocess", "").replace("from taskvine_report.cli import parse", "")
        assert not re.search(r"subprocess|os\.system|popen\(|api/v1|vine_report\.", text), path


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "::1"])
def test_only_names_of_this_machine(folder, host):
    """A page of a stranger can point its own name to this machine and would then read the logs in the browser of the
    user.
    """
    client = create_app([folder], host).test_client()
    for name in ("localhost", "localhost:9122", "127.0.0.1", "127.0.0.1:18080", "[::1]", "[::1]:9122", "LOCALHOST:1"):
        assert client.get("/api/v2/runs", headers={"Host": name}).status_code == 200, name
    for name in (
        "evil.example",
        "evil.example:9122",
        "localhost.evil.example",
        "evil.example:127.0.0.1",
        "127.0.0.1.evil.example:9122",
        "localhost@evil.example",
        "10.0.0.1",
        "",
        "::1",
    ):
        for address in ("/", "/api/v2/runs", "/api/v2/metrics", "/nothing", "/web/any/main.js"):
            answer = client.get(address, headers={"Host": name})
            assert (
                answer.status_code == 403
                and "localhost" in answer.json["error"]["message"]
                and answer.headers["Cache-Control"] == "no-store"
            ), (name, address)


def test_any_name_when_the_user_opens_the_server(folder):
    """With another --host the user wants others to come, and they use the name of the machine."""
    for host in ("0.0.0.0", "10.1.2.3", "cluster.example", "::"):
        client = create_app([folder], host).test_client()
        for name in ("cluster.example:9122", "10.1.2.3", "localhost"):
            assert client.get("/api/v2/runs", headers={"Host": name}).status_code == 200, (host, name)


@pytest.fixture
def served(folder):
    pytest.importorskip("waitress")
    process = subprocess.Popen(
        [*REPORT, str(folder), "--port", str(free())], stdout=subprocess.PIPE, text=True, cwd=ROOT
    )
    yield process, re.search(r"http://localhost:(\d+)", process.stdout.readline())[1]
    process.terminate()
    process.wait(10)


def free():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_connections_that_say_nothing(served):
    """Bug 12.  Eight open connections without a request stopped the server for everybody."""
    process, port = served
    silent = [socket.create_connection(("127.0.0.1", int(port))) for _ in range(200)]
    for s in silent[:100]:
        s.sendall(b"GET / HTTP/1.1\r\nHost: x\r\n")  # half a request
    begin = time.perf_counter()
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/v2/runs", timeout=5) as answer:
        assert answer.status == 200 and json.load(answer)["runs"]
    assert time.perf_counter() - begin < 2
    for s in silent:
        s.close()
    with pytest.raises(urllib.error.HTTPError, match="403"):
        urllib.request.urlopen(
            urllib.request.Request(f"http://127.0.0.1:{port}/api/v2/runs", headers={"Host": "evil.example"}), timeout=5
        )
    # Only this machine can ask
    listening = (
        {
            line.split()[1]
            for line in pathlib.Path("/proc/net/tcp").read_text().splitlines()[1:]
            if line.split()[3] == "0A"
        }
        if os.path.exists("/proc/net/tcp")
        else set()
    )
    assert not listening or f"0100007F:{int(port):04X}" in listening and f"00000000:{int(port):04X}" not in listening


def test_a_port_that_is_taken(served, folder):
    again = subprocess.run(
        [*REPORT, str(folder), "--port", served[1]], capture_output=True, text=True, cwd=ROOT, timeout=60
    )
    assert again.returncode == 1 and "cannot be used" in again.stderr and "Traceback" not in again.stderr


def test_no_log(tmp_path):
    out = subprocess.run([*REPORT, str(tmp_path)], capture_output=True, text=True, cwd=ROOT, timeout=60)
    assert out.returncode == 1 and "is empty.  A log is a file called debug" in out.stderr


def test_the_bytes_of_the_timeline(client, run):
    """The same bytes with and without packing, kept by the browser for a version, and an old version is refused."""
    address, version, facts = run
    plain = client.get(f"{address}/timeline")
    packed = client.get(f"{address}/timeline?v={version}", headers={"Accept-Encoding": "gzip"})
    assert plain.data == timeline(facts) == gzip.decompress(packed.data)
    assert (
        plain.mimetype == "application/octet-stream"
        and packed.headers["Content-Encoding"] == "gzip"
        and packed.headers["Vary"] == "Accept-Encoding"
    )
    assert "immutable" in packed.headers["Cache-Control"] and plain.headers["Cache-Control"] == "no-store"
    assert client.get(f"{address}/timeline?v=old").status_code == 409
    assert client.get("/api/v2/runs/nothing/timeline").status_code == 404


def test_the_slow_parts_are_made_ahead(folder, monkeypatch):
    """Some seconds after a run was opened its tables hold what the lower charts need, also when many runs are opened at
    once.
    """
    monkeypatch.setattr("taskvine_report.server.runs.PAUSE", 0.05)
    app = create_app([folder])
    client, open_ = app.test_client(), app.config["RUNS"].open
    for name in ("run", "run.2"):
        opened(client, runs(client)[name]["id"])
    until = time.monotonic() + 20
    ready = lambda: sum(any("dependencies" in key for key, _ in p.runs[0].cache) for p in open_.values())
    while ready() < 2 and time.monotonic() < until:
        time.sleep(0.05)
    assert ready() == 2


def test_a_large_run_has_its_first_answers_in_a_file(tmp_path, monkeypatch):
    """The page gets the same text from the file as from the metric, and a small run has no such file."""
    folder = tmp_path / "runs"
    shutil.copytree(LOGS / RUN / "vine-logs", folder / "run" / "vine-logs")
    monkeypatch.setattr("taskvine_report.server.runs.PAUSE", 60)
    small = store.open_log(folder / "run")
    assert not list(small.folder.glob("*/*.gz")) and small.runs[0].answers == {}
    monkeypatch.setattr(first_answers, "MANY", 0)
    large = store.open_log(folder / "run", again=True)
    assert [len(facts.answers) for facts in large.runs] == [len(first_answers.QUESTIONS)] * len(large.runs)
    for facts in large.runs:
        for question in first_answers.QUESTIONS:
            assert facts.answers[question.key] == as_json(
                compute(store.Tables(facts.folder), question.metric, None, question.where, **question.params).to_dict()
            ), question
        assert (
            gzip.decompress((facts.folder / store.BARS).read_bytes())
            == timeline(store.Tables(facts.folder))
            == gzip.decompress(facts.packed_timeline())
        )
    client = create_app([folder]).test_client()
    run = runs(client)["run"]["id"]
    opened(client, run)
    asked = []
    monkeypatch.setattr(
        "taskvine_report.server.app.compute",
        lambda facts, name, *more, **params: asked.append(name) or compute(facts, name, *more, **params),
    )
    get = lambda rest: client.get(f"/api/v2/runs/{run}/metrics/{rest}").json
    first = get("attempts_ended?by=result&where=%7B%22kind%22%3A%5B%22workflow%22%5D%7D")
    assert (
        first["metric"] == "attempts_ended"
        and first["where"] == {"kind": ["workflow"]}
        and get("machine_map")["params"]["order"] == "first"
        and not asked
    )
    assert (
        get("attempts_ended?by=result")["where"] == {}
        and get("disk_use?from=1")["window"][0] == 1
        and get("machine_map?order=name")["params"]["order"] == "name"
        and asked == ["attempts_ended", "disk_use", "machine_map"]
    )


def test_names_of_other_tables_count_and_filter_like_columns_of_the_list(folder):
    """A list never has the names for all of its rows, and still says what a list with all of them would say."""
    facts = store.open_log(folder / "run").runs[0]
    for table, names in tables.NAMES.items():
        every = tables.with_names(facts, table, facts[table]).with_row_index("row_")
        same = {c: every[c][0] for c in every.columns if len(every) > 1 and every[c].n_unique() == 1}
        assert tables.constant_columns(facts, table) == same, table
        for column in names:
            plain = every[column].value_counts().sort("count", column, descending=[True, False], nulls_last=True)
            found = tables.values(facts, table, column)
            assert [found["values"], found["rows"]] == [plain[column].to_list(), plain["count"].to_list()], column
            for given in ([v] for v in found["values"]):
                fits = every.filter(pl.col(column).eq_missing(pl.lit(given[0])))["row_"].to_list()
                assert tables.chosen(facts, table, None, {column: given}, "").to_list() == fits, (column, given)


def test_the_transfers_of_a_machine_are_the_ones_it_sends_or_receives(folder):
    """A list follows the filter of the page as the charts do, so a number there and its list agree."""
    facts = store.open_log(folder / "run").runs[0]
    every = tables.with_names(facts, "transfers", facts["transfers"]).with_row_index("row_")
    for name in ("host", "worker"):
        for one in facts["sessions"][name].unique().to_list():
            mine = every.filter((pl.col(f"source_{name}") == one) | (pl.col(f"dest_{name}") == one))["row_"].to_list()
            assert mine and tables.chosen(facts, "transfers", None, {name: [one]}, "").to_list() == mine, one
            routes = compute(facts, "routes", where={name: [str(one)]}).tables["main"]
            ended = tables.chosen(facts, "transfers", None, {name: [one]}, "", ended=True)
            assert routes["transfers"].sum() == len(ended), one


def test_lists_find_and_sort_like_a_plain_look_at_every_row(folder):
    """The quick ways through names of other tables and through columns with few texts give the rows that a look at
    every text gives.
    """
    facts = store.open_log(folder / "run").runs[0]
    places = dict(facts["sessions"].group_by("worker").agg("address").iter_rows())
    for table in tables.LISTS:

        def said(column, value, table=table):
            kind = tables.OTHER_WORDS.get((table, column)) or tables.WORDS.get(column)
            return tables.LABELS[kind].get(value or "null", [value])[0] if kind else value

        frame = tables.with_names(facts, table, facts[table]).with_row_index("row_")
        words = [c for c, kind in frame.schema.items() if kind == pl.String]
        looks = {
            "zzz",
            "\u00e9",
            *(
                text[at]
                for c in words
                for text in frame[c].drop_nulls().unique().sort().head(4)
                for at in (slice(None), slice(4), slice(2, 9))
            ),
        }
        for look in sorted(t for t in looks if t.strip() and not re.fullmatch(r"\s*#?\d[\d,]*\s*", t)):
            plain = [
                row["row_"]
                for row in frame.iter_rows(named=True)
                if any(
                    look.strip().lower() in text.lower()
                    for c in words
                    for text in (row[c] or "", said(c, row[c]) or "")
                )
                or (table == "workers" and any(look.strip().lower() in a for a in places.get(row["worker"], [])))
            ]
            found = tables.chosen(facts, table, None, None, f'"{look}"')
            assert found.to_list() == plain, (table, look)
        for column in words:
            for sort in (column, f"-{column}"):
                order = tables.ordered(facts, table, None, None, "", sort).to_list()
                known, unknown = (
                    [row for row in frame.iter_rows(named=True) if row[column] is not None],
                    [row for row in frame.iter_rows(named=True) if row[column] is None],
                )
                assert order == [
                    row["row_"]
                    for row in [*sorted(known, key=lambda row: row[column], reverse=sort != column), *unknown]
                ], (table, sort)
