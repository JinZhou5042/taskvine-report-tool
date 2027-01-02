"""Keeps the tables of a parsed log beside the log, so that it is read only once.

RUN/vine-logs/debug is parsed into RUN/.vine-report/KEY, and nothing is ever written into vine-logs.  KEY comes from the
content of the log and from the code of the parser, so a run can be renamed or copied, a log that has grown is parsed
again, and so is every log after the parser has changed.

    KEY/meta.json           the log, when it was parsed, and a few words about each run
    KEY/lines.json          where the lines of the log are, so that any of them can be read at once
    KEY/replaced             there since a newer result has taken its place
    KEY/0/tasks.parquet     one file for each table of the first run, then 1 for the next run in the same log
    KEY/0/answers.json.gz   what the pages begin with, for a run with many attempts
    KEY/0/timeline.bin.gz   the bars of the timeline for such a run, packed as they are sent
    failed.json             why the last parse did not work

A result is a picture of the log up to the size that it had, and stays true when a manager writes on.  Only a log that
begins in another way is another log.

A parse is written into a folder of its own and gets its name when it is complete.  One that is replaced stays for a
while, since a page or an export can still read from it.  The performance log beside the debug
log is small, so it is read each time and has no part in the results.
"""

import contextlib
import datetime
import errno
import functools
import gzip
import hashlib
import json
import math
import os
import pathlib
import re
import shutil
import time
import uuid

import numpy as np
import polars as pl

from .cache import CachedTables
from .compiled import native
from .facts import performance
from .facts.schema import TABLES, empty
from .failures import is_out_of_resources
from .first_answers import packed_bars
from .grammar import compiled_scanner, first_line_if_not_a_log, log_files
from .grammar.events import line_at, read_lines
from .parse import ANSWERS, BARS, LogError, write_runs

FOLDER = ".vine-report"
BLOCK = 1 << 20  # bytes that are hashed at a time
PATIENCE = 2  # seconds of a search until somebody is told that it goes on
EDGE = 1 << 16  # bytes at the beginning of a log, and where it ended, that tell whether it has only grown
STAYS = 3600  # seconds that a result stays after a newer one has replaced it
UNFINISHED = 86400  # seconds after which a parse that is not complete was killed
REPLACED = "replaced"  # a file in such a result
ROTATIONS = 5  # times that a log is read again because the manager has begun a new file meanwhile
SIGNED = {}  # folder of a result -> the files as they are now, where this cannot be written down
MOST_LOOKED_AT = 20  # files of a folder that are opened to see whether one is a log with another name
NEW, OLD = "new-", "-old"  # a parse that is not complete, and a result that another one replaces
MADE = re.compile(rf"({NEW}[0-9a-f]+|[0-9a-f]+-[0-9a-f]+)({OLD})?")  # names of the folders made here
CODE = (  # what makes the tables, so a change of it makes older results useless
    "arrays.py",
    "cache.py",
    "colours.py",
    "compiled.py",
    "facts",
    "failures.py",
    "first_answers.py",
    "formatting.py",
    "grammar",
    "grouped_rows.py",
    "insights",
    "lists.py",
    "metrics",
    "parse.py",
    "pool.py",
    "stages.py",
    "store.py",
    "style.json",
)


class Tables(CachedTables):
    """The tables of one run by name.  A table is read from its file when it is asked for the first time."""

    def __init__(self, folder, performance=None):
        super().__init__()
        self.folder, self.performance = folder, performance  # the path of the performance log, when there is one

    @functools.cached_property
    def answers(self):
        """The texts that were made with the tables, by the key of the question."""
        try:
            return json.loads(gzip.decompress((self.folder / ANSWERS).read_bytes()))
        except FileNotFoundError:
            return {}

    def packed_timeline(self):
        """The bars of the timeline, packed.  A large run has them in a file."""
        try:
            return (self.folder / BARS).read_bytes()
        except FileNotFoundError:
            return packed_bars(self)

    def read_performance(self):
        """The table of the performance log, which is empty when there is none that belongs to this run.

        It is an extra, so whatever is wrong with it does not disturb the rest.
        """
        if self.performance:
            with contextlib.suppress(Exception):
                runs = json.loads((self.folder.parent / "meta.json").read_text())["runs"]
                return performance.read(self.performance, runs, int(self.folder.name))
        return empty(performance.NAME)

    def __missing__(self, name):
        if name == performance.NAME:
            self[name] = self.read_performance()
            return self[name]
        if name not in TABLES:
            raise KeyError(name)
        # Polars reads a path with threads that it starts again after ten idle seconds, and it waits for ever where the
        # user has no thread left.  For bytes it needs none
        self[name] = pl.read_parquet((self.folder / f"{name}.parquet").read_bytes())
        return self[name]


