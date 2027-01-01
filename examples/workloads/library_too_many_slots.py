"""A call that asks for more cores than its library has slots returns as MISSING_LIBRARY."""
# producers: vine-graph
import _common as c
import _library as lib
from ndcctools.taskvine import FunctionCall

m = c.manager()
c.start_worker(cores=4)
library = m.create_library_from_functions("two-slots", lib.square, add_env=False, exec_mode="fork")
library.set_cores(2)
library.set_function_slots(2)
m.install_library(library)
calls = [FunctionCall("two-slots", "square", i) for i in range(3)]
big = FunctionCall("two-slots", "square", 9)
big.set_cores(5)
for t in calls + [big]:
    m.submit(t)
c.wait_all(m, calls + [big])
c.expect(tasks=4, outcomes=c.outcome_counts(calls + [big]), workers=1)
