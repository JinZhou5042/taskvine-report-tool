"""What stands out in a run.  derive() adds the critical path and the findings to the fact tables."""

import functools
import json
import re

import polars as pl

from ..cache import CachedTables
from ..facts.checks import add_failures
from ..facts.schema import REASONS, empty, finish
from ..failures import guarded
from ..formatting import count, duration, part_of, percent
from ..metrics import compute_without_checks
from ..pool import Pool
from . import conclusions  # noqa: F401  its metric registers itself
from .path import critical_path
from .rules import RULES, RunNumbers

HALF = 0.5
FIRST = ("tasks_fail", "no_success_at_the_end")

__all__ = ["RULES", "critical_path", "derive"]

NO_HEADLINE = "The conclusions about this run could not be made."


# What became of some of the tasks, in the order of the headline
RESULT_WORDS = {
    "success": "succeeded",
    "failed": "failed",
    "cancelled": "had no result taken",
    "unknown": "ended with a result that is not in the log",
    "unfinished": "had not finished when the log ended",
}
LEAST_SHARE = 0.01  # a smaller share of attempts without success is not in the headline


def headline(facts, found):
    """How all tasks ended, and the finding that comes first, as facts beside each other."""
    tasks = facts["tasks"].filter(pl.col("kind") == "workflow")
    if not len(tasks):
        return "The manager got no tasks." + (
            "" if facts["run"]["complete"][0] else " The log has no end of the manager."
        )
    says = [results_of_tasks(tasks), reason_of_most(tasks.filter(pl.col("result") == "failed"))]
    attempts = facts["attempts"].filter(pl.col("kind") == "workflow")
    failed = len(attempts.filter(pl.col("result") == "failed"))
    if failed >= LEAST_SHARE * max(len(attempts), 1) and (tasks["result"] == "success").any():
        says.append(f"{percent(failed, len(attempts))} of the attempts ended without success")
    if not len(facts["sessions"]):
        says.append("No worker connected")
    first = next((r for r in found if r["rule"] != "tasks_fail"), None)  # how many tasks failed is said already
    if first:
        says.append(first["title"])
    elif not found and (tasks["result"] == "success").all():
        says.append("No rule found anything")
    return " ".join(f"{text}." for text in says if text)


def results_of_tasks(tasks):
    """The number of tasks for each result that some task has.  Together they are all tasks."""
    # A log without its beginning can have the end of a task and not the attempt that it came from
    ended = pl.when((pl.col("result") == "unfinished") & pl.col("done").is_not_null()).then(pl.lit("unknown"))
    number = dict(tasks.group_by(result=ended.otherwise("result")).len().iter_rows())
    known = [(number[result], words) for result, words in RESULT_WORDS.items() if result in number]
    if len(known) > 1:
        (n, words), *others = known
        says = [f"{part_of(n, len(tasks), 'task')} {words}", *(f"{count(n)} {words}" for n, words in others)]
        return f"{', '.join(says[:-1])}, and {says[-1]}"
    if "unfinished" in number and len(tasks) > 1:
        return f"None of {count(len(tasks))} tasks had finished when the log ended"
    return f"{part_of(len(tasks), len(tasks), 'task')} {known[0][1]}"


def reason_of_most(failed):
    """What the log says of more than half of the failed tasks, or None."""
    reasons = failed.group_by("reason").len().sort("len", "reason", descending=[True, False]).rows()
    if not reasons or reasons[0][0] == "unknown" or 2 * reasons[0][1] <= len(failed):
        return None
    reason, n = reasons[0]
    which = (
        "the failed task" if n == 1 else "each failed task" if n == len(failed) else f"each of {count(n)} failed tasks"
    )
    return f"The log says of {which} that {REASONS[reason]}"


MACHINE = {"host": "session", "source_host": "source_session"}  # names that a list has beside these numbers of sessions


def count_picked(facts, table, where):
    """How many rows of a table a filter picks, where null stands for a missing value, the same as in the lists of the
    pages.
    """
    frame, keep = facts[table], []
    for column, values in where.items():
        if column not in frame.columns:
            sessions = facts["sessions"].filter(pl.col("host").is_in(values))["session"]
            column, values = MACHINE[column], sessions.to_list()
        keep.append(
            pl.col(column).is_in([v for v in values if v is not None]).fill_null(False)
            | (pl.col(column).is_null() if None in values else False)
        )
    return frame.filter(*keep).height


