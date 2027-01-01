"""Figures for papers, made of the same metrics and the same style.json as the pages.

    make(facts, name, kind, width, window, where)       the bytes of a PDF, SVG or PNG file
    data(facts, name, window, where)                    the same numbers as a table

A figure is one column of a paper wide, which is 3.33 inches, or two columns, which are 7 inches.  matplotlib is loaded
when the first figure is made and not before.
"""

import hashlib
import re
from collections import namedtuple

import polars as pl

from ..formatting import count, duration, listed
from ..metrics import METRICS, compute
from .charts import FIGURES

COLUMN, PAGE = 3.33, 7.0  # inches
DPI = {"pdf": 600, "svg": 600, "png": 300}
CALLED = {"host": "machine"}
Answer = namedtuple("Answer", "figure results notes window")
Part = namedtuple("Part", ["facts", "run", "window", "where"])  # what a file is about, where run is the name of the run


class NothingToDraw(ValueError):
    """There is nothing to draw, with the reason."""


class NoRoom(NothingToDraw):
    """There is something, and it does not fit on the sheet."""


def names():
    """All figures as (name, choice) pairs.  A choice that is only another order is not a figure of its own."""
    return [(figure.id, choice) for figure in FIGURES.values() for choice in figure.every or [None]]


def ask(facts, name, window=None, where=None, choice=None):
    """The answers of the metrics of a figure, and the values of its choices.

    A filter that a metric does not have is left out there and named in the notes, as on the page.
    """
    if name not in FIGURES:
        raise ValueError(f"There is no figure {name}")
    figure = FIGURES[name]
    choice = figure.chosen(choice)
    where, results, notes, left = {k: list(v) for k, v in (where or {}).items() if v}, {}, {}, {}
    for key, part in figure.ask.items():
        usable = dict(part.where)
        for by, values in where.items():
            if by not in METRICS[part.metric].filters:
                left.setdefault(part.what, []).append(CALLED.get(by, by))
            elif by in usable:  # both have to hold.  A word that nothing has leaves nothing
                usable[by] = [v for v in usable[by] if v in values] or [""]
            else:
                usable[by] = values
        r = results[key] = compute(
            facts, part.metric, window, usable, **(part.params(*choice) if callable(part.params) else part.params)
        )
        left.setdefault(part.what, []).extend(CALLED.get(by, by) for by in r.no_effect if by in where)
        for n, why in r.left_out:
            one = re.sub(r"^((?:recovery )?(?:attempt|task|transfer|worker|check|value|event))s\b", r"\1", why)
            notes[why] = f"Not shown, {count(n)} {one if n == 1 else why}."
        notes.update(
            (check, f"Take care, a check of the log does not hold, which is that {check}.  These numbers depend on it.")
            for check in r.failed_checks
        )
    for what, by in ((what, by) for what, by in left.items() if by):
        notes[what] = (
            f"{what} cannot be limited to a {' or a '.join(dict.fromkeys(by))}, "
            "so they do not follow that part of the filter."
        )
    if window and name == "dependencies":
        notes["whole"] = "This figure is about the whole run, and the time range has no effect."
    return Answer(figure, results, list(notes.values()), next(iter(results.values())).window), choice, where


def make(
    facts, name, kind="pdf", width=COLUMN, window=None, where=None, choice=None, hide=(), dpi=None, run="", title=False
):
    """The bytes of a figure, and notes on what it does not show.  run is the name of the run for the information in the
    file, and with title it is also written below the figure.  hide switches lines off, each as row.line like on the
    page.
    """
    from . import canvas, draw
    from .lines import known_lines

    if kind not in canvas.KINDS:
        raise ValueError(f"There is no format {kind}, only {', '.join(canvas.KINDS)}")
    answer, choice, where = ask(facts, name, window, where, choice)
    with canvas.ready() as said:
        sheet = canvas.Canvas(width, dpi or DPI[kind])
        about, notes = which_part(*part_shown(name, facts, run, window, where)), list(answer.notes)
        try:
            notes += draw.figure(sheet, answer, facts, where, choice, set(hide))
        except NothingToDraw as error:
            place = "this time range" if is_part(facts, window) else "this run"
            raise type(error)(
                str(error).replace("this time range", place + " with this filter" * bool(where))
            ) from None
        if sheet.cuts_words():
            notes.append(
                f"Some words do not fit into {width:g} inches.  One column has {COLUMN}, and two have {PAGE:g}."
            )
        # Whoever looks at the picture was not there when a line was switched off
        away = list(
            dict.fromkeys(f'"{words}"' for line, words in known_lines(answer, choice).items() if line in set(hide))
        )
        off = [f"Not shown, since {'it is' if len(away) == 1 else 'they are'} switched off, {listed(away, len(away))}."]
        for text in [note for note in notes if note.startswith("Not shown")] + off * bool(away) + [about] * title:
            draw.small_words(sheet, text)
        out = sheet.save(kind, answer.figure.title, about)
    return out, [*notes, *said]


