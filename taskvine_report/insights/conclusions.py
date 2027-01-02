"""The findings of a run as an answer for the pages, with what every other rule looked for and counted."""

import json

import polars as pl

from ..metrics.core import AS_IT_IS, metric
from ..metrics.whole_run import WHOLE
from .rules import RULES


@metric(
    "Key Findings in this run, and how much core time does it touch?",
    (
        "One row for each rule that found something.  Failed tasks come first, and the others follow by their share "
        "of the core time.  A fact without core time has a share of something else, such as the transfers, and it "
        "comes after the others when that share is less than half.  "
        f"The same core time can count in several of them, and the shares do not add up.  The rows are facts "
        f"of the log, and where the log does not say why, neither does this list.  {WHOLE}"
    ),
    (
        "insights",
        "outlook",
        "core_ledger",
        "sessions",
        "workers",
        "tasks",
        "attempts",
        "transfers",
        "libraries",
        "notices",
    ),
    {
        "main": {
            "rank": ("", "1 for what comes first"),
            "rule": ("", "name of the rule"),
            "title": ("", "a fact in a few words"),
            "text": ("", "one sentence with at most three numbers"),
            "details": ("", "JSON list of sentences with more facts"),
            "moments": ("", "JSON of {words: seconds} for each moment after at in the sentence"),
            "cost_core_s": ("core s", "core time that it touches"),
            "cost_share": ("fraction", "part of all connected core time"),
            "share": ("fraction", "the share that is shown, of the core time or else of its own kind"),
            "share_of": ("", "what that share is of"),
            "start": ("s", "start of the time it covers"),
            "end": ("s", "end of the time it covers"),
            "lines": ("line", "lines of the log that show it"),
            "page": ("", "page to look at"),
            "card": ("", "id of the card there that shows more"),
            "view": ("", "JSON of what has to be chosen there"),
            "table": ("", "list with the rows that it is about, null when no filter picks them"),
            "where": ("", "JSON that picks these rows"),
            "rows": ("", "how many rows that are"),
            "hosts": ("", "JSON list of the machines that the text names"),
        },
        "checked": {
            "rule": ("", "name of the rule"),
            "about": ("", "what it looks for"),
            "state": (
                "",
                (
                    "found, below the limit when it counted something that is no finding, nothing found when it "
                    "counted nothing, or nothing to look at when the log does not have what it needs"
                ),
            ),
            "why": ("", "what it counted and its limit, or what the log does not have for it, else null"),
        },
    },
    first=AS_IT_IS,
)
def conclusions(result, facts, a, b):
    result.tables["main"], result.tables["checked"] = (
        facts["insights"],
        result.once("checked rules", lambda: checked_rules(facts)),
    )
    result.counted, result.total = (len(result.tables[name]) for name in ("main", "checked"))


def checked_rules(facts):
    found, below, rows = facts["insights"]["rule"].to_list(), json.loads(facts["outlook"]["below"][0]), []
    tasks = facts["tasks"].select("kind", "done").filter(pl.col("kind") == "workflow")
    for name, rule in RULES.items():
        why = None
        if name in found:
            state = "found"
        elif why := below.get(name):
            state = "below the limit"
        else:
            why = why_not_judged(name, facts, tasks)
            state = "nothing to look at" if why else "nothing found"
        rows.append({"rule": name, "about": rule.__doc__.strip().rstrip("."), "state": state, "why": why})
    return pl.DataFrame(rows, schema=dict.fromkeys(("rule", "about", "state", "why"), pl.String))


def why_not_judged(rule, facts, tasks):
    """What a rule that is silent did not have in this run, or None when it has looked and found nothing."""
    few = lambda n, one, many: (
        f"there was only 1 {one}" if n == 1 else f"there were {f'only {n}' if n else 'no'} {many}"
    )
    length, sessions = facts["run"]["duration_s"][0], len(facts["sessions"])
    ended = tasks["done"].count()
    if rule != "log_incomplete" and not sessions and rule not in ("tasks_fail", "tasks_too_big", "long_tail"):
        return "no worker connected"
    if rule in (
        "tasks_fail",
        "no_success_at_the_end",
        "tasks_too_big",
        "results_wait",
        "files_lost",
        "long_tail",
        "workers_unused",
        "gpus_unused",
        "slow_machines",
    ) and not len(tasks):
        return "there were no tasks"
    if rule == "tasks_fail" and not ended:
        return "no task ended"
    if rule == "results_wait" and not facts["attempts"]["finished"].count():
        return "no attempt finished"
    if rule in ("cores_idle", "long_tail", "gpus_unused", "no_success_at_the_end") and length < 300:
        return "the run was shorter than 5 min"
    if rule == "long_tail" and len(tasks) < 20:
        return few(len(tasks), "task", "tasks")
    if rule == "long_tail" and ended <= int(0.9 * len(tasks)):
        return "fewer than 90% of the tasks ended"
    if rule == "peer_transfers_fail":
        n = (
            facts["transfers"]
            .select("route", "same_machine", "ended")
            .filter((pl.col("route") == "worker to worker") & ~pl.col("same_machine") & pl.col("ended").is_not_null())
            .height
        )
        return few(n, "transfer between machines", "transfers between machines") if n < 20 else None
    if rule == "workers_reconnect" and not facts["workers"]["name"].count():
        return "the workers did not give their names"
    if rule == "libraries_do_not_start":
        n = len(facts["libraries"])
        return few(n, "library", "libraries") if n < 10 else None
    if rule in ("slow_machines", "slow_sources") and facts["sessions"]["host"].n_unique() < 3:
        return "there were fewer than 3 machines"
    return None
