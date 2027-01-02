"""Draws the figures on a sheet.  Everything is in points, from the upper left corner down."""

import math
import os

import numpy as np
import polars as pl

from ..cache import make_once
from ..formatting import core_time, count, duration, level, natural, part_of, percent, size, some, within
from ..metrics.timeline import timeline as packed
from . import PAGE, NoRoom, NothingToDraw, look, timeline
from . import hosts as hosts_
from .charts import CHARTS, SHOWS
from .lines import lines_of, reach, rows_of, stack_lines
from .scales import BYTES, SECONDS, LogScale, Scale, log_ticks, time_ticks, value_scale

RIGHT, HEAD, AXIS, GAP = (
    5.0,
    9.0,
    11.0,
    5.0,
)  # points.  The space on the right, a line of words, the times, and between two rows
SWATCH = 9.0
FINEST = 150  # how many pixels of a page an inch of paper counts as, which decides when each core has a row


def figure(sheet, answer, facts, where, choice, hide):
    """Draws a figure and gives back what a reader should know about it."""
    if answer.figure.rows:
        return over_time(sheet, answer, facts, where, choice, hide)
    more = {"hide": hide, "length": facts["run"]["duration_s"][0]} if answer.figure.row_ids else {}
    return globals()[answer.figure.draw](sheet, answer.results, *choice, **more) or []


def small_words(sheet, text):
    """A sentence below everything else, in as many lines as it needs."""
    line = ""
    for word in text.split():
        if line and sheet.measure(f"{line} {word}", look.SMALL) > sheet.width - 1:
            sheet.height += HEAD
            sheet.text(0, sheet.height - 2, line, size=look.SMALL, colour="quiet")
            line = ""
        line = f"{line} {word}".strip()
    sheet.height += HEAD
    sheet.text(
        0, sheet.height - 2, cut_to_fit(sheet, line, sheet.width - 1, look.SMALL), size=look.SMALL, colour="quiet"
    )


def cut_to_fit(sheet, name, room, size=look.TEXT, bold=False):
    """A name of the log, cut where it does not fit."""
    name = "unknown" if name is None else str(name)
    if sheet.measure(name, size, bold) <= room:
        return name
    low, high = 1, len(name)
    while high - low > 1:
        half = (low + high) // 2
        low, high = (half, high) if sheet.measure(f"{name[:half]}…", size, bold) <= room else (low, half)
    return f"{name[:low]}…"


def short_names(sheet, names, room, size=look.TEXT, bold=False):
    """Short forms of names that can still be told apart.

    Names that begin alike are cut in the middle, so that their ends are there.
    """
    names = ["unknown" if name is None else str(name) for name in names]
    end = lambda name: next(
        (
            c
            for c in (f"{name[: n // 3]}…{name[-(n - n // 3) :]}" for n in range(len(name) - 1, 1, -1))
            if sheet.measure(c, size, bold) <= room
        ),
        name,
    )
    first, last = len(os.path.commonprefix(names)), len(os.path.commonprefix([name[::-1] for name in names]))
    middle = lambda name: cut_to_fit(sheet, f"…{name[first : max(first, len(name) - last)]}…", room, size, bold)
    for way in (lambda name: name, end, middle):
        short = {
            name: name if sheet.measure(name, size, bold) <= room else cut_to_fit(sheet, way(name), room, size, bold)
            for name in names
        }
        if len(set(short.values())) == len(short):
            break
    return [short[name] for name in names]


# ------------------------------------------------------------------------------------------------- words above a plot


def legend(sheet, y, title, entries, quiet=""):
    """The name of a plot and its legend, in as many lines as they need.

    An entry is (words, number, how to draw its mark), and the last is None for words without a mark.
    """
    x = sheet.text(0, y + 6.5, title, bold=True) + 5
    if quiet:
        if x + sheet.measure(quiet) > sheet.width - 1:
            x, y = 0, y + HEAD
        x += sheet.text(x, y + 6.5, quiet, colour="quiet") + 7
    for words, number, mark in entries:
        before = SWATCH + 2.5 if mark else 0
        long = (
            before
            + sheet.measure(f"{words} " if number else words)
            + (sheet.measure(number, bold=True) if number else 0)
        )
        if x + long > sheet.width - 1 and x > 0:
            x, y = 0, y + HEAD
        if mark:
            mark(x, y + 1.4)
        at = x + before
        at += sheet.text(at, y + 6.5, f"{words} " if number else words, colour="quiet")
        if number:
            sheet.text(at, y + 6.5, number, bold=True)
        x += long + 8
    return y + HEAD + 1.5


def swatch(sheet, line):
    if line.mark == "words":
        return None

    def draw(x, y):
        if line.mark == "range":
            sheet.rects([(x, y, SWATCH, 5.2)], f"{line.colour}@{VEIL}", texture="")
        elif line.mark == "line":
            sheet.line([(x, y + 2.6), (x + SWATCH, y + 2.6)], line.colour, look.LINE, DASH if line.dash else None)
        else:
            sheet.rects([(x, y, SWATCH, 5.2)], line.colour, line.hatched)

    return draw


DASH = (3, 1.6)


# --------------------------------------------------------------------------------------------------- plots over time


