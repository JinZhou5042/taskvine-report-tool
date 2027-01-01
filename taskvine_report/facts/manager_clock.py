"""The clock of the manager, which writes local time without its time zone and can leap."""

import dataclasses
import re

import numpy as np

SECOND = 1_000_000  # all times are microseconds
QUARTER = 900 * SECOND  # time zones differ by steps of 15 minutes
NEAR = 2 * SECOND
ZONES = 15 * 3600 * SECOND  # no time zone is further away from UTC
SOON = 600 * SECOND  # a clock that comes back this close to where it left was only wrong in between
SILENCE = 30 * 86_400 * SECOND  # no manager is silent for so long, so a longer leap is a wrong clock
EVER_SET = 10**15  # since 1970, a clock that shows less was never set
ENOUGH = 100_000  # times of workers that show the time zone
FEW = 100  # lines with another time zone, that are no change of the time zone


@dataclasses.dataclass(frozen=True)
class Clock:
    """Turns the local time of a line into microseconds since 1970 in UTC."""

    leaps: np.ndarray  # the lines at which the clock leaps
    offsets: np.ndarray  # between local time and UTC before the first leap, after it, after the second and so on
    known: bool  # whether something in the log shows the time zone
    wrong: list  # lines with a wrong time, as the first line and the number of them

    def offset(self, line):
        if not len(self.leaps):
            return self.offsets[0]
        return self.offsets[np.searchsorted(self.leaps, line, side="right")]

    def utc(self, line, time):
        return time - self.offset(line)

    @property
    def changes(self):
        return int(np.count_nonzero(np.diff(self.offsets)))


def read_clock(events):
    """The clock of a log.

    Workers report some moments as microseconds since 1970, so between two leaps the difference to the local time is
    one number.  Where nothing shows it, it follows from the leap before or after.
    """
    leaps = np.array([line for line, _, _ in events.jumps], np.int64)
    shifts, wrong, wrong_parts = read_leaps(events.jumps)
    shown = offsets_of_workers(events, leaps) | offsets_of_zones(events, leaps)
    offsets = [None if part in wrong_parts else shown.get(part) for part in range(len(leaps) + 1)]
    known = any(offset is not None for offset in offsets)
    if not known:
        offsets[0] = 0
    for part in range(1, len(offsets)):
        if offsets[part] is None and offsets[part - 1] is not None:
            offsets[part] = offsets[part - 1] + shifts[part - 1]
    for part in range(len(offsets) - 2, -1, -1):
        if offsets[part] is None:
            offsets[part] = offsets[part + 1] - shifts[part]
    return Clock(leaps, np.array(offsets, np.int64), known, wrong)


def offsets_of_workers(events, leaps):
    """{part: offset} for each part between two leaps in which a worker reported when it did something."""
    lines, differences = [], []
    for kind, names in (("complete", ["exec_end"]), ("cache_update", ["start_us", "transfer_us"])):
        rows = events.arrays(kind, "line", "time", *names)
        if not len(leaps):  # one number for the whole log, for which a part of the rows is enough
            rows = {name: column[:: len(column) // ENOUGH + 1] for name, column in rows.items()}
        at = sum(rows[name] for name in names)
        good = (at > EVER_SET) & (np.abs(rows["time"] - at) < ZONES)
        lines.append(rows["line"][good])
        differences.append((rows["time"] - at)[good])
    parts, differences = np.searchsorted(leaps, np.concatenate(lines), side="right"), np.concatenate(differences)
    return {
        int(part): round(float(np.median(differences[parts == part])) / QUARTER) * QUARTER for part in np.unique(parts)
    }


def offsets_of_zones(events, leaps):
    """{part: offset} where the manager wrote its time zone, such as +0100."""
    zones, found = events.table("timezone"), {}
    texts = events.strings.gather(zones["offset"]) if len(zones) else []
    for line, text in zip(zones["line"], texts):
        match = re.fullmatch(r"([+-])(\d\d)(\d\d)", text or "")
        if match:
            offset = (int(match[2]) * 3600 + int(match[3]) * 60) * SECOND
            if offset < ZONES:
                found[int(np.searchsorted(leaps, line, side="right"))] = -offset if match[1] == "-" else offset
    return found


def read_leaps(leaps):
    """What each leap, given as (line, time before, time after), says about the clock.

    Gives how much each one shifts the offset, the lines with a wrong time, and the parts between two leaps in which
    all lines are so.  A leap over whole quarters of an hour is a change of the time zone, and other leaps ahead are
    silence.  Lines between a leap and the way back have a wrong time, and count as written right after the line
    before them.
    """
    shifts, wrong, wrong_parts = [], [], set()
    for number, (line, before, after) in enumerate(leaps):
        leap = after - before
        quarters = round(leap / QUARTER) * QUARTER
        is_zone = quarters and abs(leap - quarters) < NEAR
        if number in wrong_parts:  # this one is the way back
            shifts.append(-shifts[-1])
        elif number + 1 < len(leaps) and comes_back(leaps[number], leaps[number + 1], is_zone):
            wrong.append((line, leaps[number + 1][0] - line))
            wrong_parts.add(number + 1)
            shifts.append(leap)
        elif abs(leap) > SILENCE:
            wrong.append((line, 1))
            shifts.append(leap)
        else:
            shifts.append(quarters if is_zone else min(leap, 0))
    return shifts, wrong, wrong_parts


def comes_back(leap, following, is_zone):
    """Whether the next leap takes the clock back to where it was."""
    line, before, after = leap
    next_line, left, back = following
    if is_zone and next_line - line > FEW:
        return False
    if after > before:
        turns = back < left and back - before < (after - before) / 2
    else:
        turns = back > left and left < before
    return turns and -NEAR <= back - before <= SOON
