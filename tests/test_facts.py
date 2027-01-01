"""The fact tables of real logs from both producers, against what the programs did and against the transactions log."""

import json
import pathlib
import shutil
import subprocess
import sys

import pytest

from taskvine_report.facts import find_runs, read_facts
from taskvine_report.facts.schema import TABLES
from taskvine_report.facts.tables import PLAN
from taskvine_report.grammar import log_files, scan
from tests.logs import PROGRAMS, PUBLIC, SMALL, there
from tests.producer_check import check_run


@pytest.mark.parametrize("run", PROGRAMS, ids=lambda p: p.name)
def test_real_runs(run):
    expected = there(run) / "expected.json"
    assert check_run(run, json.loads(expected.read_text()) if expected.exists() else {}) == []


@pytest.mark.parametrize("run", SMALL, ids=lambda p: p.name)
def test_other_logs_make_no_difference(run, tmp_path):
    """Only debug is read.  The other logs next to it may be there, may be missing, and are never opened."""
    for name in ("debug.old", "debug"):
        if (there(run) / "vine-logs" / name).exists():
            shutil.copy(run / "vine-logs" / name, tmp_path / name)
    alone = read_facts(tmp_path)
    for name in ("transactions", "performance", "taskgraph", "workflow.json"):
        (tmp_path / name).write_text("this is not a log\n" * 3)
    for tables in zip(alone, read_facts(tmp_path), read_facts(run)):
        for name in tables[0]:
            assert tables[0][name].equals(tables[1][name]) and tables[0][name].equals(tables[2][name]), name


def test_a_repeated_log_counts_as_often(tmp_path):
    """The speed is measured with logs of this script, so its copies have to follow each other like one real run."""
    source, target = PUBLIC / "fork-lose-worker" / "vine-logs" / "debug", tmp_path / "vine-logs" / "debug"
    target.parent.mkdir()
    script = pathlib.Path(__file__).parents[1] / "scripts" / "make_big_log.py"
    subprocess.run(
        [sys.executable, str(script), str(source), str(target), str(3 * source.stat().st_size / 1e9)], check=True
    )
    (once,) = read_facts(source)
    (thrice,) = read_facts(target)
    assert thrice["checks"]["ok"].all() and thrice["run"]["duration_s"][0] > 3 * once["run"]["duration_s"][0]
    for table in ("tasks", "attempts", "sessions", "transfers"):
        assert len(thrice[table]) == 3 * len(once[table]) > 0, table
    ran = lambda facts: (
        facts["attempts"].select((facts["attempts"]["exec_end"] - facts["attempts"]["exec_start"]).sum()).item()
    )
    assert abs(ran(thrice) - 3 * ran(once)) < 0.1


# Microseconds with a part, from a mean or from a length that the log gives in seconds
WITH_A_PART = {
    ("cluster", "fill_s"),
    ("tasks", "end_time"),
    ("transfers", "seconds"),
    *(("waits", name) for name in ("empty_s", "full_s", "free_s")),
}


def test_times_are_whole_microseconds_between_the_stages():
    """A stage that gives seconds would make numbers that are a million times too small, and no check could tell."""
    (log,) = find_runs(scan(log_files(PUBLIC / "fork-lose-worker" / "vine-logs" / "debug")))
    made = {}
    PLAN.run({"log": log}, made.__setitem__)
    found = {
        (table, name)
        for table, (_, columns) in TABLES.items()
        if table in made
        for name, dtype in made[table].schema.items()
        if columns.get(name, ("",))[0] in ("time", "s") and dtype.is_float()
    }
    assert found == WITH_A_PART, "a stage gives a time or a length as whole microseconds, see step 2 in docs/develop.md"
