"""Where the results of a parse are kept, and the two commands."""

import json
import os
import pathlib
import shutil
import subprocess
import sys
import types

import pytest

from taskvine_report import cli, grammar, parse, store
from taskvine_report.facts import read_facts
from taskvine_report.facts.schema import BESIDE, TABLES
from taskvine_report.insights import derive
from taskvine_report.metrics import METRICS, compute
from taskvine_report.store import LogError, find_logs, open_log
from taskvine_report.summary import summary
from tests.logs import INVENTED, PUBLIC, SMALL, copied

RUN = PUBLIC / "fork-lose-worker"


@pytest.fixture
def run(tmp_path):
    shutil.copytree(RUN / "vine-logs", tmp_path / "run" / "vine-logs")
    return tmp_path / "run"


def state(folder):
    return {
        str(p.relative_to(folder)): (p.stat().st_mtime_ns, p.stat().st_ino, p.read_bytes() if p.is_file() else None)
        for p in [folder, *sorted(folder.rglob("*"))]
    }


def keys(run):
    return sorted(p.name for p in (run / ".vine-report").iterdir())


def test_what_is_stored_is_what_was_parsed(run):
    parsed = open_log(run)
    (fresh,) = [derive(f) for f in read_facts(run)]
    assert set(fresh) == {*TABLES, *BESIDE}
    for name in TABLES:
        assert parsed.runs[0][name].equals(fresh[name]) and parsed.runs[0][name].schema == fresh[name].schema, name
    with pytest.raises(KeyError):
        parsed.runs[0]["no_such_table"]
    assert parsed.meta["runs"][0]["headline"] == fresh["outlook"]["headline"][0]


def test_the_logs_are_never_written_to(run, capsys):
    """Parsing, reading, every metric and the summary leave vine-logs alone, also when nobody may write there."""
    before = state(run / "vine-logs")
    os.chmod(run / "vine-logs", 0o555)
    try:
        assert (
            cli.parse([str(run)]) == 0
            and cli.parse([str(run)], again=True) == 0
            and cli.report(["--debug-logs", str(run), "--summary"]) == 0
        )
        facts = open_log(run / "vine-logs" / "debug").runs[0]
        for name in METRICS:
            compute(facts, name)
        open_log(run).lines(1, 5)
    finally:
        os.chmod(run / "vine-logs", 0o755)
    after = state(run / "vine-logs")
    assert after == before
    assert sorted(p.name for p in run.iterdir()) == [".vine-report", "vine-logs"]


def test_a_log_is_parsed_once(run, monkeypatch):
    first = open_log(run)
    monkeypatch.setattr(parse, "scan", lambda *_, **__: pytest.fail("it was parsed again"))
    for path in (run, run / "vine-logs", run / "vine-logs" / "debug"):
        assert open_log(path).folder == first.folder
    # A run with another name, a copy with new times, and a tables file read only when it is asked for
    moved = run.rename(run.parent / "other")
    assert open_log(moved).folder.name == first.folder.name
    copy = run.parent / "copy"
    shutil.copytree(moved, copy, copy_function=shutil.copyfile)
    assert open_log(copy).folder.name == first.folder.name
    assert list(open_log(copy).runs[0]) == []


def test_a_new_log_or_parser_replaces_the_result(run, monkeypatch):
    old = open_log(run).folder.name
    with open(run / "vine-logs" / "debug", "a") as log:
        log.write("2026/12/29 19:09:59.00 vine_manager[1601600]vine: workers connections -- known: 0, connecting: 0\n")
    new = open_log(run).folder.name
    assert new != old and sorted(keys(run)) == sorted([old, new])  # somebody can still read the old one
    marked = run / ".vine-report" / old / store.REPLACED
    os.utime(marked, (1, 1))
    open_log(run, again=True)
    assert keys(run) == [new]
    monkeypatch.setattr(store, "parser_version", lambda: "newparser")
    assert open_log(run).folder.name.endswith("-newparser")


def test_a_change_in_c_makes_another_parser(monkeypatch):
    version = store.parser_version.__wrapped__
    before = version()
    monkeypatch.setattr(store, "native", types.SimpleNamespace(source_hash="another one"))
    changed = version()
    monkeypatch.setattr(store, "native", None)
    assert len({before, changed, version()}) == 3


