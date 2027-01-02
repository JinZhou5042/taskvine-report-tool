"""vine_report --export and the figures that the server gives to a page."""

import os
import pathlib
import re
import shutil
import signal
import subprocess
import sys
import threading
import time

import polars as pl
import pytest

from taskvine_report import cli, export, figures, store
from taskvine_report.figures.charts import FIGURES
from taskvine_report.server import create_app
from taskvine_report.server import figures as drawing
from tests.logs import INVENTED, copied

pytest.importorskip("matplotlib")
ROOT = pathlib.Path(__file__).resolve().parents[1]
LOGS, RUN = INVENTED, "killed-worker"  # it is long enough for a window and has an attempt that failed


@pytest.fixture
def run(tmp_path):
    shutil.copytree(LOGS / RUN / "vine-logs", tmp_path / "run" / "vine-logs")
    return tmp_path / "run"


def exported(call):
    """The command with the paths before the options."""
    logs = [] if call[0].startswith("-") else ["--debug-logs"]
    return cli.report(["--export", *logs, *call])


def files(folder):
    return {p.relative_to(folder).as_posix(): p.stat().st_mtime_ns for p in folder.rglob("*") if p.is_file()}


# ------------------------------------------------------------------------------------------------------ the command


def test_all_figures(run, capsys):
    assert exported([str(run)]) == 0
    said = capsys.readouterr()
    made = {p.stem for p in (run / "figures").iterdir()}
    every = {f"{name}-{export.as_one_word(choice)}" if choice else name for name, choice in figures.names()}
    named = {
        line.split(".")[0].strip().replace(":", "-")
        for line in said.out.partition("nothing to show\n")[2].partition("  Not")[0].splitlines()
    }
    every.remove("manager-time")  # there is no performance log
    assert made | named == every and not made & named and "timeline" in made
    assert all((run / "figures" / f"{name}.pdf").read_bytes().startswith(b"%PDF") for name in made)
    assert not said.err


def test_logs_and_parsed_logs_stay_as_they_are(run):
    assert exported([str(run), "-f", "progress"]) == 0  # this parses the log
    before = files(run / "vine-logs"), files(run / store.FOLDER)
    assert exported([str(run), "--csv", "--format", "png", "--tables", "all"]) == 0
    assert (files(run / "vine-logs"), files(run / store.FOLDER)) == before


@pytest.mark.parametrize("place", ["vine-logs", "vine-logs/new/deeper", store.FOLDER, f"{store.FOLDER}/x", "link"])
def test_nothing_is_written_beside_the_log(run, place, capsys):
    (run / "link").symlink_to(run / "vine-logs")
    before = files(run)
    assert exported([str(run), "-f", "progress", "--out", str(run / place)]) == 2
    assert "nothing is written there" in capsys.readouterr().err and files(run) == before


def test_a_link_in_the_place_of_the_figures(run, capsys):
    (run / "figures").symlink_to(run / "vine-logs")
    before = files(run / "vine-logs")
    assert exported([str(run), "-f", "progress"]) == 1
    assert "nothing is written there" in capsys.readouterr().err and files(run / "vine-logs") == before
    # A file that is a link is replaced, and what it leads to stays as it is
    (run / "figures").unlink()
    (run / "figures").mkdir()
    (run / "figures" / "progress.pdf").symlink_to(run / "vine-logs" / "debug")
    assert exported([str(run), "-f", "progress"]) == 0
    assert files(run / "vine-logs") == before and not (run / "figures" / "progress.pdf").is_symlink()


def test_a_search_does_not_go_into_parsed_logs(tmp_path, capsys):
    """Copies of logs below .vine-report were found and got figures of their own."""
    for name in ("a/run", "b/run"):
        shutil.copytree(LOGS / RUN / "vine-logs", tmp_path / "runs" / name / "vine-logs")
    shutil.copytree(LOGS / RUN / "vine-logs", tmp_path / "runs" / "a" / "run" / store.FOLDER / "old" / "vine-logs")
    assert exported([str(tmp_path / "runs"), "-f", "progress", "--out", str(tmp_path / "out")]) == 0
    assert set(files(tmp_path / "out")) == {"a/run/progress.pdf", "b/run/progress.pdf"}
    before = files(tmp_path / "runs" / "a" / "run" / store.FOLDER / "old")
    assert exported([str(tmp_path / "runs" / "a" / "run" / store.FOLDER / "old"), "-f", "progress"]) == 2
    assert (
        store.FOLDER in capsys.readouterr().err
        and files(tmp_path / "runs" / "a" / "run" / store.FOLDER / "old") == before
    )


