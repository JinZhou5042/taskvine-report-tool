"""Checks that must hold for every log.  When one does not, the pages say so next to the numbers it touches.

A check is a function that returns whether its rule holds and what it found.  Its parameters are names of tables and of
the fields of Evidence, and also log and facts, which has all tables.  Its docstring says the rule, and what it means
when it does not hold.
"""

import inspect
from collections.abc import Callable
from typing import NamedTuple

import numpy as np
import polars as pl

from ..arrays import together_by
from ..cache import make_once
from ..failures import failure_text, guarded
from ..formatting import count, listed, some
from ..grammar.witness import WITNESSES
from ..pool import Pool
from .schema import TABLES
from .unknown_lines import messages_like

ALL_PARTS = "every part of the tables was made"  # the check that names the parts that failed
MOST_CUT_LINES = 1000  # lines without a time stamp at the beginning and the end of a file that one message can have
BROKEN_WORDS = {  # the misfits of messages that lost a part, and how a sentence goes on with them
    "message without end": "without an end",
    "other length": "with text of another length than it says",
    "two values": "with two values for one field",
}
UNMATCHED_WORDS = {  # what unmatched.py finds, in words for one and for many of them
    "no number": ("gap in the numbers of the tasks", "gaps in the numbers of the tasks"),
    "sent again": ("task that waits again after its success", "tasks that wait again after their success"),
    "no library": (
        "function call at a worker that never had its library",
        "function calls at workers that never had their library",
    ),
    "no reason": (
        "attempt that ended without a result or a reason",
        "attempts that ended without a result or a reason",
    ),
    "end missing": (
        "end of a task before which one is missing at the same worker",
        "ends of tasks before which one is missing at the same worker",
    ),
    "stray end": (
        "end of a task at a worker where none ended",
        "ends of tasks at workers where none ended",
    ),
    "no text": (
        "task that went to a worker without its description",
        "tasks that went to a worker without their description",
    ),
    "no attempt": (
        "description of a task that did not go to a worker",
        "descriptions of tasks that did not go to a worker",
    ),
    "part missing": (
        "description of a task without its command, category, cores, slots or library",
        "descriptions of tasks without their command, category, cores, slots or library",
    ),
    "no result": ("finished attempt without a result", "finished attempts without a result"),
    "no worker": (
        "end of a task at a worker that never connected",
        "ends of tasks at workers that never connected",
    ),
    "stray result": ("result of a task that was not running", "results of tasks that were not running"),
}


class Evidence(NamedTuple):
    """What the checks need from the log beside the tables."""

    hello_lines: pl.Series = pl.Series(dtype=pl.Int64)  # where each worker said hello
    counts: dict = {}  # how many tasks there are, were submitted and were sent, see states.py
    misfits: dict = {}  # lines that do not fit, see misfits.py
    unmatched: dict = {}  # messages about an attempt that have lost the others, see unmatched.py


def evidence(log, state_changes, misfits, unmatched, connections):
    """This stage keeps for the checks what is not in the tables."""
    hello_lines = connections.select(pl.coalesce("hello_line", "connected_line")).to_series()
    return Evidence(hello_lines, state_changes.counts, misfits, unmatched)


class Check(NamedTuple):
    name: str
    tables: str  # whose numbers can be wrong when it does not hold
    function: Callable
    needs: tuple


CHECKS = []


def check(name, tables=""):
    """Puts the function below into the list of checks."""

    def add(function):
        needs = tuple(inspect.signature(function).parameters)
        if unknown := set(needs) - {"log", "facts", *TABLES, *Evidence._fields}:
            raise NameError(f"the check {function.__name__} needs {', '.join(unknown)}, which nothing gives")
        CHECKS.append(Check(name, tables, function, needs))
        return function

    return add


def make_checks(facts, log, evidence, failed, touched):
    """The table with one row for each check.

    failed has the stages that broke and touched the tables that need one of these.  A check that breaks does not hold.
    """
    given = {**facts, **evidence._asdict(), "log": log, "facts": facts}

    def row(one):
        broken = []
        result = guarded(broken, "", lambda: one.function(*(given[need] for need in one.needs)))
        holds, found = result or (False, f"the check could not be made, {broken[0][1]}")
        return one.name, holds, found, one.tables

    with Pool() as pool:  # they need nothing of each other
        rows = [pool.start(row, one) for one in CHECKS]
    rows = [row.result() for row in rows]
    rows.append((ALL_PARTS, not failed, failure_text(failed) or "no part failed", ", ".join(touched)))
    return pl.DataFrame(
        rows, schema={"name": pl.String, "ok": pl.Boolean, "found": pl.String, "tables": pl.String}, orient="row"
    )


