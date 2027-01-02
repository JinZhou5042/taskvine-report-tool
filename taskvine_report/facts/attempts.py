"""The attempts of the tasks, one for each time that a task was sent to a worker."""

import polars as pl

from ..arrays import asof
from ..grouped_rows import running_sum
from .libraries import NO_LIBRARIES
from .states import READY, RETRIEVED
from .stays import with_description

DESCRIBED = (  # what the manager writes about a task when it sends it
    "category",
    "command",
    "needs_library",
    "cores",
    "memory",
    "disk",
    "gpus",
    "slots",
    "end_time",
    "wall_time",
)
REPORTED = ("result_code", "exit_code", "stdout_bytes", "exec_start", "exec_end", "sandbox", "complete_line")
CODES = {  # the results in vine_result_t of TaskVine, and 0 for a task that ended well
    1: "input missing",
    2: "output missing",
    4: "stdout missing",
    8: "signal",
    16: "resource limit",
    24: "end time",
    32: "unknown",
    40: "forsaken",
    48: "retries used up",
    56: "wall time",
    64: "monitor error",
    72: "output transfer",
    80: "fixed location",
    88: "cancelled",
    96: "library exit",
    104: "sandbox full",
    112: "library missing",
}
UNKNOWN, GIVEN_BACK, CANCELLED = 32, 40, 88
MONITOR_LIMIT, MONITOR_END_TIME = 2, 3  # exit codes of the resource monitor
REASON_MESSAGES = {  # the kinds of messages in which the manager says why a task failed
    "reason_end_time": "end time",
    "reason_no_library": "library missing",
    "reason_too_many_slots": "library missing",
    "reason_input_missing": "input missing",
    "reason_retries": "retries used up",
    "reason_fixed_location": "fixed location",
    "stdout_cut": "stdout missing",
    "reason_exhausted": "resource limit",
    "reason_sandbox": "sandbox full",
    "reason_slow": "too slow",
    "reason_input_lost": "input lost",
    "lost_worker_try": "worker lost",
}
LAST_LINES = 5  # at the end of the log, where the message about a result that was taken can be missing


def recoveries(log):
    """The tasks that make a lost file again, from "Submitted recovery task 7 (...) to re-create ... file temp-x"."""
    return log.rows("recovery").select("task", recovers="file").unique("task", keep="first")


def reason_notes(log):
    """What the manager wrote about the reason why a task failed, from the messages in REASON_MESSAGES."""
    limits = lambda kind: pl.col("limits") if kind == "reason_exhausted" else pl.lit(None, pl.Int32)
    return pl.concat(
        log.rows(kind).select("task", "line", note=pl.lit(reason), limits=limits(kind), note_line="line")
        for kind, reason in REASON_MESSAGES.items()
    )


def raw_attempts(
    log,
    stays,
    descriptions,
    library_ids,
    recoveries,
    reason_notes,
    connections,
    resources,
    state_changes,
    library_runs=NO_LIBRARIES,
):
    """Every attempt with how it ended, in the order in which they were sent.

    The times when it ran are still those that the worker wrote, see worker_clocks.py.
    """
    attempts = numbered_tries(stays, library_ids, recoveries)
    attempts = with_description(attempts, descriptions, "described_before", *DESCRIBED)
    attempts = with_cores_of_library(attempts, library_runs)
    attempts = with_words_of_task(attempts)
    attempts = with_report_of_worker(attempts, log)
    attempts = with_word_of_manager(attempts, log, reason_notes)
    attempts = with_lost_output(attempts, log)
    attempts = with_unsent_input(attempts, log)
    attempts = with_result_not_taken(attempts, log, library_runs)
    attempts = with_result(attempts, watched=len(log.rows("monitor_found")) > 0)
    attempts = with_lost_state(attempts, log)
    attempts = with_detail(attempts, log, connections, state_changes)
    return with_first_sign(attempts, log, resources)


def attempts(timed_attempts):
    """The table of the attempts."""
    return timed_attempts.rename({"memory": "memory_mb", "disk": "disk_mb", "sandbox": "sandbox_mb"})


# ------------------------------------------------------------------------------- what the log says of an attempt