def test_one_figure_that_breaks(run, monkeypatch, capsys):
    """The others are made, the message says which one and why, and the exit code says that something is missing."""
    make = figures.make

    def broken(facts, name, *args, **more):
        if name == "waits":
            raise RuntimeError("the ink is empty")
        return make(facts, name, *args, **more)

    monkeypatch.setattr(figures, "make", broken)
    assert exported([str(run)]) == 1
    said = capsys.readouterr()
    assert said.err.strip() == "waits did not work.  RuntimeError, the ink is empty"
    assert (
        not (run / "figures" / "waits.pdf").exists()
        and (run / "figures" / "times-execution.pdf").exists()
        and (run / "figures" / "timeline.pdf").exists()
    )


def test_the_real_exit_code(run):
    call = lambda *more: subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; from taskvine_report.cli import report; sys.exit(report())",
            "--debug-logs",
            str(run),
            "--export",
            *more,
        ],
        capture_output=True,
        text=True,
        cwd=ROOT,
    )
    assert call("-f", "progress").returncode == 0
    (run / "figures" / "progress.pdf").unlink()
    (run / "figures" / "progress.pdf").mkdir()
    failed = call("-f", "progress,tries")
    assert (
        failed.returncode == 1 and "progress did not work" in failed.stderr and (run / "figures" / "tries.pdf").exists()
    )
    assert [p.name for p in (run / "figures").iterdir() if p.name.startswith(".")] == []


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="needs a folder that cannot be written")
def test_a_folder_that_cannot_be_written(run, capsys):
    assert exported([str(run), "-f", "progress"]) == 0
    shutil.rmtree(run / "figures")
    run.chmod(0o500)
    try:
        assert exported([str(run), "-f", "progress"]) == 1
        assert "--out" in capsys.readouterr().err
    finally:
        run.chmod(0o700)


def test_a_log_that_cannot_be_read(tmp_path, capsys):
    shutil.copytree(LOGS / RUN / "vine-logs", tmp_path / "good" / "vine-logs")
    (tmp_path / "bad" / "vine-logs").mkdir(parents=True)
    (tmp_path / "bad" / "vine-logs" / "debug").write_text("no log\n")
    assert exported([str(tmp_path), "-f", "progress"]) == 1
    assert (
        "bad" in capsys.readouterr().err
        and (tmp_path / "good" / "figures" / "progress.pdf").exists()
        and not (tmp_path / "bad" / "figures").exists()
    )
    assert exported([str(tmp_path / "nowhere")]) == 1


@pytest.mark.parametrize(
    "wrong, words",
    [
        (["-f", "timelin"], "Did you mean timeline"),
        (["-f", "times:wait"], "Did you mean times:waiting\n"),
        (["-f", "host-use:lost:nam"], "Did you mean host-use:lost:name\n"),
        (["-f", "progress:compact"], "no figure progress:compact"),
        (["-f", ","], "no name"),
        (["-t", "gif"], "pdf, svg or png"),
        (["-w", "three"], "one, two"),
        (["-w", "nan"], "one, two"),
        (["-w", "0.1"], "one, two"),
        (["--from", "later"], "no time"),
        (["--from", "1h", "--to", "30min"], "not after"),
        (["--where", "category"], "no ="),
        (["--where", "categori=x"], "Did you mean category"),
        (["--hide", "core.idle"], "Did you mean cores"),
        (["--tables", "task"], "Did you mean tasks"),
        (["--dpi", "5"], "50"),
    ],
)
def test_wrong_calls(run, capsys, wrong, words):
    assert exported([str(run), *wrong]) == 2
    assert words in capsys.readouterr().err and not (run / "figures").exists() and not (run / store.FOLDER).exists()


