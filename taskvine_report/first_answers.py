"""The answers that the pages of a run begin with, made while its log is parsed.

A run with 300,000 attempts needs more than a second to read its tables and to make these numbers, which is too long for
a page to open.  While a log is parsed all tables are in memory, so this is the cheapest moment, and the answers take
less room than one percent of the tables.  A small run is fast enough without them.

A metric says with first which questions about it the pages begin with, see metrics/core.py.  Every question is a stage
of PLAN here, like the tables in facts/tables.py, and so are the bars of the timeline.
"""

import gzip
from typing import NamedTuple

from .cache import CachedTables
from .facts.checks import most_cores
from .facts.schema import TABLES
from .failures import guarded
from .insights.rules import hosts_of_whole_run
from .metrics.core import METRICS, NARROWED, as_json, compute_without_checks, failed_checks, question_key
from .metrics.timeline import timeline
from .metrics.whole_run import prepare_numbers
from .stages import Plan, Stage

MANY = 100_000  # attempts and transfers from which on a run has these answers
BARS = "timeline_bars"
LONGEST = ("machine_map", "dependencies", "distribution")  # begun before others
MADE_LAST = {"critical_path", "insights", "outlook"}  # the tables that the insights make of the others


class Question(NamedTuple):
    metric: str
    params: dict
    where: dict

    @property
    def key(self):
        return question_key(*self)

    @property
    def tables(self):
        """The tables that its answer needs."""
        return {"run", *METRICS[self.metric].uses, *(NARROWED if self.where else ())}


def questions():
    """All that the pages begin with, in the order in which the answers are begun."""
    found = [Question(name, *first) for name, metric in METRICS.items() for first in metric.first]
    return sorted(found, key=lambda question: question.metric not in LONGEST)


# ------------------------------------------------------------------------------------------------------------ stages


def is_large(attempts, transfers):
    return len(attempts) + len(transfers) >= MANY


def for_large_runs(name, make, tables):
    """A stage that gives make(the tables with these names) for a large run and else None.

    When it fails the result is None as well.  Whoever needs it later makes it again and says what is wrong.
    """

    def work(is_large, cache, **tables):
        return guarded([], name, lambda: make(CachedTables(tables, cache))) if is_large else None

    return Stage(name, work, ("is_large", "cache", *sorted(tables)), {})


def answer_stage(question):
    name, params, where = question
    make = lambda tables: compute_without_checks(tables, name, None, where, **params)
    return for_large_runs(question.key, make, question.tables)


def packed_bars(tables):
    """The bars of the timeline as they are sent to a page."""
    return gzip.compress(timeline(tables), 1)


QUESTIONS = questions()
PLAN = Plan(
    [
        Stage.of(is_large),
        # What the checks, the rules or several answers need, and what one can have ready before the last tables come
        for_large_runs("hosts of the whole run", hosts_of_whole_run, {"run", *METRICS["hosts"].uses}),
        for_large_runs("most cores", most_cores, {"core_ledger"}),
        for_large_runs("numbers without the end", prepare_numbers, {"run", *METRICS["numbers"].uses} - MADE_LAST),
        for_large_runs(BARS, packed_bars, {"run", "sessions", "attempts", "core_ledger"}),
        *map(answer_stage, QUESTIONS),
    ],
    given=[*TABLES, "cache"],
)


class FirstAnswers:
    """The work for one run, which begins while its other tables are made."""

    def __init__(self, pool):
        self.tables, self.results = CachedTables(), {}
        self.run = PLAN.start(pool, self.results.__setitem__)
        self.run.arrive("cache", self.tables.cache)

    def arrive(self, name, table):
        self.tables[name] = table
        self.run.arrive(name, table)

    def finish(self):
        """The JSON text of each answer by the key of its question, and the packed bars of the timeline.

        All tables have to be there, also the checks, which say what makes an answer doubtful.  A small run has no
        answers, and None in the place of the bars.
        """
        self.run.wait()
        texts = {}
        for question in QUESTIONS:
            if answer := self.results[question.key]:
                answer.failed_checks = failed_checks(self.tables, question.metric)
                texts[question.key] = as_json(answer.to_dict())
        return texts, self.results[BARS]