class Parsed:
    """A parsed log."""

    def __init__(self, folder, files, meta):
        self.folder, self.files, self.meta = folder, files, meta  # files is empty when the log is gone
        beside = performance.beside(files)
        self.runs = [Tables(folder / str(n), beside) for n in range(len(meta["runs"]))]
        # Changes with everything that an answer is made from, since a browser keeps an answer for a version for ever
        others = repr((program_version(), signature([beside]) if beside else None))
        self.version = f"{folder.name}-{hashlib.blake2b(others.encode(), digest_size=4).hexdigest()}"

    def lines(self, first, last):
        """Lines of the log as they stand there, with the first line of debug.old as line 1."""
        files, places = self.places()
        last = min(last, places["first_lines"][-1] - 1)
        return read_lines(files, places["first_lines"], places["offsets"], max(first, 1), last)

    def lines_between(self, run, start, end):
        """The first and the last line between two seconds of a run, given by its row, as (first, last).

        Without a line the last one is before the first one.  It is None when the clock of the log leaps, since then a
        time does not say where a line is.
        """
        if run["clock_jumps"]:
            return None
        files, places = self.places()
        zero = datetime.datetime.fromtimestamp(0, datetime.timezone.utc)
        at = lambda hundredths: f"{zero + datetime.timedelta(milliseconds=10 * hundredths):%Y/%m/%d %H:%M:%S.%f}"[:22]
        began = run["start_epoch"] + (run["utc_offset_s"] or 0)
        find = lambda when: line_at(files, places["first_lines"], places["offsets"], at(when))
        first, after = (
            find(math.ceil(round((began + start) * 100, 2))),
            find(math.floor(round((began + end) * 100, 2)) + 1),
        )
        return max(first, run["first_line"]), min(after - 1, run["last_line"])

    def places(self):
        """The files of the log and where their lines are, as long as the log is the one that was parsed.

        It can be longer now, and its first lines are where they were.  The manager can also have begun a new file, and
        then the lines are in the file before it.
        """
        try:
            if not self.files:
                raise FileNotFoundError
            files, parsed = log_files(self.files[-1]), self.meta["files"]
            for first in range(len(files) - len(parsed) + 1):
                mine = files[first : first + len(parsed)]
                if edges(mine, parsed) == self.meta["edges"]:
                    return mine, json.loads((self.folder / "lines.json").read_text())
        except FileNotFoundError:
            raise LogError("The debug log is not there any more") from None
        raise LogError("The debug log is another one than the one that was parsed")


@functools.cache
def parser_version():
    """Changes with every change of the code that makes the tables."""
    here = pathlib.Path(__file__).parent
    return hash_of_code(
        path
        for name in CODE
        for path in (sorted((here / name).glob("*.py")) if (here / name).is_dir() else [here / name])
    )


@functools.cache
def program_version():
    """Changes with every change of the code that makes an answer, which is all of it."""
    here = pathlib.Path(__file__).parent
    return hash_of_code([*sorted(here.rglob("*.py")), here / "style.json", here / "charts.json"])


def hash_of_code(paths):
    code = hashlib.blake2b(digest_size=6)
    for path in paths:
        code.update(path.read_bytes())
    for part in (compiled_scanner, native):
        code.update((part.source_hash if part else "python").encode())  # what it was made from, see setup.py
    return code.hexdigest()


def results_folder(path):
    """The folder for the results of a log, which is given as its run directory, its vine-logs, or the file itself."""
    path = pathlib.Path(os.path.realpath(path))
    folder = path.parent if path.is_file() or path.name == "debug" else path
    return (folder.parent if folder.name == "vine-logs" else folder) / FOLDER


def signature(files):
    """Size and time of the files, to see quickly that nothing has changed."""
    return [[os.path.basename(f), os.stat(f).st_size, os.stat(f).st_mtime_ns] for f in files]