def add_failures(checks, failed):
    """The checks with more parts that failed after they were made."""
    if not failed:
        return checks
    more, this = failure_text(failed), pl.col("name") == ALL_PARTS
    if ALL_PARTS not in checks["name"]:  # the checks themselves could not be made
        row = pl.DataFrame({"name": [ALL_PARTS], "ok": [False], "found": [more], "tables": ["checks"]})
        return pl.concat([checks, row.select(checks.columns)])
    known = pl.when("ok").then(pl.lit(more)).otherwise(pl.format("{}, {}", "found", pl.lit(more)))
    return checks.with_columns(found=pl.when(this).then(known).otherwise("found"), ok=pl.col("ok") & ~this)


def wrong_rows(table, *rules):
    """How many rows break one of the rules, which are expressions that are true for a wrong row."""
    return table.select(pl.any_horizontal(rule.fill_null(False) for rule in rules).sum()).item() or 0


# ------------------------------------------------------------------------------------------ the tables among themselves


@check("core time adds up", "core_ledger, cluster")
def core_time(cluster, core_ledger, run):
    """The rows of the ledger cover the cores of all connected workers, all the time.

    Otherwise a part of the core time is missing or counted twice, and the shares of all uses are wrong.
    """
    span = pl.col("time").shift(-1).fill_null(run["duration_s"][0]) - pl.col("time")
    connected = cluster.select((pl.col("cores") * span).sum()).item()
    counted = core_ledger.select(((pl.col("end") - pl.col("start")) * pl.col("cores")).sum()).item()
    holds = abs(connected - counted) <= 1e-6 * max(connected, 1.0) + 1e-3
    return holds, f"{counted:.3f} core seconds in the ledger, {connected:.3f} connected"


def most_cores(facts):
    """The most cores of each session that are in use at once.

    It takes long and needs only the ledger, so a parse makes it as soon as that is there.
    """

    def make():
        held = facts["core_ledger"].select("session", "start", "end", "cores").drop_nulls("session")
        units = lambda name: np.rint(held[name].to_numpy() * 1e6).astype(np.int64)
        session, start, end, cores = held["session"].to_numpy(), units("start"), units("end"), units("cores")
        session, _, change = together_by({"cores": [(session, start, cores), (session, end, -cores)]})
        now = pl.DataFrame({"session": session, "now": np.cumsum(change["cores"]) / 1e6})
        return now.group_by("session").agg(pl.col("now").max())

    return make_once(facts, "most cores", make)


@check("no core is used twice", "core_ledger")
def used_twice(sessions, facts):
    """Within a session the cores of all rows never pass its size.

    Otherwise two attempts have the same core, so one of them ended earlier or was at another worker.
    """
    used = most_cores(facts).join(sessions.select("session", "cores"), "session")
    over = wrong_rows(used, pl.col("now") > pl.col("cores") + 1e-3)
    return not over, f"{over} sessions with more cores in use than they have"


@check("the manager counts the same workers", "sessions, core_ledger, cluster")
def same_workers(log, sessions, hello_lines):
    """The manager writes down now and then how many workers it knows, which has to be the number of open sessions.

    Otherwise a worker came or left without a line that says so, or was no worker.  The manager also writes the number
    right before it says that it removed a worker, so the line after it may count too.
    """
    begins, ends = np.sort(hello_lines.to_numpy()), np.sort(sessions["left_line"].drop_nulls().to_numpy())
    said = log.rows("perf_sample", "known")
    lines, known = said["line"].to_numpy(), said["known"].to_numpy()
    here, later = (np.searchsorted(begins, lines) - np.searchsorted(ends, lines + n) for n in (0, 2))
    wrong = int(np.count_nonzero((here != known) & (later != known)))
    return not wrong, f"{wrong} of {len(lines)} counts of the manager differ"


