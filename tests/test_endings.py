"""How an attempt ended and why, case by case, and the same for a task."""

import polars as pl
import pytest

from taskvine_report.facts.attempts import CANCELLED, UNKNOWN, with_result
from taskvine_report.facts.states import DONE, READY, RETRIEVED

TYPES = {
    "finished_line": pl.Int64,
    "end_state": pl.Int64,
    "not_sent": pl.Boolean,
    "killed": pl.Boolean,
    "note": pl.String,
    "result_code": pl.Int64,
    "exit_code": pl.Int64,
    "lost_output": pl.String,
    "not_taken": pl.Boolean,
}
GOOD = {
    "finished_line": 9,
    "end_state": RETRIEVED,
    "not_sent": False,
    "killed": False,
    "note": None,
    "result_code": 0,
    "exit_code": 0,
    "lost_output": None,
    "not_taken": False,
}
NOT_FINISHED = {"finished_line": None, "result_code": None, "exit_code": None}


def ended(watched=False, **columns):
    """The result and the reason of an attempt that is like a good one but for these columns."""
    found = with_result(pl.DataFrame([GOOD | columns], schema=TYPES), watched)
    return found.select("result", "reason").row(0)


@pytest.mark.parametrize(
    ("columns", "result", "reason"),
    [
        ({}, "success", None),
        # The log ends first
        ({**NOT_FINISHED, "end_state": None}, "unfinished", None),
        ({"end_state": None}, "unfinished", None),
        ({"end_state": None, "result_code": CANCELLED}, "unfinished", None),
        # The task waits again
        ({**NOT_FINISHED, "end_state": READY}, "failed", "worker lost"),
        ({**NOT_FINISHED, "end_state": READY, "note": "too slow"}, "failed", "too slow"),
        ({**NOT_FINISHED, "end_state": READY, "killed": True}, "failed", "worker lost"),
        ({**NOT_FINISHED, "end_state": READY, "not_sent": True}, "failed", "send failed"),
        ({**NOT_FINISHED, "end_state": READY, "not_sent": True, "note": "worker lost"}, "failed", "worker lost"),
        # The task ends without a word of the worker
        ({**NOT_FINISHED, "not_sent": True}, "failed", "input missing"),
        ({**NOT_FINISHED, "not_sent": True, "killed": True}, "failed", "input missing"),
        ({**NOT_FINISHED, "killed": True}, "cancelled", None),
        ({**NOT_FINISHED, "killed": True, "end_state": DONE}, "cancelled", None),
        ({**NOT_FINISHED, "killed": True, "note": "end time"}, "failed", "end time"),
        (NOT_FINISHED, "failed", "unknown"),
        ({**NOT_FINISHED, "note": "retries used up"}, "failed", "retries used up"),
        # It was finished, and somebody took it back
        ({"result_code": CANCELLED}, "cancelled", None),
        ({"not_taken": True}, "cancelled", None),
        ({"not_taken": True, "result_code": 1, "note": "too slow"}, "cancelled", None),
        ({"not_taken": True, "end_state": DONE}, "success", None),
        # It was finished and failed
        ({"note": "resource limit", "result_code": 8}, "failed", "resource limit"),
        ({"result_code": 1}, "failed", "input missing"),
        ({"result_code": 40, "end_state": READY, "exit_code": 1}, "failed", "forsaken"),
        ({"result_code": 7}, "failed", "unknown"),
        ({"result_code": None}, "failed", "unknown"),
        ({"result_code": UNKNOWN}, "failed", "unknown"),
        ({"end_state": READY}, "failed", "output not fetched"),
        ({"lost_output": "output missing"}, "failed", "output missing"),
        ({"lost_output": "output transfer", "exit_code": 1}, "failed", "output transfer"),
        ({"exit_code": 1}, "failed", "exit code"),
        ({"exit_code": 2}, "failed", "exit code"),
        ({"exit_code": None}, "success", None),
    ],
)
def test_an_attempt(columns, result, reason):
    assert ended(**columns) == (result, reason)


@pytest.mark.parametrize(("exit_code", "reason"), [(1, "exit code"), (2, "resource limit"), (3, "end time")])
def test_an_attempt_below_the_resource_monitor(exit_code, reason):
    assert ended(watched=True, exit_code=exit_code) == ("failed", reason)
