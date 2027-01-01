"""Free text that the application writes into the debug log, and a target number of workers."""
import _common as c
from ndcctools.taskvine import Task

m = c.manager()
m.tune("wait-for-workers", 2)
m.log_debug_app("phase one: start")
tasks = [Task(f"echo {i}") for i in range(4)]
for t in tasks:
    m.submit(t)
c.start_worker(cores=1)
c.pump(m, 3)
c.start_worker(cores=1)
c.wait_all(m, tasks)
m.log_debug_app("phase two; end")
c.expect(tasks=4, outcomes=c.outcome_counts(tasks), workers=2)
