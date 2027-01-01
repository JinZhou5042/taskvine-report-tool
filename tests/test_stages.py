"""The runner of the stages, which finds their order from the names of their parameters."""

import gc
import threading
import weakref
from typing import NamedTuple

import polars as pl
import pytest

from taskvine_report import pool
from taskvine_report.stages import MISSING, Plan, PlanError, Stage


def plan(*functions, given=("log",)):
    return Plan([Stage.of(function) for function in functions], given)


def results(some, **given):
    found = {}
    failed = some.run(given, lambda name, result: found.update({name: result}))
    return found, failed


@pytest.fixture(params=[0, 1, 4], autouse=True)
def threads(request, monkeypatch):
    original = pool.Pool.__init__
    monkeypatch.setattr(pool.Pool, "__init__", lambda self, threads=None: original(self, request.param))


def test_the_names_of_the_parameters_give_the_order():
    def last(first, second):
        return first + second

    def second(log, first):
        return first * log

    def first(log):
        return log + 1

    some = plan(last, second, first)
    assert list(some.stages) == ["first", "second", "last"]
    assert results(some, log=2) == ({"first": 3, "second": 6, "last": 9}, [])
    assert some.after(["first"]) == {"second", "last"} and some.after(["last"]) == set()


def test_a_name_that_nobody_makes():
    def attempts(log):
        pass

    def tasks(log, atempts):
        pass

    with pytest.raises(PlanError, match="tasks needs atempts, which no stage makes.  Is it attempts?"):
        plan(attempts, tasks)


def test_two_stages_of_one_name():
    def tasks(log):
        pass

    with pytest.raises(PlanError, match="two stages make tasks"):
        plan(tasks, tasks)
    with pytest.raises(PlanError, match="two stages make tasks"):
        plan(tasks, given=("log", "tasks"))


def test_stages_that_wait_for_each_other():
    def one(log, three):
        pass

    def two(one):
        pass

    def three(two):
        pass

    with pytest.raises(PlanError, match="one needs three needs two needs one"):
        plan(one, two, three)


def broken_with(error):
    raise error


class Pair(NamedTuple):
    table: pl.DataFrame
    number: int


def test_a_stage_that_fails_gives_its_table_without_rows():
    """The fault is in the rows, so without them it works, and the others go on."""

    def pair(log):
        return Pair(log, 5)

    def bad(pair):
        return pair.table.select(double="x").with_columns(pl.col("double").replace_strict({1: 1}))

    def more(bad, log):
        return len(bad), len(log)

    found, failed = results(plan(pair, bad, more), log=pl.DataFrame({"x": [1, 2]}))
    assert found["bad"].columns == ["double"] and found["more"] == (0, 2)
    assert [name for name, _ in failed] == ["bad"]


def test_a_stage_that_always_fails():
    """What needs it is not run and not written down, but a stage with a default goes on with that."""

    def bad(log):
        broken_with(ValueError("no good"))

    def next_one(bad):
        return "never"

    def other(log, bad=7, next_one=8):
        return log, bad, next_one

    found, failed = results(plan(bad, next_one, other), log=1)
    assert found == {"bad": MISSING, "next_one": MISSING, "other": (1, 7, 8)}
    assert failed == [("bad", "ValueError no good")]


@pytest.mark.parametrize("error", [MemoryError("no room"), OSError(28, "No space left on device")])
def test_too_little_memory_ends_the_run(error):
    def bad(log):
        broken_with(error)

    def after(bad):
        return "never"

    found = {}
    with pytest.raises(type(error)):
        plan(bad, after).run({"log": 1}, found.update)
    assert not found


def test_failures_stand_in_the_order_of_the_stages():
    wait = threading.Event()

    def one(log):
        wait.wait(0.2)
        broken_with(ValueError(1))

    def two(log):
        wait.set()
        broken_with(ValueError(2))

    assert [name for name, _ in results(plan(one, two), log=1)[1]] == ["one", "two"]


def test_what_nobody_needs_any_more_is_let_go():
    class Large:
        pass

    seen = []

    def large(log):
        made = Large()
        seen.append(weakref.ref(made))
        return made

    def small(large):
        return 1

    def last(small):
        gc.collect()
        return seen[0]() is None

    found = {}
    plan(large, small, last).run({"log": 1}, lambda name, result: name == "last" and found.update(last=result))
    assert found["last"]


def test_a_run_waits_for_what_arrives():
    """Each stage begins with the last thing that it needs, whoever brings it."""

    def one(log):
        return log + 1

    def two(one, late):
        return one * late

    found = {}
    with pool.Pool() as threads:
        run = plan(one, two, given=("log", "late")).start(threads, found.__setitem__)
        run.arrive("log", 2)
        run.wait()
        assert found == {"one": 3}
        run.arrive("late", 5)
        assert run.wait() == [] and found == {"one": 3, "two": 15}


def test_the_pool_does_all_that_it_is_given():
    """Work that starts more work, and an error that comes to the one who asks for the result."""
    seen = []
    with pool.Pool() as threads:
        started = threads.start(lambda: [threads.start(seen.append, n) for n in range(3)])
        for one in started.result():
            one.result()
        with pytest.raises(ZeroDivisionError):
            threads.start(lambda: 1 // 0).result()
    assert sorted(seen) == [0, 1, 2]