def test_a_window_and_a_filter(run, capsys):
    facts = store.open_log(run).runs[0]
    length = facts["run"]["duration_s"][0]
    call = [
        "-f",
        "timeline,attempts-ended",
        "--csv",
        "-t",
        "svg",
        "-w",
        "two",
        "--from",
        "0",
        "--to",
        str(length * 0.9),
        "--where",
        "result=failed",
        "--hide",
        "cores.idle",
    ]
    assert exported([str(run), *call]) == 0
    made = {
        path.name.partition("-0-to-")[0].removesuffix("-wide") + path.suffix: path
        for path in (run / "figures").iterdir()
    }
    assert all(
        path.stem.endswith("s-result-failed" + "-without-cores.idle" * (name == "timeline.svg"))
        for name, path in made.items()
    )
    expected, _ = figures.data(facts, "attempts-ended", (0, length * 0.9), {"result": ["failed"]})
    assert pl.read_csv(made["attempts-ended.csv"]).drop("of_run", "of_range", "of_filter").shape == expected.shape
    svg, _ = figures.make(
        facts,
        "timeline",
        "svg",
        figures.PAGE,
        (0, length * 0.9),
        {"result": ["failed"]},
        hide=["cores.idle"],
        run="run",
    )
    assert made["timeline.svg"].name.startswith("timeline-wide-")
    assert made["timeline.svg"].read_bytes() == svg and b'width="504pt"' in svg
    assert (
        exported([str(run), "-f", "progress", "--where", "category=nothing"]) == 1
        and "no category nothing" in capsys.readouterr().err
    )
    assert (
        exported([str(run), "-f", "progress", "--from", str(length + 5)]) == 1
        and "Nothing is in this time range" in capsys.readouterr().err
    )


def test_times():
    for text, value in {
        "90": 90,
        "90s": 90,
        "1h30min": 5400,
        "1h30m": 5400,
        "1h30": 5400,
        "2m5": 125,
        "2 h 5 min": 7500,
        "250ms": 0.25,
        "1.5h": 5400,
        "0": 0,
        "1d": 86400,
    }.items():
        assert export.seconds(text, "--from") == pytest.approx(value)
    for text in ("", "h", "1x", "-5", "5 5s", "1e3"):
        with pytest.raises(export.WrongCall):
            export.seconds(text, "--from")


def test_whole_lists(run):
    assert exported([str(run), "--tables", "all"]) == 0
    facts, found = store.open_log(run).runs[0], {p.stem: p for p in (run / "figures").iterdir()}
    assert {"tasks", "attempts", "sessions", "transfers"} <= set(found) and all(
        p.suffix == ".csv" for p in found.values()
    )
    for name in ("tasks", "attempts", "sessions"):
        rows = pl.read_csv(found[name], infer_schema_length=None)
        assert len(rows) == len(facts[name])
    assert pl.read_csv(found["attempts"], infer_schema_length=None)["end"].to_list() == pytest.approx(
        facts["attempts"]["end"].to_list(), abs=1e-6
    )


def test_two_managers_in_one_log(tmp_path):
    copied(INVENTED / "two-managers", tmp_path / "two")
    assert exported([str(tmp_path / "two"), "-f", "run-overview"]) == 0
    assert set(files(tmp_path / "two" / "figures")) == {"run-1/run-overview.pdf", "run-2/run-overview.pdf"}


def test_the_list(capsys):
    assert exported(["--list"]) == 0
    said = capsys.readouterr().out
    assert all(f"{figure.id} " in said and figure.title in said for figure in FIGURES.values())
    # What the old command drew has a figure
    for old in (
        "Task Execution Timeline",
        "Task Concurrency",
        "Task Response Time",
        "Task Execution Time",
        "Task Retrieval Time",
        "Worker Concurrency",
        "Worker Cache Occupancy",
        "Incoming Transfers",
        "Outgoing Transfers",
        "Executing Tasks by Worker",
        "Worker Lifetime",
        "File Sizes",
        "Peak Replicas",
        "File Retention Time",
        "Cumulative Data",
        "Cumulative Data Created",
    ):
        assert old in said