def over_time(sheet, answer, facts, where, choice, hide):
    a, b = answer.window
    rows, whole = [], a <= 0 and b >= facts["run"]["duration_s"][0]
    nothing = lambda text: NothingToDraw(
        text[0].upper() + text[1:] + ("" if whole or text.endswith("this time range") else " in this time range")
    )
    for row in rows_of(answer):
        every = lines_of(answer, row)
        rows.append((row, every, stack_lines([line for line in every if line.key not in hide])))
    if not rows:
        raise nothing(answer.figure.nothing)
    if not any(np.nan_to_num(line.value).any() for _, every, _ in rows for line in every) or b <= a:
        raise nothing(rows[0][0].nothing)
    told = note_on_missing_lines(
        hide - {f"cores.{name}" for name in timeline.REASONS} if answer.figure.part else hide,
        {line.key for _, every, _ in rows for line in every},
    )
    wide = 1.0 if sheet.width < 360 else 1.15
    with_plots = not answer.figure.part
    plots = []
    for row, every, shown in rows if with_plots else []:
        up, down, cuts = reach(shown)
        plots.append((row, every, shown, cuts, *value_scale(up, down, 0, row.height * wide, row.unit, row.per_bucket)))
    part = globals()[answer.figure.part](sheet, facts, answer, where, *choice[:2], hide) if answer.figure.part else None
    if part and not with_plots:
        part.states_shown = [line for line in rows[0][2] if line.mark == "stack"]
    left = (
        max(
            [sheet.measure(text) for *_, marks, _ in plots for _, text in marks]
            + [sheet.measure(t) for t in (part.words if part else [])],
            default=0,
        )
        + 3.5
    )
    left = math.ceil(left * sheet.dpi / 72) * 72 / sheet.dpi  # on a whole pixel
    x = Scale(a, b, left, sheet.width - RIGHT)
    times, y = time_ticks(x, sheet.measure), 0.0
    bucket = next((r.bucket_s for r in answer.results.values() if r.bucket_s), None)
    for n, (row, every, shown, cuts, scale, marks, unit) in enumerate(plots):
        title = (
            row.label
            + (f", {unit}" if unit else "")
            + (f" in each {duration(bucket)}" if row.per_bucket and bucket else "")
        )
        y = legend(sheet, y, title, [(line.label, line.text, swatch(sheet, line)) for line in shown], row.quiet)
        height = row.height * wide
        moved = Scale(scale.low, scale.high, y + scale.start, y + scale.end)
        grid(sheet, x, moved, times, marks, y, height)
        clip = (left, y, x.end - left, height)
        for line in (line for line in shown if line.mark != "words"):
            {"line": steps, "range": ranges, "stack": area, "bars": bars}[line.mark](sheet, line, x, moved, clip)
        for cut in cuts:
            cut_sign(sheet, cut, shown[0].edges, x, y, height)
        if row.marks:
            # how far the words of each line of words go, from below.  Words that would touch others go one line up
            ends = []
            for t, text in sorted(row.marks(answer.results)):
                if a <= t <= b:
                    at, over, long = x(t), x(t) > (x.start + x.end) / 2, sheet.measure(text) + 5
                    begin, end = (at - long, at) if over else (at, at + long)
                    level = next((n for n, last in enumerate(ends) if last <= begin), len(ends))
                    ends[level : level + 1] = [end]
                    sheet.line([(at, y), (at, y + height)], "axis", look.HAIR)
                    sheet.text(
                        at + (-2.5 if over else 2.5),
                        y + height - 4 - 8.5 * level,
                        text,
                        "end" if over else "start",
                        halo=True,
                    )
        if not any(np.nan_to_num(line.value).any() for line in shown):
            words = row.nothing if shown or not every else "all lines are switched off"
            sheet.text((x.start + x.end) / 2, y + height / 2 + 2, words, "middle", colour="quiet")
        y += height + (GAP if n < len(plots) - 1 or part else 0)
    if part:
        y = part.draw(x, y, times)
        told += part.told
    time_labels(sheet, x, y, times)
    sheet.height = y + AXIS
    return told


def note_on_missing_lines(hide, known):
    """A note about lines that were to be left out and are not there."""
    return (
        [f"There is no line {', '.join(sorted(hide - known))} to leave out here, only {', '.join(sorted(known))}."]
        if hide - known
        else []
    )


def grid(sheet, x, y, times, marks, top, height):
    for v, _ in marks:
        sheet.line([(x.start, y(v)), (x.end, y(v))], "axis" if v == 0 else "grid", look.HAIR)
    for t, _ in times:
        sheet.line([(x(t), top), (x(t), top + height)], "grid", look.HAIR)
    for v, text in marks:
        sheet.text(x.start - 3, min(max(y(v) + 2.4, top + 5.4), top + height + 0.6), text, "end")


def time_labels(sheet, x, y, times):
    """The times below the last plot.

    One at the end of the paper is moved inside, unless it then touches the one before.
    """
    last = -math.inf
    for t, text in times:
        half = sheet.measure(text) / 2
        at = min(max(x(t), half), sheet.width - half - 0.5)
        if at - half > last + 3:
            sheet.line([(x(t), y), (x(t), y + 2)], "axis", look.HAIR)
            sheet.text(at, y + 8.8, text, "middle")
            last = at + half


def outline(edges, values):
    return [p for a, b, v in zip(edges, edges[1:], values) for p in ((a, v), (b, v))]


VEIL = 0.3  # as on the page, css/page.css


def ranges(sheet, line, x, y, clip):
    """The lowest to the highest value of each step as one shape over the whole time.  Above the mean it is a veil in
    the colour, and below the mean only beside a line, since the parts of a stack keep their colours.
    """
    base = line.value if line.mark == "range" else line.low
    for begin, end in known_parts(line.value):
        edges, part = [x(t) for t in line.edges[begin : end + 1]], slice(begin, end)
        points = outline(edges, [y(v) for v in line.high[part]]) + outline(edges, [y(v) for v in base[part]])[::-1]
        sheet.polygon(points, line.colour, "", clip, opacity=VEIL)


def known_parts(values):
    """Where the values are known, as (begin, end) of each part without a hole."""
    known = np.concatenate([[False], ~np.isnan(values), [False]])
    places = np.flatnonzero(known[1:] != known[:-1])
    return list(zip(places[::2].tolist(), places[1::2].tolist()))


def cut_sign(sheet, cut, edges, x, top, height):
    """A gap across the bar that goes on beyond the plot, and words with its number beside it."""
    a, b = bar_at(edges, cut.step, x)
    y = top + 4.5 if cut.side > 0 else top + height - 4.5
    left = a > (x.start + x.end) / 2
    sheet.line([(a - 1.5, y + 1.5), (b + 1.5, y - 1.5)], "card", 1.5)
    at, side = (a - 3.5, "end") if left else (b + 3.5, "start")
    sheet.text(at, y + 2.4, f"{count(cut.value)}, cut here", side, halo=True)


def steps(sheet, line, x, y, clip):
    """A step line.  It has a hole where the value is not known."""
    edges = [x(t) for t in line.edges]
    if line.band:
        ranges(sheet, line, x, y, clip)
    for begin, end in known_parts(line.value):
        sheet.line(
            outline(edges[begin : end + 1], [y(v) for v in line.value[begin:end]]),
            line.colour,
            look.LINE,
            DASH if line.dash else None,
            clip,
        )


