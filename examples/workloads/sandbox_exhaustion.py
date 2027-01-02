"""Tasks that write more than their disk allocation, and tasks that do not."""
import _common as c
from ndcctools.taskvine import Task

m = c.manager()
c.start_worker(cores=2, disk=4000)
tasks = []
for i in range(4):
    t = Task(f"dd if=/dev/zero of=big bs=1M count={60 if i < 2 else 1} && sleep {14 if i < 2 else 1}")
    t.set_cores(1)
    t.set_disk(20)
    t.set_retries(1)
    m.submit(t)
    tasks.append(t)
c.wait_all(m, tasks)
c.expect(tasks=len(tasks), outcomes=c.outcome_counts(tasks), workers=1)
