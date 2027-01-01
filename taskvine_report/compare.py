"""Two runs side by side.

Both are measured by the same metrics, so an old and a new kind of log give the same numbers for the same run.
"""

import json

import polars as pl

from .formatting import count, duration, per_second, percent, size, some
from .insights import results_of_tasks
from .insights.rules import RULES
from .metrics import compute

LEAST_DIFFERENCE = 0.01  # a smaller difference is no difference
LEAST_TIME = 0.01  # seconds, one step of the clock of the log.  Times closer to each other stand behind all others
SMALL_DIFFERENCE = 0.05  # and up to this one two runs are much the same
# What a sentence says for the most telling numbers.  The others are only in the table
SENTENCES = {
    "time without workers": "no worker was connected for {} of the time",
    "useful": "{} of the core time was in attempts that succeeded",
    "lost": "{} of the core time was in attempts without success",
    "cancelled": "{} of the core time was in attempts with no result taken",
    "waiting": "{} of the core time was in attempts that had finished and waited for the manager",
    "idle": "{} of the core time was idle",
    "recovery": "recovery tasks took {} of the core time",
    "succeeded": "{} of the tasks succeeded",
    "failed attempts": "{} of the attempts ended without success",
    "worker lost": "{} of the attempts ended with their worker gone",
    "forsaken": "{} of the attempts were given back by their worker",
    "lost connections": "{} of the connections to workers were lost",
    "closed connections": "{} of the connections to workers were closed by the manager",
    "stopped workers": "{} of the connections ended when the worker stopped at a limit or a signal",
    "unused connections": "{} of the connections never got a task",
    "failed peer transfers": "{} of the transfers between workers failed",
    "end in lost attempts": "attempts without success were {} of the chain of steps before the end",
    "last tenth": "the last tenth of the tasks took {} of the time",
    "running time": "the median running time of an attempt was {}",
    "time in the queue": "the median wait in the queue was {}",
}


def written(unit, value):
    if value is None:
        return "not known"
    if unit == "bytes":
        return size(value)
    if unit == "per s":
        return per_second(value)
    return (
        percent(value, 1)
        if unit == "share"
        else duration(value)
        if unit == "s"
        else f"{value:.1f}".removesuffix(".0")
        if unit == "number" and value < 100
        else count(value)
    )


def doubts(facts):
    """What limits the numbers of a run."""
    run, out = facts["run"].row(0, named=True), []
    if not facts["tasks"].filter(pl.col("kind") == "workflow").height:
        out.append("The manager got no tasks, and most numbers are not known.")
    if not run["complete"]:
        out.append(
            f"The log stops without an end of the manager after {duration(run['duration_s'])}, and its "
            f"totals end there."
        )
    if not run["start_seen"]:
        out.append("The log does not have the start of the manager, and what came before its first line is missing.")
    if run["unknown_lines"]:
        out.append(
            f"{count(run['unknown_lines'])} of {count(run['lines'])} lines of the log are not known to this program."
        )
    if bad := facts["checks"].filter(~pl.col("ok"))["name"].to_list():
        out.append(
            f"{some(len(bad), 'check')} of the log {'does' if len(bad) == 1 else 'do'} not hold, {', '.join(bad)}."
        )
    return out