SCRIPT = [sys.executable, "-c", "import sys; from taskvine_report.cli import report; sys.exit(report())"]


def start(*call, **more):
    return subprocess.Popen(
        [*SCRIPT, *map(str, call)], cwd=ROOT, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **more
    )


@pytest.mark.parametrize(
    "call", [["--export", "-f", "progress,tries,idle-cores"], ["--summary"], ["--export", "--list"]]
)
def test_a_closed_pipe_ends_only_the_words(run, call):
    store.open_log(run)
    process = start("--debug-logs", run, *call)
    process.stdout.close()
    assert process.stderr.read() == "" and process.wait(60) == 0
    process.stderr.close()
    if "-f" in call:
        assert {p.stem for p in (run / "figures").iterdir()} == {"progress", "tries", "idle-cores"}


SLOW = """
import sys, time
from taskvine_report import cli, figures, parse
def slow(*_, **__):
    print("begun", flush=True)
    time.sleep(60)
{} = slow
sys.exit(cli.report())
"""


@pytest.mark.parametrize(
    "call, slow",
    [
        (["--parse"], "parse.about"),
        (["--summary"], "parse.about"),
        (["--summary"], "cli.summary"),
        (["--export"], "figures.make"),
    ],
)
def test_ctrl_c_leaves_nothing_behind(run, call, slow):
    if slow != "parse.about":
        store.open_log(run)
    before = files(run)
    process = subprocess.Popen(
        [sys.executable, "-c", SLOW.format(slow), "--debug-logs", str(run), *call],
        cwd=ROOT,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        preexec_fn=lambda: signal.signal(signal.SIGINT, signal.default_int_handler),
    )
    while "begun" not in process.stdout.readline():
        assert process.poll() is None
    process.send_signal(signal.SIGINT)
    _, err = process.communicate(timeout=30)
    assert (process.returncode, err) == (130, "Stopped\n")
    assert files(run) == before and not (run / "figures").exists()
    assert (run / store.FOLDER).exists() == (slow != "parse.about")


def test_a_line_has_one_name_for_all_figures(run, capsys):
    """The word of the legend is enough, and the names of the row and of the figure may stand before it."""
    facts = store.open_log(run).runs[0]
    for name in ("idle", "cores.idle", "run-overview.cores.idle", "Idle"):
        assert exported([str(run), "-f", "run-overview", "-t", "svg", "--hide", name]) == 0
        assert "Notes" not in capsys.readouterr().out
        hidden, _ = figures.make(facts, "run-overview", "svg", hide=["cores.idle"], run="run")
        assert (run / "figures" / "run-overview-without-cores.idle.svg").read_bytes() == hidden
    exported(
        [
            str(run),
            "-f",
            "run-overview",
            "-t",
            "svg",
            "--hide",
            "dispatched or waiting retrieval",
            "--hide",
            "idle,lost",
        ]
    )
    assert "None of these" not in capsys.readouterr().out.partition("--hide lost")[0]  # a comma in the word of a line
    assert exported([str(run), "-f", "run-overview,tries,timeline", "--hide", "cores.idle"]) == 0
    said = capsys.readouterr().out
    assert "--hide cores.idle.  These figures have it, run-overview and timeline" in said
    made = set((run / "figures").iterdir())
    assert exported([str(run), "-f", "run-overview", "-t", "png", "--hide", "cores.idl"]) == 1
    assert "None of these figures has a line cores.idl.  Did you mean cores.idle" in capsys.readouterr().err
    assert set((run / "figures").iterdir()) == made


def test_lines_with_a_comma_in_their_name_stand_between_commas():
    words = {export.spoken(one) for one in ("sent or finished, waiting", "idle", "waiting")}
    for text in ("sent or finished, waiting,idle", "sent-or-finished,-waiting,idle"):
        assert [export.spoken(one) for one in export.lines_named(text, words)] == ["sent-or-finished,waiting", "idle"]
    assert export.lines_named("idle,waiting", words) == ["idle", "waiting"]


