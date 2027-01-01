"""How many threads a parse takes."""

import resource

import pytest

from taskvine_report import threads


@pytest.fixture
def machine(tmp_path):
    """A machine that lets a user have so many threads, of which some are taken.

    The limit stands at a folder above that of the process.
    """

    def make(limit, taken):
        folder = tmp_path / "groups" / "user.slice" / "session"
        folder.mkdir(parents=True, exist_ok=True)
        for place, most in ((folder, "max"), (folder.parent, limit)):
            (place / "pids.max").write_text(f"{most}\n")
            (place / "pids.current").write_text(f"{taken}\n")
        (tmp_path / "cgroup").write_text("0::/user.slice/session\n")
        for number in range(3):
            (tmp_path / "proc" / "77" / "task" / str(number)).mkdir(parents=True, exist_ok=True)
        return lambda: real(tmp_path / "groups", tmp_path / "cgroup", tmp_path / "proc")

    real = threads.threads_left
    return make


def test_threads_that_are_left(machine, monkeypatch):
    monkeypatch.setattr(resource, "getrlimit", lambda _: (resource.RLIM_INFINITY,) * 2)
    assert machine(1000, 380)() == 620
    assert machine("max", 380)() == float("inf")
    monkeypatch.setattr(resource, "getrlimit", lambda _: (500, 500))
    assert machine(1000, 900)() == 100
    assert machine("max", 0)() == 497  # one process with 3 threads


@pytest.mark.parametrize(
    "cores, idle, left, most, number",
    [
        (64, 60, 620, 8, 8),
        (64, 60, 620, 16, 16),
        (2, 60, 620, 8, 2),
        (64, 5.7, 620, 8, 5),
        (64, 0.3, 620, 8, 2),
        (64, -30, 620, 8, 2),
        (64, 60, 25, 8, 3),
        (64, 60, 3, 8, 1),
        (64, 60, -5, 8, 1),
        (64, float("inf"), float("inf"), 8, 8),
        (1, -3, float("inf"), 8, 1),
    ],
)
def test_the_rule(cores, idle, left, most, number, monkeypatch):
    monkeypatch.setattr(threads, "cores", lambda: cores)
    monkeypatch.setattr(threads, "idle_cores", lambda: idle)
    monkeypatch.setattr(threads, "threads_left", lambda: left)
    assert threads.threads_to_use(most) == number


def test_idle_cores(monkeypatch):
    monkeypatch.setattr(threads.os, "cpu_count", lambda: 64)
    monkeypatch.setattr(threads.os, "getloadavg", lambda: (10.5, 0.0, 0.0))
    assert threads.idle_cores() == 53.5


def test_a_number_that_is_set_by_hand_stays(monkeypatch):
    for name in threads.VARIABLES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("POLARS_MAX_THREADS", "11")
    monkeypatch.setattr(threads, "threads_to_use", lambda: 3)
    threads.limit()
    assert [threads.os.environ[name] for name in threads.VARIABLES] == ["11", "3", "3", "3"]