@check("every attempt has one end", "attempts, tasks")
def one_end(attempts):
    """An attempt has an end or is unfinished, and has a reason when it failed and only then.

    Otherwise the attempts by result do not add up to all of them.
    """
    ended, unfinished = pl.col("end").is_not_null(), pl.col("result") == "unfinished"
    failed, reason = pl.col("result") == "failed", pl.col("reason").is_not_null()
    wrong = attempts.select((ended == unfinished).sum() + (failed != reason).sum()).item() or 0
    results = sorted(attempts["result"].value_counts().iter_rows())
    return not wrong, f"{len(attempts)} attempts, " + ", ".join(f"{number} {result}" for result, number in results)


@check("times of an attempt are in order", "attempts")
def times_in_order(attempts):
    """An attempt is ready, sent, begins to run, stops, is finished and ends, one after the other.

    Otherwise a line stands in the wrong place, or the clock of a worker was not understood.
    """
    order = ("ready", "dispatched", "exec_start", "exec_end", "finished", "end")
    wrong = wrong_rows(attempts, *(pl.col(after) < pl.col(before) for before, after in zip(order, order[1:])))
    return not wrong, f"{wrong} attempts out of order"


@check("every attempt has a worker", "attempts, core_ledger")
def has_worker(attempts, sessions):
    """The session of each attempt is in the table of the sessions.

    Otherwise the line with its worker is lost, and nobody knows whose cores it had.
    """
    wrong = len(attempts) - wrong_rows(attempts, pl.col("session").is_in(sessions["session"].implode()))
    return not wrong, f"{wrong} attempts without a known worker"


@check("tasks and attempts agree", "tasks, attempts")
def same_tries(tasks, attempts):
    """Each task has as many attempts as it says, and each attempt has its task."""
    tries = attempts.group_by("task").agg(tries=pl.len())
    both = tasks.select("task", "attempts").join(tries, "task", "full", nulls_equal=True)
    wrong = wrong_rows(both, pl.col("attempts").fill_null(0) != pl.col("tries").fill_null(0))
    return not wrong, f"{wrong} tasks with a different number of attempts"


@check("nothing is negative", "cluster")
def not_negative(cluster):
    """There are never less than no workers, cores or tasks.  Otherwise something ended that never began."""
    names = ("sessions", "cores", "busy_cores", "running", "retrieving", "waiting")
    low = min(cluster[name].min() or 0 for name in names)
    return low >= 0, f"lowest value {low}"


@check("copies end after they start", "replicas, files")
def copies_end(replicas):
    """No copy of a file is gone before it came.  Otherwise its two lines do not belong together."""
    wrong = wrong_rows(replicas, pl.col("end") < pl.col("start"))
    return not wrong, f"{wrong} copies end before they start"


@check("waits add up", "waits")
def waits_add_up(waits):
    """The three parts of a wait, without workers, with all cores in use and with free cores, make up all of it."""
    gap = waits.select((pl.sum_horizontal("empty_s", "full_s", "free_s") - pl.col("seconds")).abs().max()).item() or 0.0
    return gap <= 1e-3, f"largest difference {gap:.6f} s"


# --------------------------------------------------------------------------------------------- the log and the tables


@check("every line is known")
def known_lines(log, run):
    """Every line is one of the messages in grammar/messages.py.

    Otherwise the log is damaged or its TaskVine is newer, and what the line says is not in the tables.
    """
    unknown, cut = run["unknown_lines"][0], run["cut_lines"][0]
    text = f"{unknown} of {run['lines'][0]} lines match no known message"
    for form, lines, first in messages_like(log.events)[:3]:
        text += f', {lines} of them begin{"s" if lines == 1 else ""} like "{form}"'
        text += f", first in line {first}" if first else ""
    if cut:
        text += f", {some(cut, 'line')} at the beginning or the end of a file {'is' if cut == 1 else 'are'} cut"
    return not unknown and cut <= MOST_CUT_LINES, text