def area(sheet, line, x, y, clip):
    if line.value.any():
        edges = [x(t) for t in line.edges]
        sheet.polygon(
            outline(edges, [y(v * line.side) for v in line.top])
            + outline(edges, [y(v * line.side) for v in line.base])[::-1],
            line.colour,
            None,
            clip,
            line.hatched,
        )


def bar_at(edges, n, x):
    """Where a bar begins and ends.  At the end a short one grows to the left, so that it can still be seen."""
    a, b = x(edges[n]), x(edges[n + 1])
    wide = max(0.8, b - a - (0.4 if b - a > 2.4 else 0))
    a = min(a, max(x.end, b) - wide)
    return a, a + wide


def bars(sheet, line, x, y, clip):
    """A bar for each bucket that has something.  A short bucket and a single event can still be seen."""
    out = []
    for n in np.flatnonzero(line.value):
        a, b = bar_at(line.edges, n, x)
        base, top = y(line.base[n] * line.side), y(line.top[n] * line.side)
        high = max(0.8, abs(base - top))
        out.append((a, base - high if line.side > 0 else base, b - a, high))
    sheet.rects(out, line.colour, line.hatched, None, clip)


# ------------------------------------------------------------------------------------------------------ the timeline


def reasons_of(results):
    """The reasons that have a colour, each with its number of attempts, as (name, text)."""
    found = {}
    for ask in ("reasons", "reasons_again"):
        for series, n in results[ask].tables["totals"].select("series", "count").iter_rows():
            if series not in ("success", "recovery"):
                found.setdefault(timeline.reason_group(series), {}).setdefault(ask, []).append(n)
    many = {name: [sum(by.get(ask, [0])) for ask in ("reasons", "reasons_again")] for name, by in found.items()}
    return [
        (name, count(many[name][0]) + (f" and {count(many[name][1])} of recovery" if many[name][1] else ""))
        for name in timeline.REASONS
        if sum(many.get(name, [0]))
    ]


class bars_of_attempts:
    """The rows of the workers below the narrow rows, as one picture."""

    HEIGHT = {False: 118, True: 150}

    def __init__(self, sheet, facts, answer, where, how, colours, hide):
        self.sheet, self.hide = sheet, hide
        self.data = make_once(facts, ("figure", "timeline"), lambda: timeline.decode(packed(facts)))
        attempts, sessions = timeline.chosen(self.data, where)
        self.window, self.ratio = tuple(t / self.data.tick for t in answer.window), sheet.dpi / FINEST
        self.by_reason, self.states_shown = colours == "reason", []  # lines for the legend, when no plot has them
        ranks = make_once(facts, ("figure", "order", how), lambda: timeline.order(self.data, how))
        self.rows = rows = timeline.arrange(
            self.data, ranks, self.window, sessions, self.HEIGHT[sheet.width >= 360] / 72 * FINEST, self.ratio
        )
        self.states = timeline.states_of_attempts(self.data, attempts, self.by_reason)
        self.reasons = reasons_of(answer.results) if self.by_reason else []
        self.height = rows.tops[-1] * 72 / sheet.dpi
        self.cores = float(rows.weights.sum())
        self.places = self.names = None
        if (
            rows.starts
            and all(worker is not None for _, _, worker in rows.starts)
            and all((rows.tops[r + n] - rows.tops[r]) * 72 / sheet.dpi >= 7.5 for r, n, _ in rows.starts)
        ):
            self.places = [
                ((rows.tops[r] + rows.tops[r + n]) * 36 / sheet.dpi, f"worker {worker}") for r, n, worker in rows.starts
            ]
        else:
            _, marks, _ = value_scale(self.cores, 0, 0, max(self.height, 20))
            every, self.places = [(self.height * v / self.cores, text) for v, text in marks if v], []
            for at, text in reversed(every):  # the largest number stays when there is no room for all of them
                if not self.places or self.places[-1][0] - at >= 7.5:
                    self.places.append((at, text))
        self.words = [text for _, text in self.places]
        self.one = (
            "a core"
            if rows.level == "core"
            else f"{count(rows.each)} {rows.level}s"
            if rows.each > 1
            else f"a {rows.level}"
        )
        sorted_ = "" if rows.level == "core" else ", as high as its cores, which are sorted by what they do"
        self.told = [
            (
                f"One row is {self.one}, {some(rows.rows, 'row')}{sorted_}.  An empty place is no "
                f"worker{' or an idle core' * ('cores.idle' in hide)}."
            )
        ]

    def draw(self, x, y, times):
        sheet, rows = self.sheet, self.rows
        width = math.floor((x.end - x.start) * sheet.dpi / 72 + 1e-6)
        pixels = timeline.paint(self.data, rows, self.window, width, self.ratio, self.states)
        takes_over = lambda x, y: sheet.line([(x + SWATCH / 2, y), (x + SWATCH / 2, y + 5.2)], "limit", look.LINE)
        y = legend(
            sheet,
            y,
            "Task Execution Details",
            [
                (
                    look.words_and_colour("core_states", name)[0],
                    number,
                    (
                        lambda x, y, name=name: sheet.rects(
                            [(x, y, SWATCH, 5.2)], look.words_and_colour("core_states", name)[1], False
                        )
                    ),
                )
                for name, number in self.reasons
                if f"cores.{name}" not in self.hide
            ]
            + [
                (line.label, line.text, swatch(sheet, line))
                for line in self.states_shown
                if not (self.by_reason and line.key == "cores.failed")
            ]
            + [("next worker", "", takes_over)] * bool((pixels == timeline.BORDER).any()),
            f"one row is {self.one}",
        )
        y = math.ceil(y * sheet.dpi / 72 - 1e-6) * 72 / sheet.dpi
        sheet.image(self.coloured(pixels), x.start, y, width * 72 / sheet.dpi, self.height)
        for t, _ in times:
            sheet.line([(x(t), y + self.height), (x(t), y + self.height + 2)], "axis", look.HAIR)
        sheet.line([(x.start, y + self.height), (x.end, y + self.height)], "axis", look.HAIR)
        for at, text in self.places:
            sheet.line([(x.start - 2, y + at), (x.start, y + at)], "axis", look.HAIR)
            sheet.text(
                x.start - 3,
                y + at + 2.4 if rows.starts and "worker" in text else min(y + at + 2.4, y + self.height),
                text,
                "end",
            )
        return y + self.height

    def coloured(self, pixels):
        """The colours of the states, with the same stripes as in the legend where there is room for them."""
        table = np.full((256, 3), 255, np.uint8)
        dots = lambda colour: np.round(np.array(colour) * 255).astype(np.uint8)
        table[timeline.BORDER] = dots(look.rgb("limit"))
        striped = []
        for n, name in enumerate(timeline.STATES):
            word = "worker lost" if self.by_reason and name == "failed" else name
            colour = look.words_and_colour("core_states", word)[1]
            if f"cores.{word}" in self.hide:
                table[n] = 255 if name == "idle" else dots(look.rgb("other"))
                continue
            table[n] = dots(look.rgb(colour))
            if look.texture(colour):
                striped.append((n, colour))
        out = table[pixels]
        across = self.sheet.dpi / look.STRIPES
        thick = look.STYLE["print"]["width"] / 72 * self.sheet.dpi * math.sqrt(2)
        down, along = np.arange(pixels.shape[0])[:, None], np.arange(pixels.shape[1])[None, :]
        for n, colour in striped:
            wide = wide_parts(pixels == n, self.sheet.pixels(STRIPED))
            lines = ACROSS[look.texture(colour)](along, down) % across < thick
            out[wide & lines] = dots(look.stripe(colour))
        return out


