"""Workers that ask to leave after a short idle time, before the last tasks arrive."""
import _common as c
from ndcctools.taskvine import Task

m = c.manager()
c.start_worker(cores=1, extra=["--timeout", "3"])
c.start_worker(cores=1, extra=["--timeout", "3"])
tasks = [Task("true") for _ in range(4)]
for t in tasks:
    m.submit(t)
c.wait_all(m, tasks)
c.pump(m, 8)
c.start_worker(cores=1)
last = Task("true")
m.submit(last)
c.wait_all(m, [last])
c.expect(tasks=5, outcomes=c.outcome_counts(tasks + [last]))
