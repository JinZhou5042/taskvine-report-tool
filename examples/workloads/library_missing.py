"""Calls whose library was removed after they were submitted return as MISSING_LIBRARY next to calls that run."""
import _common as c
import _library as lib
from ndcctools.taskvine import FunctionCall

m = c.manager()
for name in ("real-lib", "removed-lib"):
    m.install_library(m.create_library_from_functions(name, lib.square, add_env=False, exec_mode="fork"))
calls = [FunctionCall("real-lib", "square", i) for i in range(3)] + [FunctionCall("removed-lib", "square", i) for i in range(2)]
for t in calls:
    m.submit(t)
m.remove_library("removed-lib")
c.start_worker(cores=2)
c.wait_all(m, calls)
c.expect(tasks=len(calls), outcomes=c.outcome_counts(calls), workers=1)