def test_the_words_of_the_page_are_understood(run, capsys):
    assert (
        exported([str(run), "-f", "progress", "--where", "reason=worker disconnected", "-t", "svg", "-t", "png"]) == 0
    )
    made = {path.name for path in (run / "figures").iterdir()}
    assert exported([str(run), "-f", "progress", "--where", "reason=worker lost", "-t", "svg,png"]) == 0
    assert {path.name for path in (run / "figures").iterdir()} == made and len(made) == 2
    assert exported([str(run), "--tables", "connections,messages"]) == 0
    assert {"sessions.csv", "notices.csv"} <= {path.name for path in (run / "figures").iterdir()}
    capsys.readouterr()
    assert exported([str(run), "-f", "Task Execution Timeline"]) == 2
    assert "Did you mean timeline" in capsys.readouterr().err


def test_a_narrow_figure_says_that_words_are_cut(run, capsys):
    assert exported([str(run), "-f", "idle-cores", "-w", "2"]) == 0
    assert "words do not fit into 2 inches.  One column has 3.33, and two have 7" in capsys.readouterr().out
    assert exported([str(run), "-f", "idle-cores"]) == 0 and "do not fit" not in capsys.readouterr().out


def test_a_list_has_one_name_and_never_that_of_a_figure(run):
    from taskvine_report.lists import LISTS

    alone, together = run / "alone", run / "together"
    exported([str(run), "--tables", "all", "--out", str(alone)])
    exported([str(run), "--csv", "--out", str(together)])
    figures_ = files(together)
    exported([str(run), "--csv", "--tables", "all", "--out", str(together)])
    assert len(files(alone)) == len(LISTS) and not set(files(alone)) & set(figures_)
    assert set(files(together)) == set(files(alone)) | set(figures_)


@pytest.mark.parametrize("window", [None, (0.2, 0.8)])
def test_an_exported_list_has_the_rows_of_the_page(run, window):
    """The export left out a filter by machine for transfers, and took other edges of a time range."""
    from taskvine_report import lists

    facts = store.open_log(run).runs[0]
    length = facts["run"]["duration_s"][0]
    window = window and tuple(round(part * length, 2) for part in window)
    for name in lists.LISTS:
        known = lists.filters_of(facts, name)
        for host in facts["sessions"]["host"].unique():
            where = {"host": [host]} if "host" in known else {}
            frame, notes, _ = export.rows(figures.Part(facts, "", window, {"host": [host]}), name)
            page = lists.page(facts, name, window, where)
            assert len(frame) == page["matched"] and bool(notes) == (not where or bool(window and name == "task_files"))
            assert frame.columns == [column["name"] for column in page["columns"]]
    assert "host" in lists.filters_of(facts, "transfers")


def test_paths_are_checked_before_the_work(run, capsys):
    for wrong, code, words in (
        ("idle-cores", 2, "-f idle-cores"),
        ("times:waiting", 2, "-f times:waiting"),
        ("nowhere", 1, "nothing at"),
    ):
        assert exported([str(run), wrong]) == code
        assert words in capsys.readouterr().err and not (run / "figures").exists()


def test_why_a_figure_is_not_drawn(run, capsys, monkeypatch):
    """A name that was given and makes nothing is a failure, and a figure that is one of all is none."""

    def make(facts_, name, *args, real=figures.make, **more):
        if name == "dependencies":
            raise figures.NoRoom("It is too wide")
        if name in ("tries", "times"):
            raise figures.NothingToDraw("There is none")
        return real(facts_, name, *args, **more)

    monkeypatch.setattr(figures, "make", make)
    assert exported([str(run)]) == 0
    said = capsys.readouterr()
    nothing, _, no_room = said.out.partition("no room for it\n")
    assert "dependencies.  It is too wide" in no_room and "tries.  There is none" in nothing and not said.err
    for names in ("progress,tries", "times,progress", "dependencies"):
        assert exported([str(run), "-f", names]) == 1
        assert "was not drawn" in capsys.readouterr().err


def test_one_choice_is_enough_for_a_name_without_one(run, capsys, monkeypatch):
    def make(facts, name, kind, width, window, where, choice, **more):
        if choice != "waiting":
            raise figures.NothingToDraw("There is none")
        return b"x", []

    monkeypatch.setattr(figures, "make", make)
    assert exported([str(run), "-f", "times"]) == 0 and "times:execution.  There is none" in capsys.readouterr().out
    assert exported([str(run), "-f", "times:execution,times:waiting"]) == 1