# What grows from stripe to stripe for each texture, from the place along and down
ACROSS = {"/": lambda x, y: x + y, "\\": lambda x, y: x - y, "-": lambda x, y: y, "|": lambda x, y: x}
STRIPED = 2.6  # points.  A mark is at least this wide and high when it has stripes in the picture


def wide_parts(mask, side):
    """The part of a mask that squares of this size inside of it can cover."""

    def squares(m):
        """How many points of each square are set."""
        total = np.zeros((m.shape[0] + 1, m.shape[1] + 1), np.int32)
        np.cumsum(np.cumsum(m, axis=0, dtype=np.int32), axis=1, out=total[1:, 1:])
        return total[side:, side:] - total[:-side, side:] - total[side:, :-side] + total[:-side, :-side]

    if min(mask.shape) < side:
        return np.zeros(mask.shape, bool)
    return squares(np.pad(squares(mask) == side * side, side - 1)) > 0


# --------------------------------------------------------------------------------------------- plots of other things


def histogram(sheet, y, title, quiet, found, height, colour, log, write, marks=(), scale=None, last=True, good=SECONDS):
    """Bars over a range of values, on a scale of equal ratios or of equal steps.  found has the columns low, high and
    count.
    """
    limits = scale or (found["low"].min(), found["high"].max())
    _, ticks, _ = value_scale(found["count"].max(), 0, 0, height, whole=True)
    left = max(sheet.measure(text) for _, text in ticks) + 3.5
    y = legend(sheet, y, title, [], quiet)
    x = (LogScale if log else Scale)(*limits, left, sheet.width - RIGHT)
    # the marks have their words above the bars, from the right, each in a line of its own when they would touch
    lines = []
    for value, text in sorted(marks, reverse=True):
        if limits[0] <= value <= limits[1]:
            at, long = x(value), sheet.measure(text) + 5
            over = at + long > sheet.width
            begin, end = (at - long, at) if over else (at, at + long)
            level = lines[-1][2] + 1 if lines and end > lines[-1][3] else 0
            lines.append((at, over, level, begin, text))
    above = 8.5 * (max(level for _, _, level, _, _ in lines) + 1) if lines else 0
    y += above
    up, ticks, _ = value_scale(found["count"].max(), 0, y, y + height, whole=True)
    grid(sheet, x, up, [], ticks, y, height)
    wide = [(x(a), x(b) - x(a), up(n)) for a, b, n in found.select("low", "high", "count").iter_rows() if n]
    sheet.rects(
        [
            (
                a + (0.25 if w > 2 else 0),
                min(top, up(0) - 0.8),
                max(0.8, w - (0.5 if w > 2 else 0)),
                max(0.8, up(0) - top),
            )
            for a, w, top in wide
        ],
        colour,
        texture="",
    )
    for at, over, level, _, text in lines:
        sheet.line([(at, y - above + 8.5 * level + 1), (at, y + height)], "limit", look.HAIR)
        sheet.text(
            at + (-2.5 if over else 2.5), y - above + 8.5 * level + 6.5, text, "end" if over else "start", halo=True
        )
    y += height
    if last:
        time_labels(sheet, x, y, log_ticks(x, write, sheet.measure, good) if log else write(x))
        y += AXIS
    return y


# What the values of a distribution are, how they are written, and the round marks of the axis
VALUES = {
    "execution": "attempt that succeeded",
    "waiting": "wait",
    "response": "task",
    "time until lost": "attempt that failed",
    "retrieval": "attempt",
    "input size": "file",
    "output size": "file",
    "transfer speed": "transfer",
    "retention": "file",
    "other retention": "file",
    "most copies": "file",
}
COUNTS = [[1, 10, 100, 1000, 10000], [2, 5, 20, 50, 200, 500, 2000, 5000], [3, 4, 30, 300]]


def draw_distribution(sheet, results, what):
    """The bars of a distribution, which is the same picture for times, sizes and speeds."""
    (result,) = results.values()
    found, whole = result.tables["main"], result.tables["summary"].row(0, named=True)
    bars_ = found.filter(pl.col("low") > 0)
    none, one = result.counted - bars_["count"].sum(), VALUES[what]
    if not len(bars_):
        raise NothingToDraw(
            "Nothing of this kind took any time that the log can show"
            if none and not what.endswith("size")
            else "Nothing of this kind is in this time range"
        )
    title, colour, _ = look.words_and_colour("distribution", what)
    write, good = (
        (size, BYTES)
        if what.endswith("size")
        else (lambda v: f"{size(v)}/s", BYTES)
        if what == "transfer speed"
        else (level, COUNTS)
        if what == "most copies"
        else (duration, SECONDS)
    )
    many = one.replace("attempt", "attempts") if one.startswith("attempt") else f"{one}s"
    sheet.height = histogram(
        sheet,
        0,
        title,
        some(result.counted, one, many),
        bars_,
        76 if sheet.width < 360 else 88,
        colour,
        True,
        write,
        [(whole["p50"], f"median {write(whole['p50'])}"), (whole["p99"], f"99% {within(write(whole['p99']))}")],
        good=good,
    )
    if not none:
        return []
    return [
        f"Not shown, {count(none)} that {'is' if none == 1 else 'are'} empty."
        if what.endswith("size")
        else f"Not shown, {count(none)} that took no time that the log can show."
    ]


