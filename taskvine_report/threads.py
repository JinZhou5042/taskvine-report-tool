"""How many threads the libraries may start.  They read it when they are loaded, so nothing here loads one of them."""

import os
import pathlib
import resource

MOST_THREADS = 8  # with more of them a parse of a large log takes a little less time, up to about 16
LEAST_THREADS = 2  # on a machine whose cores are all in use
SHARE = 8  # a parse starts about two threads for each one here, and most of those that are left stay for others
VARIABLES = ("POLARS_MAX_THREADS", "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")


def cores():
    """Cores that this process may use, which taskset or a batch system can limit."""
    return len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count() or 1


def idle_cores():
    """Cores of the machine that had nothing to do in the last minute."""
    try:
        return (os.cpu_count() or 1) - os.getloadavg()[0]
    except OSError:  # the system does not tell
        return float("inf")


def threads_left(
    groups=pathlib.Path("/sys/fs/cgroup"), mine=pathlib.Path("/proc/self/cgroup"), processes=pathlib.Path("/proc")
):
    """Threads that the user can still start on this machine, as far as it tells, and else no limit."""
    found = float("inf")
    try:
        folder = groups / mine.read_text().rpartition("::")[2].strip().lstrip("/")
        for place in (folder, *folder.parents):
            if (most := place / "pids.max").exists() and (limit := most.read_text().strip()).isdigit():
                found = min(found, int(limit) - int((place / "pids.current").read_text()))
    except (OSError, ValueError):
        pass
    limit = resource.getrlimit(resource.RLIMIT_NPROC)[0]
    if (
        limit != resource.RLIM_INFINITY and limit < 100_000
    ):  # a larger one is never reached, and counting takes some time
        used = 0
        for place in processes.glob("[0-9]*"):
            try:
                if place.stat().st_uid == os.getuid():
                    used += len(os.listdir(place / "task"))
            except OSError:  # it has ended
                pass
        found = min(found, limit - used)
    return found


def threads_to_use(most=MOST_THREADS):
    """As many as this process has cores, up to most.

    It is fewer when others use the machine or when the user has few threads left.
    """
    return int(max(1, min(most, cores(), max(LEAST_THREADS, idle_cores()), threads_left() // SHARE)))


def limit():
    """Tells the libraries, unless the user has set a number."""
    if any(name not in os.environ for name in VARIABLES):
        few = str(threads_to_use())
        for name in VARIABLES:
            os.environ.setdefault(name, few)