def test_words_about_nothing_name_a_range_only_when_there_is_one(run):
    facts = store.open_log(run).runs[0]
    empty = {"category": ["nothing has this name"]}
    for window, where, words in ((None, empty, "this run with this filter"), ((0, 0.01), None, "in this time range")):
        with pytest.raises(figures.NothingToDraw, match=words):
            figures.make(facts, "tries", "png", window=window, where=where)


def test_the_name_of_a_file_says_its_part(run):
    for more in ([], ["--from", "1"], ["--to", "9"], ["--where", "result=failed"], ["--where", "result=success"]):
        assert exported([str(run), "-f", "timeline,waits", "--csv", *more]) == 0
    names = {p.stem for p in (run / "figures").iterdir()}
    assert len([n for n in names if n.startswith("timeline")]) == 5
    # No metric of this one has the filter, so the file is the one of everything
    assert len([n for n in names if n.startswith("waits")]) == 3
    facts = store.open_log(run).runs[0]
    suffix = lambda value: figures.file_suffix(figures.Part(facts, "", None, {"category": [value]}))
    assert suffix("hist") == "-category-hist" and suffix("a/b") != suffix("a:b")
    assert re.fullmatch(r"[A-Za-z0-9_.-]{1,50}", suffix("../运行 " * 50))
    table = pl.read_csv(run / "figures" / "timeline-result-failed.csv")
    assert table.select("of_run", "of_range", "of_filter").unique().rows() == [
        ("run", "the whole run", "result=failed")
    ]


def test_the_timeline_says_what_reaches_out_of_the_range(run):
    facts = store.open_log(run).runs[0]
    whole, _ = figures.data(facts, "timeline")
    a, b = (facts["run"]["duration_s"][0] * part for part in (0.4, 0.6))
    part, _ = figures.data(facts, "timeline", (a, b))
    times = ["session", "attempt", "state", "start_s", "end_s"]
    assert len(part.join(whole, times, "anti", nulls_equal=True)) == 0  # the same times as in the whole run
    for start, end, out in part.select("start_s", "end_s", "reaches_out").iter_rows():
        words = [word for word, is_out in (("before", start < a), ("after", end > b)) if is_out]
        assert out == (" and ".join(words) or None)
    assert part["reaches_out"].drop_nulls().len() and whole["reaches_out"].null_count() == len(whole)
    assert {"failed"} <= set(whole["state"]) and "worker disconnected" in set(whole["reason"])


def test_the_name_of_the_run_stands_in_the_picture_when_asked(run, client):
    assert exported([str(run), "-f", "progress", "-t", "svg"]) == 0
    path = run / "figures" / "progress.svg"
    shown = lambda data: b">Run run, the whole run" in re.sub(rb"(?s)<metadata>.*</metadata>", b"", data)
    assert not shown(path.read_bytes()) and not shown(bring(client, "progress?format=svg").data)
    assert exported([str(run), "-f", "progress", "-t", "svg", "--title"]) == 0
    assert shown(path.read_bytes())
    assert bring(client, "progress?format=svg&title=1").data == path.read_bytes()


# ------------------------------------------------------------------------------------------------------- the server


@pytest.fixture
def client(run):
    client = create_app([run]).test_client()
    client.run = client.get("/api/v2/runs").json["runs"][0]["id"]
    while client.get(f"/api/v2/runs/{client.run}").status_code == 202:
        time.sleep(0.05)
    yield client
    client.application.config["DRAWER"].stop()


def bring(client, address):
    for _ in range(600):
        answer = client.get(f"/api/v2/runs/{client.run}/figures/{address}")
        if answer.status_code != 202:
            return answer
        assert answer.json["state"] == "drawing"
        time.sleep(0.1)
    raise AssertionError("the figure was not made")


