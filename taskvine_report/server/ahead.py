"""Reads the small logs of the list before somebody opens them, so that each has its picture soon.

One small log takes about half a second, mostly in Python, which one process does one after the other.  So a few
processes share them.  Each has a list that ends, and what it reads is found beside the logs like every other result.
"""

import contextlib
import os
import pathlib
import signal
import subprocess
import sys

SMALL = 100e6  # bytes.  A larger log waits for a click
MOST = 8  # processes at the same time
THREADS = {"POLARS_MAX_THREADS": "2", "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1"}
READ = "import os, sys; os.nice(5); from taskvine_report.cli import parse; parse(sys.argv[1:])"


class ReadAhead:
    def __init__(self):
        self.tried = set()  # a log that grows is new again after each reading, and is read ahead once
        self.reading = {}  # path -> the process that has it in its list

    def start(self, paths):
        """Has these logs read, in their order, unless other ones are being read now.

        Returns those of the last time that have no result, so that the usual way finds out why.
        """
        if any(process.poll() is None for process in self.reading.values()):
            return []
        without = [path for path in paths if path in self.reading]
        self.reading = {}
        paths = [path for path in paths if path not in self.tried]
        self.tried.update(paths)
        for n in range(min(MOST, len(paths))):
            mine = paths[n::MOST]
            with contextlib.suppress(OSError):  # no process is left for this user, and then a click reads them
                process = subprocess.Popen(
                    [sys.executable, "-c", READ, *mine],
                    cwd=pathlib.Path(__file__).parents[2],  # where the package is found
                    env={**os.environ, **THREADS},
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                self.reading |= dict.fromkeys(mine, process)
        return without

    def has(self, path):
        """Whether a log without a result gets one soon."""
        return path in self.reading and self.reading[path].poll() is None

    def stop(self):
        """Ends the processes as Ctrl C does, so that nothing half made stays."""
        for process in set(self.reading.values()):
            if process.poll() is None:
                process.send_signal(signal.SIGINT)
