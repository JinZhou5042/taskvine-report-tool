"""Work that runs at the same time, in as many threads as there are to be had, which can be none."""

import contextlib
import queue
import threading
from concurrent.futures import Future

import polars as pl

MOST_THREADS = 6  # for the stages of a parse.  Polars has threads of its own, and there are never more of these here


class Pool:
    """A few threads that take work in the order in which it is given.

    Where the machine gives no thread, start() does the work before it returns.  Only what is started by other work of
    this pool has to wait then, until that one is done.  So no work may wait for the result of another one.
    """

    def __init__(self, threads=None):
        """The number of threads follows from Polars when nothing is given."""
        self.waiting, self.threads = queue.SimpleQueue(), []
        self.lock, self.is_working = threading.Lock(), False
        if threads is None:
            threads = min(MOST_THREADS, pl.thread_pool_size()) if pl.thread_pool_size() > 1 else 0
        for _ in range(threads):
            thread = threading.Thread(target=self._work_until_the_end, daemon=True)
            try:
                thread.start()
            except RuntimeError:  # the user has no thread left on this machine
                break
            self.threads.append(thread)

    def start(self, work, *given):
        """Has work(*given) done and gives a future with the result."""
        future = Future()
        with self.lock:
            self.waiting.put((future, work, given))
            if self.threads or self.is_working:
                return future
            self.is_working = True
        while (given := self._next()) is not None:
            self._do(*given)
        return future

    def _next(self):
        """The next work when there are no threads, or None when nothing waits."""
        with self.lock:
            self.is_working = not self.waiting.empty()
            return self.waiting.get() if self.is_working else None

    def _work_until_the_end(self):
        while (given := self.waiting.get()) is not None:
            self._do(*given)
            del given  # else it stays in memory until the next work comes

    @staticmethod
    def _do(future, work, given):
        try:
            future.set_result(work(*given))
        except BaseException as error:
            future.set_exception(error)

    def __enter__(self):
        return self

    def __exit__(self, kind, *_):
        """Waits for the work that was given and lets the threads end.

        After Ctrl C it waits only for what has begun, and drops the rest.
        """
        if kind and issubclass(kind, KeyboardInterrupt):
            with contextlib.suppress(queue.Empty):
                while True:
                    self.waiting.get_nowait()
        for _ in self.threads:
            self.waiting.put(None)
        for thread in self.threads:
            thread.join()
