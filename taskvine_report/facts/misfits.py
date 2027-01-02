"""Lines that were read and do not fit.  A damaged line costs only itself, and here it is told.

Each of them has a check in checks.py and is shown as a notice.  Messages that lost the ones that belong to them are in
unmatched.py.
"""

from ..grammar.reference import NO_END, TWO_VALUES, WRONG_LENGTH
from .attempts import is_new_code
from .log import Misfit

BROKEN = {NO_END: "message without end", WRONG_LENGTH: "other length", TWO_VALUES: "two values"}


def impossible_numbers(log):
    """The numbers that cannot be true and were left out, as (kind of message, field, how many, the first line)."""
    return log.impossible_numbers()


def misfits(log, state_changes, impossible_numbers, raw_attempts=None):
    """{name: Misfit} of everything that does not fit."""
    found = {**state_changes.misfits, **broken_messages(log)}
    if raw_attempts is not None and len(odd := raw_attempts.filter(is_new_code())):
        codes = sorted(odd["result_code"].unique().to_list())
        found["unknown code"] = Misfit(len(odd), odd["complete_line"].sort().to_list(), codes)
    if wrong := log.clock.wrong:
        found["time apart"] = Misfit(sum(number for _, number in wrong), [line for line, _ in wrong])
    if impossible_numbers:
        kinds, fields, numbers, lines = zip(*impossible_numbers)
        names = sorted({f"{field} of {kind}" for kind, field in zip(kinds, fields)})
        found["impossible number"] = Misfit(sum(numbers), sorted(set(lines)), names)
    if log.outside:
        found["no run"] = Misfit(len(log.outside), list(log.outside))
    return found


def broken_messages(log):
    """The messages that the scanner could not read to their end."""
    lines = {name: [line for line, reason in log.events.broken if reason == what] for what, name in BROKEN.items()}
    return {name: Misfit(len(mine), mine) for name, mine in lines.items() if mine}
