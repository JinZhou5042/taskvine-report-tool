"""How much memory this process can still get."""

import contextlib
import pathlib
import re
import resource

import polars as pl

FOR_A_THREAD = 350_000_000  # addresses that a thread of Polars takes, most of which it does not use


def memory_left():
    """Bytes of memory that this process can still get, as far as the machine tells, and else no limit."""
    left = float("inf")
    with contextlib.suppress(OSError, TypeError, ValueError):
        for limit in (left_on_machine, left_in_groups):
            left = min(left, limit())
    with contextlib.suppress(OSError, ValueError):
        left = min(left, left_of_addresses())
    return left


def left_on_machine():
    return 1024 * int(re.search(r"MemAvailable:\s*(\d+)", pathlib.Path("/proc/meminfo").read_text())[1])


def left_in_groups():
    """The limits of the control groups that this process is in, which a batch system sets."""
    name = pathlib.Path("/proc/self/cgroup").read_text().rpartition("::")[2].strip().lstrip("/")
    group, left = pathlib.Path("/sys/fs/cgroup") / name, float("inf")
    for place in (group, *group.parents):
        limit = place / "memory.max"
        if limit.exists() and (most := limit.read_text().strip()).isdigit():
            used = int((place / "memory.current").read_text())
            files = int(re.search(r"inactive_file (\d+)", (place / "memory.stat").read_text())[1])  # it lets them go
            left = min(left, int(most) - used + files)
    return left


def left_of_addresses():
    """The limit of ulimit -v."""
    limit, _ = resource.getrlimit(resource.RLIMIT_AS)
    if limit == resource.RLIM_INFINITY:
        return float("inf")
    used = int(pathlib.Path("/proc/self/statm").read_text().split()[0]) * resource.getpagesize()
    return limit - used - FOR_A_THREAD * pl.thread_pool_size()


def need_memory_for(size):
    """Ends a parse that would not fit, since the system would kill it without a word.

    The stages after the scan take 5 to 6 times the bytes of the rows that it found, which stay in a file.
    """
    needed, left = 6 * size + 3e8, memory_left()
    if left < needed:
        raise MemoryError(
            f"it needs about {needed / 1e9:.1f} GB of memory more, and this process can only get "
            f"{max(left, 0) / 1e9:.1f} GB"
        )
