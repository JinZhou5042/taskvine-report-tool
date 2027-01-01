"""The states of the tasks, as one chain for each task in which every change begins where the last one ended.

In a log that is whole the chains are so already, and nothing changes here.  A line that is missing, doubled or damaged
breaks its chain at one place.  There it is mended, so that it touches one task at one time, and what was done is
counted.
"""

from typing import NamedTuple

import numpy as np
import polars as pl

from ..arrays import place_of
from ..compiled import native
from .log import Misfit

INITIAL, READY, RUNNING, WAITING, RETRIEVED, DONE = range(6)
STATES = {
    "INITIAL": INITIAL,
    "READY": READY,
    "RUNNING": RUNNING,
    "WAITING_RETRIEVAL": WAITING,
    "RETRIEVED": RETRIEVED,
    "DONE": DONE,
}
# The changes that some version of TaskVine makes, as a number of two digits
MADE = [1, 2, 11, 12, 14, 21, 23, 24, 31, 34, 41, 44, 45]
CHANGE = ("task", "line", "t", "old", "new")


class StateChanges(NamedTuple):
    changes: pl.DataFrame  # a row for each change, where the rows of a task stand together
    unknown: pl.DataFrame  # changes to a state that nobody knows, with its name
    counts: dict  # how many tasks there are, and how many changes from INITIAL and to RUNNING
    misfits: dict  # {name: Misfit} of what does not fit together


def state_changes(log):
    """All changes of the states of tasks, from the lines "Task 7 state change: READY (1) to RUNNING (2)".

    The name of a state counts and not its number, since a new version may have other numbers.  A state with a new name
    is no change for the other tables.  The task stays in the last state that is known.
    """
    rows = log.rows("state", "task", "from_state", "to_state", "old", "new")
    if rows["task"].null_count():
        rows = rows.filter(pl.col("task").is_not_null())
    whole = if_unbroken(log, rows)
    if whole:
        return whole
    rows, unknown, misfits = states_by_name(log, rows.sort("task", "line", maintain_order=True))
    never = rows.filter(~(pl.col("old") * 10 + pl.col("new")).is_in(MADE))["line"]
    if len(never):
        misfits["new change"] = Misfit(len(never), never.sort().to_list())
    submitted = int((rows["old"] == INITIAL).sum())
    if "unknown state" in misfits:
        rows = back_from_unknown(rows)
    rows, broken = repaired_chains(log, rows)
    counts = {"submitted": submitted, "tasks": rows["task"].n_unique(), "sent": int((rows["new"] == RUNNING).sum())}
    return StateChanges(rows, unknown, counts, broken | misfits)


# ---------------------------------------------------------------------------------------------- a log that is whole


def if_unbroken(log, rows):
    """The changes when every state and every chain is as it should be, and else None.

    It is so in most logs and quick to see.
    """
    kinds = count_usual_changes(log, rows)
    if kinds is None:
        return None
    changes = rows.select("task", "line", "t", old="from_state", new="to_state").sort(
        "task", "line", maintain_order=True
    )
    tasks, broken, late = chain(*(changes[name].to_numpy() for name in ("task", "old", "new")))
    if broken or (late and log.start_seen):
        return None
    counts = {"submitted": int(kinds[INITIAL].sum()), "tasks": tasks, "sent": int(kinds[:, RUNNING].sum())}
    return StateChanges(changes, no_unknown(), counts, {})


def count_usual_changes(log, rows):
    """How often there is each change, when every state has its name and its number and all changes are known."""
    if not len(rows) or any(rows[name].null_count() for name in ("from_state", "to_state", "old", "new")):
        return None
    found = changes(*(rows[name].to_numpy() for name in ("from_state", "to_state", "old", "new")))
    if found is None:
        return None
    kinds, words = found
    made = {old * 10 + new for old, new in np.argwhere(kinds).tolist()}
    names = {name: log.words(pl.Series([word]))[0] for name, word in zip(STATES, words.tolist()) if word >= 0}
    return kinds if made <= set(MADE) and all(name == said for name, said in names.items()) else None


def changes(old, new, said_old, said_new):
    """How often there is each change, as a square table with the old state down, and the word of each state.

    It is None when a number is no state or has two words.
    """
    size = len(STATES)
    if native:
        found = native.changes(old, new, said_old, said_new, size)
        return found and (np.frombuffer(found[0], np.int64).reshape(size, size), np.frombuffer(found[1], np.int64))
    if min(old.min(), new.min()) < 0 or max(old.max(), new.max()) >= size:
        return None
    number, said = np.concatenate([old, new]), np.concatenate([said_old, said_new])
    row = place_of(number, size)
    words = np.where(row >= 0, said[row], -1)
    if (said != words[number]).any():
        return None
    return np.bincount(old * size + new, minlength=size * size).reshape(size, size), words


def chain(task, old, new):
    """Counts the tasks, the breaks and the tasks whose first change does not begin at INITIAL.

    A break is a change that does not begin where the last one of the task ended.
    """
    if native:
        return native.chain(task, old, new)
    first = np.append(True, task[1:] != task[:-1])
    return int(first.sum()), int(((new[:-1] != old[1:]) & ~first[1:]).sum()), int((old[first] != INITIAL).sum())


