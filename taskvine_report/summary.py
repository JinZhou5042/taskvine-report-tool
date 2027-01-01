"""The numbers of a run as text for the terminal.  Every number comes from the same metrics as the pages."""

import contextlib
import datetime
import json
import textwrap

import polars as pl

from .failures import BROKEN, error_text
from .formatting import called, count, duration, listed, percent, size, some, took
from .metrics import compute

WIDTH = 110
RESULTS = {
    "success": "succeeded",
    "cancelled": "no result taken",
    "unfinished": "not finished",
    "never sent": "never sent and no result taken",
}


def clock(run, t):
    at = datetime.datetime.fromtimestamp(run["start_epoch"] + t + (run["utc_offset_s"] or 0), datetime.timezone.utc)
    return f"{at:%Y-%m-%d %H:%M:%S}"


def zone(run):
    if run["utc_offset_s"] is None:
        return "time zone not known"
    minutes = round(run["utc_offset_s"] / 60)
    return f"UTC{'-' if minutes < 0 else '+'}{abs(minutes) // 60:02d}:{abs(minutes) % 60:02d}"


def table(rows, right=()):
    """Lines with aligned columns."""
    rows = [[str(c) for c in row] for row in rows]
    widths = [max(len(row[n]) for row in rows) for n in range(len(rows[0]))] if rows else []
    return [
        "  " + "  ".join(c.rjust(w) if n in right else c.ljust(w) for n, (c, w) in enumerate(zip(row, widths))).rstrip()
        for row in rows
    ]


def wrap(text, indent):
    return textwrap.wrap(
        text, WIDTH, initial_indent=indent, subsequent_indent=indent, break_long_words=False, break_on_hyphens=False
    )


@contextlib.contextmanager
def guarded_part(out, name):
    """When a part of the text cannot be made, it says so, and the others are still there."""
    try:
        yield
    except BROKEN as error:
        out.append(f"  The part about {name} could not be made, {error_text(error)}")


