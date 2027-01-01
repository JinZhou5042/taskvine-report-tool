"""The chain of steps before the end of the run."""

import numpy as np
import polars as pl

from ..arrays import order_of

MOST_TRIES = 2**20  # more than any task is tried, to put a task and a try into one number


class Steps:
    """Lookups by task and by attempt.  They stay numpy arrays, since a large log has millions of attempts."""

    def __init__(self, facts):
        a = (
            facts["attempts"]
            .select(
                "attempt",
                "task",
                "try",
                "session",
                "ready",
                "dispatched",
                "exec_start",
                "finished",
                "end",
                "result",
                "kind",
                "dispatched_line",
            )
            .sort("attempt")
        )
        self.attempt = {c: a[c] for c in a.columns}
        self.sent = a["dispatched_line"].to_numpy()
        self.on = a["session"].to_numpy()
        self.tries, self.try_place = sorted_keys(a["task"].to_numpy() * MOST_TRIES + a["try"].to_numpy())
        waits = facts["waits"]
        self.waits, self.wait_place = sorted_keys(waits["task"].to_numpy() * MOST_TRIES + waits["try"].to_numpy())
        self.states = waits["state"]
        t = facts["tasks"].select("task", "kind", "attempts", "created_line", "done", "done_line").sort("task")
        self.tasks, self.created_lines, self.times = t["task"].to_numpy(), t["created_line"], t["attempts"]
        done = t.filter((pl.col("kind") == "workflow") & pl.col("done").is_not_null() & (pl.col("attempts") > 0)).sort(
            "done_line"
        )
        self.done_line, self.done_task, self.done_time = done["done_line"].to_numpy(), done["task"], done["done"]
        files, output = facts["task_files"].select("attempt", "file"), facts["task_files"]["direction"] == "output"
        inputs, outputs = (
            files.filter(~output).sort("attempt", "file", maintain_order=True),
            files.filter(output).sort("file", "attempt", maintain_order=True),
        )
        made = facts["replicas"].filter(pl.col("source") == "task").sort("file", "start_line", maintain_order=True)
        self.reader, self.read = inputs["attempt"].to_numpy(), inputs["file"].to_numpy()
        self.output, self.writer = outputs["file"].to_numpy(), outputs["attempt"].to_numpy()
        self.copy, self.copy_on, self.copy_line, self.copy_start = (
            made[c].to_numpy() for c in ("file", "session", "start_line", "start")
        )
        # A file and a line in one number, so that the copies of many files are found at once
        self.lines = facts["run"]["last_line"][0] + 1
        if len(facts["files"]) * self.lines >= 2**63:
            raise OverflowError("a file and a line do not fit into one number")
        self.copy_key = self.copy * self.lines + self.copy_line

    def before(self, line):
        """The workflow task that ended last before a line."""
        n = int(np.searchsorted(self.done_line, line)) - 1
        return (self.done_task[n], self.done_time[n]) if n >= 0 else (None, None)

    def by_try(self, task, number):
        """The attempt with this number of a task."""
        n = position_of(self.tries, task * MOST_TRIES + number)
        return None if n is None else int(self.try_place[n])

    def last_try(self, task):
        return self.by_try(task, self.times[position_of(self.tasks, task)])

    def state(self, n):
        """The state of the cluster while the task waited for this attempt."""
        n = position_of(self.waits, self.attempt["task"][n] * MOST_TRIES + self.attempt["try"][n])
        return None if n is None else self.states[int(self.wait_place[n])]

    def created_line(self, n):
        return self.created_lines[position_of(self.tasks, self.attempt["task"][n])]

    def input(self, n):
        """When the last input of an attempt was made, and the attempt that made it.  None when no task made one."""
        files = self.read[positions_of(self.reader, n)]
        last = np.searchsorted(self.copy_key, files * self.lines + self.sent[n], side="right") - 1
        there = last >= 0
        there[there] = self.copy[last[there]] == files[there]
        files, last = files[there], last[there]
        newest, found = -1, (None, None)
        # The newest copy counts when a known attempt wrote it, and mostly the first one that is looked at does
        for place in np.argsort(-self.copy_line[last], kind="stable").tolist():
            file, at = files[place], int(last[place])
            if self.copy_line[at] <= newest:
                break
            while at >= 0 and self.copy[at] == file and self.copy_line[at] > newest:
                writers = self.writer[positions_of(self.output, file)]
                writers = writers[(self.on[writers] == self.copy_on[at]) & (self.sent[writers] <= self.copy_line[at])]
                if len(writers):
                    newest, found = (
                        self.copy_line[at],
                        (float(self.copy_start[at]), int(writers[np.argmax(self.sent[writers])])),
                    )
                    break
                at -= 1
        return found