times = sizes = draw_distribution


def tries(sheet, results):
    found = results["tries"].tables["main"]
    if not len(found):
        raise NothingToDraw("No task ended in this time range")
    import polars as pl

    most, least = max(5, found["attempts"].max()), found["attempts"].min()
    once = found.filter(pl.col("attempts") == 1)["tasks"].sum()
    # Many different numbers are put together, in groups that grow
    ends = list(range(least, most + 1)) if most <= 20 else [n for n in GROUP_ENDS if n >= least and n < most] + [most]
    begins = [least, *(n + 1 for n in ends[:-1])]
    groups = [found.filter(pl.col("attempts").is_between(a, b))["tasks"].sum() for a, b in zip(begins, ends)]
    bars_ = pl.DataFrame(
        {"low": [n - 0.5 for n in range(len(ends))], "high": [n + 0.5 for n in range(len(ends))], "count": groups}
    )
    every, tasks = max(1, round(len(ends) / 8)), results["tries"].counted
    sent_once = part_of(once, once, "task") if once == tasks else f"{percent(once, tasks)} of {some(tasks, 'task')}"
    words = lambda x: [
        (n, "never sent" if b == 0 else count(a) if a == b else f"{count(a)} to {count(b)}")
        for n, (a, b) in enumerate(zip(begins, ends))
        if n == 0 or b % every == 0 or most > 20
    ]
    sheet.height = histogram(
        sheet,
        0,
        "Tasks by their number of attempts",
        f"{sent_once} {'was' if tasks == 1 else 'were'} sent once",
        bars_,
        76,
        "neutral",
        False,
        words,
        scale=(-0.5, len(ends) - 0.5),
    )


GROUP_ENDS = (0, 1, 3, 10, 30, 100, 300, 1000, 3000, 10000)


def labelled_bars(sheet, y, rows, most, height=5.5):
    """Bars that go to the right, each below its words.

    A row is (name, more words, number, [(value, colour, whether it has stripes)]).
    """
    for name, more, number, parts in rows:
        x = sheet.text(0, y + 6, cut_to_fit(sheet, name, sheet.width - 2 - sheet.measure(more)))
        if more:
            sheet.text(x, y + 6, more, colour="quiet")
        at, base = 0.0, y + 8.2
        room = sheet.width - sheet.measure(number, bold=True) - 6
        for value, colour, *hatched in parts:
            if value:
                long = max(0.8, value / most * room)
                sheet.rects([(at, base, long, height)], colour, any(hatched))
                at += long
        sheet.text(at + 3, base + height / 2 + 2.5, number, bold=True)
        y = base + height + 4
    return y


MOST_ROWS = 12


def categories(sheet, results):
    found = results["categories"].tables["main"]
    if not len(found):
        raise NothingToDraw("No task ended in this time range")
    import polars as pl

    found = found.with_columns(all=pl.col("useful_core_s") + pl.col("lost_core_s")).sort(
        "all", "category", descending=[True, False], nulls_last=True
    )
    shown, rest = found.head(MOST_ROWS), found[MOST_ROWS:]
    mark = lambda colour: lambda x, y: sheet.rects([(x, y, SWATCH, 5.2)], colour)
    y = (
        legend(
            sheet,
            0,
            "Core time by category",
            [("succeeded", "", mark("success")), ("failed", "", mark("failed"))],
        )
        + 1
    )
    rows = [
        (
            r["category"],
            f", {some(r['tasks'], 'task')}"
            + (
                f", {count(r['failed_attempts'])} of {some(r['attempts'], 'attempt')} failed"
                if r["failed_attempts"]
                else ""
            ),
            core_time(r["useful_core_s"])
            + (f", {core_time(r['lost_core_s'])} in failed attempts" if r["lost_core_s"] else ""),
            [(r["useful_core_s"], "success"), (r["lost_core_s"], "failed")],
        )
        for r in shown.iter_rows(named=True)
    ]
    sheet.height = labelled_bars(sheet, y, rows, max(shown["all"].max(), 1e-9))
    if not len(rest):
        return []
    less = "as much core time as the last one here or less" if rest["all"][0] == shown["all"][-1] else "less core time"
    return [f"Not shown, {some(len(rest), 'category', 'categories')} with {less}."]


def waits(sheet, results):
    found, idle = results["waits"].tables["main"], results["idle"].tables["time"]
    rows = [
        (
            look.words_and_colour("wait_states", r["state"])[0],
            "",
            percent(r["share"], 1),
            [(r["share"], "neutral")],
        )
        for r in found.iter_rows(named=True)
        if r["seconds"]
    ]
    free = [
        (
            look.words_and_colour("idle_states", r["state"])[0],
            "",
            f"{percent(r['share'], 1)}, {core_time(r['core_s'])}",
            [(r["share"], *look.words_and_colour("idle_states", r["state"])[1:])],
        )
        for r in idle.iter_rows(named=True)
        if r["share"] is not None
    ]
    if not rows and not free:
        raise NothingToDraw("No task waited and no core was idle in this time range")
    y = 0.0
    if rows:
        y = (
            labelled_bars(sheet, legend(sheet, y, "Time in the queue, by the state at that time", []) + 0.5, rows, 1)
            + 1
        )
    if free:
        y = labelled_bars(sheet, legend(sheet, y, CHARTS["idle-cores"]["rows"]["idle"]["label"], []) + 0.5, free, 1)
    sheet.height = y
    return []


def routes(sheet, results):
    found = results["routes"].tables["main"]
    if not len(found):
        raise NothingToDraw("No transfer ended in this time range")
    rows = [
        (
            f"{look.words_and_colour('routes', r['route'])[0]}, {look.words_and_colour('routes', r['purpose'])[0]}",
            f", {some(r['transfers'], 'transfer')}" + (f", {count(r['failed'])} failed" if r["failed"] else ""),
            size(r["bytes"]),
            [(r["bytes"], *look.words_and_colour("routes", r["purpose"])[1:])],
        )
        for r in found.iter_rows(named=True)
    ]
    sheet.height = labelled_bars(
        sheet, legend(sheet, 0, "Size by the way and the purpose", []) + 0.5, rows, max(found["bytes"].max(), 1)
    )


