"""Runs the functions that make the tables, each as soon as everything is there that it needs.

A stage is a plain function.  Its name is the name of what it makes, and the names of its parameters say what it needs,
which other stages make or which the caller gives.

    def transfers(log, fetches, connections):

This one makes the transfers and runs after the stages fetches and connections.  Nobody writes an order down.  A
stage only reads what it gets, since others read the same tables at the same time.  A table that is corrected gets a
new name.

Plan looks at all functions when the program starts, so a name that nobody makes and stages that wait for each other
end it there and not in the middle of a parse.
"""

import difflib
import inspect
import threading
from collections import Counter
from collections.abc import Callable
from typing import Any, NamedTuple

import numpy as np
import polars as pl

from .failures import guarded
from .pool import Pool

MISSING = object()  # stands for what could not be made


class PlanError(Exception):
    """Stages that can never run."""


class Stage(NamedTuple):
    name: str
    work: Callable
    needs: tuple
    defaults: dict[str, Any]  # what it takes when something that it needs could not be made

    @classmethod
    def of(cls, function):
        """A function as a stage.  A parameter with a default is one that it can do without."""
        parameters = inspect.signature(function).parameters
        defaults = {name: p.default for name, p in parameters.items() if p.default is not p.empty}
        return cls(function.__name__, function, tuple(parameters), defaults)


class Plan:
    """Stages that can all run, in an order in which each one stands after those that it needs."""

    def __init__(self, stages, given=()):
        """given has the names of what the caller brings along."""
        known = {}
        for stage in stages:
            if stage.name in known or stage.name in given:
                raise PlanError(f"two stages make {stage.name}")
            known[stage.name] = stage
        for stage in known.values():
            for need in stage.needs:
                if need not in known and need not in given:
                    near = difflib.get_close_matches(need, [*known, *given], 1)
                    hint = f".  Is it {near[0]}?" if near else ""
                    raise PlanError(f"{stage.name} needs {need}, which no stage makes{hint}")
        self.given, self.stages = tuple(given), {}
        for name in known:
            self._add(name, known, ())

    def _add(self, name, known, waiting):
        """Puts a stage behind those that it needs.  waiting has the stages that wait for this one."""
        if name in self.stages or name in self.given:
            return
        if name in waiting:
            circle = [*waiting[waiting.index(name) :], name]
            raise PlanError("these stages wait for each other, " + " needs ".join(circle))
        for need in known[name].needs:
            self._add(need, known, (*waiting, name))
        self.stages[name] = known[name]

    def after(self, names):
        """The names of all stages that need one of these, at once or through another one."""
        found = set(names)
        for stage in self.stages.values():  # in their order, so one walk is enough
            if found & set(stage.needs):
                found.add(stage.name)
        return found - set(names)

    def start(self, pool, done=lambda name, result: None):
        """Begins a Run of all stages, which waits for what the caller brings along."""
        return Run(self, pool, done)

    def run(self, given, done=lambda name, result: None):
        """Runs all stages, with {name: what the caller brings along}, and returns what failed, see Run.wait()."""
        with Pool() as pool:
            run = self.start(pool, done)
            for name, result in given.items():
                run.arrive(name, result)
            return run.wait()


class Run:
    """The stages of a plan at work for one log.  Each begins as soon as everything has arrived that it needs.

    done gets each result with the name of its stage as soon as it is there, or MISSING.  What no later stage needs is
    let go.
    """

    def __init__(self, plan, pool, done):
        self.stages, self.pool, self.done = plan.stages, pool, done
        self.missing = {name: set(stage.needs) for name, stage in plan.stages.items()}  # of those that wait
        self.users = Counter(need for stage in plan.stages.values() for need in stage.needs)
        self.results, self.failed = {}, []
        self.running, self.error = 0, None
        self.changed = threading.Condition()

    def arrive(self, name, result):
        """Takes something that stages need and starts those that have all of it now."""
        with self.changed:
            if self.error:
                return
            if self.users[name]:
                self.results[name] = result
            for needs in self.missing.values():
                needs.discard(name)
            ready = [name for name, needs in self.missing.items() if not needs]
            for name in ready:
                del self.missing[name]
            self.running += len(ready)
        for name in ready:
            self.pool.start(self._work, self.stages[name])

    def _work(self, stage):
        try:
            if not self.error:
                result = run_stage(stage, {need: self.results[need] for need in stage.needs}, self.failed)
                self.done(stage.name, result)
                self._let_go(stage.needs)
                self.arrive(stage.name, result)
        except BaseException as error:
            self.error = self.error or error
        finally:
            with self.changed:
                self.running -= 1
                self.changed.notify_all()

    def _let_go(self, names):
        with self.changed:
            for name in names:
                self.users[name] -= 1
                if not self.users[name]:
                    del self.results[name]

    def wait(self):
        """Waits until the last stage is done and returns what failed, as pairs of a name and the error.

        Everything that the caller brings along must have arrived.  Too little memory or disk is no failure of one
        stage and ends the whole run with the error.
        """
        with self.changed:
            self.changed.wait_for(lambda: not self.running)
        if self.error:
            raise self.error
        order = list(self.stages)
        return sorted(self.failed, key=lambda part: order.index(part[0]))  # the same each time


def run_stage(stage, taken, failed):
    """What a stage makes of what it takes.

    A stage that fails is written down and runs again without any rows, which gives tables of the right form without
    rows.  When this fails too the fault is not in the log, and the result is MISSING.  A stage that needs it takes its
    default, or is not run.
    """
    taken = {name: stage.defaults.get(name, MISSING) if value is MISSING else value for name, value in taken.items()}
    if any(value is MISSING for value in taken.values()):
        return MISSING

    def without():
        empty = {name: without_rows(value) for name, value in taken.items()}
        return guarded([], stage.name, lambda: stage.work(**empty), lambda: MISSING)

    return guarded(failed, stage.name, lambda: stage.work(**taken), without)


def without_rows(value):
    """The same thing as if the log had no messages."""
    if hasattr(value, "without_rows"):
        return value.without_rows()
    if isinstance(value, (pl.DataFrame, pl.Series)):
        return value.clear()
    if isinstance(value, np.ndarray):
        return value[:0]
    if isinstance(value, (list, dict)):
        return type(value)()
    if isinstance(value, tuple) and hasattr(value, "_fields"):  # several tables that one stage makes
        return type(value)(*map(without_rows, value))
    return value
