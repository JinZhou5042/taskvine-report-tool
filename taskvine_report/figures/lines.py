"""The lines of a figure over time as plain numbers, for the drawing and for the csv file."""

from dataclasses import dataclass, replace

import numpy as np
import polars as pl

from . import look
from .timeline import REASONS


@dataclass
class DrawnLine:
    """A line with its numbers, one for each bucket."""

    key: str  # row.line, by which it is switched off
    label: str
    colour: str
    hatched: bool
    mark: str
    side: int
    dash: bool
    band: bool
    text: str  # its number in the legend
    edges: np.ndarray
    value: np.ndarray
    low: np.ndarray = None
    high: np.ndarray = None
    base: np.ndarray = None  # what it stands on, for filled lines
    top: np.ndarray = None

    @property
    def has_range(self):
        """It says the lowest and the highest value of each step."""
        return self.band or self.mark in ("range", "words")


def read_lines(result):
    """The table main of a metric by its lines."""
    out = {}
    for (name,), rows in result.tables["main"].partition_by("series", as_dict=True, maintain_order=True).items():
        value = "mean" if "mean" in rows.columns else "count"
        out[name] = [
            np.append(rows["start"].to_numpy(), rows["end"][-1]),
            rows[value].to_numpy().astype(float),
            *(rows[c].to_numpy() for c in ("low", "high") if c in rows.columns),
        ]
    return out


def rows_of(answer):
    """The rows of plots that this run has."""
    rows = answer.figure.rows
    return rows(answer.results) if callable(rows) else rows or []


def lines_of(answer, row):
    """The lines of a row that this run has."""
    figure, results = answer.figure, answer.results
    out = []
    for line in row.lines(results) if callable(row.lines) else row.lines:
        part = figure.ask[line.ask]
        numbers = (part.lines or read_lines)(results[line.ask]).get(line.series)
        if numbers is None or line.optional and not np.nan_to_num(numbers[1]).any():
            continue
        word = line.word or line.series
        label, colour, hatched = look.words_and_colour(part.metric, word, line.fallback)
        out.append(
            DrawnLine(
                f"{row.id}.{word}",
                line.label or label,
                line.colour or colour,
                hatched,
                line.mark,
                line.side,
                line.dash,
                line.band,
                line.number and line.number(results) or "",
                *numbers,
            )
        )
    return out


# The same numbers as in web/marks/timeplot.js, which says what they are
FAR, ABOVE, OTHERS, ROOM = 2.5, 1.25, 3, 0.15


@dataclass
class Cut:
    """The one step of the bars on a side that is far higher than all others, and where the axis ends instead."""

    side: int
    step: int
    value: float
    limit: float


def far_above(lines, side):
    """The step that is cut on this side, or nothing."""
    bars = [line for line in lines if line.mark == "bars" and line.side == side]
    if not bars:
        return None
    top = bars[-1].top
    first, second = np.sort(top)[::-1][:2] if len(top) > 1 else (0, 0)
    if np.count_nonzero(top) <= OTHERS or first < FAR * second:
        return None
    return Cut(side, int(np.argmax(top)), float(first), ABOVE * float(second))


def reach(lines):
    """How far the lines go up and down, and the steps that are cut there."""
    most = {1: 0.0, -1: 0.0}
    cuts = [cut for side in most if (cut := far_above(lines, side))]
    limits = {cut.side: cut.limit for cut in cuts}
    for line in lines:
        if line.mark == "words":
            continue
        values = line.top if line.mark in STANDS else line.high if line.has_range else line.value
        highest = float(np.nanmax(values, initial=0))
        if line.mark == "bars":
            highest = min(highest, limits.get(line.side, highest))
        most[line.side] = max(most[line.side], highest)
    for cut in cuts:
        most[cut.side] = min(cut.value, max(most[cut.side], ROOM * most[-cut.side]))
    return most[1], most[-1], cuts


STANDS = ("stack", "bars")  # the marks that stand on top of each other


def known_lines(answer, choice):
    """All lines that can be switched off, as {row.line: its words in the legend}."""
    # The lowest and highest value stand only as words in the legend, there is nothing to switch off
    lines = [line for row in rows_of(answer) for line in lines_of(answer, row) if line.mark != "words"]
    out = {line.key: line.label for line in lines}
    if answer.figure.id == "timeline" and "reason" in choice:
        out |= {f"cores.{name}": look.words_and_colour("core_states", name)[0] for name in REASONS}
    if answer.figure.id == "lifetimes":
        groups = answer.results["stays"].tables["groups"]["group"]
        out |= {f"length.{name}": look.words_and_colour("lifetimes", name)[0] for name in groups}
    return out


def stack_lines(lines):
    """Each filled line gets the one that it stands on."""
    sums, out = {}, []
    for line in lines:
        if line.mark in STANDS:
            base = sums.get(line.side, np.zeros(len(line.value)))
            sums[line.side] = top = base + line.value
            line = replace(line, base=base, top=top)
        out.append(line)
    return out


def as_table(answer):
    """One row for each bucket and one column for each line of the figure, also for those that are switched off."""
    out = {"from_s": [], "to_s": []}
    for row in rows_of(answer):
        for line in lines_of(answer, row):
            if len(out) == 2:
                out = {"from_s": line.edges[:-1], "to_s": line.edges[1:]}
            name = f"{row.label}: {line.label}"
            whole = row.unit == "count" and line.mark == "bars"
            out[name] = line.value.astype(np.int64) if whole else line.value
            if line.has_range:
                out[f"{name}, lowest"], out[f"{name}, highest"] = line.low, line.high
    return pl.DataFrame(out, None if any(map(len, out.values())) else {name: pl.Float64 for name in out}).with_columns(
        pl.selectors.float().fill_nan(None)
    )
