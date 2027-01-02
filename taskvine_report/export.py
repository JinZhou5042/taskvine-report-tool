"""vine_report --export, which writes the figures of a log for a paper, and its numbers as csv files.

Every figure is made for itself.  One that does not work is named with the reason, the others are still made, and the
exit code is 1.  Nothing is written into vine-logs or .vine-report.
"""

import contextlib
import os
import pathlib
import re
import shlex

from .formatting import LABELS, count, duration, listed, some
from .store import FOLDER, LogError, common_folder, open_log, results_folder, run_folder
from .terminal import complain, either, logs_at, near, say

KINDS = ("pdf", "svg", "png")
UNITS = {"ms": 0.001, "s": 1, "min": 60, "m": 60, "h": 3600, "d": 86400}


OF_PAGE = {"connections": "sessions", "messages": "notices"}  # the lists that have another name on the page


class WrongCall(Exception):
    """Something in the call that cannot be done, in words."""


def add_options(p):
    """Adds the options of --export to the parser of the command, and returns them."""
    return [
        p.add_argument("-l", "--list", action="store_true", help="say which figures there are, and stop"),
        p.add_argument(
            "-f",
            "--figures",
            metavar="NAMES",
            action="append",
            help="names with commas between them, by default all.  Some have a choice, as in times:waiting",
        ),
        p.add_argument(
            "-t",
            "--format",
            metavar="KINDS",
            action="append",
            help="pdf, svg or png, or more than one with commas between them, by default pdf",
        ),
        p.add_argument(
            "-w",
            "--width",
            metavar="WIDTH",
            help=(
                "one for one column of 3.33 inches, which is the default, two for both columns with 7 inches, "
                "or a number of inches"
            ),
        ),
        p.add_argument(
            "--from",
            dest="begin",
            metavar="TIME",
            help="start of the time range since the start of the manager, as in 90, 90s or 1h30min",
        ),
        p.add_argument("--to", dest="end", metavar="TIME", help="end of the time range"),
        p.add_argument(
            "--where",
            action="append",
            metavar="NAME=VALUE",
            help=(
                "only what belongs to this category, host, worker, result, reason or kind.  It can be given "
                "more than once"
            ),
        ),
        p.add_argument(
            "--hide",
            action="append",
            metavar="LINE",
            help=(
                "leave a line out of all figures that have it, by its word in the legend, as in idle.  With the "
                "name of a figure before it only there, as in cores.idle.  More than one have commas between them"
            ),
        ),
        p.add_argument(
            "--csv",
            action="store_true",
            help=(
                "write the numbers of the figures as csv files, and nothing else.  With --format the figures are "
                "drawn too"
            ),
        ),
        p.add_argument(
            "--tables",
            metavar="NAMES",
            help="write whole lists as csv files, all or names with commas between them, as in tasks,attempts",
        ),
        p.add_argument(
            "--title",
            action="store_true",
            help="write the name of the run, the time range and the filter in small letters below each figure",
        ),
        p.add_argument(
            "-o", "--out", metavar="FOLDER", help="where the files go, by default the folder figures beside vine-logs"
        ),
        p.add_argument(
            "--dpi",
            type=int,
            help="dots for each inch of a png and of the pictures inside a pdf or svg, by default 300 and 600",
        ),
    ]


def write(args, paths):
    """Returns the exit code, which is 0 when everything that was asked for has been written."""
    if args.list:
        say("\n".join(listing()))
        return 0
    try:
        job = Job(args)
        for path in paths:
            check_path(path)
    except WrongCall as error:
        complain(f"vine_report: {error}")
        return 2
    logs, empty = logs_at(paths)
    root = common_folder(paths)
    broken = sum(job.run(log, os.path.relpath(run_folder(log), root) if len(logs) > 1 else ".") for log in logs)
    return 1 if broken or empty else 0


def check_path(path):
    """A path cannot be inside of the parsed logs, and the name of a figure is often meant for --figures."""
    from .figures.charts import FIGURES

    if FOLDER in pathlib.Path(os.path.realpath(path)).parts:
        raise WrongCall(f"{path} is inside of {FOLDER}, where only the parsed logs are.  Give the run directory")
    if re.split("[:,]", path)[0] in FIGURES and not os.path.exists(path):
        raise WrongCall(f"There is nothing at {path}.  The name of a figure goes behind -f, as in -f {path}")