def numbered_tries(stays, library_ids, recoveries):
    """The stays that are no library, each with its number, and with 1 for the first try of its task."""
    mine = stays.filter(~pl.col("task").is_in(library_ids.implode()))
    # The stays of a task stand together
    mine = mine.with_columns(one=pl.lit(1, pl.Int64)).with_columns(running_sum("task", "one").alias("try")).drop("one")
    recovers = pl.col("task").is_in(recoveries["task"].implode())
    return mine.sort("dispatched_line", maintain_order=True).with_columns(
        attempt=pl.int_range(pl.len()),
        kind=pl.when(recovers).then(pl.lit("recovery")).otherwise(pl.lit("workflow")),
    )


def with_words_of_task(attempts):
    """The category, command and library of a task are the same in each attempt.

    When sending fails at the start, this attempt has no description, but an earlier one can have it.
    """
    names = ("category", "command", "needs_library")
    again = attempts.filter(pl.col("description_line").is_null() & (pl.col("try") > 1)).select("task").unique()
    if again.is_empty():
        return attempts
    known = attempts.join(again, "task", "semi").filter(pl.col("description_line").is_not_null())
    known = known.unique("task", keep="last", maintain_order=True).select(
        "task", *(pl.col(n).alias(f"{n}_") for n in names)
    )
    missing = pl.col("description_line").is_null()
    return (
        attempts.join(known, "task", "left", maintain_order="left")
        .with_columns(pl.when(missing).then(f"{name}_").otherwise(name).alias(name) for name in names)
        .drop(f"{name}_" for name in names)
    )


def with_cores_of_library(attempts, library_runs):
    """A function call says "cores 0".  It holds its share of the library that runs it."""
    shares = library_runs.select(
        "session", line="dispatched_line", needs_library="provides_library", share=pl.col("cores") / pl.col("slots")
    )
    found = asof(attempts.with_columns(line="dispatched_line"), shares, ["session", "needs_library"])
    is_call = pl.col("needs_library").is_not_null() & (pl.col("cores").fill_null(0) == 0)
    share = pl.col("share") * pl.col("slots").fill_null(1).clip(1)
    cores = pl.when(is_call).then(share).otherwise("cores").fill_null(0.0)
    return found.with_columns(cores=cores).drop("line", "share")


def with_report_of_worker(attempts, log):
    """The last "complete" of the worker about the task before the manager counted it as finished."""
    reports = log.rows("complete").rename({"result": "result_code"}).with_columns(complete_line="line")
    before = attempts.with_columns(line=pl.col("finished_line").fill_null(0))
    return latest(before, reports.select("task", "line", *REPORTED), "complete_line")


def with_word_of_manager(attempts, log, reason_notes):
    """What the manager wrote about the reason until the end, and whether it said "kill" to the worker."""
    attempts = until_the_end(attempts, log)
    kills = log.rows("kill", "task").select("task", "line", kill_line="line")
    noted = latest(attempts, reason_notes, "note_line")
    found = latest(noted.with_columns(line=attempts["line"]), kills, "kill_line")
    return found.with_columns(killed=pl.col("kill_line").is_not_null())


def with_lost_output(attempts, log):
    """An output that did not come back belongs to the attempt at this worker whose end is written next.

    The worker had no such file ("could not access requested file"), or the manager was not able to store it ("failed
    to return output"), or a temporary file was never reported ("Failed to receive output from worker").
    """
    worker = pl.coalesce("worker", "session")
    errors = pl.concat(
        log.rows(kind).select("line", session=worker, kind=pl.lit(kind), error_line="line")
        for kind in ("get_unreadable", "get_failed", "lost_output")
    )
    ends = attempts.filter(pl.col("end_line").is_not_null())
    lost = asof(
        errors, ends.select("session", "attempt", "finished_line", line="end_line"), "session", strategy="forward"
    ).filter(pl.col("error_line") > pl.col("finished_line"))
    not_stored = (pl.col("kind") == "get_failed").any() & ~(pl.col("kind") == "get_unreadable").any()
    lost = lost.group_by("attempt").agg(
        lost_output=pl.when(not_stored).then(pl.lit("output transfer")).otherwise(pl.lit("output missing"))
    )
    return attempts.join(lost, "attempt", "left", maintain_order="left")


