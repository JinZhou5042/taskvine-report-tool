"""Tasks that no connected worker can hold wait until a larger worker joins."""
import _common as c
from ndcctools.taskvine import Task

m = c.manager()
m.tune("large-task-check-interval", 1)
c.start_worker(cores=1)
small = [Task("sleep 0.2") for _ in range(4)]
big = [Task("sleep 0.2") for _ in range(2)]
for t in small:
    t.set_cores(1)
for t in big:
    t.set_cores(4)
for t in big + small:
    m.submit(t)
c.pump(m, 8)
c.start_worker(cores=4)
c.wait_all(m, small + big)
c.expect(tasks=6, outcomes=c.outcome_counts(small + big), workers=2)