def test_the_page_gets_the_figure_of_the_command(client, run):
    """The same window, filter and lines give the same file from both."""
    facts = store.open_log(run).runs[0]
    part = facts["run"]["duration_s"][0] * 0.9
    query = f"from=0&to={part}&where=%7B%22result%22%3A%5B%22failed%22%5D%7D&width=two&hide=cores.idle"
    options = [
        "--from",
        "0",
        "--to",
        repr(part),
        "--where",
        "result=failed",
        "--hide",
        "cores.idle",
        "-w",
        "two",
        "--csv",
        "-t",
        "pdf,svg,png",
        "-f",
        "timeline",
    ]
    assert exported([str(run), *options]) == 0
    for kind, mime in (("pdf", "application/pdf"), ("svg", "image/svg+xml"), ("png", "image/png"), ("csv", "text/csv")):
        answer = bring(client, f"timeline?format={kind}&{query}")
        assert answer.status_code == 200 and answer.mimetype == mime
        (made,) = (run / "figures").glob(f"*.{kind}")
        assert answer.headers["Content-Disposition"] == f'attachment; filename="{client.run}-{made.name}"'
        assert (
            made.stem.startswith("timeline-0-to-" if kind == "csv" else "timeline-wide-0-to-")
            and answer.data == made.read_bytes()
        )
    assert "One row is" in bring(client, f"timeline?{query}").headers["X-Notes"]
    assert set(client.get("/api/v2/figures").json) == set(FIGURES)


def test_questions_that_cannot_be_drawn(client):
    for address, status in (
        ("nope", 404),
        ("timeline?format=gif", 400),
        ("timeline?width=9", 400),
        ("times?choice=x", 400),
        ("timeline?from=x", 400),
        ("progress?from=5&to=5", 422),
        ("progress?where=[]", 400),
    ):
        answer = bring(client, address)
        assert answer.status_code == status and answer.json["error"]["message"], address
    assert (
        client.get(f"/api/v2/runs/{client.run}/figures/progress", headers={"Sec-Fetch-Site": "cross-site"}).status_code
        == 403
    )


def test_a_slow_figure_is_stopped_and_nobody_waits_for_it(client, monkeypatch):
    slow = [sys.executable, "-c", "import time; time.sleep(60)"]
    start = subprocess.Popen
    monkeypatch.setattr(drawing, "SECONDS", 3)
    monkeypatch.setattr(drawing.subprocess, "Popen", lambda command, **more: start(slow, **more))
    address, begin = f"/api/v2/runs/{client.run}/figures/", time.monotonic()
    assert client.get(address + "timeline").status_code == 202
    # The pages get their answers, a second figure waits for its turn, and there is one process
    assert client.get(f"/api/v2/runs/{client.run}/metrics/core_states").status_code == 200
    assert client.get(address + "progress").status_code == 202 and time.monotonic() - begin < 2
    drawer = client.application.config["DRAWER"]
    assert len(drawer.waiting) == 2 and [t.name for t in threading.enumerate()].count("figures") == 1
    process = None
    while not process:
        process = drawer.process
    monkeypatch.setattr(drawing.subprocess, "Popen", start)
    answer = bring(client, "timeline")
    assert (
        answer.status_code == 504
        and "vine_report --export" in answer.json["error"]["message"]
        and process.poll() is not None
    )
    monkeypatch.setattr(drawing, "SECONDS", 60)
    assert bring(client, "progress").status_code in (200, 504) and bring(client, "timeline").status_code == 200


def test_the_end_of_the_server_ends_the_drawing(monkeypatch, capfd):
    """Both threads read from the process at the end, which printed an error, and the next figure in the queue began."""
    started, start = [], subprocess.Popen
    monkeypatch.setattr(
        drawing.subprocess,
        "Popen",
        lambda command, **more: (
            started.append(start([sys.executable, "-c", "import time; time.sleep(60)"], **more)) or started[-1]
        ),
    )
    for wait in (0, 0.001, 0.01, 0.05, 0.2) * 3:
        drawer, begun = drawing.Drawer(), len(started)
        for name in ("progress", "timeline"):
            drawer.ask({"name": name})
        thread = drawer.thread
        while len(started) == begun:
            time.sleep(0.001)
        time.sleep(wait)
        drawer.stop()
        thread.join(10)
        assert not thread.is_alive() and started[-1].returncode is not None and len(started) == begun + 1
    assert "Error" not in capfd.readouterr().err


