"""The logs below a folder, and which of them are open."""

import functools
import hashlib
import itertools
import os
import queue
import re
import threading
import time
from collections import OrderedDict, deque

from ..grammar import log_files
from ..metrics import compute
from ..store import LogError, find_logs, open_log, peek
from . import tables

MOST_OPEN = 3  # parsed logs that stay in memory
LOOK_AGAIN = 10.0  # seconds until the folder is searched again
# seconds that the first screen of a run has for itself.  A large run has its answers in a file, first_answers.py
PAUSE = 0.3
# What is made then, in this order, so that the next window and the other pages have it.  The metrics keep something
# that takes long to make, and first come those at the top of the pages, which a reader can ask for a window at once
SOON = (
    "core_use",
    ("attempts_ended", {"by": "result"}),
    "core_time",
    "last_steps",
    "core_states",
    ("throughput", {"by": "purpose"}),
    "transfers_open",
    "idle_states",
    "machine_map",
    "load",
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


NO_LOG = "The folder vine-logs has no debug log, and this program reads nothing else."


class Unknown(Exception):
    """There is no such run."""


class Reading(Exception):
    """The log is being read, with the seconds since it was asked for, the size of the log, and how many others
    are read before it."""

    def __init__(self, seconds, size, ahead=0):
        super().__init__("The log is being read")
        self.seconds, self.size, self.ahead = seconds, size, ahead


class Changed(Exception):
    """The log or the parser has changed since the page was opened."""


class Runs:
    """All runs at a path, which is a log or a folder with logs somewhere below it.

    A run is known by an id of plain letters, made of its name and a hash of its path, so that a name in any language
    works in a URL and in a header.  A log that was not parsed yet is parsed by one thread that is there from the start,
    so opening a run never needs a new thread, and a second request does not parse it again.
    """

    def __init__(self, path):
        self.path = os.path.abspath(path)
        self.lock = threading.RLock()
        self.logs, self.looked = {}, 0.0  # id -> path of the log
        self.without = {}  # id -> path of a run that has no debug log
        self.open = OrderedDict()  # path -> Parsed, the last one used at the end
        self.jobs = {}  # path -> when it was asked for
        self.errors = {}  # path -> LogError that the store does not keep
        self.work = queue.SimpleQueue()  # paths of logs to read
        self.opened = deque(maxlen=MOST_OPEN)  # runs that were opened a moment ago
        self.worker = threading.Thread(target=self.parse, name="parser", daemon=True)
        try:
            self.worker.start()
        except RuntimeError:  # the user has no thread left on this machine
            self.worker = None

    # ---------------------------------------------------------------------------------------------------------- names

    def name(self, log):
        """The name of a run is the path of its folder as seen from the folder of the server."""
        folder = os.path.dirname(log) if os.path.basename(log) == "debug" and os.path.isfile(log) else log
        folder = os.path.dirname(folder) if os.path.basename(folder) == "vine-logs" else folder
        name = os.path.relpath(folder, self.path if os.path.isdir(self.path) else os.path.dirname(self.path))
        return os.path.basename(folder) or folder if name.startswith(".") else name

    def title(self, run, parsed):
        path, n = self.find(run)
        return printable(self.name(path)) + (f", run {n + 1}" if len(parsed.runs) > 1 else "")

    def short(self, log):
        word = re.sub(r"[^A-Za-z0-9]+", "-", self.name(log)).strip("-")[-40:].strip("-") or "run"
        path = os.path.abspath(log).encode("utf-8", "surrogateescape")
        return f"{word}-{hashlib.blake2b(path, digest_size=3).hexdigest()}"

    def look(self, again=False):
        with self.lock:
            if again or time.monotonic() - self.looked > LOOK_AGAIN or not self.logs:
                without = []
                self.logs = {self.short(log): log for log in find_logs(self.path, without)}
                self.without = {self.short(run): run for run in without}
                self.looked = time.monotonic()
            return self.logs

    def find(self, run):
        """The path of a log and the number of the run in it.

        The second manager in a log has the id of the log with .2 at its end.
        """
        log, _, number = run.partition(".")
        path = self.look().get(log) or self.look(again=True).get(log)
        if path is None and log in self.without:
            raise LogError(NO_LOG)
        if path is None or (number and not number.isdigit()):
            raise Unknown(run)
        return path, int(number or 1) - 1

    def list(self):
        """All runs for the menu.  Logs that were not parsed yet are in it, and so are those that cannot be parsed."""
        out = []
        for log, path in self.look().items():
            known = self.errors.get(path) or peek(path)
            if known is None or isinstance(known, LogError):
                out.append(
                    {
                        "id": log,
                        "name": printable(self.name(path)),
                        "state": "reading" if path in self.jobs else "failed" if known else "new",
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

    # ------------------------------------------------------------------------------------------------------- opening

    def current(self, run):
        """The parsed log of a run as the log is now, and the number of the run in it."""
        path, number = self.find(run)
        with self.lock:
            if path in self.jobs:
                raise self.reading(path)
            if error := self.errors.pop(path, None):
                raise error
            known = peek(path)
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
        """The parsed log that a page was opened with.  Raises Changed when there is a newer one."""
        path, number = self.find(run)
        with self.lock:
            parsed = self.open.get(path)
            if parsed is None or parsed.folder.name != version:
                parsed = peek(path)
                if parsed is None or isinstance(parsed, LogError) or parsed.folder.name != version:
                    raise Changed()
            return self.keep(path, parsed, number), self.checked(run, parsed, number)

    def forget(self, run):
        """The files of a parsed log are gone, because another process has parsed it again."""
        with self.lock:
            self.open.pop(self.find(run)[0], None)

    def checked(self, run, parsed, number):
        if not 0 <= number < len(parsed.runs):
            raise Unknown(run)
        return number

    def keep(self, path, parsed, number):
        """The same object for the same result, so that its tables are read only once."""
        with self.lock:
            old = self.open.pop(path, None)
            if old is not None and old.folder == parsed.folder and old.meta["files"] == parsed.meta["files"]:
                old.files, parsed = parsed.files, old  # the log itself can be gone by now
            else:
                self.opened.append((parsed, number))
                self.work.put(None)  # wakes the thread
            self.open[path] = parsed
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
                if path is not None:
                    self.read(path)

    def prepare(self, parsed, number):
        """Makes the slow parts of a run that was just opened, before the reader comes to them.

        A log that has to be read goes first.
        """
        facts = parsed.runs[number]
        metric = lambda name, params: lambda: compute(facts, name, **params)
        steps = [[metric(*((m, {}) if isinstance(m, str) else m)) for m in some] for some in (SOON, LATER)]
        steps.insert(1, [functools.partial(tables.prepare_list, facts, name) for name in LISTS])
        for step in itertools.chain(*steps):
            if not self.work.empty() or not any(parsed is p for p in list(self.open.values())):
                return
            try:
                step()
            except BaseException:  # the page asks again and says what is wrong
                return

    def read(self, path):
        try:
            open_log(path)
        except LogError as error:
            self.errors[path] = error
        except BaseException as error:  # also a panic of Polars.  The thread has to live on, and the page has to say it
            self.errors[path] = LogError(f"The log could not be parsed, {type(error).__name__} {error}")
        finally:
            with self.lock:
                self.jobs.pop(path, None)


def size_of(path):
    try:
        return sum(map(os.path.getsize, log_files(path)))
    except OSError:
        return None


def printable(name):
    """A name with bytes that are no text still has to go into JSON."""
    return name.encode("utf-8", "surrogateescape").decode("utf-8", "replace")
