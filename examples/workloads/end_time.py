"""Tasks whose end time passes while they wait return as MAX_END_TIME; others run."""
import time
import _common as c
from ndcctools.taskvine import Task

m = c.manager()
late = [Task("true") for _ in range(3)]
for t in late:
    t.set_time_end(int((time.time() + 2) * 1e6))
    m.submit(t)
c.pump(m, 5)
c.start_worker(cores=2)
fine = [Task("true") for _ in range(3)]
for t in fine:
    m.submit(t)
c.wait_all(m, late + fine)
c.expect(tasks=6, outcomes=c.outcome_counts(late + fine), workers=1)
