"""All stages that make the fact tables of a run, and the final form of each table.

Order comes from line numbers, never from time.  A stage with the name of a table in schema.py makes this table.
Between the stages times are whole microseconds since the start of the manager, a session has its number in the log, and
a text can be the number of a word of the log.  A table may have more columns than the schema says.  Stages take each
other's results in this form, and only the final one has seconds, sessions from 0 on, and all texts.
"""

import numpy as np
import polars as pl

from ..arrays import NONE, find, numbers, or_null, place_of
from ..stages import MISSING, Plan, Stage
from . import (
    attempts,
    checks,
    files,
    ledger,
    libraries,
    manager,
    misfits,
    notices,
    replicas,
    sessions,
    states,
    stays,
    tasks,
    transfers,
    unmatched,
    waits,
    worker_clocks,
)
from .schema import BESIDE, TABLES, empty, finish

STAGES = (  # their parameters say in which order they run
    states.state_changes,
    stays.stays,
    stays.descriptions,
    sessions.resources,
    sessions.connections,
    sessions.heartbeats,
    sessions.sessions,
    sessions.workers,
    libraries.library_ids,
    libraries.library_runs,
    libraries.libraries,
    attempts.recoveries,
    attempts.reason_notes,
    attempts.raw_attempts,
    worker_clocks.clock_errors,
    worker_clocks.timed_attempts,
    attempts.attempts,
    tasks.task_results,
    tasks.tasks,
    files.file_messages,
    transfers.worker_addresses,
    transfers.transfer_ports,
    transfers.fetches,
    transfers.transfers,
    replicas.replicas,
    files.task_files,
    files.copies_of_files,
    files.readers,
    files.files,
    waits.queue,
    waits.waits,
    ledger.core_holds,
    ledger.session_loads,
    ledger.free_cores,
    ledger.cluster_loads,
    ledger.cluster,
    ledger.core_ledger,
    manager.run,
    manager.rounds,
    manager.source_skips,
    misfits.impossible_numbers,
    misfits.misfits,
    unmatched.unmatched,
    notices.notices,
    checks.evidence,
)
FINAL = "final "  # before the name of a table, the stage that gives it its final form


def final(table):
    """The stage that turns the result of another one into the final form of a table."""
    columns, sessions = TABLES[table][1], session_columns(table)

    def work(log, **needs):
        frame = needs[table]
        frame = frame.select([name for name in columns if name in frame.columns])
        words = [name for name, dtype in frame.schema.items() if columns[name][0] == "text" and dtype == pl.Int32]
        frame = finish(table, frame.with_columns(log.word(name) for name in words))
        return with_own_numbers(frame, sessions, needs["connections"]["session"]) if sessions else frame

    return Stage(FINAL + table, work, ("log", table, "connections") if sessions else ("log", table), {})


def session_columns(table):
    """The columns of a table that have the number of a session."""
    return [
        name
        for name, (_, about) in TABLES[table][1].items()
        if name == "session" or about.startswith("sessions.session")
    ]


def with_own_numbers(frame, columns, known):
    """Gives the sessions of a run the numbers from 0 on.

    The log counts all connections, also those of an earlier manager and those that never said what they are.
    """
    place = place_of(known.to_numpy())
    for name in columns:
        found = find(place, numbers(frame[name]))
        frame = frame.with_columns(or_null(np.where(found < 0, NONE, found)).cast(frame.schema[name]).alias(name))
    return frame


MADE_LATER = ("checks", "critical_path", "insights", "outlook")  # tables that are made from the others
PLAN = Plan([*map(Stage.of, STAGES), *(final(name) for name in TABLES if name not in MADE_LATER)], given=["log"])


def without_checks(log, arrived=lambda name, frame: None):
    """All fact tables of a run but the checks, and a function that makes these from the tables.

    Other work need not wait for the checks.  arrived gets each table with its name as soon as it is there.
    """
    facts, found = {}, [checks.Evidence()]

    def done(name, result):
        if name == "evidence" and result is not MISSING:
            found[0] = result
        elif name.startswith(FINAL):
            table = name.removeprefix(FINAL)
            missing = result is MISSING or (table == "run" and not len(result))
            facts[table] = without_result(log, table) if missing else result
            arrived(table, facts[table])

    failed = PLAN.run({"log": log}, done)
    facts = {name: facts[name] for name in TABLES if name in facts}
    broken = {name for name, _ in failed}
    touched = {name.removeprefix(FINAL) for name in broken | PLAN.after(broken)}
    touched = [name for name in facts if name in touched]
    return facts, lambda facts: finish("checks", checks.make_checks(facts, log, found[0], failed, touched))


def without_result(log, table):
    """What stands in the place of a table that could not be made, which is no row or for the run a short one."""
    if table != "run":
        return empty(table)
    known = manager.run_in_short(log)
    return finish("run", pl.DataFrame([{name: known.get(name) for name in TABLES["run"][1]}]))


def build(log):
    """All fact tables of a run, made from the debug log alone, so the one of the performance log is empty."""
    facts, make_checks = without_checks(log)
    return {**facts, "checks": make_checks(facts), **{name: empty(name) for name in BESIDE}}
