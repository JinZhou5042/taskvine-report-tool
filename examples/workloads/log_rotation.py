"""A debug log with a size limit rotates once to debug.old while tasks run."""
import ctypes
import _common as c
from ndcctools.taskvine import Task, cvine

m = c.manager()
library = ctypes.CDLL(cvine._cvine.__file__)
library.cctools_debug_config_file_size.argtypes = [ctypes.c_int64]
library.cctools_debug_config_file_size(100000)
c.start_worker(cores=2)
tasks = [Task(f"echo {i}") for i in range(80)]
for t in tasks:
    m.submit(t)
c.wait_all(m, tasks)
c.expect(tasks=len(tasks), outcomes=c.outcome_counts(tasks), workers=1)