def summary(facts, title):
    """The lines for one run."""
    run = facts["run"].row(0, named=True)
    value = lambda name, table="main", **more: compute(facts, name, **more).tables[table]
    checks = facts["checks"]
    out = [title, ""]
    good = "all lines known" if not run["unknown_lines"] else f"{count(run['unknown_lines'])} lines not known"
    if run["cut_lines"]:
        good += f", {some(run['cut_lines'], 'line')} cut at the beginning or the end"
    held = (
        f"all {len(checks)} checks hold"
        if checks["ok"].all()
        else f"{len(checks.filter(~pl.col('ok')))} of {len(checks)} checks do not hold"
    )
    out += table(
        [
            (
                "Started" if run["start_seen"] else "First line",
                f"{clock(run, 0)} {zone(run)}"
                + ("" if run["start_seen"] else ", the start of the manager is not in the log"),
            ),
            (
                "Ended",
                f"{clock(run, run['duration_s'])}, after {duration(run['duration_s'])}"
                + ("" if run["complete"] else ", without an end of the manager in the log"),
            ),
            ("TaskVine", run["version"] or "version not known"),
            ("Log", f"{count(run['lines'])} lines, {good}, {held}"),
        ]
    )
    out += ["", *wrap(facts["outlook"]["headline"][0], "")]

    if not checks["ok"].all():
        out += ["", "CHECKS THAT DO NOT HOLD"]
        for name, found in checks.filter(~pl.col("ok")).select("name", "found").iter_rows():
            out += wrap(f"{name[0].upper()}{name[1:]}. The log gives {found}.", "  ")

    with guarded_part(out, "the findings"):
        if len(facts["insights"]):
            out += ["", "WHAT STANDS OUT"]
            if len(facts["insights"]) > 1:
                out.append("  The same core time can count in several of them, and the shares do not add up.")
            for r in facts["insights"].iter_rows(named=True):
                share = percent(r["share"] or 0, 1)
                cost = f", {share} of the {r['share_of']}" if r["share"] and share not in r["title"] else ""
                out += [
                    f"  {r['rank']}. {r['title']}{cost}",
                    *wrap(" ".join([r["text"], *json.loads(r["details"])]), "     "),
                    f"     See {'line' if len(r['lines']) == 1 else 'lines'} {listed(map(str, r['lines']))}",
                ]

    with guarded_part(out, "the core time"):
        idle = value("core_time").row(by_predicate=pl.col("use") == "idle", named=True)
        time = {r["state"]: r["core_s"] for r in value("core_states", "time").iter_rows(named=True)}
        total = sum(time.values())
        out += ["", f"CORE TIME, {count(total) if total >= 10 or not total else format(total, '.2g')} core seconds"]
        rows = [
            (called("core_states", state), percent(used, total), "█" * round(40 * used / total) if total else "")
            for state, used in time.items()
            if used or state in ("success", "failed", "idle")
        ]
        out += table(rows, right=(1,))
        if idle["core_s"]:
            out.append(
                f"  The tasks that waited at the same time asked for {percent(idle['queued_core_s'], idle['core_s'])} "
                "of the idle cores."
            )

    with guarded_part(out, "the tasks"):
        tasks = facts["tasks"].filter(pl.col("kind") == "workflow")
        attempts, again = (facts["attempts"].filter(pl.col("kind") == kind) for kind in ("workflow", "recovery"))
        failed = attempts.filter(pl.col("result") == "failed")
        recovered = value("recovery").select(pl.col("tasks", "done", "failed").sum()).row(0)
        out += ["", "TASKS"]
        rows = [
            (
                "tasks",
                count(len(tasks)),
                ", ".join(
                    f"{count(n)} {RESULTS.get(result, result)}"
                    for result, n in tasks.with_columns(
                        result=pl.when((pl.col("result") == "cancelled") & (pl.col("attempts") == 0))
                        .then(pl.lit("never sent"))
                        .otherwise("result")
                    )
                    .group_by("result")
                    .len()
                    .sort("len", "result", descending=[True, False])
                    .iter_rows()
                ),
            ),
            (
                "attempts",
                count(len(attempts)),
                f"{count(len(failed))} without success, {percent(len(failed), len(attempts))}",
            ),
        ]
        if len(failed):
            rows.append(
                (
                    "reasons",
                    "",
                    ", ".join(
                        f"{called('attempts_ended', reason)} {count(n)}"
                        for reason, n in failed.group_by("reason")
                        .len()
                        .sort("len", "reason", descending=[True, False])
                        .iter_rows()
                    ),
                )
            )
        if recovered[0]:
            rows.append(
                (
                    "recovery tasks",
                    count(recovered[0]),
                    (
                        f"{count(recovered[1])} succeeded, {count(len(again))} attempts, "
                        f"{count(recovered[2])} without success"
                    ),
                )
            )
        marks = value("progress", "marks")
        rows.append(
            (
                "succeeded after",
                "",
                ", ".join(
                    f"{percent(share, 1)} {duration(t) if t is not None else 'never'}" for share, t in marks.iter_rows()
                ),
            )
        )
        out += table(rows, right=(1,))
        phases = [r for r in value("phases").iter_rows(named=True) if r["n"]]
        if phases:
            out += [
                "",
                *table(
                    [("time spent", "median", "90%", "99%", "longest")]
                    + [(r["phase"], *(took(r[c]) for c in ("p50", "p90", "p99", "max"))) for r in phases],
                    right=(1, 2, 3, 4),
                ),
            ]
        states = [
            (called("wait_states", r["state"]), percent(r["share"], 1))
            for r in value("wait_states").iter_rows(named=True)
            if r["seconds"] and r["share"] >= 0.001
        ]
        if states:
            out += ["", "  While tasks were waiting", *table(states, right=(1,))]

    with guarded_part(out, "the workers"):
        sessions = facts["sessions"]
        out += ["", "WORKERS"]
        left = (
            sessions.filter(pl.col("left").is_not_null())
            .group_by("left_reason")
            .len()
            .sort("len", "left_reason", descending=[True, False])
        )
        unused = len(value("lifetimes").filter(~pl.col("used")))
        busy = value("workers_connected")["high"].max() or 0
        rows = [
            (
                "workers",
                count(len(facts["workers"])),
                f"on {some(sessions['host'].n_unique(), 'machine')}, at most {count(busy)} at a time",
            ),
            ("connections", count(len(sessions)), f"{count(unused)} never got a task"),
            (
                "left",
                count(left["len"].sum()),
                ", ".join(f"{called('joins_leaves', reason)} {count(n)}" for reason, n in left.iter_rows()),
            ),
            ("still connected", count(sessions["left"].null_count()), "when the log ended"),
        ]
        if len(sessions):
            rows.append(("first worker", "", f"after {duration(sessions['connected'].min())}"))
        libraries = value("libraries")
        if len(libraries):
            rows.append(
                (
                    "libraries",
                    count(libraries["sent"].sum()),
                    f"sent, {count(libraries['started'].sum())} started, {count(libraries['calls'].sum())} calls",
                )
            )
        out += table(rows, right=(1,))

    with guarded_part(out, "the data"):
        routes = value("routes")
        if len(routes):
            out += [
                "",
                "DATA",
                *table(
                    [("route", "for", "transfers", "failed", "size")]
                    + [
                        (r["route"], r["purpose"], count(r["transfers"]), count(r["failed"]), size(r["bytes"]))
                        for r in routes.iter_rows(named=True)
                    ],
                    right=(2, 3, 4),
                ),
            ]
            errors = (
                value("peer_transfers", "errors")
                .group_by("cause")
                .agg(pl.col("transfers").sum())
                .sort("transfers", "cause", descending=[True, False])
            )
            if len(errors):
                out.append(
                    "  Failed between workers, "
                    + ", ".join(f"{cause} {count(n)}" for cause, n in errors.iter_rows())
                    + "."
                )

    with guarded_part(out, "the last steps"):
        path = facts["critical_path"].with_columns(seconds=pl.col("end") - pl.col("start"))
        length = run["duration_s"]
        out += ["", "THE CHAIN OF STEPS BEFORE THE END"]
        parts = (
            path.group_by("what")
            .agg(pl.col("seconds").sum())
            .filter(pl.col("seconds") > 0)
            .sort("seconds", "what", descending=[True, False])
        )
        out += table(
            [(called("last_steps", what), duration(s), percent(s, length)) for what, s in parts.iter_rows()],
            right=(1, 2),
        )
        long = path.filter(pl.col("task").is_not_null() & (pl.col("seconds") >= 0.05 * length)).sort("start")
        if 0 < len(long) <= 12:
            out += [
                "",
                "  The long steps, in the order of time",
                *table(
                    [
                        (
                            f"at {duration(r['start'])}",
                            duration(r["seconds"]),
                            f"task {r['task']}",
                            called("last_steps", r["what"])
                            + (f", {called('wait_states', r['state'])}" if r["state"] else ""),
                        )
                        for r in long.iter_rows(named=True)
                    ],
                    right=(1,),
                ),
            ]
    return out