def listing():
    from .figures.charts import FIGURES

    wide = max(len(name) for name in FIGURES)
    for figure in FIGURES.values():
        yield f"{figure.id:{wide}}  {figure.title}"
        for n, choice in enumerate(figure.choices):
            before = f"{figure.id}:" + (f"{as_one_word(next(iter(figure.choices[0].values)))}:" if n else "")
            yield f"{'':{wide}}  has a choice, {either(before + as_one_word(c) for c in choice.values)}"
        if figure.replaces:
            yield f"{'':{wide}}  replaces {figure.replaces}"


def as_one_word(choice):
    """A choice as one word for the shell and for the name of a file."""
    return choice.replace(" ", "-").replace(":", "-")


def seconds(text, name):
    """A length of time as people write it."""
    text = text.strip().lower()
    for unit, smaller in (("h", "min"), ("m|min", "s")):  # a last number has the next smaller unit, as in 2h30
        text = re.sub(rf"(\d\s*(?:{unit}))\s*(\d{{1,2}})$", rf"\1\2{smaller}", text)
    parts = re.findall(r"(\d+\.?\d*|\.\d+)\s*(ms|min|s|m|h|d)?", text)
    if (
        not parts
        or re.sub(r"\s", "", "".join(n + u for n, u in parts)) != re.sub(r"\s", "", text)
        or len(parts) > 1
        and not all(u for _, u in parts)
    ):
        raise WrongCall(f"{name} {text} is no time.  Write it as in 90, 90s or 1h30min")
    return sum(float(n) * UNITS[u or "s"] for n, u in parts)


def split(text):
    return [part.strip() for part in text.split(",") if part.strip()]


def known_name(name, names, what, before=""):
    """The name when there is such a one, else an error that says what there is.

    before is what stands before the name when somebody types it.
    """
    names = list(names)
    if name not in names:
        few = f", only {either(names)}" if 0 < len(names) <= 12 else ""
        raise WrongCall(f"There is no {what} {before}{name}{near(name, names, before) or few}")
    return name


def chosen_figures(text):
    """The figures that a name stands for, as pairs of a name and a choice.

    One that makes different figures by its first choice stands for all of them when it is given without one.
    """
    from .figures.charts import FIGURES

    name, _, choice = text.partition(":")
    for figure in FIGURES.values():  # a title of the page and the name of an old chart stand in the list too
        if name.lower() in map(str.lower, [figure.title, *split(figure.replaces or "")]) and name not in FIGURES:
            raise WrongCall(f"There is no figure {name}.  Did you mean {figure.id}")
    figure = FIGURES[known_name(name, FIGURES, "figure")]
    parts = choice.split(":") if choice else []
    if len(parts) > max(1, len(figure.choices)):
        raise WrongCall(f"The figure {name} has {some(len(figure.choices), 'choice')}, and {text} names {len(parts)}")
    for n, part in enumerate(parts):
        choices = {as_one_word(c): c for c in (figure.choices[n].values if figure.choices else ())}
        before = "".join(f"{as_one_word(word)}:" for word in [name, *parts[:n]])
        parts[n] = choices[known_name(as_one_word(part), choices, "figure", before)]
    return [(name, c) for c in ([":".join(parts) or None] if parts or not figure.every else figure.every)]


