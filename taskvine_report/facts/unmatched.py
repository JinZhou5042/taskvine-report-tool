"""Messages about an attempt that have lost the others that belong to them.

An attempt has a change to RUNNING, a description, a change when it is finished, the result of the worker, and "done in"
when the manager took it.  Each function gives the lines that show that one of them is missing.
"""

import polars as pl

from ..arrays import asof
from ..grouped_rows import is_first_row
from .log import Misfit
from .states import READY, RETRIEVED

LAST_LINES = 1000  # at the end of the log, where the lines after a description can be missing
LINES_NAMED = 5  # lines of each kind that are named


def unmatched(log, state_changes, descriptions, raw_attempts, library_runs, library_ids, connections):
    """{name: Misfit} of the messages without the others."""
    changes = state_changes.changes
    found = {
        "no number": tasks_after_a_gap(log, changes),
        "sent again": sent_again_after_success(changes, raw_attempts),
        "no library": calls_without_library(raw_attempts, library_runs),
        "no reason": ends_without_a_reason(raw_attempts),
        "end missing": ends_after_a_missing_one(log, connections),
        "stray end": ends_without_attempt(log, raw_attempts, library_runs, connections),
        "no worker": ends_without_worker(log, connections),
        "no text": sent_without_description(log, raw_attempts, library_runs),
        "no attempt": descriptions_without_attempt(log, descriptions, raw_attempts, library_runs),
        "part missing": descriptions_with_gaps(descriptions),
        "no result": finished_without_result(raw_attempts),
        "stray result": results_without_attempt(log, raw_attempts, library_ids),
    }
    # The manager writes a change of the state behind each of these.  Without one the log ends here, maybe only for now
    last = changes["line"].max() or 0
    found |= {name: found[name].filter(found[name] < last) for name in ("part missing", "stray result")}
    return {
        name: Misfit(len(lines), lines.sort().head(LINES_NAMED).to_list())
        for name, lines in found.items()
        if len(lines)
    }


def tasks_after_a_gap(log, changes):
    """Tasks whose number is not the one after the task before.

    The manager counts them, so the lines of a task in between are lost.  A program can also make it leave numbers out.
    """
    if not log.start_seen:
        return changes["line"].clear()
    first = changes.filter(is_first_row("task"))
    return first.filter(pl.col("task") > pl.col("task").shift(1) + 1)["line"]


def sent_again_after_success(changes, raw_attempts):
    """Tasks that wait again although their attempt went well, for which the manager has no reason."""
    again = changes.filter((pl.col("old") == RETRIEVED) & (pl.col("new") == READY))
    ends = raw_attempts.filter(pl.col("end_line").is_not_null()).select("task", "result", line="end_line")
    return asof(again.select("task", "line"), ends, "task").filter(pl.col("result") == "success")["line"]


def calls_without_library(raw_attempts, library_runs):
    """Function calls that ended at a worker that never had their library."""
    calls = raw_attempts.filter(pl.col("needs_library").is_not_null() & pl.col("finished_line").is_not_null())
    there = library_runs.select("session", needs_library="provides_library")
    return calls.join(there, ["session", "needs_library"], "anti")["dispatched_line"]


def ends_without_a_reason(raw_attempts):
    """Attempts that ended without a result of the worker, and nothing says why."""
    silent = pl.col("finished_line").is_null() & (pl.col("reason") == "unknown")
    return raw_attempts.filter(silent)["end_line"]


def ends_after_a_missing_one(log, connections):
    """The message "done in" with a number of tasks that skips one, since the manager counts them for each worker."""
    ends = log.rows("done_in", "count").drop_nulls("session")
    before = pl.col("count").shift(1).over("session")
    if log.start_seen:
        before = before.fill_null(0)
    return ends.filter(pl.col("count") > before + 1)["line"]


def ends_without_attempt(log, raw_attempts, library_runs, connections):
    """The message "done in" when nothing ended at this worker since the one before."""
    ended = pl.col("finished_line").is_not_null() & pl.col("session").is_not_null()
    ends = pl.concat(
        frame.filter(ended).select("session", line=line)
        for frame, line in ((raw_attempts, "end_line"), (library_runs, "end_line"))
    )
    taken = log.rows("done_in").select("session", "line").join(connections.select("session"), "session", "semi")
    found = asof(taken, ends.with_columns(end_line="line"), "session")
    return found.filter(pl.col("end_line").is_null() | ~pl.col("end_line").is_first_distinct())["line"]


def ends_without_worker(log, connections):
    """The message "done in" about a worker that never connected."""
    ends = log.rows("done_in").drop_nulls("session")
    return ends.join(connections.select("session"), "session", "anti")["line"]


def sent_without_description(log, raw_attempts, library_runs):
    """Tasks that were sent, but the manager did not write what they are.

    When it was not able to send a task, it says so and describes nothing.
    """
    silent = pl.concat(
        frame.filter(pl.col("description_line").is_null()).select("dispatched_line", task=task, line="dispatched_line")
        for frame, task in ((raw_attempts, "task"), (library_runs, "library"))
    )
    unsent = log.rows("task_send_failed", "task").select("task", "line", unsent_line="line")
    found = asof(silent, unsent, "task", strategy="forward")
    return found.filter(pl.col("unsent_line").is_null())["dispatched_line"]


def descriptions_without_attempt(log, descriptions, raw_attempts, library_runs):
    """Descriptions of tasks that were not sent then."""
    used = pl.concat([raw_attempts["description_line"], library_runs["description_line"]]).drop_nulls()
    lines = descriptions["line"].filter(~descriptions["line"].is_in(used.implode()))
    return lines.filter(lines < log.last_line - LAST_LINES)


def descriptions_with_gaps(descriptions):
    """Descriptions without one of the lines that each one has.

    That can also be the number of slots of a library, or the name of the library that the task has at another try.
    """
    gap = pl.any_horizontal(pl.col("command", "category", "cores").is_null())
    no_slots = pl.col("provides_library").is_not_null() & pl.col("slots").is_null()
    calls = descriptions.filter(pl.col("needs_library").is_not_null())["task"].unique()
    no_library = pl.col("needs_library").is_null() & pl.col("task").is_in(calls.implode())
    return descriptions.filter(gap | no_slots | no_library)["line"]


def finished_without_result(raw_attempts):
    """Attempts that the manager counted as finished without a "complete" of the worker."""
    lost = pl.col("finished_line").is_not_null() & pl.col("complete_line").is_null()
    return raw_attempts.filter(lost)["finished_line"]


def results_without_attempt(log, raw_attempts, library_ids):
    """The message "complete" about a task that was not running.

    When the manager itself does not know the task it says so in the next line, and nothing is missing.
    """
    known = pl.concat([raw_attempts["complete_line"], log.rows("unknown_completion", "task")["line"] - 1]).drop_nulls()
    results = log.rows("complete", "task")
    return results.filter(~pl.col("line").is_in(known.implode()), ~pl.col("task").is_in(library_ids.implode()))["line"]