# ---------------------------------------------------------------------------------------------- a log that is not


def no_unknown():
    return pl.DataFrame(schema={"task": pl.Int64, "line": pl.Int64, "state": pl.String})


def states_by_name(log, rows):
    """Reads the states from their names, for a log in which a number or a name is not the usual one.

    Gives the changes between known states, the changes to a state with a new name, and the misfits.
    """
    words = pl.concat([rows["old"], rows["new"]]).unique().drop_nulls()
    number = dict(zip(words, log.words(words).replace_strict(STATES, default=None, return_dtype=pl.Int64)))
    known = lambda name: pl.col(name).replace_strict(number, default=None, return_dtype=pl.Int64)
    if not number:
        known = lambda name: pl.lit(None, pl.Int64)
    rows = rows.with_columns(old_said="old", new_said="new", old=known("old"), new=known("new"))
    strange = lambda name, value: pl.col(name).is_null() | (pl.col(name) != pl.col(value)).fill_null(True)
    odd = rows.filter(strange("old", "from_state") | strange("new", "to_state"))
    if not len(odd):
        return rows.select(CHANGE), no_unknown(), {}
    said = lambda name, value: pl.format("{} ({})", log.word(name), pl.col(value).cast(pl.String).fill_null("?"))
    odd = odd.with_columns(old_text=said("old_said", "from_state"), new_text=said("new_said", "to_state"))
    names = pl.concat(
        [
            odd.filter(strange("old", "from_state"))["old_text"],
            odd.filter(strange("new", "to_state"))["new_text"].rename("old_text"),
        ]
    )
    misfits = {"unknown state": Misfit(len(odd), odd["line"].sort().to_list(), names.unique().sort().to_list())}
    unknown = odd.filter(pl.col("new").is_null()).select("task", "line", state="new_text")
    return rows.filter(pl.col("new").is_not_null()).select(CHANGE), unknown, misfits


def back_from_unknown(rows):
    """What came back from an unknown state begins where the chain is, and is no change when it ends there too."""
    before = pl.col("new").shift(1).over("task")
    rows = rows.with_columns(back=pl.col("old").is_null()).with_columns(old=pl.coalesce("old", before))
    rows = rows.filter(~pl.col("back") | (pl.col("old") != pl.col("new")).fill_null(True))
    return rows.with_columns(pl.col("old").fill_null(pl.col("new"))).drop("back")


def repaired_chains(log, rows):
    """The chains without what stands there twice and with the changes that are missing, and what was mended."""
    before, earlier = (pl.col(name).shift(1).over("task") for name in ("new", "old"))
    # When the log begins in the middle of the run, the first changes of many tasks are not in it
    first_of_task = pl.col("task") != pl.col("task").shift(1).fill_null(-(2**63))
    late = rows.filter(pl.lit(log.start_seen), first_of_task, pl.col("old") != INITIAL)["line"]
    wrong = rows.with_columns(before=before, earlier=earlier).filter(pl.col("before") != pl.col("old"))
    doubled = wrong.filter((pl.col("earlier") == pl.col("old")) & (pl.col("before") == pl.col("new")))
    if len(wrong):
        rows = rows.join(doubled, ["task", "line"], "anti").sort("task", "line")
    gaps = rows.with_columns(before=before).filter(pl.col("before") != pl.col("old"))
    if not (len(late) or len(gaps) or len(doubled)):
        return rows, {}
    not_begun = len(late) + len(gaps)
    lines = sorted([*late, *gaps["line"], *doubled["line"]])
    misfits = {"broken chain": Misfit(not_begun + len(doubled), lines, (not_begun, len(doubled)))}
    if not len(gaps):
        return rows, misfits
    both = pl.concat([missing_changes(log, rows, gaps).with_columns(place=0), rows.with_columns(place=1)])
    return both.sort("task", "line", "place").drop("place"), misfits


def missing_changes(log, rows, gaps):
    """One change for each gap, from the state where the chain ended to the one where it goes on."""
    missing = gaps.select("task", "line", "t", old="before", new="old")
    since = rows.select(
        "task", "line", since=pl.col("line").shift(1).over("task"), since_t=pl.col("t").shift(1).over("task")
    )
    # A task without its change to RUNNING was sent where its description stands, if there is one since its last change
    described = (
        log.rows("task", "task")
        .select("task", "line", sent_line="line", sent="t")
        .filter(pl.col("task").is_in(missing["task"].unique().implode()))
        .sort("line")
    )
    missing = (
        missing.join(since, ["task", "line"], "left")
        .sort("line")
        .join_asof(described, on="line", by="task", check_sortedness=False)
    )
    sent = (pl.col("new") == RUNNING) & (pl.col("sent_line") > pl.col("since"))
    # One whose result was taken without a line about it comes before the line that says that the worker is done
    taken = (pl.col("old") == WAITING) & (pl.col("new") == RETRIEVED)
    return missing.select(
        "task",
        pl.when(sent).then("sent_line").when(taken).then(pl.col("since") + 1).otherwise("line").alias("line"),
        pl.when(sent).then("sent").when(taken).then("since_t").otherwise("t").alias("t"),
        "old",
        "new",
    )