def failures(sheet, results):
    found = results["peers"].tables["errors"]
    if not len(found):
        raise NothingToDraw("No transfer between workers failed in this time range")
    rows = [
        (
            look.words_and_colour("peer_transfers", r["cause"])[0],
            f", {'on one machine' if r['same_machine'] else 'across machines'}, from {some(r['sources'], 'machine')}",
            count(r["transfers"]),
            [(r["transfers"], "failed")],
        )
        for r in found.iter_rows(named=True)
    ]
    sheet.height = labelled_bars(
        sheet, legend(sheet, 0, "Failed transfers by their error", []) + 0.5, rows, found["transfers"].max()
    )


def hits(sheet, results):
    found = results["hits"].tables["main"]
    if not len(found):
        raise NothingToDraw("No attempt with an input was sent in this time range")
    y = 0.0
    for kind in found["kind"].unique(maintain_order=True):
        rows = [
            (
                look.words_and_colour("cache_hits", r["source"] or "unknown")[0],
                f", {size(r['bytes'])}",
                f"{percent(r['share'], 1)}, {count(r['inputs'])}",
                [(r["share"], *look.words_and_colour("cache_hits", r["source"] or "unknown")[1:])],
            )
            for r in found.filter(pl.col("kind").eq_missing(kind)).iter_rows(named=True)
        ]
        y = (
            labelled_bars(
                sheet,
                legend(sheet, y, capital(look.words_and_colour("cached_bytes", kind or "unknown")[0]), []) + 0.5,
                rows,
                1,
            )
            + 1
        )
    sheet.height = y


def capital(text):
    return text[:1].upper() + text[1:]


# The form of each group, so that it can be told apart without its colour.  The words and the colours are those of
# style.json
FORMS = {  # those of connections that never got a task are open in the middle
    "stayed to the end": "o",
    "idle exit": "o",
    "released": "s",
    "lost": "X",
    "kicked": "^",
    "no heartbeat": "v",
    "unknown": "P",
}


UNUSED, LIMIT = "never used", "until the end"  # the two entries of the legend that are no reason to leave


def lifetimes(sheet, results, hide, length):
    result = results["stays"]
    groups, (a, b) = result.tables["groups"], result.window
    if not len(groups):
        raise NothingToDraw("No worker was connected in this time range")
    looks = {
        name: (*look.words_and_colour("lifetimes", name, "failed-3"), FORMS.get(name, "D")) for name in groups["group"]
    }
    told = note_on_missing_lines(set(hide), {f"length.{name}" for name in (*looks, UNUSED, LIMIT)})
    shown, unused = (
        groups.filter(~pl.concat_str(pl.lit("length."), "group").is_in(list(hide))),
        groups["joined_unused"].sum(),
    )

    def dot(name, x, y, side, hollow=False):
        _, colour, _, form = looks[name]
        sheet.dots(x, y, colour, form, side, hollow)

    mark = lambda name: lambda x, y: dot(name, [x + SWATCH / 2], [y + 2.6], 3.4)
    height = 96 if sheet.width < 360 else 110
    y = legend(
        sheet,
        0,
        "Length of each connection, at the moment when it began",
        [(looks[name][0], count(n), mark(name)) for name, n in shown.select("group", "joined").iter_rows()]
        + [
            (look.words_and_colour("lifetimes", name)[0], number, draw)
            for name, number, draw in (
                (
                    UNUSED,
                    count(unused),
                    lambda x, y: sheet.dots([x + SWATCH / 2], [y + 2.6], "neutral", "o", 3.4, True),
                ),
                (LIMIT, "", lambda x, y: sheet.line([(x, y + 2.6), (x + SWATCH, y + 2.6)], "limit", look.HAIR, DASH)),
            )
            if f"length.{name}" not in hide and (unused or name != UNUSED)
        ],
    )
    # A scale of equal ratios, since most workers of a bad run stay for seconds and a few for hours
    found = result.tables["main"].filter(pl.col("connected").is_between(a, b))
    known = found.filter(pl.col("lifetime") > 0)["lifetime"]
    low = max(0.1, min(1.0, known.min() if len(known) else 1.0))
    up = LogScale(low, max(length * 1.1, low * 10), y + height - 1, y + 2)
    marks = [(t, text) for t, text in log_ticks(up, duration, lambda text: 9)]
    x = Scale(a, b, max(sheet.measure(text) for _, text in marks) + 3.5, sheet.width - RIGHT)
    ticks = time_ticks(x, sheet.measure)
    grid(sheet, x, up, ticks, marks, y, height)
    # A worker that stays to the end of the run lies on this line, and no dot is above it
    if f"length.{LIMIT}" not in hide:
        sheet.line(
            [(x(t), up(max(length - t, low))) for t in np.linspace(a, b, 101)],
            "limit",
            look.HAIR,
            DASH,
            (x.start, y, x.end - x.start, height),
        )
    sheet.line([(x.start, y + height), (x.end, y + height)], "axis", look.HAIR)
    for name in shown["group"]:
        for used in (False, True) if f"length.{UNUSED}" not in hide else (True,):
            rows = found.filter((pl.col("group") == name) & (pl.col("used") == used))
            dot(name, [x(t) for t in rows["connected"]], [up(max(v, low)) for v in rows["lifetime"]], 2.6, not used)
    time_labels(sheet, x, y + height, ticks)
    sheet.height = y + height + AXIS
    return told


def scale_bar(sheet, y, title, colour, low, high, more, parts):
    """The words above a picture with the steps of its colour."""
    x = sheet.text(0, y + 6.5, title, bold=True) + 7
    if x + sheet.measure(low) + 40 + sheet.measure(high) + 6 > sheet.width:
        x, y = 0, y + HEAD
    x += sheet.text(x, y + 6.5, low, colour="quiet") + 3
    for n, part in enumerate(parts):
        sheet.rects([(x + n * 40 / len(parts), y + 1.4, 40 / len(parts), 5.2)], f"{colour}@{part}", texture="")
    x += 43 + sheet.text(x + 43, y + 6.5, high, colour="quiet") + 8
    for words, draw in more:
        long = SWATCH + 2.5 + sheet.measure(words)
        if x + long > sheet.width - 1:
            x, y = 0, y + HEAD
        draw(x, y + 1.4)
        x += SWATCH + 2.5 + sheet.text(x + SWATCH + 2.5, y + 6.5, words, colour="quiet") + 8
    return y + HEAD + 1.5


