"""The logs below a folder, and which of them are open."""

import contextlib
import functools
import hashlib
import itertools
import os
import queue
import re
import threading
import time
from collections import OrderedDict, deque

from .. import lists
from ..grammar import log_files
from ..metrics import compute
from ..store import LogError, common_folder, each_once, find_logs, open_log, peek, peek_version, run_folder, signature
from .ahead import SMALL, ReadAhead

MOST_OPEN = 3  # parsed logs that stay in memory
LOOK_AGAIN = 10.0  # seconds until the folder is searched again
FRESH = 5.0  # seconds that a reading is given to whoever asks, although the manager has written on since
PATIENCE = 120.0  # seconds that it waits for the first one, since a browser lets a hidden page ask only once a minute
# seconds that the first screen of a run has for itself.  A large run has its answers in a file, first_answers.py
PAUSE = 0.3
# What is made then, in this order, so that the next window and the other pages have it.  The metrics keep something
# that takes long to make, and first come those at the top of the pages, which a reader can ask for a window at once
SOON = (
    "core_states",
    "load",
    ("attempts_ended", {"by": "result"}),
    "core_time",
    "last_steps",
    ("throughput", {"by": "purpose"}),
    "transfers_open",
    "idle_states",
    "machine_map",
    "categories",
)
LISTS = ("transfers", "attempts", "tasks", "files", "waits")  # of the Explorer
LATER = (
    "libraries",
    "dependencies",
    "file_costs",
    "disk_use",
    "distinct_bytes",
    "files_lost",
    "cached_bytes",
)


NO_LOG = "The folder vine-logs has no debug log, and nothing can be shown without it."


class Unknown(Exception):
    """There is no such run."""


class Reading(Exception):
    """The log is being read, with the seconds since it was asked for, the size of the log, and how many others
    are read before it."""

    def __init__(self, seconds, size, ahead=0):
        super().__init__("The log is being read")
        self.seconds, self.size, self.ahead = seconds, size, ahead


class Changed(Exception):
    """The result that a page was opened with is not there any more, or the program has changed."""


