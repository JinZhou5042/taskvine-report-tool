"""How numbers are written, in one place for the terminal and the conclusions.  web/core/format.js does the same for the
pages.
"""

import math
import pathlib
import re

from .colours import read_style

STYLE = read_style(pathlib.Path(__file__).with_name("style.json").read_text(encoding="utf-8"))
LABELS = STYLE["names"]
# The reasons of the end of a connection in the only groups that are counted anywhere, lost, closed by the manager by a
# rule, stopped by the worker itself, planned, and unknown
ENDS = STYLE["ends"]


def called(metric, series):
    """The words for a state or a reason.  They stand in style.json, for the pages, the figures and the terminal."""
    return LABELS[metric].get(series, [series])[0]


def count(n):
    return f"{n:,.0f}"


def percent(part, whole):
    value = 100 * part / whole if whole else 0.0
    rest = min(value, 100 - value)
    if rest < 1e-9:  # what is left of adding up fractions
        return "0%" if value < 50 else "100%"
    if rest < 0.0001:
        return "less than 0.0001%" if value < 50 else "more than 99.9999%"
    if 0 < rest < 0.1:  # two digits of what is there or missing, so that 1 in 64,000 and 1 in 2,400 differ
        text = f"{value:.{min(12, 1 - math.floor(math.log10(rest)))}f}".rstrip("0").rstrip(".")
        return f"{text}%"
    return f"{value:.1f}%".replace(".0%", "%") if value < 10 or value > 99 else f"{value:.0f}%"


def duration(seconds):
    """At most two units, for example 2 h 37 min."""
    if seconds is None:
        return "unknown"
    if seconds < 0.01:
        return "less than 10 ms" if seconds > 0 else "0 s"
    if seconds * 1000 < 999.5:  # what is written as 1000 ms is a second, and the same for the longer units
        return f"{seconds * 1000:.0f} ms"
    if float(f"{seconds:.1f}") < 60:
        return f"{seconds:.1f} s".replace(".0 s", " s")
    units = (("d", 86400), ("h", 3600), ("min", 60), ("s", 1))
    seconds = round(seconds)
    n = next(n for n, (_, size) in enumerate(units) if seconds >= size)
    (name, size), (small, part) = units[n : n + 2]
    total = round(seconds / part) * part
    if n and total == units[n - 1][1]:
        return f"1 {units[n - 1][0]}"  # 23 h 59 min 40 s is a day and not 24 h
    whole, rest = divmod(total, size)
    return f"{count(whole)} {name}" + (f" {rest // part} {small}" if rest else "")


def size(n):
    if n is None:
        return "unknown"
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if n < 1023.5 or unit == "TiB":  # what is written as 1024 is 1 of the next unit
            return f"{n:.0f} {unit}" if unit == "B" or n >= 99.95 else f"{n:.1f} {unit}"
        n /= 1024


def times(ratio):
    return f"{ratio:.1f}×"


def level(n):
    """A mean of things that are whole, for example 3.3 workers."""
    if n is None:
        return "unknown"
    if 0 < n < 0.05:
        return "less than 0.1"
    return count(n) if n >= 100 or n == int(n) else f"{n:.1f}".replace(".0", "")


def per_second(n):
    """How many of something in each second, with two digits when it is less than 10."""
    return f"{count(n) if n >= 10 else f'{n:.2g}' if n >= 1e-4 or not n else 'less than 0.0001'} per second"


def took(seconds):
    """A time that was measured is never nothing, only shorter than one step of the clock of the log."""
    return "less than 10 ms" if seconds == 0 else duration(seconds)


def core_time(seconds):
    """Core seconds in a unit that people know."""
    if seconds is None:
        return "unknown"
    return f"{level(seconds)} core s" if seconds < 3599.5 else f"{level(seconds / 3600)} core h"


def some(n, one, many=None):
    """A number with its noun, 1 task or 2 tasks."""
    return f"{count(n)} {one if n == 1 else many or one + 's'}"


def often(n):
    return {1: "once", 2: "twice"}.get(n) or f"{count(n)} times"


def part_of(n, whole, one, many=None):
    """A part of things that may be none or all of them, at the beginning of a sentence."""
    if n < whole:
        return f"{count(n) if n else 'None'} of {some(whole, one, many)}"
    return f"The only {one}" if whole == 1 else f"All {some(whole, one, many)}"


def within(text):
    """A limit as text.  Within less than 10 ms reads badly."""
    return f"within {text.replace('less than ', '')}"


def listed(names, most=3):
    """The first names, and how many more there are."""
    names = list(names)
    rest = len(names) - most
    if rest > 0:
        return ", ".join(names[:most]) + f" and {rest} more"
    return " and ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)


def natural(name):
    """The key for names in the order that people expect, where 9 comes before 10."""
    return [
        (0, int(part), "") if part.isdigit() else (1, 0, part.lower()) for part in re.findall(r"\d+|\D+", name or "")
    ]