def test_no_drawing_is_left_after_a_kill(run, tmp_path):
    """A server that is killed cannot stop its process, so the process has to see it."""
    mark, slow, code = (
        tmp_path / "mark",
        tmp_path / "python",
        """
import os, pathlib, sys, time
from taskvine_report import store
from taskvine_report.figures import __main__ as drawing
sys.argv = [sys.argv[0], sys.argv[-1]]
store.Tables = lambda *_: (pathlib.Path(MARK).write_text(str(os.getpid())), time.sleep(50))
drawing.main()
""",
    )
    slow.write_text(f'#!/bin/sh\nexec {sys.executable} {tmp_path / "slow.py"} "$@"\n')
    slow.chmod(0o755)
    (tmp_path / "slow.py").write_text(code.replace("MARK", repr(str(mark))))
    server = subprocess.Popen(
        [
            sys.executable,
            "-c",
            f"""
import sys, time
from taskvine_report.server import figures
sys.executable = {str(slow)!r}
asked = dict(facts={str(run)!r}, performance=None, name="progress", kind="pdf", width=3)
asked |= dict(window=None, where=None, choice=None, hide=[])
figures.Drawer().ask(dict(asked, seconds=50))
time.sleep(50)
""",
        ],
        env={**os.environ, "PYTHONPATH": str(ROOT)},
    )
    try:
        end = time.monotonic() + 40
        while not (mark.exists() and mark.read_text()):
            assert time.monotonic() < end and server.poll() is None
            time.sleep(0.02)
        process = int(mark.read_text())
        os.kill(process, 0)  # it is there
    finally:
        server.kill()
        server.wait()
    end = time.monotonic() + 10
    while pathlib.Path(f"/proc/{process}/cmdline").exists() and pathlib.Path(f"/proc/{process}/cmdline").read_bytes():
        assert time.monotonic() < end, "the process still draws"
        time.sleep(0.02)


def test_a_process_that_breaks_or_cannot_start(client, monkeypatch, capfd):
    start = subprocess.Popen
    monkeypatch.setattr(
        drawing.subprocess,
        "Popen",
        lambda command, **more: start([sys.executable, "-c", "raise SystemError('no ink')"], **more),
    )
    assert bring(client, "timeline").status_code == 500 and "no ink" in capfd.readouterr().err

    def full(*_, **__):
        raise BlockingIOError(11, "Resource temporarily unavailable")

    monkeypatch.setattr(drawing.subprocess, "Popen", full)
    assert bring(client, "timeline").status_code == 503
    monkeypatch.setattr(
        drawing.threading.Thread, "start", lambda self: (_ for _ in ()).throw(RuntimeError("can't start new thread"))
    )
    assert bring(client, "progress").status_code == 503
    monkeypatch.undo()
    assert bring(client, "timeline").status_code == 200


def test_many_figures_at_once(client, monkeypatch):
    drawer = client.application.config["DRAWER"]
    monkeypatch.setattr(drawer, "draw", lambda key: time.sleep(0.5) or (b"x", []))
    answers = [client.get(f"/api/v2/runs/{client.run}/figures/progress?from={n}&to=100").status_code for n in range(12)]
    assert answers.count(202) == drawing.MOST_WAITING and answers.count(503) == 12 - drawing.MOST_WAITING


def test_a_figure_says_which_run_it_shows(run):
    """In the information of the file, so that it is known where a figure of a paper came from."""
    length = store.open_log(run).runs[0]["run"]["duration_s"][0]
    for part, said in (
        ([], "run, the whole run"),
        (["--from", "0.5", "--to", str(length * 0.9)], "run, from 500 ms to "),
    ):
        out = run / f"of {said[-4:]}"
        assert exported([str(run), "-f", "progress", "-t", "pdf,png,svg", "--out", str(out), *part]) == 0
        for kind, mark in (("pdf", b"/Subject"), ("png", b"Description"), ("svg", b"dc:description")):
            (path,) = out.glob(f"progress*.{kind}")
            data = path.read_bytes()
            assert mark in data and said.encode() in data, kind