def compare(one, two):
    """The numbers of two runs, each given as (name, tables), the largest difference first, and sentences that say what
    differs.

    Runs can have any length and size.  So only shares, medians and numbers for each task are put in order, and the size
    of the runs stands apart.  The difference of two shares is the distance between them.  The difference of two times
    is their distance divided by their sum, which is 0 for the same time, a third for twice the time, and close to 1 for
    a hundred times.  Both go from 0 to 1.  Times that are less than 10 ms
    apart come last.  A number that one of the logs does not have is not compared.
    """
    (name_a, a), (name_b, b) = one, two
    tables = [compute(facts, "numbers").tables["main"].to_dicts() for facts in (a, b)]
    sizes, rows = [], []
    for x, y in zip(*tables):
        entry = {
            "name": x["name"],
            "group": x["group"],
            "unit": x["unit"],
            "about": x["about"],
            "a": {k: x[k] for k in ("value", "part", "whole")},
            "b": {k: y[k] for k in ("value", "part", "whole")},
        }
        if x["group"] == "size":
            most, least = max(x["value"] or 0, y["value"] or 0), min(x["value"] or 0, y["value"] or 0)
            sizes.append({**entry, "times": most / least if least else None})
            continue
        p, q = x["value"], y["value"]
        known = p is not None and q is not None
        entry["difference"] = (
            None if not known else abs(p - q) if x["unit"] == "share" else abs(p - q) / (p + q) if p + q else 0.0
        )
        entry["times"] = max(p, q) / min(p, q) if known and min(p, q) > 0 else None
        entry["tiny"] = known and x["unit"] == "s" and abs(p - q) < LEAST_TIME
        rows.append(entry)
    rows.sort(key=lambda r: (r["difference"] is None, r["tiny"], -(r["difference"] or 0.0)))

    # The same finding in both runs, with the core time that it touches in each.  Titles have numbers, so a finding goes
    # by its rule and has the words that fit every run
    found = [{r["rule"]: r for r in facts["insights"].iter_rows(named=True)} for facts in (a, b)]
    share = lambda rule: max(f[rule]["share"] or 0 for f in found if rule in f)
    checked = [
        {r["rule"]: r for r in compute(facts, "conclusions").tables["checked"].iter_rows(named=True)}
        for facts in (a, b)
    ]
    silent = [[rule for rule, r in rules.items() if r["state"] == "nothing to look at"] for rules in checked]
    findings = [
        {
            "rule": rule,
            "title": RULES[rule].__doc__.strip().rstrip("."),
            "state": {side: rules[rule]["state"] for side, rules in zip("ab", checked)},
            "why": {side: rules[rule]["why"] for side, rules in zip("ab", checked)},
            **{
                side: {
                    "title": f[rule]["title"],
                    "text": f[rule]["text"],
                    "share": f[rule]["share"] or 0,
                    "share_of": f[rule]["share_of"],
                }
                if rule in f
                else None
                for side, f in zip("ab", found)
            },
        }
        for rule in sorted({*found[0], *found[1]}, key=lambda r: (-share(r), r))
    ]
    out = {
        "a": {"name": name_a, "headline": a["outlook"]["headline"][0], "doubts": doubts(a), "silent": len(silent[0])},
        "b": {"name": name_b, "headline": b["outlook"]["headline"][0], "doubts": doubts(b), "silent": len(silent[1])},
        "rules": len(RULES),
        "size": sizes,
        "rows": rows,
        "findings": findings,
    }
    same = out["same"] = all(r["a"] == r["b"] for r in [*sizes, *rows])
    out["sentence"] = (
        "The two runs have the same numbers."
        if same
        else f"{how_it_ended(name_a, a)} {how_it_ended(name_b, b)} {sentence(rows, name_a, name_b)}"
    )
    return json.loads(json.dumps(out, default=str))


def how_it_ended(name, facts):
    """How long a run was and what became of its tasks."""
    tasks, length = facts["tasks"].filter(pl.col("kind") == "workflow"), duration(facts["run"]["duration_s"][0])
    return f"{name} took {length}. {results_of_tasks(tasks) if len(tasks) else 'The manager got no tasks'}."


def sentence(rows, a, b):
    """What differs, in words."""
    known = [r for r in rows if r["difference"] is not None]
    if not any(r["difference"] is not None and r["a"]["value"] is not None for r in rows):
        return "One of the logs has none of the numbers that are compared."
    telling = [r for r in known if r["name"] in SENTENCES and r["difference"] >= SMALL_DIFFERENCE and not r["tiny"]]
    # Two numbers that say nearly the same would waste the place of another one
    twins = [
        {"failed attempts", "worker lost", "forsaken"},
        {"useful", "lost", "idle"},
        {"end in lost attempts", "last tenth"},
        {"lost connections", "closed connections", "stopped workers", "unused connections"},
    ]
    picked = []
    for r in telling:
        if not any(r["name"] in twin and any(p["name"] in twin for p in picked) for twin in twins):
            picked.append(r)
        if len(picked) == 3:
            break
    if not picked:
        return "The two runs are much the same in everything that does not depend on their size."
    say = lambda r, side: SENTENCES[r["name"]].format(written(r["unit"], r[side]["value"]))
    parts = [f"In {a} {say(r, 'a')}, in {b} {written(r['unit'], r['b']['value'])}." for r in picked]
    return " ".join(parts)
