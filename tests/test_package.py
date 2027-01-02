"""What the package says about itself, and that nothing of the old version is needed, read or destroyed."""

import ast
import json
import pathlib
import re
import shutil
import subprocess
import sys
import tokenize

import pytest

import taskvine_report
from taskvine_report import cli
from taskvine_report.old_options import REMOVED
from taskvine_report.store import REPLACED, open_log
from tests import logs
from tests.logs import PUBLIC

ROOT = pathlib.Path(__file__).resolve().parents[1]
CODE = ROOT / "taskvine_report"
RUN = PUBLIC / "fork-lose-worker"
if not (ROOT / "pyproject.toml").exists():
    pytest.skip("only in the source tree", allow_module_level=True)
PROJECT, RECIPE = ((ROOT / name).read_text() for name in ("pyproject.toml", "conda-recipe/meta.yaml"))
NEEDS = dict(re.findall(r'^    "(\w+)(>=.*?)",$', PROJECT.split("dependencies = [")[1].split("]")[0], re.M))


@pytest.mark.parametrize("option", REMOVED)
def test_old_options_say_what_to_do(option, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    for call in ([option, "x"], [f"{option}=x"], ["here", option]):
        if option[0] != "-" and call != [option, "x"]:
            continue
        with pytest.raises(SystemExit) as end:
            cli.report(call)
        told = capsys.readouterr().err
        assert end.value.code == 2 and f"{option} is gone.  " in told and "{" not in told and "Traceback" not in told
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("wrong, right", [("--sumary", "--summary"), ("--widht=two", "--width"), ("--xyz", "")])
def test_a_mistyped_option_gets_a_suggestion(wrong, right, capsys):
    with pytest.raises(SystemExit) as end:
        cli.report(["--debug-logs", ".", wrong])
    said = capsys.readouterr().err
    assert end.value.code == 2 and f"There is no option {wrong.split('=')[0]}" in said
    assert f"Did you mean {right}" in said if right else "Did you mean" not in said


def test_a_run_can_have_the_name_of_an_old_word(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    shutil.copytree(RUN / "vine-logs", tmp_path / "gc" / "vine-logs")
    assert (
        cli.report(["--summary", "--debug-logs", "gc"]) == 0
        and cli.report(["--debug-logs", "./gc", "--summary"]) == 0
        and cli.report(["--debug-logs", "gc", "--summary"]) == 0
    )


def test_old_results_stay_and_are_not_read(tmp_path):
    shutil.copytree(RUN / "vine-logs", tmp_path / "vine-logs")
    for name in (
        "csv-files/metadata.csv",
        "pkl-files/tasks.pkl",
        "svg-files/a.svg",
        "vine-logs/parse-diagnostics.json",
        ".vine-report/snapshots/0123456789abcdef/manifest.json",
        ".vine-report/cache/0123456789abcdef/a.svg",
        ".vine-report/current.json",
    ):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_bytes(b"\x80 not what it seems")
    old = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    first = open_log(tmp_path)
    with open(tmp_path / "vine-logs" / "debug", "a") as log:
        log.write("2026/12/29 23:00:00.00 vine_manager[1]vine: manager end\n")
    old.pop(tmp_path / "vine-logs" / "debug")
    second = open_log(tmp_path)
    assert (first.folder / REPLACED).exists() and second.folder.exists()  # its own old result goes later
    assert {p: p.read_bytes() for p in old} == old


def test_the_same_without_the_c_scanner(tmp_path):
    """A machine without a compiler reads the log with the scanner in Python, and says the same."""
    code = (
        "import sys; {}; from taskvine_report.cli import report; sys.exit(report(['--debug-logs', {!r}, '--summary']))"
    )
    said = []
    for number, block in enumerate(("pass", "sys.modules['taskvine_report.grammar._scan'] = None")):
        shutil.copytree(RUN / "vine-logs", tmp_path / str(number) / "run" / "vine-logs")
        done = subprocess.run(
            [
                sys.executable,
                "-c",
                f"import sys; sys.path.insert(0, {str(CODE.parent)!r}); " + code.format(block, "run"),
            ],
            cwd=tmp_path / str(number),
            capture_output=True,
            text=True,
        )
        assert done.returncode == 0, done.stderr
        said.append(done.stdout)
    assert said[0] == said[1] and "CORE TIME" in said[0]


def is_a_log(name, start):
    """A file that TaskVine wrote or that was made from one, by its name or by how its lines begin."""
    *folders, last = name.split("/")
    return (
        bool({"vine-logs", "vine-run-info", ".vine-report"} & set(folders))
        or last in ("debug", "debug.old", "transactions", "performance", "taskgraph")
        or last.endswith(".parquet")
        or re.search(
            (
                rb"^\d{4}/\d\d/\d\d \d\d:\d\d:\d\d\.\d+ vine_\w+\[\d+\]|^# time manager_pid |^\d{16} \d+ "
                rb"(MANAGER|TASK|WORKER) "
            ),
            start,
            re.M,
        )
        is not None
    )


@pytest.mark.skipif(
    not shutil.which("git") or not (ROOT / ".git").exists(), reason="this is no clone of the repository"
)
def test_no_other_log_is_in_the_repository():
    """A log has the names of people, folders and machines in it.

    More logs are found with VINE_EXAMPLE_LOGS and VINE_REAL_LOGS.
    """
    files = subprocess.run(
        ["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.split("\0")[:-1]
    found = {name for name in files if (ROOT / name).is_file() and is_a_log(name, (ROOT / name).read_bytes()[:100_000])}
    public = {
        path.relative_to(ROOT).as_posix()
        for path in PUBLIC.glob("*/vine-logs/*")
        if path.name in ("debug", "transactions")
    }
    assert len(public) == 16 and found == public
    assert all(is_a_log("a.txt", (ROOT / name).read_bytes()[:100_000]) for name in public), (
        "a log is also known under another name"
    )


def test_a_log_that_is_not_here_is_named(monkeypatch):
    for variable, log in (("VINE_EXAMPLE_LOGS", "EXAMPLES"), ("VINE_REAL_LOGS", "REAL")):
        monkeypatch.setattr(logs, log, pathlib.Path("/nothing"))
        for value, told in (
            ("", f"{variable} is not set, so there is no log some-run"),
            ("/nothing", f"{variable} has no log some-run"),
        ):
            monkeypatch.setenv(variable, value)
            with pytest.raises(pytest.skip.Exception, match=told):
                logs.there(pathlib.Path("/nothing/some-run"))
        monkeypatch.setattr(logs, log, pathlib.Path("/elsewhere"))


def test_only_the_named_packages_are_needed():
    used = set()
    for path in CODE.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            names = (
                [a.name for a in node.names]
                if isinstance(node, ast.Import)
                else [node.module]
                if isinstance(node, ast.ImportFrom) and not node.level
                else []
            )
            used |= {name.split(".")[0] for name in names}
    assert (
        used - set(sys.stdlib_module_names) - {"taskvine_report"}
        == set(NEEDS)
        == {"flask", "waitress", "polars", "numpy", "matplotlib"}
    )


def test_the_end_of_the_program_does_not_crash():
    """Ctrl C can stop vine_report while a thread reads a log with Polars.

    Before Polars 1.42 this ended in a core dump up to Python 3.13.
    """
    code = """
import threading, time
import polars as pl
def work():
    while True:
        pl.select(pl.int_range(0, 300_000).shuffle(seed=1).alias("a")).lazy().sort("a").collect()
threading.Thread(target=work, daemon=True).start()
time.sleep(0.5)
"""
    for _ in range(5):
        done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
        assert (done.returncode, done.stderr) == (0, "")


def test_the_recipe_wants_the_same_packages():
    run = RECIPE.split("  run:\n")[1].split("\ntest:")[0]
    wanted = dict(re.findall(r"- ([\w-]+) (>=\S+)", run))
    wanted["matplotlib"] = wanted.pop("matplotlib-base")
    assert wanted == NEEDS and "noarch" not in RECIPE
    commands = {name: place for name, place in re.findall(r'^(vine_\w+) = "(.+)"$', PROJECT, re.M)}
    assert (
        commands == dict(re.findall(r"- (vine_\w+) = (\S+)", RECIPE)) == {"vine_report": "taskvine_report.cli:report"}
    )


def test_the_version_stands_in_one_place(capsys):
    version = taskvine_report.__version__
    for name in (
        "pyproject.toml",
        "setup.py",
        "conda-recipe/meta.yaml",
        "BUILD_DEPLOY_GUIDE.md",
        "README.md",
        "package.json",
    ):
        assert version not in (ROOT / name).read_text(), name
    with pytest.raises(SystemExit) as end:
        cli.report(["--version"])
    assert end.value.code == 0 and capsys.readouterr().out == f"vine_report {version}\n"


def test_the_license_is_the_same_everywhere():
    assert "GNU GENERAL PUBLIC LICENSE\n\t\t       Version 2, June 1991" in (ROOT / "COPYING").read_text()
    assert (
        'license = "GPL-2.0-only"' in PROJECT
        and "license: GPL-2.0-only" in RECIPE
        and '"license": "GPL-2.0-only"' in (ROOT / "package.json").read_text()
    )
    assert "GPL" in (ROOT / "README.md").read_text()
    for name in (
        "pyproject.toml",
        "setup.py",
        "conda-recipe/meta.yaml",
        "README.md",
        "package.json",
        "BUILD_DEPLOY_GUIDE.md",
    ):
        assert not re.search(r"\bMIT\b", (ROOT / name).read_text()), name
    # Whatever others have written comes with its license
    assert all(
        (path.parent / f"{path.name.split('.')[0]}.LICENSE.txt").exists()
        for path in (CODE / "web" / "vendor").glob("*.js")
    )


def test_the_part_of_d3_has_what_the_pages_use_and_nothing_with_another_license():
    """The whole D3 has the palettes of ColorBrewer, and their Apache license does not go with GPL version 2."""
    vendor = CODE / "web" / "vendor"
    bundle, notices = ((vendor / name).read_text() for name in ("d3.min.js", "d3.LICENSE.txt"))
    for path in vendor.iterdir():
        # the names of the palettes, and the colours themselves, which D3 writes without a break as in
        # deebf79ecae13182bd
        assert not re.search(r"(?i:brewer|apache)|\binterpolate[A-Z]|\bscheme[A-Z]|[0-9a-f]{18}", path.read_text()), (
            path.name
        )
    offered = set(re.findall(r"(\w+):", re.search(r"globalThis\.d3=\{(.*?)\}", bundle)[1]))
    used = {
        name
        for path in (CODE / "web").rglob("*.js")
        if path.parent != vendor
        for name in re.findall(r"\bd3\.(\w+)", path.read_text())
    }
    assert used and used <= offered, f"scripts/build_d3.mjs does not name {used - offered}"
    # the first line, the notices and package.json name the same packages and versions
    packages = re.findall(r"(d3-[a-z-]+) ([\d.]+)", bundle.split("\n")[0])
    wanted = json.loads((ROOT / "package.json").read_text())["devDependencies"]
    assert packages and dict(packages) == {name: version for name, version in wanted.items() if name.startswith("d3-")}
    assert re.findall(r"^(d3-[a-z-]+) ([\d.]+), https", notices, re.M) == packages
    assert (
        notices.count("Copyright 20")
        == notices.count("Permission to use, copy, modify, and/or distribute")
        == notices.count("THE SOFTWARE IS PROVIDED")
        == len(packages)
    )


@pytest.mark.skipif(sys.version_info < (3, 12), reason="an older Python does not take such a file at all")
def test_the_code_is_no_newer_than_python_3_10():
    """Before 3.12 a string inside of an f-string could not have the same quotes, a backslash or a comment there, which
    a newer Python does not tell.
    """
    wrong = []
    for path in [*CODE.rglob("*.py"), *(ROOT / "tests").rglob("*.py"), *(ROOT / "scripts").rglob("*.py")]:
        ast.parse(path.read_text(), feature_version=(3, 10))
        wrong += [f"{path.relative_to(ROOT)}:{line}" for line in newer(path)]
    assert wrong == []


def newer(path):
    around = []  # the quotes of the f-strings that are open at this place
    with open(path, "rb") as file:
        for token in tokenize.tokenize(file.readline):
            kind, text = tokenize.tok_name[token.type], token.string
            quote = text.lstrip("rRbBfFuU")
            quote = quote[:3] if quote[:3] in ('"""', "'''") else quote[:1]
            if (
                kind in ("STRING", "FSTRING_START")
                and (quote in around or around and "\\" in text)
                or kind == "COMMENT"
                and around
            ):
                yield token.start[0]
            if kind == "FSTRING_START":
                around.append(quote)
            elif kind == "FSTRING_END":
                around.pop()


def test_newer_strings_are_found(tmp_path):
    if sys.version_info < (3, 12):
        pytest.skip("an older Python does not take such a file at all")
    path = tmp_path / "a.py"
    for text, bad in (
        ("f\"{a['b']}\"", False),
        ('f"{a["b"]}"', True),
        ("f'{f\"{a['b']}\"}'", True),
        ('f"""{a["b"]}"""', False),
    ):
        path.write_text(text + "\n")
        assert bool(list(newer(path))) == bad, text