def with_unsent_input(attempts, log):
    """Whether the manager wrote "Failed to send task", so that the task ended without having been at the worker.

    Such an attempt has no description, so this line has the worker that it was meant for.
    """
    unsent = log.rows("task_send_failed", "task", "worker").select(
        "task", "line", unsent_line="line", unsent_to="worker"
    )
    found = latest(until_the_end(attempts, log), unsent, "unsent_line")
    return found.with_columns(not_sent=pl.col("unsent_line").is_not_null(), session=pl.coalesce("session", "unsent_to"))


def with_result_not_taken(attempts, log, library_runs):
    """Whether the program took the task back after it was finished.

    After the manager took a result it writes "done in" about the worker, and without this line it did not.  An old
    version never writes it, and at the end of the log it can be missing.
    """
    ends = pl.concat(
        [
            attempts.select("session", "attempt", line="end_line"),
            library_runs.select("session", attempt=pl.lit(None, pl.Int64), line="ended_line"),
        ]
    ).filter(pl.col("line").is_not_null())
    taken = asof(log.rows("done_in").select("session", "line"), ends, "session")["attempt"].drop_nulls().unique()
    return attempts.with_columns(
        not_taken=~pl.col("attempt").is_in(taken.implode())
        & pl.col("session").is_not_null()
        & (pl.col("end_line") < log.last_line - LAST_LINES)
        & pl.lit(len(taken) > 0)
    )


def until_the_end(attempts, log):
    """With the line of the end of each attempt, which is the last one of the run for one that is open."""
    return attempts.with_columns(line=pl.coalesce("end_line", pl.lit(log.last_line)))


def latest(attempts, messages, at):
    """The last message about the task of each attempt up to its line.

    A message from before the attempt was sent is about an earlier one, so its values are null, also the line at.
    """
    found = asof(attempts, messages, "task").drop("line")
    names = [name for name in messages.columns if name not in ("task", "line")]
    return found.with_columns(pl.when(pl.col(at) > pl.col("dispatched_line")).then(name).alias(name) for name in names)


# ------------------------------------------------------------------------------------------ how it ended, and why


def endings(watched):
    """How an attempt ended, as cases (when, result, reason) of which the first one that fits holds.

    watched says whether the resource monitor ran the tasks, for which two exit codes have a meaning of their own.
    """
    finished, end = pl.col("finished_line").is_not_null(), pl.col("end_state")
    not_sent, killed, note = pl.col("not_sent"), pl.col("killed"), pl.col("note")
    code, exit_code = pl.col("result_code").fill_null(UNKNOWN), pl.col("exit_code")
    return [
        # The log ends before the attempt does
        (end.is_null(), "unfinished", None),
        # The worker says that it was taken back
        (code == CANCELLED, "cancelled", None),
        # It never got to its worker, and the task waits again
        (~finished & (end == READY) & not_sent, "failed", pl.coalesce(note, pl.lit("send failed"))),
        # The task waits again without a word of its worker, which is what happens when a worker is lost
        (~finished & (end == READY), "failed", pl.coalesce(note, pl.lit("worker lost"))),
        # It never got to its worker, and the task ended with that
        (~finished & not_sent, "failed", "input missing"),
        # The manager stopped it and wrote no reason, so the program took it back
        (~finished & killed & note.is_null(), "cancelled", None),
        # It ended without a word of its worker in another way
        (~finished, "failed", pl.coalesce(note, pl.lit("unknown"))),
        # It was finished, but the program took it back before it had the result
        ((end == RETRIEVED) & pl.col("not_taken"), "cancelled", None),
        # The manager wrote a reason, which says more than the code of the worker
        (note.is_not_null(), "failed", note),
        # The worker gives a code for the reason, or its answer is missing
        (code != 0, "failed", code.replace_strict(CODES, default="unknown", return_dtype=pl.String)),
        # All was well at the worker, but the task waits again
        (end == READY, "failed", "output not fetched"),
        # The manager did not get one of its files
        (pl.col("lost_output").is_not_null(), "failed", pl.col("lost_output")),
        # The resource monitor stopped the command
        (pl.lit(watched) & (exit_code == MONITOR_LIMIT), "failed", "resource limit"),
        (pl.lit(watched) & (exit_code == MONITOR_END_TIME), "failed", "end time"),
        # The command itself failed
        (exit_code != 0, "failed", "exit code"),
        (pl.lit(True), "success", None),
    ]


