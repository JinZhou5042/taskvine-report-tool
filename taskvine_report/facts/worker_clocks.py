"""The clock of each worker against the clock of the manager.

A worker starts a task after it was sent and ends it before the manager hears of it.  Where the times of the worker
break this rule, its clock is off by at least that much.
"""

import polars as pl

from .manager_clock import EVER_SET

NOISE = 20_000  # the log rounds its time stamps down to 10 ms, twice that is allowed
GIVEN_BACK = 40  # the result of a task that did not run
NO_ERRORS = pl.DataFrame(schema={"session": pl.Int32, "clock_error": pl.Int64})


def times_of_worker(log, raw_attempts):
    """When each attempt ran by the clock of its worker, since the start of the manager."""
    start, end = pl.col("exec_start"), pl.col("exec_end")
    ran = (start > EVER_SET) & (end >= start) & (pl.col("result_code") != GIVEN_BACK)
    return raw_attempts.with_columns(pl.when(ran).then(time - log.start) for time in (start, end))


def clock_errors(log, connections, raw_attempts):
    """By how much the clock of each worker is ahead, or behind with a number below 0, and 0 where nothing shows it."""
    ran = times_of_worker(log, raw_attempts).filter(pl.col("exec_end").is_not_null())
    cached = log.rows("cache_update").filter(pl.col("start_us") > EVER_SET)
    # The error is at least low, since the manager heard later of what the worker did, and at most high
    limits = pl.concat(
        [
            ran.select(
                "session",
                low=pl.col("exec_end") - pl.col("finished"),
                high=pl.col("exec_start") - pl.col("dispatched"),
            ),
            cached.select(
                "session",
                low=pl.col("start_us") + pl.col("transfer_us") - log.start - pl.col("t"),
                high=pl.lit(None, pl.Int64),
            ),
        ]
    )
    limits = (
        without_contradictions(limits)
        .group_by("session")
        .agg(low=pl.col("low").max() - NOISE, high=pl.col("high").min() + NOISE)
    )
    error = pl.when(pl.col("low") > 0).then("low").when(pl.col("high") < 0).then("high").otherwise(0)
    found = connections.select("session").join(limits.select("session", clock_error=error), "session", "left")
    return found.with_columns(pl.col("clock_error").fill_null(0))


def without_contradictions(limits):
    """Without the times that contradict themselves or the other ones of the same worker, which are damaged."""
    wrong = limits["low"] > limits["high"] + 2 * NOISE
    if wrong.any():
        limits = limits.filter(~wrong.fill_null(False))
    of_file = pl.col("high").is_null()
    most = limits.group_by("session").agg(
        low=pl.col("low").filter(of_file).max(), most=pl.col("high").min() + 2 * NOISE
    )
    if not (most["low"] > most["most"]).any():
        return limits
    return (
        limits.join(most.select("session", "most"), "session", "left")
        .filter(~of_file | (pl.col("low") <= pl.col("most")).fill_null(True))
        .drop("most")
    )


def timed_attempts(log, raw_attempts, clock_errors=NO_ERRORS):
    """The attempts with the times when they ran by the clock of the manager, which are null without clock_errors.

    A worker cannot have started a task before it was sent nor ended it after the manager heard of that.  The manager
    rounds its times down to 10 ms, so a run that ends a little too late is moved and not cut.  ran_s has what the
    worker measured, also where there is no room for all of it.
    """
    attempts = times_of_worker(log, raw_attempts).join(clock_errors, "session", "left", maintain_order="left")
    ran = pl.col("exec_end") - pl.col("exec_start")
    start = pl.min_horizontal(pl.col("exec_start") - pl.col("clock_error"), pl.col("finished") - ran)
    start = pl.when(pl.col("exec_start").is_not_null()).then(pl.max_horizontal(start, "dispatched"))
    attempts = attempts.with_columns(ran_s=ran, exec_start=start)
    end = pl.when(pl.col("ran_s").is_not_null()).then(
        pl.min_horizontal(pl.col("exec_start") + pl.col("ran_s"), "finished")
    )
    return attempts.with_columns(exec_end=end).drop("clock_error")