def lines_there(facts, name, window=None, where=None, choice=None):
    """The lines of a figure that can be switched off, as {row.line: its words in the legend}."""
    from .lines import known_lines

    answer, choice, _ = ask(facts, name, window, where, choice)
    return known_lines(answer, choice)


def part_shown(name, facts, run="", window=None, where=None):
    """The part of a run that a figure really is about, without a filter and a range that it cannot have."""
    known = {by for part in FIGURES[name].ask.values() for by in METRICS[part.metric].filters}
    where = {by: values for by, values in (where or {}).items() if by in known and values}
    return Part(facts, run, None if name == "dependencies" else window, where)


def is_part(facts, window):
    return bool(window) and not (window[0] <= 0 and window[1] >= facts["run"]["duration_s"][0])


def file_suffix(part):
    """What stands at the end of the name of a file about a part of a run, so that it does not replace another one.

    A name of the log is cut and written in plain letters, and a few letters of its hash tell it from others then.
    """
    words = [f"{part.window[0]:.3f}-to-{part.window[1]:.3f}s"] if is_part(part.facts, part.window) else []
    words = [re.sub(r"\.?0+(?=-|s)", "", word) for word in words]
    for name, values in sorted((part.where or {}).items()):
        text = "-or-".join(sorted(map(str, values)))
        plain = re.sub(r"[^A-Za-z0-9_.]+", "-", text).strip("-.")[:24]
        words.append(f"{name}-{plain}" + (f"-{hashlib.sha1(text.encode()).hexdigest()[:6]}" if plain != text else ""))
    return "".join(f"-{word}" for word in words)


def width_suffix(width, kind):
    """The same for a figure that is not one column wide.  The numbers of a figure have no width."""
    if kind == "csv" or width == COLUMN:
        return ""
    return "-wide" if width == PAGE else f"-{width:g}in"


def hidden_suffix(hide):
    """The same for a figure without some of its lines, given as row.line."""
    if not hide:
        return ""
    text = "-".join(sorted(set(hide)))
    plain = re.sub(r"[^A-Za-z0-9.]+", "-", text).strip("-")
    return (
        f"-without-{plain}"
        if len(plain) <= 60
        else f"-without-{plain[:50]}-{hashlib.sha1(text.encode()).hexdigest()[:6]}"
    )


def which_part(facts, run, window, where):
    """A Part in words."""
    length = facts["run"]["duration_s"][0]
    part = f"from {duration(window[0])} to {duration(window[1])}" if is_part(facts, window) else "the whole run"
    only = "".join(f", {CALLED.get(name, name)} {' or '.join(map(str, values))}" for name, values in where.items())
    return (
        f"Run {run}, {part} of {duration(length)}{only}"
        if run and part != "the whole run"
        else f"Run {run}, {part}, {duration(length)}{only}"
        if run
        else f"{part[0].upper()}{part[1:]}, {duration(length)}{only}"
    )


def data(facts, name, window=None, where=None, choice=None):
    """The numbers of a figure as a table, and the same notes."""
    answer, choice, where = ask(facts, name, window, where, choice)
    if answer.figure.rows and not answer.figure.data:
        from .lines import as_table

        return as_table(answer), answer.notes
    if name == "timeline":
        return answer.figure.data(facts, answer.window, where), answer.notes
    return answer.figure.data(answer.results), answer.notes


def csv(frame, part=None):
    """A table as the bytes of a csv file.  Unknown values are empty.

    With a part the last columns say in each row what the file is about.
    """
    if part:
        range_ = "{:.15g} s to {:.15g} s".format(*part.window) if is_part(part.facts, part.window) else "the whole run"
        only = ", ".join(f"{name}={value}" for name, values in (part.where or {}).items() for value in values)
        frame = frame.with_columns(of_run=pl.lit(part.run), of_range=pl.lit(range_), of_filter=pl.lit(only))
    return frame.with_columns(pl.selectors.float().round(6)).write_csv().encode()