def machines(sheet, results, show, order):
    """A row for each machine and a column for each bucket, with the steps of the colour of the page."""
    result = results["map"]
    cells, spans = result.tables["main"], result.tables["times"]
    rows = result.tables["rows"].filter(
        pl.col("row").is_in(cells["row"].unique().implode())
    )  # those with a worker in this window
    if not len(rows):
        raise NothingToDraw("No worker was connected in this time range")
    edges, n = np.append(spans["start"].to_numpy(), spans["end"][-1]), len(rows)
    step = np.full((n, len(spans)), 255, np.uint8)
    place = np.zeros(rows["row"].max() + 1, np.int64)
    place[rows["row"].to_numpy()] = np.arange(n)
    step[place[cells["row"].to_numpy()], cells["bucket"].to_numpy()] = [hosts_.ramp_step(v) for v in cells[show]]
    inks = [f"{hosts_.RAMP[show]}@{part}/idle" for part in hosts_.FILLED]

    y = legend(
        sheet,
        0,
        f"{SHOWS[show]}, part of the connected ones",
        [
            (words, "", lambda x, y, k=k: sheet.rects([(x, y, SWATCH, 5.2)], inks[k], texture=""))
            for k, words in enumerate(hosts_.STEPS)
        ],
    )
    height = min(max(60, 9 * n), 150 if sheet.width < 360 else 170)
    each = height / n
    label = each >= 7.4 and rows["machines"].max() == 1
    called = hosts_.host_labels(rows["first"].to_list(), hosts_.ROW) if label else []
    left = (
        max(sheet.measure(h, look.SMALL) for h in called) + 3.5
        if label
        else max(sheet.measure(count(n)), sheet.measure("1")) + 3.5
    )
    x = Scale(*result.window, left, sheet.width - RIGHT)
    # Every pixel of the picture belongs to one row and one bucket
    high, wide = sheet.pixels(height), sheet.pixels(x.end - x.start)
    r = ((np.arange(high) + 0.5) / high * n).astype(int)
    c = np.clip(
        np.searchsorted(
            edges,
            result.window[0] + (np.arange(wide) + 0.5) / wide * (result.window[1] - result.window[0]),
            side="right",
        )
        - 1,
        0,
        len(spans) - 1,
    )
    table = np.full((256, 3), 255, np.uint8)
    table[: len(inks)] = [np.round(np.array(look.rgb(ink)) * 255) for ink in inks]
    sheet.image(table[step[r][:, c]], x.start, y, wide * 72 / sheet.dpi, high * 72 / sheet.dpi)
    if label:
        for k, h in enumerate(called):
            sheet.text(left - 3, y + (k + 0.5) * each + 2.3, h, "end", look.SMALL)
    else:
        sheet.text(left - 3, y + 5.6, "1", "end")
        sheet.text(left - 3, y + height, count(n), "end")
    sheet.line([(x.start, y), (x.start, y + height), (x.end, y + height)], "axis", look.HAIR)
    time_labels(sheet, x, y + height, time_ticks(x, sheet.measure))
    sheet.height = y + height + AXIS
    there, by = (
        rows["machines"].sum(),
        {
            "first": "their first connection",
            "name": "their names",
            "lost": "their core time in failed attempts, the most first",
        }[order],
    )
    most = rows["machines"].max()
    return [
        (
            f"One row is {'a machine' if most == 1 else f'{count(most)} machines'}, {count(there)} of them in "
            f"the order of {by}.  An empty place is no worker."
        )
    ]


def matrix(sheet, results, show):
    found = results["pairs"].tables["main"]
    if not len(found):
        raise NothingToDraw("No worker sent a file to another in this time range")
    names = sorted(set(found["source"]) | set(found["target"]), key=natural)
    place, n = {h: k for k, h in enumerate(names)}, len(names)
    fills = {
        (place[source], place[target]): hosts_.cell_colour(show, *rest)
        for source, target, *rest in found.select(
            "source", "target", "transfers", "failed", "bytes", "speed"
        ).iter_rows()
    }
    there, room = set(fills.values()), min(sheet.width - RIGHT - 20, 260) / n
    mark = lambda colour: lambda x, y: sheet.rects([(x, y, SWATCH, 5.2)], colour, texture="")
    crossed = lambda x, y: (mark(hosts_.SOME_FAILED)(x, y), draw_cross(sheet, x + 2, y, 5.2) if room >= 3 else None)
    more = [
        (words, draw)
        for colour, words, draw in (
            (hosts_.SMALL, "only files below 1 MiB", mark(hosts_.SMALL)),
            (hosts_.SOME_FAILED, "some failed", crossed),
            ("failed", "all failed", mark("failed")),
        )
        if colour in there
    ]
    if any(colour.startswith("transfer") for colour in there):
        title, steps, every = (
            ("Bytes from row to column", hosts_.SIZES, "")
            if show == "bytes"
            else ("Speed from row to column", hosts_.SPEEDS, "/s")
        )
        y = scale_bar(
            sheet,
            0,
            title,
            "transfer",
            f"below {size(steps[1])}{every}",
            f"{size(steps[-1])}{every} or more",
            more,
            hosts_.PARTS,
        )
    else:
        y = legend(sheet, 0, "Transfers from row to column", [(words, "", draw) for words, draw in more])
    label = n <= 24
    called = hosts_.host_labels(names, hosts_.CELL) if label else []
    left = max(sheet.measure(h, look.SMALL) for h in called) + 3.5 if label else sheet.measure(count(n)) + 3.5
    side = min(sheet.width - RIGHT - left, 260)
    each = side / n
    sheet.rects([(left, y, side, side)], "page", texture="")
    inks = {colour: np.round(np.array(look.rgb(colour)) * 255).astype(np.uint8) for colour in {"page", *there}}
    cells = np.full((n, n, 3), inks["page"], np.uint8)
    for at, colour in fills.items():
        cells[at] = inks[colour]
    dots = sheet.pixels(side)
    at = np.minimum((np.arange(dots) + 0.5) / dots * n, n - 1e-9).astype(int)
    sheet.image(cells[at][:, at], left, y, side, side)
    if room >= 3:
        for (r, c), colour in fills.items():
            if colour == hosts_.SOME_FAILED:  # the darker grey says it too, but a cross needs no legend
                draw_cross(
                    sheet,
                    left + c * each + each / 2 - min(each, 5.2) / 2,
                    y + r * each + each / 2 - min(each, 5.2) / 2,
                    min(each, 5.2),
                )
    if label:
        for k, h in enumerate(called):
            sheet.text(left - 3, y + (k + 0.5) * each + 2.3, h, "end", look.SMALL)
        y += side
        sheet.text(left, y + 8, "The columns are in the same order", colour="quiet")
    else:
        sheet.text(left - 3, y + 5.6, "1", "end")
        sheet.text(left - 3, y + side, count(n), "end")
        y += side
        sheet.text(left, y + 8, f"{count(n)} machines, the columns in the same order", colour="quiet")
    sheet.height = y + 10
    return (
        [
            (
                f"The steps of the colour begin at {', '.join(size(v) for v in steps[1:-1])} and "
                f"{size(steps[-1])}{' for each second' if every else ''}, as on the page."
            )
        ]
        if any(colour.startswith("transfer") for colour in there)
        else []
    )


