"""What a parse and the server take of the machine.

Neither ends without a word, neither keeps more and more, and both grow in line with the log.
"""

import json
import os
import pathlib
import subprocess
import sys

import pytest

from tests.simulate import Log
from tests.test_arrays import many_tasks

ROOT = pathlib.Path(__file__).resolve().parents[1]
MIB = 2**20
LINUX = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the limits and the numbers come from Linux")
START = """
import gc, json, os, pathlib, resource, sys, threading, time
def now():
    about = dict(line.split(":", 1) for line in open("/proc/self/status"))
    memory, most = (int(about[name].split()[0]) / 1024 for name in ("VmRSS", "VmHWM"))
    return {"memory": memory, "most": most, "threads": int(about["Threads"]), "files": len(os.listdir("/proc/self/fd"))}
"""


def child(code, *given, threads=2, **more):
    """Runs a program of its own, since a limit or a peak belongs to a whole process."""
    few = {name: "1" for name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")}
    return subprocess.run(
        [sys.executable, "-c", START + code, *map(str, given)],
        cwd=ROOT,
        env={**os.environ, **few, "POLARS_MAX_THREADS": str(threads), **more},
        capture_output=True,
        text=True,
        timeout=600,
    )


def kept(run):
    return sorted(path.name for path in (run / ".vine-report").glob("*"))


# ------------------------------------------------------------------------------------------------------------ no crash

LIMITED = """
from taskvine_report import cli
kind, size = getattr(resource, sys.argv[1]), int(sys.argv[2])
if sys.argv[1] == "RLIMIT_AS":
    size += int(open("/proc/self/statm").read().split()[0]) * resource.getpagesize()
resource.setrlimit(kind, (size, size))
sys.exit(cli.parse([sys.argv[3]], again=True))
"""


@LINUX
def test_too_little_memory(tmp_path):
    """The parse says so, and leaves nothing that is half done.  With more memory the same log is read."""
    run = many_tasks(tmp_path / "run", 20_000)
    for size in (60, 200, 400, 600, 700, 800, 1000, 1200):
        done = child(LIMITED, "RLIMIT_AS", size * MIB, run)
        said = done.stdout + done.stderr
        assert done.returncode == 1 and "The log could not be parsed, " in said and "emory" in said, (
            size,
            done.returncode,
            said[-2000:],
        )
        assert "Traceback" not in said and kept(run) == [], size
    done = child(LIMITED, "RLIMIT_AS", 4000 * MIB, run)
    assert done.returncode == 0 and len(kept(run)) == 1, done.stderr[-2000:]


LATE = """
import signal
from taskvine_report.store import open_log
tables = open_log(sys.argv[1]).runs[0]
first = len(tables["tasks"])
time.sleep(11)
resource.setrlimit(resource.RLIMIT_NPROC, (1, 1))
signal.alarm(20)
print(first, len(tables["attempts"]), len(tables["files"]))
"""


@LINUX
def test_no_thread_left_for_a_table(tmp_path):
    """A page that opens after some idle seconds gets its tables, also when the user can start no thread any more."""
    run = many_tasks(tmp_path / "run", 30)
    done = child(LATE, run)
    assert done.returncode == 0, done.stderr[-2000:]
    assert done.stdout.split()[0] != "0"


@LINUX
def test_a_full_disk(tmp_path):
    """Nobody can fill a disk in a test, but a limit for the size of a file ends a write in the same way.

    Later there can be room, so the log is not marked as broken.
    """
    run = many_tasks(tmp_path / "run", 20_000)
    for size in (2000, 100_000, 400_000):
        done = child(LIMITED, "RLIMIT_FSIZE", size, run)
        said = done.stdout + done.stderr
        assert done.returncode == 1 and "The log could not be parsed, " in said and "Traceback" not in said, (
            size,
            said[-2000:],
        )
        assert kept(run) == [], size
    assert child(LIMITED, "RLIMIT_FSIZE", 1000 * MIB, run).returncode == 0 and len(kept(run)) == 1


# ------------------------------------------------------------------------------------------------------------- no leak

PARSES = """
from taskvine_report.store import LogError, open_log
good, broken = sys.argv[1:3]
from taskvine_report import parse
def fail(*_):
    raise OSError(28, "No space left on device")
def once():
    open_log(good, again=True).runs[0]["tasks"]
    try:
        open_log(broken, again=True)
    except LogError:
        pass
    real, parse.about = parse.about, fail       # at the end, when all tables are there
    try:
        open_log(good, again=True)
    except LogError:
        pass
    parse.about = real
    gc.collect()
seen = []
for n in range(40):
    once()
    seen.append(now())
print(json.dumps(seen))
"""


def settled(seen, memory):
    """The second half of the rounds takes no more than the first one, but for what an allocator holds back."""
    half = len(seen) // 2
    early, late = seen[half // 2 : half], seen[half + half // 2 :]
    for what in ("threads", "files"):
        assert max(s[what] for s in late) <= max(s[what] for s in early), (what, seen)
    assert min(s["memory"] for s in late) < max(s["memory"] for s in early) + memory, [round(s["memory"]) for s in seen]


@LINUX
def test_many_parses_in_one_process(tmp_path):
    """One that works, one of a file that is no log, and one that ends when the disk is full, again and again."""
    good, broken = many_tasks(tmp_path / "good", 3000), tmp_path / "broken"
    (broken / "vine-logs").mkdir(parents=True)
    (broken / "vine-logs" / "debug").write_text("this is no log\n" * 1000)
    (tmp_path / "temporary").mkdir()
    done = child(PARSES, good, broken, TMPDIR=str(tmp_path / "temporary"))
    assert done.returncode == 0, done.stderr[-2000:]
    settled(json.loads(done.stdout), 15)
    assert len(kept(good)) == 1 and kept(broken) == ["failed.json"] and not list((tmp_path / "temporary").iterdir())


@LINUX
def test_a_parse_that_was_killed(tmp_path):
    """What it left goes with the next parse a day later, and not before, since another process can still be at work."""
    run = many_tasks(tmp_path / "run", 3000)
    done = child(
        (
            "from taskvine_report import parse, store\nparse.about = lambda facts: os.kill(os.getpid(), "
            "9)\nstore.open_log(sys.argv[1])"
        ),
        run,
    )
    (left,) = kept(run)
    assert done.returncode == -9 and left.startswith("new-")
    assert child(LIMITED, "RLIMIT_FSIZE", 1000 * MIB, run).returncode == 0 and left in kept(run)
    os.utime(run / ".vine-report" / left, (1, 1))
    assert child(LIMITED, "RLIMIT_FSIZE", 1000 * MIB, run).returncode == 0
    assert len(kept(run)) == 1 and left not in kept(run)


SERVER = """
from taskvine_report.metrics import METRICS
from taskvine_report.server import create_app
client = create_app([sys.argv[1]]).test_client()
runs = [run["id"] for run in client.get("/api/v2/runs").json["runs"]]
seen = []
for n in range(16):
    for run in runs:
        while (answer := client.get(f"/api/v2/runs/{run}")).status_code == 202:
            time.sleep(0.02)
        about = answer.json
        length = about["run"]["duration_s"]
        for name in METRICS:
            for a, b in ((0, length), (n * length / 60, length * (n + 30) / 60)):
                asked = f"/api/v2/runs/{run}/metrics/{name}?from={a}&to={b}&v={about['version']}"
                assert client.get(asked).status_code < 500
        for table in ("tasks", "attempts", "files", "transfers"):
            assert client.get(f"/api/v2/runs/{run}/tables/{table}?search={n}&v={about['version']}").status_code < 500
    gc.collect()
    seen.append(now())
print(json.dumps(seen))
"""


@LINUX
def test_a_server_that_opens_many_runs(tmp_path):
    """More runs than it keeps open, and in every round other windows and searches."""
    from taskvine_report.server.runs import MOST_OPEN

    for n in range(MOST_OPEN + 2):
        many_tasks(tmp_path / f"run{n}", 300)
    done = child(SERVER, tmp_path)
    assert done.returncode == 0, done.stderr[-2000:]
    settled(json.loads(done.stdout), 25)


# -------------------------------------------------------------------------------------- no growth beyond that of the
# log


def one_file_for_all(folder, n):
    """Every task reads the same file at one of a few workers."""
    log = Log()
    workers = [log.join(0, host) for host in range(8)]
    for w in workers:
        log.put(1, 0.01, w, "file-shared")
    for task in range(1, n + 1):
        log.run(2 + task * 0.02, 0.01, task, workers[task % 8], inputs=["file-shared"], outputs=[f"temp-{task}"])
    return log.write(folder, 10 + n * 0.02)


def one_task_with_many_inputs(folder, n):
    log = Log()
    w = log.join(0)
    names = [f"temp-{task}" for task in range(1, n + 1)]
    for task, name in enumerate(names, 1):
        log.run(2 + task * 0.02, 0.01, task, w, outputs=[name])
    log.run(5 + n * 0.02, 1, n + 1, w, inputs=names, outputs=["temp-last"])
    return log.write(folder, 10 + n * 0.02)


def one_worker_that_comes_back(folder, n):
    log = Log()
    for task in range(1, n + 1):
        w = log.join(task * 0.1, name="worker-the-same", cores=1)
        log.run(task * 0.1 + 0.01, 0.02, task, w, submitted=task * 0.1, inputs=["temp-0"], outputs=[f"temp-{task}"])
        log.leave(task * 0.1 + 0.08, w, "lost")
    return log.write(folder, 10 + n * 0.1)


def one_task_with_many_tries(folder, n):
    log = Log()
    w = log.join(0)
    log.submit(1, 1)
    for number in range(n):
        log.send(2 + number * 0.1, 1, w, inputs=["temp-0"], outputs=["temp-1"])
        log.done(2 + number * 0.1, 2.05 + number * 0.1, 1, w, code=40)
    return log.write(folder, 10 + n * 0.1)


PEAK = """
from taskvine_report.store import open_log
open_log(sys.argv[1], again=True)
print(json.dumps(now()))
"""


@LINUX
@pytest.mark.parametrize(
    "shape, n",
    [
        (many_tasks, 10_000),
        (one_file_for_all, 3000),
        (one_task_with_many_inputs, 3000),
        (one_worker_that_comes_back, 2000),
        (one_task_with_many_tries, 3000),
    ],
    ids=lambda x: getattr(x, "__name__", x),
)
def test_memory_and_results_grow_with_the_log(shape, n, tmp_path):
    """Logs of 1, 2, 4 and 8 times the size.

    A join that pairs too much would make the last step far larger than twice the one before.
    """
    lines, peak, result = [], [], []
    for times in (1, 2, 4, 8):
        run = shape(tmp_path / str(times), n * times)
        with open(run / "vine-logs" / "debug", "rb") as log:
            lines.append(sum(1 for _ in log))
        done = child(PEAK, run, threads=1)
        assert done.returncode == 0, done.stderr[-2000:]
        peak.append(json.loads(done.stdout)["most"])
        result.append(sum(path.stat().st_size for path in (run / ".vine-report").rglob("*") if path.is_file()))
    more = [(b - a) / 1000 for a, b in zip(lines, lines[1:])]  # thousands of lines in each step
    print(shape.__name__, lines, [round(p) for p in peak], result)
    assert result[3] - result[2] < 2.5 * (result[2] - result[1]) + 100_000, result
    assert result[3] < (run / "vine-logs" / "debug").stat().st_size, result
    # A thousand lines take about 0.2 MiB in a large log, and a small one has costs of its own that do not grow
    assert peak[3] - peak[2] < 0.6 * more[2] + 25, (lines, peak)