def with_result(attempts, watched):
    """The result and the reason of each attempt, as endings says."""
    result = reason = pl.when(pl.lit(False)).then(pl.lit(None, pl.String))
    for case, how, why in endings(watched):
        result = result.when(case).then(pl.lit(how))
        reason = reason.when(case).then(why if isinstance(why, pl.Expr) else pl.lit(why, pl.String))
    return attempts.with_columns(result=result, reason=reason)


def with_lost_state(attempts, log):
    """With a reason of its own where the program made the manager forget what a worker had, which stayed connected."""
    wiped = log.rows("state_lost", "worker").drop_nulls("worker").select(session="worker", wiped_line="line")
    if wiped.is_empty():
        return attempts.with_columns(wiped_line=pl.lit(None, pl.Int64))
    during = (pl.col("wiped_line") > pl.col("dispatched_line")) & (pl.col("wiped_line") < pl.col("end_line"))
    lost = attempts.filter(pl.col("reason") == "worker lost").select(
        "attempt", "session", "dispatched_line", "end_line"
    )
    lines = lost.join(wiped, "session").filter(during).group_by("attempt").agg(pl.col("wiped_line").max())
    attempts = attempts.join(lines, "attempt", "left", maintain_order="left")
    here = pl.col("wiped_line").is_not_null()
    return attempts.with_columns(reason=pl.when(here).then(pl.lit("worker lost its state")).otherwise("reason"))


def with_detail(attempts, log, connections, state_changes):
    """More words about the reason, and the line that says it."""
    left = connections.select("session", "left_reason", "left", left_reason_line="reason_line")
    attempts = attempts.join(left, "session", "left", maintain_order="left")
    with_worker = pl.col("reason") == "worker lost"
    line = pl.coalesce("wiped_line", "note_line", "unsent_line", "complete_line", "end_line")
    line = pl.when(with_worker).then(pl.coalesce("left_reason_line", "end_line")).otherwise(line)
    detail = pl.when(with_worker).then("left_reason").otherwise(log.word("limits"))
    # A code or a state that nobody knows stands there as the log says it
    detail = pl.when(is_new_code()).then(pl.format("result code {}", "result_code")).otherwise(detail)
    if len(state_changes.unknown):
        states = state_changes.unknown.with_columns(state_line="line")
        attempts = latest(until_the_end(attempts, log), states, "state_line")
        detail = pl.when(pl.col("state").is_not_null()).then(pl.format("state {}", "state")).otherwise(detail)
    return attempts.with_columns(
        detail=detail,
        reason_line=pl.when(pl.col("reason").is_not_null()).then(line),
        # The worker fills in a 1 for a task that it gives back.  Nothing finished then, and there is no result to
        # wait for
        exit_code=pl.when(pl.col("result_code") != GIVEN_BACK).then("exit_code"),
        finished=pl.when(pl.col("result_code").ne_missing(GIVEN_BACK)).then("finished"),
    )


def is_new_code():
    return pl.col("result_code").is_not_null() & ~pl.col("result_code").is_in([0, *CODES])


def with_first_sign(attempts, log, resources):
    """When a worker first said that it has the task.

    It writes the number of the last task that it got as "tag" below its resources.
    """
    tags = resources.select("session", "line", seen_at_worker="t", task="tag", seen_line="line").filter(
        pl.col("task") != pl.col("task").shift(1).over("session").fill_null(-1)
    )
    sent = attempts.select("attempt", "session", "task", "end_line", line="dispatched_line")
    seen = asof(sent, tags, ["session", "task"], strategy="forward")
    in_time = pl.col("seen_line") <= pl.col("end_line").fill_null(log.last_line)
    return attempts.join(
        seen.filter(in_time).select("attempt", "seen_at_worker"), "attempt", "left", maintain_order="left"
    )
