"""The run as a whole, and what the manager says of itself."""

import polars as pl

MINUTE = 60_000_000


def run(log, connections):
    """The table with one row for the run."""
    ports = log.rows("listening")["port"].to_list() + log.rows("manager_start")["port"].drop_nulls().to_list()
    of_workers = log.words(connections.sort("connected_line")["version"].drop_nulls())
    build = [text for text in (first(log, "built", "text"), first(log, "configuration", "text")) if text]
    more = {
        "utc_offset_s": log.start_offset / 1e6 if log.clock.known else None,
        "timezone": first(log, "timezone", "name"),
        "version": first(log, "version", "version") or next(iter(of_workers), None),
        "build": "\n".join(build) or None,
        "system": first(log, "system", "text"),
        "port": next(iter(ports), None),
    }
    return pl.DataFrame([run_in_short(log) | fields_in_use(log.events) | more], infer_schema_length=None)


def run_in_short(log):
    """What is known of a run without reading its messages."""
    return {
        "pid": log.pid,
        "start_epoch": log.start / 1e6,
        "duration_s": log.length,
        "complete": log.complete,
        "start_seen": log.start_seen,
        "first_line": log.first_line,
        "last_line": log.last_line,
        "clock_jumps": log.clock.changes,
        "lines": log.events.lines,
        "unknown_lines": log.events.unknown_lines,
        "cut_lines": log.events.cut_lines,
        "message_kinds": 0,
        "fields_found": 0,
        "fields_used": 0,
        "fields_repeated": 0,
    }


def first(log, kind, field):
    """The text in the first message of a kind."""
    rows = log.rows(kind)
    return next(iter(log.words(rows[field])), None) if len(rows) else None


def fields_in_use(events):
    """How many kinds of messages and fields the log has, and for how many of these a table has a place.

    The word of a rule about a field begins with "= " when another message says the same, and with "- " when nothing
    needs it, see grammar/messages.py.
    """
    rules = [rule for rule, lines in zip(events.rules, events.rule_lines) if lines]
    uses = [use[:2] for rule in rules for name, use in rule.use.items() if name != "_"]
    return {
        "message_kinds": len({rule.kind for rule in rules}),
        "fields_found": len(uses),
        "fields_used": sum(use not in ("= ", "- ") for use in uses),
        "fields_repeated": sum(use == "= " for use in uses),
    }


def rounds(log):
    """The table of the summaries that a manager and some workers write about their main loop."""
    common = {"time": "t", "rounds": "rounds", "longest_s": "max_us", "step_s": "step_us", "step": "step"}
    manager = log.rows("round_summary").select(session=pl.lit(None, pl.Int32), seconds="seconds", **common)
    worker = log.rows("worker_rounds").select(session="worker", seconds=pl.col("window_us") / 1e6, **common)
    return pl.concat([manager, worker]).sort("time", maintain_order=True)


def source_skips(log):
    """The table of the minutes in which the manager did not use a machine as the source of files, as it wrote."""
    return (
        log.rows("source_skipped")
        .group_by("host", minute=pl.col("t") // MINUTE * MINUTE)
        .agg(times=pl.len().cast(pl.Int64))
        .with_columns(host=log.word("host"))
        .sort("minute", "host")
    )