class Job:
    """What was asked for, checked before the first log is read."""

    def __init__(self, args):
        from . import figures
        from .figures.charts import FIGURES

        self.args, self.maker = args, figures
        self.csv, self.hide = args.csv, args.hide or []
        self.formats = (
            list(dict.fromkeys(split(",".join(args.format).lower())))
            if args.format
            else []
            if args.csv or (args.tables and args.figures is None)
            else ["pdf"]
        )
        for kind in self.formats:
            if kind == "csv":
                raise WrongCall("A csv file has the numbers of a figure, and --csv writes it")
            known_name(kind, KINDS, "format")
        for name in ("width", "dpi", "title", "hide"):
            if not self.formats and getattr(args, name):
                raise WrongCall(f"--{name} is about drawn figures, and this writes only csv files.  Add --format pdf")
        self.figures = [(name, choice) for name, choice in figures.names()] if self.formats or self.csv else []
        self.asked = []  # the figures of each name that was given.  One without its choice stands for several
        if args.figures is not None:
            self.asked = [chosen_figures(text) for text in dict.fromkeys(split(",".join(args.figures)))]
            self.figures = list(dict.fromkeys(pair for pairs in self.asked for pair in pairs))
            if not self.figures:
                raise WrongCall("--figures has no name")
        self.tables = []
        if args.tables:
            from .server.tables import LISTS

            self.tables = (
                list(LISTS)
                if args.tables.strip() == "all"
                else [known_name(OF_PAGE.get(name.lower(), name), LISTS, "list") for name in split(args.tables)]
            )
        width = args.width or "one"
        try:
            self.width = {"one": figures.COLUMN, "two": figures.PAGE}.get(width) or float(width)
        except ValueError:
            self.width = 0
        places = {place for name, _ in self.figures for place in (name, *FIGURES[name].row_ids)}
        for text in split(",".join(self.hide)):
            if "." in text:
                known_name(text.partition(".")[0], places, "figure or row of plots called")
        if not 2 <= self.width <= 20:
            raise WrongCall(f"The width {width} is not one, two, or a number of inches from 2 to 20")
        if args.dpi is not None and not 50 <= args.dpi <= 1200:
            raise WrongCall("--dpi goes from 50 to 1200")
        self.begin = seconds(args.begin, "--from") if args.begin else None
        self.end = seconds(args.end, "--to") if args.end else None
        if self.begin is not None and self.end is not None and self.end <= self.begin:
            raise WrongCall("--to is not after --from")
        from .metrics import FILTERS

        self.where = {}
        for text in args.where or []:
            name, is_there, value = text.partition("=")
            if not is_there:
                raise WrongCall(f"--where {text} has no =, write it as in category=hist")
            name = known_name({"machine": "host"}.get(name.strip(), name.strip()), FILTERS, "filter")
            self.where.setdefault(name, []).append(value)
        self.out = pathlib.Path(args.out) if args.out else None
        if self.out:
            check_folder(self.out)

    # ------------------------------------------------------------------------------------------------------- one log

    def run(self, log, place):
        """Writes everything for one log, with --out into this place there.  Returns how many things did not work."""
        try:
            parsed = open_log(log)
        except LogError as error:
            return self.fail(log, error)
        folder = self.out / place if self.out else results_folder(log).parent / "figures"
        say(f"{log}, to {folder}")
        broken = 0
        for n, facts in enumerate(parsed.runs, 1):
            inside = folder / f"run-{n}" if len(parsed.runs) > 1 else folder
            if len(parsed.runs) > 1:
                say(f"  Manager {n} of {len(parsed.runs)} in this log, to {inside}")
            name = results_folder(log).parent.resolve().name + (f", run {n}" if len(parsed.runs) > 1 else "")
            broken += self.one(facts, inside, name)
        return broken

    def one(self, facts, folder, run=""):
        """Writes everything for one run.  Returns how many things did not work."""
        was_there = folder.exists()
        try:
            part = self.part_of(facts, run)
            check_folder(folder)
            folder.mkdir(parents=True, exist_ok=True)
        except (WrongCall, OSError) as error:
            return self.fail("Nothing", error, "was written")
        try:
            return self.write_figures(part, folder) + self.write_tables(part, folder)
        except WrongCall as error:
            return self.fail("Nothing", error, "was written")
        finally:
            if not was_there:
                with contextlib.suppress(OSError):  # it has files, as it should
                    folder.rmdir()

    def part_of(self, facts, run):
        """The part of a run that was asked for, checked against what the run has."""
        length, window = facts["run"]["duration_s"][0], None
        if self.begin is not None or self.end is not None:
            window = (self.begin or 0.0, length if self.end is None else min(self.end, length))
            if window[1] <= window[0]:
                raise WrongCall(f"Nothing is in this time range, since the run goes from 0 to {duration(length)}")
        for name, values in self.where.items():
            table = facts["sessions" if name in ("host", "worker") else "attempts"]
            there = table[name].drop_nulls().unique().sort().cast(str).to_list()
            words = spoken_values(name, there)
            values[:] = [value if value in there else words.get(value.lower(), value) for value in values]
            for value in values:
                if value not in there:
                    called = {"host": "machine"}.get(name, name)
                    known = near(value, [*there, *words], f"{name}=") or f".  {listed_values(there)}"
                    raise WrongCall(f"There is no {called} {value}{known}")
        return self.maker.Part(facts, run, window, self.where)

    def figures_of(self, facts):
        """The figures to make.  The one of the performance log is there only for a run that has this log."""
        there = self.args.figures is not None or len(facts["performance"])
        return self.figures if there else [(name, choice) for name, choice in self.figures if name != "manager-time"]

    def write_figures(self, part, folder):
        broken, missing, notes, drawn = 0, {}, [], set()  # missing has the label of a figure, and why it is not drawn
        hidden = self.hidden_lines(part, notes)
        for figure in self.figures_of(part.facts):
            name, choice = figure
            label, stem = (f"{name}{between}{as_one_word(choice)}" if choice else name for between in ":-")
            suffix = self.maker.file_suffix(self.maker.part_shown(name, *part))
            told, errors = [], set()
            for kind in [*self.formats, *["csv"] * self.csv]:
                try:
                    content, more, said = self.made(part, figure, kind, hidden.get(figure, ()))
                    without = "" if kind == "csv" else self.maker.hidden_suffix(hidden.get(figure, ()))
                    wide = self.maker.width_suffix(self.width, kind)
                    self.write(folder / f"{stem}{wide}{suffix}{without}.{kind}", content, more)
                    drawn.add(figure)
                    told = told or said
                    if kind == "csv" and hidden.get(figure):
                        notes.append((label, "The csv file has all lines, also those that --hide leaves out"))
                except self.maker.NothingToDraw as error:
                    missing[figure] = label, error
                except Exception as error:  # one figure that breaks does not take the others with it
                    if str(error) not in errors:
                        broken += self.fail(label, error)
                    errors.add(str(error))
            notes += [(label, note) for note in told]
        told_already = set()
        for figures in self.asked:  # a name that was given has to make at least one file
            if all(figure in missing and figure not in drawn for figure in figures):
                broken += sum(self.fail(*missing[figure], "was not drawn") for figure in figures)
                told_already.update(figures)
        missing = {figure: why for figure, why in missing.items() if figure not in told_already}
        no_room = [one for one in missing.values() if isinstance(one[1], self.maker.NoRoom)]
        self.tell("Not drawn, since there is nothing to show", [one for one in missing.values() if one not in no_room])
        self.tell("Not drawn, since there is no room for it", no_room)
        self.tell("Notes", notes)
        return broken

    def made(self, part, figure, kind, hide):
        """The bytes of one file, a few words about its size, and notes."""
        name, choice = figure
        facts, run, window, where = part
        if kind == "csv":
            frame, notes = self.maker.data(facts, name, window, where, choice)
            return self.maker.csv(frame, self.maker.part_shown(name, *part)), some(len(frame), "row"), notes
        more = {"hide": hide, "dpi": self.args.dpi, "run": run, "title": self.args.title}
        content, notes = self.maker.make(facts, name, kind, self.width, window, where, choice, **more)
        return content, "", notes

    def hidden_lines(self, part, notes):
        """The lines that --hide leaves out of each figure, and notes on names that not all of the figures have."""
        if not self.hide or not self.formats:
            return {}
        hidden, words, lines = {figure: [] for figure in self.figures}, set(), []
        for figure in self.figures:
            name, choice = figure
            there = self.maker.lines_there(part.facts, name, part.window, part.where, choice)
            lines += [(figure, key, names_of_line(name, key, label)) for key, label in there.items()]
            words = words.union(*(names for *_, names in lines))
        texts = [one for text in self.hide for one in lines_named(text, words)]
        having = {text: {} for text in texts}  # the names of the figures that have such a line, in their order
        for text in having:
            for figure, key, names in lines:
                if spoken(text) in names:
                    hidden[figure].append(key)
                    having[text][figure[0]] = None
        for text, names in having.items():
            if not names and spoken(text).rpartition(".")[2] not in words_of_legends():
                raise WrongCall(f"None of these figures has a line {text}{near(spoken(text), words)}")
            if not names:
                notes.append((f"--hide {text}", "None of these figures has such a line"))
            elif len(names) < len({name for name, _ in self.figures}):
                notes.append((f"--hide {text}", f"These figures have it, {listed(names, len(names))}"))
        return hidden

    def write_tables(self, part, folder):
        broken, notes = 0, []
        for name in self.tables:
            try:
                frame, said, shown = rows(part, name)
                self.write(
                    folder / f"{list_name(name)}{self.maker.file_suffix(shown)}.csv",
                    self.maker.csv(frame, shown),
                    some(len(frame), "row"),
                )
                notes += [(name, note) for note in said]
            except Exception as error:
                broken += self.fail(name, error)
        self.tell("Notes", notes)
        return broken

    @staticmethod
    def tell(title, lines):
        if lines := list(dict.fromkeys(lines)):
            say(f"  {title}\n" + "\n".join(f"    {label}.  {line}" for label, line in lines))

    def write(self, path, content, more=""):
        """The file is complete or not there, and a link does not lead the writing to another place."""
        part = path.with_name(f".{path.name}.{os.getpid()}")
        try:
            part.write_bytes(content)
            os.replace(part, path)
        finally:
            part.unlink(missing_ok=True)
        say(f"  {path.name:34} {count(max(1, round(len(content) / 1024)))} KiB" + (f", {more}" if more else ""))

    @staticmethod
    def fail(what, error, how="did not work"):
        words = str(error)
        if not isinstance(error, (WrongCall, ValueError, LogError, str)):
            words = f"{type(error).__name__}, {error}"
        if isinstance(error, OSError):
            words = f"It cannot be written, {error.strerror or error}.  Choose another place with --out"
        complain(f"  {what} {how}.  {words}")
        return 1


