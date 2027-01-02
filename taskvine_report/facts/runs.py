"""Finds the runs in a log.

A process can have several managers, one after the other, and each of them is a run.  A manager begins with the line
"manager start".  Where this line is damaged, the lines around it still say that one begins.
"""

import dataclasses
from typing import NamedTuple

import numpy as np

from .log import RunLog
from .manager_clock import read_clock
from .states import INITIAL

SIGNS = ("version", "listening_tcp")  # the kinds of messages that a manager writes right before "manager start"


class Begin(NamedTuple):
    line: int
    time: int  # by the clock of the log
    seen: bool = True  # False when the log does not reach back to the start, and this is its first line


def find_runs(events):
    """All runs of a log."""
    clock, begins = read_clock(events), find_begins(events)
    runs = [run for pid, mine in begins.items() for run in runs_of_process(events, clock, pid, mine)]
    runs.sort(key=lambda run: run.first_line)
    # A log with one run and one process has nothing outside of it, and needs no look at several GB
    outside = () if len(runs) == 1 == len(events.processes) else tuple(lost_messages(events, runs))
    alone = len(runs) == 1 and not outside
    return [dataclasses.replace(run, alone=alone, outside=outside) for run in runs]


def runs_of_process(events, clock, pid, begins):
    """The runs of one process.  Each goes on to its "manager end", or to the next begin, or to the last line."""
    ends = lines_of(events, "manager_end", pid)
    last_seen = next((line, time) for who, _, _, line, time in events.processes.tolist() if who == pid)
    runs, before = [], 0  # the last line of the run before
    for begin, after in zip(begins, [*begins[1:], None]):
        end = next((end for end in ends if begin.line <= end[0] and (after is None or end[0] < after.line)), None)
        last, last_time = end or ((after.line - 1, after.time) if after else last_seen)
        start, stop = int(clock.utc(begin.line, begin.time)), int(clock.utc(last, last_time))
        run = RunLog(
            events,
            clock,
            pid=pid,
            first_line=before + 1,
            last_line=last if after else events.lines,
            start=start,
            end=max(start, stop),
            start_offset=int(clock.offset(begin.line)),
            start_seen=begin.seen,
            complete=end is not None,
        )
        runs.append(run)
        before = last
    return runs


def lines_of(events, kind, pid):
    """The line and the time of each message of a kind that a process wrote."""
    rows = events.arrays(kind, "line", "time", "pid")
    mine = rows["pid"] == pid
    return list(zip(rows["line"][mine].tolist(), rows["time"][mine].tolist()))


# ------------------------------------------------------------------------------------------------ where a run begins


def find_begins(events):
    """{the number of a process: where its managers begin}, for the processes that are managers."""
    begins = starts(events)
    if not len(begins) == 1 == len(events.processes):
        begins |= {pid: [] for pid in without_start(events, begins)}
    first_lines = {pid: Begin(line, time, seen=False) for pid, line, time, _, _ in events.processes.tolist()}
    return {pid: with_lost_starts(events, pid, mine, first_lines[pid]) for pid, mine in begins.items()}


def starts(events):
    """Each "manager start", by process."""
    rows, begins = events.arrays("manager_start"), {}
    for line, time, pid in zip(rows["line"].tolist(), rows["time"].tolist(), rows["pid"].tolist()):
        begins.setdefault(pid, []).append(Begin(line, time))
    if all(len(mine) == 1 for mine in begins.values()):
        return begins
    # A second start with no work since the one before is the same line again
    work = [events.arrays(kind, "line", "pid") for kind in ("state", "connected", "manager_end")]
    for pid, mine in begins.items():
        used = np.sort(np.concatenate([rows["line"][rows["pid"] == pid] for rows in work]))
        done = [int(np.searchsorted(used, begin.line)) for begin in mine]  # lines of work before each start
        begins[pid] = mine[:1] + [begin for begin, a, b in zip(mine[1:], done, done[1:]) if b > a]
    return begins


def with_lost_starts(events, pid, begins, first_line):
    """The begins of a process, also those whose "manager start" is damaged or missing.

    A manager says before it which version it is and on which port it listens.  Such a line in the middle of the work
    can have another reason, so it counts only when a task that was submitted before it is submitted once more after it.
    """
    signs = sorted(Begin(*at) for kind in SIGNS for at in lines_of(events, kind, pid))
    changes = Changes(events, pid)
    if not begins or changes.submit_again(0, begins[0].line, begins[1].line if begins[1:] else None):
        early = [sign for sign in signs if changes.before(sign) == 0]
        begins = [early[0] if early else first_line, *begins]
    for sign in signs:
        if changes.before(sign) in map(changes.before, begins):
            continue  # the start of this manager is there
        last = max((begin.line for begin in begins if begin.line < sign.line), default=0)
        after = min((begin.line for begin in begins if begin.line > sign.line), default=None)
        if changes.submit_again(last, sign.line, after):
            begins = sorted([*begins, sign])
    return begins


class Changes:
    """The changes of the states of the tasks of one process."""

    def __init__(self, events, pid):
        rows = events.arrays("state", "line", "pid")
        self.events, self.mine = events, None if (rows["pid"] == pid).all() else rows["pid"] == pid
        self.lines = rows["line"] if self.mine is None else rows["line"][self.mine]

    def before(self, begin):
        """How many changes stand before a line."""
        return int(np.searchsorted(self.lines, begin.line))

    def submit_again(self, first, line, last):
        """Whether a task that was submitted between first and line is submitted again between line and last."""
        last = self.events.lines + 1 if last is None else last
        first, middle, last = np.searchsorted(self.lines, [first, line, last])
        if first == middle or middle == last:
            return False
        rows = self.events.arrays("state", "task", "from_state")
        task, state = (rows[name] if self.mine is None else rows[name][self.mine] for name in ("task", "from_state"))
        before, after = (task[part][state[part] == INITIAL] for part in (slice(first, middle), slice(middle, last)))
        return bool(np.isin(after, before).any())


def without_start(events, begins):
    """Processes with a manager whose start is not in the log.

    One that has workers and gets results is a manager, a few lines with another number of a process are none.
    """
    signs = [events.arrays(kind, "pid")["pid"] for kind in ("state", "task", "complete", "resources")]
    main = next(iter(begins), None)
    others = (pids if main is None else pids[pids != main] for pids in signs)  # almost all lines are of one process
    working = set.intersection(*(set(np.unique(pids).tolist()) for pids in others)) - set(begins)
    if not begins and not working and len(signs[0]):
        pids, count = np.unique(signs[0], return_counts=True)
        working = {int(pids[count.argmax()])}
    return working


def lost_messages(events, runs):
    """Lines about tasks and workers that belong to no run."""
    out = []
    for kind in ("state", "task", "complete", "connected", "hello", "worker_id", "resources", "done_in"):
        rows = events.arrays(kind, "line", "pid")
        line, pid = rows["line"], rows["pid"]
        if (
            len(runs) == 1
            and len(line)
            and (pid == runs[0].pid).all()
            and line.min() >= runs[0].first_line
            and line.max() <= runs[0].last_line
        ):
            continue
        there = np.zeros(len(rows["line"]), bool)
        for run in runs:
            there |= (rows["pid"] == run.pid) & (rows["line"] >= run.first_line) & (rows["line"] <= run.last_line)
        out += rows["line"][~there].tolist()
    return sorted(out)