class Runs:
    """All runs at some paths, of which each is a log or a folder with logs somewhere below it.

    A run is known by an id of plain letters, made of its name and a hash of its path, so that a name in any language
    works in a URL and in a header.  A log that was not parsed yet is parsed by one thread that is there from the start,
    so opening a run never needs a new thread, and a second request does not parse it again.

    The manager of a log can still write to it.  Whoever asked for the run gets the log as it was when it was read, and
    the next one who opens it later gets a newer reading.
    """

    def __init__(self, paths):
        self.paths = [os.path.abspath(path) for path in paths]
        self.root = common_folder(self.paths)
        self.lock, self.searching = threading.RLock(), threading.Lock()
        self.logs, self.looked = {}, 0.0  # id -> path of the log
        self.without = {}  # id -> path of a run that has no debug log
        self.open = OrderedDict()  # (path, version) -> Parsed, the last one used at the end
        self.jobs = {}  # path -> when it was asked for
        self.read_now = {}  # path -> (Parsed, until when it is given), of logs that were just read
        self.errors = {}  # path -> (LogError, the files as they were, until when it is told)
        self.work = queue.SimpleQueue()  # paths of logs to read, or something to call
        self.opened = deque(maxlen=MOST_OPEN)  # runs that were opened a moment ago
        self.ahead = ReadAhead()
        self.worker = threading.Thread(target=self.parse, name="parser", daemon=True)
        try:
            self.worker.start()
        except RuntimeError:  # the user has no thread left on this machine
            self.worker = None

    # ---------------------------------------------------------------------------------------------------------- names

    def name(self, log):
        """The name of a run is the path of its folder as seen from the folder that all runs have in common."""
        folder = run_folder(log)
        name = os.path.relpath(folder, self.root)
        return os.path.basename(folder) or folder if name.startswith(".") else name

    def title(self, run, parsed):
        path, n = self.find(run)
        return printable(self.name(path)) + (f", run {n + 1}" if len(parsed.runs) > 1 else "")

    def short(self, log):
        word = re.sub(r"[^A-Za-z0-9]+", "-", self.name(log)).strip("-")[-40:].strip("-") or "run"
        path = os.path.abspath(log).encode("utf-8", "surrogateescape")
        return f"{word}-{hashlib.blake2b(path, digest_size=3).hexdigest()}"

    def look(self, again=False):
        """The logs at the paths.  A search can take seconds, and only those wait for it who need a new list."""
        asked = time.monotonic()
        with self.searching:
            # A search that began after the question is an answer to it
            if (again and self.looked < asked) or asked - self.looked > LOOK_AGAIN or not self.logs:
                began, without = time.monotonic(), []
                found = each_once([log for path in self.paths for log in find_logs(path, without)])
                self.without = {self.short(run): run for run in without}
                self.logs, self.looked = {self.short(log): log for log in found}, began
            return self.logs

    def find(self, run):
        """The path of a log and the number of the run in it.

        The second manager in a log has the id of the log with .2 at its end.
        """
        log, _, number = run.partition(".")
        path = self.logs.get(log) or self.look(again=True).get(log)
        if path is None and log in self.without:
            raise LogError(NO_LOG)
        if path is None or (number and not number.isdigit()):
            raise Unknown(run)
        return path, int(number or 1) - 1

    def list(self):
        """All runs for the menu.  Logs that were not parsed yet are in it, and so are those that cannot be parsed."""
        out = []
        for log, path in self.look().items():
            known = self.error_of(path) or peek(path)
            if known is None or isinstance(known, LogError):
                out.append(
                    {
                        "id": log,
                        "name": printable(self.name(path)),
                        "state": "reading"
                        if path in self.jobs or self.ahead.has(path)
                        else "failed"
                        if known
                        else "new",
                        "error": str(known) if known else None,
                        "bytes": size_of(path),
                    }
                )
                continue
            for n, about in enumerate(known.meta["runs"]):
                run = log + (f".{n + 1}" if n else "")
                out.append({"id": run, "name": self.title(run, known), "state": "ready", "error": None, **about})
        out += [
            {"id": run, "name": printable(self.name(path)), "state": "failed", "error": NO_LOG}
            for run, path in self.without.items()
        ]
        return out

    def read_small(self):
        """Has the small logs without a result read, before somebody opens them."""
        new = [
            path
            for path in self.look().values()
            if path not in self.jobs and (size_of(path) or SMALL) < SMALL and not self.error_of(path) and not peek(path)
        ]
        with self.lock:
            for path in self.ahead.start(new):
                self.jobs[path] = time.monotonic()
                self.work.put(path)

    def read_small_soon(self):
        """The same by the thread that reads logs, since the search for them can take long."""
        self.work.put(self.read_small)

    # ------------------------------------------------------------------------------------------------------- opening

    def current(self, run):
        """The parsed log of a run as the log is now, and the number of the run in it."""
        path, number = self.find(run)
        with self.lock:
            if path in self.jobs:
                raise self.reading(path)
            if error := self.error_of(path):
                del self.errors[path]  # the next question tries it again
                raise error
            known = self.just_read(path) or peek(path)
            if isinstance(known, LogError):
                raise known
            if known is None:
                self.jobs[path] = time.monotonic()
                if self.worker:
                    self.work.put(path)
                    raise self.reading(path)
        if known is None:
            self.read(path)
            return self.current(run)
        return self.keep(path, known, number), self.checked(run, known, number)

    def version(self, run, version):
        """The parsed log that a page was opened with.  Raises Changed when it is not there any more."""
        path, number = self.find(run)
        with self.lock:
            parsed = self.open.get((path, version)) or peek_version(path, version)
            if parsed is None:
                raise Changed()
            return self.keep(path, parsed, number), self.checked(run, parsed, number)

    def just_read(self, path):
        """The reading that somebody waits for, also when the log has grown since, or None."""
        now = time.monotonic()
        self.read_now = {path: found for path, found in self.read_now.items() if now <= found[1]}
        if path not in self.read_now:
            return None
        parsed, until = self.read_now[path]
        self.read_now[path] = parsed, min(until, now + FRESH)
        return parsed

    def error_of(self, path):
        """Why the log could not be read, as long as it is the same log or somebody waits for it."""
        error, seen, until = self.errors.get(path, (None, None, 0))
        return error if error and (time.monotonic() < until or seen == seen_files(path)) else None

    def forget(self, run):
        """The files of a parsed log are gone, because another process has parsed it again."""
        with self.lock:
            path, _ = self.find(run)
            self.read_now.pop(path, None)
            for key in [key for key in self.open if key[0] == path]:
                del self.open[key]

    def checked(self, run, parsed, number):
        if not 0 <= number < len(parsed.runs):
            raise Unknown(run)
        return number

    def keep(self, path, parsed, number):
        """The same object for the same result, so that its tables are read only once."""
        with self.lock:
            key = path, parsed.version
            old = self.open.pop(key, None)
            if old is not None:
                old.files, parsed = parsed.files, old  # the log itself can be gone by now
            else:
                self.opened.append((parsed, number))
                self.work.put(None)  # wakes the thread
            self.open[key] = parsed
            while len(self.open) > MOST_OPEN:
                self.open.popitem(last=False)
            return parsed

    def reading(self, path):
        started = self.jobs[path]
        return Reading(time.monotonic() - started, size_of(path), sum(other < started for other in self.jobs.values()))

    def parse(self):
        while True:
            try:
                path = self.work.get(timeout=PAUSE if self.opened else None)
            except queue.Empty:
                self.prepare(*self.opened.popleft())
            else:
                if callable(path):
                    with contextlib.suppress(OSError):
                        path()
                elif path is not None:
                    self.read(path)

    def prepare(self, parsed, number):
        """Makes the slow parts of a run that was just opened, before the reader comes to them.

        A log that has to be read goes first.
        """
        facts = parsed.runs[number]
        metric = lambda name, params: lambda: compute(facts, name, **params)
        steps = [[metric(*((m, {}) if isinstance(m, str) else m)) for m in some] for some in (SOON, LATER)]
        steps.insert(1, [functools.partial(lists.prepare_list, facts, name) for name in LISTS])
        for step in itertools.chain(*steps):
            if not self.work.empty() or not any(parsed is p for p in list(self.open.values())):
                return
            try:
                step()
            except BaseException:  # the page asks again and says what is wrong
                return

    def read(self, path):
        seen = seen_files(path)
        try:
            parsed = open_log(path)
            with self.lock:
                self.just_read(path)  # lets go of those that nobody waits for any more
                self.read_now[path] = parsed, time.monotonic() + PATIENCE
            self.errors.pop(path, None)
        except LogError as error:
            self.errors[path] = error, seen, time.monotonic() + FRESH
        except BaseException as error:  # also a panic of Polars.  The thread has to live on, and the page has to say it
            told = LogError(f"The log could not be parsed, {type(error).__name__} {error}")
            self.errors[path] = told, seen, time.monotonic() + FRESH
        finally:
            with self.lock:
                self.jobs.pop(path, None)


def seen_files(path):
    try:
        return signature(log_files(path))
    except OSError:
        return None


def size_of(path):
    try:
        return sum(map(os.path.getsize, log_files(path)))
    except OSError:
        return None


def printable(name):
    """A name with bytes that are no text still has to go into JSON."""
    return name.encode("utf-8", "surrogateescape").decode("utf-8", "replace")
