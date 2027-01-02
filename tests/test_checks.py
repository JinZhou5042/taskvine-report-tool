"""Each check of the tables with small tables, where the rule holds for the first ones and not for the second ones."""

import polars as pl
import pytest

from taskvine_report.cache import CachedTables
from taskvine_report.facts import checks
from taskvine_report.facts.log import Misfit

ATTEMPT = {"ready": 0.0, "dispatched": 1.0, "exec_start": 2.0, "exec_end": 3.0, "finished": 4.0, "end": 5.0}
HELD = {"session": [0, 0], "start": [0.0, 1.0], "end": [2.0, 3.0]}
CLUSTER = {
    "time": [0.0, 5.0],
    "sessions": [1, 0],
    "cores": [2.0, 0.0],
    "busy_cores": [1.0, 0.0],
    "running": [1, 0],
    "retrieving": [0, 0],
    "waiting": [0, 0],
}


@pytest.mark.parametrize(
    ("function", "good", "bad"),
    [
        (
            checks.core_time,
            {
                "cluster": CLUSTER,
                "core_ledger": {"start": [0.0], "end": [5.0], "cores": [2.0]},
                "run": {"duration_s": [9.0]},
            },
            {"core_ledger": {"start": [0.0], "end": [5.0], "cores": [1.0]}},
        ),
        (
            checks.used_twice,
            {"sessions": {"session": [0], "cores": [2]}, "facts": {"core_ledger": {**HELD, "cores": [1.0, 1.0]}}},
            {"facts": {"core_ledger": {**HELD, "cores": [2.0, 1.0]}}},
        ),
        (
            checks.one_end,
            {
                "attempts": {
                    "end": [1.0, 1.0, None],
                    "result": ["success", "failed", "unfinished"],
                    "reason": [None, "signal", None],
                }
            },
            {"attempts": {"end": [1.0], "result": ["success"], "reason": ["signal"]}},
        ),
        (
            checks.times_in_order,
            {"attempts": {name: [time, None] for name, time in ATTEMPT.items()}},
            {"attempts": {name: [time] for name, time in {**ATTEMPT, "exec_end": 1.5}.items()}},
        ),
        (
            checks.has_worker,
            {"attempts": {"session": [0, 1]}, "sessions": {"session": [0, 1]}},
            {"attempts": {"session": [0, None]}},
        ),
        (
            checks.same_tries,
            {"tasks": {"task": [1, 2], "attempts": [2, 0]}, "attempts": {"task": [1, 1]}},
            {"attempts": {"task": [1, 1, 3]}},
        ),
        (checks.not_negative, {"cluster": CLUSTER}, {"cluster": {**CLUSTER, "waiting": [0, -1]}}),
        (checks.copies_end, {"replicas": {"start": [1.0], "end": [1.0]}}, {"replicas": {"start": [2.0], "end": [1.0]}}),
        (
            checks.waits_add_up,
            {"waits": {"empty_s": [1.0], "full_s": [2.0], "free_s": [None], "seconds": [3.0]}},
            {"waits": {"empty_s": [1.0], "full_s": [2.0], "free_s": [None], "seconds": [4.0]}},
        ),
    ],
)
def test_a_rule_about_the_tables(function, good, bad):
    def table(name, value):
        if name == "facts":
            return CachedTables({other: table(other, columns) for other, columns in value.items()})
        return pl.DataFrame(value, strict=False)

    holds = lambda given: function(**{name: table(name, value) for name, value in given.items()})[0]
    assert holds(good) and not holds({**good, **bad})


@pytest.mark.parametrize("one", checks.CHECKS, ids=lambda one: one.function.__name__)
def test_every_check_says_its_rule(one):
    assert one.function.__doc__


def test_a_name_that_nothing_gives():
    with pytest.raises(NameError, match="taks"):
        checks.check("some rule")(lambda taks: True)


@pytest.mark.parametrize(
    ("number", "lines", "text"),
    [
        (1, [7], ", in line 7"),
        (2, [7, 9], ", in lines 7 and 9"),
        (9, [1, 2, 3, 4], ", first in lines 1, 2 and 3"),
        (3, [], ""),
    ],
)
def test_where_something_is(number, lines, text):
    assert Misfit(number, lines).where() == text