def machines_in_text(text, hosts):
    """The machines that a text names."""
    return sorted(
        host for host in hosts if host in text and re.search(rf"(?<![\w.-]){re.escape(host)}(?![\w-]|\.\w)", text)
    )


def derive(facts, checks=None):
    """The tables critical_path, insights and outlook.

    The checks can come as a function that makes them.  A finding that fails is left out, and a check says so.
    """
    facts, failed = CachedTables(facts), []
    with Pool() as pool:
        steps, summed = pool.start(critical_path, facts), pool.start(compute_without_checks, facts, "core_time")
        made = pool.start(checks, facts) if checks else None
        guarded([], "", summed.result)  # who needs it asks again and says what is wrong
        path = guarded(failed, "critical_path", steps.result, lambda: empty("critical_path"))
        facts["checks"] = guarded(failed, "checks", made.result, lambda: empty("checks")) if checks else facts["checks"]
        guarded(
            failed,
            "findings",
            lambda: conclude(pool, facts, path, failed),
            lambda: facts.update(
                insights=empty("insights"),
                outlook=finish("outlook", pl.DataFrame({"headline": [NO_HEADLINE], "below": ["{}"]}), 1),
                critical_path=finish("critical_path", path, 1),
            ),
        )
    facts["checks"] = add_failures(facts["checks"], failed)
    return facts


def conclude(pool, facts, path, failed):
    """The check of the path joins the other checks first."""
    story = RunNumbers(facts, path)
    length = facts["run"]["duration_s"][0]
    total = (path["end"] - path["start"]).sum()
    gap = max((path["start"][1:] - path["end"][:-1]).abs().max() or 0.0, abs(total - length))
    check = pl.DataFrame(
        [
            {
                "name": "the critical path covers the run",
                "ok": gap < 1e-3,
                "found": f"{total:.3f} s in the path, {length:.3f} s in the run",
                "tables": "critical_path",
            }
        ]
    )
    facts["checks"] = pl.concat([facts["checks"], check])
    found, below, hosts = [], {}, facts["sessions"]["host"].drop_nulls().unique().to_list()

    def finding(name, result):
        result = result.result()
        if isinstance(result, str):
            below[name] = result
        elif result:
            said = " ".join([result["text"], *result["details"]])
            cost = result["cost_core_s"] / story.core_s if story.core_s else 0.0
            share, of = result.pop("share", None), result.pop("share_of", None)
            if share is None and cost > 0:
                share, of = cost, "core time"
            found.append(
                {
                    **result,
                    "share": share,
                    "share_of": of,
                    "title": result["title"][0].upper() + result["title"][1:],
                    "rule": name,
                    "details": json.dumps(result["details"]),
                    "moments": json.dumps({duration(time): time for time in result.get("moments", [])}),
                    "view": json.dumps(result.get("view", {})),
                    "where": json.dumps(result["where"]),
                    "rows": count_picked(facts, result["table"], result["where"]) if result["table"] else 0,
                    "hosts": json.dumps(machines_in_text(said, hosts)),
                    "cost_share": cost,
                }
            )

    results = [(name, pool.start(function, story)) for name, function in RULES.items()]
    for name, result in results:
        guarded(failed, f"finding {name}", functools.partial(finding, name, result))
    # How the tasks ended first, and then the largest share of the core time.  One without core time stands among them
    # when it is about half of its kind or more, else behind them
    found.sort(
        key=lambda r: (
            FIRST.index(r["rule"]) if r["rule"] in FIRST else len(FIRST),
            not (r["share_of"] == "core time" or (r["share"] or 0) >= HALF),
            -(r["share"] or 0),
            -r["rows"],
            r["rule"],
        )
    )
    schema = empty("insights").schema
    told = guarded(failed, "headline", lambda: headline(facts, found), lambda: NO_HEADLINE)
    facts.update(
        critical_path=finish("critical_path", path, 1),
        insights=finish(
            "insights", pl.DataFrame([{**r, "rank": n + 1} for n, r in enumerate(found)], schema=schema), 1
        ),
        outlook=finish("outlook", pl.DataFrame({"headline": [told], "below": [json.dumps(below)]}), 1),
    )