def spoken(text):
    return re.sub(r",-*", ",", as_one_word(text.strip()).lower())


def lines_named(text, words):
    """The lines in a text with commas between them.  Some words of the legend have a comma themselves."""
    parts, out = split(text), []
    while parts:
        most = next((n for n in range(len(parts), 1, -1) if spoken(",".join(parts[:n])) in words), 1)
        out.append(", ".join(part.lstrip("-") for part in parts[:most]) if most > 1 else parts[0])
        del parts[:most]
    return out


def words_of_legends():
    """Every word that a line of some run can have, so that one which this run does not have is no mistake."""
    return {spoken(one) for words in LABELS.values() for name, (label, *_) in words.items() for one in (name, label)}


def spoken_values(name, there):
    """The values of a filter by their words on the pages, as {word: value}."""
    from .server.tables import WORDS

    words = LABELS[WORDS[name]] if name in WORDS else {}
    return {words[value][0].lower(): value for value in there if value in words}


def names_of_line(figure, key, label):
    """All ways to name a line, which are its word, and this behind its row, its figure or both."""
    row, _, word = key.partition(".")
    return {
        before + spoken(one) for one in (word, label) for before in ("", f"{row}.", f"{figure}.", f"{figure}.{row}.")
    }


def listed_values(there):
    """What a filter can be, when nothing looks like the word that was given."""
    if not there:
        return "The log has none"
    return f"There {'is' if len(there) == 1 else 'are'} {listed(map(shlex.quote, there), 6)}"