def draw_cross(sheet, x, y, side):
    inset = side * 0.2
    for a, b in (
        ((x + inset, y + inset), (x + side - inset, y + side - inset)),
        ((x + inset, y + side - inset), (x + side - inset, y + inset)),
    ):
        sheet.line([a, b], "failed", 0.7)


# -------------------------------------------------------------------------------------------------- what feeds what

MOST_BOXES = 30


def columns_of(nodes, edges):
    """The column of each box, which is the longest way that leads to it.  A way back in a circle does not count."""
    before, column, open_ = {n: [s for s, t in edges if t == n and s != t] for n in nodes}, {}, set()

    def find(n):
        if n in column:
            return column[n]
        if n in open_:
            return -1
        open_.add(n)
        at = max([-1, *(find(s) for s in before[n])]) + 1
        open_.discard(n)
        column[n] = at
        return at

    for n in nodes:
        find(n)
    return column


def dependencies(sheet, results):
    result = results["feeds"]
    nodes = {r["category"]: r for r in result.tables["nodes"].iter_rows(named=True)}
    edges = {(r["source"], r["target"]): r for r in result.tables["edges"].iter_rows(named=True)}
    if not edges:
        raise NothingToDraw("No task reads a file that another one made")
    if len(nodes) > MOST_BOXES:
        raise NoRoom(f"There are {len(nodes)} categories, more than there are boxes for.  The csv file has them all")
    column = columns_of(list(nodes), list(edges))
    across, others = max(column.values()) + 1, [e for e in edges if e[0] != e[1]]
    wide = min(96.0, (sheet.width - 1 - 34 * (across - 1)) / across)
    if wide < 46:
        wider = "Make it as wide as both columns, or take" if sheet.width < PAGE * 72 else "Take"
        raise NoRoom(
            f"It has {across} kinds of tasks beside each other, which do not fit into {sheet.width / 72:g} inches.  "
            f"{wider} the csv file"
        )
    gap = min(90.0, (sheet.width - 1 - across * wide) / max(across - 1, 1)) if across > 1 else 0
    left = lambda c: c * (wide + gap) + 0.5
    high, space, lane = 28.0, 13.0, 8.0
    # A band that goes past a column gets a place of its own there, so it is never hidden behind a box
    lists = [
        [("box", n) for n in nodes if column[n] == c] + [("lane", e) for e in others if column[e[0]] < c < column[e[1]]]
        for c in range(across)
    ]
    sizes = [sum((high if what == "box" else lane) + space for what, _ in rows) - space for rows in lists]
    height, box, way = max(sizes) + 12, {}, {}
    for c, rows in enumerate(lists):
        y = 10 + (height - 12 - sizes[c]) / 2
        for what, name in rows:
            if what == "box":
                box[name] = y
            else:
                way.setdefault(name, []).append((c, y + lane / 2))
            y += (high if what == "box" else lane) + space

    def port(e, side):
        """Bands that leave or reach one box stand below each other there, in the order of where they go."""
        near = lambda o: (way[o][0] if side == 0 else way[o][-1])[1] if o in way else box[o[1 - side]] + high / 2
        mine = sorted((o for o in others if o[side] == e[side]), key=near)
        return box[e[side]] + high * (mine.index(e) + 1) / (len(mine) + 1)

    strongest, words = max(r["bytes"] or 0 for r in edges.values()) or 1, {}
    for e in others:
        stops = [
            (left(column[e[0]]) + wide, port(e, 0)),
            *(p for c, y in way.get(e, []) for p in ((left(c), y), (left(c) + wide, y))),
            (left(column[e[1]]), port(e, 1)),
        ]
        points = [stops[0]]
        for (a, b), (c, d) in zip(stops, stops[1:]):
            bend = 0 if b == d else abs(c - a) / 2
            points += [(a + bend, b), (c - bend, d), (c, d)]
        thick = 0.8 + 4 * math.sqrt((edges[e]["bytes"] or 0) / strongest)
        sheet.curve(points, "transfer@0.45", thick)
        words.setdefault(column[e[0]], []).append(
            [
                (stops[0][0] + stops[1][0]) / 2,
                (stops[0][1] + stops[1][1]) / 2 - thick / 2 - 1.8,
                size(edges[e]["bytes"]),
            ]
        )
    called = dict(zip(nodes, short_names(sheet, nodes, wide - 7, look.SMALL, True)))
    for n, y in box.items():
        x, about, own = left(column[n]), nodes[n], edges.get((n, n))
        sheet.rects([(x, y, wide, high)], "card", texture="")
        sheet.line([(x, y), (x + wide, y), (x + wide, y + high), (x, y + high), (x, y)], "axis", look.HAIR)
        sheet.text(x + 4, y + 8, called[n], size=look.SMALL, bold=True)
        sheet.text(x + 4, y + 16, some(about["tasks"], "task"), size=look.SMALL)
        last = (
            f"{some(about['failed_attempts'], 'failed attempt')}"
            if about["failed_attempts"]
            else f"feeds itself, {some(own['files'], 'file')}"
            if own
            else ""
        )
        sheet.text(x + 4, y + 24, cut_to_fit(sheet, last, wide - 6, look.SMALL), size=look.SMALL, colour="quiet")
    for texts in words.values():
        last = -math.inf
        for x, y, text in sorted(texts, key=lambda t: t[1]):
            last = max(y, last + 8)
            sheet.text(x, last, text, "middle")
            height = max(height, last + 3)
    sheet.height = height
    return []
