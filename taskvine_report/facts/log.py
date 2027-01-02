"""The messages that one manager wrote, kind by kind."""

import dataclasses
from typing import Any, NamedTuple

import polars as pl

from ..arrays import asof
from ..formatting import listed
from ..grammar import Events
from .manager_clock import EVER_SET, Clock

# A larger number cannot be true, so it comes from a damaged line
MOST = {
    "task": 2**31,
    "cores": 1e5,
    "gpus": 1e5,
    "slots": 1e5,
    "exit_code": 2**31,
    "end": 1e11,
    "end_time": 1e11,
    "wall_time": 1e11,
    "seconds": 1e9,
    "max_us": 1e14,
    "step_us": 1e14,
    "transfer_us": 1e14,
    "size": 1e15,
    "bytes": 1e15,
}
MOST_ELSE = 1e16  # for all other numbers.  Microseconds since 1970 are smaller
TIMES = ("exec_start", "exec_end", "start_us")  # of a worker, in microseconds since 1970, or 0 for none


class Misfit(NamedTuple):
    """Lines that do not fit to the others, for a check and as notices."""

    number: int
    lines: list  # the first ones at least, in their order
    more: Any = None  # what a check wants to say about them

    def where(self):
        """The end of a sentence about them."""
        shown = self.lines[:3]
        if not shown:
            return ""
        first = "first " if self.number > len(shown) else ""
        return f", {first}in {'line' if len(shown) == 1 else 'lines'} {listed(map(str, shown))}"


@dataclasses.dataclass(frozen=True)
class RunLog:
    """The part of a log that one manager wrote.  Nothing in here changes."""

    events: Events
    clock: Clock  # of the manager
    pid: int
    first_line: int
    last_line: int
    start: int  # microseconds since 1970 in UTC, as the end
    end: int
    start_offset: int  # between the clock of the log and UTC at the start
    start_seen: bool  # whether the log has the start of the manager
    complete: bool  # whether it has the end
    alone: bool = True  # no other run is in the log
    outside: tuple = ()  # lines about tasks and workers that belong to no run
    empty: bool = False  # as if there were no messages, see stages.py

    @property
    def length(self):
        return self.end - self.start

    def without_rows(self):
        return dataclasses.replace(self, empty=True)

    def rows(self, kind, *names):
        """The messages of one kind as a table, with t in microseconds since the start of the run.

        Without names it has all fields.  A number that cannot be true is null.
        """
        frame = self._mine(kind, *names)
        frame = frame.with_columns(pl.when(~wrong).then(name).alias(name) for name, wrong in impossible(frame))
        t = self.clock.utc(frame["line"].to_numpy(), frame["time"].to_numpy()) - self.start
        return frame.with_columns(t=pl.Series(t, dtype=pl.Int64)).drop("time", "pid")

    def _mine(self, kind, *names):
        """The messages of one kind that belong to this run, as they were read."""
        frame = self.events.table(kind, *names)
        if self.empty:
            return frame.clear()
        if self.alone:
            return frame
        return frame.filter((pl.col("pid") == self.pid) & pl.col("line").is_between(self.first_line, self.last_line))

    def impossible_numbers(self):
        """The numbers of all messages that cannot be true, as (kind, field, how many, the first line)."""
        found = []
        for kind in self.events.kinds():
            if names := self.events.number_fields(kind):
                frame = self._mine(kind, *names)
                found += [
                    (kind, name, int(wrong.sum()), int(frame["line"].filter(wrong)[0]))
                    for name, wrong in impossible(frame)
                ]
        return found

    def words(self, ids):
        """Numbers of words as text."""
        return self.events.strings.gather(ids)

    def word(self, name):
        """An expression with the text of a column of words."""
        return pl.col(name).map_batches(self.words, return_dtype=pl.String)


def impossible(frame):
    """The columns with numbers that cannot be true, each with the rows where it is so."""
    for name, dtype in frame.schema.items():
        if dtype not in (pl.Int64, pl.Float64) or name in ("line", "time", "block"):
            continue
        column = frame[name]
        most = MOST.get(name, MOST_ELSE)
        least = 0 if name == "task" else -most
        wrong = (column > most) | (column < least)
        if name in TIMES:
            wrong |= (column != 0) & (column < EVER_SET)
        if wrong.any():
            yield name, wrong.fill_null(False)


def with_answer(asked, answers, by="session"):
    """Each question with the first answer of the same session before its next question.

    Both have line and t.  Those of the answer become end_line and end_t, which are null without an answer.
    """
    asked = asked.sort("line").with_columns(next_line=pl.col("line").shift(-1).over(by))
    answers = answers.with_columns(end_line="line").rename({"t": "end_t"})
    found = asof(asked, answers, by, strategy="forward")
    in_time = (pl.col("end_line") < pl.col("next_line")).fill_null(True)
    names = [name for name in answers.columns if name not in (by, "line")]
    return found.with_columns(pl.when(in_time).then(name).alias(name) for name in names).drop("next_line")