def list_name(name):
    """The file of a whole list.  One that is called as a figure gets another name, whatever else is written."""
    from .figures.charts import FIGURES

    return f"list-{name}" if name in FIGURES else name


def check_folder(folder):
    """Files never go to a place with logs or with parsed logs, not even through a link."""
    for part in pathlib.Path(os.path.realpath(folder)).parts:
        if part in ("vine-logs", FOLDER):
            raise WrongCall(
                f"{folder} is inside of {part}, and nothing is written there.  Choose another place with --out"
            )


def rows(part, name):
    """A whole list, notes on what does not follow the range or the filter, and the part that it is about."""
    import polars as pl

    from .server.tables import LISTS, with_names

    facts, _, window, where = part
    frame, notes = with_names(facts, name, facts[name]), []
    _, _, begin, end = LISTS[name]
    if window and begin:
        frame = frame.filter((pl.col(begin) <= window[1]) & (pl.col(end).is_null() | (pl.col(end) >= window[0])))
    elif window:
        part = part._replace(window=None)
        notes.append("This list has no times, so it is for the whole run.")
    for column, values in where.items():
        if column in frame.columns:
            frame = frame.filter(pl.col(column).cast(pl.String).is_in(values))
        else:
            notes.append(f"This list has no {column}, so it is for everything.")
    part = part._replace(where={by: values for by, values in where.items() if by in frame.columns})
    nested = [c for c, kind in frame.schema.items() if kind.is_nested()]
    return frame.with_columns(pl.col(c).cast(pl.List(pl.String)).list.join(" ") for c in nested), notes, part
