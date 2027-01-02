"""docs/contract.md says exactly what the code does."""

import pathlib

import pytest

from scripts.write_contract import contract
from taskvine_report.facts import read_facts
from taskvine_report.facts.schema import KINDS, PURPOSES, REASONS, RESULTS, ROUTES, STATES, TABLES
from taskvine_report.insights import derive
from taskvine_report.metrics import METRICS, columns_used, sources
from tests.logs import SMALL, there

ROOT = pathlib.Path(__file__).resolve().parents[1]


def test_contract_is_current():
    text = (ROOT / "docs" / "contract.md").read_text()
    assert text == contract(), "run scripts/write_contract.py"
    for name in (*TABLES, *METRICS):
        assert f"### {name}\n" in text


def test_every_metric_names_its_messages():
    for name in METRICS:
        assert bool(sources(name)) != bool(columns_used(name)), name
    assert "worker {host:_} ({worker:w}) removed" in sources("core_time")


@pytest.mark.parametrize("log", SMALL, ids=lambda p: p.name)
def test_words_of_the_contract(log):
    """No table has a word that the contract does not list."""
    text = (ROOT / "docs" / "contract.md").read_text()
    notices = text[text.index("Kinds of notices") : text.index("Checks, in `checks.name`")]
    for facts in read_facts(there(log)):
        facts = derive(facts)
        found = lambda table, column: set(facts[table][column].drop_nulls().unique())
        for table in ("tasks", "attempts"):
            assert (
                found(table, "result") <= set(RESULTS)
                and found(table, "kind") <= set(KINDS)
                and found(table, "reason") <= set(REASONS)
            )
        assert (
            found("transfers", "route") <= set(ROUTES)
            and found("transfers", "purpose") <= set(PURPOSES)
            and found("core_ledger", "state") <= set(STATES)
        )
        assert all(f"`{kind}`" in notices for kind in found("notices", "kind"))
        assert all(f"| {name} |" in text for name in found("checks", "name"))
        for table, column in (
            ("sessions", "left_reason"),
            ("transfers", "result"),
            ("replicas", "source"),
            ("replicas", "end_reason"),
            ("libraries", "end_reason"),
            ("files", "kind"),
            ("waits", "ended"),
            ("task_files", "direction"),
            ("critical_path", "what"),
        ):
            about = TABLES[table][1][column][1]
            assert all(word in about for word in found(table, column)), (table, column, found(table, column))
