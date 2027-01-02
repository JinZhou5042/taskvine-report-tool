"""The lines of the log that are worth to be read as they are."""

import polars as pl

from .files import broken_files
from .log import with_answer

LINES_READ = 2000  # lines read again for each kind of notice
MOST_ALIKE = 10  # notices of a kind that say the same but for their numbers
HEADER = r"^\d{4}/\d\d/\d\d [\d:.]+ [^\n]*?\[\d+\]\w*: "
SCHEMA = {
    "line": pl.Int64,
    "t": pl.Int64,
    "session": pl.Int32,
    "task": pl.Int64,
    "kind": pl.String,
    "count": pl.Int64,
}


def notices(log, misfits):
    """The table of the warnings, the errors, the unknown lines, and the lines that do not fit together."""
    rules = [rule for rule in log.events.rules if any("notices." in use for use in rule.use.values())]
    found = [pl.DataFrame(schema=SCHEMA)]
    for kind in sorted({rule.kind for rule in rules}):
        rows = reasons_without_transfer(log) if kind == "invalidated" else log.rows(kind)
        found.append(notices_of(kind, rows))
    mine = lambda lines: [line for line in lines if log.first_line <= line <= log.last_line]
    unknown = mine(line for line, _, _ in log.events.unknown)
    found.append(notices_without_text("unknown", unknown, log.events.unknown_lines))
    for kind, misfit in misfits.items():
        if kind != "new change":  # such a line says what it means, only no version is known that writes it
            found.append(notices_without_text(kind, mine(misfit.lines[:LINES_READ]), misfit.number))
    return with_text(log, pl.concat(found)).rename({"t": "time"})


def notices_of(kind, rows):
    """The first messages of a kind, with the worker and the task that they name."""
    session = pl.col("worker") if "worker" in rows.columns else pl.col("session")
    task = pl.col("task") if "task" in rows.columns else pl.lit(None, pl.Int64)
    count = pl.lit(len(rows), pl.Int64)
    return rows.head(LINES_READ).select("line", "t", session=session, task=task, kind=pl.lit(kind), count=count)


def notices_without_text(kind, lines, number):
    """Notices of which nothing but the line is known."""
    rows = pl.DataFrame({"line": lines}, schema={"line": pl.Int64})
    empty = {name: pl.lit(None, dtype) for name, dtype in SCHEMA.items() if name in ("t", "session", "task")}
    return rows.select("line", **empty, kind=pl.lit(kind), count=pl.lit(number, pl.Int64))


def reasons_without_transfer(log):
    """Why a worker gave up a cached file, where no transfer has this text as its error."""
    reasons = log.rows("invalidated")
    broken = broken_files(log).select("session", "line", "t", "transfer")
    of_transfers = with_answer(broken, reasons.select("session", "line", "t")).drop_nulls("transfer")
    return reasons.join(of_transfers.select(line="end_line"), "line", "anti", maintain_order="left")


def with_text(log, notices):
    """The notices in the order of the log with the text of their lines, of each kind a few that say the same."""
    text = pl.Series([log.events.text(line)[0] for line in notices["line"]], dtype=pl.String)
    without_numbers = pl.col("text").str.replace_all(r"\d+", "0")
    alike = pl.int_range(pl.len()).over("kind", without_numbers)
    return (
        notices.with_columns(text=text.str.replace(HEADER, ""))
        .filter((alike < MOST_ALIKE) | (pl.col("kind") == "unknown"))
        .sort("line", maintain_order=True)
    )