def sorted_keys(keys):
    """The keys from small to large, and the place where each of them stood."""
    order = order_of(keys)
    return keys[order], order


def position_of(keys, key):
    """The position of a key in a sorted array."""
    n = int(np.searchsorted(keys, key))
    return n if n < len(keys) and keys[n] == key else None


def positions_of(keys, key):
    """All positions of a key in a sorted array."""
    return slice(int(keys.searchsorted(key)), int(keys.searchsorted(key, side="right")))


def critical_path(facts):
    """The chain of steps that ends with the last task, from the start to the end of the run without a gap."""
    s = Steps(facts)
    length = facts["run"]["duration_s"][0]
    a = s.attempt
    out = []
    t = length

    def add(start, what, attempt=None, state=None):
        nonlocal t
        start = min(max(start, 0.0), t)
        if start < t or what in (
            "lost",
            "cancelled",
        ):  # also an attempt without success within one step of the clock of the log, so that all of them count
            out.append(
                (
                    attempt,
                    a["task"][attempt] if attempt is not None else None,
                    a["session"][attempt] if attempt is not None else None,
                    what,
                    state,
                    start,
                    t,
                )
            )
        t = start

    if not len(s.done_task):
        add(0.0, "no task ended")
    else:
        task, done = s.done_task[-1], s.done_time[-1]
        add(done, "after the last task")
        n = s.last_try(task)
        readers = []  # attempts whose wait is explained by the recovery tasks that are followed now
        while n is not None:
            # The attempt itself
            if a["result"][n] == "success":
                if a["finished"][n] is not None:
                    add(a["finished"][n], "retrieving", n)
                add(a["exec_start"][n] if a["exec_start"][n] is not None else a["dispatched"][n], "running", n)
                add(a["dispatched"][n], "sent", n)
            else:
                add(a["dispatched"][n], "cancelled" if a["result"][n] == "cancelled" else "lost", n)
            # What it waited for.  Every step goes to an attempt that was sent earlier, so this ends.
            ready = a["ready"][n] if a["ready"][n] is not None else a["dispatched"][n]
            came, maker = s.input(n)
            if maker is not None and a["dispatched_line"][maker] >= a["dispatched_line"][n]:
                came = maker = None
            state = s.state(n)
            if maker is not None and came > ready:
                add(came, "waiting", n, state)
                if a["kind"][maker] == "recovery":
                    readers.append(n)
                n = maker
                continue
            add(ready, "waiting", n, state)
            earlier = s.by_try(a["task"][n], a["try"][n] - 1)
            if earlier is None and a["kind"][n] == "recovery" and readers:
                # The manager made this task because a file was gone that the reader needs, so the story goes on there
                n = readers.pop()
                ready = a["ready"][n]
                state = s.state(n)
                add(ready, "waiting", n, state)
                earlier = s.by_try(a["task"][n], a["try"][n] - 1)
                came, maker = s.input(n)
                if maker is not None and (a["dispatched_line"][maker] >= a["dispatched_line"][n] or came > ready):
                    came = maker = None
            if earlier is not None:
                add(a["end"][earlier] if a["end"][earlier] is not None else ready, "waiting", n, state)
                n = earlier
                continue
            if maker is not None:
                add(came, "not submitted yet", n)
                n = maker
                continue
            # Nothing it read was made by a task, so the program decided when to submit it
            task, done = s.before(s.created_line(n))
            last = s.last_try(task) if task is not None else None
            if last is None or a["dispatched_line"][last] >= a["dispatched_line"][n]:
                add(0.0, "not submitted yet", n)
                n = None
            else:
                add(done, "not submitted yet", n)
                n = last
        add(0.0, "not submitted yet")
    out.reverse()
    names = ("attempt", "task", "session", "what", "state", "start", "end")
    return pl.DataFrame(
        out,
        schema=dict(zip(names, (pl.Int64, pl.Int64, pl.Int64, pl.String, pl.String, pl.Float64, pl.Float64))),
        orient="row",
    ).with_row_index("step")