def edges(files, signed):
    """A hash of the first bytes of each file and of the last ones before the size that it had.

    It stays the same while lines are added, and reading it costs nothing.
    """
    total = hashlib.blake2b(digest_size=10)
    for path, (_, size, _) in zip(files, signed, strict=True):
        total.update(f"{size}\n".encode())
        with open(path, "rb") as source:
            for start in (0, max(0, size - EDGE)):
                source.seek(start)
                total.update(source.read(min(EDGE, size - start)))
    return total.hexdigest()


@functools.cache
def factors():
    return np.frombuffer(hashlib.shake_128(b"taskvine report").digest(2 * BLOCK + 8), "<u8") | np.uint64(1)


def content(files, signed):
    """A hash of the files, up to the size that they had.

    It tells a copy of a log from another log and is no protection against someone who wants two logs to look the same.

    Every byte counts.  A cryptographic hash of all bytes takes longer than the scan, so each block is multiplied with
    fixed numbers and added up modulo 2 ** 64, once from its start and once from 4 bytes before it, since the upper
    bytes of a word count for less, and only the sums go through the slow hash.
    """
    total, block = hashlib.blake2b(digest_size=10), np.zeros(BLOCK + 8, np.uint8)
    first, second = factors()[: BLOCK // 8], factors()[BLOCK // 8 :]
    words, shifted, room = block[4:-4].view("<u8"), block.view("<u8"), memoryview(block)[4:-4]
    for path, (name, size, _) in zip(files, signed):
        total.update(f"{name} {size}\n".encode())
        with open(path, "rb") as source:
            while size and (got := source.readinto(room[: min(size, BLOCK)])):
                block[4 + got :] = 0
                total.update(np.array([np.dot(words, first), np.dot(shifted, second)], "<u8").tobytes())
                size -= got
    return total.hexdigest()


def write_json(path, value):
    """The file is always whole, the old one or the new one."""
    part = path.with_name(f"{path.name}.{os.getpid()}")
    part.write_text(json.dumps(value, indent=1))
    os.replace(part, path)


def read_json(path):
    try:
        return json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def stored(place):
    """The parses that are complete, the newest first, as pairs of a folder and its meta.json."""
    found = [
        (p.parent, {**meta, "files": SIGNED.get(p.parent, meta["files"])})
        for p in place.glob("*/meta.json")
        if not p.parent.name.startswith(NEW) and (meta := read_json(p))
    ]
    return sorted(found, key=lambda pair: -pair[1]["parsed_at"])


def peek(path):
    """What is known about a log without reading it: a Parsed, a LogError from the last parse, or None when the log has
    to be read first.
    """
    place = results_folder(path)
    try:
        files = log_files(path)
    except FileNotFoundError:
        mine = [pair for pair in stored(place) if pair[1]["parser"] == parser_version()]
        return Parsed(mine[0][0], [], mine[0][1]) if mine else LogError(f"There is no debug log at {path}")
    signed = signature(files)
    for folder, meta in stored(place):
        if meta["parser"] == parser_version() and meta["files"] == signed:
            return Parsed(folder, files, meta)
    failed = read_json(place / "failed.json")
    if failed and failed["parser"] == parser_version() and failed["files"] == signed:
        return LogError(failed["error"])
    return None


def peek_version(path, version):
    """The result with a version, also when the log has grown since, or None."""
    try:
        files = log_files(path)
    except FileNotFoundError:
        files = []
    for folder, meta in stored(results_folder(path)):
        if version.startswith(f"{folder.name}-") and meta["parser"] == parser_version():
            parsed = Parsed(folder, files, meta)
            return parsed if parsed.version == version else None
    return None


def open_log(path, again=False):
    """The parsed log at a path.

    It is parsed when there is no result for this log and this parser, or when again is set.
    """
    known = None if again else peek(path)
    if isinstance(known, LogError):
        raise known
    if known:
        return known
    try:
        files = log_files(path)
    except FileNotFoundError as error:
        raise LogError(str(error)) from None
    place, signed = results_folder(path), signature(files)
    if not any(size for _, size, _ in signed):
        raise LogError(f"The debug log {files[-1]} is empty")
    if not again:  # the same log with new times, for example a copy
        for folder, meta in stored(place):
            if (
                meta["parser"] == parser_version()
                and [f[:2] for f in meta["files"]] == [f[:2] for f in signed]
                and meta["content"] == content(files, signed)
            ):
                meta["files"] = signed
                try:
                    write_json(folder / "meta.json", meta)
                except OSError:
                    SIGNED[folder] = signed
                return Parsed(folder, files, meta)
    for _ in range(ROTATIONS):
        opened = same_files(files)
        signed = signature(files)
        with contextlib.suppress(Rotated):
            return parse(files, signed, place, opened)
        files = log_files(path)
    raise LogError("The manager began a new debug log each time that this one was read")


class Rotated(Exception):
    """The manager has begun a new file while the log was read, so that the paths lead to other files."""


def same_files(files):
    """What tells whether the paths still lead to the same files."""
    return [(path, os.stat(path).st_ino) for path in files]


def parse(files, signed, place, opened):
    """Parses a log into the folder place and gives the result.  opened is what same_files() said before."""
    since = time.time()
    temporary = temporary_folder(place)
    try:
        sizes = [size for _, size, _ in signed]
        runs, key = write_runs(files, sizes, temporary, lambda: content(files, signed))
        meta = {
            "parser": parser_version(),
            "content": key,
            "files": signed,
            "edges": edges(files, signed),
            "parsed_at": time.time(),
            "seconds": round(time.time() - since, 3),
            "runs": runs,
        }
        write_json(temporary / "meta.json", meta)
        if same_files(log_files(files[-1])) != opened:
            raise Rotated
    except BaseException as error:
        shutil.rmtree(temporary, ignore_errors=True)
        if not isinstance(error, Exception) and not is_out_of_resources(error):
            with contextlib.suppress(OSError):  # it has other results
                place.rmdir()
            raise
        with contextlib.suppress(OSError):  # whatever went wrong, it was not with the files that are there now
            if same_files(log_files(files[-1])) != opened:
                raise Rotated from error
        raise LogError(failure(error, signed, place)) from error
    folder = place / f"{key}-{parser_version()}"
    replace_folder(temporary, folder)
    remove_old(place, folder)
    (place / "failed.json").unlink(missing_ok=True)
    return Parsed(folder, files, meta)


def temporary_folder(place):
    folder = place / (NEW + uuid.uuid4().hex)
    try:
        place.mkdir(exist_ok=True)
        folder.mkdir()
    except OSError as error:
        raise LogError(
            f"The results cannot be written to {place}, {error.strerror}.  Copy the debug log to a folder of your own"
        ) from None
    return folder


def failure(error, signed, place):
    """Why a parse did not work, in words for the user.

    It is written down, so that the same log is not parsed again only to fail again.  A lack of memory or disk is not,
    since it may work the next time.
    """
    if is_out_of_resources(error):
        return f"The log could not be parsed, {str(error) or type(error).__name__}"
    told = str(error) if isinstance(error, LogError) else f"The parser broke with {type(error).__name__}, {error}"
    write_json(place / "failed.json", {"parser": parser_version(), "files": signed, "error": told})
    return told


def replace_folder(temporary, folder):
    """Gives a complete parse its name, and moves an older one with this name out of the way.

    When the name is taken all the same, another process has parsed the same log at this moment, and its result is the
    same.
    """
    try:
        with contextlib.suppress(FileNotFoundError):
            os.rename(folder, temporary.with_name(temporary.name + OLD))
        os.rename(temporary, folder)
    except OSError as error:
        if error.errno not in (errno.EEXIST, errno.ENOTEMPTY):
            raise LogError(f"The results cannot be written to {folder.parent}, {error.strerror}") from error
    shutil.rmtree(temporary, ignore_errors=True)


def remove_old(place, folder):
    """Removes results that were replaced some time ago, and what a parse that was killed has left.

    What older versions kept here stays.
    """
    (folder / REPLACED).unlink(missing_ok=True)
    for path in place.iterdir():
        if path == folder or not path.is_dir() or not MADE.fullmatch(path.name):
            continue
        with contextlib.suppress(OSError):  # another process cleans up as well
            if path.name.endswith(OLD):
                over = True
            elif path.name.startswith(NEW):
                over = time.time() - path.stat().st_mtime > UNFINISHED
            else:
                if not (path / REPLACED).exists():
                    (path / REPLACED).touch()
                over = time.time() - (path / REPLACED).stat().st_mtime > STAYS
            if over:
                shutil.rmtree(path, ignore_errors=True)  # on NFS a file that someone reads stays until the next time


def is_log(path):
    """Whether a file has the lines of a log at its beginning.  One that cannot be read may be a log."""
    try:
        return os.path.getsize(path) > 0 and first_line_if_not_a_log([path]) is None
    except OSError:
        return True


def find_logs(path, without=None, slow=None):
    """All logs at a path, which is a log, a run directory, or a folder with runs somewhere below it.

    A run has its log in vine-logs, or a file debug of its own.  Other programs write files with this name too, so one
    that stands outside of vine-logs counts only when it has the lines of a log.

    The list without gets the runs that have no debug log, and slow is called once when the search takes long.
    """
    own, inside = os.path.join(path, "debug"), os.path.join(path, "vine-logs", "debug")
    is_vine_logs = os.path.basename(os.path.abspath(path)) == "vine-logs"
    if os.path.isfile(path) or os.path.isfile(inside) or is_vine_logs and os.path.isfile(own):
        return [str(path)]
    found, began = [], time.monotonic()
    for folder, names, files in os.walk(path):
        if slow and time.monotonic() - began > PATIENCE:
            slow()
            slow = None
        names[:] = sorted(n for n in names if n != FOLDER)
        if os.path.basename(folder) == "vine-logs":
            if "debug" in files:
                found.append(os.path.dirname(folder))
            elif without is not None:
                without.append(os.path.dirname(folder))
            names[:] = []
        elif "debug" in files and not os.path.isfile(os.path.join(folder, "vine-logs", "debug")):
            if is_log(os.path.join(folder, "debug")):
                found.append(folder)
    return found or [str(path)] * os.path.isfile(own)  # a parse of the only file with this name says what is wrong


def each_once(logs):
    """The logs without those whose debug log is the one of a log before them."""
    return list({os.path.realpath(log_files(log)[-1]): log for log in reversed(logs)}.values())[::-1]


def run_folder(log):
    """The folder of the run of a log, which is given as this folder, its vine-logs, or the file itself."""
    folder = os.path.dirname(log) if os.path.isfile(log) else log
    return os.path.dirname(folder) if os.path.basename(folder) == "vine-logs" else folder


def common_folder(paths):
    """The folder from which the runs at some paths get their names, so that runs in different folders differ."""
    paths = [os.path.abspath(path) for path in paths]
    if len(paths) == 1:
        return paths[0] if os.path.isdir(paths[0]) else os.path.dirname(paths[0])
    return os.path.commonpath(
        [os.path.dirname(run_folder(path)) if os.path.isfile(path) or is_run(path) else path for path in paths]
    )


def is_run(path):
    """Whether a folder is one run and not a folder with runs."""
    return any(os.path.isfile(os.path.join(path, *place)) for place in (("debug",), ("vine-logs", "debug")))


def why_no_log(path):
    """Why find_logs found nothing at a path, in words for the user."""
    if not str(path).strip():
        return "The path is empty"
    if not os.path.exists(path):
        return f"{path} is a link to nothing" if os.path.islink(path) else f"There is nothing at {path}"
    if not os.path.isdir(path):
        return f"{path} is no file with text and no folder"
    try:
        names = sorted(os.listdir(path))
    except OSError as error:
        return f"The folder {path} cannot be read, {error.strerror}"
    wanted = "A log is a file called debug, mostly in a folder vine-logs"
    if not names:
        return f"The folder {path} is empty.  {wanted}"
    words = [f"There is no debug log in {path} or in a folder below it.  {wanted}"]
    files = [file for name in names if os.path.isfile(file := os.path.join(path, name))]
    if other := next((file for file in files[:MOST_LOOKED_AT] if os.access(file, os.R_OK) and is_log(file)), None):
        words.append(f"{other} looks like a log with another name, so give its path")
    closed = []
    for _ in os.walk(path, onerror=closed.append):
        pass
    if closed:
        words.append(f"{closed[0].filename} could not be searched, {closed[0].strerror}")
    return ".  ".join(words)