@check("the tables have every important line", "tasks, attempts, sessions, transfers, replicas")
def counted_twice(log, tasks, attempts, libraries, counts):
    """The lines that matter most are counted a second time without the messages, see grammar/witness.py.

    Otherwise the scanner or a stage has lost some of them on the way.
    """
    seen = {witness.name: number for witness, number in zip(WITNESSES, log.events.witnesses)}
    pairs = [
        (each.name, seen[each.name], sum(map(log.events.count, each.kinds)))
        for each in WITNESSES
        if each.name != "submitted tasks"
    ]
    if log.alone:
        pairs.append(("submitted tasks", seen["submitted tasks"], counts.get("submitted", 0)))
    pairs.append(("tasks", counts.get("tasks", 0), len(tasks) + libraries["library"].n_unique()))
    pairs.append(("tasks that went to a worker", counts.get("sent", 0), len(attempts) + len(libraries)))
    wrong = [
        f"{count(in_text)} {name} in the text and {count(in_tables)} in the tables"
        for name, in_text, in_tables in pairs
        if in_text != in_tables
    ]
    return not wrong, ", ".join(wrong) or f"{len(pairs)} counts of the text agree"


@check("every message has its end", "tasks, attempts, sessions")
def complete_messages(log, misfits):
    """No message of several lines is cut off, has a text of the wrong length, or gives a field twice.

    Otherwise what stood in the rest of it is missing.
    """
    number = log.events.broken_count
    parts = [
        f"{some(misfits[name].number, 'message')} {words}{misfits[name].where()}"
        for name, words in BROKEN_WORDS.items()
        if name in misfits
    ]
    return not number, ", ".join([f"{number} messages are broken", *parts])


@check("the states of a task follow each other", "tasks, attempts, waits, core_ledger, cluster")
def states_follow(misfits):
    """Each change of the state of a task begins where the last one ended, and is of a kind that TaskVine makes.

    Otherwise a change is missing or stands there twice.  states.py fills the gap, but the times in it are not known.
    """
    broken, new = misfits.get("broken chain"), misfits.get("new change")
    gaps, doubled = broken.more if broken else (0, 0)
    found = f"{gaps} changes do not begin where the last one ended, {doubled} stand there twice"
    found += broken.where() if broken else ""
    if new:
        found += f", {new.number} of a kind that no known version writes{new.where()}"
    return not (broken or new), found


@check("every state and code is known", "tasks, attempts")
def states_and_codes(misfits):
    """The names of states and the numbers of results are those that TaskVine has.

    Otherwise its version is newer or the line is damaged.  The tables have the word of the log.
    """
    parts = [
        f"{some(misfit.number, 'line')} with the {name} {listed(map(str, misfit.more), 5)}{misfit.where()}"
        for name in ("state", "code")
        if (misfit := misfits.get(f"unknown {name}"))
    ]
    return not parts, ", ".join(parts) or "no state and no result code is new"


@check("messages about one task agree", "tasks, attempts")
def messages_agree(unmatched):
    """An attempt has all the messages that belong to one, and each of these messages belongs to an attempt.

    Otherwise a line is lost, and what it says about the attempt is not known.
    """
    parts = [
        f"{some(unmatched[name].number, *words)}{unmatched[name].where()}"
        for name, words in UNMATCHED_WORDS.items()
        if name in unmatched
    ]
    good = "every task that went to a worker has its description, and every one that ended there its result"
    return not parts, ", ".join(parts) or good


@check("every number is possible")
def possible_numbers(misfits):
    """A number that cannot be true is damaged, and the tables have null instead, see impossible() in log.py."""
    wrong = misfits.get("impossible number")
    if not wrong:
        return True, f"{some(0, 'number')} left out"
    return False, f"{some(wrong.number, 'number')} left out, {listed(wrong.more)}{wrong.where()}"


@check("the clock of the log runs on")
def clock_runs_on(misfits):
    """No line has a time far from the lines around it.  One that has counts as written right after the line before."""
    wrong = misfits.get("time apart")
    number, where = (wrong.number, wrong.where()) if wrong else (0, "")
    return not wrong, f"{some(number, 'line')} with a time that does not fit to the lines around{where}"


@check("every message belongs to a run", "tasks, attempts, sessions")
def nothing_outside(misfits):
    """Every line about a task or a worker is of a process that is a manager.

    Otherwise the number of the process is damaged, or another program writes into the log.
    """
    wrong = misfits.get("no run")
    number, where = (wrong.number, wrong.where()) if wrong else (0, "")
    return not wrong, f"{some(number, 'line')} about tasks or workers from a process that is no manager here{where}"