def test_an_unfinished_parse_is_no_result(run, monkeypatch):
    real = parse.about
    monkeypatch.setattr(parse, "about", lambda facts: (_ for _ in ()).throw(KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        open_log(run)
    assert not (run / ".vine-report").exists()
    # What a killed process leaves is not taken for a result
    monkeypatch.setattr(parse, "about", real)
    shutil.copytree(open_log(run).folder, run / ".vine-report" / "new-1234")
    shutil.rmtree(open_log(run).folder)
    assert not open_log(run).folder.name.startswith("new-")


AT_ONCE = """
import sys
from taskvine_report.facts.schema import TABLES
from taskvine_report.store import open_log
for n in range(8):
    while True:
        facts = open_log(sys.argv[1], again=n % 2 == 0).runs[0]
        try:
            sizes = [len(facts[t]) for t in TABLES]
            break
        except FileNotFoundError:       # the other process has replaced the folder, so it is opened again
            pass
    assert sizes == [int(x) for x in sys.argv[2].split(",")], sizes
"""


def test_two_processes_at_once(run):
    """Both parse the same log again and again, and each one always gets whole tables."""
    facts = open_log(run).runs[0]
    sizes = ",".join(str(len(facts[t])) for t in TABLES)
    env = {**os.environ, "PYTHONPATH": str(pathlib.Path(cli.__file__).parents[1])}
    both = [
        subprocess.Popen([sys.executable, "-c", AT_ONCE, str(run), sizes], env=env, stderr=subprocess.PIPE, text=True)
        for _ in range(2)
    ]
    errors = [p.communicate(timeout=120)[1] for p in both]
    assert [p.returncode for p in both] == [0, 0], errors
    assert len(keys(run)) == 1


def test_failures_are_kept_and_explained(run, monkeypatch, capsys):
    (run / "vine-logs" / "debug").write_text("this is something else\n" * 5)
    for _ in range(2):
        with pytest.raises(LogError, match="no line of a TaskVine manager"):
            open_log(run)
        monkeypatch.setattr(parse, "scan", lambda *_, **__: pytest.fail("a log that cannot be parsed was tried again"))
    assert "no line of a TaskVine manager" in json.loads((run / ".vine-report" / "failed.json").read_text())["error"]
    monkeypatch.undo()
    # An error of the parser is an answer and no crash, and it goes away with the next parse that works
    shutil.copy(RUN / "vine-logs" / "debug", run / "vine-logs" / "debug")
    monkeypatch.setattr(parse, "derive", lambda *_: 1 / 0)
    with pytest.raises(LogError, match="The parser broke with ZeroDivisionError"):
        open_log(run)
    monkeypatch.undo()
    assert cli.parse([str(run)]) == 1 and cli.parse([str(run)], again=True) == 0
    assert "failed.json" not in keys(run)


def test_missing_logs_and_folders(run, tmp_path):
    with pytest.raises(LogError, match="There is no debug log at"):
        open_log(tmp_path)
    if os.geteuid():  # root may write everywhere
        os.chmod(run, 0o555)
        try:
            with pytest.raises(LogError, match="The results cannot be written to"):
                open_log(run)
        finally:
            os.chmod(run, 0o755)
    # The result stays of use when the log is gone, only its lines cannot be shown
    parsed = open_log(run)
    text = (run / "vine-logs" / "debug").read_text().splitlines()
    assert parsed.lines(3, 7) == text[2:7] and parsed.lines(len(text) - 1, len(text) + 50) == text[-2:]
    with open(run / "vine-logs" / "debug", "a") as log:
        log.write("x\n")
    assert parsed.lines(1, 2) == text[:2]  # a log that has grown still has them
    (run / "vine-logs" / "debug").write_text("\n".join(text[1:]))
    with pytest.raises(LogError, match="another one"):
        parsed.lines(1, 2)
    (run / "vine-logs" / "debug").unlink()
    gone = open_log(run)
    assert len(gone.runs[0]["tasks"]) and gone.folder == parsed.folder
    for which in (gone, parsed):
        with pytest.raises(LogError, match="not there any more"):
            which.lines(1, 2)


def test_lines_through_a_rotated_log(tmp_path):
    copied(INVENTED / "rotated", tmp_path)
    text = [
        line for name in ("debug.old", "debug") for line in (tmp_path / "vine-logs" / name).read_text().splitlines()
    ]
    assert open_log(tmp_path).lines(1, len(text)) == text


def test_why_there_is_no_log(run, tmp_path, capsys):
    log = (run / "vine-logs" / "debug").read_bytes()
    place = tmp_path / "places"
    for name, content in {
        "other/notes.txt": b"hello",
        "renamed/manager.log": log,
        "empty/vine-logs/debug": b"",
        "closed/debug": log,
        "below/shut/debug": log,
        "no-log/debug": b"something else\n",
    }.items():
        (place / name).parent.mkdir(parents=True)
        (place / name).write_bytes(content)
    (place / "nothing").mkdir()
    (place / "link").symlink_to(place / "gone")
    expected = {
        "gone": "There is nothing at",
        "link": "a link to nothing",
        "nothing": "is empty.  A log is a file called debug, mostly in a folder vine-logs",
        "other": "There is no debug log in",
        "renamed": f"{place}/renamed/manager.log looks like a log with another name",
        "empty": f"The debug log {place}/empty/vine-logs/debug is empty",
        "no-log": "no line of a TaskVine manager",
    }
    if os.geteuid():
        expected |= {"closed": "cannot be read, Permission denied", "below": "below/shut could not be searched"}
        (place / "closed").chmod(0), (place / "below" / "shut").chmod(0)
    try:
        for name, words in expected.items():
            for way in ([], ["--summary"], ["--parse"], ["--export"]):
                assert cli.report(["--debug-logs", str(place / name), *way]) == 1
                assert words in capsys.readouterr().err, (name, way)
    finally:
        (place / "closed").chmod(0o700), (place / "below" / "shut").chmod(0o700)


def test_a_log_without_the_folder_vine_logs(run, tmp_path, monkeypatch):
    """It was left out without a word, and other programs write files called debug too."""
    log = (run / "vine-logs" / "debug").read_bytes()
    place = tmp_path / "runs"
    for name in ("a/debug", "b/vine-logs/debug", "b/deeper/debug"):
        (place / name).parent.mkdir(parents=True, exist_ok=True)
        (place / name).write_bytes(log)
    for name in ("b/debug", "c/debug", "debug"):
        (place / name).parent.mkdir(exist_ok=True)
        (place / name).write_text("the log of something else\n")
    (place / "d" / "debug").mkdir(parents=True)
    assert sorted(find_logs(place)) == [str(place / name) for name in ("a", "b", "b/deeper")]
    assert open_log(place / "b").files == [str(place / "b" / "vine-logs" / "debug")]
    monkeypatch.chdir(place / "b")
    assert find_logs("vine-logs") == ["vine-logs"] and find_logs(".") == ["."]
    monkeypatch.setattr(store, "PATIENCE", -1)
    told = []
    find_logs(place, slow=lambda: told.append("slow"))
    assert told == ["slow"]


def test_commands(run, tmp_path, capsys):
    copied(INVENTED / "two-managers", tmp_path / "deep" / "er" / "two")
    (tmp_path / "broken" / "vine-logs").mkdir(parents=True)
    (tmp_path / "broken" / "vine-logs" / "debug").write_text("no log\n")
    assert [pathlib.Path(p).name for p in find_logs(tmp_path)] == ["broken", "two", "run"]
    assert cli.parse([str(tmp_path)]) == 1
    out, err = capsys.readouterr()
    assert "All 7 tasks succeeded" in out and "no line of a TaskVine manager" in err and "Traceback" not in err
    assert cli.parse([str(run)]) == 0 and cli.report(["--debug-logs", str(tmp_path / "nothing"), "--parse"]) == 1
    assert cli.report(["--debug-logs", str(tmp_path / "broken"), "--summary"]) == 1
    capsys.readouterr()
    assert cli.report(["--debug-logs", str(tmp_path / "deep" / "er" / "two"), "--summary"]) == 0
    out = capsys.readouterr().out
    assert "run 1 of 2" in out and "run 2 of 2" in out and "CORE TIME" in out


@pytest.mark.parametrize("log", SMALL, ids=lambda p: p.name)
def test_a_summary_of_every_log(log, tmp_path, capsys):
    copied(log, tmp_path)
    assert cli.report(["--debug-logs", str(tmp_path), "--summary"]) == 0
    text = capsys.readouterr().out
    assert "None" not in text and "nan" not in text.split() and all(len(line) <= 200 for line in text.splitlines())


def test_the_summary_is_the_same_every_time():
    """In this run one task worked and one did not, and three steps are equally long."""
    said = {"\n".join(summary(derive(read_facts(PUBLIC / "fork-max-retries")[0]), "run")) for _ in range(12)}
    assert len(said) == 1 and "1 failed, 1 succeeded" in said.pop()


def test_nothing_but_debug_is_opened(run):
    """The whole command, watched by the interpreter, opens no other log."""
    code = """
import sys
opened = []
sys.addaudithook(lambda event, args: opened.append(str(args[0])) if event == "open" else None)
from taskvine_report import cli
assert cli.parse([sys.argv[1]]) == 0 and cli.report(["--debug-logs", sys.argv[1], "--summary"]) == 0
print("OPENED", sorted({p.rsplit("/", 1)[1] for p in opened if "/vine-logs/" in p}))
"""
    done = subprocess.run(
        [sys.executable, "-c", code, str(run)],
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": str(pathlib.Path(cli.__file__).parents[1])},
    )
    # The C scanner opens the log on its own, so only the hash shows up here
    assert done.returncode == 0 and done.stdout.splitlines()[-1] == "OPENED ['debug']", done.stderr[-500:]


def test_only_parse(run, tmp_path, monkeypatch, capsys):
    """vine_report --parse reads all logs that it gets, skips what has a result, and opens no pages."""
    other = tmp_path / "other"
    shutil.copytree(RUN / "vine-logs", other / "vine-logs")
    monkeypatch.setattr(cli, "show_pages", lambda *_: pytest.fail("the pages were opened"))
    assert cli.report(["--parse", "--debug-logs", str(run), str(other)]) == 0
    assert keys(run) and keys(other) and capsys.readouterr().out.count(" task") >= 2
    monkeypatch.setattr(parse, "scan", lambda *_, **__: pytest.fail("a log with a result was parsed again"))
    assert cli.report(["--debug-logs", str(run), str(other), "--parse"]) == 0
    monkeypatch.undo()
    assert cli.report(["--debug-logs", str(run), "--parse", "--again"]) == 0
    assert cli.report(["--parse", "--debug-logs", str(tmp_path / "nothing")]) == 1
    a = str(run)
    for wrong in (
        [a, "--again"],
        [a, "--parse", "--summary"],
        [a, "--export", "--parse"],
        [a, "--csv"],
        [a, "--width", "one"],
        [a, "--summary", "--port", "9122"],
        [a, "--export", "--port", "9000"],
        [a, "--port", "99999"],
        [a, "--port", "0"],
        [a, "--port", "-1"],
        [a, "--sum"],
    ):
        with pytest.raises(SystemExit) as end:
            cli.report(["--debug-logs", *wrong])
        assert end.value.code == 2, wrong


def test_many_paths(run, tmp_path, capsys):
    """Any number of paths stand behind --debug-logs, which can be there twice, and a folder is all of its runs."""
    other = tmp_path / "other"
    shutil.copytree(RUN / "vine-logs", other / "vine-logs")
    a, b = str(run), str(other)
    assert (
        cli.report(["--debug-logs", a, "--parse", "--debug-logs", b]) == 0
        and capsys.readouterr().out.count(" in ") >= 2
    )
    for call in ([a, b, "--summary"], [a, "--summary", "--debug-logs", b], [str(tmp_path), "--summary"]):
        assert cli.report(["--debug-logs", *call]) == 0
        said = capsys.readouterr().out
        assert a in said and b in said
    # A path that is not there ends the call before the work, and one without a log is named and the others are done
    (tmp_path / "empty").mkdir()
    assert cli.report(["--debug-logs", a, str(tmp_path / "nothing"), "--summary"]) == 1
    said = capsys.readouterr()
    assert not said.out and "nothing at" in said.err
    assert cli.report(["--debug-logs", a, str(tmp_path / "empty"), "--summary"]) == 1
    said = capsys.readouterr()
    assert a in said.out and "is empty" in said.err
    assert cli.report(["--debug-logs", a, str(tmp_path / "empty"), "--export", "-f", "progress"]) == 1
    assert "is empty" in capsys.readouterr().err and (run / "figures" / "progress.pdf").exists()
    assert (
        cli.report(["--debug-logs", a, b, "--export", "-f", "progress", "-t", "PNG", "--out", str(tmp_path / "out")])
        == 0
    )
    assert (tmp_path / "out" / "run" / "progress.png").exists() and (
        tmp_path / "out" / "other" / "progress.png"
    ).exists()


def test_the_same_log_counts_once(run, tmp_path, capsys):
    (tmp_path / "link").symlink_to(run)
    paths = [str(run), str(run / "vine-logs" / "debug"), str(run / "vine-logs"), f"{run}/", str(tmp_path / "link")]
    assert cli.report(["--summary", "--debug-logs", *paths]) == 0
    assert capsys.readouterr().out.count("CORE TIME") == 1


@pytest.mark.parametrize(
    "call, hint",
    [
        ([], "vine_report --debug-logs run1/vine-logs/debug run2/vine-logs/debug"),
        (["--summary"], "vine_report --debug-logs run1/vine-logs/debug run2/vine-logs/debug"),
        (["a b", "--summary"], "vine_report --debug-logs 'a b' --summary"),
        (["--summary", "a", "b"], "vine_report --debug-logs a b --summary"),
        (["--debug-logs", "a", "--export", "-o", "b", "b"], "vine_report --debug-logs a b --export -o b"),
        (["--export", "progress"], "-f progress"),
        (["sumary"], "--summary"),
    ],
)
def test_a_path_without_its_option_gets_the_right_command(call, hint, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert cli.report(call) == 2
    said = capsys.readouterr()
    assert said.err.strip().endswith(hint) and len(said.err.splitlines()) <= 2 and not said.out
    assert list(tmp_path.iterdir()) == []


def test_an_address_that_is_not_there(run, capsys):
    assert cli.report(["--debug-logs", str(run), "--host", "no.such.host.invalid"]) == 1
    assert "no.such.host.invalid" in capsys.readouterr().err


def test_the_ssh_command_names_the_user_of_the_server(monkeypatch):
    monkeypatch.setattr(cli.socket, "gethostname", lambda: "head.example.org")
    monkeypatch.setattr(cli.getpass, "getuser", lambda: "ada")
    assert cli.address_for_ssh() == "ada@head.example.org"
    for error in (OSError, KeyError):
        monkeypatch.setattr(cli.getpass, "getuser", lambda error=error: (_ for _ in ()).throw(error("no name")))
        assert cli.address_for_ssh() == "head.example.org"


def test_a_result_opens_where_nobody_can_write(run):
    """The new times of a copied log were written down, which ended in an error in a folder of somebody else."""
    place, debug = open_log(run).folder, run / "vine-logs" / "debug"
    os.utime(debug, (1, 1))
    place.chmod(0o555)
    try:
        assert open_log(run).folder == place
    finally:
        place.chmod(0o755)


def test_only_the_part_of_a_log_that_was_there_is_read(run):
    """What a manager writes while its log is read belongs to the next reading."""
    debug = run / "vine-logs" / "debug"
    data = debug.read_bytes()
    size = data.index(b"\n", len(data) // 2) + 1
    for engine in (None, grammar.reference.scan):
        found = grammar.scan([debug], engine, [size])
        assert found.lines == data[:size].count(b"\n")


def test_a_log_that_is_rotated_while_it_is_read(run, monkeypatch):
    """The manager gives the file another name and begins a new one, and the log is read again with both."""
    debug = run / "vine-logs" / "debug"
    text = debug.read_bytes().splitlines(keepends=True)
    half = len(text) // 2
    debug.write_bytes(b"".join(text[:half]))
    write, calls = store.write_runs, []

    def rotates(*args):
        out = write(*args)
        if not calls:
            debug.rename(debug.with_name("debug.old"))
            debug.write_bytes(b"".join(text[half:]))
        calls.append(1)
        return out

    monkeypatch.setattr(store, "write_runs", rotates)
    parsed = open_log(run)
    assert len(calls) == 2 and len(parsed.files) == 2
    assert parsed.lines(1, len(text)) == [line.decode().rstrip("\n") for line in text]


def test_the_lines_are_there_after_the_log_was_rotated(run):
    debug = run / "vine-logs" / "debug"
    parsed = open_log(run)
    lines = parsed.lines(1, 9)
    debug.rename(debug.with_name("debug.old"))
    debug.write_text("2026/02/23 10:49:01.09 vine_manager[1234]vine: a new file\n")
    assert parsed.lines(1, 9) == lines
    assert store.peek_version(run, parsed.version).lines(1, 9) == lines


def test_a_copied_result_is_known_where_nobody_can_write(run, monkeypatch):
    folder, debug = open_log(run).folder, run / "vine-logs" / "debug"
    os.utime(debug, (1, 1))
    monkeypatch.setattr(store, "write_json", lambda *_: (_ for _ in ()).throw(OSError("read only")))
    assert store.peek(run) is None and open_log(run).folder == folder and store.peek(run).folder == folder
