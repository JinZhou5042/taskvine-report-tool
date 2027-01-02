"""The figures for the button Export.

The server draws nothing itself.  A figure is made by a process of its own, one at a time, with a time limit, few
threads and a low priority, so the pages stay as fast as before and the server never loads matplotlib.  No thread that
answers the pages waits for it.  The first question gets 202, and the page asks again until the file is there.
"""

import atexit
import json
import os
import pathlib
import re
import subprocess
import sys
import threading
import time
from collections import OrderedDict

from ..figures import COLUMN, FIGURES, PAGE, file_suffix, hidden_suffix, part_shown, width_suffix

KINDS = {"pdf": "application/pdf", "svg": "image/svg+xml", "png": "image/png", "csv": "text/csv"}
WIDTHS = {"one": COLUMN, "two": PAGE}
SECONDS = 60  # a figure that takes longer is stopped.  One of 300,000 attempts takes about 5
MOST_WAITING = 8  # figures that wait for their turn
MOST_BYTES = 32 << 20  # finished files that are kept for the next question
STATUS = {"nothing": 422, "bad_request": 400, "too_slow": 504, "broken": 500, "busy": 503}
HOME = pathlib.Path(__file__).resolve().parents[2]


class Failed(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def listing():
    """The figures there are, by the id of the card that they belong to."""
    return {
        name: {
            "title": figure.title,
            "choices": [{"name": choice.name, "values": list(choice.values)} for choice in figure.choices],
        }
        for name, figure in FIGURES.items()
    }


def question(facts, name, args, window, where, run=""):
    """What is drawn, as plain values, checked as far as it goes without the log."""
    kind, width = args.get("format", "pdf"), args.get("width", "one")
    figure, choice = FIGURES[name], args.get("choice")
    if kind not in KINDS:
        raise ValueError(f"There is no format {kind}, only {', '.join(KINDS)}")
    if width not in WIDTHS:
        raise ValueError(f"There is no width {width}, only {', '.join(WIDTHS)}")
    figure.chosen(choice)
    return {
        "facts": str(facts.folder),
        "performance": facts.performance,
        "run": run,
        "name": name,
        "kind": kind,
        "width": WIDTHS[width],
        "window": window,
        "where": where,
        "choice": choice,
        "hide": sorted(args.getlist("hide")),
        "title": args.get("title") == "1",
        "seconds": SECONDS,
    }


def file_name(run, asked, facts):
    """The name for the browser, in letters that every system and every header can have."""
    figure = FIGURES[asked["name"]]
    words = [run, figure.id, figure.chosen(asked["choice"])[0] if asked["choice"] and figure.every else ""]
    name = "-".join(filter(None, (re.sub(r"[^A-Za-z0-9_.]+", "-", word).strip("-.") for word in words)))
    without = "" if asked["kind"] == "csv" else hidden_suffix(asked["hide"])  # the numbers are those of all lines
    part = part_shown(asked["name"], facts, run, asked["window"], asked["where"])
    return f"{name}{width_suffix(asked['width'], asked['kind'])}{file_suffix(part)}{without}.{asked['kind']}"


class Drawer:
    """Makes figures one after the other.  The thread is there only while there is something to do."""

    def __init__(self):
        self.lock = threading.Lock()
        self.waiting, self.done = (
            OrderedDict(),
            OrderedDict(),
        )  # key -> when it was asked for, key -> (content, notes) or Failed
        self.process, self.thread, self.closed = None, None, False
        atexit.register(self.stop)

    def ask(self, asked):
        """The finished (content, notes), or the seconds since it was asked for.

        An error is told once, and the next question tries again.
        """
        key = json.dumps(asked, sort_keys=True)
        with self.lock:
            if key in self.done:
                self.done.move_to_end(key)
                if isinstance(self.done[key], Failed):
                    raise self.done.pop(key)
                return self.done[key]
            if key not in self.waiting:
                if len(self.waiting) >= MOST_WAITING:
                    raise Failed("busy", "The server is drawing many figures at the moment.  Try it again in a while")
                self.waiting[key] = time.monotonic()
                if not self.thread:
                    self.thread = threading.Thread(target=self.work, name="figures", daemon=True)
                    try:
                        self.thread.start()
                    except RuntimeError:
                        self.thread = None
                        del self.waiting[key]
                        raise Failed(
                            "busy",
                            "This machine has no free thread for a figure at the moment.  Try it again in a while",
                        ) from None
            return time.monotonic() - self.waiting[key]

    def work(self):
        while True:
            with self.lock:
                if self.closed or not self.waiting:
                    self.thread = None
                    return
                key = next(iter(self.waiting))
            try:
                found = self.draw(key)
            except Failed as error:
                found = error
            except Exception as error:
                found = Failed("broken", f"The figure could not be made, {type(error).__name__} {error}")
            with self.lock:
                del self.waiting[key]
                self.done[key] = found
                while len(self.done) > 1 and (
                    len(self.done) > 50
                    or sum(len(d[0]) for d in self.done.values() if not isinstance(d, Failed)) > MOST_BYTES
                ):
                    self.done.popitem(last=False)

    def draw(self, key):
        # The process has the other end of this pipe and stops when it closes, which it does also when the server is
        # killed
        end, alive = os.pipe()
        try:
            return self.drawn(key, end)
        finally:
            os.close(end)
            os.close(alive)

    def drawn(self, key, end):
        few = {
            "POLARS_MAX_THREADS": "2",
            "OMP_NUM_THREADS": "1",
            "OPENBLAS_NUM_THREADS": "1",
            "MKL_NUM_THREADS": "1",
            "MPLBACKEND": "agg",
        }
        try:
            # It starts in the folder of this package, since Python looks for modules where it starts, and a run could
            # hold any file
            self.process = subprocess.Popen(
                [sys.executable, "-m", "taskvine_report.figures", str(end)],
                pass_fds=[end],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=HOME,
                env={**os.environ, **few},
            )
        except OSError as error:
            raise Failed(
                "busy",
                f"This machine cannot start a process for the figure, {error.strerror}.  Try it again in a while",
            ) from None
        if self.closed:  # the server ended while the process began
            self.process.kill()
        try:
            out, said = self.process.communicate(key.encode(), SECONDS)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.communicate()
            raise Failed(
                "too_slow",
                (
                    f"The figure took longer than {SECONDS} s and was stopped.  Choose a part of the run, or "
                    f"use vine_report --export"
                ),
            ) from None
        head, _, content = out.partition(b"\n")
        if self.process.returncode or not head:
            print(said.decode(errors="replace")[-4000:], file=sys.stderr)
            raise Failed("broken", "The figure could not be made.  The output of vine_report says more")
        told = json.loads(head)
        if "error" in told:
            raise Failed(told["error"], told["message"])
        return content, told["notes"]

    def stop(self):
        """The end of the server.  Only the thread that draws reads from the process, so this one just ends it."""
        self.closed = True
        if self.process and self.process.returncode is None:
            self.process.kill()
